"""Offline: one queue, one worker per chat session, cancel really cancels.

The real workers and the real _process_job run against a fake pod manager, a fake generate endpoint
and a fake ComfyUI client. Temp data folder, no network, no pod, never touches dist/.
Run: venv/Scripts/python.exe scripts/test/offline_parallel_queue.py
"""
from __future__ import annotations

import asyncio
import logging
import sys
import tempfile
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

TMP = Path(tempfile.mkdtemp(prefix="crd_parallel_q_"))
from backend import data_paths                                   # noqa: E402
data_paths.data_dir = lambda: TMP                                # before anything reads a data file

from backend import agent_loop, comfy_client, main, session_ctx  # noqa: E402
import backend.runpod_manager as rpm_module                      # noqa: E402
from backend.generation_queue import GenerationJob, generation_queue as q  # noqa: E402

logging.getLogger().setLevel(logging.CRITICAL)
FAILS: list[str] = []
CHECKS = 0
A, B = "sess-a", "sess-b"
PICTURE = TMP / "out.png"
PICTURE.write_bytes(b"x")

EVENTS: list[dict] = []
PARKS: list[str] = []                 # session of every park call
SUBMITTED: list[tuple[str, str]] = []  # (session, prompt) of every submit
GATES: dict[str, asyncio.Event] = {}   # prompt text -> lets its render finish
SUBMIT_HOLD: dict[str, asyncio.Event] = {}  # prompt text -> holds the submit itself
POD_CANCELS: list[tuple[str, str]] = []  # (session, prompt id) cancelled on a pod
ON_PARK: list = []                    # one-shot coroutines run inside the next park


def check(ok: bool, what: str) -> None:
    global CHECKS
    CHECKS += 1
    if not ok:
        FAILS.append(what)
        print("FAIL:", what)


class Pod:
    """Stands in for runpod_manager: one state per session."""

    def __init__(self) -> None:
        self.states: dict[str, types.SimpleNamespace] = {}
        self._last_terminate_ts = 0.0

    def of(self, sid: str) -> types.SimpleNamespace:
        return self.states.setdefault(sid, types.SimpleNamespace(
            status="running", proxy_base_url="http://pod-" + sid, comfy_ready=True, pod_id="pod-" + sid,
            gpu_label="", gpu_id="", cloud_type="", cost_per_hr=0.0, ai_started=True, auth_headers={}))

    @property
    def state(self) -> types.SimpleNamespace:
        return self.of(session_ctx.require())

    async def _resolve_floor_sizes(self, sets):
        session_ctx.require()

    def cancel_keep_warm(self, reason):
        session_ctx.require()

    def touch_activity(self):
        session_ctx.require()

    async def park_or_keep_warm(self, reason=""):
        PARKS.append(session_ctx.require())
        while ON_PARK:
            await ON_PARK.pop(0)()


class Client:
    """Stands in for ComfyClient in the queue's cancel path."""

    def __init__(self, base_url: str = "") -> None:
        self.base_url = base_url

    async def cancel_prompt(self, prompt_id: str) -> None:
        POD_CANCELS.append((session_ctx.current(), prompt_id))
        GATES[prompt_id.removeprefix("id-")].set()

    async def close(self) -> None:
        pass


async def fake_generate(req):
    prompt = req.params["prompt"]
    SUBMITTED.append((session_ctx.current(), prompt))
    GATES.setdefault(prompt, asyncio.Event())
    if prompt in SUBMIT_HOLD:
        await SUBMIT_HOLD[prompt].wait()
    return {"prompt_id": "id-" + prompt}


async def fake_wait(prompt_id, timeout=900.0):
    await GATES[prompt_id.removeprefix("id-")].wait()
    return {"ok": True, "files": [str(PICTURE)]}


async def fake_broadcast(event):
    EVENTS.append(event)


async def nothing(*a, **k):
    return None


async def until(pred, what: str, seconds: float = 3.0) -> bool:
    for _ in range(int(seconds * 100)):
        if pred():
            return True
        await asyncio.sleep(0.01)
    check(False, "timed out waiting for " + what)
    return False


async def add(sid: str, prompt: str, **params) -> GenerationJob:
    with session_ctx.use(sid):
        return await q.add_job(source="ai", models=[], params={"prompt": prompt, **params}, recipe_id="r")


def finish(prompt: str) -> None:
    GATES.setdefault(prompt, asyncio.Event()).set()


def sent(prompt: str) -> bool:
    return any(p == prompt for _, p in SUBMITTED)


def drains(sid: str) -> list[dict]:
    return [e["data"] for e in EVENTS if e["type"] == "queue_drained" and e["data"].get("session_id") == sid]


async def idle() -> bool:
    return await until(lambda: not q._workers, "the workers to end")


async def reset() -> None:
    await q.stop_workers()
    q._jobs.clear()
    POD.states.clear()
    for box in (EVENTS, PARKS, SUBMITTED, POD_CANCELS, ON_PARK):
        box.clear()
    GATES.clear()
    SUBMIT_HOLD.clear()


async def parallel_and_drain() -> None:
    await reset()
    a1, b1 = await add(A, "a1"), await add(B, "b1")
    a2 = await add(A, "a2")
    await until(lambda: sent("a1") and sent("b1"), "both sessions to be generating at the same time")
    await asyncio.sleep(0.05)
    check(not sent("a2"), "a session's second job waits for its first")
    check(a1.session_id == A and b1.session_id == B, "every job carries its session")
    finish("b1")
    await until(lambda: drains(B), "session B drained")
    check(a1.status == "generating" and not drains(A), "B draining says nothing about A")
    check(PARKS == [B], f"only B parked: {PARKS}")
    check([j["job_id"] for j in drains(B)[0]["jobs"]] == [b1.job_id], "drain lists only that session's jobs")
    check(q.has_pending(A) and not q.has_pending(B) and q.has_pending(), "has_pending per session")
    check(q.pending_count(A) == 2 and q.pending_count() == 2, "pending_count per session")
    finish("a1")
    await until(lambda: sent("a2"), "a2")
    finish("a2")
    await idle()
    check(a2.status == "done" and len(drains(A)) == 1 and len(drains(B)) == 1, "one drain per session")
    check(PARKS == [B, A], f"one park per session: {PARKS}")
    check([p for s, p in SUBMITTED if s == A] == ["a1", "a2"], "session A stays in order")


async def cancel_running() -> None:
    await reset()
    a1, b1, a2 = await add(A, "a1"), await add(B, "b1"), await add(A, "a2")
    await until(lambda: a1.prompt_id and b1.prompt_id, "both submitted")
    await q.cancel_job(a1.job_id)
    await until(lambda: sent("a2"), "the next job of A after a cancel")
    check(a1.status == "cancelled", f"cancelled job is not done: {a1.status}")
    check(POD_CANCELS == [(A, "id-a1")], f"cancel went to A's pod only: {POD_CANCELS}")
    check(b1.status == "generating", "B keeps running")
    finish("a2")
    finish("b1")
    await idle()
    check(a1.status == "cancelled" and a2.status == "done" and b1.status == "done", "final states")


async def cancel_while_submitting() -> None:
    await reset()
    SUBMIT_HOLD["a1"] = asyncio.Event()
    a1 = await add(A, "a1")
    await until(lambda: sent("a1"), "the submit")
    await q.cancel_job(a1.job_id)
    SUBMIT_HOLD["a1"].set()
    await idle()
    check(a1.status == "cancelled" and POD_CANCELS == [(A, "id-a1")], f"cancelled mid-submit: {a1.status} {POD_CANCELS}")


async def cancel_while_waiting_for_pod() -> None:
    await reset()
    POD.of(A).status = "terminated"
    a1, a2 = await add(A, "a1"), await add(A, "a2")
    await until(lambda: a1.status == "preparing", "a1 waiting for a pod")
    await q.cancel_job(a1.job_id)
    await until(lambda: a2.status == "preparing", "a2 to take over", 8.0)
    check(a1.status == "cancelled" and not SUBMITTED, f"never started: {a1.status} {SUBMITTED}")
    finish("a2")
    POD.of(A).status = "running"
    await until(lambda: a2.status == "done", "a2 done", 8.0)
    check(a1.status == "cancelled" and [p for _, p in SUBMITTED] == ["a2"], "only a2 was submitted")


async def cancel_during_self_correct() -> None:
    await reset()
    asked: list[str] = []

    async def failing_wait(prompt_id, timeout=900.0):
        return {"ok": False, "error": "boom"}

    async def fake_fix(job, error):
        asked.append(job["job_id"])
        await q.cancel_all_pending("user", A)
        return {"ok": True}

    saved = q.autofix_enabled, agent_loop.self_correct_generation_failure
    q.autofix_enabled, agent_loop.self_correct_generation_failure = True, fake_fix
    main.wait_for_generation = failing_wait
    try:
        a1 = await add(A, "a1")
        await until(lambda: asked, "self-correct")
        await idle()
        check(a1.status == "cancelled" and len(SUBMITTED) == 1, f"no retry after cancel: {a1.status} {SUBMITTED}")
    finally:
        q.autofix_enabled, agent_loop.self_correct_generation_failure = saved
        main.wait_for_generation = fake_wait


async def add_while_finishing() -> None:
    await reset()
    late: list[GenerationJob] = []

    async def add_late():
        late.append(await add(A, "late"))

    ON_PARK.append(add_late)
    finish("a1")
    finish("late")
    await add(A, "a1")
    await until(lambda: late and late[0].status == "done", "the job added while the worker was finishing")
    await idle()
    with session_ctx.use(A):
        again = await add(A, "again")
    finish("again")
    await until(lambda: again.status == "done", "a job added after the worker ended")


async def same_group_two_sessions() -> None:
    await reset()

    def job(jid, sid, status, files=(), **params):
        j = GenerationJob(job_id=jid, source="ai", session_id=sid, status=status,
                          params={"scene_group": "g", "scene_index": 1, **params}, output_files=list(files))
        q._jobs.append(j)
        return j

    still_a = job("sa", A, "done", [str(PICTURE)])
    job("sb", B, "done", [str(PICTURE)]).finished_at = 99.0
    video_a = job("va", A, "pending", auto_first_frame=True, frames=9)
    video_b = job("vb", B, "pending", auto_first_frame=True, frames=9)
    check(q._first_frame_still_for(video_a)[0] is still_a, "a video takes its own session's still")
    check(q._stills_needed_by_pending_videos(A) == {"sa"}, "kept stills are per session")
    waiting = [asyncio.create_task(q._wait_still_approval("g", 5.0, job=v)) for v in (video_a, video_b)]
    await asyncio.sleep(0.05)
    await q.approve_still_group("g", A)
    await until(lambda: waiting[0].done(), "A approved")
    await asyncio.sleep(0.05)
    check(not waiting[1].done(), "approving A does not approve B")
    await q.approve_still_group("g")
    await until(lambda: waiting[1].done(), "the waiting session is approved without naming it")
    await q.cancel_group_pending("g", "why", except_job_id="va")
    check(video_b.status == "pending", "A's film failure leaves B's shots")
    await q.cancel_group_pending("g", "why", session_id=B)
    check(video_b.status == "cancelled" and video_a.status == "pending", "group cancel per session")


async def stop_one_session() -> None:
    await reset()
    a1, a2, b1 = await add(A, "a1"), await add(A, "a2"), await add(B, "b1")
    await until(lambda: a1.prompt_id and b1.prompt_id, "both submitted")
    n = await q.stop_session(A, "session deleted")
    check(n == 2 and a1.status == a2.status == "cancelled", f"both of A cancelled: {n}")
    check(A not in q._workers and B in q._workers and b1.status == "generating", "only A's worker stopped")
    check(A not in PARKS, "stop_session parks nothing")
    finish("b1")
    await idle()
    check(b1.status == "done", "B finished")


async def clear_and_reorder() -> None:
    await reset()
    finish("a1")
    finish("b1")
    a1, b1 = await add(A, "a1"), await add(B, "b1")
    await idle()
    POD.of(A).status = "terminated"
    a2 = await add(A, "a2")
    ids = [j.job_id for j in q._jobs]
    check(a1.job_id not in ids and b1.job_id in ids, "auto-clear removes only the same session's finished jobs")
    check([j["job_id"] for j in q.list_jobs(A)] == [a2.job_id] and len(q.list_jobs()) == 2, "list_jobs per session")
    check(await q.clear_finished(A) == 0 and await q.clear_finished(B) == 1, "clear_finished per session")
    await q.cancel_all_pending("x", A)
    q._jobs[:] = [GenerationJob(job_id=j, source="ai", session_id=s) for j, s in (("1", A), ("2", B), ("3", A))]
    check((await q.reorder(["3", "1"]))["ok"] and [j.job_id for j in q._jobs] == ["3", "2", "1"],
          f"reorder moves only the listed jobs: {[j.job_id for j in q._jobs]}")
    q._jobs.clear()


async def interrupt_only_own() -> None:
    for running, expected in (("mine", [{"prompt_id": "mine"}]), ("other", [])):
        posts: list[tuple[str, dict]] = []

        class Http:
            async def post(self, url, json=None):
                posts.append((url.rsplit("/", 1)[-1], json))
                return types.SimpleNamespace(status_code=200, text="")

            async def get(self, url, timeout=None):
                return types.SimpleNamespace(status_code=200, json=lambda: {"queue_running": [[0, running]]})

        client = REAL_CLIENT.__new__(REAL_CLIENT)
        client.base_url, client._http = "http://pod", Http()
        await client.cancel_prompt("mine")
        check(("queue", {"delete": ["mine"]}) in posts, "waiting prompt is deleted")
        check([j for u, j in posts if u == "interrupt"] == expected, f"interrupt with '{running}' running: {posts}")


POD = Pod()
REAL_CLIENT = comfy_client.ComfyClient


async def run_tests() -> None:
    rpm_module.runpod_manager = POD
    comfy_client.ComfyClient = Client
    main.broadcast = fake_broadcast
    main.generate, main.wait_for_generation = fake_generate, fake_wait
    main._relay_pod_ready = nothing
    q._warmup_pod = nothing
    for test in (parallel_and_drain, cancel_running, cancel_while_submitting, cancel_while_waiting_for_pod,
                 cancel_during_self_correct, add_while_finishing, same_group_two_sessions, stop_one_session,
                 clear_and_reorder, interrupt_only_own):
        try:
            await asyncio.wait_for(test(), 25)
        except Exception as exc:
            check(False, f"{test.__name__} raised {type(exc).__name__}: {exc}")
    await q.stop_workers()


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(run_tests(), 100))
    print(f"offline_parallel_queue: {CHECKS - len(FAILS)}/{CHECKS} checks passed" + ("" if not FAILS else " - FAILED"))
    sys.exit(1 if FAILS else 0)

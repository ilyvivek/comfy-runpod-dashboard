"""Offline: deleting a chat session (with its pod and jobs) and the small stage 4 queue fixes.

Temp data folder, fake pods and ComfyUI, no network, no pod, never touches dist/.
Run: venv/Scripts/python.exe scripts/test/offline_parallel_delete.py
"""
from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

TMP = Path(tempfile.mkdtemp(prefix="crd_delete_"))
from backend import data_paths                                   # noqa: E402
data_paths.data_dir = lambda: TMP                                # before anything reads a data file

from fastapi import HTTPException                                # noqa: E402
from backend import agent_loop as al, assistant, comfy_client, film_store, gpu_stats   # noqa: E402
from backend import main, session_ctx, sessions_api              # noqa: E402
from backend.generation_queue import GenerationJob, generation_queue as q   # noqa: E402
from backend.runpod_manager import pod_managers                  # noqa: E402

FAILS: list[str] = []
CHECKS = 0
CALLS: list[tuple] = []


def check(ok: bool, what: str) -> None:
    global CHECKS
    CHECKS += 1
    if not ok:
        FAILS.append(what)
        print("FAIL:", what)


def new_session(name: str) -> str:
    s = sessions_api._new_session(name)
    with sessions_api._lock:
        data = sessions_api._load_unlocked()
        data["sessions"].append(s)
        sessions_api._save_unlocked(data)
    return s["id"]


def known(sid: str) -> bool:
    return sid in sessions_api.known_session_ids()[0]


def fake_pod(sid: str, works: bool = True, parkable: bool = True, park: bool = True):
    m = pod_managers.get(sid)
    m.state.pod_id, m.state.status, m.state.parkable = "pod_" + sid, "running", parkable
    m.state.provider, m.state.gpu_label, m.state.cost_per_hr = "runpod_pod", "Fake GPU", 0.5
    m.park_enabled, m._fast_boot_volume, m._is_training_pod = park, None, False

    def gone(kind):
        CALLS.append((kind, sid, session_ctx.current()))
        if works:
            m.state.pod_id, m.state.status = "", "offline"
        return m.state

    async def terminate_pod(reason=""):
        return gone("terminate")

    async def stop_pod_to_pool(reason="", setup_deadline=None):
        return gone("park")

    m.terminate_pod, m.stop_pod_to_pool = terminate_pod, stop_pod_to_pool
    return m


def job(sid: str, jid: str, status: str = "pending", source: str = "ai", **params) -> GenerationJob:
    j = GenerationJob(job_id=jid, source=source, status=status, params=params, session_id=sid)
    q._jobs.append(j)
    return j


async def delete(sid: str, confirm: bool = False):
    try:
        return 200, await sessions_api.delete_session(sid, confirm=confirm)
    except HTTPException as exc:
        return exc.status_code, exc.detail


async def delete_tests() -> None:
    other = new_session("other")
    other_pod, other_job = fake_pod(other), job(other, "o1")

    s = new_session("with pod")
    fake_pod(s)
    code, d = await delete(s)
    check(code == 409 and d["code"] == "session_busy" and d["jobs"] == 0, f"409 with a pod: {code} {d}")
    check(code == 409 and d["pod"] == {"status": "running", "gpu": "Fake GPU", "cost_per_hr": 0.5}, f"pod info: {d}")
    check(known(s) and not CALLS, "refusal changes nothing")
    code, d = await delete(s, True)
    check(code == 200 and d["ok"] and d["active_id"] and not known(s), f"confirm deletes: {code} {d}")
    check(CALLS == [("park", s, s)], f"confirm parks, bound to that session: {CALLS}")
    check(not session_ctx.current(), "the caller is not left bound")
    check(all(m.session_id != s for m in pod_managers.all()), "manager dropped")

    CALLS.clear()
    s = new_session("jobs only")
    mine = [job(s, "j1"), job(s, "j2", "queued", "nano_banana")]
    code, d = await delete(s)
    check(code == 409 and d["pod"] is None and d["jobs"] == 2, f"409 with jobs only: {code} {d}")
    code, d = await delete(s, True)
    check(code == 200 and [j.status for j in mine] == ["cancelled"] * 2 and not CALLS, f"jobs cancelled: {code} {d}")

    for name, kw in (("parking off", {"park": False}), ("not parkable", {"parkable": False})):
        CALLS.clear()
        s = new_session(name)
        fake_pod(s, **kw)
        code, d = await delete(s, True)
        check(code == 200 and CALLS == [("terminate", s, s)] and not known(s), f"{name} deletes the pod: {code} {CALLS}")

    CALLS.clear()
    s = new_session("stuck")
    m = fake_pod(s, works=False)
    code, d = await delete(s, True)
    check(code == 502 and isinstance(d, str) and known(s) and m.is_live(), f"park failure keeps the session: {code} {d}")
    check([c[0] for c in CALLS] == ["park", "terminate"], f"falls back to delete: {CALLS}")
    m.state.pod_id, m.state.status = "", "offline"
    check((await delete(s))[0] == 200, "deletable once the pod is gone")

    s = new_session("failed delete")
    m = fake_pod(s, park=False)

    async def claims_gone(reason=""):   # the real terminate_pod clears state even when the delete fails
        m._failed_deletes = [m.state.pod_id]
        m.state.pod_id, m.state.status = "", "offline"
        return m.state

    m.terminate_pod = claims_gone
    code, d = await delete(s, True)
    check(code == 502 and known(s), f"a failed delete keeps the session: {code}")

    s = new_session("plain")
    CALLS.clear()
    code, d = await delete(s)
    check(code == 200 and not known(s) and not CALLS, f"plain delete: {code} {d}")
    check((await delete(s))[0] == 404, "deleting again is 404")

    s = new_session("twice")
    fake_pod(s)
    codes = sorted(r[0] for r in await asyncio.gather(delete(s, True), delete(s, True)))
    check(codes == [200, 404], f"two deletes at once: {codes}")

    # An agent reply in an otherwise idle session: no question, but it is stopped.
    s = new_session("replying")
    stopped = []

    async def slow_reply(*a, **k):
        try:
            yield {"type": "status", "message": "thinking"}
            await asyncio.sleep(30)
        finally:
            stopped.append(session_ctx.current())

    assistant.chat_stream = slow_reply
    response = await main.assistant_chat_stream(main.AssistantChatRequest(message="hi", session_id=s))
    got: list[str] = []

    async def read():
        async for chunk in response.body_iterator:
            got.append(chunk)

    reader = asyncio.create_task(read())
    await asyncio.sleep(0.05)
    code, d = await delete(s)
    await asyncio.wait_for(reader, 5)
    check(code == 200 and stopped == [s], f"reply stopped and session deleted: {code} {stopped}")
    check("thinking" in got[0] and "being deleted" in got[-1], f"stream ends with a plain message: {got}")

    check(known(other) and other_pod.state.pod_id == "pod_" + other, "the other session's pod is untouched")
    check(other_job.status == "pending", "the other session's job is untouched")
    other_pod.state.pod_id, other_pod.state.status = "", "offline"
    q._jobs.clear()


async def fix_tests() -> None:
    s = new_session("fixes")
    told: list[str] = []

    async def failed(j, reason=""):
        told.append(j.job_id)

    film_store.on_job_failed = failed
    q._ensure_worker = lambda sid: None

    # 2: auto-clear keeps a failed job the AI is fixing
    job(s, "fixing", "failed"), job(s, "old", "failed")
    q._correcting.add("fixing")
    with session_ctx.use(s):
        await q.add_job(source="user", params={"prompt": "x"})
    ids = [j.job_id for j in q._jobs]
    check("fixing" in ids and "old" not in ids, f"auto-clear keeps the job being fixed: {ids}")
    q._correcting.clear()
    q._jobs.clear()

    # 3: a cancelled Nano Banana job stays cancelled
    nb = job(s, "nb", "cancelled", "nano_banana")
    await q.update_external_job("nb", status="completed", files=["a.png"])
    await q.update_external_job("nb", status="running")
    check(nb.status == "cancelled", f"late reports keep it cancelled: {nb.status}")
    await q.update_external_job("nb", status="running", nb_retry_count=1)
    check(nb.status == "generating", "a user's retry restarts it")
    q._jobs.clear()

    # 5: stop_session tells the film of the running shot, once
    job(s, "shot", "generating", scene_group="g"), job(s, "later", "pending", scene_group="g")
    await q.stop_session(s, "test")
    check(told == ["shot"], f"film told once about the running shot: {told}")

    # 4: still-approve passes the session on
    seen: list[tuple] = []

    async def approve(group, session_id=""):
        seen.append((group, session_id))
        return {"ok": True}

    real_approve, q.approve_still_group = q.approve_still_group, approve
    await main.still_approve(main.StillApproveRequest(group="g", session_id=s))
    q.approve_still_group = real_approve
    check(seen == [("g", s)], f"still-approve session: {seen}")

    # 1: a deliberate cancel is quiet; a real failure still reports
    events: list[dict] = []
    counted: list[bool] = []

    async def keep(event):
        events.append(event)

    class FakeComfy:
        inject_parameters = staticmethod(comfy_client.ComfyClient.inject_parameters)
        n = 0

        def __init__(self, base_url):
            self.base_url = base_url

        async def submit_workflow(self, graph):
            FakeComfy.n += 1
            return f"prompt-{FakeComfy.n}"

        async def listen_progress(self, prompt_id, on_event=None):
            if prompt_id == "prompt-1":
                comfy_client._CANCELLED_PROMPTS.add(prompt_id)
                raise RuntimeError("The generation was cancelled.")
            raise RuntimeError("real failure")

        async def close(self):
            pass

        async def _nothing(self, *a):
            return []

        download_outputs = list_checkpoints = list_loras = list_models_by_type = _nothing

        async def object_info(self):
            return {}

    main.ComfyClient, main.broadcast = FakeComfy, keep
    gpu_stats.record_generation = lambda gpu, cloud, ok: counted.append(ok)
    m = fake_pod(s)
    m.state.comfy_ready, m.state.proxy_base_url, m.touch_activity = True, "http://fake", lambda: None
    graph = {"1": {"class_type": "SaveImage", "inputs": {"filename_prefix": "x"}}}
    for want_events, want_counted in ((0, []), (1, [False])):
        events.clear()
        with session_ctx.use(s):
            reply = await main.generate(main.GenerateRequest(workflow="inline", params={"_inline_graph": dict(graph)}, models=[]))
        out = await main.wait_for_generation(reply["prompt_id"], timeout=10)
        errors = [e for e in events if e["type"] == "generation_error"]
        check(out["ok"] is False and len(errors) == want_events, f"{reply['prompt_id']}: {len(errors)} error event(s) {out}")
        check(counted == want_counted, f"{reply['prompt_id']}: GPU count {counted}")


async def run_tests() -> None:
    first = sessions_api._new_session("keep")
    sessions_api._save_unlocked({"version": 1, "active_id": first["id"], "sessions": [first]})
    q._ensure_worker = lambda sid: None
    await delete_tests()
    await fix_tests()


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(run_tests(), 90))
    print(f"offline_parallel_delete: {CHECKS - len(FAILS)}/{CHECKS} checks passed" + ("" if not FAILS else " - FAILED"))
    sys.exit(1 if FAILS else 0)

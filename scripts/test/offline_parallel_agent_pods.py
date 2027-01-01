"""Offline: the agent's pod steps stay inside their own chat session (early start, readiness, parking, refusal).

Temp data folder, fakes, no network, no pod, never touches dist/.
Run: venv/Scripts/python.exe scripts/test/offline_parallel_agent_pods.py
"""
from __future__ import annotations

import asyncio
import logging
import sys
import tempfile
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

TMP = Path(tempfile.mkdtemp(prefix="crd_agentpods_"))
from backend import data_paths                                   # noqa: E402
data_paths.data_dir = lambda: TMP                                # before anything reads a data file

import backend                                                   # noqa: E402
from backend import agent_loop as al, default_models, session_ctx  # noqa: E402
from backend.ai_engines import router                            # noqa: E402
from backend.generation_queue import GenerationJob, generation_queue  # noqa: E402
from backend.runpod_manager import PodState, pod_managers        # noqa: E402

logging.getLogger().setLevel(logging.CRITICAL)
FAILS: list[str] = []
CHECKS = 0
A, B = "sess-a", "sess-b"
CALLS: list[tuple[str, str]] = []    # (what, session it ran as)
WAITERS: dict[str, asyncio.Task] = {}


def check(ok: bool, what: str) -> None:
    global CHECKS
    CHECKS += 1
    if not ok:
        FAILS.append(what)
        print("FAIL:", what)


# A stand-in for backend.main (the readiness interface of the shared contract).
fake_main = types.ModuleType("backend.main")


def _start_readiness(coro):
    sid = session_ctx.require()
    WAITERS[sid] = asyncio.create_task(coro)
    return WAITERS[sid]


async def _relay(*a, **k):
    return None


async def _relay_ready(ready):
    CALLS.append(("ready", session_ctx.current()))

fake_main.start_readiness = _start_readiness
fake_main._relay_boot_stage = fake_main._relay_boot_progress = _relay
fake_main._relay_pod_ready = _relay_ready
sys.modules["backend.main"] = backend.main = fake_main


def fake_manager(sid: str):
    m = pod_managers.get(sid)

    async def terminate_pod(reason: str = "", **k):
        CALLS.append(("terminate", sid))
        m.state = PodState()

    async def stop_pod_to_pool(**k):
        CALLS.append(("park", sid))
        m.state = PodState()

    async def wait_until_comfy_ready(**k):
        CALLS.append(("wait", sid))
        return True

    m.terminate_pod, m.stop_pod_to_pool, m.wait_until_comfy_ready = terminate_pod, stop_pod_to_pool, wait_until_comfy_ready
    m._bg_boot_set = lambda *a, **k: None
    return m


def pod(sid: str) -> PodState:
    return PodState(status="running", pod_id=f"pod-{sid}", provider="runpod_pod", parkable=True,
                    proxy_base_url=f"http://{sid}.invalid", gpu_label="Fake 24 GB")


def early(sid: str) -> dict:
    with session_ctx.use(sid):
        return al.S.early_pod


class Http:
    status_code = 200

    def __init__(self, *a, **k):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url):
        return self


async def settle() -> None:
    for _ in range(3):
        others = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        if others:
            await asyncio.wait(others, timeout=5)


async def run() -> None:
    router.active_config = lambda: {}
    default_models.resolve = lambda **k: ([{"filename": "m.safetensors", "type": "checkpoints"}], [])
    al.httpx.AsyncClient = Http
    generation_queue._ensure_worker = lambda: None
    ma, mb = fake_manager(A), fake_manager(B)
    room = {"why": ""}

    async def fake_spend_reason():
        return room["why"]
    pod_managers.spend_block_reason = fake_spend_reason      # no network
    gate = asyncio.Event()

    async def fake_action(action):
        CALLS.append((action["type"], session_ctx.current()))
        await gate.wait()
        pod_managers.current().state = pod(session_ctx.current())
        return "ok"
    al._execute_backend_action = fake_action

    # Early start in A is invisible to B.
    with session_ctx.use(A):
        out = await al.start_pod_early()
        check(out.startswith("STARTED IN THE BACKGROUND"), f"early start works: {out}")
        check(al._early_task_in_flight(), "A sees its own launch")
        ma._creating = True                          # what the real create_pod holds during the race
    with session_ctx.use(B):
        check(not al._early_task_in_flight(), "B does not see A's launch")
        al._early_pod_claimed_by_run("run-b")
        room["why"] = "RunPod's hourly spending limit would be passed."
        out = await al.start_pod_early()
        check(out.startswith("REFUSED:") and "spending limit" in out, f"B is refused in plain text: {out}")
        room["why"] = ""
        check(not al.S.early_pod["active"] and al.S.early_pod["task"] is None, "B recorded no early pod")
        check(pod_managers.launch_block_reason(B) == "", "another session's pod does not block B")
    check(early(A)["active"] and not early(A)["run_id"], "B's run does not claim A's early pod")

    # A's launch lands: the readiness waiter runs as A.
    ma._creating = False
    gate.set()
    await settle()
    check(list(WAITERS) == [A] and ("wait", A) in CALLS and ("ready", A) in CALLS, f"readiness runs as A: {CALLS}")
    check(early(A)["pod_id"] == f"pod-{A}", "A records its own pod")

    # Release with parking off: only A's pod ends.
    ma.park_enabled = False                          # shared setting
    mb.state = pod(B)
    CALLS.clear()
    with session_ctx.use(A):
        await al._early_pod_release("test")
    check(CALLS == [("terminate", A)] and mb.state.pod_id == f"pod-{B}", f"only A terminated: {CALLS}")

    # Parking on: B's queued job does not hold A's pod, and B's pod is left alone.
    ma.park_enabled = True
    ma.state = pod(A)
    generation_queue._jobs.append(GenerationJob(job_id="jb", run_id="run-b", session_id=B, status="pending"))
    CALLS.clear()
    with session_ctx.use(A):
        await al._early_pod_release("test")
    await settle()
    check(CALLS == [("park", A)] and mb.state.pod_id == f"pod-{B}", f"only A parked: {CALLS}")

    # Parking on, A's own job queued: A's pod is kept.
    ma.state = pod(A)
    generation_queue._jobs.append(GenerationJob(job_id="ja", run_id="run-a", session_id=A, status="pending"))
    CALLS.clear()
    with session_ctx.use(A):
        await al._early_pod_release("test")
    await settle()
    check(CALLS == [] and ma.state.pod_id == f"pod-{A}", f"A keeps its pod for its own job: {CALLS}")


asyncio.run(run())
print(f"offline_parallel_agent_pods: {CHECKS} checks,", "PASS" if not FAILS else f"FAIL ({len(FAILS)}) {FAILS}")
sys.exit(1 if FAILS else 0)

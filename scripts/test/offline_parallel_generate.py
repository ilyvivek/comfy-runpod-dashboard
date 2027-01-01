"""Offline: two chat sessions generate at the same time through main.generate().

The real generate() runs on an inline graph with a fake ComfyClient. Temp data and output
folders, no network, no pod, never touches dist/.
Run: venv/Scripts/python.exe scripts/test/offline_parallel_generate.py
"""
from __future__ import annotations

import asyncio
import logging
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

TMP = Path(tempfile.mkdtemp(prefix="crd_gen_"))
from backend import data_paths                                   # noqa: E402
data_paths.data_dir = lambda: TMP                                # before anything reads a data file

import httpx                                                     # noqa: E402
from fastapi import HTTPException                                # noqa: E402
from backend import main, session_ctx, sessions_api              # noqa: E402
from backend.comfy_client import ComfyClient                     # noqa: E402
from backend.generation_queue import generation_queue            # noqa: E402
from backend.runpod_manager import pod_managers                  # noqa: E402

FAILS: list[str] = []
CHECKS = 0
LOGS: list[str] = []


def check(ok: bool, what: str) -> None:
    global CHECKS
    CHECKS += 1
    if not ok:
        FAILS.append(what)
        print("FAIL:", what)


class Keep(logging.Handler):
    def emit(self, record):
        LOGS.append(record.getMessage())


logging.getLogger().handlers = [Keep()]
logging.getLogger().setLevel(logging.INFO)

CLIENTS: list["FakeComfy"] = []
MODE = {"submit": "ok", "listen": "ok"}


class FakeComfy:
    inject_parameters = staticmethod(ComfyClient.inject_parameters)

    def __init__(self, base_url):
        self.base_url, self.closed, self.gate, self.used_by = base_url, False, asyncio.Event(), []
        CLIENTS.append(self)

    async def submit_workflow(self, graph):
        await asyncio.sleep(0.01)
        if MODE["submit"] == "reject":
            raise RuntimeError("rejected by the fake")
        self.used_by.append(session_ctx.current())
        return f"prompt-{CLIENTS.index(self)}"

    async def listen_progress(self, prompt_id, on_event=None):
        await self.gate.wait()
        assert not self.closed, "client closed while in use"
        if MODE["listen"] == "fail":
            raise RuntimeError("execution failed in the fake")

    async def download_outputs(self, prompt_id):
        return []

    async def list_checkpoints(self):
        return []

    async def list_loras(self):
        return []

    async def list_models_by_type(self, kind):
        return []

    async def object_info(self):
        return {}

    async def close(self):
        self.closed = True


GRAPH = {"1": {"class_type": "SaveImage", "inputs": {"filename_prefix": "x"}}}


def request() -> "main.GenerateRequest":
    return main.GenerateRequest(workflow="inline", params={"_inline_graph": dict(GRAPH)}, models=[])


async def gen(sid: str):
    with session_ctx.use(sid):
        return await main.generate(request())


async def finish(prompt_id: str, client: FakeComfy) -> dict:
    waiter = asyncio.create_task(main.wait_for_generation(prompt_id, timeout=10))
    await asyncio.sleep(0)
    client.gate.set()
    return await waiter


def idle() -> bool:
    return not main._generation_busy and all(c.closed for c in CLIENTS)


async def status_of(coro) -> int:
    try:
        await coro
    except HTTPException as exc:
        return exc.status_code
    return 200


async def run_generate(A: str, B: str) -> None:
    ra, rb = await asyncio.gather(gen(A), gen(B))
    ca, cb = CLIENTS[-2], CLIENTS[-1]
    by = {c.used_by[0]: c for c in (ca, cb)}
    check(set(by) == {A, B}, f"each session submitted once: {[c.used_by for c in CLIENTS]}")
    check(by[A].base_url == "http://podA" and by[B].base_url == "http://podB", "each uses its own pod URL")
    check(sorted(main._generation_busy) == sorted([A, B]), f"both reserved: {main._generation_busy}")
    check(await status_of(gen(A)) == 409, "second generate in the same session is 409")
    pa, pb = (ra, rb)
    out = await finish(pa["prompt_id"], CLIENTS[int(pa["prompt_id"].split("-")[1])])
    check(out.get("ok") is True, f"A finished normally: {out}")
    check(A not in main._generation_busy and B in main._generation_busy, "A released, B still busy")
    check(await status_of(gen(B)) == 409, "B still refused while running")
    await finish(pb["prompt_id"], CLIENTS[int(pb["prompt_id"].split("-")[1])])
    await asyncio.sleep(0.02)
    check(idle(), "normal finish: released and closed")

    # Released before the waiter wakes: the next job starts at once
    r = await gen(A)

    async def next_job():
        await main.wait_for_generation(r["prompt_id"], timeout=10)
        return await gen(A)

    task = asyncio.create_task(next_job())
    await asyncio.sleep(0)
    CLIENTS[-1].gate.set()
    r2 = await task
    check(bool(r2.get("prompt_id")), "the next job starts as soon as the waiter wakes")
    await finish(r2["prompt_id"], CLIENTS[-1])

    # Two near-simultaneous calls in one session
    results = await asyncio.gather(gen(A), gen(A), return_exceptions=True)
    ok = [x for x in results if isinstance(x, dict)]
    check(len(ok) == 1 and any(getattr(x, "status_code", 0) == 409 for x in results), f"only one passes: {results}")
    await finish(ok[0]["prompt_id"], CLIENTS[-1])

    # Rejected submission
    MODE["submit"] = "reject"
    code = await status_of(gen(A))
    check(code == 502 and idle(), f"rejected submission: {code}, released and closed")
    MODE["submit"] = "ok"

    # Early failure, before any client
    pod_managers.get(A).state.status = "offline"
    check(await status_of(gen(A)) == 409 and idle(), "no pod: released")
    pod_managers.get(A).state.status = "running"

    # Early failure after reserving (the readiness wait gives up)
    mgr = pod_managers.get(A)
    mgr.state.comfy_ready = False

    async def never_ready(**kw):
        check(A in main._generation_busy, "reserved during the readiness wait")
        return False

    mgr.wait_until_comfy_ready = never_ready
    check(await status_of(gen(A)) == 409 and idle(), "not ready: released")

    # Cancelled while waiting
    async def hang(**kw):
        await asyncio.sleep(30)

    mgr.wait_until_comfy_ready = hang
    task = asyncio.create_task(gen(A))
    await asyncio.sleep(0.02)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    check(idle(), "cancelled generate(): released")
    mgr.state.comfy_ready = True

    # Running task fails, then is cancelled while running
    MODE["listen"] = "fail"
    r = await gen(A)
    out = await finish(r["prompt_id"], CLIENTS[-1])
    await asyncio.sleep(0.02)
    check(out.get("ok") is False and idle(), f"failed execution: {out}")
    MODE["listen"] = "ok"
    await gen(A)
    await asyncio.sleep(0.02)
    for t in list(main._generation_tasks):
        t.cancel()
    await asyncio.sleep(0.05)
    check(idle(), "cancelled while running: released and closed")

    # Cancelled before it begins
    r = await gen(A)
    for t in list(main._generation_tasks):
        t.cancel()
    out = await main.wait_for_generation(r["prompt_id"], timeout=5)
    await asyncio.sleep(0.05)
    check(out.get("ok") is False and idle(), f"cancelled before start: {out} {main._generation_busy}")


async def run_relays_and_events(A: str, B: str) -> None:
    sent: list[dict] = []

    class Socket:
        async def send_text(self, text):
            import json
            sent.append(json.loads(text))

    main._progress_sockets.add(Socket())
    for sid in (A, B):
        with session_ctx.use(sid):
            await main._relay_pod_launch_started("test")
    for sid in (A, B, A):
        with session_ctx.use(sid):
            await main._relay_pod_ready(True)
    ready = [e["data"]["session_id"] for e in sent if e["type"] == "pod_ready"]
    check(ready == [A, B], f"each session's ready is announced once: {ready}")
    with session_ctx.use(A):
        main._launch_relay.stall_files.add("m.safetensors")
    with session_ctx.use(B):
        check(not main._launch_relay.stall_files, "B's stall memory is its own")
        await main._relay_boot_stage(1, "x", "active")
        check(main._launch_relay.pod_ready_announced is False, "a new boot re-arms B")
    with session_ctx.use(A):
        check(main._launch_relay.pod_ready_announced and main._launch_relay.stall_files, "A is untouched by B's boot")

    sent.clear()
    kinds = ("boot_stage", "boot_progress", "live_download", "hosting_progress", "queue_drained",
             "run_estimate", "workflow_accepted")
    with session_ctx.use(B):
        for kind in kinds:
            await main.broadcast({"type": kind, "data": {}})
        await main.broadcast({"type": "queue_drained", "data": {"session_id": A}})
        await main.broadcast({"type": "queue_updated", "data": {"jobs": []}})
    got = [e["data"].get("session_id") for e in sent]
    check(got == [B] * len(kinds) + [A, None], f"stamps: {got}")

    from backend import agent_loop
    real = agent_loop.get_session
    agent_loop.get_session = lambda run_id: type("R", (), {"session_id": A})()
    sent.clear()
    with session_ctx.use(B):
        await main.broadcast({"type": "run_estimate", "data": {"run_id": "r1"}})
    check(sent[0]["data"]["session_id"] == A, "a plan card is stamped with its own session")
    agent_loop.get_session = real
    main._progress_sockets.clear()


async def run_endpoints(A: str, B: str) -> None:
    generation_queue._ensure_worker = lambda *a, **k: None
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test")
    body = {"models": [{"type": "checkpoints", "filename": "m.safetensors"}]}
    for sid in (A, A, B):
        r = await http.post("/api/queue", json={**body, "session_id": sid})
        check(r.status_code == 200, f"queue add: {r.status_code} {r.text}")
    check(r.json()["position"] == 1, f"position counts only B's jobs: {r.json()}")
    r = await http.post("/api/queue", json={**body, "session_id": "ses_nope"})
    check(r.status_code == 404, "unknown session refused on add")
    for url, call in (("/api/queue", http.get), ("/api/queue/clear", http.post), ("/api/queue/cancel-all", http.post)):
        r = await call(url, params={"session_id": "ses_nope"})
        check(r.status_code == 404, f"unknown session refused: {url} {r.status_code}")

    async def jobs(**params):
        return [(j["session_id"], j["status"]) for j in (await http.get("/api/queue", params=params)).json()["jobs"]]

    check(len(await jobs()) == 3 and [s for s, _ in await jobs(session_id=A)] == [A, A], "GET filters by session")
    r = await http.post("/api/queue/cancel-all", params={"session_id": A})
    check(r.status_code == 200 and r.json()["cancelled"] == 2, f"cancel-all A: {r.text}")
    check(await jobs(session_id=B) == [(B, "pending")], f"B untouched: {await jobs()}")
    await http.post("/api/pod/terminate", params={"session_id": A})
    check(await jobs(session_id=B) == [(B, "pending")], "terminating A's pod leaves B's job")
    r = await http.post("/api/queue/clear", params={"session_id": B})
    check(r.json()["removed"] == 0 and len(await jobs()) == 3, "clearing B keeps A's finished jobs")
    r = await http.post("/api/queue/clear", params={"session_id": A})
    check(r.json()["removed"] == 2 and await jobs() == [(B, "pending")], f"clear A: {r.text}")
    await http.aclose()


async def run_tests() -> None:
    a, b = sessions_api._new_session("A"), sessions_api._new_session("B")
    sessions_api._save_unlocked({"version": 1, "active_id": a["id"], "sessions": [a, b]})
    A, B = a["id"], b["id"]
    main.ComfyClient = FakeComfy
    for sid, name in ((A, "podA"), (B, "podB")):
        m = pod_managers.get(sid)
        m.state.pod_id, m.state.status, m.state.comfy_ready = name, "running", True
        m.state.proxy_base_url = "http://" + name
        m.touch_activity = lambda: None
    await run_generate(A, B)
    await run_relays_and_events(A, B)
    for sid in (A, B):
        pod_managers.get(sid).state.pod_id = ""
        pod_managers.get(sid).state.status = "offline"
    await run_endpoints(A, B)


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(run_tests(), 90))
    print(f"offline_parallel_generate: {CHECKS - len(FAILS)}/{CHECKS} checks passed" + ("" if not FAILS else " - FAILED"))
    sys.exit(1 if FAILS else 0)

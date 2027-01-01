"""Offline: two chat sessions' agent runs, run settings, AI configuration and queue jobs never mix.

Temp data folder, fake model, no network, no pod, never touches dist/.
Run: venv/Scripts/python.exe scripts/test/offline_parallel_stage1.py
"""
from __future__ import annotations

import asyncio
import json
import logging
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

TMP = Path(tempfile.mkdtemp(prefix="crd_parallel_"))
from backend import data_paths                                   # noqa: E402
data_paths.data_dir = lambda: TMP                                # before anything reads a data file

import httpx                                                     # noqa: E402
from backend import agent_loop as al, assistant as asst, main, session_ctx, sessions_api  # noqa: E402
from backend.ai_engines import router, store                     # noqa: E402
from backend.generation_queue import generation_queue            # noqa: E402
from backend.runpod_manager import pod_managers                # noqa: E402

logging.getLogger().setLevel(logging.CRITICAL)
FAILS: list[str] = []
CHECKS = 0
EVENTS: list[dict] = []


def check(ok: bool, what: str) -> None:
    global CHECKS
    CHECKS += 1
    if not ok:
        FAILS.append(what)
        print("FAIL:", what)


async def fake_broadcast(event):
    EVENTS.append(event)


async def fake_model(session, user_text):
    return {"reply": "done", "actions": [], "plan": []}


async def until(pred, what: str) -> None:
    for _ in range(300):
        if pred():
            return
        await asyncio.sleep(0.01)
    check(False, "timed out waiting for " + what)


def make_sessions() -> tuple[str, str]:
    cfgs = store.load()["configs"]
    a = sessions_api._new_session("A")
    b = sessions_api._new_session("B")
    a["chat_meta"] = {"ai_config_id": cfgs[0]["id"]}
    b["chat_meta"] = {"ai_config_id": cfgs[1]["id"]}
    sessions_api._save_unlocked({"version": 1, "active_id": a["id"], "sessions": [a, b]})
    return a["id"], b["id"]


PLAN = [{"action": {"type": "set_prompt", "value": "x"}}, {"action": {"type": "set_steps", "value": 4}}]


def waiting(run_id: str) -> bool:
    s = al.get_session(run_id)
    return bool(s and s._form_future is not None)


async def run_tests() -> None:
    main.broadcast = fake_broadcast
    al._call_model = fake_model
    generation_queue._ensure_worker = lambda sid: None
    A, B = make_sessions()
    ids = [c["id"] for c in store.load()["configs"]]

    # AI configuration per session
    with session_ctx.use(A):
        check(router.active_config()["id"] == ids[0], "A uses its own AI configuration")
    with session_ctx.use(B):
        check(router.active_config()["id"] == ids[1], "B uses its own AI configuration")
    check(router.active_config()["id"] == store.active()["id"], "no session -> global AI configuration")

    # Deep code without a session
    for name, fn in (("form state", lambda: al.S.server_form_state), ("queue size", lambda: al.set_expected_queue_size(2)),
                     ("reset", al.reset_agent_context)):
        try:
            fn()
            check(False, f"{name} without a session must raise")
        except session_ctx.MissingSession:
            check(True, name)

    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test")

    # Chat endpoints bind their session (interleaved), launch prefs stay apart
    seen: dict[str, list] = {}

    async def fake_chat(msg, *a, **k):
        await asyncio.sleep(0.05)
        seen[msg] = [session_ctx.current(), al.S.server_user_gpu_id]
        return {"reply": "ok"}

    async def fake_stream(msg, *a, **k):
        await asyncio.sleep(0.05)
        yield {"type": "done", "sid": session_ctx.current(), "gpu": al.S.server_user_gpu_id}

    asst.chat, asst.chat_stream = fake_chat, fake_stream
    r = await asyncio.gather(*(http.post("/api/assistant/chat", json={"message": f"m{n}", "session_id": sid,
                                                                      "launch_prefs": {"user_gpu_id": f"gpu{n}"}})
                               for n, sid in (("A", A), ("B", B))))
    check([x.status_code for x in r] == [200, 200], f"chat replies 200: {[x.text[:200] for x in r]}")
    check(seen.get("mA") == [A, "gpuA"] and seen.get("mB") == [B, "gpuB"], f"chat turns keep their session/prefs: {seen}")
    r = await asyncio.gather(*(http.post("/api/assistant/chat/stream", json={"message": "s", "session_id": sid}) for sid in (A, B)))
    done = [json.loads(x.text.split("data: ", 1)[1].split("\n")[0]) for x in r]
    check([(d["sid"], d["gpu"]) for d in done] == [(A, "gpuA"), (B, "gpuB")], f"stream turns keep their session: {done}")
    check((await http.post("/api/assistant/chat", json={"message": "x", "session_id": "ses_nope"})).status_code == 404, "unknown session -> 404")
    await http.post("/api/assistant/chat", json={"message": "empty"})
    check(seen["empty"][0] == A, "empty session id -> saved active session")

    # Two agent runs, interleaved
    for sid, tag in ((A, "a"), (B, "b")):
        with session_ctx.use(sid):
            asst.A.last_plan_extras = {"script": tag}
    ra = (await http.post("/api/agent/start", json={"goal": "ga", "plan": PLAN, "session_id": A, "user_gpu_id": "gpuA"})).json()
    rb = (await http.post("/api/agent/start", json={"goal": "gb", "plan": PLAN, "session_id": B, "user_gpu_id": "gpuB"})).json()
    check(ra.get("session_id") == A and rb.get("session_id") == B, f"start reply names the session: {ra} {rb}")
    ida, idb = ra["run_id"], rb["run_id"]
    await until(lambda: waiting(ida) and waiting(idb), "both runs waiting for a form ack")
    check(al.get_session(ida).plan_extras == {"script": "a"} and al.get_session(idb).plan_extras == {"script": "b"}, "plan extras stay apart")
    await http.post(f"/api/agent/{idb}/form-result", json={"result": "ok", "form_state": {"prompt": "from B"}})
    await http.post(f"/api/agent/{ida}/form-result", json={"result": "ok", "form_state": {"prompt": "from A"}})
    check(al.S.peek(A, "server_form_state") == {"prompt": "from A"} and al.S.peek(B, "server_form_state") == {"prompt": "from B"}, "form state stays apart")
    check(al.S.peek(A, "server_user_gpu_id") == "gpuA" and al.S.peek(B, "server_user_gpu_id") == "gpuB", "GPU choice stays apart")
    check(al.get_session(ida).status != "cancelled", "starting B did not cancel A")
    runs = (await http.get("/api/agent/runs", params={"session_id": B})).json()["runs"]
    check([x["run_id"] for x in runs] == [idb], f"runs filter: {runs}")
    check((await http.get(f"/api/agent/status/{ida}")).json().get("session_id") == A, "status names the session")

    # Clear in A leaves B's run and state
    await until(lambda: waiting(ida) and waiting(idb), "second form step")
    r = await http.post("/api/assistant/clear-context", json={"session_id": A})
    check(r.status_code == 200 and r.json()["sessions"] == [A], f"clear answers for A only: {r.text}")
    check(al.S.peek(A, "server_form_state") == {} and al.S.peek(B, "server_form_state") == {"prompt": "from B"}, "clear in A keeps B's form state")
    check(waiting(idb) and al.get_session(idb).status != "cancelled", "B's run still alive after clear in A")
    with session_ctx.use(B):
        check(asst.A.last_plan_extras == {"script": "b"}, "B's plan extras intact")
    await http.post(f"/api/agent/{ida}/cancel")
    check(waiting(idb) and al.get_session(idb).status != "cancelled", "cancelling A keeps B")
    await http.post(f"/api/agent/{idb}/form-result", json={"result": "ok"})
    await until(lambda: al.get_session(idb) is None and al.get_session(ida) is None, "runs to end")
    agent_events = [e for e in EVENTS if str(e.get("type")).startswith("agent_")]
    wrong = [e["type"] for e in agent_events
             if e["data"].get("session_id") != (A if e["data"].get("run_id") == ida else B)]
    check(bool(agent_events) and not wrong, f"every agent event names its session: {wrong}")

    # Queue jobs carry their session and the worker runs as it
    for sid, prompt in ((A, "ja"), (B, "jb")):
        with session_ctx.use(sid):
            await generation_queue.add_job(source="ai", models=[], params={"prompt": prompt}, recipe_id="r")
    ran: list = []

    async def fake_process(job):
        ran.append((job.params["prompt"], session_ctx.current(), al.S.server_user_gpu_id))
        job.status = "done"

    async def no_join(job):
        return None

    generation_queue._process_job, generation_queue._maybe_join_scene_group = fake_process, no_join
    with session_ctx.use(A):   # even when the worker is started from A's turn
        del generation_queue._ensure_worker
        for sid in (A, B):
            generation_queue._ensure_worker(sid)
    await until(lambda: len(ran) == 2, "both jobs")
    await generation_queue.stop_workers()
    check([(p, s) for p, s, _ in ran] == [("ja", A), ("jb", B)], f"worker runs each job as its session: {ran}")
    check([j["session_id"] for j in generation_queue.list_jobs()][-2:] == [A, B], "job dicts carry session_id")

    # Pod ended: only the named session is reset; deleting a session drops its state
    for sid in (A, B):
        with session_ctx.use(sid):
            al.S.server_workflow_id = "wf"
    r = await http.post("/api/assistant/clear-context", json={"reason": "pod_ended", "session_id": B})
    check(r.json()["sessions"] == [B] and al.S.peek(A, "server_workflow_id") == "wf" and al.S.peek(B, "server_workflow_id") == "", f"pod end resets the named session only: {r.text}")
    await http.delete(f"/api/sessions/{B}")
    check(B not in al.S.session_ids() and A in al.S.session_ids(), "delete drops that session's state only")
    await http.aclose()


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(run_tests(), 90))
    check(not pod_managers.live(), "no pod was touched")
    print(f"offline_parallel_stage1: {CHECKS - len(FAILS)}/{CHECKS} checks passed" + ("" if not FAILS else " - FAILED"))
    sys.exit(1 if FAILS else 0)

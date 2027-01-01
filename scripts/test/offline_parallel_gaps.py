"""Offline: the gaps of per-session replies (plan writer, plan record, model choice, events, live info).

Temp data folder, fakes, no network, no pod, never touches dist/.
Run: venv/Scripts/python.exe scripts/test/offline_parallel_gaps.py
"""
from __future__ import annotations

import asyncio
import json
import logging
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

TMP = Path(tempfile.mkdtemp(prefix="crd_gaps_"))
from backend import data_paths                                   # noqa: E402
data_paths.data_dir = lambda: TMP                                # before anything reads a data file

from fastapi import HTTPException                                # noqa: E402
from backend import agent_loop as al, ai_config_api, assistant as asst, main, session_ctx, sessions_api, turn_guard  # noqa: E402
from backend import nano_banana_browser                          # noqa: E402
from backend.ai_engines import router, store                     # noqa: E402
from backend.generation_queue import GenerationJob, generation_queue  # noqa: E402

logging.getLogger().setLevel(logging.CRITICAL)
FAILS: list[str] = []
CHECKS = 0


def check(ok: bool, what: str) -> None:
    global CHECKS
    CHECKS += 1
    if not ok:
        FAILS.append(what)
        print("FAIL:", what)


SENT: dict[str, list[str]] = {}      # session -> model of each request sent
SEEN: dict[str, list[str]] = {}      # session -> model the turn reports while streaming
DURING = []                          # run once in the middle of a turn


class FakeResponse:
    status_code = 200

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def aiter_lines(self):
        for piece in ("one ", "two ", "three"):
            await asyncio.sleep(0.01)
            if DURING:
                DURING.pop()()
            SEEN.setdefault(session_ctx.current(), []).append(asst.get_active_model())
            yield "data: " + json.dumps({"choices": [{"delta": {"content": piece}}]})
        yield "data: [DONE]"


class FakeClient:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def stream(self, *a, **k):
        SENT.setdefault(session_ctx.current(), []).append(k["json"]["model"])
        return FakeResponse()


async def _none(*a, **k):
    return None


async def _empty(*a, **k):
    return ""


def install_fakes() -> None:
    router.make_client = lambda *a, **k: FakeClient()
    router.needs_openrouter_key = lambda: False

    async def provider(*a, **k):
        sel = k.get("selection") or asst.get_active_selection()
        return {}, {"endpoint": sel.get("provider") or "", "mode": sel.get("mode")}
    asst._resolve_provider_for_request = provider
    asst._attached_app_state = _empty
    asst._early_pod_turn_end_safe = _none
    asst._resolve_plan_writer = lambda: (False, None, False)
    asst._find_nano_banana_config = lambda: None
    asst._record_call_usage = lambda *a, **k: None
    generation_queue._ensure_worker = lambda: None


def make_sessions() -> tuple[str, str, str, str]:
    ids = []
    for name, model in (("cfg-a", "vendor/model-a"), ("cfg-b", "vendor/model-b")):
        role = {"engine": "openrouter", "model": model}
        ids.append(store.upsert({"name": name, "thinking": role, "looking": dict(role)})["id"])
    a, b = sessions_api._new_session("A"), sessions_api._new_session("B")
    a["chat_meta"], b["chat_meta"] = {"ai_config_id": ids[0]}, {"ai_config_id": ids[1]}
    sessions_api._save_unlocked({"version": 1, "active_id": a["id"], "sessions": [a, b]})
    return a["id"], b["id"], ids[0], ids[1]


async def plan_writer(A, B, ca, cb) -> None:
    seen = {}

    async def fake(message, history, context, stage1_reply, original_request):
        await asyncio.sleep(0.01)
        seen[message] = (session_ctx.current(), router.active_config()["id"])
        return {"ok": True}
    real, asst.chat_plan_writer_followup = asst.chat_plan_writer_followup, fake
    await asyncio.gather(main.assistant_plan_writer_chat({"message": "ma", "session_id": A}),
                         main.assistant_plan_writer_chat({"message": "mb", "session_id": B}))
    check(seen.get("ma") == (A, ca) and seen.get("mb") == (B, cb), f"plan writer runs as its session: {seen}")
    try:
        await main.assistant_plan_writer_chat({"message": "x", "session_id": "nope"})
        check(False, "unknown session is refused")
    except HTTPException as exc:
        check(exc.status_code == 404, "unknown session -> 404")
    asst.chat_plan_writer_followup = real


PLAN = [{"action": {"type": "set_prompt", "value": "x"}}, {"action": {"type": "generate"}}]
HIST = [{"role": "user", "content": "make it"},
        {"role": "assistant", "content": "```app-plan\n" + json.dumps({"plan": PLAN}) + "\n```"}]


def note(sid: str) -> str:
    with session_ctx.use(sid):
        return turn_guard.plan_states_note(HIST).rsplit(": ", 1)[-1]


def plan_record(A, B) -> None:
    with session_ctx.use(A):
        turn_guard.record_plan("make it", PLAN)
    with session_ctx.use(B):
        turn_guard.record_plan("make it", PLAN)
    with session_ctx.use(A):                     # A starts although B's identical plan is newer
        turn_guard.run_started("make it", PLAN, "run-a")
    entries = {e["session_id"]: e for e in turn_guard._load()}
    check(entries[A]["run_id"] == "run-a" and entries[B]["run_status"] == "not run", "run_started marks only its session")
    check(note(B) == "not run", f"B's plan stays not run: {note(B)}")
    with session_ctx.use(B):
        turn_guard.run_started("make it", PLAN, "run-b")
    turn_guard.run_status("run-b", "failed")
    generation_queue._jobs.append(GenerationJob(job_id="ja", run_id="run-a", session_id=A, status="generating"))
    generation_queue._jobs.append(GenerationJob(job_id="stray", run_id="run-a", session_id=B, status="failed"))
    check(note(A).startswith("running (0 of 1"), f"A sees only its own job: {note(A)}")
    check(note(B).startswith("failed"), f"B sees its own state: {note(B)}")
    generation_queue._jobs.clear()
    old = {"request": "make it", "types": ["set_prompt", "generate"], "ts": 1, "boot": "old", "run_id": "r0",
           "run_status": "cancelled", "jobs": {}}
    turn_guard._save([old])
    check(note(A) == "cancelled" and note(B) == "cancelled", "records without a session still count for every chat")
    with session_ctx.use(A):
        turn_guard.record_plan("make it", PLAN)
    turn_guard._save(turn_guard._load()[::-1])   # the old record now looks newest
    check(note(A) == "not run" and note(B) == "cancelled", "own record beats an old unnamed one")


async def model_choice(A, B, ca, cb) -> None:
    async def turn(sid):
        session_ctx.bind(sid)
        async for evt in asst.chat_stream("hi", []):
            if evt["type"] == "error":
                FAILS.append(evt["message"])

    store.set_active(cb)
    asst.set_active_selection("vendor/model-b", "pinned", "prov/x")
    DURING.append(lambda: asst.set_active_selection("vendor/model-c"))   # the selector changes mid-turn
    await asyncio.gather(turn(A), turn(B))
    check(SENT[A] == ["vendor/model-a"], f"A sends its own model: {SENT[A]}")
    check(SENT[B] == ["vendor/model-b"], f"B sends the selector's model: {SENT[B]}")
    check(set(SEEN[A]) == {"vendor/model-a"}, f"A reports one model all turn: {SEEN[A]}")
    check(set(SEEN[B]) == {"vendor/model-b"}, f"B keeps its model after the selector changed: {SEEN[B]}")
    check(asst.get_active_model() == "vendor/model-c", "no session -> the selector")
    saved = json.loads((TMP / "assistant_selection.json").read_text(encoding="utf-8"))
    check(saved["model"] == "vendor/model-c", "the saved default is the selector's")
    with session_ctx.use(B):                     # B's config is still the switched-on one
        check(asst.get_active_model() == "vendor/model-c", "switched-on configuration follows the selector")
    store.set_active(ca)
    with session_ctx.use(B):
        sel = asst.get_active_selection()
        check((sel["model"], sel["mode"], sel["provider"]) == ("vendor/model-b", "pinned", "prov/x"), f"B keeps its pin: {sel}")


class FakeSocket:
    def __init__(self):
        self.events: list[dict] = []

    async def send_text(self, text):
        self.events.append(json.loads(text))


async def events(A, B) -> None:
    sock = FakeSocket()
    main._progress_sockets.add(sock)
    main._fire_listeners_for_event = lambda e: None

    async def send(sid, kind, data):
        if sid:
            session_ctx.bind(sid)
        await asyncio.sleep(0.005)
        await main.broadcast({"type": kind, "data": data})
    mine = {"x": 1}
    await asyncio.gather(send(A, "generation_done", mine), send(B, "generation_error", {"y": 1}),
                         send(A, "queue_updated", {"jobs": []}), send("", "generation_warning", {}),
                         send(A, "nano_banana_job_status", {"session_id": B}))
    got = {e["type"]: e["data"] for e in sock.events}
    check(got["generation_done"].get("session_id") == A and got["generation_error"].get("session_id") == B, "job events name their session")
    check("session_id" not in mine, "the caller's dict is not changed")
    check("session_id" not in got["queue_updated"] and "session_id" not in got["generation_warning"], "no guessing")
    check(got["nano_banana_job_status"]["session_id"] == B, "a given session id is never overwritten")

    sock.events.clear()
    al.POD_OWNER = al.EARLY_OWNER = B
    await send(A, "pod_ready", {})
    await send(A, "pod_launch_started", {})
    check([e["data"].get("session_id") for e in sock.events] == [B, A], "pod events: owner / launching session")
    al.POD_OWNER = al.EARLY_OWNER = ""

    # a retried Nano Banana job: its callbacks arrive on a plain thread
    class Sub:
        def enqueue(self, prompt, user_request, aspect_ratio, model, plan_index, on_image_done, on_job_failed, on_status):
            def run():
                on_status({"job_id": "n1", "stage": "working"})
                on_job_failed({"job_id": "n1", "error": "no"})
                on_image_done({"files": []})
            t = threading.Thread(target=run)
            t.start()
            t.join()
            return "n1"
    nano_banana_browser.get_nano_banana_subagent = lambda: Sub()
    main._start_warm_new_outputs = lambda s: None
    generation_queue._jobs.append(GenerationJob(job_id="q1", source="nano_banana", session_id=B, status="failed"))
    sock.events.clear()
    await main.nano_banana_retry({"prompt": "p", "queue_job_id": "q1", "session_id": A})
    await asyncio.sleep(0.1)
    nb = [e for e in sock.events if e["type"] != "queue_updated"]
    check(len(nb) == 4 and all(e["data"].get("session_id") == B for e in nb),
          f"retry events carry the job's session: {[(e['type'], e['data'].get('session_id')) for e in nb]}")

    sock.events.clear()
    generation_queue._jobs.append(GenerationJob(job_id="g", session_id=B, params={"scene_group": "g1"}))
    await generation_queue.approve_still_group("g1")
    check(sock.events[-1]["data"].get("session_id") == B, "still approval names the waiting session")
    main._progress_sockets.discard(sock)


async def live_info(A, B) -> None:
    la, lb = await ai_config_api.live("", A), await ai_config_api.live("", B)
    check((la["active"]["model"], lb["active"]["model"]) == ("vendor/model-a", "vendor/model-b"), "live shows that session's configuration")
    dflt = await ai_config_api.live("", "")
    check(dflt["active"]["model"] == "vendor/model-a" and set(dflt) == set(la), "no id -> the saved active session, same fields")
    try:
        await ai_config_api.live("", "nope")
        check(False, "live refuses an unknown session")
    except HTTPException as exc:
        check(exc.status_code == 404, "live: 404")
    with session_ctx.use(A):
        al.S.active_run_id = "run-a"
        asst.set_last_generation_error("a broke")
        logging.getLogger("GapsA").warning("line of a")
    plain = await main.debug_state("")
    sa, sb = await main.debug_state(A), await main.debug_state(B)
    check("session" not in plain and set(plain) <= set(sa), "debug state without id is as before")
    check(sa["session"]["active_run_id"] == "run-a" and sa["session"]["last_generation_error"] == "a broke", "debug: A's state")
    check(sb["session"]["active_run_id"] == "" and sb["session"]["last_generation_error"] == "", "debug: B's state is B's")


async def run_tests() -> None:
    install_fakes()
    A, B, ca, cb = make_sessions()
    await plan_writer(A, B, ca, cb)
    plan_record(A, B)
    await model_choice(A, B, ca, cb)
    store.set_active(ca)
    await events(A, B)
    await live_info(A, B)


asyncio.run(run_tests())
print(f"offline_parallel_gaps: {CHECKS} checks,", "PASS" if not FAILS else f"FAIL ({len(FAILS)}) {FAILS}")
sys.exit(1 if FAILS else 0)

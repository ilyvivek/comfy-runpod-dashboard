"""Offline: two chat sessions' replies, logs and plan extras never mix; the refusal code.

No network, no dist writes. Run: venv/Scripts/python.exe scripts/test/offline_parallel_assistant.py
"""
from __future__ import annotations

import asyncio
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend import assistant as asst          # noqa: E402
from backend import session_ctx, turn_guard    # noqa: E402

CODE = asst.REFUSAL_CODE
log = logging.getLogger("offline_parallel")
logging.getLogger().setLevel(logging.INFO)
FAILS: list[str] = []


def check(ok: bool, what: str) -> None:
    if not ok:
        FAILS.append(what)
        print("FAIL:", what)


SCRIPTS: dict[str, list[list[str]]] = {}   # session -> pieces of each model request


class FakeResponse:
    status_code = 200

    def __init__(self, pieces):
        self.pieces = pieces

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def aiter_lines(self):
        for piece in self.pieces:
            await asyncio.sleep(0.005)          # lets the other session's turn run
            log.info("piece for %s", session_ctx.current())
            yield "data: " + json.dumps({"choices": [{"delta": {"content": piece}}]})
        yield "data: [DONE]"


class FakeClient:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def stream(self, *a, **k):
        return FakeResponse(SCRIPTS[session_ctx.current()].pop(0))


async def _none(*a, **k):
    return None


async def _empty(*a, **k):
    return ""


async def _provider(*a, **k):
    return {}, {"endpoint": "", "mode": "auto"}


def install_fakes() -> None:
    asst._ai_router.make_client = lambda *a, **k: FakeClient()
    asst._ai_router.needs_openrouter_key = lambda: False
    asst._ai_router.active_config = lambda: {"thinking": {"engine": "openrouter", "model": ""}}
    asst._resolve_provider_for_request = _provider
    asst._attached_app_state = _empty
    asst._early_pod_turn_end_safe = _none
    asst._resolve_plan_writer = lambda: (False, None, False)
    asst._find_nano_banana_config = lambda: None
    asst._record_call_usage = lambda *a, **k: None
    turn_guard.record_plan = lambda *a, **k: None       # writes a file
    turn_guard.plan_states_note = lambda hist: ""


async def turn(sid: str, requests: list[list[str]], conversation: str = "") -> tuple[str, dict]:
    session_ctx.bind(sid)                                # each task has its own context
    SCRIPTS[sid] = [list(r) for r in requests]
    shown, done = "", {}
    async for evt in asst.chat_stream("hi " + sid, [], conversation_id=conversation):
        if evt["type"] == "content":
            shown += evt["delta"]
        elif evt["type"] == "done":
            done = evt
        elif evt["type"] == "error":
            FAILS.append(f"{sid}: {evt['message']}")
    return shown, done


async def main() -> None:
    install_fakes()
    plan = lambda who: '```app-plan\n{"script": "%s", "plan": [{"step": 1, "action": {"type": "set_prompt", "value": "x"}}]}\n```' % who
    log.info("shared startup line")
    (sa, da), (sb, db) = await asyncio.gather(
        turn("A", [["Alpha ", "reply ", plan("alpha")]], "conv-a"),
        turn("B", [["  [[DEC", "LIN", "ED]]", " \n", "Bravo ", "no."]], "conv-b"),
    )
    check("Alpha" in da["reply"] and "Bravo" not in sa + da["raw_reply"], "A's reply is its own")
    check("Bravo" in db["reply"] and "Alpha" not in sb, "B's reply is its own")
    check("DECL" not in sb + db["reply"] + db["raw_reply"], f"code split over pieces never shown: {sb!r}")
    check(db["refused"] and db["refusal_source"] == "code", "code on request 1 counts")
    check(not da["refused"] and da["refusal_source"] == "", "A is not refused")
    for sid, other, extras, conv in (("A", "B", "alpha", "conv-a"), ("B", "A", None, "conv-b")):
        with session_ctx.use(sid):
            logs = "\n".join(asst.get_recent_logs(200))
            check(f"piece for {sid}" in logs and f"piece for {other}" not in logs, f"{sid}: own log lines only")
            check("shared startup line" in logs, f"{sid}: sees the no-session line")
            check(asst.last_plan_extras().get("script") == extras, f"{sid}: plan extras")
            check(asst.active_conversation_id() == conv, f"{sid}: conversation id")
    # order of own and shared lines, clear in one session only
    with session_ctx.use("A"):
        log.info("A-first")
    log.info("shared-second")
    with session_ctx.use("A"):
        tail = [l.split(": ")[-1] for l in asst.get_recent_logs(2)]
        check(tail == ["A-first", "shared-second"], f"merged by time: {tail}")
        asst.clear_recent_logs()
        check("shared startup line" not in "\n".join(asst.get_recent_logs(200)), "A cleared")
    with session_ctx.use("B"):
        check("shared startup line" in "\n".join(asst.get_recent_logs(200)), "B keeps its log after A's clear")
    # generation error
    asst.set_last_generation_error("queue failed")       # no session: must not raise
    with session_ctx.use("A"):
        check(asst.get_last_generation_error() == "queue failed", "shared error seen")
        asst.set_last_generation_error("")
        check(asst.get_last_generation_error() == "", "session clear wins when newer")
        asst.set_last_generation_error("a only")
    with session_ctx.use("B"):
        check(asst.get_last_generation_error() == "queue failed", "A's error is not B's")

    shown, done = await turn("C", [["Sorry, I cannot do that."]])
    check(not done["refused"], "phrase check keeps its request-number limit")
    check(asst._refusal_source("Sorry, I cannot do that.", False, 3, False) == "phrase", "phrase backup")
    for pieces in (["[", "[", "note]] text"], ["[[DECL"], ["[[DECLINE", "R]] x"], ["  ", "plain"]):
        shown, done = await turn("D", [pieces])
        whole = "".join(pieces)
        check(shown == whole and not done["refused"], f"normal text intact: {whole!r} -> {shown!r}")
    shown, done = await turn("E", [[CODE, " Here it is.\n", plan("echo")]])
    check(CODE not in shown + done["reply"] + done["raw_reply"], "code + plan: stripped")
    check(not done["refused"] and len(done["plan"]) == 1, "code + plan: plan kept, not refused")
    shown, done = await turn("F", [[CODE]])
    check(shown == "" and done["reply"] == "" and done["refused"], "code alone: refused, no empty-reply retry")


asyncio.run(main())
print("offline_parallel_assistant:", "PASS" if not FAILS else f"FAIL ({len(FAILS)}) {FAILS}")
sys.exit(1 if FAILS else 0)

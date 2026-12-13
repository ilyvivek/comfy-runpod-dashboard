"""CASES: batch1213_g_history_cache_live

LIVE, no pod: two short, non-generating chat turns in ONE conversation through the real
streaming chat endpoint (a few cents of AI cost; no image, no pod). Proves for the stepped
history window (prompt caching, 2026-12-13):
  1 each turn logs the "History window: sending messages X..Y of Z" line
  2 the 2nd turn's FIRST call is served mostly from the provider's cache (the 1st turn's
    prompt prefix is reused). If the provider reports no caching at all the check says
    INCONCLUSIVE (it passes, with that word in the evidence) — it cannot judge the provider.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1213_g_history_cache_live
"""
from __future__ import annotations

import asyncio
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import ROOT, app_base, count_lines, stream_chat, usage_rows_since  # noqa: E402

name = "batch1213_g_history_cache_live"
LABEL = "batch1213_g"
Q1 = "In one short sentence, what is a seed in image generation? Just answer, do not plan anything."
Q2 = "Thanks. In one short sentence, what does CFG do? Just answer, do not plan anything."


def _ledger() -> Path:
    return ROOT / "dist" / "assistant-usage.jsonl"


async def setup(harness: dict) -> None:
    harness["g"] = {"conv": str(uuid.uuid4()), "ledger_skip": count_lines(_ledger()), "log_skip": len(harness["log_watcher"].raw_lines)}
    harness["default_model"] = aflow.read_default_model(harness)
    harness["http_post"]("/api/assistant/model", {"model": harness["default_model"]})  # setup only: same model the env file names


async def teardown(harness: dict) -> None:
    await aflow.standard_teardown(harness, LABEL)


async def _turn(harness: dict, msg: str, history: list) -> dict:
    g = harness["g"]
    res = await asyncio.wait_for(asyncio.to_thread(stream_chat, app_base(harness), msg, history, g["conv"], 200.0), timeout=230.0)
    return res


async def _check_turn1(harness: dict) -> dict:
    g = harness["g"]
    res = await _turn(harness, Q1, [])
    d = res["done"]
    if not d or res["error"]:
        return {"ok": False, "evidence": f"turn 1 failed: {res['error'] or 'no done event'} after {res['seconds']:.0f}s"}
    g["a1"] = str(d.get("reply") or "")
    await asyncio.sleep(1.0)
    lines = [l for l in harness["log_watcher"].raw_lines[g["log_skip"]:] if "History window: sending messages" in l]
    if len(lines) != 1:
        return {"ok": False, "evidence": f"expected 1 'History window' log line for turn 1, found {len(lines)}"}
    g["win1"] = lines[0].strip()[-120:]
    return {"ok": True, "evidence": f"turn 1 answered in {res['seconds']:.0f}s ({len(g['a1'])} chars); log: ...{g['win1']}"}


async def _check_turn2_cached(harness: dict) -> dict:
    g = harness["g"]
    if not g.get("a1"):
        return {"ok": False, "evidence": "turn 1 gave no reply, cannot run turn 2"}
    await asyncio.sleep(3.0)  # let the ledger rows for turn 1 land
    history = [{"role": "user", "content": Q1}, {"role": "assistant", "content": g["a1"]}]
    log_before = len(harness["log_watcher"].raw_lines)
    res = await _turn(harness, Q2, history)
    if not res["done"] or res["error"]:
        return {"ok": False, "evidence": f"turn 2 failed: {res['error'] or 'no done event'}"}
    await asyncio.sleep(4.0)
    win = [l for l in harness["log_watcher"].raw_lines[log_before:] if "History window: sending messages" in l]
    if len(win) != 1 or "of 2" not in win[0]:
        return {"ok": False, "evidence": f"turn 2 should log one History window line 'of 2', got: {[w.strip()[-110:] for w in win]}"}
    rows = [r for r in usage_rows_since(_ledger(), g["ledger_skip"])
            if r.get("conversation_id") == g["conv"] and r.get("record_type") == "request" and isinstance(r.get("tokens"), dict)]
    by_turn: dict[str, list[dict]] = {}
    for r in rows:
        by_turn.setdefault(str(r.get("turn_id")), []).append(r)
    if len(by_turn) < 2:
        return {"ok": False, "evidence": f"expected ledger rows for 2 turns of this conversation, found {len(by_turn)} turn(s) / {len(rows)} row(s)"}
    turns = list(by_turn.values())
    t1_first, t2_first = turns[0][0]["tokens"], turns[1][0]["tokens"]
    p1 = int(t1_first.get("prompt_tokens") or 0)
    c2 = int(t2_first.get("cached_tokens") or 0)
    p2 = int(t2_first.get("prompt_tokens") or 0)
    if p1 <= 0 or p2 <= 0:
        return {"ok": False, "evidence": f"ledger has no prompt token counts: turn1={t1_first}, turn2={t2_first}"}
    if c2 == 0 and int(t1_first.get("cached_tokens") or 0) == 0:
        return {"ok": True, "evidence": f"INCONCLUSIVE: the provider reported 0 cached tokens on both turns (turn 1 prompt {p1}, turn 2 first call prompt {p2}) — it did not cache at all, so the window cannot be judged. Window line: ...{win[0].strip()[-90:]}"}
    ratio = c2 / p1
    if ratio < 0.85:
        return {"ok": False, "evidence": f"turn 2's first call cached only {c2} tokens; turn 1's whole prompt was {p1} ({ratio:.0%}, need >= 85%). Turn 2 prompt {p2}."}
    return {"ok": True, "evidence": f"turn 2's first call: {c2} of {p2} prompt tokens cached = {ratio:.0%} of turn 1's {p1}-token prompt reused. Window line: ...{win[0].strip()[-90:]}"}


checks = [
    {"name": "B: turn 1 (no history) answers and logs its History window line", "fn": _check_turn1},
    {"name": "B: turn 2's first call is served from the provider cache and logs its window line", "fn": _check_turn2_cached},
]

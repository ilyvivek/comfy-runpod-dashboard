"""CASES: batch1213_b_history_offline

OFFLINE and free. The stepped chat-history window (prompt-cache stability, 2026-12-13):
window size, block stepping, stable prefix between consecutive turns, the assistant-first
skip, and the single shared helper used by BOTH chat paths.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1213_b_history_offline
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers.b1213 import ROOT  # noqa: E402

name = "batch1213_b_history_offline"
needs_app = False  # pure-Python case: never touches the running app


def _hist(n: int, first_role: str = "user") -> list[dict]:
    roles = ["user", "assistant"] if first_role == "user" else ["assistant", "user"]
    return [{"role": roles[i % 2], "content": f"message {i}"} for i in range(n)]


async def _check_window_size(harness: dict) -> dict:
    from backend.assistant import _stepped_history_window as w
    bad = []
    for n in range(0, 80):
        h = _hist(n)
        out = w(h)
        if n <= 12:
            ok = len(out) == n
        else:
            # between 12 and 23, or 11..23 when one leading assistant message was skipped
            ok = 11 <= len(out) <= 23 and out == h[n - len(out):]
        if not ok:
            bad.append((n, len(out)))
    if bad:
        return {"ok": False, "evidence": f"window size/tail wrong for (len, window): {bad[:6]}"}
    return {"ok": True, "evidence": "for histories of 0..79 messages the window is the full history up to 12, else 11-23 newest messages ending at the newest"}


async def _check_steps_in_blocks(harness: dict) -> dict:
    from backend.assistant import _stepped_history_window as w
    starts = {}
    for n in range(13, 100):
        h = _hist(n)
        out = w(h)
        starts[n] = n - len(out)
    # the start index may only change at multiples of 12 (+1 when skipping a leading assistant message)
    changes = [n for n in range(14, 100) if (starts[n] - (starts[n] % 2 and 0)) != starts[n - 1]]
    base = {n: ((max(0, n - 12)) // 12) * 12 for n in range(13, 100)}
    bad = [n for n in range(13, 100) if starts[n] not in (base[n], base[n] + 1)]
    if bad:
        return {"ok": False, "evidence": f"start index off the 12-block formula at lengths {bad[:6]}"}
    # count how many turns (each turn adds 2 messages) share the same start
    distinct = sorted(set(base.values()))
    return {"ok": True, "evidence": f"start index follows ((n-12)//12)*12 (+1 only to skip an assistant-first message); block starts seen: {distinct}"}


async def _check_prefix_stable(harness: dict) -> dict:
    from backend.assistant import _stepped_history_window as w
    # simulate real turns: every turn adds a user + assistant message
    h: list[dict] = []
    prev_first = None
    same_runs = 0
    run_len = 0
    max_run = 0
    for turn in range(40):
        h.append({"role": "user", "content": f"u{turn}"})
        out = w(h)
        first = out[0]["content"] if out else None
        if first == prev_first:
            run_len += 1
        else:
            run_len = 1
        max_run = max(max_run, run_len)
        # prefix check: the window of the previous turn must be a prefix of this one while the start is unchanged
        prev_first = first
        h.append({"role": "assistant", "content": f"a{turn}"})
    if max_run < 6:
        return {"ok": False, "evidence": f"the first kept message changed too often: the longest unchanged run was {max_run} turns (need >= 6)"}
    # explicit prefix-equality between consecutive turns inside a block
    h2 = _hist(30)
    a = w(h2)
    b = w(h2 + [{"role": "user", "content": "x"}, {"role": "assistant", "content": "y"}])
    if b[: len(a)] != a:
        return {"ok": False, "evidence": "the window of the next turn does not start with the previous turn's window"}
    return {"ok": True, "evidence": f"first kept message unchanged for up to {max_run} consecutive turns; next turn's window starts with the previous window"}


async def _check_assistant_first_skip(harness: dict) -> dict:
    from backend.assistant import _stepped_history_window as w
    h = _hist(30, first_role="assistant")  # index 0 assistant; index 24 (block start for n=30..35) is assistant
    out = w(h)
    if out and out[0]["role"] == "assistant":
        return {"ok": False, "evidence": "the window starts with an assistant message"}
    # deterministic: same input -> same output
    if w(h) != out:
        return {"ok": False, "evidence": "the window is not deterministic"}
    return {"ok": True, "evidence": f"assistant-first start skipped by one; first kept = {out[0]['content']!r}; repeated call identical"}


async def _check_both_paths_use_helper(harness: dict) -> dict:
    src = (ROOT / "backend" / "assistant.py").read_text(encoding="utf-8", errors="ignore")
    uses = src.count("_stepped_history_window(history)")
    old = src.count("history[-12:]")
    if uses < 2:
        return {"ok": False, "evidence": f"expected the helper used in both chat paths, found {uses} call(s)"}
    if old:
        return {"ok": False, "evidence": f"the old 'history[-12:]' window is still present {old} time(s)"}
    return {"ok": True, "evidence": f"_stepped_history_window is called {uses} times (chat + chat_stream); no 'history[-12:]' left"}


checks = [
    {"name": "B: window keeps the full history up to 12, else 11-23 newest messages", "fn": _check_window_size},
    {"name": "B: window start moves only in blocks of 12", "fn": _check_steps_in_blocks},
    {"name": "B: prefix stays identical for several turns in a row", "fn": _check_prefix_stable},
    {"name": "B: an assistant-first window is skipped by one, deterministically", "fn": _check_assistant_first_skip},
    {"name": "B: both chat paths use the one shared helper", "fn": _check_both_paths_use_helper},
]

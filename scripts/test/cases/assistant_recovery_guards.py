"""CASES: assistant_recovery_guards

Source-level guards for the four recovery fixes made after the Gemma-4
incident (2026-11-02). No app, no pod, no network: these import the real
backend modules, exercise the pure helpers, and assert the recovery-loop
structure that the fix depends on.

  Fix 1 — _normalize_plan_steps REJECTS a set_prompt / set_negative_prompt
          step that carries NO text (it used to RUN and CLEAR the prompt box).
  Fix 2 — the agent loop's _call_model forces ONE final, fetch-free answer at
          the 8-round cap / on a no-progress round (mirrors the chat path).
  Fix 3 — a context-fetch round that adds NOTHING new stops the fetching
          (_fetch_round_had_no_progress).
  Fix 4 — add_model retries with the repaired recipe-library URL instead of
          replaying a known-dead link.

Run directly (no app):  .\\venv\\Scripts\\python.exe scripts\\test\\run.py assistant_recovery_guards
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2].parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

name = "assistant_recovery_guards"


def _read(rel: str) -> str:
    return (_ROOT / rel).read_text(encoding="utf-8", errors="ignore")


async def _check_empty_prompt_rejected(harness: dict) -> dict:
    from backend.assistant import _normalize_plan_steps

    # The live failure: set_prompt / set_negative_prompt with NO text at all.
    ok, problem = _normalize_plan_steps([{"step": 1, "action": {"type": "set_prompt"}}])
    if ok:
        return {"ok": False, "evidence": "empty set_prompt was ACCEPTED (fix 1 missing)"}
    if "carries NO text" not in problem:
        return {"ok": False, "evidence": f"rejected for the wrong reason: {problem!r}"}

    ok2, _p2 = _normalize_plan_steps([{"step": 1, "action": {"type": "set_prompt", "value": "a real prompt"}}])
    if not ok2:
        return {"ok": False, "evidence": "a well-formed set_prompt was wrongly rejected"}

    ok3, _p3 = _normalize_plan_steps([{"step": 1, "action": {"type": "set_prompt", "prompt": "aliased"}}])
    if not ok3:
        return {"ok": False, "evidence": "a 'prompt'-aliased set_prompt was wrongly rejected"}

    ok4, _p4 = _normalize_plan_steps([{"step": 1, "action": {"type": "set_negative_prompt"}}])
    if ok4:
        return {"ok": False, "evidence": "empty set_negative_prompt was ACCEPTED"}

    return {"ok": True, "evidence": "empty prompt steps rejected; valid + aliased plans accepted"}


async def _check_no_progress_helper(harness: dict) -> dict:
    from backend.assistant import _fetch_round_had_no_progress

    cases = [
        ([], False, "empty receipts"),
        ([{"count": 0}, {"count": 0}], True, "all-zero round"),
        ([{"count": 0}, {"count": 3}], False, "round with a new result"),
        ([{}], True, "receipt with no count key"),
    ]
    for receipts, expected, label in cases:
        got = _fetch_round_had_no_progress(receipts)
        if got is not expected:
            return {"ok": False, "evidence": f"{label}: expected {expected}, got {got}"}
    return {"ok": True, "evidence": "empty / all-zero / mixed / absent-count rounds classified correctly"}


async def _check_agent_forced_final_structure(harness: dict) -> dict:
    src = _read("backend/agent_loop.py")
    needed = [
        "_reply_wo_fetch, fetches = _extract_context_fetches(reply)",
        "if fetch_rounds < 8 and not _fetch_no_progress:",
        "_fetch_no_progress = _fetch_round_had_no_progress(_receipts)",
        "_fetch_finalize_forced = True",
        "forcing a final answer",
    ]
    missing = [s for s in needed if s not in src]
    if missing:
        return {"ok": False, "evidence": f"agent loop is missing the forced-final guard: {missing}"}
    return {"ok": True, "evidence": "agent _call_model has the cap/no-progress forced-final guard"}


async def _check_repaired_url_retry_structure(harness: dict) -> dict:
    src = _read("backend/agent_loop.py")
    needed = [
        "REPAIRED-LINK RETRY",
        "url in _KNOWN_DEAD_URLS",
        "from backend.recipe_library import load_library as _load_lib",
        "_lib_url not in _KNOWN_DEAD_URLS",
        "url = _lib_url",
    ]
    missing = [s for s in needed if s not in src]
    if missing:
        return {"ok": False, "evidence": f"add_model is missing the repaired-URL retry: {missing}"}
    return {"ok": True, "evidence": "add_model retries with the repaired library URL for a known-dead link"}


async def _check_chat_no_progress_structure(harness: dict) -> dict:
    src = _read("backend/assistant.py")
    gated = src.count("if _fetch_rounds < 8 and not _fetch_no_progress:")
    recorded = src.count("_fetch_no_progress = _fetch_round_had_no_progress(receipts)")
    if gated != 2:
        return {"ok": False, "evidence": f"expected 2 no-progress-gated chat loops, found {gated}"}
    if recorded != 2:
        return {"ok": False, "evidence": f"expected 2 chat loops recording no-progress, found {recorded}"}
    return {"ok": True, "evidence": "both chat fetch loops gate and record no-progress"}


checks = [
    {"name": "empty prompt steps rejected (fix 1)", "fn": _check_empty_prompt_rejected},
    {"name": "no-progress helper (fix 3)", "fn": _check_no_progress_helper},
    {"name": "agent forced-final guard (fix 2)", "fn": _check_agent_forced_final_structure},
    {"name": "repaired-URL retry (fix 4)", "fn": _check_repaired_url_retry_structure},
    {"name": "chat loops gate on no-progress (fix 3)", "fn": _check_chat_no_progress_structure},
]
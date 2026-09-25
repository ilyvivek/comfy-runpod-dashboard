"""CASES: context_fetch_agent_generate

The FULL AI-agent image generation sequence (the expensive, pod-spending path)
with the CONTEXT-FETCH REDESIGN assertions layered on top. It REUSES the proven
flow from ai_agent_generate.py (setup, teardown, and the boot/panel/model/send/
plan/pod/boot-time/autonomous/image/done checks) and inserts three fetch checks:

  * Phase-1 fetch: the AI fetched local data (models_search/models_library +
    guidelines/taste) BEFORE planning — the two-phase protocol ran.
  * Fetch receipt line: the visible "🔍 Fetched: ..." line rendered in the chat.
  * (The generation itself must still succeed inside the 5-minute cap.)

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py context_fetch_agent_generate
Env:  CRD_TEST_PROMPT, CRD_TEST_TIMEOUT_MIN, CRD_TEST_GPU, CRD_TEST_FAVORITE_GPU,
      CRD_TEST_BLACKLIST_GPU (all inherited from ai_agent_generate).
"""
from __future__ import annotations

import asyncio
import importlib.util
import os
import sys
import time
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE.parent))

# Reuse the proven full-generation flow (setup/teardown + the standard checks).
_spec = importlib.util.spec_from_file_location("_ai_agent_generate", _HERE / "ai_agent_generate.py")
_gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_gen)

TURN_TIMEOUT_S = float(os.getenv("CRD_TEST_TURN_TIMEOUT_S", "150"))


def _log(harness: dict, msg: str) -> None:
    print(f"[harness context_fetch_agent_generate {time.strftime('%H:%M:%S')}] {msg}", flush=True)
    harness.setdefault("_progress", []).append(f"{time.strftime('%H:%M:%S')} {msg}")


def _fetch_messages(harness: dict) -> list[str]:
    return [e["message"] for e in harness["log_watcher"].events if "[ContextFetch]" in e["message"]]


async def _wait_for_fetch(harness: dict, needle: str, timeout_s: float) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        for m in _fetch_messages(harness):
            if needle in m:
                return True
        await asyncio.sleep(0.5)
    return False


async def _check_phase1_fetch(harness: dict) -> dict:
    """The generation turn must FETCH before planning (two-phase protocol)."""
    _log(harness, "Waiting for the AI's phase-1 context-fetch (models + guidelines/taste)...")
    got_models = (await _wait_for_fetch(harness, "models_search query=", TURN_TIMEOUT_S)) or (await _wait_for_fetch(harness, "models_library", TURN_TIMEOUT_S))
    got_guidelines = (await _wait_for_fetch(harness, "guidelines_essential", TURN_TIMEOUT_S)) or (await _wait_for_fetch(harness, "guidelines_section", TURN_TIMEOUT_S))
    got_taste = await _wait_for_fetch(harness, "taste_profile", TURN_TIMEOUT_S)
    seen = _fetch_messages(harness)
    _log(harness, f"Fetches seen: {seen}")
    if not got_models:
        return {"ok": False, "evidence": f"The generation turn did NOT fetch models_search/models_library — the AI may be planning from memory. Fetches seen: {seen}"}
    if not (got_guidelines or got_taste):
        return {"ok": False, "evidence": f"The generation turn fetched models but NOT guidelines/taste. Fetches seen: {seen}"}
    return {"ok": True, "evidence": f"Phase-1 fetch ran: models={got_models}, guidelines={got_guidelines}, taste={got_taste}. Fetches: {seen}"}


async def _check_receipt_line(harness: dict) -> dict:
    pane = await harness["driver"].read_messages()
    if "Fetched:" not in pane:
        return {"ok": False, "evidence": "The visible '🔍 Fetched:' receipt line is NOT in the chat."}
    return {"ok": True, "evidence": "The visible '🔍 Fetched:' receipt line rendered in the chat."}


name = "context_fetch_agent_generate"
setup = _gen._setup
teardown = _gen._teardown
checks = [
    {"name": "App boots and the frontend loads", "fn": _gen._check_boot},
    {"name": "AI Assistant panel opens", "fn": _gen._check_panel},
    {"name": "AI model set to the env-file default (OPENROUTER_MODEL)", "fn": _gen._check_set_model},
    {"name": "Prompt sent to the AI agent (5-minute timer starts here)", "fn": _gen._check_send},
    {"name": "Phase-1 fetch: the AI fetched local data before planning", "fn": _check_phase1_fetch},
    {"name": "AI proposes a plan and the agent run starts", "fn": _gen._check_plan},
    {"name": "Fetch receipt line visible in the chat", "fn": _check_receipt_line},
    {"name": "Pod launched with the plain base image (pre-built image OFF)", "fn": _gen._check_plain_image},
    {"name": "Pod booted quickly (ComfyUI ready)", "fn": _gen._check_boot_time},
    {"name": "Agent runs the plan autonomously (no approval cards)", "fn": _gen._check_run_autonomous},
    {"name": "Image generated and saved to outputs/", "fn": _gen._check_image},
    {"name": "Agent run finished with status 'done'", "fn": _gen._check_run_done},
]

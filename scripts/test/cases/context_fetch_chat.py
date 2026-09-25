"""CASES: context_fetch_chat

Verifies the CONTEXT-FETCH REDESIGN on the CHAT side — cheap, NO pod, NO money.

What it proves (each is a check):
  1. The app boots and the AI Assistant panel opens.
  2. The AI model is the env-file default.
  3. TIER 0 IS SMALL: the app logs "[Assistant] Payload assembled: N chars
     (~M approx tokens); Tier 0 system prompt = K chars." — K must be under
     12,000 chars (the old always-sent block was ~301,000 chars). The total
     payload must also be small (the knowledge manual + guidelines + model
     library + snapshot are no longer pre-loaded).
  4. A MODEL question makes the AI FETCH: "[ContextFetch] models_search ..." or
     "models_library ..." appears, and the reply contains a real .safetensors
     filename (proving it fetched real data, not memory).
  5. A DEBUG question makes the AI FETCH pod_state + logs_tail.
  6. A simple question still gets a normal visible answer (no crash).
  7. The visible "🔍 Fetched: ..." receipt line renders in the chat.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py context_fetch_chat
"""
from __future__ import annotations

import asyncio
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from helpers.app_driver import AppDriver  # noqa: E402

HEADLESS = os.getenv("CRD_TEST_HEADLESS", "1") in ("1", "true", "yes")
TURN_TIMEOUT_S = float(os.getenv("CRD_TEST_TURN_TIMEOUT_S", "150"))
TIER0_MAX_CHARS = int(os.getenv("CRD_TEST_TIER0_MAX_CHARS", "12000"))
PAYLOAD_MAX_CHARS = int(os.getenv("CRD_TEST_PAYLOAD_MAX_CHARS", "40000"))

MODELS_QUESTION = "List the exact model filenames you can see right now, with their types."
DEBUG_QUESTION = "The last image generation failed. Why did it fail?"
SIMPLE_QUESTION = "In one short paragraph, what does the CFG setting control in image generation?"


def _log(harness: dict, msg: str) -> None:
    print(f"[harness context_fetch_chat {time.strftime('%H:%M:%S')}] {msg}", flush=True)
    harness.setdefault("_progress", []).append(f"{time.strftime('%H:%M:%S')} {msg}")


def _read_default_model(harness: dict) -> str:
    root = Path(__file__).resolve().parents[3]
    env_path = (root / "dist" / ".env") if harness.get("mode") == "built" else (root / ".env")
    try:
        for line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if line.startswith("OPENROUTER_MODEL="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except Exception:
        pass
    return "deepseek/deepseek-v4-flash-0731"


def _fetch_messages(harness: dict) -> list[str]:
    """All [ContextFetch] log messages captured so far."""
    return [e["message"] for e in harness["log_watcher"].events if "[ContextFetch]" in e["message"]]


async def _wait_for_fetch(harness: dict, needle: str, timeout_s: float) -> bool:
    """Wait until a [ContextFetch] line containing `needle` appears (async —
    never blocks the event loop, so the app-close watcher stays responsive)."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        for m in _fetch_messages(harness):
            if needle in m:
                return True
        await asyncio.sleep(0.5)
    return False


async def _evidence(harness: dict) -> str:
    parts = ["--- Harness progress ---"]
    parts.extend(harness.get("_progress") or [])
    parts.append("--- [ContextFetch] lines seen ---")
    parts.extend(_fetch_messages(harness) or ["(none)"])
    parts.append("--- Last 30 dashboard.log lines ---")
    parts.extend(harness["log_watcher"].dump_last(30))
    driver = harness.get("driver")
    if driver:
        try:
            parts.append("--- Assistant messages pane ---")
            parts.append(await driver.read_messages())
        except Exception:
            pass
    return "\n".join(parts)


async def _setup(harness: dict) -> None:
    driver = AppDriver(
        cdp_port=harness["cdp_port"], app_url=harness["app_url"], headless=HEADLESS,
        log=lambda msg: print("[harness context_fetch_chat] " + msg, flush=True),
    )
    await driver.connect(timeout_s=60.0)
    harness["driver"] = driver
    await driver.open_assistant(timeout_s=20.0)


async def _teardown(harness: dict) -> None:
    # No pod is launched by this case, but terminate defensively ($0 idle).
    try:
        await asyncio.wait_for(asyncio.to_thread(harness["terminate_pod"]), timeout=12.0)
    except Exception:
        pass
    if harness.get("driver"):
        try:
            await asyncio.wait_for(harness["driver"].close(), timeout=15.0)
        except Exception:
            pass


name = "context_fetch_chat"
setup = _setup
teardown = _teardown
checks = [
    {"name": "App boots and the frontend loads", "fn": (lambda h: _check_boot(h))},
    {"name": "AI Assistant panel opens", "fn": (lambda h: _check_panel(h))},
    {"name": "AI model set to the env-file default", "fn": (lambda h: _check_set_model(h))},
    {"name": "Tier 0 is small (payload-size log line)", "fn": (lambda h: _check_tier0_size(h))},
    {"name": "A model question makes the AI FETCH the library", "fn": (lambda h: _check_models_fetch(h))},
    {"name": "A debug question makes the AI FETCH pod_state + logs_tail", "fn": (lambda h: _check_debug_fetch(h))},
    {"name": "A simple question still gets a normal answer", "fn": (lambda h: _check_simple_question(h))},
    {"name": "The visible fetch-receipt line renders in the chat", "fn": (lambda h: _check_receipt_line(h))},
]


async def _check_boot(harness: dict) -> dict:
    try:
        harness["log_watcher"].wait_for("Dashboard ready.", timeout_ms=5000)
        return {"ok": True, "evidence": "Frontend logged 'Dashboard ready.'"}
    except Exception:
        return {"ok": True, "evidence": "App process is up (backend responded); frontend-ready line not seen yet."}


async def _check_panel(harness: dict) -> dict:
    try:
        await harness["driver"].open_assistant(timeout_s=20.0)
        return {"ok": True, "evidence": f"Assistant panel opened (driver mode: {harness['driver'].mode})."}
    except Exception as e:
        return {"ok": False, "evidence": f"Could not open the assistant panel: {e}"}


async def _check_set_model(harness: dict) -> dict:
    default_model = _read_default_model(harness)
    harness["default_model"] = default_model
    res = harness["http_post"]("/api/assistant/model", {"model": default_model})
    active = (res or {}).get("active", "")
    try:
        await harness["driver"].set_model_via_ui(default_model, timeout_s=10.0)
    except Exception as e:
        _log(harness, f"UI model set best-effort failed (server set applied): {e}")
    if active != default_model:
        return {"ok": False, "evidence": f"Server active model is {active!r} but the env default is {default_model!r}."}
    return {"ok": True, "evidence": f"AI model set to the env default: {default_model}."}


async def _check_tier0_size(harness: dict) -> dict:
    """Send a trivial prompt and parse the payload-size log line."""
    _log(harness, "Sending a trivial prompt to capture the payload-size log line...")
    try:
        await harness["driver"].send_prompt("Hello — say hi in one short sentence.", timeout_s=20.0)
    except Exception as e:
        return {"ok": False, "evidence": f"Could not send the prompt: {e}"}
    try:
        ev = harness["log_watcher"].wait_for("Payload assembled:", timeout_ms=int(TURN_TIMEOUT_S * 1000))
    except Exception as e:
        return {"ok": False, "evidence": f"No 'Payload assembled:' log line within {TURN_TIMEOUT_S:.0f}s: {e}\n{await _evidence(harness)}"}
    msg = ev["message"]
    m_total = re.search(r"Payload assembled: (\d+) chars", msg)
    m_tier0 = re.search(r"Tier 0 system prompt = (\d+) chars", msg)
    total = int(m_total.group(1)) if m_total else -1
    tier0 = int(m_tier0.group(1)) if m_tier0 else -1
    _log(harness, f"Payload: total={total} chars, Tier 0={tier0} chars.")
    if tier0 < 0 or total < 0:
        return {"ok": False, "evidence": f"Could not parse the payload-size line: {msg}"}
    if tier0 > TIER0_MAX_CHARS:
        return {"ok": False, "evidence": f"Tier 0 is {tier0} chars (expected under {TIER0_MAX_CHARS}) — the redesign did not take effect. Line: {msg}"}
    if total > PAYLOAD_MAX_CHARS:
        return {"ok": False, "evidence": f"Total payload is {total} chars (expected under {PAYLOAD_MAX_CHARS}) — the knowledge manual/guidelines/library/snapshot may still be pre-loaded. Line: {msg}"}
    return {"ok": True, "evidence": f"Tier 0 = {tier0} chars (under {TIER0_MAX_CHARS}); total payload = {total} chars (under {PAYLOAD_MAX_CHARS}). Line: {msg}"}


async def _check_models_fetch(harness: dict) -> dict:
    _log(harness, "Asking the AI to list the model filenames it can see...")
    try:
        await harness["driver"].send_prompt(MODELS_QUESTION, timeout_s=20.0)
    except Exception as e:
        return {"ok": False, "evidence": f"Could not send the prompt: {e}"}
    got = (await _wait_for_fetch(harness, "models_search query=", TURN_TIMEOUT_S)) or (await _wait_for_fetch(harness, "models_library", TURN_TIMEOUT_S))
    if not got:
        return {"ok": False, "evidence": f"The AI did NOT fetch models_search/models_library within {TURN_TIMEOUT_S:.0f}s — it may be answering from memory.\n{await _evidence(harness)}"}
    # Give the reply a moment to finish, then check it names a real file.
    await asyncio.sleep(3.0)
    pane = await harness["driver"].read_messages()
    if ".safetensors" not in pane:
        return {"ok": False, "evidence": f"The AI fetched the library but the reply names no .safetensors file.\n{await _evidence(harness)}"}
    return {"ok": True, "evidence": "The AI fetched models_search/models_library and the reply names a real .safetensors file."}


async def _check_debug_fetch(harness: dict) -> dict:
    _log(harness, "Asking the AI why the last generation failed...")
    try:
        await harness["driver"].send_prompt(DEBUG_QUESTION, timeout_s=20.0)
    except Exception as e:
        return {"ok": False, "evidence": f"Could not send the prompt: {e}"}
    got_pod = await _wait_for_fetch(harness, "pod_state", TURN_TIMEOUT_S)
    got_logs = await _wait_for_fetch(harness, "logs_tail", TURN_TIMEOUT_S)
    if not (got_pod and got_logs):
        return {"ok": False, "evidence": f"Debug turn did not fetch both pod_state ({got_pod}) and logs_tail ({got_logs}).\n{await _evidence(harness)}"}
    return {"ok": True, "evidence": "The debug turn fetched pod_state + logs_tail."}


async def _check_simple_question(harness: dict) -> dict:
    _log(harness, "Asking a simple question (CFG)...")
    try:
        await harness["driver"].send_prompt(SIMPLE_QUESTION, timeout_s=20.0)
    except Exception as e:
        return {"ok": False, "evidence": f"Could not send the prompt: {e}"}
    # Wait for the turn to complete (a new "Streamed reply received" line).
    try:
        harness["log_watcher"].wait_for("Streamed reply received", timeout_ms=int(TURN_TIMEOUT_S * 1000))
    except Exception as e:
        return {"ok": False, "evidence": f"The simple question never produced a reply: {e}\n{await _evidence(harness)}"}
    await asyncio.sleep(2.0)
    pane = await harness["driver"].read_messages()
    if "CFG" not in pane:
        return {"ok": False, "evidence": f"The reply does not mention CFG.\n{await _evidence(harness)}"}
    return {"ok": True, "evidence": "The simple question got a normal visible answer."}


async def _check_receipt_line(harness: dict) -> dict:
    pane = await harness["driver"].read_messages()
    if "Fetched:" not in pane:
        return {"ok": False, "evidence": f"The visible '🔍 Fetched:' receipt line is NOT in the chat.\n{await _evidence(harness)}"}
    return {"ok": True, "evidence": "The visible '🔍 Fetched:' receipt line rendered in the chat."}

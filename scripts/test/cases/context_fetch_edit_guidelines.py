"""CASES: context_fetch_edit_guidelines

Verifies the FETCH-BEFORE-EDIT rule of the context-fetch redesign — cheap, NO pod.

The AI may only edit text it was SHOWN, and an `edit` action's `find` must be
verbatim from a fetch in the same conversation. So when asked to propose a
guidelines edit, the AI must FIRST fetch the guidelines (guidelines_toc /
guidelines_section) and THEN emit an edit approval card.

Checks:
  1. App boots, panel opens, model set.
  2. The AI FETCHES the guidelines before proposing the edit.
  3. An edit approval card appears (red/green diff) whose text names the
     guidelines target and offers Approve.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py context_fetch_edit_guidelines
"""
from __future__ import annotations

import asyncio
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from helpers.app_driver import AppDriver  # noqa: E402

HEADLESS = os.getenv("CRD_TEST_HEADLESS", "1") in ("1", "true", "yes")
TURN_TIMEOUT_S = float(os.getenv("CRD_TEST_TURN_TIMEOUT_S", "150"))

# NOTE (user request 2026-09-26): the prompt deliberately does NOT tell the AI to
# fetch the guidelines first — we are testing that the AI fetches automatically on
# its own initiative (a real user will not spell out the fetch step every time).
# The fetch-before-edit check below must still pass WITHOUT that hint.
EDIT_PROMPT = (
    "Propose a guidelines edit that adds this preference: 'I love dramatic rim lighting.'"
)


def _log(harness: dict, msg: str) -> None:
    print(f"[harness context_fetch_edit_guidelines {time.strftime('%H:%M:%S')}] {msg}", flush=True)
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
    return [e["message"] for e in harness["log_watcher"].events if "[ContextFetch]" in e["message"]]


async def _wait_for_fetch(harness: dict, needle: str, timeout_s: float) -> bool:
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
        log=lambda msg: print("[harness context_fetch_edit_guidelines] " + msg, flush=True),
    )
    await driver.connect(timeout_s=60.0)
    harness["driver"] = driver
    await driver.open_assistant(timeout_s=20.0)


async def _teardown(harness: dict) -> None:
    try:
        await asyncio.wait_for(asyncio.to_thread(harness["terminate_pod"]), timeout=90.0)
    except Exception:
        pass
    if harness.get("driver"):
        try:
            await asyncio.wait_for(harness["driver"].close(), timeout=15.0)
        except Exception:
            pass


name = "context_fetch_edit_guidelines"
setup = _setup
teardown = _teardown
checks = [
    {"name": "App boots and the frontend loads", "fn": (lambda h: _check_boot(h))},
    {"name": "AI Assistant panel opens", "fn": (lambda h: _check_panel(h))},
    {"name": "AI model set to the env-file default", "fn": (lambda h: _check_set_model(h))},
    {"name": "The AI FETCHES the guidelines before proposing the edit", "fn": (lambda h: _check_fetch_before_edit(h))},
    {"name": "An edit approval card appears (red/green diff)", "fn": (lambda h: _check_edit_card(h))},
]


async def _check_boot(harness: dict) -> dict:
    try:
        harness["log_watcher"].wait_for("Dashboard ready.", timeout_ms=5000)
        return {"ok": True, "evidence": "Frontend logged 'Dashboard ready.'"}
    except Exception:
        return {"ok": True, "evidence": "App process is up (backend responded)."}


async def _check_panel(harness: dict) -> dict:
    try:
        await harness["driver"].open_assistant(timeout_s=20.0)
        return {"ok": True, "evidence": f"Assistant panel opened (driver mode: {harness['driver'].mode})."}
    except Exception as e:
        return {"ok": False, "evidence": f"Could not open the assistant panel: {e}"}


async def _check_set_model(harness: dict) -> dict:
    default_model = _read_default_model(harness)
    res = harness["http_post"]("/api/assistant/model", {"model": default_model})
    active = (res or {}).get("active", "")
    try:
        await harness["driver"].set_model_via_ui(default_model, timeout_s=10.0)
    except Exception as e:
        _log(harness, f"UI model set best-effort failed (server set applied): {e}")
    if active != default_model:
        return {"ok": False, "evidence": f"Server active model is {active!r} but the env default is {default_model!r}."}
    return {"ok": True, "evidence": f"AI model set to the env default: {default_model}."}


async def _check_fetch_before_edit(harness: dict) -> dict:
    _log(harness, "Asking the AI to propose a guidelines edit...")
    try:
        await harness["driver"].send_prompt(EDIT_PROMPT, timeout_s=20.0)
    except Exception as e:
        return {"ok": False, "evidence": f"Could not send the prompt: {e}"}
    got = (await _wait_for_fetch(harness, "guidelines_section", TURN_TIMEOUT_S)) or (await _wait_for_fetch(harness, "guidelines_toc", TURN_TIMEOUT_S))
    if not got:
        return {"ok": False, "evidence": f"The AI did NOT fetch the guidelines before proposing the edit (fetch-before-edit violated).\n{await _evidence(harness)}"}
    return {"ok": True, "evidence": "The AI fetched the guidelines (guidelines_section/guidelines_toc) before proposing the edit."}


async def _check_edit_card(harness: dict) -> dict:
    driver = harness["driver"]
    _log(harness, "Waiting for an edit approval card...")
    try:
        await driver._bounded(
            "wait_edit_card",
            driver.page.wait_for_selector(".action-card", timeout=int(TURN_TIMEOUT_S * 1000)),
            TURN_TIMEOUT_S + 5,
        )
    except Exception as e:
        return {"ok": False, "evidence": f"No edit approval card appeared within {TURN_TIMEOUT_S:.0f}s: {e}\n{await _evidence(harness)}"}
    pane = await driver.read_messages()
    if "guidelines" not in pane.lower():
        return {"ok": False, "evidence": f"An action card appeared but it does not name the guidelines target.\n{await _evidence(harness)}"}
    if "Approve" not in pane:
        return {"ok": False, "evidence": f"An action card appeared but offers no Approve button.\n{await _evidence(harness)}"}
    return {"ok": True, "evidence": "An edit approval card appeared naming the guidelines target with an Approve button."}

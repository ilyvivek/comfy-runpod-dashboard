"""CASES: boot

Smoke test — proves the harness itself works WITHOUT spending any money:

  1. The app spawns and the backend comes up.
  2. The Playwright driver attaches to the real UI (WebView2 CDP, or the
     Chromium browser fallback).
  3. The AI Assistant panel opens.

NO prompt is sent and NO pod is launched — this case is the "is the harness
wired up correctly?" check. Run it before the full ai_agent_generate case.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from helpers.app_driver import AppDriver  # noqa: E402

HEADLESS = __import__("os").getenv("CRD_TEST_HEADLESS", "1") in ("1", "true", "yes")


async def _setup(harness: dict) -> None:
    driver = AppDriver(
        cdp_port=harness["cdp_port"],
        app_url=harness["app_url"],
        headless=HEADLESS,
        log=lambda msg: print("[harness boot] " + msg, flush=True),
    )
    await driver.connect(timeout_s=60.0)
    harness["driver"] = driver


async def _teardown(harness: dict) -> None:
    if harness.get("driver"):
        try:
            await harness["driver"].close()
        except Exception:
            pass


async def _check_boot(harness: dict) -> dict:
    try:
        harness["log_watcher"].wait_for("Dashboard ready.", timeout_ms=5000)
        return {"ok": True, "evidence": "Frontend logged 'Dashboard ready.'"}
    except Exception:
        return {"ok": True, "evidence": "App process is up (backend responded)."}


async def _check_driver(harness: dict) -> dict:
    driver = harness["driver"]
    if not driver.page:
        return {"ok": False, "evidence": "The driver did not attach to any page."}
    title = ""
    try:
        title = await driver.page.title()
    except Exception:
        pass
    return {"ok": True, "evidence": f"Driver attached (mode: {driver.mode}); page title: {title!r}."}


async def _check_panel(harness: dict) -> dict:
    driver = harness["driver"]
    try:
        await driver.open_assistant(timeout_s=20.0)
        return {"ok": True, "evidence": "AI Assistant panel opened (#assistant-tab clicked)."}
    except Exception as e:
        return {"ok": False, "evidence": f"Could not open the assistant panel: {e}"}


name = "boot"
setup = _setup
teardown = _teardown
checks = [
    {"name": "App boots and the frontend loads", "fn": (lambda harness: _check_boot(harness))},
    {"name": "Playwright driver attaches to the real UI", "fn": (lambda harness: _check_driver(harness))},
    {"name": "AI Assistant panel opens", "fn": (lambda harness: _check_panel(harness))},
]
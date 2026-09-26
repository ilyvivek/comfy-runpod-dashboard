"""CASES: ui_look — the AI coder's EYES on the app (FREE — no pod, no money).

WHY THIS EXISTS (UI overhaul 2026-09-26): the AI coder designs the UI but
cannot see it. This case drives the real app through every view, drawer, and
window of the new "AI-first cockpit" shell and SAVES A SCREENSHOT of each one
to scripts/test/results/screenshots/. The AI then opens those PNGs and judges
the actual pixels — layout, spacing, glass, animations' end states — instead
of guessing.

It also asserts the shell is structurally sound: the rail exists, exactly one
view is active, the chat is the default view, the assistant panel is open, the
drawers and the diagnostics window open and close, and the quick-action chips
rendered.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py ui_look
"""
from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from helpers.app_driver import AppDriver  # noqa: E402

import os

HEADLESS = os.getenv("CRD_TEST_HEADLESS", "1") in ("1", "true", "yes")

name = "ui_look"
_shots: list[str] = []


def _log(harness: dict, msg: str) -> None:
    print(f"[harness {name} {time.strftime('%H:%M:%S')}] {msg}", flush=True)
    harness.setdefault("_progress", []).append(f"{time.strftime('%H:%M:%S')} {msg}")


async def setup(harness: dict) -> None:
    driver = AppDriver(
        cdp_port=harness["cdp_port"], app_url=harness["app_url"], headless=HEADLESS,
        log=lambda msg: print(f"[harness {name}] " + msg, flush=True),
    )
    await driver.connect(timeout_s=60.0)
    harness["driver"] = driver
    # Give the shell a moment to finish its entrance animations.
    await asyncio.sleep(1.5)


async def teardown(harness: dict) -> None:
    # $0.00 idle guarantee: always request pod termination (harmless — this case
    # never launches a pod).
    try:
        await asyncio.wait_for(asyncio.to_thread(harness["terminate_pod"]), timeout=12.0)
    except Exception:
        pass
    if harness.get("driver"):
        try:
            await asyncio.wait_for(harness["driver"].close(), timeout=15.0)
        except Exception:
            pass


async def _shot(harness: dict, label: str) -> str:
    path = await harness["driver"].screenshot(label)
    _shots.append(path)
    return path


async def _check_shell(harness: dict) -> dict:
    """The rail exists, exactly one view is active, and the chat is the default."""
    try:
        info = await harness["driver"].page.evaluate(
            """() => ({
                rail: document.querySelectorAll('.rail-btn[data-view]').length,
                views: document.querySelectorAll('.views .view').length,
                active: [...document.querySelectorAll('.views .view.active')].map(v => v.dataset.view),
                panelOpen: !!document.querySelector('#assistant-panel.open'),
                chips: document.querySelectorAll('#quick-chips .chip-quick').length,
                topbar: !!document.querySelector('#topbar'),
                logsBtn: !!document.querySelector('#btn-open-logs'),
            })"""
        )
    except Exception as e:
        return {"ok": False, "evidence": f"Could not inspect the shell: {e}"}
    problems = []
    if info["rail"] != 5:
        problems.append(f"expected 5 rail buttons, found {info['rail']}")
    if info["views"] != 5:
        problems.append(f"expected 5 views, found {info['views']}")
    if info["active"] != ["chat"]:
        problems.append(f"expected only the chat view active, found {info['active']}")
    if not info["panelOpen"]:
        problems.append("the assistant panel is not open (.open class missing)")
    if not info["topbar"] or not info["logsBtn"]:
        problems.append("the merged top bar or its Logs button is missing")
    if info["chips"] < 3:
        problems.append(f"expected at least 3 quick-action chips, found {info['chips']}")
    if problems:
        return {"ok": False, "evidence": "Shell problems: " + "; ".join(problems)}
    return {"ok": True, "evidence": (
        f"Shell OK — {info['rail']} rail buttons, {info['views']} views, chat active, "
        f"panel open, {info['chips']} quick chips, merged top bar with Logs button."
    )}


async def _check_chat_shot(harness: dict) -> dict:
    try:
        path = await _shot(harness, "01_chat")
        return {"ok": True, "evidence": f"Chat view screenshot saved: {path}"}
    except Exception as e:
        return {"ok": False, "evidence": f"Chat screenshot failed: {e}"}


async def _check_views(harness: dict) -> dict:
    """Switch through every view and screenshot each one."""
    saved = []
    try:
        for view in ["gallery", "queue", "library", "system"]:
            await harness["driver"].switch_view(view)
            saved.append(await _shot(harness, f"02_view_{view}"))
        await harness["driver"].switch_view("chat")
    except Exception as e:
        return {"ok": False, "evidence": f"View switching failed: {e}. Saved so far: {saved}"}
    return {"ok": True, "evidence": "View screenshots saved: " + ", ".join(saved)}


async def _check_drawers(harness: dict) -> dict:
    """Open + screenshot + close both drawers."""
    saved = []
    try:
        await harness["driver"].open_drawer("launch-drawer")
        saved.append(await _shot(harness, "03_drawer_launch"))
        await harness["driver"].close_drawer("launch-drawer")
        await asyncio.sleep(0.5)
        await harness["driver"].open_drawer("manual-drawer")
        saved.append(await _shot(harness, "04_drawer_manual"))
        await harness["driver"].close_drawer("manual-drawer")
        await asyncio.sleep(0.5)
    except Exception as e:
        return {"ok": False, "evidence": f"Drawer open/close failed: {e}. Saved so far: {saved}"}
    return {"ok": True, "evidence": "Drawer screenshots saved: " + ", ".join(saved)}


async def _check_diagnostics(harness: dict) -> dict:
    """Open the Diagnostics window on both tabs and screenshot each."""
    saved = []
    try:
        await harness["driver"].open_diagnostics("app")
        saved.append(await _shot(harness, "05_diagnostics_app"))
        await harness["driver"]._js_click("diag.pod", "#diag-tab-pod")
        await asyncio.sleep(0.4)
        saved.append(await _shot(harness, "06_diagnostics_pod"))
        await harness["driver"]._js_click("diag.close", "#diagnostics-close")
        await asyncio.sleep(0.4)
    except Exception as e:
        return {"ok": False, "evidence": f"Diagnostics window failed: {e}. Saved so far: {saved}"}
    return {"ok": True, "evidence": "Diagnostics screenshots saved: " + ", ".join(saved)}


async def _check_palette(harness: dict) -> dict:
    """Open the Ctrl+K command palette and screenshot it."""
    try:
        await harness["driver"].page.keyboard.press("Control+k")
        await asyncio.sleep(0.5)
        path = await _shot(harness, "07_palette")
        await harness["driver"].page.keyboard.press("Escape")
        await asyncio.sleep(0.3)
        return {"ok": True, "evidence": f"Command palette screenshot saved: {path}"}
    except Exception as e:
        return {"ok": False, "evidence": f"Command palette failed: {e}"}


async def _check_notifications(harness: dict) -> dict:
    """Open the notification center and screenshot it."""
    try:
        await harness["driver"]._js_click("notif.open", "#btn-notifications")
        await asyncio.sleep(0.5)
        path = await _shot(harness, "08_notifications")
        await harness["driver"]._js_click("notif.close", "#btn-notifications")
        await asyncio.sleep(0.3)
        return {"ok": True, "evidence": f"Notification center screenshot saved: {path}"}
    except Exception as e:
        return {"ok": False, "evidence": f"Notification center failed: {e}"}


async def _check_summary(harness: dict) -> dict:
    return {"ok": True, "evidence": (
        f"{len(_shots)} screenshot(s) saved to scripts/test/results/screenshots/:\n"
        + "\n".join(_shots)
    )}


checks = [
    {"name": "shell structure", "fn": _check_shell},
    {"name": "chat screenshot", "fn": _check_chat_shot},
    {"name": "view screenshots", "fn": _check_views},
    {"name": "drawer screenshots", "fn": _check_drawers},
    {"name": "diagnostics screenshots", "fn": _check_diagnostics},
    {"name": "command palette", "fn": _check_palette},
    {"name": "notification center", "fn": _check_notifications},
    {"name": "screenshot summary", "fn": _check_summary},
]

"""CASES: batch1217_a_ui_tracking_live

LIVE but FREE (real app + real UI through the debug port; no pod, no AI call, no money).
Tests STEP 1 of the 2026-12-17 UI redesign: "log everything".

  1 a real click on the Gallery rail button lands in dashboard.log as a [UI] "Clicked" line
  2 a keyboard shortcut lands as a [UI] "Pressed" line
  3 typing in a password box logs only "(hidden)" — the typed text never reaches the log
  4 the gallery refresh logs its timing line, and the scan line names the caller app-gallery
  5 pane events posted with source "pane" are logged as [UI-Pane]
  6 the startup line about daily log files is present

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1217_a_ui_tracking_live
"""
from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import app_base, post_json  # noqa: E402

name = "batch1217_a_ui_tracking_live"
LABEL = "batch1217_a"
SECRET = "SECRET-XYZ-1217-should-never-be-logged"


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)


async def teardown(harness: dict) -> None:
    await aflow.standard_teardown(harness, LABEL)


async def _wait_lines(harness: dict, start: int, pred, timeout_s: float = 8.0) -> list[str]:
    lw = harness["log_watcher"]
    end = time.time() + timeout_s
    while time.time() < end:
        hits = [l for l in lw.raw_lines[start:] if pred(l)]
        if hits:
            return hits
        await asyncio.sleep(0.3)
    return []


async def _check_click(harness: dict) -> dict:
    start = len(harness["log_watcher"].raw_lines)
    await harness["driver"].page.click("#rail-gallery", timeout=10000)
    hits = await _wait_lines(harness, start, lambda l: "[UI]" in l and "Clicked" in l and "rail-gallery" in l)
    if not hits:
        return {"ok": False, "evidence": "no [UI] Clicked line naming rail-gallery within 8 s of the click"}
    return {"ok": True, "evidence": hits[0][-220:]}


async def _check_shortcut(harness: dict) -> dict:
    page = harness["driver"].page
    await page.evaluate("() => document.activeElement && document.activeElement.blur && document.activeElement.blur()")
    start = len(harness["log_watcher"].raw_lines)
    await page.keyboard.press("Control+Shift+F12")
    hits = await _wait_lines(harness, start, lambda l: "[UI]" in l and "Pressed" in l)
    if not hits:
        return {"ok": False, "evidence": "no [UI] Pressed line within 8 s of Ctrl+Shift+F12"}
    return {"ok": True, "evidence": hits[0][-220:]}


async def _check_secret_hidden(harness: dict) -> dict:
    page = harness["driver"].page
    start = len(harness["log_watcher"].raw_lines)
    await page.evaluate(
        """() => { const i = document.createElement('input'); i.type = 'password'; i.id = 'harness-api-key';
        document.body.appendChild(i); return true; }"""
    )
    await page.fill("#harness-api-key", SECRET)
    await page.evaluate("() => { const i = document.getElementById('harness-api-key'); i.dispatchEvent(new Event('change', {bubbles: true})); i.blur(); }")
    hits = await _wait_lines(harness, start, lambda l: "[UI]" in l and "harness-api-key" in l)
    await asyncio.sleep(2.0)
    await page.evaluate("() => { const i = document.getElementById('harness-api-key'); if (i) i.remove(); }")
    leaked = [l for l in harness["log_watcher"].raw_lines[start:] if SECRET in l]
    if leaked:
        return {"ok": False, "evidence": f"THE TYPED SECRET REACHED THE LOG: {leaked[0][:160]}"}
    if not hits or not all("(hidden)" in l for l in hits):
        return {"ok": False, "evidence": f"expected a '(hidden)' line for the password box, found: {hits[:2]}"}
    return {"ok": True, "evidence": f"{hits[0][-200:]} — secret text absent from the log"}


async def _check_gallery_timing(harness: dict) -> dict:
    start = len(harness["log_watcher"].raw_lines)
    await harness["driver"].page.evaluate("async () => { await refreshGallery(); return true; }")
    timing = await _wait_lines(harness, start, lambda l: "Gallery refresh timing:" in l, 90.0)
    scan = [l for l in harness["log_watcher"].raw_lines[start:] if "Dashboard requested outputs" in l]
    if not timing:
        return {"ok": False, "evidence": "no 'Gallery refresh timing' line within 90 s"}
    if not any("asked by app-gallery" in l for l in scan):
        return {"ok": False, "evidence": f"timing logged, but no scan line says 'asked by app-gallery': {scan[-1][-160:] if scan else 'no scan line (cached?)'}"}
    return {"ok": True, "evidence": f"{timing[0][-260:]} | {scan[-1][-120:]}"}


async def _check_pane_events(harness: dict) -> dict:
    start = len(harness["log_watcher"].raw_lines)
    await asyncio.to_thread(post_json, app_base(harness), "/api/log/ui-events", {"source": "pane", "events": [{"t": "now", "msg": "Harness pane test click 1217"}]})
    hits = await _wait_lines(harness, start, lambda l: "[UI-Pane]" in l and "Harness pane test click 1217" in l)
    return {"ok": bool(hits), "evidence": hits[0][-160:] if hits else "no [UI-Pane] line within 8 s"}


async def _check_rotation_line(harness: dict) -> dict:
    hits = [l for l in harness["log_watcher"].raw_lines if "Logs rotate daily at midnight" in l]
    if not hits:
        log = Path(__file__).resolve().parents[3] / "dist" / "dashboard.log"
        try:
            hits = [l for l in log.read_text(encoding="utf-8", errors="replace").splitlines() if "Logs rotate daily at midnight" in l]
        except OSError:
            hits = []
    return {"ok": bool(hits), "evidence": hits[-1][-160:] if hits else "startup line about daily log files not found"}


checks = [
    {"name": "click on Gallery logged as [UI] Clicked", "fn": _check_click},
    {"name": "keyboard shortcut logged as [UI] Pressed", "fn": _check_shortcut},
    {"name": "password box logs only (hidden), never the text", "fn": _check_secret_hidden},
    {"name": "gallery refresh timing + caller logged", "fn": _check_gallery_timing},
    {"name": "pane events logged as [UI-Pane]", "fn": _check_pane_events},
    {"name": "daily log rotation startup line", "fn": _check_rotation_line},
]

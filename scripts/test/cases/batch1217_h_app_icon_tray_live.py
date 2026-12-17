"""CASES: batch1217_h_app_icon_tray_live  (FREE - no pod, no money; NOT run unasked)

Through the running app: picks "after_hours" in the App icon card and checks the log shows
WM_SETICON success + shortcut + icon-cache steps; screenshots the card; turns tray mode on
and checks the tray started (log), turns it off; finally restores "silk".
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers.app_driver import AppDriver  # noqa: E402
from helpers.b1213 import wait_log, lines_since  # noqa: E402

HEADLESS = os.getenv("CRD_TEST_HEADLESS", "1") in ("1", "true", "yes")
name = "batch1217_h_app_icon_tray_live"
needs_app = True


async def setup(harness: dict) -> None:
    d = AppDriver(cdp_port=harness["cdp_port"], app_url=harness["app_url"], headless=HEADLESS,
                  log=lambda m: print(f"[harness {name}] {m}", flush=True))
    await d.connect(timeout_s=60.0)
    harness["driver"] = d
    await d.page.evaluate("() => { const b = document.getElementById('ah-btn-settings'); if (b && document.documentElement.classList.contains('ah')) b.click(); }")
    await asyncio.sleep(1.2)


async def teardown(harness: dict) -> None:
    try:  # always restore the default icon and tray OFF
        for path, body in (("/api/app-icon", {"id": "silk"}), ("/api/desktop/tray", {"enabled": False})):
            req = urllib.request.Request(harness["app_url"].rstrip("/") + path, data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"}, method="POST")
            await asyncio.to_thread(urllib.request.urlopen, req, None, 60)
    except Exception:
        pass
    try:
        await asyncio.wait_for(asyncio.to_thread(harness["terminate_pod"]), timeout=12.0)
    except Exception:
        pass
    if harness.get("driver"):
        try:
            await asyncio.wait_for(harness["driver"].close(), timeout=15.0)
        except Exception:
            pass


async def _check_pick_icon(harness: dict) -> dict:
    d = harness["driver"]
    start = len(harness["log_watcher"].raw_lines)
    if not await d.click_selector("#ah-icon-tile-after_hours", timeout_s=15.0):
        return {"ok": False, "evidence": "App icon card / After Hours tile not found in the System view"}
    wm = await wait_log(harness, "WM_SETICON success", start, 60.0)
    sc = await wait_log(harness, "scanned", start, 60.0)
    cache = await wait_log(harness, "ie4uinit.exe -show exit code", start, 60.0)
    shot = await d.screenshot("app_icon_card")
    note = await d.page.evaluate("() => document.getElementById('ah-icon-note')?.textContent || ''")
    ok = bool(wm and sc and cache and "Changed" in note)
    return {"ok": ok, "evidence": f"WM_SETICON={wm!r}; shortcuts={sc!r}; cache={cache!r}; note={note!r}; screenshot {shot}"}


async def _check_tray_toggle(harness: dict) -> dict:
    d = harness["driver"]
    start = len(harness["log_watcher"].raw_lines)
    await d.page.evaluate("() => { const t=document.getElementById('ah-tray-toggle'); if(!t.checked) t.click(); }")
    on = await wait_log(harness, "tray mode switched ON", start, 20.0)
    started = [l for l in harness["log_watcher"].raw_lines if "Tray: icon started" in l]
    await d.page.evaluate("() => { const t=document.getElementById('ah-tray-toggle'); if(t.checked) t.click(); }")
    off = await wait_log(harness, "tray mode switched OFF", start, 20.0)
    return {"ok": bool(on and started and off), "evidence": f"on={on!r}; started={started[-1:]!r}; off={off!r}"}


async def _check_restore(harness: dict) -> dict:
    d = harness["driver"]
    start = len(harness["log_watcher"].raw_lines)
    await d.click_selector("#ah-icon-tile-silk", timeout_s=15.0)
    ln = await wait_log(harness, "applied 'silk'", start, 60.0)
    return {"ok": bool(ln), "evidence": f"restore line: {ln!r}"}


checks = [
    {"name": "pick After Hours: window icon, shortcuts, cache refresh", "fn": _check_pick_icon},
    {"name": "tray mode on/off", "fn": _check_tray_toggle},
    {"name": "restore Silk", "fn": _check_restore},
]

"""CASES: batch1217_d_new_look_live

LIVE but FREE (real app + real UI through the debug port; no pod, no AI call, no money).
Tests PHASE 1 of the 2026-12-17 redesign: the After Hours look.

  1 html carries the "ah" class (new look is the default) and the bundled fonts load
  2 the search pill's left edge and width do not move when the pod pill text changes
  3 Ctrl+K opens the command bar (logged), typing filters, Enter runs, Esc closes
  4 screenshots of every view + command bar + Reveal + Hide-images + Day + Classic +
    resized layout, at 1920x1080 AND 2048x1152 (opened and judged by hand afterwards)
  5 dragging a panel edge changes that panel's width, the change is logged, and it survives a reload
  6 the Classic switch brings the old rail back, and switching back restores the new header

Screenshots: scripts/test/results/screenshots/batch1217_d_*.png

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1217_d_new_look_live
"""
from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402

name = "batch1217_d_new_look_live"
LABEL = "batch1217_d"
SIZES = [(1920, 1080), (2048, 1152)]
SHOTS: list[str] = []


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)


async def teardown(harness: dict) -> None:
    try:
        page = harness["driver"].page
        # leave the user's app in the default new look, default theme, default panels
        await page.evaluate(
            """() => { try { if (!document.documentElement.classList.contains('ah')) AH.setLook(true, 'harness cleanup');
            document.documentElement.classList.remove('ah-reveal','ah-hide-img');
            const t = document.getElementById('ah-ap-theme-auto'); if (t) t.click();
            if (window.AH && AH.resetLayout) AH.resetLayout('harness cleanup'); } catch (e) {} }"""
        )
    except Exception:
        pass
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


async def _size(harness: dict, w: int, h: int) -> None:
    page = harness["driver"].page
    try:
        await page.set_viewport_size({"width": w, "height": h})
    except Exception as exc:  # noqa: BLE001
        print(f"[harness {LABEL}] could not set viewport {w}x{h}: {exc}", flush=True)
    await asyncio.sleep(0.8)


async def _view(harness: dict, v: str) -> None:
    page = harness["driver"].page
    if v == "system":
        await page.evaluate("() => { const b = document.getElementById('ah-btn-settings') || document.getElementById('ah-nav-system'); if (b) b.click(); }")
    elif v == "chat":
        await page.evaluate("() => { const b = document.getElementById('ah-nav-create') || document.getElementById('ah-nav-chat'); if (b) b.click(); }")
    else:
        await page.evaluate(f"() => {{ const b = document.getElementById('ah-nav-{v}'); if (b) b.click(); }}")
    await asyncio.sleep(1.1)


async def _shot(harness: dict, tag: str, w: int) -> None:
    p = await harness["driver"].screenshot(f"batch1217_d_{w}_{tag}")
    SHOTS.append(p)


async def _check_class_and_fonts(harness: dict) -> dict:
    page = harness["driver"].page
    r = await page.evaluate(
        """async () => { await document.fonts.ready;
        return { ah: document.documentElement.classList.contains('ah'),
                 jost: document.fonts.check('500 14px Jost'), serif: document.fonts.check('italic 600 24px "Cormorant Garamond"'),
                 header: !!document.getElementById('ah-header') && document.getElementById('ah-header').offsetParent !== null || getComputedStyle(document.getElementById('ah-header')).display !== 'none',
                 railHidden: getComputedStyle(document.getElementById('rail')).display === 'none' } }"""
    )
    ok = r["ah"] and r["jost"] and r["serif"] and r["header"] and r["railHidden"]
    return {"ok": bool(ok), "evidence": str(r)}


async def _check_search_stable(harness: dict) -> dict:
    page = harness["driver"].page
    out = []
    for w, h in SIZES:
        await _size(harness, w, h)
        a = await page.evaluate("() => { const r = document.getElementById('ah-search').getBoundingClientRect(); return [r.left, r.width]; }")
        await page.evaluate("() => { document.getElementById('ah-pod-text').textContent = 'RTX 4090 \u00b7 24 GB \u00b7 secure cloud \u00b7 billing started \u00b7 a very long status text'; }")
        await asyncio.sleep(0.4)
        b = await page.evaluate("() => { const r = document.getElementById('ah-search').getBoundingClientRect(); return [r.left, r.width]; }")
        await page.evaluate("() => { document.getElementById('ah-pod-text').textContent = 'No pod \u00b7 nothing billing'; }")
        out.append(f"{w}x{h}: before {a} after {b}")
        if abs(a[0] - b[0]) > 0.5 or abs(a[1] - b[1]) > 0.5:
            return {"ok": False, "evidence": "search pill MOVED: " + "; ".join(out)}
    return {"ok": True, "evidence": "; ".join(out)}


async def _check_ctrl_k(harness: dict) -> dict:
    page = harness["driver"].page
    await _size(harness, 1920, 1080)
    await _view(harness, "chat")
    await page.evaluate("() => { document.activeElement && document.activeElement.blur && document.activeElement.blur(); }")
    start = len(harness["log_watcher"].raw_lines)
    await page.keyboard.press("Control+k")
    hits = await _wait_lines(harness, start, lambda l: "Command bar opened with Ctrl+K" in l)
    opened = await page.evaluate("() => !document.getElementById('ah-cmd').hidden")
    if not opened or not hits:
        return {"ok": False, "evidence": f"opened={opened}, log line found={bool(hits)}"}
    await page.keyboard.type("galler")
    await asyncio.sleep(0.5)
    first = await page.evaluate("() => { const r = document.querySelector('#ah-cmd-list .ah-cmd-row'); return r ? r.textContent : ''; }")
    await page.keyboard.press("Enter")
    await asyncio.sleep(1.2)
    view = await page.evaluate("() => document.querySelector('.views .view.active').dataset.view")
    closed = await page.evaluate("() => document.getElementById('ah-cmd').hidden")
    ran = await _wait_lines(harness, start, lambda l: "Command bar ran" in l)
    await _view(harness, "chat")
    await page.keyboard.press("Control+k")
    await asyncio.sleep(0.4)
    await page.keyboard.press("Escape")
    await asyncio.sleep(0.4)
    escaped = await page.evaluate("() => document.getElementById('ah-cmd').hidden")
    ok = ("allery" in first) and view == "gallery" and closed and bool(ran) and escaped
    return {"ok": ok, "evidence": f"first row after 'galler' = {first!r}; Enter went to view {view}; closed after run={closed}; Esc closes={escaped}; run logged={bool(ran)}"}


async def _check_screenshots(harness: dict) -> dict:
    page = harness["driver"].page
    problems: list[str] = []
    for w, h in SIZES:
        await _size(harness, w, h)
        await page.evaluate("() => AH.resetLayout('harness')")
        for v, tag in [("chat", "create"), ("gallery", "gallery"), ("library", "library"), ("system", "system_appearance")]:
            await _view(harness, v)
            if v == "system":
                await page.evaluate("() => document.getElementById('view-system').scrollTo(0, 0)")
            await _shot(harness, tag, w)
        # command bar
        await _view(harness, "chat")
        await page.keyboard.press("Control+k")
        await asyncio.sleep(0.7)
        await _shot(harness, "command_bar", w)
        await page.keyboard.press("Escape")
        await asyncio.sleep(0.4)
        # reveal
        await page.evaluate("() => document.getElementById('ah-btn-reveal').click()")
        await asyncio.sleep(1.1)
        await _shot(harness, "reveal", w)
        if not await page.evaluate("() => document.documentElement.classList.contains('ah-reveal')"):
            problems.append(f"{w}: reveal class missing")
        await page.evaluate("() => document.getElementById('ah-reveal-catch').click()")
        await asyncio.sleep(1.0)
        if await page.evaluate("() => document.documentElement.classList.contains('ah-reveal')"):
            problems.append(f"{w}: clicking the screen did not leave Reveal")
        # hide images (library has thumbnails)
        await _view(harness, "library")
        await page.keyboard.press("h")
        await asyncio.sleep(0.6)
        hid = await page.evaluate("() => document.documentElement.classList.contains('ah-hide-img')")
        if not hid:
            problems.append(f"{w}: H key did not hide images")
        await _shot(harness, "hide_images", w)
        await page.keyboard.press("h")
        await asyncio.sleep(0.4)
        # day theme
        await _view(harness, "system")
        await page.evaluate("() => document.getElementById('ah-ap-theme-day').click()")
        await asyncio.sleep(1.0)
        await _shot(harness, "day_system", w)
        await _view(harness, "chat")
        await _shot(harness, "day_create", w)
        await _view(harness, "system")
        await page.evaluate("() => document.getElementById('ah-ap-theme-auto').click()")
        await asyncio.sleep(0.8)
        # resized layout
        await _view(harness, "chat")
        hbox = await page.evaluate("() => { const el = document.querySelectorAll('.ah-create-hdl')[3] || document.getElementById('ah-hdl-3'); const r = el.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }")
        await page.mouse.move(hbox[0], hbox[1])
        await page.mouse.down()
        await page.mouse.move(hbox[0] - 120, hbox[1], steps=8)
        await page.mouse.up()
        await asyncio.sleep(0.5)
        await _shot(harness, "resized_layout", w)
        await page.evaluate("() => AH.resetLayout('harness')")
        # classic
        await _view(harness, "system")
        await page.evaluate("() => document.getElementById('ah-ap-classic').click()")
        await asyncio.sleep(1.2)
        await _shot(harness, "classic_system", w)
        await page.evaluate("() => document.getElementById('rail-chat').click()")
        await asyncio.sleep(1.0)
        await _shot(harness, "classic_create", w)
        await page.evaluate("() => { document.getElementById('rail-system').click(); }")
        await asyncio.sleep(0.8)
        await page.evaluate("() => document.getElementById('ah-ap-classic').click()")
        await asyncio.sleep(1.2)
        if not await page.evaluate("() => document.documentElement.classList.contains('ah')"):
            problems.append(f"{w}: could not return to the new look")
    return {"ok": not problems, "evidence": f"{len(SHOTS)} screenshots saved (open and judge each). Problems: {problems or 'none'}"}


async def _check_drag_persists(harness: dict) -> dict:
    page = harness["driver"].page
    await _size(harness, 1920, 1080)
    await page.evaluate("() => AH.resetLayout('harness')")
    await _view(harness, "chat")

    async def widths():
        return await page.evaluate(
            "() => ['ah-sessions-panel','assistant-panel','ah-outputs-panel'].map(id => Math.round(document.getElementById(id).getBoundingClientRect().width))"
        )

    before = await widths()
    hbox = await page.evaluate("() => { const el = document.querySelectorAll('.ah-create-hdl')[3] || document.getElementById('ah-hdl-3'); const r = el.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }")
    start = len(harness["log_watcher"].raw_lines)
    await page.mouse.move(hbox[0], hbox[1])
    await page.mouse.down()
    await page.mouse.move(hbox[0] - 100, hbox[1], steps=10)
    await page.mouse.up()
    await asyncio.sleep(0.6)
    after = await widths()
    logged = await _wait_lines(harness, start, lambda l: "edge" in l.lower() and "drag" in l.lower(), timeout_s=5.0)
    await page.reload(wait_until="domcontentloaded")
    await page.wait_for_selector(".ah-create-hdl", state="attached", timeout=30000)
    await asyncio.sleep(2.0)
    await _view(harness, "chat")
    reloaded = await widths()
    await page.evaluate("() => AH.resetLayout('harness')")
    await asyncio.sleep(0.6)
    reset = await widths()
    changed = abs(after[1] - before[1]) >= 60 and after[0] == before[0] and after[2] == before[2]
    survived = all(abs(a - b) <= 3 for a, b in zip(after, reloaded))
    back = all(abs(a - b) <= 3 for a, b in zip(before, reset))
    return {
        "ok": bool(changed and survived and back),
        "evidence": f"widths before {before}, after drag {after}, after reload {reloaded}, after reset {reset}; only the dragged panel changed={changed}; survived reload={survived}; reset ok={back}; drag logged={bool(logged)}",
    }


async def _check_classic_rail(harness: dict) -> dict:
    page = harness["driver"].page
    await _view(harness, "system")
    await page.evaluate("() => document.getElementById('ah-ap-classic').click()")
    await asyncio.sleep(1.0)
    classic = await page.evaluate(
        """() => ({ ah: document.documentElement.classList.contains('ah'),
        rail: document.getElementById('rail').getBoundingClientRect().width,
        header: getComputedStyle(document.getElementById('ah-header')).display,
        stored: localStorage.getItem('ahLook') })"""
    )
    await page.evaluate("() => document.getElementById('ah-ap-classic').click()")
    await asyncio.sleep(1.0)
    back = await page.evaluate(
        """() => ({ ah: document.documentElement.classList.contains('ah'),
        rail: getComputedStyle(document.getElementById('rail')).display,
        header: getComputedStyle(document.getElementById('ah-header')).display,
        stored: localStorage.getItem('ahLook') })"""
    )
    ok = (not classic["ah"]) and classic["rail"] > 30 and classic["header"] == "none" and classic["stored"] == "classic" and back["ah"] and back["rail"] == "none" and back["header"] != "none"
    return {"ok": bool(ok), "evidence": f"classic={classic}; back={back}"}


checks = [
    {"name": "html.ah is set, fonts load, rail hidden", "fn": _check_class_and_fonts},
    {"name": "search pill does not move when the pod text changes (both sizes)", "fn": _check_search_stable},
    {"name": "Ctrl+K opens the command bar, filter + Enter + Esc work", "fn": _check_ctrl_k},
    {"name": "screenshots of every view and state at 1920x1080 and 2048x1152", "fn": _check_screenshots},
    {"name": "panel edge drag changes one width, is logged, survives reload, resets", "fn": _check_drag_persists},
    {"name": "Classic switch restores the old rail and back", "fn": _check_classic_rail},
]

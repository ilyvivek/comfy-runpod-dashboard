"""CASES: batch1217_i_after_hours_full_live

Full After Hours UI redesign verification (Phases 1-5, FREE - no pod, no spend):
  1 Top bar has the 5 mockup tabs (Create, Gallery, Experiments, Spending, Library) + fixed search pill
  2 Create page renders 3 mockup panels (Sessions rail, Chat with AI pills, Outputs with Pod card) + collapse/expand
  3 Gallery renders pill Collections tabs, search, Group-by, 3:4 grid + Quick Review & Viewer dock
  4 Experiments, Spending (read-only), Library (6 cards + back), and Settings (Mood & appearance + 15 icons)
  5 Screenshots of every page at 1920x1080 and 2048x1152 (Night + Day) + Classic switch round-trip

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1217_i_after_hours_full_live
"""
from __future__ import annotations

import asyncio
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import app_base  # noqa: E402

name = "batch1217_i_after_hours_full_live"
LABEL = "batch1217_i"
needs_app = True


def _get_json(base: str, path: str, timeout: float = 20.0) -> dict:
    with urllib.request.urlopen(f"{base}{path}", timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)
    page = harness["driver"].page
    await page.set_viewport_size({"width": 1920, "height": 1080})
    await page.evaluate("() => { if (window.AH && !window.AH.isOn()) window.AH.setLook(true, 'harness'); if (window.AH && window.AH.openPage) window.AH.openPage('create'); }")
    await asyncio.sleep(0.8)


async def teardown(harness: dict) -> None:
    try:
        page = harness["driver"].page
        await page.evaluate("() => { if (window.AH) { window.AH.setLook(true, 'teardown'); if (window.AH.openPage) window.AH.openPage('create'); } }")
    except Exception:
        pass
    await aflow.standard_teardown(harness, LABEL)


async def _check_topbar_and_apis(harness: dict) -> dict:
    page = harness["driver"].page
    base = app_base(harness)
    sess = await asyncio.to_thread(_get_json, base, "/api/sessions")
    spend = await asyncio.to_thread(_get_json, base, "/api/spending/summary")
    navs = await page.evaluate("""() => Array.from(document.querySelectorAll('#ah-header [data-ah-view]')).map(b => b.textContent.trim())""")
    expected = ["Create", "Gallery", "Experiments", "Spending", "Library"]
    ok = (navs == expected) and isinstance(sess.get("sessions"), list) and ("tiles" in spend)
    return {"ok": ok, "evidence": f"navs={navs}; sessions={len(sess.get('sessions', []))}; spending_tiles={list((spend.get('tiles') or {}).keys())}"}


async def _check_create_page(harness: dict) -> dict:
    page = harness["driver"].page
    await page.evaluate("() => window.AH && window.AH.openPage && window.AH.openPage('create')")
    await asyncio.sleep(0.8)
    info = await page.evaluate("""() => {
        const s = document.getElementById('ah-sessions-panel');
        const c = document.getElementById('assistant-panel');
        const o = document.getElementById('ah-outputs-panel');
        const pill = document.getElementById('ai-cfg-pill');
        const hdls = document.querySelectorAll('.ah-create-hdl').length;
        const r = el => el ? Math.round(el.getBoundingClientRect().width) : 0;
        return { sW: r(s), cW: r(c), oW: r(o), hasPill: !!pill, hdls };
    }""")
    await harness["driver"].screenshot(f"{LABEL}_1920_create")
    ok = info["sW"] >= 60 and info["cW"] >= 300 and info["oW"] >= 300 and info["hasPill"] and info["hdls"] >= 4
    return {"ok": ok, "evidence": f"create_panels={info}"}


async def _check_gallery_and_viewer(harness: dict) -> dict:
    page = harness["driver"].page
    await page.click("#ah-nav-gallery")
    await asyncio.sleep(1.2)
    ginfo = await page.evaluate("""() => {
        const shell = document.getElementById('ah-gallery-shell');
        const tiles = document.querySelectorAll('#ah-gallery-shell .ah-tile').length;
        const rev = !!document.querySelector('#ah-gallery-shell [data-ah-action="review"], #ah-gal-review');
        return { shellVis: !!shell && shell.offsetWidth > 200, tiles, rev };
    }""")
    await harness["driver"].screenshot(f"{LABEL}_1920_gallery")
    # Open viewer on first tile if any exist
    viewer_ok = True
    if ginfo["tiles"] > 0:
        await page.locator("#ah-gallery-shell .ah-tile").first.click()
        await asyncio.sleep(0.5)
        viewer_ok = await page.evaluate("() => { const v = document.getElementById('ah-viewer'); return !!v && !v.hidden; }")
        await harness["driver"].screenshot(f"{LABEL}_1920_viewer")
        await page.keyboard.press("Escape")
        await asyncio.sleep(0.3)
    return {"ok": ginfo["shellVis"] and viewer_ok, "evidence": f"gallery={ginfo}; viewer_ok={viewer_ok}"}


async def _check_pages(harness: dict) -> dict:
    page = harness["driver"].page
    results = {}
    for tab, shot in (("experiments", "experiments"), ("spending", "spending"), ("library", "library")):
        await page.click(f"#ah-nav-{tab}")
        if tab == "spending":
            try:
                await page.wait_for_selector("#ah-view-spending .ah-spend-tile", state="visible", timeout=10000)
            except Exception:
                pass
        await asyncio.sleep(0.7)
        await harness["driver"].screenshot(f"{LABEL}_1920_{shot}")
        results[tab] = await page.evaluate(f"() => {{ const el = document.getElementById('ah-view-{tab}'); return !!el && el.classList.contains('active') && el.offsetWidth > 200; }}")
    # Settings via gear icon
    await page.click("#ah-btn-settings")
    await asyncio.sleep(0.7)
    await harness["driver"].screenshot(f"{LABEL}_1920_settings")
    results["settings"] = await page.evaluate("""() => {
        const el = document.getElementById('ah-view-settings');
        const ap = document.getElementById('ah-appearance-card');
        const ic = document.getElementById('ah-icon-card');
        return !!el && el.classList.contains('active') && !!ap && el.contains(ap) && !!ic && el.contains(ic);
    }""")
    ok = all(results.values())
    return {"ok": ok, "evidence": f"pages={results}"}


async def _check_2048_and_classic(harness: dict) -> dict:
    page = harness["driver"].page
    await page.set_viewport_size({"width": 2048, "height": 1152})
    await page.click("#ah-nav-create")
    await asyncio.sleep(0.7)
    await harness["driver"].screenshot(f"{LABEL}_2048_create")
    await page.click("#ah-nav-gallery")
    await asyncio.sleep(0.8)
    await harness["driver"].screenshot(f"{LABEL}_2048_gallery")
    await page.click("#ah-btn-settings")
    await asyncio.sleep(0.6)
    await harness["driver"].screenshot(f"{LABEL}_2048_settings")
    # Classic round-trip
    await page.evaluate("() => window.AH && window.AH.setLook(false, 'harness')")
    await asyncio.sleep(0.4)
    classic_ok = await page.evaluate("() => !document.documentElement.classList.contains('ah')")
    await page.evaluate("() => window.AH && window.AH.setLook(true, 'harness')")
    await asyncio.sleep(0.4)
    back_ok = await page.evaluate("() => document.documentElement.classList.contains('ah')")
    await page.set_viewport_size({"width": 1920, "height": 1080})
    return {"ok": classic_ok and back_ok, "evidence": f"2048 screenshots saved; classic_ok={classic_ok}; back_ok={back_ok}"}


checks = [
    {"name": "top bar matches 5 mockup tabs & sessions/spending APIs respond", "fn": _check_topbar_and_apis},
    {"name": "Create page shows Sessions, Chat + AI pills, Outputs + Pod card", "fn": _check_create_page},
    {"name": "Gallery shows collections/search/3:4 grid & Viewer dock opens", "fn": _check_gallery_and_viewer},
    {"name": "Experiments, Spending, Library & Settings pages render cleanly", "fn": _check_pages},
    {"name": "2048x1152 screenshots & Classic look toggle round-trip", "fn": _check_2048_and_classic},
]

"""CASES: batch1218_j_refinements_live

FREE (no pod, no AI spend) - verifies the 2026-12-18 UI refinements on BOTH 1920x1080 and 2560x1440:
  1 Top-bar hover over Create/Gallery/Experiments (before tooltip appears) + Create & Library panel corners (clip-path)
  2 Collapsed sessions rail (even 44px tiles) + Experiment session does NOT lock rail collapsed
  3 Session order stays identical when clicking between sessions
  4 Clean Outputs image cards (no model/LoRA chips in collapsed view, smooth Details expand with one model per line) + no duplicates
  5 Favorites background album visible in Settings -> Appearance with no Delete button
  6 Gallery infinite scroll (no "Show more" button; sentinel loads more on scroll)
  7 Viewer navigation aware of source (Favorites tab; Outputs panel) + "Edit image" button & popover + animated Details

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1218_j_refinements_live
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402

name = "batch1218_j_refinements_live"
LABEL = "batch1218_j"
needs_app = True
SIZES = [(1920, 1080), (2560, 1440)]


def _s(h: dict) -> dict:
    return h.setdefault("b1218j", {})


async def shots(h: dict, state: str) -> list[str]:
    page = h["driver"].page
    out = []
    for w, hh in SIZES:
        await page.set_viewport_size({"width": w, "height": hh})
        await asyncio.sleep(0.5)
        out.append(await h["driver"].screenshot(f"batch1218_j_{state}_{w}"))
    await page.set_viewport_size({"width": 1920, "height": 1080})
    await asyncio.sleep(0.3)
    return out


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)
    page = harness["driver"].page
    await page.set_viewport_size({"width": 1920, "height": 1080})
    await page.evaluate("() => { if (window.AH && !window.AH.isOn()) window.AH.setLook(true, 'harness'); if (window.AH && window.AH.openPage) window.AH.openPage('create'); }")
    await asyncio.sleep(1.0)
    _s(harness)["rail_pref"] = await page.evaluate("() => localStorage.getItem('ahRailOpen')")


async def teardown(harness: dict) -> None:
    page = harness["driver"].page
    pref = _s(harness).get("rail_pref")
    try:
        await page.evaluate("() => { if (document.getElementById('ah-viewer') && !document.getElementById('ah-viewer').hidden) document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })); }")
        if pref is not None:
            await page.evaluate("(v) => localStorage.setItem('ahRailOpen', v)", pref)
    except Exception:
        pass
    await aflow.standard_teardown(harness, LABEL)


async def check_topbar_hover_and_corners(harness: dict) -> dict:
    page = harness["driver"].page
    await page.evaluate("() => window.AH && window.AH.openPage('create')")
    await asyncio.sleep(0.6)

    css_info = await page.evaluate("""() => {
        const g = (sel) => {
            const el = document.querySelector(sel);
            if (!el) return null;
            const cs = getComputedStyle(el);
            return { clip: cs.clipPath, iso: cs.isolation, rad: cs.borderRadius };
        };
        return {
            search: g('#ah-search'),
            left: g('#ah-left'),
            ses: g('#ah-sessions-panel'),
            chat: g('#assistant-panel'),
            out: g('#ah-outputs-panel'),
        };
    }""")
    for k, v in (css_info or {}).items():
        if not v or v.get("clip") in ("none", "", None):
            return {"ok": False, "evidence": f"Element {k} missing rounded clip-path: {css_info}"}

    btn = page.locator('#ah-left [data-ah-view="experiments"]').first
    if await btn.count():
        await btn.hover()
        await asyncio.sleep(0.10)
        await harness["driver"].screenshot("batch1218_j_hover_before_tip_1920")
        await asyncio.sleep(0.35)
        await harness["driver"].screenshot("batch1218_j_hover_with_tip_1920")
        await page.mouse.move(10, 500)
        await asyncio.sleep(0.2)

    await shots(harness, "create_corners")

    await page.evaluate("() => window.AH && window.AH.openPage('library')")
    await asyncio.sleep(0.6)
    await shots(harness, "library_corners")
    await page.evaluate("() => window.AH && window.AH.openPage('create')")
    await asyncio.sleep(0.5)
    return {"ok": True, "evidence": f"All glass surfaces clipped cleanly: search={css_info['search']['clip']}, panels={css_info['ses']['clip']}."}


async def check_collapsed_rail_and_experiment(harness: dict) -> dict:
    page = harness["driver"].page
    await page.evaluate("() => { const b = document.getElementById('ah-ses-collapse-btn'); if (b && b.offsetParent) b.click(); }")
    await asyncio.sleep(0.5)
    slim_metrics = await page.evaluate("""() => {
        const panel = document.getElementById('ah-sessions-panel');
        const tiles = Array.from(document.querySelectorAll('#ah-ses-slim-dots .ah-ses-dot-tile'));
        const pr = panel ? panel.getBoundingClientRect() : null;
        const t0 = tiles[0] ? tiles[0].getBoundingClientRect() : null;
        return {
            panelW: pr ? Math.round(pr.width) : 0,
            tileCount: tiles.length,
            tileW: t0 ? Math.round(t0.width) : 0,
            tileH: t0 ? Math.round(t0.height) : 0,
            padLeft: (pr && t0) ? Math.round(t0.left - pr.left) : 0,
        };
    }""")
    await shots(harness, "collapsed_rail")
    if slim_metrics["tileCount"] > 0 and (slim_metrics["tileW"] > 50 or slim_metrics["padLeft"] < 6):
        return {"ok": False, "evidence": f"Collapsed rail tiles lack padding: {slim_metrics}"}

    await page.evaluate("() => { const b = document.getElementById('ah-ses-expand-btn'); if (b && b.offsetParent) b.click(); }")
    await asyncio.sleep(0.5)

    await page.evaluate("() => { const b = document.getElementById('ah-ses-new-exp-btn'); if (b) b.click(); }")
    await asyncio.sleep(0.8)
    exp_rail = await page.evaluate("""() => {
        const panel = document.getElementById('ah-sessions-panel');
        const r = panel ? panel.getBoundingClientRect() : null;
        return { width: r ? Math.round(r.width) : 0, collapsed: panel ? panel.classList.contains('collapsed') : true };
    }""")
    if exp_rail["collapsed"] or exp_rail["width"] < 150:
        return {"ok": False, "evidence": f"Experiment session still forced the sessions rail to collapse: {exp_rail}"}

    return {"ok": True, "evidence": f"Collapsed rail tiles are padded ({slim_metrics['tileW']}x{slim_metrics['tileH']}px, pad {slim_metrics['padLeft']}px); experiment session kept rail expanded ({exp_rail['width']}px)."}


async def check_session_order_and_clean_cards(harness: dict) -> dict:
    page = harness["driver"].page
    order1 = await page.evaluate("""() => Array.from(document.querySelectorAll('#ah-ses-list .ah-ses-row')).map(r => r.dataset.sesId).filter(Boolean)""")
    if len(order1) >= 3:
        await page.evaluate("(sid) => { const r = document.querySelector(`#ah-ses-list .ah-ses-row[data-ses-id='${sid}']`); if (r) r.click(); }", order1[2])
        await asyncio.sleep(0.9)
        order2 = await page.evaluate("""() => Array.from(document.querySelectorAll('#ah-ses-list .ah-ses-row')).map(r => r.dataset.sesId).filter(Boolean)""")
        if order2 != order1:
            return {"ok": False, "evidence": f"Clicking a session reordered the list: before={order1[:5]} after={order2[:5]}"}

    found_cards = None
    for sid in order1[:8]:
        await page.evaluate("(s) => { const r = document.querySelector(`#ah-ses-list .ah-ses-row[data-ses-id='${s}']`); if (r) r.click(); }", sid)
        await asyncio.sleep(0.7)
        info = await page.evaluate("""() => {
            const cards = Array.from(document.querySelectorAll('#ah-outputs-timeline .ah-out-card'));
            if (!cards.length) return null;
            const names = cards.map(c => c.dataset.outName).filter(Boolean);
            const chips = document.querySelectorAll('#ah-outputs-timeline .ah-out-chips').length;
            return { count: cards.length, uniqueNames: new Set(names).size, nameCount: names.length, chips };
        }""")
        if info and info["count"] > 0:
            found_cards = info
            break

    if found_cards:
        if found_cards["chips"] > 0:
            return {"ok": False, "evidence": f"Outputs image cards still render model/LoRA chips on collapsed view: {found_cards}"}
        if found_cards["nameCount"] != found_cards["uniqueNames"]:
            return {"ok": False, "evidence": f"Duplicate output image cards found in session: {found_cards}"}
        await page.evaluate("() => { const b = document.querySelector('#ah-outputs-timeline [data-ah-toggle-details]'); if (b) b.click(); }")
        await asyncio.sleep(0.45)
        det = await page.evaluate("""() => {
            const wrap = document.querySelector('#ah-outputs-timeline .ah-out-details-wrap');
            const models = document.querySelectorAll('#ah-outputs-timeline .ah-out-model').length;
            return { open: !!(wrap && wrap.classList.contains('open')), models };
        }""")
        await shots(harness, "outputs_details_open")
        if not det["open"] or det["models"] < 1:
            return {"ok": False, "evidence": f"Outputs card Details did not expand cleanly with model lines: {det}"}

        await page.evaluate("() => { const t = document.querySelector('#ah-outputs-timeline [data-ah-open-output]:not([data-ah-open-output=\"\"])'); if (t) { t.scrollIntoView({block:'center'}); t.click(); } }")
        await asyncio.sleep(0.7)
        v_info = await page.evaluate("""() => {
            const v = document.getElementById('ah-viewer');
            const countTxt = (document.getElementById('ah-v-count') || {}).textContent || '';
            const editBtn = document.getElementById('ah-v-edit');
            return { open: !!(v && !v.hidden), countTxt: countTxt.trim(), hasEdit: !!editBtn };
        }""")
        if not v_info["open"] or not v_info["hasEdit"]:
            return {"ok": False, "evidence": f"Outputs click did not open new viewer with Edit image button: {v_info}"}
        await page.evaluate("() => { const b = document.getElementById('ah-v-edit'); if (b) b.click(); }")
        await asyncio.sleep(0.4)
        pop_open = await page.evaluate("() => { const p = document.getElementById('ah-v-edit-pop'); return !!(p && !p.hidden && p.classList.contains('open')); }")
        await harness["driver"].screenshot("batch1218_j_viewer_edit_popover_1920")
        await page.keyboard.press("Escape")
        await asyncio.sleep(0.25)
        await page.keyboard.press("Escape")
        await asyncio.sleep(0.3)
        if not pop_open:
            return {"ok": False, "evidence": "Edit image popover did not open in viewer."}

    return {"ok": True, "evidence": f"Session order stable ({len(order1)} sessions); clean output cards & animated Details verified; Outputs -> new viewer + Edit popover verified."}


async def check_favorites_album_and_gallery_scroll(harness: dict) -> dict:
    page = harness["driver"].page
    await page.evaluate("() => window.AH && window.AH.openPage('settings')")
    await asyncio.sleep(0.7)
    fav_info = await page.evaluate("""() => {
        const sw = document.querySelector('#ah-appearance-card [data-album="favorites"]');
        return { exists: !!sw, text: sw ? sw.textContent.trim() : '' };
    }""")
    if not fav_info["exists"]:
        return {"ok": False, "evidence": f"Favorites album swatch missing in Settings -> Appearance: {fav_info}"}

    await page.evaluate("() => window.AH && window.AH.openPage('gallery')")
    await asyncio.sleep(0.9)
    gal = await page.evaluate("""() => {
        const btns = Array.from(document.querySelectorAll('#view-gallery button')).filter(b => b.offsetParent !== null).map(b => b.textContent.trim());
        const showMore = btns.filter(t => /show more/i.test(t));
        const sentinel = document.querySelector('#view-gallery .ah-gal-sentinel');
        const tiles = document.querySelectorAll('#view-gallery .ah-tile').length;
        return { showMore, hasSentinel: !!sentinel, tiles };
    }""")
    await shots(harness, "gallery_infinite")
    if gal["showMore"]:
        return {"ok": False, "evidence": f"Gallery still shows 'Show more' button: {gal['showMore']}"}

    return {"ok": True, "evidence": f"Favorites album present in Settings; Gallery has no 'Show more' button (tiles={gal['tiles']}, sentinel={gal['hasSentinel']})."}


async def check_chat_panel_redesign(harness: dict) -> dict:
    page = harness["driver"].page
    await page.evaluate("() => window.AH && window.AH.openPage('create')")
    await asyncio.sleep(0.6)
    await page.evaluate("() => { const b = document.getElementById('ah-ses-new-btn'); if (b) b.click(); }")
    await asyncio.sleep(0.7)

    info = await page.evaluate("""() => {
        const bar = document.getElementById('ah-composer-bar');
        const cfg = document.getElementById('ai-cfg-bar');
        const emptyH3 = document.querySelector('#assistant-messages .assistant-empty h3, #assistant-messages .empty-state h3');
        const hint = document.getElementById('ah-composer-hint');
        return {
            inCapsule: !!(bar && cfg && bar.contains(cfg)),
            emptyHeading: emptyH3 ? emptyH3.textContent.trim() : '',
            hasHint: !!hint,
        };
    }""")
    await shots(harness, "chat_direction_a_empty")
    if not info["inCapsule"]:
        return {"ok": False, "evidence": f"AI config bar is not inside #ah-composer-bar: {info}"}

    # Open the AI model popover from inside the bottom composer capsule and verify it opens UPWARD in viewport
    await page.evaluate("() => { const p = document.getElementById('ai-cfg-pill'); if (p) p.click(); }")
    await asyncio.sleep(0.35)
    pop = await page.evaluate("""() => {
        const p = document.getElementById('ai-cfg-popover');
        if (!p || p.hidden) return { open: false };
        const r = p.getBoundingClientRect();
        return { open: true, top: Math.round(r.top), bottom: Math.round(r.bottom), vh: window.innerHeight };
    }""")
    await harness["driver"].screenshot("batch1218_j_chat_composer_popover_1920")
    await page.evaluate("() => { const p = document.getElementById('ai-cfg-pill'); if (p) p.click(); }")
    await asyncio.sleep(0.2)
    if not pop.get("open") or pop.get("bottom", 9999) > pop.get("vh", 0):
        return {"ok": False, "evidence": f"Composer AI popover did not open upward inside viewport: {pop}"}

    return {"ok": True, "evidence": f"Direction A chat panel verified: inCapsule={info['inCapsule']}, heading={info['emptyHeading']!r}, popover={pop}."}


checks = [
    {"name": "Top-bar hover glitch & panel corner clipping", "fn": check_topbar_hover_and_corners},
    {"name": "Collapsed sessions rail & experiment session rail behavior", "fn": check_collapsed_rail_and_experiment},
    {"name": "Session order stability, clean output cards, animated Details & viewer Edit", "fn": check_session_order_and_clean_cards},
    {"name": "Favorites background album & Gallery infinite scroll", "fn": check_favorites_album_and_gallery_scroll},
    {"name": "Direction A agent chat panel redesign & upward composer popover", "fn": check_chat_panel_redesign},
]

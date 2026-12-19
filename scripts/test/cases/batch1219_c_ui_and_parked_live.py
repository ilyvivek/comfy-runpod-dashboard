"""CASES: batch1219_c_ui_and_parked_live

FREE live checks through the real UI (no pod, no AI spend) covering the 2026-12-19 batch:
  0 Fix 2026-12-19: chat messages sit in a centred column (max ~760 px), rail open and collapsed, both screens
  0a Harness finding 2026-12-19: saved-picture / album swatches are hidden while Hide Images is on
  0b Harness finding 2026-12-19: the Settings "Window" card is not clipped by the glass card's rounded mask
  1 Item 2: Collapsing the Sessions rail leaves Outputs stationary; only the chat panel left edge grows (1920x1080 & 2560x1440)
  2 Item 3: Picking a preset swatch while Hide Images is ON saves hide_preset separately without altering normal bg
  3 Item 4: Three-dots session menu button (#ah-session-menu-btn) is removed from the chat header
  4 Item 5: "Where to generate" (#compute-provider-select) and AI model pill (.ai-cfg-pill) fit their text tightly
  5 Item 1 UI: Faster Pods (Park & Keep-Warm) settings card renders with defaults (5 min / 60 min) and saves cleanly

Screenshots are captured at both 1920x1080 and 2560x1440.
Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1219_c_ui_and_parked_live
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

name = "batch1219_c_ui_and_parked_live"
LABEL = "batch1219_c"
needs_app = True
SIZES = [(1920, 1080), (2560, 1440)]


def _req(base: str, path: str, method: str = "GET", payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    rq = urllib.request.Request(
        f"{base}{path}", data=data, method=method, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(rq, timeout=20) as r:
        raw = r.read().decode("utf-8", "replace")
        return json.loads(raw) if raw.strip() else {}


async def _shot_both(harness: dict, tag: str) -> list[str]:
    page = harness["driver"].page
    paths: list[str] = []
    for w, h in SIZES:
        await page.set_viewport_size({"width": w, "height": h})
        await asyncio.sleep(0.5)
        paths.append(await harness["driver"].screenshot(f"{LABEL}_{tag}_{w}x{h}"))
    await page.set_viewport_size({"width": 1920, "height": 1080})
    return paths


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)
    base = app_base(harness)
    page = harness["driver"].page
    await page.set_viewport_size({"width": 1920, "height": 1080})
    harness["_orig_appearance"] = await asyncio.to_thread(_req, base, "/api/appearance")
    harness["_orig_parked"] = await asyncio.to_thread(_req, base, "/api/pods/parked")
    await page.evaluate(
        "() => { if (window.AH && !window.AH.isOn()) window.AH.setLook(true, 'harness'); if (window.AH && window.AH.openPage) window.AH.openPage('create'); }"
    )
    await asyncio.sleep(0.8)


async def teardown(harness: dict) -> None:
    base = app_base(harness)
    page = harness["driver"].page
    try:
        await page.evaluate(
            "() => { if (window.AH) { window.AH.setHide(false, 'teardown'); window.AH.openPage('create'); } }"
        )
    except Exception:
        pass
    try:
        orig_ap = (harness.get("_orig_appearance") or {}).get("settings") or {}
        if orig_ap:
            await asyncio.to_thread(_req, base, "/api/appearance", "POST", orig_ap)
    except Exception:
        pass
    try:
        orig_ps = (harness.get("_orig_parked") or {}).get("settings") or {}
        if orig_ps:
            await asyncio.to_thread(_req, base, "/api/pods/parked/settings", "POST", orig_ps)
    except Exception:
        pass
    await aflow.standard_teardown(harness, LABEL)


async def check_outputs_stationary_on_rail_collapse(harness: dict) -> dict:
    """Item 2: Collapsing Sessions rail must not move/resize Outputs; only chat left edge grows."""
    page = harness["driver"].page
    await page.evaluate("() => window.AH && window.AH.openPage && window.AH.openPage('create')")
    await asyncio.sleep(0.5)

    results = []
    ok = True
    for w, h in SIZES:
        await page.set_viewport_size({"width": w, "height": h})
        await asyncio.sleep(0.5)

        # Ensure rail is open first
        await page.evaluate("""() => {
            const ses = document.getElementById('ah-sessions-panel');
            const btn = document.getElementById('ah-ses-expand-btn');
            if (ses && ses.classList.contains('collapsed') && btn) btn.click();
        }""")
        await asyncio.sleep(0.45)
        open_rect = await page.evaluate("""() => {
            const out = document.getElementById('ah-outputs-panel');
            const chat = document.getElementById('assistant-panel');
            const ses = document.getElementById('ah-sessions-panel');
            const r = el => el ? el.getBoundingClientRect().toJSON() : null;
            return { out: r(out), chat: r(chat), ses: r(ses), collapsed: ses ? ses.classList.contains('collapsed') : null };
        }""")
        await harness["driver"].screenshot(f"{LABEL}_rail_open_{w}x{h}")

        # Collapse rail
        await page.evaluate("""() => {
            const btn = document.getElementById('ah-ses-collapse-btn');
            if (btn) btn.click();
        }""")
        await asyncio.sleep(0.45)
        closed_rect = await page.evaluate("""() => {
            const out = document.getElementById('ah-outputs-panel');
            const chat = document.getElementById('assistant-panel');
            const ses = document.getElementById('ah-sessions-panel');
            const r = el => el ? el.getBoundingClientRect().toJSON() : null;
            return { out: r(out), chat: r(chat), ses: r(ses), collapsed: ses ? ses.classList.contains('collapsed') : null };
        }""")
        await harness["driver"].screenshot(f"{LABEL}_rail_collapsed_{w}x{h}")

        # Re-open rail
        await page.evaluate("""() => {
            const btn = document.getElementById('ah-ses-expand-btn');
            if (btn) btn.click();
        }""")
        await asyncio.sleep(0.35)

        o1, o2 = open_rect["out"], closed_rect["out"]
        c1, c2 = open_rect["chat"], closed_rect["chat"]
        if not (o1 and o2 and c1 and c2):
            ok = False
            results.append(f"{w}x{h}: missing panel rects")
            continue
        dx_out = abs(o2["left"] - o1["left"])
        dw_out = abs(o2["width"] - o1["width"])
        chat_grew_left = (c1["left"] - c2["left"]) > 40 and (c2["width"] - c1["width"]) > 40
        chat_right_fixed = abs(c2["right"] - c1["right"]) <= 2.0
        step_ok = (closed_rect["collapsed"] is True) and dx_out <= 1.5 and dw_out <= 1.5 and chat_grew_left and chat_right_fixed
        if not step_ok:
            ok = False
        results.append(
            f"{w}x{h}: out_dx={dx_out:.1f}px out_dw={dw_out:.1f}px chat_left={c1['left']:.0f}->{c2['left']:.0f} chat_right_diff={abs(c2['right']-c1['right']):.1f}px"
        )

    await page.set_viewport_size({"width": 1920, "height": 1080})
    return {"ok": ok, "evidence": "; ".join(results)}


async def check_hidden_mode_preset(harness: dict) -> dict:
    """Item 3: Picking a preset swatch while Hide Images is ON saves hide_preset separately."""
    base = app_base(harness)
    page = harness["driver"].page
    orig_bg = ((harness.get("_orig_appearance") or {}).get("settings") or {}).get("app", {}).get("bg")

    await page.evaluate("() => { window.AH.openPage('settings'); window.AH.setHide(true, 'harness'); }")
    await asyncio.sleep(0.7)

    # Pick preset index 2 while hidden
    clicked = await page.evaluate("""() => {
        const sw = document.querySelector('[data-ap-preset="2"], .ah-ap-preset[data-idx="2"], [data-preset="2"]');
        if (!sw) {
            const all = Array.from(document.querySelectorAll('#ah-ap-card button, .ah-ap-swatches button, [data-preset]'));
            return { found: false, count: all.length, sample: all.slice(0, 6).map(e => e.outerHTML.slice(0, 120)) };
        }
        sw.click();
        return { found: true, note: (document.getElementById('ah-ap-hide-note') || {}).textContent || '' };
    }""")
    await asyncio.sleep(0.7)
    await _shot_both(harness, "hide_preset_settings")

    after_hidden = await asyncio.to_thread(_req, base, "/api/appearance")
    app_part = (after_hidden.get("settings") or {}).get("app") or {}
    saved_hp = app_part.get("hide_preset")
    saved_bg = app_part.get("bg")

    await page.evaluate("() => window.AH.setHide(false, 'harness')")
    await asyncio.sleep(0.5)

    ok = bool(clicked.get("found")) and saved_hp == 2 and saved_bg == orig_bg
    return {
        "ok": ok,
        "evidence": f"clicked={clicked}; saved hide_preset={saved_hp}; normal bg preserved={saved_bg == orig_bg}",
    }


async def check_three_dots_removed_and_tight_controls(harness: dict) -> dict:
    """Items 4 & 5: #ah-session-menu-btn is gone; #compute-provider-select & .ai-cfg-pill fit their text."""
    page = harness["driver"].page
    await page.evaluate("() => window.AH && window.AH.openPage && window.AH.openPage('create')")
    await asyncio.sleep(0.5)

    info = await page.evaluate("""() => {
        const dots = document.getElementById('ah-session-menu-btn');
        const sel = document.getElementById('compute-provider-select');
        const pill = document.querySelector('#assistant-panel .ah-composer-bar .ai-cfg-pill:not(.ai-usage-pill)');
        const csSel = sel ? getComputedStyle(sel) : null;
        const csPill = pill ? getComputedStyle(pill) : null;
        const rSel = sel ? sel.getBoundingClientRect() : null;
        const rPill = pill ? pill.getBoundingClientRect() : null;
        const selText = sel && sel.selectedOptions && sel.selectedOptions[0] ? sel.selectedOptions[0].textContent.trim() : '';
        const pillText = pill ? pill.textContent.trim() : '';
        return {
            dotsExists: !!dots,
            selWidth: rSel ? Math.round(rSel.width) : null,
            selFieldSizing: csSel ? (csSel.fieldSizing || '') : '',
            selText,
            pillWidth: rPill ? Math.round(rPill.width) : null,
            pillPaddingL: csPill ? csPill.paddingLeft : '',
            pillPaddingR: csPill ? csPill.paddingRight : '',
            pillText,
        };
    }""")
    await _shot_both(harness, "composer_controls")

    ok = (
        (not info["dotsExists"])
        and info["selWidth"] is not None
        and info["selWidth"] <= 190
        and info["pillWidth"] is not None
        and info["pillWidth"] <= 205
    )
    return {"ok": ok, "evidence": json.dumps(info)}


async def check_parked_pod_settings_and_api(harness: dict) -> dict:
    """Item 1 UI: Faster Pods (Park & Keep-Warm) settings render with defaults and persist."""
    base = app_base(harness)
    page = harness["driver"].page
    await page.evaluate("() => window.AH && window.AH.openPage && window.AH.openPage('settings')")
    await asyncio.sleep(0.7)

    api0 = await asyncio.to_thread(_req, base, "/api/pods/parked")
    ui = await page.evaluate("""() => {
        const box = document.getElementById('ah-parked-settings');
        if (!box) return { found: false };
        box.scrollIntoView({ block: 'center' });
        const txt = box.textContent || '';
        const inputs = Array.from(box.querySelectorAll('input[type="number"]')).map(i => ({ id: i.id, val: i.value }));
        const toggles = Array.from(box.querySelectorAll('button[aria-pressed]')).map(b => ({ id: b.id, pressed: b.getAttribute('aria-pressed') }));
        return { found: true, hasHelper: /closed|close the app/i.test(txt), inputs, toggles };
    }""")
    await asyncio.sleep(0.4)
    await _shot_both(harness, "parked_settings_card")

    # Round-trip settings update via API
    updated = await asyncio.to_thread(
        _req, base, "/api/pods/parked/settings", "POST", {"keep_warm_minutes": 7, "parked_idle_terminate_minutes": 45}
    )
    s_upd = updated.get("settings") or {}
    # Restore defaults immediately
    await asyncio.to_thread(
        _req, base, "/api/pods/parked/settings", "POST", {"keep_warm_minutes": 5, "parked_idle_terminate_minutes": 60}
    )

    s0 = api0.get("settings") or {}
    ok = (
        bool(ui.get("found"))
        and bool(ui.get("hasHelper"))
        and s0.get("keep_warm_minutes") == 5
        and s0.get("parked_idle_terminate_minutes") == 60
        and s_upd.get("keep_warm_minutes") == 7
        and s_upd.get("parked_idle_terminate_minutes") == 45
    )
    return {
        "ok": ok,
        "evidence": f"ui={json.dumps(ui)}; initial_settings={json.dumps(s0)}; updated_ok={s_upd.get('keep_warm_minutes')==7}",
    }


async def check_chat_column_centred(harness: dict) -> dict:
    """2026-12-19 fix: chat messages sit in a centred column at most 760 px wide, rail open and collapsed."""
    page = harness["driver"].page
    await page.evaluate("() => window.AH && window.AH.openPage && window.AH.openPage('create')")
    await asyncio.sleep(0.5)
    measure = """() => {
        const box = document.getElementById('assistant-messages');
        if (!box) return null;
        const r = box.getBoundingClientRect();
        const cs = getComputedStyle(box);
        const pl = parseFloat(cs.paddingLeft), pr = parseFloat(cs.paddingRight);
        return { panelW: Math.round(r.width), colW: Math.round(r.width - pl - pr), pl: Math.round(pl), pr: Math.round(pr),
                 colLeft: Math.round(r.left + pl), colRight: Math.round(r.right - pr) };
    }"""
    results, ok = [], True
    for w, h in SIZES:
        await page.set_viewport_size({"width": w, "height": h})
        await asyncio.sleep(0.5)
        for state, btn in (("open", "ah-ses-expand-btn"), ("collapsed", "ah-ses-collapse-btn")):
            await page.evaluate(
                "(args) => { const ses = document.getElementById('ah-sessions-panel'); const want = args[0] === 'collapsed';"
                " if (ses && ses.classList.contains('collapsed') !== want) { const b = document.getElementById(args[1]); if (b) b.click(); } }",
                [state, btn],
            )
            await asyncio.sleep(0.5)
            m = await page.evaluate(measure)
            await harness["driver"].screenshot(f"{LABEL}_chat_column_{state}_{w}x{h}")
            step_ok = bool(m) and m["colW"] <= 762 and abs(m["pl"] - m["pr"]) <= 2
            ok = ok and step_ok
            results.append(f"{w}x{h} rail {state}: {m}")
        await page.evaluate("() => { const b = document.getElementById('ah-ses-expand-btn'); const s = document.getElementById('ah-sessions-panel'); if (s && s.classList.contains('collapsed') && b) b.click(); }")
    await page.set_viewport_size({"width": 1920, "height": 1080})
    return {"ok": ok, "evidence": "; ".join(results)}


async def check_hidden_mode_hides_picture_swatches(harness: dict) -> dict:
    """Harness finding 2026-12-19: saved-picture / album swatches must not show while images are hidden."""
    page = harness["driver"].page
    await page.evaluate("() => { window.AH.openPage('settings'); window.AH.setHide(true, 'harness'); }")
    await asyncio.sleep(0.8)
    info = await page.evaluate("""() => {
        const sw = Array.from(document.querySelectorAll('.ah-sw[style*="background-image"]'));
        return { count: sw.length, visible: sw.filter(e => getComputedStyle(e).backgroundImage !== 'none').map(e => e.id) };
    }""")
    await _shot_both(harness, "hidden_mode_swatches")
    await page.evaluate("() => window.AH.setHide(false, 'harness')")
    await asyncio.sleep(0.5)
    shown_again = await page.evaluate("""() => Array.from(document.querySelectorAll('.ah-sw[style*="background-image"]'))
        .filter(e => getComputedStyle(e).backgroundImage !== 'none').length""")
    ok = info["count"] == 0 or (not info["visible"] and shown_again == info["count"])
    return {"ok": ok, "evidence": f"picture swatches={info['count']}; still showing a picture while hidden={info['visible']}; showing again after un-hide={shown_again}"}


async def check_settings_window_heading_not_clipped(harness: dict) -> dict:
    """Harness finding 2026-12-19: the Window card's rounded clip cut its first letters ("Vindow")."""
    page = harness["driver"].page
    await page.evaluate("() => { window.AH.setHide(false, 'harness'); window.AH.openPage('settings'); }")
    await asyncio.sleep(0.8)
    info = await page.evaluate("""() => {
        const out = {};
        for (const id of ['ah-window-card', 'ah-icon-card', 'ah-appearance-card']) {
            const el = document.getElementById(id);
            if (el) out[id] = getComputedStyle(el).clipPath;
        }
        const w = document.getElementById('ah-window-card');
        if (w) w.scrollIntoView({ block: 'center' });
        return out;
    }""")
    await asyncio.sleep(0.5)
    await _shot_both(harness, "settings_window_card")
    ok = bool(info.get("ah-window-card") is not None) and all(v in ("none", "") for v in info.values())
    return {"ok": ok, "evidence": f"clip-path per Settings card (expected none)={json.dumps(info)}"}


checks = [
    {"name": "hidden mode hides picture swatches", "fn": check_hidden_mode_hides_picture_swatches},
    {"name": "settings window heading not clipped", "fn": check_settings_window_heading_not_clipped},
    {"name": "chat messages sit in a centred column", "fn": check_chat_column_centred},
    {"name": "outputs stay stationary when Sessions rail collapses", "fn": check_outputs_stationary_on_rail_collapse},
    {"name": "Hide Images saves separate background preset", "fn": check_hidden_mode_preset},
    {"name": "three-dots button removed and composer controls fit text", "fn": check_three_dots_removed_and_tight_controls},
    {"name": "Faster Pods (Park & Keep-Warm) settings UI and API", "fn": check_parked_pod_settings_and_api},
]

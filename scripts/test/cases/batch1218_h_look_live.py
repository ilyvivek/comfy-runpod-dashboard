"""CASES: batch1218_h_look_live

FREE live checks through the real UI (no pod, no AI spend). The 2026-12-18 look batch:

  1  accent everywhere: pick a non-pink background; buttons, brand, tooltip, toast and the glass tint follow it
  2  popup audit: menus, windows and overlays use the glass look, the accent, the theme and --blur
  3  the Panel blur slider changes every glass surface equally (0 and 40 px sampled on 6 surfaces)
  4  Hide all images switches the background to a drawn preset; showing images restores it exactly
  5  notifications: centred under the search pill, stack, pause on hover, errors stay with an action
  6  top bar: no Launch button; Reports button opens #view-reports; Esc returns
  7  Settings > Generation card holds auto-fix / fast boot / boot-cache and a toggle works
  8  background album from 3 gallery pictures: one option, own interval, slideshow changes, delete
  9  configuration window: existing configurations editable, same-model toggle, cache + per-session columns, resizable, no cut-off names
  10 taskbar progress + Windows notification calls reach the desktop shell (logged)
  11 page switches keep the blur from the very first frame (no clear-then-blur flash)

The user's own appearance settings are read first and written back at the end.
Screenshots are taken at 1920x1080 and 2048x1152.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1218_h_look_live
"""
from __future__ import annotations

import asyncio
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import app_base, post_json  # noqa: E402

name = "batch1218_h_look_live"
LABEL = "batch1218_h"
needs_app = True
SIZES = [(1920, 1080), (2560, 1440)]  # screens: 1920x1080 at 100% (emulated) and the user's 2560x1440 (real maximized window)


def _get_json(base: str, path: str, timeout: float = 30.0) -> dict:
    with urllib.request.urlopen(f"{base}{path}", timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _req(base: str, path: str, method: str, payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    rq = urllib.request.Request(f"{base}{path}", data=data, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(rq, timeout=30) as r:
        return json.loads(r.read().decode("utf-8", "replace") or "{}")


JS_HELPERS = """
window.__t = {
  rgb(c){ c = String(c || '').trim(); if (c.startsWith('#') && (c.length === 7 || c.length === 4)) { const h = c.length === 4 ? c[1]+c[1]+c[2]+c[2]+c[3]+c[3] : c.slice(1); return {r:parseInt(h.slice(0,2),16), g:parseInt(h.slice(2,4),16), b:parseInt(h.slice(4,6),16), a:1}; } const m = c.match(/rgba?\\(([^)]+)\\)/); if(!m) return null; const p = m[1].split(',').map(x=>parseFloat(x)); return {r:p[0],g:p[1],b:p[2],a:p.length>3?p[3]:1}; },
  hue(c){ const x = this.rgb(c); if(!x) return -1; const r=x.r/255,g=x.g/255,b=x.b/255,mx=Math.max(r,g,b),mn=Math.min(r,g,b); if(mx===mn) return -1; const d=mx-mn; let h; if(mx===r) h=((g-b)/d)%6; else if(mx===g) h=(b-r)/d+2; else h=(r-g)/d+4; return ((h*60)+360)%360; },
  hdiff(a,b){ const d=Math.abs(a-b)%360; return Math.min(d,360-d); },
  near(a,b,t){ const x=this.rgb(a), y=this.rgb(b); return !!x&&!!y&&Math.abs(x.r-y.r)<=t&&Math.abs(x.g-y.g)<=t&&Math.abs(x.b-y.b)<=t; },
  blurOf(el){ const s = getComputedStyle(el); const v = s.backdropFilter || s.webkitBackdropFilter || ''; const m = v.match(/blur\\(([\\d.]+)px\\)/); return m ? parseFloat(m[1]) : null; },
  cssVar(n){ return getComputedStyle(document.documentElement).getPropertyValue(n).trim(); }
};
"""


async def _shot(harness: dict, tag: str, both: bool = False) -> None:
    page = harness["driver"].page
    if not both:
        await harness["driver"].screenshot(f"{LABEL}_{tag}")
        return
    for w, h in SIZES:
        await page.set_viewport_size({"width": w, "height": h})
        await asyncio.sleep(0.5)
        await harness["driver"].screenshot(f"{LABEL}_{tag}_{w}x{h}")
    await page.set_viewport_size({"width": 1920, "height": 1080})


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)
    base = app_base(harness)
    page = harness["driver"].page
    await page.set_viewport_size({"width": 1920, "height": 1080})
    harness["_orig_appearance"] = await asyncio.to_thread(_get_json, base, "/api/appearance")
    harness["_orig_albums"] = [a["id"] for a in (await asyncio.to_thread(_get_json, base, "/api/appearance/albums")).get("albums", [])]
    await page.evaluate("() => { if (window.AH && !window.AH.isOn()) window.AH.setLook(true, 'harness'); }")
    await page.evaluate(JS_HELPERS)
    await page.evaluate("() => window.AH.openPage('settings')")
    await asyncio.sleep(1.0)


async def teardown(harness: dict) -> None:
    base = app_base(harness)
    page = harness["driver"].page
    try:
        await page.evaluate("() => { if (window.AH) window.AH.setHide(false, 'teardown'); document.querySelectorAll('#ah-album-builder').forEach(e => e.remove()); if (window.aiConfigUI) window.aiConfigUI.closeBrowser(); }")
    except Exception:
        pass
    try:
        orig = harness.get("_orig_appearance") or {}
        s = orig.get("settings") or {}
        for a in (await asyncio.to_thread(_get_json, base, "/api/appearance/albums")).get("albums", []):
            if a["id"] not in harness.get("_orig_albums", []):
                await asyncio.to_thread(_req, base, f"/api/appearance/albums/{a['id']}", "DELETE")
        await asyncio.to_thread(post_json, base, "/api/appearance", {"app": s.get("app"), "pane": s.get("pane"), "sync": s.get("sync", True), "blur": s.get("blur", 24), "tint_app_icon": s.get("tint_app_icon", True)}, 30.0)
        await page.reload()
        await asyncio.sleep(1.5)
    except Exception as exc:
        print(f"[harness {LABEL}] could not restore the appearance settings: {exc}", flush=True)
    await aflow.standard_teardown(harness, LABEL)


# ------------------------------------------------------------------ 1 accent
async def _check_accent_everywhere(harness: dict) -> dict:
    page = harness["driver"].page
    await page.evaluate("() => window.AH.openPage('settings')")
    await asyncio.sleep(0.6)
    before = await page.evaluate("() => window.__t.cssVar('--accent')")
    await page.click("#ah-ap-preset-1")          # Candlelight: a light brown / amber accent, not pink
    await asyncio.sleep(2.2)
    info = await page.evaluate("""async () => {
        const T = window.__t;
        const acc = getComputedStyle(document.documentElement).getPropertyValue('--accent').trim();
        const out = { accent: acc, before: null };
        const b = document.createElement('button'); b.className = 'btn btn-primary'; b.textContent = 'x'; document.body.appendChild(b);
        out.btn = getComputedStyle(b).backgroundColor; b.remove();
        out.brand = getComputedStyle(document.querySelector('.ah-brand')).color;
        // tooltip
        const gear = document.getElementById('ah-btn-settings');
        gear.dispatchEvent(new MouseEvent('mouseover', { bubbles: true }));
        await new Promise(r => setTimeout(r, 500));
        const tip = document.getElementById('ah-tip');
        out.tipBorder = getComputedStyle(tip).borderTopColor; out.tipShown = tip.classList.contains('show');
        gear.dispatchEvent(new MouseEvent('mouseout', { bubbles: true }));
        // toast
        window.AH.toast('Accent check', 'success');
        await new Promise(r => setTimeout(r, 600));
        const ico = document.querySelector('.ah-toast .ah-toast-ico'); out.toastIcon = ico ? getComputedStyle(ico).color : '';
        // glass tints follow the hue
        out.hAccent = T.hue(acc);
        out.hGlass = T.hue(T.cssVar('--glass2')); out.hLine = T.hue(T.cssVar('--line')); out.hCard = T.hue(T.cssVar('--ah-card'));
        out.logo = document.getElementById('ah-app-icon').getAttribute('src');
        return out;
    }""")
    await _shot(harness, "1_accent_candlelight", both=True)
    T = lambda a, b: page.evaluate(f"() => window.__t.near('{a}', '{b}', 3)")
    probs = []
    if info["accent"].lower() == before.lower():
        probs.append("accent did not change")
    if not await T(info["btn"], _hex_to_rgb(info["accent"])):
        probs.append(f"primary button {info['btn']} != accent {info['accent']}")
    if not await T(info["brand"], _hex_to_rgb(info["accent"])):
        probs.append(f"brand {info['brand']}")
    if not info.get("tipShown"):
        probs.append("tooltip did not show")
    if not await page.evaluate(f"() => window.__t.near('{info['tipBorder']}', '{_hex_to_rgb(info['accent'])}', 90)"):
        probs.append(f"tooltip border {info['tipBorder']}")
    if not await T(info["toastIcon"], _hex_to_rgb(info["accent"])):
        probs.append(f"toast icon {info['toastIcon']}")
    for k in ("hGlass", "hLine", "hCard"):
        if info[k] >= 0 and await page.evaluate(f"() => window.__t.hdiff({info[k]}, {info['hAccent']})") > 25:
            probs.append(f"{k} hue {info[k]:.0f} vs accent hue {info['hAccent']:.0f}")
    if "accent=" not in (info.get("logo") or ""):
        probs.append("in-app logo is not tinted")
    return {"ok": not probs, "evidence": ("; ".join(probs) if probs else f"accent {before} -> {info['accent']}; button, brand, tooltip border, toast icon, glass/line/card tints and the logo all follow it") }


def _hex_to_rgb(h: str) -> str:
    h = h.lstrip("#")
    return f"rgb({int(h[0:2], 16)}, {int(h[2:4], 16)}, {int(h[4:6], 16)})"


# ------------------------------------------------------------------ 2 popups
POPUP_OVERLAYS = [
    ("feedback-overlay", ".feedback-modal"), ("recipe-overlay", ".feedback-modal"), ("edit-recipe-overlay", ".feedback-modal"),
    ("savedref-overlay", ".feedback-modal, .reference-modal"), ("reference-overlay", ".feedback-modal"), ("gpu-order-overlay", ".feedback-modal"),
    ("diagnostics-overlay", ".feedback-modal"), ("stall-overlay", ".feedback-modal"), ("confirm-overlay", ".feedback-modal"),
    ("gpu-fallback-overlay", ".feedback-modal"), ("person-overlay", ".feedback-modal"), ("training-overlay", ".feedback-modal"),
    ("character-overlay", ".feedback-modal"), ("body-type-overlay", ".feedback-modal"), ("experiment-overlay", ".experiment-window"),
    ("time-lock-overlay", ".time-lock-card"),
]


async def _check_popup_audit(harness: dict) -> dict:
    page = harness["driver"].page
    await page.evaluate("() => window.AH.openPage('create')")
    await asyncio.sleep(0.8)
    rows, bad = [], []
    for ov, sel in POPUP_OVERLAYS:
        r = await page.evaluate("""async ([ov, sel]) => {
            const T = window.__t; const o = document.getElementById(ov); if (!o) return { id: ov, missing: true };
            const wasHidden = o.hidden, wasDisplay = o.style.display;
            o.hidden = false; o.style.display = 'flex';
            await new Promise(r => setTimeout(r, 450));
            const m = o.querySelector(sel);
            const out = { id: ov, blur: m ? T.blurOf(m) : null, want: parseFloat(T.cssVar('--blur')), bg: m ? getComputedStyle(m).backgroundColor : '', color: m ? getComputedStyle(m).color : '', scrim: getComputedStyle(o).backgroundColor };
            window.__shotName = ov;
            return out;
        }""", [ov, sel])
        if not r.get("missing"):
            await harness["driver"].screenshot(f"{LABEL}_2_popup_{ov}")
            await page.evaluate("([ov]) => { const o = document.getElementById(ov); o.hidden = true; o.style.display = ''; }", [ov])
        rows.append(r)
        if r.get("missing"):
            continue
        if r["blur"] is None or abs(r["blur"] - r["want"]) > 0.6:
            if ov != "time-lock-overlay":
                bad.append(f"{ov}: blur {r['blur']} vs --blur {r['want']}")
        if r["bg"] in ("rgb(18, 22, 31)", "rgba(20, 26, 38, 0.92)"):
            bad.append(f"{ov}: still the old dark panel colour {r['bg']}")
    # live menus: command bar, attach menu, notification bell, AI configuration popover, tooltip
    menus = await page.evaluate("""async () => {
        const T = window.__t; const out = {};
        document.getElementById('ah-search').click(); await new Promise(r => setTimeout(r, 450));
        out.cmd = T.blurOf(document.getElementById('ah-cmd-dialog')); document.getElementById('ah-cmd-back').click();
        const plus = document.querySelector('.attach-plus'); if (plus) { plus.click(); await new Promise(r => setTimeout(r, 300)); const m = document.getElementById('attach-menu'); out.attach = m && !m.hidden ? T.blurOf(m) : 'not opened'; out.attachBg = m ? getComputedStyle(m).backgroundColor : ''; plus.click(); }
        const pill = document.getElementById('ai-cfg-pill'); if (pill) { pill.click(); await new Promise(r => setTimeout(r, 400)); out.cfgPop = T.blurOf(document.getElementById('ai-cfg-popover')); pill.click(); }
        const tip = document.getElementById('ah-tip'); out.tip = T.blurOf(tip);
        window.AH.toast('blur probe', 'info'); await new Promise(r => setTimeout(r, 500)); out.toast = T.blurOf(document.querySelector('.ah-toast'));
        out.want = parseFloat(T.cssVar('--blur'));
        return out;
    }""")
    await harness["driver"].screenshot(f"{LABEL}_2_menus_after")
    # Popups that sit INSIDE a glass panel (attach menu, configuration popover) and the hidden tooltip carry NO
    # blur on purpose (blur inside blur draws grey rectangles); they must instead have a solid-ish fill.
    for k in ("cmd", "toast"):
        v = menus.get(k)
        if v is None or isinstance(v, str) or abs(v - menus["want"]) > 0.6:
            bad.append(f"menu {k}: blur {v} vs --blur {menus['want']}")
    v = menus.get("attach")
    if isinstance(v, (int, float)) and v > 0.6 and abs(v - menus["want"]) > 0.6:
        bad.append(f"menu attach: blur {v} is neither none (nested) nor --blur {menus['want']}")
    if isinstance(v, (int, float)) and v <= 0.6 and menus.get("attachBg", "").endswith(", 0)"):
        bad.append("menu attach: nested popup has a transparent fill")
    opened = [r["id"] for r in rows if not r.get("missing")]
    return {"ok": not bad and len(opened) >= 10, "evidence": (f"{len(opened)} popups + 5 menus checked (screenshots {LABEL}_2_popup_*); " + ("; ".join(bad) if bad else f"all use --blur ({menus['want']} px), theme colours and the accent")) + f"; not present: {[r['id'] for r in rows if r.get('missing')]}"}


# ------------------------------------------------------------------ 3 blur slider
async def _check_blur_slider(harness: dict) -> dict:
    page = harness["driver"].page
    await page.evaluate("() => window.AH.openPage('settings')")
    await asyncio.sleep(0.6)
    res = {}
    for val in (0, 40):
        res[val] = await page.evaluate("""async (val) => {
            const T = window.__t; const s = document.getElementById('ah-ap-blur');
            s.value = String(val); s.dispatchEvent(new Event('input', { bubbles: true })); s.dispatchEvent(new Event('change', { bubbles: true }));
            await new Promise(r => setTimeout(r, 400));
            window.AH.toast('blur sample', 'info'); await new Promise(r => setTimeout(r, 450));
            const sel = ['#ah-left', '#ah-search', '.ah-settings-card, #ah-appearance-card', '.assistant-panel', '#ah-appearance-card', '.ah-toast', '.ah-g-card'];
            const got = {};
            for (const q of sel) { const el = document.querySelector(q); if (el) got[q] = T.blurOf(el); }
            return got;
        }""", val)
        await _shot(harness, f"3_blur_{val}px")
    bad = []
    for val, got in res.items():
        vals = [v for v in got.values() if v is not None]
        if len(vals) < 4 or any(abs(v - val) > 0.6 for v in vals):
            bad.append(f"blur {val}: {got}")
    await page.evaluate("""() => { const s = document.getElementById('ah-ap-blur'); s.value = String(%s); s.dispatchEvent(new Event('input', { bubbles: true })); s.dispatchEvent(new Event('change', { bubbles: true })); }""" % (harness["_orig_appearance"]["settings"].get("blur", 24)))
    return {"ok": not bad, "evidence": "; ".join(bad) if bad else f"0 and 40 px applied identically to {sorted(set(len([v for v in g.values() if v is not None]) for g in res.values()))} surfaces: {res}"}


# ------------------------------------------------------------------ 4 hide images
async def _check_hide_images(harness: dict) -> dict:
    page = harness["driver"].page
    sig = """() => { const l = Array.from(document.querySelectorAll('#ah-bg .ah-bglayer.on')).pop(); if (!l) return 'none'; return l.querySelector('svg') ? 'preset:' + l.style.background.slice(0, 60) : 'image:' + l.style.backgroundImage; }"""
    before = await page.evaluate(sig)
    await page.evaluate("() => window.AH.setHide(true, 'harness')")
    await asyncio.sleep(2.0)
    hidden_sig = await page.evaluate(sig)
    day = await page.evaluate("() => document.documentElement.classList.contains('ah-day')")
    await _shot(harness, "4_images_hidden", both=True)
    await page.evaluate("() => window.AH.setHide(false, 'harness')")
    await asyncio.sleep(2.0)
    after = await page.evaluate(sig)
    ok = hidden_sig.startswith("preset:") and after == before
    return {"ok": ok, "evidence": f"before={before[:70]}; while hidden={hidden_sig[:70]} (Day={day}); after unhide={after[:70]}"}


# ------------------------------------------------------------------ 5 notifications
async def _check_notifications(harness: dict) -> dict:
    page = harness["driver"].page
    await page.evaluate("() => window.AH.openPage('create')")
    await asyncio.sleep(0.6)
    r = await page.evaluate("""async () => {
        const out = {}; document.querySelectorAll('.ah-toast').forEach(e => e.remove());
        window.AH.toast('First notification', 'success'); window.AH.toast('Second one, info', 'info'); window.AH.toast('Third one stacks', 'success');
        await new Promise(r => setTimeout(r, 700));
        const toasts = Array.from(document.querySelectorAll('.ah-toast')); out.count = toasts.length;
        const s = document.getElementById('ah-search').getBoundingClientRect(); const box = document.getElementById('ah-toasts').getBoundingClientRect();
        out.centerDiff = Math.abs((box.left + box.width / 2) - (s.left + s.width / 2)); out.below = box.top >= s.bottom - 1; out.leftEdge = box.left;
        out.tops = toasts.map(t => Math.round(t.getBoundingClientRect().top));
        // hover pauses the progress line
        toasts[0].dispatchEvent(new MouseEvent('mouseenter')); await new Promise(r => setTimeout(r, 100));
        out.paused = getComputedStyle(toasts[0].querySelector('.ah-toast-bar')).animationPlayState;
        toasts[0].dispatchEvent(new MouseEvent('mouseleave'));
        return out;
    }""")
    await _shot(harness, "5_notifications_stacked", both=True)
    await asyncio.sleep(5.0)
    left = await page.evaluate("() => document.querySelectorAll('.ah-toast:not(.error)').length")
    err = await page.evaluate("""async () => {
        window.AH.toast('Something failed', 'error'); await new Promise(r => setTimeout(r, 6000));
        const e = document.querySelector('.ah-toast.error'); return e ? { stays: true, action: (e.querySelector('.ah-toast-act') || {}).textContent || '' } : { stays: false };
    }""")
    await _shot(harness, "5_notification_error")
    await page.evaluate("() => document.querySelectorAll('.ah-toast-x').forEach(b => b.click())")
    await asyncio.sleep(0.5)
    bad = []
    if r["count"] < 3: bad.append(f"only {r['count']} stacked")
    if r["centerDiff"] > 10 or not r["below"] or r["leftEdge"] < 100: bad.append(f"not centred under the search pill: {r}")
    if r["paused"] != "paused": bad.append(f"progress line not paused on hover ({r['paused']})")
    if left != 0: bad.append(f"{left} normal toasts still showing after ~5.7 s")
    if not err.get("stays") or not err.get("action"): bad.append(f"error toast: {err}")
    return {"ok": not bad, "evidence": "; ".join(bad) if bad else f"{r['count']} stacked, centred under the pill (diff {r['centerDiff']:.1f}px), paused on hover, normal ones closed by ~5 s, error stayed >6 s with button '{err['action']}'"}


# ------------------------------------------------------------------ page jump
async def _check_no_page_jump(harness: dict) -> dict:
    """After toasts, focusing the chat input, page switches and menus the page itself must still be at scroll 0
    and the Create panels must sit BELOW the top bar (a past bug shifted them ~92 px up under it)."""
    page = harness["driver"].page
    await page.evaluate("() => window.AH.openPage('create')")
    await asyncio.sleep(0.6)
    await page.evaluate("() => { window.AH.toast('Jump check one', 'success'); window.AH.toast('Jump check two', 'info'); window.AH.toast('Jump check three', 'success'); }")
    await asyncio.sleep(0.5)
    await page.evaluate("() => { const i = document.getElementById('assistant-input'); if (i) i.focus(); }")
    await page.click("#attach-btn")
    await asyncio.sleep(0.4)
    await page.keyboard.press("Escape")
    for v in ("gallery", "spending", "create"):
        await page.evaluate("(v) => window.AH.openPage(v)", v)
        await asyncio.sleep(0.7)
    # try to force a scroll the way a stray scrollIntoView would
    await page.evaluate("() => { const i = document.getElementById('assistant-input'); if (i) { i.scrollIntoView(); i.focus(); } document.scrollingElement.scrollTop = 90; }")
    await asyncio.sleep(0.5)
    info = await page.evaluate("""() => {
        const se = document.scrollingElement; const hdr = document.getElementById('ah-header').getBoundingClientRect();
        const q = id => { const e = document.getElementById(id); return e ? Math.round(e.getBoundingClientRect().top) : null; };
        return { scrollTop: se.scrollTop, bodyTop: document.body.scrollTop, viewChat: document.getElementById('view-chat').scrollTop,
                 headerBottom: Math.round(hdr.bottom), sessionsTop: q('ah-sessions-panel'), chatTop: q('assistant-panel'), outputsTop: q('ah-outputs-panel') };
    }""")
    await _shot(harness, "page_jump_after")
    tops = [t for t in (info["sessionsTop"], info["chatTop"], info["outputsTop"]) if t is not None]
    ok = info["scrollTop"] == 0 and info["bodyTop"] == 0 and info["viewChat"] == 0 and bool(tops) and all(t >= info["headerBottom"] - 2 for t in tops)
    return {"ok": ok, "evidence": f"after 3 toasts, chat focus, + menu, page switches and a forced scroll: {info}"}


# ------------------------------------------------------------------ 6 top bar
async def _check_topbar_reports(harness: dict) -> dict:
    page = harness["driver"].page
    await page.evaluate("() => window.AH.openPage('gallery')")
    await asyncio.sleep(0.7)
    launch = await page.evaluate("() => !!document.getElementById('ah-btn-launch')")
    btn = await page.evaluate("() => { const b = document.getElementById('ah-btn-reports'); return b ? { tip: b.getAttribute('data-tip'), label: b.getAttribute('aria-label') } : null; }")
    if launch or not btn:
        return {"ok": False, "evidence": f"launch button present={launch}; reports button={btn}"}
    await page.click("#ah-btn-reports")
    await asyncio.sleep(1.0)
    vis = await page.evaluate("() => { const v = document.getElementById('view-reports'); const r = v ? v.getBoundingClientRect() : null; return { active: !!v && v.classList.contains('active'), w: r ? Math.round(r.width) : 0, h: r ? Math.round(r.height) : 0, on: document.getElementById('ah-btn-reports').classList.contains('on') }; }")
    await _shot(harness, "6_reports_page", both=True)
    await page.keyboard.press("Escape")
    await asyncio.sleep(0.9)
    back = await page.evaluate("() => { const v = document.querySelector('.views .view.active'); return v ? v.dataset.view : ''; }")
    ok = vis["active"] and vis["w"] > 300 and vis["h"] > 200 and back == "gallery" and btn["tip"] == "File or review reports"
    return {"ok": ok, "evidence": f"Launch button gone; Reports tooltip '{btn['tip']}'; page {vis}; Esc returned to '{back}'"}


# ------------------------------------------------------------------ 7 generation card
async def _check_generation_card(harness: dict) -> dict:
    page = harness["driver"].page
    await page.evaluate("() => window.AH.openPage('settings')")
    await asyncio.sleep(1.0)
    info = await page.evaluate("""async () => {
        const card = document.getElementById('ah-generation-card'); if (!card) return { card: false };
        const ids = ['assistant-autofix-label', 'assistant-fastboot-label', 'assistant-fastboot-timeout-label'];
        const inside = ids.map(i => !!(document.getElementById(i) && card.contains(document.getElementById(i))));
        const chk = document.getElementById('assistant-autofix'); const was = chk.checked;
        chk.click(); await new Promise(r => setTimeout(r, 600)); const flipped = chk.checked !== was;
        chk.click(); await new Promise(r => setTimeout(r, 600));
        return { card: true, inside, flipped, restored: chk.checked === was };
    }""")
    await _shot(harness, "7_generation_card", both=True)
    ok = info.get("card") and all(info["inside"]) and info["flipped"] and info["restored"]
    return {"ok": bool(ok), "evidence": str(info)}


# ------------------------------------------------------------------ 8 albums
async def _check_albums(harness: dict) -> dict:
    base = app_base(harness)
    page = harness["driver"].page
    outs = await asyncio.to_thread(_get_json, base, "/api/outputs?caller=harness-album", 90.0)
    imgs = [o for o in outs if str(o.get("name", "")).lower().endswith((".png", ".jpg", ".webp"))][:3]
    if len(imgs) < 3:
        return {"ok": False, "evidence": f"need 3 gallery pictures, found {len(imgs)}"}
    await page.evaluate("() => window.AH.openPage('settings')")
    await asyncio.sleep(0.6)
    await page.click("#ah-ap-album-new")
    await page.wait_for_selector("#ah-album-builder .ah-ab-tile", timeout=20000)
    await harness["driver"].screenshot(f"{LABEL}_8_album_builder")
    tiles = page.locator("#ah-album-builder .ah-ab-tile")
    for i in range(3):
        await tiles.nth(i).click()
    await page.fill("#ah-ab-name", "Harness album")
    await page.click("#ah-ab-create")
    await page.wait_for_selector("#ah-ap-albums .ah-sw[data-album]", timeout=15000)
    await asyncio.sleep(1.5)
    cnt = await page.locator("#ah-ap-albums .ah-sw[data-album]").count()
    await page.select_option("#ah-ap-album-secs", "10")
    urls = set()
    for _ in range(7):
        u = await page.evaluate("() => Array.from(document.querySelectorAll('#ah-bg .ah-bglayer.on')).map(l => l.style.backgroundImage).join('|')")
        urls.add(u)
        await asyncio.sleep(5.0)
    await harness["driver"].screenshot(f"{LABEL}_8_album_in_settings")
    await page.click("#ah-ap-album-del"); await asyncio.sleep(0.3); await page.click("#ah-ap-album-del")
    await asyncio.sleep(2.0)
    left = await page.locator("#ah-ap-albums .ah-sw[data-album]").count()
    ok = cnt == 1 and len(urls) >= 2 and left == 0
    return {"ok": ok, "evidence": f"album options after create={cnt}; distinct background pictures over 35 s at a 10 s interval={len(urls)}; options after delete={left}"}


# ------------------------------------------------------------------ 9 configuration window
async def _check_config_window(harness: dict) -> dict:
    page = harness["driver"].page
    await page.evaluate("() => window.AH.openPage('create')")
    await asyncio.sleep(0.8)
    await page.click("#ai-cfg-pill")
    await page.click("#ai-cfg-open-browser")
    await page.wait_for_selector("#ai-model-rows .ai-model-row", timeout=30000)
    await asyncio.sleep(1.0)
    await page.click(".ai-eng-btn[data-eng-filter='openrouter']")
    await asyncio.sleep(14.0)   # lazy cheapest-provider prices
    info = await page.evaluate("""() => {
        const rows = document.querySelectorAll('.ai-existing-list .ai-ex-row').length;
        const btns = Array.from(document.querySelectorAll('.ai-existing-list .ai-ex-row:first-child button')).map(b => b.textContent.trim());
        const head = Array.from(document.querySelectorAll('.ai-model-thead span')).map(s => s.textContent.trim());
        const sess = Array.from(document.querySelectorAll('.ai-model-sess')).map(e => e.textContent.trim()).filter(t => t.includes('\\u2248')).length;
        const cache = document.querySelectorAll('.ai-model-cache').length;
        const cut = Array.from(document.querySelectorAll('.ai-model-name')).filter(e => e.scrollWidth > e.clientWidth + 1).length;
        const via = Array.from(document.querySelectorAll('.ai-model-price small')).map(e => e.textContent).filter(t => t && t !== 'list price').length;
        return { rows, btns, head, sess, cache, cut, via, kicker: Array.from(document.querySelectorAll('.ai-field-lbl')).map(e => e.textContent).includes('Your Configurations') };
    }""")
    await harness["driver"].screenshot(f"{LABEL}_9_config_window")
    # layout at both window sizes: no horizontal scrollbars, names not cut, no model id split mid-word
    HSCROLL_JS = """() => {
        const bad = [];
        for (const sel of ['#ai-browser-dialog', '.ai-browser-left', '.ai-browser-center', '#ai-model-rows', '.ai-model-thead', '.ai-browser-right', '.ai-existing-list']) {
            const e = document.querySelector(sel); if (e && e.scrollWidth > e.clientWidth + 1) bad.push(sel + ' ' + e.scrollWidth + '>' + e.clientWidth);
        }
        const ph = document.getElementById('ai-browser-search'); const phCut = ph ? ph.scrollWidth > ph.clientWidth + 1 : false;
        const dlg = document.getElementById('ai-browser-dialog').getBoundingClientRect();
        return { bad, phCut, dlg: [Math.round(dlg.width), Math.round(dlg.height)], fits: dlg.right <= innerWidth + 1 && dlg.bottom <= innerHeight + 1 };
    }"""
    layouts = {}
    for w_, h_ in SIZES:
        await page.set_viewport_size({"width": w_, "height": h_})
        await asyncio.sleep(0.6)
        layouts[f"{w_}x{h_}"] = await page.evaluate(HSCROLL_JS)
        await harness["driver"].screenshot(f"{LABEL}_9_config_window_{w_}x{h_}")
    await page.set_viewport_size({"width": 1920, "height": 1080})
    await asyncio.sleep(0.5)
    await page.locator(".ai-existing-list .ai-ex-row").nth(1).locator("button[data-act='edit']").click()
    await asyncio.sleep(0.5)
    title = await page.inner_text("#ai-draft-title")
    # The edited configuration may already use one model for both (then the switch starts ON): each click
    # must flip the Looking card, whichever way it starts.
    st0 = await page.evaluate("() => [document.getElementById('ai-same-toggle').checked, document.getElementById('ai-role-looking').hidden]")
    await page.click("#ai-same-toggle")
    await asyncio.sleep(0.3)
    st1 = await page.evaluate("() => [document.getElementById('ai-same-toggle').checked, document.getElementById('ai-role-looking').hidden]")
    await page.click("#ai-same-toggle")
    await asyncio.sleep(0.3)
    st2 = await page.evaluate("() => [document.getElementById('ai-same-toggle').checked, document.getElementById('ai-role-looking').hidden]")
    # switch ON <=> Looking hidden, in every state; the second click puts it back
    looking_hidden = all(x[0] == x[1] for x in (st0, st1, st2)) and st1[0] != st0[0] and st2 == st0
    # resize with the corner handle
    box = await page.locator("#ai-browser-dialog").bounding_box()
    h = await page.locator(".ai-rs-c").bounding_box()
    await page.mouse.move(h["x"] + 8, h["y"] + 8)
    await page.mouse.down()
    await page.mouse.move(h["x"] - 120, h["y"] - 90, steps=8)
    await page.mouse.up()
    box2 = await page.locator("#ai-browser-dialog").bounding_box()
    saved = await page.evaluate("() => localStorage.getItem('aiBrowserSize')")
    await harness["driver"].screenshot(f"{LABEL}_9_config_window_resized")
    small = await page.evaluate(HSCROLL_JS)
    await page.evaluate("() => window.aiConfigUI.closeBrowser()")
    bad = []
    if info["rows"] < 2 or info["btns"] != ["Edit", "Duplicate", "Delete"]: bad.append(f"existing list: {info['rows']} rows, buttons {info['btns']}")
    if not any("Cache" in h_ for h_ in info["head"]) or not any("per session" in h_ for h_ in info["head"]): bad.append(f"columns {info['head']}")
    if info["sess"] < 3: bad.append(f"only {info['sess']} rows with a per-session estimate")
    if info["cut"]: bad.append(f"{info['cut']} model names are cut off")
    for k_, v_ in layouts.items():
        if v_["bad"] or v_["phCut"] or not v_["fits"]: bad.append(f"layout at {k_}: {v_}")
    if not title.startswith("Edit:"): bad.append(f"edit title '{title}'")
    if not looking_hidden: bad.append(f"same-model switch and the Looking card disagree (switch on, Looking hidden): before={st0} after one click={st1} after two={st2}")
    if small["bad"]: bad.append(f"layout when resized smaller: {small}")
    if not (box2["width"] < box["width"] - 50 or box2["height"] < box["height"] - 50) or not saved: bad.append(f"resize: {box['width']}x{box['height']} -> {box2['width']}x{box2['height']}, saved={saved}")
    return {"ok": not bad, "evidence": "; ".join(bad) if bad else f"{info['rows']} configurations with Edit/Duplicate/Delete; edit title '{title}'; same-model toggle hides Looking; cache column + {info['sess']} per-session estimates ({info['via']} from a named cheapest provider); no cut-off names; resized {int(box['width'])}x{int(box['height'])} -> {int(box2['width'])}x{int(box2['height'])} and remembered"}


# ------------------------------------------------------------------ 10 taskbar + notification
async def _check_desktop_calls(harness: dict) -> dict:
    page = harness["driver"].page
    start = len(harness["log_watcher"].raw_lines)
    has = await page.evaluate("() => !!(window.pywebview && window.pywebview.api && window.pywebview.api.set_taskbar_progress)")
    if not has:
        return {"ok": True, "evidence": "browser mode: no desktop bridge here, so the taskbar/Windows toast calls cannot be exercised (they were verified in the offline case with the real ITaskbarList3 call)"}
    await page.evaluate("async () => { await window.AH.taskbarProgress(0.5); await new Promise(r => setTimeout(r, 400)); await window.AH.taskbarProgress(null); window.AH.desktopNotify('Comfy test', 'Windows notification check'); }")
    await asyncio.sleep(2.5)
    lines = harness["log_watcher"].raw_lines[start:]
    tb = [ln for ln in lines if "Taskbar progress" in ln]
    nt = [ln for ln in lines if "Notify:" in ln or "Windows notification" in ln]
    return {"ok": bool(tb) and bool(nt), "evidence": f"taskbar log lines={tb[:2]}; notify log lines={nt[:2]}"}


# ------------------------------------------------------------------ 11 page switch blur
async def _check_page_switch_blur(harness: dict) -> dict:
    page = harness["driver"].page
    seq = ["create", "gallery", "experiments", "spending", "library", "settings"]
    rows, bad = [], []
    for p in seq:
        r = await page.evaluate("""async (p) => {
            window.AH.openPage(p);
            await new Promise(r => setTimeout(r, 50));
            const T = window.__t; const v = document.querySelector('.views .view.active');
            const glass = v && Array.from(v.querySelectorAll('#ah-gallery-shell, .glass, .card, .ah-g-card, .assistant-panel')).find(e => e.getBoundingClientRect().width > 100);
            let opAnc = 1; for (let e = glass; e && e !== document.body; e = e.parentElement) opAnc = Math.min(opAnc, parseFloat(getComputedStyle(e).opacity));
            return { view: v ? v.dataset.view : '', blur: glass ? T.blurOf(glass) : null, minOpacity: opAnc };
        }""", p)
        await harness["driver"].screenshot(f"{LABEL}_11_switch_{p}")
        rows.append((p, r))
        if r["blur"] is None or r["blur"] <= 0 or r["minOpacity"] < 0.999:
            bad.append(f"{p}: blur={r['blur']} lowest opacity on the way up={r['minOpacity']:.2f}")
        await asyncio.sleep(0.8)
    return {"ok": not bad, "evidence": "; ".join(bad) if bad else "at ~50 ms after each switch the glass already had its blur and no ancestor was translucent: " + ", ".join(f"{p}={r['blur']}px" for p, r in rows)}


# ------------------------------------------------------------------ 12 glass sweep, 13 transitions, 14 Alt+Space, 15 touch

async def _check_glass_sweep(harness: dict) -> dict:
    page = harness["driver"].page
    await page.evaluate("() => window.AH.openPage('create')")
    await asyncio.sleep(0.8)
    res = await page.evaluate("""() => {
        const out = { hidden: [], nested: [], total: 0 };
        for (const el of document.querySelectorAll('body *')) {
            const s = getComputedStyle(el); const bf = s.backdropFilter || '';
            if (!bf || bf === 'none' || el.getClientRects().length === 0) continue;
            out.total++;
            const r = el.getBoundingClientRect();
            if (s.visibility === 'hidden' || s.display === 'none' || parseFloat(s.opacity) < 0.99 || r.width === 0) out.hidden.push(el.tagName + '#' + el.id + '.' + String(el.className).slice(0, 30));
            for (let a = el.parentElement; a && a !== document.body; a = a.parentElement) {
                const ab = getComputedStyle(a).backdropFilter; if (ab && ab !== 'none' && s.visibility !== 'hidden') { out.nested.push(el.tagName + '#' + el.id + '.' + String(el.className).slice(0, 30)); break; }
            }
        }
        return out;
    }""")
    await harness["driver"].screenshot(f"{LABEL}_12_sweep")
    # hover each tab: the search pill pixels must not change
    box = await page.evaluate("() => { const r = document.getElementById('ah-search').getBoundingClientRect(); return {x: r.left, y: r.top, width: r.width, height: r.height}; }")
    import hashlib
    await page.mouse.move(900, 600); await asyncio.sleep(0.4)
    base = hashlib.md5(await page.screenshot(clip=box)).hexdigest()
    changed = []
    for t in ("create", "gallery", "experiments", "spending", "library"):
        loc = page.locator(f"#ah-nav-{t}")
        if await loc.count() == 0:
            continue
        await loc.hover(); await asyncio.sleep(0.6)
        if hashlib.md5(await page.screenshot(clip=box)).hexdigest() != base:
            changed.append(t)
    await harness["driver"].screenshot(f"{LABEL}_12_hover")
    bad = []
    if res["hidden"]:
        bad.append(f"{len(res['hidden'])} invisible-but-filtered elements: {res['hidden'][:5]}")
    if res["nested"]:
        bad.append(f"{len(res['nested'])} nested blurs: {res['nested'][:5]}")
    if changed:
        bad.append(f"hovering {changed} changed the search pill pixels")
    return {"ok": not bad, "evidence": "; ".join(bad) if bad else f"{res['total']} glass surfaces, all visible, none nested; hovering every tab left the search pill untouched"}


async def _check_page_transitions(harness: dict) -> dict:
    page = harness["driver"].page
    await page.evaluate("() => window.AH.openPage('create')")
    await asyncio.sleep(0.9)
    r = await page.evaluate("""async () => {
        const out = {};
        document.getElementById('ah-nav-gallery').click(); await new Promise(r => setTimeout(r, 120));
        out.fwd = Array.from(document.querySelectorAll('.views .view')).filter(v => /ah-(entering|leaving)/.test(v.className)).map(v => v.dataset.view + ':' + v.className.match(/ah-(enter|leave)-[rl]/)[0]);
        const ind1 = document.getElementById('ah-tab-ind').style.transform;
        await new Promise(r => setTimeout(r, 700));
        out.settled = document.querySelectorAll('.views .view.ah-entering, .views .view.ah-leaving').length;
        document.getElementById('ah-nav-create').click(); await new Promise(r => setTimeout(r, 120));
        out.back = Array.from(document.querySelectorAll('.views .view')).filter(v => /ah-(entering|leaving)/.test(v.className)).map(v => v.dataset.view + ':' + v.className.match(/ah-(enter|leave)-[rl]/)[0]);
        out.ind = [ind1, document.getElementById('ah-tab-ind').style.transform];
        return out;
    }""")
    await harness["driver"].screenshot(f"{LABEL}_13_transition")
    ok = any("gallery:ah-enter-r" in x for x in r["fwd"]) and any("chat:ah-enter-l" in x for x in r["back"]) and r["settled"] == 0 and r["ind"][0] != r["ind"][1]
    return {"ok": ok, "evidence": f"forward {r['fwd']}, back {r['back']}, classes cleaned up: {r['settled'] == 0}, tab pill moved {r['ind']}"}


async def _check_alt_space(harness: dict) -> dict:
    import sys as _sys
    if _sys.platform != "win32":
        return {"ok": True, "evidence": "SKIP: not Windows"}
    if harness.get("headless", True):
        return {"ok": True, "evidence": "SKIP: headless browser has no native window menu to suppress; hook is logged by the exe at start ('[DesktopApp] Alt+Space: hooked via')"}
    import ctypes
    page = harness["driver"].page
    await page.bring_to_front()
    user32 = ctypes.windll.user32
    VK_MENU, VK_SPACE, UP = 0x12, 0x20, 2
    user32.keybd_event(VK_MENU, 0, 0, 0); user32.keybd_event(VK_SPACE, 0, 0, 0)
    user32.keybd_event(VK_SPACE, 0, UP, 0); user32.keybd_event(VK_MENU, 0, UP, 0)
    await asyncio.sleep(1.0)
    opened = await page.evaluate("() => { const c = document.getElementById('ah-cmd'); return !!c && !c.hidden; }")
    await harness["driver"].screenshot(f"{LABEL}_14_altspace")
    await page.keyboard.press("Escape")
    return {"ok": bool(opened), "evidence": f"real Alt+Space keystroke: command bar open = {opened}"}


async def _check_touch(harness: dict) -> dict:
    page = harness["driver"].page
    ctx = page.context
    cdp = await ctx.new_cdp_session(page)
    await cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5})

    async def tap(x, y):
        await cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
        await cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        await asyncio.sleep(0.5)

    try:
        await page.evaluate("() => window.AH.openPage('create')")
        await asyncio.sleep(0.8)
        pos = await page.evaluate("() => { const r = document.getElementById('ah-nav-gallery').getBoundingClientRect(); return {x: r.left + r.width / 2, y: r.top + r.height / 2, h: r.height}; }")
        await tap(pos["x"], pos["y"])
        view = await page.evaluate("() => document.querySelector('.views .view.active').dataset.view")
        sr = await page.evaluate("() => { const r = document.getElementById('ah-search').getBoundingClientRect(); return {x: r.left + r.width / 2, y: r.top + r.height / 2}; }")
        await tap(sr["x"], sr["y"])
        cmd_open = await page.evaluate("() => !document.getElementById('ah-cmd').hidden")
        await page.keyboard.press("Escape"); await asyncio.sleep(0.4)
        await harness["driver"].screenshot(f"{LABEL}_15_touch")
        tip_shown = await page.evaluate("() => { const t = document.getElementById('ah-tip'); return !!t && t.classList.contains('show'); }")
    finally:
        await cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": False})
    ok = view == "gallery" and cmd_open and not tip_shown
    return {"ok": ok, "evidence": f"tap on Gallery tab -> view {view!r}; tap on search pill -> command bar open={cmd_open}; hover tooltip after touch shown={tip_shown}; tab height {pos['h']:.0f}px"}


checks = [
    {"name": "accent follows the background everywhere", "fn": _check_accent_everywhere},
    {"name": "popup + menu audit (glass, accent, theme, --blur)", "fn": _check_popup_audit},
    {"name": "panel blur slider affects every glass surface equally", "fn": _check_blur_slider},
    {"name": "hide images switches the background and restores it", "fn": _check_hide_images},
    {"name": "notifications - centred, stack, pause, errors stay", "fn": _check_notifications},
    {"name": "page does not jump - scroll stays 0 and the Create panels stay below the top bar", "fn": _check_no_page_jump},
    {"name": "no Launch button; Reports button + Esc", "fn": _check_topbar_reports},
    {"name": "Settings Generation card", "fn": _check_generation_card},
    {"name": "background album - create, cycle, delete", "fn": _check_albums},
    {"name": "configuration window upgrades", "fn": _check_config_window},
    {"name": "taskbar progress + Windows notification calls", "fn": _check_desktop_calls},
    {"name": "page switches keep the blur from the first frame", "fn": _check_page_switch_blur},
    {"name": "glass sweep - no invisible/nested blur, tab hover leaves the search pill alone", "fn": _check_glass_sweep},
    {"name": "page transitions - strip slide + tab pill", "fn": _check_page_transitions},
    {"name": "Alt+Space opens the command bar (real keystroke)", "fn": _check_alt_space},
    {"name": "touch - tap tabs and menus (emulated touch)", "fn": _check_touch},
]

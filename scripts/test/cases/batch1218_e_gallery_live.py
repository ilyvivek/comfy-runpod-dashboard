"""CASES: batch1218_e_gallery_live

Gallery, viewer, collections, Experiments grid and Reports in the REAL UI (FREE: no pod, no spend).
It never deletes a real image: the Delete test stops at the confirmation and presses Cancel.
Test data it creates (one collection, one report) is removed again, even when a check fails.
Screenshots at 1920x1080 and 2048x1152.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1218_e_gallery_live
"""
from __future__ import annotations

import asyncio
import json
import struct
import sys
import tempfile
import urllib.request
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import app_base, blog, log_lines  # noqa: E402

name = "batch1218_e_gallery_live"
LABEL = "batch1218_e"
needs_app = True
SIZES = [(1920, 1080), (2560, 1440)]  # screens: 1920x1080 at 100% (emulated) and the user's 2560x1440 (real maximized window)
TRIPOD = "2026-12-17|174636_ComfyRunPod_00003_.png"
COL_NAME = "Harness test collection"
REPORT_TITLE = "HARNESS TEST REPORT (safe to delete)"
EXPECTED_ACTIONS = ["Favourite", "Collection", "Background album", "To a session", "Rate", "Tag", "Attach to chat",
                    "More like these", "Re-run, new seeds", "Animate", "To a character", "To training set", "Compare",
                    "Quick review", "Copy prompts", "Download", "Show in folder", "Publish", "Delete"]
_made: dict = {"collections": [], "reports": []}


def _req(base: str, path: str, method: str = "GET", payload: dict | None = None, timeout: float = 20.0) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    r = urllib.request.Request(f"{base}{path}", data=data, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace") or "{}")


def _png(path: Path) -> None:
    def chunk(t: bytes, d: bytes) -> bytes:
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + b"\x6a\x1e\x3c" * 16 for _ in range(16))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 16, 16, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)
    base = app_base(harness)
    # Remove any leftover test collection from an earlier interrupted run.
    try:
        for c in (await asyncio.to_thread(_req, base, "/api/ah/collections")).get("collections", []):
            if c.get("name") == COL_NAME:
                await asyncio.to_thread(_req, base, f"/api/ah/collections/{c['id']}", "DELETE")
    except Exception:
        pass
    page = harness["driver"].page
    page.set_default_timeout(12000)
    await page.set_viewport_size({"width": 1920, "height": 1080})
    await page.evaluate("() => { if (window.AH && !window.AH.isOn()) window.AH.setLook(true, 'harness'); }")
    await page.click("#ah-nav-gallery")
    await asyncio.sleep(1.6)


async def teardown(harness: dict) -> None:
    base = app_base(harness)
    for cid in list(_made["collections"]):
        try:
            await asyncio.to_thread(_req, base, f"/api/ah/collections/{cid}", "DELETE")
        except Exception:
            pass
    for heading in list(_made["reports"]):
        try:
            await asyncio.to_thread(_req, base, "/api/reports/delete", "POST", {"heading": heading})
        except Exception:
            pass
    try:
        page = harness["driver"].page
        await page.keyboard.press("Escape")
        await page.set_viewport_size({"width": 1920, "height": 1080})
    except Exception:
        pass
    await aflow.standard_teardown(harness, LABEL)


async def _shots(harness: dict, tag: str) -> None:
    page = harness["driver"].page
    for w, h in SIZES:
        await page.set_viewport_size({"width": w, "height": h})
        await asyncio.sleep(0.5)
        await harness["driver"].screenshot(f"{LABEL}_{w}_{tag}")
    await page.set_viewport_size({"width": 1920, "height": 1080})
    await asyncio.sleep(0.3)


async def _goto_gallery(page) -> None:
    await page.evaluate("() => { const v = document.getElementById('ah-viewer'); if (v && !v.hidden) { const b = document.getElementById('ah-v-back'); if (b) b.click(); } }")
    await asyncio.sleep(0.3)
    await page.click("#ah-nav-gallery")
    await asyncio.sleep(1.0)
    await page.evaluate("() => { const sb = document.getElementById('ah-gal-select-btn'); if (sb && sb.classList.contains('on')) sb.click(); const t = document.querySelector('#ah-gal-tabs [data-ah-tab=\"all\"]'); if (t) t.click(); }")
    await asyncio.sleep(0.6)


async def _check_tripod_not_experiment(harness: dict) -> dict:
    page = harness["driver"].page
    await _goto_gallery(page)
    on_all = await page.evaluate("(k) => !!document.querySelector(`#ah-gallery-shell .ah-tile[data-k=\"${k}\"]`)", TRIPOD)
    tabs = await page.evaluate("() => Array.from(document.querySelectorAll('#ah-gal-tabs .ah-gal-tab')).map(b => [b.dataset.ahTab, b.textContent.trim()])")
    exp_id = next((t[0] for t in tabs if "xperiment" in t[1]), None)
    if not exp_id:
        return {"ok": False, "evidence": f"no Experiments tab found; tabs={tabs}"}
    await page.evaluate("(id) => document.querySelector(`#ah-gal-tabs [data-ah-tab=\"${id}\"]`).click()", exp_id)
    await asyncio.sleep(0.8)
    in_exp = await page.evaluate("(k) => !!document.querySelector(`#ah-gallery-shell .ah-tile[data-k=\"${k}\"]`)", TRIPOD)
    n_exp = await page.evaluate("() => document.querySelectorAll('#ah-gallery-shell .ah-tile').length")
    await _shots(harness, "experiments_tab")
    return {"ok": not in_exp, "evidence": f"Tripod Sunday ({TRIPOD}) on All tab={on_all}; under Experiments tab={in_exp}; {n_exp} tiles under Experiments; tabs={[t[1] for t in tabs]}"}


async def _check_hover_bar(harness: dict) -> dict:
    page = harness["driver"].page
    await _goto_gallery(page)
    tile = page.locator("#ah-gallery-shell .ah-tile").first
    await tile.hover()
    await asyncio.sleep(0.5)
    info = await page.evaluate("""() => {
        const t = document.querySelector('#ah-gallery-shell .ah-tile:hover') || document.querySelector('#ah-gallery-shell .ah-tile');
        const bar = t && t.querySelector('.ah-tile-hover');
        if (!bar) return null;
        const q = s => !!bar.querySelector(s);
        return { chk: !!t.querySelector('.ah-tile-chk'), heart: q('.ah-th-heart'), details: q('[data-act=details]'), chat: q('[data-act=chat]'),
                 similar: q('[data-act=similar]'), more: q('[data-act=more]'), barsInGrid: document.querySelectorAll('.ah-tile-hover').length,
                 blurBar: getComputedStyle(bar.querySelector('.ah-th-bar')).backdropFilter };
    }""")
    await harness["driver"].screenshot(f"{LABEL}_1920_hover_bar")
    if not info:
        return {"ok": False, "evidence": "no hover bar appeared inside the hovered tile"}
    await page.evaluate("() => { const b = document.querySelector('#ah-gallery-shell .ah-tile:hover [data-act=more]'); if (b) b.click(); }")
    await asyncio.sleep(0.4)
    menu = await page.evaluate("() => { const p = document.getElementById('ah-pop'); return p ? Array.from(p.querySelectorAll('.ah-pop-row-btn')).map(b => b.textContent.trim()) : null; }")
    await page.keyboard.press("Escape")
    ok = all(info[k] for k in ("chk", "heart", "details", "chat", "similar", "more")) and info["barsInGrid"] == 1 and bool(menu) \
        and any("elete" in m for m in menu) and info["blurBar"] in ("none", "")
    return {"ok": ok, "evidence": f"hover chrome={info}; the more menu lists {menu}"}


async def _check_selection_bar(harness: dict) -> dict:
    page = harness["driver"].page
    await _goto_gallery(page)
    n = await page.evaluate("() => document.querySelectorAll('#ah-gallery-shell .ah-tile').length")
    if n < 3:
        return {"ok": False, "evidence": f"only {n} tiles in the gallery, need 3"}
    for i in range(3):
        t = page.locator("#ah-gallery-shell .ah-tile").nth(i)
        await t.hover()
        await t.locator(".ah-tile-chk").click()
        await asyncio.sleep(0.15)
    await asyncio.sleep(0.5)
    info = await page.evaluate("""() => {
        const bar = document.getElementById('ah-sel-bar');
        const vis = !!bar && !bar.hidden && bar.offsetWidth > 100;
        const labels = bar ? Array.from(bar.querySelectorAll('.ah-sel-btn')).map(b => b.textContent.trim()) : [];
        const cmp = bar && bar.querySelector('[data-sel=compare]');
        return { vis, labels, count: (document.getElementById('ah-sel-count') || {}).textContent, compareDisabled: cmp ? cmp.disabled : null,
                 insideShell: !!(bar && bar.closest('#ah-gallery-shell')) };
    }""")
    await _shots(harness, "selection_bar")
    missing = [a for a in EXPECTED_ACTIONS if a not in info["labels"]]
    hide = [x for x in info["labels"] if "hide" in x.lower()]
    # exactly two selected -> Compare works
    await page.locator("#ah-gallery-shell .ah-tile").nth(2).hover()
    await page.locator("#ah-gallery-shell .ah-tile").nth(2).locator(".ah-tile-chk").click()
    await asyncio.sleep(0.3)
    two = await page.evaluate("() => { const c = document.querySelector('#ah-sel-bar [data-sel=compare]'); return { disabled: c.disabled, count: document.getElementById('ah-sel-count').textContent }; }")
    await page.click("#ah-sel-bar [data-sel=compare]")
    await asyncio.sleep(0.8)
    cmp_open = await page.evaluate("() => { const c = document.getElementById('ah-cmp'); return !!c && !c.hidden && c.querySelectorAll('.ah-cmp-img').length >= 2; }")
    await harness["driver"].screenshot(f"{LABEL}_1920_compare")
    await page.keyboard.press("Escape")
    await asyncio.sleep(0.4)
    # Delete: only until the confirmation, then Cancel (a real image is never deleted here).
    await page.click("#ah-sel-bar [data-sel=delete]")
    await asyncio.sleep(0.5)
    conf = await page.evaluate("() => { const c = document.getElementById('ah-confirm'); return c ? Array.from(c.querySelectorAll('button')).map(b => b.textContent.trim()) : null; }")
    await harness["driver"].screenshot(f"{LABEL}_1920_delete_confirm")
    await page.evaluate("() => { const c = document.getElementById('ah-confirm'); if (c) { const b = Array.from(c.querySelectorAll('button')).find(x => /cancel/i.test(x.textContent)); if (b) b.click(); } }")
    await asyncio.sleep(0.4)
    still = await page.evaluate("() => document.querySelectorAll('#ah-gallery-shell .ah-tile').length")
    await page.evaluate("() => { const x = document.getElementById('ah-sel-x'); if (x) x.click(); }")
    ok = info["vis"] and not missing and not hide and info["compareDisabled"] is True and not info["insideShell"] \
        and two["disabled"] is False and cmp_open and bool(conf) and still == n
    return {"ok": ok, "evidence": f"3 selected: {info['count']}; missing actions={missing}; Hide present={hide}; compare disabled with 3={info['compareDisabled']}; "
                                  f"with 2: {two}; compare overlay opened={cmp_open}; delete confirm buttons={conf}; tiles before/after cancel={n}/{still}; bar outside the blurred shell={not info['insideShell']}"}


async def _check_collections(harness: dict) -> dict:
    page = harness["driver"].page
    base = app_base(harness)
    await _goto_gallery(page)
    await page.click("#ah-gal-newcol")
    await asyncio.sleep(0.4)
    await page.fill("#ah-pop-input", COL_NAME)
    await page.keyboard.press("Enter")
    await asyncio.sleep(0.9)
    cols = (await asyncio.to_thread(_req, base, "/api/ah/collections")).get("collections", [])
    mine = next((c for c in cols if c.get("name") == COL_NAME), None)
    if not mine:
        return {"ok": False, "evidence": f"collection not created; server has {[c.get('name') for c in cols]}"}
    _made["collections"].append(mine["id"])
    tab = await page.evaluate("(n) => Array.from(document.querySelectorAll('#ah-gal-tabs .ah-gal-tab.col')).some(b => b.textContent.includes(n))", COL_NAME)
    for i in range(2):
        t = page.locator("#ah-gallery-shell .ah-tile").nth(i)
        await t.hover()
        await t.locator(".ah-tile-chk").click()
        await asyncio.sleep(0.15)
    await page.click("#ah-sel-bar [data-sel=collection]")
    await asyncio.sleep(0.4)
    await page.locator(f"#ah-pop [data-col='{mine['id']}']").click()
    await asyncio.sleep(0.8)
    added = next(c for c in (await asyncio.to_thread(_req, base, "/api/ah/collections"))["collections"] if c["id"] == mine["id"])
    await page.keyboard.press("Escape")
    await page.evaluate("(id) => document.querySelector(`#ah-gal-tabs [data-ah-tab=\"col:${id}\"]`).click()", mine["id"])
    await asyncio.sleep(0.8)
    shown = await page.evaluate("() => document.querySelectorAll('#ah-gallery-shell .ah-tile').length")
    await _shots(harness, "collection_tab")
    # remove them again through the same popup
    await page.evaluate("() => { const s = document.getElementById('ah-gal-select-all'); if (s) s.click(); }")
    await asyncio.sleep(0.3)
    await page.click("#ah-sel-bar [data-sel=collection]")
    await asyncio.sleep(0.4)
    await page.locator(f"#ah-pop [data-col='{mine['id']}']").click()
    await asyncio.sleep(0.8)
    after = next(c for c in (await asyncio.to_thread(_req, base, "/api/ah/collections"))["collections"] if c["id"] == mine["id"])
    await page.keyboard.press("Escape")
    await page.evaluate("() => { const x = document.getElementById('ah-sel-x'); if (x) x.click(); }")
    # delete the collection through its own button, accepting the confirmation
    await page.click("#ah-gal-col-delete")
    await asyncio.sleep(0.5)
    await page.evaluate("() => { const c = document.getElementById('ah-confirm'); if (c) { const b = Array.from(c.querySelectorAll('button')).find(x => /delete/i.test(x.textContent)); if (b) b.click(); } }")
    await asyncio.sleep(0.9)
    gone = all(c["id"] != mine["id"] for c in (await asyncio.to_thread(_req, base, "/api/ah/collections"))["collections"])
    if gone:
        _made["collections"].remove(mine["id"])
    ok = tab and len(added["items"]) == 2 and shown == 2 and len(after["items"]) == 0 and gone
    return {"ok": ok, "evidence": f"created={bool(mine)}, tab shown={tab}; items after add={len(added['items'])}; tiles in the collection tab={shown}; items after remove={len(after['items'])}; deleted={gone}"}


_FIT_JS = """() => {
                const i = document.getElementById('ah-v-img'); const b = i.getBoundingClientRect(); const nw = i.naturalWidth, nh = i.naturalHeight;
                if (!nw) return null;
                const s = Math.min(b.width / nw, b.height / nh); const rw = nw * s, rh = nh * s;
                const gapX = (b.width - rw) / 2, gapY = (b.height - rh) / 2;
                const ai = document.getElementById('ah-v-amb-img'), am = document.getElementById('ah-v-ambient'), vw = document.getElementById('ah-viewer');
                const ar = am ? am.getBoundingClientRect() : null, ac = ai ? getComputedStyle(ai) : null;
                const vbg = getComputedStyle(vw).backgroundColor;
                const amb = { covers: !!ar && ar.left <= 1 && ar.top <= 1 && ar.right >= innerWidth - 1 && ar.bottom >= innerHeight - 1,
                              loaded: !!ai && ai.complete && ai.naturalWidth > 0, filter: ac ? ac.filter : '', fit: ac ? ac.objectFit : '', viewerBg: vbg,
                              floorOpaque: !/rgba\\(.*,\\s*0(\\.\\d+)?\\)$/.test(vbg) && vbg !== 'transparent' };
                amb.ok = amb.covers && amb.loaded && /blur/.test(amb.filter) && amb.fit === 'cover' && amb.floorOpaque;
                return { orient: nw >= nh ? 'landscape' : 'portrait', box: [Math.round(b.left), Math.round(b.top), Math.round(b.right), Math.round(b.bottom)], win: [innerWidth, innerHeight],
                         touchX: gapX < 2.5, touchY: gapY < 2.5, amb };
            }"""


async def _mv_bottom(page) -> None:
    """Pointer into the viewer's bottom bar zone, from the REAL page size (a 1920x1080 screen gives a 1010 px
    page, so the old fixed y=1020 was outside the page)."""
    wh = await page.evaluate("() => [innerWidth, innerHeight]")
    await page.mouse.move(wh[0] / 2, wh[1] - 40)


async def _mv_mid(page) -> None:
    wh = await page.evaluate("() => [innerWidth, innerHeight]")
    await page.mouse.move(wh[0] / 2, wh[1] * 0.42)


async def _open_portrait_viewer(page) -> bool:
    """Open the viewer on the first PORTRAIT picture in the gallery (most of the user's pictures are landscape)."""
    await _goto_gallery(page)
    for _ in range(12):
        idx = await page.evaluate("""() => { const t = Array.from(document.querySelectorAll('#ah-gallery-shell .ah-tile img'));
            return t.findIndex(i => i.naturalWidth && i.naturalHeight > i.naturalWidth * 1.05); }""")
        if idx >= 0:
            await page.evaluate("(i) => document.querySelectorAll('#ah-gallery-shell .ah-tile img')[i].closest('.ah-tile').click()", idx)
            await asyncio.sleep(1.0)
            return True
        await page.evaluate("() => { const b = document.querySelector('.ah-gal-body'); if (b) b.scrollTop += b.clientHeight; }")
        await asyncio.sleep(0.8)
    return False


async def _open_first_viewer(page) -> None:
    await _goto_gallery(page)
    await page.locator("#ah-gallery-shell .ah-tile").first.click()
    await asyncio.sleep(1.0)


async def _check_viewer_details_more(harness: dict) -> dict:
    page = harness["driver"].page
    base = app_base(harness)
    await _open_first_viewer(page)
    await _mv_bottom(page)
    await asyncio.sleep(0.6)
    info = await page.evaluate("""() => ({
        inDock: !!document.querySelector('#ah-v-dock #ah-v-details-btn'),
        inMore: !!document.querySelector('#ah-v-more-menu #ah-v-details-btn'),
        copyInDock: Array.from(document.querySelectorAll('#ah-v-dock .ah-v-btn')).some(b => /copy prompt/i.test(b.textContent)),
        full: !!document.querySelector('#ah-v-dock #ah-v-full')
    })""")
    await page.click("#ah-v-details-btn")
    await asyncio.sleep(0.9)
    det = await page.evaluate("() => { const d = document.getElementById('ah-v-details'); return { shown: !!d && !d.hidden && d.offsetWidth > 200, rows: document.querySelectorAll('#ah-v-details .ah-v-drow').length, copy: !!document.getElementById('ah-v-dcopy') }; }")
    await _shots(harness, "viewer_details")
    await _mv_bottom(page)
    await asyncio.sleep(0.6)
    await page.click("#ah-v-details-btn")
    await asyncio.sleep(0.3)
    await _mv_bottom(page)
    await page.click("#ah-v-more")
    await asyncio.sleep(0.5)
    items = await page.evaluate("() => Array.from(document.querySelectorAll('#ah-v-more-menu .ah-v-btn')).map(b => b.textContent.trim().replace(/\\s+/g, ' '))")
    await harness["driver"].screenshot(f"{LABEL}_1920_viewer_more")
    usage = await asyncio.to_thread(_req, base, "/api/ah/viewer-usage")
    await page.keyboard.press("Escape")
    ok = info["inDock"] and not info["inMore"] and not info["copyInDock"] and info["full"] and det["shown"] and det["rows"] >= 3 \
        and any("Copy prompt" in i for i in items) and not any(i.startswith("Details") for i in items)
    return {"ok": ok, "evidence": f"main bar={info}; details pane={det}; More menu={items}; server usage order={usage.get('order')}"}


async def _check_viewer_fill_and_bars(harness: dict) -> dict:
    page = harness["driver"].page
    await _open_first_viewer(page)
    res = []
    for w, h in SIZES:
        await page.set_viewport_size({"width": w, "height": h})
        await asyncio.sleep(0.5)
        seen: dict[str, dict] = {}
        for _ in range(14):
            r = await page.evaluate(_FIT_JS)
            if r and r["orient"] not in seen:
                seen[r["orient"]] = r
            if len(seen) == 2:
                break
            await page.keyboard.press("ArrowRight")
            await asyncio.sleep(0.5)
        await harness["driver"].screenshot(f"{LABEL}_{w}_viewer_fill")
        if "portrait" not in seen:
            await page.keyboard.press("Escape")
            await asyncio.sleep(0.6)
            if await _open_portrait_viewer(page):
                r = await page.evaluate(_FIT_JS)
                if r:
                    seen[r["orient"]] = r
                await harness["driver"].screenshot(f"{LABEL}_{w}_viewer_fill_portrait")
            await page.keyboard.press("Escape")
            await asyncio.sleep(0.6)
            await _open_first_viewer(page)
        res.append({"size": f"{w}x{h}", "found": dict(seen)})
    await page.set_viewport_size({"width": 1920, "height": 1080})
    bad = []
    for r in res:
        for orient, v in r["found"].items():
            b = v["box"]
            w, h = v["win"]
            if abs(b[0]) > 1 or abs(b[1]) > 1 or abs(b[2] - w) > 1 or abs(b[3] - h) > 1 or not (v["touchX"] or v["touchY"]):
                bad.append((r["size"], orient, v))
            elif not v["amb"]["ok"]:
                bad.append((r["size"], orient, "ambient layer missing or not covering the window", v["amb"]))
    # a PORTRAIT picture must have been checked at both sizes (side areas show the ambient layer, not the app)
    for r in res:
        if "portrait" not in r["found"]:
            bad.append((r["size"], "portrait", "no portrait image found in the gallery to test"))
    # bars hidden at rest, shown in the zone, hidden after leaving it. An open side panel (Details remembers
    # being open) or the More menu holds the bars up by design, so both are closed first.
    panel_was_open = await page.evaluate("""() => { const d = document.getElementById('ah-v-details'); const b = document.getElementById('ah-v-details-btn');
        const open = !!(d && !d.hidden && d.offsetWidth > 0); if (open && b) b.click();
        const m = document.getElementById('ah-v-more-menu'); if (m && !m.hidden) document.getElementById('ah-v-more').click(); return open; }""")
    await asyncio.sleep(0.4)
    await _mv_mid(page)
    await asyncio.sleep(3.6)
    rest = await page.evaluate("""() => { const q = s => { const e = document.querySelector(s); const c = getComputedStyle(e); return [c.visibility, c.backdropFilter]; };
        return { dock: q('#ah-v-dock'), pillL: q('#ah-v-pill-l'), pillR: q('#ah-v-pill-r') }; }""")
    await _mv_bottom(page)
    await asyncio.sleep(0.6)
    shown = await page.evaluate("() => getComputedStyle(document.getElementById('ah-v-dock')).visibility")
    await _mv_mid(page)
    await asyncio.sleep(1.2)
    gone = await page.evaluate("() => getComputedStyle(document.getElementById('ah-v-dock')).visibility")
    ok = not bad and bool(res[0]["found"]) and rest["dock"][0] == "hidden" and rest["pillL"][0] == "hidden" and rest["dock"][1] == "none" \
        and shown == "visible" and gone == "hidden"
    return {"ok": ok, "evidence": f"fit results={json.dumps(res)[:900]}; violations={bad}; Details was open before the at-rest check={panel_was_open} (closed first); at rest={rest}; in zone={shown}; after leaving={gone}"}


async def _check_viewer_fullscreen_zoom(harness: dict) -> dict:
    page = harness["driver"].page
    before = len(log_lines(harness))
    await page.evaluate("() => { window.__fsCalls = 0; window.__origPw = window.pywebview; window.pywebview = { api: { window: { toggle_fullscreen: async () => { window.__fsCalls += 1; return true; } } } }; }")
    await _mv_bottom(page)
    await asyncio.sleep(0.6)
    await page.click("#ah-v-full")
    await asyncio.sleep(0.6)
    calls = await page.evaluate("() => window.__fsCalls")
    pressed = await page.evaluate("() => document.getElementById('ah-v-full').getAttribute('aria-pressed')")
    await page.keyboard.press("F11")
    await asyncio.sleep(0.5)
    calls2 = await page.evaluate("() => window.__fsCalls")
    await page.evaluate("() => { window.pywebview = window.__origPw; }")
    new = "\n".join(log_lines(harness)[before:])
    logged = "Viewer fullscreen toggled through the desktop window bridge" in new
    # zoom with the wheel, then double-click resets zoom and position
    await page.mouse.move(960, 500)
    for _ in range(4):
        await page.mouse.wheel(0, -300)
        await asyncio.sleep(0.1)
    z = await page.evaluate("() => document.getElementById('ah-v-zoom-chip').textContent")
    await page.mouse.move(960, 500)
    await page.mouse.down()
    await page.mouse.move(800, 420, steps=6)
    await page.mouse.up()
    tr1 = await page.evaluate("() => document.getElementById('ah-v-img').style.transform")
    await page.mouse.dblclick(960, 500)
    await asyncio.sleep(0.4)
    z2 = await page.evaluate("() => document.getElementById('ah-v-zoom-chip').textContent")
    tr2 = await page.evaluate("() => document.getElementById('ah-v-img').style.transform")
    ok = calls == 1 and calls2 == 2 and not z.startswith("100") and z2.startswith("100") and "translate(0px, 0px)" in tr2 and "scale(1)" in tr2
    return {"ok": ok, "evidence": f"toggle_fullscreen called {calls}x by the button and {calls2}x after F11 (button aria-pressed={pressed}); log line seen={logged}; "
                                  f"zoom after wheel={z}; transform after drag={tr1}; after double-click zoom={z2}, transform={tr2}"}


async def _check_touch(harness: dict) -> dict:
    page = harness["driver"].page
    try:
        cdp = await page.context.new_cdp_session(page)
    except Exception as e:
        return {"ok": True, "evidence": f"SKIPPED: this browser connection has no CDP touch emulation ({e})"}

    async def touch(kind: str, pts: list) -> None:
        await cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [{"x": x, "y": y, "id": i} for i, (x, y) in enumerate(pts)]})

    async def tap(x: float, y: float) -> None:
        await touch("touchStart", [(x, y)])
        await asyncio.sleep(0.04)
        await touch("touchEnd", [])

    await page.evaluate("() => { const v = document.getElementById('ah-viewer'); if (v && !v.hidden) document.getElementById('ah-v-back').click(); }")
    await _open_first_viewer(page)
    await asyncio.sleep(0.6)
    cx, cy = 960, 540
    await touch("touchStart", [(cx - 60, cy), (cx + 60, cy)])
    for k in range(1, 9):
        await touch("touchMove", [(cx - 60 - k * 22, cy), (cx + 60 + k * 22, cy)])
        await asyncio.sleep(0.03)
    await touch("touchEnd", [])
    await asyncio.sleep(0.3)
    zoomed = await page.evaluate("() => document.getElementById('ah-v-zoom-chip').textContent")
    await tap(cx, cy)
    await asyncio.sleep(0.12)
    await tap(cx, cy)
    await asyncio.sleep(0.4)
    reset = await page.evaluate("() => document.getElementById('ah-v-zoom-chip').textContent")
    pos0 = await page.evaluate("() => document.getElementById('ah-v-pos').textContent")
    await touch("touchStart", [(1400, 500)])
    for k in range(1, 8):
        await touch("touchMove", [(1400 - k * 40, 505)])
        await asyncio.sleep(0.02)
    await touch("touchEnd", [])
    await asyncio.sleep(0.7)
    pos1 = await page.evaluate("() => document.getElementById('ah-v-pos').textContent")
    await harness["driver"].screenshot(f"{LABEL}_1920_touch_viewer")
    await touch("touchStart", [(900, 300)])
    for k in range(1, 8):
        await touch("touchMove", [(902, 300 + k * 30)])
        await asyncio.sleep(0.02)
    await touch("touchEnd", [])
    await asyncio.sleep(0.9)
    closed = await page.evaluate("() => { const v = document.getElementById('ah-viewer'); return !v || v.hidden; }")
    await _goto_gallery(page)
    box = await page.locator("#ah-gallery-shell .ah-tile").nth(1).bounding_box()
    await touch("touchStart", [(box["x"] + box["width"] / 2, box["y"] + box["height"] / 3)])
    await asyncio.sleep(0.8)
    await touch("touchEnd", [])
    await asyncio.sleep(0.5)
    sel = await page.evaluate("() => ({ selecting: !!document.querySelector('#ah-gallery-shell.selecting'), count: (document.getElementById('ah-sel-count') || {}).textContent, viewerOpen: !!document.getElementById('ah-viewer') && !document.getElementById('ah-viewer').hidden })")
    await harness["driver"].screenshot(f"{LABEL}_1920_touch_selection")
    await page.evaluate("() => { const x = document.getElementById('ah-sel-x'); if (x) x.click(); }")
    ok = not zoomed.startswith("100") and reset.startswith("100") and pos0 != pos1 and closed and sel["selecting"] and not sel["viewerOpen"]
    return {"ok": ok, "evidence": f"pinch zoom={zoomed}; after double-tap={reset}; swipe left position {pos0} -> {pos1}; swipe down closed viewer={closed}; long-press selection={sel}"}


async def _check_experiments_page(harness: dict) -> dict:
    page = harness["driver"].page
    await page.click("#ah-nav-experiments")
    await asyncio.sleep(1.0)
    await page.evaluate("() => window.AH.openExperiment('breast_wording_test')")
    try:
        await page.wait_for_selector(".ah-xgrid .ah-xc", timeout=12000)
    except Exception:
        return {"ok": False, "evidence": "the grid for breast_wording_test did not render"}
    await asyncio.sleep(0.8)
    info = await page.evaluate("""() => {
        const rows = Array.from(document.querySelectorAll('.ah-xgrid .ah-xrow')).filter(r => r.querySelector('.ah-xcells .ah-xc'));
        const labels = rows.map(r => (r.querySelector('.ah-xlabel-name') || {}).textContent);
        const cells = document.querySelectorAll('.ah-xgrid .ah-xc:not(.ah-xc-empty)');
        const empty = document.querySelectorAll('.ah-xgrid .ah-xc-empty').length;
        const ids = Array.from(cells).map(c => (c.querySelector('.ah-xc-id') || {}).textContent);
        const allParts = Array.from(cells).every(c => c.querySelector('.ah-xc-note') && c.querySelectorAll('.ah-xc-star').length === 5);
        return { rows: rows.length, labels, cells: cells.length, empty, ids, allParts, bar: !!document.getElementById('ah-xbar'), general: !!document.getElementById('ah-exp-general'), send: !!document.getElementById('ah-exp-send') };
    }""")
    await _shots(harness, "experiment_grid")
    pins = page.locator(".ah-xc-pin")
    npin = await pins.count()
    cmp_open = False
    if npin >= 2:
        await pins.nth(0).click()
        await pins.nth(1).click()
        await page.click("#ah-exp-compare")
        await asyncio.sleep(0.8)
        cmp_open = await page.evaluate("() => { const c = document.getElementById('ah-cmp'); return !!c && !c.hidden && c.querySelectorAll('.ah-cmp-img').length >= 2; }")
        await harness["driver"].screenshot(f"{LABEL}_1920_experiment_compare")
        await page.keyboard.press("Escape")
        await asyncio.sleep(0.3)
        await pins.nth(0).click()
        await pins.nth(1).click()
    distinct = len(set(x for x in info["labels"] if x)) == len(info["labels"])
    ok = info["rows"] >= 3 and distinct and info["empty"] == 0 and info["cells"] == len(info["ids"]) and info["cells"] >= 6 \
        and info["allParts"] and info["bar"] and info["general"] and info["send"] and cmp_open
    return {"ok": ok, "evidence": f"{info}; pin buttons={npin}; compare opened={cmp_open}"}


async def _check_reports(harness: dict) -> dict:
    page = harness["driver"].page
    base = app_base(harness)
    shot = Path(tempfile.gettempdir()) / "harness_report_shot.png"
    _png(shot)
    await page.evaluate("() => window.AH.goView('reports')")
    await asyncio.sleep(1.0)
    direct = await page.evaluate("() => { const v = document.getElementById('view-reports'); return !!v && v.classList.contains('active') && v.offsetWidth > 300; }")
    await _shots(harness, "reports_page")
    await page.fill("#report-title", REPORT_TITLE)
    await page.fill("#report-text", "Filed by the harness to check the Reports page. It is deleted again at the end of the check.")
    await page.locator("#report-tags .report-bubble").first.click()
    await page.locator("#report-priority .report-bubble").first.click()
    await page.set_input_files("#report-shot-file", str(shot))
    await asyncio.sleep(0.8)
    attached = await page.evaluate("() => document.getElementById('report-attachments') ? document.getElementById('report-attachments').children.length : 0")
    await page.click("#report-submit")
    await asyncio.sleep(1.5)
    rl = await asyncio.to_thread(_req, base, "/api/reports")
    mine = next((r for r in rl.get("reports", []) if REPORT_TITLE in json.dumps(r)), None)
    if not mine:
        return {"ok": False, "evidence": f"report was not filed; status text={await page.inner_text('#report-form-status')!r}; list keys={list(rl)[:5]}"}
    _made["reports"].append(mine["heading"])
    await page.fill("#report-search", "HARNESS TEST REPORT")
    await asyncio.sleep(0.6)
    found = await page.evaluate("() => document.querySelectorAll('#report-list .report-item').length")
    await page.locator("#report-list .report-item-head").first.click()
    await page.locator("#report-list [data-action=edit]").first.click()
    await asyncio.sleep(0.6)
    opts = await page.evaluate("() => Array.from(document.querySelectorAll('#report-edit-status option')).map(o => o.value)")
    target = next((o for o in opts if o and o.lower() != "open"), None)
    if target:
        await page.select_option("#report-edit-status", target)
    await page.click("#report-submit")
    await asyncio.sleep(1.5)
    rl2 = await asyncio.to_thread(_req, base, "/api/reports")
    upd = next((r for r in rl2.get("reports", []) if REPORT_TITLE in json.dumps(r)), None)
    await harness["driver"].screenshot(f"{LABEL}_1920_reports_filed")
    status_after = (upd or {}).get("status")
    heading = (upd or mine)["heading"]
    try:
        await asyncio.to_thread(_req, base, "/api/reports/delete", "POST", {"heading": heading})
        _made["reports"].clear()
    except Exception as e:
        blog("e", f"report cleanup failed: {e}")
    await page.fill("#report-search", "")
    rl3 = await asyncio.to_thread(_req, base, "/api/reports")
    left = any(REPORT_TITLE in json.dumps(r) for r in rl3.get("reports", []))
    ok = direct and attached >= 1 and found >= 1 and bool(target) and (status_after or "").lower() == (target or "").lower() and not left
    return {"ok": ok, "evidence": f"opened directly={direct}; screenshot attachments={attached}; search matches={found}; status options={opts}; status after edit={status_after}; test report still present after cleanup={left}"}


checks = [
    {"name": "Tripod Sunday is not shown under Experiments", "fn": _check_tripod_not_experiment},
    {"name": "hover shows select circle, heart and a bottom bar", "fn": _check_hover_bar},
    {"name": "selecting 3 shows every action and no Hide; Compare with 2; Delete asks first", "fn": _check_selection_bar},
    {"name": "collections - create, add, remove, delete", "fn": _check_collections},
    {"name": "viewer - Details in the main bar (opens the recipe), Copy prompt in More", "fn": _check_viewer_details_more},
    {"name": "viewer - image fills the window, bars hidden at rest and shown by the hover zone", "fn": _check_viewer_fill_and_bars},
    {"name": "viewer - fullscreen button, wheel zoom and double-click reset", "fn": _check_viewer_fullscreen_zoom},
    {"name": "touch - pinch, double-tap, swipe next, swipe down, long-press select", "fn": _check_touch},
    {"name": "Experiments grid for Breast clause wording", "fn": _check_experiments_page},
    {"name": "Reports page - file, search, edit status, delete the test report", "fn": _check_reports},
]

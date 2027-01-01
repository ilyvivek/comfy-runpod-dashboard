"""CASES: batch1218_b_create_live

FREE (no pod, no AI spend) - verifies the After Hours Create page rework in the real UI:
  1 Sessions header: no "Named by the AI"/"saved" line, round + / flask / search buttons, search slide-out + Esc
  2 Chat panel: the old menu is gone, "Where to generate" sits right after the AI pill, character item inside "+",
    "+" has no tooltip
  3 Sessions save fully: chat + AI memory + outputs restored on switch, after a page reload; a new session is empty
  4 Experiment button in a plain session shows the empty state; Review hands THIS session's images to Quick Review
  5 Hover bar on an output card (Attach -> tray, Delete -> Undo restores a harmless copy)
  6 Touch (CDP touch emulation): round buttons, "+" menu, card action bar by tap, panel edge drag
  7 /api/outputs is not polled while idle (<= 2 requests in 60 s)
Screenshots: batch1218_a_<state>_<width> at 1920x1080 and 2048x1152.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1218_b_create_live
"""
from __future__ import annotations

import asyncio
import json
import shutil
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import app_base  # noqa: E402

name = "batch1218_b_create_live"
LABEL = "batch1218_b"
needs_app = True
TEST_IMG = "batch1218_hover_test.png"
SIZES = [(1920, 1080), (2560, 1440)]  # screens: 1920x1080 at 100% (emulated) and the user's 2560x1440 (real maximized window)


def _s(h: dict) -> dict:
    return h.setdefault("b1218", {})


def _req(base: str, path: str, method: str = "GET", body: dict | None = None, timeout: float = 20.0) -> dict:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    r = urllib.request.Request(f"{base}{path}", data=data, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", "replace")
        return json.loads(raw) if raw.strip() else {}


async def api(h: dict, path: str, method: str = "GET", body: dict | None = None) -> dict:
    return await asyncio.to_thread(_req, app_base(h), path, method, body)


async def shots(h: dict, state: str) -> list[str]:
    """Screenshot the current state at both required sizes."""
    page = h["driver"].page
    out = []
    for w, hh in SIZES:
        await page.set_viewport_size({"width": w, "height": hh})
        await asyncio.sleep(0.6)
        out.append(await h["driver"].screenshot(f"batch1218_a_{state}_{w}"))
    await page.set_viewport_size({"width": 1920, "height": 1080})
    await asyncio.sleep(0.4)
    return out


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)
    page = harness["driver"].page
    await page.set_viewport_size({"width": 1920, "height": 1080})
    await page.evaluate("() => { if (window.AH && !window.AH.isOn()) window.AH.setLook(true, 'harness'); if (window.AH && window.AH.openPage) window.AH.openPage('create'); }")
    await asyncio.sleep(1.2)
    st = _s(harness)
    # The Sessions list may be folded away (the user's own saved choice): unfold it so its header buttons
    # have a size, and put the user's choice back in teardown.
    st["rail_pref"] = await page.evaluate("() => localStorage.getItem('ahRailOpen')")
    await page.evaluate("() => { const b = document.getElementById('ah-ses-expand-btn'); if (b && b.offsetParent) b.click(); }")
    await asyncio.sleep(0.8)
    st["made"] = []
    # A harmless COPY of an existing output image (never touches a user image).
    out_dir = Path(str(harness.get("outputs_dir") or ""))
    src = None
    if out_dir.is_dir():
        for p in sorted(out_dir.rglob("*.png")):
            if p.name != TEST_IMG:
                src = p
                break
    if src is not None:
        dst = src.parent / TEST_IMG
        shutil.copyfile(src, dst)
        st["img_path"] = str(dst)
        st["img_date"] = src.parent.name
    listing0 = await api(harness, "/api/sessions")
    st["orig_active"] = listing0.get("active_id") or ""
    st["before_ids"] = [x["id"] for x in listing0.get("sessions", [])]


async def teardown(harness: dict) -> None:
    st = _s(harness)
    if st.get("rail_pref") == "0":
        try:
            await harness["driver"].page.evaluate("() => { const b = document.getElementById('ah-ses-collapse-btn'); if (b) b.click(); else localStorage.setItem('ahRailOpen', '0'); }")
        except Exception:  # noqa: BLE001
            pass
    try:
        # delete every session this run created: the ones it tracked plus any new one it missed (even after a failure)
        extra = []
        try:
            known = set(st.get("before_ids") or [])
            if st.get("before_ids") is not None:
                extra = [x["id"] for x in (await api(harness, "/api/sessions")).get("sessions", []) if x["id"] not in known]
        except Exception:
            pass
        for sid in list(dict.fromkeys(list(st.get("made", [])) + extra)):
            if sid == st.get("orig_active") or sid in set(st.get("before_ids") or []):
                continue
            try:
                await api(harness, f"/api/sessions/{sid}", "DELETE")
            except Exception:
                pass
        if st.get("orig_active"):
            try:
                await api(harness, f"/api/sessions/{st['orig_active']}/activate", "POST", {})
            except Exception:
                pass
        p = st.get("img_path")
        if p and Path(p).name == TEST_IMG and Path(p).exists():
            Path(p).unlink()
    except Exception:
        pass
    # The run also leaves a copy of the test picture in the user's REFERENCE pictures
    # (<timestamp>_batch1218_hover_test.png, 9 copies found 2026-12-19) — remove only those.
    try:
        for it in (await api(harness, "/api/reference-images")).get("images", []):
            fn = str(it.get("filename") or "")
            if fn.endswith("_" + TEST_IMG):
                await api(harness, "/api/reference-images", "DELETE", {"filename": fn})
    except Exception:
        pass
    await aflow.standard_teardown(harness, LABEL)


async def _new_session(h: dict, flask: bool = False) -> str:
    try:
        sid, _reused = await aflow.click_new_session(h["driver"].page, "ah-ses-exp-btn" if flask else "ah-ses-new-btn")
    except Exception as exc:  # noqa: BLE001
        print(f"[harness {LABEL}] could not start a session: {exc}", flush=True)
        return ""
    await asyncio.sleep(1.0)  # the page finishes switching
    st = _s(h)
    if _reused and sid != st.get("orig_active") and sid in (st.get("before_ids") or []):
        # It held nothing before, so it now belongs to the test: teardown deletes it with the test's chat in it.
        st["before_ids"] = [x for x in st["before_ids"] if x != sid]
    if sid not in set(st.get("before_ids") or []):   # the session open before the run is never deleted
        st["made"].append(sid)
    return sid


# ----------------------------------------------------------------------------------------------- 1 header
async def _check_header(harness: dict) -> dict:
    page = harness["driver"].page
    info = await page.evaluate("""() => {
        const head = document.querySelector('#ah-sessions-panel .ah-ses-head');
        const txt = (document.getElementById('ah-chat-head') || document.getElementById('assistant-panel') || document.body).innerText;
        const ids = ['ah-ses-new-btn','ah-ses-exp-btn','ah-ses-search-btn','ah-ses-collapse-btn'];
        const rects = ids.map(i => { const e = document.getElementById(i); if (!e) return null; const r = e.getBoundingClientRect(); return [Math.round(r.width), Math.round(r.height)]; });
        return { named: /Named by the AI/i.test(txt), sub: !!document.getElementById('ah-session-sub'),
                 oldNew: !!document.querySelector('#ah-sessions-panel .ah-ses-new'), rects,
                 oldSearch: !!document.querySelector('#ah-sessions-panel input[type=search]'), hasHead: !!head };
    }""")
    sizes = [tuple(r) for r in info["rects"] if r and r[0] > 0]
    ok = (not info["named"] and not info["sub"] and len(sizes) == 4 and len(set(sizes)) == 1 and not info["oldNew"])
    return {"ok": ok, "evidence": f"{info}"}


async def _check_search(harness: dict) -> dict:
    page = harness["driver"].page
    await page.evaluate("() => document.getElementById('ah-ses-search-btn').click()")
    await asyncio.sleep(0.7)
    opened = await page.evaluate("""() => { const h = document.querySelector('#ah-sessions-panel .ah-ses-head'); const i = document.getElementById('ah-ses-search-input');
        return { searching: h.classList.contains('searching'), focused: document.activeElement === i }; }""")
    await shots(harness, "search_open")
    await page.keyboard.press("Escape")
    await asyncio.sleep(0.6)
    closed = await page.evaluate("() => !document.querySelector('#ah-sessions-panel .ah-ses-head').classList.contains('searching')")
    return {"ok": bool(opened["searching"] and closed), "evidence": f"opened={opened}; closed_by_Esc={closed}"}


# ----------------------------------------------------------------------------------------------- 2 chat panel
async def _check_chat_panel(harness: dict) -> dict:
    page = harness["driver"].page
    info = await page.evaluate("""() => {
        const menuBtn = document.getElementById('assistant-menu-btn');
        const menu = document.getElementById('assistant-menu');
        const vis = (e) => !!e && e.offsetParent !== null && getComputedStyle(e).visibility !== 'hidden' && e.getBoundingClientRect().width > 0;
        const pill = document.getElementById('ai-cfg-pill');
        const where = document.getElementById('ah-where-wrap');
        const attach = document.getElementById('attach-menu');
        const plus = document.getElementById('attach-btn');
        return { menuBtnVisible: vis(menuBtn), menuVisible: vis(menu),
                 whereAfterPill: !!(pill && where && pill.nextElementSibling === where), whereVisible: vis(where),
                 charInPlus: !!(attach && attach.querySelector('#ah-attach-char')),
                 plusTip: !!(plus && (plus.getAttribute('title') || plus.getAttribute('data-tip') || plus.getAttribute('data-ah-title'))),
                 oldCharBtn: vis(document.getElementById('assistant-character-btn')) };
    }""")
    await shots(harness, "chat_header")
    ok = (not info["menuBtnVisible"] and not info["menuVisible"] and info["whereAfterPill"] and info["whereVisible"]
          and info["charInPlus"] and not info["plusTip"])
    return {"ok": ok, "evidence": f"{info}"}


async def _check_plus_menu(harness: dict) -> dict:
    page = harness["driver"].page
    await page.evaluate("() => document.getElementById('attach-btn').click()")
    await asyncio.sleep(0.5)
    info = await page.evaluate("""() => { const m = document.getElementById('attach-menu'); const r = m.getBoundingClientRect();
        return { open: !m.hidden && r.width > 0, items: Array.from(m.querySelectorAll('button, .attach-item')).map(b => b.textContent.trim()).slice(0, 8) }; }""")
    await shots(harness, "plus_menu")
    await page.keyboard.press("Escape")
    await page.evaluate("() => { const m = document.getElementById('attach-menu'); if (m && !m.hidden) document.getElementById('attach-btn').click(); }")
    ok = bool(info["open"] and any("character" in i.lower() for i in info["items"]))
    return {"ok": ok, "evidence": f"{info}"}


# ----------------------------------------------------------------------------------------------- 3 sessions save
async def _check_session_roundtrip(harness: dict) -> dict:
    page = harness["driver"].page
    st = _s(harness)
    a = await _new_session(harness)
    if not a:
        return {"ok": False, "evidence": "could not create session A"}
    st["a"] = a
    await asyncio.sleep(0.8)
    # inject a chat WITHOUT spending: the same hook the app uses to restore
    await page.evaluate("""() => window.__chatState.set({
        history: [{role:'user', content:'hello from batch1218'}, {role:'assistant', content:'hi, this is a saved reply'}],
        transcript: [{role:'user', text:'hello from batch1218'}, {role:'assistant', text:'hi, this is a saved reply'}],
        html: '<div class="message user"><div class="message-content">hello from batch1218</div></div><div class="message assistant"><div class="message-content">hi, this is a saved reply</div></div>',
        inline: [], meta: {} })""")
    await page.evaluate("() => window.dispatchEvent(new CustomEvent('ah-chat-turn'))")
    await asyncio.sleep(3.5)  # autosave debounce
    got = (await api(harness, f"/api/sessions/{a}")).get("session", {})
    saved_hist = len(got.get("history") or [])
    b = await _new_session(harness)
    st["b"] = b
    await asyncio.sleep(1.2)
    # attach one output record to A AFTER switching away to B (so B's save-before-new does not overwrite A's direct PATCH)
    if st.get("img_path"):
        await api(harness, f"/api/sessions/{a}", "PATCH", {"outputs": [{"k": f"img:{TEST_IMG}", "name": TEST_IMG, "date": st["img_date"], "status": "done", "source": "harness"}]})
    empty = await page.evaluate("""() => ({ hist: (window.__chatState.get().history || []).length,
        msgs: document.querySelectorAll('#assistant-messages .message').length,
        cards: document.querySelectorAll('#ah-outputs-timeline .ah-out-card').length })""")
    await shots(harness, "new_session_empty")
    await page.evaluate(f"() => document.querySelector('#ah-ses-list .ah-ses-row[data-ses-id=\"{a}\"]').click()")
    await asyncio.sleep(2.0)
    back = await page.evaluate("""() => ({ hist: (window.__chatState.get().history || []).length,
        msgs: document.querySelectorAll('#assistant-messages .message').length,
        txt: document.getElementById('assistant-messages').innerText.includes('saved reply'),
        cards: document.querySelectorAll('#ah-outputs-timeline .ah-out-card').length })""")
    await shots(harness, "session_restored")
    want_cards = 1 if st.get("img_path") else 0
    ok = (saved_hist == 2 and empty["hist"] == 0 and empty["msgs"] == 0 and empty["cards"] == 0
          and back["hist"] == 2 and back["txt"] and back["cards"] == want_cards)
    return {"ok": ok, "evidence": f"saved_history={saved_hist}; new_session={empty}; switched_back={back}; expected_cards={want_cards}"}


async def _check_reload_restores(harness: dict) -> dict:
    page = harness["driver"].page
    st = _s(harness)
    await asyncio.sleep(2.0)
    await page.reload()
    await asyncio.sleep(6.0)
    await page.evaluate("() => { if (window.AH && !window.AH.isOn()) window.AH.setLook(true, 'harness'); if (window.AH && window.AH.openPage) window.AH.openPage('create'); }")
    await asyncio.sleep(2.5)
    info = await page.evaluate("""() => ({ hist: (window.__chatState ? window.__chatState.get().history || [] : []).length,
        txt: document.getElementById('assistant-messages').innerText.includes('saved reply'),
        title: document.getElementById('ah-session-title').textContent.trim() })""")
    return {"ok": bool(info["hist"] == 2 and info["txt"]), "evidence": f"after reload (session {st.get('a')}): {info}"}


# ----------------------------------------------------------------------------------------------- 4 experiment / review
async def _check_experiment_empty_and_review(harness: dict) -> dict:
    page = harness["driver"].page
    st = _s(harness)
    await page.evaluate("""() => { window.__rev = null; window.addEventListener('ah-open-review', (e) => { window.__rev = e.detail; }, { once: true }); }""")
    await page.evaluate("() => document.getElementById('ah-exp-toggle-btn').click()")
    await asyncio.sleep(1.2)
    exp_txt = await page.evaluate("() => document.getElementById('ah-outputs-timeline').innerText")
    await shots(harness, "experiment_empty")
    await page.evaluate("() => { const b = document.getElementById('ah-exp-toggle-btn'); if (b.classList.contains('on')) b.click(); }")
    await asyncio.sleep(0.8)
    await page.evaluate("() => document.getElementById('ah-review-btn').click()")
    await asyncio.sleep(0.8)
    rev = await page.evaluate("() => window.__rev")
    # Close the Quick Review modal that #ah-review-btn opened so it doesn't cover the Create page for the next checks.
    await page.keyboard.press("Escape")
    await asyncio.sleep(0.4)
    await page.evaluate("() => { const qr = document.getElementById('ah-quick-review'); if (qr && !qr.hidden) { const b = qr.querySelector('.ah-qr-close, button'); if (b) b.click(); } }")
    await asyncio.sleep(0.4)
    names = [i.get("name") for i in ((rev or {}).get("items") or [])]
    want = [TEST_IMG] if st.get("img_path") else []
    ok = ("No experiment in this session" in exp_txt) and names == want
    return {"ok": ok, "evidence": f"experiment_text={exp_txt[:120]!r}; review_items={names}; expected={want}; label={(rev or {}).get('label')}"}


# ----------------------------------------------------------------------------------------------- 5 hover bar
async def _check_hover_bar(harness: dict) -> dict:
    page = harness["driver"].page
    st = _s(harness)
    if not st.get("img_path"):
        return {"ok": True, "evidence": "skipped: no existing output image to copy"}
    await page.evaluate("() => { const b = document.getElementById('ah-review-btn'); }")
    card = page.locator("#ah-outputs-timeline .ah-out-card").first
    await card.scroll_into_view_if_needed()
    await card.hover()
    await asyncio.sleep(0.9)
    info = await page.evaluate("""() => { const b = document.getElementById('ah-hover-bar'); if (!b) return {on:false};
        return { on: b.classList.contains('on'), btns: Array.from(b.querySelectorAll('[data-hv]')).map(x => x.dataset.hv) }; }""")
    await shots(harness, "hover_bar")
    # Re-hover after viewport resize so HV.card is bound before clicking Publish.
    await card.hover()
    await asyncio.sleep(0.5)
    # Publish -> confirmation -> Cancel (NEVER confirm: nothing is published in a test)
    await page.evaluate("() => { window.__pubCalls = 0; const o = window.publishToCivitai; window.publishToCivitai = function () { window.__pubCalls++; }; window.__pubOrig = o; }")
    await page.evaluate("() => document.querySelector('#ah-hover-bar [data-hv=\"publish\"]').click()")
    await asyncio.sleep(0.6)
    opened = await page.evaluate("() => { const d = document.getElementById('ah-civitai-confirm'); return !!(d && d.classList.contains('on') && getComputedStyle(d).display !== 'none'); }")
    await shots(harness, "civitai_confirm")
    await page.evaluate("() => document.getElementById('ah-cv-cancel').click()")
    await asyncio.sleep(0.5)
    closed = await page.evaluate("() => !document.getElementById('ah-civitai-confirm').classList.contains('on')")
    pub_calls = await page.evaluate("() => { const n = window.__pubCalls; window.publishToCivitai = window.__pubOrig; return n; }")
    cv = {"opened": opened, "closed": closed, "published": pub_calls}
    await card.hover()
    await asyncio.sleep(0.5)
    # Attach -> tray
    await page.evaluate("() => document.querySelector('#ah-hover-bar [data-hv=\"attach\"]').click()")
    await asyncio.sleep(2.0)
    tray = await page.evaluate("() => (document.getElementById('attach-tray') || {}).children ? document.getElementById('attach-tray').children.length : 0")
    # More menu items
    await card.hover()
    await asyncio.sleep(0.5)
    await page.evaluate("() => document.querySelector('#ah-hover-bar [data-hv=\"more\"]').click()")
    await asyncio.sleep(0.5)
    more = await page.evaluate("() => Array.from(document.querySelectorAll('#ah-hover-more [data-hv]')).map(x => x.dataset.hv)")
    await shots(harness, "hover_more")
    await page.keyboard.press("Escape")
    await page.evaluate("() => { const m = document.getElementById('ah-hover-more'); if (m) m.hidden = true; }")
    # Delete -> card gone -> Undo -> card back; the file must still exist after the 8 s window
    await card.hover()
    await asyncio.sleep(0.5)
    await page.evaluate("() => document.querySelector('#ah-hover-bar [data-hv=\"delete\"]').click()")
    await asyncio.sleep(0.8)
    gone = await page.evaluate("() => document.querySelectorAll('#ah-outputs-timeline .ah-out-card').length")
    await shots(harness, "delete_undo_toast")
    await page.evaluate("() => document.getElementById('ah-create-undo-btn').click()")
    await asyncio.sleep(10.0)
    back = await page.evaluate("() => document.querySelectorAll('#ah-outputs-timeline .ah-out-card').length")
    exists = Path(st["img_path"]).exists()
    ok = (info.get("on") and info.get("btns") == ["fav", "attach", "publish", "delete", "more"]
          and cv.get("opened") and cv.get("closed") and not cv.get("published")
          and tray >= 1 and {"similar", "rerun", "animate", "background", "copy", "details", "folder"} <= set(more)
          and gone == 0 and back == 1 and exists)
    return {"ok": bool(ok), "evidence": f"bar={info}; civitai={cv}; attach_tray_children={tray}; more_items={more}; cards_after_delete={gone}; cards_after_undo={back}; file_exists={exists}"}


# ----------------------------------------------------------------------------------------------- 6 touch
async def _check_touch(harness: dict) -> dict:
    page = harness["driver"].page
    st = _s(harness)
    cdp = await page.context.new_cdp_session(page)
    await cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5})

    async def tap(selector: str) -> bool:
        box = await page.evaluate("""(sel) => { const e = document.querySelector(sel); if (!e) return null; const r = e.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }""", selector)
        if not box:
            return False
        for typ in ("touchStart", "touchEnd"):
            await cdp.send("Input.dispatchTouchEvent", {"type": typ, "touchPoints": [] if typ == "touchEnd" else [{"x": box[0], "y": box[1], "id": 0}]})
            await asyncio.sleep(0.08)
        await asyncio.sleep(0.6)
        return True

    res = {}
    try:
        await tap("#ah-ses-search-btn")
        res["search_by_tap"] = await page.evaluate("() => document.querySelector('#ah-sessions-panel .ah-ses-head').classList.contains('searching')")
        await page.keyboard.press("Escape")
        await asyncio.sleep(0.6)
        await page.evaluate("""() => { window.__plusEv = []; const b = document.getElementById('attach-btn'), m = document.getElementById('attach-menu');
            ['pointerdown','pointerup','touchstart','touchend','mouseenter','mousedown','click'].forEach(n => b.addEventListener(n, (e) => window.__plusEv.push(n + ':' + (e.pointerType || '') + ':' + (m.hidden ? 'shut' : 'open')), true));
            document.addEventListener('click', (e) => window.__plusEv.push('doc-click:' + (e.target.id || e.target.className || e.target.tagName) + ':' + (m.hidden ? 'shut' : 'open')), true); }""")
        await tap("#attach-btn")
        res["plus_events"] = await page.evaluate("() => (window.__plusEv || []).join(' ')")
        res["plus_by_tap"] = await page.evaluate("() => { const m = document.getElementById('attach-menu'); return !m.hidden && m.getBoundingClientRect().width > 0; }")
        await shots(harness, "touch_plus_menu")
        await tap("#attach-btn")
        res["round_btn_px"] = await page.evaluate("() => { const r = document.getElementById('ah-ses-new-btn').getBoundingClientRect(); return [Math.round(r.width), Math.round(r.height)]; }")
        if st.get("img_path"):
            await tap("#ah-outputs-timeline .ah-out-card")
            res["bar_by_tap"] = await page.evaluate("() => { const b = document.getElementById('ah-hover-bar'); return !!(b && b.classList.contains('on')); }")
            await asyncio.sleep(0.5)
            res["viewer_after_first_tap"] = await page.evaluate("() => { const v = document.getElementById('ah-viewer'); return !!(v && !v.hidden); }")
            await shots(harness, "touch_card_bar")
            # a second tap on the same card opens the viewer; then back out
            await tap("#ah-outputs-timeline .ah-out-card [data-ah-open-output]")
            await asyncio.sleep(1.2)
            res["viewer_after_second_tap"] = await page.evaluate("() => { const v = document.getElementById('ah-viewer'); return !!(v && !v.hidden); }")
            await page.evaluate("() => { const v = document.getElementById('ah-viewer'); if (v && !v.hidden) document.getElementById('ah-v-back').click(); }")
            await asyncio.sleep(0.6)
            await tap("#ah-session-title")
        hdl = await page.evaluate("() => { const e = document.getElementById('ah-create-hdl-1'); if (!e) return null; const r = e.getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height / 2, left: r.x }; }")
        if hdl:
            # The edge may already sit at a size limit on one side, so try both directions; the user's own
            # layout is saved first and put back afterwards.
            saved_layout = await page.evaluate("() => { const k = `ahCreateLayout:${screen.width}x${screen.height}`; return [k, localStorage.getItem(k)]; }")
            moved = 0.0
            tried = []
            # Edges at a panel's minimum width cannot move (the user's layout may squeeze Outputs to its 340 px
            # minimum), so the chat panel's right edge is tried first, then others; a move is dragged back after.
            for hid, sign in (("ah-create-hdl-3", -1), ("ah-create-hdl-3", 1), ("ah-create-hdl-2", 1), ("ah-create-hdl-1", -1)):
                # close anything an earlier step left open (menus, the attach tray) so nothing covers the edge
                await page.keyboard.press("Escape")
                await page.evaluate("() => document.querySelectorAll('.ah-out-more-menu:not([hidden]), #attach-menu:not([hidden])').forEach(m => { m.hidden = true; })")
                await asyncio.sleep(0.2)
                start = await page.evaluate("(id) => { const e = document.getElementById(id); if (!e || !e.offsetParent) return null; const r = e.getBoundingClientRect(); const x = r.x + r.width / 2, y = r.y + r.height / 2; const t = document.elementFromPoint(x, y); return { x, y, left: r.x, top: t ? (t.id || String(t.className).slice(0, 40) || t.tagName) : 'none' }; }", hid)
                if not start:
                    continue
                await cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": start["x"], "y": start["y"], "id": 0}]})
                for dx in (20, 45, 70):
                    await cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": start["x"] + sign * dx, "y": start["y"], "id": 0}]})
                    await asyncio.sleep(0.05)
                await cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
                await asyncio.sleep(0.6)
                left2 = await page.evaluate("(id) => document.getElementById(id).getBoundingClientRect().x", hid)
                moved = round(left2 - start["left"], 1)
                tried.append(f"{hid}:{'+' if sign > 0 else '-'}{moved} (under finger: {start['top']})")
                if abs(moved) > 5:
                    # drag it back the same distance so the user's layout is unchanged
                    back = await page.evaluate("(id) => { const r = document.getElementById(id).getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; }", hid)
                    await cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": back["x"], "y": back["y"], "id": 0}]})
                    for frac in (0.33, 0.66, 1.0):
                        await cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": back["x"] - moved * frac, "y": back["y"], "id": 0}]})
                        await asyncio.sleep(0.05)
                    await cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
                    await asyncio.sleep(0.4)
                    break
            res["edge_drag_moved_px"] = moved
            res["edge_tries"] = tried
            await page.evaluate("([k, v]) => { if (v === null) localStorage.removeItem(k); else localStorage.setItem(k, v); }", saved_layout)
            await page.evaluate("() => window.dispatchEvent(new Event('resize'))")
        else:
            res["edge_drag_moved_px"] = None
    finally:
        await cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": False})
    ok = bool(res.get("search_by_tap") and res.get("plus_by_tap") and (res.get("bar_by_tap", True)) and not res.get("viewer_after_first_tap") and res.get("viewer_after_second_tap", True)
              and (res.get("edge_drag_moved_px") is None or abs(res["edge_drag_moved_px"]) > 5))
    return {"ok": ok, "evidence": f"{res}"}


# ----------------------------------------------------------------------------------------------- 7 polling
async def _check_no_outputs_polling(harness: dict) -> dict:
    page = harness["driver"].page
    hits = []
    def _on_req(req):
        u = req.url
        if "/api/outputs" in u and "/api/outputs/thumb" not in u and "/api/outputs/details" not in u and "/api/outputs/one" not in u:
            hits.append(u)
    page.on("request", _on_req)
    try:
        await asyncio.sleep(60.0)
    finally:
        page.remove_listener("request", _on_req)
    return {"ok": len(hits) <= 2, "evidence": f"{len(hits)} dashboard /api/outputs requests in 60 idle seconds; first: {hits[:3]}"}


checks = [
    {"name": "Sessions header - no sub-line, round + / flask / search buttons", "fn": _check_header},
    {"name": "Search slides out; Esc closes", "fn": _check_search},
    {"name": "Chat - old menu gone, Where-to-generate beside the pill, no tooltip on +", "fn": _check_chat_panel},
    {"name": "+ menu holds the character item", "fn": _check_plus_menu},
    {"name": "Sessions - chat + AI memory + outputs saved and restored; new session empty", "fn": _check_session_roundtrip},
    {"name": "Reload restores the active session", "fn": _check_reload_restores},
    {"name": "Experiment empty state and Review hands this session's images", "fn": _check_experiment_empty_and_review},
    {"name": "Output card hover bar - attach, more menu, delete + undo", "fn": _check_hover_bar},
    {"name": "Touch - taps, action bar by tap, edge drag", "fn": _check_touch},
    {"name": "No /api/outputs polling while idle", "fn": _check_no_outputs_polling},
]

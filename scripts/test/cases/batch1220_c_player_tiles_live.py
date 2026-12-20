"""CASES: batch1220_c_player_tiles_live

FREE live checks (no pod, no AI spend) through the real UI, both screens (1920x1080 and 2560x1440), 2026-12-20:
  B  Outputs-panel video tiles (first frame, play badge + duration, hover preview, no "File missing") and Gallery tiles
  C  custom video player in the AH viewer (dark and light) and Quick Review
  E  GPU panel "Video boot limit" field: shows 5 min, saving persists (original restored)
Uses two existing H3 clips from dist\\outputs (read-only). Never resizes the window; fullscreen is exercised through a stub of the window
bridge so the user's real window is not toggled. The user's remembered player settings (localStorage) are restored afterwards.

Run:  .\\venv\\Scripts\\python.exe -u scripts\\test\\run.py batch1220_c_player_tiles_live
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import app_base, blog  # noqa: E402

name = "batch1220_c_player_tiles_live"
LABEL = "batch1220_c"
needs_app = True
SIZES = [(1920, 1080), (2560, 1440)]
DATE = "2026-12-20"
CLIPS = ["001039_ComfyRunPod_00001-audio.mp4", "001225_ComfyRunPod_00002-audio.mp4"]
LS_KEYS = ["ahpVolume", "ahpMuted", "ahpSpeed", "ahpLoop", "ahpTimeMode"]


def _req(base: str, path: str, method: str = "GET", payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    rq = urllib.request.Request(f"{base}{path}", data=data, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(rq, timeout=20) as r:
        raw = r.read().decode("utf-8", "replace")
        return json.loads(raw) if raw.strip() else {}


def _pg(h):
    return h["driver"].page


async def _size(h, w, hh):
    await _pg(h).set_viewport_size({"width": w, "height": hh})
    await asyncio.sleep(0.6)


async def _shot(h, tag, w, hh):
    return await h["driver"].screenshot(f"{LABEL}_{tag}_{w}x{hh}")


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)
    base = app_base(harness)
    page = _pg(harness)
    harness["_b1220c"] = {}
    s = harness["_b1220c"]
    s["ls"] = await page.evaluate("(ks) => Object.fromEntries(ks.map(k => [k, localStorage.getItem(k)]))", LS_KEYS)
    s["day"] = await page.evaluate("() => document.documentElement.classList.contains('ah-day')")
    s["theme"] = "day" if s["day"] else "night"
    s["appearance"] = (await asyncio.to_thread(_req, base, "/api/appearance")).get("settings")
    s["prefs"] = await asyncio.to_thread(_req, base, "/api/gpu/preferences")
    await page.evaluate("() => { if (window.AH && !window.AH.isOn()) window.AH.setLook(true, 'harness'); }")
    for k in LS_KEYS:
        await page.evaluate("(k) => localStorage.removeItem(k)", k)
    await asyncio.sleep(0.5)


async def teardown(harness: dict) -> None:
    s = harness.get("_b1220c") or {}
    page = _pg(harness) if harness.get("driver") else None
    base = app_base(harness)
    try:
        if page:
            await page.keyboard.press("Escape")
            for k, v in (s.get("ls") or {}).items():
                await page.evaluate("([k, v]) => { if (v === null) localStorage.removeItem(k); else localStorage.setItem(k, v); }", [k, v])
            await _set_theme(harness, s.get("theme") or "night")
    except Exception as e:  # noqa: BLE001
        blog(LABEL, f"teardown UI restore note: {e}")
    try:
        if s.get("appearance"):
            await asyncio.to_thread(_req, base, "/api/appearance", "POST", s["appearance"])
    except Exception as e:  # noqa: BLE001
        blog(LABEL, f"teardown appearance restore note: {e}")
    try:
        orig = (s.get("prefs") or {}).get("boot_failure_threshold_video_s")
        if orig:
            await asyncio.to_thread(_req, base, "/api/gpu/preferences", "POST", {"action": "set_threshold_video", "value": float(orig)})
    except Exception as e:  # noqa: BLE001
        blog(LABEL, f"teardown prefs restore note: {e}")
    await aflow.standard_teardown(harness, LABEL)


# ----------------------------------------------------------------------------- B: tiles

async def _seed_session_videos(h) -> str:
    base = app_base(h)
    d = await asyncio.to_thread(_req, base, "/api/sessions")
    sid = d.get("active_id") or ""
    ts = time.time()
    outs = [{"k": f"img:{c}", "job_id": "", "name": c, "date": DATE, "status": "done", "source": "", "run_id": "", "ts": ts - i,
             "p": {"post_title": f"Harness clip {i + 1}", "prompt": "harness test clip", "width": 2048, "height": 1152, "steps": 8}, "models": []}
            for i, c in enumerate(CLIPS)]
    page = _pg(h)
    other = (h.get("_ses_before") or [None])[0]
    if other:   # leave the test session first, so its own (empty) autosave cannot overwrite the seeded records
        await page.evaluate("(id) => { const r = document.querySelector(`#ah-ses-list [data-ses-id=\"${id}\"]`); if (r) r.click(); }", other)
        await asyncio.sleep(2.5)
    r1 = await asyncio.to_thread(_req, base, f"/api/sessions/{sid}", "PATCH", {"outputs": outs})
    blog(LABEL, f"seeded {len(outs)} video records into test session {sid}: {str(r1)[:120]}")
    if other:
        await page.evaluate("(id) => { const r = document.querySelector(`#ah-ses-list [data-ses-id=\"${id}\"]`); if (r) r.click(); }", sid)
        await asyncio.sleep(2.5)
    return sid


async def check_outputs_tiles(harness: dict) -> dict:
    page = _pg(harness)
    await _seed_session_videos(harness)
    await page.evaluate("() => window.AH.openPage('create')")
    await asyncio.sleep(1.5)
    notes, ok = [], True
    for w, hh in SIZES:
        await _size(harness, w, hh)
        await asyncio.sleep(2.0)
        info = await page.evaluate("""() => {
            const vids = [...document.querySelectorAll('#ah-outputs-panel .ah-out-thumb video.ah-out-vid')];
            const missing = [...document.querySelectorAll('#ah-outputs-panel .ah-out-thumb-placeholder.missing')].length;
            const txt = document.getElementById('ah-outputs-panel').innerText;
            return { n: vids.length, missing, fileMissingText: /File missing/i.test(txt),
                v: vids.map(v => ({ loaded: v.classList.contains('loaded'), w: v.videoWidth, dur: v.duration, paused: v.paused, muted: v.muted,
                    badge: (v.parentNode.querySelector('.ah-out-vid-dur') || {}).textContent || '', badgeVis: !!v.parentNode.querySelector('.ah-out-vid-badge'),
                    r: v.getBoundingClientRect().toJSON() })) };
        }""")
        await _shot(harness, "outputs_tiles", w, hh)
        v0 = (info.get("v") or [None])[0]
        if not v0:
            ok = False
            notes.append(f"{w}: no video tile found (n={info.get('n')})")
            continue
        cx, cy = v0["r"]["x"] + v0["r"]["width"] / 2, v0["r"]["y"] + v0["r"]["height"] / 2
        await page.mouse.move(cx, cy)
        await asyncio.sleep(1.0)
        hov = await page.evaluate("() => { const v = document.querySelector('#ah-outputs-panel .ah-out-thumb video.ah-out-vid'); return { paused: v.paused, t: v.currentTime, muted: v.muted }; }")
        await _shot(harness, "outputs_tiles_hover", w, hh)
        await page.mouse.move(5, 5)
        await asyncio.sleep(0.6)
        after = await page.evaluate("() => document.querySelector('#ah-outputs-panel .ah-out-thumb video.ah-out-vid').paused")
        good = (info["n"] >= 2 and info["missing"] == 0 and not info["fileMissingText"]
                and all(x["loaded"] and x["w"] > 0 and x["badgeVis"] and ":" in x["badge"] for x in info["v"])
                and hov["paused"] is False and hov["muted"] is True and after is True)
        ok = ok and good
        notes.append(f"{w}: {info['n']} tiles, loaded {[x['loaded'] for x in info['v']]}, badges {[x['badge'] for x in info['v']]}, missing={info['missing']}, hover playing={not hov['paused']} muted={hov['muted']}, paused after leave={after}")
    return {"ok": ok, "evidence": " | ".join(notes)}


async def check_gallery_tiles(harness: dict) -> dict:
    page = _pg(harness)
    await page.evaluate("() => window.AH.openPage('gallery')")
    await asyncio.sleep(2.5)
    notes, ok = [], True
    for w, hh in SIZES:
        await _size(harness, w, hh)
        await asyncio.sleep(2.0)
        info = await page.evaluate("""() => {
            const tiles = [...document.querySelectorAll('.ah-tile')].filter(t => t.querySelector('video.ah-tile-media'));
            return { n: tiles.length, t: tiles.slice(0, 6).map(t => { const v = t.querySelector('video'); const b = t.querySelector('.ah-tile-badge');
                return { badge: b ? b.textContent : '', w: v.videoWidth }; }) };
        }""")
        await _shot(harness, "gallery_tiles", w, hh)
        if not info["n"]:
            ok = False
            notes.append(f"{w}: no video tile in the gallery")
            continue
        await page.evaluate("() => { const t = [...document.querySelectorAll('.ah-tile')].find(t => t.querySelector('video.ah-tile-media')); t.scrollIntoView({block: 'center'}); }")
        await asyncio.sleep(0.8)
        r = await page.evaluate("() => { const t = [...document.querySelectorAll('.ah-tile')].find(t => t.querySelector('video.ah-tile-media')); return t.getBoundingClientRect().toJSON(); }")
        await page.mouse.move(r["x"] + r["width"] / 2, r["y"] + r["height"] / 2)
        await asyncio.sleep(1.0)
        hov = await page.evaluate("() => { const t = [...document.querySelectorAll('.ah-tile')].find(t => t.querySelector('video.ah-tile-media')); const v = t.querySelector('video'); return { paused: v.paused, muted: v.muted }; }")
        await _shot(harness, "gallery_tile_hover", w, hh)
        await page.mouse.move(5, 5)
        await asyncio.sleep(0.5)
        durs = [x["badge"] for x in info["t"]]
        good = all(("Video" in b and ":" in b) for b in durs) and hov["paused"] is False and hov["muted"] is True
        ok = ok and good
        notes.append(f"{w}: {info['n']} video tiles, badges {durs[:4]}, hover playing={not hov['paused']} muted={hov['muted']}")
    return {"ok": ok, "evidence": " | ".join(notes)}


# ----------------------------------------------------------------------------- C: viewer

VSTATE = """() => {
  const v = document.getElementById('ah-v-video'); const root = document.querySelector('#ah-v-stage .ahp');
  const bar = root && root.querySelector('.ahp-bar'); const st = document.getElementById('ah-v-stage');
  const q = (s) => root && root.querySelector(s);
  const vis = (e) => !!e && !e.hidden && getComputedStyle(e).display !== 'none';
  return { open: !document.getElementById('ah-viewer').hidden, src: (v.currentSrc || v.src || '').split('/').pop().split('?')[0], paused: v.paused, muted: v.muted, volume: v.volume,
    t: v.currentTime, dur: v.duration, rate: v.playbackRate, loop: v.loop, vw: v.videoWidth, idle: !!(root && root.classList.contains('idle')),
    barOpacity: bar ? getComputedStyle(bar).opacity : null, barRect: bar ? bar.getBoundingClientRect().toJSON() : null, stRect: st.getBoundingClientRect().toJSON(),
    vTransform: getComputedStyle(v).transform, nativeControls: v.hasAttribute('controls') || v.controls,
    timeTxt: (q('.ahp-time') || {}).textContent, speedTxt: (q('.ahp-speed') || {}).textContent, markA: vis(q('.ahp-mk.a')), markB: vis(q('.ahp-mk.b')),
    abTxt: (q('.ahp-abbtn') || {}).textContent, sound: vis(q('.ahp-sound')), amb: ((document.getElementById('ah-v-amb-img') || {}).src || '').slice(0, 22),
    rootVisible: vis(root) };
}"""


async def _set_theme(h, theme: str) -> None:
    """Switch Day / Night through the real Appearance card (Settings), so every theme variable changes, not just a class."""
    page = _pg(h)
    await page.evaluate("() => window.AH.openPage('settings')")
    await asyncio.sleep(1.0)
    ok = await page.evaluate("(t) => { const b = document.querySelector(`[data-theme=\"${t}\"]`); if (!b) return false; b.click(); return true; }", theme)
    await asyncio.sleep(1.5)
    day = await page.evaluate("() => document.documentElement.classList.contains('ah-day')")
    blog(LABEL, f"theme set to {theme}: button found={ok}, html.ah-day={day}")
    await page.evaluate("() => window.AH.openPage('create')")
    await asyncio.sleep(0.8)


async def _open_viewer(h, idx=0, blur=True):
    page = _pg(h)
    await page.evaluate("([clips, date, i]) => window.AHG.openViewerWithList(clips.map(n => ({name: n, date})), i)", [CLIPS, DATE, idx])
    st = {}
    for _ in range(40):
        await asyncio.sleep(0.25)
        st = await page.evaluate(VSTATE)
        if st["open"] and st["dur"] and st["dur"] > 0:
            if blur:
                await page.evaluate("() => { if (document.activeElement && document.activeElement.blur) document.activeElement.blur(); }")  # a real user clicked a tile: focus is not in the chat box
            return st
    return st


async def _move_to(h, sel):
    r = await _pg(h).evaluate("(s) => { const e = document.querySelector(s); const r = e.getBoundingClientRect(); return {x: r.x + r.width/2, y: r.y + r.height/2, w: r.width, h: r.height, left: r.x}; }", sel)
    await _pg(h).mouse.move(r["x"], r["y"])
    return r


async def _viewer_suite(h, w, hh, light: bool) -> tuple[bool, str]:
    page = _pg(h)
    theme = "light" if light else "dark"
    probs, notes = [], []
    await _open_viewer(h, 0)
    await asyncio.sleep(0.8)
    st = await page.evaluate(VSTATE)
    if not st["open"] or not st["dur"]:
        return False, f"{theme} {w}: viewer did not open / no duration ({st})"
    if st["muted"] or st["volume"] <= 0:
        probs.append(f"sound not on at open (muted={st['muted']}, volume={st['volume']})")
    if st["paused"]:
        probs.append("not playing after open")
    if st["nativeControls"]:
        probs.append("native controls still on")
    notes.append(f"open: muted={st['muted']} vol={st['volume']:.2f} paused={st['paused']}")
    await page.mouse.move(w / 2, hh / 2)
    await asyncio.sleep(0.5)
    await _shot(h, f"viewer_{theme}_playing", w, hh)
    b, s2 = st["barRect"], st["stRect"]
    if b:
        off = abs((b["x"] + b["width"] / 2) - (s2["x"] + s2["width"] / 2))
        if off > 4 or b["bottom"] > s2["bottom"] + 1 or b["x"] < s2["x"] - 1 or b["right"] > s2["right"] + 1:
            probs.append(f"bar misaligned: bar {b['x']:.0f}..{b['right']:.0f} bottom {b['bottom']:.0f} vs stage {s2['x']:.0f}..{s2['right']:.0f} bottom {s2['bottom']:.0f}")
        notes.append(f"bar x {b['x']:.0f}-{b['right']:.0f} (centre off {off:.1f}px) in stage {s2['x']:.0f}-{s2['right']:.0f}")
    await page.mouse.move(w / 2, hh * 0.35)
    await asyncio.sleep(3.2)
    hid = await page.evaluate(VSTATE)
    await _shot(h, f"viewer_{theme}_idle", w, hh)
    if not hid["idle"] or float(hid["barOpacity"] or 1) > 0.05:
        probs.append(f"bar did not auto-hide (idle={hid['idle']}, opacity={hid['barOpacity']})")
    await page.mouse.move(w / 2 + 40, hh * 0.35 + 25)
    await asyncio.sleep(0.6)
    shown = await page.evaluate(VSTATE)
    if shown["idle"] or float(shown["barOpacity"] or 0) < 0.9:
        probs.append(f"bar did not reappear on mouse move (idle={shown['idle']}, opacity={shown['barOpacity']})")
    notes.append(f"autohide idle={hid['idle']} op={hid['barOpacity']} -> back op={shown['barOpacity']}")
    if not (shown["amb"] or "").startswith("data:image"):
        probs.append(f"ambient glow image not set (src starts '{shown['amb']}')")
    await _move_to(h, "#ah-v-stage .ahp-play")
    await page.evaluate("() => document.querySelector('#ah-v-stage .ahp-play').click()")
    await asyncio.sleep(0.5)
    p1 = await page.evaluate(VSTATE)
    if not p1["paused"]:
        probs.append("play button did not pause")
    # a pause lands between frames; the first step snaps to the frame grid, so snap first and measure after
    await page.keyboard.press(".")
    await asyncio.sleep(0.4)
    t0 = (await page.evaluate(VSTATE))["t"]
    await page.keyboard.press(".")
    await asyncio.sleep(0.4)
    p2 = await page.evaluate(VSTATE)
    await page.keyboard.press(",")
    await asyncio.sleep(0.4)
    p3 = await page.evaluate(VSTATE)
    d1, d2 = p2["t"] - t0, p2["t"] - p3["t"]
    await page.evaluate("() => document.querySelector('#ah-v-stage .ahp-infobtn').click()")
    await asyncio.sleep(0.4)
    info_rows = await page.evaluate("() => [...document.querySelectorAll('#ah-v-stage .ahp-info .ahp-ir')].map(r => r.innerText.replace(/\\s+/g, ' '))")
    await _shot(h, f"viewer_{theme}_info", w, hh)
    fps_txt = next((r for r in info_rows if r.startswith("Frame rate")), "")
    try:
        fps = float(fps_txt.split()[-2])
    except Exception:  # noqa: BLE001
        fps = 24.0
    if not (0.5 / fps < d1 < 1.6 / fps) or not (0.5 / fps < d2 < 1.6 / fps):
        probs.append(f"frame step wrong: '.' moved {d1:.4f} s, ',' moved back {d2:.4f} s, expected about {1 / fps:.4f} s")
    notes.append(f"frame step +{d1:.4f}s / -{d2:.4f}s (1/fps={1 / fps:.4f})")
    joined = " ".join(info_rows)
    if not ("×" in joined and "Frame rate" in joined and "Length" in joined and "Audio" in joined):
        probs.append(f"info popover rows incomplete: {info_rows}")
    elif "Yes" not in joined:
        probs.append(f"info says audio is not 'Yes' for an -audio clip: {info_rows}")
    notes.append(f"info {info_rows}")
    await page.evaluate("() => document.querySelector('#ah-v-stage .ahp-infobtn').click()")
    await page.evaluate("() => document.querySelector('#ah-v-stage .ahp-time').click()")
    await asyncio.sleep(0.3)
    tf = await page.evaluate(VSTATE)
    await _shot(h, f"viewer_{theme}_frames", w, hh)
    if "frame" not in (tf["timeTxt"] or ""):
        probs.append(f"frame mode text: {tf['timeTxt']!r}")
    await page.evaluate("() => document.querySelector('#ah-v-stage .ahp-time').click()")
    r = await _move_to(h, "#ah-v-stage .ahp-tl")
    await page.mouse.move(r["left"] + r["w"] * 0.6, r["y"])
    await asyncio.sleep(1.6)
    bub = await page.evaluate("""() => { const b = document.querySelector('#ah-v-stage .ahp-bubble'); const c = b.querySelector('canvas');
        let nonblank = false; try { const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; for (let i = 0; i < d.length; i += 40) { if (d[i] + d[i+1] + d[i+2] > 30) { nonblank = true; break; } } } catch (e) {}
        return { shown: !b.hidden && getComputedStyle(b).display !== 'none', text: b.querySelector('span').textContent, nonblank }; }""")
    await _shot(h, f"viewer_{theme}_bubble", w, hh)
    if not bub["shown"] or not bub["nonblank"]:
        probs.append(f"hover bubble: {bub}")
    notes.append(f"bubble {bub}")
    await page.mouse.move(r["left"] + r["w"] * 0.2, r["y"])
    await page.mouse.down()
    await page.mouse.move(r["left"] + r["w"] * 0.8, r["y"], steps=6)
    await page.mouse.up()
    await asyncio.sleep(0.4)
    sc = await page.evaluate(VSTATE)
    if abs(sc["t"] / sc["dur"] - 0.8) > 0.08:
        probs.append(f"drag scrub landed at {sc['t'] / sc['dur']:.2f} of the clip, expected ~0.80")
    await page.evaluate("() => document.querySelector('#ah-v-stage .ahp-speed').click()")
    await asyncio.sleep(0.3)
    await _shot(h, f"viewer_{theme}_speedmenu", w, hh)
    await page.evaluate("() => document.querySelector('#ah-v-stage .ahp-sp[data-s=\"0.5\"]').click()")
    await asyncio.sleep(0.3)
    sp = await page.evaluate(VSTATE)
    if sp["rate"] != 0.5 or "0.5" not in (sp["speedTxt"] or ""):
        probs.append(f"speed menu: rate {sp['rate']}, label {sp['speedTxt']!r}")
    await page.evaluate("() => document.querySelector('#ah-v-stage .ahp-speed').click()")
    await page.evaluate("() => document.querySelector('#ah-v-stage .ahp-sp[data-s=\"1\"]').click()")
    l0 = (await page.evaluate(VSTATE))["loop"]
    await page.evaluate("() => document.querySelector('#ah-v-stage .ahp-loop').click()")
    l1 = (await page.evaluate(VSTATE))["loop"]
    await page.evaluate("() => document.querySelector('#ah-v-stage .ahp-loop').click()")
    l2 = (await page.evaluate(VSTATE))["loop"]
    if not (l0 is True and l1 is False and l2 is True):
        probs.append(f"loop toggle sequence {l0},{l1},{l2} (expected true,false,true)")
    await page.evaluate("() => { const v = document.getElementById('ah-v-video'); v.currentTime = v.duration * 0.25; }")
    await asyncio.sleep(0.3)
    await page.keyboard.press("Shift+[")
    await page.evaluate("() => { const v = document.getElementById('ah-v-video'); v.currentTime = v.duration * 0.6; }")
    await asyncio.sleep(0.3)
    await page.keyboard.press("Shift+]")
    await asyncio.sleep(0.3)
    ab = await page.evaluate(VSTATE)
    await _shot(h, f"viewer_{theme}_ab", w, hh)
    if not (ab["markA"] and ab["markB"]) or "✕" not in (ab["abTxt"] or ""):
        probs.append(f"A-B markers: A={ab['markA']} B={ab['markB']} label {ab['abTxt']!r}")
    await page.evaluate("() => { const v = document.getElementById('ah-v-video'); v.currentTime = v.duration * 0.58; v.play(); }")
    await asyncio.sleep(1.6)
    lp = await page.evaluate(VSTATE)
    if lp["t"] / lp["dur"] > 0.64:
        probs.append(f"A-B loop did not hold: at {lp['t'] / lp['dur']:.2f} of the clip, B is 0.60")
    await page.evaluate("() => document.querySelector('#ah-v-stage .ahp-abbtn').click()")
    cl = await page.evaluate(VSTATE)
    if cl["markA"] or cl["markB"]:
        probs.append("A-B markers not cleared")
    notes.append(f"A-B ok={ab['markA'] and ab['markB']}")
    await page.keyboard.press("?")
    await asyncio.sleep(0.4)
    sheet = await page.evaluate("() => { const s = document.querySelector('#ah-v-stage .ahp-sheet'); return { shown: !s.hidden && getComputedStyle(s).display !== 'none', rows: s.querySelectorAll('.ahp-sheet-r').length }; }")
    await _shot(h, f"viewer_{theme}_sheet", w, hh)
    if not sheet["shown"] or sheet["rows"] < 8:
        probs.append(f"cheat-sheet: {sheet}")
    await page.keyboard.press("?")
    await page.evaluate("""() => { window.__dl = null; const o = HTMLAnchorElement.prototype.click; HTMLAnchorElement.prototype.click = function () {
        if (this.download) { const a = this; fetch(a.href).then(r => r.blob()).then(async b => { const h = new Uint8Array(await b.arrayBuffer()).slice(0, 4); window.__dl = { name: a.download, size: b.size, type: b.type, png: h[1] === 0x50 && h[2] === 0x4e && h[3] === 0x47 }; }); return; }
        return o.apply(this, arguments); }; window.__dlOrig = o; }""")
    await page.evaluate("() => document.querySelector('#ah-v-stage .ahp-snap').click()")
    await asyncio.sleep(1.2)
    dl = await page.evaluate("() => { HTMLAnchorElement.prototype.click = window.__dlOrig; return window.__dl; }")
    if not dl or not dl.get("png") or not str(dl.get("name", "")).endswith(".png") or dl.get("size", 0) < 5000:
        probs.append(f"save-frame: {dl}")
    notes.append(f"save frame {dl}")
    fs = await page.evaluate("""async () => { const had = window.pywebview; window.__fsCalls = 0;
        window.pywebview = { api: { toggle_fullscreen: async () => { window.__fsCalls++; return true; } } };
        const before = document.querySelector('#ah-v-stage .ahp-fs').innerHTML;
        document.querySelector('#ah-v-stage .ahp-fs').click(); await new Promise(r => setTimeout(r, 1200));
        const mid = document.querySelector('#ah-v-stage .ahp-fs').innerHTML;
        document.querySelector('#ah-v-stage .ahp-fs').click(); await new Promise(r => setTimeout(r, 1200));
        const end = document.querySelector('#ah-v-stage .ahp-fs').innerHTML;
        window.pywebview = had; return { calls: window.__fsCalls, changed: before !== mid, back: before === end }; }""")
    if fs["calls"] != 2 or not fs["changed"] or not fs["back"]:
        probs.append(f"fullscreen button: {fs}")
    barb = (await page.evaluate(VSTATE))["barRect"]
    await page.mouse.move(w / 2, hh * 0.4)
    for _ in range(4):
        await page.mouse.wheel(0, -300)
        await asyncio.sleep(0.15)
    await asyncio.sleep(0.5)
    z = await page.evaluate(VSTATE)
    await _shot(h, f"viewer_{theme}_zoom", w, hh)
    zb = z["barRect"]
    sc_ok = z["vTransform"] not in ("none", "matrix(1, 0, 0, 1, 0, 0)")
    if not sc_ok or abs(zb["width"] - barb["width"]) > 2 or abs(zb["height"] - barb["height"]) > 2:
        probs.append(f"zoom: transform {z['vTransform']}, bar {barb['width']:.0f}x{barb['height']:.0f} -> {zb['width']:.0f}x{zb['height']:.0f}")
    notes.append(f"zoom transform {z['vTransform'][:40]}, bar w {barb['width']:.0f}->{zb['width']:.0f}")
    await page.mouse.dblclick(w / 2, hh * 0.4)
    await asyncio.sleep(0.4)
    return not probs, f"{theme} {w}x{hh}: " + ("; ".join(probs) if probs else "all OK") + " [" + "; ".join(notes)[:420] + "]"


async def check_viewer_player(harness: dict) -> dict:
    page = _pg(harness)
    ok, out = True, []
    for light in (False, True):
        await _set_theme(harness, "day" if light else "night")
        for w, hh in SIZES:
            await _size(harness, w, hh)
            good, ev = await _viewer_suite(harness, w, hh, light)
            ok = ok and good
            out.append(ev)
            await page.keyboard.press("Escape")
            await asyncio.sleep(0.5)
    await _set_theme(harness, harness["_b1220c"].get("theme") or "night")
    return {"ok": ok, "evidence": " || ".join(out)[:3500]}


async def check_viewer_keys_and_sound(harness: dict) -> dict:
    """Arrows change the item, Esc closes, mute one clip then open another -> sound on again, Home/End/J/speed keys."""
    page = _pg(harness)
    probs, notes = [], []
    for w, hh in SIZES:
        await _size(harness, w, hh)
        st = await _open_viewer(harness, 0)
        await asyncio.sleep(0.6)
        if st.get("muted"):
            probs.append(f"{w}: first open muted")
        await page.keyboard.press("Shift+M")
        await asyncio.sleep(0.3)
        mu = await page.evaluate(VSTATE)
        if not mu["muted"]:
            probs.append(f"{w}: Shift+M did not mute")
        await page.keyboard.press("ArrowRight")
        await asyncio.sleep(1.5)
        nx = await page.evaluate(VSTATE)
        if nx["src"] != CLIPS[1] or nx["muted"]:
            probs.append(f"{w}: after ArrowRight src={nx['src']} muted={nx['muted']} (expected {CLIPS[1]} with sound on)")
        await page.keyboard.press("ArrowLeft")
        await asyncio.sleep(1.5)
        pv = await page.evaluate(VSTATE)
        if pv["src"] != CLIPS[0]:
            probs.append(f"{w}: ArrowLeft src={pv['src']}")
        await page.keyboard.press("Home")
        await asyncio.sleep(0.3)
        h0 = (await page.evaluate(VSTATE))["t"]
        await page.keyboard.press("End")
        await asyncio.sleep(0.4)
        h1 = await page.evaluate(VSTATE)
        await page.keyboard.press("j")
        await asyncio.sleep(0.3)
        j = (await page.evaluate(VSTATE))["t"]
        await page.keyboard.press("]")
        await asyncio.sleep(0.3)
        sp = (await page.evaluate(VSTATE))["rate"]
        for _ in range(3):
            await page.keyboard.press("[")
        await asyncio.sleep(0.3)
        sp2 = (await page.evaluate(VSTATE))["rate"]
        await page.keyboard.press("]")
        await page.keyboard.press("]")
        await asyncio.sleep(0.2)
        sp3 = (await page.evaluate(VSTATE))["rate"]
        if sp != 1.5 or sp2 != 0.25 or sp3 != 1:
            probs.append(f"{w}: speed keys ] -> {sp}, [[[ -> {sp2}, ]] -> {sp3} (expected 1.5, 0.25, 1)")
        if h0 > 0.3:
            probs.append(f"{w}: Home went to {h0:.2f} s")
        notes.append(f"{w}: Home t={h0:.2f}, End t={h1['t']:.2f}/{h1['dur']:.2f}, J ->{j:.2f}, speeds {sp}/{sp2}/{sp3}")
        await page.keyboard.press("Space")
        await asyncio.sleep(0.4)
        a = (await page.evaluate(VSTATE))["paused"]
        await page.keyboard.press("k")
        await asyncio.sleep(0.4)
        b = (await page.evaluate(VSTATE))["paused"]
        if not (a is True and b is False):
            probs.append(f"{w}: Space/K play-pause sequence paused={a},{b} (expected True,False)")
        await page.keyboard.press("Escape")
        await asyncio.sleep(0.5)
        if not await page.evaluate("() => document.getElementById('ah-viewer').hidden"):
            probs.append(f"{w}: Esc did not close the viewer")
        await _open_viewer(harness, 0)
        await page.keyboard.press("Shift+M")
        await asyncio.sleep(0.2)
        await page.keyboard.press("Escape")
        await asyncio.sleep(0.5)
        again = await _open_viewer(harness, 1)
        await asyncio.sleep(0.5)
        again = await page.evaluate(VSTATE)
        if again["muted"]:
            probs.append(f"{w}: muted a clip, opened another -> still muted")
        await page.keyboard.press("Escape")
        await asyncio.sleep(0.4)
        notes.append(f"{w}: reopen after mute -> muted={again['muted']}")
    return {"ok": not probs, "evidence": ("; ".join(probs) if probs else "all OK") + " [" + " | ".join(notes) + "]"}


async def check_quick_review_player(harness: dict) -> dict:
    page = _pg(harness)
    probs, notes = [], []
    qs = """() => { const v = document.getElementById('ah-qr-video'); const r = v && v.parentNode.querySelector('.ahp');
        const bar = r && r.querySelector('.ahp-bar'); const p = window.AHPlayer.get(v);
        const mk = (key, code) => { const e = new KeyboardEvent('keydown', { key, code: code || '', cancelable: true }); return p.handleKey(e); };
        return { open: !document.getElementById('ah-quick-review').hidden, paused: v.paused, muted: v.muted, vol: v.volume, native: v.controls, t: v.currentTime, dur: v.duration,
          bar: bar ? bar.getBoundingClientRect().toJSON() : null, vis: !!r && !r.hidden }; }"""
    probe = """() => { const v = document.getElementById('ah-qr-video'); const p = window.AHPlayer.get(v);
        const mk = (key) => p.handleKey(new KeyboardEvent('keydown', { key, cancelable: true })); return { kHandled: mk('k'), jHandled: mk('j') }; }"""
    for w, hh in SIZES:
        await _size(harness, w, hh)
        await page.evaluate("([clips, date]) => window.dispatchEvent(new CustomEvent('ah-open-review', { detail: { label: 'Harness clips', items: clips.map(n => ({name: n, date})) } }))", [CLIPS, DATE])
        await asyncio.sleep(2.5)
        await page.evaluate("() => { if (document.activeElement && document.activeElement.blur) document.activeElement.blur(); }")
        await page.mouse.move(w / 2, hh / 2)
        await asyncio.sleep(0.5)
        st = await page.evaluate(qs)
        st.update(await page.evaluate(probe))   # one-off key probe (J seeks back 2 s; K must not be taken)
        await page.evaluate("() => { const v = document.getElementById('ah-qr-video'); v.currentTime = 0.5; v.play(); }")
        await asyncio.sleep(0.4)
        await _shot(harness, "quickreview_player", w, hh)
        if not st["open"] or not st["vis"]:
            probs.append(f"{w}: Quick Review/player not shown ({st})")
            await page.keyboard.press("Escape")
            continue
        if st["muted"] or st["paused"] or st["native"]:
            probs.append(f"{w}: QR open muted={st['muted']} paused={st['paused']} native={st['native']}")
        if st["kHandled"]:
            probs.append(f"{w}: K is handled by the player (must stay Keep in Quick Review)")
        if not st["jHandled"]:
            probs.append(f"{w}: J not handled by the player")
        await page.keyboard.press("Space")
        await asyncio.sleep(0.4)
        p1 = (await page.evaluate(qs))["paused"]
        await page.keyboard.press(".")
        await asyncio.sleep(0.4)
        t1 = (await page.evaluate(qs))["t"]
        await page.keyboard.press(",")
        await asyncio.sleep(0.4)
        t0 = (await page.evaluate(qs))["t"]
        if p1 is not True or not (0.01 < t1 - t0 < 0.1):
            probs.append(f"{w}: Space paused={p1}, frame step delta {t1 - t0:.4f}")
        await page.keyboard.press("?")
        await asyncio.sleep(0.3)
        await _shot(harness, "quickreview_sheet", w, hh)
        await page.keyboard.press("?")
        notes.append(f"{w}: sound on, Space pause ok, step {t1 - t0:.4f}s, K not taken, bar x {st['bar']['x']:.0f}-{st['bar']['right']:.0f}")
        await page.keyboard.press("Escape")
        await asyncio.sleep(0.6)
        if not await page.evaluate("() => document.getElementById('ah-quick-review').hidden"):
            probs.append(f"{w}: Esc did not close Quick Review")
    return {"ok": not probs, "evidence": ("; ".join(probs) if probs else "all OK") + " [" + " | ".join(notes) + "]"}


# ----------------------------------------------------------------------------- E: GPU panel field

async def check_gpu_panel_video_limit(harness: dict) -> dict:
    page = _pg(harness)
    base = app_base(harness)
    probs, notes = [], []
    await page.evaluate("() => window.AH.openPage('library')")
    await asyncio.sleep(1.2)
    clicked = await page.evaluate("() => { const b = [...document.querySelectorAll('.ah-lib-card')].find(x => /GPUs/.test(x.textContent)); if (!b) return false; b.click(); return true; }")
    blog(LABEL, f"Library 'GPUs & providers' card clicked: {clicked}")
    await asyncio.sleep(2.0)
    for w, hh in SIZES:
        await _size(harness, w, hh)
        await page.evaluate("() => { const e = document.getElementById('gpu-failure-threshold-video'); if (e) e.scrollIntoView({block: 'center'}); }")
        await asyncio.sleep(0.8)
        vals = await page.evaluate("""() => ({ video: (document.getElementById('gpu-failure-threshold-video') || {}).value, image: (document.getElementById('gpu-failure-threshold') || {}).value,
            labels: [...document.querySelectorAll('#launch-settings-card .field-label')].map(l => l.textContent.trim()).filter(t => /boot|limit|minutes/i.test(t)),
            vis: !!(document.getElementById('gpu-failure-threshold-video') && document.getElementById('gpu-failure-threshold-video').offsetParent) })""")
        await _shot(harness, "gpu_video_limit", w, hh)
        if not vals["vis"]:
            probs.append(f"{w}: video limit field not visible ({vals})")
            continue
        srv = await asyncio.to_thread(_req, base, "/api/gpu/preferences")
        sv, si = srv.get("boot_failure_threshold_video_s"), srv.get("boot_failure_threshold_s")
        notes.append(f"{w}: panel video={vals['video']} min / image={vals['image']} min; server video={sv} s image={si} s; labels {vals['labels']}")
        if float(vals["video"]) * 60 != float(sv) or float(vals["image"]) * 60 != float(si):
            probs.append(f"{w}: panel shows video {vals['video']} / image {vals['image']} min but server has {sv} s / {si} s")
    srv = await asyncio.to_thread(_req, base, "/api/gpu/preferences")
    if float(srv.get("boot_failure_threshold_video_s")) != 180.0 or float(srv.get("boot_failure_threshold_s")) != 180.0:
        probs.append(f"expected video 180 s / image 180 s (user decision 2026-12-20), server has {srv.get('boot_failure_threshold_video_s')} / {srv.get('boot_failure_threshold_s')}")
    await page.evaluate("() => { const e = document.getElementById('gpu-failure-threshold-video'); e.value = '6'; e.dispatchEvent(new Event('input', {bubbles: true})); document.getElementById('btn-gpu-threshold-video-save').click(); }")
    await asyncio.sleep(1.5)
    srv2 = await asyncio.to_thread(_req, base, "/api/gpu/preferences")
    if float(srv2.get("boot_failure_threshold_video_s")) != 360.0 or float(srv2.get("boot_failure_threshold_s")) != float(srv.get("boot_failure_threshold_s")):
        probs.append(f"save 6 min: server video {srv2.get('boot_failure_threshold_video_s')} image {srv2.get('boot_failure_threshold_s')}")
    await _shot(harness, "gpu_video_limit_saved", 2560, 1440)   # the viewport is at the 2560 screen here
    await page.evaluate("() => { const e = document.getElementById('gpu-failure-threshold-video'); e.value = '3'; document.getElementById('btn-gpu-threshold-video-save').click(); }")
    await asyncio.sleep(1.5)
    srv3 = await asyncio.to_thread(_req, base, "/api/gpu/preferences")
    if float(srv3.get("boot_failure_threshold_video_s")) != 180.0:
        probs.append(f"restore to 3 min failed: {srv3.get('boot_failure_threshold_video_s')}")
    notes.append(f"saved 6 min -> {srv2.get('boot_failure_threshold_video_s')} s, restored -> {srv3.get('boot_failure_threshold_video_s')} s")
    await page.evaluate("() => window.AH.openPage('create')")
    return {"ok": not probs, "evidence": ("; ".join(probs) if probs else "all OK") + " [" + " | ".join(notes) + "]"}


# ----------------------------------------------------------------------------- Fix round 1 re-checks (2026-12-20)

def _dash_log_size() -> int:
    from helpers.b1213 import ROOT
    try:
        return (ROOT / "dist" / "dashboard.log").stat().st_size
    except OSError:
        return 0


def _dash_log_since(pos: int) -> str:
    from helpers.b1213 import ROOT
    try:
        with open(ROOT / "dist" / "dashboard.log", "rb") as f:
            f.seek(pos)
            return f.read().decode("utf-8", "replace")
    except OSError:
        return ""


async def check_rail_video_thumbs(harness: dict) -> dict:
    page = _pg(harness)
    pos = _dash_log_size()
    await _seed_session_videos(harness)
    await page.evaluate("() => window.AH.openPage('create')")
    await asyncio.sleep(2.0)
    probs, notes = [], []
    JS = """() => { const rail = document.getElementById('ah-sessions-panel');
        const vids = [...rail.querySelectorAll('video')]; const imgs = [...rail.querySelectorAll('img')];
        return { collapsed: rail.classList.contains('collapsed'), vids: vids.length, vidsOk: vids.filter(v => v.videoWidth > 0 && v.readyState >= 2).length,
          imgs: imgs.length, broken: imgs.filter(i => i.complete && i.naturalWidth === 0).length, brokenSrc: imgs.filter(i => i.complete && i.naturalWidth === 0).slice(0, 2).map(i => i.src.slice(-70)) }; }"""
    for w, hh in SIZES:
        await _size(harness, w, hh)
        await page.evaluate("() => { const ses = document.getElementById('ah-sessions-panel'); const b = document.getElementById('ah-ses-expand-btn'); if (ses && ses.classList.contains('collapsed') && b) b.click(); }")
        await asyncio.sleep(2.5)
        full = await page.evaluate(JS)
        await _shot(harness, "rail_full", w, hh)
        await page.evaluate("() => { const b = document.getElementById('ah-ses-collapse-btn'); if (b) b.click(); }")
        await asyncio.sleep(2.0)
        slim = await page.evaluate(JS)
        await _shot(harness, "rail_slim", w, hh)
        await page.evaluate("() => { const b = document.getElementById('ah-ses-expand-btn'); if (b) b.click(); }")
        await asyncio.sleep(0.8)
        notes.append(f"{w}: full {full['vids']} video thumbs ({full['vidsOk']} with a frame), {full['broken']} broken imgs; slim ({'collapsed' if slim['collapsed'] else 'NOT collapsed'}) {slim['vids']} videos ({slim['vidsOk']} ok), {slim['broken']} broken")
        if full["vids"] < 1 or full["vidsOk"] < full["vids"] or full["broken"]:
            probs.append(f"{w} full rail: {full}")
        if not slim["collapsed"] or slim["vidsOk"] < slim["vids"] or slim["broken"]:
            probs.append(f"{w} slim rail: {slim}")
    log = _dash_log_since(pos)
    bad = [ln for ln in log.splitlines() if "/api/outputs/thumb" in ln and ".mp4" in ln and '" 404' in ln]
    if bad:
        probs.append(f"{len(bad)} /api/outputs/thumb ...mp4 404 line(s) since the check started, e.g. {bad[0][-150:]}")
    notes.append(f"mp4 thumb 404s from the rail in this check: {len(bad)}")
    return {"ok": not probs, "evidence": ("; ".join(probs) if probs else "all OK") + " [" + " | ".join(notes) + "]"}


async def check_player_polish(harness: dict) -> dict:
    """Timeline outline after mouse vs keyboard, popovers above their own buttons inside the stage."""
    page = _pg(harness)
    probs, notes = [], []
    for w, hh in SIZES:
        await _size(harness, w, hh)
        await _open_viewer(harness, 0)
        await asyncio.sleep(0.8)
        await page.mouse.move(w / 2, hh / 2)
        r = await _move_to(harness, "#ah-v-stage .ahp-tl")
        await page.mouse.down(); await page.mouse.move(r["left"] + r["w"] * 0.7, r["y"], steps=4); await page.mouse.up()
        await asyncio.sleep(0.5)
        ms = await page.evaluate("""() => { const tl = document.querySelector('#ah-v-stage .ahp-tl'); const t = tl.querySelector('.ahp-track'); const a = getComputedStyle(tl), b = getComputedStyle(t);
            return { outline: a.outlineStyle + ' ' + a.outlineWidth, tlShadow: a.boxShadow, trackShadow: b.boxShadow, focused: document.activeElement === tl }; }""")
        await _shot(harness, "player_after_mouse", w, hh)
        if (ms["outline"].startswith("solid") and not ms["outline"].endswith(" 0px")) or ms["trackShadow"] != "none" or ms["tlShadow"] != "none":
            probs.append(f"{w}: after a mouse click/drag the timeline still has an outline/glow: {ms}")
        # keyboard focus: Tab until the timeline has focus. The mouse drag above left the browser's Tab starting point ON the timeline
        # (the next Tab then goes to Mute), so reopen the viewer first = what a user pressing Tab right after opening it gets.
        await page.keyboard.press("Escape")
        await asyncio.sleep(0.5)
        await _open_viewer(harness, 0)
        await asyncio.sleep(0.6)
        # the browser's Tab starting point after opening is unpredictable (it landed on Mute), so start from the Play button and
        # press Tab like a keyboard user: Frame back, Frame forward, Time, then the Seek timeline MUST be next
        await page.evaluate("() => document.querySelector('#ah-v-stage .ahp-play').focus()")
        got = False
        seq = []
        for _ in range(8):
            await page.keyboard.press("Tab")
            ac = await page.evaluate("() => { const a = document.activeElement; return a ? (a.id || a.className || a.tagName).toString().slice(0, 30) : ''; }")
            seq.append(ac)
            if await page.evaluate("() => document.activeElement && document.activeElement.classList.contains('ahp-tl')"):
                got = True
                break
        if not got:   # the timeline MUST be in the Tab order (2026-12-20): a failure, then focus it by hand so the glow check can still run
            probs.append(f"{w}: Tab from Play never reached the timeline within 8 presses (stops: {seq[:10]})")
            notes.append(f"{w}: Tab order never reached the timeline (first stops: {seq[:8]}); focusing it after a key press instead")
            await page.keyboard.press("Shift")
            await page.evaluate("() => document.querySelector('#ah-v-stage .ahp-tl').focus()")
            got = await page.evaluate("() => document.activeElement && document.activeElement.classList.contains('ahp-tl')")
        notes.append(f"{w}: Tab reached the timeline after {len(seq)} press(es): {seq[-4:]}")
        ks = await page.evaluate("""() => { const tl = document.querySelector('#ah-v-stage .ahp-tl'); const t = tl.querySelector('.ahp-track'); const a = getComputedStyle(tl), b = getComputedStyle(t);
            return { outline: a.outlineStyle + ' ' + a.outlineWidth, trackShadow: b.boxShadow, matches: tl.matches(':focus-visible') }; }""")
        await page.mouse.move(w / 2, hh / 2)
        await asyncio.sleep(0.3)
        await _shot(harness, "player_keyboard_focus", w, hh)
        if not got or ks["trackShadow"] == "none" or (ks["outline"].startswith("solid") and not ks["outline"].endswith(" 0px")):
            probs.append(f"{w}: keyboard focus (reached={got}): expected a soft glow on the track and no outline, found {ks}")
        # popovers
        await page.evaluate("() => { document.activeElement && document.activeElement.blur && document.activeElement.blur(); }")
        geo = {}
        for tag, btn, pop in (("speed", ".ahp-speed", ".ahp-speedmenu"), ("info", ".ahp-infobtn", ".ahp-info")):
            await page.mouse.move(w / 2, hh / 2)
            await page.evaluate("(b) => document.querySelector('#ah-v-stage ' + b).click()", btn)
            await asyncio.sleep(0.5)
            g = await page.evaluate("""([b, p]) => { const B = document.querySelector('#ah-v-stage ' + b).getBoundingClientRect(), P = document.querySelector('#ah-v-stage ' + p).getBoundingClientRect(), S = document.getElementById('ah-v-stage').getBoundingClientRect();
                return { bcx: B.x + B.width / 2, btop: B.y, pcx: P.x + P.width / 2, pleft: P.x, pright: P.right, pbottom: P.bottom, ptop: P.y, sl: S.x, sr: S.right, st: S.y, vis: P.width > 0 }; }""", [btn, pop])
            await _shot(harness, f"player_{tag}_popover", w, hh)
            await page.evaluate("(b) => document.querySelector('#ah-v-stage ' + b).click()", btn)
            geo[tag] = g
            inside = g["pleft"] >= g["sl"] - 1 and g["pright"] <= g["sr"] + 1 and g["ptop"] >= g["st"]
            above = g["pbottom"] <= g["btop"] + 1
            near = abs(g["pcx"] - g["bcx"]) < 60 or g["pright"] >= g["sr"] - 12 or g["pleft"] <= g["sl"] + 12   # centred on the button unless clamped to the stage edge
            if not (g["vis"] and inside and above and near):
                probs.append(f"{w} {tag} popover: {g}")
            notes.append(f"{w} {tag}: popover centre {g['pcx']:.0f} vs button centre {g['bcx']:.0f}, bottom {g['pbottom']:.0f} <= button top {g['btop']:.0f}, inside stage={inside}")
        await page.keyboard.press("Escape")
        await asyncio.sleep(0.5)
    return {"ok": not probs, "evidence": ("; ".join(probs) if probs else "all OK") + " [" + " | ".join(notes) + "]"}


async def check_qr_bar_fit(harness: dict) -> dict:
    page = _pg(harness)
    probs, notes = [], []
    for w, hh in SIZES:
        await _size(harness, w, hh)
        await page.evaluate("([clips, date]) => window.dispatchEvent(new CustomEvent('ah-open-review', { detail: { label: 'Harness clips', items: clips.map(n => ({name: n, date})) } }))", [CLIPS, DATE])
        await asyncio.sleep(2.5)
        await page.mouse.move(w / 2, hh / 2)
        await asyncio.sleep(0.6)
        g = await page.evaluate("""() => { const v = document.getElementById('ah-qr-video'); const bar = v.parentNode.querySelector('.ahp-bar').getBoundingClientRect(); const vr = v.getBoundingClientRect();
            const asp = v.videoWidth / v.videoHeight; let pw = vr.width, ph = vr.width / asp; if (ph > vr.height) { ph = vr.height; pw = vr.height * asp; }
            const px = vr.x + (vr.width - pw) / 2, py = vr.y + (vr.height - ph) / 2;
            return { bl: bar.x, br: bar.right, bt: bar.y, bb: bar.bottom, pl: px, pr: px + pw, pt: py, pb: py + ph }; }""")
        await _shot(harness, "qr_bar_fit", w, hh)
        inside = g["bl"] >= g["pl"] - 1 and g["br"] <= g["pr"] + 1 and g["bb"] <= g["pb"] + 1 and g["bt"] >= g["pt"]
        notes.append(f"{w}: bar x {g['bl']:.0f}-{g['br']:.0f} bottom {g['bb']:.0f} vs picture x {g['pl']:.0f}-{g['pr']:.0f} bottom {g['pb']:.0f}")
        if not inside:
            probs.append(f"{w}: bar not inside the picture: {g}")
        await page.keyboard.press("Escape")
        await asyncio.sleep(0.6)
    return {"ok": not probs, "evidence": ("; ".join(probs) if probs else "all OK") + " [" + " | ".join(notes) + "]"}


async def check_tile_badges_vs_hover(harness: dict) -> dict:
    page = _pg(harness)
    probs, notes = [], []
    await _seed_session_videos(harness)
    for w, hh in SIZES:
        await _size(harness, w, hh)
        await page.evaluate("() => window.AH.openPage('create')")
        await asyncio.sleep(2.5)
        r = await page.evaluate("() => document.querySelector('#ah-outputs-panel .ah-out-thumb video.ah-out-vid').getBoundingClientRect().toJSON()")
        before = await page.evaluate("() => getComputedStyle(document.querySelector('#ah-outputs-panel .ah-out-vid-badge')).opacity")
        await page.mouse.move(r["x"] + r["width"] / 2, r["y"] + r["height"] / 2)
        await asyncio.sleep(0.9)
        after = await page.evaluate("() => getComputedStyle(document.querySelector('#ah-outputs-panel .ah-out-card:first-child .ah-out-vid-badge, #ah-outputs-panel .ah-out-vid-badge')).opacity")
        await _shot(harness, "outputs_badge_hover", w, hh)
        await page.mouse.move(5, 5)
        notes.append(f"{w} Outputs badge opacity {before} -> {after} on hover")
        if float(after) > 0.05 or float(before) < 0.5:
            probs.append(f"{w} Outputs: badge opacity {before} -> {after}")
        await page.evaluate("() => window.AH.openPage('gallery')")
        await asyncio.sleep(2.5)
        await page.evaluate("() => { const t = [...document.querySelectorAll('.ah-tile')].find(t => t.querySelector('video.ah-tile-media')); t.scrollIntoView({block: 'center'}); }")
        await asyncio.sleep(0.8)
        gr = await page.evaluate("() => { const t = [...document.querySelectorAll('.ah-tile')].find(t => t.querySelector('video.ah-tile-media')); return t.getBoundingClientRect().toJSON(); }")
        gb = await page.evaluate("() => getComputedStyle([...document.querySelectorAll('.ah-tile')].find(t => t.querySelector('video.ah-tile-media')).querySelector('.ah-tile-badge')).opacity")
        await page.mouse.move(gr["x"] + gr["width"] / 2, gr["y"] + gr["height"] / 2)
        await asyncio.sleep(0.9)
        ga = await page.evaluate("() => getComputedStyle([...document.querySelectorAll('.ah-tile')].find(t => t.querySelector('video.ah-tile-media')).querySelector('.ah-tile-badge')).opacity")
        await _shot(harness, "gallery_badge_hover", w, hh)
        await page.mouse.move(5, 5)
        notes.append(f"{w} Gallery badge opacity {gb} -> {ga} on hover")
        if float(ga) > 0.05 or float(gb) < 0.5:
            probs.append(f"{w} Gallery: badge opacity {gb} -> {ga}")
        await page.evaluate("() => window.AH.openPage('create')")
    return {"ok": not probs, "evidence": ("; ".join(probs) if probs else "all OK") + " [" + " | ".join(notes) + "]"}


async def check_gpu_label_and_typing_keys(harness: dict) -> dict:
    page = _pg(harness)
    probs, notes = [], []
    await page.evaluate("() => window.AH.openPage('library')")
    await asyncio.sleep(1.2)
    await page.evaluate("() => { const b = [...document.querySelectorAll('.ah-lib-card')].find(x => /GPUs/.test(x.textContent)); if (b) b.click(); }")
    await asyncio.sleep(2.0)
    lab = await page.evaluate("() => ((document.querySelector('label[for=gpu-failure-threshold]') || {}).textContent || '').trim()")
    await page.evaluate("() => { const e = document.getElementById('gpu-failure-threshold'); if (e) e.scrollIntoView({block: 'center'}); }")
    await asyncio.sleep(0.6)
    await _shot(harness, "gpu_image_label", 2560, 1440)
    notes.append(f"label: {lab!r}")
    if lab != "Image boot limit (minutes)":
        probs.append(f"GPU label is {lab!r}, expected 'Image boot limit (minutes)'")
    await page.evaluate("() => window.AH.openPage('create')")
    await asyncio.sleep(1.2)
    for w, hh in SIZES:
        await _size(harness, w, hh)
        await page.click("#assistant-input")
        await page.keyboard.type("hello harness", delay=15)
        inbox = await page.evaluate("() => document.activeElement && document.activeElement.id")
        # open a video in the viewer while the chat box has focus; the keys must work at once
        await _open_viewer(harness, 0, blur=False)
        await asyncio.sleep(0.8)
        await page.keyboard.press("Shift+M")
        await asyncio.sleep(0.3)
        mu = (await page.evaluate(VSTATE))["muted"]
        await page.keyboard.press("Space")
        await asyncio.sleep(0.4)
        pa = (await page.evaluate(VSTATE))["paused"]
        await page.keyboard.press("Escape")
        await asyncio.sleep(0.5)
        # Quick Review too
        await page.click("#assistant-input")
        await page.evaluate("([clips, date]) => window.dispatchEvent(new CustomEvent('ah-open-review', { detail: { label: 'Harness clips', items: clips.map(n => ({name: n, date})) } }))", [CLIPS, DATE])
        await asyncio.sleep(2.5)
        await page.keyboard.press("Space")
        await asyncio.sleep(0.4)
        qp = await page.evaluate("() => document.getElementById('ah-qr-video').paused")
        await page.keyboard.press("Escape")
        await asyncio.sleep(0.5)
        txt = await page.evaluate("() => document.getElementById('assistant-input').value")
        await page.evaluate("() => { const e = document.getElementById('assistant-input'); e.value = ''; e.dispatchEvent(new Event('input', {bubbles: true})); e.blur(); }")
        notes.append(f"{w}: typed in {inbox}; viewer Shift+M muted={mu}, Space paused={pa}; Quick Review Space paused={qp}; chat text after = {txt!r}")
        if mu is not True or pa is not True or qp is not True:
            probs.append(f"{w}: keys after typing in the chat box: viewer muted={mu} paused={pa}, Quick Review paused={qp}")
    return {"ok": not probs, "evidence": ("; ".join(probs) if probs else "all OK") + " [" + " | ".join(notes) + "]"}


async def check_video_count_inactive_session(harness: dict) -> dict:
    """video_count for a NON-active session (backend/sessions_api.py): seed 2 video records, leave the session, read the list."""
    page = _pg(harness)
    base = app_base(harness)
    probs, notes = [], []
    sid = await _seed_session_videos(harness)
    other = (harness.get("_ses_before") or [None])[0]
    if other:
        await page.evaluate("(id) => { const r = document.querySelector(`#ah-ses-list [data-ses-id=\"${id}\"]`); if (r) r.click(); }", other)
        await asyncio.sleep(3.0)
    d = await asyncio.to_thread(_req, base, "/api/sessions")
    row = next((x for x in d.get("sessions", []) if x.get("id") == sid), {})
    active = d.get("active_id")
    notes.append(f"session {sid[:8]} active={active == sid}: image_count={row.get('image_count')} video_count={row.get('video_count')}")
    if active == sid:
        probs.append("could not leave the test session (no other session to switch to)")
    if row.get("video_count") != 2 or row.get("image_count") != 2:
        probs.append(f"inactive session with 2 videos reports image_count={row.get('image_count')} video_count={row.get('video_count')} (expected 2 and 2)")
    for w, hh in SIZES:
        await _size(harness, w, hh)
        await asyncio.sleep(1.5)
        await _shot(harness, "video_count_inactive_rail", w, hh)
    # open it: the header must say "2 videos" (not "2 images")
    await page.evaluate("(id) => { const r = document.querySelector(`#ah-ses-list [data-ses-id=\"${id}\"]`); if (r) r.click(); }", sid)
    await asyncio.sleep(3.0)
    sub = await page.evaluate("() => (document.getElementById('ah-session-sub') || {}).innerText || ''")
    notes.append(f"header after opening it: {sub!r}")
    if "video" not in sub.lower() or "image" in sub.lower().replace("2 videos", ""):
        probs.append(f"header wording {sub!r} (expected '2 videos')")
    await _shot(harness, "video_count_header", 2560, 1440)
    return {"ok": not probs, "evidence": ("; ".join(probs) if probs else "all OK") + " [" + " | ".join(notes) + "]"}


async def check_video_title_sidecar(harness: dict) -> dict:
    """Verify #ah-v-title shows the video post_title ('Linen Light', 'Steam Wall') via both Outputs-panel list and Gallery /api/outputs sidecar."""
    page = _pg(harness)
    base = app_base(harness)
    out_dir = Path(__file__).resolve().parents[3] / "dist" / "outputs" / DATE
    v1 = next((p.name for p in sorted(out_dir.glob("170840_*.mp4"))), "")
    v2 = next((p.name for p in sorted(out_dir.glob("171218_*.mp4"))), "")
    if not v1 or not v2:
        return {"ok": False, "evidence": f"missing fresh 170840/171218 mp4s in {out_dir} (found v1={v1!r}, v2={v2!r})"}
    targets = [(v1, "Linen Light"), (v2, "Steam Wall")]
    probs, notes = [], []

    async def _wait_title() -> str:
        for _ in range(40):
            await asyncio.sleep(0.25)
            st = await page.evaluate(VSTATE)
            if st["open"] and st["dur"] and st["dur"] > 0:
                await page.evaluate("() => { if (document.activeElement && document.activeElement.blur) document.activeElement.blur(); }")
                return await page.evaluate("() => (document.getElementById('ah-v-title') || {}).textContent || ''")
        return ""

    # Fetch /api/outputs once to verify the backend sidecar path returns post_title
    api_outs = await asyncio.to_thread(_req, base, "/api/outputs")
    raw_items = api_outs if isinstance(api_outs, list) else (api_outs.get("items") or api_outs.get("outputs") or [])
    api_items = {it.get("name"): it for it in raw_items if isinstance(it, dict)}

    for w, hh in SIZES:
        await _size(harness, w, hh)
        for nm, want in targets:
            # 1) Outputs-panel path: pass post_title explicitly on an uncached item
            await page.evaluate("([n, d, t]) => window.AHG.openViewerWithList([{ name: n, date: d, post_title: t }], 0)", [nm, DATE, want])
            got1 = (await _wait_title()).strip()
            if got1 != want:
                probs.append(f"{w} {nm} outputs-path: #ah-v-title={got1!r} (expected {want!r})")
            await page.keyboard.press("Escape")
            await asyncio.sleep(0.4)

            # 2) Gallery /api/outputs sidecar path
            it = api_items.get(nm)
            if not it:
                probs.append(f"{w} {nm}: not found in /api/outputs")
            else:
                if (it.get("post_title") or "").strip() != want:
                    probs.append(f"{w} {nm} /api/outputs post_title={it.get('post_title')!r} (expected {want!r})")
                await page.evaluate("(it) => window.AHG.openViewerWithList([it], 0)", it)
                got2 = (await _wait_title()).strip()
                if got2 != want:
                    probs.append(f"{w} {nm} gallery-sidecar-path: #ah-v-title={got2!r} (expected {want!r})")
                if nm == v1:
                    await _shot(harness, "video_title", w, hh)
                await page.keyboard.press("Escape")
                await asyncio.sleep(0.4)
                notes.append(f"{w} {nm}: outputs={got1!r}, sidecar={got2!r}")

    return {"ok": not probs, "evidence": ("; ".join(probs) + " | " if probs else "") + " | ".join(notes)}


checks = [
    {"name": "B Outputs panel video tiles", "fn": check_outputs_tiles},
    {"name": "B Gallery video tiles", "fn": check_gallery_tiles},
    {"name": "C viewer custom player dark and light", "fn": check_viewer_player},
    {"name": "C viewer keys, items, sound on every open", "fn": check_viewer_keys_and_sound},
    {"name": "C Quick Review player", "fn": check_quick_review_player},
    {"name": "E GPU panel video boot limit", "fn": check_gpu_panel_video_limit},
    {"name": "F rail video thumbs full and slim", "fn": check_rail_video_thumbs},
    {"name": "F player timeline focus and popover placement", "fn": check_player_polish},
    {"name": "F Quick Review bar fits the picture", "fn": check_qr_bar_fit},
    {"name": "F tile badges vs hover icons", "fn": check_tile_badges_vs_hover},
    {"name": "F GPU image label and keys after typing", "fn": check_gpu_label_and_typing_keys},
    {"name": "G video_count for an inactive session", "fn": check_video_count_inactive_session},
    {"name": "H video title sidecar in viewer", "fn": check_video_title_sidecar},
]

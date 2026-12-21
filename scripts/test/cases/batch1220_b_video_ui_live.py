"""CASES: batch1220_b_video_ui_live

FREE live UI checks (no pod, no AI spend) at both 1920x1080 and 2560x1440:
  1. GET /api/video/grade-presets returns 200 with all 6 presets.
  2. Gallery video player bar shows .ahp-extend and .ahp-grade; .ahp-grade opens
     .ahp-grademenu cleanly (zero clipping); clicking Kodak 2383 runs
     POST /api/video/grade and creates a graded file on disk (deleted in cleanup);
     clicking .ahp-extend runs POST /api/video/extend-frame, switches to Create
     with reference image attached and prompt pre-filled.
  3. Triggering still_gate progress event shows non-blocking #still-gate-banner
     with countdown + Approve + Dismiss; Dismiss hides it cleanly.

Run:  .\\venv\\Scripts\\python.exe -u scripts\\test\\run.py batch1220_b_video_ui_live
"""
from __future__ import annotations

import asyncio
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import ROOT, app_base, blog  # noqa: E402

name = "batch1220_b_video_ui_live"
LABEL = "batch1220_b"
needs_app = True
SIZES = [(1920, 1080), (2560, 1440)]
DATE = "2026-12-20"


def _req(base: str, path: str, method: str = "GET", payload: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    rq = urllib.request.Request(f"{base}{path}", data=data, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(rq, timeout=20) as r:
        raw = r.read().decode("utf-8", "replace")
        return r.status, (json.loads(raw) if raw.strip() else {})


def _pg(h):
    return h["driver"].page


async def _size(h, w: int, hh: int) -> None:
    await _pg(h).set_viewport_size({"width": w, "height": hh})
    await asyncio.sleep(0.6)


async def _shot(h, tag: str, w: int, hh: int) -> str:
    return await h["driver"].screenshot(f"{LABEL}_{tag}_{w}x{hh}")


def _pick_clip() -> str:
    d = ROOT / "dist" / "outputs" / DATE
    mp4s = sorted(d.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not mp4s:
        raise RuntimeError(f"No .mp4 found in {d}")
    return mp4s[0].name


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)
    page = _pg(harness)
    harness["_b1220b"] = {"graded_files": [], "ref_files": []}
    await page.evaluate("() => { if (window.AH && !window.AH.isOn()) window.AH.setLook(true, 'harness'); }")
    await asyncio.sleep(0.5)


async def teardown(harness: dict) -> None:
    s = harness.get("_b1220b") or {}
    page = _pg(harness) if harness.get("driver") else None
    try:
        if page:
            await page.evaluate("() => { const b = document.getElementById('still-gate-banner'); if (b) { b.hidden = true; b.style.display = 'none'; } }")
            await page.keyboard.press("Escape")
    except Exception as e:  # noqa: BLE001
        blog(LABEL, f"teardown UI note: {e}")
    for rel in s.get("graded_files") or []:
        p = ROOT / "dist" / "outputs" / rel
        if p.is_file():
            try:
                p.unlink()
                blog(LABEL, f"deleted temp graded file: {p.name}")
            except Exception as e:  # noqa: BLE001
                blog(LABEL, f"could not delete {p}: {e}")
    for ref in s.get("ref_files") or []:
        p = ROOT / "dist" / "reference_images" / ref
        if p.is_file():
            try:
                p.unlink()
                blog(LABEL, f"deleted temp ref frame: {p.name}")
            except Exception as e:  # noqa: BLE001
                blog(LABEL, f"could not delete {p}: {e}")
    await aflow.standard_teardown(harness, LABEL)


async def check_grade_presets_api(harness: dict) -> dict:
    base = app_base(harness)
    status, data = await asyncio.to_thread(_req, base, "/api/video/grade-presets")
    presets = data.get("presets") or []
    ids = [p.get("id") for p in presets]
    if status != 200 or len(presets) != 6 or "kodak2383" not in ids:
        return {"ok": False, "evidence": f"status={status}, count={len(presets)}, ids={ids}"}
    return {"ok": True, "evidence": f"HTTP 200, 6 presets: {ids}"}


async def check_player_grade_and_extend_ui(harness: dict) -> dict:
    page = _pg(harness)
    clip = _pick_clip()
    s = harness["_b1220b"]
    problems = []
    notes = []

    for w, hh in SIZES:
        await _size(h=harness, w=w, hh=hh)
        await page.evaluate("([name, date]) => window.AHG.openViewerWithList([{name, date}], 0)", [clip, DATE])
        opened = False
        for _ in range(40):
            await asyncio.sleep(0.25)
            opened = await page.evaluate("""() => {
                const v = document.getElementById('ah-v-video');
                const vw = document.getElementById('ah-viewer');
                return !!(vw && !vw.hidden && v && v.duration > 0);
            }""")
            if opened:
                break
        if not opened:
            problems.append(f"{w}x{hh}: viewer failed to open {clip}")
            continue

        # Wake controls bar
        await page.mouse.move(w / 2, hh - 80)
        await asyncio.sleep(0.4)

        btn_state = await page.evaluate("""() => {
            const root = document.querySelector('#ah-v-stage .ahp');
            const ext = root && root.querySelector('.ahp-extend');
            const grd = root && root.querySelector('.ahp-grade');
            const vis = (el) => {
                if (!el) return false;
                const r = el.getBoundingClientRect();
                const cs = getComputedStyle(el);
                return !el.hidden && cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 0 && r.height > 0;
            };
            return { ext: vis(ext), grd: vis(grd) };
        }""")
        if not btn_state["ext"] or not btn_state["grd"]:
            problems.append(f"{w}x{hh}: player buttons not visible: {btn_state}")
        await _shot(harness, "player_bar", w, hh)

        # Open grade menu
        await page.evaluate("() => document.querySelector('#ah-v-stage .ahp .ahp-grade').click()")
        await asyncio.sleep(0.4)
        menu_info = await page.evaluate("""([vw, vh]) => {
            const m = document.querySelector('#ah-v-stage .ahp .ahp-grademenu');
            if (!m || m.hidden) return { open: false };
            const r = m.getBoundingClientRect();
            const items = [...m.querySelectorAll('.ahp-gd')].map(b => b.dataset.g);
            return {
                open: true,
                items,
                clipped: r.left < 0 || r.top < 0 || r.right > vw || r.bottom > vh,
                rect: { l: Math.round(r.left), t: Math.round(r.top), r: Math.round(r.right), b: Math.round(r.bottom) }
            };
        }""", [w, hh])
        if not menu_info.get("open") or menu_info.get("clipped") or "kodak2383" not in (menu_info.get("items") or []):
            problems.append(f"{w}x{hh}: grade menu issue: {menu_info}")
        await _shot(harness, "grade_menu", w, hh)

        # Click Kodak 2383 and await /api/video/grade
        async with page.expect_response(lambda r: "/api/video/grade" in r.url and r.request.method == "POST", timeout=30000) as resp_info:
            await page.evaluate("() => document.querySelector('#ah-v-stage .ahp .ahp-grademenu [data-g=\"kodak2383\"]').click()")
        resp = await resp_info.value
        grade_json = await resp.json()
        if resp.status != 200 or not grade_json.get("ok"):
            problems.append(f"{w}x{hh}: POST /api/video/grade failed: {resp.status} {grade_json}")
        else:
            rel = grade_json.get("path") or ""
            s["graded_files"].append(rel)
            graded_path = ROOT / "dist" / "outputs" / rel
            if not graded_path.is_file() or graded_path.stat().st_size < 1000:
                problems.append(f"{w}x{hh}: graded file missing on disk: {graded_path}")
            else:
                # Delete immediately so gallery stays clean
                graded_path.unlink(missing_ok=True)
                notes.append(f"{w}x{hh}: graded {grade_json.get('filename')}")

        # Click .ahp-extend and await /api/video/extend-frame
        await page.mouse.move(w / 2, hh - 80)
        await asyncio.sleep(0.3)
        async with page.expect_response(lambda r: "/api/video/extend-frame" in r.url and r.request.method == "POST", timeout=20000) as ext_info:
            await page.evaluate("() => document.querySelector('#ah-v-stage .ahp .ahp-extend').click()")
        ext_resp = await ext_info.value
        ext_json = await ext_resp.json()
        if ext_resp.status != 200 or not ext_json.get("ok") or not ext_json.get("reference_image"):
            problems.append(f"{w}x{hh}: POST /api/video/extend-frame failed: {ext_resp.status} {ext_json}")
        else:
            s["ref_files"].append(ext_json["reference_image"])
        await asyncio.sleep(0.7)

        create_state = await page.evaluate("""() => {
            const chatActive = !!document.querySelector('.views .view[data-view="chat"].active');
            const viewerHidden = !!document.getElementById('ah-viewer')?.hidden;
            const chat = document.getElementById('assistant-input') || document.getElementById('ah-chat-input');
            const val = chat ? chat.value : '';
            const att = typeof pendingAttachments !== 'undefined' && Array.isArray(pendingAttachments)
                ? pendingAttachments.length
                : document.querySelectorAll('.attach-chip, .att-chip, .ah-att-chip, .att-thumb').length;
            return { chatActive, viewerHidden, val, att };
        }""")
        if not create_state["chatActive"] or not create_state["viewerHidden"] or "Continue this video smoothly" not in create_state["val"]:
            problems.append(f"{w}x{hh}: extend did not close viewer + switch to create + prefill prompt: {create_state}")
        await _shot(harness, "extend_create", w, hh)

        # Clean up attachments/text and close viewer before next size
        await page.evaluate("""() => {
            if (typeof clearAttachments === 'function') clearAttachments();
            const chat = document.getElementById('assistant-input') || document.getElementById('ah-chat-input');
            if (chat) chat.value = '';
        }""")
        await page.keyboard.press("Escape")
        await asyncio.sleep(0.3)

    if problems:
        return {"ok": False, "evidence": "; ".join(problems)}
    return {"ok": True, "evidence": f"clip={clip}; both sizes ok; grade kodak2383 + extend-frame verified ({'; '.join(notes)})"}


async def check_still_gate_banner_ui(harness: dict) -> dict:
    page = _pg(harness)
    problems = []
    await page.keyboard.press("Escape")
    await asyncio.sleep(0.3)

    for w, hh in SIZES:
        await _size(harness, w, hh)
        await page.evaluate("""() => {
            if (typeof handleProgressEvent !== 'function') throw new Error('handleProgressEvent not found');
            handleProgressEvent({ type: 'still_gate', data: { group: 'test_film', state: 'waiting', auto_in_s: 25 } });
        }""")
        await asyncio.sleep(0.4)
        st = await page.evaluate("""([vw, vh]) => {
            const b = document.getElementById('still-gate-banner');
            if (!b) return { exists: false };
            const r = b.getBoundingClientRect();
            const txt = (b.querySelector('.still-gate-text') || {}).textContent || '';
            const app = b.querySelector('.still-gate-approve');
            const dis = b.querySelector('.still-gate-dismiss');
            return {
                exists: true,
                visible: !b.hidden && getComputedStyle(b).display !== 'none' && r.width > 0 && r.height > 0,
                txt,
                hasApprove: !!app,
                hasDismiss: !!dis,
                clipped: r.left < 0 || r.top < 0 || r.right > vw || r.bottom > vh
            };
        }""", [w, hh])
        if not st.get("visible") or not st.get("hasApprove") or not st.get("hasDismiss") or st.get("clipped") or "auto-approving in" not in st.get("txt", ""):
            problems.append(f"{w}x{hh}: still-gate banner bad state: {st}")
        await _shot(harness, "still_gate", w, hh)

        await page.evaluate("() => document.querySelector('#still-gate-banner .still-gate-dismiss').click()")
        await asyncio.sleep(0.3)
        hidden_after = await page.evaluate("""() => {
            const b = document.getElementById('still-gate-banner');
            return !!b && (b.hidden || getComputedStyle(b).display === 'none');
        }""")
        if not hidden_after:
            problems.append(f"{w}x{hh}: still-gate banner did not hide after Dismiss")

    if problems:
        return {"ok": False, "evidence": "; ".join(problems)}
    return {"ok": True, "evidence": "still_gate banner visible with countdown + Approve + Dismiss at 1920x1080 and 2560x1440; Dismiss hides cleanly"}


checks = [
    {"name": "GET /api/video/grade-presets returns 6 presets", "fn": check_grade_presets_api},
    {"name": "Player bar .ahp-grade + .ahp-extend + kodak2383 + extend-frame (both sizes)", "fn": check_player_grade_and_extend_ui},
    {"name": "Non-blocking #still-gate-banner countdown + Dismiss (both sizes)", "fn": check_still_gate_banner_ui},
]

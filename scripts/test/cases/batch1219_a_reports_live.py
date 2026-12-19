"""CASES: batch1219_a_reports_live

LIVE (no pod; ONE short real AI reply, about $0.001-0.006) - verifies Pending Verification reports
that can be proven without a pod, on BOTH 1920x1080 and 2560x1440:
  1 "List of GPUs" (2026-11-27): Settings -> GPUs has a "Show All" button that lists every catalog GPU
    (more rows) and flips to "Hide Unused"; the user's previous choice is restored afterwards.
  2 "Opening attached image" (2026-11-26): clicking an attached picture opens it in the NEW viewer, view-only
    (Favorite / Delete / Publish / Edit hidden - it is a reference file, not an output).
  3 "App freezing" (2026-11-28): while the agent streams a real reply, the page never stalls - the
    longest gap between animation frames and between 50 ms timer ticks is measured (pass: < 1000 ms).
  4 "Cost tracking" (2026-11-28): the chat's running total (/api/ai/live chat_cost_usd) equals the sum
    of the ledger's confirmed charges for this chat, and the reply's footer cost matches its ledger row.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1219_a_reports_live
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
from helpers.b1213 import app_base, wait_log  # noqa: E402

name = "batch1219_a_reports_live"
LABEL = "batch1219_a"
needs_app = True
SIZES = [(1920, 1080), (2560, 1440)]
CHAT_PROMPT = "Reply with one short sentence about candlelight."
ROOT = Path(__file__).resolve().parents[3]


def _s(h: dict) -> dict:
    return h.setdefault("b1219a", {})


def _get(base: str, path: str) -> dict:
    with urllib.request.urlopen(f"{base}{path}", timeout=15) as r:
        raw = r.read().decode("utf-8", "replace")
        return json.loads(raw) if raw.strip() else {}


async def shots(h: dict, state: str) -> list[str]:
    page = h["driver"].page
    out = []
    for w, hh in SIZES:
        await page.set_viewport_size({"width": w, "height": hh})
        await asyncio.sleep(0.6)
        out.append(await h["driver"].screenshot(f"{LABEL}_{state}_{w}"))
    await page.set_viewport_size({"width": 1920, "height": 1080})
    await asyncio.sleep(0.3)
    return out


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)
    page = harness["driver"].page
    await page.set_viewport_size({"width": 1920, "height": 1080})
    await page.evaluate("() => { if (window.AH && !window.AH.isOn()) window.AH.setLook(true, 'harness'); if (window.AH && window.AH.openPage) window.AH.openPage('create'); }")
    await asyncio.sleep(1.0)
    _s(harness)["showall_pref"] = await page.evaluate("() => localStorage.getItem('gpuStatsShowAll')")


async def teardown(harness: dict) -> None:
    page = harness["driver"].page
    try:
        pref = _s(harness).get("showall_pref")
        await page.evaluate("(v) => { if (v === null) localStorage.removeItem('gpuStatsShowAll'); else localStorage.setItem('gpuStatsShowAll', v); }", pref)
        await page.evaluate("() => { document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })); if (typeof state !== 'undefined' && state.attachments) { state.attachments = []; if (typeof renderAttachTray === 'function') renderAttachTray(); } }")
    except Exception:
        pass
    await aflow.standard_teardown(harness, LABEL)


async def check_gpu_show_all(harness: dict) -> dict:
    page = harness["driver"].page
    await page.evaluate("() => { localStorage.setItem('gpuStatsShowAll', '0'); if (typeof switchView === 'function') switchView('system'); }")
    await asyncio.sleep(1.5)
    info0 = await page.evaluate("""() => { const b = document.getElementById('btn-gpu-showall'); const card = document.getElementById('gpu-stats-card');
        if (card) card.scrollIntoView({block: 'start'});
        return { btn: b ? b.textContent.trim() : null, rows: document.querySelectorAll('#gpu-stats-rows tr, #gpu-stats-rows .gpu-stat-row, #gpu-stats-rows > *').length, cardHidden: card ? card.hidden : null }; }""")
    if not info0.get("btn"):
        return {"ok": False, "evidence": f"Show All button not found: {info0}"}
    if info0["btn"] != "Show All":
        await page.evaluate("() => document.getElementById('btn-gpu-showall').click()")
        await asyncio.sleep(2.0)
        info0 = await page.evaluate("() => ({ btn: document.getElementById('btn-gpu-showall').textContent.trim(), rows: document.querySelectorAll('#gpu-stats-rows tr, #gpu-stats-rows .gpu-stat-row, #gpu-stats-rows > *').length })")
    shot_a = await shots(harness, "gpu_used_only")
    await page.evaluate("() => document.getElementById('btn-gpu-showall').click()")
    info1 = None
    for _ in range(20):
        await asyncio.sleep(0.5)
        info1 = await page.evaluate("() => ({ btn: document.getElementById('btn-gpu-showall').textContent.trim(), rows: document.querySelectorAll('#gpu-stats-rows tr, #gpu-stats-rows .gpu-stat-row, #gpu-stats-rows > *').length })")
        if info1["rows"] > info0["rows"]:
            break
    shot_b = await shots(harness, "gpu_show_all")
    await page.evaluate("() => document.getElementById('btn-gpu-showall').click()")
    await asyncio.sleep(1.5)
    info2 = await page.evaluate("() => ({ btn: document.getElementById('btn-gpu-showall').textContent.trim(), rows: document.querySelectorAll('#gpu-stats-rows tr, #gpu-stats-rows .gpu-stat-row, #gpu-stats-rows > *').length })")
    await page.evaluate("() => window.AH && window.AH.openPage('create')")
    ok = info0["btn"] == "Show All" and info1["btn"] == "Hide Unused" and info1["rows"] > info0["rows"] and info2["btn"] == "Show All"
    return {"ok": ok, "evidence": f"before={info0}; after Show All={info1}; after Hide Unused={info2}; shots={shot_a + shot_b}"}


async def check_attached_image_opens(harness: dict) -> dict:
    page = harness["driver"].page
    refs = await asyncio.to_thread(_get, app_base(harness), "/api/reference-images")
    items = refs if isinstance(refs, list) else (refs.get("images") or refs.get("items") or refs.get("files") or [])
    names = [i if isinstance(i, str) else (i.get("filename") or i.get("name")) for i in items]
    names = [n for n in names if n and n.lower().endswith((".png", ".jpg", ".jpeg", ".webp"))]
    if not names:
        return {"ok": False, "evidence": f"no reference picture to attach (reply keys: {list(refs)[:6] if isinstance(refs, dict) else type(refs).__name__})"}
    fn = names[0]
    await page.evaluate("() => window.AH && window.AH.openPage('create')")
    await asyncio.sleep(0.6)
    added = await page.evaluate("(fn) => { if (typeof addAttachment !== 'function') return 'no addAttachment'; addAttachment([fn], 'reference', fn, 'image'); return document.querySelectorAll('#attach-tray .attach-thumb img').length; }", fn)
    await asyncio.sleep(0.8)
    shot_tray = await shots(harness, "attach_tray")
    await page.evaluate("() => { const im = document.querySelector('#attach-tray .attach-thumb img'); if (im) im.click(); }")
    await asyncio.sleep(1.5)
    view = await page.evaluate("""() => { const vis = (el) => !!el && !el.hidden && getComputedStyle(el).display !== 'none' && el.getBoundingClientRect().width > 100;
        const ah = document.getElementById('ah-viewer'); const old = document.querySelector('.viewer-modal');
        const img = document.querySelector('#ah-v-img');
        const hidden = ['ah-v-fav', 'ah-v-del', 'ah-v-pub', 'ah-v-edit'].filter(id => { const b = document.getElementById(id); return !b || getComputedStyle(b).display === 'none'; });
        return { ahViewer: vis(ah), oldViewer: vis(old), viewOnly: ah ? ah.classList.contains('ah-v-attach') : false, hiddenButtons: hidden,
                 imgSrc: img ? (img.getAttribute('src') || '').slice(0, 120) : '' }; }""")
    shot_view = await shots(harness, "attach_viewer")
    await page.evaluate("() => document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))")
    await asyncio.sleep(0.6)
    await page.evaluate("() => { if (typeof state !== 'undefined') { state.attachments = []; if (typeof renderAttachTray === 'function') renderAttachTray(); } }")
    ok = isinstance(added, int) and added >= 1 and view["ahViewer"] and not view["oldViewer"] and view["viewOnly"] and len(view["hiddenButtons"]) == 4 and "/api/reference-images/" in view["imgSrc"]
    return {"ok": ok, "evidence": f"attached={fn} tray_imgs={added}; viewer={view}; shots={shot_tray + shot_view}"}


_FRAME_PROBE = """() => { window.__ahProbe = { maxFrame: 0, maxTick: 0, frames: 0, stop: false };
    let last = performance.now(); const p = window.__ahProbe;
    const f = (t) => { const g = t - last; last = t; p.frames++; if (p.frames > 2 && g > p.maxFrame) p.maxFrame = g; if (!p.stop) requestAnimationFrame(f); };
    requestAnimationFrame(f);
    let lt = performance.now(); const iv = setInterval(() => { const n = performance.now(); const g = n - lt; lt = n; if (g > p.maxTick) p.maxTick = g; if (p.stop) clearInterval(iv); }, 50);
    return true; }"""


async def check_freeze_and_cost(harness: dict) -> dict:
    page = harness["driver"].page
    base = app_base(harness)
    await page.evaluate("() => window.AH && window.AH.openPage('create')")
    await asyncio.sleep(0.8)
    start_idx = len(harness["log_watcher"].raw_lines)
    t0 = time.time()
    await page.evaluate(_FRAME_PROBE)
    await harness["driver"].send_prompt(CHAT_PROMPT)
    mid_shot = None
    await asyncio.sleep(4.0)
    mid_shot = await harness["driver"].screenshot(f"{LABEL}_reply_streaming_1920")
    served = await wait_log(harness, "Turn served by provider", start_idx, 180.0)
    await asyncio.sleep(3.0)
    probe = await page.evaluate("() => { const p = window.__ahProbe || {}; p.stop = true; return { maxFrame: Math.round(p.maxFrame || 0), maxTick: Math.round(p.maxTick || 0), frames: p.frames || 0 }; }")
    secs = round(time.time() - t0, 1)
    done_shots = await shots(harness, "reply_done")
    # Cost: ledger rows for this chat vs the live total vs the reply footer.
    live = await asyncio.to_thread(_get, base, "/api/ai/live")
    sys.path.insert(0, str(ROOT))
    from backend.assistant_usage import _read_rows, _latest_by_request  # noqa: E402
    rows = _latest_by_request(_read_rows())
    conv = ""
    try:
        import re as _re
        for ln in harness["log_watcher"].raw_lines[start_idx:]:
            m = _re.search(r"conversation[ _]id[=: ]+'?([0-9a-f-]{8,})", ln)
            if m:
                conv = m.group(1)
                break
    except Exception:
        pass
    new_rows = [r for r in rows if str(r.get("ts") or "") >= time.strftime("%Y-%m-%dT%H:%M", time.localtime(t0 - 60))]
    if not conv and new_rows:
        conv = str(new_rows[-1].get("conversation_id") or "")
    mine = [r for r in rows if conv and r.get("conversation_id") == conv and r.get("status", "success") == "success"]
    ledger_sum = round(sum(float(r.get("cost_actual") or 0) for r in mine), 6)
    live_total = float(live.get("chat_cost_usd") or 0)
    footer = await page.evaluate("""() => { const t = Array.from(document.querySelectorAll('#assistant-messages *')).map(e => e.childElementCount === 0 ? (e.textContent || '') : '').filter(s => /tokens \\(/.test(s)); return t.slice(-1)[0] || ''; }""")
    import re
    fm = re.search(r"\\$([0-9.]+)\\s*$", footer.strip())
    footer_cost = float(fm.group(1)) if fm else None
    last_cost = float(mine[-1].get("cost_actual") or 0) if mine else None
    engine = (live.get("active") or {}).get("engine")
    cost_ok = bool(mine) and abs(live_total - ledger_sum) <= max(0.000002, ledger_sum * 0.01) and (footer_cost is None or last_cost is None or abs(footer_cost - last_cost) <= 0.000002)
    freeze_ok = probe["maxFrame"] < 1000 and probe["maxTick"] < 1000
    ok = bool(served) and freeze_ok and (cost_ok or engine != "openrouter")
    return {"ok": ok, "evidence": (
        f"reply_served={bool(served)} in {secs}s; FREEZE probe: longest frame gap {probe['maxFrame']} ms, longest timer gap {probe['maxTick']} ms over {probe['frames']} frames (pass < 1000 ms); "
        f"COST: engine={engine}; conversation={conv or '?'}; ledger rows for this chat={len(mine)}, ledger sum=${ledger_sum:.6f}, app total=${live_total:.6f}; "
        f"last reply ledger=${(last_cost or 0):.6f}, footer='{footer.strip()[-90:]}'; shots={[mid_shot] + done_shots}"
    )}


checks = [
    {"name": "List of GPUs - Show All / Hide Unused", "fn": check_gpu_show_all},
    {"name": "Opening attached image in the viewer", "fn": check_attached_image_opens},
    {"name": "No freeze while the agent streams + cost total matches the ledger", "fn": check_freeze_and_cost},
]

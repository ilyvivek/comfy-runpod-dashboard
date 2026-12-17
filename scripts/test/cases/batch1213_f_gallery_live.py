"""CASES: batch1213_f_gallery_live

LIVE but FREE (the real app + the real UI through the debug port; no pod, no AI call, no
money). Tests the gallery / image viewer speed-ups of 2026-12-13 on the user's real
dist/outputs, READ-ONLY (only thumbnails may get built, which the app does anyway).

  1 the second /api/outputs scan reads nothing from disk (metadata served from memory)
  2 three refreshGallery() calls at the same instant send ONE /api/outputs request
  3 /api/outputs/details returns the full recipe of a picture OLDER than the newest 25
  4 opening the viewer on such a picture shows its Prompt in the Details pane, sends exactly
    ONE details request, and preloads the next and previous pictures (preview + full file)
  5 cache headers: immutable only when the URL carries ?v=
  6 a picture is found through the name index (no scan of the outputs tree)
  7 the startup thumbnail cleanup ran and logged its counts

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1213_f_gallery_live
"""
from __future__ import annotations

import asyncio
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import app_base, blog, raw_get  # noqa: E402

name = "batch1213_f_gallery_live"
LABEL = "batch1213_f"


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)
    harness["f"] = {}


async def teardown(harness: dict) -> None:
    await aflow.standard_teardown(harness, LABEL)


def _f(h: dict) -> dict:
    return h.setdefault("f", {})


def _items(harness: dict) -> list[dict]:
    r = harness["http_get"]("/api/outputs", timeout=60.0)
    return r if isinstance(r, list) else []


async def _eval(harness: dict, js: str, timeout_s: float = 30.0):
    return await asyncio.wait_for(harness["driver"].page.evaluate(js), timeout=timeout_s)


async def _check_scan_from_memory(harness: dict) -> dict:
    lw = harness["log_watcher"]
    start = len(lw.raw_lines)
    await asyncio.to_thread(_items, harness)
    await asyncio.to_thread(_items, harness)
    await asyncio.sleep(1.0)
    lines = [l for l in lw.raw_lines[start:] if "Dashboard requested outputs" in l]
    if len(lines) < 2:
        return {"ok": False, "evidence": f"expected 2 scan log lines, found {len(lines)}"}
    m = re.search(r"(\d+) file\(s\).*metadata: (\d+) from memory, (?:\d+ from the saved cache, )?(\d+) read from disk", lines[-1])
    if not m:
        return {"ok": False, "evidence": f"the scan line has no memory/disk counts: {lines[-1][-200:]}"}
    files, mem, disk = (int(x) for x in m.groups())
    if disk != 0:
        return {"ok": False, "evidence": f"2nd scan still read {disk} file(s) from disk (memory: {mem}) — {lines[-1][-200:]}"}
    return {"ok": True, "evidence": f"2nd scan: {files} files, {mem} from memory, 0 read from disk"}


async def _check_one_refresh(harness: dict) -> dict:
    lw = harness["log_watcher"]
    start = len(lw.raw_lines)
    await _eval(harness, "async () => { await Promise.all([refreshGallery(), refreshGallery(), refreshGallery()]); return true; }", 60.0)
    await asyncio.sleep(1.5)
    n = sum(1 for l in lw.raw_lines[start:] if "Dashboard requested outputs" in l)
    if n != 1:
        return {"ok": False, "evidence": f"3 simultaneous refreshGallery() calls sent {n} /api/outputs request(s) (expected exactly 1)"}
    return {"ok": True, "evidence": "3 simultaneous refreshGallery() calls -> 1 'Dashboard requested outputs' log line"}


async def _check_details_old_picture(harness: dict) -> dict:
    items = await asyncio.to_thread(_items, harness)
    cands = [(i, it) for i, it in enumerate(items) if i >= 26 and str(it.get("name", "")).lower().endswith(".png")]
    if not cands:
        return {"ok": False, "evidence": f"no PNG beyond position 25 in the gallery ({len(items)} items) — cannot test an old picture"}
    tried = []
    for i, it in cands[:12]:
        nm, date = it["name"], it.get("date") or ""
        from urllib.parse import quote
        row = await asyncio.to_thread(harness["http_get"], f"/api/outputs/details?name={quote(nm)}&date={quote(date)}", 30.0)
        tried.append(nm)
        s = (row or {}).get("summary") or {}
        if s.get("positive"):
            row2 = await asyncio.to_thread(harness["http_get"], f"/api/outputs/details?name={quote(nm)}", 30.0)
            if not (row2 or {}).get("summary", {}).get("positive"):
                return {"ok": False, "evidence": f"lookup by name only (no date) failed for {nm}"}
            if "graph" not in row:
                return {"ok": False, "evidence": f"the row for {nm} has a prompt but no graph"}
            _f(harness)["old_name"] = nm
            _f(harness)["old_index"] = i
            return {"ok": True, "evidence": f"position {i + 1} of {len(items)} ({nm}): details row has prompt ({str(s['positive'])[:50]!r}), graph, and works with and without the date"}
    return {"ok": False, "evidence": f"none of {len(tried)} PNGs older than the newest 25 returned a prompt: {tried[:4]}"}


async def _check_viewer(harness: dict) -> dict:
    try:
        return await _check_viewer_inner(harness)
    finally:
        if not _f(harness).get("viewer_shot"):
            try:
                shot = await harness["driver"].screenshot("batch1213_f_viewer_details")
                blog(LABEL, f"viewer + Details pane screenshot saved: {shot}")
            except Exception as exc:  # noqa: BLE001
                blog(LABEL, f"viewer screenshot failed (non-fatal): {exc}")
        try:
            await _eval(harness, "() => { if (typeof closeViewer === 'function') closeViewer(); return true; }", 10.0)
        except Exception:  # noqa: BLE001
            pass


async def _check_viewer_inner(harness: dict) -> dict:
    nm = _f(harness).get("old_name")
    if not nm:
        return {"ok": False, "evidence": "no old picture found by the previous check — cannot open the viewer on one"}
    js_open = """async (nm) => {
        await refreshGallery();
        const list = viewerList();
        const i = list.findIndex((x) => x.name === nm);
        if (i < 0) return {err: 'picture not in the gallery list'};
        window.__b1213 = {t0: performance.now(), name: nm, index: i};
        openViewer(i);
        if (!viewerDetailsOpen) viewerToggleDetails();
        const n = list.length;
        return {index: i, total: n,
                next: list[i + 1] ? {url: list[i + 1].url, name: list[i + 1].name} : null,
                prev: list[i - 1] ? {url: list[i - 1].url, name: list[i - 1].name} : null};
    }"""
    before = await _eval(harness, "() => performance.getEntriesByType('resource').filter(e => e.name.includes('/api/outputs/details')).length")
    info = await _eval(harness, f"({js_open})({nm!r})", 60.0)
    if info.get("err"):
        return {"ok": False, "evidence": info["err"]}
    # Details pane shows a Prompt row
    t_end = time.time() + 15.0
    text = ""
    while time.time() < t_end:
        text = await _eval(harness, "() => (document.getElementById('viewer-details-body') || {}).innerText || ''")
        if "prompt" in text.lower() and "No recipe metadata" not in text:
            break
        await asyncio.sleep(0.4)
    else:
        return {"ok": False, "evidence": f"after 15 s the Details pane still has no Prompt row. Full pane text: {text!r}"}
    await asyncio.sleep(2.0)
    after = await _eval(harness, "() => performance.getEntriesByType('resource').filter(e => e.name.includes('/api/outputs/details')).length")
    sent = after - before
    if sent != 1:
        return {"ok": False, "evidence": f"opening the viewer sent {sent} details request(s) for the picture (expected exactly 1)"}
    # neighbours preloaded (preview 1280 + full file), within 20 s
    want = [x for x in (info.get("next"), info.get("prev")) if x]
    t_end = time.time() + 20.0
    missing: list[str] = []
    while time.time() < t_end:
        names = await _eval(harness, "() => performance.getEntriesByType('resource').map(e => e.name)")
        missing = []
        for w in want:
            if not any(w["url"] in n and "v=" in n for n in names):
                missing.append(f"full file of {w['name']}")
            if not any(("size=1280" in n and w["name"].replace(' ', '%20') in n) or ("size=1280" in n and w["name"] in n) for n in names):
                missing.append(f"1280 preview of {w['name']}")
        if not missing:
            break
        await asyncio.sleep(0.5)
    if missing:
        return {"ok": False, "evidence": f"neighbour preload incomplete after 20 s: {missing}"}
    js_vis = """() => {
        const ov = document.getElementById('viewer-overlay');
        const dp = document.getElementById('viewer-details-pane');
        if (!ov || !dp) return false;
        const ovR = ov.getBoundingClientRect();
        const dpR = dp.getBoundingClientRect();
        return !ov.hidden && ovR.width > 0 && !dp.hidden && dpR.width > 0;
    }"""
    t_vis = time.time() + 5.0
    while time.time() < t_vis:
        if await _eval(harness, js_vis):
            break
        await asyncio.sleep(0.2)
    try:
        shot = await harness["driver"].screenshot("batch1213_f_viewer_details")
        blog(LABEL, f"viewer + Details pane screenshot saved (viewer visibly open): {shot}")
        _f(harness)["viewer_shot"] = shot
    except Exception as exc:  # noqa: BLE001
        blog(LABEL, f"viewer screenshot failed (non-fatal): {exc}")
    return {"ok": True, "evidence": f"picture {info['index'] + 1} of {info['total']}: Details pane showed the Prompt, exactly 1 details request, neighbours preloaded ({len(want)} of them: preview + full file)"}


async def _check_cache_headers(harness: dict) -> dict:
    items = await asyncio.to_thread(_items, harness)
    pic = next((it for it in items if str(it.get("name", "")).lower().endswith(".png")), None)
    if not pic:
        return {"ok": False, "evidence": "no PNG in the gallery to test headers on"}
    from urllib.parse import quote
    base = app_base(harness)
    nm, date = pic["name"], pic.get("date") or ""
    mt = pic.get("mtime") or 1
    out = {}
    for label, path in {
        "thumb with v": f"/api/outputs/thumb?date={quote(date)}&name={quote(nm)}&size=1280&v={mt}",
        "thumb without v": f"/api/outputs/thumb?date={quote(date)}&name={quote(nm)}&size=1280",
        "file with v": f"{pic['url']}?v={mt}",
        "file without v": f"{pic['url']}",
    }.items():
        status, hdr, _body = await asyncio.to_thread(raw_get, base, path, 60.0)
        out[label] = (status, hdr.get("cache-control", ""))
    probs = []
    for lab in ("thumb with v", "file with v"):
        if out[lab][0] != 200 or "immutable" not in out[lab][1] or "31536000" not in out[lab][1]:
            probs.append(f"{lab}: {out[lab]}")
    for lab in ("thumb without v", "file without v"):
        if "immutable" in out[lab][1]:
            probs.append(f"{lab} wrongly immutable: {out[lab]}")
    if probs:
        return {"ok": False, "evidence": " | ".join(probs)}
    return {"ok": True, "evidence": f"immutable one-year cache only with ?v=: {out}"}


async def _check_index_lookup(harness: dict) -> dict:
    items = await asyncio.to_thread(_items, harness)  # fills the name index
    if not items:
        return {"ok": False, "evidence": "gallery is empty"}
    lw = harness["log_watcher"]
    start = len(lw.raw_lines)
    from urllib.parse import quote
    for it in items[:3]:
        r = await asyncio.to_thread(harness["http_get"], f"/api/outputs/one?name={quote(it['name'])}", 30.0)
        if not r or r.get("name") != it["name"]:
            return {"ok": False, "evidence": f"/api/outputs/one did not return {it['name']}: {str(r)[:120]}"}
    scans = [l for l in lw.raw_lines[start:] if "was not in the name index" in l]
    if scans:
        return {"ok": False, "evidence": f"the outputs tree was scanned for a known picture: {scans[0][-160:]}"}
    return {"ok": True, "evidence": "3 pictures resolved through the in-memory name index (no scan line logged)"}


async def _check_cleanup_logged(harness: dict) -> dict:
    lw = harness["log_watcher"]
    end = time.time() + 30.0
    while time.time() < end:
        for l in lw.raw_lines:
            if "[Gallery] Thumbnail cleanup:" in l:
                return {"ok": True, "evidence": l.strip()[-200:]}
            if "[Gallery] Thumbnail cleanup skipped" in l:
                return {"ok": False, "evidence": l.strip()[-200:]}
        await asyncio.sleep(1.0)
    return {"ok": False, "evidence": "no '[Gallery] Thumbnail cleanup:' line in the log within 30 s of the check starting"}


checks = [
    {"name": "A: the 2nd /api/outputs scan reads no file from disk (memory cache)", "fn": _check_scan_from_memory},
    {"name": "A: simultaneous gallery refreshes send ONE /api/outputs request", "fn": _check_one_refresh},
    {"name": "A: details row for a picture older than the newest 25 (by name+date and by name)", "fn": _check_details_old_picture},
    {"name": "A: viewer on an old picture shows its Prompt, 1 details request, neighbours preloaded", "fn": _check_viewer},
    {"name": "A: Cache-Control immutable only when the URL carries ?v=", "fn": _check_cache_headers},
    {"name": "A: /api/outputs/one resolves via the name index (no tree scan)", "fn": _check_index_lookup},
    {"name": "A: startup thumbnail cleanup ran and logged its counts", "fn": _check_cleanup_logged},
]

"""CASES: batch1217_b_gallery_startup_live

LIVE but FREE (real app, no pod, no AI call, no money).
Tests the 2026-12-17 gallery startup fix (saved metadata cache + startup warm-up):

  1 the "[Gallery] Startup warm-up" line appears within 60 s of app start
  2 after it, GET /api/outputs?caller=harness answers in under 2 s and its log line shows 0 read from disk
  3 dist\\gallery_meta_cache.json exists and parses

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1217_b_gallery_startup_live
"""
from __future__ import annotations

import asyncio
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import app_base, raw_get  # noqa: E402

name = "batch1217_b_gallery_startup_live"
LABEL = "batch1217_b"
_ROOT = Path(__file__).resolve().parents[3]


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)


async def teardown(harness: dict) -> None:
    await aflow.standard_teardown(harness, LABEL)


def _all_lines(harness: dict) -> list[str]:
    lines = list(harness["log_watcher"].raw_lines)
    try:
        log = _ROOT / "dist" / "dashboard.log"
        lines += log.read_text(encoding="utf-8", errors="replace").splitlines()[-3000:]
    except OSError:
        pass
    return lines


async def _check_warmup_line(harness: dict) -> dict:
    end = time.time() + 60
    while time.time() < end:
        hits = [l for l in _all_lines(harness) if "[Gallery] Startup warm-up:" in l]
        if hits:
            return {"ok": True, "evidence": hits[-1][-240:]}
        await asyncio.sleep(1.0)
    return {"ok": False, "evidence": "no '[Gallery] Startup warm-up' line within 60 s"}


async def _check_fast_request(harness: dict) -> dict:
    lw = harness["log_watcher"]
    start = len(lw.raw_lines)
    t0 = time.perf_counter()
    await asyncio.to_thread(raw_get, app_base(harness), "/api/outputs?caller=harness")
    secs = time.perf_counter() - t0
    await asyncio.sleep(1.0)
    lines = [l for l in lw.raw_lines[start:] if "Dashboard requested outputs" in l and "asked by harness" in l]
    if not lines:
        return {"ok": False, "evidence": f"responded in {secs:.2f} s but no 'asked by harness' scan line was logged"}
    m = re.search(r"(\d+) read from disk", lines[-1])
    disk = int(m.group(1)) if m else -1
    if secs >= 2.0 or disk != 0:
        return {"ok": False, "evidence": f"expected under 2 s and 0 read from disk; found {secs:.2f} s and {disk}: {lines[-1][-220:]}"}
    return {"ok": True, "evidence": f"{secs:.2f} s, 0 read from disk: {lines[-1][-200:]}"}


async def _check_cache_file(harness: dict) -> dict:
    f = _ROOT / "dist" / "gallery_meta_cache.json"
    if not f.is_file():
        return {"ok": False, "evidence": f"{f} does not exist"}
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        n = len(data.get("entries") or {})
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "evidence": f"{f} does not parse: {exc}"}
    return {"ok": n > 0, "evidence": f"{f.name} parses, {n} entries, {f.stat().st_size // 1024} KB"}


checks = [
    {"name": "startup warm-up line within 60 s", "fn": _check_warmup_line},
    {"name": "/api/outputs under 2 s with 0 read from disk", "fn": _check_fast_request},
    {"name": "gallery_meta_cache.json exists and parses", "fn": _check_cache_file},
]

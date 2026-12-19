"""CASES: batch1219_h_keep_warm_paid

PAID live test (RunPod) for keep-warm, split out of batch1219_f (harness finding 2026-12-19:
five paid runs in one case overran the harness's 900 s per-case cap, which cut run 5 off after
9 s and its cleanup parked the warm pod):
  1 Keep-warm on (3 min, this case only): a run finishes and the pod enters the warm window
    (the pod stays running, the pill shows the countdown).
  2 The next run REUSES the warm pod: "Reusing Keep-Warm pod" logged, no fresh boot, and it
    is faster than run 1 of this case.
  3 Terminate all parked pods leaves 0 pods on the RunPod account.

Teardown ALWAYS terminates every running and parked pod and restores the user's settings.
Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1219_h_keep_warm_paid
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from cases import batch1219_f_parking_speed_paid as F  # noqa: E402
from helpers.b1213 import app_base  # noqa: E402

name = "batch1219_h_keep_warm_paid"
retry_once_on_inconclusive = False


async def setup(harness: dict) -> None:
    await F.setup(harness)


async def teardown(harness: dict) -> None:
    await F.teardown(harness)


async def check_run_leaves_pod_warm(harness: dict) -> dict:
    return await F.check_run4_leaves_pod_warm(harness)


async def check_next_run_reuses_warm_pod(harness: dict) -> dict:
    base = app_base(harness)
    try:
        run = await F._one_run(harness, "run5")
    finally:
        await asyncio.to_thread(F._req, base, "/api/pods/parked/settings", "POST", {"keep_warm_enabled": False})
    first = next((r for r in harness.get("runs", []) if r["tag"] == "run4"), {"secs": 0, "image": ""})
    ok = (bool(run["image"]) and run["image"] != first["image"] and run["warm_reuse"] and not run["fresh_boot"]
          and not run["resumed"] and run["secs"] < first["secs"])
    return {"ok": ok, "evidence": f"reuse run={json.dumps(run)}; first run of this case={first['secs']} s; "
                                  f"saved {round(first['secs'] - run['secs'], 1)} s by reusing the warm pod"}


checks = [
    {"name": "keep-warm run leaves the pod warm", "fn": check_run_leaves_pod_warm},
    {"name": "next run reuses the warm pod", "fn": check_next_run_reuses_warm_pod},
    {"name": "terminate all parked leaves 0 pods on RunPod", "fn": F.check_terminate_all_clean},
]

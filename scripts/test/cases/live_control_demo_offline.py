"""CASE: live_control_demo_offline - OFFLINE demo that proves the harness live-control tooling ($0, no app, no pod).

Checks: a quick one, a slow one (polls every 0.5 s so control.json is read inside the wait), one to skip via
control.json, one that shows the code that was loaded (edit MARK while the run is going, send {"cmd":"reload"}),
and one that fails on purpose only when CRD_DEMO_FAIL=1 (proves the ATTENTION line).
Run:  .\\venv\\Scripts\\python.exe -u scripts\\test\\run.py live_control_demo_offline
"""
from __future__ import annotations

import asyncio
import os

name = "live_control_demo_offline"
needs_app = False
MARK = "v1"


async def setup(harness: dict) -> None:
    pass


async def teardown(harness: dict) -> None:
    pass


async def check_quick(harness: dict) -> dict:
    await asyncio.sleep(0.5)
    return {"ok": True, "evidence": "quick check done"}


async def check_slow(harness: dict) -> dict:
    for _ in range(int(os.getenv("CRD_DEMO_SLOW_S", "30")) * 2):
        await asyncio.sleep(0.5)
    return {"ok": True, "evidence": "slow check done"}


async def check_skip_me(harness: dict) -> dict:
    return {"ok": False, "evidence": "this check should have been skipped via control.json"}


async def check_shows_code_version(harness: dict) -> dict:
    return {"ok": True, "evidence": f"code version {MARK}"}


async def check_fails_on_purpose(harness: dict) -> dict:
    if os.getenv("CRD_DEMO_FAIL") == "1":
        return {"ok": False, "evidence": "failing on purpose (CRD_DEMO_FAIL=1) to prove the ATTENTION line"}
    return {"ok": True, "evidence": "not failing (CRD_DEMO_FAIL not set)"}


checks = [
    {"name": "demo quick", "fn": check_quick},
    {"name": "demo slow", "fn": check_slow},
    {"name": "demo skip me", "fn": check_skip_me},
    {"name": "demo shows code version", "fn": check_shows_code_version},
    {"name": "demo fails on purpose", "fn": check_fails_on_purpose},
]

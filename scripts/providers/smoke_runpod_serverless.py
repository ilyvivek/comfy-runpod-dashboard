#!/usr/bin/env python3
"""Smoke test for the RunPod Serverless provider (run AFTER the endpoint exists).

Usage:  .\\venv\\Scripts\\python.exe scripts\\providers\\smoke_runpod_serverless.py <endpoint_id>

deploy -> wait for /ping 200 -> GET /system_stats and /__status/progress.json -> print timings
-> terminate (always, in finally) -> confirm workers scaled to 0.
This STARTS A PAID GPU WORKER. Only run when the user asked for it.
"""
import asyncio
import os
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import httpx  # noqa: E402

from backend.providers.base import DeployRequest  # noqa: E402
from backend.providers import runpod_serverless as rs  # noqa: E402


async def main(eid: str) -> int:
    prov = rs.RunPodServerlessProvider()
    rs.save_endpoint_id(eid)
    t0 = time.time()
    res = None
    rc = 1
    try:
        async def on_boot(stage, label, status):
            print(f"[{time.time()-t0:6.1f}s] boot stage {stage}: {label} ({status})", flush=True)
        print(f"Deploying on endpoint {eid} ...", flush=True)
        res = await prov.deploy(DeployRequest(bootstrap="", models=[], custom_nodes=[], on_boot=on_boot))
        print(f"READY after {time.time()-t0:.1f} s - {res.gpu_label}, ~${res.cost_per_hr:.2f}/hr", flush=True)
        async with httpx.AsyncClient(timeout=60, headers=res.headers) as c:
            r = await c.get(res.comfy_url + "/system_stats")
            print("GET /system_stats ->", r.status_code, r.text[:300])
            r2 = await c.get(res.status_url + "/progress.json")
            print("GET /__status/progress.json ->", r2.status_code, r2.text[:300])
            rc = 0 if r.status_code == 200 and r2.status_code == 200 else 1
    except Exception as exc:
        print("SMOKE TEST FAILED:", repr(exc))
    finally:
        print("Terminating (workers.max=0) ...", flush=True)
        ok = await prov.terminate(eid, "smoke test finished")
        print("terminate ->", ok)
        for _ in range(30):
            ep = await rs.get_endpoint(eid)
            w = (ep or {}).get("workers") or {}
            r = await rs._api("GET", f"/serverless/{eid}/workers")
            n = len((r.json() or {}).get("workers") or []) if r.status_code == 200 else -1
            print(f"endpoint workers.max={w.get('max')}, live workers listed={n}", flush=True)
            if w.get("max") == 0 and n == 0:
                print("CONFIRMED: scaled to 0.")
                break
            await asyncio.sleep(10)
        else:
            print("WARNING: a worker may still be shutting down - check the RunPod console.")
            rc = 1
    print(f"Total {time.time()-t0:.1f} s")
    return rc


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(asyncio.run(main(sys.argv[1])))

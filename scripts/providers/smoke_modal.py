"""Live smoke test for the Modal provider (REAL MONEY, a few cents per run).

Builds the real bootstrap for the app's default image stack, deploys one Modal
session, waits for the status helper and ComfyUI, prints timings as one JSON
line, then ALWAYS terminates (finally) and confirms nothing is left.

Run from the project root:  .\\venv\\Scripts\\python.exe scripts/providers/smoke_modal.py
Run it twice: the second run measures the warm-volume boot (models already stored).
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import httpx  # noqa: E402

from backend.providers.base import DeployRequest  # noqa: E402
from backend.providers.modal_provider import ModalProvider  # noqa: E402

WAIT_COMFY_S = 1500.0   # test-harness patience only; never an app boot timeout


async def main() -> None:
    from backend.default_models import resolve
    from backend.image_builder import BAKED_CUSTOM_NODES
    from backend.runpod_manager import RunPodManager

    models, _ = resolve()
    mgr = RunPodManager()
    bootstrap = await mgr.generate_bootstrap_script(
        models, [], baked_manifest={"models": [], "custom_nodes": list(BAKED_CUSTOM_NODES)}, fast_boot=False,
    )
    env = {}
    for k in ("HF_TOKEN", "CIVITAI_API_KEY"):
        v = os.environ.get(k)
        if not v:
            try:
                for line in open(os.path.join("dist", ".env"), encoding="utf-8"):
                    if line.startswith(k + "="):
                        v = line.split("=", 1)[1].strip().strip('"').strip("'")
            except Exception:
                pass
        if v:
            env[k] = v

    prov = ModalProvider()
    ok, why = prov.configured()
    if not ok:
        raise SystemExit(why)
    t0 = time.time()
    res = {"gpu": "", "usd_per_hr": 0.0}
    timings: dict[str, float] = {}
    handle = ""
    try:
        async def on_boot(stage, label, status):
            timings["accepted_s"] = round(time.time() - t0, 1)
            print(f"[smoke] on_boot({stage}, {label!r}, {status})", flush=True)

        dep = await prov.deploy(DeployRequest(bootstrap=bootstrap, models=models, custom_nodes=[],
                                              min_vram_gb=16, env=env, on_boot=on_boot))
        handle = dep.handle
        timings["urls_published_s"] = round(time.time() - t0, 1)
        res.update(gpu=dep.gpu_label, usd_per_hr=round(dep.cost_per_hr, 3))
        print(f"[smoke] {dep.gpu_label}  comfy={dep.comfy_url}  helper={dep.status_url}", flush=True)
        last_stage = None
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as c:
            while time.time() - t0 < WAIT_COMFY_S:
                await asyncio.sleep(3)
                if "helper_up_s" not in timings:
                    try:
                        r = await c.get(dep.status_url + "/progress.json")
                        if r.status_code == 200:
                            timings["helper_up_s"] = round(time.time() - t0, 1)
                    except Exception:
                        pass
                else:
                    try:
                        p = (await c.get(dep.status_url + "/progress.json")).json()
                        st = p.get("stage")
                        if st != last_stage:
                            last_stage = st
                            print(f"[smoke] {time.time() - t0:6.1f}s stage: {st}", flush=True)
                        if st == "Models downloaded" and "models_downloaded_s" not in timings:
                            timings["models_downloaded_s"] = round(time.time() - t0, 1)
                    except Exception:
                        pass
                try:
                    r = await c.get(dep.comfy_url + "/system_stats")
                    if r.status_code == 200:
                        timings["comfy_up_s"] = round(time.time() - t0, 1)
                        break
                except Exception:
                    pass
            else:
                print("[smoke] ComfyUI did not come up in the test window", flush=True)
    finally:
        if handle:
            ok1 = await prov.terminate(handle, "smoke test finished")
            print(f"[smoke] terminate({handle}) -> {ok1}", flush=True)
        n = await prov.terminate_all("smoke test cleanup")
        await asyncio.sleep(3)
        left = await prov.status(handle) if handle else "gone"
        total = time.time() - t0
        res.update(timings=timings, total_s=round(total, 1), status_after=left, stop_all_stopped=n,
                   est_cost_usd=round(res["usd_per_hr"] * total / 3600, 3))
        print(json.dumps(res), flush=True)


if __name__ == "__main__":
    asyncio.run(main())

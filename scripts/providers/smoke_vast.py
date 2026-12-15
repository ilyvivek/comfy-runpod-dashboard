"""Live smoke test for the Vast.ai provider (costs a few cents, destroys everything).

Run:  .\\venv\\Scripts\\python.exe scripts\\providers\\smoke_vast.py
Deploys the cheapest 24 GB offer with NO models, waits for the helper + ComfyUI,
then ALWAYS destroys the instance and proves no crd- instance remains.
"""
import asyncio
import json
import logging
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

# Source runs read the root .env; the live keys may be in dist\.env. Fill gaps (values never printed).
for envp in (ROOT / ".env", ROOT / "dist" / ".env"):
    if envp.exists():
        for line in envp.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                k = k.strip()
                if k and not os.environ.get(k):
                    os.environ[k] = v.strip().strip('"').strip("'")

import httpx  # noqa: E402

from backend.providers.base import DeployRequest, ProviderUnavailable  # noqa: E402
from backend.providers.vast_provider import VastProvider  # noqa: E402
from backend.runpod_manager import RunPodManager  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
WAIT_COMFY_S = 20 * 60
SAVE_DIR = Path(r'C:/Users/epicv/AppData/Local/Temp/claude/s/092717475669/scratchpad')
MAX_COST_USD = 1.0


async def main() -> int:
    prov = VastProvider()
    prov.preferred_offer_ids = [63605524]  # the offer that started fast last time, if still listed
    ok, why = prov.configured()
    print("configured:", ok, why)
    if not ok:
        return 2
    mgr = RunPodManager()
    from backend.default_models import resolve
    models, _ = resolve()
    print("default models:", len(models))
    script = await mgr.generate_bootstrap_script(models, [])
    env = {}
    for k in ("HF_TOKEN", "CIVITAI_API_KEY"):
        if os.environ.get(k):
            env[k] = os.environ[k]
    print("bootstrap bytes:", len(script))
    t0 = time.time()
    timings: dict = {}
    res = None
    left = []
    try:
        res = await prov.deploy(DeployRequest(bootstrap=script, models=models, custom_nodes=[], min_vram_gb=24, container_disk_gb=60, env=env))
        timings["running_s"] = round(time.time() - t0, 1)
        print("RUNNING:", res.gpu_label, "$/hr", res.cost_per_hr, res.comfy_url, res.status_url)
        if res.cost_per_hr * (WAIT_COMFY_S / 3600) > MAX_COST_USD:
            print("warning: worst-case cost may exceed cap; the wait will be shortened")
        deadline = t0 + min(WAIT_COMFY_S, MAX_COST_USD / max(res.cost_per_hr, 0.01) * 3600)
        last_stage = None
        async with httpx.AsyncClient(timeout=8.0) as c:
            while time.time() < deadline:
                if "helper_s" not in timings and time.time() - t0 > timings["running_s"] + 200:
                    print("helper still down 200 s after running - stopping this test run early")
                    break
                if "helper_s" in timings:
                    try:
                        st = (await c.get(res.status_url + "/progress.json")).json().get("stage")
                        if st != last_stage:
                            last_stage = st
                            print(f"{time.time() - t0:7.1f}s stage: {st}", flush=True)
                            if st == "Models downloaded":
                                timings["models_s"] = round(time.time() - t0, 1)
                    except Exception:
                        pass
                if "helper_s" not in timings and "logs_midrun" not in timings and time.time() - t0 > timings["running_s"] + 100:
                    timings["logs_midrun"] = True
                    txt = await prov.fetch_logs(res.handle)
                    Path(SAVE_DIR / "vast_midrun.log").write_text(txt, encoding="utf-8", errors="replace")
                    print("MID-RUN CONTAINER LOG TAIL (helper still down):\n", txt[-3000:])
                if "helper_s" not in timings:
                    try:
                        r = await c.get(res.status_url + "/progress.json")
                        if r.status_code == 200:
                            timings["helper_s"] = round(time.time() - t0, 1)
                            print("HELPER UP at", timings["helper_s"])
                    except Exception:
                        pass
                try:
                    r = await c.get(res.comfy_url + "/system_stats")
                    if r.status_code == 200:
                        timings["comfy_s"] = round(time.time() - t0, 1)
                        print("COMFYUI UP at", timings["comfy_s"])
                        try:
                            r = await c.get(res.status_url + "/bootstraplog")
                            print("BOOTSTRAP LOG TAIL:\n" + "\n".join(l for l in r.text.splitlines() if "TIMING" in l or "WARNING" in l or "bootstrap]" in l)[-3500:])
                        except Exception as exc:
                            print("bootstraplog fetch failed:", exc)
                        break
                except Exception:
                    pass
                await asyncio.sleep(10)
            else:
                print("ComfyUI never answered; fetching boot log tail")
                for path in ("/bootstraplog", "/logs"):
                    try:
                        r = await c.get(res.status_url + path)
                        print(path, r.status_code, r.text[-2500:])
                        break
                    except Exception as exc:
                        print(path, "failed:", exc)
    except ProviderUnavailable as exc:
        print("DEPLOY FAILED (ProviderUnavailable):", exc)
        timings["deploy_failed"] = str(exc)[:200]
    finally:
        if res is not None:
            try:
                txt = await prov.fetch_logs(res.handle, 800)
                Path(SAVE_DIR / "vast_final.log").write_text(txt, encoding="utf-8", errors="replace")
                print("FINAL CONTAINER LOG TAIL:\n", txt[-3000:])
            except Exception as exc:
                print("final log fetch failed:", exc)
            print("terminate:", await prov.terminate(res.handle, "smoke test done"))
        print("terminate_all destroyed:", await prov.terminate_all("smoke test sweep"))
        left = await prov.list_own()
        print("crd- instances remaining:", len(left))
    total = round(time.time() - t0, 1)
    cost = round((res.cost_per_hr if res else 0) * total / 3600, 4)
    print(json.dumps({"timings": timings, "total_s": total, "gpu": res.gpu_label if res else None,
                      "usd_per_hr": res.cost_per_hr if res else None, "est_cost_usd": cost,
                      "remaining": len(left)}))
    return 0 if not left else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

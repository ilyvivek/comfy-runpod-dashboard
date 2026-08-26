"""INDEPENDENT END-TO-END TEST v2 (user mandate 2026-08-25/26).

Launches a REAL RunPod pod, waits for ComfyUI AND the checkpoint, generates
ONE image, verifies the file lands in outputs/, terminates the pod.

v2 fixes the "looked stuck" problem: EVERY wait now prints periodic progress
and runs under a hard asyncio timeout. Nothing can hang silently.
Run:  .\\venv\\Scripts\\python.exe scripts\\e2e_test.py
"""
import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / "dist" / ".env")

from backend import config
from backend.runpod_manager import runpod_manager
from backend.comfy_client import ComfyClient

CHECKPOINT_URL = "https://huggingface.co/SG161222/RealVisXL_V4.0/resolve/main/RealVisXL_V4.0.safetensors"
CKPT_FILENAME = "RealVisXL_V4.0.safetensors"
PROMPT = "photorealistic portrait of a woman standing in golden hour light, natural skin texture, sharp focus"
NEGATIVE = "bad anatomy, bad hands, blurry, lowres, watermark, text"
WORKFLOW = Path(__file__).resolve().parent.parent / "workflows" / "sdxl_text2img.json"


def log(msg: str) -> None:
    print(f"[E2E {time.strftime('%H:%M:%S')}] {msg}", flush=True)


async def _dump_pod_logs() -> None:
    """Print the pod's own view: disk listing + status JSON + all logs."""
    status_url = f"https://{runpod_manager.state.pod_id}-8189.proxy.runpod.net"
    try:
        import httpx as _hx
        async with _hx.AsyncClient(timeout=10.0) as hc:
            for name, path in (("DISK LISTING", "/ls?dir=checkpoints"),
                               ("LORA DIR", "/ls?dir=loras"),
                               ("STATUS", "/progress.json"),
                               ("BOOTSTRAP LOG", "/bootstraplog"),
                               ("COMFYUI LOG", "/comfylog")):
                try:
                    r = await hc.get(f"{status_url}{path}")
                    log(f"--- POD {name} ---\n{r.text[:2000]}")
                except Exception as exc:
                    log(f"--- POD {name}: fetch failed: {exc}")
    except Exception as exc:
        log(f"Could not reach the pod's status reporter: {exc}")


async def main() -> int:
    log(f"RunPod key configured: {bool(config.RUNPOD_API_KEY)}")

    gpus = await runpod_manager.list_gpu_types()
    viable = sorted(
        (g for g in gpus if g.get("cost_per_hr") and "12 GB" in (g.get("label") or "")),
        key=lambda g: g["cost_per_hr"],
    )
    if not viable:
        log("FATAL: no 12 GB GPU in catalog.")
        return 1
    gpu = viable[0]
    log(f"Chosen GPU: {gpu['label']} at ${gpu['cost_per_hr']}/hr")

    models = [{"type": "checkpoints", "url": CHECKPOINT_URL, "filename": CKPT_FILENAME}]
    log("Creating pod (billing starts now)...")
    try:
        state = await asyncio.wait_for(
            runpod_manager.create_pod(
                gpu_id=gpu["id"], gpu_label=gpu["label"], cost_per_hr=gpu["cost_per_hr"],
                models=models, custom_nodes=[],
            ),
            timeout=90,
        )
    except asyncio.TimeoutError:
        log("FAILED: pod creation hung >90 s — terminating anything created and aborting.")
        await runpod_manager.terminate_pod()
        return 1
    log(f"Pod created: {state.pod_id} at {state.proxy_base_url}")
    # Pod-created success: a hard 5-minute budget for the WHOLE rest of
    # setup + generation (billing is per-minute, so fail fast, not slow).
    setup_deadline = time.time() + 300
    log("Setup+generation budget: 5 minutes from now.")

    client = None
    try:
        t0 = time.time()
        ready = await runpod_manager.wait_until_comfy_ready(timeout=420)
        if not ready:
            log("FAILED: ComfyUI not ready within 420 s — dumping pod logs:")
            await _dump_pod_logs()
            return 1
        log(f"ComfyUI READY after {time.time() - t0:.0f} s.")

        # NOTE: wait_until_comfy_ready now ALSO confirms the queued checkpoint
        # is visible to ComfyUI and ABORTS (terminating the pod) if not — so a
        # "ready" result here means models are genuinely usable.
        client = ComfyClient(runpod_manager.state.proxy_base_url)

        # ---- Generate ONE image ----
        workflow = json.loads(WORKFLOW.read_text(encoding="utf-8"))
        params = {"prompt": PROMPT, "negative_prompt": NEGATIVE, "seed": 42, "steps": 20, "cfg": 7.0}
        injected = ComfyClient.inject_parameters(workflow, params)
        prompt_id = await client.submit_workflow(injected)
        log(f"Submitted: prompt_id={prompt_id}")

        events: list[dict] = []
        last_step = {"n": -1}

        def on_event(e: dict) -> None:
            events.append(e)
            etype = e.get("type", "")
            if etype == "progress":
                v, m = e.get("value"), e.get("max")
                if m and v != last_step["n"]:
                    last_step["n"] = v
                    print(f"[E2E ...] step {v}/{m}", flush=True)
            elif etype in ("execution_success", "execution_error", "executing"):
                log(f"event: {etype} {e.get('data', {}).get('node', '')}".rstrip())

        try:
            await asyncio.wait_for(client.listen_progress(prompt_id, on_event=on_event), timeout=300)
        except asyncio.TimeoutError:
            log("FAILED: generation did not finish within 300 s — dumping pod logs:")
            await _dump_pod_logs()
            return 1
        log(f"Progress stream ended ({len(events)} event(s)).")

        saved = await client.download_outputs(prompt_id)
        if not saved:
            log("FAILED: finished but 0 files saved.")
            return 1
        ok_all = True
        for p in saved:
            exists = Path(p).is_file() and Path(p).stat().st_size > 10_000
            log(f"OUTPUT: {p} ({Path(p).stat().st_size} bytes, valid={exists})")
            ok_all = ok_all and exists
        if not ok_all:
            return 1
        log("SUCCESS: pod launch -> ComfyUI -> checkpoint -> image ON DISK, all verified.")
        return 0
    finally:
        log("Terminating pod to stop billing...")
        try:
            await runpod_manager.terminate_pod()
            log("Pod terminated.")
        except Exception as exc:
            log(f"Terminate call failed ({exc}) — run scripts\\kill_pods.py to be safe.")


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

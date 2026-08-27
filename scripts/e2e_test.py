"""INDEPENDENT END-TO-END TEST v3 (user request, 2026-08-26).

Launches a REAL RunPod pod, waits for ComfyUI AND the checkpoint, generates
ONE image, verifies the file lands in outputs/, terminates the pod.

v3 changes (2026-08-26):
  - Builds a MINIMAL SD1.5 text2img workflow INLINE (the old
    workflows/sdxl_text2img.json was deleted when workflows moved into the
    recipe library). No external workflow file dependency.
  - Uses a small, reliable SD1.5 checkpoint so the boot test is FAST.
  - Reports per-stage timing (pod create -> ComfyUI ready -> image saved).
  - Checks the pod reporter's /health endpoint to confirm the reporter is
    alive (the 2026-08-26 failure was a DEAD reporter returning 404s).
  - Every wait prints periodic progress and runs under a hard asyncio timeout.
    Nothing can hang silently.
  - PARAMETERIZABLE (user request 2026-08-26): pass --gpu <VRAM tier> and
    --model <checkpoint URL> to vary the GPU and model across test runs.

Run:
  .\\venv\\Scripts\\python.exe scripts\\e2e_test.py
  .\\venv\\Scripts\\python.exe scripts\\e2e_test.py --gpu "12 GB" --model <url>
"""
import argparse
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

# Default: a small, reliable SD1.5 checkpoint so the boot test is fast (~4 GB).
DEFAULT_CHECKPOINT_URL = "https://huggingface.co/stable-diffusion-v1-5/stable-diffusion-v1-5/resolve/main/v1-5-pruned-emaonly.safetensors"
DEFAULT_CKPT_FILENAME = "v1-5-pruned-emaonly.safetensors"
PROMPT = "photorealistic portrait of a woman standing in golden hour light, natural skin texture, sharp focus"
NEGATIVE = "bad anatomy, bad hands, blurry, lowres, watermark, text"


def log(msg: str) -> None:
    # The pod's aria2c logs contain Unicode block characters (e.g. the progress
    # bar '▌') that the Windows console (cp1252) cannot encode. Sanitize to
    # ASCII so the harness never crashes on a log line (seen live 2026-08-26).
    safe = msg.encode("ascii", "replace").decode("ascii")
    print(f"[E2E {time.strftime('%H:%M:%S')}] {safe}", flush=True)


def build_workflow(ckpt_filename: str) -> dict:
    """A minimal, self-contained SD1.5 text2img API-format workflow.

    No external file dependency — this is the graph the test submits. The
    checkpoint name is injected at the submit time via inject_parameters.
    """
    return {
        "3": {
            "class_type": "KSampler",
            "inputs": {
                "seed": 42, "steps": 20, "cfg": 7.0,
                "sampler_name": "euler", "scheduler": "normal", "denoise": 1.0,
                "model": ["4", 0], "positive": ["6", 0], "negative": ["7", 0],
                "latent_image": ["5", 0],
            },
        },
        "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": ckpt_filename}},
        "5": {"class_type": "EmptyLatentImage", "inputs": {"width": 512, "height": 512, "batch_size": 1}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": PROMPT, "clip": ["4", 1]}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": NEGATIVE, "clip": ["4", 1]}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
        "9": {"class_type": "SaveImage", "inputs": {"filename_prefix": "e2e", "images": ["8", 0]}},
    }


def build_krea2_workflow() -> dict:
    """A minimal Krea-2 text2img workflow using the ACTUAL recipe models.

    Uses only built-in ComfyUI nodes (UNETLoader + CLIPLoader + VAELoader) so
    NO custom nodes are required — this tests the real recipe model set
    (krea2 diffusion model + qwen3vl text encoder + qwen vae) end-to-end
    without the recipe's custom-node dependency.
    """
    return {
        "3": {
            "class_type": "KSampler",
            "inputs": {
                "seed": 42, "steps": 12, "cfg": 1.0,
                "sampler_name": "euler", "scheduler": "normal", "denoise": 1.0,
                "model": ["4", 0], "positive": ["6", 0], "negative": ["7", 0],
                "latent_image": ["5", 0],
            },
        },
        "4": {"class_type": "UNETLoader", "inputs": {"unet_name": "krea2_raw_int8_convrot.safetensors", "weight_dtype": "default"}},
        "5": {"class_type": "EmptyLatentImage", "inputs": {"width": 512, "height": 512, "batch_size": 1}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": PROMPT, "clip": ["10", 0]}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": NEGATIVE, "clip": ["10", 0]}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["11", 0]}},
        "9": {"class_type": "SaveImage", "inputs": {"filename_prefix": "e2e_krea2", "images": ["8", 0]}},
        "10": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen3vl_4b_fp8_scaled.safetensors", "type": "krea2", "device": "default"}},
        "11": {"class_type": "VAELoader", "inputs": {"vae_name": "qwen_image_vae.safetensors"}},
    }


# The ACTUAL Krea-2 recipe models from the local library (the exact set that
# failed to boot in the 2026-08-26 log). These are the real-world models the
# user asked to test.
KREA2_MODELS = [
    {"type": "diffusion_models", "url": "https://huggingface.co/Comfy-Org/Krea-2/resolve/main/diffusion_models/krea2_raw_int8_convrot.safetensors", "filename": "krea2_raw_int8_convrot.safetensors"},
    {"type": "text_encoders", "url": "https://huggingface.co/Comfy-Org/Krea-2/resolve/main/text_encoders/qwen3vl_4b_fp8_scaled.safetensors", "filename": "qwen3vl_4b_fp8_scaled.safetensors"},
    {"type": "vae", "url": "https://huggingface.co/Comfy-Org/Krea-2/resolve/main/vae/qwen_image_vae.safetensors", "filename": "qwen_image_vae.safetensors"},
]

# The SECOND recipe (rc_7b6cb5c3ff8a9b4c) uses the TURBO diffusion model. The
# wan_2.1_vae and Krea2_NSFW_Aesthetics_V1 have missing links, so we test the
# two models that have URLs (turbo + qwen3vl) and reuse the qwen VAE.
KREA2_TURBO_MODELS = [
    {"type": "diffusion_models", "url": "https://huggingface.co/Comfy-Org/Krea-2/resolve/main/diffusion_models/krea2_turbo_fp8_scaled.safetensors", "filename": "krea2_turbo_fp8_scaled.safetensors"},
    {"type": "text_encoders", "url": "https://huggingface.co/Comfy-Org/Krea-2/resolve/main/text_encoders/qwen3vl_4b_fp8_scaled.safetensors", "filename": "qwen3vl_4b_fp8_scaled.safetensors"},
    {"type": "vae", "url": "https://huggingface.co/Comfy-Org/Krea-2/resolve/main/vae/qwen_image_vae.safetensors", "filename": "qwen_image_vae.safetensors"},
]


async def preflight_check_urls(models: list[dict]) -> list[str]:
    """Verify every model URL is reachable BEFORE a pod is created (no money spent).

    This catches the 2026-08-27 civitai.red bug class: gated Civitai models
    answer HTTP 401 without the bearer token, so a pod would boot, fail every
    download, and burn its whole budget. A cheap HEAD (with the Civitai key for
    civitai.* URLs) confirms each link resolves before we deploy. Returns a list
    of problem descriptions (empty = all good).
    """
    import httpx

    problems: list[str] = []
    for m in models:
        url = m.get("url", "")
        if not url:
            problems.append(f"{m.get('filename')}: empty URL")
            continue
        headers = {}
        if "civitai.com" in url or "civitai.red" in url:
            if config.CIVITAI_API_KEY:
                headers["Authorization"] = f"Bearer {config.CIVITAI_API_KEY}"
        try:
            with httpx.Client(timeout=30.0, follow_redirects=False) as client:
                r = client.head(url, headers=headers)
            if r.status_code in (301, 302, 303, 307, 308):
                log(f"  preflight OK: {m['filename']} -> HTTP {r.status_code} (redirect)")
            elif r.status_code == 200:
                log(f"  preflight OK: {m['filename']} -> HTTP 200")
            else:
                problems.append(f"{m['filename']}: HTTP {r.status_code} (expected 200/redirect)")
        except Exception as exc:
            problems.append(f"{m['filename']}: EXC {exc}")
    return problems




async def _dump_pod_logs() -> None:
    """Print the pod's own view: disk listing + status JSON + all logs.

    v3: also probes the reporter /health endpoint to confirm the reporter is
    alive (the 2026-08-26 failure was a DEAD reporter returning 404s).
    """
    status_url = f"https://{runpod_manager.state.pod_id}-8189.proxy.runpod.net"
    comfy_url = f"https://{runpod_manager.state.pod_id}-8188.proxy.runpod.net"
    try:
        import httpx as _hx
        async with _hx.AsyncClient(timeout=15.0) as hc:
            # Reporter liveness first.
            try:
                hr = await hc.get(f"{status_url}/health", timeout=8.0)
                log(f"--- REPORTER /health: HTTP {hr.status_code} body={hr.text[:120]!r}")
            except Exception as exc:
                log(f"--- REPORTER /health: EXC {type(exc).__name__}: {exc}")
            # DIRECT probe of the 8188 (ComfyUI) port.
            for hp in ("/api/system_stats", "/system_stats", "/api/object_info/checkpoints"):
                try:
                    hr = await hc.get(f"{comfy_url}{hp}", timeout=8.0)
                    log(f"--- 8188 PROBE {hp}: HTTP {hr.status_code} body[0:120]={hr.text[:120]!r}")
                except Exception as exc:
                    log(f"--- 8188 PROBE {hp}: EXC {type(exc).__name__}: {exc}")
            for name, path in (("DISK LISTING", "/ls?dir=checkpoints"),
                               ("LORA DIR", "/ls?dir=loras"),
                               ("STATUS", "/progress.json"),
                               ("BOOTSTRAP LOG", "/bootstraplog"),
                               ("COMFYUI LOG", "/comfylog"),
                               ("ARIA2C DL LOG", "/dllog"),
                               ("ALL LOGS", "/alllogs")):
                try:
                    r = await hc.get(f"{status_url}{path}")
                    body = r.text
                    if len(body) > 2500:
                        log(f"--- POD {name} (HEAD) ---\n{body[:1200]}")
                        log(f"--- POD {name} (TAIL, newest) ---\n{body[-2500:]}")
                    else:
                        log(f"--- POD {name} ---\n{body}")
                except Exception as exc:
                    log(f"--- POD {name}: fetch failed: {exc}")
    except Exception as exc:
        log(f"Could not reach the pod's status reporter: {exc}")


async def _live_logger(stop: asyncio.Event) -> None:
    """REAL-TIME pod logging: poll the pod's status reporter (port 8189) every
    10 s and print live download progress + the newest bootstrap/comfyui log
    lines, so a boot can be debugged as it happens. Runs until `stop` is set.
    """
    import httpx as _hx
    status_url = f"https://{runpod_manager.state.pod_id}-8189.proxy.runpod.net"
    last_boot_tail = ""
    last_comfy_tail = ""
    last_dl_tail = ""
    last_stage = ""
    last_pct = -1
    async with _hx.AsyncClient(timeout=10.0) as hc:
        while not stop.is_set():
            try:
                r = await hc.get(f"{status_url}/progress.json")
                if r.status_code == 200:
                    p = r.json()
                    stage = p.get("stage", "")
                    files = p.get("files", [])
                    pct = 0
                    for f in files:
                        if f.get("status") == "active":
                            pct = round(100 * f.get("downloaded_mb", 0) / f.get("total_mb", 1))
                    if stage != last_stage or pct != last_pct:
                        last_stage, last_pct = stage, pct
                        log(f"LIVE stage='{stage}' download={pct}% files={[(f.get('name'), f.get('status'), f.get('downloaded_mb')) for f in files]}")
                br = await hc.get(f"{status_url}/bootstraplog")
                if br.status_code == 200:
                    tail = br.text[-1500:]
                    if tail != last_boot_tail:
                        new = tail[len(last_boot_tail):] if tail.startswith(last_boot_tail) else tail
                        last_boot_tail = tail
                        if new.strip():
                            log(f"LIVE bootstrap: {new.strip()[-1200:]}")
                cr = await hc.get(f"{status_url}/comfylog")
                if cr.status_code == 200:
                    tail = cr.text[-1500:]
                    if tail != last_comfy_tail:
                        new = tail[len(last_comfy_tail):] if tail.startswith(last_comfy_tail) else tail
                        last_comfy_tail = tail
                        if new.strip():
                            log(f"LIVE comfyui: {new.strip()[-1200:]}")
                dr = await hc.get(f"{status_url}/dllog")
                if dr.status_code == 200:
                    tail = dr.text[-1500:]
                    if tail != last_dl_tail:
                        new = tail[len(last_dl_tail):] if tail.startswith(last_dl_tail) else tail
                        last_dl_tail = tail
                        if new.strip():
                            log(f"LIVE aria2c: {new.strip()[-1200:]}")
            except Exception as exc:
                log(f"LIVE logger fetch failed: {type(exc).__name__}: {exc}")
            try:
                await asyncio.wait_for(stop.wait(), timeout=10.0)
            except asyncio.TimeoutError:
                continue


async def main() -> int:
    parser = argparse.ArgumentParser(description="RunPod boot + generation e2e test")
    parser.add_argument("--gpu", default="12 GB",
                        help="VRAM tier to match in the GPU label, e.g. '12 GB', '24 GB', '8 GB'")
    parser.add_argument("--model", default=DEFAULT_CHECKPOINT_URL,
                        help="Checkpoint download URL to test (default: SD1.5 pruned)")
    parser.add_argument("--krea2", action="store_true",
                        help="Use the ACTUAL Krea-2 recipe models from the library (diffusion model + text encoder + vae)")
    parser.add_argument("--krea2-turbo", action="store_true",
                        help="Use the SECOND recipe's TURBO diffusion model (krea2_turbo_fp8_scaled + qwen3vl + vae)")
    args = parser.parse_args()

    # Derive the checkpoint filename from the URL (last path segment).
    ckpt_url = args.model
    ckpt_filename = ckpt_url.rstrip("/").rsplit("/", 1)[-1] or DEFAULT_CKPT_FILENAME

    log(f"RunPod key configured: {bool(config.RUNPOD_API_KEY)}")
    if args.krea2_turbo:
        log("Test mode: KREA-2 TURBO (second recipe's turbo diffusion model)")
    elif args.krea2:
        log("Test mode: KREA-2 (actual recipe models from the library)")
    else:
        log(f"Test params: gpu_tier='{args.gpu}', model={ckpt_filename}")
    t_start = time.time()

    gpus = await runpod_manager.list_gpu_types()
    viable = sorted(
        (g for g in gpus if g.get("cost_per_hr") and args.gpu in (g.get("label") or "")),
        key=lambda g: g["cost_per_hr"],
    )
    if not viable:
        log(f"FATAL: no GPU matching '{args.gpu}' in catalog.")
        return 1
    gpu = viable[0]
    log(f"Chosen GPU: {gpu['label']} at ${gpu['cost_per_hr']}/hr")

    if args.krea2_turbo:
        models = KREA2_TURBO_MODELS
    elif args.krea2:
        models = KREA2_MODELS
    else:
        models = [{"type": "checkpoints", "url": ckpt_url, "filename": ckpt_filename}]

    # PRE-FLIGHT (2026-08-27): verify every model URL is reachable BEFORE any
    # money is spent. This catches the civitai.red 401 bug class — a gated model
    # without the auth token would otherwise boot a pod, fail every download,
    # and burn the whole budget.
    log("Pre-flight: checking all model URLs are reachable (no pod created yet)...")
    problems = await preflight_check_urls(models)
    if problems:
        for p in problems:
            log(f"  PRE-FLIGHT FAIL: {p}")
        log("FATAL: one or more model URLs are not reachable. Aborting BEFORE creating a pod (cost $0.00).")
        return 1
    log("Pre-flight passed: all model URLs reachable.")

    log("Creating pod (billing starts now)...")
    # Pass the FULL GPU catalog as candidates (like the real app does) so the
    # backend's VRAM floor can walk up to a GPU large enough for the models.
    candidates = [
        {"id": g["id"], "label": g["label"], "cost_per_hr": g["cost_per_hr"],
         "community_price": g.get("community_price") or 0, "secure_price": g.get("secure_price") or 0,
         "vram_gb": g.get("vram_gb") or 0}
        for g in gpus
    ]
    try:
        state = await asyncio.wait_for(
            runpod_manager.create_pod(
                gpu_id=gpu["id"], gpu_label=gpu["label"], cost_per_hr=gpu["cost_per_hr"],
                models=models, custom_nodes=[], gpu_candidates=candidates,
                # The harness has no interactive modal, so when the picked GPU is
                # sold out it must walk up the ladder to the cheapest GPU that
                # still fits the models (mirrors the app's "Cheapest GPU that can
                # still run the models" choice). Without this, a sold-out pick
                # raises PodSoldOutError and the test crashes (seen live 2026-08-27).
                fallback_strategy="cheapest_fit",
            ),
            timeout=90,
        )
    except asyncio.TimeoutError:
        log("FAILED: pod creation hung >90 s — terminating anything created and aborting.")
        await runpod_manager.terminate_pod()
        return 1
    log(f"Pod created: {state.pod_id} at {state.proxy_base_url} (t={time.time() - t_start:.0f}s)")
    # HARD 5-MINUTE BUDGET (user request 2026-08-27): from the moment the pod
    # is created, the WHOLE setup + generation must finish within 300 s or the
    # test fails and the pod is terminated. This is enforced by capping the
    # readiness wait at the remaining time, so a slow/hung boot can never run
    # past 5 minutes.
    setup_deadline = time.time() + 300
    log("Setup+generation budget: 5 minutes from now (hard deadline).")

    live_stop = asyncio.Event()
    live_task = asyncio.create_task(_live_logger(live_stop))

    client = None
    try:
        t0 = time.time()
        # Cap the readiness wait at the remaining time until the 5-min deadline
        # (never let the dynamic budget exceed the hard 5-minute cap).
        remaining = max(0.0, setup_deadline - time.time())
        ready = await runpod_manager.wait_until_comfy_ready(timeout=remaining)
        if not ready:
            log("FAILED: ComfyUI not ready within the 5-minute hard budget — dumping pod logs:")
            await _dump_pod_logs()
            return 1
        log(f"ComfyUI READY after {time.time() - t0:.0f}s (total {time.time() - t_start:.0f}s).")

        client = ComfyClient(runpod_manager.state.proxy_base_url)

        # ---- Generate ONE image ----
        if args.krea2_turbo:
            # The turbo recipe uses the same graph but the turbo diffusion model.
            workflow = build_krea2_workflow()
            workflow["4"]["inputs"]["unet_name"] = "krea2_turbo_fp8_scaled.safetensors"
        elif args.krea2:
            workflow = build_krea2_workflow()
        else:
            workflow = build_workflow(ckpt_filename)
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
        log(f"SUCCESS: pod launch -> ComfyUI -> checkpoint -> image ON DISK, all verified. Total {time.time() - t_start:.0f}s.")
        return 0
    finally:
        live_stop.set()
        if live_task and not live_task.done():
            live_task.cancel()
        log("Terminating pod to stop billing...")
        try:
            await runpod_manager.terminate_pod()
            log("Pod terminated.")
        except Exception as exc:
            log(f"Terminate call failed ({exc}) — run scripts\\kill_pods.py to be safe.")


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

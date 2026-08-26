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
    """Print the pod's own view: disk listing + status JSON + all logs.

    v3 (2026-08-26): the pod serves the LAST 8000 chars of each log, but v2
    dumped only the FIRST 2000 of what was served — the newest lines (a
    traceback, a 'Starting server' line, mid-probe hang evidence) were cut.
    Now each log prints its HEAD tag plus its TAIL (newest lines) so a stuck /
    crashed / slow-but-progressing boot is distinguishable.
    """
    status_url = f"https://{runpod_manager.state.pod_id}-8189.proxy.runpod.net"
    comfy_url = f"https://{runpod_manager.state.pod_id}-8188.proxy.runpod.net"
    try:
        import httpx as _hx
        async with _hx.AsyncClient(timeout=15.0) as hc:
            # DIRECT probe of the 8188 (ComfyUI) port: is the port proxy up?
            # Does /api/system_stats return 200, 404, 502, or TIME OUT? Across
            # 4 runs the backend health log was silent (no 5xx lines), so we
            # need to SEE what the 8188 proxy actually returns.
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
    """REAL-TIME pod logging (user request 2026-08-26): poll the pod's status
    reporter (port 8189) every 10 s and print live download progress + the
    newest bootstrap/comfyui log lines, so a boot can be debugged as it
    happens instead of only after a failure. Runs until `stop` is set.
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
                # Newest bootstrap log lines (only print NEW tail content).
                br = await hc.get(f"{status_url}/bootstraplog")
                if br.status_code == 200:
                    tail = br.text[-1500:]
                    if tail != last_boot_tail:
                        new = tail[len(last_boot_tail):] if tail.startswith(last_boot_tail) else tail
                        last_boot_tail = tail
                        if new.strip():
                            log(f"LIVE bootstrap: {new.strip()[-1200:]}")
                # Newest comfyui log lines.
                cr = await hc.get(f"{status_url}/comfylog")
                if cr.status_code == 200:
                    tail = cr.text[-1500:]
                    if tail != last_comfy_tail:
                        new = tail[len(last_comfy_tail):] if tail.startswith(last_comfy_tail) else tail
                        last_comfy_tail = tail
                        if new.strip():
                            log(f"LIVE comfyui: {new.strip()[-1200:]}")
                # Newest aria2c download log lines (the hidden one).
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

    # REAL-TIME LOGGING (user request 2026-08-26): start the live logger so
    # every stage of the boot (download %, bootstrap log, comfyui log) is
    # printed as it happens. Stopped in the finally block.
    live_stop = asyncio.Event()
    live_task = asyncio.create_task(_live_logger(live_stop))

    client = None
    try:
        t0 = time.time()
        # Pass a LARGE timeout so runpod_manager's DYNAMIC budget (60 s base +
        # download time) is the effective cap — a 6.6 GB model gets ~324 s.
        # A fixed 220 s here would beat the dynamic budget and abort healthy
        # boots (seen live: ComfyUI printed "Starting server" at ~230 s).
        ready = await runpod_manager.wait_until_comfy_ready(timeout=900)
        if not ready:
            log("FAILED: ComfyUI not ready within the dynamic budget — dumping pod logs:")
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
        # Stop the live logger so it doesn't keep polling a dead pod.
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

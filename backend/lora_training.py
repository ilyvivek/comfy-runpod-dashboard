"""LoRA training (Stage 3 of the reference-image plan) — train a person LoRA
from the user's photos on a dedicated pod.

USER-TRIGGERED ONLY (user mandate): training is a LONG paid GPU session. The
ONLY way a training starts is the user clicking "Start training" in the Train
a Person window (POST /api/training/start). The AI can NEVER start one, and
the app never starts one on its own.

How it works (all identifiers VERIFIED live 2026-10-02, read-only probes):
- Trainer: ostris/ai-toolkit (https://github.com/ostris/ai-toolkit) — its own
  model registry (toolkit/models/registry.py) lists arch "krea2" ->
  krea/Krea-2-Turbo, so the app's gold-standard Krea-2 model CAN be trained.
- Config: built from the toolkit's own example config
  (config/examples/train_lora_qwen_image_24gb.yaml — the same DiT family),
  with arch "krea2", quantize + quantize_te (fits a 24 GB card), adamw8bit,
  flowmatch, gradient checkpointing, low_vram.
- The training pod is the app's ONE session pod (runpod_manager.create_pod
  with a custom bootstrap), so the $0-idle guarantee, the exit failsafe, and
  the idle watchdog all own it exactly like a generation pod. The idle
  watchdog never kills an ACTIVE training (see runpod_manager).
- Photos reach the pod through ComfyUI's /upload/image (the same endpoint the
  img2img reference uses); the training command copies them from
  /ComfyUI/input into the dataset folder with auto-generated captions.
- The finished LoRA is copied to /ComfyUI/output by the training command,
  downloaded through ComfyUI's /view, re-hosted (HuggingFace / Zenodo / R2 —
  the same providers the stall popup uses) so it gets a real download URL,
  and registered in the recipe library as type 'loras'. The pod is then
  terminated — billing stops.

All log messages are prefixed [LoRATrain] and written in plain English.
"""
from __future__ import annotations

import asyncio
import logging
import shlex
import time
from typing import Any

import httpx

logger = logging.getLogger("LoRATrain")

# ---- VERIFIED identifiers (see the module docstring) ----
AITOOLKIT_REPO = "https://github.com/ostris/ai-toolkit"
KREA2_ARCH = "krea2"
KREA2_HF_PATH = "krea/Krea-2-Turbo"

# The training pod needs room for the HF model cache (~25 GB for Krea-2-Turbo +
# its text encoder + VAE at the toolkit's quantized load), the dataset, and the
# toolkit's own checkout. 60 GB is comfortable; the user pays for disk only
# while the pod runs.
TRAINING_DISK_GB = 60

# The 12B Krea-2 trainer (quantized) needs at least 24 GB of VRAM. Training
# passes NO models to create_pod, so it declares this floor explicitly — the
# pod then auto-picks the cheapest reliable >= 24 GB card on the normal ladder,
# exactly like a generation (user request 2026-11-26).
TRAINING_MIN_VRAM_GB = 24

# Poll cadence for the pod-side training status.
_POLL_SECONDS = 20.0

_state: dict[str, Any] = {
    "status": "idle",  # idle|launching|uploading|training|downloading|done|failed|cancelled
    "name": "",
    "trigger_word": "",
    "steps": 0,
    "photo_count": 0,
    "pod_id": "",
    "started_ts": 0.0,
    "finished_ts": 0.0,
    "error": "",
    "lora_filename": "",
    "lora_url": "",
    "log_tail": "",
    "last_progress_line": "",
    "gpu_label": "",     # the GPU the ladder actually chose (for the homepage pod panel)
    "cost_per_hr": 0.0,
}


def is_training_active() -> bool:
    """True while a training run owns the pod (launching -> downloading)."""
    return _state["status"] in ("launching", "uploading", "training", "downloading")


def get_status() -> dict[str, Any]:
    return dict(_state)


def _set_status(status: str, **extra: Any) -> None:
    _state["status"] = status
    for k, v in extra.items():
        _state[k] = v
    logger.info("[LoRATrain] Status -> %s %s", status, " ".join(f"{k}={v}" for k, v in extra.items()) if extra else "")


def build_training_config(
    name: str,
    trigger_word: str,
    steps: int,
    caption: str,
) -> str:
    """The ai-toolkit YAML config for a Krea-2-Turbo person LoRA.

    Built from the toolkit's OWN example config (train_lora_qwen_image_24gb.yaml)
    with the VERIFIED arch "krea2". Sampling is disabled (every sample costs
    pod minutes; the user tests the LoRA in the app after training).
    """
    steps = max(100, min(int(steps or 2000), 10000))
    trig = str(trigger_word or "").strip()
    cap = str(caption or "").strip() or trig
    # The dataset captions are written by the training command; this default
    # caption applies when a photo has no caption file.
    yaml = f"""---
job: extension
config:
  name: "{name}"
  process:
    - type: 'sd_trainer'
      training_folder: "output"
      device: cuda:0
      trigger_word: "{trig}"
      network:
        type: "lora"
        linear: 16
        linear_alpha: 16
      save:
        dtype: float16
        save_every: 500
        max_step_saves_to_keep: 1
      datasets:
        - folder_path: "/tmp/train_dataset"
          caption_ext: "txt"
          default_caption: "{cap}"
          caption_dropout_rate: 0.05
          shuffle_tokens: false
          cache_latents_to_disk: true
          resolution: [ 512, 768, 1024 ]
      train:
        batch_size: 1
        cache_text_embeddings: true
        steps: {steps}
        gradient_accumulation: 1
        train_unet: true
        train_text_encoder: false
        gradient_checkpointing: true
        noise_scheduler: "flowmatch"
        optimizer: "adamw8bit"
        lr: 1e-4
        disable_sampling: true
        dtype: bf16
      model:
        name_or_path: "{KREA2_HF_PATH}"
        arch: "{KREA2_ARCH}"
        quantize: true
        quantize_te: true
        low_vram: true
meta:
  name: "[name]"
  version: '1.0'
"""
    return yaml


def build_train_command(uploaded_names: list[str], lora_name: str, caption: str) -> str:
    """The pod-side shell command: copy the uploaded photos into the dataset
    folder with captions, run the trainer, copy the finished LoRA into
    /ComfyUI/output so the dashboard can download it via /view."""
    cap = str(caption or "").strip()
    parts = [
        "mkdir -p /tmp/train_dataset",
    ]
    for i, uname in enumerate(uploaded_names, start=1):
        # The uploaded names are ComfyUI's own sanitized names (returned by
        # /upload/image); quote everything — never trust a filename raw.
        base = f"photo_{i:03d}"
        ext = ".png"
        low = str(uname).lower()
        for e in (".jpeg", ".jpg", ".webp", ".bmp", ".png"):
            if low.endswith(e):
                ext = e
                break
        parts.append(f'cp {shlex.quote(f"/ComfyUI/input/{uname}")} {shlex.quote(f"/tmp/train_dataset/{base}{ext}")}')
        parts.append(f'printf \'%s\\n\' {shlex.quote(cap)} > {shlex.quote(f"/tmp/train_dataset/{base}.txt")}')
    parts.append("cd /ai-toolkit")
    parts.append("python run.py /tmp/train_config.yaml")
    parts.append(
        f"cp output/{shlex.quote(lora_name)}/*.safetensors {shlex.quote(f'/ComfyUI/output/{lora_name}.safetensors')}"
        f" || cp output/**/{shlex.quote(lora_name)}*.safetensors {shlex.quote(f'/ComfyUI/output/{lora_name}.safetensors')}"
    )
    return " && ".join(parts)


def build_training_bootstrap() -> str:
    """The training pod's startup script: the status reporter (so the dashboard
    sees every phase), ComfyUI (for /upload/image + /view), and ai-toolkit.
    Ends with `sleep infinity` so the container stays alive with ComfyUI and
    the reporter running detached — the app drives the rest over HTTP."""
    from backend.runpod_manager import _pod_status_helper_source, COMFYUI_DIR, COMFYUI_PORT

    lines: list[str] = [
        "#!/bin/bash",
        "set -uo pipefail",
        "exec > >(tee /tmp/bootstrap.log) 2>&1",
        'echo "[bootstrap] TRAINING POD setup starting at $(date -u)"',
        "",
    ]
    helper_src = _pod_status_helper_source()
    if helper_src:
        import base64 as _b64
        import gzip as _gzip
        _helper_b64 = _b64.b64encode(_gzip.compress(helper_src.encode("utf-8"), 9)).decode("ascii")
        _chunk = 480
        _b64_lines = [_helper_b64[i:i + _chunk] for i in range(0, len(_helper_b64), _chunk)]
        lines += [
            "cat > /tmp/pod_status.py.b64 <<'PODSTATUSB64EOF'",
            *_b64_lines,
            "PODSTATUSB64EOF",
            'python3 -c "import base64,gzip; open(\'/tmp/pod_status.py\',\'wb\').write(gzip.decompress(base64.b64decode(open(\'/tmp/pod_status.py.b64\').read())))"',
            "setsid nohup python3 /tmp/pod_status.py server >/dev/null 2>&1 &",
            "(while true; do python3 /tmp/pod_status.py heartbeat >/dev/null 2>&1; sleep 5; done) &",
        ]
    lines += [
        'python3 /tmp/pod_status.py stage "Preparing training pod" 2>/dev/null || true',
        "BOOT_T0=$(date +%s)",
        'echo "[bootstrap] Disk space at start:"; df -h / 2>/dev/null || true',
        "apt-get update -qq && apt-get install -y -qq aria2 git curl unzip >/dev/null 2>&1 || true",
        # ComfyUI (needed for /upload/image + /view — the photo upload and the
        # LoRA download both go through it).
        'python3 /tmp/pod_status.py stage "Installing ComfyUI" 2>/dev/null || true',
        f"if [ ! -f {COMFYUI_DIR}/main.py ]; then timeout 300 git clone --depth 1 https://github.com/comfyanonymous/ComfyUI {COMFYUI_DIR} || echo '[bootstrap] WARNING: ComfyUI clone FAILED'; fi",
        f"if [ -f {COMFYUI_DIR}/requirements.txt ] && [ ! -f {COMFYUI_DIR}/requirements.txt.installed ]; then timeout 600 pip install -q -r {COMFYUI_DIR}/requirements.txt && touch {COMFYUI_DIR}/requirements.txt.installed || echo '[bootstrap] WARNING: ComfyUI pip FAILED'; fi",
        # ai-toolkit (the trainer).
        'python3 /tmp/pod_status.py stage "Installing the LoRA trainer (ai-toolkit)" 2>/dev/null || true',
        "if [ ! -d /ai-toolkit ]; then timeout 300 git clone --depth 1 https://github.com/ostris/ai-toolkit /ai-toolkit || echo '[bootstrap] WARNING: ai-toolkit clone FAILED'; fi",
        "if [ -d /ai-toolkit ]; then cd /ai-toolkit && timeout 900 pip install -q -r requirements.txt || echo '[bootstrap] WARNING: ai-toolkit pip FAILED (training will report the error)'; fi",
        'echo "[bootstrap] TIMING: trainer ready at $(( $(date +%s) - BOOT_T0 )) s"',
        # ComfyUI detached (the app uploads photos + downloads the LoRA through it).
        'python3 /tmp/pod_status.py stage "Launching ComfyUI" 2>/dev/null || true',
        f"cd {COMFYUI_DIR} && setsid nohup python3 main.py --listen 0.0.0.0 --port {COMFYUI_PORT} > /tmp/comfyui.log 2>&1 &",
        'echo "[bootstrap] TRAINING POD ready — ComfyUI + reporter running; waiting for the dashboard to drive the training."',
        # Keep the container alive forever (the app terminates the pod when the
        # training finishes, fails, or the app closes — the exit failsafe owns it).
        "sleep infinity",
    ]
    script = "\n".join(lines)
    logger.info("[LoRATrain] Training bootstrap generated (%d lines).", len(lines))
    return script


async def start_training(
    *,
    name: str,
    photo_filenames: list[str],
    trigger_word: str,
    caption: str,
    steps: int,
    gpu_id: str = "",
    gpu_label: str = "",
    cost_per_hr: float = 0.0,
) -> dict[str, Any]:
    """Start a training run. USER-TRIGGERED ONLY — called by the /api/training/start
    endpoint, never by the AI and never automatically."""
    from backend.runpod_manager import runpod_manager
    from backend.generation_queue import generation_queue

    if is_training_active():
        return {"ok": False, "error": "A training run is already active. Wait for it to finish or cancel it first."}
    if runpod_manager.state.pod_id and runpod_manager.state.status not in ("offline", "error", "terminating"):
        return {"ok": False, "error": "A pod is already running. Terminate it first — training needs its own pod."}
    if generation_queue.has_pending():
        return {"ok": False, "error": "The generation queue still has pending jobs — training would take over the pod. Clear the queue first."}
    photos = [str(p).strip() for p in (photo_filenames or []) if str(p).strip()]
    if len(photos) < 3:
        return {"ok": False, "error": "Pick at least 3 photos of the person (5-15 clear, well-lit, front-facing photos train best)."}
    safe_name = "".join(c for c in str(name or "").strip() if c.isalnum() or c in "-_") or "person_lora"
    trig = str(trigger_word or "").strip() or safe_name.lower()

    _set_status(
        "launching",
        name=safe_name,
        trigger_word=trig,
        steps=int(steps or 2000),
        photo_count=len(photos),
        error="",
        lora_filename="",
        lora_url="",
        log_tail="",
        last_progress_line="",
        started_ts=time.time(),
        finished_ts=0.0,
    )
    logger.info(
        "[LoRATrain] Training STARTED by the user: name='%s' trigger='%s' steps=%d photos=%d (GPU auto-picked, >= %d GB).",
        safe_name, trig, int(steps or 2000), len(photos), TRAINING_MIN_VRAM_GB,
    )
    try:
        # GPU AUTO-PICK (user request 2026-11-26): training uses the SAME ladder
        # a generation uses — the cheapest reliable card that meets the floor.
        # Training passes no models, so it declares its own floor (24 GB for the
        # 12B trainer) via min_vram_gb; the ladder then picks from the catalog.
        catalog = await runpod_manager.list_gpu_types()
        candidates = [g for g in catalog if (g.get("vram_gb") or 0) >= TRAINING_MIN_VRAM_GB]
        if not candidates:
            raise RuntimeError(
                "No GPU with at least 24 GB of VRAM is available right now — training a 12B model "
                "needs a big card. Try again later."
            )
        state = await runpod_manager.create_pod(
            gpu_id="",
            gpu_label="",
            cost_per_hr=0.0,
            models=[],           # the trainer downloads the base model itself from HF
            custom_nodes=[],
            container_disk_gb=TRAINING_DISK_GB,
            gpu_candidates=candidates,
            fallback_strategy="cheapest_fit",
            min_vram_gb=TRAINING_MIN_VRAM_GB,
            bootstrap_override=build_training_bootstrap(),
        )
        _state["pod_id"] = state.pod_id or ""
        # Record the ACTUAL GPU the ladder chose (for the homepage pod panel).
        _chosen = next((g for g in catalog if g.get("id") == (state.gpu_id or "")), None)
        _state["gpu_label"] = (_chosen or {}).get("label") or ""
        _state["cost_per_hr"] = float(state.cost_per_hr or 0.0)
        logger.info("[LoRATrain] Training pod GPU: %s ($%.2f/hr).", _state["gpu_label"] or state.gpu_id or "?", _state["cost_per_hr"])
        asyncio.create_task(_drive_training(photos, safe_name, trig, caption, int(steps or 2000)))
        return {"ok": True, "status": get_status()}
    except Exception as exc:
        _set_status("failed", error=str(exc), finished_ts=time.time())
        return {"ok": False, "error": str(exc)}


async def cancel_training() -> dict[str, Any]:
    """The user's Cancel button: terminate the training pod, stop billing."""
    from backend.runpod_manager import runpod_manager
    if not is_training_active():
        return {"ok": False, "error": "No training is running."}
    logger.info("[LoRATrain] Training CANCELLED by the user — terminating the pod.")
    try:
        await runpod_manager.terminate_pod(reason="training cancelled by the user")
    except Exception as exc:
        logger.warning("[LoRATrain] Cancel terminate failed: %s", exc)
    _set_status("cancelled", finished_ts=time.time())
    return {"ok": True, "status": get_status()}


async def _drive_training(photos: list[str], name: str, trigger: str, caption: str, steps: int) -> None:
    """The async driver: wait for ComfyUI -> upload photos -> start the trainer
    -> poll -> download the LoRA -> re-host -> register -> terminate the pod."""
    from backend.runpod_manager import runpod_manager, STATUS_PORT
    from backend.main import _relay_boot_stage, _relay_boot_progress, _relay_pod_ready
    from backend.comfy_client import ComfyClient

    def _status_url(path: str) -> str:
        """The pod's port-8189 status-server URL (the SAME proxy pattern the
        boot-progress poller uses — verified in runpod_manager)."""
        return f"https://{runpod_manager.state.pod_id}-{STATUS_PORT}.proxy.runpod.net/{path}"

    pod_id = _state.get("pod_id") or ""
    try:
        # 1) WAIT for ComfyUI (the boot lights + stall popup work exactly like
        #    a generation launch — the same relays drive them).
        ready = await runpod_manager.wait_until_comfy_ready(timeout=1800.0, on_boot=_relay_boot_stage, on_progress=_relay_boot_progress)
        if not ready:
            raise RuntimeError("ComfyUI did not become ready on the training pod in time.")
        await _relay_pod_ready(True)

        # 2) UPLOAD the photos through ComfyUI's /upload/image.
        _set_status("uploading")
        base_url = runpod_manager.state.proxy_base_url
        if not base_url:
            raise RuntimeError("The training pod has no proxy URL — cannot upload the photos.")
        client = ComfyClient(base_url)
        uploaded: list[str] = []
        try:
            from backend.reference_images import resolve_reference_path
            for p in photos:
                local = resolve_reference_path(p)
                if not local:
                    logger.warning("[LoRATrain] Photo '%s' is not in the local store — skipped.", p)
                    continue
                pod_name = await client.upload_image(local)
                if pod_name:
                    uploaded.append(pod_name)
        finally:
            await client.close()
        if len(uploaded) < 3:
            raise RuntimeError(f"Only {len(uploaded)} of {len(photos)} photo(s) uploaded — training needs at least 3.")
        logger.info("[LoRATrain] Uploaded %d photo(s) to the pod.", len(uploaded))

        # 3) START the trainer through the pod's status server (port 8189).
        _set_status("training")
        lora_name = name
        config_yaml = build_training_config(lora_name, trigger, steps, caption)
        train_cmd = build_train_command(uploaded, lora_name, caption)
        async with httpx.AsyncClient(timeout=60.0) as hc:
            resp = await hc.post(_status_url("train"), json={"config_yaml": config_yaml, "train_cmd": train_cmd})
            resp.raise_for_status()
            body = resp.json()
            if not body.get("ok"):
                raise RuntimeError(f"The pod refused to start the trainer: {body.get('error') or 'unknown error'}")
        logger.info("[LoRATrain] Trainer started on the pod (%d step(s)).", steps)

        # 4) POLL until the trainer exits (log only on CHANGE — rule 10b).
        last_line = ""
        deadline = time.time() + max(3600.0, steps * 12.0)  # generous outer bound; the user can cancel
        while True:
            if not is_training_active():
                return  # cancelled while polling
            if time.time() > deadline:
                raise RuntimeError("The training ran past its maximum time — cancel it or let it finish and retry.")
            await asyncio.sleep(_POLL_SECONDS)
            try:
                async with httpx.AsyncClient(timeout=30.0) as hc:
                    r = await hc.get(_status_url("train_status"))
                    r.raise_for_status()
                    st = r.json()
            except Exception as exc:
                logger.warning("[LoRATrain] Status poll failed (will retry): %s", exc)
                continue
            tail = str(st.get("log_tail") or "")
            _state["log_tail"] = tail[-4000:]
            new_line = tail.strip().splitlines()[-1][:200] if tail.strip() else ""
            if new_line and new_line != last_line:
                last_line = new_line
                _state["last_progress_line"] = new_line
                logger.info("[LoRATrain] %s", new_line)
            if st.get("done"):
                break

        # 5) DOWNLOAD the finished LoRA through ComfyUI's /view.
        _set_status("downloading")
        import tempfile
        import urllib.parse
        from pathlib import Path
        fname = f"{lora_name}.safetensors"
        view_url = f"{base_url}/view?filename={urllib.parse.quote(fname)}&type=output"
        async with httpx.AsyncClient(timeout=300.0) as hc:
            r = await hc.get(view_url)
            r.raise_for_status()
            tmp = Path(tempfile.gettempdir()) / f"trained_{fname}"
            tmp.write_bytes(r.content)
        logger.info("[LoRATrain] Downloaded the trained LoRA (%.1f MB).", tmp.stat().st_size / (1024 * 1024))

        # 6) RE-HOST it so it has a real download URL, then register it.
        # HuggingFace first (the user's existing repo), Zenodo as the fallback —
        # the same providers the stall popup uses.
        from backend.model_hosting import upload_local_file
        up = await upload_local_file("hf", str(tmp), fname)
        if not up.get("ok"):
            logger.warning("[LoRATrain] HuggingFace re-host failed (%s) — trying Zenodo.", up.get("error"))
            up = await upload_local_file("zenodo", str(tmp), fname)
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        if not up.get("ok"):
            raise RuntimeError(f"Could not re-host the trained LoRA: {up.get('error')}")
        lora_url = str(up.get("url") or "")
        from backend.recipe_library import register_trained_lora
        reg = register_trained_lora(
            f"{lora_name}.safetensors", lora_url,
            purpose=f"Locally trained person LoRA (trigger word: {trigger}; trained from {len(uploaded)} photo(s) on {time.strftime('%Y-%m-%d')}).",
        )
        if not reg.get("ok"):
            raise RuntimeError(f"Could not register the trained LoRA in the library: {reg.get('error')}")

        # 7) DONE — terminate the pod (billing stops).
        _set_status("done", lora_filename=f"{lora_name}.safetensors", lora_url=lora_url, finished_ts=time.time())
        logger.info("[LoRATrain] Training DONE: '%s' is in the library (%.140s). Terminating the pod.", lora_name, lora_url)
        await runpod_manager.terminate_pod(reason="training finished")
    except Exception as exc:
        logger.error("[LoRATrain] Training FAILED: %s", exc)
        _set_status("failed", error=str(exc), finished_ts=time.time())
        try:
            await runpod_manager.terminate_pod(reason="training failed")
        except Exception as term_exc:
            logger.warning("[LoRATrain] Failed-pod terminate also failed: %s", term_exc)
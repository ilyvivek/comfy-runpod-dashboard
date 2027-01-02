"""LoRA training (Stage 3 of the reference-image plan) — train a person LoRA
from the user's photos on a dedicated pod.

AGENT- OR USER-TRIGGERED (user decision 2026-11-26): training is a LONG paid
GPU session. It starts when the user clicks "Start training" in the Train a
Person window (POST /api/training/start), OR when the user's LoRA-creation
conversation with the AI reaches the point of training — that conversation IS
the consent, so the agent's train_lora action starts a run with no separate
approval card. The app never starts a training on its own.

How it works (all identifiers VERIFIED live 2026-10-02, read-only probes):
- Trainer: ostris/ai-toolkit (https://github.com/ostris/ai-toolkit) — its own
  model registry (toolkit/models/registry.py) lists arch "krea2". The weights
  come from Comfy-Org/Krea-2 (krea2_turbo_bf16.safetensors) — the same Krea-2
  Turbo the user generates with, and NOT gated.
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
import re
import shlex
import threading
import time
import uuid
from typing import Any

import httpx

logger = logging.getLogger("LoRATrain")

# ---- VERIFIED identifiers (see the module docstring) ----
AITOOLKIT_REPO = "https://github.com/ostris/ai-toolkit"
KREA2_ARCH = "krea2"
# The user's GOLD-STANDARD base is Krea-2 Turbo (krea2_turbo_fp8_scaled). The
# toolkit's own default (krea/Krea-2-Turbo) is the SAME model, but that repo is
# GATED: a plain token gets a 403 and training dies at download (seen live
# 2026-11-26). Comfy-Org/Krea-2 is the not-gated mirror and carries the
# full-precision Turbo weights, so we train on the exact gold-standard base.
KREA2_HF_PATH = "Comfy-Org/Krea-2"
KREA2_HF_FILE = "diffusion_models/krea2_turbo_bf16.safetensors"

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

# MULTI-POD (2026-11-26): every training run is its OWN entry here, each owning
# its OWN RunPodManager instance (its own pod, proxy URL, status and log). Runs
# are independent of each other AND of the single generation pod, so the app can
# run one generation pod plus any number of training pods at once.
_runs: dict[str, dict[str, Any]] = {}
_runs_lock = threading.Lock()

# The fields sent to the UI / the AI fetcher. NEVER includes the manager object,
# the asyncio task, or any secret. The pod id IS included (the panel shows it
# for diagnostics) but the AI fetcher deliberately strips it.
_RUN_PUBLIC_FIELDS = (
    "run_id", "status", "name", "trigger_word", "steps", "photo_count",
    "pod_id", "gpu_label", "cost_per_hr", "started_ts", "finished_ts",
    "error", "lora_filename", "lora_url", "log_tail", "last_progress_line",
    "boot_stage", "progress", "lora_type", "target_kind", "target_id",
)
_ACTIVE_STATUSES = ("launching", "uploading", "training", "downloading")

# Best-effort "step N/M" progress from the trainer log.
_STEP_RE = re.compile(r"(\d+)\s*/\s*(\d+)")


def _new_run_id() -> str:
    return f"tr_{uuid.uuid4().hex[:8]}"


def _public_run(run: dict[str, Any]) -> dict[str, Any]:
    return {k: run.get(k) for k in _RUN_PUBLIC_FIELDS}


def is_training_active() -> bool:
    """True while ANY training run is active (launching -> downloading)."""
    with _runs_lock:
        return any(r.get("status") in _ACTIVE_STATUSES for r in _runs.values())


def active_run_count() -> int:
    with _runs_lock:
        return sum(1 for r in _runs.values() if r.get("status") in _ACTIVE_STATUSES)


def get_runs() -> list[dict[str, Any]]:
    """Every run — active first, newest first (the Characters-page panel)."""
    with _runs_lock:
        runs = list(_runs.values())
    runs.sort(key=lambda r: (0 if r.get("status") in _ACTIVE_STATUSES else 1, -(r.get("started_ts") or 0)))
    return [_public_run(r) for r in runs]


def get_status() -> dict[str, Any]:
    """The LATEST run's status (the Train-a-person window polls this)."""
    with _runs_lock:
        if not _runs:
            return {"status": "idle"}
        latest = max(_runs.values(), key=lambda r: r.get("started_ts") or 0)
        return _public_run(latest)


def _run_is_active(run_id: str) -> bool:
    with _runs_lock:
        run = _runs.get(run_id)
        return bool(run and run.get("status") in _ACTIVE_STATUSES)


def _update_run(run_id: str, **fields: Any) -> None:
    with _runs_lock:
        run = _runs.get(run_id)
        if run:
            run.update(fields)


def _set_run(run_id: str, status: str, **extra: Any) -> None:
    with _runs_lock:
        run = _runs.get(run_id)
        if not run:
            return
        run["status"] = status
        run.update(extra)
    logger.info("[LoRATrain] Run %s -> %s %s", run_id, status, " ".join(f"{k}={v}" for k, v in extra.items()) if extra else "")


def forget_finished_runs() -> int:
    """Drop every FINISHED run from the list (the 'Clear finished' button)."""
    with _runs_lock:
        gone = [rid for rid, r in _runs.items() if r.get("status") not in _ACTIVE_STATUSES]
        for rid in gone:
            _runs.pop(rid, None)
    if gone:
        logger.info("[LoRATrain] Cleared %d finished run(s) from the list.", len(gone))
    return len(gone)


def _progress_from_log(tail: str) -> str:
    """Best-effort 'step N/M' progress from the trainer log (QoL, 2026-11-26)."""
    for line in reversed((tail or "").splitlines()[-40:]):
        mm = _STEP_RE.search(line)
        if mm:
            return f"step {mm.group(1)}/{mm.group(2)}"
    return ""


def _default_training_steps(lora_type: str, steps: int | None) -> int:
    """Return clamped steps if explicitly set, or a smart default by lora_type."""
    raw = int(steps or 0)
    if raw > 0:
        return max(100, min(raw, 10000))
    lt = str(lora_type or "").strip().lower()
    if lt in ("face", "part"):
        return 1000
    if lt in ("body_type", "character"):
        return 1400
    return 1500


def build_training_config(
    name: str,
    trigger_word: str,
    steps: int,
    caption: str,
    lora_type: str = "",
) -> str:
    """The ai-toolkit YAML config for a Krea-2-Turbo person LoRA.

    Built from the toolkit's OWN example config (train_lora_qwen_image_24gb.yaml)
    with the VERIFIED arch "krea2". Sampling is disabled (every sample costs
    pod minutes; the user tests the LoRA in the app after training).
    """
    steps = _default_training_steps(lora_type, steps)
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
        model_kwargs:
          checkpoint_filename: "{KREA2_HF_FILE}"
        quantize: true
        quantize_te: true
        low_vram: true
meta:
  name: "[name]"
  version: '1.0'
"""
    return yaml


def build_train_command(uploaded_names: list[str], lora_name: str, caption: str, captions: list[str] | None = None) -> str:
    """The pod-side shell command: copy the uploaded photos into the dataset
    folder with captions, run the trainer, copy the finished LoRA into
    /ComfyUI/output so the dashboard can download it via /view.

    PER-IMAGE CAPTIONS (user decision 2026-11-26): `captions`, when given, is
    aligned with `uploaded_names` — photo i gets captions[i]. A per-image caption
    is what keeps the trigger word from absorbing the scene/hair/pose (the same
    note on every photo makes the trainer bake those in). When no per-image
    caption is supplied, the shared `caption` is used for every photo.
    """
    cap = str(caption or "").strip()
    caps = [str(c or "").strip() for c in (captions or [])]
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
        this_cap = caps[i - 1] if (i - 1) < len(caps) and caps[i - 1] else cap
        parts.append(f'printf \'%s\\n\' {shlex.quote(this_cap)} > {shlex.quote(f"/tmp/train_dataset/{base}.txt")}')
    parts.append("cd /ai-toolkit")
    # python3 + -u: the bootstrap installs every dependency with python3's pip,
    # and -u keeps the trainer's output unbuffered so a hard crash still shows
    # its last lines.
    parts.append("python3 -u run.py /tmp/train_config.yaml")
    dest = shlex.quote(f"/ComfyUI/output/{lora_name}.safetensors")
    # Copy the finished LoRA into ComfyUI's output. Try the run's own folder
    # first; then sweep the whole output tree with find (a stepped save file
    # carries a step suffix, e.g. <name>_000000500.safetensors). The trailing
    # `test -f` is REQUIRED: `find` returns success even when it matches
    # nothing, so without it a FAILED trainer looked like a success (seen live
    # 2026-11-26).
    parts.append(
        f"( cp output/{shlex.quote(lora_name)}/*.safetensors {dest}"
        f" || find /ai-toolkit/output -name {shlex.quote(lora_name + '*.safetensors')} -exec cp {{}} {dest} \\; )"
        f" && test -f {dest}"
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
        "if [ ! -d /ai-toolkit ]; then timeout 300 git clone --depth 1 https://github.com/ostris/ai-toolkit /ai-toolkit || { echo '[bootstrap] FATAL: ai-toolkit clone FAILED'; exit 1; }; fi",
        "if [ -d /ai-toolkit ]; then cd /ai-toolkit && (timeout 900 pip install -q -r requirements.txt && echo '[bootstrap] ai-toolkit pip OK' || { echo '[bootstrap] FATAL: ai-toolkit pip FAILED'; exit 1; }); fi",
        # DIAGNOSTIC (fix 2026-11-26): record whether the trainer entrypoint
        # exists, so a failed clone is visible in the bootstrap log.
        'if [ -f /ai-toolkit/run.py ]; then echo "[bootstrap] ai-toolkit run.py present"; else echo "[bootstrap] FATAL: /ai-toolkit/run.py is MISSING — the clone failed"; exit 1; fi',
        'echo "[bootstrap] TIMING: trainer ready at $(( $(date +%s) - BOOT_T0 )) s"',
        # ---- ComfyUI dependency repair (fix 2026-11-26, revised after a live
        # failure). Current ComfyUI imports `av.video.reformatter.ColorPrimaries`
        # at startup; the base image ships an OLD PyAV and the ai-toolkit pip
        # (installed just above) can pull av back — so BOTH repairs run HERE,
        # after EVERY other pip install and immediately before ComfyUI launches:
        #   1. the video helper node + its requirements (the PROVEN dependency set
        #      the generation path installs on this same image), and
        #   2. an explicit PyAV upgrade (only `av`; never torch, so the CUDA build
        #      is untouched).
        # The `pip show av` line records the exact version in the bootstrap log.
        'if [ ! -d /ComfyUI/custom_nodes/ComfyUI-VideoHelperSuite ]; then timeout 180 git clone --depth 1 https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite /ComfyUI/custom_nodes/ComfyUI-VideoHelperSuite || echo "[bootstrap] WARNING: video helper clone failed"; fi',
        'if [ -f /ComfyUI/custom_nodes/ComfyUI-VideoHelperSuite/requirements.txt ]; then timeout 300 pip install -q -r /ComfyUI/custom_nodes/ComfyUI-VideoHelperSuite/requirements.txt || echo "[bootstrap] WARNING: video helper deps failed"; fi',
        'python3 -m pip install -q --upgrade av 2>&1 | tail -3 || echo "[bootstrap] WARNING: could not upgrade PyAV (av) — ComfyUI may fail to start"',
        'python3 -m pip show av 2>&1 | head -3 || true',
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


def _trigger_word_in_use(trigger: str, exclude_filename: str = "") -> str:
    """Return the filename of another library model already using this trigger
    word, or "" when the trigger is free (user decision 2026-11-26).

    A trigger word ACTIVATES a LoRA in a prompt; two LoRAs sharing one trigger
    would both fire on it. The AI picks the trigger, so it must be told a clash.
    """
    trig = str(trigger or "").strip().lower()
    if not trig:
        return ""
    try:
        from backend.recipe_library import load_library
        models = (load_library() or {}).get("models") or {}
    except Exception:
        return ""
    ex = str(exclude_filename or "").strip().lower()
    for fname, entry in models.items():
        if not isinstance(entry, dict):
            continue
        if ex and str(fname).strip().lower() == ex:
            continue
        words = [str(w).strip().lower() for w in (entry.get("trigger_words") or []) if str(w).strip()]
        if trig in words:
            return str(fname)
    return ""


async def start_training(
    *,
    name: str,
    photo_filenames: list[str],
    trigger_word: str,
    caption: str,
    steps: int,
    captions: list[str] | None = None,
    lora_type: str = "",
    target_kind: str = "",
    target_id: str = "",
    base_model: str = "",
    note: str = "",
    started_by: str = "user",
    gpu_id: str = "",
    gpu_label: str = "",
    cost_per_hr: float = 0.0,
) -> dict[str, Any]:
    """Start a training run. Called by /api/training/start (the user's button) OR
    by the agent's train_lora action — the LoRA-creation conversation IS the
    consent, so no separate approval card (user decision 2026-11-26).

    MULTI-POD (2026-11-26): each run gets its OWN RunPodManager instance, so any
    number of training pods can run alongside the single generation pod. This
    function never touches the generation singleton.
    """
    from backend.runpod_manager import RunPodManager

    photos = [str(p).strip() for p in (photo_filenames or []) if str(p).strip()]
    if len(photos) < 3:
        return {"ok": False, "error": "Pick at least 3 photos of the person (5-15 clear, well-lit, front-facing photos train best)."}
    safe_name = "".join(c for c in str(name or "").strip() if c.isalnum() or c in "-_") or "person_lora"
    trig = str(trigger_word or "").strip() or safe_name.lower()
    # TRIGGER-WORD SAFETY (user decision 2026-11-26): a trigger another model
    # already uses would activate BOTH LoRAs. Refuse so the caller picks a fresh one.
    _clash = _trigger_word_in_use(trig)
    if _clash:
        return {"ok": False, "error": f"The trigger word '{trig}' is already used by '{_clash}'. Pick a different trigger word."}

    # UNIQUE NAME (blind-spot fix 2026-11-26): two runs with the same name would
    # write the same LoRA filename. Suffix a counter so each run is distinct.
    with _runs_lock:
        taken = {r.get("name") for r in _runs.values()}
    unique_name = safe_name
    _n = 2
    while unique_name in taken:
        unique_name = f"{safe_name}_{_n}"
        _n += 1

    resolved_steps = _default_training_steps(lora_type, steps)
    run_id = _new_run_id()
    manager = RunPodManager(training=True)
    run: dict[str, Any] = {
        "run_id": run_id,
        "status": "launching",
        "name": unique_name,
        "trigger_word": trig,
        "steps": resolved_steps,
        "photo_count": len(photos),
        "pod_id": "",
        "gpu_label": "",
        "cost_per_hr": 0.0,
        "started_ts": time.time(),
        "finished_ts": 0.0,
        "error": "",
        "lora_filename": "",
        "lora_url": "",
        "log_tail": "",
        "last_progress_line": "",
        "boot_stage": "Starting…",
        "progress": "",
        "lora_type": str(lora_type or "").strip(),
        "target_kind": str(target_kind or "").strip(),
        "target_id": str(target_id or "").strip(),
        "base_model": str(base_model or "").strip(),
        "note": str(note or "").strip(),
        "started_by": str(started_by or "user").strip(),
        "manager": manager,
        "task": None,
    }
    with _runs_lock:
        _runs[run_id] = run

    logger.info(
        "[LoRATrain] Run %s STARTED by the user: name='%s' trigger='%s' steps=%d photos=%d (GPU %s, >= %d GB).",
        run_id, unique_name, trig, resolved_steps, len(photos), gpu_id or "auto-picked", TRAINING_MIN_VRAM_GB,
    )
    try:
        # GPU AUTO-PICK (user request 2026-11-26): training uses the SAME ladder
        # a generation uses — the cheapest reliable card that meets the floor.
        # Training passes no models, so it declares its own floor (24 GB for the
        # 12B trainer) via min_vram_gb; the ladder then picks from the catalog.
        catalog = await manager.list_gpu_types()
        candidates = [g for g in catalog if (g.get("vram_gb") or 0) >= TRAINING_MIN_VRAM_GB]
        if not gpu_id:
            # Prefer fast 24 GB+ cards (e.g. RTX 4090) when auto-picking.
            candidates.sort(key=lambda g: 0 if "4090" in str(g.get("id") or g.get("label") or "") else 1)
        if not candidates and not gpu_id:
            raise RuntimeError(
                "No GPU with at least 24 GB of VRAM is available right now — training a 12B model "
                "needs a big card. Try again later."
            )
        state = await manager.create_pod(
            gpu_id=str(gpu_id or "").strip(),
            gpu_label=str(gpu_label or "").strip(),
            cost_per_hr=float(cost_per_hr or 0.0),
            models=[],           # the trainer downloads the base model itself from HF
            custom_nodes=[],
            container_disk_gb=TRAINING_DISK_GB,
            gpu_candidates=candidates,
            fallback_strategy="cheapest_fit",
            min_vram_gb=TRAINING_MIN_VRAM_GB,
            bootstrap_override=build_training_bootstrap(),
            user_picked=bool(str(gpu_id or "").strip()),
        )
        _chosen = next((g for g in catalog if g.get("id") == (state.gpu_id or "")), None)
        # CANCELLED DURING DEPLOY (fix 2026-11-26): if the user cancelled while the
        # pod was still being deployed, the pod may now exist — terminate it and do
        # NOT start the driver (otherwise a cancelled run could resume + train).
        if not _run_is_active(run_id):
            logger.info("[LoRATrain] Run %s was cancelled during deploy — terminating the just-created pod %s.", run_id, state.pod_id)
            try:
                await manager.terminate_pod(reason="training cancelled during deploy")
            except Exception as exc:
                logger.warning("[LoRATrain] Run %s post-deploy cancel terminate failed: %s", run_id, exc)
            return {"ok": False, "error": "Training was cancelled.", "run_id": run_id}
        # Record the ACTUAL GPU the ladder chose (for the Characters-page panel).
        _set_run(run_id, "launching",
                 pod_id=state.pod_id or "",
                 gpu_label=(_chosen or {}).get("label") or "",
                 cost_per_hr=float(state.cost_per_hr or 0.0),
                 boot_stage="Pod launched — installing ComfyUI and the trainer…")
        logger.info("[LoRATrain] Run %s pod GPU: %s ($%.2f/hr).", run_id, run["gpu_label"] or state.gpu_id or "?", run["cost_per_hr"])
        task = asyncio.create_task(_drive_training(
            run_id, photos, unique_name, trig, caption, resolved_steps,
            captions=captions, lora_type=lora_type, target_kind=target_kind,
            target_id=target_id, base_model=base_model, note=note, started_by=started_by,
        ))
        _update_run(run_id, task=task)
        return {"ok": True, "run_id": run_id, "run": _public_run(run)}
    except Exception as exc:
        # Never overwrite a CANCELLED run with a failure.
        if not _run_is_active(run_id):
            logger.info("[LoRATrain] Run %s deploy ended while cancelled — leaving it cancelled.", run_id)
            return {"ok": False, "error": "Training was cancelled.", "run_id": run_id}
        _set_run(run_id, "failed", error=str(exc), finished_ts=time.time())
        return {"ok": False, "error": str(exc), "run_id": run_id}


async def cancel_training(run_id: str = "") -> dict[str, Any]:
    """The user's Cancel: terminate ONE run's pod (or EVERY active run when no
    run id is given). Stops billing for those pods. Never touches the
    generation pod."""
    with _runs_lock:
        if run_id:
            targets = [r for r in _runs.values() if r.get("run_id") == run_id and r.get("status") in _ACTIVE_STATUSES]
        else:
            targets = [r for r in _runs.values() if r.get("status") in _ACTIVE_STATUSES]
    if not targets:
        return {"ok": False, "error": "No matching training is running."}
    for run in targets:
        rid = run.get("run_id")
        logger.info("[LoRATrain] Run %s CANCELLED by the user — terminating its pod.", rid)
        _set_run(rid, "cancelled", finished_ts=time.time(), boot_stage="Cancelled.")
        try:
            await run["manager"].terminate_pod(reason="training cancelled by the user")
        except Exception as exc:
            logger.warning("[LoRATrain] Run %s cancel terminate failed: %s", rid, exc)
    return {"ok": True, "cancelled": len(targets)}


async def _drive_training(
    run_id: str, photos: list[str], name: str, trigger: str, caption: str, steps: int,
    captions: list[str] | None = None, lora_type: str = "", target_kind: str = "",
    target_id: str = "", base_model: str = "", note: str = "", started_by: str = "user",
) -> None:
    """The async driver for ONE run: wait for ComfyUI -> upload photos -> start
    the trainer -> poll -> download the LoRA -> re-host -> register -> terminate
    THIS RUN's own pod (never the generation pod)."""
    from backend.runpod_manager import STATUS_PORT
    from backend.comfy_client import ComfyClient

    with _runs_lock:
        run = _runs.get(run_id)
    if not run:
        return
    manager = run["manager"]

    def _status_url(path: str) -> str:
        """The pod's port-8189 status-server URL (the SAME proxy pattern the
        boot-progress poller uses — verified in runpod_manager)."""
        return f"{manager.status_base()}/{path}"

    async def _on_boot(stage: int, label: str, status: str) -> None:
        # Per-run boot stage — training pods have their OWN indicators and never
        # touch the generation boot lights (user request 2026-11-26).
        _update_run(run_id, boot_stage=f"{label}" if status == "done" else f"{label} ({status})")

    async def _on_boot_progress(data: dict[str, Any]) -> None:
        _update_run(run_id, progress=str(data.get("label") or data.get("stage") or ""))

    try:
        if not _run_is_active(run_id):
            return  # cancelled before this driver started
        # 1) WAIT for ComfyUI on THIS run's pod. The per-run timeout is the only
        #    boot bound (training pods are kept OFF the global stall machinery),
        #    so a stuck pod is caught here and the run terminates its own pod.
        ready = await manager.wait_until_comfy_ready(timeout=1800.0, on_boot=_on_boot, on_progress=_on_boot_progress)
        if not _run_is_active(run_id):
            return  # cancelled while the pod was booting
        if not ready:
            raise RuntimeError("ComfyUI did not become ready on the training pod in time.")

        # 2) UPLOAD the photos through ComfyUI's /upload/image.
        if not _run_is_active(run_id):
            return
        _set_run(run_id, "uploading", boot_stage="Uploading the photos…")
        base_url = manager.state.proxy_base_url
        if not base_url:
            raise RuntimeError("The training pod has no proxy URL — cannot upload the photos.")
        client = ComfyClient(base_url)
        uploaded: list[str] = []
        try:
            from backend.reference_images import resolve_reference_path
            for p in photos:
                local = resolve_reference_path(p)
                if not local:
                    logger.warning("[LoRATrain] Run %s: photo '%s' is not in the local store — skipped.", run_id, p)
                    continue
                pod_name = await client.upload_image(local)
                if pod_name:
                    uploaded.append(pod_name)
        finally:
            await client.close()
        if len(uploaded) < 3:
            raise RuntimeError(f"Only {len(uploaded)} of {len(photos)} photo(s) uploaded — training needs at least 3.")
        logger.info("[LoRATrain] Run %s: uploaded %d photo(s) to its pod.", run_id, len(uploaded))

        # 3) START the trainer through the pod's status server (port 8189).
        if not _run_is_active(run_id):
            return
        _set_run(run_id, "training", boot_stage="Training the LoRA…")
        lora_name = name
        config_yaml = build_training_config(lora_name, trigger, steps, caption)
        train_cmd = build_train_command(uploaded, lora_name, caption, captions)
        async with httpx.AsyncClient(timeout=60.0) as hc:
            resp = await hc.post(_status_url("train"), json={"config_yaml": config_yaml, "train_cmd": train_cmd})
            resp.raise_for_status()
            body = resp.json()
            if not body.get("ok"):
                raise RuntimeError(f"The pod refused to start the trainer: {body.get('error') or 'unknown error'}")
        logger.info("[LoRATrain] Run %s: trainer started (%d step(s)).", run_id, steps)

        # 4) POLL until the trainer exits (log only on CHANGE — rule 10b).
        last_line = ""
        deadline = time.time() + max(3600.0, steps * 12.0)  # generous outer bound; the user can cancel
        while True:
            if not _run_is_active(run_id):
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
                logger.warning("[LoRATrain] Run %s status poll failed (will retry): %s", run_id, exc)
                continue
            tail = str(st.get("log_tail") or "")
            new_line = tail.strip().splitlines()[-1][:200] if tail.strip() else ""
            prog = _progress_from_log(tail)
            fields: dict[str, Any] = {"log_tail": tail[-8000:]}
            if prog:
                fields["progress"] = prog
            if new_line and new_line != last_line:
                last_line = new_line
                fields["last_progress_line"] = new_line
                logger.info("[LoRATrain] Run %s: %s", run_id, new_line)
            _update_run(run_id, **fields)
            if st.get("done"):
                # TRAINER EXIT (diagnostic fix 2026-11-26): a fast trainer failure
                # used to be invisible — only the LAST log line was logged, so a
                # real error (bad config, missing dep, gated model) never reached
                # the dashboard log. Log the last lines of the trainer log so the
                # reason is readable from the log alone.
                _lines = [ln for ln in tail.strip().splitlines() if ln.strip()][-40:]
                if _lines:
                    logger.info("[LoRATrain] Run %s trainer exited — last %d log line(s):\n%s", run_id, len(_lines), "\n".join(_lines))
                break

        # 5) DOWNLOAD the finished LoRA through ComfyUI's /view.
        if not _run_is_active(run_id):
            return
        _set_run(run_id, "downloading", boot_stage="Downloading + saving the finished LoRA…")
        import tempfile
        import urllib.parse
        from pathlib import Path
        fname = f"{lora_name}.safetensors"
        view_url = f"{base_url}/view?filename={urllib.parse.quote(fname)}&type=output"
        async with httpx.AsyncClient(timeout=300.0) as hc:
            r = await hc.get(view_url)
            r.raise_for_status()
            tmp = Path(tempfile.gettempdir()) / f"trained_{run_id}_{fname}"
            tmp.write_bytes(r.content)
        logger.info("[LoRATrain] Run %s: downloaded the trained LoRA (%.1f MB).", run_id, tmp.stat().st_size / (1024 * 1024))

        # 6) RE-HOST it so it has a real download URL, then register it.
        # HuggingFace first (the user's existing repo), Zenodo as the fallback —
        # the same providers the stall popup uses.
        from backend.model_hosting import upload_local_file
        up = await upload_local_file("hf", str(tmp), fname)
        if not up.get("ok"):
            logger.warning("[LoRATrain] Run %s: HuggingFace re-host failed (%s) — trying Zenodo.", run_id, up.get("error"))
            up = await upload_local_file("zenodo", str(tmp), fname)
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        if not up.get("ok"):
            raise RuntimeError(f"Could not re-host the trained LoRA: {up.get('error')}")
        lora_url = str(up.get("url") or "")
        from backend.recipe_library import register_trained_lora
        _kind = str(lora_type or "").strip() or "lora"
        _purpose = (
            f"Locally trained {_kind} LoRA for Krea-2 (trigger word: {trigger}; "
            f"trained from {len(uploaded)} photo(s) on {time.strftime('%Y-%m-%d')})."
        )
        if note:
            _purpose += f" Notes: {str(note).strip()}"
        reg = register_trained_lora(
            f"{lora_name}.safetensors", lora_url,
            purpose=_purpose,
            trigger_words=[trigger] if trigger else None,
            extra={
                "lora_type": _kind,
                "base_family": "Krea-2",
                "trained_from": str(started_by or "user").strip(),
                "dataset_size": len(uploaded),
                "target_kind": str(target_kind or "").strip(),
                "target_id": str(target_id or "").strip(),
                "base_model": str(base_model or "").strip(),
            },
        )
        if not reg.get("ok"):
            raise RuntimeError(f"Could not register the trained LoRA in the library: {reg.get('error')}")

        # 7) ATTACH the trained LoRA to its target record (user decision 2026-11-26):
        # a character LoRA goes on the character's character_lora field; a
        # body-type LoRA goes on the body type's body_lora field. The record also
        # gets the trigger word, so the AI knows how to activate it. Best-effort —
        # the LoRA is already in the library, so a missing target is never fatal.
        try:
            if target_kind == "character" and target_id:
                from backend.characters import get_character, update_character
                if get_character(target_id):
                    update_character(target_id, {"character_lora": f"{lora_name}.safetensors", "trigger_word": trigger})
                    logger.info("[LoRATrain] Run %s: attached '%s' to character '%s'.", run_id, lora_name, target_id)
                else:
                    logger.warning("[LoRATrain] Run %s: target character '%s' not found — the LoRA stays in the library only.", run_id, target_id)
            elif target_kind == "body_type" and target_id:
                from backend.body_types import get_body_type, update_body_type
                _bt = get_body_type(target_id)
                if _bt:
                    update_body_type(target_id, {"body_lora": f"{lora_name}.safetensors", "trigger_word": trigger})
                    logger.info("[LoRATrain] Run %s: attached '%s' to body type '%s'.", run_id, lora_name, target_id)
                else:
                    logger.warning("[LoRATrain] Run %s: target body type '%s' not found — the LoRA stays in the library only.", run_id, target_id)
        except Exception as _attach_exc:
            logger.warning("[LoRATrain] Run %s: could not attach the trained LoRA to its target (%s) — it is still in the library.", run_id, _attach_exc)

        # 8) DONE — terminate THIS run's pod (billing stops).
        _set_run(run_id, "done", lora_filename=f"{lora_name}.safetensors", lora_url=lora_url, finished_ts=time.time(),
                 boot_stage="Done — the LoRA is in your model library.")
        logger.info("[LoRATrain] Run %s DONE: '%s' is in the library (%.140s). Terminating its pod.", run_id, lora_name, lora_url)
        await manager.terminate_pod(reason="training finished")
    except Exception as exc:
        # A run the user CANCELLED must stay CANCELLED — never overwrite it with a
        # failure (the cancel terminates the pod, which makes the wait fail).
        if not _run_is_active(run_id):
            logger.info("[LoRATrain] Run %s ended while not active (cancelled/finished) — not marking it failed.", run_id)
            return
        logger.error("[LoRATrain] Run %s FAILED: %s", run_id, exc)
        # Surface the trainer log so the failure is diagnosable from the log alone.
        try:
            with _runs_lock:
                _t = (_runs.get(run_id) or {}).get("log_tail") or ""
            _lines = [ln for ln in _t.strip().splitlines() if ln.strip()][-40:]
            if _lines:
                logger.info("[LoRATrain] Run %s log tail on failure:\n%s", run_id, "\n".join(_lines))
        except Exception:
            pass
        _set_run(run_id, "failed", error=str(exc), finished_ts=time.time(), boot_stage=f"Failed: {exc}")
        try:
            await manager.terminate_pod(reason="training failed")
        except Exception as term_exc:
            logger.warning("[LoRATrain] Run %s failed-pod terminate also failed: %s", run_id, term_exc)
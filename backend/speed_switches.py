"""ComfyUI speed switches (2026-12-23, long-form video speed).

Four on/off switches, all ON by default, stored in data_file('speed_switches.json'):
  fp8_fast        -> ComfyUI `--fast fp8_matrix_mult`
  diffusion_graphs-> ComfyUI `--fast diffusion_graphs`
  autotune        -> ComfyUI `--fast autotune`
  fast_disk       -> ComfyUI `--fast-disk`
The values are only REQUESTED here; the pod's bootstrap checks each one against the installed
ComfyUI's comfy/cli_args.py and drops (with a warning) any it does not know, so ComfyUI can never
fail to start because of a flag.
"""
from __future__ import annotations

import json
import logging
from typing import Any

logger = logging.getLogger("PodManager")

DEFAULTS: dict[str, bool] = {
    "fp8_fast": True,
    "diffusion_graphs": True,
    "autotune": True,
    "fast_disk": True,
    # H3 speed ideas (2026-12-24, all ON for the harness test; the user judges the quality):
    "int8_vae": True,          # H3 loads minimax_h3_video_vae_int8_convrot.safetensors instead of the fp16 video VAE
    "fp16_accumulation": True,  # ComfyUI `--fast fp16_accumulation` (the int8 VAE needs it)
    "sparse_attention": True,  # core BlockSparseAttention node (sol-attn, tau 1.3) patched onto the H3 model
    "easycache": False,        # core EasyCache node chained after sparse attention (do NOT combine with a Spectrum pack)
    "cuda_graphs": True,       # drop `autotune` from --fast so cudaMallocAsync turns on and diffusion_graphs really works
}
H3_INT8_VAE_FILE = "minimax_h3_video_vae_int8_convrot.safetensors"
H3_INT8_VAE_URL = "https://huggingface.co/Comfy-Org/MiniMax-H3/resolve/main/vae/minimax_h3_video_vae_int8_convrot.safetensors"
H3_FP16_VAE_FILE = "minimax_h3_video_vae_fp16.safetensors"
# switch key -> value passed after `--fast`
FAST_VALUES: dict[str, str] = {
    "fp8_fast": "fp8_matrix_mult",
    "diffusion_graphs": "diffusion_graphs",
    "autotune": "autotune",
    "fp16_accumulation": "fp16_accumulation",
}


def fast_values_for(sw: dict[str, bool]) -> list[str]:
    """The `--fast` values to request for these switches. cuda_graphs ON drops `autotune`: ComfyUI's cuda_malloc.py
    skips cudaMallocAsync while autotune is requested, which is what silently disables diffusion_graphs."""
    vals = [FAST_VALUES[k] for k in FAST_VALUES if sw.get(k)]
    if sw.get("cuda_graphs"):
        if "autotune" in vals:
            vals.remove("autotune")
        logger.info("[Speed] cuda_graphs: on - 'autotune' left out of --fast so cudaMallocAsync can enable and diffusion_graphs works (final --fast list: %s).", " ".join(vals) or "(none)")
    else:
        logger.info("[Speed] cuda_graphs: off - --fast list unchanged: %s.", " ".join(vals) or "(none)")
    return vals


def swap_h3_vae_in_models(models: list[dict[str, Any]], where: str = "") -> list[dict[str, Any]]:
    """int8_vae switch: replace the fp16 H3 video VAE entry with the int8 one (same type, fixed download link).
    Returns a new list; unchanged when the switch is off or no fp16 H3 video VAE is in the list."""
    sw = load_speed_switches()
    on = bool(sw.get("int8_vae"))
    if on and not sw.get("sparse_attention"):
        logger.warning("[Speed] int8_vae: forced off because sparse_attention is off (prevents diagonal stripe artifacts) - using fp16 VAE.")
        on = False
    out: list[dict[str, Any]] = []
    swapped = False
    for m in models or []:
        if on and isinstance(m, dict) and str(m.get("filename") or "").lower() == H3_FP16_VAE_FILE:
            nm = dict(m)
            nm.update({"filename": H3_INT8_VAE_FILE, "url": H3_INT8_VAE_URL, "type": m.get("type") or "vae", "size_mb": 2680.9})
            out.append(nm)
            swapped = True
        else:
            out.append(m)
    if swapped:
        logger.info("[Speed] int8_vae: on - the H3 video VAE %s is replaced by %s%s.", H3_FP16_VAE_FILE, H3_INT8_VAE_FILE, f" ({where})" if where else "")
    return out


def prefer_h3_vae(names: list[str]) -> str:
    """Pick the H3 video VAE name from candidates: the int8 file when the switch is on and it is there, else the first."""
    sw = load_speed_switches()
    if sw.get("int8_vae") and sw.get("sparse_attention"):
        for n in names:
            if "int8" in str(n).lower():
                return n
    elif sw.get("int8_vae") and not sw.get("sparse_attention"):
        logger.warning("[Speed] int8_vae: forced off because sparse_attention is off (prevents diagonal stripe artifacts) - using fp16 VAE.")
    return names[0] if names else ""


def apply_h3_model_patches(graph: dict[str, Any], model_ref: list[Any], pid: str, label: str) -> list[Any]:
    """Chain the H3 MODEL patches after the LoRAs: BlockSparseAttention (sol-attn) then EasyCache. Returns the new model ref.
    Registry keys and input names are verified against ComfyUI v0.50.0 comfy_extras/nodes_sparse_attention.py and nodes_easycache.py:
    the DynamicCombo selection is sent as "selection": "<method>" plus the dotted sub-input "selection.<input>" (comfy_api _io.py
    finalize_prefix joins with "."). Spectrum (a community pack) must NOT be combined with EasyCache - it is not implemented here."""
    sw = load_speed_switches()
    if sw.get("sparse_attention"):
        graph[pid + "sa"] = {
            "class_type": "BlockSparseAttention",
            "inputs": {
                "model": model_ref, "selection": "sol-attn", "selection.tau": 1.3,
                "start_percent": 0.0, "end_percent": 1.0, "dense_blocks": "", "min_tokens": 12288,
                "extra_tokens": 256, "sink_conditioning": "exact_kv_and_rows", "verbose": False,
            },
        }
        model_ref = [pid + "sa", 0]
        logger.info("[Speed] sparse_attention: on - BlockSparseAttention (sol-attn, tau 1.3) patched onto the H3 model (%s).", label)
    else:
        logger.info("[Speed] sparse_attention: off (%s).", label)
    if sw.get("easycache"):
        graph[pid + "ec"] = {
            "class_type": "EasyCache",
            "inputs": {"model": model_ref, "reuse_threshold": 0.2, "start_percent": 0.15, "end_percent": 0.95, "verbose": False},
        }
        model_ref = [pid + "ec", 0]
        logger.info("[Speed] easycache: on - EasyCache (threshold 0.2, 15-95 percent of the steps) chained after the H3 model patches (%s).", label)
    else:
        logger.info("[Speed] easycache: off (%s).", label)
    return model_ref


def load_speed_switches() -> dict[str, bool]:
    """Current switches (defaults all on; a missing or unreadable file means defaults)."""
    out = dict(DEFAULTS)
    try:
        from backend.data_paths import data_file
        path = data_file("speed_switches.json")
        if path.exists():
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for k in DEFAULTS:
                    if k in raw:
                        out[k] = bool(raw[k])
    except Exception as exc:
        logger.warning("[PodManager] Could not load speed_switches.json (%s) - using defaults (all on).", exc)
    return out


def save_speed_switches(patch: dict[str, Any]) -> dict[str, bool]:
    """Merge the given on/off values into the saved switches, persist, and return the result."""
    cur = load_speed_switches()
    for k in DEFAULTS:
        if patch.get(k) is not None:
            cur[k] = bool(patch[k])
    try:
        from backend.data_paths import data_file
        path = data_file("speed_switches.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cur, indent=2), encoding="utf-8")
    except Exception as exc:
        logger.warning("[PodManager] Could not save speed_switches.json: %s", exc)
    logger.info("[PodManager] ComfyUI speed switches saved: %s", cur)
    return cur

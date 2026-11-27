"""Graph pre-flight — catch a doomed graph BEFORE the pod is paid for.

WHY (2026-11-27, user plan "any model, any LoRAs"): the app can now run graphs
the agent supplies (any checkpoint, any LoRAs, any custom-node pack). A supplied
graph can fail for three reasons that are cheap to detect before submission:

  1. a NODE CLASS the pod's ComfyUI does not have (a missing custom-node pack),
  2. a MODEL FILE the pod cannot see (a missing or failed download),
  3. a LoRA whose recorded base model disagrees with the selected checkpoint.

Everything here is read-only and tolerant: if the pod's /object_info cannot be
read, the checks return nothing rather than blocking a generation. External
identifiers (pack git URLs) are NEVER invented — they come from the user's
editable registry or ComfyUI-Manager's own registry (AGENTS.md rule 13).

All log messages are prefixed [GraphCheck] and written in plain English.
"""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("GraphCheck")

# File extensions that identify a model file a loader node points at.
MODEL_FILE_EXTS = (".safetensors", ".ckpt", ".pt", ".pth", ".bin", ".sft", ".gguf")

# Loader input field -> the ComfyUI models/ folder it reads. Field-only mapping
# is safe for these (one folder per field). "model_name" is NOT here because it
# belongs to two different loaders (see CLASS_FIELD_TYPE).
LOADER_FIELD_TYPE: dict[str, str] = {
    "ckpt_name": "checkpoints",
    "unet_name": "diffusion_models",
    "clip_name": "text_encoders",
    "clip_name1": "text_encoders",
    "clip_name2": "text_encoders",
    "vae_name": "vae",
    "lora_name": "loras",
    "lora": "loras",
    "control_net_name": "controlnet",
}

# (node class_type, input field) -> models/ folder. Used for fields whose folder
# depends on the NODE, not the field name (a field-only map would look in the
# wrong folder and false-fail a valid job).
CLASS_FIELD_TYPE: dict[tuple[str, str], str] = {
    ("UpscaleModelLoader", "model_name"): "upscale_models",
    ("FrameInterpolationModelLoader", "model_name"): "frame_interpolation",
}


def graph_class_types(graph: dict[str, Any]) -> list[str]:
    """Every distinct class_type used by the graph, sorted."""
    return sorted({
        str(node.get("class_type") or "")
        for node in (graph or {}).values()
        if isinstance(node, dict) and node.get("class_type")
    })


def graph_model_files(graph: dict[str, Any]) -> dict[str, list[str]]:
    """The model files the graph's loader nodes reference, grouped by folder.

    Returns {model_type: [basename, ...]}. Only string inputs that look like a
    model filename are counted, so a graph with no loaders returns {}.
    """
    out: dict[str, list[str]] = {}
    for node in (graph or {}).values():
        if not isinstance(node, dict):
            continue
        inputs = node.get("inputs") or {}
        class_type = str(node.get("class_type") or "")
        for field, model_type in LOADER_FIELD_TYPE.items():
            value = inputs.get(field)
            if isinstance(value, str) and value.strip() and value.lower().endswith(MODEL_FILE_EXTS):
                base = value.replace("\\", "/").rsplit("/", 1)[-1].strip()
                out.setdefault(model_type, []).append(base)
        for (cls, field), model_type in CLASS_FIELD_TYPE.items():
            if class_type != cls:
                continue
            value = inputs.get(field)
            if isinstance(value, str) and value.strip() and value.lower().endswith(MODEL_FILE_EXTS):
                base = value.replace("\\", "/").rsplit("/", 1)[-1].strip()
                out.setdefault(model_type, []).append(base)
    return {key: sorted(set(vals)) for key, vals in out.items()}


def missing_node_classes(graph: dict[str, Any], pod_object_info: dict[str, Any] | None) -> list[str]:
    """Class types the graph uses that the pod's /object_info does not expose.

    Returns [] when the pod's schema could not be read (never blocks a job on a
    failed probe).
    """
    if not isinstance(pod_object_info, dict) or not pod_object_info:
        return []
    have = set(pod_object_info.keys())
    return [cls for cls in graph_class_types(graph) if cls not in have]


def resolve_packs_for(classes: list[str]) -> dict[str, str]:
    """Best-effort class_type -> pack git URL map (never invents a URL)."""
    try:
        from backend.custom_node_registry import resolve_class_node_map
        return resolve_class_node_map(list(classes or []))
    except Exception as exc:  # noqa: BLE001 - a failed lookup must not block
        logger.warning("[GraphCheck] Pack lookup failed (%s: %s) — missing nodes will be named without a pack.", type(exc).__name__, exc)
        return {}


def describe_missing_nodes(classes: list[str]) -> str:
    """Plain-English list naming each missing node and, when known, its pack."""
    packs = resolve_packs_for(classes)
    parts: list[str] = []
    for cls in classes:
        url = packs.get(cls)
        if url:
            parts.append(f"{cls} (provided by the pack at {url})")
        else:
            parts.append(f"{cls} (no pack found in the registry — install it with add_custom_node and its git URL)")
    return "; ".join(parts)


def _family_token(text: str) -> str:
    """A coarse architecture token for a model filename or base_model string."""
    blob = (text or "").lower()
    for token in ("minimax", "wan", "ltx", "krea", "flux", "sdxl", "pony", "hunyuan", "cogvideo", "sd15"):
        if token in blob:
            return token
    return ""


def lora_base_mismatches(graph: dict[str, Any], model_library: dict[str, Any] | None) -> list[str]:
    """Warnings for LoRAs whose recorded base model disagrees with the checkpoint.

    Read-only and advisory: it never blocks a run, it only logs. A LoRA with no
    recorded base_model is skipped (unknown, not wrong).
    """
    library = model_library if isinstance(model_library, dict) else {}
    ckpt_files: list[str] = []
    lora_files: list[str] = []
    for node in (graph or {}).values():
        if not isinstance(node, dict):
            continue
        inputs = node.get("inputs") or {}
        for field in ("ckpt_name", "unet_name"):
            value = inputs.get(field)
            if isinstance(value, str) and value.strip():
                ckpt_files.append(value.replace("\\", "/").rsplit("/", 1)[-1].strip())
        for field in ("lora_name", "lora"):
            value = inputs.get(field)
            if isinstance(value, str) and value.strip():
                lora_files.append(value.replace("\\", "/").rsplit("/", 1)[-1].strip())
    ckpt_tokens = {_family_token(f) for f in ckpt_files} - {""}
    if not ckpt_tokens or not lora_files:
        return []
    warnings: list[str] = []
    for lora in sorted(set(lora_files)):
        record = library.get(lora) or {}
        base = str(record.get("base_model") or "").strip()
        if not base:
            continue
        base_token = _family_token(base)
        if base_token and base_token not in ckpt_tokens:
            warnings.append(
                f"LoRA '{lora}' is recorded for base model '{base}' but the selected checkpoint looks like "
                f"{'/'.join(sorted(ckpt_tokens))} — a mismatched LoRA usually renders badly. Verify the base model."
            )
    return warnings

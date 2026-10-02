"""ControlNet (Krea-2 pose) — Stage 4 of the reference-image plan.

VERIFIED LIVE 2026-10-02 (read-only probes, no pods, no money) — AGENTS.md §13:

- A Krea-2 pose ControlNet EXISTS: thedeoxen/Krea-2-pose-controlnet. It is a
  "ControlNet LoRA" (krea2_turbo_openpose_controlnet.safetensors, 228,587,504
  bytes ~ 218 MB, HEAD HTTP 200) that loads through LoraLoaderModelOnly.
- Its own ComfyUI workflow (krea2_controlnet_pose.json, fetched and read) shows
  the EXACT graph, and the node input names were read from the packs' sources:
    * comfyui_controlnet_aux (Fannovel16) — DWPreprocessor (class
      DWPose_Preprocessor): inputs image, detect_hand, detect_body,
      detect_face, resolution, bbox_detector, pose_estimator,
      scale_stick_for_xinsr_cn.
    * ostris/comfyui-krea2-ostris-edit — Krea2OstrisEditModelPatch
      (inputs: model, kv_cache) and TextEncodeKrea2OstrisEdit
      (inputs: clip, prompt, optional vae/image1/image2/image3).
    * FluxKontextMultiReferenceLatentMethod (input: conditioning),
      FluxKontextImageScale (input: image) and GetImageSize (input: image)
      are ComfyUI-native nodes used by the example graph.
- The example graph: UNETLoader -> Krea2OstrisEditModelPatch -> LoraLoaderModelOnly
  (the control LoRA) -> KSampler; the control image goes
  LoadImage -> DWPreprocessor -> FluxKontextImageScale -> TextEncodeKrea2OstrisEdit
  (positive + negative) -> FluxKontextMultiReferenceLatentMethod -> KSampler;
  GetImageSize sets the latent size from the control image.

The pose ControlNet is EXPERIMENTAL in this app (it needs two extra node packs
and downloads its own detector models on first use). It is offered as an
explicit user choice, never applied automatically.

All log messages are prefixed [ControlNet] and written in plain English.
"""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("ControlNet")

# ---- VERIFIED identifiers (see the module docstring) ----
CONTROL_LORA_FILENAME = "krea2_turbo_openpose_controlnet.safetensors"
CONTROL_LORA_URL = (
    "https://huggingface.co/thedeoxen/Krea-2-pose-controlnet/resolve/main/"
    "krea2_turbo_openpose_controlnet.safetensors"
)
CONTROL_LORA_SIZE_MB = 228587504 / (1024.0 * 1024.0)

CONTROLNET_AUX_PACK_URL = "https://github.com/Fannovel16/comfyui_controlnet_aux"
KREA2_OSTRIS_EDIT_PACK_URL = "https://github.com/ostris/comfyui-krea2-ostris-edit"

# The control LoRA lives in models/loras (LoraLoaderModelOnly reads it there).
CONTROL_LORA_TYPE = "loras"

# DWPreprocessor defaults (from the example workflow's own widget values).
DWPOSE_DEFAULTS: dict[str, Any] = {
    "detect_hand": "enable",
    "detect_body": "enable",
    "detect_face": "enable",
    "resolution": 512,
    "bbox_detector": "yolox_l.onnx",
    "pose_estimator": "dw-ll_ucoco_384_bs5.torchscript.pt",
    "scale_stick_for_xinsr_cn": "disable",
}


def control_models() -> list[dict[str, str]]:
    """The control LoRA as a launch/job model entry (downloads to models/loras)."""
    return [{
        "type": CONTROL_LORA_TYPE,
        "url": CONTROL_LORA_URL,
        "filename": CONTROL_LORA_FILENAME,
    }]


def control_custom_nodes() -> list[str]:
    """The git URLs the pod bootstrap must clone for the pose ControlNet."""
    return [CONTROLNET_AUX_PACK_URL, KREA2_OSTRIS_EDIT_PACK_URL]


def graph_needs_control(graph: dict[str, Any]) -> bool:
    """True when a workflow graph contains the Krea-2 control nodes."""
    for node in (graph or {}).values():
        if isinstance(node, dict) and node.get("class_type") in (
            "Krea2OstrisEditModelPatch", "TextEncodeKrea2OstrisEdit", "DWPreprocessor",
        ):
            return True
    return False


def augment_launch_for_control(
    models: list[dict[str, Any]],
    custom_nodes: list[str],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Add the control LoRA + node packs to a launch set (idempotent)."""
    models = list(models or [])
    custom_nodes = list(custom_nodes or [])
    have = {(str(m.get("type")), str(m.get("filename"))) for m in models}
    for cm in control_models():
        if (cm["type"], cm["filename"]) not in have:
            models.append(dict(cm))
            logger.info("[ControlNet] Added %s (%.0f MB) to the launch downloads.", cm["filename"], CONTROL_LORA_SIZE_MB)
    for url in control_custom_nodes():
        if url not in custom_nodes:
            custom_nodes.append(url)
            logger.info("[ControlNet] Added node pack %s to the launch custom nodes.", url.rsplit("/", 1)[-1])
    return models, custom_nodes
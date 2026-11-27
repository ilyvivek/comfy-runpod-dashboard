"""Face swap (ReActor) — the verified constants + helpers for Stage 2 of the
reference-image plan (plans/reference_image_and_identity_plan.md).

Every identifier here was VERIFIED LIVE on 2026-10-02 (read-only HTTP probes,
no pods, no money) before being written down — AGENTS.md rule 13 (never invent
external identifiers):

- Node pack: https://github.com/Gourieff/ComfyUI-ReActor (GitHub API HTTP 200,
  1372 stars, default branch "main"). Its main node class_type is
  "ReActorFaceSwap" (read from the repo's nodes.py NODE_CLASS_MAPPINGS).
- reswapper_256.onnx: https://huggingface.co/datasets/Gourieff/ReActor/resolve/main/models/inswapper_128.onnx
  (HEAD HTTP 200, 554,253,681 bytes ~ 529 MB) -> ComfyUI/models/insightface/
- buffalo_l.zip (the insightface face-DETECTION models): https://huggingface.co/datasets/Gourieff/ReActor/resolve/main/models/buffalo_l.zip
  (HEAD HTTP 200, 288,621,354 bytes ~ 275 MB) -> unzipped into
  ComfyUI/models/insightface/models/buffalo_l (the path ReActor's README
  documents; the bootstrap unzips it after the downloads).
- The pack's own requirements.txt OMITS onnxruntime (which its nodes.py imports),
  and the pack ships no face-restore model, so the bootstrap installs onnxruntime
  and downloads a face-restore model explicitly — see FACE_SWAP_EXTRA_PIP and
  RESTORE_MODEL_NAME below.

The face swap is a POST-process on the FINISHED image: the generated picture
and the reference face picture both go into one ReActorFaceSwap node, and the
swapped result is what gets saved. It works with ANY diffusion model (it does
not care which model made the image).

All log messages are prefixed [FaceSwap] and written in plain English.
"""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("FaceSwap")

# ---- VERIFIED identifiers (see the module docstring) ----

REACTOR_PACK_URL = "https://github.com/Gourieff/ComfyUI-ReActor"
REACTOR_PACK_NAME = "ComfyUI-ReActor"

FACE_SWAP_CLASS = "ReActorFaceSwap"
# reswapper_256 (user decision 2026-11-26): the 256-px swap model — DOUBLE the
# resolution of inswapper_128, so the pasted face carries far more detail. The
# inswapper_128 swap was the detail ceiling (the restore could only sharpen it).
# Same folder as before (models/insightface/). Verified live on the ReActor HF
# dataset: reswapper_256.onnx, 554,298,280 bytes.
SWAP_MODEL_NAME = "reswapper_256.onnx"

INSWAPPER_URL = (
    "https://huggingface.co/datasets/Gourieff/ReActor/resolve/main/models/reswapper_256.onnx"
)
INSWAPPER_SIZE_MB = 554298280 / (1024.0 * 1024.0)

BUFFALO_URL = (
    "https://huggingface.co/datasets/Gourieff/ReActor/resolve/main/models/buffalo_l.zip"
)
BUFFALO_SIZE_MB = 288621354 / (1024.0 * 1024.0)

# The ComfyUI models subfolder both files land in (the bootstrap downloads a
# model to models/<type>/<filename>, so type == folder name).
FACE_MODEL_TYPE = "insightface"
# reswapper/hyperswap swap models live in their OWN folders — verified in ReActor's
# scripts/reactor_swapper.py: insightface_path = models/insightface, reswapper_path =
# models/reswapper, hyperswap_path = models/hyperswap. Putting the 256-px swap in the
# insightface folder makes the swap node fail with "Model file not found:
# /ComfyUI/models/reswapper/reswapper_256.onnx" (seen live 2026-11-26).
RESWAPPER_MODEL_TYPE = "reswapper"

# ---- Runtime pip deps the pack's OWN requirements.txt forgets (verified 2026-11-26) ----
# ReActor's requirements.txt lists albumentations, onnx, opencv-python, numpy,
# segment_anything, ultralytics and colour-science — but NOT onnxruntime, which its
# nodes.py imports at line 10 (its vendored reactor_core needs no insightface). With
# no onnxruntime the pack fails to import, ReActorFaceSwap never registers, and every
# face-swap job 409s ("ComfyUI is missing ReActorFaceSwap") — seen live 2026-11-26.
# The pod bootstrap installs these explicitly AFTER the pack's own requirements.
FACE_SWAP_EXTRA_PIP = ["onnxruntime-gpu"]
FACE_SWAP_EXTRA_PIP_FALLBACK = ["onnxruntime"]

# ---- Face restore (fixes the soft swap, user request 2026-11-26) ----
# ReActor's swap pastes the source face back at its model resolution, so a swapped
# face is SOFT at the app's 2048-wide outputs. ReActor runs a face-restore model over
# the swapped face to sharpen it; with "none" the face stays soft. We use CodeFormer,
# NOT GFPGAN: GFPGAN over-smooths the skin (it erased the freckles and pores the user
# wants — seen live 2026-11-26). CodeFormer keeps far more skin texture at a moderate
# `codeformer_weight`. The file must be on the pod, so the bootstrap downloads it to
# models/facerestore_models/ (the folder ReActor reads).
RESTORE_MODEL_NAME = "codeformer-v0.1.0.pth"
RESTORE_MODEL_URL = (
    "https://huggingface.co/datasets/Gourieff/ReActor/resolve/main/models/facerestore_models/codeformer-v0.1.0.pth"
)
RESTORE_MODEL_SIZE_MB = 376637898 / (1024.0 * 1024.0)
FACE_RESTORE_FOLDER = "facerestore_models"


def face_swap_models() -> list[dict[str, str]]:
    """The face-swap model files as launch/job model entries.

    The bootstrap downloads each entry to models/<type>/<filename>, so the swap
    files land in models/insightface/ where ReActor reads them, and the face-restore
    model lands in models/facerestore_models/ (the folder ReActor reads it from).
    """
    return [
        {
            "type": RESWAPPER_MODEL_TYPE,
            "url": INSWAPPER_URL,
            "filename": SWAP_MODEL_NAME,
        },
        {
            "type": FACE_MODEL_TYPE,
            "url": BUFFALO_URL,
            "filename": "buffalo_l.zip",
        },
        {
            "type": FACE_RESTORE_FOLDER,
            "url": RESTORE_MODEL_URL,
            "filename": RESTORE_MODEL_NAME,
        },
    ]


def face_swap_custom_nodes() -> list[str]:
    """The git URL(s) the pod bootstrap must clone for the face swap."""
    return [REACTOR_PACK_URL]


def graph_needs_face_swap(graph: dict[str, Any]) -> bool:
    """True when a workflow graph contains the ReActor face-swap node."""
    for node in (graph or {}).values():
        if isinstance(node, dict) and node.get("class_type") == FACE_SWAP_CLASS:
            return True
    return False


def augment_launch_for_face_swap(
    models: list[dict[str, Any]],
    custom_nodes: list[str],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Add the face-swap models + node pack to a launch set (idempotent).

    Called wherever a pod is launched and a face swap is in play, so the
    bootstrap downloads the two face files and clones the ReActor pack at
    boot (instead of a slow live-download after the pod is up).
    """
    models = list(models or [])
    custom_nodes = list(custom_nodes or [])
    have = {(str(m.get("type")), str(m.get("filename"))) for m in models}
    for fm in face_swap_models():
        key = (fm["type"], fm["filename"])
        if key not in have:
            models.append(dict(fm))
            logger.info("[FaceSwap] Added %s (%.0f MB) to the launch downloads.", fm["filename"], INSWAPPER_SIZE_MB if fm["filename"] == SWAP_MODEL_NAME else BUFFALO_SIZE_MB)
    if REACTOR_PACK_URL not in custom_nodes:
        custom_nodes.append(REACTOR_PACK_URL)
        logger.info("[FaceSwap] Added the ReActor node pack to the launch custom nodes.")
    return models, custom_nodes
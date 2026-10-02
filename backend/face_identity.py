"""Face identity — put SPECIFIC REAL PEOPLE into a generated image.

USER REQUEST (2026-10-02): "Can I create images with other people? Can I use my own body
in images?" The audit found the gap: the app could swap ONE face, so two specific real
people could never appear in the same picture, and there was no way to say "this is MY
face" other than the single-swap chip.

WHAT THIS DOES
--------------
A generation can now carry a LIST of identity pictures instead of a single face
reference. The workflow builder chains one face swap per identity, and each swap is
told WHICH face in the generated image to replace (the swap node's `input_faces_index`
input, read from the face-swap pack's own nodes.py on 2026-10-02). Identity #1 lands
on face slot 0, identity #2 on face slot 1, and so on — which is how TWO real people end
up in one picture.

Because the swap is a post-process on the finished image, it works with EVERY diffusion
model the app has, including Krea-2 (the app's gold standard), and it adds NO download to
the pod boot: the face files and the node pack are already installed for the existing
single face swap. See backend/face_swap.py for those verified constants.

WHY A CHAIN OF FACE SWAPS AND NOT AN IDENTITY-INJECTION PLUGIN
--------------------------------------------------------------
The IPAdapter FaceID approach (cubiq/ComfyUI_IPAdapter_plus, node IPAdapterFaceID) was
investigated and REJECTED on 2026-10-02. Verified reasons:
  1. Its face weights only run on SD1.5 and SDXL models. They cannot run on Krea-2, which
     is the app's best model — so every "use my own face" image would have to be forced
     onto the weaker SDXL checkpoints.
  2. It needs a 2.4 GB CLIP vision encoder downloaded onto every pod, slowing every boot.
The face-swap chain has neither problem.

KNOWN LIMITS (real, not bugs)
-----------------------------
- The chain reproduces FACES, not bodies. For a recurring BODY use a trained person LoRA
  (backend/lora_training.py) or a body type (backend/body_types.py).
- Two people in one image also depends on the base model drawing two separate bodies at
  all. The AI-facing rules in the Tier 0 prompt cover this (one head, two arms, two legs
  per person; a merged body is a failed result to be re-run), not a hardcoded guard —
  AGENTS.md rule 21 forbids app-side guards that second-guess the AI.

All log messages are prefixed [FaceIdentity] and written in plain English.
"""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("FaceIdentity")

# The most people one generation may carry. Each identity adds one face-swap node to the
# graph, and each swap is a real image-to-image pass on the pod, so this is capped to keep
# a single job from becoming absurdly slow.
MAX_IDENTITIES = 4

# The plain-English name of the reference-chip mode that uses this feature.
IDENTITY_MODE = "person"
IDENTITY_MODE_LABEL = "Use these people"


def normalize_identities(raw: Any) -> list[str]:
    """Turn whatever the UI / the AI sent into an ordered list of stored filenames.

    Accepts, in order of preference:
      - a list of filenames                       ["a.jpg", "b.jpg"]
      - a list of objects with a "filename" key   [{"filename": "a.jpg"}]
      - a single filename string                  "a.jpg"
      - a comma-separated string                  "a.jpg, b.jpg"

    Blank entries are dropped, duplicates are removed (the first mention wins so the
    face-slot order stays stable), and the list is capped at MAX_IDENTITIES. Returns an
    empty list when nothing usable was given. Never raises — a malformed value simply
    yields no identities, and the reason is logged in plain English.
    """
    items: list[Any] = []
    if raw is None:
        items = []
    elif isinstance(raw, str):
        items = [part.strip() for part in raw.split(",")]
    elif isinstance(raw, dict):
        # A single object, or a mapping of slot -> filename.
        if raw.get("filename"):
            items = [str(raw["filename"])]
        else:
            items = [str(v) for v in raw.values()]
    elif isinstance(raw, (list, tuple)):
        for entry in raw:
            if isinstance(entry, dict):
                name = entry.get("filename") or entry.get("image") or entry.get("name") or ""
                items.append(str(name))
            elif isinstance(entry, str):
                # A single entry may itself be "a.jpg,b.jpg".
                items.extend(part.strip() for part in entry.split(","))
            else:
                items.append(str(entry))
    else:
        items = [str(raw)]

    out: list[str] = []
    for name in items:
        cleaned = str(name or "").strip()
        if not cleaned:
            continue
        if cleaned in out:
            logger.info(
                "[FaceIdentity] Ignored duplicate identity picture '%s' (it is already in the list as face slot %d).",
                cleaned, out.index(cleaned),
            )
            continue
        out.append(cleaned)

    if len(out) > MAX_IDENTITIES:
        logger.warning(
            "[FaceIdentity] Too many identity pictures: got %d, using only the first %d (the rest were dropped so the job stays fast). Full list: %s",
            len(out), MAX_IDENTITIES, ", ".join(out),
        )
        out = out[:MAX_IDENTITIES]

    if out:
        logger.info(
            "[FaceIdentity] %d identity picture(s) for this generation — face slot %d goes to '%s'%s.",
            len(out), 0, out[0],
            "".join(f", face slot {i} goes to '{n}'" for i, n in enumerate(out) if i),
        )
    else:
        logger.info("[FaceIdentity] No identity pictures requested for this generation.")
    return out


def identity_models() -> list[dict[str, str]]:
    """The face model files an identity generation needs (the swap models).

    These are exactly the files the single face swap already installs, so an identity
    generation adds nothing new to the pod.
    """
    from backend.face_swap import face_swap_models
    return face_swap_models()


def identity_custom_nodes() -> list[str]:
    """The node pack(s) an identity generation needs (the swap pack)."""
    from backend.face_swap import face_swap_custom_nodes
    return face_swap_custom_nodes()


def augment_launch_for_identity(
    models: list[dict[str, Any]],
    custom_nodes: list[str],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Add the face files + node pack to a launch set (idempotent).

    Same contract as the single face swap's helper — this just gives the identity feature
    its own name so the intent is readable at the call site.
    """
    from backend.face_swap import augment_launch_for_face_swap
    models, custom_nodes = augment_launch_for_face_swap(models, custom_nodes)
    logger.info(
        "[FaceIdentity] Identity generation: the pod will have the face-swap files and node pack ready at boot.",
    )
    return models, custom_nodes


def graph_identity_count(graph: dict[str, Any]) -> int:
    """How many face-swap nodes the graph has (= how many identity people it places)."""
    from backend.face_swap import FACE_SWAP_CLASS
    return sum(
        1 for node in (graph or {}).values()
        if isinstance(node, dict) and node.get("class_type") == FACE_SWAP_CLASS
    )


def graph_needs_identity(graph: dict[str, Any]) -> bool:
    """True when the graph places at least one real person's face."""
    return graph_identity_count(graph) >= 1


def describe_identities(identities: list[str]) -> str:
    """One plain-English line naming who is being placed in the image.

    Used by the logs and shown to the user, so it never contains anything but filenames
    and the slot each one lands on.
    """
    names = [str(n) for n in (identities or []) if str(n or "").strip()]
    if not names:
        return "no real person's face is placed in this image"
    if len(names) == 1:
        return f"the face of '{names[0]}' is placed on the person in this image"
    parts = ", ".join(f"'{n}' goes on face {i + 1}" for i, n in enumerate(names))
    return f"{len(names)} real people are placed in this image: {parts}"

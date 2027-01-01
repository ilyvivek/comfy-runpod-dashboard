"""Recipe Library — the user's manual database of proven generation recipes.

A "recipe" is everything needed to reproduce (and remix) one good image:
which workflow to run, which models/LoRAs to download, and the exact settings
(prompt, negative prompt, sampler, steps, CFG, resolution).

Storage (user-approved design, 2026-08-26): ONE JSON file next to the exe
(like model_tracking.json) with THREE linked collections so nothing repeats:

  models    — every resource stored ONCE (filename, type, download link).
              The same popular LoRA appears in many recipes; storing it once
              means one link fix repairs every recipe that uses it.
  workflows — each ComfyUI graph stored ONCE (the executable API-format graph
              plus the custom node packs it requires). Many recipes share one
              workflow.
  recipes   — one per imported image: which workflow + which models (by
              filename) + the settings that made it unique.

IMPORT: the user drops a civitai-red PNG into the dashboard. The PNG's
embedded ComfyUI metadata (see image_metadata.py) is parsed into a DRAFT:
everything extractable is pre-filled, and anything missing (usually download
links for civitai-hosted LoRAs — verified 2026-08-26 that the PNG does NOT
carry them) is flagged for the user to paste in. Nothing is saved until the
user confirms the draft.

AI ACCESS IS READ-ONLY (user mandate): the assistant may only read the
compact catalog (catalog_for_assistant); there is deliberately NO write path
exposed to it.

All log messages are prefixed [RecipeLib] and written in plain English.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import sys
import threading
import time
from pathlib import Path
from typing import Any

from backend.image_metadata import _read_png_text_chunks

logger = logging.getLogger("RecipeLib")

# Video containers civitai-red serves (verified 2026-08-26: MP4s carry the
# SAME ComfyUI prompt-graph JSON as PNGs, inside a 'data' metadata atom).
VIDEO_EXTENSIONS = (".mp4", ".mov", ".m4v")

LIBRARY_FILENAME = "recipe_library.json"

# DEFAULT IMAGE SETTINGS (user decision 2026-11-27): the ONE fixed set the app
# uses whenever a generation's params omit steps/cfg/sampler/scheduler — the
# user's Krea-2 turbo preset. Replaces the old Flux-era generic 28/7.0/
# dpmpp_2m/karras, which rendered badly and slowly on a turbo model (CFG must be
# 1). Used by the fresh-workflow build (main.py), the build_workflow action, and
# the enqueue_generation settings fill (agent_loop.py).
DEFAULT_IMAGE_SETTINGS: dict[str, Any] = {
    "steps": 12,
    "cfg": 1.0,
    "sampler": "euler",
    "scheduler": "simple",
}

# Folder (next to the exe / project root) where imported recipe SOURCE images
# are stored so a recipe can always show the image it came from (user mandate
# 2026-08-28). Kept out of the library JSON so the JSON stays small and the
# images are served as static files.
RECIPE_SOURCES_DIRNAME = "recipe_sources"


# ------------------------------------------------------------------ metadata readers

def _read_mp4_comfy_chunks(path: Path) -> dict[str, str]:
    """Extract ComfyUI JSON blobs embedded in an MP4/MOV container.

    Verified live 2026-08-26 with civitai-red downloads: ComfyUI video nodes
    (e.g. SaveVideo) write the SAME 'prompt' graph JSON — and sometimes the
    'workflow' JSON — into an MP4 metadata atom that starts with the bytes
    b'data' + 8 bytes + '{'. This scanner finds every such blob and classifies
    it: values with 'class_type' -> 'prompt'; objects with 'last_node_id' ->
    'workflow'. Returns {} when the video carries no ComfyUI metadata.
    """
    try:
        raw = path.read_bytes()
    except OSError as exc:
        logger.warning("[RecipeLib] Could not read %s: %s.", path, exc)
        return {}

    chunks: dict[str, str] = {}
    decoder = json.JSONDecoder()
    marker = b"data\x00\x00\x00\x01\x00\x00\x00\x00{"
    pos = 0
    while True:
        idx = raw.find(marker, pos)
        if idx < 0:
            break
        brace = idx + len(marker) - 1  # position of the '{'
        # Decode as much text as needed; raw_decode stops at the JSON's end.
        window = raw[brace:brace + 20_000_000].decode("utf-8", "replace")
        try:
            obj, _ = decoder.raw_decode(window)
        except json.JSONDecodeError:
            obj = None
        if isinstance(obj, dict):
            if any(isinstance(v, dict) and "class_type" in v for v in obj.values()):
                chunks.setdefault("prompt", json.dumps(obj))
            elif "last_node_id" in obj or "nodes" in obj:
                chunks.setdefault("workflow", json.dumps(obj))
        pos = idx + len(marker)
    return chunks


def _read_comfy_chunks(path: Path) -> dict[str, str]:
    """Read ComfyUI metadata from a PNG (tEXt chunks) or an MP4 (data atoms)."""
    if path.suffix.lower() in VIDEO_EXTENSIONS:
        return _read_mp4_comfy_chunks(path)
    return _read_png_text_chunks(path)

# File extensions that mark a resource the pod must download.
MODEL_EXTENSIONS = (".safetensors", ".ckpt", ".pt", ".pth", ".gguf", ".bin")

# Node classes that FINISH a graph — tracing starts from these. Video graphs
# end in SaveVideo / VHS_VideoCombine instead of SaveImage (seen live in the
# civitai-red MP4s, 2026-08-26).
OUTPUT_NODE_MARKERS = ("saveimage", "image save", "saveimagewebapi", "previewimage", "savevideo", "videocombine")

# Loader node classes we recognise, mapped to the pod folder name.
LOADER_CLASS_TYPES: dict[str, str] = {
    "CheckpointLoaderSimple": "checkpoints",
    "CheckpointLoader": "checkpoints",
    "UNETLoader": "diffusion_models",
    "UnetLoaderGGUF": "diffusion_models",
    "CLIPLoader": "text_encoders",
    "CLIPVisionLoader": "clip_vision",
    "VAELoader": "vae",
    "LoraLoader": "loras",
    "LoraLoaderModelOnly": "loras",
    "ControlNetLoader": "controlnet",
    "UpscaleModelLoader": "upscale_models",
}


# ------------------------------------------------------------------ storage

def _library_path() -> Path:
    """Locate the library file in the ONE data store (user mandate 2026-09-25).

    Frozen: next to the exe. Source: the project's dist/ folder — the SAME
    store the packaged exe uses, never a duplicate project-root copy.
    """
    from backend.data_paths import data_file
    return data_file(LIBRARY_FILENAME)


def _sources_dir() -> Path:
    """Folder where imported recipe SOURCE images are stored (the ONE data store)."""
    from backend.data_paths import data_dir
    d = data_dir() / RECIPE_SOURCES_DIRNAME
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.warning("[RecipeLib] Could not create recipe sources dir %s: %s", d, exc)
    return d


def save_source_image(raw: bytes, original_name: str) -> str:
    """Persist an imported recipe's source image and return its stored filename.

    The file is saved as <timestamp>_<sanitized-original> so same-day imports
    can never collide. Returns the stored basename ('' on failure). The stored
    file is served by the backend at /recipe_sources/<name>.
    """
    import re as _re

    safe = _re.sub(r"[^A-Za-z0-9._-]", "_", Path(original_name or "source").name)
    stored = f"{int(time.time())}_{safe}"
    try:
        (_sources_dir() / stored).write_bytes(raw)
        logger.info("[RecipeLib] Saved recipe source image -> %s (%d bytes).", stored, len(raw))
        return stored
    except OSError as exc:
        logger.error("[RecipeLib] Could not save recipe source image %s: %s", stored, exc)
        return ""


def _empty_store() -> dict[str, Any]:
    return {"models": {}, "workflows": {}, "recipes": {}}


# ---------------------------------------------------- built-in motion recipes
# Long-form 9 (2026-12-22): Wan 2.2 motion LoRAs shipped as ready-made recipes.
# Each pair is a HIGH-noise + LOW-noise file; the backend routes them by the
# words "high"/"low" in the filename, so every file is saved under a name that
# contains high_noise / low_noise (the model record's "filename" is what the pod
# saves the download as - aria2c -o). URLs were HEAD-verified 2026-12-22.
_BUILTIN_MOTION_MODELS: list[dict[str, Any]] = [
    {"filename": "wan22_i2v_physalign_high_noise.safetensors",
     "url": "https://huggingface.co/yrlyrl/wan2.2-i2v-a14b-physalign-lora/resolve/main/high_noise_expert/pytorch_lora_weights.safetensors",
     "size_mb": 585.1, "base_model": "Wan Video 2.2 I2V-A14B",
     "notes": "PhysAlign physics-motion LoRA, high-noise expert. diffusers/PEFT format - ComfyUI load not yet verified (test in the final pass)."},
    {"filename": "wan22_i2v_physalign_low_noise.safetensors",
     "url": "https://huggingface.co/yrlyrl/wan2.2-i2v-a14b-physalign-lora/resolve/main/low_noise_expert/pytorch_lora_weights.safetensors",
     "size_mb": 585.1, "base_model": "Wan Video 2.2 I2V-A14B",
     "notes": "PhysAlign physics-motion LoRA, low-noise expert. diffusers/PEFT format - ComfyUI load not yet verified (test in the final pass)."},
    {"filename": "wan22_i2v_wiggle_redmond_high_noise.safetensors",
     "url": "https://huggingface.co/artificialguybr/Wiggle-Redmond-WAN2-I2V-14B/resolve/main/%5BWAN2.2%5DWiggle_Redmond_high_noise.safetensors",
     "size_mb": 146.3, "base_model": "Wan Video 2.2 I2V-A14B",
     "notes": "Wiggle Redmond motion LoRA, high-noise. Trigger word: Wiggle."},
    {"filename": "wan22_i2v_wiggle_redmond_low_noise.safetensors",
     "url": "https://huggingface.co/artificialguybr/Wiggle-Redmond-WAN2-I2V-14B/resolve/main/%5BWAN2.2%5DWiggle_Redmond_low_noise.safetensors",
     "size_mb": 146.3, "base_model": "Wan Video 2.2 I2V-A14B",
     "notes": "Wiggle Redmond motion LoRA, low-noise. Trigger word: Wiggle."},
    {"filename": "wan2.2_i2v_A14b_high_noise_lora_rank64_lightx2v_4step_1022.safetensors",
     "url": "https://huggingface.co/lightx2v/Wan2.2-Distill-Loras/resolve/main/wan2.2_i2v_A14b_high_noise_lora_rank64_lightx2v_4step_1022.safetensors",
     "size_mb": 605.3, "base_model": "Wan Video 2.2 I2V-A14B",
     "notes": "LightX2V 1022 4-step speed LoRA, high-noise. Use steps 4, cfg 1.0."},
    {"filename": "wan2.2_i2v_A14b_low_noise_lora_rank64_lightx2v_4step_1022.safetensors",
     "url": "https://huggingface.co/lightx2v/Wan2.2-Distill-Loras/resolve/main/wan2.2_i2v_A14b_low_noise_lora_rank64_lightx2v_4step_1022.safetensors",
     "size_mb": 705.2, "base_model": "Wan Video 2.2 I2V-A14B",
     "notes": "LightX2V 1022 4-step speed LoRA, low-noise. Use steps 4, cfg 1.0."},
    {"filename": "wan22_t2v_jiggle_high_noise.safetensors",
     "url": "https://civitai.com/api/download/models/2315167",
     "size_mb": 146.4, "base_model": "Wan Video 2.2 T2V-A14B",
     "notes": "Jiggle motion LoRA (Civitai model 1946769), high-noise, text-to-video only. Trigger word: wxlkey."},
    {"filename": "wan22_t2v_jiggle_low_noise.safetensors",
     "url": "https://civitai.com/api/download/models/2315187",
     "size_mb": 146.4, "base_model": "Wan Video 2.2 T2V-A14B",
     "notes": "Jiggle motion LoRA (Civitai model 1946769), low-noise, text-to-video only. Trigger word: wxlkey."},
]

_BUILTIN_MOTION_RECIPES: list[dict[str, Any]] = [
    {"id": "rc_builtin_wan22_physics", "name": "Wan 2.2 Physics (PhysAlign + speed)",
     "files": ["wan22_i2v_physalign_high_noise.safetensors", "wan22_i2v_physalign_low_noise.safetensors",
               "wan2.2_i2v_A14b_high_noise_lora_rank64_lightx2v_4step_1022.safetensors",
               "wan2.2_i2v_A14b_low_noise_lora_rank64_lightx2v_4step_1022.safetensors"],
     "notes": "Image-to-video. PhysAlign (high+low pair) improves body physics and motion; LightX2V 1022 (high+low pair) is the 4-step speed LoRA (steps 4, cfg 1.0). No trigger word. Always load both the high and the low file."},
    {"id": "rc_builtin_wan22_wiggle", "name": "Wan 2.2 Wiggle motion (+ speed)",
     "files": ["wan22_i2v_wiggle_redmond_high_noise.safetensors", "wan22_i2v_wiggle_redmond_low_noise.safetensors",
               "wan2.2_i2v_A14b_high_noise_lora_rank64_lightx2v_4step_1022.safetensors",
               "wan2.2_i2v_A14b_low_noise_lora_rank64_lightx2v_4step_1022.safetensors"],
     "notes": "Image-to-video. Wiggle Redmond (high+low pair) adds wiggle/jiggle body motion; trigger word: Wiggle. LightX2V 1022 pair is the 4-step speed LoRA (steps 4, cfg 1.0). Always load both the high and the low file."},
    {"id": "rc_builtin_wan22_jiggle_t2v", "name": "Wan 2.2 Jiggle (T2V)",
     "files": ["wan22_t2v_jiggle_high_noise.safetensors", "wan22_t2v_jiggle_low_noise.safetensors"],
     "notes": "Text-to-video ONLY. Jiggle (high+low pair) adds jiggle body motion; trigger word: wxlkey. Always load both the high and the low file."},
]


def _seed_builtin_motion_recipes(data: dict[str, Any]) -> bool:
    """Add the built-in motion models/recipes that are MISSING. Never overwrites
    anything already in the library. Returns True when something was added."""
    changed = False
    now = time.time()
    models = data.setdefault("models", {})
    recipes = data.setdefault("recipes", {})
    for m in _BUILTIN_MOTION_MODELS:
        if m["filename"] in models:
            continue
        models[m["filename"]] = {
            "filename": m["filename"], "type": "loras", "url": m["url"], "url_status": "verified",
            "size_mb": m["size_mb"], "base_model": m["base_model"], "directory": "",
            "notes": m["notes"], "added_ts": now, "updated_ts": now,
        }
        changed = True
        logger.info("[RecipeLibrary] seeded built-in motion model %s", m["filename"])
    for r in _BUILTIN_MOTION_RECIPES:
        if r["id"] in recipes:
            logger.info("[RecipeLibrary] built-in motion recipe %s already present", r["id"])
            continue
        recipes[r["id"]] = {
            "id": r["id"], "name": r["name"], "workflow_id": "",
            "models": [{"filename": f, "type": "loras"} for f in r["files"]],
            "prompt": "", "negative_prompt": "", "wildcard": "", "settings": {},
            "extra_prompts": [], "personal_notes": r["notes"], "custom_nodes": [],
            "missing_links": [], "source_png": "", "source_image": "", "source_image_url": "",
            "added_ts": now, "updated_ts": now,
        }
        changed = True
        logger.info("[RecipeLibrary] seeded built-in motion recipe %s", r["id"])
    return changed


_MOTION_SEEDED = False


def load_library() -> dict[str, Any]:
    """Read the library file; return an empty store if missing/corrupt."""
    path = _library_path()
    if not path.exists():
        return _empty_store()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return _empty_store()
        base = _empty_store()
        base.update(data)
        for key in ("models", "workflows", "recipes"):
            base.setdefault(key, {})
        global _MOTION_SEEDED
        if not _MOTION_SEEDED:
            _MOTION_SEEDED = True  # set first: save_library never calls load_library, but stay safe
            try:
                if _seed_builtin_motion_recipes(base):
                    save_library(base)
            except Exception as exc:  # seeding must never break loading
                logger.warning("[RecipeLibrary] built-in motion seeding failed: %s", exc)
        return base
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("[RecipeLib] Could not read %s (%s) — starting empty.", path, exc)
        return _empty_store()


def save_library(data: dict[str, Any]) -> None:
    """Write the library store to disk (write temp file, then rename)."""
    path = _library_path()
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
        logger.info("[RecipeLib] Saved library: %d model(s), %d workflow(s), %d recipe(s) -> %s",
                    len(data.get("models", {})), len(data.get("workflows", {})),
                    len(data.get("recipes", {})), path)
    except OSError as exc:
        logger.error("[RecipeLib] Could not write %s: %s", path, exc)


# ------------------------------------------------------------- graph tracing

def _reachable_node_ids(graph: dict[str, Any]) -> set[str]:
    """Trace the ACTIVE graph backward from its output nodes.

    UI workflows often contain leftover disconnected nodes (verified live
    2026-08-26: an unused LTX GGUF loader). Downloading models for those
    would waste pod time and money, so we keep only nodes reachable from a
    save/preview node through input links. Link values look like ["12", 0].
    """
    nodes: dict[str, dict[str, Any]] = {}
    for nid, node in graph.items():
        nodes[str(nid)] = node if isinstance(node, dict) else {}

    outputs = [
        nid for nid, node in nodes.items()
        if any(marker in str(node.get("class_type", "")).lower() for marker in OUTPUT_NODE_MARKERS)
    ]
    if not outputs:
        # No recognised output node — fall back to EVERYTHING so we never
        # silently drop a genuinely-used resource.
        logger.warning("[RecipeLib] No SaveImage-style node found in the graph — using all %d node(s).", len(nodes))
        return set(nodes.keys())

    seen: set[str] = set()
    stack = list(outputs)
    while stack:
        nid = stack.pop()
        if nid in seen or nid not in nodes:
            continue
        seen.add(nid)
        for value in (nodes[nid].get("inputs") or {}).values():
            if isinstance(value, list) and value and isinstance(value[0], (str, int)):
                stack.append(str(value[0]))
    dropped = set(nodes.keys()) - seen
    if dropped:
        logger.info("[RecipeLib] Active-graph trace kept %d node(s); dropped %d disconnected node(s).",
                    len(seen), len(dropped))
    return seen


def _harvest_filenames(value: Any, found: set[str]) -> None:
    """Recursively collect any string that looks like a model filename.

    Custom loader nodes (e.g. rgthree's Power Lora Loader) do not use the
    standard input names, so instead of hardcoding every schema we scan ALL
    inputs for values ending in a model extension. Verified live: this is
    what catches the LoRA list inside Power Lora Loader widgets.
    """
    if isinstance(value, str):
        stripped = value.strip().strip('"')
        if stripped.lower().endswith(MODEL_EXTENSIONS):
            found.add(stripped.replace("\\", "/").split("/")[-1])
    elif isinstance(value, dict):
        for v in value.values():
            _harvest_filenames(v, found)
    elif isinstance(value, list):
        for v in value:
            _harvest_filenames(v, found)


def _extract_resources(graph: dict[str, Any], active_ids: set[str]) -> list[dict[str, Any]]:
    """Pull every downloadable resource out of the active graph.

    Returns a list of {filename, type, loader_node, strength?} — one entry per
    (filename, role). Strengths are captured for LoRA-style nodes.
    """
    resources: dict[tuple[str, str], dict[str, Any]] = {}
    for nid, node in graph.items():
        if str(nid) not in active_ids or not isinstance(node, dict):
            continue
        class_type = str(node.get("class_type", ""))
        inputs = node.get("inputs") or {}

        names: set[str] = set()
        # Standard loaders: read the well-known input name first.
        for key in ("ckpt_name", "unet_name", "clip_name", "vae_name", "lora_name", "model_name"):
            value = inputs.get(key)
            if isinstance(value, str) and value.lower().endswith(MODEL_EXTENSIONS):
                names.add(value.replace("\\", "/").split("/")[-1])
        # Custom loaders: sweep every input for filename-shaped strings.
        _harvest_filenames(inputs, names)

        folder = LOADER_CLASS_TYPES.get(class_type, "")
        if not folder:
            # Unknown loader-ish node: classify by the extension it carries.
            folder = "loras" if any(n.endswith(".gguf") is False for n in names) and "lora" in class_type.lower() else "models"
        if "lora" in class_type.lower():
            folder = "loras"

        strength = None
        for key in ("strength_model", "strength"):
            if isinstance(inputs.get(key), (int, float)):
                strength = inputs[key]
                break

        for filename in names:
            entry = {"filename": filename, "type": folder, "loader_node": class_type}
            if strength is not None and folder == "loras":
                entry["strength"] = strength
            # A later loader wins only if the earlier entry had no folder.
            key = (filename, folder)
            resources.setdefault(key, entry)
    return list(resources.values())


# Input keys that can carry prompt text on ANY node kind (standard text
# encodes, wildcard processors, "Text Multiline" widgets, PromptFinder, etc.).
# Verified live 2026-08-26: PromptFinder carries its text under "prompt".
_TEXT_INPUT_KEYS = ("text", "populated_text", "wildcard_text", "string", "value", "prompt")


def _trace_text(graph: dict[str, Any], start: Any, depth: int = 0) -> str:
    """Walk BACKWARD from a sampler input until a literal text string is found.

    The positive prompt often sits several links away from the sampler
    (sampler -> CLIPTextEncode -> "Text Multiline" node), so a single-node
    lookup misses it (seen live 2026-08-26). Link values look like ["12", 0].
    """
    if depth > 12:  # safety net against cycles
        return ""
    if isinstance(start, str):
        return start.strip() if not start.lower().endswith(MODEL_EXTENSIONS) else ""
    if isinstance(start, list) and start and isinstance(start[0], (str, int)):
        node = graph.get(str(start[0]))
        if not isinstance(node, dict):
            return ""
        # ZEROED NEGATIVE (seen live 2026-08-26 in a Krea2 turbo workflow):
        # ConditioningZeroOut deliberately produces an EMPTY negative. Stop
        # here — do NOT follow its conditioning link, or the positive prompt
        # would be wrongly recorded as the negative prompt too.
        if str(node.get("class_type", "")) == "ConditioningZeroOut":
            return ""
        inputs = node.get("inputs") or {}
        for key in _TEXT_INPUT_KEYS:
            value = inputs.get(key)
            if isinstance(value, str) and value.strip():
                text = value.strip()
                if not text.lower().endswith(MODEL_EXTENSIONS):
                    return text
        # No literal text on this node — follow its string-shaped links.
        for value in inputs.values():
            if isinstance(value, list) and value and isinstance(value[0], (str, int)):
                found = _trace_text(graph, value, depth + 1)
                if found:
                    return found
    return ""


def _extract_settings(graph: dict[str, Any], active_ids: set[str]) -> dict[str, Any]:
    """Best-effort extraction of sampler settings and prompts from the graph.

    Video workflows (seen live 2026-08-26 in civitai-red MP4s) split steps/CFG
    across non-sampler nodes and carry prompts on unusual node types, so after
    the sampler pass we fall back to scanning every active node.
    """
    settings: dict[str, Any] = {}
    for nid, node in graph.items():
        if str(nid) not in active_ids or not isinstance(node, dict):
            continue
        class_type = str(node.get("class_type", ""))
        inputs = node.get("inputs") or {}
        if "sampler" in class_type.lower() and "custom" not in class_type.lower():
            for src, dst in (("steps", "steps"), ("cfg", "cfg"), ("sampler_name", "sampler"),
                             ("scheduler", "scheduler"), ("denoise", "denoise"), ("seed", "seed")):
                value = inputs.get(src)
                if isinstance(value, (int, float, str)) and dst not in settings:
                    settings[dst] = value
            # Prompts: trace backward from the sampler's positive/negative
            # inputs so the text is found no matter how many nodes away it is.
            if not settings.get("prompt"):
                settings["prompt"] = _trace_text(graph, inputs.get("positive"))
            if not settings.get("negative_prompt"):
                settings["negative_prompt"] = _trace_text(graph, inputs.get("negative"))

    # FALLBACK (video graphs): steps/CFG may sit on any node; the prompt may
    # never pass through a sampler-shaped node at all.
    if "steps" not in settings or "cfg" not in settings:
        for nid, node in graph.items():
            if str(nid) not in active_ids or not isinstance(node, dict):
                continue
            inputs = node.get("inputs") or {}
            for src, dst in (("steps", "steps"), ("cfg", "cfg"), ("num_frames", "num_frames"),
                             ("fps", "fps"), ("duration", "duration")):
                value = inputs.get(src)
                if isinstance(value, (int, float)) and dst not in settings:
                    settings[dst] = value
    if not settings.get("prompt"):
        # Take the LONGEST literal text anywhere in the active graph — the
        # main prompt is almost always the biggest block of text in it.
        best = ""
        for nid, node in graph.items():
            if str(nid) not in active_ids or not isinstance(node, dict):
                continue
            for key in _TEXT_INPUT_KEYS:
                value = (node.get("inputs") or {}).get(key)
                if isinstance(value, str) and len(value) > len(best) and not value.lower().endswith(MODEL_EXTENSIONS):
                    best = value
        settings["prompt"] = best.strip()
    return settings


def _prune_graph(graph: dict[str, Any], active_ids: set[str]) -> dict[str, Any]:
    """Keep ONLY the nodes reachable from an output node.

    The stored graph is what the app will submit to ComfyUI verbatim. The raw
    export can contain orphan nodes (verified live: an unused GGUF loader) —
    submitting those would make ComfyUI validate files that are never used and
    REJECT the whole prompt when such a file is missing. Pruning guarantees
    the stored graph is exactly the executed one.
    """
    return {nid: node for nid, node in graph.items() if str(nid) in active_ids}


def _extract_custom_nodes(workflow: dict[str, Any], active_types: set[str]) -> list[str]:
    """List the custom node PACKS the active graph needs (comfy-core excluded).

    Each UI-workflow node carries properties.cnr_id or properties.aux_id
    naming its pack (verified live 2026-08-26). Nodes without either are
    assumed built-in.
    """
    packs: set[str] = set()
    for node in workflow.get("nodes", []):
        if not isinstance(node, dict):
            continue
        if str(node.get("type", "")) not in active_types:
            continue
        props = node.get("properties") or {}
        pack = props.get("cnr_id") or props.get("aux_id") or ""
        if pack and pack != "comfy-core":
            packs.add(str(pack))
    return sorted(packs)


# ------------------------------------------------------------------- import

def import_image_only(filename: str) -> dict[str, Any]:
    """Build a minimal UNSAVED recipe draft for an image with NO embedded
    ComfyUI metadata (user mandate 2026-08-31).

    Previously a metadata-less image was REJECTED. Now the user can import any
    image format and either (a) save it as a reference recipe (the image is
    stored, shown in the thumbnail and the Edit window), or (b) merge it with a
    browser-sent draft so the browser metadata + image combine. The draft has
    no workflow graph and no models — the AI autocomplete step simply finds
    nothing to fill, and the user can add personal notes.

    The SOURCE IMAGE is stored by the caller (save_source_image) on the draft's
    `source_image` field, exactly like the metadata path.
    """
    stem = Path(filename).stem if filename else "image"
    return {
        "ok": True,
        "draft": {
            "content_hash": "",
            "source_png": filename,
            "name": stem,
            "workflow": {},
            "custom_nodes": [],
            "models": [],
            "settings": {"prompt": "", "negative_prompt": ""},
        },
        # The user is told this image carried no embedded recipe — they can
        # still save it as a reference, add notes, or merge it with a browser
        # draft.
        "problems": [
            f"This image has no embedded ComfyUI metadata (not saved by ComfyUI, or the metadata was stripped). "
            "It is saved as a reference image only — no models or workflow were extracted. "
            "You can still add personal notes, or merge it with a browser-sent draft via the file selector in the second window."
        ],
        "auto_notes": [],
    }


def import_from_png(path: Path) -> dict[str, Any]:
    """Parse a civitai-red PNG into an UNSAVED recipe draft.

    Returns {ok, draft, problems}. The draft contains everything extractable;
    `problems` lists what the user must fill in (usually download links).
    NOTHING is written to the library here — confirmation is a separate step.
    """
    problems: list[str] = []
    if not path.exists():
        return {"ok": False, "error": f"File not found: {path}"}

    chunks = _read_comfy_chunks(path)
    raw_prompt = chunks.get("prompt")
    raw_workflow = chunks.get("workflow")
    if not raw_prompt:
        kind = "video" if path.suffix.lower() in VIDEO_EXTENSIONS else "image"
        return {"ok": False,
                "error": (f"This {kind} has no embedded ComfyUI metadata — it was not saved by ComfyUI, "
                          "or the metadata was stripped when it was processed or uploaded.")}

    try:
        graph = json.loads(raw_prompt)
    except json.JSONDecodeError as exc:
        return {"ok": False, "error": f"The embedded workflow graph is corrupt: {exc}"}
    if not isinstance(graph, dict) or not graph:
        return {"ok": False, "error": "The embedded workflow graph is empty."}

    workflow: dict[str, Any] = {}
    if raw_workflow:
        try:
            parsed = json.loads(raw_workflow)
            if isinstance(parsed, dict):
                workflow = parsed
        except json.JSONDecodeError:
            logger.warning("[RecipeLib] 'workflow' chunk unparsable — continuing with the 'prompt' graph only.")

    active_ids = _reachable_node_ids(graph)
    active_types = {str(graph[nid].get("class_type", "")) for nid in active_ids if isinstance(graph.get(nid), dict)}

    resources = _extract_resources(graph, active_ids)
    settings = _extract_settings(graph, active_ids)
    custom_nodes = _extract_custom_nodes(workflow, active_types)

    # Join embedded download URLs (workflow chunk properties.models) to the
    # resources by filename. KNOWN GAP (verified live): only HuggingFace-hosted
    # base models carry URLs; civitai-hosted LoRAs never do.
    url_by_name: dict[str, dict[str, str]] = {}
    for node in workflow.get("nodes", []):
        if not isinstance(node, dict):
            continue
        for model in (node.get("properties") or {}).get("models") or []:
            if not isinstance(model, dict):
                continue
            name = str(model.get("name", "")).replace("\\", "/").split("/")[-1]
            url = str(model.get("url", "") or "")
            directory = str(model.get("directory", "") or "")
            if name and url:
                url_by_name[name] = {"url": url, "directory": directory}

    models_out: list[dict[str, Any]] = []
    for res in resources:
        filename = res["filename"]
        embedded = url_by_name.get(filename)
        url = embedded["url"] if embedded else ""
        entry: dict[str, Any] = {
            "filename": filename,
            "type": res["type"],
            "url": url,
            "url_status": "embedded" if url else "missing",
            "strength": res.get("strength"),
        }
        if embedded and embedded.get("directory"):
            entry["directory"] = embedded["directory"]
        # WRONG-VARIANT GUARD (seen live 2026-08-26): an embedded URL may point
        # to a DIFFERENT file variant than the one the creator actually used
        # (fp8 vs int8_convrot). Flag it — the user must verify these.
        if url:
            url_filename = url.split("?")[0].rstrip("/").split("/")[-1]
            if url_filename.lower() != filename.lower():
                entry["url_status"] = "mismatch"
                entry["url_filename"] = url_filename
                problems.append(
                    f"'{filename}': the embedded link points to a DIFFERENT file ('{url_filename}') — paste the correct link or verify it."
                )
        if not url:
            problems.append(f"'{filename}' ({res['type']}): no download link inside the PNG — paste one from the civitai/HuggingFace page.")
        models_out.append(entry)

    missing = sum(1 for m in models_out if m["url_status"] != "embedded")
    logger.info("[RecipeLib] Parsed %s: %d active node(s), %d resource(s) (%d with embedded links, %d need links), %d custom node pack(s).",
                path.name, len(active_ids), len(models_out), len(models_out) - missing, missing, len(custom_nodes))

    # Store the PRUNED graph (active nodes only) — this is what the app will
    # submit to ComfyUI verbatim, so orphan nodes must not be in it.
    stored_graph = _prune_graph(graph, active_ids)

    # Stable identity: the graph content decides whether this PNG is a
    # duplicate of something already imported.
    content_hash = hashlib.sha256(json.dumps(stored_graph, sort_keys=True).encode("utf-8")).hexdigest()[:16]

    draft = {
        "content_hash": content_hash,
        "source_png": path.name,
        "name": path.stem,  # user-editable title
        "workflow": stored_graph,
        "custom_nodes": custom_nodes,
        "models": models_out,
        "settings": settings,
    }
    return {"ok": True, "draft": draft, "problems": problems}


# ----------------------------------------------------------------- confirm

def confirm_import(draft: dict[str, Any]) -> dict[str, Any]:
    """Save a user-confirmed draft into the library (dedup models/workflows)."""
    data = load_library()
    now = time.time()

    models = draft.get("models") or []
    # IMAGE-ONLY DRAFT (user mandate 2026-08-31): a metadata-less image is saved
    # as a REFERENCE recipe (the image is stored for the thumbnail/edit view).
    # It has no models and no workflow graph — that is intentional, not an error.
    if not models and not draft.get("source_image"):
        return {"ok": False, "error": "The draft has no models — nothing to import."}

    # 1. Merge models into the shared collection (one entry per filename).
    model_refs: list[dict[str, Any]] = []
    for m in models:
        filename = str(m.get("filename", "")).strip()
        if not filename:
            continue
        url = str(m.get("url", "") or "").strip()
        existing = data["models"].get(filename)
        if existing:
            if url and existing.get("url") != url:
                existing["url"] = url
                existing["url_status"] = "manual" if m.get("url_status") == "manual" else existing.get("url_status", "embedded")
                existing["updated_ts"] = now
                logger.info("[RecipeLib] Updated link for model '%s' (previous: %s).", filename, existing.get("url_status"))
        else:
            data["models"][filename] = {
                "filename": filename,
                "type": m.get("type") or "models",
                "url": url,
                "url_status": m.get("url_status") or ("embedded" if url else "missing"),
                "directory": m.get("directory") or "",
                "added_ts": now,
            }
            logger.info("[RecipeLib] Added model '%s' (type=%s, link=%s).",
                        filename, m.get("type"), "yes" if url else "MISSING")
        ref: dict[str, Any] = {"filename": filename, "type": m.get("type") or "models"}
        if m.get("strength") is not None:
            ref["strength"] = m["strength"]
        model_refs.append(ref)

    # 2. Store the workflow once (dedup by graph content hash). An IMAGE-ONLY
    # draft (no metadata) has an empty graph — skip creating an empty workflow
    # and leave workflow_id empty (user mandate 2026-08-31).
    graph = draft.get("workflow") or {}
    workflow_id = ""
    if graph:
        workflow_hash = hashlib.sha256(json.dumps(graph, sort_keys=True).encode("utf-8")).hexdigest()[:16]
        workflow_id = f"wf_{workflow_hash}"
        if workflow_id not in data["workflows"]:
            data["workflows"][workflow_id] = {
                "id": workflow_id,
                "name": draft.get("name") or workflow_id,
                "graph": graph,
                "custom_nodes": draft.get("custom_nodes") or [],
                "added_ts": now,
            }
            logger.info("[RecipeLib] Added workflow %s (%d node pack(s) required).", workflow_id, len(draft.get("custom_nodes") or []))

    # 3. Same PNG re-imported -> UPDATE the existing recipe, never duplicate.
    content_hash = draft.get("content_hash") or (workflow_hash if graph else hashlib.sha256((draft.get("source_image") or draft.get("source_png") or "").encode("utf-8")).hexdigest()[:16])
    recipe_id = f"rc_{content_hash}"
    existing_recipe = data["recipes"].get(recipe_id)
    recipe = {
        "id": recipe_id,
        "name": draft.get("name") or recipe_id,
        "workflow_id": workflow_id,
        "models": model_refs,
        "prompt": (draft.get("settings") or {}).get("prompt", ""),
        "negative_prompt": (draft.get("settings") or {}).get("negative_prompt", ""),
        "wildcard": draft.get("wildcard", ""),
        "settings": {k: v for k, v in (draft.get("settings") or {}).items()
                     if k not in ("prompt", "negative_prompt", "extra_prompts")},
        "extra_prompts": (draft.get("settings") or {}).get("extra_prompts", []),
        # PERSONAL NOTES (user mandate 2026-08-31): the user's own thoughts on
        # this image/recipe — what aspects they like/dislike (e.g. "great pose,
        # weak realism"). The AI reads these to understand each recipe's
        # strengths/weaknesses when composing combinations.
        "personal_notes": draft.get("personal_notes", ""),
        "custom_nodes": draft.get("custom_nodes") or [],
        "missing_links": [m["filename"] for m in models if not str(m.get("url", "") or "").strip()],
        "source_png": draft.get("source_png", ""),
        # SOURCE-IMAGE (user mandate 2026-08-28): the stored image/video this
        # recipe came from, so the recipe detail/edit view can show it.
        "source_image": draft.get("source_image", ""),
        # ORIGINAL IMAGE URL (user mandate 2026-08-28): the civitai.red image
        # page URL this recipe came from (from the TamperMonkey bridge), kept
        # for reference so the user can always find the source.
        "source_image_url": draft.get("source_image_url", ""),
        "added_ts": existing_recipe.get("added_ts", now) if existing_recipe else now,
        "updated_ts": now,
    }
    if existing_recipe:
        logger.info("[RecipeLib] Recipe %s already existed (from %s) — updating it in place.", recipe_id, existing_recipe.get("source_png"))
    else:
        logger.info("[RecipeLib] Added recipe %s '%s' (%d model(s), %d missing link(s)).",
                    recipe_id, recipe["name"], len(model_refs), len(recipe["missing_links"]))
    data["recipes"][recipe_id] = recipe
    save_library(data)
    return {"ok": True, "recipe_id": recipe_id, "missing_links": recipe["missing_links"]}


def delete_recipe(recipe_id: str) -> dict[str, Any]:
    """Remove one recipe, then prune any models/workflows it no longer uses.

    USER MANDATE (2026-08-28): the storage must ALWAYS reflect the recipes shown
    in the app panel. When a recipe is deleted, its models and workflow are
    removed UNLESS another recipe still uses them. NEVER delete a model or
    workflow that is used by another recipe. This keeps the database free of
    orphaned data (models/workflows with no recipe card).
    """
    data = load_library()
    removed = data["recipes"].pop(recipe_id, None)
    if not removed:
        return {"ok": False, "error": f"Recipe '{recipe_id}' not found."}

    # Collect every model filename and workflow id still used by REMAINING recipes.
    used_models: set[str] = set()
    used_workflows: set[str] = set()
    for r in data["recipes"].values():
        if not isinstance(r, dict):
            continue
        for m in r.get("models") or []:
            if isinstance(m, dict) and m.get("filename"):
                used_models.add(str(m["filename"]))
        if r.get("workflow_id"):
            used_workflows.add(str(r["workflow_id"]))

    # Remove models no longer used by any recipe.
    removed_models = []
    for fname in list(data["models"].keys()):
        if fname not in used_models:
            removed_models.append(fname)
            del data["models"][fname]

    # Remove workflows no longer used by any recipe.
    removed_workflows = []
    for wid in list(data["workflows"].keys()):
        if wid not in used_workflows:
            removed_workflows.append(wid)
            del data["workflows"][wid]

    save_library(data)
    logger.info(
        "[RecipeLib] Deleted recipe %s '%s'; removed %d orphaned model(s) and %d orphaned workflow(s) (kept %d model(s), %d workflow(s) still in use).",
        recipe_id, removed.get("name"), len(removed_models), len(removed_workflows),
        len(used_models), len(used_workflows),
    )
    return {"ok": True, "removed_models": removed_models, "removed_workflows": removed_workflows}


def prune_ai_workflows() -> dict[str, Any]:
    """Delete AI-composed workflows (source="ai") that no recipe references.

    USER MANDATE (2026-09-22): AI-composed workflows are ONE-SHOT — the AI
    always builds a fresh graph from the queued models (set_workflow is
    FORBIDDEN), so a saved AI workflow is never executed again. Once its image
    is generated it is dead weight that only clutters the Generation dropdown.
    This function removes every source="ai" workflow that is NOT referenced by
    any recipe. RECIPE workflows are NEVER touched — a recipe's workflow_id is
    the only way use_recipe runs a stored graph, so those must stay.

    Called at app startup, after every successful generation, and by the
    /api/workflows endpoint so the dropdown always reflects only what matters.
    """
    data = load_library()
    used_workflows: set[str] = set()
    for r in data.get("recipes", {}).values():
        if isinstance(r, dict) and r.get("workflow_id"):
            used_workflows.add(str(r["workflow_id"]))

    removed: list[str] = []
    for wid in list(data.get("workflows", {}).keys()):
        wf = data["workflows"][wid]
        if not isinstance(wf, dict):
            continue
        if wf.get("source") == "ai" and wid not in used_workflows:
            removed.append(wid)
            del data["workflows"][wid]

    if removed:
        save_library(data)
        logger.info(
            "[RecipeLib] Pruned %d AI-composed workflow(s) no recipe references: %s (kept %d recipe workflow(s)).",
            len(removed), ", ".join(removed[:8]) + ("..." if len(removed) > 8 else ""), len(used_workflows),
        )
    return {"ok": True, "removed_workflows": removed}


# ------------------------------------------------------- library-sourced combos

def _build_building_blocks(data: dict[str, Any]) -> dict[str, Any]:
    """Break the library into INDEPENDENT, per-setting elements the AI can tune
    one at a time (user request 2026-08-26).

    Returns {checkpoints, diffusion_models, text_encoders, loras, vaes, settings}
    where each model block carries its REAL download URL (so the AI can write a
    concrete add_model step) and the recipe context(s) it was used in. Settings
    blocks list every distinct steps/CFG/sampler/scheduler/resolution value with
    the recipe(s) that used it. This is the raw material the AI composes fresh
    combinations from.

    DIFFUSION MODELS + TEXT ENCODERS ADDED (fix 2026-09-01, seen live 07:45 run):
    the AI could only see checkpoints/loras/vaes, so when it picked a Krea-2
    "checkpoint" (a raw UNET diffusion model) it had NO WAY to know a text
    encoder + vae were also required — the text encoder was invisible in the
    snapshot. Every model type the AI can queue must be visible here so it can
    compose a COMPLETE model set for ANY model family, not just Krea-2.
    """
    recipes = list(data.get("recipes", {}).values())
    models = list(data.get("models", {}).values())

    def _contexts(recipe_ids: list[str]) -> list[str]:
        return [r.get("name") or r.get("id") for r in recipes if r.get("id") in recipe_ids]

    # ALL LIBRARY MODELS, not just recipe-referenced ones (fix 2026-09-01, seen
    # live 07:45 run): the old loop only walked recipes, so a text encoder or
    # diffusion model that NO recipe referenced was INVISIBLE to the AI — it
    # could not queue the companion types even when it knew the generic rule.
    # Every model in the library (with its stored type + URL) is a building
    # block the AI may compose from.
    checkpoints: list[dict[str, Any]] = []
    diffusion_models: list[dict[str, Any]] = []
    text_encoders: list[dict[str, Any]] = []
    loras: list[dict[str, Any]] = []
    vaes: list[dict[str, Any]] = []
    seen_ckpt: set[str] = set()
    seen_diffusion: set[str] = set()
    seen_text: set[str] = set()
    seen_lora: set[str] = set()
    seen_vae: set[str] = set()
    # GLOBAL DEDUP (fix 2026-09-01, seen live 09:22 run): a Krea-2 file stored
    # as 'checkpoints' in the library is RE-CLASSIFIED to 'diffusion_models' at
    # build time, so the same filename appeared in BOTH the checkpoints AND
    # diffusion_models building blocks — the AI's 21343-char thinking shows it
    # confused by the duplicate ("both list those files... that's confusing").
    # A filename must appear in EXACTLY ONE building-block list.
    seen_all: set[str] = set()

    def _add_entry(entry: dict[str, Any]) -> None:
        mtype = (entry.get("type") or "").lower()
        filename = entry.get("filename") or ""
        if not filename or filename in seen_all:
            return  # already listed under another type — never duplicate
        # RESOLUTION ALWAYS FOLLOWS THE MODEL (user mandate 2026-09-20): show
        # each model's max resolution (16:9) so the AI uses the SELECTED
        # model's max — it NEVER picks a model for its resolution.
        # MODEL KNOWLEDGE RIDES ALONG (user-approved plan 2026-09-23): the
        # shared models-map entry carries the knowledge fields (purpose,
        # trigger_words, civitai_summary, works_with, ...) — copy them onto
        # the building block so the AI sees WHAT each model is for without a
        # second lookup.
        lib_entry = data.get("models", {}).get(filename) or {}
        knowledge = {k: lib_entry[k] for k in
                     ("base_model", "trigger_words", "civitai_summary",
                      "purpose", "use_when", "recommended_strength",
                      "strengths", "weaknesses", "works_with",
                      "conflicts_with", "comparisons", "confidence", "source")
                     if lib_entry.get(k)}
        entry = {**entry, "max_resolution": model_max_resolution(entry), **knowledge}
        if mtype == "checkpoints":
            seen_ckpt.add(filename); checkpoints.append(entry)
        elif mtype == "diffusion_models":
            seen_diffusion.add(filename); diffusion_models.append(entry)
        elif mtype == "text_encoders":
            seen_text.add(filename); text_encoders.append(entry)
        elif mtype == "loras":
            seen_lora.add(filename); loras.append(entry)
        elif mtype == "vae":
            seen_vae.add(filename); vaes.append(entry)
        else:
            return  # unknown type — not a building block
        seen_all.add(filename)

    # Pass 1: every model in the library (contexts = recipes that use it).
    for m in models:
        filename = m.get("filename")
        if not filename:
            continue
        mtype = (m.get("type") or "").lower()
        if mtype not in ("checkpoints", "diffusion_models", "text_encoders", "loras", "vae"):
            continue
        # KREA-2 RECLASSIFICATION (fix 2026-09-01, seen live 09:22 run): a
        # Krea-2 "checkpoint" is a raw UNET diffusion model — the app
        # reclassifies it at build time. Show it as a DIFFUSION MODEL in the
        # building blocks (not a checkpoint) so the AI sees the correct type
        # and knows it needs a text encoder + vae.
        if mtype == "checkpoints" and _is_krea2_diffusion(filename):
            mtype = "diffusion_models"
        # CONTEXTS REMOVED (user decision 2026-09-24, model-selection de-bias):
        # the old "contexts" field attached the recipe names each model was
        # used in — that is recipe history leaking through the back door and
        # re-bundles models by proximity. The AI sees ONLY the flat model list
        # + knowledge records. (The user's local UI keeps full grouping.)
        _add_entry({
            "filename": filename,
            "type": mtype,
            "url": m.get("url") or "",
            "strength": None,
        })

    # Pass 2: recipe refs that carry a type/strength the library model lacks.
    for recipe in recipes:
        rid = recipe.get("id")
        for ref in recipe.get("models") or []:
            filename = ref.get("filename")
            lib_model = next((m for m in models if m.get("filename") == filename), {})
            mtype = ref.get("type") or lib_model.get("type") or "models"
            if mtype not in ("checkpoints", "diffusion_models", "text_encoders", "loras", "vae"):
                continue
            entry = {
                "filename": filename,
                "type": mtype,
                "url": lib_model.get("url") or "",
                "strength": ref.get("strength"),
            }
            _add_entry(entry)

    # SETTINGS CONTEXTS REMOVED (user decision 2026-09-24): recipe ids/names
    # are recipe history — hidden from the AI (see the models block above).
    # Only the DISTINCT VALUES are listed, deduped, no provenance.
    settings_blocks: dict[str, list[dict[str, Any]]] = {}
    for recipe in recipes:
        s = recipe.get("settings") or {}
        for key in ("steps", "cfg", "sampler", "scheduler", "resolution", "width", "height"):
            val = s.get(key)
            if val is None or val == "":
                continue
            settings_blocks.setdefault(key, [])
            existing = next((b for b in settings_blocks[key] if b["value"] == val), None)
            if not existing:
                settings_blocks[key].append({"value": val})

    return {
        "checkpoints": checkpoints,
        "diffusion_models": diffusion_models,
        "text_encoders": text_encoders,
        "loras": loras,
        "vaes": vaes,
        "settings": settings_blocks,
    }


def propose_combos(prompt: str = "", limit: int = 3) -> dict[str, Any]:
    """Build up to `limit` distinct generation combinations sourced ONLY from
    the recipe library (user mandate 2026-08-26: the library is the ONLY source
    of models/LoRAs/settings for the AI — never external browsing).

    Each combo is a self-contained recipe: a checkpoint + LoRAs + sampler +
    steps + CFG + resolution, chosen by matching the user's prompt against the
    CONTEXT each element was used in (the recipe's prompt style, models, and
    settings). The AI may pull elements from different recipes; this helper
    surfaces the library's building blocks so the AI can reason over them.

    Returns {"ok": True, "combos": [...], "building_blocks": {...}, "models":
    [...], "workflows": [...]} where each combo is {"name", "checkpoint",
    "loras", "settings", "prompt", "models"} and the models/workflows lists are
    the compact catalog the AI needs to compose a fresh workflow.

    building_blocks (user request 2026-08-26) breaks the library down into
    INDEPENDENT, per-setting elements — every checkpoint, every LoRA, every
    VAE, and every distinct setting value seen across the recipes — so the AI
    can reason over and tune EACH setting on its own instead of being forced to
    select a whole recipe bundle. The combos list is a convenience starting
    point; the AI is expected to compose from building_blocks.
    """
    data = load_library()
    recipes = list(data.get("recipes", {}).values())
    models = list(data.get("models", {}).values())
    workflows = list(data.get("workflows", {}).values())

    # Rank recipes by how well their stored prompt matches the user's request
    # (simple token-overlap scoring — the AI does the real semantic matching;
    # this just orders the candidates it sees).
    def _score(recipe: dict[str, Any]) -> float:
        rp = (recipe.get("prompt") or "").lower()
        if not rp:
            return 0.0
        words = {w for w in prompt.lower().split() if len(w) > 2}
        if not words:
            return 0.0
        return sum(1 for w in words if w in rp) / len(words)

    ranked = sorted(recipes, key=_score, reverse=True)

    combos: list[dict[str, Any]] = []
    for recipe in ranked[:limit]:
        # Resolve each model ref to its stored download URL (the refs carry
        # filename/type but not the URL — it lives in the shared models map).
        resolved_models = []
        for ref in recipe.get("models") or []:
            filename = ref.get("filename")
            lib_model = next((m for m in models if m.get("filename") == filename), {})
            resolved_models.append({
                "filename": filename,
                "type": ref.get("type") or lib_model.get("type") or "models",
                "url": lib_model.get("url") or "",
                "strength": ref.get("strength"),
            })
        combos.append({
            "name": recipe.get("name") or recipe.get("id"),
            "recipe_id": recipe.get("id"),
            "checkpoint": next((m["filename"] for m in resolved_models if m["type"] == "checkpoints"), ""),
            "loras": [m for m in resolved_models if m["type"] == "loras"],
            "settings": recipe.get("settings") or {},
            "prompt": (recipe.get("prompt") or "")[:300],
            "negative_prompt": (recipe.get("negative_prompt") or "")[:150],
            # PERSONAL NOTES (user mandate 2026-08-31): the user's own thoughts
            # on this recipe — the AI uses them to weigh each recipe's
            # strengths/weaknesses when composing combinations.
            "personal_notes": (recipe.get("personal_notes") or "")[:400],
            "models": resolved_models,
            "missing_links": recipe.get("missing_links") or [],
        })

    building_blocks = _build_building_blocks(data)
    checkpoints = building_blocks.get("checkpoints", [])
    loras = building_blocks.get("loras", [])
    vaes = building_blocks.get("vaes", [])
    settings_blocks = building_blocks.get("settings", {})

    logger.info("[RecipeLib] Built %d library-sourced combo(s) from %d recipe(s), %d model(s), %d workflow(s); %d building-block checkpoint(s), %d LoRA(s), %d VAE(s).",
                len(combos), len(recipes), len(models), len(workflows),
                len(checkpoints), len(loras), len(vaes))
    return {
        "ok": True,
        "combos": combos,
        "building_blocks": building_blocks,
        "models": [
            {"filename": m.get("filename"), "type": m.get("type"), "has_link": bool(m.get("url"))}
            for m in models
        ],
        "workflows": [
            {"id": w.get("id"), "name": w.get("name"), "context": w.get("context", "")}
            for w in workflows
        ],
    }


# ------------------------------------------------------- assistant (READ-ONLY)

def catalog_for_assistant() -> dict[str, Any]:
    """Compact, read-only view for the AI assistant.

    Deliberately SMALL: names, prompts (trimmed), models, settings — but NOT
    the full workflow graphs (those can be tens of KB each and would drown the
    assistant's context). The backend loads the full graph for whichever
    recipe is actually chosen. There is NO write path to the library anywhere
    in the assistant's toolset (user mandate).

    The models list carries each model's REAL download URL (not just has_link)
    so the AI can write a concrete add_model step from the library instead of a
    placeholder (fix 2026-08-27: the AI invented "PICKED_FROM_COMBO" because it
    could not see the URLs). The building_blocks object gives the AI the
    independent per-setting elements to compose fresh combinations from.
    """
    data = load_library()
    # RECIPES HIDDEN FROM THE AI (user decision 2026-09-24, model-selection
    # de-bias plan): the AI must NEVER see recipes grouped together — per-recipe
    # model bundles were the #1 proximity-bias source (the same 8-model stack
    # repeated in recipe after recipe got reused together). The catalog returns
    # only recipe COUNTS/ids for bookkeeping; all MODEL SELECTION happens from
    # the flat BUILDING BLOCKS list below. The local app UI keeps recipes fully
    # grouped for the user's own tracking, and get_recipe_full() (the use_recipe
    # action path) still loads the real mapping server-side.
    recipes = [
        {"id": recipe.get("id"), "name": recipe.get("name")}
        for recipe in data.get("recipes", {}).values()
    ]
    workflows = []
    for workflow in data.get("workflows", {}).values():
        workflows.append({
            "id": workflow.get("id"),
            "name": workflow.get("name"),
            "custom_nodes": workflow.get("custom_nodes", []),
            "context": (workflow.get("context") or "")[:300],
            "source": workflow.get("source", ""),
        })
    models = [
        {"filename": m.get("filename"), "type": m.get("type"),
         "url": m.get("url") or "", "has_link": bool(m.get("url"))}
        for m in data.get("models", {}).values()
    ]
    return {
        "recipes": recipes,
        "workflows": workflows,
        "models": models,
        "building_blocks": _build_building_blocks(data),
    }


def get_recipe_full(recipe_id: str) -> dict[str, Any] | None:
    """Full recipe detail INCLUDING the workflow graph (backend use only).

    Each model ref is joined with the shared models collection so the returned
    refs carry the REAL stored download URL and size (fix 2026-08-31, user
    report: the edit window showed empty URL fields because the refs only held
    filename/type — the URL lives in the shared models map keyed by filename).
    """
    data = load_library()
    recipe = data.get("recipes", {}).get(recipe_id)
    if not recipe:
        return None
    workflow = data.get("workflows", {}).get(recipe.get("workflow_id", ""), {})
    models = data.get("models", {})
    joined_models = []
    for ref in recipe.get("models") or []:
        if not isinstance(ref, dict):
            continue
        entry = dict(ref)
        lib_model = models.get(str(ref.get("filename") or "")) or {}
        if isinstance(lib_model, dict):
            entry["url"] = lib_model.get("url") or ""
            entry["size_mb"] = lib_model.get("size_mb") or 0
            entry["url_status"] = lib_model.get("url_status") or ""
        joined_models.append(entry)
    return {**recipe, "models": joined_models, "workflow_graph": workflow.get("graph", {})}


def get_workflow_full(workflow_id: str) -> dict[str, Any] | None:
    """Full library workflow detail INCLUDING its graph (backend use only).

    Library workflows are the ONLY allowed generation sources now (user mandate
    2026-08-26): either AI-composed workflows (source="ai") or workflows
    extracted from imported images/videos (shared by recipes). The old
    workflows/*.json template files are no longer used.
    """
    data = load_library()
    workflow = data.get("workflows", {}).get(workflow_id)
    if not workflow:
        return None
    return {**workflow, "graph": workflow.get("graph", {})}


def edit_workflow(workflow_id: str, edits: list[dict[str, Any]]) -> dict[str, Any]:
    """Apply user-approved edits to a LIBRARY workflow's graph.

    Each edit is {"node_id": "4", "field": "steps", "value": 30} — the value is
    written into graph[node_id].inputs[field]. This lets the AI adjust sampler,
    resolution, steps, CFG, etc. based on user feedback, and the change persists
    in the library so the workflow is reused with the new settings.
    """
    data = load_library()
    workflow = data.get("workflows", {}).get(workflow_id)
    if not workflow:
        return {"ok": False, "error": f"Workflow '{workflow_id}' not found in the library."}
    graph = workflow.get("graph") or {}
    applied = 0
    for edit in edits or []:
        node_id = str(edit.get("node_id", ""))
        field = edit.get("field", "")
        value = edit.get("value")
        node = graph.get(node_id)
        if not node or not field:
            continue
        node.setdefault("inputs", {})[field] = value
        applied += 1
    if applied:
        workflow["graph"] = graph
        workflow["updated_ts"] = time.time()
        save_library(data)
        logger.info("[RecipeLib] Edited library workflow %s '%s': %d field(s) updated.",
                    workflow_id, workflow.get("name") or workflow_id, applied)
    else:
        logger.warning("[RecipeLib] Workflow edit for '%s' matched 0 nodes — nothing changed.", workflow_id)
    return {"ok": True, "applied": applied, "workflow": workflow_id}


# ------------------------------------------------------- AI workflow composer

def build_workflow(
    *,
    checkpoint: str,
    loras: list[dict[str, Any]] | None = None,
    prompt: str = "",
    negative_prompt: str = "",
    steps: int = 28,
    cfg: float = 7.0,
    sampler: str = "dpmpp_2m",
    scheduler: str = "karras",
    width: int = 1024,
    height: int = 1024,
    seed: int = 0,
    denoise: float = 1.0,
) -> dict[str, Any]:
    """Build a FRESH text2img API-format graph from chosen elements.

    The AI composes a new workflow from scratch for each prompt (user mandate
    2026-08-26), pulling the base model, LoRAs, sampler, steps, CFG and
    resolution from the recipe library. This builder produces a complete,
    self-contained graph — INCLUDING its own LoraLoader chain — so the
    generate endpoint treats it like a recipe graph (LoRA chain insertion is
    skipped for it, exactly as for recipe graphs).

    Node ids mirror the shipped template (3=KSampler, 4=checkpoint, 5=latent,
    6/7=text encode, 8=VAEDecode, 9=SaveImage); LoRA nodes use high ids (9001+)
    that can never collide.
    """
    graph: dict[str, Any] = {}

    # Checkpoint loader (the "brain").
    graph["4"] = {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": checkpoint}}
    model_ref: list[Any] = ["4", 0]
    clip_ref: list[Any] = ["4", 1]
    vae_ref: list[Any] = ["4", 2]

    # LoRA chain (each LoRA wraps the previous model/clip).
    next_id = 9001
    for lora in loras or []:
        filename = str(lora.get("filename", "")).strip()
        if not filename:
            continue
        strength = lora.get("strength")
        try:
            strength = float(strength) if strength is not None else 0.8
        except (TypeError, ValueError):
            strength = 0.8
        # NO-INTERFERENCE MANDATE (user mandate 2026-09-25): strengths pass
        # through VERBATIM — the old 0.0-1.5 clamp silently changed the AI's
        # values (seen live: the exp-breast-size-1 batch's 2/2/5 all became
        # 1.5 -> three identical images). A value outside the slider authors'
        # documented range (|v| > 5) gets a LOUD WARNING, never a change.
        if abs(strength) > 5.0:
            logger.warning(
                "[RecipeLib] LoRA %s strength %.3f is outside the slider authors' documented range (-5..5) — using it VERBATIM (no clamp, app never changes AI values).",
                filename, strength,
            )
        nid = str(next_id)
        next_id += 1
        graph[nid] = {
            "class_type": "LoraLoader",
            "inputs": {
                "lora_name": filename,
                "strength_model": strength,
                "strength_clip": strength,
                "model": model_ref,
                "clip": clip_ref,
            },
        }
        model_ref = [nid, 0]
        clip_ref = [nid, 1]

    # Empty latent (resolution).
    graph["5"] = {"class_type": "EmptyLatentImage", "inputs": {"width": width, "height": height, "batch_size": 1}}

    # Positive / negative text encode.
    graph["6"] = {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": clip_ref}}
    graph["7"] = {"class_type": "CLIPTextEncode", "inputs": {"text": negative_prompt, "clip": clip_ref}}

    # Sampler.
    graph["3"] = {
        "class_type": "KSampler",
        "inputs": {
            "seed": seed,
            "steps": steps,
            "cfg": cfg,
            "sampler_name": sampler,
            "scheduler": scheduler,
            "denoise": denoise,
            "model": model_ref,
            "positive": ["6", 0],
            "negative": ["7", 0],
            "latent_image": ["5", 0],
        },
    }

    # VAE decode + save.
    graph["8"] = {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": vae_ref}}
    graph["9"] = {"class_type": "SaveImage", "inputs": {"filename_prefix": "ComfyRunPod", "images": ["8", 0]}}

    logger.info("[RecipeLib] Built a fresh AI workflow: checkpoint=%s, %d LoRA(s), %dx%d, steps=%s, cfg=%s, sampler=%s/%s.",
                checkpoint, len(loras or []), width, height, steps, cfg, sampler, scheduler)
    return graph


def _is_krea2_diffusion(filename: str) -> bool:
    """True when a queued 'checkpoints' model is actually a Krea-2 raw UNET.

    Krea-2 "checkpoints" (krea2TurboFP8_krea2TURBO.safetensors,
    krea2TurboOfficialComfy_krea2TurboInt8.safetensors, ...) are raw UNET
    diffusion models, NOT full checkpoints. Loading them via
    CheckpointLoaderSimple makes ComfyUI ACCEPT the workflow but HANG forever
    on the model load — no "executing" events ever fire (seen live 2026-08-31
    23:11 and 23:28 runs: accepted at 23:31:11, zero events for 3+ minutes).
    They MUST be loaded via UNETLoader + CLIPLoader + VAELoader, exactly like
    a diffusion_models entry.

    FAMILY RULE (fix 2026-09-24, seen live: 10+ failed pods in one day): the
    realismByStableYogi releases (v25 FP8 Turbo, v30 INT8 FP8 Extended, ...)
    are ALSO raw Krea-2 UNETs with no CLIP/VAE inside. The Civitai version id
    in the filename changes with EVERY release, so matching one exact filename
    is whack-a-mole — the v30 file (realismByStableYogi_v30INT8FP8Extended_
    3215326.safetensors) slipped through, was queued as a "checkpoint",
    downloaded to models/checkpoints/, and every workflow built on it failed
    INSTANTLY on the pod ("clip input is invalid: None", "Prompt executed in
    0.13 s") while the dashboard mislabeled it a 120 s stall. Match the FAMILY
    prefix instead, plus the explicit known-names set.
    """
    fn = (filename or "").lower()
    if "krea2" in fn:
        return True
    if fn.startswith("realismbystableyogi"):
        return True
    return fn in _KNOWN_KREA2_DIFFUSION


def _is_krea2_encoder(text_encoder_filename: str) -> bool:
    """True when a text-encoder filename belongs to the Qwen3-VL / Krea-2 family.

    MATCHING IS PUNCTUATION-INSENSITIVE (fix 2026-09-27): the filename is
    lowercased and every non-alphanumeric character is stripped, so EVERY
    spelling of the same family matches — qwen3vl, Qwen3-VL, qwen3_vl,
    qwen3 vl, Qwen3VL. The AI is free to use ANY Qwen3-VL variant (abliterated,
    bf16, fp8, ...) and it will still be recognised as a Krea-2 encoder.
    """
    fn = "".join(ch for ch in str(text_encoder_filename or "").lower() if ch.isalnum())
    return "qwen3vl" in fn or "krea2" in fn


def _clip_loader_type(text_encoder_filename: str) -> str:
    """Return the CLIPLoader `type` value for a text encoder file.

    Krea-2 uses a Qwen3-VL text encoder (e.g. qwen3vl_4b_fp8_scaled.safetensors)
    that MUST be loaded with CLIPLoader type 'krea2'. Loading it as 'sd3'
    produces a 2560-feature conditioning vector and Krea-2's UNET rejects it
    with "Krea2 expects conditioning with 12x2560=30720 features ... Load the
    text encoder with CLIPLoader type 'krea2'" (seen live 2026-09-07 21:12 run,
    pod itt1ppi4tfm5or).

    SEEN AGAIN 2026-09-27 11:26 and 11:30: the queued encoder was named
    "Huihui-Qwen3-VL-4B-Instruct-abliterated-fp8_scaled.safetensors" — the
    HYPHEN in "Qwen3-VL" did not match the old plain "qwen3vl" substring test,
    so a perfectly good Krea-2 encoder silently fell back to 'sd3' and every
    generation died at the sampler. The family test is now punctuation-
    insensitive (see _is_krea2_encoder), so any Qwen3-VL variant loads with the
    correct type. Everything else keeps the SD3 default.
    """
    if _is_krea2_encoder(text_encoder_filename):
        logger.info(
            "[RecipeLib] CLIPLoader type for '%s' -> 'krea2' (Qwen3-VL / Krea-2 family encoder).",
            text_encoder_filename or "(unnamed)",
        )
        return "krea2"
    logger.info(
        "[RecipeLib] CLIPLoader type for '%s' -> 'sd3' (not a Qwen3-VL / Krea-2 encoder).",
        text_encoder_filename or "(unnamed)",
    )
    return "sd3"


# KNOWN KREA-2 DIFFUSION MODELS (2026-09-20): the library's Krea-2 diffusion
# models whose filename does NOT contain "krea" (e.g.
# realismByStableYogi_v25FP8Turbo.safetensors) — the Civitai URL carries no
# base info and the library stores no base_model field, so the resolution
# helper needs this set to know they are Krea-2. Add any future Krea-2
# model here if its name does not say "krea".
_KNOWN_KREA2_DIFFUSION = {
    "realismbystableyogi_v25fp8turbo.safetensors",  # lowercase — compared against the lowercased filename
    # v30 (fix 2026-09-24, seen live: 10+ failed pods): the replacement file
    # the AI queued after the v25 URL died — also a raw Krea-2 UNET. The
    # family-prefix rule in _is_krea2_diffusion covers every future release;
    # this entry keeps model_max_resolution correct for this exact file.
    "realismbystableyogi_v30int8fp8extended_3215326.safetensors",
}


def model_max_resolution(model: dict[str, Any] | None) -> tuple[int, int]:
    """Return the (width, height) MAX resolution for a model, at 16:9.

    RESOLUTION ALWAYS FOLLOWS THE MODEL (user mandate 2026-09-20): the AI
    NEVER picks a model for its resolution — it uses the SELECTED model's
    max. The base is read from the model's `base_model` field when present
    (the Civitai/HF import stores it), else inferred from the filename (plus
    the known-Krea-2 set above). Krea-2 -> 2K (2048x1152) — CHANGED from 4K
    UHD (3840x2160) on 2026-09-20 after the 18:06 run produced a blurry,
    overexposed, doll-like face: Krea-2 turbo is trained around 1K and cannot
    invent 4K detail directly; 2K is the largest it renders cleanly. Flux ->
    2K (2048x1152); SDXL -> 1536x864; SD 1.5 -> 1024x576; unknown -> 2K
    (2048x1152).
    """
    name = str((model or {}).get("filename") or "").lower()
    base = str((model or {}).get("base_model") or "").lower()
    if "krea" in name or "krea" in base or name in _KNOWN_KREA2_DIFFUSION:
        return (2048, 1152)
    if "flux" in name or "flux" in base:
        return (2048, 1152)
    if "sdxl" in name or "sdxl" in base or base == "xl":
        return (1536, 864)
    if "sd15" in name or "sd1.5" in name or "sd_1.5" in name or "sd 1.5" in name:
        return (1024, 576)
    return (2048, 1152)


# AI-CHOSEN RESOLUTION (user decision 2026-10-01; de-framed 2026-10-02): the AI
# may choose the canvas size of each image freely — the size has NO connection
# to framing or composition. Rules: each dimension must be a multiple of 16 (latent-safe
# for ComfyUI) and the canvas must be at least 2 MP (2,000,000 pixels). There
# is deliberately NO hard upper cap — a soft limit will be established later
# by a real experiment with hard evidence, never hardcoded. An invalid size
# falls back to the model's max 16:9 with a loud log line.
MIN_AI_RESOLUTION_PIXELS = 2_000_000
RESOLUTION_DIMENSION_MULTIPLE = 16


def validate_ai_resolution(
    model: dict[str, Any] | None, width: Any, height: Any
) -> tuple[int, int]:
    """Validate an AI-chosen width/height; fall back to the model's max 16:9.

    Returns the (width, height) to render at. A chosen size is used VERBATIM
    when both dimensions are positive multiples of 16 and the total is at
    least MIN_AI_RESOLUTION_PIXELS; anything else falls back to the SELECTED
    model's max resolution at 16:9 (the pre-2026-10-01 behavior) so a bad
    value can never break a run.
    """
    try:
        w = int(width)
        h = int(height)
    except (TypeError, ValueError):
        w = h = 0
    if w > 0 and h > 0:
        # VIDEO CANVASES (2026-11-24, seen live): a video family's canvas is
        # legitimately SMALLER than an image's (H3's native canvas is 1344x768,
        # just over 1 MP), so the 2 MP IMAGE minimum must NOT apply to it — only
        # the multiple-of-16 rule. The image minimum silently inflated a video
        # request to 2048x1152, which made the video needlessly larger and slower.
        _is_video = bool(_detect_video_family([str((model or {}).get("filename") or "")]))
        _min_px = 65_536 if _is_video else MIN_AI_RESOLUTION_PIXELS
        if w % RESOLUTION_DIMENSION_MULTIPLE == 0 and h % RESOLUTION_DIMENSION_MULTIPLE == 0 and (w * h) >= _min_px:
            logger.info(
                "[RecipeLib] Using the AI-chosen resolution %dx%d (%.2f MP, aspect %.2f:1).",
                w, h, (w * h) / 1_000_000.0, w / h,
            )
            return (w, h)
        logger.warning(
            "[RecipeLib] The AI-chosen resolution %dx%d is INVALID (each dimension must be a multiple of 16 and the canvas must be at least %d pixels%s; found %d pixels) — falling back to the model's max 16:9.",
            w, h, _min_px, " — a video family has no 2 MP minimum" if _is_video else "", w * h,
        )
    _mw, _mh = model_max_resolution(model)
    return (_mw, _mh)


def models_have_wanh3_still(models: Any) -> bool:
    """True when any model entry (dict) carries the explicit "WanH3 Hybrid with a starting still" marker (set at enqueue, see
    wanh3_still_swap_models). The marker is what tells a WanH3 job that uses the Wan I2V pair apart from the pseudo-hybrid."""
    try:
        return any(isinstance(m, dict) and m.get("wanh3_still") for m in (models or []))
    except TypeError:
        return False


def _detect_video_family(filenames: list[str], wanh3_still: bool = False) -> str:
    """Detect the video-model family from the queued diffusion/checkpoint
    FILENAMES (same mechanism as the Krea-2 reclassification, fix 2026-09-01).

    Video generation wiring verified 2026-11-23 against ComfyUI master's
    comfy_extras: Wan 2.1 (WanImageToVideo), Wan 2.2 (Wan22ImageToVideoLatent),
    MiniMax H3 (MiniMaxH3ImageToVideo + MiniMaxH3SigmaShift), LTX-Video
    (EmptyLTXVLatentVideo + LTXVConditioning). A model whose name matches none
    of these families gets a clear error so the AI picks a supported video
    model instead of guessing wiring (AGENTS.md 13 — never invent identifiers).
    """
    blob = " ".join(str(f or "").lower() for f in filenames)
    # WANH3 HYBRID (Long-form 8, 2026-12-22): a queue that holds BOTH the Wan 2.2 T2V A14B high+low pair AND an
    # H3 file is the hybrid (Wan drafts, H3 finishes). Checked BEFORE the plain minimax / wan rules.
    _names = [str(f or "").lower() for f in filenames]
    _wan_t2v = [n for n in _names if "wan" in n and "t2v" in n]
    if ("minimax" in blob and any("high" in n for n in _wan_t2v) and any("low" in n for n in _wan_t2v)):
        return "wanh3"
    # PSEUDO-HYBRID (Long-form 15): H3 plus the Wan 2.2 I2V high+low pair (no T2V pair) = Wan animates the still, H3 refines it.
    _wan_i2v = [n for n in _names if "wan" in n and "i2v" in n]
    # WANH3 HYBRID WITH A STILL (2026-12-24): the job carries the explicit marker, so its Wan I2V pair is the WanH3 draft (Wan I2V from the
    # exact first-frame still, H3 finishes at full resolution) - NOT the pseudo-hybrid. Checked BEFORE the filename rule below.
    if (wanh3_still and "minimax" in blob and any("high" in n for n in _wan_i2v) and any("low" in n for n in _wan_i2v)):
        return "wanh3"
    if ("minimax" in blob and any("high" in n for n in _wan_i2v) and any("low" in n for n in _wan_i2v)):
        return "wani2vh3"
    if "minimax" in blob:
        return "minimax"
    if "ltxv" in blob or "ltx" in blob:
        return "ltx"
    # VACE (reference-to-video) and Wan Animate (identity + motion transfer) are
    # their own Wan checkpoints, detected before the plain Wan rule (2026-11-27).
    if "vace" in blob:
        return "vace"
    if "animate" in blob:
        return "animate2" if ("2.2" in blob or "animate2" in blob or "animate-2" in blob) else "animate"
    if "wan" in blob:
        return "wan22" if "2.2" in blob else "wan"
    return ""


# RENDER CANVAS DEFAULTS (user decision 2026-12-22, replacing the same-day render-small-then-upscale default): every video
# model renders at FULL size and the app does NOT upscale by default. Render-small-then-upscale was tried and gave skin
# smoothing, degraded hands and quivering; the excellent 12/21 clips were native 2048x1152 at 24 fps. MiniMax H3, WanH3 and
# the pseudo-hybrid render at 2048x1152, Wan 2.2 at 1280x704. FlashVSR / SeedVR2 / lanczos stay selectable (upscaler param).
# H3 and Wan nodes have no fps input (motion timing and H3 audio length follow the frame count): H3 stays 24 fps native;
# Wan renders 16 fps and is interpolated to the wan_output_fps setting (see _wan_fps_plan).
# Video-family canvas defaults + step grids (verified from each node's own
# INPUT_TYPES defaults; the canvas follows the FAMILY, never the image model).
_VIDEO_FAMILY_DEFAULTS: dict[str, dict[str, Any]] = {
    "wan": {"width": 832, "height": 480, "fps": 16, "step": 16, "clip_type": "wan",
            "frame_block": 4, "frame_offset": 1, "frame_min": 5},
    # FULL-SIZE RENDER (user decision 2026-12-22): Wan 2.2 renders at its own 1280x704 canvas, no automatic upscale.
    "wan22": {"width": 1280, "height": 704, "fps": 16, "step": 32, "clip_type": "wan",
              "frame_block": 4, "frame_offset": 1, "frame_min": 5},
    # VACE / Wan Animate are Wan-family checkpoints: same text encoder (umt5),
    # same VAE, same 4k+1 frame grid (verified 2026-11-27 against ComfyUI master
    # comfy_extras/nodes_wan.py: WanVaceToVideo / WanAnimateToVideo).
    "vace": {"width": 832, "height": 480, "fps": 16, "step": 16, "clip_type": "wan",
             "frame_block": 4, "frame_offset": 1, "frame_min": 5},
    "animate": {"width": 832, "height": 480, "fps": 16, "step": 16, "clip_type": "wan",
                "frame_block": 4, "frame_offset": 1, "frame_min": 5},
    "animate2": {"width": 1280, "height": 704, "fps": 16, "step": 32, "clip_type": "wan",
                 "frame_block": 4, "frame_offset": 1, "frame_min": 5},
    # MiniMax H3 defaults verified 2026-11-24 against Comfy-Org's official
    # video_minimax_h3_t2v template: 24 fps, a 32-pixel canvas grid, the
    # res_multistep sampler with the simple scheduler (the template's own
    # KSamplerSelect + BasicScheduler defaults — euler gives noticeably softer
    # video), and a 17-frame temporal block (lengths snap to 17k+5, min 5).
    # Default canvas is 2048x1152 (full size, user decision 2026-12-22: the native 2K
    # clips were the excellent ones; render-small-then-upscale was worse), 8 steps,
    # no turbo LoRA, no automatic upscale (harness realism
    # comparison then was 2K/8-step 8/10, 1344x768/8-step 7/10, 8-step turbo
    # 6/10, 4-step turbo 4.5-5/10, 864x480 3.5/10). 2K stays available when the
    # job names width 2048 and height 1152; 1344x768 + 4-step turbo LoRA is
    # DRAFT mode only (AI instruction text, not enforced here).
    "minimax": {
        "width": 2048, "height": 1152, "fps": 24, "step": 32, "clip_type": "minimax",
        "sampler": "res_multistep", "scheduler": "simple",
        "frame_block": 17, "frame_offset": 5, "frame_min": 5,
    },
    "ltx": {"width": 768, "height": 512, "fps": 24, "step": 32, "clip_type": "ltxv"},
    # WANH3 HYBRID (Long-form 8, 2026-12-22): Wan 2.2 T2V A14B drafts the shot at half the H3 canvas, MiniMax H3
    # makes the final video + audio (ComfyUI-WanH3 pack). Output is H3's: 24 fps, 32-pixel grid, 17k+5 frames.
    "wanh3": {
        "width": 2048, "height": 1152, "fps": 24, "step": 32, "clip_type": "minimax",
        "sampler": "euler", "scheduler": "simple",
        "frame_block": 17, "frame_offset": 5, "frame_min": 5,
    },
    # PSEUDO-HYBRID (Long-form 15): Wan 2.2 I2V animates the opening still, H3 refines it with a partial denoise. Output is H3's:
    # 24 fps, 2048x1152 canvas on a 32-pixel grid, 17k+5 frames; the refine sampler follows the H3 template (res_multistep / simple).
    "wani2vh3": {
        "width": 2048, "height": 1152, "fps": 24, "step": 32, "clip_type": "minimax",
        "sampler": "res_multistep", "scheduler": "simple",
        "frame_block": 17, "frame_offset": 5, "frame_min": 5,
    },
}


def video_render_canvas(family: str, width: int, height: int) -> tuple[int, int]:
    """The canvas a video of this family renders at: the asked size stepped UP to the family's pixel grid, or the
    family's own canvas when the job names no full size. Used by the graph builder and planned_canvas()."""
    vd = _VIDEO_FAMILY_DEFAULTS.get(family, {})
    step = int(vd.get("step") or 16)
    if width and height:
        return int(math.ceil(width / step) * step), int(math.ceil(height / step) * step)
    return int(vd.get("width") or 832), int(vd.get("height") or 480)


def _graph_canvas(graph: Any) -> tuple[int, int] | None:
    """The one literal width x height a stored graph's latent / video nodes name, or None when there is no single one."""
    sizes: set[tuple[int, int]] = set()
    for node in (graph or {}).values():
        if not isinstance(node, dict):
            continue
        cls = str(node.get("class_type") or "")
        if "Latent" not in cls and "ToVideo" not in cls:
            continue
        inputs = node.get("inputs") or {}
        w, h = inputs.get("width"), inputs.get("height")
        if isinstance(w, int) and isinstance(h, int) and w > 0 and h > 0:
            sizes.add((w, h))
    return sizes.pop() if len(sizes) == 1 else None


def planned_canvas(models: list[dict[str, Any]] | None, params: dict[str, Any], recipe_id: str = "",
                   workflow: str = "", reference_image: str = "") -> tuple[int, int] | None:
    """The canvas /api/generate will render this job at, or None when it cannot be known. Display only.

    Follows the same order as the endpoint: the agent's own graph, then a recipe's stored graph, then a library
    workflow (their sizes are submitted as stored), else the freshly built graph."""
    inline = params.get("_inline_graph")
    if isinstance(inline, dict) and inline:
        return _graph_canvas(inline)
    if recipe_id:
        return _graph_canvas((get_recipe_full(recipe_id) or {}).get("workflow_graph"))
    if workflow:
        stored = get_workflow_full(workflow) or get_recipe_full(workflow) or {}
        return _graph_canvas(stored.get("workflow_graph") or stored.get("graph"))
    diffusion: list[dict[str, Any]] = []
    checkpoints: list[dict[str, Any]] = []
    for m in models or []:
        if not isinstance(m, dict) or m.get("svi_extra"):
            continue
        mtype = str(m.get("type") or "").lower()
        fn = str(m.get("filename") or "").strip() or str(m.get("url") or "").rsplit("/", 1)[-1]
        if not fn:
            continue
        if mtype == "diffusion_models" or (mtype in ("checkpoints", "models") and _is_krea2_diffusion(fn)):
            diffusion.append({**m, "filename": fn})
        elif mtype in ("checkpoints", "models"):
            checkpoints.append({**m, "filename": fn})
    if not (diffusion or checkpoints):
        return None
    width, height = int(params.get("width") or 0), int(params.get("height") or 0)
    if int(params.get("frames") or 0) > 0:
        family = ""
        for group in (diffusion or checkpoints, diffusion + checkpoints):
            found = _detect_video_family([m["filename"] for m in group], wanh3_still=models_have_wanh3_still(group))
            if not family or found in ("wanh3", "wani2vh3"):
                family = found
        return video_render_canvas(family, width, height) if family else None
    if reference_image:
        # A still that starts from a picture takes the picture's shape (same two calls as /api/generate).
        from backend.reference_images import canvas_for_reference, image_dimensions, resolve_reference_path
        local = resolve_reference_path(reference_image)
        dims = image_dimensions(local) if local else None
        if dims:
            width, height = canvas_for_reference(dims)
    base = (diffusion or checkpoints)[0]
    return validate_ai_resolution(base, width, height) if width and height else model_max_resolution(base)


_VIDEO_UPSCALERS = ("flashvsr", "seedvr2", "lanczos", "off")
_FLASHVSR_PRESETS = ("Fast (2x Speed)", "Balanced (2x Quality)", "Long Video (Low VRAM)", "High Quality (Best)")
_SEEDVR2_DEFAULT_DIT = "seedvr2_ema_3b_fp8_e4m3fn.safetensors"
_SEEDVR2_DEFAULT_VAE = "ema_vae_fp16.safetensors"


def _norm_upscaler(upscaler: str) -> str:
    """One of flashvsr / seedvr2 / lanczos / off. Unset = off (user decision 2026-12-22: no upscaler by default); unknown = off + warning."""
    v = str(upscaler or "").strip().lower()
    if v in _VIDEO_UPSCALERS:
        return v
    if v:
        logger.warning("[RecipeLib] Unknown video upscaler '%s' (expected one of %s) - using off (no upscale).", v, ", ".join(_VIDEO_UPSCALERS))
    return "off"


def _video_upscale_size(family: str, width: int, height: int, upscale: float, canvas_defaulted: bool, upscaler: str = "") -> tuple[int, int]:
    """(width, height) to upscale the finished video to, or (0, 0) for no upscale.

    User decision 2026-12-22 (reports Long-form 7): video renders at the family's own default canvas and the
    app upscales the finished frames. `upscale` is a size factor: 0 = off, a number above 1 = that factor,
    negative/unset = automatic. Automatic applies ONLY when the canvas was the family default (an explicit
    canvas, such as a requested 2K, is never upscaled; an explicit canvas equal to the family default counts as the default) and targets 1080 lines tall for MiniMax H3 and the
    Wan families. `upscaler` = "off" also disables it. The method (FlashVSR, SeedVR2 or a plain lanczos
    resize) is built by _build_video_upscale()."""
    if _norm_upscaler(upscaler) == "off":
        logger.info("[VideoSpeed] Video upscaler: off (none chosen) - the video is delivered at its render canvas %dx%d.", width, height)
        return 0, 0
    try:
        factor = float(upscale)
    except (TypeError, ValueError):
        factor = -1.0
    if factor == 0:
        return 0, 0
    if factor < 0:
        if not canvas_defaulted or not family or width <= 0 or height <= 0:
            logger.info("[RecipeLib] Video upscale off: automatic upscale needs the family's default canvas (canvas %dx%d, default canvas used: %s).", width, height, canvas_defaulted)
            return 0, 0
        factor = 1080.0 / float(height)
    if factor <= 1.0 or width <= 0 or height <= 0:
        return 0, 0
    up_w = int(round(width * factor / 2.0)) * 2
    up_h = int(round(height * factor / 2.0)) * 2
    logger.info("[RecipeLib] Video upscale target: %dx%d -> %dx%d (x%.2f).", width, height, up_w, up_h, factor)
    return up_w, up_h


def _build_video_upscale(
    graph: dict[str, Any], frames_ref: list, node_id: str, width: int, height: int,
    up_w: int, up_h: int, frame_count: int, upscaler: str = "", preset: str = "", model: str = "",
) -> list:
    """Add the chosen upscaler chain to `graph` and return the new frames reference.

    flashvsr (default): AILab_FlashVSR (scale 2, or 4 when the target is over 2x) then an ImageScale lanczos
      to the exact target size. Needs at least 21 frames, otherwise falls back to lanczos with a warning.
    seedvr2: SeedVR2 DiT + VAE loaders and SeedVR2VideoUpscaler (resolution = target short edge), then an
      exact-size ImageScale. lanczos: the plain resize. Node ids are `node_id` + a letter suffix."""
    kind = _norm_upscaler(upscaler)
    if kind == "flashvsr" and int(frame_count or 0) < 21:
        logger.warning(
            "[RecipeLib] FlashVSR needs at least 21 frames but this clip/piece has %d - using the plain lanczos resize instead.",
            int(frame_count or 0),
        )
        kind = "lanczos"
    ref = frames_ref
    if kind == "flashvsr":
        _preset = str(preset or "").strip() or _FLASHVSR_PRESETS[0]
        if _preset not in _FLASHVSR_PRESETS:
            logger.warning("[RecipeLib] FlashVSR preset '%s' is not one of %s - using '%s'.", _preset, list(_FLASHVSR_PRESETS), _FLASHVSR_PRESETS[0])
            _preset = _FLASHVSR_PRESETS[0]
        # x2 covers up to 2.5x (a 480-line render going to 1080 lines is 2.25x: x2 then an exact resize - x4 on every piece costs far more time).
        _scale = 4 if (width > 0 and up_w > 2.5 * width) or (height > 0 and up_h > 2.5 * height) else 2
        graph[node_id + "a"] = {
            "class_type": "AILab_FlashVSR",
            "inputs": {"frames": ref, "preset": _preset, "scale": _scale, "unload_model": True, "seed": 1},
        }
        ref = [node_id + "a", 0]
        logger.info("[RecipeLib] Video upscaler: FlashVSR (preset '%s', x%d) then an exact resize to %dx%d.", _preset, _scale, up_w, up_h)
    elif kind == "seedvr2":
        _dit = str(model or "").strip() or _SEEDVR2_DEFAULT_DIT
        graph[node_id + "a"] = {"class_type": "SeedVR2LoadDiTModel", "inputs": {"model": _dit, "device": "cuda:0"}}
        graph[node_id + "b"] = {"class_type": "SeedVR2LoadVAEModel", "inputs": {"model": _SEEDVR2_DEFAULT_VAE, "device": "cuda:0"}}
        graph[node_id + "c"] = {
            "class_type": "SeedVR2VideoUpscaler",
            "inputs": {
                "image": ref, "dit": [node_id + "a", 0], "vae": [node_id + "b", 0], "seed": 42,
                "resolution": int(min(up_w, up_h)), "max_resolution": 0, "batch_size": 5,
                "uniform_batch_size": False, "color_correction": "lab",
            },
        }
        ref = [node_id + "c", 0]
        logger.info("[RecipeLib] Video upscaler: SeedVR2 (%s, short edge %d) then an exact resize to %dx%d.", _dit, min(up_w, up_h), up_w, up_h)
    else:
        logger.info("[RecipeLib] Video upscaler: plain lanczos resize to %dx%d.", up_w, up_h)
    graph[node_id] = {
        "class_type": "ImageScale",
        "inputs": {"image": ref, "upscale_method": "lanczos", "width": up_w, "height": up_h, "crop": "disabled"},
    }
    return [node_id, 0]


def _wan_fps_plan(out_fps: int) -> tuple[int, int]:
    """(RIFE multiplier, keep-every-Nth) that turns Wan's native 16 fps into `out_fps`: 24 = x3 then every 2nd frame,
    32 = x2, 48 = x3; anything else (16 or unknown) = (1, 1) = no interpolation. Used by the wan_output_fps setting."""
    return {24: (3, 2), 32: (2, 1), 48: (3, 1)}.get(int(out_fps or 0), (1, 1))


def _add_piece_interpolation(
    graph: dict[str, Any], frames_ref: list, node_id: str, multiplier: int, interpolate_model: str,
) -> list:
    """Add ComfyUI's own frame-interpolation step (FrameInterpolate) for ONE piece and return the new frames
    reference. The model loader is shared: it is created once under id "45" and reused by every piece.
    Raises the same plain error as a single-pass clip when no interpolation model was queued."""
    if not str(interpolate_model or "").strip():
        raise ValueError(
            "Frame interpolation was requested but no frame-interpolation model is queued. "
            "Queue one (models_search 'rife' or 'film') with model_type 'frame_interpolation'."
        )
    if "45" not in graph:
        graph["45"] = {"class_type": "FrameInterpolationModelLoader", "inputs": {"model_name": str(interpolate_model)}}
    graph[node_id] = {
        "class_type": "FrameInterpolate",
        "inputs": {"interp_model": ["45", 0], "images": frames_ref, "multiplier": int(multiplier)},
    }
    return [node_id, 0]


# LONG-FORM 14 - MOTION CARRIED ACROSS PIECE JOINS. Instead of starting piece N+1 from ONE picture (which restarts the motion:
# the clip reads as a new shot), the last _CHAIN_CARRY_FRAMES decoded frames of piece N are anchored at frame 0 of piece N+1
# with MiniMaxH3AddGuide (ComfyUI core, comfy_extras/nodes_minimax_h3.py: a multi-frame image batch is anchored as a clip and
# cropped to a valid 17k+5 frame count - 5 is the smallest valid count). The model then sees the motion's direction and speed.
# The first K frames of the new piece overlap the previous piece's last K frames; the app drops that overlap at the join.
_CHAIN_CARRY_FRAMES = 5


def _chain_carry(seg: int) -> int:
    """How many frames are carried across a join for pieces of `seg` frames. 1 = the old single-picture chain (only used
    when a piece is too short to hold the carried clip plus new frames)."""
    return _CHAIN_CARRY_FRAMES if int(seg) >= _CHAIN_CARRY_FRAMES + 17 else 1


def _chain_piece_count(frames: int, seg: int, carry: int) -> int:
    """Pieces needed to deliver `frames` frames: piece 1 gives `seg`, every later piece adds `seg - carry` new frames."""
    import math as _pm
    frames, seg, carry = int(frames), int(seg), int(carry)
    if seg <= 0 or frames <= seg:
        return 1
    return 1 + int(_pm.ceil((frames - seg) / float(max(1, seg - carry))))


def _chain_overlap_drop(carry: int, interp: int) -> int:
    """Frames to drop from the START of a later piece AS SAVED so no frame repeats. The carried frames are the new
    piece's frames 0..carry-1 and its frame carry-1 equals the previous piece's last frame. With interpolation x f the
    saved piece holds original frame j at index j*f, so indexes 0..(carry-1)*f are duplicates: (carry-1)*f + 1 frames.
    (carry 1, any f -> 1: the old single-picture chain.)"""
    return (int(carry) - 1) * max(1, int(interp)) + 1


def _chain_carry_frames(graph: dict[str, Any], prev_decode: list, node_id: str, decoded_len: int, carry: int) -> list:
    """The previous piece's last `carry` decoded frames (ImageFromBatch from batch_index decoded_len-carry)."""
    graph[node_id] = {
        "class_type": "ImageFromBatch",
        "inputs": {"image": prev_decode, "batch_index": max(0, int(decoded_len) - int(carry)), "length": int(carry)},
    }
    return [node_id, 0]


def _clean_piece_beats(piece_beats: Any) -> list[dict[str, Any]]:
    """Valid timed beats only, sorted by start. Bad entries are skipped with a log line (never an error)."""
    out: list[dict[str, Any]] = []
    if piece_beats in (None, "", [], {}):
        return out
    if isinstance(piece_beats, str):
        try:
            import json as _pj
            piece_beats = _pj.loads(piece_beats)
        except Exception as exc:
            logger.warning("[Recipe] piece_beats was text that is not valid JSON (%s) - ignored.", exc)
            return out
    if not isinstance(piece_beats, (list, tuple)):
        logger.warning("[Recipe] piece_beats must be a list of {start_s, text}; found %s - ignored.", type(piece_beats).__name__)
        return out
    for idx, beat in enumerate(piece_beats):
        try:
            start = float(beat.get("start_s"))
            text = str(beat.get("text") or "").strip()
        except Exception:
            logger.warning("[Recipe] piece_beats entry %d is not {start_s: number, text: string} (found %r) - skipped.", idx, beat)
            continue
        if start != start or start < 0 or not text:
            logger.warning("[Recipe] piece_beats entry %d has start_s=%r and %d character(s) of text - skipped.", idx, beat.get("start_s"), len(text))
            continue
        out.append({"start_s": start, "text": text})
    out.sort(key=lambda b: b["start_s"])
    return out


def _piece_prompt(prompt: str, piece_beats: Any, piece_start_s: float, piece_end_s: float, label: str = "") -> str:
    """The text for ONE piece: the shared whole-video prompt plus the timed beats whose window overlaps the piece.

    A beat runs from its start_s to the next beat's start_s (the last beat runs to the end of the video). Beats are listed
    in order with times relative to the piece start. No beats (or none overlapping) -> the prompt unchanged.
    Reusable by every chained video family."""
    beats = _clean_piece_beats(piece_beats)
    if not beats:
        return prompt
    used: list[str] = []
    lines: list[str] = []
    for i, b in enumerate(beats):
        b_start = b["start_s"]
        b_end = beats[i + 1]["start_s"] if i + 1 < len(beats) else float("inf")
        if b_start < piece_end_s and b_end > piece_start_s:
            rel_a = max(0.0, b_start - piece_start_s)
            rel_b = min(piece_end_s, b_end) - piece_start_s
            lines.append("- %.1f s to %.1f s: %s" % (rel_a, rel_b, b["text"]))
            used.append("%.1f:%s" % (b_start, b["text"][:40]))
    logger.info("[Recipe] piece %s (%.1f-%.1f s): beats used %s", label or "?", piece_start_s, piece_end_s, used)
    if not lines:
        return prompt
    return str(prompt).rstrip() + "\n\nWhat happens during this piece, in order (times from the start of this piece):\n" + "\n".join(lines)


# WanH3 Hybrid settings (Long-form 8). Values follow the pack's own base example workflow
# (ComfyUI-WanH3 examples/WanH3_Sample_Base.json, read 2026-12-22): the base Wan schedule (31 sigmas, split after
# the 20th = 20 high + 11 low steps, shift 12, CFG 3.5, euler), the opening end finished, the closing end one low
# step, both ends "Semantic only", motion "Phase" when its requirements are met (else "H3 pace").
_WANH3_PACK_URL = "https://github.com/boobkake22/ComfyUI-WanH3"
_WANH3_SIGMAS = (
    "1, 0.9971642, 0.9941458, 0.99082565, 0.98737776, 0.9836839, 0.97959185, 0.97530997, 0.9706855, 0.9655172, "
    "0.96005756, 0.9541008, 0.9473684, 0.9401686, 0.93220836, 0.9230769, 0.9131498, 0.9019744, 0.8888889, 0.876, "
    "0.87433, 0.8575097, 0.8372093, 0.8138177, 0.7856744, 0.75, 0.70638, 0.6499596, 0.5714286, 0.46286702, "
    "0.29694322, 0"
)
_WANH3_SPLIT_STEP = 20
_WANH3_SHIFT = 12.0
_WANH3_CFG = 3.5
_WANH3_DRAFT_SCALE = 0.5        # the Wan draft is rendered at half the H3 canvas (the pack's sample: 672x384 -> 896x512)
_WANH3_DRAFT_MAX_SECONDS = 5    # Wan 2.2 A14B drafts are 16 fps; 81 frames (5 s) is its native length
_WANH3_DEFAULT_NEGATIVE = (
    "overexposure, static image, subtitles, text, watermark, muddy colors, blurry outlines, compression artifacts, "
    "flickering, unstable shapes, distorted geometry, temporal jumps"
)


def _build_wanh3_video_graph(
    *, graph: dict[str, Any], diffusion: list[dict[str, Any]], checkpoints: list[dict[str, Any]],
    text_encoders: list[dict[str, Any]], vaes: list[dict[str, Any]], loras: list[dict[str, Any]],
    prompt: str, negative_prompt: str, steps: int, sampler: str, scheduler: str, width: int, height: int,
    seed: int, frames: int, fps: float, segment_frames: int, models: list[dict[str, Any]],
    reference_image: str, last_frame_image: str, refine: float, interpolate: int, interpolate_model: str,
    upscale: float, upscaler: str, upscaler_preset: str, upscaler_model: str, canvas_defaulted: bool,
    piece_beats: Any = None, pseudo_refine_denoise: float = 0.12, pseudo_refine_mode: str = "core",
    pseudo_sound: bool = False, cfg: float = 0.0,
) -> dict[str, Any]:
    """The WanH3 Hybrid video graph: Wan 2.2 T2V A14B drafts the shot, MiniMax H3 makes the final video + audio.

    Verified 2026-12-22 against the pack's own source (github.com/boobkake22/ComfyUI-WanH3: __init__.py
    NODE_CLASS_MAPPINGS, wanh3/nodes.py INPUT_TYPES/RETURN_TYPES, examples/WanH3_Sample_Base.json):
      YAWWanReferencePreparationV20  (handoff, draft, vae, low_guider, low_sampler, low_sigmas, opening_finish,
                                      closing_finish) -> references, prepared_pair, finish_report
      YAWH3WanGuidanceV20            (references, clip, vae, prompt, width, height, length, sigmas, sampler,
                                      opening_adherence, closing_adherence, motion, auto_prompt_header)
                                      -> positive, av_latent, sampler, effective_settings
    Wiring = the sample: Wan high sampler -> handoff, its decode -> draft; H3 BasicGuider(positive) +
    SamplerCustomAdvanced(av_latent, sampler) -> VAEDecode + VAEDecodeAudio.

    LONG CLIPS: piece 1 is the full hybrid (Wan T2V draft -> H3). Pieces 2+ use the PSEUDO-HYBRID route (user decision 2026-12-22):
    Wan 2.2 I2V animates the previous piece's LAST frame, then MiniMax H3 refines it with a partial denoise - the same stage
    as the pseudo-hybrid family ("wani2vh3", see _pseudo_h3_refine_stage). Each piece is interpolated (if asked), upscaled (if
    asked) and written as its own mp4 on the pod. The first frame of a later piece repeats the previous last frame and is
    dropped at the join (carry 1). Later pieces are at most _PSEUDO_PIECE_CAP frames (one 81-frame Wan I2V clip).
    LoRAs: those named for Wan go on the Wan draft models (high/low by filename); every other LoRA goes on the H3 model.
    Motion: "Phase" (Wan sets timing) when its requirements hold, else "H3 pace" (logged).
    A START STILL (2026-12-24): a job given a reference picture starts piece 1 from it - Wan 2.2 I2V drafts from the still (half-scale
    internal draft) and H3 renders the final clip at full resolution with its opening adherence set to "Native" (the still is the exact
    first frame). Without a still the hybrid is text-to-video, exactly as before. A last-frame picture is still refused."""
    import math as _m
    if last_frame_image:
        raise ValueError(
            "WanH3 Hybrid cannot take a last-frame picture (only a starting still, or none). Remove the last-frame picture, "
            "or use MiniMax H3 alone for a clip with a picture at each end."
        )
    _has_still = bool(reference_image)
    _vd = _VIDEO_FAMILY_DEFAULTS["wanh3"]
    _dit = list(diffusion) + list(checkpoints)

    def _fn(m: dict[str, Any]) -> str:
        return str(m.get("filename") or "")

    def _pick(items: list[dict[str, Any]], *must: str, none_of: tuple[str, ...] = ()) -> str:
        for m in items:
            n = _fn(m).lower()
            if all(t in n for t in must) and not any(t in n for t in none_of):
                return _fn(m)
        return ""

    _wan_kind = "i2v" if _has_still else "t2v"
    wan_high = _pick(_dit, "wan", _wan_kind, "high")
    wan_low = _pick(_dit, "wan", _wan_kind, "low")
    h3_dit_item = next((m for m in _dit if "minimax" in _fn(m).lower()), None)
    wan_enc = _pick(text_encoders, "umt5")
    h3_enc = _pick(text_encoders, "minimax") or _pick(text_encoders, "qwen3vl")
    wan_vae = _pick(vaes, "wan", none_of=("minimax",))
    from backend.speed_switches import prefer_h3_vae as _prefer_h3_vae, apply_h3_model_patches as _h3_patches
    h3_vae = _prefer_h3_vae([_fn(m) for m in vaes if "minimax" in _fn(m).lower() and "video" in _fn(m).lower() and "audio" not in _fn(m).lower()])
    h3_avae = _pick(vaes, "minimax", "audio")
    _missing = [label for label, v in (
        ("Wan 2.2 %s HIGH-noise expert (%s)" % (_wan_kind.upper(), _WAN_I2V_HIGH if _has_still else "wan2.2_t2v_high_noise_14B_fp8_scaled.safetensors"), wan_high),
        ("Wan 2.2 %s LOW-noise expert (%s)" % (_wan_kind.upper(), _WAN_I2V_LOW if _has_still else "wan2.2_t2v_low_noise_14B_fp8_scaled.safetensors"), wan_low),
        ("MiniMax H3 diffusion model / checkpoint", _fn(h3_dit_item) if h3_dit_item else ""),
        ("Wan text encoder (umt5_xxl_fp8_e4m3fn_scaled.safetensors)", wan_enc),
        ("H3 text encoder (qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors)", h3_enc),
        ("Wan VAE (wan_2.1_vae.safetensors)", wan_vae),
        ("H3 video VAE (minimax_h3_video_vae_fp16.safetensors)", h3_vae),
        ("H3 audio VAE (minimax_h3_audio_vae_fp32.safetensors)", h3_avae),
    ) if not v]
    if _missing:
        raise ValueError(
            "WanH3 Hybrid needs BOTH the Wan 2.2 and the MiniMax H3 file sets queued. Missing: " + "; ".join(_missing) + "."
        )
    h3_dit = _fn(h3_dit_item)
    h3_is_unet = any(m is h3_dit_item for m in diffusion)

    # ---- sizes, frames and fps ----
    _fps = float(fps) if fps and fps > 0 else float(_vd.get("fps") or 24)
    _frames = max(5, int(frames))
    _frames += (5 - _frames) % 17
    _seg = int(segment_frames or 0)
    if _seg <= 0 and _frames > 0:
        try:
            from backend.video_segments import plan_segment_frames as _plan_seg
            _seg = int(_plan_seg(models, width, height, _frames) or 0)
        except Exception as _plan_exc:
            logger.info("[RecipeLib] Long-video planning skipped (%s) - the clip generates in one shot.", _plan_exc)
    _seg = max(5, _seg + ((5 - _seg) % 17)) if _seg > 0 else 0
    if 0 < _seg < _frames and _seg > _PSEUDO_PIECE_CAP:
        logger.info("[RecipeLib] WanH3 Hybrid: the planned %d-frame pieces are cut to %d frames - pieces 2+ are one Wan I2V clip (81 frames at 16 fps).", _seg, _PSEUDO_PIECE_CAP)
        _seg = _PSEUDO_PIECE_CAP
    # Pieces 2+ start from ONE picture (the previous last frame), so a single frame repeats at each join.
    _carry = 1
    _n = _chain_piece_count(_frames, _seg, _carry) if 0 < _seg < _frames else 1
    _piece = _seg if _n > 1 else _frames
    logger.info(
        "[Recipe] expected %d piece(s) from the plan (%d requested frame(s), %d-frame pieces, %d carried frame(s) per join); timed beats %s.",
        _n, _frames, _piece, _carry if _n > 1 else 0, "given" if _clean_piece_beats(piece_beats) else "not given",
    )
    _i2v_high = _i2v_low = ""
    if _n > 1:
        _i2v_high = _pick(list(models or []), "wan", "i2v", "high")
        _i2v_low = _pick(list(models or []), "wan", "i2v", "low")
        _need = [lbl for lbl, v in (("Wan 2.2 I2V HIGH-noise expert (%s)" % _WAN_I2V_HIGH, _i2v_high),
                                    ("Wan 2.2 I2V LOW-noise expert (%s)" % _WAN_I2V_LOW, _i2v_low),
                                    ("a frame-interpolation model (type frame_interpolation)", str(interpolate_model or "").strip())) if not v]
        if _need:
            raise ValueError(
                "This WanH3 video has %d pieces. Pieces 2 and later are made by Wan 2.2 image-to-video from the previous last frame and then "
                "refined by H3, which needs files that are not queued: %s. They are added automatically when the job is queued with its frame count; "
                "queue them (model_type diffusion_models / frame_interpolation) and retry." % (_n, "; ".join(_need))
            )
    _wan_w = max(16, int(round(width * _WANH3_DRAFT_SCALE / 16.0)) * 16)
    _wan_h = max(16, int(round(height * _WANH3_DRAFT_SCALE / 16.0)) * 16)
    _wan_secs = max(1, min(_WANH3_DRAFT_MAX_SECONDS, int(_m.ceil(_piece / 24.0))))
    _wan_len = 16 * _wan_secs + 1
    _sampler = sampler if sampler and sampler != "dpmpp_2m" else str(_vd.get("sampler") or "euler")
    _sched = scheduler if scheduler and scheduler != "karras" else str(_vd.get("scheduler") or "simple")
    # Phase ("Wan drives timing") needs: a draft of exactly 16*s+1 frames whose H3 length is 5+17*((24*s-5+16)//17)
    # (pack conditioning.check_draft), plain euler on H3, and Wan/H3 aspect within 6% (nodes._check_phase_aspect).
    # Otherwise fall back to "H3 pace" (never fail the job).
    _motion = "H3 pace"
    _phase_secs = next((s2 for s2 in range(1, 601) if 5 + 17 * ((24 * s2 - 5 + 16) // 17) == _piece), 0)
    _sm_, _lg_ = sorted((_wan_w * height, width * _wan_h))
    _why = ""
    if not _phase_secs:
        _why = "the H3 piece length of %d frames does not match any whole-second Wan draft (needs 5+17k frames for 16*s+1 draft frames)" % _piece
    elif _sampler != "euler":
        _why = "Phase needs plain euler on H3 but the sampler is '%s'" % _sampler
    elif _sm_ <= 0 or 100 * (_lg_ - _sm_) > 6 * _sm_:
        _why = "the Wan draft %dx%d and the H3 canvas %dx%d differ in shape by more than 6%%" % (_wan_w, _wan_h, width, height)
    if _why:
        logger.info("[RecipeLib] WanH3 Hybrid: using 'H3 pace' (H3 sets its own timing) instead of 'Phase' (Wan sets timing) because %s.", _why)
    else:
        _motion = "Phase"
        _wan_secs = _phase_secs
        _wan_len = 16 * _wan_secs + 1
        logger.info("[RecipeLib] WanH3 Hybrid: motion = Phase - H3 follows Wan's timing; Wan draft %d s (%d frames) matches the %d-frame H3 piece.", _wan_secs, _wan_len, _piece)
    _steps = max(1, int(steps))
    _neg_text = str(negative_prompt or "").strip() or _WANH3_DEFAULT_NEGATIVE
    logger.info(
        "[RecipeLib] Building a WANH3 HYBRID video: Wan draft %dx%d, %d frames (%d s, 16 fps) -> H3 final %dx%d at %.0f fps, "
        "%d H3 frame(s) in %d piece(s) of %d; H3 %d step(s) %s/%s; Wan files %s + %s; H3 file %s.",
        _wan_w, _wan_h, _wan_len, _wan_secs, width, height, _fps, _frames, _n, _piece, _steps, _sampler, _sched,
        wan_high, wan_low, h3_dit,
    )

    # ---- Wan side (the draft) ----
    # crd_own_loras: every LoRA is wired by this builder (Wan LoRAs on the Wan experts, the rest on H3); the server must not insert its generic chain.
    graph["w4h"] = {"class_type": "UNETLoader", "inputs": {"unet_name": wan_high, "weight_dtype": "default"},
                    "_meta": {"title": "Wan high expert", "crd_own_loras": True}}
    graph["w4l"] = {"class_type": "UNETLoader", "inputs": {"unet_name": wan_low, "weight_dtype": "default"}}
    # LoRAs: Wan LoRAs go on the Wan draft models (high/low by filename, neither = both); the rest on H3.
    wan_hm: list[Any] = ["w4h", 0]
    wan_lm: list[Any] = ["w4l", 0]
    h3_loras: list[tuple[str, float]] = []
    wan_lora_dicts: list[dict[str, Any]] = []     # the same Wan LoRAs, reused on the Wan I2V experts of pieces 2+
    _next_id = 1
    for lora in loras:
        _lf = _fn(lora).strip()
        if not _lf:
            continue
        try:
            _st = float(lora.get("strength")) if lora.get("strength") is not None else 0.8
        except (TypeError, ValueError):
            _st = 0.8
        _ln = _lf.lower()
        if "wan" in _ln and "minimax" not in _ln and "h3" not in _ln:
            wan_lora_dicts.append({"filename": _lf, "strength": _st})
            _hi, _lo = "high" in _ln, "low" in _ln
            _to_h = _hi or not _lo
            _to_l = _lo or not _hi
            if _has_still and "t2v" in _ln:
                logger.warning(
                    "[RecipeLib] WanH3 Hybrid: LoRA '%s' looks like a text-to-video (T2V) Wan LoRA, but this clip starts from a still so the draft "
                    "uses the picture-to-video experts - it is applied anyway, its effect is unverified.", _lf,
                )
            elif (not _has_still) and "i2v" in _ln:
                logger.warning(
                    "[RecipeLib] WanH3 Hybrid: LoRA '%s' looks like a picture-to-video (I2V) Wan LoRA, but the hybrid drafts with "
                    "text-to-video - it is applied anyway, its effect is unverified.", _lf,
                )
            if _to_h:
                graph["wlh%d" % _next_id] = {"class_type": "LoraLoaderModelOnly", "inputs": {"lora_name": _lf, "strength_model": _st, "model": wan_hm}}
                wan_hm = ["wlh%d" % _next_id, 0]
                _next_id += 1
            if _to_l:
                graph["wll%d" % _next_id] = {"class_type": "LoraLoaderModelOnly", "inputs": {"lora_name": _lf, "strength_model": _st, "model": wan_lm}}
                wan_lm = ["wll%d" % _next_id, 0]
                _next_id += 1
            logger.info("[RecipeLib] WanH3 Hybrid: LoRA '%s' strength %s -> Wan draft (%s).", _lf, _st,
                        "high+low experts" if _to_h and _to_l else ("high-noise expert" if _to_h else "low-noise expert"))
        else:
            h3_loras.append((_lf, _st))
    graph["w5h"] = {"class_type": "ModelSamplingSD3", "inputs": {"model": wan_hm, "shift": _WANH3_SHIFT}}
    graph["w5l"] = {"class_type": "ModelSamplingSD3", "inputs": {"model": wan_lm, "shift": _WANH3_SHIFT}}
    graph["w10"] = {"class_type": "CLIPLoader", "inputs": {"clip_name": wan_enc, "type": "wan"}}
    graph["w11"] = {"class_type": "VAELoader", "inputs": {"vae_name": wan_vae}}
    _p1_text = _piece_prompt(prompt, piece_beats, 0.0, _piece / float(_fps), "1") if _fps else prompt
    graph["w6"] = {"class_type": "CLIPTextEncode", "inputs": {"text": _p1_text, "clip": ["w10", 0]}}
    graph["w7"] = {"class_type": "CLIPTextEncode", "inputs": {"text": _neg_text, "clip": ["w10", 0]}}
    # The job's cfg reaches the Wan draft guiders when it is a real Wan-range value (0-7 exclusive of the generic 7.0 default).
    _draft_cfg = float(cfg) if cfg and 0 < float(cfg) < 7 else _WANH3_CFG
    logger.info("[RecipeLib] WanH3 Hybrid: seed %s, %d H3 step(s), scheduler %s, Wan draft cfg %s (job cfg %s) are written into the graph's own nodes.", seed, _steps, _sched, _draft_cfg, cfg)
    if _has_still:
        # START STILL: the still, scaled to the half-scale Wan draft canvas, is Wan I2V's first frame; its conditioning feeds both guiders.
        graph["w24a"] = {"class_type": "LoadImage", "inputs": {"image": reference_image}}
        graph["w24b"] = {"class_type": "ImageScale",
                         "inputs": {"image": ["w24a", 0], "upscale_method": "lanczos", "width": _wan_w, "height": _wan_h, "crop": "disabled"}}
        graph["w25"] = {"class_type": "WanImageToVideo",
                        "inputs": {"positive": ["w6", 0], "negative": ["w7", 0], "vae": ["w11", 0], "width": _wan_w, "height": _wan_h,
                                   "length": _wan_len, "batch_size": 1, "start_image": ["w24b", 0]}}
        _dpos, _dneg, _dlat = ["w25", 0], ["w25", 1], ["w25", 2]
        logger.info("[RecipeLib] WanH3 Hybrid: starting from still %s -> Wan I2V draft %dx%d, H3 opening Native (the still is the exact first frame).",
                    reference_image, _wan_w, _wan_h)
    else:
        graph["w25"] = {"class_type": "EmptyHunyuanLatentVideo", "inputs": {"width": _wan_w, "height": _wan_h, "length": _wan_len, "batch_size": 1}}
        _dpos, _dneg, _dlat = ["w6", 0], ["w7", 0], ["w25", 0]
        logger.info("[RecipeLib] WanH3 Hybrid: no starting still -> text-to-video Wan draft, H3 opening Semantic only.")
    graph["w20"] = {"class_type": "CFGGuider", "inputs": {"model": ["w5h", 0], "positive": _dpos, "negative": _dneg, "cfg": _draft_cfg}}
    graph["w21"] = {"class_type": "CFGGuider", "inputs": {"model": ["w5l", 0], "positive": _dpos, "negative": _dneg, "cfg": _draft_cfg}}
    graph["w22"] = {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}}
    graph["w23"] = {"class_type": "ManualSigmas", "inputs": {"sigmas": _WANH3_SIGMAS}}
    graph["w24"] = {"class_type": "SplitSigmas", "inputs": {"sigmas": ["w23", 0], "step": _WANH3_SPLIT_STEP}}
    graph["w26"] = {"class_type": "RandomNoise", "inputs": {"noise_seed": int(seed)}}
    graph["w27"] = {
        "class_type": "SamplerCustomAdvanced",
        "inputs": {"noise": ["w26", 0], "guider": ["w20", 0], "sampler": ["w22", 0], "sigmas": ["w24", 0], "latent_image": _dlat},
    }
    graph["w28"] = {"class_type": "VAEDecode", "inputs": {"samples": ["w27", 1], "vae": ["w11", 0]}}
    graph["w30"] = {
        "class_type": "YAWWanReferencePreparationV20",
        "inputs": {
            "handoff": ["w27", 0], "draft": ["w28", 0], "vae": ["w11", 0], "low_guider": ["w21", 0],
            "low_sampler": ["w22", 0], "low_sigmas": ["w24", 1],
            "opening_finish": "One low step" if _has_still else "Finished window", "closing_finish": "One low step",
        },
    }

    # ---- H3 side (the final video + audio) ----
    if h3_is_unet:
        graph["h4"] = {"class_type": "UNETLoader", "inputs": {"unet_name": h3_dit, "weight_dtype": "default"}}
    else:
        graph["h4"] = {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": h3_dit}}
    h3_model: list[Any] = ["h4", 0]
    for _lf, _st in h3_loras:
        _nid = "hl%d" % _next_id
        _next_id += 1
        graph[_nid] = {"class_type": "LoraLoaderModelOnly", "inputs": {"lora_name": _lf, "strength_model": _st, "model": h3_model}}
        h3_model = [_nid, 0]
        logger.info("[RecipeLib] WanH3 Hybrid: LoRA '%s' strength %s -> H3 model.", _lf, _st)
    h3_model = _h3_patches(graph, h3_model, "hsp", "WanH3 hybrid H3 model")
    graph["h10"] = {"class_type": "CLIPLoader", "inputs": {"clip_name": h3_enc, "type": "minimax"}}
    graph["h11"] = {"class_type": "VAELoader", "inputs": {"vae_name": h3_vae}}
    graph["h12"] = {"class_type": "VAELoader", "inputs": {"vae_name": h3_avae}}
    graph["h21"] = {"class_type": "BasicScheduler", "inputs": {"model": h3_model, "scheduler": _sched, "steps": _steps, "denoise": 1.0}}
    graph["h22"] = {"class_type": "KSamplerSelect", "inputs": {"sampler_name": _sampler}}

    # ---- shared nodes for pieces 2+ (pseudo-hybrid: Wan I2V from the previous last frame, then the H3 partial-denoise refine) ----
    _ps_den = _PSEUDO_REFINE_DENOISE
    _ps_mode = "core"
    _ps_sound = False
    _ps_f = int(interpolate) if int(interpolate) > 1 else 1
    if _n > 1:
        try:
            _ps_den = float(pseudo_refine_denoise)
        except (TypeError, ValueError):
            _ps_den = _PSEUDO_REFINE_DENOISE
        _ps_den_c = min(0.99, max(0.01, _ps_den))
        if _ps_den_c != _ps_den:
            logger.warning("[RecipeLib] WanH3 Hybrid: refine strength %s is outside 0.01-0.99 - using %.2f.", pseudo_refine_denoise, _ps_den_c)
        _ps_den = _ps_den_c
        _ps_mode = str(pseudo_refine_mode or "core").strip().lower()
        if _ps_mode not in ("core", "pack"):
            logger.warning("[RecipeLib] WanH3 Hybrid: refine mode '%s' is not 'core' or 'pack' - using 'core'.", pseudo_refine_mode)
            _ps_mode = "core"
        # Piece 1 comes with H3 sound, so later pieces always get the sound pass too (a film must not change from sound to silence).
        _ps_sound = True
        _ps_vd = _VIDEO_FAMILY_DEFAULTS["wani2vh3"]
        _ps_sampler = str(_ps_vd.get("sampler") or "res_multistep")
        _ps_sched = str(_ps_vd.get("scheduler") or "simple")
        _ps_wsteps = max(2, int(steps))
        _ps_wsplit = max(1, _ps_wsteps // 2)
        _ps_ww = max(16, int(round(width * _PSEUDO_WAN_SCALE / 16.0)) * 16)
        _ps_wh = max(16, int(round(height * _PSEUDO_WAN_SCALE / 16.0)) * 16)
        _ps_wlen = _pseudo_wan_len(_piece)
        graph["pw4h"] = {"class_type": "UNETLoader", "inputs": {"unet_name": _i2v_high, "weight_dtype": "default"}}
        graph["pw4l"] = {"class_type": "UNETLoader", "inputs": {"unet_name": _i2v_low, "weight_dtype": "default"}}
        _ps_hi, _ps_lo = _wan_user_lora_chain(graph, wan_lora_dicts, ["pw4h", 0], ["pw4l", 0], 7000)
        graph["pw5h"] = {"class_type": "ModelSamplingSD3", "inputs": {"model": _ps_hi, "shift": _PSEUDO_WAN_SHIFT}}
        graph["pw5l"] = {"class_type": "ModelSamplingSD3", "inputs": {"model": _ps_lo, "shift": _PSEUDO_WAN_SHIFT}}
        graph["ph20"] = {"class_type": "MiniMaxH3SigmaShift", "inputs": {"model": h3_model, "shift_video": 12.0, "shift_audio": 3.0}}
        graph["ph21"] = {"class_type": "BasicScheduler", "inputs": {"model": ["ph20", 0], "scheduler": _ps_sched, "steps": _PSEUDO_REFINE_STEPS, "denoise": _ps_den}}
        graph["ph22"] = {"class_type": "KSamplerSelect", "inputs": {"sampler_name": _ps_sampler}}
        graph["ph23"] = {"class_type": "BasicScheduler", "inputs": {"model": ["ph20", 0], "scheduler": _ps_sched, "steps": _PSEUDO_REFINE_STEPS, "denoise": 1.0}}
        logger.info(
            "[RecipeLib] WanH3 Hybrid: pieces 2-%d use the PSEUDO-HYBRID route - Wan I2V %dx%d, %d frames (16 fps) from the previous last frame, "
            "x3 interpolation + every 2nd frame (24 fps), H3 refine %dx%d, mode '%s', strength %.2f, %d step(s), %s/%s, sound pass ON; "
            "Wan files %s + %s; %d Wan LoRA(s) on the I2V experts.",
            _n, _ps_ww, _ps_wh, _ps_wlen, width, height, _ps_mode, _ps_den, _PSEUDO_REFINE_STEPS, _ps_sampler, _ps_sched, _i2v_high, _i2v_low,
            len(wan_lora_dicts),
        )
        if any("i2v" not in str(l.get("filename") or "").lower() for l in wan_lora_dicts):
            logger.warning("[RecipeLib] WanH3 Hybrid: Wan LoRAs named for text-to-video are also applied to the I2V experts of pieces 2+ - their effect there is unverified.")

    _prev_last: list[Any] | None = None
    _dec_ref: list[Any] = []
    _aud_ref: list[Any] = []
    for _i in range(_n):
        _p = f"h{40 + _i * 10}"                  # piece base id (h40, h50, ...)
        if _i == 0:
            graph[_p + "n"] = {"class_type": "RandomNoise", "inputs": {"noise_seed": int(seed) + 1 + _i}}
            graph[_p + "g"] = {
                "class_type": "YAWH3WanGuidanceV20",
                "inputs": {
                    "references": ["w30", 0], "clip": ["h10", 0], "vae": ["h11", 0], "prompt": _p1_text,
                    "width": width, "height": height, "length": _piece, "sigmas": ["h21", 0], "sampler": ["h22", 0],
                    "opening_adherence": "Native" if _has_still else "Semantic only", "closing_adherence": "Semantic only",
                    "motion": _motion, "auto_prompt_header": True,
                },
            }
            _positive, _latent, _smp = [_p + "g", 0], [_p + "g", 1], [_p + "g", 2]
            graph[_p + "b"] = {"class_type": "BasicGuider", "inputs": {"model": h3_model, "conditioning": _positive}}
            graph[_p + "s"] = {
                "class_type": "SamplerCustomAdvanced",
                "inputs": {"noise": [_p + "n", 0], "guider": [_p + "b", 0], "sampler": _smp, "sigmas": ["h21", 0], "latent_image": _latent},
            }
            graph[_p + "d"] = {"class_type": "VAEDecode", "inputs": {"samples": [_p + "s", 0], "vae": ["h11", 0]}}
            graph[_p + "a"] = {"class_type": "VAEDecodeAudio", "inputs": {"samples": [_p + "s", 0], "vae": ["h12", 0]}}
            _dec_ref, _aud_ref = [_p + "d", 0], [_p + "a", 0]
        else:
            # PIECES 2+ (pseudo-hybrid): Wan I2V animates the previous piece's last frame, then H3 refines it (shared stage).
            _p_start_f = _i * (_piece - _carry)
            _later_text = _piece_prompt(prompt, piece_beats, _p_start_f / float(_fps), (_p_start_f + _piece) / float(_fps), "%d" % (_i + 1))
            pb = f"pp{_i}"
            logger.info(
                "[RecipeLib] WanH3 piece %d: pseudo-hybrid from previous last frame (Wan I2V start = last frame of piece %d, seeds Wan %d / refine %d / sound %d).",
                _i + 1, _i, int(seed) + _i, int(seed) + 1 + _i, int(seed) + 101 + _i,
            )
            graph[pb + "x"] = {
                "class_type": "ImageScale",
                "inputs": {"image": _prev_last, "upscale_method": "lanczos", "width": _ps_ww, "height": _ps_wh, "crop": "disabled"},
            }
            graph[pb + "t"] = {"class_type": "CLIPTextEncode", "inputs": {"text": _later_text, "clip": ["w10", 0]}}
            graph[pb + "i"] = {
                "class_type": "WanImageToVideo",
                "inputs": {"positive": [pb + "t", 0], "negative": ["w7", 0], "vae": ["w11", 0], "width": _ps_ww, "height": _ps_wh,
                           "length": _ps_wlen, "batch_size": 1, "start_image": [pb + "x", 0]},
            }
            _wc = float(_PSEUDO_WAN_CFG)
            graph[pb + "a"] = {
                "class_type": "KSamplerAdvanced",
                "inputs": {"add_noise": "enable", "noise_seed": int(seed) + _i, "steps": _ps_wsteps, "cfg": _wc, "sampler_name": "euler",
                           "scheduler": "simple", "start_at_step": 0, "end_at_step": _ps_wsplit, "return_with_leftover_noise": "enable",
                           "model": ["pw5h", 0], "positive": [pb + "i", 0], "negative": [pb + "i", 1], "latent_image": [pb + "i", 2]},
            }
            graph[pb + "b"] = {
                "class_type": "KSamplerAdvanced",
                "inputs": {"add_noise": "disable", "noise_seed": int(seed) + _i, "steps": _ps_wsteps, "cfg": _wc, "sampler_name": "euler",
                           "scheduler": "simple", "start_at_step": _ps_wsplit, "end_at_step": 10000, "return_with_leftover_noise": "disable",
                           "model": ["pw5l", 0], "positive": [pb + "i", 0], "negative": [pb + "i", 1], "latent_image": [pb + "a", 0]},
            }
            graph[pb + "d"] = {"class_type": "VAEDecode", "inputs": {"samples": [pb + "b", 0], "vae": ["w11", 0]}}
            _dec_ref, _ps_audio = _pseudo_h3_refine_stage(
                graph, pb, [pb + "d", 0], interpolate_model=interpolate_model, text=_later_text, piece=_piece, width=width, height=height,
                mode=_ps_mode, sound=_ps_sound, clip_ref=["h10", 0], vae_ref=["h11", 0], avae_ref=["h12", 0], model_ref=["ph20", 0],
                sampler_ref=["ph22", 0], sigmas_ref=["ph21", 0], sigmas_full_ref=["ph23", 0],
                refine_seed=int(seed) + 1 + _i, sound_seed=int(seed) + 101 + _i,
            )
            _aud_ref = _ps_audio or []
        _img: list[Any] = _dec_ref
        _out_fps = _fps
        _out_frames = _piece
        if int(interpolate) > 1:
            _img = _add_piece_interpolation(graph, _img, _p + "i", int(interpolate), interpolate_model)
            _out_fps = _fps * int(interpolate)
            _out_frames = _piece * int(interpolate)
        _uw, _uh = _video_upscale_size("wanh3", width, height, upscale, canvas_defaulted, upscaler)
        if _uw:
            _img = _build_video_upscale(graph, _img, _p + "u", width, height, _uw, _uh, _out_frames, upscaler, upscaler_preset, upscaler_model)
        graph["9" if _n == 1 else str(900 + _i)] = {
            "class_type": "VHS_VideoCombine",
            "inputs": {
                "images": _img, "frame_rate": _out_fps, "loop_count": 0,
                "filename_prefix": "ComfyRunPod" if _n == 1 else f"ComfyRunPod_seg{_i + 1:02d}",
                "format": "video/h264-mp4", "pingpong": False, "save_output": True, "audio": _aud_ref,
            },
            "_meta": {
                "title": "ComfyRunPod piece %d" % (_i + 1),
                "crd_overlap_drop": _chain_overlap_drop(_carry, int(interpolate) if int(interpolate) > 1 else 1) if _i > 0 else 0,
                "crd_carry": _carry if _i > 0 else 0,
                "crd_piece_frames": int(_out_frames),
            },
        }
        if _i < _n - 1:
            _prev_last = _chain_carry_frames(graph, _dec_ref, _p + "l", _piece, 1)
    if refine and float(refine) > 0:
        logger.warning("[RecipeLib] WanH3 Hybrid: the detail pass is not applied to hybrid clips (generated without it).")
    logger.info(
        "[RecipeLib] WanH3 Hybrid graph ready: %d node(s), %d piece(s); interpolation x%d, upscale %s. Piece 1 = Wan draft -> H3; "
        "later pieces (if any) = pseudo-hybrid (Wan I2V from the previous last frame, then H3 refine).",
        len(graph), _n, int(interpolate) if int(interpolate) > 1 else 1, "on" if _uw else "off",
    )
    return graph


# LONG-FORM 14 - WAN 2.2 LONG VIDEOS. A Wan clip longer than one 81-frame pass is made of chained pieces.
# Wan 2.2 A14B continues with Stable Video Infinity 2.0 Pro (SVI): KJNodes' WanImageToVideoSVIPro node (source read
# 2026-12-22, github.com/kijai/ComfyUI-KJNodes nodes/nodes.py) takes positive, negative, length, anchor_samples (a latent of
# the clip's first frame) and optional prev_samples + motion_latent_count (the LAST latents of the previous piece), and
# returns positive, negative and an EMPTY latent of `length` frames. Inside, the conditioning latent is laid out as
# [anchor (1 latent) | motion latents | padding] with only the first latent masked, so the new piece's output frame 0 is
# the anchor picture and its next 4 x motion_latent_count frames re-draw the previous piece's last frames; the new
# content starts right after them. The join therefore drops 1 + 4 x motion_latent_count frames of the new piece.
# Wan 2.2 5B (and a 14B pod without the SVI node) continues from the previous piece's LAST FRAME: drop 1.
# The SVI LoRAs come from Kijai/WanVideo_comfy (LoRAs/Stable-Video-Infinity/v2.0); they are I2V LoRAs, so pieces 2+ run on
# the Wan 2.2 I2V A14B pair (Comfy-Org/Wan_2.2_ComfyUI_Repackaged). URLs HEAD-checked 200 on 2026-12-22.
_SVI_PACK_URL = "https://github.com/kijai/ComfyUI-KJNodes"
_SVI_MOTION_LATENTS = 2                              # 1-3 recommended by the SVI authors/community; 2 latents = 8 frames (> the 5 asked for)
_SVI_OVERLAP = 4 * _SVI_MOTION_LATENTS + 1           # frames at the start of a piece that repeat the previous piece's end
_WAN_PIECE_CAP = 81                                  # Wan 2.2 A14B native length (5 s at 16 fps)
_WAN_I2V_HIGH = "wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors"
_WAN_I2V_LOW = "wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors"
_SVI_LORA_HIGH = "SVI_v2_PRO_Wan2.2-I2V-A14B_HIGH_lora_rank_128_fp16.safetensors"
_SVI_LORA_LOW = "SVI_v2_PRO_Wan2.2-I2V-A14B_LOW_lora_rank_128_fp16.safetensors"
_WAN_I2V_BASE_URL = "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/diffusion_models/"
_SVI_LORA_BASE_URL = "https://huggingface.co/Kijai/WanVideo_comfy/resolve/main/LoRAs/Stable-Video-Infinity/v2.0/"


def _snap_wan_grid_up(n: int) -> int:
    """Smallest Wan frame count (4k+1) that is >= n."""
    n = max(5, int(n))
    return n + ((1 - n) % 4)


def wan_chain_overlap(is_14b: bool, svi: bool) -> int:
    """Frames at the start of a later Wan piece that repeat the previous piece's end."""
    return _SVI_OVERLAP if (is_14b and svi) else 1


def wan_chain_lengths(frames: int, seg: int, overlap: int) -> list[int]:
    """Frame count of every Wan piece. Piece 1 has `seg` frames; each later piece adds (its length - overlap) new frames and
    the last piece is shortened (on the 4k+1 grid) to what is still missing, so the clip is not delivered much longer than asked."""
    frames, seg, overlap = int(frames), int(seg), int(overlap)
    lens = [seg]
    delivered = seg
    while delivered < frames and len(lens) < 200:
        need = frames - delivered
        piece = min(seg, _snap_wan_grid_up(need + overlap))
        lens.append(piece)
        delivered += piece - overlap
    return lens


def wan_a14b_is_14b(filenames: list[str]) -> bool:
    """True for a Wan 2.2 A14B (dual-expert) file set; False for the 5B."""
    names = [str(f or "").lower() for f in filenames]
    if any("5b" in n or "ti2v" in n for n in names):
        return False
    return any("high" in n for n in names) and any("low" in n for n in names)


def svi_extra_models(main_models: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The extra files a multi-piece Wan 2.2 A14B job needs on the pod, as model entries (flagged svi_extra so the VRAM floor and
    the graph's main pair ignore them): the two SVI LoRAs, plus the I2V high/low pair when the job's own pair is not already I2V.
    Idempotent: files already in main_models are not added twice."""
    have = {str(m.get("filename") or "").lower() for m in (main_models or []) if isinstance(m, dict)}
    own_i2v = any("i2v" in str(m.get("filename") or "").lower() and (m.get("type") or "").lower() in ("diffusion_models", "checkpoints", "models")
                  and not m.get("svi_extra") for m in (main_models or []) if isinstance(m, dict))
    wanted: list[tuple[str, str, str, float]] = []
    if not own_i2v:
        wanted += [("diffusion_models", _WAN_I2V_HIGH, _WAN_I2V_BASE_URL + _WAN_I2V_HIGH, 13632.0),
                   ("diffusion_models", _WAN_I2V_LOW, _WAN_I2V_BASE_URL + _WAN_I2V_LOW, 13632.0)]
    wanted += [("loras", _SVI_LORA_HIGH, _SVI_LORA_BASE_URL + _SVI_LORA_HIGH, 1170.0),
               ("loras", _SVI_LORA_LOW, _SVI_LORA_BASE_URL + _SVI_LORA_LOW, 1170.0)]
    out = []
    for mtype, fn, url, size_mb in wanted:
        if fn.lower() in have:
            continue
        out.append({"type": mtype, "filename": fn, "url": url, "size_mb": size_mb, "svi_extra": True})
    return out


def wanh3_still_swap_models(models: list[dict[str, Any]]) -> bool:
    """WANH3 HYBRID WITH A STILL (2026-12-24): swap the Wan 2.2 T2V high/low pair in `models` (IN PLACE) for the Wan 2.2 I2V pair, never
    both, and flag the I2V pair `wanh3_still` (the explicit family marker). Does nothing unless the set is a WanH3 Hybrid set (H3 +
    Wan T2V pair, or H3 + an already-queued I2V pair that is not marked yet is left to the pseudo-hybrid). Returns True when swapped."""
    names = [str(m.get("filename") or "") for m in models if isinstance(m, dict)
             and str(m.get("type") or "").lower() in ("diffusion_models", "checkpoints", "models") and not m.get("svi_extra")]
    if _detect_video_family(names) != "wanh3":
        return False

    def _is_t2v(m: Any) -> bool:
        n = str((m or {}).get("filename") or "").lower() if isinstance(m, dict) else ""
        return "wan" in n and "t2v" in n and str(m.get("type") or "").lower() in ("diffusion_models", "checkpoints", "models")

    models[:] = [m for m in models if not _is_t2v(m)]
    have = {str(m.get("filename") or "").lower() for m in models if isinstance(m, dict)}
    for fn in (_WAN_I2V_HIGH, _WAN_I2V_LOW):
        if fn.lower() in have:
            for m in models:
                if isinstance(m, dict) and str(m.get("filename") or "").lower() == fn.lower():
                    m["wanh3_still"] = True
                    m.pop("svi_extra", None)
                    m.pop("no_svi_pack", None)
        else:
            models.append({"type": "diffusion_models", "filename": fn, "url": _WAN_I2V_BASE_URL + fn, "size_mb": 13632.0, "wanh3_still": True})
    return True


def wanh3_pseudo_extra_models(main_models: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The extra files a WanH3 Hybrid job with MORE THAN ONE piece needs on the pod (pieces 2+ are pseudo-hybrid): the Wan 2.2 I2V
    high/low pair and a frame-interpolation model. Flagged svi_extra (+ no_svi_pack: no KJNodes pack is needed) so the VRAM floor and the
    main-model picks ignore them while the boot set and the job's downloads include them. Idempotent; an interpolation model is taken from
    the model library (the queued rife_v4.26 file, else any library model of type frame_interpolation); none found = a loud warning."""
    have = {str(m.get("filename") or "").lower() for m in (main_models or []) if isinstance(m, dict)}
    out: list[dict[str, Any]] = []
    for fn, size_mb in ((_WAN_I2V_HIGH, 13632.0), (_WAN_I2V_LOW, 13632.0)):
        if fn.lower() not in have:
            out.append({"type": "diffusion_models", "filename": fn, "url": _WAN_I2V_BASE_URL + fn, "size_mb": size_mb, "svi_extra": True, "no_svi_pack": True})
    if not any(isinstance(m, dict) and str(m.get("type") or "").lower() == "frame_interpolation" for m in (main_models or [])):
        try:
            lib = (load_library().get("models") or {})
            pick = None
            for name, rec in lib.items():
                if isinstance(rec, dict) and str(rec.get("type") or "").lower() == "frame_interpolation" and str(rec.get("url") or "").startswith(("http://", "https://")):
                    if str(name).lower() == "rife_v4.26.safetensors" or pick is None:
                        pick = (str(name), rec)
            if pick:
                out.append({"type": "frame_interpolation", "filename": pick[0], "url": str(pick[1].get("url")),
                            "size_mb": float(pick[1].get("size_mb") or 0), "svi_extra": True, "no_svi_pack": True})
            else:
                logger.warning("[RecipeLib] WanH3 Hybrid long video: expected a frame-interpolation model with a download link in the model library, found none - "
                               "pieces 2+ cannot convert the Wan clip to 24 fps. Add one (rife / film) to the library.")
        except Exception as exc:
            logger.warning("[RecipeLib] WanH3 Hybrid long video: could not look up a frame-interpolation model (%s).", exc)
    return out


def _wan_user_lora_chain(graph: dict[str, Any], loras: list[dict[str, Any]], high_ref: list, low_ref: list, id_base: int) -> tuple[list, list]:
    """The user's Wan LoRAs on top of a high/low expert pair for a later piece. Same routing as the main LoRA chain:
    a file with 'high' in its name goes to the high expert, 'low' to the low expert, neither -> both. Strengths verbatim."""
    nid = int(id_base)
    for lora in loras or []:
        filename = str(lora.get("filename") or "").strip()
        if not filename:
            continue
        try:
            strength = float(lora.get("strength")) if lora.get("strength") is not None else 0.8
        except (TypeError, ValueError):
            strength = 0.8
        fl = filename.lower()
        to_high = ("high" in fl) or ("low" not in fl)
        to_low = ("low" in fl) or ("high" not in fl)
        if to_high:
            graph[str(nid)] = {"class_type": "LoraLoaderModelOnly", "inputs": {"lora_name": filename, "strength_model": strength, "model": high_ref}}
            high_ref = [str(nid), 0]
            nid += 1
        if to_low:
            graph[str(nid)] = {"class_type": "LoraLoaderModelOnly", "inputs": {"lora_name": filename, "strength_model": strength, "model": low_ref}}
            low_ref = [str(nid), 0]
            nid += 1
    return high_ref, low_ref


def _build_wan_chain(
    graph: dict[str, Any], *, is_14b: bool, svi: bool, lens: list[int], overlap: int, prompt: str, piece_beats: Any,
    fps: float, seed: int, steps: int, cfg: float, sampler: str, scheduler: str, width: int, height: int,
    vae_ref: list, clip_ref: list, high_ref: Any, low_ref: Any, model_ref: Any, loras: list[dict[str, Any]],
    diffusion_all: list[dict[str, Any]], interpolate: int, interpolate_model: str, upscale: float, upscaler: str,
    upscaler_preset: str, upscaler_model: str, canvas_defaulted: bool, refine: float, shift: float,
) -> dict[str, Any]:
    """Pieces 2+ of a Wan 2.2 long video, plus the per-piece interpolate -> upscale -> save of EVERY piece (piece 1's nodes
    - ids 3/3b/4/6/7/8/25 - were built by the caller exactly as a single pass, with piece 1's length). Returns the graph."""
    n = len(lens)
    f = int(interpolate) if int(interpolate) > 1 else 1
    split = max(1, int(steps) // 2)
    # Piece windows in the delivered timeline (frames): piece i starts overlap frames before its first new frame.
    starts: list[int] = [0]
    delivered = lens[0]
    for i in range(1, n):
        starts.append(delivered - overlap)
        delivered += lens[i] - overlap
    graph["6"]["inputs"]["text"] = _piece_prompt(prompt, piece_beats, 0.0, lens[0] / float(fps), "1")
    shared: dict[str, Any] = {}
    if is_14b:
        def _find(*must: str) -> str:
            for m in diffusion_all:
                fn = str(m.get("filename") or "").lower()
                if all(t in fn for t in must):
                    return str(m.get("filename"))
            return ""
        i2v_hi, i2v_lo = _find("i2v", "high"), _find("i2v", "low")
        if not i2v_hi or not i2v_lo:
            raise ValueError(
                "A Wan 2.2 14B video longer than one 5-second pass needs the Wan 2.2 I2V high-noise and low-noise files for the later pieces "
                "(%s and %s) queued too; they were not found in this job's model set." % (_WAN_I2V_HIGH, _WAN_I2V_LOW)
            )
        # Reuse the job's loaders when its own pair already IS the I2V pair; otherwise load the I2V pair once for all later pieces.
        main_hi = str((graph.get("4") or {}).get("inputs", {}).get("unet_name") or "")
        if main_hi.lower() == i2v_hi.lower():
            base_hi, base_lo = ["4", 0], ["4b", 0]
        else:
            graph["680"] = {"class_type": "UNETLoader", "inputs": {"unet_name": i2v_hi, "weight_dtype": "default"}}
            graph["681"] = {"class_type": "UNETLoader", "inputs": {"unet_name": i2v_lo, "weight_dtype": "default"}}
            base_hi, base_lo = ["680", 0], ["681", 0]
        hi, lo = base_hi, base_lo
        if svi:
            graph["682"] = {"class_type": "LoraLoaderModelOnly", "inputs": {"lora_name": _SVI_LORA_HIGH, "strength_model": 1.0, "model": hi},
                            "_meta": {"title": "SVI high LoRA", "crd_svi_lora": True}}
            graph["683"] = {"class_type": "LoraLoaderModelOnly", "inputs": {"lora_name": _SVI_LORA_LOW, "strength_model": 1.0, "model": lo},
                            "_meta": {"title": "SVI low LoRA", "crd_svi_lora": True}}
            hi, lo = ["682", 0], ["683", 0]
        hi, lo = _wan_user_lora_chain(graph, loras, hi, lo, 7000)
        graph["684"] = {"class_type": "ModelSamplingSD3", "inputs": {"model": hi, "shift": shift}}
        graph["685"] = {"class_type": "ModelSamplingSD3", "inputs": {"model": lo, "shift": shift}}
        shared["hi"], shared["lo"] = ["684", 0], ["685", 0]
        if svi:
            # The anchor = the clip's first picture (decoded frame 0 of piece 1, already at the render size), encoded to a latent.
            graph["686"] = {"class_type": "ImageFromBatch", "inputs": {"image": ["8", 0], "batch_index": 0, "length": 1}}
            graph["687"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["686", 0], "vae": vae_ref}}
        logger.info(
            "[RecipeLib] Wan 2.2 14B long video: pieces 2+ run on the I2V pair (%s / %s)%s, with %d user LoRA(s) on top, ModelSamplingSD3 shift %.1f.",
            i2v_hi, i2v_lo, " + the SVI 2.0 Pro LoRAs (high/low)" if svi else " (plain last-frame continuation)", len(loras or []), shift,
        )
    prev_latent: list = ["3b", 0] if is_14b else ["3", 0]
    prev_decode: list = ["8", 0]
    prev_len = lens[0]
    for i in range(n):
        b = 300 + i * 20
        piece_len = lens[i]
        if i == 0:
            decode = ["8", 0]
        else:
            text = _piece_prompt(prompt, piece_beats, starts[i] / float(fps), (starts[i] + piece_len) / float(fps), "%d" % (i + 1))
            graph[str(b)] = {"class_type": "CLIPTextEncode", "inputs": {"text": text, "clip": clip_ref}}
            last = _chain_carry_frames(graph, prev_decode, str(b + 9), prev_len, 1)
            if is_14b and svi:
                graph[str(b + 1)] = {
                    "class_type": "WanImageToVideoSVIPro",
                    "inputs": {"positive": [str(b), 0], "negative": ["7", 0], "length": piece_len, "anchor_samples": ["687", 0],
                              "prev_samples": prev_latent, "motion_latent_count": _SVI_MOTION_LATENTS},
                    # Read by the app only: lets it fall back to a plain last-frame piece when the pod has no such node.
                    "_meta": {"title": "SVI continuation", "crd_svi": True, "crd_fallback_start": last,
                              "crd_save": str(900 + i), "crd_interp": f, "crd_width": width, "crd_height": height},
                }
                pos, neg, lat = [str(b + 1), 0], [str(b + 1), 1], [str(b + 1), 2]
            elif is_14b:
                graph[str(b + 1)] = {
                    "class_type": "WanImageToVideo",
                    "inputs": {"positive": [str(b), 0], "negative": ["7", 0], "vae": vae_ref, "width": width, "height": height,
                              "length": piece_len, "batch_size": 1, "start_image": last},
                }
                pos, neg, lat = [str(b + 1), 0], [str(b + 1), 1], [str(b + 1), 2]
            else:
                graph[str(b + 1)] = {
                    "class_type": "Wan22ImageToVideoLatent",
                    "inputs": {"vae": vae_ref, "width": width, "height": height, "length": piece_len, "batch_size": 1, "start_image": last},
                }
                pos, neg, lat = [str(b), 0], ["7", 0], [str(b + 1), 0]
            if is_14b:
                graph[str(b + 2)] = {
                    "class_type": "KSamplerAdvanced",
                    "inputs": {"add_noise": "enable", "noise_seed": int(seed) + i, "steps": steps, "cfg": cfg, "sampler_name": sampler,
                              "scheduler": scheduler, "start_at_step": 0, "end_at_step": split, "return_with_leftover_noise": "enable",
                              "model": shared["hi"], "positive": pos, "negative": neg, "latent_image": lat},
                }
                graph[str(b + 3)] = {
                    "class_type": "KSamplerAdvanced",
                    "inputs": {"add_noise": "disable", "noise_seed": int(seed) + i, "steps": steps, "cfg": cfg, "sampler_name": sampler,
                              "scheduler": scheduler, "start_at_step": split, "end_at_step": 10000, "return_with_leftover_noise": "disable",
                              "model": shared["lo"], "positive": pos, "negative": neg, "latent_image": [str(b + 2), 0]},
                }
                out_latent = [str(b + 3), 0]
            else:
                graph[str(b + 3)] = {
                    "class_type": "KSampler",
                    "inputs": {"seed": int(seed) + i, "steps": steps, "cfg": cfg, "sampler_name": sampler, "scheduler": scheduler,
                              "denoise": 1.0, "model": model_ref, "positive": pos, "negative": neg, "latent_image": lat},
                }
                out_latent = [str(b + 3), 0]
            graph[str(b + 4)] = {"class_type": "VAEDecode", "inputs": {"samples": out_latent, "vae": vae_ref}}
            decode = [str(b + 4), 0]
            prev_latent = out_latent
        # Per piece: interpolate -> upscale -> save (same order as H3 pieces); the next piece continues from the ORIGINAL decode.
        img = decode
        piece_fps = fps
        piece_frames = piece_len
        if f > 1:
            img = _add_piece_interpolation(graph, img, str(b + 8), f, interpolate_model)
            piece_fps = fps * f
            piece_frames = piece_len * f
        up_w, up_h = _video_upscale_size("wan22", width, height, upscale, canvas_defaulted, upscaler)
        if up_w:
            img = _build_video_upscale(graph, img, str(b + 7), width, height, up_w, up_h, piece_frames, upscaler, upscaler_preset, upscaler_model)
        graph[str(900 + i)] = {
            "class_type": "VHS_VideoCombine",
            "inputs": {"images": img, "frame_rate": piece_fps, "loop_count": 0, "filename_prefix": f"ComfyRunPod_seg{i + 1:02d}",
                       "format": "video/h264-mp4", "pingpong": False, "save_output": True},
            "_meta": {"title": f"ComfyRunPod piece {i + 1}",
                      "crd_overlap_drop": _chain_overlap_drop(overlap, f) if i > 0 else 0,
                      "crd_carry": overlap if i > 0 else 0, "crd_piece_frames": int(piece_frames)},
        }
        prev_decode = decode
        prev_len = piece_len
    if refine and float(refine) > 0:
        logger.warning("[RecipeLib] A detail pass was requested on a long Wan clip - it is applied only to single-pass clips, so this clip is generated without it.")
    logger.info(
        "[RecipeLib] Built a LONG Wan 2.2 %s workflow: %d piece(s) of %s frame(s), %d frame(s) repeated at each join and dropped by the joiner "
        "(%s), delivered %d frame(s); seeds %d..%d; interpolation x%d.",
        "A14B" if is_14b else "5B", n, "/".join(str(x) for x in lens), overlap,
        "SVI motion carry" if (is_14b and svi) else "last-frame continuation", delivered, int(seed), int(seed) + n - 1, f,
    )
    return graph


# LONG-FORM 15 - PSEUDO-HYBRID ("wani2vh3"). Wan 2.2 I2V A14B animates the opening still (16 fps, Wan sets the motion), the clip is converted
# to 24 fps on the pod, then MiniMax H3 re-renders it with a PARTIAL denoise (video-to-video refine: H3 keeps the Wan motion and adds
# its look). Every piece of a long film is made this way. Velocity (direction + speed) carries across joins in the WAN stage with the
# same Stable Video Infinity continuation as the Wan long video (the previous piece's last latents feed the next piece); the H3 stage
# starts every piece fresh from its own Wan clip, so it needs no carried frames.
# Verified 2026-12-22: ComfyUI core comfy_extras/nodes_minimax_h3.py (EmptyMiniMaxH3LatentAV, MiniMaxH3ImageToVideo, MiniMaxH3AddGuide,
# MiniMaxH3SigmaShift), LTXVConcatAVLatent / LTXVSeparateAVLatent, VHS_SelectEveryNthImage (images, select_every_nth, skip_first_images; read
# from ComfyUI-VideoHelperSuite image_latent_nodes.py). UNVERIFIED (first paid test decides): VAEEncode with the H3 video VAE feeding the
# sampler as a video latent, the optional sound pass, the community pack MiniMaxH3RefineFL2VA (github.com/JCKPIIIX/ComfyUI-MiniMaxH3-Refine),
# and FrameInterpolate x3 returning (N-1)*3+1 frames.
_PSEUDO_PACK_URL = "https://github.com/JCKPIIIX/ComfyUI-MiniMaxH3-Refine"
_PSEUDO_REFINE_DENOISE = 0.12      # share of the H3 noise schedule re-rendered (user-adjustable, clamped 0.01-0.99)
_PSEUDO_REFINE_STEPS = 8           # H3 sampler steps (the README's 6-8)
_PSEUDO_PIECE_CAP = 107            # largest 17k+5 H3 frame count one 81-frame Wan piece (5 s at 16 fps) converts to at 24 fps (121 -> 107)
_PSEUDO_WAN_SCALE = 0.625          # the Wan stage renders at 5/8 of the H3 canvas (1344x768 -> 840x480); H3 re-renders at full size
_PSEUDO_WAN_SHIFT = 5.0            # ModelSamplingSD3 shift of the Wan 2.2 experts (same as the Wan 2.2 single-pass graph)
_PSEUDO_WAN_CFG = 3.5              # Wan I2V CFG when the job gives none usable (the WanH3 pack's sample value)
_PSEUDO_CARRY_OUT = (3 * _SVI_OVERLAP + 1) // 2   # SVI overlap (9 Wan frames at 16 fps) in 24 fps frames, rounded up = 14


def _pseudo_wan_len(h3_frames: int) -> int:
    """Smallest Wan frame count (4k+1, at most 81) whose 24 fps conversion (16 -> x3 interpolation -> every 2nd frame =
    ceil((3(L-1)+1)/2) frames) holds `h3_frames`."""
    for L in range(5, _WAN_PIECE_CAP + 1, 4):
        if (3 * (L - 1) + 2) // 2 >= int(h3_frames):
            return L
    return _WAN_PIECE_CAP


def pseudo_core_refine_nodes(
    graph: dict[str, Any], pb: str, clip_ref: list, vae_ref: list, prompt: str, frames_ref: list, width: int, height: int, length: int,
) -> tuple[list, list]:
    """The 'core' refine front end, built from ComfyUI's own nodes: the converted frames are encoded with the H3 video VAE (UNVERIFIED
    route) and joined to the audio half of an empty H3 latent. Returns (positive, latent). Also used by the server's fallback when the
    community pack is missing on the pod."""
    graph[pb + "g"] = {
        "class_type": "MiniMaxH3ImageToVideo",
        "inputs": {"clip": clip_ref, "vae": vae_ref, "prompt": prompt, "width": int(width), "height": int(height), "length": int(length)},
    }
    graph[pb + "v"] = {"class_type": "VAEEncode", "inputs": {"pixels": frames_ref, "vae": vae_ref}}
    graph[pb + "q"] = {"class_type": "LTXVSeparateAVLatent", "inputs": {"av_latent": [pb + "g", 1]}}
    graph[pb + "j"] = {"class_type": "LTXVConcatAVLatent", "inputs": {"video_latent": [pb + "v", 0], "audio_latent": [pb + "q", 1]}}
    return [pb + "g", 0], [pb + "j", 0]


def _pseudo_h3_refine_stage(
    graph: dict[str, Any], pb: str, wan_frames_ref: list, *, interpolate_model: str, text: str, piece: int, width: int, height: int,
    mode: str, sound: bool, clip_ref: list, vae_ref: list, avae_ref: list, model_ref: list, sampler_ref: list, sigmas_ref: list,
    sigmas_full_ref: list, refine_seed: int, sound_seed: int,
) -> tuple[list, list | None]:
    """The H3 half of one pseudo-hybrid piece, shared by the pseudo-hybrid family and by pieces 2+ of a WanH3 long video.
    Input: the decoded Wan clip (16 fps) of this piece. Steps: FrameInterpolate x3 -> every 2nd frame (24 fps) -> trim to the 17k+5 piece
    length -> scale to the H3 canvas -> H3 partial-denoise refine (mode core or pack) -> VAEDecode -> optional sound-only H3 pass.
    All node ids start with `pb`. Returns (refined frames reference, audio reference or None)."""
    graph[pb + "c"] = {"class_type": "FrameInterpolate", "inputs": {"interp_model": ["45", 0], "images": wan_frames_ref, "multiplier": 3}}
    if "45" not in graph:
        graph["45"] = {"class_type": "FrameInterpolationModelLoader", "inputs": {"model_name": str(interpolate_model)}}
    graph[pb + "e"] = {"class_type": "VHS_SelectEveryNthImage", "inputs": {"images": [pb + "c", 0], "select_every_nth": 2, "skip_first_images": 0}}
    graph[pb + "m"] = {"class_type": "ImageFromBatch", "inputs": {"image": [pb + "e", 0], "batch_index": 0, "length": int(piece)}}
    graph[pb + "z"] = {
        "class_type": "ImageScale",
        "inputs": {"image": [pb + "m", 0], "upscale_method": "lanczos", "width": int(width), "height": int(height), "crop": "disabled"},
    }
    # ---------- H3 refine (partial denoise) ----------
    if mode == "pack":
        graph[pb + "r"] = {
            "class_type": "MiniMaxH3RefineFL2VA",
            "inputs": {"clip": clip_ref, "vae": vae_ref, "audio_vae": avae_ref, "prompt": text, "images": [pb + "z", 0],
                       "source_fps": 24, "width": int(width), "height": int(height)},
            "_meta": {"title": "refine pack", "crd_pseudo_pack": True, "crd_length": int(piece)},
        }
        pos0, lat0 = [pb + "r", 0], [pb + "r", 1]
    else:
        pos0, lat0 = pseudo_core_refine_nodes(graph, pb, clip_ref, vae_ref, text, [pb + "z", 0], width, height, piece)
    graph[pb + "n"] = {"class_type": "RandomNoise", "inputs": {"noise_seed": int(refine_seed)}}
    graph[pb + "o"] = {"class_type": "BasicGuider", "inputs": {"model": model_ref, "conditioning": pos0}}
    graph[pb + "s"] = {
        "class_type": "SamplerCustomAdvanced",
        "inputs": {"noise": [pb + "n", 0], "guider": [pb + "o", 0], "sampler": sampler_ref, "sigmas": sigmas_ref, "latent_image": lat0},
    }
    graph[pb + "w"] = {"class_type": "LTXVSeparateAVLatent", "inputs": {"av_latent": [pb + "s", 0]}}
    graph[pb + "y"] = {"class_type": "VAEDecode", "inputs": {"samples": [pb + "w", 0], "vae": vae_ref}}
    audio: list[Any] | None = None
    if sound:
        # SOUND PASS (UNVERIFIED): H3 makes only the sound for the finished picture - the refined frames are anchored at frame 0 so the
        # video stays locked, a full-denoise run produces the AV latent, and only its audio half is decoded.
        graph[pb + "E"] = {"class_type": "EmptyMiniMaxH3LatentAV", "inputs": {"width": int(width), "height": int(height), "length": int(piece)}}
        graph[pb + "K"] = {
            "class_type": "MiniMaxH3AddGuide",
            "inputs": {"positive": pos0, "vae": vae_ref, "latent": [pb + "E", 0], "image": [pb + "y", 0], "frame_idx": 0},
        }
        graph[pb + "N"] = {"class_type": "RandomNoise", "inputs": {"noise_seed": int(sound_seed)}}
        graph[pb + "O"] = {"class_type": "BasicGuider", "inputs": {"model": model_ref, "conditioning": [pb + "K", 0]}}
        graph[pb + "S"] = {
            "class_type": "SamplerCustomAdvanced",
            "inputs": {"noise": [pb + "N", 0], "guider": [pb + "O", 0], "sampler": sampler_ref, "sigmas": sigmas_full_ref, "latent_image": [pb + "E", 0]},
        }
        graph[pb + "W"] = {"class_type": "LTXVSeparateAVLatent", "inputs": {"av_latent": [pb + "S", 0]}}
        graph[pb + "A"] = {"class_type": "VAEDecodeAudio", "inputs": {"samples": [pb + "W", 1], "vae": avae_ref}}
        audio = [pb + "A", 0]
    return [pb + "y", 0], audio


def _build_wani2vh3_video_graph(
    *, graph: dict[str, Any], diffusion: list[dict[str, Any]], checkpoints: list[dict[str, Any]],
    text_encoders: list[dict[str, Any]], vaes: list[dict[str, Any]], loras: list[dict[str, Any]],
    prompt: str, negative_prompt: str, steps: int, cfg: float, sampler: str, scheduler: str, width: int, height: int,
    seed: int, frames: int, fps: float, segment_frames: int, models: list[dict[str, Any]],
    reference_image: str, last_frame_image: str, refine: float, interpolate: int, interpolate_model: str,
    upscale: float, upscaler: str, upscaler_preset: str, upscaler_model: str, canvas_defaulted: bool,
    piece_beats: Any = None, pseudo_refine_denoise: float = _PSEUDO_REFINE_DENOISE, pseudo_refine_mode: str = "core",
    pseudo_sound: bool = False,
) -> dict[str, Any]:
    """The pseudo-hybrid video graph (see the Long-form 15 note above). Per piece:
      Wan 2.2 I2V A14B (piece 1: the opening still; pieces 2+: Stable Video Infinity continuation) -> FrameInterpolate x3 ->
      every 2nd frame (16 -> 24 fps) -> trim to the 17k+5 grid -> scale to the H3 canvas -> H3 partial-denoise refine
      ('core': VAEEncode + audio half of an empty H3 latent; 'pack': MiniMaxH3RefineFL2VA) -> VAEDecode -> optional H3 sound pass
      -> per-piece interpolation / upscale -> one mp4 per piece (ComfyRunPod_seg{NN}) joined on the PC.
    User LoRAs named for Wan go on the Wan experts; every other LoRA goes on the H3 model."""
    if not reference_image:
        raise ValueError(
            "Pseudo-hybrid starts from an opening still: Wan 2.2 image-to-video animates it, then MiniMax H3 refines the result. "
            "No reference picture is attached to this job - make the opening still first and attach it."
        )
    if last_frame_image:
        logger.warning("[RecipeLib] Pseudo-hybrid: the last-frame picture is not used (the Wan stage animates the opening still only) - ignored.")
    if not str(interpolate_model or "").strip():
        raise ValueError(
            "Pseudo-hybrid converts the Wan clip from 16 to 24 frames per second with a frame-interpolation model, but none is queued. "
            "Queue one (models_search 'rife' or 'film') with model_type 'frame_interpolation'."
        )
    _vd = _VIDEO_FAMILY_DEFAULTS["wani2vh3"]
    _dit = list(diffusion) + list(checkpoints)

    def _fn(m: dict[str, Any]) -> str:
        return str(m.get("filename") or "")

    def _pick(items: list[dict[str, Any]], *must: str, none_of: tuple[str, ...] = ()) -> str:
        for m in items:
            n = _fn(m).lower()
            if all(t in n for t in must) and not any(t in n for t in none_of):
                return _fn(m)
        return ""

    wan_high = _pick(_dit, "wan", "i2v", "high")
    wan_low = _pick(_dit, "wan", "i2v", "low")
    h3_dit_item = next((m for m in _dit if "minimax" in _fn(m).lower()), None)
    wan_enc = _pick(text_encoders, "umt5")
    h3_enc = _pick(text_encoders, "minimax") or _pick(text_encoders, "qwen3vl")
    wan_vae = _pick(vaes, "wan", none_of=("minimax",))
    from backend.speed_switches import prefer_h3_vae as _prefer_h3_vae, apply_h3_model_patches as _h3_patches
    h3_vae = _prefer_h3_vae([_fn(m) for m in vaes if "minimax" in _fn(m).lower() and "video" in _fn(m).lower() and "audio" not in _fn(m).lower()])
    h3_avae = _pick(vaes, "minimax", "audio")
    _missing = [label for label, v in (
        ("Wan 2.2 I2V HIGH-noise expert (%s)" % _WAN_I2V_HIGH, wan_high),
        ("Wan 2.2 I2V LOW-noise expert (%s)" % _WAN_I2V_LOW, wan_low),
        ("MiniMax H3 diffusion model / checkpoint", _fn(h3_dit_item) if h3_dit_item else ""),
        ("Wan text encoder (umt5_xxl_fp8_e4m3fn_scaled.safetensors)", wan_enc),
        ("H3 text encoder (qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors)", h3_enc),
        ("Wan VAE (wan_2.1_vae.safetensors)", wan_vae),
        ("H3 video VAE (minimax_h3_video_vae_fp16.safetensors)", h3_vae),
        ("H3 audio VAE (minimax_h3_audio_vae_fp32.safetensors)", h3_avae),
    ) if not v]
    if _missing:
        raise ValueError("Pseudo-hybrid needs BOTH the Wan 2.2 I2V and the MiniMax H3 file sets queued. Missing: " + "; ".join(_missing) + ".")
    h3_dit = _fn(h3_dit_item)
    h3_is_unet = any(m is h3_dit_item for m in diffusion)

    # ---- settings ----
    try:
        _den = float(pseudo_refine_denoise)
    except (TypeError, ValueError):
        _den = _PSEUDO_REFINE_DENOISE
    _den_c = min(0.99, max(0.01, _den))
    if _den_c != _den:
        logger.warning("[RecipeLib] Pseudo-hybrid: refine strength %s is outside 0.01-0.99 - using %.2f.", pseudo_refine_denoise, _den_c)
    _den = _den_c
    _mode = str(pseudo_refine_mode or "core").strip().lower()
    if _mode not in ("core", "pack"):
        logger.warning("[RecipeLib] Pseudo-hybrid: refine mode '%s' is not 'core' or 'pack' - using 'core'.", pseudo_refine_mode)
        _mode = "core"
    _sound = bool(pseudo_sound)
    _fps = float(_vd.get("fps") or 24)
    _sampler = sampler if sampler and sampler != "dpmpp_2m" else str(_vd.get("sampler") or "res_multistep")
    _sched = scheduler if scheduler and scheduler != "karras" else str(_vd.get("scheduler") or "simple")
    _wsteps = max(2, int(steps))
    _wsplit = max(1, _wsteps // 2)
    _wcfg = float(cfg) if cfg and 0 < float(cfg) < 7 else _PSEUDO_WAN_CFG
    _wsampler = sampler if sampler and sampler != "dpmpp_2m" else "euler"
    _wsched = scheduler if scheduler and scheduler != "karras" else "simple"

    # ---- pieces ----
    _frames = max(5, int(frames))
    _frames += (5 - _frames) % 17
    _seg = int(segment_frames or 0)
    if _seg <= 0 and _frames > 0:
        try:
            from backend.video_segments import plan_segment_frames as _plan_seg
            _seg = int(_plan_seg(models, width, height, _frames) or 0)
        except Exception as _plan_exc:
            logger.info("[RecipeLib] Long-video planning skipped (%s) - the clip generates in one shot.", _plan_exc)
    if _seg <= 0 or _seg > _PSEUDO_PIECE_CAP:
        _seg = _PSEUDO_PIECE_CAP if _frames > _PSEUDO_PIECE_CAP else _seg
    _seg = max(5, _seg + ((5 - _seg) % 17)) if _seg > 0 else 0
    _n = _chain_piece_count(_frames, _seg, _PSEUDO_CARRY_OUT) if 0 < _seg < _frames else 1
    _piece = _seg if _n > 1 else _frames
    if _piece > _PSEUDO_PIECE_CAP:
        raise ValueError(
            "Pseudo-hybrid renders at most %d frames (about 4.5 s at 24 fps) per piece, but this piece would need %d. "
            "The plan must split the film into pieces of at most %d frames." % (_PSEUDO_PIECE_CAP, _piece, _PSEUDO_PIECE_CAP)
        )
    _carry = _PSEUDO_CARRY_OUT
    _wan_len = _pseudo_wan_len(_piece)
    _wan_w = max(16, int(round(width * _PSEUDO_WAN_SCALE / 16.0)) * 16)
    _wan_h = max(16, int(round(height * _PSEUDO_WAN_SCALE / 16.0)) * 16)
    _f = int(interpolate) if int(interpolate) > 1 else 1
    logger.info(
        "[RecipeLib] Building a PSEUDO-HYBRID video: %d piece(s) of %d frame(s) at %.0f fps (%d requested); Wan I2V %dx%d, %d frames at 16 fps "
        "-> x3 interpolation + every 2nd frame = 24 fps, %d frame(s) before the grid trim -> %d after; H3 refine %dx%d, mode '%s', "
        "strength (denoise) %.2f, %d step(s), %s/%s; sound pass %s; Wan files %s + %s; H3 file %s; %d frame(s) carried per join (Wan SVI motion latents).",
        _n, _piece, _fps, _frames, _wan_w, _wan_h, _wan_len, (3 * (_wan_len - 1) + 2) // 2, _piece, width, height, _mode, _den,
        _PSEUDO_REFINE_STEPS, _sampler, _sched, "ON (unverified)" if _sound else "off (silent)", wan_high, wan_low, h3_dit,
        _carry if _n > 1 else 0,
    )
    logger.warning(
        "[RecipeLib] Pseudo-hybrid UNVERIFIED routes in this graph: %s%s. A first test decides whether they work.",
        "encoding the converted Wan frames with the H3 video VAE as the refine start" if _mode == "core" else "the community node MiniMaxH3RefineFL2VA",
        " + the sound-only H3 pass" if _sound else "",
    )

    # ---- Wan models (I2V pair; Wan LoRAs on the experts, the rest on H3) ----
    wan_loras: list[dict[str, Any]] = []
    h3_loras: list[tuple[str, float]] = []
    for lora in loras:
        _lf = _fn(lora).strip()
        if not _lf:
            continue
        try:
            _st = float(lora.get("strength")) if lora.get("strength") is not None else 0.8
        except (TypeError, ValueError):
            _st = 0.8
        _ln = _lf.lower()
        if "wan" in _ln and "minimax" not in _ln and "h3" not in _ln:
            wan_loras.append({"filename": _lf, "strength": _st})
            logger.info("[RecipeLib] Pseudo-hybrid: LoRA '%s' strength %s -> Wan I2V experts.", _lf, _st)
        else:
            h3_loras.append((_lf, _st))
    # crd_own_loras: this graph wires every LoRA itself (Wan LoRAs on the Wan experts, the rest on H3), so the server must NOT insert its
    # generic chain (it would pile every LoRA onto the Wan HIGH expert and, via the shared 9001+ ids, replace the H3 LoRA nodes).
    graph["pw4h"] = {"class_type": "UNETLoader", "inputs": {"unet_name": wan_high, "weight_dtype": "default"},
                     "_meta": {"title": "Wan high expert", "crd_own_loras": True}}
    graph["pw4l"] = {"class_type": "UNETLoader", "inputs": {"unet_name": wan_low, "weight_dtype": "default"}}
    graph["pw10"] = {"class_type": "CLIPLoader", "inputs": {"clip_name": wan_enc, "type": "wan"}}
    graph["pw11"] = {"class_type": "VAELoader", "inputs": {"vae_name": wan_vae}}
    graph["pw7"] = {"class_type": "CLIPTextEncode", "inputs": {"text": str(negative_prompt or "").strip() or _WANH3_DEFAULT_NEGATIVE, "clip": ["pw10", 0]}}
    hi1, lo1 = _wan_user_lora_chain(graph, wan_loras, ["pw4h", 0], ["pw4l", 0], 7000)
    graph["pw5h"] = {"class_type": "ModelSamplingSD3", "inputs": {"model": hi1, "shift": _PSEUDO_WAN_SHIFT}}
    graph["pw5l"] = {"class_type": "ModelSamplingSD3", "inputs": {"model": lo1, "shift": _PSEUDO_WAN_SHIFT}}
    if _n > 1:
        graph["pw8a"] = {"class_type": "LoraLoaderModelOnly", "inputs": {"lora_name": _SVI_LORA_HIGH, "strength_model": 1.0, "model": ["pw4h", 0]},
                         "_meta": {"title": "SVI high LoRA", "crd_svi_lora": True}}
        graph["pw8b"] = {"class_type": "LoraLoaderModelOnly", "inputs": {"lora_name": _SVI_LORA_LOW, "strength_model": 1.0, "model": ["pw4l", 0]},
                         "_meta": {"title": "SVI low LoRA", "crd_svi_lora": True}}
        hiS, loS = _wan_user_lora_chain(graph, wan_loras, ["pw8a", 0], ["pw8b", 0], 7500)
        graph["pw9h"] = {"class_type": "ModelSamplingSD3", "inputs": {"model": hiS, "shift": _PSEUDO_WAN_SHIFT}}
        graph["pw9l"] = {"class_type": "ModelSamplingSD3", "inputs": {"model": loS, "shift": _PSEUDO_WAN_SHIFT}}

    # ---- H3 models ----
    if h3_is_unet:
        graph["ph4"] = {"class_type": "UNETLoader", "inputs": {"unet_name": h3_dit, "weight_dtype": "default"}}
    else:
        graph["ph4"] = {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": h3_dit}}
    h3_model: list[Any] = ["ph4", 0]
    _next_id = 1
    for _lf, _st in h3_loras:
        _nid = "phl%d" % _next_id
        _next_id += 1
        graph[_nid] = {"class_type": "LoraLoaderModelOnly", "inputs": {"lora_name": _lf, "strength_model": _st, "model": h3_model}}
        h3_model = [_nid, 0]
        logger.info("[RecipeLib] Pseudo-hybrid: LoRA '%s' strength %s -> H3 model.", _lf, _st)
    h3_model = _h3_patches(graph, h3_model, "phsp", "pseudo-hybrid H3 model")
    graph["ph10"] = {"class_type": "CLIPLoader", "inputs": {"clip_name": h3_enc, "type": "minimax"}}
    graph["ph11"] = {"class_type": "VAELoader", "inputs": {"vae_name": h3_vae}}
    graph["ph12"] = {"class_type": "VAELoader", "inputs": {"vae_name": h3_avae}}
    graph["ph20"] = {"class_type": "MiniMaxH3SigmaShift", "inputs": {"model": h3_model, "shift_video": 12.0, "shift_audio": 3.0}}
    graph["ph21"] = {"class_type": "BasicScheduler", "inputs": {"model": ["ph20", 0], "scheduler": _sched, "steps": _PSEUDO_REFINE_STEPS, "denoise": _den}}
    graph["ph22"] = {"class_type": "KSamplerSelect", "inputs": {"sampler_name": _sampler}}
    if _sound:
        graph["ph23"] = {"class_type": "BasicScheduler", "inputs": {"model": ["ph20", 0], "scheduler": _sched, "steps": _PSEUDO_REFINE_STEPS, "denoise": 1.0}}

    prev_latent: list = []
    prev_decode: list = []
    graph["pwimg"] = {"class_type": "LoadImage", "inputs": {"image": reference_image}}
    graph["pwimgs"] = {
        "class_type": "ImageScale",
        "inputs": {"image": ["pwimg", 0], "upscale_method": "lanczos", "width": _wan_w, "height": _wan_h, "crop": "center"},
    }
    _uw = _uh = 0
    for i in range(_n):
        pb = f"pp{i}"                       # this piece's id prefix
        _start_f = i * (_piece - _carry) if i > 0 else 0
        _text = _piece_prompt(prompt, piece_beats, _start_f / _fps, (_start_f + _piece) / _fps, "%d" % (i + 1))
        save_id = "9" if _n == 1 else str(900 + i)
        # ---------- Wan stage ----------
        graph[pb + "t"] = {"class_type": "CLIPTextEncode", "inputs": {"text": _text, "clip": ["pw10", 0]}}
        if i == 0:
            graph[pb + "i"] = {
                "class_type": "WanImageToVideo",
                "inputs": {"positive": [pb + "t", 0], "negative": ["pw7", 0], "vae": ["pw11", 0], "width": _wan_w, "height": _wan_h,
                           "length": _wan_len, "batch_size": 1, "start_image": ["pwimgs", 0]},
            }
            hi_m, lo_m = ["pw5h", 0], ["pw5l", 0]
        else:
            last = _chain_carry_frames(graph, prev_decode, pb + "l", _wan_len, 1)
            graph[pb + "i"] = {
                "class_type": "WanImageToVideoSVIPro",
                "inputs": {"positive": [pb + "t", 0], "negative": ["pw7", 0], "length": _wan_len, "anchor_samples": ["pwanc", 0],
                           "prev_samples": prev_latent, "motion_latent_count": _SVI_MOTION_LATENTS},
                # Read by the app only: lets it fall back to a plain last-frame piece when the pod has no such node.
                "_meta": {"title": "SVI continuation", "crd_svi": True, "crd_fallback_start": last, "crd_save": save_id,
                          "crd_interp": _f, "crd_width": _wan_w, "crd_height": _wan_h},
            }
            hi_m, lo_m = ["pw9h", 0], ["pw9l", 0]
        pos, neg, lat = [pb + "i", 0], [pb + "i", 1], [pb + "i", 2]
        graph[pb + "a"] = {
            "class_type": "KSamplerAdvanced",
            "inputs": {"add_noise": "enable", "noise_seed": int(seed) + i, "steps": _wsteps, "cfg": _wcfg, "sampler_name": _wsampler,
                       "scheduler": _wsched, "start_at_step": 0, "end_at_step": _wsplit, "return_with_leftover_noise": "enable",
                       "model": hi_m, "positive": pos, "negative": neg, "latent_image": lat},
        }
        graph[pb + "b"] = {
            "class_type": "KSamplerAdvanced",
            "inputs": {"add_noise": "disable", "noise_seed": int(seed) + i, "steps": _wsteps, "cfg": _wcfg, "sampler_name": _wsampler,
                       "scheduler": _wsched, "start_at_step": _wsplit, "end_at_step": 10000, "return_with_leftover_noise": "disable",
                       "model": lo_m, "positive": pos, "negative": neg, "latent_image": [pb + "a", 0]},
        }
        graph[pb + "d"] = {"class_type": "VAEDecode", "inputs": {"samples": [pb + "b", 0], "vae": ["pw11", 0]}}
        if i == 0 and _n > 1:
            # SVI anchor = the clip's first picture (decoded frame 0 of piece 1), encoded with the Wan VAE.
            graph["pwanc0"] = {"class_type": "ImageFromBatch", "inputs": {"image": [pb + "d", 0], "batch_index": 0, "length": 1}}
            graph["pwanc"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["pwanc0", 0], "vae": ["pw11", 0]}}
        # ---------- 16 -> 24 fps, grid trim, scale, H3 refine, optional sound pass (shared with WanH3 pieces 2+) ----------
        _y_ref, _audio = _pseudo_h3_refine_stage(
            graph, pb, [pb + "d", 0], interpolate_model=interpolate_model, text=_text, piece=_piece, width=width, height=height,
            mode=_mode, sound=_sound, clip_ref=["ph10", 0], vae_ref=["ph11", 0], avae_ref=["ph12", 0], model_ref=["ph20", 0],
            sampler_ref=["ph22", 0], sigmas_ref=["ph21", 0], sigmas_full_ref=["ph23", 0],
            refine_seed=int(seed) + 1 + i, sound_seed=int(seed) + 101 + i,
        )
        # ---------- per-piece interpolation / upscale / save ----------
        _img: list[Any] = _y_ref
        _out_fps = _fps
        _out_frames = _piece
        if _f > 1:
            _img = _add_piece_interpolation(graph, _img, pb + "I", _f, interpolate_model)
            _out_fps = _fps * _f
            _out_frames = _piece * _f
        _uw, _uh = _video_upscale_size("wani2vh3", width, height, upscale, canvas_defaulted, upscaler)
        if _uw:
            _img = _build_video_upscale(graph, _img, pb + "U", width, height, _uw, _uh, _out_frames, upscaler, upscaler_preset, upscaler_model)
        _save_in: dict[str, Any] = {
            "images": _img, "frame_rate": _out_fps, "loop_count": 0,
            "filename_prefix": "ComfyRunPod" if _n == 1 else f"ComfyRunPod_seg{i + 1:02d}",
            "format": "video/h264-mp4", "pingpong": False, "save_output": True,
        }
        if _audio:
            _save_in["audio"] = _audio
        graph[save_id] = {
            "class_type": "VHS_VideoCombine", "inputs": _save_in,
            "_meta": {
                "title": "ComfyRunPod piece %d" % (i + 1),
                "crd_overlap_drop": _chain_overlap_drop(_carry, _f) if i > 0 else 0,
                "crd_carry": _carry if i > 0 else 0,
                "crd_piece_frames": int(_out_frames),
            },
        }
        prev_latent = [pb + "b", 0]
        prev_decode = [pb + "d", 0]
    if refine and float(refine) > 0:
        logger.warning("[RecipeLib] Pseudo-hybrid: the same-model detail pass is not applied (the H3 refine IS the detail pass).")
    logger.info(
        "[RecipeLib] Pseudo-hybrid graph ready: %d node(s), %d piece(s) of %d frame(s); refine mode '%s' at strength %.2f; sound %s; "
        "interpolation x%d, upscale %s; seeds %d..%d.",
        len(graph), _n, _piece, _mode, _den, "on" if _sound else "off", _f, "on" if _uw else "off", int(seed), int(seed) + _n - 1,
    )
    return graph


_LAST_VIDEO_CANVAS: tuple[int, int] | None = None


def last_video_render_canvas() -> tuple[int, int] | None:
    """The (width, height) the most recently built video graph renders at, or None."""
    return _LAST_VIDEO_CANVAS


def build_workflow_from_models(
    *,
    models: list[dict[str, Any]],
    prompt: str = "",
    negative_prompt: str = "",
    steps: int = 28,
    cfg: float = 7.0,
    sampler: str = "dpmpp_2m",
    scheduler: str = "karras",
    width: int = 0,
    height: int = 0,
    seed: int = 0,
    denoise: float = 1.0,
    reference_image: str = "",
    last_frame_image: str = "",
    face_swap_reference: str = "",
    control_reference: str = "",
    face_identities: list[str] | None = None,
    validate_resolution: bool = True,
    frames: int = 0,
    fps: float = 0.0,
    segment_frames: int = 0,
    minimax_legacy: bool = False,
    hold_identity: bool = False,
    refine: float = 0.0,
    interpolate: int = 0,
    interpolate_model: str = "",
    upscale: float = -1.0,
    upscaler: str = "",
    upscaler_preset: str = "",
    upscaler_model: str = "",
    wan_output_fps: int = 16,
    piece_beats: Any = None,
    pseudo_refine_denoise: float = 0.12,
    pseudo_refine_mode: str = "core",
    pseudo_sound: bool = False,
) -> dict[str, Any]:
    """Build a FRESH text2img (or text2video when frames>0) API-format graph
    from the EXACT queued model files.

    This is the workflow↔model-match guarantee (fix 2026-08-31, seen live
    2026-08-30 23:54:31): the AI queued a checkpoint + LoRAs + VAE but selected
    a pre-existing workflow that needed a DIFFERENT diffusion model + text
    encoder, so ComfyUI rejected it with `value_not_in_list`. A graph built
    from the queued filenames can never reference a file that is not on the
    pod, because the bootstrap downloads exactly what is queued.

    Loader selection is TYPE-AWARE (mirrors the recipe graphs):
      - checkpoints      -> CheckpointLoaderSimple (model + clip + vae)
      - diffusion_models -> UNETLoader (model only)
      - text_encoders    -> CLIPLoader (clip only)
      - vae              -> VAELoader (vae only)
      - loras            -> LoraLoader chain (wraps model + clip)
    A checkpoint loader supplies clip/vae when no separate text_encoder/vae
    files are queued; a diffusion-model set REQUIRES a text_encoder + vae to
    be queued too (the caller validates this before building).

    Node ids: 3=KSampler, 4=model loader, 5=latent, 6/7=text encode,
    8=VAEDecode, 9=SaveImage; LoRA nodes use high ids (9001+) that never
    collide. img2img (a reference image was provided) uses 20=LoadImage,
    21=ImageScale, 22=VAEEncode instead of the empty latent. A face swap
    (a face-reference picture was provided) uses 30=LoadImage (the face) +
    31=ReActorFaceSwap between the decode and the save.
    """
    graph: dict[str, Any] = {}
    by_type: dict[str, list[dict[str, Any]]] = {}
    _svi_extra_files: list[dict[str, Any]] = []   # Wan long-video extras (I2V pair + SVI LoRAs): never part of the main model set
    for m in models or []:
        if isinstance(m, dict) and m.get("svi_extra"):
            _svi_extra_files.append(m)
            continue
        mtype = str(m.get("type") or "").lower()
        if mtype == "models":
            mtype = "checkpoints"
        fn = str(m.get("filename") or "").strip() or (str(m.get("url") or "").rsplit("/", 1)[-1])
        if fn:
            # KREA-2 RECLASSIFICATION (fix 2026-09-01, seen live 2026-08-31
            # 23:11/23:28): a Krea-2 "checkpoint" is a raw UNET diffusion model.
            # Loading it via CheckpointLoaderSimple makes ComfyUI ACCEPT the
            # workflow but HANG forever on the model load (zero progress events
            # for 3+ minutes). Reclassify it as diffusion_models so the graph
            # uses UNETLoader + CLIPLoader + VAELoader — the only loader set
            # that works for Krea-2 (verified: every successful Krea-2 run used
            # UNETLoader; every hung run used CheckpointLoaderSimple).
            if mtype == "checkpoints" and _is_krea2_diffusion(fn):
                logger.info(
                    "[RecipeLib] Reclassified Krea-2 checkpoint '%s' as diffusion_models (raw UNET — CheckpointLoaderSimple would hang).",
                    fn,
                )
                mtype = "diffusion_models"
            by_type.setdefault(mtype, []).append({**m, "filename": fn})

    checkpoints = by_type.get("checkpoints", [])
    diffusion = by_type.get("diffusion_models", [])
    text_encoders = by_type.get("text_encoders", [])
    vaes = by_type.get("vae", [])
    loras = by_type.get("loras", [])

    # VIDEO FAMILY DETECTION (2026-11-23): when the generation carries a frame
    # count (frames>0), the graph becomes a text-to-video graph. The family is
    # detected from the queued diffusion/checkpoint FILENAME — exactly like the
    # Krea-2 reclassification — because each family uses its OWN verified
    # ComfyUI video node (Wan 2.1/2.2, MiniMax H3, LTX-Video). An unrecognized
    # video model fails loudly below so the AI must pick a supported family.
    _video_family = _detect_video_family(
        [(m.get("filename") or "") for m in (diffusion or checkpoints)],
        wanh3_still=models_have_wanh3_still(diffusion or checkpoints),
    ) if frames and frames > 0 else ""
    if frames and frames > 0 and _video_family not in ("wanh3", "wani2vh3"):
        # The H3 file may be queued as a "checkpoint" while the Wan pair is "diffusion_models" (or the reverse),
        # so the hybrid checks look at BOTH lists together.
        _both_family = _detect_video_family([(m.get("filename") or "") for m in (diffusion + checkpoints)],
                                            wanh3_still=models_have_wanh3_still(diffusion + checkpoints))
        if _both_family in ("wanh3", "wani2vh3"):
            _video_family = _both_family
    if frames and frames > 0 and not _video_family:
        raise ValueError(
            "VIDEO GENERATION needs a video-capable diffusion model or checkpoint whose FILENAME "
            "names a supported family (Wan 2.1/2.2, MiniMax H3, LTX-Video). The queued model "
            f"files were: {', '.join(m.get('filename') or '?' for m in (diffusion or checkpoints)) or '(none)'}."
        )
    if frames and frames > 0 and int(seed or 0) <= 0:
        import random as _random
        seed = _random.randint(1, 2**31 - 1)
        logger.info("[RecipeLib] Video seed 0 means 'pick a random seed': using seed %d for this video (recorded here so it can be repeated).", seed)
    if frames and frames > 0:
        if face_swap_reference or control_reference:
            raise ValueError(
                "A face-swap or pose/control picture cannot be attached to a video job. Only a plain "
                "reference picture works on a video, and only for MiniMax H3 (it is wired as the "
                "frame-0 guide plus the <Picture 1> identity reference). Remove the face/control "
                "picture from the video job and retry."
            )
        # REFERENCE PICTURE ON A VIDEO (2026-11-27): every family whose ComfyUI
        # conditioning node takes an image now accepts the attached picture as
        # its reference / frame-0 image - MiniMax H3 (the ref_images group),
        # Wan 2.1 (WanImageToVideo.start_image), Wan 2.2
        # (Wan22ImageToVideoLatent.start_image), Wan VACE
        # (WanVaceToVideo.reference_image) and Wan Animate
        # (WanAnimateToVideo.reference_image). LTX-Video stays text-to-video:
        # its node has no image input.
        if (reference_image or last_frame_image) and _video_family == "ltx":
            raise ValueError(
                "LTX-Video takes no picture - it is text-to-video only. Remove the reference "
                "picture, or queue a MiniMax H3, Wan 2.1/2.2, Wan VACE or Wan Animate video model."
            )

    # RESOLUTION (user decision 2026-10-01; de-framed 2026-10-02): the AI MAY
    # choose the canvas size per image freely (no framing connection). When it
    # provides BOTH dimensions, the size is validated (multiples of 16, at
    # least 2 MP — no hard upper cap) and used verbatim. When it does not,
    # the canvas follows the SELECTED model's max resolution at 16:9
    # (Krea-2 -> 2K 2048x1152) exactly as before. The AI still never picks a
    # model for its resolution.
    # VIDEO OVERRIDE (2026-11-23): video canvases are far smaller than image
    # canvases (Wan 832x480, MiniMax 1344x768, LTX 768x512) and video models
    # have NO 2 MP minimum — they are sampled per family grid instead. When a
    # video is requested, resolution follows the FAMILY (not the model): given
    # dimensions are stepped UP to the family grid with a loud warning when
    # off-grid, otherwise the family's native canvas is used.
    _base_model = (diffusion or checkpoints or [{}])[0]
    _canvas_defaulted = False
    if _video_family:
        _vd = _VIDEO_FAMILY_DEFAULTS.get(_video_family, {})
        _vstep = int(_vd.get("step") or 16)
        if width and height:
            _ow, _oh = width, height
            width, height = video_render_canvas(_video_family, width, height)
            if (width, height) != (_ow, _oh):
                logger.warning(
                    "[VideoSpeed] Video %s canvas %dx%d stepped UP to the %s pixel grid: %dx%d.",
                    _video_family, _ow, _oh, _vstep, width, height,
                )
            if (width, height) == (int(_vd.get("width") or 0), int(_vd.get("height") or 0)):
                _canvas_defaulted = True
                logger.info(
                    "[VideoSpeed] Video %s: the job's explicit canvas %dx%d equals the family's render canvas, so it counts as the default canvas "
                    "(it is rendered at that full-size canvas; upscaler param %s, default is off).", _video_family, width, height, upscale,
                )
            else:
                logger.info(
                    "[VideoSpeed] Video %s: the job asked for its own canvas %dx%d (the family render canvas is %sx%s) - rendered as asked at that canvas (upscaler param %s, default is off).",
                    _video_family, width, height, _vd.get("width"), _vd.get("height"), upscale,
                )
        else:
            width, height = video_render_canvas(_video_family, 0, 0)
            _canvas_defaulted = True
        logger.info(
            "[RecipeLib] Video %s generation canvas: %dx%d at %.1f fps (family default fps; override via the fps param).",
            _video_family, width, height, float(_vd.get("fps") or 16),
        )
        global _LAST_VIDEO_CANVAS
        _LAST_VIDEO_CANVAS = (int(width), int(height))
        logger.info(
            "[VideoSpeed] Video %s: render canvas %dx%d (%s), default canvas used: %s, render fps %.1f (no lower-fps rendering: the model has no fps input), "
            "interpolation as set by the job (x%s), upscaler: only when the job asks for one (upscale param %s; 0 or empty = off, video delivered at the render canvas).%s",
            _video_family, width, height, "the family render canvas" if _canvas_defaulted else "the job's own canvas", _canvas_defaulted,
            float(fps) if fps and fps > 0 else float(_vd.get("fps") or 16), int(interpolate) if int(interpolate) > 1 else 1, upscale,
            " The Wan 2.2 render canvas 832x480 comes from the Wan 2.1 default (not separately verified for 2.2)." if _video_family == "wan22" else "",
        )
    elif width and height:
        # validate_resolution=False is for INTERNAL callers only (the tiny
        # 64x64 warmup graph) — never exposed to the AI.
        if validate_resolution:
            width, height = validate_ai_resolution(_base_model, width, height)
    else:
        _mw, _mh = model_max_resolution(_base_model)
        width = _mw
        height = _mh

    if _video_family == "wani2vh3":
        return _build_wani2vh3_video_graph(
            graph=graph, diffusion=diffusion, checkpoints=checkpoints, text_encoders=text_encoders, vaes=vaes,
            loras=loras, prompt=prompt, negative_prompt=negative_prompt, steps=steps, cfg=cfg, sampler=sampler,
            scheduler=scheduler, width=width, height=height, seed=seed, frames=frames, fps=fps,
            segment_frames=segment_frames, models=models, reference_image=reference_image,
            last_frame_image=last_frame_image, refine=refine, interpolate=interpolate,
            interpolate_model=interpolate_model, upscale=upscale, upscaler=upscaler,
            upscaler_preset=upscaler_preset, upscaler_model=upscaler_model, canvas_defaulted=_canvas_defaulted,
            piece_beats=piece_beats, pseudo_refine_denoise=pseudo_refine_denoise,
            pseudo_refine_mode=pseudo_refine_mode, pseudo_sound=pseudo_sound,
        )

    if _video_family == "wanh3":
        return _build_wanh3_video_graph(
            graph=graph, diffusion=diffusion, checkpoints=checkpoints, text_encoders=text_encoders, vaes=vaes,
            loras=loras, prompt=prompt, negative_prompt=negative_prompt, steps=steps, sampler=sampler,
            scheduler=scheduler, width=width, height=height, seed=seed, frames=frames, fps=fps,
            segment_frames=segment_frames, models=models, reference_image=reference_image,
            last_frame_image=last_frame_image, refine=refine, interpolate=interpolate,
            interpolate_model=interpolate_model, upscale=upscale, upscaler=upscaler,
            upscaler_preset=upscaler_preset, upscaler_model=upscaler_model, canvas_defaulted=_canvas_defaulted,
            piece_beats=piece_beats, pseudo_refine_denoise=pseudo_refine_denoise,
            pseudo_refine_mode=pseudo_refine_mode, pseudo_sound=pseudo_sound, cfg=cfg,
        )

    model_ref: list[Any] | None = None
    high_ref: list[Any] | None = None
    low_ref: list[Any] | None = None
    clip_ref: list[Any] | None = None
    vae_ref: list[Any] | None = None

    _base_list = diffusion if diffusion else checkpoints
    _high_model = next((m for m in _base_list if "high" in str(m.get("filename") or "").lower()), None)
    _low_model = next((m for m in _base_list if "low" in str(m.get("filename") or "").lower()), None)
    _is_wan22_dual = (
        _video_family == "wan22"
        and len(_base_list) >= 2
        and _high_model is not None
        and _low_model is not None
        and _high_model is not _low_model
    )
    _wan22_is_5b = _video_family == "wan22" and any(
        ("5b" in str(m.get("filename") or "").lower() or "ti2v" in str(m.get("filename") or "").lower())
        for m in _base_list
    )
    _wan22_shift = 5.0

    # Model loader: prefer a diffusion model (UNETLoader) when present, else a
    # checkpoint (CheckpointLoaderSimple supplies model+clip+vae).
    # Wan 2.2 A14B dual-expert MoE loads BOTH high-noise and low-noise models.
    if _is_wan22_dual:
        if diffusion:
            graph["4"] = {"class_type": "UNETLoader", "inputs": {"unet_name": _high_model["filename"], "weight_dtype": "default"}}
            graph["4b"] = {"class_type": "UNETLoader", "inputs": {"unet_name": _low_model["filename"], "weight_dtype": "default"}}
        else:
            graph["4"] = {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": _high_model["filename"]}}
            graph["4b"] = {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": _low_model["filename"]}}
            clip_ref = ["4", 1]
            vae_ref = ["4", 2]
        high_ref = ["4", 0]
        low_ref = ["4b", 0]
        model_ref = low_ref
        logger.info(
            "[RecipeLib] Wan 2.2 A14B dual-expert MoE: high=%s, low=%s (ModelSamplingSD3 shift=%.1f).",
            _high_model["filename"], _low_model["filename"], _wan22_shift,
        )
    elif diffusion:
        graph["4"] = {"class_type": "UNETLoader", "inputs": {"unet_name": diffusion[0]["filename"], "weight_dtype": "default"}}
        model_ref = ["4", 0]
    elif checkpoints:
        graph["4"] = {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": checkpoints[0]["filename"]}}
        model_ref = ["4", 0]
        clip_ref = ["4", 1]
        vae_ref = ["4", 2]

    # Text encoder: a separate CLIPLoader when a text_encoder file is queued
    # (Krea-2 style). A checkpoint loader already supplies clip. The `type`
    # field MUST match the encoder family: Krea-2's Qwen3-VL encoder needs
    # 'krea2' (loading it as 'sd3' crashes the run — seen live 2026-09-07),
    # everything else keeps the SD3 default.
    #
    # CHOOSE THE RIGHT ENCODER (fix 2026-09-27): the graph can only use ONE text
    # encoder, and the old code always took the FIRST queued one. When the AI
    # queued a second, correct encoder to fix a bad one, the stale first entry
    # kept winning and the run failed again (seen live 2026-09-27 11:30/11:31:
    # the AI added qwen3vl_4b_fp8_scaled, but the graph still loaded the earlier
    # Huihui variant and died at the sampler). Now: when a Krea-2 diffusion
    # model is in the set, prefer a text encoder that maps to the Krea-2 type;
    # otherwise keep the first queued encoder.
    if text_encoders and clip_ref is None:
        chosen = text_encoders[0]
        if diffusion and _is_krea2_diffusion(diffusion[0].get("filename")):
            for _enc in text_encoders:
                if _is_krea2_encoder(_enc.get("filename")):
                    chosen = _enc
                    break
            if chosen is not text_encoders[0]:
                logger.info(
                    "[RecipeLib] Text encoder choice: using '%s' (a Krea-2 / Qwen3-VL encoder) instead of the first queued '%s'.",
                    chosen.get("filename"), text_encoders[0].get("filename"),
                )
        _enc_type = _clip_loader_type(chosen["filename"])
        # PRE-SPEND WARNING (fix 2026-09-27): a Krea-2 diffusion model with a
        # non-Krea-2 encoder is a guaranteed pod-side failure — say so loudly
        # BEFORE any pod money is spent.
        if diffusion and _is_krea2_diffusion(diffusion[0].get("filename")) and _enc_type != "krea2":
            logger.warning(
                "[RecipeLib] WARNING: the queued text encoder '%s' is NOT recognised as a Krea-2 (Qwen3-VL) encoder, "
                "but the diffusion model '%s' needs one — the pod will reject the conditioning "
                "(Krea2 expects 12x2560=30720 features). Queue a Qwen3-VL encoder (e.g. qwen3vl_4b_fp8_scaled.safetensors).",
                chosen["filename"], diffusion[0]["filename"],
            )
        graph["10"] = {
            "class_type": "CLIPLoader",
            "inputs": {
                "clip_name": chosen["filename"],
                "type": _enc_type,
            },
        }
        clip_ref = ["10", 0]

    # VAE: a separate VAELoader when a vae file is queued and no checkpoint
    # supplied one.
    if vaes and vae_ref is None:
        graph["11"] = {"class_type": "VAELoader", "inputs": {"vae_name": vaes[0]["filename"]}}
        vae_ref = ["11", 0]

    if model_ref is None or clip_ref is None or vae_ref is None:
        raise ValueError(
            "Cannot build a workflow from the queued models: need a checkpoint or diffusion model, "
            "a text encoder (or checkpoint clip), and a VAE (or checkpoint vae). "
            f"Queued types: {sorted(by_type.keys()) or '(none)'}."
        )

    # KREA-2 POSE CONTROLNET (Stage 4, 2026-10-02): when a control (pose) picture
    # is provided, build the Krea-2 control graph — the EXACT wiring from the
    # control LoRA's own example workflow (see backend/control_net.py). This is
    # a DIFFERENT graph shape (Krea2OstrisEditModelPatch + TextEncodeKrea2OstrisEdit
    # + FluxKontextMultiReferenceLatentMethod + DWPreprocessor), so it returns
    # early. It needs a Krea-2 diffusion model + its Qwen3-VL encoder + VAE.
    if control_reference:
        from backend.control_net import CONTROL_LORA_FILENAME, DWPOSE_DEFAULTS
        if not diffusion:
            raise ValueError(
                "The pose ControlNet needs a Krea-2 diffusion model (UNETLoader) queued — "
                f"queued types: {sorted(by_type.keys()) or '(none)'}."
            )
        cg: dict[str, Any] = {}
        cg["4"] = {"class_type": "UNETLoader", "inputs": {"unet_name": diffusion[0]["filename"], "weight_dtype": "default"}}
        cg["10"] = {"class_type": "CLIPLoader", "inputs": {"clip_name": text_encoders[0]["filename"], "type": _clip_loader_type(text_encoders[0]["filename"])}}
        cg["11"] = {"class_type": "VAELoader", "inputs": {"vae_name": vaes[0]["filename"]}}
        cg["12"] = {"class_type": "Krea2OstrisEditModelPatch", "inputs": {"model": ["4", 0]}}
        cg["13"] = {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["12", 0], "lora_name": CONTROL_LORA_FILENAME, "strength_model": 1.0}}
        cg["20"] = {"class_type": "LoadImage", "inputs": {"image": control_reference}}
        cg["21"] = {"class_type": "DWPreprocessor", "inputs": {"image": ["20", 0], **DWPOSE_DEFAULTS}}
        cg["22"] = {"class_type": "FluxKontextImageScale", "inputs": {"image": ["21", 0]}}
        cg["23"] = {"class_type": "GetImageSize", "inputs": {"image": ["22", 0]}}
        cg["5"] = {"class_type": "EmptyLatentImage", "inputs": {"width": ["23", 0], "height": ["23", 1], "batch_size": 1}}
        cg["6"] = {"class_type": "TextEncodeKrea2OstrisEdit", "inputs": {"clip": ["10", 0], "prompt": prompt, "vae": ["11", 0], "image1": ["22", 0]}}
        cg["7"] = {"class_type": "TextEncodeKrea2OstrisEdit", "inputs": {"clip": ["10", 0], "prompt": negative_prompt, "vae": ["11", 0], "image1": ["22", 0]}}
        cg["24"] = {"class_type": "FluxKontextMultiReferenceLatentMethod", "inputs": {"conditioning": ["6", 0]}}
        cg["25"] = {"class_type": "FluxKontextMultiReferenceLatentMethod", "inputs": {"conditioning": ["7", 0]}}
        cg["3"] = {
            "class_type": "KSampler",
            "inputs": {
                "seed": seed, "steps": steps, "cfg": cfg,
                "sampler_name": sampler, "scheduler": scheduler, "denoise": 1.0,
                "model": ["13", 0], "positive": ["24", 0], "negative": ["25", 0], "latent_image": ["5", 0],
            },
        }
        cg["8"] = {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["11", 0]}}
        cg["9"] = {"class_type": "SaveImage", "inputs": {"filename_prefix": "ComfyRunPod", "images": ["8", 0]}}
        logger.info(
            "[RecipeLib] Built a KREA-2 POSE CONTROLNET workflow: control image '%s' -> DWPreprocessor -> TextEncodeKrea2OstrisEdit; control LoRA '%s' on the model; %d step(s), cfg %s.",
            control_reference, CONTROL_LORA_FILENAME, steps, cfg,
        )
        return cg

    # LoRA chain (each LoRA wraps the previous model/clip).
    next_id = 9001
    for lora in loras:
        filename = str(lora.get("filename") or "").strip()
        if not filename:
            continue
        strength = lora.get("strength")
        try:
            strength = float(strength) if strength is not None else 0.8
        except (TypeError, ValueError):
            strength = 0.8
        # NO-INTERFERENCE MANDATE (user mandate 2026-09-25): strengths pass
        # through VERBATIM — the old 0.0-1.5 clamp silently changed the AI's
        # values (seen live: the exp-breast-size-1 batch's 2/2/5 all became
        # 1.5 -> three identical images). A value outside the slider authors'
        # documented range (|v| > 5) gets a LOUD WARNING, never a change.
        if abs(strength) > 5.0:
            logger.warning(
                "[RecipeLib] LoRA %s strength %.3f is outside the slider authors' documented range (-5..5) — using it VERBATIM (no clamp, app never changes AI values).",
                filename, strength,
            )
        nid = str(next_id)
        next_id += 1
        if _video_family in ("minimax", "wan22"):
            # MiniMax H3 and Wan 2.2 LoRAs are MODEL-only (LoraLoaderModelOnly).
            if _is_wan22_dual and high_ref is not None and low_ref is not None:
                _fn_low = filename.lower()
                _to_high = ("high" in _fn_low) or ("low" not in _fn_low)
                _to_low = ("low" in _fn_low) or ("high" not in _fn_low)
                if _to_high:
                    graph[nid] = {
                        "class_type": "LoraLoaderModelOnly",
                        "inputs": {"lora_name": filename, "strength_model": strength, "model": high_ref},
                    }
                    high_ref = [nid, 0]
                    if _to_low:
                        nid = str(next_id)
                        next_id += 1
                if _to_low:
                    graph[nid] = {
                        "class_type": "LoraLoaderModelOnly",
                        "inputs": {"lora_name": filename, "strength_model": strength, "model": low_ref},
                    }
                    low_ref = [nid, 0]
                model_ref = low_ref
            else:
                graph[nid] = {
                    "class_type": "LoraLoaderModelOnly",
                    "inputs": {"lora_name": filename, "strength_model": strength, "model": model_ref},
                }
                model_ref = [nid, 0]
        else:
            graph[nid] = {
                "class_type": "LoraLoader",
                "inputs": {
                    "lora_name": filename,
                    "strength_model": strength,
                    "strength_clip": strength,
                    "model": model_ref,
                    "clip": clip_ref,
                },
            }
            model_ref = [nid, 0]
            clip_ref = [nid, 1]

    if _video_family in ("minimax", "wan22") and loras and "4" in graph:
        # This builder already wired every LoRA (Wan dual-expert high/low routing included); the server must not insert its generic chain.
        graph["4"].setdefault("_meta", {})["crd_own_loras"] = True
    # Wan 2.2 ModelSamplingSD3 (shift=5.0) applied AFTER LoRA chains, matching Comfy-Org's graph.
    if _video_family == "wan22":
        if _is_wan22_dual and high_ref is not None and low_ref is not None:
            graph["4s"] = {"class_type": "ModelSamplingSD3", "inputs": {"model": high_ref, "shift": _wan22_shift}}
            graph["4bs"] = {"class_type": "ModelSamplingSD3", "inputs": {"model": low_ref, "shift": _wan22_shift}}
            high_ref = ["4s", 0]
            low_ref = ["4bs", 0]
            model_ref = low_ref
        elif model_ref is not None:
            graph["4s"] = {"class_type": "ModelSamplingSD3", "inputs": {"model": model_ref, "shift": _wan22_shift}}
            model_ref = ["4s", 0]

    # ------------------------------------------------------------------ VIDEO
    # VIDEO BRANCH (user mandate 2026-11-23; IMAGE-TO-VIDEO added 2026-11-24 for
    # MiniMax H3 only — an attached reference picture becomes the first frame).
    # Triggered by `frames` > 0 in the generation params.
    # The graph mirrors the image branch (same model loaders + LoRA chain) but
    # samples a VIDEO latent and writes an MP4 with VHS_VideoCombine instead of
    # SaveImage. The pod's downloader already fetches "gifs"/"videos" outputs,
    # and the gallery + chat card already render .mp4 — only this graph was
    # missing. The VHS_VideoCombine node comes from the ComfyUI-VideoHelperSuite
    # custom-node pack — the app ALWAYS appends that pack to EVERY pod launch
    # (runpod_manager.create_pod, 2026-11-23) so it is installed at boot; seen
    # live 2026-11-23: a video job failed pre-flight with VHS_VideoCombine
    # missing when the pack had been omitted from the launch.
    #
    # EVERY node name and input below was verified 2026-11-23 against ComfyUI
    # master + VideoHelperSuite source (AGENTS.md 13 — never invent
    # identifiers):
    #   - Wan 2.1 ......... WanImageToVideo (positive, negative, vae, width,
    #                       height, length, batch_size -> pos/neg/latent)
    #   - Wan 2.2 ......... Wan22ImageToVideoLatent (vae, width, height,
    #                       length, batch_size -> latent only)
    #   - MiniMax H3 ...... MiniMaxH3ImageToVideo (clip, vae, prompt, width,
    #                       height, length -> positive, latent) + the model's
    #                       own MiniMaxH3SigmaShift patch; negative via the
    #                       core ConditioningZeroOut node
    #   - LTX-Video ....... EmptyLTXVLatentVideo -> latent; LTXVConditioning
    #                       carries the frame rate
    # The video encoder CLIPLoader type is family-specific when a text encoder
    # was queued (override below) — the image path's sd3/krea2 types are wrong
    # for a video encoder.
    if _video_family:
        _vd = _VIDEO_FAMILY_DEFAULTS.get(_video_family, {})
        _clip_type = str(_vd.get("clip_type") or "")
        _steps = max(1, int(steps))
        _cfg = float(cfg)
        _fps = float(fps) if fps and fps > 0 else float(_vd.get("fps") or 16)
        _frames = int(frames)
        # FAMILY SAMPLER/SCHEDULER DEFAULTS (2026-11-24): a video family's own
        # sampler/scheduler replace the generic image default (dpmpp_2m/karras)
        # or an empty value. MiniMax H3's official template uses
        # res_multistep/simple; euler gives softer video. An explicit
        # NON-default sampler the agent chose is honored verbatim (agent control).
        _fam_sampler = str(_vd.get("sampler") or "")
        _fam_scheduler = str(_vd.get("scheduler") or "")
        if _fam_sampler and (not sampler or sampler == "dpmpp_2m"):
            logger.info("[RecipeLib] Video %s sampler defaulted to '%s' (was generic '%s').", _video_family, _fam_sampler, sampler or "(empty)")
            sampler = _fam_sampler
        if _fam_scheduler and (not scheduler or scheduler == "karras"):
            scheduler = _fam_scheduler
        # FRAME GRID (2026-11-24): MiniMax H3 samples in 17-frame blocks; a raw
        # length off the 17k+5 grid degrades motion. Snap UP to the next valid
        # length (verified against the official template's Math Expression node:
        # length = n + ((5 - n) % 17), min 5).
        _fblock = int(_vd.get("frame_block") or 0)
        if _fblock and _frames > 0:
            _foff = int(_vd.get("frame_offset") or 0)
            _fmin = int(_vd.get("frame_min") or 1)
            _snapped = max(_fmin, _frames)
            _snapped = _snapped + ((_foff - _snapped) % _fblock)
            if _snapped != _frames:
                logger.info("[RecipeLib] Video %s length %d snapped UP to the %d-frame grid: %d.", _video_family, _frames, _fblock, _snapped)
                _frames = _snapped
        # WAN 2.2 LONG VIDEO (Long-form 14): a clip longer than one planned piece is a chain of pieces (see _build_wan_chain).
        # Piece 1 is built below exactly like a single pass, only with piece 1's length. A clip that fits one piece is untouched.
        _wan_lens: list[int] = []
        _wan_svi = False
        _wan_is_14b = False
        _wan_total = _frames
        if _video_family == "wan22" and _frames > 0 and (_is_wan22_dual or _wan22_is_5b):
            _wseg = int(segment_frames or 0)
            if _wseg <= 0:
                try:
                    from backend.video_segments import plan_segment_frames as _plan_seg_w
                    _wseg = int(_plan_seg_w(models, width, height, _frames) or 0)
                except Exception as _wplan_exc:
                    logger.info("[RecipeLib] Wan long-video planning skipped (%s) - the clip generates in one pass.", _wplan_exc)
            _wseg = ((_wseg - 1) // 4) * 4 + 1 if _wseg > 0 else 0
            if 0 < _wseg < _frames and last_frame_image:
                logger.warning(
                    "[RecipeLib] Wan 2.2 long video: a last-frame picture was given with a clip longer than one %d-frame piece - chaining is not "
                    "supported together with a last frame, so the clip is generated in ONE pass.", _wseg,
                )
            elif 0 < _wseg < _frames:
                _wan_is_14b = bool(_is_wan22_dual)
                _wan_svi = _wan_is_14b and any(str(x.get("filename") or "") == _SVI_LORA_HIGH for x in _svi_extra_files) \
                    and any(str(x.get("filename") or "") == _SVI_LORA_LOW for x in _svi_extra_files)
                _wan_overlap = wan_chain_overlap(_wan_is_14b, _wan_svi)
                _wan_lens = wan_chain_lengths(_frames, _wseg, _wan_overlap)
                _wan_total = _frames
                logger.info(
                    "[Recipe] Wan 2.2 %s long video: expected %d piece(s) (%d requested frame(s), planned piece %d frame(s), %d repeated frame(s) per join, "
                    "SVI %s); found piece lengths %s; timed beats %s.",
                    "A14B" if _wan_is_14b else "5B", len(_wan_lens), _frames, _wseg, _wan_overlap,
                    "ON" if _wan_svi else "OFF (plain last-frame continuation%s)" % ("" if not _wan_is_14b else ": the SVI LoRAs are not in this job's model set"),
                    _wan_lens, "given" if _clean_piece_beats(piece_beats) else "not given",
                )
                _frames = _wan_lens[0]
        # The family CLIPLoader type must win over the image-path default.
        if _clip_type and clip_ref and clip_ref == ["10", 0] and "10" in graph:
            graph["10"]["inputs"]["type"] = _clip_type
            logger.info("[RecipeLib] Video %s CLIPLoader type set to '%s'.", _video_family, _clip_type)
        # Conditioning-positive/negative encoding per family:
        if _video_family == "minimax":
            # MiniMaxH3 REQUIRES its own text encoder + VIDEO VAE + AUDIO VAE
            # (seen live 2026-11-23: the pruned checkpoint carries NO clip/vae and
            # the video node crashed with "NoneType object has no attribute
            # tokenize"; and H3 generates video+audio JOINTLY, so the audio VAE is
            # needed to decode the audio half — verified against the official
            # video_minimax_h3_t2v template, 2026-11-24). The app ENFORCES all
            # three companions here — if any is missing, the build fails and names
            # them.
            _mm_enc = next((_te["filename"] for _te in (text_encoders or [])
                            if "minimax" in str(_te.get("filename") or "")), None)
            from backend.speed_switches import prefer_h3_vae as _prefer_h3_vae, apply_h3_model_patches as _h3_patches
            _mm_vae = _prefer_h3_vae([_v["filename"] for _v in (vaes or [])
                                      if "minimax" in str(_v.get("filename") or "")
                                      and "video" in str(_v.get("filename") or "")
                                      and "audio" not in str(_v.get("filename") or "")]) or None
            _mm_audio_vae = next((_v["filename"] for _v in (vaes or [])
                                  if "minimax" in str(_v.get("filename") or "")
                                  and "audio" in str(_v.get("filename") or "")), None)
            if not _mm_enc or not _mm_vae or not _mm_audio_vae:
                raise ValueError(
                    "MiniMax H3 video REQUIRES its own text encoder, VIDEO VAE, AND AUDIO VAE "
                    "(the pruned checkpoint carries NO clip/vae — ComfyUI crashes with 'NoneType' "
                    "object has no attribute 'tokenize' — and H3 generates video+audio jointly). "
                    "Queue the text encoder 'qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors' (smaller, "
                    "faster boot — models_search 'minimax h3' finds it), the video VAE "
                    "'minimax_h3_video_vae_fp16.safetensors', and the audio VAE "
                    "'minimax_h3_audio_vae_fp32.safetensors' alongside the checkpoint."
                )
            graph["10"] = {
                "class_type": "CLIPLoader",
                "inputs": {"clip_name": _mm_enc, "type": "minimax"},
            }
            clip_ref = ["10", 0]
            graph["11"] = {"class_type": "VAELoader", "inputs": {"vae_name": _mm_vae}}
            vae_ref = ["11", 0]
            graph["12"] = {"class_type": "VAELoader", "inputs": {"vae_name": _mm_audio_vae}}
            logger.info("[RecipeLib] MiniMax H3 companion loaders wired: encoder=%s video_vae=%s audio_vae=%s.", _mm_enc, _mm_vae, _mm_audio_vae)
            # MiniMaxH3ImageToVideo takes the RAW PROMPT STRING (no
            # CLIPTextEncode); it builds the latent itself (joint video+audio,
            # 24 fps, 17k+5 grid).
            _mm_i2v = bool(reference_image) and not minimax_legacy
            # IDENTITY + FIRST FRAME (user decision 2026-11-24): an attached
            # picture is used TWICE — as the `<Picture 1>` reference that holds
            # the person's look through every sampling step, AND as an AddGuide
            # anchor at frame 0 so the clip starts on that exact frame. Both are
            # stock ComfyUI H3 nodes (comfy_extras/nodes_minimax_h3.py).
            # minimax_legacy=True forces the older single-input first_frame graph:
            # the app sets it when the pod's installed node does not accept the
            # reference inputs (a version-skew pod, seen live 2026-11-24).
            if _mm_i2v:
                graph["20"] = {"class_type": "LoadImage", "inputs": {"image": reference_image}}
                graph["21"] = {
                    "class_type": "MiniMaxH3ReferenceToVideo",
                    "inputs": {
                        "clip": clip_ref, "vae": vae_ref, "prompt": prompt,
                        "width": width, "height": height, "length": _frames,
                        "ref_image_size": "match", "ref_images": {"ref_image_1": ["20", 0]},
                    },
                }
                graph["22"] = {
                    "class_type": "MiniMaxH3AddGuide",
                    "inputs": {
                        "positive": ["21", 0], "vae": vae_ref, "latent": ["21", 1],
                        "image": ["20", 0], "frame_idx": 0,
                    },
                }
                _pos, _latent = ["22", 0], ["21", 1]
                logger.info(
                    "[RecipeLib] MiniMax H3 reference-to-video: reference picture '%s' wired as the "
                    "<Picture 1> reference conditioning AND as the frame-0 guide.",
                    reference_image,
                )
            else:
                graph["25"] = {
                    "class_type": "MiniMaxH3ImageToVideo",
                    "inputs": {
                        "clip": clip_ref, "vae": vae_ref, "prompt": prompt,
                        "width": width, "height": height, "length": _frames,
                    },
                }
                # LEGACY FALLBACK (2026-11-24): with minimax_legacy the attached
                # picture is the video's FIRST FRAME (the pre-reference behaviour).
                if reference_image:
                    graph["20"] = {"class_type": "LoadImage", "inputs": {"image": reference_image}}
                    graph["25"]["inputs"]["first_frame"] = ["20", 0]
                _pos, _latent = ["25", 0], ["25", 1]
            if last_frame_image:
                graph["20b"] = {"class_type": "LoadImage", "inputs": {"image": last_frame_image}}
                graph["22b"] = {
                    "class_type": "MiniMaxH3AddGuide",
                    "inputs": {
                        "positive": _pos, "vae": vae_ref, "latent": _latent,
                        "image": ["20b", 0], "frame_idx": -1,
                    },
                }
                _pos = ["22b", 0]
                logger.info("[RecipeLib] MiniMax H3 last-frame guide wired (frame_idx=-1): %s.", last_frame_image)
            # H3 speed patches (2026-12-24): sparse attention then EasyCache on the model (after the LoRAs, before the sigma shift / guider).
            from backend.speed_switches import apply_h3_model_patches as _h3_patches
            model_ref = _h3_patches(graph, model_ref, "26", "H3 single/segmented video")
            graph["26"] = {
                "class_type": "MiniMaxH3SigmaShift",
                "inputs": {"model": model_ref, "shift_video": 12.0, "shift_audio": 3.0},
            }
            logger.info("[RecipeLib] MiniMax H3 sigma shift inputs set (shift_video=12.0 shift_audio=3.0).")
            graph["27"] = {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": _pos}}
            # H3 MODELS VIDEO AND AUDIO IN ONE PASS (user decision 2026-11-24):
            # the audio half is decoded by the single-shot tail and by each
            # segment below.
            model_ref = ["26", 0]
            _neg = ["27", 0]
            # LONG-VIDEO SEGMENTATION (2026-11-24, user mandate): when the app
            # planned a per-segment frame count SMALLER than the whole clip
            # (see backend/video_segments.plan_segment_frames), the clip is
            # generated as N SHORT SEGMENTS CHAINED INSIDE THIS ONE GRAPH —
            # segment 2 starts from segment 1's LAST frame, and so on — then
            # every segment's frames (ImageBatch) and audio (AudioConcat) are
            # concatenated and written as ONE mp4. The user asked for one long
            # video; they see one job and one file. Each segment's sampler
            # working set stays small, so a long clip stays on a CHEAPER card
            # instead of being forced onto an 80 GB one. H3 only (the app's only
            # image-to-video family, which last-frame -> first-frame chaining needs).
            # The WanH3 Hybrid family chains the same way (see _build_wanh3_video_graph).
            # The planned length is stepped up below to the 17k+5 grid.
            _seg = int(segment_frames or 0)
            if _seg <= 0 and _frames > 0:
                try:
                    from backend.video_segments import plan_segment_frames as _plan_seg
                    _seg = int(_plan_seg(models, width, height, _frames) or 0)
                except Exception as _plan_exc:
                    logger.info("[RecipeLib] Long-video planning skipped (%s) — the clip generates in one shot.", _plan_exc)
            if 0 < _seg < _frames:
                import math as _seg_math
                _carry = _chain_carry(_seg)
                _n = _chain_piece_count(_frames, _seg, _carry)
                _total = _seg + (_n - 1) * (_seg - _carry)
                _prev_img_ref = ["20", 0] if reference_image else None
                _beats_total_s = (_total / float(_fps)) if _fps else 0.0
                logger.info(
                    "[Recipe] expected %d piece(s) from the plan (%d requested frame(s), %d-frame pieces, %d carried frame(s) per join, "
                    "%d delivered); timed beats %s.",
                    _n, _frames, _seg, _carry, _total,
                    ("cover %.1f s of a %.1f s video" % (max([b["start_s"] for b in _clean_piece_beats(piece_beats)] or [0.0]), _beats_total_s))
                    if _clean_piece_beats(piece_beats) else "not given",
                )
                for _i in range(_n):
                    _b = 200 + _i * 10
                    _n_src, _n_guide, _n_zero, _n_smp, _n_dec, _n_aud, _n_last = (
                        str(_b), str(_b + 1), str(_b + 2), str(_b + 3), str(_b + 4),
                        str(_b + 5), str(_b + 6),
                    )
                    _p_start_f = _i * (_seg - _carry)
                    _piece_text = _piece_prompt(
                        prompt, piece_beats, _p_start_f / float(_fps), (_p_start_f + _seg) / float(_fps), "%d" % (_i + 1),
                    )
                    _carry_multi = _i > 0 and _carry > 1
                    if _mm_i2v:
                        # Each segment keeps the identity reference (<Picture 1>)
                        # AND is anchored on the previous segment's last frame, so
                        # the person does not drift across segment joins.
                        graph[_n_src] = {
                            "class_type": "MiniMaxH3ReferenceToVideo",
                            "inputs": {
                                "clip": clip_ref, "vae": vae_ref, "prompt": _piece_text,
                                "width": width, "height": height, "length": _seg,
                                "ref_image_size": "match", "ref_images": {"ref_image_1": ["20", 0]},
                            },
                        }
                        graph[_n_guide] = {
                            "class_type": "MiniMaxH3AddGuide",
                            "inputs": {
                                "positive": [_n_src, 0], "vae": vae_ref, "latent": [_n_src, 1],
                                "image": _prev_img_ref, "frame_idx": 0,
                            },
                        }
                        if _i > 0:
                            # Read by the app only: if the pod's guide node cannot take the picture, the piece falls back to a first-frame anchor.
                            graph[_n_guide]["_meta"] = {"title": "carried frames", "crd_carry_guide": True, "crd_save": str(900 + _i)}
                        _seg_pos, _seg_latent = [_n_guide, 0], [_n_src, 1]
                    else:
                        graph[_n_src] = {
                            "class_type": "MiniMaxH3ImageToVideo",
                            "inputs": {
                                "clip": clip_ref, "vae": vae_ref, "prompt": _piece_text,
                                "width": width, "height": height, "length": _seg,
                            },
                        }
                        _seg_pos, _seg_latent = [_n_src, 0], [_n_src, 1]
                        if _carry_multi:
                            # Carried clip anchored at frame 0 (MiniMaxH3AddGuide: positive, vae, latent, image, frame_idx).
                            graph[_n_guide] = {
                                "class_type": "MiniMaxH3AddGuide",
                                "inputs": {
                                    "positive": [_n_src, 0], "vae": vae_ref, "latent": [_n_src, 1],
                                    "image": _prev_img_ref, "frame_idx": 0,
                                },
                                # Read by the app only: if the pod's guide node cannot take the picture, the piece is anchored with first_frame instead.
                                "_meta": {"title": "carried frames", "crd_carry_guide": True, "crd_save": str(900 + _i)},
                            }
                            _seg_pos = [_n_guide, 0]
                        elif _prev_img_ref is not None:
                            graph[_n_src]["inputs"]["first_frame"] = _prev_img_ref
                    graph[_n_zero] = {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": _seg_pos}}
                    graph[_n_smp] = {
                        "class_type": "KSampler",
                        "inputs": {
                            "seed": int(seed) + _i, "steps": _steps, "cfg": _cfg,
                            "sampler_name": sampler, "scheduler": scheduler, "denoise": 1.0,
                            "model": model_ref, "positive": _seg_pos, "negative": [_n_zero, 0],
                            "latent_image": _seg_latent,
                        },
                    }
                    graph[_n_dec] = {"class_type": "VAEDecode", "inputs": {"samples": [_n_smp, 0], "vae": vae_ref}}
                    graph[_n_aud] = {"class_type": "VAEDecodeAudio", "inputs": {"samples": [_n_smp, 0], "vae": ["12", 0]}}
                    # ONE VIDEO FILE PER SEGMENT (user decision 2026-11-24): each
                    # segment is written to the pod's disk the moment THAT segment
                    # finishes — its own mp4, its own audio — instead of piling
                    # every segment's frames into one ImageBatch for a single
                    # final encode. Holding all 744 frames of a 30-second clip in
                    # one batch is what killed a 48 GB pod at the very end of a
                    # run (seen live 2026-11-24: every segment sampled, then the
                    # pod died in the final encode and the whole clip was lost).
                    # The app downloads each finished segment and joins them into
                    # ONE file ON THE USER'S OWN COMPUTER, so a crash can only
                    # ever cost the segment that was rendering.
                    _seg_img = [_n_dec, 0]
                    # PER-PIECE IN-BETWEEN FRAMES (Long-form 8): interpolate THIS piece before it is saved, then
                    # upscale it (same order as a single-pass clip). The chain to the next piece (_n_last) still reads
                    # the original decode, so pieces stay at render size.
                    _piece_fps = _fps
                    _piece_frames = _seg
                    if int(interpolate) > 1:
                        _seg_img = _add_piece_interpolation(graph, _seg_img, str(_b + 8), int(interpolate), interpolate_model)
                        _piece_fps = _fps * int(interpolate)
                        _piece_frames = _seg * int(interpolate)
                    _up_w, _up_h = _video_upscale_size(_video_family, width, height, upscale, _canvas_defaulted, upscaler)
                    if _up_w:
                        # Upscale only what is WRITTEN (see above).
                        _seg_img = _build_video_upscale(
                            graph, _seg_img, str(_b + 7), width, height, _up_w, _up_h, _piece_frames,
                            upscaler, upscaler_preset, upscaler_model,
                        )
                    graph[str(900 + _i)] = {
                        "class_type": "VHS_VideoCombine",
                        "inputs": {
                            "images": _seg_img,
                            "frame_rate": _piece_fps,
                            "loop_count": 0,
                            "filename_prefix": f"ComfyRunPod_seg{_i + 1:02d}",
                            "format": "video/h264-mp4",
                            "pingpong": False,
                            "save_output": True,
                            "audio": [_n_aud, 0],
                        },
                        # Read by the app's joiner (ComfyUI ignores _meta): how many saved frames at the START of this
                        # piece repeat the previous piece's end and must be dropped when the pieces are joined.
                        "_meta": {
                            "title": f"ComfyRunPod piece {_i + 1}",
                            "crd_overlap_drop": _chain_overlap_drop(_carry, int(interpolate) if int(interpolate) > 1 else 1) if _i > 0 else 0,
                            "crd_carry": _carry if _i > 0 else 0,
                            "crd_piece_frames": int(_piece_frames),
                        },
                    }
                    if _i < _n - 1:
                        _prev_img_ref = _chain_carry_frames(graph, [_n_dec, 0], _n_last, _seg, _carry)
                logger.info(
                    "[RecipeLib] Built a LONG-VIDEO workflow: %d H3 segment(s) of %d frame(s) "
                    "(requested %d, delivered %d) chained by carrying the last frame(s) of each piece into the next; EACH segment is "
                    "written as its own mp4 on the pod and the app joins them into ONE file on this "
                    "computer, so a crash can only cost the segment that was rendering.",
                    _n, _seg, _frames, _total,
                )
                if int(interpolate) > 1:
                    logger.info(
                        "[RecipeLib] Frame interpolation x%d is applied to EACH piece on the pod before it is saved "
                        "(each piece is written at %.0f fps).", int(interpolate), _fps * int(interpolate),
                    )
                if refine:
                    logger.warning(
                        "[RecipeLib] A detail pass was requested on a SEGMENTED clip - the detail pass is applied only "
                        "to single-pass clips, so this long clip is generated without it (interpolation still applies).",
                    )
                return graph
        else:
            graph["6"] = {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": clip_ref}}
            graph["7"] = {"class_type": "CLIPTextEncode", "inputs": {"text": negative_prompt, "clip": clip_ref}}
            if _video_family == "ltx":
                graph["24"] = {
                    "class_type": "LTXVConditioning",
                    "inputs": {"positive": ["6", 0], "negative": ["7", 0], "frame_rate": _fps},
                }
                graph["25"] = {
                    "class_type": "EmptyLTXVLatentVideo",
                    "inputs": {"width": width, "height": height, "length": _frames, "batch_size": 1},
                }
                _pos, _neg, _latent = ["24", 0], ["24", 1], ["25", 0]
            elif _video_family == "wan22" and _wan22_is_5b:
                # Wan 2.2 TI2V-5B: uses the 48-channel Wan 2.2 VAE latent node.
                graph["25"] = {
                    "class_type": "Wan22ImageToVideoLatent",
                    "inputs": {"vae": vae_ref, "width": width, "height": height, "length": _frames, "batch_size": 1},
                }
                if reference_image:
                    graph["20"] = {"class_type": "LoadImage", "inputs": {"image": reference_image}}
                    graph["25"]["inputs"]["start_image"] = ["20", 0]
                _pos, _neg, _latent = ["6", 0], ["7", 0], ["25", 0]
            elif _video_family == "vace":
                # Wan VACE: reference image (+ optional control video) -> the
                # clip follows the reference identity. trim_latent removes the
                # reference frames the node pads in front of the clip.
                if reference_image:
                    graph["20"] = {"class_type": "LoadImage", "inputs": {"image": reference_image}}
                graph["25"] = {
                    "class_type": "WanVaceToVideo",
                    "inputs": {
                        "positive": ["6", 0], "negative": ["7", 0], "vae": vae_ref,
                        "width": width, "height": height, "length": _frames,
                        "batch_size": 1, "strength": 1.0,
                    },
                }
                if reference_image:
                    graph["25"]["inputs"]["reference_image"] = ["20", 0]
                graph["26"] = {"class_type": "TrimVideoLatent", "inputs": {"samples": ["25", 2], "trim_amount": ["25", 3]}}
                _pos, _neg, _latent = ["25", 0], ["25", 1], ["26", 0]
            elif _video_family in ("animate", "animate2"):
                # Wan Animate: the reference picture drives identity. Wan 2.2
                # Animate uses WanAnimate2ToVideo (its pose branch is optional
                # and left to future work); Wan 2.1 Animate uses
                # WanAnimateToVideo.
                if reference_image:
                    graph["20"] = {"class_type": "LoadImage", "inputs": {"image": reference_image}}
                if _video_family == "animate2":
                    graph["25"] = {
                        "class_type": "WanAnimate2ToVideo",
                        "inputs": {
                            "positive": ["6", 0], "negative": ["7", 0], "vae": vae_ref,
                            "width": width, "height": height, "length": _frames,
                            "batch_size": 1, "video_frame_offset": 0,
                        },
                    }
                else:
                    graph["25"] = {
                        "class_type": "WanAnimateToVideo",
                        "inputs": {
                            "positive": ["6", 0], "negative": ["7", 0], "vae": vae_ref,
                            "width": width, "height": height, "length": _frames,
                            "batch_size": 1, "continue_motion_max_frames": 5, "video_frame_offset": 0,
                        },
                    }
                if reference_image:
                    graph["25"]["inputs"]["reference_image"] = ["20", 0]
                graph["26"] = {"class_type": "TrimVideoLatent", "inputs": {"samples": ["25", 2], "trim_amount": ["25", 3]}}
                _pos, _neg, _latent = ["25", 0], ["25", 1], ["26", 0]
            else:  # wan (2.1) or wan22 A14B (16-ch Wan 2.1 VAE)
                if reference_image and last_frame_image:
                    graph["20"] = {"class_type": "LoadImage", "inputs": {"image": reference_image}}
                    graph["20b"] = {"class_type": "LoadImage", "inputs": {"image": last_frame_image}}
                    graph["25"] = {
                        "class_type": "WanFirstLastFrameToVideo",
                        "inputs": {
                            "positive": ["6", 0], "negative": ["7", 0], "vae": vae_ref,
                            "width": width, "height": height, "length": _frames,
                            "batch_size": 1, "start_image": ["20", 0], "end_image": ["20b", 0],
                        },
                    }
                    _pos, _neg, _latent = ["25", 0], ["25", 1], ["25", 2]
                    logger.info("[RecipeLib] WanFirstLastFrameToVideo wired: start=%s, end=%s.", reference_image, last_frame_image)
                else:
                    graph["25"] = {
                        "class_type": "WanImageToVideo",
                        "inputs": {
                            "positive": ["6", 0], "negative": ["7", 0], "vae": vae_ref,
                            "width": width, "height": height, "length": _frames, "batch_size": 1,
                        },
                    }
                    if reference_image:
                        graph["20"] = {"class_type": "LoadImage", "inputs": {"image": reference_image}}
                        graph["25"]["inputs"]["start_image"] = ["20", 0]
                        if hold_identity:
                            # SVI-style anti-drift padding: fills the padding frames
                            # with the reference so identity holds without pinning.
                            graph["25"]["inputs"]["ref_pad_image"] = ["20", 0]
                    _pos, _neg, _latent = ["25", 0], ["25", 1], ["25", 2]
        if _is_wan22_dual and high_ref is not None and low_ref is not None:
            _split = max(1, int(_steps) // 2)
            graph["3"] = {
                "class_type": "KSamplerAdvanced",
                "inputs": {
                    "add_noise": "enable", "noise_seed": seed, "steps": _steps, "cfg": _cfg,
                    "sampler_name": sampler, "scheduler": scheduler,
                    "start_at_step": 0, "end_at_step": _split,
                    "return_with_leftover_noise": "enable",
                    "model": high_ref, "positive": _pos, "negative": _neg, "latent_image": _latent,
                },
            }
            graph["3b"] = {
                "class_type": "KSamplerAdvanced",
                "inputs": {
                    "add_noise": "disable", "noise_seed": seed, "steps": _steps, "cfg": _cfg,
                    "sampler_name": sampler, "scheduler": scheduler,
                    "start_at_step": _split, "end_at_step": 10000,
                    "return_with_leftover_noise": "disable",
                    "model": low_ref, "positive": _pos, "negative": _neg, "latent_image": ["3", 0],
                },
            }
            graph["8"] = {"class_type": "VAEDecode", "inputs": {"samples": ["3b", 0], "vae": vae_ref}}
        else:
            graph["3"] = {
                "class_type": "KSampler",
                "inputs": {
                    "seed": seed, "steps": _steps, "cfg": _cfg,
                    "sampler_name": sampler, "scheduler": scheduler, "denoise": 1.0,
                    "model": model_ref, "positive": _pos, "negative": _neg, "latent_image": _latent,
                },
            }
            graph["8"] = {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": vae_ref}}
        # WAN OUTPUT FPS (user decision 2026-12-22): Wan renders 16 fps natively; RIFE raises it to the wan_output_fps setting.
        # A job's own explicit interpolation (interpolate > 1) wins. H3 / hybrids are never touched (24 fps native).
        _wan_mult, _wan_nth = 1, 1
        if _video_family in ("wan", "wan22") and int(interpolate) <= 1 and int(wan_output_fps or 0) > 16:
            _wm, _wn = _wan_fps_plan(int(wan_output_fps))
            if _wm <= 1:
                logger.warning("[VideoSpeed] Wan output fps %s is not one of 16/24/32/48 - keeping 16 fps.", wan_output_fps)
            elif not str(interpolate_model or "").strip():
                logger.warning("[VideoSpeed] Wan output fps %s needs a RIFE frame-interpolation model but none is queued - keeping 16 fps.", wan_output_fps)
            elif _wan_lens and _wn > 1:
                logger.warning("[VideoSpeed] Wan output fps %s is not supported on a long joined Wan clip (pieces are joined at whole multiples of 16 fps) - keeping 16 fps for this clip.", wan_output_fps)
            else:
                _wan_mult, _wan_nth = _wm, _wn
        logger.info(
            "[VideoSpeed] %s render canvas %dx%d, upscaler %s, render fps %.0f -> output fps %.1f (RIFE x%d, keep every %d).",
            _video_family, width, height, _norm_upscaler(upscaler), _fps,
            _fps * (int(interpolate) if int(interpolate) > 1 else _wan_mult) / _wan_nth, (int(interpolate) if int(interpolate) > 1 else _wan_mult), _wan_nth,
        )
        if _wan_lens:
            return _build_wan_chain(
                graph, is_14b=_wan_is_14b, svi=_wan_svi, lens=_wan_lens, overlap=wan_chain_overlap(_wan_is_14b, _wan_svi),
                prompt=prompt, piece_beats=piece_beats, fps=_fps, seed=int(seed), steps=_steps, cfg=_cfg, sampler=sampler,
                scheduler=scheduler, width=width, height=height, vae_ref=vae_ref, clip_ref=clip_ref, high_ref=high_ref,
                low_ref=low_ref, model_ref=model_ref, loras=loras, diffusion_all=list(diffusion) + list(_svi_extra_files),
                interpolate=(int(interpolate) if int(interpolate) > 1 else _wan_mult), interpolate_model=interpolate_model, upscale=upscale, upscaler=upscaler,
                upscaler_preset=upscaler_preset, upscaler_model=upscaler_model, canvas_defaulted=_canvas_defaulted,
                refine=refine, shift=_wan22_shift,
            )
        _frames_out = ["8", 0]
        _out_fps = _fps
        # DETAIL PASS (opt-in, 2026-11-27): re-encode the decoded frames and run
        # ONE more low-denoise pass with the SAME video model, which re-renders
        # fine detail and holds it steady across frames. The generated audio is
        # untouched (it is decoded from the original samples).
        if refine and float(refine) > 0:
            graph["40"] = {"class_type": "VAEEncode", "inputs": {"pixels": _frames_out, "vae": vae_ref}}
            graph["41"] = {
                "class_type": "KSampler",
                "inputs": {
                    "seed": int(seed) + 7, "steps": max(4, int(_steps) // 2), "cfg": _cfg,
                    "sampler_name": sampler, "scheduler": scheduler,
                    "denoise": float(refine), "model": model_ref,
                    "positive": _pos, "negative": _neg, "latent_image": ["40", 0],
                },
            }
            graph["42"] = {"class_type": "VAEDecode", "inputs": {"samples": ["41", 0], "vae": vae_ref}}
            _frames_out = ["42", 0]
            logger.info(
                "[RecipeLib] Video DETAIL PASS on: frames re-rendered once with the same model at denoise %.2f.",
                float(refine),
            )
        # FRAME INTERPOLATION (opt-in, 2026-11-27): ComfyUI's own RIFE/FILM node
        # raises the frame count for smoother motion; the clip is written at the
        # raised fps. Needs a frame-interpolation model queued.
        _ie = int(interpolate) if int(interpolate) > 1 else _wan_mult
        _in = 1 if int(interpolate) > 1 else _wan_nth
        if _ie > 1:
            if not str(interpolate_model or "").strip():
                raise ValueError(
                    "Frame interpolation was requested but no frame-interpolation model is queued. "
                    "Queue one (models_search 'rife' or 'film') with model_type 'frame_interpolation'."
                )
            graph["45"] = {"class_type": "FrameInterpolationModelLoader", "inputs": {"model_name": str(interpolate_model)}}
            graph["46"] = {"class_type": "FrameInterpolate", "inputs": {"interp_model": ["45", 0], "images": _frames_out, "multiplier": _ie}}
            _frames_out = ["46", 0]
            if _in > 1:
                graph["48"] = {"class_type": "VHS_SelectEveryNthImage", "inputs": {"images": _frames_out, "select_every_nth": _in, "skip_first_images": 0}}
                _frames_out = ["48", 0]
            _out_fps = _fps * _ie / _in
            logger.info(
                "[RecipeLib] Frame interpolation on (x%d, keep every %d) - the clip is written at %.0f fps.",
                _ie, _in, _out_fps,
            )
        _up_w, _up_h = _video_upscale_size(_video_family, width, height, upscale, _canvas_defaulted, upscaler)
        if _up_w:
            _frames_out = _build_video_upscale(
                graph, _frames_out, "47", width, height, _up_w, _up_h,
                int(_frames) * max(1, _ie) // max(1, _in),
                upscaler, upscaler_preset, upscaler_model,
            )
        graph["9"] = {
            "class_type": "VHS_VideoCombine",
            "inputs": {
                "images": _frames_out,
                "frame_rate": _out_fps,
                "loop_count": 0,
                "filename_prefix": "ComfyRunPod",
                "format": "video/h264-mp4",
                "pingpong": False,
                "save_output": True,
            },
        }
        if _video_family == "minimax":
            # Decode the audio half of the single sampling pass and mux it into
            # the MP4 (the node's optional `audio` input writes <name>-audio.mp4,
            # which the /view downloader fetches).
            graph["28"] = {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["3", 0], "vae": ["12", 0]}}
            graph["9"]["inputs"]["audio"] = ["28", 0]
            logger.info(
                "[RecipeLib] MiniMax H3: generated audio decoded and muxed into the MP4 "
                "(a user-attached track replaces it after download).",
            )
        _mode_label = "IMAGE-TO-VIDEO" if reference_image else "TEXT-TO-VIDEO"
        logger.info(
            "[RecipeLib] Built a %s %s workflow: diffusion=%s checkpoint=%s text_encoder=%s vae=%s, %d LoRA(s), %dx%d, %d frame(s) @ %.1f fps, steps=%s, cfg=%s, sampler=%s/%s.",
            _video_family, _mode_label,
            diffusion[0]["filename"] if diffusion else "-",
            checkpoints[0]["filename"] if checkpoints else "-",
            text_encoders[0]["filename"] if text_encoders else "-",
            vaes[0]["filename"] if vaes else "-",
            len(loras), width, height, _frames, _fps, steps, cfg, sampler, scheduler,
        )
        logger.info(
            "[RecipeLib] Video stages: reference=%s detail_pass=%s interpolation=x%d.",
            "yes" if reference_image else "no",
            ("%.2f" % float(refine)) if refine else "off",
            int(interpolate) if int(interpolate) > 1 else 1,
        )
        return graph

    # LATENT SOURCE (user request 2026-10-02): text2img uses an empty latent;
    # img2img (a reference image was provided) loads the picture, scales it to
    # the target canvas, and encodes it to a latent the sampler starts from.
    if reference_image:
        graph["20"] = {"class_type": "LoadImage", "inputs": {"image": reference_image}}
        graph["21"] = {
            "class_type": "ImageScale",
            "inputs": {
                "image": ["20", 0],
                "upscale_method": "lanczos",
                "width": width,
                "height": height,
                "crop": "disabled",
            },
        }
        graph["22"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["21", 0], "vae": vae_ref}}
        latent_ref = ["22", 0]
    else:
        graph["5"] = {"class_type": "EmptyLatentImage", "inputs": {"width": width, "height": height, "batch_size": 1}}
        latent_ref = ["5", 0]

    # Positive / negative text encode.
    graph["6"] = {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": clip_ref}}
    graph["7"] = {"class_type": "CLIPTextEncode", "inputs": {"text": negative_prompt, "clip": clip_ref}}

    # Sampler.
    graph["3"] = {
        "class_type": "KSampler",
        "inputs": {
            "seed": seed,
            "steps": steps,
            "cfg": cfg,
            "sampler_name": sampler,
            "scheduler": scheduler,
            "denoise": denoise,
            "model": model_ref,
            "positive": ["6", 0],
            "negative": ["7", 0],
            "latent_image": latent_ref,
        },
    }

    # VAE decode.
    graph["8"] = {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": vae_ref}}

    # REAL PEOPLE IN THE IMAGE (Stage 2 + the identity chain, user request
    # 2026-10-02): the DECODED image goes through ONE face swap per real person
    # the user attached. Each swap is told WHICH face in the picture to replace
    # (its `input_faces_index` input, read from the pack's own nodes.py on
    # 2026-10-02), so identity #1 lands on the first face, identity #2 on the
    # second face, and so on. That is how TWO real people end up in one image.
    #
    # It is a POST-process on the finished image, so it works with ANY diffusion
    # model — including Krea-2, the app's gold standard — and it adds a one-time
    # pod download (the swap files + the face-restore model). See
    # backend/face_identity.py and backend/face_swap.py.
    #
    # `face_identities` (a list) wins when present; a single `face_swap_reference`
    # is still honored and behaves exactly as before (identity #1 -> face slot 0).
    _identities = [str(n).strip() for n in (face_identities or []) if str(n or "").strip()]
    if not _identities and str(face_swap_reference or "").strip():
        _identities = [str(face_swap_reference).strip()]
    if _identities:
        from backend.face_swap import FACE_SWAP_CLASS, SWAP_MODEL_NAME, RESTORE_MODEL_NAME
        _current_image = ["8", 0]
        for _slot, _identity_picture in enumerate(_identities):
            _load_id = f"40{_slot}"
            _swap_id = f"41{_slot}"
            graph[_load_id] = {"class_type": "LoadImage", "inputs": {"image": _identity_picture}}
            graph[_swap_id] = {
                "class_type": FACE_SWAP_CLASS,
                "inputs": {
                    "enabled": True,
                    "input_image": _current_image,
                    "source_image": [_load_id, 0],
                    "swap_model": SWAP_MODEL_NAME,
                    "facedetection": "retinaface_resnet50",
                    # FACE RESTORE (user request 2026-11-26): the swap pastes the face
                    # 128px face back, which is soft at 2048-wide output. CodeFormer
                    # sharpens it while keeping skin texture (GFPGAN over-smoothed and
                    # erased the freckles); `codeformer_weight` trades restoration for
                    # fidelity — a higher value keeps more of the real skin.
                    "face_restore_model": RESTORE_MODEL_NAME,
                    "face_restore_visibility": 1,
                    "codeformer_weight": 0.6,
                    "detect_gender_input": "no",
                    "detect_gender_source": "no",
                    "input_faces_index": str(_slot),
                    "source_faces_index": "0",
                    "console_log_level": 1,
                },
            }
            _current_image = [_swap_id, 0]
        graph["9"] = {"class_type": "SaveImage", "inputs": {"filename_prefix": "ComfyRunPod", "images": _current_image}}
    else:
        graph["9"] = {"class_type": "SaveImage", "inputs": {"filename_prefix": "ComfyRunPod", "images": ["8", 0]}}

    logger.info(
        "[RecipeLib] Built a workflow FROM THE QUEUED MODELS: diffusion=%s checkpoint=%s text_encoder=%s vae=%s, %d LoRA(s), %dx%d, steps=%s, cfg=%s, sampler=%s/%s.",
        diffusion[0]["filename"] if diffusion else "-",
        checkpoints[0]["filename"] if checkpoints else "-",
        text_encoders[0]["filename"] if text_encoders else "-",
        vaes[0]["filename"] if vaes else "-",
        len(loras), width, height, steps, cfg, sampler, scheduler,
    )
    if reference_image:
        logger.info(
            "[RecipeLib] img2img: starting from reference image '%s' (denoise=%.2f) — LoadImage -> ImageScale -> VAEEncode.",
            reference_image, denoise,
        )
    if _identities:
        from backend.face_identity import describe_identities
        logger.info(
            "[RecipeLib] REAL PEOPLE: %s. Each one is a chained face swap (ReActorFaceSwap -> face restore -> SaveImage), so this works with ANY model including Krea-2 and adds a one-time pod download (the swap files + the face-restore model).",
            describe_identities(_identities),
        )
    return graph


def save_ai_workflow(
    *,
    name: str,
    graph: dict[str, Any],
    context: str,
    custom_nodes: list[str] | None = None,
) -> str:
    """Save an AI-composed workflow into the library's workflows collection.

    The `context` is a plain-English description of the prompt/use-case the
    workflow was built for, so the AI can study it later to guide future
    compositions (user mandate 2026-08-26). Deduped by graph content hash —
    re-composing the same graph updates the existing entry's context instead
    of duplicating it.
    """
    data = load_library()
    now = time.time()
    workflow_hash = hashlib.sha256(json.dumps(graph, sort_keys=True).encode("utf-8")).hexdigest()[:16]
    workflow_id = f"wf_{workflow_hash}"
    existing = data["workflows"].get(workflow_id)
    if existing:
        if context and existing.get("context") != context:
            existing["context"] = context
            existing["updated_ts"] = now
            logger.info("[RecipeLib] Updated context for AI workflow %s.", workflow_id)
        save_library(data)
        return workflow_id
    data["workflows"][workflow_id] = {
        "id": workflow_id,
        "name": name or workflow_id,
        "graph": graph,
        "custom_nodes": custom_nodes or [],
        "context": context,
        "source": "ai",
        "added_ts": now,
    }
    save_library(data)
    logger.info("[RecipeLib] Saved AI-composed workflow %s '%s' (%d node(s), context: %.80s).",
                workflow_id, name or workflow_id, len(graph), context)
    return workflow_id


# ------------------------------------------------------- recipe editing

def update_recipe(
    recipe_id: str,
    *,
    name: str | None = None,
    prompt: str | None = None,
    negative_prompt: str | None = None,
    settings: dict[str, Any] | None = None,
    models: list[dict[str, Any]] | None = None,
    personal_notes: str | None = None,
) -> dict[str, Any]:
    """Edit a saved recipe: rename, change prompt/settings, and/or fill in
    missing download links.

    Models are merged into the shared models collection (one entry per
    filename) so a link fix repairs every recipe that uses that model. Returns
    the updated missing_links list so the UI can re-flag anything still empty.
    """
    data = load_library()
    recipe = data.get("recipes", {}).get(recipe_id)
    if not recipe:
        return {"ok": False, "error": f"Recipe '{recipe_id}' not found."}
    now = time.time()

    if name is not None:
        recipe["name"] = str(name).strip() or recipe.get("name")
    if prompt is not None:
        recipe["prompt"] = prompt
    if negative_prompt is not None:
        recipe["negative_prompt"] = negative_prompt
    if settings is not None:
        recipe["settings"] = settings
    # PERSONAL NOTES (user mandate 2026-08-31): persist the user's own thoughts
    # on this recipe so the AI can read them when composing combinations.
    if personal_notes is not None:
        recipe["personal_notes"] = personal_notes

    if models is not None:
        new_refs: list[dict[str, Any]] = []
        for m in models:
            filename = str(m.get("filename", "")).strip()
            if not filename:
                continue
            url = str(m.get("url", "") or "").strip()
            mtype = m.get("type") or "models"
            existing = data["models"].get(filename)
            if existing:
                if url and existing.get("url") != url:
                    existing["url"] = url
                    existing["url_status"] = "manual"
                    existing["updated_ts"] = now
                    logger.info("[RecipeLib] Updated link for model '%s' (recipe edit).", filename)
            elif url:
                data["models"][filename] = {
                    "filename": filename,
                    "type": mtype,
                    "url": url,
                    "url_status": "manual",
                    "directory": m.get("directory") or "",
                    "added_ts": now,
                }
                logger.info("[RecipeLib] Added model '%s' (type=%s) during recipe edit.", filename, mtype)
            ref: dict[str, Any] = {"filename": filename, "type": mtype}
            if m.get("strength") is not None:
                ref["strength"] = m["strength"]
            new_refs.append(ref)
        recipe["models"] = new_refs
        recipe["missing_links"] = [
            r["filename"] for r in new_refs
            if not str((data["models"].get(r["filename"]) or {}).get("url") or "").strip()
        ]

    recipe["updated_ts"] = now
    save_library(data)
    logger.info("[RecipeLib] Updated recipe %s '%s' (%d model(s), %d missing link(s)).",
                recipe_id, recipe.get("name"), len(recipe.get("models") or []), len(recipe.get("missing_links") or []))
    return {"ok": True, "recipe_id": recipe_id, "missing_links": recipe.get("missing_links", [])}


def update_model_url(filename: str, new_url: str) -> dict[str, Any]:
    """Replace a model's download URL in the LOCAL RECIPE DATABASE.

    USER MANDATE (2026-09-01): the stall popup's "Replace URL" button updates
    the model's URL in the persistent recipe library (models[filename].url) so
    FUTURE pod sessions that use that model download from the new link. This
    has NOTHING to do with the active pod session — no live download, no pod
    interaction. The model entry is created if it does not exist yet (so a
    stalled model that was never saved to the library still gets a working URL
    recorded for next time).
    """
    filename = str(filename or "").strip()
    new_url = str(new_url or "").strip()
    if not filename:
        return {"ok": False, "error": "No model filename given."}
    if not new_url.startswith(("http://", "https://")):
        return {"ok": False, "error": "The new URL must be a real http(s) download link."}
    data = load_library()
    data.setdefault("models", {})
    now = time.time()
    existing = data["models"].get(filename)
    if existing:
        old_url = existing.get("url", "")
        existing["url"] = new_url
        existing["url_status"] = "manual"
        existing["updated_ts"] = now
        logger.info("[RecipeLib] Replaced URL for model '%s' (was %.120s -> now %.120s).", filename, old_url, new_url)
    else:
        data["models"][filename] = {
            "filename": filename,
            "type": "checkpoints",
            "url": new_url,
            "url_status": "manual",
            "directory": "",
            "added_ts": now,
        }
        logger.info("[RecipeLib] Recorded new model '%s' with URL %.120s (stall replace).", filename, new_url)
    save_library(data)
    return {"ok": True, "filename": filename, "url": new_url}


# CONCURRENT-WRITE LOCK (blind-spot fix 2026-11-26): with several training pods
# finishing at once, two register_trained_lora calls could both load the library,
# each add its own entry, and the second save would clobber the first. Serialize
# the load-modify-save.
_library_write_lock = threading.Lock()


def register_trained_lora(
    filename: str, url: str, purpose: str = "", trigger_words: list[str] | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Record a LOCALLY-TRAINED LoRA (Stage 3, 2026-10-02) in the library.

    The training pipeline (backend/lora_training.py) downloads the finished
    LoRA from the training pod, re-hosts it (HuggingFace / Zenodo / R2 — the
    same providers the stall popup uses), and registers the resulting direct
    URL here so EVERY future pod session can download and use it like any
    other library LoRA. The entry is type 'loras' (update_model_url defaults
    new entries to 'checkpoints', which would build the wrong loader graph).
    """
    filename = str(filename or "").strip()
    url = str(url or "").strip()
    if not filename or not url.startswith(("http://", "https://")):
        return {"ok": False, "error": "A trained LoRA needs a filename and a real http(s) URL."}
    with _library_write_lock:
        data = load_library()
        data.setdefault("models", {})
        now = time.time()
        entry = data["models"].get(filename) or {}
        entry.update({
            "filename": filename,
            "type": "loras",
            "url": url,
            "url_status": "manual",
            "directory": "",
            "purpose": str(purpose or entry.get("purpose") or "").strip(),
            "added_ts": entry.get("added_ts") or now,
            "updated_ts": now,
            "trained_locally": True,
        })
        # The trigger word is what ACTIVATES a person LoRA in the prompt. Store
        # it in the same structured field every other LoRA uses so the AI appends
        # it automatically — the free-text purpose alone was not enough (the AI
        # could not activate the trained LoRA; seen live 2026-11-26).
        trigs = [str(t).strip() for t in (trigger_words or []) if str(t).strip()]
        if trigs:
            entry["trigger_words"] = trigs
        # EXTRA PROVENANCE (user decision 2026-11-26): the LoRA TYPE (character /
        # body_type / style / concept / part), the base family, whether it came
        # from the AI conversation or the user's button, the dataset size, and
        # the target record. This is the note a future agent or the user reads
        # to know HOW to use the trained LoRA.
        for _k, _v in (extra or {}).items():
            if _v not in (None, "", [], {}):
                entry[_k] = _v
        data["models"][filename] = entry
        save_library(data)
    logger.info("[RecipeLib] Registered TRAINED LoRA '%s' (type=loras, url %.120s, purpose=%.80s).", filename, url, purpose)
    return {"ok": True, "filename": filename, "url": url}


def record_model_sizes(sizes: dict[str, float]) -> dict[str, Any]:
    """Persist MEASURED download sizes (MB) for models already in the library.

    SPEED (2026-09-29): the launch path HEADs every queued model's URL for its
    Content-Length when the library has no stored size — ~1-4 s per model, on
    EVERY launch. Persisting the HEADed size here means the NEXT launch skips
    the HEAD entirely (and the container-disk sizing becomes exact). This is a
    pure DATA write of a measured fact (no user approval needed — it is not a
    preference). Only models ALREADY in the library are enriched; a size alone
    never invents a model entry. One load + one save for the whole batch.
    """
    clean: dict[str, float] = {}
    for fname, mb in (sizes or {}).items():
        fname = str(fname or "").strip()
        try:
            mb = float(mb or 0.0)
        except (TypeError, ValueError):
            continue
        if fname and mb > 0:
            clean[fname] = mb
    if not clean:
        return {"ok": True, "updated": 0}
    data = load_library()
    data.setdefault("models", {})
    now = time.time()
    updated = 0
    for fname, mb in clean.items():
        entry = data["models"].get(fname)
        if not isinstance(entry, dict):
            continue
        if float(entry.get("size_mb") or 0.0) == mb:
            continue
        entry["size_mb"] = mb
        entry["size_ts"] = now
        updated += 1
    if updated:
        save_library(data)
        logger.info("[RecipeLib] Recorded measured size for %d model(s) — future launches skip the size HEAD.", updated)
    return {"ok": True, "updated": updated}


def update_recipe_notes(recipe_id: str, find: str, replace: str) -> dict[str, Any]:
    """Apply ONE user-approved find/replace edit to a recipe's PERSONAL NOTES.

    USER MANDATE (2026-09-23): the AI may PROPOSE edits to the user's recipe
    notes (e.g. recording what a model contributes) but they are applied ONLY
    after the user approves the red/green diff — same policy as guideline
    edits. The `find` text must appear VERBATIM in the recipe's current
    personal_notes (or the notes must be empty and find be empty, which
    APPENDS the replacement as the first note).
    """
    recipe_id = str(recipe_id or "").strip()
    find_txt = str(find or "")
    replace_txt = str(replace or "")
    if not recipe_id:
        return {"ok": False, "error": "No recipe id given."}
    data = load_library()
    rec = (data.get("recipes") or {}).get(recipe_id)
    if not rec:
        return {"ok": False, "error": f"Recipe '{recipe_id}' not found in the library."}
    existing = str(rec.get("personal_notes") or "")
    if find_txt and find_txt not in existing:
        return {"ok": False, "error": "The find text was not found in this recipe's personal notes (it must match VERBATIM)."}
    if not find_txt:
        # Empty find = append (used when the recipe has no notes yet).
        new_notes = (existing + ("\n" if existing and replace_txt else "") + replace_txt).strip()
    else:
        new_notes = existing.replace(find_txt, replace_txt, 1)
    rec["personal_notes"] = new_notes
    save_library(data)
    logger.info("[RecipeLib] User-approved note edit on recipe %s (%s): replaced %.60s with %.60s.",
                recipe_id, rec.get("name"), find_txt, replace_txt)
    return {"ok": True, "recipe_id": recipe_id, "notes": new_notes}


# ----------------------------------------------------------------- model knowledge

# Text fields of the MODEL knowledge record the user may approve edits to
# (via the AI's edit_model_notes action). Structured fields
# (works_with / conflicts_with / recommended_strength / confidence) are set
# wholesale, not find/replace — see update_model_knowledge.
MODEL_NOTE_TEXT_FIELDS = ("purpose", "use_when", "strengths", "weaknesses", "comparisons")
MODEL_KNOWLEDGE_FIELDS = MODEL_NOTE_TEXT_FIELDS + (
    "works_with", "conflicts_with", "recommended_strength", "confidence", "source",
)


def get_model_entry(filename: str) -> dict[str, Any] | None:
    """Return the shared models-map entry for a filename (or None)."""
    filename = str(filename or "").strip()
    if not filename:
        return None
    data = load_library()
    entry = (data.get("models") or {}).get(filename)
    return entry if isinstance(entry, dict) else None


def update_model_notes(filename: str, field: str, find: str, replace: str) -> dict[str, Any]:
    """Apply ONE user-approved find/replace edit to a MODEL KNOWLEDGE text field.

    USER-APPROVED PLAN (2026-09-23, plans/model_knowledge_plan.md): the AI may
    PROPOSE edits to a model's knowledge (purpose, use_when, strengths,
    weaknesses, comparisons) so lessons learned in one recipe follow the MODEL
    across recipes — but they are applied ONLY after the user approves the
    red/green diff (same policy as recipe-note edits). `find` must appear
    VERBATIM in the field (or the field must be empty and find empty, which
    APPENDS the replacement).
    """
    filename = str(filename or "").strip()
    field = str(field or "").strip()
    find_txt = str(find or "")
    replace_txt = str(replace or "")
    if not filename:
        return {"ok": False, "error": "No model filename given."}
    if field not in MODEL_NOTE_TEXT_FIELDS:
        return {"ok": False, "error": f"Field '{field}' is not a model-note text field (use one of: {', '.join(MODEL_NOTE_TEXT_FIELDS)})."}
    data = load_library()
    entry = (data.get("models") or {}).get(filename)
    if not isinstance(entry, dict):
        return {"ok": False, "error": f"Model '{filename}' is not in the library."}
    existing = str(entry.get(field) or "")
    if find_txt and find_txt not in existing:
        return {"ok": False, "error": f"The find text was not found in this model's '{field}' (it must match VERBATIM)."}
    if not find_txt:
        new_value = (existing + ("\n" if existing and replace_txt else "") + replace_txt).strip()
    else:
        new_value = existing.replace(find_txt, replace_txt, 1)
    entry[field] = new_value
    if not entry.get("source"):
        entry["source"] = "user"
    entry["updated_ts"] = time.time()
    save_library(data)
    logger.info("[RecipeLib] User-approved knowledge edit on model '%s' field '%s': replaced %.60s with %.60s.",
                filename, field, find_txt, replace_txt)
    return {"ok": True, "filename": filename, "field": field, "value": new_value}


def set_model_knowledge_field(filename: str, field: str, value: Any) -> dict[str, Any]:
    """Set a STRUCTURED knowledge field wholesale (user-approved, not find/replace).

    Used for: works_with / conflicts_with (lists of filenames), a
    recommended_strength (number), confidence (a guidelines-style tag), and
    source. Only the fields in MODEL_KNOWLEDGE_FIELDS are writable.

    USER-APPROVED PLAN (2026-09-23, AI-search policy): field "url" is ALSO
    writable — the AI may PROPOSE a download URL it found via web research
    (Civitai JSON API / civarchive / HF) and the user approves the red/green
    card before it is saved. The value must be a real http(s) link. This is
    the ONLY AI-reachable write path to the library's url field; generation
    model SELECTION still comes from the library only (unchanged policy).
    """
    filename = str(filename or "").strip()
    field = str(field or "").strip()
    if not filename:
        return {"ok": False, "error": "No model filename given."}
    if field == "url":
        # URL updates go through the same user-approved card, with a sanity
        # check so a garbage value can never enter the download path.
        url_value = str(value or "").strip()
        if not url_value.startswith(("http://", "https://")):
            return {"ok": False, "error": "A model url must start with http:// or https://."}
        data = load_library()
        entry = (data.get("models") or {}).get(filename)
        if not isinstance(entry, dict):
            return {"ok": False, "error": f"Model '{filename}' is not in the library."}
        old_url = str(entry.get("url") or "")
        entry["url"] = url_value
        entry["updated_ts"] = time.time()
        save_library(data)
        logger.info("[RecipeLib] User-approved URL update on model '%s': old=%.80s new=%.80s.",
                    filename, old_url, url_value)
        return {"ok": True, "filename": filename, "field": "url", "value": url_value}
    if field not in MODEL_KNOWLEDGE_FIELDS:
        return {"ok": False, "error": f"Field '{field}' is not a settable knowledge field (use one of: {', '.join(MODEL_KNOWLEDGE_FIELDS)}, url)."}
    data = load_library()
    entry = (data.get("models") or {}).get(filename)
    if not isinstance(entry, dict):
        return {"ok": False, "error": f"Model '{filename}' is not in the library."}
    entry[field] = value
    entry["updated_ts"] = time.time()
    save_library(data)
    logger.info("[RecipeLib] Knowledge field '%s' set on model '%s' (value: %.80s).",
                field, filename, json.dumps(value, ensure_ascii=False)[:80])
    return {"ok": True, "filename": filename, "field": field, "value": value}


def enrich_model_knowledge_entry(entry: dict[str, Any], *, base_model: str,
                                 trigger_words: list[str], civitai_summary: str) -> bool:
    """Merge auto-fetched Civitai facts into ONE models-map entry (in memory).

    ONLY knowledge-free fields are written — a fetch never overwrites anything
    (least the user's approved lessons). Returns True when anything changed.
    Caller is responsible for save_library().
    """
    changed = False
    if base_model and not entry.get("base_model"):
        entry["base_model"] = base_model
        changed = True
    if trigger_words and not entry.get("trigger_words"):
        entry["trigger_words"] = trigger_words
        changed = True
    if civitai_summary and not entry.get("civitai_summary"):
        entry["civitai_summary"] = civitai_summary
        changed = True
    if changed:
        entry["knowledge_ts"] = time.time()
    return changed


def models_missing_knowledge() -> list[str]:
    """Filenames of library models that have NO auto-knowledge yet.

    Used by the startup catch-up sweep (main.py): models whose enrichment
    failed transiently get retried on a later launch. Models WITHOUT a Civitai
    URL are excluded — they can never be auto-enriched (they learn via
    experiments and user answers instead).
    """
    from backend.civitai import parse_civitai_url
    out: list[str] = []
    for filename, entry in (load_library().get("models") or {}).items():
        if not isinstance(entry, dict):
            continue
        if any(entry.get(k) for k in ("base_model", "trigger_words", "civitai_summary")):
            continue
        if entry.get("url") and parse_civitai_url(str(entry["url"])):
            out.append(filename)
    return out


def clear_model_url(filename: str) -> dict[str, Any]:
    """Clear a model's download URL in the LOCAL RECIPE DATABASE.

    Used by the automatic URL-repair flow (backend/url_repair.py): before
    searching for a replacement, the old (dead) URL is cleared so the resolver
    does NOT find it in the library and return it unchanged. The entry keeps
    its type/directory metadata; url_status is set to "dead" so the UI can show
    why the model has no link.
    """
    filename = str(filename or "").strip()
    if not filename:
        return {"ok": False, "error": "No model filename given."}
    data = load_library()
    data.setdefault("models", {})
    existing = data["models"].get(filename)
    if not existing:
        return {"ok": False, "error": f"Model '{filename}' is not in the library."}
    existing["url"] = ""
    existing["url_status"] = "dead"
    existing["updated_ts"] = time.time()
    save_library(data)
    logger.info("[RecipeLib] Cleared URL for model '%s' (marked dead — awaiting a replacement).", filename)
    return {"ok": True, "filename": filename}

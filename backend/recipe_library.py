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
import sys
import time
from pathlib import Path
from typing import Any

from backend.image_metadata import _read_png_text_chunks

logger = logging.getLogger("RecipeLib")

# Video containers civitai-red serves (verified 2026-08-26: MP4s carry the
# SAME ComfyUI prompt-graph JSON as PNGs, inside a 'data' metadata atom).
VIDEO_EXTENSIONS = (".mp4", ".mov", ".m4v")

LIBRARY_FILENAME = "recipe_library.json"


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
    """Locate the library file next to the exe (frozen) or in the project root."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / LIBRARY_FILENAME
    return Path(__file__).resolve().parent.parent / LIBRARY_FILENAME


def _empty_store() -> dict[str, Any]:
    return {"models": {}, "workflows": {}, "recipes": {}}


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
    if not models:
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

    # 2. Store the workflow once (dedup by graph content hash).
    graph = draft.get("workflow") or {}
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
    content_hash = draft.get("content_hash") or workflow_hash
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
        "custom_nodes": draft.get("custom_nodes") or [],
        "missing_links": [m["filename"] for m in models if not str(m.get("url", "") or "").strip()],
        "source_png": draft.get("source_png", ""),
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
    """Remove one recipe. Models/workflows stay (other recipes may use them)."""
    data = load_library()
    removed = data["recipes"].pop(recipe_id, None)
    if not removed:
        return {"ok": False, "error": f"Recipe '{recipe_id}' not found."}
    save_library(data)
    logger.info("[RecipeLib] Deleted recipe %s '%s'.", recipe_id, removed.get("name"))
    return {"ok": True}


# ------------------------------------------------------- assistant (READ-ONLY)

def catalog_for_assistant() -> dict[str, Any]:
    """Compact, read-only view for the AI assistant.

    Deliberately SMALL: names, prompts (trimmed), models, settings — but NOT
    the full workflow graphs (those can be tens of KB each and would drown the
    assistant's context). The backend loads the full graph for whichever
    recipe is actually chosen. There is NO write path to the library anywhere
    in the assistant's toolset (user mandate).
    """
    data = load_library()
    recipes = []
    for recipe in data.get("recipes", {}).values():
        recipes.append({
            "id": recipe.get("id"),
            "name": recipe.get("name"),
            "prompt": (recipe.get("prompt") or "")[:300],
            "negative_prompt": (recipe.get("negative_prompt") or "")[:150],
            "models": recipe.get("models", []),
            "settings": recipe.get("settings", {}),
            "custom_nodes": recipe.get("custom_nodes", []),
            "missing_links": recipe.get("missing_links", []),
        })
    workflows = []
    for workflow in data.get("workflows", {}).values():
        workflows.append({
            "id": workflow.get("id"),
            "name": workflow.get("name"),
            "custom_nodes": workflow.get("custom_nodes", []),
        })
    models = [
        {"filename": m.get("filename"), "type": m.get("type"), "has_link": bool(m.get("url"))}
        for m in data.get("models", {}).values()
    ]
    return {"recipes": recipes, "workflows": workflows, "models": models}


def get_recipe_full(recipe_id: str) -> dict[str, Any] | None:
    """Full recipe detail INCLUDING the workflow graph (backend use only)."""
    data = load_library()
    recipe = data.get("recipes", {}).get(recipe_id)
    if not recipe:
        return None
    workflow = data.get("workflows", {}).get(recipe.get("workflow_id", ""), {})
    return {**recipe, "workflow_graph": workflow.get("graph", {})}

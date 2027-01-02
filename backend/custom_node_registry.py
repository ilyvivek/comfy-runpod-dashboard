"""Custom-node registry — maps ComfyUI-Registry pack names to git clone URLs.

Recipe graphs carry their required custom node PACKS as ComfyUI-Registry names
(e.g. "rgthree-comfy"), but the pod bootstrap needs a git URL to clone
(`git clone <url> ComfyUI/custom_nodes/<name>`). This module bridges the two.

Storage (mirrors the recipe library pattern): ONE JSON file next to the exe
(`custom_node_registry.json`, gitignored) so the user can add/repair entries
without rebuilding. On first run it is seeded from a BUNDLED template (added
to --add-data in build_exe.bat) so the exe ships with the common packs known.

AGENTS.md rule 13: git URLs are external identifiers and must NOT be invented.
The bundled seed contains only well-known, publicly-verifiable repos. Any pack
the user imports that is NOT in the registry is surfaced in the UI as needing
a URL — the user pastes it in, and it is saved for next time.

All log messages are prefixed [NodeReg] and written in plain English.
"""
from __future__ import annotations

import asyncio
import json
import logging
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("NodeReg")
_LAST_LOGGED_CLASS_SETS: dict[str, tuple] = {}  # last set logged per message, so repeats stay quiet

REGISTRY_FILENAME = "custom_node_registry.json"

# Well-known ComfyUI custom-node repos (publicly documented, verified URLs).
# Seeded into the live registry on first run. The user can add more.
DEFAULT_REGISTRY: dict[str, str] = {
    "rgthree-comfy": "https://github.com/rgthree/rgthree-comfy",
    "ComfyUI-VideoHelperSuite": "https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite",
    # AI VIDEO UPSCALERS (Long-form 7, 2026-12-22): FlashVSR is the default (AILab_FlashVSR node), SeedVR2 the
    # quality option (SeedVR2VideoUpscaler node). Both read from each pack's own GitHub repo.
    "ComfyUI-FlashVSR": "https://github.com/1038lab/ComfyUI-FlashVSR",
    "ComfyUI-SeedVR2_VideoUpscaler": "https://github.com/numz/ComfyUI-SeedVR2_VideoUpscaler",
    # WANH3 HYBRID (Long-form 8, 2026-12-22): Wan 2.2 drafts, MiniMax H3 finishes. Node classes verified from the pack's
    # own __init__.py NODE_CLASS_MAPPINGS: YAWWanReferencePreparationV20, YAWH3WanGuidanceV20 (AGPL-3.0).
    "ComfyUI-WanH3": "https://github.com/boobkake22/ComfyUI-WanH3",
    # WAN 2.2 LONG VIDEO (Long-form 14): KJNodes provides WanImageToVideoSVIPro (Stable Video Infinity continuation), read from the
    # pack's own nodes/nodes.py 2026-12-22.
    "ComfyUI-KJNodes": "https://github.com/kijai/ComfyUI-KJNodes",
    # PSEUDO-HYBRID (Long-form 15, UNTESTED optional refine mode): community node MiniMaxH3RefineFL2VA.
    "ComfyUI-MiniMaxH3-Refine": "https://github.com/JCKPIIIX/ComfyUI-MiniMaxH3-Refine",
    "ComfyUI-Manager": "https://github.com/ltdrdata/ComfyUI-Manager",
    "ComfyUI-Impact-Pack": "https://github.com/ltdrdata/ComfyUI-Impact-Pack",
    "ComfyUI_Comfyroll_CustomNodes": "https://github.com/Suzie1/ComfyUI_Comfyroll_CustomNodes",
    "ComfyUI-WasNodeSuite": "https://github.com/WASasquatch/was-node-suite-comfyui",
    "ComfyUI_UltimateSDUpscale": "https://github.com/ssitu/ComfyUI_UltimateSDUpscale",
    "ComfyUI_essentials": "https://github.com/cubiq/ComfyUI_essentials",
    "ComfyUI-Advanced-ControlNet": "https://github.com/Kosinkadink/ComfyUI-Advanced-ControlNet",
    "ComfyUI-AnimateDiff-Evolved": "https://github.com/Kosinkadink/ComfyUI-AnimateDiff-Evolved",
    # FACE SWAP (Stage 2, verified live 2026-10-02 — GitHub API HTTP 200):
    # ReActor's main node class_type is ReActorFaceSwap (read from the pack's
    # own nodes.py NODE_CLASS_MAPPINGS).
    "ComfyUI-ReActor": "https://github.com/Gourieff/ComfyUI-ReActor",
    # CONTROLNET PREPROCESSOR + KREA-2 CONTROL (Stage 4, verified live
    # 2026-10-02): comfyui_controlnet_aux provides DWPreprocessor (the pose
    # skeleton extractor the Krea-2 pose ControlNet LoRA needs);
    # comfyui-krea2-ostris-edit provides TextEncodeKrea2OstrisEdit +
    # Krea2OstrisEditModelPatch (the conditioning nodes the pose ControlNet's
    # own ComfyUI workflow uses).
    "comfyui_controlnet_aux": "https://github.com/Fannovel16/comfyui_controlnet_aux",
    "comfyui-krea2-ostris-edit": "https://github.com/ostris/comfyui-krea2-ostris-edit",
}


def _registry_path() -> Path:
    """Locate the LIVE registry in the ONE data store (user mandate 2026-09-25).

    Frozen: next to the exe (seeded from the bundled template when missing).
    Source: the project's dist/ folder — the SAME store the exe uses.
    """
    from backend.data_paths import data_file
    live = data_file(REGISTRY_FILENAME)
    if live.exists():
        return live
    bundled = Path(getattr(sys, "_MEIPASS", "")) / "backend" / REGISTRY_FILENAME
    if not bundled.exists():
        # Source mode: the template is the backend/ source file itself.
        bundled = Path(__file__).resolve().parent / REGISTRY_FILENAME
    try:
        if bundled.exists():
            shutil.copyfile(bundled, live)
            logger.info("[NodeReg] Seeded the editable registry at %s from the bundled template.", live)
            return live
    except Exception as exc:
        logger.error("[NodeReg] Could NOT seed the registry at %s from %s (%s) — starting with the built-in seed.", live, bundled, exc)
        return live
    logger.warning("[NodeReg] No registry template found bundled or at %s — using the built-in seed.", live)
    return live


def load_registry() -> dict[str, str]:
    """Read the registry; return the built-in seed if missing/corrupt."""
    path = _registry_path()
    if not path.exists():
        return dict(SEED_REGISTRY)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return dict(SEED_REGISTRY)
        merged = dict(SEED_REGISTRY)
        merged.update({str(k): str(v) for k, v in data.items() if v})
        return merged
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("[Registry] Could not read %s (%s) — using the built-in seed.", path, exc)
        return dict(SEED_REGISTRY)


def save_registry(registry: dict[str, str]) -> None:
    """Write the registry to disk (temp file, then rename)."""
    path = _registry_path()
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(registry, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
        logger.info("[NodeRegistry] Saved registry: %d pack(s) -> %s", len(registry), path)
    except OSError as exc:
        logger.error("[NodeRegistry] Could not write %s: %s", path, exc)


# ComfyUI Manager's canonical pack-name -> repo map (VERIFIED live 2026-08-27).
# This is the same registry ComfyUI-Manager uses to install custom nodes. It is
# a JSON object: {"custom_nodes": [ {id, title, reference, files, ...}, ... ]}.
# We use it to AUTO-RESOLVE a recipe's pack name to a git URL so the user never
# has to hunt for a URL manually (user request 2026-08-27).
MANAGER_REGISTRY_URL = "https://raw.githubusercontent.com/ltdrdata/ComfyUI-Manager/main/custom-node-list.json"

# In-memory cache of the fetched Manager registry (id -> git URL), so we only
# download it once per app run.
_manager_cache: dict[str, str] | None = None
# One download at a time; after a failed one, wait this long before trying again.
_manager_lock = threading.Lock()
_manager_failed_at: float | None = None
_MANAGER_RETRY_S = 300.0

# In-memory cache of the Manager registry's CLASS-TYPE -> git URL reverse index,
# built from each entry's `nodename_pattern` (a regex that matches the node
# class_types the pack provides, e.g. '^JW' matches 'JWFloatDiv'). VERIFIED live
# 2026-08-27: the registry has NO per-entry 'nodes' list, but 39 entries carry a
# `nodename_pattern` that reverse-maps a class_type to its pack. This lets us
# auto-install a pack for a node the recipe's graph uses even when the recipe's
# `custom_nodes` list is incomplete (seen live: 'JWFloatDiv' was missing).
_class_cache: list[tuple[Any, str]] | None = None

# ComfyUI's CORE (built-in) node class_types. These ship with ComfyUI itself
# and are NEVER provided by a custom-node pack, so they must not be resolved
# against the Manager registry nor reported as "missing". The caller passes the
# graph's full class_type set; we skip these so only genuinely-custom nodes are
# resolved (fix 2026-08-27, seen live: 'KSampler' etc. were being reported as
# missing because no pack's nodename_pattern matched them).
BUILTIN_CLASS_TYPES: set[str] = {
    "CheckpointLoaderSimple",
    "CLIPLoader",
    "CLIPTextEncode",
    "CLIPTextEncodeSDXL",
    "CLIPSetLastLayer",
    "CLIPVisionLoader",
    "CLIPVisionEncode",
    "ConditioningZeroOut",
    "ControlNetLoader",
    "ControlNetApply",
    "ControlNetApplyAdvanced",
    "DualCLIPLoader",
    "EmptyLatentImage",
    "EmptySD3LatentImage",
    "FlipImage",
    "ImageCrop",
    "ImageScale",
    "ImageScaleBy",
    "ImageUpscaleWithModel",
    "ImageInvert",
    "ImagePadForOutpaint",
    "ImageResize",
    "ImageRotate",
    "ImageSave",
    "KSampler",
    "KSamplerAdvanced",
    "KSamplerSelect",
    "LatentFromBatch",
    "LatentUpscale",
    "LatentUpscaleBy",
    "LatentComposite",
    "LatentBlend",
    "LatentCrop",
    "LatentRotate",
    "LatentFlip",
    "LatentScale",
    "LatentBatch",
    "LatentBatchSeedBehavior",
    "LatentRepeat",
    "LatentSubtract",
    "LatentAdd",
    "LatentMultiply",
    "LatentInterpolate",
    "LoraLoader",
    "LoraLoaderModelOnly",
    "LoadImage",
    "LoadLatent",
    "MaskComposite",
    "MaskCrop",
    "MaskBlur",
    "MaskInvert",
    "MaskToImage",
    "ModelMergeSimple",
    "ModelMergeSD1",
    "ModelMergeSD2",
    "ModelMergeSDXL",
    "ModelSamplingDiscrete",
    "ModelSamplingAuraFlow",
    "ModelSamplingSD3",
    "ModelSamplingStableCascade",
    "PreviewImage",
    "Reroute",
    "SaveImage",
    "SaveLatent",
    "SaveAnimatedWEBP",
    "SaveVideo",
    "SetLatentNoiseMask",
    "StableCascade_EmptyLatentImage",
    "StableCascade_StageB_Conditioning",
    "StableCascade_StageC_VAEEncode",
    "StableCascade_StageB_VAEEncode",
    "StableCascade_StageC_VAEDecode",
    "StableCascade_StageB_VAEDecode",
    "VAEDecode",
    "VAEEncode",
    "VAELoader",
    "VAEEncodeForInpaint",
    "VAEDecodeTiled",
    "VAEEncodeTiled",
    "UnCLIPCheckpointLoader",
    "UNETLoader",
    "UpscaleModelLoader",
    # VIDEO CORE NODES (2026-11-27, verified against ComfyUI master's own
    # comfy_extras/nodes_minimax_h3.py, nodes_wan.py and
    # nodes_frame_interpolation.py). These ship WITH ComfyUI, so the graph
    # pre-flight must not report them as missing custom nodes. Pack-provided
    # nodes (VHS_*, DaSiWa_*, MiniMaxH3Director, ...) are deliberately NOT here:
    # VHS_* resolves locally in _match_class, and the rest resolve through
    # ComfyUI-Manager's registry — a genuinely missing pack must still be named.
    "MiniMaxH3ImageToVideo",
    "MiniMaxH3ReferenceToVideo",
    "MiniMaxH3AddGuide",
    "MiniMaxH3SigmaShift",
    "MiniMaxH3ImageConditioning",
    "VAEDecodeAudio",
    "CreateVideo",
    "SaveVideo",
    "WanImageToVideo",
    "Wan22ImageToVideoLatent",
    "WanVaceToVideo",
    "WanAnimateToVideo",
    "WanAnimate2ToVideo",
    "WanFirstLastFrameToVideo",
    "TrimVideoLatent",
    "FrameInterpolationModelLoader",
    "FrameInterpolate",
}


def _normal(s: str) -> str:
    """Normalize a pack name for fuzzy matching: lowercase, strip - _ and space."""
    return (s or "").lower().replace("-", "").replace("_", "").replace(" ", "")


def _fetch_manager_registry() -> dict[str, str]:
    """Download the ComfyUI Manager registry and index it by normalized name.

    Returns {normalized_name: git_url}. On any failure returns {} so the caller
    falls back to the local registry (never crashes the app on a network error);
    the download is tried again on the first call 5 minutes later. The download
    blocks: async callers await warm_registry() first.
    """
    if _manager_cache is not None:
        return _manager_cache
    if _manager_failed_recently():
        return {}
    with _manager_lock:
        if _manager_cache is not None:
            return _manager_cache
        if _manager_failed_recently():
            return {}
        return _download_manager_registry()


def _manager_failed_recently() -> bool:
    failed = _manager_failed_at
    return failed is not None and time.monotonic() - failed < _MANAGER_RETRY_S


async def warm_registry() -> None:
    """Load the registry on a worker thread, so the lookups that follow do not block the server."""
    if _manager_cache is None:
        await asyncio.to_thread(_fetch_manager_registry)


def _download_manager_registry() -> dict[str, str]:
    """One download attempt; only _fetch_manager_registry calls this, holding the lock."""
    global _manager_cache, _class_cache, _manager_failed_at
    try:
        import httpx
        resp = httpx.get(MANAGER_REGISTRY_URL, timeout=20.0)
        if resp.status_code != 200:
            logger.warning("[NodeRegistry] ComfyUI Manager registry returned HTTP %d (expected 200) — skipping auto-resolve; will try again in %.0f minutes.", resp.status_code, _MANAGER_RETRY_S / 60)
            _manager_failed_at = time.monotonic()
            return {}
        data = resp.json()
        nodes = data.get("custom_nodes") or []
        index: dict[str, str] = {}
        class_cache: list[tuple[Any, str]] = []
        for node in nodes:
            if not isinstance(node, dict):
                continue
            url = node.get("reference") or (node.get("files") or [None])[0]
            if not url:
                continue
            # Index by every alias so a recipe's pack name (which may differ
            # from the registry id, e.g. 'comfyui-kjnodes' vs id 'kjnodes')
            # still resolves. VERIFIED live: fuzzy match resolves all recipe packs.
            for key in (node.get("id"), node.get("title"), url):
                if key:
                    index.setdefault(_normal(key), url)
            # CLASS-TYPE reverse index (fix 2026-08-27, seen live): the recipe's
            # `custom_nodes` list can be INCOMPLETE — a node like 'JWFloatDiv'
            # may not carry a cnr_id/aux_id, so its pack is never recorded. The
            # Manager registry's `nodename_pattern` (a regex matching the node
            # class_types the pack provides, e.g. '^JW') lets us reverse-map a
            # class_type to its pack's git URL. VERIFIED live: 'JWFloatDiv' ->
            # jameswalker-nodes -> github.com/jamesWalker55/comfyui-various.
            pat = node.get("nodename_pattern")
            if pat:
                patterns = pat if isinstance(pat, list) else [pat]
                for p in patterns:
                    if p:
                        class_cache.append((p, url))
        _class_cache = class_cache
        _manager_cache = index
        _manager_failed_at = None
        logger.info("[NodeRegistry] Loaded ComfyUI Manager registry: %d custom node(s) indexed for auto-resolve (%d class-type pattern(s)).", len(nodes), len(class_cache))
    except Exception as exc:
        # Log the REAL exception (the old code swallowed a NameError here that
        # silently emptied the class-type reverse index — fix 2026-08-27).
        logger.warning("[NodeRegistry] Could not fetch ComfyUI Manager registry (%s: %s) — using the local registry only; will try again in %.0f minutes.", type(exc).__name__, exc, _MANAGER_RETRY_S / 60)
        _manager_failed_at = time.monotonic()
        return {}
    return _manager_cache


def _manager_lookup(manager: dict[str, str], name: str) -> str:
    """Fuzzy-lookup a pack name in the Manager index.

    The recipe's pack name often differs from the registry id (e.g. recipe says
    'comfyui-kjnodes' but the registry id is 'kjnodes'). We normalize both and
    match if the pack name is a substring of a key OR a key is a substring of
    the pack name (VERIFIED live 2026-08-27: this resolves all recipe packs).

    Ambiguity guard (seen live 2026-08-27): 'comfyui-kjnodes' matches BOTH
    'kjnodes' (kijai's KJNodes, which provides Patch Sage Attention KJ) and
    'jnodes' (JaredTherriault's JNodes). Prefer the LONGEST matching key — the
    most specific id — so 'kjnodes' (7 chars) beats 'jnodes' (6 chars) and we
    never install the wrong repo.
    """
    target = _normal(name)
    if not target:
        return ""
    # Exact normalized match first.
    if target in manager:
        return manager[target]
    # Substring match: prefer the LONGEST matching key (most specific id).
    best = ""
    best_len = -1
    for key, url in manager.items():
        if not key:
            continue
        if target in key or key in target:
            if len(key) > best_len:
                best, best_len = url, len(key)
    return best


def _pack_name_from_url(url: str) -> str:
    """Derive a registry pack name from a git URL (the repo name).

    e.g. 'https://github.com/jamesWalker55/comfyui-various' -> 'comfyui-various'.
    Used to persist auto-resolved class→URL mappings into the editable registry
    so they survive restarts (user request 2026-08-27).
    """
    name = (url or "").rstrip("/").rsplit("/", 1)[-1].removesuffix(".git")
    return name or ""


def _persist_class_resolutions(class_map: dict[str, str]) -> None:
    """Save auto-resolved class→URL mappings into the editable registry.

    The registry is keyed by PACK NAME, so we derive a pack name from each URL's
    repo name and store it if not already present. This makes auto-resolution
    PERMANENT (user request 2026-08-27): a pack resolved once is remembered, so
    the next run doesn't need the live Manager registry to re-resolve it.
    """
    if not class_map:
        return
    registry = load_registry()
    changed = False
    for url in dict.fromkeys(class_map.values()):
        if not url:
            continue
        name = _pack_name_from_url(url)
        if name and name not in registry:
            registry[name] = url
            changed = True
            logger.info("[NodeRegistry] Persisted auto-resolved pack '%s' -> %s (so it is remembered next run).", name, url)
    if changed:
        save_registry(registry)


def resolve_class_nodes(class_types: list[str]) -> dict[str, Any]:
    """Resolve a list of ComfyUI node CLASS_TYPES to the git URLs of the packs
    that provide them.

    Returns {"urls": [...], "missing": [class_types with no resolvable pack]}.

    This is the fix for the 'JWFloatDiv' failure (seen live 2026-08-27): a
    recipe's stored graph can use a node whose pack was never recorded in the
    recipe's `custom_nodes` list (the node carried no cnr_id/aux_id at import
    time). We reverse-map each class_type through the ComfyUI Manager registry's
    `nodename_pattern` (a regex matching the node class_types a pack provides,
    e.g. '^JW' matches 'JWFloatDiv') to find the pack's git URL, so the pod
    bootstrap installs it automatically.

    Only class_types that are NOT built-in ComfyUI nodes are resolved — the
    caller should pass the graph's full class_type set and we skip the core
    ones (CheckpointLoaderSimple, CLIPTextEncode, KSampler, VAEDecode, etc.).
    """
    manager = _fetch_manager_registry()
    class_cache = _class_cache or []
    urls: list[str] = []
    missing: list[str] = []
    skipped: list[str] = []
    resolved_map: dict[str, str] = {}
    for cls in class_types or []:
        cls = str(cls).strip()
        if not cls:
            continue
        # Skip ComfyUI's CORE nodes — they ship with ComfyUI and are never
        # provided by a custom-node pack, so they must not be resolved nor
        # reported as missing (fix 2026-08-27, seen live: 'KSampler' etc. were
        # being reported as missing because no pack's nodename_pattern matched).
        if cls in BUILTIN_CLASS_TYPES:
            skipped.append(cls)
            continue
        url = _match_class(class_cache, cls)
        if url:
            urls.append(url)
            resolved_map[cls] = url
        else:
            missing.append(cls)
    # Log only when the set changes (repeated tracking calls used to spam this twice a second).
    if skipped and _LAST_LOGGED_CLASS_SETS.get("skipped") != tuple(skipped):
        _LAST_LOGGED_CLASS_SETS["skipped"] = tuple(skipped)
        logger.info("[NodeRegistry] Skipped %d built-in ComfyUI class type(s) (not custom nodes): %s", len(skipped), skipped)
    if missing and _LAST_LOGGED_CLASS_SETS.get("missing") != tuple(missing):
        _LAST_LOGGED_CLASS_SETS["missing"] = tuple(missing)
        logger.info("[NodeRegistry] %d class type(s) could not be mapped to a pack (not in ComfyUI Manager's nodename_pattern): %s", len(missing), missing)
    # Persist the resolved class→URL mappings so they survive restarts (user
    # request 2026-08-27) — a pack resolved once is remembered next run.
    _persist_class_resolutions(resolved_map)
    return {"urls": urls, "missing": missing}


def resolve_class_node_map(class_types: list[str]) -> dict[str, str]:
    """Resolve class_types to the git URL of the pack that provides each one.

    Returns {class_type: git_url} for every class_type that maps to a pack
    (built-in ComfyUI nodes and unresolvable ones are simply absent). This is
    the reliable per-class lookup used by the generate-time pre-flight so it can
    name the EXACT pack to install for each missing node (fix 2026-08-27).
    """
    manager = _fetch_manager_registry()
    class_cache = _class_cache or []
    result: dict[str, str] = {}
    for cls in class_types or []:
        cls = str(cls).strip()
        if not cls or cls in BUILTIN_CLASS_TYPES:
            continue
        url = _match_class(class_cache, cls)
        if url:
            result[cls] = url
    # Persist the resolved class→URL mappings so they survive restarts (user
    # request 2026-08-27) — a pack resolved once is remembered next run.
    _persist_class_resolutions(result)
    return result


def _match_class(class_cache: list[tuple[Any, str]], cls: str) -> str:
    """Match a class_type against the Manager registry's nodename_pattern list.

    Returns the git URL of the pack whose pattern matches, or '' if none. A
    pattern is a regex (e.g. '^JW'); we try it as a regex first, then fall back
    to a literal substring match for patterns that are not valid regexes.
    """
    import re
    # LOCAL VERIFIED FALLBACK (2026-11-23, video generation): the Manager
    # registry fetch can fail or lag behind a pack, and a video job then fails
    # with "no known pack" while the pack IS known locally. These class→URL
    # mappings are verified facts in this repo (the pack's own node file and
    # the registry seed agree). They are tried FIRST so a missing video node
    # always resolves to its pack, even offline:
    #   - VideoHelperSuite's nodes all carry the VHS_ prefix (verified in the
    #     pack's own nodes.py, 2026-11-23; VHS_VideoCombine is the MP4 writer
    #     every text-to-video workflow ends in).
    local_verified = [
        ("^VHS_", "https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite"),
        ("^AILab_FlashVSR", "https://github.com/1038lab/ComfyUI-FlashVSR"),
        ("^SeedVR2", "https://github.com/numz/ComfyUI-SeedVR2_VideoUpscaler"),
        ("^YAW(WanReferencePreparation|H3WanGuidance)V20$", "https://github.com/boobkake22/ComfyUI-WanH3"),
        ("^WanImageToVideoSVIPro$", "https://github.com/kijai/ComfyUI-KJNodes"),
        ("^MiniMaxH3RefineFL2VA$", "https://github.com/JCKPIIIX/ComfyUI-MiniMaxH3-Refine"),
    ]
    for pat, url in local_verified:
        try:
            if re.search(pat, cls):
                return url
        except re.error:
            if pat in cls:
                return url
    for pat, url in class_cache:
        try:
            if re.search(str(pat), cls):
                return url
        except re.error:
            if str(pat) in cls:
                return url
    return ""


def search_node_pack(node_name: str) -> str:
    """Search the ComfyUI Manager registry for the pack that provides a node.

    Returns a plain-text summary of candidate packs (id, title, git URL) whose
    title/id/nodename_pattern match the given node name. This is far more
    reliable than a generic web search for the "which pack provides node X"
    question, because it queries the authoritative ComfyUI Manager registry the
    app already downloads. Returns a message when nothing matches.
    """
    import re
    node_name = str(node_name or "").strip()
    if not node_name:
        return "No node name was provided to search for."
    # CORE NODES (fix 2026-11-27, seen live 16:14): a class that ships WITH
    # ComfyUI needs no custom-node pack — say so instead of "no pack found"
    # (the agent correctly noticed FrameInterpolate/VHS_ were reported missing).
    if node_name in BUILTIN_CLASS_TYPES:
        return (
            f"'{node_name}' is a BUILT-IN ComfyUI node — it needs no custom-node pack. "
            "If a pod lacks it, that pod's ComfyUI is too old and must be updated."
        )
    # LOCAL VERIFIED PACKS (fix 2026-11-27): resolve through the same local
    # class->URL map the pre-flight uses, so a known pack (VHS_* ->
    # ComfyUI-VideoHelperSuite) is named even when the Manager registry's
    # title/pattern match misses it.
    try:
        _local_url = _match_class([], node_name)
    except Exception:
        _local_url = ""
    if _local_url:
        return f"'{node_name}' is provided by the pack at {_local_url} (resolved from the app's local verified mapping)."
    try:
        import httpx
        resp = httpx.get(MANAGER_REGISTRY_URL, timeout=20.0)
        if resp.status_code != 200:
            return f"Could not fetch the ComfyUI Manager registry (HTTP {resp.status_code})."
        nodes = resp.json().get("custom_nodes") or []
    except Exception as exc:
        return f"Could not fetch the ComfyUI Manager registry: {exc}"
    needle = node_name.lower()
    matches: list[dict[str, str]] = []
    for n in nodes:
        if not isinstance(n, dict):
            continue
        title = str(n.get("title") or "")
        nid = str(n.get("id") or "")
        url = str(n.get("reference") or "")
        pats = n.get("nodename_pattern") or []
        if isinstance(pats, str):
            pats = [pats]
        pat_text = " ".join(str(p) for p in pats)
        hay = f"{title} {nid} {pat_text}".lower()
        if needle in hay:
            matches.append({"id": nid or title, "title": title, "url": url})
    if not matches:
        return f"No pack in the ComfyUI Manager registry matches node '{node_name}'. It may be a custom/obscure node not in the registry."
    lines = [f"Packs in the ComfyUI Manager registry matching '{node_name}':"]
    for m in matches[:8]:
        lines.append(f"  - {m['title']} (id: {m['id']}) -> {m['url'] or 'no URL'}")
    logger.info("[NodeRegistry] search_node_pack('%s') -> %d match(es).", node_name, len(matches))
    return "\n".join(lines)


def resolve_custom_nodes(pack_names: list[str]) -> dict[str, Any]:
    """Resolve a list of pack names to git URLs.

    Returns {"urls": [...], "missing": [pack names with no URL]}.
    Resolution order:
      1. The local editable registry (custom_node_registry.json) — user's own
         entries always win.
      2. The ComfyUI Manager registry (auto-resolved, fuzzy-matched) — so a
         recipe's pack name resolves automatically without manual entry.
    Unknown packs are reported in `missing` so the UI can still ask the user.
    """
    registry = load_registry()
    manager = _fetch_manager_registry()
    urls: list[str] = []
    missing: list[str] = []
    for name in pack_names or []:
        name = str(name).strip()
        if not name:
            continue
        url = registry.get(name) or _manager_lookup(manager, name)
        if url:
            urls.append(url)
        else:
            missing.append(name)
    if missing:
        logger.info("[NodeRegistry] %d pack(s) could not be resolved (not in local registry or ComfyUI Manager): %s", len(missing), missing)
    return {"urls": urls, "missing": missing}


def add_registry_entry(pack_name: str, git_url: str) -> dict[str, Any]:
    """Add or update one pack->URL mapping (user-provided, never invented)."""
    pack_name = str(pack_name or "").strip()
    git_url = str(git_url or "").strip()
    if not pack_name or not git_url:
        return {"ok": False, "error": "Both a pack name and a git URL are required."}
    registry = load_registry()
    registry[pack_name] = git_url
    save_registry(registry)
    logger.info("[NodeRegistry] Registered pack '%s' -> %s", pack_name, git_url)
    return {"ok": True, "pack": pack_name, "url": git_url}


# The built-in seed used when the live registry file is missing/corrupt.
SEED_REGISTRY = DEFAULT_REGISTRY
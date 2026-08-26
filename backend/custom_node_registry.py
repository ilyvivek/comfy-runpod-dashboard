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

import json
import logging
import shutil
import sys
from pathlib import Path
from typing import Any

logger = logging.getLogger("NodeReg")

REGISTRY_FILENAME = "custom_node_registry.json"

# Well-known ComfyUI custom-node repos (publicly documented, verified URLs).
# Seeded into the live registry on first run. The user can add more.
DEFAULT_REGISTRY: dict[str, str] = {
    "rgthree-comfy": "https://github.com/rgthree/rgthree-comfy",
    "ComfyUI-VideoHelperSuite": "https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite",
    "ComfyUI-Manager": "https://github.com/ltdrdata/ComfyUI-Manager",
    "ComfyUI-Impact-Pack": "https://github.com/ltdrdata/ComfyUI-Impact-Pack",
    "ComfyUI_Comfyroll_CustomNodes": "https://github.com/Suzie1/ComfyUI_Comfyroll_CustomNodes",
    "ComfyUI-WasNodeSuite": "https://github.com/WASasquatch/was-node-suite-comfyui",
    "ComfyUI_UltimateSDUpscale": "https://github.com/ssitu/ComfyUI_UltimateSDUpscale",
    "ComfyUI_essentials": "https://github.com/cubiq/ComfyUI_essentials",
    "ComfyUI-Advanced-ControlNet": "https://github.com/Kosinkadink/ComfyUI-Advanced-ControlNet",
    "ComfyUI-AnimateDiff-Evolved": "https://github.com/Kosinkadink/ComfyUI-AnimateDiff-Evolved",
}


def _registry_path() -> Path:
    """Locate the LIVE registry next to the exe (frozen) or the backend dir."""
    if getattr(sys, "frozen", False):
        live = Path(sys.executable).resolve().parent / REGISTRY_FILENAME
        if live.exists():
            return live
        bundled = Path(getattr(sys, "_MEIPASS", "")) / "backend" / REGISTRY_FILENAME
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
    return Path(__file__).resolve().parent / REGISTRY_FILENAME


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


def resolve_custom_nodes(pack_names: list[str]) -> dict[str, Any]:
    """Resolve a list of pack names to git URLs.

    Returns {"urls": [...], "missing": [pack names with no URL]}.
    Unknown packs are NOT invented — they are returned in `missing` so the UI
    can ask the user for the URL.
    """
    registry = load_registry()
    urls: list[str] = []
    missing: list[str] = []
    for name in pack_names or []:
        name = str(name).strip()
        if not name:
            continue
        url = registry.get(name)
        if url:
            urls.append(url)
        else:
            missing.append(name)
    if missing:
        logger.info("[NodeRegistry] %d pack(s) have no git URL in the registry (expected them all to be known): %s", len(missing), missing)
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
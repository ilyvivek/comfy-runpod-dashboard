"""Reference images — the local store for pictures the user feeds the generator.

USER REQUEST (2026-10-02, Mods_to_make.md line 3): the user wants to feed
pictures into the generator and have it copy aspects of them (a face, a body,
body parts). This module is the LOCAL store for those pictures: they are saved
next to the exe (in the ONE data store) so they persist across sessions and can
be reused, and they are uploaded to the pod's ComfyUI input folder at generation
time (see ComfyClient.upload_image).

All log messages are prefixed [ReferenceImages] and written in plain English.
"""
from __future__ import annotations

import logging
import re
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("ReferenceImages")

REFERENCE_IMAGES_DIRNAME = "reference_images"

# Only real image files may be stored (the pod's LoadImage reads these).
_ALLOWED_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")

_SAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _dir() -> Path:
    """The reference-images folder inside the ONE data store."""
    from backend.data_paths import data_dir
    d = data_dir() / REFERENCE_IMAGES_DIRNAME
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.warning("[ReferenceImages] Could not create the reference-images folder %s: %s", d, exc)
    return d


def _safe_name(original_name: str) -> str:
    """A filesystem-safe version of the original name (never a path)."""
    base = Path(str(original_name or "image")).name
    base = _SAFE_RE.sub("_", base).strip("._") or "image"
    return base[:120]


def save_reference_image(raw: bytes, original_name: str) -> str:
    """Save an uploaded reference picture; return its stored filename ('' on failure).

    The file is stored as <timestamp>_<safe-original> so same-day uploads can
    never collide. Only real image extensions are accepted.
    """
    if not raw:
        logger.warning("[ReferenceImages] Refused to save an EMPTY reference image (0 bytes).")
        return ""
    safe = _safe_name(original_name)
    ext = Path(safe).suffix.lower()
    if ext not in _ALLOWED_EXTENSIONS:
        logger.warning(
            "[ReferenceImages] Refused reference image '%s' — extension '%s' is not an allowed image type %s.",
            safe, ext or "(none)", _ALLOWED_EXTENSIONS,
        )
        return ""
    stored = f"{int(time.time())}_{safe}"
    path = _dir() / stored
    try:
        path.write_bytes(raw)
    except OSError as exc:
        logger.error("[ReferenceImages] Could not write reference image %s: %s", path, exc)
        return ""
    logger.info("[ReferenceImages] Saved reference image '%s' (%d bytes) as '%s'.", original_name, len(raw), stored)
    return stored


def list_reference_images() -> list[dict[str, Any]]:
    """Every stored reference image (newest first)."""
    d = _dir()
    items: list[dict[str, Any]] = []
    try:
        for p in d.iterdir():
            if p.is_file() and p.suffix.lower() in _ALLOWED_EXTENSIONS:
                try:
                    st = p.stat()
                except OSError:
                    continue
                items.append({"filename": p.name, "size": st.st_size, "added_ts": st.st_mtime})
    except OSError as exc:
        logger.warning("[ReferenceImages] Could not list %s: %s", d, exc)
    items.sort(key=lambda x: x.get("added_ts") or 0, reverse=True)
    return items


def reference_image_path(filename: str) -> Path | None:
    """Path to one stored reference image (path-safe; None if missing/unsafe)."""
    name = Path(str(filename or "")).name
    if not name or name != str(filename or ""):
        return None
    p = _dir() / name
    if p.is_file() and p.suffix.lower() in _ALLOWED_EXTENSIONS:
        return p
    return None


def delete_reference_image(filename: str) -> bool:
    """Delete one stored reference image. Returns True when removed."""
    p = reference_image_path(filename)
    if not p:
        logger.warning("[ReferenceImages] Delete requested for '%s' but it is not a stored reference image.", filename)
        return False
    try:
        p.unlink()
        logger.info("[ReferenceImages] Deleted reference image '%s'.", filename)
        return True
    except OSError as exc:
        logger.error("[ReferenceImages] Could not delete %s: %s", p, exc)
        return False

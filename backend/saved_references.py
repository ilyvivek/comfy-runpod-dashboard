"""Saved references — the curated library of NAMED references the user reuses.

USER DECISION (2026-11-25): the user attaches pictures to the chat (a pose, a
style, a person, a location, a clip). Some of those are worth keeping forever:
the user SAVES one as a NAMED reference with a CATEGORY (what it is for) and a
short DESCRIPTION (which part of the picture is the reference). Saved references
appear under "Saved references" in the + attachment menu and can be attached to
any chat turn exactly like a freshly picked picture.

This store is deliberately SEPARATE from the transient reference-image picker
store (`backend/reference_images.py`) so the curated library never mixes with
throwaway uploads. Files live in `saved_references/` inside the ONE data store;
the metadata lives in `saved_references.json` beside them.

There is NO cap on how many references the user keeps (user decision 2026-11-25).

All log messages are prefixed [SavedRefs] and written in plain English.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any

logger = logging.getLogger("SavedRefs")

SAVED_REFS_DIRNAME = "saved_references"
SAVED_REFS_INDEX = "saved_references.json"

# Real image AND video files may be saved (some references are clips: motion,
# camera move, continue-a-video, first/last frame).
_IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
_VIDEO_EXTENSIONS = (".mp4", ".webm", ".mov", ".mkv")
_ALLOWED_EXTENSIONS = _IMAGE_EXTENSIONS + _VIDEO_EXTENSIONS

_SAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")

_IO_LOCK = threading.Lock()

# THE ONE CANONICAL CATEGORY LIST (user mandate 2026-11-25). The + menu's
# "Saved references" submenu, the save-reference form's dropdown, and the AI
# agent's use menu all read THIS list, so a saved reference can never land in a
# category the agent does not look at.
CATEGORIES: tuple[str, ...] = (
    "People",
    "Face",
    "Pose",
    "Style",
    "Colour / grade",
    "Animate an image",
    "First + last frame",
    "Continue / extend video",
    "Motion reference",
    "Camera move",
    "Face swap in video",
    "Style transfer in video",
)

_IMAGE_CATEGORIES = frozenset(CATEGORIES) - frozenset(
    {"Continue / extend video", "Motion reference", "Camera move", "Face swap in video"}
)


# ------------------------------------------------------------------ paths


def _dir() -> Path:
    """The saved-references folder inside the ONE data store."""
    from backend.data_paths import data_dir

    d = data_dir() / SAVED_REFS_DIRNAME
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.warning("[SavedRefs] Could not create the saved-references folder %s: %s", d, exc)
    return d


def _index_path() -> Path:
    from backend.data_paths import data_dir

    return data_dir() / SAVED_REFS_INDEX


def _safe_name(original_name: str) -> str:
    base = Path(str(original_name or "reference")).name
    base = _SAFE_RE.sub("_", base).strip("._") or "reference"
    return base[:120]


def _read_index() -> list[dict[str, Any]]:
    path = _index_path()
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        logger.warning("[SavedRefs] Could not read the index %s: %s", path, exc)
        return []
    items = data.get("references") if isinstance(data, dict) else data
    return [dict(x) for x in items] if isinstance(items, list) else []


def _write_index(items: list[dict[str, Any]]) -> bool:
    path = _index_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps({"references": items}, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        logger.error("[SavedRefs] Could not write the index %s: %s", path, exc)
        return False
    return True


def saved_reference_path(filename: str) -> Path | None:
    """Path to one stored saved-reference file (path-safe; None if missing)."""
    name = Path(str(filename or "")).name
    if not name or name != str(filename or ""):
        return None
    p = _dir() / name
    if p.is_file() and p.suffix.lower() in _ALLOWED_EXTENSIONS:
        return p
    return None


# ------------------------------------------------------------------ read


def list_saved_references() -> dict[str, Any]:
    """Every saved reference (newest first) plus the categories that have some."""
    items = _read_index()
    items.sort(key=lambda x: float(x.get("created_at") or 0), reverse=True)
    # Keep EVERY saved reference visible: a category that is no longer offered is
    # still listed (so an older reference is never hidden).
    present: list[str] = []
    for x in items:
        c = str(x.get("category") or "")
        if c and c not in present:
            present.append(c)
    used = [c for c in CATEGORIES if c in present] + [c for c in present if c not in CATEGORIES]
    return {"references": items, "categories": list(CATEGORIES), "used_categories": used}


# ------------------------------------------------------------------ write


def _kind_for(ext: str) -> str:
    return "video" if ext in _VIDEO_EXTENSIONS else "image"


def save_saved_reference(
    files: list[tuple[bytes, str]],
    title: str,
    description: str,
    category: str,
) -> dict[str, Any]:
    """Save ONE reference made of one OR MORE files + its metadata.

    USER DECISION (2026-11-25): a reference may hold SEVERAL pictures (e.g.
    several photos of one person) so the generator gets more angles to build an
    accurate representation. `files` is a list of (raw bytes, original name).
    Returns {ok, reference}.
    """
    pairs = [(raw, name) for raw, name in (files or []) if raw]
    if not pairs:
        return {"ok": False, "reason": "no file was given"}
    cat = str(category or "").strip()
    if cat not in CATEGORIES:
        return {"ok": False, "reason": f"'{cat}' is not one of the reference categories"}
    stored_names: list[str] = []
    stored_paths: list[Path] = []
    kind = "image"
    for raw, original_name in pairs:
        safe = _safe_name(original_name)
        ext = Path(safe).suffix.lower()
        if ext not in _ALLOWED_EXTENSIONS:
            _cleanup(stored_paths)
            return {"ok": False, "reason": f"'{ext or '(none)'}' is not a supported image or video type"}
        kind = _kind_for(ext)
        stored = f"{int(time.time())}_{uuid.uuid4().hex[:6]}_{safe}"
        path = _dir() / stored
        try:
            path.write_bytes(raw)
        except OSError as exc:
            _cleanup(stored_paths)
            logger.error("[SavedRefs] Could not write %s: %s", path, exc)
            return {"ok": False, "reason": str(exc)[:200]}
        stored_names.append(stored)
        stored_paths.append(path)
    entry = {
        "id": uuid.uuid4().hex[:12],
        "title": str(title or "").strip() or stored_names[0],
        "description": str(description or "").strip(),
        "category": cat,
        "kind": kind,
        "filename": stored_names[0],
        "filenames": stored_names,
        "created_at": time.time(),
    }
    with _IO_LOCK:
        items = _read_index()
        items.append(entry)
        if not _write_index(items):
            _cleanup(stored_paths)
            return {"ok": False, "reason": "could not update the saved-references index"}
    logger.info(
        "[SavedRefs] Saved reference '%s' (category '%s', %d file(s), %s) as '%s'.",
        entry["title"], cat, len(stored_names), kind, ", ".join(stored_names),
    )
    return {"ok": True, "reference": entry}


def _cleanup(paths: list[Path]) -> None:
    for p in paths:
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass


def delete_saved_reference(ref_id: str) -> bool:
    """Delete one saved reference by id (all its files + index entry)."""
    key = str(ref_id or "").strip()
    if not key:
        return False
    with _IO_LOCK:
        items = _read_index()
        keep: list[dict[str, Any]] = []
        removed: dict[str, Any] | None = None
        for it in items:
            if str(it.get("id")) == key and removed is None:
                removed = it
            else:
                keep.append(it)
        if removed is None:
            return False
        names = removed.get("filenames") or ([removed.get("filename")] if removed.get("filename") else [])
        for n in names:
            p = saved_reference_path(str(n or ""))
            if p:
                try:
                    p.unlink()
                except OSError as exc:
                    logger.warning("[SavedRefs] Could not delete the file %s: %s", p, exc)
        _write_index(keep)
    logger.info("[SavedRefs] Deleted reference '%s'.", removed.get("title"))
    return True

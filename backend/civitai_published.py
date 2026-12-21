"""Civitai published status — tracks which output images have been published to Civitai.

Stores a dict mapping filename -> {"post_url": str, "post_id": str, "published_at": float}
in ONE JSON file next to the exe (data_file("civitai_published.json")).
Indicator-only — never blocks re-publishing.
"""
import json
import logging
import threading
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("civitai_published")

PUBLISHED_FILENAME = "civitai_published.json"
_LOCK = threading.Lock()


def _path() -> Path:
    from backend.data_paths import data_file
    return data_file(PUBLISHED_FILENAME)


def _load_unlocked() -> dict[str, dict[str, Any]]:
    path = _path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("published"), dict):
            data = data["published"]
        if not isinstance(data, dict):
            return {}
        out: dict[str, dict[str, Any]] = {}
        for k, v in data.items():
            name = str(k or "").strip()
            if not name:
                continue
            if isinstance(v, dict):
                out[name] = {
                    "post_url": str(v.get("post_url") or ""),
                    "post_id": str(v.get("post_id") or ""),
                    "published_at": float(v.get("published_at") or 0.0),
                }
            else:
                out[name] = {"post_url": "", "post_id": "", "published_at": 0.0}
        return out
    except (json.JSONDecodeError, OSError, TypeError, ValueError) as exc:
        logger.warning("[CivitaiPublished] Could not read %s (%s) — starting empty.", path, exc)
        return {}


def _save_unlocked(records: dict[str, dict[str, Any]]) -> None:
    path = _path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps({"published": records}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        tmp.replace(path)
    except OSError as exc:
        logger.error("[CivitaiPublished] Could not write %s: %s", path, exc)


def load_published() -> dict[str, dict[str, Any]]:
    """Return a dict mapping filename -> published record."""
    with _LOCK:
        return _load_unlocked()


def mark_published(name: str, post_url: str = "", post_id: str = "") -> dict[str, Any]:
    """Record that `name` was published to Civitai and persist immediately."""
    clean_name = str(name or "").strip()
    if not clean_name:
        return {}
    entry = {
        "post_url": str(post_url or ""),
        "post_id": str(post_id or ""),
        "published_at": time.time(),
    }
    with _LOCK:
        records = _load_unlocked()
        records[clean_name] = entry
        _save_unlocked(records)
    logger.info("[CivitaiPublished] Marked '%s' as published (%s).", clean_name, entry["post_url"] or "no URL")
    return entry


def is_published(name: str) -> bool:
    """Return True if `name` has been published to Civitai."""
    clean_name = str(name or "").strip()
    if not clean_name:
        return False
    with _LOCK:
        return clean_name in _load_unlocked()

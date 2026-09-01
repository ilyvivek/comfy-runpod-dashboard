"""Persistent model blacklist — models the user has flagged as problematic.

USER MANDATE (2026-09-01): the blacklist is ADVISORY, not a restriction.
  - The AI agent NEVER sees blacklisted models in its snapshot (they are
    filtered out of the building blocks / model lists).
  - The user gets a WARNING when adding a blacklisted model, but it is never
    blocked — the user can always use it (one-time override from the stall
    popup does NOT remove the blacklist entry).

Storage: ONE JSON file next to the exe (like recipe_library.json). All log
messages are prefixed [ModelBlacklist] and written in plain English.

Structure:
{
  "blacklisted": {
    "nipples checkup v2.safetensors": {
      "reason": "Download stalled/failed repeatedly",
      "added_ts": 1725112926.0,
      "added_by": "user"
    }
  }
}
"""
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("model_blacklist")

BLACKLIST_FILENAME = "model_blacklist.json"


def _blacklist_path() -> Path:
    """Locate the blacklist file next to the exe (frozen) or in the project root."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / BLACKLIST_FILENAME
    return Path(__file__).resolve().parent.parent / BLACKLIST_FILENAME


def _empty_store() -> dict[str, Any]:
    return {"blacklisted": {}}


def load() -> dict[str, Any]:
    """Read the blacklist file; return an empty store if missing/corrupt."""
    path = _blacklist_path()
    if not path.exists():
        return _empty_store()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return _empty_store()
        base = _empty_store()
        base.update(data)
        base.setdefault("blacklisted", {})
        return base
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("[ModelBlacklist] Could not read %s (%s) — starting empty.", path, exc)
        return _empty_store()


def save(data: dict[str, Any]) -> None:
    """Write the blacklist store to disk (write temp file, then rename)."""
    path = _blacklist_path()
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
        logger.info("[ModelBlacklist] Saved: %d blacklisted model(s) -> %s",
                    len(data.get("blacklisted", {})), path)
    except OSError as exc:
        logger.error("[ModelBlacklist] Could not write %s: %s", path, exc)


def is_blacklisted(filename: str) -> bool:
    """Return True if the model filename is blacklisted."""
    if not filename:
        return False
    return filename in load().get("blacklisted", {})


def add(filename: str, reason: str = "", added_by: str = "user") -> dict[str, Any]:
    """Add a model to the blacklist. Returns the entry (or an error dict)."""
    filename = str(filename or "").strip()
    if not filename:
        return {"ok": False, "error": "No model filename given."}
    data = load()
    data.setdefault("blacklisted", {})
    entry = {
        "reason": str(reason or "").strip() or "Download stalled/failed repeatedly",
        "added_ts": time.time(),
        "added_by": added_by,
    }
    data["blacklisted"][filename] = entry
    save(data)
    logger.info("[ModelBlacklist] Added '%s' (by %s): %s", filename, added_by, entry["reason"])
    return {"ok": True, "filename": filename, "entry": entry}


def remove(filename: str) -> dict[str, Any]:
    """Remove a model from the blacklist. Returns the result."""
    filename = str(filename or "").strip()
    data = load()
    blacklisted = data.get("blacklisted", {})
    if filename not in blacklisted:
        return {"ok": False, "error": f"'{filename}' is not blacklisted."}
    del blacklisted[filename]
    save(data)
    logger.info("[ModelBlacklist] Removed '%s'.", filename)
    return {"ok": True, "filename": filename}


def list_blacklisted() -> dict[str, Any]:
    """Return the full blacklist (for UI management)."""
    return load().get("blacklisted", {})


def blacklisted_filenames() -> set[str]:
    """Return the set of blacklisted filenames (for the AI snapshot filter)."""
    return set(load().get("blacklisted", {}).keys())
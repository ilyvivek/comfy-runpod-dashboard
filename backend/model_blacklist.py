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

# KNOWN-DEAD MODELS (2026-09-20, VERIFIED live): models whose download URL is
# permanently broken (HTTP 404 "Resource not found" — the Civitai version was
# removed). The AI kept proposing them from the recipe library, and before the
# skip-failed-download bootstrap fix a single dead URL ABORTED the whole pod
# boot. These are treated EXACTLY like user-blacklisted models: hidden from the
# AI snapshot (so it never proposes them) but never blocked — the user can still
# use one manually if they replace the URL in the Recipe Library.
KNOWN_DEAD_MODELS: set[str] = {
    # https://civitai.com/api/download/models/101800 -> HTTP 404 (removed).
    "TeeKaysTittyTime_SkiSlopeTiddies_SteepSlopeTiddies_XXL_Kr2.safetensors",
    # https://civitai.com/api/download/models/1234567 -> HTTP 404 (the AI
    # invented this URL — model version 1234567 does not exist; the filename
    # itself could not be resolved on Civitai or HuggingFace, verified live
    # 2026-09-21). The AI proposed it from the recipe library and the pod
    # download failed. Hidden from the AI snapshot so it is never proposed
    # again; the user can still use it manually if they find a real source.
    "myKrea2UnlockedDiffusion_fp8Version.safetensors",
}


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
    """Return True if the model filename is blacklisted (user OR known-dead)."""
    if not filename:
        return False
    return filename in load().get("blacklisted", {}) or filename in KNOWN_DEAD_MODELS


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
    """Return the set of blacklisted filenames (for the AI snapshot filter).

    Includes BOTH the user's persistent blacklist file AND the committed
    known-dead set, so a dead model is hidden from the AI even on a fresh
    install with no blacklist file yet.
    """
    return set(load().get("blacklisted", {}).keys()) | set(KNOWN_DEAD_MODELS)
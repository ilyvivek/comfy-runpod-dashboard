"""Stall history — the memory of download URLs that ALREADY stalled, per model.

USER MANDATE (2026-09-23, Mods_to_make.md "Now"): whenever the stall sequence
uses the AI search (or a manual paste) to replace the URL for a stalled model,
the app must KEEP A RECORD of previous URLs used that also stalled so those
URLs are NEVER used again. If a new URL stalls too, the next search must not
get ANY of the URLs from the stall history for that model. This guarantees the
URLs tried for a stalling model are always NEW — never a link we already know
does not work.

The file lives NEXT TO THE EXE (like recipe_library.json / model_tracking.json)
so it survives restarts and is not wiped by PyInstaller's temp folder. It is a
plain JSON dict: { "<model filename>": { "urls": [ ... ], "updated_ts": ... } }.

All log messages are prefixed [StallHistory] and written in plain English.
"""
from __future__ import annotations

import json
import logging
import sys
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("StallHistory")

STALL_HISTORY_FILENAME = "stall_history.json"

# Keep at most this many recorded URLs per model so the file stays small
# (a model would need to stall 50 times to overflow this).
MAX_URLS_PER_MODEL = 50


def _history_path() -> Path:
    """Locate the history file next to the exe (frozen) or in the project root."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / STALL_HISTORY_FILENAME
    return Path(__file__).resolve().parent.parent / STALL_HISTORY_FILENAME


def load_history() -> dict[str, Any]:
    """Read the stall history file; return an empty dict if missing/corrupt."""
    path = _history_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {}
        return data
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("[StallHistory] Could not read %s (%s) — starting empty.", path, exc)
        return {}


def save_history(data: dict[str, Any]) -> None:
    """Write the stall history to disk (atomic-ish: write temp then rename)."""
    path = _history_path()
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        logger.error("[StallHistory] Could not write %s: %s", path, exc)


def record_stalled_url(filename: str, url: str) -> int:
    """Record that `url` STALLED for model `filename`. Returns the history size.

    Safe to call with an empty filename/url (nothing recorded). A duplicate
    URL is not recorded twice (the list is a set of KNOWN-BAD links, not a
    timeline). Returns how many URLs are now recorded for the model so the
    caller can log it.
    """
    filename = str(filename or "").strip()
    url = str(url or "").strip()
    if not filename or not url:
        return 0
    data = load_history()
    entry = data.get(filename)
    if not isinstance(entry, dict):
        entry = {"urls": [], "updated_ts": 0}
    urls = entry.get("urls")
    if not isinstance(urls, list):
        urls = []
    if url in urls:
        return len(urls)  # already known-bad — nothing new to record
    urls.append(url)
    entry["urls"] = urls[-MAX_URLS_PER_MODEL:]
    entry["updated_ts"] = time.time()
    data[filename] = entry
    save_history(data)
    logger.info(
        "[StallHistory] Recorded stalled URL for '%s' (%.120s) — %d URL(s) now in the never-again list.",
        filename, url, len(urls),
    )
    return len(urls)


def get_stalled_urls(filename: str) -> list[str]:
    """Return every URL recorded as stalled for `filename` (possibly empty)."""
    filename = str(filename or "").strip()
    if not filename:
        return []
    entry = load_history().get(filename)
    if not isinstance(entry, dict):
        return []
    urls = entry.get("urls")
    if not isinstance(urls, list):
        return []
    return [str(u) for u in urls if u]

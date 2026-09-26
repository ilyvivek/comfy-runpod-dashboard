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
plain JSON dict:
    { "<model filename>": { "urls": [ ... ], "dead_urls": [ ... ], "updated_ts": ... } }

STALL vs VERIFIED-DEAD (fix 2026-09-25, seen live): `urls` holds every known-bad
link (stalls AND verified-dead) so the stall SEARCH always proposes a NEW one.
`dead_urls` holds ONLY links the app VERIFIED DEAD (HTTP 404/410) — the sole
list that earns the hard "DO NOT use this URL" flag in the AI's model snapshot.
A mere STALL never condemns a live URL: a transient stall on the user's
gold-standard krea2_turbo URL (which answers HTTP 200) had made the AI refuse
the model entirely. A stall is a speed blip; only a dead link is a fact.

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

# The per-model key holding ONLY the links the app VERIFIED DEAD (HTTP 404/410).
# This is the only list that earns the hard "DO NOT use" flag in the snapshot.
DEAD_URLS_KEY = "dead_urls"


def _history_path() -> Path:
    """Locate the history file in the ONE data store (user mandate 2026-09-25)."""
    from backend.data_paths import data_file
    return data_file(STALL_HISTORY_FILENAME)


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
    """Return every known-bad URL for `filename` (stalls AND verified-dead).

    Used by the STALL SEARCH to guarantee it only ever proposes a link we have
    not already tried. This list must NOT be used to warn the AI away from a
    model — a mere stall is not proof the URL is dead (see get_dead_urls).
    """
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


def record_dead_url(filename: str, url: str) -> int:
    """Record that `url` was VERIFIED DEAD (HTTP 404/410) for model `filename`.

    Adds the URL to BOTH `urls` (the stall search must never re-propose it) and
    `dead_urls` (the ONLY list that earns the hard "DO NOT use" flag in the AI's
    model snapshot). Returns how many dead URLs are now recorded for the model.
    """
    filename = str(filename or "").strip()
    url = str(url or "").strip()
    if not filename or not url:
        return 0
    data = load_history()
    entry = data.get(filename)
    if not isinstance(entry, dict):
        entry = {"urls": [], "updated_ts": 0}
    urls = entry.get("urls") if isinstance(entry.get("urls"), list) else []
    dead = entry.get(DEAD_URLS_KEY) if isinstance(entry.get(DEAD_URLS_KEY), list) else []
    if url not in urls:
        urls.append(url)
    if url not in dead:
        dead.append(url)
    entry["urls"] = urls[-MAX_URLS_PER_MODEL:]
    entry[DEAD_URLS_KEY] = dead[-MAX_URLS_PER_MODEL:]
    entry["updated_ts"] = time.time()
    data[filename] = entry
    save_history(data)
    logger.info(
        "[StallHistory] Recorded VERIFIED-DEAD URL for '%s' (%.120s) — %d dead URL(s) now flagged DO-NOT-USE.",
        filename, url, len(dead),
    )
    return len(dead)


def get_dead_urls(filename: str) -> list[str]:
    """Return ONLY the URLs VERIFIED DEAD (HTTP 404/410) for `filename`.

    This is the hard-flag list: a URL here is a proven-dead link, so the AI is
    told DO NOT use it. A merely-STALLED URL is deliberately NOT returned — a
    transient stall must never hide or condemn a model (user mandate).
    """
    filename = str(filename or "").strip()
    if not filename:
        return []
    entry = load_history().get(filename)
    if not isinstance(entry, dict):
        return []
    dead = entry.get(DEAD_URLS_KEY)
    if not isinstance(dead, list):
        return []
    return [str(u) for u in dead if u]

"""The AI's own RULES — two LIVE files (user request 2026-12-13).

WHY SEPARATE FILES: the Tier-0 rulebook the built-in AI always receives used to be
two big text constants compiled into backend/assistant.py, so every rule change
forced an exe rebuild and the AI could not propose changes to its own rules. They
now live in two markdown files read at request time:

  tier0_rules.md             the base rules (sent first, followed by the prompt template)
  tier0_creative_process.md  the creative-process tail (sent last)

Both are LIVE copies NEXT TO THE EXE (the ONE data store, via backend.data_paths),
seeded from the bundled templates on first run; after that the copy next to the exe
is authoritative and survives restarts. The AI edits them through the approval-gated
`system_rules` edit target, so a change takes effect on the next request with no
rebuild. If the live file is missing AND seeding fails, the bundled template is read
directly — the AI is never sent an empty rulebook.

All log messages are prefixed [Tier0Rules] and written in plain English.
"""
from __future__ import annotations

import logging
import re
import shutil
import sys
import threading
from pathlib import Path

logger = logging.getLogger("Tier0Rules")

RULES_FILENAME = "tier0_rules.md"
CREATIVE_FILENAME = "tier0_creative_process.md"
ALL_FILENAMES = (RULES_FILENAME, CREATIVE_FILENAME)

_logged_sources: dict[str, str] = {}
_log_lock = threading.Lock()


def _bundled_path(filename: str) -> Path:
    """The bundled template (frozen: _MEIPASS/backend; source: backend/)."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", "")) / "backend" / filename
    return Path(__file__).resolve().parent / filename


def _note_source(filename: str, source: str, detail: str) -> None:
    """Log which copy was used — only when it changes (the file is read every request)."""
    with _log_lock:
        if _logged_sources.get(filename) == source:
            return
        _logged_sources[filename] = source
    logger.info("[Tier0Rules] %s is being read from the %s (%s).", filename, source, detail)


def live_path(filename: str) -> Path:
    """The LIVE file next to the exe; seeds it from the bundled template when missing."""
    from backend.data_paths import data_file

    live = data_file(filename)
    if live.exists():
        return live
    bundled = _bundled_path(filename)
    try:
        if bundled.exists():
            shutil.copyfile(bundled, live)
            logger.info("[Tier0Rules] Seeded the editable rules file %s from the bundled template %s.", live, bundled)
            return live
    except Exception as exc:
        logger.error("[Tier0Rules] Could NOT seed %s from %s (%s) — the bundled template will be read directly.", live, bundled, exc)
    return live


def load_text(filename: str) -> str:
    """Return one rules file's text (live copy, else the bundled template)."""
    path = live_path(filename)
    if path.exists():
        try:
            text = path.read_text(encoding="utf-8")
            if text.strip():
                _note_source(filename, "live copy", str(path))
                return text
            logger.error("[Tier0Rules] The live file %s is EMPTY — falling back to the bundled template.", path)
        except OSError as exc:
            logger.error("[Tier0Rules] Could not read %s: %s — falling back to the bundled template.", path, exc)
    bundled = _bundled_path(filename)
    try:
        text = bundled.read_text(encoding="utf-8")
        _note_source(filename, "bundled template", f"the live copy at {path} was missing or unusable")
        return text
    except OSError as exc:
        logger.error("[Tier0Rules] Could not read the bundled template %s either: %s — the rulebook part %s is EMPTY.", bundled, exc, filename)
        return ""


def rules_text() -> str:
    """The base rules (first part of the system prompt)."""
    return load_text(RULES_FILENAME)


def creative_process_text() -> str:
    """The creative-process tail (last part of the system prompt)."""
    return load_text(CREATIVE_FILENAME)


def headings() -> list[tuple[str, str]]:
    """Every heading in both files as (file, heading line) — the system_rules fetcher's list."""
    out: list[tuple[str, str]] = []
    for fn in ALL_FILENAMES:
        for line in load_text(fn).splitlines():
            stripped = line.strip()
            if stripped.startswith("#") or (len(stripped) > 6 and stripped == stripped.upper() and re.search(r"[A-Z]{4}", stripped) and not stripped.startswith("-")):
                out.append((fn, stripped))
    return out


def find_phrase(query: str, context_lines: int = 4, max_hits: int = 12) -> list[tuple[str, int, str]]:
    """Paragraph(s) of either file containing the phrase (case-insensitive), with context.

    Returns (file, first line number, text) per hit; hits whose context windows overlap
    are merged so one passage is never listed twice."""
    needle = " ".join(str(query or "").split()).lower()
    hits: list[tuple[str, int, str]] = []
    if not needle:
        return hits
    for fn in ALL_FILENAMES:
        lines = load_text(fn).splitlines()
        spans: list[list[int]] = []
        for i, line in enumerate(lines):
            if needle in " ".join(line.split()).lower():
                lo, hi = max(0, i - context_lines), min(len(lines), i + context_lines + 1)
                if spans and lo <= spans[-1][1]:
                    spans[-1][1] = max(spans[-1][1], hi)
                else:
                    spans.append([lo, hi])
        for lo, hi in spans:
            hits.append((fn, lo + 1, "\n".join(lines[lo:hi])))
            if len(hits) >= max_hits:
                return hits
    return hits


def count_occurrences(find: str) -> list[tuple[str, int]]:
    """How many times `find` appears verbatim in each file."""
    return [(fn, load_text(fn).count(find)) for fn in ALL_FILENAMES]

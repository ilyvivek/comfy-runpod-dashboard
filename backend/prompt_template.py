"""The image PROMPT TEMPLATE — its own LIVE file (user mandate 2026-12-01).

WHY A SEPARATE FILE: the rigid prompt skeleton (the fixed blocks every image
prompt is built from) used to be DUPLICATED — one copy compiled into the code
(TIER0_SYSTEM_PROMPT in backend/assistant.py) and one in assistant_guidelines.md.
The code copy forced an EXE REBUILD for every template change and could drift
from the live copy. Moving the template into its OWN live data file — read at
request time into the Tier-0 system prompt — fixes both: the agent edits it
through the SAME approval-gated edit path as the other memory files, the change
takes effect on the next request, and NO rebuild is ever needed.

The file lives NEXT TO THE EXE (the ONE data store, via backend.data_paths) and
is seeded from the bundled template on first run; after that the copy next to
the exe is authoritative and survives restarts.

All log messages are prefixed [PromptTemplate] and written in plain English.
"""
from __future__ import annotations

import logging
import shutil
import sys
from pathlib import Path

logger = logging.getLogger("PromptTemplate")

PROMPT_TEMPLATE_FILENAME = "prompt_template.md"


def _template_path() -> Path:
    """The bundled template (frozen: _MEIPASS/backend; source: backend/)."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", "")) / "backend" / PROMPT_TEMPLATE_FILENAME
    return Path(__file__).resolve().parent / PROMPT_TEMPLATE_FILENAME


def _path() -> Path:
    """The LIVE prompt-template file next to the exe (the ONE data store).

    Seeded from the bundled template on first run; after that the copy next to
    the exe is authoritative and survives restarts.
    """
    from backend.data_paths import data_file

    live = data_file(PROMPT_TEMPLATE_FILENAME)
    if live.exists():
        return live
    bundled = _template_path()
    try:
        if bundled.exists():
            shutil.copyfile(bundled, live)
            logger.info("[PromptTemplate] Seeded the editable prompt-template file at %s from the bundled template.", live)
            return live
    except Exception as exc:
        logger.error("[PromptTemplate] Could NOT seed %s from %s (%s) — starting empty.", live, bundled, exc)
    return live


def load_text() -> str:
    """Return the prompt-template file content, or '' when missing/unreadable."""
    path = _path()
    if not path.exists():
        logger.warning("[PromptTemplate] No prompt template found at %s — sending none.", path)
        return ""
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        logger.error("[PromptTemplate] Could not read %s: %s", path, exc)
        return ""

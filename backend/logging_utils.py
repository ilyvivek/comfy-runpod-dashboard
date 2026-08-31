"""Shared timezone-explicit logging formatter (user mandate 2026-08-31).

Every log line in dashboard.log must state its timezone so a pasted log is
self-describing. The app runs in the user's local time (America/Chicago).
USER MANDATE (2026-08-31): the zone label is ALWAYS "CST" (Central Standard
Time) — never CDT, even during daylight-saving months. This keeps every log
line consistent and unambiguous.

Used by desktop_app.py (the real entry point), backend/main.py (standalone
uvicorn), and backend/assistant.py (the AI's log capture) so all three agree.
"""
from __future__ import annotations

import logging


def short_zone() -> str:
    """Return the fixed zone label for every log line.

    USER MANDATE (2026-08-31): always "CST" (Central Standard Time). The user
    explicitly requested CST, not CDT, so the label is hardcoded rather than
    derived from the OS (which would flip to CDT during daylight-saving time).
    """
    return "CST"


class TzFormatter(logging.Formatter):
    """Appends the fixed timezone label (CST) to every timestamp."""

    def formatTime(self, record, datefmt=None):
        s = super().formatTime(record, datefmt)
        try:
            zone = short_zone()
        except Exception:
            zone = ""
        return f"{s} {zone}" if zone else s


def apply_tz_formatter(fmt: str = "%(asctime)s [%(name)s] %(levelname)s: %(message)s") -> None:
    """Re-apply the timezone formatter to every handler on the root logger.

    basicConfig creates handlers with the plain format; this swaps in the
    timezone-aware formatter so every line (file + stream) carries CST.
    """
    for _h in logging.getLogger().handlers:
        try:
            _h.setFormatter(TzFormatter(fmt))
        except Exception:
            pass
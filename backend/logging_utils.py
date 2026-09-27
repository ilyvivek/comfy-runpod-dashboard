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


def harden_stream_encoding() -> None:
    """Make logging bulletproof against non-ASCII characters (fix 2026-09-27).

    SEEN LIVE (2026-09-27 03:01): a log line containing the arrow character
    "->" (U+2192) crashed a request with HTTP 500. The Windows console stream
    handler uses the cp1252 codec, which cannot encode that character; Python's
    logging error recovery (Handler.handleError) only catches OSError, so the
    UnicodeEncodeError escaped out of logger.info() and propagated out of the
    route handler. The character was saved but the app reported failure.

    Two layers of protection so this can NEVER happen again:
      1. Reconfigure stdout/stderr to UTF-8 with errors="replace" so the console
         handler can encode any character (a stray glyph becomes "?" instead of
         raising). Guarded — a frozen windowed app may have no console stream.
      2. Set logging.raiseExceptions = False so a handler failure is swallowed
         (printed best-effort) instead of propagating into application code.

    Called by BOTH entry points (desktop_app.py and backend/main.py) right after
    apply_tz_formatter().
    """
    import sys

    for _stream in (sys.stdout, sys.stderr):
        try:
            if _stream is not None and hasattr(_stream, "reconfigure"):
                _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    # A handler that still fails must never break the caller.
    logging.raiseExceptions = False
"""Log-only: finds moments when the server could not answer anything.

One task ticks on the server's event loop; a thread notices when the ticks stop and notes what
the server was doing at that moment (function names and lines only, never any text or data).
"""
from __future__ import annotations

import asyncio
import collections
import logging
import sys
import threading
import time
import traceback

logger = logging.getLogger(__name__)

_TICK_S = 0.25
_PAUSE_S = 0.75        # a pause this long is worth a log line
_LOG_EVERY_S = 10.0    # at most one line per this many seconds

_last_tick = 0.0
_loop_thread_id = 0
_busy_with = ""
_pauses: collections.deque[tuple[float, float]] = collections.deque(maxlen=200)   # (end, seconds)
_task: asyncio.Task | None = None


def worst_since(t: float) -> float:
    """Longest pause that ended after monotonic time t, including one still going on."""
    now = time.monotonic()
    waiting = max(0.0, now - _last_tick - _TICK_S) if _last_tick else 0.0
    return max([waiting, *(s for end, s in list(_pauses) if end >= t)])


def _where(thread_id: int) -> str:
    """The app's own functions on that thread, innermost last."""
    frame = sys._current_frames().get(thread_id)
    if frame is None:
        return ""
    own, last = [], ""
    for fs in traceback.extract_stack(frame, limit=60):
        name = fs.filename.replace("\\", "/")
        last = f"{name.rsplit('/', 1)[-1]}:{fs.lineno} {fs.name}"
        if "backend/" in name:
            own.append(last)
    return " > ".join(own[-4:] + ([last] if last not in own[-4:] else []))


def _watch() -> None:
    global _busy_with
    while True:
        time.sleep(_TICK_S)
        if time.monotonic() - _last_tick > _PAUSE_S and not _busy_with:
            try:
                _busy_with = _where(_loop_thread_id)
            except Exception:
                pass


async def _ticks() -> None:
    global _last_tick, _busy_with
    last_log, skipped, worst, worst_at = 0.0, 0, 0.0, ""
    _last_tick = time.monotonic()
    while True:
        await asyncio.sleep(_TICK_S)
        now = time.monotonic()
        pause = now - _last_tick - _TICK_S
        _last_tick = now
        busy, _busy_with = _busy_with, ""
        if pause < _PAUSE_S:
            continue
        _pauses.append((now, pause))
        if now - last_log < _LOG_EVERY_S:
            skipped += 1
            if pause > worst:
                worst, worst_at = pause, busy or "unknown"
            continue
        logger.warning("[Timing] The server could not answer for %.1f s (expected under %.2f s). It was busy in: %s.%s",
                       pause, _PAUSE_S, busy or "unknown", f" {skipped} more pause(s) since the last such line, the longest {worst:.1f} s in: {worst_at}." if skipped else "")
        last_log, skipped, worst, worst_at = now, 0, 0.0, ""


def start() -> None:
    """Called once from the server's startup, on its event loop."""
    global _task, _loop_thread_id, _last_tick
    if _task is not None and not _task.done():
        return
    _loop_thread_id = threading.get_ident()
    _last_tick = time.monotonic()
    _task = asyncio.get_running_loop().create_task(_ticks())
    threading.Thread(target=_watch, name="loop-lag-watch", daemon=True).start()

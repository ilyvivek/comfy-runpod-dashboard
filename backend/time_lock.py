"""App time-lock (user mandate 2026-10-02, Mods_to_make.md line 9).

The app is usable ONLY inside a daily window in America/Chicago (Des Moines).

WINDOW CHANGED TO 24 HOURS (user request 2026-10-02, "make the app 24hrs"):
WINDOW_START_HOUR is now 0 and WINDOW_END_HOUR is now 24, so every hour of
every day is inside the window and the app NEVER locks. The mechanism is fully
intact — putting the two constants back to 18 and 21 restores the original
6:00pm-9:00pm lock with no other change.

CONSEQUENCE TO BE AWARE OF: the watchdog terminates every pod at the moment the
window CLOSES. With a 24-hour window the window never closes, so that
end-of-window sweep no longer fires. The app's CLOSE path still terminates every
pod on the account (session 233), so closing the app is still $0-idle safe — but
there is no longer a 9:00pm forced sweep.

Time is anchored to the INTERNET first, so changing the PC clock does not help.
If the internet cannot be reached, the native Windows clock is used as a
fallback. If NEITHER can be read, the app FAILS OPEN (stays unlocked) — this is
rare and is the user's explicit choice.

A watchdog (started by the backend) unlocks the app when the window opens and,
when it closes, locks it AND force-terminates every pod on the account.

This module is deliberately dependency-light (httpx only) so it can be imported
by both the desktop shell and the backend without side effects.
"""
from __future__ import annotations

import asyncio
import logging
import time as _time
from datetime import datetime
from typing import Any, Awaitable, Callable, Optional

import httpx

logger = logging.getLogger("TimeLock")

# The daily window, in America/Chicago local time (24-hour clock).
# 24-HOUR WINDOW (user request 2026-10-02): 0 through 24 means every hour of
# every day is inside the window, so the app never locks. Set these back to
# 18 and 21 to restore the original 6:00pm-9:00pm lock — nothing else changes.
WINDOW_START_HOUR = 0    # 12:00am (was 18 = 6:00pm)
WINDOW_END_HOUR = 24     # 12:00am next day (was 21 = 9:00pm)
TZ_NAME = "America/Chicago"

# Internet time sources (tried in order). Each returns the Chicago wall-clock.
_INTERNET_SOURCES = (
    "https://worldtimeapi.org/api/timezone/America/Chicago",
    "https://timeapi.io/api/Time/current/zone?timeZone=America/Chicago",
)

# Cache the last verified time so we do not hit the network on every check.
_cache: dict[str, Any] = {"at": None, "now": None, "source": "unknown"}
_CACHE_TTL_S = 60.0


def _parse_worldtimeapi(data: dict) -> Optional[datetime]:
    raw = data.get("datetime")
    if not raw:
        return None
    # e.g. "2026-10-02T09:19:37.123456-05:00" (offset present).
    return datetime.fromisoformat(str(raw))


def _parse_timeapi(data: dict) -> Optional[datetime]:
    raw = data.get("dateTime") or data.get("date_time")
    if not raw:
        return None
    # e.g. "2026-10-02T09:19:37.123" (Chicago local, offset may be absent).
    return datetime.fromisoformat(str(raw))


async def _internet_now() -> Optional[datetime]:
    for url in _INTERNET_SOURCES:
        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                resp = await client.get(url)
                if resp.status_code != 200:
                    logger.warning("[TimeLock] Internet time source %s returned HTTP %d.", url, resp.status_code)
                    continue
                data = resp.json()
                dt = _parse_worldtimeapi(data) if "worldtimeapi" in url else _parse_timeapi(data)
                if dt is not None:
                    logger.info("[TimeLock] Internet time verified from %s: %s", url, dt.isoformat())
                    return dt
        except Exception as exc:
            logger.warning("[TimeLock] Internet time source %s failed: %s", url, exc)
    return None


def _native_now() -> Optional[datetime]:
    try:
        # The machine is set to America/Chicago; astimezone() gives the local
        # wall clock with its UTC offset.
        return datetime.now().astimezone()
    except Exception as exc:
        logger.warning("[TimeLock] Native clock read failed: %s", exc)
        return None


async def current_time(force: bool = False) -> tuple[Optional[datetime], str]:
    """Return (now, source). source is 'internet', 'native', or 'unknown'."""
    now_mono = _time.monotonic()
    if (not force and _cache["now"] is not None
            and _cache["at"] is not None
            and (now_mono - _cache["at"]) < _CACHE_TTL_S):
        return _cache["now"], _cache["source"]
    dt = await _internet_now()
    source = "internet"
    if dt is None:
        dt = _native_now()
        source = "native" if dt is not None else "unknown"
    _cache.update({"at": now_mono, "now": dt, "source": source})
    return dt, source


def _in_window(dt: datetime) -> bool:
    return WINDOW_START_HOUR <= dt.hour < WINDOW_END_HOUR


def _window_label() -> str:
    return f"{WINDOW_START_HOUR:02d}:00-{WINDOW_END_HOUR:02d}:00 {TZ_NAME}"


async def status(force: bool = False) -> dict[str, Any]:
    """Return the current lock state as a plain dict (safe to send to the UI)."""
    dt, source = await current_time(force=force)
    if dt is None:
        # FAIL OPEN — the user's explicit choice.
        return {
            "locked": False,
            "source": "unknown",
            "now": None,
            "window": _window_label(),
            "reason": "time could not be verified — staying unlocked (fail-open)",
        }
    locked = not _in_window(dt)
    return {
        "locked": locked,
        "source": source,
        "now": dt.isoformat(),
        "window": _window_label(),
        "reason": "" if not locked else f"outside the {_window_label()} window",
    }


async def is_unlocked() -> bool:
    st = await status()
    return not st["locked"]


def cached_status() -> dict[str, Any]:
    """Return the last known lock state WITHOUT any network call (fail-open).

    Used by the request middleware so an API call is never delayed by a time
    lookup. The watchdog keeps the cache fresh; before the first lookup the app
    is treated as unlocked (fail-open).
    """
    dt = _cache.get("now")
    source = _cache.get("source", "unknown")
    if dt is None:
        return {
            "locked": False, "source": "unknown", "now": None,
            "window": _window_label(),
            "reason": "no time yet — unlocked (fail-open)",
        }
    locked = not _in_window(dt)
    return {
        "locked": locked,
        "source": source,
        "now": dt.isoformat(),
        "window": _window_label(),
        "reason": "" if not locked else f"outside the {_window_label()} window",
    }


async def watchdog(terminate_all_cb: Callable[[str], Awaitable[Any]]) -> None:
    """Background loop: at 9:00pm lock + terminate all pods; at 6:00pm unlock.

    terminate_all_cb(reason) is awaited when the app transitions into the locked
    state, so every pod on the account is killed the moment the window closes.
    """
    last_locked: Optional[bool] = None
    while True:
        try:
            st = await status(force=False)
            locked = bool(st["locked"])
            if last_locked is None:
                last_locked = locked
                logger.info(
                    "[TimeLock] Watchdog started — currently %s (time source: %s, window %s).",
                    "LOCKED" if locked else "unlocked", st.get("source"), st.get("window"),
                )
            elif locked and not last_locked:
                logger.warning("[TimeLock] 9:00pm reached — LOCKING the app and terminating every pod.")
                try:
                    await terminate_all_cb("time-lock 9pm")
                except Exception as exc:
                    logger.error("[TimeLock] Terminate-all on lock FAILED: %s", exc)
                last_locked = True
            elif not locked and last_locked:
                logger.info("[TimeLock] 6:00pm reached — UNLOCKING the app.")
                last_locked = False
        except Exception as exc:
            logger.warning("[TimeLock] Watchdog tick failed: %s", exc)
        await asyncio.sleep(30)

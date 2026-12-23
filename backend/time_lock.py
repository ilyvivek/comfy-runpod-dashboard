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

# MASTER SWITCH (user decision 2026-12-23): the time-lock is OFF. Set True to re-enable the 6-9pm lock
# (also put WINDOW_START_HOUR / WINDOW_END_HOUR back to 18 / 21). While False, status() and
# cached_status() report "unlocked" at once with no network call, and the startup check, the
# middleware and the watchdog do nothing.
LOCK_ENABLED = False

# Internet time sources (tried in order). Each returns the Chicago wall-clock.
# 2026-12-20: worldtimeapi.org now answers HTTP 410 (gone) and the old timeapi.io
# path failed in the app, so the list is: timeapi.io v1 (verified live, returns an
# offset), the old timeapi.io path, then the HTTP "Date" header of two large HTTPS
# sites (UTC, converted to Chicago).
_INTERNET_SOURCES = (
    "https://timeapi.io/api/v1/time/current/zone?timeZone=America%2FChicago",
    "https://timeapi.io/api/Time/current/zone?timeZone=America/Chicago",
    "https://www.google.com",
    "https://www.cloudflare.com",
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


def _parse_date_header(value: str) -> Optional[datetime]:
    from email.utils import parsedate_to_datetime
    dt = parsedate_to_datetime(value)  # e.g. "Sun, 20 Dec 2026 16:56:58 GMT" (UTC)
    try:
        from zoneinfo import ZoneInfo
        return dt.astimezone(ZoneInfo(TZ_NAME))
    except Exception:
        # No tz database in this build: apply the US Central rule by hand
        # (CDT UTC-5 from the 2nd Sunday of March 08:00 UTC to the 1st Sunday of
        # November 07:00 UTC, otherwise CST UTC-6).
        from datetime import timedelta, timezone
        u = dt.astimezone(timezone.utc)
        def _nth_sunday(year: int, month: int, n: int) -> int:
            first = datetime(year, month, 1).weekday()  # Monday=0
            return 1 + ((6 - first) % 7) + 7 * (n - 1)
        dst_start = datetime(u.year, 3, _nth_sunday(u.year, 3, 2), 8, tzinfo=timezone.utc)
        dst_end = datetime(u.year, 11, _nth_sunday(u.year, 11, 1), 7, tzinfo=timezone.utc)
        off = -5 if dst_start <= u < dst_end else -6
        return u.astimezone(timezone(timedelta(hours=off)))


async def _internet_now() -> Optional[datetime]:
    for url in _INTERNET_SOURCES:
        try:
            async with httpx.AsyncClient(timeout=6.0, follow_redirects=True) as client:
                if "timeapi.io" in url:
                    resp = await client.get(url)
                else:
                    resp = await client.head(url)
                if resp.status_code != 200:
                    logger.warning("[TimeLock] Internet time source %s: expected HTTP 200, found HTTP %d.", url, resp.status_code)
                    continue
                if "timeapi.io" in url:
                    data = resp.json()
                    dt = _parse_timeapi(data)
                else:
                    _hdr = resp.headers.get("date")
                    if not _hdr:
                        logger.warning("[TimeLock] Internet time source %s: expected a Date header, found none.", url)
                        continue
                    dt = _parse_date_header(_hdr)
                if dt is not None:
                    logger.info("[TimeLock] Internet time verified from %s: %s", url, dt.isoformat())
                    return dt
                logger.warning("[TimeLock] Internet time source %s: expected a time value, found none in the reply.", url)
        except Exception as exc:
            logger.warning("[TimeLock] Internet time source %s failed: expected a reply within 6 s, found %s: %s", url, type(exc).__name__, exc)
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


def _disabled_status() -> dict[str, Any]:
    return {
        "locked": False,
        "source": "disabled",
        "now": None,
        "window": _window_label(),
        "reason": "time-lock disabled (LOCK_ENABLED=False)",
    }


async def status(force: bool = False) -> dict[str, Any]:
    """Return the current lock state as a plain dict (safe to send to the UI)."""
    if not LOCK_ENABLED:
        return _disabled_status()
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
    if not LOCK_ENABLED:
        return _disabled_status()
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

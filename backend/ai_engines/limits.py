"""Subscription limits, live context windows and the last usage record.

- Claude reports its 5-hour and 7-day usage inside every reply (a
  `rate_limit_event`); we keep the latest one.
- Antigravity reports usage via `agy usage` (as REMAINING percentages); we read
  it (cached ~60 s) and turn it into USED percentages.
Small facts learned from real calls (model context sizes, last limits) are kept
in `ai_engine_state.json` in the app's data folder so the usage pill has
something to show right after a restart.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from typing import Any, Optional

from backend.ai_engines.base import CREATE_NO_WINDOW, EngineError, fmt_local_time
from backend.data_paths import data_file

logger = logging.getLogger("AIEngine")

STATE_FILE = "ai_engine_state.json"
_LOCK = threading.Lock()
_AGY_CACHE: dict = {"t": 0.0, "v": {}}
AGY_TTL = 60.0


def _load() -> dict:
    try:
        p = data_file(STATE_FILE)
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("[AIEngine] Could not read %s: %s", STATE_FILE, exc)
    return {}


def _save(state: dict) -> None:
    try:
        p = data_file(STATE_FILE)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(state, indent=2), encoding="utf-8")
    except Exception as exc:
        logger.warning("[AIEngine] Could not save %s: %s", STATE_FILE, exc)


def remember_context_window(model: str, window: Optional[int]) -> None:
    if not model or not window:
        return
    with _LOCK:
        st = _load()
        cw = st.setdefault("context_windows", {})
        if cw.get(model) != int(window):
            cw[model] = int(window)
            _save(st)


def known_context_window(model: str) -> Optional[int]:
    return (_load().get("context_windows") or {}).get(model)


def remember_limits(engine: str, limits: dict) -> None:
    if not limits:
        return
    with _LOCK:
        st = _load()
        st.setdefault("limits", {})[engine] = {"limits": limits, "seen_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
        _save(st)


def last_limits(engine: str) -> dict:
    return ((_load().get("limits") or {}).get(engine) or {}).get("limits") or {}


def remember_last_usage(usage: dict) -> None:
    with _LOCK:
        st = _load()
        st["last_usage"] = usage
        _save(st)


def last_usage() -> dict:
    return _load().get("last_usage") or {}


# ------------------------------------------------------------------ Claude

def parse_claude_limits(event: dict) -> dict:
    """{five_hour:{used_pct,resets_at}, seven_day:{...}} from a rate_limit_event."""
    from backend.ai_engines.base import epoch_to_iso

    info = (event or {}).get("rate_limit_info") or {}
    wins = info.get("unifiedWindows") or {}
    out: dict = {}
    for key in ("five_hour", "seven_day"):
        w = wins.get(key)
        if isinstance(w, dict) and w.get("utilization") is not None:
            out[key] = {
                "used_pct": round(float(w["utilization"]) * 100, 1),
                "resets_at": epoch_to_iso(w.get("resetsAt")),
                "status": w.get("status") or "",
            }
    if not out and info.get("rateLimitType") in ("five_hour", "seven_day") and info.get("resetsAt"):
        out[info["rateLimitType"]] = {"used_pct": None, "resets_at": epoch_to_iso(info.get("resetsAt")), "status": info.get("status") or ""}
    out["_status"] = info.get("status") or ""
    return out


# ------------------------------------------------------------------ Antigravity

def parse_agy_usage(text: str) -> dict:
    """Parse `agy usage` (tab-separated, REMAINING percentages) into
    {"gemini": {"five_hour":{used_pct,resets_at}, "weekly":{...}}, "claude_gpt": {...}}."""
    out: dict = {}
    for raw in (text or "").splitlines():
        cols = [c.strip() for c in raw.split("\t")]
        if len(cols) < 3:
            continue
        group, window, pct = cols[0], cols[1].lower(), cols[2]
        resets = cols[3] if len(cols) > 3 else ""
        gkey = "claude_gpt" if group.lower().startswith("claude") else ("gemini" if group.lower().startswith("gemini") else group.lower().replace(" ", "_"))
        wkey = "five_hour" if "five hour" in window else ("weekly" if "weekly" in window else "")
        if not wkey:
            continue
        try:
            remaining = float(pct.replace("%", ""))
        except ValueError:
            continue
        out.setdefault(gkey, {})[wkey] = {"used_pct": round(100.0 - remaining, 1), "resets_at": resets}
    return out


def agy_family(model: str) -> str:
    return "claude_gpt" if str(model or "").lower().startswith("claude") else "gemini"


async def agy_limits(model: str, force: bool = False) -> dict:
    """Limits for the model family of `model` (cached ~60 s). {} when unavailable."""
    from backend.ai_engines.discovery import find_agy, _run

    now = time.time()
    if force or now - _AGY_CACHE["t"] > AGY_TTL:
        path = find_agy()
        if not path:
            return {}
        loop = asyncio.get_running_loop()
        rc, so, se = await loop.run_in_executor(None, lambda: _run([path, "usage"], 40))
        if rc == 0 and so.strip():
            _AGY_CACHE["v"] = parse_agy_usage(so)
            _AGY_CACHE["t"] = now
            logger.info("[AIEngine] Antigravity limits read: %s", json.dumps(_AGY_CACHE["v"]))
        else:
            logger.warning("[AIEngine] `agy usage` did not answer (exit %s): %s", rc, (se or so)[:200])
            return _AGY_CACHE["v"].get(agy_family(model), {}) if _AGY_CACHE["v"] else {}
    return dict(_AGY_CACHE["v"].get(agy_family(model), {}))


def limit_sentence(limits: dict) -> str:
    """'5-hour limit 38% used, resets 11:40 PM' (shortest window that matters)."""
    for key, label in (("five_hour", "5-hour limit"), ("weekly", "weekly limit"), ("seven_day", "weekly limit")):
        w = (limits or {}).get(key)
        if isinstance(w, dict) and w.get("used_pct") is not None:
            t = fmt_local_time(w.get("resets_at"))
            return f"{label} {w['used_pct']:.0f}% used" + (f", resets {t}" if t else "")
    return ""

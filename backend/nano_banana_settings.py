"""Local defaults and Antigravity quota-cooldown state for Nano Banana."""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

from backend.data_paths import data_dir

_LOCK = threading.Lock()

_DEFAULT_SETTINGS: dict[str, Any] = {
    "aspect_ratio": "1:1",
    "resolution": "2K",
    "model_mode": "",
    "thinking_level": "",
    "hide_gemini_window": True,
    "agy_cooldown_until": 0.0,
    "agy_cooldown_reason": "",
}

_ALLOWED_KEYS = frozenset(_DEFAULT_SETTINGS.keys())

_QUOTA_MARKERS = (
    "resource_exhausted",
    "code 429",
    "http 429",
    "quota exceeded",
    "capacity exhausted",
    "rate limit",
)


def _settings_path() -> Path:
    return data_dir() / "nano_banana_settings.json"


def _write_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp_path, path)


def _format_duration_human(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0 and minutes > 0:
        return f"{hours}h {minutes}m"
    if hours > 0:
        return f"{hours}h"
    if minutes > 0:
        return f"{minutes}m"
    return f"{secs}s"


def load_nano_banana_settings() -> dict[str, Any]:
    """Load Nano Banana settings from disk, auto-creating defaults if missing."""
    with _LOCK:
        path = _settings_path()
        if not path.exists():
            data = dict(_DEFAULT_SETTINGS)
            try:
                _write_atomic(path, data)
            except Exception:
                pass
            return data
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            raw = {}
        merged = dict(_DEFAULT_SETTINGS)
        if isinstance(raw, dict):
            for k in _ALLOWED_KEYS:
                if k in raw and raw[k] is not None:
                    merged[k] = raw[k]
        # Migrate legacy thinking-level string stored in model_mode into thinking_level
        mm = str(merged.get("model_mode") or "").strip()
        if mm and (mm.startswith(("Low (", "Medium (", "High (")) or mm in ("Low", "Medium", "High")):
            if not merged.get("thinking_level"):
                merged["thinking_level"] = mm
            merged["model_mode"] = ""
            try:
                _write_atomic(path, merged)
            except Exception:
                pass
        return merged


def save_nano_banana_settings(updates: dict[str, Any]) -> dict[str, Any]:
    """Merge allowed keys into nano_banana_settings.json and write atomically."""
    with _LOCK:
        path = _settings_path()
        current = dict(_DEFAULT_SETTINGS)
        if path.exists():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    for k in _ALLOWED_KEYS:
                        if k in raw and raw[k] is not None:
                            current[k] = raw[k]
            except Exception:
                pass
        if isinstance(updates, dict):
            for k, v in updates.items():
                if k in _ALLOWED_KEYS and v is not None:
                    if k == "hide_gemini_window":
                        current[k] = bool(v)
                    else:
                        current[k] = v
        _write_atomic(path, current)
        return current


def parse_reset_duration_seconds(error_text: str) -> float:
    """Parse reset durations like '4h14m4s', '2h30m', '45m', '90s'; default 14400.0s."""
    text = str(error_text or "")
    h_m = re.search(r"(\d+)h", text, re.IGNORECASE)
    m_m = re.search(r"(\d+)m", text, re.IGNORECASE)
    s_m = re.search(r"(\d+)s", text, re.IGNORECASE)
    if not (h_m or m_m or s_m):
        return 14400.0
    hours = int(h_m.group(1)) if h_m else 0
    minutes = int(m_m.group(1)) if m_m else 0
    secs = int(s_m.group(1)) if s_m else 0
    total = float(hours * 3600 + minutes * 60 + secs)
    return total if total > 0 else 14400.0


def is_agy_quota_error(error_text: str) -> bool:
    """Return True if error_text indicates an Antigravity quota or rate-limit error."""
    low = str(error_text or "").lower()
    return any(marker in low for marker in _QUOTA_MARKERS)


def set_agy_cooldown(error_text: str) -> tuple[float, str]:
    """Record an Antigravity quota cooldown and return (remaining_s, human_str)."""
    duration_s = parse_reset_duration_seconds(error_text)
    until_ts = time.time() + duration_s
    reason = str(error_text or "").strip()[:300]
    save_nano_banana_settings({
        "agy_cooldown_until": until_ts,
        "agy_cooldown_reason": reason,
    })
    return duration_s, _format_duration_human(duration_s)


def get_agy_cooldown() -> dict[str, Any]:
    """Return current Antigravity cooldown state, clearing expired cooldowns."""
    settings = load_nano_banana_settings()
    try:
        until_ts = float(settings.get("agy_cooldown_until") or 0.0)
    except (TypeError, ValueError):
        until_ts = 0.0
    reason = str(settings.get("agy_cooldown_reason") or "")
    now = time.time()
    if until_ts <= now:
        if until_ts > 0.0 or reason:
            save_nano_banana_settings({
                "agy_cooldown_until": 0.0,
                "agy_cooldown_reason": "",
            })
        return {
            "active": False,
            "remaining_s": 0,
            "remaining_human": "",
            "until_ts": 0.0,
            "reason": "",
        }
    remaining_s = max(1, int(round(until_ts - now)))
    return {
        "active": True,
        "remaining_s": remaining_s,
        "remaining_human": _format_duration_human(remaining_s),
        "until_ts": until_ts,
        "reason": reason,
    }

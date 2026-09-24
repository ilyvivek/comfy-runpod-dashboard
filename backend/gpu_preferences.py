"""GPU favorites + blacklist — USER-OWNED GPU selection preferences (2026-09-24).

The user reports some GPU types / clouds give unstable pods (slow ComfyUI or
model downloads). This module stores the user's own lists:

- FAVORITES: per GPU TYPE (e.g. "NVIDIA GeForce RTX 4090"). A favorite GPU type
  is trusted on ANY cloud. Auto-selection prefers favorites (cheapest first)
  and only falls back to the general GPU pool when no favorite is available.
- BLACKLIST: per (GPU TYPE + CLOUD) PAIR (e.g. "NVIDIA GeForce RTX 3090" on
  "COMMUNITY"). The deploy ladder NEVER attempts a blacklisted pair. The same
  GPU type on the other cloud stays allowed (user decision 2026-09-24).

Both lists are USER-ONLY: the AI agent can never add/remove entries and never
picks GPUs at all (user mandate 2026-08-31). Nothing here kills or terminates
pods — this only reorders/skips deploy ATTEMPTS (AGENTS.md 5a untouched).

Storage: ONE JSON file next to the exe (same pattern as model_blacklist.json).
All log messages are prefixed [GpuPrefs] and written in plain English.
"""
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("gpu_preferences")

PREFS_FILENAME = "gpu_preferences.json"
CLOUDS = ("COMMUNITY", "SECURE")


def _prefs_path() -> Path:
    """Locate the prefs file next to the exe (frozen) or in the project root."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / PREFS_FILENAME
    return Path(__file__).resolve().parent.parent / PREFS_FILENAME


def _empty_store() -> dict[str, Any]:
    # favorites: list of GPU ids (types). blacklist: dict keyed
    # "<gpu id>|<CLOUD>" -> entry. added_ts kept for the UI tooltip.
    # boot_failure_threshold_s (user request 2026-09-24): a pod session is a
    # BOOT FAILURE when its whole startup (deploy -> ComfyUI ready) took
    # longer than this. USER-OWNED, editable in the UI. Two consecutive boot
    # failures put a pair on an automatic cooldown (backend/gpu_cooldowns.py).
    return {"favorites": [], "blacklist": {}, "boot_failure_threshold_s": 180.0}


def load() -> dict[str, Any]:
    """Read the prefs file; return an empty store if missing/corrupt."""
    path = _prefs_path()
    if not path.exists():
        return _empty_store()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return _empty_store()
        base = _empty_store()
        base.update(data)
        if not isinstance(base.get("favorites"), list):
            base["favorites"] = []
        if not isinstance(base.get("blacklist"), dict):
            base["blacklist"] = {}
        return base
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("[GpuPrefs] Could not read %s (%s) — starting empty.", path, exc)
        return _empty_store()


def save(data: dict[str, Any]) -> None:
    """Write the prefs store to disk (write temp file, then rename)."""
    path = _prefs_path()
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
        logger.info(
            "[GpuPrefs] Saved: %d favorite GPU type(s), %d blacklisted GPU/cloud pair(s) -> %s",
            len(data.get("favorites", [])), len(data.get("blacklist", {})), path,
        )
    except OSError as exc:
        logger.error("[GpuPrefs] Could not write %s: %s", path, exc)


def _norm(gpu_id: str) -> str:
    return str(gpu_id or "").strip()


def _pair_key(gpu_id: str, cloud: str) -> str:
    return f"{_norm(gpu_id)}|{str(cloud or '').strip().upper()}"


def pair_key(gpu_id: str, cloud: str) -> str:
    """Public form of the '<gpu id>|<CLOUD>' pair key (used by the deploy
    ladder to check/emit blacklisted pairs)."""
    return _pair_key(gpu_id, cloud)


def boot_failure_threshold_s() -> float:
    """The user's boot-failure threshold in seconds (default 180 s = 3 min).
    A pod session is a FAILURE when its whole startup took longer than this,
    or when it never became ready. USER-OWNED (editable in the UI)."""
    data = load()
    try:
        val = float(data.get("boot_failure_threshold_s") or 180.0)
    except (TypeError, ValueError):
        val = 180.0
    # Sane bounds: at least 60 s, at most 2 h. Values outside are clamped.
    return min(max(val, 60.0), 7200.0)


def set_boot_failure_threshold_s(seconds: float) -> dict[str, Any]:
    """Store the user's boot-failure threshold (seconds)."""
    try:
        seconds = float(seconds)
    except (TypeError, ValueError):
        return {"ok": False, "error": "Threshold must be a number of seconds."}
    if seconds < 60.0 or seconds > 7200.0:
        return {"ok": False, "error": "Threshold must be between 60 s (1 min) and 7200 s (2 h)."}
    data = load()
    data["boot_failure_threshold_s"] = seconds
    save(data)
    logger.info("[GpuPrefs] Boot-failure threshold set to %.0f s (%.1f min).", seconds, seconds / 60.0)
    return {"ok": True, "boot_failure_threshold_s": seconds}


def favorite_ids() -> list[str]:
    """Return the favorite GPU type ids (order preserved)."""
    return [g for g in load().get("favorites", []) if isinstance(g, str) and g.strip()]


def blacklisted_pairs() -> set[str]:
    """Return the set of blacklisted '<gpu id>|<CLOUD>' pair keys."""
    return set(load().get("blacklist", {}).keys())


def is_pair_blacklisted(gpu_id: str, cloud: str) -> bool:
    """True when this exact GPU type + cloud pair is blacklisted."""
    return _pair_key(gpu_id, cloud) in blacklisted_pairs()


def gpu_fully_blacklisted(gpu_id: str) -> bool:
    """True when BOTH clouds are blacklisted for this GPU type."""
    keys = blacklisted_pairs()
    return all(_pair_key(gpu_id, c) in keys for c in CLOUDS)


def add_favorite(gpu_id: str, label: str = "") -> dict[str, Any]:
    """Add a GPU type to favorites (removes it from the blacklist defensively)."""
    gpu_id = _norm(gpu_id)
    if not gpu_id:
        return {"ok": False, "error": "No GPU id given."}
    data = load()
    if gpu_id not in data["favorites"]:
        data["favorites"].append(gpu_id)
    # Defensive: a favorite type must never stay blacklisted anywhere.
    removed = [k for k in data["blacklist"] if k.split("|", 1)[0] == gpu_id]
    for k in removed:
        del data["blacklist"][k]
        logger.info("[GpuPrefs] Favorite added — removed stale blacklist pair '%s'.", k)
    save(data)
    logger.info("[GpuPrefs] GPU type favorited: %s (%s). Auto-select now prefers it.", gpu_id, label or "?")
    return {"ok": True, "favorites": data["favorites"], "blacklist": data["blacklist"]}


def remove_favorite(gpu_id: str) -> dict[str, Any]:
    """Remove a GPU type from favorites."""
    gpu_id = _norm(gpu_id)
    data = load()
    if gpu_id not in data["favorites"]:
        return {"ok": False, "error": f"'{gpu_id}' is not a favorite."}
    data["favorites"].remove(gpu_id)
    save(data)
    logger.info("[GpuPrefs] Favorite removed: %s.", gpu_id)
    return {"ok": True, "favorites": data["favorites"], "blacklist": data["blacklist"]}


def add_blacklist(gpu_id: str, cloud: str, label: str = "", reason: str = "") -> dict[str, Any]:
    """Blacklist one GPU type + cloud pair (removes favorite status defensively)."""
    gpu_id = _norm(gpu_id)
    cloud = str(cloud or "").strip().upper()
    if not gpu_id or cloud not in CLOUDS:
        return {"ok": False, "error": "Need a GPU id and cloud ('COMMUNITY' or 'SECURE')."}
    data = load()
    key = _pair_key(gpu_id, cloud)
    entry = {
        "gpu_id": gpu_id,
        "cloud": cloud,
        "label": str(label or "").strip(),
        "reason": str(reason or "").strip() or "Repeatedly problematic (user decision)",
        "added_ts": time.time(),
    }
    data["blacklist"][key] = entry
    # Defensive: a fully-blacklisted type can no longer be a favorite.
    if gpu_id in data["favorites"] and gpu_fully_blacklisted(gpu_id):
        data["favorites"].remove(gpu_id)
        logger.info("[GpuPrefs] GPU %s is now blacklisted on BOTH clouds — removed from favorites.", gpu_id)
    save(data)
    logger.info("[GpuPrefs] Blacklisted pair: %s on %s (%s). The deploy ladder will never attempt it.", gpu_id, cloud, entry["reason"])
    return {"ok": True, "favorites": data["favorites"], "blacklist": data["blacklist"]}


def remove_blacklist(gpu_id: str, cloud: str) -> dict[str, Any]:
    """Remove one GPU type + cloud pair from the blacklist."""
    gpu_id = _norm(gpu_id)
    cloud = str(cloud or "").strip().upper()
    data = load()
    key = _pair_key(gpu_id, cloud)
    if key not in data["blacklist"]:
        return {"ok": False, "error": f"'{key}' is not blacklisted."}
    del data["blacklist"][key]
    save(data)
    logger.info("[GpuPrefs] Blacklist removed: %s on %s.", gpu_id, cloud)
    return {"ok": True, "favorites": data["favorites"], "blacklist": data["blacklist"]}


def prune_unknown(valid_ids: list[str]) -> int:
    """Drop prefs for GPU ids no longer in the live catalog. Returns pruned count."""
    valid = {_norm(v) for v in (valid_ids or []) if _norm(v)}
    if not valid:
        return 0
    data = load()
    before_f = len(data["favorites"])
    before_b = len(data["blacklist"])
    data["favorites"] = [g for g in data["favorites"] if _norm(g) in valid]
    data["blacklist"] = {k: v for k, v in data["blacklist"].items() if _norm(k.split("|", 1)[0]) in valid}
    pruned = (before_f - len(data["favorites"])) + (before_b - len(data["blacklist"]))
    if pruned:
        save(data)
        logger.info("[GpuPrefs] Pruned %d stale pref(s) for GPU ids no longer in the catalog.", pruned)
    return pruned

"""GPU blacklist + boot-failure threshold — USER-OWNED GPU selection preferences.

The user reports some GPU types / clouds give unstable pods (slow ComfyUI or
model downloads). This module stores the user's own settings:

- BLACKLIST: per (GPU TYPE + CLOUD) PAIR (e.g. "NVIDIA GeForce RTX 3090" on
  "COMMUNITY"). The deploy ladder NEVER attempts a blacklisted pair. The same
  GPU type on the other cloud stays allowed (user decision 2026-09-24).
- BOOT-FAILURE THRESHOLD: a pod session is a BOOT FAILURE when its whole
  startup (deploy -> ComfyUI ready) took longer than this. USER-OWNED, editable
  in the UI. Two consecutive boot failures put a pair on an automatic cooldown
  (backend/gpu_cooldowns.py).

FAVORITES WERE REMOVED (2026-09-27, user mandate): GPU auto-selection is now
driven entirely by the measured performance ratio in backend/gpu_stats.py
(proven pairs first, untested pairs cheapest-first, poor pairs last). A stored
"favorites" key from an older version is dropped on load.

Both remaining settings are USER-ONLY: the AI agent can never add/remove entries
and never picks GPUs at all (user mandate 2026-08-31). Nothing here kills or
terminates pods — this only reorders/skips deploy ATTEMPTS (AGENTS.md 5a).

Storage: ONE JSON file next to the exe (the ONE data store).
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
RUNPOD_CLOUDS = ("COMMUNITY", "SECURE")
VALID_CLOUDS = ("COMMUNITY", "SECURE", "MODAL", "RUNPOD_SERVERLESS", "VAST")
CLOUDS = RUNPOD_CLOUDS


def _prefs_path() -> Path:
    """Locate the prefs file in the ONE data store (user mandate 2026-09-25)."""
    from backend.data_paths import data_file
    return data_file(PREFS_FILENAME)


def _empty_store() -> dict[str, Any]:
    # blacklist: dict keyed "<gpu id>|<CLOUD>" -> entry. added_ts kept for the
    # UI tooltip. boot_failure_threshold_s (user request 2026-09-24): a pod
    # session is a BOOT FAILURE when its whole startup (deploy -> ComfyUI ready)
    # took longer than this. USER-OWNED, editable in the UI. Two consecutive
    # boot failures put a pair on an automatic cooldown (backend/gpu_cooldowns.py).
    return {
        "blacklist": {},
        "boot_failure_threshold_s": 180.0,
        # VIDEO pods: own limit, 240 s (4 min) for video jobs; images stay 180 s (3 min).
        "boot_failure_threshold_video_s": 240.0,
        "max_price_hr_image": 0.0,
        "max_price_hr_video": 0.0,
        "provider_max_price_hr": {},
        "explore_new_gpus": False,
        "auto_retry_failed_boots": False,
    }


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
        if not isinstance(base.get("blacklist"), dict):
            base["blacklist"] = {}
        # MIGRATION (2026-09-27): the favorites list was removed — drop the
        # stored key once and persist the cleanup so it never comes back.
        if "favorites" in base:
            dropped = base.pop("favorites")
            logger.info(
                "[GpuPrefs] Removed the retired GPU favorites list (%d entr(y/ies)) — "
                "auto-selection now uses the measured performance ratio.",
                len(dropped) if isinstance(dropped, list) else 0,
            )
            save(base)
        # MIGRATION (2026-11-28): the single max_price_hr cap was SPLIT into an
        # image cap and a video cap. Carry the old value into BOTH so the user's
        # current cap is preserved until they set the two independently.
        if "max_price_hr" in data:
            try:
                _legacy_cap = float(data.get("max_price_hr") or 0.0)
            except (TypeError, ValueError):
                _legacy_cap = 0.0
            if "max_price_hr_image" not in data:
                base["max_price_hr_image"] = _legacy_cap
            if "max_price_hr_video" not in data:
                base["max_price_hr_video"] = _legacy_cap
            base.pop("max_price_hr", None)
            logger.info(
                "[GpuPrefs] Split the price cap into image + video: carried $%.2f/hr into both (set them independently in the GPU panel).",
                _legacy_cap,
            )
            save(base)
        # MIGRATION (2026-12-20): separate VIDEO boot limit. Older files get 240 s.
        if "boot_failure_threshold_video_s" not in data:
            base["boot_failure_threshold_video_s"] = 240.0
            logger.info("[GpuPrefs] Added the video boot limit (240 s) to the stored preferences; images keep %.0f s.",
                        float(base.get("boot_failure_threshold_s") or 180.0))
            save(base)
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
            "[GpuPrefs] Saved: %d blacklisted GPU/cloud pair(s) -> %s",
            len(data.get("blacklist", {})), path,
        )
    except OSError as exc:
        logger.error("[GpuPrefs] Could not write %s: %s", path, exc)


def _norm(gpu_id: str) -> str:
    return str(gpu_id or "").strip()


def _pair_key(gpu_id: str, cloud: str) -> str:
    return f"{_norm(gpu_id)}|{str(cloud or '').strip().upper()}"


def explore_new_gpus() -> bool:
    """Whether to race GPUs with zero or the fewest prior runs first."""
    return bool(load().get("explore_new_gpus", False))


def set_explore_new_gpus(enabled: bool) -> dict[str, Any]:
    """Enable or disable the explore-new-GPUs ranking mode."""
    data = load()
    data["explore_new_gpus"] = bool(enabled)
    save(data)
    logger.info("[GpuPrefs] Explore new / least-used GPUs set to %s.", "ON" if data["explore_new_gpus"] else "OFF")
    return {"ok": True, "explore_new_gpus": data["explore_new_gpus"]}


def auto_retry_failed_boots() -> bool:
    """Whether to automatically retry launching up to 2 times if a pod fails to boot."""
    return bool(load().get("auto_retry_failed_boots", False))


def set_auto_retry_failed_boots(enabled: bool) -> dict[str, Any]:
    """Enable or disable automatic retry on failed pod boots."""
    data = load()
    data["auto_retry_failed_boots"] = bool(enabled)
    save(data)
    logger.info("[GpuPrefs] Automatically retry failed boots set to %s.", "ON" if data["auto_retry_failed_boots"] else "OFF")
    return {"ok": True, "auto_retry_failed_boots": data["auto_retry_failed_boots"]}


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


def boot_failure_threshold_video_s() -> float:
    """Boot-failure threshold for VIDEO pods in seconds (default 240 s). USER-OWNED."""
    data = load()
    try:
        val = float(data.get("boot_failure_threshold_video_s") or 240.0)
    except (TypeError, ValueError):
        val = 240.0
    return min(max(val, 60.0), 7200.0)


def set_boot_failure_threshold_video_s(seconds: float) -> dict[str, Any]:
    """Store the user's VIDEO boot-failure threshold (seconds)."""
    try:
        seconds = float(seconds)
    except (TypeError, ValueError):
        return {"ok": False, "error": "Threshold must be a number of seconds."}
    if seconds < 60.0 or seconds > 7200.0:
        return {"ok": False, "error": "Threshold must be between 60 s (1 min) and 7200 s (2 h)."}
    data = load()
    data["boot_failure_threshold_video_s"] = seconds
    save(data)
    logger.info("[GpuPrefs] Video boot-failure threshold set to %.0f s (%.1f min).", seconds, seconds / 60.0)
    return {"ok": True, "boot_failure_threshold_video_s": seconds}


def max_price_hr(media: str = "image", provider: str = "runpod_pod") -> float:
    """The user's maximum allowed price per pod hour for ONE medium & provider (0 = no cap)."""
    m_key = "video" if str(media or "").strip().lower().startswith("vid") else "image"
    prov = str(provider or "runpod_pod").strip().lower() or "runpod_pod"
    data = load()
    try:
        if prov == "runpod_pod":
            raw = data.get(f"max_price_hr_{m_key}")
        else:
            raw = ((data.get("provider_max_price_hr") or {}).get(prov) or {}).get(m_key, 0.0)
        val = float(raw or 0.0)
    except (TypeError, ValueError):
        val = 0.0
    if val <= 0:
        return 0.0
    return min(val, 100.0)


def set_max_price_hr(value: float, media: str = "image", provider: str = "runpod_pod") -> dict[str, Any]:
    """Store the user's maximum price per pod hour for ONE medium & provider (0 disables it)."""
    m_key = "video" if str(media or "").strip().lower().startswith("vid") else "image"
    key = f"max_price_hr_{m_key}"
    prov = str(provider or "runpod_pod").strip().lower() or "runpod_pod"
    try:
        value = float(value)
    except (TypeError, ValueError):
        return {"ok": False, "error": "The price cap must be a number of dollars per hour (0 = no cap)."}
    if value < 0.0 or value > 100.0:
        return {"ok": False, "error": "The price cap must be between $0 (no cap) and $100 per hour."}
    data = load()
    if prov == "runpod_pod":
        data[key] = value
    else:
        pmap = data.setdefault("provider_max_price_hr", {})
        pdict = pmap.setdefault(prov, {})
        pdict[m_key] = value
    save(data)
    if value > 0:
        logger.info("[GpuPrefs] Price guard set (%s): no GPU above $%.2f/hr will be attempted for %s jobs.", prov, value, m_key)
    else:
        logger.info("[GpuPrefs] Price guard OFF (%s, no per-hour cap) for %s jobs.", prov, m_key)
    return {"ok": True, key: value, "media": m_key, "provider": prov}


def blacklisted_pairs() -> set[str]:
    """Return the set of blacklisted '<gpu id>|<CLOUD>' pair keys."""
    return set(load().get("blacklist", {}).keys())


def is_pair_blacklisted(gpu_id: str, cloud: str) -> bool:
    """True when this exact GPU type + cloud pair is blacklisted."""
    return _pair_key(gpu_id, cloud) in blacklisted_pairs()


def gpu_fully_blacklisted(gpu_id: str, clouds: tuple[str, ...] | list[str] = RUNPOD_CLOUDS) -> bool:
    """True when ALL specified clouds are blacklisted for this GPU type."""
    keys = blacklisted_pairs()
    cl_list = list(clouds) if clouds else list(RUNPOD_CLOUDS)
    return all(_pair_key(gpu_id, c) in keys for c in cl_list)


def add_blacklist(gpu_id: str, cloud: str, label: str = "", reason: str = "") -> dict[str, Any]:
    """Blacklist one GPU type + cloud pair (the deploy ladder never attempts it)."""
    gpu_id = _norm(gpu_id)
    cloud = str(cloud or "").strip().upper()
    if not gpu_id or cloud not in VALID_CLOUDS:
        return {"ok": False, "error": f"Need a GPU id and valid cloud ({', '.join(VALID_CLOUDS)})."}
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
    save(data)
    logger.info("[GpuPrefs] Blacklisted pair: %s on %s (%s). The deploy ladder will never attempt it.", gpu_id, cloud, entry["reason"])
    return {"ok": True, "blacklist": data["blacklist"]}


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
    return {"ok": True, "blacklist": data["blacklist"]}


def prune_unknown(valid_ids: list[str], clouds: tuple[str, ...] | list[str] | None = None) -> int:
    """Drop blacklist entries for GPU ids no longer in that provider's live catalog (scoped by cloud)."""
    valid = {_norm(v) for v in (valid_ids or []) if _norm(v)}
    if not valid:
        return 0
    scope = {str(c).strip().upper() for c in clouds} if clouds else set(RUNPOD_CLOUDS)
    data = load()
    before_b = len(data["blacklist"])
    kept = {}
    for k, v in data["blacklist"].items():
        gid, cl = (k.split("|", 1) + [""])[:2]
        if cl.strip().upper() in scope and _norm(gid) not in valid:
            continue
        kept[k] = v
    data["blacklist"] = kept
    pruned = before_b - len(data["blacklist"])
    if pruned:
        save(data)
        logger.info("[GpuPrefs] Pruned %d stale blacklist entr(y/ies) for GPU ids no longer in the catalog.", pruned)
    return pruned

"""GPU reliability stats — DIAGNOSTICS ONLY (2026-09-24, user-approved).

Tracks, per (GPU type + cloud) pair, how pods actually behaved:
  launches        pods deployed on this pair
  boot_seconds    the ComfyUI-ready boot time of the last pod (rolling list, max 20)
  stalls          stall-popup relay events seen while a pod ran on this pair
  generations_ok  generations that produced an image
  generations_bad generations that failed
  last_used_ts    when this pair was last deployed

HARD RULES (AGENTS.md 5a): this module NEVER kills, terminates, or throttles
anything and NO code reads these numbers to make decisions. The numbers exist
so the USER can decide which GPU types to favorite or blacklist. The AI agent
never sees raw stats (blindfold rule) — only the snapshot's one informational
line about the user's favorites/blacklist mentions they exist.

Storage: ONE JSON file next to the exe (same pattern as stall_history.json).
All log messages are prefixed [GpuStats] and written in plain English.
"""
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("gpu_stats")

STATS_FILENAME = "gpu_stats.json"
MAX_BOOT_SAMPLES = 20  # rolling window of boot times kept per pair


def _stats_path() -> Path:
    """Locate the stats file in the ONE data store (user mandate 2026-09-25)."""
    from backend.data_paths import data_file
    return data_file(STATS_FILENAME)


def _empty_store() -> dict[str, Any]:
    return {"pairs": {}}


def load() -> dict[str, Any]:
    """Read the stats file; return an empty store if missing/corrupt."""
    path = _stats_path()
    if not path.exists():
        return _empty_store()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return _empty_store()
        if not isinstance(data.get("pairs"), dict):
            data["pairs"] = {}
        return data
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("[GpuStats] Could not read %s (%s) — starting empty.", path, exc)
        return _empty_store()


def save(data: dict[str, Any]) -> None:
    """Write the stats store to disk (write temp file, then rename)."""
    path = _stats_path()
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        logger.error("[GpuStats] Could not write %s: %s", path, exc)


def _key(gpu_id: str, cloud: str) -> str:
    return f"{str(gpu_id or '').strip()}|{str(cloud or '').strip().upper()}"


def _pair(data: dict[str, Any], key: str) -> dict[str, Any]:
    pairs = data.setdefault("pairs", {})
    if key not in pairs or not isinstance(pairs[key], dict):
        pairs[key] = {
            "gpu_id": key.split("|", 1)[0],
            "cloud": key.split("|", 1)[1] if "|" in key else "",
            "launches": 0,
            "boot_seconds": [],
            "stalls": 0,
            "generations_ok": 0,
            "generations_bad": 0,
            "boot_failures": 0,
            "last_used_ts": 0.0,
        }
    p = pairs[key]
    p.setdefault("boot_seconds", [])
    p.setdefault("boot_failures", 0)
    return p


def record_boot_failure(gpu_id: str, cloud: str, boot_seconds: float | None) -> None:
    """BOOT FAILURE (2026-09-24, user-approved definition): the pod's ENTIRE
    startup (deploy -> ComfyUI ready) took longer than the user's threshold,
    or it never became ready (boot_seconds=None). Counted against the pair so
    the USER can see which GPUs are bad at fast startups; backend/gpu_cooldowns.py
    consumes the same outcome to run the automatic cooldown. Stats module stays
    diagnostics-only — the DECISION lives in the cooldown module."""
    key = _key(gpu_id, cloud)
    data = load()
    p = _pair(data, key)
    p["boot_failures"] += 1
    p["last_used_ts"] = time.time()
    save(data)
    if boot_seconds is None:
        logger.info("[GpuStats] BOOT FAILURE recorded: %s (%s) — ComfyUI never became ready. %d failure(s) on this pair.",
                    p.get("label") or key, cloud, p["boot_failures"])
    else:
        logger.info("[GpuStats] BOOT FAILURE recorded: %s (%s) — startup took %.0f s (over the user's threshold). %d failure(s) on this pair.",
                    p.get("label") or key, cloud, boot_seconds, p["boot_failures"])


def record_launch(gpu_id: str, cloud: str, label: str = "") -> None:
    """Called when a pod is successfully deployed on this GPU + cloud pair."""
    key = _key(gpu_id, cloud)
    data = load()
    p = _pair(data, key)
    p["launches"] += 1
    p["last_used_ts"] = time.time()
    if label:
        p.setdefault("label", label)
    save(data)
    logger.info("[GpuStats] Pod launched: %s (%s) — %d launch(es) recorded on this pair.",
                label or key, cloud, p["launches"])


def record_boot(gpu_id: str, cloud: str, boot_seconds: float) -> None:
    """Called when ComfyUI becomes ready; boot_seconds = time from deploy to ready."""
    key = _key(gpu_id, cloud)
    if boot_seconds is None or boot_seconds <= 0:
        return
    data = load()
    p = _pair(data, key)
    boots = p["boot_seconds"]
    boots.append(round(float(boot_seconds), 1))
    del boots[:-MAX_BOOT_SAMPLES]
    p["last_used_ts"] = time.time()
    save(data)
    logger.info("[GpuStats] Boot time recorded: %s (%s) ready in %.1f s (last %d boot sample(s), avg %.1f s).",
                p.get("label") or key, cloud, boot_seconds, len(boots),
                sum(boots) / len(boots) if boots else 0.0)


def record_stall(gpu_id: str, cloud: str) -> None:
    """Called on each stall relay event while a pod runs on this pair."""
    key = _key(gpu_id, cloud)
    data = load()
    p = _pair(data, key)
    p["stalls"] += 1
    p["last_used_ts"] = time.time()
    save(data)
    logger.info("[GpuStats] Stall event recorded: %s (%s) — %d stall(s) on this pair.",
                p.get("label") or key, cloud, p["stalls"])


def record_generation(gpu_id: str, cloud: str, ok: bool) -> None:
    """Called when a generation finishes (ok=True image saved, ok=False failed)."""
    key = _key(gpu_id, cloud)
    data = load()
    p = _pair(data, key)
    if ok:
        p["generations_ok"] += 1
    else:
        p["generations_bad"] += 1
    p["last_used_ts"] = time.time()
    save(data)


def is_trusted_pair(gpu_id: str, cloud: str) -> bool:
    """A pair is TRUSTED (high-performing) when it has >= 5 successful boots
    AND a success:failure ratio >= 2 (zero failures counts as infinite).

    USER DEFINITION (2026-09-26): used ONLY to decide whether a download stall
    should be blamed on the URL (see backend/stall_history.py). This is NOT a
    stall threshold and it never kills or throttles anything (AGENTS.md 5a).
    """
    key = _key(gpu_id, cloud)
    p = load().get("pairs", {}).get(key)
    if not isinstance(p, dict):
        return False
    successes = len(p.get("boot_seconds") or [])
    failures = int(p.get("boot_failures") or 0)
    if successes < 5:
        return False
    if failures == 0:
        return True
    return (successes / failures) >= 2.0


def summary() -> list[dict[str, Any]]:
    """Plain-English rows for the GPU Reliability card (the frontend renders these)."""
    data = load()
    rows = []
    for key, p in data.get("pairs", {}).items():
        boots = p.get("boot_seconds") or []
        gpu_id, cloud = key.split("|", 1) if "|" in key else (key, "")
        rows.append({
            "gpu_id": gpu_id,
            "cloud": cloud,
            "label": p.get("label") or gpu_id,
            "launches": p.get("launches", 0),
            "boot_samples": len(boots),
            "avg_boot_s": round(sum(boots) / len(boots), 1) if boots else None,
            "last_boot_s": boots[-1] if boots else None,
            "stalls": p.get("stalls", 0),
            "generations_ok": p.get("generations_ok", 0),
            "generations_bad": p.get("generations_bad", 0),
            # ERROR vs FAILURE (user request 2026-09-24): "errors" is the
            # renamed generation-failure count (an error threw and saved no
            # image); "boot_failures" counts pods whose ENTIRE startup was
            # slower than the user's threshold (or never ready).
            "errors": p.get("generations_bad", 0),
            "boot_failures": p.get("boot_failures", 0),
            "last_used_ts": p.get("last_used_ts", 0.0),
        })
    rows.sort(key=lambda r: r["last_used_ts"], reverse=True)
    return rows

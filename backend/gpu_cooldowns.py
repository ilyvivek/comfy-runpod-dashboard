"""GPU boot-failure cooldowns — AUTOMATIC, TEMPORARY pair skipping (2026-09-24).

The user wants auto-selection to rotate away from GPU+cloud pairs that
repeatedly take too long to start a pod, so more pairs get tried and real
trends accumulate. Rules (user decisions 2026-09-24):

- A FAILURE = the pod's ENTIRE startup (deploy -> ComfyUI HTTP 200) took longer
  than the user's boot-failure threshold (default 180 s, user-owned, stored in
  gpu_preferences.json), OR the pod never became ready at all.
- 2 CONSECUTIVE failures -> cooldown starts at BASE 30 minutes.
- Each REPEAT trigger (2 more consecutive failures after a cooldown ends)
  DOUBLES the duration (60, 120, ... capped at 24 h).
- ANY success resets the streak AND the escalation level to base.

HARD RULES (AGENTS.md 5a): this module NEVER kills, terminates, or throttles
pods. It only answers "is this pair on cooldown?" — the deploy ladder and the
agent's auto-pick use that to REORDER/SKIP deploy ATTEMPTS, exactly like the
user's blacklist (which stays USER-OWNED and separate). The USER's MANUAL GPU
PICK ALWAYS BYPASSES the cooldown (loud warning logged when it does).
Cooldowns are visible in the GPU Reliability panel and clearable by the user.

The AI agent can never see or change cooldowns (blindfold rule, 2026-08-31).

Storage: ONE JSON file next to the exe (same pattern as gpu_stats.json).
All log messages are prefixed [GpuCooldown] and written in plain English.
"""
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("gpu_cooldowns")

COOLDOWNS_FILENAME = "gpu_cooldowns.json"
FAILURES_TO_TRIGGER = 2          # consecutive failures needed to start a cooldown
BASE_COOLDOWN_S = 30 * 60        # 30 minutes
MAX_COOLDOWN_S = 24 * 60 * 60    # 24 hours hard cap — a pair can always come back


def _cooldowns_path() -> Path:
    """Locate the cooldowns file in the ONE data store (user mandate 2026-09-25)."""
    from backend.data_paths import data_file
    return data_file(COOLDOWNS_FILENAME)


def _empty_store() -> dict[str, Any]:
    return {"pairs": {}}


def load() -> dict[str, Any]:
    """Read the cooldowns file; return an empty store if missing/corrupt."""
    path = _cooldowns_path()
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
        logger.warning("[GpuCooldown] Could not read %s (%s) — starting empty.", path, exc)
        return _empty_store()


def save(data: dict[str, Any]) -> None:
    """Write the cooldowns store to disk (write temp file, then rename)."""
    path = _cooldowns_path()
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        logger.error("[GpuCooldown] Could not write %s: %s", path, exc)


def _key(gpu_id: str, cloud: str) -> str:
    return f"{str(gpu_id or '').strip()}|{str(cloud or '').strip().upper()}"


def _pair(data: dict[str, Any], key: str) -> dict[str, Any]:
    pairs = data.setdefault("pairs", {})
    if key not in pairs or not isinstance(pairs[key], dict):
        pairs[key] = {
            "streak": 0,             # consecutive failures right now
            "level": 0,              # how many times a cooldown already fired (doubles duration)
            "cooldown_until_ts": 0.0,
            "last_reason": "",
            "manual": False,         # True while a USER-set cooldown is active
        }
    p = pairs[key]
    p.setdefault("streak", 0)
    p.setdefault("level", 0)
    p.setdefault("cooldown_until_ts", 0.0)
    p.setdefault("last_reason", "")
    p.setdefault("manual", False)
    # A manual cooldown that has run out stops being manual (lazy expiry).
    if p["manual"] and float(p["cooldown_until_ts"] or 0.0) <= time.time():
        p["manual"] = False
        p["cooldown_until_ts"] = 0.0
        p["last_reason"] = ""
    return p


def _duration_for_level(level: int) -> float:
    """Base 30 min doubled per repeat level, capped at 24 h."""
    duration = float(BASE_COOLDOWN_S) * (2 ** max(0, int(level)))
    return min(duration, float(MAX_COOLDOWN_S))


def recent_failure_streak(gpu_id: str, cloud: str) -> int:
    """Return consecutive boot-failure count for this GPU+cloud pair (0 if none)."""
    if not str(cloud or "").strip():
        return 0
    data = load()
    p = (data.get("pairs") or {}).get(_key(gpu_id, cloud))
    if not isinstance(p, dict):
        return 0
    return int(p.get("streak") or 0)


def record_outcome(gpu_id: str, cloud: str, ok: bool, reason: str = "") -> None:
    """Record one boot outcome for this GPU+cloud pair and run the cooldown
    state machine (streaks, escalation, resets — see the module docstring)."""
    # WHERE-TO-GENERATE (2026-12-15): non-RunPod providers have no cloud
    # (SECURE/COMMUNITY) — their sessions must never pollute RunPod GPU stats.
    if not str(cloud or "").strip():
        return
    key = _key(gpu_id, cloud)
    data = load()
    p = _pair(data, key)
    # A USER-set (manual) cooldown must survive boot outcomes — only the user's
    # clear/reset or the timer's own expiry ends it (2026-11-28: a boot success
    # on the same pair silently wiped a just-set manual cooldown).
    manual_active = bool(p.get("manual"))
    if ok:
        if p["streak"] or p["level"] or p["cooldown_until_ts"]:
            logger.info(
                "[GpuCooldown] SUCCESS on %s — streak reset to 0, escalation level reset to base.",
                key,
            )
        p["streak"] = 0
        p["level"] = 0
        if manual_active:
            logger.info(
                "[GpuCooldown] Boot SUCCESS on %s — the USER's manual cooldown stays active until %s.",
                key, time.strftime("%H:%M:%S", time.localtime(p["cooldown_until_ts"])),
            )
        else:
            p["cooldown_until_ts"] = 0.0
            p["last_reason"] = ""
    else:
        p["streak"] += 1
        if not manual_active:
            p["last_reason"] = str(reason or "").strip() or "startup too slow"
        if p["streak"] >= FAILURES_TO_TRIGGER and time.time() >= p["cooldown_until_ts"]:
            duration = _duration_for_level(p["level"])
            until = time.time() + duration
            logger.warning(
                "[GpuCooldown] FAILURE %d/%d on %s (%s) — COOLDOWN STARTED: %.0f min (repeat level %d, cap 24 h). "
                "Auto-select will skip this pair until %s; the user's manual pick still bypasses it.",
                p["streak"], FAILURES_TO_TRIGGER, key, p["last_reason"],
                duration / 60.0, p["level"],
                time.strftime("%H:%M:%S", time.localtime(until)),
            )
            p["cooldown_until_ts"] = until
            p["streak"] = 0          # fresh streak when the cooldown ends
            p["level"] += 1          # next trigger doubles the duration
        else:
            logger.info(
                "[GpuCooldown] Boot failure %d/%d recorded on %s (%s).",
                p["streak"], FAILURES_TO_TRIGGER, key, p["last_reason"],
            )
    save(data)


def remaining_s(gpu_id: str, cloud: str) -> float:
    """Seconds left on this pair's cooldown (0 when not cooling)."""
    key = _key(gpu_id, cloud)
    p = load()["pairs"].get(key)
    if not p:
        return 0.0
    left = float(p.get("cooldown_until_ts") or 0.0) - time.time()
    return max(0.0, left)


def active() -> dict[str, float]:
    """All pairs currently on cooldown: {pair_key: seconds_remaining}."""
    data = load()
    now = time.time()
    out: dict[str, float] = {}
    for key, p in data.get("pairs", {}).items():
        left = float(p.get("cooldown_until_ts") or 0.0) - now
        if left > 0:
            out[key] = left
    return out


def clear(gpu_id: str, cloud: str) -> dict[str, Any]:
    """User-initiated clear of one pair's cooldown + counters."""
    key = _key(gpu_id, cloud)
    data = load()
    if key in data.get("pairs", {}):
        del data["pairs"][key]
        save(data)
        logger.info("[GpuCooldown] Cooldown cleared by the user for %s.", key)
        return {"ok": True}
    return {"ok": False, "error": f"'{key}' has no cooldown entry."}


def set_manual(gpu_id: str, cloud: str, seconds: float) -> dict[str, Any]:
    """Set a MANUAL cooldown on one pair (user request 2026-09-28, Mods_to_make.md
    line 13). The pair is skipped by auto-selection until the timer expires; the
    user's manual pick still bypasses it. USER-ONLY — the AI can never call this.
    `seconds` is clamped to 1 minute .. 24 hours."""
    key = _key(gpu_id, cloud)
    secs = max(60.0, min(float(seconds or 0), float(MAX_COOLDOWN_S)))
    data = load()
    p = _pair(data, key)
    until = time.time() + secs
    p["cooldown_until_ts"] = until
    p["last_reason"] = "manual cooldown (user)"
    p["manual"] = True
    save(data)
    logger.warning(
        "[GpuCooldown] MANUAL cooldown set by the user for %s: %.0f min (until %s). "
        "Auto-select will skip this pair; the user's manual pick still bypasses it.",
        key, secs / 60.0, time.strftime("%H:%M:%S", time.localtime(until)),
    )
    return {"ok": True, "cooldown_until_ts": until, "seconds": secs}


def reset() -> dict[str, Any]:
    """Wipe ALL cooldowns + streaks (user action — start fresh).

    Called together with the GPU performance reset so a fresh start is truly
    fresh: no pair is skipped for a cooldown that was earned from the old data.
    The old file is backed up first. USER-ONLY — the AI can never call this.
    """
    path = _cooldowns_path()
    backup_name = ""
    try:
        if path.exists():
            backup = path.with_name(path.name + f".bak-{time.strftime('%Y%m%d-%H%M%S')}")
            path.replace(backup)
            backup_name = backup.name
    except OSError as exc:
        logger.warning("[GpuCooldown] Could not back up %s before reset (%s) — continuing.", path, exc)
    save(_empty_store())
    logger.warning(
        "[GpuCooldown] GPU cooldowns RESET by the user — all cooldowns and streaks cleared%s.",
        f" (backup: {backup_name})" if backup_name else "",
    )
    return {"ok": True, "backup": backup_name}


def prune_unknown(valid_ids: list[str], clouds: tuple[str, ...] | list[str] | None = None) -> int:
    """Drop cooldown entries for GPU ids no longer in that provider's live catalog."""
    valid = {str(v).strip() for v in (valid_ids or []) if str(v).strip()}
    if not valid:
        return 0
    scope = {str(c).strip().upper() for c in clouds} if clouds else {"COMMUNITY", "SECURE"}
    data = load()
    before = len(data.get("pairs", {}))
    kept = {}
    for k, v in data.get("pairs", {}).items():
        gid, cl = (str(k).split("|", 1) + [""])[:2]
        if cl.strip().upper() in scope and gid.strip() not in valid:
            continue
        kept[k] = v
    data["pairs"] = kept
    pruned = before - len(data.get("pairs", {}))
    if pruned:
        save(data)
        logger.info("[GpuCooldown] Pruned %d stale cooldown entry(ies) for GPU ids no longer in the catalog.", pruned)
    return pruned

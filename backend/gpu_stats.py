"""GPU reliability stats — the numbers that DRIVE GPU auto-selection (2026-09-27).

Tracks, per (GPU type + cloud) pair, how pods actually behaved:
  launches        pods deployed on this pair
  boots_ok        cumulative count of pods that reached ComfyUI-ready
  boot_seconds    the ComfyUI-ready boot time of the last pod (rolling list, max 20)
  boot_seconds_total  cumulative sum of ALL recorded boot times (for the average)
  stalls          stall-popup relay events seen while a pod ran on this pair
  generations_ok  generations that produced an image
  generations_bad generations that failed
  boot_failures   startups slower than the user's threshold, or never ready
  last_used_ts    when this pair was last deployed

GPU PERFORMANCE SCORE (2026-09-27, user mandate; REVISED 2026-09-27): the app
ranks every pair by ONE score — the ADD-ONE SMOOTHED BOOT SUCCESS RATE
(successes = boots_ok, failures = boot_failures):
    score = (boots_ok + 1) / (boots_ok + boot_failures + 2)
0 boots = 0.50 (the neutral "unknown" baseline); successes == failures = 0.50;
successes > failures is ALWAYS > 0.50; failures leading is < 0.50. Every boot
counts immediately (no minimum sample). The metric is deliberately BOOT-ONLY: a
good bootup is what the GPU/node controls, and a failure AFTER bootup is an
app-side issue to fix, not a GPU probability. DEFINITIONS: a "success" is a
successful BOOT (ComfyUI ready within the user's 3-minute threshold); a
"generation" is one produced image (tracked separately, never in the score).
The deploy ladder, the agent auto-pick, the frontend dropdown, and the
stall-history trust gate all read the SAME helpers below, so they can never
drift apart. The user's favorites list was REMOVED.

ORDERING (cost-aware + time-aware, passive exploration): highest
(score - COST_WEIGHT * effective_price) first, cheapest as the tie-break, where
effective_price scales the listed $/hr by the pair's average BOOT time relative
to REFERENCE_BOOT_S (120 s). So the cheapest GPU wins at equal reliability, a
pricier GPU must be measurably MORE reliable to justify its cost, and a
slow-booting GPU is charged more for the extra minutes it bills. Untested GPUs
sit at the neutral 0.5 with factor 1.0 and are therefore explored
cheapest-first.

HARD RULES (AGENTS.md 5a): this module NEVER kills, terminates, or throttles
anything. The score only REORDERS deploy attempts — it is NOT a stall threshold
and it never terminates a pod. The AI agent never sees raw stats (blindfold).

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
            "boots_ok": 0,
            "boot_seconds": [],
            "boot_seconds_total": 0.0,
            "stalls": 0,
            "generations_ok": 0,
            "generations_bad": 0,
            "boot_failures": 0,
            "last_used_ts": 0.0,
        }
    p = pairs[key]
    p.setdefault("boot_seconds", [])
    p.setdefault("boot_failures", 0)
    # BACKFILL (2026-09-27): older rows have no cumulative boots_ok counter —
    # seed it from the boot-time samples so the Wilson score works immediately.
    if "boots_ok" not in p:
        p["boots_ok"] = len(p.get("boot_seconds") or [])
    # BACKFILL (2026-09-27, boot-time cost): older rows have no cumulative
    # boot-time total — seed it from the rolling samples so the average boot
    # time (and the time-aware cost) works immediately. Historical data only
    # holds the last MAX_BOOT_SAMPLES boots; the cumulative average becomes
    # fully accurate as new boots are recorded.
    if "boot_seconds_total" not in p:
        p["boot_seconds_total"] = round(sum(float(x) for x in (p.get("boot_seconds") or [])), 1)
    return p


def record_boot_failure(gpu_id: str, cloud: str, boot_seconds: float | None) -> None:
    """BOOT FAILURE (2026-09-24, user-approved definition): the pod's ENTIRE
    startup (deploy -> ComfyUI ready) took longer than the user's threshold,
    or it never became ready (boot_seconds=None). Counted against the pair so
    the USER can see which GPUs are bad at fast startups; backend/gpu_cooldowns.py
    consumes the same outcome to run the automatic cooldown. Stats module stays
    diagnostics-only — the DECISION lives in the cooldown module."""
    # WHERE-TO-GENERATE (2026-12-15): non-RunPod providers have no cloud
    # (SECURE/COMMUNITY) — their sessions must never pollute RunPod GPU stats.
    if not str(cloud or "").strip():
        return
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
    # WHERE-TO-GENERATE (2026-12-15): non-RunPod providers have no cloud
    # (SECURE/COMMUNITY) — their sessions must never pollute RunPod GPU stats.
    if not str(cloud or "").strip():
        return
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
    # WHERE-TO-GENERATE (2026-12-15): non-RunPod providers have no cloud
    # (SECURE/COMMUNITY) — their sessions must never pollute RunPod GPU stats.
    if not str(cloud or "").strip():
        return
    key = _key(gpu_id, cloud)
    if boot_seconds is None or boot_seconds <= 0:
        return
    data = load()
    p = _pair(data, key)
    boots = p["boot_seconds"]
    boots.append(round(float(boot_seconds), 1))
    del boots[:-MAX_BOOT_SAMPLES]
    p["boots_ok"] = int(p.get("boots_ok") or 0) + 1
    # CUMULATIVE boot-time total (2026-09-27): the average boot time used for
    # the time-aware cost is over ALL recorded boots, not just the rolling
    # MAX_BOOT_SAMPLES window kept for display.
    p["boot_seconds_total"] = round(float(p.get("boot_seconds_total") or 0.0) + float(boot_seconds), 1)
    p["last_used_ts"] = time.time()
    save(data)
    logger.info("[GpuStats] Boot time recorded: %s (%s) ready in %.1f s (%d successful boot(s) total, last %d sample(s), avg %.1f s).",
                p.get("label") or key, cloud, boot_seconds, p["boots_ok"], len(boots),
                sum(boots) / len(boots) if boots else 0.0)


def record_stall(gpu_id: str, cloud: str) -> None:
    """Called on each stall relay event while a pod runs on this pair."""
    # WHERE-TO-GENERATE (2026-12-15): non-RunPod providers have no cloud tag — skip.
    if not str(cloud or "").strip():
        return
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
    # WHERE-TO-GENERATE (2026-12-15): non-RunPod providers have no cloud
    # (SECURE/COMMUNITY) — their sessions must never pollute RunPod GPU stats.
    if not str(cloud or "").strip():
        return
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
    AND a Wilson boot-success lower bound >= 0.5 (see wilson_lower below).

    USER DEFINITION (2026-09-26; ALIGNED to the Wilson boot score 2026-09-27):
    used ONLY to decide whether a download stall should be blamed on the URL
    (see backend/stall_history.py). This is NOT a stall threshold and it never
    kills or throttles anything (AGENTS.md 5a).
    """
    successes, failures = _pair_counts(gpu_id, cloud)
    if successes < 5:
        return False
    return wilson_lower(successes, failures) >= 0.5


# ---------------------------------------------------------------------------
# GPU PERFORMANCE SCORE (2026-09-27, user mandate; REVISED 2026-09-27) — the ONE
# shared definition the whole app uses to rank GPUs. See the module docstring.
#
#   score = ADD-ONE SMOOTHED BOOT SUCCESS RATE
#     successes = boots_ok       (pods that reached ComfyUI-ready in time)
#     failures  = boot_failures  (startup over the user's threshold, or never ready)
#     score = (successes + 1) / (successes + failures + 2)
#
# NEUTRAL BASELINE (2026-09-27, user mandate): 0 boots = 0.50 (the "unknown"
# baseline). successes == failures = 0.50; successes > failures is ALWAYS
# > 0.50; failures leading is < 0.50. Every boot counts immediately — there is
# NO minimum sample. This stops a single lucky boot from dominating while still
# letting a reliably-booting GPU rise above the baseline.
#
# COST-AWARE (2026-09-27, user mandate): the ranking value is
#   score - COST_WEIGHT * effective_price
# so a cheaper GPU wins at equal reliability, and a pricier GPU must be
# measurably MORE reliable to justify its cost. Price also breaks exact ties.
#
# WHY THIS FORMULA (replaced the Wilson lower bound 2026-09-27): Wilson is a
# conservative confidence bound, so it punished small samples far too hard
# (4 good boots + 1 failure displayed 38%; a break-even 1/1 displayed 9-10%),
# making reliably-booting GPUs look bad. The add-one smoothed rate is bounded
# 0..1, rises with every success, falls with every failure, and converges to
# the true rate as data grows — intuitive and never harsh.
#
# WHY BOOT-ONLY: a good bootup is what the GPU/node controls. A failure AFTER
# bootup is an app-side issue to fix, not a GPU probability — so generation
# errors are deliberately NOT counted here.
# ---------------------------------------------------------------------------

WILSON_Z = 1.96        # 95% confidence (used ONLY by the stall-history trust gate)
NEUTRAL_SCORE = 0.5    # an untested pair's score (the "unknown" baseline)
COST_WEIGHT = 0.2      # reliability points subtracted per $/hr (cost-aware)
# BOOT-TIME COST (2026-09-27, user mandate): the cost term is time-aware. A
# pair's listed $/hr is scaled by its average boot time relative to this FIXED
# reference (2 min). A pair that boots in REFERENCE_BOOT_S is charged its
# listed price; a pair that boots twice as long is charged twice as much. The
# reference is FIXED (not the fleet average) so undertesting cannot skew it
# toward slow GPUs. BOOT-ONLY: nothing after boot is included.
REFERENCE_BOOT_S = 120.0


def wilson_lower(successes: int, failures: int) -> float:
    """The Wilson score-interval LOWER bound of successes/(successes+failures)
    at 95% confidence. Returns 0.0 when there are no trials (untested)."""
    n = int(successes) + int(failures)
    if n <= 0:
        return 0.0
    p = int(successes) / n
    z2 = WILSON_Z * WILSON_Z
    denom = 1.0 + z2 / n
    centre = p + z2 / (2.0 * n)
    margin = WILSON_Z * ((p * (1.0 - p) / n + z2 / (4.0 * n * n)) ** 0.5)
    return max(0.0, (centre - margin) / denom)


def _pair_counts(gpu_id: str, cloud: str) -> tuple[int, int]:
    """(successful boots, boot failures) for one pair — (0, 0) when unknown."""
    key = _key(gpu_id, cloud)
    p = load().get("pairs", {}).get(key)
    if not isinstance(p, dict):
        return (0, 0)
    s = int(p.get("boots_ok") or len(p.get("boot_seconds") or []))
    f = int(p.get("boot_failures") or 0)
    return (s, f)


def _type_counts(gpu_id: str) -> tuple[int, int]:
    """(successful boots, boot failures) summed over BOTH clouds of a type."""
    gid = str(gpu_id or "").strip()
    s = 0
    f = 0
    for key, p in load().get("pairs", {}).items():
        if not isinstance(p, dict):
            continue
        if key.split("|", 1)[0] != gid:
            continue
        s += int(p.get("boots_ok") or len(p.get("boot_seconds") or []))
        f += int(p.get("boot_failures") or 0)
    return (s, f)


def _score_for(successes: int, failures: int) -> float:
    """The ranking score: the ADD-ONE SMOOTHED BOOT SUCCESS RATE
    (successes + 1) / (successes + failures + 2). 0 boots = 0.50 (neutral);
    successes == failures = 0.50; successes > failures is ALWAYS > 0.50;
    failures leading is < 0.50. Every boot counts (no minimum sample)."""
    s = max(0, int(successes))
    f = max(0, int(failures))
    return (s + 1.0) / (s + f + 2.0)


def pair_score(gpu_id: str, cloud: str) -> float:
    """The (GPU type + cloud) pair's ranking score (see _score_for)."""
    return _score_for(*_pair_counts(gpu_id, cloud))


def type_score(gpu_id: str) -> float:
    """The GPU TYPE's ranking score, aggregating BOTH clouds (see _score_for)."""
    return _score_for(*_type_counts(gpu_id))


def avg_boot_seconds(gpu_id: str, cloud: str) -> float | None:
    """The pair's CUMULATIVE average boot time in seconds (over ALL recorded
    boots, not just the rolling display window), or None when the pair has no
    boot samples yet. Used by the time-aware cost (see effective_price)."""
    key = _key(gpu_id, cloud)
    p = load().get("pairs", {}).get(key)
    if not isinstance(p, dict):
        return None
    count = int(p.get("boots_ok") or len(p.get("boot_seconds") or []))
    if count <= 0:
        return None
    total = float(p.get("boot_seconds_total") or sum(float(x) for x in (p.get("boot_seconds") or [])))
    return total / count


def type_avg_boot_seconds(gpu_id: str) -> float | None:
    """The GPU TYPE's cumulative average boot time (both clouds combined), or
    None when the type has no boot samples yet."""
    gid = str(gpu_id or "").strip()
    total = 0.0
    count = 0
    for key, p in load().get("pairs", {}).items():
        if not isinstance(p, dict) or key.split("|", 1)[0] != gid:
            continue
        c = int(p.get("boots_ok") or len(p.get("boot_seconds") or []))
        if c <= 0:
            continue
        count += c
        total += float(p.get("boot_seconds_total") or sum(float(x) for x in (p.get("boot_seconds") or [])))
    if count <= 0:
        return None
    return total / count


def effective_price(price_per_hour: float, avg_boot_s: float | None) -> float:
    """The time-aware hourly price used for ranking: the listed price scaled by
    the pair's average boot time relative to REFERENCE_BOOT_S. A pair that boots
    in REFERENCE_BOOT_S is charged its listed price; a pair that boots twice as
    long is charged twice as much. An untested pair (no boot samples) is charged
    its listed price (factor 1.0) so cheap unknown GPUs are still explored.
    BOOT-ONLY: nothing after boot (generation, gallery download) is included."""
    p = float(price_per_hour or 0.0)
    if avg_boot_s is None or avg_boot_s <= 0:
        return p
    return p * (float(avg_boot_s) / REFERENCE_BOOT_S)


def score_label(score: float) -> str:
    """Plain-English label for a score (display only — never used to rank)."""
    if score > NEUTRAL_SCORE:
        return "proven"
    if score < NEUTRAL_SCORE:
        return "poor"
    return "untested"


def pair_sort_key(gpu_id: str, cloud: str, price: float) -> tuple:
    """Deploy-ladder ordering key. Cost-aware ranking: highest
    (score - COST_WEIGHT * effective_price) first, cheapest as the tie-break.
    effective_price scales the listed price by the pair's average boot time
    (see effective_price), so a slow-booting GPU is charged more."""
    p = float(price or 0.0)
    eff = effective_price(p, avg_boot_seconds(gpu_id, cloud))
    return (-(pair_score(gpu_id, cloud) - COST_WEIGHT * eff), p)


def type_sort_key(gpu_id: str, price: float) -> tuple:
    """GPU-TYPE ordering key (dropdown + auto-pick): the same cost-aware
    ranking as pair_sort_key, on the type's aggregated score + average boot."""
    p = float(price or 0.0)
    eff = effective_price(p, type_avg_boot_seconds(gpu_id))
    return (-(type_score(gpu_id) - COST_WEIGHT * eff), p)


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
            # CUMULATIVE average (2026-09-27): over ALL recorded boots, not just
            # the rolling display window — this is the value the time-aware cost
            # uses (see avg_boot_seconds / effective_price).
            "avg_boot_s": (round(float(p.get("boot_seconds_total") or sum(boots)) / int(p.get("boots_ok") or len(boots)), 1)
                           if (p.get("boots_ok") or boots) else None),
            "last_boot_s": boots[-1] if boots else None,
            "stalls": p.get("stalls", 0),
            "generations_ok": p.get("generations_ok", 0),
            "generations_bad": p.get("generations_bad", 0),
            # ERROR vs FAILURE (user request 2026-09-24): "errors" is the
            # renamed generation-failure count (an error threw and saved no
            # image); "boot_failures" counts pods whose ENTIRE startup was
            # slower than the user's threshold (or never ready).
            "errors": p.get("generations_bad", 0),
            "boots_ok": int(p.get("boots_ok") or len(boots)),
            "boot_failures": p.get("boot_failures", 0),
            # GPU PERFORMANCE SCORE (2026-09-27): the neutral-baseline score the
            # app now uses to rank GPUs (see pair_score). Shown in the panel.
            "score": round(_score_for(int(p.get("boots_ok") or len(boots)), int(p.get("boot_failures", 0))), 3),
            "score_label": score_label(_score_for(int(p.get("boots_ok") or len(boots)), int(p.get("boot_failures", 0)))),
            "last_used_ts": p.get("last_used_ts", 0.0),
        })
    rows.sort(key=lambda r: r["last_used_ts"], reverse=True)
    return rows


def reset() -> dict[str, Any]:
    """Wipe ALL per-pair reliability stats (user action — start fresh).

    The old file is backed up first (gpu_stats.json.bak-<timestamp>) so nothing
    is lost irrecoverably. After a reset every pair is UNTESTED (no data), so
    auto-selection falls back to cheapest-first exploration until new data
    accumulates. USER-ONLY — the AI can never call this.
    """
    path = _stats_path()
    backup_name = ""
    try:
        if path.exists():
            backup = path.with_name(path.name + f".bak-{time.strftime('%Y%m%d-%H%M%S')}")
            path.replace(backup)
            backup_name = backup.name
    except OSError as exc:
        logger.warning("[GpuStats] Could not back up %s before reset (%s) — continuing.", path, exc)
    save(_empty_store())
    logger.warning(
        "[GpuStats] GPU performance data RESET by the user — all per-pair stats cleared%s. "
        "Every GPU is now UNTESTED (no data), so auto-selection explores cheapest-first until new data arrives.",
        f" (backup: {backup_name})" if backup_name else "",
    )
    return {"ok": True, "backup": backup_name}


def reset_pair(gpu_id: str, cloud: str) -> dict[str, Any]:
    """Wipe ONE (GPU + cloud) pair's reliability stats (user request 2026-09-28,
    Mods_to_make.md line 11). The pair becomes UNTESTED (neutral 0.5) again while
    every other pair keeps its data. USER-ONLY — the AI can never call this."""
    key = _key(gpu_id, cloud)
    data = load()
    pairs = data.get("pairs", {})
    if key not in pairs:
        logger.info("[GpuStats] Per-pair reset requested for %s — no stats existed, nothing to clear.", key)
        return {"ok": True, "cleared": False}
    del pairs[key]
    save(data)
    logger.warning(
        "[GpuStats] Reliability stats RESET by the user for %s — this pair is UNTESTED again "
        "(neutral 0.5); every other pair keeps its data.", key,
    )
    return {"ok": True, "cleared": True}

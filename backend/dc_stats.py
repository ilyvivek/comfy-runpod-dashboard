"""Fast-boot DC + per-(GPU, DC) reliability stats — the fast-boot-ONLY score universe.

WHY A SECOND UNIVERSE (user-approved design 2026-11-29): when Fast Boot Mode is
ON, GPU scoring is tracked INSIDE its own sealed world — per data center (DC)
and per (GPU, DC, cloud) — and NEVER touches the legacy global (GPU, cloud)
scoring in backend/gpu_stats.py. And the legacy universe never touches this
one. Fast-boot-OFF behavior is byte-for-byte the existing gpu_stats path.

ONE UNIFIED DC SCORE per data center — the add-one smoothed outcome rate over
EVERY deploy attempt, INCLUDING deploy rejections (a rejection is availability
evidence the ladder cannot walk past for a DC):
    successes = accepted AND ComfyUI ready within the fast-boot threshold
    failures  = rejected at deploy, OR accepted but booted over the threshold,
                OR accepted but never became ready
    dc_score  = (successes + 1) / (successes + failures + 2)
    0 attempts = 0.50 (the neutral "unknown" baseline) — exactly the gpu_stats
    formula shape (a clean boot is a success; over-threshold boot and a dead
    boot are the SAME failure, matching gpu_stats.record_boot_failure).

COST TERM (REAL tracked expense): per pod, setup cost = price_hr * (boot_seconds
/ 3600) — ONLY the setup window, never generation time (generation length is
user-driven workload, not a DC property). Averaged per DC and compared to the
fleet average so the penalty is a relative premium:
    rank = dc_score - 0.3 * (dc_avg_setup_cost - fleet_avg_setup_cost) / fleet_avg_setup_cost
Untested DCs ESTIMATE their setup cost as the cheapest fitting GPU's $/hr times
the fleet-average setup duration (300 s placeholder until any fast-boot pod
exists anywhere), so unknown DCs are explored CHEAPEST-FIRST — identical to how
untested GPUs explore cheapest-first in gpu_stats.

PER-(GPU, DC, CLOUD) LOCAL SCORES (the "same GPU, different nodes" fix): the
same add-one formula over that DC's boots ONLY, so a slow node population in
one DC can never change the same GPU's score in another DC — nor in the legacy
universe.

COOLDOWNS: per (GPU, DC, cloud) on 2 consecutive boot failures, and per DC on 2
consecutive fully-exhausted sessions. 30 min, doubling per repeat, 24 h cap,
success resets. They REORDER/SKIP deploy attempts only — never terminate
anything (AGENTS.md 5a).

Timestamps are stored on events but the scoring NEVER uses time (a recency
window is a future refinement; the user asked for ts now, scoring later).

Reset backs up then wipes — every DC and GPU returns to neutral 0.50 and
cheapest-first exploration, exactly like resetting the GPU stats.

This file lives next to the exe (the ONE data store). All log messages are
prefixed [DcStats] and written in plain English.
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("DcStats")

DC_STATS_FILENAME = "dc_stats.json"
MAX_SETUP_SAMPLES = 20      # rolling boot-time window kept per DC (like gpu_stats)
NEUTRAL_SCORE = 0.5         # untested baseline (mirrors gpu_stats)
COST_WEIGHT = 0.3           # relative-premium penalty weight on the DC rank
FLEET_ESTIMATE_SETUP_S = 300.0  # placeholder setup duration until any fast-boot pod exists
DEFAULT_FILL_THRESHOLD_S = 180.0  # fill pod threshold (user decision: keep at 3 min for now)
COOLDOWN_BASE_MIN = 30.0
COOLDOWN_CAP_MIN = 24.0 * 60.0


def _stats_path() -> Path:
    from backend.data_paths import data_file
    return data_file(DC_STATS_FILENAME)


def _empty_store() -> dict[str, Any]:
    return {"dces": {}, "gpus": {},
            "race_waste": {"events": 0, "loser_pods": 0, "total_usd": 0.0, "longest_s": 0.0}}


def load() -> dict[str, Any]:
    """Read the fast-boot stats file; return an empty store if missing/corrupt."""
    path = _stats_path()
    if not path.exists():
        return _empty_store()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return _empty_store()
        if not isinstance(data.get("dces"), dict):
            data["dces"] = {}
        if not isinstance(data.get("gpus"), dict):
            data["gpus"] = {}
        return data
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("[DcStats] Could not read %s (%s) — starting empty.", path, exc)
        return _empty_store()


def save(data: dict[str, Any]) -> None:
    """Write the fast-boot stats store (write temp file, then rename)."""
    path = _stats_path()
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        logger.error("[DcStats] Could not write %s: %s", path, exc)


def _gpu_key(dc: str, gpu_id: str, cloud: str) -> str:
    return f"{str(dc or '').strip()}|{str(gpu_id or '').strip()}|{str(cloud or '').strip().upper()}"


def _dc_entry(data: dict[str, Any], dc: str) -> dict[str, Any]:
    dc = str(dc or "").strip()
    dces = data.setdefault("dces", {})
    if dc not in dces or not isinstance(dces[dc], dict):
        dces[dc] = {
            "successes": 0,
            "failures": 0,
            "launches": 0,
            "setup_seconds": [],
            "setup_seconds_total": 0.0,
            "setup_cost_total": 0.0,
            "sessions_clean": 0,
            "sessions_ragged": 0,
            "sessions_failed": 0,
            "consecutive_exhausted": 0,
            "cooldown_until_ts": 0.0,
            "cooldown_level": 0,
            "last_used_ts": 0.0,
        }
    e = dces[dc]
    e.setdefault("setup_seconds", [])
    e.setdefault("sessions_ragged", 0)
    e.setdefault("sessions_failed", 0)
    e.setdefault("consecutive_exhausted", 0)
    return e


def _gpu_entry(data: dict[str, Any], dc: str, gpu_id: str, cloud: str) -> dict[str, Any]:
    key = _gpu_key(dc, gpu_id, cloud)
    gpus = data.setdefault("gpus", {})
    if key not in gpus or not isinstance(gpus[key], dict):
        gpus[key] = {
            "dc": str(dc or "").strip(),
            "gpu_id": str(gpu_id or "").strip(),
            "cloud": str(cloud or "").strip().upper(),
            "launches": 0,
            "boots_ok": 0,
            "boot_failures": 0,
            "streak": 0,
            "cooldown_until_ts": 0.0,
            "cooldown_level": 0,
            "boot_seconds": [],
            "boot_seconds_total": 0.0,
            "last_used_ts": 0.0,
        }
    e = gpus[key]
    e.setdefault("boot_seconds", [])
    e.setdefault("streak", 0)
    return e


def _cooldown_seconds(level: int) -> float:
    """30 min, doubling per level, capped at 24 h (mirrors gpu_cooldowns)."""
    return min(COOLDOWN_BASE_MIN * (2 ** max(0, int(level))) * 60.0, COOLDOWN_CAP_MIN * 60.0)


# ---------------------------------------------------------------------------
# Event recording
# ---------------------------------------------------------------------------

def record_rejected(dc: str, gpu_id: str, cloud: str) -> None:
    """A deploy attempt was REJECTED (no GPU found) — a failure trial for the DC.

    A rejection is availability evidence: the DC's supply of that GPU was tight
    at that moment. It does NOT punish the (GPU, DC) boot stats (the node was
    never tested).
    """
    data = load()
    e = _dc_entry(data, dc)
    e["failures"] += 1
    e["last_used_ts"] = time.time()
    save(data)
    logger.info("[DcStats] Deploy REJECTED recorded for %s (%s @ %s) — %d failure trial(s) on this DC.",
                dc, gpu_id or "?", cloud or "?", e["failures"])


def record_accepted(dc: str, gpu_id: str, cloud: str, label: str = "") -> None:
    """A deploy attempt was ACCEPTED (a pod exists). Clears the DC exhaustion streak.

    Whether it counts as a SUCCESS trial is decided by record_boot (the boot
    outcome). This resets the DC's consecutive-exhaustion counter so a single
    accepted pod ends a DC-wide cooldown.
    """
    data = load()
    e = _dc_entry(data, dc)
    e["launches"] += 1
    e["consecutive_exhausted"] = 0
    e["cooldown_until_ts"] = 0.0
    e["cooldown_level"] = 0
    e["last_used_ts"] = time.time()
    ge = _gpu_entry(data, dc, gpu_id, cloud)
    ge["launches"] += 1
    if label:
        ge.setdefault("label", label)
    ge["last_used_ts"] = time.time()
    save(data)
    logger.info("[DcStats] Deploy ACCEPTED recorded: %s (%s @ %s) — %d launch(es) on this DC.",
                dc, label or gpu_id or "?", cloud or "?", e["launches"])


def record_exhausted(dc: str) -> None:
    """The whole ladder walked a DC and NOTHING accepted (a hard DC failure).

    Two consecutive exhausted sessions put the DC on a temporary cooldown so a
    sticky DC cannot keep being chosen (mirrors the GPU cooldown idea). Only
    reorders future DC picks — never terminates anything.
    """
    data = load()
    e = _dc_entry(data, dc)
    e["consecutive_exhausted"] = int(e["consecutive_exhausted"] or 0) + 1
    e["sessions_failed"] = int(e["sessions_failed"] or 0) + 1
    e["last_used_ts"] = time.time()
    if e["consecutive_exhausted"] >= 2:
        secs = _cooldown_seconds(e.get("cooldown_level") or 0)
        e["cooldown_until_ts"] = time.time() + secs
        e["cooldown_level"] = int(e.get("cooldown_level") or 0) + 1
        e["consecutive_exhausted"] = 0
        logger.warning("[DcStats] DC %s EXHAUSTED twice in a row — temporary pick cooldown of %.0f min (skips only DC auto-selection, never terminates anything).", dc, secs / 60.0)
    save(data)


def record_boot(dc: str, gpu_id: str, cloud: str, boot_seconds: float | None,
                ok: bool, price_hr: float = 0.0, label: str = "") -> None:
    """Record ONE fast-boot pod's boot outcome for the DC and the (GPU, DC) pair.

    ok=True: ComfyUI ready within the threshold — ONE success trial for the DC,
    the (GPU, DC) pair's cooldown resets, and the setup cost is recorded
    (price_hr * boot_seconds/3600 — THE SETUP WINDOW ONLY, never generation).
    ok=False: over the threshold OR never ready — ONE failure trial, identical
    to how gpu_stats treats both (binary by threshold). Drives the (GPU, DC)
    cooldown: 2 consecutive boot failures skip that pair in the DC's ladder.
    """
    data = load()
    e = _dc_entry(data, dc)
    ge = _gpu_entry(data, dc, gpu_id, cloud)
    if label:
        ge.setdefault("label", label)
    ge["last_used_ts"] = time.time()
    if ok:
        e["successes"] += 1
        ge["boots_ok"] += 1
        ge["streak"] = 0
        ge["cooldown_until_ts"] = 0.0
        ge["cooldown_level"] = 0
        secs = float(boot_seconds or 0.0)
        if secs > 0:
            samples = e["setup_seconds"]
            samples.append(round(secs, 1))
            del samples[:-MAX_SETUP_SAMPLES]
            e["setup_seconds_total"] = round(float(e["setup_seconds_total"] or 0.0) + secs, 1)
            gs = ge["boot_seconds"]
            gs.append(round(secs, 1))
            del gs[:-MAX_SETUP_SAMPLES]
            ge["boot_seconds_total"] = round(float(ge.get("boot_seconds_total") or 0.0) + secs, 1)
        if float(price_hr or 0.0) > 0 and secs > 0:
            e["setup_cost_total"] = round(float(e["setup_cost_total"] or 0.0) + float(price_hr) * (secs / 3600.0), 6)
        e["last_used_ts"] = time.time()
        save(data)
        logger.info("[DcStats] Fast-boot SUCCESS: %s (%s @ %s) ready in %.0f s (DC successes %d, boot cost $%.4f).",
                    dc, label or gpu_id or "?", cloud or "?", secs, e["successes"],
                    float(price_hr or 0.0) * (secs / 3600.0))
    else:
        e["failures"] += 1
        ge["boot_failures"] += 1
        ge["streak"] = int(ge.get("streak") or 0) + 1
        if ge["streak"] >= 2:
            secs = _cooldown_seconds(ge.get("cooldown_level") or 0)
            ge["cooldown_until_ts"] = time.time() + secs
            ge["cooldown_level"] = int(ge.get("cooldown_level") or 0) + 1
            ge["streak"] = 0
            logger.warning("[DcStats] (%s, %s) @ %s: 2 consecutive boot failures — temporary deploy-pick cooldown of %.0f min (skips only ladder attempts, never terminates).",
                           (label or gpu_id or "?"), dc, cloud or "?", secs / 60.0)
        e["last_used_ts"] = time.time()
        save(data)
        logger.info("[DcStats] Fast-boot FAILURE: %s (%s @ %s) — DC failures %d, pair failures %d.",
                    dc, label or gpu_id or "?", cloud or "?", e["failures"], ge["boot_failures"])


def record_race_waste(usd: float, loser_pods: int, longest_s: float) -> None:
    """Record the REAL cost of firing ALL candidates at once (user request
    2026-11-29): every accepted loser pod billed from acceptance until it was
    terminated. Persisted so the waste is MEASURED, never guessed."""
    data = load()
    rw = data.setdefault("race_waste", {})
    rw["events"] = int(rw.get("events") or 0) + 1
    rw["loser_pods"] = int(rw.get("loser_pods") or 0) + int(loser_pods or 0)
    rw["total_usd"] = round(float(rw.get("total_usd") or 0.0) + float(usd or 0.0), 6)
    rw["longest_s"] = round(max(float(rw.get("longest_s") or 0.0), float(longest_s or 0.0)), 1)
    rw["last_event_ts"] = time.time()
    save(data)
    logger.warning("[DcStats] RACE WASTE: %d loser pod(s) billed up to %.0f s — $%.4f this race; $%.4f cumulative across %d race(s).",
                   int(loser_pods or 0), float(longest_s or 0.0), float(usd or 0.0),
                   float(rw["total_usd"]), int(rw["events"]))


def record_session_end(dc: str, clean: bool, ragged: bool) -> None:
    """Session-level tally (display only — never used in the score)."""
    if not str(dc or "").strip():
        return
    data = load()
    e = _dc_entry(data, dc)
    if clean:
        e["sessions_clean"] = int(e.get("sessions_clean") or 0) + 1
    elif ragged:
        e["sessions_ragged"] = int(e.get("sessions_ragged") or 0) + 1
    else:
        e["sessions_failed"] = int(e.get("sessions_failed") or 0) + 1
    e["last_used_ts"] = time.time()
    save(data)


# ---------------------------------------------------------------------------
# Scores, cost terms and ranking
# ---------------------------------------------------------------------------

def dc_score(dc: str) -> float:
    """The unified DC score: add-one smoothed outcome rate over ALL attempts."""
    e = load().get("dces", {}).get(str(dc or "").strip())
    if not isinstance(e, dict):
        return NEUTRAL_SCORE
    s = int(e.get("successes") or 0)
    f = int(e.get("failures") or 0)
    return (s + 1.0) / (s + f + 2.0)


def _dc_used_setup_cost(dc: str, cheapest_fitting_price_hr: float | None) -> float | None:
    """The DC's average real setup cost per pod, or None when it has no boots.

    Real cost = summed price_hr * (boot_seconds/3600) over successful boots,
    divided by the boot count. None = untested (estimation path applies).
    """
    e = load().get("dces", {}).get(str(dc or "").strip())
    if not isinstance(e, dict):
        return None
    boots = int(e.get("successes") or 0)
    total = float(e.get("setup_cost_total") or 0.0)
    if boots > 0:
        return total / boots
    return None


def fleet_stats() -> dict[str, Any]:
    """Fleet-wide numbers: avg setup cost per pod and avg setup duration.

    For untested DCs the setup cost is ESTIMATED as the cheapest fitting GPU's
    $/hr times the fleet-average setup duration (the user's hybrid: real tracked
    expense for tested DCs, cheapest-fitting estimate for untested ones, so
    unknown DCs are explored cheapest-first).
    """
    dces = load().get("dces", {})
    boots = 0
    secs_total = 0.0
    cost_total = 0.0
    for e in dces.values():
        b = int(e.get("successes") or 0)
        if b <= 0:
            continue
        boots += b
        secs_total += float(e.get("setup_seconds_total") or 0.0)
        cost_total += float(e.get("setup_cost_total") or 0.0)
    avg_secs = (secs_total / boots) if boots else FLEET_ESTIMATE_SETUP_S
    avg_cost_actual = (cost_total / boots) if boots else None
    return {"boots": boots, "avg_setup_s": avg_secs, "avg_cost_per_pod": avg_cost_actual}


def estimate_setup_cost(cheapest_fitting_price_hr: float | None, fleet_avg_setup_s: float) -> float:
    """Untested-DC estimate: cheapest fitting GPU $/hr x fleet setup duration."""
    price = float(cheapest_fitting_price_hr or 0.0)
    return price * (max(float(fleet_avg_setup_s), 1.0) / 3600.0)


def dc_rank_value(dc: str, cheapest_fitting_price_hr: float | None) -> float:
    """The ranked value used to CHOOSE a DC at volume creation:
    dc_score minus a relative cost premium. Ties are broken by random jitter in
    the caller (near-tie randomization), matching the GPU ladder's price tie-break.

    fleet = mean of the used setup cost over every DC (its real average when
    tested, its cheapest-fitting estimate when not), so both eras compare on the
    same relative scale; the cheapest-first exploration of untested DCs falls
    out of the estimate naturally. When NO DC has any reference, the premium is
    zero and untested DCs order by score only (all 0.50 -> random) — acceptable
    until the first fast-boot pod anywhere gives the fleet a baseline.
    """
    fs = fleet_stats()
    fleet = fs["avg_cost_per_pod"]
    if fleet is None or fleet <= 0:
        return dc_score(dc)
    used = _dc_used_setup_cost(dc, cheapest_fitting_price_hr)
    if used is None:
        used = estimate_setup_cost(cheapest_fitting_price_hr, fs["avg_setup_s"])
    premium = (used - fleet) / fleet
    return dc_score(dc) - COST_WEIGHT * premium


def gpu_local_score(dc: str, gpu_id: str, cloud: str) -> float:
    """The (GPU, DC, cloud) add-one smoothed boot-success score (fast-boot only)."""
    key = _gpu_key(dc, gpu_id, cloud)
    e = load().get("gpus", {}).get(key)
    if not isinstance(e, dict):
        return NEUTRAL_SCORE
    s = int(e.get("boots_ok") or 0)
    f = int(e.get("boot_failures") or 0)
    return (s + 1.0) / (s + f + 2.0)


def gpu_local_avg_boot_seconds(dc: str, gpu_id: str, cloud: str) -> float | None:
    """The pair's cumulative average fast-boot time in this DC (or None)."""
    key = _gpu_key(dc, gpu_id, cloud)
    e = load().get("gpus", {}).get(key)
    if not isinstance(e, dict):
        return None
    count = int(e.get("boots_ok") or 0)
    total = float(e.get("boot_seconds_total") or sum(float(x) for x in (e.get("boot_seconds") or [])))
    if count <= 0:
        return None
    return total / count


def local_effective_price(price_hr: float, avg_boot_s: float | None, reference_s: float = 120.0) -> float:
    """Time-aware hourly price for ranking INSIDE a DC (mirrors gpu_stats.effective_price)."""
    p = float(price_hr or 0.0)
    if avg_boot_s is None or avg_boot_s <= 0:
        return p
    return p * (float(avg_boot_s) / reference_s)


def gpu_local_cooldown_remaining(dc: str, gpu_id: str, cloud: str) -> float:
    """Seconds left on a (GPU, DC, cloud) cooldown (0 = none)."""
    key = _gpu_key(dc, gpu_id, cloud)
    e = load().get("gpus", {}).get(key)
    if not isinstance(e, dict):
        return 0.0
    until = float(e.get("cooldown_until_ts") or 0.0)
    return max(0.0, until - time.time())


def dc_cooldown_remaining(dc: str) -> float:
    """Seconds left on a DC cooldown (0 = none)."""
    e = load().get("dces", {}).get(str(dc or "").strip())
    if not isinstance(e, dict):
        return 0.0
    until = float(e.get("cooldown_until_ts") or 0.0)
    return max(0.0, until - time.time())


def score_label(score: float) -> str:
    """Plain-English label for a score (display only — never used to rank)."""
    if score > NEUTRAL_SCORE:
        return "proven"
    if score < NEUTRAL_SCORE:
        return "poor"
    return "untested"


# ---------------------------------------------------------------------------
# Panel rows, reset
# ---------------------------------------------------------------------------

def summary() -> list[dict[str, Any]]:
    """Plain-English rows for the DC Reliability card (fast-boot universe)."""
    data = load()
    rows = []
    for dc, e in data.get("dces", {}).items():
        if not isinstance(e, dict):
            continue
        boots = e.get("setup_seconds") or []
        failures = int(e.get("failures") or 0)
        successes = int(e.get("successes") or 0)
        rows.append({
            "dc": dc,
            "score": round(dc_score(dc), 3),
            "score_label": score_label(dc_score(dc)),
            "successes": successes,
            "failures": failures,
            "launches": e.get("launches", 0),
            "avg_setup_s": (round(float(e.get("setup_seconds_total") or sum(boots)) / successes, 1)
                            if successes and (e.get("setup_seconds_total") or boots) else None),
            "setup_cost_total": round(float(e.get("setup_cost_total") or 0.0), 5),
            "sessions_clean": e.get("sessions_clean", 0),
            "sessions_ragged": e.get("sessions_ragged", 0),
            "sessions_failed": e.get("sessions_failed", 0),
            "cooldown_min_left": round(dc_cooldown_remaining(dc) / 60.0, 1),
            "last_used_ts": e.get("last_used_ts", 0.0),
        })
    rows.sort(key=lambda r: r["last_used_ts"], reverse=True)
    return rows


def reset() -> dict[str, Any]:
    """Wipe ALL fast-boot DC + per-(GPU,DC) stats (user action — start fresh).

    The old file is backed up first (dc_stats.json.bak-<timestamp>). After a
    reset every DC and every (GPU, DC) pair is UNTESTED (neutral 0.50), so DC
    auto-selection explores cheapest-first until new data accumulates. USER-ONLY
    — the AI can never call this.
    """
    path = _stats_path()
    backup_name = ""
    try:
        if path.exists():
            backup = path.with_name(path.name + f".bak-{time.strftime('%Y%m%d-%H%M%S')}")
            path.replace(backup)
            backup_name = backup.name
    except OSError as exc:
        logger.warning("[DcStats] Could not back up %s before reset (%s) — continuing.", path, exc)
    save(_empty_store())
    logger.warning(
        "[DcStats] Fast-boot DC/GPU performance data RESET by the user — all DC + per-(GPU,DC) stats cleared%s. "
        "Every DC and pair is now UNTESTED, so auto-selection explores cheapest-first until new data arrives.",
        f" (backup: {backup_name})" if backup_name else "",
    )
    return {"ok": True, "backup": backup_name}
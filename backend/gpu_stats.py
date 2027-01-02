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
MAX_SAMPLES = 20          # rolling window of timing samples kept per pair
MAX_BOOT_SAMPLES = MAX_SAMPLES
DOLLAR_WEIGHT = 6.0       # ranking penalty points per expected USD per run (image)
DOLLAR_WEIGHT_VIDEO = 2.0 # gentler USD penalty for video (runs cost ~5-6x more than image)
MIN_COLD_BOOT_S = 25.0    # ignore parked-pod instant wakes (<25s) in cold-boot averages
EXPLORATION_BONUS = 0.05  # starting boost for untried GPUs (0 boots, 0 fails)
SPEED_WEIGHT = 0.25       # ranking bonus/penalty for normalized generation speed vs baseline
STD_IMAGE_STEPS = 12.0
STD_IMAGE_PIXELS = 2048.0 * 1152.0
STD_VIDEO_FRAMES = 81.0
# Video timings are normalised to this reference clip (2026-12-20): 1344x768, 8 steps, 81 frames.
STD_VIDEO_PIXELS = 1344.0 * 768.0
STD_VIDEO_STEPS = 8.0

CLOUD_TO_PROVIDER = {
    "COMMUNITY": "runpod_pod",
    "SECURE": "runpod_pod",
    "MODAL": "modal",
    "RUNPOD_SERVERLESS": "runpod_serverless",
    "VAST": "vast",
}
DEFAULT_PROVIDER_TIMINGS = {
    "modal": (42.5, 69.7, 58.1),
    "runpod_serverless": (180.0, 50.0, 40.0),
    "runpod_pod": (180.0, 80.0, 65.0),
    "vast": (240.0, 80.0, 65.0),
}
# Per-GPU starting estimates for untested Modal GPUs (boot_s, first_img_s, extra_img_s)
# at standard 2048x1152 12-step workload (derived from live L4/A10/L40S benchmarks).
# Immediately replaced by real measured samples once a GPU completes its first run.
MODAL_GPU_DEFAULT_TIMINGS: dict[str, tuple[float, float, float]] = {
    "T4": (55.0, 190.0, 165.0),
    "L4": (46.0, 125.0, 105.0),
    "A10": (39.0, 85.0, 75.0),
    "L40S": (34.0, 48.0, 38.0),
    "A100-40GB": (36.0, 52.0, 42.0),
    "A100-80GB": (36.0, 52.0, 42.0),
    "H100": (35.0, 28.0, 22.0),
    "H200": (35.0, 28.0, 22.0),
}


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
    """Write the stats store to disk (write temp file, then rename) on a background thread."""
    import threading
    path = _stats_path()
    payload = json.dumps(data, indent=2, ensure_ascii=False)
    lock = globals().setdefault("_SAVE_LOCK", threading.Lock())

    def _write() -> None:
        with lock:
            try:
                tmp = path.with_suffix(".tmp")
                tmp.write_text(payload, encoding="utf-8")
                tmp.replace(path)
            except OSError as exc:
                logger.error("[GpuStats] Could not write %s: %s", path, exc)

    threading.Thread(target=_write, daemon=True, name="gpu-stats-save").start()


def _key(gpu_id: str, cloud: str) -> str:
    return f"{str(gpu_id or '').strip()}|{str(cloud or '').strip().upper()}"


def record_download_speed(gpu_id: str, cloud: str, mbs: float, total_mb: float, secs: float) -> None:
    """Remember one pod's AVERAGE model-download speed (MB/s) for its GPU+cloud pair.

    Diagnostic + display only (2026-12-19 network probe: Community machines sit on
    home/ISP internet lines at ~60-120 MB/s vs ~350-520 MB/s in Secure data
    centers). It never changes the score, a threshold, or which pods are killed.
    """
    if not str(cloud or "").strip() or not mbs or mbs <= 0:
        return
    key = _key(gpu_id, cloud)
    data = load()
    p = _pair(data, key)
    samp = p.setdefault("download_mbs_samples", [])
    samp.append(round(float(mbs), 1))
    del samp[:-MAX_SAMPLES]
    save(data)
    logger.info("[GpuStats] Model download speed recorded: %s (%s) averaged %.1f MB/s (%.0f MB in %.0f s; last %d sample(s), avg %.1f MB/s).",
                p.get("label") or key, cloud, mbs, total_mb, secs, len(samp), sum(samp) / len(samp))


def avg_download_mbs(gpu_id: str, cloud: str, data: dict[str, Any] | None = None) -> float | None:
    """Average recorded model-download speed (MB/s) for a GPU+cloud pair, or None."""
    data = data if data is not None else load()
    p = (data.get("pairs") or {}).get(_key(gpu_id, cloud)) or {}
    samp = [x for x in (p.get("download_mbs_samples") or []) if isinstance(x, (int, float))]
    return round(sum(samp) / len(samp), 1) if samp else None


def _norm_media(media: str) -> str:
    return "video" if str(media or "").strip().lower().startswith("vid") else "image"


def _norm_pipeline(pipeline: str) -> str:
    p = str(pipeline or "").strip().lower()
    if "hybrid" in p:
        return "hybrid"
    if "h3" in p or "hunyuan" in p:
        return "h3"
    if "wan" in p:
        return "wan"
    return ""


def _pair(data: dict[str, Any], key: str) -> dict[str, Any]:
    pairs = data.setdefault("pairs", {})
    if key not in pairs or not isinstance(pairs[key], dict):
        pairs[key] = {
            "gpu_id": key.split("|", 1)[0],
            "cloud": key.split("|", 1)[1] if "|" in key else "",
            "launches": 0,
            "boots_ok": 0,
            "boot_seconds": [],
            "boot_samples": [],
            "image_boot_samples": [],
            "video_boot_samples": [],
            "image_boot_outcomes": [],
            "video_boot_outcomes": [],
            "boot_seconds_total": 0.0,
            "image_first_samples": [],
            "image_extra_samples": [],
            "video_first_samples": [],
            "video_extra_samples": [],
            "video_pipeline_samples": {},
            "image_cost_samples": [],
            "video_cost_samples": [],
            "video_pipeline_costs": {},
            "stalls": 0,
            "generations_ok": 0,
            "generations_bad": 0,
            "boot_failures": 0,
            "last_used_ts": 0.0,
        }
    p = pairs[key]
    p.setdefault("boot_seconds", [])
    p.setdefault("boot_samples", list(p.get("boot_seconds") or [])[-MAX_SAMPLES:])
    p.setdefault("image_boot_samples", [])
    p.setdefault("video_boot_samples", [])
    p.setdefault("image_boot_outcomes", [])
    p.setdefault("video_boot_outcomes", [])
    p.setdefault("image_first_samples", [])
    p.setdefault("image_extra_samples", [])
    p.setdefault("video_first_samples", [])
    p.setdefault("video_extra_samples", [])
    p.setdefault("video_pipeline_samples", {})
    p.setdefault("image_cost_samples", [])
    p.setdefault("video_cost_samples", [])
    p.setdefault("video_pipeline_costs", {})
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


def record_boot_failure(gpu_id: str, cloud: str, boot_seconds: float | None, media: str = "image") -> None:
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
    m = _norm_media(media)
    outcomes = p.setdefault(f"{m}_boot_outcomes", [])
    outcomes.append(False)
    del outcomes[:-MAX_SAMPLES]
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


def record_boot(gpu_id: str, cloud: str, boot_seconds: float, media: str = "image") -> None:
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
    del boots[:-MAX_SAMPLES]
    m = _norm_media(media)
    if float(boot_seconds) >= MIN_COLD_BOOT_S:
        bsamp = p["boot_samples"]
        bsamp.append(round(float(boot_seconds), 2))
        del bsamp[:-MAX_SAMPLES]
        m_boots = p.setdefault(f"{m}_boot_samples", [])
        m_boots.append(round(float(boot_seconds), 2))
        del m_boots[:-MAX_SAMPLES]
    else:
        bsamp = p["boot_samples"]
    outcomes = p.setdefault(f"{m}_boot_outcomes", [])
    outcomes.append(True)
    del outcomes[:-MAX_SAMPLES]
    p["boots_ok"] = int(p.get("boots_ok") or 0) + 1
    p["boot_seconds_total"] = round(float(p.get("boot_seconds_total") or 0.0) + float(boot_seconds), 1)
    p["last_used_ts"] = time.time()
    save(data)
    logger.info("[GpuStats] Boot time recorded: %s (%s) ready in %.1f s (%d successful boot(s) total, last %d sample(s), avg %.1f s).",
                p.get("label") or key, cloud, boot_seconds, p["boots_ok"], len(bsamp),
                sum(bsamp) / len(bsamp) if bsamp else 0.0)


def record_generation_timing(
    gpu_id: str,
    cloud: str,
    seconds: float,
    media: str = "image",
    is_first: bool = False,
    steps: int = 12,
    width: int = 2048,
    height: int = 1152,
    frames: int = 0,
    pipeline: str = "",
    price_per_hr: float = 0.0,
) -> None:
    """Record a completed job's generation + local download time (normalized to standard size/steps)."""
    if not str(cloud or "").strip() or seconds is None or float(seconds) <= 0:
        return
    key = _key(gpu_id, cloud)
    raw_s = float(seconds)
    m = "video" if str(media or "").strip().lower().startswith("vid") else "image"
    if m == "video":
        # Seconds per (megapixel x frame x step), expressed as the time a standard clip
        # (1344x768, 8 steps, 81 frames) would take. Before 2026-12-20 only the frame
        # count was normalised, so a 2K/8-step and a 480p/4-step sample were averaged raw.
        _fr = max(1.0, float(frames or STD_VIDEO_FRAMES))
        _px = max(64.0, float(width or 1344)) * max(64.0, float(height or 768))
        _st = max(1.0, float(steps or STD_VIDEO_STEPS))
        factor = max(0.05, min(20.0, (_fr / STD_VIDEO_FRAMES) * (_px / STD_VIDEO_PIXELS) * (_st / STD_VIDEO_STEPS)))
    else:
        st_ratio = max(1.0, float(steps or STD_IMAGE_STEPS)) / STD_IMAGE_STEPS
        px_ratio = (max(64.0, float(width or 2048)) * max(64.0, float(height or 1152))) / STD_IMAGE_PIXELS
        factor = max(0.25, min(4.0, st_ratio * px_ratio))
    norm_s = round(raw_s / factor, 2)
    slot = f"{m}_{'first' if is_first else 'extra'}_samples"
    data = load()
    p = _pair(data, key)
    if m == "video" and not p.get("video_norm_v2"):
        # OLD video samples were only frame-normalised (mixed resolutions/steps), so
        # their average is meaningless. Keep them under a legacy key (nothing reads it)
        # and start a clean, fully normalised list.
        _old_f = p.get("video_first_samples") or []
        _old_e = p.get("video_extra_samples") or []
        if _old_f or _old_e:
            p["video_legacy_samples"] = {"first": list(_old_f), "extra": list(_old_e)}
            logger.info("[GpuStats] Moved %d old video timing sample(s) on %s to 'video_legacy_samples' (they were not resolution/step normalised); starting normalised video averages.",
                        len(_old_f) + len(_old_e), p.get("label") or key)
        p["video_first_samples"] = []
        p["video_extra_samples"] = []
        p["video_norm_v2"] = True
    lst = p.setdefault(slot, [])
    lst.append(norm_s)
    del lst[:-MAX_SAMPLES]
    pl = _norm_pipeline(pipeline)
    if m == "video" and pl:
        vp = p.setdefault("video_pipeline_samples", {}).setdefault(pl, {"first": [], "extra": []})
        vp_lst = vp.setdefault("first" if is_first else "extra", [])
        vp_lst.append(norm_s)
        del vp_lst[:-MAX_SAMPLES]
    if price_per_hr and float(price_per_hr) > 0:
        norm_cost = round((raw_s * float(price_per_hr) / 3600.0) / factor, 5)
        c_lst = p.setdefault(f"{m}_cost_samples", [])
        c_lst.append(norm_cost)
        del c_lst[:-MAX_SAMPLES]
        if m == "video" and pl:
            vpc = p.setdefault("video_pipeline_costs", {}).setdefault(pl, [])
            vpc.append(norm_cost)
            del vpc[:-MAX_SAMPLES]
    p["last_used_ts"] = time.time()
    save(data)
    avg_s = sum(float(x) for x in lst) / len(lst)
    logger.info(
        "[GpuStats] %s %s timing recorded on %s (%s): raw %.1f s -> norm %.1f s (factor %.2f, %d sample(s), avg %.1f s; video norm = 1344x768 / 8 steps / 81 frames; this job %dx%d, %d steps, %d frames).",
        m, "first" if is_first else "extra", p.get("label") or key, cloud,
        raw_s, norm_s, factor, len(lst), avg_s, int(width or 0), int(height or 0), int(steps or 0), int(frames or 0),
    )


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


def _avg(lst: Any) -> float | None:
    vals = [float(x) for x in (lst or []) if x is not None and float(x) > 0]
    return (sum(vals) / len(vals)) if vals else None


def _avg_cold_boot(lst: Any) -> float | None:
    """Average boot time excluding parked-pod instant wakes (< MIN_COLD_BOOT_S)."""
    vals = [float(x) for x in (lst or []) if x is not None and float(x) >= MIN_COLD_BOOT_S]
    return (sum(vals) / len(vals)) if vals else None


def _media_boot_counts(p: dict[str, Any] | None, m: str) -> tuple[int, int]:
    """Return (boots_ok, boot_failures) strictly for media `m` ('image' or 'video').
    Falls back to legacy combined counters ONLY if neither media list has any entries."""
    if not isinstance(p, dict):
        return (0, 0)
    outcomes = p.get(f"{m}_boot_outcomes")
    if isinstance(outcomes, list) and len(outcomes) > 0:
        return (sum(1 for x in outcomes if x), sum(1 for x in outcomes if not x))
    other = "video" if m == "image" else "image"
    other_outcomes = p.get(f"{other}_boot_outcomes")
    if isinstance(other_outcomes, list) and len(other_outcomes) > 0:
        return (0, 0)
    return (
        int(p.get("boots_ok") or len(p.get("boot_seconds") or [])),
        int(p.get("boot_failures") or 0),
    )


def provider_for_cloud(cloud: str) -> str:
    return CLOUD_TO_PROVIDER.get(str(cloud or "").strip().upper(), "runpod_pod")


def _provider_baseline(data: dict[str, Any], provider: str, media: str = "image") -> tuple[float, float, float]:
    """Average measured boot / first / extra timings across the same provider (fallback to defaults).

    Requires at least 2 distinct measured GPUs on that provider before overriding
    DEFAULT_PROVIDER_TIMINGS so one slow GPU never poisons every untested GPU.
    """
    m = "video" if str(media or "").strip().lower().startswith("vid") else "image"
    boots: list[float] = []
    firsts: list[float] = []
    extras: list[float] = []
    boot_gpus: set[str] = set()
    first_gpus: set[str] = set()
    extra_gpus: set[str] = set()
    for key, p in (data.get("pairs") or {}).items():
        if not isinstance(p, dict):
            continue
        gid = str(p.get("gpu_id") or key.split("|", 1)[0]).strip()
        cl = str(p.get("cloud") or (key.split("|", 1)[1] if "|" in key else "")).strip().upper()
        if provider_for_cloud(cl) != provider:
            continue
        pb = [float(x) for x in (p.get("boot_samples") or p.get("boot_seconds") or []) if float(x) > 0]
        pf = [float(x) for x in (p.get(f"{m}_first_samples") or []) if float(x) > 0]
        pe = [float(x) for x in (p.get(f"{m}_extra_samples") or []) if float(x) > 0]
        if pb:
            boots.extend(pb)
            boot_gpus.add(gid)
        if pf:
            firsts.extend(pf)
            first_gpus.add(gid)
        if pe:
            extras.extend(pe)
            extra_gpus.add(gid)
    def_b, def_f, def_e = DEFAULT_PROVIDER_TIMINGS.get(provider, DEFAULT_PROVIDER_TIMINGS["runpod_pod"])
    b = (sum(boots) / len(boots)) if (boots and len(boot_gpus) >= 2) else def_b
    f = (sum(firsts) / len(firsts)) if (firsts and len(first_gpus) >= 2) else def_f
    e = (sum(extras) / len(extras)) if (extras and len(extra_gpus) >= 2) else (f if (firsts and len(first_gpus) >= 2) else def_e)
    return b, f, e


def avg_boot_seconds(gpu_id: str, cloud: str, data: dict[str, Any] | None = None) -> float | None:
    """Rolling average (last MAX_SAMPLES) boot time in seconds, or None when untested."""
    key = _key(gpu_id, cloud)
    store = data if data is not None else load()
    p = (store.get("pairs") or {}).get(key)
    if not isinstance(p, dict):
        return None
    avg = _avg(p.get("boot_samples") or p.get("boot_seconds"))
    if avg is not None:
        return avg
    count = int(p.get("boots_ok") or 0)
    total = float(p.get("boot_seconds_total") or 0.0)
    return (total / count) if (count > 0 and total > 0) else None


def type_avg_boot_seconds(gpu_id: str, clouds: tuple[str, ...] | None = None) -> float | None:
    """Average rolling boot time across matching clouds of a GPU type."""
    gid = str(gpu_id or "").strip()
    allowed = {c.upper() for c in clouds} if clouds else None
    samples: list[float] = []
    for key, p in load().get("pairs", {}).items():
        if not isinstance(p, dict) or key.split("|", 1)[0] != gid:
            continue
        cl = (key.split("|", 1)[1] if "|" in key else "").upper()
        if allowed and cl not in allowed:
            continue
        samples.extend(float(x) for x in (p.get("boot_samples") or p.get("boot_seconds") or []) if float(x) > 0)
    return (sum(samples) / len(samples)) if samples else None


def expected_session_seconds(
    gpu_id: str,
    cloud: str,
    media: str = "image",
    queue_size: int = 1,
    data: dict[str, Any] | None = None,
    pipeline: str = "",
) -> dict[str, Any]:
    """Expected billed seconds for a run of `queue_size` items:
    boot_s + first_s + (N - 1) * extra_s (fallback extra -> first; missing -> provider average)."""
    store = data if data is not None else load()
    n = max(1, int(queue_size or 1))
    m = _norm_media(media)
    pl = _norm_pipeline(pipeline)
    prov = provider_for_cloud(cloud)
    gid = str(gpu_id or "").strip()
    if prov == "modal" and m == "image" and gid in MODAL_GPU_DEFAULT_TIMINGS:
        base_b, base_f, base_e = MODAL_GPU_DEFAULT_TIMINGS[gid]
    else:
        base_b, base_f, base_e = _provider_baseline(store, prov, m)
    p = (store.get("pairs") or {}).get(_key(gpu_id, cloud))
    p = p if isinstance(p, dict) else {}
    pair_b = _avg_cold_boot(p.get(f"{m}_boot_samples")) or _avg_cold_boot(p.get("boot_samples") or p.get("boot_seconds"))
    if m == "video" and pl:
        vp = (p.get("video_pipeline_samples") or {}).get(pl) or {}
        pair_f = _avg(vp.get("first"))
        pair_e = _avg(vp.get("extra"))
        if pair_f is None:
            pair_f = _avg(p.get("video_first_samples"))
        if pair_e is None:
            pair_e = _avg(p.get("video_extra_samples"))
    else:
        pair_f = _avg(p.get(f"{m}_first_samples"))
        pair_e = _avg(p.get(f"{m}_extra_samples"))
    boot_s = pair_b if pair_b is not None else base_b
    first_s = pair_f if pair_f is not None else base_f
    if pair_e is not None:
        extra_s = pair_e
    elif pair_f is not None:
        extra_s = pair_f
    else:
        extra_s = base_e
    expected_s = boot_s + first_s + (n - 1) * extra_s
    return {
        "boot_s": round(boot_s, 2),
        "first_s": round(first_s, 2),
        "extra_s": round(extra_s, 2),
        "expected_s": round(expected_s, 2),
        "estimated": (pair_b is None or pair_f is None),
    }


def expected_cost_usd(
    gpu_id: str,
    cloud: str,
    price_per_hr: float,
    media: str = "image",
    queue_size: int = 1,
    data: dict[str, Any] | None = None,
    pipeline: str = "",
) -> float:
    exp = expected_session_seconds(gpu_id, cloud, media=media, queue_size=queue_size, data=data, pipeline=pipeline)
    return (float(price_per_hr or 0.0) / 3600.0) * float(exp["expected_s"])


def corrected_score(
    gpu_id: str,
    cloud: str,
    price_per_hr: float,
    media: str = "image",
    queue_size: int = 1,
    data: dict[str, Any] | None = None,
    pipeline: str = "",
) -> float:
    """Unified ranking score across reliability, generation speed, and total dollar cost."""
    store = data if data is not None else load()
    m = _norm_media(media)
    n = max(1, int(queue_size or 1))
    p = (store.get("pairs") or {}).get(_key(gpu_id, cloud))
    if isinstance(p, dict):
        s, f = _media_boot_counts(p, m)
        gen_ok = int(p.get("generations_ok") or 0)
        gen_bad = int(p.get("generations_bad") or 0)
    else:
        s, f, gen_ok, gen_bad = 0, 0, 0, 0

    boot_rel = _score_for(s, f)
    # Only penalize actual generation failures; never shrink a 100%-successful GPU for few samples.
    if gen_bad > 0:
        gen_fail_pen = 0.25 * (gen_bad / (gen_ok + gen_bad + 2.0))
        rel = max(0.0, boot_rel - gen_fail_pen)
    else:
        rel = boot_rel

    untried = (s == 0 and f == 0)
    exp = expected_session_seconds(gpu_id, cloud, media=media, queue_size=n, data=store, pipeline=pipeline)
    cost = (float(price_per_hr or 0.0) / 3600.0) * float(exp["expected_s"])
    if exp.get("estimated"):
        # Conservative fallback for unmeasured GPUs so untried cheap cards don't outrank proven ones
        cost *= 1.25
        speed_bonus = 0.0
    else:
        base_b, base_f, base_e = _provider_baseline(store, provider_for_cloud(cloud), m)
        base_total_s = base_b + base_f + (n - 1) * base_e
        total_s = float(exp["expected_s"])
        speed_ratio = (base_total_s - total_s) / max(1.0, base_total_s)
        speed_bonus = SPEED_WEIGHT * max(-1.0, min(1.0, speed_ratio))

    per_job_cost = cost / float(n)
    dollar_weight = DOLLAR_WEIGHT_VIDEO if m == "video" else DOLLAR_WEIGHT
    return rel + speed_bonus + (EXPLORATION_BONUS if untried else 0.0) - dollar_weight * per_job_cost


def prior_runs_for_media(
    gpu_id: str,
    cloud: str,
    media: str = "image",
    data: dict[str, Any] | None = None,
) -> int:
    """Number of prior boot outcomes recorded for (gpu_id, cloud) and media."""
    store = data if data is not None else load()
    m = _norm_media(media)
    p = (store.get("pairs") or {}).get(_key(gpu_id, cloud))
    if not isinstance(p, dict):
        return 0
    outcomes = p.get(f"{m}_boot_outcomes")
    if isinstance(outcomes, list) and len(outcomes) > 0:
        return len(outcomes)
    return int(p.get("boots_ok") or len(p.get("boot_seconds") or [])) + int(p.get("boot_failures") or 0)


def rank_key(
    gpu_id: str,
    cloud: str,
    price_per_hr: float,
    media: str = "image",
    queue_size: int = 1,
    data: dict[str, Any] | None = None,
    pipeline: str = "",
    explore_new_gpus: bool = False,
) -> tuple[Any, ...]:
    """Universal sort key: highest corrected_score first, tie-break faster expected_s, then lower $/hr.
    When explore_new_gpus is True, sort by fewest prior runs for the media first, then normal rank_key."""
    store = data if data is not None else load()
    exp = expected_session_seconds(gpu_id, cloud, media=media, queue_size=queue_size, data=store, pipeline=pipeline)
    cs = corrected_score(gpu_id, cloud, price_per_hr, media=media, queue_size=queue_size, data=store, pipeline=pipeline)
    base = (-cs, float(exp["expected_s"]), float(price_per_hr or 0.0))
    if explore_new_gpus:
        return (prior_runs_for_media(gpu_id, cloud, media=media, data=store),) + base
    return base


def effective_price(price_per_hour: float, avg_boot_s: float | None) -> float:
    """Legacy helper retained for callers expecting hourly scaling by boot duration."""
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


def pair_sort_key(gpu_id: str, cloud: str, price: float, media: str = "image", queue_size: int = 1) -> tuple:
    """Deploy-ladder ordering key: unified reliability + dollar-cost + speed ranking."""
    return rank_key(gpu_id, cloud, float(price or 0.0), media=media, queue_size=queue_size)


def type_sort_key(gpu_id: str, price: float, media: str = "image", queue_size: int = 1, cloud: str = "COMMUNITY") -> tuple:
    """GPU-TYPE ordering key aligned with the unified dollar-cost + speed ranking."""
    return rank_key(gpu_id, cloud, float(price or 0.0), media=media, queue_size=queue_size)


def summary(price_lookup: dict[Any, float] | None = None, media: str = "image", queue_size: int = 1) -> list[dict[str, Any]]:
    """Plain-English rows for the GPU Reliability card (the frontend renders these)."""
    data = load()
    plook = price_lookup or {}
    m = _norm_media(media)
    rows = []
    for key, p in data.get("pairs", {}).items():
        boots = p.get("boot_samples") or p.get("boot_seconds") or []
        gpu_id, cloud = key.split("|", 1) if "|" in key else (key, "")
        price = float(plook.get((gpu_id, cloud.upper())) or plook.get(gpu_id) or 0.0)
        boots_ok, boot_fail = _media_boot_counts(p, m)
        rel = _score_for(boots_ok, boot_fail)
        avg_b = _avg_cold_boot(p.get(f"{m}_boot_samples")) or _avg_cold_boot(boots)
        avg_fi = _avg(p.get("image_first_samples"))
        avg_ei = _avg(p.get("image_extra_samples"))
        avg_fv = _avg(p.get("video_first_samples"))
        avg_ev = _avg(p.get("video_extra_samples"))
        exp1 = expected_session_seconds(gpu_id, cloud, media=media, queue_size=1, data=data)
        exp5 = expected_session_seconds(gpu_id, cloud, media=media, queue_size=5, data=data)
        c1 = expected_cost_usd(gpu_id, cloud, price, media=media, queue_size=1, data=data)
        c5 = expected_cost_usd(gpu_id, cloud, price, media=media, queue_size=5, data=data)
        cs = corrected_score(gpu_id, cloud, price, media=media, queue_size=queue_size, data=data)
        rows.append({
            "gpu_id": gpu_id,
            "cloud": cloud,
            "provider": provider_for_cloud(cloud),
            "label": p.get("label") or gpu_id,
            "price_per_hr": round(price, 4) if price else 0.0,
            "launches": p.get("launches", 0),
            "boot_samples": len(boots),
            "avg_boot_s": round(avg_b, 1) if avg_b is not None else None,
            "avg_first_image_s": round(avg_fi, 1) if avg_fi is not None else None,
            "avg_extra_image_s": round(avg_ei, 1) if avg_ei is not None else None,
            "avg_first_video_s": round(avg_fv, 1) if avg_fv is not None else None,
            "avg_extra_video_s": round(avg_ev, 1) if avg_ev is not None else None,
            "expected_s_1": exp1["expected_s"],
            "expected_s_5": exp5["expected_s"],
            "est_cost_1_img": round(c1, 4) if price else None,
            "est_cost_5_img": round(c5, 4) if price else None,
            "corrected_score": round(cs, 4),
            "sample_counts": {
                "boot": len(boots),
                "image_first": len(p.get("image_first_samples") or []),
                "image_extra": len(p.get("image_extra_samples") or []),
                "video_first": len(p.get("video_first_samples") or []),
                "video_extra": len(p.get("video_extra_samples") or []),
            },
            "last_boot_s": boots[-1] if boots else None,
            "stalls": p.get("stalls", 0),
            "generations_ok": p.get("generations_ok", 0),
            "generations_bad": p.get("generations_bad", 0),
            "errors": p.get("generations_bad", 0),
            "boots_ok": boots_ok,
            "boot_failures": boot_fail,
            "score": round(rel, 3),
            "score_label": score_label(rel),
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


def record_video_vram_sample(
    pipeline: str,
    peak_vram_gb: float,
    weights_gb: float,
    frames: int,
    width: int,
    height: int,
) -> float | None:
    """Record a measured peak-VRAM sample for a video model family in gpu_stats.json."""
    tokens = int(frames) * (int(width) // 16) * (int(height) // 16)
    if tokens <= 0 or float(peak_vram_gb or 0.0) <= 0.0:
        return None
    working_gb = max(float(peak_vram_gb) - float(weights_gb or 0.0), 0.5)
    bpt = (working_gb * (1024 ** 3)) / tokens
    bpt = max(4_000.0, min(45_000.0, bpt))
    pl = str(pipeline or "").strip().lower() or "default"
    data = load()
    vram_map = data.setdefault("video_vram_bpt", {})
    samples = vram_map.setdefault(pl, [])
    samples.append(round(bpt, 1))
    if len(samples) > 10:
        del samples[:-10]
    save(data)
    logger.info(
        "[GPUStats] Recorded video VRAM sample for %s: peak %.1f GB (weights %.1f GB, working %.1f GB, %d fr @ %dx%d) -> %.0f bytes/token.",
        pl, float(peak_vram_gb), float(weights_gb or 0.0), working_gb, int(frames), int(width), int(height), bpt,
    )
    return bpt


def get_video_bytes_per_token(pipeline: str | None = None, default: float = 15_000.0) -> tuple[float, bool]:
    """Return (bytes_per_token, is_learned) for the given video model family."""
    pl = str(pipeline or "").strip().lower()
    if not pl:
        return (float(default), False)
    data = load()
    samples = [float(x) for x in ((data.get("video_vram_bpt") or {}).get(pl) or []) if float(x) > 0]
    if not samples:
        return (float(default), False)
    s_sorted = sorted(samples)
    if len(s_sorted) < 3:
        base = s_sorted[-1]
    else:
        idx = min(len(s_sorted) - 1, int(0.75 * (len(s_sorted) - 1)))
        base = s_sorted[idx]
    val = max(6_000.0, min(45_000.0, base * 1.15))
    return (val, True)

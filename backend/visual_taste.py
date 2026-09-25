"""Visual taste storage — the AI's VISUAL understanding of the user's preferences.

VISUAL TASTE ANALYSIS FEATURE (user-approved plan 2026-09-25,
plans/visual_taste_analysis_plan.md): whenever an actual image is sent to the
AI, it must analyze it against the user's preferences and predict the user's
reaction per feedback criterion. The user's verdict closes the loop: the AI
self-scores its prediction and (with user approval) updates this file.

TWO LAYERS in one JSON file (visual_taste.json, next to the exe — same
survival strategy as assistant_guidelines.md):

1. "profile" (SMALL — auto-injected into EVERY assistant snapshot):
   - "criteria": {criterion_key: distilled plain-English taste line} — what the
     user's preferences LOOK like, learned from calibration rounds.
   - "notes": free-text distilled conclusions that do not fit one criterion.
   - "accuracy": running tally of prediction quality per criterion
     (match / partial / miss counts) so the AI can see how well it knows the
     user's taste.

2. "calibration_log" (LARGE — attached ONLY when the user approves a
   request_visual_log action): one entry per analysis round — image filename,
   timestamp, per-criterion prediction, the user's verdict, per-criterion
   agreement marks, and the AI's self-score notes.

CONSENT INVARIANTS (unchanged): nothing is written here without the user
approving an update_visual_taste action; predictions never self-confirm into
rules; the log is never fed automatically.
"""

from __future__ import annotations

import json
import logging
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

VISUAL_TASTE_FILENAME = "visual_taste.json"

# Agreement marks used in the calibration log and the accuracy tally.
AGREEMENT_MATCH = "match"
AGREEMENT_PARTIAL = "partial"
AGREEMENT_MISS = "miss"
VALID_AGREEMENTS = {AGREEMENT_MATCH, AGREEMENT_PARTIAL, AGREEMENT_MISS}

# The default template seeded on first run. Kept IN CODE (not a separate
# bundled file): this is app-written JSON data, so a code constant avoids an
# extra --add-data while giving the exact same seed-on-first-run behavior.
_DEFAULT_DATA: dict[str, Any] = {
    "profile": {
        "criteria": {},
        "notes": "",
    },
    "accuracy": {
        "overall": {"match": 0, "partial": 0, "miss": 0},
        "per_criterion": {},
    },
    "calibration_log": [],
}

MAX_LOG_ENTRIES = 500  # hard cap so the file can never grow unbounded


def _visual_taste_path() -> Path:
    """Locate the LIVE visual_taste.json next to the exe (frozen) or backend dir.

    Same survival strategy as the guidelines file: PyInstaller extracts bundled
    files to a throwaway temp folder, so the EDITABLE copy lives NEXT TO THE
    EXE. On first run it is seeded from the in-code default; after that the
    copy next to the exe is authoritative and survives restarts.
    """
    if getattr(sys, "frozen", False):
        live = Path(sys.executable).resolve().parent / VISUAL_TASTE_FILENAME
        if live.exists():
            return live
        try:
            _write_default(live)
            logger.info("[VisualTaste] Seeded the visual taste file at %s from the built-in template.", live)
            return live
        except Exception as exc:
            logger.error("[VisualTaste] Could NOT seed the visual taste file at %s (%s) — starting empty.", live, exc)
            return live
    return Path(__file__).resolve().parent / VISUAL_TASTE_FILENAME


def _write_default(path: Path) -> None:
    path.write_text(json.dumps(_DEFAULT_DATA, indent=2, ensure_ascii=False), encoding="utf-8")


def load_visual_taste() -> dict[str, Any]:
    """Load the visual taste file, merging defaults for any missing keys."""
    path = _visual_taste_path()
    data: dict[str, Any] = {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            data = raw
        else:
            logger.warning("[VisualTaste] visual_taste.json is not a JSON object (found %s) — resetting to defaults.", type(raw).__name__)
    except FileNotFoundError:
        logger.info("[VisualTaste] No visual taste file yet at %s — starting from the built-in template.", path)
    except Exception as exc:
        logger.error("[VisualTaste] Could NOT read visual_taste.json at %s (%s) — starting from the built-in template.", path, exc)

    # Merge defaults so older/partial files never crash the snapshot builder.
    merged = json.loads(json.dumps(_DEFAULT_DATA))  # deep copy
    if data:
        for key in ("profile", "accuracy", "calibration_log"):
            if isinstance(data.get(key), (dict, list)):
                if isinstance(merged[key], dict) and isinstance(data[key], dict):
                    merged[key].update(data[key])
                else:
                    merged[key] = data[key]
    prof = merged.get("profile")
    if not isinstance(prof, dict):
        prof = {}
        merged["profile"] = prof
    prof.setdefault("criteria", {})
    prof.setdefault("notes", "")
    acc = merged.setdefault("accuracy", {})
    acc.setdefault("overall", {"match": 0, "partial": 0, "miss": 0})
    acc.setdefault("per_criterion", {})
    merged.setdefault("calibration_log", [])
    return merged


def save_visual_taste(data: dict[str, Any]) -> None:
    """Persist the visual taste file (best-effort; errors are logged loudly)."""
    path = _visual_taste_path()
    try:
        # Keep the log bounded: newest entries are kept, oldest are dropped.
        log = data.get("calibration_log")
        if isinstance(log, list) and len(log) > MAX_LOG_ENTRIES:
            data["calibration_log"] = log[-MAX_LOG_ENTRIES:]
            logger.info("[VisualTaste] Calibration log trimmed to the newest %d entries.", MAX_LOG_ENTRIES)
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        logger.info("[VisualTaste] Saved visual taste file to %s.", path)
    except Exception as exc:
        logger.error("[VisualTaste] Could NOT save visual_taste.json to %s (%s) — the update was LOST.", path, exc)


def render_profile_for_snapshot() -> str:
    """Render the SMALL distilled profile + accuracy tally for the snapshot.

    This is the ONLY part of the visual taste data that rides in every
    request. The full calibration log is on-request only (request_visual_log).
    Returns an empty string when nothing has been learned yet.
    """
    data = load_visual_taste()
    prof = data.get("profile") or {}
    criteria: dict[str, str] = prof.get("criteria") or {}
    notes = (prof.get("notes") or "").strip()
    acc = data.get("accuracy") or {}
    overall: dict[str, int] = acc.get("overall") or {}
    per_crit: dict[str, dict[str, int]] = acc.get("per_criterion") or {}
    rounds = len(data.get("calibration_log") or [])

    if not criteria and not notes and rounds == 0:
        return ""

    # UNIFIED EDIT (user mandate 2026-09-25): the criteria/notes lines are
    # rendered in the CANONICAL editable form (`key: value`) so the AI can copy
    # a line VERBATIM as the `find` of an `edit` action with target
    # `taste_profile`. Informational lines are prefixed with `# ` so they are
    # never mistaken for editable lines.
    lines = [
        "VISUAL TASTE PROFILE (editable memory — target: taste_profile; copy a line VERBATIM as `find`):",
        "  (what the user's preferences LOOK like — learned from image-analysis calibration rounds; BINDING input for prompt design and image analysis)",
    ]
    if criteria:
        for key, text in criteria.items():
            lines.append(f"{key}: {text}")
    else:
        lines.append("(no per-criterion taste lines learned yet)")
    if notes:
        lines.append(f"notes: {notes}")
    total = sum(int(overall.get(k, 0) or 0) for k in VALID_AGREEMENTS)
    if total:
        lines.append(
            f"# accuracy so far ({rounds} calibration round(s)): "
            f"{overall.get(AGREEMENT_MATCH, 0)} match / {overall.get(AGREEMENT_PARTIAL, 0)} partial / "
            f"{overall.get(AGREEMENT_MISS, 0)} miss. Weakest criteria first:"
        )
        ranked = sorted(
            ((k, v) for k, v in per_crit.items() if isinstance(v, dict)),
            key=lambda kv: (kv[1].get(AGREEMENT_MISS, 0) + kv[1].get(AGREEMENT_PARTIAL, 0)),
            reverse=True,
        )
        shown = 0
        for key, tally in ranked:
            if shown >= 5:
                break
            lines.append(
                f"#   {key}: {tally.get(AGREEMENT_MATCH, 0)} match / "
                f"{tally.get(AGREEMENT_PARTIAL, 0)} partial / {tally.get(AGREEMENT_MISS, 0)} miss"
            )
            shown += 1
    else:
        lines.append("# accuracy: no calibration rounds recorded yet.")
    lines.append("# The FULL calibration log (every prediction vs the user's verdict) is NOT shown here — request it with the request_visual_log action when you need to study your own past accuracy.")
    return "\n".join(lines)


def apply_profile_updates(updates: dict[str, str], notes: str | None = None) -> dict[str, Any]:
    """Apply user-approved updates to the distilled profile.

    `updates` maps criterion key -> new plain-English taste line (replaces the
    existing line for that criterion; empty string removes the line). `notes`
    replaces the general notes when not None. Returns a summary dict.
    """
    data = load_visual_taste()
    prof = data.setdefault("profile", {})
    crit = prof.setdefault("criteria", {})
    applied: list[str] = []
    for key, text in (updates or {}).items():
        key = str(key).strip()
        text = str(text or "").strip()
        if not key:
            continue
        if text:
            crit[key] = text
            applied.append(f"set {key}")
        elif key in crit:
            del crit[key]
            applied.append(f"removed {key}")
    if notes is not None:
        prof["notes"] = str(notes).strip()
        applied.append("updated general notes")
    save_visual_taste(data)
    logger.info("[VisualTaste] User-approved profile update applied: %s", ", ".join(applied) or "(nothing)")
    return {"ok": True, "applied": applied}


def record_calibration_round(
    image_name: str,
    predictions: dict[str, str],
    verdict: str,
    agreements: dict[str, str],
    self_score_notes: str,
) -> dict[str, Any]:
    """Append one calibration round (prediction vs the user's verdict) and
    update the accuracy tally. Called AFTER the user responds to an analysis —
    the user's response IS the consent for recording the round."""
    data = load_visual_taste()
    entry = {
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "image": image_name or "(unknown)",
        "predictions": {str(k): str(v) for k, v in (predictions or {}).items()},
        "user_verdict": str(verdict or ""),
        "agreements": {},
        "self_score_notes": str(self_score_notes or ""),
    }
    acc = data.setdefault("accuracy", {})
    overall = acc.setdefault("overall", {"match": 0, "partial": 0, "miss": 0})
    per_crit = acc.setdefault("per_criterion", {})
    for key, mark in (agreements or {}).items():
        key = str(key).strip()
        mark = str(mark).strip().lower()
        if not key or mark not in VALID_AGREEMENTS:
            logger.warning("[VisualTaste] Ignoring invalid agreement mark for %s: %r (expected one of %s)", key, mark, sorted(VALID_AGREEMENTS))
            continue
        entry["agreements"][key] = mark
        overall[mark] = int(overall.get(mark, 0) or 0) + 1
        tally = per_crit.setdefault(key, {"match": 0, "partial": 0, "miss": 0})
        tally[mark] = int(tally.get(mark, 0) or 0) + 1
    data.setdefault("calibration_log", []).append(entry)
    save_visual_taste(data)
    logger.info(
        "[VisualTaste] Calibration round recorded for %s: %d criterion mark(s) (%s).",
        entry["image"],
        len(entry["agreements"]),
        ", ".join(f"{k}={v}" for k, v in entry["agreements"].items()) or "none",
    )
    return {"ok": True, "rounds": len(data["calibration_log"])}


def render_calibration_log(criterion: str | None = None, limit: int = 20) -> str:
    """Render calibration-log entries for the on-demand request_visual_log attach.

    `criterion` optionally scopes the log to ONE criterion (only rounds that
    carry a mark for it are shown). `limit` caps how many rounds are returned
    (newest first). Returns a plain-English text block.
    """
    data = load_visual_taste()
    log: list[dict[str, Any]] = data.get("calibration_log") or []
    if criterion:
        criterion = criterion.strip()
        log = [e for e in log if criterion in (e.get("agreements") or {})]
    rounds = list(reversed(log))[: max(1, int(limit))]
    if not rounds:
        scope = f" for criterion '{criterion}'" if criterion else ""
        return f"(The calibration log has no recorded rounds{scope} — nothing to show yet.)"
    lines = [f"CALIBRATION LOG — {len(rounds)} most recent round(s)" + (f" scoped to criterion '{criterion}'" if criterion else "") + " (newest first):"]
    for e in rounds:
        lines.append(f"- {e.get('timestamp', '?')} | image: {e.get('image', '?')}")
        preds = e.get("predictions") or {}
        agr = e.get("agreements") or {}
        for key, mark in agr.items():
            lines.append(f"    {key}: predicted {preds.get(key, '(no prediction recorded)')} -> {mark.upper()}")
        verdict = (e.get("user_verdict") or "").strip()
        if verdict:
            lines.append(f"    user verdict: {verdict[:400]}")
        notes = (e.get("self_score_notes") or "").strip()
        if notes:
            lines.append(f"    self-score: {notes[:400]}")
    return "\n".join(lines)
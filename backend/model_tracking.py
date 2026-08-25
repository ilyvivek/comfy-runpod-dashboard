"""Model & generation tracking — the AI's persistent memory of what was tested.

This module stores every generation (model, LoRA, workflow, settings, output)
plus the user's feedback (liked/disliked, notes) in a JSON file next to the
exe. The AI assistant reads this file so it can learn the user's preferences
over time and use them to guide model selection, prompt design, and workflow
choices.

The file lives NEXT TO THE EXE (like the knowledge file) so it survives
restarts and is not wiped by PyInstaller's temp extraction folder.

All log messages are prefixed [Tracking] and written in plain English.
"""
from __future__ import annotations

import json
import logging
import sys
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("Tracking")

TRACKING_FILENAME = "model_tracking.json"

# The structured feedback criteria the user rates each generated image on.
# Each entry: key (stored in the tracking file), label (shown in the UI),
# and a plain-English description of what the rating captures. The assistant
# reads these so it knows exactly what the user is judging, and the frontend
# renders one slider per criterion. Ratings are 1..10.
FEEDBACK_CRITERIA: list[dict[str, str]] = [
    {"key": "realism", "label": "Realism", "description": "How photorealistic and believable the subject looks."},
    {"key": "cinematic", "label": "Cinematic effect", "description": "Lighting, depth, composition, and film look."},
    {"key": "breast_shape", "label": "Breast shape & size", "description": "How well the chest matches your preference."},
    {"key": "posing", "label": "Posing", "description": "Naturalness, elegance, and expressiveness of the pose."},
    {"key": "mood", "label": "Overall mood", "description": "The emotional feel and atmosphere of the image."},
    {"key": "facial_beauty", "label": "Facial beauty", "description": "The face, expression, and facial features."},
    {"key": "skin_texture", "label": "Skin & texture", "description": "Pores, subsurface scattering, and surface detail."},
    {"key": "body_proportions", "label": "Body proportions", "description": "Overall anatomy and proportions, not just the chest."},
    {"key": "creativity", "label": "Creativity / uniqueness", "description": "How original, interesting, and unique the image is."},
    {"key": "prompt_adherence", "label": "Prompt adherence", "description": "How well the image matched what you asked for."},
    {"key": "framing", "label": "Framing", "description": "How the subject is framed and composed within the shot."},
    {"key": "angles", "label": "Angles", "description": "The camera angles and perspectives used."},
]


def get_feedback_criteria() -> list[dict[str, str]]:
    """Return the shared feedback criteria list (used by the UI and the agent)."""
    return FEEDBACK_CRITERIA


def _tracking_path() -> Path:
    """Locate the tracking file next to the exe (frozen) or in the project root."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / TRACKING_FILENAME
    return Path(__file__).resolve().parent.parent / TRACKING_FILENAME


def _empty_store() -> dict[str, Any]:
    return {
        "generations": [],   # every generation with its full settings
        "feedback": [],      # user feedback entries (liked/disliked + notes)
        "preferences": {},   # learned preferences (updated by the AI)
    }


def load_tracking() -> dict[str, Any]:
    """Read the tracking file; return an empty store if missing/corrupt."""
    path = _tracking_path()
    if not path.exists():
        return _empty_store()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return _empty_store()
        # Ensure all keys exist even for older files.
        base = _empty_store()
        base.update(data)
        return base
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("[Tracking] Could not read %s (%s) — starting empty.", path, exc)
        return _empty_store()


def save_tracking(data: dict[str, Any]) -> None:
    """Write the tracking store to disk (atomic-ish: write temp then rename)."""
    path = _tracking_path()
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
        logger.info("[Tracking] Saved %d generation(s), %d feedback item(s) to %s.",
                    len(data.get("generations", [])), len(data.get("feedback", [])), path)
    except OSError as exc:
        logger.error("[Tracking] Could not write %s: %s", path, exc)


def record_generation(entry: dict[str, Any]) -> dict[str, Any]:
    """Append one generation record (settings + model + workflow + output)."""
    data = load_tracking()
    entry.setdefault("ts", time.time())
    entry.setdefault("feedback", None)  # None = not yet rated
    data.setdefault("generations", []).append(entry)
    # Keep the last 500 generations so the file stays small.
    data["generations"] = data["generations"][-500:]
    save_tracking(data)
    logger.info("[Tracking] Recorded generation: model=%s, workflow=%s, output=%s.",
                entry.get("checkpoint"), entry.get("workflow"), entry.get("output"))
    return {"ok": True, "count": len(data["generations"])}


def record_feedback(
    output: str,
    liked: bool,
    note: str = "",
    model: str = "",
    workflow: str = "",
    ratings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Attach user feedback to a generation (matched by output filename).

    `ratings` is an optional dict of criterion-key -> 1..10 score (the
    structured feedback the user gives per image). It is stored alongside the
    liked/disliked flag and free-text note so the AI can learn WHAT the user
    liked or disliked, not just whether they did.

    GUIDELINES SYSTEM (2026-08-25): submitting feedback marks the generation
    as an UNPROCESSED EPISODE (`distilled: False`) — the next assistant chat
    receives this episode (recipe + reaction) so the AI can distill it into
    the guidelines file. If the image ALREADY had feedback, the OLD feedback
    is preserved inside the new one as `previous_feedback`, so the AI can see
    the DIRECTION of the user's change, not just the final state.
    """
    data = load_tracking()
    gens = data.setdefault("generations", [])
    matched = False
    feedback: dict[str, Any] = {"liked": liked, "note": note, "ts": time.time()}
    if ratings:
        # Keep only known criteria keys, coerce to int, clamp to 1..10.
        known = {c["key"] for c in FEEDBACK_CRITERIA}
        clean: dict[str, Any] = {}
        for k, v in ratings.items():
            if k not in known:
                continue
            try:
                clean[k] = max(1, min(10, int(round(float(v)))))
            except (TypeError, ValueError):
                continue
        if clean:
            feedback["ratings"] = clean
    # Match by BASENAME so a feedback sent with just the filename (as the
    # frontend does) attaches to the generation record that stores the full
    # path. Without this the feedback landed in the standalone array with
    # empty model/workflow, and average_ratings (computed only from generation
    # records) never saw it — the AI could not learn from the ratings.
    def _basename(p: Any) -> str:
        return str(p).replace("\\", "/").rsplit("/", 1)[-1]

    target = _basename(output)
    matched_path: str | None = None
    for g in gens:
        if _basename(g.get("output")) == target:
            # Preserve the PREVIOUS feedback (if any) inside the new one so
            # the AI sees how the user CHANGED their mind, not just the end
            # state (user mandate 2026-08-25).
            prior = g.get("feedback")
            if prior:
                feedback["previous_feedback"] = {
                    "liked": prior.get("liked"),
                    "note": prior.get("note") or "",
                    **({"ratings": prior.get("ratings")} if prior.get("ratings") else {}),
                }
                logger.info("[Tracking] Image %s was RE-RATED: old liked=%s -> new liked=%s.", target, prior.get("liked"), liked)
            g["feedback"] = feedback
            # This generation becomes an UNPROCESSED EPISODE for the AI.
            g["distilled"] = False
            matched = True
            matched_path = str(g.get("output") or "")
            break
    if not matched:
        # No matching generation record — store feedback standalone.
        data.setdefault("feedback", []).append({
            "output": output, "liked": liked, "note": note,
            "model": model, "workflow": workflow, "ts": time.time(),
            "distilled": False,
            **({"ratings": feedback.get("ratings")} if feedback.get("ratings") else {}),
        })
    # Also embed the feedback into the PNG itself so the image, its recipe,
    # and the user's feedback stay together forever (user mandate 2026-08-25).
    if matched_path:
        try:
            from backend.image_metadata import write_feedback_metadata
            from pathlib import Path as _Path
            write_feedback_metadata(_Path(matched_path), feedback)
        except Exception as exc:
            logger.warning("[Tracking] Could not write feedback into the PNG metadata for %s: %s", matched_path, exc)
    save_tracking(data)
    logger.info(
        "[Tracking] Feedback recorded for %s: %s (%s) ratings=%s.",
        output, "liked" if liked else "disliked", note or "no note",
        sorted(feedback.get("ratings", {}).keys()),
    )
    return {"ok": True, "matched": matched}


def update_preferences(prefs: dict[str, Any]) -> dict[str, Any]:
    """Merge learned preferences into the store (called by the AI)."""
    data = load_tracking()
    data.setdefault("preferences", {}).update(prefs)
    save_tracking(data)
    logger.info("[Tracking] Preferences updated: %s", list(prefs.keys()))
    return {"ok": True, "preferences": data["preferences"]}


def get_summary() -> dict[str, Any]:
    """A compact, secret-free summary for the assistant's state snapshot."""
    data = load_tracking()
    gens = data.get("generations", [])
    feedback = data.get("feedback", [])
    liked = sum(1 for g in gens if (g.get("feedback") or {}).get("liked"))
    disliked = sum(1 for g in gens if (g.get("feedback") or {}).get("liked") is False)
    # Average rating per criterion across ALL rated images — both generation
    # records AND standalone feedback entries (older feedback that predates the
    # basename-match fix lives in the standalone array). The AI uses this to
    # know which aspects the user consistently likes or dislikes.
    rating_sums: dict[str, float] = {}
    rating_counts: dict[str, int] = {}
    for g in gens:
        fb = g.get("feedback") or {}
        for k, v in (fb.get("ratings") or {}).items():
            rating_sums[k] = rating_sums.get(k, 0.0) + float(v)
            rating_counts[k] = rating_counts.get(k, 0) + 1
    for fb in feedback:
        for k, v in (fb.get("ratings") or {}).items():
            rating_sums[k] = rating_sums.get(k, 0.0) + float(v)
            rating_counts[k] = rating_counts.get(k, 0) + 1
    avg_ratings = {
        k: round(rating_sums[k] / rating_counts[k], 1)
        for k in rating_counts
    }
    # Written feedback + per-image ratings, newest first — the raw evidence
    # the assistant turns into calibration rules (user mandate 2026-08-25).
    notes: list[dict[str, Any]] = []
    for g in gens:
        fb = g.get("feedback")
        if fb:
            notes.append({
                "output": g.get("output"), "model": g.get("checkpoint"),
                "liked": fb.get("liked"), "note": fb.get("note") or "",
                "ratings": fb.get("ratings") or {}, "ts": fb.get("ts") or g.get("ts", 0),
            })
    for fb in feedback:
        notes.append({
            "output": fb.get("output"), "model": fb.get("model"),
            "liked": fb.get("liked"), "note": fb.get("note") or "",
            "ratings": fb.get("ratings") or {}, "ts": fb.get("ts", 0),
        })
    notes.sort(key=lambda n: n.get("ts") or 0, reverse=True)

    # ---- Correlation summary (user mandate 2026-08-25) ----
    # Join each generation's recipe (model, GPU, workflow, LoRA, settings) with
    # its feedback outcome so the AI can see WHICH components produce good vs.
    # bad images. Only generations that have been rated contribute.
    def _basename(p: Any) -> str:
        return str(p).replace("\\", "/").rsplit("/", 1)[-1]

    # Map basename -> feedback for standalone entries too, so a rated image
    # whose generation record predates the basename-match fix still correlates.
    standalone_fb: dict[str, dict[str, Any]] = {}
    for fb in feedback:
        standalone_fb[_basename(fb.get("output"))] = fb

    correlations: list[dict[str, Any]] = []
    for g in gens:
        fb = g.get("feedback")
        if fb is None:
            fb = standalone_fb.get(_basename(g.get("output")))
        if not fb:
            continue
        correlations.append({
            "output": _basename(g.get("output")),
            "model": g.get("checkpoint") or "",
            "gpu": g.get("gpu") or "",
            "workflow": g.get("workflow") or "",
            "loras": g.get("loras") or [],
            "steps": g.get("steps"),
            "cfg": g.get("cfg"),
            "sampler": g.get("sampler") or "",
            "scheduler": g.get("scheduler") or "",
            "liked": fb.get("liked"),
            "ratings": fb.get("ratings") or {},
            "note": fb.get("note") or "",
        })
    correlations.sort(key=lambda c: c.get("output") or "", reverse=True)

    return {
        "generation_count": len(gens),
        "feedback_count": len(feedback) + liked + disliked,
        "liked_count": liked,
        "disliked_count": disliked,
        "preferences": data.get("preferences", {}),
        "average_ratings": avg_ratings,
        "correlations": correlations,
        "recent_generations": gens[-10:],
        "feedback_notes": notes[:10],
    }


# ------------------------------------------------------------------ Episodes (guidelines learning feed)
#
# GUIDELINES SYSTEM (2026-08-25, user mandate): the AI never sees raw
# ratings/notes/correlations anymore. It sees EPISODES — one image's full
# recipe plus the user's reaction — ONLY while they are unprocessed
# (`distilled` is not True). Once an approved edit_guidelines action names an
# episode as distilled, it disappears from the AI's view forever. This is the
# entire raw-data surface the AI gets; everything else lives in the
# guidelines file as generalized rules.

def _basename(p: Any) -> str:
    """Normalize any stored path/URL to its bare filename (module-level so the
    episode functions and record_feedback share one definition)."""
    return str(p).replace("\\", "/").rsplit("/", 1)[-1]


def get_unprocessed_episodes(limit: int = 8) -> list[dict[str, Any]]:
    """Return the most recent UNPROCESSED episodes (recipe + user reaction).

    An episode exists for every generation (or standalone feedback entry)
    that HAS feedback but has NOT been distilled into the guidelines file.
    Oldest-first ordering inside the returned list keeps the AI's reading
    order stable; selection is newest-first so recent feedback wins when
    there are more than `limit`.
    """
    data = load_tracking()
    gens = data.get("generations", [])
    episodes: list[dict[str, Any]] = []

    def _episode_from_record(g: dict[str, Any]) -> dict[str, Any]:
        fb = g.get("feedback") or {}
        ep = {
            "output": _basename(g.get("output")),
            "prompt": g.get("prompt") or "",
            "negative_prompt": g.get("negative_prompt") or "",
            "checkpoint": g.get("checkpoint") or "",
            "loras": g.get("loras") or [],
            "workflow": g.get("workflow") or "",
            "gpu": g.get("gpu") or "",
            "steps": g.get("steps"),
            "cfg": g.get("cfg"),
            "sampler": g.get("sampler") or "",
            "scheduler": g.get("scheduler") or "",
            "seed": g.get("seed"),
            "liked": fb.get("liked"),
            "note": fb.get("note") or "",
            "ratings": fb.get("ratings") or {},
            "previous_feedback": fb.get("previous_feedback") or None,
            "ts": fb.get("ts") or g.get("ts", 0),
        }
        return ep

    for g in gens:
        fb = g.get("feedback")
        if not fb:
            continue  # unrated — no episode yet
        if g.get("distilled"):
            continue  # already distilled into the guidelines file
        episodes.append(_episode_from_record(g))

    # Standalone feedback entries (image predates its generation record).
    standalone_fb: dict[str, dict[str, Any]] = {}
    for fb in data.get("feedback", []):
        if fb.get("distilled"):
            continue
        key = _basename(fb.get("output"))
        standalone_fb[key] = fb

    covered = {ep["output"] for ep in episodes}
    for key, fb in standalone_fb.items():
        if key in covered:
            continue
        # Rebuild a minimal episode from PNG-embedded metadata if possible;
        # fall back to whatever fields the feedback entry itself carries.
        recipe = _recipe_from_png(key)
        episodes.append({
            "output": key,
            "prompt": recipe.get("positive") or "",
            "negative_prompt": recipe.get("negative") or "",
            "checkpoint": recipe.get("checkpoint") or fb.get("model") or "",
            "loras": [],
            "workflow": fb.get("workflow") or "",
            "gpu": "",
            "steps": recipe.get("steps"),
            "cfg": recipe.get("cfg"),
            "sampler": recipe.get("sampler") or "",
            "scheduler": recipe.get("scheduler") or "",
            "seed": recipe.get("seed"),
            "liked": fb.get("liked"),
            "note": fb.get("note") or "",
            "ratings": fb.get("ratings") or {},
            "previous_feedback": None,
            "ts": fb.get("ts", 0),
        })

    episodes.sort(key=lambda e: e.get("ts") or 0, reverse=True)
    selected = episodes[:limit]
    selected.reverse()  # oldest first — stable reading order for the AI
    if selected:
        logger.info("[Tracking] Feeding %d unprocessed episode(s) to the assistant (of %d pending).",
                    len(selected), len(episodes))
    return selected


def _recipe_from_png(filename: str) -> dict[str, Any]:
    """Best-effort recipe read from a saved PNG's embedded ComfyUI metadata."""
    try:
        from backend.config import OUTPUT_DIR
        from backend.image_metadata import extract_generation_info, summarize_graph

        matches = [p for p in OUTPUT_DIR.rglob(filename) if p.is_file()]
        if not matches:
            return {}
        info = extract_generation_info(matches[0])
        summary = summarize_graph(info["graph"]) if info else {}
        return {
            "positive": summary.get("positive"),
            "negative": summary.get("negative"),
            "checkpoint": summary.get("checkpoint"),
            "steps": summary.get("steps"),
            "cfg": summary.get("cfg"),
            "sampler": summary.get("sampler"),
            "scheduler": summary.get("scheduler"),
            "seed": summary.get("seed"),
        }
    except Exception as exc:
        logger.warning("[Tracking] Could not read recipe metadata from %s: %s", filename, exc)
        return {}


def mark_episodes_distilled(outputs: list[str]) -> int:
    """Flag episodes as CONSUMED (distilled into the guidelines file).

    Called when the user approves an edit_guidelines action that names the
    episodes it distilled. Matching is by basename. Returns how many
    episodes were marked — logged so a mismatch is visible in plain English.
    """
    if not outputs:
        return 0
    data = load_tracking()
    targets = {_basename(o) for o in outputs if o}
    marked = 0
    for g in data.get("generations", []):
        if _basename(g.get("output")) in targets and not g.get("distilled"):
            g["distilled"] = True
            marked += 1
    for fb in data.get("feedback", []):
        if _basename(fb.get("output")) in targets and not fb.get("distilled"):
            fb["distilled"] = True
            marked += 1
    if marked:
        save_tracking(data)
    logger.info("[Tracking] Marked %d episode(s) distilled (requested: %d). Expected %d pending of the requested, found %d.",
                marked, len(targets), len(targets), marked)
    return marked
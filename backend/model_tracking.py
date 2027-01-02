"""Model & generation tracking — the AI's persistent memory of what was tested.

This module stores every generation (model, LoRA, workflow, settings, output)
plus the user's feedback (their own words — text-only, no numeric ratings or
like/dislike buttons, user mandate 2026-09-20) in a JSON file next to the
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
import threading
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("Tracking")

TRACKING_FILENAME = "model_tracking.json"

# The feedback criteria the user is invited to comment on for each generated
# image. Each entry: key (stable identifier), label (shown in the UI), and a
# plain-English description of what the aspect captures. The frontend renders
# these as a scannable list in the feedback window. Feedback is TEXT-ONLY
# (user mandate 2026-09-20): the user writes their opinion in their own words
# — there are no numeric ratings and no like/dislike buttons.
FEEDBACK_CRITERIA: list[dict[str, str]] = [
    {"key": "realism", "label": "Realism", "description": "How photorealistic and believable the subject looks."},
    {"key": "cinematic", "label": "Cinematic effect", "description": "Depth, composition, and film look."},
    {"key": "lighting", "label": "Lighting", "description": "How the light falls — direction, color, contrast, and mood it creates."},
    {"key": "clothing", "label": "Clothing", "description": "What the subject wears — style, fit, fabric, and how well it suits the scene."},
    {"key": "breast_shape", "label": "Breast shape & size", "description": "How well the chest matches your preference."},
    {"key": "posing", "label": "Posing", "description": "Naturalness, elegance, and expressiveness of the pose."},
    {"key": "mood", "label": "Overall mood", "description": "The emotional feel and atmosphere of the image."},
    {"key": "facial_beauty", "label": "Facial beauty", "description": "The face, expression, and facial features."},
    {"key": "skin_texture", "label": "Skin & texture", "description": "Pores, subsurface scattering, and surface detail."},
    {"key": "body_proportions", "label": "Body proportions / physique", "description": "Overall anatomy, proportions, and physique — muscle tone, softness, thickness (user request 2026-09-25: physique made explicit in the label)."},
    {"key": "creativity", "label": "Creativity / uniqueness", "description": "How original, interesting, and unique the image is."},
    {"key": "originality", "label": "Originality", "description": "How fresh the STORY and CONCEPT are — a scene idea you have not seen many times before, vs the same familiar setups."},
    {"key": "prompt_adherence", "label": "Prompt adherence", "description": "How well the image matched what you asked for."},
    {"key": "framing", "label": "Framing", "description": "How the subject is framed and composed within the shot."},
    {"key": "angles", "label": "Angles", "description": "The camera angles and perspectives used."},
    {"key": "color_grading", "label": "Color grading", "description": "The color palette and grading — warmth/coolness, contrast curve, tint, and how the colors serve the mood (user request 2026-09-24)."},
    # SIX NEW VISUAL-ANALYSIS CRITERIA (user-approved 2026-09-25, visual taste
    # analysis plan): photography/technical aspects the AI's vision analysis and
    # the feedback window share 1:1 so per-criterion calibration lines up.
    {"key": "depth_of_field", "label": "Depth of field & focus", "description": "Sharpness falloff, bokeh quality, and whether the focus lands where it should."},
    {"key": "hands_feet", "label": "Hands & feet", "description": "Anatomy, finger count, and natural placement — a common AI-image failure point."},
    {"key": "hair", "label": "Hair rendering", "description": "Strand realism and how the hair catches light, vs painted clumps."},
    {"key": "eyes", "label": "Eye quality", "description": "Symmetry, catchlights, gaze direction, and overall believability of the eyes."},
    {"key": "background", "label": "Background & environment", "description": "Does the setting hold together — coherent objects and space, no melted or nonsensical elements."},
    {"key": "artifacts", "label": "Technical artifacts", "description": "Generation noise, banding, warped edges, melted details, and other visible defects."},
    {"key": "genitals", "label": "Genitals", "description": "How well the genitals are rendered — anatomy, detail, and believability (user request 2026-09-25)."},
    {"key": "composition", "label": "Composition", "description": "Rule of thirds, leading lines, visual flow, and how the elements are arranged in the frame (user request 2026-09-25)."},
    {"key": "artistic_style", "label": "Artistic style", "description": "The stylistic choices — grain, film look, and the type of image/photography (user request 2026-09-25)."},
    # VIDEO CRITERIA (user mandate 2026-11-28): a clip is judged for MOTION, not
    # only for its look. These carry media "video" so the feedback window shows
    # them ONLY when the open item is a clip, and the AI knows they never apply
    # to a still image. Every criterion above applies to both.
    {"key": "motion_realism", "label": "Motion realism", "media": "video", "description": "How believable the movement is — weight, physics and natural pacing, not warped or melting."},
    {"key": "temporal_consistency", "label": "Temporal consistency", "media": "video", "description": "The picture stays stable frame to frame — no flicker, shimmering or morphing between frames."},
    {"key": "identity_lock", "label": "Identity lock", "media": "video", "description": "The subject stays the same person through the whole clip — the face and body do not drift."},
    {"key": "anatomy_stability", "label": "Anatomy stability", "media": "video", "description": "Hands, fingers, limbs and genitals stay correct and stable throughout the motion."},
    {"key": "camera_move", "label": "Camera move", "media": "video", "description": "The camera movement is smooth and intentional, not drifting or jittering."},
    {"key": "quality_through_clip", "label": "Quality held through the clip", "media": "video", "description": "The image quality and detail at the end match the start — no decay."},
    {"key": "pacing", "label": "Pacing", "media": "video", "description": "The action unfolds at a natural speed — neither rushed nor frozen."},
    {"key": "audio_fit", "label": "Audio fit", "media": "video", "description": "The generated sound and any speech match the visible action and the mouth."},
]


def get_feedback_criteria() -> list[dict[str, str]]:
    """Return the shared feedback criteria list (used by the UI and the agent)."""
    return FEEDBACK_CRITERIA


def _tracking_path() -> Path:
    """Locate the tracking file in the ONE data store (user mandate 2026-09-25)."""
    from backend.data_paths import data_file
    return data_file(TRACKING_FILENAME)


def _empty_store() -> dict[str, Any]:
    return {
        "generations": [],   # every generation with its full settings
        "feedback": [],      # user feedback entries (text notes)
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


_SAVE_LOCK = threading.Lock()


def save_tracking(data: dict[str, Any]) -> None:
    """Write the tracking store to disk (atomic-ish: write temp then rename) on a background thread."""
    path = _tracking_path()
    payload = json.dumps(data, indent=2, ensure_ascii=False)
    gen_count = len(data.get("generations", []))
    fb_count = len(data.get("feedback", []))

    def _write() -> None:
        with _SAVE_LOCK:
            try:
                tmp = path.with_suffix(".tmp")
                tmp.write_text(payload, encoding="utf-8")
                tmp.replace(path)
                logger.info("[Tracking] Saved %d generation(s), %d feedback item(s) to %s.",
                            gen_count, fb_count, path)
            except OSError as exc:
                logger.error("[Tracking] Could not write %s: %s", path, exc)

    threading.Thread(target=_write, daemon=True, name="tracking-save").start()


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


# Saves closer together than this are one edit of the same note (it autosaves while typing).
NOTE_EDIT_GAP_SECONDS = 120


def record_feedback(
    output: str,
    note: str = "",
    model: str = "",
    workflow: str = "",
) -> dict[str, Any]:
    """Attach user feedback to a generation (matched by output filename).

    TEXT-ONLY FEEDBACK (user mandate 2026-09-20): the user's feedback is
    their own words typed in a free-text box — there are no numeric ratings
    and no like/dislike buttons. The note is stored alongside the generation
    so the AI can learn WHAT the user liked or disliked.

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
    # "shared": written since the Create and Experiments pages share one note per image.
    feedback: dict[str, Any] = {"note": note, "ts": time.time(), "shared": True}
    # Match by BASENAME so a feedback sent with just the filename (as the
    # frontend does) attaches to the generation record that stores the full
    # path.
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
            if prior and prior.get("shared") and feedback["ts"] - (prior.get("ts") or 0) < NOTE_EDIT_GAP_SECONDS:
                # Autosave while the user is still typing: keep the note from
                # before this edit, not the half-typed text saved a moment ago.
                if prior.get("previous_feedback"):
                    feedback["previous_feedback"] = prior["previous_feedback"]
            elif prior:
                feedback["previous_feedback"] = {
                    "note": prior.get("note") or "",
                }
                logger.info("[Tracking] Image %s was RE-RATED: old note=%r -> new note=%r.", target, prior.get("note"), note)
            g["feedback"] = feedback
            # This generation becomes an UNPROCESSED EPISODE for the AI.
            g["distilled"] = False
            matched = True
            matched_path = str(g.get("output") or "")
            break
    if not matched:
        # No matching generation record — store feedback standalone, one entry per
        # image: the newest earlier entry is updated so autosaves do not pile up.
        entry = {
            "output": output, "note": note,
            "model": model, "workflow": workflow, "ts": feedback["ts"],
            "distilled": False, "shared": True,
        }
        rows = data.setdefault("feedback", [])
        older = [f for f in rows if _basename(f.get("output")) == target]
        if older:
            newest = max(older, key=lambda f: f.get("ts") or 0)
            newest.update({k: v for k, v in entry.items() if v != "" or k == "note"})
        else:
            rows.append(entry)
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
        "[Tracking] Feedback recorded for %s: %s.",
        output, note or "no note",
    )
    return {"ok": True, "matched": matched}


def get_notes() -> dict[str, dict[str, Any]]:
    """File name -> the newest saved note for that image."""
    data = load_tracking()
    rows = [(g.get("output"), g.get("feedback")) for g in data.get("generations", [])]
    rows += [(f.get("output"), f) for f in data.get("feedback", [])]
    notes: dict[str, dict[str, Any]] = {}
    for output, fb in rows:
        if not fb:
            continue
        name = str(output).replace("\\", "/").rsplit("/", 1)[-1]
        ts = fb.get("ts") or 0
        if name not in notes or ts >= notes[name]["ts"]:
            notes[name] = {"note": fb.get("note") or "", "ts": ts, "shared": bool(fb.get("shared"))}
    return notes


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
    # Written feedback, newest first — the raw evidence the assistant turns
    # into calibration rules (user mandate 2026-08-25). Feedback is TEXT-ONLY
    # (user mandate 2026-09-20): the user's own words, no numeric ratings and
    # no like/dislike verdicts.
    notes: list[dict[str, Any]] = []
    for g in gens:
        fb = g.get("feedback")
        if fb and fb.get("note"):
            notes.append({
                "output": g.get("output"), "model": g.get("checkpoint"),
                "note": fb.get("note") or "", "ts": fb.get("ts") or g.get("ts", 0),
            })
    for fb in feedback:
        if not fb.get("note"):
            continue
        notes.append({
            "output": fb.get("output"), "model": fb.get("model"),
            "note": fb.get("note") or "", "ts": fb.get("ts", 0),
        })
    notes.sort(key=lambda n: n.get("ts") or 0, reverse=True)

    return {
        "generation_count": len(gens),
        "feedback_count": len(feedback) + sum(1 for g in gens if g.get("feedback")),
        "preferences": data.get("preferences", {}),
        "recent_generations": gens[-10:],
        "feedback_notes": notes[:10],
    }


# ------------------------------------------------------------------ Episodes (guidelines learning feed)
#
# GUIDELINES SYSTEM (2026-08-25, user mandate): the AI never sees raw
# notes/correlations anymore. It sees EPISODES — one image's full
# recipe plus the user's reaction — ONLY while they are unprocessed
# (`distilled` is not True). Once an approved edit_guidelines action names an
# episode as distilled, it disappears from the AI's view forever. This is the
# entire raw-data surface the AI gets; everything else lives in the
# guidelines file as generalized rules.

def _basename(p: Any) -> str:
    """Normalize any stored path/URL to its bare filename (module-level so the
    episode functions and record_feedback share one definition)."""
    return str(p).replace("\\", "/").rsplit("/", 1)[-1]


def get_episode(output: str) -> dict[str, Any] | None:
    """Build ONE episode (full recipe + the user's reaction) for an image.

    CONSENT MODEL (user mandate 2026-08-25, tightening the original design):
    episodes are NEVER fed automatically. This is called only when the user
    SUBMITS feedback on an image — that submission is the explicit trigger —
    and the returned episode is attached to the next chat message exactly
    once. Works for OLD images too: if no generation record exists (or it
    lacks fields), the recipe is rebuilt from the PNG's embedded metadata.
    Returns None when nothing is known about the filename.
    """
    data = load_tracking()
    target = _basename(output)

    for g in data.get("generations", []):
        if _basename(g.get("output")) != target:
            continue
        fb = g.get("feedback") or {}
        return {
            "output": target,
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
            "note": fb.get("note") or "",
            "previous_feedback": fb.get("previous_feedback") or None,
        }

    # No generation record — rebuild from PNG-embedded metadata plus any
    # standalone feedback entry (old images from before the tracking fix).
    fb = max((f for f in data.get("feedback", []) if _basename(f.get("output")) == target),
             key=lambda f: f.get("ts") or 0, default=None)
    recipe = _recipe_from_png(target)
    if not fb and not recipe:
        return None
    return {
        "output": target,
        "prompt": recipe.get("positive") or "",
        "negative_prompt": recipe.get("negative") or "",
        "checkpoint": recipe.get("checkpoint") or (fb or {}).get("model") or "",
        "loras": [],
        "workflow": (fb or {}).get("workflow") or "",
        "gpu": "",
        "steps": recipe.get("steps"),
        "cfg": recipe.get("cfg"),
        "sampler": recipe.get("sampler") or "",
        "scheduler": recipe.get("scheduler") or "",
        "seed": recipe.get("seed"),
        "note": (fb or {}).get("note") or "",
        "previous_feedback": None,
    }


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
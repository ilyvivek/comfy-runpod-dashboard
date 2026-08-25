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
) -> dict[str, Any]:
    """Attach user feedback to a generation (matched by output filename)."""
    data = load_tracking()
    gens = data.setdefault("generations", [])
    matched = False
    for g in gens:
        if g.get("output") == output:
            g["feedback"] = {"liked": liked, "note": note, "ts": time.time()}
            matched = True
            break
    if not matched:
        # No matching generation record — store feedback standalone.
        data.setdefault("feedback", []).append({
            "output": output, "liked": liked, "note": note,
            "model": model, "workflow": workflow, "ts": time.time(),
        })
    save_tracking(data)
    logger.info("[Tracking] Feedback recorded for %s: %s (%s).", output, "liked" if liked else "disliked", note or "no note")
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
    return {
        "generation_count": len(gens),
        "feedback_count": len(feedback) + liked + disliked,
        "liked_count": liked,
        "disliked_count": disliked,
        "preferences": data.get("preferences", {}),
        "recent_generations": gens[-10:],
    }
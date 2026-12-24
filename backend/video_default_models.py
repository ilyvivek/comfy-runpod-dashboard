"""The VIDEO default model sets - one standing file set per video model choice.

USER DECISION (2026-12-22): like the image default stack (backend/default_models.py), each video
model choice has a saved standing set, so the agent only NAMES the model choice and the app
downloads the right files (no re-typing of every model). The sets live in ONE data file
(`video_default_models.json`, via data_file) keyed by model choice. The code seed below is used
only while the file (or that choice's entry) does not exist; a change to a saved set needs the
user's approval (see backend/default_models_api.py).

Model choices (keys): minimax (H3), wan22 (Wan 2.2 text-to-video), wan22_i2v (Wan 2.2
image-to-video), wanh3 (WanH3 Hybrid), wani2vh3 (pseudo-hybrid).

Every filename in the seed below is a file the matching graph builder in backend/recipe_library.py
loads (see the "from" comment on each group). The image stack is NOT part of a video set; the
early pod start adds it separately for the opening still. The H3 draft LoRA stays an add-on.
Stable Video Infinity LoRAs and the Wan I2V pair for long Wan clips are added by the app itself
(recipe_library.svi_extra_models), so they are not in the sets.

All log lines are prefixed [VideoDefaults] and written in plain English.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any

from backend.data_paths import data_file
from backend.recipe_library import _VIDEO_FAMILY_DEFAULTS, load_library

logger = logging.getLogger("VideoDefaults")

VIDEO_DEFAULT_FILENAME = "video_default_models.json"
DEFAULT_VIDEO_CHOICE = "minimax"

# label + which _VIDEO_FAMILY_DEFAULTS entry gives fps / canvas / frame grid.
VIDEO_CHOICES: dict[str, dict[str, str]] = {
    "minimax": {"label": "MiniMax H3 default set", "family": "minimax"},
    "wan22": {"label": "Wan 2.2 text-to-video default set", "family": "wan22"},
    "wan22_i2v": {"label": "Wan 2.2 image-to-video default set", "family": "wan22"},
    "wanh3": {"label": "WanH3 Hybrid default set", "family": "wanh3"},
    "wani2vh3": {"label": "Pseudo-hybrid default set", "family": "wani2vh3"},
}

# --- seed file groups (type, filename) ---
# H3 alone: recipe_library.py H3 builder loads the fp8 pruned checkpoint, the nvfp4 text encoder, the video VAE and
# the audio VAE (same four files as agent_loop._H3_EARLY_FILES, which the early start used before this module).
_H3_FILES = [
    ("checkpoints", "minimax_h3_fl2va_pruned_fp8_scaled.safetensors"),
    ("text_encoders", "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"),
    ("vae", "minimax_h3_video_vae_fp16.safetensors"),
    ("vae", "minimax_h3_audio_vae_fp32.safetensors"),
]
# Wan 2.2 14B: the text-to-video / image-to-video experts (high + low noise), the umt5 encoder and the Wan VAE
# (recipe_library.py _build_wanh3_video_graph / _build_wani2vh3_video_graph "missing" list; _WAN_I2V_HIGH / _WAN_I2V_LOW).
_WAN_T2V = [
    ("diffusion_models", "wan2.2_t2v_high_noise_14B_fp8_scaled.safetensors"),
    ("diffusion_models", "wan2.2_t2v_low_noise_14B_fp8_scaled.safetensors"),
]
_WAN_I2V = [
    ("diffusion_models", "wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors"),
    ("diffusion_models", "wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors"),
]
_WAN_SHARED = [
    ("text_encoders", "umt5_xxl_fp8_e4m3fn_scaled.safetensors"),
    ("vae", "wan_2.1_vae.safetensors"),
]
# Pseudo-hybrid converts the Wan clip 16 -> 24 fps with a frame-interpolation model (recipe_library.py
# _build_wani2vh3_video_graph requires interpolate_model; main.py picks the queued model of type frame_interpolation).
_INTERP = [("frame_interpolation", "rife_v4.26.safetensors")]

_SEED_GROUPS: dict[str, list[tuple[str, str]]] = {
    "minimax": _H3_FILES,
    "wan22": _WAN_T2V + _WAN_SHARED,
    "wan22_i2v": _WAN_I2V + _WAN_SHARED,
    "wanh3": _WAN_T2V + [_H3_FILES[0]] + _WAN_SHARED + _H3_FILES[1:],
    "wani2vh3": _WAN_I2V + [_H3_FILES[0]] + _WAN_SHARED + _H3_FILES[1:] + _INTERP,
}


def _seed(choice: str) -> list[dict[str, Any]]:
    return [{"filename": fn, "type": t} for t, fn in _SEED_GROUPS.get(choice, [])]


def _path():
    return data_file(VIDEO_DEFAULT_FILENAME)


def _norm(ref: dict[str, Any]) -> dict[str, Any] | None:
    filename = str(ref.get("filename") or "").strip()
    if not filename:
        return None
    mtype = str(ref.get("type") or ref.get("model_type") or "").strip().lower()
    if mtype == "models":
        mtype = "checkpoints"
    out: dict[str, Any] = {"filename": filename, "type": mtype}
    if ref.get("strength") is not None:
        try:
            out["strength"] = float(ref.get("strength"))
        except (TypeError, ValueError):
            pass
    return out


def label_for(choice: str) -> str:
    return (VIDEO_CHOICES.get(choice) or {}).get("label") or choice


def normalise_choice(text: str) -> str:
    """Map a model-choice word the AI wrote to one of VIDEO_CHOICES; '' when unknown."""
    t = re.sub(r"[^a-z0-9]+", "", str(text or "").lower())
    if not t:
        return ""
    if t in VIDEO_CHOICES:
        return t
    if "wani2vh3" in t or "pseudo" in t:
        return "wani2vh3"
    if "wanh3" in t or "hybrid" in t:
        return "wanh3"
    if "wan" in t and "i2v" in t:
        return "wan22_i2v"
    if "wan" in t:
        return "wan22"
    if "minimax" in t or "h3" in t:
        return "minimax"
    return ""


def _read_file() -> dict[str, list[dict[str, Any]]]:
    path = _path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        sets = data.get("sets") if isinstance(data, dict) else None
        if not isinstance(sets, dict):
            raise ValueError("video_default_models.json has no 'sets' object")
        out: dict[str, list[dict[str, Any]]] = {}
        for key, rows in sets.items():
            if isinstance(rows, list):
                refs = [m for m in (_norm(x) for x in rows if isinstance(x, dict)) if m]
                if refs:
                    out[str(key)] = refs
        return out
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        logger.warning("[VideoDefaults] Could not read %s (%s) - using the built-in sets.", path, exc)
        return {}


def get_set(choice: str) -> list[dict[str, Any]]:
    """The saved set for a model choice, or the code seed while none is saved."""
    saved = _read_file()
    if choice in saved:
        return [dict(m) for m in saved[choice]]
    return _seed(choice)


def all_sets() -> dict[str, dict[str, Any]]:
    return {k: {"label": v["label"], "models": get_set(k)} for k, v in VIDEO_CHOICES.items()}


def validate(choice: str, models: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalise + check a proposed set. Raises ValueError when it cannot work at all."""
    if choice not in VIDEO_CHOICES:
        raise ValueError(f"Unknown video model choice '{choice}'. Use one of: {', '.join(VIDEO_CHOICES)}.")
    refs = [m for m in (_norm(x) for x in (models or []) if isinstance(x, dict)) if m]
    if not refs:
        raise ValueError("A video default set cannot be empty.")
    if not any(m["type"] in ("checkpoints", "diffusion_models") for m in refs):
        raise ValueError("A video default set needs at least one base model (checkpoint or diffusion model).")
    return refs


def save_set(choice: str, models: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Persist one model choice's set (called only after the user approved it)."""
    refs = validate(choice, models)
    current = _read_file()
    sets = {k: (current.get(k) or _seed(k)) for k in VIDEO_CHOICES}
    sets[choice] = refs
    data = {"version": 1, "updated_at": datetime.now(timezone.utc).isoformat(), "sets": sets}
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
    logger.info("[VideoDefaults] Saved the %s: %d model(s) -> %s", label_for(choice), len(refs), path)
    return refs


def resolve(
    choice: str,
    add_models: list[dict[str, Any]] | None = None,
    remove_models: list[str] | None = None,
    strengths: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Saved set for `choice` + add_models - remove_models, as full model dicts (url, size_mb from the library).

    Same rules as default_models.resolve: dedupe by filename, an added strength wins, extras never touch the
    saved set. A model with no library URL is skipped with a LOUD warning; ValueError only when no base model
    remains. Returns (models, notes)."""
    if choice not in VIDEO_CHOICES:
        raise ValueError(f"Unknown video model choice '{choice}'.")
    notes: list[str] = []
    library = load_library().get("models") or {}
    by_name: dict[str, dict[str, Any]] = {}
    order: list[str] = []

    def _key(n: Any) -> str:
        return str(n or "").strip().lower()

    for ref in get_set(choice):
        k = _key(ref.get("filename"))
        if k:
            by_name[k] = dict(ref)
            order.append(k)
    for name in (remove_models or []):
        k = _key(name)
        if k in by_name:
            by_name.pop(k)
            order = [x for x in order if x != k]
            notes.append(f"Removed '{name}' from the {label_for(choice)} for this job.")
        else:
            notes.append(f"remove_models named '{name}', which is not in the {label_for(choice)}.")
    for extra in (add_models or []):
        if not isinstance(extra, dict):
            continue
        k = _key(extra.get("filename"))
        if not k:
            continue
        merged = dict(by_name.get(k) or {})
        merged.update({kk: vv for kk, vv in extra.items() if vv is not None})
        by_name[k] = merged
        if k not in order:
            order.append(k)
    for name, val in (strengths or {}).items():
        k = _key(name)
        if k in by_name:
            try:
                by_name[k]["strength"] = float(val)
            except (TypeError, ValueError):
                notes.append(f"Ignored a non-numeric strength for '{name}'.")

    resolved: list[dict[str, Any]] = []
    for k in order:
        ref = by_name[k]
        entry = library.get(ref.get("filename")) if isinstance(library, dict) else None
        entry = entry if isinstance(entry, dict) else {}
        filename = str(ref.get("filename") or "").strip()
        mtype = str(ref.get("type") or entry.get("type") or "").strip().lower()
        if mtype == "models":
            mtype = "checkpoints"
        url = str(ref.get("url") or entry.get("url") or "").strip()
        if not mtype:
            notes.append(f"Skipped '{filename}': its model type is unknown.")
            continue
        if not url.startswith(("http://", "https://")):
            notes.append(f"Skipped '{filename}': the model library has no download URL for it. Fix the link in the library.")
            logger.warning("[VideoDefaults] LOUD WARNING: skipping '%s' of the %s - the model library has no download URL for it. "
                           "The video may fail to build without it; repair the library link.", filename, label_for(choice))
            continue
        model: dict[str, Any] = {"filename": filename, "type": mtype, "url": url,
                                 "size_mb": float(ref.get("size_mb", entry.get("size_mb", 0)) or 0)}
        if ref.get("strength") is not None:
            try:
                model["strength"] = float(ref.get("strength"))
            except (TypeError, ValueError):
                pass
        resolved.append(model)
    if not any(m["type"] in ("checkpoints", "diffusion_models") for m in resolved):
        raise ValueError(f"The {label_for(choice)} has no base model left with a download link, so there is nothing to start with.")
    # WAN OUTPUT FPS (2026-12-22): Wan sets are rendered at 16 fps and raised by RIFE, so queue the RIFE file when the setting is above 16.
    if choice in ("wan22", "wan22_i2v") and not any(m["type"] == "frame_interpolation" for m in resolved):
        try:
            from backend.generation_queue import load_wan_output_fps_setting
            _wf = load_wan_output_fps_setting()
        except Exception:
            _wf = 16
        if _wf > 16:
            _rn = _INTERP[0][1]
            _re = library.get(_rn) if isinstance(library, dict) else None
            _ru = str((_re or {}).get("url") or "").strip() if isinstance(_re, dict) else ""
            if _ru.startswith(("http://", "https://")):
                resolved.append({"filename": _rn, "type": "frame_interpolation", "url": _ru, "size_mb": float((_re or {}).get("size_mb", 0) or 0)})
                logger.info("[VideoSpeed] Wan output fps %d: %s added to the %s so RIFE can raise 16 fps to %d.", _wf, _rn, label_for(choice), _wf)
            else:
                logger.warning("[VideoSpeed] Wan output fps %d needs %s but the model library has no download link for it - Wan will stay at 16 fps.", _wf, _rn)
    try:
        from backend.speed_switches import swap_h3_vae_in_models
        resolved = swap_h3_vae_in_models(resolved, label_for(choice))
    except Exception as _sw_exc:
        logger.warning("[VideoDefaults] int8 VAE swap skipped (%s) - the normal H3 video VAE stays.", _sw_exc)
    rank = {"diffusion_models": 0, "checkpoints": 0, "text_encoders": 1, "vae": 2, "frame_interpolation": 3, "loras": 4}
    resolved.sort(key=lambda m: rank.get(str(m.get("type") or ""), 9))
    return resolved, notes


# --- frames / canvas from a length in seconds ---

def family_of(choice: str) -> str:
    return (VIDEO_CHOICES.get(choice) or {}).get("family") or "minimax"


def frames_for_seconds(choice: str, seconds: float) -> int:
    """Frames for `seconds` at the family fps, snapped UP to the family frame grid (block k + offset)."""
    vd = _VIDEO_FAMILY_DEFAULTS.get(family_of(choice), {})
    fps = float(vd.get("fps") or 24)
    block = max(1, int(vd.get("frame_block") or 1))
    offset = int(vd.get("frame_offset") or 0)
    fmin = int(vd.get("frame_min") or 1)
    n = max(fmin, int(round(float(seconds) * fps)))
    if n <= offset:
        return max(fmin, offset)
    return offset + block * (-(-(n - offset) // block))


def canvas_for(choice: str, draft: bool = False) -> tuple[int, int]:
    vd = _VIDEO_FAMILY_DEFAULTS.get(family_of(choice), {})
    # Full-size rendering for every video (user decision 2026-12-22); a draft is the smaller H3 canvas.
    if draft and choice == "minimax":
        return 1344, 768
    return int(vd.get("width") or 1344), int(vd.get("height") or 768)


# --- self-check against the graph builders ---

def _is_base(m: dict[str, Any]) -> bool:
    return str(m.get("type") or "") in ("checkpoints", "diffusion_models")


def _needs(choice: str) -> list[tuple[str, Any]]:
    """(label, predicate(model dict)) pairs: what the builder for this choice needs (mirrors the builders' _pick rules)."""
    def nm(m: dict[str, Any]) -> str:
        return str(m.get("filename") or "").lower()

    def t(m: dict[str, Any]) -> str:
        return str(m.get("type") or "")
    h3 = [
        ("MiniMax H3 base model", lambda m: _is_base(m) and "minimax" in nm(m)),
        ("H3 text encoder", lambda m: t(m) == "text_encoders" and ("minimax" in nm(m) or "qwen3vl" in nm(m))),
        ("H3 video VAE", lambda m: t(m) == "vae" and "minimax" in nm(m) and "video" in nm(m) and "audio" not in nm(m)),
        ("H3 audio VAE", lambda m: t(m) == "vae" and "minimax" in nm(m) and "audio" in nm(m)),
    ]
    wan_shared = [
        ("Wan text encoder (umt5)", lambda m: t(m) == "text_encoders" and "umt5" in nm(m)),
        ("Wan VAE", lambda m: t(m) == "vae" and "wan" in nm(m) and "minimax" not in nm(m)),
    ]

    def wan(kind: str) -> list[tuple[str, Any]]:
        return [
            (f"Wan 2.2 {kind} high-noise expert", lambda m, k=kind: _is_base(m) and "wan" in nm(m) and k.lower() in nm(m) and "high" in nm(m)),
            (f"Wan 2.2 {kind} low-noise expert", lambda m, k=kind: _is_base(m) and "wan" in nm(m) and k.lower() in nm(m) and "low" in nm(m)),
        ]
    if choice == "minimax":
        return h3
    if choice == "wan22":
        return wan("t2v") + wan_shared
    if choice == "wan22_i2v":
        return wan("i2v") + wan_shared
    if choice == "wanh3":
        return wan("t2v") + wan_shared + h3
    if choice == "wani2vh3":
        return wan("i2v") + wan_shared + h3 + [("frame-interpolation model", lambda m: t(m) == "frame_interpolation")]
    return []


def verify_against_builders() -> list[str]:
    """Check every saved (or seeded) set against what its graph builder needs; log each gap. Returns the warnings."""
    warnings: list[str] = []
    library = load_library().get("models") or {}
    for choice in VIDEO_CHOICES:
        models = get_set(choice)
        for label, pred in _needs(choice):
            if not any(pred(m) for m in models):
                msg = (f"The {label_for(choice)} lacks the {label} its video graph needs: expected one such file, found "
                       f"{[m.get('filename') for m in models]}.")
                warnings.append(msg)
                logger.warning("[VideoDefaults] %s", msg)
        for m in models:
            rec = library.get(m.get("filename")) if isinstance(library, dict) else None
            if not (isinstance(rec, dict) and str(rec.get("url") or "").startswith(("http://", "https://"))):
                msg = f"The {label_for(choice)} lists '{m.get('filename')}' but the model library has no download link for it."
                warnings.append(msg)
                logger.warning("[VideoDefaults] %s", msg)
    if not warnings:
        logger.info("[VideoDefaults] Self-check passed: all %d video default sets match what their graph builders need.", len(VIDEO_CHOICES))
    return warnings

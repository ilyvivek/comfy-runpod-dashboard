"""The Default Model Stack — the standing model set the agent does NOT re-specify.

USER DECISION (2026-11-30): most of a generation's model burden is CONSTANT
(the gold-standard base, its text encoder + VAE, the mandatory realism LoRA,
the NSFW booster, and the standing physique/thigh LoRAs). The agent should
INDICATE "use the default stack" and only name what DIFFERS, instead of
re-deriving and re-typing the whole set for every image.

The set below was derived from the user's own history (500 recorded
generations: 482-463 of 500 carried exactly these LoRAs) and the live
guidelines. It is stored in the ONE data store (`dist/default_models.json`)
and is USER-EDITABLE; the code seed is written only when the file does not
exist yet.

Resolution rules (see `resolve`):
- `add_models` are appended; nothing the agent adds is ever dropped.
- A duplicate filename is merged: the added entry's strength wins.
- `remove_models` excludes a default entry (needed for scenes that hide the
  chest, body-type changes, and experiments).
- Exactly ONE base model is allowed (checkpoint or diffusion model). A second
  base is a clear error — the agent must remove the old one or use an
  explicit `models` list. A diffusion-model base requires a text encoder and
  a VAE.
- A model with no library URL is skipped with a LOUD warning (the user
  mandate: never blacklist, never blanket-refuse; the rest still runs).

All log messages are prefixed [DefaultModels] and written in plain English.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from backend.data_paths import data_file
from backend.recipe_library import load_library

logger = logging.getLogger("DefaultModels")

DEFAULT_FILENAME = "default_models.json"
BASE_TYPES = ("checkpoints", "diffusion_models")

# DERIVED FROM THE USER'S OWN HISTORY + live guidelines (2026-11-30):
# - 500 generations: Krea2-realism-V2 482, snofs_krea_v1_4 480,
#   areola_size_krea2_loraholic 473, Pierced_nipples_-_Krea2_epoch_15 466,
#   ThickThighsSaveLivesKrea 464, saggy-krea-turbo 463,
#   breast_size_v2_krea2_loraholic 344.
# - Base/encoder/VAE from the gold-standard guidelines + the last successful
#   queued plan (krea2_turbo_fp8_scaled + qwen3vl_4b_fp8_scaled + qwen_image_vae).
# - Strengths from the live guidelines (realism 1.0, booster 1.0, pierce 0.7,
#   sag 0.6, areola -10, breast size 2.5, thighs 1.0).
DEFAULT_STACK: list[dict[str, Any]] = [
    {"filename": "krea2_turbo_fp8_scaled.safetensors", "type": "diffusion_models"},
    {"filename": "qwen3vl_4b_fp8_scaled.safetensors", "type": "text_encoders"},
    {"filename": "qwen_image_vae.safetensors", "type": "vae"},
    {"filename": "Krea2-realism-V2.safetensors", "type": "loras", "strength": 1.0},
    {"filename": "snofs_krea_v1_4.safetensors", "type": "loras", "strength": 1.0},
    {"filename": "Pierced_nipples_-_Krea2_epoch_15.safetensors", "type": "loras", "strength": 0.7},
    {"filename": "saggy-krea-turbo.safetensors", "type": "loras", "strength": 0.6},
    {"filename": "areola_size_krea2_loraholic.safetensors", "type": "loras", "strength": -10.0},
    {"filename": "breast_size_v2_krea2_loraholic.safetensors", "type": "loras", "strength": 2.5},
    {"filename": "ThickThighsSaveLivesKrea.safetensors", "type": "loras", "strength": 1.0},
]


def _path():
    return data_file(DEFAULT_FILENAME)


def _normalise_ref(ref: dict[str, Any]) -> dict[str, Any] | None:
    filename = str(ref.get("filename") or "").strip()
    if not filename:
        return None
    mtype = str(ref.get("type") or ref.get("model_type") or "").strip().lower()
    if mtype == "models":
        mtype = "checkpoints"
    out: dict[str, Any] = {"filename": filename, "type": mtype}
    if "strength" in ref and ref.get("strength") is not None:
        try:
            out["strength"] = float(ref.get("strength"))
        except (TypeError, ValueError):
            pass
    if ref.get("url"):
        out["url"] = str(ref.get("url"))
    if ref.get("size_mb") is not None:
        try:
            out["size_mb"] = float(ref.get("size_mb"))
        except (TypeError, ValueError):
            pass
    return out


def load() -> dict[str, Any]:
    """Read the live default stack; seed the file on first use."""
    path = _path()
    if not path.exists():
        # A FRESH INSTALL STARTS EMPTY (user decision 2026-11-30): the default
        # stack is SET BY THE AGENT, never by the user. The agent composes it
        # from the user's guidelines + library and saves it with the
        # set_default_models action before the first generation.
        return {"version": 1, "updated_at": "", "models": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("models"), list):
            raise ValueError("default_models.json has no models list")
        models = [m for m in (_normalise_ref(x) for x in data["models"] if isinstance(x, dict)) if m]
        return {"version": int(data.get("version") or 1), "updated_at": data.get("updated_at") or "", "models": models}
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        logger.warning("[DefaultModels] Could not read %s (%s) — returning an empty stack.", path, exc)
        return {"version": 1, "updated_at": "", "models": []}


def save(models: list[dict[str, Any]]) -> dict[str, Any]:
    """Validate + persist a new default stack. Raises ValueError on an invalid set."""
    refs = [m for m in (_normalise_ref(x) for x in (models or []) if isinstance(x, dict)) if m]
    if not refs:
        raise ValueError("The default model stack cannot be empty.")
    # Validate the TYPE SHAPE on the reference set (URLs are resolved later).
    _validate_types(refs, strict_urls=False)
    data = {
        "version": 1,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "models": refs,
    }
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
    logger.info("[DefaultModels] Saved the default model stack: %d model(s) -> %s", len(refs), path)
    return data


def save_from_queue(queue: list[dict[str, Any]]) -> dict[str, Any]:
    """Save the CURRENT server model queue as the default stack (UI convenience).

    Drops runtime-only fields (url/size_mb are re-resolved from the library at
    run time, so a repaired URL in the library is always the one used).
    """
    refs: list[dict[str, Any]] = []
    for m in (queue or []):
        if not isinstance(m, dict):
            continue
        item: dict[str, Any] = {
            "filename": str(m.get("filename") or "").strip(),
            "type": str(m.get("type") or "").strip().lower(),
        }
        if not item["filename"]:
            continue
        if m.get("strength") is not None:
            try:
                item["strength"] = float(m.get("strength"))
            except (TypeError, ValueError):
                pass
        refs.append(item)
    return save(refs)


def _validate_types(models: list[dict[str, Any]], strict_urls: bool) -> None:
    bases = [m for m in models if str(m.get("type") or "").lower() in BASE_TYPES]
    encoders = [m for m in models if str(m.get("type") or "").lower() == "text_encoders"]
    vaes = [m for m in models if str(m.get("type") or "").lower() == "vae"]
    if len(bases) > 1:
        names = ", ".join(str(m.get("filename") or "?") for m in bases)
        raise ValueError(
            f"The model set has {len(bases)} base models ({names}). Exactly ONE base is allowed — "
            "to change the base, add the old base to remove_models (or use an explicit models list)."
        )
    if not bases:
        raise ValueError(
            "The model set has no base model (checkpoint or diffusion model). Keep exactly one base in the default stack."
        )
    if len(encoders) > 1:
        raise ValueError("The model set has more than one text encoder. Keep one.")
    if len(vaes) > 1:
        raise ValueError("The model set has more than one VAE. Keep one.")
    if bases and str(bases[0].get("type") or "").lower() == "diffusion_models":
        if not encoders:
            raise ValueError("A diffusion-model base REQUIRES a text encoder in the set.")
        if not vaes:
            raise ValueError("A diffusion-model base REQUIRES a VAE in the set.")
    if strict_urls:
        missing = [str(m.get("filename")) for m in models if not str(m.get("url") or "").startswith(("http://", "https://"))]
        if missing:
            raise ValueError("No download URL for: " + ", ".join(missing) + ". Fix the library link first.")


def resolve(
    add_models: list[dict[str, Any]] | None = None,
    remove_models: list[str] | None = None,
    strengths: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Resolve the default stack + additions - removals into FULL model dicts.

    Returns (models, notes). `models` carry filename/type/url/size_mb (+strength
    for LoRAs). `notes` are plain-English warnings to show the user/agent.
    Raises ValueError when the resulting set is structurally invalid.
    """
    notes: list[str] = []
    base_refs = load()["models"]
    if not base_refs:
        raise ValueError(
            "The default model stack has not been set yet — emit set_default_models with the complete standing set first."
        )
    library = (load_library().get("models") or {})
    by_name: dict[str, dict[str, Any]] = {}
    order: list[str] = []

    def _key(name: str) -> str:
        return str(name or "").strip().lower()

    for ref in base_refs:
        k = _key(ref.get("filename"))
        if not k:
            continue
        by_name[k] = dict(ref)
        order.append(k)

    for name in (remove_models or []):
        k = _key(name)
        if k in by_name:
            by_name.pop(k, None)
            order = [x for x in order if x != k]
            notes.append(f"Removed '{name}' from the default stack for this job.")
        else:
            notes.append(f"remove_models named '{name}', which is not in the default stack.")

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

    # Validate the TYPE SHAPE on the merged reference set BEFORE URL resolution,
    # so an invalid addition (a second base, a second encoder/VAE) raises even
    # when its URL is missing or the library lookup would skip it.
    _validate_types([by_name[k] for k in order], strict_urls=False)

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
        size_mb = ref.get("size_mb", entry.get("size_mb", 0)) or 0
        if not mtype:
            notes.append(f"Skipped '{filename}': its model type is unknown.")
            continue
        if not url.startswith(("http://", "https://")):
            notes.append(f"Skipped '{filename}': the model library has no download URL for it. Fix the link in the library.")
            logger.warning("[DefaultModels] Skipping '%s' — no download URL in the library.", filename)
            continue
        model: dict[str, Any] = {"filename": filename, "type": mtype, "url": url, "size_mb": float(size_mb or 0)}
        if "strength" in ref and ref.get("strength") is not None:
            try:
                model["strength"] = float(ref.get("strength"))
            except (TypeError, ValueError):
                pass
        resolved.append(model)

    _validate_types(resolved, strict_urls=False)
    # Order the result base -> encoder -> vae -> loras so graphs build predictably.
    rank = {"diffusion_models": 0, "checkpoints": 0, "text_encoders": 1, "vae": 2, "loras": 3}
    resolved.sort(key=lambda m: rank.get(str(m.get("type") or ""), 9))
    return resolved, notes


def text() -> str:
    """Compact fetcher text: the default stack the app will inject on request."""
    data = load()
    if not data.get("models"):
        return (
            "The DEFAULT MODEL STACK IS NOT SET YET. The user NEVER sets it — YOU must set it: compose "
            "the standing image set from the user's guidelines + the model library (exactly one base + its "
            "text encoder + VAE + the standing LoRAs with strengths) and emit set_default_models with that "
            "complete list. Then use use_default_models for every normal image. The app also attaches live "
            "pod/queue state at the start of every turn."
        )
    lines = [
        "The DEFAULT MODEL STACK (the app replaces one use_default_models step with this complete set; "
        "the app also attaches live pod/queue state at the start of every turn):",
    ]
    for m in data.get("models") or []:
        s = m.get("strength")
        suffix = f" @ {s}" if s is not None else ""
        lines.append(f"- {m.get('filename')}  [{m.get('type')}]{suffix}")
    lines.append(
        "For a normal image: emit ONE use_default_models step and add only what differs "
        "(add_model for extra LoRAs, remove_models only when the scene skips a default). "
        "Use an explicit top-level models list for a video, a base-model change, or an experiment."
    )
    return "\n".join(lines)


def public() -> dict[str, Any]:
    """API view: the refs + their library records (so the UI can render names)."""
    data = load()
    library = (load_library().get("models") or {})
    rows = []
    for m in data.get("models") or []:
        name = str(m.get("filename") or "")
        entry = library.get(name) if isinstance(library, dict) else None
        entry = entry if isinstance(entry, dict) else {}
        rows.append({
            "filename": name,
            "type": m.get("type") or entry.get("type") or "",
            "strength": m.get("strength"),
            "has_url": bool(str(entry.get("url") or m.get("url") or "").startswith(("http://", "https://"))),
        })
    return {"updated_at": data.get("updated_at") or "", "models": rows}
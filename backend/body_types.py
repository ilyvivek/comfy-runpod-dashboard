"""Body Types — saved, reusable "locked physique, free person" definitions.

USER REQUEST (2026-09-27, Mods_to_make.md line 11): the user wants a body type
that stays constant while the PERSON varies — so each image with that body type
looks like a DIFFERENT person with the same body. This is the INVERSE of a
character (which locks the person).

A body type stores:
- a descriptive LABEL/NAME (the body type's label in the library);
- a GENDER;
- a LOCKED physique described by EIGHT body-part attributes — arms, breasts,
  waist, back, glutes, thighs, hamstrings, calves — each a FREE-TEXT description
  the AI writes on creation and refinement (user decision 2026-09-27: no fixed
  subattributes, no per-attribute negatives);
- optional per-attribute RANGES for novelty (e.g. breasts 3-5) — the app/AI
  samples within the range each generation;
- the FREE attributes that MUST vary every generation (face, hair, eye color,
  exact skin tone, seed) — this is what makes each image a different person.

At generation time the app applies the locked physique, samples within the
ranges, lets the free attributes vary, and uses a FRESH seed.

Stored LOCALLY (body_types.json next to the exe); never sent to the pod.

All log messages are prefixed [BodyTypes] and written in plain English.
"""
from __future__ import annotations

import json
import logging
import re
import secrets
import time
from pathlib import Path
from typing import Any

# Shared physique-LoRA normalizer (fix 2026-09-27): converts the AI's compact
# string form ("file@strength") to the canonical object form and preserves the
# existing entry's url/model_type. characters.py has no dependency on this
# module, so this import is safe (no circular import).
from backend.characters import normalize_physique_loras

logger = logging.getLogger("BodyTypes")

BODY_TYPES_FILENAME = "body_types.json"

_ID_RE = re.compile(r"[^a-z0-9_]+")
_ID_MAX = 40

# The physique attributes a body type locks (user decision 2026-09-27): the
# body type describes the BODY only — a descriptive label/name + gender + these
# EIGHT body-part attributes. Each attribute is a FREE-TEXT description the AI
# writes on creation and refinement (no fixed subattributes, no per-attribute
# negatives). A body type is the INVERSE of a character: the physique is locked
# while the person (face, hair, eye color, exact skin tone, seed) varies.
DEFAULT_PHYSIQUE_ATTRIBUTES = (
    "arms", "breasts", "waist", "back", "glutes", "thighs", "hamstrings",
    "calves",
)

# The attributes that MUST vary every generation (the "different person" part).
DEFAULT_FREE_ATTRIBUTES = ("face", "hair", "eye_color", "skin_tone", "seed")

_FIELDS = (
    "name", "gender", "base_family", "physique", "attributes", "ranges",
    "free_attributes", "physique_loras", "models", "settings", "negative_prompt",
    # REFERENCE IMAGE (Stage 5 gap fix, 2026-10-02): an optional stored reference
    # picture showing this physique. "" = none.
    "reference_image",
    # THUMBNAIL (user decision 2026-11-26): a stored picture the AI attaches to
    # show this physique on the Characters page. "" = none.
    "thumbnail",
    "notes",
)


def _path() -> Path:
    from backend.data_paths import data_file
    return data_file(BODY_TYPES_FILENAME)


def load_body_types() -> dict[str, Any]:
    """Read the body-types file. Shape: {"body_types": [ {...}, ... ]}."""
    path = _path()
    if not path.exists():
        return {"body_types": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("body_types"), list):
            return {"body_types": []}
        return data
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("[BodyTypes] Could not read %s (%s) — starting empty.", path, exc)
        return {"body_types": []}


def save_body_types(data: dict[str, Any]) -> None:
    """Write the body-types file (atomic-ish: temp then rename)."""
    path = _path()
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        logger.error("[BodyTypes] Could not write %s: %s", path, exc)


def list_body_types() -> list[dict[str, Any]]:
    return load_body_types().get("body_types") or []


def get_body_type(body_id: str) -> dict[str, Any] | None:
    bid = str(body_id or "").strip()
    return next((b for b in list_body_types() if str(b.get("id")) == bid), None)


def _slugify(name: str) -> str:
    slug = _ID_RE.sub("_", str(name or "").strip().lower()).strip("_")[:_ID_MAX]
    return slug or "body_type"


def _unique_id(base: str, existing: set[str]) -> str:
    if base not in existing:
        return base
    for n in range(2, 1000):
        cand = f"{base}_{n}"
        if cand not in existing:
            return cand
    return f"{base}_{secrets.token_hex(3)}"


def _unique_name(name: str, existing: set[str]) -> str:
    base = str(name or "").strip() or "Unnamed"
    if base.lower() not in existing:
        return base
    for n in range(2, 1000):
        cand = f"{base} {n}"
        if cand.lower() not in existing:
            return cand
    return f"{base} {secrets.token_hex(2)}"


def _physique_loras_from_payload(payload: dict[str, Any]) -> Any:
    """Return the physique-LoRA list from a create/update payload.

    FIX 2026-10-01 (seen live): the AI sent its locked LoRAs under the key
    "loras" (compact "file@strength" strings) on a create_body_type action;
    create_body_type only read "physique_loras", so the whole locked stack was
    silently dropped (the Petite Gym-Toned body type saved with no LoRAs).
    Accept "loras" as an alias whenever "physique_loras" is absent or empty —
    a body type has no other LoRA store, so the alias is unambiguous.
    """
    phys = payload.get("physique_loras")
    if phys:
        return phys
    if payload.get("loras"):
        logger.info(
            "[BodyTypes] Payload carried its LoRAs under 'loras' — treating them as physique_loras."
        )
        return payload.get("loras")
    return phys


def create_body_type(payload: dict[str, Any]) -> dict[str, Any]:
    """Create a body type from a payload. Returns the stored record."""
    data = load_body_types()
    items: list[dict[str, Any]] = data.setdefault("body_types", [])
    existing_ids = {str(b.get("id")) for b in items}
    existing_names = {str(b.get("name", "")).lower() for b in items}
    name = _unique_name(payload.get("name"), existing_names)
    bid = _unique_id(_slugify(name), existing_ids)
    now = time.time()
    record: dict[str, Any] = {
        "id": bid,
        "name": name,
        "gender": str(payload.get("gender") or "").strip(),
        # BASE FAMILY (2026-09-27): the model family the physique LoRAs are
        # trained for (e.g. "Krea-2", "SDXL"). The AI MUST pick a base model of
        # this family so the locked physique LoRAs actually apply. Empty = the
        # AI is free to choose any base.
        "base_family": str(payload.get("base_family") or "").strip(),
        "physique": str(payload.get("physique") or "").strip(),
        "attributes": payload.get("attributes") or {},
        "ranges": payload.get("ranges") or {},
        "free_attributes": payload.get("free_attributes") or list(DEFAULT_FREE_ATTRIBUTES),
        "physique_loras": normalize_physique_loras(_physique_loras_from_payload(payload)),
        "models": payload.get("models") or [],
        "settings": payload.get("settings") or {},
        "negative_prompt": str(payload.get("negative_prompt") or "").strip(),
        # REFERENCE IMAGE (Stage 5 gap fix, 2026-10-02): an optional stored
        # reference picture showing this physique. "" = none.
        "reference_image": str(payload.get("reference_image") or "").strip(),
        "notes": str(payload.get("notes") or "").strip(),
        "version": 1,
        "history": [],
        "created_ts": now,
        "updated_ts": now,
    }
    items.append(record)
    save_body_types(data)
    logger.info("[BodyTypes] Created body type '%s' (id=%s, gender=%s).", name, bid, record["gender"])
    return record


def update_body_type(body_id: str, payload: dict[str, Any]) -> dict[str, Any] | None:
    """Update a body type. Bumps version and keeps a short history for revert."""
    data = load_body_types()
    items: list[dict[str, Any]] = data.setdefault("body_types", [])
    rec = next((b for b in items if str(b.get("id")) == str(body_id)), None)
    if rec is None:
        return None
    snapshot = {k: v for k, v in rec.items() if k != "history"}
    rec.setdefault("history", []).append(
        {"version": rec.get("version", 1), "ts": time.time(), "definition": snapshot}
    )
    rec["history"] = rec["history"][-20:]
    # NORMALIZE physique_loras (fix 2026-09-27): the AI may send the compact
    # string form ("file@strength"); convert it to the canonical object form and
    # keep the existing entry's url/model_type so a strength-only refinement
    # never drops the download URL.
    if "physique_loras" in payload or "loras" in payload:
        payload = dict(payload)
        payload["physique_loras"] = normalize_physique_loras(
            _physique_loras_from_payload(payload), rec.get("physique_loras")
        )
    for key in _FIELDS:
        if key in payload:
            rec[key] = payload[key]
    rec["version"] = int(rec.get("version", 1)) + 1
    rec["updated_ts"] = time.time()
    save_body_types(data)
    logger.info("[BodyTypes] Updated body type '%s' (id=%s) -> version %s.", rec.get("name"), body_id, rec["version"])
    return rec


def delete_body_type(body_id: str) -> bool:
    """Delete a body type by id. Returns True when one was removed."""
    data = load_body_types()
    items: list[dict[str, Any]] = data.setdefault("body_types", [])
    before = len(items)
    data["body_types"] = [b for b in items if str(b.get("id")) != str(body_id)]
    if len(data["body_types"]) == before:
        return False
    save_body_types(data)
    logger.info("[BodyTypes] Deleted body type id=%s.", body_id)
    return True


def duplicate_body_type(body_id: str) -> dict[str, Any] | None:
    """Copy a body type (new id + name). Returns the new record, or None."""
    src = get_body_type(body_id)
    if src is None:
        return None
    payload = {k: v for k, v in src.items() if k not in ("id", "created_ts", "updated_ts", "version", "history")}
    payload["name"] = f"{src.get('name', 'Body type')} copy"
    return create_body_type(payload)


def revert_body_type(body_id: str, version: int | None = None) -> dict[str, Any] | None:
    """Revert a body type to a previous version (default: the most recent snapshot)."""
    data = load_body_types()
    items: list[dict[str, Any]] = data.setdefault("body_types", [])
    rec = next((b for b in items if str(b.get("id")) == str(body_id)), None)
    if rec is None:
        return None
    history = rec.get("history") or []
    if not history:
        return None
    if version is None:
        target = history[-1]
    else:
        target = next((h for h in reversed(history) if int(h.get("version", 0)) == int(version)), None)
    if target is None:
        return None
    snapshot = target.get("definition") or {}
    current = {k: v for k, v in rec.items() if k != "history"}
    rec.setdefault("history", []).append({"version": rec.get("version", 1), "ts": time.time(), "definition": current})
    rec["history"] = rec["history"][-20:]
    for key in _FIELDS:
        if key in snapshot:
            rec[key] = snapshot[key]
    rec["version"] = int(rec.get("version", 1)) + 1
    rec["updated_ts"] = time.time()
    save_body_types(data)
    logger.info("[BodyTypes] Reverted body type '%s' (id=%s) to version %s -> new version %s.", rec.get("name"), body_id, target.get("version"), rec["version"])
    return rec

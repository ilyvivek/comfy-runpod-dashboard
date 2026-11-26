"""Characters — saved, reusable "locked person" definitions.

PERMANENT ARCHITECTURE (user decision 2026-11-26): a character's IDENTITY comes
from a TRAINED LoRA, not from prose. A character is a saved definition: a name,
descriptive attributes, a trained `character_lora` + its `trigger_word`, the
`base_family`/`base_model` the LoRA was trained for, reference images, a
thumbnail, and notes. There is NO appearance block, NO locked seed, and NO locked
physique-LoRA stack — the trained LoRA IS the person.

A character is stored LOCALLY (characters.json next to the exe) and is NEVER
sent to the pod. At generation time the AI queues the character's trained LoRA
(add_model) and includes its trigger word in the prompt; the LoRA downloads to
the pod like any other model. The pod never knows a "character" exists.

The file lives NEXT TO THE EXE (like recipe_library.json / experiment_history.json)
so it survives restarts and is not wiped by PyInstaller's temp folder.

All log messages are prefixed [Characters] and written in plain English.
"""
from __future__ import annotations

import json
import logging
import re
import secrets
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("Characters")

CHARACTERS_FILENAME = "characters.json"

_ID_RE = re.compile(r"[^a-z0-9_]+")
_ID_MAX = 40

# The attribute set (user decision 2026-09-27; hair style removed 2026-11-26 —
# hair is dynamic): gender, race, skin tone, build, hair color, eye color, age,
# height. Custom attributes are allowed.
DEFAULT_ATTRIBUTES = (
    "gender", "nationality", "race", "skin_tone", "hair_color",
    "eye_color", "age", "height",
)

# The fields a character record carries (used by create/update). PERMANENT
# ARCHITECTURE (user decision 2026-11-26): the person comes from the trained
# `character_lora` + its `trigger_word`; there is no appearance block, no locked
# seed and no locked physique-LoRA stack.
_FIELDS = (
    "name", "gender", "base_family", "base_model", "attributes",
    "trigger_word", "character_lora", "lora_stages", "body_type_id", "reference_images",
    # FACE REFERENCE (Stage 5, 2026-10-02): a stored reference picture whose
    # FACE is swapped onto every image of this character (ReActor). "" = none.
    "face_reference",
    # THUMBNAIL (user decision 2026-11-26): a stored picture the AI attaches to
    # show the character on the Characters page (its own creative pick, not a
    # training shot). "" = none.
    "thumbnail",
    "notes",
)


def _path() -> Path:
    from backend.data_paths import data_file
    return data_file(CHARACTERS_FILENAME)


def _migrate_drop_prompt_template(data: dict[str, Any]) -> bool:
    """One-time migration (2026-09-27): the redundant `prompt_template` field was
    removed — a character now carries ONE locked `appearance` block, and the AI
    copies it verbatim and appends the scene. For every stored record (and every
    history snapshot), if `appearance` is empty but `prompt_template` exists, the
    template becomes the appearance; then the `prompt_template` key is dropped.
    Returns True when anything changed (so the caller can persist the cleanup).
    """
    changed = False

    def _fix(rec: Any) -> None:
        nonlocal changed
        if not isinstance(rec, dict) or "prompt_template" not in rec:
            return
        tmpl = str(rec.get("prompt_template") or "").strip()
        if tmpl and not str(rec.get("appearance") or "").strip():
            rec["appearance"] = tmpl
        rec.pop("prompt_template", None)
        changed = True

    for c in data.get("characters") or []:
        _fix(c)
        if isinstance(c, dict):
            for h in c.get("history") or []:
                if isinstance(h, dict):
                    _fix(h.get("definition"))
    return changed


def load_characters() -> dict[str, Any]:
    """Read the characters file. Shape: {"characters": [ {...}, ... ]}."""
    path = _path()
    if not path.exists():
        return {"characters": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("characters"), list):
            return {"characters": []}
        if _migrate_drop_prompt_template(data):
            logger.info(
                "[Characters] Migrated stored characters: removed the redundant "
                "prompt_template field (appearance is now the single locked block)."
            )
            save_characters(data)
        return data
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("[Characters] Could not read %s (%s) — starting empty.", path, exc)
        return {"characters": []}


def save_characters(data: dict[str, Any]) -> None:
    """Write the characters file (atomic-ish: temp then rename)."""
    path = _path()
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        logger.error("[Characters] Could not write %s: %s", path, exc)


def list_characters() -> list[dict[str, Any]]:
    """Every saved character (newest first is NOT applied — stored order)."""
    return load_characters().get("characters") or []


def get_character(char_id: str) -> dict[str, Any] | None:
    """One character by id, or None."""
    cid = str(char_id or "").strip()
    return next((c for c in list_characters() if str(c.get("id")) == cid), None)


def _slugify(name: str) -> str:
    slug = _ID_RE.sub("_", str(name or "").strip().lower()).strip("_")[:_ID_MAX]
    return slug or "character"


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


def _parse_physique_lora_entry(entry: Any) -> dict[str, Any] | None:
    """Parse ONE physique-LoRA entry into the canonical object form.

    Accepts the canonical object form ({"filename": ..., "strength": ...} or
    {"filename": ..., "strength_range": [min, max]}) AND the AI's COMPACT STRING
    form ("filename@strength", "filename@min-max", or just "filename"). Returns
    None when the entry carries no filename.
    """
    if isinstance(entry, dict):
        fn = str(entry.get("filename") or entry.get("name") or "").strip()
        if not fn:
            return None
        out = dict(entry)
        out["filename"] = fn
        return out
    text = str(entry or "").strip()
    if not text:
        return None
    fn, _, strength = text.partition("@")
    fn = fn.strip()
    if not fn:
        return None
    out: dict[str, Any] = {"filename": fn}
    strength = strength.strip()
    if strength:
        # FIX 2026-09-27 (seen live): a NEGATIVE strength ("@-2") contains a
        # "-", so the old code tried to read it as a RANGE, float("") failed and
        # the strength was silently DROPPED. Try a single float FIRST; only fall
        # back to a min-max range when that fails.
        try:
            out["strength"] = float(strength)
        except ValueError:
            if "-" in strength:
                lo, _, hi = strength.partition("-")
                try:
                    out["strength_range"] = [float(lo), float(hi)]
                except ValueError:
                    logger.warning("[Characters] Could not parse physique-LoRA strength '%s' for %s.", strength, fn)
    return out


def normalize_physique_loras(raw: Any, existing: Any = None) -> list[dict[str, Any]]:
    """Normalize a physique_loras list to the canonical object form.

    FIX 2026-09-27 (seen live): the AI sometimes sends the COMPACT STRING form
    ("ass_krea2_loraholic.safetensors@1.0"), which overwrote the stored object
    form and LOST the LoRA's url/model_type. This converts every entry to the
    object form and, when an entry matches an EXISTING entry by filename, keeps
    that entry's url/model_type — so a strength-only refinement never drops the
    download URL. Pure data/plumbing normalization (no behavior guard).
    """
    # FIX 2026-09-27 (seen live): the AI also sends the compact form as ONE
    # comma-separated STRING ("fileA@1.0, fileB@2.0") — the old code returned []
    # for ANY non-list, silently WIPING the stored physique LoRAs (Sienna lost
    # her breast/ass/areola/ski-slope entries this way). Split a string on
    # commas into entries first.
    if isinstance(raw, str):
        raw = [part.strip() for part in raw.split(",") if part.strip()]
        logger.info("[Characters] Split a comma-separated physique_loras string into %d entr(ies).", len(raw))
    if not isinstance(raw, list):
        return []
    existing_by_fn: dict[str, dict[str, Any]] = {}
    if isinstance(existing, list):
        for e in existing:
            if isinstance(e, dict):
                fn = str(e.get("filename") or e.get("name") or "").strip().lower()
                if fn:
                    existing_by_fn[fn] = e
    out: list[dict[str, Any]] = []
    for entry in raw:
        parsed = _parse_physique_lora_entry(entry)
        if parsed is None:
            continue
        prev = existing_by_fn.get(parsed["filename"].lower())
        if prev:
            for key in ("url", "model_type", "type", "base_family", "name"):
                if key not in parsed and prev.get(key):
                    parsed[key] = prev[key]
        out.append(parsed)
    return out


def create_character(payload: dict[str, Any]) -> dict[str, Any]:
    """Create a character from a payload. Returns the stored record.

    The name is made UNIQUE (a duplicate gets a numeric suffix) and the id is a
    slug of the name (also made unique).
    """
    data = load_characters()
    chars: list[dict[str, Any]] = data.setdefault("characters", [])
    existing_ids = {str(c.get("id")) for c in chars}
    existing_names = {str(c.get("name", "")).lower() for c in chars}
    name = _unique_name(payload.get("name"), existing_names)
    cid = _unique_id(_slugify(name), existing_ids)
    now = time.time()
    # DEFENSIVE SHAPE FIX (user decision 2026-11-26): the AI sometimes writes the
    # identity fields FLAT beside "attributes" (seen live 2026-11-26: a created
    # character saved "attributes": {} because nationality/race/skin_tone/... all
    # arrived at the top level, so the user's card showed no identity). Fold the
    # known identity keys into "attributes" so the record is never blank. IDENTITY
    # ONLY: nationality, race/ethnicity, skin tone, hair color, eye color, age,
    # height (no physique/build).
    attrs = payload.get("attributes")
    attrs = dict(attrs) if isinstance(attrs, dict) else {}
    # The AI sometimes writes the human LABEL "race/ethnicity" as the key instead of
    # the stored key "race" (seen live 2026-11-26: the form then showed race blank).
    # Accept either spelling, inside the attributes object or beside it.
    if not attrs.get("race") and attrs.get("race/ethnicity"):
        attrs["race"] = attrs.pop("race/ethnicity")
    for _k in ("nationality", "race", "skin_tone", "hair_color", "eye_color", "age", "height"):
        if not attrs.get(_k) and payload.get(_k) not in (None, ""):
            attrs[_k] = payload[_k]
    if not attrs.get("race") and payload.get("race/ethnicity") not in (None, ""):
        attrs["race"] = payload["race/ethnicity"]
    record: dict[str, Any] = {
        "id": cid,
        "name": name,
        "gender": str(payload.get("gender") or "").strip(),
        # BASE FAMILY / BASE MODEL (2026-11-26): the family and the exact
        # checkpoint the trained character LoRA was built for. The AI MUST pick a
        # base of this family (a LoRA only works on its own family). Empty = the
        # AI is free to choose any base.
        "base_family": str(payload.get("base_family") or "").strip(),
        "attributes": attrs,
        "base_model": str(payload.get("base_model") or "").strip(),
        "trigger_word": str(payload.get("trigger_word") or "").strip(),
        "character_lora": payload.get("character_lora") or None,
        # PIECEWISE PROGRESS (user decision 2026-11-26): a list of stage entries
        # [{stage, status, lora, trigger, group, updated_ts}] so a multi-stage
        # build can be RESUMED in a later session.
        "lora_stages": payload.get("lora_stages") or [],
        "body_type_id": str(payload.get("body_type_id") or "").strip(),
        "reference_images": payload.get("reference_images") or [],
        "face_reference": str(payload.get("face_reference") or "").strip(),
        "notes": str(payload.get("notes") or "").strip(),
        "version": 1,
        "history": [],
        "created_ts": now,
        "updated_ts": now,
    }
    chars.append(record)
    save_characters(data)
    logger.info("[Characters] Created character '%s' (id=%s, gender=%s).", name, cid, record["gender"])
    return record


def update_character(char_id: str, payload: dict[str, Any]) -> dict[str, Any] | None:
    """Update a character. Bumps version and keeps a short history for revert."""
    data = load_characters()
    chars: list[dict[str, Any]] = data.setdefault("characters", [])
    rec = next((c for c in chars if str(c.get("id")) == str(char_id)), None)
    if rec is None:
        return None
    # Snapshot the current definition into history BEFORE changing it.
    snapshot = {k: v for k, v in rec.items() if k != "history"}
    rec.setdefault("history", []).append(
        {"version": rec.get("version", 1), "ts": time.time(), "definition": snapshot}
    )
    rec["history"] = rec["history"][-20:]
    for key in _FIELDS:
        if key in payload:
            rec[key] = payload[key]
    rec["version"] = int(rec.get("version", 1)) + 1
    rec["updated_ts"] = time.time()
    save_characters(data)
    logger.info("[Characters] Updated character '%s' (id=%s) -> version %s.", rec.get("name"), char_id, rec["version"])
    return rec


def delete_character(char_id: str) -> bool:
    """Delete a character by id. Returns True when one was removed."""
    data = load_characters()
    chars: list[dict[str, Any]] = data.setdefault("characters", [])
    before = len(chars)
    data["characters"] = [c for c in chars if str(c.get("id")) != str(char_id)]
    if len(data["characters"]) == before:
        return False
    save_characters(data)
    logger.info("[Characters] Deleted character id=%s.", char_id)
    return True


def duplicate_character(char_id: str) -> dict[str, Any] | None:
    """Copy a character (new id + name). Returns the new record, or None."""
    src = get_character(char_id)
    if src is None:
        return None
    payload = {k: v for k, v in src.items() if k not in ("id", "created_ts", "updated_ts", "version", "history")}
    payload["name"] = f"{src.get('name', 'Character')} copy"
    return create_character(payload)


def revert_character(char_id: str, version: int | None = None) -> dict[str, Any] | None:
    """Revert a character to a previous version (default: the most recent snapshot).

    VERSION HISTORY (2026-09-27, Mods_to_make.md line 11): every update snapshots
    the prior definition into `history`; this restores one. The CURRENT definition
    is snapshotted first, so a revert is itself reversible.
    """
    data = load_characters()
    chars: list[dict[str, Any]] = data.setdefault("characters", [])
    rec = next((c for c in chars if str(c.get("id")) == str(char_id)), None)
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
    save_characters(data)
    logger.info("[Characters] Reverted character '%s' (id=%s) to version %s -> new version %s.", rec.get("name"), char_id, target.get("version"), rec["version"])
    return rec


# ------------------------------------------------------------------ AI name generator

_NAME_SYSTEM = (
    "You name fictional characters. Reply with ONE realistic first name only — "
    "no punctuation, no quotes, no explanation, no other words."
)

# BODY TYPES (user decision 2026-09-27): a body type's name is a DESCRIPTIVE
# LABEL for the physique, not a person name.
_BODY_TYPE_NAME_SYSTEM = (
    "You label body types. Reply with ONE short descriptive label (2-4 words) "
    "for the physique — no punctuation, no quotes, no explanation, no other words."
)


def _attributes_line(attributes: dict[str, Any]) -> str:
    """Render the attributes as a compact one-line description for the model."""
    parts: list[str] = []
    for key in DEFAULT_ATTRIBUTES:
        val = attributes.get(key)
        if val not in (None, "", []):
            parts.append(f"{key.replace('_', ' ')}: {val}")
    # Any custom attributes the user added.
    for key, val in attributes.items():
        if key not in DEFAULT_ATTRIBUTES and val not in (None, "", []):
            parts.append(f"{key.replace('_', ' ')}: {val}")
    return "; ".join(parts)


async def suggest_name(attributes: dict[str, Any], kind: str = "character") -> dict[str, Any]:
    """Ask the model for ONE name matching the attributes (COMPACT request).

    USER REQUEST (2026-09-27): the name should match the character's attributes
    (race, skin tone, build, hair, eyes, ...). The request is deliberately TINY —
    a one-line system instruction + a one-line attribute list — NOT the full
    assistant system prompt, so it costs only a few tokens.

    BODY TYPES (user decision 2026-09-27): a body type's name is a DESCRIPTIVE
    LABEL for the physique, not a person name — pass kind="body_type" to get a
    short descriptive label instead of a first name.

    Returns {"ok": True, "name": "..."} or {"ok": False, "error": "..."}.
    """
    import httpx
    from backend.config import fresh_env_key, OPENROUTER_MODEL

    key = fresh_env_key("OPENROUTER_API_KEY")
    if not key:
        return {"ok": False, "error": "OPENROUTER_API_KEY is not set in .env."}
    is_body = str(kind or "").strip().lower() == "body_type"
    attrs = attributes or {}
    line = _attributes_line(attrs)
    if not line:
        line = ("no attributes given — pick any short descriptive physique label"
                if is_body else "no attributes given — pick any realistic first name")
    user_msg = (f"Attributes: {line}. Give one short descriptive physique label that fits."
                if is_body else f"Attributes: {line}. Give one first name that fits.")
    payload = {
        "model": OPENROUTER_MODEL,
        "messages": [
            {"role": "system", "content": _BODY_TYPE_NAME_SYSTEM if is_body else _NAME_SYSTEM},
            {"role": "user", "content": user_msg},
        ],
        # TOKEN BUDGET (fix 2026-09-27, seen live): the active model is a
        # REASONING model — with max_tokens=12 the whole budget was consumed by
        # reasoning tokens (reasoning_tokens=12, content=null, finish_reason
        # "length"), so the name was never emitted and the parse crashed with
        # "list index out of range". A generous budget lets the reasoning finish
        # AND the one-word name fit.
        "max_tokens": 200,
        "temperature": 1.0,
    }
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                "https://openrouter.ai/api/v1/chat/completions",
                json=payload,
                headers={"Authorization": f"Bearer {key}"},
            )
        if resp.status_code != 200:
            logger.warning("[Characters] Name suggestion failed: HTTP %d.", resp.status_code)
            return {"ok": False, "error": f"OpenRouter HTTP {resp.status_code}"}
        data = resp.json()
        text = (data.get("choices") or [{}])[0].get("message", {}).get("content", "") or ""
        # GUARD (fix 2026-09-27, seen live): a reasoning model can return an
        # EMPTY content (all tokens spent on reasoning) — splitlines() then
        # yields an empty list and [0] raised "list index out of range".
        lines = text.strip().splitlines()
        name = lines[0].strip().strip('"').strip("'").strip(".").strip() if lines else ""
        if is_body:
            # A body-type label may be a short phrase — keep up to 4 words.
            name = " ".join(name.split()[:4])
        else:
            # Keep only the first word (a name), drop any stray words.
            name = name.split()[0] if name.split() else ""
        if not name:
            return {"ok": False, "error": "The model returned no name."}
        logger.info("[Characters] Suggested name '%s' for attributes: %s", name, line)
        return {"ok": True, "name": name}
    except Exception as exc:  # noqa: BLE001 — network/parse errors are non-fatal
        logger.warning("[Characters] Name suggestion error: %s", exc)
        return {"ok": False, "error": str(exc)}

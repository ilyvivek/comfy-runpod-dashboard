"""Experiment comparison history — the memory of A/B comparison tests.

USER REQUEST (2026-09-24, Mods_to_make.md "Now" — the Experiment feature
refinement): when the AI runs a COMPARISON experiment (baseline vs variant,
same seed, one variable changed), the app must:

1. Link the images together as a comparison GROUP so the viewer can display
   them SIDE BY SIDE as part of that experiment.
2. Give every experiment image a SHORT, user-typable IMAGE ID (a few
   characters, e.g. "K7F2") so the user can clearly say which image they
   mean in feedback or chat ("K7F2 was better").
3. BLINDING REMOVED (user decision 2026-09-25): the old blinding feature is
   GONE completely — every experiment's variable, roles and intents are
   ALWAYS visible to the user AND to the AI. Any "blinded" fields left in
   an older data file are stripped on load.
4. Keep a persisted EXPERIMENT HISTORY list (every past group: the variable
   tested and the images with their IDs).

RUN BATCHING (fix 2026-09-24, seen live: the AI reused the group id
"exp-physique-1" across two separate agent runs, so the second run's
baseline image appeared inside the first run's compare view): every image
entry records the agent RUN that generated it (run_id), and the compare
pane / history card only show images from the SAME run batch as the image
being viewed. The AI may reuse group ids freely — the app de-duplicates.

The file lives NEXT TO THE EXE (like stall_history.json / recipe_library.json)
so it survives restarts and is not wiped by PyInstaller's temp folder.

The per-image "intent" field is UNCHANGED (user mandate 2026-09-24): the AI
still writes an intent on EVERY experiment image individually; the experiment
fields here are IN ADDITION to it.

All log messages are prefixed [Experiments] and written in plain English.
"""
from __future__ import annotations

import json
import logging
import re
import secrets
import sys
import threading
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("Experiments")

EXPERIMENTS_FILENAME = "experiment_history.json"

# IMAGE IDs are 4 characters from an unambiguous alphabet (no 0/O/1/I) so the
# user can read them aloud and type them without mistakes.
_IMAGE_ID_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
_IMAGE_ID_LEN = 4

# Group ids come from the AI; normalize them to a short safe slug.
_GROUP_ID_MAX = 24
_GROUP_ID_RE = re.compile(r"[^A-Za-z0-9_-]+")
_VALID_ROLE = ("baseline", "variant", "confirm")


def _history_path() -> Path:
    """Locate the history file in the ONE data store (user mandate 2026-09-25)."""
    from backend.data_paths import data_file
    return data_file(EXPERIMENTS_FILENAME)


def load_history() -> dict[str, Any]:
    """Read the experiment history file.

    Shape: {"groups": [ {group fields...}, ... ]} — a list keyed under
    "groups" so future fields can be added without a migration.
    Returns {"groups": []} if missing/corrupt.

    VERDICT REMOVAL (user decision 2026-09-24): any "verdict" fields left in
    an older data file are STRIPPED here — the verdict feature is gone and
    must not be tracked or displayed anywhere.
    BLINDING REMOVAL (user decision 2026-09-25): "blinded" fields are stripped
    the same way — all experiment info is always visible.
    """
    path = _history_path()
    if not path.exists():
        return {"groups": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("groups"), list):
            return {"groups": []}
        for group in data["groups"]:
            if isinstance(group, dict):
                group.pop("verdict", None)
                group.pop("blinded", None)
        return data
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("[Experiments] Could not read %s (%s) — starting empty.", path, exc)
        return {"groups": []}


def save_history(data: dict[str, Any]) -> None:
    """Write the experiment history to disk (atomic-ish: temp then rename)."""
    path = _history_path()
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        logger.error("[Experiments] Could not write %s: %s", path, exc)


def _normalize_group_id(raw: Any) -> str:
    """Turn the AI's group id into a short safe slug (max 24 chars)."""
    text = str(raw or "").strip()
    if not text:
        text = "exp"
    slug = _GROUP_ID_RE.sub("-", text)[:_GROUP_ID_MAX].strip("-") or "exp"
    return slug


def normalize_role(raw: Any) -> str:
    """Accept only 'baseline', 'variant' or 'confirm' (anything else → '')."""
    text = str(raw or "").strip().lower()
    return text if text in _VALID_ROLE else ""


# IDs handed out by this app session (reserved for queued jobs or minted at save time), so two jobs can never get the same one.
_minted_ids: set[str] = set()
_mint_lock = threading.Lock()


def saved_image_ids() -> set[str]:
    """Every IMAGE ID already in the experiment history (all groups, all images)."""
    used: set[str] = set()
    for group in load_history().get("groups") or []:
        for img in group.get("images") or []:
            used.add(str(img.get("image_id") or "").upper())
    return used


def assign_image_id(used: set[str] | None = None) -> str:
    """Generate a fresh 4-character IMAGE ID that is not used by any image in the experiment history
    and was not handed out earlier in this app session (reserved for a queued job)."""
    taken = set(saved_image_ids() if used is None else used)
    with _mint_lock:
        taken |= _minted_ids
        for _ in range(200):
            candidate = "".join(secrets.choice(_IMAGE_ID_ALPHABET) for _ in range(_IMAGE_ID_LEN))
            if candidate not in taken:
                break
        else:
            # Practically unreachable (26k+ combinations) — extend to 5 chars as a fallback.
            candidate = "".join(secrets.choice(_IMAGE_ID_ALPHABET) for _ in range(_IMAGE_ID_LEN + 1))
        _minted_ids.add(candidate)
    return candidate


def reserve_image_ids(wanted: Any, count: int, held: set[str]) -> list[str]:
    """The IMAGE IDs a job being queued will use, one per expected output file.

    An id the job already carries (a retried or re-queued job) is kept while no saved image uses it and no
    other waiting or running job holds it (`held`); otherwise a fresh one is handed out."""
    saved = saved_image_ids()
    carried = [str(i or "").strip().upper() for i in wanted] if isinstance(wanted, (list, tuple)) else []
    taken = saved | {str(i).upper() for i in held}
    ids: list[str] = []
    for i in range(max(1, int(count or 1))):
        cand = carried[i] if i < len(carried) else ""
        valid = len(cand) >= _IMAGE_ID_LEN and all(c in _IMAGE_ID_ALPHABET for c in cand)
        if not valid or cand in taken:
            cand = assign_image_id(saved)
        with _mint_lock:
            _minted_ids.add(cand)
        taken.add(cand)
        ids.append(cand)
    return ids


def take_image_id(reserved: list[str], index: int) -> str:
    """The id for saved file number `index`: the reserved one while it is still unused, else a fresh one."""
    saved = saved_image_ids()
    if 0 <= index < len(reserved):
        cand = str(reserved[index] or "").strip().upper()
        if cand and cand not in saved:
            return cand
    return assign_image_id(saved)


def record_experiment_image(
    *,
    group_id: str,
    role: str,
    variable: str,
    image_id: str,
    filename: str,
    date: str,
    intent: str = "",
    run_id: str = "",
    applied: dict[str, Any] | None = None,
    engine: str = "",
) -> dict[str, Any] | None:
    """Record one saved experiment image in its comparison group.

    Creates the group on first sight (with the tested variable), then
    appends the image. The intent is stored per image TOO (it is shown in
    the experiment view) — the top-level intent field on the image's own
    PNG metadata is unchanged and remains the primary source.

    run_id is the agent run that generated this image (RUN BATCHING, see the
    module docstring): the compare pane only shows images from the same run
    batch, so a reused group id can never mix two experiments' images.

    Returns the group dict, or None when the required fields are missing.
    """
    gid = _normalize_group_id(group_id)
    rid = normalize_role(role)
    if not rid:
        logger.warning(
            "[Experiments] Image %s has no valid experiment role (%r) — not recorded as a comparison.",
            filename, role,
        )
        return None
    data = load_history()
    groups: list[dict[str, Any]] = data.setdefault("groups", [])
    group = next((g for g in groups if str(g.get("group_id")) == gid), None)
    if group is None:
        group = {
            "group_id": gid,
            "variable": str(variable or "").strip(),
            "created_at": time.time(),
            "images": [],
        }
        groups.append(group)
        logger.info(
            "[Experiments] New comparison group '%s' (variable=%.80s).",
            gid, str(variable or ""),
        )
    # Keep the group's variable fresh (the AI may refine wording on a later
    # job of the same group).
    if not group.get("variable") and variable:
        group["variable"] = str(variable).strip()
    if engine and not group.get("engine"):
        group["engine"] = str(engine).strip()
    images = group.setdefault("images", [])
    entry = {
        "image_id": str(image_id or "").upper(),
        "filename": str(filename or ""),
        "date": str(date or ""),
        "role": rid,
        "intent": str(intent or "").strip(),
        "run_id": str(run_id or "").strip(),
        "recorded_at": time.time(),
    }
    if engine:
        entry["engine"] = str(engine).strip()
    # ACTUAL PARAMS (user mandate 2026-09-25): record what was ACTUALLY sent to
    # ComfyUI (seed, steps, cfg, the real per-LoRA strengths) so the compare
    # view shows facts, not just the AI's stated intent. The app never changes
    # these values — it only records them.
    if isinstance(applied, dict) and applied:
        entry["applied"] = applied
    # Same image recorded twice (retry) — update in place instead of duplicating.
    existing = next((i for i in images if i.get("filename") == entry["filename"]), None)
    if existing:
        existing.update(entry)
    else:
        images.append(entry)
    save_history(data)
    logger.info(
        "[Experiments] Recorded image %s as '%s' in group '%s' run '%s' (%d image(s) in group).",
        entry["image_id"], rid, gid, entry["run_id"] or "(none)", len(images),
    )
    return group


def batch_key(image: dict[str, Any]) -> str:
    """The RUN BATCH an experiment image belongs to.

    Images recorded before run batching existed (no run_id field) share the
    fallback batch "legacy" — they were captured in one recorded session, so
    they display together as one batch row in the history card.
    """
    text = str((image or {}).get("run_id") or "").strip()
    return text or "legacy"


def images_in_same_batch(group: dict[str, Any] | None, filename: str) -> list[dict[str, Any]]:
    """The images of ONE run batch: all images of the group that were
    generated by the SAME agent run as the given image filename.

    This is what the compare pane and the history card display — a reused
    group id across two agent runs no longer mixes the experiments
    (the wrong-image bug, fixed 2026-09-24). The viewed image itself is
    always included even if it is somehow missing a run_id.
    """
    if not group:
        return []
    images = [i for i in (group.get("images") or []) if isinstance(i, dict)]
    target = next((i for i in images if str(i.get("filename") or "") == str(filename or "")), None)
    if target is None:
        return []
    wanted = batch_key(target)
    same = [i for i in images if batch_key(i) == wanted]
    # Defensive: the viewed image is first so the compare pane can pre-select it.
    same.sort(key=lambda i: 0 if i is target else float(i.get("recorded_at") or 0.0))
    return same


def get_group(group_id: str) -> dict[str, Any] | None:
    """Return one comparison group (or None)."""
    gid = _normalize_group_id(group_id)
    for group in load_history().get("groups") or []:
        if str(group.get("group_id")) == gid:
            return group
    return None


def list_groups() -> list[dict[str, Any]]:
    """All groups, newest first."""
    groups = list(load_history().get("groups") or [])
    groups.sort(key=lambda g: float(g.get("created_at") or 0.0), reverse=True)
    return groups


def find_image(image_id: str) -> dict[str, Any] | None:
    """Look up ONE image across all groups by its short IMAGE ID.

    Returns {"group": {...}, "image": {...}} or None. Used to resolve the
    user's image-ID references in chat feedback ("K7F2 was better").
    """
    wanted = str(image_id or "").strip().upper()
    if not wanted:
        return None
    for group in load_history().get("groups") or []:
        for img in group.get("images") or []:
            if str(img.get("image_id") or "").upper() == wanted:
                return {"group": group, "image": img}
    return None


def find_image_ids_in_text(text: str) -> list[dict[str, Any]]:
    """Find every IMAGE ID mentioned in a free-text message.

    Scans for 4-character tokens from the ID alphabet on word boundaries and
    returns the resolved {"group", "image"} records (deduped, in order of
    appearance). Used by the chat endpoint so the AI sees WHICH images the
    user is talking about when they reference IDs in feedback.
    """
    text = str(text or "")
    if not text:
        return []
    pattern = re.compile(r"(?<![A-Za-z0-9])([2-9A-HJ-NP-Z]{%d})(?![A-Za-z0-9])" % _IMAGE_ID_LEN)
    resolved: list[dict[str, Any]] = []
    seen: set[str] = set()
    for match in pattern.finditer(text.upper()):
        token = match.group(1)
        if token in seen:
            continue
        hit = find_image(token)
        if hit:
            seen.add(token)
            resolved.append(hit)
    return resolved

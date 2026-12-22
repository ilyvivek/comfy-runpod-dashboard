"""Approval for default-model-set changes (image stack AND video sets) + read-only set views.

USER DECISION (2026-12-22): the agent can no longer change a default set on its own. set_default_models and
set_video_default_models create a PENDING PROPOSAL here; the set in use stays as it is until the user approves.
Proposals are stored in `default_model_proposals.json` (via data_file). All log lines start with [DefaultModels].

Events (main.broadcast):
  {"type": "default_models_proposal", "proposal": P}                      on create
  {"type": "default_models_proposal_resolved", "id": ..., "status": "approved"|"rejected"}   on resolve
"""
from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException

from backend.data_paths import data_file

logger = logging.getLogger(__name__)
router = APIRouter()

PROPOSALS_FILENAME = "default_model_proposals.json"
_KEEP_RESOLVED = 40


def _path():
    return data_file(PROPOSALS_FILENAME)


def _read() -> list[dict[str, Any]]:
    path = _path()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        rows = data.get("proposals") if isinstance(data, dict) else None
        return [r for r in (rows or []) if isinstance(r, dict)]
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        logger.warning("[DefaultModels] Could not read %s (%s) - treating it as empty.", path, exc)
        return []


def _write(rows: list[dict[str, Any]]) -> None:
    pending = [r for r in rows if r.get("status") == "pending"]
    done = [r for r in rows if r.get("status") != "pending"][-_KEEP_RESOLVED:]
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"proposals": done + pending}, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _view(ref: dict[str, Any]) -> dict[str, Any]:
    return {"filename": str(ref.get("filename") or ""), "type": str(ref.get("type") or ""),
            "strength": ref.get("strength")}


def _clean(models: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [_view(m) for m in (models or []) if isinstance(m, dict) and str(m.get("filename") or "").strip()]


def _diff(current: list[dict[str, Any]], proposed: list[dict[str, Any]]) -> tuple[list, list, list]:
    cur = {m["filename"].lower(): m for m in current}
    new = {m["filename"].lower(): m for m in proposed}
    added = [m for k, m in new.items() if k not in cur]
    removed = [m for k, m in cur.items() if k not in new]
    changed = []
    for k, m in new.items():
        if k in cur and cur[k].get("strength") != m.get("strength"):
            changed.append({"filename": m["filename"], "old_strength": cur[k].get("strength"), "new_strength": m.get("strength")})
    return added, removed, changed


def _current_for(kind: str, model_choice: str | None) -> list[dict[str, Any]]:
    if kind == "image":
        from backend.default_models import load
        return _clean(load().get("models") or [])
    from backend.video_default_models import get_set
    return _clean(get_set(str(model_choice or "")))


def _label(kind: str, model_choice: str | None) -> str:
    if kind == "image":
        return "Image default set"
    from backend.video_default_models import label_for
    return label_for(str(model_choice or ""))


def create_proposal(kind: str, models: list[dict[str, Any]], reason: str = "", model_choice: str | None = None) -> dict[str, Any]:
    """Validate and store a PENDING proposal (does not save the set). Raises ValueError for an unusable set.
    Returns the proposal P (see the module docstring); the caller broadcasts it with announce()."""
    if kind not in ("image", "video"):
        raise ValueError(f"Unknown default-set kind '{kind}'.")
    if kind == "image":
        from backend.default_models import _normalise_ref, _validate_types
        refs = [m for m in (_normalise_ref(x) for x in (models or []) if isinstance(x, dict)) if m]
        if not refs:
            raise ValueError("The default model stack cannot be empty.")
        _validate_types(refs, strict_urls=False)
        model_choice = None
    else:
        from backend.video_default_models import validate
        refs = validate(str(model_choice or ""), models)
    proposed = _clean(refs)
    current = _current_for(kind, model_choice)
    added, removed, changed = _diff(current, proposed)
    rows = _read()
    replaced: list[str] = []
    for r in rows:  # a newer proposal for the same set replaces the older pending one
        if r.get("status") == "pending" and r.get("kind") == kind and r.get("model_choice") == model_choice:
            r["status"] = "rejected"
            r["resolved_note"] = "replaced by a newer proposal"
            replaced.append(str(r.get("id")))
    p = {
        "id": "dm_" + uuid.uuid4().hex[:10], "kind": kind, "model_choice": model_choice,
        "label": _label(kind, model_choice), "reason": str(reason or "").strip(),
        "created_at": datetime.now(timezone.utc).isoformat(), "status": "pending",
        "current": current, "proposed": proposed, "added": added, "removed": removed, "changed": changed,
        "replaces": replaced,
    }
    rows.append(p)
    _write(rows)
    logger.info("[DefaultModels] Proposal %s created for the %s: %d model(s) proposed (%d added, %d removed, %d strength change(s)). "
                "The current set stays in use until the user approves. Reason: %s",
                p["id"], p["label"], len(proposed), len(added), len(removed), len(changed), p["reason"] or "(none given)")
    return p


async def announce(p: dict[str, Any]) -> None:
    for old_id in p.get("replaces") or []:  # close the older card on screen so it cannot be approved
        logger.info("[DefaultModels] Proposal %s was replaced by %s; closing its card.", old_id, p.get("id"))
        await _resolved(old_id, "rejected")
    try:
        from backend.main import broadcast
        await broadcast({"type": "default_models_proposal", "proposal": p})
    except Exception as exc:
        logger.warning("[DefaultModels] Could not broadcast proposal %s: %s", p.get("id"), exc)


async def _resolved(pid: str, status: str) -> None:
    try:
        from backend.main import broadcast
        await broadcast({"type": "default_models_proposal_resolved", "id": pid, "status": status})
    except Exception as exc:
        logger.warning("[DefaultModels] Could not broadcast the outcome of proposal %s: %s", pid, exc)


def _pending(pid: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows = _read()
    p = next((r for r in rows if r.get("id") == pid), None)
    if p is None:
        raise HTTPException(status_code=404, detail=f"Proposal '{pid}' was not found.")
    if p.get("status") != "pending":
        raise HTTPException(status_code=409, detail=f"Proposal '{pid}' is already {p.get('status')}.")
    return rows, p


@router.post("/api/default-models/propose")
async def propose(req: dict[str, Any]) -> dict[str, Any]:
    """A chat-level set_default_models / set_video_default_models lands here: it only creates a PENDING proposal
    (the approval card appears through the websocket); nothing is saved until /proposals/{id}/approve."""
    kind = str((req or {}).get("kind") or "").strip().lower()
    models = (req or {}).get("models")
    if not (isinstance(models, list) and models):
        raise HTTPException(status_code=422, detail="The proposed default set cannot be empty.")
    choice = None
    if kind == "video":
        from backend.video_default_models import normalise_choice, VIDEO_CHOICES
        choice = normalise_choice(str((req or {}).get("model_choice") or ""))
        if not choice:
            raise HTTPException(status_code=422, detail="A video default set needs a valid model_choice: one of " + ", ".join(VIDEO_CHOICES) + ".")
    try:
        p = create_proposal(kind, models, reason=str((req or {}).get("reason") or ""), model_choice=choice)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    await announce(p)
    return {"ok": True, "pending": True, "proposal": p}


@router.get("/api/default-models/proposals")
async def proposals_list() -> dict[str, Any]:
    return {"proposals": [r for r in _read() if r.get("status") == "pending"]}


@router.post("/api/default-models/proposals/{pid}/approve")
async def proposal_approve(pid: str) -> dict[str, Any]:
    rows, p = _pending(pid)
    try:
        if p["kind"] == "image":
            from backend.default_models import save
            save(p["proposed"])
        else:
            from backend.video_default_models import save_set
            save_set(str(p.get("model_choice") or ""), p["proposed"])
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    p["status"] = "approved"
    p["resolved_at"] = datetime.now(timezone.utc).isoformat()
    _write(rows)
    logger.info("[DefaultModels] The user APPROVED proposal %s: the %s is now saved (%d model(s)).", pid, p["label"], len(p["proposed"]))
    await _resolved(pid, "approved")
    return {"ok": True, "proposal": p}


@router.post("/api/default-models/proposals/{pid}/reject")
async def proposal_reject(pid: str) -> dict[str, Any]:
    rows, p = _pending(pid)
    p["status"] = "rejected"
    p["resolved_at"] = datetime.now(timezone.utc).isoformat()
    _write(rows)
    logger.info("[DefaultModels] The user REJECTED proposal %s: the %s stays as it was.", pid, p["label"])
    await _resolved(pid, "rejected")
    return {"ok": True}


@router.get("/api/default-models/video")
async def video_sets() -> dict[str, Any]:
    from backend.video_default_models import all_sets
    return {"sets": {k: {"label": v["label"], "models": _clean(v["models"])} for k, v in all_sets().items()}}


@router.get("/api/default-models/image")
async def image_set() -> dict[str, Any]:
    return {"models": _current_for("image", None)}

"""Long-form 12: HTTP endpoints for the film record / shot timeline (see backend/film_store.py)."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from backend import film_store

logger = logging.getLogger(__name__)
router = APIRouter()


class FilmUpdateRequest(BaseModel):
    order: list[int] | None = None
    shots: dict[str, dict[str, Any]] = Field(default_factory=dict)


class RerenderRequest(BaseModel):
    new_seed: bool = False
    quality: str = "final"


class RenderFinalsRequest(BaseModel):
    shots: list[int] = Field(default_factory=list)


def _http(exc: Exception) -> HTTPException:
    if isinstance(exc, LookupError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, PermissionError):
        return HTTPException(status_code=409, detail=str(exc))
    return HTTPException(status_code=400 if not isinstance(exc, ValueError) else 409, detail=str(exc))


def _need(group: str) -> dict[str, Any]:
    rec = film_store.load_film(group)
    if not rec:
        raise HTTPException(status_code=404, detail=f"Film '{group}' not found.")
    return rec


@router.get("/api/films")
async def films_list() -> dict[str, Any]:
    return {"films": film_store.list_films()}


# NOTE: declared before /api/films/{group} so "by-file" is never read as a group name.
@router.get("/api/films/by-file")
async def films_by_file(path: str = "") -> dict[str, Any]:
    group = film_store.find_group_by_file(path)
    if not group:
        raise HTTPException(status_code=404, detail="That file is not part of a film.")
    return {"group": group}


@router.get("/api/films/{group}")
async def films_get(group: str) -> dict[str, Any]:
    rec = _need(group)
    rec["status"] = film_store.film_status(rec)
    return rec


def _file_response(group: str, shot: int, field: str) -> FileResponse:
    rec = _need(group)
    s = next((x for x in rec.get("shots") or [] if int(x.get("shot") or 0) == int(shot)), None)
    if not s:
        raise HTTPException(status_code=404, detail=f"Shot {shot} not found in film '{group}'.")
    p = film_store.to_abs(s.get(field) or "")
    if not p or not p.is_file():
        raise HTTPException(status_code=404, detail=f"Shot {shot} has no {field.replace('_file', '')} file (expected {s.get(field)!r}).")
    return FileResponse(p)


@router.get("/api/films/{group}/shots/{shot}/clip")
async def films_clip(group: str, shot: int) -> FileResponse:
    return _file_response(group, shot, "clip_file")


@router.get("/api/films/{group}/shots/{shot}/still")
async def films_still(group: str, shot: int) -> FileResponse:
    rec = _need(group)
    s = next((x for x in rec.get("shots") or [] if int(x.get("shot") or 0) == int(shot)), None)
    p = film_store.to_abs((s or {}).get("still_file") or "")
    if s and (not p or not p.is_file()):
        # text-to-video film: no still image exists, so show the clip's first frame instead
        frame = await asyncio.to_thread(film_store.ensure_shot_frame, group, shot)
        if frame:
            return FileResponse(frame)
    return _file_response(group, shot, "still_file")


@router.post("/api/films/{group}/update")
async def films_update(group: str, req: FilmUpdateRequest) -> dict[str, Any]:
    try:
        rec = film_store.update_film(group, req.order, req.shots)
    except Exception as exc:
        raise _http(exc)
    await film_store._emit(rec)
    return rec


@router.post("/api/films/{group}/rejoin")
async def films_rejoin(group: str) -> dict[str, Any]:
    _need(group)
    res = await film_store.join_film(group, "user pressed re-join")
    if not res.get("ok"):
        raise HTTPException(status_code=409, detail=str(res.get("error") or "the film could not be joined"))
    return {"ok": True}


@router.post("/api/films/{group}/shots/{shot}/rerender")
async def films_rerender(group: str, shot: int, req: RerenderRequest) -> dict[str, Any]:
    try:
        job_id = await film_store.queue_shot(group, shot, bool(req.new_seed), req.quality)
    except Exception as exc:
        raise _http(exc)
    return {"ok": True, "job_id": job_id}


@router.post("/api/films/{group}/draft-all")
async def films_draft_all(group: str) -> dict[str, Any]:
    try:
        ids = await film_store.draft_all(group)
    except Exception as exc:
        raise _http(exc)
    return {"ok": True, "job_ids": ids}


@router.post("/api/films/{group}/render-finals")
async def films_render_finals(group: str, req: RenderFinalsRequest | None = None) -> dict[str, Any]:
    try:
        ids = await film_store.render_finals(group, (req.shots if req else []) or [])
    except Exception as exc:
        raise _http(exc)
    return {"ok": True, "job_ids": ids}


@router.post("/api/films/{group}/delete-clips")
async def films_delete_clips(group: str) -> dict[str, Any]:
    try:
        rec = film_store.delete_clips(group)
    except Exception as exc:
        raise _http(exc)
    await film_store._emit(rec)
    return {"ok": True}

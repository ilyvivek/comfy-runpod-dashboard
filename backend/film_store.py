"""Long-form 12: the FILM RECORD - one folder per scene_group film.

<outputs>/films/<group>/film.json   the record the shot timeline reads (see _new_record)
<outputs>/films/<group>/_jobs.json  the saved job recipe per shot (params, models, first frame ...)
                                    so a shot can be re-rendered later, even after the queue forgot it
<outputs>/films/<group>/shots/      the shot clips (KEPT after joining, hidden from the gallery) and stills

The finished film itself stays in the day folder (<outputs>/YYYY-MM-DD/...) as before; the plan's
colour grade is applied ONCE to the joined film (the ungraded film is kept beside it).
Every log line here starts with [Film]. Nothing in this module can start, stop or time out a pod.
"""
from __future__ import annotations

import asyncio
import contextlib
import copy
import json
import logging
import os
import random
import re
import shutil
import threading
import time
from pathlib import Path
from typing import Any

from backend import session_ctx
from backend.config import OUTPUT_DIR

logger = logging.getLogger(__name__)

TRANSITIONS = ("cut", "crossfade", "jcut")
_io_lock = threading.RLock()
_group_locks: dict[str, asyncio.Lock] = {}
_H3_DRAFT_LORA = "minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors"
_H3_DRAFT_STEPS = 4
_H3_FINAL_STEPS = 8
_DRAFT_W, _DRAFT_H = 1344, 768


# ------------------------------------------------------------------ paths and files

def films_root() -> Path:
    return Path(OUTPUT_DIR) / "films"


def _safe_name(group: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", str(group or "").strip())[:80] or "film"


def film_dir(group: str) -> Path:
    return films_root() / _safe_name(group)


def shots_dir(group: str) -> Path:
    return film_dir(group) / "shots"


def to_rel(path: Path | str) -> str:
    """A path relative to the outputs folder with forward slashes (the way the gallery names files)."""
    p = Path(path)
    try:
        return p.resolve().relative_to(Path(OUTPUT_DIR).resolve()).as_posix()
    except (ValueError, OSError):
        return p.as_posix()


def to_abs(rel: str) -> Path | None:
    """The real file for a relative outputs path; None when empty or when it would leave the outputs folder."""
    raw = str(rel or "").strip().replace("\\", "/").lstrip("/")
    if not raw or ".." in Path(raw).parts:
        return None
    base = Path(OUTPUT_DIR).resolve()
    cand = (base / raw).resolve()
    try:
        cand.relative_to(base)
    except ValueError:
        return None
    return cand


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _write_json_atomic(path: Path, data: Any) -> None:
    with _io_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
        os.replace(tmp, path)


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        logger.warning("[Film] Could not read %s (%s) - treating it as missing.", path, exc)
        return None


def load_film(group: str) -> dict[str, Any] | None:
    rec = _read_json(film_dir(group) / "film.json")
    return rec if isinstance(rec, dict) else None


def save_film(rec: dict[str, Any]) -> None:
    rec["updated"] = _now()
    rec["status"] = film_status(rec)
    _write_json_atomic(film_dir(str(rec.get("group") or "")) / "film.json", rec)


def _load_jobs(group: str) -> dict[str, Any]:
    d = _read_json(film_dir(group) / "_jobs.json")
    return d if isinstance(d, dict) else {}


def _save_jobs(group: str, data: dict[str, Any]) -> None:
    _write_json_atomic(film_dir(group) / "_jobs.json", data)


def film_status(rec: dict[str, Any]) -> str:
    shots = rec.get("shots") or []
    sts = [str(s.get("status") or "") for s in shots]
    if any(s == "failed" for s in sts):
        return "failed"
    if any(s in ("queued", "rendering") for s in sts):
        return "rendering"
    if sts and all(s == "done" for s in sts):
        return "done" if (rec.get("final_file") or rec.get("draft_file")) else "ready"
    return "queued"


def list_films() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    root = films_root()
    if not root.is_dir():
        return out
    for d in root.iterdir():
        rec = _read_json(d / "film.json") if d.is_dir() else None
        if not isinstance(rec, dict):
            continue
        out.append({
            "group": rec.get("group") or d.name, "title": rec.get("title") or rec.get("group") or d.name,
            "final_file": rec.get("final_file") or "", "updated": rec.get("updated") or "",
            "shot_count": len(rec.get("shots") or []), "status": film_status(rec),
        })
    out.sort(key=lambda r: str(r.get("updated") or ""), reverse=True)
    return out


def find_group_by_file(path: str) -> str:
    """The film group that owns this relative output path (the final film, its ungraded copy, a clip or a still)."""
    want = str(path or "").strip().replace("\\", "/").lstrip("/")
    if not want:
        return ""
    root = films_root()
    if not root.is_dir():
        return ""
    for d in root.iterdir():
        rec = _read_json(d / "film.json") if d.is_dir() else None
        if not isinstance(rec, dict):
            continue
        names = [rec.get("final_file"), rec.get("ungraded_file"), rec.get("draft_file")]
        for s in rec.get("shots") or []:
            names.extend([s.get("clip_file"), s.get("final_clip_file"), s.get("still_file")])
        if any(str(n or "").replace("\\", "/").lstrip("/") == want for n in names if n):
            return str(rec.get("group") or d.name)
    return ""


def find_moved_file(rel: str) -> Path | None:
    """Where a clip that the film code MOVED out of its day folder lives now (None when it is not a moved clip).
    Lets the Outputs card / gallery keep showing a shot clip by its old name."""
    want = str(rel or "").strip().replace("\\", "/").lstrip("/")
    if not want:
        return None
    root = films_root()
    if not root.is_dir():
        return None
    for d in root.iterdir():
        rec = _read_json(d / "film.json") if d.is_dir() else None
        if not isinstance(rec, dict):
            continue
        for s in rec.get("shots") or []:
            if str(s.get("orig_clip") or "").replace("\\", "/").lstrip("/") == want and s.get("clip_file"):
                p = to_abs(s.get("clip_file"))
                if p and p.is_file():
                    return p
            if str(s.get("orig_still") or "").replace("\\", "/").lstrip("/") == want and s.get("still_file"):
                p = to_abs(s.get("still_file"))
                if p and p.is_file():
                    return p
    return None


def film_still_files() -> list[tuple[str, int, Path, str]]:
    """Every film shot still the film code moved into films/<group>/shots/: (group, shot, real file, its ORIGINAL day/name path).
    The gallery lists them with the film's final video (the original path keeps old links and thumbnails working)."""
    out: list[tuple[str, int, Path, str]] = []
    root = films_root()
    if not root.is_dir():
        return out
    for d in sorted(root.iterdir()):
        rec = _read_json(d / "film.json") if d.is_dir() else None
        if not isinstance(rec, dict):
            continue
        group = str(rec.get("group") or d.name)
        for s in rec.get("shots") or []:
            orig = str(s.get("orig_still") or "").replace("\\", "/").lstrip("/")
            p = to_abs(s.get("still_file") or "") if s.get("still_file") else None
            if orig and p and p.is_file() and orig.count("/") == 1:
                try:
                    out.append((group, int(s.get("shot") or 0), p, orig))
                except (TypeError, ValueError):
                    continue
    return out


def is_film_part_clip(rel: str) -> bool:
    """True when this output file (day-folder path like '2026-12-22/x.mp4') is a SHOT clip of a film, not its final video.
    Matches the moved clip's old name (orig_clip) and the clip's current name (clip_file). Used to hide shot clips from the gallery."""
    want = str(rel or "").strip().replace("\\", "/").lstrip("/")
    if not want:
        return False
    names = _film_part_names()
    if want in names:
        return True
    # A leftover "<clip>_loud.mp4" (loudness copy that could not replace the clip) is a copy of a shot clip too.
    base, dot, ext = want.rpartition(".")
    if dot and base.endswith("_loud") and f"{base[:-5]}.{ext}" in names:
        return True
    return False


_PART_CACHE: dict[str, Any] = {"stamp": None, "names": set()}


def _film_part_names() -> set[str]:
    root = films_root()
    if not root.is_dir():
        return set()
    try:
        dirs = [d for d in root.iterdir() if d.is_dir()]
        stamp = tuple(sorted((d.name, (d / "film.json").stat().st_mtime_ns if (d / "film.json").is_file() else 0) for d in dirs))
    except OSError:
        return set()
    if _PART_CACHE["stamp"] == stamp:
        return _PART_CACHE["names"]
    names: set[str] = set()
    for d in dirs:
        rec = _read_json(d / "film.json")
        if not isinstance(rec, dict):
            continue
        keep = {str(rec.get("final_file") or "").replace("\\", "/").lstrip("/"), str(rec.get("ungraded_file") or "").replace("\\", "/").lstrip("/"),
                str(rec.get("draft_file") or "").replace("\\", "/").lstrip("/")}
        for s in rec.get("shots") or []:
            for k in ("clip_file", "orig_clip"):
                n = str(s.get(k) or "").replace("\\", "/").lstrip("/")
                if n and n not in keep:
                    names.add(n)
    _PART_CACHE["stamp"] = stamp
    _PART_CACHE["names"] = names
    return names


def ensure_shot_frame(group: str, shot_no: int) -> Path | None:
    """A picture for a shot tile when the shot has no still image (text-to-video films): the clip's first frame,
    extracted once with ffmpeg and cached beside the clip (re-extracted when the clip is newer). None when impossible."""
    rec = load_film(group)
    if not rec:
        return None
    shot = next((s for s in rec.get("shots") or [] if int(s.get("shot") or 0) == int(shot_no)), None)
    if not shot:
        return None
    clip = to_abs(shot.get("clip_file") or "")
    if not clip or not clip.is_file():
        return None
    out = clip.with_name(f"shot_{int(shot_no):02d}_frame.png")
    try:
        if out.is_file() and out.stat().st_mtime >= clip.stat().st_mtime:
            return out
        from backend.video_stitch import extract_video_frame
        data = extract_video_frame(clip, 0.0)
        if not data:
            logger.warning("[Film] Could not read a first frame from %s for the shot %s tile (ffmpeg gave nothing).", clip.name, shot_no)
            return None
        out.write_bytes(data)
        logger.info("[Film] Shot %s of '%s' has no still image; saved the clip's first frame as %s for its tile.", shot_no, group, to_rel(out))
        return out
    except Exception as exc:
        logger.warning("[Film] Could not make the first-frame picture for shot %s of '%s' (%s).", shot_no, group, exc)
        return None


# ------------------------------------------------------------------ broadcasting

async def _emit(rec: dict[str, Any], rendering_shot: int = 0) -> None:
    try:
        from backend.main import broadcast
        shots = rec.get("shots") or []
        if not rendering_shot:
            cur = next((s for s in shots if s.get("status") == "rendering"), None)
            rendering_shot = int(cur.get("shot") or 0) if cur else 0
        await broadcast({"type": "film_update", "data": rec})
        await broadcast({"type": "film_progress", "data": {
            "group": rec.get("group"), "done": sum(1 for s in shots if s.get("status") == "done"),
            "total": len(shots), "rendering_shot": rendering_shot}})
    except Exception as exc:
        logger.warning("[Film] Could not broadcast the film update for %s: %s", rec.get("group"), exc)


def _lock_for(group: str) -> asyncio.Lock:
    lk = _group_locks.get(group)
    if lk is None:
        lk = _group_locks[group] = asyncio.Lock()
    return lk


# ------------------------------------------------------------------ registering jobs

# film folder name -> the session that took it first (covers the time before its record exists)
_name_claims: dict[str, str] = {}


def session_film_name(group: str, session_id: str) -> str:
    """The film name one session uses for `group`. Two sessions can pick the same name, and they must not
    write into one film folder: the second one gets the name plus a piece of its session id. Same answer
    every time for the same session, so every shot and still of one plan stays together."""
    group = str(group or "").strip()
    sid = str(session_id or "").strip()
    if not group or not sid:
        return group
    name, tail = group, re.sub(r"[^A-Za-z0-9]+", "", sid)[-6:]
    for _ in range(5):
        key = _safe_name(name).lower()
        rec = load_film(name)
        owner = str((rec or {}).get("session_id") or "") or ("" if rec else _name_claims.get(key, ""))
        if not owner or owner == sid:
            _name_claims[key] = sid
            if name != group:
                logger.info("[Film] Film name '%s' belongs to another session - session '%s' uses '%s'.", group, sid, name)
            return name
        name = f"{name[:72]}-{tail}"   # _safe_name keeps 80 characters
    logger.warning("[Film] No free film name found for '%s' (session '%s') - using '%s'.", group, sid, name)
    return name


def _has_turbo(models: list[dict[str, Any]]) -> bool:
    return any(str(m.get("filename") or "") == _H3_DRAFT_LORA for m in (models or []))


def register_job(job: Any) -> str:
    """Called by the queue for EVERY new job. For a scene-film VIDEO job: create or update the film record
    and save the job's recipe. Always removes the helper key "_film" from the job's params. Never raises.
    Returns the group ('' when this job is not part of a film)."""
    try:
        p = job.params
        meta = p.pop("_film", None)
        group = str(p.get("scene_group") or "").strip()
        meta = meta if isinstance(meta, dict) else {}
        sid = str(getattr(job, "session_id", "") or "")
        if group and not meta.get("rerender"):
            # stills too (frames 0): the queue matches them to their video by this name
            own = session_film_name(group, sid)
            if own != group:
                group = p["scene_group"] = own
        if not group or int(p.get("frames") or 0) <= 0:
            return ""
        sh = meta.get("shot") if isinstance(meta.get("shot"), dict) else {}
        try:
            idx = int(p.get("scene_index") or 0)
        except (TypeError, ValueError):
            idx = 0
        rec = load_film(group)
        if rec is None:
            rec = {"group": group, "created": _now(), "updated": _now(),
                   "title": str(meta.get("title") or p.get("post_title") or group)[:200],
                   "script": str(meta.get("script") or ""), "grade": {}, "final_file": "", "ungraded_file": "",
                   "day_dir": "", "shots": []}
            logger.info("[Film] New film record '%s' created (title '%s').", group, rec["title"])
        if idx <= 0:
            idx = max([int(s.get("shot") or 0) for s in rec["shots"]] + [0]) + 1
        if sid and not rec.get("session_id"):
            rec["session_id"] = sid
        if meta.get("script") and not rec.get("script"):
            rec["script"] = str(meta.get("script"))
        if isinstance(p.get("color_grade"), dict) and p["color_grade"] and not rec.get("grade"):
            rec["grade"] = dict(p["color_grade"])
        if p.get("seed") in (None, "", -1, "-1", 0, "0"):
            seed_before = p.get("seed")
            p["seed"] = random.randint(1, 2 ** 32 - 1)
            logger.info("[Film] Shot %d had seed %r (unset or 0); gave it its own random seed %s so a re-render can repeat it.", idx, seed_before, p["seed"])
        try:
            secs = float(sh.get("seconds"))
        except (TypeError, ValueError):
            secs = 0.0
        if secs <= 0:
            try:
                secs = round(int(p.get("frames") or 0) / float(p.get("fps") or 24), 2)
            except (TypeError, ValueError, ZeroDivisionError):
                secs = 0.0
        trans = str(sh.get("transition") or "cut").strip().lower()
        if trans not in TRANSITIONS:
            logger.warning("[Film] Shot %d transition expected one of %s, found %r - using cut.", idx, TRANSITIONS, trans)
            trans = "cut"
        if idx == 1:
            trans = "cut"
        shot_model = str(sh.get("model") or "")
        if not shot_model:
            shot_model = str(p.get("model_choice") or p.get("model") or "").strip()
            if shot_model:
                logger.info("[Film] Shot %d model taken from job params: %s", idx, shot_model)
        if not shot_model and job.models:
            try:
                from backend.recipe_library import _detect_video_family, models_have_wanh3_still
                inferred = _detect_video_family(_core_names(job.models), wanh3_still=models_have_wanh3_still(job.models))
                if inferred:
                    shot_model = inferred
                    logger.info("[Film] Shot %d model inferred from queued models: %s", idx, shot_model)
            except Exception as exc:
                logger.warning("[Film] Could not infer shot %d model from queued models (%s).", idx, exc)
        entry = {
            "shot": idx, "scene_index": idx, "prompt": str(p.get("prompt") or ""), "seed": p.get("seed"),
            "seconds": secs, "model": shot_model, "transition": trans, "trim_in": 0.0, "trim_out": 0.0,
            "still_file": "", "clip_file": "", "status": "queued",
            "quality": "draft" if _has_turbo(job.models) else "final", "approved": False,
            "job_id": job.job_id, "error": "",
        }
        old = next((s for s in rec["shots"] if int(s.get("shot") or 0) == idx), None)
        if old is not None:
            old.update({k: entry[k] for k in ("prompt", "seed", "seconds", "status", "quality", "job_id", "error")})
            if entry["model"]:
                old["model"] = entry["model"]
            else:
                logger.info("[Film] Shot %d of '%s' re-queued without model info - keeping the shot's earlier model '%s'.", idx, group, old.get("model") or "")
            old["transition"] = entry["transition"] if not old.get("transition") else old["transition"]
        else:
            rec["shots"].append(entry)
            if not rec.get("final_file"):
                rec["shots"].sort(key=lambda s: int(s.get("shot") or 0))
        jobs = _load_jobs(group)
        jobs[str(idx)] = {
            "params": copy.deepcopy(p), "models": copy.deepcopy(job.models), "reference_image": job.reference_image,
            "face_reference": job.face_reference, "face_identities": list(job.face_identities or []),
            "control_reference": job.control_reference, "workflow": job.workflow, "recipe_id": job.recipe_id,
            "source": job.source, "run_id": job.run_id,
        }
        _save_jobs(group, jobs)
        save_film(rec)
        logger.info("[Film] Shot %d of '%s' registered: %.1f s, transition %s, seed %s, model '%s' (film now has %d shot(s)).",
                    idx, group, secs, trans, p.get("seed"), entry["model"], len(rec["shots"]))
        return group
    except Exception as exc:
        logger.warning("[Film] Could not register a job in a film record (%s) - the job still runs.", exc)
        try:
            job.params.pop("_film", None)
        except Exception:
            pass
        return ""


def _find_shot(job: Any) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    p = job.params or {}
    group = str(p.get("scene_group") or "").strip()
    if not group or int(p.get("frames") or 0) <= 0:
        return None, None
    rec = load_film(group)
    if not rec:
        return None, None
    try:
        idx = int(p.get("scene_index") or 0)
    except (TypeError, ValueError):
        idx = 0
    shot = next((s for s in rec.get("shots") or [] if int(s.get("shot") or 0) == idx), None)
    return rec, shot


async def on_job_start(job: Any) -> None:
    try:
        rec, shot = _find_shot(job)
        if not shot:
            return
        shot["status"] = "rendering"
        shot["job_id"] = job.job_id
        shot["error"] = ""
        save_film(rec)
        logger.info("[Film] Shot %s of '%s' is rendering (job %s).", shot.get("shot"), rec.get("group"), job.job_id)
        await _emit(rec, int(shot.get("shot") or 0))
    except Exception as exc:
        logger.warning("[Film] on_job_start failed: %s", exc)


async def on_job_failed(job: Any, reason: str = "") -> None:
    try:
        rec, shot = _find_shot(job)
        if not shot:
            return
        shot["status"] = "failed"
        shot["error"] = str(reason or job.error or "failed")[:500]
        save_film(rec)
        logger.error("[Film] Shot %s failed - film not joined; re-render it (film '%s', reason: %s).",
                     shot.get("shot"), rec.get("group"), shot["error"])
        # A failed (or cancelled) shot stops the rest of the film: shots not started yet are cancelled
        # (not run, not kept for the next pod) and marked "stopped" so the user can re-render them.
        try:
            from backend.generation_queue import generation_queue
            group = str(rec.get("group") or "")
            why = f"stopped because shot {shot.get('shot')} failed: {shot['error']}"
            if str(getattr(job, "status", "")) == "cancelled":
                why = f"stopped because shot {shot.get('shot')} was cancelled: {shot['error']}"
            stopped = await generation_queue.cancel_group_pending(
                group, why, except_job_id=str(job.job_id), session_id=str(getattr(job, "session_id", "") or ""))
            if stopped:
                rec2 = load_film(group) or rec
                for s2 in rec2.get("shots") or []:
                    if int(s2.get("shot") or 0) in stopped and s2.get("status") in ("queued", "rendering"):
                        s2["status"] = "stopped"
                        s2["error"] = why[:500]
                save_film(rec2)
                rec = rec2
                logger.warning("[Film] Film '%s' stopped: shot(s) %s were not run (%s). Re-render them to retry.", group, sorted(stopped), why)
        except Exception as stop_exc:
            logger.warning("[Film] Could not stop the remaining shots of '%s': %s", rec.get("group"), stop_exc)
        await _emit(rec)
    except Exception as exc:
        logger.warning("[Film] on_job_failed failed: %s", exc)


async def on_job_done(job: Any, queue_jobs: list[Any]) -> bool:
    """A scene video job finished. Record the clip and its still; when every shot is done, join the film.
    Returns True when the film code handled it (so the old join must not run)."""
    try:
        rec, shot = _find_shot(job)
        if not shot:
            return False
        group = str(rec["group"])
        clip = next((str(f) for f in (job.output_files or []) if str(f).lower().endswith(".mp4")), "")
        if not clip or not Path(clip).is_file():
            logger.error("[Film] Shot %s of '%s' finished but its clip file is missing (expected an .mp4 in %s, found %s).",
                         shot.get("shot"), group, job.output_files, "nothing" if not clip else clip)
            await on_job_failed(job, "the finished clip file could not be found")
            return True
        shot["clip_file"] = to_rel(clip)
        shot["status"] = "done"
        shot["error"] = ""
        shot["seed"] = (job.params or {}).get("seed", shot.get("seed"))
        if not rec.get("day_dir"):
            rec["day_dir"] = to_rel(Path(clip).parent)
        if not shot.get("still_file"):
            for j in queue_jobs:
                if j is job or j.status != "done":
                    continue
                jp = j.params or {}
                if str(jp.get("scene_group") or "").strip() != group or int(jp.get("scene_index") or 0) != int(shot.get("shot") or 0):
                    continue
                img = next((str(f) for f in (j.output_files or []) if str(f).lower().endswith((".png", ".jpg", ".jpeg", ".webp"))), "")
                if img and Path(img).is_file():
                    shot["still_file"] = to_rel(img)
                    break
        save_film(rec)
        logger.info("[Film] Shot %s of '%s' done: clip %s (%d of %d shots done).", shot.get("shot"), group, shot["clip_file"],
                    sum(1 for s in rec["shots"] if s.get("status") == "done"), len(rec["shots"]))
        await _emit(rec)
        shots = rec["shots"]
        if not all(s.get("status") == "done" for s in shots):
            return True
        if len(shots) < 2:
            await _single_shot_grade(rec, job)
            return True
        await join_film(group, "all shots done")
        return True
    except Exception as exc:
        logger.error("[Film] on_job_done failed: %s", exc)
        return False


async def _single_shot_grade(rec: dict[str, Any], job: Any) -> None:
    """A film with only one shot is never joined; the plan's grade is applied to that one clip (the old per-job behaviour)."""
    try:
        shot = rec["shots"][0]
        clip = to_abs(shot.get("clip_file") or "")
        if clip and rec.get("grade") and clip.is_file():
            from backend.video_stitch import apply_designed_grade
            ok = await asyncio.to_thread(apply_designed_grade, clip, rec["grade"])
            logger.info("[Film] Film '%s' has one shot; the grade was %s.", rec.get("group"), "applied to the clip" if ok else "not applied")
        rec["final_file"] = shot.get("clip_file") or ""
        save_film(rec)
        await _emit(rec)
    except Exception as exc:
        logger.warning("[Film] Single-shot grade step failed (%s) - the clip is delivered as it is.", exc)


# ------------------------------------------------------------------ joining

def _move_clip_safely(src: Path, dst: Path, what: str) -> tuple[Path, bool]:
    """Move a file, tolerating a player that still holds it open (Windows 'file in use').
    Tries a rename a few times with short waits, then a copy (the original is removed if it can be, else left).
    Returns (the path that now holds the file, True when it is at dst). Never raises; on total failure the file stays at src."""
    last = ""
    for attempt in range(1, 6):
        try:
            os.replace(src, dst)
            if attempt > 1:
                logger.info("[Film] Moved %s on attempt %d: %s -> %s.", what, attempt, src.name, to_rel(dst))
            return dst, True
        except OSError as exc:
            last = str(exc)
            logger.warning("[Film] Could not move %s (%s) - attempt %d of 5, waiting 1 s.", what, exc, attempt)
            time.sleep(1.0)
    try:
        shutil.copy2(src, dst)
        logger.warning("[Film] Moving %s kept failing (%s); COPIED it to %s instead (expected a move, the original is still in use).", what, last, to_rel(dst))
        try:
            src.unlink()
        except OSError as exc:
            logger.warning("[Film] Copied %s but the original %s could not be removed yet (%s) - it stays where it is; nothing is lost.", what, src.name, exc)
        return dst, True
    except OSError as exc:
        logger.error("[Film] Could not move or copy %s (expected the file at %s, found error %s) - it stays at %s and the record keeps that path.",
                     what, to_rel(dst), exc, to_rel(src))
        return src, False


def _join_blocking(rec: dict[str, Any], new_shots: dict[int, dict[str, str]] | None = None) -> dict[str, Any]:
    """Move the clips and stills into films/<group>/shots/, join them in order with trims and transitions,
    grade the joined film once. Runs in a worker thread; returns the new facts (the caller updates the record).
    new_shots is filled IN PLACE as each file moves, so the caller can save the real paths even if a later step raises."""
    from backend.video_stitch import apply_designed_grade, join_shots
    group = str(rec["group"])
    sd = shots_dir(group)
    sd.mkdir(parents=True, exist_ok=True)
    moved_names: list[str] = []
    if new_shots is None:
        new_shots = {}
    clips: list[Path] = []
    any_draft = False
    for s in rec["shots"]:
        n = int(s.get("shot") or 0)
        src = to_abs(s.get("clip_file") or "")
        if not src or not src.is_file():
            return {"ok": False, "error": f"shot {n}'s clip file is missing (expected {s.get('clip_file')!r})"}
        is_draft_shot = str(s.get("quality") or "final") == "draft"
        if is_draft_shot:
            any_draft = True
        # A draft clip gets its own name so it can never overwrite the full-quality clip of the same shot.
        dst = sd / (f"shot_{n:02d}_draft.mp4" if is_draft_shot else f"shot_{n:02d}.mp4")
        entry = {"clip_file": to_rel(src)}
        if src.resolve() != dst.resolve():
            where, moved = _move_clip_safely(src, dst, f"shot {n} clip {src.name}")
            if moved:
                from backend.generation_facts import rename as move_facts
                move_facts(src, dst)  # recipe, title and facts travel with the clip
                moved_names.append(src.name)
                entry = {"clip_file": to_rel(dst), "orig_clip": to_rel(src)}
                logger.info("[Film] Moved shot %d clip %s -> %s (kept, hidden from the gallery).", n, src.name, to_rel(dst))
            dst = where
        else:
            entry = {"clip_file": to_rel(dst)}
        if not is_draft_shot:
            entry["final_clip_file"] = entry["clip_file"]
        logger.info("[Film] Shot %d of '%s' is a %s clip; kept as %s.", n, group, "DRAFT" if is_draft_shot else "final-quality", entry["clip_file"])
        new_shots[n] = dict(entry)
        still = to_abs(s.get("still_file") or "")
        if still and still.is_file():
            sdst = sd / f"shot_{n:02d}_still{still.suffix.lower()}"
            if still.resolve() != sdst.resolve():
                sdst, _ok = _move_clip_safely(still, sdst, f"shot {n} still {still.name}")
                if _ok:
                    moved_names.append(still.name)
                    if sdst.resolve() != still.resolve():
                        entry["orig_still"] = to_rel(still)
                        logger.info("[Film] Moved shot %d still %s -> %s (the old link still works).", n, still.name, to_rel(sdst))
            entry["still_file"] = to_rel(sdst)
        new_shots[n] = dict(entry)
        clips.append(dst)
    trims = [(float(s.get("trim_in") or 0.0), float(s.get("trim_out") or 0.0)) for s in rec["shots"]]
    transitions = [str(s.get("transition") or "cut") for s in rec["shots"]]
    tmp = film_dir(group) / "_join_tmp.mp4"
    tmp.unlink(missing_ok=True)
    ok, detail = join_shots(clips, trims, transitions, tmp)
    if not ok and any(t != "cut" for t in transitions[1:]):
        logger.warning("[Film] Join with transitions %s failed (%s) - trying again with hard cuts only.", transitions, detail)
        tmp.unlink(missing_ok=True)
        ok, detail = join_shots(clips, trims, ["cut"] * len(clips), tmp)
    if not ok or not tmp.is_file():
        tmp.unlink(missing_ok=True)
        return {"ok": False, "error": f"the join failed ({detail})", "new_shots": new_shots, "removed": moved_names}
    # A join that contains ANY draft shot is a draft film: it goes to films/<group>/draft_film.mp4 and never replaces a
    # real final film. It takes the final slot only when there is no final film yet, or the film in that slot is itself a draft.
    use_final_slot = (not any_draft) or (not rec.get("final_file")) or bool(rec.get("final_is_draft"))
    logger.info("[Film] Join of '%s': %s; the film goes to the %s slot (existing final film %r, final slot holds a draft: %s).",
                group, "contains draft shots" if any_draft else "all shots are full quality", "final" if use_final_slot else "separate draft",
                rec.get("final_file") or "", bool(rec.get("final_is_draft")))
    if not use_final_slot:
        final = film_dir(group) / "draft_film.mp4"
    elif rec.get("final_file"):
        final = to_abs(rec["final_file"]) or (Path(OUTPUT_DIR) / rec["final_file"])
    else:
        day = to_abs(rec.get("day_dir") or "") or (Path(OUTPUT_DIR) / time.strftime("%Y-%m-%d"))
        day.mkdir(parents=True, exist_ok=True)
        final = day / f"{time.strftime('%H%M%S')}_ComfyRunPod_scenes.mp4"
        while final.exists():
            final = final.with_name(f"{final.stem}_x{final.suffix}")
    old_ungraded = to_abs(rec.get("ungraded_file") or "") if use_final_slot else None
    if old_ungraded and old_ungraded.is_file():
        old_ungraded.unlink(missing_ok=True)
    final.parent.mkdir(parents=True, exist_ok=True)
    os.replace(tmp, final)
    ungraded_rel = ""
    if rec.get("grade"):
        graded = apply_designed_grade(final, rec["grade"])
        if graded:
            ung = final.with_name(f"{final.stem}_ungraded.mp4")
            if ung.is_file():
                ungraded_rel = to_rel(ung)
        logger.info("[Film] The plan's colour grade was %s on the joined film %s (applied once to the whole film).",
                    "applied" if graded else "NOT applied (kept ungraded)", final.name)
    else:
        logger.info("[Film] The plan has no colour grade; the joined film %s is delivered as joined.", final.name)
    return {"ok": True, "final_file": to_rel(final), "ungraded_file": ungraded_rel, "new_shots": new_shots,
            "removed": moved_names, "day_dir": to_rel(final.parent), "abs_final": str(final),
            "draft_slot": not use_final_slot, "is_draft_film": any_draft}


async def join_film(group: str, reason: str = "") -> dict[str, Any]:
    """Join (or re-join) the film from its saved shots. Returns {"ok": bool, "error"?: str}."""
    async with _lock_for(group):
        rec = load_film(group)
        if not rec:
            return {"ok": False, "error": f"no film '{group}'"}
        if rec.get("clips_deleted"):
            logger.warning("[Film] Film '%s' cannot be re-joined: its shot clips were deleted (the timeline is read-only).", group)
            return {"ok": False, "error": "the shot clips were deleted, so this film cannot be re-joined"}
        bad = [s for s in rec["shots"] if s.get("status") != "done"]
        if bad:
            for s in bad:
                logger.warning("[Film] Film '%s' not joined (%s): shot %s is '%s' (expected done)%s.", group, reason, s.get("shot"),
                               s.get("status"), (" - " + str(s.get("error"))) if s.get("error") else "")
            return {"ok": False, "error": "some shots are not finished: " + ", ".join(str(s.get("shot")) for s in bad)}
        logger.info("[Film] Joining film '%s' (%s): %d shots, order %s, transitions %s.", group, reason, len(rec["shots"]),
                    [s.get("shot") for s in rec["shots"]], [s.get("transition") for s in rec["shots"]])
        partial: dict[int, dict[str, str]] = {}
        try:
            res = await asyncio.to_thread(_join_blocking, copy.deepcopy(rec), partial)
        except Exception as exc:
            logger.error("[Film] Joining film '%s' raised %s - saving the paths that really exist and keeping every clip.", group, exc)
            res = {"ok": False, "error": f"the join step crashed ({exc})", "new_shots": partial}
        rec = load_film(group) or rec
        for s in rec["shots"]:
            upd = (res.get("new_shots") or partial).get(int(s.get("shot") or 0))
            if upd:
                s.update(upd)
        if not res.get("ok"):
            logger.error("[Film] Film '%s' was NOT joined: %s. The shot clips are kept.", group, res.get("error"))
            save_film(rec)
            await _emit(rec)
            return {"ok": False, "error": res.get("error")}
        if res.get("draft_slot"):
            rec["draft_file"] = res["final_file"]
            logger.info("[Film] Film '%s': the joined DRAFT film is %s; the full-quality film %s was left untouched.", group, rec["draft_file"], rec.get("final_file") or "(none)")
            res["abs_final"] = res.get("abs_final") or ""
        else:
            rec["final_file"] = res["final_file"]
            rec["final_is_draft"] = bool(res.get("is_draft_film"))
            rec["ungraded_file"] = res.get("ungraded_file") or ""
            rec["day_dir"] = res.get("day_dir") or rec.get("day_dir") or ""
        save_film(rec)
        _joined = to_abs(res["final_file"])
        if _joined:
            from backend.generation_facts import record_film
            await asyncio.to_thread(record_film, copy.deepcopy(rec), _joined)
        logger.info("[Film] Film '%s' joined: %s (ungraded copy: %s). All %d shot clip(s) kept in %s.", group,
                    res["final_file"], res.get("ungraded_file") or "none", len(rec["shots"]), to_rel(shots_dir(group)))
        await _emit(rec)
        try:
            from backend.main import broadcast
            await broadcast({"type": "scene_film", "data": {"group": group, "file": res.get("abs_final") or "",
                                                            "removed": list(res.get("removed") or [])}})
        except Exception as exc:
            logger.warning("[Film] Could not broadcast scene_film: %s", exc)
        return {"ok": True}


# ------------------------------------------------------------------ editing the record

def update_film(group: str, order: list[Any] | None, shots: dict[str, Any] | None) -> dict[str, Any]:
    rec = load_film(group)
    if not rec:
        raise LookupError(f"no film '{group}'")
    if rec.get("clips_deleted"):
        raise PermissionError("the shot clips were deleted, so the timeline is read-only")
    if order:
        try:
            want = [int(x) for x in order]
        except (TypeError, ValueError):
            raise ValueError(f"order expected a list of shot numbers, found {order!r}")
        have = [int(s.get("shot") or 0) for s in rec["shots"]]
        if sorted(want) != sorted(have):
            raise ValueError(f"order expected exactly the shots {sorted(have)}, found {sorted(want)}")
        by = {int(s.get("shot") or 0): s for s in rec["shots"]}
        rec["shots"] = [by[n] for n in want]
        logger.info("[Film] Film '%s' shot order is now %s.", group, want)
    for key, ch in (shots or {}).items():
        try:
            n = int(key)
        except (TypeError, ValueError):
            raise ValueError(f"shot key expected a number, found {key!r}")
        s = next((x for x in rec["shots"] if int(x.get("shot") or 0) == n), None)
        if s is None or not isinstance(ch, dict):
            raise ValueError(f"shot {n} not found in film '{group}' (shots: {[x.get('shot') for x in rec['shots']]})")
        for f in ("trim_in", "trim_out"):
            if f in ch:
                try:
                    v = float(ch[f])
                except (TypeError, ValueError):
                    raise ValueError(f"{f} expected a number of seconds, found {ch[f]!r}")
                s[f] = max(0.0, round(v, 3))
        if "transition" in ch:
            t = str(ch["transition"]).strip().lower()
            if t not in TRANSITIONS:
                raise ValueError(f"transition expected one of {list(TRANSITIONS)}, found {ch['transition']!r}")
            s["transition"] = t
        if "approved" in ch:
            s["approved"] = bool(ch["approved"])
        logger.info("[Film] Film '%s' shot %d edited: trim_in %s, trim_out %s, transition %s, approved %s.", group, n,
                    s.get("trim_in"), s.get("trim_out"), s.get("transition"), s.get("approved"))
    save_film(rec)
    return rec


def delete_clips(group: str) -> dict[str, Any]:
    """Delete this film's SHOT clip files (final-quality and draft) from disk. Never touches stills, the joined films,
    other films or anything outside this film's recorded clip paths and its own shots folder."""
    rec = load_film(group)
    if not rec:
        raise LookupError(f"no film '{group}'")
    removed = 0
    sd = shots_dir(group).resolve()
    protect = set()
    for k in ("final_file", "ungraded_file", "draft_file"):
        pp = to_abs(rec.get(k) or "")
        if pp:
            protect.add(str(pp.resolve()))
    targets: dict[str, Path] = {}
    for s in rec["shots"]:
        n = int(s.get("shot") or 0)
        for k in ("clip_file", "final_clip_file"):
            p = to_abs(s.get(k) or "")
            if p:
                targets[str(p.resolve())] = p
        for suffix in (f"shot_{n:02d}.mp4", f"shot_{n:02d}_draft.mp4"):
            p = sd / suffix
            targets[str(p.resolve())] = p
    for key, p in targets.items():
        if key in protect:
            logger.info("[Film] Delete shot clips of '%s': kept %s (it is the joined film, not a shot clip).", group, p)
            continue
        if not p.is_file():
            continue
        if p.suffix.lower() != ".mp4":
            continue
        try:
            p.unlink()
            removed += 1
            logger.info("[Film] Delete shot clips of '%s': deleted %s.", group, p)
        except OSError as exc:
            logger.warning("[Film] Could not delete clip %s (%s) - it is still on disk.", p, exc)
    for s in rec["shots"]:
        s["clip_file"] = ""
        s["final_clip_file"] = ""
    rec["clips_deleted"] = True
    save_film(rec)
    logger.info("[Film] Film '%s': deleted %d shot clip file(s) on request; the film and its record are kept (timeline read-only).", group, removed)
    return rec


# ------------------------------------------------------------------ re-rendering

def _core_names(models: list[dict[str, Any]]) -> list[str]:
    return [str(m.get("filename") or "") for m in models
            if (m.get("type") or "").lower() in ("diffusion_models", "checkpoints", "models") and not m.get("svi_extra")]


def _to_final(params: dict[str, Any], models: list[dict[str, Any]], group: str, shot: int) -> None:
    """Take a job recipe that was an H3 draft back to a full-quality one (same seed)."""
    if _has_turbo(models):
        models[:] = [m for m in models if str(m.get("filename") or "") != _H3_DRAFT_LORA]
        try:
            old = int(params.get("steps") or 0)
        except (TypeError, ValueError):
            old = 0
        if old and old <= _H3_DRAFT_STEPS:
            params["steps"] = _H3_FINAL_STEPS
        logger.info("[Film] Shot %d of '%s': the saved recipe was a draft - turned back to full quality (turbo LoRA removed, steps %s -> %s).",
                    shot, group, old, params.get("steps"))


def _to_draft(params: dict[str, Any], models: list[dict[str, Any]], group: str, shot: int, still_path: str = "") -> None:
    from backend.recipe_library import _detect_video_family, models_have_wanh3_still
    family = _detect_video_family(_core_names(models), wanh3_still=models_have_wanh3_still(models))
    try:
        steps = int(params.get("steps") or 0)
    except (TypeError, ValueError):
        steps = 0
    if family == "minimax":
        if not _has_turbo(models):
            try:
                from backend.agent_loop import _h3_early_model_set
                found, _missing = _h3_early_model_set(True)
                lora = next((m for m in found if str(m.get("filename")) == _H3_DRAFT_LORA), None)
            except Exception as exc:
                logger.warning("[Film] Could not look up the turbo draft LoRA (%s).", exc)
                lora = None
            if lora:
                lora = dict(lora)
                lora["type"] = "loras"
                lora["strength"] = 1.0
                models.append(lora)
            else:
                logger.warning("[Film] Shot %d of '%s': the turbo draft LoRA is not in the model library - the draft uses fewer steps without it.", shot, group)
        params["steps"] = _H3_DRAFT_STEPS
        try:
            w, h = int(params.get("width") or 0), int(params.get("height") or 0)
        except (TypeError, ValueError):
            w, h = 0, 0
        if not (w > 0 and h > 0):
            # The recipe stores no size: take it from the resolution text, else from the shot's own opening picture.
            _rs = str(params.get("resolution") or "")
            try:
                if "x" in _rs.lower():
                    w, h = (int(x) for x in _rs.lower().split("x", 1))
            except (TypeError, ValueError):
                w, h = 0, 0
            if not (w > 0 and h > 0) and still_path:
                try:
                    from PIL import Image
                    with Image.open(still_path) as _im:
                        w, h = _im.size
                    logger.info("[Film] Shot %d of '%s': recipe has no picture size - using the shot's own still %s (%dx%d).", shot, group, still_path, w, h)
                except Exception as exc:
                    logger.warning("[Film] Shot %d of '%s': could not read the still's size from %s (%s).", shot, group, still_path, exc)
                    w, h = 0, 0
        if w > _DRAFT_W:
            if h > 0:
                _dh = max(64, int(round(_DRAFT_W * h / w / 32.0)) * 32)
            else:
                _dh = _DRAFT_H
            params["width"], params["height"] = _DRAFT_W, _dh
            if params.get("resolution"):
                params["resolution"] = f"{_DRAFT_W}x{params['height']}"
        _size_txt = (f"picture {w}x{h} -> {params.get('width')}x{params.get('height')}" if w > 0 and h > 0
                     else "picture size not stored in the recipe (the video model's own canvas is used at render time)")
        logger.info("[Film] Shot %d of '%s' DRAFT (MiniMax H3): steps %s -> %d, turbo LoRA %s, %s.", shot, group, steps,
                    _H3_DRAFT_STEPS, "on" if _has_turbo(models) else "unavailable", _size_txt)
    else:
        new_steps = max(4, int(round(steps / 2.0))) if steps else 0
        if new_steps:
            params["steps"] = new_steps
        logger.info("[Film] Shot %d of '%s' DRAFT (%s model): steps %s -> %s (about half, never below 4); same seed, same picture size.",
                    shot, group, family or "other", steps, params.get("steps"))


async def queue_shot(group: str, shot_no: int, new_seed: bool, quality: str, session_id: str = "") -> str:
    """Put one shot back in the queue (same seed unless new_seed). Returns the new job id.
    The job belongs to `session_id`, else the film's own session."""
    from backend.generation_queue import generation_queue
    quality = "draft" if str(quality).strip().lower() == "draft" else "final"
    rec = load_film(group)
    if not rec:
        raise LookupError(f"no film '{group}'")
    if rec.get("clips_deleted"):
        raise PermissionError("the shot clips were deleted, so shots cannot be re-rendered")
    shot = next((s for s in rec["shots"] if int(s.get("shot") or 0) == int(shot_no)), None)
    if shot is None:
        raise LookupError(f"shot {shot_no} not found in film '{group}'")
    if shot.get("status") in ("queued", "rendering"):
        raise ValueError(f"shot {shot_no} is already {shot.get('status')}")
    jobs = _load_jobs(group)
    entry = jobs.get(str(int(shot_no)))
    if not entry:
        raise ValueError(f"shot {shot_no} has no saved render recipe (this film was made before re-rendering existed)")
    if new_seed:
        entry["params"]["seed"] = random.randint(0, 2 ** 32 - 1)
        _save_jobs(group, jobs)
    params = copy.deepcopy(entry["params"])
    models = copy.deepcopy(entry["models"])
    _to_final(params, models, group, int(shot_no))
    # Carry the shot's own opening picture so the re-render never depends on the (auto-cleared) old queue entry.
    if params.get("auto_first_frame") and not entry.get("reference_image"):
        _still = to_abs(shot.get("still_file") or "")
        if _still and _still.is_file():
            params["_first_frame_still"] = str(_still)
            logger.info("[Film] Shot %s of '%s' carries its own opening picture %s for the re-render.", shot_no, group, _still)
        else:
            logger.warning("[Film] Shot %s of '%s': expected a saved opening picture (still_file '%s'), found none on disk - the re-render needs the picture still in the queue.",
                           shot_no, group, shot.get("still_file") or "")
    if quality == "draft":
        _to_draft(params, models, group, int(shot_no), str(params.get("_first_frame_still") or ""))
    logger.info("[Film] Re-rendering shot %s of '%s' as %s with seed %s (%s).", shot_no, group, quality, params.get("seed"),
                "a NEW seed" if new_seed else "the same seed")
    params["_film"] = {"rerender": True}   # keeps this film's name, whichever session asks
    sid = str(session_id or rec.get("session_id") or session_ctx.current() or "")
    with session_ctx.use(sid) if sid else contextlib.nullcontext():
        job = await generation_queue.add_job(
            source=str(entry.get("source") or "ai"), models=models, params=params, recipe_id=str(entry.get("recipe_id") or ""),
            workflow=str(entry.get("workflow") or ""), run_id=str(entry.get("run_id") or ""),
            reference_image=str(entry.get("reference_image") or ""), face_reference=str(entry.get("face_reference") or ""),
            control_reference=str(entry.get("control_reference") or ""), face_identities=list(entry.get("face_identities") or []))
    rec = load_film(group) or rec
    shot = next((s for s in rec["shots"] if int(s.get("shot") or 0) == int(shot_no)), None)
    if shot is not None:
        shot.update({"status": "queued", "quality": quality, "job_id": job.job_id, "error": "", "seed": params.get("seed")})
        save_film(rec)
        await _emit(rec)
    return job.job_id


def _refuse_if_busy(rec: dict[str, Any], group: str, action: str) -> None:
    """All-or-nothing: a whole-film action is refused (nothing queued) while any shot is queued or rendering."""
    busy = [s for s in rec["shots"] if s.get("status") in ("queued", "rendering")]
    if busy:
        nums = ", ".join(f"{int(s.get('shot') or 0)} ({s.get('status')})" for s in busy)
        logger.warning("[Film] %s refused for '%s': shot(s) %s still busy, nothing was queued.", action, group, nums)
        raise ValueError(f"{action} was not started: shot(s) {nums} are still queued or rendering. Wait until every shot has finished, then try again.")


async def draft_all(group: str, session_id: str = "") -> list[str]:
    rec = load_film(group)
    if not rec:
        raise LookupError(f"no film '{group}'")
    _refuse_if_busy(rec, group, "Draft all")
    logger.info("[Film] Draft-all requested for '%s': re-queueing %d shot(s) as drafts (same seeds).", group, len(rec["shots"]))
    return [await queue_shot(group, int(s.get("shot") or 0), False, "draft", session_id) for s in list(rec["shots"])]


async def render_finals(group: str, shots: list[Any] | None, session_id: str = "") -> list[str]:
    rec = load_film(group)
    if not rec:
        raise LookupError(f"no film '{group}'")
    if shots:
        try:
            want = [int(x) for x in shots]
        except (TypeError, ValueError):
            raise ValueError(f"shots expected a list of shot numbers, found {shots!r}")
    else:
        want = [int(s.get("shot") or 0) for s in rec["shots"] if s.get("approved")]
    if not want:
        raise ValueError("no shots to render: none were listed and none are approved")
    _refuse_if_busy(rec, group, "Render finals")
    logger.info("[Film] Render-finals requested for '%s': shots %s at full quality (same seeds).", group, want)
    return [await queue_shot(group, n, False, "final", session_id) for n in want]

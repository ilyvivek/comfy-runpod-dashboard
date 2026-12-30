"""After Hours Gallery helpers (2026-12-18).

What lives here (all plain functions plus one FastAPI router, one include line in main.py):
- DATE+NAME matching: an output is identified by "date|name" because the same file name
  (for example 174636_ComfyRunPod_00003_.png) can exist in two different day folders. The
  old gallery matched experiments by name only, so a new image showed up as an experiment.
- Collections: user-made named groups of images, stored in gallery_collections.json (live data
  file, created on first use, never overwritten).
- Experiment grid: rows = the value being tested, columns = seeds, from experiment_history.json.
- Viewer usage: how often each viewer button was used, read from the [UI] lines in dashboard.log
  (written by frontend/ui_tracking.js), used to order the viewer's More menu.
- Date-aware file actions for the selection bar (delete, show in folder, export folder / zip).
  The old /api/outputs actions find a file by name only, which can pick the wrong day's file.

Log lines are prefixed [Collections] / [AH Gallery] and say what actually happened.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import threading
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.config import OUTPUT_DIR
from backend.data_paths import data_dir, data_file

logger = logging.getLogger("AHGallery")
router = APIRouter()

COLLECTIONS_FILE = "gallery_collections.json"
_lock = threading.RLock()


# ------------------------------------------------------------------ keys
def output_key(date: str, name: str) -> str:
    """The one identity of an output: 'date|name'."""
    return f"{str(date or '').strip()}|{str(name or '').strip()}"


def _safe_part(s: str) -> str:
    s = str(s or "")
    if not s or "/" in s or "\\" in s or s in (".", "..") or ".." in s:
        raise HTTPException(status_code=400, detail="Invalid output file reference.")
    return s


def resolve_output(date: str, name: str) -> Path:
    """Path of ONE output by date folder + file name (path-safe, never name-only)."""
    p = (OUTPUT_DIR / _safe_part(date) / _safe_part(name)).resolve()
    root = OUTPUT_DIR.resolve()
    if root not in p.parents or not p.is_file():
        raise HTTPException(status_code=404, detail=f"No output {date}/{name} was found.")
    return p


# ------------------------------------------------------------------ experiments
def experiment_index(groups: list[dict[str, Any]]) -> dict[str, dict[str, str]]:
    """{'date|name': {group_id, image_id, role}} for every experiment image that has a date.

    Images recorded without a date cannot be matched safely and are skipped (logged by the caller)."""
    out: dict[str, dict[str, str]] = {}
    for g in groups or []:
        gid = str((g or {}).get("group_id") or "")
        for im in (g or {}).get("images") or []:
            if not isinstance(im, dict) or not im.get("filename"):
                continue
            date = str(im.get("date") or "").strip()
            if not date:
                continue
            out[output_key(date, str(im["filename"]))] = {
                "group_id": gid,
                "image_id": str(im.get("image_id") or ""),
                "role": str(im.get("role") or ""),
            }
    return out


_ROLE_PREFIX = re.compile(r"^\s*(baseline|variant(?:\s*\d+)?|confirm(?:atory)?|control)\s*[:\-\u2014]\s*", re.I)
_SEED_WORDS = re.compile(r"[,;]?\s*\bseed\s*[A-Za-z0-9]+", re.I)
_CUT = re.compile(r"\s+[-\u2014\u2013]\s+|[,;:.]\s|[.,;:]$")


def value_label(img: dict[str, Any]) -> str:
    """Short name of the VALUE being tested for one experiment image, from its intent text.

    Example: 'Reference 1/2 wording - large natural...' -> 'Reference 1/2 wording';
    'Current four-deep breast clause, seed 611001. Reference ...' -> 'Current four-deep breast clause'."""
    intent = str((img or {}).get("intent") or "").strip()
    role = str((img or {}).get("role") or "variant")
    if not intent:
        return role.capitalize()
    text = _ROLE_PREFIX.sub("", intent, count=1)
    text = _SEED_WORDS.sub("", text).strip()
    m = _CUT.search(text)
    if m:
        text = text[: m.start()]
    text = text.strip(" .,:;-\u2014")
    if not text:
        return role.capitalize()
    if len(text) > 64:
        text = text[:61].rstrip() + "..."
    return text


def _seed_of(img: dict[str, Any]) -> str:
    ap = (img or {}).get("applied") or {}
    sd = ap.get("seed") if isinstance(ap, dict) else None
    return "" if sd is None else str(sd)


def build_grid(group: dict[str, Any], run_id: str = "") -> dict[str, Any]:
    """Rows = the tested value, columns = seeds, for ONE run of an experiment group.

    No image is ever dropped: if two images share a value AND a seed, the second gets its own row."""
    images = [i for i in (group.get("images") or []) if isinstance(i, dict)]
    runs: dict[str, list[dict[str, Any]]] = {}
    for im in images:
        runs.setdefault(str(im.get("run_id") or "").strip() or "legacy", []).append(im)

    def latest(rk: str) -> float:
        return max((float(i.get("recorded_at") or 0) for i in runs[rk]), default=0.0)

    run_keys = sorted(runs.keys(), key=lambda k: (k == "legacy", -latest(k)))
    chosen = run_id if run_id in runs else (run_keys[0] if run_keys else "")
    shown = runs.get(chosen, [])
    shown_sorted = sorted(shown, key=lambda i: float(i.get("recorded_at") or 0))

    seeds: list[str] = []
    for im in shown_sorted:
        sd = _seed_of(im)
        if sd not in seeds:
            seeds.append(sd)

    rows: list[dict[str, Any]] = []
    by_label: dict[str, dict[str, Any]] = {}
    for im in shown_sorted:
        label = value_label(im)
        sd = _seed_of(im)
        key = label
        n = 1
        while key in by_label and sd in by_label[key]["cells"]:
            n += 1
            key = f"{label} ({n})"
        if key not in by_label:
            row = {"label": key, "role": str(im.get("role") or "variant"), "cells": {}}
            by_label[key] = row
            rows.append(row)
        by_label[key]["cells"][sd] = im
        if str(im.get("role") or "") == "baseline":
            by_label[key]["role"] = "baseline"
    rows.sort(key=lambda r: 0 if r["role"] == "baseline" else 1)  # stable: baseline rows first

    def cell(im: dict[str, Any] | None) -> dict[str, Any] | None:
        if not im:
            return None
        return {
            "image_id": str(im.get("image_id") or ""),
            "filename": str(im.get("filename") or ""),
            "date": str(im.get("date") or ""),
            "role": str(im.get("role") or ""),
            "intent": str(im.get("intent") or ""),
            "seed": _seed_of(im),
        }

    out_rows = [{"label": r["label"], "role": r["role"], "cells": [cell(r["cells"].get(sd)) for sd in seeds]} for r in rows]
    missing = sum(1 for r in out_rows for c in r["cells"] if c is None)
    return {
        "group_id": str(group.get("group_id") or ""),
        "variable": str(group.get("variable") or ""),
        "run": chosen,
        "runs": [{"run_id": k, "count": len(runs[k]), "latest": latest(k)} for k in run_keys],
        "seeds": seeds,
        "rows": out_rows,
        "total": len(shown),
        "missing_cells": missing,
    }


# ------------------------------------------------------------------ collections
def _empty_store() -> dict[str, Any]:
    return {"version": 1, "collections": []}


class CollectionStore:
    """gallery_collections.json: {"collections":[{id,name,created,items:["date|name",...]}]}."""

    def __init__(self, path: Path | None = None):
        self._path = path

    @property
    def path(self) -> Path:
        return self._path or data_file(COLLECTIONS_FILE)

    def load(self) -> dict[str, Any]:
        p = self.path
        if not p.exists():
            return _empty_store()
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, dict) and isinstance(d.get("collections"), list):
                return d
            logger.warning("[Collections] %s did not look like a collections file; treating as empty (file left untouched).", p)
        except Exception as exc:
            logger.warning("[Collections] Could not read %s (%s); treating as empty (file left untouched).", p, exc)
        return _empty_store()

    def _save(self, d: dict[str, Any]) -> None:
        p = self.path
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)

    def list(self) -> list[dict[str, Any]]:
        with _lock:
            return self.load()["collections"]

    def create(self, name: str) -> dict[str, Any]:
        name = (name or "").strip()[:60]
        if not name:
            raise ValueError("A collection needs a name.")
        with _lock:
            d = self.load()
            if any(c.get("name", "").lower() == name.lower() for c in d["collections"]):
                raise ValueError(f"A collection called '{name}' already exists.")
            c = {"id": uuid.uuid4().hex[:10], "name": name, "created": int(time.time()), "items": []}
            d["collections"].append(c)
            self._save(d)
        logger.info("[Collections] Created collection '%s' (id %s).", name, c["id"])
        return c

    def _find(self, d: dict[str, Any], cid: str) -> dict[str, Any]:
        for c in d["collections"]:
            if c.get("id") == cid:
                return c
        raise KeyError(cid)

    def rename(self, cid: str, name: str) -> dict[str, Any]:
        name = (name or "").strip()[:60]
        if not name:
            raise ValueError("A collection needs a name.")
        with _lock:
            d = self.load()
            c = self._find(d, cid)
            if any(o is not c and o.get("name", "").lower() == name.lower() for o in d["collections"]):
                raise ValueError(f"A collection called '{name}' already exists.")
            old = c["name"]
            c["name"] = name
            self._save(d)
        logger.info("[Collections] Renamed collection '%s' to '%s'.", old, name)
        return c

    def delete(self, cid: str) -> None:
        with _lock:
            d = self.load()
            c = self._find(d, cid)
            d["collections"] = [x for x in d["collections"] if x is not c]
            self._save(d)
        logger.info("[Collections] Deleted collection '%s' (%d image reference(s) forgotten; no image file was touched).", c.get("name"), len(c.get("items", [])))

    def change_items(self, cid: str, add: list[str], remove: list[str]) -> dict[str, Any]:
        with _lock:
            d = self.load()
            c = self._find(d, cid)
            items: list[str] = list(c.get("items") or [])
            have = set(items)
            added = 0
            for k in add or []:
                if k and "|" in k and k not in have:
                    items.append(k)
                    have.add(k)
                    added += 1
            rem = set(remove or [])
            removed = len([k for k in items if k in rem])
            items = [k for k in items if k not in rem]
            c["items"] = items
            self._save(d)
        logger.info("[Collections] '%s': added %d, removed %d image(s); now %d.", c.get("name"), added, removed, len(items))
        return c

    def forget_images(self, keys: list[str]) -> int:
        """Remove deleted images from every collection."""
        gone = set(keys)
        n = 0
        with _lock:
            d = self.load()
            for c in d["collections"]:
                before = len(c.get("items") or [])
                c["items"] = [k for k in (c.get("items") or []) if k not in gone]
                n += before - len(c["items"])
            if n:
                self._save(d)
        return n


STORE = CollectionStore()


# ------------------------------------------------------------------ viewer usage
# (item id, regex over the [UI] click text). Old-look labels and new-look labels both count.
VIEWER_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("details", re.compile(r'Clicked "(Hide )?[Dd]etails"')),
    ("rate", re.compile(r'Clicked "(\u2605 Rate|Hide rate|Rate)"')),
    ("animate", re.compile(r'Clicked "[^"]*Animate')),
    ("save_ref", re.compile(r'Clicked "[^"]*Save (as )?reference')),
    ("ask_ai", re.compile(r'Clicked "[^"]*(Ask AI|Ask about this image)')),
    ("vision", re.compile(r'Clicked "[^"]*(Analy[sz]e with (AI )?[Vv]ision|AI Vision)')),
    ("open_exp", re.compile(r'Clicked "[^"]*Open Experiment')),
    ("copy_prompt", re.compile(r'Clicked "Copy prompt"')),
    ("copy_all", re.compile(r'Clicked "Copy all"')),
    ("rotate", re.compile(r'Clicked "(\u27f3|Rotate)')),
    ("strip", re.compile(r'Clicked "(Hide|Show) strip"')),
    ("fullscreen", re.compile(r'Clicked "\u26f6"')),
    ("show_folder", re.compile(r'Clicked "Show in folder"')),
    ("set_bg", re.compile(r'Clicked "Set as background"')),
    ("more_like_this", re.compile(r'Clicked "More like this"')),
    ("save_recipe", re.compile(r'Clicked "Save as a recipe"')),
    ("save_copy", re.compile(r'Clicked "Save a copy')),
    ("compare_next", re.compile(r'Clicked "Compare with next"')),
]

# Fallback order when there is no usage data yet (most generally useful first).
DEFAULT_MORE_ORDER = [
    "copy_prompt", "ask_ai", "animate", "save_ref", "show_folder", "more_like_this", "vision",
    "set_bg", "rate", "save_recipe", "save_copy", "compare_next", "open_exp", "copy_all", "rotate",
    "strip", "fullscreen",
]


def viewer_usage_from_lines(lines: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for line in lines:
        if "[UI]" not in line:
            continue
        for iid, rx in VIEWER_PATTERNS:
            if rx.search(line):
                counts[iid] = counts.get(iid, 0) + 1
                break
    return counts


def rank_viewer_items(counts: dict[str, int], ids: list[str] | None = None) -> list[str]:
    """Order item ids by use (most used first); ties and unused items keep the default order."""
    base = list(ids or DEFAULT_MORE_ORDER)
    pos = {k: i for i, k in enumerate(base)}
    return sorted(base, key=lambda k: (-int(counts.get(k, 0) or 0), pos[k]))


_usage_cache: dict[str, Any] = {"at": 0.0, "counts": {}, "files": []}


def read_viewer_usage(folder: Path | None = None, max_age: float = 300.0) -> dict[str, Any]:
    now = time.time()
    if folder is None and now - float(_usage_cache["at"]) < max_age and _usage_cache["files"]:
        return {"counts": dict(_usage_cache["counts"]), "files": list(_usage_cache["files"])}
    folder = folder or data_dir()
    counts: dict[str, int] = {}
    used: list[str] = []
    try:
        files = sorted(folder.glob("dashboard.log*"))
    except OSError:
        files = []
    for f in files:
        try:
            if f.stat().st_size > 400 * 1024 * 1024:
                continue
            with f.open("r", encoding="utf-8", errors="replace") as fh:
                part = viewer_usage_from_lines([ln for ln in fh if "[UI]" in ln])
            if part:
                used.append(f.name)
            for k, v in part.items():
                counts[k] = counts.get(k, 0) + v
        except OSError as exc:
            logger.warning("[AH Gallery] Could not read %s for viewer usage: %s", f, exc)
    if folder == data_dir():
        _usage_cache.update({"at": now, "counts": counts, "files": used})
    logger.info("[AH Gallery] Viewer usage counted from %d log file(s): %s", len(used), counts)
    return {"counts": counts, "files": used}


# ------------------------------------------------------------------ request models
class Ref(BaseModel):
    date: str = Field(description="Day folder, e.g. 2026-12-17")
    name: str = Field(description="File name")


class RefList(BaseModel):
    items: list[Ref] = []


class ExportRequest(BaseModel):
    items: list[Ref] = []
    mode: str = "folder"  # "folder" or "zip"


class CollectionName(BaseModel):
    name: str


class CollectionItems(BaseModel):
    add: list[str] = []
    remove: list[str] = []


# ------------------------------------------------------------------ routes
@router.get("/api/ah/experiment-index")
async def ah_experiment_index() -> dict[str, Any]:
    from backend.experiments import list_groups
    groups = list_groups()
    idx = experiment_index(groups)
    undated = sum(1 for g in groups for im in (g.get("images") or []) if isinstance(im, dict) and im.get("filename") and not im.get("date"))
    if undated:
        logger.warning("[AH Gallery] %d experiment image(s) have no date recorded and cannot be matched to a gallery image.", undated)
    return {"ok": True, "keys": idx}


@router.get("/api/ah/experiment-grid")
async def ah_experiment_grid(group_id: str, run: str = "") -> dict[str, Any]:
    from backend.experiments import get_group
    group = get_group(group_id)
    if group is None:
        raise HTTPException(status_code=404, detail=f"No experiment group '{group_id}' exists.")
    grid = build_grid(group, run)
    logger.info("[AH Pages] Experiment grid for '%s' run %s: %d image(s), %d row(s) x %d seed(s), %d empty cell(s).",
                group_id, grid["run"], grid["total"], len(grid["rows"]), len(grid["seeds"]), grid["missing_cells"])
    return {"ok": True, "grid": grid}


@router.get("/api/ah/viewer-usage")
async def ah_viewer_usage() -> dict[str, Any]:
    import asyncio
    res = await asyncio.to_thread(read_viewer_usage)
    return {"ok": True, **res, "order": rank_viewer_items(res["counts"])}


@router.get("/api/ah/collections")
async def ah_collections_list() -> dict[str, Any]:
    return {"ok": True, "collections": STORE.list()}


@router.post("/api/ah/collections")
async def ah_collections_create(req: CollectionName) -> dict[str, Any]:
    try:
        return {"ok": True, "collection": STORE.create(req.name)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/api/ah/collections/{cid}/rename")
async def ah_collections_rename(cid: str, req: CollectionName) -> dict[str, Any]:
    try:
        return {"ok": True, "collection": STORE.rename(cid, req.name)}
    except KeyError:
        raise HTTPException(status_code=404, detail="That collection no longer exists.")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/api/ah/collections/{cid}")
async def ah_collections_delete(cid: str) -> dict[str, Any]:
    try:
        STORE.delete(cid)
    except KeyError:
        raise HTTPException(status_code=404, detail="That collection no longer exists.")
    return {"ok": True}


@router.post("/api/ah/collections/{cid}/items")
async def ah_collections_items(cid: str, req: CollectionItems) -> dict[str, Any]:
    try:
        return {"ok": True, "collection": STORE.change_items(cid, req.add, req.remove)}
    except KeyError:
        raise HTTPException(status_code=404, detail="That collection no longer exists.")


@router.post("/api/ah/outputs/delete")
async def ah_outputs_delete(req: Ref) -> dict[str, Any]:
    """Delete ONE output by date + name (the old /api/outputs DELETE finds files by name only)."""
    path = resolve_output(req.date, req.name)
    try:
        path.unlink()
    except OSError as exc:
        logger.warning("[AH Gallery] Could not delete %s/%s: %s", req.date, req.name, exc)
        raise HTTPException(status_code=500, detail=f"Could not delete the file: {exc}")
    from backend.generation_facts import delete_output
    delete_output(path)  # title + recipe sidecars and the facts entry
    try:
        from backend.image_metadata import forget_cached
        forget_cached(path)
    except Exception:
        pass
    try:
        import backend.main as _m
        if _m._OUTPUT_INDEX.get(req.name) == path:
            _m._OUTPUT_INDEX.pop(req.name, None)
    except Exception:
        pass
    # Only clear the favourite star when no other day still holds a file with this name.
    still_there = any(p.is_file() for p in OUTPUT_DIR.glob(f"*/{req.name}"))
    if not still_there:
        try:
            from backend.gallery_favorites import remove_favorite
            remove_favorite(req.name)
        except Exception as exc:
            logger.warning("[AH Gallery] Could not clean '%s' from favorites: %s", req.name, exc)
    forgot = STORE.forget_images([output_key(req.date, req.name)])
    logger.info("[AH Gallery] Deleted %s/%s (favourite star %s; removed from %d collection slot(s)).",
                req.date, req.name, "kept because another day has the same name" if still_there else "cleared", forgot)
    return {"ok": True, "deleted": req.name, "date": req.date}


@router.post("/api/ah/outputs/open-folder")
async def ah_outputs_open_folder(req: Ref) -> dict[str, Any]:
    path = resolve_output(req.date, req.name)
    try:
        import subprocess
        subprocess.Popen(f'explorer /select,"{path}"')
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Could not open the folder: {exc}")
    logger.info("[AH Gallery] Opened Explorer at %s.", path)
    return {"ok": True, "path": str(path)}


def _unique_names(paths: list[Path]) -> list[tuple[Path, str]]:
    used: set[str] = set()
    out: list[tuple[Path, str]] = []
    for p in paths:
        nm = p.name
        if nm in used:
            nm = f"{p.parent.name}_{p.name}"
        used.add(nm)
        out.append((p, nm))
    return out


@router.post("/api/ah/outputs/export")
async def ah_outputs_export(req: ExportRequest) -> dict[str, Any]:
    """Copy the chosen outputs to a new folder under Public Downloads\\ComfyUI Selected (or save a .zip there) and open Explorer."""
    paths = [resolve_output(r.date, r.name) for r in req.items]
    if not paths:
        raise HTTPException(status_code=400, detail="Nothing selected.")
    named = _unique_names(paths)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    dest_root = Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "Downloads" / "ComfyUI Selected"
    dest_root.mkdir(parents=True, exist_ok=True)
    import subprocess
    if (req.mode or "").lower() == "zip":
        zpath = dest_root / f"ComfyUI_selection_{stamp}.zip"
        with zipfile.ZipFile(zpath, "w", zipfile.ZIP_STORED) as z:
            for p, nm in named:
                z.write(p, nm)
        try:
            subprocess.Popen(f'explorer /select,"{zpath}"')
        except Exception as exc:
            logger.warning("[AH Gallery] Zip saved but could not open Explorer: %s", exc)
        logger.info("[AH Gallery] Saved a zip of %d image(s) to %s (%d bytes).", len(named), zpath, zpath.stat().st_size)
        return {"ok": True, "path": str(zpath), "count": len(named), "mode": "zip"}
    dest = dest_root / stamp
    dest.mkdir(parents=True, exist_ok=True)
    for p, nm in named:
        shutil.copy2(p, dest / nm)
    try:
        subprocess.Popen(f'explorer "{dest}"')
    except Exception as exc:
        logger.warning("[AH Gallery] Copied but could not open Explorer: %s", exc)
    logger.info("[AH Gallery] Copied %d image(s) to %s.", len(named), dest)
    return {"ok": True, "path": str(dest), "count": len(named), "mode": "folder"}


@router.post("/api/ah/outputs/to-reference")
async def ah_outputs_to_reference(req: Ref) -> dict[str, Any]:
    """Copy ONE output (by date + name) into the reference store; returns the stored file name.

    Used by attach-to-chat, animate and add-to-training-set from the gallery, so the right day's
    file is copied even when two days share a file name."""
    import asyncio
    from backend.reference_images import save_reference_image
    path = resolve_output(req.date, req.name)
    raw = await asyncio.to_thread(path.read_bytes)
    stored = await asyncio.to_thread(save_reference_image, raw, path.name)
    if not stored:
        raise HTTPException(status_code=400, detail="That output is not an image, so it cannot be used as a reference.")
    logger.info("[AH Gallery] Copied %s/%s into the reference store as '%s'.", req.date, req.name, stored)
    return {"ok": True, "filename": stored}

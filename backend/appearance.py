"""Appearance settings for the "After Hours" look (background, theme, accent, app icon).

Everything lives in the ONE live data folder next to the exe (see data_paths.py):
- appearance.json         the settings (app part, pane part, sync switch, app icon)
- backgrounds/            the user's saved background pictures

The router is included in main.py with one line. All log lines start with
[Appearance] and are written in plain English.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from backend.data_paths import data_dir, data_file

logger = logging.getLogger("Appearance")

router = APIRouter()

MAX_UPLOAD_BYTES = 40 * 1024 * 1024
SETTINGS_FILE = "appearance.json"
BACKGROUND_FOLDER = "backgrounds"
_lock = threading.Lock()

# The app part and the pane (Antigravity) part share the same shape. The pane part is
# stored now and used later.
_DEFAULT_PART: Dict[str, Any] = {
    "bg": {"kind": "preset", "preset": 0, "file": ""},
    "theme": "auto",
    "accent": "auto",
    "slideshow": {"on": False, "seconds": 20},
    "hide_preset": None,
}
DEFAULT_SETTINGS: Dict[str, Any] = {
    "version": 1,
    "blur": 24,            # Panel blur in px (0 = none); the page sets --blur from it
    "tint_app_icon": True, # window/taskbar/tray icon follows the accent (see app_icon.py)
    "albums": [],          # background albums (see the /api/appearance/albums routes)
    "app": _DEFAULT_PART,
    "pane": _DEFAULT_PART,
    "sync": True,
    "app_icon": "silk",
    "hide_images": False,
}


def _clone(value: Any) -> Any:
    return json.loads(json.dumps(value))


def _backgrounds_dir() -> Path:
    folder = data_dir() / BACKGROUND_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _icons_dir() -> Path:
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        return base / "assets" / "app_icons"
    return Path(__file__).resolve().parent.parent / "assets" / "app_icons"


def _merge(base: Dict[str, Any], patch: Dict[str, Any]) -> Dict[str, Any]:
    """Deep-merge dicts; anything that is not a dict replaces the old value."""
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value
    return base


def _clean_hide_preset(value: Any) -> int | None:
    """Return a non-negative integer preset index, or None for the automatic default."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float):
        v = int(round(value))
        return v if v >= 0 and v == value else None
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def load_settings() -> Dict[str, Any]:
    settings = _clone(DEFAULT_SETTINGS)
    path = data_file(SETTINGS_FILE)
    if path.exists():
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                _merge(settings, saved)
        except Exception as exc:
            logger.warning("[Appearance] Could not read %s (%s); using the default look.", path, exc)
    for part_key in ("app", "pane"):
        part_dict = settings.get(part_key)
        if isinstance(part_dict, dict):
            part_dict["hide_preset"] = _clean_hide_preset(part_dict.get("hide_preset"))
    return settings


def _save_settings(settings: Dict[str, Any]) -> None:
    path = data_file(SETTINGS_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    tmp.replace(path)


def _list_backgrounds() -> List[str]:
    folder = _backgrounds_dir()
    files = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".webp", ".gif")]
    files.sort(key=lambda p: p.stat().st_mtime)
    return [p.name for p in files]


def _sniff_extension(data: bytes) -> str:
    """The real picture type from the first bytes (never trust the file name)."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    return ""


def _safe_name(name: str) -> str:
    if not name or name != Path(name).name or ".." in name or "/" in name or "\\" in name:
        raise HTTPException(status_code=400, detail="Invalid background name.")
    return name


@router.get("/api/appearance")
async def get_appearance() -> JSONResponse:
    settings = load_settings()
    backgrounds = _list_backgrounds()
    return JSONResponse({"settings": settings, "backgrounds": backgrounds})


@router.post("/api/appearance")
async def save_appearance(request: Request) -> JSONResponse:
    try:
        patch = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Body must be JSON.")
    if not isinstance(patch, dict):
        raise HTTPException(status_code=400, detail="Body must be a JSON object.")
    patch.pop("version", None)
    patch.pop("albums", None)   # albums change only through their own routes
    if "blur" in patch:
        try:
            patch["blur"] = max(0, min(60, int(round(float(patch["blur"])))))
        except (TypeError, ValueError):
            patch.pop("blur")
    if "hide_images" in patch:
        patch["hide_images"] = bool(patch["hide_images"])
    for part_key in ("app", "pane"):
        part_patch = patch.get(part_key)
        if isinstance(part_patch, dict) and "hide_preset" in part_patch:
            raw_hp = part_patch["hide_preset"]
            if raw_hp is None:
                part_patch["hide_preset"] = None
            else:
                cleaned_hp = _clean_hide_preset(raw_hp)
                if cleaned_hp is None:
                    part_patch.pop("hide_preset")
                else:
                    part_patch["hide_preset"] = cleaned_hp
    if len(json.dumps(patch)) > 20000:
        raise HTTPException(status_code=413, detail="Settings are too large.")
    with _lock:
        settings = load_settings()
        _merge(settings, patch)
        _save_settings(settings)
    logger.info("[Appearance] Saved appearance settings (changed: %s).", ", ".join(sorted(patch.keys())) or "nothing")
    return JSONResponse({"settings": settings, "backgrounds": _list_backgrounds()})


@router.post("/api/appearance/background")
async def upload_background(request: Request, name: str = "background") -> JSONResponse:
    """Save one background picture. The body is the raw picture bytes (no form needed)."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="That picture is larger than 40 MB.")
    data = await request.body()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="That picture is larger than 40 MB.")
    if not data:
        raise HTTPException(status_code=400, detail="The upload was empty.")
    ext = _sniff_extension(data)
    if not ext:
        logger.warning("[Appearance] Rejected an upload named '%s': it is not a PNG, JPEG, WEBP or GIF picture.", name)
        raise HTTPException(status_code=400, detail="Only PNG, JPEG, WEBP or GIF pictures can be backgrounds.")
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(name).stem)[:40].strip("_") or "background"
    final = f"{stem}_{int(time.time() * 1000)}{ext}"
    (_backgrounds_dir() / final).write_bytes(data)
    logger.info("[Appearance] Saved a new background '%s' (%d KB).", final, len(data) // 1024)
    return JSONResponse({"name": final, "backgrounds": _list_backgrounds()})


@router.get("/api/appearance/background/{name}")
async def get_background(name: str) -> FileResponse:
    name = _safe_name(name)
    path = _backgrounds_dir() / name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="No such background.")
    # File names carry a timestamp, so a name never changes its picture: cache for a week.
    return FileResponse(path, headers={"Cache-Control": "public, max-age=604800, immutable"})


@router.delete("/api/appearance/background/{name}")
async def delete_background(name: str) -> JSONResponse:
    name = _safe_name(name)
    path = _backgrounds_dir() / name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="No such background.")
    path.unlink()
    logger.info("[Appearance] Deleted the background '%s'.", name)
    return JSONResponse({"backgrounds": _list_backgrounds()})


# ------------------------------------------------------------------ background albums
# One album = ONE background option that cycles through its pictures at its own interval.
# Pictures are either gallery items ({kind:"gallery", date, name}: read from the outputs
# folder when needed) or uploaded files ({kind:"file", file}: copied to backgrounds/albums/).

ALBUM_FOLDER = "albums"
ALBUM_MIN_SECONDS, ALBUM_MAX_SECONDS = 10, 1800
_IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp", ".gif")


def _outputs_dir() -> Path:
    from backend.config import OUTPUT_DIR
    return Path(OUTPUT_DIR)


def _albums_dir() -> Path:
    folder = _backgrounds_dir() / ALBUM_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _album_summary(album: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": album["id"], "name": album["name"], "count": len(album.get("images", [])), "seconds": album.get("seconds", 60)}


def _clean_seconds(value: Any, default: int = 60) -> int:
    try:
        return max(ALBUM_MIN_SECONDS, min(ALBUM_MAX_SECONDS, int(round(float(value)))))
    except (TypeError, ValueError):
        return default


def _clean_gallery_image(item: Any) -> Dict[str, Any] | None:
    if not isinstance(item, dict):
        return None
    date, name = str(item.get("date") or ""), str(item.get("name") or "")
    for part in (date, name):
        if not part or "/" in part or "\\" in part or part in (".", ".."):
            return None
    if Path(name).suffix.lower() not in _IMAGE_EXT:
        return None
    return {"kind": "gallery", "date": date, "name": name}


FAVORITES_ALBUM_ID = "favorites"


def _favorites_album() -> Dict[str, Any]:
    """The permanent virtual album of the user's starred gallery pictures (re-read every call,
    so starring or unstarring changes it at once). Pictures whose file is gone are left out."""
    from backend import gallery_favorites
    index: Dict[str, Any] = {}
    try:
        from backend import main as _main
        index = getattr(_main, "_OUTPUT_INDEX", {}) or {}
    except Exception:
        index = {}
    out_dir = _outputs_dir()
    images: List[Dict[str, Any]] = []
    missing = 0
    for fav in gallery_favorites.load():
        name = str(fav)
        if Path(name).suffix.lower() not in _IMAGE_EXT or "/" in name or "\\" in name:
            continue
        path = index.get(name)
        if path is None or not Path(path).is_file():
            try:
                path = next((p for p in out_dir.rglob(name) if p.is_file()), None)
            except Exception:
                path = None
        if path is None:
            missing += 1
            continue
        images.append({"kind": "gallery", "date": Path(path).parent.name, "name": name})
    if missing:
        logger.info("[Appearance] Favorites album: %d starred picture(s) have no file on disk and were skipped.", missing)
    return {"id": FAVORITES_ALBUM_ID, "name": "Favorites", "seconds": _clean_seconds(load_settings().get("favorites_seconds"), 60),
            "images": images, "builtin": True}


def _find_album(settings: Dict[str, Any], album_id: str) -> Dict[str, Any]:
    if album_id == FAVORITES_ALBUM_ID:
        return _favorites_album()
    for album in settings.get("albums", []):
        if album.get("id") == album_id:
            return album
    raise HTTPException(status_code=404, detail="No such album.")


def _album_image_path(image: Dict[str, Any]) -> Path | None:
    if image.get("kind") == "gallery":
        path = _outputs_dir() / str(image.get("date")) / str(image.get("name"))
    else:
        path = _albums_dir() / _safe_name(str(image.get("file") or ""))
    return path if path.is_file() else None


@router.get("/api/appearance/albums")
async def list_albums() -> JSONResponse:
    # Checking every starred picture on disk took 1.7 s at app start (2027-01-01); a thread keeps
    # the server answering meanwhile.
    albums = await asyncio.to_thread(lambda: [_favorites_album()] + list(load_settings().get("albums", [])))
    return JSONResponse({"albums": [dict(_album_summary(a), images=a.get("images", []), builtin=bool(a.get("builtin"))) for a in albums]})


@router.post("/api/appearance/albums")
async def create_album(request: Request) -> JSONResponse:
    """Body {name, images:[{date,name}], seconds?}. Returns {ok, album:{id,name,count,seconds}}."""
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Body must be JSON.")
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Body must be a JSON object.")
    name = re.sub(r"\s+", " ", str(body.get("name") or "")).strip()[:60]
    if not name:
        raise HTTPException(status_code=400, detail="Give the album a name.")
    images = []
    for item in (body.get("images") or [])[:500]:
        clean = _clean_gallery_image(item)
        if clean and clean not in images:
            images.append(clean)
    album = {"id": "alb_" + str(int(time.time() * 1000)), "name": name, "seconds": _clean_seconds(body.get("seconds"), 60), "images": images}
    with _lock:
        settings = load_settings()
        settings.setdefault("albums", []).append(album)
        _save_settings(settings)
    logger.info("[Appearance] Created the background album '%s' (%s) with %d picture(s), changes every %d s.", name, album["id"], len(images), album["seconds"])
    return JSONResponse({"ok": True, "album": _album_summary(album)})


@router.post("/api/appearance/albums/{album_id}/upload")
async def upload_to_album(album_id: str, request: Request, name: str = "picture") -> JSONResponse:
    if album_id == FAVORITES_ALBUM_ID:
        raise HTTPException(status_code=400, detail="The Favorites album fills itself from your starred pictures. Star a picture in the gallery to add it.")
    data = await request.body()
    if not data or len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=400, detail="The upload was empty or larger than 40 MB.")
    ext = _sniff_extension(data)
    if not ext:
        raise HTTPException(status_code=400, detail="Only PNG, JPEG, WEBP or GIF pictures can go in an album.")
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(name).stem)[:40].strip("_") or "picture"
    final = f"{stem}_{int(time.time() * 1000)}{ext}"
    (_albums_dir() / final).write_bytes(data)
    with _lock:
        settings = load_settings()
        album = _find_album(settings, album_id)
        album.setdefault("images", []).append({"kind": "file", "file": final})
        _save_settings(settings)
    logger.info("[Appearance] Added the uploaded picture '%s' (%d KB) to the album '%s'.", final, len(data) // 1024, album["name"])
    return JSONResponse({"ok": True, "album": _album_summary(album)})


@router.patch("/api/appearance/albums/{album_id}")
async def patch_album(album_id: str, request: Request) -> JSONResponse:
    """Body any of {name, seconds, remove:[index,...], add:[{date,name}]}."""
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Body must be JSON.")
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Body must be a JSON object.")
    if album_id == FAVORITES_ALBUM_ID:
        if set(body.keys()) - {"seconds"}:
            raise HTTPException(status_code=400, detail="The Favorites album cannot be renamed or edited. It always shows your starred pictures. Only its timing can change.")
        with _lock:
            settings = load_settings()
            settings["favorites_seconds"] = _clean_seconds(body.get("seconds"), 60)
            _save_settings(settings)
        fav = _favorites_album()
        return JSONResponse({"ok": True, "album": dict(_album_summary(fav), images=fav["images"])})
    with _lock:
        settings = load_settings()
        album = _find_album(settings, album_id)
        changed = []
        if "name" in body:
            nm = re.sub(r"\s+", " ", str(body.get("name") or "")).strip()[:60]
            if nm:
                album["name"] = nm; changed.append("name")
        if "seconds" in body:
            album["seconds"] = _clean_seconds(body.get("seconds"), album.get("seconds", 60)); changed.append("seconds=%d" % album["seconds"])
        if isinstance(body.get("remove"), list):
            drop = {int(i) for i in body["remove"] if str(i).lstrip("-").isdigit()}
            keep = []
            for idx, img in enumerate(album.get("images", [])):
                if idx in drop:
                    if img.get("kind") == "file":
                        try:
                            (_albums_dir() / _safe_name(str(img.get("file")))).unlink(missing_ok=True)
                        except Exception:
                            pass
                else:
                    keep.append(img)
            album["images"] = keep; changed.append("removed %d" % len(drop))
        if isinstance(body.get("add"), list):
            for item in body["add"][:500]:
                clean = _clean_gallery_image(item)
                if clean and clean not in album.get("images", []):
                    album.setdefault("images", []).append(clean)
            changed.append("added pictures")
        _save_settings(settings)
    logger.info("[Appearance] Updated the album '%s' (%s): %s.", album["name"], album_id, ", ".join(changed) or "nothing")
    return JSONResponse({"ok": True, "album": dict(_album_summary(album), images=album.get("images", []))})


@router.delete("/api/appearance/albums/{album_id}")
async def delete_album(album_id: str) -> JSONResponse:
    if album_id == FAVORITES_ALBUM_ID:
        raise HTTPException(status_code=400, detail="The Favorites album is permanent and cannot be deleted.")
    with _lock:
        settings = load_settings()
        album = _find_album(settings, album_id)
        for img in album.get("images", []):
            if img.get("kind") == "file":
                try:
                    (_albums_dir() / _safe_name(str(img.get("file")))).unlink(missing_ok=True)
                except Exception:
                    pass
        settings["albums"] = [a for a in settings.get("albums", []) if a.get("id") != album_id]
        _save_settings(settings)
    logger.info("[Appearance] Deleted the background album '%s' (%s).", album["name"], album_id)
    return JSONResponse({"ok": True, "albums": [_album_summary(a) for a in settings["albums"]]})


@router.get("/api/appearance/albums/{album_id}/image/{index}")
async def album_image(album_id: str, index: int, w: int = 0) -> FileResponse:
    """Picture number `index` of an album (a missing gallery picture is skipped by the page)."""
    album = _find_album(load_settings(), album_id)
    images = album.get("images", [])
    if index < 0 or index >= len(images):
        raise HTTPException(status_code=404, detail="No such picture in this album.")
    path = _album_image_path(images[index])
    if path is None:
        raise HTTPException(status_code=404, detail="That picture is no longer available.")
    return FileResponse(path, headers={"Cache-Control": "no-cache"})


@router.get("/api/appearance/app-icon.png")
async def get_app_icon(accent: str = "") -> FileResponse:
    """The app icon the user chose (default: silk), for the top bar. With ?accent=#RRGGBB the
    picture is recoloured to that accent (the in-app logo always follows the accent)."""
    icon = str(load_settings().get("app_icon") or "silk")
    icon = re.sub(r"[^a-z0-9_]", "", icon.lower()) or "silk"
    folder = _icons_dir()
    path = folder / f"{icon}.png"
    if accent and path.is_file():
        try:
            from backend.app_icon import clean_hex, tinted_files
            hexv = clean_hex(accent)
            if hexv:
                _ico, png = tinted_files(icon, hexv)
                return FileResponse(png, headers={"Cache-Control": "public, max-age=86400"})
        except Exception as exc:
            logger.warning("[AppIcon] Could not tint the in-app logo for accent %s (%s); sending the plain icon.", accent, exc)
    if not path.is_file():
        logger.warning("[Appearance] App icon '%s' not found in %s; using silk.", icon, folder)
        path = folder / "silk.png"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="App icon files are missing.")
    return FileResponse(path, headers={"Cache-Control": "no-cache"})

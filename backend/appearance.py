"""Appearance settings for the "After Hours" look (background, theme, accent, app icon).

Everything lives in the ONE live data folder next to the exe (see data_paths.py):
- appearance.json         the settings (app part, pane part, sync switch, app icon)
- backgrounds/            the user's saved background pictures

The router is included in main.py with one line. All log lines start with
[Appearance] and are written in plain English.
"""
from __future__ import annotations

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
}
DEFAULT_SETTINGS: Dict[str, Any] = {
    "version": 1,
    "app": _DEFAULT_PART,
    "pane": _DEFAULT_PART,
    "sync": True,
    "app_icon": "silk",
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


@router.get("/api/appearance/app-icon.png")
async def get_app_icon() -> FileResponse:
    """The app icon the user chose (default: silk), for the top bar."""
    icon = str(load_settings().get("app_icon") or "silk")
    icon = re.sub(r"[^a-z0-9_]", "", icon.lower()) or "silk"
    folder = _icons_dir()
    path = folder / f"{icon}.png"
    if not path.is_file():
        logger.warning("[Appearance] App icon '%s' not found in %s; using silk.", icon, folder)
        path = folder / "silk.png"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="App icon files are missing.")
    return FileResponse(path, headers={"Cache-Control": "no-cache"})

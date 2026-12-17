"""App icon picker + tray-mode settings (router + pure helpers).

The user picks one of 15 icons; the choice is saved under the key "app_icon" in
appearance.json (live data folder). Tray mode is saved under "tray_mode". Only
OUR keys are ever touched: appearance.json may also hold other keys (written by
backend/appearance.py), so every write is read-modify-write and atomic.

The backend runs inside the desktop process, so desktop_app.py registers an
"applier" (set_icon_applier) that updates the window, shortcuts and icon cache,
and a tray-mode hook (set_tray_hook). From source without the desktop shell the
POST still saves and reports "applies at next launch".
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import threading
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from backend.data_paths import data_file

logger = logging.getLogger("AppIcon")
router = APIRouter()

DEFAULT_ICON = "silk"
APPEARANCE_FILE = "appearance.json"
_lock = threading.Lock()
_icon_applier: Callable[[str], dict] | None = None
_tray_hook: Callable[[bool], dict] | None = None


def set_icon_applier(fn: Callable[[str], dict] | None) -> None:
    """Desktop shell registers the function that applies an icon everywhere."""
    global _icon_applier
    _icon_applier = fn
    logger.info("[AppIcon] Desktop applier %s.", "registered" if fn else "cleared")


def set_tray_hook(fn: Callable[[bool], dict] | None) -> None:
    """Desktop shell registers the function that reacts to the tray-mode switch."""
    global _tray_hook
    _tray_hook = fn
    logger.info("[AppIcon] Tray hook %s.", "registered" if fn else "cleared")


def icons_dir() -> Path:
    """Folder holding the 15 icons (bundled via --add-data when frozen)."""
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        return base / "assets" / "app_icons"
    return Path(__file__).resolve().parent.parent / "assets" / "app_icons"


def load_icons(folder: Path | None = None) -> list[dict]:
    """The icons.json list [{id,name,blurb}]; [] when missing/corrupt."""
    path = (folder or icons_dir()) / "icons.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return [d for d in data if isinstance(d, dict) and d.get("id")]
    except Exception as exc:
        logger.warning("[AppIcon] Could not read %s: %s", path, exc)
        return []


def valid_icon_id(icon_id: str, folder: Path | None = None) -> bool:
    return any(i["id"] == icon_id for i in load_icons(folder))


def read_appearance(path: Path | None = None) -> dict:
    """appearance.json as a dict; {} when missing or unreadable."""
    p = path or data_file(APPEARANCE_FILE)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception as exc:
        logger.warning("[AppIcon] appearance.json unreadable (%s) - treating as empty.", exc)
        return {}


def update_appearance_key(key: str, value: Any, path: Path | None = None) -> dict:
    """Read-modify-write ONLY `key`, keeping every other key, atomically."""
    p = path or data_file(APPEARANCE_FILE)
    with _lock:
        data = read_appearance(p)
        data[key] = value
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)
    return data


def current_icon_id(path: Path | None = None) -> str:
    val = read_appearance(path).get("app_icon")
    return val if isinstance(val, str) and val else DEFAULT_ICON


def tray_mode_enabled(path: Path | None = None) -> bool:
    return read_appearance(path).get("tray_mode") is True


def icon_ico_path(icon_id: str) -> Path:
    return icons_dir() / f"{icon_id}.ico"


# ------------------------------------------------------------------ pure helpers (tested offline)

def shortcut_targets_exe(target: str, exe_path: str) -> bool:
    """True when a shortcut's TargetPath is OUR exe (case/slash-insensitive)."""
    if not target or not exe_path:
        return False
    norm = lambda s: os.path.normcase(os.path.normpath(str(s).strip().strip('"')))
    return norm(target) == norm(exe_path)


def shortcut_needs_icon_update(current_icon_location: str, ico_path: str) -> bool:
    """True when a shortcut's IconLocation ("path,index") is not already our .ico."""
    cur = (current_icon_location or "").rsplit(",", 1)[0].strip().strip('"')
    if not cur:
        return True
    norm = lambda x: os.path.normcase(os.path.normpath(x))
    return norm(cur) != norm(ico_path)


def tray_status_text(state: dict | None) -> tuple[str, bool]:
    """(text, pod_is_billing) for the tray tooltip/menu from /api/pod/status."""
    if not isinstance(state, dict):
        return "Comfy not reachable", False
    status = str(state.get("status") or "offline")
    if status == "offline":
        return "No pod \u00b7 nothing billing", False
    try:
        cost = float(state.get("estimated_cost") or 0.0)
    except (TypeError, ValueError):
        cost = 0.0
    if status == "running":
        return f"Pod running \u00b7 ${cost:.2f} so far", True
    if status == "error":
        return f"Pod error \u00b7 ${cost:.2f} so far - check the app", bool(state.get("pod_id"))
    # creating / starting / terminating
    return f"Pod {status} \u00b7 ${cost:.2f} so far", True


# ------------------------------------------------------------------ routes

class IconChoice(BaseModel):
    id: str


class TrayChoice(BaseModel):
    enabled: bool


@router.get("/api/app-icon")
async def get_app_icon() -> dict:
    icons = [
        {"id": i["id"], "name": i.get("name", i["id"]), "blurb": i.get("blurb", ""),
         "png_url": f"/api/app-icon/{i['id']}.png"}
        for i in load_icons()
    ]
    return {"current": current_icon_id(), "icons": icons, "desktop": _icon_applier is not None}


@router.get("/api/app-icon/{icon_id}.png")
async def get_app_icon_png(icon_id: str):
    if not valid_icon_id(icon_id):
        raise HTTPException(status_code=404, detail="Unknown icon.")
    png = icons_dir() / f"{icon_id}.png"
    if not png.is_file():
        raise HTTPException(status_code=404, detail="Icon picture missing.")
    return FileResponse(png, media_type="image/png")


@router.post("/api/app-icon")
async def set_app_icon(req: IconChoice) -> dict:
    if not valid_icon_id(req.id):
        logger.warning("[AppIcon] Rejected unknown icon id %r.", req.id)
        raise HTTPException(status_code=400, detail="Unknown icon.")
    update_appearance_key("app_icon", req.id)
    logger.info("[AppIcon] Saved app icon choice %r to appearance.json.", req.id)
    if _icon_applier is None:
        logger.info("[AppIcon] No desktop shell registered (running from source) - applies at next launch.")
        return {"ok": True, "current": req.id, "applied": False,
                "message": "Saved - applies at next launch."}
    try:
        result = await asyncio.to_thread(_icon_applier, req.id) or {}
    except Exception as exc:
        logger.warning("[AppIcon] Applier crashed: %s", exc)
        result = {"ok": False, "error": str(exc)}
    logger.info("[AppIcon] Applier result: %s", result)
    return {"ok": True, "current": req.id, "applied": bool(result.get("ok")), "details": result,
            "message": "Changed - taskbar, title bar, shortcuts and tray updated; the .exe file's "
                       "own icon updates at the next rebuild."}


@router.get("/api/desktop/tray")
async def get_tray() -> dict:
    return {"enabled": tray_mode_enabled(), "desktop": _tray_hook is not None}


@router.post("/api/desktop/tray")
async def set_tray(req: TrayChoice) -> dict:
    update_appearance_key("tray_mode", bool(req.enabled))
    logger.info("[AppIcon] Tray mode saved as %s.", "ON" if req.enabled else "OFF")
    result: dict = {}
    if _tray_hook is not None:
        try:
            result = _tray_hook(bool(req.enabled)) or {}
        except Exception as exc:
            logger.warning("[AppIcon] Tray hook crashed: %s", exc)
            result = {"ok": False, "error": str(exc)}
    return {"ok": True, "enabled": bool(req.enabled), "desktop": _tray_hook is not None, "details": result}

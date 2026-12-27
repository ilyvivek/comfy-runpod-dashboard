"""Async Python wrapper for the Gemini Web (Nano Banana) visible-Chrome driver."""
from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from backend.data_paths import data_dir

logger = logging.getLogger("NanoBanana")

_STATUS_CACHE: dict[str, Any] | None = None
_STATUS_CACHE_TS: float = 0.0
_STATUS_CACHE_TTL_S: float = 30.0


def _driver_script() -> Path:
    candidates = [
        Path(__file__).resolve().parent.parent / "scripts" / "nano_banana_driver.js",
        data_dir().parent / "scripts" / "nano_banana_driver.js",
    ]
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        candidates.append(Path(meipass) / "scripts" / "nano_banana_driver.js")
    for cand in candidates:
        if cand.exists():
            return cand
    return candidates[0]


def _output_path() -> Path:
    now = datetime.now()
    day_dir = data_dir() / "outputs" / now.strftime("%Y-%m-%d")
    day_dir.mkdir(parents=True, exist_ok=True)
    return day_dir / f"{now.strftime('%H%M%S')}_nano_banana.png"


async def _run_driver(args: list[str], timeout: float = 150.0) -> dict[str, Any]:
    script = _driver_script()
    cmd = ["node", str(script), *args]
    logger.info("[NanoBanana] Running driver: %s", " ".join(cmd))
    try:
        kwargs: dict[str, Any] = {
            "stdout": asyncio.subprocess.PIPE,
            "stderr": asyncio.subprocess.PIPE,
            "cwd": str(script.parent.parent),
        }
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        proc = await asyncio.create_subprocess_exec(*cmd, **kwargs)
        stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        logger.error("[NanoBanana] Driver timed out after %.1fs.", timeout)
        return {"ok": False, "error": f"Driver timed out after {timeout:.0f}s"}
    except Exception as exc:
        logger.error("[NanoBanana] Failed to launch node driver: %s", exc)
        return {"ok": False, "error": str(exc)}

    stdout = stdout_b.decode("utf-8", errors="replace").strip()
    stderr = stderr_b.decode("utf-8", errors="replace").strip()
    if stderr:
        logger.warning("[NanoBanana] Driver stderr: %s", stderr[:500])

    if not stdout:
        return {"ok": False, "error": stderr or "Empty response from Nano Banana driver"}

    last_line = stdout.splitlines()[-1]
    try:
        return json.loads(last_line)
    except json.JSONDecodeError as exc:
        logger.error("[NanoBanana] Invalid JSON from driver: %s (%s)", last_line[:300], exc)
        return {"ok": False, "error": f"Invalid JSON from driver: {last_line[:200]}"}


def get_cached_status() -> dict[str, Any] | None:
    """Return the last cached Nano Banana status if still fresh, without spawning node."""
    if _STATUS_CACHE is not None and (time.monotonic() - _STATUS_CACHE_TS) < _STATUS_CACHE_TTL_S:
        return _STATUS_CACHE
    return None


async def get_status(force: bool = False) -> dict[str, Any]:
    """Check visible Chrome CDP connection, Gemini sign-in state, and detected model."""
    global _STATUS_CACHE, _STATUS_CACHE_TS
    if not force:
        cached = get_cached_status()
        if cached is not None:
            return cached
    res = await _run_driver(["status"], timeout=20.0)
    _STATUS_CACHE = res
    _STATUS_CACHE_TS = time.monotonic()
    return res


def _models_cache_path() -> Path:
    return data_dir() / "nano_banana_models.json"


def get_cached_models() -> list[str]:
    """Return last-scraped Gemini Web models from memory or nano_banana_models.json."""
    if _STATUS_CACHE and isinstance(_STATUS_CACHE.get("available_models"), list):
        models = [str(m).strip() for m in _STATUS_CACHE["available_models"] if str(m).strip()]
        if models:
            return models
    p = _models_cache_path()
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return [str(m).strip() for m in data if str(m).strip()]
        except Exception:
            pass
    return []


async def open_browser() -> dict[str, Any]:
    """Ensure visible Chrome is open on gemini.google.com/app and bring it to front."""
    return await _run_driver(["open"], timeout=30.0)


async def prepare_session(model_mode: str | None = None, new_chat: bool = False) -> dict[str, Any]:
    """Open/reuse Chrome, scrape models, switch mode if needed, and arm Create image."""
    global _STATUS_CACHE, _STATUS_CACHE_TS
    args = ["prepare"]
    if model_mode:
        args.extend(["--mode", model_mode])
    if new_chat:
        args.append("--new-chat")
    res = await _run_driver(args, timeout=45.0)
    logger.info("[NanoBanana] prepare result: %s", res)
    _STATUS_CACHE = res
    _STATUS_CACHE_TS = time.monotonic()
    models = res.get("available_models")
    if isinstance(models, list) and models:
        try:
            _models_cache_path().write_text(json.dumps(models, indent=2), encoding="utf-8")
        except Exception as exc:
            logger.warning("[NanoBanana] Could not persist nano_banana_models.json: %s", exc)
    return res


async def close_browser() -> dict[str, Any]:
    """Close the visible Chrome window and clear the status cache."""
    global _STATUS_CACHE, _STATUS_CACHE_TS
    res = await _run_driver(["close"], timeout=15.0)
    _STATUS_CACHE = None
    _STATUS_CACHE_TS = 0.0
    return res


async def generate_image(
    prompt: str,
    reference_image: str | None = None,
    model_mode: str | None = None,
    new_chat: bool = True,
) -> dict[str, Any]:
    """Generate media/text via Gemini Web (Nano Banana) and save to outputs/YYYY-MM-DD/."""
    now = datetime.now()
    day_dir = data_dir() / "outputs" / now.strftime("%Y-%m-%d")
    day_dir.mkdir(parents=True, exist_ok=True)
    prefix = f"{now.strftime('%H%M%S')}_nano_banana"
    out_path = day_dir / f"{prefix}.png"
    args = [
        "generate",
        "--prompt", prompt,
        "--out", str(out_path),
        "--out-dir", str(day_dir),
        "--prefix", prefix,
    ]
    if reference_image:
        args.extend(["--ref", reference_image])
    if model_mode:
        args.extend(["--mode", model_mode])
    if new_chat:
        args.append("--new-chat")
    res = await _run_driver(args, timeout=150.0)
    files = list(res.get("files") or ([res["path"]] if res.get("path") else []))
    return {
        "ok": bool(res.get("ok")),
        "text": str(res.get("text") or ""),
        "files": files,
        "path": res.get("path") or (files[0] if files else None),
        "detected_model": res.get("detected_model"),
        "error": res.get("error"),
    }

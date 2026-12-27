"""Async Python wrapper for the Gemini Web (Nano Banana) visible-Chrome driver."""
from __future__ import annotations

import asyncio
import json
import logging
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from backend.data_paths import data_dir

logger = logging.getLogger("NanoBanana")


def _driver_script() -> Path:
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
        cand = base / "scripts" / "nano_banana_driver.js"
        if cand.exists():
            return cand
    return Path(__file__).resolve().parent.parent / "scripts" / "nano_banana_driver.js"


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
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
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


async def get_status() -> dict[str, Any]:
    """Check visible Chrome CDP connection, Gemini sign-in state, and detected model."""
    return await _run_driver(["status"], timeout=20.0)


async def open_browser() -> dict[str, Any]:
    """Ensure visible Chrome is open on gemini.google.com/app and bring it to front."""
    return await _run_driver(["open"], timeout=30.0)


async def generate_image(
    prompt: str,
    reference_image: str | None = None,
    model_mode: str | None = None,
    new_chat: bool = True,
) -> dict[str, Any]:
    """Generate an image via Gemini Web (Nano Banana) and save to outputs/YYYY-MM-DD/."""
    out_path = _output_path()
    args = ["generate", "--prompt", prompt, "--out", str(out_path)]
    if reference_image:
        args.extend(["--ref", reference_image])
    if model_mode:
        args.extend(["--mode", model_mode])
    if new_chat:
        args.append("--new-chat")
    return await _run_driver(args, timeout=150.0)

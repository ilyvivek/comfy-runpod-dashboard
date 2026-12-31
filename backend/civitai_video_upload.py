"""Async Python wrapper for automated one-click Civitai video upload via Chrome CDP."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from backend.data_paths import data_dir

logger = logging.getLogger("CivitaiVideoUpload")

# Longer than the sum of the driver's own waits (about 24 minutes at the very
# worst), so this limit never cuts off an upload that is still working.
DRIVER_LIMIT_S = 1800.0

# One upload at a time (they share one Chrome window); the same file is never
# queued twice.
_UPLOAD_LOCK = asyncio.Lock()
_IN_FLIGHT: set[str] = set()


def _resolve_driver_script() -> Path:
    candidates = [
        Path(__file__).resolve().parent.parent / "scripts" / "civitai_upload_driver.js",
        data_dir().parent / "scripts" / "civitai_upload_driver.js",
    ]
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        candidates.append(Path(meipass) / "scripts" / "civitai_upload_driver.js")
    for cand in candidates:
        if cand.exists():
            return cand
    return candidates[0]


async def publish_video(video_path: Path, meta: dict[str, Any], timeout: float = DRIVER_LIMIT_S) -> dict[str, Any]:
    """Upload a video to Civitai Red; uploads of different files wait their turn."""
    name = video_path.name
    if name in _IN_FLIGHT:
        logger.info("[CivitaiVideoUpload] Refused: %s is already uploading.", name)
        return {"ok": False, "busy": True, "error": f"'{name}' is already being uploaded to Civitai. Wait for it to finish."}
    _IN_FLIGHT.add(name)
    try:
        if _UPLOAD_LOCK.locked():
            logger.info("[CivitaiVideoUpload] %s waits for the upload before it to finish.", name)
        async with _UPLOAD_LOCK:
            return await _run_driver(video_path, meta, timeout)
    finally:
        _IN_FLIGHT.discard(name)


async def _run_driver(video_path: Path, meta: dict[str, Any], timeout: float) -> dict[str, Any]:
    """Run scripts/civitai_upload_driver.js once, logging its lines as they happen."""
    script = _resolve_driver_script()
    if not script.exists():
        return {"ok": False, "error": f"Civitai upload driver not found at {script}"}

    tmp_file = tempfile.NamedTemporaryFile(
        mode="w", suffix=".json", prefix="civitai_meta_", delete=False, encoding="utf-8"
    )
    meta_path = Path(tmp_file.name)
    proc = None
    stages = {"draft": "", "clicked": False}
    out_lines: list[str] = []
    err_lines: list[str] = []

    async def read(stream: asyncio.StreamReader, into: list[str], live: bool) -> None:
        while True:
            raw = await stream.readline()
            if not raw:
                return
            line = raw.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            into.append(line)
            if not live:
                continue
            logger.info("%s", line if line.startswith("[CivitaiUploadDriver]") else f"[CivitaiVideoUpload] {line}")
            if " STAGE draft " in line:
                stages["draft"] = line.split(" STAGE draft ", 1)[1].strip()
            elif line.endswith(" STAGE publish-clicked"):
                stages["clicked"] = True

    try:
        json.dump(meta, tmp_file, ensure_ascii=False)
        tmp_file.close()

        cmd = [
            "node",
            str(script),
            "upload",
            "--video",
            str(video_path),
            "--meta-json",
            str(meta_path),
        ]
        t0 = time.monotonic()
        env = dict(os.environ)
        env.setdefault("CRD_CIVITAI_PROFILE_DIR", str(data_dir() / "crd-chrome-profile"))
        logger.info(
            "[CivitaiVideoUpload] Running driver for %s (script: %s, Chrome login folder: %s)",
            video_path.name, script, env["CRD_CIVITAI_PROFILE_DIR"],
        )
        kwargs: dict[str, Any] = {
            "stdout": asyncio.subprocess.PIPE,
            "stderr": asyncio.subprocess.PIPE,
            # Never the driver's own folder: in the exe that is dist/_internal, which
            # every rebuild replaces (it would lose the saved Civitai login, and a
            # Chrome left open there would lock the folder).
            "cwd": str(data_dir().parent),
            "env": env,
            "limit": 4 * 1024 * 1024,
        }
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW

        proc = await asyncio.create_subprocess_exec(*cmd, **kwargs)
        await asyncio.wait_for(
            asyncio.gather(read(proc.stdout, out_lines, False), read(proc.stderr, err_lines, True), proc.wait()),
            timeout=timeout,
        )
    except asyncio.TimeoutError:
        logger.error(
            "[CivitaiVideoUpload] Driver still running after %.0fs for %s (publish clicked: %s) — stopping it.",
            timeout, video_path.name, stages["clicked"],
        )
        if stages["clicked"]:
            error = (
                "The upload took too long after Publish was clicked, so it is unknown whether the post went out. "
                f"Check {stages['draft'] or 'your Civitai posts'} before trying again."
            )
        elif stages["draft"]:
            error = f"The upload took too long and was stopped. Not published: the draft is open in Chrome ({stages['draft']})."
        else:
            error = "The upload took too long and was stopped. Nothing was published."
        return {"ok": False, "unknown": stages["clicked"], "draft_url": stages["draft"], "error": error}
    except Exception as exc:
        logger.error("[CivitaiVideoUpload] Driver run failed: %s", exc)
        return {"ok": False, "error": str(exc)}
    finally:
        # Stops only the node driver started here, never Chrome.
        if proc is not None and proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        try:
            meta_path.unlink(missing_ok=True)
        except Exception:
            pass

    elapsed_s = time.monotonic() - t0
    logger.info("[CivitaiVideoUpload] Driver finished in %.2fs (exit=%s)", elapsed_s, proc.returncode)

    if not out_lines:
        return {"ok": False, "error": "\n".join(err_lines[-3:]) or "Empty response from Civitai upload driver"}

    last_line = out_lines[-1]
    try:
        return json.loads(last_line)
    except json.JSONDecodeError as exc:
        logger.error("[CivitaiVideoUpload] Invalid JSON from driver: %s (%s)", last_line[:300], exc)
        return {"ok": False, "error": f"Invalid JSON from driver: {last_line[:200]}"}

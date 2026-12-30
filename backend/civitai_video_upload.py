"""Async Python wrapper for automated one-click Civitai video upload via Chrome CDP."""
from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from backend.data_paths import data_dir

logger = logging.getLogger("CivitaiVideoUpload")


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


async def publish_video(video_path: Path, meta: dict[str, Any], timeout: float = 240.0) -> dict[str, Any]:
    """Run scripts/civitai_upload_driver.js to upload a video to Civitai Red."""
    script = _resolve_driver_script()
    if not script.exists():
        return {"ok": False, "error": f"Civitai upload driver not found at {script}"}

    tmp_file = tempfile.NamedTemporaryFile(
        mode="w", suffix=".json", prefix="civitai_meta_", delete=False, encoding="utf-8"
    )
    meta_path = Path(tmp_file.name)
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
        logger.info("[CivitaiVideoUpload] Running driver for %s", video_path.name)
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
        logger.error("[CivitaiVideoUpload] Driver timed out after %.1fs for %s", timeout, video_path.name)
        return {"ok": False, "error": f"Civitai video upload timed out after {timeout:.0f}s"}
    except Exception as exc:
        logger.error("[CivitaiVideoUpload] Failed to launch node driver: %s", exc)
        return {"ok": False, "error": str(exc)}
    finally:
        try:
            meta_path.unlink(missing_ok=True)
        except Exception:
            pass

    elapsed_s = time.monotonic() - t0
    logger.info("[CivitaiVideoUpload] Driver finished in %.2fs (exit=%s)", elapsed_s, proc.returncode)

    stdout = stdout_b.decode("utf-8", errors="replace").strip()
    stderr = stderr_b.decode("utf-8", errors="replace").strip()
    if stderr:
        for line in stderr.splitlines():
            s = line.strip()
            if s:
                logger.info("%s", s if s.startswith("[CivitaiUploadDriver]") else f"[CivitaiVideoUpload] {s}")

    if not stdout:
        return {"ok": False, "error": stderr or "Empty response from Civitai upload driver"}

    last_line = stdout.splitlines()[-1]
    try:
        return json.loads(last_line)
    except json.JSONDecodeError as exc:
        logger.error("[CivitaiVideoUpload] Invalid JSON from driver: %s (%s)", last_line[:300], exc)
        return {"ok": False, "error": f"Invalid JSON from driver: {last_line[:200]}"}

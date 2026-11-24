"""Join the per-segment videos of a long clip into ONE mp4 on this computer.

USER DECISION (2026-11-24): a long MiniMax H3 clip is rendered as several short
segments on the pod. Each segment is written to the pod's disk the moment it
finishes, downloaded straight away, and the app then joins the segment files
HERE, on the user's own computer, with ffmpeg. Nothing is joined on the pod, so a
pod that dies during a long clip can only cost the segment that was rendering —
every finished segment is already saved locally.

Every log line is prefixed [VideoStitch] and written in plain English.
"""
from __future__ import annotations

import logging
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

logger = logging.getLogger("VideoStitch")

# The segment number the pod puts in each file's name, e.g.
# "ComfyRunPod_seg03_00001-audio.mp4" -> 3.
_SEGMENT_RE = re.compile(r"(?:^|[_-])seg(\d+)(?:[_-]|$)", re.IGNORECASE)

_STITCH_TIMEOUT_S = 1200
_TAIL_LINES = 6


def ffmpeg_exe() -> str:
    """The ffmpeg to use on this computer, or "" when none can be found."""
    found = shutil.which("ffmpeg")
    if found:
        return found
    candidates = (
        Path(r"C:\ffmpeg\ffmpeg.exe"),
        Path(__file__).resolve().parent.parent / "ffmpeg.exe",
    )
    for candidate in candidates:
        try:
            if candidate.is_file():
                return str(candidate)
        except OSError:
            continue
    return ""


def segment_index(filename: str) -> int | None:
    """The segment number in a file name, or None when it is not a segment."""
    match = _SEGMENT_RE.search(Path(filename).name)
    if not match:
        return None
    try:
        return int(match.group(1))
    except (TypeError, ValueError):
        return None


def _ffmpeg_tail(stderr: bytes) -> str:
    lines = [line.strip() for line in (stderr or b"").decode("utf-8", "replace").splitlines() if line.strip()]
    return " | ".join(lines[-_TAIL_LINES:]) if lines else "(ffmpeg said nothing)"


def _run_ffmpeg(cmd: list[str]) -> tuple[bool, str]:
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=_STITCH_TIMEOUT_S)
    except Exception as exc:
        return False, str(exc)
    if proc.returncode != 0:
        return False, _ffmpeg_tail(proc.stderr)
    return True, ""


def _unique_output(day_dir: Path, stamp: str) -> Path:
    dest = day_dir / f"{stamp}_ComfyRunPod_00001-audio.mp4"
    while dest.exists():
        dest = dest.with_name(f"{dest.stem}_x{dest.suffix}")
    return dest


def stitch_segments(paths: list[Path]) -> Path | None:
    """Join consecutive segment videos into ONE mp4 beside them.

    Returns the joined mp4, or None when it could not be produced — the segment
    files are then left untouched, so a finished segment is never discarded.
    """
    segments = [Path(p) for p in paths]
    if len(segments) < 2:
        return None
    for path in segments:
        if not path.is_file():
            logger.error(
                "[VideoStitch] Cannot join the segments: %s is missing — the segment files are kept.",
                path.name,
            )
            return None
        if "'" in str(path):
            logger.error(
                "[VideoStitch] Cannot join the segments: the path %s contains a quote character ffmpeg cannot take — the segment files are kept.",
                path,
            )
            return None

    exe = ffmpeg_exe()
    if not exe:
        logger.error(
            "[VideoStitch] ffmpeg was not found on this computer, so the %d finished segment(s) were NOT joined. "
            "The segment files are kept in %s — install ffmpeg (or add it to PATH) and they can be joined later.",
            len(segments), segments[0].parent,
        )
        return None

    day_dir = segments[0].parent
    stamp = datetime.now().strftime("%H%M%S")
    dest = _unique_output(day_dir, stamp)
    list_file = day_dir / f"_stitch_{stamp}_{len(segments)}.txt"
    try:
        list_file.write_text(
            "".join("file '%s'\n" % str(path).replace("\\", "/") for path in segments),
            encoding="utf-8",
        )
    except OSError as exc:
        logger.error("[VideoStitch] Could not write the ffmpeg file list (%s) — the segment files are kept.", exc)
        return None

    logger.info(
        "[VideoStitch] Joining %d finished segment(s) into one video on this computer: %s",
        len(segments), dest.name,
    )
    ok, detail = _run_ffmpeg([
        exe, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "concat", "-safe", "0", "-i", str(list_file),
        "-c", "copy", "-movflags", "+faststart", str(dest),
    ])
    if not ok:
        logger.warning(
            "[VideoStitch] Straight join (stream copy) refused (%s) — re-encoding the %d segment(s) instead.",
            detail, len(segments),
        )
        ok, detail = _run_ffmpeg([
            exe, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "concat", "-safe", "0", "-i", str(list_file),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(dest),
        ])
    try:
        list_file.unlink(missing_ok=True)
    except OSError:
        pass
    if not ok:
        logger.error(
            "[VideoStitch] Joining FAILED (%s) — the %d finished segment file(s) are kept in %s.",
            detail, len(segments), day_dir,
        )
        try:
            dest.unlink(missing_ok=True)
        except OSError:
            pass
        return None

    try:
        size_mb = dest.stat().st_size / (1024 * 1024)
    except OSError:
        size_mb = 0.0
    if size_mb <= 0:
        logger.error("[VideoStitch] The joined video %s is empty — the segment files are kept.", dest.name)
        try:
            dest.unlink(missing_ok=True)
        except OSError:
            pass
        return None

    for path in segments:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning(
                "[VideoStitch] Joined the clip but could not remove the segment file %s (%s) — it is harmless.",
                path.name, exc,
            )
    logger.info("[VideoStitch] Joined %d segment(s) into ONE video: %s (%.1f MB).", len(segments), dest.name, size_mb)
    return dest
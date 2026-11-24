"""Audio tracks for video generation — the user's own soundtrack, muxed locally.

USER DECISION (2026-11-24): MiniMax H3's own generated audio is poor quality, so
the app NEVER uses it. Instead the user attaches ONE audio file; the app stores
it here and, once the video has been downloaded, replaces the clip's (absent)
audio with that file using ffmpeg — the video stream is copied untouched and the
track is encoded to AAC. A clip generated with no attached track stays silent.

This store lives in the ONE data store next to the exe, like the reference
pictures. Every log line is prefixed [AudioTracks] and written in plain English.
"""
from __future__ import annotations

import logging
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("AudioTracks")

AUDIO_TRACKS_DIRNAME = "audio_tracks"

# Only real audio files may be stored (ffmpeg reads these).
_ALLOWED_EXTENSIONS = (".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus")

_SAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")

_MUX_TIMEOUT_S = 300


def _dir() -> Path:
    """The audio-tracks folder inside the ONE data store."""
    from backend.data_paths import data_dir
    d = data_dir() / AUDIO_TRACKS_DIRNAME
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.warning("[AudioTracks] Could not create the audio folder %s: %s", d, exc)
    return d


def _safe_name(original_name: str) -> str:
    """A filesystem-safe version of the original name (never a path)."""
    base = Path(str(original_name or "track")).name
    base = _SAFE_RE.sub("_", base).strip("._") or "track"
    return base[:120]


def save_audio_track(raw: bytes, original_name: str) -> str:
    """Save an uploaded audio track; return its stored filename ('' on failure).

    Stored as <timestamp>_<safe-original> so same-day uploads can never collide.
    """
    if not raw:
        logger.warning("[AudioTracks] Refused to save an EMPTY audio track (0 bytes).")
        return ""
    safe = _safe_name(original_name)
    ext = Path(safe).suffix.lower()
    if ext not in _ALLOWED_EXTENSIONS:
        logger.warning(
            "[AudioTracks] Refused audio track '%s' — extension '%s' is not an allowed audio type %s.",
            safe, ext or "(none)", _ALLOWED_EXTENSIONS,
        )
        return ""
    stored = f"{int(time.time())}_{safe}"
    path = _dir() / stored
    try:
        path.write_bytes(raw)
    except OSError as exc:
        logger.error("[AudioTracks] Could not write audio track %s: %s", path, exc)
        return ""
    logger.info(
        "[AudioTracks] Saved audio track '%s' (%.1f MB) as '%s'.",
        original_name, len(raw) / (1024 * 1024), stored,
    )
    return stored


def list_audio_tracks() -> list[dict[str, Any]]:
    """Every stored audio track (newest first)."""
    d = _dir()
    items: list[dict[str, Any]] = []
    try:
        for p in sorted(d.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
            if p.is_file() and p.suffix.lower() in _ALLOWED_EXTENSIONS:
                st = p.stat()
                items.append({
                    "filename": p.name,
                    "size_mb": round(st.st_size / (1024 * 1024), 2),
                    "created_at": st.st_mtime,
                })
    except OSError as exc:
        logger.warning("[AudioTracks] Could not list the audio folder %s: %s", d, exc)
    return items


def audio_track_path(filename: str) -> Path | None:
    """The full path of one stored audio track, or None when it does not exist."""
    name = Path(str(filename or "")).name
    if not name:
        return None
    p = _dir() / name
    if p.is_file() and p.suffix.lower() in _ALLOWED_EXTENSIONS:
        return p
    return None


def delete_audio_track(filename: str) -> bool:
    """Delete one stored audio track."""
    p = audio_track_path(filename)
    if not p:
        return False
    try:
        p.unlink()
    except OSError as exc:
        logger.error("[AudioTracks] Could not delete audio track %s: %s", p, exc)
        return False
    logger.info("[AudioTracks] Deleted audio track '%s'.", p.name)
    return True


def mux_audio_into_video(video_path: Path, audio_path: Path) -> Path | None:
    """Replace the video's audio with the user's track, in place.

    The video stream is COPIED (no re-encode, no quality loss); the track is
    encoded to AAC 192k. Returns the video path on success, None on failure
    (the caller keeps the silent clip).
    """
    exe = shutil.which("ffmpeg") or ""
    if not exe:
        logger.error(
            "[AudioTracks] ffmpeg was not found on this computer, so '%s' stays SILENT "
            "(the track '%s' was NOT muxed). Install ffmpeg or add it to PATH.",
            video_path.name, audio_path.name,
        )
        return None
    if not video_path.is_file():
        logger.error("[AudioTracks] Cannot mux audio: the video file %s does not exist.", video_path)
        return None
    if not audio_path.is_file():
        logger.error("[AudioTracks] Cannot mux audio: the track file %s does not exist.", audio_path)
        return None

    tmp = video_path.with_name(f"{video_path.stem}_muxing{video_path.suffix}")
    cmd = [
        exe, "-y", "-loglevel", "error",
        "-i", str(video_path), "-i", str(audio_path),
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
        "-shortest", "-movflags", "+faststart",
        str(tmp),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=_MUX_TIMEOUT_S)
    except Exception as exc:
        logger.error("[AudioTracks] ffmpeg could not run (%s) — '%s' stays silent.", exc, video_path.name)
        return None
    if proc.returncode != 0 or not tmp.exists():
        detail = (proc.stderr or b"").decode("utf-8", "replace").strip().splitlines()
        logger.error(
            "[AudioTracks] ffmpeg FAILED (exit %s) muxing '%s' into '%s' — the clip stays silent. ffmpeg said: %s",
            proc.returncode, audio_path.name, video_path.name,
            detail[-1] if detail else "(no message)",
        )
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return None
    try:
        tmp.replace(video_path)
    except OSError as exc:
        logger.error("[AudioTracks] Could not move the muxed clip over the original: %s", exc)
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return None
    logger.info(
        "[AudioTracks] Muxed the user's track '%s' into '%s' (video copied untouched, audio AAC 192k).",
        audio_path.name, video_path.name,
    )
    return video_path
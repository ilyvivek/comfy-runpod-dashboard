"""Join the per-segment videos of a long clip into ONE mp4 on this computer.

USER DECISION (2026-11-24): a long MiniMax H3 clip is rendered as several short
segments on the pod. Each segment is written to the pod's disk the moment it
finishes, downloaded straight away, and the app then joins the segment files
HERE, on the user's own computer, with ffmpeg. Nothing is joined on the pod, so a
pod that dies during a long clip can only cost the segment that was rendering —
every finished segment is already saved locally.

AUDIO SEAMS (user decision 2026-11-24): each segment carries its own generated
audio, so a join would otherwise click and jump. A very short fade-out at the end
of each piece and a fade-in at the start of the next soften every join. The
PICTURE is never re-encoded for this — the video stream is copied exactly as the
pod produced it; only the audio is rebuilt.

Every log line is prefixed [VideoStitch] and written in plain English.
"""
from __future__ import annotations

import logging
import os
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
# The fade applied at each join. Short enough to be inaudible as a fade, long
# enough to remove the click and the room-tone jump.
_JOIN_FADE_S = 0.12

# NO CONSOLE WINDOW (user report 2026-11-28): every ffmpeg call here is a quick
# background step, but on Windows a plain subprocess.run opens a black console
# window for each one (the user saw "a bunch of terminal windows with ffmpeg"
# flash while a segmented clip was joined). CREATE_NO_WINDOW hides them; on
# non-Windows the flag does not exist, so it stays 0.
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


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
        proc = subprocess.run(cmd, capture_output=True, timeout=_STITCH_TIMEOUT_S, creationflags=_NO_WINDOW)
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


def _duration_s(ffmpeg: str, path: Path) -> float:
    """The length of one piece in seconds, or 0.0 when it cannot be read.

    Uses ffmpeg's own 'Duration: HH:MM:SS.cc' line from stderr, so it needs no
    separate ffprobe binary (ffprobe is not always installed beside ffmpeg).
    """
    try:
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-i", str(path)],
            capture_output=True, timeout=90, creationflags=_NO_WINDOW,
        )
    except Exception:
        return 0.0
    text = (proc.stderr or b"").decode("utf-8", "replace")
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if not match:
        return 0.0
    hours, minutes = int(match.group(1)), int(match.group(2))
    seconds = float(match.group(3))
    return hours * 3600 + minutes * 60 + seconds


def _build_faded_audio(exe: str, segments: list[Path], out_path: Path) -> tuple[bool, str]:
    """Build ONE audio track whose joins are softened by short fades.

    The total length is preserved exactly (fade out then fade in, back to back —
    no overlap), so the sound stays in step with the picture.
    """
    durations: list[float] = []
    for path in segments:
        length = _duration_s(exe, path)
        if length <= 0:
            return False, f"could not read the length of {path.name}"
        durations.append(length)
    args: list[str] = []
    for path in segments:
        args += ["-i", str(path)]
    parts: list[str] = []
    labels: list[str] = []
    for index, length in enumerate(durations):
        fade = min(_JOIN_FADE_S, max(0.02, length / 4.0))
        fade_out_at = max(0.0, length - fade)
        parts.append(
            f"[{index}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
            f"afade=t=in:st=0:d={fade:.3f},afade=t=out:st={fade_out_at:.3f}:d={fade:.3f}[a{index}]"
        )
        labels.append(f"[a{index}]")
    graph = ";".join(parts) + ";" + "".join(labels) + f"concat=n={len(segments)}:v=0:a=1[aout]"
    return _run_ffmpeg([
        exe, "-y", "-hide_banner", "-loglevel", "error", *args,
        "-filter_complex", graph, "-map", "[aout]",
        "-c:a", "aac", "-b:a", "192k", str(out_path),
    ])


def stitch_segments(paths: list[Path]) -> Path | None:
    """Join consecutive segment videos into ONE mp4 beside them.

    The picture is stream-copied (never re-encoded). A rebuilt audio track with a
    short fade at every join is then muxed underneath it; if any audio step
    fails, the plain copy join is kept instead.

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
    plain_join = day_dir / f"_stitch_{stamp}_plain.mp4"
    audio_path = day_dir / f"_stitch_{stamp}_audio.m4a"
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
        "-c", "copy", "-movflags", "+faststart", str(plain_join),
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
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(plain_join),
        ])
    if not ok:
        logger.error(
            "[VideoStitch] Joining FAILED (%s) — the %d finished segment file(s) are kept in %s.",
            detail, len(segments), day_dir,
        )
        for temp in (list_file, plain_join, audio_path):
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass
        return None

    # AUDIO SEAMS (user decision 2026-11-24): soften every join without touching
    # the picture. A failure here is never fatal — the plain join is kept.
    final_ready = False
    audio_ok, audio_detail = _build_faded_audio(exe, segments, audio_path)
    if audio_ok:
        mux_ok, mux_detail = _run_ffmpeg([
            exe, "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(plain_join), "-i", str(audio_path),
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
            "-shortest", "-movflags", "+faststart", str(dest),
        ])
        if mux_ok:
            final_ready = True
            logger.info(
                "[VideoStitch] Added a short fade at each join and muxed the sound under the untouched picture.",
            )
        else:
            logger.warning(
                "[VideoStitch] Could not mux the faded sound (%s) — keeping the plain join.",
                mux_detail,
            )
    else:
        logger.warning(
            "[VideoStitch] Could not rebuild the join audio (%s) — keeping the plain join as it is.",
            audio_detail,
        )

    if not final_ready:
        try:
            if dest.exists():
                dest.unlink(missing_ok=True)
            shutil.move(str(plain_join), str(dest))
        except OSError as exc:
            logger.error("[VideoStitch] Could not place the joined video at %s (%s) — the segments are kept.", dest, exc)
            for temp in (list_file, plain_join, audio_path):
                try:
                    temp.unlink(missing_ok=True)
                except OSError:
                    pass
            return None

    for temp in (list_file, plain_join, audio_path):
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass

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


def stitch_scenes(paths: list[Path]) -> Path | None:
    """Join finished SCENE videos into ONE film with hard cuts (stream copy).

    A scene boundary is a real cut, so the audio is NOT faded there — the picture
    and sound are simply copied back to back. After a successful join the
    individual scene files are REMOVED (user mandate 2026-11-28): they are parts
    of the film, so only the film should remain. Any other output is untouched.
    Returns the combined film.
    """
    scenes = [Path(p) for p in paths]
    if len(scenes) < 2:
        return None
    exe = ffmpeg_exe()
    if not exe:
        logger.warning("[VideoStitch] ffmpeg was not found, so the %d finished scene file(s) were not joined into a film.", len(scenes))
        return None
    day_dir = scenes[0].parent
    stamp = datetime.now().strftime("%H%M%S")
    dest = day_dir / f"{stamp}_ComfyRunPod_scenes.mp4"
    while dest.exists():
        dest = dest.with_name(f"{dest.stem}_x{dest.suffix}")
    list_file = day_dir / f"_scenes_{stamp}_{len(scenes)}.txt"
    try:
        list_file.write_text(
            "".join("file '%s'\n" % str(p).replace("\\", "/") for p in scenes),
            encoding="utf-8",
        )
    except OSError as exc:
        logger.error("[VideoStitch] Could not write the scene file list (%s) — the scenes are kept as they are.", exc)
        return None
    logger.info("[VideoStitch] Joining %d finished scene(s) into ONE film with hard cuts: %s", len(scenes), dest.name)
    ok, detail = _run_ffmpeg([
        exe, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "concat", "-safe", "0", "-i", str(list_file),
        "-c", "copy", "-movflags", "+faststart", str(dest),
    ])
    try:
        list_file.unlink(missing_ok=True)
    except OSError:
        pass
    if not ok:
        logger.warning("[VideoStitch] Scene join (stream copy) refused (%s) — re-encoding the %d scene(s).", detail, len(scenes))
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
        logger.error("[VideoStitch] Scene join FAILED (%s) — the %d scene file(s) are kept.", detail, len(scenes))
        try:
            dest.unlink(missing_ok=True)
        except OSError:
            pass
        return None
    logger.info("[VideoStitch] Joined %d scene(s) into ONE film: %s.", len(scenes), dest.name)
    # REMOVE THE STITCHED SCENE CLIPS (user mandate 2026-11-28): once the film
    # exists the individual scene clips are redundant parts of it, so the panel
    # should show only the film. Best effort — a locked file is harmless and
    # simply stays (the app already told the panel which names to drop).
    for path in scenes:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning(
                "[VideoStitch] Joined the film but could not remove the scene file %s (%s) — it is harmless.",
                path.name, exc,
            )
    return dest
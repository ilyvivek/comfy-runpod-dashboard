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


def stitch_scenes(paths: list[Path | str], transition: str = "cut") -> Path | None:
    """Join finished SCENE videos into ONE film.

    transition="cut" (default): hard cuts via stream copy (re-encodes only on
    refusal). transition="crossfade": 0.35s video xfade + audio acrossfade.
    transition="jcut": 0.4s audio overlap across hard video cuts when audio exists.
    After a successful join the individual scene files are REMOVED (user mandate
    2026-11-28): they are parts of the film, so only the film should remain.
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
    trans = (transition or "cut").strip().lower()
    if trans in ("crossfade", "jcut"):
        ok, detail = _stitch_with_transition(exe, scenes, dest, trans)
        if not ok:
            logger.warning("[VideoStitch] Scene %s join failed (%s) — falling back to hard cuts.", trans, detail)
            trans = "cut"
    if trans == "cut":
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
        try:
            ok, detail = _run_ffmpeg([
                exe, "-y", "-hide_banner", "-loglevel", "error",
                "-f", "concat", "-safe", "0", "-i", str(list_file),
                "-c", "copy", "-movflags", "+faststart", str(dest),
            ])
            if not ok:
                logger.warning("[VideoStitch] Scene join (stream copy) refused (%s) — re-encoding the %d scene(s).", detail, len(scenes))
                ok, detail = _run_ffmpeg([
                    exe, "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "concat", "-safe", "0", "-i", str(list_file),
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                    "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(dest),
                ])
        finally:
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


def _has_audio(ffmpeg: str, path: Path) -> bool:
    """Return True if ffmpeg reports an audio stream in path."""
    try:
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-i", str(path)],
            capture_output=True, timeout=15, creationflags=_NO_WINDOW,
        )
        text = (proc.stderr or b"").decode("utf-8", "replace")
        return "Audio:" in text
    except Exception:
        return False


def _stitch_with_transition(exe: str, scenes: list[Path], dest: Path, mode: str) -> tuple[bool, str]:
    """Join scenes using crossfade (0.35s) or jcut (0.4s audio overlap)."""
    durs = [_duration_s(exe, p) for p in scenes]
    if any(d <= 0.6 for d in durs):
        return False, "a scene is too short for transition"
    all_audio = all(_has_audio(exe, p) for p in scenes)
    inputs: list[str] = []
    for p in scenes:
        inputs.extend(["-i", str(p)])
    filters: list[str] = []
    if mode == "crossfade":
        fade_d = 0.35
        offset = durs[0] - fade_d
        v_prev = "[0:v]"
        a_prev = "[0:a]"
        for i in range(1, len(scenes)):
            v_out = f"[v{i}]" if i < len(scenes) - 1 else "[vout]"
            filters.append(f"{v_prev}[{i}:v]xfade=transition=fade:duration={fade_d:.3f}:offset={max(0.0, offset):.3f}{v_out}")
            v_prev = v_out
            if all_audio:
                a_out = f"[a{i}]" if i < len(scenes) - 1 else "[aout]"
                filters.append(f"{a_prev}[{i}:a]acrossfade=d={fade_d:.3f}{a_out}")
                a_prev = a_out
            offset += durs[i] - fade_d
    else:  # jcut: hard video cut, next scene audio starts 0.4s early
        if not all_audio:
            return False, "jcut requires audio on all scenes"
        v_inputs = "".join(f"[{i}:v]" for i in range(len(scenes)))
        filters.append(f"{v_inputs}concat=n={len(scenes)}:v=1:a=0[vout]")
        overlap = 0.4
        a_prev = "[0:a]"
        for i in range(1, len(scenes)):
            a_out = f"[a{i}]" if i < len(scenes) - 1 else "[aout]"
            filters.append(f"{a_prev}[{i}:a]acrossfade=d={overlap:.3f}:c1=tri:c2=tri{a_out}")
            a_prev = a_out
    cmd = [exe, "-y", "-hide_banner", "-loglevel", "error", *inputs, "-filter_complex", ";".join(filters), "-map", "[vout]"]
    if all_audio:
        cmd.extend(["-map", "[aout]", "-c:a", "aac", "-b:a", "192k"])
    else:
        cmd.append("-an")
    cmd.extend(["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(dest)])
    return _run_ffmpeg(cmd)


FILM_GRADE_PRESETS: dict[str, dict[str, str]] = {
    "kodak2383": {
        "label": "Kodak 2383",
        "description": "Rich cinema print contrast with warm highlights and deep blacks.",
        "vf": "eq=contrast=1.08:saturation=1.12,curves=r='0/0 0.5/0.52 1/0.98':g='0/0 0.5/0.50 1/0.97':b='0/0.02 0.5/0.47 1/0.93'",
    },
    "noir": {
        "label": "Moody Noir",
        "description": "High-contrast monochrome with deep shadows and crisp highlights.",
        "vf": "hue=s=0,eq=contrast=1.22:brightness=-0.04,curves=all='0/0 0.25/0.18 0.75/0.82 1/1'",
    },
    "golden_hour": {
        "label": "Golden Hour",
        "description": "Warm amber sunlight glow with soft lifted shadows.",
        "vf": "eq=saturation=1.15:gamma=1.03,colorbalance=rs=0.08:gs=0.03:bs=-0.08:rh=0.10:gh=0.04:bh=-0.06",
    },
    "teal_amber": {
        "label": "Teal & Amber",
        "description": "Modern blockbuster split-tone with cool teal shadows and warm skin.",
        "vf": "eq=contrast=1.06:saturation=1.10,colorbalance=rs=-0.07:gs=0.02:bs=0.09:rh=0.09:gh=0.03:bh=-0.07",
    },
    "bleach_bypass": {
        "label": "Bleach Bypass",
        "description": "Gritty silver-retention look with desaturated color and hard contrast.",
        "vf": "eq=contrast=1.20:saturation=0.58:brightness=-0.02",
    },
    "35mm_grain": {
        "label": "35mm Grain",
        "description": "Organic 35mm film grain with subtle cinema curve.",
        "vf": "eq=contrast=1.04:saturation=1.04,noise=alls=10:allf=t+u",
    },
}


def apply_color_grade(video_path: Path, preset: str) -> Path | None:
    """Apply a film color grade preset to video_path, writing <stem>_grade_<preset>.mp4 beside it."""
    key = (preset or "").strip().lower()
    spec = FILM_GRADE_PRESETS.get(key)
    if not spec:
        logger.warning("[VideoStitch] Unknown color grade preset '%s'.", preset)
        return None
    src = Path(video_path)
    if not src.is_file():
        logger.warning("[VideoStitch] Color grade source missing: %s", src)
        return None
    exe = ffmpeg_exe()
    if not exe:
        logger.warning("[VideoStitch] ffmpeg was not found; cannot apply color grade.")
        return None
    dest = src.with_name(f"{src.stem}_grade_{key}.mp4")
    idx = 2
    while dest.exists():
        dest = src.with_name(f"{src.stem}_grade_{key}_{idx}.mp4")
        idx += 1
    cmd = [
        exe, "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(src),
        "-vf", spec["vf"],
        "-c:v", "libx264", "-preset", "fast", "-crf", "17",
        "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart",
        str(dest),
    ]
    logger.info("[VideoStitch] Applying film grade '%s' to %s -> %s", key, src.name, dest.name)
    ok, detail = _run_ffmpeg(cmd)
    if not ok:
        logger.error("[VideoStitch] Color grade '%s' failed (%s).", key, detail)
        try:
            dest.unlink(missing_ok=True)
        except OSError:
            pass
        return None
    return dest


def extract_video_frame(video_path: Path, time_s: float) -> bytes | None:
    """Extract a single PNG frame at time_s seconds from video_path using ffmpeg."""
    src = Path(video_path)
    if not src.is_file():
        return None
    exe = ffmpeg_exe()
    if not exe:
        logger.warning("[VideoStitch] ffmpeg was not found; cannot extract frame.")
        return None
    t = max(0.0, float(time_s or 0.0))
    dur = _duration_s(exe, src)
    if dur > 0:
        t = min(t, max(0.0, dur - 0.08))
    attempts = [
        ("fast-seek", [exe, "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(src), "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"]),
        ("sseof-tail", [exe, "-y", "-hide_banner", "-loglevel", "error", "-sseof", "-0.15", "-i", str(src), "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"]),
        ("first-frame", [exe, "-y", "-hide_banner", "-loglevel", "error", "-ss", "0", "-i", str(src), "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"]),
    ]
    last_err = ""
    for label, cmd in attempts:
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=30, creationflags=_NO_WINDOW)
            if proc.returncode == 0 and proc.stdout:
                if label != "fast-seek":
                    logger.info("[VideoStitch] Frame extracted from %s using %s fallback (requested %.3fs).", src.name, label, t)
                return proc.stdout
            last_err = _ffmpeg_tail(proc.stderr)
            logger.warning("[VideoStitch] Frame extraction (%s) failed for %s (%s).", label, src.name, last_err)
        except Exception as exc:
            last_err = str(exc)
            logger.warning("[VideoStitch] Frame extraction (%s) error for %s: %s", label, src.name, exc)
    logger.warning("[VideoStitch] Frame extraction failed after all fallbacks (%s).", last_err)
    return None
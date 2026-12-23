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


def _probe_video(exe: str, path: Path) -> tuple[float, int, bool]:
    """(frames per second, number of picture frames, has_audio) of a video, from ffmpeg itself (no ffprobe needed).
    fps / frames are 0 when they cannot be read."""
    fps, frames, has_audio = 0.0, 0, False
    try:
        info = subprocess.run([exe, "-hide_banner", "-i", str(path)], capture_output=True, timeout=90, creationflags=_NO_WINDOW)
        text = (info.stderr or b"").decode("utf-8", "replace")
        m = re.search(r"Video:.*?,\s*(\d+(?:\.\d+)?)\s*fps", text)
        if m:
            fps = float(m.group(1))
        has_audio = "Audio:" in text
        cnt = subprocess.run(
            [exe, "-hide_banner", "-i", str(path), "-map", "0:v:0", "-c", "copy", "-f", "null", "-"],
            capture_output=True, timeout=300, creationflags=_NO_WINDOW,
        )
        counts = re.findall(r"frame=\s*(\d+)", (cnt.stderr or b"").decode("utf-8", "replace"))
        if counts:
            frames = int(counts[-1])
    except Exception:
        pass
    return fps, frames, has_audio


def _trim_leading_frames(exe: str, src: Path, dest: Path, drop: int) -> tuple[bool, str, int, int]:
    """Re-encode `src` into `dest` without its first `drop` picture frames and the matching sound.
    Returns (ok, detail, frames_before, frames_after)."""
    fps, frames, has_audio = _probe_video(exe, src)
    if fps <= 0 or frames <= drop:
        return False, f"cannot trim {drop} frame(s) (fps {fps}, {frames} frame(s) found)", frames, frames
    args = [exe, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
            "-vf", f"trim=start_frame={drop},setpts=PTS-STARTPTS"]
    if has_audio:
        args += ["-af", f"atrim=start={drop / fps:.6f},asetpts=PTS-STARTPTS", "-c:a", "aac", "-b:a", "192k"]
    else:
        args += ["-an"]
    args += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p", "-r", f"{fps:g}",
             "-movflags", "+faststart", str(dest)]
    ok, detail = _run_ffmpeg(args)
    return ok, detail, frames, max(0, frames - drop)


def stitch_segments(paths: list[Path], trim_frames: list[int] | None = None, piece_info: list[tuple[int, int]] | None = None) -> Path | None:
    """Join consecutive segment videos into ONE mp4 beside them.

    `trim_frames` (Long-form 14): per piece, how many frames at its START repeat the previous piece's end and are
    dropped first (that piece is re-encoded; the others are untouched). `piece_info` (optional): per piece
    (carried frames, frames the graph said it saves) - used only for the log line.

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

    # The joined video goes into the folder of the LAST piece: the last piece is saved the moment the clip ends, so
    # that folder is today's. Using the first piece's folder put an after-midnight join into the previous day, where
    # its time stamp (000103) sorted as that day's oldest item and the user never saw it (seen 2026-12-22).
    day_dir = segments[-1].parent
    stamp = datetime.now().strftime("%H%M%S")
    trims = [max(0, int(t or 0)) for t in (trim_frames or [])]
    trims += [0] * (len(segments) - len(trims))
    infos = list(piece_info or []) + [(0, 0)] * (len(segments) - len(piece_info or []))
    originals = list(segments)
    trimmed_temps: list[Path] = []
    if any(trims):
        for k, (path, drop) in enumerate(zip(originals, trims)):
            if drop <= 0 or k == 0:
                continue
            tmp = day_dir / f"_stitch_{stamp}_trim{k}.mp4"
            ok_t, det_t, before, after = _trim_leading_frames(exe, path, tmp, drop)
            carried, expected = infos[k]
            if ok_t:
                segments[k] = tmp
                trimmed_temps.append(tmp)
                logger.info(
                    "[VideoStitch] join %d: carried %d frame(s), dropped %d overlap frame(s), expected %s frame(s) in the piece, found %d (%d left after the drop).",
                    k, carried, drop, expected if expected else "?", before, after,
                )
            else:
                logger.warning(
                    "[VideoStitch] join %d: could not drop the %d overlap frame(s) (%s) - this piece is joined untrimmed, so one moment may repeat.",
                    k, drop, det_t,
                )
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
        for temp in (list_file, plain_join, audio_path, *trimmed_temps):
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
            for temp in (list_file, plain_join, audio_path, *trimmed_temps):
                try:
                    temp.unlink(missing_ok=True)
                except OSError:
                    pass
            return None

    for temp in (list_file, plain_join, audio_path, *trimmed_temps):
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

    for path in originals:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning(
                "[VideoStitch] Joined the clip but could not remove the segment file %s (%s) — it is harmless.",
                path.name, exc,
            )
    logger.info("[VideoStitch] Joined %d segment(s) into ONE video: %s (%.1f MB).", len(segments), dest.name, size_mb)
    if any(trims):
        try:
            exp_total = sum(int(i[1] or 0) for i in infos) - sum(trims)
            _fps_j, found_total, _a = _probe_video(exe, dest)
            logger.info(
                "[VideoStitch] Overlap trim result: expected %s frame(s) in total (pieces %d minus %d dropped), found %d in the joined video.",
                exp_total if all(int(i[1] or 0) for i in infos) else "?", sum(int(i[1] or 0) for i in infos), sum(trims), found_total,
            )
        except Exception as exc:
            logger.info("[VideoStitch] Could not count the joined video's frames (%s) - harmless.", exc)
    return dest


def stitch_scenes(paths: list[Path | str], transition: str = "cut", keep_clips: bool = True) -> Path | None:
    """Join finished SCENE videos into ONE film.

    transition="cut" (default): hard cuts via stream copy (re-encodes only on
    refusal). transition="crossfade": 0.35s video xfade + audio acrossfade.
    transition="jcut": 0.4s audio overlap across hard video cuts when audio exists.
    Long-form 12: the individual scene files are KEPT by default (keep_clips=True) so the film's
    shots can be trimmed, re-rendered and re-joined; only keep_clips=False removes them (the old
    2026-11-28 behaviour). Returns the combined film.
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
    if keep_clips:
        logger.info("[VideoStitch] Kept the %d scene clip(s) (keep_clips=True) so the film can be re-joined later.", len(scenes))
        return dest
    for path in scenes:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning(
                "[VideoStitch] Joined the film but could not remove the scene file %s (%s) — it is harmless.",
                path.name, exc,
            )
    return dest


def _probe_size(exe: str, path: Path) -> tuple[int, int]:
    """(width, height) of a video from ffmpeg's own info text; (0, 0) when unreadable."""
    try:
        info = subprocess.run([exe, "-hide_banner", "-i", str(path)], capture_output=True, timeout=90, creationflags=_NO_WINDOW)
        text = (info.stderr or b"").decode("utf-8", "replace")
        m = re.search(r"Video:.*?,\s*(\d{2,5})x(\d{2,5})", text)
        if m:
            return int(m.group(1)), int(m.group(2))
    except Exception:
        pass
    return 0, 0


def join_shots(clips: list[Path], trims: list[tuple[float, float]], transitions: list[str], dest: Path) -> tuple[bool, str]:
    """Long-form 12: join shot clips in the given order into ONE film in a single ffmpeg pass.

    trims[i] = (seconds cut from the start, seconds cut from the end) of clip i.
    transitions[i] = how clip i is ENTERED from clip i-1: "cut", "crossfade" (0.35 s picture + sound
    cross-fade) or "jcut" (hard picture cut, the sound of clip i starts 0.4 s early and fades in);
    transitions[0] is ignored. Every join has short sound fades so a cut never clicks. Clips with no
    sound get silence. Sound is placed on one timeline so a transition never shifts later shots.
    Returns (ok, detail); the clips are never touched.
    """
    exe = ffmpeg_exe()
    if not exe:
        return False, "ffmpeg was not found"
    n = len(clips)
    if n < 1:
        return False, "no clips to join"
    durs = [_duration_s(exe, p) for p in clips]
    if any(d <= 0.0 for d in durs):
        return False, "a clip's length could not be read (lengths: %s)" % [round(d, 2) for d in durs]
    w, h = _probe_size(exe, clips[0])
    try:
        info = subprocess.run([exe, "-hide_banner", "-i", str(clips[0])], capture_output=True, timeout=90, creationflags=_NO_WINDOW)
        mfps = re.search(r"Video:.*?,\s*(\d+(?:\.\d+)?)\s*fps", (info.stderr or b"").decode("utf-8", "replace"))
        fps0 = float(mfps.group(1)) if mfps else 0.0
    except Exception:
        fps0 = 0.0
    fps0 = fps0 if fps0 > 0 else 24.0
    if w <= 0 or h <= 0:
        return False, "the first clip's picture size could not be read (found %dx%d)" % (w, h)
    w -= w % 2
    h -= h % 2
    has_aud = [_has_audio(exe, p) for p in clips]
    lens: list[float] = []
    for i, d in enumerate(durs):
        ti = max(0.0, float(trims[i][0])) if i < len(trims) else 0.0
        to = max(0.0, float(trims[i][1])) if i < len(trims) else 0.0
        ln = d - ti - to
        if ln < 0.3:
            return False, "clip %d would be %.2f s long after trimming (clip %.2f s, cut %.2f s from the start and %.2f s from the end; the shortest allowed is 0.30 s)" % (i + 1, ln, d, ti, to)
        lens.append(ln)
    modes = [(str(transitions[i]).strip().lower() if i < len(transitions) else "cut") if i > 0 else "cut" for i in range(n)]
    modes = [m if m in ("cut", "crossfade", "jcut") else "cut" for m in modes]
    inputs: list[str] = []
    for p in clips:
        inputs.extend(["-i", str(p)])
    filt: list[str] = []
    # picture: normalise every clip, then chain the joins
    for i in range(n):
        ti = max(0.0, float(trims[i][0])) if i < len(trims) else 0.0
        filt.append(
            f"[{i}:v]trim=start={ti:.3f}:duration={lens[i]:.3f},setpts=PTS-STARTPTS,"
            f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps0:.3f},format=yuv420p[nv{i}]"
        )
    cur = "[nv0]"
    total = lens[0]
    starts = [0.0]   # where each clip's PICTURE starts on the film timeline
    fades = [0.03] * n        # sound fade-in per clip
    fades_out = [0.03] * n    # sound fade-out per clip
    for i in range(1, n):
        out = f"[vj{i}]"
        if modes[i] == "crossfade":
            f = max(0.05, min(0.35, lens[i] / 2.0, total / 2.0))
            filt.append(f"{cur}[nv{i}]xfade=transition=fade:duration={f:.3f}:offset={max(0.0, total - f):.3f}{out}")
            starts.append(max(0.0, total - f))
            total = total + lens[i] - f
            fades[i] = f
            fades_out[i - 1] = f
        else:
            filt.append(f"{cur}[nv{i}]concat=n=2:v=1:a=0{out}")
            starts.append(total)
            total += lens[i]
            if modes[i] == "jcut":
                fades[i] = min(0.4, lens[i] / 2.0)
        cur = out
    # sound: every clip placed on one timeline, then mixed
    a_labels: list[str] = []
    for i in range(n):
        ti = max(0.0, float(trims[i][0])) if i < len(trims) else 0.0
        begin = max(0.0, starts[i] - (0.4 if modes[i] == "jcut" else 0.0))
        fo = min(fades_out[i], lens[i] / 2.0)
        fi = min(fades[i], lens[i] / 2.0)
        if has_aud[i]:
            src = f"[{i}:a]atrim=start={ti:.3f}:duration={lens[i]:.3f},asetpts=PTS-STARTPTS,"
        else:
            src = f"anullsrc=r=48000:cl=stereo,atrim=duration={lens[i]:.3f},asetpts=PTS-STARTPTS,"
        filt.append(
            f"{src}aformat=sample_rates=48000:channel_layouts=stereo,afade=t=in:st=0:d={fi:.3f},"
            f"afade=t=out:st={max(0.0, lens[i] - fo):.3f}:d={fo:.3f},adelay={int(begin * 1000)}|{int(begin * 1000)}[na{i}]"
        )
        a_labels.append(f"[na{i}]")
    if n == 1:
        filt.append("[na0]anull[aout]")
    else:
        filt.append("".join(a_labels) + f"amix=inputs={n}:duration=longest:dropout_transition=0:normalize=0[aout]")
    if n == 1:
        filt.append(f"{cur}null[vout]")
        final_v = "[vout]"
    else:
        final_v = cur
    cmd = [exe, "-y", "-hide_banner", "-loglevel", "error", *inputs, "-filter_complex", ";".join(filt),
           "-map", final_v, "-map", "[aout]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(dest)]
    logger.info("[VideoStitch] Joining %d shot clip(s) in one pass (picture %dx%d at %.3f fps; transitions %s; clip lengths after trimming %s s; expected film length about %.2f s).",
                n, w, h, fps0, modes, [round(x, 2) for x in lens], total)
    return _run_ffmpeg(cmd)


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


# ------------------------------------------------------------------ AI-designed colour grade
# The AI designs a colour grade per video and sends it as the job param
# "color_grade" (an object of numbers). The numbers are validated against this
# whitelist, turned into an ffmpeg -vf chain and applied to the finished video on
# this computer. Nothing outside the whitelist ever reaches ffmpeg.

# field -> (lowest allowed, highest allowed, neutral value that needs no filter)
_GRADE_EQ_FIELDS: dict[str, tuple[float, float, float]] = {
    "brightness": (-0.5, 0.5, 0.0),
    "contrast": (0.5, 2.0, 1.0),
    "saturation": (0.0, 2.0, 1.0),
    "gamma": (0.5, 2.0, 1.0),
}
_GRADE_BALANCE_KEYS = ("shadows", "midtones", "highlights")
_GRADE_BALANCE_CODE = {"shadows": "s", "midtones": "m", "highlights": "h"}
_GRADE_CURVE_CHANNELS = ("r", "g", "b")
_GRADE_ALLOWED_KEYS = (
    "brightness", "contrast", "saturation", "gamma",
    "shadows", "midtones", "highlights", "curves", "grain", "vignette",
)
_GRADE_MAX_CURVE_POINTS = 12


def _grade_number(value: object, low: float, high: float, label: str) -> float | None:
    """A finite number clamped into [low, high], or None when it is not a number."""
    if isinstance(value, bool):
        logger.warning("[VideoGrade] Field '%s' expected a number between %g and %g, found %r - dropped.", label, low, high, value)
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        logger.warning("[VideoGrade] Field '%s' expected a number between %g and %g, found %r - dropped.", label, low, high, value)
        return None
    if number != number or number in (float("inf"), float("-inf")):
        logger.warning("[VideoGrade] Field '%s' expected a finite number between %g and %g, found %r - dropped.", label, low, high, value)
        return None
    clamped = min(high, max(low, number))
    if clamped != number:
        logger.warning("[VideoGrade] Field '%s' expected %g to %g, found %g - clamped to %g.", label, low, high, number, clamped)
    return clamped


def build_designed_grade_filter(grade: object) -> str:
    """Turn the AI's color_grade object into an ffmpeg -vf chain ('' when nothing usable).

    Only the whitelisted fields are read, every number is clamped to its range,
    and unknown keys are dropped with a log line.
    """
    if not isinstance(grade, dict) or not grade:
        logger.warning("[VideoGrade] color_grade expected a non-empty object of numbers, found %r - no grade applied.", grade)
        return ""
    for key in grade:
        if key not in _GRADE_ALLOWED_KEYS:
            logger.warning("[VideoGrade] Unknown color_grade key: expected one of %s, found %r - dropped.", ", ".join(_GRADE_ALLOWED_KEYS), key)
    parts: list[str] = []

    eq_terms: list[str] = []
    for name, (low, high, neutral) in _GRADE_EQ_FIELDS.items():
        if name not in grade:
            continue
        number = _grade_number(grade[name], low, high, name)
        if number is None or abs(number - neutral) < 1e-6:
            continue
        eq_terms.append(f"{name}={number:.4f}")
    if eq_terms:
        parts.append("eq=" + ":".join(eq_terms))

    balance_terms: list[str] = []
    for band in _GRADE_BALANCE_KEYS:
        if band not in grade:
            continue
        spec = grade[band]
        if not isinstance(spec, dict):
            logger.warning("[VideoGrade] Field '%s' expected an object with r, g and b numbers, found %r - dropped.", band, spec)
            continue
        for key in spec:
            if key not in ("r", "g", "b"):
                logger.warning("[VideoGrade] Field '%s' key expected one of r, g, b, found %r - dropped.", band, key)
        for channel in ("r", "g", "b"):
            if channel not in spec:
                continue
            number = _grade_number(spec[channel], -1.0, 1.0, f"{band}.{channel}")
            if number is None or abs(number) < 1e-6:
                continue
            balance_terms.append(f"{channel}{_GRADE_BALANCE_CODE[band]}={number:.4f}")
    if balance_terms:
        parts.append("colorbalance=" + ":".join(balance_terms))

    if "curves" in grade:
        spec = grade["curves"]
        curve_terms: list[str] = []
        if not isinstance(spec, dict):
            logger.warning("[VideoGrade] Field 'curves' expected an object keyed by r, g, b, found %r - dropped.", spec)
        else:
            for key in spec:
                if key not in _GRADE_CURVE_CHANNELS:
                    logger.warning("[VideoGrade] Field 'curves' key expected one of r, g, b, found %r - dropped.", key)
            for channel in _GRADE_CURVE_CHANNELS:
                points_raw = spec.get(channel)
                if points_raw is None:
                    continue
                points: dict[float, float] = {}
                if isinstance(points_raw, (list, tuple)):
                    for pair in list(points_raw)[:_GRADE_MAX_CURVE_POINTS]:
                        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                            logger.warning("[VideoGrade] Curve '%s' point expected [input, output], found %r - dropped.", channel, pair)
                            continue
                        x = _grade_number(pair[0], 0.0, 1.0, f"curves.{channel}.input")
                        y = _grade_number(pair[1], 0.0, 1.0, f"curves.{channel}.output")
                        if x is None or y is None:
                            continue
                        points[round(x, 4)] = round(y, 4)
                else:
                    logger.warning("[VideoGrade] Curve '%s' expected a list of [input, output] points, found %r - dropped.", channel, points_raw)
                if len(points) < 2:
                    if points_raw not in (None, [], ()):
                        logger.warning("[VideoGrade] Curve '%s' expected at least 2 usable points, found %d - dropped.", channel, len(points))
                    continue
                joined = " ".join(f"{x:g}/{y:g}" for x, y in sorted(points.items()))
                curve_terms.append(f"{channel}='{joined}'")
        if curve_terms:
            parts.append("curves=" + ":".join(curve_terms))

    if "grain" in grade:
        grain = _grade_number(grade["grain"], 0.0, 40.0, "grain")
        if grain is not None and grain >= 0.5:
            parts.append(f"noise=alls={grain:.1f}:allf=t+u")

    if "vignette" in grade:
        vig = _grade_number(grade["vignette"], 0.0, 1.0, "vignette")
        if vig is not None and vig > 0.01:
            angle = 1.5708 - vig * (1.5708 - 0.2)
            parts.append(f"vignette=angle={angle:.4f}")

    return ",".join(parts)


def _audio_levels(exe: str, path: Path) -> tuple[float | None, float | None]:
    """(mean dB, max dB) of a file's audio from ffmpeg's volumedetect, or (None, None)."""
    try:
        proc = subprocess.run([exe, "-hide_banner", "-i", str(path), "-vn", "-af", "volumedetect", "-f", "null", "-"],
                              capture_output=True, timeout=_STITCH_TIMEOUT_S, creationflags=_NO_WINDOW)
        txt = (proc.stderr or b"").decode("utf-8", "replace")
        mean = re.search(r"mean_volume:\s*(-?[\d.]+) dB", txt)
        peak = re.search(r"max_volume:\s*(-?[\d.]+) dB", txt)
        return (float(mean.group(1)) if mean else None, float(peak.group(1)) if peak else None)
    except Exception:
        return None, None


def _replace_with_retry(tmp: Path, src: Path) -> bool:
    """Swap tmp over src, tolerating a player/scanner that holds src open (Windows 'Access denied').
    Rename up to 8 times with 1 s waits, then copy tmp over src; if that fails too the original stays untouched. tmp never survives."""
    import os as _os, shutil as _sh, time as _t
    last = ""
    for attempt in range(1, 9):
        try:
            _os.replace(tmp, src)
            if attempt > 1:
                logger.info("[VideoStitch] Loudness swap for %s worked on attempt %d.", src.name, attempt)
            return True
        except OSError as exc:
            last = str(exc)
            logger.warning("[VideoStitch] Loudness swap for %s failed (%s) - attempt %d of 8, waiting 1 s.", src.name, exc, attempt)
            _t.sleep(1.0)
    try:
        _sh.copyfile(tmp, src)
        logger.warning("[VideoStitch] Loudness swap for %s kept failing (%s); COPIED the louder file over it instead.", src.name, last)
        tmp.unlink(missing_ok=True)
        return True
    except OSError as exc:
        logger.error("[VideoStitch] Loudness fix could not replace %s (rename failed: %s; copy failed: %s) - the original sound is kept, temp file removed.", src.name, last, exc)
        tmp.unlink(missing_ok=True)
        return False


def normalize_video_loudness(video_path: Path, target_lufs: float = -16.0) -> bool:
    """Bring a finished video's sound up to a normal listening level (about -16 LUFS), in place.

    The video models write very quiet sound (measured 2026-12-22: mean -47 to -61 dB). The picture is copied
    untouched; only the audio is re-encoded. A failure is logged and the original is kept - never fails a job."""
    src = Path(video_path)
    try:
        exe = ffmpeg_exe()
        if not exe or not src.is_file() or not _has_audio(exe, src):
            return False
        before = _audio_levels(exe, src)
        tmp = src.with_name(src.stem + "_loud.mp4")
        ok, detail = _run_ffmpeg([
            exe, "-y", "-hide_banner", "-i", str(src), "-map", "0:v", "-map", "0:a:0", "-c:v", "copy",
            "-af", f"loudnorm=I={target_lufs}:TP=-1.5:LRA=11", "-ar", "48000", "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart", str(tmp),
        ])
        if not ok or not tmp.is_file() or tmp.stat().st_size == 0:
            logger.warning("[VideoStitch] Loudness fix expected to write %s, found a failure (%s) - %s keeps its original sound level.", tmp.name, detail or "empty output", src.name)
            tmp.unlink(missing_ok=True)
            return False
        after = _audio_levels(exe, tmp)
        if not _replace_with_retry(tmp, src):
            return False
        logger.info("[VideoStitch] Loudness normalised to %.0f LUFS for %s: mean %s dB -> %s dB, peak %s dB -> %s dB.",
                    target_lufs, src.name, before[0], after[0], before[1], after[1])
        return True
    except Exception as exc:
        logger.warning("[VideoStitch] Loudness fix skipped for %s (%s) - original sound kept.", src.name, exc)
        return False


def apply_designed_grade(video_path: Path, grade: object) -> bool:
    """Apply the AI's color_grade to a finished video, in place.

    On success the graded video keeps the original file name (so the gallery,
    title sidecar and scene joining all see the graded video) and the original
    is kept beside it as '<stem>_ungraded.mp4'. On ANY failure the ungraded
    video stays as it was and False is returned - a grade never fails a job.
    """
    src = Path(video_path)
    try:
        chain = build_designed_grade_filter(grade)
        if not chain:
            logger.info("[VideoGrade] color_grade held no usable adjustment for %s - the video is delivered ungraded.", src.name)
            return False
        if not src.is_file():
            logger.warning("[VideoGrade] Grade source expected an existing file, found none at %s - delivered ungraded.", src)
            return False
        exe = ffmpeg_exe()
        if not exe:
            logger.warning("[VideoGrade] ffmpeg expected on this computer, found none - %s is delivered ungraded.", src.name)
            return False
        tmp = src.with_name(f"{src.stem}_gradetmp.mp4")
        cmd = [
            exe, "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(src),
            "-vf", chain,
            "-c:v", "libx264", "-preset", "fast", "-crf", "17",
            "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart",
            str(tmp),
        ]
        logger.info("[VideoGrade] Applying the designed colour grade to %s with filter chain: %s", src.name, chain)
        ok, detail = _run_ffmpeg(cmd)
        if not ok or not tmp.is_file() or tmp.stat().st_size <= 0:
            logger.error("[VideoGrade] ffmpeg expected to write the graded video, found a failure (%s) - %s is delivered ungraded.", detail or "empty output", src.name)
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            return False
        kept = src.with_name(f"{src.stem}_ungraded.mp4")
        idx = 2
        while kept.exists():
            kept = src.with_name(f"{src.stem}_ungraded_{idx}.mp4")
            idx += 1
        try:
            os.replace(src, kept)
            try:
                os.replace(tmp, src)
            except OSError:
                os.replace(kept, src)
                raise
        except OSError as exc:
            logger.error("[VideoGrade] Could not swap in the graded video for %s (%s) - delivered ungraded.", src.name, exc)
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            return False
        logger.info("[VideoGrade] Graded video delivered as %s; the original is kept as %s.", src.name, kept.name)
        return True
    except Exception as exc:
        logger.error("[VideoGrade] Unexpected grade failure for %s (%s) - delivered ungraded.", src.name, exc)
        return False

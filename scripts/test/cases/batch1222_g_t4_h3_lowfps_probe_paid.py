"""CASES: batch1222_g_t4_h3_lowfps_probe_paid

PAID, run LAST and ONLY on its own (ONE pod session). T4 = DATA FOR A DECISION, not a pass/fail on quality.
Question: does an H3 clip rendered with HALF the frames (about 12 fps worth for the same duration) and then RIFE x2 to 24 fps
save render time, and what does it cost in slow motion, audio sync and motion quality?
Steps (all through the app; the pair is queued with the app's own queue API - HARNESS ONLY, no app code changes):
  A  chat prompt (b1222_prompts.json key "h3short") -> the app's own default clip (gives the job's models/params, canvas, seed)
  B  baseline: A's params, full frames at 24 fps (frames snapped to 17k+5), no interpolation
  C  low fps:  same params and seed, about half the frames, interpolate x2 (+ the rife model from the model library)
Measured per clip: s/step and total render time (log + pod comfyui.log), duration vs requested (slow motion),
audio length vs video length (sync), frame-difference motion energy and its spread (judder), frames every 0.5 s + a contact sheet to LOOK at.
Needs: CRD_TEST_CASE_TIMEOUT_S=5400 CRD_TEST_CHECK_TIMEOUT_S=3000
Run:  .\\venv\\Scripts\\python.exe -u scripts\\test\\run.py batch1222_g_t4_h3_lowfps_probe_paid
"""
from __future__ import annotations

import copy
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import lf1222 as lf  # noqa: E402
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import ROOT, blog, log_lines  # noqa: E402

name = "batch1222_g_t4_h3_lowfps_probe_paid"
LABEL = "batch1222_g_"
KEY = "b1222g"
needs_app = True
case_timeout_s = 5400   # own caps: no manual CRD_TEST_*_TIMEOUT_S env vars needed
check_timeout_s = 3000
retry_once_on_inconclusive = False
allow_boot_rerace = True
SIZES = lf.SIZES


async def setup(harness: dict) -> None:
    await lf.paid_setup(harness, LABEL, KEY)


async def teardown(harness: dict) -> None:
    await lf.paid_teardown(harness, LABEL, KEY)


def snap_h3(n: float) -> int:
    k = max(0, round((n - 5) / 17.0))
    return int(17 * k + 5)


def motion_stats(path: Path) -> dict:
    """Mean/spread of the difference between consecutive frames (YAVG of a difference blend): motion energy and judder."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-vf", "scale=320:-1,tblend=all_mode=difference,signalstats,metadata=print:key=lavfi.signalstats.YAVG",
                        "-an", "-f", "null", "-"], capture_output=True, text=True).stderr
    v = [float(x) for x in re.findall(r"YAVG=([\d.]+)", r)]
    if len(v) < 3:
        return {"n": len(v)}
    return {"n": len(v), "mean": round(statistics.mean(v), 3), "std": round(statistics.pstdev(v), 3), "max": round(max(v), 3),
            "zero_frames": sum(1 for x in v if x < 0.05)}


def frames_every_half_second(label: str, tag: str, p: Path, dur: float) -> str:
    out = ROOT / "scripts" / "test" / "results" / "frames" / f"{label}{KEY}"
    out.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(p), "-vf", "fps=2,scale=320:-1,tile=5x2", "-frames:v", "1", str(out / f"{tag}_every_half_second.png")])
    return str(out / f"{tag}_every_half_second.png")


async def check_probe(harness: dict) -> dict:
    s = lf.st(harness, KEY)
    probs, notes = [], []
    # ---- A: the app's own clip through the chat
    ev = await lf.drive_run(harness, LABEL, KEY, s["prompts"]["h3short"], "h3short", 1500.0)
    s["ev"] = ev
    if ev.get("fast_fail"):
        return {"ok": False, "evidence": f"APP ISSUE - A failed: {ev['fast_fail']['cause']} | {ev['fast_fail']['line']}"}
    if ev.get("no_plan"):
        return {"ok": False, "evidence": "A: the AI produced no plan/card/job within 150 s"}
    rows_a = lf.timing_rows(ev["lines"])
    notes += lf.speed_notes(LABEL, "A(app default)", rows_a, s["t0"], ev.get("elapsed_s") or 0)
    jobs = [j for j in aflow.queue_jobs(harness) if (j.get("params") or {}).get("frames") and str(j.get("status")) in ("done", "completed", "finished", "success")]
    if not jobs:
        jobs = [j for j in aflow.queue_jobs(harness) if (j.get("params") or {}).get("frames")]
    if not jobs:
        return {"ok": False, "evidence": "no finished video job in the queue list to copy the params from; " + " || ".join(notes)}
    ja = jobs[-1]
    pa = copy.deepcopy(ja["params"])
    models = copy.deepcopy(ja["models"])
    notes.append(f"A job params: frames {pa.get('frames')} fps {pa.get('fps')} {pa.get('width')}x{pa.get('height')} seed {pa.get('seed')} interpolate {pa.get('interpolate')} upscale {pa.get('upscale')}")
    if (int(pa.get('width') or 0), int(pa.get('height') or 0)) != (2048, 1152):
        probs.append(f"A job canvas {pa.get('width')}x{pa.get('height')}, expected the FULL H3 canvas 2048x1152 (app default since 055a162)")
    notes.append("A clips: " + str([lf.fmt(lf.probe(p)) for p in lf.collect_media(harness, KEY)["finals"] + lf.collect_media(harness, KEY)["pieces"]]))
    if pa.get("seed") in (None, "", -1, "-1"):
        pa["seed"] = 123456789
    # ---- the controlled pair (same prompt, seed, canvas, models)
    secs_req = 4.0
    full = snap_h3(24 * secs_req)
    cands = [snap_h3(full / 2.0), max(5, snap_h3(full / 2.0) - 17), snap_h3(full / 2.0) + 17]
    half = min(cands, key=lambda f: abs(2 * f - full))
    rife = None
    try:
        from backend.recipe_library import load_library
        for nm, rec in (load_library().get("models") or {}).items():
            if isinstance(rec, dict) and str(rec.get("type") or "").lower() == "frame_interpolation" and str(rec.get("url") or "").startswith("http"):
                if str(nm).lower() == "rife_v4.26.safetensors" or rife is None:
                    rife = {"type": "frame_interpolation", "filename": str(nm), "url": str(rec["url"]), "size_mb": float(rec.get("size_mb") or 0)}
    except Exception as exc:  # noqa: BLE001
        notes.append(f"rife lookup failed: {exc}")
    if not rife:
        return {"ok": False, "evidence": "no frame-interpolation (rife) model with a download link in the model library - cannot queue C; " + " || ".join(notes)}
    notes.append(f"pair: baseline {full} frames at 24 fps ({full/24:.2f} s); low {half} frames x2 interpolation = {2*half} frames ({2*half/24:.2f} s); requested {secs_req} s; rife {rife['filename']}")
    results = {}
    for tag, frames, interp, extra_models in (("B_baseline_24fps", full, 1, []), ("C_lowfps_x2", half, 2, [rife])):
        p = copy.deepcopy(pa)
        p.update({"frames": frames, "fps": 24, "seed": pa["seed"], "interpolate": interp, "scene_group": "", "scene_index": 0})
        p.pop("scene_group", None)
        p.pop("scene_index", None)
        ms = [m for m in copy.deepcopy(models) if str(m.get("type") or "").lower() != "frame_interpolation"] + copy.deepcopy(extra_models)
        i0 = len(log_lines(harness))
        t0 = time.time()
        r = harness["http_post"]("/api/queue", {"models": ms, "params": p, "source": "user"}, timeout=60.0)
        notes.append(f"{tag}: queued -> {str(r)[:160]}")
        s.setdefault("shots_done", []).append(await lf.shots(harness, LABEL, f"{tag}_queued"))
        w = await lf.wait_jobs(harness, LABEL, KEY, tag, i0, 1500.0, appear_s=120.0)
        if lf.wait_failed_text(w):
            probs.append(f"{tag}: {lf.wait_failed_text(w)}")
            continue
        rows = lf.timing_rows(w.get("lines", []))
        notes += lf.speed_notes(LABEL, tag, rows, t0, time.time() - t0)
        done = [j for j in aflow.queue_jobs(harness) if str(j.get("status")) in ("done", "completed", "finished", "success") and (j.get("params") or {}).get("frames") == frames
                and int((j.get("params") or {}).get("interpolate") or 1) == interp]
        files = [f for j in done[-1:] for f in (j.get("output_files") or []) if str(f).lower().endswith(".mp4")]
        files = [f for f in files if "ungraded" not in f]
        if not files:
            probs.append(f"{tag}: finished but no .mp4 in the job's output files")
            continue
        pth = Path(files[-1])
        d = lf.probe(pth)
        m = motion_stats(pth)
        sheet = frames_every_half_second(LABEL, tag, pth, d["dur"])
        results[tag] = {"d": d, "rows": rows, "m": m, "wall": time.time() - t0}
        notes.append(f"{tag}: {lf.fmt(d)}; motion {m}; frames sheet {sheet}")
        s.setdefault("shots_done", []).append(await lf.shots(harness, LABEL, f"{tag}_done"))
    if len(results) == 2:
        b, c = results["B_baseline_24fps"], results["C_lowfps_x2"]
        rb = sum(x["secs"] for x in b["rows"])
        rc = sum(x["secs"] for x in c["rows"])
        sb = [x["s_step"] for x in b["rows"]]
        sc = [x["s_step"] for x in c["rows"]]
        notes.append(f"DECISION DATA: render time baseline {rb:.0f} s vs low-fps {rc:.0f} s -> {100*(rc-rb)/rb if rb else 0:+.0f}% ; s/step {sb} vs {sc}; wall (incl. interpolation/upscale/save) {b['wall']:.0f} s vs {c['wall']:.0f} s")
        db, dc = b["d"], c["d"]
        notes.append(f"SLOW MOTION: duration baseline {db['dur']:.2f} s (frames/24 = {full/24:.2f}) vs low-fps {dc['dur']:.2f} s (2*half/24 = {2*half/24:.2f}); ratio {dc['dur']/db['dur'] if db['dur'] else 0:.2f} (1.00 = same speed)")
        if db.get("audio") or dc.get("audio"):
            notes.append(f"AUDIO SYNC: baseline audio {db.get('a_len', 0):.2f}s vs video {db.get('v_len', 0):.2f}s; low-fps audio {dc.get('a_len', 0):.2f}s vs video {dc.get('v_len', 0):.2f}s "
                         f"(H3 audio length follows the frame count: a gap means the sound ends early or is stretched)")
        mb, mc = b["m"], c["m"]
        notes.append(f"MOTION: frame-difference mean baseline {mb.get('mean')} vs low-fps {mc.get('mean')}; spread (std) {mb.get('std')} vs {mc.get('std')}; "
                     f"duplicate/frozen frames {mb.get('zero_frames')} vs {mc.get('zero_frames')} (more frozen frames or higher spread = judder). LOOK at the *_every_half_second.png sheets.")
        try:
            import live  # noqa: PLC0415
            live.add_note(f"[{LABEL}] T4 decision data: render {rb:.0f}s vs {rc:.0f}s; duration ratio {dc['dur']/db['dur'] if db['dur'] else 0:.2f}; motion {mb} vs {mc}")
        except Exception:  # noqa: BLE001
            pass
    else:
        probs.append("one of the two probe clips did not finish - no comparison")
    return {"ok": not probs, "evidence": ("PROBLEMS: " + "; ".join(probs) + " || " if probs else "") + " || ".join(notes)}


checks = [{"name": f"{LABEL} T4 H3 low-fps probe: half frames + RIFE x2 vs 24 fps (data for a decision)", "fn": check_probe}]

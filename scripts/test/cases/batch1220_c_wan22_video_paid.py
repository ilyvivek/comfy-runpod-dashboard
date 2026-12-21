"""CASES: batch1220_c_wan22_video_paid

PAID live pod check for Wan 2.2 A14B I2V (4-step LightX2V) against a baseline
MiniMax H3 clip from dist/outputs/2026-12-20/.
  1. check_wan22_pod_launch_and_boot: extract Frame 0 from newest H3 MP4, save as
     reference image, enqueue ONE Wan 2.2 A14B I2V job (49 frames, 16 fps, 832x480,
     4 steps, cfg=1.0, euler/simple), launch RunPod pod and wait for ComfyUI ready.
  2. check_wan22_generate_and_frames: wait for job completion, verify non-empty MP4,
     screenshot finished Wan 2.2 video in Gallery viewer (1920x1080 + 2560x1440),
     and extract 3 frames (0.1s, 50%, 90%) from BOTH Wan 2.2 and H3 MP4s into
     scripts/test/results/wan_vs_h3_frames/ for visual comparison.

Run ONLY after free cases pass:
  .\\venv\\Scripts\\python.exe -u scripts\\test\\run.py batch1220_c_wan22_video_paid
"""
from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import ROOT, blog, log_lines  # noqa: E402

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

name = "batch1220_c_wan22_video_paid"
LABEL = "batch1220_c"
needs_app = True
retry_once_on_inconclusive = False
SIZES = [(1920, 1080), (2560, 1440)]
FRAMES_DIR = ROOT / "scripts" / "test" / "results" / "wan_vs_h3_frames"

WAN_HIGH = "wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors"
WAN_LOW = "wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors"
WAN_ENC = "umt5_xxl_fp8_e4m3fn_scaled.safetensors"
WAN_VAE = "wan_2.1_vae.safetensors"
WAN_LORA_H = "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors"
WAN_LORA_L = "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors"


def _s(h: dict) -> dict:
    return h.setdefault("b1220c", {})


def _lib_model(fn: str, strength: float | None = None) -> dict:
    from backend.default_models import load_library

    e = (load_library().get("models") or {}).get(fn)
    if not isinstance(e, dict) or not e.get("url"):
        raise RuntimeError(f"model {fn} has no URL in library")
    m = {"filename": fn, "type": e.get("type") or "checkpoints", "url": e["url"]}
    if strength is not None:
        m["strength"] = strength
    return m


def _probe_duration_s(mp4_path: Path) -> float:
    import re
    from backend.video_stitch import ffmpeg_exe

    exe = ffmpeg_exe()
    if not exe:
        return 3.0
    try:
        r = subprocess.run([exe, "-i", str(mp4_path)], capture_output=True, text=True, timeout=15)
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", r.stderr or "")
        if m:
            d = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
            if d > 0:
                return d
    except Exception:
        pass
    return 3.0


async def _ensure_offline(h: dict, reason: str) -> None:
    try:
        await asyncio.wait_for(asyncio.to_thread(h["terminate_pod"]), timeout=30.0)
    except Exception as exc:
        blog(LABEL, f"terminate_pod ({reason}) note: {exc}")
    try:
        await aflow.step_wait_pod_gone(h, LABEL, timeout_s=180.0)
    except Exception as exc:
        blog(LABEL, f"wait pod gone ({reason}) note: {exc}")
    try:
        blog(LABEL, f"rest_kill ({reason}): " + await asyncio.wait_for(asyncio.to_thread(aflow.rest_kill_all_pods), timeout=60.0))
    except Exception as exc:
        blog(LABEL, f"rest_kill ({reason}) note: {exc}")


async def setup(harness: dict) -> None:
    s = _s(harness)
    prov = harness["http_get"]("/api/settings/compute-provider") or {}
    s["orig_provider"] = str(prov.get("selected") or "modal")
    s["orig_parked"] = harness["http_get"]("/api/pods/parked") or {}
    harness["http_post"]("/api/settings/compute-provider", {"provider": "runpod_pod"})
    harness["http_post"]("/api/pods/parked/settings", {"park_enabled": False, "keep_warm_enabled": False, "keep_warm_minutes": 5, "parked_idle_terminate_minutes": 60})
    harness["http_post"]("/api/queue/auto-terminate", {"enabled": False})
    blog(LABEL, f"setup: orig_provider={s['orig_provider']}; provider=runpod_pod; parking off; auto-terminate off")


async def teardown(harness: dict) -> None:
    s = _s(harness)
    try:
        await _ensure_offline(harness, "teardown")
        for path in ("/api/pods/parked/terminate-all", "/api/pods/terminate-all"):
            try:
                harness["http_post"](path, {}, timeout=60.0)
            except Exception:
                pass
        orig = (s.get("orig_parked") or {}).get("settings") or {}
        if orig:
            harness["http_post"]("/api/pods/parked/settings", orig)
        harness["http_post"]("/api/queue/auto-terminate", {"enabled": True})
        harness["http_post"]("/api/settings/compute-provider", {"provider": s.get("orig_provider") or "modal"})
        try:
            harness["http_post"]("/api/queue/clear", {})
        except Exception:
            pass
    finally:
        ref = s.get("ref_name")
        if ref:
            p = ROOT / "dist" / "reference_images" / ref
            if p.is_file():
                try:
                    p.unlink()
                except Exception:
                    pass


async def check_wan22_pod_launch_and_boot(harness: dict) -> dict:
    from backend.reference_images import save_reference_image
    from backend.video_stitch import extract_video_frame

    s = _s(harness)
    out_dir = ROOT / "dist" / "outputs" / "2026-12-20"
    mp4s = sorted(out_dir.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not mp4s:
        return {"ok": False, "evidence": f"no baseline .mp4 found in {out_dir}"}
    baseline = mp4s[0]
    s["baseline_mp4"] = str(baseline)

    png_bytes = extract_video_frame(baseline, 0.0)
    if not png_bytes or not png_bytes.startswith(b"\x89PNG"):
        return {"ok": False, "evidence": f"failed to extract Frame 0 from {baseline.name}"}
    ref_name = save_reference_image(png_bytes, f"wan22_base_{baseline.stem}.png")
    if not ref_name:
        return {"ok": False, "evidence": "save_reference_image returned empty"}
    s["ref_name"] = ref_name

    # Clear queue before enqueueing
    try:
        for j in (harness["http_get"]("/api/queue") or {}).get("jobs") or []:
            if j.get("status") in ("pending", "preparing", "generating"):
                harness["http_post"](f"/api/queue/{j['job_id']}/cancel", {})
        harness["http_post"]("/api/queue/clear", {})
    except Exception:
        pass

    models = [
        _lib_model(WAN_HIGH),
        _lib_model(WAN_LOW),
        _lib_model(WAN_ENC),
        _lib_model(WAN_VAE),
        _lib_model(WAN_LORA_H, 1.0),
        _lib_model(WAN_LORA_L, 1.0),
    ]
    params = {
        "prompt": "She breathes softly and shifts slightly in warm natural light, subtle realistic skin, hair, and fabric motion, steady handheld 35mm cinema camera.",
        "negative_prompt": "blurry, deformed, plastic skin, unnatural motion, jitter, artifacts, watermark, text",
        "steps": 4,
        "cfg": 1.0,
        "sampler": "euler",
        "scheduler": "simple",
        "width": 832,
        "height": 480,
        "seed": 122026,
        "frames": 49,
        "fps": 16,
    }
    res = harness["http_post"]("/api/queue", {"source": "user", "models": models, "params": params, "workflow": "", "reference_image": ref_name}) or {}
    if not res.get("ok") or not res.get("job_id"):
        return {"ok": False, "evidence": f"enqueue Wan 2.2 failed: {res}"}
    s["job_id"] = str(res["job_id"])
    s["start_idx"] = len(log_lines(harness))

    t0 = time.time()
    lres = harness["http_post"]("/api/studio/launch-pod", {"models": models, "custom_nodes": [], "container_disk_gb": 120, "use_default_models": False}, timeout=600) or {}
    if not lres.get("ok"):
        return {"ok": False, "evidence": f"launch-pod failed: {str(lres)[:250]}"}

    deadline = t0 + 340
    pod: dict = {}
    while time.time() < deadline:
        pod = harness["http_get"]("/api/pod/status") or {}
        if str(pod.get("status")) == "error":
            return {"ok": False, "evidence": f"pod error: {pod.get('error')}"}
        if str(pod.get("status")) == "running" and pod.get("comfy_ready"):
            break
        await asyncio.sleep(4.0)

    if str(pod.get("status")) != "running" or not pod.get("comfy_ready"):
        return {"ok": False, "evidence": f"pod did not reach comfy_ready in time: {pod}"}

    s["pod_info"] = {"gpu": pod.get("gpu_label") or pod.get("gpu_id"), "pod_id": pod.get("pod_id"), "boot_s": round(time.time() - t0, 1)}
    return {"ok": True, "evidence": f"baseline={baseline.name}, ref={ref_name}, job={s['job_id']}, pod={s['pod_info']}"}


async def check_wan22_generate_and_frames(harness: dict) -> dict:
    from backend.video_stitch import extract_video_frame

    s = _s(harness)
    jid = s.get("job_id")
    if not jid:
        return {"ok": False, "evidence": "no job_id from launch check"}

    t0 = time.time()
    job: dict = {}
    while time.time() - t0 < 340:
        jobs = {str(j.get("job_id")): j for j in ((harness["http_get"]("/api/queue") or {}).get("jobs") or [])}
        job = jobs.get(jid) or {}
        st = str(job.get("status") or "")
        if st in ("done", "failed", "cancelled"):
            break
        pod = harness["http_get"]("/api/pod/status") or {}
        if str(pod.get("status")) in ("offline", "error"):
            return {"ok": False, "evidence": f"pod went {pod.get('status')}: {pod.get('error')}"}
        await asyncio.sleep(4.0)

    if str(job.get("status")) != "done" or not job.get("output_files"):
        return {"ok": False, "evidence": f"Wan 2.2 job did not finish cleanly: status={job.get('status')}, err={job.get('error')}"}

    out_rel = str(job["output_files"][0])
    # Resolve output file under dist/outputs
    wan_mp4 = ROOT / "dist" / "outputs" / out_rel
    if not wan_mp4.is_file():
        # fallback: search by filename
        matches = list((ROOT / "dist" / "outputs").rglob(Path(out_rel).name))
        if not matches:
            return {"ok": False, "evidence": f"output file missing on disk: {out_rel}"}
        wan_mp4 = matches[0]
    if wan_mp4.stat().st_size < 5000:
        return {"ok": False, "evidence": f"output MP4 too small: {wan_mp4} ({wan_mp4.stat().st_size} B)"}

    # Open in Gallery viewer & screenshot at both sizes (when driver is attached)
    page = (harness.get("driver") or None) and harness["driver"].page
    if page is not None:
        await page.evaluate("() => { if (window.AH && !window.AH.isOn()) window.AH.setLook(true, 'harness'); }")
        date_part = wan_mp4.parent.name
        name_part = wan_mp4.name
        for w, hh in SIZES:
            await page.set_viewport_size({"width": w, "height": hh})
            await asyncio.sleep(0.5)
            await page.evaluate("([n, d]) => window.AHG.openViewerWithList([{name: n, date: d}], 0)", [name_part, date_part])
            for _ in range(30):
                await asyncio.sleep(0.25)
                ok_v = await page.evaluate("() => { const v = document.getElementById('ah-v-video'); return !!(v && v.duration > 0); }")
                if ok_v:
                    break
            await asyncio.sleep(0.5)
            await harness["driver"].screenshot(f"{LABEL}_wan22_viewer_{w}x{hh}")

    # Extract 3 frames (0.1s, 50%, 90%) from BOTH Wan 2.2 and baseline H3
    FRAMES_DIR.mkdir(parents=True, exist_ok=True)
    h3_mp4 = Path(s["baseline_mp4"])
    extracted = []
    for tag, mp4 in [("wan22", wan_mp4), ("h3", h3_mp4)]:
        dur = _probe_duration_s(mp4)
        pts = [("start", 0.1), ("mid", round(dur * 0.50, 3)), ("end", round(dur * 0.90, 3))]
        for label_pt, ts in pts:
            png = extract_video_frame(mp4, ts)
            if not png or not png.startswith(b"\x89PNG"):
                return {"ok": False, "evidence": f"frame extract failed for {tag} {label_pt} ({ts}s)"}
            out_png = FRAMES_DIR / f"{tag}_{label_pt}.png"
            out_png.write_bytes(png)
            extracted.append(out_png.name)

    return {
        "ok": True,
        "evidence": f"wan22={wan_mp4.name} ({wan_mp4.stat().st_size} B); h3={h3_mp4.name}; extracted={extracted}",
    }


checks = [
    {"name": "Wan 2.2 A14B pod launch & boot", "fn": check_wan22_pod_launch_and_boot},
    {"name": "Wan 2.2 A14B generate + viewer screenshots + Wan vs H3 frames", "fn": check_wan22_generate_and_frames},
]

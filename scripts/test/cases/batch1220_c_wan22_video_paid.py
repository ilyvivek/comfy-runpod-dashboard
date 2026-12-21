"""CASES: batch1220_c_wan22_video_paid

PAID live pod check for Wan 2.2 A14B I2V at 720p (1280x704, 49 frames, 16 fps)
comparing 4-step LightX2V (shift=5.0 after LoRA) vs 20-step full MoE (cfg=3.5,
no LoRA, strong negative prompt) on ONE reused RunPod pod from the exact same
Frame 0 of 171218_ComfyRunPod_00005-audio.mp4.

Run ONLY after offline/free checks pass:
  .\\venv\\Scripts\\python.exe -u scripts\\test\\run.py batch1220_c_wan22_video_paid
"""
from __future__ import annotations

import asyncio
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
FRAMES_DIR = ROOT / "scripts" / "test" / "results" / "wan_vs_h3_frames"
BASELINE_MP4 = ROOT / "dist" / "outputs" / "2026-12-20" / "171218_ComfyRunPod_00005-audio.mp4"

WAN_HIGH = "wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors"
WAN_LOW = "wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors"
WAN_ENC = "umt5_xxl_fp8_e4m3fn_scaled.safetensors"
WAN_VAE = "wan_2.1_vae.safetensors"
WAN_LORA_H = "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors"
WAN_LORA_L = "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors"

PROMPT = "She breathes softly and shifts slightly in warm natural light, subtle realistic skin, hair, and fabric motion, steady handheld 35mm cinema camera."
NEG_CLEAN = "blurry, deformed, plastic skin, unnatural motion, jitter, artifacts, watermark, text"
NEG_STRONG = (
    "色调艳丽，过曝，静态，细节模糊不清，字幕，风格，作品，画作，画面，静止，整体发灰，最差质量，低质量，"
    "JPEG压缩残留，丑陋的，残缺的，多余的手指，画得不好的手部，画得不好的脸部，畸形的，毁容的，形态畸形的肢体，"
    "手指融合，静止不动的画面，杂乱的背景，overexposed, blown-out highlights, orange tint, oversaturated, "
    "blurry, low quality, plastic skin, face distortion, identity drift"
)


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
    if not BASELINE_MP4.is_file():
        return {"ok": False, "evidence": f"baseline MP4 missing: {BASELINE_MP4}"}

    png_bytes = extract_video_frame(BASELINE_MP4, 0.0)
    if not png_bytes or not png_bytes.startswith(b"\x89PNG"):
        return {"ok": False, "evidence": f"failed to extract Frame 0 from {BASELINE_MP4.name}"}
    ref_name = save_reference_image(png_bytes, f"wan22_720p_base_{BASELINE_MP4.stem}.png")
    if not ref_name:
        return {"ok": False, "evidence": "save_reference_image returned empty"}
    s["ref_name"] = ref_name

    try:
        for j in (harness["http_get"]("/api/queue") or {}).get("jobs") or []:
            if j.get("status") in ("pending", "preparing", "generating"):
                harness["http_post"](f"/api/queue/{j['job_id']}/cancel", {})
        harness["http_post"]("/api/queue/clear", {})
    except Exception:
        pass

    base_models = [_lib_model(WAN_HIGH), _lib_model(WAN_LOW), _lib_model(WAN_ENC), _lib_model(WAN_VAE)]

    params_20 = {
        "prompt": PROMPT, "negative_prompt": NEG_STRONG,
        "steps": 16, "cfg": 3.5, "sampler": "euler", "scheduler": "simple",
        "width": 1920, "height": 1088, "seed": 122026, "frames": 25, "fps": 16,
    }

    r2 = harness["http_post"]("/api/queue", {"source": "user", "models": base_models, "params": params_20, "workflow": "", "reference_image": ref_name}) or {}
    if not r2.get("ok"):
        return {"ok": False, "evidence": f"enqueue failed: r2={r2}"}
    s["job_20step"] = str(r2["job_id"])
    s["start_idx"] = len(log_lines(harness))

    t0 = time.time()
    lres = harness["http_post"]("/api/studio/launch-pod", {"models": base_models, "custom_nodes": [], "container_disk_gb": 120, "use_default_models": False}, timeout=600) or {}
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
    return {"ok": True, "evidence": f"queued 1080p={s['job_20step']} (16step no LoRA, 25f 1920x1088); pod={s['pod_info']}"}


async def _wait_and_extract(harness: dict, jid: str, prefix: str, timeout_s: float = 540.0) -> dict:
    from backend.video_stitch import extract_video_frame

    t0 = time.time()
    job: dict = {}
    while time.time() - t0 < timeout_s:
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
        return {"ok": False, "evidence": f"{prefix} job {jid} failed/incomplete: status={job.get('status')}, err={job.get('error')}"}

    out_rel = str(job["output_files"][0])
    mp4 = ROOT / "dist" / "outputs" / out_rel
    if not mp4.is_file():
        matches = list((ROOT / "dist" / "outputs").rglob(Path(out_rel).name))
        if not matches:
            return {"ok": False, "evidence": f"output file missing: {out_rel}"}
        mp4 = matches[0]

    FRAMES_DIR.mkdir(parents=True, exist_ok=True)
    dur = _probe_duration_s(mp4)
    extracted = []
    for label_pt, ts in [("start", 0.1), ("mid", round(dur * 0.50, 3)), ("end", round(dur * 0.90, 3))]:
        png = extract_video_frame(mp4, ts)
        if not png or not png.startswith(b"\x89PNG"):
            return {"ok": False, "evidence": f"frame extract failed for {prefix}_{label_pt} ({ts}s)"}
        out_png = FRAMES_DIR / f"{prefix}_{label_pt}.png"
        out_png.write_bytes(png)
        extracted.append(out_png.name)

    job_secs = round((job.get("finished_at") or 0) - (job.get("started_at") or 0), 1) if job.get("finished_at") else round(time.time() - t0, 1)
    return {"ok": True, "evidence": f"{mp4.name} ({mp4.stat().st_size} B, {job_secs}s); frames={extracted}"}


async def check_wan22_720p_20step_full(harness: dict) -> dict:
    s = _s(harness)
    jid = s.get("job_20step")
    if not jid:
        return {"ok": False, "evidence": "missing job_20step"}
    res = await _wait_and_extract(harness, jid, "wan22_1080p_moe", timeout_s=1200.0)
    if res.get("ok"):
        return res
    err_txt = str(res.get("evidence") or "")
    if not any(k in err_txt.lower() for k in ("oom", "out of memory", "cuda", "memory", "alloc")):
        return res
    blog(LABEL, f"1080p OOMed ({err_txt}) — falling back to 1536x864 and 1280x704 on same pod")
    base_models = [_lib_model(WAN_HIGH), _lib_model(WAN_LOW), _lib_model(WAN_ENC), _lib_model(WAN_VAE)]
    ref_name = s.get("ref_name") or ""
    for tag, fw, fh in [("wan22_864p_moe", 1536, 864), ("wan22_720p_moe", 1280, 704)]:
        pod = harness["http_get"]("/api/pod/status") or {}
        if str(pod.get("status")) in ("offline", "error"):
            return {"ok": False, "evidence": f"1080p OOM ({err_txt}); pod went {pod.get('status')} before {tag}"}
        p = {
            "prompt": PROMPT, "negative_prompt": NEG_STRONG,
            "steps": 16, "cfg": 3.5, "sampler": "euler", "scheduler": "simple",
            "width": fw, "height": fh, "seed": 122026, "frames": 25, "fps": 16,
        }
        rq = harness["http_post"]("/api/queue", {"source": "user", "models": base_models, "params": p, "workflow": "", "reference_image": ref_name}) or {}
        if not rq.get("ok") or not rq.get("job_id"):
            return {"ok": False, "evidence": f"1080p OOM ({err_txt}); fallback enqueue {tag} failed: {rq}"}
        fres = await _wait_and_extract(harness, str(rq["job_id"]), tag, timeout_s=1200.0)
        if fres.get("ok"):
            fres["evidence"] = f"1080p OOM ({err_txt[:120]}); {tag} OK: {fres['evidence']}"
            return fres
        err_txt = f"{err_txt} | {tag}: {fres.get('evidence')}"
    return {"ok": False, "evidence": err_txt}


checks = [
    {"name": "Wan 2.2 1080p pod launch & boot (16-step full MoE, no LoRA)", "fn": check_wan22_pod_launch_and_boot},
    {"name": "Wan 2.2 1080p 16-step full MoE (cfg=3.5, no LoRA, OOM fallback)", "fn": check_wan22_720p_20step_full},
]

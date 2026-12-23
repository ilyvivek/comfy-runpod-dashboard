"""CASES: batch1220_a_h3_video_compare_paid

PAID comparison of MiniMax H3 video settings (speed, cost, quality) on ONE pod session (2026-12-19).
Pure API case (no UI): it queues every clip through POST /api/queue, launches ONE pod, and waits for each
clip in its own check. The prompts live in scripts/test/results/h3_compare_prompts.json (explicit, NOT committed).

Matrix (73 frames = 17k+5 grid, 24 fps, cfg 1.0, res_multistep / simple):
  A 1344x768 int8_convrot 8 steps          B 1344x768 fp8 8 steps
  C 1344x768 fp8 8 steps + 8-step LoRA     D 1344x768 fp8 4 steps + 4-step LoRA
  E 2048x1152 fp8 8 steps                  F 2048x1152 fp8 4 steps + 4-step LoRA
  G 864x480 fp8 4 steps + 4-step LoRA
Prompt 1: all of B,D,F,C,E,G,A (this queue order; A last so its int8 file downloads while the others render).
Prompt 2: B, D, F.

Needs long caps + slow-boot opt-in:  CRD_TEST_CASE_TIMEOUT_S=7200  CRD_TEST_CHECK_TIMEOUT_S=1500  CRD_TEST_ALLOW_SLOW_BOOT=1
Run:  .\\venv\\Scripts\\python.exe -u scripts\\test\\run.py batch1220_a_h3_video_compare_paid
Results: scripts/test/results/h3_compare_results.json (+ per-clip evidence lines in last-run.txt).
"""
from __future__ import annotations

import asyncio
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import ROOT, blog, lines_since, log_lines  # noqa: E402

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

name = "batch1220_a_h3_video_compare_paid"
LABEL = "batch1220_a"
retry_once_on_inconclusive = False

RESULTS = ROOT / "scripts" / "test" / "results"
PROMPTS_FILE = RESULTS / "h3_compare_prompts.json"
OUT_FILE = RESULTS / "h3_compare_results.json"

CKPT_FP8 = "minimax_h3_fl2va_pruned_fp8_scaled.safetensors"
CKPT_INT8 = "minimax_h3_fl2va_pruned_int8_convrot.safetensors"
ENC = "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"
VVAE = "minimax_h3_video_vae_fp16.safetensors"
AVAE = "minimax_h3_audio_vae_fp32.safetensors"
LORA4 = "minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors"
LORA8 = "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors"
FRAMES = 73

# tag, prompt key, ckpt, lora, steps, width, height
PLAN = [
    ("P1-B", "p1", CKPT_FP8, None, 8, 1344, 768),
    ("P1-D", "p1", CKPT_FP8, LORA4, 4, 1344, 768),
    ("P1-F", "p1", CKPT_FP8, LORA4, 4, 2048, 1152),
    ("P1-C", "p1", CKPT_FP8, LORA8, 8, 1344, 768),
    ("P1-E", "p1", CKPT_FP8, None, 8, 2048, 1152),
    ("P1-G", "p1", CKPT_FP8, LORA4, 4, 864, 480),
    ("P1-A", "p1", CKPT_INT8, None, 8, 1344, 768),
    ("P2-B", "p2", CKPT_FP8, None, 8, 1344, 768),
    ("P2-D", "p2", CKPT_FP8, LORA4, 4, 1344, 768),
    ("P2-F", "p2", CKPT_FP8, LORA4, 4, 2048, 1152),
]

import os  # noqa: E402
_ONLY = [t.strip() for t in os.getenv("CRD_H3_ONLY", "").split(",") if t.strip()]  # e.g. "P2" re-runs only the prompt-2 clips
if _ONLY:
    PLAN = [row for row in PLAN if any(row[0].startswith(o) or row[0] == o for o in _ONLY)]


def _s(h: dict) -> dict:
    return h.setdefault("b1220a", {})


def _save(h: dict) -> None:
    s = _s(h)
    OUT_FILE.write_text(json.dumps({"pod": s.get("pod"), "clips": s.get("clips"), "t0": s.get("t0")}, indent=2), encoding="utf-8")


def _lib_model(fn: str, strength: float | None = None) -> dict:
    from backend.default_models import load_library
    e = (load_library().get("models") or {}).get(fn)
    if not isinstance(e, dict) or not e.get("url"):
        raise RuntimeError(f"model {fn} has no URL in the app's library (never inventing one)")
    m = {"filename": fn, "type": e.get("type") or "checkpoints", "url": e["url"]}
    if strength is not None:
        m["strength"] = strength
    return m


def _job_models(ckpt: str, lora: str | None) -> list[dict]:
    ms = [_lib_model(ckpt), _lib_model(ENC), _lib_model(VVAE), _lib_model(AVAE)]
    if lora:
        ms.append(_lib_model(lora, 1.0))
    return ms


async def _ensure_offline(h: dict, reason: str) -> None:
    try:
        await asyncio.wait_for(asyncio.to_thread(h["terminate_pod"]), timeout=90.0)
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
    s["t0"] = time.time()
    s["clips"] = {}
    prov = harness["http_get"]("/api/settings/compute-provider") or {}
    s["orig_provider"] = str(prov.get("selected") or "modal")
    s["orig_parked"] = harness["http_get"]("/api/pods/parked") or {}
    harness["http_post"]("/api/settings/compute-provider", {"provider": "runpod_pod"})
    harness["http_post"]("/api/pods/parked/settings", {"park_enabled": False, "keep_warm_enabled": False, "keep_warm_minutes": 5, "parked_idle_terminate_minutes": 60})
    harness["http_post"]("/api/queue/auto-terminate", {"enabled": False})
    s["prompts"] = json.loads(PROMPTS_FILE.read_text(encoding="utf-8"))
    blog(LABEL, f"setup: orig_provider={s['orig_provider']}; provider set to runpod_pod; parking off; auto-terminate off")


async def teardown(harness: dict) -> None:
    s = _s(harness)
    try:
        await _ensure_offline(harness, "teardown")
        for path in (("/api/pods/parked/terminate-all", "/api/pods/terminate-all") if os.environ.get("CRD_HARNESS_END_OF_RUN") == "1" else ()):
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
        try:
            _save(harness)
        except Exception:
            pass


async def check_queue_and_launch(harness: dict) -> dict:
    s = _s(harness)
    try:
        for j in (harness["http_get"]("/api/queue") or {}).get("jobs") or []:
            if j.get("status") in ("pending", "preparing", "generating"):
                harness["http_post"](f"/api/queue/{j['job_id']}/cancel", {})
        harness["http_post"]("/api/queue/clear", {})
    except Exception:
        pass
    ids: dict[str, str] = {}
    for tag, pk, ckpt, lora, steps, w, hh in PLAN:
        p = s["prompts"][pk]
        params = {"prompt": p["prompt"], "negative_prompt": "", "steps": steps, "cfg": 1.0,
                  "sampler": "res_multistep", "scheduler": "simple", "width": w, "height": hh,
                  "seed": int(p["seed"]), "frames": FRAMES, "fps": 24}
        res = harness["http_post"]("/api/queue", {"source": "user", "models": _job_models(ckpt, lora), "params": params, "workflow": ""}) or {}
        if not res.get("ok") or not res.get("job_id"):
            return {"ok": False, "evidence": f"enqueue {tag} failed: {res}"}
        ids[tag] = str(res["job_id"])
        s["clips"][tag] = {"job_id": ids[tag], "ckpt": ckpt, "lora": lora or "none", "steps": steps, "w": w, "h": hh, "seed": p["seed"], "frames_asked": FRAMES}
    s["ids"] = ids
    # the pod boots with the shared fp8 set (the int8 checkpoint and the 8-step LoRA are downloaded live by the queue)
    boot = [_lib_model(CKPT_FP8), _lib_model(ENC), _lib_model(VVAE), _lib_model(AVAE), _lib_model(LORA4, 1.0), _lib_model(LORA8, 1.0)]
    s["start_idx"] = len(log_lines(harness))
    t_launch = time.time()
    lres = harness["http_post"]("/api/studio/launch-pod", {"models": boot, "custom_nodes": [], "container_disk_gb": 120, "use_default_models": False}, timeout=600) or {}
    if not lres.get("ok"):
        return {"ok": False, "evidence": f"launch-pod failed: {str(lres)[:300]}"}
    # wait for the pod to be running (the app's own boot thresholds apply; this is only a ceiling for the check)
    deadline = t_launch + 1300
    pod: dict = {}
    while time.time() < deadline:
        pod = harness["http_get"]("/api/pod/status") or {}
        if str(pod.get("status")) == "error":
            return {"ok": False, "evidence": f"pod error: {pod.get('error')}"}
        if str(pod.get("status")) == "running" and pod.get("comfy_ready"):
            break
        await asyncio.sleep(5.0)
    s["pod"] = {"gpu": pod.get("gpu_label") or pod.get("gpu_id"), "cost_per_hr": pod.get("cost_per_hr"), "cloud": pod.get("cloud_type"),
                "pod_id": pod.get("pod_id"), "launch_to_ready_s": round(time.time() - t_launch, 1), "status": pod.get("status")}
    _save(harness)
    ok = str(pod.get("status")) == "running"
    return {"ok": ok, "evidence": f"pod {s['pod']}; {len(ids)} jobs queued"}


def _make_clip_check(tag: str):
    async def _run(harness: dict) -> dict:
        s = _s(harness)
        jid = (s.get("ids") or {}).get(tag)
        if not jid:
            return {"ok": False, "evidence": "job was never queued"}
        clip = s["clips"][tag]
        t_wait = time.time()
        job: dict = {}
        while time.time() - t_wait < 1450:
            jobs = {str(j.get("job_id")): j for j in ((harness["http_get"]("/api/queue") or {}).get("jobs") or [])}
            job = jobs.get(jid) or {}
            st = str(job.get("status") or "")
            if st in ("done", "failed", "cancelled"):
                break
            pod = harness["http_get"]("/api/pod/status") or {}
            if str(pod.get("status")) in ("offline", "error"):
                clip["error"] = f"pod went {pod.get('status')}: {pod.get('error')}"
                _save(harness)
                return {"ok": False, "evidence": clip["error"]}
            await asyncio.sleep(4.0)
        st = str(job.get("status") or "")
        lines = log_lines(harness)[s.get("start_idx", 0):]
        # this job's own log lines
        mine = [ln for ln in lines if jid in ln]
        timing = [ln for ln in lines if "Video render timing" in ln]
        clip["status"] = st
        clip["outputs"] = job.get("output_files") or []
        clip["error"] = job.get("error") or ""
        clip["started_at"] = job.get("started_at")
        clip["finished_at"] = job.get("finished_at")
        clip["job_secs"] = round((job.get("finished_at") or 0) - (job.get("started_at") or 0), 1) if job.get("finished_at") else None
        clip["job_log"] = [ln.strip()[-260:] for ln in mine if any(k in ln for k in ("piece", "Piece", "segment", "Segment", "frame"))][-6:]
        # the timing line for THIS clip: the n-th "Video render timing" line = n-th finished video
        done_order = [t for t in s["clips"] if s["clips"][t].get("status")]
        idx = len(done_order) - 1
        # match by size + steps + checkpoint to be safe
        want = f"{FRAMES} frames at {clip['w']}x{clip['h']}, {clip['steps']} steps, checkpoint {clip['ckpt']}"
        cand = [ln for ln in timing if want in ln and (clip["lora"] in ln if clip["lora"] != "none" else "LoRAs none" in ln)]
        clip["timing_lines_matching"] = [c.strip()[-300:] for c in cand]
        done_before = sum(1 for t, c in s["clips"].items() if t != tag and c.get("status") == "done" and c.get("w") == clip["w"] and c.get("steps") == clip["steps"] and c.get("ckpt") == clip["ckpt"] and c.get("lora") == clip["lora"] and t in s.get("matched", {}))
        clip["timing_line"] = (cand[-1].strip()[-300:] if cand else "")
        s.setdefault("matched", {})[tag] = True
        clip["gpustats_lines"] = [ln.strip()[-240:] for ln in lines if "[GpuStats]" in ln and "video" in ln.lower() and "timing recorded" in ln][-2:]
        clip["fallback_lines"] = [ln.strip()[-240:] for ln in lines if any(k in ln for k in ("falling back", "fallback", "fell back", "snapped", "WARNING"))][-5:]
        _save(harness)
        ok = st == "done" and bool(clip["outputs"])
        return {"ok": ok, "evidence": f"{tag} status={st} job_secs={clip['job_secs']} outputs={clip['outputs']} timing={clip['timing_line'][-170:] or 'NO TIMING LINE'} err={clip['error'][:120]}"}
    return _run


checks = [{"name": "Queue all clips and launch ONE pod", "fn": check_queue_and_launch}] + [
    {"name": f"Clip {tag}", "fn": _make_clip_check(tag)} for tag, *_ in PLAN
]

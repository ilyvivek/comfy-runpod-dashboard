"""CASES: batch1220_g_early_video_offline

OFFLINE ($0, no app, no pod, no RunPod calls: everything that could reach RunPod is replaced by a fake).
  1 early VIDEO start: boot set = image stack + H3 files, per-job hint [still, H3] with frames [None, 73] at 2048x1152,
    floor about 36-38 GB (fits 48 GB, not 24 GB); draft = 1344x768 + the 4-step turbo LoRA and a smaller floor;
    Retry (no argument) repeats the kind of the last early start
  2 reuse size check in launch_pod: a too-small running pod is released through the park path (never deleted when parking is on),
    its queue survives, and a new launch follows; a big-enough pod is reused; a parked pod is never touched
  3 the AI rules name start_pod_video in the fetcher catalog, the video route and BOTH tier0_rules copies

Run:  .\\venv\\Scripts\\python.exe -u scripts\\test\\run.py batch1220_g_early_video_offline
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

name = "batch1220_g_early_video_offline"
needs_app = False


async def setup(harness: dict) -> None:
    pass


async def teardown(harness: dict) -> None:
    pass


async def check_early_video_start(harness: dict) -> dict:
    from backend import agent_loop as al
    from backend import session_ctx
    session_ctx.bind("ses_offline")
    from backend.runpod_manager import runpod_manager, _vram_floor_for_set
    probs = []
    saved_q = list(runpod_manager.state.queued_models or [])
    saved_ep = dict(al.S.early_pod)
    orig_task, orig_active = al._early_launch_task, al._pod_is_active
    captured: dict = {}

    async def fake_task(models):
        captured["models"] = models

    al._early_launch_task = fake_task
    al._pod_is_active = lambda: False
    try:
        al.S.early_pod["task"] = None
        r1 = await al.start_pod_early(video=True, draft=False)
        await asyncio.sleep(0)
        pj = al.S.early_pod.get("per_job") or {}
        names = [m.get("filename") for m in captured.get("models", [])]
        if not r1.startswith("STARTED"):
            probs.append(f"video start answered: {r1[:80]}")
        if not any("fp8_scaled" in str(n) for n in names) or not any("h3_video_vae" in str(n) for n in names):
            probs.append(f"boot set misses the H3 files: {names}")
        if pj.get("frames") != [None, 73] or pj.get("res") != [None, (2048, 1152)]:
            probs.append(f"per-job hint {pj.get('frames')} {pj.get('res')}")
        floor_video = _vram_floor_for_set(pj["sets"][1], pj["res"][1], pj["frames"][1])[0]
        if not (36.0 <= floor_video <= 40.5):
            probs.append(f"2K floor {floor_video:.1f} GB, expected about 38")
        # draft
        al.S.early_pod["task"] = None
        await al.start_pod_early(video=True, draft=True)
        await asyncio.sleep(0)
        pj2 = al.S.early_pod.get("per_job") or {}
        names2 = [m.get("filename") for m in captured.get("models", [])]
        if pj2.get("res") != [None, (1344, 768)] or not any("turbo_4step" in str(n) for n in names2):
            probs.append(f"draft hint {pj2.get('res')} / turbo LoRA in set: {any('turbo_4step' in str(n) for n in names2)}")
        floor_draft = _vram_floor_for_set(pj2["sets"][1], pj2["res"][1], pj2["frames"][1])[0]
        if floor_draft >= floor_video:
            probs.append(f"draft floor {floor_draft:.1f} GB is not below the 2K floor {floor_video:.1f} GB")
        # Retry repeats the last kind (draft video)
        al.S.early_pod["task"] = None
        await al.start_pod_early()
        if (al.S.early_pod.get("per_job") or {}).get("res") != [None, (1344, 768)]:
            probs.append("Retry did not repeat the last early start (draft video)")
        # a plain image start carries no video hint
        al.S.early_pod["task"] = None
        await al.start_pod_early(video=False)
        if al.S.early_pod.get("per_job") is not None:
            probs.append("a plain image start carries a video hint")
    finally:
        al._early_launch_task, al._pod_is_active = orig_task, orig_active
        al.S.early_pod.clear()
        al.S.early_pod.update(saved_ep)
        runpod_manager.state.queued_models = saved_q
    if probs:
        return {"ok": False, "evidence": "; ".join(probs)}
    return {"ok": True, "evidence": f"video start: boot set {len(names)} files, hint frames [None, 73] at 2048x1152, floor {floor_video:.1f} GB; draft 1344x768 + turbo LoRA floor {floor_draft:.1f} GB; Retry repeats the last kind; image start has no video hint"}


async def check_reuse_size(harness: dict) -> dict:
    from backend import agent_loop as al
    from backend import session_ctx
    session_ctx.bind("ses_offline")
    from backend.runpod_manager import runpod_manager as rm
    probs = []
    calls: list[str] = []
    st = rm.state
    saved = (st.pod_id, st.status, st.gpu_id, st.gpu_label, list(st.queued_models or []), rm.park_enabled, list(rm._parked_pods))
    orig = (al._plan_largest_floor_gb, rm.stop_pod_to_pool, rm.terminate_pod, al._build_launch_candidates, rm.cancel_keep_warm, rm.touch_activity)

    async def need36():
        return 36.5, "step 2: video, 73 frames at 2048x1152"

    async def fake_park(reason="parked"):
        calls.append("park")
        rm.state.pod_id = None
        rm.state.status = "idle"
        return rm.state

    async def fake_term(reason="x"):
        calls.append("terminate")
        rm.state.pod_id = None
        rm.state.status = "idle"
        return rm.state

    async def stop_here():
        raise RuntimeError("STOP-AFTER-RELEASE")

    al._plan_largest_floor_gb = need36
    rm.stop_pod_to_pool = fake_park
    rm.terminate_pod = fake_term
    al._build_launch_candidates = stop_here
    rm.cancel_keep_warm = lambda *a, **k: None
    rm.touch_activity = lambda *a, **k: None
    queue = [{"type": "checkpoints", "filename": "keepme.safetensors", "url": "https://x/y"}]
    try:
        rm._parked_pods = [{"pod_id": "parked-1", "gpu_label": "RTX 4090 · 24 GB VRAM", "vram_gb": 24, "models": []}]
        # (a) running 24 GB pod, parking ON: parked, queue kept, new launch starts
        st.pod_id, st.status, st.gpu_id, st.gpu_label, st.queued_models = "run-1", "running", "NVIDIA GeForce RTX 4090", "RTX 4090 · 24 GB VRAM", list(queue)
        rm.park_enabled = True
        try:
            await al._execute_backend_action({"type": "launch_pod"})
        except RuntimeError as exc:
            if "STOP-AFTER-RELEASE" not in str(exc):
                probs.append(f"unexpected error after release: {exc}")
        if calls != ["park"]:
            probs.append(f"too-small pod with parking on: calls {calls}, expected ['park']")
        if [m.get("filename") for m in (st.queued_models or [])] != ["keepme.safetensors"]:
            probs.append("the queue did not survive the release")
        if [p.get("pod_id") for p in rm._parked_pods] != ["parked-1"]:
            probs.append("the pool's parked pod was touched")
        # (b) parking OFF: terminate path
        calls.clear()
        st.pod_id, st.status, st.gpu_id, st.gpu_label, st.queued_models = "run-2", "running", "NVIDIA GeForce RTX 4090", "RTX 4090 · 24 GB VRAM", list(queue)
        rm.park_enabled = False
        try:
            await al._execute_backend_action({"type": "launch_pod"})
        except RuntimeError:
            pass
        if calls != ["terminate"]:
            probs.append(f"too-small pod with parking off: calls {calls}, expected ['terminate']")
        # (c) big enough: reused, nothing released, no new launch
        calls.clear()
        st.pod_id, st.status, st.gpu_id, st.gpu_label, st.queued_models = "run-3", "running", "NVIDIA RTX A6000", "RTX A6000 · 48 GB VRAM", []
        rm.park_enabled = True
        out = await al._execute_backend_action({"type": "launch_pod"})
        if calls or "reusing" not in str(out).lower():
            probs.append(f"48 GB pod: calls {calls}, answer {str(out)[:80]}")
        # (d) wake path: a too-small parked pod is skipped and left parked
        rm._parked_pods = [{"pod_id": "parked-2", "gpu_label": "RTX 4090 · 24 GB VRAM", "vram_gb": 24, "models": []}]
        h3 = [{"type": "checkpoints", "filename": "minimax_h3_fl2va_pruned_fp8_scaled.safetensors", "size_mb": 19998.9},
              {"type": "text_encoders", "filename": "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors", "size_mb": 14960.4},
              {"type": "vae", "filename": "minimax_h3_video_vae_fp16.safetensors", "size_mb": 4966.5}]
        woke = await rm._try_resume_parked_pod(models=h3, per_job_sets=[h3], per_job_resolutions=[(2048, 1152)], per_job_frames=[73])
        if woke is not None or [p.get("pod_id") for p in rm._parked_pods] != ["parked-2"]:
            probs.append("a too-small parked pod was woken or removed")
    finally:
        (al._plan_largest_floor_gb, rm.stop_pod_to_pool, rm.terminate_pod, al._build_launch_candidates, rm.cancel_keep_warm, rm.touch_activity) = orig
        st.pod_id, st.status, st.gpu_id, st.gpu_label, st.queued_models, rm.park_enabled, rm._parked_pods = saved
    if probs:
        return {"ok": False, "evidence": "; ".join(probs)}
    return {"ok": True, "evidence": "24 GB running pod vs 36.5 GB job: parked when parking is on, terminated when off, queue kept, pool untouched; 48 GB pod reused; too-small parked pod skipped and left parked"}


async def check_rules_text(harness: dict) -> dict:
    probs = []
    for rel in ("backend/tier0_rules.md", "dist/tier0_rules.md"):
        t = (ROOT / rel).read_text(encoding="utf-8")
        if "start_pod_video" not in t or "for the opening still AND the MiniMax H3 video files" not in t:
            probs.append(f"{rel} lacks the start_pod_video rule")
    cf = (ROOT / "backend" / "context_fetchers.py").read_text(encoding="utf-8")
    for need in ('"start_pod_video": _f_start_pod_video', "start_pod_video — STARTS the GPU pod", "EARLY VIDEO POD START"):
        if need not in cf:
            probs.append(f"context_fetchers lacks: {need}")
    a = (ROOT / "backend" / "tier0_rules.md").read_text(encoding="utf-8").replace("\r\n", "\n")
    b = (ROOT / "dist" / "tier0_rules.md").read_text(encoding="utf-8").replace("\r\n", "\n")
    if a != b:
        probs.append("backend and dist tier0_rules.md differ")
    if probs:
        return {"ok": False, "evidence": "; ".join(probs)}
    return {"ok": True, "evidence": "start_pod_video is in the fetcher list, catalog, video route and both identical tier0_rules.md copies"}


async def check_still_kept(harness: dict) -> dict:
    """A second request's auto-clear must keep the finished still a waiting video needs as its first frame."""
    import tempfile
    from backend.generation_queue import GenerationQueue, GenerationJob
    probs = []
    tmp = Path(tempfile.mkdtemp()) / "still.png"
    tmp.write_bytes(b"\x89PNG\r\n\x1a\n")
    q = GenerationQueue()
    still = GenerationJob(job_id="qj_still", source="ai", status="done", output_files=[str(tmp)], finished_at=100.0, params={})
    old = GenerationJob(job_id="qj_old_done", source="ai", status="done", output_files=[], finished_at=50.0, params={})
    video = GenerationJob(job_id="qj_video", source="ai", status="pending", params={"auto_first_frame": True, "frames": 73})
    q._jobs = [old, still, video]
    keep = q._stills_needed_by_pending_videos()
    if keep != {"qj_still"}:
        probs.append(f"kept {keep}, expected only the still")
    q._jobs = [j for j in q._jobs if j.status in ("pending", "preparing", "generating") or j.job_id in keep]
    ids = [j.job_id for j in q._jobs]
    if ids != ["qj_still", "qj_video"]:
        probs.append(f"after the auto-clear: {ids}, expected still + video")
    found_job, found_path = q._first_frame_still_for(video)
    if found_job is None or found_path != str(tmp):
        probs.append(f"first-frame lookup after the auto-clear found {found_path!r}")
    removed = await q.clear_finished()
    if removed != 1 or video.params.get("_first_frame_still") != str(tmp):
        probs.append(f"explicit clear removed {removed}; remembered path {video.params.get('_first_frame_still')!r}")
    src = (ROOT / "backend" / "generation_queue.py").read_text(encoding="utf-8")
    if "the still's job record is gone" not in src:
        probs.append("the remembered-still fallback is missing from the first-frame step")
    if probs:
        return {"ok": False, "evidence": "; ".join(probs)}
    return {"ok": True, "evidence": "auto-clear kept the finished still for the waiting video (older done job dropped); lookup finds its file; explicit clear drops it but the video remembers the path"}


async def check_enqueue_keeps_still(harness: dict) -> dict:
    """Real GenerationQueue.enqueue() auto-clear keeps a done opening still needed by a pending video and logs it."""
    import logging
    import tempfile
    from backend.generation_queue import GenerationQueue, GenerationJob

    probs = []
    tmp = Path(tempfile.mkdtemp()) / "still.png"
    tmp.write_bytes(b"\x89PNG\r\n\x1a\n")
    q = GenerationQueue()
    q._ensure_worker = lambda: None
    old = GenerationJob(job_id="qj_old_done", source="ai", status="done", output_files=[], finished_at=50.0, params={})
    still = GenerationJob(job_id="qj_still", source="ai", status="done", output_files=[str(tmp)], finished_at=100.0, params={})
    video = GenerationJob(job_id="qj_video", source="ai", status="pending", params={"auto_first_frame": True, "frames": 73})
    q._jobs = [old, still, video]

    captured: list[str] = []

    class _Cap(logging.Handler):
        def emit(self, record):
            captured.append(self.format(record))

    cap = _Cap()
    log = logging.getLogger("GenQueue")
    log.addHandler(cap)
    old_lvl = log.level
    if log.level > logging.INFO or log.level == logging.NOTSET:
        log.setLevel(logging.INFO)
    try:
        new_job = await q.add_job(source="ai", models=[], params={"prompt": "draft shot"})
    finally:
        log.removeHandler(cap)
        log.setLevel(old_lvl)

    ids = [j.job_id for j in q._jobs]
    kept_logs = [ln for ln in captured if "[GenQueue] Kept finished still qj_still" in ln]
    if not kept_logs:
        probs.append(f"missing '[GenQueue] Kept finished still qj_still' log (got {captured})")
    if "qj_still" not in ids or "qj_old_done" in ids or new_job.job_id not in ids:
        probs.append(f"unexpected queue after enqueue: {ids}")
    if video.params.get("_first_frame_still") != str(tmp):
        probs.append(f"_first_frame_still={video.params.get('_first_frame_still')!r}, expected {str(tmp)!r}")
    if probs:
        return {"ok": False, "evidence": "; ".join(probs)}
    return {"ok": True, "evidence": f"enqueue() logged {kept_logs[0]!r}; queue={ids}; _first_frame_still={video.params.get('_first_frame_still')}"}


checks = [
    {"name": "A early VIDEO start: still + H3 sizing, draft, Retry", "fn": check_early_video_start},
    {"name": "B reuse size check: park/terminate too-small pod, never a parked one", "fn": check_reuse_size},
    {"name": "D auto-clear keeps the still a waiting video needs", "fn": check_still_kept},
    {"name": "E enqueue() auto-clear keeps finished still and logs Kept finished still", "fn": check_enqueue_keeps_still},
    {"name": "C AI rules name start_pod_video (backend + dist)", "fn": check_rules_text},
]

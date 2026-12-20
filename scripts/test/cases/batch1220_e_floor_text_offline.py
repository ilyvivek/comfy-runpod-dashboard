"""CASES: batch1220_e_floor_text_offline

OFFLINE ($0, no app, no pod). Real backend code, read-only on dist\\:
  1 launch VRAM floor: a 2K H3 video job (73 frames) sized by peak stage ~38 GB (fits 48 GB), text encoder excluded during sampling,
    the image stack of a mixed set ignored for the video and the video stack ignored for the still
  2 agent_loop._plan_job_video_fields reads frames from the planned enqueue (params, action, "73 frames", seconds x fps, build_workflow, H3 default)
  3 request_race_cancel maps terminate / terminate-all / agent cancel / shutdown reasons; the "GPU race stopped by" log text exists; no give-up path
  4 the H3 instruction wording is the same in the backend template and the LIVE dist copy (tier0_rules, tier0_creative_process, assistant_knowledge)
  5 Civitai size lookup logs its source (ranged GET / library record / fallback)
  6 the video price cap is untouched (max_price_hr_video 1.0 in the live prefs file)

Run:  .\\venv\\Scripts\\python.exe -u scripts\\test\\run.py batch1220_e_floor_text_offline
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

name = "batch1220_e_floor_text_offline"
needs_app = False


async def setup(harness: dict) -> None:
    pass


async def teardown(harness: dict) -> None:
    pass


def _h3_set() -> list[dict]:
    return [
        {"type": "checkpoints", "filename": "minimax_h3_fl2va_pruned_fp8_scaled.safetensors", "size_mb": 19998.9},
        {"type": "text_encoders", "filename": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors", "size_mb": 25884.0},
        {"type": "vae", "filename": "minimax_h3_video_vae_fp16.safetensors", "size_mb": 4966.5},
        {"type": "vae", "filename": "minimax_h3_audio_vae_fp32.safetensors", "size_mb": 577.2},
        {"type": "loras", "filename": "H3_Motion_BoosterV2.safetensors", "size_mb": 300.0},
    ]


def _img_set() -> list[dict]:
    return [
        {"type": "diffusion_models", "filename": "krea2_test_image_model.safetensors", "size_mb": 14000.0},
        {"type": "text_encoders", "filename": "qwen3vl_4b_test.safetensors", "size_mb": 4800.0},
        {"type": "vae", "filename": "qwen_image_vae_test.safetensors", "size_mb": 300.0},
    ]


async def check_floor(harness: dict) -> dict:
    from backend.runpod_manager import _vram_floor_for_set
    probs = []
    solo, _c, bump = _vram_floor_for_set(_h3_set(), (2048, 1152), 73)
    mixed, _c2, _b2 = _vram_floor_for_set(_h3_set() + _img_set(), (2048, 1152), 73)
    if not (36.0 <= solo <= 40.5):
        probs.append(f"2K 73-frame H3 floor {solo:.1f} GB, expected about 38")
    if solo >= 48.0:
        probs.append(f"floor {solo:.1f} GB does not fit a 48 GB card")
    if abs(mixed - solo) > 0.01:
        probs.append(f"mixed set (image stack added) changes the video floor: {mixed:.1f} vs {solo:.1f}")
    # text encoder excluded during sampling: dropping the 25.9 GB encoder must not lower the floor below the sampling stage
    no_te = [m for m in _h3_set() if m["type"] != "text_encoders"]
    s2, _, _ = _vram_floor_for_set(no_te, (2048, 1152), 73)
    if abs(s2 - solo) > 0.01:
        probs.append(f"the text encoder is counted during sampling: with {solo:.1f} GB, without {s2:.1f} GB")
    # still of a mixed set: the H3 stack is ignored
    still_mixed, _, _ = _vram_floor_for_set(_h3_set() + _img_set(), (2048, 1152), 0)
    still_only, _, _ = _vram_floor_for_set(_img_set(), (2048, 1152), 0)
    if abs(still_mixed - still_only) > 0.01:
        probs.append(f"still in a mixed set changed by the H3 files: {still_mixed:.1f} vs {still_only:.1f}")
    if probs:
        return {"ok": False, "evidence": "; ".join(probs)}
    return {"ok": True, "evidence": f"2K/73-frame H3 floor {solo:.1f} GB (<48), same with the image stack mixed in ({mixed:.1f}), encoder not counted while sampling, image still in a mixed set {still_mixed:.1f} GB = image-only {still_only:.1f} GB"}


async def check_plan_fields(harness: dict) -> dict:
    from backend.agent_loop import _plan_job_video_fields as f
    models = [{"type": "checkpoints", "filename": "minimax_h3_fl2va_pruned_fp8_scaled.safetensors"}]
    cases = {
        "params.frames int": (f({"params": {"width": 2048, "height": 1152, "frames": 73}}, [], models), 73),
        "params.frames text": (f({"params": {"width": 2048, "height": 1152, "frames": "73 frames"}}, [], models), 73),
        "frames on the action": (f({"width": 2048, "height": 1152, "frames": 73, "params": {}}, [], models), 73),
        "alias num_frames": (f({"params": {"num_frames": 89}}, [], models), 89),
        "seconds x fps": (f({"params": {"seconds": 3, "fps": 24}}, [], models), 72),
        "build_workflow step": (f({"params": {}}, [{"type": "build_workflow", "params": {"frames": 57}}], models), 57),
        "H3 auto_first_frame, no count": (f({"params": {"auto_first_frame": True, "fps": 24}}, [], models), 73),
        "image job": (f({"params": {"width": 1024, "height": 1024}}, [], [{"type": "diffusion_models", "filename": "krea2.safetensors"}]), 0),
    }
    bad = [f"{k}: frames {r[0][2]} ({r[0][3]}), expected {r[1]}" for k, r in cases.items() if r[0][2] != r[1]]
    if bad:
        return {"ok": False, "evidence": "; ".join(bad)}
    return {"ok": True, "evidence": "; ".join(f"{k} -> {r[0][2]} [{r[0][3]}]" for k, r in cases.items())}


async def check_race_cancel(harness: dict) -> dict:
    from backend.runpod_manager import RunPodManager
    src = (ROOT / "backend" / "runpod_manager.py").read_text(encoding="utf-8")
    probs = []
    m = RunPodManager()
    got = {}
    for reason in ("dashboard request", "terminate-all endpoint", "agent plan", "agent cancel", "app close", "time lock"):
        m._race_cancel_reason = ""
        m.request_race_cancel(reason)
        got[reason] = m._race_cancel_reason
    exp = {"dashboard request": "terminate", "terminate-all endpoint": "terminate-all", "agent plan": "terminate", "agent cancel": "cancel", "app close": "shutdown", "time lock": "shutdown"}
    if got != exp:
        probs.append(f"reason mapping {got}, expected {exp}")
    for need in ("GPU race stopped by %s after %d batch(es)", "self.request_race_cancel(reason)", 'self._race_cancel_reason = ""   # a new launch starts with the cancel flag cleared'):
        if need not in src:
            probs.append(f"missing in runpod_manager: {need}")
    # terminate_pod and terminate_all_pods both set the flag; agent cancel ends in terminate_pod
    tp = src[src.index("async def terminate_pod("): src.index("async def terminate_pod(") + 2500]
    ta = src[src.index("async def terminate_all_pods("): src.index("async def terminate_all_pods(") + 2500]
    if "request_race_cancel(reason)" not in tp or "request_race_cancel(reason)" not in ta:
        probs.append("terminate_pod / terminate_all_pods do not both call request_race_cancel")
    ag = (ROOT / "backend" / "agent_loop.py").read_text(encoding="utf-8")
    if "give up" in src[src.index("PARALLEL LAUNCH RACE"): src.index("PARALLEL LAUNCH RACE") + 200].lower():
        probs.append("a give-up wording near the race")
    del ag
    if probs:
        return {"ok": False, "evidence": "; ".join(probs)}
    return {"ok": True, "evidence": f"reasons mapped {got}; terminate_pod and terminate_all_pods both stop the race; stop log text present; the flag resets at a new launch"}


def _norm(s: str) -> str:
    return re.sub(r"[\s\"]+", " ", s.replace("\r", ""))


async def check_live_copies(harness: dict) -> dict:
    probs, notes = [], []
    musts = {
        "tier0_rules.md": ["2048x1152"],
        "tier0_creative_process.md": ["2048x1152", "1344x768", "4-step turbo", "DRAFT"],
        "assistant_knowledge.md": ["2048x1152", "1344x768", "4-step turbo", "NEVER use the 8-step turbo LoRA", "framing", "minimax_h3_fl2va_pruned_fp8_scaled"],
    }
    for fn, needs in musts.items():
        b = ROOT / "backend" / fn
        d = ROOT / "dist" / fn
        if not d.exists():
            probs.append(f"dist\\{fn} missing")
            continue
        nb, nd = _norm(b.read_text(encoding="utf-8")), _norm(d.read_text(encoding="utf-8"))
        for must in needs:
            if must not in nb:
                probs.append(f"backend/{fn}: missing {must!r}")
            if must not in nd:
                probs.append(f"dist/{fn} (LIVE copy): missing {must!r}")
        # every H3-related sentence of the template must exist in the live copy
        hb = {x.strip() for x in re.split(r"(?<=[.!?]) ", nb) if re.search(r"H3|MiniMax|minimax", x)}
        missing = [x for x in hb if x not in nd]
        if missing:
            probs.append(f"dist/{fn}: {len(missing)} H3 sentence(s) of the template are not in the live copy, e.g. {missing[0][:140]!r}")
        notes.append(f"{fn}: {len(hb)} H3 sentences checked")
    cf = (ROOT / "backend" / "context_fetchers.py").read_text(encoding="utf-8")
    ncf = _norm(cf)
    for must in ("2048x1152", "1344x768", "NEVER use the 8-step turbo LoRA", "framing"):
        if must not in ncf:
            probs.append(f"context_fetchers: missing {must!r}")
    # the opening still is never banned: the video route must still mention it
    if not re.search(r"opening still", ncf + _norm((ROOT / "backend" / "assistant_knowledge.md").read_text(encoding="utf-8")), re.I):
        probs.append("no 'opening still' wording left in the video route / knowledge")
    if probs:
        return {"ok": False, "evidence": "; ".join(probs)[:900]}
    return {"ok": True, "evidence": "H3 wording present in backend AND live dist copies: " + "; ".join(notes)}


async def check_size_lookup_source(harness: dict) -> dict:
    src = (ROOT / "backend" / "runpod_manager.py").read_text(encoding="utf-8")
    need = ["(source: ranged GET)", "(source: library record)", "(source: fallback)"]
    miss = [n for n in need if n not in src]
    if miss:
        return {"ok": False, "evidence": f"missing log sources {miss}"}
    return {"ok": True, "evidence": "Size lookup logs 'source: ranged GET / library record / fallback' (the paid run checks the live lines)"}


async def check_price_cap(harness: dict) -> dict:
    p = json.loads((ROOT / "dist" / "gpu_preferences.json").read_text(encoding="utf-8"))
    ok = float(p.get("max_price_hr_video", 0)) == 1.0 and float(p.get("max_price_hr_image", 0)) == 0.45
    return {"ok": ok, "evidence": f"max_price_hr_video={p.get('max_price_hr_video')}, max_price_hr_image={p.get('max_price_hr_image')} (user values: 1.0 / 0.45), boot limits video {p.get('boot_failure_threshold_video_s')} s image {p.get('boot_failure_threshold_s')} s"}


async def check_plan_shape_model_type(harness: dict) -> dict:
    """The AI's real plan shape: model_type keys, no "type", no size_mb."""
    from backend.runpod_manager import _vram_floor_for_set, _normalise_model_types
    from backend.agent_loop import _plan_job_video_fields
    probs = []
    def plan_set() -> list[dict]:
        return [
            {"filename": "minimax_h3_fl2va_pruned_fp8_scaled.safetensors", "model_type": "checkpoints"},
            {"filename": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors", "model_type": "text_encoders"},
            {"filename": "minimax_h3_video_vae_fp16.safetensors", "model_type": "vae"},
            {"filename": "minimax_h3_audio_vae_fp32.safetensors", "model_type": "vae"},
        ]
    # real-size variant (what _resolve_floor_sizes patches in) ; and the no-size fallback variant
    sized = plan_set()
    for m, mb in zip(sized, (19998.9, 25884.0, 4966.5, 577.2)):
        m["size_mb"] = mb
    solo, _c, _b = _vram_floor_for_set(sized, (2048, 1152), 73)
    if not (36.0 <= solo <= 40.5):
        probs.append(f"model_type plan with sizes: floor {solo:.1f} GB, expected about 38")
    if solo < 24.0 + 2.0:
        probs.append(f"floor {solo:.1f} GB would still allow a 24 GB card")
    unsized, _c, _b = _vram_floor_for_set(plan_set(), (2048, 1152), 73)
    if unsized <= 24.0:
        probs.append(f"model_type plan without sizes: floor {unsized:.1f} GB would allow a 24 GB card")
    s = plan_set()
    if _normalise_model_types(s) != 4 or any(m.get("type") != m["model_type"] for m in s):
        probs.append("_normalise_model_types did not copy model_type into type")
    # mixed still (default stack, type keys) + video (model_type keys): per-job fields and floors
    still_models = [{"type": "diffusion_models", "filename": "krea2_test_image_model.safetensors", "size_mb": 14000.0},
                    {"type": "text_encoders", "filename": "qwen3vl_4b_test.safetensors", "size_mb": 4800.0},
                    {"type": "vae", "filename": "qwen_image_vae_test.safetensors", "size_mb": 300.0}]
    vid_action = {"params": {"width": 2048, "height": 1152, "frames": 73, "fps": 24}}
    vm = [dict(m, size_mb=mb) for m, mb in zip(plan_set(), (19998.9, 25884.0, 4966.5, 577.2))]
    w, h, fr, _how = _plan_job_video_fields(vid_action, [], vm)
    vfloor, _c, _b = _vram_floor_for_set(vm + still_models, (w, h), fr)
    ifloor, _c, _b = _vram_floor_for_set(vm + still_models, (1024, 1024), 0)
    if fr != 73 or not (36.0 <= vfloor <= 40.5):
        probs.append(f"mixed plan video job: frames {fr}, floor {vfloor:.1f} GB (expected 73 / about 38)")
    if ifloor >= vfloor:
        probs.append(f"mixed plan still floor {ifloor:.1f} GB is not below the video floor {vfloor:.1f} GB")
    if probs:
        return {"ok": False, "evidence": "; ".join(probs)}
    return {"ok": True, "evidence": f"model_type plan: sized {solo:.1f} GB, unsized {unsized:.1f} GB (both exclude 24 GB cards); mixed plan video {vfloor:.1f} GB at {fr} frames, still {ifloor:.1f} GB"}


async def check_history_wait(harness: dict) -> dict:
    """Fake ComfyUI: /history empty for a few polls then filed -> downloaded; always empty -> no files."""
    import asyncio
    from backend import comfy_client as cc
    probs = []
    class Resp:
        def __init__(self, code, js=None, content=b""):
            self.status_code, self._js, self.content = code, js, content
        def json(self):
            return self._js
    def make(empty_polls):
        state = {"n": 0}
        class Http:
            async def get(self, url, params=None, timeout=None):
                if "/history/" in url:
                    state["n"] += 1
                    if state["n"] <= empty_polls:
                        return Resp(200, {})
                    return Resp(200, {"pid": {"outputs": {"9": {"gifs": [{"filename": "t_00001.mp4", "subfolder": "", "type": "output"}]}}}})
                return Resp(200, content=b"fakevideo")
        return Http()
    client = cc.ComfyClient.__new__(cc.ComfyClient)
    client.base_url = "http://fake"
    client._prefetched_segments = {}
    client._has_video_output = False
    orig_sleep = asyncio.sleep
    async def fast_sleep(s, *a, **k):
        await orig_sleep(0)
    cc.asyncio.sleep = fast_sleep
    from backend.runpod_manager import runpod_manager as _rm
    _old_pod = _rm.state.pod_id
    _rm.state.pod_id = "fake-pod"
    try:
        client._http = make(3)
        files = await client.download_outputs("pid")
        if len(files) != 1:
            probs.append(f"entry filed after 3 empty polls: got {len(files)} file(s), expected 1")
        for f in files:
            try:
                f.unlink()
            except OSError:
                pass
        client._http = make(10**9)
        async def no_salvage(pid, why):
            return []
        client._salvage_segment_outputs = no_salvage
        files2 = await client.download_outputs("pid")
        if files2:
            probs.append(f"history never filed: got {len(files2)} file(s), expected none")
    finally:
        cc.asyncio.sleep = orig_sleep
        _rm.state.pod_id = _old_pod
    src = (ROOT / "backend" / "generation_queue.py").read_text(encoding="utf-8")
    gate = src.index("0 output file(s) were downloaded")
    if gate > src.index("record_generation_timing(") or "raise RuntimeError(\"ComfyUI finished the render but reported no output file" not in src:
        probs.append("the 0-output failure gate is missing or sits after the timing record in generation_queue")
    if probs:
        return {"ok": False, "evidence": "; ".join(probs)}
    return {"ok": True, "evidence": "late-filed history downloaded after 3 empty polls; never-filed history returns no files; 0-output job fails before any timing sample"}


async def check_plan_order_sizes(harness: dict) -> dict:
    """The 13:18 run: launch_pod BEFORE the enqueues, H3 files queued with add_model (url + size), the video job's own
    models list carries only filename + model_type. Sizes must be filled from the queue, frames stay 73, floor about 36 GB."""
    from backend.runpod_manager import runpod_manager as rm, _vram_floor_for_set
    from backend.agent_loop import _plan_job_video_fields
    from backend.video_segments import plan_segment_frames
    probs = []
    queued = [
        {"type": "checkpoints", "filename": "minimax_h3_fl2va_pruned_fp8_scaled.safetensors", "url": "https://example.invalid/a", "size_mb": 19987.3},
        {"type": "text_encoders", "filename": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors", "url": "https://example.invalid/b", "size_mb": 25884.0},
        {"type": "vae", "filename": "minimax_h3_video_vae_fp16.safetensors", "url": "https://example.invalid/c", "size_mb": 4966.5},
        {"type": "vae", "filename": "minimax_h3_audio_vae_fp32.safetensors", "url": "https://example.invalid/d", "size_mb": 577.2},
    ]
    plan_models = [{"filename": q["filename"], "model_type": q["type"]} for q in queued]
    saved_q = list(rm.state.queued_models or [])
    orig = rm._model_download_size_mb
    async def no_net(m):
        return 0.0
    rm._model_download_size_mb = no_net
    rm.state.queued_models = [dict(q) for q in queued]
    try:
        job_set = [dict(m) for m in plan_models]
        action = {"type": "enqueue_generation", "models": plan_models, "params": {"width": 2048, "height": 1152, "frames": 73, "fps": 24, "auto_first_frame": True}}
        w, h, fr, how = _plan_job_video_fields(action, [action], job_set)
        await rm._resolve_floor_sizes([job_set])
        if any(not m.get("size_mb") or not m.get("url") for m in job_set):
            probs.append("the video job's copies still lack url/size_mb after the size pass")
        seg = plan_segment_frames(job_set, w, h, fr)
        floor = _vram_floor_for_set(job_set, (w, h), seg)[0]
        if fr != 73 or seg != 73:
            probs.append(f"frames {fr}, segment length {seg} (expected 73 and no split)")
        if not (36.0 <= floor <= 40.5):
            probs.append(f"floor {floor:.1f} GB, expected about 36-38 (the 13 GB / 5 GB estimates would give about 24)")
    finally:
        rm._model_download_size_mb = orig
        rm.state.queued_models = saved_q
    if probs:
        return {"ok": False, "evidence": "; ".join(probs)}
    return {"ok": True, "evidence": f"launch_pod-before-enqueue plan order: copies filled from the queue, {fr} frames ({how}), no segment split ({seg}), floor {floor:.1f} GB"}


checks = [
    {"name": "A launch VRAM floor: 2K H3 ~38 GB, peak stage, mixed sets split", "fn": check_floor},
    {"name": "A AI plan shape (model_type keys, no size_mb) is sized", "fn": check_plan_shape_model_type},
    {"name": "A history filed late is waited for; 0-output job fails", "fn": check_history_wait},
    {"name": "A plan order launch_pod-before-enqueue: sizes filled, 73 frames, ~36 GB", "fn": check_plan_order_sizes},
    {"name": "A planned-enqueue frames reading", "fn": check_plan_fields},
    {"name": "B race cancel reasons and stop log", "fn": check_race_cancel},
    {"name": "C H3 wording in backend and live dist copies", "fn": check_live_copies},
    {"name": "D Civitai size lookup source log", "fn": check_size_lookup_source},
    {"name": "E video price cap and boot limits unchanged", "fn": check_price_cap},
]

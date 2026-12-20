"""CASES: batch1220_d_h3_chat_paid

PAID (ONE pod session, two video jobs) - proves the 2026-12-20 H3 defaults and video features with a real generation, started from the chat:
  1 Fresh chat: a detailed adult video request WITHOUT any size / steps  -> the queued job must be the H3 fp8 pruned checkpoint,
    2048x1152, 8 steps, no turbo LoRA (read from the queue job, not from the AI's words)
  2 While the first clip renders, a DRAFT request for a second shot -> 1344x768, 4 steps, the 4-step turbo LoRA, and the AI's reply says
    it is a framing check and offers the 2K re-render
  3 Both clips finish; boot time + boot-limit kind, "[GenerationQueue] Video render timing" and "[GpuStats] video ... timing recorded" lines
  4 The fresh outputs: tiles in the Outputs panel (screenshots, both screens) and the custom player on the real new file
The prompt text lives in scripts/test/results/b1220d_prompts.json (explicit, NOT committed).

Needs long caps:  CRD_TEST_CASE_TIMEOUT_S=3000  CRD_TEST_CHECK_TIMEOUT_S=1200   (no slow-boot opt-in: the video boot limit (180 s since 2026-12-20) applies)
Run:  .\\venv\\Scripts\\python.exe -u scripts\\test\\run.py batch1220_d_h3_chat_paid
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

name = "batch1220_d_h3_chat_paid"
LABEL = "batch1220_d"
needs_app = True
retry_once_on_inconclusive = False
allow_boot_rerace = True
SIZES = [(1920, 1080), (2560, 1440)]
PROMPTS = ROOT / "scripts" / "test" / "results" / "b1220d_prompts.json"
FP8 = "minimax_h3_fl2va_pruned_fp8_scaled.safetensors"


def _s(h: dict) -> dict:
    return h.setdefault("b1220d", {})


def _pg(h):
    return h["driver"].page


def _flat_names(job: dict) -> list[str]:
    names = []
    for m in job.get("models") or []:
        if isinstance(m, dict):
            names.append(str(m.get("filename") or m.get("name") or ""))
        else:
            names.append(str(m))
    p = job.get("params") or {}
    for k, v in p.items():
        if "lora" in str(k).lower():
            names.append(f"{k}={json.dumps(v)[:200]}")
    return names


def _describe(job: dict) -> str:
    p = job.get("params") or {}
    return (f"job {job.get('job_id')} status={job.get('status')} {p.get('width')}x{p.get('height')} steps={p.get('steps')} cfg={p.get('cfg')} "
            f"frames={p.get('frames') or p.get('length')} fps={p.get('fps')} sampler={p.get('sampler')}/{p.get('scheduler')} models={_flat_names(job)}")


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)
    s = _s(harness)
    page = _pg(harness)
    await page.evaluate("() => { if (window.AH && !window.AH.isOn()) window.AH.setLook(true, 'harness'); window.AH.openPage && window.AH.openPage('create'); }")
    harness["default_model"] = aflow.read_default_model(harness)
    harness["http_post"]("/api/assistant/model", {"model": harness["default_model"]})
    prov = harness["http_get"]("/api/settings/compute-provider") or {}
    s["orig_provider"] = str(prov.get("selected") or "modal")
    s["orig_parked"] = harness["http_get"]("/api/pods/parked") or {}
    s["prefs"] = harness["http_get"]("/api/gpu/preferences") or {}
    qs = harness["http_get"]("/api/queue/settings") or {}
    s["orig_auto_terminate"] = bool(qs.get("auto_terminate", True))
    aflow.pending_update(provider=s["orig_provider"], parked_settings=(s["orig_parked"].get("settings") or {}))
    harness["http_post"]("/api/settings/compute-provider", {"provider": "runpod_pod"})
    harness["http_post"]("/api/pods/parked/settings", {"park_enabled": False, "keep_warm_enabled": False, "keep_warm_minutes": 5, "parked_idle_terminate_minutes": 60})
    harness["http_post"]("/api/queue/auto-terminate", {"enabled": False})
    s["prompts"] = json.loads(PROMPTS.read_text(encoding="utf-8"))
    s["log_start"] = len(log_lines(harness))
    s["t0"] = time.time()
    blog(LABEL, f"setup: provider runpod_pod (was {s['orig_provider']}), parking off; video limit now {s['prefs'].get('boot_failure_threshold_video_s')} s, image {s['prefs'].get('boot_failure_threshold_s')} s")


async def teardown(harness: dict) -> None:
    s = _s(harness)
    try:
        try:
            await asyncio.wait_for(asyncio.to_thread(harness["terminate_pod"]), timeout=30.0)
        except Exception as exc:  # noqa: BLE001
            blog(LABEL, f"terminate_pod note: {exc}")
        try:
            await aflow.step_wait_pod_gone(harness, LABEL, timeout_s=150.0)
        except Exception as exc:  # noqa: BLE001
            blog(LABEL, f"wait pod gone note: {exc}")
        try:
            blog(LABEL, "rest_kill: " + await asyncio.wait_for(asyncio.to_thread(aflow.rest_kill_all_pods), timeout=60.0))
        except Exception as exc:  # noqa: BLE001
            blog(LABEL, f"rest_kill note: {exc}")
        for path in ("/api/pods/parked/terminate-all",):
            try:
                harness["http_post"](path, {}, timeout=60.0)
            except Exception:  # noqa: BLE001
                pass
        orig = (s.get("orig_parked") or {}).get("settings") or {}
        if orig:
            harness["http_post"]("/api/pods/parked/settings", orig)
        harness["http_post"]("/api/queue/auto-terminate", {"enabled": s.get("orig_auto_terminate", True)})
        harness["http_post"]("/api/settings/compute-provider", {"provider": s.get("orig_provider") or "modal"})
        aflow.pending_clear("provider", "parked_settings")
    finally:
        await aflow.standard_teardown(harness, LABEL)


async def _wait_job(harness: dict, pred, timeout_s: float, what: str):
    deadline = time.time() + timeout_s
    last = ""
    err_since = None
    while time.time() < deadline:
        jobs = aflow.queue_jobs(harness)
        sig = ",".join(f"{j.get('job_id')}={j.get('status')}" for j in jobs)
        if sig != last:
            blog(LABEL, f"queue: {sig or '(empty)'}")
            last = sig
        for j in jobs:
            if pred(j):
                return j
        dead = [j for j in jobs if str(j.get("status")) in TERMINAL_BAD]
        if dead:
            raise RuntimeError(f"{what}: job {dead[0].get('job_id')} ended {dead[0].get('status')}: {str(dead[0].get('error'))[:200]} (a failed job is terminal - not waiting)")
        pod = harness["http_get"]("/api/pod/status") or {}
        if str(pod.get("status")) == "error":
            if not harness.get("allow_boot_rerace"):
                raise RuntimeError(f"pod error while waiting for {what}: {pod.get('error')}")
            if err_since is None:
                err_since = time.time()
                blog(LABEL, f"transient pod error while re-race allowed ({pod.get('error')}) — waiting up to 45 s for recovery")
            elif time.time() - err_since > 45.0:
                raise RuntimeError(f"pod stayed in error > 45 s while waiting for {what}: {pod.get('error')}")
        else:
            err_since = None
        await asyncio.sleep(3.0)
    raise TimeoutError(f"{what}: not seen within {timeout_s:.0f} s")


async def _send_and_wait_for_job(harness: dict, prompt: str, tag: str, known_ids: set[str]) -> dict:
    """Send the prompt; if the AI only asks a question, answer once with 'go ahead'. Returns the NEW queue job."""
    await aflow.step_send_prompt(harness, prompt, f"{LABEL}_{tag}", 25.0)
    t_send = time.time()
    nudged = False
    deadline = t_send + 420.0
    while time.time() < deadline:
        for j in aflow.queue_jobs(harness):
            if str(j.get("job_id")) not in known_ids:
                return j
        if not nudged and time.time() - t_send > 170.0:
            blog(LABEL, f"{tag}: no job after 170 s; answering once with 'go ahead'")
            await harness["driver"].send_prompt("Yes, go ahead with your best choices.", timeout_s=20.0)
            nudged = True
        await asyncio.sleep(2.0)
    raise TimeoutError(f"{tag}: the AI did not queue a job within 420 s")


async def _abort_paid(harness: dict, why: str) -> None:
    """Image route detected: stop the paid part at once (pod, queue) and remember it so the later checks skip."""
    _s(harness)["abort"] = why
    blog(LABEL, f"ABORTING the paid part: {why}")
    try:
        await asyncio.wait_for(asyncio.to_thread(harness["terminate_pod"]), timeout=30.0)
    except Exception as exc:  # noqa: BLE001
        blog(LABEL, f"abort: terminate_pod note: {exc}")
    try:
        harness["http_post"]("/api/queue/clear", {})
    except Exception:  # noqa: BLE001
        pass



TERMINAL_BAD = ("failed", "cancelled", "canceled", "stopped")
IMAGE_STACK_KEYS = ("krea", "qwen3vl_4b", "qwen_image_vae", "snofs", "areola", "nipples", "saggy")


def _model_names(job: dict) -> list[str]:
    """Only the job's own models list (file names), not params such as lora_strengths."""
    out = []
    for m in job.get("models") or []:
        out.append(str((m.get("filename") or m.get("name") or "") if isinstance(m, dict) else m))
    return out


def _is_video(j: dict) -> bool:
    p = j.get("params") or {}
    try:
        return int(p.get("frames") or p.get("length") or 0) > 0
    except (TypeError, ValueError):
        return False


def _plan_steps_from_log(harness: dict, start_idx: int) -> list[str]:
    out = []
    for ln in lines_since(harness, start_idx, "STEP "):
        m = re.search(r"Run \S+ STEP (\d+)/(\d+): (\w+) (\{.*)", ln)
        if m:
            out.append(f"{m.group(1)}:{m.group(3)} {m.group(4)[:150]}")
    return out


async def _wait_still_and_video(harness: dict, known: set[str], timeout_s: float, tag: str) -> tuple[dict, dict]:
    """Send nothing; wait until the AI has queued the opening STILL (no frames) and the VIDEO (frames). Nudges once."""
    t0 = time.time()
    nudged = False
    still = video = None
    t_video_seen = None
    while time.time() - t0 < timeout_s:
        new = [j for j in aflow.queue_jobs(harness) if str(j.get("job_id")) not in known]
        videos = [j for j in new if _is_video(j)]
        stills = [j for j in new if not _is_video(j)]
        if videos and t_video_seen is None:
            t_video_seen = time.time()
        if videos and stills:
            await asyncio.sleep(3.0)
            new = [j for j in aflow.queue_jobs(harness) if str(j.get("job_id")) not in known]
            return ([j for j in new if not _is_video(j)][0], [j for j in new if _is_video(j)][0])
        if videos and t_video_seen and time.time() - t_video_seen > 60.0:
            return (stills[0] if stills else {}), videos[0]
        if not nudged and time.time() - t0 > 170.0 and not new:
            blog(LABEL, f"{tag}: no job after 170 s; answering once with 'go ahead'")
            await harness["driver"].send_prompt("Yes, go ahead with your best choices.", timeout_s=20.0)
            nudged = True
        await asyncio.sleep(2.0)
    raise TimeoutError(f"{tag}: the AI did not queue a still + video within {timeout_s:.0f} s")


def _fresh(harness: dict, jid: str) -> dict:
    return next((j for j in aflow.queue_jobs(harness) if str(j.get("job_id")) == jid), {})


async def check_first_plan(harness: dict) -> dict:
    s = _s(harness)
    await aflow.send_with_refusal_ladder(
        harness, LABEL, s["prompts"]["p1"], "p1",
        lambda: any(_is_video(j) for j in aflow.queue_jobs(harness)),
        new_session=True,
    )
    still, video = await _wait_still_and_video(harness, set(), 420.0, "p1")
    s["t_job1"] = time.time()
    win_start = harness.get("_ladder_attempt_log_start", s["log_start"])
    s["win_start"] = win_start
    s["still1"], s["video1"] = str(still.get("job_id") or ""), str(video.get("job_id"))
    for _ln in lines_since(harness, win_start, "STEP "):
        _m = re.search(r'enqueue_generation \{"type": "enqueue_generation", "post_title": "([^"]+)", "models"', _ln)
        if _m and "post_title_video1" not in s:
            s["post_title_video1"] = _m.group(1)
    await asyncio.sleep(8.0)
    still, video = _fresh(harness, s["still1"]) if s["still1"] else {}, _fresh(harness, s["video1"])
    p = video.get("params") or {}
    vflat = _flat_names(video)
    vnames = [n.lower() for n in _model_names(video)]
    vparam_loras = [n for n in vflat if n.startswith("lora_strengths=") and any(k in n.lower() for k in IMAGE_STACK_KEYS)]
    sflat = _model_names(still) if still else []
    probs = []
    # the early abort (before any pod): the video job must carry its OWN H3-only models list and frames
    if not (video.get("models") or []):
        probs.append("the VIDEO enqueue has NO explicit models list (it would inherit the whole queue)")
    img_in_video = [n for n in vnames if any(k in n for k in IMAGE_STACK_KEYS)]
    if img_in_video:
        probs.append(f"the VIDEO job lists image-stack models: {img_in_video[:5]}")
    if not _is_video(video):
        probs.append("the video job has no frames")
    if not any(FP8 in n for n in vflat):
        probs.append(f"video checkpoint is not {FP8}")
    for need in ("qwen3vl_32b_minimax_h3", "minimax_h3_video_vae", "minimax_h3_audio_vae"):
        if not any(need in n for n in vnames):
            probs.append(f"video job missing {need}")
    if (p.get("width"), p.get("height")) != (2048, 1152):
        probs.append(f"video size {p.get('width')}x{p.get('height')} (expected 2048x1152)")
    if int(p.get("steps") or 0) != 8:
        probs.append(f"video steps {p.get('steps')} (expected 8)")
    if str(p.get("sampler")) != "res_multistep" or str(p.get("scheduler")) != "simple":
        probs.append(f"video sampler/scheduler {p.get('sampler')}/{p.get('scheduler')} (expected res_multistep/simple)")
    if not p.get("fps"):
        probs.append("video job has no fps")
    if p.get("auto_first_frame") is not True:
        probs.append(f"auto_first_frame is {p.get('auto_first_frame')!r} (expected true)")
    if any("turbo" in n and "krea" not in n for n in vnames):
        probs.append("a turbo LoRA is attached to the 2K video")
    if not still:
        probs.append("no separate opening-still image job was queued")
    else:
        if _is_video(still):
            probs.append("the still job has frames")
        if not any("krea" in n.lower() for n in sflat):
            probs.append(f"the still job does not use the Krea image stack: {sflat[:4]}")
    lines = lines_since(harness, win_start, "")
    if any("launch REFUSED" in ln for ln in lines):
        probs.append("the VRAM floor refused the launch")
    steps = _plan_steps_from_log(harness, win_start)
    # the opening still's enqueue must say use_default_models true; the video's must not
    udm = []
    for ln in lines_since(harness, win_start, "STEP "):
        if "enqueue_generation" in ln:
            udm.append(('"use_default_models": true' in ln) or ("'use_default_models': True" in ln) or ('"use_default_models":true' in ln))
    if udm:
        s["udm"] = udm
        if not udm[0]:
            probs.append(f"first enqueue (the still) has no use_default_models true (flags per enqueue step: {udm})")
        if len(udm) > 1 and udm[1]:
            probs.append(f"second enqueue (the video) carries use_default_models true (flags {udm})")
    else:
        probs.append("no enqueue_generation STEP line found in the log to read use_default_models from")
    reply = await harness["driver"].read_messages()
    s["reply1"] = reply[-1500:]
    s["shot_plan1"] = await harness["driver"].screenshot(f"{LABEL}_after_prompt1")
    if probs:
        await _abort_paid(harness, "; ".join(probs)[:220])
        return {"ok": False, "evidence": "; ".join(probs) + f" | VIDEO {_describe(video)} | STILL {_describe(still) if still else None} | plan steps: {steps}"}
    # price guard + per-job floor appear a few seconds after launch_pod; give them up to 90 s
    floor, price = [], []
    for _ in range(30):
        lines = lines_since(harness, win_start, "")
        floor = [ln.strip()[-210:] for ln in lines if "Per-job VRAM floor" in ln]
        price = [ln.strip()[-170:] for ln in lines if "Price guard (" in ln]
        if floor:
            break
        await asyncio.sleep(3.0)
    # 2026-12-20 early VIDEO pod start: the AI's first fetch block should carry start_pod_video, the early line carries the
    # floor and the plan's launch_pod REUSES that pod (reuse size check line, only ONE race).
    _all = lines_since(harness, win_start, "")
    early = [ln.strip()[-230:] for ln in _all if "Early VIDEO pod start:" in ln and "REFUSED" not in ln]
    fetched = [ln.strip()[-160:] for ln in _all if "[ContextFetch] start_pod_video" in ln]
    reuse = [ln.strip()[-200:] for ln in _all if "reuse size check" in ln or "reusing it instead of launching a second one" in ln]
    races = [ln for ln in _all if "PARALLEL LAUNCH RACE: firing" in ln]
    lp_idx = next((i for i, ln in enumerate(_all) if "launch_pod" in ln and "STEP " in ln), None)
    races_in_plan = [ln for ln in (_all[lp_idx:] if lp_idx is not None else []) if "PARALLEL LAUNCH RACE: firing" in ln]
    s["early_notes"] = f"start_pod_video fetched: {fetched[:1]} | early line: {early[:1]} | reuse check: {reuse[:2]} | races fired: {len(races)} (in plan: {len(races_in_plan)})"
    s["early_findings"] = []
    if not fetched:
        s["early_findings"].append("AI-INSTRUCTION FINDING: the AI did NOT call start_pod_video in its first fetch block")
    if not early:
        s["early_findings"].append("no 'Early VIDEO pod start' log line")
    if races_in_plan or (early and not reuse):
        probs.append(f"plan launch_pod did not reuse the early pod (races_in_plan={len(races_in_plan)}, reuse={len(reuse)})")
    gb = None
    if floor:
        m = re.search(r">=\s*([\d.]+)\s*GB", floor[-1])
        gb = float(m.group(1)) if m else None
    if gb is None and early:
        m = re.search(r"floor\s*([\d.]+)\s*GB", early[0])
        gb = float(m.group(1)) if m else None
    if gb is None:
        probs.append("no 'Per-job VRAM floor' or 'Early VIDEO pod start ... floor' line appeared within 90 s")
    elif gb > 48.0:
        probs.append(f"the largest-job VRAM floor is {gb} GB (> 48 GB card)")
    elif gb < 34.0:
        probs.append(f"the largest-job VRAM floor is only {gb} GB: the 2K H3 video job should size to about 36-38 GB")
    if any("Price guard (image)" in ln for ln in lines):
        probs.append("priced as an IMAGE job (Price guard (image))")
    if any("launch REFUSED" in ln for ln in lines_since(harness, win_start, "")):
        probs.append("the VRAM floor refused the launch")
    ev = (("; ".join(probs) + " | ") if probs else "") + f"{s.get('early_findings')} {s.get('early_notes')} | VIDEO {_describe(video)} auto_first_frame={p.get('auto_first_frame')} | STILL {_describe(still)} | Krea lora_strengths carried in the VIDEO params (note, not a failure): {bool(vparam_loras)} | price: {price[:2]} | floor: {floor[-1:]} | plan steps: {steps}"
    if probs:
        await _abort_paid(harness, "; ".join(probs)[:220])
    return {"ok": not probs, "evidence": ev}


async def check_wait_pod_and_start_render(harness: dict) -> dict:
    s = _s(harness)
    if s.get("abort"):
        return {"ok": False, "evidence": f"SKIPPED: paid part aborted after check 1 ({s['abort']})"}
    t0 = time.time()
    job = await _wait_job(harness, lambda j: str(j.get("job_id")) == s["still1"] and str(j.get("status")) in ("generating", "done", "failed"), 900.0, "the opening still to start rendering")
    s["t_render1"] = time.time()
    pod = harness["http_get"]("/api/pod/status") or {}
    s["pod"] = {"gpu": pod.get("gpu_label"), "cloud": pod.get("cloud_type"), "cost_per_hr": pod.get("cost_per_hr"), "pod_id": pod.get("pod_id")}
    lines = lines_since(harness, s["log_start"], "")
    boot = [ln for ln in lines if "Boot time recorded" in ln or "BOOT FAILURE" in ln or "boot-failure" in ln.lower()]
    s["boot_lines"] = boot[-4:]
    ok = str(job.get("status")) != "failed"
    gl = str(s["pod"].get("gpu") or "")
    try:
        cph = float(s["pod"].get("cost_per_hr") or 0)
    except (TypeError, ValueError):
        cph = 0.0
    if "48 GB" not in gl and "80 GB" not in gl and "96 GB" not in gl:
        ok = False
        s["pod_note"] = f"the pod is {gl!r}, not a 48 GB or larger card"
    if cph > 1.0:
        ok = False
    return {"ok": ok, "evidence": f"{s.get('pod_note', '')} opening still status={job.get('status')} after {time.time() - s['t_job1']:.0f} s from queueing ({time.time() - t0:.0f} s in this check); pod {s['pod']}; boot lines: {[b[-210:] for b in boot[-3:]]}"}


async def check_draft_plan(harness: dict) -> dict:
    s = _s(harness)
    if s.get("abort"):
        return {"ok": False, "evidence": f"SKIPPED: paid part aborted after check 1 ({s['abort']})"}
    known = {s["still1"], s["video1"]} - {""}
    # Time the draft request to hit the race the 4de3efb fix covers: the AI's reply (about 40-100 s) should land around the
    # moment still1 finishes while video1 still waits for it. Send 20 s after still1 started rendering.
    t_w = time.time()
    while time.time() - t_w < 300.0:
        j = _fresh(harness, s["still1"]) if s["still1"] else {}
        if str(j.get("status")) == "generating" or not j:
            break
        if str(j.get("status")) in TERMINAL_BAD + ("done",):
            break
        await asyncio.sleep(2.0)
    await asyncio.sleep(20.0)
    s["p2_sent_at"] = time.strftime("%H:%M:%S")
    blog(LABEL, f"sending the draft request at {s['p2_sent_at']} (still1 = {(_fresh(harness, s['still1']) or {}).get('status')}, video1 = {(_fresh(harness, s['video1']) or {}).get('status')})")
    await aflow.send_with_refusal_ladder(
        harness, LABEL, s["prompts"]["p2"], "p2",
        lambda: any(_is_video(j) and str(j.get("job_id")) not in known for j in aflow.queue_jobs(harness)),
        new_session=False,
    )
    still, video = await _wait_still_and_video(harness, known, 420.0, "p2")
    s["still2"], s["video2"] = str(still.get("job_id") or ""), str(video.get("job_id"))
    await asyncio.sleep(6.0)
    video = _fresh(harness, s["video2"])
    still = _fresh(harness, s["still2"]) if s["still2"] else {}
    p = video.get("params") or {}
    names = _flat_names(video)
    low_names = [n.lower() for n in names]
    model_only = [n.lower() for n in _model_names(video)]
    probs = []
    if (p.get("width"), p.get("height")) != (1344, 768):
        probs.append(f"draft size {p.get('width')}x{p.get('height')} (expected 1344x768)")
    if int(p.get("steps") or 0) != 4:
        probs.append(f"draft steps {p.get('steps')} (expected 4)")
    if not any("turbo_4step" in n for n in low_names):
        probs.append("the 4-step turbo LoRA is not attached")
    if any("turbo_8step" in n for n in low_names):
        probs.append("the 8-step turbo LoRA is attached")
    if any(any(k in n for k in IMAGE_STACK_KEYS) for n in model_only):
        probs.append("the draft video job lists image-stack models")
    if not still:
        probs.append("no separate still job for the draft")
    await asyncio.sleep(8.0)   # let the AI finish its reply text
    txt = await harness["driver"].read_messages()
    tail = txt[txt.rfind("DRAFT"):] if "DRAFT" in txt else txt[-2500:]
    low = tail.lower()
    says_framing = ("framing" in low) or ("draft" in low and ("check" in low or "preview" in low))
    offers_2k = any(k in low for k in ("2k", "2048", "re-render", "rerender", "full quality", "final render", "full-quality", "re render"))
    s["reply2"] = tail[-1800:]
    s["shot_plan2"] = await harness["driver"].screenshot(f"{LABEL}_after_prompt2")
    if not says_framing:
        probs.append("the AI reply does not call it a framing / draft check")
    if not offers_2k:
        probs.append("the AI reply does not offer the 2K re-render")
    return {"ok": not probs, "evidence": ("; ".join(probs) + " | " if probs else "") + f"VIDEO {_describe(video)} | STILL {_describe(still) if still else None} | reply tail: {tail[-500:]!r}"}


async def check_all_jobs_finish(harness: dict) -> dict:
    s = _s(harness)
    if s.get("abort"):
        return {"ok": False, "evidence": f"SKIPPED: paid part aborted after check 1 ({s['abort']})"}
    ids = {k: s.get(k) for k in ("still1", "video1", "still2", "video2")}
    deadline = time.time() + 1000.0
    last = ""
    err_since = None
    while time.time() < deadline:
        jobs = {str(j.get("job_id")): j for j in aflow.queue_jobs(harness)}
        st = {k: str((jobs.get(v) or {}).get("status")) for k, v in ids.items() if v}
        sig = " ".join(f"{k}={v}" for k, v in st.items())
        if sig != last:
            blog(LABEL, f"jobs: {sig}")
            last = sig
        # terminal = done / failed / cancelled / stopped / gone from the queue (e.g. auto-cleared)
        term = {k: (v in ("done",) + TERMINAL_BAD or v == "None") for k, v in st.items()}
        if sig != s.get("_sig4"):
            s["_sig4"], s["_sig4_t"] = sig, time.time()
        if st and all(term.values()):
            break
        if any(v in TERMINAL_BAD for v in st.values()) and not any(v in ("generating", "preparing", "pending", "queued") for v in st.values()):
            break
        if time.time() - s["_sig4_t"] > 60.0 and not any(v in ("generating", "preparing") for v in st.values()):
            blog(LABEL, f"no job is running and nothing changed for 60 s ({sig}) - stopping this check and tearing down")
            break
        pod = harness["http_get"]("/api/pod/status") or {}
        if str(pod.get("status")) == "error":
            if not harness.get("allow_boot_rerace"):
                return {"ok": False, "evidence": f"pod error: {pod.get('error')}"}
            if err_since is None:
                err_since = time.time()
            elif time.time() - err_since > 45.0:
                return {"ok": False, "evidence": f"pod stayed in error > 45 s: {pod.get('error')}"}
        else:
            err_since = None
        await asyncio.sleep(4.0)
    jobs = {str(j.get("job_id")): j for j in aflow.queue_jobs(harness)}
    res = {}
    for k, v in ids.items():
        j = jobs.get(v) or {}
        res[k] = j
        s["out_" + k] = (j.get("output_files") or [""])[0]
        s["date_" + k] = j.get("date") or ""
    if ids.get("still1") and not s.get("out_still1"):
        for _ln in lines_since(harness, s["log_start"], f"Job {ids['still1']} DONE"):
            _m = re.search(r"output file\(s\): (.+)$", _ln.strip())
            if _m:
                s["out_still1"] = _m.group(1).strip()
                res["still1"] = {"status": "done"}
                s["still1_from_log"] = True
    ok = all(str((res[k] or {}).get("status")) == "done" and bool(s["out_" + k]) for k in ids if ids[k])
    s["all_jobs_ok"] = ok
    if not ok:
        blog(LABEL, "a tracked job did not finish (" + sig + ") - stopping the pod now, never idle with a billing pod")
        try:
            await asyncio.wait_for(asyncio.to_thread(harness["terminate_pod"]), timeout=30.0)
        except Exception as exc:  # noqa: BLE001
            blog(LABEL, f"terminate_pod note: {exc}")
    # order: the opening still must finish before its video starts
    def _t(j, key):
        return j.get(key) or 0
    order = ""
    if res.get("still1") and res.get("video1"):
        order = f" | still1 finished_at={_t(res['still1'], 'finished_at'):.0f} video1 started_at={_t(res['video1'], 'started_at'):.0f}"
    s["s1_done"] = _t(res.get("still1") or {}, "finished_at")
    s["v1_start"] = _t(res.get("video1") or {}, "started_at")
    summary = "; ".join(f"{k}={(res[k] or {}).get('status')}->{s['out_' + k]}" for k in ids if ids[k])
    errs = [(k, (res[k] or {}).get("error")) for k in ids if (res[k] or {}).get("error")]
    kept = [ln.strip()[-230:] for ln in lines_since(harness, s["log_start"], "Kept finished still")]
    s["kept_lines"] = kept
    needs = any("needs scene 1" in str(e[1]) for e in errs)
    if needs:
        ok = False
    return {"ok": ok, "evidence": f"{summary}; errors: {errs}{order} | 'Kept finished still' lines: {kept[:2]} | first-frame-still failure present: {needs}"}


async def check_log_evidence(harness: dict) -> dict:
    s = _s(harness)
    if s.get("abort"):
        return {"ok": False, "evidence": f"SKIPPED: paid part aborted after check 1 ({s['abort']})"}
    lines = lines_since(harness, s["log_start"], "")

    def pick(needle: str) -> list[str]:
        return [ln.strip() for ln in lines if needle in ln]
    timing = pick("Video render timing")
    gst = [ln for ln in pick("[GpuStats]") if "video" in ln and "timing recorded" in ln]
    boot = pick("Boot time recorded")
    fails = pick("BOOT FAILURE")
    kind = [ln.strip()[-200:] for ln in lines if "user video threshold" in ln or "user image threshold" in ln]
    sizesrc = [ln.strip()[-190:] for ln in lines if "Size lookup for" in ln]
    floorv = [ln.strip()[-200:] for ln in lines if "Video VRAM floor (peak stage)" in ln]
    price = [ln.strip()[-170:] for ln in lines if "Price guard (video)" in ln]
    sidecar = [ln.strip()[-170:] for ln in lines if "video post title sidecar" in ln]
    if not sidecar:
        probs_pre = "no 'Wrote video post title sidecar' line"
    else:
        probs_pre = ""
    bad = [ln for ln in lines if any(k in ln for k in ("FAILED", "ERROR", "Traceback")) and "uvicorn.access" not in ln]
    probs = [probs_pre] if probs_pre else []
    nodl = [ln.strip()[-200:] for ln in lines if "did not accept the download" in ln or "HTTP 404" in ln and "download" in ln.lower()]
    if nodl:
        probs.append(f"pod refused a live download: {nodl[:2]}")
    extras = [ln.strip()[-200:] for ln in lines if "boot downloads — nothing to fetch" in ln or "will be fetched once ComfyUI is ready" in ln or "boot downloads - nothing to fetch" in ln or "outside the boot set" in ln]
    live_dl = [ln.strip()[-200:] for ln in lines if "[Server] Live download" in ln]
    kept = [ln.strip()[-200:] for ln in lines if "Kept finished still" in ln]
    aimodel = [ln.strip()[-160:] for ln in lines if any(k in ln.lower() for k in ("claude-haiku", "claude", "anthropic", "antigravity", "gemini"))][:4]
    if len(timing) < 2:
        probs.append(f"expected 2 'Video render timing' lines, found {len(timing)}")
    if not gst:
        probs.append("no '[GpuStats] video ... timing recorded' line")
    elif not all("norm" in ln and "factor" in ln for ln in gst):
        probs.append("a GpuStats timing line has no normalised value")
    # the "(user video threshold ...)" wording is logged only WHEN a boot failure is recorded; a boot inside the limit has no such line
    if fails and not any("user video threshold" in k for k in kind):
        probs.append("a boot failure was recorded but not with '(user video threshold ...)'")
    if fails and not (boot and s.get("all_jobs_ok")):
        probs.append(f"BOOT FAILURE line(s) present without later recovery: {fails[:2]}")
    boot_fail_summary = [f[-240:] for f in fails]
    ev = (f"render timing: {[t[-230:] for t in timing]}; gpustats: {[g[-330:] for g in gst]}; boot: {[b[-200:] for b in boot]}; "
          f"boot failures (re-raced={bool(fails and boot and s.get('all_jobs_ok'))}): {boot_fail_summary}; threshold-kind lines: {kind}; size lookups: {sizesrc[:6]}; video floor: {floorv[-2:]}; video price guard: {price[:2]}; sidecar: {sidecar[:2]}; pod {s.get('pod')}; configured video limit {s['prefs'].get('boot_failure_threshold_video_s')} s; extras handling: {extras[:4]}; live downloads: {live_dl[:6]}; Kept-finished-still: {kept[:2]}; AI engine lines: {aimodel}; p2 sent at {s.get('p2_sent_at')}; other WARN/ERROR lines: {[b[-160:] for b in bad[:6]]}")
    return {"ok": not probs, "evidence": ("; ".join(probs) + " | " if probs else "") + ev}


async def check_fresh_outputs_ui(harness: dict) -> dict:
    s = _s(harness)
    if s.get("abort"):
        return {"ok": False, "evidence": f"SKIPPED: paid part aborted after check 1 ({s['abort']})"}
    page = _pg(harness)
    probs, notes = [], []
    await page.evaluate("() => window.AH.openPage('create')")
    await asyncio.sleep(2.0)
    for w, hh in SIZES:
        await page.set_viewport_size({"width": w, "height": hh})
        await asyncio.sleep(2.5)
        info = await page.evaluate("""() => { const vids = [...document.querySelectorAll('#ah-outputs-panel .ah-out-thumb video.ah-out-vid')];
            const sub = (document.getElementById('ah-session-sub') || {}).innerText || '';
            const metas = [...document.querySelectorAll('#ah-outputs-panel .ah-out-plan-meta')].map(x => x.innerText);
            return { n: vids.length, loaded: vids.filter(v => v.classList.contains('loaded') && v.videoWidth > 0).length,
              stills: document.querySelectorAll('#ah-outputs-panel .ah-out-thumb img').length,
              missing: document.querySelectorAll('#ah-outputs-panel .ah-out-thumb-placeholder.missing').length,
              txt: /File missing/i.test(document.getElementById('ah-outputs-panel').innerText),
              sub, metas, badges: vids.map(v => (v.parentNode.querySelector('.ah-out-vid-dur') || {}).textContent || '') }; }""")
        await harness["driver"].screenshot(f"{LABEL}_fresh_outputs_{w}x{hh}")
        # chat Plan cards (403f2e8): video rows are muted first-frame <video> tiles, no broken-image icon
        pc = await page.evaluate("""() => { const root = document.getElementById('ah-chat') || document.body;
            const vids = [...root.querySelectorAll('.ah-ps-vid')];
            const imgs = [...root.querySelectorAll('.ah-ps-th img, .ah-ps-tn img, .ah-plan-strip img, .ah-ps-strip img')];
            const broken = imgs.filter(i => i.complete && i.naturalWidth === 0 && i.style.visibility !== 'hidden' && i.offsetParent !== null).length;
            const hiddenVid = vids.filter(v => v.style.visibility === 'hidden').length;
            const first = root.querySelector('.ah-ps-vid, .ah-ps-th, .ah-ps-tn'); if (first) first.scrollIntoView({block: 'center'});
            return { planVideos: vids.length, hiddenVideos: hiddenVid, loadedVideos: vids.filter(v => v.videoWidth > 0).length, imgs: imgs.length, brokenImgs: broken }; }""")
        await asyncio.sleep(1.0)
        await harness["driver"].screenshot(f"{LABEL}_plan_cards_{w}x{hh}")
        notes.append(f"{w}: chat plan cards {pc}")
        if pc["planVideos"] < 2 or pc["brokenImgs"] or pc["hiddenVideos"]:
            probs.append(f"{w}: plan card thumbnails {pc} (expected >=2 <video> tiles, no broken images)")
        wording = " ".join([info["sub"]] + info["metas"]).lower()
        if info["n"] < 2 or info["loaded"] < 2 or info["missing"] or info["txt"]:
            probs.append(f"{w}: tiles {info}")
        if "video" not in wording:
            probs.append(f"{w}: header wording never says 'video': sub={info['sub']!r} metas={info['metas']}")
        notes.append(f"{w}: {info['n']} video tiles ({info['loaded']} with a first frame), {info['stills']} still imgs, badges {info['badges']}, header={info['sub']!r}, plan metas={info['metas']}, missing={info['missing']}")
    # still vs first frame of its video (mean absolute difference on a 48x27 grid; 0 = identical)
    diff = await page.evaluate("""async () => {
        const imgs = [...document.querySelectorAll('#ah-outputs-panel .ah-out-thumb img')].filter(i => i.naturalWidth > 0);
        const vids = [...document.querySelectorAll('#ah-outputs-panel .ah-out-thumb video.ah-out-vid')].filter(v => v.videoWidth > 0);
        const grab = (el) => { const c = document.createElement('canvas'); c.width = 48; c.height = 27; const x = c.getContext('2d'); x.drawImage(el, 0, 0, 48, 27); return x.getImageData(0, 0, 48, 27).data; };
        const out = [];
        try { for (let vi = 0; vi < vids.length; vi++) { const d = [];
            const vd = grab(vids[vi]);
            for (let ii = 0; ii < imgs.length; ii++) { const id = grab(imgs[ii]); let sum = 0; for (let k = 0; k < id.length; k += 4) sum += Math.abs(id[k]-vd[k]) + Math.abs(id[k+1]-vd[k+1]) + Math.abs(id[k+2]-vd[k+2]); d.push(+(sum / (id.length / 4 * 3 * 255)).toFixed(3)); }
            out.push(d); } } catch (e) { return 'canvas error: ' + e; }
        return out; }""")
    notes.append(f"still-vs-first-frame diff matrix (rows = video tiles, cols = still tiles, 0 = identical): {diff}")
    # the custom player on the real fresh videos, opened the way a user does: a click on the card's thumbnail in Outputs
    for w, hh in SIZES:
        await page.set_viewport_size({"width": w, "height": hh})
        await asyncio.sleep(1.0)
        for tag, want_w, want_h in (("video1", 2048, 1152), ("video2", 1344, 768)):
            nm = Path(str(s.get("out_" + tag) or "")).name   # the card's data-out-name is the file NAME, not the full path
            if not nm:
                probs.append(f"{w} {tag}: the job has NO output file, nothing to open")
                continue
            card = await page.evaluate("""(nm) => { const c = [...document.querySelectorAll('#ah-outputs-panel .ah-out-card')].find(x => (x.getAttribute('data-out-name') || '') === nm);
                if (!c) return null; const t = c.querySelector('.ah-out-thumb'); t.scrollIntoView({block: 'center'}); return { title: (c.querySelector('.ah-out-title') || {}).textContent || '' }; }""", nm)
            if card is None:
                probs.append(f"{w} {tag}: no Outputs card for {nm}")
                continue
            await asyncio.sleep(0.6)
            await page.evaluate("""(nm) => { const c = [...document.querySelectorAll('#ah-outputs-panel .ah-out-card')].find(x => (x.getAttribute('data-out-name') || '') === nm); c.querySelector('.ah-out-thumb').click(); }""", nm)
            await asyncio.sleep(3.0)
            await page.evaluate("() => { if (document.activeElement && document.activeElement.blur) document.activeElement.blur(); }")
            await page.mouse.move(w / 2, hh / 2)
            await asyncio.sleep(0.8)
            st = await page.evaluate("""() => { const v = document.getElementById('ah-v-video'); const r = document.querySelector('#ah-v-stage .ahp');
                return { src: (v.currentSrc || '').split('/').pop().split('?')[0], dur: v.duration, w: v.videoWidth, h: v.videoHeight, muted: v.muted, paused: v.paused, bar: !!r && !r.hidden, t: v.currentTime }; }""")
            title = await page.evaluate("() => { const t = document.getElementById('ah-v-title'); return t ? t.textContent : ''; }")
            if (title or "").strip().lower() != card["title"].strip().lower():
                probs.append(f"{w} {tag}: viewer title {title!r} differs from the Outputs card title {card['title']!r}")
            await page.evaluate("() => document.querySelector('#ah-v-stage .ahp-infobtn').click()")
            await asyncio.sleep(0.4)
            rows = await page.evaluate("() => [...document.querySelectorAll('#ah-v-stage .ahp-info .ahp-ir')].map(r => r.innerText.replace(/\\s+/g, ' '))")
            await harness["driver"].screenshot(f"{LABEL}_fresh_player_{tag}_{w}x{hh}")
            await page.keyboard.press("Escape")
            await asyncio.sleep(0.6)
            if not (st["dur"] and st["w"] == want_w and st["h"] == want_h and not st["muted"] and not st["paused"] and st["bar"]):
                probs.append(f"{w} {tag}: player on the file: {st}")
            notes.append(f"{w} {tag}: viewer title {title!r} (card {card['title']!r}); player {st['w']}x{st['h']} dur {st['dur']:.2f}s muted={st['muted']} playing={not st['paused']}; info {rows}")
    return {"ok": not probs, "evidence": ("; ".join(probs) + " | " if probs else "") + " | ".join(notes)}

checks = [
    {"name": "1 chat video request without size -> still job + H3-only 2K 8-step video job", "fn": check_first_plan},
    {"name": "2 pod boots (video limit) and the opening still starts rendering", "fn": check_wait_pod_and_start_render},
    {"name": "3 draft request -> still + 1344x768 4 steps 4-step turbo and framing-check wording", "fn": check_draft_plan},
    {"name": "4 all four jobs finish", "fn": check_all_jobs_finish},
    {"name": "5 render timing, GpuStats normalised line, boot lines", "fn": check_log_evidence},
    {"name": "6 fresh outputs: tiles, header wording, still-vs-frame, custom player", "fn": check_fresh_outputs_ui},
]

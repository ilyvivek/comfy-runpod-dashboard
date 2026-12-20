"""CASES: batch1220_d_h3_chat_paid

PAID (ONE pod session, two video jobs) - proves the 2026-12-20 H3 defaults and video features with a real generation, started from the chat:
  1 Fresh chat: a detailed adult video request WITHOUT any size / steps  -> the queued job must be the H3 fp8 pruned checkpoint,
    2048x1152, 8 steps, no turbo LoRA (read from the queue job, not from the AI's words)
  2 While the first clip renders, a DRAFT request for a second shot -> 1344x768, 4 steps, the 4-step turbo LoRA, and the AI's reply says
    it is a framing check and offers the 2K re-render
  3 Both clips finish; boot time + boot-limit kind, "[GenerationQueue] Video render timing" and "[GpuStats] video ... timing recorded" lines
  4 The fresh outputs: tiles in the Outputs panel (screenshots, both screens) and the custom player on the real new file
The prompt text lives in scripts/test/results/b1220d_prompts.json (explicit, NOT committed).

Needs long caps:  CRD_TEST_CASE_TIMEOUT_S=3000  CRD_TEST_CHECK_TIMEOUT_S=1200   (no slow-boot opt-in: the 300 s video limit applies)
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
    harness["http_post"]("/api/settings/compute-provider", {"provider": "runpod_pod"})
    harness["http_post"]("/api/pods/parked/settings", {"park_enabled": False, "keep_warm_enabled": False, "keep_warm_minutes": 5, "parked_idle_terminate_minutes": 60})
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
        harness["http_post"]("/api/settings/compute-provider", {"provider": s.get("orig_provider") or "modal"})
    finally:
        await aflow.standard_teardown(harness, LABEL)


async def _wait_job(harness: dict, pred, timeout_s: float, what: str):
    deadline = time.time() + timeout_s
    last = ""
    while time.time() < deadline:
        jobs = aflow.queue_jobs(harness)
        sig = ",".join(f"{j.get('job_id')}={j.get('status')}" for j in jobs)
        if sig != last:
            blog(LABEL, f"queue: {sig or '(empty)'}")
            last = sig
        for j in jobs:
            if pred(j):
                return j
        pod = harness["http_get"]("/api/pod/status") or {}
        if str(pod.get("status")) == "error":
            raise RuntimeError(f"pod error while waiting for {what}: {pod.get('error')}")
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


def _plan_steps_from_log(harness: dict, start_idx: int) -> list[str]:
    out = []
    for ln in lines_since(harness, start_idx, "STEP "):
        m = re.search(r"Run \S+ STEP (\d+)/(\d+): (\w+) (\{.*)", ln)
        if m:
            out.append(f"{m.group(1)}:{m.group(3)} {m.group(4)[:170]}")
    return out


async def check_first_clip_defaults(harness: dict) -> dict:
    s = _s(harness)
    job = await _send_and_wait_for_job(harness, s["prompts"]["p1"], "p1", set())
    s["job1"] = str(job.get("job_id"))
    s["t_job1"] = time.time()
    await asyncio.sleep(2.0)
    job = next((j for j in aflow.queue_jobs(harness) if str(j.get("job_id")) == s["job1"]), job)
    p = job.get("params") or {}
    flat = _flat_names(job)
    names = [n.lower() for n in flat]
    probs = []
    if not any(FP8 in n for n in flat):
        probs.append(f"checkpoint is not {FP8}")
    for need in ("qwen3vl_32b_minimax_h3", "minimax_h3_video_vae", "minimax_h3_audio_vae"):
        if not any(need in n for n in names):
            probs.append(f"missing {need}")
    image_stack = [n for n in names if any(k in n for k in ("krea", "qwen3vl_4b", "qwen_image_vae", "snofs", "areola", "nipples"))]
    if image_stack:
        probs.append(f"IMAGE-stack models are queued: {image_stack[:5]}")
    if (p.get("width"), p.get("height")) != (2048, 1152):
        probs.append(f"size {p.get('width')}x{p.get('height')} (expected 2048x1152)")
    if int(p.get("steps") or 0) != 8:
        probs.append(f"steps {p.get('steps')} (expected 8)")
    if str(p.get("sampler")) != "res_multistep" or str(p.get("scheduler")) != "simple":
        probs.append(f"sampler/scheduler {p.get('sampler')}/{p.get('scheduler')} (expected res_multistep/simple)")
    frames = int(p.get("frames") or p.get("length") or 0)
    if frames <= 0:
        probs.append("no frames in the job (it is an image job)")
    if any("turbo" in n for n in names):
        probs.append("a turbo LoRA is attached")
    lines = lines_since(harness, s["log_start"], "")
    price = [ln.strip()[-170:] for ln in lines if "Price guard (" in ln]
    if any("Price guard (image)" in ln for ln in lines):
        probs.append("priced as an IMAGE job (Price guard (image))")
    floor = [ln.strip()[-200:] for ln in lines if "VRAM floor" in ln or "launch REFUSED" in ln]
    if any("REFUSED" in ln for ln in floor):
        probs.append("the VRAM floor refused the launch")
    steps = _plan_steps_from_log(harness, s["log_start"])
    reply = await harness["driver"].read_messages()
    s["reply1"] = reply[-1500:]
    s["shot_plan1"] = await harness["driver"].screenshot(f"{LABEL}_after_prompt1")
    ev = ("; ".join(probs) + " | " if probs else "") + _describe(job) + f" | price guard lines: {price[:2]} | floor lines: {floor[-2:]} | plan steps: {steps}"
    if probs:
        await _abort_paid(harness, "; ".join(probs)[:200])
    return {"ok": not probs, "evidence": ev}


async def check_wait_pod_and_start_render(harness: dict) -> dict:
    s = _s(harness)
    if s.get("abort"):
        return {"ok": False, "evidence": f"SKIPPED: paid part aborted after check 1 ({s['abort']})"}
    t0 = time.time()
    job = await _wait_job(harness, lambda j: str(j.get("job_id")) == s["job1"] and str(j.get("status")) in ("generating", "done", "failed"), 700.0, "first clip to start rendering")
    s["t_render1"] = time.time()
    pod = harness["http_get"]("/api/pod/status") or {}
    s["pod"] = {"gpu": pod.get("gpu_label"), "cloud": pod.get("cloud_type"), "cost_per_hr": pod.get("cost_per_hr"), "pod_id": pod.get("pod_id")}
    lines = lines_since(harness, s["log_start"], "")
    boot = [ln for ln in lines if "Boot time recorded" in ln or "BOOT FAILURE" in ln or "boot-failure" in ln.lower()]
    s["boot_lines"] = boot[-4:]
    ok = str(job.get("status")) != "failed"
    return {"ok": ok, "evidence": f"first clip status={job.get('status')} after {time.time() - s['t_job1']:.0f} s from queueing ({time.time() - t0:.0f} s in this check); pod {s['pod']}; boot lines: {[b[-210:] for b in boot[-3:]]}"}


async def check_draft_clip_settings(harness: dict) -> dict:
    s = _s(harness)
    if s.get("abort"):
        return {"ok": False, "evidence": f"SKIPPED: paid part aborted after check 1 ({s['abort']})"}
    known = {s["job1"]}
    t_send = time.time()
    await aflow.step_send_prompt(harness, s["prompts"]["p2"], f"{LABEL}_p2", 25.0)
    job = await _send_and_wait_for_job_after(harness, known, 420.0)
    s["job2"] = str(job.get("job_id"))
    await asyncio.sleep(3.0)
    job = next((j for j in aflow.queue_jobs(harness) if str(j.get("job_id")) == s["job2"]), job)
    p = job.get("params") or {}
    names = _flat_names(job)
    probs = []
    if (p.get("width"), p.get("height")) != (1344, 768):
        probs.append(f"size {p.get('width')}x{p.get('height')} (expected 1344x768)")
    if int(p.get("steps") or 0) != 4:
        probs.append(f"steps {p.get('steps')} (expected 4)")
    if not any("turbo_4step" in n for n in names):
        probs.append("the 4-step turbo LoRA is not attached")
    if any("turbo_8step" in n for n in names):
        probs.append("the 8-step turbo LoRA is attached")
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
    return {"ok": not probs, "evidence": ("; ".join(probs) + " | " if probs else "") + _describe(job) + f" | reply tail: {tail[-500:]!r}"}


async def _send_and_wait_for_job_after(harness: dict, known_ids: set[str], timeout_s: float) -> dict:
    deadline = time.time() + timeout_s
    nudged = False
    t0 = time.time()
    while time.time() < deadline:
        for j in aflow.queue_jobs(harness):
            if str(j.get("job_id")) not in known_ids:
                return j
        if not nudged and time.time() - t0 > 170.0:
            await harness["driver"].send_prompt("Yes, go ahead with your best choices.", timeout_s=20.0)
            nudged = True
        await asyncio.sleep(2.0)
    raise TimeoutError("the draft request did not queue a job in time")


async def check_both_clips_finish(harness: dict) -> dict:
    s = _s(harness)
    if s.get("abort"):
        return {"ok": False, "evidence": f"SKIPPED: paid part aborted after check 1 ({s['abort']})"}
    deadline = time.time() + 1000.0
    last = ""
    while time.time() < deadline:
        jobs = {str(j.get("job_id")): j for j in aflow.queue_jobs(harness)}
        j1, j2 = jobs.get(s["job1"]), jobs.get(s["job2"])
        sig = f"{(j1 or {}).get('status')}/{(j2 or {}).get('status')}"
        if sig != last:
            blog(LABEL, f"clips: 2K={sig.split('/')[0]} draft={sig.split('/')[1]}")
            last = sig
        if j1 and j2 and str(j1.get("status")) in ("done", "failed") and str(j2.get("status")) in ("done", "failed"):
            break
        pod = harness["http_get"]("/api/pod/status") or {}
        if str(pod.get("status")) == "error":
            return {"ok": False, "evidence": f"pod error: {pod.get('error')}"}
        await asyncio.sleep(4.0)
    jobs = {str(j.get("job_id")): j for j in aflow.queue_jobs(harness)}
    j1, j2 = jobs.get(s["job1"]) or {}, jobs.get(s["job2"]) or {}
    s["out1"], s["out2"] = (j1.get("output_files") or [""])[0], (j2.get("output_files") or [""])[0]
    s["date1"], s["date2"] = j1.get("date") or "", j2.get("date") or ""
    ok = str(j1.get("status")) == "done" and str(j2.get("status")) == "done" and bool(s["out1"]) and bool(s["out2"])
    return {"ok": ok, "evidence": f"2K clip {j1.get('status')} -> {s['out1']}; draft clip {j2.get('status')} -> {s['out2']}; errors: {j1.get('error')!r} / {j2.get('error')!r}"}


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
    bad = [ln for ln in lines if any(k in ln for k in ("FAILED", "ERROR", "Traceback")) and "uvicorn.access" not in ln]
    probs = []
    if len(timing) < 2:
        probs.append(f"expected 2 'Video render timing' lines, found {len(timing)}")
    if not gst:
        probs.append("no '[GpuStats] video ... timing recorded' line")
    elif not all("norm" in ln and "factor" in ln for ln in gst):
        probs.append("a GpuStats timing line has no normalised value")
    if fails:
        probs.append(f"BOOT FAILURE line(s) present: {fails[:2]}")
    ev = (f"render timing: {[t[-230:] for t in timing]}; gpustats: {[g[-330:] for g in gst]}; boot: {[b[-200:] for b in boot]}; "
          f"boot failure lines: {len(fails)}; pod {s.get('pod')}; limit kind used by the watchdog = video (limit {s['prefs'].get('boot_failure_threshold_video_s')} s); other WARN/ERROR lines: {[b[-160:] for b in bad[:6]]}")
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
            return { n: vids.length, loaded: vids.filter(v => v.classList.contains('loaded') && v.videoWidth > 0).length,
              missing: document.querySelectorAll('#ah-outputs-panel .ah-out-thumb-placeholder.missing').length,
              txt: /File missing/i.test(document.getElementById('ah-outputs-panel').innerText),
              badges: vids.map(v => (v.parentNode.querySelector('.ah-out-vid-dur') || {}).textContent || '') }; }""")
        await harness["driver"].screenshot(f"{LABEL}_fresh_outputs_{w}x{hh}")
        if info["n"] < 2 or info["loaded"] < 2 or info["missing"] or info["txt"]:
            probs.append(f"{w}: tiles {info}")
        notes.append(f"{w}: {info['n']} tiles, {info['loaded']} with a first frame, badges {info['badges']}, missing={info['missing']}")
    # the custom player on the real fresh 2K file
    for w, hh in SIZES:
        await page.set_viewport_size({"width": w, "height": hh})
        await asyncio.sleep(1.0)
        await page.evaluate("([a, b]) => window.AHG.openViewerWithList([a, b].map(x => ({name: x.name, date: x.date})), 0)",
                            [{"name": s["out1"], "date": s["date1"]}, {"name": s["out2"], "date": s["date2"]}])
        await asyncio.sleep(2.5)
        await page.evaluate("() => { if (document.activeElement && document.activeElement.blur) document.activeElement.blur(); }")
        await page.mouse.move(w / 2, hh / 2)
        await asyncio.sleep(0.8)
        st = await page.evaluate("""() => { const v = document.getElementById('ah-v-video'); const r = document.querySelector('#ah-v-stage .ahp');
            const rows = [...document.querySelectorAll('#ah-v-stage .ahp-info .ahp-ir')];
            return { dur: v.duration, w: v.videoWidth, h: v.videoHeight, muted: v.muted, paused: v.paused, bar: !!r && !r.hidden, t: v.currentTime }; }""")
        await page.evaluate("() => document.querySelector('#ah-v-stage .ahp-infobtn').click()")
        await asyncio.sleep(0.4)
        rows = await page.evaluate("() => [...document.querySelectorAll('#ah-v-stage .ahp-info .ahp-ir')].map(r => r.innerText.replace(/\\s+/g, ' '))")
        await harness["driver"].screenshot(f"{LABEL}_fresh_player_{w}x{hh}")
        await page.keyboard.press("Escape")
        await asyncio.sleep(0.6)
        if not (st["dur"] and st["w"] == 2048 and st["h"] == 1152 and not st["muted"] and not st["paused"] and st["bar"]):
            probs.append(f"{w}: player on the 2K file: {st}")
        notes.append(f"{w}: player {st['w']}x{st['h']} dur {st['dur']:.2f}s muted={st['muted']} playing={not st['paused']}; info {rows}")
    return {"ok": not probs, "evidence": ("; ".join(probs) + " | " if probs else "") + " | ".join(notes)}


checks = [
    {"name": "1 chat video request without size -> 2K 8 steps fp8 no turbo", "fn": check_first_clip_defaults},
    {"name": "2 pod boots (video limit) and the 2K clip starts rendering", "fn": check_wait_pod_and_start_render},
    {"name": "3 draft request -> 1344x768 4 steps 4-step turbo and framing-check wording", "fn": check_draft_clip_settings},
    {"name": "4 both clips finish", "fn": check_both_clips_finish},
    {"name": "5 render timing, GpuStats normalised line, boot lines", "fn": check_log_evidence},
    {"name": "6 fresh outputs: tiles and custom player on the real files", "fn": check_fresh_outputs_ui},
]

"""CASES: batch1213_k_early_pod_paid

PAID (ONE pod session, one image) — the real "Create image" request with NO pod running,
through the real UI. Proves the AI-controlled early pod start end to end, from the log of
this very run:

  1 start_pod is fetched by the AI, once, before any plan runs
  2 the hand-off is a BACKGROUND one: the AI's work carried on while the GPU race was
    still in flight, and the early start logs its own outcome (GPU won, pod id, seconds)
  3 the Generation card / boot lights appear for the early start (screenshot saved)
  4 exactly ONE GPU race in the whole run, started BEFORE the plan; the plan's launch_pod
    step waited for / reused it
  5 the image is saved, and BOTH previews (360 and 1280) exist in dist/thumbnails
    without the viewer ever being opened
  6 the agent run finishes 'done' and the pod is terminated when the queue drains

The harness teardown ALWAYS terminates the pod and verifies through the RunPod REST API.
Prompt: "Create image" (CRD_TEST_PROMPT may override). Budget: 6 minutes from the send.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1213_k_early_pod_paid
"""
from __future__ import annotations

import asyncio
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import ROOT, blog  # noqa: E402

name = "batch1213_k_early_pod_paid"
LABEL = "batch1213_k"
PROMPT = os.getenv("CRD_TEST_PROMPT", "Create image")
TIMEOUT_MIN = float(os.getenv("CRD_TEST_TIMEOUT_MIN", "6"))


def _k(h: dict) -> dict:
    return h.setdefault("k", {})


def _lines(h: dict) -> list[str]:
    return h["log_watcher"].raw_lines


def _since(h: dict, needle: str) -> list[tuple[int, str]]:
    s = _k(h).get("send_idx", 0)
    return [(i, l) for i, l in enumerate(_lines(h)) if i >= s and needle in l]


async def _wait_line(h: dict, needle: str, timeout_s: float) -> tuple[int, str] | None:
    end = time.time() + timeout_s
    while time.time() < end:
        hit = _since(h, needle)
        if hit:
            return hit[0]
        await asyncio.sleep(0.5)
    return None


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)
    harness["default_model"] = aflow.read_default_model(harness)
    res = harness["http_post"]("/api/assistant/model", {"model": harness["default_model"]})
    blog(LABEL, f"setup: AI model set to the env default {harness['default_model']} -> {str(res)[:80]}")
    harness["k"] = {}


async def teardown(harness: dict) -> None:
    await aflow.standard_teardown(harness, LABEL)


async def _check_send(harness: dict) -> dict:
    pod = harness["http_get"]("/api/pod/status") or {}
    if str(pod.get("status") or "offline") not in ("offline", ""):
        return {"ok": False, "evidence": f"a pod is already {pod.get('status')} before the prompt — the early start cannot be tested"}
    _k(harness)["send_idx"] = len(_lines(harness))
    _k(harness)["t_send"] = time.time()
    _k(harness)["thumbs_before"] = {p.name for p in (ROOT / "dist" / "thumbnails").glob("*.jpg")}
    model = await aflow.step_send_prompt(harness, PROMPT, LABEL, TIMEOUT_MIN)
    return {"ok": True, "evidence": f"prompt {PROMPT!r} sent with no pod running; AI model {model}"}


async def _check_start_pod_fetched(harness: dict) -> dict:
    hit = await _wait_line(harness, "[ContextFetch] start_pod (requested by the AI)", 150.0)
    if hit is None:
        return {"ok": False, "evidence": "the AI never fetched start_pod within 150 s of the prompt"}
    n = len(_since(harness, "[ContextFetch] start_pod (requested by the AI)"))
    started = _since(harness, "AI-requested early pod start with the default stack")
    runs = _since(harness, "] Run ")  # any agent run line before it?
    early_run = [i for i, l in runs if "started (goal" in l and i < hit[0]]
    if n != 1:
        return {"ok": False, "evidence": f"start_pod was fetched {n} times (expected exactly 1)"}
    if early_run:
        return {"ok": False, "evidence": "an agent run had already started before start_pod was fetched"}
    if not started:
        return {"ok": False, "evidence": "the early start was fetched but did not log 'AI-requested early pod start with the default stack'"}
    before = [l for i, l in _since(harness, "[ContextFetch]") if i < hit[0]]
    _k(harness)["hand_idx"] = hit[0]
    return {"ok": True, "evidence": f"start_pod fetched once, {time.time() - _k(harness)['t_send']:.0f}s after the prompt, ahead of any plan; {len(before)} other fetch receipt(s) logged before it. {hit[1].strip()[-140:]}"}


async def _check_background(harness: dict) -> dict:
    handed = await _wait_line(harness, "handing the launch to a BACKGROUND task", 30.0)
    if handed is None:
        return {"ok": False, "evidence": "no 'handing the launch to a BACKGROUND task' line"}
    end = await _wait_line(harness, "The early launch finished in", 240.0)
    failed = _since(harness, "The early launch FAILED")
    if end is None:
        return {"ok": False, "evidence": ("the early launch FAILED: " + failed[0][1].strip()[-200:]) if failed else "the early launch outcome line never appeared within 240 s"}
    lines = _lines(harness)
    ai_activity = [i for i in range(handed[0] + 1, end[0]) if any(k in lines[i] for k in ("[ContextFetch]", "Streaming chat to OpenRouter", "Sending chat to OpenRouter", "FULL PLAN"))
                   and "start_pod" not in lines[i]]
    if not ai_activity:
        return {"ok": False, "evidence": f"no AI work (fetch / model call / plan) was logged between the hand-off and the race result — the AI may have waited for the race. outcome: {end[1].strip()[-160:]}"}
    return {"ok": True, "evidence": f"{len(ai_activity)} AI log line(s) between the hand-off (log line {handed[0]}) and the race result (line {end[0]}), e.g. {lines[ai_activity[0]].strip()[-110:]}; outcome: {end[1].strip()[-150:]}"}


async def _check_card_visible(harness: dict) -> dict:
    drv = harness["driver"]
    end = time.time() + 60.0
    seen = False
    while time.time() < end:
        seen = await asyncio.wait_for(drv.page.evaluate("() => !!document.querySelector('.gen-progress-card') || !!window.__earlyPodActive"), 15.0)
        if seen:
            break
        await asyncio.sleep(1.0)
    shot = ""
    try:
        shot = await drv.screenshot("batch1213_early_pod_boot_card")
    except Exception as exc:  # noqa: BLE001
        shot = f"(screenshot failed: {exc})"
    if not seen:
        return {"ok": False, "evidence": f"no Generation card / early-pod flag in the page 60 s after the race result. screenshot: {shot}"}
    return {"ok": True, "evidence": f"the Generation card / early-pod flag is present while the pod boots. screenshot to review: {shot}"}


async def _check_one_race_and_reuse(harness: dict) -> dict:
    plan = await _wait_line(harness, "FULL PLAN", 240.0)
    if plan is None:
        return {"ok": False, "evidence": "the AI never produced an agent plan ('FULL PLAN' line) within 240 s"}
    reuse = await _wait_line(harness, "launch_pod: ", 150.0)
    await asyncio.sleep(3.0)
    races = _since(harness, "PARALLEL LAUNCH RACE: firing")
    if len(races) != 1:
        return {"ok": False, "evidence": f"expected exactly 1 GPU race in this run, found {len(races)}"}
    if races[0][0] > plan[0]:
        return {"ok": False, "evidence": "the GPU race started AFTER the plan was logged — the early start did not run ahead of the plan"}
    waited = _since(harness, "launch_pod: waiting for the early race already in flight")
    reused = _since(harness, "REUSING it, no second launch")
    if not (waited or reused):
        return {"ok": False, "evidence": "the plan's launch_pod step logged neither 'waiting for the early race' nor 'REUSING it'"}
    _k(harness)["race_count"] = len(races)
    return {"ok": True, "evidence": f"1 race (log line {races[0][0]}) before the plan (line {plan[0]}); launch_pod: " + ("waited for the in-flight race; " if waited else "") + ("reused the running pod" if reused else "")}


async def _check_image_and_previews(harness: dict) -> dict:
    path = await aflow.step_wait_image(harness, LABEL)
    if not path:
        return {"ok": False, "evidence": "no new file appeared in outputs/"}
    p = Path(path)
    tdir = ROOT / "dist" / "thumbnails"
    want = [f"{p.parent.name}__{p.stem}.jpg", f"{p.parent.name}__{p.stem}__1280.jpg"]
    end = time.time() + 40.0
    while time.time() < end:
        have = [w for w in want if (tdir / w).is_file()]
        if len(have) == 2:
            break
        await asyncio.sleep(1.0)
    missing = [w for w in want if not (tdir / w).is_file()]
    if missing:
        return {"ok": False, "evidence": f"image saved ({p.name}) but these previews are missing 40 s later: {missing}"}
    opened = _since(harness, "[Dashboard] Viewer opened")
    pre = _since(harness, "[Gallery] Pre-built metadata and both thumbnail sizes")
    if opened:
        return {"ok": False, "evidence": "the viewer was opened during the run, so the previews cannot be credited to the pre-build"}
    return {"ok": True, "evidence": f"saved {p.name}; both previews exist ({want[0]}, {want[1]}) with the viewer never opened; pre-build log lines: {len(pre)}"}


async def _check_done_and_stopped(harness: dict) -> dict:
    status = await aflow.step_wait_run_done(harness, LABEL, extra_wait_s=120.0)
    if status != "done":
        return {"ok": False, "evidence": f"the agent run finished with status {status!r}"}
    gone = await aflow.step_wait_pod_gone(harness, LABEL, timeout_s=180.0)
    drained = _since(harness, "generation queue drained")
    races = len(_since(harness, "PARALLEL LAUNCH RACE: firing"))
    if races != 1:
        return {"ok": False, "evidence": f"the whole run used {races} GPU races (expected 1)"}
    return {"ok": True, "evidence": f"run 'done'; pod offline ({gone}); queue-drain auto-stop lines: {len(drained)}; GPU races in the run: {races}"}


checks = [
    {"name": "setup: prompt sent with no pod running", "fn": _check_send},
    {"name": "D: start_pod fetched exactly once, in the first fetch round, ahead of any plan", "fn": _check_start_pod_fetched},
    {"name": "D: the start is handed to a BACKGROUND task and the AI carries on during the race", "fn": _check_background},
    {"name": "D: the Generation card / boot lights show for the early start", "fn": _check_card_visible},
    {"name": "D: exactly one GPU race, before the plan; the plan's launch_pod waits/reuses", "fn": _check_one_race_and_reuse},
    {"name": "A: image saved; both previews (360 + 1280) exist without opening the viewer", "fn": _check_image_and_previews},
    {"name": "D: run finishes 'done' and the pod is terminated when the queue drains", "fn": _check_done_and_stopped},
]

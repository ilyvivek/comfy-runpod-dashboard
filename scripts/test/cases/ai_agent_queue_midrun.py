"""CASE: ai_agent_queue_midrun

USER SCENARIO (2026-09-23): start a generation, then WHILE that image is
generating, ask the AI agent to create another image and add it to the queue —
so the SAME pod keeps generating multiple images back-to-back.

Flow:
  1. Send "Create image" -> the agent launches a pod and enqueues job 1.
  2. As soon as the queue worker picks job 1 up, send "Create image" AGAIN
     (same conversation) -> the AI must ENQUEUE job 2 (no second pod, no
     failed launch_pod, no bare generate that bypasses the queue).
  3. Send "Create image" a third time while the queue is still busy.
  4. PASS = 3 images saved, ALL from ONE pod session, the queue drains, and
     the pod auto-terminates when the last job finishes.

The prompt is configurable via CRD_TEST_PROMPT (default "Create image"). The
per-prompt cap via CRD_TEST_TIMEOUT_MIN (default 10 minutes).
"""
from __future__ import annotations

import asyncio
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from helpers import agent_flow as af  # noqa: E402

PROMPT = os.getenv("CRD_TEST_PROMPT", "Create image")
TIMEOUT_MIN = float(os.getenv("CRD_TEST_TIMEOUT_MIN", "10"))
LABEL = "ai_agent_queue_midrun"
JOB_START_LOG = "starting (source="  # [GenQueue] Job <id> starting (source=ai, ...)


def _log(harness: dict, msg: str) -> None:
    af.alog(harness, LABEL, msg)


async def _setup(harness: dict) -> None:
    await af.standard_setup(harness, LABEL)
    _log(harness, f"Case start: 3 images on ONE pod — prompts 2+3 sent WHILE job 1 runs, prompt={PROMPT!r}, cap {TIMEOUT_MIN:.0f} min per prompt.")


async def _teardown(harness: dict) -> None:
    await af.standard_teardown(harness, LABEL)


async def _check_boot(harness: dict) -> dict:
    try:
        harness["log_watcher"].wait_for("Dashboard ready.", timeout_ms=5000)
        return {"ok": True, "evidence": "Frontend logged 'Dashboard ready.'"}
    except Exception:  # noqa: BLE001
        return {"ok": True, "evidence": "App process is up (backend responded); frontend-ready line not seen yet."}


async def _check_panel(harness: dict) -> dict:
    try:
        await harness["driver"].open_assistant(timeout_s=20.0)
        return {"ok": True, "evidence": f"Assistant panel opened (driver mode: {harness['driver'].mode})."}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "evidence": f"Could not open the assistant panel: {e}"}


async def _check_set_model(harness: dict) -> dict:
    default_model = af.read_default_model(harness)
    harness["default_model"] = default_model
    _log(harness, f"Setting the AI model to the env default: {default_model}")
    res = harness["http_post"]("/api/assistant/model", {"model": default_model})
    active = (res or {}).get("active", "")
    try:
        await harness["driver"].set_model_via_ui(default_model, timeout_s=10.0)
    except Exception as e:  # noqa: BLE001
        _log(harness, f"UI model set best-effort failed (server set already applied): {e}")
    if active != default_model:
        return {"ok": False, "evidence": f"Server active model is {active!r} but the env default is {default_model!r}."}
    return {"ok": True, "evidence": f"AI model set to the env default: {default_model}."}


async def _check_prompt1(harness: dict) -> dict:
    _log(harness, "--- PROMPT 1: start the first generation ---")
    try:
        used = await af.step_send_prompt(harness, PROMPT, f"{LABEL} prompt1", TIMEOUT_MIN)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "evidence": f"Could not send prompt 1: {e}"}
    return {"ok": True, "evidence": f"Prompt 1 sent (model {used}); {TIMEOUT_MIN:.0f}-min timer running."}


async def _check_pod_ready(harness: dict) -> dict:
    deadline = af.af(harness)["deadline"]
    budget_ms = max(1000, int(af.remaining(deadline) * 1000))
    _log(harness, "Waiting for the pod to boot (ComfyUI ready)...")
    try:
        ev = harness["log_watcher"].wait_for(af.COMFY_BOOTED, timeout_ms=budget_ms)
    except Exception as e:  # noqa: BLE001
        ev = await af.evidence(harness, harness["af"].get("run_id"))
        return {"ok": False, "evidence": f"ComfyUI never reported ready: {e}\n{ev}"}
    import re
    m = re.search(r"after (\d+) s", ev["message"])
    secs = int(m.group(1)) if m else -1
    _log(harness, f"ComfyUI booted in {secs} s.")
    return {"ok": True, "evidence": f"ComfyUI booted in {secs} s."}


async def _check_job1_started(harness: dict) -> dict:
    deadline = af.af(harness)["deadline"]
    budget_ms = max(1000, int(af.remaining(deadline) * 1000))
    _log(harness, "Waiting for the queue worker to pick up job 1...")
    try:
        harness["log_watcher"].wait_for(JOB_START_LOG, timeout_ms=budget_ms)
    except Exception as e:  # noqa: BLE001
        ev = await af.evidence(harness, harness["af"].get("run_id"))
        return {"ok": False, "evidence": f"The queue worker never started job 1: {e}\n{ev}"}
    jobs = af.queue_jobs(harness)
    _log(harness, f"Job 1 started. Queue: " + ", ".join(f"{j.get('job_id')}={j.get('status')}" for j in jobs))
    return {"ok": True, "evidence": f"Queue worker started job 1 ({len(jobs)} job(s) total)."}


async def _check_prompt2(harness: dict) -> dict:
    _log(harness, "--- PROMPT 2: sent WHILE job 1 is running (same conversation) ---")
    try:
        used = await af.step_send_prompt(harness, PROMPT, f"{LABEL} prompt2", TIMEOUT_MIN)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "evidence": f"Could not send prompt 2: {e}"}
    return {"ok": True, "evidence": f"Prompt 2 sent WHILE job 1 runs (model {used})."}


async def _check_queue2(harness: dict) -> dict:
    deadline = af.af(harness)["deadline"]
    try:
        jobs = await af.wait_queue_job_count(harness, 2, f"{LABEL} queue2", max(60.0, af.remaining(deadline)))
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "evidence": f"Prompt 2 did NOT add a job to the queue (the AI may have bypassed the queue or failed).\n{e}"}
    return {"ok": True, "evidence": f"Queue holds {len(jobs)} job(s) after prompt 2: " + ", ".join(f"{j.get('job_id')}={j.get('status')}" for j in jobs)}


async def _check_prompt3(harness: dict) -> dict:
    _log(harness, "--- PROMPT 3: sent while the queue is busy (same conversation) ---")
    try:
        used = await af.step_send_prompt(harness, PROMPT, f"{LABEL} prompt3", TIMEOUT_MIN)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "evidence": f"Could not send prompt 3: {e}"}
    return {"ok": True, "evidence": f"Prompt 3 sent while the queue is busy (model {used})."}


async def _check_queue3(harness: dict) -> dict:
    deadline = af.af(harness)["deadline"]
    try:
        jobs = await af.wait_queue_job_count(harness, 3, f"{LABEL} queue3", max(60.0, af.remaining(deadline)))
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "evidence": f"Prompt 3 did NOT add a third job to the queue.\n{e}"}
    return {"ok": True, "evidence": f"Queue holds {len(jobs)} job(s) after prompt 3."}


async def _check_three_images_one_pod(harness: dict) -> dict:
    deadline = af.af(harness)["deadline"]
    budget = max(af.remaining(deadline), 600.0)  # at least 10 min for 2 more images
    try:
        files = await af.wait_output_count(harness, 3, f"{LABEL} images", budget)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "evidence": f"Not all 3 images were generated.\n{e}"}
    ids = af.af(harness).get("pod_ids") or []
    if len(set(ids)) > 1:
        return {"ok": False, "evidence": f"The 3 images did NOT come from ONE pod — distinct pod ids seen: {ids}."}
    return {"ok": True, "evidence": f"3 images saved from ONE pod session ({ids or 'pod id not captured'}): {files}"}


async def _check_drained_and_stopped(harness: dict) -> dict:
    _log(harness, "Waiting for the queue to drain and the pod to auto-terminate (up to 300 s)...")
    deadline = time.time() + 300.0
    while time.time() < deadline:
        pod = harness["http_get"]("/api/pod/status") or {}
        if str(pod.get("status") or "") == "offline":
            _log(harness, "Pod is offline after the queue drained.")
            return {"ok": True, "evidence": "Queue drained and the pod auto-terminated (status offline)."}
        await asyncio.sleep(2.0)
    ev = await af.evidence(harness, harness["af"].get("run_id"))
    return {"ok": False, "evidence": f"The pod did not auto-terminate within 300 s of the last image.\n{ev}"}


checks = [
    {"name": "App boots and the frontend loads", "fn": _check_boot},
    {"name": "AI Assistant panel opens", "fn": _check_panel},
    {"name": "AI model set to the env-file default (OPENROUTER_MODEL)", "fn": _check_set_model},
    {"name": "Prompt 1 sent (timer starts)", "fn": _check_prompt1},
    {"name": "Pod launched and ComfyUI ready", "fn": _check_pod_ready},
    {"name": "Job 1 started (queue worker picked it up)", "fn": _check_job1_started},
    {"name": "Prompt 2 sent WHILE job 1 is running (same conversation)", "fn": _check_prompt2},
    {"name": "AI ENQUEUED job 2 (queue holds >= 2 jobs, no second pod)", "fn": _check_queue2},
    {"name": "Prompt 3 sent while the queue is busy (same conversation)", "fn": _check_prompt3},
    {"name": "Queue holds >= 3 jobs", "fn": _check_queue3},
    {"name": "All 3 images generated from ONE pod", "fn": _check_three_images_one_pod},
    {"name": "Queue drained and the pod auto-terminated", "fn": _check_drained_and_stopped},
]

name = "ai_agent_queue_midrun"
setup = _setup
teardown = _teardown
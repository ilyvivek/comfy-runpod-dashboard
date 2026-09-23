"""Shared AI-agent generation flow helpers for harness cases.

Extracted from cases/ai_agent_generate.py so the NEW cases (repeat
generations in one conversation, queue-while-running, clear-chat-mid-run)
reuse the EXACT same send/plan/image/done logic. The original
ai_agent_generate case keeps its own copy untouched — this module is the
shared source of truth for the new cases only.

All functions are async unless noted. Every step is bounded (no step may
block indefinitely — AGENTS.md §19.3) and logs a timestamped progress line.
"""
from __future__ import annotations

import asyncio
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
# REPO ROOT on sys.path (fix 2026-09-23, seen live TWICE: rest_kill_all_pods
# imports `backend.config` — parents[2] from helpers/ is scripts/, NOT the
# repo root; the correct hop is parents[3]. Without it the teardown verify
# died with "No module named 'backend'" and the orphan-pod check never ran).
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from helpers.app_driver import AppDriver  # noqa: E402

# Log milestones (the app's real log lines — see backend/agent_loop.py).
RUN_STARTED_RE = re.compile(r"\[AgentLoop\] Run (\S+) started")
RUN_FINISHED_RE = re.compile(r"\[AgentLoop\] Run (\S+) finished with status '([^']+)'")
IMAGE_SAVED = "Image saved:"
GENERATION_FINISHED = "Generation finished:"
COMFY_BOOTED = "COMFYUI FULLY BOOTED"
# POD-TERMINATED LOG LINES (fix 2026-09-23, seen live): the pod can be
# terminated by EITHER the agent run's finally block ("auto-terminated the pod
# it launched") OR the queue worker when the queue drains ("generation queue
# drained — pod auto-stopped"). Accept BOTH wordings — run 1 of the
# repeat-generations case failed because the helper waited for the agent
# wording while the QUEUE worker had already terminated the pod with its own.
POD_TERMINATED_MARKERS = [
    "auto-terminated the pod it launched",
    "generation queue drained",
    "Terminating 1 pod(s)",
    "Terminating 2 pod(s)",
]

IMAGE_GRACE_S = 90.0  # grace window AFTER the cap for an image that lands seconds late


def remaining(deadline: float) -> float:
    return max(0.0, deadline - time.time())


def alog(harness: dict, label: str, msg: str) -> None:
    """Timestamped progress line so a stuck step is visible in the run output."""
    print(f"[harness {label} {time.strftime('%H:%M:%S')}] {msg}", flush=True)
    harness.setdefault("_progress", []).append(f"{time.strftime('%H:%M:%S')} {msg}")


def read_default_model(harness: dict) -> str:
    """Read OPENROUTER_MODEL from the SAME env file the app reads.

    Built exe: dist/.env (BASE_DIR is next to the exe). Source: project-root
    .env. Falls back to config.py's default if the file is missing the key.
    (parents[3] from scripts/test/helpers/ is the true repo root.)
    """
    root = Path(__file__).resolve().parents[3]
    env_path = (root / "dist" / ".env") if harness.get("mode") == "built" else (root / ".env")
    alog(harness, "agent_flow", f"Reading the env default model from: {env_path} (exists: {env_path.is_file()})")
    try:
        for line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if line.startswith("OPENROUTER_MODEL="):
                val = line.split("=", 1)[1].strip()
                return val.strip('"').strip("'")
    except Exception as e:  # noqa: BLE001
        alog(harness, "agent_flow", f"WARNING: could not read {env_path}: {e}")
    alog(harness, "agent_flow", "WARNING: OPENROUTER_MODEL not found in the env file — using the config.py fallback.")
    return "deepseek/deepseek-v4-flash-0731"  # backend/config.py fallback


def outputs_dir_for(harness: dict) -> Path:
    """The outputs folder the app saves to in the current mode."""
    root = Path(__file__).resolve().parents[3]
    return (root / "dist" / "outputs") if harness.get("mode") == "built" else (root / "outputs")


def find_new_output(harness: dict, before: set[str]) -> list[str]:
    """Scan outputs/ for files that did not exist before the run started."""
    outputs = Path(harness.get("outputs_dir") or outputs_dir_for(harness))
    if not outputs.is_dir():
        return []
    now = {str(p) for p in outputs.rglob("*") if p.is_file()}
    return sorted(now - before)


async def evidence(harness: dict, run_id: str | None) -> str:
    """Gather diagnostic evidence: progress log + log tail + run/pod/queue status."""
    parts = []
    prog = harness.get("_progress") or []
    if prog:
        parts.append("--- Harness progress ---")
        parts.extend(prog)
    parts.append("--- Last 30 dashboard.log lines ---")
    parts.extend(harness["log_watcher"].dump_last(30))
    if run_id:
        st = harness["http_get"](f"/api/agent/status/{run_id}")
        if st:
            parts.append(f"--- Agent run {run_id} status ---")
            parts.append(str(st.get("run") or st))
    pod = harness["http_get"]("/api/pod/status")
    if pod:
        parts.append("--- Pod status ---")
        parts.append(str(pod))
    try:
        q = harness["http_get"]("/api/queue")
        if q:
            parts.append("--- Generation queue ---")
            parts.append(str(q.get("jobs") or q))
    except Exception:  # noqa: BLE001
        pass
    driver = harness.get("driver")
    if driver:
        try:
            parts.append("--- Assistant messages pane ---")
            parts.append(await driver.read_messages())
        except Exception:  # noqa: BLE001
            pass
    return "\n".join(parts)


def rest_kill_all_pods() -> str:
    """Terminate-and-VERIFY via the RunPod REST API directly (user mandate
    2026-09-23): works even if the app is gone. Returns a human-readable line."""
    import httpx

    from backend import config

    if not config.RUNPOD_API_KEY:
        return "verify skipped: no RUNPOD_API_KEY in the env"
    headers = {"Authorization": f"Bearer {config.RUNPOD_API_KEY}"}
    with httpx.Client(timeout=30.0) as client:
        resp = client.get("https://rest.runpod.io/v1/pods", headers=headers)
        if resp.status_code != 200:
            return f"verify FAILED: GET /v1/pods -> HTTP {resp.status_code}"
        pods = resp.json() if isinstance(resp.json(), list) else []
        killed = []
        for p in pods:
            pid = p.get("id")
            if not pid:
                continue
            r = client.delete(f"https://rest.runpod.io/v1/pods/{pid}", headers=headers)
            killed.append(f"{pid}->HTTP {r.status_code}")
        time.sleep(2.0)
        resp2 = client.get("https://rest.runpod.io/v1/pods", headers=headers)
        if resp2.status_code != 200:
            return f"verify FAILED: re-list -> HTTP {resp2.status_code} (killed: {killed})"
        body2 = resp2.json()
        if not isinstance(body2, list):
            return f"verify FAILED: unexpected re-list shape: {str(body2)[:200]}"
        remaining = [p.get("id") for p in body2]
        if remaining:
            return f"ORPHAN PODS REMAIN after teardown: {remaining} (killed: {killed})"
        return "verified 0 pod(s) running" + (f" (killed: {killed})" if killed else " (none were running)")


async def standard_setup(harness: dict, label: str) -> None:
    """Shared setup: driver connect, outputs snapshot, panel open, baked OFF."""
    driver = AppDriver(
        cdp_port=harness["cdp_port"],
        app_url=harness["app_url"],
        headless=os.getenv("CRD_TEST_HEADLESS", "1") in ("1", "true", "yes"),
        log=lambda msg: print(f"[harness {label}] " + msg, flush=True),
    )
    await driver.connect(timeout_s=60.0)
    harness["driver"] = driver
    harness["run_id"] = None
    outputs = outputs_dir_for(harness)
    harness["outputs_dir"] = outputs
    harness["outputs_before"] = {str(p) for p in outputs.rglob("*") if p.is_file()} if outputs.is_dir() else set()
    await driver.open_assistant(timeout_s=20.0)
    # The user runs with the PRE-BUILT image toggled OFF (fast path) — force it
    # OFF so the test exercises the plain base image + full bootstrap.
    try:
        await driver.set_baked_image_toggle(False, timeout_s=10.0)
    except Exception as e:  # noqa: BLE001
        print(f"[harness {label}] Could not set the baked-image toggle: {e}", flush=True)


async def standard_teardown(harness: dict, label: str) -> None:
    """$0.00 idle guarantee: terminate the pod, then VERIFY via the REST API."""
    try:
        await asyncio.wait_for(asyncio.to_thread(harness["terminate_pod"]), timeout=12.0)
        print(f"[harness {label}] Pod termination requested (teardown).", flush=True)
    except Exception as e:  # noqa: BLE001
        msg = str(e) or repr(e) or "(empty error)"
        print(f"[harness {label}] Pod termination failed: {msg}", flush=True)
    try:
        await asyncio.wait_for(asyncio.to_thread(rest_kill_all_pods), timeout=45.0)
    except Exception as e:  # noqa: BLE001
        msg = str(e) or repr(e) or "(empty error)"
        print(f"[harness {label}] Pod verify/kill failed: {msg}", flush=True)
    if harness.get("driver"):
        try:
            await asyncio.wait_for(harness["driver"].close(), timeout=15.0)
        except Exception:  # noqa: BLE001
            pass


# ---------------------------------------------------------------- state helpers

def af(harness: dict) -> dict:
    """The case's shared state dict (deadline, run ids, images, pod ids...)."""
    return harness.setdefault("af", {})


def current_pod_id(harness: dict) -> str:
    pod = harness["http_get"]("/api/pod/status") or {}
    return str(pod.get("pod_id") or "")


def queue_jobs(harness: dict) -> list[dict]:
    q = harness["http_get"]("/api/queue") or {}
    jobs = q.get("jobs")
    return jobs if isinstance(jobs, list) else []


# ---------------------------------------------------------------- step functions

async def step_send_prompt(harness: dict, prompt: str, label: str, timeout_min: float) -> str:
    """Send a prompt; start THIS attempt's timer. Returns the model used."""
    driver = harness["driver"]
    af(harness)["deadline"] = time.time() + timeout_min * 60.0
    alog(harness, label, f"Sending the prompt — {timeout_min:.0f}:00 timer starts NOW.")
    await driver.send_prompt(prompt, timeout_s=20.0)
    try:
        ev = harness["log_watcher"].wait_for("Streaming chat to OpenRouter", timeout_ms=30000)
        m = re.search(r"model=([^,)]+)", ev["message"])
        used = m.group(1) if m else "?"
        default = harness.get("default_model", "")
        if default and used != default:
            raise RuntimeError(f"The AI used model {used!r} but the env default is {default!r}.")
        alog(harness, label, f"AI started replying with model {used}.")
        return used
    except RuntimeError:
        raise
    except Exception:  # noqa: BLE001
        alog(harness, label, "Prompt sent (AI reply line not seen yet — waiting for the plan).")
        return "?"


async def step_wait_plan(harness: dict, label: str, plan_wait_s: float = 150.0) -> str:
    """Wait for the plan card + capture the agent run id. Returns the run id."""
    driver = harness["driver"]
    deadline = af(harness)["deadline"]
    plan_wait = min(plan_wait_s, remaining(deadline))
    alog(harness, label, f"Waiting for the AI's plan card (up to {plan_wait:.0f}s)...")
    await driver.wait_for_plan_card(timeout_s=plan_wait)
    alog(harness, label, "AI plan card appeared.")
    wait_until = time.time() + min(30.0, remaining(deadline))
    run_id = None
    while time.time() < wait_until:
        for e in harness["log_watcher"].events:
            m = RUN_STARTED_RE.search(e["message"])
            if m:
                run_id = m.group(1)
                break
        if run_id:
            break
        await asyncio.sleep(0.5)
    af(harness)["run_id"] = run_id
    alog(harness, label, f"Agent run id: {run_id or '(not yet logged)'}.")
    return run_id or ""


async def step_wait_image(harness: dict, label: str, grace_s: float = IMAGE_GRACE_S) -> str:
    """Wait for the image to be saved. Returns the new output file path."""
    deadline = af(harness)["deadline"]
    alog(harness, label, "Waiting for the image to be saved (log: 'Image saved:' / 'Generation finished:')...")
    wait_s = max(remaining(deadline), grace_s)
    matched, event = await asyncio.to_thread(
        harness["log_watcher"].wait_for_any, [IMAGE_SAVED, GENERATION_FINISHED], int(wait_s * 1000)
    )
    # FIX (2026-09-23, seen live run 1): the baseline snapshot lives at the
    # harness TOP level (standard_setup stores harness["outputs_before"]) — the
    # old code read it from the af() state dict, found nothing, and reported
    # ALL 41 historical images as "new".
    new_files = find_new_output(harness, harness.get("outputs_before") or set())
    pod_id = current_pod_id(harness)
    if pod_id:
        af(harness).setdefault("pod_ids", [])
        if pod_id not in af(harness)["pod_ids"]:
            af(harness)["pod_ids"].append(pod_id)
    in_cap = time.time() <= deadline
    timing = "within the cap" if in_cap else f"{time.time() - deadline:.0f} s AFTER the cap (grace window)"
    alog(harness, label, f"Image saved: {new_files or event['message'][:80]} ({timing}; pod {pod_id or '?'})")
    if new_files:
        af(harness).setdefault("images", []).extend(new_files)
    return new_files[0] if new_files else ""


async def step_wait_run_done(harness: dict, label: str, extra_wait_s: float = 120.0) -> str:
    """Wait for the agent run to finish with status 'done'. Returns the status."""
    run_id = af(harness).get("run_id")
    deadline = max(time.time() + extra_wait_s, af(harness)["deadline"])
    while time.time() < deadline:
        for e in harness["log_watcher"].events:
            if run_id and f"Run {run_id} finished" in e["message"] and RUN_FINISHED_RE.search(e["message"]):
                status = RUN_FINISHED_RE.search(e["message"]).group(2)
                alog(harness, label, f"Run {run_id} finished with status '{status}'.")
                return status
        await asyncio.sleep(0.5)
    ev = await evidence(harness, run_id)
    raise TimeoutError(f"Run {run_id or '?'} never logged a status line.\n{ev}")


async def step_wait_pod_gone(harness: dict, label: str, timeout_s: float = 120.0) -> bool:
    """Wait for the pod to be terminated — NON-BLOCKING async poll.

    FIX (2026-09-23, seen live run 1): the old version called the BLOCKING
    LogWatcher.wait_for inside the async check — it starved the event loop for
    up to 180 s AND waited for the WRONG log line (the agent-loop wording,
    while the QUEUE worker terminates the pod with its own wording when the
    queue drains). The user watched the harness sit stuck for ~2 min after the
    pod was already gone and closed the window. This poll checks, every 1 s:
      1. the pod status (offline/terminating = gone — the authoritative signal),
      2. the log events for ANY pod-terminated wording (agent OR queue worker).
    """
    alog(harness, label, f"Waiting for the pod to auto-terminate (up to {timeout_s:.0f}s)...")
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        pod = harness["http_get"]("/api/pod/status") or {}
        status = str(pod.get("status") or "")
        if status in ("offline", "terminating"):
            alog(harness, label, f"Pod status is '{status}' — terminated, billing stopped.")
            return True
        for e in harness["log_watcher"].events:
            for marker in POD_TERMINATED_MARKERS:
                if marker in e["message"]:
                    alog(harness, label, f"Log shows the pod terminated: {e['message'][:120]}")
                    return True
        await asyncio.sleep(1.0)
    ev = await evidence(harness, af(harness).get("run_id"))
    raise TimeoutError(f"The pod did not terminate within {timeout_s:.0f}s.\n{ev}")


async def wait_queue_job_count(harness: dict, min_count: int, label: str, timeout_s: float) -> list[dict]:
    """Poll GET /api/queue until at least min_count jobs exist. Returns jobs."""
    alog(harness, label, f"Waiting for the generation queue to hold >= {min_count} job(s) (up to {timeout_s:.0f}s)...")
    deadline = time.time() + timeout_s
    last = -1
    while time.time() < deadline:
        jobs = queue_jobs(harness)
        n = len(jobs)
        if n != last:
            alog(harness, label, f"Queue now holds {n} job(s): " + ", ".join(f"{j.get('job_id')}={j.get('status')}" for j in jobs))
            last = n
        if n >= min_count:
            return jobs
        await asyncio.sleep(2.0)
    ev = await evidence(harness, af(harness).get("run_id"))
    raise TimeoutError(f"The queue never reached {min_count} job(s).\n{ev}")


async def wait_output_count(harness: dict, min_count: int, label: str, timeout_s: float) -> list[str]:
    """Poll outputs/ until at least min_count NEW files exist. Returns the new files."""
    alog(harness, label, f"Waiting for {min_count} new image file(s) in outputs/ (up to {timeout_s:.0f}s)...")
    deadline = time.time() + timeout_s
    last = -1
    while time.time() < deadline:
        new_files = find_new_output(harness, harness.get("outputs_before") or set())
        if len(new_files) != last:
            alog(harness, label, f"{len(new_files)} new image file(s) so far.")
            last = len(new_files)
        if len(new_files) >= min_count:
            af(harness)["images"] = new_files
            return new_files
        # Track the pod id while we wait (same-pod verification).
        pod_id = current_pod_id(harness)
        if pod_id:
            ids = af(harness).setdefault("pod_ids", [])
            if pod_id not in ids:
                ids.append(pod_id)
        await asyncio.sleep(2.0)
    landed = len(find_new_output(harness, harness.get("outputs_before") or set()))
    ev = await evidence(harness, af(harness).get("run_id"))
    raise TimeoutError(f"Only {landed} new image file(s) landed (expected {min_count}).\n{ev}")
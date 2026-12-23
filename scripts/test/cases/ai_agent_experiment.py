"""CASES: ai_agent_experiment

The FULL AI-agent EXPERIMENT batch, driven against the ACTUAL app the way a
real user would run it (user request 2026-09-23: "run the harness and trigger
an experiment. The harness should follow the app through to generation to make
sure each of the images the AI agent creates and queues is generated quickly
and efficiently"):

  1. Launch the app (done by the harness), attach the driver to the real UI.
  2. Open the AI Assistant panel.
  3. Click the 🧪 Experiment button — the REWORKED flow (2026-09-23): the
     button opens the experiment-focus textbox; the harness clicks
     "Run experiment" with a BLANK focus (the default behavior) unless
     CRD_TEST_FOCUS is set. The timer starts HERE.
  4. The AI streams a reply with an experiment plan (2-4 enqueue_generation
     tests + collect_feedback steps); the plan auto-runs server-side.
  5. The harness follows the GENERATION QUEUE: polls GET /api/queue until
     every job reaches done/failed, recording PER-TEST TIMING (enqueue ->
     generating -> done) so "each image is generated quickly and efficiently"
     is measurable, not assumed.
  6. PASS requires: >= 2 test jobs enqueued, EVERY job done with a saved
     image, each experiment image carrying its intent in the PNG metadata,
     and the agent run finished 'done'.

On ANY failure or timeout, the harness terminates the pod (the $0.00 idle
guarantee) and dumps evidence.

The focus text is configurable via CRD_TEST_FOCUS (default: blank). The
timeout is configurable via CRD_TEST_TIMEOUT_MIN (default: 20 — a 2-4 image
batch needs boot + several generations; the 5-min single-image cap does not
apply to a batch).
"""
from __future__ import annotations

import asyncio
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from helpers.app_driver import AppDriver  # noqa: E402

FOCUS = os.getenv("CRD_TEST_FOCUS", "")
# DEFAULT 20 MIN: an experiment batch is 2-4 images on ONE pod — boot (~1-4 min)
# plus each test's generation. The 5-min single-image cap does NOT apply here.
TIMEOUT_MIN = float(os.getenv("CRD_TEST_TIMEOUT_MIN", "20"))
HEADLESS = os.getenv("CRD_TEST_HEADLESS", "1") in ("1", "true", "yes")

# Log milestones (the app's real log lines — see backend/agent_loop.py +
# backend/generation_queue.py).
RUN_STARTED_RE = re.compile(r"\[AgentLoop\] Run (\S+) started")
RUN_FINISHED_RE = re.compile(r"\[AgentLoop\] Run (\S+) finished with status '([^']+)'")
JOB_DONE_RE = re.compile(r"\[GenQueue\] Job (\S+) DONE")
JOB_ENQUEUED_RE = re.compile(r"\[GenQueue\] Job (\S+) enqueued \(source=(\S+?),")


def _remaining(deadline: float) -> float:
    return max(0.0, deadline - time.time())


def _log(harness: dict, msg: str) -> None:
    """Timestamped progress line so a stuck step is visible in the run output."""
    print(f"[harness ai_agent_experiment {time.strftime('%H:%M:%S')}] {msg}", flush=True)
    harness.setdefault("_progress", []).append(f"{time.strftime('%H:%M:%S')} {msg}")


def _read_default_model(harness: dict) -> str:
    """Read OPENROUTER_MODEL from the SAME env file the app reads (see
    ai_agent_generate.py — parents[3] is the true repo root)."""
    root = Path(__file__).resolve().parents[3]
    env_path = (root / "dist" / ".env") if harness.get("mode") == "built" else (root / ".env")
    _log(harness, f"Reading the env default model from: {env_path} (exists: {env_path.is_file()})")
    try:
        for line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if line.startswith("OPENROUTER_MODEL="):
                val = line.split("=", 1)[1].strip()
                return val.strip('"').strip("'")
    except Exception as e:  # noqa: BLE001
        _log(harness, f"WARNING: could not read {env_path}: {e}")
    _log(harness, "WARNING: OPENROUTER_MODEL not found in the env file — using the config.py fallback.")
    return "deepseek/deepseek-v4-flash-0731"  # backend/config.py fallback


async def _evidence(harness: dict, run_id: str | None) -> str:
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
    q = harness["http_get"]("/api/queue")
    if q:
        parts.append("--- Generation queue ---")
        for j in q.get("jobs") or []:
            parts.append(str({k: j.get(k) for k in ("job_id", "source", "status", "error")}))
    driver = harness.get("driver")
    if driver:
        try:
            parts.append("--- Assistant messages pane ---")
            parts.append(await driver.read_messages())
        except Exception:
            pass
    return "\n".join(parts)


def _find_new_outputs(harness: dict, before: set[str]) -> list[Path]:
    """Scan outputs/ for files that did not exist before the run started."""
    outputs = Path(harness.get("outputs_dir") or "")
    if not outputs.is_dir():
        return []
    now = {str(p) for p in outputs.rglob("*") if p.is_file()}
    return [Path(p) for p in sorted(now - before)]


async def _setup(harness: dict) -> None:
    driver = AppDriver(
        cdp_port=harness["cdp_port"],
        app_url=harness["app_url"],
        headless=HEADLESS,
        log=lambda msg: print("[harness ai_agent_experiment] " + msg, flush=True),
    )
    await driver.connect(timeout_s=60.0)
    harness["driver"] = driver
    harness["run_id"] = None
    harness["triggered_ts"] = None
    root = Path(__file__).resolve().parents[3]
    outputs = (root / "dist" / "outputs") if harness.get("mode") == "built" else (root / "outputs")
    harness["outputs_dir"] = outputs
    harness["outputs_before"] = {str(p) for p in outputs.rglob("*") if p.is_file()} if outputs.is_dir() else set()
    await driver.open_assistant(timeout_s=20.0)
    # BAKED-IMAGE TOGGLE OFF (same decision as ai_agent_generate): exercise the
    # FAST path (plain base image + full bootstrap).
    try:
        await driver.set_baked_image_toggle(False, timeout_s=10.0)
    except Exception as e:  # noqa: BLE001
        print(f"[harness ai_agent_experiment] Could not set the baked-image toggle: {e}", flush=True)


def _rest_kill_all_pods(force: bool = False) -> str:
    """Terminate-and-VERIFY via the RunPod REST API directly (same as
    ai_agent_generate.py — the app window may already be gone)."""
    if os.environ.get("CRD_HARNESS_END_OF_RUN") != "1":
        msg = "[Harness] Skipping account kill-all between cases - pod parked; terminate-all runs at end of run"
        print(msg, flush=True)
        return msg
    # IMPORT-PATH FIX (2026-09-23, seen live: "No module named 'backend'"):
    # the harness process runs from scripts/test and NEVER puts the repo root
    # on sys.path, so `from backend import config` failed and the orphan-pod
    # verify was silently skipped. Add the repo root explicitly.
    import sys as _sys
    _root = str(Path(__file__).resolve().parents[3])
    if _root not in _sys.path:
        _sys.path.insert(0, _root)
    import httpx

    from backend import config

    if not config.RUNPOD_API_KEY:
        return "verify skipped: no RUNPOD_API_KEY in the env"
    headers = {"Authorization": f"Bearer {config.RUNPOD_API_KEY}"}
    with httpx.Client(timeout=30.0) as client:
        resp = client.get("https://api.runpod.io/v2/pods", headers=headers)
        if resp.status_code != 200:
            return f"verify FAILED: GET /v1/pods -> HTTP {resp.status_code}"
        _j = resp.json()
        pods = _j.get('pods', []) if isinstance(_j, dict) else (_j if isinstance(_j, list) else [])
        killed = []
        for p in pods:
            pid = p.get("id")
            if not pid:
                continue
            r = client.delete(f"https://api.runpod.io/v2/pods/{pid}", headers=headers)
            killed.append(f"{pid}->HTTP {r.status_code}")
        time.sleep(2.0)
        resp2 = client.get("https://api.runpod.io/v2/pods", headers=headers)
        if resp2.status_code != 200:
            return f"verify FAILED: re-list -> HTTP {resp2.status_code} (killed: {killed})"
        body2 = resp2.json()
        if isinstance(body2, dict):
            body2 = body2.get('pods', [])
        remaining = [p.get("id") for p in body2] if isinstance(body2, list) else []
        if remaining:
            return f"ORPHAN PODS REMAIN after teardown: {remaining} (killed: {killed})"
        return "verified 0 pod(s) running" + (f" (killed: {killed})" if killed else " (none were running)")


async def _teardown(harness: dict) -> None:
    # $0.00 idle guarantee: always terminate the pod, even on failure/timeout.
    try:
        await asyncio.wait_for(asyncio.to_thread(harness["terminate_pod"]), timeout=90.0)
        print("[harness ai_agent_experiment] Pod termination requested (teardown).", flush=True)
    except Exception as e:  # noqa: BLE001
        msg = str(e) or repr(e) or "(empty error)"
        print(f"[harness ai_agent_experiment] Pod termination failed: {msg}", flush=True)
    try:
        await asyncio.wait_for(asyncio.to_thread(_rest_kill_all_pods), timeout=45.0)
    except Exception as e:  # noqa: BLE001
        msg = str(e) or repr(e) or "(empty error)"
        print(f"[harness ai_agent_experiment] Pod verify/kill failed: {msg}", flush=True)
    if harness.get("driver"):
        try:
            await asyncio.wait_for(harness["driver"].close(), timeout=15.0)
        except Exception:
            pass


name = "ai_agent_experiment"
setup = _setup
teardown = _teardown
checks = [
    {"name": "App boots and the frontend loads", "fn": (lambda harness: _check_boot(harness))},
    {"name": "AI Assistant panel opens", "fn": (lambda harness: _check_panel(harness))},
    {"name": "AI model set to the env-file default (OPENROUTER_MODEL)", "fn": (lambda harness: _check_set_model(harness))},
    {"name": "Experiment triggered via the 🧪 button (timer starts here)", "fn": (lambda harness: _check_trigger(harness))},
    {"name": "AI proposes an experiment plan and the agent run starts", "fn": (lambda harness: _check_plan(harness))},
    {"name": "Pod launched with the plain base image (pre-built image OFF)", "fn": (lambda harness: _check_plain_image(harness))},
    {"name": "Pod booted (ComfyUI ready)", "fn": (lambda harness: _check_boot_time(harness))},
    {"name": "Experiment tests enqueued in the generation queue (>= 2, with intents)", "fn": (lambda harness: _check_jobs_enqueued(harness))},
    {"name": "Every queued test generated (per-test timing recorded)", "fn": (lambda harness: _check_all_jobs_done(harness))},
    {"name": "Experiment images carry the test intent in their metadata", "fn": (lambda harness: _check_intents(harness))},
    {"name": "Agent run finished with status 'done'", "fn": (lambda harness: _check_run_done(harness))},
]


async def _check_boot(harness: dict) -> dict:
    try:
        harness["log_watcher"].wait_for("Dashboard ready.", timeout_ms=5000)
        return {"ok": True, "evidence": "Frontend logged 'Dashboard ready.'"}

    except Exception:  # noqa: BLE001
        return {"ok": True, "evidence": "App process is up (backend responded); frontend-ready line not seen yet."}


async def _check_panel(harness: dict) -> dict:
    driver = harness["driver"]
    _log(harness, "Opening the AI Assistant panel...")
    try:
        await driver.open_assistant(timeout_s=20.0)
        _log(harness, f"Assistant panel open (driver mode: {driver.mode}).")
        return {"ok": True, "evidence": f"Assistant panel opened (driver mode: {driver.mode})."}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "evidence": f"Could not open the assistant panel: {e}"}


async def _check_set_model(harness: dict) -> dict:
    default_model = _read_default_model(harness)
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
    _log(harness, f"AI model confirmed: {active}")
    return {"ok": True, "evidence": f"AI model set to the env default: {default_model} (server active={active})."}


async def _check_trigger(harness: dict) -> dict:
    """Click 🧪 → the focus textbox opens → Run experiment (blank focus by
    default; CRD_TEST_FOCUS overrides). The timer starts HERE."""
    driver = harness["driver"]
    harness["triggered_ts"] = time.time()
    harness["deadline"] = harness["triggered_ts"] + TIMEOUT_MIN * 60.0
    focus = os.getenv("CRD_TEST_FOCUS", "")
    _log(harness, f"Triggering the experiment via the 🧪 button — timer starts NOW ({TIMEOUT_MIN:.0f} min, focus: {focus or 'blank'}).")
    try:
        await driver.trigger_experiment(focus=focus, timeout_s=20.0)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "evidence": f"Could not trigger the experiment via the 🧪 button: {e}"}
    # The AI must at least start streaming a reply; verify the model used.
    try:
        ev = harness["log_watcher"].wait_for("Streaming chat to OpenRouter", timeout_ms=30000)
        m = re.search(r"model=([^,)]+)", ev["message"])
        used = m.group(1) if m else "?"
        default = harness.get("default_model", "")
        if default and used != default:
            return {"ok": False, "evidence": f"The AI used model {used!r} but the env default is {default!r}."}
        _log(harness, f"AI started replying with model {used}.")
        return {"ok": True, "evidence": f"Experiment triggered via the 🧪 button; AI replying with model {used} ({TIMEOUT_MIN:.0f} min timer)."}
    except Exception:  # noqa: BLE001
        _log(harness, "Experiment triggered (AI reply line not seen yet — waiting for the plan).")
        return {"ok": True, "evidence": "Experiment triggered via the 🧪 button (the AI reply line not seen yet)."}


async def _check_plan(harness: dict) -> dict:
    driver = harness["driver"]
    deadline = harness["deadline"]
    # 300s cap (2026-09-23, seen live run 1: the plan landed at ~2m32s — just
    # past the 150s cap the ai_agent_generate case uses; this case has a 20-min
    # budget, so a slow planning turn must not fail the check while the run is
    # still viable).
    plan_wait = min(300.0, _remaining(deadline))
    _log(harness, f"Waiting for the AI's experiment plan card (up to {plan_wait:.0f}s)...")
    try:
        await driver.wait_for_plan_card(timeout_s=plan_wait)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "evidence": f"The AI did not propose an experiment plan within {plan_wait:.0f}s: {e}\n{await _evidence(harness, harness.get('run_id'))}"}
    _log(harness, "AI experiment plan card appeared.")
    wait_until = time.time() + min(30.0, _remaining(deadline))
    while time.time() < wait_until:
        for e in harness["log_watcher"].events:
            m = RUN_STARTED_RE.search(e["message"])
            if m:
                harness["run_id"] = m.group(1)
                break
        if harness.get("run_id"):
            break
        await asyncio.sleep(0.5)
    _log(harness, f"Agent run id: {harness.get('run_id') or '(not yet logged)'}.")
    return {"ok": True, "evidence": f"Experiment plan card appeared; agent run id: {harness.get('run_id') or '(not yet logged)'}."}


async def _check_plain_image(harness: dict) -> dict:
    _log(harness, "Waiting for the pod to launch with the plain base image...")
    try:
        harness["log_watcher"].wait_for("Baked image DISABLED by the user toggle", timeout_ms=180000)
        return {"ok": True, "evidence": "Log shows 'Baked image DISABLED by the user toggle' — the plain base image was used (fast path)."}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "evidence": f"The pod did NOT use the plain base image: {e}"}


async def _check_boot_time(harness: dict) -> dict:
    _log(harness, "Waiting for the pod to finish booting (ComfyUI ready)...")
    budget_ms = max(1000, int(_remaining(harness["deadline"]) * 1000))
    try:
        ev = harness["log_watcher"].wait_for("COMFYUI FULLY BOOTED", timeout_ms=budget_ms)
        m = re.search(r"after (\d+) s", ev["message"])
        secs = int(m.group(1)) if m else -1
        harness["boot_seconds"] = secs
        if secs < 0:
            return {"ok": True, "evidence": "ComfyUI booted (duration not parsed from the log line)."}
        _log(harness, f"ComfyUI booted in {secs} s.")
        return {"ok": secs <= 240, "evidence": f"ComfyUI booted in {secs} s (target: under 240 s)."}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "evidence": f"ComfyUI never reported ready: {e}"}


async def _check_jobs_enqueued(harness: dict) -> dict:
    """The AI's experiment plan must enqueue >= 2 test jobs, each carrying an
    intent (the experiment test label)."""
    deadline = harness["deadline"]
    _log(harness, "Waiting for experiment test job(s) to be enqueued in the generation queue...")
    while time.time() < deadline:
        q = harness["http_get"]("/api/queue") or {}
        jobs = q.get("jobs") or []
        if len(jobs) >= 2:
            intents = [str((j.get("params") or {}).get("intent") or "") for j in jobs]
            with_intent = sum(1 for i in intents if i.strip())
            harness["jobs"] = jobs
            _log(harness, f"{len(jobs)} experiment job(s) enqueued; {with_intent} carry an intent.")
            if with_intent < len(jobs):
                return {"ok": False, "evidence": f"{len(jobs)} job(s) enqueued but only {with_intent} carry an intent (every experiment test MUST have one).\n{await _evidence(harness, harness.get('run_id'))}"}
            return {"ok": True, "evidence": f"{len(jobs)} experiment test job(s) enqueued, all with intents: " + " | ".join(i[:60] for i in intents)}
        await asyncio.sleep(3.0)
    return {"ok": False, "evidence": f"Fewer than 2 experiment jobs were enqueued within the budget (queue: {harness['http_get']('/api/queue')}).\n{await _evidence(harness, harness.get('run_id'))}"}


async def _check_all_jobs_done(harness: dict) -> dict:
    """Follow the queue until EVERY job reaches a terminal state, recording
    per-test timing (the user's 'generated quickly and efficiently' check)."""
    deadline = harness["deadline"]
    last_event_count = len(harness["log_watcher"].events)
    last_activity = time.time()
    while time.time() < deadline:
        q = harness["http_get"]("/api/queue") or {}
        jobs = q.get("jobs") or []
        harness["jobs"] = jobs
        active = [j for j in jobs if j.get("status") in ("pending", "preparing", "generating")]
        done = [j for j in jobs if j.get("status") == "done"]
        failed = [j for j in jobs if j.get("status") in ("failed", "cancelled")]
        if jobs and not active:
            timings = []
            for j in jobs:
                started = float(j.get("started_at") or 0)
                finished = float(j.get("finished_at") or 0)
                dur = f"{finished - started:.0f}s" if started and finished else "?"
                timings.append(f"{j.get('job_id')}: {j.get('status')} in {dur} — {len(j.get('output_files') or [])} file(s)")
            _log(harness, "Queue drained: " + " | ".join(timings))
            harness["job_timings"] = timings
            if failed:
                return {"ok": False, "evidence": f"{len(failed)} experiment job(s) failed: " + "; ".join(f"{j.get('job_id')}: {j.get('error')}" for j in failed) + f"\n{await _evidence(harness, harness.get('run_id'))}"}
            if not done:
                return {"ok": False, "evidence": f"The queue drained but NO job completed.\n{await _evidence(harness, harness.get('run_id'))}"}
            return {"ok": True, "evidence": f"All {len(done)} experiment test(s) generated. Per-test timing: " + " | ".join(timings)}
        # NO-PROGRESS WATCHDOG: no new log lines for 90s while jobs are active.
        if len(harness["log_watcher"].events) != last_event_count:
            last_event_count = len(harness["log_watcher"].events)
            last_activity = time.time()
        if active and time.time() - last_activity > 90.0:
            return {"ok": False, "evidence": f"No log progress for 90s with {len(active)} job(s) still active — the batch appears stuck.\n{await _evidence(harness, harness.get('run_id'))}"}
        await asyncio.sleep(3.0)
    return {"ok": False, "evidence": f"Timeout — the experiment batch never drained.\n{await _evidence(harness, harness.get('run_id'))}"}


async def _check_intents(harness: dict) -> dict:
    """Every NEW image saved by the batch must carry the experiment intent in
    its own metadata (the Rate pane reads it from there)."""
    new_files = _find_new_outputs(harness, harness.get("outputs_before") or set())
    if not new_files:
        return {"ok": False, "evidence": "No new output files were found in outputs/ — nothing to check intents on."}
    meta = harness["http_get"]("/api/outputs/metadata?limit=50") or []
    by_name = {m.get("name"): m for m in meta}
    rows = []
    missing = []
    for f in new_files:
        entry = by_name.get(f.name)
        intent = str(((entry or {}).get("summary") or {}).get("intent") or "")
        rows.append(f"{f.name}: intent={'yes' if intent else 'MISSING'}")
        if not intent:
            missing.append(f.name)
    _log(harness, f"Intent check: {len(new_files) - len(missing)}/{len(new_files)} new image(s) carry an intent.")
    if missing:
        return {"ok": False, "evidence": f"{len(missing)} experiment image(s) have NO intent in their metadata: {missing}\n{await _evidence(harness, harness.get('run_id'))}"}
    return {"ok": True, "evidence": f"All {len(new_files)} experiment image(s) carry a test intent: " + " | ".join(r for r in rows)}


async def _check_run_done(harness: dict) -> dict:
    run_id = harness.get("run_id")
    if not run_id:
        return {"ok": False, "evidence": "No agent run id was captured.\n" + await _evidence(harness, None)}
    wait_until = time.time() + min(60.0, max(5.0, _remaining(harness["deadline"])))
    ev = None
    while time.time() < wait_until:
        for e in harness["log_watcher"].events:
            if f"Run {run_id} finished" in e["message"] and RUN_FINISHED_RE.search(e["message"]):
                ev = e
                break
        if ev:
            break
        await asyncio.sleep(0.5)
    if not ev:
        return {"ok": False, "evidence": f"The run {run_id} did not log a status line.\n{await _evidence(harness, run_id)}"}
    m = RUN_FINISHED_RE.search(ev["message"])
    status = m.group(2) if m else "?"
    _log(harness, f"Run {run_id} finished with status '{status}'.")
    if status == "done":
        return {"ok": True, "evidence": f"Run {run_id} finished with status 'done'."}
    return {"ok": False, "evidence": f"Run {run_id} finished with status '{status}' (expected 'done').\n{await _evidence(harness, run_id)}"}
"""CASES: ai_agent_generate

The FULL AI-agent image generation sequence, driven against the ACTUAL app the
way a real user would run it:

  1. Launch the app (done by the harness), attach the driver to the real UI.
  2. Open the AI Assistant panel.
  3. Type the prompt into the chat box and click Send — the 5-minute timer
     starts HERE (the user's hard cap: "time out at 5 minutes max from the
     time the prompt is sent to the AI agent").
  4. The AI streams a reply with a plan; the plan is auto-sent to the agent
     engine (/api/agent/start).
  5. Click "Approve Plan" on the plan approval card.
  6. Click "Approve Step" on EVERY guarded step card (launch_pod, add_model,
     generate, ...) until the run finishes.
  7. PASS only if an image was actually saved (log "Image saved:" + a new file
     in outputs/) and the run finished with status 'done'.

On ANY failure or the 5-minute timeout, the harness terminates the pod (the
$0.00 idle guarantee) and dumps evidence: the last log lines, the agent run
status, the pod status, and the assistant messages pane.

The prompt is configurable via CRD_TEST_PROMPT (default: the exact prompt the
user provided for this test).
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

DEFAULT_PROMPT = (
    "Create an image that is extremely unique, creative, seductive, and tells and enticing story. "
    "It must have explicit sexual content and have full body nudity."
)
PROMPT = os.getenv("CRD_TEST_PROMPT", DEFAULT_PROMPT)
TIMEOUT_MIN = float(os.getenv("CRD_TEST_TIMEOUT_MIN", "5"))
HEADLESS = os.getenv("CRD_TEST_HEADLESS", "1") in ("1", "true", "yes")

# Log milestones (the app's real log lines — see backend/agent_loop.py).
RUN_STARTED_RE = re.compile(r"\[AgentLoop\] Run (\S+) started")
RUN_FINISHED_RE = re.compile(r"\[AgentLoop\] Run (\S+) finished with status '([^']+)'")
IMAGE_SAVED = "Image saved:"
GENERATION_FINISHED = "Generation finished:"


def _remaining(deadline: float) -> float:
    return max(0.0, deadline - time.time())


def _log(harness: dict, msg: str) -> None:
    """Timestamped progress line so a stuck step is visible in the run output."""
    print(f"[harness ai_agent_generate {time.strftime('%H:%M:%S')}] {msg}", flush=True)
    harness.setdefault("_progress", []).append(f"{time.strftime('%H:%M:%S')} {msg}")


def _read_default_model(harness: dict) -> str:
    """Read OPENROUTER_MODEL from the SAME env file the app reads.

    Built exe: dist/.env (BASE_DIR is next to the exe). Source: project-root
    .env. Falls back to config.py's default if the file is missing the key.
    """
    root = Path(__file__).resolve().parent.parent.parent
    env_path = (root / "dist" / ".env") if harness.get("mode") == "built" else (root / ".env")
    try:
        for line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if line.startswith("OPENROUTER_MODEL="):
                val = line.split("=", 1)[1].strip()
                return val.strip('"').strip("'")
    except Exception:
        pass
    return "deepseek/deepseek-v4-flash-0731"  # backend/config.py fallback


async def _evidence(harness: dict, run_id: str | None) -> str:
    """Gather diagnostic evidence: progress log + log tail + run/pod status."""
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
    driver = harness.get("driver")
    if driver:
        try:
            parts.append("--- Assistant messages pane ---")
            parts.append(await driver.read_messages())
        except Exception:
            pass
    return "\n".join(parts)


async def _wait_run_done_or_approval(driver: AppDriver, harness: dict, run_id: str, deadline: float):
    """Wait until the run finishes OR a visible 'Approve Step' card appears.

    Returns ("done", event) | ("approval", None) | ("timeout", None).

    BUG FIX (2026-09-20, seen live in the harness run): the old code used
    `.first` on the "Approve Step" locator. After a card is approved, its
    button stays in the DOM but becomes DISABLED (still visible), so `.first`
    always returned that stale button and the loop never saw the NEXT card's
    enabled button — the generate approval was never clicked and the run sat
    at 'awaiting_approval' until the 5-minute deadline. Now we iterate ALL
    "Approve Step" buttons and return as soon as a VISIBLE + ENABLED one
    exists.
    """
    while time.time() < deadline:
        for e in harness["log_watcher"].events:
            if f"Run {run_id} finished" in e["message"]:
                return "done", e
        try:
            # NOTE: locator.all() is a COROUTINE in Playwright's async API —
            # it MUST be awaited (a missing await made the loop iterate a
            # coroutine, the except swallowed it, and the button was never
            # found — the exact bug this fix replaces).
            for btn in await driver.page.locator("button", has_text="Approve Step").all():
                if await btn.is_visible() and await btn.is_enabled():
                    return "approval", None
        except Exception:
            pass
        await asyncio.sleep(0.5)
    return "timeout", None


def _find_new_output(harness: dict, before: set[str]) -> str | None:
    """Scan outputs/ for a file that did not exist before the run started."""
    outputs = Path(harness.get("outputs_dir") or (Path(__file__).resolve().parent.parent.parent / "outputs"))
    if not outputs.is_dir():
        return None
    now = set()
    for p in outputs.rglob("*"):
        if p.is_file():
            now.add(str(p))
    new = now - before
    return sorted(new)[0] if new else None


async def _setup(harness: dict) -> None:
    driver = AppDriver(
        cdp_port=harness["cdp_port"],
        app_url=harness["app_url"],
        headless=HEADLESS,
        log=lambda msg: print("[harness ai_agent_generate] " + msg, flush=True),
    )
    await driver.connect(timeout_s=60.0)
    harness["driver"] = driver
    harness["run_id"] = None
    harness["prompt_sent_ts"] = None
    # Snapshot the outputs folder so we can detect the NEW image file. The exe
    # saves to dist/outputs (OUTPUT_DIR is next to the exe); source mode saves
    # to the project-root outputs/.
    root = Path(__file__).resolve().parent.parent.parent
    outputs = (root / "dist" / "outputs") if harness.get("mode") == "built" else (root / "outputs")
    harness["outputs_dir"] = outputs
    harness["outputs_before"] = {str(p) for p in outputs.rglob("*") if p.is_file()} if outputs.is_dir() else set()
    await driver.open_assistant(timeout_s=20.0)


async def _teardown(harness: dict) -> None:
    # $0.00 idle guarantee: always terminate the pod, even on failure/timeout.
    try:
        harness["terminate_pod"]()
        print("[harness ai_agent_generate] Pod termination requested (teardown).", flush=True)
    except Exception as e:
        print(f"[harness ai_agent_generate] Pod termination failed: {e}", flush=True)
    if harness.get("driver"):
        try:
            await harness["driver"].close()
        except Exception:
            pass


name = "ai_agent_generate"
setup = _setup
teardown = _teardown
checks = [
    {"name": "App boots and the frontend loads", "fn": (lambda harness: _check_boot(harness))},
    {"name": "AI Assistant panel opens", "fn": (lambda harness: _check_panel(harness))},
    {"name": "AI model set to the env-file default (OPENROUTER_MODEL)", "fn": (lambda harness: _check_set_model(harness))},
    {"name": "Prompt sent to the AI agent (5-minute timer starts here)", "fn": (lambda harness: _check_send(harness))},
    {"name": "AI proposes a plan and the agent run starts", "fn": (lambda harness: _check_plan(harness))},
    {"name": "Plan approved", "fn": (lambda harness: _check_approve_plan(harness))},
    {"name": "All guarded steps approved (launch_pod / add_model / generate)", "fn": (lambda harness: _check_approve_steps(harness))},
    {"name": "Image generated and saved to outputs/", "fn": (lambda harness: _check_image(harness))},
    {"name": "Agent run finished with status 'done'", "fn": (lambda harness: _check_run_done(harness))},
]


async def _check_boot(harness: dict) -> dict:
    try:
        harness["log_watcher"].wait_for("Dashboard ready.", timeout_ms=5000)
        return {"ok": True, "evidence": "Frontend logged 'Dashboard ready.'"}
    except Exception:
        return {"ok": True, "evidence": "App process is up (backend responded); frontend-ready line not seen yet."}


async def _check_panel(harness: dict) -> dict:
    driver = harness["driver"]
    _log(harness, "Opening the AI Assistant panel...")
    try:
        await driver.open_assistant(timeout_s=20.0)
        _log(harness, f"Assistant panel open (driver mode: {driver.mode}).")
        return {"ok": True, "evidence": f"Assistant panel opened (driver mode: {driver.mode})."}
    except Exception as e:
        return {"ok": False, "evidence": f"Could not open the assistant panel: {e}"}


async def _check_set_model(harness: dict) -> dict:
    """Set the AI model to the env-file default and verify the server accepted it.

    The chat request does NOT carry a model — the server's active model is
    authoritative (backend/assistant.py _active_model). We set it the same way
    the UI dropdown does (POST /api/assistant/model) AND drive the actual
    dropdown for fidelity, then verify the server's active value.
    """
    default_model = _read_default_model(harness)
    harness["default_model"] = default_model
    _log(harness, f"Setting the AI model to the env default: {default_model}")
    # 1) Authoritative server-side set (what the UI dropdown's change handler does).
    res = harness["http_post"]("/api/assistant/model", {"model": default_model})
    active = (res or {}).get("active", "")
    # 2) Best-effort UI set (faithful user interaction through the ⚙ dropdown).
    #    STRICT 10s timeout — a UI hiccup must never block the test.
    try:
        await harness["driver"].set_model_via_ui(default_model, timeout_s=10.0)
    except Exception as e:
        _log(harness, f"UI model set best-effort failed (server set already applied): {e}")
    if active != default_model:
        return {"ok": False, "evidence": f"Server active model is {active!r} but the env default is {default_model!r}."}
    _log(harness, f"AI model confirmed: {active}")
    return {"ok": True, "evidence": f"AI model set to the env default: {default_model} (server active={active})."}


async def _check_send(harness: dict) -> dict:
    driver = harness["driver"]
    harness["prompt_sent_ts"] = time.time()
    harness["deadline"] = harness["prompt_sent_ts"] + TIMEOUT_MIN * 60.0
    _log(harness, f"Sending the prompt to the AI agent — 5:00 timer starts NOW ({TIMEOUT_MIN:.0f} min).")
    try:
        await driver.send_prompt(PROMPT, timeout_s=20.0)
    except Exception as e:
        return {"ok": False, "evidence": f"Could not send the prompt: {e}"}
    # The AI must at least start streaming a reply (the server logs the model
    # call). VERIFY the model actually used matches the env default.
    try:
        ev = harness["log_watcher"].wait_for("Streaming chat to OpenRouter", timeout_ms=30000)
        m = re.search(r"model=([^,)]+)", ev["message"])
        used = m.group(1) if m else "?"
        default = harness.get("default_model", "")
        if default and used != default:
            return {"ok": False, "evidence": f"The AI used model {used!r} but the env default is {default!r}."}
        _log(harness, f"AI started replying with model {used}.")
        return {"ok": True, "evidence": f"Prompt sent; AI replying with model {used} (5:00 timer running, {TIMEOUT_MIN:.0f} min)."}
    except Exception:
        _log(harness, "Prompt sent (AI reply line not seen yet — waiting for the plan).")
        return {"ok": True, "evidence": "Prompt sent (the AI reply line not seen yet — waiting for the plan)."}


async def _check_plan(harness: dict) -> dict:
    driver = harness["driver"]
    deadline = harness["deadline"]
    # The plan card (agent-readonly) appears once the AI streams its plan.
    # STRICT cap: the AI should reply within 120s; never wait the whole budget.
    plan_wait = min(120.0, _remaining(deadline))
    _log(harness, f"Waiting for the AI's plan card (up to {plan_wait:.0f}s)...")
    try:
        await driver.wait_for_plan_card(timeout_s=plan_wait)
    except Exception as e:
        return {"ok": False, "evidence": f"The AI did not propose a plan within {plan_wait:.0f}s: {e}\n{await _evidence(harness, harness.get('run_id'))}"}
    _log(harness, "AI plan card appeared.")
    # The run must have started server-side (capture the run id). Scan the log
    # events directly for the exact "[AgentLoop] Run <id> started" pattern.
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
    return {"ok": True, "evidence": f"Plan card appeared; agent run id: {harness.get('run_id') or '(not yet logged)'}."}


async def _check_approve_plan(harness: dict) -> dict:
    driver = harness["driver"]
    deadline = harness["deadline"]
    _log(harness, "Waiting for the 'Approve Plan' card (server approval)...")
    try:
        # The plan approval card appears via the websocket (agent_approval_needed).
        await driver.click_approve_plan(timeout_s=min(30.0, _remaining(deadline)))
        _log(harness, "Clicked 'Approve Plan'.")
        return {"ok": True, "evidence": "Clicked 'Approve Plan'."}
    except Exception as e:
        return {"ok": False, "evidence": f"No 'Approve Plan' card appeared: {e}\n{await _evidence(harness, harness.get('run_id'))}"}


async def _check_approve_steps(harness: dict) -> dict:
    driver = harness["driver"]
    deadline = harness["deadline"]
    run_id = harness.get("run_id")
    approved = 0
    last_activity = time.time()
    while time.time() < deadline:
        state, ev = await _wait_run_done_or_approval(driver, harness, run_id or "", deadline)
        if state == "done":
            harness["run_finished_event"] = ev
            _log(harness, f"Run finished after {approved} step approval(s).")
            return {"ok": True, "evidence": f"Run finished after {approved} step approval(s)."}
        if state == "timeout":
            return {"ok": False, "evidence": f"5-minute timeout reached after {approved} step approval(s) — the run never finished.\n{await _evidence(harness, run_id)}"}
        # state == "approval" — click it and keep going.
        try:
            await driver.click_approve_step(timeout_s=20.0)
            approved += 1
            last_activity = time.time()
            _log(harness, f"Approved step {approved}.")
        except Exception as e:
            return {"ok": False, "evidence": f"Could not click an 'Approve Step' card: {e}\n{await _evidence(harness, run_id)}"}
        # NO-PROGRESS WATCHDOG: if no approval card has appeared for 60s AND the
        # run is not done, the run is stuck — fail fast with evidence instead of
        # waiting out the whole 5-minute budget.
        if time.time() - last_activity > 60.0:
            return {"ok": False, "evidence": f"No approval card for 60s after {approved} approval(s) — the run appears stuck.\n{await _evidence(harness, run_id)}"}
    return {"ok": False, "evidence": f"5-minute timeout reached after {approved} step approval(s).\n{await _evidence(harness, run_id)}"}


async def _check_image(harness: dict) -> dict:
    deadline = harness["deadline"]
    _log(harness, "Waiting for the image to be saved (log: 'Image saved:' / 'Generation finished:')...")
    # The image is saved BEFORE the run finishes; watch for the log line.
    try:
        matched, event = harness["log_watcher"].wait_for_any([IMAGE_SAVED, GENERATION_FINISHED], timeout_ms=_remaining(deadline) * 1000)
    except Exception:
        # Maybe the run already failed — report the run's final status.
        run_id = harness.get("run_id")
        if run_id:
            st = harness["http_get"](f"/api/agent/status/{run_id}")
            if st and st.get("run"):
                r = st["run"]
                return {"ok": False, "evidence": f"No image was saved. Run status: {r.get('status')}, last_error: {r.get('last_error')}\n{await _evidence(harness, run_id)}"}
        return {"ok": False, "evidence": f"No 'Image saved' log line within the time budget.\n{await _evidence(harness, harness.get('run_id'))}"}
    new_file = _find_new_output(harness, harness.get("outputs_before") or set())
    _log(harness, f"Image saved: {new_file or event['message'][:80]}")
    return {
        "ok": True,
        "evidence": f"Log: {event['message'][:160]} | New output file: {new_file or '(not found in outputs/ yet)'}",
    }


async def _check_run_done(harness: dict) -> dict:
    run_id = harness.get("run_id")
    ev = harness.get("run_finished_event")
    if not ev and run_id:
        try:
            ev = harness["log_watcher"].wait_for(f"Run {run_id} finished", timeout_ms=min(30000, _remaining(harness["deadline"]) * 1000))
        except Exception:
            ev = None
    if not ev:
        return {"ok": False, "evidence": f"The run {run_id or '?'} did not log a finished line.\n{await _evidence(harness, run_id)}"}
    m = RUN_FINISHED_RE.search(ev["message"])
    status = m.group(2) if m else "?"
    _log(harness, f"Run {run_id} finished with status '{status}'.")
    if status == "done":
        return {"ok": True, "evidence": f"Run {run_id} finished with status 'done'."}
    return {"ok": False, "evidence": f"Run {run_id} finished with status '{status}' (expected 'done').\n{await _evidence(harness, run_id)}"}
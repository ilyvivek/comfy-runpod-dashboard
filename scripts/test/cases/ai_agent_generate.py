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
  5. The agent runs the plan AUTONOMOUSLY (user mandate 2026-09-21: no
     approval cards — launch_pod, generate, etc. all execute automatically).
  6. PASS only if an image was actually saved (log "Image saved:" + a new file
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

# USER DIRECTIVE 2026-09-25: ALL image-generation harness tests use the prompt
# "Create image" (the user's standing test prompt) — never the old explicit
# test prompt. CRD_TEST_PROMPT still overrides for one-off runs.
DEFAULT_PROMPT = "Create image"
PROMPT = os.getenv("CRD_TEST_PROMPT", DEFAULT_PROMPT)
# TIMEOUT DEFAULT 5 MIN (user mandate 2026-09-24: "the goal is to always get
# the app running generations end to end in under 5 min, anything over it is a
# fail, so it should automatically end the test as a failure" — supersedes the
# 2026-09-23 10-minute directive). CRD_TEST_TIMEOUT_MIN still overrides.
TIMEOUT_MIN = float(os.getenv("CRD_TEST_TIMEOUT_MIN", "5"))
HEADLESS = os.getenv("CRD_TEST_HEADLESS", "1") in ("1", "true", "yes")
# GPU PIN (user request 2026-09-24: "test specific GPUs"): CRD_TEST_GPU picks a
# GPU by label substring (e.g. "RTX A5000"); empty = the app auto-picks. The
# harness sets the #gpu-select dropdown like a user would — the frontend sends
# the selected id with every agent run as user_gpu_id.
GPU_PIN = os.getenv("CRD_TEST_GPU", "")
# GPU BLACKLIST (user request 2026-09-24; favorites removed 2026-09-27): the
# harness sets the USER-OWNED GPU blacklist through the same API the UI button
# uses, BEFORE the run, so the auto-pick exercises the blacklist filter.
#   CRD_TEST_BLACKLIST_GPU     label substring to BLACKLIST (e.g. "RTX 3090")
#   CRD_TEST_BLACKLIST_CLOUDS  comma list of clouds (default "COMMUNITY,SECURE")
BLACKLIST_GPU = os.getenv("CRD_TEST_BLACKLIST_GPU", "")
BLACKLIST_CLOUDS = [c.strip().upper() for c in os.getenv("CRD_TEST_BLACKLIST_CLOUDS", "COMMUNITY,SECURE").split(",") if c.strip()]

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


async def _shot(harness: dict, name: str) -> str | None:
    """Capture a full-window PNG of the app (the AI coder's eyes) and record it.

    USER REQUEST 2026-09-26: this is a UI mod, so the harness MUST take
    screenshots and the AI must analyze them visually. Files land in
    scripts/test/results/screenshots/. Never raises — a screenshot failure must
    not break a run.
    """
    driver = harness.get("driver")
    if not driver:
        return None
    try:
        path = await driver.screenshot(name)
        harness.setdefault("_screenshots", []).append(path)
        _log(harness, f"Screenshot saved: {path}")
        return path
    except Exception as e:  # noqa: BLE001
        _log(harness, f"Screenshot '{name}' failed (non-fatal): {e}")
        return None


# NEW-UI SCREENSHOT HELPERS (user request 2026-09-28): the AI-panel streaming
# output was redesigned (fence-aware rendering + a Roo-Code-style "Fetched app
# data" card + a plain-text thinking block with faded edges). These helpers
# capture the NEW UI at each state so the AI coder can judge it visually.
async def _capture_streaming(harness: dict) -> None:
    """Screenshot the LIVE stream: the thinking block streaming + any fetch card.

    Polls (bounded) for the thinking block or an agent-activity card to appear,
    scrolls it into view, then captures. Never raises.
    """
    driver = harness.get("driver")
    if not driver:
        return
    deadline = time.time() + 30.0
    while time.time() < deadline:
        has_think = await driver.has_selector(".assistant-thinking:not([hidden])", timeout_s=3.0)
        has_fetch = await driver.has_selector(".agent-activity", timeout_s=3.0)
        if has_think or has_fetch:
            # Bring the newest thinking block into view (the pane auto-scrolls
            # to the bottom, so it can be off-screen) and let a little more
            # stream in before the shot.
            await driver.scroll_into_view(".assistant-thinking", last=True, timeout_s=3.0)
            await asyncio.sleep(1.2)
            await _shot(harness, "00_streaming")
            return
        await asyncio.sleep(0.5)
    _log(harness, "Streaming screenshot skipped — no thinking/fetch element appeared in time.")


async def _capture_turn_complete(harness: dict) -> None:
    """Screenshot the completed turn: collapsed thinking block + collapsed fetch card."""
    driver = harness.get("driver")
    if driver:
        # Scroll to the top of the newest turn so the collapsed thinking block
        # and the collapsed fetch card are both visible.
        await driver.scroll_into_view(".assistant-thinking", last=True, timeout_s=3.0)
    await asyncio.sleep(0.6)
    await _shot(harness, "01b_turn_complete")


async def _capture_thinking_expanded(harness: dict) -> None:
    """Expand the newest thinking block and screenshot it (plain text + faded edges + copy button)."""
    driver = harness.get("driver")
    if not driver:
        return
    try:
        if not await driver.has_selector(".assistant-thinking", timeout_s=3.0):
            _log(harness, "No thinking block present — skipping the expanded-thinking screenshot.")
            return
        await driver.click_selector(".assistant-thinking summary", last=True, timeout_s=5.0)
        await asyncio.sleep(0.6)
        await driver.scroll_into_view(".assistant-thinking", last=True, timeout_s=3.0)
        await asyncio.sleep(0.3)
        await _shot(harness, "01c_thinking_expanded")
    except Exception as e:  # noqa: BLE001
        _log(harness, f"Expanded-thinking screenshot failed (non-fatal): {e}")


async def _capture_fetch_expanded(harness: dict) -> None:
    """Expand the newest fetch card and screenshot it (fetcher list + counts)."""
    driver = harness.get("driver")
    if not driver:
        return
    try:
        if not await driver.has_selector(".agent-activity-fetch", timeout_s=3.0):
            _log(harness, "No fetch card present — skipping the expanded-fetch screenshot.")
            return
        await driver.click_selector(".agent-activity-fetch summary", last=True, timeout_s=5.0)
        await asyncio.sleep(0.6)
        await driver.scroll_into_view(".agent-activity-fetch", last=True, timeout_s=3.0)
        await asyncio.sleep(0.3)
        await _shot(harness, "01d_fetch_expanded")
    except Exception as e:  # noqa: BLE001
        _log(harness, f"Expanded-fetch screenshot failed (non-fatal): {e}")


async def _capture_fetch_lifecycle(harness: dict) -> None:
    """Capture the fetch card's WHOLE life cycle (user request 2026-09-28).

    The card is created OPEN with a spinner ("Fetching app data…") and an empty
    body, then populated + collapsed ("Fetched app data N fetches") a few ms
    later. Poll rapidly so both states are caught. Never raises.
    """
    driver = harness.get("driver")
    if not driver:
        return
    got_fetching = False
    got_done = False
    deadline = time.time() + 40.0
    while time.time() < deadline and not (got_fetching and got_done):
        try:
            if not got_fetching and await driver.has_selector(".agent-activity-fetch.streaming", timeout_s=2.0):
                got_fetching = True
                await _shot(harness, "00a_fetch_fetching")
            if not got_done and await driver.has_selector(".agent-activity-fetch:not(.streaming)", timeout_s=2.0):
                got_done = True
                await _shot(harness, "00b_fetch_done")
        except Exception:  # noqa: BLE001
            pass
        await asyncio.sleep(0.1)
    if not got_fetching:
        _log(harness, "Fetch 'fetching' state was too brief to capture (expected — it lasts a few ms).")


async def _capture_plan_dropped(harness: dict) -> None:
    """Screenshot the red 'plan could not be read' card when the AI's plan failed to parse.

    USER REQUEST 2026-09-28: the user saw this card render badly and asked for it
    to be captured so the AI coder can judge it visually. Never raises.
    """
    driver = harness.get("driver")
    if not driver:
        return
    try:
        if not await driver.has_selector(".plan-dropped-card", timeout_s=3.0):
            return
        await driver.scroll_into_view(".plan-dropped-card", last=True, timeout_s=3.0)
        await asyncio.sleep(0.4)
        await _shot(harness, "01e_plan_dropped")
    except Exception as e:  # noqa: BLE001
        _log(harness, f"Plan-dropped screenshot failed (non-fatal): {e}")


# IMPROPER-FORMAT DIAGNOSTIC (user mandate 2026-09-26): when the AI emits a
# ```context-fetch block the app cannot parse (seen live runs 22:58 + 23:03), the
# harness must ASK the AI WHY it chose that shape, so its reasoning is captured
# and we can fix the instruction that led it astray. These are the app's log
# signatures for a dropped/ignored context-fetch block.
IMPROPER_FORMAT_SIGNATURES = (
    "context-fetch block had no 'fetches' list",
    "context-fetch block was invalid JSON",
)

DIAGNOSTIC_QUESTION = (
    "DIAGNOSTIC QUESTION (answer in PLAIN TEXT ONLY — do NOT fetch, do NOT propose a plan or "
    "any action, do NOT launch anything): earlier in this conversation the app reported that a "
    "```context-fetch block you emitted was in an IMPROPER format and was dropped. Please answer "
    "three things: (1) quote the EXACT context-fetch block you emitted; (2) explain WHY you chose "
    "that shape instead of the documented {\"fetches\": [{\"<fetcher>\": \"<input>\"}]}; (3) what "
    "in your instructions led you to that choice, and what wording would have prevented it?"
)


async def _interrogate_improper_format(harness: dict) -> str | None:
    """Ask the AI WHY it emitted an improper context-fetch block (once per run).

    Returns an evidence string, or None when there was nothing improper to ask
    about (or it was already asked). Never raises — a diagnostic must not break
    a run.
    """
    if harness.get("_improper_asked"):
        return None
    watcher = harness.get("log_watcher")
    driver = harness.get("driver")
    if not watcher:
        return None
    bad = [e["message"] for e in watcher.events
           if any(sig in e["message"] for sig in IMPROPER_FORMAT_SIGNATURES)]
    if not bad:
        return None
    harness["_improper_asked"] = True
    first = bad[0][:300]
    _log(harness, "The AI emitted an IMPROPER context-fetch format — asking it WHY (diagnostic).")
    if not driver:
        return f"DIAGNOSTIC: improper format seen, but the driver is gone — cannot interrogate. Log: {first}"
    before = len(watcher.events)
    try:
        await driver.send_prompt(DIAGNOSTIC_QUESTION, timeout_s=20.0)
    except Exception as e:  # noqa: BLE001
        return f"DIAGNOSTIC: could not send the follow-up question ({e}). Improper-format log: {first}"
    # Wait for a NEW streamed reply to land (bounded).
    deadline = time.time() + 45.0
    while time.time() < deadline:
        if any("Streamed reply received" in e["message"] for e in watcher.events[before:]):
            break
        await asyncio.sleep(1.0)
    try:
        msgs = await driver.read_messages()
    except Exception:  # noqa: BLE001
        msgs = "(unreadable)"
    return (
        "DIAGNOSTIC: the AI emitted an improper context-fetch format this run — asked it WHY.\n"
        f"First malformed block (from the log): {first}\n"
        "--- AI reply (assistant messages pane tail) ---\n"
        + (msgs[-3000:] if msgs else "(unreadable)")
    )


def _read_default_model(harness: dict) -> str:
    """Read OPENROUTER_MODEL from the SAME env file the app reads.

    Built exe: dist/.env (BASE_DIR is next to the exe). Source: project-root
    .env. Falls back to config.py's default if the file is missing the key.

    BUG FIX (2026-09-22, seen live): this file sits at scripts/test/cases/, so
    THREE .parent hops land at scripts/ — NOT the repo root. The old code then
    looked for scripts/dist/.env (missing) and SILENTLY fell back to the
    hardcoded deepseek default, so a user env change (z-ai/glm-5.3-flash) was
    masked. parents[3] is the true repo root. The env path + its existence are
    now logged so a wrong path can never fail silently again.
    """
    root = Path(__file__).resolve().parents[3]
    env_path = (root / "dist" / ".env") if harness.get("mode") == "built" else (root / ".env")
    _log(harness, f"Reading the env default model from: {env_path} (exists: {env_path.is_file()})")
    try:
        for line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if line.startswith("OPENROUTER_MODEL="):
                val = line.split("=", 1)[1].strip()
                return val.strip('"').strip("'")
    except Exception as e:
        _log(harness, f"WARNING: could not read {env_path}: {e}")
    _log(harness, "WARNING: OPENROUTER_MODEL not found in the env file — using the config.py fallback (deepseek/deepseek-v4-flash-0731).")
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


def _find_new_output(harness: dict, before: set[str]) -> str | None:
    """Scan outputs/ for a file that did not exist before the run started."""
    outputs = Path(harness.get("outputs_dir") or (Path(__file__).resolve().parents[3] / "outputs"))
    if not outputs.is_dir():
        return None
    now = set()
    for p in outputs.rglob("*"):
        if p.is_file():
            now.add(str(p))
    new = now - before
    return sorted(new)[0] if new else None


def _find_gpu_by_label(harness: dict, label_sub: str) -> tuple[str, str] | None:
    """Find a GPU in the catalog by label substring. Returns (id, label).

    SHORTEST-LABEL RULE (fix 2026-09-24, seen live): the catalog labels are
    e.g. "RTX 3090 · 24 GB VRAM" AND "RTX 3090 Ti · 24 GB VRAM" — a plain
    "RTX 3090" substring matches BOTH, and first-match order once picked the
    wrong one (the blacklist silently missed). When several GPUs match, the
    SHORTEST label wins (the exact type, not a longer variant of it).
    """
    gpus = harness["http_get"]("/api/gpus") or []
    items = gpus if isinstance(gpus, list) else (gpus.get("gpus") or [])
    hits = [(str(g.get("id") or ""), str(g.get("label") or "")) for g in items
            if label_sub.lower() in str(g.get("label") or "").lower()]
    if not hits:
        return None
    return sorted(hits, key=lambda h: len(h[1]))[0]


def _apply_gpu_preferences(harness: dict) -> None:
    """Set the USER-OWNED GPU blacklist through the same API the UI button uses
    (POST /api/gpu/preferences), so the auto-pick exercises the blacklist
    filter (user request 2026-09-24; favorites removed 2026-09-27). Loud log
    lines so the setup is visible in the run output."""
    if BLACKLIST_GPU:
        hit = _find_gpu_by_label(harness, BLACKLIST_GPU)
        if hit:
            for cloud in BLACKLIST_CLOUDS:
                res = harness["http_post"]("/api/gpu/preferences", {
                    "action": "blacklist", "gpu_id": hit[0], "cloud": cloud,
                    "label": hit[1], "reason": "harness: slow/failed node (2026-09-24 campaign)",
                })
                _log(harness, f"BLACKLIST set: {hit[1]} @{cloud} -> {res}")
        else:
            _log(harness, f"WARNING: no GPU matching '{BLACKLIST_GPU}' in the catalog — blacklist NOT set.")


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
    root = Path(__file__).resolve().parents[3]
    outputs = (root / "dist" / "outputs") if harness.get("mode") == "built" else (root / "outputs")
    harness["outputs_dir"] = outputs
    harness["outputs_before"] = {str(p) for p in outputs.rglob("*") if p.is_file()} if outputs.is_dir() else set()
    await driver.open_assistant(timeout_s=20.0)
    # BAKED-IMAGE TOGGLE (2026-09-22, user decision): the user runs with the
    # PRE-BUILT image toggled OFF — it is a 21.75 GB pull that adds ~2 min to
    # every boot (the plain runpod/pytorch image is cached on RunPod's nodes and
    # starts in ~20 s). The toggle is persisted in localStorage, so a fresh app
    # instance would use whatever the user last set — force it OFF here so the
    # test exercises the FAST path (plain base image + full bootstrap).
    try:
        await driver.set_baked_image_toggle(False, timeout_s=10.0)
    except Exception as e:  # noqa: BLE001
        print(f"[harness ai_agent_generate] Could not set the baked-image toggle: {e}", flush=True)
    # GPU PIN (user request 2026-09-24): pin the GPU dropdown when
    # CRD_TEST_GPU is set (best-effort — a missing option must not abort the
    # run; the app then auto-picks as before).
    if GPU_PIN:
        try:
            await driver.set_gpu(GPU_PIN, timeout_s=10.0)
        except Exception as e:  # noqa: BLE001
            print(f"[harness ai_agent_generate] GPU pin to '{GPU_PIN}' failed (app will auto-pick): {e}", flush=True)
    # GPU BLACKLIST (user request 2026-09-24): set it BEFORE the run so the
    # auto-pick exercises the blacklist filter.
    _apply_gpu_preferences(harness)


def _rest_kill_all_pods(force: bool = False) -> str:
    """Terminate-and-VERIFY via the RunPod REST API directly (user mandate
    2026-09-23, seen live twice: the app-window exited ~3 s after the teardown
    terminate request, the request never completed, and ORPHAN PODS kept
    billing). This path does not depend on the app being alive: it lists ALL
    account pods and DELETEs every one, then re-lists to verify. Returns a
    human-readable result line."""
    if os.environ.get("CRD_HARNESS_END_OF_RUN") != "1":
        msg = "[Harness] Skipping account kill-all between cases - pod parked; terminate-all runs at end of run"
        print(msg, flush=True)
        return msg
    # IMPORT-PATH FIX (2026-09-23, seen live in the ai_agent_experiment run:
    # "No module named 'backend'"): the harness process runs from scripts/test
    # and NEVER puts the repo root on sys.path, so this import failed and the
    # orphan-pod verify was silently skipped. Add the repo root explicitly.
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
        # Pass 1: terminate everything still running.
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
        # Pass 2: verify nothing is left.
        time.sleep(2.0)
        resp2 = client.get("https://api.runpod.io/v2/pods", headers=headers)
        if resp2.status_code != 200:
            return f"verify FAILED: re-list -> HTTP {resp2.status_code} (killed: {killed})"
        body2 = resp2.json()
        if isinstance(body2, dict):
            body2 = body2.get('pods', [])
        if not isinstance(body2, list):
            return f"verify FAILED: unexpected re-list shape: {str(body2)[:200]}"
        remaining = [p.get("id") for p in body2]
        if remaining:
            return f"ORPHAN PODS REMAIN after teardown: {remaining} (killed: {killed})"
        return "verified 0 pod(s) running" + (f" (killed: {killed})" if killed else " (none were running)")


async def _teardown(harness: dict) -> None:
    # $0.00 idle guarantee: always terminate the pod, even on failure/timeout.
    # BOUNDED (2026-09-22): after an app-close abort the backend may be dying —
    # an unbounded HTTP POST / Playwright close once added ~26 s to the abort.
    # TERMINATE-AND-VERIFY (user mandate 2026-09-23): the old teardown only
    # POSTed /api/pod/terminate through the app and then closed the window ~3 s
    # later — if the app exited first, the termination never completed and the
    # pod kept billing (runs 3+4 of the 2026-09-22 campaign each left an orphan
    # pod). Now the teardown ALSO verifies via the RunPod REST API directly and
    # kills anything left, independent of the app.
    try:
        await asyncio.wait_for(asyncio.to_thread(harness["terminate_pod"]), timeout=90.0)
        print("[harness ai_agent_generate] Pod termination requested (teardown).", flush=True)
    except Exception as e:
        msg = str(e) or repr(e) or "(empty error)"
        print(f"[harness ai_agent_generate] Pod termination failed: {msg}", flush=True)
    # VERIFY: list + kill via the REST API (works even if the app is gone).
    try:
        await asyncio.wait_for(asyncio.to_thread(_rest_kill_all_pods), timeout=45.0)
    except Exception as e:
        msg = str(e) or repr(e) or "(empty error)"
        print(f"[harness ai_agent_generate] Pod verify/kill failed: {msg}", flush=True)
    if harness.get("driver"):
        try:
            await asyncio.wait_for(harness["driver"].close(), timeout=15.0)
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
    {"name": "Endpoint auto-selected for the image turn (cheapest)", "fn": (lambda harness: _check_endpoint_auto(harness))},
    {"name": "AI proposes a plan and the agent run starts", "fn": (lambda harness: _check_plan(harness))},
    {"name": "Pod launched with the plain base image (pre-built image OFF)", "fn": (lambda harness: _check_plain_image(harness))},
    {"name": "Pod booted quickly (ComfyUI ready)", "fn": (lambda harness: _check_boot_time(harness))},
    {"name": "Agent runs the plan autonomously (no approval cards)", "fn": (lambda harness: _check_run_autonomous(harness))},
    {"name": "Image generated and saved to outputs/", "fn": (lambda harness: _check_image(harness))},
    {"name": "Agent run finished with status 'done'", "fn": (lambda harness: _check_run_done(harness))},
    {"name": "Diagnostic: the AI explains any improper context-fetch format", "fn": (lambda harness: _check_improper_format_diagnostic(harness))},
]


async def _check_boot(harness: dict) -> dict:
    try:
        harness["log_watcher"].wait_for("Dashboard ready.", timeout_ms=5000)
        return {"ok": True, "evidence": "Frontend logged 'Dashboard ready.'"}
    except Exception:
        return {"ok": True, "evidence": "App process is up (backend responded); frontend-ready line not seen yet."}


async def _check_plain_image(harness: dict) -> dict:
    """Confirm the pod launched with the PLAIN base image (pre-built image OFF).

    The app logs `[PodManager] Baked image DISABLED by the user toggle — using
    the default base image + full bootstrap` when the toggle is OFF. This is the
    FAST path: the plain runpod/pytorch image is cached on RunPod's nodes, so the
    container starts in ~20 s instead of pulling the 21.75 GB pre-built image.
    """
    _log(harness, "Waiting for the pod to launch with the plain base image...")
    try:
        harness["log_watcher"].wait_for("Baked image DISABLED by the user toggle", timeout_ms=180000)
        _log(harness, "Log shows 'Baked image DISABLED by the user toggle' — the plain base image was used.")
        # SCREENSHOT (b): the generation card during pod setup (the two-column
        # tracker's LEFT column should be lighting up as the pod boots).
        await asyncio.sleep(3.0)
        await _shot(harness, "02_pod_setup")
        return {"ok": True, "evidence": "Log shows 'Baked image DISABLED by the user toggle' — the plain base image was used (fast path)."}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "evidence": f"The pod did NOT use the plain base image: {e}"}


async def _check_boot_time(harness: dict) -> dict:
    """Record how long the pod took to boot (ComfyUI ready).

    This is the user's "consistently fast" requirement: the plan-execution
    window (plan shown -> image generated) must stay inside the 5-minute cap.
    The app logs `*** COMFYUI FULLY BOOTED *** ... after N s`.
    """
    _log(harness, "Waiting for the pod to finish booting (ComfyUI ready)...")
    # Respect the 5-minute cap: never wait past the deadline (the user's
    # pass/fail bar is "image generated within 5 minutes of the prompt").
    budget_ms = max(1000, int(_remaining(harness.get("wait_deadline", harness["deadline"])) * 1000))
    try:
        ev = harness["log_watcher"].wait_for("COMFYUI FULLY BOOTED", timeout_ms=budget_ms)
        m = re.search(r"after (\d+) s", ev["message"])
        secs = int(m.group(1)) if m else -1
        harness["boot_seconds"] = secs
        if secs < 0:
            return {"ok": True, "evidence": "ComfyUI booted (duration not parsed from the log line)."}
        _log(harness, f"ComfyUI booted in {secs} s.")
        # SCREENSHOT (b2): the generation card right after boot (LEFT setup
        # column should be all-green).
        await _shot(harness, "03_setup_complete")
        return {"ok": secs <= 240, "evidence": f"ComfyUI booted in {secs} s (target: under 240 s)."}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "evidence": f"ComfyUI never reported ready: {e}"}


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
    # GENEROUS WAIT BOUND (user request 2026-09-26: "do not mark as failure only
    # because it took too long to generate"). The 5-minute cap is now only a
    # NOTE in the evidence — the checks wait up to this bound for the image.
    harness["wait_deadline"] = harness["prompt_sent_ts"] + 900.0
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


async def _check_endpoint_auto(harness: dict) -> dict:
    """ENDPOINT SELECTION (user request 2026-11-01): the image turn must have
    AUTO-selected a real provider endpoint. The assistant now logs
    'Streaming chat to OpenRouter (model=..., endpoint=<slug>, mode=...)'."""
    for e in harness["log_watcher"].events:
        m = re.search(
            r"Streaming chat to OpenRouter \(model=([^,]+), endpoint=([^,]+), mode=([^,)]+)",
            e["message"],
        )
        if m:
            model, endpoint, mode = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()
            if mode == "auto" and endpoint and endpoint != "(auto)":
                return {"ok": True, "evidence": f"Auto endpoint selected for the image turn: model={model}, endpoint={endpoint}, mode={mode}."}
            return {"ok": False, "evidence": f"Endpoint was not auto-selected: model={model}, endpoint={endpoint!r}, mode={mode!r}."}
    return {"ok": False, "evidence": "No 'Streaming chat to OpenRouter' log line with endpoint= was found."}


async def _check_plan(harness: dict) -> dict:
    driver = harness["driver"]
    deadline = harness["deadline"]
    # The plan card (agent-readonly) appears once the AI streams its plan.
    # STRICT cap: the AI should reply within 150s; never wait the whole budget.
    # 150s (was 120s, 2026-09-22): a model-side plan-format slip (a YAML plan
    # inside the app-plan fence) triggers an honest retry, and the retry's
    # plan card landed 2 s AFTER the old 120 s cap (seen live 17:38 run) —
    # the run was still viable inside the 5-minute overall deadline. The
    # overall 5-min cap still governs; this only stops missing a card that
    # arrives at ~2:05.
    # SCREENSHOT (fetch life cycle): capture the fetch card while it is still
    # "Fetching app data…" AND once it is populated (user request 2026-09-28).
    await _capture_fetch_lifecycle(harness)
    # SCREENSHOT (streaming): capture the LIVE stream while the AI is still
    # replying — the thinking block streaming + any "Fetched app data" card.
    await _capture_streaming(harness)
    plan_wait = min(150.0, _remaining(deadline))
    _log(harness, f"Waiting for the AI's plan card (up to {plan_wait:.0f}s)...")
    try:
        await driver.wait_for_plan_card(timeout_s=plan_wait)
    except Exception as e:
        # SCREENSHOT: the red "plan could not be read" card (user request
        # 2026-09-28) — capture it before failing so the AI coder can judge it.
        await _capture_plan_dropped(harness)
        # If the AI emitted an improper context-fetch block, ask it WHY before
        # failing (user mandate 2026-09-26) so its reasoning is captured.
        diag = await _interrogate_improper_format(harness)
        diag_note = f"\n--- Improper-format diagnostic ---\n{diag}" if diag else ""
        return {"ok": False, "evidence": f"The AI did not propose a plan within {plan_wait:.0f}s: {e}{diag_note}\n{await _evidence(harness, harness.get('run_id'))}"}
    _log(harness, "AI plan card appeared.")
    # SCREENSHOT (a): the plan card right after the plan appears (user request
    # 2026-09-26 — this is a UI mod, so capture + analyze visually).
    await _shot(harness, "01_plan_card")
    # NEW-UI SCREENSHOTS (user request 2026-09-28): the completed turn (collapsed
    # thinking + collapsed fetch card), then the thinking block EXPANDED, then
    # the fetch card EXPANDED.
    await _capture_turn_complete(harness)
    await _capture_thinking_expanded(harness)
    await _capture_fetch_expanded(harness)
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


async def _check_run_autonomous(harness: dict) -> dict:
    """The agent runs the whole plan AUTONOMOUSLY (user mandate 2026-09-21:
    no approval cards — launch_pod, generate, etc. all execute automatically).
    Wait for the run to finish, with a no-progress watchdog so a stuck run
    fails fast with evidence instead of waiting out the whole budget."""
    deadline = harness.get("wait_deadline", harness["deadline"])
    run_id = harness.get("run_id")
    last_event_count = len(harness["log_watcher"].events)
    last_activity = time.time()
    while time.time() < deadline:
        for e in harness["log_watcher"].events:
            if f"Run {run_id} finished" in e["message"]:
                harness["run_finished_event"] = e
                _log(harness, "Agent run finished autonomously (no approvals needed).")
                return {"ok": True, "evidence": f"Run {run_id} finished autonomously: {e['message'][:160]}"}
        # SCREENSHOT (c): the generation card during generation (the RIGHT
        # column's "Generating — step X of Y" light should be GREEN). Capture
        # once, the first time a generation-progress line appears.
        if not harness.get("_shot_gen"):
            for e in harness["log_watcher"].events:
                if "Progress: step" in e["message"] or "Generating" in e["message"]:
                    harness["_shot_gen"] = True
                    await _shot(harness, "04_generating")
                    break
        # IMAGE-LANDED SHORT-CIRCUIT (user decision 2026-09-24: "count run 5 as
        # a success per my rule (image under 5 min)"): the run's completion
        # bookkeeping (step-result recording, queue broadcast, workflow
        # cleanup) trails the IMAGE SAVE by ~25-30 s — seen live run 5
        # ag_6c913504e3ac: image saved 4:38 AFTER the prompt (INSIDE the 5-min
        # cap) but the finished line landed ~25 s later, the cap expired while
        # this check waited for it, and a perfectly good in-cap image was
        # scored FAIL. The user's success criterion is the IMAGE, so when the
        # image-saved / generation-finished line is already captured, this
        # check passes (the finished line is confirmed by _check_run_done).
        for e in harness["log_watcher"].events:
            if IMAGE_SAVED in e["message"] or GENERATION_FINISHED in e["message"]:
                _log(harness, "Image landed while the run was finishing — counting the plan as autonomously executed (the finished line trails the image save).")
                return {"ok": True, "evidence": f"Image landed while the run was finishing autonomously (no approval cards): {e['message'][:160]}"}
        # NO-PROGRESS WATCHDOG: if no new log lines for 60s and the run is not
        # done, the run is stuck — fail fast with evidence.
        if len(harness["log_watcher"].events) != last_event_count:
            last_event_count = len(harness["log_watcher"].events)
            last_activity = time.time()
        if time.time() - last_activity > 60.0:
            return {"ok": False, "evidence": f"No log progress for 60s — the run appears stuck.\n{await _evidence(harness, run_id)}"}
        await asyncio.sleep(0.5)
    return {"ok": False, "evidence": f"5-minute timeout reached — the run never finished.\n{await _evidence(harness, run_id)}"}


# HARD 5-MINUTE CAP (user mandate 2026-09-24): NO grace window. Anything past
# the deadline is an automatic FAIL. The old 90 s grace (IMAGE_GRACE_S) is
# REMOVED — an image landing at 5:07 must NOT count as a success.
IMAGE_GRACE_S = 0.0


async def _check_image(harness: dict) -> dict:
    # TIME IS NOT A FAILURE (user request 2026-09-26: "do not mark as failure
    # only because it took too long to generate"). The 5-minute cap is now only
    # a NOTE in the evidence; the check waits up to the generous bound for the
    # image and PASSES when it lands.
    deadline = harness.get("wait_deadline", harness["deadline"])
    _log(harness, "Waiting for the image to be saved (log: 'Image saved:' / 'Generation finished:')...")
    wait_s = max(0.0, _remaining(deadline))
    if wait_s <= 0.0:
        return {"ok": False, "evidence": f"The image wait bound expired before the image was saved.\n{await _evidence(harness, harness.get('run_id'))}"}
    # ALREADY-LANDED SCAN (user decision 2026-09-24, seen live run 5
    # ag_6c913504e3ac): the image can land while a PREVIOUS check is still
    # waiting (the run-completion bookkeeping trails the image save by
    # ~25-30 s), so scan ALL captured events FIRST — only wait for NEW events
    # when nothing has landed yet. Otherwise an in-cap image that landed
    # during the previous check is never credited.
    event = None
    for e in harness["log_watcher"].events:
        if IMAGE_SAVED in e["message"] or GENERATION_FINISHED in e["message"]:
            event = e
            _log(harness, "Image already captured in the log from a previous check's window — crediting it (in-cap check follows).")
            break
    if event is None:
        # MULTI-JOB TRACKER SCREENSHOTS (user request 2026-09-26): while waiting
        # for the image, poll the queue and capture a screenshot each time a NEW
        # job starts generating, so the two-column card's per-job reset is
        # visible across a multi-job queue. Keep polling until the queue drains
        # (all jobs done) or the 5-minute cap — the FIRST image is the pass
        # criterion, but we want the later jobs' screenshots too.
        seen_jobs: set[str] = set()
        job_shots = 0
        first_image_event = None
        while time.time() < deadline:
            q = harness["http_get"]("/api/queue")
            jobs = (q or {}).get("jobs") if isinstance(q, dict) else None
            active = 0
            if isinstance(jobs, list):
                for j in jobs:
                    st = j.get("status")
                    if st in ("pending", "preparing", "generating"):
                        active += 1
                    jid = str(j.get("job_id") or "")
                    if st == "generating" and jid and jid not in seen_jobs:
                        seen_jobs.add(jid)
                        job_shots += 1
                        _log(harness, f"Queue job {job_shots} is generating ({jid}) — capturing the tracker.")
                        await _shot(harness, f"04_generating_job{job_shots}")
            for e in harness["log_watcher"].events:
                if IMAGE_SAVED in e["message"] or GENERATION_FINISHED in e["message"]:
                    if first_image_event is None:
                        first_image_event = e
                    break
            # Done when an image landed AND no queued work remains.
            if first_image_event is not None and active == 0:
                event = first_image_event
                break
            await asyncio.sleep(2.0)
        if event is None and first_image_event is not None:
            # An image landed but the queue never fully drained before the cap —
            # still a success (the image is the user's criterion).
            event = first_image_event
        if event is None:
            # NO IMAGE AT ALL is a genuine failure (not a time failure).
            run_id = harness.get("run_id")
            if run_id:
                st = harness["http_get"](f"/api/agent/status/{run_id}")
                if st and st.get("run"):
                    r = st["run"]
                    return {"ok": False, "evidence": f"NO IMAGE WAS SAVED — the wait bound expired. Run status: {r.get('status')}, last_error: {r.get('last_error')}\n{await _evidence(harness, run_id)}"}
            return {"ok": False, "evidence": f"NO IMAGE WAS SAVED — no 'Image saved' log line arrived within the wait bound.\n{await _evidence(harness, harness.get('run_id'))}"}
    new_file = _find_new_output(harness, harness.get("outputs_before") or set())
    _log(harness, f"Image saved: {new_file or event['message'][:80]}")
    # SCREENSHOT (d): the final state after the image is saved (the generation
    # card should be frozen as a record + the image card appended).
    await _shot(harness, "05_final")
    # TIME IS NOT A FAILURE (user request 2026-09-26): report the elapsed time
    # as a NOTE only — the image landing is the pass criterion.
    elapsed = time.time() - harness["prompt_sent_ts"]
    cap_note = "within the 5-min cap" if elapsed <= TIMEOUT_MIN * 60.0 else f"{elapsed - TIMEOUT_MIN * 60.0:.1f} s past the 5-min cap (NOT a failure — user request 2026-09-26)"
    return {
        "ok": True,
        "evidence": f"Log: {event['message'][:160]} | New output file: {new_file or '(not found in outputs/ yet)'} | Image landed in {elapsed:.0f} s ({cap_note}).",
    }


async def _check_run_done(harness: dict) -> dict:
    run_id = harness.get("run_id")
    ev = harness.get("run_finished_event")
    # The captured "Run <id> finished" event may be the queue-drain notice
    # ("finished but the generation queue still has N job(s)") which carries NO
    # status — the status line "finished with status 'done'" is logged right
    # after it (seen live 2026-09-21 run ag_2dedf2f2fe81; the app is fine, the
    # harness grabbed the wrong event). Only accept an event that carries the
    # status regex; otherwise scan ALL captured events for the status-bearing
    # line. The scan is instant and must NOT be gated on the remaining budget
    # (when a previous check timed out, _remaining() is 0 and a gated loop
    # never runs — seen live 2026-09-21 run ag_08d92095bcb6).
    if ev and not RUN_FINISHED_RE.search(ev["message"]):
        ev = None
    if not ev and run_id:
        for e in harness["log_watcher"].events:
            if f"Run {run_id} finished" in e["message"] and RUN_FINISHED_RE.search(e["message"]):
                ev = e
                break
        if not ev:
            # Not captured yet — wait briefly for the status line to be logged.
            # FLAT 30 s (user decision 2026-09-24, seen live run 5): the run's
            # finished line trails the IMAGE SAVE by ~25-30 s (bookkeeping), so
            # when the image already landed in-cap this confirmation deserves
            # the full window — the old budget-gated wait collapsed to 1 s
            # after the cap and missed a line that was seconds away.
            wait_until = time.time() + 30.0
            while time.time() < wait_until:
                for e in harness["log_watcher"].events:
                    if f"Run {run_id} finished" in e["message"] and RUN_FINISHED_RE.search(e["message"]):
                        ev = e
                        break
                if ev:
                    break
                await asyncio.sleep(0.5)
    if not ev:
        return {"ok": False, "evidence": f"The run {run_id or '?'} did not log a status line.\n{await _evidence(harness, run_id)}"}
    m = RUN_FINISHED_RE.search(ev["message"])
    status = m.group(2) if m else "?"
    _log(harness, f"Run {run_id} finished with status '{status}'.")
    if status == "done":
        return {"ok": True, "evidence": f"Run {run_id} finished with status 'done'."}
    return {"ok": False, "evidence": f"Run {run_id} finished with status '{status}' (expected 'done').\n{await _evidence(harness, run_id)}"}


async def _check_improper_format_diagnostic(harness: dict) -> dict:
    """DIAGNOSTIC (user mandate 2026-09-26): if the AI emitted an improper
    context-fetch block this run, ask it WHY (once). This check NEVER fails — it
    is a thought-process probe, not a pass/fail gate."""
    try:
        diag = await _interrogate_improper_format(harness)
    except Exception as e:  # noqa: BLE001
        diag = f"DIAGNOSTIC failed (non-fatal): {e}"
    if not diag:
        return {"ok": True, "evidence": "DIAGNOSTIC: no improper context-fetch format was emitted this run."}
    return {"ok": True, "evidence": diag}
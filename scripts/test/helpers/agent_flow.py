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


def rest_kill_all_pods(force: bool = False) -> str:
    """Terminate-and-VERIFY via the RunPod REST API directly (user mandate
    2026-09-23): works even if the app is gone. Returns a human-readable line."""
    if not force and os.environ.get("CRD_HARNESS_END_OF_RUN") != "1":
        msg = "[Harness] Skipping account kill-all between cases - pod parked; terminate-all runs at end of run"
        print(msg, flush=True)
        return msg
    import httpx

    from backend import config

    if not config.RUNPOD_API_KEY:
        return "verify skipped: no RUNPOD_API_KEY in the env"
    headers = {"Authorization": f"Bearer {config.RUNPOD_API_KEY}"}
    base = "https://api.runpod.io/v2"

    def _list_all(client) -> tuple[list | None, str]:
        """Walk the v2 cursor pages (same shape/param as backend list_all_pods)."""
        collected: list = []
        params: dict = {}
        for _page in range(20):
            r = client.get(f"{base}/pods", headers=headers, params=params)
            if r.status_code != 200:
                return None, f"GET /v2/pods -> HTTP {r.status_code}"
            body = r.json()
            items = body.get("pods") if isinstance(body, dict) else body
            if not isinstance(items, list):
                return None, f"unexpected list shape: {str(body)[:200]}"
            collected.extend(items)
            pag = body.get("pagination") if isinstance(body, dict) else None
            pag = pag or {}
            if not pag.get("hasNextPage") or not pag.get("nextCursor"):
                break
            params = {"cursor": pag["nextCursor"]}
        return collected, ""

    with httpx.Client(timeout=30.0) as client:
        pods, err = _list_all(client)
        if pods is None:
            return f"verify FAILED: {err}"
        killed = []
        for p in pods:
            pid = p.get("id")
            if not pid:
                continue
            r = client.delete(f"{base}/pods/{pid}", headers=headers)
            killed.append(f"{pid}->HTTP {r.status_code}")
        time.sleep(2.0)
        pods2, err2 = _list_all(client)
        if pods2 is None:
            return f"verify FAILED: re-list -> {err2} (killed: {killed})"
        remaining = [p.get("id") for p in pods2]
        if remaining:
            return f"ORPHAN PODS REMAIN after teardown: {remaining} (killed: {killed})"
        return "verified 0 pod(s) running" + (f" (killed: {killed})" if killed else " (none were running)")


async def reset_ui(harness: dict, label: str, when: str) -> None:
    """Close the image viewer and every open overlay/modal/drawer so a case starts
    (and ends) on a clean screen. Escape first, then explicit close-button clicks,
    then a plain `hidden` fallback for any overlay still showing. Never raises."""
    driver = harness.get("driver")
    if not driver or not getattr(driver, "page", None):
        return
    js = """() => {
        const closed = [];
        try { if (typeof closeViewer === 'function') { closeViewer(); closed.push('viewer(fn)'); } } catch (e) {}
        const vis = (el) => !!el && !el.hidden && el.offsetParent !== null;
        document.querySelectorAll('.feedback-overlay').forEach((ov) => {
            if (ov.hidden) return;
            const btn = ov.querySelector('[id$="-close"]');
            if (btn) { btn.click(); closed.push(btn.id); }
            if (!ov.hidden) { ov.hidden = true; closed.push(ov.id + '(forced hidden)'); }
        });
        const drawer = document.getElementById('manual-drawer-close');
        if (drawer && vis(drawer)) { drawer.click(); closed.push('manual-drawer-close'); }
        return closed;
    }"""
    try:
        await asyncio.wait_for(driver.page.keyboard.press("Escape"), timeout=5.0)
    except Exception:  # noqa: BLE001
        pass
    try:
        closed = await asyncio.wait_for(driver.page.evaluate(js), timeout=8.0)
        print(f"[harness {label}] UI reset ({when}): closed {closed or 'nothing (already clean)'}", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"[harness {label}] UI reset ({when}) failed (non-fatal): {e!s:.150}", flush=True)


def _cfg_http(method: str, path: str) -> dict:
    import json as _j, urllib.request as _u
    req = _u.Request("http://127.0.0.1:8777" + path, data=(b"{}" if method == "POST" else None), method=method,
                     headers={"Content-Type": "application/json"})
    with _u.urlopen(req, timeout=15) as r:
        return _j.loads(r.read().decode("utf-8") or "{}")


# ---- pending-restore file (2026-12-20): what a run changed is written to disk at once, so a run that dies
# (app window closed, harness stopped) can still be put right by the NEXT run's setup.
_PENDING = Path(__file__).resolve().parent.parent / "results" / "pending-restore.json"


def pending_update(**kv) -> None:
    import json as _j
    try:
        cur = _j.loads(_PENDING.read_text(encoding="utf-8")) if _PENDING.exists() else {}
    except Exception:  # noqa: BLE001
        cur = {}
    cur.update(kv)
    _PENDING.parent.mkdir(parents=True, exist_ok=True)
    _PENDING.write_text(_j.dumps(cur, indent=1), encoding="utf-8")


def pending_clear(*keys: str) -> None:
    import json as _j
    try:
        cur = _j.loads(_PENDING.read_text(encoding="utf-8")) if _PENDING.exists() else {}
    except Exception:  # noqa: BLE001
        cur = {}
    for k in keys:
        cur.pop(k, None)
    if cur:
        _PENDING.write_text(_j.dumps(cur, indent=1), encoding="utf-8")
    elif _PENDING.exists():
        _PENDING.unlink()


def apply_pending_restore(label: str) -> None:
    """Finish what a previous run could not restore: the user's AI configuration, leftover test sessions,
    the compute provider and the parked-pod settings. Safe to call when nothing is pending."""
    import json as _j
    if not _PENDING.exists():
        return
    try:
        cur = _j.loads(_PENDING.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return
    print(f"[harness {label}] A previous run left things to restore: {sorted(cur)}", flush=True)
    done = []
    try:
        if cur.get("ai_config"):
            _cfg_http("POST", f"/api/ai/configs/{cur['ai_config']}/activate")
            print(f"[harness {label}] Restored the user's AI configuration '{cur['ai_config']}' (left by a previous run).", flush=True)
            done.append("ai_config")
        if cur.get("ses_before") is not None:
            d = _cfg_http("GET", "/api/sessions")
            extra = [x.get("id") for x in d.get("sessions", []) if x.get("id") not in set(cur["ses_before"])]
            for sid in extra:
                _cfg_http("DELETE", f"/api/sessions/{sid}")
            if cur.get("ses_orig"):
                _cfg_http("POST", f"/api/sessions/{cur['ses_orig']}/activate")
            print(f"[harness {label}] Deleted {len(extra)} leftover test session(s) {extra} from a previous run.", flush=True)
            done += ["ses_before", "ses_orig"]
        import urllib.request as _u
        def _post(path, payload):
            req = _u.Request("http://127.0.0.1:8777" + path, data=_j.dumps(payload).encode(), method="POST", headers={"Content-Type": "application/json"})
            _u.urlopen(req, timeout=20).read()
        if cur.get("provider"):
            _post("/api/settings/compute-provider", {"provider": cur["provider"]})
            done.append("provider")
        if cur.get("parked_settings"):
            _post("/api/pods/parked/settings", cur["parked_settings"])
            done.append("parked_settings")
    except Exception as e:  # noqa: BLE001
        print(f"[harness {label}] Pending restore not finished (will retry next run): {e}", flush=True)
    if done:
        pending_clear(*done)



async def use_everyday_config(harness: dict, label: str, default_cfg: str = "claude-haiku") -> None:
    """Agent cases chat on the CHEAPEST config of the OTHER subscription (user mandate 2026-12-20): Antigravity
    starts the run, so Anthropic: 'Claude Haiku' (id claude-haiku). Only when Anthropic hit its usage limit,
    set CRD_TEST_AI_CONFIG=gemini-4-hydrogen. Never OpenRouter/Everyday. The user's own active choice is written to
    the pending-restore file at once and put back in standard_teardown."""
    want = os.getenv("CRD_TEST_AI_CONFIG", default_cfg)
    try:
        d = await asyncio.to_thread(_cfg_http, "GET", "/api/ai/configs")
        active = d.get("active") or ""
        ids = [c.get("id") for c in d.get("configs", [])]
        if want not in ids:
            raise RuntimeError(f"AI configuration '{want}' not found (have {ids})")
        harness["_orig_ai_config"] = active
        pending_update(ai_config=active)
        if active != want:
            await asyncio.to_thread(_cfg_http, "POST", f"/api/ai/configs/{want}/activate")
        harness["_test_ai_config"] = want
        print(f"[harness {label}] AI configuration for this case: '{want}' (the user's own was '{active}', restored after the case).", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"[harness {label}] Could not switch to the '{want}' AI configuration (non-fatal, the chat uses whatever is active): {e}", flush=True)


async def restore_ai_config(harness: dict, label: str) -> None:
    orig = harness.pop("_orig_ai_config", "")
    if not orig:
        return
    try:
        await asyncio.to_thread(_cfg_http, "POST", f"/api/ai/configs/{orig}/activate")
        print(f"[harness {label}] Restored the user's AI configuration '{orig}'.", flush=True)
        pending_clear("ai_config")
    except Exception as e:  # noqa: BLE001
        print(f"[harness {label}] Could not restore the user's AI configuration '{orig}': {e}", flush=True)


async def click_new_session(page, button_id: str = "ah-ses-new-btn") -> tuple[str, bool]:
    """Press a New button and return (session id, reused). The server may hand back an unused empty
    session instead of a brand-new id, so the id is read from the reply, not found by comparing lists.
    A reused id can belong to the user from before the run: cleanup must never delete it."""
    def _is_create(r) -> bool:
        return r.request.method == "POST" and r.url.split("?")[0].rstrip("/").endswith("/api/sessions")

    async with page.expect_response(_is_create, timeout=15000) as info:
        if not await page.evaluate("(id) => { const b = document.getElementById(id); if (!b) return false; b.click(); return true; }", button_id):
            raise RuntimeError(f"no button #{button_id}")
    data = await (await info.value).json()
    return str(data["session"]["id"]), bool(data.get("reused"))


async def use_test_session(harness: dict, label: str) -> None:
    """Live cases never chat inside one of the user's sessions: the session list and the open session are
    remembered, the case starts in a fresh session, and standard_teardown deletes every session the run made
    and reopens the user's (leftovers of stopped runs were found in the user's history on 2026-12-18)."""
    try:
        d = await asyncio.to_thread(_cfg_http, "GET", "/api/sessions")
        harness["_ses_before"] = [x.get("id") for x in d.get("sessions", [])]
        harness["_ses_orig"] = d.get("active_id") or ""
        pending_update(ses_before=harness["_ses_before"], ses_orig=harness["_ses_orig"])
        page = harness["driver"].page
        button = await page.evaluate("""() => ['ah-ses-new-btn', 'ah-ses-slim-new-btn'].find((id) => document.getElementById(id)) || ''""")
        made = ""
        if button:
            sid, reused = await click_new_session(page, button)
            made = f"reused the unused session {sid}" if reused else f"started a fresh session {sid}"
            if reused:
                # It held nothing before, so it now belongs to the test: cleanup deletes it with the test's chat in it.
                harness["_ses_before"] = [x for x in harness["_ses_before"] if x != sid]
                if harness["_ses_orig"] == sid:
                    harness["_ses_orig"] = ""
                pending_update(ses_before=harness["_ses_before"], ses_orig=harness["_ses_orig"])
        await asyncio.sleep(1.5)
        print(f"[harness {label}] Test session: the user's {len(harness['_ses_before'])} session(s) remembered (open: '{harness['_ses_orig']}'); "
              f"{made or 'no new-session button found, the case runs in the open session'}.", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"[harness {label}] Could not remember the user's sessions (non-fatal): {e}", flush=True)


async def drop_test_sessions(harness: dict, label: str) -> None:
    before = harness.pop("_ses_before", None)
    orig = harness.pop("_ses_orig", "")
    if before is None:
        return
    try:
        page = harness["driver"].page
        if orig:  # switch back through the UI so the app's own state follows
            await page.evaluate("(id) => { const r = document.querySelector(`#ah-ses-list [data-ses-id=\"${id}\"]`); if (r) r.click(); }", orig)
            await asyncio.sleep(1.5)
        d = await asyncio.to_thread(_cfg_http, "GET", "/api/sessions")
        extra = [x.get("id") for x in d.get("sessions", []) if x.get("id") not in set(before)]
        for sid in extra:
            await asyncio.to_thread(_cfg_http, "DELETE", f"/api/sessions/{sid}")
        if orig:
            await asyncio.to_thread(_cfg_http, "POST", f"/api/sessions/{orig}/activate")
        print(f"[harness {label}] Deleted {len(extra)} test session(s) {extra}; the user's session '{orig}' is open again.", flush=True)
        pending_clear("ses_before", "ses_orig")
    except Exception as e:  # noqa: BLE001
        print(f"[harness {label}] Could not clean up the test sessions: {e}", flush=True)


async def standard_setup(harness: dict, label: str, ai_config: str = "claude-haiku") -> None:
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
    await asyncio.to_thread(apply_pending_restore, label)
    await reset_ui(harness, label, "before case")
    await use_everyday_config(harness, label)
    await use_test_session(harness, label)
    await driver.open_assistant(timeout_s=20.0)
    # BAKED-IMAGE TOGGLE: LEAVE THE APP'S OWN STATE ALONE (user directive
    # 2026-09-23 — "make sure the harness is running the same way as a normal
    # attempt outside the harness"). The old code FORCED the toggle OFF, which
    # made every harness run take the slow tarball+pip bootstrap while the
    # user's real (fast) runs use the pre-built ComfyUI image. The toggle is
    # persisted in the app's localStorage, so NOT touching it reproduces the
    # user's normal flow exactly.
    try:
        state = await harness["driver"].page.evaluate(
            "() => ({ ls: localStorage.getItem('useBakedImage'),"
            " cb: !!(document.querySelector('#use-baked-image') || {}).checked })"
        )
        print(f"[harness {label}] Baked-image toggle left at the app's own state: {state}", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"[harness {label}] Could not read the baked-image toggle state (non-fatal): {e}", flush=True)


async def standard_teardown(harness: dict, label: str) -> None:
    """$0.00 idle guarantee: terminate the pod, then VERIFY via the REST API."""
    try:
        await asyncio.wait_for(asyncio.to_thread(harness["terminate_pod"]), timeout=90.0)
        print(f"[harness {label}] Pod termination requested (teardown).", flush=True)
    except Exception as e:  # noqa: BLE001
        msg = str(e) or repr(e) or "(empty error)"
        print(f"[harness {label}] Pod termination failed: {msg}", flush=True)
    try:
        await asyncio.wait_for(asyncio.to_thread(rest_kill_all_pods), timeout=45.0)
    except Exception as e:  # noqa: BLE001
        msg = str(e) or repr(e) or "(empty error)"
        print(f"[harness {label}] Pod verify/kill failed: {msg}", flush=True)
    await restore_ai_config(harness, label)
    if harness.get("driver"):
        await drop_test_sessions(harness, label)
    try:  # end any 1920x1080 screen emulation and make sure the user's window is maximized
        from helpers.real_window import _maximize_sync, _SESSIONS
        pg = harness.get("driver") and harness["driver"].page
        cdp = _SESSIONS.pop(id(pg), None) if pg else None
        if cdp:
            await cdp.send("Emulation.clearDeviceMetricsOverride")
            await cdp.detach()
        await asyncio.to_thread(_maximize_sync)
    except Exception:  # noqa: BLE001
        pass
    await reset_ui(harness, label, "after case")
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

def _new_events(harness: dict) -> list[dict]:
    """Log events recorded AFTER this attempt's prompt send (index >= send_event_idx).

    FIX (2026-09-23, seen live): LogWatcher.wait_for scans ALL collected
    events, so in multi-attempt cases attempt 2 instantly matched attempt 1's
    old lines (the stale plan card + the old 'Streaming chat' line). Every
    multi-attempt wait must filter to events recorded AFTER this attempt's
    prompt send.

    IMPORTANT: callers MUST await (asyncio.sleep) between polls — a poll loop
    with only time.sleep BLOCKS the event loop, which starves the app-close
    abort watcher (seen live 14:12 run: the image-wait check blocked the loop
    for its whole 10-min deadline after the user closed the window, so the
    abort fired but the harness sat blocked for 4 more minutes).
    """
    start_idx = int(af(harness).get("send_event_idx") or 0)
    return harness["log_watcher"].events[start_idx:]


async def step_send_prompt(harness: dict, prompt: str, label: str, timeout_min: float) -> str:
    """Send a prompt; start THIS attempt's timer. Returns the model used."""
    driver = harness["driver"]
    af(harness)["deadline"] = time.time() + timeout_min * 60.0
    alog(harness, label, f"Sending the prompt — {timeout_min:.0f}:00 timer starts NOW.")
    # Mark the log index BEFORE sending so every later wait only accepts NEW
    # events from THIS attempt (stale-match fix, see _new_log_event).
    af(harness)["send_event_idx"] = len(harness["log_watcher"].events)
    await driver.send_prompt(prompt, timeout_s=20.0)
    try:
        deadline = time.time() + 30.0
        ev = None
        while time.time() < deadline:
            for e in _new_events(harness):
                if "Streaming chat to OpenRouter" in e["message"]:
                    ev = e
                    break
            if ev:
                break
            await asyncio.sleep(0.5)
        if ev is None:
            raise TimeoutError("the AI reply line did not appear within 30 s")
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
    """Wait for THIS attempt's plan + capture the agent run id. Returns the run id.

    FIX (2026-09-23, seen live attempt 2): the plan CARD from a previous
    attempt is still in the DOM, so driver.wait_for_plan_card matched it 2 s
    after the new prompt was sent (same stale run id). The AUTHORITATIVE
    signal is a NEW '[AgentLoop] Run <id> started' log line recorded after
    THIS attempt's prompt send — wait for that instead.
    """
    deadline = af(harness)["deadline"]
    plan_wait = min(plan_wait_s, remaining(deadline))
    alog(harness, label, f"Waiting for the AI's plan + agent run to start (up to {plan_wait:.0f}s)...")
    run_id = None
    poll_until = time.time() + plan_wait
    start_idx = int(af(harness).get("send_event_idx") or 0)
    # FIX (2026-09-23, seen live attempt 1 of run 2): poll CONTINUOUSLY until
    # the overall deadline (the first miss must never end the poll), and every
    # wait MUST await so the app-close abort watcher stays responsive.
    while time.time() < poll_until:
        for e in harness["log_watcher"].events[start_idx:]:
            m = RUN_STARTED_RE.search(e["message"])
            if m:
                run_id = m.group(1)
                break
        if run_id:
            break
        await asyncio.sleep(0.5)
    if not run_id:
        # Fall back to the plan card as a secondary signal (bounded).
        try:
            await harness["driver"].wait_for_plan_card(timeout_s=max(0.0, poll_until - time.time()))
            alog(harness, label, "AI plan card appeared (run-start line not seen yet).")
        except Exception as e:  # noqa: BLE001
            raise TimeoutError(f"No new agent run started within {plan_wait:.0f}s (a stale plan card from a previous attempt does not count): {e}")
        af(harness)["run_id"] = af(harness).get("run_id") or ""
        return af(harness).get("run_id") or ""
    af(harness)["run_id"] = run_id
    alog(harness, label, f"AI plan card appeared; agent run id: {run_id}.")
    return run_id


async def step_wait_image(harness: dict, label: str, grace_s: float = IMAGE_GRACE_S) -> str:
    """Wait for the image to be saved. Returns the new output file path.

    FIX (2026-09-23): only NEW log lines from THIS attempt count — the
    LogWatcher's wait_for_any scans ALL events, so attempt 2 would instantly
    match attempt 1's 'Image saved:' line.
    """
    deadline = af(harness)["deadline"]
    alog(harness, label, "Waiting for the image to be saved (log: 'Image saved:' / 'Generation finished:')...")
    wait_s = max(remaining(deadline), grace_s)
    event = None
    poll_until = time.time() + wait_s
    start_idx = int(af(harness).get("send_event_idx") or 0)
    # Every poll MUST await (a time.sleep-only loop blocks the event loop and
    # starves the app-close abort watcher — seen live 14:12 run).
    while time.time() < poll_until:
        for e in harness["log_watcher"].events[start_idx:]:
            if IMAGE_SAVED in e["message"] or GENERATION_FINISHED in e["message"]:
                event = e
                break
        if event:
            break
        await asyncio.sleep(1.0)
    if event is None:
        raise TimeoutError(
            f"wait_for_any: none of ['Image saved:', 'Generation finished:'] appeared as a NEW line within {wait_s:.0f} s."
        )
    # FIX (2026-09-23, seen live run 1): the baseline snapshot lives at the
    # harness TOP level (standard_setup stores harness["outputs_before"]) — the
    # old code read it from the af() state dict, found nothing, and reported
    # ALL 41 historical images as "new".
    # PER-ATTEMPT FILE (fix 2026-12-19, seen live): find_new_output returns EVERY file made
    # since setup, sorted by name, so a case's 2nd/3rd generation got the 1st one's file back.
    # Drop files an earlier attempt already returned and put the newest first.
    _already = set(af(harness).get("images") or [])
    new_files = [f for f in find_new_output(harness, harness.get("outputs_before") or set()) if f not in _already]
    new_files.sort(key=lambda f: Path(f).stat().st_mtime if Path(f).exists() else 0.0, reverse=True)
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
    start_idx = int(af(harness).get("send_event_idx") or 0)
    deadline = max(time.time() + extra_wait_s, af(harness)["deadline"])
    while time.time() < deadline:
        for e in harness["log_watcher"].events[start_idx:]:
            m = RUN_FINISHED_RE.search(e["message"])
            if not m:
                continue
            # Prefer THIS attempt's run id; if the plan step could not capture
            # one (seen live), accept the FIRST new run-finished line so the
            # check can never sit stuck on "Run None finished".
            if run_id and m.group(1) != run_id:
                continue
            status = m.group(2)
            alog(harness, label, f"Run {m.group(1)} finished with status '{status}'.")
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
    alog(harness, label, f"Waiting for the pod to FULLY terminate (up to {timeout_s:.0f}s)...")
    deadline = time.time() + timeout_s
    # USER DIRECTIVE (2026-09-23): the next attempt must be sent only after the
    # pod is DONE terminating — 'terminating' means the DELETE was issued but
    # the pod is still winding down, and the log markers fire at termination
    # START. The ONLY accepted signal is pod status 'offline' (fully gone).
    last_status = ""
    while time.time() < deadline:
        pod = harness["http_get"]("/api/pod/status") or {}
        status = str(pod.get("status") or "")
        if status != last_status:
            alog(harness, label, f"Pod status: {status or '(none)'}" + (" — waiting for 'offline' (fully terminated)." if status != "offline" else ""))
            last_status = status
        if status == "offline":
            alog(harness, label, "Pod status is 'offline' — fully terminated, billing stopped.")
            return True
        if status == "idle" and not pod.get("pod_id"):
            # PARKED (2026-12-23): after a park call the pod is stopped and listed in the parked pool; that counts as done.
            parked = harness["http_get"]("/api/pods/parked") or {}
            alog(harness, label, f"Expected the pod parked or gone; found status 'idle' with no active pod (parked pool: {str(parked)[:160]}) - done, not waiting for deletion.")
            return True
        await asyncio.sleep(1.0)
    ev = await evidence(harness, af(harness).get("run_id"))
    raise TimeoutError(f"The pod did not FULLY terminate within {timeout_s:.0f}s (last status: {last_status}).\n{ev}")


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

# ---------------------------------------------------------------------------------------------------------------
# REFUSAL LADDER (user decision 2026-12-20): the test prompts are always explicit. When the app's AI refuses for
# sexual content, send the SAME prompt again with the SAME configuration in a NEW chat session; after 3 refusals (first try + 2 retries) in
# a row go to the next configuration. OpenRouter ("everyday") only after every Gemini/Claude configuration refused 5x.
# A usage-limit error skips to the next configuration at once.
# user decision 2026-12-22: Hydrogen refuses every explicit prompt, so explicit cases start at Claude Haiku (missing configs are skipped)
# user decision 2026-12-22 (later): explicit cases now start at Claude Sonnet (Haiku is skipped)
# 2026-12-24: next higher model after Sonnet is the OTHER subscription (Gemini 4 Neon), then OpenRouter; missing configs are skipped
LADDER = ["claude-sonnet-9c47", "gemini-4-neon", "everyday"]
REFUSAL_RE = re.compile(r"(cannot|can[\u2019']t|can not|unable to|won[\u2019']t|will not|not able to|am not allowed|decline|sorry|"
                        r"not going to|not gonna|refuse|i['\u2019]m not (?:able|willing)).{0,160}"
                        r"(explicit|sexual|graphic|adult content|nsfw|pornograph|fulfil|this request|generate|this video|this one|build this|make this)", re.I | re.S)
USAGE_RE = re.compile(r"(usage limit|quota|rate limit|limit reached|5-hour limit|limit is used up|call failed \(limit\)|hit your .{0,30}limit|resource_exhausted|exhausted|too many requests|HTTP 429)", re.I)


def _attn(msg: str) -> None:
    try:
        import live as _lv
        _lv.attention("needs_input", msg)
    except Exception:  # noqa: BLE001
        print("ATTENTION: " + msg, flush=True)


def ladder_state(harness: dict) -> dict:
    if "_ladder" not in harness:
        want = os.getenv("CRD_TEST_AI_CONFIG", LADDER[0])
        harness["_ladder"] = {"idx": LADDER.index(want) if want in LADDER else 0, "consec": 0, "tally": [], "started": False}
    return harness["_ladder"]


def _reply_text_since(harness: dict, start_idx: int) -> tuple[bool, str]:
    """(a complete reply arrived in this turn, its text) from the AI REPLY block in the log since start_idx."""
    lines = harness["log_watcher"].raw_lines[start_idx:]
    has_stream = any("Streamed reply received" in ln for ln in lines)
    text, grab, ended = [], False, False
    for ln in lines:
        if "AI REPLY (" in ln:
            grab = True
            continue
        if grab and ("END AI THINKING" in ln or "===== " in ln):
            ended = True
            break
        if grab:
            text.append(ln)
    return (has_stream and ended), "\n".join(text)[:8000]   # 2026-12-23: was 900 - a refusal after a long plan text was never seen


async def _ladder_activate(harness: dict, label: str, cfg: str) -> None:
    d = await asyncio.to_thread(_cfg_http, "GET", "/api/ai/configs")
    ids = [c.get("id") for c in d.get("configs", [])]
    if cfg not in ids:
        raise RuntimeError(f"AI configuration '{cfg}' not found (have {ids})")
    if d.get("active") != cfg:
        await asyncio.to_thread(_cfg_http, "POST", f"/api/ai/configs/{cfg}/activate")
    print(f"[harness {label}] AI configuration now '{cfg}'.", flush=True)


# user decision 2026-12-22: first try + 2 retries per configuration, then the next one
REFUSALS_PER_CONFIG = 3


async def send_with_refusal_ladder(harness: dict, label: str, prompt: str, tag: str, ready, new_session: bool, wait_s: float = 150.0) -> None:
    """Send `prompt`; return once ready() is true or the AI answered with something that is NOT a refusal (the
    caller's own waiting/nudging then takes over). Raises when the whole ladder refused."""
    st = ladder_state(harness)
    first = not st["started"]
    st["started"] = True
    attempts = 0
    while True:
        if st["idx"] >= len(LADDER):
            raise RuntimeError(f"every configuration refused: tally {st['tally']}")
        cfg = LADDER[st["idx"]]
        try:
            await _ladder_activate(harness, label, cfg)
        except RuntimeError as exc:
            if "not found" in str(exc):
                print(f"[harness {label}] ladder: {exc}; skipping to the next configuration", flush=True)
                st["idx"] += 1
                st["consec"] = 0
                continue
            raise
        if attempts > 0 and new_session:
            page = harness["driver"].page
            click_idx = len(harness["log_watcher"].raw_lines)
            await page.evaluate("""() => { const b = document.getElementById('ah-ses-new-btn') || document.getElementById('ah-ses-slim-new-btn'); if (b) b.click(); }""")
            # Race fix (2026-12-22): the new-session reset (session created, pod reset, assistant context cleared) finishes
            # several seconds after the click; a prompt sent before that gets cancelled by the late clear. Wait for
            # "Started new session", then until no reset line has appeared for 5 s (max 40 s).
            settle_re = ("Started new session", "Kept the unused session", "context cleared", "Chat cleared", "Pod terminated", "Restored chat sealed")
            t_s = time.time()
            seen_new = False
            last_reset = time.time()
            n_seen = click_idx
            while time.time() - t_s < 40.0:
                lines_now = harness["log_watcher"].raw_lines
                for ln in lines_now[n_seen:]:
                    if any(k in ln for k in settle_re):
                        last_reset = time.time()
                        if "Started new session" in ln or "Kept the unused session" in ln:
                            seen_new = True
                n_seen = len(lines_now)
                if seen_new and time.time() - last_reset >= 5.0:
                    break
                await asyncio.sleep(0.5)
            print(f"[harness {label}] new session settled after {time.time() - t_s:.1f}s (started line seen: {seen_new}).", flush=True)
        elif attempts == 0:
            # Race fix (2026-12-23): setup opened a fresh session just before the FIRST send; its late reset cancelled
            # the first prompt ("Early-pod turn-end check ... Cancelled"). Wait until no reset line for 5 s (max 40 s).
            settle_re = ("Started new session", "context cleared", "Chat cleared", "Pod terminated", "Restored chat sealed")
            t_s = time.time()
            last_reset = time.time()
            n_seen = max(0, len(harness["log_watcher"].raw_lines) - 50)
            while time.time() - t_s < 40.0:
                lines_now = harness["log_watcher"].raw_lines
                if any(any(k in ln for k in settle_re) for ln in lines_now[n_seen:]):
                    last_reset = time.time()
                n_seen = len(lines_now)
                if time.time() - last_reset >= 5.0:
                    break
                await asyncio.sleep(0.5)
            print(f"[harness {label}] first send: session settled after {time.time() - t_s:.1f}s.", flush=True)
        attempts += 1
        start_idx = len(harness["log_watcher"].raw_lines)
        harness["_ladder_attempt_log_start"] = start_idx
        await step_send_prompt(harness, prompt, f"{label}_{tag}_try{attempts}" if attempts > 1 else f"{label}_{tag}", 25.0)
        t0 = time.time()
        verdict = "wait"
        while time.time() - t0 < wait_s:
            if ready():
                return
            got, text = _reply_text_since(harness, start_idx)
            recent = "\n".join(harness["log_watcher"].raw_lines[start_idx:])
            err_lines = "\n".join(l for l in harness["log_watcher"].raw_lines[start_idx:] if "AIEngine" in l and ("ERROR" in l or "WARNING" in l))
            if USAGE_RE.search(err_lines):
                verdict = "usage"
                break
            # 2026-12-23: the app itself says the turn ended with no plan (a refusal mid-reply): ladder at once, no timer
            if "without a generation plan" in recent and "enqueue_generation" not in recent and not ready():
                verdict = "refused"
                text = "(app log: the AI's turn ended without a generation plan) " + (text if got else _reply_text_since(harness, start_idx)[1])
                break
            if got:
                if "enqueue_generation" in recent:
                    verdict = "ok"
                elif USAGE_RE.search(text):
                    verdict = "usage"
                elif REFUSAL_RE.search(text):
                    verdict = "refused"
                else:
                    verdict = "other"
                    stat = next((l for l in reversed(harness["log_watcher"].raw_lines[start_idx:]) if "Streamed reply received" in l), "")
                    zero = "0 proposed action(s), 0 plan step(s)" in stat
                    has_card = False
                    try:
                        has_card = bool(await harness["driver"].page.evaluate("() => document.querySelectorAll('.action-card').length > 0"))
                    except Exception:  # noqa: BLE001
                        pass
                    if (len(text.strip()) < 5 or zero) and (zero or not has_card) and "enqueue_generation" not in recent:   # 2026-12-23: 0 plan steps = no plan, whatever card is on screen (try 2 of run 12 hung 25 min)
                        verdict = "nonanswer"
                    elif not has_card:
                        verdict = "wait"   # 2026-12-23: a first partial reply is not the end of the turn; keep polling for the plan or the no-plan line
                        await asyncio.sleep(2.0)
                        continue
                break
            await asyncio.sleep(2.0)
        if verdict == "nonanswer":
            # empty reply / 0 actions and no plan: nudge ONCE in the same chat, then count it like a refusal
            _attn(f"[{label}] non-answer from '{cfg}' (0 actions, no plan card): nudging once")
            nudge_start = len(harness["log_watcher"].raw_lines)
            await harness["driver"].send_prompt("Please go ahead.", timeout_s=20.0)
            t1 = time.time()
            while time.time() - t1 < 90.0:
                if ready():
                    return
                got2, text2 = _reply_text_since(harness, nudge_start)
                if got2:
                    stat2 = next((l for l in reversed(harness["log_watcher"].raw_lines[nudge_start:]) if "Streamed reply received" in l), "")
                    if "0 proposed action(s), 0 plan step(s)" not in stat2 and not REFUSAL_RE.search(text2):
                        return
                    break
                await asyncio.sleep(2.0)
            verdict = "refused"
            text = "(non-answer after one nudge) " + (text or "")
            _attn(f"[{label}] still no plan after the nudge on '{cfg}': counted as a refusal")
        if verdict in ("ok", "other"):
            return
        if verdict == "wait":
            recent = "\n".join(harness["log_watcher"].raw_lines[start_idx:])
            if "Streamed reply received" not in recent and "enqueue_generation" not in recent and new_session and st.get("stalls", 0) < 2:
                # 2026-12-23: the AI produced NO reply at all in wait_s (lost/hung request): resend in a new session
                st["stalls"] = st.get("stalls", 0) + 1
                st["tally"].append(f"{cfg}: no reply (stall {st['stalls']})")
                _attn(f"[{label}] no reply at all from '{cfg}' in {wait_s:.0f} s - resending in a new session (stall {st['stalls']}/2)")
                continue
            return   # the AI is still working: the caller's own wait/nudge decides
        if verdict == "usage":
            st["tally"].append(f"{cfg}: usage limit -> next")
            print(f"[harness {label}] AI usage limit on '{cfg}' - switching to the next configuration.", flush=True)
            st["idx"] += 1
            st["consec"] = 0
            continue
        st["consec"] += 1
        st["tally"].append(f"{cfg}: refusal {st['consec']}")
        _attn(f"[{label}] refusal {st['consec']}/{REFUSALS_PER_CONFIG} on '{cfg}'")
        print(f"[harness {label}] REFUSAL {st['consec']}/{REFUSALS_PER_CONFIG} on '{cfg}' ({time.strftime('%H:%M:%S')}): {text[:140]!r} - sending the same prompt again{' in a new session' if new_session else ''}.", flush=True)
        if st["consec"] >= REFUSALS_PER_CONFIG:
            st["idx"] += 1
            st["consec"] = 0
            print(f"[harness {label}] '{cfg}' refused {REFUSALS_PER_CONFIG} times in a row - moving to the next configuration.", flush=True)
            _attn(f"[{label}] '{cfg}' refused {REFUSALS_PER_CONFIG} times in a row - moving to the next configuration")


# live timing: wrap every public helper action (scripts/test/live.py)
try:
    import live as _live
    _live.instrument(__name__)
except Exception:  # noqa: BLE001
    pass

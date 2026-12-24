"""Comfy RunPod Dashboard — automated test harness.

Plain-English auto-runner for the Comfy RunPod Dashboard desktop app. The
harness spawns the REAL app (the packaged exe, or source mode), tails its
dashboard.log for milestones, drives the actual UI with Playwright (attaching
to the app's own WebView2 window via CDP, or a Chromium browser pointed at the
app's real URL), and reports plain-English PASS/FAIL with diagnostic evidence.

Contract:
  INPUT:  optional test names (default: all). Env vars:
            CRD_TEST_PROMPT      — the prompt sent to the AI agent
            CRD_TEST_DRIVER      — webview2 | browser | auto (default auto)
            CRD_TEST_HEADLESS    — 1 to run the fallback browser headless
            CRD_TEST_SETUP_TIMEOUT_S — per-case setup() hard cap, seconds (default 150)
            CRD_TEST_CHECK_TIMEOUT_S — per-check hard cap, seconds (default 360)
            CRD_TEST_CASE_TIMEOUT_S  — per-case hard cap, seconds (default 900)
            CRD_TEST_TIMEOUT_MIN — minutes from prompt send (default 10,
                                   user directive 2026-09-23)
  OUTPUT: scripts/test/results/last-run.txt (plain English)
          scripts/test/results/last-run.json (machine-readable)
  EXIT:   0 if all pass, 1 if any fail

Usage:
  .\\venv\\Scripts\\python.exe scripts\\test\\run.py                 # run all cases
  .\\venv\\Scripts\\python.exe scripts\\test\\run.py ai_agent_generate

This directory is a sidecar — the app does not import it. The app's behavior
is not changed by the presence or absence of this directory.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import live  # live events / control file / timing (scripts/test/live.py)

# APP-CLOSE ABORT FLAG (fix 2026-09-22, user mandate "FIX IT PERMANENTLY"):
# a case's check can BLOCK the asyncio event loop with a synchronous
# LogWatcher.wait_for(...) call — the loop-starvation is exactly why the
# 16:37 run kept waiting ~2 min after the user closed the window (the async
# CDP-port watcher never got scheduled). This event is set by a plain daemon
# THREAD (threads are immune to event-loop starvation) the moment the app
# window/CDP port/process is gone; every blocking wait checks it every poll
# and raises immediately. Cleared before each check by the core wrapper.
APP_CLOSED_EVENT = threading.Event()

# USER-CLOSE CLARITY (user mandate 2026-09-22): when the watcher fires, it
# records WHEN the close was detected and WHICH signal fired, so the report
# says unambiguously "the user closed the app window" — never a vague "the
# app was closed". The AI reads this from the report and knows to (a) treat
# the close as a user action, (b) investigate the logs for what went wrong
# before the close, and (c) continue the task afterwards.
APP_CLOSED_AT: float | None = None
APP_CLOSED_REASON: str = ""

# HARNESS-ONLY BOOT-FAILURE ABORT (user mandate 2026-12-14): during a harness
# run ONLY, the moment the app logs that a pod reached the user's boot-failure
# threshold ("BOOT FAILURE recorded at the"), immediately terminate the pod and
# stop the entire harness run so tests never waste time or RunPod money. Never
# alters the app's own user-owned stall/boot thresholds.
BOOT_FAILURE_EVENT = threading.Event()
BOOT_FAILURE_LINE: str = ""
BOOT_FAILURE_MARKER = "BOOT FAILURE recorded at the"
# Test-tool only (not an app pod limit): after a boot failure, how long the harness waits to see the
# app recover (new race or ComfyUI ready) before stopping the run for a fix.
RERACE_GRACE_S = 150
RERACE_PROGRESS_MARKERS = ("COMFYUI FULLY BOOTED", "[PodManager] RACE:", "Pod ready ", "GPU race started")


def _mark_boot_failure(line: str) -> None:
    global BOOT_FAILURE_LINE
    first = not BOOT_FAILURE_EVENT.is_set()
    BOOT_FAILURE_LINE = (line or "").strip()
    BOOT_FAILURE_EVENT.set()
    if first:
        print(
            f"[harness] BOOT FAILURE THRESHOLD REACHED at {time.strftime('%H:%M:%S')} "
            f"— terminating pod and stopping the harness run: {BOOT_FAILURE_LINE}",
            flush=True,
        )
        try:
            http_post("/api/pod/terminate", timeout=20)
            print("[harness] Pod termination requested after boot-failure threshold abort.", flush=True)
        except Exception as exc:
            print(f"[harness] Pod termination request after boot-failure abort failed (teardown will retry): {exc}", flush=True)


def _boot_failure_evidence() -> str:
    return (
        "BOOT FAILURE THRESHOLD REACHED (harness-only abort) — pod terminated and "
        f"harness run stopped immediately to avoid wasting time and RunPod money: {BOOT_FAILURE_LINE}"
    )


def _mark_app_closed(reason: str) -> None:
    global APP_CLOSED_AT, APP_CLOSED_REASON
    # Print ONCE (fix 2026-09-23, seen live: several watcher paths called this
    # in the same second and the console flooded with 11 identical lines).
    first = APP_CLOSED_AT is None
    APP_CLOSED_AT = time.time()
    APP_CLOSED_REASON = reason
    if first:
        print(
            f"[harness] APP WINDOW CLOSED at {time.strftime('%H:%M:%S')} "
            f"(detected via: {reason}) — aborting the current check.",
            flush=True,
        )


def _what_was_wrong_before(lines: list[str]) -> str:
    """Last minutes of the log before an app close: how long nothing meaningful happened, whether a pod was billing,
    job failures and warnings. A user close is a problem report, so this says what the person was looking at."""
    import re as _re
    skip = ("uvicorn.access", "Pod scan:", "Fetched pod log", "PodGPU", "TimeLock", "Tray: status", "StallHistory", "asyncio")
    stamp = _re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)")
    events, last_ts, pod_line, bad = [], None, "", []
    for ln in lines:
        m = stamp.match(ln)
        if not m:
            continue
        last_ts = m.group(1)
        if "Pod scan:" in ln and "RUNNING" in ln:
            pod_line = ln.strip()[-110:]
        if any(k in ln for k in ("FAILED", " ERROR", "WARNING", "BOOT FAILURE", "stall")) and not any(k in ln for k in skip):
            bad.append(ln.strip()[-170:])
        if not any(k in ln for k in skip):
            events.append((m.group(1), ln.strip()[-150:]))
    if not events or last_ts is None:
        return "no log lines available"
    import datetime as _dt
    f = "%Y-%m-%d %H:%M:%S"
    try:
        idle = (_dt.datetime.strptime(last_ts, f) - _dt.datetime.strptime(events[-6][0] if len(events) > 6 else events[0][0], f)).total_seconds()
    except Exception:  # noqa: BLE001
        idle = -1
    quiet = ""
    # find the longest quiet stretch between meaningful events in the window
    gaps = []
    for a, b in zip(events, events[1:]):
        try:
            gaps.append(((_dt.datetime.strptime(b[0], f) - _dt.datetime.strptime(a[0], f)).total_seconds(), a[0], b[0]))
        except Exception:  # noqa: BLE001
            pass
    if gaps:
        g = max(gaps)
        quiet = f"longest quiet stretch {g[0]:.0f} s ({g[1][11:]} -> {g[2][11:]}); "
    return (quiet + f"last meaningful event {events[-1][0][11:]}: {events[-1][1]}; pod: {pod_line or 'no running pod seen in the last log window'}; "
            f"problems in the last log window: {bad[-3:] or 'none'}")


def _app_closed_evidence(context: str, harness: dict | None = None) -> str:
    """Diagnose SPECIFICALLY why the app closed (user close vs crash vs freeze vs
    time-lock) and include the last meaningful non-polling log lines."""
    ts = time.strftime("%H:%M:%S", time.localtime(APP_CLOSED_AT)) if APP_CLOSED_AT else time.strftime("%H:%M:%S")
    reason = APP_CLOSED_REASON or "unknown signal"

    exit_code: int | None = None
    app_proc = harness.get("app_process") if harness else None
    if app_proc is not None:
        exit_code = app_proc.poll()
        if exit_code is None:
            deadline = time.time() + 2.0
            while time.time() < deadline:
                exit_code = app_proc.poll()
                if exit_code is not None:
                    break
                time.sleep(0.1)

    recent_lines: list[str] = []
    watcher = harness.get("log_watcher") if harness else None
    if watcher is not None:
        try:
            watcher._read_new_bytes()
        except Exception:
            pass
        recent_lines = list(watcher.raw_lines[-45:])
        wide_lines = list(watcher.raw_lines[-600:])
    else:
        wide_lines = []
    recent_text = "\n".join(recent_lines)
    wide_text = "\n".join(wide_lines)

    if "outside the allowed window" in recent_text or ("TimeLock" in recent_text and "locking" in recent_text):
        cause = "CAUSE: TIME-LOCK CLOSED THE APP"
    elif "[DesktopApp] Tray: window closing" in wide_text:
        # desktop_app.py:964 - the window's close button (or tray Quit) was used: a person did it
        ec_note = f" (exit code {exit_code})" if exit_code is not None else ""
        cause = f"CAUSE: USER CLOSED THE APP WINDOW{ec_note} [log: '[DesktopApp] Tray: window closing' = the window close button / tray Quit]"
    elif "Exit failsafe fired" in recent_text:
        cause = "CAUSE: APP EXIT FAILSAFE (the app itself shut down; no 'window closing' line = not the window close button)"
    elif "Terminate-ALL requested (app close or time-lock)" in recent_text:
        cause = "CAUSE: APP EXIT, SOURCE UNCLEAR (terminate-all ran but no 'window closing' / time-lock line: failsafe, crash or harness kill)"
    elif (exit_code is not None and exit_code != 0) or "Traceback (most recent call last)" in recent_text:
        err_line = ""
        for ln in reversed(recent_lines):
            if any(tok in ln for tok in ("Traceback (most recent call last)", "Error:", "Exception:", "ERROR:", "CRITICAL:")):
                err_line = ln.strip()[-180:]
                break
        cause = f"CAUSE: APP CRASHED (exit code {exit_code})" + (f" [{err_line}]" if err_line else "")
    elif "stopped writing to dashboard.log for 20 s" in reason and exit_code is None:
        cause = "CAUSE: APP FROZE (no log output for 20 s while process was still alive)"
    elif "CDP debug port closed" in reason:
        cause = f"CAUSE: USER CLOSED THE APP WINDOW (WebView2 window closed; exit code {exit_code})"
    else:
        cause = f"CAUSE: APP EXITED UNEXPECTEDLY (exit code {exit_code})"

    _ignore_tokens = (
        "uvicorn.access",
        "GET /api/pod/status",
        "GET /api/training",
        "GET /api/account",
        "Pod scan:",
        "Fetched pod log",
        "TimeLock",
    )
    meaningful = [
        ln.strip()[-180:]
        for ln in recent_lines
        if ln.strip() and not any(tok in ln for tok in _ignore_tokens)
    ]
    last_events = meaningful[-5:]
    before = _what_was_wrong_before(wide_lines)
    print(f"[harness] App close diagnosis: {cause}", flush=True)
    print(f"[harness] What the run was doing before the close: {before}", flush=True)
    prefix = "THE USER CLOSED THE APP WINDOW - " if "USER CLOSED THE APP WINDOW" in cause else "APP CLOSED - "
    return (
        f"{prefix}{cause} (detected at {ts}, {context}; signal: {reason}). "
        f"Last events before close: {last_events}. WHAT THE RUN WAS DOING BEFORE THE CLOSE (a user close is a problem report - treat as a finding): {before}"
    )

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
RESULTS_DIR = Path(__file__).resolve().parent / "results"
APP_HOST = "127.0.0.1"
APP_PORT = int(os.getenv("APP_PORT", "8777"))
APP_URL = f"http://{APP_HOST}:{APP_PORT}/"
EXE_PATH = REPO_ROOT / "dist" / "ComfyRunPodDashboard.exe"
SOURCE_PYTHON = REPO_ROOT / "venv" / "Scripts" / "python.exe"
CDP_PORT = int(os.getenv("CRD_TEST_CDP_PORT", "9334"))

# STRICT TIMEOUTS (user mandate 2026-09-25 — "make sure the harness can never
# freeze or stall"): every phase of every case is bounded by a hard wall-clock
# cap so a stuck check can NEVER hang the run indefinitely — even when the app
# is alive and still logging (so the app-close watcher never fires). All three
# are env-overridable so a longer passive wait can be granted deliberately.
SETUP_TIMEOUT_S = float(os.getenv("CRD_TEST_SETUP_TIMEOUT_S", "150"))   # per-case setup()
CHECK_TIMEOUT_S = float(os.getenv("CRD_TEST_CHECK_TIMEOUT_S", "360"))   # per individual check
CASE_TIMEOUT_S = float(os.getenv("CRD_TEST_CASE_TIMEOUT_S", "900"))     # per whole case (all checks)

# The app's log line format (see desktop_app.py logging config):
#   2026-09-20 11:42:56,495 CST [PodManager] WARNING: [PodManager] message
LOG_LINE_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3} \w{3}) \[([^\]]+)\] (INFO|WARNING|ERROR|DEBUG): (.*)$"
)


# ------------------------------------------------------------------ Log watcher

class LogWatcher:
    """Tail the app's dashboard.log and expose waitFor-style helpers.

    The app appends to dashboard.log (dist/dashboard.log for the exe,
    dashboard.log in the project root for source mode). We poll the file for
    new bytes every 250 ms — Windows file locks are handled with try/except so
    a locked file never crashes the harness.
    """

    def __init__(self, file_path: Path, label: str, start_offset: int = 0):
        self.file_path = Path(file_path)
        self.label = label
        self.events: list[dict] = []
        self.raw_lines: list[str] = []
        self._buffer = ""
        self._offset = start_offset
        self._stopped = False
        # Read any existing content past the offset once (covers the case where
        # the app booted before the harness started tailing).
        self._read_new_bytes()
        self._poll_timer = None

    # -- internal ------------------------------------------------------------
    def _read_new_bytes(self) -> None:
        try:
            size = self.file_path.stat().st_size
        except OSError:
            return  # file does not exist yet — the poller will pick it up
        if size < self._offset:
            # the app rotated dashboard.log (midnight rollover, seen 2026-12-20 00:00): read the new file from the start
            self._offset = 0
            self._buffer = ""
        if size <= self._offset:
            return
        try:
            with open(self.file_path, "r", encoding="utf-8", errors="replace") as fh:
                fh.seek(self._offset)
                chunk = fh.read()
                self._offset = fh.tell()
        except OSError:
            return  # temporarily locked — try again next tick
        if chunk:
            self._ingest(chunk)

    def _ingest(self, chunk: str) -> None:
        self._buffer += chunk
        lines = self._buffer.split("\r\n") if "\r\n" in self._buffer else self._buffer.split("\n")
        self._buffer = lines.pop()
        for line in lines:
            line = line.rstrip("\r")
            if not line:
                continue
            self.raw_lines.append(line)
            live.on_log_line(line)
            m = LOG_LINE_RE.match(line)
            if m:
                self.events.append({
                    "time": m.group(1),
                    "logger": m.group(2),
                    "level": m.group(3),
                    "message": m.group(4),
                    "raw": line,
                })

    def start_polling(self) -> None:
        """Begin the background poll loop (call after the app is spawned)."""
        import threading
        self._stopped = False

        def _poll():
            while not self._stopped:
                self._read_new_bytes()
                time.sleep(0.25)

        self._poll_timer = threading.Thread(target=_poll, daemon=True)
        self._poll_timer.start()

    def stop(self) -> None:
        self._stopped = True

    # -- public API ----------------------------------------------------------
    def wait_for(self, substring: str, timeout_ms: int = 30000) -> dict:
        with live.timed(f"wait_for {substring[:70]!r}", kind="wait"):
            return self._wait_for_raw(substring, timeout_ms)

    def wait_for_any(self, substrings: list[str], timeout_ms: int = 30000) -> tuple[str, dict]:
        with live.timed(f"wait_for_any {[x[:40] for x in substrings][:3]!r}", kind="wait"):
            return self._wait_for_any_raw(substrings, timeout_ms)

    def _wait_for_raw(self, substring: str, timeout_ms: int = 30000) -> dict:
        """Resolve when a log line containing `substring` appears, or raise on timeout.

        APP-CLOSE ABORT (fix 2026-09-22, user mandate "FIX IT PERMANENTLY"):
        every poll checks APP_CLOSED_EVENT — the daemon thread watcher sets it
        the moment the app window/CDP port is gone, even while THIS blocking
        loop is starving the asyncio event loop. Raises immediately.
        """
        deadline = time.time() + timeout_ms / 1000.0
        _next_tick = 0.0
        while time.time() < deadline:
            if APP_CLOSED_EVENT.is_set():
                raise TimeoutError("The app was closed during this wait — aborting immediately.")
            if time.time() >= _next_tick:   # control.json (pause/skip/...) inside long waits; a pause extends the deadline
                _next_tick = time.time() + 5.0
                deadline += live.tick()
            for e in self.events:
                if substring in e["message"]:
                    return e
            time.sleep(0.25)
        raise TimeoutError(
            f"wait_for: no log line contained {substring!r} within {timeout_ms} ms.\n"
            f"Last 20 log lines from {self.label}:\n" + "\n".join(self.dump_last(20))
        )

    def _wait_for_any_raw(self, substrings: list[str], timeout_ms: int = 30000) -> tuple[str, dict]:
        """Resolve when ANY of the substrings appears. Returns (matched, event).
        Also aborts the moment APP_CLOSED_EVENT is set (see wait_for)."""
        deadline = time.time() + timeout_ms / 1000.0
        _next_tick = 0.0
        while time.time() < deadline:
            if APP_CLOSED_EVENT.is_set():
                raise TimeoutError("The app was closed during this wait — aborting immediately.")
            if time.time() >= _next_tick:   # control.json (pause/skip/...) inside long waits; a pause extends the deadline
                _next_tick = time.time() + 5.0
                deadline += live.tick()
            for e in self.events:
                for s in substrings:
                    if s in e["message"]:
                        return s, e
            time.sleep(0.25)
        raise TimeoutError(
            f"wait_for_any: none of {substrings!r} appeared within {timeout_ms} ms.\n"
            f"Last 20 log lines from {self.label}:\n" + "\n".join(self.dump_last(20))
        )

    def all_since(self, timestamp: str | None = None) -> list[dict]:
        if not timestamp:
            return list(self.events)
        return [e for e in self.events if e["time"] >= timestamp]

    def dump_last(self, n: int) -> list[str]:
        return self.raw_lines[-n:]

    def save_to(self, directory: Path) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        out = directory / f"{self.label}.log"
        out.write_text("\n".join(self.raw_lines) + "\n", encoding="utf-8")
        return out


# ------------------------------------------------------------------ App spawn

def port_in_use(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1.0)
        try:
            s.connect((host, port))
            return True
        except OSError:
            return False


def http_get(path: str, timeout: float = 10.0) -> dict | None:
    try:
        with urllib.request.urlopen(urllib.request.Request(f"http://{APP_HOST}:{APP_PORT}{path}", headers={"X-CRD-Actor": "harness"}), timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception:
        return None


def http_post(path: str, payload: dict | None = None, timeout: float = 30.0) -> dict | None:
    data = json.dumps(payload or {}).encode("utf-8")
    req = urllib.request.Request(
        f"http://{APP_HOST}:{APP_PORT}{path}", data=data,
        headers={"Content-Type": "application/json", "X-CRD-Actor": "harness"}, method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode("utf-8", "replace"))
        except Exception:
            return {"error": f"HTTP {e.code}"}
    except Exception as e:
        return {"error": str(e)}


def locate_app() -> dict:
    """Prefer the packaged exe (what the user runs); fall back to source mode."""
    if EXE_PATH.is_file():
        return {"mode": "built", "cmd": [str(EXE_PATH)], "cwd": REPO_ROOT}
    if SOURCE_PYTHON.is_file():
        return {"mode": "source", "cmd": [str(SOURCE_PYTHON), "desktop_app.py"], "cwd": REPO_ROOT}
    raise FileNotFoundError(
        f"Could not find the app: no {EXE_PATH} and no {SOURCE_PYTHON}. "
        "Build the exe (scripts\\build_exe.bat) or create the venv first."
    )


def log_file_for(mode: str) -> Path:
    """The dashboard.log path the app writes to in each mode."""
    if mode == "built":
        return REPO_ROOT / "dist" / "dashboard.log"
    return REPO_ROOT / "dashboard.log"


@live.timed("spawn_app (app restart)", kind="step", milestone="app_started")
def spawn_app(env: dict | None = None) -> dict:
    """Launch the real app and wait for the backend + frontend to be ready.

    Returns { child, log_watcher, mode, cdp_port }.
    Raises a clear error if the app is already running (port in use) or if the
    backend does not come up in time.
    """
    if port_in_use(APP_HOST, APP_PORT):
        # The dashboard is already running. The harness needs its OWN instance
        # (with the WebView2 CDP hook), so kill the running app and wait for
        # the port to free up. A forced kill (/F) does NOT run the app's own exit
        # failsafe, so shutdown_app() asks the app to terminate every pod first
        # (and the pod guard process sweeps the account after the kill as well).
        print(f"[harness] Port {APP_PORT} is in use — killing the running dashboard instance "
              f"({EXE_PATH.name}) so the harness can spawn a clean test instance...", flush=True)
        shutdown_app(None)
        freed = time.time() + 30.0
        while time.time() < freed:
            if not port_in_use(APP_HOST, APP_PORT):
                break
            time.sleep(0.5)
        else:
            raise RuntimeError(
                f"Port {APP_PORT} is still in use after killing the dashboard. "
                "Close whatever is holding the port and re-run the harness."
            )
        print("[harness] Port freed — proceeding with a clean app instance.", flush=True)
    loc = locate_app()
    mode = loc["mode"]
    log_path = log_file_for(mode)
    start_offset = log_path.stat().st_size if log_path.exists() else 0

    # Enable CDP on the app's own WebView2 window so Playwright can attach to
    # the ACTUAL app window (the same technique the MST harness uses for
    # Electron). The env var is read by the WebView2 runtime itself.
    run_env = {**os.environ, **(env or {})}
    run_env["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = (
        f"--remote-debugging-port={CDP_PORT} --remote-allow-origins=*"
    )

    child = subprocess.Popen(
        loc["cmd"], cwd=str(loc["cwd"]), env=run_env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )

    watcher = LogWatcher(log_path, "dashboard.log", start_offset=start_offset)
    watcher.start_polling()

    # Wait for the backend to accept connections (the exe boots uvicorn first).
    backend_deadline = time.time() + 60.0
    while time.time() < backend_deadline:
        if http_get("/api/pod/status", timeout=3.0) is not None:
            break
        if child.poll() is not None:
            raise RuntimeError(
                f"The app process exited during boot (code {child.returncode}). "
                f"Last 20 log lines:\n" + "\n".join(watcher.dump_last(20))
            )
        time.sleep(0.5)
    else:
        raise RuntimeError(
            "The backend did not come up within 60 s. Last 20 log lines:\n"
            + "\n".join(watcher.dump_last(20))
        )

    # Wait for the frontend window to load and connect its live stream (~8 s),
    # instead of waiting ~40 s for "Dashboard ready." (which sits behind the
    # cold-start gallery metadata scan of all saved outputs).
    try:
        watcher.wait_for("Connected to live progress stream.", timeout_ms=20000)
    except TimeoutError:
        # Not fatal — the UI may still be usable; the driver will confirm.
        pass

    global APP_SPAWNED
    APP_SPAWNED = True
    return {"child": child, "log_watcher": watcher, "mode": mode, "cdp_port": CDP_PORT}


APP_SPAWNED = False  # True while the harness has an app instance running (used by the run.py exit guard)


def terminate_all_before_kill() -> None:
    """If the app is reachable, ask it to terminate every pod on the account and print the result."""
    try:
        if not port_in_use(APP_HOST, APP_PORT):
            print("[harness] Pod guard: the app is not reachable, so no terminate-all was sent (its own pod guard process sweeps the account).", flush=True)
            return
        res = http_post("/api/pods/terminate-all", timeout=30)
        print(f"[harness] Pod guard: terminate-all before killing the app returned: {str(res)[:300]}", flush=True)
    except Exception as exc:
        print(f"[harness] Pod guard: terminate-all before killing the app FAILED ({exc}).", flush=True)


@live.timed("shutdown_app", kind="step", milestone="app_stopped")
def shutdown_app(child: subprocess.Popen | None, image_name: str = "ComfyRunPodDashboard.exe") -> None:
    """Terminate every pod through the app, THEN kill the app by image name (also the child PID).

    POD-LEAK GUARD (2026-12-23): the kill below is forced (/F), so the app's own exit failsafe never
    runs; a crashed/killed test used to leave a pod billing for hours. So the pods are ended first,
    while the app can still answer."""
    global APP_SPAWNED
    APP_SPAWNED = False
    terminate_all_before_kill()
    if child and child.poll() is None:
        try:
            child.kill()
        except Exception:
            pass
    try:
        subprocess.run(
            ["taskkill", "/F", "/IM", image_name, "/T"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15,
        )
    except Exception:
        pass


# ------------------------------------------------------------------ Cases

def load_cases(only_names: list[str] | None = None) -> list[dict]:
    cases_dir = Path(__file__).resolve().parent / "cases"
    out = []
    for name in sorted(p.name for p in cases_dir.glob("*.py")):
        if name.startswith("_"):
            continue
        stem = name[:-3]
        if only_names and stem not in only_names:
            continue
        import importlib.util
        spec = importlib.util.spec_from_file_location(f"test_case_{stem}", cases_dir / name)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        if not getattr(mod, "name", None) or not isinstance(getattr(mod, "checks", None), list):
            raise RuntimeError(f"Test case {name} is malformed: must export name + checks=[{name, fn}]")
        out.append(mod)
    return out


async def _wait_tasks_pause_aware(tasks: set, timeout_s: float):
    """asyncio.wait(FIRST_COMPLETED) with the strict timeout, but a pause (control.json) does not eat the budget."""
    start, pause0 = time.time(), live.pause_total()
    while True:
        left = timeout_s + (live.pause_total() - pause0) - (time.time() - start)
        if left <= 0:
            return set(), set(tasks)
        done, pending = await asyncio.wait(tasks, timeout=min(1.0, left), return_when=asyncio.FIRST_COMPLETED)
        if done:
            return done, pending


async def _run_check_with_app_watch(harness: dict, check: dict, timeout_s: float = CHECK_TIMEOUT_S) -> dict:
    """Run ONE check, but abort it the moment the app process exits.

    USER MANDATE (2026-09-21, seen live): the user closed the app during a
    harness run and the harness kept waiting out its timeouts for minutes.
    If the app process dies (the user closed the window, or the app crashed),
    assume something went wrong: fail the current check with evidence and
    stop — never keep waiting. The app's own exit failsafe already fired pod
    termination, so aborting here costs nothing.
    """
    if harness.get("no_app"):
        # needs_app = False case: there is no app to watch, so run the check
        # directly with the same strict timeout.
        _t = asyncio.create_task(check["fn"](harness))
        _done, _pend = await _wait_tasks_pause_aware({_t}, timeout_s)
        if not _done:
            _t.cancel()
            return {"ok": False, "evidence": f"STRICT TIMEOUT: '{check['name']}' exceeded the harness cap of {timeout_s:.0f}s - aborted."}
        try:
            return _t.result()
        except Exception as e:
            return {"ok": False, "evidence": str(e)}
    app = harness.get("app_process")
    if app is not None and app.poll() is not None:
        _mark_app_closed("app process exited before the check ran")
        return {"ok": False, "evidence": _app_closed_evidence("before this check ran", harness)}

    # THREAD-BASED WATCHER (fix 2026-09-22, user mandate "FIX IT PERMANENTLY"):
    # the ASYNC watcher failed live (16:37 run): a case's blocking
    # LogWatcher.wait_for() starved the asyncio loop, so the async watcher
    # never ran until the blocking wait timed out — the abort landed ~2 min
    # after the user closed the window. A plain daemon THREAD is immune to
    # event-loop starvation: it sets APP_CLOSED_EVENT within ~1.5 s, and every
    # blocking wait + async sleep point checks that event and raises.
    # Signals (unchanged, both verified live): (1) FAST — the WebView2 CDP
    # debug port closes within ~1 s of the window closing (2 consecutive
    # failed TCP connects); (2) FALLBACK — no new log lines for 20 s.
    def _watch_app_exit_thread() -> None:
        watcher = harness.get("log_watcher")
        driver = harness.get("driver")
        cdp_port = harness.get("cdp_port")
        probe_cdp = bool(driver is not None and getattr(driver, "mode", None) == "webview2" and cdp_port)
        last_count = len(watcher.raw_lines) if watcher is not None else 0
        boot_scan_idx = last_count
        last_change = time.time()
        cdp_failures = 0
        while not APP_CLOSED_EVENT.is_set() and not BOOT_FAILURE_EVENT.is_set():
            try:
                if app is None or app.poll() is not None:
                    _mark_app_closed("the app process exited")
                    APP_CLOSED_EVENT.set()
                    return
                if probe_cdp:
                    try:
                        with socket.create_connection(("127.0.0.1", int(cdp_port)), timeout=1.0):
                            cdp_failures = 0
                    except OSError:
                        cdp_failures += 1
                        if cdp_failures >= 2:
                            _mark_app_closed("the app's WebView2 CDP debug port closed (the window was closed)")
                            APP_CLOSED_EVENT.set()
                            return  # the app's CDP port is gone — the window was closed
                if watcher is not None:
                    cur_lines = watcher.raw_lines
                    cur_count = len(cur_lines)
                    if cur_count > boot_scan_idx:
                        for ln in cur_lines[boot_scan_idx:cur_count]:
                            if harness.get("rerace_deadline") and any(s in ln for s in RERACE_PROGRESS_MARKERS):
                                print(f"[harness] Boot recovery seen at {time.strftime('%H:%M:%S')}: {ln.strip()[:200]}", flush=True)
                                harness["rerace_deadline"] = None
                            if BOOT_FAILURE_MARKER in ln:
                                if os.getenv("CRD_TEST_ALLOW_SLOW_BOOT") == "1":
                                    # USER-APPROVED one-off (2026-12-19) for slow-boot measurement runs: log loudly, do not abort.
                                    print(f"[harness] !!! BOOT FAILURE MARKER at {time.strftime('%H:%M:%S')} but CRD_TEST_ALLOW_SLOW_BOOT=1 -> NOT aborting: {ln.strip()[:300]}", flush=True)
                                    continue
                                if harness.get("allow_boot_rerace"):
                                    print(f"[harness] !!! BOOT FAILURE MARKER at {time.strftime('%H:%M:%S')} (allow_boot_rerace=True -> letting app re-race): {ln.strip()[:300]}", flush=True)
                                    harness.setdefault("boot_failure_lines", []).append(ln.strip())
                                    # 2026-12-24: the app does NOT always give up and re-race (it kept waiting 12 min on a
                                    # pod whose ComfyUI had crashed). Give the recovery RERACE_GRACE_S to show; else abort.
                                    harness["rerace_deadline"] = time.time() + RERACE_GRACE_S
                                    continue
                                _mark_boot_failure(ln)
                                return
                        boot_scan_idx = cur_count
                    if harness.get("rerace_deadline") and time.time() > harness["rerace_deadline"]:
                        harness["rerace_deadline"] = None
                        print(f"ATTENTION: boot failure with NO recovery within {RERACE_GRACE_S} s (no new GPU race, no ComfyUI ready) - "
                              f"stopping the run so it can be fixed and restarted (teardown terminates the pod).", flush=True)
                        _mark_boot_failure((harness.get("boot_failure_lines") or ["boot failure, no recovery"])[-1])
                        return
                    if cur_count != last_count:
                        last_count = cur_count
                        last_change = time.time()
                    elif time.time() - last_change > 20.0 and not (probe_cdp and cdp_failures == 0):
                        # 2026-12-22: with a live CDP probe the debug port decides; a quiet log alone (54 s seen live
                        # while the studio check ran) is NOT a closed window - it falsely aborted a paid run.
                        _mark_app_closed("the app stopped writing to dashboard.log for 20 s (the window was closed)")
                        APP_CLOSED_EVENT.set()
                        return  # the app stopped logging — the window was closed
            except Exception:
                _mark_app_closed("watcher error (fail-safe: assume the window was closed)")
                APP_CLOSED_EVENT.set()
                return  # any watcher error — fail safe (assume closed)
            time.sleep(0.5)

    APP_CLOSED_EVENT.clear()
    global APP_CLOSED_AT, APP_CLOSED_REASON
    APP_CLOSED_AT = None
    APP_CLOSED_REASON = ""
    watch_thread = threading.Thread(target=_watch_app_exit_thread, daemon=True)
    watch_thread.start()

    # ASYNC ABORT TASK (runs on the event loop for the async portions of a
    # check): completes as soon as APP_CLOSED_EVENT or BOOT_FAILURE_EVENT is
    # set, cancelling the check coroutine.
    async def _watch_event() -> None:
        while not APP_CLOSED_EVENT.is_set() and not BOOT_FAILURE_EVENT.is_set():
            await asyncio.sleep(0.2)

    check_task = asyncio.create_task(check["fn"](harness))
    watch_task = asyncio.create_task(_watch_event())
    # STRICT TIMEOUT (user mandate 2026-09-25): bound the wait so a check whose
    # own code stalls (with the app alive and logging, so the app-close watcher
    # never fires) can NEVER hang the run. The cap is min(CHECK cap, remaining
    # per-case budget — see run_case). On timeout the check is cancelled and
    # failed with a clear STRICT TIMEOUT message.
    done, pending = await _wait_tasks_pause_aware({check_task, watch_task}, timeout_s)
    if not done:
        # Neither the check nor the abort-watcher completed — the check stalled.
        for t in (check_task, watch_task):
            t.cancel()
        try:
            await asyncio.wait({check_task, watch_task}, timeout=5.0)
        except Exception:
            pass
        watch_thread.join(timeout=2.0)
        print(f"[harness] STRICT TIMEOUT: check '{check['name']}' exceeded {timeout_s:.0f}s — aborted.", flush=True)
        return {
            "ok": False,
            "evidence": (
                f"STRICT TIMEOUT: '{check['name']}' exceeded the harness cap of "
                f"{timeout_s:.0f}s — aborted so the test can never freeze or stall "
                f"(user mandate 2026-09-25)."
            ),
        }
    for t in pending:
        t.cancel()
    if watch_task in done:
        # Either the boot-failure threshold fired or the app exited before the
        # check finished — abort with evidence.
        watch_thread.join(timeout=2.0)
        if BOOT_FAILURE_EVENT.is_set():
            return {"ok": False, "evidence": _boot_failure_evidence()}
        return {"ok": False, "evidence": _app_closed_evidence("during this check", harness)}
    try:
        r = await check_task
    except asyncio.CancelledError:
        watch_thread.join(timeout=2.0)
        if BOOT_FAILURE_EVENT.is_set():
            return {"ok": False, "evidence": _boot_failure_evidence()}
        return {"ok": False, "evidence": _app_closed_evidence("during this check", harness)}
    except Exception as e:
        watch_thread.join(timeout=2.0)
        if BOOT_FAILURE_EVENT.is_set():
            return {"ok": False, "evidence": _boot_failure_evidence()}
        if APP_CLOSED_EVENT.is_set():
            return {"ok": False, "evidence": _app_closed_evidence("during this check", harness)}
        return {"ok": False, "evidence": str(e)}
    watch_thread.join(timeout=2.0)
    return r


async def run_case(case_mod, harness: dict) -> dict:
    """Run one case with live events around it (case_start / case_end with duration + status)."""
    _cn = getattr(case_mod, "name", "?")
    live.emit("case_start", name=_cn)
    _t0 = time.perf_counter()
    _ep = time.time()
    r = None
    try:
        with live.timed(f"case {_cn}", kind="case"):
            r = await _run_case_core(case_mod, harness)
        return r
    finally:
        live.emit("case_end", name=_cn, dur=round(time.perf_counter() - _t0, 3), start_epoch=round(_ep, 3),
                  status=(r or {}).get("status", "ABORTED"))
        if r and r.get("status") not in ("PASS",):
            bad = [x for x in r["results"] if not x["ok"]]
            live.attention("fail", f"case {_cn} finished {r['status']}: {len(bad)} failing check(s)",
                           "; ".join(f"{x['name']}: {(x['evidence'] or '')[:160]}" for x in bad[:3]))


async def _run_case_core(case_mod, harness: dict) -> dict:
    results = []
    setup_failed = None
    # STRICT PER-CASE CAP (user mandate 2026-09-25): the whole case (setup + all
    # checks) can never drift past CASE_TIMEOUT_S. Each check is additionally
    # bounded by min(CHECK_TIMEOUT_S, remaining case budget).
    # A case may set its OWN longer caps (case_timeout_s / check_timeout_s) so a paid long run needs no manual env vars.
    CASE_TIMEOUT_S = float(getattr(case_mod, "case_timeout_s", 0) or 0) or globals()["CASE_TIMEOUT_S"]
    _check_cap_s = float(getattr(case_mod, "check_timeout_s", 0) or 0) or CHECK_TIMEOUT_S
    case_deadline = time.time() + CASE_TIMEOUT_S
    harness["allow_boot_rerace"] = bool(getattr(case_mod, "allow_boot_rerace", False))
    harness["rerace_deadline"] = None
    harness["boot_failure_lines"] = []
    try:
        if callable(getattr(case_mod, "setup", None)):
            # STRICT TIMEOUT (user mandate 2026-09-25): bound setup() too, so a
            # stuck driver.connect() can never hang the run.
            try:
                with live.timed(f"setup {getattr(case_mod, 'name', '?')}", kind="step"):
                    await asyncio.wait_for(case_mod.setup(harness), timeout=SETUP_TIMEOUT_S)
            except asyncio.TimeoutError:
                setup_failed = True
                results.append({
                    "name": "setup", "ok": False,
                    "evidence": f"STRICT TIMEOUT: setup exceeded {SETUP_TIMEOUT_S:.0f}s — aborted (user mandate 2026-09-25).",
                })
            except Exception as e:
                setup_failed = e
                results.append({"name": "setup", "ok": False, "evidence": str(e)})
        if not setup_failed:
            # "case:part" narrows only that case (case name prefix, e.g. "batch1218_b:touch"); a bare
            # "part" narrows every case. A case with no matching entry runs all of its checks.
            _cname = (getattr(case_mod, "name", "") or getattr(case_mod, "__name__", "")).lower()
            _want = []
            for _x in os.environ.get("CRD_TEST_CHECKS", "").split("|"):
                _x = _x.strip().lower()
                if not _x:
                    continue
                if ":" in _x:
                    _cn, _part = _x.split(":", 1)
                    if _cname.startswith(_cn.strip()) or _cn.strip() in _cname:
                        _want.append(_part.strip())
                else:
                    _want.append(_x)
            _checks = [c for c in case_mod.checks if not _want or any(w in c["name"].lower() for w in _want)]
            if _want:
                print(f"[harness] --checks filter: running {len(_checks)} of {len(case_mod.checks)} check(s) in {getattr(case_mod, 'name', '?')}: "
                      f"{[c['name'] for c in _checks]}", flush=True)
            _names = [c["name"] for c in _checks]
            _pause0 = live.pause_total()
            _stop_all = False   # app closed / boot failure / 5-minute cap: stop without further control handling

            def _fresh(nm: str):
                # after a control.json "reload" the case module holds NEW check functions: always look them up by name
                return next((c for c in case_mod.checks if c["name"] == nm), None) or next(c for c in _checks if c["name"] == nm)

            async def _exec_check(check: dict) -> dict:
                remaining = case_deadline + (live.pause_total() - _pause0) - time.time()
                if remaining <= 0:
                    return {"name": check["name"], "ok": False, "_r": {},
                            "evidence": f"STRICT TIMEOUT: the case exceeded its {CASE_TIMEOUT_S:.0f}s cap — remaining check(s) skipped (user mandate 2026-09-25).",
                            "inconclusive": False, "_cap": True}
                live.emit("check_start", case=getattr(case_mod, "name", "?"), name=check["name"])
                _ct0, _cep = time.perf_counter(), time.time()
                with live.timed(check["name"], kind="check", expected_s=check.get("expected_s")):
                    r = await _run_check_with_app_watch(harness, check, timeout_s=min(_check_cap_s, remaining))
                res = {
                    "name": check["name"],
                    "ok": bool(r and r.get("ok")),
                    "evidence": (r and r.get("evidence")) or "",
                    "inconclusive": bool(r and r.get("inconclusive")),
                    "_r": r or {},
                }
                live.emit("check_end", case=getattr(case_mod, "name", "?"), name=check["name"], ok=res["ok"],
                          dur=round(time.perf_counter() - _ct0, 3), start_epoch=round(_cep, 3),
                          inconclusive=res["inconclusive"], evidence=res["evidence"][:300])
                if not res["ok"]:
                    live.attention("fail", f"check failed: {check['name']} (case {getattr(case_mod, 'name', '?')})", res["evidence"][:500])
                return res

            def _is_stop(res: dict) -> bool:
                r = res.get("_r") or {}
                _ev = (r.get("evidence") or "").lower()
                # app-close / boot-failure / 5-minute-cap stops (rules below are unchanged from before the live-control work)
                if (
                    "app closed -" in _ev
                    or "the user closed the app window" in _ev
                    or "has been closed" in _ev
                ):
                    return True
                if BOOT_FAILURE_EVENT.is_set():
                    return True
                if (not r.get("ok")) and "5-MINUTE CAP" in _ev.upper():
                    print(f"[harness] 5-MINUTE CAP EXCEEDED — ending the test as a failure (user mandate 2026-09-24).", flush=True)
                    return True
                return False

            def _clean(res: dict) -> dict:
                return {k: v for k, v in res.items() if k not in ("_r", "_cap")}

            async def _do_retries() -> None:
                for pat in live.pending_retries():
                    hits = [n for n in _names if pat in n.lower()]
                    if not hits:
                        continue            # belongs to a later case - stays queued
                    live.consume_retry(pat)
                    for nm in hits:
                        live.emit("control_ack", cmd="retry_check", arg=nm, result="re-running now")
                        res = await _exec_check(_fresh(nm))
                        for k, old in enumerate(results):
                            if old["name"] == nm:
                                results[k] = _clean(res)
                                break
                        else:
                            results.append(_clean(res))
                        if _is_stop(res):
                            return

            idx = 0
            while idx < len(_names):
                live.tick(boundary=True)                     # reads control.json; blocks while paused
                if live.take_reload():
                    print(f"[harness] RELOAD requested: {live.reload_modules(case_mod)}", flush=True)
                if live.abort_requested():
                    print("[harness] abort_after_current requested via control.json - stopping before the next check; teardown follows.", flush=True)
                    live.emit("control_ack", cmd="abort_after_current", result="stopping before the next check; teardown runs")
                    _stop_all = True
                    break
                await _do_retries()
                nm = _names[idx]
                check = _fresh(nm)
                pat = live.take_skip(nm)
                if pat:
                    live.emit("control_ack", cmd="skip_check", arg=nm, result=f"skipped (matched {pat!r})")
                    live.emit("check_end", case=getattr(case_mod, "name", "?"), name=nm, ok=True, dur=0.0, skipped=True,
                              evidence="SKIPPED via control.json")
                    results.append({"name": nm, "ok": True, "evidence": "SKIPPED via control.json", "inconclusive": False, "skipped": True})
                    idx += 1
                    continue
                res = await _exec_check(check)
                results.append(_clean(res))
                if res.get("_cap"):
                    break
                idx += 1
                # USER MANDATE (2026-09-21, widened 2026-09-22; precision fix 2026-09-26): app closed / boot-failure
                # threshold / 5-minute cap -> stop running further checks and go straight to teardown.
                if _is_stop(res):
                    _stop_all = True
                    break
            if not _stop_all and not live.abort_requested():
                live.tick(boundary=True)
                await _do_retries()
    finally:
        harness["allow_boot_rerace"] = False
        # Teardown ALWAYS runs (moved out of the setup-only guard, user mandate
        # 2026-09-25) so a setup-timeout case still fires pod termination — the
        # $0.00 idle guarantee.
        if callable(getattr(case_mod, "teardown", None)):
            _t0 = time.time()
            print(f"[harness] Teardown starting at {time.strftime('%H:%M:%S')} (45 s cap)...", flush=True)
            try:
                # BOUNDED TEARDOWN (2026-09-22): after an app-close abort the
                # backend may be dying — an unbounded teardown (HTTP POST +
                # Playwright close) once added ~26 s to the abort. Cap it.
                with live.timed(f"teardown {getattr(case_mod, 'name', '?')}", kind="step"):
                    await asyncio.wait_for(case_mod.teardown(harness), timeout=45.0)
            except Exception as e:
                results.append({"name": "teardown", "ok": False, "evidence": str(e)})
            print(f"[harness] Teardown finished at {time.strftime('%H:%M:%S')} (took {time.time() - _t0:.0f} s).", flush=True)
    all_ok = all(r["ok"] for r in results)
    # INCONCLUSIVE: every failing result was flagged inconclusive by its check (for
    # example RunPod was too slow to boot) - neither a pass nor an app fault.
    bad = [r for r in results if not r["ok"]]
    inconclusive = bool(bad) and all(r.get("inconclusive") for r in bad)
    status = "PASS" if all_ok else ("INCONCLUSIVE" if inconclusive else "FAIL")
    return {"name": case_mod.name, "ok": all_ok, "status": status, "results": results}


def run_case_with_retry(case_mod, harness: dict) -> dict:
    """run_case, and re-run the whole case ONCE when it came back INCONCLUSIVE and the
    case opts in with `retry_once_on_inconclusive = True`."""
    import asyncio
    r = asyncio.run(run_case(case_mod, harness))
    if BOOT_FAILURE_EVENT.is_set():
        return r
    if r["status"] == "INCONCLUSIVE" and getattr(case_mod, "retry_once_on_inconclusive", False):
        print(f"[harness] {case_mod.name} was INCONCLUSIVE (RunPod slow) - retrying the case ONCE.", flush=True)
        first = r
        r = asyncio.run(run_case(case_mod, harness))
        r["first_attempt"] = {"status": first["status"], "results": first["results"]}
        r["results"] = [dict(x, name="[retry] " + x["name"]) for x in r["results"]]
        if r["status"] != "PASS":
            r["results"] = [dict(x, name="[1st attempt] " + x["name"]) for x in first["results"] if not x["ok"]] + r["results"]
    return r


# ------------------------------------------------------------------ Report

# The Windows console (cp1252) cannot print Unicode symbols like → or ✓, so the
# report is sanitized to ASCII-safe text (the .json keeps the raw evidence).
_ASCII_MAP = {
    "→": "->", "✓": "OK", "✗": "FAIL", "⏳": "[wait]", "⚠": "[!]",
    "✕": "X", "⏭": "[skip]", "—": "-", "–": "-", "’": "'", "‘": "'",
    "“": '"', "”": '"', "…": "...", "·": "-", "│": "|", "▌": "#",
}


def _ascii_safe(text: str) -> str:
    for k, v in _ASCII_MAP.items():
        text = text.replace(k, v)
    return text.encode("ascii", "replace").decode("ascii")


_RUN_STAMP = time.strftime("%Y%m%d-%H%M%S")  # fixed once per harness process = one history file per run


def write_report(all_results: list[dict]) -> str:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    lines = [f"Comfy RunPod Dashboard Test Harness - {time.strftime('%Y-%m-%d %H:%M:%S %Z')}"]
    lines.append("=" * 72)
    if not all_results:
        lines.append("No test cases ran.")
    for r in all_results:
        passed = sum(1 for c in r["results"] if c["ok"])
        total = len(r["results"])
        lines.append(f"{r['status']}  {r['name']}.py -> {passed}/{total} checks passed")
        for c in r["results"]:
            mark = "OK " if c["ok"] else ("INCONCLUSIVE" if c.get("inconclusive") else "FAIL")
            suffix = f" - {c['evidence']}" if c["evidence"] else ""
            lines.append(f"   {mark}  {c['name']}{suffix}")
    total_cases = len(all_results)
    passed_cases = sum(1 for r in all_results if r["ok"])
    inconclusive_cases = sum(1 for r in all_results if r.get("status") == "INCONCLUSIVE")
    failed_cases = sum(1 for r in all_results if not r["ok"]) - inconclusive_cases
    lines.append("")
    lines.append(f"Overall: {passed_cases}/{total_cases} passed, {failed_cases} failed, {inconclusive_cases} inconclusive. Exit code {0 if all(r['ok'] for r in all_results) else 1}.")
    txt = _ascii_safe("\n".join(lines) + "\n")
    (RESULTS_DIR / "last-run.txt").write_text(txt, encoding="utf-8")
    js = json.dumps({"cases": all_results, "generated": time.strftime("%Y-%m-%d %H:%M:%S %Z")}, indent=2, default=str)
    (RESULTS_DIR / "last-run.json").write_text(js, encoding="utf-8")
    # HISTORY (2026-12-18): last-run.* is overwritten by every run, so earlier groups of a session were lost.
    # Keep one timestamped copy per run too (updated after each case of THAT run, never overwritten by a later run).
    try:
        hist = RESULTS_DIR / "history"
        hist.mkdir(parents=True, exist_ok=True)
        (hist / f"run-{_RUN_STAMP}.txt").write_text(txt, encoding="utf-8")
        (hist / f"run-{_RUN_STAMP}.json").write_text(js, encoding="utf-8")
    except Exception as exc:
        print(f"[harness] could not write the run history copy: {exc}", flush=True)
    return txt


# ------------------------------------------------------------------ Main

def main() -> int:
    """Entry point: live events/control/timing around the real run (_main_impl)."""
    live.init("offline" if "--offline-only" in sys.argv[1:] else "main")
    live.ABORT_PROBE = lambda: APP_CLOSED_EVENT.is_set() or BOOT_FAILURE_EVENT.is_set()
    rc = 1
    try:
        rc = _main_impl()
        return rc
    except BaseException as exc:  # noqa: BLE001
        live.attention("fail", f"the harness itself crashed: {type(exc).__name__}", str(exc)[:500])
        raise
    finally:
        live.finish(rc)


def _main_impl() -> int:
    import asyncio

    # The Windows console (cp1252) cannot print some Unicode — never crash on a
    # log line; replace unencodable characters instead.
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    args = sys.argv[1:]
    # --offline-only / --result-file are used by the parent harness to run the
    # needs_app=False cases in a SEPARATE process at the same time as the app cases.
    offline_only = "--offline-only" in args
    if offline_only:
        args.remove("--offline-only")
    result_file = None
    if "--result-file" in args:
        _i = args.index("--result-file")
        result_file = args[_i + 1] if _i + 1 < len(args) else None
        del args[_i:_i + 2]
    # --checks "part one|part two" (2026-12-18): run ONLY the checks whose name contains one of these
    # parts (case-insensitive), so a rerun tests just what is still unverified. Setup/teardown still run.
    if "--checks" in args:
        _i = args.index("--checks")
        os.environ["CRD_TEST_CHECKS"] = args[_i + 1] if _i + 1 < len(args) else ""
        del args[_i:_i + 2]
    only_names = args or None
    cases = load_cases(only_names)
    if not cases:
        sys.stderr.write(f"No test cases found{(' matching: ' + ', '.join(only_names)) if only_names else ''}.\n")
        return 1

    # needs_app = False cases (pure-Python, no app) run with a minimal harness and
    # CONCURRENTLY with the app cases (in a child process when both kinds are selected);
    # the app is spawned only if a selected case needs it.
    offline_cases = [c for c in cases if getattr(c, "needs_app", True) is False]
    app_cases = [c for c in cases if getattr(c, "needs_app", True) is not False]
    all_results = []
    child = None
    child_file = None

    def _read_child_results() -> list[dict]:
        if not child_file:
            return []
        try:
            return json.loads(Path(child_file).read_text(encoding="utf-8"))
        except Exception:
            return []

    def _report() -> str:
        """Write the report with the offline child's results (so far) merged in."""
        return write_report(_read_child_results() + all_results)

    if offline_cases:
        if app_cases and not offline_only:
            import tempfile
            child_file = str(Path(tempfile.gettempdir()) / f"crd_offline_results_{os.getpid()}.json")
            try:
                Path(child_file).unlink()
            except OSError:
                pass
            cmd = [sys.executable, str(Path(__file__).resolve().parent / "run.py"),
                   "--offline-only", "--result-file", child_file] + [c.name for c in offline_cases]
            child = subprocess.Popen(cmd, cwd=str(Path(__file__).resolve().parent))
            print(f"[harness] Offline cases run in a separate process (pid {child.pid}) beside the app cases: "
                  f"{[c.name for c in offline_cases]}", flush=True)
        else:
            offline_harness = {
                "log_watcher": None,
                "app_process": None,
                "no_app": True,
                "mode": "none",
                "cdp_port": None,
                "app_url": APP_URL,
                "http_get": http_get,
                "http_post": http_post,
                "park_pod": lambda: http_post("/api/pod/park", timeout=60),
                "terminate_pod": lambda: http_post("/api/pod/park", timeout=60),
                "terminate_pod_now": lambda: http_post("/api/pod/terminate", timeout=20),
                "results_dir": RESULTS_DIR,
            }
            for c in offline_cases:
                if live.abort_requested():
                    print("[harness] abort_after_current: skipping the remaining offline cases.", flush=True)
                    break
                r = asyncio.run(run_case(c, offline_harness))
                all_results.append(r)
                if offline_only:
                    # child process: write ONLY its own results file (never last-run.*)
                    if result_file:
                        Path(result_file).write_text(json.dumps(all_results, default=str), encoding="utf-8")
                else:
                    write_report(all_results)  # keep the report current after EACH case
    if offline_only:
        return 0 if all(r["ok"] for r in all_results) else 1

    if app_cases:
        spawned = None
        try:
            spawned = spawn_app()
        except Exception as e:
            sys.stderr.write("FATAL: " + str(e) + "\n")
            all_results.append({"name": "harness", "ok": False, "status": "FAIL",
                                "results": [{"name": "spawn_app", "ok": False, "evidence": str(e)}]})
            _report()
            if child is not None:
                child.kill()
            return 1

        harness = {
            "log_watcher": spawned["log_watcher"],
            "app_process": spawned["child"],
            "mode": spawned["mode"],
            "cdp_port": spawned["cdp_port"],
            "app_url": APP_URL,
            "http_get": http_get,
            "http_post": http_post,
            "park_pod": lambda: http_post("/api/pod/park", timeout=60),
            "terminate_pod": lambda: http_post("/api/pod/park", timeout=60),
            "terminate_pod_now": lambda: http_post("/api/pod/terminate", timeout=20),
            "results_dir": RESULTS_DIR,
        }

        BOOT_FAILURE_EVENT.clear()
        global BOOT_FAILURE_LINE
        BOOT_FAILURE_LINE = ""
        try:
            for c in app_cases:
                if live.abort_requested():
                    print("[harness] abort_after_current: skipping the remaining app cases (teardown of the finished one already ran).", flush=True)
                    break
                r = run_case_with_retry(c, harness)
                all_results.append(r)
                _report()  # keep the report current after EACH case
                if BOOT_FAILURE_EVENT.is_set():
                    print("[harness] Stopping remaining harness cases immediately after boot-failure threshold abort.", flush=True)
                    break
        finally:
            # Save the run's log lines for evidence, then shut the app down.
            # TIMING (fix 2026-09-23, seen live: ~3 min unaccounted between the
            # app-close abort and the report) - print each shutdown step's cost so
            # a slow path is visible in the run output.
            _s0 = time.time()
            print(f"[harness] Shutdown starting at {time.strftime('%H:%M:%S')}...", flush=True)
            try:
                spawned["log_watcher"].save_to(RESULTS_DIR)
            except Exception:
                pass
            spawned["log_watcher"].stop()
            shutdown_app(spawned["child"])
            print(f"[harness] Shutdown finished at {time.strftime('%H:%M:%S')} (took {time.time() - _s0:.0f} s).", flush=True)

    if child is not None:
        # The app cases are done; give the offline child time to finish, then merge.
        try:
            child.wait(timeout=900)
        except subprocess.TimeoutExpired:
            child.kill()
            all_results.append({"name": "offline-cases-process", "ok": False, "status": "FAIL",
                                "results": [{"name": "offline child", "ok": False,
                                             "evidence": "the separate offline-cases process did not finish within 15 min and was stopped"}]})
        merged = _read_child_results()
        if not merged:
            all_results.append({"name": "offline-cases-process", "ok": False, "status": "FAIL",
                                "results": [{"name": "offline child", "ok": False,
                                             "evidence": f"the offline child wrote no results (exit code {child.returncode})"}]})
        all_results = merged + all_results
        try:
            Path(child_file).unlink()
        except OSError:
            pass
    txt = write_report(all_results)
    sys.stdout.write(txt)
    return 0 if all(r["ok"] for r in all_results) else 1


if __name__ == "__main__":
    sys.exit(main())
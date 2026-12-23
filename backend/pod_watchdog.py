"""Pod watchdog (2026-12-23): a SEPARATE tiny process that ends every RunPod pod if the app dies.

WHY: on 2026-12-23 04:29 VS Code crashed, the app was killed hard, its exit failsafe (which runs
inside the app) never ran, and a test pod billed ~7 h. A failsafe inside the app cannot survive
the app being killed, so this guard lives OUTSIDE it.

HOW IT SURVIVES: the app starts a short-lived "launcher" process; the launcher starts the guard
fully detached (no console, own process group, outside any job object) and exits at once. The
guard's parent is therefore already dead, so `taskkill /T` on the app (which walks the parent ->
child links) cannot reach it, and a VS Code / job-object kill does not take it along either. In
the packaged app the guard runs from a hard-link of the exe named ComfyRunPodGuard.exe, so a
kill by image name (`taskkill /IM ComfyRunPodDashboard.exe`, used by the harness and the build)
does not hit it either.

WHAT IT DOES: waits (no timers) for the app PID to end, then lists every pod on the RunPod
account and terminates each one (parked/stopped ones included - the same rule as the exit
failsafe). It adds NO time limit of its own. It never logs the API key.

This module is import-light on purpose (no backend/FastAPI imports): it runs before the app's
own start-up code.
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from pathlib import Path

# Same addresses as backend/runpod_manager.py (REST_URL / GRAPHQL_URL) - keep in sync.
REST_URL = "https://api.runpod.io/v2"
GRAPHQL_URL = "https://api.runpod.io/graphql"

GUARD_EXE_NAME = "ComfyRunPodGuard.exe"
MARKER_NAME = "session_open.marker"

_DETACHED_PROCESS = 0x00000008
_CREATE_NEW_PROCESS_GROUP = 0x00000200
_CREATE_BREAKAWAY_FROM_JOB = 0x01000000
_CREATE_NO_WINDOW = 0x08000000


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _log(level: str, msg: str) -> None:
    """Append one line to dashboard.log in the app's own format. The file is opened and closed
    for every line so the guard never holds it open (the app rotates it at midnight)."""
    try:
        now = time.time()
        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)) + f",{int((now % 1) * 1000):03d} CST"
        line = f"{stamp} [PodWatchdog] {level}: {msg}\n"
        with open(_base_dir() / "dashboard.log", "a", encoding="utf-8") as fh:
            fh.write(line)
    except Exception:
        pass


# ------------------------------------------------------------------ session marker (startup safety net)

def marker_path() -> Path:
    return _base_dir() / MARKER_NAME


def previous_session_unclean() -> bool:
    """True when a 'session open' marker is left over from a session that never closed cleanly."""
    try:
        return marker_path().exists()
    except Exception:
        return False


def write_marker() -> None:
    try:
        marker_path().write_text(f"pid={os.getpid()} started={time.strftime('%Y-%m-%d %H:%M:%S')}\n", encoding="utf-8")
    except Exception:
        pass


def clear_marker() -> None:
    try:
        marker_path().unlink()
    except FileNotFoundError:
        pass
    except Exception:
        pass


# ------------------------------------------------------------------ launcher (runs inside the app, then in a short-lived process)

def _guard_exe_path() -> list[str]:
    """Command prefix that starts the guard. Frozen: a hard-link named ComfyRunPodGuard.exe (so a
    kill by the app's image name cannot hit it); falls back to the app exe itself."""
    if not getattr(sys, "frozen", False):
        return [sys.executable, str(Path(__file__).resolve().parent.parent / "desktop_app.py")]
    exe = Path(sys.executable).resolve()
    guard = exe.with_name(GUARD_EXE_NAME)
    try:
        if guard.exists():
            if guard.stat().st_size == exe.stat().st_size and int(guard.stat().st_mtime) == int(exe.stat().st_mtime):
                return [str(guard)]
            try:
                guard.unlink()  # stale copy from an older build (fails if a guard is still running)
            except OSError:
                _log("INFO", f"The existing {GUARD_EXE_NAME} is from an older build and is in use - starting the guard from the app exe instead.")
                return [str(exe)]
        try:
            os.link(str(exe), str(guard))
        except OSError:
            import shutil
            shutil.copy2(str(exe), str(guard))  # drive without hard-link support: a plain copy works the same
        return [str(guard)]
    except Exception as exc:
        _log("WARNING", f"Could not make the {GUARD_EXE_NAME} link ({exc}) - starting the guard from the app exe instead.")
        return [str(exe)]


def launch_from_app() -> None:
    """Called by the app at start-up: start the launcher process and return at once."""
    try:
        if getattr(sys, "frozen", False):
            cmd = [sys.executable, "--pod-guard-launch", str(os.getpid())]
        else:
            cmd = [sys.executable, str(Path(__file__).resolve().parent.parent / "desktop_app.py"), "--pod-guard-launch", str(os.getpid())]
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=_CREATE_NO_WINDOW, close_fds=True)
    except Exception as exc:
        _log("ERROR", f"Could not start the guard launcher: {exc} - pods are protected only by the app's own exit failsafe this session.")


def _detached_start(app_pid: int) -> None:
    """Launcher body: start the guard fully detached, then return (the launcher exits)."""
    cmd = _guard_exe_path() + ["--pod-watchdog", str(app_pid)]
    base = _DETACHED_PROCESS | _CREATE_NEW_PROCESS_GROUP
    last_exc = None
    for flags, label in ((base | _CREATE_BREAKAWAY_FROM_JOB, "detached + outside the job object"), (base, "detached (job breakaway not allowed)")):
        try:
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    creationflags=flags, close_fds=True)
            _log("INFO", f"Guard started for app PID {app_pid}: guard PID {proc.pid}, {label}, launched from {Path(cmd[0]).name}.")
            return
        except Exception as exc:
            last_exc = exc
    _log("ERROR", f"Could not start the guard for app PID {app_pid}: {last_exc}")


# ------------------------------------------------------------------ waiting for the app

def _wait_for_pid(pid: int) -> str:
    """Block until the process ends (no timer). Returns a plain-English exit description."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    from ctypes import wintypes
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    SYNCHRONIZE, QUERY_LIMITED = 0x00100000, 0x1000
    handle = k32.OpenProcess(SYNCHRONIZE | QUERY_LIMITED, False, pid)
    if not handle:
        return f"could not be opened (error {ctypes.get_last_error()}) - treating it as already gone"
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k32.WaitForSingleObject(handle, 0xFFFFFFFF)  # INFINITE
    code = wintypes.DWORD(0)
    k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    ok = k32.GetExitCodeProcess(handle, ctypes.byref(code))
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle(handle)
    return f"ended with exit code {code.value}" if ok else "ended (exit code unknown)"


def _take_guard_mutex(app_pid: int) -> bool:
    """Only one guard per app instance."""
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = wintypes.HANDLE
    k32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    handle = k32.CreateMutexW(None, False, f"Local\\ComfyRunPodDashboard_PodGuard_{app_pid}")
    if not handle:
        return True
    return ctypes.get_last_error() != 183  # 183 = already exists


# ------------------------------------------------------------------ RunPod calls

def _api_key() -> str:
    """Read the key fresh from .env beside the exe (the same file the app uses); never logged."""
    try:
        from dotenv import dotenv_values
        v = (dotenv_values(_base_dir() / ".env").get("RUNPOD_API_KEY") or "").strip()
        if v:
            return v
    except Exception:
        pass
    return os.environ.get("RUNPOD_API_KEY", "").strip()


def _list_rest(client, headers: dict) -> list[dict]:
    pods: list[dict] = []
    params: dict = {}
    for _ in range(20):
        r = client.get(f"{REST_URL}/pods", headers=headers, params=params)
        if r.status_code != 200:
            raise RuntimeError(f"REST list answered HTTP {r.status_code}: {r.text[:200]}")
        raw = r.json()
        items = raw.get("pods") if isinstance(raw, dict) else raw
        for p in items or []:
            if isinstance(p, dict):
                pods.append({"id": str(p.get("id") or ""), "name": str(p.get("name") or ""),
                             "status": str(p.get("status") or p.get("desiredStatus") or "?").upper()})
        pag = raw.get("pagination") if isinstance(raw, dict) else None
        if not pag or not pag.get("hasNextPage") or not pag.get("nextCursor"):
            break
        params = {"cursor": pag["nextCursor"]}
    return pods


def _list_graphql(client, headers: dict) -> list[dict]:
    r = client.post(GRAPHQL_URL, headers=headers, json={"query": "{ myself { pods { id name desiredStatus } } }"})
    if r.status_code != 200:
        raise RuntimeError(f"GraphQL list answered HTTP {r.status_code}: {r.text[:200]}")
    data = r.json()
    if data.get("errors"):
        raise RuntimeError(f"GraphQL list errors: {str(data['errors'])[:200]}")
    return [{"id": str(p.get("id") or ""), "name": str(p.get("name") or ""), "status": str(p.get("desiredStatus") or "?").upper()}
            for p in ((data.get("data") or {}).get("myself") or {}).get("pods") or [] if isinstance(p, dict)]


def _delete_rest(client, headers: dict, pod_id: str) -> tuple[bool, str]:
    r = client.delete(f"{REST_URL}/pods/{pod_id}", headers=headers)
    return r.status_code in (200, 202, 204, 404, 410), f"REST DELETE HTTP {r.status_code}"


def _delete_graphql(client, headers: dict, pod_id: str) -> tuple[bool, str]:
    r = client.post(GRAPHQL_URL, headers=headers, json={"query": 'mutation { podTerminate(input: {podId: "%s"}) }' % pod_id})
    if r.status_code != 200:
        return False, f"GraphQL podTerminate HTTP {r.status_code}"
    data = r.json()
    if data.get("errors"):
        return False, f"GraphQL podTerminate errors: {str(data['errors'])[:200]}"
    return True, "GraphQL podTerminate HTTP 200"


def sweep_all_pods(why: str) -> int:
    """List every pod on the account and terminate each one. Returns the number still alive (or -1
    when the account could not be listed at all). Retries only on network failure, no time limit on pods."""
    import httpx
    key = _api_key()
    if not key:
        _log("ERROR", f"{why}: no RUNPOD_API_KEY found in .env - cannot check the account. Check runpod.io/console for running pods.")
        return -1
    headers = {"Authorization": f"Bearer {key}"}
    remaining = -1
    with httpx.Client(timeout=30.0) as client:
        for attempt in (1, 2, 3):
            pods, used = None, None
            for name, lister, deleter in (("REST " + REST_URL, _list_rest, _delete_rest), ("GraphQL " + GRAPHQL_URL, _list_graphql, _delete_graphql)):
                try:
                    pods = lister(client, headers)
                    used = (name, deleter)
                    _log("INFO", f"{why}: listed the account via {name} - {len(pods)} pod(s): {[p['id'] + ' ' + p['status'] for p in pods]}.")
                    break
                except Exception as exc:
                    _log("WARNING", f"{why}: listing via {name} failed ({type(exc).__name__}: {exc}) - trying the other address.")
            if pods is None:
                _log("ERROR", f"{why}: attempt {attempt}/3 could not list pods on either address.")
                if attempt < 3:
                    time.sleep(5)
                continue
            alive = [p for p in pods if p["id"] and p["status"] != "TERMINATED"]
            if not alive:
                _log("INFO", f"{why}: 0 pods on the account - nothing to terminate.")
                return 0
            for p in alive:
                done = False
                order = [used[1], _delete_graphql if used[1] is _delete_rest else _delete_rest]
                for deleter in order:
                    try:
                        ok, detail = deleter(client, headers, p["id"])
                    except Exception as exc:
                        ok, detail = False, f"{type(exc).__name__}: {exc}"
                    _log("INFO" if ok else "WARNING", f"{why}: terminate pod {p['id']} ({p['name']}, was {p['status']}) -> {detail} ({'done' if ok else 'failed'}).")
                    if ok:
                        done = True
                        break
                if not done:
                    _log("ERROR", f"{why}: pod {p['id']} could NOT be terminated - check runpod.io/console.")
            # verify
            try:
                again = _list_rest(client, headers) if used[0].startswith("REST") else _list_graphql(client, headers)
                left = [p for p in again if p["id"] and p["status"] != "TERMINATED"]
                remaining = len(left)
                _log("INFO" if not left else "ERROR", f"{why}: after terminating, {remaining} pod(s) still listed {[p['id'] + ' ' + p['status'] for p in left]}.")
                if not left:
                    return 0
            except Exception as exc:
                _log("WARNING", f"{why}: could not re-check the account after terminating: {exc}")
                return remaining
    return remaining


# ------------------------------------------------------------------ guard body + command-line entry

def run_guard(app_pid: int) -> None:
    if not _take_guard_mutex(app_pid):
        _log("INFO", f"A guard for app PID {app_pid} is already running - this one exits.")
        return
    _log("INFO", f"Guard running (PID {os.getpid()}): waiting for app PID {app_pid} to end. No time limit; it will terminate every RunPod pod once the app is gone.")
    outcome = _wait_for_pid(app_pid)
    _log("INFO", f"app gone: app PID {app_pid} {outcome}. Checking the RunPod account for pods that are still billing...")
    left = sweep_all_pods("Guard sweep")
    if left == 0:
        _log("INFO", "Guard finished: no pods left on the account. Guard exits.")
    else:
        _log("ERROR", f"Guard finished with {left if left >= 0 else 'unknown'} pod(s) possibly still running - check runpod.io/console now. Guard exits.")


def run_cli(argv: list[str]) -> bool:
    """Handle the guard command-line modes. Returns True when argv was a guard mode (caller then exits)."""
    try:
        if "--pod-guard-launch" in argv:
            _detached_start(int(argv[argv.index("--pod-guard-launch") + 1]))
            return True
        if "--pod-watchdog" in argv:
            run_guard(int(argv[argv.index("--pod-watchdog") + 1]))
            return True
    except Exception as exc:
        _log("ERROR", f"Guard mode crashed: {type(exc).__name__}: {exc}")
        return True
    return False

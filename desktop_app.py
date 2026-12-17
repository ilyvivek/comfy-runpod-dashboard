"""Comfy RunPod Dashboard — native Windows application entry point.

Boots the FastAPI backend in a background thread, waits for it to become
reachable, then opens a native pywebview window. When the window is closed,
a best-effort pod termination is fired so billing can never continue while
the app is shut down ($0.00 idle cost guarantee).

IMPORTANT ORDER: file logging is configured BEFORE any backend import, so
every log line (including import-time ones) lands in dashboard.log next to
the executable — even in windowed (no-console) mode.
"""
from __future__ import annotations

import logging
import logging.handlers
import os
import socket
import sys
import threading
import time
from pathlib import Path

import uvicorn
import webview

# ------------------------------------------------------------------ File logging (MUST run before backend imports)

if getattr(sys, "frozen", False):
    LOG_PATH = Path(sys.executable).resolve().parent / "dashboard.log"
else:
    LOG_PATH = Path(__file__).resolve().parent / "dashboard.log"

# WebView2 persistent profile (cookies + localStorage). pywebview DEFAULTS to
# private_mode=True, which DISCARDS localStorage on every app exit — that is
# why the viewer's "Hide strip" preference never survived a restart. Storing
# the profile next to the exe makes localStorage persist across sessions.
if getattr(sys, "frozen", False):
    WEBVIEW_DATA_DIR = Path(sys.executable).resolve().parent / "webview_data"
else:
    WEBVIEW_DATA_DIR = Path(__file__).resolve().parent / "webview_data"

# TIMEZONE-EXPLICIT LOGGING (user mandate 2026-08-31): every log line must
# state its timezone so a pasted log is self-describing. The app runs in the
# user's local time (America/Chicago = CST/CDT); the formatter appends the
# zone abbreviation (e.g. "CST" or "CDT") to every timestamp. This makes it
# unambiguous which wall-clock the 08:53 run refers to.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    # DAILY LOG FILES (2026-12-17): a new dashboard.log starts each midnight; old days are
    # kept as dashboard.log.YYYY-MM-DD (backupCount=0 means never delete).
    handlers=[logging.handlers.TimedRotatingFileHandler(LOG_PATH, when="midnight", backupCount=0, encoding="utf-8"), logging.StreamHandler()],
    force=True,  # override any handlers configured by imported modules
)
# Re-apply the timezone formatter to the root handler(s) basicConfig created.
from backend.logging_utils import apply_tz_formatter, harden_stream_encoding  # noqa: E402
apply_tz_formatter()
# Make logging bulletproof against non-ASCII characters (fix 2026-09-27): a
# log line containing a character the Windows console codec cannot encode used
# to raise UnicodeEncodeError out of logger.info() and crash the request (HTTP
# 500). This reconfigures the console streams to UTF-8 and stops a handler
# failure from ever propagating into application code.
harden_stream_encoding()
# The httpx/httpcore libraries print their own raw lines like
# "HTTP Request: POST https://rest.runpod.io/v1/templates" with a "mozilla"
# User-Agent mention. Those are NOT web pages opening in a browser — they are
# the app talking to RunPod's programming interface. They confused the log
# reader, so they are silenced here; our own code logs every API call clearly
# with a "Calling RunPod API:" prefix instead (see backend/runpod_manager.py).
for _noisy in ("httpx", "httpcore"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)
# UNIFIED LOGGING (user mandate 2026-08-26): uvicorn and its access logger
# must write to the SAME dashboard.log as everything else — no hidden or
# separate log files. We disable uvicorn's own logging config (log_config=None)
# and let its loggers propagate to the root handler we configured above, so
# every process (server, uvicorn, access, app) lands in one file, each line
# tagged with its logger name.
for _uv in ("uvicorn", "uvicorn.error", "uvicorn.access"):
    logging.getLogger(_uv).propagate = True
    logging.getLogger(_uv).setLevel(logging.INFO)
logger = logging.getLogger("DesktopApp")
logger.info("[DesktopApp] ===== Dashboard starting — log file: %s =====", LOG_PATH)
logger.info("[DesktopApp] Logs rotate daily at midnight: today is dashboard.log, finished days are kept as dashboard.log.YYYY-MM-DD (nothing is deleted).")

# Backend imports happen AFTER logging is configured (see order note above).
from backend.main import app  # static import: guarantees PyInstaller bundles it
from backend.config import APP_HOST, APP_PORT


def _start_server() -> None:
    """Run the FastAPI app with uvicorn (blocking; intended for a thread).

    log_config=None makes uvicorn use the ROOT logging config we set up above
    (dashboard.log) instead of installing its own handlers — so uvicorn's own
    startup/access/error lines land in the SAME unified log file as everything
    else, each tagged with its logger name (uvicorn / uvicorn.access / ...).
    """
    logger.info("[DesktopApp] Starting backend server on http://%s:%d/", APP_HOST, APP_PORT)
    uvicorn.run(app, host=APP_HOST, port=APP_PORT, log_level="info", log_config=None)


def _wait_for_server(host: str, port: int, timeout: float = 30.0) -> bool:
    """Poll until the backend TCP port accepts connections."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection((host, port), timeout=1):
                return True
        except OSError:
            time.sleep(0.25)
    return False


def _port_in_use(host: str, port: int) -> bool:
    """True if something is currently accepting connections on host:port."""
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def _wait_for_port_free(host: str, port: int, timeout: float = 20.0) -> bool:
    """Wait until NOTHING is listening on host:port (a previous copy closing).

    Returns True when the port is free, False if it is still in use after
    `timeout` seconds. This is the fix for the "reopen too fast" error: a
    previous copy of the app can still be shutting down (its exit failsafe
    fires pod termination, then it backs up data files) while the user reopens
    the app, so the old copy still holds port 8777 and this launch's uvicorn
    would fail with WinError 10048.
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not _port_in_use(host, port):
            return True
        time.sleep(0.5)
    return not _port_in_use(host, port)


def _kill_lingering_instance() -> None:
    """Force-kill any OTHER ComfyRunPodDashboard.exe so the port is released.

    Only called after the port stayed busy past the wait window — i.e. a
    previous copy of THIS app is still shutting down. The current process is
    EXCLUDED by PID so this launch never kills itself. Safe because the app is
    single-instance by design (one port) and the previous copy's exit failsafe
    has already fired pod termination by the time its window closed.
    """
    try:
        import subprocess

        me = os.getpid()
        subprocess.run(
            ["taskkill", "/F", "/IM", "ComfyRunPodDashboard.exe", "/FI", f"PID ne {me}"],
            capture_output=True, timeout=15,
        )
        logger.warning(
            "[DesktopApp] Port stayed busy — force-killed a lingering ComfyRunPodDashboard.exe "
            "(excluding this process, PID %d) so this launch can bind.", me,
        )
    except Exception as exc:
        logger.warning("[DesktopApp] Could not force-kill the lingering instance: %s", exc)


def _terminate_pod_on_exit() -> None:
    """Best-effort safety net: kill EVERY pod on the account when the app closes.

    USER MANDATE 2026-10-02 (Mods_to_make.md line 17): no pod may be left
    running anywhere on the account when the user is not using the app. This
    calls the terminate-ALL endpoint (session pod + every stray pod) while the
    server is still alive, so the sweep completes before the process exits.
    """
    try:
        import httpx

        resp = httpx.post(
            f"http://{APP_HOST}:{APP_PORT}/api/pods/terminate-all",
            timeout=30.0,
        )
        logger.info("[DesktopApp] Exit failsafe fired: terminate-all returned HTTP %d.", resp.status_code)
    except Exception as exc:
        # Never crash on exit because of this; the endpoint itself is idempotent.
        logger.warning("[DesktopApp] Exit failsafe could not reach the server (%s) — if a pod was running, verify at runpod.io/console.", exc)


import ctypes  # noqa: E402  (used by _OPENFILENAME at module level and the dialogs)


class _OPENFILENAME(ctypes.Structure):
    """Win32 OPENFILENAME struct for the legacy GetOpenFileNameW file dialog."""
    _fields_ = [
        ("lStructSize", ctypes.wintypes.DWORD),
        ("hwndOwner", ctypes.wintypes.HWND),
        ("hInstance", ctypes.wintypes.HINSTANCE),
        ("lpstrFilter", ctypes.wintypes.LPCWSTR),
        ("lpstrCustomFilter", ctypes.wintypes.LPWSTR),
        ("nMaxCustFilter", ctypes.wintypes.DWORD),
        ("nFilterIndex", ctypes.wintypes.DWORD),
        ("lpstrFile", ctypes.wintypes.LPWSTR),
        ("nMaxFile", ctypes.wintypes.DWORD),
        ("lpstrFileTitle", ctypes.wintypes.LPWSTR),
        ("nMaxFileTitle", ctypes.wintypes.DWORD),
        ("lpstrInitialDir", ctypes.wintypes.LPCWSTR),
        ("lpstrTitle", ctypes.wintypes.LPCWSTR),
        ("Flags", ctypes.wintypes.DWORD),
        ("nFileOffset", ctypes.wintypes.WORD),
        ("nFileExtension", ctypes.wintypes.WORD),
        ("lpstrDefExt", ctypes.wintypes.LPCWSTR),
        ("lCustData", ctypes.wintypes.LPARAM),
        ("lpfnHook", ctypes.wintypes.LPVOID),
        ("lpTemplateName", ctypes.wintypes.LPCWSTR),
    ]


class ClipboardApi:
    """Bridge exposed to the page as `window.pywebview.api.clipboard`.

    WebView2 (the engine pywebview uses on Windows) blocks the browser's
    `navigator.clipboard` API for embedded pages, so Ctrl+C/V and the copy
    button silently do nothing. This class talks to the Windows clipboard
    directly via ctypes (no extra dependencies) so copy/paste always works.

    FIX (2026-09-24, user mandate — Mods_to_make.md line 7): two real bugs
    made copy and paste silently fail on 64-bit Windows:
      1. PASTE: GetClipboardData was called on kernel32 — it lives in user32
         (seen live: "function 'GetClipboardData' not found" in dashboard.log).
      2. COPY: ctypes window functions return plain 32-bit ints by default,
         so the 64-bit GlobalAlloc/GlobalLock handles were TRUNCATED —
         SetClipboardData got a garbage handle and copy returned false
         (seen live: repeated "Native clipboard copy returned false").
         Every handle-bearing function now declares proper c_void_p
         signatures up front.
    """

    def _win32(self):
        """Return (user32, kernel32) with 64-bit-safe signatures declared."""
        import ctypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        # ---- 64-bit-safe signatures (declared once per call; ctypes caches
        # them on the function objects, so re-declaring is free and idempotent).
        user32.OpenClipboard.restype = ctypes.c_bool
        user32.OpenClipboard.argtypes = [ctypes.c_void_p]
        user32.CloseClipboard.restype = ctypes.c_bool
        user32.CloseClipboard.argtypes = []
        user32.EmptyClipboard.restype = ctypes.c_bool
        user32.EmptyClipboard.argtypes = []
        user32.SetClipboardData.restype = ctypes.c_void_p
        user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
        user32.GetClipboardData.restype = ctypes.c_void_p   # lives in USER32, not kernel32
        user32.GetClipboardData.argtypes = [ctypes.c_uint]
        kernel32.GlobalAlloc.restype = ctypes.c_void_p
        kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalUnlock.restype = ctypes.c_bool
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalFree.restype = ctypes.c_void_p
        kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
        return user32, kernel32

    def copy(self, text: str) -> bool:
        """Put `text` on the Windows clipboard. Returns True on success."""
        if not isinstance(text, str):
            text = str(text)
        try:
            import ctypes

            user32, kernel32 = self._win32()
            # Open the clipboard exclusively.
            if not user32.OpenClipboard(None):
                logger.warning("[Clipboard] OpenClipboard failed (err=%d) — copy aborted.", kernel32.GetLastError())
                return False
            try:
                user32.EmptyClipboard()
                # Allocate a global memory block and copy the UTF-16 text into it.
                data = text.encode("utf-16-le") + b"\x00\x00"
                h = kernel32.GlobalAlloc(0x0042, len(data))  # GMEM_MOVEABLE | GMEM_ZEROINIT
                if not h:
                    logger.warning("[Clipboard] GlobalAlloc failed — copy aborted.")
                    return False
                try:
                    ptr = kernel32.GlobalLock(h)
                    if not ptr:
                        logger.warning("[Clipboard] GlobalLock failed — copy aborted.")
                        return False
                    try:
                        ctypes.memmove(ptr, data, len(data))
                    finally:
                        kernel32.GlobalUnlock(h)
                    # Ownership of `h` transfers to the clipboard on success;
                    # only free it if SetClipboardData FAILED.
                    if not user32.SetClipboardData(13, h):  # CF_UNICODETEXT
                        logger.warning("[Clipboard] SetClipboardData failed (err=%d) — copy aborted.", kernel32.GetLastError())
                        kernel32.GlobalFree(h)
                        return False
                except Exception:
                    kernel32.GlobalFree(h)
                    raise
            finally:
                user32.CloseClipboard()
            logger.info("[Clipboard] Copied %d character(s) to the Windows clipboard.", len(text))
            return True
        except Exception as exc:
            logger.warning("[Clipboard] Copy failed: %s", exc)
            return False

    def open_import_dialog(self) -> dict | None:
        """Open a native file dialog in the user's civitai-red-downloads folder.

        User mandate 2026-08-28: the user stores images to import in a
        `civitai-red-downloads` folder next to the exe (user-only — the app
        never writes app info into it). This opens the Windows file picker
        there and returns {"name": <filename>, "data_base64": <file bytes>} or
        None if the user cancels. The file bytes are returned as base64 so the
        frontend can import them directly (it cannot read a local path).
        """
        try:
            import base64
            import ctypes
            from ctypes import wintypes

            # Resolve the civitai-red-downloads folder (verbatim name).
            if getattr(sys, "frozen", False):
                base = Path(sys.executable).resolve().parent
            else:
                base = Path(__file__).resolve().parent
            folder = base / "civitai-red-downloads"
            try:
                folder.mkdir(parents=True, exist_ok=True)
            except OSError:
                pass

            path = None
            # Use the modern IFileOpenDialog via COM for a proper folder-aware
            # picker. Fall back to the legacy file dialog if COM fails.
            try:
                import comtypes.client  # type: ignore
                from comtypes import GUID  # type: ignore

                # CLSID_FileOpenDialog
                dlg = comtypes.client.CreateObject(GUID("{DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7}"))
                # FOS_FORCEFILESYSTEM | FOS_PATHMUSTEXIST | FOS_FILEMUSTEXIST
                dlg.SetOptions(0x40 | 0x800 | 0x1000)
                dlg.SetDefaultFolder(str(folder))
                dlg.SetTitle("Select a civitai-red image/video to import")
                if dlg.Show(None) == 0:  # S_OK
                    item = dlg.GetResult()
                    path = item.GetDisplayName(0x80000000)  # SIGDN_FILESYSPATH
            except Exception as exc:
                logger.warning("[ImportDialog] COM dialog open failed (%s) — falling back to legacy.", exc)

            if not path:
                # Legacy GetOpenFileName fallback.
                buf = ctypes.create_unicode_buffer(1024)
                ofn = _OPENFILENAME()
                ofn.lStructSize = ctypes.sizeof(_OPENFILENAME)
                ofn.lpstrFilter = "Images/Videos\0*.png;*.jpg;*.jpeg;*.webp;*.mp4;*.mov;*.m4v\0All Files\0*.*\0\0"
                ofn.lpstrFile = buf
                ofn.nMaxFile = 1024
                ofn.lpstrInitialDir = str(folder)
                ofn.lpstrTitle = "Select a recipe image/video to import"
                ofn.Flags = 0x00001000 | 0x00000004  # OFN_PATHMUSTEXIST | OFN_FILEMUSTEXIST
                if ctypes.windll.comdlg32.GetOpenFileNameW(ctypes.byref(ofn)):
                    path = buf.value

            if not path:
                return None
            # Read the file and return it as base64 so the frontend can import
            # it directly (it cannot fetch a local filesystem path).
            try:
                raw = Path(path).read_bytes()
            except OSError as exc:
                logger.warning("[ImportDialog] Could not read %s: %s", path, exc)
                return None
            logger.info("[ImportDialog] Selected %s (%d bytes).", Path(path).name, len(raw))
            return {"name": Path(path).name, "data_base64": base64.b64encode(raw).decode("ascii")}
        except Exception as exc:
            logger.warning("[ImportDialog] Could not open the import dialog: %s", exc)
            return None

    def paste(self) -> str:
        """Read text from the Windows clipboard. Returns "" if none/not text."""
        try:
            import ctypes

            user32, kernel32 = self._win32()
            if not user32.OpenClipboard(None):
                return ""
            try:
                h = user32.GetClipboardData(13)  # CF_UNICODETEXT — lives in USER32 (fix 2026-09-24)
                if not h:
                    return ""
                ptr = kernel32.GlobalLock(h)
                if not ptr:
                    return ""
                try:
                    # Read until the UTF-16 null terminator.
                    chars: list[str] = []
                    i = 0
                    while True:
                        c = ctypes.c_wchar.from_address(ptr + i * 2).value
                        if c == "\x00":
                            break
                        chars.append(c)
                        i += 1
                    return "".join(chars)
                finally:
                    kernel32.GlobalUnlock(h)
            finally:
                user32.CloseClipboard()
        except Exception as exc:
            logger.warning("[Clipboard] Paste failed: %s", exc)
            return ""


class WindowApi:
    """Bridge exposed to the page as `window.pywebview.api.window`.

    Lets the frontend toggle the native window's fullscreen state (used by
    the image viewer's fullscreen button, 2026-09-20). Falls back gracefully
    when the window is not available.
    """

    def toggle_fullscreen(self) -> bool:
        """Toggle the native window between fullscreen and windowed."""
        try:
            if webview.windows:
                webview.windows[0].toggle_fullscreen()
                logger.info("[Window] Fullscreen toggled.")
                return True
        except Exception as exc:
            logger.warning("[Window] Fullscreen toggle failed: %s", exc)
        return False


class FilesApi:
    """Bridge exposed to the page as `window.pywebview.api.files`.

    Lets the frontend save a generated output to a user-chosen location via a
    native Windows "Save As" dialog (WebView2 has no browser download manager),
    and open the outputs folder in Explorer. Mirrors the import dialog's
    COM-first / legacy-fallback pattern.
    """

    def _resolve_output(self, name: str):
        """Find an output file by bare name under the outputs folder (path-safe)."""
        from backend.config import OUTPUT_DIR
        if not name or "/" in name or "\\" in name or name in (".", ".."):
            return None
        matches = [p for p in OUTPUT_DIR.rglob(name) if p.is_file()]
        return matches[0] if matches else None

    def save_output(self, name: str) -> dict:
        """Open a native Save As dialog and copy the output file to the chosen path.

        Returns {"ok": True, "path": ...} on success, {"ok": False,
        "cancelled": True} when the user cancels, or {"ok": False, "error": ...}
        on failure.
        """
        src = self._resolve_output(name)
        if not src:
            logger.warning("[Files] save_output: no output file named %s found.", name)
            return {"ok": False, "error": f"No output file named {name} was found."}
        try:
            import ctypes
            from ctypes import wintypes  # noqa: F401  (used by _OPENFILENAME)

            dest = None
            # Modern IFileSaveDialog via COM; fall back to the legacy dialog.
            try:
                import comtypes.client  # type: ignore
                from comtypes import GUID  # type: ignore

                # CLSID_FileSaveDialog
                dlg = comtypes.client.CreateObject(GUID("{C0B4E2F3-BA21-4773-8DBA-335EC946EB8B}"))
                # FOS_OVERWRITEPROMPT | FOS_PATHMUSTEXIST | FOS_NOREADONLYRETURN
                dlg.SetOptions(0x2 | 0x800 | 0x8000)
                dlg.SetFileName(src.name)
                if dlg.Show(None) == 0:  # S_OK
                    item = dlg.GetResult()
                    dest = item.GetDisplayName(0x80000000)  # SIGDN_FILESYSPATH
            except Exception as exc:
                logger.warning("[Files] COM save dialog open failed (%s) — falling back to legacy.", exc)

            if not dest:
                buf = ctypes.create_unicode_buffer(1024)
                ofn = _OPENFILENAME()
                ofn.lStructSize = ctypes.sizeof(_OPENFILENAME)
                ofn.lpstrFilter = "Images/Videos\0*.png;*.jpg;*.jpeg;*.webp;*.mp4;*.webm\0All Files\0*.*\0\0"
                ofn.lpstrFile = buf
                ofn.nMaxFile = 1024
                ofn.lpstrDefExt = "png"
                ofn.lpstrTitle = "Save a copy of the image"
                ofn.Flags = 0x00000002  # OFN_OVERWRITEPROMPT
                if not ctypes.windll.comdlg32.GetSaveFileNameW(ctypes.byref(ofn)):
                    return {"ok": False, "cancelled": True}
                dest = buf.value

            if not dest:
                return {"ok": False, "cancelled": True}

            import shutil
            shutil.copy2(src, dest)
            logger.info("[Files] Saved output %s -> %s.", src.name, dest)
            return {"ok": True, "path": dest}
        except Exception as exc:
            logger.warning("[Files] save_output failed: %s", exc)
            return {"ok": False, "error": str(exc)}


class AppApi:
    """Combined js_api exposed to the page as `window.pywebview.api`.

    Groups the clipboard bridge and the window bridge under one object so the
    frontend can reach both (`api.clipboard.copy(...)` and
    `api.window.toggle_fullscreen()`).
    """

    def __init__(self) -> None:
        self.clipboard = ClipboardApi()
        self.window = WindowApi()
        self.files = FilesApi()


def _show_locked_window(st: dict) -> None:
    """Show a small native window explaining the app is time-locked, then exit.

    Used by the startup gate (user mandate 2026-10-02, Mods_to_make.md line 9):
    outside 6:00pm-9:00pm America/Chicago the app must not be usable, so the
    server is never started and this window is all the user sees.
    """
    now = st.get("now") or "unknown"
    window = st.get("window") or "18:00-21:00 America/Chicago"
    source = st.get("source") or "unknown"
    html = (
        "<!doctype html><html><head><meta charset='utf-8'><style>"
        "body{margin:0;height:100vh;display:flex;align-items:center;justify-content:center;"
        "background:#0b0f14;color:#e6edf3;font-family:Segoe UI,system-ui,sans-serif;text-align:center}"
        ".card{max-width:560px;padding:40px 48px;border-radius:18px;background:rgba(255,255,255,0.04);"
        "border:1px solid rgba(255,255,255,0.08);box-shadow:0 20px 60px rgba(0,0,0,0.5)}"
        "h1{font-size:22px;margin:0 0 12px}p{color:#9fb0c0;line-height:1.6;margin:8px 0}"
        ".big{font-size:15px;color:#7dd3fc}"
        "</style></head><body><div class='card'>"
        "<h1>&#128274; The app is time-locked</h1>"
        "<p>It is available only between <b>6:00pm and 9:00pm</b> America/Chicago (Des Moines).</p>"
        f"<p class='big'>Current time: {now}<br>Time source: {source}<br>Window: {window}</p>"
        "<p>Close this window and come back during the window.</p>"
        "</div></body></html>"
    )
    webview.create_window("Comfy RunPod Dashboard - Locked", html=html, width=640, height=440)
    webview.start(private_mode=False, storage_path=str(WEBVIEW_DATA_DIR))


def main() -> None:
    logger.info("[DesktopApp] Launching Comfy RunPod Dashboard...")

    # TIME-LOCK STARTUP GATE (user mandate 2026-10-02, Mods_to_make.md line 9):
    # the app is usable ONLY 6:00pm-9:00pm America/Chicago. Check the time
    # (internet first, native clock fallback, fail-open) BEFORE starting the
    # server; if locked, show a locked window and exit without starting anything.
    try:
        import asyncio as _asyncio
        from backend import time_lock
        st = _asyncio.run(time_lock.status(force=True))
        logger.info(
            "[DesktopApp] Time-lock check: %s (source=%s, window=%s).",
            "LOCKED" if st.get("locked") else "unlocked", st.get("source"), st.get("window"),
        )
        if st.get("locked"):
            logger.warning("[DesktopApp] App is time-locked — showing the locked window and exiting.")
            _show_locked_window(st)
            return
    except Exception as exc:
        logger.warning("[DesktopApp] Time-lock check failed (continuing unlocked): %s", exc)

    # SINGLE-INSTANCE PORT GUARD (user mandate 2026-09-27): a previous copy of
    # the app can still be shutting down (its exit failsafe fires pod
    # termination, then it backs up data files) while the user reopens the app.
    # During that window the old copy still holds port 8777, so this launch's
    # uvicorn would fail with WinError 10048 and the window would show a
    # connection error. Wait for the port to free; if it stays busy past the
    # window, force-kill the lingering copy (excluding THIS process).
    if _port_in_use(APP_HOST, APP_PORT):
        logger.warning(
            "[DesktopApp] Port %d is still in use — a previous copy is likely still closing. "
            "Waiting up to 20 s for it to release the port...", APP_PORT,
        )
        if not _wait_for_port_free(APP_HOST, APP_PORT, timeout=20.0):
            logger.warning("[DesktopApp] Port %d still busy after 20 s — force-killing the lingering copy.", APP_PORT)
            _kill_lingering_instance()
            if not _wait_for_port_free(APP_HOST, APP_PORT, timeout=10.0):
                logger.error(
                    "[DesktopApp] Port %d is STILL in use after the force-kill — another program may be "
                    "using it. Exiting so the user is not shown a broken window.", APP_PORT,
                )
                print(
                    f"ERROR: port {APP_PORT} is in use by another program. Close it and try again. "
                    f"See dashboard.log", file=sys.stderr,
                )
                sys.exit(1)
        logger.info("[DesktopApp] Port %d is free — starting the backend.", APP_PORT)

    server_thread = threading.Thread(target=_start_server, daemon=True)
    server_thread.start()

    if not _wait_for_server(APP_HOST, APP_PORT):
        logger.error("[DesktopApp] Backend failed to start within 30 seconds — see log lines above.")
        print("ERROR: Backend failed to start within 30 seconds. See dashboard.log", file=sys.stderr)
        sys.exit(1)

    # BUILD STAMP IN THE URL (2026-12-17): a new address per build means WebView2 can
    # never show a cached screen from an older build (seen live: the old app.js ran
    # after a rebuild). The stamp is the exe's (or index.html's) modified time.
    try:
        _stamp_src = Path(sys.executable) if getattr(sys, "frozen", False) else (Path(__file__).resolve().parent / "frontend" / "index.html")
        _build_stamp = str(int(_stamp_src.stat().st_mtime))
    except OSError:
        _build_stamp = "0"
    logger.info("[DesktopApp] Backend is up. Opening the native window (maximized), screen build stamp %s...", _build_stamp)
    webview.create_window(
        "Comfy RunPod Dashboard",
        f"http://{APP_HOST}:{APP_PORT}/?build={_build_stamp}",
        width=1360,
        height=860,
        min_size=(1000, 640),
        maximized=True,
        js_api=AppApi(),
    )
    # Blocks until every window is closed. private_mode=False keeps cookies and
    # localStorage (e.g. the viewer's "Hide strip" preference) across restarts.
    webview.start(private_mode=False, storage_path=str(WEBVIEW_DATA_DIR))

    # Window closed — enforce $0.00 idle cost before the process exits.
    _terminate_pod_on_exit()

    # Back up the user's live data files (recipes, tracking, registry) so a
    # lost/corrupt file never costs them their library. Best-effort only.
    try:
        from backend.data_backup import backup_data_files
        backup_data_files()
    except Exception as exc:
        logger.warning("[DesktopApp] Data backup on close failed: %s", exc)


if __name__ == "__main__":
    main()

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
_PROCESS_START_PERF = time.perf_counter()
_STARTUP_METRICS: dict[str, float] = {}
_STARTUP_RECORDED = False
from pathlib import Path

# POD GUARD MODES (2026-12-23): when started with --pod-watchdog / --pod-guard-launch this process is
# only the tiny pod guard (see backend/pod_watchdog.py): it must NOT start the server, a window or the
# normal logging set-up, so this check runs before everything else.
if "--pod-watchdog" in sys.argv or "--pod-guard-launch" in sys.argv:
    from backend import pod_watchdog as _pod_watchdog
    _pod_watchdog.run_cli(sys.argv)
    sys.exit(0)

# Prevent Chromium/WebView2 from throttling/freezing hidden Gemini windows.
_wv2_args = os.environ.get("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "").strip()
for _flag in ("--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding"):
    if _flag not in _wv2_args:
        _wv2_args = f"{_wv2_args} {_flag}".strip()
os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = _wv2_args

import webview

# ------------------------------------------------------------------ File logging (MUST run before backend imports)

if getattr(sys, "frozen", False):
    _APP_DATA_DIR = Path(sys.executable).resolve().parent
else:
    _crd_data_dir = os.environ.get("CRD_DATA_DIR", "").strip()
    _APP_DATA_DIR = Path(_crd_data_dir).resolve() if _crd_data_dir else Path(__file__).resolve().parent

LOG_PATH = _APP_DATA_DIR / "dashboard.log"

# WebView2 persistent profile (cookies + localStorage). pywebview DEFAULTS to
# private_mode=True, which DISCARDS localStorage on every app exit — that is
# why the viewer's "Hide strip" preference never survived a restart. Storing
# the profile next to the exe makes localStorage persist across sessions.
WEBVIEW_DATA_DIR = _APP_DATA_DIR / "webview_data"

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


class _QuietRoutineRequests(logging.Filter):
    """Drop successful GET/HEAD access lines (the screen's own polling filled most of the log).
    Errors (400 and up), every other kind of request and any unexpected record are kept."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            # uvicorn: (client_addr, method, full_path, http_version, status_code)
            args = record.args
            if not isinstance(args, tuple) or len(args) != 5:
                return True
            return not (args[1] in ("GET", "HEAD") and int(args[4]) < 400)
        except Exception:
            return True


logging.getLogger("uvicorn.access").addFilter(_QuietRoutineRequests())
logger = logging.getLogger("DesktopApp")
logger.info("[DesktopApp] ===== Dashboard starting — log file: %s =====", LOG_PATH)
logger.info("[DesktopApp] WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=%s", os.environ.get("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", ""))
logger.info("[DesktopApp] Logs rotate daily at midnight: today is dashboard.log, finished days are kept as dashboard.log.YYYY-MM-DD (nothing is deleted).")
logger.info("[DesktopApp] Log filter on: successful page requests (GET/HEAD answered below 400) are not written; errors and all other requests still are.")

# Backend imports happen AFTER logging is configured (see order note above).
# Keep a static-analysis hint for PyInstaller while lazy-importing inside _start_server()
# so main() / time-lock / pod-guard start immediately without waiting for FastAPI.
if False:
    import uvicorn  # noqa: F401
    from backend.main import app  # noqa: F401
from backend.config import APP_HOST, APP_PORT


def _start_server() -> None:
    """Run the FastAPI app with uvicorn (blocking; intended for a thread).

    log_config=None makes uvicorn use the ROOT logging config we set up above
    (dashboard.log) instead of installing its own handlers — so uvicorn's own
    startup/access/error lines land in the SAME unified log file as everything
    else, each tagged with its logger name (uvicorn / uvicorn.access / ...).
    """
    t0 = time.perf_counter()
    import uvicorn
    from backend.main import app
    _STARTUP_METRICS["imports_s"] = round(time.perf_counter() - _PROCESS_START_PERF, 3)
    logger.info("[DesktopApp] Backend + uvicorn imported in %.2fs; starting server on http://%s:%d/", time.perf_counter() - t0, APP_HOST, APP_PORT)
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


def _terminate_pod_on_exit() -> bool:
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
        try:
            return resp.status_code == 200 and bool(resp.json().get("ok", False))
        except Exception:
            return False
    except Exception as exc:
        # Never crash on exit because of this; the endpoint itself is idempotent.
        logger.warning("[DesktopApp] Exit failsafe could not reach the server (%s) — if a pod was running, verify at runpod.io/console.", exc)
    return False


import ctypes  # noqa: E402
import ctypes.wintypes  # noqa: E402  (used by _OPENFILENAME at module level and the dialogs)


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
                ofn.Flags = 0x00001000 | 0x00000004 | 0x8  # OFN_PATHMUSTEXIST | OFN_FILEMUSTEXIST | OFN_NOCHANGEDIR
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
                ofn.Flags = 0x00000002 | 0x8  # OFN_OVERWRITEPROMPT | OFN_NOCHANGEDIR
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

    def save_text(self, name: str, text: str) -> dict:
        """Open a native Save As window and write `text` (UTF-8) to the chosen file.

        Returns the same shapes as save_output."""
        try:
            import ctypes
            import re

            safe = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", str(name or "")).strip(" .")[:150] or "file.txt"
            ext = (safe.rsplit(".", 1)[1] if "." in safe else "txt")[:8]
            buf = ctypes.create_unicode_buffer(safe, 1024)
            ofn = _OPENFILENAME()
            ofn.lStructSize = ctypes.sizeof(_OPENFILENAME)
            ofn.lpstrFilter = f"{ext.upper()} file\0*.{ext}\0All Files\0*.*\0\0"
            ofn.lpstrFile = ctypes.cast(buf, ctypes.c_wchar_p)
            ofn.nMaxFile = 1024
            ofn.lpstrDefExt = ext
            ofn.lpstrTitle = "Save as"
            # OFN_OVERWRITEPROMPT | OFN_NOCHANGEDIR (the app's working folder must stay) | OFN_PATHMUSTEXIST
            ofn.Flags = 0x2 | 0x8 | 0x800
            if not ctypes.windll.comdlg32.GetSaveFileNameW(ctypes.byref(ofn)):
                code = ctypes.windll.comdlg32.CommDlgExtendedError()
                if code:
                    raise OSError(f"the Save As window could not open (code {code})")
                return {"ok": False, "cancelled": True}
            with open(buf.value, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(str(text or ""))
            logger.info("[Files] Saved a text file (%d characters) -> %s.", len(str(text or "")), buf.value)
            return {"ok": True, "path": buf.value}
        except Exception as exc:
            logger.warning("[Files] save_text failed: %s", exc)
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

    # --- taskbar progress + Windows notifications (2026-12-18) -----------------
    def set_taskbar_progress(self, fraction=None) -> bool:
        """Green progress bar on the taskbar button. 0..1 shows it, None/-1 clears it."""
        return _set_taskbar_progress(fraction)

    def notify(self, title: str = "Comfy", body: str = "") -> bool:
        """A real Windows notification (shown through the tray icon)."""
        return _TRAY.notify(str(title or "Comfy"), str(body or ""))


# ------------------------------------------------------------------ Taskbar progress (2026-12-18)

_last_taskbar_state = None


def _find_main_hwnd():
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    user32.FindWindowW.restype = wintypes.HWND
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    return user32.FindWindowW(None, APP_WINDOW_TITLE)


def _set_taskbar_progress(fraction) -> bool:
    """ITaskbarList3 through ctypes (no extra package): SetProgressState + SetProgressValue
    on the main window's taskbar button. Never raises; logs only when the state changes."""
    global _last_taskbar_state
    try:
        from ctypes import wintypes
        if fraction is None or float(fraction) < 0:
            state, value = 0, 0          # TBPF_NOPROGRESS
        else:
            frac = max(0.0, min(1.0, float(fraction)))
            state, value = 2, int(round(frac * 1000))   # TBPF_NORMAL, out of 1000
        key = (state, value // 100)
        if key == _last_taskbar_state:
            return True
        user32 = ctypes.windll.user32
        fg_before = user32.GetForegroundWindow()
        fg_buf = ctypes.create_unicode_buffer(256)
        if fg_before:
            user32.GetWindowTextW(fg_before, fg_buf, 256)
        logger.info(
            "[FlashDiag] _set_taskbar_progress entry: thread=%s fraction=%s fg_hwnd=0x%x fg_title=%r",
            threading.current_thread().name, fraction, int(fg_before or 0), fg_buf.value,
        )
        hwnd = _find_main_hwnd()
        if not hwnd:
            logger.warning("[DesktopApp] Taskbar progress: window not found (title %r) - nothing shown.", APP_WINDOW_TITLE)
            return False

        class _GUID(ctypes.Structure):
            _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]

        def _guid(text: str) -> "_GUID":
            import uuid
            u = uuid.UUID(text)
            g = _GUID()
            g.a, g.b, g.c = u.fields[0], u.fields[1], u.fields[2]
            for i, byte in enumerate(u.bytes[8:]):
                g.d[i] = byte
            return g

        ole32 = ctypes.windll.ole32
        ole32.CoInitialize(None)
        ole32.CoCreateInstance.argtypes = [ctypes.POINTER(_GUID), ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)]
        ole32.CoCreateInstance.restype = ctypes.c_long
        clsid = _guid("56FDF344-FD6D-11d0-958A-006097C9A090")      # CLSID_TaskbarList
        iid = _guid("ea1afb91-9e28-4b86-90e9-9e9f8a5eefaf")        # IID_ITaskbarList3
        ptr = ctypes.c_void_p()
        t0 = time.perf_counter()
        hr = ole32.CoCreateInstance(ctypes.byref(clsid), None, 1, ctypes.byref(iid), ctypes.byref(ptr))   # CLSCTX_INPROC_SERVER
        logger.info("[FlashDiag] CoCreateInstance elapsed=%.2fms hr=0x%08x", (time.perf_counter() - t0) * 1000.0, hr & 0xFFFFFFFF)
        if hr != 0 or not ptr.value:
            logger.warning("[DesktopApp] Taskbar progress: CoCreateInstance failed (HRESULT 0x%08x).", hr & 0xFFFFFFFF)
            return False
        vtbl = ctypes.cast(ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        proto_hr = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)
        proto_state = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.HWND, ctypes.c_int)
        proto_value = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.HWND, ctypes.c_ulonglong, ctypes.c_ulonglong)
        proto_release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
        try:
            proto_hr(vtbl[3])(ptr)                                                      # HrInit
            t1 = time.perf_counter()
            r1 = proto_state(vtbl[10])(ptr, hwnd, state)                                # SetProgressState
            logger.info("[FlashDiag] SetProgressState elapsed=%.2fms r1=0x%x", (time.perf_counter() - t1) * 1000.0, r1 & 0xFFFFFFFF)
            t2 = time.perf_counter()
            r2 = proto_value(vtbl[9])(ptr, hwnd, value, 1000) if state == 2 else 0     # SetProgressValue
            logger.info("[FlashDiag] SetProgressValue elapsed=%.2fms r2=0x%x", (time.perf_counter() - t2) * 1000.0, r2 & 0xFFFFFFFF)
        finally:
            proto_release(vtbl[2])(ptr)                                                 # Release
        fg_after = user32.GetForegroundWindow()
        logger.info("[FlashDiag] _set_taskbar_progress exit: fg_changed=%s", int(fg_after or 0) != int(fg_before or 0))
        ok = (r1 == 0 and r2 == 0)
        key = (state, value // 100)
        if key != _last_taskbar_state:
            _last_taskbar_state = key
            logger.info("[DesktopApp] Taskbar progress %s (fraction %s, HRESULT state=0x%x value=0x%x).",
                        "set to %d%%" % (value // 10) if state == 2 else "cleared", fraction, r1 & 0xFFFFFFFF, r2 & 0xFFFFFFFF)
        return ok
    except Exception as exc:
        logger.warning("[DesktopApp] Taskbar progress failed: %s", exc)
        return False


# ------------------------------------------------------------------ App icon + tray (2026-12-17)

APP_WINDOW_TITLE = "Comfy RunPod Dashboard"
APP_USER_MODEL_ID = "ComfyRunPodDashboard.App"
_CREATE_NO_WINDOW = 0x08000000
_window_icon_handles: list = []   # keep loaded HICONs alive for the process lifetime
_main_window = None               # the live pywebview window (set in main)


def _exe_path() -> str:
    """Our packaged exe path, or '' when running from source."""
    return str(Path(sys.executable).resolve()) if getattr(sys, "frozen", False) else ""


def _stable_icon_file() -> Path:
    """Stable copy of the chosen .ico: next to the exe; from source in app-data."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "app_icon.ico"
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "ComfyRunPodDashboard"
    return base / "app_icon.ico"


def _set_app_user_model_id() -> None:
    try:
        rc = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
        logger.info("[DesktopApp] App icon: AppUserModelID set to %s (result %s).", APP_USER_MODEL_ID, rc)
    except Exception as exc:
        logger.warning("[DesktopApp] App icon: could not set the AppUserModelID: %s", exc)


def _set_window_icon(ico: Path, wait_s: float = 0.0) -> bool:
    """Send WM_SETICON (small + big) to the live window. Waits up to wait_s for the window."""
    try:
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        user32.FindWindowW.restype = wintypes.HWND
        user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        user32.LoadImageW.restype = ctypes.c_void_p
        user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                                      ctypes.c_int, ctypes.c_int, wintypes.UINT]
        user32.SendMessageW.restype = ctypes.c_void_p
        user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.GetSystemMetrics.restype = ctypes.c_int
        deadline = time.time() + wait_s
        hwnd = user32.FindWindowW(None, APP_WINDOW_TITLE)
        while not hwnd and time.time() < deadline:
            time.sleep(0.5)
            hwnd = user32.FindWindowW(None, APP_WINDOW_TITLE)
        if not hwnd:
            logger.warning("[DesktopApp] App icon: window HWND found=False (title %r) - title bar/taskbar icon NOT changed.", APP_WINDOW_TITLE)
            return False
        sm_cx, sm_cy = user32.GetSystemMetrics(49), user32.GetSystemMetrics(50)    # SM_CXSMICON/CYSMICON
        lg_cx, lg_cy = user32.GetSystemMetrics(11), user32.GetSystemMetrics(12)    # SM_CXICON/CYICON
        small = user32.LoadImageW(None, str(ico), 1, sm_cx, sm_cy, 0x10)           # IMAGE_ICON, LR_LOADFROMFILE
        big = user32.LoadImageW(None, str(ico), 1, lg_cx, lg_cy, 0x10)
        if not small or not big:
            logger.warning("[DesktopApp] App icon: LoadImageW failed (small=%s, big=%s) for %s.", bool(small), bool(big), ico)
            return False
        _t_icon = time.perf_counter()
        user32.SendMessageW(hwnd, 0x0080, 0, small)   # WM_SETICON, ICON_SMALL
        user32.SendMessageW(hwnd, 0x0080, 1, big)     # WM_SETICON, ICON_BIG
        logger.info("[FlashDiag] WM_SETICON thread=%s elapsed=%.2fms hwnd=0x%x", threading.current_thread().name, (time.perf_counter() - _t_icon) * 1000.0, int(hwnd))
        _window_icon_handles.extend([small, big])
        logger.info("[DesktopApp] App icon: WM_SETICON success - window HWND found=True (0x%x), small %dx%d + big %dx%d from %s.",
                    int(hwnd), sm_cx, sm_cy, lg_cx, lg_cy, ico.name)
        return True
    except Exception as exc:
        logger.warning("[DesktopApp] App icon: WM_SETICON failed: %s", exc)
        return False


def _run_powershell(script: str, env_extra: dict | None = None, timeout: float = 60.0) -> tuple[int, str]:
    import subprocess
    env = dict(os.environ)
    env.update(env_extra or {})
    full = "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; " + script
    r = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", full],
        capture_output=True, timeout=timeout, creationflags=_CREATE_NO_WINDOW, env=env,
    )
    return r.returncode, r.stdout.decode("utf-8", "replace").strip()


_LIST_LNK_PS = (
    "$dirs=@([Environment]::GetFolderPath('Desktop'),[Environment]::GetFolderPath('CommonDesktopDirectory'),"
    "[Environment]::GetFolderPath('Programs'),[Environment]::GetFolderPath('CommonPrograms'),"
    "(Join-Path $env:APPDATA 'Microsoft\\Internet Explorer\\Quick Launch\\User Pinned\\TaskBar'));"
    "$sh=New-Object -ComObject WScript.Shell;$out=@();"
    "foreach($d in $dirs){if($d -and (Test-Path -LiteralPath $d)){"
    "Get-ChildItem -LiteralPath $d -Filter *.lnk -Recurse -ErrorAction SilentlyContinue|ForEach-Object{"
    "try{$l=$sh.CreateShortcut($_.FullName);$out+=[pscustomobject]@{path=$_.FullName;target=$l.TargetPath;icon=$l.IconLocation}}catch{}}}};"
    "ConvertTo-Json -InputObject @($out) -Compress"
)
_SET_LNK_PS = (
    "$sh=New-Object -ComObject WScript.Shell;$n=0;$f=0;$bad=@();"
    "foreach($p in (ConvertFrom-Json $env:CRD_LNKS)){try{$l=$sh.CreateShortcut($p);"
    "$l.IconLocation=\"$($env:CRD_ICO),0\";$l.Save();$n++}catch{$f++;$bad+=$p}};"
    "\"updated=$n failed=$f\""
)


def _update_shortcuts(ico: Path) -> dict:
    """Point every shortcut that targets OUR exe at the stable .ico. Returns counts."""
    exe = _exe_path()
    if not exe:
        logger.info("[DesktopApp] App icon: running from source - no exe shortcuts to update.")
        return {"found": 0, "updated": 0, "failed": 0}
    import json as _json
    from backend.app_icon import shortcut_targets_exe, shortcut_needs_icon_update
    try:
        rc, out = _run_powershell(_LIST_LNK_PS)
        items = _json.loads(out) if out else []
    except Exception as exc:
        logger.warning("[DesktopApp] App icon: could not list shortcuts: %s", exc)
        return {"found": 0, "updated": 0, "failed": 0, "error": str(exc)}
    ours = [i for i in items if shortcut_targets_exe(i.get("target", ""), exe)]
    todo = [i["path"] for i in ours if shortcut_needs_icon_update(i.get("icon", ""), str(ico))]
    logger.info("[DesktopApp] App icon: scanned %d shortcut(s); %d point at our exe, %d need the new icon.", len(items), len(ours), len(todo))
    if not todo:
        return {"found": len(ours), "updated": 0, "failed": 0}
    try:
        rc, out = _run_powershell(_SET_LNK_PS, {"CRD_LNKS": _json.dumps(todo), "CRD_ICO": str(ico)})
    except Exception as exc:
        logger.warning("[DesktopApp] App icon: shortcut update failed: %s", exc)
        return {"found": len(ours), "updated": 0, "failed": len(todo), "error": str(exc)}
    updated = failed = 0
    for part in out.split():
        if part.startswith("updated="):
            updated = int(part.split("=")[1] or 0)
        elif part.startswith("failed="):
            failed = int(part.split("=")[1] or 0)
    logger.info("[DesktopApp] App icon: shortcuts updated %d, failed %d (PowerShell exit %d): %s", updated, failed, rc, todo)
    return {"found": len(ours), "updated": updated, "failed": failed}


def _refresh_icon_cache() -> dict:
    """Tell Explorer the icons changed (SHChangeNotify) and run ie4uinit -show."""
    res: dict = {}
    try:
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)   # SHCNE_ASSOCCHANGED, SHCNF_IDLIST
        res["shchangenotify"] = "sent"
        logger.info("[DesktopApp] App icon: SHChangeNotify(SHCNE_ASSOCCHANGED) sent.")
    except Exception as exc:
        res["shchangenotify"] = f"failed: {exc}"
        logger.warning("[DesktopApp] App icon: SHChangeNotify failed: %s", exc)
    try:
        import subprocess
        r = subprocess.run(["ie4uinit.exe", "-show"], capture_output=True, timeout=30, creationflags=_CREATE_NO_WINDOW)
        res["ie4uinit_exit"] = r.returncode
        logger.info("[DesktopApp] App icon: ie4uinit.exe -show exit code %d.", r.returncode)
    except Exception as exc:
        res["ie4uinit_exit"] = f"failed: {exc}"
        logger.warning("[DesktopApp] App icon: ie4uinit.exe failed: %s", exc)
    return res


def _apply_app_icon(icon_id: str, ico_src=None, png_src=None, refresh_cache: bool = True, wait_for_window_s: float = 0.0, update_shortcuts: bool = True) -> dict:
    """Apply the chosen icon everywhere the running app can reach. Never raises.
    ico_src / png_src are the accent-tinted copies when the tint setting is on."""
    import shutil
    from backend.app_icon import icon_ico_path
    result: dict = {"ok": False, "icon": icon_id}
    try:
        src = Path(ico_src) if ico_src else icon_ico_path(icon_id)
        if not src.is_file():
            logger.warning("[DesktopApp] App icon: %s is missing - nothing applied.", src)
            result["error"] = f"{src.name} missing"
            return result
        dest = _stable_icon_file()
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        logger.info("[DesktopApp] App icon: copied %s -> %s (%d bytes).", src.name, dest, dest.stat().st_size)
        result["window"] = _set_window_icon(dest, wait_s=wait_for_window_s)
        _tray_set_image(icon_id, png_src)
        if update_shortcuts:
            result["shortcuts"] = _update_shortcuts(dest)
            if refresh_cache and (result["shortcuts"].get("updated") or wait_for_window_s == 0.0):
                result["cache"] = _refresh_icon_cache()
            result["ok"] = bool(result["window"]) or bool(result["shortcuts"].get("updated"))
        else:
            result["shortcuts"] = {"skipped": True}
            result["ok"] = bool(result["window"])
        logger.info("[DesktopApp] App icon: applied %r - window=%s, shortcuts=%s.", icon_id, result["window"], result["shortcuts"])
    except Exception as exc:
        logger.warning("[DesktopApp] App icon: apply failed: %s", exc)
        result["error"] = str(exc)
    return result


# ------------------------------------------------------------------ Tray

_API_BASE = f"http://{APP_HOST}:{APP_PORT}"


class _Tray:
    """System-tray icon: live pod status, show/stop/quit menu. Never allowed to hurt the app."""

    def __init__(self) -> None:
        self.icon = None
        self.alive = False
        self.quitting = False
        self.status_text = "Starting..."
        self.pod_billing = False
        self.pod_count = 0
        self._ready = threading.Event()

    def _image(self, icon_id: str, png=None):
        from PIL import Image
        from backend.app_icon import icons_dir
        img = Image.open(png if png else icons_dir() / f"{icon_id}.png").convert("RGBA")
        return img.resize((64, 64))

    def start(self) -> bool:
        try:
            import pystray
            from backend.app_icon import current_icon_id, resolve_icon_files
            menu = pystray.Menu(
                pystray.MenuItem("Show Comfy", lambda icon, item: self.show(), default=True),
                pystray.MenuItem(lambda item: self.status_text, None, enabled=False),
                pystray.MenuItem(lambda item: "Stop all pods now" if self.pod_count > 1 else "Stop the pod now",
                                 lambda icon, item: self.stop_pod(),
                                 enabled=lambda item: self.pod_billing),
                pystray.MenuItem("Quit Comfy", lambda icon, item: self.quit()),
            )
            _ico0, _png0, _t0 = resolve_icon_files(current_icon_id())
            self.icon = pystray.Icon("ComfyRunPodDashboard", self._image(current_icon_id(), _png0), "Comfy RunPod Dashboard", menu)
            threading.Thread(target=self._run, name="tray-icon", daemon=True).start()
            threading.Thread(target=self._poll_loop, name="tray-poll", daemon=True).start()
            ok = self._ready.wait(8.0)
            logger.info("[DesktopApp] Tray: icon %s.", "started" if ok else "did NOT start within 8 s (closing the window will exit normally)")
            return ok
        except Exception as exc:
            logger.warning("[DesktopApp] Tray: could not start (%s) - closing the window will exit normally.", exc)
            return False

    def _setup(self, icon) -> None:
        icon.visible = True
        self.alive = True
        self._ready.set()

    def _run(self) -> None:
        try:
            self.icon.run(setup=self._setup)
        except Exception as exc:
            logger.warning("[DesktopApp] Tray: the tray thread crashed: %s", exc)
        finally:
            was_alive, self.alive = self.alive, False
            if was_alive and not self.quitting:
                logger.warning("[DesktopApp] Tray: tray icon stopped unexpectedly - showing the window so it stays reachable.")
                self.show()

    def _poll_loop(self) -> None:
        import httpx
        from backend.app_icon import tray_status_text
        last = None
        while not self.quitting:
            try:
                r = httpx.get(f"{_API_BASE}/api/pod/live", timeout=5.0)
                text, billing, count = _tray_pods_text(r.json() if r.status_code == 200 else None, tray_status_text)
            except Exception:
                text, billing = tray_status_text(None)
                count = 0
            self.status_text, self.pod_billing, self.pod_count = text, billing, count
            if text != last:
                logger.info("[DesktopApp] Tray: status now %r (billing=%s).", text, billing)
                last = text
            try:
                if self.icon is not None and self.alive:
                    self.icon.title = f"Comfy - {text}"[:127]
                    self.icon.update_menu()
            except Exception as exc:
                logger.debug("[DesktopApp] Tray: tooltip update failed: %s", exc)
            for _ in range(20):
                if self.quitting:
                    return
                time.sleep(0.5)

    def notify(self, title: str, body: str) -> bool:
        """A Windows toast through the tray icon. False (logged) when the tray is not running."""
        try:
            if self.icon is None or not self.alive:
                logger.warning("[DesktopApp] Notify: the tray icon is not running, so Windows cannot show \"%s\".", title)
                return False
            self.icon.notify(str(body)[:250], str(title)[:60])
            logger.info("[DesktopApp] Notify: Windows notification sent - \"%s\" / \"%s\".", title[:60], str(body)[:80])
            return True
        except Exception as exc:
            logger.warning("[DesktopApp] Notify: could not show \"%s\": %s", title, exc)
            return False

    def set_image(self, icon_id: str, png=None) -> None:
        try:
            if self.icon is not None and self.alive:
                self.icon.icon = self._image(icon_id, png)
                logger.info("[DesktopApp] Tray: icon picture changed to %r.", icon_id)
        except Exception as exc:
            logger.warning("[DesktopApp] Tray: could not change the picture: %s", exc)

    def show(self) -> None:
        try:
            if _main_window is not None:
                _main_window.show()
                _main_window.restore()
                logger.info("[DesktopApp] Tray: window shown.")
        except Exception as exc:
            logger.warning("[DesktopApp] Tray: could not show the window: %s", exc)

    def hide_window(self) -> None:
        try:
            _main_window.hide()
            logger.info("[DesktopApp] Tray: window hidden (tray mode ON, billing=%s).", self.pod_billing)
            if self.pod_billing and self.icon is not None:
                what = f"{self.pod_count} pods are" if self.pod_count > 1 else "a pod is"
                self.icon.notify(f"Comfy is still running in the tray \u2014 {what} billing. "
                                 "Quit from the tray icon to stop everything.", "Comfy is still running")
        except Exception as exc:
            logger.warning("[DesktopApp] Tray: hide failed (%s) - showing the window instead.", exc)
            self.show()

    def stop_pod(self) -> None:
        def _go():
            try:
                import httpx
                r = httpx.post(f"{_API_BASE}/api/pod/terminate", timeout=60.0)
                logger.info("[DesktopApp] Tray: 'Stop the pod now' -> terminate returned HTTP %d.", r.status_code)
                reply = r.json() if r.status_code == 200 else {}
                logger.info("[DesktopApp] Tray: sessions stopped: %s.", reply.get("stopped") or "none")
                if reply.get("errors") or r.status_code != 200:
                    logger.warning("[DesktopApp] Tray: stopping pods FAILED: %s", reply.get("errors") or f"HTTP {r.status_code}")
                    self.notify("Comfy", "A pod may still be running. Open Comfy and check.")
            except Exception as exc:
                logger.warning("[DesktopApp] Tray: stop-pod request failed: %s", exc)
        threading.Thread(target=_go, daemon=True).start()

    def quit(self) -> None:
        """Same exit path as closing the window: destroy -> webview.start returns -> main() cleans up."""
        logger.info("[DesktopApp] Tray: 'Quit Comfy' chosen - taking the normal exit path.")
        self.quitting = True
        try:
            if self.icon is not None:
                self.icon.stop()
        except Exception:
            pass
        try:
            _main_window.destroy()
        except Exception as exc:
            logger.warning("[DesktopApp] Tray: window.destroy failed (%s) - running the exit cleanup directly.", exc)
            _shutdown_cleanup()
            os._exit(0)


_TRAY = _Tray()


def _tray_pods_text(live, describe) -> tuple[str, bool, int]:
    """(text, billing, pod count) for the tray from GET /api/pod/live (every session's pod)."""
    if not isinstance(live, dict) or not isinstance(live.get("pods"), list):
        return (*describe(None), 0)
    pods = [p for p in live["pods"] if p.get("pod_id") or str(p.get("status") or "offline") != "offline"]
    if len(pods) < 2:
        return (*describe(pods[0] if pods else {"status": "offline"}), len(pods))
    cost = 0.0
    for p in pods:
        try:
            cost += float(p.get("estimated_cost") or 0.0)
        except (TypeError, ValueError):
            pass
    text = f"{len(pods)} pods \u00b7 ${cost:.2f} so far"
    if any(p.get("status") == "error" for p in pods):
        text += " - one has an error, check the app"
    return text, any(describe(p)[1] for p in pods), len(pods)


def _tray_set_image(icon_id: str, png=None) -> None:
    _TRAY.set_image(icon_id, png)


def _on_window_closing():
    """pywebview 'closing' handler: tray mode ON -> hide instead of exit (returning False cancels)."""
    try:
        if _TRAY.quitting:
            return True
        from backend.app_icon import tray_mode_enabled
        if tray_mode_enabled() and _TRAY.alive:
            _TRAY.hide_window()
            return False
        logger.info("[DesktopApp] Tray: window closing - tray mode %s, tray alive=%s -> exiting normally.",
                    "ON" if tray_mode_enabled() else "OFF", _TRAY.alive)
    except Exception as exc:
        logger.warning("[DesktopApp] Tray: closing handler failed (%s) - exiting normally.", exc)
    return True


def _tray_mode_hook(enabled: bool) -> dict:
    logger.info("[DesktopApp] Tray: tray mode switched %s (tray icon alive=%s).", "ON" if enabled else "OFF", _TRAY.alive)
    return {"ok": True, "tray_alive": _TRAY.alive}


def _startup_shell_work() -> None:
    """At every startup: apply the saved icon (window waits for the window to appear)."""
    try:
        from backend.app_icon import current_icon_id, resolve_icon_files
        icon_id = current_icon_id()
        ico, png, tinted = resolve_icon_files(icon_id)
        logger.info("[DesktopApp] App icon: applying saved choice %r at startup (accent-tinted: %s).", icon_id, tinted)
        _apply_app_icon(icon_id, ico, png, refresh_cache=True, wait_for_window_s=30.0)
        time.sleep(4.0)   # pywebview may set its own icon just after showing - set ours again
        _set_window_icon(_stable_icon_file(), wait_s=0.0)
    except Exception as exc:
        logger.warning("[DesktopApp] App icon: startup apply failed: %s", exc)


def _shutdown_cleanup() -> None:
    """Window closed / Quit chosen - enforce $0.00 idle cost, then back up the data files."""
    _closed_clean = _terminate_pod_on_exit()
    # SESSION MARKER (2026-12-23): remove the "session open" marker only when the failsafe really ended
    # every pod; otherwise it stays and the next start sweeps the account.
    try:
        from backend import pod_watchdog
        if _closed_clean:
            pod_watchdog.clear_marker()
            logger.info("[DesktopApp] Clean close: session marker removed.")
        else:
            logger.warning("[DesktopApp] The exit failsafe did not confirm every pod ended - the session marker stays so the next start sweeps the account.")
    except Exception as exc:
        logger.warning("[DesktopApp] Could not update the session marker on close: %s", exc)

    try:
        from backend.nano_banana_browser import close_nano_banana_browser
        close_nano_banana_browser()
    except Exception as exc:
        logger.warning("[DesktopApp] Could not close Nano Banana browser on close: %s", exc)

    # Back up the user's live data files (recipes, tracking, registry) so a
    # lost/corrupt file never costs them their library. Best-effort only.
    try:
        from backend.data_backup import backup_data_files
        backup_data_files()
    except Exception as exc:
        logger.warning("[DesktopApp] Data backup on close failed: %s", exc)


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


# ------------------------------------------------------------------ Alt+Space -> command bar (2026-12-18)

_wndproc_keepalive = {}   # keeps the ctypes callback + old proc alive (a freed callback would crash the app)


def _install_alt_space_hook() -> bool:
    """Alt+Space normally opens the native Windows window menu. For OUR window only, subclass the
    top-level WndProc: swallow the keyboard-triggered system-menu command (WM_SYSCOMMAND, SC_KEYMENU,
    lParam == space) and open the in-app command bar instead. Everything else (Alt alone, other system
    commands, closing, minimise...) goes to the original procedure untouched. Best-effort, never raises."""
    try:
        from ctypes import wintypes
        hwnd = 0
        for _ in range(100):                      # wait up to ~20 s for the window to exist
            hwnd = _find_main_hwnd()
            if hwnd:
                break
            time.sleep(0.2)
        if not hwnd:
            logger.warning("[DesktopApp] Alt+Space: main window not found - the native menu keeps Alt+Space.")
            return False
        user32 = ctypes.windll.user32
        WM_SYSCOMMAND, SC_KEYMENU, GWLP_WNDPROC = 0x0112, 0xF100, -4
        LRESULT = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, ctypes.c_uint, wintypes.WPARAM, wintypes.LPARAM)
        user32.SetWindowLongPtrW.restype = ctypes.c_void_p
        user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
        user32.CallWindowProcW.restype = LRESULT
        user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, ctypes.c_uint, wintypes.WPARAM, wintypes.LPARAM]
        old_holder = {}

        def _open_bar():
            try:
                if _main_window is not None:
                    _main_window.evaluate_js("window.AH && AH.openCommandBar && AH.openCommandBar()")
            except Exception as exc:
                logger.warning("[DesktopApp] Alt+Space: could not open the command bar: %s", exc)

        def _proc(h, msg, wparam, lparam):
            try:
                if msg == WM_SYSCOMMAND and (int(wparam) & 0xFFF0) == SC_KEYMENU and int(lparam) == 0x20:
                    logger.info("[DesktopApp] Alt+Space intercepted: native window menu suppressed, opening the command bar.")
                    threading.Thread(target=_open_bar, name="alt-space-open", daemon=True).start()
                    return 0
            except Exception:
                pass
            return user32.CallWindowProcW(old_holder["old"], h, msg, wparam, lparam)

        cb = WNDPROC(_proc)
        old = user32.SetWindowLongPtrW(hwnd, GWLP_WNDPROC, ctypes.cast(cb, ctypes.c_void_p))
        if not old:
            logger.warning("[DesktopApp] Alt+Space: could not subclass the window (error %s) - the native menu keeps Alt+Space.", ctypes.GetLastError())
            return False
        old_holder["old"] = old
        _wndproc_keepalive.update({"cb": cb, "old": old, "hwnd": hwnd})
        logger.info("[DesktopApp] Alt+Space: hooked via WndProc subclass on window %s (WM_SYSCOMMAND/SC_KEYMENU swallowed).", hwnd)
        return True
    except Exception as exc:
        logger.warning("[DesktopApp] Alt+Space hook failed (the native menu keeps Alt+Space): %s", exc)
        return False


_single_instance_handle = None  # keeps the named mutex alive for the whole life of this process


def _try_take_instance_mutex() -> bool:
    """True if this process now owns the app-wide mutex; False if another copy holds it.

    A failed attempt closes its handle at once, otherwise it would keep the mutex alive
    after the other copy exits and block every later attempt."""
    global _single_instance_handle
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = wintypes.HANDLE
    k32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = k32.CreateMutexW(None, False, "Local\\ComfyRunPodDashboard_SingleInstance")
    err = ctypes.get_last_error()
    if not handle:
        logger.warning("[DesktopApp] Single-instance mutex could not be created (error %s) - continuing without the guard.", err)
        return True
    if err == 183:  # ERROR_ALREADY_EXISTS
        k32.CloseHandle(handle)
        return False
    _single_instance_handle = handle
    return True


def _single_instance_guard() -> bool:
    """SINGLE-COPY GUARD (2026-12-22): returns True when this copy may start.

    If another copy is already running, focus its window and return False so the caller exits
    BEFORE the backend, any pod scan or the exit failsafe exists - a second copy must never
    terminate the first copy's pods. A copy that is still CLOSING (its window is already gone)
    is waited for up to 40 s, so a quick restart still works."""
    try:
        if _try_take_instance_mutex():
            return True
        deadline = time.time() + 40.0
        logged_wait = False
        while True:
            hwnd = _find_main_hwnd()
            if hwnd:
                logger.warning(
                    "[DesktopApp] Another copy of the app is already running - bringing its window to the front "
                    "and exiting without touching pods."
                )
                try:
                    user32 = ctypes.windll.user32
                    if user32.IsIconic(hwnd):
                        _t_sw = time.perf_counter()
                        user32.ShowWindow(hwnd, 9)  # SW_RESTORE (only if minimized; never un-maximize)
                        logger.info("[FlashDiag] ShowWindow(SW_RESTORE) thread=%s elapsed=%.2fms hwnd=0x%x", threading.current_thread().name, (time.perf_counter() - _t_sw) * 1000.0, int(hwnd))
                    _t_fg = time.perf_counter()
                    user32.SetForegroundWindow(hwnd)
                    logger.info("[FlashDiag] SetForegroundWindow thread=%s elapsed=%.2fms hwnd=0x%x", threading.current_thread().name, (time.perf_counter() - _t_fg) * 1000.0, int(hwnd))
                except Exception as exc:
                    logger.warning("[DesktopApp] Could not focus the running copy's window: %s", exc)
                return False
            if time.time() >= deadline:
                logger.warning(
                    "[DesktopApp] Another copy of the app holds the app lock and has no window after 40 s - "
                    "exiting without touching pods."
                )
                return False
            if not logged_wait:
                logger.info("[DesktopApp] Another copy holds the app lock but shows no window (starting or closing) - waiting up to 40 s for it to finish.")
                logged_wait = True
            time.sleep(0.5)
            if _try_take_instance_mutex():
                logger.info("[DesktopApp] The previous copy has finished closing - this copy takes over.")
                return True
    except Exception as exc:
        logger.warning("[DesktopApp] Single-instance guard failed (%s) - continuing without it.", exc)
        return True


def _make_process_failed_hook(window, reload_url: str):
    """Return a `loaded` handler that hooks WebView2's ProcessFailed (the blank-screen crash signal).

    pywebview runs `loaded` handlers on a worker thread, but CoreWebView2 may only be touched on the
    window's UI thread, so the whole attach is posted there with BeginInvoke (does not block start-up).
    Attaches once; if anything is not ready, the next `loaded` retries. Never closes the window or app
    (closing the app terminates the pods)."""
    state = {"done": False, "handler": None, "attach": None, "last_hang_log": 0.0}
    reloads: list = []

    def _on_process_failed(_sender, args):
        try:
            kind = str(args.ProcessFailedKind)
            if kind == "RenderProcessUnresponsive":
                # Raised again every few seconds while the page is busy: log at most twice a minute.
                now = time.monotonic()
                if now - state["last_hang_log"] < 30.0:
                    return
                state["last_hang_log"] = now
            logger.warning(
                "[FlashDiag] WebView2 ProcessFailed: kind=%s reason=%s exit_code=%s",
                kind, getattr(args, "Reason", None), getattr(args, "ExitCode", None),
            )
            if kind == "RenderProcessExited":
                now = time.monotonic()
                reloads[:] = [t for t in reloads if now - t < 60.0]
                if len(reloads) >= 3:
                    logger.warning("[FlashDiag] WebView2 ProcessFailed: reload rate-limit reached (3/60s).")
                    return
                reloads.append(now)
                logger.info("[FlashDiag] WebView2 ProcessFailed: the page process died, auto-reloading dashboard...")
                try:
                    _sender.Reload()
                except Exception as exc:
                    logger.warning("[FlashDiag] WebView2 reload failed (%s), opening the dashboard address again.", exc)
                    _sender.Navigate(reload_url)
            elif kind == "RenderProcessUnresponsive":
                logger.info("[FlashDiag] WebView2 ProcessFailed: the page is not responding. Not reloading (it may recover, and a reload would lose typed text).")
            elif kind == "BrowserProcessExited":
                logger.error("[FlashDiag] WebView2 ProcessFailed: the whole web engine exited, so this window stays blank and a reload cannot work. Restart the app by hand when no pod work is running (closing it terminates the pods).")
            else:
                logger.info("[FlashDiag] WebView2 ProcessFailed: helper process exit (%s). No reload; WebView2 recovers it itself.", kind)
        except Exception as exc:
            logger.warning("[FlashDiag] WebView2 ProcessFailed handler error: %s", exc)

    def _attach_on_ui_thread():
        if state["done"]:
            return
        try:
            core = window.native.webview.CoreWebView2
            if core is None:
                logger.info("[FlashDiag] WebView2 ProcessFailed hook not attached: CoreWebView2 not ready.")
                return
            core.ProcessFailed += _on_process_failed
            state["handler"] = _on_process_failed  # keep a reference for the life of the window
            state["done"] = True
            logger.info("[FlashDiag] WebView2 ProcessFailed hook attached.")
        except Exception as exc:
            logger.warning("[FlashDiag] WebView2 ProcessFailed hook failed: %s", exc)

    def _on_loaded():
        if state["done"]:
            return
        try:
            form = getattr(window, "native", None)
            if form is None:
                logger.info("[FlashDiag] WebView2 ProcessFailed hook not attached: window not ready.")
                return
            from System import Action  # pythonnet; loaded by pywebview by now
            state["attach"] = Action(_attach_on_ui_thread)
            form.BeginInvoke(state["attach"])
        except Exception as exc:
            logger.warning("[FlashDiag] WebView2 ProcessFailed hook could not reach the UI thread: %s", exc)

    return _on_loaded


def main() -> None:
    logger.info("[DesktopApp] Launching Comfy RunPod Dashboard...")
    if not _single_instance_guard():
        return
    _set_app_user_model_id()   # explicit taskbar identity so Windows groups the button with our icon

    # TIME-LOCK STARTUP GATE (user mandate 2026-10-02, Mods_to_make.md line 9):
    # the app is usable ONLY 6:00pm-9:00pm America/Chicago. Check the time
    # (internet first, native clock fallback, fail-open) BEFORE starting the
    # server; if locked, show a locked window and exit without starting anything.
    try:
        import asyncio as _asyncio
        from backend import time_lock
        if not time_lock.LOCK_ENABLED:
            logger.info("[DesktopApp] Time-lock disabled (LOCK_ENABLED=False).")
        else:
            try:
                st = _asyncio.run(_asyncio.wait_for(time_lock.status(force=True), timeout=1.5))
            except _asyncio.TimeoutError:
                logger.warning("[DesktopApp] Time-lock check timed out after 1.5s — using cached status.")
                st = time_lock.cached_status()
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

    # POD GUARD (2026-12-23): a separate process that ends every RunPod pod if THIS app is killed
    # (hard kill, process-tree kill, crash) - the in-app exit failsafe cannot run in those cases.
    # Only here (real app mode): the time-locked window above returned already.
    try:
        from backend import pod_watchdog
        pod_watchdog.launch_from_app()
        logger.info("[DesktopApp] Pod guard launcher started for app PID %d (details are logged as [PodWatchdog]).", os.getpid())
    except Exception as exc:
        logger.warning("[DesktopApp] Could not start the pod guard: %s", exc)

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

    # BUILD STAMP IN THE URL (2026-12-17): a new address per build means WebView2 can
    # never show a cached screen from an older build (seen live: the old app.js ran
    # after a rebuild). The stamp is the exe's (or index.html's) modified time.
    try:
        _stamp_src = Path(sys.executable) if getattr(sys, "frozen", False) else (Path(__file__).resolve().parent / "frontend" / "index.html")
        _build_stamp = str(int(_stamp_src.stat().st_mtime))
    except OSError:
        _build_stamp = "0"
    _target_url = f"http://{APP_HOST}:{APP_PORT}/?build={_build_stamp}"
    _health_url = f"http://{APP_HOST}:{APP_PORT}/api/health"

    def _record_startup_summary() -> None:
        global _STARTUP_RECORDED
        if _STARTUP_RECORDED:
            return
        if "window_shown_s" not in _STARTUP_METRICS or "server_ready_s" not in _STARTUP_METRICS:
            return
        _STARTUP_RECORDED = True
        try:
            import json
            from datetime import datetime, timezone
            window_shown_s = _STARTUP_METRICS["window_shown_s"]
            imports_s = _STARTUP_METRICS.get("imports_s", 0.0)
            server_ready_s = _STARTUP_METRICS["server_ready_s"]
            total_s = max(window_shown_s, server_ready_s)
            logger.info(
                "[DesktopApp] Startup summary: total=%.2fs (imports=%.2fs, server_ready=%.2fs, window_shown=%.2fs)",
                total_s,
                imports_s,
                server_ready_s,
                window_shown_s,
            )
            entry = {
                "timestamp_local": datetime.now().astimezone().isoformat(timespec="seconds"),
                "timestamp_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "frozen": bool(getattr(sys, "frozen", False)),
                "total_s": total_s,
                "imports_s": imports_s,
                "server_ready_s": server_ready_s,
                "window_shown_s": window_shown_s,
            }
            timings_path = LOG_PATH.parent / "startup_timings.jsonl"
            with timings_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")
        except Exception as exc:
            logger.warning("[DesktopApp] Could not record startup timing: %s", exc)

    _nav_lock = threading.Lock()
    _nav_state = {"server_ready": False, "splash_loaded": False, "navigated": False}

    def _maybe_navigate_to_dashboard() -> None:
        with _nav_lock:
            if _nav_state["navigated"] or not (_nav_state["server_ready"] and _nav_state["splash_loaded"]):
                return
            win = _main_window
            if win is None:
                return
            _nav_state["navigated"] = True
        try:
            logger.info("[DesktopApp] Server ready & splash loaded — navigating to %s", _target_url)
            win.load_url(_target_url)
        except Exception as exc:
            logger.error("[DesktopApp] Failed to navigate window to %s: %s", _target_url, exc)

    def _watch_server_ready() -> None:
        if not _wait_for_server(APP_HOST, APP_PORT, timeout=30.0):
            logger.error("[DesktopApp] Backend failed to start within 30 seconds — see log lines above.")
            return
        _STARTUP_METRICS["server_ready_s"] = round(time.perf_counter() - _PROCESS_START_PERF, 3)
        logger.info("[DesktopApp] Backend is up in %.2fs.", _STARTUP_METRICS["server_ready_s"])
        _record_startup_summary()
        with _nav_lock:
            _nav_state["server_ready"] = True
        _maybe_navigate_to_dashboard()

    threading.Thread(target=_watch_server_ready, name="server-ready-watch", daemon=True).start()

    logger.info("[DesktopApp] Opening the native window immediately (maximized), screen build stamp %s...", _build_stamp)
    global _main_window
    _splash_html = """<!doctype html>
<html>
<head><meta charset="utf-8"><style>
html,body{margin:0;height:100%;background:#0b0d12;color:#cbd5e1;font-family:system-ui,-apple-system,sans-serif;display:flex;align-items:center;justify-content:center;}
.box{text-align:center;font-size:14px;opacity:0.85;}
</style></head>
<body><div class="box">Starting Comfy RunPod Dashboard…</div></body></html>"""
    _main_window = webview.create_window(
        APP_WINDOW_TITLE,
        html=_splash_html,
        width=1360,
        height=860,
        min_size=(1000, 640),
        maximized=True,
        js_api=AppApi(),
    )
    # App icon + tray hooks (2026-12-17). Every step is best-effort and logged; a failure
    # here must never stop the window from opening or the exit failsafe from running.
    try:
        from backend.app_icon import set_icon_applier, set_tray_hook
        set_icon_applier(_apply_app_icon)
        set_tray_hook(_tray_mode_hook)
        _main_window.events.closing += _on_window_closing
        threading.Thread(target=_startup_shell_work, name="app-icon-startup", daemon=True).start()
        threading.Thread(target=_TRAY.start, name="tray-start", daemon=True).start()
        threading.Thread(target=_install_alt_space_hook, name="alt-space-hook", daemon=True).start()
    except Exception as exc:
        logger.warning("[DesktopApp] App icon/tray setup failed (the app runs without them): %s", exc)

    # Hook WebView2 ProcessFailed to log renderer crashes and auto-reload (rate-limited)
    try:
        _main_window.events.loaded += _make_process_failed_hook(_main_window, f"http://{APP_HOST}:{APP_PORT}/?build={_build_stamp}")
    except Exception as exc:
        logger.warning("[FlashDiag] Could not subscribe to loaded for ProcessFailed hook: %s", exc)

    # Record startup timing once when the initial window finishes loading.
    def _on_first_loaded() -> None:
        if "window_shown_s" in _STARTUP_METRICS:
            return
        _STARTUP_METRICS["window_shown_s"] = round(time.perf_counter() - _PROCESS_START_PERF, 3)
        _record_startup_summary()
        with _nav_lock:
            _nav_state["splash_loaded"] = True
        _maybe_navigate_to_dashboard()

    try:
        _main_window.events.loaded += _on_first_loaded
    except Exception as exc:
        logger.warning("[DesktopApp] Could not subscribe to loaded for startup timing: %s", exc)

    # Prevent WebView2 from throttling hidden/background Gemini worker windows
    os.environ.setdefault(
        "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS",
        "--disable-background-timer-throttling --disable-renderer-backgrounding --disable-backgrounding-occluded-windows",
    )

    # Blocks until every window is closed. private_mode=False keeps cookies and
    # localStorage (e.g. the viewer's "Hide strip" preference) across restarts.
    webview.start(private_mode=False, storage_path=str(WEBVIEW_DATA_DIR))

    # Window closed (or Quit chosen from the tray) — stop the tray icon, then the SAME exit path as always.
    _TRAY.quitting = True
    try:
        if _TRAY.icon is not None:
            _TRAY.icon.stop()
    except Exception:
        pass
    _shutdown_cleanup()


if __name__ == "__main__":
    main()

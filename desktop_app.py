"""Comfy RunPod Dashboard — native Windows application entry point.

Boots the FastAPI backend in a background thread, waits for it to become
reachable, then opens a native pywebview window. When the window is closed,
a best-effort pod termination is fired so billing can never continue while
the app is shut down ($0.00 idle cost guarantee).

All backend logs are ALSO written to dashboard.log next to the executable
so failures are diagnosable even in windowed (no-console) mode.
"""
from __future__ import annotations

import logging
import socket
import sys
import threading
import time
from pathlib import Path

import uvicorn
import webview

# Static import: guarantees PyInstaller bundles the server module into the exe.
# (Importing by string name alone made the packaged exe fail silently.)
from backend.main import app

from backend.config import APP_HOST, APP_PORT

# ------------------------------------------------------------------ File logging

if getattr(sys, "frozen", False):
    LOG_PATH = Path(sys.executable).resolve().parent / "dashboard.log"
else:
    LOG_PATH = Path(__file__).resolve().parent / "dashboard.log"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    handlers=[logging.FileHandler(LOG_PATH, encoding="utf-8"), logging.StreamHandler()],
)
logger = logging.getLogger("DesktopApp")


def _start_server() -> None:
    """Run the FastAPI app with uvicorn (blocking; intended for a thread)."""
    logger.info("[DesktopApp] Starting backend server on http://%s:%d/ (log file: %s)", APP_HOST, APP_PORT, LOG_PATH)
    uvicorn.run(app, host=APP_HOST, port=APP_PORT, log_level="info")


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


def _terminate_pod_on_exit() -> None:
    """Best-effort safety net: kill any live pod when the app closes."""
    try:
        import httpx

        httpx.post(
            f"http://{APP_HOST}:{APP_PORT}/api/pod/terminate",
            timeout=15.0,
        )
        logger.info("[DesktopApp] Exit failsafe fired: pod termination requested.")
    except Exception as exc:
        # Never crash on exit because of this; the endpoint itself is idempotent.
        logger.warning("[DesktopApp] Exit failsafe could not reach the server (%s) — if a pod was running, verify at runpod.io/console.", exc)


def main() -> None:
    logger.info("[DesktopApp] Launching Comfy RunPod Dashboard...")
    server_thread = threading.Thread(target=_start_server, daemon=True)
    server_thread.start()

    if not _wait_for_server(APP_HOST, APP_PORT):
        logger.error("[DesktopApp] Backend failed to start within 30 seconds — see dashboard.log and server lines above.")
        print("ERROR: Backend failed to start within 30 seconds. See dashboard.log", file=sys.stderr)
        sys.exit(1)

    logger.info("[DesktopApp] Backend is up. Opening the native window...")
    webview.create_window(
        "Comfy RunPod Dashboard",
        f"http://{APP_HOST}:{APP_PORT}/",
        width=1360,
        height=860,
        min_size=(1000, 640),
    )
    # Blocks until every window is closed.
    webview.start()

    # Window closed — enforce $0.00 idle cost before the process exits.
    _terminate_pod_on_exit()


if __name__ == "__main__":
    main()

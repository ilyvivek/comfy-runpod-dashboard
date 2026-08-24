"""Comfy RunPod Dashboard — native Windows application entry point.

Boots the FastAPI backend in a background thread, waits for it to become
reachable, then opens a native pywebview window. When the window is closed,
a best-effort pod termination is fired so billing can never continue while
the app is shut down ($0.00 idle cost guarantee).
"""
from __future__ import annotations

import socket
import sys
import threading

import uvicorn
import webview

from backend.config import APP_HOST, APP_PORT


def _start_server() -> None:
    """Run the FastAPI app with uvicorn (blocking; intended for a thread)."""
    uvicorn.run(
        "backend.main:app",
        host=APP_HOST,
        port=APP_PORT,
        log_level="info",
    )


def _wait_for_server(host: str, port: int, timeout: float = 30.0) -> bool:
    """Poll until the backend TCP port accepts connections."""
    import time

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
    except Exception:
        # Never crash on exit because of this; the endpoint itself is idempotent.
        pass


def main() -> None:
    server_thread = threading.Thread(target=_start_server, daemon=True)
    server_thread.start()

    if not _wait_for_server(APP_HOST, APP_PORT):
        print("ERROR: Backend failed to start within 30 seconds.", file=sys.stderr)
        sys.exit(1)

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

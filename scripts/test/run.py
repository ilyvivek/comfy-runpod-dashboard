#!/usr/bin/env python
"""Comfy RunPod Dashboard Test Harness entry point.

Usage:
  .\\venv\\Scripts\\python.exe scripts\\test\\run.py [test-name ...]

With no args: runs every test case in scripts/test/cases/.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import atexit  # noqa: E402
import signal  # noqa: E402

import harness  # noqa: E402
from harness import main  # noqa: E402


def _pod_guard_exit() -> None:
    """POD-LEAK GUARD (2026-12-23): if the harness stops while it still has an app running (Ctrl+C,
    Ctrl+Break, window closed, a crash), end every pod through the app before leaving."""
    os.environ["CRD_HARNESS_END_OF_RUN"] = "1"   # from here on, kill-all paths really delete (parked pods included)
    try:
        if getattr(harness, "APP_SPAWNED", False):
            print("[harness] Pod guard: the harness is stopping while its app is still running - terminating all pods first.", flush=True)
            harness.APP_SPAWNED = False
            harness.terminate_all_before_kill()
    except Exception as exc:  # never raise while exiting
        print(f"[harness] Pod guard: exit cleanup failed ({exc}).", flush=True)


def _pod_guard_signal(signum, _frame) -> None:
    _pod_guard_exit()
    raise SystemExit(130)


atexit.register(_pod_guard_exit)
for _sig in ("SIGINT", "SIGBREAK", "SIGTERM"):
    if hasattr(signal, _sig):
        try:
            signal.signal(getattr(signal, _sig), _pod_guard_signal)
        except Exception:
            pass

if __name__ == "__main__":
    _rc = main()
    os.environ["CRD_HARNESS_END_OF_RUN"] = "1"   # END OF RUN: the app's terminate-all (inside main / the exit guard) deletes parked pods too
    sys.exit(_rc)
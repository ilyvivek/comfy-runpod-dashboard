#!/usr/bin/env python
"""Comfy RunPod Dashboard Test Harness entry point.

Usage:
  .\\venv\\Scripts\\python.exe scripts\\test\\run.py [test-name ...]

With no args: runs every test case in scripts/test/cases/.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from harness import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
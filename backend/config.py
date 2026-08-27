"""Central configuration loaded from the project-root .env file."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

# Project root: next to the .exe when frozen (PyInstaller), else parent of backend/.
# This makes .env and outputs/ live beside the executable, not in the temp
# extraction folder that PyInstaller creates at runtime.
if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")

# --- Secrets (never hardcode; only ever read from environment) ---
# .strip() removes accidental spaces/newlines from copy-pasting keys.
RUNPOD_API_KEY: str = os.getenv("RUNPOD_API_KEY", "").strip()
CIVITAI_API_KEY: str = os.getenv("CIVITAI_API_KEY", "").strip()
HF_TOKEN: str = os.getenv("HF_TOKEN", "").strip()

# --- Read-only web search for the AI assistant (optional) ---
# If set, the assistant uses that search API for read-only lookups; otherwise
# it falls back to DuckDuckGo's HTML endpoint (no key needed). These keys are
# NEVER logged and NEVER sent to the frontend (AGENTS.md rule 15).
BRAVE_API_KEY: str = os.getenv("BRAVE_API_KEY", "").strip()
SERPER_API_KEY: str = os.getenv("SERPER_API_KEY", "").strip()

# --- Local asset storage ---
_raw_output_dir = Path(os.getenv("OUTPUT_DIR", "./outputs"))
OUTPUT_DIR: Path = _raw_output_dir if _raw_output_dir.is_absolute() else (BASE_DIR / _raw_output_dir)

# --- Server ---
APP_HOST: str = os.getenv("APP_HOST", "127.0.0.1")
APP_PORT: int = int(os.getenv("APP_PORT", "8777"))

# --- Idle safety watchdog ---
# Auto-terminate the pod after this many minutes with no generation activity.
# 0 disables the watchdog (NOT recommended — risks leaving a pod billing).
IDLE_TERMINATE_MINUTES: int = int(os.getenv("IDLE_TERMINATE_MINUTES", "15"))

# --- Built-in AI assistant (OpenRouter) ---
# Get a key at https://openrouter.ai/keys — many models have free tiers.
OPENROUTER_API_KEY: str = os.getenv("OPENROUTER_API_KEY", "").strip()
OPENROUTER_MODEL: str = os.getenv("OPENROUTER_MODEL", "google/gemini-2.0-flash-001").strip()

# Ensure output directory exists at import time.
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def missing_secrets() -> list[str]:
    """Return names of required secrets that are not configured."""
    missing = []
    if not RUNPOD_API_KEY:
        missing.append("RUNPOD_API_KEY")
    return missing

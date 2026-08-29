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

# --- Tiered GHCR boot-acceleration image (2026-08-27, user-approved design) ---
# The app can pre-bake ComfyUI + the custom-node packs + the commonly-used
# 1-10 GB models into a PUBLIC GitHub Container Registry image, so a pod skips
# the ~1.5-3 min ComfyUI clone + pip + custom-node install floor at boot.
# GHCR is currently 100% free for public images (verified 2026-08-27).
#
# GHCR_ENABLED: set to "1" to use the baked image when a manifest exists.
# GHCR_USER: the GitHub account/org namespace (e.g. "myuser") -> ghcr.io/<user>/...
# GHCR_IMAGE_PREFIX: prefix for the per-family image names. Each model family
#   gets its own image "<prefix>-<family>:<tag>" (e.g. "comfy-krea2").
# GHCR_TAG: image tag (default "latest").
# GHCR_TOKEN: a GitHub fine-grained PAT with "packages: write" scope. Used ONLY
#   by the build script to push; NEVER baked into an image and NEVER logged.
GHCR_ENABLED: bool = os.getenv("GHCR_ENABLED", "").strip().lower() in ("1", "true", "yes")
GHCR_USER: str = os.getenv("GHCR_USER", "").strip()
GHCR_IMAGE_PREFIX: str = os.getenv("GHCR_IMAGE_PREFIX", "comfy").strip()
GHCR_TAG: str = os.getenv("GHCR_TAG", "latest").strip()
GHCR_TOKEN: str = os.getenv("GHCR_TOKEN", "").strip()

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
OPENROUTER_MODEL: str = os.getenv("OPENROUTER_MODEL", "deepseek/deepseek-v4-flash-0731").strip()

# Ensure output directory exists at import time.
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def missing_secrets() -> list[str]:
    """Return names of required secrets that are not configured."""
    missing = []
    if not RUNPOD_API_KEY:
        missing.append("RUNPOD_API_KEY")
    return missing

"""Automatic backup of the app's live data files on shutdown.

The user's personal data lives in three JSON files NEXT TO THE EXE (frozen) or
in the project root (source):
  - recipe_library.json      — the user's saved generation recipes
  - model_tracking.json      — generation history + feedback
  - custom_node_registry.json — pack-name -> git-URL map

These files are deliberately gitignored (they are personal data, not code, and
can contain private content). But losing them would be painful, so on app close
we copy them into a timestamped folder under `backups/` (also gitignored). This
gives the user a rolling local backup with zero effort and no extra button.

All log messages are prefixed [DataBackup] and written in plain English.
"""
from __future__ import annotations

import logging
import shutil
import sys
import time
from pathlib import Path

logger = logging.getLogger("DataBackup")

BACKUP_DIRNAME = "backups"

# The live data files to back up, in the order they are written.
DATA_FILENAMES = (
    "recipe_library.json",
    "model_tracking.json",
    "custom_node_registry.json",
)


def _data_dir() -> Path:
    """The folder where the live data files live (next to the exe or project root)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def backup_data_files() -> Path | None:
    """Copy the live data files into a timestamped backups/ folder.

    Returns the backup folder path on success, or None if nothing was backed up
    (e.g. no data files exist yet). Never raises — a backup failure must not
    crash the app on close.
    """
    data_dir = _data_dir()
    backup_root = data_dir / BACKUP_DIRNAME
    stamp = time.strftime("%Y%m%d_%H%M%S")
    dest_dir = backup_root / stamp

    copied = 0
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
        for name in DATA_FILENAMES:
            src = data_dir / name
            if not src.exists():
                logger.info("[DataBackup] Skipping %s — not present yet.", name)
                continue
            shutil.copy2(src, dest_dir / name)
            copied += 1
            logger.info("[DataBackup] Backed up %s (%.1f KB) -> %s", name, src.stat().st_size / 1024, dest_dir / name)
    except OSError as exc:
        logger.error("[DataBackup] Backup FAILED: %s (your data files are untouched — this is only a copy).", exc)
        return None

    if copied == 0:
        logger.info("[DataBackup] No data files to back up yet — skipping.")
        return None

    logger.info("[DataBackup] Backup complete: %d file(s) copied to %s.", copied, dest_dir)
    return dest_dir

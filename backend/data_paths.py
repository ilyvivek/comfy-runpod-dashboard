"""ONE store location for every local data file (user mandate 2026-09-25).

The user mandate: "all local information is unified with only one store
location. There should be no duplicated information (like models, user
preferences, etc.) on my computer."

The app's ONE data store is the folder the PACKAGED EXE lives in
(`dist/` in this project). Every data module (recipe library, model
tracking, GPU stats/preferences/cooldowns, stall history, blacklist,
experiments, visual taste, listeners, node registry, image manifest,
backups, pod-log archives) resolves its files through THIS helper:

- Frozen (the packaged exe): next to the exe — unchanged behavior.
- Source (dev runs, test scripts): `<project root>/dist/` — the SAME
  folder the exe uses. Before this module, source mode wrote data files
  into the PROJECT ROOT, creating silent duplicates of the exe's real
  store (seen live 2026-09-25: a URL fix applied from source landed in
  the root recipe_library.json while the exe kept reading the dead URL
  from dist/recipe_library.json).

All log messages are prefixed [DataPaths] and written in plain English.
"""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

logger = logging.getLogger("DataPaths")


def data_dir() -> Path:
    """The ONE folder where every live data file lives.

    Frozen: the exe's own folder. Source: CRD_DATA_DIR if set, else the
    project's dist/ folder (the exe's home), so dev runs and test scripts
    touch the SAME store the packaged app uses — never a duplicate.
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    _override = os.environ.get("CRD_DATA_DIR", "").strip()
    if _override:
        return Path(_override).resolve()
    return Path(__file__).resolve().parent.parent / "dist"


def data_file(filename: str) -> Path:
    """Path to one data file inside the ONE store folder."""
    return data_dir() / filename

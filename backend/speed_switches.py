"""ComfyUI speed switches (2026-12-23, long-form video speed).

Four on/off switches, all ON by default, stored in data_file('speed_switches.json'):
  fp8_fast        -> ComfyUI `--fast fp8_matrix_mult`
  diffusion_graphs-> ComfyUI `--fast diffusion_graphs`
  autotune        -> ComfyUI `--fast autotune`
  fast_disk       -> ComfyUI `--fast-disk`
The values are only REQUESTED here; the pod's bootstrap checks each one against the installed
ComfyUI's comfy/cli_args.py and drops (with a warning) any it does not know, so ComfyUI can never
fail to start because of a flag.
"""
from __future__ import annotations

import json
import logging
from typing import Any

logger = logging.getLogger("PodManager")

DEFAULTS: dict[str, bool] = {
    "fp8_fast": True,
    "diffusion_graphs": True,
    "autotune": True,
    "fast_disk": True,
}
# switch key -> value passed after `--fast`
FAST_VALUES: dict[str, str] = {
    "fp8_fast": "fp8_matrix_mult",
    "diffusion_graphs": "diffusion_graphs",
    "autotune": "autotune",
}


def load_speed_switches() -> dict[str, bool]:
    """Current switches (defaults all on; a missing or unreadable file means defaults)."""
    out = dict(DEFAULTS)
    try:
        from backend.data_paths import data_file
        path = data_file("speed_switches.json")
        if path.exists():
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for k in DEFAULTS:
                    if k in raw:
                        out[k] = bool(raw[k])
    except Exception as exc:
        logger.warning("[PodManager] Could not load speed_switches.json (%s) - using defaults (all on).", exc)
    return out


def save_speed_switches(patch: dict[str, Any]) -> dict[str, bool]:
    """Merge the given on/off values into the saved switches, persist, and return the result."""
    cur = load_speed_switches()
    for k in DEFAULTS:
        if patch.get(k) is not None:
            cur[k] = bool(patch[k])
    try:
        from backend.data_paths import data_file
        path = data_file("speed_switches.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cur, indent=2), encoding="utf-8")
    except Exception as exc:
        logger.warning("[PodManager] Could not save speed_switches.json: %s", exc)
    logger.info("[PodManager] ComfyUI speed switches saved: %s", cur)
    return cur

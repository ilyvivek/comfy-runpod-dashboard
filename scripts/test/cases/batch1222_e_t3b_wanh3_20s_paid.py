"""CASES: batch1222_e_t3b_wanh3_20s_paid

PAID (own run, ONE pod session). T3b WanH3 HYBRID 20 s (explicit): pieces 2+ pseudo-hybrid, FULL-size render (2048x1152), no upscaler, H3 sound.
Prompt(s): scripts/test/results/b1222_prompts.json keys wanh3 (explicit, not committed).
Every case asserts from the pod/app log + ffmpeg on every piece and the final: s/step and total render time (-> timing.txt speed notes),
render canvas vs final canvas (full size, no upscaler: FAIL if an upscaler stage appears), render fps vs final fps (interpolated), joins (frames at every join),
distinct seeds, sound present + in sync, Outputs card + gallery, screenshots at every step.
Needs: CRD_TEST_CASE_TIMEOUT_S=3600 CRD_TEST_CHECK_TIMEOUT_S=2400
Run:  .\\venv\\Scripts\\python.exe -u scripts\\test\\run.py batch1222_e_t3b_wanh3_20s_paid
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import lf1222 as lf  # noqa: E402

name = "batch1222_e_t3b_wanh3_20s_paid"
LABEL = "batch1222_e_"
KEY = "b1222e"
needs_app = True
case_timeout_s = 3600   # own caps: no manual CRD_TEST_*_TIMEOUT_S env vars needed
check_timeout_s = 2400
retry_once_on_inconclusive = False
allow_boot_rerace = True
SIZES = lf.SIZES


async def setup(harness: dict) -> None:
    await lf.paid_setup(harness, LABEL, KEY)


async def teardown(harness: dict) -> None:
    await lf.paid_teardown(harness, LABEL, KEY)


checks = lf.build_checks(KEY, LABEL, "wanh3", {'min_pieces': 1, 'pseudo_per_piece': False, 'sound': True, 'timeout_s': 3000.0, 'render_canvas': (2048, 1152), 'full_size': True, 'final_fps': 24, 'what': 'T3b WanH3 Hybrid 20 s', 'must_log': [('WanH3 Hybrid graph ready', 'WanH3 graph built'), ('[VideoStitch]', 'piece join')]})

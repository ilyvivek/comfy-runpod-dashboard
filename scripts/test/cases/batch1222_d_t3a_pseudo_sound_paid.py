"""CASES: batch1222_d_t3a_pseudo_sound_paid

PAID (own run, ONE pod session). T3a PSEUDO-HYBRID long film with sound (explicit shower scene): Wan I2V pieces -> RIFE -> H3 refine + sound pass, small render + upscale.
Prompt(s): scripts/test/results/b1222_prompts.json keys pseudo (explicit, not committed).
Every case asserts from the pod/app log + ffmpeg on every piece and the final: s/step and total render time (-> timing.txt speed notes),
render canvas vs final canvas (render small, upscale: FAIL if not upscaled), render fps vs final fps (interpolated), joins (frames at every join),
distinct seeds, sound present + in sync, Outputs card + gallery, screenshots at every step.
Needs: CRD_TEST_CASE_TIMEOUT_S=3600 CRD_TEST_CHECK_TIMEOUT_S=2400
Run:  .\\venv\\Scripts\\python.exe -u scripts\\test\\run.py batch1222_d_t3a_pseudo_sound_paid
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import lf1222 as lf  # noqa: E402

name = "batch1222_d_t3a_pseudo_sound_paid"
LABEL = "batch1222_d_"
KEY = "b1222d"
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


checks = lf.build_checks(KEY, LABEL, "pseudo", {'min_pieces': 2, 'pseudo_per_piece': True, 'sound': True, 'timeout_s': 1700.0, 'render_canvas': (864, 480), 'final_fps': 24, 'expect_seeds': True, 'what': 'T3a pseudo-hybrid with sound', 'must_log': [('[VideoStitch]', 'piece join')]})

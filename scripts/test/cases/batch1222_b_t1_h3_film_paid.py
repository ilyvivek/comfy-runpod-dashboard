"""CASES: batch1222_b_t1_h3_film_paid

PAID (own run, ONE pod session). T1 H3 FILM, the finished app in one run: WHAT-only prompt, long-form card (30 s auto-approve fires once), cast invented by the AI (user has NO saved character), 2 shots, render small + upscale + lower fps + RIFE, sound; then the timeline: open from the card, draft all, finals with the same seeds, re-render one shot, delete shot clips.
Prompt(s): scripts/test/results/b1222_prompts.json keys film (explicit, not committed).
Every case asserts from the pod/app log + ffmpeg on every piece and the final: s/step and total render time (-> timing.txt speed notes),
render canvas vs final canvas (render small, upscale: FAIL if not upscaled), render fps vs final fps (interpolated), joins (frames at every join),
distinct seeds, sound present + in sync, Outputs card + gallery, screenshots at every step.
Needs: CRD_TEST_CASE_TIMEOUT_S=7200 CRD_TEST_CHECK_TIMEOUT_S=3600
Run:  .\\venv\\Scripts\\python.exe -u scripts\\test\\run.py batch1222_b_t1_h3_film_paid
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import lf1222 as lf  # noqa: E402

name = "batch1222_b_t1_h3_film_paid"
LABEL = "batch1222_b_"
KEY = "b1222b"
needs_app = True
case_timeout_s = 7200   # own caps: no manual CRD_TEST_*_TIMEOUT_S env vars needed
check_timeout_s = 3600
retry_once_on_inconclusive = False
allow_boot_rerace = True
SIZES = lf.SIZES


async def setup(harness: dict) -> None:
    await lf.paid_setup(harness, LABEL, KEY)


async def teardown(harness: dict) -> None:
    await lf.paid_teardown(harness, LABEL, KEY)


checks = lf.build_checks(KEY, LABEL, "film", {'expect_card': True, 'expect_cast': True, 'auto_approve_test': True, 'studio': True, 'sound': True, 'min_pieces': 1, 'timeout_s': 3000.0, 'render_canvas': (1344, 768), 'final_fps': 24, 'what': 'T1 H3 film (card auto-approve, cast, small render + upscale, 24 fps, sound, joins)', 'must_log': [('Long-form gate FIRED', 'long-form card gate'), ('[VideoStitch]', 'film join')]})

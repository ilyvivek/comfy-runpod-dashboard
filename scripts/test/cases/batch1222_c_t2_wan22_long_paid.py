"""CASES: batch1222_c_t2_wan22_long_paid

PAID (own run, ONE pod session). T2 WAN 2.2 LONG (about 16 s, explicit, motion LoRA, 1280x704 full size at 16 fps, no upscaler -> RIFE 24 fps), then the follow-up 'make it longer' (early-pod sizing grows).
Prompt(s): scripts/test/results/b1222_prompts.json keys wan, wan2 (explicit, not committed).
Every case asserts from the pod/app log + ffmpeg on every piece and the final: s/step and total render time (-> timing.txt speed notes),
render canvas vs final canvas (full size, no upscaler: FAIL if an upscaler stage appears), render fps vs final fps (interpolated), joins (frames at every join),
distinct seeds, sound present + in sync, Outputs card + gallery, screenshots at every step.
Needs: CRD_TEST_CASE_TIMEOUT_S=5400 CRD_TEST_CHECK_TIMEOUT_S=3000
Run:  .\\venv\\Scripts\\python.exe -u scripts\\test\\run.py batch1222_c_t2_wan22_long_paid
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import lf1222 as lf  # noqa: E402

name = "batch1222_c_t2_wan22_long_paid"
LABEL = "batch1222_c_"
KEY = "b1222c"
needs_app = True
case_timeout_s = 5400   # own caps: no manual CRD_TEST_*_TIMEOUT_S env vars needed
check_timeout_s = 3000
retry_once_on_inconclusive = False
allow_boot_rerace = True
SIZES = lf.SIZES
_state: dict = {}


async def setup(harness: dict) -> None:
    await lf.paid_setup(harness, LABEL, KEY)
    await lf.setup_gpu(harness, LABEL, _state)


async def teardown(harness: dict) -> None:
    await lf.paid_teardown(harness, LABEL, KEY)


checks = lf.build_checks(KEY, LABEL, "wan", {'min_pieces': 2, 'timeout_s': 3000.0, 'render_canvas': (1280, 704), 'full_size': True, 'render_fps': 16, 'final_fps': 24, 'sound': False, 'what': 'T2 Wan 2.2 long video (FULL-size 1280x704, no upscaler, 16 fps -> RIFE 24, joins)', 'follow_up': {'prompt_key': 'wan2', 'what': "'make it longer' (early-pod sizing grows)", 'cfg': {'min_pieces': 2}}, 'must_log': [('[VideoStitch]', 'piece join')]})

"""CASES: batch1222_d_pseudo_sound_paid

PAID (own run, ONE pod session). Long-form FINAL test 2026-12-22: Pseudo-hybrid long film with pseudo_sound (extra H3 sound pass) and 30 s auto-approve.
Prompt: scripts/test/results/b1222_prompts.json key "pseudo" (explicit, not committed).
Needs: CRD_TEST_CASE_TIMEOUT_S=3000 CRD_TEST_CHECK_TIMEOUT_S=1800
Run:  .\\venv\\Scripts\\python.exe -u scripts\\test\\run.py batch1222_d_pseudo_sound_paid
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import lf1222 as lf  # noqa: E402

name = "batch1222_d_pseudo_sound_paid"
LABEL = "batch1222_"
KEY = "b1222d"
needs_app = True
retry_once_on_inconclusive = False
allow_boot_rerace = True
SIZES = lf.SIZES


async def setup(harness: dict) -> None:
    await lf.paid_setup(harness, LABEL, KEY)


async def teardown(harness: dict) -> None:
    await lf.paid_teardown(harness, LABEL, KEY)


checks = lf.build_checks(KEY, LABEL, "pseudo", {'min_pieces': 2, 'pseudo_per_piece': True, 'expect_card': True, 'auto_approve_test': True, 'timeout_s': 1700.0, 'what': 'Pseudo-hybrid long film with sound', 'must_log': [('Pseudo-hybrid', 'pseudo-hybrid graph built')]})

"""CASES: batch1222_b_film_h3_paid

PAID (own run, ONE pod session). Long-form FINAL test 2026-12-22: H3 multi-shot film from chat: script + shot list card (cast, estimate), real cuts, film record, timeline.
Prompt: scripts/test/results/b1222_prompts.json key "film" (explicit, not committed).
Needs: CRD_TEST_CASE_TIMEOUT_S=3000 CRD_TEST_CHECK_TIMEOUT_S=1800
Run:  .\\venv\\Scripts\\python.exe -u scripts\\test\\run.py batch1222_b_film_h3_paid
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import lf1222 as lf  # noqa: E402

name = "batch1222_b_film_h3_paid"
LABEL = "batch1222_"
KEY = "b1222b"
needs_app = True
retry_once_on_inconclusive = False
allow_boot_rerace = True
SIZES = lf.SIZES


async def setup(harness: dict) -> None:
    await lf.paid_setup(harness, LABEL, KEY)


async def teardown(harness: dict) -> None:
    await lf.paid_teardown(harness, LABEL, KEY)


checks = lf.build_checks(KEY, LABEL, "film", {'expect_card': True, 'min_pieces': 1, 'timeout_s': 1700.0, 'what': 'H3 film (script card, cast, shots, joins, film record)', 'must_log': [('[LongForm]', 'long-form plan processing'), ('[VideoStitch]', 'film join')]})

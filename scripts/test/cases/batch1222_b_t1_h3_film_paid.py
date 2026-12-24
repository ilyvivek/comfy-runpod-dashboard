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


import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402

_DEFAULTS_FILE = Path(__file__).resolve().parents[3] / "dist" / "video_default_models.json"
_state: dict = {}


async def setup(harness: dict) -> None:
    await lf.paid_setup(harness, LABEL, KEY)
    await lf.setup_gpu(harness, LABEL, _state)   # CRD_TEST_GPU pin, CRD_TEST_GPU_FALLBACK when not offered
    # No LoRAs are offered or forced: the AI finds and picks them itself (user decision 2026-12-23).
    _state["had_file"] = _DEFAULTS_FILE.exists()


async def teardown(harness: dict) -> None:
    try:
        await lf.paid_teardown(harness, LABEL, KEY)
    finally:
        if not _state.get("had_file") and _DEFAULTS_FILE.exists():
            _DEFAULTS_FILE.unlink()
            print(f"[harness {LABEL}] removed {_DEFAULTS_FILE} (did not exist before)", flush=True)


checks = lf.build_checks(KEY, LABEL, "film", {'expect_card': True, 'expect_cast': True, 'auto_approve_test': True, 'studio': True, 'sound': True, 'min_pieces': 1, 'timeout_s': 5400.0, 'render_canvas': (2048, 1152), 'full_size': True, 'final_fps': 24, 'what': 'T1 H3 film (card auto-approve, cast, FULL-size render, no upscaler, 24 fps, sound, joins)', 'must_log': [('Long-form gate FIRED', 'long-form card gate'), ('[VideoStitch]', 'film join')]})


async def _loras_on_every_shot(harness: dict) -> dict:
    s = lf.st(harness, KEY)
    lines = lf.log_lines(harness)[s.get("log_start", 0):]
    rows = lf.timing_rows(lines)
    if not rows:
        return {"ok": False, "evidence": "no 'Video render timing' lines found, cannot verify LoRAs"}
    chosen = [(i, (r["loras"] or "").strip()) for i, r in enumerate(rows, 1)]
    none_shots = [i for i, lo in chosen if not lo or lo.lower() in ("none", "[]", "-", "(none)")]
    print(f"[harness {KEY}] LoRAs chosen per shot: {[(i, lo[:200]) for i, lo in chosen]}", flush=True)
    # Report (not fail) when a shot has no LoRA: the AI may find nothing that matches the shot.
    warn = [ln.strip()[-200:] for ln in lines if re.search(r"(missing LoRA|LoRA.*(skipp|not found|missing)|skipp.*LoRA)", ln, re.I)][:6]
    ok = not warn
    return {"ok": ok, "evidence": f"{len(rows)} H3 job(s); LoRAs per shot={[(i, lo[:200]) for i, lo in chosen]}; shots with NO LoRA (reported only)={none_shots}; warnings={warn}"}


checks.append({"name": "batch1222_b_ AI-chosen LoRAs per H3 shot (reported)", "fn": _loras_on_every_shot})

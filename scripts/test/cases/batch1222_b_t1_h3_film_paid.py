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

LORAS = ["riding_pose_H3_i2v_v1.0.safetensors", "H3_slop_bounce.safetensors", "H3_Motion_BoosterV2.safetensors",
         "Better NSFW Motion_V1-MMH3.safetensors", "H3\u7535\u5f71\u611fV2.0.safetensors"]
_DEFAULTS_FILE = Path(__file__).resolve().parents[3] / "dist" / "video_default_models.json"
_state: dict = {}


async def setup(harness: dict) -> None:
    await lf.paid_setup(harness, LABEL, KEY)
    page = harness["driver"].page
    # GPU pin (CRD_TEST_GPU, whole-token match so "L40" never picks "L40S"); unavailable -> stop, never auto-pick.
    want = os.getenv("CRD_TEST_GPU", "").strip()
    if want:
        pat = r"(?<![A-Za-z0-9])" + re.escape(want) + r"(?![A-Za-z0-9])"
        labels = await page.evaluate("() => [...document.querySelectorAll('#gpu-select option')].map(o => o.textContent)")
        hit = next((x for x in labels if re.search(pat, x, re.I)), None)
        print(f"[harness {LABEL}] GPU options: {labels}", flush=True)
        if not hit:
            raise RuntimeError(f"GPU '{want}' is not in the dropdown - stopping (no other GPU is picked)")
        await harness["driver"].set_gpu(hit)
        _state["gpu"] = hit
    # H3 default LoRA set: current minimax set + 5 LoRAs at 0.7 (propose then approve, like the AI action does)
    _state["had_file"] = _DEFAULTS_FILE.exists()
    cur = (harness["http_get"]("/api/default-models/video") or {}).get("sets", {}).get("minimax", {}).get("models", [])
    base = [m for m in cur if m.get("type") != "loras"]
    models = base + [{"filename": f, "type": "loras", "strength": 0.7} for f in LORAS]
    r = harness["http_post"]("/api/default-models/propose", {"kind": "video", "model_choice": "minimax", "models": models, "reason": "T1 lora stack"})
    pid = (r.get("proposal") or {}).get("id")
    harness["http_post"](f"/api/default-models/proposals/{pid}/approve", {})
    saved = (harness["http_get"]("/api/default-models/video") or {}).get("sets", {}).get("minimax", {}).get("models", [])
    print(f"[harness {LABEL}] H3 default set saved: {[(m['filename'], m.get('strength')) for m in saved]}", flush=True)
    if sum(1 for m in saved if m.get("type") == "loras") != 5:
        raise RuntimeError("LoRA default set was not saved with 5 LoRAs")


async def teardown(harness: dict) -> None:
    try:
        await lf.paid_teardown(harness, LABEL, KEY)
    finally:
        if not _state.get("had_file") and _DEFAULTS_FILE.exists():
            _DEFAULTS_FILE.unlink()
            print(f"[harness {LABEL}] removed {_DEFAULTS_FILE} (did not exist before)", flush=True)


checks = lf.build_checks(KEY, LABEL, "film", {'expect_card': True, 'expect_cast': True, 'auto_approve_test': True, 'studio': True, 'sound': True, 'min_pieces': 1, 'timeout_s': 3000.0, 'render_canvas': (2048, 1152), 'full_size': True, 'final_fps': 24, 'what': 'T1 H3 film (card auto-approve, cast, FULL-size render, no upscaler, 24 fps, sound, joins)', 'must_log': [('Long-form gate FIRED', 'long-form card gate'), ('[VideoStitch]', 'film join')]})


async def _loras_on_every_shot(harness: dict) -> dict:
    s = lf.st(harness, KEY)
    lines = lf.log_lines(harness)[s.get("log_start", 0):]
    rows = lf.timing_rows(lines)
    if not rows:
        return {"ok": False, "evidence": "no 'Video render timing' lines found, cannot verify LoRAs"}
    probs = []
    for i, r in enumerate(rows, 1):
        missing = [f for f in LORAS if f.rsplit(".", 1)[0] not in r["loras"]]
        if missing:
            probs.append(f"shot {i}: missing {missing} in '{r['loras'][:300]}'")
    warn = [ln.strip()[-200:] for ln in lines if re.search(r"(missing LoRA|LoRA.*(skipp|not found|missing)|skipp.*LoRA)", ln, re.I)][:6]
    ok = not probs and not warn
    return {"ok": ok, "evidence": f"{len(rows)} H3 job(s); all 5 LoRAs on each: {not probs}; problems={probs}; warnings={warn}; rows={[ (r['frames'],r['w'],r['h'],r['steps'],r['secs'],r['gpu'],r['cost']) for r in rows]}"}


checks.append({"name": "batch1222_b_ all 5 LoRAs applied on every H3 shot", "fn": _loras_on_every_shot})

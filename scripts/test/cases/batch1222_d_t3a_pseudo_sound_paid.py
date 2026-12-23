"""CASES: batch1222_d_t3a_pseudo_sound_paid

PAID (own run, ONE pod session). T3a PSEUDO-HYBRID long film with sound (explicit shower scene): Wan I2V pieces -> RIFE -> H3 refine + sound pass, FULL-size render (2048x1152), no upscaler.
Prompt(s): scripts/test/results/b1222_prompts.json keys pseudo (explicit, not committed).
Every case asserts from the pod/app log + ffmpeg on every piece and the final: s/step and total render time (-> timing.txt speed notes),
render canvas vs final canvas (full size, no upscaler: FAIL if an upscaler stage appears), render fps vs final fps (interpolated), joins (frames at every join),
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


import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402

LORAS = ["wan22_i2v_physalign_high_noise.safetensors", "wan22_i2v_physalign_low_noise.safetensors",
         "wan22_i2v_wiggle_redmond_high_noise.safetensors", "wan22_i2v_wiggle_redmond_low_noise.safetensors",
         "NSFW-22-H-e8.safetensors"]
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
    _state["orig_text"] = _DEFAULTS_FILE.read_text(encoding="utf-8") if _DEFAULTS_FILE.exists() else None
    cur = (harness["http_get"]("/api/default-models/video") or {}).get("sets", {}).get("wani2vh3", {}).get("models", [])
    base = [m for m in cur if m.get("type") != "loras"]
    models = base + [{"filename": f, "type": "loras", "strength": 0.7} for f in LORAS]
    r = harness["http_post"]("/api/default-models/propose", {"kind": "video", "model_choice": "wani2vh3", "models": models, "reason": "T3a lora stack"})
    pid = (r.get("proposal") or {}).get("id")
    harness["http_post"](f"/api/default-models/proposals/{pid}/approve", {})
    saved = (harness["http_get"]("/api/default-models/video") or {}).get("sets", {}).get("wani2vh3", {}).get("models", [])
    print(f"[harness {LABEL}] wani2vh3 default set saved: {[(m['filename'], m.get('strength')) for m in saved]}", flush=True)
    if sum(1 for m in saved if m.get("type") == "loras") != len(LORAS):
        raise RuntimeError("LoRA default set was not saved with all LoRAs")


async def teardown(harness: dict) -> None:
    try:
        await lf.paid_teardown(harness, LABEL, KEY)
    finally:
        o = _state.get("orig_text")
        if o is None:
            if _DEFAULTS_FILE.exists():
                _DEFAULTS_FILE.unlink()
        else:
            _DEFAULTS_FILE.write_text(o, encoding="utf-8")
        print(f"[harness {LABEL}] default video set restored", flush=True)


checks = lf.build_checks(KEY, LABEL, "pseudo", {'min_pieces': 2, 'pseudo_per_piece': True, 'sound': True, 'timeout_s': 1700.0, 'render_canvas': (2048, 1152), 'full_size': True, 'final_fps': 24, 'expect_seeds': True, 'what': 'T3a pseudo-hybrid with sound', 'must_log': [('[VideoStitch]', 'piece join')]})

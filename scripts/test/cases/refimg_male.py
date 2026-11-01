"""CASES: refimg_male — put the REAL MAN into a brand-new scene (SPENDS MONEY).

The user's own question: "Can I use my own body in images?" This attaches HIS
clear studio headshot through the real UI, asks the AI for an explicit photo of
one man, and proves the finished image carries his face.

SPENDS MONEY: it launches a GPU pod. The pod is terminated in teardown.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py refimg_male
"""
from __future__ import annotations

import asyncio
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from helpers.app_driver import AppDriver  # noqa: E402
from helpers import refimg_case as rc  # noqa: E402

HEADLESS = os.getenv("CRD_TEST_HEADLESS", "1") in ("1", "true", "yes")
MINUTES = float(os.getenv("CRD_REFIMG_MIN", "9"))

name = "refimg_male"
_log = rc.make_logger(name)

PROMPT = os.getenv(
    "CRD_TEST_PROMPT",
    "Create an explicit photorealistic photograph of one adult man, the man whose face "
    "is attached, standing alone in a bedroom lit by a single warm lamp, shot on a 50mm "
    "lens at eye level, natural skin texture, correct anatomy with exactly two arms and "
    "two legs.",
)


async def setup(harness: dict) -> None:
    driver = AppDriver(
        cdp_port=harness["cdp_port"], app_url=harness["app_url"], headless=HEADLESS,
        log=lambda msg: print(f"[harness {name}] " + msg, flush=True),
    )
    await driver.connect(timeout_s=60.0)
    harness["driver"] = driver
    await asyncio.sleep(1.5)
    await driver.switch_view("chat")
    await driver.open_assistant()
    await rc.shot(harness, "male_01_panel")
    ids = await rc.attach_people(harness, [rc.MALE_FACE_1], _log)
    harness["identities"] = ids
    await rc.shot(harness, "male_02_attached")


async def teardown(harness: dict) -> None:
    await rc.terminate_pod(harness)
    if harness.get("driver"):
        try:
            await asyncio.wait_for(harness["driver"].close(), timeout=15.0)
        except Exception:
            pass


async def _check_boot(harness: dict):
    ok = await harness["driver"].has_selector("#assistant-panel.open", 10.0)
    return {"ok": ok, "evidence": "The AI assistant panel is open." if ok else "The AI panel never opened."}


async def _check_attached(harness: dict):
    ids = harness.get("identities") or []
    ok = len(ids) == 1
    chip = await harness["driver"].reference_chip_text()
    await rc.shot(harness, "male_03_attached_closeup")
    return {
        "ok": ok,
        "evidence": (
            f"One real person is attached as face 1 ({ids}) and the chip reads '{chip}'."
            if ok else
            f"Could not attach the man's photo: identities={ids} chip='{chip}'. "
            "Without it this run would just generate a stranger and 'pass'."
        ),
    }


async def _check_generated(harness: dict):
    # FAIL FAST, NEVER SPEND POD MONEY ON A PLAIN IMAGE: with no identity attached
    # the AI would still generate an ordinary picture of a stranger, the run would
    # cost a pod rental, and the face check would then fail while testing nothing.
    if len(harness.get("identities") or []) != 1:
        return {
            "ok": False,
            "evidence": (
                f"NOT RUN — {len(harness.get('identities') or [])} real person(s) were attached "
                "instead of 1, so a generation here would cost a pod rental to produce an "
                "ordinary picture with a stranger in it. Fix the attach step first."
            ),
        }
    result = await rc.run_generation(harness, PROMPT, _log, minutes=MINUTES)
    harness["result"] = result
    await rc.shot(harness, "male_04_finished")
    return {
        "ok": bool(result.get("ok")),
        "evidence": (
            f"Run {result.get('run_id')} finished with status '{result.get('status')}' and "
            f"produced {result.get('new_names')}."
            if result.get("ok") else
            f"No image was produced. {result.get('error')}"
        ),
    }


async def _check_face_was_placed(harness: dict):
    result = harness.get("result") or {}
    return rc.people_result(result, 1, harness.get("identities") or [])


async def _check_no_extra_limbs(harness: dict):
    """The man must not come out with extra arms (the reason 2 photos were cut)."""
    result = harness.get("result") or {}
    texts = harness["log_watcher"].dump_last(600)
    blob = "\n".join(texts) if isinstance(texts, list) else str(texts)
    # The app itself never sees the pixels; the failure mode is visible in the
    # generated file, so this check confirms the picture EXISTS and that the run
    # completed without a self-correct loop, and flags the visual review.
    loops = blob.count("Self-correcting") + blob.count("self-correct")
    ok = bool(result.get("ok")) and loops == 0
    return {
        "ok": ok,
        "evidence": (
            "The image was produced on the first attempt with no self-correction loop. "
            "EXTRA LIMBS ARE A VISUAL PROPERTY: open the saved file and confirm the man "
            "has exactly two arms and two legs (the source photos were screened for this)."
            if ok else
            f"The AI had to self-correct {loops} time(s) before an image came out, which "
            "usually means the first attempt was malformed."
        ),
    }


checks = [
    {"name": "App boots and the AI panel opens", "fn": _check_boot},
    {"name": "The man's photo is attached as face 1", "fn": _check_attached},
    {"name": "An image is generated", "fn": _check_generated},
    {"name": "His real face was placed into the image", "fn": _check_face_was_placed},
    {"name": "No self-correct loop, and limbs need a visual check", "fn": _check_no_extra_limbs},
]

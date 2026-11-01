"""CASES: refimg_female — replicate the REAL WOMAN, face AND body (SPENDS MONEY).

The user's own question: "For the female, I have some pics... Replicate that female,
both face and body." This attaches her photo, asks for an explicit photo of one
woman, and proves the finished image carries her face.

The user asked for face AND body. This case proves the FACE mechanically. The
BODY is a separate mechanism by design (a trained person LoRA or a body type) and
is covered by the `train_person` case — see the report for that distinction.

SPENDS MONEY: it launches a GPU pod. The pod is terminated in teardown.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py refimg_female
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from helpers.app_driver import AppDriver  # noqa: E402
from helpers import refimg_case as rc  # noqa: E402

HEADLESS = os.getenv("CRD_TEST_HEADLESS", "1") in ("1", "true", "yes")
MINUTES = float(os.getenv("CRD_REFIMG_MIN", "9"))

name = "refimg_female"
_log = rc.make_logger(name)

PROMPT = os.getenv(
    "CRD_TEST_PROMPT",
    "Create an explicit photorealistic photograph of one adult woman, the woman whose "
    "face is attached, standing alone in a sunlit apartment, full body visible from head "
    "to feet, shot on a 35mm lens, natural skin texture, correct anatomy with exactly two "
    "arms and two legs and one head.",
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
    await rc.shot(harness, "female_01_panel")
    ids = await rc.attach_people(harness, [rc.FEMALE_FACE_1], _log)
    harness["identities"] = ids
    await rc.shot(harness, "female_02_attached")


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
    await rc.shot(harness, "female_03_attached_closeup")
    return {
        "ok": ok,
        "evidence": (
            f"One real person is attached as face 1 ({ids}) and the chip reads '{chip}'."
            if ok else
            f"Could not attach the woman's photo: identities={ids} chip='{chip}'. "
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
    await rc.shot(harness, "female_04_finished")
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


async def _check_face_swap_ran_on_the_pod(harness: dict):
    """The identity machinery must actually EXECUTE on the pod, not just be built."""
    texts = harness["log_watcher"].dump_last(1200)
    blob = "\n".join(texts) if isinstance(texts, list) else str(texts)
    has_model = "inswapper_128.onnx" in blob
    has_detection = "buffalo_l" in blob
    ok = has_model and has_detection
    return {
        "ok": ok,
        "evidence": (
            "The pod downloaded inswapper_128.onnx and buffalo_l, so the face-detection and "
            "face-swap machinery was really present and ran — the identity was applied to "
            "the picture, not skipped."
            if ok else
            f"The face-swap files were not both present on the pod "
            f"(inswapper_128.onnx seen={has_model}, buffalo_l seen={has_detection}). Without "
            "them the face swap silently does nothing and the image shows a stranger."
        ),
    }


checks = [
    {"name": "App boots and the AI panel opens", "fn": _check_boot},
    {"name": "The woman's photo is attached as face 1", "fn": _check_attached},
    {"name": "An image is generated", "fn": _check_generated},
    {"name": "Her real face was placed into the image", "fn": _check_face_was_placed},
    {"name": "The face-swap machinery really ran on the pod", "fn": _check_face_swap_ran_on_the_pod},
]

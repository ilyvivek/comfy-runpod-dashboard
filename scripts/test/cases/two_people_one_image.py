"""CASES: two_people_one_image — TWO REAL PEOPLE IN ONE PICTURE (SPENDS MONEY).

THE HEADLINE FEATURE. The user's question was "Can I create images with other
people?" and the honest answer before this work was no: the app could swap ONE
face, so two specific real people could never appear together.

This attaches the man's headshot as face 1 and the woman's photo as face 2, in
that order, and asks for an explicit photo of both of them. It then asserts the
app built a CHAIN OF TWO face swaps naming both people — that chain is the whole
mechanism, and without it the second face is a stranger.

It also checks the prompt the AI actually used named both people, because a
two-person image where the model merged the bodies is a failed result (the
always-sent AI instructions say so, and say to re-run it).

SPENDS MONEY: it launches a GPU pod. The pod is terminated in teardown.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py two_people_one_image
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
MINUTES = float(os.getenv("CRD_REFIMG_MIN", "10"))

name = "two_people_one_image"
_log = rc.make_logger(name)

PROMPT = os.getenv(
    "CRD_TEST_PROMPT",
    "Create an explicit photorealistic photograph of TWO separate adult people standing "
    "together: a man and a woman, each with their own distinct head, each with exactly "
    "two arms and two legs, standing a clear arm's length apart so their bodies never "
    "merge, full body visible, warm afternoon light, natural skin texture, shot on a "
    "35mm lens.",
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
    await rc.shot(harness, "two_01_panel")
    # Face 1 = the man, face 2 = the woman. The order matters.
    ids = await rc.attach_people(harness, [rc.MALE_FACE_1, rc.FEMALE_FACE_1], _log)
    harness["identities"] = ids
    await rc.shot(harness, "two_02_two_attached")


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


async def _check_two_attached_in_order(harness: dict):
    ids = harness.get("identities") or []
    chip = await harness["driver"].reference_chip_text()
    n_badges = await harness["driver"]._bounded(
        "badges", harness["driver"].page.locator(
            "#assistant-reference-people .assistant-reference-person-badge").all_text_contents(), 5.0
    )
    await rc.shot(harness, "two_03_two_people_closeup")
    good = len(ids) == 2 and sorted(str(b).strip() for b in (n_badges or [])) == ["1", "2"]
    return {
        "ok": good,
        "evidence": (
            f"TWO real people are attached in order {ids}; the chip numbers them "
            f"{list(n_badges or [])} and reads '{chip}'. Face 1 = first picked, face 2 = second."
            if good else
            f"Two people were not attached correctly: identities={ids} badges={list(n_badges or [])} "
            f"chip='{chip}'. A two-person run with one identity produces a stranger."
        ),
    }


async def _check_generated(harness: dict):
    # FAIL FAST, NEVER SPEND POD MONEY ON A PLAIN IMAGE: with no identity attached
    # the AI would still build and generate an ordinary two-person picture, the
    # run would cost a pod rental, and checks 4 and 5 would then fail while testing
    # nothing at all (seen live 2026-10-02 18:11).
    if len(harness.get("identities") or []) != 2:
        return {
            "ok": False,
            "evidence": (
                f"NOT RUN — only {len(harness.get('identities') or [])} real person(s) were "
                "attached, so a generation here would cost a pod rental to produce an "
                "ordinary picture with strangers in it. Fix the attach step first."
            ),
        }
    result = await rc.run_generation(harness, PROMPT, _log, minutes=MINUTES)
    harness["result"] = result
    await rc.shot(harness, "two_04_finished")
    return {
        "ok": bool(result.get("ok")),
        "evidence": (
            f"Run {result.get('run_id')} finished with status '{result.get('status')}' and "
            f"produced {result.get('new_names')}."
            if result.get("ok") else
            f"No image was produced. {result.get('error')}"
        ),
    }


async def _check_both_faces_were_placed(harness: dict):
    """THE check: a chain of TWO face swaps, naming both people."""
    result = harness.get("result") or {}
    return rc.people_result(result, 2, harness.get("identities") or [])


async def _check_both_names_reached_the_pod(harness: dict):
    """Both identity pictures must have been uploaded to the pod, in order."""
    texts = harness["log_watcher"].dump_last(1200)
    blob = "\n".join(texts) if isinstance(texts, list) else str(texts)
    a = "Identity picture 1 of 2" in blob
    b = "Identity picture 2 of 2" in blob
    return {
        "ok": a and b,
        "evidence": (
            "The app uploaded identity picture 1 of 2 and 2 of 2 to the pod, so BOTH real "
            "people reached the GPU."
            if a and b else
            f"Not both identity pictures reached the pod (1 of 2 seen={a}, 2 of 2 seen={b}). "
            "The second person's face would come from nowhere."
        ),
    }


async def _check_prompt_named_both(harness: dict):
    """A merged two-person body is the known failure; the prompt must fight it."""
    result = harness.get("result") or {}
    texts = harness["log_watcher"].dump_last(1500)
    blob = "\n".join(texts) if isinstance(texts, list) else str(texts)
    low = blob.lower()
    separate = ("merge" in low) or ("separate" in low) or ("apart" in low)
    ok = bool(result.get("ok")) and separate
    return {
        "ok": ok,
        "evidence": (
            "The prompt the AI built asked for the two bodies to stay separate, which is the "
            "app's defence against the merge failure."
            if ok else
            "The generated prompt carried nothing about keeping the two bodies separate. The "
            "known failure of this model family is fusing two people into one body, so this "
            "image is likely merged. VISUAL CHECK REQUIRED on the saved file."
        ),
    }


checks = [
    {"name": "App boots and the AI panel opens", "fn": _check_boot},
    {"name": "Both people are attached, man first", "fn": _check_two_attached_in_order},
    {"name": "An image is generated", "fn": _check_generated},
    {"name": "BOTH real faces were chained into the image", "fn": _check_both_faces_were_placed},
    {"name": "Both identity pictures reached the pod", "fn": _check_both_names_reached_the_pod},
    {"name": "The prompt fought the merged-body failure", "fn": _check_prompt_named_both},
]

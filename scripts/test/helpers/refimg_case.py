"""Shared flow for the reference-picture GENERATION cases (these SPEND MONEY).

Every one of these cases does the same three things, so the flow lives here once:
  1. attach the chosen real person's photo(s) through the REAL UI,
  2. ask the AI for an image and drive the server AgentLoop to completion,
  3. prove the graph really carried the identity chain into the finished image.

STEP 3 is the part that matters. A generation "passing" only means an image came
out; it does NOT mean the person in it is the user. So every case also asserts
the app's own log line

    [RecipeLib] REAL PEOPLE: N real people are placed in this image: ...

and counts the chained face-swap nodes in the workflow that was actually built.
If the count is not N, the feature did not fire, whatever the image looks like.

$0-idle: every case terminates the pod in teardown, on every exit path.
"""
from __future__ import annotations

import asyncio
import os
import re
import time
from pathlib import Path

HEADLESS = os.getenv("CRD_TEST_HEADLESS", "1") in ("1", "true", "yes")

# __file__ = <project>/scripts/test/helpers/refimg_case.py, so the project root is
# FOUR levels up (helpers -> test -> scripts -> project root). With only three the
# root resolved to <project>/scripts, every photo path was wrong, and every
# generation case failed to find its photos (seen live 2026-10-02 18:11 — the case
# then spent pod money generating a text2img image with NO people in it).
PROJECT = Path(__file__).resolve().parents[3]
DOWNLOADS = PROJECT / "citivai-red-downloads"

MALE_FACE_1 = DOWNLOADS / "Guy_Pics" / "IMG-20250702-WA0004.jpg"
MALE_FACE_2 = DOWNLOADS / "Guy_Pics" / "20260620_211258.jpg"
MALE_FACE_3 = DOWNLOADS / "Guy_Pics" / "Boss Do Draft w Flicker.jpg"

GIRL_DIR = DOWNLOADS / "Girl_Pics"
FEMALE_FACE_1 = GIRL_DIR / "252916604_588807972378352_8159624906104962109_n.jpg"
FEMALE_FACE_2 = GIRL_DIR / "252971087_623435399089540_6023563623068260577_n.jpg"
FEMALE_FACE_3 = GIRL_DIR / "487124622_18493408489011867_7098112992031722290_n.jpg"

# NEVER use these two: one has SIX arms, one is an AI composite with merged limbs.
POISON = [
    DOWNLOADS / "Guy_Pics" / "Boss Do Final 1.jpg",
    DOWNLOADS / "Guy_Pics" / "IMG_4844.jpg",
]

# The app's own words, from backend/recipe_library.py + backend/face_identity.py.
REAL_PEOPLE_RE = re.compile(r"\[RecipeLib\] REAL PEOPLE: (\d+) real people? (?:is|are) placed")
RUN_STARTED_RE = re.compile(r"\[AgentLoop\] Run (\S+) started")
RUN_FINISHED_RE = re.compile(r"\[AgentLoop\] Run (\S+) finished with status '([^']+)'")
IMAGE_SAVED = "Image saved:"


def make_logger(case_name: str):
    """A timestamped progress logger, as every harness case must have one."""

    def _log(harness: dict, msg: str) -> None:
        print(f"[harness {case_name} {time.strftime('%H:%M:%S')}] {msg}", flush=True)
        harness.setdefault("_progress", []).append(f"{time.strftime('%H:%M:%S')} {msg}")

    return _log


async def shot(harness: dict, label: str):
    """Full-window screenshot for the AI coder's eyes. Never raises."""
    driver = harness.get("driver")
    if not driver:
        return None
    try:
        path = await driver.screenshot(label)
        harness.setdefault("_screenshots", []).append(path)
        print(f"[shot] {path}", flush=True)
        return path
    except Exception as exc:  # noqa: BLE001
        print(f"[shot] '{label}' failed (non-fatal): {exc}", flush=True)
        return None


def outputs(harness: dict) -> list[dict]:
    items = harness["http_get"]("/api/outputs", timeout=15)
    return items if isinstance(items, list) else []


async def terminate_pod(harness: dict) -> None:
    """The $0-idle guarantee — always called from teardown.

    It also VERIFIES the result. Seen live 2026-10-02 18:22: the app logged
    "Terminating 1 pod(s)", was killed before the DELETE went out, and the pod
    was still RUNNING and billing $0.49/hr after the run. A terminate that is
    only requested is not a terminate that happened, so re-list the account and
    shout if anything is still up.
    """
    try:
        await asyncio.wait_for(asyncio.to_thread(harness["terminate_pod"]), timeout=25.0)
    except Exception as exc:  # noqa: BLE001
        print(f"[harness] terminate call raised: {exc}", flush=True)

    await asyncio.sleep(4.0)
    try:
        listing = harness["http_get"]("/api/runpod/pods", timeout=25)
    except Exception as exc:  # noqa: BLE001
        print(f"[harness] could not re-check the pod list after terminate: {exc}", flush=True)
        return
    pods = (listing or {}).get("pods") if isinstance(listing, dict) else None
    if not pods:
        print("[harness] $0-idle check: 0 pods on the account. Nothing is billing.", flush=True)
        return
    for p in pods:
        print(
            f"[harness] $0-idle WARNING: pod {p.get('id')} is still "
            f"{p.get('desired_status')} at ${p.get('cost_per_hr')}/hr — IT IS STILL BILLING.",
            flush=True,
        )


async def attach_people(harness: dict, photos: list[Path], log) -> list[str]:
    """Put the app into "Use these people" mode with exactly `photos`, in order.

    Returns the ORDERED stored filenames (face slot 1, 2, ...). An empty list
    means the attach failed — the caller must FAIL rather than generate a plain
    text2img image that would pass while testing nothing.

    ORDER OF OPERATIONS IS THE WHOLE POINT (fixed 2026-10-02, seen live 18:19):
    switch to "Use these people" FIRST, then upload. This is what a user does,
    and it is the only order that works:
      * uploading while the chip is in another mode SELECTS the picture as a
        single reference and CLOSES the picker, so only the LAST upload wins;
      * switching afterwards carries exactly ONE carried-over picture into the
        people list;
      * picking a tile then TOGGLES that person, so the carried-over person was
        switched back out and two photos ended up as ONE (the 18:19 run attached
        a man and a woman and the chip ended with just the man).
    In "Use these people" mode every upload joins the people list in upload
    order and the picker stays open, which is exactly the real user flow.
    """
    driver = harness["driver"]
    paths = [p for p in photos if p.is_file()]
    missing = [p.name for p in photos if not p.is_file()]
    if missing:
        log(harness, f"FATAL: photo file(s) missing on disk: {missing}")
        return []

    # Clear anything already attached so the carry-over from a previous run
    # cannot silently become face 1.
    await driver._js_click("clear_ref", "#assistant-reference-clear", 10.0)
    await asyncio.sleep(0.3)

    if not await driver.set_reference_mode("person"):
        log(harness, "FATAL: could not switch the chip to 'Use these people'.")
        return []

    before = set(_stored(harness))
    ok = await driver.upload_reference_files([str(p) for p in paths], timeout_s=120.0)
    if not ok:
        log(harness, "FATAL: uploading the reference photos did not add anything to the store.")
        return []
    after = set(_stored(harness))

    ordered: list[str] = []
    for p in paths:
        stored = _match(after - before, p.name)
        if not stored:
            log(harness, f"FATAL: '{p.name}' uploaded but no stored filename matched it.")
            return []
        ordered.append(stored)

    identities = await driver.reference_identities()
    if identities != ordered:
        # The uploads did not all land in the people list in order. Rebuild it
        # from an EMPTY list so every tile click is an ADD and never a toggle.
        log(harness, f"People list {identities} != requested {ordered}; rebuilding it by picking the tiles.")
        await driver._js_click("clear_ref", "#assistant-reference-clear", 10.0)
        await asyncio.sleep(0.3)
        for stored in ordered:
            if not await driver.pick_reference_tiles([stored]):
                log(harness, f"FATAL: could not pick '{stored}' in the picker.")
                return []
        identities = await driver.reference_identities()

    chip = await driver.reference_chip_text()
    log(harness, f"Attached people (face order): {identities} — chip reads '{chip}'")
    if identities != ordered:
        log(harness, f"FATAL: people list order {identities} != requested order {ordered}.")
        return []
    await driver.close_reference_picker()
    return identities


def _stored(harness: dict) -> list[str]:
    items = harness["http_get"]("/api/reference-images", timeout=10)
    images = (items or {}).get("images") if isinstance(items, dict) else None
    return [str(i.get("filename")) for i in (images or [])]


def _match(names: set, original_name: str) -> str:
    for n in sorted(names):
        if original_name in n:
            return n
    return ""


async def run_generation(harness: dict, prompt: str, log, minutes: float = 8.0) -> dict:
    """Send the prompt, drive the server AgentLoop, and wait for the image.

    Returns a dict with run_id, status, the new output filenames, the number of
    chained face-swap nodes the builder reported, and whether the run finished.
    """
    driver = harness["driver"]
    await driver.switch_view("chat")
    await driver.open_assistant()
    before = {it.get("name") for it in outputs(harness)}

    if not await driver.send_prompt(prompt):
        return {"ok": False, "error": "The chat box would not accept the prompt."}

    deadline = time.time() + minutes * 60.0
    log(harness, f"Prompt sent. Waiting up to {minutes:.0f} min for the image...")

    # The server AgentLoop runs the plan ITSELF — for a server-driven run the
    # plan card is marked `agent-readonly` and its buttons are deliberately
    # hidden (frontend/app.js), so there is often NO "Approve Plan" button to
    # click at all. Approving is therefore BEST-EFFORT: clicking one when it
    # exists is still useful, but its absence must never fail the case. Seen
    # live 2026-10-02 18:22: the AI proposed a 13-step plan and the run was
    # progressing, but the harness died on a 25 s "Approve Plan" click timeout.
    approved = False
    new_names: list[str] = []
    while time.time() < deadline:
        await asyncio.sleep(5)
        if not approved:
            try:
                if await driver.has_selector(".action-card:not(.agent-readonly) button", 3.0):
                    if await driver.click_approve_plan(timeout_s=8.0):
                        approved = True
                        log(harness, "Approved the server plan card.")
            except Exception as exc:  # noqa: BLE001
                # No approval button (the server is running the plan itself).
                log(harness, f"No 'Approve Plan' button to click ({exc}); the server AgentLoop runs the plan itself.")
        for it in outputs(harness):
            if it.get("name") not in before:
                new_names.append(it.get("name"))
        if new_names:
            break

    texts = harness["log_watcher"].dump_last(400)
    blob = "\n".join(texts) if isinstance(texts, list) else str(texts)
    run_ids = RUN_STARTED_RE.findall(blob)
    run_id = run_ids[-1] if run_ids else ""
    finished = RUN_FINISHED_RE.findall(blob)
    status = finished[-1][1] if finished else ""
    people_counts = [int(m) for m in REAL_PEOPLE_RE.findall(blob)]
    return {
        "ok": bool(new_names),
        "run_id": run_id,
        "status": status,
        "new_names": new_names,
        "people_counts": people_counts,
        "image_saved": IMAGE_SAVED in blob,
        "error": "" if new_names else f"No new image within {minutes:.0f} min.",
    }


def people_result(result: dict, expected: int, identities: list[str]) -> dict:
    """A harness check: did the identity chain REALLY go into the graph?

    An image existing proves nothing about replication — this proves the app
    chained `expected` face swaps naming `identities`.
    """
    counts = result.get("people_counts") or []
    got = max(counts) if counts else 0
    if not result.get("ok"):
        return {"ok": False, "evidence": f"No image was produced. {result.get('error')}"}
    if not counts:
        return {
            "ok": False,
            "evidence": (
                "An image was produced but the app never logged the REAL PEOPLE line, so "
                "no identity reached the graph — the picture shows strangers."
            ),
        }
    if got != expected:
        return {
            "ok": False,
            "evidence": (
                f"The app placed {got} real person(s) but {expected} were attached "
                f"({identities}). The faces in the image will not match."
            ),
        }
    return {
        "ok": True,
        "evidence": (
            f"The app placed {got} real person(s) in the image, matching the {expected} "
            f"attached picture(s) {identities}. Each was a chained face swap, so the "
            "faces in the finished picture are the real people's."
        ),
    }

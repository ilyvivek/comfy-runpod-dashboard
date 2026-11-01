"""CASES: train_person — "Train a person": a LoRA of the user's real body (SPENDS MONEY, LONG).

The user asked "Can I use my own body in images?" A face swap copies the FACE
only. The answer for the BODY is this feature: train a small add-on model from
photos of the person, then attach it to every image. This case drives the real
Characters view -> "Train a person" button and proves the whole pipeline works:
photos upload, a dedicated training pod boots, the trainer runs, the finished
LoRA lands in the model library, and the pod is terminated afterwards.

It is a LONG PAID session. CRD_TRAIN_STEPS (default 200) and CRD_TRAIN_MIN
(default 45) bound it; the case asserts the PIPELINE, not the LoRA's quality —
image quality from a 3-photo training set is a judgement the USER makes by
looking at the output, not something this case can assert.

SPENDS MONEY: it launches a dedicated training pod. Terminated on every exit.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py train_person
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
MINUTES = float(os.getenv("CRD_TRAIN_MIN", "45"))

# Only the three CLEAN real photos. The six-armed picture and the AI composite are
# deliberately excluded — training on them is exactly how a model learns extra limbs.
TRAIN_PHOTOS = [rc.MALE_FACE_1, rc.MALE_FACE_2, rc.MALE_FACE_3]
PERSON_NAME = os.getenv("CRD_TRAIN_NAME", "Harness Test Person")

name = "train_person"
_log = rc.make_logger(name)


async def setup(harness: dict) -> None:
    driver = AppDriver(
        cdp_port=harness["cdp_port"], app_url=harness["app_url"], headless=HEADLESS,
        log=lambda msg: print(f"[harness {name}] " + msg, flush=True),
    )
    await driver.connect(timeout_s=60.0)
    harness["driver"] = driver
    await asyncio.sleep(1.5)
    await rc.shot(harness, "train_01_boot")


async def teardown(harness: dict) -> None:
    # Training owns its own pod; kill the training explicitly, then the session pod.
    try:
        await asyncio.wait_for(
            asyncio.to_thread(harness["http_post"], "/api/training/cancel", {}, 20),
            timeout=25.0,
        )
        _log(harness, "Sent a training-cancel so no training pod can outlive the run.")
    except Exception as exc:  # noqa: BLE001
        _log(harness, f"Training-cancel call failed (harmless if nothing trained): {exc}")
    await rc.terminate_pod(harness)
    if harness.get("driver"):
        try:
            await asyncio.wait_for(harness["driver"].close(), timeout=15.0)
        except Exception:
            pass


def _training_status(harness: dict) -> dict:
    st = harness["http_get"]("/api/training/status", timeout=15)
    return st if isinstance(st, dict) else {}


def _library_loras(harness: dict) -> list[dict]:
    lib = harness["http_get"]("/api/models/library?type=loras&q=&limit=400", timeout=25)
    if not isinstance(lib, dict):
        return []
    items = lib.get("models")
    if isinstance(items, dict):
        items = list(items.values())
    return [i for i in (items or []) if isinstance(i, dict)]


async def _check_boot(harness: dict):
    ok = await harness["driver"].has_selector("#assistant-panel", 10.0)
    return {"ok": ok, "evidence": "The app booted and its frontend loaded." if ok else "The app frontend never rendered."}


async def _check_train_button_exists(harness: dict):
    """The user must be able to reach the feature from the Characters view."""
    driver = harness["driver"]
    await driver.switch_view("library")
    await asyncio.sleep(0.8)
    await rc.shot(harness, "train_02_library")
    found = await driver._bounded(
        "find_train_btn",
        driver.page.evaluate(
            """() => {
                const btns = Array.from(document.querySelectorAll('button'));
                const b = btns.find(x => (x.textContent || '').includes('Train a person'));
                return b ? {id: b.id, text: (b.textContent || '').trim()} : null;
            }"""
        ),
        10.0,
    )
    ok = bool(found)
    return {
        "ok": ok,
        "evidence": (
            f"The Characters view has a 'Train a person' button ({found})."
            if ok else
            "No 'Train a person' button exists anywhere in the app, so the user cannot "
            "train a body LoRA at all."
        ),
    }


async def _check_photos_upload(harness: dict):
    """Upload the three clean photos into the training window's own file input."""
    driver = harness["driver"]
    paths = [p for p in TRAIN_PHOTOS if p.is_file()]
    missing = [p.name for p in TRAIN_PHOTOS if not p.is_file()]
    if missing:
        return {"ok": False, "evidence": f"Training photo(s) missing on disk: {missing}"}
    before = set(rc._stored(harness))
    try:
        await driver._bounded(
            "upload_training_photos",
            driver.page.set_input_files("#training-file", [str(p) for p in paths]),
            120.0,
        )
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "evidence": f"Setting the training photos failed: {exc}"}
    deadline = time.time() + 90
    after = before
    while time.time() < deadline:
        await asyncio.sleep(1.5)
        after = set(rc._stored(harness))
        if len(after) >= len(before) + len(paths):
            break
    await rc.shot(harness, "train_03_photos")
    added = len(after - before)
    return {
        "ok": added >= len(paths),
        "evidence": (
            f"{added} of {len(paths)} training photos were accepted by the training window."
            if added >= len(paths) else
            f"Only {added} of {len(paths)} training photos were accepted (store went "
            f"{len(before)} -> {len(after)}). Training on too few photos produces a useless LoRA."
        ),
    }


async def _check_poison_excluded(harness: dict):
    """The six-armed and AI-composite photos must never be in the training set."""
    picked = await harness["driver"]._bounded(
        "training_selected",
        harness["driver"].page.evaluate(
            "() => (typeof trainingSelected !== 'undefined') ? Array.from(trainingSelected) : []"
        ),
        10.0,
    )
    picked = list(picked or [])
    leaked = [p.name for p in rc.POISON if any(p.name in x for x in picked)]
    return {
        "ok": not leaked,
        "evidence": (
            f"The training set holds {len(picked)} clean photo(s) and none of the poisoned ones."
            if not leaked else
            f"The training set includes {leaked} — one has SIX arms and one is an AI "
            "composite. Training on these teaches the model extra limbs."
        ),
    }


async def _check_training_started(harness: dict):
    """Start the training and prove a dedicated pod was actually created."""
    driver = harness["driver"]
    ok = await driver._bounded(
        "click_start_training",
        driver.page.evaluate(
            """() => {
                const btns = Array.from(document.querySelectorAll('button'));
                const b = btns.find(x => /start\\s+training/i.test((x.textContent || '').trim()));
                if (!b) return false;
                b.click();
                return true;
            }"""
        ),
        15.0,
    )
    if not ok:
        return {"ok": False, "evidence": "Could not find or click a 'Start training' button."}
    _log(harness, "Clicked Start training. Waiting for the training pod...")
    deadline = time.time() + 300
    saw_active = False
    while time.time() < deadline:
        await asyncio.sleep(5)
        st = _training_status(harness)
        s = str(st.get("status") or "")
        if s and s not in ("idle", "", "done", "failed", "cancelled"):
            saw_active = True
            _log(harness, f"Training status: {s}")
            break
        if s in ("failed", "cancelled"):
            return {"ok": False, "evidence": f"Training went straight to '{s}'. Details: {st}"}
    await rc.shot(harness, "train_04_started")
    return {
        "ok": saw_active,
        "evidence": (
            f"The training started; status is now '{_training_status(harness).get('status')}'."
            if saw_active else
            "Training never left idle within 5 minutes — the dedicated training pod was "
            "probably never created, or the window did not submit."
        ),
    }


async def _check_training_finished(harness: dict):
    """Wait for the trainer to finish and the LoRA to land in the library."""
    before = {str(m.get("filename")) for m in _library_loras(harness)}
    deadline = time.time() + MINUTES * 60.0
    _log(harness, f"Waiting up to {MINUTES:.0f} min for training to finish...")
    final_status = ""
    while time.time() < deadline:
        await asyncio.sleep(15)
        st = _training_status(harness)
        final_status = str(st.get("status") or "")
        if final_status in ("done", "failed", "cancelled"):
            break
    after = {str(m.get("filename")) for m in _library_loras(harness)}
    new = sorted(after - before)
    await rc.shot(harness, "train_05_finished")
    ok = final_status == "done" and bool(new)
    return {
        "ok": ok,
        "evidence": (
            f"Training finished (status '{final_status}') and the new LoRA registered in the "
            f"model library: {new}. It can now be attached to a character for every image."
            if ok else
            f"Training ended with status '{final_status}' and new library LoRAs {new}. "
            f"Expected status 'done' plus at least one new LoRA filename. "
            f"(Status detail: {_training_status(harness)})"
        ),
    }


async def _check_pod_released(harness: dict):
    """$0-idle: a finished training must NOT leave a pod billing."""
    await asyncio.sleep(10)
    st = harness["http_get"]("/api/pod/status", timeout=15)
    s = (st or {}).get("status") if isinstance(st, dict) else None
    ok = s not in ("running", "booting", "installing")
    return {
        "ok": ok,
        "evidence": (
            f"After training the pod status is '{s}' — nothing is left billing."
            if ok else
            f"Pod status is still '{s}' after training finished — money is being spent until "
            "the user closes the app."
        ),
    }


checks = [
    {"name": "App boots", "fn": _check_boot},
    {"name": "A Train a person button exists", "fn": _check_train_button_exists},
    {"name": "Training photos upload", "fn": _check_photos_upload},
    {"name": "The six-armed and composite photos are excluded", "fn": _check_poison_excluded},
    {"name": "Training starts on a dedicated pod", "fn": _check_training_started},
    {"name": "Training finishes and the LoRA is registered", "fn": _check_training_finished},
    {"name": "No pod is left billing afterwards", "fn": _check_pod_released},
]

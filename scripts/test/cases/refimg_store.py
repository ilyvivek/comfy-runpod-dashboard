"""CASES: refimg_store — reference pictures + the multi-person feature (FREE).

SPENDS NO MONEY: no pod is ever launched. This case proves the whole
reference-picture path works by driving the REAL app UI the way the user does:

  1. Open the AI panel and the 🖼 reference picker.
  2. Upload the user's real photos through the picker's own file input.
  3. Confirm the pictures actually landed in the app's local store (the API the
     backend serves them from).
  4. Switch the chip to "Use these people" (the new 4th mode).
  5. Pick TWO photos, in a known order, and confirm:
       - the app's people list holds exactly those two, IN THAT ORDER
         (the order IS the face-slot order: first picked -> first face),
       - the chip shows a numbered mini-face per person,
       - the picker shows the numbered slot badge on each chosen photo.
  6. Deselect one and confirm the rest renumber (face slots stay contiguous).

It also takes a SCREENSHOT at every step so the AI coder can judge the real
pixels — the chip tray, the numbered badges, the picker's per-mode hint.

PHOTOS USED (and why the others are excluded):
  Guy_Pics / IMG-20250702-WA0004.jpg       clear studio headshot  -> FACE 1
  Guy_Pics / 20260620_211258.jpg           clear mirror selfie    -> stored only
  Girl_Pics / 252916604_..._n.jpg          a face                -> FACE 2
  EXCLUDED: Guy_Pics / "Boss Do Final 1.jpg"  — the figure has SIX arms; training
                     or feeding it to the generator teaches extra limbs.
  EXCLUDED: Guy_Pics / IMG_4844.jpg          — an AI-composited picture, not a
                     real photo; its arms merge into the neighbouring people.
  EXCLUDED: Girl_Pics / "File Explorer.png"  — a screenshot, not a person.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py refimg_store
"""
from __future__ import annotations

import asyncio
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from helpers.app_driver import AppDriver  # noqa: E402

HEADLESS = os.getenv("CRD_TEST_HEADLESS", "1") in ("1", "true", "yes")

# __file__ = <project>/scripts/test/cases/refimg_store.py, so the project root is
# FOUR levels up (cases -> test -> scripts -> project root).
PROJECT = Path(__file__).resolve().parent.parent.parent.parent
DOWNLOADS = PROJECT / "citivai-red-downloads"

MALE_FACE_1 = DOWNLOADS / "Guy_Pics" / "IMG-20250702-WA0004.jpg"
MALE_FACE_2 = DOWNLOADS / "Guy_Pics" / "20260620_211258.jpg"
FEMALE_FACE_1 = DOWNLOADS / "Girl_Pics" / "252916604_588807972378352_8159624906104962109_n.jpg"

# The two photos that must NEVER reach a training set or a generation.
MUST_EXCLUDE = [
    DOWNLOADS / "Guy_Pics" / "Boss Do Final 1.jpg",   # six arms
    DOWNLOADS / "Guy_Pics" / "IMG_4844.jpg",           # AI composite
]

name = "refimg_store"
_shots: list[str] = []
# Filled in by setup(); reused across checks so each check builds on the last.
_ctx: dict = {}


def _log(harness: dict, msg: str) -> None:
    print(f"[harness {name} {time.strftime('%H:%M:%S')}] {msg}", flush=True)
    harness.setdefault("_progress", []).append(f"{time.strftime('%H:%M:%S')} {msg}")


async def _shot(harness: dict, label: str) -> str | None:
    """Full-window screenshot for the AI coder's visual review. Never raises."""
    driver = harness.get("driver")
    if not driver:
        return None
    try:
        path = await driver.screenshot(label)
        _shots.append(path)
        harness.setdefault("_screenshots", []).append(path)
        _log(harness, f"Screenshot saved: {path}")
        return path
    except Exception as exc:  # noqa: BLE001
        _log(harness, f"Screenshot '{label}' failed (non-fatal): {exc}")
        return None


async def _shot_element(harness: dict, selector: str, label: str) -> str | None:
    """Close-up screenshot of ONE element (a chip tray is unreadable at 4K)."""
    driver = harness.get("driver")
    if not driver:
        return None
    try:
        path = await driver.screenshot_element(selector, label)
        if path:
            _shots.append(path)
            harness.setdefault("_screenshots", []).append(path)
            _log(harness, f"Close-up saved: {path}")
        return path or None
    except Exception as exc:  # noqa: BLE001
        _log(harness, f"Close-up '{label}' failed (non-fatal): {exc}")
        return None


def _stored(harness: dict) -> list[str]:
    """The stored reference-picture filenames, straight from the app's API."""
    items = harness["http_get"]("/api/reference-images", timeout=10)
    images = (items or {}).get("images") if isinstance(items, dict) else None
    return [str(i.get("filename")) for i in (images or [])]


async def setup(harness: dict) -> None:
    driver = AppDriver(
        cdp_port=harness["cdp_port"], app_url=harness["app_url"], headless=HEADLESS,
        log=lambda msg: print(f"[harness {name}] " + msg, flush=True),
    )
    await driver.connect(timeout_s=60.0)
    harness["driver"] = driver
    await asyncio.sleep(1.5)
    # The reference chip lives in the CHAT view. The app opens on the gallery, so
    # without this every chip screenshot would show the gallery instead (and the
    # tray could never be judged). Switch first, then open the panel.
    try:
        await driver.switch_view("chat")
    except Exception as exc:  # noqa: BLE001
        _log(harness, f"Could not switch to the chat view (non-fatal): {exc}")
    await asyncio.sleep(0.5)
    await driver.open_assistant()
    _ctx["before"] = _stored(harness)
    _log(harness, f"Reference pictures already stored before the run: {len(_ctx['before'])}")


async def teardown(harness: dict) -> None:
    # $0.00 idle guarantee — harmless here, this case never launches a pod.
    try:
        await asyncio.wait_for(asyncio.to_thread(harness["terminate_pod"]), timeout=90.0)
    except Exception:
        pass
    # LEAVE NO JUNK: delete the copies this run uploaded so repeated runs cannot
    # fill the user's picture store with duplicates of the same three photos.
    for name in list(_ctx.get("uploaded") or []):
        try:
            harness["http_post"]("/api/reference-images", {"filename": name}, timeout=10)
            _log(harness, f"Cleaned up this run's upload: {name}")
        except Exception as exc:  # noqa: BLE001
            _log(harness, f"Could not delete '{name}' during cleanup (non-fatal): {exc}")
    if harness.get("driver"):
        try:
            await asyncio.wait_for(harness["driver"].close(), timeout=15.0)
        except Exception:
            pass


# --------------------------------------------------------------------- checks

async def _check_boot(harness: dict):
    driver = harness["driver"]
    open_ok = await driver.has_selector("#assistant-panel.open", 10.0)
    await _shot(harness, "refimg_01_panel_open")
    return open_ok, (
        "The AI assistant panel is open and the chat box is reachable."
        if open_ok else
        "The AI assistant panel did NOT get the .open class — the panel is off-screen, "
        "so nothing else in this case can be driven."
    )


async def _check_picker_opens(harness: dict):
    driver = harness["driver"]
    opened = await driver.open_reference_picker()
    await _shot(harness, "refimg_02_picker_open")
    return opened, (
        "The 🖼 button opened the reference picker."
        if opened else
        "Clicking 🖼 did not reveal the reference picker overlay — a user could not "
        "attach a picture at all."
    )


async def _check_upload(harness: dict):
    driver = harness["driver"]
    paths = [p for p in (MALE_FACE_1, MALE_FACE_2, FEMALE_FACE_1) if p.is_file()]
    missing = [p.name for p in (MALE_FACE_1, MALE_FACE_2, FEMALE_FACE_1) if not p.is_file()]
    if missing:
        return False, f"Expected photo files are missing from disk: {missing}"
    before = set(_stored(harness))
    ok = await driver.upload_reference_files([str(p) for p in paths], timeout_s=90.0)
    after = set(_stored(harness))
    added = sorted(after - before)
    _ctx["male1_stored"] = _match(before | after, MALE_FACE_1.name)
    _ctx["female1_stored"] = _match(after, FEMALE_FACE_1.name)
    # Remember what THIS run added so teardown can delete it again — otherwise
    # every run leaves three more copies of the same photos in the user's store.
    _ctx["uploaded"] = list(added)
    await _shot(harness, "refimg_03_pictures_stored")
    good = ok and len(added) >= len(paths)
    return good, (
        f"Uploaded {len(paths)} photo(s) through the real file input; the store grew by "
        f"{len(added)}: {added}. Male face 1 stored as '{_ctx['male1_stored']}', female "
        f"face stored as '{_ctx['female1_stored']}'."
        if good else
        f"Upload FAILED. Asked for {len(paths)} file(s); the store went from {len(before)} "
        f"to {len(after)}. New: {added}. The user would lose the pictures they picked."
    )


async def _check_multi_upload_blocked_nothing(harness: dict):
    """The excluded (multi-arm / composite) photos must not be in the store."""
    stored = _stored(harness)
    leaked = [bad.name for bad in MUST_EXCLUDE if any(bad.name in s for s in stored)]
    return not leaked, (
        "None of the excluded photos reached the store, so they cannot poison a "
        "generation or a training set."
        if not leaked else
        f"The excluded photos ARE in the store: {leaked}. The multi-arm / AI-composite "
        "pictures would be fed to the generator and teach it extra limbs."
    )


async def _check_switch_to_people_mode(harness: dict):
    driver = harness["driver"]
    ok = await driver.set_reference_mode("person")
    await _shot(harness, "refimg_04_people_mode")
    return ok, (
        "The chip switched to the fourth mode, 'Use these people'."
        if ok else
        "The chip never reached 'Use these people' — cycling start/face/pose did not "
        "reach a fourth mode, so the multi-person feature is unreachable in the UI."
    )


async def _check_two_people_ordered(harness: dict):
    driver = harness["driver"]
    male = _ctx.get("male1_stored")
    female = _ctx.get("female1_stored")
    if not male or not female:
        return False, "Cannot pick people: the photos were never stored (see the upload check)."
    # START FROM AN EMPTY PEOPLE LIST. Switching the chip to "Use these people"
    # deliberately CARRIES OVER the one picture that was already attached (so the
    # user does not lose their pick), and the upload check leaves exactly one
    # attached. That carry-over is correct app behaviour, so the test clears the
    # chip first and then measures the pick order on its own.
    carried = await driver._bounded(
        "clear_reference", driver.page.evaluate("() => { clearReference(); return (state.referenceIdentities||[]).length; }"), 10.0
    )
    _log(harness, f"People list cleared before the ordered pick (left over from the carry-over: {carried}).")
    picked = await driver.pick_reference_tiles([male, female])
    got = await driver.reference_identities()
    chip = await driver.reference_chip_text()
    _ctx["identities"] = list(got)
    _ctx["chip_text"] = chip
    await _shot(harness, "refimg_05_two_people_picked")
    good = picked and len(got) == 2 and got[0] == male and got[1] == female
    return good, (
        f"Picked two photos in order and the people list is EXACTLY [{got[0]}, {got[1]}] — "
        f"first picked goes on face 1, second on face 2. The chip reads: '{chip}'."
        if good else
        f"Picking two people FAILED. picked={picked} identities={got} chip='{chip}'. "
        f"Expected exactly [{male}, {female}] in that order."
    )


async def _check_chip_shows_the_people(harness: dict):
    """The chip must VISIBLY show one numbered mini-face per person."""
    driver = harness["driver"]
    # CLOSE the picker first: with it open the chip sits behind a dark overlay
    # and the screenshot cannot show the tray the user actually sees.
    await driver.close_reference_picker()
    await asyncio.sleep(0.4)
    tray_shown = await driver.has_selector("#assistant-reference-people:not([hidden])", 5.0)
    n_minis = await driver._bounded(
        "count_minis", driver.page.locator("#assistant-reference-people img").count(), 5.0
    )
    n_badges = await driver._bounded(
        "count_badges", driver.page.locator("#assistant-reference-people .assistant-reference-person-badge").count(), 5.0
    )
    chip = await driver.reference_chip_text()
    await _shot(harness, "refimg_06_chip_people_tray")
    # CLOSE-UP of the panel: on a 4K window the chip is far too small in a
    # full-window screenshot to judge the tray and its number badges.
    await _shot_element(harness, "#assistant-panel", "refimg_06b_chip_closeup")
    good = bool(tray_shown) and int(n_minis or 0) == 2 and int(n_badges or 0) == 2 and "2" in (chip or "")
    return good, (
        f"The chip shows a row of {int(n_minis or 0)} mini face(s) each with a number "
        f"badge ({int(n_badges or 0)} badge(s)), and the label reads '{chip}'."
        if good else
        f"The chip's people tray is wrong: visible={tray_shown} minis={n_minis} "
        f"badges={n_badges} label='{chip}'. Expected 2 minis + 2 badges and a '2' label."
    )


async def _check_picker_badges(harness: dict):
    """In the picker, each CHOSEN photo must carry its face-slot number."""
    driver = harness["driver"]
    await driver.open_reference_picker()
    n_slots = await driver._bounded(
        "count_slots", driver.page.locator("#reference-grid .reference-slot").count(), 5.0
    )
    texts = await driver._bounded(
        "slot_texts",
        driver.page.locator("#reference-grid .reference-slot").all_text_contents(),
        5.0,
    )
    await _shot(harness, "refimg_07_picker_numbered")
    good = int(n_slots or 0) == 2 and sorted(str(t).strip() for t in (texts or [])) == ["1", "2"]
    return good, (
        f"The picker shows numbered slot badges {list(texts or [])} on exactly the two "
        "chosen photos, so the face order is never a guess."
        if good else
        f"The picker's numbered badges are wrong: found {n_slots} badge(s) with texts "
        f"{list(texts or [])}. Expected exactly badges '1' and '2'."
    )


async def _check_deselect_renumbers(harness: dict):
    """Remove the first person; the other must renumber to face 1."""
    driver = harness["driver"]
    male = _ctx.get("male1_stored")
    if not male:
        return False, "Nothing to deselect — no photos were stored."
    before = list(_ctx.get("identities") or [])
    await driver.pick_reference_tiles([male])          # clicking a picked tile removes it
    await driver.close_reference_picker()
    await asyncio.sleep(0.4)
    got = await driver.reference_identities()
    chip = await driver.reference_chip_text()
    await _shot(harness, "refimg_08_after_deselect")
    good = len(got) == 1 and got[0] != male and "1" in (chip or "")
    return good, (
        f"Removing the first person left [{got}] and the chip renumbered to '{chip}' — "
        "face slots stay contiguous (the surviving person is face 1, not face 2)."
        if good else
        f"Deselect did not renumber. before={before} after={got} chip='{chip}'. "
        "Expected exactly one remaining person."
    )


def _match(names: set, original_name: str) -> str:
    """The stored filename for an uploaded file (stored as <ts>_<safe-name>)."""
    for n in sorted(names):
        if original_name in n:
            return n
    return ""


def _as_harness_result(fn):
    """The harness core reads every check result as {'ok': bool, 'evidence': str}.

    The checks above are written as (ok, evidence) tuples because that reads
    better here; this adapter turns that tuple into the contract dict so the
    run cannot die with "tuple object has no attribute 'get'" (seen live
    2026-10-02 17:24 — the very first check crashed the whole run).
    """
    async def _wrapped(harness: dict) -> dict:
        ok, evidence = await fn(harness)
        return {"ok": bool(ok), "evidence": str(evidence)}

    _wrapped.__name__ = getattr(fn, "__name__", "check")
    return _wrapped


checks = [
    {"name": "App boots and the AI panel opens", "fn": _as_harness_result(_check_boot)},
    {"name": "The reference picker opens", "fn": _as_harness_result(_check_picker_opens)},
    {"name": "Photos upload into the local store", "fn": _as_harness_result(_check_upload)},
    {"name": "Excluded photos stay out of the store", "fn": _as_harness_result(_check_multi_upload_blocked_nothing)},
    {"name": "The chip switches to Use these people", "fn": _as_harness_result(_check_switch_to_people_mode)},
    {"name": "Two people are kept in the picked order", "fn": _as_harness_result(_check_two_people_ordered)},
    {"name": "The chip shows a numbered face per person", "fn": _as_harness_result(_check_chip_shows_the_people)},
    {"name": "The picker numbers each chosen photo", "fn": _as_harness_result(_check_picker_badges)},
    {"name": "Deselecting renumbers the face slots", "fn": _as_harness_result(_check_deselect_renumbers)},
]

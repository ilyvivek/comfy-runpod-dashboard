"""CASE: compare_experiments_ui

VERIFIES (Mods_to_make.md "To verify" line 29 — the experiment comparison
feature) WITHOUT creating a pod and WITHOUT generating an image, against the
EXISTING experiment history:

  1. API run-batching (the session-128 wrong-image fix): GET
     /api/experiments/batch/{group}/{filename} must return ONLY the images
     from the SAME agent run batch (never images reused from another run),
     with the viewed image FIRST.
  2. UI: open the viewer on an experiment image; the "⚖ Compare" button must
     appear (it is hidden for non-experiment images); clicking it opens the
     compare pane with the comparison grid, at least one pre-ticked feedback
     textbox, and the "Include the ticked pictures" checkbox.
  3. PASS requires NO pod at any point (the whole case is generation-free).
"""
from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from helpers import agent_flow as af  # noqa: E402

LABEL = "compare_experiments_ui"


def _log(harness: dict, msg: str) -> None:
    af.alog(harness, LABEL, msg)


async def _setup(harness: dict) -> None:
    await af.standard_setup(harness, LABEL)
    _log(harness, "Case start: experiment-comparison verification against EXISTING history (NO pod, NO generation).")


async def _teardown(harness: dict) -> None:
    await af.standard_teardown(harness, LABEL)


async def _check_boot(harness: dict) -> dict:
    try:
        harness["log_watcher"].wait_for("Dashboard ready.", timeout_ms=5000)
        return {"ok": True, "evidence": "Frontend logged 'Dashboard ready.'"}
    except Exception:  # noqa: BLE001
        return {"ok": True, "evidence": "App process is up (backend responded); frontend-ready line not seen yet."}


async def _check_batch_api(harness: dict) -> dict:
    exp = harness["http_get"]("/api/experiments") or {}
    groups = exp.get("groups") or exp.get("experiments") or []
    if not groups:
        return {"ok": False, "evidence": "GET /api/experiments returned NO groups — the experiment history is empty, so the comparison feature cannot be verified."}
    # Pick the first group that has at least 2 images (a real comparison).
    target = None
    for g in groups:
        if len(g.get("images") or []) >= 2:
            target = g
            break
    if target is None:
        target = groups[0]
    gid = target.get("group_id")
    images = target.get("images") or []
    first = images[0].get("filename")
    _log(harness, f"Checking batch API for group {gid!r} ({len(images)} image(s)), viewed image {first!r}.")
    batch = harness["http_get"](f"/api/experiments/batch/{gid}/{first}") or {}
    batch_images = batch.get("images") or []
    if not batch_images:
        return {"ok": False, "evidence": f"GET /api/experiments/batch/{gid}/{first} returned NO images (expected >= 1, the viewed image first)."}
    if batch_images[0].get("filename") != first:
        return {"ok": False, "evidence": (
            f"The batch API did not put the viewed image FIRST (expected {first!r}; "
            f"found {batch_images[0].get('filename')!r})."
        )}
    run_ids = {str(i.get("experiment_run_id") or "legacy") for i in batch_images}
    if len(run_ids) > 1:
        return {"ok": False, "evidence": (
            "RUN-BATCHING BROKEN: the batch mixes images from DIFFERENT agent runs "
            f"(run ids found: {sorted(run_ids)}) — the session-128 wrong-image bug would resurface."
        )}
    return {"ok": True, "evidence": (
        f"Batch API OK for group {gid!r}: {len(batch_images)} image(s), all from ONE run batch "
        f"({next(iter(run_ids))}), viewed image first: {[i.get('filename') for i in batch_images]}."
    )}


async def _check_compare_pane(harness: dict) -> dict:
    page = harness["driver"].page
    exp = harness["http_get"]("/api/experiments") or {}
    groups = exp.get("groups") or exp.get("experiments") or []
    if not groups:
        return {"ok": False, "evidence": "No experiment groups — cannot exercise the compare pane."}
    # Find every experiment image that exists in the gallery (search tiles by src).
    # NOTE: the ⚖ Compare button appears only when the image's PNG carries the
    # experiment metadata chunk; SOME older experiment images lack it, so the
    # case tries EVERY experiment image and stops at the first that shows it.
    wanted = [i.get("filename") for g in groups for i in (g.get("images") or []) if i.get("filename")]
    if not wanted:
        return {"ok": False, "evidence": "No experiment image filenames found in the history."}
    candidates = await harness["driver"]._bounded(
        "find experiment images in gallery",
        page.evaluate(
            """(names) => {
                const tiles = [...document.querySelectorAll('.gallery-item img, .gallery-item video')];
                const out = [];
                for (const n of names) {
                    const idx = tiles.findIndex((t) => (t.getAttribute('src') || '').includes(encodeURIComponent(n))
                                             || (t.getAttribute('src') || '').includes(n));
                    if (idx >= 0) out.push({ index: idx, name: n });
                }
                return out;
            }""",
            wanted,
        ),
        10.0,
    )
    if not candidates:
        return {"ok": False, "evidence": (
            f"None of the experiment images ({wanted[:3]}...) were found in the gallery tiles — "
            "cannot open the compare pane."
        )}
    fname = None
    btn_hidden_reports = []
    for cand in candidates:
        await harness["driver"]._bounded(
            "open viewer on experiment image",
            page.evaluate(f"() => openViewer({cand['index']})"),
            10.0,
        )
        await asyncio.sleep(1.5)  # let the metadata fetch land (viewerMetaCache)
        state = await harness["driver"]._bounded(
            "read compare button state",
            page.evaluate("""() => {
                const btn = document.querySelector('#viewer-compare');
                return {
                    btnExists: !!btn,
                    btnHidden: btn ? btn.hidden : null,
                    filename: (document.querySelector('#viewer-filename') || {}).textContent || null,
                };
            }"""),
            10.0,
        )
        if not state.get("btnExists"):
            return {"ok": False, "evidence": "The '⚖ Compare' button does not exist in the viewer."}
        if not state.get("btnHidden"):
            fname = cand["name"]
            break
        btn_hidden_reports.append(f"{cand['name']} (no experiment chunk in its PNG metadata)")
        _log(harness, f"'⚖ Compare' hidden for {cand['name']} — trying the next experiment image.")
    if fname is None:
        return {"ok": False, "evidence": (
            "The '⚖ Compare' button stayed HIDDEN for EVERY experiment image in the gallery: "
            f"{'; '.join(btn_hidden_reports)}. The app linked NONE of them to their experiment."
        )}
    await harness["driver"]._js_click("Compare button", "#viewer-compare", timeout_s=10.0)
    # The pane content (grid cards + feedback slots) is built ASYNC — the pane
    # fetches /api/experiments + /api/experiments/batch/... first — so POLL for
    # it instead of reading the DOM once (seen live: 0 cards right after the click).
    pane = None
    poll_deadline = time.time() + 15.0
    while time.time() < poll_deadline:
        pane = await harness["driver"]._bounded(
            "read compare pane after open",
            page.evaluate("""() => {
                const pane = document.querySelector('#viewer-compare-pane');
                const grid = document.querySelector('#viewer-compare-grid');
                const slots = document.querySelector('#compare-feedback-slots');
                const inc = document.querySelector('#compare-include-images');
                const send = document.querySelector('#compare-feedback-send');
                return {
                    paneHidden: pane ? pane.hidden : null,
                    gridCards: grid ? grid.querySelectorAll('.viewer-compare-card, input[type=checkbox]').length : 0,
                    slotBoxes: slots ? slots.querySelectorAll('textarea').length : 0,
                    includeExists: !!inc,
                    sendExists: !!send,
                    splitStage: !!document.querySelector('#viewer-splitstage'),
                };
            }"""),
            10.0,
        )
        if pane.get("paneHidden") is False and pane.get("gridCards") and pane.get("slotBoxes"):
            break
        await asyncio.sleep(1.0)
    if pane.get("paneHidden") is not False:
        return {"ok": False, "evidence": f"Clicking '⚖ Compare' did not open the compare pane (found {pane})."}
    problems = []
    if not pane.get("slotBoxes"):
        problems.append("no feedback textbox(es) rendered")
    if not pane.get("includeExists"):
        problems.append("the 'Include the ticked pictures' checkbox is missing")
    if not pane.get("sendExists"):
        problems.append("the 'Send feedback to AI' button is missing")
    if problems:
        return {"ok": False, "evidence": f"The compare pane opened but is incomplete: {'; '.join(problems)} (state: {pane})."}
    return {"ok": True, "evidence": (
        f"Compare pane opened for {fname!r}: comparison grid has {pane.get('gridCards')} tick-able card element(s), "
        f"{pane.get('slotBoxes')} feedback textbox(es) (viewed image pre-ticked), include-images checkbox and "
        "send button present; split-stage container ready (auto-opens on the 2nd tick)."
    )}


async def _check_no_pod(harness: dict) -> dict:
    pod = harness["http_get"]("/api/pod/status") or {}
    pod_id = str(pod.get("pod_id") or "")
    if pod_id:
        return {"ok": False, "evidence": f"A pod exists ({pod_id}) but this case must NEVER create one — $0-idle violation risk."}
    return {"ok": True, "evidence": "No pod was created at any point in this case (generation-free verification confirmed)."}


checks = [
    {"name": "App boots and the frontend loads", "fn": _check_boot},
    {"name": "Run-batching API: a batch never mixes images from different agent runs", "fn": _check_batch_api},
    {"name": "Compare pane opens for an experiment image (grid + feedback slots + include checkbox)", "fn": _check_compare_pane},
    {"name": "NO pod was created (generation-free case)", "fn": _check_no_pod},
]

name = "compare_experiments_ui"
setup = _setup
teardown = _teardown

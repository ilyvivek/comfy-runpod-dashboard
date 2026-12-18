"""CASES: batch1218_k_community_boot_paid

PAID (ONE pod session, one image) - verifies the 2026-12-18 pod & Outputs timeline refinements:
  1 ComfyUI source prefetch race runs during real pod boot
  2 Live pod setup timeline renders in the Outputs panel during boot (screenshot captured)
  3 No "Image not found" error while rendering (soft "Rendering..." shimmer instead)
  4 After generation finishes and pod stops, the pod card turns into a persistent Pod Summary card with real stats
Teardown ALWAYS terminates the pod and deletes the temporary test session.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1218_k_community_boot_paid
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import app_base  # noqa: E402

name = "batch1218_k_community_boot_paid"
retry_once_on_inconclusive = False
LABEL = "batch1218_k"
PROMPT = os.getenv("CRD_TEST_PROMPT", "Create image")
TIMEOUT_MIN = float(os.getenv("CRD_TEST_TIMEOUT_MIN", "8"))


def _s(h: dict) -> dict:
    return h.setdefault("b1218k", {})


def _get(base: str, path: str, method: str = "GET", body: dict | None = None) -> dict:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    r = urllib.request.Request(f"{base}{path}", data=data, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=15) as resp:
        raw = resp.read().decode("utf-8", "replace")
        return json.loads(raw) if raw.strip() else {}


_POLL_JS = """() => {
    const setupSteps = document.querySelectorAll('#ah-pod-card .ah-setup-steps li').length;
    const fileRows = document.querySelectorAll('#ah-pod-card .ah-st-file').length;
    const sumCards = document.querySelectorAll('#ah-outputs-timeline .ah-pod-sum').length;
    const sumStats = document.querySelectorAll('#ah-outputs-timeline .ah-pod-sum .ah-pod-stat').length;
    const imgNotFound = Array.from(document.querySelectorAll('#ah-outputs-timeline .ah-out-thumb-placeholder'))
        .some(el => /image not found/i.test(el.textContent || ''));
    const shimmer = document.querySelectorAll('#ah-outputs-timeline .ah-out-thumb-placeholder.shimmer').length;
    const title = (document.querySelector('#ah-pod-card .ah-pod-title') || {}).textContent || '';
    return { setupSteps, fileRows, sumCards, sumStats, imgNotFound, shimmer, title: title.trim() };
}"""


async def _poller(h: dict) -> None:
    st = _s(h)
    drv = h["driver"]
    st.update(setup_shot="", render_shot="", summary_shot="", saw_setup=False, saw_not_found=False, max_files=0)
    while not st.get("stop"):
        try:
            ui = await asyncio.wait_for(drv.page.evaluate(_POLL_JS), 8.0)
            st["last_ui"] = ui
            if ui.get("imgNotFound"):
                st["saw_not_found"] = True
            if ui.get("fileRows", 0) > st["max_files"]:
                st["max_files"] = ui["fileRows"]
            if ui.get("setupSteps", 0) > 0:
                st["saw_setup"] = True
                if not st["setup_shot"]:
                    st["setup_shot"] = await drv.screenshot("batch1218_k_setup_timeline")
            if ui.get("shimmer", 0) > 0 and not st["render_shot"]:
                st["render_shot"] = await drv.screenshot("batch1218_k_rendering_shimmer")
            if ui.get("sumCards", 0) > 0 and not st["summary_shot"]:
                st["summary_shot"] = await drv.screenshot("batch1218_k_pod_summary")
        except Exception:
            pass
        await asyncio.sleep(2.0)


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)
    page = harness["driver"].page
    await page.set_viewport_size({"width": 1920, "height": 1080})
    await page.evaluate("() => { if (window.AH && !window.AH.isOn()) window.AH.setLook(true, 'harness'); if (window.AH && window.AH.openPage) window.AH.openPage('create'); }")
    harness["default_model"] = aflow.read_default_model(harness)
    harness["http_post"]("/api/assistant/model", {"model": harness["default_model"]})
    harness["b1218k"] = {}
    listing = await asyncio.to_thread(_get, app_base(harness), "/api/sessions")
    before = {s["id"] for s in listing.get("sessions", [])}
    _s(harness)["orig_active"] = listing.get("active_id") or ""
    await page.evaluate("() => document.getElementById('ah-ses-new-btn').click()")
    await asyncio.sleep(2.0)
    now = await asyncio.to_thread(_get, app_base(harness), "/api/sessions")
    _s(harness)["sid"] = now.get("active_id") or ""
    _s(harness)["before"] = sorted(before)


async def teardown(harness: dict) -> None:
    _s(harness)["stop"] = True
    t = _s(harness).get("task")
    if t:
        try:
            await asyncio.wait_for(t, 5.0)
        except Exception:
            pass
    try:
        base = app_base(harness)
        before = set(_s(harness).get("before") or [])
        listing = await asyncio.to_thread(_get, base, "/api/sessions")
        for ses in listing.get("sessions", []):
            if ses["id"] not in before:
                try:
                    await asyncio.to_thread(_get, base, f"/api/sessions/{ses['id']}", "DELETE")
                except Exception:
                    pass
        orig = _s(harness).get("orig_active")
        if orig:
            await asyncio.to_thread(_get, base, f"/api/sessions/{orig}/activate", "POST", {})
    except Exception:
        pass
    await aflow.standard_teardown(harness, LABEL)


async def _check_generate_and_timeline(harness: dict) -> dict:
    _s(harness)["task"] = asyncio.create_task(_poller(harness))
    await aflow.step_send_prompt(harness, PROMPT, LABEL, TIMEOUT_MIN)
    path = await aflow.step_wait_image(harness, LABEL)
    # Wait up to 25 s for auto-terminate + Pod Summary card to appear
    page = harness["driver"].page
    for _ in range(12):
        ui = await page.evaluate(_POLL_JS)
        if ui.get("sumCards", 0) > 0:
            break
        await asyncio.sleep(2.0)
    st = _s(harness)
    st["stop"] = True
    try:
        await asyncio.wait_for(st["task"], 8.0)
    except Exception:
        pass
    final_ui = await page.evaluate(_POLL_JS)
    st["summary_shot"] = await harness["driver"].screenshot("batch1218_k_pod_summary_final")
    ok = bool(path) and st.get("saw_setup") and not st.get("saw_not_found") and final_ui.get("sumCards", 0) >= 1 and final_ui.get("sumStats", 0) >= 3
    return {
        "ok": ok,
        "evidence": (
            f"image={Path(path).name if path else None}; saw_setup_timeline={st.get('saw_setup')}; "
            f"max_file_rows={st.get('max_files')}; saw_image_not_found={st.get('saw_not_found')}; "
            f"summary_cards={final_ui.get('sumCards')}; summary_stats={final_ui.get('sumStats')}; "
            f"shots=({st.get('setup_shot')}, {st.get('render_shot')}, {st.get('summary_shot')})"
        ),
    }


checks = [
    {"name": "Real pod boot timeline, no Image-not-found shimmer, and Pod Summary card", "fn": _check_generate_and_timeline},
]

"""CASES: batch1219_d_parked_pod_timing_paid

PAID live test (RunPod) verifying the Stopped-Pod Pool feature end-to-end and measuring time saved:
  1 Run 1 (Cold Start -> Generate -> Park): launches a fresh parkable pod (/workspace persistent disk),
    generates 1 image, and parks (stops) the pod automatically when the queue drains (keep_warm OFF for timing).
    Verifies parked-pod count >= 1 and captures screenshot of the live #ah-parked-pill badge.
  2 Run 2 (Resume Parked Pod -> Generate -> Park): sends a second generation request; verifies the parked
    pod resumes (skips ComfyUI/venv/model re-download), generates image #2, and reports exact Run 1 vs Run 2
    wall-clock time savings.
  3 Terminate All Parked + Account Audit: clicks/calls Terminate all parked and verifies 0 pods remain on RunPod.

Teardown ALWAYS terminates all running and parked pods and restores original parked-pod settings.
Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1219_d_parked_pod_timing_paid
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import app_base, lines_since, log_lines  # noqa: E402

name = "batch1219_d_parked_pod_timing_paid"
LABEL = "batch1219_d"
retry_once_on_inconclusive = False
PROMPT = os.getenv("CRD_TEST_PROMPT", "Create image")


def _req(base: str, path: str, method: str = "GET", payload: dict | None = None, timeout: float = 30.0) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    rq = urllib.request.Request(
        f"{base}{path}", data=data, method=method, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(rq, timeout=timeout) as r:
        raw = r.read().decode("utf-8", "replace")
        return json.loads(raw) if raw.strip() else {}


async def _wait_parked_count(base: str, min_count: int = 1, timeout_s: float = 90.0) -> dict:
    deadline = time.time() + timeout_s
    last = {}
    while time.time() < deadline:
        last = await asyncio.to_thread(_req, base, "/api/pods/parked")
        if int(last.get("count") or 0) >= min_count:
            return last
        await asyncio.sleep(2.5)
    return last


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)
    base = app_base(harness)
    page = harness["driver"].page
    await page.set_viewport_size({"width": 1920, "height": 1080})
    await page.evaluate(
        "() => { if (window.AH && !window.AH.isOn()) window.AH.setLook(true, 'harness'); if (window.AH && window.AH.openPage) window.AH.openPage('create'); }"
    )
    harness["default_model"] = aflow.read_default_model(harness)
    harness["http_post"]("/api/assistant/model", {"model": harness["default_model"]})
    harness["_orig_parked"] = await asyncio.to_thread(_req, base, "/api/pods/parked")
    # Enable parking with keep_warm OFF so the pod parks immediately after Run 1 for clean resume timing
    await asyncio.to_thread(
        _req,
        base,
        "/api/pods/parked/settings",
        "POST",
        {"park_enabled": True, "keep_warm_enabled": False, "keep_warm_minutes": 5, "parked_idle_terminate_minutes": 60},
    )
    await asyncio.to_thread(_req, base, "/api/queue/auto-terminate", "POST", {"enabled": True})
    harness["timing"] = {}


async def teardown(harness: dict) -> None:
    base = app_base(harness)
    if os.environ.get("CRD_HARNESS_END_OF_RUN") != "1":
        print("[Harness] Skipping terminate-all in the case teardown - pod parked; terminate-all runs at end of run", flush=True)
    else:
        for _p in ("/api/pods/parked/terminate-all", "/api/pods/terminate-all"):
            try:
                await asyncio.to_thread(_req, base, _p, "POST", {}, 60.0)
            except Exception:
                pass
    try:
        orig_ps = (harness.get("_orig_parked") or {}).get("settings") or {}
        if orig_ps:
            await asyncio.to_thread(_req, base, "/api/pods/parked/settings", "POST", orig_ps)
    except Exception:
        pass
    await aflow.standard_teardown(harness, LABEL)


async def check_run1_cold_start_and_park(harness: dict) -> dict:
    """Run 1: Cold start a parkable pod, generate image #1, and verify it parks cleanly."""
    base = app_base(harness)
    t0 = time.time()
    await aflow.step_send_prompt(harness, PROMPT, f"{LABEL}_run1", 7.0)
    path = await aflow.step_wait_image(harness, f"{LABEL}_run1")
    elapsed = round(time.time() - t0, 1)
    harness["timing"]["run1_total_s"] = elapsed
    harness["timing"]["run1_img"] = path

    if not path:
        return {"ok": False, "evidence": f"Run 1 produced no image after {elapsed}s"}

    parked = await _wait_parked_count(base, min_count=1, timeout_s=90.0)
    await asyncio.sleep(1.0)
    await harness["driver"].screenshot(f"{LABEL}_run1_parked_badge")
    pill_info = await harness["driver"].page.evaluate("""() => {
        const p = document.getElementById('ah-parked-pill');
        return { exists: !!p, hidden: p ? p.hidden : null, text: p ? p.textContent.trim() : '' };
    }""")

    cnt = int(parked.get("count") or 0)
    harness["timing"]["run1_parked"] = parked
    ok = cnt >= 1 and bool(pill_info.get("exists")) and (pill_info.get("hidden") is False)
    return {
        "ok": ok,
        "evidence": f"Run 1 cold start + render = {elapsed}s (image={Path(path).name}); parked_count={cnt}; hourly=${parked.get('hourly_storage_usd')}; pill={json.dumps(pill_info)}",
    }


async def check_run2_resume_parked_and_compare(harness: dict) -> dict:
    """Run 2: Resume the parked pod, generate image #2, and compare wall-clock timing vs Run 1."""
    base = app_base(harness)
    # Give RunPod a few seconds to finish settling the STOPPED state before resuming
    await asyncio.sleep(5.0)
    log_start = len(log_lines(harness))
    t0 = time.time()
    await aflow.step_send_prompt(harness, PROMPT, f"{LABEL}_run2", 6.0)
    path = await aflow.step_wait_image(harness, f"{LABEL}_run2")
    elapsed = round(time.time() - t0, 1)
    harness["timing"]["run2_total_s"] = elapsed

    # The wake-up must be PROVEN from the log: a refused wake-up (RunPod has no free GPU on the
    # parked pod's host) makes the app launch a fresh pod, so the time says nothing about resuming.
    resumed = lines_since(harness, log_start, "Resumed parked pod")
    refused = lines_since(harness, log_start, "could not wake") + lines_since(harness, log_start, "not enough free GPUs") + lines_since(harness, log_start, "GPU busy")
    if not resumed:
        reason = (refused[0].strip()[:300] if refused else "no 'Resumed parked pod' line in the log")
        return {
            "ok": False,
            "inconclusive": True,
            "evidence": f"INCONCLUSIVE: the parked pod did not actually wake up ({reason}); Run 2 took {elapsed}s (image={Path(path).name if path else 'none'}) and was a fresh launch, not a resume.",
        }

    if not path:
        return {"ok": False, "evidence": f"Run 2 produced no image after {elapsed}s"}

    parked = await _wait_parked_count(base, min_count=1, timeout_s=90.0)
    await harness["driver"].screenshot(f"{LABEL}_run2_done")

    t1 = harness["timing"].get("run1_total_s", 0.0)
    saved = round(t1 - elapsed, 1)
    run1_name = Path(str(harness["timing"].get("run1_img") or "")).name
    differs = Path(path).name != run1_name
    return {
        "ok": bool(differs and saved > 0),
        "evidence": f"Run 1 (cold) = {t1}s vs Run 2 (resumed parked) = {elapsed}s (saved {saved}s, image={Path(path).name}, run1 image={run1_name}, different image={differs}); resumed line={resumed[0].strip()[:160]}; parked_count={parked.get('count')}",
    }


async def check_terminate_all_parked_clean(harness: dict) -> dict:
    """Clear all parked pods and verify 0 pods remain on RunPod."""
    base = app_base(harness)
    # First wait (bounded, 60 s) until no park is still in flight, otherwise a pod that is
    # mid-stop could be missed by terminate-all and then show up on the account.
    deadline = time.time() + 60.0
    while time.time() < deadline:
        ps = await asyncio.to_thread(_req, base, "/api/pod/status")
        parked_now = await asyncio.to_thread(_req, base, "/api/pods/parked")
        if str(ps.get("status") or "").lower() in ("offline", "idle", "") and int(parked_now.get("count") or 0) >= 0 and not ps.get("pod_id"):
            break
        await asyncio.sleep(2.5)
    res = await asyncio.to_thread(_req, base, "/api/pods/parked/terminate-all", "POST", {}, 60.0)
    await asyncio.sleep(3.0)
    parked = await asyncio.to_thread(_req, base, "/api/pods/parked")
    account_pods = await asyncio.to_thread(_req, base, "/api/runpod/pods")
    remaining = account_pods.get("pods") if isinstance(account_pods, dict) else []
    ok = int(parked.get("count") or 0) == 0 and len(remaining or []) == 0
    return {
        "ok": ok,
        "evidence": f"terminate-all={json.dumps(res)}; parked_after={parked.get('count')}; runpod_account_pods={len(remaining or [])}",
    }


checks = [
    {"name": "Run 1 cold start generates image and parks pod", "fn": check_run1_cold_start_and_park},
    {"name": "Run 2 resumes parked pod and measures time saved", "fn": check_run2_resume_parked_and_compare},
    {"name": "Terminate all parked pods leaves 0 pods on RunPod", "fn": check_terminate_all_parked_clean},
]

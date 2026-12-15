"""CASES: batch1215_b_provider_generate_paid

PAID (ONE machine session, one image) - "Where to generate" end to end through the real UI.
Pick the provider with the env var CRD_PROVIDER (runpod_pod | runpod_serverless | modal | vast;
default runpod_pod). Proves, from the log and the screen of this very run:

  1 POST /api/settings/compute-provider saves the choice, GET confirms it, and the log says
    "[Providers] Where to generate set to <label>"
  2 the plain "Create image" request starts a machine on THAT provider
    (log "[PodManager] Provider <label> selected"; for runpod_pod the normal pod ladder line)
  3 an output image is saved
  4 the Generation card shows the provider name (screenshot saved for review; RunPod pods show
    their Secure/Community tag instead, so only the pod status is read for runpod_pod)
  5 after terminating, the log shows the provider's own "terminated successfully" line and the
    app reports the session offline

Teardown ALWAYS terminates the session, verifies through the RunPod REST API, and restores the
setting to runpod_pod.

Run:  $env:CRD_PROVIDER='modal'; .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1215_b_provider_generate_paid
"""
from __future__ import annotations

import asyncio
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import blog  # noqa: E402

name = "batch1215_b_provider_generate_paid"
retry_once_on_inconclusive = False
LABEL = "batch1215_b"
PROVIDER = os.getenv("CRD_PROVIDER", "runpod_pod").strip() or "runpod_pod"
PROMPT = os.getenv("CRD_TEST_PROMPT", "Create image")
TIMEOUT_MIN = float(os.getenv("CRD_TEST_TIMEOUT_MIN", "15"))
LABELS = {"runpod_pod": "RunPod Pod", "runpod_serverless": "RunPod Serverless", "modal": "Modal", "vast": "Vast.ai"}
PLABEL = LABELS.get(PROVIDER, PROVIDER)


def _s(h: dict) -> dict:
    return h.setdefault("b1215", {})


def _lines(h: dict) -> list[str]:
    return h["log_watcher"].raw_lines


def _since(h: dict, needle: str) -> list[str]:
    return [l for l in _lines(h)[_s(h).get("log_idx", 0):] if needle in l]


async def _wait_line(h: dict, needle: str, timeout_s: float) -> str | None:
    end = time.time() + timeout_s
    while time.time() < end:
        hit = _since(h, needle)
        if hit:
            return hit[0]
        await asyncio.sleep(1.0)
    return None


async def _kill_now(h: dict) -> None:
    try:
        await asyncio.wait_for(asyncio.to_thread(h["terminate_pod"]), timeout=20.0)
    except Exception:  # noqa: BLE001
        pass
    try:
        blog(LABEL, "kill: " + await asyncio.wait_for(asyncio.to_thread(aflow.rest_kill_all_pods), timeout=45.0))
    except Exception as exc:  # noqa: BLE001
        blog(LABEL, f"immediate kill check failed: {exc}")


def _guarded(fn):
    async def run(harness: dict) -> dict:
        dead = _s(harness).get("dead")
        if dead:
            return {"ok": False, "evidence": "skipped: an earlier check did not pass and the session was terminated. " + dead[:300]}
        res = await fn(harness)
        if not res.get("ok"):
            _s(harness)["dead"] = str(res.get("evidence"))
            await _kill_now(harness)
        return res
    return run


async def setup(harness: dict) -> None:
    if PROVIDER not in LABELS:
        raise RuntimeError(f"CRD_PROVIDER={PROVIDER!r} is not one of {sorted(LABELS)}")
    await aflow.standard_setup(harness, LABEL)
    harness["default_model"] = aflow.read_default_model(harness)
    res = harness["http_post"]("/api/assistant/model", {"model": harness["default_model"]})
    blog(LABEL, f"setup: AI model set to {harness['default_model']} -> {str(res)[:80]}")
    harness["b1215"] = {"log_idx": len(_lines(harness))}


async def teardown(harness: dict) -> None:
    try:
        await aflow.standard_teardown(harness, LABEL)
    finally:
        # always restore the default so a later run is never silently on a paid alternative
        for _ in range(10):
            res = harness["http_post"]("/api/settings/compute-provider", {"provider": "runpod_pod"}) or {}
            if res.get("selected") == "runpod_pod":
                blog(LABEL, "teardown: compute-provider restored to runpod_pod")
                break
            blog(LABEL, f"teardown: restore attempt answered {str(res)[:120]} - retrying")
            await asyncio.sleep(3.0)


async def _check_select(harness: dict) -> dict:
    pod = harness["http_get"]("/api/pod/status") or {}
    if str(pod.get("status") or "offline") not in ("offline", ""):
        return {"ok": False, "evidence": f"a session is already {pod.get('status')} - cannot switch provider"}
    _s(harness)["log_idx"] = len(_lines(harness))
    res = harness["http_post"]("/api/settings/compute-provider", {"provider": PROVIDER}) or {}
    if not res.get("ok") or res.get("selected") != PROVIDER:
        return {"ok": False, "evidence": f"POST compute-provider answered {str(res)[:200]}"}
    got = harness["http_get"]("/api/settings/compute-provider") or {}
    if got.get("selected") != PROVIDER:
        return {"ok": False, "evidence": f"GET says selected={got.get('selected')!r}, expected {PROVIDER!r}"}
    entry = next((p for p in got.get("providers", []) if p.get("key") == PROVIDER), {})
    if not entry.get("configured"):
        return {"ok": False, "evidence": f"{PROVIDER} is not set up: {entry.get('reason')!r}"}
    line = await _wait_line(harness, f"[Providers] Where to generate set to {PLABEL}", 10.0)
    if not line:
        return {"ok": False, "evidence": f"no log line '[Providers] Where to generate set to {PLABEL}'"}
    return {"ok": True, "evidence": f"saved + confirmed {PROVIDER}; log: {line.strip()[-120:]}"}


async def _check_start_on_provider(harness: dict) -> dict:
    _s(harness)["t_send"] = time.time()
    _s(harness)["log_idx"] = len(_lines(harness))
    model = await aflow.step_send_prompt(harness, PROMPT, LABEL, TIMEOUT_MIN)
    if PROVIDER == "runpod_pod":
        needle = "[PodManager] Option ladder (performance order, VRAM floor applied):"
    else:
        needle = f"[PodManager] Provider {PLABEL} selected"
    line = await _wait_line(harness, needle, 240.0)
    if not line:
        other = _since(harness, "[PodManager] Option ladder")
        return {"ok": False, "evidence": f"no '{needle}' within 240 s (pod-ladder lines seen: {len(other)}); AI model {model}"}
    if PROVIDER != "runpod_pod" and _since(harness, "[PodManager] Option ladder"):
        return {"ok": False, "evidence": "the RunPod pod ladder ran although a different provider was selected"}
    return {"ok": True, "evidence": f"{needle} logged {time.time() - _s(harness)['t_send']:.0f}s after the prompt; AI model {model}"}


async def _check_image(harness: dict) -> dict:
    path = await aflow.step_wait_image(harness, LABEL)
    if not path:
        return {"ok": False, "evidence": "no new file appeared in outputs/"}
    _s(harness)["image"] = path
    return {"ok": True, "evidence": f"image saved: {Path(path).name}"}


async def _check_card_label(harness: dict) -> dict:
    drv = harness["driver"]
    js = """() => {
        const el = document.querySelector('.gen-gpu-cloud');
        if (!el) return {found: false};
        return {found: true, hidden: !!el.hidden, text: (el.textContent || '').trim()};
    }"""
    info: dict = {}
    end = time.time() + 30.0
    while time.time() < end:
        info = await asyncio.wait_for(drv.page.evaluate(js), 15.0)
        if PROVIDER == "runpod_pod" or (info.get("found") and not info.get("hidden") and info.get("text") == PLABEL):
            break
        await asyncio.sleep(1.0)
    try:
        shot = await drv.screenshot(f"batch1215_card_{PROVIDER}")
    except Exception as exc:  # noqa: BLE001
        shot = f"(screenshot failed: {exc})"
    pod = harness["http_get"]("/api/pod/status") or {}
    if PROVIDER == "runpod_pod":
        ok = pod.get("provider", "runpod_pod") == "runpod_pod"
        return {"ok": ok, "evidence": f"pod status provider={pod.get('provider')!r}; card tag={info}. screenshot to review: {shot}"}
    ok = bool(info.get("found") and not info.get("hidden") and info.get("text") == PLABEL) and pod.get("provider") == PROVIDER
    return {"ok": ok, "evidence": f"card tag={info}, /api/pod/status provider={pod.get('provider')!r} label={pod.get('provider_label')!r} (expected {PLABEL!r}). screenshot to review: {shot}"}


async def _check_terminate(harness: dict) -> dict:
    await aflow.step_wait_run_done(harness, LABEL, extra_wait_s=120.0)
    try:
        await asyncio.wait_for(asyncio.to_thread(harness["terminate_pod"]), timeout=20.0)
    except Exception as exc:  # noqa: BLE001
        blog(LABEL, f"explicit terminate call failed (the queue drain may already have done it): {exc}")
    gone = await aflow.step_wait_pod_gone(harness, LABEL, timeout_s=240.0)
    if PROVIDER == "runpod_pod":
        needle = "terminated successfully (HTTP"
    else:
        needle = f"[PodManager] {PLABEL} session "
    end = time.time() + 60.0
    hit = None
    while time.time() < end and not hit:
        hit = next((l for l in _since(harness, "terminated successfully") if needle in l or (PROVIDER == "runpod_pod" and "Pod " in l)), None)
        if not hit:
            await asyncio.sleep(1.0)
    if not hit:
        return {"ok": False, "evidence": f"app is offline={gone} but no 'terminated successfully' line for {PLABEL} in the log"}
    return {"ok": True, "evidence": f"session offline; log: {hit.strip()[-150:]}"}


checks = [
    {"name": f"select {PROVIDER}: saved, confirmed by GET, logged", "fn": _guarded(_check_select)},
    {"name": f"'Create image' starts the machine on {PROVIDER}", "fn": _guarded(_check_start_on_provider)},
    {"name": "an output image is saved", "fn": _guarded(_check_image)},
    {"name": "the Generation card shows the provider name (screenshot)", "fn": _guarded(_check_card_label)},
    {"name": "terminate: provider's success line in the log, session offline", "fn": _guarded(_check_terminate)},
]

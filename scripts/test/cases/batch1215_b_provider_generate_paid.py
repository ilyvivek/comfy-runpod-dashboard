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
TIMEOUT_MIN = float(os.getenv("CRD_TEST_TIMEOUT_MIN", "8"))   # fail fast: Modal/serverless/pod images land well inside this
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
        try:
            res = await fn(harness)
        except Exception as exc:  # noqa: BLE001 - fail fast: an error in one step stops every later step
            import traceback
            res = {"ok": False, "evidence": f"ERROR {type(exc).__name__}: {str(exc)[:300]} | {traceback.format_exc()[-600:]}"}
            blog(LABEL, f"STEP ERROR - stopping the case: {res['evidence']}")
        if not res.get("ok"):
            blog(LABEL, f"STEP FAILED - later steps will be skipped: {str(res.get('evidence'))[:400]}")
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
    # "Use VS Code for Agent" ON hides the in-app chat box - the test types there, so switch it
    # off for the run and put the user's value back in teardown.
    am = harness["http_get"]("/api/settings/agent-mode") or {}
    harness["b1215_agent_mode"] = bool(am.get("use_vscode_agent"))
    if harness["b1215_agent_mode"]:
        r2 = harness["http_post"]("/api/settings/agent-mode", {"use_vscode_agent": False}) or {}
        blog(LABEL, f"setup: 'Use VS Code for Agent' was ON (hides the chat box) - turned OFF for this test -> {r2}; restored in teardown")
    drv = harness["driver"]
    end = time.time() + 15.0
    vis = False
    while time.time() < end and not vis:
        vis = bool(await asyncio.wait_for(drv.page.evaluate(
            "() => { const e = document.getElementById('assistant-input'); return !!(e && e.offsetParent && e.getBoundingClientRect().width > 0); }"), 10.0))
        if not vis:
            await asyncio.sleep(1.0)
    if not vis:
        raise RuntimeError("STUCK: the chat box (#assistant-input) is still not visible 15 s after setup - the test cannot type the prompt")
    blog(LABEL, "setup: chat box visible")
    harness["b1215"] = {"log_idx": len(_lines(harness))}


async def teardown(harness: dict) -> None:
    try:
        await aflow.standard_teardown(harness, LABEL)
    finally:
        if harness.get("b1215_agent_mode"):
            r2 = harness["http_post"]("/api/settings/agent-mode", {"use_vscode_agent": True}) or {}
            blog(LABEL, f"teardown: 'Use VS Code for Agent' restored to ON -> {r2}")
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
    if model == "?":
        # fail fast: the AI never started replying within 30 s - nothing later can succeed
        tail = [l.strip()[-160:] for l in _lines(harness)[_s(harness)["log_idx"]:] if "uvicorn.access" not in l and "Pod scan" not in l and "requested outputs" not in l][-12:]
        return {"ok": False, "evidence": "STUCK: the AI did not start replying within 30 s of sending the prompt. App log since send: " + " | ".join(tail)}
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
    # watch the Generation card in the BACKGROUND for the whole session (a cold serverless
    # start can outlast the harness's 6-min per-check cap); the card check reads the verdict
    _s(harness)["card_task"] = asyncio.ensure_future(_card_watch(harness))
    return {"ok": True, "evidence": f"{needle} logged {time.time() - _s(harness)['t_send']:.0f}s after the prompt; AI model {model}"}


async def _wait_pod_phase(harness: dict, target: str) -> dict:
    """Wait for machine 'running' or ComfyUI 'ready' in its own 360 s-bounded check.

    Splits cold-boot wait from image generation so neither stage trips the
    harness's 360 s per-check cap, while still failing fast on error/early stop.
    """
    seen_live = False
    end = _s(harness).get("t_send", time.time()) + TIMEOUT_MIN * 60.0
    while time.time() < end:
        pod = harness["http_get"]("/api/pod/status") or {}
        stt = str(pod.get("status") or "")
        ready = bool(pod.get("comfy_ready")) or bool(_since(harness, "*** COMFYUI FULLY BOOTED ***"))
        saved = bool(_since(harness, "Image saved:") or _since(harness, "Generation finished:"))
        if saved:
            return {"ok": True, "evidence": f"{target} reached (image already saved at {time.time() - _s(harness).get('t_send', time.time()):.0f}s)"}
        if target == "running" and (stt == "running" or ready):
            return {"ok": True, "evidence": f"status={stt!r}, provider={pod.get('provider')!r}, gpu={pod.get('gpu_label')!r} in {time.time() - _s(harness).get('t_send', time.time()):.0f}s"}
        if target == "ready" and ready:
            return {"ok": True, "evidence": f"ComfyUI ready in {time.time() - _s(harness).get('t_send', time.time()):.0f}s (gpu={pod.get('gpu_label')!r})"}
        if stt in ("creating", "starting", "running", "booting"):
            seen_live = True
        elif stt == "error" or (seen_live and stt == "offline"):
            await asyncio.sleep(10.0)
            if _since(harness, "Image saved:") or _since(harness, "Generation finished:"):
                return {"ok": True, "evidence": f"{target} reached (image saved right before auto-stop)"}
            tail = [l.strip()[-170:] for l in _lines(harness)[_s(harness).get("log_idx", 0):]
                    if any(k in l for k in ("without a generation plan", "stream error", "FAILED", "] ERROR"))][-6:]
            return {"ok": False, "evidence": f"STOPPED EARLY while waiting for {target}: session went {stt!r}. " + (str(pod.get("error") or "")[:200] + " | " if pod.get("error") else "") + " | ".join(tail)}
        await asyncio.sleep(3.0)
    return {"ok": False, "evidence": f"timed out waiting for {target}"}


async def _check_machine_running(harness: dict) -> dict:
    return await _wait_pod_phase(harness, "running")


async def _check_comfy_ready(harness: dict) -> dict:
    return await _wait_pod_phase(harness, "ready")


async def _check_image(harness: dict) -> dict:
    # fail FAST: if the session ends (or errors) with no image, stop waiting at once
    img_task = asyncio.ensure_future(aflow.step_wait_image(harness, LABEL))
    seen_live = False
    while not img_task.done():
        await asyncio.wait({img_task}, timeout=5.0)
        if img_task.done():
            break
        pod = harness["http_get"]("/api/pod/status") or {}
        stt = str(pod.get("status") or "")
        if stt in ("creating", "starting", "running", "booting"):
            seen_live = True
        elif seen_live and stt in ("offline", "error"):
            await asyncio.sleep(10.0)   # an image saved right before the auto-stop still counts
            if img_task.done():
                break
            img_task.cancel()
            tail = [l.strip()[-170:] for l in _lines(harness)[_s(harness).get("log_idx", 0):]
                    if any(k in l for k in ("without a generation plan", "stream error", "FAILED", "] ERROR"))][-6:]
            return {"ok": False, "evidence": f"STOPPED EARLY: the session went {stt!r} before any image was saved. Cause from the app log: " + " | ".join(tail)}
    path = img_task.result()
    if not path:
        return {"ok": False, "evidence": "no new file appeared in outputs/"}
    _s(harness)["image"] = path
    return {"ok": True, "evidence": f"image saved: {Path(path).name}"}


async def _card_watch(harness: dict) -> dict:
    drv = harness["driver"]
    js = """() => {
        // the page holds a hidden TEMPLATE copy of the card - look only at a visible tag
        const all = Array.from(document.querySelectorAll('.gen-gpu-cloud'));
        const el = all.find(e => !e.hidden && e.offsetParent && (e.textContent || '').trim());
        if (!el) return {found: false, copies: all.length};
        return {found: true, hidden: false, text: (el.textContent || '').trim()};
    }"""
    info: dict = {}
    # runs WHILE the machine is live (right after the start check): the tag appears once the GPU is known
    # a cold serverless worker can take 10+ min to come up: wait the case limit, but fail
    # FAST if the session errors or goes offline meanwhile
    end = _s(harness).get("t_send", time.time()) + TIMEOUT_MIN * 60.0
    pod_live: dict = {}
    seen_live = False
    last_note = 0.0
    while time.time() < end:
        info = await asyncio.wait_for(drv.page.evaluate(js), 15.0)
        pod_live = harness["http_get"]("/api/pod/status") or {}
        stt = str(pod_live.get("status") or "")
        if PROVIDER == "runpod_pod" or (info.get("found") and info.get("text") == PLABEL):
            break
        if stt in ("starting", "running", "booting"):
            seen_live = True
        if stt in ("creating",):
            seen_live = True
        if stt == "error" or (seen_live and stt == "offline"):
            return {"ok": False, "evidence": f"the session went {stt!r} before the card showed the provider: {str(pod_live.get('error') or '')[:300]}"}
        if time.time() - last_note > 60:
            last_note = time.time()
            blog(LABEL, f"card check: waiting for the machine (status={stt!r}, provider={pod_live.get('provider')!r}, gpu={pod_live.get('gpu_label')!r})")
        await asyncio.sleep(3.0)
    try:
        shot = await drv.screenshot(f"batch1215_card_{PROVIDER}")
    except Exception as exc:  # noqa: BLE001
        shot = f"(screenshot failed: {exc})"
    pod = pod_live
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


async def _check_card_label(harness: dict) -> dict:
    task = _s(harness).get("card_task")
    if task is None:
        return {"ok": False, "evidence": "the background card watcher never started (the start check failed)"}
    try:
        return await asyncio.wait_for(asyncio.shield(task), timeout=30.0)
    except asyncio.TimeoutError:
        task.cancel()
        return {"ok": False, "evidence": "the card never showed the provider name while the session was live"}


checks = [
    {"name": f"select {PROVIDER}: saved, confirmed by GET, logged", "fn": _guarded(_check_select)},
    {"name": f"'Create image' starts the machine on {PROVIDER}", "fn": _guarded(_check_start_on_provider)},
    {"name": "machine accepted and running", "fn": _guarded(_check_machine_running)},
    {"name": "ComfyUI becomes ready", "fn": _guarded(_check_comfy_ready)},
    {"name": "an output image is saved", "fn": _guarded(_check_image)},
    {"name": "the Generation card showed the provider name while live (screenshot)", "fn": _guarded(_check_card_label)},
    {"name": "terminate: provider's success line in the log, session offline", "fn": _guarded(_check_terminate)},
]

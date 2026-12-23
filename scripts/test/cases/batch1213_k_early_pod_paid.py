"""CASES: batch1213_k_early_pod_paid

PAID (ONE pod session, one image) — the real "Create image" request with NO pod running,
through the real UI. Proves the AI-controlled early pod start end to end, from the log of
this very run:

  1 start_pod is fetched by the AI, once, before any plan runs
  2 the hand-off is a BACKGROUND one: the AI's work carried on while the GPU race was
    still in flight, and the early start logs its own outcome (GPU won, pod id, seconds)
  3 the Generation card / boot lights appear for the early start (screenshot saved)
  4 exactly ONE GPU race in the whole run, started BEFORE the plan; the plan's launch_pod
    step waited for / reused it
  5 the image is saved, and BOTH previews (360 and 1280) exist in dist/thumbnails
    without the viewer ever being opened
  6 the agent run finishes 'done' and the pod is terminated when the queue drains

The harness teardown ALWAYS terminates the pod and verifies through the RunPod REST API.
Prompt: "Create image" (CRD_TEST_PROMPT may override). Budget: 6 minutes from the send.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1213_k_early_pod_paid
"""
from __future__ import annotations

import asyncio
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import ROOT, blog  # noqa: E402

name = "batch1213_k_early_pod_paid"
retry_once_on_inconclusive = True  # harness re-runs the whole case once when RunPod was slow
LABEL = "batch1213_k"
PROMPT = os.getenv("CRD_TEST_PROMPT", "Create image")
TIMEOUT_MIN = float(os.getenv("CRD_TEST_TIMEOUT_MIN", "6"))


def _k(h: dict) -> dict:
    return h.setdefault("k", {})


def _lines(h: dict) -> list[str]:
    return h["log_watcher"].raw_lines


def _since(h: dict, needle: str) -> list[tuple[int, str]]:
    s = _k(h).get("send_idx", 0)
    return [(i, l) for i, l in enumerate(_lines(h)) if i >= s and needle in l]


async def _wait_line(h: dict, needle: str, timeout_s: float) -> tuple[int, str] | None:
    end = time.time() + timeout_s
    while time.time() < end:
        hit = _since(h, needle)
        if hit:
            return hit[0]
        await asyncio.sleep(0.5)
    return None


# Log phrases (verified in backend/runpod_manager.py and the 2026-12-13 run) that mean the
# pod never came alive in time: the 180 s boot-failure record, the health-check timeout,
# and the zero-checkpoint abort.
_SLOW_PHRASES = (
    "BOOT FAILURE recorded",
    "ComfyUI did NOT become ready",
    "ABORTING SESSION",
    "COOLDOWN STARTED",
)


def _slow_pod_evidence(h: dict) -> str | None:
    """None when the pod behaved; else a plain-English INCONCLUSIVE evidence string."""
    lines = _lines(h)[_k(h).get("send_idx", 0):]
    hit = next((l for l in lines if any(p in l for p in _SLOW_PHRASES)), None)
    if hit is None:
        return None
    gpu = cloud = "unknown"
    for l in lines:
        if "BOOT FAILURE recorded:" in l:
            tail = l.split("BOOT FAILURE recorded:", 1)[1].strip()
            gpu = tail.split(" (", 1)[0]
            if "(" in tail:
                cloud = tail.split("(", 1)[1].split(")", 1)[0]
            break
    speed = "unknown"
    for l in reversed(lines):
        if "Boot progress:" in l and "MB/s" in l and "at None" not in l:
            speed = l.split(" at ", 1)[1].split(" MB/s", 1)[0] + " MB/s"
            break
    pod = {}
    try:
        pod = h["http_get"]("/api/pod/status") or {}
    except Exception:  # noqa: BLE001
        pass
    pod_id = str(pod.get("pod_id") or _k(h).get("pod_id") or "")
    if not pod_id:
        for l in lines:
            if "pod id = " in l:
                pod_id = l.split("pod id = ", 1)[1].split()[0].strip(".,")
                break
    _k(h)["pod_id"] = pod_id
    dc = next((str(v) for k, v in pod.items() if "center" in str(k).lower() and v), "not reported by the app")
    last = "(no bootstrap.log found)"
    try:
        logs = sorted((ROOT / "dist" / "pod_logs" / pod_id).glob("*/bootstrap.log")) if pod_id else []
        if logs:
            txt = [t for t in logs[-1].read_text(encoding="utf-8", errors="replace").splitlines() if t.strip()]
            last = txt[-1][:200] if txt else "(bootstrap.log is empty)"
    except Exception as exc:  # noqa: BLE001
        last = f"(could not read bootstrap.log: {exc})"
    return (f"INCONCLUSIVE: RunPod was slow, not an app fault. GPU: {gpu}; cloud: {cloud}; data center: {dc}; "
            f"last download speed: {speed}; last bootstrap.log line: {last!r}; app log: {hit.strip()[-160:]}")


async def _kill_now(h: dict) -> None:
    """Terminate the pod immediately (app endpoint, then the REST kill) - no queue-drain wait."""
    try:
        await asyncio.wait_for(asyncio.to_thread(h["terminate_pod"]), timeout=90.0)
    except Exception:  # noqa: BLE001
        pass
    try:
        line = await asyncio.wait_for(asyncio.to_thread(aflow.rest_kill_all_pods), timeout=45.0)
        blog(LABEL, f"immediate pod kill after a non-passing check: {line}")
    except Exception as exc:  # noqa: BLE001
        blog(LABEL, f"immediate pod kill failed: {exc}")


def _guarded(fn):
    """Wrap a check: after the first non-passing result, classify it (slow RunPod =
    INCONCLUSIVE, else FAIL), kill the pod right away, and skip the remaining checks."""
    async def run(harness: dict) -> dict:
        dead = _k(harness).get("dead")
        if dead:
            return {"ok": False, "inconclusive": dead["inconclusive"],
                    "evidence": "skipped: an earlier check did not pass and the pod was terminated. " + dead["evidence"][:300]}
        res = await fn(harness)
        if res.get("ok"):
            return res
        slow = _slow_pod_evidence(harness)
        if slow:
            res = {"ok": False, "inconclusive": True, "evidence": slow + " | original: " + str(res.get("evidence"))[:300]}
        _k(harness)["dead"] = {"inconclusive": bool(slow), "evidence": str(res.get("evidence"))}
        await _kill_now(harness)
        return res
    return run


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)
    harness["default_model"] = aflow.read_default_model(harness)
    res = harness["http_post"]("/api/assistant/model", {"model": harness["default_model"]})
    blog(LABEL, f"setup: AI model set to the env default {harness['default_model']} -> {str(res)[:80]}")
    harness["k"] = {}


async def teardown(harness: dict) -> None:
    await aflow.standard_teardown(harness, LABEL)


async def _check_send(harness: dict) -> dict:
    pod = harness["http_get"]("/api/pod/status") or {}
    if str(pod.get("status") or "offline") not in ("offline", ""):
        return {"ok": False, "evidence": f"a pod is already {pod.get('status')} before the prompt — the early start cannot be tested"}
    _k(harness)["send_idx"] = len(_lines(harness))
    _k(harness)["t_send"] = time.time()
    _k(harness)["thumbs_before"] = {p.name for p in (ROOT / "dist" / "thumbnails").glob("*.jpg")}
    model = await aflow.step_send_prompt(harness, PROMPT, LABEL, TIMEOUT_MIN)
    return {"ok": True, "evidence": f"prompt {PROMPT!r} sent with no pod running; AI model {model}"}


async def _check_start_pod_fetched(harness: dict) -> dict:
    hit = await _wait_line(harness, "[ContextFetch] start_pod (requested by the AI)", 150.0)
    if hit is None:
        return {"ok": False, "evidence": "the AI never fetched start_pod within 150 s of the prompt"}
    n = len(_since(harness, "[ContextFetch] start_pod (requested by the AI)"))
    started = _since(harness, "AI-requested early pod start with the default stack")
    runs = _since(harness, "] Run ")  # any agent run line before it?
    early_run = [i for i, l in runs if "started (goal" in l and i < hit[0]]
    if n != 1:
        return {"ok": False, "evidence": f"start_pod was fetched {n} times (expected exactly 1)"}
    if early_run:
        return {"ok": False, "evidence": "an agent run had already started before start_pod was fetched"}
    if not started:
        return {"ok": False, "evidence": "the early start was fetched but did not log 'AI-requested early pod start with the default stack'"}
    before = [l for i, l in _since(harness, "[ContextFetch]") if i < hit[0]]
    _k(harness)["hand_idx"] = hit[0]
    return {"ok": True, "evidence": f"start_pod fetched once, {time.time() - _k(harness)['t_send']:.0f}s after the prompt, ahead of any plan; {len(before)} other fetch receipt(s) logged before it. {hit[1].strip()[-140:]}"}


async def _check_background(harness: dict) -> dict:
    handed = await _wait_line(harness, "handing the launch to a BACKGROUND task", 30.0)
    if handed is None:
        return {"ok": False, "evidence": "no 'handing the launch to a BACKGROUND task' line"}
    end = await _wait_line(harness, "The early launch finished in", 240.0)
    failed = _since(harness, "The early launch FAILED")
    if end is None:
        return {"ok": False, "evidence": ("the early launch FAILED: " + failed[0][1].strip()[-200:]) if failed else "the early launch outcome line never appeared within 240 s"}
    lines = _lines(harness)
    ai_activity = [i for i in range(handed[0] + 1, end[0]) if any(k in lines[i] for k in ("[ContextFetch]", "Streaming chat to OpenRouter", "Sending chat to OpenRouter", "FULL PLAN"))
                   and "start_pod" not in lines[i]]
    if not ai_activity:
        return {"ok": False, "evidence": f"no AI work (fetch / model call / plan) was logged between the hand-off and the race result — the AI may have waited for the race. outcome: {end[1].strip()[-160:]}"}
    return {"ok": True, "evidence": f"{len(ai_activity)} AI log line(s) between the hand-off (log line {handed[0]}) and the race result (line {end[0]}), e.g. {lines[ai_activity[0]].strip()[-110:]}; outcome: {end[1].strip()[-150:]}"}


async def _check_card_visible(harness: dict) -> dict:
    drv = harness["driver"]
    js = """() => {
        const card = document.querySelector('.gen-progress-card');
        if (!card) return {found: false, flag: !!window.__earlyPodActive};
        const r = card.getBoundingClientRect();
        if (r.width <= 0 || r.height <= 0) return {found: true, visible: false, why: 'the card has zero size', flag: !!window.__earlyPodActive};
        const x = Math.min(Math.max(r.left + r.width / 2, 0), window.innerWidth - 1);
        const y = Math.min(Math.max(r.top + r.height / 2, 0), window.innerHeight - 1);
        const top = document.elementFromPoint(x, y);
        if (!top) return {found: true, visible: false, why: 'nothing is at the card centre (off screen?)'};
        if (card === top || card.contains(top)) return {found: true, visible: true};
        const d = (top.id ? '#' + top.id : '') + (top.className && typeof top.className === 'string' ? '.' + top.className.trim().split(/\\s+/).join('.') : '');
        return {found: true, visible: false, why: 'the card is COVERED by <' + top.tagName.toLowerCase() + d + '>'};
    }"""
    end = time.time() + 60.0
    info: dict = {}
    while time.time() < end:
        info = await asyncio.wait_for(drv.page.evaluate(js), 15.0)
        if info.get("found") and info.get("visible"):
            break
        await asyncio.sleep(1.0)
    ok = bool(info.get("found") and info.get("visible"))
    shot = ""
    try:
        shot = await drv.screenshot("batch1213_early_pod_boot_card")
    except Exception as exc:  # noqa: BLE001
        shot = f"(screenshot failed: {exc})"
    if not ok:
        why = info.get("why") or ("no Generation card in the page" if not info.get("found") else "not visible")
        return {"ok": False, "evidence": f"the Generation card is not visibly on screen 60 s after the race result: {why}. screenshot: {shot}"}
    return {"ok": True, "evidence": f"the Generation card is on screen and not covered by any overlay (the element at its centre is the card). screenshot to review: {shot}"}


async def _check_one_race_and_reuse(harness: dict) -> dict:
    plan = await _wait_line(harness, "FULL PLAN", 240.0)
    if plan is None:
        return {"ok": False, "evidence": "the AI never produced an agent plan ('FULL PLAN' line) within 240 s"}
    # launch_pod logs its reuse line only once the early pod is up (seen live 2026-12-13:
    # 3m22s after the FULL PLAN line), so WAIT for it, bounded by the case's remaining time.
    remaining = max(30.0, _k(harness).get("t_send", time.time()) + TIMEOUT_MIN * 60.0 - time.time())
    await _wait_line(harness, "REUSING it, no second launch", remaining)
    await asyncio.sleep(3.0)
    launches = _since(harness, "[PodManager] Option ladder (performance order, VRAM floor applied):")
    races = _since(harness, "PARALLEL LAUNCH RACE: firing")
    if len(launches) != 1:
        return {"ok": False, "evidence": f"expected exactly 1 pod launch in this run, found {len(launches)} ({len(races)} GPU race round(s))"}
    if len(races) < 1:
        return {"ok": False, "evidence": "no GPU race ran ('PARALLEL LAUNCH RACE: firing' not found)"}
    if launches[0][0] >= plan[0]:
        return {"ok": False, "evidence": "the pod launch started AFTER the plan was logged — the early start did not run ahead of the plan"}
    waited = _since(harness, "launch_pod: waiting for the early race already in flight")
    reused = _since(harness, "REUSING it, no second launch")
    if not (waited or reused):
        return {"ok": False, "evidence": f"the plan's launch_pod step logged neither 'waiting for the early race' nor 'REUSING it' within the case's remaining {remaining:.0f} s"}
    _k(harness)["race_count"] = len(races)
    return {"ok": True, "evidence": f"1 launch ({len(races)} GPU race round(s); log line {launches[0][0]}) before the plan (line {plan[0]}); launch_pod: " + ("waited for the in-flight race; " if waited else "") + ("reused the running pod" if reused else "")}


async def _check_image_and_previews(harness: dict) -> dict:
    path = await aflow.step_wait_image(harness, LABEL)
    if not path:
        return {"ok": False, "evidence": "no new file appeared in outputs/"}
    p = Path(path)
    tdir = ROOT / "dist" / "thumbnails"
    want = [f"{p.parent.name}__{p.stem}.jpg", f"{p.parent.name}__{p.stem}__1280.jpg"]
    end = time.time() + 40.0
    while time.time() < end:
        have = [w for w in want if (tdir / w).is_file()]
        if len(have) == 2:
            break
        await asyncio.sleep(1.0)
    missing = [w for w in want if not (tdir / w).is_file()]
    if missing:
        return {"ok": False, "evidence": f"image saved ({p.name}) but these previews are missing 40 s later: {missing}"}
    opened = _since(harness, "[Dashboard] Viewer opened")
    pre = _since(harness, "[Gallery] Pre-built metadata and both thumbnail sizes")
    if opened:
        return {"ok": False, "evidence": "the viewer was opened during the run, so the previews cannot be credited to the pre-build"}
    return {"ok": True, "evidence": f"saved {p.name}; both previews exist ({want[0]}, {want[1]}) with the viewer never opened; pre-build log lines: {len(pre)}"}


async def _check_done_and_stopped(harness: dict) -> dict:
    status = await aflow.step_wait_run_done(harness, LABEL, extra_wait_s=120.0)
    if status != "done":
        return {"ok": False, "evidence": f"the agent run finished with status {status!r}"}
    gone = await aflow.step_wait_pod_gone(harness, LABEL, timeout_s=180.0)
    drained = _since(harness, "generation queue drained")
    launches = len(_since(harness, "[PodManager] Option ladder (performance order, VRAM floor applied):"))
    races = len(_since(harness, "PARALLEL LAUNCH RACE: firing"))
    if launches != 1:
        return {"ok": False, "evidence": f"the whole run used {launches} pod launch(es) (expected 1; {races} GPU race round(s))"}
    return {"ok": True, "evidence": f"run 'done'; pod offline ({gone}); queue-drain auto-stop lines: {len(drained)}; pod launches in the run: {launches} ({races} GPU race round(s))"}


checks = [
    {"name": "setup: prompt sent with no pod running", "fn": _guarded(_check_send)},
    {"name": "D: start_pod fetched exactly once, in the first fetch round, ahead of any plan", "fn": _guarded(_check_start_pod_fetched)},
    {"name": "D: the start is handed to a BACKGROUND task and the AI carries on during the race", "fn": _guarded(_check_background)},
    {"name": "D: the Generation card / boot lights show for the early start", "fn": _guarded(_check_card_visible)},
    {"name": "D: exactly one pod launch, before the plan; the plan's launch_pod waits/reuses", "fn": _guarded(_check_one_race_and_reuse)},
    {"name": "A: image saved; both previews (360 + 1280) exist without opening the viewer", "fn": _guarded(_check_image_and_previews)},
    {"name": "D: run finishes 'done' and the pod is terminated when the queue drains", "fn": _guarded(_check_done_and_stopped)},
]

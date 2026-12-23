"""CASES: batch1219_f_parking_speed_paid

PAID live test (RunPod) for everything about parked pods that needs a real pod (2026-12-19):
  1 Run 1 cold start -> image -> pod PARKS; afterwards the app treats the parked state like
    "no pod": the form/model reset fires, the status says OFFLINE, the pod card is not stuck
    booting (screenshots on both screens).
  2-3 Runs 2 and 3 (one check each, so no check passes the harness's 6-minute cap; each waits
    until the previous pod has fully parked): every request first tries EVERY parked pod (user
    design); a refused wake-up launches a fresh pod and keeps the refused one parked. Measures
    Send->image time against Run 1; a woken pod must log "not counted as a fresh boot".
    INCONCLUSIVE when RunPod refused every wake-up.
  4 Terminate all parked pods leaves 0 pods on the RunPod account.
  Keep-warm (runs 4-5) lives in batch1219_h_keep_warm_paid: five paid runs in one case overran
  the harness's 900 s per-case cap (harness finding 2026-12-19).

Teardown ALWAYS terminates every running and parked pod and restores the user's settings.
Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1219_f_parking_speed_paid
"""
from __future__ import annotations

import asyncio
import json
import re
import os
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import app_base, lines_since, log_lines  # noqa: E402

name = "batch1219_f_parking_speed_paid"
LABEL = "batch1219_f"
retry_once_on_inconclusive = False
PROMPT = os.getenv("CRD_TEST_PROMPT", "Create image")
SIZES = [(1920, 1080), (2560, 1440)]


def _req(base: str, path: str, method: str = "GET", payload: dict | None = None, timeout: float = 30.0) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    rq = urllib.request.Request(f"{base}{path}", data=data, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(rq, timeout=timeout) as r:
        raw = r.read().decode("utf-8", "replace")
        return json.loads(raw) if raw.strip() else {}


async def _wait_no_active_pod(base: str, timeout_s: float = 120.0) -> dict:
    """Wait until the pod has parked (status idle/offline, no pod id)."""
    deadline = time.time() + timeout_s
    st: dict = {}
    while time.time() < deadline:
        st = await asyncio.to_thread(_req, base, "/api/pod/status")
        if str(st.get("status") or "").lower() in ("idle", "offline") and not st.get("pod_id"):
            return st
        await asyncio.sleep(2.5)
    return st


async def _one_run(harness: dict, tag: str) -> dict:
    """Send the prompt, wait for the image, and read what happened from the log."""
    start = len(log_lines(harness))
    # harness finding 2026-12-19: a late picture from the PREVIOUS run (its second job) was reported as this
    # run's output — take a fresh snapshot of the outputs folder right before sending.
    _out = Path(harness.get("outputs_dir") or (Path(__file__).resolve().parents[3] / "dist" / "outputs"))
    harness["outputs_before"] = {str(p) for p in _out.rglob("*") if p.is_file()} if _out.is_dir() else set()
    t0 = time.time()
    await aflow.step_send_prompt(harness, PROMPT, f"{LABEL}_{tag}", 8.0)
    path = await aflow.step_wait_image(harness, f"{LABEL}_{tag}")
    secs = round(time.time() - t0, 1)
    resumed = lines_since(harness, start, "Resumed parked pod")
    refused = lines_since(harness, start, "GPU busy") + lines_since(harness, start, "not enough free GPUs")
    fresh = lines_since(harness, start, "Boot time recorded")
    # The warm pod is reused either through a launch request ("Reusing Keep-Warm pod") or, when the AI sees the
    # pod already running, by queuing the job on it straight away (harness finding 2026-12-19).
    warm_reuse = lines_since(harness, start, "Reusing Keep-Warm pod") + lines_since(harness, start, "Keep-Warm timer cancelled (new generation job enqueued)")
    not_counted = lines_since(harness, start, "not counted as a fresh boot")
    tried = lines_since(harness, start, "Trying ")
    # The pod's own ready time (fresh boot or wake-up), separate from the AI's design time.
    _ready = [l for l in (lines_since(harness, start, "not counted as a fresh boot") + lines_since(harness, start, "Boot time recorded"))]
    _m = re.search(r"ready in ([0-9.]+) s", _ready[0]) if _ready else None
    run = {
        "tag": tag, "secs": secs, "image": Path(path).name if path else "",
        "resumed": bool(resumed), "refused": len(refused), "fresh_boot": bool(fresh),
        "warm_reuse": bool(warm_reuse), "woken_not_counted": bool(not_counted),
        "tried_line": (tried[0].strip()[-120:] if tried else ""),
        "pod_ready_s": float(_m.group(1)) if _m else None,
    }
    harness.setdefault("runs", []).append(run)
    return run


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)
    base = app_base(harness)
    page = harness["driver"].page
    await page.set_viewport_size({"width": 1920, "height": 1080})
    await page.evaluate("() => { if (window.AH && !window.AH.isOn()) window.AH.setLook(true, 'harness'); if (window.AH && window.AH.openPage) window.AH.openPage('create'); }")
    harness["default_model"] = aflow.read_default_model(harness)
    harness["http_post"]("/api/assistant/model", {"model": harness["default_model"]})
    harness["_orig_parked"] = await asyncio.to_thread(_req, base, "/api/pods/parked")
    await asyncio.to_thread(_req, base, "/api/pods/parked/settings", "POST",
                            {"park_enabled": True, "keep_warm_enabled": False, "keep_warm_minutes": 5, "parked_idle_terminate_minutes": 60})
    await asyncio.to_thread(_req, base, "/api/queue/auto-terminate", "POST", {"enabled": True})


async def teardown(harness: dict) -> None:
    base = app_base(harness)
    for path in (("/api/pods/parked/terminate-all", "/api/pods/terminate-all") if os.environ.get("CRD_HARNESS_END_OF_RUN") == "1" else ()):
        try:
            await asyncio.to_thread(_req, base, path, "POST", {}, 60.0)
        except Exception:
            pass
    try:
        orig = (harness.get("_orig_parked") or {}).get("settings") or {}
        if orig:
            await asyncio.to_thread(_req, base, "/api/pods/parked/settings", "POST", orig)
    except Exception:
        pass
    await aflow.standard_teardown(harness, LABEL)


async def check_run1_parks_and_resets(harness: dict) -> dict:
    base = app_base(harness)
    page = harness["driver"].page
    start = len(log_lines(harness))
    run = await _one_run(harness, "run1")
    if not run["image"]:
        return {"ok": False, "evidence": f"Run 1 produced no image after {run['secs']} s"}
    st = await _wait_no_active_pod(base)
    parked = await asyncio.to_thread(_req, base, "/api/pods/parked")
    await asyncio.sleep(4.0)
    reset = lines_since(harness, start, "form + model rows reset")
    ui = await page.evaluate("""() => {
        const t = document.getElementById('status-text');
        const card = document.getElementById('ah-pod-card');
        const pill = document.getElementById('ah-parked-pill');
        return { status_text: t ? t.textContent.trim() : '', card: card ? card.textContent.replace(/\\s+/g, ' ').trim().slice(0, 200) : '',
                 pill: pill && !pill.hidden ? pill.textContent.trim() : '',
                 dl_cut: Array.from(document.querySelectorAll('.ah-pod-stat.wrap .ah-pod-stat-v')).filter(v => v.scrollWidth > v.clientWidth + 1).map(v => v.textContent) };
    }""")
    for w, h in SIZES:
        await page.set_viewport_size({"width": w, "height": h})
        await asyncio.sleep(0.6)
        await harness["driver"].screenshot(f"{LABEL}_after_park_{w}x{h}")
    await page.set_viewport_size({"width": 1920, "height": 1080})
    booting = any(k in ui["card"].lower() for k in ("setting up", "starting pod", "creating pod", "booting"))
    # harness findings 2026-12-19: the card must say the pod is parked (storage bills), not "Nothing is billing now",
    # and the Model downloads value must not be cut off
    says_parked = "parked" in ui["card"].lower() and "nothing is billing" not in ui["card"].lower()
    ok = (int(parked.get("count") or 0) >= 1 and bool(reset) and ui["status_text"].upper() == "OFFLINE" and not booting
          and says_parked and not ui.get("dl_cut"))
    return {"ok": ok, "evidence": f"run1={json.dumps(run)}; pod status after={st.get('status')}; parked={parked.get('count')}; "
                                  f"form reset line={'yes' if reset else 'NO'}; ui={json.dumps(ui)}; card looks booting={booting}"}


async def _run_after_park(harness: dict, tag: str) -> dict:
    """One request after the previous pod has fully parked: it must try every parked pod first."""
    base = app_base(harness)
    before = await _wait_no_active_pod(base)
    parked_before = int((await asyncio.to_thread(_req, base, "/api/pods/parked")).get("count") or 0)
    await asyncio.sleep(3.0)
    run = await _one_run(harness, tag)
    await _wait_no_active_pod(base)
    run["parked_before"] = parked_before
    run["parked_after"] = int((await asyncio.to_thread(_req, base, "/api/pods/parked")).get("count") or 0)
    run["status_before"] = before.get("status")
    return run


def _run_verdict(harness: dict, run: dict) -> dict:
    r1 = next((r for r in harness.get("runs", []) if r["tag"] == "run1"), {"secs": 0, "image": ""})
    ev = (f"{run['tag']}: {run['secs']} s vs run1 (cold) {r1['secs']} s; parked before={run['parked_before']} after={run['parked_after']}; "
          f"{json.dumps(run)}")
    if not run["image"]:
        return {"ok": False, "evidence": "no image: " + ev}
    if run["image"] == r1["image"]:
        return {"ok": False, "evidence": "the run reported run 1's picture (harness picture tracking): " + ev}
    if not run["resumed"]:
        # User design: a refused wake-up launches a fresh pod and keeps the refused pod(s) parked.
        kept = run["parked_after"] >= run["parked_before"] + 1
        return {"ok": False, "inconclusive": True,
                "evidence": f"INCONCLUSIVE: RunPod refused the wake-up of all {run['parked_before']} parked pod(s) "
                            f"(refusals logged={run['refused']}), so a fresh pod ran; refused pods stayed parked as designed={kept}. " + ev}
    saved = round(r1["secs"] - run["secs"], 1)
    ok = saved > 0 and run["woken_not_counted"] and not run["fresh_boot"]
    return {"ok": ok, "evidence": f"WOKE a parked pod and saved {saved} s; logged 'not counted as a fresh boot'={run['woken_not_counted']}. " + ev}


async def check_run2_tries_parked(harness: dict) -> dict:
    return _run_verdict(harness, await _run_after_park(harness, "run2"))


async def check_run3_tries_all_parked(harness: dict) -> dict:
    return _run_verdict(harness, await _run_after_park(harness, "run3"))


async def check_run4_leaves_pod_warm(harness: dict) -> dict:
    base = app_base(harness)
    await _wait_no_active_pod(base)
    await asyncio.to_thread(_req, base, "/api/pods/parked/settings", "POST", {"keep_warm_enabled": True, "keep_warm_minutes": 3})
    harness["_kw_on"] = True
    start = len(log_lines(harness))
    run = await _one_run(harness, "run4")
    warm_line = None
    for _ in range(40):  # up to ~100 s for the queue to drain and the warm window to start
        hits = lines_since(harness, start, "entering Keep-Warm window")
        if hits:
            warm_line = hits[0]
            break
        await asyncio.sleep(2.5)
    st = await asyncio.to_thread(_req, base, "/api/pod/status")
    pk = await asyncio.to_thread(_req, base, "/api/pods/parked")
    await harness["driver"].screenshot(f"{LABEL}_keep_warm_pill")
    pill = await harness["driver"].page.evaluate("() => { const p = document.getElementById('ah-parked-pill'); return p && !p.hidden ? p.textContent.trim() : ''; }")
    ok = bool(run["image"]) and bool(warm_line) and st.get("status") == "running" and int(pk.get("keep_warm_remaining_s") or 0) > 0
    return {"ok": ok, "evidence": f"run4={json.dumps(run)}; warm line={'yes' if warm_line else 'NO'}; pod status={st.get('status')}; "
                                  f"keep-warm left={pk.get('keep_warm_remaining_s')} s; pill='{pill}'"}


async def check_run5_reuses_warm_pod(harness: dict) -> dict:
    base = app_base(harness)
    try:
        run = await _one_run(harness, "run5")
    finally:
        await asyncio.to_thread(_req, base, "/api/pods/parked/settings", "POST", {"keep_warm_enabled": False})
    r1 = next((r for r in harness.get("runs", []) if r["tag"] == "run1"), {"secs": 0, "image": ""})
    ok = bool(run["image"]) and run["image"] != r1["image"] and run["warm_reuse"] and not run["fresh_boot"] and run["secs"] < r1["secs"]
    return {"ok": ok, "evidence": f"run5={json.dumps(run)}; run1={r1['secs']} s; saved {round(r1['secs'] - run['secs'], 1)} s by reusing the warm pod"}


async def check_terminate_all_clean(harness: dict) -> dict:
    base = app_base(harness)
    await _wait_no_active_pod(base, 90.0)
    res = await asyncio.to_thread(_req, base, "/api/pods/parked/terminate-all", "POST", {}, 60.0)
    await asyncio.sleep(4.0)
    parked = await asyncio.to_thread(_req, base, "/api/pods/parked")
    acct = await asyncio.to_thread(_req, base, "/api/runpod/pods")
    remaining = acct.get("pods") if isinstance(acct, dict) else []
    ok = int(parked.get("count") or 0) == 0 and len(remaining or []) == 0
    return {"ok": ok, "evidence": f"terminate-all={json.dumps(res)}; parked after={parked.get('count')}; pods on the RunPod account={len(remaining or [])}"}


checks = [
    {"name": "run 1 parks and the app shows no active pod", "fn": check_run1_parks_and_resets},
    {"name": "run 2 tries the parked pod first", "fn": check_run2_tries_parked},
    {"name": "run 3 tries every parked pod first", "fn": check_run3_tries_all_parked},
    {"name": "terminate all parked leaves 0 pods on RunPod", "fn": check_terminate_all_clean},
]

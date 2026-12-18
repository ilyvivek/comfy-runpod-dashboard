"""CASES: batch1218_c_create_paid

PAID (ONE pod session, one image) - verifies the Create page's generation detail with REAL numbers:
  1 Sends "Create image" in a fresh session and auto-approves the plan
  2 Screenshots the Pod card while booting / downloading (startup steps with live messages)
  3 Screenshots mid-render: real GPU %, temperature, VRAM from /api/pod/gpu-live, "Step X of Y", s/step, time left
  4 Screenshots the finished state ("Done - stopping the pod" / "Stopped"); the pod card never falls back to the checklist
  5 Checks every field was filled from real data and that the outputs belong ONLY to this session
Teardown ALWAYS terminates the pod.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1218_c_create_paid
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

name = "batch1218_c_create_paid"
retry_once_on_inconclusive = False
LABEL = "batch1218_c"
PROMPT = os.getenv("CRD_TEST_PROMPT", "Create image")
TIMEOUT_MIN = float(os.getenv("CRD_TEST_TIMEOUT_MIN", "8"))


def _s(h: dict) -> dict:
    return h.setdefault("b1218c", {})


def _get(base: str, path: str, method: str = "GET", body: dict | None = None) -> dict:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    r = urllib.request.Request(f"{base}{path}", data=data, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=15) as resp:
        raw = resp.read().decode("utf-8", "replace")
        return json.loads(raw) if raw.strip() else {}


_POD_JS = """() => {
    const card = document.getElementById('ah-pod-card');
    const t = (s) => (card && card.querySelector(s) ? card.querySelector(s).textContent.trim() : '');
    const out = document.querySelector('#ah-outputs-timeline .ah-out-card');
    const o = (s) => (out && out.querySelector(s) ? out.querySelector(s).textContent.trim() : '');
    return {
        title: t('.ah-pod-title'), sub: t('.ah-pod-sub'),
        steps: card ? card.querySelectorAll('.ah-pod-steps li').length : 0,
        stepMsgs: card ? Array.from(card.querySelectorAll('.ah-pod-step-msg')).map(e => e.textContent.trim()).filter(Boolean).length : 0,
        gpuBtn: t('.ah-pod-gpu-btn'), util: t('[data-m="util"]'), temp: t('[data-m="temp"]'), vram: t('[data-m="vram"]'),
        jobDetail: o('.ah-out-detail-txt'), rate: o('.ah-out-rate'),
        dupStep: (o('.ah-out-detail-txt').match(/step \\d+ of \\d+/gi) || []).length > 1,
        cards: document.querySelectorAll('#ah-outputs-timeline .ah-out-card').length,
        stepMsgDup: (() => { const m = card ? Array.from(card.querySelectorAll('.ah-pod-steps li')).map(li => { const e = li.querySelector('.ah-pod-step-msg'); return e ? e.textContent.trim() : ''; }) : [];
            return m.some((x, i) => i && x && x === m[i - 1]); })(),
        reps: (() => {
            const vis = (e) => !!(e && e.offsetParent !== null && getComputedStyle(e).display !== 'none' && getComputedStyle(e).visibility !== 'hidden');
            const txt = Array.from(document.querySelectorAll('#ah-header, #ah-pod-card, #ah-outputs-timeline')).filter(vis).map(e => e.innerText).join(' | ');
            const gpuBtn = card && card.querySelector('.ah-pod-gpu-btn');
            const gpu = gpuBtn ? gpuBtn.textContent.trim() : '';
            const count = (re) => (txt.match(re) || []).length;
            return { gpu, gpuTimes: gpu ? txt.split(gpu).length - 1 : 0, soFar: count(/so far/gi), perHr: count(/[/] ?hr/gi),
                     stepOf: count(/step [0-9]+ of [0-9]+/gi), headerText: vis(document.getElementById('ah-pod-text')) };
        })(),
        dupCards: (() => { const n = Array.from(document.querySelectorAll('#ah-outputs-timeline .ah-out-card')).map(c => c.dataset.outName).filter(Boolean);
            return n.length - new Set(n).size; })(),
    };
}"""


async def _poller(h: dict) -> None:
    st = _s(h)
    drv = h["driver"]
    st.update(boot_shot="", mid_shot="", done_shot="", samples=[], checklist_after_done=False, done_seen=False)
    while not st.get("stop"):
        try:
            ui = await asyncio.wait_for(drv.page.evaluate(_POD_JS), 10.0)
            st["last_ui"] = ui
            if ui.get("stepMsgDup"):
                st["step_msg_dup"] = st.get("step_msg_dup", 0) + 1
            r = ui.get("reps") or {}
            if r.get("gpu") and ui.get("util") not in ("", "—"):
                st.setdefault("rep_samples", []).append(r)
            if ui.get("dupCards"):
                st["dup_cards_max"] = max(st.get("dup_cards_max", 0), ui["dupCards"])
            title = ui.get("title", "")
            if ui.get("steps", 0) > 0 and not st["boot_shot"] and ("Done" not in title):
                st["boot_shot"] = await drv.screenshot(f"batch1218_a_pod_boot")
            if "step" in (ui.get("jobDetail") or "").lower() and ui.get("util") not in ("", "—"):
                st["samples"].append(ui)
                if not st["mid_shot"]:
                    st["mid_shot"] = await drv.screenshot(f"batch1218_a_pod_midrender")
            if "Done" in title or title == "Stopped":
                st["done_seen"] = True
                if not st["done_shot"]:
                    st["done_shot"] = await drv.screenshot(f"batch1218_a_pod_done")
            elif st["done_seen"] and ui.get("steps", 0) > 0:
                st["checklist_after_done"] = True
        except Exception as exc:
            st["last_err"] = str(exc)[:120]
        await asyncio.sleep(2.0)


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)
    page = harness["driver"].page
    await page.set_viewport_size({"width": 1920, "height": 1080})
    await page.evaluate("() => { if (window.AH && !window.AH.isOn()) window.AH.setLook(true, 'harness'); if (window.AH && window.AH.openPage) window.AH.openPage('create'); }")
    harness["default_model"] = aflow.read_default_model(harness)
    harness["http_post"]("/api/assistant/model", {"model": harness["default_model"]})
    harness["b1218c"] = {}
    # a fresh session so the outputs can be checked as THIS session's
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
    # No junk in the user's data: delete EVERY session this run created (even after a failure) and put the
    # previously active session back.
    try:
        base = app_base(harness)
        before = set(_s(harness).get("before") or [])
        listing = await asyncio.to_thread(_get, base, "/api/sessions")
        for ses in listing.get("sessions", []):
            if ses["id"] not in before:
                try:
                    await asyncio.to_thread(_get, base, f"/api/sessions/{ses['id']}", "DELETE")
                except Exception as exc:
                    print(f"[harness {LABEL}] could not delete test session {ses['id']}: {exc}", flush=True)
        orig = _s(harness).get("orig_active")
        if orig:
            await asyncio.to_thread(_get, base, f"/api/sessions/{orig}/activate", "POST", {})
    except Exception as exc:
        print(f"[harness {LABEL}] session cleanup failed: {exc}", flush=True)
    await aflow.standard_teardown(harness, LABEL)


async def _check_send(harness: dict) -> dict:
    _s(harness)["task"] = asyncio.create_task(_poller(harness))
    model = await aflow.step_send_prompt(harness, PROMPT, LABEL, TIMEOUT_MIN)
    return {"ok": True, "evidence": f"prompt {PROMPT!r} sent in session {_s(harness).get('sid')}; AI model {model}"}


async def _check_image(harness: dict) -> dict:
    path = await aflow.step_wait_image(harness, LABEL)
    st = _s(harness)
    await asyncio.sleep(6.0)  # let the pod card reach "Done - stopping"
    st["stop"] = True
    try:
        await asyncio.wait_for(st["task"], 10.0)
    except Exception:
        pass
    if not st.get("done_shot"):
        st["done_shot"] = await harness["driver"].screenshot("batch1218_a_pod_done")
    return {"ok": bool(path), "evidence": f"image={Path(path).name if path else None}; shots boot={st.get('boot_shot')} mid={st.get('mid_shot')} done={st.get('done_shot')}"}


async def _check_real_numbers(harness: dict) -> dict:
    st = _s(harness)
    samples = st.get("samples") or []
    filled = [s for s in samples if s.get("util") not in ("", "—") and s.get("temp") not in ("", "—") and s.get("vram") not in ("", "—")]
    with_rate = [s for s in samples if s.get("rate")]
    dup = [s for s in samples if s.get("dupStep")]
    boot = st.get("last_ui") or {}
    step_dup = int(st.get("step_msg_dup", 0))
    ok = bool(filled) and bool(with_rate) and not dup and not step_dup
    ex = filled[-1] if filled else (samples[-1] if samples else boot)
    return {"ok": ok, "evidence": f"samples={len(samples)}; with_real_gpu_numbers={len(filled)}; with_s_per_step={len(with_rate)}; duplicated_step_line={len(dup)}; startup_steps_with_repeated_detail={step_dup} samples; example={ex}"}


async def _check_done_state(harness: dict) -> dict:
    st = _s(harness)
    return {"ok": bool(st.get("done_seen")) and not st.get("checklist_after_done"),
            "evidence": f"done_seen={st.get('done_seen')}; startup_checklist_returned_after_done={st.get('checklist_after_done')}; last_title={(st.get('last_ui') or {}).get('title')!r}"}


async def _check_outputs_belong_to_session(harness: dict) -> dict:
    st = _s(harness)
    page = harness["driver"].page
    base = app_base(harness)
    mine = await page.evaluate("() => document.querySelectorAll('#ah-outputs-timeline .ah-out-card').length")
    dup_now = await page.evaluate("() => { const n = Array.from(document.querySelectorAll('#ah-outputs-timeline .ah-out-card')).map(c => c.dataset.outName).filter(Boolean); return n.length - new Set(n).size; }")
    dup_any = max(int(dup_now or 0), int(st.get("dup_cards_max", 0)))
    await asyncio.sleep(3.0)  # autosave
    ses = (await asyncio.to_thread(_get, base, f"/api/sessions/{st['sid']}")).get("session", {})
    saved = len(ses.get("outputs") or [])
    await page.evaluate("() => document.getElementById('ah-ses-new-btn').click()")
    await asyncio.sleep(2.5)
    other = await page.evaluate("() => document.querySelectorAll('#ah-outputs-timeline .ah-out-card').length")
    now = await asyncio.to_thread(_get, base, "/api/sessions")
    new_id = now.get("active_id")
    if new_id and new_id != st["sid"] and new_id not in st.get("before", []):
        try:
            await asyncio.to_thread(_get, base, f"/api/sessions/{new_id}", "DELETE")
        except Exception:
            pass
    await harness["driver"].screenshot("batch1218_a_pod_new_session_empty")
    return {"ok": bool(mine >= 1 and saved >= 1 and other == 0 and dup_any == 0),
            "evidence": f"cards in this session={mine}; output records saved in session={saved}; cards in a new session={other}; "
                        f"same image listed twice (most seen at once)={dup_any}"}


async def _check_run_done(harness: dict) -> dict:
    status = await aflow.step_wait_run_done(harness, LABEL, extra_wait_s=120.0)
    return {"ok": status == "done", "evidence": f"agent run status={status!r}"}


async def _check_no_repeats(harness: dict) -> dict:
    """User request 2026-12-18: while a pod runs, the GPU name, the money spent, the hourly price and the step
    count each appear once (top bar + pod card + outputs), and the top bar shows only the dot on Create."""
    samples = _s(harness).get("rep_samples") or []
    bad = [r for r in samples if r.get("gpuTimes", 0) > 1 or r.get("soFar", 0) > 1 or r.get("perHr", 0) > 1
           or r.get("stepOf", 0) > 1 or r.get("headerText")]
    return {"ok": bool(samples) and not bad,
            "evidence": f"samples while the pod ran={len(samples)}; with a repeat={len(bad)}; example={(bad or samples or [{}])[-1]}"}


checks = [
    {"name": "send prompt in a fresh session & auto-approve plan", "fn": _check_send},
    {"name": "image saved; boot, mid-render and done screenshots", "fn": _check_image},
    {"name": "GPU %, temperature, VRAM, step X of Y, s/step filled from real data", "fn": _check_real_numbers},
    {"name": "Pod card says Done / Stopped and never falls back to the checklist", "fn": _check_done_state},
    {"name": "No repeated pod information (GPU name, cost, price, step once; top bar dot only)", "fn": _check_no_repeats},
    {"name": "agent run completed cleanly", "fn": _check_run_done},
    {"name": "Outputs belong only to this session", "fn": _check_outputs_belong_to_session},
]

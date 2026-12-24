"""Shared pieces of the 2026-12-22 long-form FINAL test cases (batch1222_*).

Everything here READS evidence (logs, queue, files, screenshots); the checks decide PASS/FAIL from it.
Prompts live in scripts/test/results/b1222_prompts.json (explicit, NOT committed).

STALL PLAYBOOK (user mandate 2026-12-22) - what drive_run does at the common stall points; every step prints an
"ATTENTION:" line (wakes the stall watcher) and nothing waits out the case timer:
1. GENERATION FAILURE = FAST FAIL. Every 3 s the log since the prompt is scanned for "[GenQueue] Job ... FAILED",
   "Generation failed for prompt", "Progress STALLED" and 'Plan sheet state is now "failed"'. On the first hit:
   ATTENTION, classify (watchdog stall with the s/it from the pod's comfyui.log | out of memory | missing model/node |
   cascade from an earlier job), save a screenshot + the pod-log tail (results/frames/<label>/), terminate the pod
   and end the check at once as an APP issue (the case teardown then verifies 0 pods).
2. REFUSAL / NON-ANSWER (agent_flow.send_with_refusal_ladder): configuration ladder Haiku -> Sonnet -> everyday; a refusal
   is retried in a NEW session, 3 in a row (first try + 2 retries) move to the next configuration. An empty reply, or a reply with 0 actions and
   0 plan steps and no plan card, is a non-answer: nudged ONCE ("Please go ahead."), then counted like a refusal.
3. NO PLAN WITHIN ~150 s: the long-form / plan card is approved when it shows; with no card, no job and no STEP line
   after 150 s the check ends with ATTENTION (no 200 s wait, no extra nudges).
4. BOOT: a pod that has not booted when the app's own 180 s limit fires is the app's normal re-race: keep going, fail
   only when the app gives up ("BOOT FAILURE" / no pod after re-race).
5. EVERY exit goes through paid_teardown: pod terminated, REST kill of leftovers, 0 pods verified in the log.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import time
from pathlib import Path

from helpers import agent_flow as aflow
from helpers.b1213 import ROOT, blog, lines_since, log_lines

SIZES = [(1920, 1080), (2560, 1440)]
PROMPTS = ROOT / "scripts" / "test" / "results" / "b1222_prompts.json"
FINISHED = re.compile(r"\[AgentLoop\] Run (\S+) finished with status '([^']+)'")


def st(h: dict, key: str) -> dict:
    return h.setdefault(key, {})


async def shots(harness: dict, label: str, tag: str, scroll_sel: str = "") -> list[str]:
    """One screenshot per screen size (the real window is never resized; AppDriver routes it)."""
    out = []
    page = harness["driver"].page
    for w, hh in SIZES:
        try:
            await page.set_viewport_size({"width": w, "height": hh})
            await asyncio.sleep(1.5)
            if scroll_sel:
                await page.evaluate("(sel) => { const l=[...document.querySelectorAll(sel)]; const e=l[l.length-1]; if(e) e.scrollIntoView({block:'center'}); }", scroll_sel)
                await asyncio.sleep(0.8)
            out.append(await harness["driver"].screenshot(f"{label}_{tag}_{w}"))
        except Exception as exc:  # noqa: BLE001
            blog(label, f"screenshot {tag} {w} failed: {exc}")
    return out


async def paid_setup(harness: dict, label: str, key: str) -> None:
    await aflow.standard_setup(harness, label, ai_config=aflow.LADDER[0])
    s = st(harness, key)
    page = harness["driver"].page
    await page.evaluate("() => { if (window.AH && !window.AH.isOn()) window.AH.setLook(true, 'harness'); window.AH.openPage && window.AH.openPage('create'); }")
    harness["default_model"] = aflow.read_default_model(harness)
    harness["http_post"]("/api/assistant/model", {"model": harness["default_model"]})
    prov = harness["http_get"]("/api/settings/compute-provider") or {}
    s["orig_provider"] = str(prov.get("selected") or "modal")
    s["orig_parked"] = harness["http_get"]("/api/pods/parked") or {}
    qs = harness["http_get"]("/api/queue/settings") or {}
    s["orig_auto_terminate"] = bool(qs.get("auto_terminate", True))
    aflow.pending_update(provider=s["orig_provider"], parked_settings=(s["orig_parked"].get("settings") or {}))
    harness["http_post"]("/api/settings/compute-provider", {"provider": "runpod_pod"})
    harness["http_post"]("/api/pods/parked/settings", {"park_enabled": True, "keep_warm_enabled": False, "keep_warm_minutes": 5, "parked_idle_terminate_minutes": 60})
    harness["http_post"]("/api/queue/auto-terminate", {"enabled": False})
    s["prompts"] = json.loads(PROMPTS.read_text(encoding="utf-8"))
    s["log_start"] = len(log_lines(harness))
    s["t0"] = time.time()
    blog(label, f"setup done: provider runpod_pod (was {s['orig_provider']}), parking ON (harness parks pods between cases)")


async def paid_teardown(harness: dict, label: str, key: str) -> None:
    s = st(harness, key)
    try:
        for fn, tmo in ((harness["terminate_pod"], 90.0),):
            try:
                await asyncio.wait_for(asyncio.to_thread(fn), timeout=tmo)
            except Exception as exc:  # noqa: BLE001
                blog(label, f"terminate_pod note: {exc}")
        try:
            await aflow.step_wait_pod_gone(harness, label, timeout_s=150.0)
        except Exception as exc:  # noqa: BLE001
            blog(label, f"wait pod gone note: {exc}")
        try:
            blog(label, "rest_kill: " + await asyncio.wait_for(asyncio.to_thread(aflow.rest_kill_all_pods), timeout=60.0))
        except Exception as exc:  # noqa: BLE001
            blog(label, f"rest_kill note: {exc}")
        if os.environ.get("CRD_HARNESS_END_OF_RUN") != "1":
            blog(label, "[Harness] Skipping parked-pod terminate-all in the case teardown - pod parked; terminate-all runs at end of run")
        else:
            try:
                harness["http_post"]("/api/pods/parked/terminate-all", {}, timeout=60.0)
            except Exception:  # noqa: BLE001
                pass
        orig = (s.get("orig_parked") or {}).get("settings") or {}
        if orig:
            harness["http_post"]("/api/pods/parked/settings", orig)
        harness["http_post"]("/api/queue/auto-terminate", {"enabled": s.get("orig_auto_terminate", True)})
        harness["http_post"]("/api/settings/compute-provider", {"provider": s.get("orig_provider") or "modal"})
        aflow.pending_clear("provider", "parked_settings")
    finally:
        await aflow.standard_teardown(harness, label)


async def _card_info(page) -> dict:
    return await page.evaluate("""() => {
      const cards = [...document.querySelectorAll('.action-card')];
      const lf = cards.find(c => (c.querySelector('.action-title')||{}).textContent && c.querySelector('.action-title').textContent.includes('Long-form plan'));
      const plan = cards.find(c => !c.classList.contains('agent-readonly') && [...c.querySelectorAll('button')].some(b => /Approve Plan/.test(b.textContent) && !b.disabled));
      const lfBtn = lf ? [...lf.querySelectorAll('button')].find(b => b.textContent.trim() === 'Approve') : null;
      return {titles: cards.map(c => ((c.querySelector('.action-title')||{}).textContent||'').trim()).filter(Boolean),
              lf: !!lf, lfText: lf ? lf.innerText.slice(0, 3500) : '', lfApproveEnabled: !!(lfBtn && !lfBtn.disabled),
              lfStatus: lf ? ((lf.querySelector('.action-status')||{}).textContent||'') : '', plan: !!plan};
    }""")


# Fail-fast model check (user mandate 2026-12-22): the prompts name the model, and the plan must pick it. Expected
# model_choice per case label; the first enqueue_generation STEP that names another family stops the run and the pod.
FAMILY_BY_LABEL = {"batch1222_b_": "minimax", "batch1222_c_": "wan22", "batch1222_d_": "wani2vh3", "batch1222_e_": "wanh3", "batch1222_g_": "minimax", "batch1224_a_": "wanh3"}
CHOICE_RE = re.compile(r'"model_choice": "([A-Za-z0-9_\-]+)"')


def chosen_family(lines: list[str]) -> str:
    for ln in lines:
        if "STEP " in ln and "enqueue_generation" in ln:
            m = CHOICE_RE.search(ln)
            if m:
                return m.group(1)
    return ""


FAIL_RE = re.compile(r"(\[GenQueue\] Job \S+ FAILED|\[Server\] Generation failed for prompt|Progress STALLED|Plan sheet state is now \"failed\"|launch REFUSED|STEP \d+/\d+ FAILED)")


def pod_log_tail(n: int = 40) -> tuple[str, str]:
    """(comfyui.log path, last n lines) of the newest pod archive, '' when none."""
    base = ROOT / "dist" / "pod_logs"
    files = sorted(base.glob("*/*/comfyui.log"), key=lambda p: p.stat().st_mtime) if base.exists() else []
    if not files:
        return "", ""
    f = files[-1]
    txt = f.read_text(encoding="utf-8", errors="replace")
    txt = re.sub(r"\x1b\[[0-9;]*m", "", txt).replace("\r", "\n")
    return str(f), "\n".join(txt.splitlines()[-n:])


def classify_failure(line: str, all_lines: list[str]) -> str:
    """Plain-English cause of a generation failure, from the failing log line + the pod's comfyui.log tail."""
    _, tail = pod_log_tail(120)
    blob = line + "\n" + "\n".join(l for l in all_lines[-40:] if "FAILED" in l or "failed" in l)
    spi = re.findall(r"(\d+(?:\.\d+)?)s/it", tail)
    if re.search(r"needs scene \d+'s still|no completed image job|depends on", blob):
        return "CASCADE from an earlier failed job (this video/step needed a still that never finished)"
    if "launch REFUSED" in line:
        return "APP ISSUE: the app refused to launch/reuse a pod (VRAM floor or launch rule) - see the log line"
    if re.search(r"STEP \d+/\d+ FAILED", line):
        return "APP ISSUE: a plan step failed inside the app (not a pod crash) - see the log line"
    if "Progress STALLED" in blob or "Progress stalled" in blob:
        return (f"WATCHDOG STALL: the app cancelled a render with no event for 120 s; the pod's last step speeds were {spi[-3:] or 'unknown'} s/it "
                f"(a step slower than the watchdog means the render was still working)")
    if re.search(r"out of memory|OutOfMemory|CUDA error|OOM", blob + tail, re.I):
        return "POD CRASH / OUT OF MEMORY (see the pod-log tail)"
    if re.search(r"missing|not found|No such file|ModuleNotFound|Value not in list|Cannot find|IMPORT FAILED", blob + tail, re.I):
        return "MISSING MODEL OR NODE (see the pod-log tail)"
    return "UNCLASSIFIED generation failure (see the log line and the pod-log tail)"


# ---- GPU pin + sold-out fallback (user mandate 2026-12-23) ----
SOLD_OUT_RE = re.compile(
    r"(Selected GPU '[^']*' is sold out|sold out right now|sold out"
    r"|had capacity right now|no longer any instances|exhausted by availability"
    r"|early launch FAILED.*capacity)", re.I)
CAP_WAIT_S = 30.0          # wait before every capacity retry (user mandate 2026-12-24)
CAP_TRIES_PER_CARD = 3     # retries on one card before the next card is tried
MAX_PRICE_PER_H = 1.25


def _gpu_pat(name: str) -> str:
    return r"(?<![A-Za-z0-9])" + re.escape(name) + r"(?![A-Za-z0-9])"


def _gpu_fallbacks() -> list[str]:
    return [x.strip() for x in os.getenv("CRD_TEST_GPU_FALLBACK", "").split(",") if x.strip()]


def _pick_gpu_option(labels: list[str], name: str) -> str | None:
    """Option label matching `name` (whole token, so L40 never picks L40S); never above the price cap when the label shows one."""
    for x in labels:
        if not re.search(_gpu_pat(name), x, re.I):
            continue
        m = re.search(r"\$\s*(\d+(?:\.\d+)?)\s*/\s*h", x, re.I)
        if m and float(m.group(1)) > MAX_PRICE_PER_H:
            continue
        return x
    return None


async def setup_gpu(harness: dict, label: str, state: dict) -> None:
    """Pin CRD_TEST_GPU (or the first available CRD_TEST_GPU_FALLBACK when the pin is not offered). Never auto-picks."""
    want = os.getenv("CRD_TEST_GPU", "").strip()
    if not want:
        return
    page = harness["driver"].page
    labels = await page.evaluate("() => [...document.querySelectorAll('#gpu-select option')].map(o => o.textContent)")
    print(f"[harness {label}] GPU options: {labels}", flush=True)
    hit = _pick_gpu_option(labels, want)
    if not hit:
        for fb in _gpu_fallbacks():
            hit = _pick_gpu_option(labels, fb)
            if hit:
                print(f"[harness {label}] GPU '{want}' not offered -> pinned fallback '{fb}'", flush=True)
                break
    if not hit:
        raise RuntimeError(f"GPU '{want}' (and fallbacks {_gpu_fallbacks()}) is not in the dropdown - stopping (no other GPU is picked)")
    await harness["driver"].set_gpu(hit)
    state["gpu"] = hit
    harness["_gpu_current"] = hit


async def maybe_gpu_fallback(harness: dict, label: str, lines: list[str]) -> None:
    """GPU-capacity failure (user mandate 2026-12-24: never freeze, retry): wait 30 s, press the app's own Retry on the SAME pinned
    card up to 3 times, then switch the dropdown to the next CRD_TEST_GPU_FALLBACK card and do the same, then cycle back to the pinned card.
    Only the pinned card and the fallbacks are ever used. Runs until the case timer ends (the caller's loop)."""
    cur = harness.get("_gpu_current")
    if not cur:
        return
    done = harness.setdefault("_gpu_sold_seen", set())
    # 2026-12-24 (run 7): one rejected LEG of a parallel race ("RACE: ... rejected") is normal - the other leg may be ACCEPTED in the
    # same second. Only a whole-launch failure counts; a leg rejection is ignored, and nothing is pressed while a pod was accepted.
    new = [ln for ln in lines if SOLD_OUT_RE.search(ln) and ln not in done and not re.search(r"RACE: .*rejected", ln)]
    done.update(ln for ln in lines if re.search(r"RACE: .*rejected", ln))
    if not new:
        return
    _all = log_lines(harness)
    try:
        _since = max(i for i, ln in enumerate(_all) if ln in new)
    except ValueError:
        _since = max(0, len(_all) - 200)
    if any("RACE WINNER is now the session pod" in ln or ("RACE:" in ln and "ACCEPTED" in ln) for ln in _all[max(0, _since - 5):]):
        done.update(new)
        blog(label, "GPU capacity line seen, but a pod was ACCEPTED around it - no retry (pressing Retry would terminate that pod).")
        return
    done.update(new)
    driver = harness["driver"]
    page = driver.page
    labels = await page.evaluate("() => [...document.querySelectorAll('#gpu-select option')].map(o => o.textContent)")
    cycle = []
    for nm in [os.getenv("CRD_TEST_GPU", "").strip()] + _gpu_fallbacks():
        opt = _pick_gpu_option(labels, nm) if nm else None
        if opt and opt not in cycle:
            cycle.append(opt)
    if cur not in cycle:
        cycle.append(cur)
    tries = harness.setdefault("_gpu_tries", {})
    n_events = harness["_gpu_events"] = harness.get("_gpu_events", 0) + 1
    if tries.get(cur, 0) >= CAP_TRIES_PER_CARD:
        nxt = cycle[(cycle.index(cur) + 1) % len(cycle)]
        tries[nxt] = 0
        if nxt != cur:
            await driver.set_gpu(nxt)
            harness["_gpu_current"] = nxt
        msg = f"[harness {time.strftime('%H:%M:%S')}] GPU capacity: '{cur}' had no capacity after {CAP_TRIES_PER_CARD} retries -> switching to '{nxt}' (event {n_events})"
        cur = nxt
    else:
        msg = f"[harness {time.strftime('%H:%M:%S')}] GPU capacity: no capacity on '{cur}' (event {n_events}, retry {tries.get(cur, 0) + 1} of {CAP_TRIES_PER_CARD} on this card)"
    blog(label, msg)
    print(msg + f" - waiting {CAP_WAIT_S:.0f} s, then pressing the app's Retry", flush=True)
    _n_before = _since
    await asyncio.sleep(CAP_WAIT_S)
    tries[cur] = tries.get(cur, 0) + 1
    # 2026-12-24 fix: the app's own retry may already have WON a pod during the 30 s wait; pressing Retry then terminated that pod (run 7).
    _won = [ln for ln in log_lines(harness)[_n_before:] if "RACE WINNER is now the session pod" in ln or "RACE:" in ln and "ACCEPTED" in ln]
    if _won:
        ok = False
        blog(label, "GPU capacity: a pod was accepted during the wait - NOT pressing Retry (it would terminate that pod): " + _won[-1].strip()[-160:])
    else:
        ok = await driver.click_selector("#btn-stall-retry")
    # the failure prints 3 lines; mark every one that exists now as handled so one failure is never counted twice
    for ln in log_lines(harness):
        if SOLD_OUT_RE.search(ln):
            done.add(ln)
    m2 = f"[harness {time.strftime('%H:%M:%S')}] GPU capacity: retry pressed on '{cur}' (try {tries[cur]} of {CAP_TRIES_PER_CARD} on this card, clicked={ok})"
    blog(label, m2)
    print(m2, flush=True)
    try:
        import live as _l  # noqa: PLC0415
        _l.attention("stuck", f"GPU capacity: no capacity on a card; harness is retrying ({m2})")
    except Exception:  # noqa: BLE001
        print("ATTENTION: [stuck] GPU capacity retry", flush=True)


async def fast_fail(harness: dict, label: str, key: str, tag: str, line: str, all_lines: list[str], terminate: bool = True) -> dict:
    """First generation-failure line: ATTENTION + classification + screenshot + pod-log tail + pod terminated."""
    cause = classify_failure(line, all_lines)
    live_attention = None
    try:
        import live as live_attention  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        pass
    msg = f"GENERATION FAILED (APP issue): {cause} | {line.strip()[-200:]}"
    if live_attention is not None:
        live_attention.attention("fail", msg)
    else:
        print("ATTENTION: [fail] " + msg, flush=True)
    out = {"cause": cause, "line": line.strip()[-300:], "screens": [], "pod_log": ""}
    try:
        out["screens"] = await shots(harness, label, f"{tag}_FAILED")
    except Exception as exc:  # noqa: BLE001
        blog(label, f"fast-fail screenshot failed: {exc}")
    path, tail = pod_log_tail(40)
    if tail:
        d = ROOT / "scripts" / "test" / "results" / "frames" / f"{label}{key}"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{tag}_pod_log_tail.txt").write_text(f"{path}\n{tail}\n", encoding="utf-8")
        out["pod_log"] = str(d / f"{tag}_pod_log_tail.txt")
    if not terminate:
        blog(label, "a job failed: run continues, pod kept alive (waiting for the app/AI retry)")
        return out
    try:
        await asyncio.wait_for(asyncio.to_thread(harness["terminate_pod"]), timeout=90.0)
        blog(label, "fast fail: pod terminate requested")
    except Exception as exc:  # noqa: BLE001
        blog(label, f"fast fail: terminate note: {exc}")
    return out


async def drive_run(harness: dict, label: str, key: str, prompt: str, tag: str, timeout_s: float, auto_approve_test: bool = False) -> dict:
    """Send the prompt, handle the long-form card + the plan card, wait for the run to finish. Never fails on AI choices; returns the evidence."""
    s = st(harness, key)
    page = harness["driver"].page
    if os.getenv("CRD_TEST_GPU", "").strip() and not harness.get("_gpu_current"):
        blog(label, "the GPU was not pinned by the case setup - pinning CRD_TEST_GPU now (every launch must use the pinned card)")
        await setup_gpu(harness, label, s)
    start = s.get("sent_idx")
    if start is None and harness.get("_ladder_attempt_log_start") is not None and aflow.queue_jobs(harness):
        start = harness["_ladder_attempt_log_start"]   # a job of this run is already queued: do not send again
        s["sent_idx"] = start
    resumed = start is not None
    if resumed and harness.get("_ladder_attempt_log_start") is not None:
        start = max(start, harness["_ladder_attempt_log_start"])   # the last attempt's own start
        s["sent_idx"] = start
    if not resumed:
        start = len(log_lines(harness))
        s["sent_idx"] = start   # set BEFORE sending: a retry_check (even mid-send) must never send the prompt again
    ev = {"start_idx": start, "card_text": "", "card_seen_at": None, "card_status_after": "", "approved_by": "", "run_status": None}
    if not resumed:
        await aflow.send_with_refusal_ladder(
            harness, label, prompt, tag,
            lambda: bool(lines_since(harness, start, "STEP ")) or any(True for _ in aflow.queue_jobs(harness)),
            new_session=True,
        )
        # only log lines of the LAST attempt count (refused attempts also print "Run ... finished")
        start = harness.get("_ladder_attempt_log_start", start)
        s["sent_idx"] = start
        ev["start_idx"] = start
    else:
        blog(label, f"{tag}: resuming the wait for the already-sent prompt (log index {start})")
    t0 = time.time()
    nudged = False
    lf_done = False
    plan_clicks = 0
    _seen_fail: set = set()
    seen_jobs = False
    idle_since = None
    last_periodic = t0
    while time.time() - t0 < timeout_s:
        info = await _card_info(page)
        if time.time() - last_periodic > 300:   # extensive screenshots (user mandate 2026-12-23): Outputs/pod card every 5 min
            last_periodic = time.time()
            try:
                await page.evaluate("() => window.AH.openPage('create')")
                await asyncio.sleep(1.0)
                ev.setdefault("periodic_screens", []).extend(await shots(harness, label, f"{tag}_run_t{int(time.time() - t0):05d}s"))
            except Exception as exc:  # noqa: BLE001
                blog(label, f"periodic screenshot failed: {exc}")
        for _t in info.get("titles") or []:
            if _t not in ev.setdefault("card_titles", []):
                ev["card_titles"].append(_t)
                if re.search(r"default", _t, re.I):
                    ev["default_set_screens"] = await shots(harness, label, f"{tag}_default_set_card")
                    blog(label, f"a default-set style card appeared: '{_t}'")
        if info["lf"] and not lf_done:
            if ev["card_seen_at"] is None:
                ev["card_seen_at"] = time.time()
                ev["card_text"] = info["lfText"]
                ev["screens"] = await shots(harness, label, f"{tag}_longform_card")
                blog(label, "long-form approval card is on screen")
            if auto_approve_test:
                if time.time() - ev["card_seen_at"] > 50:
                    ev["card_status_after"] = info["lfStatus"]
                    ev["approved_by"] = "auto (no click)"
                    lf_done = True
            elif info["lfApproveEnabled"]:
                await page.evaluate("""() => { const c=[...document.querySelectorAll('.action-card')].find(c=>c.querySelector('.action-title')&&c.querySelector('.action-title').textContent.includes('Long-form plan'));
                    const b=[...c.querySelectorAll('button')].find(b=>b.textContent.trim()==='Approve'); if(b) b.click(); }""")
                ev["approved_by"] = "click"
                lf_done = True
                await asyncio.sleep(2.0)
                ev["screens_after"] = await shots(harness, label, f"{tag}_longform_approved")
        elif info["plan"] and plan_clicks < 3:
            await harness["driver"].click_approve_plan(timeout_s=10.0)
            plan_clicks += 1
            blog(label, "clicked Approve Plan")
        # Click the "Approve & Render Video" NOTIFICATION (still-gate banner) once, then check the render starts exactly once.
        if not ev.get("gate_clicked"):
            try:
                _gate = await page.evaluate("""() => { const b=document.getElementById('still-gate-banner'); if(!b||b.hidden||b.style.display==='none') return false;
                    const a=b.querySelector('.still-gate-approve'); if(!a) return false; a.click(); return true; }""")
            except Exception:  # noqa: BLE001
                _gate = False
            if _gate:
                ev["gate_clicked"] = True
                ev["gate_clicked_at_line"] = len(log_lines(harness))
                blog(label, "clicked the 'Approve & Render Video' notification")
        if ev.get("gate_clicked") and not ev.get("gate_checked") and time.time() - t0 > 0:
            _ap = [ln for ln in log_lines(harness)[ev["gate_clicked_at_line"]:] if "Scene stills approved" in ln]
            if _ap:
                ev["gate_checked"] = True
                ev["gate_approve_lines"] = len(_ap)
                if len(_ap) != 1:
                    msg = f"the Approve & Render Video notification produced {len(_ap)} 'Scene stills approved' log lines (expected exactly 1)"
                    try:
                        import live as _l  # noqa: PLC0415
                        _l.attention("fail", msg)
                    except Exception:  # noqa: BLE001
                        print("ATTENTION: [fail] " + msg, flush=True)
                    ev["gate_error"] = msg
                else:
                    blog(label, "notification click started the render exactly once")
        cur_lines = log_lines(harness)[start:]
        want = FAMILY_BY_LABEL.get(label, "")
        got = chosen_family(cur_lines) if want else ""
        if want and got and got != want:
            msg = f"WRONG MODEL: this case needs '{want}' but the plan chose '{got}' - stopping the run and terminating the pod"
            try:
                import live as _l  # noqa: PLC0415
                _l.attention("fail", msg)
            except Exception:  # noqa: BLE001
                print("ATTENTION: [fail] " + msg, flush=True)
            ev["wrong_model"] = msg
            try:
                await asyncio.wait_for(asyncio.to_thread(harness["terminate_pod"]), timeout=90.0)
            except Exception as exc:  # noqa: BLE001
                blog(label, f"wrong-model terminate note: {exc}")
            break
        await maybe_gpu_fallback(harness, label, cur_lines)
        seen_fail = _seen_fail
        for hit in [ln for ln in cur_lines if FAIL_RE.search(ln) and ln not in seen_fail][:1]:
            # user rule 2026-12-23: a failed job does NOT end the case; log it, keep the pod, wait for the retry / the film
            seen_fail.add(hit)
            ev.setdefault("soft_fails", []).append(await fast_fail(harness, label, key, tag + f"_job{len(seen_fail)}", hit, cur_lines, terminate=False))
            idle_since = None
        for ln in cur_lines:
            m = FINISHED.search(ln)
            if m:
                ev["run_status"] = m.group(2)
                break
        # "Run finished" only means the AI's plan is done; the generation runs on in the queue.
        # Finish when the AI run is done AND the queue has been seen with jobs AND is empty again.
        try:
            jobs = active_jobs(harness)
        except Exception:  # noqa: BLE001
            jobs = ["?"]
        if jobs:
            seen_jobs = True
            idle_since = None
        elif ev["run_status"]:
            idle_since = idle_since or time.time()
        _idle_need = 120 if ev.get("soft_fails") else 20   # after a failed job give the AI time to start its retry
        if ev["run_status"] and ((seen_jobs and idle_since and time.time() - idle_since > _idle_need)
                                 or (not seen_jobs and time.time() - t0 > 240 and not info["lf"])):
            break
        if (time.time() - t0 > 150 and not seen_jobs and not info["lf"] and not info["plan"]
                and not lines_since(harness, start, "STEP ") and not aflow.queue_jobs(harness)):
            msg = f"{tag}: no plan, no card, no job and no STEP line {round(time.time() - t0)} s after the prompt - ending the case"
            try:
                import live  # noqa: PLC0415
                live.attention("stuck", msg)
            except Exception:  # noqa: BLE001
                print("ATTENTION: [stuck] " + msg, flush=True)
            ev["no_plan"] = True
            try:
                ev["screens_noplan"] = await shots(harness, label, f"{tag}_NO_PLAN")
            except Exception:  # noqa: BLE001
                pass
            break
        await asyncio.sleep(3.0)
    ev["elapsed_s"] = round(time.time() - t0)
    ev["lines"] = log_lines(harness)[start:]
    return ev


ACTIVE = ("pending", "preparing", "generating", "queued", "running", "")


def active_jobs(harness: dict) -> list[dict]:
    """Queue jobs that are still waiting/running (finished and failed jobs stay in the list)."""
    return [j for j in aflow.queue_jobs(harness) if str((j or {}).get("status") or "").lower() in ACTIVE]


def grep(ev: dict, *needles: str, tail: int = 8, width: int = 230) -> list[str]:
    out = [ln.strip()[-width:] for ln in ev.get("lines", []) if any(n in ln for n in needles)]
    return out[-tail:] if tail else out


def bad_lines(ev: dict) -> list[str]:
    out, in_asyncio = [], False
    for ln in ev.get("lines", []):
        if "[asyncio]" in ln:
            in_asyncio = True   # known Windows noise (ConnectionResetError on a closed socket); its Traceback lines follow
            continue
        if re.match(r"\s*\d{4}-\d\d-\d\d ", ln):
            in_asyncio = False
        if in_asyncio:
            continue
        if re.search(r"\b(ERROR|FAILED|Traceback)\b", ln) and "uvicorn" not in ln:
            out.append(ln.strip()[-230:])
    return out[:12]


# ------------------------------------------------------------------ media, timing and speed review (user mandate 2026-12-22)
import statistics
import subprocess

FF = "ffmpeg"
TIMING_RE = re.compile(r"Video render timing: (\d+) frames at (\d+)x(\d+), (\d+) steps, checkpoint (.+?), LoRAs (.*?), rendered in ([\d.]+) s on (.*?) \(~\$([\d.]+)\)")


def probe(path) -> dict:
    """ffmpeg -i parse (no ffprobe on this machine): canvas, fps, duration, audio, audio/video stream lengths, loudness."""
    path = Path(path)
    t = subprocess.run([FF, "-hide_banner", "-i", str(path)], capture_output=True, text=True).stderr
    d: dict = {"file": path.name, "path": str(path), "mtime": path.stat().st_mtime if path.exists() else 0}
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", t)
    d["dur"] = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0.0
    vm = re.search(r"Video:[^\n]*?[ ,](\d{3,5})x(\d{3,5})[ ,\[]", t)
    d["w"], d["h"] = (int(vm.group(1)), int(vm.group(2))) if vm else (0, 0)
    fm = re.search(r"([\d.]+) fps", t)
    d["fps"] = float(fm.group(1)) if fm else 0.0
    d["audio"] = "Audio:" in t

    def _len(sel: str) -> float:
        r = subprocess.run([FF, "-hide_banner", "-i", str(path), "-map", sel, "-f", "null", "-"], capture_output=True, text=True).stderr
        ts = re.findall(r"time=(\d+):(\d+):([\d.]+)", r)
        return int(ts[-1][0]) * 3600 + int(ts[-1][1]) * 60 + float(ts[-1][2]) if ts else 0.0

    d["v_len"] = _len("0:v:0") if d["w"] else 0.0
    if d["audio"]:
        d["a_len"] = _len("0:a:0")
        r = subprocess.run([FF, "-hide_banner", "-i", str(path), "-map", "0:a:0", "-af", "volumedetect", "-f", "null", "-"], capture_output=True, text=True).stderr
        mv = re.search(r"mean_volume: (-?[\d.]+) dB", r)
        d["mean_db"] = float(mv.group(1)) if mv else None
    return d


def fmt(d: dict) -> str:
    s = f"{d['file']}: {d['w']}x{d['h']} {d['fps']:g}fps {d['dur']:.2f}s"
    if d.get("audio"):
        s += f" audio(len {d.get('a_len', 0):.2f}s vs video {d.get('v_len', 0):.2f}s, mean {d.get('mean_db')} dB)"
    else:
        s += " no-audio"
    return s


def collect_media(harness: dict, key: str, since: float | None = None) -> dict:
    """Videos made since the case started: pieces (_segNN), film shot clips, finals (joined film / single video)."""
    s = st(harness, key)
    t0 = (since if since is not None else s.get("t0", 0)) - 5
    root = ROOT / "dist" / "outputs"
    out = {"pieces": [], "clips": [], "finals": []}
    seg: dict[str, Path] = {}
    for p in sorted(root.rglob("*.mp4"), key=lambda q: q.stat().st_mtime):
        if p.stat().st_mtime < t0 or "ungraded" in p.name:
            continue
        low = str(p).replace("\\", "/").lower()
        m = re.search(r"_seg(\d+)_", p.name)
        if "/shots/" in low:
            out["clips"].append(p)
        elif m:
            k = m.group(1)
            if k not in seg or p.name.endswith("-audio.mp4"):   # prefer the sound version of a piece
                seg[k] = p
        else:
            out["finals"].append(p)
    out["pieces"] = [seg[k] for k in sorted(seg)]
    return out


VIDEOSPEED_CANVAS_RE = re.compile(r"\[VideoSpeed\] .*?render canvas (\d+)x(\d+)")


def timing_rows(lines: list[str]) -> list[dict]:
    """The 'Video render timing' line reports the job's width/height param or the 1344x768 default (app logging quirk), not the
    real render canvas; the real one is the [VideoSpeed] 'render canvas WxH' line logged just before each job."""
    rows = []
    canv = None
    for ln in lines:
        mc = VIDEOSPEED_CANVAS_RE.search(ln)
        if mc:
            canv = (int(mc.group(1)), int(mc.group(2)))
        m = TIMING_RE.search(ln)
        if m:
            fr, w, h, steps, ck, lo, secs, gpu, cost = m.groups()
            if canv:
                w, h = canv   # real render canvas (see docstring)
            rows.append({"frames": int(fr), "w": int(w), "h": int(h), "steps": int(steps), "ckpt": ck, "loras": lo,
                         "secs": float(secs), "gpu": gpu, "cost": float(cost), "s_step": float(secs) / max(int(steps), 1)})
    return rows


def pod_speed(since: float) -> dict:
    """s/it values from the newest pod comfyui.log written since `since` (sampling speed measured by the pod itself)."""
    base = ROOT / "dist" / "pod_logs"
    files = [p for p in base.glob("*/*/comfyui.log") if p.stat().st_mtime >= since - 60] if base.exists() else []
    if not files:
        return {"file": "", "vals": []}
    f = sorted(files, key=lambda p: p.stat().st_mtime)[-1]
    txt = re.sub(r"\x1b\[[0-9;]*m", "", f.read_text(encoding="utf-8", errors="replace")).replace("\r", "\n")
    vals = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)s/it", txt)]
    vals += [1.0 / float(x) for x in re.findall(r"(\d+(?:\.\d+)?)it/s", txt) if float(x) > 0]
    return {"file": str(f), "vals": vals}


def speed_notes(label: str, tag: str, rows: list[dict], since: float, wall_s: float) -> list[str]:
    notes = []
    for i, r in enumerate(rows, 1):
        notes.append(f"{tag} job {i}: {r['frames']} frames {r['w']}x{r['h']} {r['steps']} steps -> {r['secs']:.1f} s = {r['s_step']:.1f} s/step "
                     f"(whole job incl. load/upscale/interp) on {r['gpu']} ~${r['cost']:.3f}")
    ps = pod_speed(since)
    if ps["vals"]:
        v = ps["vals"]
        notes.append(f"{tag} pod comfyui.log sampling: {len(v)} readings, median {statistics.median(v):.1f} s/it, min {min(v):.1f}, max {max(v):.1f}")
    else:
        notes.append(f"{tag} pod comfyui.log: no s/it readings found (file '{ps['file'] or 'none archived yet'}')")
    tot = sum(r["secs"] for r in rows)
    notes.append(f"{tag} TOTAL render time {tot:.0f} s over {len(rows)} job(s); step wall time {wall_s:.0f} s")
    try:
        import live  # noqa: PLC0415
        for n in notes:
            live.add_note(f"[{label}] {n}")
    except Exception:  # noqa: BLE001
        pass
    return notes


def join_frames(label: str, key: str, v: dict, join_times: list[float]) -> list[str]:
    """Frames: first, middle, last and a pair around every join; plus a contact sheet. Returns the saved file names."""
    out_dir = ROOT / "scripts" / "test" / "results" / "frames" / f"{label}{key}"
    out_dir.mkdir(parents=True, exist_ok=True)
    p = Path(v["path"])
    dur = v["dur"]
    pts = {"first": 0.05, "mid": dur / 2, "last": max(dur - 0.1, 0)}
    for i, j in enumerate(join_times, 1):
        pts[f"join{i}a"] = max(j - 0.25, 0)
        pts[f"join{i}b"] = min(j + 0.25, max(dur - 0.05, 0))
    saved = []
    for tag, t in pts.items():
        f = out_dir / f"{p.stem}_{tag}.png"
        subprocess.run([FF, "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{t:.2f}", "-i", str(p), "-frames:v", "1", str(f)])
        saved.append(f.name)
    subprocess.run([FF, "-hide_banner", "-loglevel", "error", "-y", "-i", str(p), "-vf", f"fps=8/{max(dur, 1):.2f},scale=320:-1,tile=4x2",
                    "-frames:v", "1", str(out_dir / f"{p.stem}_sheet.png")])
    return saved


def media_review(harness: dict, label: str, key: str) -> list[str]:
    """Probe every video of the case and extract frames of the finals (joins from the piece/shot lengths)."""
    s = st(harness, key)
    media = collect_media(harness, key)
    res = []
    for kind in ("pieces", "clips", "finals"):
        for p in media[kind]:
            res.append(f"{kind[:-1]} {fmt(probe(p))}")
    pieces = [probe(p) for p in media["pieces"]] or [probe(p) for p in media["clips"]]
    for v in [probe(p) for p in media["finals"]]:
        if v["dur"] <= 0:
            continue
        cum, joins = 0.0, []
        for pc in pieces[:-1]:
            cum += pc["dur"]
            if cum < v["dur"]:
                joins.append(cum)
        if not joins:
            n = max([int(x) for x in re.findall(r"expected (\d+) piece", " ".join((s.get("ev") or {}).get("lines", [])))] or [1])
            joins = [v["dur"] * i / n for i in range(1, n)]
        res.append(f"frames of {v['file']}: {join_frames(label, key, v, joins)}")
    blog(label, "media review: " + " | ".join(res))
    return res


def assert_media(harness: dict, label: str, key: str, cfg: dict, ev: dict, tag: str) -> tuple[list[str], list[str]]:
    """Render canvas vs final canvas, render fps vs final fps, sound + sync, joins, seeds, speed. Returns (problems, notes)."""
    probs, notes = [], []
    s = st(harness, key)
    rows = timing_rows(ev.get("lines", []))
    media = collect_media(harness, key, since=ev.get("t_start") or s.get("t0"))
    pieces = [probe(p) for p in media["pieces"]]
    clips = [probe(p) for p in media["clips"]]
    finals = [probe(p) for p in media["finals"]]
    parts = pieces or clips
    for d in parts:
        notes.append("piece " + fmt(d))
    for d in finals:
        notes.append("FINAL " + fmt(d))
    if cfg.get("expect_timing", True):
        notes += speed_notes(label, tag, rows, ev.get("t_start") or s.get("t0", 0), ev.get("elapsed_s") or 0)
        if not rows:
            probs.append("no 'Video render timing' line in the log (cannot compute s/step)")
    final = max(finals, key=lambda d: d["w"] * d["h"]) if finals else (parts[-1] if parts else None)
    if final is None:
        probs.append("no video file found in outputs for this run")
        return probs, notes
    # canvas: render small, final upscaled (NEW default). Fail when not upscaled.
    rc = cfg.get("render_canvas")
    fs = bool(cfg.get("full_size"))
    if fs:
        # FULL-SIZE mode (user decision 2026-12-22): every shot renders at the full canvas, NO upscaler stage at all.
        for r in rows:
            if rc and (r["w"], r["h"]) != tuple(rc):
                probs.append(f"render canvas {r['w']}x{r['h']}, expected the FULL canvas {rc[0]}x{rc[1]}")
        notes.append("canvas (full size): renders " + str(sorted({(r['w'], r['h']) for r in rows})) + f" -> final {final['w']}x{final['h']}")
        if rc and (abs(final["w"] - rc[0]) > 8 or abs(final["h"] - rc[1]) > 8):
            probs.append(f"final canvas {final['w']}x{final['h']} is not the full canvas {rc[0]}x{rc[1]}")
        fv = grep(ev, "FlashVSR", "SeedVR2", "Video upscale target", tail=4, width=200)
        notes.append("VideoSpeed lines: " + " | ".join(grep(ev, "[VideoSpeed]", tail=8, width=260)))
        bad_up = [x for x in fv if "off" not in x.lower() and "none" not in x.lower()]
        if bad_up:
            probs.append("an upscaler stage appears in the log (must be none): " + " | ".join(bad_up))
        rc = None
    for r in ([] if fs else rows):
        if rc and r["w"] * r["h"] > rc[0] * rc[1]:
            probs.append(f"render canvas {r['w']}x{r['h']} is bigger than the expected small render canvas {rc[0]}x{rc[1]} (not rendered small)")
            break
    if rows and not fs:
        rmax = max(rows, key=lambda r: r["w"] * r["h"])
        notes.append(f"canvas: render {rmax['w']}x{rmax['h']} -> final {final['w']}x{final['h']}")
        if final["w"] * final["h"] <= rmax["w"] * rmax["h"]:
            probs.append(f"final canvas {final['w']}x{final['h']} is NOT larger than the render canvas {rmax['w']}x{rmax['h']} - the upscale did not happen")
    up = grep(ev, "Video upscale target", "Video upscaler:", tail=3, width=200)
    notes.append("upscale log: " + " | ".join(up))
    if not up and not fs:
        probs.append("no 'Video upscale target' / 'Video upscaler' log line - the final was not upscaled")
    elif not fs:
        m = re.search(r"-> (\d+)x(\d+)", " ".join(up))
        if m and (abs(final["w"] - int(m.group(1))) > 8 or abs(final["h"] - int(m.group(2))) > 8):
            probs.append(f"final canvas {final['w']}x{final['h']} differs from the logged upscale target {m.group(1)}x{m.group(2)}")
    # fps: render fps (implied by frames / piece length) vs final fps
    ffps = cfg.get("final_fps", 24)
    if abs(final["fps"] - ffps) > 0.6:
        probs.append(f"final fps {final['fps']:g}, expected {ffps}")
    if rows and parts:
        if len(rows) == len(parts):
            imp = [round(r["frames"] / p["dur"], 1) for r, p in zip(rows, parts) if p["dur"] > 0]
        else:
            tot_d = sum(p["dur"] for p in parts)
            imp = [round(sum(r["frames"] for r in rows) / tot_d, 1)] if tot_d else []
        notes.append(f"render fps implied by frames/length: {imp} -> final {final['fps']:g} fps")
        # Only Wan renders below the final fps (then RIFE); H3/MiniMax stay at the final fps (no fps input).
        rfps = cfg.get("render_fps") or ffps
        if imp and any(abs(x - rfps) > 3 for x in imp):
            probs.append(f"render fps {imp}, expected about {rfps}")
    low = (cfg.get("render_fps") or ffps) < ffps - 1
    rife = grep(ev, "rife", "FrameInterpolat", "interpolation x", tail=2, width=200)
    notes.append("interpolation log: " + " | ".join(rife))
    if low and not rife:
        probs.append("no interpolation (RIFE/FrameInterpolate) log line")
    # sound + sync
    if cfg.get("sound"):
        if not final.get("audio"):
            probs.append("the final film has no audio stream")
        else:
            gap = abs(final.get("a_len", 0) - final.get("v_len", 0))
            if gap > 0.5:
                probs.append(f"audio/video length differ by {gap:.2f} s (audio {final.get('a_len'):.2f}, video {final.get('v_len'):.2f}) - out of sync")
            if final.get("mean_db") is None or final["mean_db"] < -60:
                probs.append(f"the audio is silent (mean {final.get('mean_db')} dB)")
    n_pieces = max([int(x) for x in re.findall(r"expected (\d+) piece", " ".join(grep(ev, "[Recipe] expected", tail=0)))] or [1])
    notes.append(f"pieces planned {n_pieces}, piece/clip files {len(parts)}, finals {len(finals)}")
    if cfg.get("min_pieces", 1) > 1 and len(parts) < cfg["min_pieces"] and len(finals) < 1:
        probs.append(f"expected >= {cfg['min_pieces']} piece files, found {len(parts)}")
    seeds = re.findall(r"registered: .*?seed (\d+)", " ".join(grep(ev, "[Film] Shot", tail=0, width=400)))
    seeds += [x[0] for x in re.findall(r"seeds Wan (\d+) / refine (\d+) / sound (\d+)", " ".join(grep(ev, "seeds Wan", tail=0, width=400)))]
    notes.append(f"seeds seen: {seeds}")
    if len(seeds) > 1 and len(set(seeds)) < len(seeds):
        probs.append(f"seeds are not distinct per shot/piece: {seeds}")
    s.setdefault("media", {})[tag] = {"final": final, "parts": parts}
    return probs, notes


def cast_names(card_text: str) -> list[str]:
    names, on = [], False
    for ln in (card_text or "").splitlines():
        t = ln.strip()
        if not t:
            if names:
                on = False
            continue
        low = t.lower()
        if low.startswith("cast"):
            on = True
            rest = t.split(":", 1)[1].strip() if ":" in t else ""
            if rest:
                names += [re.split(r"[\(:\-]", x)[0].strip() for x in rest.split(",") if x.strip()]
            continue
        if on and low.startswith(("script", "shot", "estimate", "total", "scene")):
            on = False
            continue
        if on:
            nm = re.split(r"[\(:\-]", t)[0].strip()
            if nm and len(nm) < 40:
                names.append(nm)
    return [n for n in names if n][:6]


async def wait_jobs(harness: dict, label: str, key: str, tag: str, start_idx: int, timeout_s: float, appear_s: float = 90.0) -> dict:
    """After a UI action queued work: wait for a job to appear and the queue to drain; fast-fail on a generation failure."""
    t0 = time.time()
    seen, idle = False, None
    while time.time() - t0 < timeout_s:
        cur = log_lines(harness)[start_idx:]
        hit = next((ln for ln in cur if FAIL_RE.search(ln)), None)
        if hit:
            return {"fast_fail": await fast_fail(harness, label, key, tag, hit, cur), "elapsed": round(time.time() - t0)}
        if active_jobs(harness):
            seen, idle = True, None
        elif seen:
            idle = idle or time.time()
            if time.time() - idle > 15:
                return {"ok": True, "elapsed": round(time.time() - t0), "lines": cur}
        elif time.time() - t0 > appear_s:
            msg = f"{tag}: no job appeared {appear_s:.0f} s after the click"
            try:
                import live  # noqa: PLC0415
                live.attention("stuck", msg)
            except Exception:  # noqa: BLE001
                print("ATTENTION: [stuck] " + msg, flush=True)
            return {"no_job": True, "elapsed": round(time.time() - t0), "lines": cur}
        await asyncio.sleep(3.0)
    return {"timeout": True, "elapsed": round(time.time() - t0), "lines": log_lines(harness)[start_idx:]}


def wait_failed_text(w: dict) -> str:
    if w.get("fast_fail"):
        return f"generation failed (APP issue): {w['fast_fail']['cause']} | {w['fast_fail']['line']}"
    if w.get("no_job"):
        return "no job was queued after the click"
    if w.get("timeout"):
        return f"queue did not drain within the time limit ({w['elapsed']} s)"
    return ""


def film_group(harness: dict, since_ts: float = 0.0) -> tuple[str, dict]:
    """The newest film. With `since_ts` only a film CREATED at or after that moment (this run) counts; an old film is never returned."""
    data = harness["http_get"]("/api/films") or {}
    rows = data if isinstance(data, list) else (data.get("films") or data.get("list") or [])
    rows = [r for r in rows if isinstance(r, dict) and r.get("group")]
    if since_ts:
        _since = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(since_ts - 2))
        _old = [r for r in rows if str(r.get("created") or r.get("updated") or "") < _since]
        if _old:
            print(f"[lf1222] film check: ignoring {len(_old)} film(s) created before this run started ({_since}).", flush=True)
        rows = [r for r in rows if str(r.get("created") or r.get("updated") or "") >= _since]
    if not rows:
        return "", {}
    g = sorted(rows, key=lambda r: str(r.get("updated") or ""))[-1]["group"]
    rec = harness["http_get"](f"/api/films/{g}") or {}
    return g, (rec.get("film") if isinstance(rec.get("film"), dict) else rec)


async def tl_click(page, sel: str) -> bool:
    return bool(await page.evaluate("(s) => { const e = document.querySelector(s); if (!e || e.disabled) return false; e.click(); return true; }", sel))


def basic_problems(ev: dict, cfg_: dict) -> tuple[list[str], list[str]]:
    probs, notes = [], []
    notes.append(f"run status={ev['run_status']} after {ev.get('elapsed_s')} s")
    if ev["run_status"] != "done":
        probs.append(f"run did not finish 'done' (status {ev['run_status']})")
    exp = grep(ev, "[Recipe] expected", tail=4)
    notes.append("pieces: " + " | ".join(exp))
    m = re.findall(r"expected (\d+) piece", " ".join(exp))
    n_pieces = max([int(x) for x in m] or [1])
    if cfg_.get("min_pieces", 1) > n_pieces:
        probs.append(f"expected >= {cfg_['min_pieces']} pieces, plan has {n_pieces}")
    joins = grep(ev, "[VideoStitch] join", tail=0)
    notes.append(f"joins: {len(joins)} {joins[:3]}")
    if n_pieces > 1 and len(joins) < n_pieces - 1 and not grep(ev, "[Film] Join of", tail=1):   # 2026-12-23: film join of one-piece shots has no segment-join lines
        probs.append(f"{n_pieces} pieces but only {len(joins)} '[VideoStitch] join' lines")
    if any("could not drop" in j for j in joins):
        probs.append("a join could not drop the overlap frames")
    for needle, why in cfg_.get("must_log", []):
        hits = grep(ev, needle, tail=2)
        if not hits and needle == "[VideoStitch]":
            hits = grep(ev, "[Film] Join of", tail=2)   # 2026-12-23: a film of N one-piece shots is joined by the film store, not by the segment joiner
        notes.append(f"{why}: {hits[:1] or 'NOT SEEN'}")
        if not hits:
            probs.append(f"missing log evidence: {why} ('{needle}')")
    if cfg_.get("pseudo_per_piece"):
        ph = grep(ev, "pseudo-hybrid from previous last frame", tail=0)
        notes.append(f"pseudo-hybrid piece lines: {len(ph)} {ph[:4]}")
        if n_pieces > 1 and len(ph) < n_pieces - 1:
            probs.append(f"{n_pieces} pieces but only {len(ph)} pseudo-hybrid piece lines (need >= {n_pieces-1})")
        seeds = re.findall(r"seeds Wan (\d+) / refine (\d+) / sound (\d+)", " ".join(ph))
        notes.append(f"seeds per piece: {seeds}")
        if len(set(x[0] for x in seeds)) < len(seeds):
            probs.append("Wan seeds not distinct per piece")
    notes.append("early/floor: " + " | ".join(grep(ev, "Early VIDEO pod start", "Per-job VRAM floor", tail=3, width=200)))
    notes.append("boot: " + " | ".join(grep(ev, "boot limit", "Boot limit", "became ready", "Pod is ready", "Pod ready", tail=3, width=200)))
    notes.append("film: " + " | ".join(grep(ev, "[Films]", "[FilmStore]", "[Film]", tail=4, width=180)))
    notes.append("sound/refine: " + " | ".join(grep(ev, "pseudo_sound", "sound pass", "Pseudo-hybrid", tail=4, width=180)))
    bl = bad_lines(ev)
    if bl:
        notes.append("ERROR/FAILED lines: " + " || ".join(bl))
        probs.append(f"{len(bl)} ERROR/FAILED log line(s)")
    return probs, notes


def build_checks(harness_key: str, label: str, prompt_key: str, cfg: dict) -> list[dict]:
    """Paid run (all features together), optional follow-up prompt, optional film-studio steps, UI review."""

    async def run_one(harness: dict, key_: str, pkey: str, tag: str, cfg_: dict, follow: bool = False) -> dict:
        s = st(harness, harness_key)
        t_start = time.time()
        if follow:
            harness["_ladder_attempt_log_start"] = None   # a follow-up prompt is a NEW send in the same chat session
        ev = await drive_run(harness, label, key_, s["prompts"][pkey], tag, cfg_.get("timeout_s", 1500.0),
                             auto_approve_test=bool(cfg_.get("auto_approve_test")))
        ev["t_start"] = t_start
        s["ev_" + tag] = ev
        if not follow:
            s["ev"] = ev
        ff = ev.get("fast_fail")
        soft_notes = [f"job failure (soft, run continued): {x['cause']} | {x['line']}" for x in ev.get("soft_fails", [])]
        if ff:
            return {"ok": False, "evidence": f"APP ISSUE - generation failed, case ended at once: {ff['cause']} | log: {ff['line']} | "
                    f"screens {ff['screens']} | pod-log tail {ff['pod_log']} | elapsed {ev.get('elapsed_s')} s", "ev": ev}
        if ev.get("wrong_model"):
            return {"ok": False, "evidence": "APP/PROMPT ISSUE - " + ev["wrong_model"], "ev": ev}
        if ev.get("no_plan"):
            return {"ok": False, "evidence": f"AI did not produce a plan/card/job within 150 s (screens {ev.get('screens_noplan')}); elapsed {ev.get('elapsed_s')} s", "ev": ev}
        probs, notes = basic_problems(ev, cfg_)
        notes += soft_notes
        mp, mn = await asyncio.to_thread(assert_media, harness, label, harness_key, cfg_, ev, tag)
        probs += mp
        notes += mn
        card = ev.get("card_text") or ""
        if cfg_.get("expect_card"):
            if not card:
                probs.append("the long-form approval card never appeared")
            else:
                notes.append("card: " + card.replace("\n", " / ")[:700])
        if cfg_.get("expect_cast"):
            names = cast_names(card)
            s["cast"] = names
            notes.append(f"cast on the card: {names}")
            if "cast" not in card.lower():
                probs.append("the plan card shows no cast (the AI must invent one - the user has no saved characters)")
            bad = grep(ev, "ADDED missing LoRA", "SET missing face reference", "PREPENDED missing trigger", tail=3, width=200)
            if bad:
                probs.append(f"a saved/library character was applied (the user has none): {bad}")
            notes.append("cast/face lines: " + " | ".join(grep(ev, "cast sheet", "[FaceSwap]", "video_face_swap", tail=4, width=200)))
        if cfg_.get("auto_approve_test"):
            starts = grep(ev, "auto-approv", "Auto-approv", tail=2)
            notes.append(f"auto-approve lines: {starts or 'NOT SEEN'}")
            if not starts:
                probs.append("no auto-approve log line after the 30 s wait")
        if ev.get("card_titles"):
            notes.append(f"cards seen: {ev['card_titles']}; default-set card screens: {ev.get('default_set_screens') or 'none appeared'}")
        return {"ok": not probs, "evidence": ("PROBLEMS: " + "; ".join(probs) + " || " if probs else "") + " || ".join(notes), "ev": ev}

    async def check_run(harness: dict) -> dict:
        r = await run_one(harness, harness_key, prompt_key, prompt_key, cfg)
        r.pop("ev", None)
        return r

    async def check_follow(harness: dict) -> dict:
        f = cfg["follow_up"]
        s = st(harness, harness_key)
        first = s.get("ev") or {}
        if not first:
            return {"ok": False, "evidence": "the first run did not happen (nothing to make longer)"}
        if first.get("fast_fail") or first.get("no_plan"):
            return {"ok": False, "evidence": "skipped: the first run failed already"}
        r = await run_one(harness, harness_key + "2", f["prompt_key"], f["prompt_key"], {**cfg, **f.get("cfg", {})}, follow=True)
        ev2 = r.pop("ev")
        probs = []
        a = sum(x["frames"] for x in timing_rows(first.get("lines", [])))
        b = sum(x["frames"] for x in timing_rows(ev2.get("lines", [])))
        pa = max([int(x) for x in re.findall(r"expected (\d+) piece", " ".join(grep(first, "[Recipe] expected", tail=0)))] or [1])
        pb = max([int(x) for x in re.findall(r"expected (\d+) piece", " ".join(grep(ev2, "[Recipe] expected", tail=0)))] or [1])
        e1 = grep(first, "Early VIDEO pod start", "Per-job VRAM floor", tail=4, width=220)
        e2 = grep(ev2, "Early VIDEO pod start", "Per-job VRAM floor", "pod is already running", tail=4, width=220)
        extra = f" || LONGER: frames run1 {a} -> run2 {b}; pieces {pa} -> {pb}; early/floor run1 {e1} | run2 {e2}"
        if b <= a and pb <= pa:
            probs.append(f"'make it longer' did not make it longer (frames {a} -> {b}, pieces {pa} -> {pb})")
        if not e2:
            probs.append("no early-pod sizing / floor / reuse line for the longer request")
        return {"ok": r["ok"] and not probs, "evidence": ("PROBLEMS: " + "; ".join(probs) + " || " if probs else "") + r["evidence"] + extra}

    async def check_studio(harness: dict) -> dict:
        """Film timeline: open from the card, quick-preview all, final render with the same seeds, re-render one, delete clips."""
        s = st(harness, harness_key)
        page = harness["driver"].page
        probs, notes = [], []
        ev = s.get("ev") or {}
        if ev.get("fast_fail") or ev.get("no_plan") or not ev:
            return {"ok": False, "evidence": "skipped: the film run failed or did not happen"}
        await page.evaluate("() => window.AH.openPage('create')")
        await asyncio.sleep(2.0)
        group, rec = film_group(harness, float(s.get("t0") or 0))
        if not group:
            return {"ok": False, "evidence": "no film this run (no film record created since the run started; an older film is NOT checked)"}
        # Never click Draft all / Finals while the film is still rendering or joining: wait until its status is done (joined) or failed.
        _w0 = time.time()
        while time.time() - _w0 < 1500.0:
            _st = str((rec or {}).get("status") or "")
            if _st in ("done", "failed"):
                break
            await asyncio.sleep(15.0)
            group, rec = film_group(harness, float(s.get("t0") or 0))
        notes.append(f"film status before the studio clicks: {(rec or {}).get('status')} (waited {time.time()-_w0:.0f} s)")
        film_shots = rec.get("shots") or []
        seeds0 = {int(x["shot"]): x.get("seed") for x in film_shots}
        notes.append(f"film '{group}': {len(film_shots)} shot(s), seeds {seeds0}, qualities {[x.get('quality') for x in film_shots]}")
        if len(film_shots) < 2:
            probs.append(f"expected 2 shots (two scenes), the film has {len(film_shots)}")
        if len(set(seeds0.values())) < len(seeds0):
            probs.append(f"shot seeds are not distinct: {seeds0}")
        names = s.get("cast") or []
        if names:
            hit = {n: sum(1 for x in film_shots if n.lower() in str(x.get("prompt") or "").lower()) for n in names}
            notes.append(f"cast names in shot prompts: {hit}")
            if all(v < 2 for v in hit.values()) and len(film_shots) >= 2:
                probs.append(f"no cast name appears in 2+ shot prompts ({hit}) - the cast is not kept consistent across shots")
        opened = await page.evaluate("() => { const b = document.querySelector('[data-tl-open]'); if (b) { b.click(); return true; } return false; }")
        await asyncio.sleep(2.5)
        notes.append(f"timeline opened from the outputs card: {opened}")
        if not opened:
            probs.append("no 'Open timeline' button on the Outputs card")
            return {"ok": False, "evidence": "PROBLEMS: " + "; ".join(probs) + " || " + " || ".join(notes)}
        notes.append("screens opened: " + str(await shots(harness, label, "studio_opened")))

        async def ensure_open(why: str) -> bool:
            """The timeline closes itself (and empties the panel) after some actions: reopen it from the card, same as at the start."""
            have = await page.evaluate("() => { const o = document.getElementById('tl-overlay'); return !!(o && o.offsetParent !== null && o.querySelector('[data-tl]')); }")
            if have:
                return True
            await page.evaluate("() => window.AH.openPage('create')")
            await asyncio.sleep(1.5)
            re_ok = await page.evaluate("() => { const b = document.querySelector('[data-tl-open]'); if (b) { b.click(); return true; } return false; }")
            await asyncio.sleep(2.5)
            notes.append(f"NOTE: the film timeline was closed before '{why}'; reopened from the card: {re_ok}")
            if not re_ok:
                probs.append(f"the film timeline was closed before '{why}' and could not be reopened")
            return bool(re_ok)

        sd0 = ROOT / "dist" / "outputs" / "films" / group / "shots"
        fin0 = ROOT / "dist" / "outputs" / str(rec.get("final_file") or "x")
        snap0 = {}
        for _p in list(sd0.glob("shot_??.mp4")) + [fin0]:
            if _p.is_file():
                _stt = _p.stat()
                snap0[str(_p)] = (_stt.st_mtime, _stt.st_size)
        notes.append(f"finals before Draft all: {[Path(k).name for k in snap0]}")
        # 2026-12-23: paid film tests no longer run the Draft all step (user decision, speed/cost); finals are rendered directly.
        notes.append("Draft all step skipped for paid film tests (user decision 2026-12-23)")
        # approve all + final render with the same seeds
        await page.evaluate("() => document.querySelectorAll('#tl-overlay [data-tl-f=\"approved\"]').forEach(e => { if (!e.checked) e.click(); })")
        await asyncio.sleep(1.0)
        await ensure_open("finals")
        await page.evaluate("() => document.querySelectorAll('#tl-overlay [data-tl-f=\"approved\"]').forEach(e => { if (!e.checked) e.click(); })")
        await asyncio.sleep(1.0)
        i0 = len(log_lines(harness))
        t0 = time.time()
        if not await tl_click(page, '#tl-overlay [data-tl="finals"]'):
            probs.append("the 'Render approved shots at final quality' button is missing or disabled")
        else:
            w = await wait_jobs(harness, label, harness_key + "f", "finals", i0, 1700.0)
            if wait_failed_text(w):
                probs.append("final render: " + wait_failed_text(w))
            else:
                _g, rec3 = film_group(harness, float(s.get("t0") or 0))
                fin = rec3.get("shots") or []
                seeds1 = {int(x["shot"]): x.get("seed") for x in fin}
                notes.append(f"finals took {time.time()-t0:.0f} s; qualities {[x.get('quality') for x in fin]}; seeds {seeds1}")
                rows = timing_rows(w.get("lines", []))
                notes += speed_notes(label, "finals", rows, t0, time.time() - t0)
                if seeds1 != seeds0:
                    probs.append(f"the final render did not keep the same seeds: before {seeds0}, after {seeds1}")
                if any(x.get("quality") != "final" for x in fin):
                    probs.append(f"after the final render some shots are not 'final': {[x.get('quality') for x in fin]}")
                notes.append("re-join lines: " + str([ln.strip()[-160:] for ln in w.get("lines", []) if "[VideoStitch]" in ln][:3]))
                fv = [probe(p) for p in collect_media(harness, harness_key, since=t0 - 5)["finals"]]
                notes += ["after finals " + fmt(d) for d in fv]
                if fv:
                    big = max(fv, key=lambda d: d["mtime"])
                    jt = [sum(float(x.get("seconds") or 0) for x in fin[:k]) for k in range(1, len(fin))]
                    notes.append(f"join frames of the re-joined film: {join_frames(label, harness_key + 'f', big, jt)}")
                    if rows and not cfg.get("full_size") and big["w"] * big["h"] <= max(r["w"] * r["h"] for r in rows):
                        probs.append(f"the re-joined final film {big['w']}x{big['h']} is not larger than the render canvas - no upscale")
                else:
                    probs.append("no re-joined film file appeared after the final render")
            notes.append("screens after finals: " + str(await shots(harness, label, "studio_after_finals")))
        # re-render one shot (same seed)
        await ensure_open("re-render shot 1")
        i0 = len(log_lines(harness))
        t0 = time.time()
        if not await tl_click(page, '#tl-overlay [data-tl="rerender"][data-shot="1"]'):
            probs.append("the shot 1 'Re-render' button is missing or disabled")
        else:
            w = await wait_jobs(harness, label, harness_key + "r", "rerender", i0, 1200.0)
            if wait_failed_text(w):
                probs.append("re-render: " + wait_failed_text(w))
            else:
                _g, rec4 = film_group(harness, float(s.get("t0") or 0))
                s1 = next((x for x in rec4.get("shots") or [] if int(x.get("shot") or 0) == 1), {})
                notes.append(f"re-render took {time.time()-t0:.0f} s; shot 1 seed {s1.get('seed')} (was {seeds0.get(1)}), quality {s1.get('quality')}")
                notes += speed_notes(label, "rerender", timing_rows(w.get("lines", [])), t0, time.time() - t0)
                if s1.get("seed") != seeds0.get(1):
                    probs.append(f"re-render changed the seed ({seeds0.get(1)} -> {s1.get('seed')}) though 'Re-render' means the same seed")
            notes.append("screens after re-render: " + str(await shots(harness, label, "studio_after_rerender")))
        # delete the shot clips (the joined film stays)
        _g, rec5 = film_group(harness, float(s.get("t0") or 0))
        await ensure_open("delete shot clips")
        await tl_click(page, '#tl-overlay [data-tl="delete"]')
        await asyncio.sleep(1.0)
        notes.append("screens delete confirm: " + str(await shots(harness, label, "studio_delete_confirm")))
        await tl_click(page, '#tl-overlay [data-tl="delete-yes"]')
        await asyncio.sleep(4.0)
        sd = ROOT / "dist" / "outputs" / "films" / group / "shots"
        left = [p.name for p in sd.glob("*.mp4")] if sd.exists() else []
        fin_file = ROOT / "dist" / "outputs" / str(rec5.get("final_file") or "x")
        notes.append(f"after delete: {len(left)} shot clip(s) left {left}; final film exists: {fin_file.exists()}")
        if left:
            probs.append(f"shot clips still on disk after 'Delete shot clips': {left}")
        if not fin_file.exists():
            probs.append("the joined film is gone after deleting the shot clips (it must stay)")
        notes.append("screens after delete: " + str(await shots(harness, label, "studio_after_delete")))
        await tl_click(page, '#tl-overlay [data-tl="close"]')
        return {"ok": not probs, "evidence": ("PROBLEMS: " + "; ".join(probs) + " || " if probs else "") + " || ".join(notes)}

    async def check_ui(harness: dict) -> dict:
        s = st(harness, harness_key)
        page = harness["driver"].page
        files, probs = [], []
        await page.evaluate("() => window.AH.openPage('create')")
        await asyncio.sleep(2.0)
        files += await shots(harness, label, "outputs_panel")
        card = await page.evaluate("() => ({video: document.querySelectorAll('video').length, open: document.querySelectorAll('[data-tl-open]').length, outs: document.querySelectorAll('[class*=\"ah-out\"]').length})")
        if not (card["video"] or card["open"] or card["outs"]):
            probs.append(f"no outputs card with the finished video on the Create page ({card})")
        stem = ""
        try:
            fin = (s.get("media") or {}).get(prompt_key, {}).get("final")
            stem = Path(fin["file"]).stem if fin else ""
        except Exception:  # noqa: BLE001
            pass
        html = ""
        try:
            await page.evaluate("() => window.AH.openPage('gallery')")
            await asyncio.sleep(3.0)
            files += await shots(harness, label, "gallery")
            html = await page.evaluate("() => document.body.innerHTML")
            await page.evaluate("() => window.AH.openPage('create')")
            await asyncio.sleep(1.5)
        except Exception as exc:  # noqa: BLE001
            blog(label, f"gallery shot failed: {exc}")
        in_gallery = bool(stem) and stem in html
        opened = await page.evaluate("""() => { const b=document.querySelector('[data-tl-open]'); if(b){ b.click(); return true;} return false; }""")
        await asyncio.sleep(2.5)
        if opened:
            files += await shots(harness, label, "timeline")
        # viewer on the final film: "Clips in this film" band, play a shot, "Back to final film"
        try:
            await page.keyboard.press("Escape")
            await page.evaluate("() => window.AH.openPage('gallery')")
            await asyncio.sleep(3.0)
            tile_ok = await page.evaluate("(stem) => { const t=[...document.querySelectorAll('.ah-tile')].find(x=>(x.dataset.k||'').includes(stem)); if(!t) return false; t.scrollIntoView({block:'center'}); t.click(); return true; }", stem)
            await asyncio.sleep(3.0)
            if tile_ok:
                files += await shots(harness, label, "viewer_final_film")
                band = await page.evaluate("() => { const r=document.getElementById('ah-v-clips'); return r && !r.hidden ? r.querySelectorAll('.afc-tile').length : -1; }")
                files.append(f"clips band tiles={band}")
                if band > 0:
                    await page.evaluate("() => document.querySelector('#ah-v-clips .afc-tile:not(.missing)')?.click()")
                    await asyncio.sleep(3.0)
                    files += await shots(harness, label, "viewer_shot_playing")
                    await page.evaluate("() => document.querySelector('#ah-v-clips .afc-back')?.click()")
                    await asyncio.sleep(2.5)
                    files += await shots(harness, label, "viewer_back_to_final")
                else:
                    probs.append("viewer on the final film shows no 'Clips in this film' band")
            else:
                probs.append(f"final film tile '{stem}' not found in the gallery to open the viewer")
            await page.keyboard.press("Escape")
            await page.evaluate("() => window.AH.openPage('create')")
            await asyncio.sleep(1.5)
        except Exception as exc:  # noqa: BLE001
            blog(label, f"viewer shots failed: {exc}")
        media = await asyncio.to_thread(media_review, harness, label, harness_key)
        files += [f"MEDIA {m}" for m in media]
        films = harness["http_get"]("/api/films") or {}
        return {"ok": not probs, "evidence": ("PROBLEMS: " + "; ".join(probs) + " || " if probs else "") +
                f"outputs card {card}; final '{stem}' in gallery html: {in_gallery}; timeline button present={opened}; /api/films -> {json.dumps(films)[:300]}; screenshots: {files}"}

    out = [{"name": f"{label} paid run: {cfg.get('what', prompt_key)}", "fn": check_run}]
    if cfg.get("follow_up"):
        out.append({"name": f"{label} follow-up: {cfg['follow_up'].get('what', 'make it longer')}", "fn": check_follow})
    if cfg.get("studio"):
        out.append({"name": f"{label} film studio: timeline, draft all, finals same seeds, re-render, delete clips", "fn": check_studio})
    out.append({"name": f"{label} UI review screenshots", "fn": check_ui})
    return out


# live timing: wrap every public helper action (scripts/test/live.py)
try:
    import live as _live
    _live.instrument(__name__)
except Exception:  # noqa: BLE001
    pass

"""CASES: batch1218_k_community_boot_paid

PAID (ONE pod session, one image) - verifies the 2026-12-18 pod & Outputs timeline refinements:
  1 ComfyUI source prefetch race runs during real pod boot
  2 Live pod setup timeline renders in the Outputs panel during boot (screenshot captured)
  3 No "Image not found" error while rendering (soft "Rendering..." shimmer instead)
  4 After generation finishes and pod stops, the pod card turns into a persistent Pod Summary card with real stats
  5 (2026-12-19) The pod is a COMMUNITY GPU picked by hand (CRD_TEST_GPU, default "RTX 3090"; its SECURE
    option is blacklisted for the run only and restored in teardown), it boots under the user's 180 s
    threshold, and dashboard.log carries the full relayed boot log ([PodBoot] lines, PREFETCH winner,
    BOOT TIMELINE SUMMARY).
Teardown ALWAYS terminates the pod and deletes the temporary test session.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1218_k_community_boot_paid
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
from helpers.b1213 import app_base  # noqa: E402

name = "batch1218_k_community_boot_paid"
retry_once_on_inconclusive = False
LABEL = "batch1218_k"
PROMPT = os.getenv("CRD_TEST_PROMPT", "Create image")
TIMEOUT_MIN = float(os.getenv("CRD_TEST_TIMEOUT_MIN", "8"))
GPU_PIN = os.getenv("CRD_TEST_GPU", "RTX 3090 Ti")
# STRICT (2026-12-19): the race keeps the highest-scoring ACCEPTED pod, so a proven Secure GPU beat the
# hand-picked Community one. The user's own "Use ONLY my picked GPU" switch (#strict-gpu) is turned on for
# the run (restored in teardown) so only the pick - on Community, its Secure side blacklisted - is tried.
STRICT = os.getenv("CRD_TEST_STRICT", "1") == "1"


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
    const gpuBtn = (document.querySelector('#ah-pod-card .ah-pod-gpu-btn') || {}).textContent || '';
    const preparing = Array.from(document.querySelectorAll('#assistant-messages .agent-activity-transient.streaming .agent-activity-label'))
        .map(e => (e.textContent || '').trim()).filter(Boolean);
    const thinkingLive = document.querySelectorAll('#assistant-messages .assistant-thinking.streaming').length;
    const sheet = Array.from(document.querySelectorAll('.ah-plan-sheet')).pop();
    const rows = sheet ? Array.from(sheet.querySelectorAll('.ah-ps-row')).map(r => ({ name: (r.querySelector('.ah-ps-name') || {}).textContent || '', st: r.dataset.st || '' })) : [];
    const chip = sheet ? ((sheet.querySelector('.ah-ps-chip, .ah-ps-head') || {}).textContent || '').trim() : '';
    const finishedHead = sheet ? /plan finished/i.test(sheet.textContent || '') : false;
    const apiReq = Array.from(document.querySelectorAll('#assistant-messages *')).some(e => e.childElementCount === 0 && /API Request/i.test(e.textContent || '') && e.getBoundingClientRect().width > 0);
    const writing = Array.from(document.querySelectorAll('.ah-ag-live')).some(e => !e.hidden);
    const loraStrengths = sheet ? Array.from(sheet.querySelectorAll('.ah-ps-ml')).filter(m => m.querySelector('.ah-ps-ml-s')).map(m => (m.textContent || '').trim()) : [];
    const separateLoraSection = sheet ? /lora strength/i.test(sheet.textContent || '') : false;
    const outTitles = Array.from(document.querySelectorAll('#ah-outputs-timeline .ah-out-title')).map(e => (e.textContent || '').trim());
    return { setupSteps, fileRows, sumCards, sumStats, imgNotFound, shimmer, title: title.trim(), gpuBtn: gpuBtn.trim(),
             preparing, thinkingLive, hasSheet: !!sheet, rows, chip, finishedHead, apiReq, writing, loraStrengths, separateLoraSection, outTitles };
}"""


async def _poller(h: dict) -> None:
    st = _s(h)
    drv = h["driver"]
    st.update(setup_shot="", render_shot="", summary_shot="", saw_setup=False, saw_not_found=False, max_files=0,
              gpu_names=[], last_ind=time.time(), max_ind_gap=0.0, sheet_seen=False, preparing_shot="", preparing_label="",
              sheet_shot="", rows_hist=[], lora=[], sep_lora=False, plan_names=[], chip="", out_titles=[])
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
            now = time.time()
            # GPU in Generation card: every GPU name the pod card ever shows.
            g = ui.get("gpuBtn")
            if g and g not in st["gpu_names"]:
                st["gpu_names"].append(g)
            # Proposed plan indicator: something live is visible between send and the plan sheet.
            live_ind = bool(ui.get("preparing")) or ui.get("thinkingLive", 0) > 0 or ui.get("hasSheet") or ui.get("apiReq") or ui.get("writing")
            if not st["sheet_seen"]:
                if live_ind:
                    st["last_ind"] = now
                else:
                    st["max_ind_gap"] = max(st["max_ind_gap"], now - st["last_ind"])
            if ui.get("preparing") and not st["preparing_shot"]:
                st["preparing_label"] = ui["preparing"][-1]
                st["preparing_shot"] = await drv.screenshot("batch1218_k_preparing_plan")
            if ui.get("hasSheet"):
                if not st["sheet_seen"]:
                    st["sheet_seen"] = True
                    st["sheet_shot"] = await drv.screenshot("batch1218_k_plan_sheet")
                st["rows_hist"].append([r.get("st") for r in ui.get("rows", [])])
                if ui.get("loraStrengths"):
                    st["lora"] = ui["loraStrengths"]
                st["sep_lora"] = st["sep_lora"] or ui.get("separateLoraSection")
                st["plan_names"] = [r.get("name", "").strip() for r in ui.get("rows", [])] or st["plan_names"]
                st["chip"] = ui.get("chip") or st["chip"]
            if ui.get("outTitles"):
                st["out_titles"] = ui["outTitles"]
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
    # COMMUNITY PIN: choose the GPU by hand and block its SECURE option for this run only.
    gpus = harness["http_get"]("/api/gpus") or []
    items = gpus if isinstance(gpus, list) else (gpus.get("gpus") or [])
    # remember the user's GPU picker value so teardown puts it back (2026-12-19: a run left 'RTX 3090 Ti' picked)
    _s(harness)["gpu_sel_was"] = await harness["driver"].page.evaluate("() => { const s = document.getElementById('gpu-select'); return s ? s.value : null; }")
    hits = sorted([(str(g.get("id") or ""), str(g.get("label") or "")) for g in items
                   if GPU_PIN and GPU_PIN.lower() in str(g.get("label") or "").lower()], key=lambda h: len(h[1]))
    if hits:
        gid, glabel = hits[0]
        _s(harness)["gpu"] = (gid, glabel)
        prefs = harness["http_get"]("/api/gpu/preferences") or {}
        already = f"{gid}|SECURE" in (prefs.get("blacklist") or {})
        _s(harness)["secure_was_blacklisted"] = already
        if not already:
            res = harness["http_post"]("/api/gpu/preferences", {"action": "blacklist", "gpu_id": gid, "cloud": "SECURE",
                                                                "label": glabel, "reason": "harness batch1218_k: force a Community boot (removed in teardown)"})
            print(f"[harness {LABEL}] Temporary blacklist {glabel} @SECURE -> {res}", flush=True)
        if STRICT:
            was = await harness["driver"].page.evaluate("() => { const c = document.getElementById('strict-gpu'); if (!c) return null; const w = c.checked; c.checked = true; c.dispatchEvent(new Event('change', { bubbles: true })); return w; }")
            _s(harness)["strict_was"] = was
            print(f"[harness {LABEL}] 'Use ONLY my picked GPU' switched ON for this run (was {was}).", flush=True)
        try:
            await harness["driver"].set_gpu(glabel, timeout_s=10.0)
        except Exception:
            await harness["driver"].set_gpu(GPU_PIN, timeout_s=10.0)
    else:
        print(f"[harness {LABEL}] {'No GPU named (CRD_TEST_GPU empty)' if not GPU_PIN else f'WARNING: no GPU matching {GPU_PIN!r}'} — the app will auto-pick (Community not forced).", flush=True)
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
    if _s(harness).get("strict_was") is not None:
        try:
            await harness["driver"].page.evaluate("(w) => { const c = document.getElementById('strict-gpu'); if (c && c.checked !== w) { c.checked = w; c.dispatchEvent(new Event('change', { bubbles: true })); } }", bool(_s(harness)["strict_was"]))
            print(f"[harness {LABEL}] 'Use ONLY my picked GPU' restored to {bool(_s(harness)['strict_was'])}.", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"[harness {LABEL}] WARNING: could not restore 'Use ONLY my picked GPU': {e}", flush=True)
    if _s(harness).get("gpu_sel_was") is not None:
        try:
            await harness["driver"].page.evaluate("(v) => { const s = document.getElementById('gpu-select'); if (s && s.value !== v) { s.value = v; s.dispatchEvent(new Event('change', { bubbles: true })); } }", _s(harness)["gpu_sel_was"])
            print(f"[harness {LABEL}] GPU picker restored to '{_s(harness)['gpu_sel_was'] or 'automatic'}'.", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"[harness {LABEL}] WARNING: could not restore the GPU picker: {e}", flush=True)
    g = _s(harness).get("gpu")
    if g and not _s(harness).get("secure_was_blacklisted"):
        try:
            res = harness["http_post"]("/api/gpu/preferences", {"action": "unblacklist", "gpu_id": g[0], "cloud": "SECURE"})
            print(f"[harness {LABEL}] Restored the GPU blacklist (removed {g[1]} @SECURE) -> {res}", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"[harness {LABEL}] WARNING: could not remove the temporary blacklist for {g[1]} @SECURE: {e}", flush=True)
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
    _s(harness)["log_start"] = len(harness["log_watcher"].raw_lines)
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


async def _check_community_boot_logged(harness: dict) -> dict:
    """The kept pod is COMMUNITY, booted under 180 s, and its full boot log reached dashboard.log."""
    import re
    lines = harness["log_watcher"].raw_lines[_s(harness).get("log_start", 0):]
    kept = [ln for ln in lines if "KEEPING the highest-scoring" in ln or ("RACE:" in ln and "ACCEPTED" in ln)]
    keep_line = next((ln for ln in lines if "KEEPING the highest-scoring" in ln), "")
    community = ("@COMMUNITY" in keep_line) if keep_line else any("@COMMUNITY ACCEPTED" in ln for ln in kept)
    boot = next((ln for ln in lines if "Boot time recorded" in ln), "")
    fail = next((ln for ln in lines if "BOOT FAILURE recorded" in ln), "")
    m = re.search(r"ready in ([0-9.]+) s", boot)
    boot_s = float(m.group(1)) if m else None
    podboot = [ln for ln in lines if "[PodBoot]" in ln]
    prefetch = [ln for ln in podboot if "PREFETCH" in ln]
    winner = next((ln for ln in prefetch if "won by" in ln), "")
    timings = [ln for ln in podboot if "TIMING:" in ln]
    summary = next((ln for ln in lines if "BOOT TIMELINE SUMMARY" in ln), "")
    source = next((ln for ln in lines if "ComfyUI source for this pod" in ln), "")
    ok = community and boot_s is not None and boot_s < 180 and not fail and bool(winner) and len(timings) >= 3
    short = lambda t: t.split("] ", 1)[-1][:220]
    return {"ok": ok, "evidence": (
        f"kept={short(keep_line) or [short(k) for k in kept][:2]}; community={community}; boot_s={boot_s}; "
        f"boot_failure={short(fail) or 'none'}; source_plan={short(source)}; prefetch_winner={short(winner) or 'MISSING'}; "
        f"podboot_lines={len(podboot)}; timing_lines={[short(t) for t in timings]}; summary={short(summary) or 'not yet (written when the archive stops)'}"
    )}


async def _check_plan_reports(harness: dict) -> dict:
    """Reports: Proposed plan card status, Image display name, Proposed plan indicator, Lora strength in plan,
    GPU in Generation card."""
    st = _s(harness)
    page = harness["driver"].page
    final = await page.evaluate(_POLL_JS)
    final_rows = [r.get("st") for r in final.get("rows", [])]
    status_ok = (bool(final_rows) and all(x == "done" for x in final_rows)) or bool(final.get("finishedHead"))
    had_progress = any(any(x in ("queued", "live") for x in h) for h in st.get("rows_hist", []))
    names = [n for n in st.get("plan_names", []) if n]
    titles = final.get("outTitles") or st.get("out_titles") or []
    import re as _re
    name_ok = bool(titles) and not any(_re.search(r"\.(png|jpe?g|webp)$|^ComfyUI_|^\d{6,}", t, _re.I) for t in titles) and (not names or any(t in names for t in titles))
    ind_ok = st.get("max_ind_gap", 99) < 6.0
    lora_ok = not st.get("sep_lora")
    kept = None
    for ln in harness["log_watcher"].raw_lines[st.get("log_start", 0):]:
        if "KEEPING the highest-scoring" in ln or ("RACE:" in ln and "ACCEPTED" in ln and kept is None):
            kept = ln
    gpu_names = st.get("gpu_names", [])
    gpu_ok = len({g.split(" ·")[0].strip() for g in gpu_names}) == 1
    shots = [await harness["driver"].screenshot("batch1218_k_plan_sheet_final")]
    sizes_shots = []
    for w, hh in [(1920, 1080), (2560, 1440)]:
        await page.set_viewport_size({"width": w, "height": hh})
        await asyncio.sleep(0.6)
        sizes_shots.append(await harness["driver"].screenshot(f"batch1218_k_chat_final_{w}"))
    await page.set_viewport_size({"width": 1920, "height": 1080})
    ok = status_ok and name_ok and ind_ok and lora_ok and gpu_ok
    return {"ok": ok, "evidence": (
        f"PLAN STATUS: final rows={final_rows} head/chip='{final.get('chip')}' finished={final.get('finishedHead')} (saw queued/live before done: {had_progress}); "
        f"DISPLAY NAME: plan names={names} output titles={titles}; "
        f"PLAN INDICATOR: label='{st.get('preparing_label')}', longest gap with no live indicator before the plan sheet={st.get('max_ind_gap', 0):.1f}s (pass < 6 s); "
        f"LORA: strengths inside Models={st.get('lora')}, separate LoRA section={st.get('sep_lora')}; "
        f"GPU CARD: names shown over time={gpu_names}; kept='{(kept or '').split('] ', 1)[-1][:160]}'; "
        f"shots={[st.get('preparing_shot'), st.get('sheet_shot')] + shots + sizes_shots}"
    )}


async def _check_boot_timing_report(harness: dict) -> dict:
    """Reports 'Launching ComfyUI' and 'Agent actions': measured from the relayed boot log and the agent log."""
    import re as _re
    lines = harness["log_watcher"].raw_lines[_s(harness).get("log_start", 0):]
    marks = {}
    for ln in lines:
        m = _re.search(r"TIMING: (.+?) at (\d+) s", ln)
        if m and "[PodBoot]" in ln:
            marks.setdefault(m.group(1).strip(), int(m.group(2)))
    ready = next((ln for ln in lines if "Boot time recorded" in ln), "")
    rm = _re.search(r"ready in ([0-9.]+) s", ready)
    models = next((v for k, v in marks.items() if k.startswith("models downloaded")), None)
    deps = next((v for k, v in marks.items() if k.startswith("ComfyUI deps installed")), None)
    launch = next((v for k, v in marks.items() if k.startswith("ComfyUI launching")), None)
    gaps = {
        "models_done->launch_s": (launch - models) if (launch is not None and models is not None) else None,
        "deps_done->launch_s": (launch - deps) if (launch is not None and deps is not None) else None,
        "launch->ready_s(app clock)": (round(float(rm.group(1)) - launch, 1) if (rm and launch is not None) else None),
    }
    acts = [ln.split("] ", 1)[-1][:150] for ln in lines if "[AgentLoop]" in ln and ("took" in ln or "finished" in ln or "Executing" in ln)][:12]
    ok = bool(marks) and launch is not None
    return {"ok": ok, "evidence": f"boot marks={marks}; gaps={gaps}; agent steps={acts}"}


async def _check_step_times_and_speed(harness: dict) -> dict:
    """2026-12-19: real per-step setup times come from the pod clock, and the pod's average
    model-download speed is logged, saved for its GPU+cloud pair, and shown on the summary card."""
    import re as _re
    import json as _json
    import urllib.request as _ur
    lines = harness["log_watcher"].raw_lines[_s(harness).get("log_start", 0):]
    steps = [ln for ln in lines if "Pod step times (seconds after the first step" in ln]
    last_steps = steps[-1].split("): ", 1)[-1][:400] if steps else ""
    labels = _re.findall(r"'([^']+)': [0-9.]+", last_steps)
    offs = [float(x) for x in _re.findall(r"': ([0-9.]+)", last_steps)]
    speed_line = next((ln for ln in lines if "Model downloads on this pod:" in ln), "")
    saved_line = next((ln for ln in lines if "Model download speed recorded" in ln), "")
    m = _re.search(r"= ([0-9.]+) MB/s average", speed_line)
    mbs = float(m.group(1)) if m else None
    api_mbs = None
    try:
        with _ur.urlopen("http://127.0.0.1:8777/api/gpu/stats", timeout=10) as r:
            pairs = _json.loads(r.read().decode("utf-8")).get("pairs", [])
        api_mbs = [(p.get("gpu_id"), p.get("cloud"), p.get("avg_download_mbs")) for p in pairs if p.get("avg_download_mbs") is not None]
    except Exception as exc:  # noqa: BLE001
        api_mbs = f"error {exc}"
    page = harness["driver"].page
    card = await page.evaluate("() => { const c = document.querySelector('.ah-pod-sum'); return c ? c.innerText.replace(/\\s+/g, ' ').slice(0, 400) : ''; }")
    shot = await harness["driver"].screenshot("batch1219_k_summary_card_speed")
    spread_ok = len(labels) >= 4 and len(set(offs)) >= 3
    ok = spread_ok and mbs is not None and bool(saved_line) and isinstance(api_mbs, list) and bool(api_mbs) and "model downloads" in card.lower()  # the card shows its labels in capitals
    short = lambda t: t.split("] ", 1)[-1][:240]
    return {"ok": ok, "evidence": (
        f"step times line={last_steps or 'MISSING'} ({len(labels)} steps, {len(set(offs))} distinct offsets); "
        f"speed={short(speed_line) or 'MISSING'}; saved={short(saved_line) or 'MISSING'}; api pairs with speed={api_mbs}; "
        f"summary card='{card}'; shot={shot}"
    )}


checks = [
    {"name": "Real pod boot timeline, no Image-not-found shimmer, and Pod Summary card", "fn": _check_generate_and_timeline},
    {"name": "Community GPU booted under 180 s with the full boot log relayed", "fn": _check_community_boot_logged},
    {"name": "Reports - plan sheet status, image names, plan indicator, LoRA strengths, GPU shown", "fn": _check_plan_reports},
    {"name": "Reports - ComfyUI launch timing and agent step timing", "fn": _check_boot_timing_report},
    {"name": "Real step times from the pod clock and download speed saved and shown", "fn": _check_step_times_and_speed},
]

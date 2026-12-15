"""CASES: batch1215_d_modal_live_paid

PAID (ONE Modal session, TWO images) — verifies the full Modal GPU controls,
two-image session timing (boot_s + first_image_s + extra_image_s), unified
corrected_score calculation, GPU Reliability UI panel, and $0.00 cleanup.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1215_d_modal_live_paid
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import ROOT, blog  # noqa: E402

name = "batch1215_d_modal_live_paid"
retry_once_on_inconclusive = False
LABEL = "batch1215_d"
TIMEOUT_MIN = 10.0
DOLLAR_WEIGHT = 6.0


def _s(h: dict) -> dict:
    return h.setdefault("b1215d", {})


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
    except Exception:
        pass
    try:
        blog(LABEL, "kill: " + await asyncio.wait_for(asyncio.to_thread(aflow.rest_kill_all_pods), timeout=45.0))
    except Exception as exc:
        blog(LABEL, f"kill check failed: {exc}")


def _guarded(fn):
    async def run(harness: dict) -> dict:
        dead = _s(harness).get("dead")
        if dead:
            return {"ok": False, "evidence": "skipped after earlier failure: " + dead[:300]}
        try:
            res = await fn(harness)
        except Exception as exc:
            import traceback
            res = {"ok": False, "evidence": f"ERROR {type(exc).__name__}: {str(exc)[:300]} | {traceback.format_exc()[-500:]}"}
            blog(LABEL, f"STEP ERROR: {res['evidence']}")
        if not res.get("ok"):
            _s(harness)["dead"] = str(res.get("evidence"))
            await _kill_now(harness)
        return res
    return run


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)
    harness["default_model"] = aflow.read_default_model(harness)
    harness["http_post"]("/api/assistant/model", {"model": harness["default_model"]})
    am = harness["http_get"]("/api/settings/agent-mode") or {}
    harness["b1215d_agent_mode"] = bool(am.get("use_vscode_agent"))
    if harness["b1215d_agent_mode"]:
        harness["http_post"]("/api/settings/agent-mode", {"use_vscode_agent": False})
    drv = harness["driver"]
    end = time.time() + 15.0
    while time.time() < end:
        vis = bool(await asyncio.wait_for(drv.page.evaluate(
            "() => { const e = document.getElementById('assistant-input'); return !!(e && e.offsetParent && e.getBoundingClientRect().width > 0); }"), 10.0))
        if vis:
            break
        await asyncio.sleep(1.0)
    harness["b1215d"] = {"log_idx": len(_lines(harness))}


async def teardown(harness: dict) -> None:
    try:
        try:
            harness["http_post"]("/api/queue/auto-terminate", {"enabled": True})
        except Exception:
            pass
        await aflow.standard_teardown(harness, LABEL)
    finally:
        if harness.get("b1215d_agent_mode"):
            harness["http_post"]("/api/settings/agent-mode", {"use_vscode_agent": True})
        for _ in range(10):
            res = harness["http_post"]("/api/settings/compute-provider", {"provider": "runpod_pod"}) or {}
            if res.get("selected") == "runpod_pod":
                break
            await asyncio.sleep(2.0)


async def _check_select_modal_ui(harness: dict) -> dict:
    drv = harness["driver"]
    # Open the AI settings menu (#assistant-menu) where #compute-provider-select lives, then change it to 'modal'
    await drv.page.evaluate("() => { const b = document.getElementById('assistant-settings-btn'); if (b) b.click(); }")
    await asyncio.sleep(0.4)
    selected_via_ui = await drv.page.evaluate("""() => {
        const s = document.getElementById('compute-provider-select');
        if (!s) return false;
        const opt = Array.from(s.options).find(o => o.value === 'modal');
        if (!opt || opt.disabled) return false;
        s.value = 'modal';
        s.dispatchEvent(new Event('change', { bubbles: true }));
        return true;
    }""")
    if not selected_via_ui:
        res = harness["http_post"]("/api/settings/compute-provider", {"provider": "modal"}) or {}
        if not res.get("ok"):
            return {"ok": False, "evidence": f"Could not select modal: {res}"}

    # Wait for /api/gpus and #gpu-select + #gpu-blacklist-cloud to reflect Modal
    end = time.time() + 15.0
    gpu_vals: list[str] = []
    cloud_vals: list[str] = []
    while time.time() < end:
        info = await drv.page.evaluate("""() => ({
            gpus: Array.from(document.querySelectorAll('#gpu-select option')).map(o => o.value).filter(Boolean),
            clouds: Array.from(document.querySelectorAll('#gpu-blacklist-cloud option')).map(o => o.value),
        })""")
        gpu_vals = info.get("gpus") or []
        cloud_vals = info.get("clouds") or []
        if "L4" in gpu_vals and cloud_vals == ["MODAL"]:
            break
        await asyncio.sleep(0.5)

    api_gpus = harness["http_get"]("/api/gpus") or []
    api_ids = [g.get("id") for g in api_gpus]
    if "L4" not in api_ids or "A10" not in api_ids or "L40S" not in api_ids:
        return {"ok": False, "evidence": f"/api/gpus missing Modal GPUs: {api_ids}"}
    if any(b in str(api_ids).upper() for b in ("B200", "B300", "PRO 6000")):
        return {"ok": False, "evidence": f"Blackwell GPU leaked into /api/gpus: {api_ids}"}
    if "L4" not in gpu_vals or cloud_vals != ["MODAL"]:
        return {"ok": False, "evidence": f"UI did not update to Modal GPUs: select={gpu_vals}, clouds={cloud_vals}"}

    await drv.page.evaluate("""() => {
        const b = document.getElementById('assistant-settings-btn');
        const m = document.getElementById('assistant-menu');
        if (b && m && !m.hidden) b.click();
        const sysBtn = document.querySelector('[data-view="system"]');
        if (sysBtn) sysBtn.click();
    }""")
    await asyncio.sleep(0.6)
    shot = await drv.screenshot("modal_settings_select")
    # Return to main Create view before chatting
    await drv.page.evaluate("() => { const btn = document.querySelector('[data-view=\"create\"]'); if (btn) btn.click(); }")
    await asyncio.sleep(0.4)
    return {"ok": True, "evidence": f"Modal selected; UI dropdown={gpu_vals}; clouds={cloud_vals}; shot={shot}"}


async def _check_start_two_images(harness: dict) -> dict:
    # Keep session alive after image 1 so both first_image_s and extra_image_s record in ONE session!
    at_res = harness["http_post"]("/api/queue/auto-terminate", {"enabled": False}) or {}
    if not at_res.get("ok"):
        return {"ok": False, "evidence": f"Failed to disable auto-terminate: {at_res}"}

    _s(harness)["t_send"] = time.time()
    _s(harness)["log_idx"] = len(_lines(harness))
    # Baseline existing output files
    out_before = {p.name for p in (ROOT / "dist" / "outputs").rglob("*.*") if p.is_file()}
    _s(harness)["out_before"] = out_before

    model = await aflow.step_send_prompt(harness, "Create image", LABEL, TIMEOUT_MIN)
    if model == "?":
        return {"ok": False, "evidence": "AI did not start replying within 30 s"}
    line = await _wait_line(harness, "[PodManager] Provider Modal selected", 180.0)
    if not line:
        return {"ok": False, "evidence": "No '[PodManager] Provider Modal selected' log line"}

    # Wait for first job to enter queue, then enqueue 2nd standard image job into the SAME session
    end_q = time.time() + 120.0
    first_job = None
    while time.time() < end_q:
        qres = harness["http_get"]("/api/queue") or {}
        jobs = qres.get("jobs") or []
        if jobs:
            first_job = jobs[0]
            break
        await asyncio.sleep(1.5)
    if not first_job:
        return {"ok": False, "evidence": "No job appeared in /api/queue after 'Create image'"}

    from backend.default_models import resolve as _resolve_defaults
    def_models, _ = _resolve_defaults()
    p2 = dict(first_job.get("params") or {})
    p2["seed"] = int(p2.get("seed") or 1) + 77
    q2_res = harness["http_post"]("/api/queue", {
        "source": "user",
        "models": def_models,
        "params": p2,
        "workflow": str(first_job.get("workflow") or ""),
    }) or {}
    if not q2_res.get("ok"):
        return {"ok": False, "evidence": f"Failed to enqueue 2nd image: {q2_res}"}
    return {"ok": True, "evidence": f"Modal selected & 2 jobs queued ({first_job.get('job_id')} + {q2_res.get('job_id')}); model={model}"}


async def _check_two_images_done(harness: dict) -> dict:
    out_before = _s(harness).get("out_before") or set()
    end = _s(harness).get("t_send", time.time()) + TIMEOUT_MIN * 60.0
    saved_new: list[str] = []
    seen_live = False
    while time.time() < end:
        pod = harness["http_get"]("/api/pod/status") or {}
        stt = str(pod.get("status") or "")
        if stt in ("creating", "starting", "running", "booting"):
            seen_live = True
        cur = [p.name for p in (ROOT / "dist" / "outputs").rglob("*") if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".webp") and p.name not in out_before]
        saved_new = sorted(cur)
        qres = harness["http_get"]("/api/queue") or {}
        jobs = qres.get("jobs") or []
        done_jobs = [j for j in jobs if j.get("status") == "done"]
        failed_jobs = [j for j in jobs if j.get("status") == "failed"]
        if failed_jobs:
            return {"ok": False, "evidence": f"A queued job failed: {failed_jobs[0].get('error')}"}
        if len(saved_new) >= 2 and len(done_jobs) >= 2:
            break
        if seen_live and stt in ("offline", "error") and len(done_jobs) < 2:
            return {"ok": False, "evidence": f"Modal session went {stt!r} before both images finished (done={len(done_jobs)})"}
        await asyncio.sleep(3.0)
    if len(saved_new) < 2:
        return {"ok": False, "evidence": f"Timed out waiting for 2 saved images (got {saved_new})"}
    return {"ok": True, "evidence": f"2 images saved in one Modal session: {saved_new}"}


async def _check_terminate_modal(harness: dict) -> dict:
    try:
        await asyncio.wait_for(asyncio.to_thread(harness["terminate_pod"]), timeout=25.0)
    except Exception as exc:
        blog(LABEL, f"terminate_pod error: {exc}")
    gone = await aflow.step_wait_pod_gone(harness, LABEL, timeout_s=180.0)
    hit = await _wait_line(harness, "terminated successfully", 30.0)
    harness["http_post"]("/api/queue/auto-terminate", {"enabled": True})
    if not gone or not hit:
        return {"ok": False, "evidence": f"Terminate check failed: offline={gone}, log={hit!r}"}
    return {"ok": True, "evidence": f"Modal session terminated & offline: {hit.strip()[-140:]}"}


async def _check_stats_formula_and_ui(harness: dict) -> dict:
    drv = harness["driver"]
    stats_path = ROOT / "dist" / "gpu_stats.json"
    if not stats_path.exists():
        return {"ok": False, "evidence": "dist/gpu_stats.json does not exist"}
    raw_stats = json.loads(stats_path.read_text(encoding="utf-8"))
    modal_pairs = {k: v for k, v in (raw_stats.get("pairs") or {}).items() if k.endswith("|MODAL")}
    if not modal_pairs:
        return {"ok": False, "evidence": f"No |MODAL pair recorded in gpu_stats.json: {list((raw_stats.get('pairs') or {}).keys())}"}
    pair_key, pair_data = next(iter(modal_pairs.items()))
    boots = pair_data.get("boot_samples") or []
    firsts = pair_data.get("image_first_samples") or []
    extras = pair_data.get("image_extra_samples") or []
    if not boots or not firsts or not extras:
        return {"ok": False, "evidence": f"Incomplete timing samples on {pair_key}: boots={boots}, firsts={firsts}, extras={extras}"}

    api_stats = harness["http_get"]("/api/gpu/stats") or {}
    row = next((r for r in (api_stats.get("pairs") or []) if f"{r.get('gpu_id')}|{r.get('cloud')}" == pair_key), None)
    if not row:
        return {"ok": False, "evidence": f"{pair_key} missing from /api/gpu/stats"}

    # Recompute exact formula independently from raw_stats + row price_per_hr
    s_ok = int(pair_data.get("boots_ok") or 0)
    s_fail = int(pair_data.get("boot_failures") or 0)
    rel = (s_ok + 1.0) / (s_ok + s_fail + 2.0)
    avg_b = sum(boots) / len(boots)
    avg_f = sum(firsts) / len(firsts)
    avg_e = sum(extras) / len(extras)
    pr = float(row.get("price_per_hr") or 0.0)
    exp_s1 = avg_b + avg_f
    exp_s5 = avg_b + avg_f + 4.0 * avg_e
    c1 = (pr / 3600.0) * exp_s1
    c5 = (pr / 3600.0) * exp_s5
    corr = rel - DOLLAR_WEIGHT * c1
    if abs(float(row["corrected_score"]) - corr) > 1e-3 or abs(float(row["est_cost_1_img"]) - c1) > 1e-3 or abs(float(row["est_cost_5_img"]) - c5) > 1e-3:
        return {
            "ok": False,
            "evidence": f"Formula mismatch on {pair_key}: api=(corr={row.get('corrected_score')}, c1={row.get('est_cost_1_img')}, c5={row.get('est_cost_5_img')}) vs exact=({corr:.4f}, {c1:.4f}, {c5:.4f})",
        }

    # Open System view, enable Show All, inspect UI rows & take screenshot
    await drv.page.evaluate("""() => {
        const sysBtn = document.querySelector('.rail-btn[data-view="system"], [data-view="system"]');
        if (sysBtn) sysBtn.click();
        localStorage.setItem('gpuStatsShowAll', '1');
        const showBtn = document.getElementById('btn-gpu-showall');
        if (showBtn && !showBtn.classList.contains('active')) showBtn.click();
    }""")
    await asyncio.sleep(1.5)
    shot = await drv.screenshot("modal_system_view")
    ui_rows = await drv.page.evaluate("""() => Array.from(document.querySelectorAll('#gpu-stats-rows .gpu-stat-row')).map(r => r.textContent)""")
    return {
        "ok": True,
        "evidence": (
            f"{pair_key}: boots={boots}, 1st={firsts}, extra={extras}, corr={row['corrected_score']}, "
            f"est1=${row['est_cost_1_img']:.4f}, est5=${row['est_cost_5_img']:.4f}, ui_rows={len(ui_rows)}, shot={shot}"
        ),
    }


checks = [
    {"name": "A: Switch to Modal updates /api/gpus, dropdown & cloud selector (screenshot)", "fn": _guarded(_check_select_modal_ui)},
    {"name": "B: Queue 2 images onto ONE Modal session", "fn": _guarded(_check_start_two_images)},
    {"name": "C: Both images save locally cleanly", "fn": _guarded(_check_two_images_done)},
    {"name": "D: Terminate Modal cleanly ($0.00 idle)", "fn": _guarded(_check_terminate_modal)},
    {"name": "E: Verify boot/1st/extra samples, exact corrected_score formula & UI (screenshot)", "fn": _guarded(_check_stats_formula_and_ui)},
]

"""CASES: batch1215_e_provider_benchmark_paid

PAID multi-provider benchmark harness — runs 2 standard 2048x1152 12-step images
per target (reusing 1 session per target with auto-terminate OFF) across Modal
GPUs (A10, L40S, L4), RunPod Serverless, RunPod Pod, and Vast.ai to populate
real boot / 1st-image / extra-image timings, dollar costs, and unified scores in
dist/gpu_stats.json.

Targets can be customized via CRD_BENCH_TARGETS, e.g.:
  modal:A10,modal:L40S,modal:L4,runpod_serverless:auto,runpod_pod:auto,vast:auto

Each target terminates cleanly to $0.00 idle before the next starts. If one
provider is sold out or fails, it logs the failure, cleans up to $0.00, and
continues to the remaining targets.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import ROOT, blog  # noqa: E402

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

name = "batch1215_e_provider_benchmark_paid"
retry_once_on_inconclusive = False
LABEL = "batch1215_e"

DEFAULT_TARGETS = "modal:A10,modal:L40S,modal:L4,runpod_serverless:auto,runpod_pod:auto,vast:auto"
TARGETS = [
    t.strip()
    for t in os.getenv("CRD_BENCH_TARGETS", DEFAULT_TARGETS).split(",")
    if t.strip()
]

TARGET_TIMEOUT_S = {
    "modal": 420.0,
    "runpod_pod": 480.0,
    "runpod_serverless": 720.0,
    "vast": 480.0,
}

BENCH_PROMPT = (
    "Cinematic 35mm photograph of a sunlit coastal cliff at golden hour, "
    "dramatic ocean waves crashing below, warm natural light, subtle film grain, "
    "sharp focus, high detail"
)
BENCH_NEG = "blurry, watermark, text, logo, cartoon, illustration, 3d render, low quality"


def _s(h: dict) -> dict:
    return h.setdefault("b1215e", {})


async def _ensure_offline(h: dict, reason: str) -> bool:
    try:
        await asyncio.wait_for(asyncio.to_thread(h["terminate_pod"]), timeout=90.0)
    except Exception as exc:
        blog(LABEL, f"terminate_pod ({reason}) note: {exc}")
    gone = await aflow.step_wait_pod_gone(h, LABEL, timeout_s=180.0)
    try:
        blog(LABEL, f"rest_kill ({reason}): " + await asyncio.wait_for(asyncio.to_thread(aflow.rest_kill_all_pods), timeout=45.0))
    except Exception as exc:
        blog(LABEL, f"rest_kill ({reason}) note: {exc}")
    return gone


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)
    # Remember user's current settings so teardown restores them cleanly
    prov = harness["http_get"]("/api/settings/compute-provider") or {}
    am = harness["http_get"]("/api/settings/agent-mode") or {}
    _s(harness)["orig_provider"] = str(prov.get("selected") or "modal")
    _s(harness)["orig_vscode"] = bool(am.get("use_vscode_agent"))

    from backend.default_models import resolve as _resolve_defaults
    def_models, _notes = _resolve_defaults()
    if not def_models:
        raise RuntimeError("Default model stack is empty — cannot run benchmark.")
    _s(harness)["def_models"] = def_models
    _s(harness)["results"] = []
    blog(LABEL, f"setup: resolved {len(def_models)} default model(s); targets={TARGETS}; orig_provider={_s(harness)['orig_provider']}")


async def teardown(harness: dict) -> None:
    try:
        try:
            harness["http_post"]("/api/queue/auto-terminate", {"enabled": True})
        except Exception:
            pass
        await _ensure_offline(harness, "teardown")
        await aflow.standard_teardown(harness, LABEL)
    finally:
        orig_prov = _s(harness).get("orig_provider") or "modal"
        for _ in range(5):
            res = harness["http_post"]("/api/settings/compute-provider", {"provider": orig_prov}) or {}
            if res.get("selected") == orig_prov:
                break
            await asyncio.sleep(2.0)


def _make_target_check(target_spec: str):
    prov_key, _, gpu_spec = target_spec.partition(":")
    prov_key = prov_key.strip().lower()
    gpu_spec = (gpu_spec or "auto").strip()

    async def _run(harness: dict) -> dict:
        t0 = time.time()
        def_models = _s(harness)["def_models"]
        timeout_s = float(os.getenv("CRD_BENCH_TARGET_TIMEOUT_S", str(TARGET_TIMEOUT_S.get(prov_key, 480.0))))

        # 1. Ensure previous session is completely offline and clear queue
        pod = harness["http_get"]("/api/pod/status") or {}
        if str(pod.get("status") or "offline") not in ("offline", ""):
            await _ensure_offline(harness, f"pre-{target_spec}")
        try:
            # Cancel any leftover pending jobs from an earlier failed target
            qcur = harness["http_get"]("/api/queue") or {}
            for j in (qcur.get("jobs") or []):
                if j.get("status") in ("pending", "preparing", "generating"):
                    harness["http_post"](f"/api/queue/{j['job_id']}/cancel", {})
            harness["http_post"]("/api/queue/clear", {})
        except Exception:
            pass

        # 2. Switch provider
        sp = harness["http_post"]("/api/settings/compute-provider", {"provider": prov_key}) or {}
        if not sp.get("ok") or sp.get("selected") != prov_key:
            return {"ok": False, "evidence": f"Could not select {prov_key}: {sp}"}

        # Keep session alive across both images so first + extra timings record in ONE boot
        harness["http_post"]("/api/queue/auto-terminate", {"enabled": False})

        # 3. Enqueue 2 standard 2048x1152 12-step jobs
        job_ids: list[str] = []
        base_seed = int(time.time()) % 100000
        for idx in range(2):
            params = {
                "prompt": BENCH_PROMPT,
                "negative_prompt": BENCH_NEG,
                "steps": 12,
                "cfg": 1.0,
                "sampler": "euler",
                "scheduler": "simple",
                "width": 2048,
                "height": 1152,
                "seed": base_seed + idx * 17,
            }
            qres = harness["http_post"]("/api/queue", {
                "source": "user",
                "models": def_models,
                "params": params,
                "workflow": "",
            }) or {}
            if not qres.get("ok") or not qres.get("job_id"):
                return {"ok": False, "evidence": f"Failed to enqueue job {idx + 1} for {target_spec}: {qres}"}
            job_ids.append(str(qres["job_id"]))

        # 4. Launch pod/session
        t_launch = time.time()
        try:
            if gpu_spec.lower() == "auto":
                lres = harness["http_post"]("/api/studio/launch-pod", {
                    "models": def_models,
                    "custom_nodes": [],
                    "container_disk_gb": 30,
                    "use_default_models": True,
                }, timeout=600) or {}
                if not lres.get("ok"):
                    await _ensure_offline(harness, f"launch-fail-{target_spec}")
                    return {"ok": False, "evidence": f"Studio launch failed for {target_spec}: {str(lres)[:240]}"}
            else:
                gpus = harness["http_get"]("/api/gpus") or []
                ginfo = next((g for g in gpus if str(g.get("id") or "") == gpu_spec), {})
                cand = {
                    "id": gpu_spec,
                    "label": str(ginfo.get("label") or gpu_spec),
                    "cost_per_hr": float(ginfo.get("cost_per_hr") or 0.0),
                    "community_price": float(ginfo.get("community_price") or 0.0),
                    "secure_price": float(ginfo.get("secure_price") or 0.0),
                    "vram_gb": float(ginfo.get("vram_gb") or 0.0),
                }
                lres = harness["http_post"]("/api/pod/start", {
                    "gpu_id": gpu_spec,
                    "gpu_label": cand["label"],
                    "cost_per_hr": cand["community_price"] or cand["cost_per_hr"],
                    "models": def_models,
                    "custom_nodes": [],
                    "container_disk_gb": 30,
                    "gpu_candidates": [cand],
                    "fallback_strategy": None,
                    "use_baked_image": False,
                }, timeout=120) or {}
                if lres.get("status") in ("error", "needs_choice") or (not lres.get("pod_id") and not lres.get("status")):
                    await _ensure_offline(harness, f"start-fail-{target_spec}")
                    return {"ok": False, "evidence": f"Pod start failed for {target_spec}: {str(lres)[:240]}"}
        except Exception as exc:
            await _ensure_offline(harness, f"launch-exc-{target_spec}")
            return {"ok": False, "evidence": f"Launch error for {target_spec}: {exc}"}

        # 5. Wait for both jobs to finish (fail fast on error/offline)
        deadline = t_launch + timeout_s
        seen_live = False
        actual_gpu_id = ""
        actual_gpu_label = ""
        actual_cloud = ""
        actual_price = 0.0
        fail_reason = ""
        done_ids: set[str] = set()

        while time.time() < deadline:
            pod = harness["http_get"]("/api/pod/status") or {}
            stt = str(pod.get("status") or "")
            if pod.get("gpu_id"):
                actual_gpu_id = str(pod.get("gpu_id"))
            if pod.get("gpu_label"):
                actual_gpu_label = str(pod.get("gpu_label"))
            if pod.get("cloud_type"):
                actual_cloud = str(pod.get("cloud_type"))
            if pod.get("cost_per_hr"):
                actual_price = float(pod.get("cost_per_hr") or 0.0)
            if stt in ("creating", "starting", "running", "booting"):
                seen_live = True

            qres = harness["http_get"]("/api/queue") or {}
            jobs = {str(j.get("job_id")): j for j in (qres.get("jobs") or [])}
            done_ids = {jid for jid in job_ids if jobs.get(jid, {}).get("status") == "done"}
            failed = [jobs[jid] for jid in job_ids if jobs.get(jid, {}).get("status") in ("failed", "cancelled")]
            if failed:
                fail_reason = f"Job {failed[0].get('job_id')} {failed[0].get('status')}: {failed[0].get('error')}"
                break
            if len(done_ids) >= 2:
                break
            if stt == "error" or (seen_live and stt == "offline"):
                fail_reason = f"Session went {stt!r} before 2 images finished (done={len(done_ids)}/2, err={pod.get('error')})"
                break
            await asyncio.sleep(3.0)

        elapsed = time.time() - t0
        if len(done_ids) < 2 and not fail_reason:
            fail_reason = f"Timed out after {elapsed:.0f}s with {len(done_ids)}/2 images done (gpu={actual_gpu_label or actual_gpu_id})"

        # 6. Always terminate immediately to $0.00 idle
        gone = await _ensure_offline(harness, f"post-{target_spec}")

        # 7. Read recorded stats for this pair
        stats_res = harness["http_get"]("/api/gpu/stats") or {}
        pair_row = None
        if actual_gpu_id and actual_cloud:
            pair_row = next(
                (r for r in (stats_res.get("pairs") or [])
                 if r.get("gpu_id") == actual_gpu_id and str(r.get("cloud") or "").upper() == actual_cloud.upper()),
                None,
            )

        rec = {
            "target": target_spec,
            "ok": (len(done_ids) >= 2 and not fail_reason and gone),
            "elapsed_s": round(elapsed, 1),
            "gpu_id": actual_gpu_id,
            "gpu_label": actual_gpu_label,
            "cloud": actual_cloud,
            "price_per_hr": actual_price,
            "stats": pair_row,
            "error": fail_reason,
        }
        _s(harness)["results"].append(rec)
        blog(LABEL, f"RESULT {target_spec}: ok={rec['ok']} elapsed={elapsed:.1f}s gpu={actual_gpu_id}|{actual_cloud} row={pair_row} err={fail_reason}")

        if not rec["ok"]:
            return {"ok": False, "evidence": f"{target_spec} failed ({elapsed:.0f}s, offline={gone}): {fail_reason}"}
        if pair_row:
            return {
                "ok": True,
                "evidence": (
                    f"{actual_gpu_id}|{actual_cloud} (${pair_row.get('price_per_hr')}/hr): "
                    f"boot={pair_row.get('avg_boot_s')}s, 1st={pair_row.get('avg_first_image_s')}s, "
                    f"extra={pair_row.get('avg_extra_image_s')}s, "
                    f"est1=${pair_row.get('est_cost_1_img')}, est5=${pair_row.get('est_cost_5_img')}, "
                    f"corr={pair_row.get('corrected_score')} (total {elapsed:.0f}s, offline=True)"
                ),
            }
        return {"ok": True, "evidence": f"{target_spec} 2/2 images in {elapsed:.0f}s (gpu={actual_gpu_id}|{actual_cloud}, offline=True)"}

    return _run


async def _check_final_stats_ui(harness: dict) -> dict:
    drv = harness["driver"]
    await drv.page.evaluate("""() => {
        const sysBtn = document.querySelector('.rail-btn[data-view="system"], [data-view="system"]');
        if (sysBtn) sysBtn.click();
        localStorage.setItem('gpuStatsShowAll', '1');
        const showBtn = document.getElementById('btn-gpu-showall');
        if (showBtn && !showBtn.classList.contains('active')) showBtn.click();
    }""")
    await asyncio.sleep(1.5)
    shot = await drv.screenshot("benchmark_gpu_stats_ui")
    stats_res = harness["http_get"]("/api/gpu/stats") or {}
    pairs = stats_res.get("pairs") or []
    summary_str = "; ".join(
        f"{r.get('gpu_id')}|{r.get('cloud')}(boot={r.get('avg_boot_s')}s,1st={r.get('avg_first_image_s')}s,ex={r.get('avg_extra_image_s')}s,c1=${r.get('est_cost_1_img')},c5=${r.get('est_cost_5_img')},corr={r.get('corrected_score')})"
        for r in pairs
    )
    return {"ok": len(pairs) > 0, "evidence": f"{len(pairs)} pair(s) recorded -> {summary_str} | shot={shot}"}


checks = [
    {"name": f"Benchmark {t} (2 images, 1 session)", "fn": _make_target_check(t)}
    for t in TARGETS
] + [
    {"name": "Final GPU Reliability UI & collected scores", "fn": _check_final_stats_ui},
]

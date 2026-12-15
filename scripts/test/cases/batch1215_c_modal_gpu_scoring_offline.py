"""CASES: batch1215_c_modal_gpu_scoring_offline

OFFLINE and free (no pod, no network, no money). Tests unified dollar-cost +
speed GPU scoring, cloud isolation, provider-scoped price caps, and the Modal
GPU catalog + fallback planner in an isolated temporary directory.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1215_c_modal_gpu_scoring_offline
"""
from __future__ import annotations

import contextlib
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers.b1213 import ROOT  # noqa: E402
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

name = "batch1215_c_modal_gpu_scoring_offline"
needs_app = False


@contextlib.contextmanager
def _temp_data_dir():
    import backend.data_paths as dp
    old_dir = dp.data_dir
    with tempfile.TemporaryDirectory(prefix="crd_scoring_test_") as td:
        dp.data_dir = lambda: Path(td)
        try:
            yield Path(td)
        finally:
            dp.data_dir = old_dir


async def setup(harness: dict) -> None:
    pass


async def teardown(harness: dict) -> None:
    pass


async def _check_modal_catalog(harness: dict) -> dict:
    from backend.providers import modal_provider
    catalog = modal_provider.list_gpu_types()
    ids = [g["id"] for g in catalog]
    for req in ("L4", "A10", "L40S", "T4", "A100-40GB", "A100-80GB", "H100", "H200"):
        if req not in ids:
            return {"ok": False, "evidence": f"Modal catalog missing {req}: {ids}"}
    for g in catalog:
        if any(b in g["id"].upper() for b in ("B200", "B300", "PRO 6000")):
            return {"ok": False, "evidence": f"Blackwell GPU should be excluded: {g['id']}"}
        if g["cost_per_hr"] <= g["gpu_price_hr"]:
            return {"ok": False, "evidence": f"Expected all-in price > gpu price on {g['id']}: {g}"}
        if g["clouds"] != ["MODAL"]:
            return {"ok": False, "evidence": f"Expected clouds=['MODAL'] on {g['id']}, got {g['clouds']}"}
    return {"ok": True, "evidence": f"{len(catalog)} Modal GPUs listed with all-in $/hr and no Blackwell"}


async def _check_rolling_norm_and_buckets(harness: dict) -> dict:
    from backend import gpu_stats
    with _temp_data_dir():
        for i in range(25):
            gpu_stats.record_boot("L4", "MODAL", 40.0 + i)
            gpu_stats.record_generation_timing("L4", "MODAL", 60.0 + i, media="image", is_first=True, steps=12, width=2048, height=1152)
            gpu_stats.record_generation_timing("L4", "MODAL", 30.0 + i, media="image", is_first=False, steps=12, width=2048, height=1152)
        # Half steps + half pixels -> factor = 0.25 -> raw 10s normalizes to 40.0s
        gpu_stats.record_generation_timing("L4", "MODAL", 10.0, media="image", is_first=True, steps=6, width=1024, height=1152)
        gpu_stats.record_generation_timing("L4", "MODAL", 180.0, media="video", is_first=True, frames=81)

        p = gpu_stats.load()["pairs"]["L4|MODAL"]
        if len(p["boot_samples"]) != 20 or len(p["image_first_samples"]) != 20 or len(p["image_extra_samples"]) != 20:
            return {"ok": False, "evidence": f"Expected rolling cap 20, got {len(p['boot_samples'])}/{len(p['image_first_samples'])}/{len(p['image_extra_samples'])}"}
        if p["video_first_samples"] != [180.0]:
            return {"ok": False, "evidence": f"Video timing leaked or missing: {p['video_first_samples']}"}
        if abs(p["image_first_samples"][-1] - 40.0) > 0.01:
            return {"ok": False, "evidence": f"Expected normalized 40.0s, got {p['image_first_samples'][-1]}"}
    return {"ok": True, "evidence": "20-sample rolling cap, 0.25x image normalization -> 40.0s, video bucket isolated"}


async def _check_formula_and_queue_size(harness: dict) -> dict:
    from backend import gpu_stats
    with _temp_data_dir():
        # Slow/cheap: $1.00/hr, boot=20, first=80, extra=80 (1-img: 100s=$0.0278; 5-img: 420s=$0.1167)
        gpu_stats.record_boot("GPU_CHEAP_SLOW", "MODAL", 20.0)
        gpu_stats.record_generation_timing("GPU_CHEAP_SLOW", "MODAL", 80.0, media="image", is_first=True)
        gpu_stats.record_generation_timing("GPU_CHEAP_SLOW", "MODAL", 80.0, media="image", is_first=False)
        # Fast/pricier: $2.00/hr, boot=40, first=30, extra=20 (1-img: 70s=$0.0389; 5-img: 150s=$0.0833)
        gpu_stats.record_boot("GPU_PRICEY_FAST", "MODAL", 40.0)
        gpu_stats.record_generation_timing("GPU_PRICEY_FAST", "MODAL", 30.0, media="image", is_first=True)
        gpu_stats.record_generation_timing("GPU_PRICEY_FAST", "MODAL", 20.0, media="image", is_first=False)

        k1_slow = gpu_stats.rank_key("GPU_CHEAP_SLOW", "MODAL", 1.0, media="image", queue_size=1)
        k1_fast = gpu_stats.rank_key("GPU_PRICEY_FAST", "MODAL", 2.0, media="image", queue_size=1)
        if not (k1_slow < k1_fast):
            return {"ok": False, "evidence": f"Expected cheap/slow to win 1-img queue: {k1_slow} vs {k1_fast}"}

        k5_slow = gpu_stats.rank_key("GPU_CHEAP_SLOW", "MODAL", 1.0, media="image", queue_size=5)
        k5_fast = gpu_stats.rank_key("GPU_PRICEY_FAST", "MODAL", 2.0, media="image", queue_size=5)
        if not (k5_fast < k5_slow):
            return {"ok": False, "evidence": f"Expected fast/pricier to win 5-img queue: {k5_fast} vs {k5_slow}"}

        # Exact formula check (DOLLAR_WEIGHT = 6.0): (1+1)/(1+0+2) - 6.0 * ((2.0/3600) * (40+30+4*20))
        expected_cs5 = (2.0 / 3.0) - 6.0 * ((2.0 / 3600.0) * 150.0)
        got_cs5 = gpu_stats.corrected_score("GPU_PRICEY_FAST", "MODAL", 2.0, media="image", queue_size=5)
        if abs(got_cs5 - expected_cs5) >= 1e-6:
            return {"ok": False, "evidence": f"Formula mismatch: got {got_cs5}, expected {expected_cs5}"}

        # Per-GPU Modal defaults: untested L40S uses its own starting estimate (34s boot), not slow card average
        exp_l40s = gpu_stats.expected_session_seconds("L40S", "MODAL", media="image", queue_size=1)
        if not exp_l40s["estimated"] or abs(exp_l40s["boot_s"] - 34.0) > 0.01:
            return {"ok": False, "evidence": f"Untested Modal L40S should use per-GPU default boot 34s, got {exp_l40s}"}

        # Untested GPU on a non-Modal provider with only 1 slow GPU measured must NOT be poisoned
        gpu_stats.record_boot("SLOW_CARD", "COMMUNITY", 500.0)
        gpu_stats.record_generation_timing("SLOW_CARD", "COMMUNITY", 400.0, media="image", is_first=True)
        exp_rp = gpu_stats.expected_session_seconds("FRESH_CARD", "COMMUNITY", media="image", queue_size=1)
        if abs(exp_rp["boot_s"] - 180.0) > 0.01 or abs(exp_rp["first_s"] - 80.0) > 0.01:
            return {"ok": False, "evidence": f"1 slow RunPod card poisoned untested RunPod GPU: {exp_rp}"}

        # Exploration bonus prevents first-card lock-in: even with L4 at 3/3 boots, untried L40S wins 5-img Modal batch
        for _ in range(3):
            gpu_stats.record_boot("L4", "MODAL", 46.0)
            gpu_stats.record_generation_timing("L4", "MODAL", 130.0, media="image", is_first=True)
            gpu_stats.record_generation_timing("L4", "MODAL", 108.0, media="image", is_first=False)
        k5_l4 = gpu_stats.rank_key("L4", "MODAL", 1.1204, media="image", queue_size=5)
        k5_l40s = gpu_stats.rank_key("L40S", "MODAL", 2.3704, media="image", queue_size=5)
        if not (k5_l40s < k5_l4):
            return {"ok": False, "evidence": f"First-card lock-in! L4 (3/3) beat untried L40S on 5-img batch: L4={k5_l4} vs L40S={k5_l40s}"}
    return {"ok": True, "evidence": f"1-img=cheap, 5-img=fast, exact formula={got_cs5:.6f}, L40S beats 3/3 L4 on 5-img, no single-GPU poisoning"}


async def _check_isolation_and_planner(harness: dict) -> dict:
    from backend import gpu_preferences
    from backend.runpod_manager import RunPodManager
    with _temp_data_dir():
        gpu_preferences.add_blacklist("RTX4090", "COMMUNITY", label="RTX 4090")
        gpu_preferences.add_blacklist("H100", "MODAL", label="H100")
        gpu_preferences.prune_unknown(["L4", "A10"], clouds=("MODAL",))
        blacks = gpu_preferences.blacklisted_pairs()
        if "RTX4090|COMMUNITY" not in blacks or "H100|MODAL" in blacks:
            return {"ok": False, "evidence": f"Cloud-scoped prune failed: {blacks}"}

        gpu_preferences.set_max_price_hr(0.45, media="image", provider="runpod_pod")
        if gpu_preferences.max_price_hr("image", provider="runpod_pod") != 0.45 or gpu_preferences.max_price_hr("image", provider="modal") != 0.0:
            return {"ok": False, "evidence": "Price caps leaked between RunPod and Modal"}

        rm = RunPodManager()
        order1 = rm._plan_modal_gpu_order(min_vram_gb=24.0, media="image", queue_size=1)
        if order1[0] != "A10" or "T4" in order1:
            return {"ok": False, "evidence": f"Fresh 1-img 24 GB Modal order should lead with A10: {order1}"}
        order5 = rm._plan_modal_gpu_order(min_vram_gb=24.0, media="image", queue_size=5)
        if order5[0] != "L40S" or "T4" in order5:
            return {"ok": False, "evidence": f"Fresh 5-img 24 GB Modal order should lead with L40S: {order5}"}
        order22 = rm._plan_modal_gpu_order(min_vram_gb=22.0, media="image", queue_size=1)
        if "T4" in order22 or "L4" not in order22:
            return {"ok": False, "evidence": f"22 GB floor should exclude T4: {order22}"}

        from backend.agent_loop import _infer_queue_size_from_text
        if _infer_queue_size_from_text("Create 5 images") != 5 or _infer_queue_size_from_text("make two photos") != 2 or _infer_queue_size_from_text("hello") != 1:
            return {"ok": False, "evidence": "Batch-size text inference failed"}
    return {"ok": True, "evidence": f"RunPod cap isolated; fresh Modal 1-img={order1[:3]}, 5-img={order5[:3]}, text batch parser OK"}


checks = [
    {"name": "A: Modal GPU catalog (all-in pricing, no Blackwell)", "fn": _check_modal_catalog},
    {"name": "B: Rolling 20-sample window, workload normalization & video separation", "fn": _check_rolling_norm_and_buckets},
    {"name": "C: Unified corrected_score formula & 1-img vs 5-img queue ranking", "fn": _check_formula_and_queue_size},
    {"name": "D: Cloud-scoped blacklist prune, price-cap isolation & Modal order planner", "fn": _check_isolation_and_planner},
]

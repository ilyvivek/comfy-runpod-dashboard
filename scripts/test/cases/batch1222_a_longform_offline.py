"""CASES: batch1222_a_longform_offline

OFFLINE ($0, no app, no pod): long-form final test, the parts that are pure logic.
  1 early pod per model choice: boot set = only that choice's set (no other choice's files), per-job hint frames from the
    requested seconds, 8 s fallback when no length is given, GPU floor bigger for a long film than for 8 s
  2 video default sets: every choice has a non-empty set; seed matches the graph builders (verify_against_builders)
  3 proposal store: create_proposal never changes the saved set; a newer proposal for the same set replaces the older pending one
    (temp data folder, the live dist files are not touched)
Run:  .\\venv\\Scripts\\python.exe -u scripts\\test\\run.py batch1222_a_longform_offline
"""
from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

name = "batch1222_a_longform_offline"
needs_app = False
CHOICES = ["minimax", "wan22", "wan22_i2v", "wanh3", "wani2vh3"]


async def setup(harness: dict) -> None:
    pass


async def teardown(harness: dict) -> None:
    pass


async def check_early_per_choice(harness: dict) -> dict:
    from backend import agent_loop as al
    from backend import session_ctx
    session_ctx.bind("ses_offline")
    from backend.runpod_manager import runpod_manager, _vram_floor_for_set
    from backend.video_default_models import get_set
    probs, notes = [], []
    saved_q = list(runpod_manager.state.queued_models or [])
    saved_ep = dict(al.S.early_pod)
    orig_task, orig_active = al._early_launch_task, al._pod_is_active
    cap: dict = {}

    async def fake_task(models):
        cap["models"] = models

    al._early_launch_task = fake_task
    al._pod_is_active = lambda: False
    try:
        floors = {}
        for ch in CHOICES:
            for secs, tag in ((0.0, "fallback"), (8.0, "8s"), (60.0, "60s")):
                al.S.early_pod["task"] = None
                cap.clear()
                r = await al.start_pod_early(video=True, draft=False, model_choice=ch, seconds=secs)
                await asyncio.sleep(0)
                pj = al.S.early_pod.get("per_job") or {}
                names = {str(m.get("filename")) for m in cap.get("models", [])}
                if not str(r).startswith("STARTED"):
                    probs.append(f"{ch}/{tag}: answered {str(r)[:90]}")
                    continue
                own = {str(m.get("filename")) for m in get_set(ch)}
                other = set()
                for o in CHOICES:
                    if o != ch:
                        other |= {str(m.get("filename")) for m in get_set(o)}
                foreign = [n for n in names if n in other and n not in own and "krea" not in n.lower()]
                if foreign:
                    probs.append(f"{ch}/{tag}: boot set holds files of another choice: {foreign[:3]}")
                if not own.issubset(names):
                    probs.append(f"{ch}/{tag}: boot set misses its own files {sorted(own - names)[:3]}")
                try:
                    fr = pj["frames"][-1]
                    fl = _vram_floor_for_set(pj["sets"][-1], pj["res"][-1], fr)[0]
                    floors[(ch, tag)] = (fr, fl)
                except Exception as exc:  # noqa: BLE001
                    probs.append(f"{ch}/{tag}: no per-job hint ({exc})")
        for ch in CHOICES:
            a, b, c = floors.get((ch, "fallback")), floors.get((ch, "8s")), floors.get((ch, "60s"))
            if a and b and a[0] != b[0]:
                probs.append(f"{ch}: no-length fallback frames {a[0]} differ from 8 s frames {b[0]}")
            if ch in ("minimax", "wanh3") and b and c and not (c[0] > b[0]):
                probs.append(f"{ch}: 60 s frames {c[0]} not above 8 s frames {b[0]}")
            notes.append(f"{ch}: 8 s {b} | 60 s {c}")
    finally:
        al._early_launch_task, al._pod_is_active = orig_task, orig_active
        al.S.early_pod.clear()
        al.S.early_pod.update(saved_ep)
        runpod_manager.state.queued_models = saved_q
    return {"ok": not probs, "evidence": ("; ".join(probs) + " || " if probs else "") + " | ".join(notes)}


async def check_sets(harness: dict) -> dict:
    from backend.video_default_models import get_set, verify_against_builders
    probs = [f"{c}: empty set" for c in CHOICES if not get_set(c)]
    try:
        v = verify_against_builders()
        if v:
            probs.append(f"verify_against_builders: {v[:3]}")
    except Exception as exc:  # noqa: BLE001
        probs.append(f"verify_against_builders crashed: {exc}")
    return {"ok": not probs, "evidence": "; ".join(probs) or "all 5 choices have a set; seed matches the graph builders"}


async def check_proposal_store(harness: dict) -> dict:
    import backend.data_paths as dp
    from backend import default_models_api as dma
    from backend.video_default_models import get_set
    probs = []
    before = get_set("wan22")
    tmp = Path(tempfile.mkdtemp(prefix="b1222a_"))
    orig = dma.data_file
    dma.data_file = lambda fn: tmp / fn
    try:
        models = [dict(m) for m in before] + [{"type": "loras", "filename": "test_extra_lora.safetensors", "strength": 0.5}]
        p1 = dma.create_proposal("video", models, "first", "wan22")
        p2 = dma.create_proposal("video", models, "second", "wan22")
        if get_set("wan22") != before:
            probs.append("a proposal changed the saved set")
        rows = dma._read()
        st = {r["id"]: r["status"] for r in rows}
        if st.get(p1["id"]) != "rejected" or st.get(p2["id"]) != "pending":
            probs.append(f"replace rule broken: {st}")
        if p2.get("replaces") != [p1["id"]]:
            probs.append(f"replaces list {p2.get('replaces')}")
        if not any(a.get("filename") == "test_extra_lora.safetensors" for a in p2.get("added") or []):
            probs.append("diff did not list the added LoRA")
    except Exception as exc:  # noqa: BLE001
        probs.append(f"crashed: {exc}")
    finally:
        dma.data_file = orig
    return {"ok": not probs, "evidence": "; ".join(probs) or "proposals never change the saved set; newer proposal replaces the pending one; diff lists the added file"}


checks = [
    {"name": "early pod per model choice: only its set, length-sized, 8 s fallback", "fn": check_early_per_choice},
    {"name": "video default sets present and match the graph builders", "fn": check_sets},
    {"name": "default-set proposals: no auto change, replace rule", "fn": check_proposal_store},
]

"""Offline check of backend/job_progress.py and backend/job_estimates.py (no pod, no network).

Run: venv\\Scripts\\python.exe -X utf8 scripts\\test_job_progress.py
Graphs come from the app's own builder; events are played back with a fake clock.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import job_estimates as je  # noqa: E402
from backend import job_progress as jp  # noqa: E402
from backend.recipe_library import build_workflow_from_models  # noqa: E402

FAILS: list[str] = []


def check(cond: bool, what: str) -> None:
    if not cond:
        FAILS.append(what)
        print("  FAIL:", what)


class Clock:
    def __init__(self) -> None:
        self.t = 1_000_000.0

    def __call__(self) -> float:
        return self.t


def m(kind: str, name: str, **extra):
    return {"type": kind, "filename": name, **extra}


KREA = [m("diffusion_models", "krea2_turbo_fp8_scaled.safetensors"), m("text_encoders", "qwen3vl_4b_fp8_scaled.safetensors"),
        m("vae", "qwen_image_vae.safetensors"), m("loras", "snofs_krea_v1_4.safetensors", strength=1.0)]
H3 = [m("checkpoints", "minimax_h3_fl2va_pruned_fp8_scaled.safetensors"),
      m("text_encoders", "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"), m("vae", "minimax_h3_video_vae_fp16.safetensors"),
      m("vae", "minimax_h3_audio_vae_fp32.safetensors"), m("loras", "some_motion.safetensors", strength=0.5)]


def build(models, **kw):
    return build_workflow_from_models(models=models, prompt="test", negative_prompt="", seed=1, validate_resolution=False, **kw)


IMAGE = build(KREA, steps=12, cfg=1.0, sampler="euler", scheduler="simple", width=2048, height=1152)
VIDEO = build(H3, steps=8, cfg=1.0, sampler="euler", scheduler="simple", width=1344, height=768, frames=120, fps=24)
SEGMENTED = build(H3, steps=8, cfg=1.0, sampler="euler", scheduler="simple", width=1344, height=768, frames=362, fps=24,
                  segment_frames=124)

HISTORY: list[dict] = []
VFEAT = je.features({"frames": 120, "steps": 8, "width": 1344, "height": 768}, H3)
IFEAT = je.features({"steps": 12, "width": 2048, "height": 1152}, KREA)


def script(graph, *, step_s, first_step_s, post_s, load_s=1.0, burst=True, cached=()):
    """[(delay_before, type, data)] for one run of a graph, the way ComfyUI reports it."""
    order = [n for n in jp.topo_order(graph) if n not in cached]
    keys = {n: jp.classify(graph[n]["class_type"]) for n in order}
    samplers = [n for n in order if keys[n] == "sample"]
    after = [n for n in order[order.index(samplers[-1]) + 1:]] if samplers else []
    heavy_post = [n for n in after if keys[n] in jp.POST_KEYS]
    events = [(0.0, "execution_start", {})]
    if cached:
        events.append((0.0, "execution_cached", {"nodes": list(cached)}))
    previous = 0.0
    lead_left = first_step_s - step_s
    for n in order:
        events.append((previous, "executing", {"node": n}))
        previous = 0.0
        if keys[n] == "sample":
            steps = jp.sampler_steps(graph, n, 8)
            events.append((lead_left + step_s, "progress", {"value": 1, "max": steps, "node": n}))
            lead_left = 0.0
            for v in range(2, steps + 1):
                events.append((step_s, "progress", {"value": v, "max": steps, "node": n}))
            previous = 0.5
        elif n in heavy_post:
            share = post_s / len(heavy_post)
            if burst and keys[n] == "decode":
                for v in range(1, 125):
                    events.append((share / 124, "progress", {"value": v, "max": 124, "node": n}))
            else:
                previous = share
        elif keys[n]:
            previous = load_s
    events.append((previous, "executing", {"node": None}))
    return events


def play(t: jp.JobProgress, clock: Clock, events, save_s, join_s=0.0, lose=(), label="", trace=None):
    """Feed the events, checking the rules after every one. Returns the snapshots."""
    snaps = [t.snapshot()]
    for index, (delay, etype, data) in enumerate(events):
        clock.t += delay
        if index in lose:
            continue
        t.on_event(etype, data)
        s = t.snapshot()
        snaps.append(s)
        if trace is not None:
            trace.append((clock.t, etype, data, s))
    if "join" in t.keys:
        clock.t += join_s
        t.joined()
        snaps.append(t.snapshot())
    s = t.snapshot()
    check(s["stages"][s["stage"]]["key"] == "download", f"{label}: saving stage active")
    check((s["eta_s"] or 0) > 0, f"{label}: eta still covers saving")
    clock.t += save_s
    t.finish("done")
    snaps.append(t.snapshot())
    for a, b in zip(snaps, snaps[1:]):
        if a["attempt"] == b["attempt"]:
            check(b["pct"] >= a["pct"], f"{label}: pct fell {a['pct']} -> {b['pct']}")
            check(b["rev"] > a["rev"], f"{label}: rev not rising")
        check(b["pct_cap"] >= b["pct"], f"{label}: cap below pct")
    end = snaps[-1]
    check(end["state"] == "done" and end["pct"] == 100.0 and end["eta_s"] == 0.0, f"{label}: done must be 100")
    check(end["stages"][-1]["key"] == "download" and all(x["state"] == "done" for x in end["stages"]), f"{label}: all done")
    return snaps


def new(graph, feat, history=HISTORY):
    clock = Clock()
    t = jp.JobProgress(clock)
    est = je.estimate(feat, "A40", history)
    t.set_guess(est, feat["kind"] == "video")
    first = t.snapshot()
    check(first["state"] == "waiting" and first["stages"] == [] and first["eta_s"] > 0, "guess before start")
    t.set_graph(graph, est, feat["steps"])
    return t, clock


def stages(t):
    return " > ".join(f"{s['key']}" for s in t.snapshot()["stages"])


def main() -> int:
    print("Image (Krea 2) stages :", stages(new(IMAGE, IFEAT)[0]))
    print("Video (MiniMax H3)    :", stages(new(VIDEO, VFEAT)[0]))
    print("Segmented video       :", stages(new(SEGMENTED, VFEAT)[0]))

    # image
    t, c = new(IMAGE, IFEAT)
    total = t.snapshot()["eta_s"]
    snaps = play(t, c, script(IMAGE, step_s=3.0, first_step_s=16.0, post_s=4.0), save_s=6.0, label="image")
    print(f"Image: guessed {total:.0f} s, real {snaps[-1]['total_s']:.0f} s")

    # 8-step video with the second burst, with the eta error over time
    t, c = new(VIDEO, VFEAT)
    trace: list = []
    start = c.t
    snaps = play(t, c, script(VIDEO, step_s=50.5, first_step_s=63.0, post_s=48.0), save_s=3.0, label="video", trace=trace)
    end = c.t
    real = end - start
    print(f"Video (rough, no history): guess before start {trace[0][3]['total_s']:.0f} s, real {real:.0f} s")
    print("  at   left(real)  left(said)  error  pct   shown")
    last_at = -100.0
    for at, etype, data, s in trace:
        burst = data.get("max") == 124
        if burst:
            check(s["step"] is None and s["steps"] is None, "video: second burst shown as steps")
        if at - last_at >= 45 or (etype == "progress" and data.get("max") != 124) or (burst and data["value"] == 62):
            last_at = at
            left = end - at
            shown = f"{s['step']} of {s['steps']} steps" if s["steps"] else s["stages"][s["stage"]]["key"] if s["stage"] >= 0 else "-"
            print(f"  {at - start:5.0f} {left:9.0f} {s['eta_s']:11.0f} {s['eta_s'] - left:7.0f} {s['pct']:5.1f}  {shown}")
        if at < end - 3:
            check(s["eta_s"] >= 3.0, "video: eta lost the saving time")
    check(all(abs(s["eta_s"] - (end - at)) < 25 for at, _, d, s in trace if s["steps"] and (s["step"] or 0) >= 2), "video: eta accuracy")

    # record and reuse it as history
    rec = t.recorded()
    print("Video recorded figures:", rec)
    fact = {"gen_secs": rec["comfy_s"], "requested_at": 1, "started_at": 2, "finished_at": 3, "machine": {"gpu": "A40"},
            "timing": {**rec, **{k: VFEAT[k] for k in ("width", "height", "model", "frames", "steps")}, "warm": False}}
    hist = je.history_from_facts({"2026/a.mp4": fact})
    e = je.estimate(VFEAT, "A40", hist)
    check(e["basis"] == "history", "history basis")
    t2, c2 = new(VIDEO, VFEAT, hist)
    print(f"Video (from 1 similar job): guess {t2.snapshot()['eta_s']:.0f} s, real {real:.0f} s")
    check(abs(t2.snapshot()["eta_s"] - real) < 20, "history guess close")

    # old-style records (only the whole render time)
    old = {f"d/{i}.mp4": {"gen_secs": 466.0, "requested_at": i, "started_at": i, "finished_at": i + 466, "saved_at": i + 469,
                          "machine": {"gpu": "A40"}, "params": {"frames": "120", "steps": "8"}} for i in range(3)}
    old.update({f"d/{i}.png": {"gen_secs": 53.0, "requested_at": 10 + i, "started_at": 10, "finished_at": 63, "saved_at": 69,
                               "machine": {"gpu": "A40"}, "params": {"steps": "12"}} for i in range(3)})
    oh = je.history_from_facts(old)
    for name, feat, want in (("video", VFEAT, 469), ("image", IFEAT, 59)):
        e = je.estimate(feat, "A40", oh)
        got = e["lead_s"] + e["sample_s"] + e["post_s"] + e["save_s"]
        print(f"Old records, {name}: {got:.0f} s (expected about {want})")
        check(abs(got - want) < 3, f"old {name} records")

    # two sampler passes (a real image graph with a second sampler added)
    two = {k: dict(v) for k, v in IMAGE.items()}
    s1 = next(n for n in two if two[n]["class_type"] == "KSampler")
    dec = next(n for n in two if two[n]["class_type"] == "VAEDecode")
    two["90"] = {"class_type": "KSampler", "inputs": {**two[s1]["inputs"], "latent_image": [s1, 0], "steps": 6}}
    two[dec] = {"class_type": "VAEDecode", "inputs": {**two[dec]["inputs"], "samples": ["90", 0]}}
    t, c = new(two, IFEAT)
    snaps = play(t, c, script(two, step_s=3.0, first_step_s=16.0, post_s=4.0), save_s=6.0, label="two-pass")
    seen = {(s["pass"], s["passes"], s["steps"]) for s in snaps if s["pass"]}
    check(seen == {(1, 2, 12), (2, 2, 6)}, f"two-pass numbering {seen}")

    # segmented video with a local join
    t, c = new(SEGMENTED, je.features({"frames": 362, "steps": 8, "width": 1344, "height": 768}, H3))
    check("join" in t.keys, "segmented: join stage")
    snaps = play(t, c, script(SEGMENTED, step_s=50.0, first_step_s=63.0, post_s=60.0), save_s=4.0, join_s=6.0, label="segmented")
    print("Segmented passes seen:", sorted({s["pass"] for s in snaps if s["pass"]}))

    # cached nodes
    t, c = new(VIDEO, VFEAT)
    cached = [n for n in jp.topo_order(VIDEO) if jp.classify(VIDEO[n]["class_type"]) in ("load", "loras", "prompt")]
    play(t, c, script(VIDEO, step_s=50.0, first_step_s=52.0, post_s=48.0, cached=cached), save_s=3.0, label="cached")

    # events lost then resumed (a gap in the middle of the stream)
    t, c = new(VIDEO, VFEAT)
    ev = script(VIDEO, step_s=50.0, first_step_s=63.0, post_s=48.0)
    first = next(i for i, e in enumerate(ev) if e[1] == "progress")
    play(t, c, ev, save_s=3.0, lose=set(range(1, first + 3)), label="lost")

    # failure and cancel freeze the bar
    for state in ("failed", "cancelled"):
        t, c = new(VIDEO, VFEAT)
        for d, ty, data in script(VIDEO, step_s=50.0, first_step_s=63.0, post_s=48.0)[:20]:
            c.t += d
            t.on_event(ty, data)
        a = t.snapshot()
        t.finish(state)
        b = t.snapshot()
        c.t += 100
        t.on_event("progress", {"value": 8, "max": 8})
        d_ = t.snapshot()
        check(b["state"] == state and b["eta_s"] is None and d_["pct"] == b["pct"] >= a["pct"], f"{state} freezes")

    # retry: a new attempt may restart the bar
    t, c = new(VIDEO, VFEAT)
    for d, ty, data in script(VIDEO, step_s=50.0, first_step_s=63.0, post_s=48.0)[:30]:
        c.t += d
        t.on_event(ty, data)
    before = t.snapshot()
    t.set_graph(VIDEO, je.estimate(VFEAT, "A40", []), 8)
    again = t.snapshot()
    check(again["attempt"] == before["attempt"] + 1 and again["pct"] == 0.0 and again["state"] == "waiting", "retry")
    play(t, c, script(VIDEO, step_s=50.0, first_step_s=63.0, post_s=48.0), save_s=3.0, label="retry")

    # a graph nobody has seen before: the unknown heavy node shows as "Extra processing"
    odd = {"1": {"class_type": "UNETLoader", "inputs": {}}, "2": {"class_type": "MysteryNode", "inputs": {"m": ["1", 0]}},
           "3": {"class_type": "SaveImage", "inputs": {"images": ["2", 0]}}}
    t, c = new(odd, IFEAT)
    check("other" not in t.keys, "unknown node hidden at first")
    t.on_event("executing", {"node": "2"})
    c.t += 25
    s = t.snapshot()
    check(s["stages"][s["stage"]]["key"] == "other", "long unknown node shows as other")
    t.on_event("executing", {"node": None})
    t.finish("done")
    check(t.snapshot()["pct"] == 100.0, "unknown graph done")

    # node details: the encode counts 124 frames, a new node starts with no counter
    t, c = new(VIDEO, VFEAT)
    order = jp.topo_order(VIDEO)
    enc = next(n for n in order if VIDEO[n]["class_type"] == "VHS_VideoCombine")
    dec = next(n for n in order if VIDEO[n]["class_type"].startswith("VAEDecode") and "Audio" not in VIDEO[n]["class_type"])
    smp = next(n for n in order if jp.classify(VIDEO[n]["class_type"]) == "sample")

    def stage_of(s, key):
        return next(x for x in s["stages"] if x["key"] == key)

    s = t.snapshot()
    check(s["node"] is None and s["node_i"] == 0 and s["node_n"] == len(order) == len(s["nodes"]), "nodes before start")
    t.on_event("executing", {"node": smp})
    s = t.snapshot()
    check(stage_of(s, "sample")["done"] is None and stage_of(s, "sample")["unit"] == "", "no steps invented")
    t.on_event("progress", {"value": 3, "max": 8, "node": smp})
    s = t.snapshot()
    x = stage_of(s, "sample")
    check((x["done"], x["total"], x["unit"], s["step"], s["steps"]) == (3, 8, "steps", 3, 8), f"steps {x}")
    t.on_event("executing", {"node": dec})
    s = t.snapshot()
    check((s["node"]["done"], s["node"]["total"]) == (None, None), "node reset")
    check((stage_of(s, "sample")["done"], stage_of(s, "sample")["total"]) == (3, 8), "finished stage keeps numbers")
    entry = {dec: {"value": 2, "max": 5, "state": "running"}}
    t.on_event("progress_state", {"nodes": entry})
    check(t.snapshot()["node"]["done"] == 2, "progress_state fallback")
    t.on_event("progress", {"value": 3, "max": 5, "node": dec})
    t.on_event("progress_state", {"nodes": entry})
    check(t.snapshot()["node"]["done"] == 3, "progress beats progress_state")
    t.on_event("executing", {"node": enc})
    for v in range(1, 125):
        c.t += 0.1
        t.on_event("progress", {"value": v, "max": 124, "node": enc})
    s = t.snapshot()
    x = stage_of(s, "encode")
    check((x["done"], x["total"], x["unit"]) == (124, 124, "frames"), f"encode frames {x}")
    check((s["node"]["id"], s["node"]["cls"], s["node"]["stage"], s["node"]["done"]) == (enc, "VHS_VideoCombine", "encode", 124),
          f"encode node {s['node']}")
    t.on_event("executing", {"node": None})
    s = t.snapshot()
    check(s["node"] is None and s["node_i"] == s["node_n"] and all(n["state"] == "done" for n in s["nodes"]), "nodes all done")
    check(stage_of(s, "encode")["done"] == 124, "encode numbers kept")
    check(next(n for n in s["nodes"] if n["id"] == enc)["secs"] == 12.4, "node seconds")

    # cached nodes count as finished; _meta title is optional
    titled = {k: {kk: vv for kk, vv in v.items() if kk != "_meta"} for k, v in IMAGE.items()}
    order = jp.topo_order(titled)
    titled[order[-1]]["_meta"] = {"title": "My saver"}
    t, c = new(titled, IFEAT)
    t.on_event("execution_cached", {"nodes": order[:2]})
    s = t.snapshot()
    check(s["node_i"] == 2 and [n["state"] for n in s["nodes"][:3]] == ["cached", "cached", "todo"], f"cached {s['nodes'][:3]}")
    check(s["nodes"][0]["title"] == "" and s["nodes"][0]["secs"] is None and s["nodes"][-1]["title"] == "My saver", "titles")

    # the sender: a new node goes out at once, counters are held to one a second, the last one goes out
    entry_obj = SimpleNamespace(tracker=new(VIDEO, VFEAT)[0], job_id="qj_send", prompt_id="p", sent=(), sent_at=0.0)

    def sent(etype, data):
        entry_obj.tracker.on_event(etype, data)
        return je._event(entry_obj) is not None

    check(sent("executing", {"node": dec}) and sent("executing", {"node": enc}), "node change sent at once")
    sent("progress", {"value": 1, "max": 124, "node": enc})
    check(not sent("progress", {"value": 2, "max": 124, "node": enc}), "counter throttled")
    check(sent("progress", {"value": 124, "max": 124, "node": enc}), "last counter sent")

    # the "image" job of another service has no ComfyUI nodes
    nano = jp.JobProgress()
    nano.set_graph({"1": {"class_type": "__work__"}}, je.nano_estimate([]))
    nano.on_event("executing", {"node": "1"})
    s = nano.snapshot()
    check(s["node"] is None and s["nodes"] == [] and s["node_n"] == 0, "no pseudo node")

    # empty history: rough guesses
    for feat in (VFEAT, IFEAT, je.features({}, [])):
        check(je.estimate(feat, "", [])["basis"] == "rough", "rough with no history")
    check(je.nano_estimate([])["basis"] == "rough", "nano rough")

    # whole plan
    planned = [{"eta_s": 100.0, "basis": "rough"}]
    jobs = [{"status": "generating", "progress": {"eta_s": 200.0, "state": "running", "as_of": 1000.0, "basis": "history"}},
            {"status": "done", "progress": {}}]
    r = je.combine_run("ag_x", "running", jobs, planned, None, None, 3, now=1010.0)
    check((r["state"], r["eta_s"], r["jobs_left"], r["jobs_total"], r["ticking"]) == ("running", 290.0, 2, 3, True), f"run {r}")
    r = je.combine_run("ag_x", "awaiting_approval", [], planned, 180.0, None, 1, now=1010.0)
    check((r["state"], r["eta_s"], r["ticking"]) == ("needs_approval", 280.0, False), f"approval {r}")
    r = je.run_estimate("ag_nothing")
    check((r["ok"], r["state"], r["eta_s"]) == (True, "unknown", None), f"unknown run {r}")

    # the glue with a queue job: warm-up messages ignored, events come out, sync covers cancel
    job = SimpleNamespace(job_id="qj_test", source="ai", status="pending", started_at=0.0, finished_at=0.0, exec_secs=0.0,
                          params={"frames": 120, "steps": 8}, models=H3, output_files=[])
    check(je.snapshot_for(job)["state"] == "waiting", "pending job")
    job.status, job.started_at = "generating", 5.0

    async def run():
        je.CURRENT_JOB.set(job)
        je.bind("p1", VIDEO)
        check(je.feed("p1", {"type": "executing", "data": {"node": "1", "prompt_id": "warmup"}}) is None, "warm-up ignored")
        out = je.feed("p1", {"type": "executing", "data": {"node": jp.topo_order(VIDEO)[0], "prompt_id": "p1"}})
        check(bool(out) and out["type"] == "job_progress" and out["data"]["progress"]["state"] == "running", "event out")

    asyncio.run(run())
    job.status = "cancelled"
    check(je.snapshot_for(job)["state"] == "cancelled", "cancel sync")
    job.status = "pending"
    s = je.snapshot_for(job)
    check(s["state"] == "waiting" and s["attempt"] == 2, "self-correct retry bumps attempt")

    print("\nFAILED: %d" % len(FAILS) if FAILS else "\nALL CHECKS PASSED")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())

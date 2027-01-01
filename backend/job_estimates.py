"""Time-left guesses from similar finished jobs, and the glue between the queue and backend.job_progress.

Display only: nothing here ever stops, fails, retries, parks or terminates anything, and every public
function swallows its own errors so a progress bug can never affect a generation.
"""

from __future__ import annotations

import contextlib
import contextvars
import logging
import statistics
import threading
import time
from pathlib import Path
from typing import Any, Optional

from backend import job_progress, session_ctx

logger = logging.getLogger("dashboard")

_VIDEO_EXTS = (".mp4", ".webm", ".mov", ".mkv")
_MODEL_TYPES = ("diffusion_models", "checkpoints", "unet", "models")
# Rough figures from real A40 runs (2026-12-31): video 120 frames / 8 steps, image 12 steps.
ROUGH = {
    "video": {"lead_s": 15.0, "step_s": 50.5, "post_s": 48.0, "save_s": 3.0, "join_s": 5.0, "steps": 8, "frames": 120},
    "image": {"lead_s": 13.0, "step_s": 3.0, "post_s": 4.0, "save_s": 6.0, "join_s": 0.0, "steps": 12, "frames": 0},
}
ROUGH_GPU = "A40"
ROUGH_NANO_S = 60.0
ROUGH_BOOT_S = 180.0


def _num(v: Any) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _base(name: Any) -> str:
    return str(name or "").replace("\\", "/").rsplit("/", 1)[-1].lower()


# ------------------------------------------------------------------ features

def features(params: dict[str, Any], models: list[Any], graph: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """What makes one job comparable to another. Unknown values are 0 / "" / None."""
    params = params or {}
    frames = int(_num(params.get("frames")))
    model, loras = "", 0
    for m in models if isinstance(models, list) else []:
        if not isinstance(m, dict) or m.get("svi_extra"):
            continue
        kind = str(m.get("type") or "").lower()
        if kind == "loras":
            loras += 1
        elif kind in _MODEL_TYPES and not model:
            model = _base(m.get("filename") or m.get("url"))
    width, height = int(_num(params.get("width"))), int(_num(params.get("height")))
    if not (width and height):
        parts = str(params.get("resolution") or "").lower().split("x")
        if len(parts) == 2:
            width, height = int(_num(parts[0])), int(_num(parts[1]))
    if graph:
        sizes = []
        for node in graph.values():
            inputs = node.get("inputs") or {} if isinstance(node, dict) else {}
            w, h = inputs.get("width"), inputs.get("height")
            if isinstance(w, int) and isinstance(h, int):
                sizes.append((w * h, w, h))
        if sizes:
            _, width, height = max(sizes)
    return {"kind": "video" if frames > 0 else "image", "model": model, "loras": loras, "width": width,
            "height": height, "frames": frames, "steps": int(_num(params.get("steps")))}


# ------------------------------------------------------------------ history

def history_from_facts(data: dict[str, Any]) -> list[dict[str, Any]]:
    """One row per finished render in generation_facts.json (several files of one job count once)."""
    rows, seen = [], set()
    for key, entry in (data or {}).items():
        if not isinstance(entry, dict):
            continue
        timing = entry.get("timing") or {}
        params = entry.get("params") or {}
        machine = entry.get("machine") or {}
        nano = machine.get("provider") == "Google"
        gen = _num(entry.get("gen_secs")) or _num(timing.get("comfy_s"))
        if nano:
            start = _num(entry.get("started_at"))
            gen = _num(entry.get("saved_at")) - start if start else 0.0
        if gen <= 0:
            continue
        stamp = (entry.get("requested_at"), entry.get("started_at"), entry.get("finished_at"))
        if stamp in seen:
            continue
        seen.add(stamp)
        frames = int(_num(timing.get("frames") or params.get("frames")))
        kind = "nano" if nano else "video" if frames > 0 or str(key).lower().endswith(_VIDEO_EXTS) else "image"
        save = timing.get("save_s")
        if save is None and entry.get("finished_at") and entry.get("saved_at"):
            save = max(0.0, _num(entry["saved_at"]) - _num(entry["finished_at"]))
        rows.append({
            "kind": kind, "gpu": str(machine.get("gpu") or ""), "model": str(timing.get("model") or ""),
            "width": int(_num(timing.get("width"))), "height": int(_num(timing.get("height"))), "frames": frames,
            "steps": int(_num(timing.get("steps") or params.get("steps"))), "warm": timing.get("warm"),
            "gen": gen, "save": save, "stages": timing.get("stages") or {}, "step_s": timing.get("step_s"),
            "lead_s": timing.get("sample_lead_s"), "join_s": timing.get("join_s"), "first": timing.get("first"),
        })
    return rows


def _load_history() -> list[dict[str, Any]]:
    try:
        from backend import generation_facts
        with generation_facts._LOCK:
            data = generation_facts._load_unlocked()
        return history_from_facts(data)
    except Exception as exc:
        logger.warning("[Progress] Could not read the timing history (%s) - using rough guesses.", exc)
        return []


def _ratio(want: float, had: float) -> float:
    return want / had if want > 0 and had > 0 else 1.0


def _pre_lead(r: dict[str, Any]) -> Optional[float]:
    """Measured seconds before sampler step 1 of a finished job (None = not measured)."""
    st = r.get("stages") or {}
    if not st.get("sample"):
        return None
    return sum(_num(st.get(k)) for k in job_progress.PRE_KEYS) + _num(r.get("lead_s"))


def _load_extra(pool: list[dict[str, Any]], gpu: str) -> float:
    """Extra start-up seconds a job pays when its model is not loaded yet, from cold jobs of the same kind."""
    cold = [r for r in pool if r["warm"] is False and _pre_lead(r) is not None]
    cold = [r for r in cold if gpu and r["gpu"] == gpu] or cold
    extras = []
    for r in cold:
        warm = [r2 for r2 in pool if r2["warm"] and _pre_lead(r2) is not None]
        warm = [r2 for r2 in warm if r2["model"] == r["model"]] or warm
        if warm:
            extras.append(max(0.0, _pre_lead(r) - statistics.median(_pre_lead(r2) for r2 in warm)))
    return statistics.median(extras) if extras else 0.0


def estimate(feat: dict[str, Any], gpu: str, history: list[dict[str, Any]], warm: Optional[bool] = None,
             gpu_factor: float = 1.0, first: bool = False) -> dict[str, Any]:
    """Median of the most similar finished jobs, scaled by steps, pixels and frames; rough otherwise."""
    kind = feat.get("kind") or "image"
    rough = ROUGH[kind]
    steps = feat.get("steps") or rough["steps"]
    pixels = (feat.get("width") or 0) * (feat.get("height") or 0)
    frames = feat.get("frames") or 0
    pool = [r for r in history if r["kind"] == kind]
    model = feat.get("model") or ""
    tiers = (
        lambda r: model and r["model"] == model and gpu and r["gpu"] == gpu,
        lambda r: gpu and r["gpu"] == gpu and r["model"] in ("", model),
        lambda r: model and gpu and r["model"] == model,  # this GPU has no history: borrow another's
        lambda r: model and r["model"] == model and not gpu,
        lambda r: not gpu and r["model"] in ("", model),
    )
    rows: list[dict[str, Any]] = []
    for match in tiers:
        rows = [r for r in pool if match(r)]
        if rows:
            break
    borrowed = bool(gpu and rows) and all(r["gpu"] != gpu for r in rows)
    extra = 0.0
    same_warm = [r for r in rows if warm is not None and r["warm"] == warm]
    if warm is False:  # cold: the pod still has to load the model
        firsts = [r for r in same_warm if r.get("first")]
        if first and len(firsts) >= 2:
            rows = firsts
        elif len(same_warm) >= 2:
            rows = same_warm
        else:
            loaded = [r for r in rows if r["warm"]]
            if loaded:
                rows, extra = loaded, _load_extra(pool, gpu)
    elif len(same_warm) >= 2:
        rows = same_warm
    if not rows:
        scale = _ratio(pixels, 0) * _ratio(frames, rough["frames"]) * gpu_factor
        return {"lead_s": rough["lead_s"] * gpu_factor, "sample_s": rough["step_s"] * steps * scale,
                "post_s": rough["post_s"] * scale, "save_s": rough["save_s"], "join_s": rough["join_s"],
                "steps": steps, "stages": {}, "basis": "rough"}
    base_total = rough["lead_s"] + rough["step_s"] * rough["steps"] + rough["post_s"]
    leads, samples, posts, saves, joins = [], [], [], [], []
    mine = _known_gpu_factor(gpu, kind) if borrowed else None
    stages: dict[str, list[float]] = {}
    for r in rows:
        r_steps = r["steps"] or rough["steps"]
        theirs = _known_gpu_factor(r["gpu"], kind) if mine else None
        speed = mine / theirs if mine and theirs else 1.0  # only when both GPUs' speeds are known
        work = _ratio(pixels, r["width"] * r["height"]) * _ratio(frames, r["frames"])
        st = r["stages"]
        if st.get("sample"):
            lead = r["lead_s"]
            if lead is None:
                lead = 0.0
            sample = max(0.0, st["sample"] - _num(lead))
            pre = sum(_num(st.get(k)) for k in job_progress.PRE_KEYS)
            leads.append((pre + _num(lead)) * speed)
            posts.append(sum(_num(st.get(k)) for k in job_progress.POST_KEYS) * work * speed)
            for k, v in st.items():
                if k in job_progress.POST_KEYS:
                    stages.setdefault(k, []).append(_num(v) * work * speed)
                elif k in job_progress.PRE_KEYS:
                    stages.setdefault(k, []).append(_num(v) * speed)
        else:  # only the whole render time is known: split it like the rough figures
            share = r["gen"] / base_total if kind == "video" else r["gen"] / (rough["lead_s"] + rough["step_s"] * r_steps + rough["post_s"])
            per_job_steps = rough["step_s"] * (rough["steps"] if kind == "video" else r_steps)
            leads.append(rough["lead_s"] * share * speed)
            sample = per_job_steps * share
            posts.append(rough["post_s"] * share * work * speed)
        samples.append(sample * steps / r_steps * work * speed)
        if r["save"] is not None:
            saves.append(_num(r["save"]))
        if r["join_s"] is not None:
            joins.append(_num(r["join_s"]))
    med = statistics.median
    if extra:  # the measured start-up stages are from loaded jobs: share out the whole lead instead
        stages = {k: v for k, v in stages.items() if k not in job_progress.PRE_KEYS}
    return {"lead_s": med(leads) + extra, "sample_s": med(samples), "post_s": med(posts),
            "save_s": med(saves) if saves else rough["save_s"], "join_s": med(joins) if joins else rough["join_s"],
            "steps": steps, "stages": {k: med(v) for k, v in stages.items()}, "basis": "rough" if borrowed else "history"}


def nano_estimate(history: list[dict[str, Any]]) -> dict[str, Any]:
    times = [r["gen"] for r in history if r["kind"] == "nano"]
    work = statistics.median(times) if times else ROUGH_NANO_S
    return {"lead_s": 0.0, "sample_s": work, "post_s": 0.0, "save_s": 1.0, "join_s": 0.0, "steps": 1,
            "stages": {}, "basis": "history" if times else "rough"}


def _gpu_name() -> str:
    try:
        from backend.runpod_manager import runpod_manager
        label = str(runpod_manager.state.gpu_label or runpod_manager.state.gpu_id or "")
        return label.split(" · ")[0].strip()
    except Exception:
        return ""


def _gpu_factor(gpu: str, kind: str) -> float:
    """How much slower/faster this GPU is than the A40, from the timings the app already keeps."""
    return _known_gpu_factor(gpu, kind) or 1.0


def _known_gpu_factor(gpu: str, kind: str) -> Optional[float]:
    """The same figure, or None when nothing is known about this GPU."""
    if gpu == ROUGH_GPU:
        return 1.0
    if not gpu:
        return None
    try:
        from backend import gpu_stats
        samples: dict[str, list[float]] = {}
        for pair in (gpu_stats.load().get("pairs") or {}).values():
            name = str(pair.get("label") or "").split(" · ")[0].strip()
            samples.setdefault(name, []).extend(
                _num(x) for k in (f"{kind}_first_samples", f"{kind}_extra_samples") for x in pair.get(k) or [])
        mine, ref = samples.get(gpu), samples.get(ROUGH_GPU)
        if mine and ref:
            return max(0.3, min(3.0, statistics.median(mine) / statistics.median(ref)))
    except Exception:
        pass
    return None


def guess_for(feat: dict[str, Any], warm: Optional[bool] = None, first: bool = False) -> dict[str, Any]:
    gpu = _gpu_name()
    return estimate(feat, gpu, _load_history(), warm, _gpu_factor(gpu, feat.get("kind") or "image"), first)


# ------------------------------------------------------------------ job registry

class _Entry:
    def __init__(self, job: Any) -> None:
        self.job_id = job.job_id
        self.first = False
        self.start_est: Optional[float] = None
        self.start_basis = ""
        self.tracker = job_progress.JobProgress()
        self.started_at = 0.0
        self.prompt_id = ""
        self.exec_ids: set[str] = set()
        self.feat: dict[str, Any] = {}
        self.warm: Optional[bool] = None
        self.guess_key: Any = None
        self.sent: tuple = ()
        self.sent_at = 0.0


_ENTRIES: dict[str, _Entry] = {}
_PROMPTS: dict[str, _Entry] = {}
_LAST_MODEL: dict[str, str] = {}  # pod id -> the model of the last job submitted to it
CURRENT_JOB: contextvars.ContextVar[Any] = contextvars.ContextVar("crd_progress_job", default=None)


def _pod_id() -> str:
    try:
        from backend.runpod_manager import runpod_manager
        return str(runpod_manager.state.pod_id or "")
    except Exception:
        return ""


def _warm_guess(job: Any, model: str) -> tuple[bool, bool]:
    """(the model will already be loaded, no job has used this pod before) for a job not submitted yet."""
    pod = _pod_id()
    prev = _LAST_MODEL.get(pod) if pod else None
    try:
        from backend.generation_queue import generation_queue
        for other in generation_queue._jobs:
            if other.job_id == job.job_id:
                break
            if getattr(other, "session_id", "") != getattr(job, "session_id", ""):
                continue  # another session's job runs on another pod
            if other.source != "nano_banana" and other.status not in ("done", "failed", "cancelled"):
                prev = features(other.params, other.models)["model"]
    except Exception:
        pass
    return prev == model, prev is None


def _entry(job: Any) -> _Entry:
    e = _ENTRIES.get(job.job_id)
    if e is None:
        if len(_ENTRIES) > 300:
            for old in list(_ENTRIES)[:100]:
                gone = _ENTRIES.pop(old)
                for pid in gone.exec_ids | {gone.prompt_id}:
                    _PROMPTS.pop(pid, None)
        e = _ENTRIES[job.job_id] = _Entry(job)
    return e


def _as_session(session_id: Any):
    """Read that session's pod; with no id, stay with the current one (unbound = no pod known)."""
    sid = str(session_id or "")
    return session_ctx.use(sid) if sid else contextlib.nullcontext()


def _sync(job: Any) -> Optional[_Entry]:
    with _as_session(getattr(job, "session_id", "")):
        return _sync_job(job)


def _sync_job(job: Any) -> Optional[_Entry]:
    """Bring the tracker in line with the job's status (covers every cancel / failure / retry path)."""
    status = job.status
    e = _ENTRIES.get(job.job_id)
    if status in ("done", "failed", "cancelled"):
        if e is None and status != "done":
            e = _entry(job)
        if e is not None and e.tracker.state != status:
            e.tracker.finish(status)
        return e
    e = _entry(job)
    t = e.tracker
    restarted = job.started_at and e.started_at and job.started_at != e.started_at
    if t.state in ("done", "failed", "cancelled") or restarted or (status == "pending" and t.graph):
        t.new_attempt()
        e.guess_key, e.started_at, e.feat = None, 0.0, {}
    if job.started_at:
        e.started_at = job.started_at
    nano = job.source == "nano_banana"
    if nano:
        if not t.graph:
            t.set_graph({"1": {"class_type": "__work__"}}, nano_estimate(_load_history()))
            e.start_est, e.start_basis = t.guess_total(), str(t.estimate.get("basis") or "")
        if status == "generating":
            t.on_event("executing", {"node": "1"})
    elif not t.graph:
        feat = features(job.params, job.models)
        warm, first = _warm_guess(job, feat["model"])
        key = (status, _gpu_name(), str(job.params.get("frames")), str(job.params.get("steps")), warm, first)
        if e.guess_key != key:
            e.guess_key = key
            t.set_guess(guess_for(feat, warm, first), feat["kind"] == "video")
    return e


def snapshot_for(job: Any) -> Optional[dict[str, Any]]:
    """job["progress"] (FORMAT section 1)."""
    try:
        e = _sync(job)
        if e is None:  # finished before this run of the app, or recorded from outside
            took = job.exec_secs or (job.finished_at - job.started_at if job.finished_at and job.started_at else 0.0)
            return {"v": 1, "attempt": 1, "rev": 1, "state": "done", "stages": [], "stage": -1, "step": None,
                    "steps": None, "pass": None, "passes": None, "step_s": step_s_for(job), "pct": 100.0, "pct_cap": 100.0,
                    "eta_s": 0.0, "total_s": round(took, 1) if took > 0 else None, "basis": None,
                    "as_of": round(job.finished_at or time.time(), 2), "started_at": job.started_at or None}
        return e.tracker.snapshot()
    except Exception as exc:
        logger.warning("[Progress] Could not work out the progress of job %s: %s", getattr(job, "job_id", "?"), exc)
        return None


def step_s_for(job: Any) -> Optional[float]:
    """Measured seconds per sampler step of a finished job; None = unknown."""
    try:
        if job.status != "done":
            return None
        e = _ENTRIES.get(job.job_id)
        value = e.tracker.recorded().get("step_s") if e is not None else None
        if not value and job.output_files:
            from backend import generation_facts
            value = ((generation_facts.get(job.output_files[0]) or {}).get("timing") or {}).get("step_s")
        return round(float(value), 2) if value else None
    except Exception as exc:
        logger.info("[Progress] Could not read the step time of job %s: %s", getattr(job, "job_id", "?"), exc)
        return None


# ------------------------------------------------------------------ feed (called from the generation path)

def bind(prompt_id: str, graph: dict[str, Any], exec_id: str = "") -> None:
    """The queue job being submitted got this prompt id and this graph."""
    try:
        job = CURRENT_JOB.get()
        if job is None:
            return
        e = _sync(job)
        if e is None:
            return
        feat = features(job.params, job.models, graph)
        with _as_session(getattr(job, "session_id", "")):
            pod = _pod_id()
        if e.prompt_id != prompt_id:  # a resubmission of the same prompt keeps what was true at the start
            e.warm = bool(pod) and _LAST_MODEL.get(pod) == feat["model"]
            e.first = not pod or pod not in _LAST_MODEL
        if pod:
            _LAST_MODEL[pod] = feat["model"]
        e.feat, e.prompt_id = feat, prompt_id
        e.exec_ids = {exec_id or prompt_id}
        _PROMPTS[prompt_id] = _PROMPTS[exec_id or prompt_id] = e
        with _as_session(getattr(job, "session_id", "")):
            est = guess_for(feat, e.warm, e.first)  # reads this job's pod GPU
        e.tracker.set_graph(dict(graph), est, feat["steps"])
        e.start_est, e.start_basis = e.tracker.guess_total(), str(est.get("basis") or "")
        logger.info("[Progress] Job %s: stages %s; expected about %.0f s once it starts (%s).", job.job_id,
                    " > ".join(e.tracker.keys), e.tracker.guess_total() or 0, est.get("basis"))
    except Exception as exc:
        logger.warning("[Progress] Could not set up progress for prompt %s: %s", prompt_id, exc)


def _event(e: _Entry, force: bool = False) -> Optional[dict[str, Any]]:
    snap = e.tracker.snapshot()
    node = snap.get("node") or {}
    # Sent at once: a new stage or node, and a node's counter reaching its end. The rest: 1 per second.
    stage_key = (snap["state"], snap["stage"], snap["attempt"], node.get("id"),
                 node.get("total") is not None and node.get("done") == node.get("total"))
    key = stage_key + (snap["step"], snap["pass"], int(snap["pct"]), node.get("done"))
    now = time.time()
    if not force and (key == e.sent or (key[:5] == e.sent[:5] and now - e.sent_at < 1.0)):
        return None
    if e.sent[:2] != key[:2]:
        logger.info("[Progress] Job %s: %s, stage %s, %.0f%%, about %s s left.", e.job_id, snap["state"],
                    snap["stages"][snap["stage"]]["key"] if snap["stage"] >= 0 else "-", snap["pct"], snap["eta_s"])
    e.sent, e.sent_at = key, now
    return {"type": "job_progress", "data": {"job_id": e.job_id, "prompt_id": e.prompt_id, "progress": snap}}


def feed(prompt_id: str, event: dict[str, Any]) -> Optional[dict[str, Any]]:
    """One ComfyUI stream message; returns a job_progress event when it is worth sending."""
    try:
        e = _PROMPTS.get(prompt_id)
        if e is None:
            return None
        data = event.get("data") or {}
        if data.get("prompt_id") not in (None, prompt_id) and data.get("prompt_id") not in e.exec_ids:
            return None  # another prompt's message (the warm-up is not the job)
        e.tracker.on_event(str(event.get("type") or ""), data)
        return _event(e)
    except Exception as exc:
        logger.warning("[Progress] Could not follow a progress message for prompt %s: %s", prompt_id, exc)
        return None


def saving(prompt_id: str) -> Optional[dict[str, Any]]:
    """ComfyUI finished; the files are being fetched to this PC."""
    try:
        e = _PROMPTS.get(prompt_id)
        if e is None:
            return None
        e.tracker.comfy_done()
        return _event(e)
    except Exception as exc:
        logger.warning("[Progress] Could not mark prompt %s as saving: %s", prompt_id, exc)
        return None


def joined(prompt_id: str) -> None:
    try:
        e = _PROMPTS.get(prompt_id)
        if e is not None:
            e.tracker.joined()
    except Exception as exc:
        logger.warning("[Progress] Could not mark prompt %s as joined: %s", prompt_id, exc)


def finish(job: Any) -> None:
    """The job's files are saved: close the tracker and record the measured figures."""
    try:
        e = _ENTRIES.get(job.job_id)
        if e is None:
            return
        e.tracker.finish("done")
        t = e.tracker
        actual = t.finished_at - t.started_at if t.finished_at and t.started_at else 0.0
        if e.start_est and actual > 0:
            logger.info("[Progress] Job %s finished: predicted %.0f s, actual %.0f s, error %+.0f%%, %s, %s, basis %s.",
                        job.job_id, e.start_est, actual, 100.0 * (e.start_est - actual) / actual,
                        "warm" if e.warm else "cold (first job on the pod)" if e.first else "cold",
                        _gpu_name() or "unknown GPU", e.start_basis or "unknown")
        files = [str(f) for f in job.output_files or []]
        if job.source == "nano_banana" or not e.tracker.graph or not files:
            return
        timing = {**e.tracker.recorded(), **{k: e.feat.get(k) for k in ("width", "height", "model", "frames", "steps")},
                  "loras": e.feat.get("loras", 0), "warm": e.warm,
                  "first": e.first, "est_s": None if e.start_est is None else round(e.start_est, 1),
                  "est_basis": e.start_basis}
        from backend import generation_facts
        for f in files:
            generation_facts.record(f, {"timing": {k: v for k, v in timing.items() if v not in (None, "", {})}})
        _probe_later([f for f in files if f.lower().endswith(_VIDEO_EXTS)])
    except Exception as exc:
        logger.warning("[Progress] Could not record the timings of job %s: %s", getattr(job, "job_id", "?"), exc)


# ------------------------------------------------------------------ video lengths

_SECONDS: dict[str, float] = {}
_PROBING: set[str] = set()


def _probe_worker(files: list[str]) -> None:
    from backend import generation_facts
    for f in files:
        try:
            p = Path(f)
            st = p.stat()
            secs = generation_facts._probe(p, st.st_size, st.st_mtime_ns).get("seconds")
            if secs:
                _SECONDS[f] = float(secs)
                if generation_facts.get(p) is not None:  # never invent an entry for an old file
                    generation_facts.record(p, {"video_seconds": float(secs)})
        except Exception as exc:
            logger.info("[Progress] Could not read the length of %s: %s", f, exc)


def _probe_later(files: list[str]) -> None:
    new = [f for f in files if f not in _PROBING]
    if not new:
        return
    _PROBING.update(new)
    threading.Thread(target=_probe_worker, args=(new,), daemon=True).start()


def output_seconds(job: Any) -> dict[str, float]:
    """job["output_seconds"]: real length of each finished video; a missing key means unknown."""
    out: dict[str, float] = {}
    try:
        videos = [f for f in job.output_files or [] if str(f).lower().endswith(_VIDEO_EXTS)]
        if not videos:
            return out
        from backend import generation_facts
        unknown = []
        for f in videos:
            secs = _SECONDS.get(f) or (generation_facts.get(f) or {}).get("video_seconds")
            if secs:
                _SECONDS[f] = out[f] = float(secs)
            else:
                unknown.append(f)
        _probe_later(unknown)
    except Exception as exc:
        logger.info("[Progress] Could not read the video lengths of job %s: %s", getattr(job, "job_id", "?"), exc)
    return out


# ------------------------------------------------------------------ whole-plan time left

_DOWNLOADS: dict[str, tuple[float, float]] = {}  # source -> (seconds left, noted at)


def note_downloads(source: str, seconds_left: Any) -> None:
    _DOWNLOADS[(session_ctx.current(), source)] = (_num(seconds_left), time.time())  # each session's pod apart


def downloads_left(now: Optional[float] = None) -> float:
    now = now or time.time()
    mine = ("", session_ctx.current())
    return max([secs - (now - at) for (sid, _), (secs, at) in _DOWNLOADS.items() if sid in mine and now - at < 60.0] + [0.0])


_GEN_ACTIONS = ("enqueue_generation", "generate", "generate_training_set", "generate_nano_banana")


def plan_jobs(action: dict[str, Any]) -> list[dict[str, Any]]:
    """The jobs one not-yet-run plan step will make: [{"nano": bool, "params": {}, "models": []}]."""
    kind = str(action.get("type") or "")
    if kind not in _GEN_ACTIONS:
        return []
    params = action.get("params") if isinstance(action.get("params"), dict) else action
    models = action.get("models") or params.get("models")
    job = {"nano": kind == "generate_nano_banana", "params": params, "models": models if isinstance(models, list) else []}
    if kind == "generate_training_set":
        return [job] * len(action.get("entries") or [])
    return [job]


def combine_run(run_id: str, session_status: str, jobs: list[dict[str, Any]], planned: list[dict[str, Any]],
                pod_s: Optional[float], downloads_s: Optional[float], total_steps: int,
                now: Optional[float] = None, ahead: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
    """Pure sum for one run. jobs: queue job dicts; planned: [{"eta_s", "basis"}] for steps not queued yet;
    ahead: other runs' unfinished jobs that go first (their time counts, their number does not)."""
    now = now or time.time()
    live = [j for j in jobs if j.get("status") not in ("done", "failed", "cancelled")]
    ended = [j.get("status") for j in jobs if j not in live]
    left = len(live) + len(planned)
    waiting_user = session_status == "awaiting_approval"
    if waiting_user:
        state = "needs_approval"
    elif left or session_status in ("running", "proposing"):
        state = "running"
    elif ended:
        state = "done" if "done" in ended else "failed" if "failed" in ended else "cancelled"
    elif session_status in ("done", "failed", "cancelled"):
        state = session_status
    else:
        state = "unknown"
    etas, bases, moving = [], set(), False
    for j in live + ((ahead or []) if left else []):
        p = j.get("progress") or {}
        if p.get("eta_s") is not None:
            eta = p["eta_s"]
            if p.get("state") == "running":
                moving = True
                eta = max(0.0, eta - max(0.0, now - p.get("as_of", now)))
            etas.append(eta)
            bases.add(p.get("basis"))
    for p in planned:
        if p.get("eta_s") is not None:
            etas.append(p["eta_s"])
            bases.add(p.get("basis"))
    jobs_s = round(sum(etas), 1) if etas else None
    eta_s = None
    if state in ("running", "needs_approval") and jobs_s is not None:
        eta_s = round(jobs_s + (pod_s or 0.0) + (downloads_s or 0.0), 1)
    elif state == "done":
        eta_s = 0.0
    return {"ok": True, "run_id": run_id, "state": state, "eta_s": eta_s,
            "ticking": state == "running" and (moving or bool(pod_s) or bool(downloads_s)),
            "as_of": round(now, 2),
            "basis": None if eta_s is None else "rough" if "rough" in bases else "history" if "history" in bases else None,
            "parts": {"pod_s": pod_s, "downloads_s": downloads_s, "jobs_s": jobs_s},
            "jobs_left": left, "jobs_total": max(total_steps, len(planned) + len([j for j in jobs if j.get("status") != "cancelled"]))}


def _boot_left(session: Any, now: float) -> tuple[Optional[float], bool]:
    """(seconds of pod start-up still to come or None, pod is booting right now)."""
    from backend import gpu_stats
    from backend.runpod_manager import runpod_manager
    if not session_ctx.current():
        return None, False  # no chat session: no pod is known
    state = runpod_manager.state
    if state.comfy_ready:
        return None, False
    booting = state.status in ("creating", "starting", "running")
    gpu = (state.gpu_id if booting else "") or str(getattr(session, "user_gpu_id", "") or "")
    cloud = str(state.cloud_type or "") if booting else ""
    avg = None
    if gpu:
        avg = (gpu_stats.avg_boot_seconds(gpu, cloud) if cloud else None) or gpu_stats.type_avg_boot_seconds(gpu)
    if not avg:
        seen = [_num(x) for p in (gpu_stats.load().get("pairs") or {}).values() for x in p.get("boot_samples") or []]
        avg = statistics.median(seen) if seen else ROUGH_BOOT_S
    if booting and state.created_at:
        return round(max(20.0, avg - (now - state.created_at)), 1), True
    return round(avg, 1), False


def run_estimate(run_id: str) -> dict[str, Any]:
    """FORMAT section 3. Never raises; an unknown run answers state "unknown"."""
    now = time.time()
    try:
        from backend import agent_loop
        from backend.generation_queue import generation_queue
        session = agent_loop.get_session(run_id)
        every = generation_queue.list_jobs()
        jobs = [j for j in every if run_id and j.get("run_id") == run_id]
        status = str(session.status) if session else ""
        # Each session has its own pod and queue: only its jobs set the loaded model or go first.
        sid = str(getattr(session, "session_id", "") or "") or next((j.get("session_id") or "" for j in jobs), "")
        mine = [j for j in every if (j.get("session_id") or "") == sid]
        planned, total = [], 0
        if session:
            open_run = status in ("proposing", "awaiting_approval", "running")
            history = _load_history()
            owner = getattr(session, "session_id", "")
            with _as_session(owner):
                gpu, pod = _gpu_name(), _pod_id()
            nano_batch: list[float] = []
            prev = _LAST_MODEL.get(pod) if pod else None  # the model loaded when the planned steps start
            for j in mine:
                if j.get("source") != "nano_banana" and j.get("status") not in ("done", "failed", "cancelled"):
                    prev = features(j.get("params") or {}, j.get("models") or [])["model"]
            for index, step in enumerate(session.plan or []):
                for spec in plan_jobs((step or {}).get("action") or {}):
                    total += 1
                    if not open_run or index < session.step_index:
                        continue
                    if spec["nano"]:
                        est = nano_estimate(history)
                        nano_batch.append(est["sample_s"] + est["save_s"])
                        planned.append({"eta_s": None, "basis": est["basis"]})
                        continue
                    feat = features(spec["params"], spec["models"])
                    est = estimate(feat, gpu, history, prev == feat["model"], _gpu_factor(gpu, feat["kind"]), prev is None)
                    prev = feat["model"]
                    planned.append({"eta_s": sum(est[k] for k in ("lead_s", "sample_s", "post_s", "save_s")), "basis": est["basis"]})
            if nano_batch:  # Nano Banana pictures are made side by side
                planned[-1]["eta_s"] = (planned[-1]["eta_s"] or 0.0) + max(nano_batch)
        pod_s = downloads_s = None
        work_left = bool(planned) or any(j.get("status") not in ("done", "failed", "cancelled") for j in jobs)
        needs_pod = work_left and (any(j.get("source") != "nano_banana" for j in jobs) or any(p["eta_s"] is not None for p in planned))
        if needs_pod:
            with _as_session(getattr(session, "session_id", "")):
                pod_s, _booting = _boot_left(session, now)
                dl = downloads_left(now) - (pod_s or 0.0)  # downloads inside the start-up time are counted once
            downloads_s = round(dl, 1) if dl > 0 else None
        # Pod jobs run one after another in queue order: this session's other runs' jobs in front of this run's last one go first.
        ahead = []
        if needs_pod:
            own = [i for i, j in enumerate(mine) if j in jobs and j.get("source") != "nano_banana"
                   and j.get("status") not in ("done", "failed", "cancelled")]
            last = len(mine) if any(p["eta_s"] is not None for p in planned) else max(own, default=0)
            ahead = [j for j in mine[:last] if j not in jobs and j.get("source") != "nano_banana"
                     and j.get("status") not in ("done", "failed", "cancelled")]
        return combine_run(run_id, status, jobs, planned, pod_s, downloads_s, total, now, ahead)
    except Exception as exc:
        logger.warning("[Progress] Could not estimate run %s: %s", run_id, exc)
        return {"ok": True, "run_id": run_id, "state": "unknown", "eta_s": None, "ticking": False,
                "as_of": round(now, 2), "basis": None, "parts": {"pod_s": None, "downloads_s": None, "jobs_s": None},
                "jobs_left": 0, "jobs_total": 0}


_RUN_SENT: dict[str, dict[str, Any]] = {}  # run id -> the plan figure last sent and last logged
_RUN_TRIED: dict[str, float] = {}
RUN_EVERY_S = 2.0


def _run_event(run_id: str) -> Optional[dict[str, Any]]:
    """The run_estimate event, or None when what the card already counts down to is still right."""
    data = run_estimate(run_id)
    now, eta = time.time(), data["eta_s"]
    key = (data["state"], data["jobs_left"], data["jobs_total"], data["ticking"], eta is None)
    last = _RUN_SENT.get(run_id)
    if last and last["key"] == key:
        if eta is None:
            return None
        shown = max(0.0, last["eta"] - (now - last["at"])) if data["ticking"] else last["eta"]
        if abs(eta - shown) < 3.0:
            return None
    logged = (last or {}).get("logged")
    if logged is None or logged[0] != data["state"] or (eta is None) != (logged[1] is None) \
            or (eta is not None and abs(eta - logged[1]) >= 30.0):
        logger.info("[Progress] Plan card %s: %s, about %s s left, %s of %s job(s) to go.", run_id, data["state"],
                    "unknown" if eta is None else round(eta), data["jobs_left"], data["jobs_total"])
        logged = (data["state"], eta)
    _RUN_SENT[run_id] = {"key": key, "eta": eta, "at": now, "logged": logged}
    return {"type": "run_estimate", "data": data}


def run_events(run_ids: Optional[list[str]] = None) -> list[dict[str, Any]]:
    """run_estimate events for runs whose figure, state or counts changed (called on job / status changes)."""
    out = []
    try:
        if run_ids is None:
            from backend.generation_queue import generation_queue
            run_ids = [j.run_id for j in generation_queue._jobs if j.run_id]
        for run_id in dict.fromkeys(r for r in run_ids if r):
            event = _run_event(run_id)
            if event:
                out.append(event)
    except Exception as exc:
        logger.warning("[Progress] Could not prepare the plan estimates: %s", exc)
    return out


def progress_run_events() -> list[dict[str, Any]]:
    """Called when a job reports progress: refresh the plan cards, at most once per 2 s per run."""
    try:
        from backend.generation_queue import generation_queue
        now = time.time()
        due = []
        for job in generation_queue._jobs:
            run_id = job.run_id
            if run_id and job.status not in ("done", "failed", "cancelled") and now - _RUN_TRIED.get(run_id, 0.0) >= RUN_EVERY_S:
                _RUN_TRIED[run_id] = now
                due.append(run_id)
        return run_events(due) if due else []
    except Exception as exc:
        logger.warning("[Progress] Could not refresh the plan estimates: %s", exc)
        return []

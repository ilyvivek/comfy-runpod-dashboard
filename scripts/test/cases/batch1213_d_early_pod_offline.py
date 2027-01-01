"""CASES: batch1213_d_early_pod_offline

OFFLINE and free (no pod, no network, no money). The AI-controlled early pod start,
tested in-process with the pod calls REPLACED by fakes:
  * start_pod answers at once and the race runs in the background
  * a second start_pod while one is in flight does nothing
  * the plan's launch_pod step WAITS for the early race, reuses its pod, never races twice
  * a FAILED early race falls through to the normal launch path
  * the turn-end stop rule: no plan / non-generation plan / error -> pod terminated (also when
    the race is still in flight: terminated the moment it lands); a generation plan keeps it;
    a pod started before the turn is ignored
  * both chat paths (chat and chat_stream) call the stop rule, also on an exception / cancel
  * POST /api/pod/early-start goes through the same background path

The real runpod_manager singleton lives only inside THIS test process; the running app is
never touched. Nothing here can create a pod.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1213_d_early_pod_offline
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import sys
import time
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers.b1213 import ROOT  # noqa: E402

name = "batch1213_d_early_pod_offline"
needs_app = False  # pure-Python case: never touches the running app

FAKE_MODEL = {"type": "checkpoints", "filename": "fake-model.safetensors", "url": "https://example.invalid/x", "size_mb": 1.0}


class _LogCatcher(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.lines: list[str] = []

    def emit(self, record):
        try:
            self.lines.append(record.getMessage())
        except Exception:  # noqa: BLE001
            pass


@contextlib.asynccontextmanager
async def _fakes(launch_s: float = 0.6, fail: str = ""):
    """Replace every pod-touching call with a fake. Yields a recorder dict."""
    import backend.agent_loop as ag
    from backend import session_ctx
    session_ctx.bind("ses_offline")
    import backend.default_models as dm
    from backend.runpod_manager import runpod_manager as rm

    rec = {"launch_calls": 0, "terminate_reasons": [], "live_downloads": [], "first_launch_done_at": None}
    catcher = _LogCatcher()
    _root = logging.getLogger()
    _old_level = _root.level
    _root.setLevel(logging.INFO)
    _root.addHandler(catcher)
    rec["log"] = catcher.lines

    saved = {
        "exec": ag._execute_backend_action, "resolve": dm.resolve, "terminate": rm.terminate_pod,
        "live": rm.download_models_live, "wait": rm.wait_until_comfy_ready,
        "state": (rm.state.pod_id, rm.state.status, rm.state.gpu_label, list(rm.state.queued_models), list(rm.state.boot_models)),
        "creating": rm._creating, "early": dict(ag.S.early_pod), "mainmod": sys.modules.get("backend.main"),
    }
    orig_exec = ag._execute_backend_action

    async def fake_exec(action):
        t = asyncio.current_task()
        if action.get("type") == "launch_pod" and t is ag.S.early_pod.get("task"):
            rec["launch_calls"] += 1
            await asyncio.sleep(launch_s)
            if fail:
                raise RuntimeError(fail)
            rm.state.pod_id = "fakepod1"; rm.state.status = "starting"; rm.state.gpu_label = "FAKE GPU"
            rec["first_launch_done_at"] = time.monotonic()
            return "launched (fake)"
        return await orig_exec(action)

    async def fake_terminate(reason: str = "user request"):
        rec["terminate_reasons"].append(reason)
        rm.state.pod_id = ""; rm.state.status = "offline"
        return rm.state

    async def fake_live(models):
        rec["live_downloads"].append([m.get("filename") for m in models])
        return {"started": [m.get("filename") for m in models]}

    async def fake_wait(**kw):
        return True

    async def _noop(*a, **k):
        return None

    stub = types.SimpleNamespace(_readiness_task=None, _relay_boot_stage=_noop, _relay_boot_progress=_noop, _relay_pod_ready=_noop)
    ag._execute_backend_action = fake_exec
    dm.resolve = lambda **kw: ([dict(FAKE_MODEL)], [])
    rm.terminate_pod = fake_terminate
    rm.download_models_live = fake_live
    rm.wait_until_comfy_ready = fake_wait
    rm.state.pod_id = ""; rm.state.status = "offline"; rm.state.gpu_label = ""; rm.state.queued_models = []; rm.state.boot_models = []
    rm._creating = False
    sys.modules["backend.main"] = stub
    ag.S.early_pod.update({"active": False, "started_ts": 0.0, "pod_id": "", "run_id": "", "task": None, "doomed": False, "doom_reason": "", "failed": ""})
    try:
        yield rec
    finally:
        t = ag.S.early_pod.get("task")
        if t is not None and not t.done():
            with contextlib.suppress(BaseException):
                await asyncio.wait_for(asyncio.shield(t), 5)
        ag._execute_backend_action = saved["exec"]; dm.resolve = saved["resolve"]
        rm.terminate_pod = saved["terminate"]; rm.download_models_live = saved["live"]; rm.wait_until_comfy_ready = saved["wait"]
        rm.state.pod_id, rm.state.status, rm.state.gpu_label, rm.state.queued_models, rm.state.boot_models = saved["state"]
        rm._creating = saved["creating"]
        ag.S.early_pod.clear(); ag.S.early_pod.update(saved["early"])
        if saved["mainmod"] is None:
            sys.modules.pop("backend.main", None)
        else:
            sys.modules["backend.main"] = saved["mainmod"]
        _root.removeHandler(catcher)
        _root.setLevel(_old_level)


def _has(rec, needle: str) -> bool:
    return any(needle in ln for ln in rec["log"])


async def _check_background_return(harness: dict) -> dict:
    import backend.agent_loop as ag
    from backend import session_ctx
    session_ctx.bind("ses_offline")
    async with _fakes(launch_s=0.8) as rec:
        t0 = time.monotonic()
        res = await ag.start_pod_early()
        took = time.monotonic() - t0
        if took > 0.3:
            return {"ok": False, "evidence": f"start_pod_early took {took:.2f}s — it waited for the race (fake race takes 0.8s)"}
        if not res.startswith("STARTED IN THE BACKGROUND"):
            return {"ok": False, "evidence": f"unexpected answer: {res[:160]!r}"}
        if not ag._early_task_in_flight():
            return {"ok": False, "evidence": "no background task is in flight after the answer"}
        res2 = await ag.start_pod_early()
        if not res2.startswith("NO ACTION") or rec["launch_calls"] > 1:
            return {"ok": False, "evidence": f"a second start_pod was not a no-op: {res2[:120]!r}, launch calls={rec['launch_calls']}"}
        await asyncio.wait_for(asyncio.shield(ag.S.early_pod["task"]), 5)
        res3 = await ag.start_pod_early()
        if not res3.startswith("NO ACTION") or "already" not in res3:
            return {"ok": False, "evidence": f"start_pod with a pod already up was not 'NO ACTION': {res3[:120]!r}"}
        if rec["launch_calls"] != 1:
            return {"ok": False, "evidence": f"expected exactly 1 race, saw {rec['launch_calls']}"}
        if not _has(rec, "The early launch finished in"):
            return {"ok": False, "evidence": "the task outcome line ('The early launch finished in ... GPU won ... pod id') was not logged"}
        return {"ok": True, "evidence": f"answered in {took*1000:.0f} ms while the 0.8 s race ran; repeat calls were NO ACTION; exactly 1 race; outcome logged"}


async def _check_plan_waits_and_reuses(harness: dict) -> dict:
    import backend.agent_loop as ag
    from backend import session_ctx
    session_ctx.bind("ses_offline")
    from backend.runpod_manager import runpod_manager as rm
    async with _fakes(launch_s=0.7) as rec:
        await ag.start_pod_early()
        rm.state.queued_models = [dict(FAKE_MODEL), {"type": "loras", "filename": "extra-lora.safetensors", "url": "https://example.invalid/l", "size_mb": 1.0}]
        t0 = time.monotonic()
        res = await asyncio.wait_for(ag._execute_backend_action({"type": "launch_pod"}), 20)
        waited = time.monotonic() - t0
        if waited < 0.4:
            return {"ok": False, "evidence": f"the plan's launch_pod returned after {waited:.2f}s — it did not wait for the 0.7 s early race"}
        if "reusing" not in res.lower():
            return {"ok": False, "evidence": f"launch_pod result does not say it reused the pod: {res!r}"}
        if rec["launch_calls"] != 1:
            return {"ok": False, "evidence": f"a second race was started: launch calls={rec['launch_calls']}"}
        if not _has(rec, "waiting for the early race already in flight"):
            return {"ok": False, "evidence": "missing log line 'waiting for the early race already in flight'"}
        if not _has(rec, "REUSING it, no second launch"):
            return {"ok": False, "evidence": "missing log line 'REUSING it, no second launch'"}
        flat = [f for grp in rec["live_downloads"] for f in grp]
        if "extra-lora.safetensors" not in flat:
            return {"ok": False, "evidence": f"the plan's extra model did not go through the live-download path: {rec['live_downloads']}"}
        return {"ok": True, "evidence": f"launch_pod waited {waited:.2f}s, reused the pod, 1 race total; the extra model went to the live-download path ({flat})"}


async def _check_failed_race_falls_through(harness: dict) -> dict:
    import backend.agent_loop as ag
    from backend import session_ctx
    session_ctx.bind("ses_offline")
    from backend.runpod_manager import runpod_manager as rm
    async with _fakes(launch_s=0.2, fail="fake: no GPU available") as rec:
        await ag.start_pod_early()
        rm.state.queued_models = []  # makes the REAL normal path stop early with its own clear error (no pod call)
        try:
            await asyncio.wait_for(ag._execute_backend_action({"type": "launch_pod"}), 20)
            return {"ok": False, "evidence": "launch_pod did not fall through to the normal path after the early race failed"}
        except RuntimeError as exc:
            if "No models are queued" not in str(exc):
                return {"ok": False, "evidence": f"unexpected error from the normal path: {exc}"}
        if not ag.S.early_pod.get("failed"):
            return {"ok": False, "evidence": "the early task's failure was not recorded"}
        if ag.S.early_pod.get("active"):
            return {"ok": False, "evidence": "the failed early start is still marked active"}
        if not _has(rec, "The early launch FAILED") or not _has(rec, "falling through to the normal launch"):
            return {"ok": False, "evidence": "failure / fall-through log lines missing"}
        return {"ok": True, "evidence": "failed race recorded and logged; the plan's launch_pod fell through to the normal path (which here stopped on its own 'No models are queued' check)"}


async def _turn_end_case(plan, *, in_flight: bool, started_before_turn: bool = False, reason: str = "test"):
    import backend.agent_loop as ag
    from backend import session_ctx
    session_ctx.bind("ses_offline")
    async with _fakes(launch_s=0.5) as rec:
        if started_before_turn:
            await ag.start_pod_early()
            await asyncio.wait_for(asyncio.shield(ag.S.early_pod["task"]), 5)
            turn_started = time.time() + 1.0
        else:
            turn_started = time.time() - 0.01
            await ag.start_pod_early()
            if not in_flight:
                await asyncio.wait_for(asyncio.shield(ag.S.early_pod["task"]), 5)
        await ag.early_pod_turn_end(turn_started, plan, reason)
        mid = list(rec["terminate_reasons"])
        t = ag.S.early_pod.get("task")
        if t is not None:
            await asyncio.wait_for(asyncio.shield(t), 5)
        return mid, list(rec["terminate_reasons"]), dict(ag.S.early_pod), list(rec["log"])


async def _check_turn_end_rules(harness: dict) -> dict:
    gen = [{"step": 1, "action": {"type": "set_prompt", "value": "x"}}, {"step": 2, "action": {"type": "enqueue_generation"}}]
    nogen = [{"step": 1, "action": {"type": "set_prompt", "value": "x"}}]
    problems = []
    # 1 no plan, race finished -> terminated at once
    mid, end, _st, logs = await _turn_end_case(None, in_flight=False)
    if len(mid) != 1 or "AI's turn ended without a generation plan" not in mid[0]:
        problems.append(f"no plan: expected 1 immediate terminate, got {mid}")
    if not any("Terminating the early-started pod: the AI's turn ended without a generation plan" in l for l in logs):
        problems.append("no plan: the plain-English reason line was not logged")
    # 2 plan without generation -> terminated
    mid, end, _st, _ = await _turn_end_case(nogen, in_flight=False)
    if len(end) != 1:
        problems.append(f"non-generation plan: expected 1 terminate, got {end}")
    # 3 generation plan -> kept
    mid, end, st, _ = await _turn_end_case(gen, in_flight=False)
    if end:
        problems.append(f"generation plan: pod was terminated ({end})")
    # 4 race still in flight + no plan -> not terminated yet (mid empty), terminated when it lands (exactly once)
    mid, end, st, logs = await _turn_end_case(None, in_flight=True)
    if mid:
        problems.append(f"in flight: terminate happened before the race landed ({mid})")
    if len(end) != 1:
        problems.append(f"in flight: expected exactly 1 terminate once the race landed, got {end}")
    if not any("still in flight" in l for l in logs):
        problems.append("in flight: 'still in flight' warning not logged")
    # 5 race in flight + generation plan -> kept
    mid, end, _st, _ = await _turn_end_case(gen, in_flight=True)
    if end:
        problems.append(f"in flight + generation plan: terminated ({end})")
    # 6 pod started BEFORE this turn -> ignored
    mid, end, _st, _ = await _turn_end_case(None, in_flight=False, started_before_turn=True)
    if end:
        problems.append(f"a pod started before the turn was terminated ({end})")
    if problems:
        return {"ok": False, "evidence": " | ".join(problems)}
    return {"ok": True, "evidence": "no plan / no-generation plan -> stopped; generation plan -> kept; in-flight race -> stopped exactly once when it lands; earlier pod ignored"}


async def _check_deliberate_stop_marker(harness: dict) -> dict:
    src = (ROOT / "backend" / "runpod_manager.py").read_text(encoding="utf-8", errors="ignore")
    ag = (ROOT / "backend" / "agent_loop.py").read_text(encoding="utf-8", errors="ignore")
    if "_last_terminate_ts" not in src:
        return {"ok": False, "evidence": "runpod_manager has no _last_terminate_ts (deliberate-stop record)"}
    calls = ag.count("runpod_manager.terminate_pod(reason=\"early-started pod")
    if calls < 2:
        return {"ok": False, "evidence": f"expected the early-pod stop to use terminate_pod in 2+ places, found {calls}"}
    return {"ok": True, "evidence": f"every early-pod stop goes through terminate_pod ({calls} call sites), which records the deliberate-stop timestamp"}


async def _check_chat_paths_call_stop_rule(harness: dict) -> dict:
    import backend.agent_loop as ag
    from backend import session_ctx
    session_ctx.bind("ses_offline")
    import backend.assistant as asst
    calls: list[tuple] = []
    orig_rule = ag.early_pod_turn_end
    orig_inner, orig_stream_inner = asst._chat_inner, asst._chat_stream_inner

    async def rec_rule(turn_started, plan, why):
        calls.append((plan, why))

    async def boom(*a, **k):
        raise RuntimeError("simulated AI failure")

    async def ok_inner(*a, **k):
        return {"reply": "hi", "actions": [], "plan": [{"step": 1, "action": {"type": "enqueue_generation"}}]}

    async def ok_stream(*a, **k):
        yield {"type": "status", "message": "x"}
        yield {"type": "done", "plan": [{"step": 1, "action": {"type": "enqueue_generation"}}]}

    async def boom_stream(*a, **k):
        yield {"type": "status", "message": "x"}
        raise RuntimeError("simulated stream failure")

    async def long_stream(*a, **k):
        for i in range(100):
            yield {"type": "status", "message": str(i)}

    ag.early_pod_turn_end = rec_rule
    problems = []
    try:
        asst._chat_inner = boom
        try:
            await asst.chat("hi", [])
        except RuntimeError:
            pass
        if len(calls) != 1 or "RuntimeError" not in calls[0][1]:
            problems.append(f"chat() exception: stop rule calls={calls}")
        calls.clear()
        asst._chat_inner = ok_inner
        await asst.chat("hi", [])
        if len(calls) != 1 or not calls[0][0]:
            problems.append(f"chat() success: the plan was not passed to the rule: {calls}")
        calls.clear()
        asst._chat_stream_inner = ok_stream
        async for _ in asst.chat_stream("hi", []):
            pass
        if len(calls) != 1 or not calls[0][0]:
            problems.append(f"chat_stream() success: plan not passed: {calls}")
        calls.clear()
        asst._chat_stream_inner = boom_stream
        try:
            async for _ in asst.chat_stream("hi", []):
                pass
        except RuntimeError:
            pass
        if len(calls) != 1 or calls[0][0] is not None:
            problems.append(f"chat_stream() exception: calls={calls}")
        calls.clear()
        asst._chat_stream_inner = long_stream
        gen = asst.chat_stream("hi", [])
        await gen.__anext__()
        await gen.aclose()  # the user cancelled / the connection closed
        if len(calls) != 1 or "cancel" not in calls[0][1]:
            problems.append(f"chat_stream() cancel: calls={calls}")
    finally:
        ag.early_pod_turn_end = orig_rule
        asst._chat_inner, asst._chat_stream_inner = orig_inner, orig_stream_inner
    if problems:
        return {"ok": False, "evidence": " | ".join(problems)}
    return {"ok": True, "evidence": "chat and chat_stream both run the stop rule at the end of the turn: on success (with the plan), on an exception, and on a user cancel"}


async def _check_retry_endpoint(harness: dict) -> dict:
    import backend.agent_loop as ag
    from backend import session_ctx
    session_ctx.bind("ses_offline")
    # The Retry endpoint must be a thin wrapper over start_pod_early (the same background path).
    src = (ROOT / "backend" / "main.py").read_text(encoding="utf-8", errors="ignore")
    i = src.find('@app.post("/api/pod/early-start")')
    body = src[i:i + 900]
    if i < 0 or "start_pod_early()" not in body or 'startswith("STARTED")' not in body:
        return {"ok": False, "evidence": "POST /api/pod/early-start is not a wrapper over start_pod_early / does not report STARTED"}
    async with _fakes(launch_s=0.5) as rec:
        res = await ag.start_pod_early()
        if not res.startswith("STARTED"):
            return {"ok": False, "evidence": f"the answer the endpoint reports on does not start with STARTED: {res[:80]!r}"}
        await asyncio.wait_for(asyncio.shield(ag.S.early_pod["task"]), 5)
    js = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8", errors="ignore")
    if "/api/pod/early-start" not in js:
        return {"ok": False, "evidence": "the frontend never calls /api/pod/early-start (Retry with no plan would crash or do nothing)"}
    return {"ok": True, "evidence": "the Retry endpoint wraps start_pod_early (answer starts with STARTED, which the endpoint reports as ok) and the frontend calls it"}


checks = [
    {"name": "D: start_pod answers at once, races in the background, repeats are no-ops", "fn": _check_background_return},
    {"name": "D: the plan's launch_pod waits for the early race and reuses its pod (one race)", "fn": _check_plan_waits_and_reuses},
    {"name": "D: a failed early race falls through to the normal launch", "fn": _check_failed_race_falls_through},
    {"name": "D: turn-end stop rule (no plan / no generation / in flight / generation plan / earlier pod)", "fn": _check_turn_end_rules},
    {"name": "D: early-pod stop uses the deliberate-stop terminate path", "fn": _check_deliberate_stop_marker},
    {"name": "D: chat and chat_stream run the stop rule on success, error and cancel", "fn": _check_chat_paths_call_stop_rule},
    {"name": "D: Retry endpoint uses the same background start", "fn": _check_retry_endpoint},
]

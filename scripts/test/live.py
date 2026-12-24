"""Live control + fine-grained timing for the test harness (test tooling only, not part of the app).

WHAT IT GIVES A CODER (Claude Code, Antigravity or Kilo - it is all plain files):
  scripts/test/results/live/current.json            pointer: run id, pid, paths of the files below
  scripts/test/results/live/<run-id>/events.jsonl   one JSON line per event (ISO timestamp + seconds since start)
  scripts/test/results/live/<run-id>/control.json   write commands here; the harness reads it every ~5 s
  scripts/test/results/live/<run-id>/timing.txt     written at the end: total, per case, per check, slowest steps, wait time
Attention events ({"type":"attention","level":"fail|stuck|needs_input"}) are ALSO printed to the console as a plain
"ATTENTION: ..." line, which .claude/tools/stall_watch.js treats as an ALERT (wakes the watcher).

Control commands (JSON, one object, a list, or {"commands":[...]}):
  {"cmd":"pause"} / {"cmd":"resume"}      pause keeps the app and the pod alive; heartbeat event every 60 s
  {"cmd":"skip_check","name":"part"}      skip the next check whose name contains "part"
  {"cmd":"retry_check","name":"part"}     re-run the check(s) whose name contains "part" (this case) at the next boundary
  {"cmd":"reload"}                        re-import the case module and helper modules; applies to the NEXT check
  {"cmd":"abort_after_current"}           finish the current check, then clean teardown (pods terminated), stop the run

SAFETY: nothing here changes a stall/boot threshold or kills a pod. Slow steps only produce soft warnings.
"""
from __future__ import annotations

import asyncio
import functools
import importlib
import inspect
import json
import os
import re
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

TEST_DIR = Path(__file__).resolve().parent
LIVE_ROOT = TEST_DIR / "results" / "live"

STUCK_AFTER_S = float(os.getenv("CRD_LIVE_STUCK_S", "90"))        # no progress -> attention (soft)
DEFAULT_EXPECT_S = float(os.getenv("CRD_LIVE_EXPECT_S", "300"))   # a check slower than this -> soft attention
HEARTBEAT_S = 60.0
CONTROL_POLL_S = 5.0

_lock = threading.RLock()
_S: dict = {
    "active": False, "role": "main", "dir": None, "events": None, "control": None,
    "t0": 0.0, "epoch0": 0.0, "run_id": "",
    "paused": False, "pause_total": 0.0, "abort": False, "reload": False,
    "skip": [], "retry": [], "last_poll": 0.0, "last_progress": 0.0, "stuck_flagged_at": 0.0,
    "open": {}, "next_id": 1, "finished": False,
    "gen_state": "", "last_pct_bucket": -1, "throttle": {},
}
ABORT_PROBE = lambda: False   # harness sets this: True when the app closed / boot failure (ends a pause)
_orig_sleep = asyncio.sleep


# ------------------------------------------------------------------ events

def _iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def active() -> bool:
    return bool(_S["active"])


def emit(type_: str, _progress: bool = True, **kw) -> None:
    """Append one JSON line to events.jsonl. Never raises."""
    if not _S["active"]:
        return
    try:
        rec = {"ts": _iso(), "t": round(time.monotonic() - _S["t0"], 3), "epoch": round(time.time(), 3),
               "pid": os.getpid(), "actor": "harness", "type": type_}
        rec.update(kw)
        line = json.dumps(rec, default=str, ensure_ascii=False)
        with _lock:
            with open(_S["events"], "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
            if _progress:
                _S["last_progress"] = time.time()
    except Exception:
        pass


def attention(level: str, reason: str, context: str = "") -> None:
    """level: fail | stuck | needs_input. Event + a plain console line the stall watcher wakes on."""
    emit("attention", _progress=False, level=level, reason=reason, context=(context or "")[:1500])
    try:
        ctx = (context or "").replace("\n", " ")[:300]
        print(f"ATTENTION: [{level}] {reason}" + (f" | {ctx}" if ctx else ""), flush=True)
    except Exception:
        pass


def progress() -> None:
    _S["last_progress"] = time.time()


# ------------------------------------------------------------------ timing

class _Timed:
    """with live.timed("label"): ...   /   async with live.timed("label"): ...   /   @live.timed("label")"""

    def __init__(self, label: str, kind: str = "step", expected_s: float | None = None, milestone: str = ""):
        self.label, self.kind, self.expected_s, self.milestone = label, kind, expected_s, milestone
        self._id = 0
        self._t = 0.0
        self._epoch = 0.0
        self._depth = 0

    def _begin(self):
        if not _S["active"]:
            return
        with _lock:
            self._id = _S["next_id"]
            _S["next_id"] += 1
            self._depth = len(_S["open"])
            self._t, self._epoch = time.perf_counter(), time.time()
            _S["open"][self._id] = {"label": self.label, "kind": self.kind, "epoch": self._epoch,
                                    "expected_s": self.expected_s, "warned": False}

    def _end(self, exc):
        if not self._id:
            return
        dur = time.perf_counter() - self._t
        with _lock:
            _S["open"].pop(self._id, None)
        extra = {}
        if exc is not None and not isinstance(exc, (GeneratorExit,)):
            extra["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
        if dur >= 0.2 or extra or self.kind in ("case", "check"):
            emit("step", label=self.label, kind=self.kind, dur=round(dur, 3), start_epoch=round(self._epoch, 3),
                 depth=self._depth, **extra)
        if self.milestone and not extra:
            emit(self.milestone, label=self.label, dur=round(dur, 3))
        self._id = 0

    def __enter__(self):
        self._begin()
        return self

    def __exit__(self, et, ev, tb):
        self._end(ev)
        return False

    async def __aenter__(self):
        self._begin()
        return self

    async def __aexit__(self, et, ev, tb):
        self._end(ev)
        return False

    def __call__(self, fn):
        return _wrap(fn, self.label, self.kind, self.expected_s, self.milestone)


def timed(label: str, kind: str = "step", expected_s: float | None = None, milestone: str = "") -> _Timed:
    return _Timed(label, kind, expected_s, milestone)


def _wrap(fn, label, kind, expected_s=None, milestone=""):
    if getattr(fn, "_live_wrapped", False):
        return fn
    if inspect.iscoroutinefunction(fn):
        @functools.wraps(fn)
        async def aw(*a, **k):
            with _Timed(label, kind, expected_s, milestone):
                return await fn(*a, **k)
        aw._live_wrapped = True
        return aw

    @functools.wraps(fn)
    def sw(*a, **k):
        with _Timed(label, kind, expected_s, milestone):
            return fn(*a, **k)
    sw._live_wrapped = True
    return sw


_MILESTONE_BY_NAME = {
    "step_send_prompt": "ai_send", "step_wait_plan": "ai_reply_received", "step_wait_image": "image_ready",
    "step_wait_run_done": "run_done", "step_wait_pod_gone": "pod_gone", "send_prompt": "ai_send",
    "click_approve_plan": "plan_approved", "send_with_refusal_ladder": "ai_reply_received",
}


def _kind_for(name: str) -> str:
    n = name.lower()
    if "wait" in n:
        return "wait"
    if "screenshot" in n or n in ("shots", "shot"):
        return "screenshot"
    if any(k in n for k in ("click", "send_prompt", "open_", "close_", "switch_", "upload", "set_", "pick_", "scroll")):
        return "ui"
    return "step"


def instrument(module_name: str) -> None:
    """Wrap every public function (and public class method) defined in the module with timing.
    Called at the bottom of each helper module, so cases need no edits and a reload re-wraps the fresh code."""
    mod = sys.modules.get(module_name)
    if mod is None:
        return
    short = module_name.rsplit(".", 1)[-1]
    for name, obj in list(vars(mod).items()):
        if name.startswith("_"):
            continue
        if inspect.isfunction(obj) and obj.__module__ == module_name:
            setattr(mod, name, _wrap(obj, f"{short}.{name}", _kind_for(name), None, _MILESTONE_BY_NAME.get(name, "")))
        elif inspect.isclass(obj) and obj.__module__ == module_name:
            for mname, m in list(vars(obj).items()):
                if mname.startswith("_") or not inspect.isfunction(m):
                    continue
                setattr(obj, mname, _wrap(m, f"{short}.{obj.__name__}.{mname}", _kind_for(mname), None,
                                          _MILESTONE_BY_NAME.get(mname, "")))


# ------------------------------------------------------------------ app log milestones

_NOISE = ("uvicorn.access", "Pod scan:", "Fetched pod log", "PodGPU", "TimeLock", "Tray: status", "StallHistory", "asyncio")
_MILESTONES = [
    (re.compile(r"Workflow submitted"), "gen_queued"),
    (re.compile(r"Progress stream connected|Executing node"), "gen_started"),
    (re.compile(r"Prompt \S+ ended|Progress stream ended"), "gen_finished"),
    (re.compile(r"Saved .*_seg\d+|Downloaded finished segment"), "piece_saved"),
    # exact lines only (the old loose patterns fired 12 launch events for one pod); each once per pod id
    (re.compile(r"RACE WINNER is now the session pod: .*?id=(\w+)"), "pod_launch"),
    (re.compile(r"\[Create\] Pod ready \d+ s after the GPU race started"), "pod_ready"),
    (re.compile(r"Parking pod|Terminating \d+ pod|terminated successfully"), "pod_end"),
    (re.compile(r"Download complete"), "download_complete"),
    (re.compile(r"BOOT FAILURE"), "boot_failure"),
]
_DL_RE = re.compile(r"(?i)download(ing|ed)?[^\n]{0,80}(\d+(\.\d+)?\s?%|\bGB\b|\bMB\b)")
_PCT_RE = re.compile(r"Progress: step (\d+) of (\d+) \((\d+)%\)")


def on_log_line(line: str) -> None:
    """Called for every new dashboard.log line (LogWatcher). Cheap; never raises."""
    if not _S["active"] or _S["role"] != "main":
        return
    try:
        if any(n in line for n in _NOISE):
            return
        progress()
        m = _PCT_RE.search(line)
        if m:
            bucket = int(m.group(3)) // 25
            if bucket != _S["last_pct_bucket"]:
                _S["last_pct_bucket"] = bucket
                emit("gen_progress", step=int(m.group(1)), of=int(m.group(2)), pct=int(m.group(3)))
            if _S["gen_state"] == "queued":
                _S["gen_state"] = "started"
                emit("gen_started", line=line[-160:])
            return
        for rx, name in _MILESTONES:
            mm = rx.search(line)
            if mm:
                if name in ("pod_launch", "pod_ready"):
                    key = f"{name}:{mm.group(1) if mm.groups() else _S.get('last_pod', '')}"
                    if name == "pod_launch":
                        _S["last_pod"] = mm.group(1)
                        _S["pod_ready_n"] = 0
                    else:
                        key = f"pod_ready:{_S.get('last_pod', '')}"
                    seen = _S.setdefault("pod_seen", set())
                    if key in seen:
                        return
                    seen.add(key)
                if name == "gen_queued":
                    _S["gen_state"], _S["last_pct_bucket"] = "queued", -1
                elif name == "gen_started":
                    if _S["gen_state"] != "queued":
                        return
                    _S["gen_state"] = "started"
                elif name == "gen_finished":
                    if _S["gen_state"] not in ("queued", "started"):
                        return
                    _S["gen_state"] = ""
                emit(name, line=line[-220:])
                return
        if _DL_RE.search(line):
            now = time.time()
            if now - _S["throttle"].get("dl", 0) >= 30:
                _S["throttle"]["dl"] = now
                emit("download_progress", line=line[-220:])
    except Exception:
        pass


# ------------------------------------------------------------------ control file

def add_note(text: str) -> None:
    """A case adds a line to the 'speed review notes' block of timing.txt (also kept as an event)."""
    try:
        _S.setdefault("notes", []).append(str(text))
        emit("speed_note", text=str(text)[:600])
    except Exception:
        pass


def pause_total() -> float:
    return _S["pause_total"]


def abort_requested() -> bool:
    return bool(_S["abort"])


def take_reload() -> bool:
    r = _S["reload"]
    _S["reload"] = False
    return r


def take_skip(check_name: str) -> str:
    """Return the skip pattern that matches check_name (and consume it), or ''."""
    low = (check_name or "").lower()
    for p in list(_S["skip"]):
        if p in low:
            _S["skip"].remove(p)
            return p
    return ""


def pending_retries() -> list[str]:
    return list(_S["retry"])


def consume_retry(pattern: str) -> None:
    if pattern in _S["retry"]:
        _S["retry"].remove(pattern)


def _apply(cmd: dict) -> None:
    name = str(cmd.get("cmd", "")).strip().lower()
    arg = str(cmd.get("name") or cmd.get("check") or "").strip().lower()
    if name == "pause":
        _S["paused"] = True
        res = "paused (the app and pod stay alive)"
    elif name == "resume":
        _S["paused"] = False
        res = "resumed"
    elif name == "skip_check" and arg:
        _S["skip"].append(arg)
        res = f"will skip the next check containing {arg!r}"
    elif name == "retry_check" and arg:
        _S["retry"].append(arg)
        res = f"will re-run the check(s) containing {arg!r} at the next boundary"
    elif name == "reload":
        _S["reload"] = True
        res = "case + helper modules reload before the next check"
    elif name == "abort_after_current":
        _S["abort"] = True
        _S["paused"] = False
        res = "run stops after the current check; clean teardown (pods terminated)"
    else:
        emit("control_ack", cmd=name or str(cmd), arg=arg, result="IGNORED: unknown command or missing name")
        return
    emit("control_ack", cmd=name, arg=arg, result=res)
    print(f"[harness] CONTROL command applied: {name} {arg} -> {res}", flush=True)


def _poll_control() -> None:
    p = _S["control"]
    if not p or not p.exists():
        return
    work = p.with_name("control.processing.json")
    try:
        os.replace(p, work)          # atomic: a new write by the coder after this point is never lost
    except OSError:
        return                        # the writer still has it open - try again next poll
    try:
        data = json.loads(work.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        emit("control_error", error=str(exc)[:200])
        try:
            os.replace(work, p.with_name("control.bad.json"))
        except OSError:
            pass
        return
    if isinstance(data, dict) and isinstance(data.get("commands"), list):
        cmds = data["commands"]
    elif isinstance(data, dict):
        cmds = [data]
    elif isinstance(data, list):
        cmds = data
    else:
        cmds = []
    for c in cmds:
        _apply({"cmd": c} if isinstance(c, str) else (c if isinstance(c, dict) else {}))
    try:
        work.unlink()
    except OSError:
        pass


def tick(boundary: bool = False) -> float:
    """Read the control file (rate-limited to ~5 s unless boundary) and block while paused.
    Returns the seconds spent paused in this call (callers extend their own deadlines by it)."""
    if not _S["active"] or _S["role"] != "main":
        return 0.0
    now = time.time()
    if not boundary and now - _S["last_poll"] < CONTROL_POLL_S:
        return 0.0
    _S["last_poll"] = now
    _poll_control()
    if not _S["paused"]:
        return 0.0
    t0 = time.time()
    last_hb = t0
    emit("pause_start")
    print(f"[harness] PAUSED at {time.strftime('%H:%M:%S')} via control.json - app and pod stay alive; "
          f"write {{\"cmd\":\"resume\"}} to continue.", flush=True)
    while _S["paused"] and not _S["abort"]:
        try:
            if ABORT_PROBE():
                break
        except Exception:
            pass
        time.sleep(1.0)
        _poll_control()
        if time.time() - last_hb >= HEARTBEAT_S:
            last_hb = time.time()
            emit("heartbeat", _progress=False, paused_for=round(last_hb - t0, 1))
    dur = time.time() - t0
    _S["paused"] = False
    _S["pause_total"] += dur
    _S["last_progress"] = time.time()
    emit("pause_end", dur=round(dur, 3))
    print(f"[harness] RESUMED after {dur:.0f} s paused.", flush=True)
    return dur


async def _sleep_with_tick(delay, result=None):
    # every async wait in every case/helper passes through asyncio.sleep: control commands apply inside long waits
    try:
        tick()
    except Exception:
        pass
    return await _orig_sleep(delay, result)


# ------------------------------------------------------------------ monitor (soft warnings only)

def _monitor() -> None:
    while not _S["finished"]:
        time.sleep(5.0)
        try:
            if _S["paused"]:
                continue
            now = time.time()
            idle = now - _S["last_progress"]
            if idle >= STUCK_AFTER_S and (now - _S["stuck_flagged_at"] >= 300 or _S["stuck_flagged_at"] < _S["last_progress"]):
                _S["stuck_flagged_at"] = now
                with _lock:
                    cur = [f"{v['label']} ({now - v['epoch']:.0f}s)" for v in list(_S["open"].values())[-4:]]
                attention("stuck", f"no progress for {idle:.0f} s", "open steps: " + "; ".join(cur))
            with _lock:
                items = list(_S["open"].values())
            for v in items:
                exp = v["expected_s"] if v["expected_s"] else (DEFAULT_EXPECT_S if v["kind"] == "check" else None)
                if exp and not v["warned"] and now - v["epoch"] > exp:
                    v["warned"] = True
                    attention("stuck", f"{v['kind']} '{v['label']}' is slower than expected ({now - v['epoch']:.0f} s > {exp:.0f} s)",
                              "soft warning only - nothing is killed")
        except Exception:
            pass


# ------------------------------------------------------------------ run lifecycle

def init(role: str = "main", argv: list[str] | None = None) -> None:
    """role main: owns control + current.json. role offline: child process, appends events only."""
    if _S["active"]:
        return
    env_dir = os.environ.get("CRD_LIVE_DIR", "")
    if role == "offline" and env_dir and Path(env_dir).is_dir():
        d = Path(env_dir)
        run_id = d.name
    else:
        run_id = time.strftime("%Y%m%d-%H%M%S") + f"-{os.getpid()}"
        d = LIVE_ROOT / run_id
        d.mkdir(parents=True, exist_ok=True)
        os.environ["CRD_LIVE_DIR"] = str(d)
    _S.update(active=True, role=role, dir=d, events=d / "events.jsonl", control=d / "control.json",
              t0=time.monotonic(), epoch0=time.time(), run_id=run_id, last_progress=time.time(), finished=False)
    if role == "main":
        try:
            (LIVE_ROOT / "current.json").write_text(json.dumps({
                "run_id": run_id, "pid": os.getpid(), "started": _iso(), "events": str(d / "events.jsonl"),
                "control": str(d / "control.json"), "timing": str(d / "timing.txt"), "status": "running",
                "how_to": "tail events.jsonl; steer by writing control.json (see scripts/test/live.py docstring)",
            }, indent=2), encoding="utf-8")
        except Exception:
            pass
        asyncio.sleep = _sleep_with_tick   # type: ignore[assignment]
        threading.Thread(target=_monitor, daemon=True).start()
    emit("run_start" if role == "main" else "offline_child_start", run_id=run_id, argv=argv or sys.argv[1:])


def finish(exit_code: int | None = None) -> None:
    if not _S["active"] or _S["finished"]:
        return
    emit("run_end" if _S["role"] == "main" else "offline_child_end", exit_code=exit_code,
         pause_total=round(_S["pause_total"], 1))
    if _S["role"] != "main":
        _S["finished"] = True
        return
    for p in _S["retry"] + _S["skip"]:
        emit("control_unused", pattern=p, result="never matched a check")
    _S["finished"] = True
    asyncio.sleep = _orig_sleep   # type: ignore[assignment]
    try:
        write_timing()
    except Exception as exc:
        print(f"[harness] could not write timing.txt: {exc}", flush=True)
    try:
        cur = LIVE_ROOT / "current.json"
        data = json.loads(cur.read_text(encoding="utf-8"))
        data.update(status="finished", ended=_iso(), exit_code=exit_code)
        cur.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception:
        pass


def _union_seconds(intervals: list[tuple[float, float]]) -> float:
    total, cur_s, cur_e = 0.0, None, None
    for s, e in sorted(intervals):
        if cur_e is None or s > cur_e:
            if cur_e is not None:
                total += cur_e - cur_s
            cur_s, cur_e = s, e
        else:
            cur_e = max(cur_e, e)
    if cur_e is not None:
        total += cur_e - cur_s
    return total


def write_timing() -> Path:
    evs = []
    for line in Path(_S["events"]).read_text(encoding="utf-8").splitlines():
        try:
            evs.append(json.loads(line))
        except ValueError:
            pass
    start = next((e for e in evs if e["type"] == "run_start"), None)
    end = next((e for e in reversed(evs) if e["type"] == "run_end"), None)
    total = (end["epoch"] - start["epoch"]) if start and end else 0.0
    cases = [e for e in evs if e["type"] == "case_end"]
    checks = [e for e in evs if e["type"] == "check_end"]
    steps = [e for e in evs if e["type"] == "step" and e.get("kind") not in ("case", "check")]
    waits = [(e["start_epoch"], e["start_epoch"] + e["dur"]) for e in steps if e.get("kind") == "wait"]
    paused = sum(e.get("dur", 0) for e in evs if e["type"] == "pause_end")
    attn = [e for e in evs if e["type"] == "attention"]
    L = [f"TIMING SUMMARY - run {_S['run_id']}", "=" * 72,
         f"Total wall time: {total:.1f} s ({total / 60:.1f} min)",
         f"Time inside wait steps (merged, no double counting): {_union_seconds(waits):.1f} s"
         f" ({(100 * _union_seconds(waits) / total) if total else 0:.0f}% of the run)",
         f"Time paused via control.json: {paused:.1f} s",
         f"Attention events: {len(attn)} ({sum(1 for a in attn if a.get('level') == 'fail')} fail, "
         f"{sum(1 for a in attn if a.get('level') == 'stuck')} stuck, {sum(1 for a in attn if a.get('level') == 'needs_input')} needs_input)",
         "", "PER CASE (setup + checks + teardown)"]
    for c in cases:
        L.append(f"  {c.get('dur', 0):8.1f} s  {c.get('status', '?'):12s} {c.get('name')}")
    L += ["", "PER CHECK"]
    for c in checks:
        L.append(f"  {c.get('dur', 0):8.1f} s  {'OK  ' if c.get('ok') else 'FAIL'} {c.get('case')} :: {c.get('name')}"
                 + ("  [skipped]" if c.get("skipped") else ""))
    L += ["", "TOP 15 SLOWEST STEPS (helper actions; nested steps overlap their parents)"]
    for e in sorted(steps, key=lambda x: -x.get("dur", 0))[:15]:
        L.append(f"  {e.get('dur', 0):8.1f} s  [{e.get('kind')}] {e.get('label')}" + (f"  ERROR {e['error']}" if e.get("error") else ""))
    kinds: dict[str, float] = {}
    for e in steps:
        if e.get("depth", 0) == 0:
            kinds[e.get("kind", "step")] = kinds.get(e.get("kind", "step"), 0) + e.get("dur", 0)
    L += ["", "TOP-LEVEL STEP TIME BY KIND (steps not nested inside another step)"]
    for k, v in sorted(kinds.items(), key=lambda x: -x[1]):
        L.append(f"  {v:8.1f} s  {k}")
    ms = [e for e in evs if e["type"] in ("gen_queued", "gen_started", "gen_finished", "pod_ready", "pod_launch", "piece_saved")]
    if ms:
        L += ["", "GENERATION / POD MILESTONES (seconds since run start)"]
        for e in ms[:60]:
            L.append(f"  {e['epoch'] - (start['epoch'] if start else e['epoch']):8.1f} s  {e['type']}")
    if _S.get("notes"):
        L += ["", "SPEED REVIEW NOTES FROM THE CASES (render timing, canvas, fps, joins)"]
        L += [f"  {n}" for n in _S["notes"]]
    out = Path(_S["dir"]) / "timing.txt"
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"[harness] Timing summary written: {out}", flush=True)
    return out


# ------------------------------------------------------------------ reload (harness code edits without a restart)

def reload_modules(case_mod) -> str:
    """importlib.reload every helper module under scripts/test (not harness/live/run) twice (so
    'from x import y' bindings refresh), then re-execute the case module in place."""
    skip = {"harness", "live", "run", "__main__"}
    mods = []
    for n, m in list(sys.modules.items()):
        f = getattr(m, "__file__", None)
        if not f or n in skip or n.split(".")[-1] in skip:
            continue
        try:
            fp = Path(f).resolve()
        except Exception:
            continue
        if TEST_DIR in fp.parents and "results" not in fp.parts and "cases" not in fp.parts:
            mods.append(m)
    errs = []
    for _ in range(2):
        for m in mods:
            try:
                importlib.reload(m)
            except Exception as exc:
                errs.append(f"{m.__name__}: {exc}")
    try:
        case_mod.__spec__.loader.exec_module(case_mod)
    except Exception as exc:
        errs.append(f"case {getattr(case_mod, 'name', '?')}: {exc}")
    msg = f"reloaded {len(mods)} helper module(s) + the case module" + (f"; ERRORS: {errs[-3:]}" if errs else "")
    emit("reload_done", result=msg, errors=errs[-5:])
    if errs:
        attention("needs_input", "reload hit an error - the old code may still be in use", "; ".join(errs[-3:]))
    return msg

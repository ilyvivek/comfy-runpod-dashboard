"""Offline: one Antigravity picture (_run_job_thread) finishes, is cancelled, or times out cleanly. No network."""
import logging, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend import nano_banana_antigravity as nb

fails = []
logs = []


class Keep(logging.Handler):
    def emit(self, record):
        logs.append(record.getMessage())


nb.logger.addHandler(Keep())   # the stand-in has no _jobs, so the WebView2 fallback is never started


def check(name, ok, info=""):
    print(("PASS " if ok else "FAIL ") + name, "" if ok else info)
    if not ok:
        fails.append(name)


class Clock:
    """Time only moves when the code sleeps."""
    def __init__(self):
        self.t = 1000.0

    def monotonic(self):
        return self.t

    def time(self):
        return self.t

    def sleep(self, s):
        self.t += s


def run(kind):
    logs.clear()
    tmp = Path(tempfile.mkdtemp(prefix="crd_nano_"))
    stage, target = tmp / "stage.png", tmp / "out" / "target.png"
    agent = nb.NanoBananaAntigravitySubagent.__new__(nb.NanoBananaAntigravitySubagent)
    import threading
    agent._stop_event, agent._lock = threading.Event(), threading.RLock()
    agent._emit_status = lambda *a, **k: None
    agent._is_complete_image = lambda p: Path(p).exists() and Path(p).stat().st_size > 1000
    done, failed = [], []
    real = {k: getattr(nb, k) for k in ("time", "_call_service", "_find_newest_brain_image", "_read_transcript_progress",
                                        "_load_bridge_config", "acquire_agy_mute", "_archive_conversation")}
    brain = tmp / "brain.png"

    def service(name, payload=None, timeout=0):
        if name == "CreateConversation":
            return True, {"conversation": {"id": "c1"}}, ""
        if name == "GetConversation":
            if kind == "idle":
                brain.write_bytes(b"x" * 500)          # not yet a complete picture while the AI is idle
            if kind == "cancel":
                agent._stop_event.set()
            state = "RUN_STATE_IDLE" if kind == "idle" else "RUN_STATE_RUNNING"
            return True, {"conversation": {"state": {"runState": state}}}, ""
        return True, {"conversations": []}, ""

    nb.time = Clock()
    nb._call_service = service
    nb._find_newest_brain_image = lambda cid: brain if brain.exists() else None
    nb._read_transcript_progress = lambda *a: {"refusal_reason": "", "stage": "", "message": ""}
    nb._load_bridge_config = lambda: {"project_id": ""}
    nb.acquire_agy_mute = lambda *a, **k: None
    nb._archive_conversation = lambda *a, **k: None
    if kind == "done":
        brain.write_bytes(b"x" * 40000)
    try:
        agent._run_job_thread("j1", "p", "u", "", "", "m", "", "", None, "", "", 0, "", "", tmp / "out",
                              stage, target, done.append, failed.append, None)
    except BaseException as exc:
        failed.append({"error": f"{type(exc).__name__}: {exc}"})
    finally:
        for k, v in real.items():
            setattr(nb, k, v)
    return stage, done, str(failed) + " ".join(logs)


stage, done, failed = run("done")
check("a finished picture is taken", stage.exists() or bool(done), failed)
check("no unknown-name crash on success", "is not defined" not in failed, failed)
_, _, failed = run("idle")
check("an idle AI without a picture reports that, not a crash", "is not defined" not in failed and failed != "[]", failed)
_, _, failed = run("cancel")
check("cancel is reported as cancelled", "cancelled" in failed, failed)
_, _, failed = run("timeout")
check("15 minutes without an answer is a time-out", "timed out" in failed, failed)
print("FAILS:", fails)
sys.exit(bool(fails))

"""Offline: what happens to the pod a race swap replaces, and when a boot failure is recorded.

Fake RunPod API, temp data folder, no network, no pod, never touches dist/.
Run: venv/Scripts/python.exe scripts/test/offline_race_swap.py
"""
from __future__ import annotations

import asyncio
import logging
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
TMP = Path(tempfile.mkdtemp(prefix="crd_swap_"))
from backend import data_paths                                   # noqa: E402
data_paths.data_dir = lambda: TMP                                # before anything reads a data file

from backend import generation_facts, gpu_cooldowns, gpu_preferences, gpu_stats, loop_lag, session_ctx, sessions_api  # noqa: E402
from backend import runpod_manager as rpm                        # noqa: E402
import backend.main                                              # noqa: E402,F401  (loaded now: it takes seconds, and case 1 has a 1.5 s limit)
from backend.runpod_manager import PodState, pod_managers        # noqa: E402

logging.getLogger().setLevel(logging.CRITICAL)
for _n in list(logging.root.manager.loggerDict):
    logging.getLogger(_n).setLevel(logging.CRITICAL)
FAILS: list[str] = []
CHECKS = 0
LIMIT = 1.5                      # stands in for the user's boot limit
READY_AT: dict[str, float] = {}  # pod id -> monotonic time its ComfyUI answers
DELETED: list[str] = []
STOPPED: list[str] = []
DELETE_CODE = 204
FAILURES: list[str] = []


def check(ok: bool, what: str) -> None:
    global CHECKS
    CHECKS += 1
    if not ok:
        FAILS.append(what)
        print("FAIL:", what)


class Resp:
    def __init__(self, code=200, text="", body=None):
        self.status_code, self.text, self._b = code, text, body or {}

    def json(self):
        return self._b


class Client:
    def __init__(self, *a, **k): pass
    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False

    async def get(self, url, **k):
        pid = next((p for p in READY_AT if p in url), "")
        up = bool(pid) and pid not in DELETED and time.monotonic() >= READY_AT[pid]
        if "bootstraplog" in url or "/log" in url:
            return Resp(200, "custom nodes installed at /ComfyUI")
        if "object_info" in url or "system_stats" in url:
            return Resp(200 if up else 502)
        return Resp(404)

    async def post(self, url, **k):
        if url.endswith("/action"):
            STOPPED.append(url.split("/")[-2])
        return Resp(200)

    async def delete(self, url, **k):
        DELETED.append(url.rsplit("/", 1)[-1])
        return Resp(DELETE_CODE)


_real_sleep = asyncio.sleep


async def quick_sleep(delay, result=None):
    await _real_sleep(min(float(delay), 0.02))
    return result


rpm.httpx.AsyncClient = Client
rpm.asyncio.sleep = quick_sleep
gpu_preferences.boot_failure_threshold_s = lambda *a, **k: LIMIT
gpu_preferences.boot_failure_threshold_video_s = lambda *a, **k: LIMIT
gpu_stats.record_boot_failure = lambda g, c, *a, **k: FAILURES.append(f"{g}|{c}")
gpu_cooldowns.record_outcome = lambda g, c, ok=True, **k: None if ok else FAILURES.append(f"cool {g}|{c}")


def url(pid): return f"https://{pid}-8188.proxy.runpod.net"


def launch(sid: str, old: str, new: str, *, old_ready: float, new_ready: float, park: bool):
    """A session whose race winner `old` still boots while the runner-up `new` boots in the background."""
    DELETED.clear(); STOPPED.clear(); FAILURES.clear(); READY_AT.clear()
    now = time.monotonic()
    READY_AT.update({old: now + old_ready, new: now + new_ready})
    with session_ctx.use(sid):
        m = pod_managers.get(sid)
    m.park_enabled, m.park_race_losers, m.race_swap_enabled = park, True, True
    m.state = PodState(pod_id=old, status="starting", gpu_id="GPU-OLD", gpu_label="Old card", cloud_type="COMMUNITY",
                       cost_per_hr=0.3, proxy_base_url=url(old), created_at=time.time(), running_since=time.time())
    m._all_pod_ids = {old}
    m._runner_up_tasks[new] = m._task(m._runner_up_boot_and_park(
        ({"id": "GPU-NEW", "label": "New card"}, "SECURE", new, 0.4, url(new)),
        disk_gb=50, models_list=["a.safetensors"], template_id="t", purpose="image"))
    return m


async def until(cond, limit=4.0):
    end = time.monotonic() + limit
    while time.monotonic() < end and not cond():
        await _real_sleep(0.01)
    return cond()


def parked(m): return [e["pod_id"] for e in m._parked_pods]


async def swap_case(park: bool, old_ready: float, n: int):
    old, new = f"old{n}", f"new{n}"
    m = launch(f"s{n}", old, new, old_ready=old_ready, new_ready=0.15, park=park)
    health = m._task(m.wait_until_comfy_ready(timeout=5.0, interval=0.02))
    check(await until(lambda: m.state.pod_id == new), f"case {n}: the runner-up that is ready first takes over")
    check(0 < m.state.ready_at <= time.time() and m.state.to_dict()["ready_at"] == m.state.ready_at, f"case {n}: the real ready time is reported")
    await asyncio.wait_for(health, 4)
    await until(lambda: not m._runner_up_tasks)
    await _real_sleep(0.1)
    return m, old, new


async def main():
    # 1. parking on, replaced pod gets ready later: it parks, is never deleted, no failure
    m, old, new = await swap_case(True, 0.8, 1)
    check(DELETED == [], f"parking on: nothing is deleted (deleted {DELETED})")
    check(parked(m) == [old] and STOPPED == [old], f"parking on: the replaced pod parks (parked {parked(m)}, stopped {STOPPED})")
    check(FAILURES == [], f"parking on: no boot failure (found {FAILURES})")
    check(m.state.pod_id == new and old not in m._all_pod_ids, "parking on: the new pod stays the session's pod")
    m._parked_pods = []

    # 2. parking on, replaced pod never gets ready: the existing limit still deletes and counts it
    m, old, new = await swap_case(True, 99, 2)
    check(DELETED == [old] and parked(m) == [], f"never ready: deleted once (deleted {DELETED})")
    check(FAILURES == ["GPU-OLD|COMMUNITY", "cool GPU-OLD|COMMUNITY"], f"never ready: one real boot failure is recorded (found {FAILURES})")

    # 3. parking switched off while the race runs: deleted once, no failure
    m, old, new = await swap_case(False, 99, 3)
    check(DELETED == [old] and FAILURES == [], f"parking off: deleted once, no failure (deleted {DELETED}, failures {FAILURES})")

    # 4. background pod ended on purpose: its watcher stops, records nothing, does not delete again
    m = launch("s4", "old4", "new4", old_ready=99, new_ready=99, park=True)
    await _real_sleep(0.1)
    t = m._runner_up_tasks["new4"]
    await m._delete_one_pod("new4")
    await asyncio.wait_for(t, 1.0)
    check(FAILURES == [] and DELETED == ["new4"], f"ended on purpose: no failure, one delete (failures {FAILURES}, deleted {DELETED})")

    # 5. a refused delete does not silence the watcher: it still deletes at its limit
    global DELETE_CODE
    m = launch("s5", "old5", "new5", old_ready=99, new_ready=99, park=True)
    await _real_sleep(0.05)
    DELETE_CODE = 500
    check(await m._delete_one_pod("new5") is False, "refused delete is reported")
    DELETE_CODE = 204
    await asyncio.wait_for(m._runner_up_tasks["new5"], 4)
    check(DELETED[-1] == "new5" and len(DELETED) == 3, f"after a refused delete the watcher deletes the pod (deleted {DELETED})")

    # 6. a display error during the swap harms neither pod
    async def boom(event):
        if event["type"] != "parked_pods_updated":
            raise RuntimeError("page gone")
    m = launch("s6", "old6", "new6", old_ready=0.5, new_ready=0.1, park=True)
    m._broadcast_event = boom
    await until(lambda: m.state.pod_id == "new6" and not m._runner_up_tasks)
    check(DELETED == [] and "old6" in parked(m) and m.state.pod_id == "new6", f"display error: both pods kept (deleted {DELETED}, parked {parked(m)})")

    # 7. a replaced pod that nobody looks after is still deleted
    m = launch("s7", "old7", "new7", old_ready=99, new_ready=99, park=True)
    health = m._task(m.wait_until_comfy_ready(timeout=5.0, interval=0.02))
    await _real_sleep(0.1)
    m.state = PodState(pod_id="other7", status="starting", proxy_base_url=url("other7"))
    await asyncio.wait_for(health, 3)
    await _real_sleep(0.05)
    check("old7" in DELETED, "an unowned replaced pod is deleted")
    for mgr in list(pod_managers._managers.values()) if hasattr(pod_managers, "_managers") else []:
        for task in list(mgr._runner_up_tasks.values()):
            task.cancel()

    # session names
    f = sessions_api._free_title
    check(f("Red Door", {"Blue Door"}) == "Red Door" and f("Red Door", {"red door"}) == "Red Door (2)"
          and f("Red Door", {"Red Door", "Red Door (2)"}) == "Red Door (3)", "a taken name gets the next number")
    check(len(f("x" * 120, {"x" * 120})) <= 120, "a numbered name stays within 120 characters")

    # picture details: a file that is busy for a moment is still saved; one that stays busy raises
    real, tries = generation_facts.os.replace, []

    def busy(a, b, fail=2):
        tries.append(1)
        if len(tries) <= fail:
            raise PermissionError("busy")
        return real(a, b)
    generation_facts.os.replace = busy
    check(generation_facts.record(TMP / "2027-01-01" / "x.png", {"seed": 1}) and len(tries) == 3, "a busy details file is retried")
    generation_facts.os.replace = lambda a, b: busy(a, b, 99)
    check(generation_facts.record(TMP / "2027-01-01" / "y.png", {"seed": 1}) is False, "a file that stays busy is reported as not saved")
    generation_facts.os.replace = real

    # server pauses
    lines: list[str] = []
    loop_lag.logger.warning = lambda msg, *a: lines.append(msg % a)
    loop_lag.start()
    await _real_sleep(0.4)
    t0 = time.monotonic()
    time.sleep(1.3)
    await _real_sleep(0.4)
    check(len(lines) == 1 and "offline_race_swap.py" in lines[0], f"a server pause is logged with its place ({lines})")
    check(loop_lag.worst_since(t0) > 0.7 and loop_lag.worst_since(time.monotonic()) < 0.5, "the longest pause is measured")


asyncio.run(main())
print(f"{CHECKS - len(FAILS)}/{CHECKS} checks passed")
sys.exit(1 if FAILS else 0)

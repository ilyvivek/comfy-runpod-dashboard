"""Offline: Stop during a launch (parked-pod wake, one-GPU create, race, runner-ups) ends it, only for that session.

Fake RunPod API, temp data folder, no network, no pod, never touches dist/.
Run: venv/Scripts/python.exe scripts/test/offline_parallel_stop.py
"""
from __future__ import annotations

import asyncio
import logging
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

TMP = Path(tempfile.mkdtemp(prefix="crd_stop_"))
from backend import data_paths                                   # noqa: E402
data_paths.data_dir = lambda: TMP                                # before anything reads a data file

from backend import session_ctx                                  # noqa: E402
from backend import gpu_preferences, pod_logs_archive            # noqa: E402
from backend import runpod_manager as rpm                        # noqa: E402
from backend.runpod_manager import pod_managers, PodState        # noqa: E402
from backend.spend_limit import SpendGate                        # noqa: E402

logging.disable(logging.CRITICAL)
FAILS: list[str] = []
CHECKS = 0
STOPPED = "GPU race stopped by"


def check(ok: bool, what: str) -> None:
    global CHECKS
    CHECKS += 1
    if not ok:
        FAILS.append(what)
        print("FAIL:", what)


_real_sleep = asyncio.sleep


async def _fast_sleep(delay, result=None):
    return await _real_sleep(0.001 if delay else 0, result)


asyncio.sleep = _fast_sleep


class Resp:
    def __init__(self, code=200, body=None):
        self.status_code, self._body, self.text = code, body or {}, ""

    def json(self):
        return self._body


class Api:
    def reset(self):
        self.made: dict[str, str] = {}     # pod id -> gpu id
        self.posted: list[str] = []
        self.deleted: list[str] = []
        self.actions: list[tuple[str, str]] = []
        self.gates: dict[str, asyncio.Event] = {}   # gpu id, or "start" / "get"
        self.entered: set[str] = set()
        self.reject: set[str] = set()
        self.bad_delete: set[str] = set()
        self.bad_stop = False
        self.names: list[str] = []

    def hold(self, key):
        self.gates[key] = asyncio.Event()

    def let(self, key):
        self.gates.pop(key).set()

    async def wait(self, key):
        self.entered.add(key)
        if key in self.gates:
            await self.gates[key].wait()

    async def graphql(self, query, variables=None):
        return {"myself": {"spendLimit": 80, "currentSpendPerHr": 0.0}}

    def client(self, *a, **k):
        api = self

        class C:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *x):
                return False

            async def post(self, url, json=None, headers=None):
                if url.endswith("/templates"):
                    api.names.append(json["name"])
                    return Resp(201, {"id": f"tpl{len(api.names)}"})
                if url.endswith("/action"):
                    pid, action = url.split("/")[-2], json["action"]
                    api.actions.append((pid, action))
                    if action == "start":
                        await api.wait("start")
                    return Resp(500 if (action == "stop" and api.bad_stop) else 200)
                gpu = json["gpu"]["id"]
                api.posted.append(gpu)
                await api.wait(gpu)
                if gpu in api.reject:
                    return Resp(500)
                pid = f"pod-{gpu}-{len(api.made) + 1}"
                api.made[pid] = gpu
                return Resp(201, {"id": pid, "cost": 1.0})

            async def get(self, url, headers=None, params=None):
                if "system_stats" in url:
                    return Resp(503)              # a runner-up keeps booting
                if url.endswith("/pods/p1"):
                    await api.wait("get")
                return Resp(200, {"status": "RUNNING", "gpu": {"count": 1}, "cost": 0.5})

            async def delete(self, url, headers=None):
                if "/templates/" in url:
                    return Resp(204)          # a failed launch deletes its own template
                pid = url.split("/")[-1]
                if pid in api.bad_delete:
                    return Resp(500)
                api.deleted.append(pid)
                return Resp(204)

        return C()


API = Api()
API.reset()
rpm.httpx.AsyncClient = API.client
rpm.RUNPOD_API_KEY = "fake"
gpu_preferences.max_price_hr = lambda *a, **k: 0.0
pod_logs_archive.start = lambda pid: None
N = 0


def prep(mgr):
    async def floor(**k):
        return 0.0

    async def ready(**k):
        return True

    async def text(*a, **k):
        return "x"

    mgr._compute_vram_floor = floor
    mgr.wait_until_comfy_ready = ready
    mgr.generate_bootstrap_script = text
    mgr._create_ephemeral_template = text
    mgr._start_session_tasks = lambda cb: (setattr(mgr, "_creating", False), mgr.state)[1]
    mgr._graphql = API.graphql
    return mgr


def new():
    global N
    N += 1
    return prep(pod_managers.get(f"s{N}"))


def cards(*ids):
    return [{"id": g, "label": g.upper(), "vram_gb": 48, "cost_per_hr": 1.0, "community_price": None, "secure_price": 1.0,
             "clouds": ["SECURE"]} for g in ids]


def launch(mgr, cands):
    first = cands[0]
    return asyncio.ensure_future(mgr.create_pod(
        gpu_id=first["id"], gpu_label=first["label"], cost_per_hr=1.0, models=[], custom_nodes=[],
        gpu_candidates=cands, fallback_strategy="cheapest_fit"))


async def outcome(task):
    try:
        return await asyncio.wait_for(task, 20), None
    except Exception as exc:
        return None, exc


async def until(cond, what):
    for _ in range(2000):
        if cond():
            return
        await _real_sleep(0.002)
    check(False, f"timed out waiting for: {what}")


def stop(mgr):
    return mgr.terminate_pod(reason="dashboard request")


def reset(park=False, parked=()):
    for m in pod_managers.all():
        for t in m._runner_up_tasks.values():
            t.cancel()
        m._runner_up_tasks.clear()
        m.state, m._creating = PodState(), False
        m._all_pod_ids.clear()
    sh = pod_managers.shared
    sh.background_rates.clear()
    sh.claimed.clear()
    sh._parked_pods = [{"pod_id": p, "gpu_id": "g0", "gpu_label": "G0", "vram_gb": 48, "disk_gb": 500, "models": [],
                        "parked_at": time.time(), "cloud_type": "SECURE", "cost_per_hr": 1.0, "purpose": "image"} for p in parked]
    sh.park_enabled = park
    sh.park_race_losers = True
    sh.spend = SpendGate()
    rpm._SESSION_POD_IDS.clear()
    API.reset()


def parked_ids():
    return [e["pod_id"] for e in pod_managers.shared._parked_pods]


def held():
    return pod_managers.shared.spend.in_flight()


def cancelled(exc):
    return isinstance(exc, RuntimeError) and str(exc).startswith(STOPPED)


async def run() -> None:
    # ---- Stop while a parked pod is waking: back to parked, or deleted when it will not stop
    for where, bad_stop, bad_delete in (("start", False, False), ("get", False, False), ("start", True, False), ("get", True, True)):
        reset(park=True, parked=["p1"])
        a = new()
        API.hold(where)
        API.bad_stop, API.bad_delete = bad_stop, ({"p1"} if bad_delete else set())
        task = launch(a, cards("g0"))
        await until(lambda: where in API.entered, f"wake reaches {where}")
        await stop(a)
        stamp = a._manual_terminate_ts
        API.let(where)
        _, exc = await outcome(task)
        tag = f"wake/{where}/stop-fails={bad_stop}"
        check(cancelled(exc), f"{tag}: ends as cancelled: {exc!r}")
        check(a.state.pod_id is None and not a._all_pod_ids and not a._creating, f"{tag}: not adopted")
        check(a._manual_terminate_ts == stamp > 0 and not API.posted and not held(), f"{tag}: stamp kept, no new pod, nothing reserved")
        check(("p1", "stop") in API.actions, f"{tag}: stop sent")
        if bad_delete:
            check(parked_ids() == ["p1"], f"{tag}: kept in the pool: {parked_ids()}")
        elif bad_stop:
            check("p1" in API.deleted and parked_ids() == [], f"{tag}: deleted instead: {API.deleted} {parked_ids()}")
        else:
            check(not API.deleted and parked_ids() == ["p1"], f"{tag}: parked again: {API.deleted} {parked_ids()}")
    reset(park=True, parked=["p1"])
    a = new()
    API.hold("get")
    API.bad_stop, API.bad_delete = True, {"p1"}
    task = launch(a, cards("g0"))
    await until(lambda: "get" in API.entered, "wake polls")
    await stop(a)
    API.let("get")
    await outcome(task)
    check(parked_ids() == ["p1"] and pod_managers.shared.background_rates.get("p1") == 1.0, "failed delete: still known and counted")

    # ---- a wake started after a Stop is adopted normally
    reset(park=True, parked=["p1"])
    st, exc = await outcome(launch(a, cards("g0")))
    check(exc is None and a.state.pod_id == "p1" and a._manual_terminate_ts == 0.0 and parked_ids() == [], f"Stop then new wake: {exc!r} {a.state}")
    check("p1" not in pod_managers.shared.background_rates, "adopted pod counted once")

    # ---- Stop during a one-GPU create
    for bad in (False, True):
        reset()
        a = new()
        API.hold("g0")
        if bad:
            API.bad_delete = {"pod-g0-1"}
        task = launch(a, cards("g0"))
        await until(lambda: "g0" in API.entered, "create sent")
        await stop(a)
        API.let("g0")
        _, exc = await outcome(task)
        check(cancelled(exc) and a.state.pod_id is None and not a._creating and not held(), f"one-GPU: cancelled, released: {exc!r} {a.state}")
        check(a._last_terminate_ts > 0, "one-GPU: recorded as a deliberate stop")
        if bad:
            check("pod-g0-1" in a._all_pod_ids and "pod-g0-1" in rpm._SESSION_POD_IDS
                  and pod_managers.shared.background_rates.get("pod-g0-1") == 1.0, "one-GPU failed delete: tracked and counted")
        else:
            check(API.deleted == ["pod-g0-1"] and not a._all_pod_ids and not pod_managers.shared.background_rates,
                  f"one-GPU: new pod deleted: {API.deleted}")
    reset()
    a = new()
    API.hold("g0")
    API.reject = {"g0"}
    task = launch(a, cards("g0"))
    await until(lambda: "g0" in API.entered, "create sent")
    await stop(a)
    API.let("g0")
    _, exc = await outcome(task)
    check(cancelled(exc) and a.state.status == "offline", f"one-GPU rejected after Stop: still cancelled: {exc!r}")

    # ---- without a Stop a one-GPU create is adopted; another session's Stop changes nothing
    reset()
    a, b = new(), new()
    API.hold("g0")
    task = launch(a, cards("g0"))
    await until(lambda: "g0" in API.entered, "create sent")
    await stop(b)
    API.let("g0")
    _, exc = await outcome(task)
    check(exc is None and a.state.pod_id == "pod-g0-1" and not API.deleted, f"B's Stop leaves A alone: {exc!r}")

    # ---- Stop cancels runner-ups (its own only); Park does not
    reset(park=True)
    a, b = new(), new()
    for m, c in ((a, cards("g0", "g1")), (b, cards("g2", "g3"))):
        _, exc = await outcome(launch(m, c))
        check(exc is None and len(m._runner_up_tasks) == 1, f"race left a runner-up: {exc!r} {m._runner_up_tasks}")
    await _real_sleep(0.02)
    ru_a, ta = next(iter(a._runner_up_tasks.items()))
    ru_b, tb = next(iter(b._runner_up_tasks.items()))
    await a.stop_pod_to_pool(reason="park button")
    check(not ta.done() and ru_a not in API.deleted, "Park leaves the runner-up booting")
    await stop(a)
    await until(ta.done, "runner-up ends")
    check(ta.cancelled() and ru_a in API.deleted and ru_a not in rpm._SESSION_POD_IDS, f"Stop cancels and deletes it: {API.deleted}")
    check(not tb.done() and ru_b not in API.deleted and b.state.pod_id and b.state.pod_id not in API.deleted, "session B untouched")
    API.bad_delete = {ru_b}
    await stop(b)
    await until(tb.done, "B runner-up ends")
    await _real_sleep(0.05)
    check(ru_b in rpm._SESSION_POD_IDS and ru_b in pod_managers.shared.background_rates, "runner-up failed delete: still known and counted")

    # ---- Stop in a race, relaunch at once: the old race's late pod is deleted, the new launch is unaffected
    for late_ok in (True, False):
        reset()
        a = new()
        API.hold("g1")
        old = launch(a, cards("g0", "g1"))
        await until(lambda: a._all_pod_ids and "g1" in API.entered, "one accepted, one pending")
        await stop(a)
        API.hold("g2")
        fresh = launch(a, cards("g2", "g3"))
        await until(lambda: "g2" in API.entered, "new race sent")
        if not late_ok:
            API.reject = {"g1"}
        API.let("g1")
        _, exc_old = await outcome(old)
        check(cancelled(exc_old), f"old launch cancelled: {exc_old!r}")
        check(a._creating and a.state.status == "creating", f"new launch's state untouched: {a._creating} {a.state.status}")
        API.let("g2")
        _, exc = await outcome(fresh)
        check(exc is None and API.made.get(a.state.pod_id) in ("g2", "g3"), f"new launch adopted its own pod: {exc!r} {a.state.pod_id}")
        old_pods = [p for p, g in API.made.items() if g in ("g0", "g1")]
        check(set(old_pods) <= set(API.deleted) and a.state.pod_id not in API.deleted and not held(),
              f"old pods deleted only: made={list(API.made)} deleted={API.deleted}")

    # ---- a Stop with no relaunch still ends a race the same way
    reset()
    a = new()
    API.hold("g1")
    task = launch(a, cards("g0", "g1"))
    await until(lambda: a._all_pod_ids and "g1" in API.entered, "one accepted, one pending")
    await stop(a)
    API.let("g1")
    _, exc = await outcome(task)
    check(cancelled(exc) and not a._creating and a.state.status == "offline" and set(API.made) <= set(API.deleted), f"plain Stop in a race: {exc!r}")

    # ---- two template names in the same second differ
    reset()
    real_time = rpm.time.time
    rpm.time.time = lambda: 1000.0
    try:
        for s in ("s_n1", "s_n2"):
            await pod_managers.get(s)._create_ephemeral_template("x", 30)
    finally:
        rpm.time.time = real_time
    check(len(API.names) == 2 and len(set(API.names)) == 2 and all(n.startswith("Comfy Ephemeral 1000 ") for n in API.names), f"names: {API.names}")


asyncio.run(run())
print(f"{CHECKS - len(FAILS)}/{CHECKS} checks passed")
sys.exit(1 if FAILS else 0)

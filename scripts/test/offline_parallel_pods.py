"""Offline: one pod manager per chat session, one shared parked pool.

Fake RunPod API, temp data folder, no network, no pod, never touches dist/.
Run: venv/Scripts/python.exe scripts/test/offline_parallel_pods.py
"""
from __future__ import annotations

import asyncio
import inspect
import logging
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

TMP = Path(tempfile.mkdtemp(prefix="crd_pods_"))
from backend import data_paths                                   # noqa: E402
data_paths.data_dir = lambda: TMP                                # before anything reads a data file

from backend import session_ctx                                  # noqa: E402
from backend import runpod_manager as rpm                        # noqa: E402
from backend import pod_logs_archive                             # noqa: E402
from backend.runpod_manager import pod_managers, runpod_manager, PodState  # noqa: E402

logging.getLogger().setLevel(logging.CRITICAL)
logging.getLogger("PodManager").setLevel(logging.CRITICAL)
FAILS: list[str] = []
CHECKS = 0
EVENTS: list[dict] = []
A, B = "sess-a", "sess-b"


def check(ok: bool, what: str) -> None:
    global CHECKS
    CHECKS += 1
    if not ok:
        FAILS.append(what)
        print("FAIL:", what)


class FakeResp:
    def __init__(self, code=200, body=None):
        self.status_code, self._body, self.text = code, body or {}, ""

    def json(self):
        return self._body


class FakeApi:
    """The RunPod REST calls the pool uses. gate holds a call until the test releases it."""

    def __init__(self):
        self.calls: list[tuple[str, str, str]] = []
        self.deleted: list[str] = []
        self.gates: dict[str, asyncio.Event] = {}
        self.entered: dict[str, asyncio.Event] = {}
        self.delete_code = 204
        self.start_error: Exception | None = None   # raised instead of a reply to "start"
        self.stop_code = 200
        self.bad_deletes: set[str] = set()
        self.account: list[dict] = []          # pods the account listing shows
        self.created: list[str] = []
        self.started: list[str] = []           # pod ids whose delete has been sent

    def hold(self, what: str):
        self.gates[what], self.entered[what] = asyncio.Event(), asyncio.Event()

    async def _pass(self, what: str):
        if what in self.gates:
            self.entered[what].set()
            await self.gates[what].wait()

    def client(self, *a, **k):
        api = self

        class C:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *x):
                return False

            async def post(self, url, json=None, headers=None):
                if url.endswith("/templates"):
                    return FakeResp(201, {"id": "tpl"})
                if url.endswith("/pods"):
                    await api._pass("create")
                    pid = f"new{len(api.created)}"
                    api.created.append(pid)
                    return FakeResp(201, {"id": pid, "cost": 0.5})
                pid = url.split("/pods/")[1].split("/")[0]
                api.calls.append(("post", pid, json["action"]))
                await api._pass(json["action"])
                if json["action"] == "start" and api.start_error:
                    raise api.start_error
                return FakeResp(api.stop_code if json["action"] == "stop" else 200)

            async def get(self, url, headers=None, params=None):
                if url.endswith("/pods"):
                    return FakeResp(200, {"pods": []})
                await api._pass("get")
                return FakeResp(200, {"status": "RUNNING", "gpu": {"count": 1}, "cost": 0.5})

            async def delete(self, url, headers=None):
                if "/pods/" in url:
                    pid = url.rsplit("/", 1)[1]
                    api.started.append(pid)
                    await api._pass("delete")
                    code = 500 if pid in api.bad_deletes else api.delete_code
                    if code < 300:
                        api.deleted.append(pid)
                    return FakeResp(code)
                return FakeResp(204)

        return C()


API = FakeApi()
rpm.httpx.AsyncClient = API.client
rpm.RUNPOD_API_KEY = "fake"
_real_sleep = asyncio.sleep


async def _fast_sleep(delay, result=None):
    return await _real_sleep(0.001 if delay else 0, result)


asyncio.sleep = _fast_sleep


async def _no_archive(*a, **k):
    return None


pod_logs_archive.start = lambda pid: None   # (flush_now / stop take a pod id)
pod_logs_archive.flush_now = _no_archive


async def _account_list():
    return {"ok": True, "pods": [p for p in API.account if p["id"] not in API.deleted]}


async def _no_volumes(reason):
    return None


pod_managers.app.list_all_pods = _account_list
pod_managers.app._fast_boot_cleanup = _no_volumes

from backend.providers import registry                           # noqa: E402
from backend.providers.base import ComputeProvider               # noqa: E402


class FakeProv(ComputeProvider):
    def __init__(self):
        self.live: set[str] = set()

    def configured(self):
        return True, ""

    def start(self, owner, item):
        self.live.add(item)
        self.record(owner, item)

    async def terminate(self, handle, reason=""):
        self.live.discard(handle)
        return True

    async def terminate_all(self, reason=""):
        n = len(self.live)
        self.live.clear()
        return n


PROV = FakeProv()
registry.get_provider = lambda key: PROV if key == "modal" else None
pod_logs_archive.stop = _no_archive


def entry(pid: str) -> dict:
    return {"pod_id": pid, "gpu_id": "g", "gpu_label": "G", "vram_gb": 48, "disk_gb": 500,
            "models": [], "parked_at": 1.0, "cost_per_hr": 0.5, "purpose": "image", "hourly_storage_usd": 0.01}


def stub(mgr):
    async def floor(**k):
        return 0.0

    async def ready(**k):
        return True

    mgr._compute_vram_floor = floor
    mgr.wait_until_comfy_ready = ready
    mgr._start_session_tasks = lambda cb: None
    return mgr


def reset(*pids):
    """Fresh registry state between scenarios."""
    for sid in (A, B):
        m = pod_managers.get(sid)
        m.state = PodState()
        m._all_pod_ids.clear()
        m._creating = False
        stub(m)
    pod_managers.shared._parked_pods = [entry(p) for p in pids]
    pod_managers.shared.shutting_down = False
    API.__init__()
    EVENTS.clear()


def resume(sid):
    return asyncio.ensure_future(pod_managers.get(sid)._try_resume_parked_pod(models=[]))


async def fake_event(event):
    EVENTS.append(event)


def pool() -> list[str]:
    return [p["pod_id"] for p in pod_managers.shared._parked_pods]


async def outcome(task):
    try:
        return await task, None
    except BaseException as exc:
        return None, exc


async def run_tests():
    from backend import main
    main.broadcast = fake_event
    ga, gb = pod_managers.get(A), pod_managers.get(B)

    # ---- proxy
    with session_ctx.use(A):
        runpod_manager.state = PodState(pod_id="pa", status="running")
        runpod_manager._creating = True
    with session_ctx.use(B):
        check(runpod_manager.state.pod_id is None and not runpod_manager._creating, "B does not see A's pod")
    check(ga.state.pod_id == "pa" and ga._creating, "proxy set reached A's manager")
    for name in ("state", "create_pod", "terminate_pod", "_creating", "cancel_keep_warm", "touch_activity"):
        try:
            getattr(runpod_manager, name)
            check(False, f"{name} without a session should raise")
        except session_ctx.MissingSession:
            check(True, name)
    for name in sorted(rpm.APP_WIDE):
        check(getattr(runpod_manager, name) is not None or name.startswith("_"), f"app-wide {name} works without a session")
    check(runpod_manager.terminate_all_pods == pod_managers.terminate_everything, "terminate_all_pods means everything")

    # ---- training manager and shared settings
    training = rpm.RunPodManager(training=True)
    training._parked_pods = [entry("train")]
    check(pool() == [] and training._shared is not pod_managers.shared, "training manager has its own pool")
    check(training not in ga._peers(), "training manager is not a session peer")
    old = ga.keep_warm_minutes
    ga.keep_warm_minutes = old + 7
    with session_ctx.use(B):
        check(runpod_manager.keep_warm_minutes == old + 7, "settings are shared")
    check(pod_managers.get("sess-c").keep_warm_minutes == old + 7, "a new manager does not reload settings")
    pod_managers.drop("sess-c")
    try:
        pod_managers.drop(A)
        check(False, "a live manager cannot be dropped")
    except RuntimeError:
        check(True, "drop refused")

    # ---- no one-pod-in-total rule: money is the only limit (offline_parallel_spend.py)
    args = dict(gpu_id="g", gpu_label="G", cost_per_hr=1.0, models=[], custom_nodes=[])
    check(pod_managers.launch_block_reason(B) == "", "B is not blocked while A is live")
    _, exc = await outcome(pod_managers.app.create_pod(**args))
    check(isinstance(exc, RuntimeError), "app manager can never launch")
    check(pod_managers.launch_block_reason(A) == "", "A is not blocked by itself")
    src = inspect.getsource(rpm.RunPodManager.create_pod)
    gap = src[src.index("pod_managers.launch_block_reason"):src.index("self._creating = True", src.index("pod_managers.launch_block_reason"))]
    check("await " not in gap, "no await between the block check and marking as creating")

    # ---- events and boot clocks
    reset()
    original = {"type": "pod_status", "data": {"status": "x"}}
    await ga._broadcast_event(original)
    await gb._broadcast_event({"type": "pod_progress", "data": {}})
    await ga._broadcast_event({"type": "parked_pods_updated", "data": {}})
    check([e["data"].get("session_id") for e in EVENTS] == [A, B, None], f"event session ids {EVENTS}")
    check("session_id" not in original["data"], "caller's event dict is untouched")

    async def who():
        return session_ctx.current()

    with session_ctx.use(A):
        check(await gb._task(who()) == B and session_ctx.current() == A, "a manager's task runs for its own session")
    ga._boot_clock, gb._boot_clock = rpm._BootClock(1.0), rpm._BootClock(2.0)
    ga._boot_clock.attach("pa", 1.0)
    gb._boot_clock.attach("pb", 2.0)
    ga._boot_clock.offset, gb._boot_clock.offset = 11.0, 22.0
    check(rpm.boot_clock_offset("pa") == 11.0 and rpm.boot_clock_offset("pb") == 22.0, "clock by pod id")
    with session_ctx.use(B):
        check(rpm.boot_clock_offset() == 22.0, "clock of the current session")
    check(rpm.boot_clock_offset() is None, "no session, no clock")
    ga.state = PodState(pod_id="pa", status="running")
    gb.state = PodState(pod_id="pb", status="running")
    check(ga.state.to_dict()["step_times"] != gb.state.to_dict()["step_times"] or ga._boot_clock is not gb._boot_clock, "separate clocks")

    # ---- two sessions resume the same parked pod
    reset("p1")
    ra, rb = resume(A), resume(B)
    (sa, ea), (sb, eb) = await outcome(ra), await outcome(rb)
    winners = [s for s in (sa, sb) if s is not None]
    check(len(winners) == 1 and not ea and not eb, f"exactly one wins: {sa} {sb} {ea} {eb}")
    check(sum(m._all_pod_ids == {"p1"} for m in (ga, gb)) == 1 and pool() == [], "only one owns it")
    check(sum(1 for c in API.calls if c[2] == "start") == 1 and not pod_managers.shared.claimed, "started once, claim ended")

    # ---- resume vs terminate-all parked, at several points
    for stage in ("start", "get"):
        reset("p1")
        API.hold(stage)
        task = resume(A)
        await API.entered[stage].wait()
        status = pod_managers.app.get_parked_status()
        check([p.get("waking") for p in status["parked_pods"]] == [True], f"waking pod stays listed ({stage})")
        res = await pod_managers.app.terminate_all_parked_pods("test")
        check(res["terminated"] == [], "claimed pod is left to its holder")
        API.gates[stage].set()
        _, exc = await outcome(task)
        check(isinstance(exc, RuntimeError) and API.deleted == ["p1"], f"resume deletes it and fails ({stage}): {exc!r}")
        check(pool() == [] and not ga._all_pod_ids and not pod_managers.shared.claimed and not ga.is_live(), "nothing left behind")

    # ---- resume vs delete-one
    reset("p1")
    API.hold("get")
    task = resume(A)
    await API.entered["get"].wait()
    res = await pod_managers.app.terminate_one_parked_pod("p1")
    check(not res["ok"] and "woken" in res["error"] and API.deleted == [], f"delete-one refused while waking: {res}")
    API.gates["get"].set()
    st, exc = await outcome(task)
    check(st is not None and ga.state.pod_id == "p1", "resume then succeeds")
    reset("p1")
    API.hold("delete")
    deleting = asyncio.ensure_future(pod_managers.app.terminate_one_parked_pod("p1"))
    await API.entered["delete"].wait()
    st, exc = await outcome(resume(A))
    check(st is None and exc is None and not any(c[2] == "start" for c in API.calls), "a pod being deleted cannot be woken")
    API.gates["delete"].set()
    check((await deleting)["ok"] and pool() == [], "deleted")
    reset("p1")
    API.delete_code = 500
    res = await pod_managers.app.terminate_one_parked_pod("p1")
    check(not res["ok"] and pool() == ["p1"] and not pod_managers.shared.claimed, "failed delete puts it back")

    # ---- cancelled resume
    reset("p1")
    API.hold("get")
    task = resume(A)
    await API.entered["get"].wait()
    task.cancel()
    _, exc = await outcome(task)
    check(isinstance(exc, asyncio.CancelledError) and ("post", "p1", "stop") in API.calls, "cancel stops the pod again")
    check(pool() == ["p1"] and API.deleted == [] and not pod_managers.shared.claimed and not ga.is_live(), "and keeps it parked")

    # ---- watchdog leaves a claimed pod alone
    reset("p1", "p2")
    pod_managers.shared._last_park_activity_ts = 1.0
    pod_managers.shared.claim("p1", A)
    dog = asyncio.ensure_future(pod_managers.app._parked_idle_watchdog(1))
    await _real_sleep(0.1)
    check(API.deleted == [] and pool() == ["p2"], "watchdog waits while a pod is claimed")
    pod_managers.shared.release("p1", put_back=True)
    gb._creating = True
    await _real_sleep(0.1)
    check(API.deleted == [], "watchdog waits while any session is live")
    gb._creating = False
    await _real_sleep(0.2)
    check(sorted(API.deleted) == ["p1", "p2"], f"then deletes as before: {API.deleted}")
    dog.cancel()

    # ---- terminate-all while another session parks, and everything
    reset("p9")
    ga.state = PodState(pod_id="pa", status="running")
    ga._all_pod_ids.add("pa")
    gb._race_cancel_reason = ""
    res = await runpod_manager.terminate_all_pods(reason="terminate-all endpoint")
    check(res["ok"] and sorted(res["terminated"]) == ["p9", "pa"], f"everything: {res}")
    check(gb._race_cancel_reason == "terminate-all" and not pod_managers.shared.shutting_down, "races cancelled, flag cleared")
    check(not ga.is_live() and ga.state.status == "offline", "A was reset")


    await exit_tests(ga, gb)


def running(m, pid):
    m.state = PodState(pod_id=pid, status="running")
    m._all_pod_ids.add(pid)


def pod(pid):
    return {"id": pid, "name": pid, "desired_status": "RUNNING"}


async def wake_timeout_tests():
    """The start was sent but no reply came: the pod may run, so it must be stopped or deleted."""
    parked = lambda: [p["pod_id"] for p in pod_managers.shared._parked_pods]   # noqa: E731
    for what, exc, stop_code, left, deleted in (
        ("timeout, stop works", rpm.httpx.ReadTimeout("slow"), 200, ["p1"], []),
        ("timeout, stop refused while running", rpm.httpx.ReadTimeout("slow"), 500, [], ["p1"]),
        ("never connected", rpm.httpx.ConnectError("down"), 200, ["p1"], []),
    ):
        reset("p1")
        API.start_error, API.stop_code = exc, stop_code
        check(await resume(A) is None, f"{what}: not adopted")
        check(parked() == left and API.deleted == deleted, f"{what}: parked {parked()}, deleted {API.deleted}")
        stops = [c for c in API.calls if c[2] == "stop"]
        check(len(stops) == (0 if isinstance(exc, rpm.httpx.ConnectError) else 1), f"{what}: {len(stops)} stop call(s)")
        check(not pod_managers.shared.claimed, f"{what}: claim ended")
    reset()


async def exit_tests(ga, gb):
    everything = pod_managers.terminate_everything
    flag = lambda: pod_managers.shared.shutting_down

    # ---- two sessions + parked + training + provider item + a stray, one delete failing
    reset("p1")
    PROV.__init__()
    PROV.start("x", "item")
    training = rpm.RunPodManager(training=True)
    running(ga, "pa"); running(gb, "pb"); running(training, "tr")
    API.account = [pod("pa"), pod("stray")]
    API.bad_deletes = {"pb"}
    API.hold("delete")
    task = asyncio.ensure_future(everything("server shutdown", closing=True))
    await _real_sleep(0.1)
    check({"pa", "pb", "tr", "p1", "stray"} <= set(API.started) and not task.done(), f"all deletes sent before any replied: {API.started}")
    check(flag() and training._stopping(), "flag set for sessions and training")
    API.gates["delete"].set()
    res = await task
    check(sorted(res["terminated"]) == ["p1", "pa", "stray", "tr"] and res["failed"] == ["pb"] and not res["ok"], f"one failure reported, rest ended: {res}")
    check(PROV.live == set() and training.state.status == "offline" and not ga.is_live() and not gb.is_live(), "provider, training, sessions ended")
    check(flag(), "close leaves launches blocked")
    for name, coro in (("create", ga.create_pod("g", "G", 1.0, [], [])),
                       ("resume", ga._try_resume_parked_pod(models=[])),
                       ("wake", gb._wake_claimed("p1", None)),
                       ("training create", rpm.RunPodManager(training=True).create_pod("g", "G", 1.0, [], []))):
        _, exc = await outcome(asyncio.ensure_future(coro))
        check(isinstance(exc, RuntimeError) and str(exc) == rpm.STOPPING_MSG, f"{name} refused: {exc!r}")

    # ---- button alone reopens; button finishing around a close does not
    pod_managers.reopen()
    check(not flag() and not training._shutting_down, "reopen clears")
    reset()
    await everything("terminate-all endpoint")
    check(not flag(), "button reopens")
    for first in ("button", "close"):
        reset()
        running(ga, "pa")
        API.hold("delete")
        one = asyncio.ensure_future(everything("terminate-all endpoint" if first == "button" else "app close"))
        await _real_sleep(0.05)
        two = asyncio.ensure_future(everything("app close" if first == "button" else "terminate-all endpoint"))
        await _real_sleep(0.05)
        API.gates["delete"].set()
        await asyncio.gather(one, two)
        check(flag(), f"{first} first: close keeps the flag")

    # ---- a wake request that replies after the flag is waited for, and its pod deleted
    reset("p5")
    API.hold("start")
    wake = resume(A)
    await API.entered["start"].wait()
    stop = asyncio.ensure_future(everything("app close"))
    await _real_sleep(0.1)
    check(not stop.done(), "waits for the in-flight wake")
    API.gates["start"].set()
    res = await stop
    _, exc = await outcome(wake)
    check("p5" in API.deleted and isinstance(exc, RuntimeError) and not ga._inflight_creates, f"woken pod deleted: {API.deleted} {exc!r}")

    # ---- a create that replies after the flag deletes its pod at once
    async def boot(*a, **k):
        return "true"

    for racing in (True, False):
        reset()
        ga.generate_bootstrap_script = boot
        ga.park_enabled = False
        API.hold("create")
        cands = [{"id": "NVIDIA A40", "label": "A40", "vram_gb": 48, "cost_per_hr": 0.4}]
        # a bootstrap override switches the race off: the one-at-a-time ladder
        extra = {} if racing else {"bootstrap_override": "echo"}
        make = asyncio.ensure_future(ga.create_pod("NVIDIA A40", "A40", 0.4, [], [], gpu_candidates=cands, **extra))
        try:
            await asyncio.wait_for(API.entered["create"].wait(), 10)
        except asyncio.TimeoutError:
            check(False, f"create never sent: {await outcome(make)}")
            continue
        stop = asyncio.ensure_future(everything("app close"))
        await _real_sleep(0.1)
        check(not stop.done(), "waits for the in-flight create")
        API.gates["create"].set()
        res = await stop
        _, exc = await outcome(make)
        check((len(API.created) > 1) == racing and API.created and set(API.created) <= set(API.deleted), f"late pod deleted: {API.created} {API.deleted}")
        check(isinstance(exc, RuntimeError) and not ga._all_pod_ids and not ga._inflight_creates, f"create ended: {exc!r}")

    # ---- ending A's provider start leaves B's item
    reset()
    PROV.__init__()
    PROV.start("own-a", "item-a")
    PROV.start("own-b", "item-b")
    ga._provider_deploy_task = asyncio.ensure_future(_real_sleep(30))
    ga._provider_deploy_key, ga._provider_owner = "modal", "own-a"
    await ga.terminate_pod(reason="dashboard request")
    check(PROV.live == {"item-b"} and ga._provider_deploy_task.cancelled(), f"only A's item ended: {PROV.live}")
    ga._provider_deploy_task = None

    # ---- the one serverless endpoint stays up while another session uses it
    from backend.providers import runpod_serverless as rs
    calls = []

    async def set_workers(eid, mx, extra=None):
        calls.append(mx)
        return True

    rs._set_workers = set_workers
    sp = rs.RunPodServerlessProvider()
    sp.record("own-a", "ep"); sp.record("own-b", "ep")
    check(await sp.terminate_owned("own-a") == 0 and calls == [], "B still uses it: not scaled down")
    check(await sp.terminate_owned("own-b") == 1 and calls == [0], f"last one scales down: {calls}")


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(run_tests(), 60))
    asyncio.run(asyncio.wait_for(wake_timeout_tests(), 60))
    print(f"offline_parallel_pods: {CHECKS - len(FAILS)}/{CHECKS} checks passed" + ("" if not FAILS else " - FAILED"))
    sys.exit(1 if FAILS else 0)

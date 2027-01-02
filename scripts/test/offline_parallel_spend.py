"""Offline: RunPod's hourly spending limit is the only limit on how many pods run.

Fake RunPod API, temp data folder, no network, no pod, never touches dist/.
Run: venv/Scripts/python.exe scripts/test/offline_parallel_spend.py
"""
from __future__ import annotations

import asyncio
import logging
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

TMP = Path(tempfile.mkdtemp(prefix="crd_spend_"))
from backend import data_paths                                   # noqa: E402
data_paths.data_dir = lambda: TMP                                # before anything reads a data file

from backend import session_ctx, spend_limit                     # noqa: E402
from backend import gpu_preferences, pod_logs_archive            # noqa: E402
from backend import runpod_manager as rpm                        # noqa: E402
from backend.runpod_manager import pod_managers, PodState        # noqa: E402
from backend.spend_limit import SpendGate, SpendLimitReached     # noqa: E402

logging.disable(logging.CRITICAL)
FAILS: list[str] = []
CHECKS = 0


def check(ok: bool, what: str) -> None:
    global CHECKS
    CHECKS += 1
    if not ok:
        FAILS.append(what)
        print("FAIL:", what)


class Resp:
    def __init__(self, code=200, body=None):
        self.status_code, self._body, self.text = code, body or {}, ""

    def json(self):
        return self._body


class Api:
    def reset(self):
        self.posted: list[str] = []        # gpu ids asked for, in order
        self.reject: set[str] = set()
        self.bad_delete = False
        self.price: dict[str, float] = {}
        self.n = 0
        self.gate: asyncio.Event | None = None
        self.limit, self.spent, self.fail_read = 80, 0.0, False

    async def graphql(self, query, variables=None):
        if self.fail_read:
            raise RuntimeError("down")
        return {"myself": {"spendLimit": self.limit, "currentSpendPerHr": self.spent}}

    def client(self, *a, **k):
        api = self

        class C:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *x):
                return False

            async def post(self, url, json=None, headers=None):
                if not url.endswith("/pods"):
                    return Resp(200)                      # pod action: start / stop
                gpu = json["gpu"]["id"]
                api.posted.append(gpu)
                if api.gate:
                    await api.gate.wait()
                if gpu in api.reject:
                    return Resp(500)
                api.n += 1
                return Resp(201, {"id": f"pod{api.n}", "cost": api.price[gpu]})

            async def get(self, url, headers=None, params=None):
                return Resp(200, {"status": "RUNNING", "gpu": {"count": 1}, "cost": 0.5})

            async def delete(self, url, headers=None):
                return Resp(500 if api.bad_delete else 204)

        return C()


API = Api()
API.reset()
rpm.httpx.AsyncClient = API.client
rpm.RUNPOD_API_KEY = "fake"
gpu_preferences.max_price_hr = lambda *a, **k: 0.0            # no per-GPU cap here
pod_logs_archive.start = lambda pid: None
_real_sleep = asyncio.sleep


async def _fast_sleep(delay, result=None):
    return await _real_sleep(0.001 if delay else 0, result)


asyncio.sleep = _fast_sleep
GATE = pod_managers.shared.spend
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


def cards(*prices):
    out = []
    for i, p in enumerate(prices):
        gid = f"g{i}"
        API.price[gid] = p
        out.append({"id": gid, "label": gid.upper(), "vram_gb": 48, "cost_per_hr": p, "community_price": p, "secure_price": p})
    return out


def launch(mgr, cands, **kw):
    first = cands[0]
    kw.setdefault("fallback_strategy", "cheapest_fit")
    return asyncio.ensure_future(mgr.create_pod(
        gpu_id=first["id"], gpu_label=first["label"], cost_per_hr=first["cost_per_hr"], models=[], custom_nodes=[],
        gpu_candidates=cands, **kw))


async def outcome(task):
    try:
        return await asyncio.wait_for(task, 20), None
    except Exception as exc:
        return None, exc


def reset(limit=80.0):
    rpm._ENDED_POD_IDS.clear()   # the fake API reuses pod ids, RunPod does not
    for m in pod_managers.all():
        m.state, m._creating = PodState(), False
        m._all_pod_ids.clear()
    sh = pod_managers.shared
    sh.background_rates.clear()
    sh._parked_pods = []
    sh.park_enabled = False
    sh.spend = SpendGate()
    API.reset()
    API.limit = limit


def live(rate: float):
    m = new()
    m.state = PodState(pod_id=f"live{N}", status="running", cost_per_hr=rate)
    return m


async def run() -> None:
    # ---- the gate itself
    reset()
    g = SpendGate()
    check(g.limit == 80.0, "default limit")
    API.limit, API.spent = 40, 3.0
    await g.refresh(API.graphql)
    check(g.limit == 40 and g.used(1.0) == 3.0 and g.used(5.0) == 5.0, "live limit; larger of account and app sum")
    API.fail_read = True
    await g.refresh(API.graphql)
    check(g.limit == 40 and g.used(1.0) == 1.0, "failed read keeps the limit and uses the app sum")
    API.fail_read, API.limit = False, None
    await g.refresh(API.graphql)
    check(g.limit == 80.0, "null limit -> default")
    t = g.reserve(77.0, 0.0)
    check(t and g.reserve(0.5, 0.0) is None, "reservations count; over the room refused")
    g.release(t)
    g.release(t)
    check(not g.in_flight() and g.reserve(77.0, 0.0), "release is idempotent; reaching the limit is allowed")
    check("$3.00/h" in spend_limit.spend_message(80, 1, 3) and "needs" not in spend_limit.spend_message(80, 1), "message")

    # ---- two sessions take the last room at once: one wins
    reset(limit=2.0)
    c = cards(1.5)
    a, b = new(), new()
    API.gate = asyncio.Event()
    ta = launch(a, c)
    for _ in range(20):
        await _real_sleep(0)
    tb = launch(b, c)
    await _real_sleep(0.05)
    check(API.posted == ["g0"] and not tb.done(), f"second waits while the room is only held: {API.posted}")
    API.gate.set()
    (sa, ea), (sb, eb) = await outcome(ta), await outcome(tb)
    check(ea is None and isinstance(eb, SpendLimitReached), f"one wins: {ea!r} / {eb!r}")
    check(b._creating is False and b.state.status == "error" and "spending limit" in b.state.error, "loser left clean")
    check(not pod_managers.shared.spend.in_flight() and API.posted == ["g0"], "nothing held, nothing else sent")

    # ---- released on failure and on cancel
    reset(limit=2.0)
    c = cards(1.5)
    API.reject = {"g0"}
    _, e = await outcome(launch(new(), c))
    check(e is not None and not isinstance(e, SpendLimitReached) and not pod_managers.shared.spend.in_flight(),
          f"single: released after a rejection: {e!r}")
    for cands in (cards(1.5), cards(0.5, 0.6)):
        API.reject, API.gate = set(), asyncio.Event()
        t = launch(new(), cands)
        await _real_sleep(0.05)
        check(pod_managers.shared.spend.in_flight(), "held while the request is out")
        t.cancel()
        await asyncio.gather(t, return_exceptions=True)
        check(not pod_managers.shared.spend.in_flight(), "released on cancel")

    # ---- race trimmed to the room; a dear card skipped, cheaper ones tried
    reset(limit=2.0)
    m = new()
    st, e = await outcome(launch(m, cards(5.0, 1.5, 1.0, 0.4)))
    # each card is two options (community + secure); g0 never fits, the rest only up to $2/h in all
    spent = sum(API.price[g] for g in API.posted)
    check(e is None and "g0" not in API.posted and "g3" in API.posted and spent <= 2.0 + 1e-9,
          f"dear skipped, batch trimmed: {API.posted} {e!r}")
    check(st.pod_id and pod_managers.app_spend_rate() == st.cost_per_hr, f"only the winner counts: {pod_managers.shared.background_rates}")
    reset()
    await outcome(launch(new(), cards(*[1.0] * 11)))
    check(len(API.posted) == rpm.RACE_MAX_PODS, f"with room, a batch is the usual 8: {len(API.posted)}")

    # ---- nothing fits: immediate, plain refusal
    reset(limit=1.0)
    for cands, kw in ((cards(2.0, 3.0), {}), (cards(2.0), {"fallback_strategy": None}),
                      (cards(2.0), {"bootstrap_override": "#train"})):
        m = new()
        _, e = await outcome(launch(m, cands, **kw))
        check(isinstance(e, SpendLimitReached) and "try again later" in str(e) and not m._creating, f"refused: {e!r}")
    check(API.posted == [], "nothing was sent to RunPod")
    trainer = prep(rpm.RunPodManager())
    trainer._is_training_pod = True
    _, e = await outcome(launch(trainer, cards(2.0), bootstrap_override="#train"))
    check(isinstance(e, SpendLimitReached), f"training is checked: {e!r}")
    reset(limit=10.0)
    _, e = await outcome(launch(trainer, cards(2.0), bootstrap_override="#train"))
    check(e is None and pod_managers.app_spend_rate() == 2.0, "a training pod counts in the app's sum")
    trainer.state = PodState()

    # ---- the account's own figure counts
    reset()
    API.spent = 79.0
    _, e = await outcome(launch(new(), cards(2.0, 3.0)))
    check(isinstance(e, SpendLimitReached) and "$79.00/h" in str(e), f"account spend: {e!r}")

    # ---- ten live sessions under the limit
    reset()
    for _ in range(10):
        live(1.0)
    m = new()
    _, e = await outcome(launch(m, cards(1.0, 1.2)))
    check(e is None and len(pod_managers.live()) == 11, f"an eleventh pod is allowed: {e!r}")

    # ---- deleted session, and the same session twice
    gone = new()
    session_ctx.DELETED.add(gone.session_id)
    _, e = await outcome(launch(gone, cards(1.0)))
    check(e is not None and "deleted" in str(e), f"deleted refused: {e!r}")
    _, e = await outcome(launch(m, cards(1.0)))
    check(e is not None and "already running" in str(e), f"same session refused: {e!r}")

    # ---- early notice
    reset(limit=2.0)
    pod_managers.app._graphql = API.graphql
    check(await pod_managers.spend_block_reason() == "", "room left: no notice")
    live(2.0)
    check("spending limit" in await pod_managers.spend_block_reason(), "no room: notice")

    # ---- wake is checked
    reset(limit=1.0)
    entry = {"pod_id": "park1", "gpu_id": "g0", "gpu_label": "G", "vram_gb": 48, "disk_gb": 500, "models": [],
             "parked_at": 1.0, "cost_per_hr": 2.0, "purpose": "image"}
    pod_managers.shared._parked_pods = [dict(entry)]
    m = new()
    check(await m._try_resume_parked_pod(models=[]) is None, "no room: not woken")
    check([p["pod_id"] for p in pod_managers.shared._parked_pods] == ["park1"], "stays parked")
    API.limit = 5.0
    state = await m._try_resume_parked_pod(models=[])
    check(state is not None and pod_managers.app_spend_rate() == 0.5 and not pod_managers.shared.spend.in_flight(),
          "woken with room; counted once")

    # ---- race extras: kept runner-up and a loser that could not be deleted stay in the sum
    reset()
    m = new()
    pod_managers.shared.park_enabled = True
    pod_managers.shared.park_race_losers = True
    hold = asyncio.Event()

    async def setup(pid, **k):
        await hold.wait()
        return "installed"

    m._wait_setup_complete_before_park = setup
    st, e = await outcome(launch(m, cards(1.0, 2.0)))
    total = 2 * sum(API.price.values())      # two clouds per card, all accepted
    check(e is None and abs(pod_managers.app_spend_rate() - total) < 1e-9, f"runner-up counted: {pod_managers.app_spend_rate()} {e!r}")
    await _real_sleep(0.05)
    check(abs(pod_managers.app_spend_rate() - total) < 1e-9, "still counted until parked")
    hold.set()
    await asyncio.wait_for(asyncio.gather(*list(m._runner_up_tasks.values())), 10)
    check(pod_managers.app_spend_rate() == st.cost_per_hr, f"gone from the sum once parked: {pod_managers.shared.background_rates}")

    reset()
    API.bad_delete = True
    st, e = await outcome(launch(new(), cards(1.0, 2.0)))
    check(e is None and abs(pod_managers.app_spend_rate() - 6.0) < 1e-9, f"undeleted loser still counted: {pod_managers.app_spend_rate()}")
    API.bad_delete = False
    for loser in list(pod_managers.shared.background_rates):
        await pod_managers.app._delete_one_pod(loser)
    check(abs(pod_managers.app_spend_rate() - st.cost_per_hr) < 1e-9, "a confirmed delete takes it out")


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(run(), 60))
    print(f"offline_parallel_spend: {CHECKS - len(FAILS)}/{CHECKS} checks passed" + ("" if not FAILS else " - FAILED"))
    sys.exit(1 if FAILS else 0)

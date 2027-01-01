"""Offline: failed-launch templates, removed pods and serverless under the spending limit.

Fake RunPod API, temp data folder, no network, no pod, never touches dist/.
Run: venv/Scripts/python.exe scripts/test/offline_parallel_small_gaps.py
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
        self.mode = "ok"                   # ok | reject | timeout | hang
        self.deleted_templates: list[str] = []
        self.bad_template_delete = False
        self.bad_delete = False
        self.limit, self.n = 80, 0
        self.listing: list[str] = []
        self.list_code, self.next_page = 200, False
        self.gate: asyncio.Event | None = None

    async def graphql(self, query, variables=None):
        return {"myself": {"spendLimit": self.limit, "currentSpendPerHr": 0.0}}

    def client(self, *a, **k):
        api = self

        class C:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *x):
                return False

            async def post(self, url, json=None, headers=None):
                if not url.endswith("/pods"):
                    return Resp(200)
                if api.mode == "hang":
                    await api.gate.wait()
                if api.mode == "timeout":
                    raise rpm.httpx.ReadTimeout("no reply")
                if api.mode == "reject":
                    return Resp(422)
                api.n += 1
                return Resp(201, {"id": f"pod{api.n}", "cost": 1.0})

            async def get(self, url, headers=None, params=None):
                if params:
                    return Resp(500)
                if api.gate and url.endswith("/pods") and api.mode == "slowlist":
                    await api.gate.wait()
                return Resp(api.list_code, {"pods": [{"id": i, "status": "RUNNING"} for i in api.listing],
                                            "pagination": {"hasNextPage": api.next_page, "nextCursor": "c"}})

            async def delete(self, url, headers=None):
                if "/templates/" in url:
                    if api.bad_template_delete:
                        raise RuntimeError("template delete broke")
                    api.deleted_templates.append(url.rsplit("/", 1)[-1])
                    return Resp(204)
                return Resp(500 if api.bad_delete else 204)

        return C()


API = Api()
API.reset()
rpm.httpx.AsyncClient = API.client
rpm.RUNPOD_API_KEY = "fake"
gpu_preferences.max_price_hr = lambda *a, **k: 0.0
pod_logs_archive.start = lambda pid: None
_real_sleep = asyncio.sleep


async def _fast_sleep(delay, result=None):
    return await _real_sleep(0.001 if delay else 0, result)


asyncio.sleep = _fast_sleep
rpm.RACE_RETRY_S = 0.05
rpm.CAPACITY_RETRY_S = 0.0
N = 0


def prep(mgr):
    async def floor(**k):
        return 0.0

    async def ready(**k):
        return True

    async def text(*a, **k):
        return "x"

    async def tpl(*a, **k):
        return "tpl1"

    mgr._compute_vram_floor = floor
    mgr.wait_until_comfy_ready = ready
    mgr.generate_bootstrap_script = text
    mgr._create_ephemeral_template = tpl
    mgr._start_session_tasks = lambda cb: (setattr(mgr, "_creating", False), mgr.state)[1]
    mgr._graphql = API.graphql
    return mgr


def new():
    global N
    N += 1
    return prep(pod_managers.get(f"s{N}"))


def launch(mgr, n=1):
    c = [{"id": f"g{i}", "label": f"G{i}", "vram_gb": 48, "cost_per_hr": 1.0, "community_price": 1.0, "secure_price": 1.0} for i in range(n)]
    return asyncio.ensure_future(mgr.create_pod(
        gpu_id="g0", gpu_label="G0", cost_per_hr=1.0, models=[], custom_nodes=[],
        gpu_candidates=c, fallback_strategy="cheapest_fit"))


async def outcome(task):
    try:
        return await asyncio.wait_for(task, 20), None
    except BaseException as exc:
        return None, exc


def reset(limit=80.0):
    for m in pod_managers.all():
        m.state, m._creating = PodState(), False
        m._all_pod_ids.clear()
    sh = pod_managers.shared
    sh.background_rates.clear()
    sh.listed_pod_ids.clear()
    sh._parked_pods = []
    sh.park_enabled = False
    sh.shutting_down = False
    for m in pod_managers.all():
        m._shutting_down = False
    sh.spend = SpendGate()
    API.reset()
    API.limit = limit


async def templates() -> None:
    for n in (1, 2):                                   # ladder and race
        reset()
        API.mode = "reject"
        st, e = await outcome(launch(new(), n))
        check(e is not None and API.deleted_templates == ["tpl1"], f"failed launch ({n}) deletes: {e!r} {API.deleted_templates}")
        reset()
        st, e = await outcome(launch(new(), n))
        check(e is None and not API.deleted_templates, f"success ({n}) keeps: {e!r} {API.deleted_templates}")
        reset(limit=0.5)
        st, e = await outcome(launch(new(), n))
        check(isinstance(e, SpendLimitReached) and API.deleted_templates == ["tpl1"], f"refusal ({n}): {e!r} {API.deleted_templates}")
        reset()
        API.mode = "timeout"
        st, e = await outcome(launch(new(), n))
        check(e is not None and not API.deleted_templates, f"no reply ({n}) keeps: {e!r} {API.deleted_templates}")
    reset()
    API.mode, API.gate = "hang", asyncio.Event()
    t = launch(new())
    await _real_sleep(0.05)
    t.cancel()
    st, e = await outcome(t)
    check(isinstance(e, asyncio.CancelledError) and API.deleted_templates == ["tpl1"], f"cancel deletes: {e!r} {API.deleted_templates}")
    reset()
    API.mode, API.gate, API.bad_delete = "hang", asyncio.Event(), True
    m = new()
    t = launch(m)
    await _real_sleep(0.05)
    m._race_cancel_reason = "Stop"
    API.gate.set()
    API.mode = "ok"
    st, e = await outcome(t)
    check("stopped" in str(e) and not API.deleted_templates, f"stop with an undeletable pod keeps: {e!r} {API.deleted_templates}")
    reset()
    API.mode, API.bad_template_delete = "reject", True
    st, e = await outcome(launch(new()))
    check(e is not None and "template delete broke" not in str(e), f"failing delete does not hide the error: {e!r}")
    reset()
    API.mode = "reject"
    pod_managers.shared._parked_pods = [{"pod_id": "p1", "template_id": "tpl1"}]
    st, e = await outcome(launch(new()))
    check(e is not None and not API.deleted_templates, "shared with a parked pod: kept")


async def listing() -> None:
    sh, app = pod_managers.shared, pod_managers.app
    app._graphql = API.graphql
    rates = sh.background_rates
    reset()
    rates["new"] = 1.0
    await app.list_all_pods()
    check("new" in rates, "never-listed pod stays counted in normal use")
    API.listing = ["new"]
    await app.list_all_pods()
    API.listing = []
    API.list_code = 500
    await app.list_all_pods()
    check("new" in rates, "failed listing drops nothing")
    API.list_code, API.next_page = 200, True
    await app.list_all_pods()
    check("new" in rates, "partial listing drops nothing")
    API.next_page = False
    await app.list_all_pods()
    check("new" not in rates, "seen then gone is dropped")

    reset()
    rates["gone"] = 1.0
    API.mode, API.gate = "slowlist", asyncio.Event()
    t = asyncio.ensure_future(pod_managers.terminate_everything("terminate-all"))
    await _real_sleep(0.05)
    rates["added"] = 1.0
    API.mode = "ok"
    API.gate.set()
    seen = []
    real = rpm._forget_gone_pods
    rpm._forget_gone_pods = lambda c, l: (seen.append(set(c)), real(c, l))
    await t
    rpm._forget_gone_pods = real
    check("gone" not in rates, "stop-everything drops a pod that is not listed")
    check(seen and "added" not in seen[0], f"added during the listing is not in its snapshot: {seen}")

    reset()
    rates["gone"] = 1.0
    API.list_code = 500
    await pod_managers.terminate_everything("terminate-all")
    check("gone" in rates, "stop-everything: failed listing drops nothing")


async def serverless() -> None:
    from backend.providers import runpod_serverless as rps

    async def verify(eid):
        return True, "", {"price": 1.5}

    rps.load_endpoint_id = lambda: "ep1"
    rps.verify_endpoint = verify
    rps.describe_gpu = lambda ep: ("S", ep["price"], 48)
    sh = pod_managers.shared

    reset()
    m = new()
    token = rpm._SPEND_HELD.set([])
    await m._reserve_serverless_spend(None)
    check(sh.spend.used(0.0) == 1.5, "serverless holds room")
    rpm._spend_done()
    rpm._SPEND_HELD.reset(token)
    check(not sh.spend.in_flight(), "released")
    m.state = PodState(pod_id="ep1", provider="runpod_serverless", status="running", cost_per_hr=1.5)
    other = new()
    other.state = PodState(pod_id="ep1", provider="runpod_serverless", status="starting", cost_per_hr=1.5)
    check(pod_managers.app_spend_rate() == 1.5, f"one endpoint counted once: {pod_managers.app_spend_rate()}")
    await new()._reserve_serverless_spend(None)
    check(not sh.spend.in_flight(), "already counted endpoint: nothing more held")

    reset(limit=1.0)
    m = new()
    try:
        await m._reserve_serverless_spend(None)
        check(False, "refusal")
    except SpendLimitReached as exc:
        check("spending limit" in str(exc) and m.state.status == "error" and not sh.spend.in_flight(), "plain refusal")

    class Prov:
        def configured(self):
            return True, ""

        async def deploy(self, req):
            check(sh.spend.used(0.0) == 1.5, "held during deploy")
            raise RuntimeError("boom")

        async def terminate_owned(self, owner, why):
            return 0

    from backend.providers import registry
    registry.get_provider = lambda k: Prov()
    registry.get_selected = lambda: "runpod_serverless"
    reset()
    st, e = await outcome(launch(new()))
    check(e is not None and "boom" in str(e) and not sh.spend.in_flight(), f"released after a failed deploy: {e!r}")


async def run() -> None:
    await templates()
    await listing()
    await serverless()


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(run(), 60))
    print(f"offline_parallel_small_gaps: {CHECKS - len(FAILS)}/{CHECKS} checks passed" + ("" if not FAILS else " - FAILED"))
    sys.exit(1 if FAILS else 0)

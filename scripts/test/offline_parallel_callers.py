"""Offline: every reader of pod state looks at the right chat session's pod (parallel sessions).

Temp data folder, fakes, no network, no pod, never touches dist/.
Run: venv/Scripts/python.exe scripts/test/offline_parallel_callers.py
"""
from __future__ import annotations

import ast
import asyncio
import logging
import sys
import tempfile
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp(prefix="crd_callers_"))
from backend import data_paths                                   # noqa: E402
data_paths.data_dir = lambda: TMP                                # before anything reads a data file

import backend                                                   # noqa: E402
from backend import session_ctx                                  # noqa: E402
from backend import assistant as asst, comfy_client as cc, job_estimates as je   # noqa: E402
from backend import pod_logs_archive as pla, spending_api, url_repair, gpu_live_api   # noqa: E402
from backend.runpod_manager import pod_managers                  # noqa: E402

logging.getLogger().setLevel(logging.CRITICAL)
FAILS: list[str] = []
CHECKS = 0


def check(ok: bool, what: str) -> None:
    global CHECKS
    CHECKS += 1
    if not ok:
        FAILS.append(what)
        print("FAIL:", what)


DOWNLOADS: list[tuple[str, str]] = []   # (session bound at the call, file)
FETCHES: list[tuple[str, str]] = []     # (manager's session, session bound at the call)


def make(sid: str, pod: str, gpu: str, cost: float, model: str):
    m = pod_managers.get(sid)
    st = m.state
    st.pod_id, st.status, st.gpu_label, st.cost_per_hr = pod, "running", gpu, cost
    st.proxy_base_url = f"https://{pod}-8188.proxy.runpod.net"
    st.created_at = st.running_since = time.time() - 3600
    st.queued_models = [{"filename": model, "url": "u", "type": "checkpoints"}]
    st.auth_headers = {"X-Session": sid}
    m._boot_clock = types.SimpleNamespace(pod_id=pod, offset=10.0 if sid == "a" else 20.0, launch_t0=0.0, snapshot=lambda: {})

    async def logs(which="gpu", _sid=sid):
        FETCHES.append((_sid, session_ctx.current()))
        return {"ok": False, "error": "fake"}

    async def download(models, _sid=sid):
        DOWNLOADS.append((session_ctx.current(), models[0]["filename"]))
        return {"ok": True}

    m.fetch_pod_logs, m.download_models_live = logs, download
    return m


def test_assistant() -> None:
    check(asst.build_debug_state()["pod"]["gpu_label"] == "", "unbound debug state shows no pod")
    for sid, gpu in (("a", "GPU-A"), ("b", "GPU-B")):
        with session_ctx.use(sid):
            check(asst.build_debug_state()["pod"]["gpu_label"] == gpu, f"debug state of session {sid}")
            check(asst._needs_log_tail("hello") in (True, False), "log-tail check runs with the real state")


def test_spending() -> None:
    live = {p["session_id"]: p for p in spending_api._live_pods()}
    check(set(live) == {"a", "b"}, "both live pods listed")
    check(live["b"]["pod_id"] == "podb" and 1.9 < live["b"]["cost"] < 2.1, "pod b cost so far")
    for pod in ("poda", "podb"):
        folder = TMP / "pod_logs" / pod / time.strftime("%Y%m%d_%H%M%S", time.localtime(time.time() - 3600))
        folder.mkdir(parents=True)
        (folder / "gpu.log").write_text("x", encoding="utf-8")
    out = spending_api._build_summary()
    check(len(out["live_pods"]) == 2 and "tiles" in out and "sessions" in out, "reply keeps its fields")
    check(2.9 < sum(s["gpu_usd"] for s in out["sessions"]) < 3.2, "both pods counted in the costs")


def test_url_repair() -> None:
    DOWNLOADS.clear()
    asyncio.run(url_repair._redownload_live("mb.safetensors", "u2", "checkpoints"))
    check(DOWNLOADS == [("b", "mb.safetensors")], f"only the pod that queued the file: {DOWNLOADS}")
    pod_managers.get("a").state.queued_models.append({"filename": "mb.safetensors"})
    DOWNLOADS.clear()
    asyncio.run(url_repair._redownload_live("mb.safetensors", "u2", "checkpoints"))
    check(sorted(s for s, _ in DOWNLOADS) == ["a", "b"], f"both pods, each as its own session: {DOWNLOADS}")


def test_comfy_client() -> None:
    url_b = "https://podb-8188.proxy.runpod.net"
    with session_ctx.use("a"):
        check(cc._manager_for(url_b).session_id == "b", "address wins over the bound session")
        check(cc.ComfyClient(url_b)._headers == {"X-Session": "b"}, "headers of the address's pod")
        check(cc._manager_for("https://x").session_id == "a", "unknown address -> bound session")
    check(cc._manager_for("https://x") is None, "no address match, no session -> no pod")
    check(cc.ComfyClient("https://x")._headers == {}, "unknown address gets no headers")
    FETCHES.clear()
    asyncio.run(cc._PodEvidence(url_b).check())
    check(FETCHES == [("b", "b")], f"stall evidence reads pod b as session b: {FETCHES}")
    check(asyncio.run(cc._PodEvidence("https://x").check())[0] == "unreadable", "no pod -> unreadable")
    for pid, pod in (("pa", "poda"), ("pb", "podb")):
        cc.note_prompt_event(pid, "start", {"timestamp": 100000})
        cc._times_record(pid)["pod_id"] = pod
    check(cc.get_prompt_times("pa")["exec_started_at"] == 110.0, "pod a's clock")
    check(cc.get_prompt_times("pb")["exec_started_at"] == 120.0, "pod b's clock")


def test_job_estimates() -> None:
    check(je._pod_id() == "" and je._gpu_name() == "", "unbound -> unknown")
    check(je._boot_left(None, time.time()) == (None, False), "unbound boot estimate is unknown")
    seen = []
    real = je._warm_guess
    je._warm_guess = lambda job, model: (seen.append((je._pod_id(), je._gpu_name())), (False, False))[1]
    try:
        for sid, jid in (("a", "ja"), ("b", "jb")):
            job = types.SimpleNamespace(job_id=jid, status="pending", session_id=sid, source="", started_at=0.0,
                                        params={}, models=[])
            with session_ctx.use("a"):
                je._sync(job)
    finally:
        je._warm_guess = real
    check(seen == [("poda", "GPU-A"), ("podb", "GPU-B")], f"each job reads its own session's pod: {seen}")
    for sid, secs in (("a", 30), ("b", 500)):
        with session_ctx.use(sid):
            je.note_downloads("boot", secs)
    with session_ctx.use("a"):
        check(je.downloads_left() <= 30, "session a's downloads only")
    with session_ctx.use("b"):
        check(je.downloads_left() > 400, "session b's downloads only")


def test_gpu_live() -> None:
    from backend.runpod_manager import runpod_manager
    asked = []

    def bind(session_id, where):
        asked.append(session_id)
        session_ctx.bind(session_id)
        return session_id

    fake = types.ModuleType("backend.main")
    fake.runpod_manager, fake._bind_pod_request = runpod_manager, bind
    sys.modules["backend.main"] = backend.main = fake
    FETCHES.clear()
    for sid in ("b", "a"):
        asyncio.run(gpu_live_api.gpu_live(session_id=sid))
    check(asked == ["b", "a"] and FETCHES == [("b", "b"), ("a", "a")], f"gpu meter per session: {FETCHES}")


async def _archives() -> None:
    fetched: list[str] = []

    async def fake_fetch(self):
        fetched.append(self.pod_id)

    pla._PodArchive._fetch_and_write_all = fake_fetch
    for sid, pod in (("a", "poda"), ("b", "podb")):
        with session_ctx.use(sid):
            pla.start(pod)
    await asyncio.sleep(0.01)
    check(set(pla._archives) == {"poda", "podb"} and all(a.started for a in pla._archives.values()),
          "second pod does not stop the first one's log")
    first, second = pla._archives["poda"], pla._archives["podb"]
    pla.record_prompt_id("p1", "podb")
    check(second.prompt_ids == ["p1"] and not first.prompt_ids, "prompt id goes to its pod")
    fetched.clear()
    with session_ctx.use("a"):
        await pla.flush_now()
    check(fetched == ["poda"], "flush acts on the bound session's pod")
    await pla.stop()
    check(len(pla._archives) == 2, "no id and no session stops nothing")
    with session_ctx.use("a"):
        await pla.stop()
    check(set(pla._archives) == {"podb"} and not first.started and second.started, "stop only session a's log")
    with session_ctx.use("b"):
        st = pod_managers.get("b").state
        st.pod_id = None
        await pla.stop()
        st.pod_id = "podb"
    check(not pla._archives and not second.started, "stops its log even after the pod id was cleared")
    with session_ctx.use("a"):
        pla.start("old")
        older = pla._archives["old"]
        pla.start("new")
    await asyncio.sleep(0.01)
    check(set(pla._archives) == {"new"} and not older.started, "a session's next pod ends its older log")
    await pla.stop_all()
    check(not pla._archives, "stop_all stops every log")


def test_tray() -> None:
    from backend.app_icon import tray_status_text
    tree = ast.parse((ROOT / "desktop_app.py").read_text(encoding="utf-8"))
    func = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_tray_pods_text")
    ns: dict = {}
    exec(compile(ast.Module([ast.parse("from __future__ import annotations").body[0], func], []), "tray", "exec"), ns)
    show = ns["_tray_pods_text"]
    check(show({"count": 0, "pods": []}, tray_status_text)[1:] == (False, 0), "no pod")
    one = {"pod_id": "p", "status": "running", "estimated_cost": 1.0}
    check(show({"pods": [one]}, tray_status_text) == (*tray_status_text(one), 1), "one pod reads as before")
    two = show({"pods": [one, {**one, "estimated_cost": 2.0}]}, tray_status_text)
    check(two[0].startswith("2 pods") and "$3.00" in two[0] and two[1:] == (True, 2), f"two pods: {two}")
    check(show(None, tray_status_text) == (*tray_status_text(None), 0), "app not reachable")


make("a", "poda", "GPU-A", 1.0, "ma.safetensors")
make("b", "podb", "GPU-B", 2.0, "mb.safetensors")
for test in (test_assistant, test_spending, test_url_repair, test_comfy_client, test_job_estimates,
             test_gpu_live, lambda: asyncio.run(_archives()), test_tray):
    try:
        test()
    except Exception as exc:  # report and go on
        import traceback
        traceback.print_exc()
        check(False, f"{getattr(test, '__name__', 'archives')} crashed: {exc!r}")
print(f"{CHECKS - len(FAILS)}/{CHECKS} checks passed")
sys.exit(1 if FAILS else 0)

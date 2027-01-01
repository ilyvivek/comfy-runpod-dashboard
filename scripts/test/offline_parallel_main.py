"""Offline: main.py's pod endpoints, readiness waiters, startup and shutdown per chat session.

Temp data folder, fakes, no network, no pod, never touches dist/.
Run: venv/Scripts/python.exe scripts/test/offline_parallel_main.py
"""
from __future__ import annotations

import asyncio
import logging
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

TMP = Path(tempfile.mkdtemp(prefix="crd_main_"))
from backend import data_paths                                   # noqa: E402
data_paths.data_dir = lambda: TMP                                # before anything reads a data file

import httpx                                                     # noqa: E402
from backend import agent_loop as al, main, session_ctx, sessions_api   # noqa: E402
from backend import audio_mute, comfy_mirror, data_backup, image_builder, nano_banana_browser   # noqa: E402
from backend import pod_logs_archive, pod_watchdog, recipe_library, resource_monitor, time_lock  # noqa: E402
from backend.ai_engines import router                            # noqa: E402
from backend.generation_queue import generation_queue            # noqa: E402
from backend.providers import registry                           # noqa: E402
from backend.runpod_manager import pod_managers                  # noqa: E402

FAILS: list[str] = []
CHECKS = 0
LOGS: list[str] = []


def check(ok: bool, what: str) -> None:
    global CHECKS
    CHECKS += 1
    if not ok:
        FAILS.append(what)
        print("FAIL:", what)


class Keep(logging.Handler):
    def emit(self, record):
        LOGS.append(record.getMessage() + (str(record.exc_info[1]) if record.exc_info else ""))


logging.getLogger().handlers = [Keep()]
logging.getLogger().setLevel(logging.INFO)

CALLS: list[tuple] = []


async def nothing(*a, **k):
    return {}


def fake_manager(sid: str, pod_id: str):
    m = pod_managers.get(sid)
    m.state.pod_id, m.state.status = pod_id, ("running" if pod_id else "offline")

    async def terminate_pod(reason=""):
        CALLS.append(("terminate", sid, session_ctx.current()))
        await asyncio.sleep(0.01)
        m.state.pod_id, m.state.status = "", "offline"
        return m.state

    m.terminate_pod = terminate_pod
    return m


def stub_outside_world() -> None:
    recipe_library.prune_ai_workflows = lambda: None
    sessions_api.restore_general_feedback = lambda: None
    main._cleanup_orphan_thumbnails = main._startup_gallery_warmup = lambda: None
    main._enrich_missing_knowledge_task = nothing
    image_builder.ensure_base_image_recorded = lambda: {}
    image_builder.image_status = lambda: {}
    router.active_config = lambda: {}
    comfy_mirror.refresh_in_background = lambda why: None
    registry.terminate_all_configured = nothing
    pod_watchdog.previous_session_unclean = lambda: True
    pod_watchdog.write_marker = lambda: None
    pod_watchdog.clear_marker = lambda: CALLS.append(("marker cleared",))
    resource_monitor.stop_resource_monitor = lambda: None
    time_lock.LOCK_ENABLED = False
    nano_banana_browser.close_nano_banana_browser = lambda: None
    audio_mute.force_unmute_agy = lambda: None
    data_backup.backup_data_files = lambda: None
    pod_logs_archive.stop_all = nothing


async def run_tests() -> None:
    stub_outside_world()
    a, b = sessions_api._new_session("A"), sessions_api._new_session("B")
    sessions_api._save_unlocked({"version": 1, "active_id": a["id"], "sessions": [a, b]})
    A, B = a["id"], b["id"]
    app_mgr = pod_managers.app
    for name in ("fast_boot_startup_sweep", "sweep_leftover_parked_pods", "_volume_idle_watchdog",
                 "_parked_idle_watchdog", "terminate_all_parked_pods"):
        setattr(app_mgr, name, nothing)

    async def terminate_everything(reason="", closing=False):
        CALLS.append(("everything", reason, closing, worker_state()))
        return {"ok": True}

    def worker_state():
        t = generation_queue._worker_task
        return (t is None or t.done(), ("runs cancelled",) in CALLS)

    real_everything = pod_managers.terminate_everything
    pod_managers.terminate_everything = terminate_everything

    # Startup needs no session
    monitor: list = []
    resource_monitor.start_resource_monitor = monitor.append
    check(not session_ctx.current(), "the test starts without a session")
    await main.on_startup()
    await asyncio.sleep(0.05)
    bad = [m for m in LOGS if "chat session" in m or "MissingSession" in m or "could not start" in m]
    check(not bad, f"startup raised nothing session-related: {bad}")
    check(any(c[0] == "everything" and "did not close cleanly" in c[1] for c in CALLS), "unclean start ends leftover pods")
    check(monitor and monitor[0]().startswith("pod=none"), "resource line without a pod")

    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test")

    # Id binding
    r = await http.get("/api/pod/status", params={"session_id": "ses_nope"})
    check(r.status_code == 404, f"unknown id -> 404: {r.status_code}")
    LOGS.clear()
    for _ in range(3):
        r = await http.get("/api/pod/status")
    check(r.status_code == 200 and len([m for m in LOGS if "without a session id" in m]) == 1, f"empty id, no pod: 200, logged once: {LOGS[-3:]}")
    check(pod_managers.live() == [], "nothing live yet")
    mb = fake_manager(B, "podB")
    check((await http.get("/api/pod/status")).json()["pod_id"] == "podB", "empty id, one live -> that session")
    check((await http.get("/api/pod/status", params={"session_id": A})).json()["pod_id"] in (None, ""), "A's status is A's")
    check(monitor[0]().startswith("pod=podB"), "resource line names the live pod")
    ma = fake_manager(A, "podA")
    live = (await http.get("/api/pod/live")).json()
    check(live["count"] == 2 and {(p["session_id"], p["pod_id"]) for p in live["pods"]} == {(A, "podA"), (B, "podB")}, f"pod/live: {live}")
    check((await http.get("/api/pre-build-state")).json()["pod"]["active"] is True, "pre-build: active when any session is live")
    r = await http.post("/api/settings/compute-provider", json={"provider": next(iter(registry.PROVIDERS))})
    check(r.status_code == 409, f"where-to-generate refused while a pod is live: {r.status_code}")

    # Terminate one vs all
    CALLS.clear()
    r = await http.post("/api/pod/terminate", params={"session_id": B})
    check(r.status_code == 200 and CALLS == [("terminate", B, B)] and ma.state.pod_id == "podA", f"one id stops one pod: {CALLS}")
    check("stopped" not in r.json(), "reply for one id is the pod state")
    fake_manager(B, "podB")
    CALLS.clear()
    r = (await http.post("/api/pod/terminate")).json()
    check(sorted(CALLS) == sorted([("terminate", A, A), ("terminate", B, B)]), f"no id stops every live pod: {CALLS}")
    check(sorted(r["stopped"]) == sorted([A, B]) and "errors" not in r and r["status"] == "offline", f"reply: {r}")
    CALLS.clear()
    r = (await http.post("/api/pod/terminate")).json()
    check(r["stopped"] == [] and not CALLS, f"nothing live: nothing stopped: {r}")
    fake_manager(A, "podA")
    mb = fake_manager(B, "podB")

    async def boom(reason=""):
        raise RuntimeError("delete refused")

    mb.terminate_pod = boom
    r = (await http.post("/api/pod/terminate")).json()
    check(r["stopped"] == [A] and len(r.get("errors") or []) == 1 and "delete refused" in r["errors"][0], f"a failed stop is reported: {r}")
    fake_manager(B, "")

    # Readiness waiters are per session
    with session_ctx.use(A):
        ta = main.start_readiness(asyncio.sleep(30))
    with session_ctx.use(B):
        tb = main.start_readiness(asyncio.sleep(30))
    with session_ctx.use(A):
        main.cancel_readiness("test")
    await asyncio.sleep(0.01)
    check(ta.cancelled() and not tb.done(), "cancelling A keeps B's waiter")
    with session_ctx.use(B):
        tb2 = main.start_readiness(asyncio.sleep(30))
    await asyncio.sleep(0.01)
    check(tb.cancelled() and not tb2.done(), "a new waiter replaces only its own session's")
    tb2.cancel()
    try:
        main.cancel_readiness("no session")
        check(False, "cancel_readiness without a session must raise")
    except session_ctx.MissingSession:
        check(True, "needs a session")

    # Keep-warm switched off parks every session's warm pod, each as itself
    parked: list = []
    for sid in (A, B):
        m = fake_manager(sid, "pod" + sid)
        m._keep_warm_deadline = time.time() + 100

        async def stop_pod_to_pool(reason="", sid=sid):
            parked.append((sid, session_ctx.current()))

        m.stop_pod_to_pool = stop_pod_to_pool

    def update_parked_settings(**kw):
        if kw.get("keep_warm_enabled") is not None:
            app_mgr.keep_warm_enabled = kw["keep_warm_enabled"]
        return {"keep_warm_enabled": app_mgr.keep_warm_enabled}

    app_mgr.update_parked_settings = update_parked_settings
    app_mgr.keep_warm_enabled = True
    r = await http.post("/api/pods/parked/settings", json={"keep_warm_enabled": False})
    await asyncio.sleep(0.05)
    check(r.status_code == 200 and sorted(parked) == sorted([(A, A), (B, B)]), f"keep-warm off loop: {r.status_code} {parked}")

    # Terminate-all button
    CALLS.clear()
    await http.post("/api/pods/terminate-all")
    check(CALLS and CALLS[0][:3] == ("everything", "terminate-all endpoint", False), f"terminate-all keeps launches allowed: {CALLS}")

    # Shutdown order
    CALLS.clear()

    async def cancel_all_runs():
        CALLS.append(("runs cancelled",))

    al.cancel_all_runs = cancel_all_runs
    generation_queue._worker_task = asyncio.create_task(asyncio.sleep(60))
    await main.on_shutdown()
    names = [c[0] for c in CALLS]
    check(names[:2] == ["runs cancelled", "everything"], f"runs and worker stop before the deletes: {names}")
    check(CALLS[1][2] is True and CALLS[1][3] == (True, True), f"closing=True, worker already stopped: {CALLS[1]}")
    check("marker cleared" in names, "clean shutdown clears the marker")

    pod_managers.terminate_everything = real_everything
    await http.aclose()


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(run_tests(), 90))
    print(f"offline_parallel_main: {CHECKS - len(FAILS)}/{CHECKS} checks passed" + ("" if not FAILS else " - FAILED"))
    sys.exit(1 if FAILS else 0)

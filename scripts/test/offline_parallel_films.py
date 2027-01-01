"""Offline: films, sizing and time estimates stay apart between parallel sessions.

Temp data folder, fakes, no network, no pod, never touches dist/.
Run: venv/Scripts/python.exe scripts/test/offline_parallel_films.py
"""
from __future__ import annotations

import ast
import asyncio
import inspect
import json
import logging
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp(prefix="crd_films_"))
from backend import data_paths                                   # noqa: E402
data_paths.data_dir = lambda: TMP                                # before anything reads a data file

from fastapi import HTTPException                                # noqa: E402
from backend import film_store, films_api, job_estimates, session_ctx, sessions_api  # noqa: E402
from backend.generation_queue import GenerationJob, GenerationQueue, generation_queue  # noqa: E402

logging.getLogger().setLevel(logging.CRITICAL)
film_store.OUTPUT_DIR = TMP / "outputs"
SA, SB = "sess_aaa111", "sess_bbb222"
KNOWN = {SA, SB}
sessions_api.known_session_ids = lambda: (set(KNOWN), SA)
generation_queue._ensure_worker = lambda *a, **k: None
FAILS: list[str] = []
CHECKS = 0


def check(ok: bool, what: str) -> None:
    global CHECKS
    CHECKS += 1
    if not ok:
        FAILS.append(what)
        print("FAIL:", what)


# stand-in while the queue has no session filter of its own
if "session_id" not in inspect.signature(GenerationQueue.list_jobs).parameters:
    print("NOTE: using a stand-in for the queue's session filter")
    _live = ("pending", "preparing", "generating")

    def _mine(sid):
        return [j for j in generation_queue._jobs if not sid or j.session_id == sid]

    generation_queue.list_jobs = lambda session_id="": [j.to_dict() for j in _mine(session_id)]
    generation_queue.has_pending = lambda session_id="": any(j.status in _live for j in _mine(session_id))
    generation_queue.pending_count = lambda session_id="": sum(j.status in _live for j in _mine(session_id))


def job(sid: str, jid: str, group: str = "", shot: int = 1, frames: int = 48, run: str = "") -> GenerationJob:
    params = {"scene_group": group, "scene_index": shot, "frames": frames, "fps": 24, "prompt": "p", "seed": 5,
              "_video_segment_frames": 81}
    return GenerationJob(job_id=jid, source="ai", models=[], params=params, session_id=sid, run_id=run)


def films_register() -> None:
    a1, b1 = job(SA, "a1", "trip"), job(SB, "b1", "trip")
    check(film_store.session_film_name("trip", SA) == "trip", "first session keeps the name")
    other = film_store.session_film_name("trip", SB)
    check(other != "trip", "second session gets its own name before any record exists")
    b_still = job(SB, "bs", "trip", 2, 0)
    for j in (a1, b1, b_still, job(SB, "b2", "trip", 2), job(SA, "a2", "trip", 2)):
        film_store.register_job(j)
    ra, rb = film_store.load_film("trip"), film_store.load_film(other)
    check(bool(ra and rb), "two film folders")
    check(ra["session_id"] == SA and rb["session_id"] == SB, "each record names its session")
    check([s["job_id"] for s in ra["shots"]] == ["a1", "a2"], "A's film holds only A's shots")
    check([s["job_id"] for s in rb["shots"]] == ["b1", "b2"], "B's film holds only B's shots")
    check(b1.params["scene_group"] == other and b_still.params["scene_group"] == other, "shot and still use the same name")
    check(film_store.session_film_name("trip", SB) == other, "same answer every time")
    check(film_store.session_film_name(other, SB) == other, "the new name stays as it is")
    film_store._name_claims.clear()
    check(film_store.session_film_name("trip", SB) == other, "same answer after a restart")


def films_old_record() -> None:
    film_store.save_film({"group": "old", "title": "old", "script": "", "grade": {}, "final_file": "", "shots": []})
    check(film_store.load_film("old") is not None and any(f.get("group") == "old" for f in film_store.list_films()), "old record loads")
    j = job(SB, "o1", "old")
    film_store.register_job(j)
    rec = film_store.load_film("old")
    check(j.params["scene_group"] == "old" and rec["session_id"] == SB, "old record is extended and gets the session")


async def films_requests() -> None:
    added = []

    async def fake_add(**kw):
        j = job(session_ctx.current(), f"r{len(added)}", kw["params"]["scene_group"])
        j.params = dict(kw["params"])
        film_store.register_job(j)
        added.append(j)
        return j

    real_add, generation_queue.add_job = generation_queue.add_job, fake_add

    def done():
        rec = film_store.load_film("trip")
        for s in rec["shots"]:
            s["status"], s["approved"] = "done", True
        film_store.save_film(rec)

    req = films_api.RerenderRequest()
    for sid, want, what in ((SB, SB, "request's session"), ("", SA, "film's session")):
        done()
        await films_api.films_rerender("trip", 1, req, sid)
        check(added[-1].session_id == want and added[-1].params["scene_group"] == "trip", f"re-render goes to the {what}")
    for fn in (films_api.films_draft_all, films_api.films_render_finals):
        done()
        n = len(added)
        await fn("trip", session_id=SB)
        check(len(added) > n and all(j.session_id == SB for j in added[n:]), f"{fn.__name__} uses the request's session")
    check(film_store.load_film("trip")["session_id"] == SA, "the film keeps its own session")
    done()
    try:
        await films_api.films_rerender("trip", 1, req, "nope")
        check(False, "unknown session is refused")
    except HTTPException as exc:
        check(exc.status_code == 404, "unknown session answers 404")
    KNOWN.discard(SA)
    session_ctx.bind(SB)
    from backend import main
    real_bind, main._bind_pod_request = main._bind_pod_request, lambda sid, where: SB
    await films_api.films_rerender("trip", 1, req, "")
    check(added[-1].session_id == SB, "a deleted film session falls back")
    main._bind_pod_request = real_bind
    KNOWN.add(SA)
    generation_queue.add_job = real_add


async def films_failure() -> None:
    seen = []

    async def fake_cancel(group, why, except_job_id="", session_id=""):
        seen.append((group, session_id))
        return []

    generation_queue.cancel_group_pending = fake_cancel
    other = film_store.session_film_name("trip", SB)
    j = job(SB, "f1", other)
    j.status, j.error = "failed", "boom"
    await film_store.on_job_failed(j)
    check(seen == [(other, SB)], "a failed shot stops only its own session's jobs")


def estimates_and_pending() -> None:
    a = job(SA, "ea", run="runA")
    generation_queue._jobs[:] = [a]
    job_estimates._ENTRIES.clear()
    before = job_estimates.run_estimate("runA")
    warm = job_estimates._warm_guess(a, "some-model")
    b = job(SB, "eb", run="runB", frames=240)
    generation_queue._jobs[:] = [b, a]
    after = job_estimates.run_estimate("runA")
    check(before["eta_s"] == after["eta_s"] and before["state"] != "unknown", f"B's job leaves A's estimate alone ({before['eta_s']} / {after['eta_s']})")
    check(job_estimates._warm_guess(a, "some-model") == warm, "B's job does not change A's warm guess")
    a.status = "done"
    check(not generation_queue.has_pending(SA) and generation_queue.pending_count(SA) == 0, "A has nothing pending while B does")
    check(generation_queue.list_jobs(SA) and len(generation_queue.list_jobs(SA)) == 1, "A's sizing sees only A's job")
    check(generation_queue.has_pending() and len(generation_queue.list_jobs()) == 2, "the app-wide view sees every session")
    generation_queue._jobs[:] = []


def calls(path: str):
    """(function name, queue method, argument source) for every queue call in a file."""
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    out = []

    def walk(node, fn):
        for child in ast.iter_child_nodes(node):
            name = child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else fn
            if (isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute)
                    and child.func.attr in ("list_jobs", "has_pending", "pending_count")):
                out.append((name, child.func.attr, ", ".join(ast.unparse(x) for x in child.args)))
            walk(child, name)

    walk(tree, "")
    return out


def call_sites() -> None:
    app_wide = {"_volume_idle_watchdog", "_parked_idle_watchdog"}
    for fn, method, arg in calls("backend/runpod_manager.py"):
        if fn in ("_idle_watchdog", "list_jobs") or method == "list_jobs":
            check(arg == "self.session_id", f"pod manager {fn}.{method} uses its own session (found {arg!r})")
        elif fn in app_wide:
            check(arg == "", f"{fn} still asks about every session (found {arg!r})")
    own = [c for c in calls("backend/runpod_manager.py") if c[2] == "self.session_id"]
    check(len(own) == 4, f"four pod-owned checks (found {len(own)})")
    # the one unfiltered agent_loop call filters by session itself (early-started pod)
    bare = [c for c in calls("backend/agent_loop.py") if not c[2]]
    check(len(bare) == 1 and bare[0][1] == "list_jobs", f"agent sizing and after-plan park name their session (unfiltered: {bare})")


async def run() -> None:
    films_register()
    films_old_record()
    await films_requests()
    await films_failure()
    estimates_and_pending()
    call_sites()


asyncio.run(run())
print(f"{CHECKS - len(FAILS)}/{CHECKS} checks passed")
sys.exit(1 if FAILS else 0)

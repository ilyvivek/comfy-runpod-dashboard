"""FastAPI server — links the dashboard frontend to the RunPod orchestrator
and the ComfyUI client. Also serves the frontend and the local outputs gallery.

Works both from source and frozen (PyInstaller): static folders are resolved
relative to this file, or from sys._MEIPASS when bundled into the exe.

All log messages are prefixed with [Server] and written in plain English,
per AGENTS.md.
"""
from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import re
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, StreamingResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend import job_estimates
from backend import session_ctx
from backend.config import APP_HOST, APP_PORT, OUTPUT_DIR, missing_secrets
from backend.comfy_client import ComfyClient
from backend.face_identity import normalize_identities
from backend.runpod_manager import PodSoldOutError, pod_managers, runpod_manager

# Importing the assistant at startup attaches its recent-log ring buffer to
# the root logger, so the last-50-lines tail (assistant awareness +
# /api/debug/state) covers the WHOLE session, not just from the first chat.
import backend.assistant  # noqa: F401  (side-effect import, see comment)
# The in-app reports store (Reports panel -> dist/Reports_to_make.md). Imported
# here so the /reports static mount can be set up with the other mounts below.
from backend import reports_store

# TIMEZONE-EXPLICIT LOGGING (user mandate 2026-08-31): every log line states
# its timezone (CST) so a pasted log is self-describing. desktop_app.py
# applies the same formatter with force=True before importing this module; this
# copy covers running the backend standalone (e.g. `uvicorn backend.main:app`).
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
)
from backend.logging_utils import apply_tz_formatter, harden_stream_encoding  # noqa: E402
apply_tz_formatter()
# Make logging bulletproof against non-ASCII characters (fix 2026-09-27): a
# log line containing a character the Windows console codec cannot encode used
# to raise UnicodeEncodeError out of logger.info() and crash the request (HTTP
# 500). This reconfigures the console streams to UTF-8 and stops a handler
# failure from ever propagating into application code.
harden_stream_encoding()
# One shared secure-connection setup, before any request or thread uses httpx:
# building one per client froze the server ~200 ms each time.
from backend import shared_tls  # noqa: E402
shared_tls.install()
# Silence httpx/httpcore's raw "HTTP Request: POST https://api.runpod.io/..."
# lines (they mention "mozilla" and look like browser navigation — they are
# not; they are machine-to-machine API calls). Our own code logs every RunPod
# API call clearly with a "Calling RunPod API:" prefix instead.
for _noisy in ("httpx", "httpcore"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)
logger = logging.getLogger("Server")


# ------------------------------------------------------------------ Path resolution (source + frozen exe)

def resource_dir(name: str) -> Path:
    """Resolve a bundled folder whether running from source or a PyInstaller exe."""
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        candidate = base / name
    else:
        candidate = Path(__file__).resolve().parent.parent / name
    logger.info("[Server] Resolved resource folder '%s' -> %s (exists=%s).", name, candidate, candidate.exists())
    return candidate


FRONTEND_DIR = resource_dir("frontend")
# NOTE: WORKFLOWS_DIR removed 2026-08-26 — the ONLY generation sources are now
# library workflows (AI-created or recipe-extracted). The old workflows/*.json
# template files are no longer used.

app = FastAPI(title="Comfy RunPod Dashboard")

# After Hours look: background, theme, accent and app icon settings (backend/appearance.py).
from backend.appearance import router as appearance_router
app.include_router(appearance_router)
from backend.sessions_api import router as sessions_router
app.include_router(sessions_router)
from backend.spending_api import router as spending_router
app.include_router(spending_router)
from backend.gpu_live_api import router as gpu_live_router
app.include_router(gpu_live_router)
from backend.ah_gallery_api import router as _ah_gallery_router  # noqa: E402
app.include_router(_ah_gallery_router)
# Long-form 12: film record / shot timeline endpoints (backend/films_api.py).
from backend.films_api import router as _films_router  # noqa: E402
app.include_router(_films_router)
# Default-model-set approvals + video default sets (backend/default_models_api.py).
from backend.default_models_api import router as _default_models_router  # noqa: E402
app.include_router(_default_models_router)

# CORS: allow the civitai.red / civitai.com browser pages (where the
# TamperMonkey bridge runs) to POST extracted image metadata to this app.
# The bridge runs in the user's browser (which passes Cloudflare) and sends the
# model IDs it scrapes from the image page to the local backend. Only these
# origins are allowed; the local dashboard origin is always allowed.
from fastapi.middleware.cors import CORSMiddleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:8777",
        "http://localhost:8777",
        "https://civitai.red",
        "https://www.civitai.red",
        "https://civitai.com",
        "https://www.civitai.com",
    ],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# App icon picker + tray-mode settings (backend/app_icon.py).
from backend.app_icon import router as _app_icon_router
app.include_router(_app_icon_router)

# TIME-LOCK ENFORCEMENT (user mandate 2026-10-02, Mods_to_make.md line 9): the
# app is usable ONLY 6:00pm-9:00pm America/Chicago. When locked, every API call
# is refused with HTTP 423 EXCEPT the lock-status endpoint, so the UI can show
# the lock screen and the countdown. The desktop shell also gates at startup;
# this middleware covers a window left open past 9:00pm. It uses the CACHED
# lock state (no network call) so a request is never delayed by a time lookup.
_LOCK_ALLOWLIST = ("/api/time-lock/status",)


# ACTOR LOG (2026-12-24): one plain line per state-changing request saying who
# caused it. The page's fetch wrapper (frontend/app.js) and the harness's own
# HTTP calls send X-CRD-Actor: user|harness; anything else is "unknown".
@app.middleware("http")
async def _actor_log_middleware(request, call_next):
    try:
        if request.method in ("POST", "PUT", "PATCH", "DELETE") and request.url.path.startswith("/api/") \
                and request.url.path != "/api/log/frontend":
            actor = (request.headers.get("x-crd-actor") or "").strip().lower()
            if actor == "app":
                actor = "app (automatic)"
            elif actor not in ("user", "harness"):
                actor = "unknown"
            trusted = request.headers.get("x-crd-trusted")
            extra = "" if trusted is None else (" (real mouse/keyboard input in last 3 s: %s)" % ("yes" if trusted == "1" else "no"))
            logger.info("[Actor] %s %s %s%s", actor, request.method, request.url.path, extra)
    except Exception:
        pass
    # Session calls should answer at once (naming waits for the AI): a slow one is logged to find what holds it up.
    path = request.url.path
    if not path.startswith("/api/sessions") or path.endswith("/autoname"):
        return await call_next(request)
    started = time.monotonic()
    response = await call_next(request)
    took = time.monotonic() - started
    if took >= 1.0:
        from backend import loop_lag
        logger.warning("[Timing] %s %s took %.1f s (expected under 1 s); longest server pause meanwhile %.1f s.",
                       request.method, path, took, loop_lag.worst_since(started))
    return response


@app.middleware("http")
async def _time_lock_middleware(request, call_next):
    path = request.url.path
    if path.startswith("/api/") and not any(path.startswith(p) for p in _LOCK_ALLOWLIST):
        try:
            from backend import time_lock
            st = time_lock.cached_status()
            if st.get("locked"):
                from fastapi.responses import JSONResponse
                return JSONResponse(
                    status_code=423,
                    content={"ok": False, "locked": True,
                             "error": "The app is time-locked outside 6:00pm-9:00pm America/Chicago.",
                             "time_lock": st},
                )
        except Exception as exc:
            logger.warning("[Server] Time-lock check failed (allowing request): %s", exc)
    return await call_next(request)


@app.get("/api/time-lock/status")
async def time_lock_status() -> dict[str, Any]:
    """Current time-lock state (always reachable, even when locked)."""
    from backend import time_lock
    return await time_lock.status()


from backend.ai_config_api import router as _ai_config_router  # noqa: E402
app.include_router(_ai_config_router)


@app.post("/api/pods/terminate-all")
async def pods_terminate_all() -> dict[str, Any]:
    """Terminate EVERY pod on the account (app close / 9:00pm lock)."""
    logger.info("[Server] Terminate-ALL requested (app close or time-lock).")
    try:
        return await pod_managers.terminate_everything(reason="terminate-all endpoint")
    except Exception as exc:
        logger.error("[Server] Terminate-all failed: %s", exc)
        return {"ok": False, "error": str(exc)}

# One generation at a time PER CHAT SESSION (each session has its own pod). Session id -> what
# runs; reserved in generate() with no await between the check and the set.
_generation_busy: dict[str, str] = {}
_generation_tasks: set[asyncio.Task] = set()   # strong references to the running generations
# PER-PROMPT COMPLETION EVENTS (generation queue, 2026-09-21): the queue
# worker submits a job and must wait for THAT job's exact prompt to finish
# (the old newest-output-file heuristic is ambiguous with multiple jobs). The
# _run_generation task records its outcome here and sets the event; the worker
# awaits it via wait_for_generation().
_generation_events: dict[str, asyncio.Event] = {}
_generation_results: dict[str, dict[str, Any]] = {}

# IDENTICAL-GRAPH WATCHDOG store (user mandate 2026-09-25): per experiment
# group, the last submitted graph's JSON + its role label. Diagnostics only —
# nothing here ever blocks or changes a generation.
_identical_graph_watch: dict[str, tuple[str, str]] = {}

# Recipe drafts built from civitai.red image-page links (TamperMonkey bridge),
# keyed by the image URL. The bridge POSTs the scraped model metadata here; the
# dashboard's "Import from link" button then fetches the draft whose URL matches
# the one the user pasted. Stored in memory (not localStorage — that is
# per-origin and the app cannot read the civitai.red origin's storage).
# Fix 2026-08-28.
_url_import_drafts: dict[str, dict[str, Any]] = {}

# WebSocket broadcast set for live progress events.
_progress_sockets: set[WebSocket] = set()


# Job and pod events a screen must place in the right chat session (account-wide events are not listed).
_SESSION_EVENTS = frozenset({
    "nano_banana_job_status", "nano_banana_job_failed", "nano_banana_job_started", "nano_banana_batch_planned",
    "generation_done", "generation_error", "generation_warning", "generation_self_correct",
    "still_gate", "vram_warning", "film_update", "film_progress", "scene_film",
    "pod_launch_started", "pod_ready",
    "boot_stage", "boot_progress", "live_download", "hosting_progress", "queue_drained", "run_estimate",
    "workflow_accepted",
})


def _stamp_session(event: dict[str, Any]) -> dict[str, Any]:
    """A copy of the event with data.session_id filled in when it is known. Never overwrites."""
    kind, data = str(event.get("type") or ""), event.get("data")
    if kind not in _SESSION_EVENTS or not isinstance(data, dict) or data.get("session_id"):
        return event
    sid = session_ctx.current()   # pod events are sent by tasks bound to the pod's session
    if kind == "run_estimate":    # one session's job progress also refreshes other sessions' plan cards
        from backend import agent_loop
        sid = str(getattr(agent_loop.get_session(str(data.get("run_id") or "")), "session_id", "") or "") or sid
    return {**event, "data": {**data, "session_id": sid}} if sid else event


async def broadcast(event: dict[str, Any]) -> None:
    """Send one progress event to every connected dashboard."""
    dead: list[WebSocket] = []
    event = _stamp_session(event)
    # SAFE SERIALIZE (fix 2026-08-29): a stray non-serializable value in an
    # event (e.g. a function object that slipped into a plan step) must never
    # crash the broadcast — convert it to its string form instead.
    def _default(o: Any) -> Any:
        try:
            return str(o)
        except Exception:
            return "<unserializable>"
    try:
        payload = json.dumps(event, default=_default)
    except Exception:
        payload = json.dumps({"type": event.get("type", "unknown"), "data": {"error": "event not serializable"}})
    for ws in list(_progress_sockets):
        try:
            await asyncio.wait_for(ws.send_text(payload), timeout=3.0)
        except Exception:
            dead.append(ws)
    for ws in dead:
        _progress_sockets.discard(ws)
    if dead:
        logger.info("[Server] Removed %d closed dashboard connection(s); %d remain.", len(dead), len(_progress_sockets))

    # REACTIVE AGENT (user mandate 2026-08-28): when a relevant event is
    # broadcast, fire any matching approved listeners. The listener's stored
    # response is handed to the agent as a new chat turn so it can act.
    _fire_listeners_for_event(event)


def _record_download_observation(filename: Any, stalled: bool) -> None:
    """Record a per-URL download observation (stall or success) for the
    stall-history consecutive rule (redesign 2026-09-26). Never raises.

    A stall is a SPEED event — usually the node, not the URL — so it is only an
    OBSERVATION. The URL is branded never-again only after 2 consecutive stalls
    on 2 DIFFERENT trusted GPU+cloud pairs (backend/stall_history.py).
    """
    try:
        fn = str(filename or "").strip()
        if not fn or fn == "-":
            return
        queued = runpod_manager.state.queued_models or []
        match = next((m for m in queued if (m.get("filename") or "") == fn), None)
        url = (match or {}).get("url") or ""
        if not url:
            return
        from backend.stall_history import record_observation
        record_observation(fn, url, runpod_manager.state.gpu_id, runpod_manager.state.cloud_type, stalled)
    except Exception as exc:
        logger.info("[Server] Stall-history observation skipped for '%s': %s", filename, exc)


async def _relay_boot_progress(data: dict[str, Any]) -> None:
    """Relay LIVE setup progress (download percent/speed/ETA/stall) from the pod.

    SHARED RELAY (fix 2026-09-20, seen live 17:15 run): the AgentLoop's
    generate path and the manual generate path called wait_until_comfy_ready
    WITHOUT on_progress, so during an AI/manual generation NO boot-progress
    events reached the dashboard — no download progress, no stalled_files
    relay, and NO STALL POPUP (the user watched a 1-2 MB/s download crawl for
    10+ minutes with no window). This module-level relay is passed as
    on_progress by the pod-start endpoint, the manual generate endpoint, AND
    the AgentLoop's generate executor, so every readiness wait streams live
    progress and stall flags to the frontend.
    """
    logger.info(
        "[Server] Boot progress: stage=%s detail=%r file=%s %s/%s MB (%s%%) at %s MB/s ETA %ss stalled=%s",
        data.get("stage"), (data.get("detail") or "")[:200], data.get("current_file") or "-",
        data.get("downloaded_mb"), data.get("total_mb"), data.get("overall_percent"),
        data.get("speed_mbs"), data.get("eta_seconds"), data.get("stalled"),
    )
    # PER-FILE COMPLETION LOG (added 2026-08-29): log clearly when a model
    # download finishes so a future diagnosis can see exactly which files
    # made it onto the pod vs. which failed. The pod's own download log is
    # NOT captured in the dashboard log, so this is the only per-file record.
    if data.get("stage") == "Downloading models" and data.get("overall_percent") == 100:
        logger.info("[Server] Model download COMPLETE: %s (%s MB).", data.get("current_file") or "-", data.get("downloaded_mb"))
        # SUCCESS OBSERVATION (redesign 2026-09-26): a completed download breaks
        # the consecutive-stall chain for this URL.
        _record_download_observation(data.get("current_file"), False)
        # PERSIST THE REAL SIZE (fix 2026-11-23, seen live): the pre-launch size
        # HEAD under-stated MiniMax H3's text encoder (25.9 GB HEAD vs 50.8 GB
        # real), so the pod disk (48-50 GB) filled mid-download and ComfyUI
        # never started. The REAL downloaded size overwrites the HEAD guess in
        # the recipe library so the NEXT launch sizes the disk correctly.
        _real_mb = data.get("downloaded_mb")
        _real_fn = data.get("current_file") or ""
        _files_total = int(data.get("files_total") or 0)
        if _real_fn and _real_fn != "-" and _real_mb and float(_real_mb) > 0:
            if _files_total == 1:
                try:
                    from backend.recipe_library import record_model_sizes
                    record_model_sizes({_real_fn: float(_real_mb)})
                except Exception as _sz_exc:
                    logger.info("[Server] Could not persist the measured size for '%s' (%s) — sizing only, launch continues.", _real_fn, _sz_exc)
            else:
                logger.info("[Server] Skipping single-file size record for '%s' (aggregate %s MB covers %d files — per-file sizes come from HEAD / live downloads).", _real_fn, _real_mb, _files_total)
    if data.get("failed_files"):
        logger.error(
            "[Server] Boot progress reports FAILED download(s): %s (expected all queued models to succeed). "
            "These files will be MISSING on the pod and generation will fail with 'not in []'.",
            data["failed_files"],
        )
        # AUTO-URL-REPAIR (2026-09-21, user mandate): a failed download is no
        # longer just logged — the app searches for a working replacement URL,
        # verifies it, saves it to the recipe library (so it never happens
        # again), and re-downloads it onto the running pod. Runs in the
        # background so the boot wait is never blocked.
        try:
            from backend.url_repair import auto_repair_failed_models
            queued = runpod_manager.state.queued_models or []
            failed_names = list(data["failed_files"])

            async def _repair_and_broadcast() -> None:
                repairs = await auto_repair_failed_models(failed_names, queued)
                ok = [r for r in repairs if r.get("ok")]
                bad = [r for r in repairs if not r.get("ok")]
                if ok:
                    await broadcast({
                        "type": "model_url_repaired",
                        "data": {
                            "repaired": [{"filename": r["filename"], "new_url": r.get("new_url", "")} for r in ok],
                            "failed": [{"filename": r["filename"], "error": r.get("error", "")} for r in bad],
                        },
                    })
                if bad:
                    logger.warning("[Server] Auto-repair could not fix %d model(s): %s",
                                   len(bad), ", ".join(f"{r.get('filename')} ({r.get('error')})" for r in bad))

            asyncio.create_task(_repair_and_broadcast())
        except Exception as exc:
            logger.warning("[Server] Auto-repair kickoff failed (non-fatal): %s", exc)
    # STALL RELAY REMOVED (user request 2026-11-27, report "Model blacklisting"):
    # the slow-download window that produced `stalled_files` is gone, so there is
    # no per-model stall to relay to a popup. The boot-progress event is still
    # broadcast (progress, stage, and the 5-minute zero-byte warn/terminate).
    job_estimates.note_downloads("boot", data.get("eta_seconds"))
    await broadcast({"type": "boot_progress", "data": data})


# UI MERGE (user mandate 2026-09-24, Mods_to_make.md "Now" line 3): the manual
# "Launch Pod" path and the AI-agent path previously wired the dashboard
# differently — the agent's launch_pod passed on_boot=None and no
# on_live_download, so the four boot lights, the "Pod is ready" toast, and
# live-download progress existed ONLY on the manual path. These module-level
# relays are shared by BOTH paths (the pod-start endpoint, the AgentLoop's
# launch_pod, and the generation-queue worker) so every launch shows the
# identical dashboard UI: four boot lights, Live Progress, stall popup,
# live-download progress, and the ready toast.

# Per chat session: each has its own pod and launch, so one must not silence another's.
_launch_relay = session_ctx.PerSession("main.launch_relay", pod_ready_announced=bool, stall_files=set)

# STALL RELAY DEDUPE (fix 2026-09-27): the pod's boot_status.json keeps the
# "stalled" flag set for a file, so EVERY poll re-relayed the same stall — the
# user saw the same popup 3-7 times for one file and the GPU stall counter was
# inflated (seen live 2026-09-27 11:25-11:29: one 19 GB file downloading at
# 40-54 MB/s produced 7 "stall" events on the RTX A5000 pair). Each stalled
# file is now relayed ONCE per pod session. The stall THRESHOLDS themselves are
# untouched (AGENTS.md 5a) — this only stops the duplicate relays.


async def _relay_boot_stage(stage: int, label: str, status: str, extra: Optional[dict] = None) -> None:
    """Relay staged boot progress (template → running → ComfyUI → models).

    `extra` carries optional structured payloads for specific stages — the launch
    race passes {"race_candidates": [...]} so the in-app log can render the
    requested GPUs as a table (report "GPU Race Logging", 2026-11-27).
    """
    if stage <= 1:
        # A new launch is starting — re-arm the one-shot ready announcement
        # and forget the previous session's already-relayed stalls.
        _launch_relay.pod_ready_announced = False
        _launch_relay.stall_files.clear()
    data: dict[str, Any] = {"stage": stage, "total": 4, "label": label, "status": status}
    if isinstance(extra, dict):
        data.update(extra)
    await broadcast({"type": "boot_stage", "data": data})


async def _relay_pod_launch_started(source: str) -> None:
    """Tell the frontend a launch has begun from a NON-button path (AI agent).

    The manual Launch Pod button resets the four boot lights client-side
    (resetBootStages in app.js); an agent launch has no button press, so this
    event makes the frontend run the same reset — the lights now track agent
    launches too.
    """
    _launch_relay.pod_ready_announced = False
    _launch_relay.stall_files.clear()
    await broadcast({"type": "pod_launch_started", "data": {"source": source}})


async def _relay_pod_ready(ready: bool) -> None:
    """Broadcast the pod-ready moment ONCE per launch (guarded).

    Previously ONLY the manual pod-start endpoint broadcast pod_ready, so an
    AI-agent launch never showed the "Pod is ready" toast and the boot lights
    never completed. The guard stops a double toast when two waiters (e.g.
    the pod-start waiter and an agent generate waiter) observe the same
    readiness moment.
    """
    if not ready and (
        runpod_manager.state.terminate_requested
        or runpod_manager.state.status in ("terminating", "offline", "idle")
    ):
        logger.info("[Server] Skipping pod_ready(False) broadcast — pod was deliberately terminated (not a ComfyUI timeout).")
        return
    if ready:
        if _launch_relay.pod_ready_announced:
            logger.info("[Server] Pod-ready already announced for this launch — skipping duplicate broadcast.")
            return
        _launch_relay.pod_ready_announced = True
        try:
            reset_session_retry(session_ctx.current())
        except Exception:
            pass
    await broadcast({"type": "pod_ready", "data": {"ready": ready, "comfy_url": runpod_manager.state.proxy_base_url}})


_SESSION_RETRY_STATE: dict[str, dict[str, Any]] = {}


def record_session_launch(sid: str, kind: str, payload: Any, is_auto_retry: bool = False) -> None:
    """Remember the latest launch payload for a session; reset retry count on fresh user launches."""
    if not sid:
        return
    prev = _SESSION_RETRY_STATE.get(sid) or {}
    count = int(prev.get("count") or 0) if is_auto_retry else 0
    _SESSION_RETRY_STATE[sid] = {"count": count, "kind": kind, "payload": payload}


def reset_session_retry(sid: str) -> None:
    """Reset the auto-retry counter once ComfyUI is ready."""
    if sid and sid in _SESSION_RETRY_STATE:
        _SESSION_RETRY_STATE[sid]["count"] = 0


async def maybe_auto_retry_failed_boot(sid: str, reason: str) -> bool:
    """If auto_retry_failed_boots is ON and this launch has < 2 retries, trigger the exact Retry path."""
    from backend.gpu_preferences import auto_retry_failed_boots
    if not auto_retry_failed_boots():
        return False
    state = _SESSION_RETRY_STATE.get(sid)
    if not state or int(state.get("count") or 0) >= 2:
        return False
    state["count"] = int(state.get("count") or 0) + 1
    count = state["count"]
    kind = state["kind"]
    payload = state["payload"]
    logger.warning("[PodManager] Auto-retry %d/2 for session %s (%s).", count, sid, reason)

    async def _run_retry() -> None:
        session_ctx.bind(sid)
        try:
            await _broadcast_ws({
                "type": "boot_progress",
                "session_id": sid,
                "stage": 1,
                "message": f"Auto-retrying boot ({count}/2)…",
                "status": "running",
                "auto_retry": True,
            })
        except Exception:
            pass
        try:
            await runpod_manager.terminate_pod(reason=f"Auto-retry {count}/2 after boot failure")
        except Exception as exc:
            logger.warning("[PodManager] Auto-retry %d/2 terminate failed (continuing): %s", count, exc)
        # Keep status as "starting" across the terminate -> relaunch gap so the UI never flickers to "No pod running"
        try:
            runpod_manager.state.status = "starting"
            runpod_manager.state.gpu_label = ""
        except Exception:
            pass
        try:
            if kind == "agent":
                try:
                    await cancel_all_queue(session_id=sid)
                    await clear_queue(session_id=sid)
                except Exception:
                    pass
                await agent_start(payload, _is_auto_retry=True)
            elif kind == "early":
                await _pod_early_start_impl(payload, _is_auto_retry=True)
            elif kind == "manual":
                await pod_start(payload, _is_auto_retry=True)
        except Exception as exc:
            logger.error("[PodManager] Auto-retry %d/2 for session %s failed to re-launch: %s", count, sid, exc)

    asyncio.create_task(_run_retry())
    return True


async def _relay_live_download(data: dict[str, Any]) -> None:
    """Relay LIVE-DOWNLOAD progress (a model added to a RUNNING pod).

    LIVE-DOWNLOAD VISIBILITY (fix 2026-09-01, seen live 08:20 run): a model
    added to a running pod downloads in the background, but the dashboard
    had NO way to see its progress or a stall — the generate hung silently
    for 5+ minutes. The pod-side watcher now writes progress + stall flags
    into /downloads; this handler broadcasts them so the frontend can show
    live progress and the stall popup can fire for a live download too.
    """
    active = data.get("active") or []
    done = data.get("done") or []
    failed = data.get("failed") or []
    job_estimates.note_downloads("live", max(
        [max(0.0, float(a.get("total_mb") or 0) - float(a.get("downloaded_mb") or 0)) / float(a["speed_mbs"])
         for a in active if a.get("speed_mbs")] + [0.0]))
    if active:
        for a in active:
            logger.info(
                "[Server] Live download: %s %s/%s MB at %s MB/s ETA %ss stalled=%s",
                a.get("name"), a.get("downloaded_mb"), a.get("total_mb"),
                a.get("speed_mbs"), a.get("eta_seconds"), a.get("stalled"),
            )
    if done:
        logger.info("[Server] Live download COMPLETE: %s (%s MB).", ", ".join(d.get("name") for d in done), ", ".join(str(d.get("downloaded_mb")) for d in done))
        # SUCCESS OBSERVATIONS (redesign 2026-09-26): completed downloads break
        # the consecutive-stall chain for their URLs.
        for _d in done:
            _record_download_observation(_d.get("name"), False)
        # PERSIST THE REAL SIZES (fix 2026-11-23, seen live): live downloads
        # (the post-boot downloader) also carry the REAL file size — record it
        # so the next launch sizes the disk from exact values (the checkpoint's
        # real 20 GB was never persisted, only the boot-stage files were).
        try:
            from backend.recipe_library import record_model_sizes
            _sizes = {d.get("name"): float(d.get("downloaded_mb") or 0.0) for d in done if d.get("name") and d.get("downloaded_mb") and float(d.get("downloaded_mb") or 0.0) > 0}
            if _sizes:
                record_model_sizes(_sizes)
        except Exception as _sz_exc:
            logger.info("[Server] Could not persist live-download sizes (%s) — sizing only, launch continues.", _sz_exc)
    if failed:
        logger.error("[Server] Live download FAILED: %s — these files will be MISSING on the pod; the job that needs them is stopped with a clear message instead of running.", ", ".join(f.get("name") for f in failed))
        # AUTO-URL-REPAIR (2026-09-21, user mandate): same as boot failures —
        # search for a working replacement URL, save it to the recipe library,
        # and re-download it onto the running pod.
        try:
            from backend.url_repair import auto_repair_failed_models
            queued = runpod_manager.state.queued_models or []
            failed_names = [f.get("name") for f in failed if f.get("name")]

            async def _repair_live() -> None:
                repairs = await auto_repair_failed_models(failed_names, queued)
                ok = [r for r in repairs if r.get("ok")]
                bad = [r for r in repairs if not r.get("ok")]
                if ok:
                    await broadcast({
                        "type": "model_url_repaired",
                        "data": {
                            "repaired": [{"filename": r["filename"], "new_url": r.get("new_url", "")} for r in ok],
                            "failed": [{"filename": r["filename"], "error": r.get("error", "")} for r in bad],
                        },
                    })
                if bad:
                    logger.warning("[Server] Live auto-repair could not fix %d model(s): %s",
                                   len(bad), ", ".join(f"{r.get('filename')} ({r.get('error')})" for r in bad))

            asyncio.create_task(_repair_live())
        except Exception as exc:
            logger.warning("[Server] Live auto-repair kickoff failed (non-fatal): %s", exc)
    # STALL RELAY REMOVED (user request 2026-11-27): no per-model stall popup.
    await broadcast({"type": "live_download", "data": data})


def _fire_listeners_for_event(event: dict[str, Any]) -> None:
    """Fire any approved listeners whose condition matches a broadcast event.

    The listener's stored response is queued as a new agent turn (a background
    task) so the AI can act on the event. Billing actions inside the response
    still require approval (guarded actions). Never raises — a listener failure
    must not break the broadcast.
    """
    try:
        from backend.agent_listeners import has_listener_for, matching_listeners
        from backend.assistant import build_debug_state

        etype = event.get("type", "")
        event_map = {
            "pod_ready": "pod_ready",
            "generation_error": "generation_error",
            "generation_done": "generation_done",
        }
        cond_event = event_map.get(etype)
        if not cond_event:
            return
        # The app snapshot reads the whole tracking file (a 1.0 s freeze on 2027-01-01), so it is
        # only built when a listener is waiting for this event.
        if not has_listener_for(cond_event):
            return
        state = build_debug_state()
        matches = matching_listeners(cond_event, state)
        if not matches:
            return
        for listener in matches:
            logger.info("[Server] Firing agent listener %s (event=%s).", listener.get("id"), cond_event)
            asyncio.create_task(_run_listener(listener, event))
    except Exception as exc:
        logger.warning("[Server] Listener evaluation failed: %s", exc)


async def _run_listener(listener: dict[str, Any], event: dict[str, Any]) -> None:
    """Run one listener's stored response as a VISIBLE AgentLoop run.

    The listener's stored response becomes the agent's goal. The loop proposes
    its plan for approval and streams progress to the UI (agent_run_started /
    agent_step_* / agent_approval_needed / agent_run_done), so the user SEES
    what the reactive agent is doing instead of an invisible one-shot turn.
    Billing actions inside the run still require approval (guarded actions).
    """
    try:
        from backend.agent_loop import start_agent_run
        response = listener.get("response") or ""
        if not response:
            return
        goal = (
            f"[EVENT TRIGGERED — listener {listener.get('id')}]\n"
            f"Event: {event.get('type')}\n"
            f"Your stored response for this event: {response}"
        )
        # Start a run with an EMPTY plan: the loop's first self-correct call
        # asks the model to assemble the plan from the goal + live state.
        # PARALLEL SESSIONS: a listener fires in the chat session that created it.
        from backend.sessions_api import known_session_ids
        known, active = known_session_ids()
        sid = str(listener.get("session_id") or "")
        if sid not in known:
            logger.warning("[Server] Listener %s has no existing chat session (saved '%s') - it fires in the active session '%s'.",
                           listener.get("id"), sid, active)
            sid = active
        with session_ctx.use(sid):
            result = await start_agent_run(goal, [], [])
        logger.info("[Server] Listener %s fired -> agent run %s (visible in the UI).",
                    listener.get("id"), result.get("run_id"))
    except Exception as exc:
        logger.warning("[Server] Listener %s run failed: %s", listener.get("id"), exc)


def _session_for_request(session_id: str, where: str) -> str:
    """The chat session an HTTP request works for. Only used at the endpoint: an empty id
    means the saved active session (logged), an unknown one is a 404."""
    from backend.sessions_api import known_session_ids
    known, active = known_session_ids()
    sid = str(session_id or "").strip()
    if not sid:
        logger.warning("[Server] %s came without a session id - using the saved active session '%s'.", where, active)
        return active
    if sid not in known:
        logger.warning("[Server] %s named session '%s', which does not exist (%d saved session(s)).", where, sid, len(known))
        raise HTTPException(status_code=404, detail=f"Session '{sid}' was not found.")
    return sid


_last_pod_choice = ""   # polls arrive every few seconds: the no-id choice is logged only when it changes


def _bind_pod_request(session_id: str, where: str) -> str:
    """Bind a pod endpoint to its chat session. An empty id means the one session with a
    live pod, else the saved active session."""
    global _last_pod_choice
    sid = str(session_id or "").strip()
    if sid:
        sid = _session_for_request(sid, where)
    else:
        live = pod_managers.live()
        if len(live) == 1:
            sid, why = live[0].session_id, "the only session with a live pod"
        else:
            from backend.sessions_api import known_session_ids
            sid, why = known_session_ids()[1], f"the saved active session ({len(live)} live pod(s))"
        if sid != _last_pod_choice:
            _last_pod_choice = sid
            logger.info("[Server] %s came without a session id - using '%s', %s.", where, sid, why)
    session_ctx.bind(sid)
    return sid


# One pod-readiness waiter per chat session (a new start / terminate replaces only its own,
# so stale loops never race - fix 2026-08-29, seen live: duplicate "COMFYUI FULLY BOOTED" lines).
_readiness = session_ctx.PerSession("main.readiness", task=lambda: None)


def cancel_readiness(why: str) -> None:
    """Cancel this session's pod-readiness waiter, if one is running."""
    task = _readiness.task
    if task and not task.done():
        task.cancel()
        logger.info("[Server] Cancelled the pod-readiness waiter of session '%s' (%s).", session_ctx.current(), why)
    _readiness.task = None


def start_readiness(coro) -> asyncio.Task:
    """Replace this session's pod-readiness waiter with a new one."""
    cancel_readiness("a new waiter is starting")
    _readiness.task = asyncio.create_task(coro)
    return _readiness.task


# ------------------------------------------------------------------ Models (request bodies)

class ModelDownload(BaseModel):
    type: str = Field(description="ComfyUI models subfolder, e.g. checkpoints / vae / loras")
    url: str
    filename: str = ""
    # Real file size in MB when known (Civitai resolve / recipe library). Powers
    # the dynamic VRAM floor and disk sizing so a small model picks the cheapest
    # GPU and a large model gets enough storage (user request 2026-08-27).
    size_mb: float = 0.0


class GpuCandidate(BaseModel):
    id: str
    label: str = ""
    cost_per_hr: float = 0.0
    # Per-cloud prices power the global cheapest-first deploy ladder.
    community_price: float = 0.0
    secure_price: float = 0.0
    # VRAM (GB) powers the backend's deploy-ladder VRAM floor so a large model
    # is never deployed to a GPU too small to run it (fix 2026-08-26).
    vram_gb: float = 0.0


class PodStartRequest(BaseModel):
    gpu_id: str
    gpu_label: str = ""
    cost_per_hr: float = 0.0
    models: list[ModelDownload] = []
    custom_nodes: list[str] = []
    container_disk_gb: int = 30
    gpu_candidates: list[GpuCandidate] = []
    # Fallback strategy when the selected GPU is sold out (fix 2026-08-27):
    #   None (default) -> only the user's pick is tried; if sold out, the app
    #                      returns "needs_choice" so the user can decide.
    #   "same_grade"   -> only GPUs with >= the selected GPU's VRAM.
    #   "cheapest_fit" -> the cheapest GPU that can run the models.
    fallback_strategy: str | None = None
    # Use the pre-built ComfyUI GHCR image (tiered boot acceleration). When
    # False, the pod uses the default base image and downloads EVERYTHING at
    # boot (the old behavior before the image existed). Default True so the
    # image is used when available (fix 2026-08-28: the stale image EXITED
    # ~2s after create; the toggle lets the user bypass it entirely).
    use_baked_image: bool = False
    session_id: str = ""


class GenerateRequest(BaseModel):
    session_id: str = ""
    workflow: str = Field(description="Filename of a workflow JSON inside workflows/")
    recipe_id: str = Field(default="", description="Optional recipe id — when set, the recipe's OWN stored graph is used instead of the workflow template")
    params: dict[str, Any] = {}
    # PER-JOB MODEL SET (generation queue, 2026-09-21): the queue worker passes
    # the job's OWN models so each queued image can use a different model set.
    # When absent, the endpoint falls back to the global queued_models (the
    # manual/legacy path).
    models: list[dict[str, Any]] | None = None
    # QUEUE PRE-VERIFIED VISIBILITY (speed fix 2026-11-24): the generation queue
    # confirms every model is visible on the pod immediately before it submits,
    # so it sets this True to skip the endpoint's duplicate presence check
    # (4 extra sequential pod calls per job).
    skip_model_presence_check: bool = False
    # REFERENCE IMAGE (user request 2026-10-02): the stored filename of a
    # reference picture to start from (img2img). The app uploads it to the pod
    # and the fresh-workflow builder references it with a LoadImage node.
    reference_image: str = ""
    # FACE REFERENCE (Stage 2, user request 2026-10-02): the stored filename of
    # a picture whose FACE is swapped onto the generated image (ReActor
    # post-process — works with any model). Separate from reference_image so a
    # job can do img2img AND a face swap, or a face swap alone on a normal
    # text2img.
    face_reference: str = ""
    # FACE IDENTITIES (user request 2026-10-02, "images with other people"): the
    # stored filenames of the REAL PEOPLE to place in the image, in face-slot
    # order. The first picture goes on the first face, the second on the second
    # face, and so on — this is how two specific real people appear together.
    # An empty list = no identities.
    face_identities: list[str] = Field(default_factory=list)
    # CONTROL REFERENCE (Stage 4, user request 2026-10-02): the stored filename
    # of a picture whose POSE the generation should follow (Krea-2 pose
    # ControlNet). "" = no pose control.
    control_reference: str = ""


# ------------------------------------------------------------------ Lifecycle failsafes

@app.on_event("startup")
async def on_startup() -> None:
    """App starting — prune one-shot AI-composed workflows so the Generation
    dropdown never shows dead entries (user mandate 2026-09-22). Recipe
    workflows are never touched. Also pruned on every /api/workflows call and
    after every successful generation."""
    from backend import loop_lag
    loop_lag.start()
    try:
        from backend.recipe_library import prune_ai_workflows
        prune_ai_workflows()
    except Exception as exc:
        logger.warning("[Server] Startup AI-workflow prune failed: %s", exc)

    # GENERAL ROUND FEEDBACK typed before it was stored is filed back from the chat history (one-time, repeat-safe).
    try:
        from backend.sessions_api import restore_general_feedback
        restore_general_feedback()
    except Exception as exc:
        logger.warning("[Server] Could not restore older general feedback: %s", exc)

    # THUMBNAIL CLEANUP (user request 2026-12-13): remove cached thumbnails whose
    # picture was deleted. Runs on a background thread so startup never waits.
    try:
        import threading as _threading
        _threading.Thread(target=_cleanup_orphan_thumbnails, name="thumb-cleanup", daemon=True).start()
        _threading.Thread(target=_startup_gallery_warmup, name="gallery-warmup", daemon=True).start()
        # Download the node-pack list now, so the first recipe list is quick.
        from backend.custom_node_registry import _fetch_manager_registry
        _threading.Thread(target=_fetch_manager_registry, name="node-registry-warmup", daemon=True).start()
    except Exception as exc:
        logger.warning("[Server] Could not start the thumbnail cleanup: %s", exc)

    # OPEN-QUESTIONS MIGRATION (user decision 2026-10-01): open questions now
    # live in their OWN file (open_questions.json), NOT inside the guidelines.
    # Move any remaining "Open questions:" blocks out of the guidelines into the
    # file and strip them (idempotent; backs the guidelines up first). Local
    # file I/O only — safe to run synchronously at startup.
    try:
        from backend.open_questions import migrate_from_guidelines
        mig = migrate_from_guidelines()
        if mig.get("migrated"):
            logger.info("[Server] Open-questions migration: moved %d question(s) out of the guidelines.", mig.get("migrated"))
    except Exception as exc:
        logger.warning("[Server] Open-questions migration failed: %s", exc)

    # BAKED-IMAGE SELF-HEAL (2026-09-22, seen live): the base image existed on
    # GHCR (ghcr.io/comfyrunpod/comfy-base:latest) but dist/image_manifest.json
    # was MISSING, so the "Use pre-built ComfyUI image" toggle silently fell
    # back to a full ComfyUI bootstrap. Re-record the image from GHCR (a
    # read-only anonymous check) so the toggle is honored again.
    # NON-BLOCKING (user mandate 2026-09-27): this makes a NETWORK call to GHCR;
    # awaiting it here delayed the app's readiness (the window could open before
    # the server finished starting). Run it in the BACKGROUND so startup never
    # waits on the network.
    async def _baked_image_self_heal() -> None:
        logger.info("[Server] Baked-image self-heal running in the BACKGROUND (startup does not wait on GHCR).")
        try:
            from backend.image_builder import ensure_base_image_recorded, image_status
            heal = await asyncio.to_thread(ensure_base_image_recorded)
            st = image_status()
            base = st.get("base") or {}
            logger.info(
                "[Server] Baked image state: enabled=%s, base image=%s, self-heal recorded=%s.",
                st.get("enabled"), base.get("image") or "(none)", heal.get("recorded"),
            )
        except Exception as exc:
            logger.warning("[Server] Baked-image startup check failed: %s", exc)

    asyncio.create_task(_baked_image_self_heal())

    try:
        from backend.ai_engines import router as _ai_router
        _nb_t = (_ai_router.active_config().get("thinking") or {})
        if (_nb_t.get("engine") or "") == "gemini_web":
            from backend.nano_banana_browser import prepare_session
            _nb_mode = _nb_t.get("model") or ""
            if _nb_mode == "nano-banana":
                _nb_mode = ""
            logger.info("[Server] Active AI is Nano Banana at startup — scheduling Gemini Web prepare.")
            asyncio.create_task(prepare_session(model_mode=_nb_mode or None, new_chat=False))
    except Exception as _nb_exc:
        logger.warning("[Server] Could not schedule Nano Banana startup prepare: %s", _nb_exc)

    # COMFYUI SOURCE MIRROR (user decision 2026-12-18): keep the private HuggingFace
    # copy of the ComfyUI source current, in the BACKGROUND (startup never waits).
    try:
        from backend import comfy_mirror
        comfy_mirror.refresh_in_background("app startup")
    except Exception as exc:
        logger.warning("[Server] ComfyUI source mirror check could not start: %s", exc)

    # FAST-BOOT NETWORK VOLUME (2026-11-29): the startup sweep deletes leftover
    # session volumes from a crashed previous session (idle cost $0.00), and the
    # idle watchdog auto-deletes the volume after the configured quiet time.
    # Both are best-effort and NEVER touch pods (AGENTS.md 5a).
    try:
        async def _fast_boot_sweep_bg() -> None:
            try:
                await runpod_manager.fast_boot_startup_sweep()
            except Exception as exc:
                logger.warning("[Server] Fast-boot startup sweep failed (%s).", exc)
        asyncio.create_task(_fast_boot_sweep_bg())
    except Exception as exc:
        logger.warning("[Server] Fast-boot startup sweep could not start (%s).", exc)
    # SESSION-OPEN MARKER (2026-12-23): a marker file left over from the previous session means that
    # session never closed cleanly (hard kill / crash) and its exit failsafe never ran - end every
    # leftover pod now, in the background (startup never waits). Then mark this session as open.
    try:
        from backend import pod_watchdog
        if pod_watchdog.previous_session_unclean():
            logger.warning(
                "[Server] The previous session did NOT close cleanly (marker file %s was still there) - "
                "its exit failsafe never ran. Terminating every leftover RunPod pod now so nothing keeps billing.",
                pod_watchdog.marker_path(),
            )
            asyncio.create_task(pod_managers.terminate_everything(reason="terminate-all: previous session did not close cleanly"))
        else:
            logger.info("[Server] Previous session closed cleanly (no session marker found).")
        pod_watchdog.write_marker()
    except Exception as exc:
        logger.warning("[Server] Session marker check failed (%s).", exc)
    try:
        async def _parked_pod_sweep_bg() -> None:
            try:
                await runpod_manager.sweep_leftover_parked_pods()
            except Exception as exc:
                logger.warning("[Server] Leftover parked-pod startup sweep failed (%s).", exc)
        asyncio.create_task(_parked_pod_sweep_bg())
    except Exception as exc:
        logger.warning("[Server] Leftover parked-pod startup sweep could not start (%s).", exc)
    # WHERE-TO-GENERATE (2026-12-15): $0-idle startup sweep for the NON-RunPod
    # providers too — stop anything this app left on Modal / Vast / RunPod
    # Serverless from a crashed previous session (each in its own try + timeout).
    try:
        from backend.providers.registry import terminate_all_configured

        async def _provider_startup_sweep() -> None:
            _sweep = await terminate_all_configured("startup orphan sweep")
            logger.info("[Server] Provider startup orphan sweep: %s", _sweep or "no configured non-RunPod provider")

        asyncio.create_task(_provider_startup_sweep())
    except Exception as exc:
        logger.warning("[Server] Provider startup orphan sweep failed (%s).", exc)
    try:
        asyncio.create_task(runpod_manager._volume_idle_watchdog())
    except Exception as exc:
        logger.warning("[Server] Volume idle watchdog could not start (%s).", exc)
    try:
        from backend.resource_monitor import start_resource_monitor

        def _get_resource_activity() -> str:
            parts: list[str] = []
            try:
                pod_ids = [m.state.pod_id for m in pod_managers.live() if m.state.pod_id]
                parts.append(f"pod={','.join(pod_ids) or 'none'}")
            except Exception:
                pass
            try:
                from backend.generation_queue import generation_queue
                jobs = generation_queue.list_jobs()
                active = sum(1 for j in jobs if j.get("status") in ("pending", "preparing", "generating"))
                parts.append(f"queue={active}/{len(jobs)}")
            except Exception:
                pass
            return ", ".join(parts)

        start_resource_monitor(_get_resource_activity)
    except Exception as exc:
        logger.warning("[Server] Resource monitor could not start (%s).", exc)
        logger.info("[Server] Fast-boot volume idle watchdog started (default timeout 60 min).")
    except Exception as exc:
        logger.warning("[Server] Fast-boot volume idle watchdog could not start (%s).", exc)
    try:
        asyncio.create_task(runpod_manager._parked_idle_watchdog())
        logger.info("[Server] Parked-pod idle watchdog started.")
    except Exception as exc:
        logger.warning("[Server] Parked-pod idle watchdog could not start (%s).", exc)

    # MODEL-KNOWLEDGE CATCH-UP SWEEP (user-approved plan 2026-09-23): any
    # library model that still has no auto-knowledge (its earlier enrichment
    # failed transiently) gets a quiet background retry. Throttled and
    # non-blocking — startup NEVER waits on Civitai.
    try:
        from backend.main import _enrich_missing_knowledge_task  # module-level, defined below
        asyncio.create_task(_enrich_missing_knowledge_task())
    except Exception as exc:
        logger.warning("[Server] Model-knowledge sweep could not start: %s", exc)

    # TIME-LOCK (user mandate 2026-10-02, Mods_to_make.md line 9): pre-warm the
    # time cache and start the watchdog that unlocks at 6:00pm and, at 9:00pm,
    # locks the app AND terminates every pod on the account.
    try:
        from backend import time_lock
        if not time_lock.LOCK_ENABLED:
            logger.info("[Server] Time-lock disabled (LOCK_ENABLED=False) - watchdog not started.")
        else:
            st = await time_lock.status(force=True)
            logger.info(
                "[Server] Time-lock: %s (source=%s, window=%s).",
                "LOCKED" if st.get("locked") else "unlocked", st.get("source"), st.get("window"),
            )
            # closing=True: the lock keeps new launches refused after the deletes.
            asyncio.create_task(time_lock.watchdog(lambda why: pod_managers.terminate_everything(why, closing=True)))
    except Exception as exc:
        logger.warning("[Server] Time-lock watchdog could not start: %s", exc)


@app.on_event("shutdown")
async def on_shutdown() -> None:
    """Server shutting down — kill any live pod so idle cost is $0.00, cancel
    any in-flight agent runs, and back up the user's live data files so a
    lost/corrupt file never costs them their library."""
    try:
        from backend.resource_monitor import stop_resource_monitor
        stop_resource_monitor()
    except Exception:
        pass
    # Stop whatever could still launch or drive a pod BEFORE deleting them. Bounded so it
    # cannot eat the delete time.
    try:
        from backend.agent_loop import cancel_all_runs
        from backend.generation_queue import generation_queue

        async def _cancel_work() -> None:
            await asyncio.gather(generation_queue.stop_workers(5.0), cancel_all_runs())

        stopper = asyncio.create_task(_cancel_work())
        done, _ = await asyncio.wait({stopper}, timeout=5.0)
        if done:
            stopper.result()
        else:
            logger.warning("[Server] Agent runs / queue worker did not stop within 5 s - deleting the pods now.")
    except Exception as exc:
        logger.warning("[Server] Could not cancel in-flight agent runs / queue worker on shutdown: %s", exc)
    logger.info("[Server] Shutdown event: firing pod termination failsafe (ALL pods on the account)...")
    try:
        result = await asyncio.wait_for(pod_managers.terminate_everything(reason="server shutdown", closing=True), timeout=25.0)
        logger.info("[Server] Shutdown terminate-all result: %s", result)
        if isinstance(result, dict) and result.get("ok"):
            from backend import pod_watchdog
            pod_watchdog.clear_marker()
    except Exception as exc:
        logger.error("[Server] Shutdown failsafe terminate FAILED: %s — check the RunPod console manually!", exc)
    try:
        parked_res = await asyncio.wait_for(runpod_manager.terminate_all_parked_pods(reason="app shutdown"), timeout=20.0)
        if parked_res.get("terminated") or parked_res.get("failed"):
            logger.info("[Server] Shutdown parked-pod terminate-all result: %s", parked_res)
    except Exception as exc:
        logger.error("[Server] Shutdown parked-pod terminate-all FAILED: %s", exc)
    try:
        from backend.nano_banana_browser import close_nano_banana_browser
        close_nano_banana_browser()
    except Exception as exc:
        logger.warning("[Server] Could not close Nano Banana browser on shutdown: %s", exc)
    try:
        from backend.audio_mute import force_unmute_agy
        force_unmute_agy()
    except Exception as exc:
        logger.warning("[Server] Could not force-unmute Antigravity audio on shutdown: %s", exc)
    # GENERATION QUEUE (2026-09-21): the queue is in-memory and dies with the
    # app (pods are ephemeral — a restart starts fresh). Log any jobs that were
    # lost so the user knows what did not run.
    try:
        from backend.generation_queue import generation_queue
        lost = [j for j in generation_queue.list_jobs() if j.get("status") in ("pending", "preparing", "generating")]
        if lost:
            logger.warning(
                "[Server] Shutdown: %d queued generation job(s) were NOT run (the queue is in-memory and resets on restart): %s",
                len(lost), ", ".join(j.get("job_id", "?") for j in lost),
            )
    except Exception as exc:
        logger.warning("[Server] Could not log queued jobs on shutdown: %s", exc)
    try:
        from backend.data_backup import backup_data_files
        backup_data_files()
    except Exception as exc:
        logger.warning("[Server] Data backup on shutdown failed: %s", exc)
    # POD-SIDE LOG ARCHIVE (2026-09-01, user mandate): stop the background
    # archive poller cleanly so the in-memory task doesn't survive the
    # server. The per-pod folder on disk is already written, so this is
    # just cleanup. See backend/pod_logs_archive.py.
    try:
        from backend.pod_logs_archive import stop_all as _archive_stop_all
        await _archive_stop_all()
    except Exception as exc:
        logger.warning("[Server] Pod-side log archive stop_all on shutdown failed: %s", exc)


# ------------------------------------------------------------------ Static frontend + outputs

@app.get("/")
async def index() -> FileResponse:
    # NO STALE SCREENS (2026-12-17, seen live: after a rebuild the app kept running
    # the OLD index.html/app.js because no Cache-Control was sent and WebView2 used
    # its own heuristic cache). "no-cache" = always re-check; unchanged files answer
    # 304, so this costs almost nothing.
    return FileResponse(FRONTEND_DIR / "index.html", headers={"Cache-Control": "no-cache"})


class _FrontendStaticFiles(StaticFiles):
    """Serves /static (app.js, style.css...) with Cache-Control: no-cache so a rebuilt
    exe's screen files are always picked up (see index() above)."""

    async def get_response(self, path: str, scope):  # type: ignore[override]
        response = await super().get_response(path, scope)
        try:
            response.headers["Cache-Control"] = "no-cache"
        except Exception:
            pass
        return response


app.mount("/static", _FrontendStaticFiles(directory=str(FRONTEND_DIR)), name="static")
class _OutputsStaticFiles(StaticFiles):
    """Serves /outputs with a one-year browser cache when the URL carries a
    non-zero ?v=<mtime> stamp (the stamp changes whenever the picture does, so a
    cached copy can never be stale). URLs without the stamp keep the default."""

    async def get_response(self, path: str, scope):  # type: ignore[override]
        try:
            response = await super().get_response(path, scope)
            _missing = response.status_code == 404
        except StarletteHTTPException as _exc:
            if _exc.status_code != 404:
                raise
            response, _missing = None, True
        if _missing:
            # a shot clip that the film code moved into films/<group>/shots/ is still reachable by its old name
            try:
                from backend.film_store import find_moved_file
                _moved = find_moved_file(path)
                if _moved:
                    return FileResponse(_moved)
            except Exception:
                pass
            if response is None:
                raise StarletteHTTPException(status_code=404)
        try:
            from urllib.parse import parse_qs
            v = (parse_qs((scope.get("query_string") or b"").decode("latin-1")).get("v") or [""])[0]
            if v and v != "0" and response.status_code == 200:
                response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        except Exception:
            pass
        return response


app.mount("/outputs", _OutputsStaticFiles(directory=str(OUTPUT_DIR)), name="outputs")
# Recipe SOURCE images (user mandate 2026-08-28): the imported image/video each
# recipe came from, served so the recipe detail/edit view can display it.
try:
    from backend.recipe_library import _sources_dir
    app.mount("/recipe_sources", StaticFiles(directory=str(_sources_dir())), name="recipe_sources")
except Exception as exc:
    logger.warning("[Server] Could not mount /recipe_sources: %s", exc)

# ------------------------------------------------------------------ Reports (Reports_to_make.md)
# ATTACHED SCREENSHOTS (2026-11-24): served straight from the data store's
# `reports/` folder so the Reports panel can show thumbnails and open the full
# image. The folder is created (and the report file seeded) before the mount.
try:
    reports_store.ensure_store()
    app.mount("/reports", StaticFiles(directory=str(reports_store.reports_dir())), name="reports")
except Exception as exc:
    logger.warning("[Server] Could not set up the Reports folder: %s", exc)


@app.get("/api/reports")
def api_reports_list() -> dict[str, Any]:
    """Every report filed from the Reports panel, newest first."""
    result = reports_store.list_reports()
    logger.info(
        "[Server] Reports panel asked for the report list: %d report(s) read from %s.",
        result.get("count", 0), result.get("file"),
    )
    return result


@app.post("/api/reports")
def api_reports_create(payload: dict[str, Any]) -> dict[str, Any]:
    """Append one new report (Status: OPEN) to the reports file."""
    result = reports_store.append_report(payload or {})
    if not result.get("ok"):
        logger.warning("[Server] A new report could not be filed: %s", result.get("reason"))
        raise HTTPException(status_code=400, detail=result.get("reason") or "could not file the report")
    logger.info("[Server] A new report was filed from the Reports panel.")
    return result


@app.post("/api/reports/update")
def api_reports_update(payload: dict[str, Any]) -> dict[str, Any]:
    """Edit ONE existing report (by heading); omitted fields are preserved."""
    result = reports_store.update_report(payload or {})
    if not result.get("ok"):
        logger.warning("[Server] A report could not be updated: %s", result.get("reason"))
        status = 404 if result.get("reason") == "report-not-found" else 400
        raise HTTPException(status_code=status, detail=result.get("reason") or "could not update the report")
    logger.info("[Server] A report was updated from the Reports panel.")
    return result


@app.post("/api/reports/delete")
def api_reports_delete(payload: dict[str, Any]) -> dict[str, Any]:
    """Delete ONE report block (by heading)."""
    result = reports_store.delete_report(payload or {})
    if not result.get("ok"):
        logger.warning("[Server] A report could not be deleted: %s", result.get("reason"))
        status = 404 if result.get("reason") == "report-not-found" else 400
        raise HTTPException(status_code=status, detail=result.get("reason") or "could not delete the report")
    logger.info("[Server] A report was deleted from the Reports panel.")
    return result


@app.post("/api/reports/screenshot")
def api_reports_screenshot(payload: dict[str, Any]) -> dict[str, Any]:
    """Save one attached screenshot (base64) into the store's reports/ folder."""
    payload = payload or {}
    result = reports_store.save_screenshot(
        filename=payload.get("filename"),
        mime=payload.get("mime"),
        data_b64=payload.get("data"),
    )
    if not result.get("ok"):
        logger.warning("[Server] A report screenshot was rejected: %s", result.get("reason"))
        raise HTTPException(status_code=400, detail=result.get("reason") or "could not save the screenshot")
    return result


# ------------------------------------------------------------------ Pod endpoints

def _provider_clouds_for(provider_key: str) -> tuple[str, ...]:
    return {
        "modal": ("MODAL",),
        "runpod_serverless": ("RUNPOD_SERVERLESS",),
        "vast": ("VAST",),
    }.get(str(provider_key or "").strip().lower(), ("COMMUNITY", "SECURE"))


@app.get("/api/gpus")
async def get_gpus(provider: str = "") -> list[dict[str, Any]]:
    from backend.providers import registry
    prov = str(provider or "").strip().lower() or registry.get_selected()
    logger.info("[Server] Dashboard requested the GPU catalog (provider=%s).", prov)
    gpus = await runpod_manager.list_gpu_types(provider=prov)
    clouds = _provider_clouds_for(prov)
    default_cloud = clouds[0]
    try:
        from backend.gpu_preferences import blacklisted_pairs, prune_unknown
        from backend.gpu_cooldowns import active as _cd_active, prune_unknown as _cd_prune
        from backend.gpu_stats import (
            pair_score, score_label, expected_session_seconds, expected_cost_usd, corrected_score,
        )
        valid_ids = [g.get("id", "") for g in gpus if g.get("id")]
        prune_unknown(valid_ids, clouds=clouds)
        _cd_prune(valid_ids, clouds=clouds)
        blacks = blacklisted_pairs()
        _cd = _cd_active()
        for g in gpus:
            gid = g.get("id", "")
            g_clouds = list(g.get("clouds") or clouds)
            g["clouds"] = g_clouds
            g["provider"] = str(g.get("provider") or prov)
            if prov == "modal":
                best_cloud = "MODAL"
                best_price = float(g.get("cost_per_hr") or 0.0)
            else:
                cp = float(g.get("community_price") or 0.0)
                sp = float(g.get("secure_price") or 0.0)
                if cp and (not sp or cp <= sp):
                    best_cloud, best_price = "COMMUNITY", cp
                else:
                    best_cloud, best_price = ("SECURE" if sp else default_cloud), (sp or float(g.get("cost_per_hr") or 0.0))
            g["blacklisted_clouds"] = sorted({k.split("|", 1)[1] for k in blacks if k.split("|", 1)[0] == gid and k.split("|", 1)[1] in g_clouds})
            _r = pair_score(gid, best_cloud)
            exp1 = expected_session_seconds(gid, best_cloud, media="image", queue_size=1)
            exp5 = expected_session_seconds(gid, best_cloud, media="image", queue_size=5)
            g["success_ratio"] = round(_r, 3)
            g["score_label"] = score_label(_r)
            g["avg_boot_s"] = exp1["boot_s"]
            g["avg_first_image_s"] = exp1["first_s"]
            g["avg_extra_image_s"] = exp1["extra_s"]
            g["est_cost_1_img"] = round(expected_cost_usd(gid, best_cloud, best_price, media="image", queue_size=1), 4) if best_price else None
            g["est_cost_5_img"] = round(expected_cost_usd(gid, best_cloud, best_price, media="image", queue_size=5), 4) if best_price else None
            g["corrected_score"] = round(corrected_score(gid, best_cloud, best_price, media="image", queue_size=1), 4)
            g["cooldowns"] = {
                k.split("|", 1)[1]: round(v)
                for k, v in _cd.items()
                if k.split("|", 1)[0] == gid and "|" in k and k.split("|", 1)[1] in g_clouds
            }
    except Exception as exc:
        logger.warning("[Server] Could not annotate the GPU catalog with preferences (%s) — serving the plain catalog.", exc)
    return gpus


class GpuPreferenceRequest(BaseModel):
    action: str  # blacklist | unblacklist | set_threshold | set_max_price | set_explore_new_gpus
    gpu_id: str = ""
    cloud: str = ""  # required for blacklist / unblacklist
    label: str = ""
    reason: str = ""
    value: float = 0.0  # set_threshold: boot-failure seconds; set_max_price: $/hr
    media: str = "image"  # set_max_price: which cap to set ("image" or "video")
    provider: str = ""  # optional compute provider (defaults to active provider)
    enabled: bool = False  # set_explore_new_gpus: toggle state


def _describe_submit_error(exc: BaseException) -> str:
    """Readable reason for a failed /prompt submission (2026-12-20): str() of a
    timeout/dropped-connection error is EMPTY, which produced the useless
    'ComfyUI rejected the workflow:' message. Fall back to type + repr + HTTP status."""
    txt = str(exc).strip()
    if txt:
        return txt
    resp = getattr(exc, "response", None)
    status = getattr(resp, "status_code", None)
    body = ""
    try:
        body = (resp.text or "")[:300] if resp is not None else ""
    except Exception:
        body = ""
    extra = f" HTTP {status}, body: {body!r}." if status else ""
    return (f"{type(exc).__name__} with no message (repr {exc!r}).{extra} This usually means the pod did not "
            f"answer the workflow submission in time or the connection dropped - check the pod and try again.")


@app.get("/api/gpu/preferences")
async def get_gpu_preferences(provider: str = "") -> dict[str, Any]:
    """The user's GPU blacklist + boot-failure threshold + provider-scoped price caps (USER-ONLY)."""
    from backend.providers import registry
    from backend.gpu_preferences import load as load_prefs, boot_failure_threshold_s, boot_failure_threshold_video_s, max_price_hr, explore_new_gpus, auto_retry_failed_boots
    prov = str(provider or "").strip().lower() or registry.get_selected()
    data = load_prefs()
    logger.info("[Server] GPU preferences requested (provider=%s): %d blacklisted pair(s).",
                prov, len(data.get("blacklist", {})))
    img_cap = max_price_hr("image", provider=prov)
    vid_cap = max_price_hr("video", provider=prov)
    return {
        "provider": prov,
        "clouds": list(_provider_clouds_for(prov)),
        "blacklist": data.get("blacklist", {}),
        "boot_failure_threshold_s": boot_failure_threshold_s(),
        "boot_failure_threshold_video_s": boot_failure_threshold_video_s(),
        "max_price_hr_image": img_cap,
        "max_price_hr_video": vid_cap,
        "max_price_hr": img_cap,
        "explore_new_gpus": explore_new_gpus(),
        "auto_retry_failed_boots": auto_retry_failed_boots(),
    }


@app.post("/api/gpu/preferences")
async def set_gpu_preference(req: GpuPreferenceRequest) -> dict[str, Any]:
    """Update the user's GPU blacklist / boot-failure threshold. USER-ONLY."""
    from backend import gpu_preferences as gp
    from backend.providers import registry
    prov = str(req.provider or "").strip().lower() or registry.get_selected()
    action = str(req.action or "").strip().lower()
    if action == "blacklist":
        result = gp.add_blacklist(req.gpu_id, req.cloud, label=req.label, reason=req.reason)
    elif action == "unblacklist":
        result = gp.remove_blacklist(req.gpu_id, req.cloud)
    elif action == "set_threshold":
        result = gp.set_boot_failure_threshold_s(req.value or 180.0)
    elif action == "set_threshold_video":
        result = gp.set_boot_failure_threshold_video_s(req.value or 300.0)
    elif action == "set_max_price":
        result = gp.set_max_price_hr(req.value or 0.0, media=req.media, provider=prov)
    elif action == "set_explore_new_gpus":
        result = gp.set_explore_new_gpus(bool(req.enabled or req.value))
    elif action == "set_auto_retry_failed_boots":
        result = gp.set_auto_retry_failed_boots(bool(req.enabled or req.value))
    else:
        result = {"ok": False, "error": f"Unknown action '{req.action}' (use blacklist/unblacklist/set_threshold/set_max_price)."}
    if result.get("ok"):
        logger.info("[Server] GPU preference updated (%s): %s %s %s", prov, action, req.gpu_id, req.cloud or "")
    else:
        logger.warning("[Server] GPU preference update FAILED: %s (%s %s): %s",
                       action, req.gpu_id, req.cloud or "", result.get("error"))
    return result


@app.get("/api/gpu/stats")
async def get_gpu_stats(media: str = "image") -> dict[str, Any]:
    """Per GPU+cloud reliability & speed/cost numbers for ALL providers."""
    from backend.gpu_stats import summary
    _media = "video" if str(media or "").strip().lower() == "video" else "image"
    price_lookup: dict[Any, float] = {}
    try:
        from backend.providers.modal_provider import list_gpu_types as _modal_gpus
        for g in _modal_gpus():
            price_lookup[(g["id"], "MODAL")] = float(g.get("cost_per_hr") or 0.0)
            price_lookup.setdefault(g["id"], float(g.get("cost_per_hr") or 0.0))
    except Exception:
        pass
    try:
        from backend.runpod_manager import FALLBACK_GPU_CATALOG
        for g in FALLBACK_GPU_CATALOG:
            gid = g.get("id", "")
            if g.get("community_price"):
                price_lookup[(gid, "COMMUNITY")] = float(g["community_price"])
            if g.get("secure_price"):
                price_lookup[(gid, "SECURE")] = float(g["secure_price"])
            if g.get("cost_per_hr"):
                price_lookup.setdefault(gid, float(g["cost_per_hr"]))
    except Exception:
        pass
    try:
        rp_gpus = await runpod_manager.list_gpu_types(provider="runpod_pod")
        for g in rp_gpus:
            gid = g.get("id", "")
            if g.get("community_price"):
                price_lookup[(gid, "COMMUNITY")] = float(g["community_price"])
            if g.get("secure_price"):
                price_lookup[(gid, "SECURE")] = float(g["secure_price"])
            if g.get("cost_per_hr"):
                price_lookup.setdefault(gid, float(g["cost_per_hr"]))
    except Exception:
        pass
    rows = summary(price_lookup=price_lookup, media=_media)
    # AVERAGE DOWNLOAD SPEED per pair (2026-12-19, display only).
    try:
        from backend.gpu_stats import avg_download_mbs, load as _gs_load
        _gs = _gs_load()
        for r in rows:
            r["avg_download_mbs"] = avg_download_mbs(str(r.get("gpu_id", "")), str(r.get("cloud", "")), _gs)
    except Exception as exc:
        logger.warning("[Server] Could not merge download speeds into GPU stats (%s).", exc)
    try:
        from backend.gpu_cooldowns import active as _cd_active
        _cd = _cd_active()
        for r in rows:
            r["cooldown_remaining_s"] = round(_cd.get(f"{r.get('gpu_id', '')}|{r.get('cloud', '')}", 0.0))
    except Exception as exc:
        logger.warning("[Server] Could not merge cooldowns into GPU stats (%s) — stats without cooldown info.", exc)
    logger.info("[Server] GPU reliability stats requested: %d pair(s) tracked.", len(rows))
    return {"pairs": rows}


@app.get("/api/gpu/launch-order")
async def get_gpu_launch_order() -> dict[str, Any]:
    """The GPU launch-order report for the generation card's GPU button
    (Mods_to_make.md line 5, 2026-09-28): the EXACT ladder the app iterated on
    the most recent launch, plus EVERY GPU the app sees ranked by the corrected
    score (the order it SHOULD have selected in). READ-ONLY."""
    from backend.runpod_manager import runpod_manager
    report = await runpod_manager.launch_order_report()
    logger.info(
        "[Server] GPU launch-order report requested: %d attempt(s) recorded, %d GPU(s) ranked.",
        len(report.get("attempt_order") or []), len(report.get("ranked") or []),
    )
    return report


@app.post("/api/gpu/stats/reset")
async def reset_gpu_stats() -> dict[str, Any]:
    """Reset ALL GPU performance data (reliability stats + cooldowns) so the app
    starts fresh (user request 2026-09-27). USER-ONLY — the AI can never call
    this. Both files are backed up first; every GPU then scores the neutral
    ratio 1.0, so auto-selection falls back to cheapest-first exploration."""
    from backend.gpu_stats import reset as reset_stats
    from backend.gpu_cooldowns import reset as reset_cooldowns
    stats_res = reset_stats()
    cd_res = reset_cooldowns()
    logger.warning(
        "[Server] GPU performance data RESET by the user (stats backup: %s; cooldowns backup: %s).",
        stats_res.get("backup") or "none", cd_res.get("backup") or "none",
    )
    return {"ok": True, "stats_backup": stats_res.get("backup", ""), "cooldowns_backup": cd_res.get("backup", "")}


class GpuPairRequest(BaseModel):
    gpu_id: str
    cloud: str  # COMMUNITY | SECURE


@app.post("/api/gpu/stats/reset-pair")
async def reset_gpu_stats_pair(req: GpuPairRequest) -> dict[str, Any]:
    """Reset ONE (GPU + cloud) pair's reliability stats (user request 2026-09-28,
    Mods_to_make.md line 11). USER-ONLY — the AI can never call this."""
    from backend.gpu_stats import reset_pair
    result = reset_pair(req.gpu_id, req.cloud)
    logger.warning("[Server] GPU reliability stats reset for %s on %s (user action).", req.gpu_id, req.cloud)
    return result


class GpuCooldownClearRequest(BaseModel):
    gpu_id: str
    cloud: str  # COMMUNITY | SECURE


@app.post("/api/gpu/cooldowns/clear")
async def clear_gpu_cooldown(req: GpuCooldownClearRequest) -> dict[str, Any]:
    """Clear one pair's automatic boot-failure cooldown (USER-ONLY — the AI can
    never call this; it has no GPU control, user mandate 2026-08-31)."""
    from backend.gpu_cooldowns import clear
    result = clear(req.gpu_id, req.cloud)
    if result.get("ok"):
        logger.info("[Server] GPU cooldown cleared: %s on %s (user action).", req.gpu_id, req.cloud)
    else:
        logger.warning("[Server] GPU cooldown clear FAILED: %s (%s on %s).",
                       result.get("error"), req.gpu_id, req.cloud)
    return result


class GpuCooldownSetRequest(BaseModel):
    gpu_id: str
    cloud: str  # COMMUNITY | SECURE
    hours: float  # manual cooldown length in hours (clamped 1 min .. 24 h)


@app.post("/api/gpu/cooldowns/set")
async def set_gpu_cooldown(req: GpuCooldownSetRequest) -> dict[str, Any]:
    """Set a MANUAL cooldown on one pair (user request 2026-09-28, Mods_to_make.md
    line 13). USER-ONLY — the AI can never call this."""
    from backend.gpu_cooldowns import set_manual
    result = set_manual(req.gpu_id, req.cloud, float(req.hours) * 3600.0)
    logger.warning("[Server] Manual GPU cooldown set for %s on %s: %.2f h (user action).",
                   req.gpu_id, req.cloud, req.hours)
    return result


@app.get("/api/pod/status")
async def pod_status(session_id: str = "") -> dict[str, Any]:
    _bind_pod_request(session_id, "GET /api/pod/status")
    return runpod_manager.state.to_dict()


@app.get("/api/pod/live")
async def pod_live() -> dict[str, Any]:
    """Every session's live pod (tray, app exit). Needs no session."""
    pods = [{"session_id": m.session_id, **m.state.to_dict()} for m in pod_managers.live()]
    return {"count": len(pods), "pods": pods}


@app.get("/api/pre-build-state")
async def pre_build_state() -> dict[str, Any]:
    """Fast, read-only local snapshot used by scripts/pre_build_check.py."""
    pod_info: dict[str, Any] = {"active": False, "status": "idle", "pod_id": None, "gpu": None}
    try:
        live = pod_managers.live()   # any session with a pod counts
        if live:
            st = live[0].state.to_dict()
            pod_info = {
                "active": True,
                "status": str(st.get("status") or "idle").lower(),
                "pod_id": st.get("pod_id") or None,
                "gpu": st.get("gpu") or st.get("gpu_name") or None,
            }
    except Exception as exc:
        logger.debug("[PreBuild] pod state lookup failed: %s", exc)

    parked_info: dict[str, Any] = {"count": 0, "ids": []}
    try:
        parked_data = runpod_manager.get_parked_status()
        parked_list = parked_data.get("parked") or parked_data.get("pods") or []
        ids = [str(p.get("pod_id") or p.get("id")) for p in parked_list if isinstance(p, dict) and (p.get("pod_id") or p.get("id"))]
        parked_info = {"count": len(ids), "ids": ids}
    except Exception as exc:
        logger.debug("[PreBuild] parked pods lookup failed: %s", exc)

    queue_info: dict[str, Any] = {"active": 0, "pending": 0, "running_job": None}
    try:
        from backend.generation_queue import generation_queue
        jobs = generation_queue.list_jobs(session_ctx.current()) or []
        active_jobs = [j for j in jobs if str(j.get("status") or "").lower() in ("running", "preparing", "generating")]
        pending_jobs = [j for j in jobs if str(j.get("status") or "").lower() == "pending"]
        running_job = None
        if active_jobs:
            running_job = str(active_jobs[0].get("name") or active_jobs[0].get("id") or "active job")
        queue_info = {
            "active": len(active_jobs),
            "pending": len(pending_jobs),
            "running_job": running_job,
        }
    except Exception as exc:
        logger.debug("[PreBuild] queue lookup failed: %s", exc)

    nb_info: dict[str, Any] = {"active": False, "detail": None}
    try:
        from backend.nano_banana_browser import get_status as nb_get_status
        nb = await nb_get_status(force=False)
        nb_active = bool(nb.get("busy") or nb.get("generating") or nb.get("active"))
        nb_info = {
            "active": nb_active,
            "detail": str(nb.get("detail") or nb.get("status") or "") or None,
        }
    except Exception as exc:
        logger.debug("[PreBuild] nano_banana lookup failed: %s", exc)

    training_info: dict[str, Any] = {"active": False, "detail": None}
    try:
        from backend.lora_training import get_runs
        runs = get_runs() or []
        active_runs = [
            r for r in runs
            if str(r.get("status") or "").lower() not in ("done", "completed", "failed", "cancelled", "error", "idle", "")
        ]
        if active_runs:
            r0 = active_runs[0]
            training_info = {
                "active": True,
                "detail": str(r0.get("name") or r0.get("status") or "LoRA training"),
            }
    except Exception as exc:
        logger.debug("[PreBuild] lora_training lookup failed: %s", exc)

    agent_info: dict[str, Any] = {"active": False, "active_runs": 0, "detail": None}
    try:
        from backend.agent_loop import list_sessions
        sessions = list_sessions() or []
        active_sessions = [
            s for s in sessions
            if str(s.get("status") or "").lower() not in ("done", "completed", "failed", "cancelled", "error", "")
        ]
        if active_sessions:
            agent_info = {
                "active": True,
                "active_runs": len(active_sessions),
                "detail": str(active_sessions[0].get("goal") or active_sessions[0].get("status") or "AI/agent run"),
            }
    except Exception as exc:
        logger.debug("[PreBuild] agent_loop lookup failed: %s", exc)

    xfer_info: dict[str, Any] = {"active": False, "detail": None}
    try:
        if pod_info["status"] in ("downloading", "setup", "booting"):
            xfer_info = {"active": True, "detail": f"pod {pod_info['status']}"}
    except Exception as exc:
        logger.debug("[PreBuild] uploads_downloads lookup failed: %s", exc)

    return {
        "pod": pod_info,
        "parked_pods": parked_info,
        "queue": queue_info,
        "nano_banana": nb_info,
        "lora_training": training_info,
        "agent_or_ai": agent_info,
        "uploads_downloads": xfer_info,
    }


def _session_debug_state(sid: str) -> dict[str, Any]:
    """One chat session's live run and reply state (read-only, no message or prompt text)."""
    from backend import agent_loop
    from backend.assistant import A
    extras = A.peek(sid, "last_plan_extras") or {}
    error = A.peek(sid, "last_generation_error") or (0, "")
    return {
        "id": sid,
        "active_run_id": agent_loop.S.peek(sid, "active_run_id") or "",
        "workflow_id": agent_loop.S.peek(sid, "server_workflow_id") or "",
        "recipe": agent_loop.S.peek(sid, "server_selected_recipe") or "",
        "expected_queue_size": agent_loop.S.peek(sid, "server_expected_queue_size"),
        "runs": [{"run_id": r.get("run_id"), "status": r.get("status"), "step_index": r.get("step_index")}
                 for r in agent_loop.list_sessions() if r.get("session_id") == sid],
        "conversation_id": A.peek(sid, "active_conversation_id") or "",
        "thinking_entries": len(A.peek(sid, "thinking_history") or []),
        "last_plan_extras": sorted(extras),
        "last_generation_error": error[1],
    }


@app.get("/api/debug/state")
async def debug_state(session_id: str = "") -> dict[str, Any]:
    """Secret-free live snapshot of the whole app for diagnostics.

    Contains: pod state, ComfyUI readiness, workflows, outputs, and the last
    50 log lines. No API keys ever (only configured yes/no flags) — AGENTS.md
    Section 15. The built-in assistant reads the same snapshot.
    """
    from backend.assistant import build_debug_state

    if session_id.strip():
        sid = _session_for_request(session_id, "GET /api/debug/state")
        with session_ctx.use(sid):
            snap = build_debug_state()
        snap["session"] = _session_debug_state(sid)
    else:
        snap = build_debug_state()
    logger.info(
        "[Server] Debug state requested: pod status=%s, comfy_ready=%s, %d recent log line(s).",
        snap["pod"]["status"], snap["comfy_ready"], len(snap["recent_logs"]),
    )
    return snap


@app.get("/api/account")
async def get_account() -> dict[str, Any]:
    """RunPod account credit balance, shown in the dashboard top bar."""
    try:
        return await runpod_manager.get_account()
    except Exception as exc:
        logger.warning("[Server] Could not fetch account balance: %s", exc)
        return {"balance": None, "error": str(exc)}


@app.get("/api/runpod/pods")
async def runpod_pods() -> dict[str, Any]:
    """List EVERY pod on the user's RunPod account (READ-ONLY scan).

    USER MANDATE 2026-09-24 (Mods_to_make.md line 19): the homepage shows any
    stray pod still running on the account (e.g. left behind by an app crash)
    so the user can stop its billing without opening the RunPod console.
    Money is read-only: this lists pods; the explicit Terminate button uses
    the app's existing DELETE route below.
    """
    try:
        return await runpod_manager.list_all_pods()
    except Exception as exc:
        logger.warning("[Server] Pod scan failed: %s", exc)
        return {"ok": False, "pods": [], "error": str(exc)}


class ForeignPodTerminateRequest(BaseModel):
    pod_id: str = Field(description="The RunPod pod id to terminate")


@app.post("/api/runpod/pods/terminate")
async def runpod_pod_terminate(req: ForeignPodTerminateRequest) -> dict[str, Any]:
    """Terminate ONE pod by id (homepage stray-pod scanner's Terminate button).

    USER MANDATE 2026-09-24 (Mods_to_make.md line 19): stops billing on a pod
    the app no longer owns. Refuses the CURRENT session pod (that has its own
    path with state cleanup) and never touches billing/funds (money read-only).
    """
    logger.info("[Server] Foreign-pod termination requested for %s (stray-pod scanner).", req.pod_id)
    result = await runpod_manager.terminate_foreign_pod(req.pod_id)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error", "Termination failed."))
    return result


@app.post("/api/pod/start")
async def pod_start(req: PodStartRequest, _is_auto_retry: bool = False) -> dict[str, Any]:
    missing = missing_secrets()
    if missing:
        raise HTTPException(status_code=400, detail=f"Missing configuration: {', '.join(missing)}. Copy .env.example to .env and fill it in.")
    _bind_pod_request(req.session_id, "POST /api/pod/start")
    record_session_launch(session_ctx.current(), "manual", req, is_auto_retry=_is_auto_retry)
    logger.info("[Server] Pod start requested: gpu=%s, %d model(s), %d custom node(s).", req.gpu_label or req.gpu_id, len(req.models), len(req.custom_nodes))

    # 0-MODEL GUARD (fix 2026-08-27, seen live): the AI once launched a pod with
    # 0 queued models — it cleared the model list, then launched, then generate
    # failed with "Pod is not running (status: starting)" and the pod billed
    # $0.12 for nothing. A pod with no models can NEVER generate an image, so
    # refuse to launch it here (before any money is spent).
    if not req.models:
        logger.error("[Server] REFUSING to launch a pod with 0 queued models (gpu=%s) — a pod with no models cannot generate. Nothing was created and nothing is billed.", req.gpu_label or req.gpu_id)
        raise HTTPException(status_code=409, detail="No models are queued. Add at least one model (e.g. via propose_combos → add_model) before launching a pod — a pod with no models cannot generate an image.")

    # PRE-LAUNCH URL VALIDATION (2026-09-21, user mandate): HEAD-check every
    # queued model URL BEFORE creating the pod. A dead URL (HTTP 404 — removed
    # model or an AI-invented link) is auto-repaired (search + verify + save to
    # the recipe library). If a model has NO working URL and cannot be repaired,
    # refuse to launch — never burn a pod session (and money) on a dead URL.
    try:
        from backend.url_repair import preflight_validate_models
        preflight = await preflight_validate_models([m.model_dump() for m in req.models])
        if preflight.get("dead"):
            # USER MANDATE (2026-09-21): a model with a bad URL is NEVER blocked
            # and NEVER hidden — the app CORRECTS the URL when it can, and when
            # it cannot, it warns loudly and continues (the user decides). The
            # original URL was restored by the repair flow, so the model stays
            # usable; the bootstrap skips a failed download and the generate
            # pre-check reports it if the workflow needs it.
            names = ", ".join(f"{d.get('filename')} ({d.get('error')})" for d in preflight["dead"])
            logger.error(
                "[Server] WARNING: %d model(s) have no working download URL and could not be auto-repaired: %s. "
                "Launching anyway — the model(s) will be missing on the pod; fix the URL in the Recipe Library to use them.",
                len(preflight["dead"]), names,
            )
        if preflight.get("repaired"):
            logger.info("[Server] Pre-launch auto-repaired %d model URL(s): %s",
                        len(preflight["repaired"]),
                        ", ".join(r.get("filename", "?") for r in preflight["repaired"]))
        # Use the repaired model list (updated URLs) for the actual launch.
        launch_models = preflight["models"] if preflight["models"] else [m.model_dump() for m in req.models]
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("[Server] Pre-launch URL validation failed (non-fatal, continuing): %s", exc)
        launch_models = [m.model_dump() for m in req.models]

    # UI MERGE (user mandate 2026-09-24, Mods_to_make.md "Now" line 3): the
    # manual pod-start path now uses the SAME module-level relays as the
    # AI-agent path and the queue worker — one shared boot-stage relay, one
    # shared live-setup-progress relay, one shared live-download relay, and
    # one guarded pod-ready broadcast. Both launch paths show the identical
    # dashboard UI (four boot lights, Live Progress, stall popup, ready toast).
    _on_boot = _relay_boot_stage
    _on_boot_progress = _relay_boot_progress
    _on_live_download = _relay_live_download

    # PER-JOB VRAM FLOOR (user mandate 2026-09-21): when the generation queue
    # has pending jobs, size the GPU for the LARGEST SINGLE JOB's model set
    # (jobs run one at a time, so only one job's models are in VRAM at once)
    # instead of the sum of every queued model. The queue worker passes each
    # job's OWN models, so the union at launch over-sizes the GPU (seen live
    # 2026-09-21 11:47: a 3-image plan forced a 72 GB floor -> 96 GB+ machines).
    per_job_sets: list[list[dict[str, Any]]] | None = None
    per_job_resolutions: list[tuple[int, int] | None] | None = None
    per_job_frames: list[int | None] | None = None
    try:
        from backend.generation_queue import generation_queue
        _jobs = generation_queue.list_jobs(session_ctx.current())
        _pending = [j for j in _jobs if j.get("status") in ("pending", "preparing", "generating")]
        if _pending:
            # PER-JOB RESOLUTIONS (user decision 2026-10-01): each job may now
            # carry its own chosen width/height — pass them alongside the model
            # sets so the GPU is sized for the ACTUAL canvas of each job.
            _sets: list[list[dict[str, Any]]] = []
            _res: list[tuple[int, int] | None] = []
            _frl: list[int | None] = []
            for _j in _pending:
                _s = list(_j.get("models") or [])
                if not _s:
                    continue
                _p = _j.get("params") or {}
                try:
                    _w, _h = int(_p.get("width") or 0), int(_p.get("height") or 0)
                    _fr = int(_p.get("frames") or 0)
                except (TypeError, ValueError):
                    _w = _h = _fr = 0
                # LONG-VIDEO SEGMENTATION (2026-11-24): size the GPU for ONE
                # segment when the enqueue path stored a per-segment frame count
                # (backend/video_segments), so a long clip stays on a cheap card.
                _fr_eff = int(_p.get("_video_segment_frames") or 0) or _fr
                _sets.append(_s)
                _res.append((_w, _h) if _w > 0 and _h > 0 else None)
                _frl.append(_fr_eff if _fr_eff > 0 else None)
            if _sets:
                per_job_sets = _sets
                per_job_resolutions = _res
                per_job_frames = _frl
                logger.info("[Server] Pod start with %d queued job(s) — GPU will be sized for the largest single job.", len(per_job_sets))
    except Exception as exc:
        logger.warning("[Server] Could not read the generation queue for the per-job VRAM floor (falling back to the global-queue sum): %s", exc)

    try:
        state = await runpod_manager.create_pod(
            gpu_id=req.gpu_id,
            gpu_label=req.gpu_label,
            cost_per_hr=req.cost_per_hr,
            models=launch_models,
            custom_nodes=req.custom_nodes,
            container_disk_gb=req.container_disk_gb,
            gpu_candidates=[c.model_dump() for c in req.gpu_candidates],
            on_boot=_on_boot,
            fallback_strategy=req.fallback_strategy,
            use_baked_image=req.use_baked_image,
            on_live_download=_on_live_download,
            per_job_sets=per_job_sets,
            per_job_resolutions=per_job_resolutions,
            per_job_frames=per_job_frames,
        )
    except PodSoldOutError as exc:
        # The selected GPU is sold out and the user hasn't chosen a fallback
        # strategy yet. Return a "needs_choice" response (NOT an error) so the
        # frontend can ask the user which strategy to use (fix 2026-08-27).
        logger.info("[Server] Selected GPU '%s' is sold out — asking the user which fallback strategy to use.", exc.sold_gpu_label)
        return {
            "status": "needs_choice",
            "sold_gpu": exc.sold_gpu_label,
            "options": [
                {"id": "same_grade", "label": "Keep my GPU tier (only GPUs with at least as much memory)"},
                {"id": "cheapest_fit", "label": "Cheapest GPU that can still run the models"},
            ],
        }
    except RuntimeError as exc:
        # Log BEFORE raising so pod-start failures are always diagnosable
        # from dashboard.log alone (a silent failure here once hid the
        # template-id bug for an entire session).
        logger.error("[Server] Pod start FAILED (RuntimeError): %s", exc)
        raise HTTPException(status_code=409, detail=str(exc))
    except Exception as exc:
        logger.error("[Server] Pod start FAILED (unexpected %s): %s — expected a successful pod deploy.", type(exc).__name__, exc)
        raise HTTPException(status_code=502, detail=f"RunPod pod creation failed: {exc}")

    # Wait for ComfyUI to come up in the background so the UI stays responsive.
    # ADAPTIVE TIMEOUT (user request 2026-08-25): a fixed 15-minute wait cut off
    # big downloads (a 6.6 GB checkpoint on a slow community machine needed
    # >12 min JUST to download). Estimate ~2.5 min per GB queued plus a 6-minute
    # base for ComfyUI clone + pip install, never less than the old 15 minutes.
    est_seconds = 360
    for m in req.models:
        t = (m.type or "").lower()
        est_gb = 7.0 if t == "checkpoints" else 0.6 if t == "loras" else 0.5
        est_seconds += int(est_gb * 150)
    est_seconds = max(est_seconds, 900)
    logger.info("[Server] Readiness wait scaled to queued model(s): %d second(s) (%d model(s), %d checkpoint(s)).",
                est_seconds, len(req.models), sum(1 for m in req.models if (m.type or "").lower() == "checkpoints"))

    async def _wait_ready() -> None:
        ready = await runpod_manager.wait_until_comfy_ready(timeout=float(est_seconds), on_boot=_on_boot, on_progress=_on_boot_progress)
        # UI MERGE (2026-09-24): the guarded shared broadcast — the agent and
        # queue-worker paths announce readiness through the same relay, and the
        # guard stops a double "Pod is ready" toast when two waiters overlap.
        await _relay_pod_ready(ready)

    # STALE READINESS LOOP (fix 2026-08-29, seen live 2026-08-28 19:25 run):
    # the old loop was fire-and-forget — terminating a pod and starting a new
    # one left the OLD waiter running alongside the new one, producing duplicate
    # "COMFYUI FULLY BOOTED" lines and racing boot-progress events. Cancel any
    # previous waiter before starting a new one.
    if state.comfy_ready:
        cancel_readiness("the pod is already ready")
        await _relay_pod_ready(True)
    else:
        start_readiness(_wait_ready())
    return state.to_dict()


_STUDIO_FETCH_SEEN: dict[str, dict[str, set[str]]] = {}


class StudioContextFetchRequest(BaseModel):
    fetches: list[dict[str, Any]]
    session_id: str = ""
    reset_session: bool = False


@app.post("/api/studio/context-fetch")
async def studio_context_fetch(req: StudioContextFetchRequest) -> dict[str, Any]:
    """Run the same context_fetchers as the built-in assistant for Studio MCP parity."""
    from backend.context_fetchers import run_fetches

    if req.session_id:
        if req.reset_session:
            _STUDIO_FETCH_SEEN.pop(req.session_id, None)
        seen_map = _STUDIO_FETCH_SEEN.setdefault(req.session_id, {})
        while len(_STUDIO_FETCH_SEEN) > 50:
            oldest_key = next(iter(_STUDIO_FETCH_SEEN))
            if oldest_key == req.session_id:
                break
            _STUDIO_FETCH_SEEN.pop(oldest_key, None)
    else:
        seen_map = {}

    # Studio's session_id is its own, not a chat session: fetchers that act (start_pod) work for the active chat.
    with session_ctx.use(_session_for_request("", "POST /api/studio/context-fetch")):
        text, receipts = await run_fetches(req.fetches, sent_items=seen_map)
    logger.info(
        "[Server] Studio context-fetch: %d fetcher(s) -> %d char(s) (session=%s).",
        len(receipts), len(text), req.session_id or "none",
    )
    return {"ok": True, "text": text, "receipts": receipts, "total_chars": len(text)}


class StudioLaunchPodRequest(BaseModel):
    models: list[dict[str, Any]] = []
    custom_nodes: list[str] = []
    container_disk_gb: int = 30
    use_default_models: bool = False
    session_id: str = ""


@app.post("/api/studio/launch-pod")
async def studio_launch_pod(req: StudioLaunchPodRequest) -> dict[str, Any]:
    """Launch (or reuse) an ephemeral GPU pod for the Studio MCP workflow."""
    _bind_pod_request(req.session_id, "POST /api/studio/launch-pod")
    missing = missing_secrets()
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"Missing configuration: {', '.join(missing)}. Copy .env.example to .env and fill it in.",
        )

    from backend.generation_queue import generation_queue
    jobs = generation_queue.list_jobs(session_ctx.current())
    pending_jobs = [j for j in jobs if j.get("status") in ("pending", "preparing", "generating")]

    # Guard against racing an early-started background pod launch before pod_id is populated.
    from backend.agent_loop import _early_task_in_flight
    if _early_task_in_flight() and not runpod_manager.state.pod_id:
        logger.info("[Server] Studio pod launch reusing early-started pod launch already in flight.")
        return {"ok": True, "reused": True, "early_in_flight": True, "pod": runpod_manager.state.to_dict()}

    # Reuse an already-creating/starting/running pod instead of launching a second one.
    if runpod_manager.state.status in ("creating", "starting", "running") and runpod_manager.state.pod_id:
        candidate_models: list[dict[str, Any]] = []
        seen_names: set[str] = set()
        for m in (req.models or []):
            if not isinstance(m, dict):
                continue
            fn = str(m.get("filename") or "").strip().lower()
            if fn and fn not in seen_names:
                seen_names.add(fn)
                candidate_models.append(dict(m))
        for _j in pending_jobs:
            for m in (_j.get("models") or []):
                if not isinstance(m, dict):
                    continue
                fn = str(m.get("filename") or "").strip().lower()
                if fn and fn not in seen_names:
                    seen_names.add(fn)
                    candidate_models.append(dict(m))
        boot_names = {
            str(m.get("filename") or "").strip().lower()
            for m in (runpod_manager.state.boot_models or [])
            if isinstance(m, dict)
        }
        extra = [
            m for m in candidate_models
            if str(m.get("filename") or "").strip().lower() not in boot_names
        ]
        if extra:
            try:
                dl_res = await runpod_manager.download_models_live(extra)
                logger.info(
                    "[Server] Studio pod reuse: sent %d extra model(s) to live download (started: %s).",
                    len(extra), ", ".join(dl_res.get("started") or []) or "none",
                )
            except Exception as exc:
                logger.warning("[Server] Studio pod reuse: live download for extra models failed (non-fatal): %s", exc)
        logger.info(
            "[Server] Studio pod launch reusing active pod %s (status=%s, GPU=%s).",
            runpod_manager.state.pod_id,
            runpod_manager.state.status,
            runpod_manager.state.gpu_label or "(selecting)",
        )
        return {"ok": True, "reused": True, "pod": runpod_manager.state.to_dict()}

    raw_models: list[dict[str, Any]] = []
    if req.models:
        raw_models = [dict(m) for m in req.models if isinstance(m, dict)]
    else:
        seen_names = set()
        for _j in pending_jobs:
            for m in (_j.get("models") or []):
                if not isinstance(m, dict):
                    continue
                fn = str(m.get("filename") or "").strip().lower()
                if fn and fn not in seen_names:
                    seen_names.add(fn)
                    raw_models.append(dict(m))
    if not raw_models and req.use_default_models:
        from backend.default_models import resolve as resolve_default_models
        try:
            raw_models, _notes = resolve_default_models()
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
    if not raw_models:
        logger.error("[Server] REFUSING Studio pod launch with 0 queued models — nothing was created and nothing is billed.")
        raise HTTPException(
            status_code=409,
            detail="No models queued. Queue a generation or supply models before launching a pod.",
        )

    try:
        from backend.url_repair import preflight_validate_models
        preflight = await preflight_validate_models(raw_models)
        if preflight.get("dead"):
            names = ", ".join(f"{d.get('filename')} ({d.get('error')})" for d in preflight["dead"])
            logger.error(
                "[Server] WARNING: %d model(s) have no working download URL and could not be auto-repaired: %s. "
                "Launching anyway — the model(s) will be missing on the pod; fix the URL in the Recipe Library to use them.",
                len(preflight["dead"]), names,
            )
        if preflight.get("repaired"):
            logger.info(
                "[Server] Pre-launch auto-repaired %d model URL(s): %s",
                len(preflight["repaired"]),
                ", ".join(r.get("filename", "?") for r in preflight["repaired"]),
            )
        launch_models = preflight["models"] if preflight["models"] else raw_models
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("[Server] Pre-launch URL validation failed (non-fatal, continuing): %s", exc)
        launch_models = raw_models

    per_job_sets: list[list[dict[str, Any]]] | None = None
    per_job_resolutions: list[tuple[int, int] | None] | None = None
    per_job_frames: list[int | None] | None = None
    try:
        if pending_jobs:
            _sets: list[list[dict[str, Any]]] = []
            _res: list[tuple[int, int] | None] = []
            _frl: list[int | None] = []
            for _j in pending_jobs:
                _s = list(_j.get("models") or [])
                if not _s:
                    continue
                _p = _j.get("params") or {}
                try:
                    _w, _h = int(_p.get("width") or 0), int(_p.get("height") or 0)
                    _fr = int(_p.get("frames") or 0)
                except (TypeError, ValueError):
                    _w = _h = _fr = 0
                _fr_eff = int(_p.get("_video_segment_frames") or 0) or _fr
                _sets.append(_s)
                _res.append((_w, _h) if _w > 0 and _h > 0 else None)
                _frl.append(_fr_eff if _fr_eff > 0 else None)
            if _sets:
                per_job_sets = _sets
                per_job_resolutions = _res
                per_job_frames = _frl
                logger.info("[Server] Studio pod start with %d queued job(s) — GPU will be sized for the largest single job.", len(per_job_sets))
    except Exception as exc:
        logger.warning("[Server] Could not read the generation queue for the per-job VRAM floor: %s", exc)

    runpod_manager.state.queued_models = launch_models

    # Populate the live RunPod GPU catalog + apply user blacklist/cooldown/reliability
    # ranking (identical to backend/agent_loop.py — the AI never chooses a GPU).
    from backend.agent_loop import (
        _build_launch_candidates,
        _min_vram_for_job_sets,
        _min_vram_for_models,
    )
    candidates = await _build_launch_candidates()
    try:
        from backend.gpu_preferences import blacklisted_pairs, pair_key
        _black_keys = blacklisted_pairs()
        if _black_keys:
            candidates = [
                g for g in candidates
                if not all(pair_key(g.get("id", ""), c) in _black_keys for c in (g.get("clouds") or ["COMMUNITY", "SECURE"]))
            ]
    except Exception as exc:
        logger.warning("[Server] Studio launch: GPU blacklist unavailable (%s).", exc)
    try:
        from backend.gpu_cooldowns import active as _cd_active
        _cd = _cd_active()
        if _cd:
            candidates = [
                g for g in candidates
                if not all(f"{g.get('id', '')}|{c}" in _cd for c in (g.get("clouds") or ["COMMUNITY", "SECURE"]))
            ]
    except Exception as exc:
        logger.warning("[Server] Studio launch: GPU cooldowns unavailable (%s).", exc)
    try:
        await runpod_manager._resolve_floor_sizes(
            [launch_models] + [s for s in (per_job_sets or []) if s]
        )
    except Exception:
        pass
    min_vram = (
        _min_vram_for_job_sets(per_job_sets, resolutions=per_job_resolutions, frames_list=per_job_frames)
        if per_job_sets
        else _min_vram_for_models(launch_models)
    )
    eligible = [g for g in candidates if (g.get("vram_gb") or 0) >= min_vram] if min_vram > 0 else list(candidates)
    try:
        from backend.gpu_stats import rank_key as _rank_key

        def _type_price(g: dict[str, Any]) -> float:
            return min(
                g.get("community_price") or g.get("cost_per_hr") or 0.0,
                g.get("secure_price") or g.get("cost_per_hr") or 0.0,
            )

        def _type_cloud(g: dict[str, Any]) -> str:
            cls = g.get("clouds") or ["COMMUNITY", "SECURE"]
            if "MODAL" in cls:
                return "MODAL"
            cp = g.get("community_price") or 0.0
            sp = g.get("secure_price") or 0.0
            if cp and (not sp or cp <= sp):
                return "COMMUNITY"
            return "SECURE" if sp else str(cls[0])

        _st_media = "video" if any((_f or 0) > 0 for _f in (per_job_frames or [])) else "image"
        _st_qsize = max(1, len(per_job_sets or []))
        eligible = sorted(
            eligible,
            key=lambda g: _rank_key(g.get("id", ""), _type_cloud(g), _type_price(g), media=_st_media, queue_size=_st_qsize),
        )
    except Exception as exc:
        logger.warning("[Server] Studio launch: GPU reliability sort unavailable (%s).", exc)
    chosen = eligible[0] if eligible else (max(candidates, key=lambda g: g.get("vram_gb") or 0) if candidates else None)
    if not chosen:
        try:
            from backend.providers.registry import get_selected as _get_sel_prov
            _sel_prov = _get_sel_prov()
        except Exception:
            _sel_prov = "runpod_pod"
        if _sel_prov in ("runpod_serverless", "vast"):
            chosen = {"id": "", "label": _sel_prov, "cost_per_hr": 0.0}
        else:
            raise HTTPException(status_code=409, detail="No available GPUs were found. Check your RunPod configuration.")
    logger.info(
        "[Server] Studio pod launch auto-selected GPU %s (need >= %.0f GB VRAM, %d candidate(s)).",
        chosen.get("label") or chosen.get("id"),
        min_vram,
        len(candidates),
    )

    await _relay_pod_launch_started("studio")

    try:
        state = await runpod_manager.create_pod(
            gpu_id=str(chosen.get("id") or ""),
            gpu_label=str(chosen.get("label") or ""),
            cost_per_hr=float(chosen.get("cost_per_hr") or 0.0),
            models=launch_models,
            custom_nodes=req.custom_nodes,
            container_disk_gb=req.container_disk_gb,
            gpu_candidates=candidates,
            on_boot=_relay_boot_stage,
            fallback_strategy="cheapest_fit",
            use_baked_image=False,
            on_live_download=_relay_live_download,
            per_job_sets=per_job_sets,
            per_job_resolutions=per_job_resolutions,
            per_job_frames=per_job_frames,
        )
    except PodSoldOutError as exc:
        logger.error("[Server] Studio pod start FAILED (PodSoldOutError): %s", exc)
        raise HTTPException(status_code=409, detail=str(exc))
    except RuntimeError as exc:
        logger.error("[Server] Studio pod start FAILED (RuntimeError): %s", exc)
        raise HTTPException(status_code=409, detail=str(exc))
    except Exception as exc:
        logger.error("[Server] Studio pod start FAILED (unexpected %s): %s", type(exc).__name__, exc)
        raise HTTPException(status_code=502, detail=f"RunPod pod creation failed: {exc}")

    # Mark ai_started so queue-drain auto-terminate guarantees $0.00 idle cost.
    runpod_manager.state.ai_started = True

    est_seconds = 360
    for m in launch_models:
        t = str(m.get("type") or "").lower()
        est_gb = 7.0 if t == "checkpoints" else 0.6 if t == "loras" else 0.5
        est_seconds += int(est_gb * 150)
    est_seconds = max(est_seconds, 900)

    async def _wait_ready() -> None:
        ready = await runpod_manager.wait_until_comfy_ready(
            timeout=float(est_seconds),
            on_boot=_relay_boot_stage,
            on_progress=_relay_boot_progress,
        )
        await _relay_pod_ready(ready)

    if state.comfy_ready:
        cancel_readiness("the pod is already ready")
        await _relay_pod_ready(True)
    else:
        start_readiness(_wait_ready())
    return {"ok": True, "reused": bool(state.comfy_ready), "pod": state.to_dict()}


@app.post("/api/pod/early-start")
async def pod_early_start(request: Request) -> dict[str, Any]:
    """Re-run the AI's early pod start (the boot-failure Retry button when no plan
    exists yet). Same launch path as the start_pod fetcher; user-triggered only.
    The Retry button now sends the dropdown's launch preferences, so a retry uses the GPU
    currently picked (before: it reused the card of the last chat turn)."""
    try:
        _body = await request.json()
    except Exception:
        _body = None
    return await _pod_early_start_impl(_body, _is_auto_retry=False)


async def _pod_early_start_impl(_body: Any, _is_auto_retry: bool = False) -> dict[str, Any]:
    from backend import agent_loop as _al
    from backend.agent_loop import start_pod_early
    # The Retry button repeats the early start of the chat that asked for it.
    _sid = str((_body or {}).get("session_id") or "") if isinstance(_body, dict) else ""
    session_ctx.bind(_session_for_request(_sid, "POST /api/pod/early-start"))
    record_session_launch(session_ctx.current(), "early", _body, is_auto_retry=_is_auto_retry)
    _prefs = _body.get("launch_prefs") if isinstance(_body, dict) else None
    if isinstance(_prefs, dict) and _prefs:
        _al.set_launch_prefs(str(_prefs.get("user_gpu_id") or ""), bool(_prefs.get("use_baked_image")),
                             bool(_prefs.get("strict_gpu")), expected_queue_size=_al.S.server_expected_queue_size)
    result = await start_pod_early()
    logger.info("[Server] Early pod start re-run from the dashboard Retry button -> %s", result[:160])
    return {"ok": result.startswith("STARTED"), "result": result}


async def _terminate_session_pod() -> dict[str, Any]:
    """Stop the pod of the session bound to this task."""
    cancel_readiness("pod terminated")
    rm = runpod_manager
    deploying = rm._provider_deploy_task is not None and not rm._provider_deploy_task.done()
    if not rm._all_pod_ids and not rm.state.pod_id and not deploying and not rm._creating and not rm._runner_up_tasks:
        logger.info("[Server] No pod exists, so there is nothing to terminate (cost is $0.00).")
        return rm.state.to_dict()
    state = await rm.terminate_pod(reason="dashboard request")
    return state.to_dict()


async def _terminate_all_session_pods() -> dict[str, Any]:
    """No session named (tray, app exit): stop every live session's pod, all at once."""
    sids = [m.session_id for m in pod_managers.live()]

    async def _one(sid: str) -> dict[str, Any]:
        with session_ctx.use(sid):
            return await _terminate_session_pod()

    results = await asyncio.gather(*(_one(sid) for sid in sids), return_exceptions=True)
    shown = _bind_pod_request("", "POST /api/pod/terminate")
    stopped: list[str] = []
    errors: list[str] = []
    out: dict[str, Any] = {}
    for sid, res in zip(sids, results):
        if isinstance(res, BaseException):
            logger.error("[Server] Stopping the pod of session '%s' FAILED (%s: %s) - check the RunPod console.",
                         sid, type(res).__name__, res)
            errors.append(f"{sid}: {res}")
            continue
        stopped.append(sid)
        if sid == shown or not out:
            out = res
    if not sids:
        out = await _terminate_session_pod()   # nothing live: same reply as before
    elif not out:
        out = runpod_manager.state.to_dict()
    out = {**out, "stopped": stopped}
    if errors:
        out["errors"] = errors
    return out


@app.post("/api/pod/terminate")
async def pod_terminate(session_id: str = "") -> dict[str, Any]:
    logger.info("[Server] Terminate requested from the dashboard (or app exit failsafe).")
    if str(session_id or "").strip():
        _bind_pod_request(session_id, "POST /api/pod/terminate")
        result = await _terminate_session_pod()
    else:
        result = await _terminate_all_session_pods()
    # QUEUE PERSISTS ACROSS TERMINATION (user mandate 2026-09-23, SUPERSEDES the
    # 2026-09-21 "cancel on manual termination" mandate): terminating the pod
    # must NOT cancel the queued jobs — the queue persists and picks up where
    # it left off the moment a new pod is running. The queue worker now waits
    # for a pod indefinitely (see generation_queue._process_job). The $0-idle
    # guarantee is unaffected: no pod = no cost while the queue waits, and the
    # app-shutdown path still terminates the pod and logs any jobs lost with it
    # (the queue is in-memory and dies with the app).
    try:
        from backend.generation_queue import generation_queue
        pending = generation_queue.pending_count(str(session_id or "").strip())   # "" = all were stopped
        if pending:
            logger.info(
                "[Server] Pod terminated but the generation queue KEEPS %d pending job(s) — they will run when a new pod is launched (user mandate 2026-09-23: the queue persists across terminations).",
                pending,
            )
    except Exception as exc:
        logger.warning("[Server] Queue persistence log failed (non-fatal): %s", exc)
    # AUTO-REBUILD REMOVED (user mandate 2026-09-21): the base image is NEVER
    # rebuilt automatically — the user builds it manually via the Baked Image
    # card's Rebuild button (POST /api/image/rebuild) or scripts/build_image.bat.
    return result


@app.post("/api/pod/park")
async def pod_park(session_id: str = "") -> dict[str, Any]:
    """Park the pod (stop it, keep its files) instead of deleting it. If the pod cannot be
    parked (park setting off, fast-boot volume, training pod, non-RunPod provider, not parkable,
    or still launching) it is terminated instead, exactly like the Stop button."""
    _bind_pod_request(session_id, "POST /api/pod/park")
    logger.info("[Server] Park requested from the dashboard.")
    return await _park_session_pod("dashboard park request")


async def _park_session_pod(why: str) -> dict[str, Any]:
    """Park (or, if it cannot be parked, delete) the pod of the session bound to this task."""
    cancel_readiness("pod parked")
    rm = runpod_manager
    deploying = rm._provider_deploy_task is not None and not rm._provider_deploy_task.done()
    if not rm._all_pod_ids and not rm.state.pod_id and not deploying:
        logger.info("[Server] No pod exists, so there is nothing to park (cost is $0.00).")
        return rm.state.to_dict()
    blockers = []
    if not rm.park_enabled:
        blockers.append("the park setting is off")
    if rm._fast_boot_volume:
        blockers.append("a fast-boot volume is in use")
    if rm._is_training_pod:
        blockers.append("it is a LoRA training pod")
    if rm.state.provider != "runpod_pod":
        blockers.append(f"the provider is {rm.state.provider!r}, not 'runpod_pod'")
    if not rm.state.parkable:
        blockers.append("the pod is not parkable yet")
    if not rm.state.pod_id:
        blockers.append("the pod has no id yet (still launching)")
    if blockers:
        logger.info("[Server] Pod cannot be parked (%s), so it is terminated instead.", "; ".join(blockers))
        state = await rm.terminate_pod(reason=f"{why} (not parkable)")
    else:
        state = await rm.stop_pod_to_pool(reason=why)
    return state.to_dict()


# Agent replies being streamed, per chat session, so deleting a chat can stop its own.
_reply_tasks: dict[str, set[asyncio.Task]] = {}


def _session_manager(sid: str):
    return next((m for m in pod_managers.all() if m.session_id == sid), None)


def _early_start_task(sid: str):
    """The session's AI-requested pod start that has not finished yet, or None."""
    from backend import agent_loop as _al
    with session_ctx.use(sid):
        task = (_al.S.early_pod or {}).get("task")
    return task if task is not None and not task.done() else None


def session_pod_info(sid: str) -> dict[str, Any] | None:
    """The session's live or still-starting pod, for the delete question. None = no pod."""
    mgr = _session_manager(sid)
    if not (mgr and mgr.is_live()) and _early_start_task(sid) is None:
        return None
    state = mgr.state if mgr else None
    return {"status": state.status if state else "starting", "gpu": state.gpu_label if state else "",
            "cost_per_hr": state.cost_per_hr if state else 0.0}


async def release_session(sid: str, reason: str) -> str:
    """Stop a session's agent reply and jobs and park (else delete) its pod, before it is deleted.
    Returns "" when no pod is left, else what to tell the user (the session must then be kept)."""
    from backend import agent_loop as _al
    from backend.generation_queue import generation_queue
    replies = [t for t in _reply_tasks.get(sid, ()) if not t.done()]
    for task in replies:
        task.cancel()
    if replies:
        await asyncio.wait(replies, timeout=10.0)
    for run in list(_al._SESSIONS.values()):
        if run.session_id == sid and run.status not in ("done", "failed", "cancelled"):
            await _al.cancel_session(run.run_id)
    await generation_queue.stop_session(sid, reason)
    kept = "so this chat was kept. Check the RunPod console, then try again."
    try:
        with session_ctx.use(sid):
            cancel_readiness(reason)
            mgr = _session_manager(sid)
            if mgr and mgr.is_live():
                mgr._failed_deletes = []
                await _park_session_pod(reason)
                if mgr.is_live():   # e.g. still launching, which parking skips
                    await _terminate_session_pod()
                if mgr.is_live() or mgr._failed_deletes:
                    return f"The pod of this chat could not be parked or deleted, {kept}"
        early = _early_start_task(sid)
        if early is not None:
            await asyncio.wait({early}, timeout=10.0)   # only a wait; the start itself is left alone
            if not early.done():
                return f"A pod is still being started for this chat, {kept}"
    except Exception as exc:
        logger.error("[Server] Releasing session '%s' FAILED (%s: %s) - check the RunPod console.", sid, type(exc).__name__, exc)
        return f"The pod of this chat could not be parked or deleted, {kept}"
    return ""


# In-flight guard so only ONE image rebuild runs at a time (a rebuild downloads
# GBs of models + pushes to GHCR — never run two concurrently).
_image_rebuild_lock = asyncio.Lock()


def _maybe_rebuild_stale_images() -> None:
    """Kick off a background build of the ComfyUI base image if missing (non-blocking)."""
    try:
        from backend.image_builder import load_manifest
        base = load_manifest().get("base") or {}
        if base.get("image") and not base.get("stale"):
            return
    except Exception as exc:
        logger.warning("[Server] Image stale-check failed: %s", exc)
        return
    asyncio.create_task(_rebuild_stale_images_task())


async def _rebuild_stale_images_task() -> None:
    """Build the ComfyUI-only base image (if missing) in the background.

    (2026-08-27, user decision): ONLY the base image is built — no family/model
    images. All models download at pod start. The base image is never "stale"
    (it has no models), so this is effectively a one-time build.
    """
    if _image_rebuild_lock.locked():
        logger.info("[Server] Image rebuild already in progress — skipping this trigger.")
        return
    async with _image_rebuild_lock:
        try:
            from backend.image_builder import build_base_image, load_manifest
            manifest = load_manifest()
            base = manifest.get("base") or {}

            if base.get("image") and not base.get("stale"):
                logger.info("[Server] ComfyUI base image already built — nothing to rebuild.")
                return
            logger.info("[Server] Building the ComfyUI-only base image (no models).")
            result = await asyncio.to_thread(build_base_image)
            if result.get("ok"):
                logger.info("[Server] Built base image -> %s", result.get("image"))
            else:
                logger.error("[Server] Base image build FAILED: %s", result.get("error"))
        except Exception as exc:
            logger.error("[Server] Background image rebuild crashed: %s", exc)


@app.get("/api/image/status")
async def image_status() -> dict[str, Any]:
    """Summary of the tiered GHCR baked-image state for the UI card."""
    from backend.image_builder import image_status
    return image_status()


@app.post("/api/image/rebuild")
async def image_rebuild() -> dict[str, Any]:
    """Manually trigger a background build of the ComfyUI base image (if missing)."""
    from backend.image_builder import load_manifest
    base = load_manifest().get("base") or {}
    if base.get("image") and not base.get("stale"):
        return {"ok": True, "started": False, "message": "ComfyUI base image is already built."}
    _maybe_rebuild_stale_images()
    return {"ok": True, "started": True, "message": "Base image build started in the background."}


@app.get("/api/pod/logs")
async def pod_logs(which: str = "all", session_id: str = "") -> dict[str, Any]:
    """Fetch a pod-side log (bootstrap, comfyui, download, gpu, ls, or all).

    User request 2026-08-26: the pod produces full logs on port 8189 but the
    dashboard never surfaced them. This bridges them to the UI so every logger
    and service on the pod is visible. `which` selects the log; default 'all'.
    """
    _bind_pod_request(session_id, "GET /api/pod/logs")
    result = await runpod_manager.fetch_pod_logs(which=which)
    if not result.get("ok"):
        logger.warning("[Server] Pod log fetch '%s' failed: %s", which, result.get("error"))
    return result


@app.get("/api/pod/live-downloads")
async def pod_live_downloads(session_id: str = "") -> dict[str, Any]:
    """Fetch the pod's LIVE-DOWNLOAD progress (models added to a running pod).

    LIVE-DOWNLOAD VISIBILITY (fix 2026-09-01, seen live 08:20 run): a model
    added to a running pod downloads in the background. The frontend plan
    executor polls this to wait for the model to finish downloading before
    generating (instead of firing generate while the download is in flight and
    hanging silently). Returns {active, done, failed} with per-file
    downloaded_mb/total_mb/speed_mbs/stalled.
    """
    _bind_pod_request(session_id, "GET /api/pod/live-downloads")
    data = await runpod_manager._poll_live_downloads()
    if data is None:
        return {"active": [], "done": [], "failed": []}
    return data


# ------------------------------------------------------------------ Workflows & generation

@app.get("/api/workflows")
async def list_workflows() -> list[dict[str, Any]]:
    """List the library workflows for the Generation dropdown.

    User mandate 2026-08-26: the ONLY allowed workflows are AI-created
    (source="ai") or extracted from imported images/videos (shared by recipes).
    The old workflows/*.json template files are no longer used. Each entry
    carries its id, name, and context description so the dropdown can show what
    each workflow was built for.

    USER MANDATE (2026-09-22): AI-composed workflows (source="ai") are ONE-SHOT
    — the AI always builds a fresh graph from the queued models, so a saved AI
    workflow is never executed again. They are pruned here (and after every
    generation) and are NEVER shown in the dropdown — only recipe workflows
    (the ones use_recipe runs) are listed.
    """
    from backend.recipe_library import load_library, prune_ai_workflows

    try:
        prune_ai_workflows()
    except Exception as exc:
        logger.warning("[Server] Could not prune AI workflows: %s", exc)

    lib = load_library()
    workflows = sorted(
        lib.get("workflows", {}).values(),
        key=lambda w: (w.get("name") or w.get("id") or "").lower(),
    )
    out = [
        {
            "id": w.get("id"),
            "name": w.get("name") or w.get("id"),
            "context": w.get("context", ""),
            "source": w.get("source", ""),
        }
        for w in workflows
        if w.get("source") != "ai"  # AI workflows are one-shot — never shown
    ]
    logger.info("[Server] Dashboard requested workflow list: %d recipe workflow(s) found (AI-composed workflows are pruned, not listed).", len(out))
    return out


class WorkflowEditRequest(BaseModel):
    workflow: str
    # A list of {node_id, field, value} edits to apply to the workflow JSON.
    edits: list[dict[str, Any]] = []


@app.post("/api/workflows/edit")
async def edit_workflow(req: WorkflowEditRequest) -> dict[str, Any]:
    """Apply user-approved edits to a LIBRARY workflow (AI workflow adjustment).

    Each edit is {"node_id": "4", "field": "steps", "value": 30} — the value
    is written into graph[node_id].inputs[field]. This lets the AI adjust
    sampler, resolution, steps, CFG, etc. based on user feedback, and the change
    persists in the library so the workflow is reused with the new settings.
    """
    from backend.recipe_library import edit_workflow as edit_lib_workflow

    result = edit_lib_workflow(req.workflow, req.edits or [])
    if not result.get("ok"):
        raise HTTPException(status_code=404, detail=result.get("error") or "Workflow not found.")
    return result


# ------------------------------------------------------------- node schemas

async def _pod_node_schema(class_type: str) -> tuple[set[str], dict[str, dict[str, Any]]] | None:
    """The pod's input NAMES for one ComfyUI node class, plus its autogrow groups.

    Returns (names, groups) where `groups` maps an autogrow GROUP id (e.g.
    "ref_images") to its template {"prefix": "ref_image_", "min": 0, "max": 9}.
    Returns None when the pod cannot be asked (no pod URL / HTTP error / bad
    JSON), and an EMPTY name set when the pod does not have the node at all.

    WHY (seen live 2026-11-24): a pod baked from an older ComfyUI image served a
    MiniMaxH3ReferenceToVideo whose execute() had no `ref_image_1`, so a graph
    built against current master failed with "unexpected keyword argument".
    The app now asks the pod what it accepts before submitting a video graph,
    instead of trusting the source we read on the internet.
    """
    import httpx as _httpx
    from urllib.parse import quote as _quote
    from backend.runpod_manager import runpod_manager

    base = getattr(runpod_manager.state, "proxy_base_url", "") or ""
    if not base:
        return None
    try:
        async with _httpx.AsyncClient(timeout=8.0, headers=runpod_manager.state.auth_headers or None) as hc:
            resp = await hc.get(f"{base}/api/object_info/{_quote(class_type, safe='')}")
        if resp.status_code == 404:
            logger.warning("[Server] The pod does NOT have the node %s — the video graph will use the fallback shape.", class_type)
            return set(), {}
        if resp.status_code != 200:
            logger.warning("[Server] Node schema probe for %s returned HTTP %d — using the graph as built.", class_type, resp.status_code)
            return None
        _body = resp.json() or {}
        if class_type not in _body:
            # ComfyUI answers 200 with an empty object for a node class it does not have (seen live 2026-12-22: WanImageToVideoSVIPro
            # without ComfyUI-KJNodes). That means "node missing", NOT "could not ask" - callers rewrite to their fallback graph.
            logger.warning("[Server] Node schema probe for %s: HTTP 200 but the pod's answer does not list that node (keys: %s) - treating the node as MISSING.",
                           class_type, sorted(_body.keys())[:5] or "none")
            return set(), {}
        schema = _body.get(class_type) or {}
        inputs = schema.get("input") or {}
        names: set[str] = set()
        groups: dict[str, dict[str, Any]] = {}
        for section in ("required", "optional"):
            for name, spec in (inputs.get(section) or {}).items():
                names.add(name)
                # An autogrow input is a GROUP the pod fills from its OWN slot
                # inputs (<prefix>1, <prefix>2, ...); the group id itself is
                # NOT an image input (ComfyUI's Autogrow.TemplatePrefix).
                if isinstance(spec, list) and len(spec) >= 2 and isinstance(spec[1], dict):
                    template = spec[1].get("template")
                    if isinstance(template, dict) and template.get("prefix"):
                        groups[name] = {
                            "prefix": str(template.get("prefix")),
                            "min": int(template.get("min") or 0),
                            "max": int(template.get("max") or 0),
                        }
        if not names:
            logger.warning("[Server] Node schema probe for %s returned no inputs — using the graph as built.", class_type)
            return None
        return names, groups
    except Exception as exc:
        logger.warning("[Server] Node schema probe for %s failed (%s) — using the graph as built.", class_type, exc)
        return None


async def _pod_node_input_names(class_type: str) -> set[str] | None:
    """The INPUT names the INSTALLED pod accepts for one ComfyUI node class."""
    probed = await _pod_node_schema(class_type)
    return None if probed is None else probed[0]


# Input names the same picture input has had across ComfyUI H3 builds, best first.
# LIVE EVIDENCE (2026-11-24): the pod's build names it `ref_images` (plural, with
# `ref_videos`/`ref_audios` beside it and an `audio_vae` input), NOT `ref_image_1`.
_MM_REF_IMAGE_KEYS = ("ref_image_1", "reference_image_1", "ref_image", "reference_image",
                      "ref_images", "reference_images", "image_1", "image")
# Picture inputs that are AUTOGROW GROUPS (filled from <prefix>N slot inputs),
# never a single image connection. Passing a link to one of these passes the
# node a raw tensor (seen live 2026-11-24).
_MM_REF_IMAGE_GROUPS = ("ref_images", "reference_images")
_MM_GUIDE_IMAGE_KEYS = ("image", "guide_image", "image_1")


def _repoint_links(workflow: dict[str, Any], old_id: str, new_id: str) -> None:
    """Point every link that used `old_id` at `new_id`, keeping the output slot."""
    for node in workflow.values():
        if not isinstance(node, dict):
            continue
        for key, value in list((node.get("inputs") or {}).items()):
            if isinstance(value, list) and len(value) == 2 and str(value[0]) == str(old_id):
                node["inputs"][key] = [new_id, value[1]]


def _ref_image_input(node_inputs: dict[str, Any]) -> tuple[str | None, Any]:
    """The picture input a reference node carries, and the link it holds.

    A ComfyUI V3 AUTOGROW group (``ref_images``) carries a DICT of
    slot-name -> image, e.g. ``{"ref_image_1": ["20", 0]}``; an older flat build
    carries the slot key directly (``ref_image_1``). Both are returned as
    (key, link) so the fallback rewriter and the schema adapter see the picture
    either way (fix 2026-11-27).
    """
    for k in _MM_REF_IMAGE_KEYS:
        value = node_inputs.get(k)
        if isinstance(value, dict):
            first = next((v for v in value.values()
                          if isinstance(v, list) and len(v) == 2), None)
            if first is not None:
                return k, first
            continue
        if isinstance(value, list) and len(value) == 2:
            return k, value
    key = next((k for k in node_inputs if k in _MM_REF_IMAGE_KEYS), None)
    return key, (node_inputs.get(key) if key else None)


def _guide_for_reference(workflow: dict[str, Any], ref_id: str) -> tuple[str | None, Any]:
    """The frame-0 guide that belongs to ONE reference node, and its picture."""
    for gid, node in workflow.items():
        if not isinstance(node, dict) or node.get("class_type") != "MiniMaxH3AddGuide":
            continue
        inputs = node.get("inputs") or {}
        positive = inputs.get("positive")
        if isinstance(positive, list) and len(positive) == 2 and str(positive[0]) == str(ref_id):
            return gid, inputs.get("image")
    return None, None


def _minimax_legacy_graph(workflow: dict[str, Any], ref_id: str, ref_inputs: dict[str, Any], image_link: Any) -> dict[str, Any]:
    """Rewrite EVERY reference-to-video node into the first_frame shape, in place.

    A long clip is built as one reference node PER SEGMENT, so converting only
    the first left the rest demanding the picture slot the pod rejects (seen
    live 2026-11-24: six segments, node 250 rejected ref_image_1). Each node
    keeps its own id so every latent/positive link stays valid; its matching
    guide's picture becomes first_frame, which keeps the segment chain
    (segment N still starts on segment N-1's last frame).
    """
    ref_ids = [nid for nid, n in list(workflow.items())
               if isinstance(n, dict) and n.get("class_type") == "MiniMaxH3ReferenceToVideo"]
    if not ref_ids:
        return workflow
    converted = 0
    for rid in ref_ids:
        node = workflow[rid]
        node_inputs: dict[str, Any] = dict(node.get("inputs") or {})
        guide_id, guide_image = _guide_for_reference(workflow, rid)
        first_frame = guide_image if guide_image is not None else image_link
        new_inputs: dict[str, Any] = {}
        for key in ("clip", "vae", "prompt", "width", "height", "length"):
            if key in node_inputs:
                new_inputs[key] = node_inputs[key]
        if first_frame is not None:
            new_inputs["first_frame"] = first_frame
        node["class_type"] = "MiniMaxH3ImageToVideo"
        node["inputs"] = new_inputs
        if guide_id is not None:
            _repoint_links(workflow, guide_id, rid)
            workflow.pop(guide_id, None)
        converted += 1
    for guide_id in [gid for gid, n in list(workflow.items())
                     if isinstance(n, dict) and n.get("class_type") == "MiniMaxH3AddGuide"]:
        source = ((workflow.get(guide_id) or {}).get("inputs") or {}).get("positive")
        target = str(source[0]) if isinstance(source, list) and source else ref_ids[0]
        _repoint_links(workflow, guide_id, target)
        workflow.pop(guide_id, None)
    logger.info(
        "[Server] MiniMax H3 video graph rewritten to the first_frame fallback (%d node(s)): the pod's "
        "reference node cannot take a picture. The clip still starts on the attached still.",
        converted,
    )
    return workflow


def _legacy_from_current(workflow: dict[str, Any]) -> dict[str, Any] | None:
    """Rewrite the CURRENT (param-injected) graph to the first_frame shape."""
    ref_ids = [nid for nid, n in workflow.items()
               if isinstance(n, dict) and n.get("class_type") == "MiniMaxH3ReferenceToVideo"]
    if not ref_ids:
        return None
    ref_id = ref_ids[0]
    inputs = dict((workflow.get(ref_id) or {}).get("inputs") or {})
    image_key, image_link = _ref_image_input(inputs)
    return _minimax_legacy_graph(workflow, ref_id, inputs, image_link)


def _minimax_ref_execution_rejection(workflow: dict[str, Any], exc: BaseException) -> bool:
    """True when the pod rejected a MiniMax H3 reference node DURING execution.

    ComfyUI validates /prompt shallowly: it returns a prompt_id for a graph
    whose node inputs it rejects seconds later while executing. That error
    arrives from the progress stream, not from submit_workflow, so the
    submit-time fallback never fires (seen live 2026-11-27: the paid video job
    failed on node 21 with "unexpected keyword argument 'ref_image_1'").
    """
    text = str(exc or "")
    if "MiniMaxH3ReferenceToVideo" not in text:
        return False
    if "unexpected keyword argument" not in text and "execution error" not in text.lower():
        return False
    return any(
        isinstance(node, dict) and node.get("class_type") == "MiniMaxH3ReferenceToVideo"
        for node in (workflow or {}).values()
    )


def _mm_group_for_input(key: str, groups: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    """The autogrow group a picture input belongs to (by its slot prefix)."""
    for gid, group in groups.items():
        if key == gid or str(key).startswith(str(group.get("prefix") or "")):
            return group
    return None


async def _adapt_minimax_reference_graph(workflow: dict[str, Any]) -> dict[str, Any]:
    """Match a built MiniMax H3 video graph to the POD'S installed node schema.

    Each outcome is logged loudly so a version-skew pod is diagnosable at once:
      1. the pod accepts the reference inputs as built -> graph unchanged;
      2. the pod names the picture input differently -> rename it in the graph;
      3. the pod's node cannot take a picture -> first_frame fallback graph.
    """
    if not isinstance(workflow, dict) or not workflow:
        return workflow
    ref_ids = [nid for nid, n in workflow.items()
               if isinstance(n, dict) and n.get("class_type") == "MiniMaxH3ReferenceToVideo"]
    if not ref_ids:
        return workflow
    ref_id = ref_ids[0]
    ref_node = workflow.get(ref_id) or {}
    ref_inputs: dict[str, Any] = dict(ref_node.get("inputs") or {})

    image_key, image_link = _ref_image_input(ref_inputs)

    probed = await _pod_node_schema("MiniMaxH3ReferenceToVideo")
    if probed is not None:
        names, groups = probed
        if not names:
            return _minimax_legacy_graph(workflow, ref_id, ref_inputs, image_link)
        image_group = _mm_group_for_input(image_key, groups) if image_key else None
        if image_group and int(image_group.get("min") or 0) > 1:
            # This job attaches ONE picture, but the pod marks more slots as
            # required — the reference graph cannot be filled at all.
            logger.warning(
                "[Server] The pod's MiniMaxH3ReferenceToVideo requires at least %d reference pictures in '%s' "
                "but this job supplies one — falling back to the first_frame graph so the video still generates.",
                image_group["min"], image_key,
            )
            return _minimax_legacy_graph(workflow, ref_id, ref_inputs, image_link)
        if image_key and image_key in names:
            logger.info("[Server] The pod's MiniMaxH3ReferenceToVideo accepts '%s' — the video graph is unchanged.", image_key)
        else:
            target = next((k for k in _MM_REF_IMAGE_KEYS if k in names), None)
            group = groups.get(target) if target else None
            if target and image_link is not None and group:
                # The pod's picture input is an AUTOGROW GROUP, whose slots are
                # named by its template (<prefix>1, <prefix>2, ...). A slot may
                # only be used when the pod's own schema LISTS that slot: a pod
                # that advertises the group but not the slot does not fold the
                # slot into the dict the node reads, and ComfyUI then rejects it
                # with "unexpected keyword argument" (seen live 2026-11-24). The
                # first_frame graph is the proven-working shape on such a pod.
                slot = f"{group['prefix']}1"
                if int(group.get("min") or 0) > 1:
                    # This job attaches ONE picture, but the pod marks more slots
                    # as required — the reference graph cannot be filled at all.
                    logger.warning(
                        "[Server] The pod's MiniMaxH3ReferenceToVideo requires at least %d reference pictures in '%s' "
                        "but this job supplies one — falling back to the first_frame graph so the video still generates.",
                        group["min"], target,
                    )
                    return _minimax_legacy_graph(workflow, ref_id, ref_inputs, image_link)
                # A slot may be used ONLY when the pod's own schema LISTS it. A
                # pod that advertises the group but not the slot rejects that
                # slot DURING EXECUTION (ComfyUI returns a prompt_id, then fails
                # the node with "unexpected keyword argument" — seen live
                # 2026-11-27), after the submit-time fallback has already passed.
                # Such a pod uses the proven first_frame shape instead; the clip
                # still starts on the attached still.
                # The node's group input is a DICT of slot-name -> image. The
                # flat per-slot key is NOT accepted by the V3 API: the group
                # stays empty and the stray key reaches execute() as a keyword
                # (verified 2026-11-27 against comfy_extras/nodes_minimax_h3.py
                # and comfy_api/latest/_io.py). Write the nested dict so the pod
                # keeps the identity reference.
                audio_loader = None
                if "audio_vae" in names:
                    audio_loader = next(
                        (nid for nid, n in workflow.items()
                         if isinstance(n, dict) and n.get("class_type") == "VAELoader"
                         and "audio_vae" in str((n.get("inputs") or {}).get("vae_name") or "")),
                        None,
                    )
                for rid in ref_ids:
                    node_i: dict[str, Any] = dict((workflow.get(rid) or {}).get("inputs") or {})
                    old_key, old_link = _ref_image_input(node_i)
                    if old_link is None:
                        continue
                    if old_key and old_key != target:
                        node_i.pop(old_key, None)
                    node_i[target] = {slot: old_link}
                    if audio_loader:
                        node_i.setdefault("audio_vae", [audio_loader, 0])
                    workflow[rid]["inputs"] = node_i
                logger.info(
                    "[Server] The pod's MiniMaxH3ReferenceToVideo takes its picture group '%s' as a dict — wired "
                    "slot '%s' on %d node(s) so the video keeps the identity reference.",
                    target, slot, len(ref_ids),
                )
            elif target and image_link is not None and target not in _MM_REF_IMAGE_GROUPS:
                for rid in ref_ids:
                    node_i = dict((workflow.get(rid) or {}).get("inputs") or {})
                    old_key, old_link = _ref_image_input(node_i)
                    if old_link is None:
                        continue
                    node_i[target] = old_link
                    if old_key and old_key != target:
                        node_i.pop(old_key, None)
                    workflow[rid]["inputs"] = node_i
                logger.info(
                    "[Server] The pod's MiniMaxH3ReferenceToVideo names the picture input '%s' (not '%s') — renamed it on %d node(s).",
                    target, image_key or "?", len(ref_ids),
                )
            else:
                logger.warning(
                    "[Server] The pod's MiniMaxH3ReferenceToVideo accepts none of the known picture inputs (it accepts: %s) "
                    "— falling back to the first_frame graph so the video still generates.",
                    ", ".join(sorted(names)) or "(none)",
                )
                return _minimax_legacy_graph(workflow, ref_id, ref_inputs, image_link)

    guide_ids = [nid for nid, n in workflow.items()
                 if isinstance(n, dict) and n.get("class_type") == "MiniMaxH3AddGuide"]
    if guide_ids:
        guide_names = await _pod_node_input_names("MiniMaxH3AddGuide")
        if guide_names is not None:
            for guide_id in guide_ids:
                guide_node = workflow.get(guide_id) or {}
                guide_inputs: dict[str, Any] = dict(guide_node.get("inputs") or {})
                guide_key = next((k for k in guide_inputs if k in _MM_GUIDE_IMAGE_KEYS), None)
                if guide_key and guide_key in guide_names:
                    continue
                target = next((k for k in _MM_GUIDE_IMAGE_KEYS if k in guide_names), None)
                if target and guide_key:
                    guide_inputs[target] = guide_inputs.pop(guide_key)
                    guide_node["inputs"] = guide_inputs
                    logger.info("[Server] The pod's MiniMaxH3AddGuide names the picture input '%s' — renamed it in the graph.", target)
                else:
                    source = guide_inputs.get("positive")
                    _repoint_links(workflow, guide_id, str(source[0]) if isinstance(source, list) and source else ref_id)
                    workflow.pop(guide_id, None)
                    logger.warning(
                        "[Server] The pod's MiniMaxH3AddGuide cannot take the frame-0 picture (it accepts: %s) — the "
                        "anchor was dropped; the reference conditioning still holds the look.",
                        ", ".join(sorted(guide_names)) or "(none)",
                    )
    return workflow


def _repair_carry_guides_sync(workflow: dict[str, Any], guide_names: set[str]) -> int:
    """Carry pieces of a long H3 / hybrid clip are anchored by a MiniMaxH3AddGuide that holds the previous piece's last frames.
    If the pod's guide node cannot take a picture (none of the known picture inputs), dropping it would leave the piece with NO
    anchor. Instead: the piece's MiniMaxH3ImageToVideo gets first_frame = the previous piece's LAST frame, the guide is removed,
    and the piece's save node is told to drop 1 overlap frame (the single-frame value). Returns how many pieces were repaired."""
    if any(k in guide_names for k in _MM_GUIDE_IMAGE_KEYS):
        return 0
    fixed = 0
    for gid, node in list(workflow.items()):
        if not isinstance(node, dict) or node.get("class_type") != "MiniMaxH3AddGuide":
            continue
        meta = node.get("_meta") or {}
        if not meta.get("crd_carry_guide"):
            continue
        inputs = node.get("inputs") or {}
        pos = inputs.get("positive")
        img = inputs.get("image")
        src = workflow.get(str(pos[0])) if isinstance(pos, list) and pos else None
        carry = workflow.get(str(img[0])) if isinstance(img, list) and img else None
        if not (isinstance(src, dict) and src.get("class_type") in ("MiniMaxH3ImageToVideo", "MiniMaxH3ReferenceToVideo")
                and isinstance(carry, dict) and carry.get("class_type") == "ImageFromBatch"):
            logger.warning("[Server] Carry guide %s cannot be replaced by a first frame (its piece is not a plain MiniMaxH3ImageToVideo) - left to the generic guide handling.", gid)
            continue
        c_in = carry.get("inputs") or {}
        last_id = f"{img[0]}f"
        workflow[last_id] = {"class_type": "ImageFromBatch", "inputs": {
            "image": c_in.get("image"), "batch_index": int(c_in.get("batch_index") or 0) + max(1, int(c_in.get("length") or 1)) - 1, "length": 1}}
        if src.get("class_type") == "MiniMaxH3ReferenceToVideo":
            # The reference node has no first-frame input (ComfyUI comfy_extras/nodes_minimax_h3.py), so this piece becomes a plain
            # image-to-video piece (same prompt, size and length) anchored on the previous piece's last frame.
            r_in = src.get("inputs") or {}
            src["class_type"] = "MiniMaxH3ImageToVideo"
            src["inputs"] = {k: r_in.get(k) for k in ("clip", "vae", "prompt", "width", "height", "length") if k in r_in}
            logger.warning(
                "[Server] Piece node %s: the identity reference picture is NOT used for this piece (MiniMaxH3ReferenceToVideo has no first-frame input) - "
                "it was switched to MiniMaxH3ImageToVideo anchored on the previous piece's last frame; same prompt, size and length.", pos[0])
        src.setdefault("inputs", {})["first_frame"] = [last_id, 0]
        _repoint_links(workflow, gid, str(pos[0]))
        workflow.pop(gid, None)
        save = workflow.get(str(meta.get("crd_save") or ""))
        if isinstance(save, dict):
            sm = save.setdefault("_meta", {})
            before = sm.get("crd_overlap_drop")
            sm["crd_overlap_drop"] = 1
            sm["crd_carry"] = 1
        else:
            before = "?"
        fixed += 1
        logger.warning(
            "[Server] The pod's MiniMaxH3AddGuide cannot take the carried frames (it accepts: %s) - piece node %s is anchored on the previous piece's last frame "
            "instead (first_frame = frame %s of the previous piece); its save node %s now drops 1 overlap frame (was %s).",
            ", ".join(sorted(guide_names)) or "(none)", pos[0], workflow[last_id]["inputs"]["batch_index"], meta.get("crd_save"), before,
        )
    return fixed


async def _adapt_carry_guides(workflow: dict[str, Any]) -> dict[str, Any]:
    """Ask the pod what its MiniMaxH3AddGuide accepts and repair carry pieces whose guide cannot take the picture."""
    if not any(isinstance(n, dict) and n.get("class_type") == "MiniMaxH3AddGuide" and (n.get("_meta") or {}).get("crd_carry_guide")
               for n in workflow.values()):
        return workflow
    names = await _pod_node_input_names("MiniMaxH3AddGuide")
    if names is None:
        return workflow
    _repair_carry_guides_sync(workflow, names)
    return workflow


def _svi_fallback_sync(workflow: dict[str, Any], node_present: bool) -> int:
    """A Wan 2.2 long video continued with the Stable Video Infinity node. When the pod does NOT have that node, rewrite each SVI piece
    as a plain last-frame I2V piece: WanImageToVideo(start_image = previous piece's last frame), the SVI LoRAs bypassed, and the
    piece's save node told to drop 1 overlap frame instead of the SVI overlap. Returns how many pieces were rewritten."""
    if node_present:
        return 0
    svi_ids = [nid for nid, n in workflow.items() if isinstance(n, dict) and n.get("class_type") == "WanImageToVideoSVIPro"]
    if not svi_ids:
        return 0
    vae = None
    for n in workflow.values():
        if isinstance(n, dict) and n.get("class_type") == "VAEDecode":
            vae = (n.get("inputs") or {}).get("vae")
            break
    for nid in svi_ids:
        node = workflow[nid]
        meta = node.get("_meta") or {}
        old = node.get("inputs") or {}
        node["class_type"] = "WanImageToVideo"
        node["inputs"] = {"positive": old.get("positive"), "negative": old.get("negative"), "vae": vae,
                          "width": int(meta.get("crd_width") or 0), "height": int(meta.get("crd_height") or 0),
                          "length": old.get("length"), "batch_size": 1, "start_image": meta.get("crd_fallback_start")}
        save = workflow.get(str(meta.get("crd_save") or ""))
        before = None
        if isinstance(save, dict):
            sm = save.setdefault("_meta", {})
            before = sm.get("crd_overlap_drop")
            sm["crd_overlap_drop"] = 1
            sm["crd_carry"] = 1
    for lid in [nid for nid, n in list(workflow.items()) if isinstance(n, dict) and (n.get("_meta") or {}).get("crd_svi_lora")]:
        src = (workflow[lid].get("inputs") or {}).get("model")
        if isinstance(src, list) and len(src) == 2:
            _repoint_links(workflow, lid, str(src[0]))
            workflow.pop(lid, None)
    logger.warning(
        "[Server] The pod does NOT have the Stable Video Infinity node (WanImageToVideoSVIPro, ComfyUI-KJNodes): %d piece(s) rewritten to a plain "
        "last-frame I2V continuation (SVI LoRAs bypassed, each join drops 1 repeated frame instead of the SVI overlap). The clip still generates, "
        "but the motion speed carries across joins less well.", len(svi_ids),
    )
    return len(svi_ids)


async def _adapt_wan_svi_graph(workflow: dict[str, Any]) -> dict[str, Any]:
    """Probe the pod for the SVI node; rewrite to the plain last-frame chain when it is missing (see _svi_fallback_sync)."""
    if not any(isinstance(n, dict) and n.get("class_type") == "WanImageToVideoSVIPro" for n in workflow.values()):
        return workflow
    probed = await _pod_node_schema("WanImageToVideoSVIPro")
    if probed is None:
        return workflow
    _svi_fallback_sync(workflow, bool(probed[0]))
    return workflow


def _pseudo_pack_fallback_sync(workflow: dict[str, Any], node_present: bool) -> int:
    """A pseudo-hybrid job in 'pack' mode uses the community node MiniMaxH3RefineFL2VA. When the pod does NOT have it, replace each such
    node with the 'core' refine front end (VAEEncode + the audio half of an empty H3 latent) so the film still renders. Returns the
    number of nodes replaced."""
    if node_present:
        return 0
    from backend.recipe_library import pseudo_core_refine_nodes
    ids = [nid for nid, n in workflow.items() if isinstance(n, dict) and n.get("class_type") == "MiniMaxH3RefineFL2VA"]
    for nid in ids:
        node = workflow[nid]
        old = node.get("inputs") or {}
        length = int((node.get("_meta") or {}).get("crd_length") or 0)
        pos, lat = pseudo_core_refine_nodes(workflow, f"{nid}c", old.get("clip"), old.get("vae"), old.get("prompt"), old.get("images"),
                                            int(old.get("width") or 0), int(old.get("height") or 0), length)
        for other in workflow.values():
            if not isinstance(other, dict):
                continue
            for k, v in list((other.get("inputs") or {}).items()):
                if isinstance(v, list) and len(v) == 2 and str(v[0]) == str(nid):
                    other["inputs"][k] = pos if v[1] == 0 else lat
        workflow.pop(nid, None)
    if ids:
        logger.warning(
            "[Server] The pod does NOT have the community node MiniMaxH3RefineFL2VA (ComfyUI-MiniMaxH3-Refine): %d pseudo-hybrid piece(s) switched "
            "from 'pack' mode to 'core' mode (the converted Wan frames are encoded with the H3 video VAE instead). The clip still generates.", len(ids),
        )
    return len(ids)


async def _adapt_pseudo_refine_pack(workflow: dict[str, Any]) -> dict[str, Any]:
    """Probe the pod for MiniMaxH3RefineFL2VA; fall back to the core refine front end when it is missing."""
    if not any(isinstance(n, dict) and n.get("class_type") == "MiniMaxH3RefineFL2VA" for n in workflow.values()):
        return workflow
    probed = await _pod_node_schema("MiniMaxH3RefineFL2VA")
    if probed is None:
        return workflow
    _pseudo_pack_fallback_sync(workflow, bool(probed[0]))
    return workflow


@app.post("/api/generate")
async def generate(req: GenerateRequest) -> dict[str, Any]:
    """Submit a workflow to the pod's ComfyUI and stream progress over /api/ws/progress."""
    _requested_at = time.time()

    # REQUEST ATTRIBUTION (user mandate 2026-08-31): log WHO is generating and
    # with WHICH workflow/recipe at the very start, so a "wrong workflow was
    # used" failure is diagnosable from the log alone. The agent loop calls this
    # endpoint in-process (no access-log line), so without this line a
    # frontend-vs-agent generate was indistinguishable.
    logger.info(
        "[Server] Generate requested: workflow=%s recipe_id=%s params=%s",
        req.workflow or "(none)", req.recipe_id or "(none)",
        {k: (str(v)[:80] if k in ("prompt", "negative_prompt") else v) for k, v in (req.params or {}).items()},
    )

    if not session_ctx.current():   # the queue worker calls this already bound to the job's session
        _bind_pod_request(req.session_id, "POST /api/generate")

    # READINESS GATE (fix 2026-08-31, seen live 2026-08-30 23:51:10): the AI
    # proposed launch_pod + generate as separate action cards and the frontend
    # fired generate ~3 s after pod creation while ComfyUI was still booting.
    # The old code raised 409 "Pod is not running (status: starting)" BEFORE the
    # readiness wait below could run, so the wait never got a chance. Now a pod
    # that is running/creating/starting WAITS for ComfyUI (up to 15 min) instead
    # of rejecting; only a genuinely absent pod hard-fails.
    if runpod_manager.state.status not in ("running", "creating", "starting", "ready") or not runpod_manager.state.proxy_base_url:
        raise HTTPException(status_code=409, detail=f"Pod is not running (status: {runpod_manager.state.status}). Start a pod first.")

    # Check and reserve for THIS session with no await in between.
    sid = session_ctx.require()
    if sid in _generation_busy:
        raise HTTPException(status_code=409, detail="A generation is already in progress. Wait for it to finish.")
    _generation_busy[sid] = req.recipe_id or req.workflow or "generation"
    held: dict[str, Any] = {}   # what _generate_reserved created: its ComfyUI client and task
    try:
        return await _generate_reserved(req, sid, held, _requested_at)
    finally:
        if not held.get("task"):   # no background task took over: release and close here
            _generation_busy.pop(sid, None)
            if held.get("client"):
                await held["client"].close()


async def _generate_reserved(req: GenerateRequest, sid: str, held: dict[str, Any], _requested_at: float) -> dict[str, Any]:
    """The rest of generate(), run while session `sid` holds the generation reservation."""
    # READINESS GUARD (fix 2026-08-25, seen live): the plan executor can reach
    # generate before a freshly-launched pod's ComfyUI is accepting requests —
    # the log showed an HTTP 404 on /prompt (proxy up, API not). Wait here for
    # ComfyUI to confirm it is accepting before we even build the workflow.
    if not runpod_manager.state.comfy_ready:
        logger.warning("[Server] Generate requested but ComfyUI is not ready yet (status=%s) — waiting before submitting (seen live: 404 on /prompt).", runpod_manager.state.status)
        # BOOT-PROGRESS RELAY (fix 2026-09-20, seen live 17:15 run): the manual
        # generate path used to wait BLIND (no on_progress) — no download
        # progress and NO STALL POPUP during a slow boot. Pass the shared relay
        # so the Live Progress panel + stall popup work here exactly like the
        # pod-start path.
        ready = await runpod_manager.wait_until_comfy_ready(timeout=900.0, on_progress=_relay_boot_progress)
        if not ready:
            raise HTTPException(status_code=409, detail="ComfyUI did not become ready in time — generation cancelled.")
        logger.info("[Server] ComfyUI became ready — proceeding with generation.")

    # PER-JOB MODEL SET (generation queue, 2026-09-21): the queue worker passes
    # the job's OWN models so each queued image can use a different model set.
    # When absent, fall back to the global queued_models (manual/legacy path).
    # Every queued_models read below uses this single source so a per-job set
    # flows through the fresh-workflow builder, the model-set preflight, the
    # loader alignment, and the LoRA chain consistently.
    queued_source: list[dict[str, Any]] = (
        [dict(m) for m in (req.models or [])]
        if req.models is not None
        else [dict(m) for m in (runpod_manager.state.queued_models or [])]
    )

    # SOURCE OF THE GRAPH: a recipe's OWN stored graph (recipe-driven
    # generation, 2026-08-26) OR a library workflow (AI-created or extracted
    # from an imported image/video). User mandate 2026-08-26: the ONLY allowed
    # generation sources are library workflows — the old workflows/*.json
    # template files are no longer used. When a recipe is selected, its pruned
    # API-format graph is submitted verbatim — the recipe already contains its
    # LoraLoader nodes, so the LoRA chain insertion below is skipped for it.
    is_recipe = bool(req.recipe_id)
    # AGENT-SUPPLIED INLINE GRAPH (Layer 1, 2026-11-27): the agent may attach a
    # complete API-format graph to a job (params["_inline_graph"]). It is used
    # exactly as supplied and the app's builder is skipped — this is what lets
    # ANY checkpoint, ANY LoRAs and ANY custom-node pack run without app code for
    # that architecture. The graph pre-flight below still validates it first.
    _inline_graph = (req.params or {}).get("_inline_graph")
    if isinstance(_inline_graph, dict) and _inline_graph:
        workflow = _inline_graph
        logger.info(
            "[Server] Generation from an AGENT-SUPPLIED INLINE GRAPH (%d node(s)) — the app's builder is skipped and the graph is submitted exactly as supplied.",
            len(workflow),
        )
    elif is_recipe:
        from backend.recipe_library import get_recipe_full
        recipe = get_recipe_full(req.recipe_id)
        if not recipe or not recipe.get("workflow_graph"):
            logger.error("[Server] Recipe not found or has no graph: %s (expected a saved recipe with a workflow graph).", req.recipe_id)
            raise HTTPException(status_code=404, detail=f"Recipe '{req.recipe_id}' not found or has no workflow graph.")
        workflow = recipe["workflow_graph"]
        logger.info("[Server] Generation from RECIPE %s '%s' (%d node(s)) — using the recipe's own stored graph, not a template.",
                    req.recipe_id, recipe.get("name") or req.recipe_id, len(workflow))
    else:
        # NO PRESELECTED WORKFLOW (user mandate 2026-08-31): the app starts
        # with no workflow selected — the AI ALWAYS builds a fresh workflow
        # from the queued models for the prompt. Stored workflows are read-only
        # reference material and are only run through use_recipe (a recipe's own
        # stored graph). So when req.workflow is empty, build a fresh graph from
        # the queued models + the submitted params. This also makes the manual
        # Generate button work after the AI queues models.
        if not req.workflow:
            from backend.recipe_library import build_workflow_from_models, DEFAULT_IMAGE_SETTINGS as _DEF_IMG
            _p = dict(req.params or {})
            # REFERENCE IMAGE (user request 2026-10-02): upload the attached
            # picture to the pod's ComfyUI input folder so the fresh-workflow
            # builder can reference it with a LoadImage node (img2img).
            ref_pod_name = ""
            # REFERENCE SHEET ON A VIDEO (user request 2026-11-24): a sheet is a
            # grid of several photos, not a scene. This pod's video node cannot
            # take several reference pictures, so it would use the sheet as the
            # FIRST FRAME — a grid would appear on screen. Start the clip from the
            # sheet's FIRST source photo instead, and say so loudly.
            _ref_name = req.reference_image
            _sheet_meta = None
            try:
                from backend.reference_images import reference_sheet_meta
                _sheet_meta = reference_sheet_meta(_ref_name) if _ref_name else None
            except Exception:
                _sheet_meta = None
            if _sheet_meta and bool((req.params or {}).get("frames")):
                _sources = [s for s in (_sheet_meta.get("sources") or []) if isinstance(s, str)]
                if _sources:
                    logger.warning(
                        "[Server] The attached reference is a reference sheet (%d photos). The pod's video node "
                        "cannot take several reference pictures, so the video starts from the sheet's FIRST photo "
                        "'%s' instead of the grid. Use the sheet as an IMAGE reference (or generate a still from it, "
                        "then animate that still) to use every angle.",
                        int(_sheet_meta.get("count") or len(_sources)), _sources[0],
                    )
                    _ref_name = _sources[0]
            if _ref_name:
                from backend.reference_images import resolve_reference_path
                _ref_local = resolve_reference_path(_ref_name)
                if not _ref_local:
                    raise HTTPException(status_code=400, detail=f"Reference image '{_ref_name}' was not found in the local store.")
                _ref_client = ComfyClient(runpod_manager.state.proxy_base_url)
                try:
                    ref_pod_name = await _ref_client.upload_image(_ref_local)
                finally:
                    await _ref_client.close()
                _ref_is_video = bool(_p.get("frames"))
                logger.info(
                    "[Server] Reference image '%s' uploaded to the pod as '%s' (%s).",
                    _ref_name, ref_pod_name,
                    "video first frame" if _ref_is_video else "img2img",
                )
                if _ref_is_video:
                    # VIDEO CANVAS (2026-11-24): a video's canvas follows the
                    # video FAMILY grid, not the reference picture's shape — the
                    # img2img 2 MP match below would make an off-spec video
                    # canvas (MiniMax must be a multiple of 32, short edge up to
                    # 768). MiniMax resizes the first frame to the canvas itself.
                    logger.info(
                        "[Server] Video job with a reference picture: keeping the video canvas %sx%s (the picture is the first frame; the family grid governs the size).",
                        _p.get("width"), _p.get("height"),
                    )
                else:
                    # MATCH THE CANVAS TO THE REFERENCE (fix 2026-10-02, seen live):
                    # img2img must NOT stretch the reference. A tall portrait on a
                    # landscape 2048x1152 canvas produced a mangled torso close-up.
                    # Read the picture's real shape and set the canvas to it (scaled
                    # to ~2 MP, multiples of 16), overriding the AI's chosen size.
                    from backend.reference_images import image_dimensions, canvas_for_reference
                    _dims = image_dimensions(_ref_local)
                    if _dims:
                        _cw, _ch = canvas_for_reference(_dims)
                        _p["width"], _p["height"] = _cw, _ch
                        logger.info(
                            "[Server] img2img canvas matched to the reference image %dx%d -> %dx%d (so the reference is not stretched).",
                            _dims[0], _dims[1], _cw, _ch,
                        )
                    else:
                        logger.warning("[Server] Could not read the reference image's dimensions — using the AI's canvas %sx%s (the reference may be stretched).", _p.get("width"), _p.get("height"))
            # FACE REFERENCE (Stage 2, user request 2026-10-02): upload the face
            # picture to the pod too; the fresh-workflow builder puts it into a
            # ReActorFaceSwap node after the VAE decode. The face-swap model
            # files + node pack must be on the pod — the queue path adds them to
            # the job's model set (live-download), and the launch path adds them
            # to the bootstrap (see backend/face_swap.py).
            face_pod_name = ""
            if req.face_reference:
                from backend.reference_images import resolve_reference_path as _fip
                _face_local = _fip(req.face_reference)
                if not _face_local:
                    raise HTTPException(status_code=400, detail=f"Face reference image '{req.face_reference}' was not found in the local store.")
                # FACE CROP + UPSCALE (user request 2026-11-26): a reference picture is
                # often a full-body shot, so the face the swap reads is small. Crop the
                # face out and upscale it so the swap gets a big, clean source face.
                try:
                    from backend.face_crop import crop_face_for_swap as _crop_face
                    _face_local = _crop_face(_face_local)
                except Exception as _fc_exc:
                    logger.warning("[Server] Face crop skipped (%s) — using the reference picture as-is.", _fc_exc)
                _face_client = ComfyClient(runpod_manager.state.proxy_base_url)
                try:
                    face_pod_name = await _face_client.upload_image(_face_local)
                finally:
                    await _face_client.close()
                logger.info("[Server] Face reference '%s' uploaded to the pod as '%s' (ReActor face swap).", req.face_reference, face_pod_name)
            # FACE IDENTITIES (user request 2026-10-02, "images with other
            # people"): upload EVERY identity picture the user attached, in order.
            # The builder chains one face swap per picture and tells each swap
            # which face in the generated image to replace, so two pictures put
            # two specific real people into one image. Each picture needs the
            # same face-swap files + node pack that req.face_reference needs (the
            # queue path adds them to the job's model set, the launch path adds
            # them to the bootstrap — see backend/face_identity.py).
            identity_pod_names: list[str] = []
            _identity_names = normalize_identities(req.face_identities)
            for _identity_name in _identity_names:
                from backend.reference_images import resolve_reference_path as _idip
                _identity_local = _idip(_identity_name)
                if not _identity_local:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Identity picture '{_identity_name}' was not found in the local store.",
                    )
                # FACE CROP + UPSCALE (user request 2026-11-26): same reason as the face
                # reference above — give each swap a big, clean source face.
                try:
                    from backend.face_crop import crop_face_for_swap as _crop_identity
                    _identity_local = _crop_identity(_identity_local)
                except Exception as _ic_exc:
                    logger.warning("[Server] Face crop skipped for identity '%s' (%s) — using it as-is.", _identity_name, _ic_exc)
                _identity_client = ComfyClient(runpod_manager.state.proxy_base_url)
                try:
                    _identity_pod_name = await _identity_client.upload_image(_identity_local)
                finally:
                    await _identity_client.close()
                identity_pod_names.append(_identity_pod_name)
                logger.info(
                    "[Server] Identity picture %d of %d '%s' uploaded to the pod as '%s'.",
                    len(identity_pod_names), len(_identity_names), _identity_name, _identity_pod_name,
                )
            # CONTROL REFERENCE (Stage 4, 2026-10-02): upload the pose picture;
            # the builder puts it through DWPreprocessor into the Krea-2 control
            # graph. The control LoRA + node packs must be on the pod (the queue
            # path adds them to the job's model set; the launch path adds them
            # to the bootstrap — see backend/control_net.py).
            last_frame_pod_name = ""
            _last_frame_name = str(_p.get("last_frame_image") or "").strip()
            if _last_frame_name and bool(_p.get("frames")):
                from backend.reference_images import resolve_reference_path as _lfip
                _lf_local = _lfip(_last_frame_name)
                if not _lf_local:
                    raise HTTPException(status_code=400, detail=f"Last-frame reference image '{_last_frame_name}' was not found in the local store.")
                _lf_client = ComfyClient(runpod_manager.state.proxy_base_url)
                try:
                    last_frame_pod_name = await _lf_client.upload_image(_lf_local)
                finally:
                    await _lf_client.close()
                logger.info("[Server] Last-frame reference '%s' uploaded to the pod as '%s'.", _last_frame_name, last_frame_pod_name)
            control_pod_name = ""
            if req.control_reference:
                from backend.reference_images import resolve_reference_path as _cip
                _ctrl_local = _cip(req.control_reference)
                if not _ctrl_local:
                    raise HTTPException(status_code=400, detail=f"Control reference image '{req.control_reference}' was not found in the local store.")
                _ctrl_client = ComfyClient(runpod_manager.state.proxy_base_url)
                try:
                    control_pod_name = await _ctrl_client.upload_image(_ctrl_local)
                finally:
                    await _ctrl_client.close()
                logger.info("[Server] Control reference '%s' uploaded to the pod as '%s' (Krea-2 pose ControlNet).", req.control_reference, control_pod_name)
            queued = [dict(m) for m in queued_source]
            if not queued:
                logger.error("[Server] No workflow selected and no models queued — cannot build a workflow. Queue models first (add_model / use_recipe).")
                raise HTTPException(status_code=409, detail="No workflow is selected and no models are queued. Queue models first (add_model / use_recipe) — a pod with no models cannot generate.")
            # REQUIRED-TYPE CHECK (fix 2026-08-31, seen live): a diffusion-model
            # set MUST also have a text encoder + vae queued, or the fresh graph
            # would be incomplete. Fail fast with a clear message.
            # KREA-2 (fix 2026-09-01, seen live 2026-08-31 23:11/23:28): a Krea-2
            # "checkpoint" is a raw UNET diffusion model — build_workflow_from_models
            # reclassifies it as diffusion_models, so the SAME required-type check
            # must apply here (a Krea-2 checkpoint without a text encoder + vae
            # would build a graph that hangs forever on CheckpointLoaderSimple).
            from backend.recipe_library import _is_krea2_diffusion
            types = {str(m.get("type") or "").lower() for m in queued}
            has_diffusion = "diffusion_models" in types or any(
                str(m.get("type") or "").lower() == "checkpoints"
                and _is_krea2_diffusion(str(m.get("filename") or ""))
                for m in queued
            )
            if has_diffusion:
                missing = [t for t in ("text_encoders", "vae") if t not in types]
                if missing:
                    logger.error("[Server] A diffusion-model set requires text_encoders + vae queued too — missing: %s. Queue them first.", missing)
                    raise HTTPException(
                        status_code=409,
                        detail="A diffusion model (UNETLoader) REQUIRES a text encoder (CLIPLoader) AND a vae (VAELoader) to be queued too. Queue the missing type(s) first: " + ", ".join(missing),
                    )
            # VIDEO MODEL WITHOUT A LENGTH (2026-12-23, run 11): a video-only checkpoint with no frame count
            # used to build a 7-node STILL graph and ComfyUI failed with "clip input is invalid: None".
            # Fail clearly instead of building the wrong graph. Still models are never touched.
            try:
                from backend.recipe_library import _detect_video_family as _dvf_guard
                _guard_names = [str(m.get("filename") or "") for m in queued
                                if str(m.get("type") or "").lower() in ("checkpoints", "diffusion_models", "unet")]
                _guard_fam = _dvf_guard(_guard_names) if _guard_names else ""
                _guard_frames = int(float(_p.get("frames") or 0))
            except Exception as _g_exc:
                logger.warning("[Server] Video length check skipped (%s) - proceeding.", _g_exc)
                _guard_fam, _guard_frames = "", 1
            if _guard_fam and _guard_frames <= 0 and not _p.get("_inline_graph"):
                logger.error("[Server] Video model (%s family: %s) needs a length - expected frames > 0, found %s. Not building a still graph.",
                             _guard_fam, ", ".join(_guard_names), _p.get("frames"))
                raise HTTPException(
                    status_code=400,
                    detail=f"Video model {', '.join(_guard_names)} needs a length (frames) - the plan gave none. "
                           "Ask the AI to resend the plan with frames or seconds on the video job.",
                )
            interp_model_name = next(
                (str(m.get("filename") or "") for m in queued
                 if str(m.get("type") or "").lower() == "frame_interpolation"),
                "",
            )
            from backend.generation_queue import load_wan_output_fps_setting as _wofs
            _wan_out_fps = int(_p.get("wan_output_fps") or 0) or _wofs()
            logger.info("[VideoSpeed] Wan output fps for this job: %s (job value or the app setting; RIFE model queued: %s).",
                        _wan_out_fps, interp_model_name or "none")
            workflow = build_workflow_from_models(
                models=queued,
                prompt=str(_p.get("prompt") or ""),
                negative_prompt=str(_p.get("negative_prompt") or ""),
                steps=int(_p.get("steps") or _DEF_IMG["steps"]),
                cfg=float(_p.get("cfg") or _DEF_IMG["cfg"]),
                sampler=str(_p.get("sampler") or _DEF_IMG["sampler"]),
                scheduler=str(_p.get("scheduler") or _DEF_IMG["scheduler"]),
                # RESOLUTION ALWAYS FOLLOWS THE MODEL (user mandate 2026-09-20):
                # 0 = let build_workflow_from_models use the SELECTED model's max
                # at 16:9 (Krea-2 -> 2K 2048x1152 since 2026-09-20).
                width=int(_p.get("width") or 0),
                height=int(_p.get("height") or 0),
                seed=int(_p.get("seed") or 0),
                denoise=float(_p.get("denoise") or 1.0),
                reference_image=ref_pod_name,
                last_frame_image=last_frame_pod_name,
                face_swap_reference=face_pod_name,
                control_reference=control_pod_name,
                face_identities=identity_pod_names,
                frames=int(_p.get("frames") or 0),
                fps=float(_p.get("fps") or 0.0),
                # LONG-VIDEO SEGMENTATION (2026-11-24, user mandate): the
                # per-segment frame count planned at enqueue time. The graph
                # builder splits the clip into that many-frame segments chained
                # last-frame->first-frame and joins them into ONE mp4.
                segment_frames=int(_p.get("_video_segment_frames") or 0),
                # VIDEO QUALITY STAGES (2026-11-27): identity hold on Wan I2V,
                # an optional same-model detail pass, and optional frame
                # interpolation (the interpolation model must be queued).
                hold_identity=bool(_p.get("hold_identity")),
                refine=float(_p.get("refine") or 0.0),
                interpolate=int(_p.get("interpolate") or 0),
                interpolate_model=interp_model_name,
                # VIDEO UPSCALE (2026-12-22): unset = automatic (-1), 0 = off, else a size factor.
                upscale=(float(_p.get("upscale")) if _p.get("upscale") not in (None, "") else -1.0),
                # VIDEO UPSCALER CHOICE (2026-12-22): flashvsr (default) / seedvr2 / lanczos / off, plus optional test sub-options.
                upscaler=str(_p.get("upscaler") or ""),
                upscaler_preset=str(_p.get("upscaler_preset") or ""),
                upscaler_model=str(_p.get("upscaler_model") or ""),
                # WAN OUTPUT FPS (2026-12-22): app setting (default 24); a job's own value wins. Wan only; H3 stays 24 fps native.
                wan_output_fps=_wan_out_fps,
                # TIMED BEATS PER PIECE (Long-form 14): optional list of {start_s, text}; validated in the builder.
                piece_beats=_p.get("piece_beats"),
                # PSEUDO-HYBRID (Long-form 15): refine strength / mode / sound pass (only the pseudo-hybrid family reads them).
                pseudo_refine_denoise=(float(_p.get("pseudo_refine_denoise")) if _p.get("pseudo_refine_denoise") not in (None, "") else 0.12),
                pseudo_refine_mode=str(_p.get("pseudo_refine_mode") or "core"),
                pseudo_sound=(str(_p.get("pseudo_sound")).strip().lower() in ("1", "true", "yes", "on")),
            )
            logger.info("[Server] Generation from FRESH WORKFLOW built from the %d queued model(s) (no pre-existing workflow selected).", len(queued))
            # VIDEO FACE SWAP (Long-form 11): optional ReActor swap on the decoded frames of each video piece (before
            # interpolation/upscale). The plan's video_face_swap (carried in the job params) beats the app setting.
            if int(_p.get("frames") or 0) > 0 and face_pod_name:
                from backend.generation_queue import load_video_face_swap_setting as _vfs_setting
                _vfs_plan = _p.get("video_face_swap")
                if isinstance(_vfs_plan, bool):
                    _vfs_on, _vfs_src = _vfs_plan, "the plan"
                else:
                    _vfs_on, _vfs_src = bool(_vfs_setting()), "the app setting"
                if _vfs_on:
                    from backend.face_swap import add_video_face_swap as _add_vfs
                    _vfs_n = _add_vfs(workflow, face_pod_name)
                    logger.info("[Server] Video face swap is ON (from %s): %d swap node(s) added; face picture on the pod = '%s'.", _vfs_src, _vfs_n, face_pod_name)
                else:
                    logger.info("[Server] Video face swap is OFF (from %s): the video has a face reference '%s' but its frames are not swapped.", _vfs_src, req.face_reference)
        else:
            from backend.recipe_library import get_workflow_full
            lib_workflow = get_workflow_full(req.workflow)
            if not lib_workflow or not lib_workflow.get("graph"):
                # ACCEPT A RECIPE ID FOR A VIDEO GRAPH (fix 2026-11-27, seen live
                # 17:01): the agent may name the recipe id (rc_...) instead of the
                # workflow id (wf_...). Resolve it to the recipe's stored graph —
                # but ONLY when that graph is a VIDEO graph, so image generation
                # is completely unaffected.
                _rc_graph: dict[str, Any] = {}
                try:
                    from backend.recipe_library import get_recipe_full as _get_recipe_full
                    _rc = _get_recipe_full(req.workflow)
                    _rc_graph = (_rc or {}).get("workflow_graph") or {}
                except Exception:
                    _rc_graph = {}
                _rc_video_nodes = {
                    "MiniMaxH3ImageToVideo", "MiniMaxH3ReferenceToVideo", "MiniMaxH3ImageConditioning",
                    "MiniMaxH3Director", "WanImageToVideo", "Wan22ImageToVideoLatent", "WanVaceToVideo",
                    "WanAnimateToVideo", "WanAnimate2ToVideo", "WanFirstLastFrameToVideo", "WanImageToVideoSVIPro",
                }
                _rc_classes = {str(_n.get("class_type") or "") for _n in _rc_graph.values() if isinstance(_n, dict)}
                if _rc_graph and (_rc_classes & _rc_video_nodes):
                    workflow = _rc_graph
                    logger.info(
                        "[Server] Workflow id '%s' was a RECIPE id — using the recipe's stored VIDEO graph (%d node(s)).",
                        req.workflow, len(workflow),
                    )
                else:
                    logger.error("[Server] Library workflow not found or has no graph: %s (expected a saved library workflow id).", req.workflow)
                    raise HTTPException(status_code=404, detail=f"Workflow '{req.workflow}' not found in the library.")
            else:
                workflow = lib_workflow["graph"]
                logger.info("[Server] Generation from LIBRARY WORKFLOW %s '%s' (%d node(s)).",
                            req.workflow, lib_workflow.get("name") or req.workflow, len(workflow))

    # NODE-SCHEMA ADAPTATION (seen live 2026-11-24): the pod may run a different
    # ComfyUI build than the one the graph was written against. Ask the pod which
    # inputs its MiniMax H3 reference nodes accept, rename if needed, and fall
    # back to the always-supported first_frame graph rather than failing the job.
    try:
        workflow = await _adapt_carry_guides(workflow)
        workflow = await _adapt_wan_svi_graph(workflow)
        workflow = await _adapt_pseudo_refine_pack(workflow)
    except Exception as _carry_exc:
        logger.error("[Server] Carry-guide / SVI node adaptation failed (%s) — submitting the graph as built.", _carry_exc)
    try:
        workflow = await _adapt_minimax_reference_graph(workflow)
    except Exception as _adapt_exc:
        logger.error("[Server] Node-schema adaptation failed (%s) — submitting the graph as built.", _adapt_exc)

    # WORKFLOW↔MODEL-SET PRE-FLIGHT (fix 2026-08-31, seen live 2026-08-30
    # GRAPH PRE-FLIGHT — VIDEO GRAPHS ONLY (user decision 2026-11-27): the
    # pre-flight protects the graph-as-data VIDEO route. It is deliberately a
    # NO-OP for a non-video graph, so IMAGE generation behaves exactly as it did
    # before this feature — no new check, no new fetch, no new failure, for
    # images. Video is detected from the graph's node classes or the job's
    # frames param.
    _PF_VIDEO_CLASSES = {
        "MiniMaxH3ImageToVideo", "MiniMaxH3ReferenceToVideo", "MiniMaxH3ImageConditioning",
        "MiniMaxH3Director", "WanImageToVideo", "Wan22ImageToVideoLatent", "WanVaceToVideo",
        "WanAnimateToVideo", "WanAnimate2ToVideo", "WanFirstLastFrameToVideo", "WanImageToVideoSVIPro",
    }
    _pf_classes = {str(_n.get("class_type") or "") for _n in workflow.values() if isinstance(_n, dict)}
    _pf_is_video = bool(_pf_classes & _PF_VIDEO_CLASSES) or bool((req.params or {}).get("frames"))
    if not _pf_is_video:
        logger.info("[Server] GRAPH PRE-FLIGHT skipped: this is not a video graph (image generation is unchanged).")
    try:
        from backend.graph_validate import (
            graph_class_types as _gct,
            missing_node_classes as _missing_nodes,
            describe_missing_nodes as _describe_nodes,
            lora_base_mismatches as _lora_base_warnings,
        )
        from backend.recipe_library import load_library as _load_lib
        from backend.runpod_manager import runpod_manager as _rpm
        # CLIENT FALLBACK (fix 2026-11-27, seen live 16:19): there is no client
        # until after the pre-flight, so the pre-flight silently never
        # ran ("AttributeError: 'NoneType' object has no attribute 'object_info'"
        # in the log). Build a short-lived client from the pod URL when needed.
        _pf_client = None
        _pf_own_client = False
        _pf_base = getattr(_rpm.state, "proxy_base_url", "") or ""
        if _pf_is_video and _pf_client is None and _pf_base:
            _pf_client = ComfyClient(_pf_base)
            _pf_own_client = True
        try:
            _pod_info = (await _pf_client.object_info()) if (_pf_is_video and _pf_client is not None) else {}
        finally:
            if _pf_own_client:
                await _pf_client.close()
        _classes = _gct(workflow)
        _missing_classes = _missing_nodes(workflow, _pod_info)
        if _missing_classes:
            from backend.custom_node_registry import warm_registry
            await warm_registry()
            _detail = _describe_nodes(_missing_classes)
            logger.error("[Server] GRAPH PRE-FLIGHT: the pod's ComfyUI has NO node class(es) the workflow uses: %s", _detail)
            # AFTER-WAKE GUARD (2026-12-21): a pod woken from the parked pool that lacks a node pack is
            # deleted and a fresh pod is launched for this job. Fresh pods keep the plain 409 below.
            _woken_id = str(getattr(_rpm.state, "pod_id", "") or "")
            if _woken_id and _woken_id in getattr(_rpm, "_woken_pod_ids", set()):
                logger.warning("[Server] Woken parked pod %s is missing node pack(s) %s — deleting it and launching a fresh pod for this job.", _woken_id, _detail)
                try:
                    _saved_q = [dict(m) for m in (_rpm.state.queued_models or []) if isinstance(m, dict)] or [dict(m) for m in queued_source]
                    await _rpm.terminate_pod(reason="woken parked pod is missing node pack(s)")
                    _rpm._woken_pod_ids.discard(_woken_id)
                    _rpm.state.queued_models = _saved_q
                    from backend.agent_loop import _execute_backend_action as _exec_backend
                    with session_ctx.use(session_ctx.current() or _session_for_request("", "POST /api/generate")):
                        await _exec_backend({"type": "launch_pod"})
                        held["task"] = True   # the nested call takes its own reservation
                        _generation_busy.pop(sid, None)
                        return await generate(req)
                except HTTPException:
                    raise
                except Exception as _rep_exc:
                    logger.error("[Server] Replacing the woken pod %s failed (%s: %s).", _woken_id, type(_rep_exc).__name__, _rep_exc)
                    raise HTTPException(status_code=409, detail=f"The woken parked pod was missing node pack(s) ({_detail}) and could not be replaced automatically: {_rep_exc}")
            raise HTTPException(
                status_code=409,
                detail=(
                    "The pod's ComfyUI does not have these node class(es) the workflow uses: " + _detail +
                    ". Install the pack with add_custom_node (then relaunch the pod) or choose a graph whose nodes the pod already has."
                ),
            )
        for _lora_warning in (_lora_base_warnings(workflow, (_load_lib().get("models") or {})) if _pf_is_video else []):
            logger.warning("[Server] GRAPH PRE-FLIGHT: %s", _lora_warning)
        if _pod_info:
            logger.info("[Server] GRAPH PRE-FLIGHT passed: %d node class(es) checked, all present on the pod.", len(_classes))
    except HTTPException:
        raise
    except Exception as _pf_exc:
        logger.warning("[Server] GRAPH PRE-FLIGHT could not run (%s: %s) — proceeding anyway.", type(_pf_exc).__name__, _pf_exc)

    # 23:54:31): the AI queued a checkpoint + LoRAs + VAE but selected a
    # pre-existing workflow that needed a DIFFERENT diffusion model + text
    # encoder, so ComfyUI rejected it with `value_not_in_list` and a paid pod
    # minute was burned. Fail fast HERE — before submission — when any loader
    # input references a file that is not queued, so the user/AI knows exactly
    # which model to add (or to build a workflow from the queued models).
    model_set_problems = _validate_workflow_model_set(workflow, queued_source)
    if model_set_problems:
        # QUEUE-STATE AT GENERATE TIME (user mandate 2026-08-31): log the FULL
        # queued model list alongside the mismatch so a 409 is diagnosable from
        # the log alone — previously the log named the missing files but never
        # showed what WAS queued, forcing a guess about the queue state.
        logger.error(
            "[Server] Workflow↔model mismatch: the %s references %d model file(s) that are NOT queued: %s. "
            "Generation would be rejected by ComfyUI (value_not_in_list). "
            "Queued at this moment (%d model(s)): %s",
            "recipe" if is_recipe else "workflow", len(model_set_problems), model_set_problems,
            len(runpod_manager.state.queued_models or []),
            ", ".join(
                f"{m.get('filename') or m.get('url', '').rsplit('/', 1)[-1]} ({m.get('type') or '?'})"
                for m in queued_source
            ) or "(empty queue)",
        )
        raise HTTPException(
            status_code=409,
            detail=(
                f"The {'recipe' if is_recipe else 'workflow'} references model file(s) that are not queued: "
                f"{', '.join(model_set_problems)}. "
                "Queue those models (or ask the assistant to build a workflow from the queued models) and retry."
            ),
        )

    # CUSTOM-NODE PRE-FLIGHT (fix 2026-08-27, seen live): the recipe's graph
    # may require custom node class_types (e.g. 'Text Multiline' from the WAS
    # pack, 'Patch Sage Attention' from KJNodes). If a required pack failed to
    # install on the pod, ComfyUI rejects the workflow with a 400 and the user
    # only finds out AFTER clicking Generate. Probe /object_info NOW and fail
    # with an actionable message naming the missing node, so the user/AI knows
    # exactly which pack to fix instead of a generic "ComfyUI rejected the
    # workflow".
    required_class_types = sorted({str(n.get("class_type", "")) for n in workflow.values() if isinstance(n, dict) and n.get("class_type")})
    if required_class_types:
        missing_nodes = await runpod_manager._probe_custom_nodes_ready(required_class_types)
        if missing_nodes:
            # ACTIONABLE pre-flight (fix 2026-08-27, seen live): instead of a
            # dead-end "the pack did not install", resolve each missing class_type
            # to the git URL of the pack that provides it, so the user/AI knows
            # EXACTLY which pack to add (or the AI can propose add_custom_node).
            from backend.custom_node_registry import resolve_class_node_map, warm_registry
            await warm_registry()
            class_map = resolve_class_node_map(missing_nodes)
            pack_hints = []
            for cls in missing_nodes:
                url = class_map.get(cls, "")
                if url:
                    pack_hints.append(f"'{cls}' -> install {url}")
                else:
                    pack_hints.append(f"'{cls}' (no known pack — add it to the Custom Nodes box)")
            logger.error(
                "[Server] Pre-flight: ComfyUI is MISSING %d custom node class type(s) the %s needs: %s. "
                "Generation will be rejected — actionable pack hints: %s",
                len(missing_nodes), "recipe" if is_recipe else "workflow", missing_nodes, pack_hints,
            )
            raise HTTPException(
                status_code=409,
                detail=(
                    f"ComfyUI is missing {len(missing_nodes)} custom node(s) this {'recipe' if is_recipe else 'workflow'} needs: "
                    f"{', '.join(missing_nodes)}. "
                    f"To fix: {'; '.join(pack_hints)}. "
                    "Add the pack to the Custom Nodes box and relaunch the pod (or ask the assistant to add it)."
                ),
            )

    # This generation's own client (other sessions generate at the same time on their own pods).
    _gen_client = held["client"] = ComfyClient(runpod_manager.state.proxy_base_url)
    runpod_manager.touch_activity()

    # Resolve the checkpoint against what the pod ACTUALLY has. The workflow
    # template hardcodes one model file; when the user swaps models, ComfyUI
    # used to reject the whole prompt ("ckpt_name ... not in []" — seen live
    # 2026-08-24). Substitute whatever the pod really has instead.
    params = dict(req.params)
    # The bootstrap downloads every queued model BEFORE launching ComfyUI and
    # ABORTS if any download fails (exit 1 on a missing file). So a checkpoint
    # queued at launch is GUARANTEED to be on the pod — we can use its filename
    # IMMEDIATELY and skip the 60-second /object_info scan that froze the UI on
    # "Submitting workflow..." (seen live 2026-08-25: the model finished
    # downloading at 15:01:54, ComfyUI came up at 15:02:22, but the scan still
    # reported 0 checkpoints and the first generate attempt blocked for a full
    # minute before the fallback kicked in).
    # GRAPH-DRIVEN MODEL-LOADER ALIGNMENT (redesigned 2026-08-29, seen live) —
    # see _align_graph_loader_names(). Safe with accumulated model rows.
    substituted = _align_graph_loader_names(
        workflow,
        queued_source,
        recipe if is_recipe else None,
    )
    if substituted:
        logger.info(
            "[Server] Graph-driven loader alignment: %s (the graph's own files were already queued and left untouched).",
            "; ".join(substituted),
        )
    # If a checkpoint loader was left with its own (non-queued) name because
    # nothing of that type is queued, probe the pod like before so generation
    # validates against a real name.
    # Build the queued-by-type map here (fix 2026-08-31, seen live 08:02:44):
    # the old code referenced `queued_by_type` which was only defined inside
    # _align_graph_loader_names, so EVERY generate that reached this line
    # crashed with `NameError: name 'queued_by_type' is not defined`.
    queued_by_type: dict[str, list[str]] = {}
    for _m in queued_source:
        _fn = ((_m.get("filename") or "").strip() or (_m.get("url") or "").rsplit("/", 1)[-1])
        _fn = _fn.replace("\\", "/").rsplit("/", 1)[-1].strip()
        if _fn:
            queued_by_type.setdefault((_m.get("type") or "").lower(), []).append(_fn)
    ckpt_name = next(
        (str(n.get("inputs", {}).get("ckpt_name", "")).strip()
         for n in workflow.values() if isinstance(n, dict) and n.get("inputs", {}).get("ckpt_name")),
        "",
    )
    if ckpt_name and ckpt_name.lower() not in {f.lower() for f in queued_by_type.get("checkpoints", [])}:
        available = await _gen_client.list_checkpoints()
        if available and ckpt_name not in available:
            params["checkpoint"] = available[0]
            logger.warning(
                "[Server] Checkpoint '%s' is NOT on the pod (available: %s) — substituting '%s' so the prompt validates.",
                ckpt_name, available, available[0],
            )

    # LoRA support: the workflow templates ship WITHOUT LoraLoader nodes, so
    # queued LoRAs used to silently do nothing. Insert a loader chain for
    # every LoRA that was queued at pod start AND is actually on the pod now.
    # SKIPPED for recipe graphs (2026-08-26): a recipe's stored graph ALREADY
    # contains its own LoraLoader nodes, so inserting another chain would
    # double-apply the LoRAs.
    queued_loras = [
        (m.get("filename") or "").strip() or (m.get("url") or "").rsplit("/", 1)[-1]
        for m in queued_source
        if m.get("type") == "loras"
    ]
    _own_loras = any(isinstance(_n, dict) and (_n.get("_meta") or {}).get("crd_own_loras") for _n in workflow.values())
    if _own_loras and queued_loras:
        logger.info("[Server] This graph wires its own LoRAs (Wan LoRAs on the Wan experts, the rest on the H3 model) - skipping the generic LoRA chain for %d queued LoRA(s).", len(queued_loras))
    if queued_loras and not is_recipe and not _own_loras:
        available_loras = await _gen_client.list_loras()
        usable = [n for n in queued_loras if n in available_loras]
        missing = [n for n in queued_loras if n not in available_loras]
        if missing:
            logger.warning(
                "[Server] %d queued LoRA(s) NOT found on the pod (pod lists %d LoRA(s)): expected %s.",
                len(missing), len(available_loras), missing,
            )
        if usable:
            # NO-INTERFERENCE MANDATE (user mandate 2026-09-25, seen live in the
            # exp-breast-size-1 batch: the old 0.0-1.5 clamp turned the AI's
            # slider values 2/2/5 into 1.5/1.5/1.5 — three identical images).
            # The AI's strength values pass through VERBATIM. The 0.8 default
            # applies ONLY when the AI sent no strength at all. A value outside
            # the slider authors' documented range (|v| > 5) gets a LOUD
            # WARNING — never a change; ComfyUI's own rejection (if any) is the
            # AI's feedback to learn from.
            try:
                strength = float(params.get("lora_strength", 0.8))
            except (TypeError, ValueError):
                logger.warning(
                    "[Server] lora_strength %r is not a number — using the 0.8 default (the AI sent no usable value).",
                    params.get("lora_strength"),
                )
                strength = 0.8
            if abs(strength) > 5.0:
                logger.warning(
                    "[Server] lora_strength %.3f is outside the slider authors' documented range (-5..5) — passing it through VERBATIM (no clamp, app never changes AI values).",
                    strength,
                )
            # PER-LORA STRENGTHS (2026-09-25, user-approved blind-spot fix):
            # params may carry "lora_strengths": {filename: strength} so a
            # slider experiment can hold the NSFW enforcer at 0.8 while the
            # tested slider LoRA rides at its own value (the single shared
            # strength made slider tests impossible — seen live 2026-09-24,
            # exp-breast batches). Negative values are ALLOWED (slider LoRAs
            # deliberately use the negative direction; the old 0.0 floor
            # silently turned every negative-space test into "LoRA off").
            lora_strengths: dict[str, float] = {}
            for _m in queued_source:
                if _m.get("type") != "loras" or _m.get("strength") is None:
                    continue
                _m_name = (_m.get("filename") or "").strip() or (_m.get("url") or "").rsplit("/", 1)[-1]
                if not _m_name:
                    continue
                try:
                    _msv = float(_m.get("strength"))
                except (TypeError, ValueError):
                    logger.warning(
                        "[Server] Queued LoRA %r has non-numeric strength %r — ignoring model dict strength.",
                        _m_name, _m.get("strength"),
                    )
                    continue
                lora_strengths[_m_name] = _msv
            if lora_strengths:
                logger.info(
                    "[Server] Seeded per-LoRA strength from queued model dict(s): %s",
                    json.dumps(lora_strengths, ensure_ascii=False),
                )
            _strengths_raw = params.get("lora_strengths")
            if isinstance(_strengths_raw, dict):
                for _fname, _val in _strengths_raw.items():
                    try:
                        _sv = float(_val)
                    except (TypeError, ValueError):
                        logger.warning(
                            "[Server] lora_strengths entry for %r is not a number (%r) — falling back to the shared strength for that LoRA.",
                            _fname, _val,
                        )
                        continue
                    if abs(_sv) > 5.0:
                        logger.warning(
                            "[Server] lora_strengths[%s]=%.3f is outside the slider authors' documented range (-5..5) — passing it through VERBATIM (no clamp, app never changes AI values).",
                            _fname, _sv,
                        )
                    lora_strengths[str(_fname)] = _sv
            if lora_strengths:
                logger.info(
                    "[Server] Per-LoRA strengths applied VERBATIM: %s (shared default %.3f for the rest).",
                    json.dumps(lora_strengths, ensure_ascii=False), strength,
                )
            inserted = ComfyClient.insert_lora_chain(workflow, usable, strength, lora_strengths)
            if not inserted:
                logger.error("[Server] LoRA chain insertion FAILED for %s — generation continues WITHOUT the LoRAs.", usable)
        elif not available_loras or not usable:
            # FAIL-LOUD (fix 2026-09-01, seen live: the fresh-workflow path reported
            # "pod lists 0 LoRAs" because /object_info/loras returned {} while the
            # LoraLoader schema listed every file, so generation silently ran with
            # NO LoRAs). Now we refuse to submit a workflow that would silently
            # drop every queued LoRA — fail with a clear 409 instead.
            logger.error(
                "[Server] %d LoRA(s) queued but NONE are visible on the pod (the pod lists %d LoRA(s)) — "
                "generation would run WITHOUT any LoRAs, so refusing to submit (fail-loud fix 2026-09-01).",
                len(queued_loras), len(available_loras),
            )
            raise HTTPException(
                status_code=409,
                detail=(
                    "None of the " + str(len(queued_loras)) + " queued LoRA(s) are visible on the pod "
                    "(the pod lists " + str(len(available_loras)) + "). The downloads may have failed or not "
                    "finished. Wait for the downloads to complete, re-queue the models, or terminate and "
                    "relaunch the pod. Generation will not run without them."
                ),
            )
    elif queued_loras and is_recipe:
        logger.info("[Server] Recipe graph already contains its own LoraLoader node(s) — skipping LoRA chain insertion for %d queued LoRA(s).", len(queued_loras))


    injected = ComfyClient.inject_parameters(workflow, params)

    # PRE-SUBMISSION MODEL-PRESENCE WAIT (fix 2026-09-01, seen live 07:51 run):
    # a model added to a RUNNING pod via add_model downloads in the background
    # (live download). ComfyUI's /object_info folder scan lags the file write by
    # a moment, so a just-queued download may not be visible yet when generate
    # fires. The AgentLoop path already waited up to 60 s for missing files to
    # appear (session 59); the FRONTEND path (this endpoint) had NO such wait, so
    # the 07:45 run submitted the workflow ~66 s after the text encoder's live
    # download started and ComfyUI rejected it with
    # `clip_name: 'qwen3-vl-4b-instruct-abliterated-fp8.safetensors' not in []`.
    # Resolve the graph's required model files and confirm each is visible on the
    # pod (waiting for ComfyUI's folder scan to catch up). Fail with a clear
    # message naming the missing file instead of a doomed 400.
    #
    # RECIPE GRAPHS SKIP THE WAIT (fix 2026-09-01, seen live 10:01 run): a
    # recipe's models were queued AND the pod boot confirmed them (stage-4
    # probe). My 60s-per-type list_models_by_type retry + 60s wait HUNG on a
    # 37-node recipe graph for 5+ minutes, blocking generation of a
    # previously-working recipe (tmpu1ev8al9 worked yesterday). This check is
    # for LIVE downloads on a running pod, not for pre-queued recipes — skip it
    # there.
    if not is_recipe and not req.skip_model_presence_check:
        try:
            from backend.comfy_client import ComfyClient as _ComfyClient
            required: dict[str, list[str]] = {}
            for _node in workflow.values():
                if not isinstance(_node, dict):
                    continue
                for _field, _mtype in _LOADER_FIELD_TYPE.items():
                    _val = (_node.get("inputs", {}) or {}).get(_field)
                    if isinstance(_val, str) and _val.strip():
                        _base = _val.replace("\\", "/").rsplit("/", 1)[-1].strip()
                        if _base.lower().endswith(_MODEL_FILE_EXTS):
                            required.setdefault(_mtype, []).append(_base)
            if required:
                _missing: list[str] = []
                for _mtype, _files in required.items():
                    _visible = await _gen_client.list_models_by_type(_mtype)
                    _visible_lower = {f.lower() for f in _visible}
                    for _f in _files:
                        if _f.lower() not in _visible_lower:
                            _missing.append(f"{_f} ({_mtype})")
                # LIVE-DOWNLOAD WAIT (fix 2026-09-01, seen live 07:51 run): a
                # model added to a running pod downloads in the background. Wait
                # up to 30 s TOTAL (hard cap) for the missing files to appear —
                # the 60s-per-type retry inside list_models_by_type plus a 60s
                # wait HUNG recipe graphs for 5+ minutes (seen live 10:01 run).
                # 30 s is enough for a just-queued download's folder scan.
                if _missing:
                    import time as _time
                    _deadline = _time.time() + 30
                    while _missing and _time.time() < _deadline:
                        await asyncio.sleep(10)
                        _still_missing: list[str] = []
                        for _mtype, _files in required.items():
                            _visible = await _gen_client.list_models_by_type(_mtype)
                            _visible_lower = {f.lower() for f in _visible}
                            for _f in _files:
                                if _f.lower() not in _visible_lower:
                                    _still_missing.append(f"{_f} ({_mtype})")
                        _missing = _still_missing
                        if _missing:
                            logger.info("[Server] Pre-submission model check: still waiting for %d model(s) to appear on the pod: %s", len(_missing), ", ".join(_missing))
                if _missing:
                    logger.error(
                        "[Server] Pre-submission model check FAILED: the workflow needs %d model file(s) that are NOT visible on the pod: %s. "
                        "Generation would be rejected by ComfyUI (value_not_in_list).",
                        len(_missing), ", ".join(_missing),
                    )
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            "The pod is missing model file(s) the workflow needs: " + ", ".join(_missing) +
                            ". The downloads may have failed or not finished. Wait for the downloads to complete, or ask the assistant to re-queue the missing models and retry."
                        ),
                    )
                logger.info("[Server] Pre-submission model check passed: %d required model file(s) visible on the pod.", sum(len(v) for v in required.values()))
        except HTTPException:
            raise
        except Exception as _exc:
            logger.warning("[Server] Pre-submission model check could not run (%s) — proceeding anyway.", _exc)
    else:
        if req.skip_model_presence_check and not is_recipe:
            logger.info("[Server] Queue job - skipping pre-submission model-presence wait (the queue confirmed visibility seconds ago).")
        else:
            # RECIPE GRAPH — models were queued + pod-confirmed at boot; skip the
            # model-presence wait entirely (fix 2026-09-01, seen live 10:01 run: the
            # wait HUNG a 37-node recipe graph for 5+ minutes).
            logger.info("[Server] Recipe graph — skipping pre-submission model-presence wait (recipe models were queued + pod-confirmed at boot).")

    # One INFO line per generation with everything needed to debug quality
    # issues from the log alone (prompt truncated to 200 chars).
    def _short(value: Any, limit: int = 200) -> str:
        text = "" if value is None else str(value)
        return text if len(text) <= limit else f"{text[:limit]}... (+{len(text) - limit} chars)"

    p = params
    logger.info(
        "[Server] Generation request details: source=%s | checkpoint=%s | prompt=%s | negative=%s | seed=%s | steps=%s | cfg=%s | sampler=%s | scheduler=%s",
        f"recipe:{req.recipe_id}" if is_recipe else f"workflow:{req.workflow}",
        p.get("checkpoint") or "(workflow default)",
        _short(p.get("prompt")),
        _short(p.get("negative_prompt")),
        p.get("seed"),
        p.get("steps"),
        p.get("cfg"),
        p.get("sampler_name") or "(workflow default)",
        p.get("scheduler") or "(workflow default)",
    )

    # IDENTICAL-GRAPH WATCHDOG (user mandate 2026-09-25, diagnostics only —
    # seen live in the exp-breast-size-1 batch: the old strength clamp made
    # three variant graphs byte-identical and nobody noticed until the user
    # saw three identical images). When this generation belongs to an
    # experiment group AND its submitted graph is IDENTICAL to a graph already
    # submitted for the same group+run, log a LOUD warning + toast. The app
    # NEVER blocks or changes anything — the AI (and the user) learn from the
    # warning. Keyed on the graph's full JSON (the truest "what will render").
    _exp_group_for_watch = str(params.get("experiment_group") or "").strip()
    if _exp_group_for_watch:
        try:
            _graph_key = json.dumps(injected, sort_keys=True, ensure_ascii=False)
            _prev = _identical_graph_watch.get(_exp_group_for_watch)
            if _prev and _prev[0] == _graph_key:
                _msg = (
                    f"Experiment '{_exp_group_for_watch}': this graph is IDENTICAL to the previous one "
                    f"({_prev[1]}) — the tested variable did NOT change, so the images will look the same. "
                    "No app interference: the values were passed through exactly as sent."
                )
                logger.warning("[Server] IDENTICAL-GRAPH WATCHDOG: %s", _msg)
                await broadcast({"type": "generation_warning", "data": {"message": _msg}})
            else:
                _role_label = str(params.get("experiment_role") or "?")
                _identical_graph_watch[_exp_group_for_watch] = (_graph_key, _role_label)
        except Exception as _exc:
            logger.warning("[Server] Identical-graph watchdog could not run: %s", _exc)

    try:
        prompt_id = await _gen_client.submit_workflow(injected)
        job_estimates.bind(prompt_id, injected)
        # A successful submission means the previous error (if any) is resolved.
        try:
            from backend.assistant import set_last_generation_error
            set_last_generation_error("")
        except Exception:
            pass
        # WORKFLOW ACCEPTED (user request 2026-09-26): ComfyUI accepted the
        # graph and returned a prompt_id — tell the dashboard so the per-job
        # "Workflow accepted" light turns green.
        await broadcast({"type": "workflow_accepted", "data": {"prompt_id": prompt_id}})
    except Exception as exc:
        # POD-NODE FALLBACK (seen live 2026-11-24): the pod rejected a graph that
        # uses a MiniMax H3 reference node. Rewrite it to the always-supported
        # first_frame shape and resubmit ONCE, so a node-build mismatch never
        # fails a paid job. The clip still starts on the attached still.
        _fallback_graph = None
        try:
            if isinstance(injected, dict):
                _fallback_graph = _legacy_from_current(injected)
        except Exception as _fb_exc:
            logger.warning("[Server] Could not prepare the first_frame fallback: %s", _fb_exc)
        if _fallback_graph is not None:
            try:
                prompt_id = await _gen_client.submit_workflow(_fallback_graph)
                job_estimates.bind(prompt_id, _fallback_graph)
                logger.warning(
                    "[Server] The pod rejected the reference-conditioned video graph (%s) — resubmitted the "
                    "first_frame fallback graph; the clip still starts on the attached still.",
                    exc,
                )
                await broadcast({"type": "workflow_accepted", "data": {"prompt_id": prompt_id}})
            except Exception as exc2:
                logger.error(
                    "[Server] Workflow submission failed twice (reference graph, then the first_frame fallback): %s / %s",
                    exc, exc2,
                )
                try:
                    from backend.assistant import set_last_generation_error
                    set_last_generation_error(str(exc2))
                except Exception:
                    pass
                raise HTTPException(status_code=502, detail=f"ComfyUI rejected the workflow: {_describe_submit_error(exc2)}")
        else:
            logger.error("[Server] Workflow submission failed: %s (exception type %s, repr %r)", _describe_submit_error(exc), type(exc).__name__, exc)
            # Record the error so the assistant snapshot can surface it even if the
            # frontend's real-time error hook did not fire (fix 2026-08-27).
            try:
                from backend.assistant import set_last_generation_error
                set_last_generation_error(str(exc))
            except Exception:
                pass
            raise HTTPException(status_code=502, detail=f"ComfyUI rejected the workflow: {_describe_submit_error(exc)}")

    # GENERATION FACTS: the machine that accepted THIS job (never whichever pod is current later).
    from backend import generation_facts
    _facts_machine = generation_facts.pod_snapshot(runpod_manager.state)

    async def _run_generation() -> None:
        # PER-PROMPT OUTCOME (generation queue, 2026-09-21): the queue worker
        # awaits this prompt's completion event; the outcome dict is what it
        # reads. Recorded in the finally block below.
        nonlocal injected
        _exec_prompt_id = prompt_id
        _outcome: dict[str, Any] = {"ok": False, "error": "generation ended without a result"}

        def _on_stream_event(e: dict[str, Any]) -> None:
            asyncio.create_task(broadcast(e))
            _progress = job_estimates.feed(prompt_id, e)
            if _progress:
                asyncio.create_task(broadcast(_progress))
                for _plan in job_estimates.progress_run_events():
                    asyncio.create_task(broadcast(_plan))

        try:
            try:
                await _gen_client.listen_progress(_exec_prompt_id, on_event=_on_stream_event)
            except Exception as _exec_exc:
                # EXECUTION-TIME H3 FALLBACK (seen live 2026-11-27): ComfyUI
                # accepts /prompt shallowly and rejects a node input seconds
                # later while executing, so the submit-time fallback above never
                # sees it. Rewrite the SAME graph to the first_frame shape and
                # resubmit ONCE so a paid video job still produces a clip.
                _fallback_graph = None
                try:
                    if _minimax_ref_execution_rejection(injected, _exec_exc):
                        _fallback_graph = _legacy_from_current(injected)
                except Exception as _fb_exc:
                    logger.warning("[Server] Could not prepare the execution-time first_frame fallback: %s", _fb_exc)
                if _fallback_graph is None:
                    raise
                _exec_prompt_id = await _gen_client.submit_workflow(_fallback_graph)
                from backend.comfy_client import alias_prompt
                alias_prompt(_exec_prompt_id, prompt_id)  # the run times belong to the job's prompt id
                job_estimates.bind(prompt_id, _fallback_graph, exec_id=_exec_prompt_id)
                injected = _fallback_graph
                logger.warning(
                    "[Server] The pod rejected the reference-conditioned video graph at EXECUTION time (%s) — "
                    "resubmitted the first_frame fallback graph (prompt_id=%s); the clip still starts on the attached still.",
                    _exec_exc, _exec_prompt_id,
                )
                await broadcast({"type": "workflow_accepted", "data": {"prompt_id": prompt_id}})
                await _gen_client.listen_progress(_exec_prompt_id, on_event=_on_stream_event)
            # GALLERY DOWNLOAD STARTED (user request 2026-09-26): the image is
            # about to be fetched from the pod to the local gallery.
            await broadcast({"type": "gallery_download_started", "data": {"prompt_id": prompt_id}})
            _progress = job_estimates.saving(prompt_id)
            if _progress:
                await broadcast(_progress)
                for _plan in job_estimates.progress_run_events():
                    await broadcast(_plan)
            saved = await _gen_client.download_outputs(_exec_prompt_id)
            # VIDEO / NON-PNG RECIPE (user request 2026-11-24): an MP4 cannot carry
            # a PNG text chunk, so the recipe is written in a sidecar JSON beside
            # every non-PNG output. The viewer's Details pane then shows the
            # prompt, models, LoRAs and settings for videos exactly like images.
            try:
                from backend.image_metadata import write_output_recipe_sidecar
                for _p in saved:
                    write_output_recipe_sidecar(Path(_p), injected, params)
            except Exception as exc:
                logger.warning("[Server] Could not write the recipe sidecar for the saved output(s): %s", exc)
            # EXPERIMENT INTENT (user mandate 2026-09-20): when the AI's
            # experiment plan put an "intent" on this generate step (what THIS
            # test changes and what to look for), write it into each saved
            # PNG's own metadata so the Details + Rate panes can show it when
            # the user rates the test image.
            _intent = str(params.get("intent") or "").strip()
            if _intent:
                try:
                    from backend.image_metadata import write_intent_metadata
                    for _p in saved:
                        write_intent_metadata(Path(_p), _intent)
                except Exception as exc:
                    logger.warning("[Server] Could not write experiment intent into the image metadata: %s", exc)
            # LORA TRAINING-SET MARKER (user decision 2026-11-26): images made by
            # the generate_training_set action are tagged so the gallery can show
            # them under its "LoRA Training" tab.
            _training_set = str(params.get("training_set") or "").strip()
            if _training_set:
                try:
                    from backend.image_metadata import write_training_set_metadata
                    for _p in saved:
                        write_training_set_metadata(Path(_p), _training_set)
                    logger.info("[Server] Marked %d training-set image(s) (group '%s').", len(saved), _training_set)
                except Exception as exc:
                    logger.warning("[Server] Could not write the training-set marker into the image metadata: %s", exc)
            # CIVITAI POST TITLE (user decision 2026-11-24): the AI puts a few
            # words on every generation step. Write them into each saved PNG so
            # the Civitai upload button can type the real title into the post
            # form later — the image carries its own title forever.
            _post_title = str(params.get("post_title") or "").strip()
            if _post_title:
                try:
                    from backend.image_metadata import write_post_title_metadata
                    _img_n = 0
                    for _p in saved:
                        if Path(_p).suffix.lower() in _VIDEO_SIDECAR_EXTS:
                            continue
                        write_post_title_metadata(Path(_p), _post_title)
                        _img_n += 1
                    if _img_n:
                        logger.info("[Server] Wrote Civitai post title '%s' into %d image(s).", _post_title, _img_n)
                except Exception as exc:
                    logger.warning("[Server] Could not write the Civitai post title into the image metadata: %s", exc)
            # VIDEO POST TITLE (user decision 2026-12-20): a video cannot carry a
            # PNG chunk, so its title lives in "<video>.json" next to the file.
            _video_files = [Path(_p) for _p in saved if Path(_p).suffix.lower() in _VIDEO_SIDECAR_EXTS]
            if _video_files and not _post_title:
                logger.info("[Server] No post title on this video job; no title sidecar written.")
            for _vp in _video_files if _post_title else []:
                try:
                    _write_video_title_sidecar(_vp, _post_title)
                    logger.info("[Server] Wrote video post title sidecar for %s: '%s'", _vp.name, _post_title)
                except Exception as exc:
                    logger.warning("[Server] Could not write the video post title sidecar for %s: %s", _vp.name, exc)
            # CIVITAI METADATA (user decision 2026-11-24): every saved image gets
            # the A1111 "parameters" chunk with its prompt, settings and the
            # "Civitai resources" list of exact modelVersionIds. Civitai's own
            # parser attaches the models from that chunk on upload — the file is
            # self-describing forever, including a manual drag-and-drop upload.
            try:
                from backend.civitai_metadata import embed_parameters
                _embedded = sum(1 for _p in saved if embed_parameters(Path(_p)))
                logger.info(
                    "[Server] Civitai-readable metadata embedded into %d of %d saved image(s).",
                    _embedded, len(saved),
                )
            except Exception as exc:
                logger.warning("[Server] Could not embed Civitai metadata into the saved images: %s", exc)
            # EXPERIMENT COMPARISON (user request 2026-09-24, Mods_to_make.md
            # "Now"): when this generation carries the AI's comparison tags
            # (group / role / variable), assign the short user-typable IMAGE
            # ID, embed the link into the PNG, and record it in the experiment
            # history so the Experiment Viewer can show the whole experiment.
            # BLINDING REMOVED (user decision 2026-09-25): no blinded flag —
            # all experiment info is always visible. The per-image intent
            # field above is UNCHANGED.
            # RUN BATCHING (fix 2026-09-24, wrong-image bug): the agent run id
            # (experiment_run_id, injected by the AgentLoop) is recorded per
            # image so the compare pane only shows images from the SAME run —
            # a reused group id across two runs can no longer mix them.
            _exp_image_ids: list[str] = []
            _exp_group_raw = str(params.get("experiment_group") or "").strip()
            _exp_role = str(params.get("experiment_role") or "").strip().lower()
            if _exp_group_raw and _exp_role in ("baseline", "variant", "confirm"):
                try:
                    from backend import experiments as _experiments
                    from backend.image_metadata import write_experiment_metadata
                    _exp_variable = str(params.get("experiment_variable") or "").strip()
                    _exp_run_id = str(params.get("experiment_run_id") or "").strip()
                    # ACTUAL PARAMS (user mandate 2026-09-25): record the
                    # values that were ACTUALLY submitted to ComfyUI so
                    # the compare view shows facts. Read from the
                    # submitted graph itself (the truest record).
                    _applied: dict[str, Any] = {}
                    try:
                        for _node in injected.values():
                            _inputs = _node.get("inputs", {}) if isinstance(_node, dict) else {}
                            if "seed" in _inputs and "seed" not in _applied:
                                _applied["seed"] = _inputs["seed"]
                            if "steps" in _inputs and "steps" not in _applied:
                                _applied["steps"] = _inputs["steps"]
                            if "cfg" in _inputs and "cfg" not in _applied:
                                _applied["cfg"] = _inputs["cfg"]
                            if _node.get("class_type") == "LoraLoader" and isinstance(_inputs.get("lora_name"), str):
                                _applied.setdefault("lora_strengths", {})[_inputs["lora_name"]] = _inputs.get("strength_model")
                    except Exception:
                        pass
                    # Ids reserved when the job was queued (shown on its card while it runs); extra files get fresh ones.
                    _exp_reserved = params.get("experiment_image_ids")
                    _exp_reserved = list(_exp_reserved) if isinstance(_exp_reserved, list) else []
                    for _idx, _p in enumerate(saved):
                        _group = _experiments.record_experiment_image(
                            group_id=_exp_group_raw,
                            role=_exp_role,
                            variable=_exp_variable,
                            image_id=_experiments.take_image_id(_exp_reserved, _idx),
                            filename=Path(_p).name,
                            date=Path(_p).parent.name,
                            intent=_intent,
                            run_id=_exp_run_id,
                            applied=_applied,
                        )
                        if _group is None:
                            break
                        _iid = str(_group["images"][-1]["image_id"])
                        write_experiment_metadata(Path(_p), {
                            "group": _group["group_id"],
                            "role": _exp_role,
                            "variable": _exp_variable,
                            "image_id": _iid,
                            "run_id": _exp_run_id,
                        })
                        _exp_image_ids.append(_iid)
                    if _exp_image_ids:
                        logger.info(
                            "[Server] Experiment comparison recorded: group='%s' role=%s run='%s' image_id(s)=%s",
                            _exp_group_raw, _exp_role, _exp_run_id or "(none)", ",".join(_exp_image_ids),
                        )
                except Exception as exc:
                    logger.warning("[Server] Could not record the experiment comparison: %s", exc)
            # GENERATION FACTS (GPU, times, cost) for the Details panel; never raises.
            generation_facts.record_render(saved, prompt_id, _facts_machine, params, _requested_at)
            # Warm the metadata cache + both thumbnail sizes on a background
            # thread so the new picture is instant in the gallery and viewer.
            _start_warm_new_outputs(saved)
            _outcome = {"ok": True, "files": [str(p) for p in saved], "experiment_image_ids": _exp_image_ids}
            # IMAGE NAME (user report 2026-11-30, "Image display name"): carry
            # the job's post_title so the result card can show the agent's name
            # instead of the raw filename.
            await broadcast({"type": "generation_done", "data": {"prompt_id": prompt_id, "files": [str(p) for p in saved], "experiment_image_ids": _exp_image_ids, "post_title": str(params.get("post_title") or "").strip(), "job_name": str(params.get("job_name") or "").strip()}})
            runpod_manager.touch_activity()
            # AI WORKFLOW CLEANUP (user mandate 2026-09-22): AI-composed
            # workflows are ONE-SHOT — once the image is generated the workflow
            # is never executed again, so delete it (recipe workflows are never
            # touched). Runs on success only; a failed generation may need the
            # workflow for a retry.
            try:
                from backend.recipe_library import prune_ai_workflows
                prune_ai_workflows()
            except Exception as exc:
                logger.warning("[Server] Could not prune AI workflows after generation: %s", exc)
            # Record this generation's settings + output to the tracking file
            # so the AI can learn the user's preferences over time.
            try:
                from backend.model_tracking import record_generation
                record_generation({
                    "checkpoint": params.get("checkpoint") or "",
                    "workflow": req.workflow,
                    "recipe_id": req.recipe_id or "",
                    "prompt": params.get("prompt") or "",
                    "negative_prompt": params.get("negative_prompt") or "",
                    "seed": params.get("seed"),
                    "steps": params.get("steps"),
                    "cfg": params.get("cfg"),
                    "sampler": params.get("sampler_name") or "",
                    "scheduler": params.get("scheduler") or "",
                    "loras": queued_loras,
                    "gpu": runpod_manager.state.gpu_label or "",
                    "output": str(saved[0]) if saved else "",
                    "intent": params.get("intent") or "",
                    "experiment_group": params.get("experiment_group") or "",
                    "experiment_role": params.get("experiment_role") or "",
                    "experiment_image_id": (_exp_image_ids[0] if _exp_image_ids else ""),
                })
            except Exception as exc:
                logger.warning("[Server] Could not record generation to tracking: %s", exc)
        except Exception as exc:
            _outcome = {"ok": False, "error": str(exc)}
            from backend.comfy_client import _CANCELLED_PROMPTS
            if str(prompt_id) in _CANCELLED_PROMPTS:
                # Stopped on purpose: not a failure. The queue's own update tells the screen it ended.
                _outcome = {"ok": False, "error": "the generation was cancelled", "cancelled": True}
                logger.info("[Server] Generation of prompt %s stopped because it was cancelled (%s).", prompt_id, exc)
            else:
                logger.error("[Server] Generation failed for prompt %s: %s", prompt_id, exc)
                await broadcast({"type": "generation_error", "data": {"prompt_id": prompt_id, "error": str(exc)}})
        finally:
            # Free the session BEFORE the completion event wakes the queue worker (no false 409).
            held["released"] = True
            _generation_busy.pop(sid, None)
            # GPU STATS (2026-09-24): count pass/fail against the GPU+cloud pair
            # this pod runs on (diagnostics only — nothing decides from it).
            try:
                from backend.gpu_stats import record_generation
                if not _outcome.get("cancelled"):
                    record_generation(runpod_manager.state.gpu_id, runpod_manager.state.cloud_type,
                                      bool(_outcome.get("ok")))
            except Exception as exc:
                logger.info("[Server] GPU stats generation record failed (%s) — stats only.", exc)
            await _gen_client.close()
            # PER-PROMPT COMPLETION (generation queue, 2026-09-21): record the
            # outcome and wake the queue worker waiting on this prompt_id.
            _generation_results[prompt_id] = _outcome
            _ev = _generation_events.get(prompt_id)
            if _ev:
                _ev.set()

    def _generation_ended(task: asyncio.Task) -> None:
        _generation_tasks.discard(task)
        if held.get("released"):
            return
        # Cancelled before it began: its finally never ran.
        logger.warning("[Server] Generation %s of session '%s' was cancelled before it started.", prompt_id, sid)
        _generation_busy.pop(sid, None)
        _generation_results[prompt_id] = {"ok": False, "error": "the generation was cancelled before it started"}
        _ev = _generation_events.get(prompt_id)
        if _ev:
            _ev.set()
        closer = asyncio.create_task(_gen_client.close())
        _generation_tasks.add(closer)
        closer.add_done_callback(_generation_tasks.discard)

    held["task"] = task = asyncio.create_task(_run_generation())
    _generation_tasks.add(task)
    task.add_done_callback(_generation_ended)
    return {"prompt_id": prompt_id, "status": "submitted"}


async def wait_for_generation(prompt_id: str, timeout: float = 900.0) -> dict[str, Any]:
    """Wait for the generation task for prompt_id to finish and return its outcome.

    GENERATION QUEUE (2026-09-21): the queue worker submits a job and must wait
    for THAT job's exact prompt to complete — the old newest-output-file
    heuristic is ambiguous when multiple jobs are in flight. The _run_generation
    task records {ok, files|error} in _generation_results and sets the event in
    _generation_events; this helper awaits it. Returns {"ok": False, "error": ...}
    on timeout so the caller can fail the job cleanly.
    """
    ev = _generation_events.setdefault(prompt_id, asyncio.Event())
    try:
        await asyncio.wait_for(ev.wait(), timeout=timeout)
    except asyncio.TimeoutError:
        _generation_events.pop(prompt_id, None)
        return {"ok": False, "error": f"Generation timed out after {timeout:.0f} s."}
    finally:
        _generation_events.pop(prompt_id, None)
    return dict(_generation_results.pop(prompt_id, {"ok": False, "error": "no outcome recorded"}))


# ------------------------------------------------------------------ Generation queue endpoints

class QueueAddRequest(BaseModel):
    """One queued image generation — fully self-contained (own models + params)."""
    models: list[dict[str, Any]] = []
    params: dict[str, Any] = {}
    recipe_id: str = ""
    workflow: str = ""
    source: str = "user"  # "ai" | "user" | "experiment"
    # REFERENCE IMAGE (user request 2026-10-02): stored filename of a reference
    # picture to start from (img2img). "" = normal text2img.
    reference_image: str = ""
    session_id: str = ""   # the chat session the job belongs to


class StillApproveRequest(BaseModel):
    """The user approved a scene group's stills (the film's video may proceed)."""
    group: str = ""
    session_id: str = ""   # "" = every session waiting on this group


@app.post("/api/video/still-approve")
async def still_approve(req: StillApproveRequest) -> dict[str, Any]:
    """Approve a scene group's stills so its video render proceeds immediately."""
    from backend.generation_queue import generation_queue
    return await generation_queue.approve_still_group(req.group, req.session_id)


def _resolve_output_rel_path(rel_path: str) -> Path:
    """Resolve a relative path safely inside OUTPUT_DIR (rejects traversal)."""
    raw = str(rel_path or "").strip().lstrip("/\\")
    if not raw or ".." in Path(raw).parts:
        raise HTTPException(status_code=400, detail="Invalid output path.")
    base = OUTPUT_DIR.resolve()
    candidate = (base / raw).resolve()
    if not candidate.is_relative_to(base) or not candidate.is_file():
        raise HTTPException(status_code=404, detail=f"Output file '{raw}' not found.")
    return candidate


class VideoGradeRequest(BaseModel):
    path: str
    preset: str


class VideoExtendFrameRequest(BaseModel):
    path: str
    time_s: float = 0.0


@app.get("/api/video/grade-presets")
async def video_grade_presets() -> dict[str, Any]:
    """Return available film color grade presets."""
    from backend.video_stitch import FILM_GRADE_PRESETS
    return {
        "presets": [
            {"id": k, "label": v["label"], "description": v["description"]}
            for k, v in FILM_GRADE_PRESETS.items()
        ]
    }


@app.post("/api/video/grade")
async def video_grade(req: VideoGradeRequest) -> dict[str, Any]:
    """Apply a film color grade preset to a generated video in OUTPUT_DIR."""
    from backend.video_stitch import FILM_GRADE_PRESETS, apply_color_grade
    preset = str(req.preset or "").strip().lower()
    if preset not in FILM_GRADE_PRESETS:
        raise HTTPException(status_code=400, detail=f"Unknown color grade preset '{req.preset}'.")
    src = _resolve_output_rel_path(req.path)
    dest = await asyncio.to_thread(apply_color_grade, src, preset)
    if not dest:
        raise HTTPException(status_code=500, detail="Color grading failed (check ffmpeg).")
    rel_path = dest.resolve().relative_to(OUTPUT_DIR.resolve()).as_posix()
    return {"ok": True, "path": rel_path, "filename": dest.name, "preset": preset}


@app.post("/api/video/extend-frame")
async def video_extend_frame(req: VideoExtendFrameRequest) -> dict[str, Any]:
    """Extract a frame from a generated video and store it as a reference image."""
    from backend.video_stitch import extract_video_frame
    from backend.reference_images import save_reference_image
    src = _resolve_output_rel_path(req.path)
    png_bytes = await asyncio.to_thread(extract_video_frame, src, float(req.time_s or 0.0))
    if not png_bytes:
        raise HTTPException(status_code=500, detail="Could not extract frame from video (check ffmpeg).")
    stored_name = save_reference_image(png_bytes, f"{src.stem}_frame.png")
    if not stored_name:
        raise HTTPException(status_code=500, detail="Could not save extracted frame.")
    return {"ok": True, "reference_image": stored_name}


@app.post("/api/queue")
async def queue_add(req: QueueAddRequest) -> dict[str, Any]:
    """Add a generation job to the queue. The worker runs it when the pod is up."""
    from backend.generation_queue import generation_queue
    if not (req.models or req.recipe_id):
        raise HTTPException(status_code=409, detail="A queued job needs at least one model (or a recipe).")
    _bind_pod_request(req.session_id, "POST /api/queue")
    job = await generation_queue.add_job(
        source=str(req.source or "user"),
        models=req.models,
        params=req.params,
        recipe_id=req.recipe_id,
        workflow=req.workflow,
        reference_image=req.reference_image,
    )
    return {"ok": True, "job_id": job.job_id, "position": generation_queue.pending_count(job.session_id)}


@app.get("/api/preview/latest")
async def preview_latest(prompt_id: str = ""):
    """LIVE PREVIEW: the newest in-progress picture ComfyUI streamed for a running prompt.

    204 when there is none (not started, finished, or the provider sends none).
    """
    from fastapi.responses import Response
    from backend.comfy_client import get_latest_preview
    item = get_latest_preview(prompt_id)
    if not item:
        return Response(status_code=204, headers={"Cache-Control": "no-store"})
    return Response(content=item["bytes"], media_type=item["mime"], headers={"Cache-Control": "no-store"})


@app.get("/api/estimates/run/{run_id}")
async def estimate_run(run_id: str) -> dict[str, Any]:
    """Time left for one whole agent plan (display only)."""
    return job_estimates.run_estimate(run_id)


@app.get("/api/queue")
async def queue_list(session_id: str = "") -> dict[str, Any]:
    """Return the job list for the queue panel (no session id = every session's jobs)."""
    from backend.generation_queue import generation_queue
    sid = _session_for_request(session_id, "GET /api/queue") if str(session_id or "").strip() else ""
    return {"ok": True, "jobs": generation_queue.list_jobs(sid)}


@app.delete("/api/queue/{job_id}")
async def queue_remove(job_id: str) -> dict[str, Any]:
    """Remove a PENDING job (never a running one)."""
    from backend.generation_queue import generation_queue
    return await generation_queue.remove_job(job_id)


@app.post("/api/queue/{job_id}/cancel")
async def queue_cancel(job_id: str) -> dict[str, Any]:
    """Cancel a pending job, or a RUNNING job (cancel its ComfyUI prompt)."""
    from backend.generation_queue import generation_queue
    return await generation_queue.cancel_job(job_id)


@app.post("/api/queue/clear")
async def queue_clear(session_id: str = "") -> dict[str, Any]:
    """Remove this session's done/failed/cancelled jobs (keep pending/running)."""
    from backend.generation_queue import generation_queue
    sid = _bind_pod_request(session_id, "POST /api/queue/clear")
    removed = await generation_queue.clear_finished(sid)
    return {"ok": True, "removed": removed}


@app.post("/api/queue/cancel-all")
async def queue_cancel_all(session_id: str = "") -> dict[str, Any]:
    """Cancel EVERY pending/preparing/generating job of one session (Mods_to_make.md line 11).

    The queue panel's "Cancel all" button. Cancels the running job's ComfyUI
    prompt (best-effort) and marks every queued job cancelled. The pod is NOT
    terminated here — the user can still terminate it, or the queue-drain
    auto-terminate fires once nothing is left.
    """
    from backend.generation_queue import generation_queue
    sid = _bind_pod_request(session_id, "POST /api/queue/cancel-all")
    cancelled = await generation_queue.cancel_all_pending(reason="user pressed Cancel all", session_id=sid)
    return {"ok": True, "cancelled": cancelled}


class QueueReorderRequest(BaseModel):
    job_ids: list[str] = []


@app.post("/api/queue/reorder")
async def queue_reorder(req: QueueReorderRequest) -> dict[str, Any]:
    """Set the FIFO order of PENDING jobs."""
    from backend.generation_queue import generation_queue
    return await generation_queue.reorder(req.job_ids or [])


class QueueReclaimRequest(BaseModel):
    enabled: bool = True


@app.post("/api/queue/reclaim")
async def queue_reclaim(req: QueueReclaimRequest) -> dict[str, Any]:
    """Enable/disable pod disk reclaim (queue panel toggle, default ON).

    POD DISK RECLAIM (user mandate 2026-09-21): between jobs, the queue worker
    safely deletes pod-side model files that no pending job needs anymore, so a
    long mixed-model queue fits in a small pod disk. The finished image is
    already saved locally, so deleting pod-side files is free.
    """
    from backend.generation_queue import generation_queue
    generation_queue.set_reclaim(req.enabled)
    return {"ok": True, "enabled": generation_queue.reclaim_enabled}


class QueueAutoTerminateRequest(BaseModel):
    enabled: bool = True


@app.post("/api/queue/auto-terminate")
async def queue_auto_terminate(req: QueueAutoTerminateRequest) -> dict[str, Any]:
    """Enable/disable auto-terminate when the queue drains (queue panel toggle, default ON).

    Mods_to_make.md line 9 (2026-09-27): when ON (default), an AI-started pod is
    auto-terminated the moment the queue drains ($0-idle guarantee). When OFF, the
    pod is left running after the queue is done.
    """
    from backend.generation_queue import generation_queue
    generation_queue.set_auto_terminate(req.enabled)
    return {"ok": True, "enabled": generation_queue.auto_terminate_on_drain}


@app.get("/api/queue/settings")
async def queue_settings() -> dict[str, Any]:
    """Return the current queue toggles (auto-terminate, reclaim, autofix)."""
    from backend.generation_queue import generation_queue
    return {
        "ok": True,
        "auto_terminate": bool(generation_queue.auto_terminate_on_drain),
        "reclaim": bool(generation_queue.reclaim_enabled),
        "autofix": bool(generation_queue.autofix_enabled),
    }


# ------------------------------------------------------------------ Characters & Body Types
# (user request 2026-09-27, Mods_to_make.md line 11): saved "locked person"
# characters and "locked physique, free person" body types. Stored LOCALLY
# (characters.json / body_types.json next to the exe); never sent to the pod.
# NOTE: /api/characters/suggest-name MUST be declared BEFORE /api/characters/{id}
# so the literal path is not captured as an id.

@app.get("/api/characters")
async def characters_list() -> dict[str, Any]:
    from backend.characters import list_characters
    return {"ok": True, "characters": list_characters()}


@app.post("/api/characters")
async def characters_create(payload: dict[str, Any]) -> dict[str, Any]:
    from backend.characters import create_character
    return {"ok": True, "character": create_character(payload or {})}


@app.post("/api/characters/suggest-name")
async def characters_suggest_name(payload: dict[str, Any]) -> dict[str, Any]:
    from backend.characters import suggest_name
    _p = payload or {}
    # kind="body_type" asks for a short descriptive physique LABEL instead of a
    # person first name (user decision 2026-09-27).
    return await suggest_name(_p.get("attributes") or {}, kind=str(_p.get("kind") or "character"))


@app.post("/api/characters/{char_id}")
async def characters_update(char_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.characters import update_character
    rec = update_character(char_id, payload or {})
    if rec is None:
        return {"ok": False, "error": "Character not found."}
    return {"ok": True, "character": rec}


@app.delete("/api/characters/{char_id}")
async def characters_delete(char_id: str) -> dict[str, Any]:
    from backend.characters import delete_character
    return {"ok": delete_character(char_id)}


@app.post("/api/characters/{char_id}/duplicate")
async def characters_duplicate(char_id: str) -> dict[str, Any]:
    from backend.characters import duplicate_character
    rec = duplicate_character(char_id)
    if rec is None:
        return {"ok": False, "error": "Character not found."}
    return {"ok": True, "character": rec}


@app.post("/api/characters/{char_id}/revert")
async def characters_revert(char_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """Revert a character to a previous version (default: the most recent snapshot)."""
    from backend.characters import revert_character
    ver = (payload or {}).get("version")
    rec = revert_character(char_id, int(ver) if ver is not None else None)
    if rec is None:
        return {"ok": False, "error": "Character not found or has no history."}
    return {"ok": True, "character": rec}


@app.get("/api/body-types")
async def body_types_list() -> dict[str, Any]:
    from backend.body_types import list_body_types
    return {"ok": True, "body_types": list_body_types()}


@app.post("/api/body-types")
async def body_types_create(payload: dict[str, Any]) -> dict[str, Any]:
    from backend.body_types import create_body_type
    return {"ok": True, "body_type": create_body_type(payload or {})}


@app.post("/api/body-types/{body_id}")
async def body_types_update(body_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.body_types import update_body_type
    rec = update_body_type(body_id, payload or {})
    if rec is None:
        return {"ok": False, "error": "Body type not found."}
    return {"ok": True, "body_type": rec}


@app.delete("/api/body-types/{body_id}")
async def body_types_delete(body_id: str) -> dict[str, Any]:
    from backend.body_types import delete_body_type
    return {"ok": delete_body_type(body_id)}


@app.post("/api/body-types/{body_id}/duplicate")
async def body_types_duplicate(body_id: str) -> dict[str, Any]:
    from backend.body_types import duplicate_body_type
    rec = duplicate_body_type(body_id)
    if rec is None:
        return {"ok": False, "error": "Body type not found."}
    return {"ok": True, "body_type": rec}


@app.post("/api/body-types/{body_id}/revert")
async def body_types_revert(body_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """Revert a body type to a previous version (default: the most recent snapshot)."""
    from backend.body_types import revert_body_type
    ver = (payload or {}).get("version")
    rec = revert_body_type(body_id, int(ver) if ver is not None else None)
    if rec is None:
        return {"ok": False, "error": "Body type not found or has no history."}
    return {"ok": True, "body_type": rec}


# ------------------------------------------------------------------ Experiment comparisons
# (user request 2026-09-24, Mods_to_make.md "Now"): the AI tags comparison
# generations with a group / role / variable / blinded flag; the viewer shows
# the pair SIDE BY SIDE; the history lists every past experiment.

@app.get("/api/experiments")
async def experiments_list() -> dict[str, Any]:
    """All comparison-experiment groups, newest first (experiment history UI)."""
    from backend.experiments import list_groups
    return {"ok": True, "groups": list_groups()}


@app.get("/api/gallery/favorites")
async def gallery_favorites_list() -> dict[str, Any]:
    """The user's starred gallery images (Mods_to_make.md line 27, 2026-09-28)."""
    from backend.gallery_favorites import load
    return {"ok": True, "favorites": load()}


class GalleryFavoriteRequest(BaseModel):
    name: str = Field(description="The output file's name (e.g. 140500_abc.png)")


@app.post("/api/gallery/favorites/toggle")
async def gallery_favorites_toggle(req: GalleryFavoriteRequest) -> dict[str, Any]:
    """Star or unstar one gallery image (USER-ONLY — the AI never sees this).

    FAVES FOLDER MIRROR (user report 2026-11-28, "Copying faves"): starring an
    image copies it into C:\\Users\\Public\\Downloads\\ComfyUI Faves; unstarring
    deletes it from that folder.
    """
    from backend.gallery_favorites import toggle, mirror_to_faves, remove_from_faves
    result = toggle(req.name)
    try:
        if result.get("favorited"):
            mirror_to_faves(_resolve_output_file(req.name))
        else:
            remove_from_faves(req.name)
    except Exception as exc:
        logger.warning("[Server] Could not mirror favorite '%s' to the faves folder: %s", req.name, exc)
    return result


@app.get("/api/experiments/batch/{group_id}/{filename}")
async def experiments_batch(group_id: str, filename: str) -> dict[str, Any]:
    """The images of ONE run batch (RUN BATCHING, wrong-image fix 2026-09-24):
    the images of the group that were generated by the SAME agent run as the
    given filename. The compare pane shows only these, so a group id the AI
    reused across two runs can never mix the experiments."""
    from backend.experiments import get_group, images_in_same_batch
    group = get_group(group_id)
    if group is None:
        raise HTTPException(status_code=404, detail=f"No experiment group '{group_id}' exists.")
    return {"ok": True, "images": images_in_same_batch(group, filename)}


@app.get("/api/experiments/group/{group_id}")
async def experiments_group(group_id: str) -> dict[str, Any]:
    """The FULL experiment group — every image from EVERY agent run
    (user decision 2026-09-25: the Experiment Viewer always shows the
    entire experiment, grouped and labeled by run)."""
    from backend.experiments import get_group
    group = get_group(group_id)
    if group is None:
        raise HTTPException(status_code=404, detail=f"No experiment group '{group_id}' exists.")
    return {"ok": True, "group": group}


def _with_experiment_refs(message: str) -> str:
    """EXPERIMENT IMAGE-ID RESOLUTION (user request 2026-09-24): the user can
    reference an experiment image by its short ID (e.g. "K7F2 was better") in
    chat. Resolve every ID found against the experiment history and attach a
    compact description of each image so the AI knows EXACTLY which image the
    user means. The original message text is kept verbatim at the top."""
    try:
        from backend.experiments import find_image_ids_in_text
        hits = find_image_ids_in_text(message)
    except Exception:
        return message
    if not hits:
        return message
    lines: list[str] = ["", "[App] Experiment image references resolved from your message:"]
    for hit in hits:
        g, img = hit.get("group") or {}, hit.get("image") or {}
        lines.append(
            f"- IMAGE ID {img.get('image_id')} — group '{g.get('group_id')}' "
            f"(variable: {g.get('variable') or 'not stated'}), role: {img.get('role')}, "
            f"file: {img.get('filename')}, intent: {img.get('intent') or '(none)'}"
        )
    return message + "\n" + "\n".join(lines)


def _character_face_reference(active_character_id: str, message: str) -> str:
    """Resolve the face_reference a character contributes to a generation run.

    STAGE 5 GAP FIX (2026-10-02): a character may carry a stored face_reference
    (a picture whose FACE is swapped onto every image of that character). When
    the user applies a character to a run — by marking it ACTIVE in the
    Characters view, or by naming it in the message — that picture must become
    the run's face_reference so the app sends it for every generation. Returns
    the stored filename, or "" when no character (or no face reference) applies.
    """
    try:
        from backend.characters import list_characters
        chars = list_characters()
    except Exception:
        return ""
    cid = str(active_character_id or "").strip()
    if cid:
        c = next((x for x in chars if str(x.get("id")) == cid), None)
        if c and str(c.get("face_reference") or "").strip():
            return str(c["face_reference"]).strip()
    low = str(message or "").lower()
    for c in chars:
        name = str(c.get("name") or "").strip()
        if name and name.lower() in low and str(c.get("face_reference") or "").strip():
            return str(c["face_reference"]).strip()
    return ""


def _plan_character_face_reference(plan: list) -> str:
    """The stored face_reference of the character a PLAN targets (fix 2026-11-26).

    A character's face_reference was resolved only from the ACTIVE character or a name
    in the goal. A LoRA/training run whose target was NOT the active character and
    whose goal did not name it (seen live 2026-11-26: target "Elin", goal "Done")
    carried NO face reference, so the ReActor swap never ran and the training images
    did not match the reference. Scan the plan's steps for a targeted character and
    return its stored face_reference ("" when none applies).
    """
    wanted: list[str] = []
    for step in (plan or []):
        act = step.get("action") if isinstance(step, dict) else None
        if not isinstance(act, dict):
            continue
        for cand in (act.get("target"), act.get("character")):
            if isinstance(cand, dict):
                cid = str(cand.get("id") or cand.get("character_id") or cand.get("name") or "").strip()
            elif isinstance(cand, str):
                cid = cand.strip()
            else:
                cid = ""
            if cid:
                wanted.append(cid)
    if not wanted:
        return ""
    try:
        from backend.characters import list_characters
        chars = list_characters()
    except Exception:
        return ""
    low = " ".join(wanted).lower()
    for c in chars:
        cid = str(c.get("id") or "").strip()
        name = str(c.get("name") or "").strip()
        if ((cid and cid.lower() in low) or (name and name.lower() in low)) and str(c.get("face_reference") or "").strip():
            return str(c["face_reference"]).strip()
    return ""


def _with_character_refs(message: str) -> str:
    """CHARACTER / BODY-TYPE NAME RESOLUTION (user request 2026-09-27, Mods_to_make.md
    line 11): the user can name a saved character or body type in chat (e.g.
    "generate Ava on a beach"). Resolve every saved name found in the message and
    attach a compact definition so the AI knows EXACTLY which one the user means.
    The original message text is kept verbatim at the top."""
    try:
        from backend.characters import list_characters
        from backend.body_types import list_body_types
        chars = list_characters()
        bts = list_body_types()
    except Exception:
        return message
    low = message.lower()
    lines: list[str] = []
    for c in chars:
        name = str(c.get("name") or "").strip()
        if name and name.lower() in low:
            _face = str(c.get("face_reference") or "").strip()
            _face_note = (
                f" face reference (ReActor face swap, applied automatically): {_face}."
                if _face else ""
            )
            _lora = str(c.get("character_lora") or "").strip()
            _trig = str(c.get("trigger_word") or "").strip()
            lines.append(
                f"- CHARACTER '{name}' (id={c.get('id')}) — gender: {c.get('gender') or '?'}, "
                f"trained LoRA: {_lora or '(none yet — cannot reproduce the person until one is trained)'}, "
                f"trigger word: {_trig or '(none)'}."
                f"{_face_note} "
                f"QUEUE the character's trained LoRA (add_model, model_type loras) and include its trigger word in the prompt; vary ONLY the scene."
            )
    for b in bts:
        name = str(b.get("name") or "").strip()
        if name and name.lower() in low:
            _blora = str(b.get("body_lora") or "").strip()
            _btrig = str(b.get("trigger_word") or "").strip()
            lines.append(
                f"- BODY TYPE '{name}' (id={b.get('id')}) — gender: {b.get('gender') or '?'}, "
                f"trained LoRA: {_blora or '(none yet — cannot reproduce the physique until one is trained)'}, "
                f"trigger word: {_btrig or '(none)'}. "
                f"QUEUE the body type's trained LoRA (add_model, model_type loras) and include its trigger word in the prompt; let the free person vary."
            )
    if not lines:
        return message
    return message + "\n\n[App] Saved character/body-type references resolved from your message:\n" + "\n".join(lines)


def _with_attached_image_context(message: str, filenames: list[str] | None) -> str:
    """ATTACHED-IMAGE CONTEXT (user request 2026-09-27): when the user sends
    the conversation's inline images with a message (the "Include images in
    messages" option), the AI receives the PIXELS but not their filenames or
    experiment links. Resolve each attached filename against the experiment
    history and append a compact block (group / variable / role / image ID /
    intent) so the AI can run a proper experiment analysis. The original
    message text is kept verbatim at the top. A filename that is not part of
    an experiment is listed as such (the AI still analyzes its pixels)."""
    names = [str(n or "").strip() for n in (filenames or []) if str(n or "").strip()]
    if not names:
        return message
    try:
        from backend.experiments import load_history
        groups = load_history().get("groups") or []
    except Exception:
        return message
    # filename -> (group, image) index across every experiment group.
    index: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
    for g in groups:
        if not isinstance(g, dict):
            continue
        for img in g.get("images") or []:
            if not isinstance(img, dict):
                continue
            fn = str(img.get("filename") or "")
            if fn:
                index[fn] = (g, img)
    lines: list[str] = ["", "[App] The images attached to this message, in order:"]
    for idx, name in enumerate(names, 1):
        hit = index.get(name)
        if hit:
            g, img = hit
            lines.append(
                f"- image {idx}: {name} — experiment group '{g.get('group_id')}' "
                f"(variable: {g.get('variable') or 'not stated'}), role: {img.get('role')}, "
                f"image ID: {img.get('image_id')}, intent: {img.get('intent') or '(none)'}"
            )
        else:
            lines.append(f"- image {idx}: {name} (not part of an experiment)")
    return message + "\n" + "\n".join(lines)


# ------------------------------------------------------------------ Progress WebSocket

class AssistantChatRequest(BaseModel):
    message: str
    session_id: str = ""  # sessions.json id of the chat this turn belongs to
    history: list[dict[str, str]] = []
    ui_state: dict[str, Any] = {}
    # LAUNCH PREFERENCES (user request 2026-12-13): the user's GPU dropdown,
    # pre-built-image toggle and strict-GPU toggle, so an AI-requested early pod
    # start honours them exactly like an agent run does.
    launch_prefs: dict[str, Any] = Field(default_factory=dict)
    # ASK-AI IMAGE ATTACHMENT (user mandate 2026-09-23, Mods_to_make.md "Now"):
    # the image viewer's "Ask AI" pane can attach the image itself (a
    # downscaled data-URL) so the AI can LOOK at it directly. Optional — every
    # other caller sends no image and behaves exactly as before.
    # COMPARISON FEEDBACK (user request 2026-09-24): this may also be a LIST of
    # data URLs (the compare pane attaches BOTH experiment pictures). Both
    # shapes pass through unchanged to the assistant.
    image_data: str | list[str] | None = None
    # INCLUDE IMAGES IN MESSAGES (user request 2026-09-27): when the user turns
    # on the AI-panel option, the conversation's inline images ride along with
    # every message. The filenames are sent so the backend can attach each
    # image's experiment context (group / variable / role / image ID / intent)
    # — the AI sees the pixels AND knows which experiment they belong to.
    image_filenames: list[str] | None = None
    # REFERENCE IMAGE (user request 2026-10-02): the stored filename of a
    # reference picture the user attached in the AI panel. The app appends a
    # note to the message so the AI KNOWS a picture is attached and plans the
    # generation from it (img2img). "" = none.
    reference_image: str = ""
    # ATTACHMENTS (user mandate 2026-11-25): the numbered pictures/clips attached
    # to this turn — [{number, filename, kind}]. The app tells the AI which number
    # is which file so the user's "image 1" is unambiguous.
    attachments: list[dict[str, Any]] = Field(default_factory=list)
    # PRIOR-TURN ATTACHMENTS (user decision 2026-11-26): every picture/clip sent
    # earlier in this chat, each still carrying its chat-unique number. Without
    # this, a later turn had NO filename for an earlier picture, so the AI GUESSED
    # one, image_metadata returned empty, and it could not set a face_reference —
    # the identity drifted. With it, the AI can name any earlier file by number.
    chat_attachments: list[dict[str, Any]] = Field(default_factory=list)
    # CONVERSATION ID (user report 2026-11-28, "Cost tracking"): the chat's
    # conversation id, sent with every turn so whole-conversation costs can be
    # summed and averaged for the endpoint picker's new-chat estimate. A new chat
    # (Clear Chat / app start) mints a fresh id.
    conversation_id: str | None = None
    # GENERATOR CONTROLS (Options A + C): user-locked settings from the Create view.
    locked_settings: dict[str, Any] = Field(default_factory=dict)


# BATCHED VISION (user decision 2026-11-26): at most this many attached pictures
# are sent to the model as pixels in ONE request. A large training set sent at
# once made a vision provider return HTTP 404 and killed the audit; a small batch
# keeps each request safe, and the AI audits the rest in follow-up batches.
VISION_ATTACH_MAX = 6


def _with_attachment_numbers_note(message: str, attachments: list, prior_attachments: list | None = None) -> str:
    """Prepend the number→file map so the AI can line up "image 1" correctly.

    USER MANDATE (2026-11-25): every attachment carries a chat-unique number, and
    the user may refer to a picture by that number. The AI must see which number
    is which file so it can decide how to use each one.
    PRIOR-TURN ATTACHMENTS (user decision 2026-11-26): a picture attached in an
    EARLIER message keeps its number, so its filename is listed here too — that is
    how the AI can fetch image_metadata for it later (it never has to guess).
    """
    merged: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    for a in list(attachments or []) + list(prior_attachments or []):
        if not isinstance(a, dict):
            continue
        n = a.get("number")
        names = a.get("filenames")
        if not names:
            one = str(a.get("filename") or "").strip()
            names = [one] if one else []
        names = [str(x).strip() for x in names if str(x).strip()]
        if n is None or not names:
            continue
        key = str(n)
        if key in seen:
            continue
        seen.add(key)
        merged.append((key, ", ".join(names), str(a.get("kind") or "image")))
    if not merged:
        return message
    # CURRENT-TURN numbers: a picture attached THIS turn is shown to the model as
    # pixels; an earlier one is listed by name only.
    current: set[str] = set()
    for a in (attachments or []):
        if isinstance(a, dict) and a.get("number") is not None:
            current.add(str(a.get("number")))
    merged.sort(key=lambda t: (int(t[0]) if t[0].isdigit() else 0))
    lines = [
        f"  {n} = {names} ({kind})" + ("" if n in current else " (from an earlier message)")
        for n, names, kind in merged
    ]
    note = (
        "[ATTACHMENTS ARE NUMBERED FOR THIS CHAT. The user may refer to a picture by its number "
        "(e.g. \"image 1\"). Every file attached in this chat, by number:\n" + "\n".join(lines) +
        "\nWhen you plan a generation, set reference_image (start from it), face_reference (swap its "
        "face) or control_reference (match its pose) in your action to the FILENAME of the attachment "
        "you mean. The numbers stay the same for the whole chat, so you can name a file attached in "
        "an earlier message by its number.]"
    )
    current_images = sum(1 for n, _names, kind in merged if n in current and kind != "video")
    if current_images > VISION_ATTACH_MAX:
        note += (
            f"\n[Only the first {VISION_ATTACH_MAX} pictures attached to this message are shown to you "
            f"as pixels. To audit the rest, ask the user to attach the next batch.]"
        )
    return f"{message}\n\n{note}"


def _with_locked_settings_note(message: str, locked_settings: dict[str, Any] | None) -> str:
    """Append user-guided generator settings when any non-Auto control is active."""
    if not locked_settings or not isinstance(locked_settings, dict):
        return message

    def _is_active_str(v: Any) -> str:
        s = str(v or "").strip()
        return "" if not s or s.lower() == "auto" else s

    lines: list[str] = []
    active_keys: list[str] = []

    mode = _is_active_str(locked_settings.get("mode")).lower()
    if mode in ("image", "video"):
        lines.append(f"- Mode: {mode}")
        active_keys.append("mode")
    else:
        mode = ""

    if model_family := _is_active_str(locked_settings.get("model_family")):
        lines.append(
            f"- Base model family: {model_family} "
            "(pick the best specific checkpoint, LoRAs, and settings within this family)"
        )
        active_keys.append("model_family")
    elif model := _is_active_str(locked_settings.get("model")):
        lines.append(
            f"- Base model family: {model} "
            "(pick the best specific checkpoint, LoRAs, and settings within this family)"
        )
        active_keys.append("model")

    if aspect := _is_active_str(locked_settings.get("aspect")):
        lines.append(f"- Aspect ratio: {aspect}")
        active_keys.append("aspect")

    dur_raw = locked_settings.get("duration_s")
    if isinstance(dur_raw, (int, float)) and not isinstance(dur_raw, bool) and dur_raw > 0:
        dur_i = int(round(float(dur_raw)))
        dur_map = {3: "~3s (Short)", 5: "~5s (Medium)", 8: "~8s (Long)"}
        dur_label = dur_map.get(dur_i, f"{dur_i}s")
        lines.append(f"- Video length: {dur_label}")
        active_keys.append("duration_s")

    if quality := _is_active_str(locked_settings.get("quality")):
        q_map = {"draft": "Fast Draft", "cinema": "Cinema"}
        lines.append(f"- Video quality: {q_map.get(quality.lower(), quality)}")
        active_keys.append("quality")

    opening_still = locked_settings.get("opening_still")
    if isinstance(opening_still, bool):
        lines.append(
            "- Opening still first: On (makes a crisp photo first, then animates it)"
            if opening_still
            else "- Opening still first: Off"
        )
        active_keys.append("opening_still")

    if locked_settings.get("multi_scene") is True:
        lines.append("- Multi-scene film: On (splits the idea into connected scenes)")
        active_keys.append("multi_scene")
    if locked_settings.get("rife_2x") is True:
        lines.append("- Smooth motion (2x): On (doubles smoothness with RIFE)")
        active_keys.append("rife_2x")
    if cinema_grade := _is_active_str(locked_settings.get("cinema_grade")):
        lines.append(f"- Film color look: {cinema_grade}")
        active_keys.append("cinema_grade")

    if not lines:
        return message

    if mode in ("image", "video"):
        header = "[User Guidance — follow the user's chosen settings below; decide everything not listed yourself]"
    else:
        header = (
            "[User Guidance (Mode: Auto) — follow the user's written request FIRST. "
            "Apply a setting below ONLY if it fits what the user asked for, and IGNORE any setting that does not apply "
            "(for example, ignore video length or video extras if the user asked for an image). "
            "Never switch from image to video just because a video option is listed.]"
        )

    logger.info(
        "[Server] Locked generator settings attached (%d): %s",
        len(active_keys),
        ", ".join(active_keys),
    )
    return f"{message}\n\n{header}\n" + "\n".join(lines)


def _active_model_sees_images() -> bool:
    """True when the selected AI model accepts image input."""
    try:
        from backend.assistant import get_active_model
        from backend.model_catalog import get_catalog
        m = get_catalog()._cached_model(get_active_model())
        return bool(m and m.get("vision"))
    except Exception:
        return False


def _vision_image_data(attachments: list, extra_names: list) -> list[str]:
    """The attached pictures as data-URLs, but ONLY when the model can see images.

    USER MANDATE (2026-11-25): a vision-capable model must actually SEE the
    attached pictures, so the app sends their bytes (not just the filename).
    Returns [] when the model is text-only or nothing readable is attached.
    """
    import base64 as _b64
    from backend.reference_images import reference_image_path
    from backend.saved_references import saved_reference_path
    if not _active_model_sees_images():
        return []
    names: list[str] = []
    for a in (attachments or []):
        if isinstance(a, dict) and str(a.get("kind") or "image") != "video":
            fns = a.get("filenames") or ([a.get("filename")] if a.get("filename") else [])
            for fn in fns:
                fn = str(fn or "").strip()
                if fn:
                    names.append(fn)
    for n in (extra_names or []):
        n = str(n or "").strip()
        if n:
            names.append(n)
    out: list[str] = []
    seen: set[str] = set()
    for fn in names:
        if fn in seen:
            continue
        seen.add(fn)
        p = reference_image_path(fn) or saved_reference_path(fn)
        if not p:
            continue
        try:
            ext = p.suffix.lower()
            mime = "image/png" if ext == ".png" else ("image/webp" if ext == ".webp" else "image/jpeg")
            out.append(f"data:{mime};base64,{_b64.b64encode(p.read_bytes()).decode('ascii')}")
        except OSError:
            continue
    # BATCHED VISION (user decision 2026-11-26): never send an unbounded image
    # payload to the provider — a large set returned HTTP 404 from one provider
    # and killed the audit. Only the first VISION_ATTACH_MAX pictures ride this
    # request; the attachment note tells the AI how many are shown so it asks the
    # user for the next batch.
    if len(out) > VISION_ATTACH_MAX:
        logger.warning(
            "[Server] Vision attachments capped at %d (had %d) — the audit proceeds in batches.",
            VISION_ATTACH_MAX, len(out),
        )
        out = out[:VISION_ATTACH_MAX]
    return out


def _with_reference_image_note(message: str, attachments: list) -> str:
    """Append a plain-English note about the pictures attached to this turn.

    The app does NOT decide how an attached picture is used — the AI does, from
    the user's words. This note tells the AI that pictures are attached, that it
    must name the use field itself, and that a picture supplies ONLY the one part
    the user asks for (everything else is generated from scratch by the normal
    six-concept process). When the app generated the picture, its embedded recipe
    is handed over as information about what the picture is.
    """
    files: list[str] = []
    for a in (attachments or []):
        if not isinstance(a, dict):
            continue
        if str(a.get("kind") or "image") == "video":
            continue
        names = a.get("filenames") or ([a.get("filename")] if a.get("filename") else [])
        for n in names:
            n = str(n or "").strip()
            if n and n not in files:
                files.append(n)
    if not files:
        return message
    ref = files[0]
    note = (
        "[HOW THE ATTACHED PICTURES ARE USED: the app does NOT choose the use — YOU do, from "
        "the user's words. A picture supplies ONLY the one part the user asks for; everything "
        "else is generated from scratch by the normal six-concept process. If you name no use "
        "field in your action, the picture is NOT used.]"
    )
    # REFERENCE SHEET (user request 2026-11-24): the attached picture may be a
    # grid the app built from several photos of one person. Say so plainly so the
    # AI treats it as an identity reference and never mistakes the grid for the
    # scene on screen.
    try:
        from backend.reference_images import reference_sheet_meta
        _sheet = reference_sheet_meta(ref)
    except Exception:
        _sheet = None
    if _sheet:
        _count = int(_sheet.get("count") or 0)
        note = (
            f'[A REFERENCE SHEET IS ATTACHED: "{ref}" is a grid of {_count} separate photos of the '
            "SAME person, one numbered panel per angle. It is NOT a scene — never describe its grid, "
            "panels, numbers, or layout as part of the picture. Treat it as the identity reference: "
            "the person's real face, body, proportions, and skin tone across several views.]"
        )
    out = f"{message}\n\n{note}"
    # RECIPE OF THE ATTACHED PICTURE (user mandate 2026-11-24): when the app
    # generated this picture, its prompt + settings are embedded in the file.
    # Hand them over as INFORMATION about what the picture is — the AI decides
    # what the user wants kept.
    recipe = None
    try:
        from backend.reference_images import resolve_reference_path
        from backend.image_metadata import recipe_for_path
        _p = resolve_reference_path(ref)
        recipe = recipe_for_path(_p) if _p else None
    except Exception as exc:
        logger.warning("[Server] Could not read the attached picture's recipe (non-fatal): %s", exc)
    if recipe:
        rlines = [
            "",
            "[RECIPE OF THE ATTACHED PICTURE — the app generated it, so its exact recipe is "
            "embedded in the file. This is INFORMATION about what the picture is; never guess "
            "what the picture shows.",
        ]
        if recipe.get("positive"):
            rlines.append(f"- prompt: {recipe['positive']}")
        if recipe.get("negative"):
            rlines.append(f"- negative prompt: {recipe['negative']}")
        _models = recipe.get("models") or []
        if _models:
            rlines.append("- models: " + ", ".join(f"{m.get('type')}: {m.get('name')}" for m in _models))
        _loras = recipe.get("loras") or []
        if _loras:
            rlines.append("- LoRAs: " + ", ".join(f"{l.get('name')} (strength {l.get('strength')})" for l in _loras))
        _bits = []
        if recipe.get("steps") is not None:
            _bits.append(f"steps {recipe['steps']}")
        if recipe.get("cfg") is not None:
            _bits.append(f"cfg {recipe['cfg']}")
        if recipe.get("sampler"):
            _bits.append(f"sampler {recipe['sampler']}/{recipe.get('scheduler') or '?'}")
        if recipe.get("resolution"):
            _bits.append(f"size {recipe['resolution']}")
        if _bits:
            rlines.append("- settings: " + ", ".join(_bits))
        rlines.append("]")
        out = out + "\n" + "\n".join(rlines)
    else:
        out = out + (
            "\n\n[The attached picture has NO embedded generation recipe (it was not made by "
            "this app), so its prompt cannot be read — work from the user's words.]"
        )
    return out


def _apply_launch_prefs(prefs: dict[str, Any] | None, user_message: str = "") -> None:
    """Hand the chat turn's launch preferences + expected batch size to the agent loop (early pod start)."""
    try:
        from backend.agent_loop import (
            set_launch_prefs,
            set_expected_queue_size,
            _infer_queue_size_from_text,
        )
        _qsz = _infer_queue_size_from_text(user_message)
        if isinstance(prefs, dict) and prefs:
            set_launch_prefs(
                str(prefs.get("user_gpu_id") or ""),
                bool(prefs.get("use_baked_image")),
                bool(prefs.get("strict_gpu")),
                expected_queue_size=_qsz,
            )
        else:
            set_expected_queue_size(_qsz)
    except Exception as exc:
        logger.warning("[Server] Could not apply the chat turn's launch preferences: %s", exc)


@app.post("/api/assistant/chat")
async def assistant_chat(req: AssistantChatRequest) -> dict[str, Any]:
    """One turn with the built-in AI assistant (OpenRouter-backed)."""
    from backend.assistant import chat as assistant_reply

    if not req.message.strip():
        raise HTTPException(status_code=400, detail="Message is empty.")
    session_ctx.bind(_session_for_request(req.session_id, "POST /api/assistant/chat"))
    _apply_launch_prefs(req.launch_prefs, req.message)
    try:
        # assistant_reply returns {"reply": str, "actions": [...], "plan": [...]} — pass through as-is.
        # _with_experiment_refs resolves any experiment IMAGE IDs the user typed
        # (e.g. "K7F2 was better") into full image descriptions for the AI.
        # _with_attached_image_context appends the experiment context of the
        # images attached via the "Include images in messages" option.
        _msg = _with_locked_settings_note(
            _with_attachment_numbers_note(_with_reference_image_note(_with_character_refs(_with_attached_image_context(_with_experiment_refs(req.message.strip()), req.image_filenames)), req.attachments), req.attachments, req.chat_attachments),
            req.locked_settings,
        )
        _image_data = req.image_data or _vision_image_data(req.attachments, [])
        result = await assistant_reply(_msg, req.history, req.ui_state, _image_data)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return result


@app.post("/api/assistant/chat/stream")
async def assistant_chat_stream(req: AssistantChatRequest) -> StreamingResponse:
    """Stream one assistant turn as Server-Sent Events.

    Emits `data: <json>` lines with types: status, reasoning, content, done,
    error. The frontend shows "API Request..." while connecting, then streams
    the model's live reasoning and reply in real time.
    """
    from backend.assistant import chat_stream

    if not req.message.strip():
        raise HTTPException(status_code=400, detail="Message is empty.")
    sid = _session_for_request(req.session_id, "POST /api/assistant/chat/stream")
    session_ctx.bind(sid)
    _apply_launch_prefs(req.launch_prefs, req.message)

    async def event_source():
        # The response body runs outside the endpoint's context, so it names its session again.
        session_ctx.bind(sid)
        # _with_experiment_refs resolves any experiment IMAGE IDs the user typed
        # (e.g. "K7F2 was better") into full image descriptions for the AI.
        # _with_attached_image_context appends the experiment context of the
        # images attached via the "Include images in messages" option.
        _msg = _with_locked_settings_note(
            _with_attachment_numbers_note(_with_reference_image_note(_with_character_refs(_with_attached_image_context(_with_experiment_refs(req.message.strip()), req.image_filenames)), req.attachments), req.attachments, req.chat_attachments),
            req.locked_settings,
        )
        _image_data = req.image_data or _vision_image_data(req.attachments, [])
        # The reply runs in its own task so that deleting the chat can stop it.
        events: asyncio.Queue = asyncio.Queue()

        async def _produce() -> None:
            async for evt in chat_stream(_msg, req.history, req.ui_state, _image_data, req.conversation_id):
                events.put_nowait(evt)

        task = asyncio.create_task(_produce())
        mine = _reply_tasks.setdefault(sid, set())
        mine.add(task)
        task.add_done_callback(lambda t: (mine.discard(t), events.put_nowait(None)))
        try:
            while (evt := await events.get()) is not None:
                yield f"data: {json.dumps(evt, ensure_ascii=False)}\n\n"
            if task.cancelled():
                stopped = {"type": "error", "message": "The reply was stopped because this chat is being deleted."}
                yield f"data: {json.dumps(stopped)}\n\n"
            else:
                task.result()   # an error in the reply surfaces as before
        finally:
            task.cancel()   # the screen closed the stream; no effect once the reply is done

    return StreamingResponse(
        event_source(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/assistant/plan-writer/chat")
async def assistant_plan_writer_chat(req: dict[str, Any]) -> dict[str, Any]:
    """Direct follow-up turn with the Stage 2 Plan-Writer model."""
    from backend.assistant import chat_plan_writer_followup

    message = str(req.get("message") or "").strip()
    if not message:
        raise HTTPException(status_code=400, detail="Message is empty.")
    history = req.get("history") or []
    context = str(req.get("context") or "")
    stage1_reply = str(req.get("stage1_reply") or "")
    original_request = str(req.get("original_request") or "")
    session_ctx.bind(_session_for_request(str(req.get("session_id") or ""), "POST /api/assistant/plan-writer/chat"))
    try:
        return await chat_plan_writer_followup(
            message=message,
            history=history,
            context=context,
            stage1_reply=stage1_reply,
            original_request=original_request,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@app.get("/api/assistant/models")
async def assistant_models(force: int = 0) -> dict[str, Any]:
    """List available OpenRouter models + the active model/endpoint selection.

    The list is cached by the shared ModelCatalog (backend.model_catalog), which
    also owns endpoint pricing/health. No API key is ever returned to the
    frontend.
    """
    from backend.config import openrouter_api_key as _openrouter_api_key
    from backend.assistant import get_active_model, get_active_selection
    from backend.model_catalog import get_catalog

    active = get_active_model()
    selection = get_active_selection()
    _api_key = _openrouter_api_key()
    if not _api_key:
        return {"ok": True, "active": active, "active_selection": selection, "models": [], "note": "OPENROUTER_API_KEY not set."}
    result = await get_catalog().fetch_models(_api_key, force=bool(force))
    logger.info("[Server] OpenRouter model list: %d chat-capable model(s), active=%s.", len(result.get("models") or []), active)
    return {
        "ok": True,
        "active": active,
        "active_selection": selection,
        "models": result.get("models") or [],
        "source": result.get("source"),
        "fetched_at": result.get("fetched_at"),
        "note": result.get("note"),
    }


@app.get("/api/assistant/endpoints")
async def assistant_endpoints(model: str, force: int = 0, vision: int = 0, stream: int = 1) -> dict[str, Any]:
    """List every provider endpoint for one model, with rates + health, and a
    CHEAPEST recommendation for a representative request.

    `model` is a query parameter (model ids contain slashes). `force=1` bypasses
    the price cache; `vision=1`/`stream=0` shape the recommendation.
    """
    from backend.config import openrouter_api_key as _openrouter_api_key
    from backend.model_catalog import get_catalog, estimate_tokens_for_request

    model = (model or "").strip()
    if not model:
        raise HTTPException(status_code=400, detail="model is required.")
    _api_key = _openrouter_api_key()
    if not _api_key:
        return {"ok": True, "model": model, "endpoints": [], "note": "OPENROUTER_API_KEY not set."}

    catalog = get_catalog()
    result = await catalog.fetch_endpoints(model, _api_key, force=bool(force))
    estimate = {
        "prompt_tokens": 4000,
        "completion_tokens": 800,
        "reasoning_tokens": 0,
        "cached_tokens": 0,
        "cache_write_tokens": 0,
        "images": 1 if vision else 0,
        "basis": "ui-default",
    }
    recommended: dict[str, Any] = {}
    try:
        rec = await catalog.choose_endpoint(
            model, estimate, {"stream": bool(stream), "vision": bool(vision)},
            _api_key, allow_free=False, allow_fallbacks=True,
        )
        recommended = {
            "endpoint": rec.get("endpoint"),
            "expected_cost": rec.get("expected_cost"),
            "breakdown": rec.get("breakdown"),
            "candidates": rec.get("candidates") or [],
            "note": rec.get("note") or "",
        }
    except Exception as exc:
        logger.warning("[Server] Endpoint recommendation failed for %s: %s", model, exc)
        recommended = {"note": f"recommendation failed: {exc}"}
    # NEW-CHAT COST PROJECTION (user report 2026-11-28, "Cost tracking"): the
    # picker's "est $" must show what a whole NEW chat typically costs with this
    # model/endpoint — the average total cost of past conversations (per endpoint,
    # falling back to per model). Until conversations are recorded it stays None.
    try:
        from backend.assistant_usage import conversation_averages
        _avgs = conversation_averages(days=30)
        _ep = recommended.get("endpoint") if isinstance(recommended.get("endpoint"), dict) else None
        _ep_slug = (_ep or {}).get("provider_slug") or (_ep or {}).get("slug")
        _ep_avg = (_avgs.get("by_provider") or {}).get(_ep_slug, {}).get("avg_cost") if _ep_slug else None
        _model_avg = (_avgs.get("by_model") or {}).get(model, {}).get("avg_cost")
        recommended["conversation_estimate"] = _ep_avg if _ep_avg is not None else _model_avg
    except Exception as exc:
        logger.warning("[Server] Conversation cost estimate failed for %s: %s", model, exc)
        recommended["conversation_estimate"] = None
    return {
        "ok": True,
        "model": model,
        "endpoints": result.get("endpoints") or [],
        "recommended": recommended,
        "source": result.get("source"),
        "fetched_at": result.get("fetched_at"),
        "note": result.get("note"),
    }


class AutofixToggleRequest(BaseModel):
    enabled: bool = False


@app.get("/api/assistant/autofix")
async def assistant_autofix_get() -> dict[str, Any]:
    """The AI autofix (self-correct) toggle — OFF by default (user report 2026-11-28)."""
    from backend.generation_queue import generation_queue
    return {"ok": True, "enabled": bool(generation_queue.autofix_enabled)}


@app.post("/api/assistant/autofix")
async def assistant_autofix_set(req: AutofixToggleRequest) -> dict[str, Any]:
    """Turn the AI self-correct (autofix) loop on or off (user report 2026-11-28)."""
    from backend.generation_queue import generation_queue
    generation_queue.set_autofix(req.enabled)
    return {"ok": True, "enabled": bool(generation_queue.autofix_enabled)}


class FastBootToggleRequest(BaseModel):
    enabled: bool = True
    timeout_min: float = 60.0


@app.get("/api/assistant/fast-boot")
async def assistant_fast_boot_get() -> dict[str, Any]:
    """Fast Boot Mode toggle + network-volume idle timeout (2026-11-29). Default
    ON; persisted next to the exe (app_settings.json), like the autofix toggle."""
    from backend.generation_queue import generation_queue
    return {"ok": True,
            "enabled": bool(generation_queue.fast_boot_enabled),
            "timeout_min": float(generation_queue.fast_boot_timeout_min)}


@app.post("/api/assistant/fast-boot")
async def assistant_fast_boot_set(req: FastBootToggleRequest) -> dict[str, Any]:
    """Turn Fast Boot Mode on/off and set the volume idle timeout
    (2026-11-29, user-approved design)."""
    from backend.generation_queue import generation_queue
    generation_queue.set_fast_boot(bool(req.enabled), float(req.timeout_min))
    return {"ok": True,
            "enabled": bool(generation_queue.fast_boot_enabled),
            "timeout_min": float(generation_queue.fast_boot_timeout_min)}


class ParkedPodSettingsRequest(BaseModel):
    park_enabled: bool | None = None
    park_race_losers: bool | None = None
    race_swap_enabled: bool | None = None
    keep_warm_enabled: bool | None = None
    keep_warm_minutes: int | None = None
    parked_idle_terminate_minutes: int | None = None


class SpeedSwitchesRequest(BaseModel):
    fp8_fast: bool | None = None
    diffusion_graphs: bool | None = None
    autotune: bool | None = None
    fast_disk: bool | None = None
    int8_vae: bool | None = None
    fp16_accumulation: bool | None = None
    sparse_attention: bool | None = None
    easycache: bool | None = None
    cuda_graphs: bool | None = None


@app.get("/api/speed-switches")
async def speed_switches_get() -> dict[str, Any]:
    """ComfyUI speed switches (fp8 fast maths, diffusion graphs, autotune, fast disk); all default on."""
    from backend.speed_switches import load_speed_switches
    return load_speed_switches()


@app.post("/api/speed-switches")
async def speed_switches_set(req: SpeedSwitchesRequest) -> dict[str, Any]:
    """Save the speed switches; they apply to the NEXT ComfyUI launch on a pod."""
    from backend.speed_switches import save_speed_switches
    return save_speed_switches(req.model_dump())


@app.get("/api/pods/parked")
async def pods_parked_get() -> dict[str, Any]:
    """Return the parked-pod pool, storage cost, keep-warm countdown, and settings."""
    return runpod_manager.get_parked_status()


@app.post("/api/pods/parked/settings")
async def pods_parked_settings_set(req: ParkedPodSettingsRequest) -> dict[str, Any]:
    """Update parked-pod + keep-warm settings, persist them, and broadcast."""
    was_kw_enabled = bool(runpod_manager.keep_warm_enabled)
    status = runpod_manager.update_parked_settings(
        park_enabled=req.park_enabled,
        park_race_losers=req.park_race_losers,
        race_swap_enabled=req.race_swap_enabled,
        keep_warm_enabled=req.keep_warm_enabled,
        keep_warm_minutes=req.keep_warm_minutes,
        parked_idle_terminate_minutes=req.parked_idle_terminate_minutes,
    )
    if was_kw_enabled and not runpod_manager.keep_warm_enabled:
        for mgr in pod_managers.all():   # every session's kept-warm pod is parked, as itself
            if mgr._keep_warm_deadline > 0 and mgr.state.status == "running":
                with session_ctx.use(mgr.session_id):
                    asyncio.create_task(mgr.stop_pod_to_pool(reason="keep-warm turned off"))
    await broadcast({"type": "parked_pods_updated", "data": status})
    return status


@app.delete("/api/pods/parked/{pod_id}")
async def pods_parked_delete_one(pod_id: str) -> dict[str, Any]:
    """Terminate ONE parked pod (manual user action from the parked-pods panel)."""
    return await runpod_manager.terminate_one_parked_pod(pod_id, reason="manual delete of one parked pod")


@app.post("/api/pods/parked/terminate-all")
async def pods_parked_terminate_all() -> dict[str, Any]:
    """Terminate every parked pod immediately."""
    return await runpod_manager.terminate_all_parked_pods(reason="manual clear")


class AgentModeToggleRequest(BaseModel):
    use_vscode_agent: bool = False


@app.get("/api/settings/agent-mode")
async def agent_mode_get() -> dict[str, Any]:
    """Return whether 'Use VS Code for Agent' mode is active."""
    from backend.generation_queue import load_use_vscode_agent_setting
    return {"ok": True, "use_vscode_agent": load_use_vscode_agent_setting()}


@app.post("/api/settings/agent-mode")
async def agent_mode_set(req: AgentModeToggleRequest) -> dict[str, Any]:
    """Toggle 'Use VS Code for Agent' mode and broadcast to connected clients."""
    from backend.generation_queue import save_use_vscode_agent_setting
    enabled = bool(req.use_vscode_agent)
    save_use_vscode_agent_setting(enabled)
    logger.info("[Server] Use VS Code for Agent set to %s.", enabled)
    await broadcast({"type": "agent_mode_changed", "data": {"use_vscode_agent": enabled}})
    return {"ok": True, "use_vscode_agent": enabled}


class WanOutputFpsRequest(BaseModel):
    wan_output_fps: int | None = None
    fps: int | None = None


@app.get("/api/settings/wan-output-fps")
async def wan_output_fps_get() -> dict[str, Any]:
    """Wan output frame rate (user decision 2026-12-22): 16 = off, 24 (default), 32, 48. Wan renders 16 fps; RIFE raises it."""
    from backend.generation_queue import load_wan_output_fps_setting
    v = load_wan_output_fps_setting()
    return {"ok": True, "fps": v, "wan_output_fps": v, "allowed": [16, 24, 32, 48]}


@app.post("/api/settings/wan-output-fps")
async def wan_output_fps_set(req: WanOutputFpsRequest) -> dict[str, Any]:
    from backend.generation_queue import save_wan_output_fps_setting
    raw = req.wan_output_fps if req.wan_output_fps is not None else req.fps
    v = save_wan_output_fps_setting(raw if raw is not None else 24)
    logger.info("[VideoSpeed] Wan output fps set to %s (asked for %s).", v, raw)
    return {"ok": True, "fps": v, "wan_output_fps": v}


class VideoFaceSwapRequest(BaseModel):
    enabled: bool = False


@app.get("/api/settings/video-face-swap")
async def video_face_swap_get() -> dict[str, Any]:
    """'Face swap on video frames' (Long-form 11): default OFF. A plan's video_face_swap overrides it per film."""
    from backend.generation_queue import load_video_face_swap_setting
    return {"ok": True, "enabled": load_video_face_swap_setting()}


@app.post("/api/settings/video-face-swap")
async def video_face_swap_set(req: VideoFaceSwapRequest) -> dict[str, Any]:
    from backend.generation_queue import save_video_face_swap_setting
    save_video_face_swap_setting(bool(req.enabled))
    logger.info("[Server] Face swap on video frames set to %s.", bool(req.enabled))
    return {"ok": True, "enabled": bool(req.enabled)}


class ComputeProviderRequest(BaseModel):
    provider: str


@app.get("/api/settings/compute-provider")
async def compute_provider_get() -> dict[str, Any]:
    """'Where to generate' (2026-12-15): the chosen compute provider + every option
    with whether it is set up. Read-only; the AI never changes this."""
    from backend.providers import registry
    return {"ok": True, "selected": registry.get_selected(), "providers": registry.list_providers()}


@app.post("/api/settings/compute-provider")
async def compute_provider_set(req: ComputeProviderRequest) -> dict[str, Any]:
    """Save the 'Where to generate' choice. Refused (409) while a session is active
    so a running machine is never orphaned from the provider that owns it."""
    from backend.providers import registry
    key = str(req.provider or "").strip()
    if key not in registry.PROVIDERS:
        raise HTTPException(status_code=400, detail=f"Unknown option '{key}'. Choose one of: {', '.join(registry.PROVIDERS)}.")
    live = pod_managers.live()
    if live:
        logger.warning("[Server] Where-to-generate change to %s refused: a pod is live (%s).", key,
                       ", ".join(f"session '{m.session_id}' status={m.state.status}" for m in live))
        raise HTTPException(
            status_code=409,
            detail="A machine is running or starting right now. Terminate it first, then change where to generate.",
        )
    registry.set_selected(key)
    await broadcast({"type": "compute_provider_changed", "data": {"selected": key}})
    return {"ok": True, "selected": key, "providers": registry.list_providers()}


class AssistantModelSetRequest(BaseModel):
    model: str
    # ENDPOINT SELECTION (user request 2026-11-01): "auto" (app picks the
    # cheapest usable endpoint per request) or "pinned" (use `provider`).
    mode: str = "auto"
    provider: str | None = None
    quantization: str | None = None
    allow_fallbacks: bool | None = None


@app.post("/api/assistant/model")
async def assistant_model_set(req: AssistantModelSetRequest) -> dict[str, Any]:
    """Set the active OpenRouter model AND endpoint for the assistant.

    `mode="auto"` lets the app price every endpoint per request and pick the
    cheapest usable one; `mode="pinned"` uses exactly `provider` (an endpoint
    slug like "baidu/fp8"), validated against the live endpoint list when it is
    available. Runtime only — no restart.
    """
    from backend.assistant import get_active_model, get_active_selection, set_active_selection
    from backend.config import openrouter_api_key as _openrouter_api_key
    from backend.model_catalog import get_catalog

    model = (req.model or "").strip()
    if not model:
        raise HTTPException(status_code=400, detail="Model id is empty.")
    mode = (req.mode or "auto").strip().lower()
    if mode not in ("auto", "pinned"):
        raise HTTPException(status_code=400, detail="mode must be 'auto' or 'pinned'.")
    provider = (req.provider or "").strip() or None
    if mode == "pinned" and not provider:
        raise HTTPException(status_code=400, detail="provider is required when mode is 'pinned'.")
    allow_fallbacks = req.allow_fallbacks if req.allow_fallbacks is not None else (mode == "auto")

    warning = None
    if mode == "pinned":
        _api_key = _openrouter_api_key()
        if _api_key:
            try:
                result = await get_catalog().fetch_endpoints(model, _api_key)
                slugs = {e.get("slug") for e in (result.get("endpoints") or [])}
                if slugs and provider not in slugs:
                    raise HTTPException(status_code=400, detail=f"Unknown endpoint '{provider}' for {model}.")
            except HTTPException:
                raise
            except Exception as exc:
                warning = f"Could not verify endpoint: {exc}"

    set_active_selection(model, mode, provider, req.quantization, allow_fallbacks)
    logger.info("[Server] Assistant selection set: model=%s mode=%s endpoint=%s", model, mode, provider or "(auto)")
    return {"ok": True, "active": get_active_model(), "selection": get_active_selection(), "warning": warning}


@app.get("/api/assistant/usage/summary")
async def assistant_usage_summary(days: int = 7, limit: int = 50) -> dict[str, Any]:
    """Aggregate the assistant usage ledger (real charges, per model/provider)."""
    from backend.assistant_usage import summarize_usage

    return {"ok": True, **summarize_usage(days=days, limit=limit)}


# ------------------------------------------------------------------ Agent runs


class AgentRunStartRequest(BaseModel):
    """Start a server-side AgentLoop run from an already-proposed plan."""
    goal: str = ""
    session_id: str = ""  # sessions.json id of the chat the run belongs to
    plan: list[dict[str, Any]] = []
    messages: list[dict[str, str]] = []
    # USER GPU CONTROL (user mandate 2026-08-31): the GPU the user selected in
    # the dashboard dropdown. The AI has NO GPU control — launch_pod uses ONLY
    # this (or the app's VRAM-aware auto-pick when empty).
    user_gpu_id: str = ""
    # PERSISTED TOGGLE (2026-09-22, user request): the user's "Use pre-built
    # ComfyUI image" choice, persisted in the frontend and sent with every
    # agent run. The AI has NO control over it.
    use_baked_image: bool = False
    # STRICT GPU MODE (user report 2026-09-24): the user's "Use ONLY my picked
    # GPU" toggle, persisted in the frontend and sent with every agent run.
    # When ON, a sold-out pick FAILS instead of silently deploying another GPU.
    # The AI has NO control over it.
    strict_gpu: bool = False
    # REFERENCE IMAGE (user request 2026-10-02): the stored filename of a
    # reference picture the user attached in the AI panel. The agent uses it for
    # img2img when a generation action does not name its own. "" = text2img.
    reference_image: str = ""
    # FACE REFERENCE (Stage 2, user request 2026-10-02): the stored filename of
    # a picture whose FACE is swapped onto the generated image (ReActor
    # post-process). "" = no face swap.
    face_reference: str = ""
    # FACE IDENTITIES (user request 2026-10-02, "images with other people"): the
    # stored filenames of the REAL PEOPLE to place in every image of this run, in
    # face-slot order. The first picture goes on the first face, the second on the
    # second face, and so on — two pictures put two specific real people together.
    # An empty list = no identities.
    face_identities: list[str] = Field(default_factory=list)
    # CONTROL REFERENCE (Stage 4, user request 2026-10-02): the stored filename
    # of a picture whose POSE the generation follows (Krea-2 pose ControlNet).
    # "" = no pose control.
    control_reference: str = ""
    # ACTIVE CHARACTER (Stage 5 gap fix, 2026-10-02): the id of the character the
    # user marked ACTIVE in the Characters view. When the run carries no explicit
    # face_reference, the character's stored face_reference becomes the run's
    # face_reference so the app sends it for every generation. "" = none.
    active_character: str = ""
    # ATTACHMENTS (user mandate 2026-11-25): the numbered pictures/clips attached
    # to this run — [{number, filename, kind}], so the AI can name a file it wants.
    attachments: list[dict[str, Any]] = Field(default_factory=list)
    # PRIOR-TURN ATTACHMENTS (user decision 2026-11-26): every picture/clip sent
    # earlier in this chat, each still carrying its chat-unique number, so the
    # agent can name an earlier file by number instead of guessing it.
    chat_attachments: list[dict[str, Any]] = Field(default_factory=list)


class AgentApprovalRequest(BaseModel):
    approval_id: str
    approved: bool


class AgentFormResultRequest(BaseModel):
    result: str = ""
    error: str = ""
    # CURRENT FORM STATE (fix 2026-09-20, seen live 16:37 experiment run): the
    # frontend sends the full form state (prompt/steps/seed/...) with every
    # form-fill ack so the agent's NEXT generate can inject the latest values
    # into the stored workflow — previously set_prompt/set_steps only filled
    # the form and every generation reused the workflow's baked-in baseline.
    form_state: dict[str, Any] | None = None


@app.post("/api/agent/start")
async def agent_start(req: AgentRunStartRequest, _is_auto_retry: bool = False) -> dict[str, Any]:
    """Start a new AgentLoop run. The plan is proposed for approval; the user
    approves once, then guarded steps get their own per-step cards."""
    from backend.agent_loop import start_agent_run
    session_ctx.bind(_session_for_request(req.session_id, "POST /api/agent/start"))
    record_session_launch(session_ctx.current(), "agent", req, is_auto_retry=_is_auto_retry)

    # PLAN-OR-ACTIONS SAFETY NET (live-confirmed BUG-#1, e2e 2026-09-02): when
    # the user types a generation request and the model emits actions (not a
    # plan), the dashboard's frontend POSTs plan=[] here. The AgentLoop's
    # assemble-from-goal path is the same one the listener uses (proven in
    # offline test T2.c) — it asks the model to assemble a plan from the
    # goal + live state. This is the safety net behind the chat() re-prompt
    # fix: if the re-prompt still slips, the run is still recoverable.
    # USER GPU CONTROL (user mandate 2026-08-31): the user's selected GPU (or
    # the app's VRAM-aware auto-pick) is passed in either case.
    # CHARACTER FACE REFERENCE (Stage 5 gap fix, 2026-10-02): when the run carries
    # no explicit face_reference, a character applied to the run (the ACTIVE one,
    # or one named in the goal) contributes its stored face_reference so the app
    # sends it for every generation. An explicit face chip always wins.
    _face_reference = str(req.face_reference or "").strip()
    if not _face_reference:
        _face_reference = _character_face_reference(req.active_character, req.goal)
        if not _face_reference:
            # PLAN-TARGET FALLBACK (fix 2026-11-26): the run may TARGET a character that
            # is not the active one and is not named in the goal (seen live: a training
            # run targeted "Elin" while the goal was just "Done") — then no face
            # reference reached the run, the ReActor swap never ran, and the images did
            # not match the reference. Use the targeted character's stored face_reference.
            _face_reference = _plan_character_face_reference(req.plan)
        if _face_reference:
            logger.info(
                "[Server] Agent run: applying character face reference '%s' (no explicit face chip set).",
                _face_reference,
            )
    session_ctx.bind(_session_for_request(req.session_id, "POST /api/agent/start"))
    result = await start_agent_run(
        _with_attachment_numbers_note(req.goal, req.attachments, req.chat_attachments), req.plan, req.messages,
        user_gpu_id=req.user_gpu_id,
        use_baked_image=req.use_baked_image,
        strict_gpu=req.strict_gpu,
        face_reference=_face_reference,
        control_reference=req.control_reference,
        face_identities=req.face_identities,
    )
    logger.info("[Server] Agent run started: %s (plan=%d step(s) — %s, goal=%.60s, user GPU: %s, pre-built image: %s, strict GPU: %s).",
                result.get("run_id"), len(req.plan),
                "assembled from goal (plan was empty)" if not req.plan else "supplied by dashboard",
                req.goal, req.user_gpu_id or "(auto)",
                "ON" if req.use_baked_image else "OFF",
                "ON" if req.strict_gpu else "OFF")
    return result


@app.get("/api/agent/runs")
async def agent_runs(session_id: str = "") -> dict[str, Any]:
    """List all in-flight agent runs (for the UI status panel), optionally one chat session's."""
    from backend.agent_loop import list_sessions
    runs = list_sessions()
    if session_id:
        runs = [r for r in runs if r.get("session_id") == session_id]
    return {"ok": True, "runs": runs}


@app.get("/api/agent/status/{run_id}")
async def agent_run_status(run_id: str) -> dict[str, Any]:
    """One agent run's current status."""
    from backend.agent_loop import get_session
    session = get_session(run_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"No agent run '{run_id}'.")
    return {"ok": True, "session_id": session.session_id, "run": session.to_dict()}


@app.post("/api/agent/{run_id}/approval")
async def agent_approval(run_id: str, req: AgentApprovalRequest) -> dict[str, Any]:
    """Resolve a pending approval card (plan approval or a guarded step)."""
    from backend.agent_loop import approve
    result = await approve(run_id, req.approval_id, bool(req.approved))
    if not result.get("ok"):
        raise HTTPException(status_code=409, detail=result.get("error") or "Approval failed.")
    return result


@app.post("/api/agent/{run_id}/form-result")
async def agent_form_result(run_id: str, req: AgentFormResultRequest) -> dict[str, Any]:
    """Receives a form-fill action outcome from the frontend bridge."""
    from backend.agent_loop import report_form_result
    result = await report_form_result(run_id, req.result, req.error, req.form_state)
    if not result.get("ok"):
        raise HTTPException(status_code=409, detail=result.get("error") or "No form action pending.")
    return result


@app.post("/api/agent/{run_id}/cancel")
async def agent_cancel(run_id: str) -> dict[str, Any]:
    """Cancel an in-flight agent run (loop stops; the pod failsafe still owns
    termination on shutdown)."""
    from backend.agent_loop import cancel_session
    result = await cancel_session(run_id)
    if not result.get("ok"):
        raise HTTPException(status_code=404, detail=result.get("error") or "Run not found.")
    return result


class ListenerAddRequest(BaseModel):
    condition: dict[str, Any] = {}
    response: str = ""


class ListenerIdRequest(BaseModel):
    listener_id: str


@app.get("/api/listeners")
async def listeners_list() -> dict[str, Any]:
    """List all reactive agent listeners (for the UI panel)."""
    from backend.agent_listeners import list_listeners
    return {"ok": True, "listeners": list_listeners()}


@app.post("/api/listeners")
async def listeners_add(req: ListenerAddRequest) -> dict[str, Any]:
    """Register a new reactive agent event listener (user-approved)."""
    from backend.agent_listeners import add_listener
    if not req.condition:
        raise HTTPException(status_code=422, detail="A listener needs a condition (event + params).")
    listener = add_listener(req.condition, req.response)
    logger.info("[Server] Agent listener added: %s (event=%s).", listener["id"], req.condition.get("event"))
    return {"ok": True, "listener": listener}


@app.delete("/api/listeners/{listener_id}")
async def listeners_delete(listener_id: str) -> dict[str, Any]:
    """Remove an agent event listener."""
    from backend.agent_listeners import remove_listener
    result = remove_listener(listener_id)
    if not result.get("ok"):
        raise HTTPException(status_code=404, detail=result.get("error") or "Listener not found.")
    return result


@app.post("/api/listeners/{listener_id}/toggle")
async def listeners_toggle(listener_id: str, req: dict[str, Any]) -> dict[str, Any]:
    """Enable/disable an agent event listener."""
    from backend.agent_listeners import set_enabled
    enabled = bool(req.get("enabled", True))
    result = set_enabled(listener_id, enabled)
    if not result.get("ok"):
        raise HTTPException(status_code=404, detail=result.get("error") or "Listener not found.")
    return result


class FrontendLogRequest(BaseModel):
    message: str = ""
    level: str = "info"


class UiEventsRequest(BaseModel):
    events: list[dict[str, Any]] = []
    source: str = "app"


@app.post("/api/log/ui-events")
async def ui_events_log(req: UiEventsRequest) -> dict[str, Any]:
    """UI INTERACTION LOG (2026-12-17): the app (and the Antigravity studio pane,
    source="pane") batch every click/shortcut/popup event here so dashboard.log
    records everything the user does. App lines are tagged [UI], pane lines [UI-Pane]."""
    tag = "[UI-Pane]" if str(req.source or "").lower() == "pane" else "[UI]"
    events = list(req.events or [])
    if len(events) > 200:
        logger.warning("%s Received %d events in one batch; only the first 200 are logged.", tag, len(events))
        events = events[:200]
    for ev in events:
        try:
            msg = str((ev or {}).get("msg", ""))[:2000]
            if msg:
                logger.info("%s %s", tag, msg)
        except Exception:
            continue
    return {"ok": True, "logged": len(events)}


@app.post("/api/log/frontend")
async def frontend_log(req: FrontendLogRequest) -> dict[str, Any]:
    """FRONTEND→BACKEND LOG BRIDGE (user mandate 2026-08-31): the in-app log
    box and dashboard.log were two separate worlds — a user's button clicks
    (Start/Terminate/Generate) and frontend errors only appeared in the in-app
    box, never in dashboard.log, so a pasted dashboard.log could not tell WHO
    triggered an action. The frontend now POSTs every log() line here (fire and
    forget) so user interactions and frontend errors land in the SAME unified
    log file as everything else, tagged [Frontend]."""
    msg = str(req.message or "")[:2000]
    lvl = str(req.level or "info").lower()
    if not msg:
        return {"ok": True}
    if lvl == "error":
        logger.error("[Frontend] %s", msg)
    elif lvl == "warn":
        logger.warning("[Frontend] %s", msg)
    else:
        logger.info("[Frontend] %s", msg)
    return {"ok": True}


class ModelsDownloadRequest(BaseModel):
    models: list[dict[str, Any]]
    session_id: str = ""


@app.post("/api/models/download")
async def models_download(req: ModelsDownloadRequest) -> dict[str, Any]:
    """Download one or more models onto the ALREADY-RUNNING pod (user mandate 2026-08-25).

    This is what makes model selection NOT a launch prerequisite: the pod can
    be launched first (or with some models), then more models are downloaded
    live through the port-8189 reporter without re-deploying the pod.

    QUEUE SYNC (fix 2026-08-31, seen live 12:00 run): the frontend's add_model
    calls this endpoint, but it used to ONLY download onto the pod — it never
    appended to runpod_manager.state.queued_models. So after the user approved
    an add_model for a running pod, the server's queue still lacked the model
    and the next generate was rejected with "workflow references model file(s)
    that are not queued". Now every model downloaded here is ALSO added to the
    server queue, so the generate-time workflow↔model validation sees it.
    """
    _bind_pod_request(req.session_id, "POST /api/models/download")
    if runpod_manager.state.status not in ("running", "starting", "creating", "ready"):
        raise HTTPException(status_code=409, detail=f"Pod is not available for downloads (status: {runpod_manager.state.status}). Start a pod first.")
    result = await runpod_manager.download_models_live([m for m in (req.models or []) if isinstance(m, dict)])
    # APPEND THE DOWNLOADED MODELS TO THE SERVER QUEUE (fix 2026-08-31).
    queued = runpod_manager.state.queued_models or []
    added = 0
    for m in (req.models or []):
        if not isinstance(m, dict):
            continue
        url = str(m.get("url") or "").strip()
        if not url:
            continue
        filename = str(m.get("filename") or "").strip()
        dupe = any(
            q.get("url") == url or (filename and str(q.get("filename") or "").strip() == filename)
            for q in queued
        )
        if not dupe:
            queued.append({
                "type": str(m.get("type") or m.get("model_type") or "checkpoints"),
                "url": url,
                "filename": filename,
                "size_mb": float(m.get("size_mb") or 0),
            })
            added += 1
    runpod_manager.state.queued_models = queued
    logger.info(
        "[Server] Live model download appended %d model(s) to the server queue — queue now %d model(s): %s",
        added, len(queued),
        ", ".join(str(q.get("filename") or q.get("url", "").rsplit("/", 1)[-1]) for q in queued) or "(empty)",
    )
    return result


class PodModelsRequest(BaseModel):
    models: list[dict[str, Any]]
    session_id: str = ""


@app.post("/api/pod/models")
async def pod_models_sync(req: PodModelsRequest) -> dict[str, Any]:
    """SYNC the server-side model queue to match the frontend's DOM rows.

    QUEUE-SYNC FIX (2026-08-31, seen live 13:06 run): the frontend's "Use"
    recipe button and add_model only touch the DOM model rows — they never
    updated runpod_manager.state.queued_models. So after the user clicked
    "Use" on a recipe while a pod was running, the server's queue still held
    the PREVIOUS recipe's models and the next generate was rejected with
    "recipe references model file(s) that are not queued". The frontend now
    POSTs its full current model-row list here after every queue mutation
    (Use / add_model / clear_models), and this endpoint REPLACES the server
    queue with it. The generate-time workflow↔model validation then sees the
    real queue.
    """
    models = []
    for m in (req.models or []):
        if not isinstance(m, dict):
            continue
        url = str(m.get("url") or "").strip()
        if not url:
            continue
        models.append({
            "type": str(m.get("type") or m.get("model_type") or "checkpoints"),
            "url": url,
            "filename": str(m.get("filename") or "").strip(),
            "size_mb": float(m.get("size_mb") or 0),
        })
    _bind_pod_request(req.session_id, "POST /api/pod/models")
    runpod_manager.state.queued_models = models
    logger.info(
        "[Server] Server model queue SYNCED from the frontend — queue now %d model(s): %s",
        len(models),
        ", ".join(str(m.get("filename") or m.get("url", "").rsplit("/", 1)[-1]) for m in models) or "(empty)",
    )
    return {"ok": True, "count": len(models)}


# ------------------------------------------------------------------ Stall popup actions
# (2026-09-01) The stall popup's buttons call these. The replace endpoint
# updates the LOCAL RECIPE DATABASE (models[filename].url) so future pod
# sessions use the new link — it has NOTHING to do with the active pod.

class ReplaceUrlRequest(BaseModel):
    filename: str
    new_url: str


class ModelSearchUrlRequest(BaseModel):
    filename: str
    type: str = "checkpoints"
    # FIX (2026-09-23, user mandate): the stall popup now sends the CURRENT
    # (stalled) URL so the search can EXCLUDE it — the old search returned the
    # same broken URL because resolver step 2 reads the recipe library, which
    # still holds the stalled link.
    current_url: str = ""


class UploadToHostRequest(BaseModel):
    filename: str
    original_url: str = ""
    provider: str = "zenodo"


@app.get("/api/hf/status")
async def hf_status() -> dict[str, Any]:
    """Check the HuggingFace token WITHOUT exposing it.

    USER MANDATE (2026-09-21): the "Upload to HuggingFace" stall-popup button
    failed with HTTP 401 for weeks because the token in .env was invalid. This
    endpoint calls HF's whoami with the configured token and reports
    {configured, valid, username, error} so the UI can show a clear green/red
    status and the exact fix steps — no more guessing. The token itself is
    NEVER returned or logged.
    """
    from backend.config import HF_TOKEN
    if not HF_TOKEN:
        return {"ok": True, "configured": False, "valid": False, "username": "", "error": "HF_TOKEN is not set in .env"}
    try:
        from backend.hf_upload import _hf_username
        username = await _hf_username()
        logger.info("[Server] HF token check: VALID (username=%s).", username)
        return {"ok": True, "configured": True, "valid": True, "username": username, "error": ""}
    except Exception as exc:
        msg = str(exc)
        logger.warning("[Server] HF token check: INVALID — %s", msg)
        return {
            "ok": True,
            "configured": True,
            "valid": False,
            "username": "",
            "error": msg,
            "fix": "Generate a NEW 'Write' token at https://huggingface.co/settings/tokens, "
                   "paste the FULL token (starts with hf_) into dist\\.env as HF_TOKEN=... "
                   "(no quotes, no spaces), then restart the app.",
        }


@app.post("/api/pod/models/replace")
async def pod_models_replace(req: ReplaceUrlRequest) -> dict[str, Any]:
    """Replace a model's URL in the LOCAL RECIPE DATABASE (stall popup).

    USER MANDATE (2026-09-01): this updates models[filename].url in the
    persistent recipe library so FUTURE pod sessions that use that model
    download from the new link. It does NOT touch the active pod — no live
    download, no pod interaction.
    """
    from backend.recipe_library import update_model_url
    result = update_model_url(req.filename, req.new_url)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error", "Could not replace the URL."))
    logger.info("[Server] Model URL replaced in the local database: '%s' -> %.120s", req.filename, req.new_url)
    return result


def _norm_url_for_compare(url: str) -> str:
    """Normalize a URL for same-link comparison: lowercase host, strip query,
    fragment and trailing slash. Two URLs that download the same file compare equal."""
    u = str(url or "").strip().lower()
    u = u.split("?", 1)[0].split("#", 1)[0]
    return u.rstrip("/")


def _same_download_urls(url: str) -> set[str]:
    """Every normalized URL spelling that delivers the SAME file as `url`.

    VARIANT-AWARE EXCLUSION (fix 2026-09-23, user mandate): the civitai.red
    twin of a stalled civitai.com URL serves the BYTE-IDENTICAL file (same
    version id) and redirects to the SAME delivery CDN — seen live 15:53-15:55:
    both stalled models (gonzalomo, krea2TurboFP8) were offered ONLY their own
    red twin as the 1 "new" URL, because the old exclusion compared host+path
    and the twin's host is different. This returns the URL itself plus its
    red twin (via civitai.red_variant_url) and — when the URL is already a
    red link — its civitai.com twin.
    """
    u = _norm_url_for_compare(url)
    urls = {u} if u else set()
    try:
        from backend.civitai import red_variant_url
        red = red_variant_url(url or "")
        if red:
            urls.add(_norm_url_for_compare(red))
    except Exception as exc:
        logger.warning("[Server] Could not compute the civitai.red twin of %.120s: %s", url, exc)
    if "civitai.red/" in u:
        urls.add(u.replace("civitai.red/", "civitai.com/", 1))
    return urls


@app.post("/api/pod/models/search-url")
async def pod_models_search_url(req: ModelSearchUrlRequest) -> dict[str, Any]:
    """Search for a working download URL for a stalled model.

    FIX (2026-09-23, user mandate): the search must find a DIFFERENT URL than
    the one that stalled. The frontend now sends `current_url`; every candidate
    equal to it (normalized) is EXCLUDED, and every remaining candidate is
    HEAD-verified with url_repair.verify_download_url before it is shown —
    a dead link is never presented as a "working" option.

    USER MANDATE (2026-09-23): civarchive.com mirrors are the FIRST source —
    the community archive lists several byte-identical mirrors for the EXACT
    file (strict full-filename match, never a similar-named model). The
    resolver (library → civarchive → HF → Civitai) runs next, and the
    OpenRouter AI web-search runs whenever NOTHING survived the same-URL
    exclusion (previously it was skipped whenever the resolver returned the
    same stalled URL — seen live 2026-09-23).

    VARIANT FIX (2026-09-23, user mandate): every known-bad URL also excludes
    its civitai.red / civitai.com twin (same version id, byte-identical file,
    same delivery CDN) — previously the red twin of the stalled URL was the
    ONLY candidate returned, which also blocked the AI web-search fallback.
    """
    from backend.recipe_autocomplete import _resolve_model_url
    from backend.url_repair import verify_download_url
    from backend.stall_history import get_stalled_urls

    exclude = _norm_url_for_compare(req.current_url) if req.current_url else ""
    # STALL HISTORY (user mandate 2026-09-23, Mods_to_make.md "Now"): every URL
    # already recorded as stalled for this model is EXCLUDED too — the search
    # must never propose a link we already know stalls. The CURRENT stalled URL
    # is recorded first so even a search reopening the popup excludes it.
    # NOTE (redesign 2026-09-26): the stall search no longer records the current
    # URL as never-again. A stall is a SPEED event (usually the node), and the
    # stall relay already recorded it as an OBSERVATION. Only a verified-dead
    # URL (404/410) or 2 consecutive stalls on 2 different trusted GPUs brand a
    # URL never-again (backend/stall_history.py).
    history_urls = get_stalled_urls(req.filename)
    # VARIANT-AWARE EXCLUSION (fix 2026-09-23, user mandate): every known-bad
    # URL excludes its civitai.red AND civitai.com spellings too — the red twin
    # serves the byte-identical file from the same delivery CDN, so suggesting
    # it after a stall is pointless (seen live 15:53-15:55: both stalled models
    # were offered ONLY their own red twin as the 1 "new" URL).
    known_bad_base = list(history_urls) + ([req.current_url] if req.current_url else [])
    exclude_history: set[str] = set()
    for _bad in known_bad_base:
        exclude_history |= _same_download_urls(_bad)
    if exclude_history:
        logger.info(
            "[Server] Stall search for '%s': %d known-bad download(s) in the stall history will be EXCLUDED "
            "(%d URL spellings including each one's civitai.red / civitai.com twin; expected: a NEW URL "
            "never tried before).", req.filename, len(set(known_bad_base)), len(exclude_history),
        )
    results: list[dict[str, Any]] = []
    skipped_same = 0
    skipped_history = 0

    def _accept(url: str, name: str, source: str) -> None:
        nonlocal skipped_same, skipped_history
        if exclude and _norm_url_for_compare(url) == exclude:
            skipped_same += 1
            logger.warning(
                "[Server] Stall search for '%s': candidate equals the CURRENT stalled URL — excluded. "
                "(expected a DIFFERENT URL; found %.140s)", req.filename, url,
            )
            return
        if _norm_url_for_compare(url) in exclude_history:
            skipped_history += 1
            logger.warning(
                "[Server] Stall search for '%s': candidate is KNOWN-BAD (in the stall history, or the "
                "civitai.red / civitai.com twin of a stalled URL) — excluded. (expected a NEW URL; found %.140s)",
                req.filename, url,
            )
            return
        if any(_norm_url_for_compare(r["url"]) == _norm_url_for_compare(url) for r in results):
            return  # dedupe
        results.append({"url": url, "name": name, "source": source})

    # Source 0 (USER MANDATE 2026-09-23): civitai.red FIRST — the red-domain
    # variant of the CURRENT stalled URL serves the byte-identical file (same
    # version id) over a genuinely different route. VERIFIED LIVE 2026-09-23:
    # red download URLs answer HTTP 307 to the delivery CDN with the key.
    try:
        from backend.civitai import red_variant_url
        red = red_variant_url(req.current_url or "")
        if red:
            _accept(red, req.filename, "civitai-red")
    except Exception as exc:
        logger.warning("[Server] Stall search civitai.red variant failed for '%s': %s", req.filename, exc)

    # Source 1: civarchive.com mirrors — the community archive almost always
    # lists several working mirrors for the EXACT same file (every URL on a
    # sha256 page is byte-identical).
    try:
        from backend.civarchive import search_mirrors
        for m in await search_mirrors(req.filename):
            _accept(m["url"], m.get("name") or req.filename, "civarchive")
    except Exception as exc:
        logger.warning("[Server] Stall search civarchive failed for '%s': %s", req.filename, exc)

    # NAME-BASED FALLBACK (user mandate 2026-09-24, Mods_to_make.md line 3):
    # the exact-filename search misses models whose archive listing uses a
    # different name (seen live: realismByStableYogi_v30INT8FP8Extended_3215326
    # -> "not in the civarchive index", yet the user found mirrors manually by
    # the model NAME). Search by the human name too and present EVERY mirror
    # with a "civarchive-name" source label — a name match may be a different
    # version of the same model family, so the user picks (nothing auto-applies).
    try:
        from backend.civarchive import search_mirrors_by_name
        for m in await search_mirrors_by_name(req.filename):
            _accept(m["url"], m.get("name") or req.filename, "civarchive-name")
    except Exception as exc:
        logger.warning("[Server] Stall search civarchive name-fallback failed for '%s': %s", req.filename, exc)

    # Source 2: the shared resolver (red variant -> library -> civitai.red
    # search -> civarchive -> HF -> civitai.com). The current URL is passed so
    # its civitai.red variant is tried inside the resolver too (deduped).
    try:
        resolved = await _resolve_model_url(req.filename, req.type or "checkpoints", req.current_url or "")
        if resolved and resolved.get("url"):
            _accept(resolved["url"], resolved.get("filename") or req.filename, "resolver")
    except Exception as exc:
        logger.warning("[Server] Stall search resolver failed for '%s': %s", req.filename, exc)

    # FIX (2026-09-23, seen live): the AI web-search used to be SKIPPED whenever
    # the resolver returned the SAME stalled URL — that counted as a "result",
    # so the fallback never ran and the search returned 0. Run it whenever
    # NOTHING survived the same-URL exclusion.
    if not results:
        logger.info(
            "[Server] Stall search for '%s': no candidate survived the same-URL exclusion — "
            "consulting the OpenRouter AI web search as the last resort.", req.filename,
        )
        try:
            from backend.assistant import autocomplete_recipe
            draft = {"models": [{"filename": req.filename, "type": req.type or "checkpoints", "url": ""}]}
            auto = await autocomplete_recipe(draft)
            for m in (auto.get("models") or []):
                if m.get("url"):
                    _accept(m["url"], m.get("filename") or req.filename, "ai")
        except Exception as exc:
            logger.warning("[Server] Stall search AI fallback failed for '%s': %s", req.filename, exc)

    # HEAD-verify every candidate so a second dead link is never shown as "working".
    verified: list[dict[str, Any]] = []
    for r in results:
        try:
            chk = await verify_download_url(r["url"], req.type or "checkpoints")
        except Exception as exc:
            chk = {"ok": True, "detail": f"verify error ({exc}) — treated as alive"}
        if chk.get("ok"):
            r["size_mb"] = chk.get("size_mb", 0)
            verified.append(r)
        else:
            logger.warning(
                "[Server] Stall search candidate for '%s' is DEAD and excluded: %.140s (%s)",
                req.filename, r["url"], chk.get("detail", ""),
            )
    if skipped_same:
        logger.info(
            "[Server] Stall search for '%s': %d candidate(s) excluded for being the SAME stalled URL.",
            req.filename, skipped_same,
        )
    if skipped_history:
        logger.info(
            "[Server] Stall search for '%s': %d candidate(s) excluded for being in the STALL HISTORY (already stalled before).",
            req.filename, skipped_history,
        )
    logger.info(
        "[Server] Stall search for '%s' returned %d verified candidate URL(s) (%d excluded as same/stall-history/dead).",
        req.filename, len(verified), skipped_same + skipped_history + len(results) - len(verified),
    )
    return {"ok": True, "results": verified, "stall_history_count": len(exclude_history)}


class UploadToHFRequest(BaseModel):
    filename: str
    original_url: str = ""


class UploadFileToHFRequest(BaseModel):
    local_path: str
    filename: str = ""


@app.post("/api/pod/models/upload-to-hf")
async def pod_models_upload_to_hf(req: UploadToHFRequest) -> dict[str, Any]:
    """Upload a stalled model to the user's HuggingFace repo.

    USER MANDATE (2026-09-01): downloads the model from its original URL to a
    TEMP file on the local computer, uploads it to HF, then deletes the temp
    file. Returns the HF resolve URL so the frontend can replace the model's
    URL in the local recipe database.
    """
    from backend.hf_upload import upload_model_to_hf
    result = await upload_model_to_hf(req.original_url, req.filename)
    if not result.get("ok"):
        raise HTTPException(status_code=502, detail=result.get("error", "HF upload failed."))
    logger.info("[Server] Model uploaded to HuggingFace: '%s' -> %s", req.filename, result["hf_url"])
    return result


@app.post("/api/pod/models/upload-file-to-hf")
async def pod_models_upload_file_to_hf(req: UploadFileToHFRequest) -> dict[str, Any]:
    """Upload an EXISTING local file to the user's HuggingFace repo."""
    from backend.hf_upload import upload_model_file
    result = await upload_model_file(req.local_path, req.filename or None)
    if not result.get("ok"):
        raise HTTPException(status_code=502, detail=result.get("error", "HF upload failed."))
    logger.info("[Server] Local file uploaded to HuggingFace: %s -> %s", req.local_path, result["hf_url"])
    return result


# --- Model hosting providers (Zenodo + Cloudflare R2 + HuggingFace) — 2026-09-23 ---

@app.get("/api/hosting/status")
async def hosting_status() -> dict[str, Any]:
    """Which hosting providers are configured. NEVER returns the keys (rule 15)."""
    from backend.model_hosting import providers_status
    return {"ok": True, "providers": providers_status()}


@app.post("/api/pod/models/upload-to-host")
async def pod_models_upload_to_host(req: UploadToHostRequest) -> dict[str, Any]:
    """Upload a stalled model to the user's OWN hosting (Zenodo / R2 / HF).

    Downloads the model from its original URL to a TEMP file on the local
    computer, uploads it to the chosen provider, deletes the temp file, and
    returns the provider's DIRECT download URL so the frontend can replace the
    model's URL in the local recipe database. This can take many minutes for
    large models — the frontend shows progress in the stall popup.
    """
    from backend.model_hosting import r2_size_warning, upload_model
    # PROGRESS RELAY (2026-09-23, user request): the re-host download + upload
    # can run for many minutes — broadcast a hosting_progress websocket event
    # so the stall popup shows a live progress bar. The callback is sync
    # (called from async code AND from boto3 worker threads) and must therefore
    # hop back to this loop via call_soon_threadsafe.
    loop = asyncio.get_running_loop()

    def _progress(data: dict) -> None:
        try:
            loop.call_soon_threadsafe(
                asyncio.ensure_future,
                broadcast({"type": "hosting_progress", "data": data}),
            )
        except RuntimeError:
            pass  # loop shutting down — nothing to relay to

    result = await upload_model(req.provider, req.original_url, req.filename, progress=_progress)
    if not result.get("ok"):
        raise HTTPException(status_code=502, detail=result.get("error", "Upload failed."))
    warning = r2_size_warning(float(result.get("size_mb") or 0)) if req.provider == "r2" else None
    if warning:
        logger.warning("[Server] R2 size warning for '%s': %s", req.filename, warning)
    return {**result, "warning": warning}


class ModelVerifyRequest(BaseModel):
    url: str


@app.post("/api/models/verify")
async def verify_model_url(req: ModelVerifyRequest) -> dict[str, Any]:
    """Check that a model download URL actually exists before it can waste a pod.

    HEAD first (cheap); some servers reject HEAD, so fall back to a GET.
    401/403 counts as 'exists but needs your API key' (typical for Civitai).
    """
    import httpx

    logger.info("[Server] Verifying model URL: %s", req.url)
    async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
        try:
            resp = await client.head(req.url)
            if resp.status_code in (405, 501, 400):
                resp = await client.get(req.url)
            status = resp.status_code
        except Exception as exc:
            logger.warning("[Server] URL verification network failure for %s: %s", req.url, exc)
            return {"ok": False, "status": 0, "note": f"Could not reach the host: {exc}"}

    if status == 200:
        logger.info("[Server] URL verified OK (HTTP 200): %s", req.url)
        return {"ok": True, "status": status, "note": "Verified: the file exists and is downloadable."}
    if status in (401, 403):
        logger.info("[Server] URL exists but requires an API key (HTTP %d): %s", status, req.url)
        return {"ok": True, "status": status, "note": "The file exists but needs your API key (normal for Civitai). Make sure the matching key is in .env."}
    logger.warning("[Server] URL verification FAILED with HTTP %d: %s", status, req.url)
    return {"ok": False, "status": status, "note": f"The URL returned HTTP {status} — the file probably does not exist at this address."}


class CivitaiResolveRequest(BaseModel):
    url: str = Field(description="Any civitai.com link form (model page or download link)")


class CivitaiSearchRequest(BaseModel):
    query: str
    types: list[str] = ["Checkpoint", "LORA"]
    sort: str = "Highest Rated"
    limit: int = 6


@app.post("/api/civitai/resolve")
async def civitai_resolve(req: CivitaiResolveRequest) -> dict[str, Any]:
    """Turn ANY pasted Civitai link into a verified download recipe.

    Everything in the response comes from Civitai's own API answers — the app
    never constructs or guesses a URL, so a resolved row can always be trusted.
    The API key stays server-side and is never logged.
    """
    from backend.civitai import resolve_url

    logger.info("[Server] Civitai resolve requested for: %.160s", req.url.strip())
    try:
        result = await resolve_url(req.url)
    except Exception as exc:
        logger.error("[Server] Civitai resolve FAILED for %.160s: %s", req.url.strip(), exc)
        raise HTTPException(status_code=502, detail=f"Civitai lookup failed: {exc}")
    if not result.get("ok"):
        # A parse/unusable-type refusal is a 200 with ok=false so the UI can
        # show the plain-English reason instead of a generic HTTP error.
        return result
    return result


@app.post("/api/civitai/search")
async def civitai_search(req: CivitaiSearchRequest) -> dict[str, Any]:
    """Search Civitai for models (used by the assistant's search_civitai action).

    Returns up to `limit` ComfyUI-loadable results with name, type, base model,
    NSFW level, real filename, and the DIRECT download URL from Civitai itself.
    """
    from backend.civitai import search_models

    if not req.query.strip():
        raise HTTPException(status_code=400, detail="Search query is empty.")
    try:
        results = await search_models(
            query=req.query.strip(),
            types=req.types,
            sort=req.sort,
            limit=req.limit,
        )
    except Exception as exc:
        logger.error("[Server] Civitai search FAILED for '%s': %s", req.query.strip(), exc)
        raise HTTPException(status_code=502, detail=f"Civitai search failed: {exc}")
    return {"ok": True, "query": req.query.strip(), "results": results}


class ModelBrowseRequest(BaseModel):
    """Request to browse/discover models from Civitai and/or HuggingFace."""
    query: str = ""
    sources: list[str] = ["civitai", "huggingface"]  # which sources to search
    types: list[str] = ["Checkpoint", "LORA"]  # Civitai types
    hf_tags: list[str] = []  # HuggingFace tags to filter by
    sort: str = "Highest Rated"  # Civitai sort
    limit: int = 10  # per source
    min_rating: float = 0.0  # minimum rating (Civitai)
    nsfw_ok: bool = True  # include NSFW results


class ReferenceImageUploadRequest(BaseModel):
    """A reference picture sent as base64 (mirrors the recipe-import pattern)."""
    filename: str = Field(description="Original file name, for display and logging")
    data_base64: str = Field(description="The image bytes, base64-encoded")


class ReferenceImageDeleteRequest(BaseModel):
    filename: str = Field(description="The stored reference-image filename to delete")


class ReferenceSheetRequest(BaseModel):
    filenames: list[str] = Field(default_factory=list, description="Stored reference photos to combine into one sheet")


@app.post("/api/reference-images/sheet")
async def reference_images_sheet(req: ReferenceSheetRequest) -> dict[str, Any]:
    """Combine several stored photos into ONE reference sheet (user request 2026-11-24).

    The user picks 2-6 photos of the same person; the app lays them out in a
    numbered grid showing the face/body from different angles and stores the
    result as a normal reference picture. Using that one sheet as the reference
    gives the generator several views at once instead of only one.
    """
    from backend.reference_images import compose_reference_sheet
    stored = compose_reference_sheet(req.filenames)
    if not stored:
        raise HTTPException(
            status_code=400,
            detail="A reference sheet needs at least two readable reference photos (up to six).",
        )
    return {"ok": True, "filename": stored, "count": len([n for n in (req.filenames or []) if str(n).strip()])}


@app.get("/api/reference-images")
async def reference_images_list() -> dict[str, Any]:
    """List the locally stored reference pictures (user request 2026-10-02)."""
    from backend.reference_images import list_reference_images
    items = list_reference_images()
    logger.info("[Server] Reference images listed: %d stored.", len(items))
    return {"images": items}


@app.post("/api/reference-images")
async def reference_images_upload(req: ReferenceImageUploadRequest) -> dict[str, Any]:
    """Save an uploaded reference picture to the local store (user request 2026-10-02)."""
    import base64 as _b64
    from backend.reference_images import save_reference_image
    try:
        raw = _b64.b64decode(req.data_base64 or "", validate=False)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Reference image data was not valid base64: {exc}")
    stored = save_reference_image(raw, req.filename)
    if not stored:
        raise HTTPException(status_code=400, detail="The reference image could not be saved (empty or unsupported file type).")
    return {"ok": True, "filename": stored}


@app.get("/api/reference-images/{filename}")
async def reference_image_file(filename: str):
    """Serve one stored reference picture so the UI can preview it."""
    from fastapi.responses import FileResponse
    from backend.reference_images import reference_image_path
    p = reference_image_path(filename)
    if not p:
        raise HTTPException(status_code=404, detail=f"Reference image '{filename}' was not found.")
    return FileResponse(str(p))


@app.delete("/api/reference-images")
async def reference_images_delete(req: ReferenceImageDeleteRequest) -> dict[str, Any]:
    """Delete a stored reference picture (user request 2026-10-02)."""
    from backend.reference_images import delete_reference_image
    ok = delete_reference_image(req.filename)
    if not ok:
        raise HTTPException(status_code=404, detail=f"Reference image '{req.filename}' was not found.")
    return {"ok": True}


class ReferenceFromOutputRequest(BaseModel):
    """One generated output file name, to copy into the reference store."""
    name: str = Field(description="The generated output image's filename (e.g. 140500_abc.png)")


@app.post("/api/reference-images/from-output")
async def reference_images_from_output(req: ReferenceFromOutputRequest) -> dict[str, Any]:
    """Copy a GENERATED image into the reference store (image-to-video, user mandate 2026-11-24).

    The Animate button on a generated image calls this, then marks the copy as the
    reference picture. For a MINIMAX H3 video that picture becomes the video's
    FIRST FRAME (image-to-video). Only image files are accepted — save_reference_image
    enforces the extension, so a video or other file is refused.
    """
    from backend.reference_images import save_reference_image
    src = _resolve_output_file(req.name)
    try:
        raw = src.read_bytes()
    except OSError as exc:
        raise HTTPException(status_code=404, detail=f"Could not read the output image '{req.name}': {exc}")
    stored = save_reference_image(raw, src.name)
    if not stored:
        raise HTTPException(status_code=400, detail="That output is not an image, so it cannot be a video's first frame.")
    logger.info("[Server] Output image '%s' copied into the reference store as '%s' (image-to-video first frame).", req.name, stored)
    return {"ok": True, "filename": stored}


@app.get("/api/attachment-recipe")
async def attachment_recipe(name: str) -> dict[str, Any]:
    """The generation recipe embedded in an ATTACHED picture.

    ATTACHMENT VIEWER (user report 2026-11-27): clicking an attached image opens
    the full viewer; its Details pane reads the recipe straight from the file,
    because a copy of an app-generated PNG carries its whole ComfyUI graph
    inside. Resolves the file in EITHER the working reference store or the saved
    references store (backend/reference_images.resolve_reference_path). Returns
    the SAME shape the gallery metadata uses ({name, summary, graph}), or
    {found: false} when the file has no embedded recipe (an uploaded photo, a
    composed sheet, a video). Runs off the event loop — reading a PNG is IO.
    """
    import asyncio as _asyncio
    from backend.reference_images import resolve_reference_path
    from backend.image_metadata import recipe_for_path, extract_generation_info

    safe = Path(str(name or "")).name
    if not safe or safe != str(name or ""):
        raise HTTPException(status_code=400, detail="A bare file name is required.")
    p = resolve_reference_path(safe)
    if not p:
        raise HTTPException(status_code=404, detail=f"Attached image '{safe}' was not found in the local store.")
    summary = await _asyncio.to_thread(recipe_for_path, p)
    graph: Any = None
    if summary and p.suffix.lower() == ".png":
        try:
            info = await _asyncio.to_thread(extract_generation_info, p)
            graph = (info or {}).get("graph")
        except Exception as exc:
            logger.info("[Server] Could not read the raw graph for attached image '%s': %s", safe, exc)
    if not summary:
        logger.info("[Server] Attached image '%s' has no embedded generation recipe (uploaded photo, sheet, or video).", safe)
        return {"found": False, "name": safe}
    logger.info("[Server] Attachment recipe read for '%s' (%d model row(s) in the summary).", safe, len(summary.get("models") or []))
    return {"found": True, "name": safe, "summary": summary, "graph": graph}


# ------------------------------------------------------------------ Saved references (2026-11-25)

class SavedReferenceSource(BaseModel):
    """One picture/clip to store in a saved reference."""
    kind: str = Field(default="upload", description="upload | reference | output")
    filename: str = Field(default="", description="Original filename (upload) or a stored reference-image filename")
    data_base64: str = Field(default="", description="Uploaded file bytes, base64-encoded")
    name: str = Field(default="", description="A generated output filename to copy")


class SavedReferenceCreateRequest(BaseModel):
    """Save one or MORE pictures/clips as a NAMED, categorized reference."""
    title: str = Field(default="", description="The name the user gives this reference")
    description: str = Field(default="", description="Which part of the picture is the reference")
    category: str = Field(default="", description="One of the reference categories")
    sources: list[SavedReferenceSource] = Field(default_factory=list)


class SavedReferenceDeleteRequest(BaseModel):
    id: str = Field(description="The saved reference id to delete")


@app.get("/api/saved-references")
async def saved_references_list() -> dict[str, Any]:
    """Every saved reference (newest first) plus the canonical category list."""
    from backend.saved_references import list_saved_references
    result = list_saved_references()
    logger.info(
        "[Server] Saved references listed: %d saved across %d used categor(ies).",
        len(result.get("references") or []), len(result.get("used_categories") or []),
    )
    return result


@app.get("/api/saved-references/{filename}")
async def saved_reference_file(filename: str):
    """Serve one saved-reference file so the UI can preview it."""
    from fastapi.responses import FileResponse
    from backend.saved_references import saved_reference_path
    p = saved_reference_path(filename)
    if not p:
        raise HTTPException(status_code=404, detail=f"Saved reference file '{filename}' was not found.")
    return FileResponse(str(p))


@app.post("/api/saved-references")
async def saved_references_create(req: SavedReferenceCreateRequest) -> dict[str, Any]:
    """Save a reference (one or more pictures/clips) from uploads, reference images, or outputs."""
    import base64 as _b64
    from backend.reference_images import reference_image_path
    from backend.saved_references import save_saved_reference
    files: list[tuple[bytes, str]] = []
    for src in (req.sources or []):
        kind = str(src.kind or "upload").strip().lower()
        raw = b""
        name = str(src.filename or "")
        try:
            if kind == "reference":
                p = reference_image_path(src.filename)
                if not p:
                    raise HTTPException(status_code=404, detail=f"Reference image '{src.filename}' was not found.")
                raw = p.read_bytes()
                name = p.name
            elif kind == "output":
                p = _resolve_output_file(src.name)
                raw = p.read_bytes()
                name = p.name
            else:
                raw = _b64.b64decode(src.data_base64 or "", validate=False)
                if not name:
                    name = "reference.png"
        except HTTPException:
            raise
        except OSError as exc:
            raise HTTPException(status_code=404, detail=f"Could not read a source file: {exc}")
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"A source was not valid: {exc}")
        if raw:
            files.append((raw, name))
    result = save_saved_reference(files, req.title, req.description, req.category)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=f"The reference could not be saved: {result.get('reason') or 'unknown'}")
    return result


@app.delete("/api/saved-references")
async def saved_references_delete(req: SavedReferenceDeleteRequest) -> dict[str, Any]:
    """Delete one saved reference by id."""
    from backend.saved_references import delete_saved_reference
    if not delete_saved_reference(req.id):
        raise HTTPException(status_code=404, detail=f"Saved reference '{req.id}' was not found.")
    return {"ok": True}


# ------------------------------------------------------------------ LoRA training (Stage 3)

class TrainingStartRequest(BaseModel):
    """A training request. Sent by the user's "Start training" button OR by the
    agent's train_lora action — the LoRA-creation conversation IS the consent
    (user decision 2026-11-26), so there is no separate approval card."""
    name: str = Field(description="Short name for the LoRA (also the trigger word when no trigger is given)")
    photo_filenames: list[str] = Field(default=[], description="Stored reference-image filenames of the training photos (3+)")
    trigger_word: str = Field(default="", description="The trigger word captions use (defaults to the name)")
    caption: str = Field(default="", description="Shared fallback caption when no per-image caption is given")
    captions: list[str] = Field(default=[], description="Per-image captions aligned with photo_filenames (what each image shows that VARIES)")
    steps: int = Field(default=2000, description="Training steps (500-4000 is a good range)")
    lora_type: str = Field(default="", description="What the LoRA is: character | body_type | style | concept | part | other")
    target_kind: str = Field(default="", description="character | body_type | (empty) — the record the LoRA attaches to on finish")
    target_id: str = Field(default="", description="The target record's id")
    base_model: str = Field(default="", description="The Krea-2 base checkpoint the LoRA is trained for")
    note: str = Field(default="", description="A plain-English note about how to use the trained LoRA")
    started_by: str = Field(default="user", description="'user' (the button) or 'agent' (the AI conversation)")
    gpu_id: str = Field(default="", description="The GPU for the training pod (the user's pick)")
    gpu_label: str = Field(default="")
    cost_per_hr: float = Field(default=0.0)


@app.post("/api/training/start")
async def training_start(req: TrainingStartRequest) -> dict[str, Any]:
    """Start a LoRA training run on a dedicated pod (user button OR the agent)."""
    from backend.lora_training import start_training
    logger.info("[Server] Training start requested by %s: name='%s' photos=%d steps=%d (GPU auto-picked).", req.started_by or "user", req.name, len(req.photo_filenames), req.steps)
    return await start_training(
        name=req.name,
        photo_filenames=req.photo_filenames,
        trigger_word=req.trigger_word,
        caption=req.caption,
        steps=req.steps,
        captions=req.captions,
        lora_type=req.lora_type,
        target_kind=req.target_kind,
        target_id=req.target_id,
        base_model=req.base_model,
        note=req.note,
        started_by=req.started_by,
        gpu_id=req.gpu_id,
        gpu_label=req.gpu_label,
        cost_per_hr=req.cost_per_hr,
    )


@app.get("/api/training/status")
async def training_status() -> dict[str, Any]:
    """The LATEST training run's status (the Train a Person window polls this)."""
    from backend.lora_training import get_status
    return get_status()


@app.get("/api/training/runs")
async def training_runs() -> dict[str, Any]:
    """EVERY training run — active first, newest first (the Characters-page panel).

    MULTI-POD (2026-11-26): any number of training pods can run alongside the
    single generation pod, so the UI lists them all here.
    """
    from backend.lora_training import get_runs
    return {"runs": get_runs()}


@app.post("/api/training/cancel")
async def training_cancel(run_id: str = "") -> dict[str, Any]:
    """Cancel ONE training run's pod (or EVERY active run when no run id is given).

    Only the USER can cancel a training — the AI can never cancel one."""
    from backend.lora_training import cancel_training
    logger.info("[Server] Training cancel requested (run_id=%s).", run_id or "(all active)")
    return await cancel_training(run_id)


@app.post("/api/training/forget-finished")
async def training_forget_finished() -> dict[str, Any]:
    """Drop every FINISHED run from the list (the Characters-page 'Clear finished')."""
    from backend.lora_training import forget_finished_runs
    return {"ok": True, "cleared": forget_finished_runs()}


class GalleryPhotoRequest(BaseModel):
    """Browse Gallery: a generated gallery image to copy into the training photos."""
    name: str = Field(description="A gallery output filename (e.g. 140500_abc.png)")


@app.post("/api/training/gallery-photo")
async def training_gallery_photo(req: GalleryPhotoRequest) -> dict[str, Any]:
    """Browse Gallery: copy a generated gallery image into the reference store so
    it can be used as a training photo. Returns the new stored filename."""
    from backend.reference_images import save_reference_image
    path = await asyncio.to_thread(_resolve_output_file, req.name)
    data = await asyncio.to_thread(path.read_bytes)
    stored = await asyncio.to_thread(save_reference_image, data, path.name)
    logger.info("[Server] Browse Gallery: copied gallery image '%s' into the training photos as '%s'.", path.name, stored)
    return {"ok": True, "filename": stored}


@app.get("/api/models/library")
async def models_library(type: str = "", q: str = "", limit: int = 300) -> dict[str, Any]:
    """List the recipe library's models for the UI (e.g. the physique-LoRA picker).

    READ-ONLY. Returns each model's filename, type, base family, and a short
    purpose line. Optional `type` filter (e.g. "loras") and `q` substring filter
    on the filename + knowledge. Never exposes secrets.
    """
    from backend.recipe_library import catalog_for_assistant
    bb = (catalog_for_assistant().get("building_blocks") or {})
    want = (type or "").strip().lower()
    query = (q or "").strip().lower()
    out: list[dict[str, Any]] = []
    for kind, key in (("checkpoint", "checkpoints"), ("diffusion model", "diffusion_models"),
                      ("text encoder", "text_encoders"), ("lora", "loras"), ("vae", "vaes")):
        if want and want not in (kind, key, key.rstrip("s")):
            continue
        for m in bb.get(key) or []:
            if not isinstance(m, dict):
                continue
            fn = str(m.get("filename") or "")
            if not fn:
                continue
            purpose = str(m.get("purpose") or m.get("civitai_summary") or "")
            base = str(m.get("base_model") or "")
            if query and query not in (fn + " " + purpose + " " + base).lower():
                continue
            out.append({
                "filename": fn,
                "type": kind,
                "base_family": base,
                "purpose": purpose[:200],
                "strength": m.get("strength"),
            })
    out.sort(key=lambda x: x["filename"].lower())
    logger.info("[Server] Model library requested (type=%r, q=%r) -> %d of %d model(s).", type, q, min(len(out), max(1, int(limit))), len(out))
    return {"ok": True, "models": out[: max(1, int(limit))], "total": len(out)}


@app.get("/api/default-models")
async def get_default_models() -> dict[str, Any]:
    """The standing Default Model Stack the AI uses for a normal image.

    USER DECISION (2026-11-30): the AI emits ONE use_default_models step and
    names only what differs, instead of re-deriving the constant set per image.
    """
    from backend.default_models import public
    data = public()
    logger.info("[Server] Default model stack requested: %d model(s).", len(data.get("models") or []))
    return {"ok": True, **data}


@app.post("/api/default-models")
async def set_default_models(req: dict[str, Any]) -> dict[str, Any]:
    """Save the standing Default Model Stack (set by the AI; never by the user).

    Accepts the agent's complete standing set as it emits it — each entry may
    carry `type` or `model_type` and LoRAs carry `strength`. Mirrors the GET
    endpoint's response shape so the UI can re-render the stack.
    """
    # USER DECISION (2026-12-22): this no longer saves. It creates a PENDING proposal; the set is saved only when the
    # user presses Approve on the default-set approval card (default_models_api approve route).
    from backend.default_models import public
    from backend.default_models_api import create_proposal, announce
    models = (req or {}).get("models")
    if not isinstance(models, list) or not models:
        raise HTTPException(status_code=422, detail="The default model stack cannot be empty.")
    try:
        prop = create_proposal("image", models, reason=str((req or {}).get("reason") or ""))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    await announce(prop)
    data = public()
    logger.info("[Server] Default model stack NOT saved directly: proposal %s sent to the user for approval (%d model(s)).",
                prop["id"], len(prop["proposed"]))
    return {"ok": True, "pending": True, "proposal": prop, **data}


class DefaultModelsResolveRequest(BaseModel):
    add_models: list[dict[str, Any]] = []
    remove_models: list[str] = []
    strengths: dict[str, Any] = {}


@app.post("/api/default-models/resolve")
async def resolve_default_models_endpoint(req: DefaultModelsResolveRequest) -> dict[str, Any]:
    """Resolve the standing Default Model Stack with optional overrides."""
    from backend.default_models import resolve
    try:
        resolved, notes = resolve(
            add_models=req.add_models,
            remove_models=req.remove_models,
            strengths=req.strengths,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {"ok": True, "models": resolved, "notes": notes}


class PlanModelsRequest(BaseModel):
    plan: list[Any] = []
    session_id: str = ""


@app.post("/api/plan/resolve-models")
async def resolve_plan_models_endpoint(req: PlanModelsRequest) -> dict[str, Any]:
    """Display only: the models each generation step of a proposed plan will use, for the plan card."""
    from backend.agent_loop import resolve_plan_models
    # the queued models it replays belong to the plan's chat session
    sid = _session_for_request(req.session_id, "POST /api/plan/resolve-models")
    if not sid:
        raise HTTPException(status_code=400, detail="No chat session exists to list this plan's models for.")
    session_ctx.bind(sid)
    return {"ok": True, "steps": resolve_plan_models(req.plan)}


@app.post("/api/models/browse")
async def browse_models(req: ModelBrowseRequest) -> dict[str, Any]:
    """AI-driven model discovery: search Civitai and HuggingFace for best models/LoRAs.

    The assistant can call this to find actively available models matching
    quality criteria (photorealism, NSFW, specific base models, etc.).
    Returns combined, deduplicated results ranked by quality signals.
    """
    from backend.civitai import search_models
    import httpx

    logger.info("[Server] Model browse requested: query='%s', sources=%s, types=%s, limit=%d",
                req.query, req.sources, req.types, req.limit)

    all_results = []

    # Search Civitai
    if "civitai" in req.sources:
        try:
            civitai_results = await search_models(
                query=req.query.strip() if req.query else "",
                types=req.types,
                sort=req.sort,
                limit=req.limit,
            )
            # Filter by rating if specified
            if req.min_rating > 0:
                civitai_results = [r for r in civitai_results if (r.get("rating") or 0) >= req.min_rating]
            # Add source tag
            for r in civitai_results:
                r["source"] = "civitai"
            all_results.extend(civitai_results)
            logger.info("[Server] Civitai returned %d results for browse.", len(civitai_results))
        except Exception as exc:
            logger.warning("[Server] Civitai browse search failed: %s", exc)

    # Search HuggingFace
    if "huggingface" in req.sources:
        try:
            hf_results = await search_huggingface_models(
                query=req.query.strip() if req.query else "",
                tags=req.hf_tags,
                limit=req.limit,
            )
            for r in hf_results:
                r["source"] = "huggingface"
            all_results.extend(hf_results)
            logger.info("[Server] HuggingFace returned %d results for browse.", len(hf_results))
        except Exception as exc:
            logger.warning("[Server] HuggingFace browse search failed: %s", exc)

    # Deduplicate by model name + version (rough)
    seen = set()
    deduped = []
    for r in all_results:
        key = f"{r.get('name','')}|{r.get('version_name','')}|{r.get('source','')}"
        if key not in seen:
            seen.add(key)
            deduped.append(r)

    # Sort by quality signals: rating, downloads, recency. Recency is a
    # bonus so the "most popular AND recent" models surface first (user
    # request 2026-08-25) — a model that is both popular and recently
    # updated is the best pick.
    import time as _time

    def quality_score(r):
        score = 0
        if r.get("source") == "civitai":
            # Civitai is the PRIORITY source (user mandate 2026-08-25): give it
            # a large fixed bonus so Civitai results always rank above
            # HuggingFace, then add quality signals within Civitai.
            score += 1000
            score += (r.get("rating") or 0) * 10
            score += min((r.get("download_count") or 0) / 1000, 50)
            # Recency bonus: models updated within the last 90 days get a boost.
            updated = r.get("updated_at")
            if updated:
                try:
                    age_days = (_time.time() - _time.mktime(_time.strptime(str(updated)[:10], "%Y-%m-%d"))) / 86400
                    if age_days < 90:
                        score += 20
                    elif age_days < 365:
                        score += 10
                except (ValueError, TypeError):
                    pass
        elif r.get("source") == "huggingface":
            # HuggingFace is a fallback only — it never outranks Civitai.
            score += min((r.get("downloads") or 0) / 1000, 50)
            score += min((r.get("likes") or 0) / 100, 20)
            # Recency bonus from lastModified (unix ms)
            lm = r.get("last_modified")
            if lm:
                try:
                    age_days = (_time.time() - float(lm) / 1000) / 86400
                    if age_days < 90:
                        score += 20
                    elif age_days < 365:
                        score += 10
                except (ValueError, TypeError):
                    pass
        return score

    deduped.sort(key=quality_score, reverse=True)

    logger.info("[Server] Model browse returning %d combined results.", len(deduped))
    return {"ok": True, "query": req.query, "results": deduped[:req.limit * 2]}


async def search_huggingface_models(query: str, tags: list[str], limit: int) -> list[dict[str, Any]]:
    """Search HuggingFace Hub for models compatible with ComfyUI.

    VERIFIED LIVE (2026-08-25): the search endpoint does NOT include the
    `siblings` (file list) or `tags` by default. `full=true` returns the
    COMPLETE model object (modelId, tags, siblings, downloads, likes) in one
    call — this is what we use so we can find the actual .safetensors/.ckpt
    file to download and filter by SDXL/SD1.5/LoRA tags.

    Long multi-keyword queries (e.g. "photorealistic NSFW SDXL Pony Realism
    Illustrious NoobAI Juggernaut RealVis AlbedoBase") return 0 results on HF
    because the search is exact-ish. We split the query into individual terms
    and run one search per term, merging the results.
    """
    import httpx

    # Split a long query into individual search terms. HF's search does not
    # handle long multi-keyword strings well (returns 0), so we search each
    # meaningful term separately and merge.
    terms = [t for t in re.split(r"[\s,]+", query.strip()) if len(t) >= 3] if query.strip() else []
    if not terms:
        terms = [""]  # empty search returns popular models

    seen_ids: set[str] = set()
    results: list[dict[str, Any]] = []

    for term in terms[:4]:  # cap at 4 searches to keep it fast
        params = {
            "search": term,
            "limit": limit,
            "sort": "downloads",
            "direction": -1,
            "full": "true",
        }
        if tags:
            params["tags"] = ",".join(tags)

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.get("https://huggingface.co/api/models", params=params)
                if resp.status_code != 200:
                    logger.warning("[Server] HF search '%s' returned HTTP %d", term, resp.status_code)
                    continue
                data = resp.json()
        except Exception as exc:
            logger.warning("[Server] HF search '%s' network error: %s", term, exc)
            continue

        for model in data:
            model_id = model.get("modelId", "")
            if not model_id or model_id in seen_ids:
                continue
            # Filter for SDXL/SD1.5 compatible models
            model_tags = model.get("tags", [])
            is_sdxl = any(t in model_tags for t in ["stable-diffusion-xl", "sdxl"])
            is_sd15 = any(t in model_tags for t in ["stable-diffusion", "sd15", "sd-1.5"])
            is_lora = any(t in model_tags for t in ["lora", "loras"])

            if not (is_sdxl or is_sd15 or is_lora):
                continue

            # Determine ComfyUI folder
            if is_lora:
                folder = "loras"
                model_type = "LORA"
            elif is_sdxl:
                folder = "checkpoints"
                model_type = "Checkpoint"
            else:
                folder = "checkpoints"
                model_type = "Checkpoint"

            # Get the main model file
            siblings = model.get("siblings", [])
            main_file = None
            for s in siblings:
                name = s.get("rfilename", "")
                if name.endswith(".safetensors") or name.endswith(".ckpt") or name.endswith(".bin"):
                    main_file = name
                    break

            if not main_file:
                continue

            seen_ids.add(model_id)
            download_url = f"https://huggingface.co/{model_id}/resolve/main/{main_file}"

            results.append({
                "ok": True,
                "source": "huggingface",
                "model_id": model_id,
                "name": model_id.split("/")[-1],
                "version_name": "",
                "civitai_type": model_type,
                "comfy_folder": folder,
                "base_model": "SDXL" if is_sdxl else "SD1.5",
                "nsfw_level": None,
                "nsfw_label": "Unknown",
                "filename": main_file,
                "size_mb": None,
                "download_url": download_url,
                "trained_words": [],
                "downloads": model.get("downloads", 0),
                "likes": model.get("likes", 0),
                "tags": model_tags,
                # Recency signal (unix ms) for the browse ranking.
                "last_modified": model.get("lastModified"),
            })

    return results


class KnowledgeEditRequest(BaseModel):
    find: str
    replace: str


class GuidelinesEditRequest(KnowledgeEditRequest):
    """One user-approved guidelines-file edit.

    `episodes` optionally names the output files (basenames) this edit
    distills. On success those episodes are marked CONSUMED in the tracking
    store so they stop being fed to the AI — that is what closes the learning
    loop without ever showing it raw history.
    """
    episodes: list[str] = []


@app.post("/api/assistant/knowledge/apply")
async def assistant_knowledge_apply(req: KnowledgeEditRequest) -> dict[str, Any]:
    """Apply ONE user-approved find/replace edit to the assistant knowledge file."""
    from backend.assistant import apply_knowledge_edit

    logger.info("[Server] User-approved knowledge edit: replace %.60s with %.60s", req.find, req.replace)
    return apply_knowledge_edit(req.find, req.replace)


@app.post("/api/assistant/guidelines/apply")
async def assistant_guidelines_apply(req: GuidelinesEditRequest) -> dict[str, Any]:
    """Apply ONE user-approved find/replace edit to the AI's guidelines memory.

    The guidelines file (assistant_guidelines.md, next to the exe) holds the
    GENERALIZED preference guidelines the AI must follow on every turn, headed
    by binding META-GUIDELINES. Guidelines only ever change when the user
    approves the proposed diff here. When the approved action listed episodes,
    they are marked distilled so the AI never sees them again.
    """
    from backend.assistant import apply_guidelines_edit
    from backend.model_tracking import mark_episodes_distilled

    logger.info("[Server] User-approved guidelines edit: replace %.60s with %.60s (%d episode(s) named)",
                req.find, req.replace, len(req.episodes))
    result = apply_guidelines_edit(req.find, req.replace)
    if result.get("ok") and req.episodes:
        marked = mark_episodes_distilled(req.episodes)
        result["episodes_marked"] = marked
    return result


# ---------------- VISUAL TASTE ANALYSIS (user-approved plan 2026-09-25) ----------------
# The AI's visual memory lives in visual_taste.json (next to the exe). Writes
# happen ONLY through the user-approved update_visual_taste action card; the
# calibration log is read ONLY through the user-approved request_visual_log
# action. Nothing is ever written or fed automatically.

class VisualTasteUpdateRequest(BaseModel):
    """One user-approved visual-taste profile update (+ optional calibration round)."""
    updates: dict[str, str] = {}
    notes: str | None = None
    reason: str = ""
    round: dict[str, Any] | None = None


@app.post("/api/assistant/visual-taste/apply")
async def assistant_visual_taste_apply(req: VisualTasteUpdateRequest) -> dict[str, Any]:
    """Apply ONE user-approved visual-taste profile update and optionally
    record one calibration round (prediction vs the user's verdict)."""
    from backend.visual_taste import apply_profile_updates, record_calibration_round

    logger.info("[Server] User-approved visual-taste update: %d criterion line(s), round=%s (%.60s)",
                len(req.updates), bool(req.round), req.reason)
    result = apply_profile_updates(req.updates, req.notes)
    if result.get("ok") and req.round:
        try:
            round_result = record_calibration_round(
                image_name=str(req.round.get("image") or ""),
                predictions=dict(req.round.get("predictions") or {}),
                verdict=str(req.round.get("verdict") or ""),
                agreements=dict(req.round.get("agreements") or {}),
                self_score_notes=str(req.round.get("self_score_notes") or ""),
            )
            result["round_recorded"] = round_result.get("ok", False)
            result["rounds_total"] = round_result.get("rounds", 0)
        except Exception as exc:
            logger.error("[Server] Could not record the calibration round (%s) — the profile update still applied.", exc)
            result["round_recorded"] = False
    return result


@app.get("/api/assistant/visual-taste/log")
async def assistant_visual_taste_log(criterion: str = "", limit: int = 20) -> dict[str, Any]:
    """Return the calibration log (rendered plain-English) for the
    user-approved request_visual_log attach. Read-only; nothing is fed to the
    AI automatically — the frontend attaches it to the NEXT message only."""
    from backend.visual_taste import render_calibration_log

    text = render_calibration_log(criterion=criterion or None, limit=limit)
    return {"ok": True, "log": text}


# ---------------- UNIFIED MEMORY EDIT (user mandate 2026-09-25) ----------------
# ONE action type — `edit` — replaces the six legacy edit actions. The AI may
# only edit text it was SHOWN: `target` names a visible block and `find` must be
# copied VERBATIM from it. See backend/memory_edit.py for the target registry.

class MemoryEditRequest(BaseModel):
    """One user-approved unified `edit` action.

    Session 223 (2026-09-30): a model-knowledge edit may instead carry the
    STRUCTURED APPEND form — `field` (default comparisons) + `append` text —
    which needs no find/replace anchoring at all.
    """
    target: str = ""
    find: str = ""
    replace: str = ""
    reason: str = ""
    episodes: list[str] = []
    round: dict[str, Any] | None = None
    field: str = ""
    append: str = ""
    # open_questions target (user decision 2026-10-01): a structured add/remove
    # of one open question — no find/replace anchoring.
    op: str = ""
    section: str = ""
    kind: str = ""
    text: str = ""
    # open_questions op "replace" (2026-11-28): `text` is the question being
    # replaced and `new_text` is its replacement.
    new_text: str = ""


@app.post("/api/assistant/edit/apply")
async def assistant_edit_apply(req: MemoryEditRequest) -> dict[str, Any]:
    """Apply ONE user-approved unified `edit` action to the right store."""
    from backend.memory_edit import apply_edit

    logger.info("[Server] User-approved memory edit: target=%s find=%.60s replace=%.60s append=%.60s op=%s section=%.40s",
                req.target, req.find, req.replace, req.append, req.op, req.section)
    return apply_edit(req.target, req.find, req.replace, req.reason, req.episodes, req.round,
                      field=req.field, append=req.append, op=req.op, section=req.section,
                      kind=req.kind, text=req.text, new_text=req.new_text)


# ---------------- END VISUAL TASTE ANALYSIS ----------------


class ClearContextRequest(BaseModel):
    session_id: str = ""
    # "pod_ended": the shared pod was parked or ended (not a Clear Chat).
    reason: str = ""


@app.post("/api/assistant/clear-context")
async def assistant_clear_context(req: ClearContextRequest | None = None) -> dict[str, Any]:
    """CLEAR-CHAT CONTEXT RESET (fix 2026-09-22, user mandate).

    Clear Chat must start a TRULY fresh conversation — NOTHING from the
    previous chat may leak into the next request. This clears:
      - the assistant's log ring buffer (the next snapshot has ZERO prior-turn
        log lines — previously a "[Dashboard] Feedback episode ... sent to the
        assistant" line told the AI an episode was attached even after Clear
        Chat, seen live 2026-09-21 22:48);
      - the server-side agent launch state (form state, workflow id, recipe
        selection) so a stale queue/workflow never leaks into the next run;
      - the last-generation error.
    Called by the frontend's Clear Chat button and on pod termination. One session only:
    the one named, else the saved active one.
    """
    from backend.assistant import clear_recent_logs, set_last_generation_error, clear_thinking_history
    from backend import agent_loop

    req = req or ClearContextRequest()
    # Only ever one session: the given id (a pod that ended names its own), else the active one.
    targets = [_session_for_request(req.session_id, "POST /api/assistant/clear-context")]
    for sid in targets:
        with session_ctx.use(sid):
            clear_recent_logs()
            clear_thinking_history()
            agent_loop.reset_agent_context()
            set_last_generation_error("")
    logger.info("[Server] Assistant context cleared (log buffer + agent state + last generation error) for session(s) %s (reason: %s).",
                ", ".join(targets) or "(none)", req.reason or "clear chat")
    return {"ok": True, "sessions": targets}


@app.websocket("/api/ws/progress")
async def ws_progress(ws: WebSocket) -> None:
    await ws.accept()
    _progress_sockets.add(ws)
    logger.info("[Server] Dashboard connected for live progress (%d connection(s) total).", len(_progress_sockets))
    try:
        while True:
            await ws.receive_text()  # keepalive pings from the dashboard; we never act on them
    except WebSocketDisconnect:
        pass
    finally:
        _progress_sockets.discard(ws)
        logger.info("[Server] Dashboard disconnected from progress stream (%d remain).", len(_progress_sockets))


# ------------------------------------------------------------------ Outputs gallery

_OUTPUT_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4", ".webm"}
_VIDEO_SIDECAR_EXTS = {".mp4", ".webm"}


def _video_sidecar_path(video: Path) -> Path:
    """The title sidecar of a video: '<video filename>.json' beside it."""
    return video.with_name(video.name + ".json")


def _write_video_title_sidecar(video: Path, title: str) -> None:
    import json as _json
    _video_sidecar_path(video).write_text(_json.dumps({"post_title": title}, ensure_ascii=False), encoding="utf-8")


def _read_video_title_sidecar(video: Path) -> str:
    """The saved post title of a video, or '' when missing or unreadable."""
    import json as _json
    try:
        side = _video_sidecar_path(video)
        if not side.is_file():
            return ""
        data = _json.loads(side.read_text(encoding="utf-8"))
        return str(data.get("post_title") or "").strip() if isinstance(data, dict) else ""
    except Exception:
        return ""


# OUTPUT INDEX (user request 2026-12-13): bare file name -> full path, rebuilt by
# every gallery scan and kept current on save/delete, so open-folder / delete /
# download / attach resolve a name without walking the whole outputs tree.
_OUTPUT_INDEX: dict[str, Path] = {}


def _output_entry(f: Path) -> dict[str, Any]:
    """Build one gallery entry (name / date / url / thumb / size / mtime + embedded data)."""
    day = f.parent.name
    st = f.stat()
    entry: dict[str, Any] = {
        "name": f.name,
        "date": day,
        "url": f"/outputs/{day}/{f.name}",
        # THUMBNAIL URL (fix 2026-11-25): a small cached JPEG preview so
        # gallery/panel tiles never load the full-resolution file.
        "thumb": f"/api/outputs/thumb?date={quote(day)}&name={quote(f.name)}",
        "size_kb": round(st.st_size / 1024, 1),
        # mtime powers gallery cache-busting so a re-used URL can never show
        # stale picture bytes after an overwrite.
        "mtime": int(st.st_mtime),
    }
    # EMBEDDED DATA FROM THE IN-MEMORY CACHE (user request 2026-12-13): a PNG is
    # read from disk only when it is new or changed; otherwise its feedback /
    # title / training marker come from memory.
    if f.suffix.lower() == ".png":
        try:
            from backend.image_metadata import cached_gallery_info
            meta = cached_gallery_info(f) or {}
            if meta.get("feedback"):
                entry["feedback"] = meta["feedback"]
            if meta.get("post_title"):
                entry["post_title"] = meta["post_title"]
            # LORA TRAINING GALLERY TAB (user decision 2026-11-26): images made by
            # the generate_training_set action carry a marker so the gallery can
            # show them under its own tab.
            if meta.get("training_set"):
                entry["training"] = True
                entry["training_group"] = meta["training_set"]
        except Exception:
            pass
    elif f.suffix.lower() in _VIDEO_SIDECAR_EXTS:
        _vt = _read_video_title_sidecar(f)
        if _vt:
            entry["post_title"] = _vt
    return entry


import re as _seg_re_mod
_SEG_PIECE_RE = _seg_re_mod.compile(r"(?:^|[_-])seg\d+(?:[_-]|$)", _seg_re_mod.IGNORECASE)
import threading as _scan_threading
_SCAN_LOCK = _scan_threading.Lock()


def _scan_outputs() -> list[dict[str, Any]]:
    """Full-library scan (synchronous; runs in a worker thread, never the loop).

    A lock makes a second caller (e.g. the gallery opening during the startup
    warm-up) wait and then hit the warm cache instead of repeating the work."""
    with _SCAN_LOCK:
        results: list[dict[str, Any]] = []
        index: dict[str, Path] = {}
        seen: set[str] = set()
        for day_dir in sorted(OUTPUT_DIR.iterdir(), reverse=True):
            if not day_dir.is_dir():
                continue
            _day_files = sorted(day_dir.iterdir(), reverse=True)
            # LONG-FORM SEGMENT PIECES (user decision 2026-12-23): a piece like
            # "233632_ComfyRunPod_seg01_00001.mp4" is hidden once a joined video
            # (a non-piece video with the same or a later time stamp) exists in the
            # same day folder; with no such video the pieces stay visible.
            _final_stamps = [x.name[:6] for x in _day_files
                             if x.suffix.lower() in (".mp4", ".webm") and not _SEG_PIECE_RE.search(x.name)
                             and not x.name.endswith("_ungraded.mp4") and x.name[:6].isdigit()]
            _last_final = max(_final_stamps) if _final_stamps else ""
            for f in _day_files:
                if f.suffix.lower() in _OUTPUT_EXTENSIONS:
                    if (f.suffix.lower() in (".mp4", ".webm") and _SEG_PIECE_RE.search(f.name)
                            and _last_final and f.name[:6].isdigit() and f.name[:6] <= _last_final):
                        continue
                    # The original of a colour-graded video is kept beside it but the gallery shows only the graded one.
                    if f.stem.endswith("_ungraded") or "_ungraded_" in f.stem:
                        continue
                    # A half-written colour-grade temp file must never show up.
                    if "_gradetmp" in f.stem:
                        continue
                    _entry = _output_entry(f)
                    if f.suffix.lower() in (".mp4", ".webm", ".mov", ".mkv"):
                        try:
                            from backend.film_store import is_film_part_clip
                            if is_film_part_clip(f"{day_dir.name}/{f.name}"):
                                _entry["film_part"] = True
                        except Exception as _exc:
                            logger.warning("[Gallery] Could not check whether %s is a film shot clip (%s) - it stays visible.", f.name, _exc)
                    results.append(_entry)
                    index.setdefault(f.name, f)
                    seen.add(str(f))
        # FILM STILLS (2026-12-23): the shot stills the film code moved into films/<group>/shots/ are listed with the film's
        # final video, tagged film_group / film_still (shot clips stay hidden).
        try:
            from backend.film_store import film_still_files
            _have_keys = {(r.get("date"), r.get("name")) for r in results}
            for _g, _n, _real, _orig in film_still_files():
                _od, _on = _orig.split("/", 1)
                if (_od, _on) in _have_keys:
                    continue
                _e = _output_entry(_real)
                _e.update({"name": _on, "date": _od, "url": f"/outputs/{_od}/{_on}",
                           "thumb": f"/api/outputs/thumb?date={quote(_od)}&name={quote(_on)}",
                           "film_group": _g, "film_still": True, "film_shot": _n})
                results.append(_e)
                seen.add(str(_real))
        except Exception as exc:
            logger.warning("[Gallery] Could not add the film shot stills to the gallery list: %s", exc)
        _OUTPUT_INDEX.clear()
        _OUTPUT_INDEX.update(index)
        try:
            from backend.image_metadata import save_gallery_cache_if_dirty
            save_gallery_cache_if_dirty(seen_paths=seen)
        except Exception as exc:
            logger.warning("[Gallery] Could not save the gallery cache after the scan: %s", exc)
        return results


def _startup_gallery_warmup() -> None:
    """Startup worker (own thread): scan the outputs once so the saved gallery cache
    is filled/refreshed before the user opens the gallery."""
    t0 = time.perf_counter()
    try:
        results = _scan_outputs()
        from backend.image_metadata import take_cache_counts, save_gallery_cache_if_dirty
        _mem, _saved, _disk = take_cache_counts()
        save_gallery_cache_if_dirty(force=True)
        logger.info("[Gallery] Startup warm-up: %d file(s) checked, %d read from disk, %d from the saved cache, %d from memory, in %d ms.",
                    len(results), _disk, _saved, _mem, int((time.perf_counter() - t0) * 1000))
    except Exception as exc:
        logger.warning("[Gallery] Startup warm-up failed: %s", exc)


def _warm_new_outputs(saved: list[Any]) -> None:
    """Background worker (own thread): parse each freshly saved output into the
    metadata cache, add it to the name index and pre-build both thumbnail sizes,
    so its first gallery / viewer use is instant. Never runs on the event loop."""
    t0 = time.time()
    done = 0
    for _p in saved:
        try:
            path = Path(_p)
            if not path.is_file():
                continue
            _OUTPUT_INDEX[path.name] = path
            from backend.image_metadata import warm_cache
            warm_cache(path)
            if path.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
                _build_thumbnail(path, THUMB_MAX_SIDE)
                _build_thumbnail(path, VIEWER_MAX_SIDE)
            done += 1
        except Exception as exc:
            logger.warning("[Gallery] Could not pre-build the cache/thumbnails for %s: %s", _p, exc)
    try:
        from backend.image_metadata import save_gallery_cache_if_dirty
        save_gallery_cache_if_dirty(force=True)
    except Exception as exc:
        logger.warning("[Gallery] Could not save the gallery cache after warming new outputs: %s", exc)
    logger.info("[Gallery] Pre-built metadata and both thumbnail sizes for %d of %d new output(s) in %.1f s.",
                done, len(saved), time.time() - t0)


def _start_warm_new_outputs(saved: list[Any]) -> None:
    """Launch _warm_new_outputs on a background thread (fire and forget)."""
    import threading
    threading.Thread(target=_warm_new_outputs, args=(list(saved),), name="output-warm", daemon=True).start()


def _cleanup_orphan_thumbnails() -> None:
    """Startup worker: delete cached thumbnails whose source output no longer exists.

    Touches only *.jpg / *.jpg.tmp files inside data_dir()/thumbnails; never the
    outputs or favorites."""
    try:
        from backend.data_paths import data_dir
        tdir = data_dir() / "thumbnails"
        if not tdir.is_dir():
            return
        existing: set[tuple[str, str]] = set()
        for day_dir in OUTPUT_DIR.iterdir():
            if day_dir.is_dir():
                for f in day_dir.iterdir():
                    existing.add((day_dir.name, f.stem))
        kept = removed = 0
        for t in tdir.iterdir():
            name = t.name
            if not (name.endswith(".jpg") or name.endswith(".jpg.tmp")):
                continue
            base = name[:-8] if name.endswith(".jpg.tmp") else name[:-4]
            day, sep, stem = base.partition("__")
            if sep and ((day, stem) in existing or (day, re.sub(r"__\d+$", "", stem)) in existing):
                kept += 1
                continue
            try:
                t.unlink()
                removed += 1
            except OSError:
                pass
        logger.info("[Gallery] Thumbnail cleanup: kept %d, removed %d orphaned thumbnail file(s) whose picture no longer exists.", kept, removed)
    except Exception as exc:
        logger.warning("[Gallery] Thumbnail cleanup skipped: %s", exc)


@app.get("/api/outputs")
async def list_outputs(caller: str = "") -> list[dict[str, Any]]:
    """List every generated asset, newest first, with web URLs for the gallery.

    The scan is CPU/IO heavy (it reads metadata from ~1500 PNGs), so it runs in
    a worker thread — it must NEVER block the single server loop (report "Image
    display issues pt 2": a blocked loop froze the viewer's full-size image and
    the new image's thumbnail behind it).

    `caller` (optional, 2026-12-17) says who asked (app-gallery, studio-pane...)
    so the log shows who is scanning the folder; the scan time is logged too.
    """
    import time as _time
    _t0 = _time.perf_counter()
    results = await asyncio.to_thread(_scan_outputs)
    _ms = int((_time.perf_counter() - _t0) * 1000)
    from backend.image_metadata import take_cache_counts
    _hits, _saved, _misses = take_cache_counts()
    logger.info("[Server] Dashboard requested outputs: %d file(s) found across all date folders (metadata: %d from memory, %d from the saved cache, %d read from disk) in %d ms, asked by %s.", len(results), _hits, _saved, _misses, _ms, (str(caller)[:40] or "unknown"))
    return results


def _resolve_output_id(result_id: str) -> Path:
    """The output file behind a result ID the AI is shown. Exact match only.

    Two kinds of ID: an experiment IMAGE ID, or a queue job id whose job saved
    exactly one file. Unknown or ambiguous -> 404 (no picture is guessed).
    """
    if not re.fullmatch(r"[A-Za-z0-9_]{4,64}", result_id or ""):
        raise HTTPException(status_code=400, detail="Invalid result ID.")
    from backend.experiments import load_history
    from backend.generation_queue import generation_queue
    wanted = result_id.upper()
    hits = {
        (str(img.get("date") or ""), str(img.get("filename") or ""))
        for group in load_history().get("groups") or []
        for img in group.get("images") or []
        if str(img.get("image_id") or "").upper() == wanted
    }
    if not hits:
        files = next((j.get("output_files") or [] for j in generation_queue.list_jobs() if j.get("job_id") == result_id), [])
        if len(files) == 1:
            p = Path(files[0])
            hits = {(p.parent.name, p.name)}
    if len(hits) != 1:
        raise HTTPException(status_code=404, detail=f"No single output file has the ID {result_id}.")
    date, filename = hits.pop()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date) and filename and Path(filename).name == filename:
        dated = OUTPUT_DIR / date / filename
        if dated.is_file():
            return dated
    return _resolve_output_file(filename)


@app.get("/api/outputs/one")
async def output_one(name: str = "", id: str = "") -> dict[str, Any]:
    """One output's gallery entry by bare filename or result ID (same shape as /api/outputs).

    The homepage result card resolves ONLY the image it needs instead of
    rescanning the whole library (report "Image display issues pt 2").
    """
    path = await asyncio.to_thread(_resolve_output_id, id) if id else await asyncio.to_thread(_resolve_output_file, name)
    return await asyncio.to_thread(_output_entry, path)


class OutputActionRequest(BaseModel):
    """One output file name for a gallery action (open-folder / download / delete)."""
    name: str = Field(description="The output file's name (e.g. 140500_abc.png)")


def _resolve_output_file(name: str) -> Path:
    """Find an output file by name anywhere under OUTPUT_DIR (path-safe).

    Only a bare filename is accepted (no slashes, no ".."), and the match must
    resolve to a real file inside the outputs folder — a gallery action can
    never touch anything outside it.
    """
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        raise HTTPException(status_code=400, detail="Invalid output file name.")
    cached = _OUTPUT_INDEX.get(name)
    if cached is not None and cached.is_file():
        return cached
    # Not in the index (or moved): fall back to a scan of the outputs tree.
    matches = [p for p in OUTPUT_DIR.rglob(name) if p.is_file()]
    if not matches:
        _OUTPUT_INDEX.pop(name, None)
        raise HTTPException(status_code=404, detail=f"No output file named {name} was found.")
    _OUTPUT_INDEX[name] = matches[0]
    logger.info("[Gallery] Output %s was not in the name index — found it by scanning and added it.", name)
    return matches[0]


# THUMBNAILS (fix 2026-11-25, reports "Image display issues" + "CPU usage"):
# the gallery, the Current Generations panel and the viewer strip used to load
# the FULL-RESOLUTION file for every tile. With ~1500 outputs of 2-3 MB each
# that made the gallery crawl and pushed WebView2 to 30-40% CPU. Tiles now load
# a small cached JPEG preview; only the main viewer image loads full resolution.
THUMB_MAX_SIDE = 360       # gallery / panel / viewer-strip tiles
VIEWER_MAX_SIDE = 1280     # the viewer's instant preview (big enough to look sharp)


def _thumb_cache_path(src: Path, size: int) -> Path:
    """Cache path for one source file's thumbnail (date-prefixed so same-named
    files on different days never collide; sized so the tile and the viewer
    preview never overwrite each other)."""
    from backend.data_paths import data_dir
    d = data_dir() / "thumbnails"
    d.mkdir(parents=True, exist_ok=True)
    suffix = "" if size == THUMB_MAX_SIDE else f"__{size}"
    return d / f"{src.parent.name}__{src.stem}{suffix}.jpg"


def _build_thumbnail(src: Path, size: int = THUMB_MAX_SIDE) -> Path:
    """Return a cached small JPEG for `src`, regenerating it when the source is
    newer. Raises on failure so the caller can fall back to the full image."""
    out = _thumb_cache_path(src, size)
    try:
        if out.exists() and out.stat().st_mtime >= src.stat().st_mtime:
            return out
    except OSError:
        pass
    from PIL import Image, ImageOps
    import uuid
    tmp = out.with_name(f"{out.stem}.{uuid.uuid4().hex[:8]}.jpg.tmp")
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGB", im.size, (0, 0, 0))
            bg.paste(im, mask=im.split()[-1])
            im = bg
        else:
            im = im.convert("RGB")
        im.thumbnail((size, size))
        im.save(tmp, "JPEG", quality=82)
    try:
        tmp.replace(out)
    except OSError:
        # A concurrent request may have produced the same file already.
        if out.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        else:
            raise
    return out


def _build_video_thumbnail(src: Path, size: int = THUMB_MAX_SIDE) -> Path:
    """Extract and cache a JPEG still frame for a video file using ffmpeg."""
    import shutil
    import subprocess
    out = _thumb_cache_path(src, size)
    try:
        if out.exists() and out.stat().st_mtime >= src.stat().st_mtime:
            return out
    except OSError:
        pass
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        win_ffmpeg = Path(r"C:\ffmpeg\ffmpeg.exe")
        if win_ffmpeg.is_file():
            ffmpeg_bin = str(win_ffmpeg)
    if not ffmpeg_bin:
        raise FileNotFoundError("ffmpeg not found")
    tmp = out.with_name(out.name + ".tmp.jpg")
    vf = f"scale='min({size},iw)':'min({size},ih)':force_original_aspect_ratio=decrease"
    cmd = [
        ffmpeg_bin, "-y", "-i", str(src),
        "-frames:v", "1", "-vf", vf, "-q:v", "4", str(tmp),
    ]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if proc.returncode != 0 or not tmp.is_file():
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise RuntimeError(f"ffmpeg exited with code {proc.returncode}")
    try:
        tmp.replace(out)
    except OSError:
        if out.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        else:
            raise
    return out


def _resolve_output_in(date: str, name: str) -> Path:
    """Resolve <OUTPUT_DIR>/<date>/<name> (path-safe: both parts are bare)."""
    for part in (date, name):
        if not part or "/" in part or "\\" in part or part in (".", ".."):
            raise HTTPException(status_code=400, detail="Invalid output path.")
    path = OUTPUT_DIR / date / name
    if not path.is_file():
        try:
            from backend.film_store import find_moved_file
            _moved = find_moved_file(f"{date}/{name}")
        except Exception:
            _moved = None
        if _moved:
            return _moved
        raise HTTPException(status_code=404, detail=f"No output file {date}/{name} was found.")
    return path


@app.get("/api/outputs/thumb")
async def outputs_thumb(request: Request, date: str, name: str, size: int = THUMB_MAX_SIDE) -> FileResponse:
    """A small cached JPEG preview of one output (images and video still frames).

    `size` picks the longest side: the tiles use the default 360, the viewer
    asks for a larger preview so its instant image is not visibly soft.
    """
    path = _resolve_output_in(date, name)
    is_vid = path.suffix.lower() in (".mp4", ".webm")
    try:
        wanted = max(64, min(int(size or THUMB_MAX_SIDE), VIEWER_MAX_SIDE))
    except (TypeError, ValueError):
        wanted = THUMB_MAX_SIDE
    if is_vid:
        try:
            thumb = await asyncio.to_thread(_build_video_thumbnail, path, wanted)
        except Exception as exc:
            logger.debug("[Server] Video thumbnail unavailable for %s/%s (%s).", date, name, exc)
            raise HTTPException(status_code=404, detail="No thumbnail for video output.")
    else:
        try:
            # The resize is CPU heavy (~0.3 s for a 2 MP PNG) and MUST run off the
            # event loop, or it freezes every other request while it runs (report
            # "Image display issues pt 2").
            import time as _time
            _t0 = _time.perf_counter()
            thumb = await asyncio.to_thread(_build_thumbnail, path, wanted)
            _ms = int((_time.perf_counter() - _t0) * 1000)
            if _ms > 200:
                logger.info("[Server] Slow thumbnail: %s/%s at %d px took %d ms to prepare (over 200 ms).", date, name, wanted, _ms)
        except Exception as exc:
            logger.warning("[Server] Thumbnail build failed for %s/%s (%s) — serving the full image.", date, name, exc)
            return FileResponse(path)
    # The viewer/gallery URLs carry ?v=<mtime>, so a cached copy is never stale.
    headers = {"Cache-Control": "public, max-age=31536000, immutable"} if request.query_params.get("v") not in (None, "", "0") else None
    return FileResponse(thumb, media_type="image/jpeg", headers=headers)


@app.post("/api/outputs/open-folder")
async def outputs_open_folder(req: OutputActionRequest) -> dict[str, Any]:
    """Open the image's folder in Windows File Explorer with the file selected."""
    path = _resolve_output_file(req.name)
    try:
        import subprocess
        # explorer /select,<path> opens the folder AND highlights the file.
        subprocess.Popen(f'explorer /select,"{path}"')
        logger.info("[Server] Opened Explorer for output: %s", req.name)
        return {"ok": True, "path": str(path)}
    except Exception as exc:
        logger.warning("[Server] Could not open Explorer for %s: %s", req.name, exc)
        raise HTTPException(status_code=500, detail=f"Could not open the folder: {exc}")


@app.post("/api/outputs/download")
async def outputs_download(req: OutputActionRequest) -> FileResponse:
    """Download an output file (browser fallback; the desktop app uses the
    native Save As dialog via the pywebview bridge instead)."""
    path = _resolve_output_file(req.name)
    return FileResponse(path, media_type="application/octet-stream", filename=path.name)


@app.delete("/api/outputs")
async def outputs_delete(req: OutputActionRequest) -> dict[str, Any]:
    """Delete an output file from local storage.

    FAVORITES CLEANUP (user reports 2026-11-28 "Copying faves" + 2026-11-30
    delete-keeps-the-star): if the image was a favorite, the star is removed
    from the favorites list AND its copy is deleted from the faves folder.
    """
    path = _resolve_output_file(req.name)
    try:
        path.unlink()
        from backend.generation_facts import delete_output
        delete_output(path)  # title + recipe sidecars and the facts entry
        _OUTPUT_INDEX.pop(req.name, None)
        try:
            from backend.image_metadata import forget_cached
            forget_cached(path)
        except Exception:
            pass
        logger.info("[Server] Deleted output: %s", req.name)
        try:
            from backend.gallery_favorites import remove_favorite
            remove_favorite(req.name)
        except Exception as exc:
            logger.warning("[Server] Could not clean '%s' from favorites: %s", req.name, exc)
        return {"ok": True, "deleted": req.name}
    except OSError as exc:
        logger.warning("[Server] Could not delete %s: %s", req.name, exc)
        raise HTTPException(status_code=500, detail=f"Could not delete the file: {exc}")


@app.get("/api/outputs/metadata")
async def outputs_metadata(limit: int = 10) -> list[dict[str, Any]]:
    """Embedded generation recipe for the most recent saved images.

    ComfyUI stores the full prompt graph INSIDE every PNG, so this recovers
    prompt/negative/seed/steps/cfg/sampler/checkpoint for past generations
    without any sidecar files.
    """
    from backend.image_metadata import recent_generations

    # include_graph (fix 2026-09-20): the image viewer's Details pane shows the
    # FULL recipe — every model, every LoRA, resolution, date/time, and a
    # collapsible raw-workflow section — so the raw embedded graph is attached.
    # It scans the outputs folder and reads the recent PNGs, so it runs in a
    # worker thread: it must NEVER block the single server loop (report "Image
    # display issues pt 2" — the viewer's Details pane stalled behind a blocked loop).
    results = await asyncio.to_thread(recent_generations, min(max(limit, 1), 25), True)
    logger.info("[Server] Metadata requested for up to %d recent generation(s); returning %d.", limit, len(results))
    return results


@app.get("/api/outputs/details")
async def outputs_details(name: str, date: str = "") -> dict[str, Any]:
    """The full details row (recipe summary, intent, experiment link, graph) of ONE picture.

    Looks the picture up by date + name, falling back to name alone. Replaces the
    old "newest 25" metadata list for the viewer, so every picture has details.
    """
    def _work() -> dict[str, Any]:
        from backend.image_metadata import details_row
        path = None
        if date:
            try:
                path = _resolve_output_in(date, name)
            except HTTPException:
                path = None
        if path is None:
            path = _resolve_output_file(name)
        row = details_row(path, True)
        try:
            from backend.generation_facts import build_details
            row["details"] = build_details(path, row)
        except Exception as exc:
            logger.warning("[Server] Could not build the full details of %s: %s", name, exc, exc_info=True)
        return row

    return await asyncio.to_thread(_work)


# ------------------------------------------------- Civitai publishing (user decision 2026-11-24)

# ONE-CLICK CIVITAI POSTS: a live test proved Civitai's ingestion parser reads
# the image's own A1111 "parameters" chunk (including the "Civitai resources"
# list of exact modelVersionIds) and attaches every Civitai-hosted model with
# its weight, plus the prompt and settings. So publishing needs no browser
# bridge: the app embeds that metadata when it saves each image, uploads the
# bytes to Civitai, and creates a published post carrying the title the
# built-in AI wrote for that image.

_CIVITAI_IMAGE_SUFFIXES = {".png"}


class CivitaiPublishRequest(BaseModel):
    """One gallery image to publish as a Civitai post."""
    name: str = Field(description="The output image's file name (e.g. 140500_abc.png)")
    title: str = Field(default="", description="Optional title override; otherwise the image's own post_title")


@app.post("/api/civitai/publish")
async def civitai_publish(req: CivitaiPublishRequest) -> dict[str, Any]:
    """Publish one generated image to Civitai with its models and settings.

    The image file carries the metadata (embedded as each image is saved);
    this endpoint refreshes it with the live Civitai names and types, uploads
    the bytes, and creates the published post. The models attach through
    Civitai's own parser — no resource list is sent in the API call.
    """
    from backend import civitai_metadata, civitai_mcp
    from backend.image_metadata import recipe_for_path

    path = _resolve_output_file(req.name)
    if path.suffix.lower() not in _CIVITAI_IMAGE_SUFFIXES:
        raise HTTPException(
            status_code=400,
            detail=f"'{req.name}' is not a PNG image — only still PNG images can be published here (videos are published through /api/civitai/publish-video).",
        )
    summary = recipe_for_path(path)
    if not summary:
        raise HTTPException(
            status_code=400,
            detail=f"'{req.name}' has no embedded generation recipe (it was not generated by this app), so Civitai could not read its models.",
        )
    resources = civitai_metadata.resources_from_summary(summary)
    resources = await civitai_metadata.enrich_resources(resources)
    # Rewrite the chunk with the live names and types, so the uploaded file
    # carries the best metadata even though the generation-time write was
    # best-effort (it cannot call the network while saving images).
    civitai_metadata.embed_parameters(path, resources=resources)
    title = str(req.title or "").strip() or civitai_metadata.title_for(path)
    logger.info(
        "[Server] Civitai publish requested for %s — title '%s', %d Civitai resource(s): %s",
        path.name, title or "(none)", len(resources),
        ", ".join(str(r.get("modelVersionId")) for r in resources) or "(none — no Civitai-hosted models)",
    )
    try:
        facts = await civitai_mcp.publish_post(path.read_bytes(), "image/png", title)
    except civitai_mcp.CivitaiMCPError as exc:
        logger.error("[Server] Civitai publish FAILED for %s — %s", path.name, exc)
        raise HTTPException(status_code=502, detail=f"Civitai could not publish the image: {exc}")
    except Exception as exc:
        logger.error("[Server] Civitai publish hit an unexpected error for %s — %s", path.name, exc)
        raise HTTPException(status_code=502, detail=f"Civitai publishing hit an unexpected error: {exc}")
    post_url = str(facts.get("url") or "")
    post_id = str(facts.get("id") or "")
    from backend.civitai_published import mark_published
    mark_published(path.name, post_url=post_url, post_id=post_id)
    logger.info(
        "[Server] Civitai post published for %s — link %s; %d image id(s) (%s), %d model resource(s) listed.",
        path.name, post_url or "(no link returned)", len(facts.get("imageIds") or []),
        facts.get("imageIds") or "?", len(resources),
    )
    return {
        "ok": True,
        "name": path.name,
        "post_url": post_url,
        "post_id": facts.get("id"),
        "title": title,
        "resources": resources,
        "image_ids": facts.get("imageIds") or [],
        "processing_image_ids": facts.get("processingImageIds") or [],
        "message": facts.get("text") or "",
    }


class CivitaiPrepareVideoRequest(BaseModel):
    filename: str = Field(..., description="Video filename in outputs/ to prepare for Civitai upload")


class CivitaiPublishVideoRequest(BaseModel):
    filename: str = Field(..., description="Video filename in outputs/ to publish to Civitai")
    title: str = Field(default="", description="Optional title override; otherwise the video's own post_title")


_CIVITAI_VIDEO_SUFFIXES = {".mp4", ".webm", ".mov"}


async def _civitai_video_post(name: str) -> tuple[Path, dict[str, Any], list[str]]:
    """The file, post details and warnings for one video, from the image path's own sources.

    The recipe, the Civitai resource list and the title come from the same
    functions image publishing uses; a video without a recipe is refused, like
    an image without one.
    """
    from backend import civitai_metadata
    from backend.image_metadata import recipe_for_path

    path = _resolve_output_file(name)
    if path.suffix.lower() not in _CIVITAI_VIDEO_SUFFIXES:
        raise HTTPException(status_code=400, detail=f"'{name}' is not a supported video file (.mp4, .webm, .mov).")
    summary = recipe_for_path(path)
    if not summary:
        raise HTTPException(
            status_code=400,
            detail=f"'{name}' has no saved generation recipe (it was not generated by this app), so its prompt and models are unknown.",
        )
    resources = await civitai_metadata.enrich_resources(civitai_metadata.resources_from_summary(summary))
    for resource in resources:
        resource["modelId"] = civitai_metadata.model_id_for_version(resource["modelVersionId"])
    # Base models and LoRAs without a Civitai link cannot be attached: say so.
    used = [m for m in summary.get("models") or [] if m.get("type") in ("checkpoint", "diffusion model", "unet")]
    used += list(summary.get("loras") or [])
    warnings = [
        f"Model '{m.get('name')}' has no Civitai link in the model library, so it cannot be attached."
        for m in used
        if m.get("name") and not civitai_metadata.version_id_for(str(m.get("name")))
    ]
    meta: dict[str, Any] = {
        "title": civitai_metadata.title_for(path) or path.stem,
        "prompt": str(summary.get("positive") or "").strip(),
        "negative_prompt": str(summary.get("negative") or "").strip(),
        "cfg": summary.get("cfg"),
        "steps": summary.get("steps"),
        "sampler": str(summary.get("sampler") or ""),
        "scheduler": str(summary.get("scheduler") or ""),
        # As text: a large seed would lose digits as a JavaScript number.
        "seed": None if summary.get("seed") is None else str(summary.get("seed")),
        "resources": resources,
    }
    return path, meta, warnings


@app.post("/api/civitai/publish-video")
async def civitai_publish_video(req: CivitaiPublishVideoRequest) -> dict[str, Any]:
    """Publish one generated video to Civitai Red via automated Chrome CDP."""
    from backend import civitai_video_upload
    from backend.civitai_published import mark_published

    path, meta, warnings = await _civitai_video_post(req.filename)
    meta["title"] = str(req.title or "").strip() or meta["title"]
    logger.info(
        "[Server] Civitai video publish requested for %s — title '%s', prompt %d chars, %d Civitai resource(s): %s",
        path.name, meta["title"], len(meta["prompt"]), len(meta["resources"]),
        ", ".join(str(r.get("modelVersionId")) for r in meta["resources"]) or "(none — no Civitai-hosted models)",
    )
    res = await civitai_video_upload.publish_video(path, meta)
    warnings += [str(w) for w in res.get("warnings") or []]
    post_id = str(res.get("post_id") or "")
    if res.get("ok"):
        post_url = str(res.get("post_url") or "")
        mark_published(path.name, post_url=post_url, post_id=post_id)
        resources = res.get("resources") or []
        logger.info(
            "[Server] Civitai video published for %s — link %s; %d of %d model resource(s) attached; warnings: %s",
            path.name, post_url or "(no link returned)", len(resources), len(meta["resources"]),
            " | ".join(warnings) or "none",
        )
        await _log_civitai_video_readback(post_id)
        return {
            "ok": True,
            "name": path.name,
            "post_url": post_url,
            "post_id": int(post_id) if post_id.isdigit() else post_id,
            "title": meta["title"],
            "resources": resources,
            "warnings": warnings,
            "image_ids": [],
            "processing_image_ids": [],
            "message": "",
        }
    error = str(res.get("error") or "Civitai video upload failed.")
    logger.error("[Server] Civitai video publish did not complete for %s — %s", path.name, error)
    reply: dict[str, Any] = {"ok": False, "error": error, "warnings": warnings}
    for key in ("needsLogin", "busy", "unknown", "draft_url"):
        if res.get(key):
            reply[key] = res[key]
    return reply


async def _log_civitai_video_readback(post_id: str) -> None:
    """Log what Civitai's public API shows for a new post. It can lag, so this only logs."""
    import httpx
    from backend.config import CIVITAI_API_KEY

    if not post_id.isdigit():
        return
    try:
        headers = {"Authorization": f"Bearer {CIVITAI_API_KEY}"} if CIVITAI_API_KEY else {}
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                "https://civitai.com/api/v1/images",
                params={"postId": post_id, "nsfw": "X", "withMeta": "true"},
                headers=headers,
            )
        items = resp.json().get("items") or [] if resp.status_code == 200 else []
        if not items:
            logger.info("[Server] Civitai read-back for post %s: nothing listed yet (HTTP %s).", post_id, resp.status_code)
            return
        logger.info(
            "[Server] Civitai read-back for post %s: prompt/settings %s, model version ids %s.",
            post_id, "present" if items[0].get("meta") else "not listed yet", items[0].get("modelVersionIds"),
        )
    except Exception as exc:
        logger.info("[Server] Civitai read-back for post %s could not run: %s", post_id, exc)


@app.post("/api/civitai/prepare-video-upload")
async def civitai_prepare_video_upload(req: CivitaiPrepareVideoRequest) -> dict[str, Any]:
    """Prepare a generated video for browser-assisted Civitai upload."""
    import subprocess

    path, meta, _warnings = await _civitai_video_post(req.filename)
    title = meta["title"]
    prompt = meta["prompt"]
    models = [
        " ".join(p for p in (r.get("modelName"), r.get("modelVersionName")) if p) or str(r.get("modelVersionId"))
        for r in meta["resources"]
    ]

    parts = []
    if title:
        parts.append(f"Title: {title}")
    if prompt:
        parts.append(f"Prompt: {prompt}")
    if models:
        parts.append(f"Models: {', '.join(models)}")
    clipboard_text = "\n".join(parts)

    try:
        subprocess.Popen(["explorer", "/select,", str(path)])
    except Exception as exc:
        logger.warning("[Server] Could not reveal %s in Explorer: %s", path.name, exc)

    return {
        "ok": True,
        "upload_url": "https://civitai.red/posts/create?video=true",
        "file_path": str(path),
        "title": title,
        "prompt": prompt,
        "models": models,
        "clipboard_text": clipboard_text,
    }


@app.get("/api/civitai/published")
async def civitai_published_list() -> dict[str, Any]:
    """Return all output filenames that have been published to Civitai."""
    from backend.civitai_published import load_published
    return {"published": load_published()}


# ------------------------------------------------------------------ Model tracking (AI learning memory)

class TrackingFeedbackRequest(BaseModel):
    output: str
    note: str = ""
    model: str = ""
    workflow: str = ""


class TrackingRecordRequest(BaseModel):
    checkpoint: str = ""
    workflow: str = ""
    prompt: str = ""
    negative_prompt: str = ""
    seed: Any = None
    steps: Any = None
    cfg: Any = None
    sampler: str = ""
    scheduler: str = ""
    loras: list[str] = []
    output: str = ""


class TrackingPrefsRequest(BaseModel):
    preferences: dict[str, Any]


@app.get("/api/tracking")
async def tracking_get() -> dict[str, Any]:
    """Return the full tracking store (generations, feedback, preferences)."""
    from backend.model_tracking import load_tracking

    data = load_tracking()
    logger.info("[Server] Tracking requested: %d generation(s), %d feedback item(s).",
                len(data.get("generations", [])), len(data.get("feedback", [])))
    return data


@app.get("/api/tracking/summary")
async def tracking_summary() -> dict[str, Any]:
    """Compact tracking summary for the assistant's state snapshot."""
    from backend.model_tracking import get_summary

    return get_summary()


@app.post("/api/tracking/record")
async def tracking_record(req: TrackingRecordRequest) -> dict[str, Any]:
    """Record one generation's settings + output (called after each generation)."""
    from backend.model_tracking import record_generation

    entry = {
        "checkpoint": req.checkpoint,
        "workflow": req.workflow,
        "prompt": req.prompt,
        "negative_prompt": req.negative_prompt,
        "seed": req.seed,
        "steps": req.steps,
        "cfg": req.cfg,
        "sampler": req.sampler,
        "scheduler": req.scheduler,
        "loras": req.loras,
        "output": req.output,
    }
    return record_generation(entry)


@app.post("/api/tracking/feedback")
async def tracking_feedback(req: TrackingFeedbackRequest) -> dict[str, Any]:
    """Record user feedback (text-only note; no ratings or like/dislike)."""
    from backend.model_tracking import record_feedback

    return record_feedback(
        output=req.output,
        note=req.note,
        model=req.model,
        workflow=req.workflow,
    )


@app.get("/api/tracking/notes")
async def tracking_notes() -> dict[str, Any]:
    """The saved note of every image that has one (an empty note means the user cleared it)."""
    from backend.model_tracking import get_notes

    return {"ok": True, "notes": get_notes()}


@app.get("/api/tracking/episode/{filename}")
async def tracking_episode(filename: str) -> dict[str, Any]:
    """Return ONE episode (full recipe + the user's reaction) for an image.

    CONSENT MODEL (user mandate 2026-08-25): this is called by the frontend
    ONLY at the moment the user SUBMITS feedback — that submission is the
    explicit trigger and consent. The episode is then attached to the next
    assistant message exactly once. Nothing is ever fed automatically.
    """
    from backend.model_tracking import get_episode

    ep = get_episode(filename)
    if ep is None:
        raise HTTPException(status_code=404, detail=f"No recipe or feedback found for {filename}.")
    logger.info("[Server] Episode fetched for %s (user-triggered via feedback submission).", filename)
    return ep


@app.get("/api/tracking/criteria")
async def tracking_criteria() -> dict[str, Any]:
    """The shared list of feedback criteria the user is invited to comment on.

    The frontend renders these as a scannable list in the feedback window
    (text-only feedback — the user writes their opinion in their own words).
    Keeping them in one place means the UI and the AI can never drift apart.
    """
    from backend.model_tracking import get_feedback_criteria

    return {"ok": True, "criteria": get_feedback_criteria()}


@app.post("/api/tracking/preferences")
async def tracking_preferences(req: TrackingPrefsRequest) -> dict[str, Any]:
    """Merge learned preferences into the tracking store (called by the AI)."""
    from backend.model_tracking import update_preferences

    return update_preferences(req.preferences)


# ------------------------------------------------------------------ Recipe Library (user's manual database)

class RecipeImportRequest(BaseModel):
    """A PNG file sent as base64 (avoids a multipart-upload dependency)."""
    filename: str = Field(description="Original file name, for display and logging")
    data_base64: str = Field(description="The PNG file's bytes, base64-encoded")


class RecipeImportFromUrlRequest(BaseModel):
    """Model metadata scraped from a civitai.red image page by the TamperMonkey
    bridge (which runs in the browser and passes Cloudflare). The bridge sends
    the model IDs/names it found; the backend resolves each to a real download
    URL via the Civitai API."""
    image_url: str = Field(description="The civitai.red image page URL")
    models: list[dict[str, Any]] = Field(
        default_factory=list,
        description="List of {model_id or version_id, name, filename} scraped from the page",
    )
    prompt: str = Field(default="", description="The image's prompt, if scraped")
    negative_prompt: str = Field(default="", description="The image's negative prompt, if scraped")
    metadata: dict[str, Any] = Field(
        default_factory=dict,
        description="Other metadata badges (cfgScale, steps, sampler, seed, denoise, scheduler, engine)",
    )
    workflow: dict[str, Any] | None = Field(
        default=None,
        description="The ComfyUI workflow graph scraped from the page, if available",
    )


class RecipeConfirmRequest(BaseModel):
    """A user-confirmed import draft (the draft returned by /api/recipes/import, with links filled in)."""
    draft: dict[str, Any] = Field(description="The draft returned by /api/recipes/import, with links filled in")


class RecipeAutocompleteRequest(BaseModel):
    """A parsed import draft to enrich with AI-driven missing-data search."""
    draft: dict[str, Any] = Field(description="The draft returned by /api/recipes/import")


class RecipeUpdateRequest(BaseModel):
    """Edits to an EXISTING recipe (rename, prompt/settings, and/or model links).

    The user opens a recipe's detail panel to fill in missing download links and
    adjust settings; this is the ONLY write path to a saved recipe (the AI has
    no write access to the library — user mandate).
    """
    name: str | None = None
    prompt: str | None = None
    negative_prompt: str | None = None
    settings: dict[str, Any] | None = None
    # PERSONAL NOTES (user mandate 2026-08-31): the user's own thoughts on this
    # recipe — persisted so the AI can read them when composing combinations.
    personal_notes: str | None = None
    models: list[dict[str, Any]] | None = Field(
        default=None,
        description="Model refs with optional url/type/strength — merged into the shared models collection",
    )


@app.post("/api/recipes/import")
async def recipes_import(req: RecipeImportRequest) -> dict[str, Any]:
    """Parse a civitai-red PNG into an UNSAVED recipe draft.

    Everything extractable is pre-filled; anything missing (usually download
    links for civitai-hosted LoRAs) is listed in `problems` for the user to
    fill in. Nothing is saved until /api/recipes/confirm is called.

    FORMAT SUPPORT (user mandate 2026-08-31): accepts ANY common image format
    (PNG/JPG/JPEG/WebP/GIF/BMP) plus MP4/MOV/M4V videos. When the file carries
    NO embedded ComfyUI metadata, the import does NOT fail — it returns a
    minimal draft (the image is stored so it can be viewed/thumbnailed) with
    empty models/workflow, and the user can still save it as a reference recipe
    or merge it with a browser-sent draft.
    """
    import base64
    import tempfile
    from backend.recipe_library import import_from_png, import_image_only

    try:
        raw = base64.b64decode(req.data_base64, validate=True)
    except Exception:
        raise HTTPException(status_code=400, detail="The file data is not valid base64 — please re-select the file.")

    # Detect the file kind by magic bytes (not extension — the extension can be
    # wrong). Accept PNG, JPEG, WebP, GIF, BMP, and MP4/MOV/M4V (ftyp box).
    is_png = raw.startswith(b"\x89PNG")
    is_jpeg = raw.startswith(b"\xff\xd8\xff")
    is_webp = raw.startswith(b"RIFF") and raw[8:12] == b"WEBP"
    is_gif = raw.startswith(b"GIF8")
    is_bmp = raw.startswith(b"BM")
    is_mp4 = len(raw) > 12 and raw[4:8] == b"ftyp"
    if not (is_png or is_jpeg or is_webp or is_gif or is_bmp or is_mp4):
        raise HTTPException(status_code=400, detail="That file is not a supported image (PNG/JPG/WebP/GIF/BMP) or video (MP4/MOV/M4V).")

    logger.info("[Server] Recipe import requested: %s (%.1f KB).", req.filename, len(raw) / 1024)
    # Parse from a temp file so the parser can treat it like any on-disk file.
    # The temp copy is deleted immediately after parsing.
    suffix = ".mp4" if is_mp4 else ".png"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(raw)
        tmp_path = Path(tmp.name)
    try:
        result = import_from_png(tmp_path)
    finally:
        try:
            tmp_path.unlink()
        except OSError:
            pass

    # NO-METADATA FALLBACK (user mandate 2026-08-31): the file is a valid image
    # but has no embedded ComfyUI graph. Build a minimal draft (image only) so
    # the user can still save it as a reference recipe or merge it with a
    # browser-sent draft. The image is stored for the thumbnail/edit view.
    if not result.get("ok"):
        logger.info("[Server] Recipe import: %s has no embedded ComfyUI metadata — building an image-only draft (user mandate 2026-08-31).", req.filename)
        result = import_image_only(req.filename)

    # SOURCE-IMAGE STORAGE (user mandate 2026-08-28): persist the imported
    # image/video so the recipe can always show what it came from. The stored
    # filename is carried on the draft and saved with the recipe on confirm.
    from backend.recipe_library import save_source_image
    stored_source = save_source_image(raw, req.filename)
    if stored_source:
        result["draft"]["source_image"] = stored_source
        logger.info("[Server] Recipe import stored source image -> %s", stored_source)

    # NOTE (2026-08-28): the AI-driven missing-data search is now a SEPARATE
    # step (/api/recipes/autocomplete) so the frontend can show a visible
    # "AI is searching for missing data..." state while it runs. The import
    # endpoint returns the RAW parsed draft; the frontend then calls the
    # autocomplete endpoint and re-renders with the filled-in data.

    problems = []
    for m in result["draft"].get("models", []):
        if not isinstance(m, dict):
            continue
        if not str(m.get("url") or "").strip():
            problems.append(f"'{m.get('filename')}' ({m.get('type')}): no download URL — paste one from the civitai/HuggingFace page.")
    logger.info("[Server] Recipe import parsed %s: %d resource(s), %d item(s) still need the user's input.",
                req.filename, len(result["draft"].get("models", [])), len(problems))
    return {"ok": True, "draft": result["draft"], "problems": problems, "auto_notes": []}


class RecipeImportOutputRequest(BaseModel):
    """Import a GENERATED output image (from the outputs folder) as a recipe."""
    filename: str = Field(description="The output file's name (e.g. 140500_abc.png)")


@app.post("/api/recipes/import-output")
async def recipes_import_output(req: RecipeImportOutputRequest) -> dict[str, Any]:
    """Import a generated output image as a recipe (viewer "Save as recipe").

    Locates the file in the outputs folder, reads its bytes, and runs the
    EXACT same import pipeline as /api/recipes/import (draft -> autocomplete
    -> confirm), so the user reviews the draft before anything is saved.
    """
    import base64
    from backend.config import OUTPUT_DIR

    matches = [p for p in OUTPUT_DIR.rglob(req.filename) if p.is_file()]
    if not matches:
        raise HTTPException(status_code=404, detail=f"No output file named {req.filename} was found.")
    raw = matches[0].read_bytes()
    logger.info("[Server] Recipe import from output: %s (%.1f KB).", req.filename, len(raw) / 1024)
    return await recipes_import(RecipeImportRequest(
        filename=req.filename,
        data_base64=base64.b64encode(raw).decode("ascii"),
    ))


@app.post("/api/recipes/import-from-url")
async def recipes_import_from_url(req: RecipeImportFromUrlRequest) -> dict[str, Any]:
    """Build an UNSAVED recipe draft from model metadata scraped off a
    civitai.red image page by the TamperMonkey bridge (user mandate 2026-08-28).

    The bridge runs in the user's browser (which passes Cloudflare) and sends
    the model IDs/names it found on the image page. The backend resolves each
    model to a real download URL via the Civitai API (direct ID resolution
    works even when the search API does not surface the model). This is a
    FALLBACK — it never replaces the file-import path; it only fills in what
    the file's own metadata could not provide.
    """
    from backend.civitai import resolve_url

    logger.info("[Server] Recipe import-from-url requested: %s (%d model(s) scraped).",
                req.image_url, len(req.models or []))

    models_out: list[dict[str, Any]] = []
    problems: list[str] = []
    for m in req.models or []:
        if not isinstance(m, dict):
            continue
        name = str(m.get("name") or "").strip()
        filename = str(m.get("filename") or "").strip()
        model_id = str(m.get("model_id") or "").strip()
        version_id = str(m.get("version_id") or "").strip()
        # Resolve by version id first (most precise), then model id.
        resolved = None
        if version_id:
            try:
                resolved = await resolve_url(f"https://civitai.com/models/{model_id}?modelVersionId={version_id}" if model_id else f"https://civitai.com/api/download/models/{version_id}")
            except Exception as exc:
                logger.warning("[Server] Import-from-url resolve version %s failed: %s", version_id, exc)
        if not resolved and model_id:
            try:
                resolved = await resolve_url(f"https://civitai.com/models/{model_id}")
            except Exception as exc:
                logger.warning("[Server] Import-from-url resolve model %s failed: %s", model_id, exc)
        if resolved and resolved.get("ok") and resolved.get("download_url"):
            models_out.append({
                "filename": resolved.get("filename") or filename or name,
                "type": resolved.get("comfy_folder") or "models",
                "url": resolved["download_url"],
                "url_status": "ai_resolved",
                "strength": None,
            })
            logger.info("[Server] Import-from-url resolved '%s' -> %s", name, resolved["download_url"])
        else:
            problems.append(f"'{name or filename}': could not resolve a download link from the image page — paste it manually.")
            models_out.append({
                "filename": filename or name,
                "type": "models",
                "url": "",
                "url_status": "missing",
                "strength": None,
            })

    if not models_out:
        raise HTTPException(status_code=422, detail="The image page did not expose any model resources — try importing the file directly instead.")

    draft = {
        "content_hash": f"url_{abs(hash(req.image_url)) % 10**16:016x}",
        "source_png": req.image_url,
        # ORIGINAL IMAGE URL (user mandate 2026-08-28): keep the civitai.red
        # image page URL on the recipe so the user can always find the source.
        "source_image_url": req.image_url,
        "name": f"civitai-red image {req.image_url.rstrip('/').split('/')[-1]}",
        "workflow": req.workflow or {},
        "custom_nodes": [],
        "models": models_out,
        "settings": {
            "prompt": req.prompt or "",
            "negative_prompt": req.negative_prompt or "",
        },
        # Other metadata badges (cfg/steps/sampler/seed/denoise/scheduler/engine).
        "metadata": req.metadata or {},
    }
    logger.info("[Server] Import-from-url built draft: %d model(s), %d problem(s).", len(models_out), len(problems))
    # Store the draft keyed by its image URL so the dashboard's "Import from
    # link" button can fetch the draft matching the URL the user pasted (the
    # bridge posts to the backend; the app UI reads it back here — NOT via
    # localStorage, which is per-origin and unreadable across origins).
    _url_import_drafts[req.image_url] = draft
    return {"ok": True, "draft": draft, "problems": problems, "auto_notes": []}


@app.get("/api/recipes/import-from-url/list")
async def recipes_import_from_url_list() -> dict[str, Any]:
    """Return ALL recipe drafts received from the TamperMonkey bridge (keyed by
    image URL). The import window's first screen lists these so the user can
    pick which image's metadata to import, alongside the file selector."""
    items = []
    for url, draft in _url_import_drafts.items():
        items.append({
            "image_url": url,
            "name": draft.get("name") or url,
            "model_count": len(draft.get("models") or []),
            "prompt": (draft.get("settings") or {}).get("prompt", ""),
        })
    logger.info("[Server] Import-from-url list: %d draft(s) available.", len(items))
    return {"ok": True, "drafts": items}


class RecipeMergeRequest(BaseModel):
    """Combine a file-imported draft with a script-scraped draft, detecting
    conflicts. The file draft is the source of truth for the graph; the script
    draft is the source of truth for download URLs."""
    file_draft: dict[str, Any] = Field(description="The draft parsed from the downloaded file")
    script_draft: dict[str, Any] = Field(description="The draft scraped from the civitai.red image page")


def _norm_model_name(name: str) -> str:
    """Normalize a model filename for matching: lowercase, strip a directory
    prefix and a known model extension. 'realism_engine_krea2_v3.1.safetensors'
    therefore matches 'Realism Engine Krea2 v3.1.safetensors' and a bare name
    with a path prefix. Extensions are stripped so a file entry named without
    the extension still matches. Returns '' for empty input."""
    name = (name or "").strip().lower()
    if not name:
        return ""
    name = name.replace("\\", "/").split("/")[-1]
    for ext in (".safetensors", ".ckpt", ".pt", ".pth", ".bin", ".gguf"):
        if name.endswith(ext):
            name = name[: -len(ext)]
            break
    return name.strip()


@app.post("/api/recipes/merge")
async def recipes_merge(req: RecipeMergeRequest) -> dict[str, Any]:
    """Merge a file-imported draft with a script-scraped draft (user mandate
    2026-08-28). The merge is SYMMETRIC and NEVER drops the script's data
    (fix 2026-08-28 — the old code started from the file and replaced the
    script draft entirely, losing the URL-bearing models the image page
    provided when the file's own metadata had no links).

    Rules:
      - The FILE draft is the source of truth for the workflow graph (it is
        the exact generation) and for prompt / negative prompt (they come
        from the file's own embedded metadata).
      - The SCRIPT draft is the source of truth for download URLs (the file
        often lacks them) and for the original image page URL
        (source_image_url).
      - Models are matched by NORMALIZED filename (lowercase, directory and
        extension stripped) so the file's 'RealisticSnapshotKrea2.safetensors'
        matches the script's same file even when casing/paths differ.
      - A matched pair with the SAME URL -> single entry, no conflict.
      - A matched pair where only one side has a URL -> keep that URL, no
        conflict (the script URL fills the file's missing link).
      - A matched pair with DIFFERENT URLs -> CONFLICT (model_url); the file's
        URL is kept by default and both are shown for the user to choose.
      - A script-only model (the image page lists it, the file lacks it) ->
        ADD it with its URL (this is the direction the old code got wrong).
      - A file-only model -> keep it with whatever URL it has.
      - Different prompt / negative prompt -> CONFLICT (the file's value is
        kept by default, both are shown for the user to choose).
      - Metadata is merged per-key: file wins per key, and a conflict item is
        emitted for every differing key.
    Returns the merged draft plus a list of conflicts for the UI to resolve."""
    file_draft = req.file_draft or {}
    script_draft = req.script_draft or {}

    merged = dict(file_draft)  # start from the file (source of truth for graph)
    conflicts: list[dict[str, Any]] = []

    # 1. Merge models by NORMALIZED filename.
    def norm(m: dict[str, Any]) -> str:
        return _norm_model_name(str(m.get("filename") or ""))

    file_by = {norm(m): m for m in (file_draft.get("models") or []) if isinstance(m, dict)}
    script_by = {norm(m): m for m in (script_draft.get("models") or []) if isinstance(m, dict)}

    merged_models: list[dict[str, Any]] = []
    handled: set[str] = set()

    # File models first — they define the graph. The script ONLY fills gaps
    # (missing URLs) and flags genuine URL disagreements; it never replaces.
    for fname, fm in file_by.items():
        handled.add(fname)
        sm = script_by.get(fname)
        if sm:
            script_url = str(sm.get("url") or "").strip()
            file_url = str(fm.get("url") or "").strip()
            if file_url and script_url and file_url != script_url:
                # Different URLs for the same model -> user decides.
                conflicts.append({
                    "type": "model_url",
                    "filename": str(fm.get("filename") or ""),
                    "file_url": fm.get("url"),
                    "script_url": sm.get("url"),
                })
            elif not file_url and script_url:
                # The file lacks a link; the script provides one. Fill the gap.
                fm["url"] = script_url
                fm["url_status"] = "ai_resolved"
                fm["script_model_id"] = str(sm.get("model_id") or "")
        merged_models.append(fm)

    # Script-only models: the image page shows a resource the file lacks. ADD
    # it (the old code dropped these, losing the working URLs).
    for sname, sm in script_by.items():
        if sname and sname not in handled:
            handled.add(sname)
            # Keep the script's resolved entry (it carries the download URL and
            # the model/version ids; prefer its real filename when available).
            merged_models.append(sm)
            logger.info("[Server] Recipe merge: script-only model added '%s' -> %s",
                        sm.get("filename"), sm.get("url") or "(no URL)")
    merged["models"] = merged_models

    # 2. Prompt / negative prompt conflicts.
    file_set = file_draft.get("settings") or {}
    script_set = script_draft.get("settings") or {}
    for key, label in (("prompt", "Prompt"), ("negative_prompt", "Negative prompt")):
        file_val = str(file_set.get(key) or "").strip()
        script_val = str(script_set.get(key) or "").strip()
        if file_val and script_val and file_val != script_val:
            conflicts.append({
                "type": key,
                "label": label,
                "file_value": file_set.get(key),
                "script_value": script_set.get(key),
            })
    # Keep the file's prompt/negative (source of truth for the exact generation).

    # 3. Workflow: the file's graph wins (it is the exact generation).
    if not merged.get("workflow") and script_draft.get("workflow"):
        merged["workflow"] = script_draft["workflow"]

    # 4. Metadata: merge per-key, file wins; emit a conflict per differing key.
    file_meta = file_draft.get("metadata") or {}
    script_meta = script_draft.get("metadata") or {}
    merged_meta = dict(file_meta)
    for key, sval in script_meta.items():
        fval = merged_meta.get(key)
        if key not in merged_meta:
            merged_meta[key] = sval
        elif str(fval).strip() != str(sval).strip():
            conflicts.append({
                "type": "metadata",
                "key": key,
                "file_value": fval,
                "script_value": sval,
            })
    if merged_meta:
        merged["metadata"] = merged_meta

    # 5. Keep the original image URL from the script if the file lacks it.
    if not merged.get("source_image_url") and script_draft.get("source_image_url"):
        merged["source_image_url"] = script_draft["source_image_url"]

    logger.info("[Server] Recipe merge: %d file model(s) + %d script model(s) -> %d merged, %d conflict(s).",
                len(file_by), len(script_by), len(merged_models), len(conflicts))
    return {"ok": True, "draft": merged, "conflicts": conflicts}


@app.post("/api/recipes/import-from-url/remove")
async def recipes_import_from_url_remove(req: dict[str, Any]) -> dict[str, Any]:
    """Remove a consumed browser-sent recipe draft (user mandate 2026-08-31).

    When the user clicks "Import" on an "Images sent from the browser" card,
    the draft is consumed — it must disappear from the import window's first
    screen so it does not clutter the UI on the next open. This pops the draft
    keyed by its image URL (exact, then suffix match) from the in-memory store.
    """
    url = str((req or {}).get("url") or "").strip()
    if not url:
        raise HTTPException(status_code=400, detail="A draft image URL is required.")
    norm = url.rstrip("/")
    removed = False
    if norm in _url_import_drafts:
        del _url_import_drafts[norm]
        removed = True
    else:
        for stored_url in list(_url_import_drafts.keys()):
            if stored_url.rstrip("/").endswith(norm) or norm.endswith(stored_url.rstrip("/")):
                del _url_import_drafts[stored_url]
                removed = True
                break
    logger.info("[Server] Import-from-url remove: %s (removed=%s, %d draft(s) remain).",
                url, removed, len(_url_import_drafts))
    return {"ok": True, "removed": removed}


@app.get("/api/recipes/import-from-url/latest")
async def recipes_import_from_url_latest(url: str = "") -> dict[str, Any]:
    """Return the recipe draft built from a civitai.red image-page link (posted
    by the TamperMonkey bridge) that matches the given `url`. The dashboard's
    "Import from link" button passes the URL the user pasted so the metadata is
    matched to the right image. Returns 404 if no matching draft exists."""
    if url:
        # Normalize: strip trailing slash / query so a pasted URL matches the
        # one the bridge sent.
        norm = url.rstrip("/")
        if norm in _url_import_drafts:
            return {"ok": True, "draft": _url_import_drafts[norm], "problems": [], "auto_notes": []}
        # Fall back to a suffix match (e.g. pasted without the full domain).
        for stored_url, draft in _url_import_drafts.items():
            if stored_url.rstrip("/").endswith(norm) or norm.endswith(stored_url.rstrip("/")):
                return {"ok": True, "draft": draft, "problems": [], "auto_notes": []}
        raise HTTPException(status_code=404, detail="No image-page metadata for that URL. Open the image on civitai.red and click the blue 'Send to Dashboard' button first.")
    # No URL given — return the most recent draft (backward compatible).
    if not _url_import_drafts:
        raise HTTPException(status_code=404, detail="No image-page metadata received yet. Open the image on civitai.red and click the blue 'Send to Dashboard' button first.")
    latest = list(_url_import_drafts.values())[-1]
    return {"ok": True, "draft": latest, "problems": [], "auto_notes": []}


@app.post("/api/recipes/autocomplete")
async def recipes_autocomplete(req: RecipeAutocompleteRequest) -> dict[str, Any]:
    """AI-driven missing-data search for a parsed import draft (user mandate 2026-08-28).

    The frontend calls this AFTER parsing an image, so the user sees a visible
    "AI is searching for missing data..." state while it runs. The autocomplete
    fills in missing download URLs and custom-node packs, then the frontend
    re-renders the preview with the completed data BEFORE the user saves.

    USER MANDATE (2026-08-28): the autocomplete ONLY fills fields that are
    MISSING from the file's own metadata — it NEVER overrides or replaces any
    URL/info the file already provides. It only resolves the SPECIFIC models
    already in the recipe (never new models). Read-only — nothing is saved and
    no money is spent.

    Resolution order (high-confidence first, then the AI web search):
      1. The reliable Civitai/HuggingFace API resolver (recipe_autocomplete)
         fills what it can from the model names already in the file.
      2. The OpenRouter AI (autocomplete_recipe) web-searches ONLY the models
         still missing a URL after step 1.
    Both only touch empty url fields, so the file's own data is never changed.
    """
    draft = req.draft or {}

    logger.info("[Server] Recipe auto-completion requested for %d model(s).",
                len((draft or {}).get("models", [])))

    # STEP 1: the reliable Civitai/HF API resolver (this is what "used to work"
    # before the OpenRouter switch — it fills URLs from the model names in the
    # file). It only fills empty URLs, never overrides existing ones.
    notes: list[dict[str, Any]] = []
    try:
        from backend.recipe_autocomplete import autocomplete_draft
        api_result = await autocomplete_draft(draft)
        draft = api_result.get("draft") or draft
        notes.extend(api_result.get("notes") or [])
        logger.info("[Server] API autocomplete resolved %d note(s).", len(api_result.get("notes") or []))
    except Exception as exc:
        logger.warning("[Server] API autocomplete failed (continuing to AI search): %s", exc)

    # --- STEP 2: the OpenRouter AI web-search for the models STILL missing a
    # URL after the API pass. It only sees the remaining empty fields.
    try:
        from backend.assistant import autocomplete_recipe
        ai_result = await autocomplete_recipe(draft)
        draft = ai_result.get("draft") or draft
        notes.extend(ai_result.get("notes") or [])
    except Exception as exc:
        logger.warning("[Server] AI auto-completion FAILED (returning the API-filled draft): %s", exc)

    # Recompute problems ONLY after both passes filled missing links, so only
    # genuinely still-missing models are flagged (fix 2026-08-28).
    problems = []
    for m in draft.get("models", []):
        if not isinstance(m, dict):
            continue
        if not str(m.get("url") or "").strip():
            problems.append(f"'{m.get('filename')}' ({m.get('type')}): no download URL — paste one from the civitai/HuggingFace page.")
    logger.info("[Server] Autocomplete finished: %d note(s), %d item(s) still need the user's input.",
                len(notes), len(problems))
    return {"ok": True, "draft": draft, "problems": problems, "auto_notes": notes}


@app.post("/api/recipes/confirm")
async def recipes_confirm(req: RecipeConfirmRequest) -> dict[str, Any]:
    """Save a user-confirmed draft into the recipe library."""
    from backend.recipe_library import confirm_import

    result = confirm_import(req.draft)
    if not result.get("ok"):
        raise HTTPException(status_code=422, detail=result.get("error") or "Could not save the recipe.")
    # MODEL-KNOWLEDGE ENRICHMENT (user decision 2026-09-23: 'definitely when
    # adding a recipe'): background-enrich the new recipe's Civitai models so
    # the AI knows what they are for from the first snapshot. Non-blocking;
    # failures retry via the startup sweep.
    try:
        asyncio.create_task(enrich_models_for_filenames(
            [str(m.get("filename") or "") for m in (req.draft.get("models") or []) if m.get("filename")]
        ))
    except Exception as exc:
        logger.warning("[Server] Post-import knowledge enrichment could not start: %s", exc)
    # TIERED GHCR (2026-08-27): a new recipe may introduce a tier-2 model not
    # yet baked — mark the family image stale so it is rebuilt at end of session.
    try:
        from backend.image_builder import check_stale
        from backend.recipe_library import load_library
        stale = check_stale(load_library())
        if stale.get("stale"):
            result["image_stale"] = stale["stale"]
    except Exception as exc:
        logger.warning("[Server] Image stale-check after recipe import failed: %s", exc)
    return result


# ------------------------------------------------------- model knowledge enrichment

_ENRICH_LOCK = asyncio.Lock()


async def _enrich_one_model(filename: str) -> bool:
    """Auto-enrich ONE library model's knowledge from Civitai (background).

    USER-APPROVED PLAN (2026-09-23, plans/model_knowledge_plan.md): Civitai
    provides base_model + trigger words + the author's description for free —
    store them so the AI can see WHAT each library model is for. Never
    overwrites existing fields (a fetch cannot clobber user lessons or a
    previous fetch). Returns True when the entry changed.
    """
    from backend.civitai import _get_json, _clean_description, parse_civitai_url
    from backend.recipe_library import (
        enrich_model_knowledge_entry, get_model_entry, load_library, save_library,
    )

    entry = get_model_entry(filename)
    if not entry:
        return False
    url = str(entry.get("url") or "")
    parsed = parse_civitai_url(url)
    if not parsed:
        return False
    try:
        if parsed.get("kind") == "version":
            version = await _get_json(f"/model-versions/{parsed['version_id']}")
            model_id = version.get("modelId") or parsed.get("model_id")
            base_model = str(version.get("baseModel") or "").strip()
            trigger_words = [str(w).strip() for w in (version.get("trainedWords") or []) if str(w).strip()]
        else:
            model_item = await _get_json(f"/models/{parsed['model_id']}")
            versions = model_item.get("modelVersions") or []
            version = versions[0] if versions else {}
            model_id = model_item.get("id") or parsed.get("model_id")
            base_model = str(version.get("baseModel") or "").strip()
            trigger_words = [str(w).strip() for w in (version.get("trainedWords") or []) if str(w).strip()]
        summary = ""
        if model_id:
            try:
                desc = await _get_json(f"/models/{int(model_id)}")
                summary = _clean_description(str(desc.get("description") or ""))
            except Exception as exc:
                logger.info("[Server] Description fetch failed for model %s (%s): %s", model_id, filename, exc)
    except Exception as exc:
        logger.info("[Server] Knowledge enrichment skipped for '%s': %s", filename, exc)
        return False

    data = load_library()
    live_entry = (data.get("models") or {}).get(filename)
    if not isinstance(live_entry, dict):
        return False
    changed = enrich_model_knowledge_entry(
        live_entry, base_model=base_model, trigger_words=trigger_words, civitai_summary=summary,
    )
    if changed:
        save_library(data)
        logger.info("[Server] Knowledge enriched for '%s': base=%s, %d trigger word(s), summary %d char(s).",
                    filename, base_model or "?", len(trigger_words), len(summary))
    return changed


async def _enrich_missing_knowledge_task(max_models: int = 20) -> None:
    """Startup catch-up sweep: enrich library models still missing knowledge.

    Quiet, throttled (1 s between models), capped per launch so a large
    backlog cannot hammer the Civitai API; resumable — whatever does not fit
    this launch is retried next launch. NEVER blocks or crashes startup.
    """
    async with _ENRICH_LOCK:
        try:
            from backend.recipe_library import models_missing_knowledge
            missing = models_missing_knowledge()
        except Exception as exc:
            logger.warning("[Server] Knowledge sweep could not list models: %s", exc)
            return
        if not missing:
            return
        logger.info("[Server] Knowledge sweep: %d model(s) missing auto-knowledge this launch.", len(missing))
        done = 0
        for filename in missing[:max_models]:
            try:
                if await _enrich_one_model(filename):
                    done += 1
            except Exception as exc:
                logger.warning("[Server] Knowledge sweep item '%s' failed: %s", filename, exc)
            await asyncio.sleep(1.0)
        logger.info("[Server] Knowledge sweep finished: %d/%d model(s) enriched.", done, min(len(missing), max_models))


async def enrich_models_for_filenames(filenames: list[str]) -> None:
    """Fire-and-forget enrichment for models just added to the library.

    Called after confirm_import (user decision 2026-09-23: 'definitely when
    adding a recipe') and after add_model resolves a Civitai URL. Failures are
    logged and retried by the next startup sweep.
    """
    try:
        from backend.recipe_library import models_missing_knowledge
        todo = [f for f in filenames if f in models_missing_knowledge()]
        for filename in todo:
            await _enrich_one_model(filename)
            await asyncio.sleep(1.0)
    except Exception as exc:
        logger.warning("[Server] Post-add knowledge enrichment failed (will retry on next launch): %s", exc)


@app.get("/api/recipes/import-folder")
async def recipes_import_folder() -> dict[str, Any]:
    """Resolve the user's civitai-downloads folder path (for the file picker).

    The user stores images to import in a `civitai-downloads` folder in the
    project (user mandate 2026-08-28). This folder is USER-ONLY — the app never
    writes app data to it. The path is returned so the frontend can open the
    file picker there. In frozen (exe) mode the folder is next to the exe.
    """
    import sys as _sys
    from pathlib import Path as _Path

    if getattr(_sys, "frozen", False):
        base = _Path(_sys.executable).resolve().parent
    else:
        base = _Path(__file__).resolve().parent.parent
    folder = base / "civitai-downloads"
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.warning("[Server] Could not create civitai-downloads folder %s: %s", folder, exc)
    logger.info("[Server] Import folder resolved -> %s (exists=%s).", folder, folder.exists())
    return {"ok": True, "path": str(folder)}


_MODEL_FILE_EXTS = (".safetensors", ".ckpt", ".pt", ".pth", ".bin", ".sft", ".gguf")

# Which loader input field loads from which models/ folder.
_LOADER_FIELD_TYPE = {
    "ckpt_name": "checkpoints",
    "unet_name": "diffusion_models",
    "clip_name": "text_encoders",
    "vae_name": "vae",
    "lora_name": "loras",
    "lora": "loras",
}


def _align_graph_loader_names(
    workflow: dict[str, Any],
    queued_models: list[dict[str, Any]],
    active_recipe: dict[str, Any] | None,
) -> list[str]:
    """Make every loader input in the graph point at a file that is queued.

    Safe with ACCUMULATED model rows (user mandate 2026-08-29): the bootstrap
    downloads everything queued, so "the first queued X-type file" is NOT
    necessarily the model THIS graph needs — that first-match injection was the
    root cause of run-2's terrible output (recipe B's UNETLoader got
    overwritten with recipe A's diffusion model). Rules:
      - If the graph's OWN loader filename is queued, LEAVE IT ALONE.
      - Only when it names a file NOT queued, substitute a queued file of the
        matching type, preferring one from the active recipe's model list.
    Returns human-readable substitutions for logging.
    """
    queued_by_type: dict[str, list[str]] = {}
    for _m in queued_models:
        _fn = ((_m.get("filename") or "").strip() or (_m.get("url") or "").rsplit("/", 1)[-1])
        _fn = _fn.replace("\\", "/").rsplit("/", 1)[-1].strip()
        if _fn and _fn.lower().endswith(_MODEL_FILE_EXTS):
            queued_by_type.setdefault((_m.get("type") or "").lower(), []).append(_fn)
    queued_all = {f.lower() for fns in queued_by_type.values() for f in fns}
    recipe_files = {
        (m.get("filename") or "").replace("\\", "/").rsplit("/", 1)[-1].strip().lower()
        for m in (active_recipe.get("models") or [])
        if m.get("filename")
    } if active_recipe else set()

    substituted: list[str] = []
    for _node in workflow.values():
        if not isinstance(_node, dict):
            continue
        _inputs = _node.get("inputs", {}) or {}
        for _field, _mtype in _LOADER_FIELD_TYPE.items():
            _cur = _inputs.get(_field)
            if not isinstance(_cur, str) or not _cur.strip():
                continue
            _base = _cur.replace("\\", "/").rsplit("/", 1)[-1].strip()
            if not _base.lower().endswith(_MODEL_FILE_EXTS):
                continue
            if _base.lower() in queued_all:
                continue  # the graph's own file is on the pod — leave it
            _cands = queued_by_type.get(_mtype, [])
            if not _cands:
                continue
            _choice = next((c for c in _cands if c.lower() in recipe_files), _cands[0])
            _inputs[_field] = _choice
            substituted.append(f"{_field}:['{_base}'->'{_choice}']")
    return substituted


def _validate_workflow_model_set(
    workflow: dict[str, Any],
    queued_models: list[dict[str, Any]],
) -> list[str]:
    """Return the loader inputs in the graph that reference a file NOT queued.

    This is the workflow↔model-set match guarantee (fix 2026-08-31, seen live
    2026-08-30 23:54:31): the AI queued a checkpoint + LoRAs + VAE but selected
    a pre-existing workflow that needed a DIFFERENT diffusion model + text
    encoder, so ComfyUI rejected it with `value_not_in_list` and a paid pod
    minute was burned. Every loader input (ckpt_name/unet_name/clip_name/
    vae_name/lora_name) must resolve to a queued file of the matching type —
    otherwise the graph is doomed before submission. Returns the offending
    "field: 'file' (type)" strings (empty = the graph matches the queue).
    """
    queued_by_type: dict[str, list[str]] = {}
    for _m in queued_models:
        _fn = ((_m.get("filename") or "").strip() or (_m.get("url") or "").rsplit("/", 1)[-1])
        _fn = _fn.replace("\\", "/").rsplit("/", 1)[-1].strip()
        if _fn and _fn.lower().endswith(_MODEL_FILE_EXTS):
            queued_by_type.setdefault((_m.get("type") or "").lower(), []).append(_fn)
    queued_all = {f.lower() for fns in queued_by_type.values() for f in fns}

    problems: list[str] = []
    for _node in workflow.values():
        if not isinstance(_node, dict):
            continue
        _inputs = _node.get("inputs", {}) or {}
        for _field, _mtype in _LOADER_FIELD_TYPE.items():
            _cur = _inputs.get(_field)
            if not isinstance(_cur, str) or not _cur.strip():
                continue
            _base = _cur.replace("\\", "/").rsplit("/", 1)[-1].strip()
            if not _base.lower().endswith(_MODEL_FILE_EXTS):
                continue
            if _base.lower() in queued_all:
                continue
            problems.append(f"{_field}: '{_base}' ({_mtype})")
    return problems


def _graph_model_filenames(graph: dict[str, Any]) -> list[str]:
    """Every model FILENAME the graph actually loads, at any nesting depth.

    Walks all node inputs (including nested widget objects like the rgthree
    "Power Lora Loader" entries, whose lora names sit inside
    {"on": ..., "lora": "Krea2\\<file>.safetensors", "strength": ...} dicts) and
    collects every string that looks like a model file. Used so "Use" queues
    ONLY what the graph references instead of every model attached to the
    recipe (fix 2026-08-29, seen live: an unused 8 GB checkpoint was queued and
    downloaded on every boot).
    """
    found: set[str] = set()

    def _walk(container: Any) -> None:
        if isinstance(container, dict):
            for val in container.values():
                _walk(val)
        elif isinstance(container, list):
            for val in container:
                _walk(val)
        elif isinstance(container, str):
            if container.lower().endswith(_MODEL_FILE_EXTS):
                found.add(container.replace("\\", "/").rsplit("/", 1)[-1].strip())

    for node in (graph or {}).values():
        if isinstance(node, dict):
            _walk(node.get("inputs", {}))
    return sorted(found)


@app.get("/api/recipes")
async def recipes_list() -> dict[str, Any]:
    """The full library (models + workflows + recipes) for the management UI.

    Each recipe is augmented with its resolved custom-node git URLs (from the
    custom-node registry) so the frontend can pre-fill the pod-launch nodes box
    and flag any pack that still needs a URL.
    """
    from backend.custom_node_registry import resolve_custom_nodes, resolve_class_nodes, warm_registry
    from backend.recipe_library import load_library

    await warm_registry()  # the download runs off the server loop; the rest is quick
    lib = load_library()
    workflows = lib.get("workflows", {})
    for recipe in lib.get("recipes", {}).values():
        if not isinstance(recipe, dict):
            continue
        # Resolve the recipe's declared custom-node PACKS (from its custom_nodes
        # list) AND the class_types its workflow GRAPH actually uses (fix
        # 2026-08-27, seen live: 'JWFloatDiv' was in the graph but not in the
        # custom_nodes list, so its pack was never installed). Built-in ComfyUI
        # nodes are skipped inside resolve_class_nodes.
        resolved = resolve_custom_nodes(recipe.get("custom_nodes") or [])
        graph = workflows.get(recipe.get("workflow_id", ""), {}).get("graph", {})
        graph_class_types = sorted({
            str(n.get("class_type", "")) for n in graph.values()
            if isinstance(n, dict) and n.get("class_type")
        })
        class_resolved = resolve_class_nodes(graph_class_types)
        # Merge + dedupe the two URL lists; missing = packs still without a URL.
        urls = list(dict.fromkeys(resolved["urls"] + class_resolved["urls"]))
        missing = list(dict.fromkeys(resolved["missing"] + class_resolved["missing"]))
        recipe["custom_node_urls"] = urls
        recipe["custom_node_missing"] = missing
        # GRAPH-REFERENCED MODELS (fix 2026-08-29): the exact filenames the
        # recipe's graph loads — the frontend queues ONLY these on "Use", so
        # unused models (e.g. an AI-resolved checkpoint the graph never loads)
        # are not downloaded on every boot.
        recipe["graph_model_filenames"] = _graph_model_filenames(graph)
        # SOURCE-IMAGE URL (user mandate 2026-08-28): expose the stored source
        # image so the recipe card/detail can show what the recipe came from.
        if recipe.get("source_image"):
            recipe["source_image_url"] = f"/recipe_sources/{recipe['source_image']}"
    return lib


@app.get("/api/custom-nodes/registry")
async def custom_nodes_registry() -> dict[str, Any]:
    """The pack-name -> git-URL registry (for the management UI)."""
    from backend.custom_node_registry import load_registry

    return {"registry": load_registry()}


@app.post("/api/custom-nodes/registry")
async def custom_nodes_registry_add(req: dict[str, Any]) -> dict[str, Any]:
    """Add/update one pack->URL mapping (user-provided, never invented)."""
    from backend.custom_node_registry import add_registry_entry

    result = add_registry_entry(str(req.get("pack") or ""), str(req.get("url") or ""))
    if not result.get("ok"):
        raise HTTPException(status_code=422, detail=result.get("error") or "Could not add the registry entry.")
    return result


@app.delete("/api/recipes/{recipe_id}")
async def recipes_delete(recipe_id: str) -> dict[str, Any]:
    """Remove one recipe (models/workflows stay — other recipes may use them)."""
    from backend.recipe_library import delete_recipe

    result = delete_recipe(recipe_id)
    if not result.get("ok"):
        raise HTTPException(status_code=404, detail=result.get("error") or "Recipe not found.")
    return result


@app.get("/api/recipes/{recipe_id}")
async def recipes_detail(recipe_id: str) -> dict[str, Any]:
    """Full detail of ONE recipe for the edit panel.

    Includes the workflow graph (so the user can see what the recipe runs) and
    the resolved custom-node git URLs, mirroring the augmentation done by
    GET /api/recipes. This is the read side of the recipe edit flow.
    """
    from backend.custom_node_registry import resolve_custom_nodes, resolve_class_nodes, warm_registry
    from backend.recipe_library import get_recipe_full

    await warm_registry()

    recipe = get_recipe_full(recipe_id)
    if not recipe:
        raise HTTPException(status_code=404, detail=f"Recipe '{recipe_id}' not found.")
    # Resolve the recipe's declared custom-node PACKS AND the class_types its
    # workflow graph actually uses (fix 2026-08-27, seen live: 'JWFloatDiv' was
    # in the graph but not in the custom_nodes list). Built-ins are skipped
    # inside resolve_class_nodes.
    resolved = resolve_custom_nodes(recipe.get("custom_nodes") or [])
    graph = recipe.get("workflow_graph", {})
    graph_class_types = sorted({
        str(n.get("class_type", "")) for n in graph.values()
        if isinstance(n, dict) and n.get("class_type")
    })
    class_resolved = resolve_class_nodes(graph_class_types)
    urls = list(dict.fromkeys(resolved["urls"] + class_resolved["urls"]))
    missing = list(dict.fromkeys(resolved["missing"] + class_resolved["missing"]))
    recipe["custom_node_urls"] = urls
    recipe["custom_node_missing"] = missing
    # GRAPH-REFERENCED MODELS (fix 2026-08-29) — mirrors recipes_list.
    recipe["graph_model_filenames"] = _graph_model_filenames(graph)
    # SOURCE-IMAGE URL (user mandate 2026-08-28): expose the stored source image
    # so the recipe detail/edit view can show what the recipe came from.
    if recipe.get("source_image"):
        recipe["source_image_url"] = f"/recipe_sources/{recipe['source_image']}"
    return recipe


@app.post("/api/recipes/{recipe_id}/update")
async def recipes_update(recipe_id: str, req: RecipeUpdateRequest) -> dict[str, Any]:
    """Edit a saved recipe: rename, change prompt/settings, and/or fill in
    missing download links.

    This is the user's ONLY write path to a saved recipe (the AI has no write
    access to the library — user mandate). Models are merged into the shared
    models collection so a recipe change repairs every recipe that uses that model.
    """
    from backend.recipe_library import update_recipe

    result = update_recipe(
        recipe_id,
        name=req.name,
        prompt=req.prompt,
        negative_prompt=req.negative_prompt,
        settings=req.settings,
        models=req.models,
        personal_notes=req.personal_notes,
    )
    if not result.get("ok"):
        raise HTTPException(status_code=404, detail=result.get("error") or "Recipe not found.")
    # TIERED GHCR (2026-08-27): a recipe edit may add a tier-2 model not yet
    # baked — mark the family image stale so it is rebuilt at end of session.
    try:
        from backend.image_builder import check_stale
        from backend.recipe_library import load_library
        stale = check_stale(load_library())
        if stale.get("stale"):
            result["image_stale"] = stale["stale"]
    except Exception as exc:
        logger.warning("[Server] Image stale-check after recipe update failed: %s", exc)
    return result


class RecipeNotesApplyRequest(BaseModel):
    """One USER-APPROVED find/replace edit to a recipe's personal notes."""
    recipe_id: str = Field(default="", description="The recipe whose notes are edited")
    find: str = Field(default="", description="Text to replace verbatim (empty = append)")
    replace: str = Field(default="", description="The replacement text (user may have edited the AI's proposal)")


@app.post("/api/recipes/notes/apply")
async def recipes_notes_apply(req: RecipeNotesApplyRequest) -> dict[str, Any]:
    """Apply ONE user-approved note edit to a recipe (user mandate 2026-09-23).

    The AI PROPOSES recipe-note edits (e.g. recording a model's purpose the
    user stated in chat) via the edit_recipe_notes action; the frontend shows
    the red/green diff and the user approves. This endpoint is called ONLY by
    that approval flow — it is a user write path, not an AI write path.
    """
    from backend.recipe_library import update_recipe_notes

    logger.info("[Server] User-approved recipe note edit: recipe=%s replace %.60s with %.60s",
                req.recipe_id, req.find, req.replace)
    result = update_recipe_notes(req.recipe_id, req.find, req.replace)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error") or "Recipe note edit rejected.")
    return {"ok": True, "recipe_id": result.get("recipe_id"), "message": "Recipe notes updated."}


class ModelNotesApplyRequest(BaseModel):
    """One USER-APPROVED edit to a MODEL's knowledge record.

    Either a find/replace on a text field (purpose / use_when / strengths /
    weaknesses / comparisons) or a wholesale structured field
    (works_with / conflicts_with / recommended_strength / confidence / source).
    """
    filename: str = Field(default="", description="The model filename whose knowledge is edited")
    field: str = Field(default="", description="Which knowledge field is edited")
    find: str = Field(default="", description="Text to replace verbatim (empty = append; text fields only)")
    replace: str = Field(default="", description="The replacement text (user may have edited the AI's proposal)")
    value: Any = Field(default=None, description="Wholesale value for structured fields (works_with, ...)")


@app.post("/api/models/notes/apply")
async def models_notes_apply(req: ModelNotesApplyRequest) -> dict[str, Any]:
    """Apply ONE user-approved knowledge edit to a MODEL (user-approved plan 2026-09-23).

    The AI PROPOSES model-knowledge edits (e.g. recording what a LoRA does,
    which LoRAs conflict) via the edit_model_notes action; the frontend shows
    the red/green diff and the user approves. This endpoint is called ONLY by
    that approval flow — it is a user write path, not an AI write path.
    """
    from backend.recipe_library import update_model_notes, set_model_knowledge_field

    logger.info("[Server] User-approved model knowledge edit: model=%s field=%s", req.filename, req.field)
    if req.value is not None:
        result = set_model_knowledge_field(req.filename, req.field, req.value)
    else:
        result = update_model_notes(req.filename, req.field, req.find, req.replace)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error") or "Model knowledge edit rejected.")
    return {"ok": True, "filename": result.get("filename"), "message": "Model knowledge updated."}


class RecipeCombosRequest(BaseModel):
    """A prompt/requirements string used to rank library recipes for combos."""
    prompt: str = Field(default="", description="The user's request, used to rank which recipes' context best matches")
    limit: int = Field(default=3, description="How many combinations to build (default 3)")


@app.post("/api/recipes/combos")
async def recipes_combos(req: RecipeCombosRequest) -> dict[str, Any]:
    """Build up to 3 generation combinations sourced ONLY from the recipe
    library (user mandate 2026-08-26: the library is the ONLY source of
    models/LoRAs/settings for the AI — never external browsing).

    The AI calls this (via the propose_combos action) to get the library's
    building blocks ranked against the user's prompt, then composes a fresh
    workflow from them. Returns the combos plus the compact model/workflow
    catalog the AI needs to reason over.
    """
    from backend.recipe_library import propose_combos

    result = propose_combos(prompt=req.prompt, limit=req.limit)
    logger.info("[Server] Recipe combos requested (prompt=%.60s, limit=%d) -> %d combo(s).",
                req.prompt, req.limit, len(result.get("combos", [])))
    return result


class SaveWorkflowRequest(BaseModel):
    """An AI-composed workflow to persist in the library for reuse."""
    name: str = Field(default="", description="A short human-readable name for the workflow")
    graph: dict[str, Any] = Field(description="The API-format workflow graph")
    context: str = Field(default="", description="Plain-English description of the prompt/use-case this workflow was built for")
    custom_nodes: list[str] = Field(default=[], description="Custom node packs the graph requires")


@app.post("/api/workflows/save")
async def save_workflow(req: SaveWorkflowRequest) -> dict[str, Any]:
    """Save an AI-composed workflow into the library's workflows collection.

    User mandate 2026-08-26: whenever the AI composes a fresh workflow, it saves
    it here WITH a context description so it can be studied and reused later.
    Deduped by graph content hash — re-composing the same graph updates the
    existing entry's context instead of duplicating it.
    """
    from backend.recipe_library import save_ai_workflow

    if not req.graph:
        raise HTTPException(status_code=422, detail="The workflow graph is empty — nothing to save.")
    workflow_id = save_ai_workflow(
        name=req.name,
        graph=req.graph,
        context=req.context,
        custom_nodes=req.custom_nodes,
    )
    logger.info("[Server] AI workflow saved: %s (name=%.60s, context=%.80s).",
                workflow_id, req.name or workflow_id, req.context)
    return {"ok": True, "workflow_id": workflow_id}


class BuildWorkflowRequest(BaseModel):
    """Build a fresh workflow from the queued model set (workflow↔model match)."""
    name: str = Field(default="", description="A short human-readable name for the workflow")
    params: dict[str, Any] = Field(default={}, description="Generation params (prompt, steps, cfg, sampler, scheduler, width, height, seed, denoise)")
    context: str = Field(default="", description="Plain-English description of the prompt/use-case this workflow was built for")
    custom_nodes: list[str] = Field(default=[], description="Custom node packs the graph requires")
    session_id: str = ""


@app.post("/api/workflows/build-from-models")
async def build_workflow_from_models(req: BuildWorkflowRequest) -> dict[str, Any]:
    """Build a FRESH workflow from the EXACT queued model files and save it.

    WORKFLOW↔MODEL-SET GUARANTEE (fix 2026-08-31, seen live 2026-08-30
    23:54:31): the AI queued a checkpoint + LoRAs + VAE but selected a
    pre-existing workflow that needed a DIFFERENT diffusion model + text
    encoder, so ComfyUI rejected it with `value_not_in_list`. A graph built
    from the queued filenames can never reference a file that is not on the
    pod, because the bootstrap downloads exactly what is queued. The backend
    picks the right loader per type (CheckpointLoaderSimple / UNETLoader /
    CLIPLoader / VAELoader / LoraLoader chain).
    """
    from backend.recipe_library import build_workflow_from_models as _build, save_ai_workflow

    _bind_pod_request(req.session_id, "POST /api/workflows/build-from-models")
    models = [dict(m) for m in (runpod_manager.state.queued_models or [])]
    if not models:
        raise HTTPException(status_code=422, detail="No models are queued — build a workflow from the queued model set first.")
    params = dict(req.params or {})
    try:
        graph = _build(
            models=models,
            prompt=str(params.get("prompt") or ""),
            negative_prompt=str(params.get("negative_prompt") or ""),
            steps=int(params.get("steps") or 28),
            cfg=float(params.get("cfg") or 7.0),
            sampler=str(params.get("sampler") or "dpmpp_2m"),
            scheduler=str(params.get("scheduler") or "karras"),
            # RESOLUTION ALWAYS FOLLOWS THE MODEL (user mandate 2026-09-20):
            # 0 = let build_workflow_from_models use the SELECTED model's max
            # at 16:9 (Krea-2 -> 2K 2048x1152 since 2026-09-20).
            width=int(params.get("width") or 0),
            height=int(params.get("height") or 0),
            seed=int(params.get("seed") or 0),
            denoise=float(params.get("denoise") or 1.0),
            frames=int(params.get("frames") or 0),
            fps=float(params.get("fps") or 0.0),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    workflow_id = save_ai_workflow(
        name=req.name or "AI-composed from queued models",
        graph=graph,
        context=req.context or "Built from the queued model set so the graph always matches the pod.",
        custom_nodes=req.custom_nodes,
    )
    logger.info("[Server] Workflow built from the queued models: %s (%d node(s)).", workflow_id, len(graph))
    return {"ok": True, "workflow_id": workflow_id}


@app.post("/api/client-log")
async def client_log(payload: dict[str, Any]) -> dict[str, Any]:
    """Write a frontend diagnostic line (e.g. Outputs panel changes) to dashboard.log."""
    msg = str((payload or {}).get("message") or "").strip()
    if msg:
        logger.info("%s", msg)
    return {"ok": True}


@app.get("/api/nano-banana/status")
async def nano_banana_status(force: bool = False) -> dict[str, Any]:
    """Check visible Chrome CDP connection, Gemini sign-in state, and detected model."""
    from backend.nano_banana_browser import get_status

    return await get_status(force=force)


@app.get("/api/nano-banana/settings")
async def nano_banana_get_settings() -> dict[str, Any]:
    """Return local Nano Banana default settings and Antigravity cooldown state."""
    from backend.nano_banana_settings import get_agy_cooldown, load_nano_banana_settings

    return {
        "ok": True,
        "settings": load_nano_banana_settings(),
        "agy_cooldown": get_agy_cooldown(),
    }


@app.post("/api/nano-banana/settings")
async def nano_banana_update_settings(payload: dict[str, Any]) -> dict[str, Any]:
    """Update local Nano Banana default settings."""
    from backend.nano_banana_settings import get_agy_cooldown, save_nano_banana_settings

    saved = save_nano_banana_settings(payload or {})
    return {
        "ok": True,
        "settings": saved,
        "agy_cooldown": get_agy_cooldown(),
    }


@app.post("/api/nano-banana/open")
async def nano_banana_open() -> dict[str, Any]:
    """Ensure visible Gemini window is open on gemini.google.com/app and bring it to front."""
    from backend.nano_banana_browser import open_browser

    return await open_browser()


@app.post("/api/nano-banana/scrape-models")
async def nano_banana_scrape_models() -> dict[str, Any]:
    """Scrape available Gemini Web models + thinking levels via a hidden WebView2 window."""
    from backend.nano_banana_webview import scrape_models

    return await scrape_models()


@app.post("/api/nano-banana/window/{job_id}/show")
async def nano_banana_show_window(job_id: str) -> dict[str, Any]:
    """Show the live WebView2 window for an active Nano Banana job."""
    from backend.nano_banana_browser import show_job_window

    return show_job_window(job_id)


@app.post("/api/nano-banana/generate")
async def nano_banana_generate(payload: dict[str, Any]) -> dict[str, Any]:
    """Generate an image via Gemini Web (Nano Banana) visible-Chrome automation."""
    from backend.nano_banana_browser import generate_image

    data = payload or {}
    prompt = str(data.get("prompt") or "").strip()
    if not prompt:
        return {"ok": False, "path": None, "detected_model": None, "error": "prompt is required"}
    return await generate_image(
        prompt=prompt,
        reference_image=data.get("reference_image"),
        model_mode=data.get("model_mode"),
        new_chat=bool(data.get("new_chat", True)),
        thinking_level=data.get("thinking_level"),
    )


@app.post("/api/nano-banana/retry")
async def nano_banana_retry(payload: dict[str, Any]) -> dict[str, Any]:
    """Retry a failed or completed Nano Banana job with the same batch/slot context."""
    from pathlib import Path
    import inspect
    from backend.nano_banana_browser import get_nano_banana_subagent
    from backend.generation_queue import generation_queue

    data = payload or {}
    prompt = str(data.get("prompt") or "").strip()
    if not prompt:
        return {"ok": False, "error": "prompt is required"}

    user_request = str(data.get("user_request") or "").strip()
    aspect_ratio = str(data.get("aspect_ratio") or "").strip()
    resolution = str(data.get("resolution") or "").strip()
    model = str(data.get("model") or "").strip()
    plan_index = data.get("plan_index")
    batch_id = str(data.get("batch_id") or "").strip()
    previous_conversation_id = str(data.get("previous_conversation_id") or "").strip()
    retry_count = int(data.get("retry_count") or 0) + 1
    queue_job_id = str(data.get("queue_job_id") or "").strip()

    # The retry belongs to the failed job's session; unknown stays unnamed.
    job_sid = next((str(j.get("session_id") or "") for j in generation_queue.list_jobs()
                    if queue_job_id and j.get("job_id") == queue_job_id), "")
    if not job_sid and data.get("session_id"):
        job_sid = _session_for_request(str(data.get("session_id")), "POST /api/nano-banana/retry")
    if job_sid:
        session_ctx.bind(job_sid)

    if queue_job_id:
        await generation_queue.update_external_job(
            queue_job_id,
            status="running",
            error="",
            nb_refused=False,
            nb_retry_count=retry_count,
        )

    loop = asyncio.get_running_loop()
    # The sub-agent's callbacks can come from threads that belong to no chat session.
    nb_ctx = contextvars.copy_context()
    subagent = get_nano_banana_subagent()

    def _on_status(ev: dict[str, Any]) -> None:
        async def _push_status(e: dict[str, Any]) -> None:
            if queue_job_id:
                await generation_queue.update_external_job(
                    queue_job_id,
                    nb_job_id=str(e.get("job_id") or ""),
                    nb_stage=str(e.get("stage") or ""),
                    nb_message=str(e.get("message") or ""),
                    nb_backend=str(e.get("backend") or "antigravity"),
                    nb_conversation_id=str(e.get("conversation_id") or ""),
                )
            await broadcast({
                "type": "nano_banana_job_status",
                "data": {
                    "source": "nano_banana",
                    "batch_id": batch_id,
                    "nb_batch_id": batch_id,
                    "plan_index": plan_index,
                    "nb_plan_index": plan_index,
                    "job_id": str(e.get("job_id") or ""),
                    "conversation_id": str(e.get("conversation_id") or ""),
                    "stage": str(e.get("stage") or ""),
                    "message": str(e.get("message") or ""),
                    "prompt": prompt,
                    "user_request": user_request,
                    "aspect_ratio": aspect_ratio,
                    "resolution": resolution,
                    "model": model,
                    "backend": str(e.get("backend") or "antigravity"),
                    "retry_count": retry_count,
                    "signed_in": e.get("signed_in", True),
                },
            })
        loop.call_soon_threadsafe(lambda e=dict(ev): asyncio.create_task(_push_status(e)), context=nb_ctx.copy())

    def _on_done(ev: dict[str, Any]) -> None:
        saved = [Path(p) for p in (ev.get("files") or ([ev["path"]] if ev.get("path") else [])) if p]

        async def _finish() -> None:
            ev_backend = str(ev.get("backend") or "antigravity")
            conv_id = str(ev.get("conversation_id") or "")
            if queue_job_id:
                await generation_queue.update_external_job(
                    queue_job_id,
                    status="completed",
                    files=[str(p) for p in saved],
                    nb_conversation_id=conv_id,
                    nb_backend=ev_backend,
                )
                nb_job_id = queue_job_id
            else:
                nb_job = generation_queue.record_external_completed_job(
                    files=[str(p) for p in saved],
                    prompt=prompt,
                    label="Nano Banana",
                )
                nb_job_id = nb_job["job_id"]
            _start_warm_new_outputs(saved)
            await broadcast({
                "type": "generation_done",
                "data": {
                    "job_id": nb_job_id,
                    "source": "nano_banana",
                    "prompt_id": f"nano_banana_{int(time.time())}",
                    "files": [str(p) for p in saved],
                    "post_title": "Nano Banana",
                    "job_name": "Nano Banana",
                    "batch_id": batch_id,
                    "nb_batch_id": batch_id,
                    "plan_index": plan_index,
                    "nb_plan_index": plan_index,
                    "conversation_id": conv_id,
                    "prompt": prompt,
                    "user_request": user_request,
                    "aspect_ratio": aspect_ratio,
                    "resolution": resolution,
                    "model": model,
                    "backend": ev_backend,
                    "retry_count": retry_count,
                },
            })

        loop.call_soon_threadsafe(lambda: asyncio.create_task(_finish()), context=nb_ctx.copy())

    def _on_fail(ev: dict[str, Any]) -> None:
        err_msg = str(ev.get("error") or "Nano Banana retry failed")
        async def _push_fail(e: dict[str, Any], em: str) -> None:
            if queue_job_id:
                await generation_queue.update_external_job(
                    queue_job_id,
                    status="failed",
                    error=em,
                    nb_refused=bool(e.get("refused", False)),
                    nb_conversation_id=str(e.get("conversation_id") or ""),
                    nb_backend=str(e.get("backend") or "antigravity"),
                )
            await broadcast({
                "type": "nano_banana_job_failed",
                "data": {
                    "source": "nano_banana",
                    "batch_id": batch_id,
                    "nb_batch_id": batch_id,
                    "plan_index": plan_index,
                    "nb_plan_index": plan_index,
                    "job_id": str(e.get("job_id") or ""),
                    "conversation_id": str(e.get("conversation_id") or ""),
                    "prompt": prompt,
                    "user_request": user_request,
                    "aspect_ratio": aspect_ratio,
                    "resolution": resolution,
                    "model": model,
                    "backend": str(e.get("backend") or "antigravity"),
                    "retry_count": retry_count,
                    "refused": bool(e.get("refused", False)),
                    "error": em,
                },
            })
        loop.call_soon_threadsafe(lambda e=dict(ev), em=err_msg: asyncio.create_task(_push_fail(e, em)), context=nb_ctx.copy())

    sig = inspect.signature(subagent.enqueue).parameters
    kwargs: dict[str, Any] = {
        "prompt": prompt,
        "user_request": user_request,
        "aspect_ratio": aspect_ratio,
        "model": model,
        "plan_index": plan_index,
        "on_image_done": _on_done,
        "on_job_failed": _on_fail,
    }
    if "on_status" in sig:
        kwargs["on_status"] = _on_status
    for k, v in (
        ("batch_id", batch_id),
        ("previous_conversation_id", previous_conversation_id),
        ("retry_count", retry_count),
        ("model_mode", model),
        ("thinking_level", str(data.get("thinking_level") or "")),
        ("resolution", resolution),
    ):
        if k in sig:
            kwargs[k] = v

    new_job_id = subagent.enqueue(**kwargs)
    await broadcast({
        "type": "nano_banana_job_started",
        "data": {
            "source": "nano_banana",
            "batch_id": batch_id,
            "nb_batch_id": batch_id,
            "plan_index": plan_index,
            "nb_plan_index": plan_index,
            "job_id": new_job_id,
            "conversation_id": "",
            "prompt": prompt,
            "user_request": user_request,
            "aspect_ratio": aspect_ratio,
            "resolution": resolution,
            "model": model,
            "backend": "antigravity",
            "retry_count": retry_count,
        },
    })
    return {"ok": True, "job_id": new_job_id, "retry_count": retry_count}


if __name__ == "__main__":
    import uvicorn

    logger.info("[Server] Starting on http://%s:%d/", APP_HOST, APP_PORT)
    # log_config=None: use the root logging config so uvicorn's own lines land
    # in the SAME unified dashboard.log as everything else (no hidden loggers).
    uvicorn.run(app, host=APP_HOST, port=APP_PORT, log_config=None)

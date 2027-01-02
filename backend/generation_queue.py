"""Generation queue — multi-image pod sessions (user mandate 2026-09-21).

The dashboard used to run ONE generation at a time: the /api/generate endpoint
held a single-flight lock and the AI agent's plan ran generate steps one at a
time, each waiting for its own output. This module adds a proper QUEUE so the
user AND the AI agent can enqueue many image generations that run one after
another on the SAME pod session, each with its OWN models, prompt, and
settings.

Design (approved plan: plans/generation_queue_plan.md):

- A GenerationJob carries EVERYTHING one image needs: its own model set
  (type/url/filename), its own params (prompt/steps/cfg/seed/resolution/...),
  an optional recipe_id / pre-built workflow, and an experiment "intent".
- A single asyncio worker is the ONLY consumer of the GPU. It pops the next
  pending job, ensures the pod is up, live-downloads the job's missing models
  (and PREFETCHES the next job's models while the current one generates),
  builds a fresh workflow from the job's own model set, submits it, waits for
  THAT job's exact prompt_id via /history, downloads the outputs, and moves on.
- Per-job failures are ISOLATED: a failed job is marked failed and the worker
  continues with the next job (the AI self-correct loop / user handles it).
- POD LIFECYCLE ($0-idle guarantee): when the queue drains, an AI-started pod
  is auto-terminated. The idle watchdog and the agent's finally block both
  check the queue before terminating (see runpod_manager._idle_watchdog and
  agent_loop._run_agent).

All log lines are prefixed [GenQueue] and written in plain English.
"""
from __future__ import annotations

import asyncio
import contextvars
import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from backend import job_estimates
from backend import session_ctx
from backend.face_identity import normalize_identities


def _job_session_id() -> str:
    """The chat session a new job belongs to. Jobs added from a screen outside any chat
    turn (queue panel, film approval) go to the saved active session."""
    sid = session_ctx.current()
    if not sid:
        from backend.sessions_api import known_session_ids
        sid = known_session_ids()[1]
        logger.warning("[GenQueue] A job was added outside any chat session - it belongs to the active session '%s'.", sid)
    return sid


logger = logging.getLogger("GenQueue")

# AI SELF-CORRECT ON GENERATION FAILURE (user mandate 2026-09-22): the actual
# generation runs HERE, after the agent run that enqueued it has finished — so a
# failure never reached the AI's self-correct loop. On failure the worker now
# hands the error to the AI, applies its fix, and retries the job. Capped so a
# hopeless job cannot loop forever.
MAX_JOB_SELF_CORRECT = 2


class _JobCancelled(Exception):
    """The running job was cancelled: stop working on it. Never a failure."""

# AUTOFIX SETTING (user report 2026-11-28, "Disable autofix"): the self-correct
# loop is OFF by default and the user toggles it in the AI settings menu. The
# choice is persisted next to the exe so it survives a restart.
_AUTOFIX_SETTINGS_FILE = "app_settings.json"


def _load_app_settings() -> dict:
    """Read the persisted app settings dict (next to the exe). A missing or
    corrupt file returns an empty dict so callers fall back to their defaults."""
    try:
        from backend.data_paths import data_file
        import json as _json
        path = data_file(_AUTOFIX_SETTINGS_FILE)
        if path.exists():
            raw = _json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return dict(raw)
    except Exception as exc:
        logger.warning("[GenQueue] Could not read the app settings file: %s", exc)
    return {}


def _save_app_settings(values: dict) -> None:
    """Merge `values` into the persisted app settings dict (best effort). This
    is the ONLY writer — the autofix and fast-boot toggles share the file."""
    try:
        from backend.data_paths import data_file
        import json as _json
        path = data_file(_AUTOFIX_SETTINGS_FILE)
        merged = _load_app_settings()
        merged.update(values)
        path.write_text(_json.dumps(merged, indent=2), encoding="utf-8")
    except Exception as exc:
        logger.warning("[GenQueue] Could not save the app settings file: %s", exc)


def _load_autofix_setting() -> bool:
    """Read the persisted autofix toggle (default OFF)."""
    return bool(_load_app_settings().get("autofix_enabled"))


def _save_autofix_setting(enabled: bool) -> None:
    """Persist the autofix toggle (best effort)."""
    _save_app_settings({"autofix_enabled": bool(enabled)})


# FAST-BOOT SETTING (user-approved design 2026-11-29): Fast Boot Mode gives
# every pod of a generation burst a ~30-60 s boot by mounting a session-scoped
# network volume (filled once by the first pod, deleted on app close / idle
# timeout / startup sweep — so idle cost stays $0.00). Default ON; persisted in
# the SAME app_settings.json so OFF stays OFF across restarts. timeout_min is
# the VOLUME idle timeout (storage-only cleanup — never a pod termination).
def load_fast_boot_setting() -> dict:
    """Read the persisted fast-boot settings: {"enabled": bool, "timeout_min": float}."""
    raw = _load_app_settings()
    try:
        timeout = float(raw.get("fast_boot_timeout_min", 60.0))
    except (TypeError, ValueError):
        timeout = 60.0
    return {"enabled": bool(raw.get("fast_boot_enabled", True)), "timeout_min": max(5.0, timeout)}


def save_fast_boot_setting(enabled: bool, timeout_min: float) -> None:
    """Persist the fast-boot toggle + volume idle timeout (best effort)."""
    _save_app_settings({
        "fast_boot_enabled": bool(enabled),
        "fast_boot_timeout_min": max(5.0, float(timeout_min or 60.0)),
    })


def load_use_vscode_agent_setting() -> bool:
    """Read the persisted 'Use VS Code for Agent' toggle (default OFF)."""
    return bool(_load_app_settings().get("use_vscode_agent", False))


def save_use_vscode_agent_setting(enabled: bool) -> None:
    """Persist the 'Use VS Code for Agent' toggle (best effort)."""
    _save_app_settings({"use_vscode_agent": bool(enabled)})

_WAN_OUTPUT_FPS_ALLOWED = (16, 24, 32, 48)


def load_wan_output_fps_setting() -> int:
    """Read the persisted Wan output frame rate (user decision 2026-12-22): 16 = no interpolation, 24 (default), 32, 48.
    Wan renders 16 fps natively; RIFE raises it. An unknown stored value logs a warning and returns 24."""
    raw = _load_app_settings().get("wan_output_fps", 24)
    try:
        v = int(raw)
    except (TypeError, ValueError):
        v = -1
    if v not in _WAN_OUTPUT_FPS_ALLOWED:
        logger.warning("[VideoSpeed] Stored Wan output fps '%s' is not one of %s - using 24.", raw, list(_WAN_OUTPUT_FPS_ALLOWED))
        return 24
    return v


def save_wan_output_fps_setting(fps: int) -> int:
    """Persist the Wan output fps; unknown values become 24 with a warning. Returns the value stored."""
    try:
        v = int(fps)
    except (TypeError, ValueError):
        v = -1
    if v not in _WAN_OUTPUT_FPS_ALLOWED:
        logger.warning("[VideoSpeed] Wan output fps '%s' is not one of %s - storing 24.", fps, list(_WAN_OUTPUT_FPS_ALLOWED))
        v = 24
    _save_app_settings({"wan_output_fps": v})
    return v


def load_video_face_swap_setting() -> bool:
    """Read the persisted 'Face swap on video frames' toggle (default OFF). Long-form 11."""
    return bool(_load_app_settings().get("video_face_swap", False))


def save_video_face_swap_setting(enabled: bool) -> None:
    """Persist the 'Face swap on video frames' toggle (best effort)."""
    _save_app_settings({"video_face_swap": bool(enabled)})


# PHANTOM-DOWNLOAD REPORT (fix 2026-09-28, seen live 14:08 run): the settle
# guard must never block a job on a stale "active" entry that shows no real
# progress. Each such filename is reported ONCE (not on every 5 s poll) so the
# phantom is diagnosable from the log alone.
_PHANTOM_DL_LOGGED: set[str] = set()


@dataclass
class GenerationJob:
    """One queued image generation — fully self-contained (own models + params)."""

    job_id: str
    source: str = ""                 # "ai" | "user" | "experiment" | "nano_banana"
    status: str = "pending"          # pending|preparing|generating|done|failed|cancelled
    models: list[dict[str, Any]] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)
    recipe_id: str = ""
    workflow: str = ""               # library workflow id ("" = build fresh from models)
    prompt_id: str = ""
    output_files: list[str] = field(default_factory=list)
    error: str = ""
    created_at: float = field(default_factory=time.time)
    started_at: float = 0.0
    finished_at: float = 0.0
    # Measured by ComfyUI for this job's prompt (unix seconds, 0 = unknown). exec_secs is the
    # render time only: no queueing, warm-up or download.
    accepted_at: float = 0.0
    exec_started_at: float = 0.0
    exec_finished_at: float = 0.0
    exec_secs: float = 0.0
    run_id: str = ""                 # agent run that enqueued it (attribution)
    session_id: str = ""             # chat session it belongs to; the worker runs it as that session
    # REFERENCE IMAGE (user request 2026-10-02): the stored filename of a
    # reference picture to start from (img2img). "" = normal text2img.
    reference_image: str = ""
    # FACE REFERENCE (Stage 2, user request 2026-10-02): the stored filename of
    # a picture whose FACE is swapped onto the generated image (ReActor
    # post-process). "" = no face swap.
    face_reference: str = ""
    # FACE IDENTITIES (user request 2026-10-02, "images with other people"):
    # the stored filenames of the REAL PEOPLE to place in the image, in face-slot
    # order — the first picture goes on the first face, the second on the second
    # face, and so on. This is how two specific real people appear together. An
    # empty list = no identities; when it is set it is the ONLY thing that places
    # a real face (the single face_reference above is kept for older callers).
    face_identities: list[str] = field(default_factory=list)
    # CONTROL REFERENCE (Stage 4, user request 2026-10-02): the stored filename
    # of a picture whose POSE the generation follows (Krea-2 pose ControlNet).
    # "" = no pose control.
    control_reference: str = ""
    # AI SELF-CORRECT (user mandate 2026-09-22): how many times the AI has been
    # asked to fix this job after a failure (capped at MAX_JOB_SELF_CORRECT).
    self_correct_attempts: int = 0
    # Nano Banana external-job fields (True 100% Unification).
    nb_backend: str = ""
    nb_stage: str = ""
    nb_message: str = ""
    nb_refused: bool = False
    nb_conversation_id: str = ""
    nb_aspect_ratio: str = ""
    nb_resolution: str = ""
    nb_retry_count: int = 0
    nb_job_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "source": self.source,
            "status": self.status,
            "models": [dict(m) for m in self.models],
            "params": dict(self.params),
            "recipe_id": self.recipe_id,
            "workflow": self.workflow,
            "prompt_id": self.prompt_id,
            "output_files": list(self.output_files),
            "error": self.error,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "accepted_at": self.accepted_at,
            "exec_started_at": self.exec_started_at,
            "exec_finished_at": self.exec_finished_at,
            "exec_secs": self.exec_secs,
            "step_s": job_estimates.step_s_for(self),
            "run_id": self.run_id,
            "session_id": self.session_id,
            "reference_image": self.reference_image,
            "face_reference": self.face_reference,
            "face_identities": list(self.face_identities),
            "control_reference": self.control_reference,
            "self_correct_attempts": self.self_correct_attempts,
            "nb_backend": self.nb_backend,
            "nb_stage": self.nb_stage,
            "nb_message": self.nb_message,
            "nb_refused": self.nb_refused,
            "nb_conversation_id": self.nb_conversation_id,
            "nb_aspect_ratio": self.nb_aspect_ratio,
            "nb_resolution": self.nb_resolution,
            "nb_retry_count": self.nb_retry_count,
            "nb_job_id": self.nb_job_id,
            "progress": job_estimates.snapshot_for(self),
            "output_seconds": job_estimates.output_seconds(self),
        }


def _resolve_still_path(path: str) -> str:
    """The real file for a still path: the path itself when it exists, else where the film code moved it
    (films/<group>/shots/...), else "" (nothing found). Logs which one was used."""
    p = str(path or "")
    if not p:
        return ""
    try:
        if Path(p).is_file():
            return p
        from backend.film_store import find_moved_file, to_rel
        rel = to_rel(p)
        moved = find_moved_file(rel) if rel else None
        if moved and moved.is_file():
            logger.info("[GenQueue] Still %s no longer exists at its old path; found it where the film code moved it: %s.", p, moved)
            return str(moved)
        logger.warning("[GenQueue] Still %s does not exist and the film code has no moved copy of it (looked up %r).", p, rel)
    except Exception as exc:
        logger.warning("[GenQueue] Could not look up a moved copy of still %s (%s).", p, exc)
    return ""


def _set_planned_canvas(job: "GenerationJob") -> None:
    """Set params planned_width / planned_height to the canvas the renderer will use; absent when it cannot be known."""
    job.params.pop("planned_width", None)
    job.params.pop("planned_height", None)
    try:
        from backend.recipe_library import planned_canvas
        canvas = planned_canvas(job.models, job.params, recipe_id=job.recipe_id, workflow=job.workflow,
                                reference_image=job.reference_image)
        if canvas:
            job.params["planned_width"], job.params["planned_height"] = int(canvas[0]), int(canvas[1])
            logger.info("[GenQueue] Job %s planned canvas %dx%d (job asked for %sx%s).", job.job_id, canvas[0], canvas[1],
                        job.params.get("width") or "no width", job.params.get("height") or "no height")
    except Exception as exc:
        logger.warning("[GenQueue] Job %s: planned canvas unknown (%s) - the card shows no shape in advance.", job.job_id, exc)


def _reserve_experiment_ids(job: "GenerationJob", others: list["GenerationJob"]) -> None:
    """Give an experiment job its image ids now (params experiment_image_ids), one per expected output file."""
    p = job.params
    if not str(p.get("experiment_group") or "").strip() or str(p.get("experiment_role") or "").strip().lower() not in ("baseline", "variant", "confirm"):
        p.pop("experiment_image_ids", None)
        return
    try:
        from backend.experiments import reserve_image_ids
        held: set[str] = set()
        for other in others:
            if other is not job and other.status in ("pending", "preparing", "generating"):
                held.update(str(i) for i in (other.params.get("experiment_image_ids") or []))
        try:
            count = min(64, max(1, int(p.get("batch_size") or 1)))
        except (TypeError, ValueError):
            count = 1
        p["experiment_image_ids"] = reserve_image_ids(p.get("experiment_image_ids"), count, held)
        logger.info("[GenQueue] Job %s reserved experiment image id(s) %s.", job.job_id, ",".join(p["experiment_image_ids"]))
    except Exception as exc:
        p.pop("experiment_image_ids", None)
        logger.warning("[GenQueue] Job %s: could not reserve experiment image ids (%s) - they are assigned when the file is saved.", job.job_id, exc)


def augment_job_models(
    models: list[dict[str, Any]] | None,
    params: dict[str, Any] | None,
    *,
    reference_image: str = "",
    face_reference: str = "",
    control_reference: str = "",
    face_identities: Any = None,
    log: bool = True,
) -> list[dict[str, Any]]:
    """A COPY of `models` with what add_job puts on a job on top of its own set (face-swap files, control LoRA, the
    WanH3-with-a-still swap). add_job and the plan card (agent_loop.resolve_plan_models) both use it."""
    job_models = [dict(m) for m in (models or [])]
    # FACE-SWAP MODELS (Stage 2, 2026-10-02): a job with a face reference
    # needs the two ReActor model files on the pod. Add them to the job's
    # model set so _ensure_models live-downloads them on a running pod (and
    # the launch path can size the disk for them).
    _identities = normalize_identities(face_identities)
    if _identities or str(face_reference or "").strip():
        from backend.face_identity import augment_launch_for_identity
        job_models, _ = augment_launch_for_identity(job_models, [])
    # CONTROLNET MODELS (Stage 4, 2026-10-02): a job with a control (pose)
    # reference needs the Krea-2 control LoRA on the pod.
    if str(control_reference or "").strip():
        from backend.control_net import augment_launch_for_control
        job_models, _ = augment_launch_for_control(job_models, [])
    # WANH3 HYBRID WITH A STILL (2026-12-24): a WanH3 job that starts from a still (a given reference picture or auto-first-frame)
    # swaps its Wan T2V pair for the Wan I2V pair and marks the I2V pair "wanh3_still" - the explicit family marker that keeps the
    # job a WanH3 Hybrid everywhere (builder, VRAM floor, pack install, segments) instead of the pseudo-hybrid. The I2V files
    # download live on the pod when the job runs. No still = nothing changes.
    if str(reference_image or "").strip() or (params or {}).get("auto_first_frame"):
        try:
            from backend.recipe_library import wanh3_still_swap_models
            if wanh3_still_swap_models(job_models):
                (logger.info if log else logger.debug)("[GenQueue] WanH3 Hybrid job starts from a still: the Wan T2V pair was swapped for the Wan I2V pair (%d model(s) now) and the job is marked as a WanH3-with-still job.", len(job_models))
        except Exception as _wh_exc:
            logger.warning("[GenQueue] WanH3 still check failed (%s) - the job keeps its model set.", _wh_exc)
    return job_models


_VRAM_SAMPLES: set[asyncio.Task] = set()  # keeps the running samples alive


async def _sample_video_vram(base_url: str, models: list, frames: int, width: int, height: int) -> None:
    """Record the pod's video memory use after a video render (best effort)."""
    try:
        import urllib.request as _ur
        import json as _json
        from backend.runpod_manager import runpod_manager

        def _read() -> dict:
            with _ur.urlopen(f"{base_url}/system_stats", timeout=3.0) as resp:
                return _json.loads(resp.read().decode("utf-8"))

        stats = await asyncio.to_thread(_read)  # off the server loop
        devs = stats.get("devices") or []
        if not devs:
            return
        d0 = devs[0]
        vt = float(d0.get("vram_total") or 0.0)
        vf = float(d0.get("vram_free") or 0.0)
        used_b = (vt - vf) if (vt > 0 and vf >= 0) else float(d0.get("torch_vram_total") or 0.0)
        if used_b <= 0:
            return
        peak_gb = used_b / (1024 ** 3)
        try:
            weights_gb = float(runpod_manager._vram_floor_for_set(models, None, frames=None)[0] or 0.0)
        except Exception:
            weights_gb = 0.0
        mn = " ".join(str(m.get("filename") or "").lower() for m in models if isinstance(m, dict))
        pl = "wanh3" if ("wan" in mn and "minimax" in mn) else ("minimax" if "minimax" in mn else ("wan22" if "wan" in mn else ""))
        from backend import gpu_stats as _gs
        _gs.record_video_vram_sample(pl, peak_gb, weights_gb, frames, width, height)
    except Exception:
        pass


class GenerationQueue:
    """The job list (all sessions) + one worker per session that drains that session's jobs."""

    def __init__(self) -> None:
        self._jobs: list[GenerationJob] = []
        self._lock = asyncio.Lock()
        self._workers: dict[str, asyncio.Task] = {}  # session id -> its worker
        self._correcting: set[str] = set()  # failed jobs the AI is fixing right now (still cancellable)
        self._film_told: set[str] = set()  # cancelled film shots whose film was already told
        self._dl_status_unknown: dict[str, bool] = {}  # per session
        # POD DISK RECLAIM (user mandate 2026-09-21): between jobs, safely
        # delete pod-side model files no pending job needs (default ON; the
        # queue panel has a toggle).
        self.reclaim_enabled = True
        # AUTO-TERMINATE ON DRAIN (user request 2026-09-27, Mods_to_make.md line 9):
        # when the queue drains, an AI-started pod is auto-terminated (default ON;
        # the queue panel has a toggle). Turning it OFF leaves the pod running
        # after the queue is done.
        self.auto_terminate_on_drain = True
        # AUTOFIX / SELF-CORRECT (user report 2026-11-28, "Disable autofix"): when
        # ON, a failed AI job is handed to the model to fix and retried; when OFF
        # (the DEFAULT), a failure just stops. The user switches it in the AI
        # settings menu. Loaded from the persisted settings file below.
        self.autofix_enabled = _load_autofix_setting()
        # FAST BOOT MODE (2026-11-29, user-approved design): default ON; the user
        # toggles it in the AI settings menu; the choice persists next to the exe
        # (app_settings.json) so OFF stays OFF across restarts.
        _fb = load_fast_boot_setting()
        self.fast_boot_enabled = bool(_fb.get("enabled"))
        self.fast_boot_timeout_min = float(_fb.get("timeout_min"))
        # WARMUP (speed fix 2026-09-29, C1): pod ids already warmed (a tiny
        # 1-step generation that preloads the models into VRAM). Once per pod.
        self._warmed_pods: set[str] = set()
        # WARM-POD MODEL CACHE (speed fix 2026-11-24): per pod id, the set of
        # lowercased model FILENAMES already confirmed visible by ComfyUI on
        # that pod. A warm pod with the same model set needs NO download-settle
        # wait and NO fresh visibility re-check between jobs (that re-check
        # measured ~36 s of pure silence on a warm pod, 11-23 run). Keyed by
        # pod id so a NEW pod always starts empty and re-checks. A model file
        # confirmed visible earlier on the SAME pod stays visible (models are
        # never removed from a running pod except by disk reclaim, which only
        # frees files NO pending job needs — this job's own models are always
        # kept).
        self._pod_confirmed_visible: dict[str, set[str]] = {}
        # SCENE STILL GATE (user decision 2026-11-24): after a film's stills
        # render, the FIRST scene video job waits for the user to approve the
        # stills (or a 30 s auto-approve) BEFORE spending time and money on the
        # video render. While it waits the job stays "preparing", so the queue
        # never drains and the pod is never killed — the user must not be forced
        # to relaunch a pod just because the app paused for approval.
        # Both keyed by (session id, scene group): two sessions may use the same group name.
        self._approved_still_groups: set[tuple[str, str]] = set()
        self._still_gate_events: dict[tuple[str, str], asyncio.Event] = {}
        # PER-SESSION TIMING TRACKER (2026-12-15): distinguish first image/video
        # in a pod session (includes initial VRAM load) from extra items (#2+). Per pod id.
        self._pod_media_counts: dict[str, dict[str, int]] = {}

    # ------------------------------------------------------------------ Public API

    async def add_job(
        self,
        *,
        source: str,
        models: list[dict[str, Any]] | None = None,
        params: dict[str, Any] | None = None,
        recipe_id: str = "",
        workflow: str = "",
        run_id: str = "",
        reference_image: str = "",
        face_reference: str = "",
        control_reference: str = "",
        face_identities: list[str] | None = None,
    ) -> GenerationJob:
        """Append a job to its session's queue and make sure that session's worker runs. Returns the job."""
        with session_ctx.use(_job_session_id()) as sid:
            return await self._add_job(
                sid, source=source, models=models, params=params, recipe_id=recipe_id, workflow=workflow,
                run_id=run_id, reference_image=reference_image, face_reference=face_reference,
                control_reference=control_reference, face_identities=face_identities)

    async def _add_job(
        self, sid: str, *, source: str, models, params, recipe_id, workflow, run_id,
        reference_image, face_reference, control_reference, face_identities,
    ) -> GenerationJob:
        job_models = augment_job_models(
            models, params, reference_image=reference_image, face_reference=face_reference,
            control_reference=control_reference, face_identities=face_identities)
        job = GenerationJob(
            job_id=f"qj_{uuid.uuid4().hex[:12]}",
            source=source,
            models=job_models,
            params=dict(params or {}),
            recipe_id=str(recipe_id or ""),
            workflow=str(workflow or ""),
            run_id=str(run_id or ""),
            session_id=sid,
            reference_image=str(reference_image or ""),
            face_reference=str(face_reference or ""),
            control_reference=str(control_reference or ""),
            face_identities=normalize_identities(face_identities),
        )
        # LONG-VIDEO SEGMENTATION (2026-11-24, user mandate): a long H3 video is
        # generated as several short segments that each fit a CHEAPER card (see
        # backend/video_segments). Compute the per-segment frame count ONCE here
        # and remember it on the job params; the launch VRAM floor and the graph
        # builder both read this ONE value, so they can never disagree. Sizes are
        # resolved first so the target card is based on the REAL weights (a 26 GB
        # text encoder must not be estimated at 5 GB). Any failure leaves the
        # clip as a normal one-shot generation.
        try:
            _seg_frames = int(job.params.get("frames") or 0)
        except (TypeError, ValueError):
            _seg_frames = 0
        if _seg_frames > 0 and "_video_segment_frames" not in job.params:
            try:
                from backend.runpod_manager import runpod_manager
                from backend.video_segments import plan_segment_frames
                await runpod_manager._resolve_floor_sizes([job_models])
                _seg_w = int(job.params.get("width") or 0)
                _seg_h = int(job.params.get("height") or 0)
                _seg = plan_segment_frames(job_models, _seg_w, _seg_h, _seg_frames)
                if _seg:
                    job.params["_video_segment_frames"] = int(_seg)
                    # WAN 2.2 long video: the Stable Video Infinity files join this job's downloads (only when it has > 1 piece).
                    from backend.video_segments import add_svi_models_for_job
                    add_svi_models_for_job(job.models, _seg_frames, int(_seg), where="job " + job.job_id)
            except Exception as _seg_exc:
                logger.info(
                    "[GenQueue] Video segmentation planning skipped for %s (%s) — the clip generates in one shot.",
                    job.job_id, _seg_exc,
                )
        # DUPLICATE-JOB GUARD REMOVED (user mandate 2026-09-24, Mods_to_make.md
        # "Now"): the app must NEVER block a generation for reusing a prompt +
        # model set. A duplicate when there should not be one is a failure of
        # the AI agent and its instructions — the remedy is fixing the AI, not
        # an app guard. Every job is enqueued exactly as submitted. (The AI's
        # own "NO DUPLICATE WORK" instruction rules stay; the resource dedupe
        # that avoids downloading the same FILE twice also stays — neither is
        # this guard.)
        # LONG-FORM 12: a scene-film video job is recorded in its film record (and "_film" is removed from params).
        _film_group = ""
        try:
            from backend.film_store import register_job as _film_register
            _film_group = _film_register(job)
        except Exception as _film_exc:
            logger.warning("[Film] Film registration failed for job %s (%s) - it runs anyway.", job.job_id, _film_exc)
        # PLANNED CANVAS (display only, never read by the graph builder): the job card draws the right shape before rendering.
        _set_planned_canvas(job)
        async with self._lock:
            # EXPERIMENT IDS AT QUEUE TIME: reserved under the queue lock, so jobs queued together never share one.
            _reserve_experiment_ids(job, self._jobs)
            # AUTO-CLEAR FINISHED JOBS (user request 2026-10-01): finished
            # (done/failed/cancelled) jobs used to sit in the queue forever, so
            # every new generation started behind stale "done" rows and the user
            # had to click Clear queue by hand. Drop them the moment a new job
            # arrives — the queue then always reads as "the current work".
            before = len(self._jobs)
            # KEEP A WAITING VIDEO'S STILL (user decision 2026-12-20, seen live 13:36: a second request
            # cleared plan 1's finished opening still while its video was still waiting, and the video
            # then failed with "no completed image job"). Automatic clears keep every finished still a
            # pending video needs as its first frame; an explicit "Clear finished" can still drop it.
            # The job being enqueued right now counts too (bug seen 2026-12-22: the still a re-queued
            # film shot needed was cleared just before that shot was added).
            self._jobs.append(job)
            _kept_ids = self._stills_needed_by_pending_videos(sid)
            # A failed job the AI is still fixing is kept, or its retry would be lost.
            self._jobs = [j for j in self._jobs if j.session_id != sid or j.status in ("pending", "preparing", "generating")
                          or j.job_id in _kept_ids or j.job_id in self._correcting]
            cleared = before + 1 - len(self._jobs)
        if cleared:
            logger.info("[GenQueue] Auto-cleared %d finished job(s) before enqueuing %s.", cleared, job.job_id)
        logger.info(
            "[GenQueue] Job %s enqueued (source=%s, %d model(s), prompt=%.60s). Queue now has %d job(s).",
            job.job_id, source, len(job.models), str(job.params.get("prompt") or ""),
            len(self._jobs),
        )
        if _film_group:
            try:
                from backend.film_store import load_film, _emit as _film_emit
                _frec = load_film(_film_group)
                if _frec:
                    await _film_emit(_frec)
            except Exception as _film_exc:
                logger.warning("[Film] Could not announce the film record for %s: %s", _film_group, _film_exc)
        self._ensure_worker(job.session_id)
        # KEEP-WARM CANCEL (2026-12-19): a new generation request arrived —
        # cancel any active Keep-Warm timer and refresh pod activity so the
        # pod stays up for this job.
        try:
            from backend.runpod_manager import runpod_manager
            runpod_manager.cancel_keep_warm("new generation job enqueued")
            runpod_manager.touch_activity()
            if runpod_manager.state.status in ("running", "creating", "starting", "ready") and runpod_manager.state.proxy_base_url:
                asyncio.create_task(self._prefetch_models([job]))
        except Exception as exc:
            logger.warning("[GenQueue] Prefetch-on-add for job %s failed (non-fatal): %s", job.job_id, exc)
        await self._broadcast_queue()
        return job

    def list_jobs(self, session_id: str = "") -> list[dict[str, Any]]:
        """Job dicts of one session, or of every session ("")."""
        return [j.to_dict() for j in self._jobs if not session_id or j.session_id == session_id]

    def record_external_completed_job(
        self,
        *,
        files: list[str],
        prompt: str = "",
        label: str = "Nano Banana",
        source: str = "nano_banana",
    ) -> dict[str, Any]:
        """Record an already-completed external job (e.g. Nano Banana) so it appears in Outputs."""
        now = time.time()
        job = GenerationJob(
            job_id=f"{source}_{int(now * 1000)}",
            source=source,
            status="done",
            params={"prompt": prompt, "job_name": label, "post_title": label},
            output_files=[str(f) for f in files if f],
            session_id=_job_session_id(),
            created_at=now,
            started_at=now,
            finished_at=now,
        )
        self._jobs.append(job)
        if source == "nano_banana":
            from backend.generation_facts import record_api_image
            record_api_image(job.output_files)
        logger.info("[GenQueue] Recorded external completed job %s (%d file(s)).", job.job_id, len(job.output_files))
        return job.to_dict()

    async def add_external_job(
        self,
        *,
        prompt: str = "",
        label: str = "Nano Banana",
        source: str = "nano_banana",
        nb_backend: str = "",
        nb_aspect_ratio: str = "",
        nb_resolution: str = "",
        nb_retry_count: int = 0,
        nb_stage: str = "queued",
        nb_message: str = "Queued",
        params: dict[str, Any] | None = None,
    ) -> GenerationJob:
        """Create a queued external job (e.g. Nano Banana) and broadcast queue_updated."""
        now = time.time()
        job_params = {"prompt": prompt, "job_name": label, "post_title": label}
        if params:
            job_params.update(params)
        job = GenerationJob(
            job_id=f"{source}_{int(now * 1000)}_{uuid.uuid4().hex[:6]}",
            source=source,
            status="queued",
            params=job_params,
            session_id=_job_session_id(),
            created_at=now,
            nb_backend=nb_backend,
            nb_stage=nb_stage,
            nb_message=nb_message,
            nb_aspect_ratio=nb_aspect_ratio,
            nb_resolution=nb_resolution,
            nb_retry_count=nb_retry_count,
        )
        async with self._lock:
            self._jobs.append(job)
        logger.info("[GenQueue] Added external job %s (source=%s).", job.job_id, source)
        await self._broadcast_queue()
        return job

    async def update_external_job(self, queue_job_id: str, **updates: Any) -> GenerationJob | None:
        """Update an external job in place and broadcast queue_updated."""
        if not queue_job_id:
            return None
        target: GenerationJob | None = None
        async with self._lock:
            for j in self._jobs:
                if j.job_id == queue_job_id:
                    target = j
                    break
            if target is None:
                return None
            if "files" in updates:
                files = updates.pop("files") or []
                target.output_files = [str(f) for f in files if f]
            if "status" in updates:
                raw_status = str(updates.pop("status") or "")
                _status_map = {"running": "generating", "completed": "done"}
                new_status = _status_map.get(raw_status, raw_status)
                # A cancelled job stays cancelled when its render reports back late (a user's Retry may restart it).
                if target.status == "cancelled" and (new_status in ("done", "failed")
                                                     or (new_status == "generating" and "nb_retry_count" not in updates)):
                    logger.info("[GenQueue] External job %s is cancelled; its late '%s' report does not change that.",
                                queue_job_id, new_status)
                    new_status = "cancelled"
                target.status = new_status
                now = time.time()
                if new_status == "generating" and not target.started_at:
                    target.started_at = now
                elif new_status in ("done", "failed", "cancelled"):
                    target.finished_at = now
            for k, v in updates.items():
                if hasattr(target, k):
                    setattr(target, k, v)
            if target.source == "nano_banana" and target.status == "done" and target.output_files:
                from backend.generation_facts import record_api_image
                record_api_image(target.output_files, target.created_at, target.started_at)
        await self._broadcast_queue()
        return target

    def has_pending(self, session_id: str = "") -> bool:
        return self.pending_count(session_id) > 0

    def pending_count(self, session_id: str = "") -> int:
        return sum(1 for j in self._jobs
                   if j.status in ("pending", "preparing", "generating") and (not session_id or j.session_id == session_id))

    async def remove_job(self, job_id: str) -> dict[str, Any]:
        """Remove a PENDING job (never a running one)."""
        async with self._lock:
            for i, j in enumerate(self._jobs):
                if j.job_id == job_id:
                    if j.status not in ("pending",):
                        return {"ok": False, "error": f"Job {job_id} is {j.status} — only pending jobs can be removed."}
                    self._jobs.pop(i)
                    logger.info("[GenQueue] Job %s removed from the queue.", job_id)
                    await self._broadcast_queue()
                    return {"ok": True}
        return {"ok": False, "error": f"No job '{job_id}' in the queue."}

    async def cancel_job(self, job_id: str) -> dict[str, Any]:
        """Cancel a pending job, or a RUNNING job (cancel its ComfyUI prompt)."""
        async with self._lock:
            job = next((j for j in self._jobs if j.job_id == job_id), None)
        if not job:
            return {"ok": False, "error": f"No job '{job_id}' in the queue."}
        if job.status == "pending":
            job.status = "cancelled"
            job.finished_at = time.time()
            logger.info("[GenQueue] Job %s (session %s) cancelled while pending.", job_id, job.session_id)
            await self._broadcast_queue()
            return {"ok": True}
        if job.status in ("preparing", "generating") or job.job_id in self._correcting:
            was = job.status
            # Marked FIRST: the worker checks this between its steps and must not overwrite it.
            job.status = "cancelled"
            job.finished_at = time.time()
            logger.info("[GenQueue] Job %s (session %s) cancelled while %s.", job_id, job.session_id, was)
            await self._cancel_on_pod(job)
            await self._broadcast_queue()
            return {"ok": True}
        return {"ok": False, "error": f"Job {job_id} is {job.status} — cannot cancel."}

    async def _cancel_on_pod(self, job: GenerationJob) -> None:
        """Best effort: remove/stop the job's prompt on its own session's pod."""
        if not job.prompt_id:
            return
        try:
            from backend.comfy_client import ComfyClient
            from backend.runpod_manager import runpod_manager
            with session_ctx.use(job.session_id):
                client = ComfyClient(runpod_manager.state.proxy_base_url)
                try:
                    await client.cancel_prompt(job.prompt_id)
                finally:
                    await client.close()
        except Exception as exc:
            logger.warning("[GenQueue] Could not cancel prompt %s on the pod of session %s: %s", job.prompt_id, job.session_id, exc)

    async def cancel_group_pending(self, group: str, reason: str, except_job_id: str = "", session_id: str = "") -> list[int]:
        """Cancel every still-PENDING job of one film (scene group) so it is not run or kept for the
        next pod. Returns the shot numbers (scene_index) that were cancelled. Only one session's film:
        the given one, else that of `except_job_id`."""
        stopped: list[int] = []
        async with self._lock:
            sid = session_id or next((j.session_id for j in self._jobs if except_job_id and j.job_id == except_job_id), "") \
                or session_ctx.current()
            for j in self._jobs:
                if j.job_id == except_job_id or j.status != "pending" or (sid and j.session_id != sid):
                    continue
                if str((j.params or {}).get("scene_group") or "").strip() != group:
                    continue
                j.status = "cancelled"
                j.error = reason
                j.finished_at = time.time()
                try:
                    stopped.append(int((j.params or {}).get("scene_index") or 0))
                except (TypeError, ValueError):
                    pass
                logger.info("[GenQueue] Job %s (film '%s' shot %s) cancelled, not run and not kept for the next pod: %s",
                            j.job_id, group, (j.params or {}).get("scene_index"), reason)
        if stopped:
            await self._broadcast_queue()
        return stopped

    async def cancel_all_pending(self, reason: str = "", session_id: str = "") -> int:
        """Cancel EVERY pending/preparing/generating job (user mandate 2026-09-21) of one session,
        or of every session ("").

        Called when the user MANUALLY terminates the pod: their intent to stop
        billing implies they want the queued work stopped too. Without this, the
        queue worker kept waiting up to 900 s for a new pod after a manual
        termination (seen live 2026-09-21 11:51 run: job qj_aa20ed3401d2 sat
        "waiting for a pod to be launched (status=terminating)"). Returns how
        many jobs were cancelled.
        """
        jobs = [j for j in self._jobs
                if (j.status in ("pending", "preparing", "generating") or j.job_id in self._correcting)
                and (not session_id or j.session_id == session_id)]
        # All marked before the first await, so no worker starts the next one meanwhile.
        running = [j for j in jobs if j.status != "pending" and j.prompt_id]
        for job in jobs:
            job.status = "cancelled"
            job.finished_at = time.time()
        for job in running:
            await self._cancel_on_pod(job)
        if jobs:
            logger.info("[GenQueue] Cancelled %d queued job(s) of %s (%s).", len(jobs),
                        f"session {session_id}" if session_id else "every session", reason or "manual pod termination")
            await self._broadcast_queue()
        return len(jobs)

    def _first_frame_still_for(self, video: "GenerationJob") -> tuple["GenerationJob | None", str]:
        """The finished image job (and its picture path) a video job would take as its first frame:
        the same selection the first-frame step uses (this scene's still for a film, else the newest)."""
        _scene_group = str((video.params or {}).get("scene_group") or "").strip()
        _scene_index = int((video.params or {}).get("scene_index") or 0)
        best_job, best_path, best_ts = None, "", -1.0
        for _other in self._jobs:
            if _other is video or _other.status != "done" or _other.session_id != video.session_id:
                continue
            if _scene_group:
                if str((_other.params or {}).get("scene_group") or "").strip() != _scene_group \
                        or int((_other.params or {}).get("scene_index") or 0) != _scene_index:
                    continue
            for _f in (_other.output_files or []):
                if str(_f).lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                    _ts = float(_other.finished_at or 0.0)
                    if _ts >= best_ts:
                        best_job, best_path, best_ts = _other, str(_f), _ts
                    break
        if best_path and not Path(best_path).is_file():
            _real = _resolve_still_path(best_path)
            if _real:
                best_path = _real
        return best_job, best_path

    def _stills_needed_by_pending_videos(self, session_id: str = "") -> set[str]:
        """Job ids of finished stills that a still-waiting auto-first-frame video depends on.
        Also remembers the still's saved path on the video job (survives even an explicit clear)."""
        keep: set[str] = set()
        for v in self._jobs:
            if v.status not in ("pending", "preparing", "generating") or (session_id and v.session_id != session_id):
                continue
            p = v.params or {}
            if not p.get("auto_first_frame") or v.reference_image:
                continue
            _own = str(p.get("_first_frame_still") or "")
            if _own and Path(_own).is_file():
                # A re-render (draft/final of one film shot) already carries its OWN shot's picture; never swap it for the newest still.
                if getattr(self, "_own_still_logged", None) is None:
                    self._own_still_logged = set()
                if v.job_id not in self._own_still_logged:
                    self._own_still_logged.add(v.job_id)
                    logger.info("[GenQueue] Pending video %s keeps its own saved opening picture %s (not replaced by the newest still).", v.job_id, _own)
                continue
            still, path = self._first_frame_still_for(v)
            if still is not None:
                keep.add(still.job_id)
                v.params["_first_frame_still"] = path
                logger.info("[GenQueue] Kept finished still %s — pending video %s uses it as its first frame (%s).",
                            still.job_id, v.job_id, path)
        return keep

    async def clear_finished(self, session_id: str = "") -> int:
        """Remove done/failed/cancelled jobs (one session's, or all). Returns how many were removed."""
        async with self._lock:
            before = len(self._jobs)
            self._jobs = [j for j in self._jobs if j.status in ("pending", "preparing", "generating")
                          or (session_id and j.session_id != session_id)]
            removed = before - len(self._jobs)
        if removed:
            logger.info("[GenQueue] Cleared %d finished job(s); %d remain.", removed, len(self._jobs))
            await self._broadcast_queue()
        return removed

    async def reorder(self, job_ids: list[str]) -> dict[str, Any]:
        """Set the FIFO order of the listed PENDING jobs; every other job keeps its place."""
        async with self._lock:
            pending_by_id = {j.job_id: j for j in self._jobs if j.status == "pending"}
            if len(set(job_ids)) != len(job_ids) or not set(job_ids) <= set(pending_by_id):
                return {"ok": False, "error": "job_ids must all be pending job ids, each listed once."}
            ordered = [pending_by_id[jid] for jid in job_ids]
            listed, queue_order = set(job_ids), iter(ordered)
            self._jobs = [next(queue_order) if j.job_id in listed else j for j in self._jobs]
        logger.info("[GenQueue] Reordered %d pending job(s).", len(ordered))
        await self._broadcast_queue()
        return {"ok": True}

    # ------------------------------------------------------------------ Scene still gate

    async def approve_still_group(self, group: str, session_id: str = "") -> dict[str, Any]:
        """The user approved this scene group's stills — its video render may proceed."""
        group = str(group or "").strip()
        if not group:
            return {"ok": False, "error": "no scene-group id was given"}
        # The approval click may name no session: take the ones waiting on this group.
        sids = [session_id] if session_id else [
            s for (s, g), ev in self._still_gate_events.items()
            if g == group and not ev.is_set() and (s, g) not in self._approved_still_groups]
        if not sids:  # approved before any gate opened: the sessions that have this film queued
            mine = [j for j in self._jobs if str((j.params or {}).get("scene_group") or "").strip() == group]
            live = [j for j in mine if j.status in ("pending", "preparing", "generating")]
            sids = list(dict.fromkeys(j.session_id for j in (live or mine)))
        for sid in sids or [""]:
            self._approved_still_groups.add((sid, group))
            event = self._still_gate_events.get((sid, group))
            if event:
                event.set()
            logger.info("[GenQueue] Scene group '%s' (session %s) stills APPROVED by the user — the scene video jobs proceed.", group, sid)
            await self._broadcast({"type": "still_gate", "data": {"group": group, "state": "approved", "reason": "user", **({"session_id": sid} if sid else {})}})
        return {"ok": True}

    async def _wait_still_approval(self, group: str, timeout_s: float = 30.0, job: GenerationJob | None = None) -> str:
        """Wait for the user to approve the group's stills, or auto-approve after
        `timeout_s`. Returns 'user' or 'auto'. The pod is never killed while
        waiting: this job stays 'preparing', so the queue never drains and the
        idle watchdog sees pending work."""
        sid = job.session_id if job else session_ctx.current()
        key = (sid, group)
        if key in self._approved_still_groups:
            return "user"
        event = self._still_gate_events.setdefault(key, asyncio.Event())
        logger.info(
            "[GenQueue] Still gate OPEN for scene group '%s' (session %s) — the video render waits for your approval "
            "(auto-approves after %.0f s). The pod is held on purpose while you decide; billing continues.",
            group, sid, timeout_s,
        )
        who = {"session_id": sid} if sid else {}
        await self._broadcast({"type": "still_gate", "data": {"group": group, "state": "waiting", "auto_in_s": timeout_s, **who}})
        deadline = time.time() + timeout_s
        while not event.is_set():
            if job:
                self._check_cancelled(job)
            left = deadline - time.time()
            if left <= 0:
                self._approved_still_groups.add(key)
                logger.info("[GenQueue] Scene group '%s' (session %s) stills AUTO-APPROVED after %.0f s — proceeding to render.", group, sid, timeout_s)
                await self._broadcast({"type": "still_gate", "data": {"group": group, "state": "approved", "reason": "auto", **who}})
                return "auto"
            try:
                await asyncio.wait_for(event.wait(), timeout=min(1.0, left))
            except asyncio.TimeoutError:
                pass
        return "user"

    async def _maybe_join_scene_group(self, job: GenerationJob) -> None:
        """After a scene video job finishes, record it in its film and, when every shot of the film is done,
        join the shot clips (kept, never deleted) into ONE film with the AI's transitions and the plan's grade
        applied once (Long-form 12, backend/film_store.py)."""
        group = str((job.params or {}).get("scene_group") or "").strip()
        if not group or int((job.params or {}).get("frames") or 0) <= 0:
            return
        from backend.film_store import on_job_done as _film_done
        handled = await _film_done(job, [j for j in self._jobs if j.session_id == job.session_id])
        if not handled:
            logger.warning("[Film] Scene group '%s' job %s finished but no film record was found for it - the clip is left as it is (not joined).", group, job.job_id)

    # ------------------------------------------------------------------ Worker

    def _ensure_worker(self, session_id: str) -> None:
        task = self._workers.get(session_id)
        if task is None or task.done():
            # An empty context: the worker must not keep the session of whoever enqueued first.
            self._workers[session_id] = asyncio.create_task(self._worker(session_id), context=contextvars.Context())

    async def _worker(self, session_id: str) -> None:
        """Drain ONE session's jobs, one at a time, then end. Never dies on a job failure."""
        logger.info("[GenQueue] Queue worker started for session %s.", session_id)
        try:
            with session_ctx.use(session_id):
                while True:
                    # No await between "nothing left" and leaving _workers (finally), so a job added now is never stranded.
                    job = self._next_pending(session_id)
                    if job is None:
                        break
                    if not await self._run_job(job):
                        continue
                    # After each job, if this session has nothing left, announce it and let the
                    # pod-lifecycle logic decide (AI-started pod auto-terminates).
                    if not self.has_pending(session_id):
                        await self._broadcast({"type": "queue_drained", "data": {"session_id": session_id, "jobs": self.list_jobs(session_id)}})
                        if not self.has_pending(session_id):   # a job may have been added during the broadcast
                            await self._maybe_auto_terminate()
        finally:
            if self._workers.get(session_id) is asyncio.current_task():
                del self._workers[session_id]
        logger.info("[GenQueue] Queue worker of session %s finished (nothing left).", session_id)

    async def stop_workers(self, timeout: float = 5.0) -> None:
        """Shutdown only: cancel every session's worker and wait at most `timeout` in total."""
        tasks = [t for t in self._workers.values() if not t.done()]
        self._workers.clear()
        for task in tasks:
            task.cancel()
        if tasks:
            _, late = await asyncio.wait(tasks, timeout=timeout)
            if late:
                logger.warning("[GenQueue] %d of %d queue worker(s) did not stop within %.0f s.", len(late), len(tasks), timeout)

    def unfinished_count(self, session_id: str) -> int:
        """Jobs of one session that deleting it would stop (queued external and being-fixed ones too)."""
        return sum(1 for j in self._jobs if j.session_id == session_id and j.status != "cancelled"
                   and (j.status in ("pending", "preparing", "generating", "queued") or j.job_id in self._correcting))

    async def stop_session(self, session_id: str, reason: str) -> int:
        """Cancel one session's jobs and stop its worker. The pod is the caller's business."""
        if not session_id:
            return 0
        task = self._workers.pop(session_id, None)
        # Film shots being worked on now: the cancelled worker can no longer tell their film.
        shots = [j for j in self._jobs if j.session_id == session_id
                 and (j.status in ("preparing", "generating") or j.job_id in self._correcting)
                 and str((j.params or {}).get("scene_group") or "").strip()]
        if task:
            task.cancel()  # before any await: a stopping worker must not drain and park the pod
        waiting = [j for j in self._jobs if j.session_id == session_id and j.status == "queued"]
        for job in waiting:  # external jobs not started yet
            job.status = "cancelled"
            job.finished_at = time.time()
        count = await self.cancel_all_pending(reason, session_id) + len(waiting)
        if waiting:
            await self._broadcast_queue()
        if task:
            await asyncio.wait({task}, timeout=5.0)
        for job in shots:
            if job.job_id not in self._film_told:
                self._film_told.add(job.job_id)
                from backend.film_store import on_job_failed as _film_failed
                await _film_failed(job, job.error or "Cancelled - this render was stopped on purpose (not a failure).")
        logger.info("[GenQueue] Session %s stopped: %d job(s) cancelled (%s).", session_id, count, reason)
        return count

    @staticmethod
    def _check_cancelled(job: GenerationJob) -> None:
        if job.status == "cancelled":
            raise _JobCancelled(job.job_id)

    def _check_cancelled_id(self, job_id: str) -> None:
        for job in self._jobs:
            if job.job_id == job_id:
                self._check_cancelled(job)

    async def _finish_cancelled(self, job: GenerationJob) -> None:
        job.status = "cancelled"
        job.finished_at = job.finished_at or time.time()
        logger.info("[GenQueue] Job %s (session %s) stopped because it was cancelled.", job.job_id, job.session_id)
        if str((job.params or {}).get("scene_group") or "").strip():
            self._film_told.add(job.job_id)
            from backend.film_store import on_job_failed as _film_failed
            await _film_failed(job, job.error or "Cancelled - this render was stopped on purpose (not a failure).")
        await self._broadcast_queue()

    async def _run_job(self, job: GenerationJob) -> bool:
        """One job with its failure handling. False = skip the drain check (pod shut down on purpose, or retrying)."""
        try:
            if str((job.params or {}).get("scene_group") or "").strip():
                from backend.film_store import on_job_start as _film_start
                await _film_start(job)
            await self._process_job(job)
            try:
                await self._maybe_join_scene_group(job)
            except Exception as exc:
                logger.warning("[GenQueue] Scene-film join check failed: %s", exc)
        except asyncio.CancelledError:
            raise
        except _JobCancelled:
            await self._finish_cancelled(job)
        except Exception as exc:
            if job.status == "cancelled":
                logger.info("[GenQueue] Job %s raised after being cancelled (%s) - it stays cancelled.", job.job_id, exc)
                await self._finish_cancelled(job)
                return True
            # DELIBERATE STOP (user report 2026-11-28, "Auto fix inappropriately"):
            # a pod terminated ON PURPOSE during this job (the user's Terminate
            # button, the boot-failure Retry button, the exit failsafe, the idle
            # watchdog) must NOT be treated as a generation failure — mark the job
            # cancelled and skip the AI self-correct entirely.
            from backend.runpod_manager import runpod_manager as _rpm
            if getattr(_rpm, "_last_terminate_ts", 0.0) >= (job.started_at or 0.0):
                job.status = "cancelled"
                job.error = "Cancelled - the pod was shut down on purpose, so this render was stopped (not a failure)."
                job.finished_at = time.time()
                logger.info(
                    "[GenQueue] Job %s stopped because the pod was terminated on purpose — marked cancelled; the AI self-correct was skipped.",
                    job.job_id,
                )
                if str((job.params or {}).get("scene_group") or "").strip():
                    from backend.film_store import on_job_failed as _film_failed
                    await _film_failed(job, job.error)
                await self._broadcast_queue()
                return False
            job.status = "failed"
            job.error = str(exc)
            job.finished_at = time.time()
            logger.error("[GenQueue] Job %s FAILED: %s", job.job_id, exc)
            # Record the error for the assistant snapshot too.
            try:
                from backend.assistant import set_last_generation_error
                set_last_generation_error(f"Queued generation {job.job_id} failed: {exc}")
            except Exception:
                pass
            # AI SELF-CORRECT (user mandate 2026-09-22): the generation runs
            # HERE, after the agent run that enqueued it has finished — so a
            # failure never reached the AI's self-correct loop. Hand it to
            # the AI, apply its fix, and RETRY the job (capped).
            if self.autofix_enabled and job.source == "ai" and job.self_correct_attempts < MAX_JOB_SELF_CORRECT:
                job.self_correct_attempts += 1
                self._correcting.add(job.job_id)
                try:
                    from backend.agent_loop import self_correct_generation_failure
                    logger.info(
                        "[GenQueue] Job %s failed — asking the AI to fix it (attempt %d/%d).",
                        job.job_id, job.self_correct_attempts, MAX_JOB_SELF_CORRECT,
                    )
                    await self._broadcast({"type": "generation_self_correct", "data": {
                        "job_id": job.job_id, "error": str(exc), "phase": "asking",
                    }})
                    fix = await self_correct_generation_failure(job.to_dict(), str(exc))
                    self._check_cancelled(job)
                    if fix.get("ok"):
                        if fix.get("models"):
                            job.models = [dict(m) for m in fix["models"]]
                        if fix.get("workflow"):
                            job.workflow = str(fix["workflow"])
                        job.status = "pending"
                        job.error = ""
                        job.prompt_id = ""
                        job.finished_at = 0.0
                        self._clear_exec_times(job)
                        logger.info(
                            "[GenQueue] Job %s AI self-correct applied (%d fix action(s)) — retrying.",
                            job.job_id, len(fix.get("actions") or []),
                        )
                        await self._broadcast({"type": "generation_self_correct", "data": {
                            "job_id": job.job_id, "phase": "retrying",
                            "reply": fix.get("reply") or "",
                            "actions": [
                                str((a.get("action") or {}).get("type") or "?")
                                for a in (fix.get("actions") or [])
                            ],
                        }})
                        await self._broadcast_queue()
                        self._ensure_worker(job.session_id)  # back to pending: a worker must be live
                        return False
                    logger.warning(
                        "[GenQueue] Job %s AI self-correct produced no usable fix (%s) — leaving it failed.",
                        job.job_id, fix.get("error") or fix.get("reply") or "no actions",
                    )
                    await self._broadcast({"type": "generation_self_correct", "data": {
                        "job_id": job.job_id, "phase": "gave_up",
                        "reply": fix.get("reply") or "", "error": fix.get("error") or "",
                    }})
                except _JobCancelled:
                    pass
                except Exception as sce:
                    logger.warning("[GenQueue] Job %s AI self-correct crashed: %s", job.job_id, sce)
                finally:
                    self._correcting.discard(job.job_id)
            if job.status == "cancelled":
                await self._finish_cancelled(job)
                return True
            if str((job.params or {}).get("scene_group") or "").strip():
                from backend.film_store import on_job_failed as _film_failed
                await _film_failed(job, job.error)
            await self._broadcast_queue()
        return True

    @staticmethod
    def _clear_exec_times(job: GenerationJob) -> None:
        job.accepted_at = job.exec_started_at = job.exec_finished_at = job.exec_secs = 0.0

    @staticmethod
    def _apply_exec_times(job: GenerationJob) -> bool:
        """Copy ComfyUI's measured times for the job's prompt onto the job; True when they changed."""
        if not job.prompt_id:
            return False
        from backend.comfy_client import get_prompt_times
        changed = False
        for key, value in get_prompt_times(job.prompt_id).items():
            if value and getattr(job, key) != value:
                setattr(job, key, value)
                changed = True
        return changed

    def _on_prompt_times(self, prompt_id: str) -> None:
        """The running job's prompt was accepted, started or finished: tell the dashboard at once."""
        for job in self._jobs:
            if job.prompt_id == prompt_id and job.status in ("preparing", "generating"):
                if self._apply_exec_times(job):
                    self._times_task = asyncio.create_task(self._broadcast_queue())

    def _next_pending(self, session_id: str) -> GenerationJob | None:
        for j in self._jobs:
            if j.session_id == session_id and j.status == "pending" and j.source != "nano_banana":
                return j
        return None

    async def _process_job(self, job: GenerationJob) -> None:
        """Run ONE job end-to-end. Raises on failure (the worker isolates it)."""
        from backend.runpod_manager import runpod_manager
        from backend.main import (
            GenerateRequest,
            generate as generate_endpoint,
            wait_for_generation,
            _relay_boot_progress,
            _relay_boot_stage,
            _relay_pod_ready,
        )

        self._check_cancelled(job)
        job.status = "preparing"
        job.started_at = time.time()
        self._clear_exec_times(job)
        await self._broadcast_queue()
        logger.info("[GenQueue] Job %s starting (source=%s, prompt=%.60s).", job.job_id, job.source, str(job.params.get("prompt") or ""))

        # 1) ENSURE A POD IS RUNNING (the AI/user launches it; the worker waits).
        # QUEUE PERSISTS ACROSS TERMINATION (user mandate 2026-09-23): the old
        # 900 s wait FAILED the job when no pod appeared — but the user's new
        # mandate is that a pod termination must NOT kill the queue; the jobs
        # pick up where they left off the moment a new pod is running. The
        # worker now waits INDEFINITELY (no pod = $0.00 idle cost, so waiting
        # is free). A heartbeat every 5 min keeps the wait diagnosable.
        while True:
            if runpod_manager.state.status not in ("running", "creating", "starting", "ready"):
                logger.info(
                    "[GenQueue] Job %s waiting for a pod to be launched (status=%s) — the queue persists across terminations and will resume the moment a pod is up.",
                    job.job_id, runpod_manager.state.status,
                )
                waited = 0.0
                while runpod_manager.state.status not in ("running", "creating", "starting", "ready"):
                    await asyncio.sleep(5)
                    self._check_cancelled(job)
                    waited += 5.0
                    if waited % 300.0 == 0.0:
                        logger.info(
                            "[GenQueue] Job %s still waiting for a pod (%.0f min so far, status=%s) — $0.00 idle cost while waiting.",
                            job.job_id, waited / 60.0, runpod_manager.state.status,
                        )
            # Wait for create_pod() to finish creating the pod and assigning its
            # proxy URL before calling wait_until_comfy_ready() (prevents a race
            # when a job is queued BEFORE launch_pod starts creating the template).
            if runpod_manager.state.status == "creating" and not runpod_manager.state.proxy_base_url:
                logger.info("[GenQueue] Job %s waiting for pod creation to finish before readiness check.", job.job_id)
                while runpod_manager.state.status == "creating" and not runpod_manager.state.proxy_base_url:
                    await asyncio.sleep(1.0)
                    self._check_cancelled(job)
            self._check_cancelled(job)
            if runpod_manager.state.status in ("running", "starting", "ready") or runpod_manager.state.proxy_base_url:
                break
            await asyncio.sleep(2.0)
        self._check_cancelled(job)

        # 2) WAIT FOR COMFYUI READY (with the boot-progress relay so the stall
        #    popup + Live Progress panel work exactly like the pod-start path).
        if not runpod_manager.state.comfy_ready:
            # BOOT BUDGET (fix 2026-09-21, seen live 18:39 run): the old hard
            # 900 s cap killed a healthy pod mid-download of a 24 GiB model.
            # wait_until_comfy_ready computes its own dynamic budget from the
            # queued download size; pass a generous cap so the dynamic budget
            # (not a fixed 15 min) decides when to give up.
            # UI MERGE (user mandate 2026-09-24, Mods_to_make.md "Now" line 3):
            # on_boot drives the four boot lights while the job waits for a
            # booting pod, and the guarded pod-ready broadcast fires the same
            # "Pod is ready" toast the manual Launch Pod path shows.
            ready = await runpod_manager.wait_until_comfy_ready(timeout=1800.0, on_boot=_relay_boot_stage, on_progress=_relay_boot_progress)
            if not ready:
                raise RuntimeError("ComfyUI did not become ready in time — job cancelled.")
            await _relay_pod_ready(True)
        self._check_cancelled(job)

        # 2c-0) CARD-SIZED PIECES (user mandate 2026-11-24): the launch estimate
        #      sizes pieces for the CHEAPEST card that holds the weights. Once the
        #      pod is actually running, re-plan the pieces for the REAL card so a
        #      bigger card buys FEWER joins and a small one never over-asks. The
        #      value written here is the one the graph builder splits with.
        if int(job.params.get("frames") or 0) > 0:
            try:
                _label_now = runpod_manager.state.gpu_label or ""
                _card_match = re.search(r"(\d+(?:\.\d+)?)\s*GB", _label_now)
                _card_gb = float(_card_match.group(1)) if _card_match else 0.0
                if _card_gb > 0:
                    from backend.video_segments import grid_snap_up, plan_segment_frames as _plan_for_card
                    await runpod_manager._resolve_floor_sizes([job.models])
                    _job_frames = int(job.params.get("frames") or 0)
                    _job_w = int(job.params.get("width") or 0)
                    _job_h = int(job.params.get("height") or 0)
                    _planned = int(job.params.get("_video_segment_frames") or 0)
                    _actual = _plan_for_card(job.models, _job_w, _job_h, _job_frames, card_vram_gb=_card_gb)
                    if _actual:
                        from backend.recipe_library import _chain_carry, _chain_piece_count, _detect_video_family, wan_a14b_is_14b, wan_chain_overlap, wan_chain_lengths, models_have_wanh3_still
                        _core_fn = [str(m.get("filename") or "") for m in job.models
                                    if (m.get("type") or "").lower() in ("diffusion_models", "checkpoints", "models") and not m.get("svi_extra")]
                        _wh_still = models_have_wanh3_still(job.models)
                        if _core_fn and _detect_video_family(_core_fn, wanh3_still=_wh_still) == "wan22":
                            # Wan 2.2: 4k+1 grid, overlap 9 (SVI, 14B) or 1 (plain last frame).
                            from backend.video_segments import wan_snap_up, add_svi_models_for_job
                            _snap = wan_snap_up(_job_frames)
                            _is14 = wan_a14b_is_14b(_core_fn)
                            if _actual != _planned:
                                add_svi_models_for_job(job.models, _job_frames, int(_actual), where="job " + job.job_id)
                            _ov = wan_chain_overlap(_is14, any(m.get("svi_extra") for m in job.models))
                            _n_new = len(wan_chain_lengths(_snap, _actual, _ov)) if _actual < _snap else 1
                            _n_old = len(wan_chain_lengths(_snap, _planned, _ov)) if (_planned and _planned < _snap) else 1
                        else:
                            _snap = grid_snap_up(_job_frames)
                            if _core_fn and _detect_video_family(_core_fn, wanh3_still=_wh_still) in ("wani2vh3", "wanh3") and _actual != _planned:
                                # PSEUDO-HYBRID (Long-form 15) and WanH3 pieces 2+: the extra Wan files (SVI / I2V pair + interpolation) are needed when the film has more than one piece.
                                from backend.video_segments import add_svi_models_for_job
                                add_svi_models_for_job(job.models, _job_frames, int(_actual), where="job " + job.job_id)
                            # Pieces overlap by the carried frames (Long-form 14), so each later piece adds seg - carry new frames.
                            _n_new = _chain_piece_count(_snap, _actual, _chain_carry(_actual))
                            _n_old = _chain_piece_count(_snap, _planned, _chain_carry(_planned)) if _planned else _n_new
                        if _actual != _planned:
                            job.params["_video_segment_frames"] = int(_actual)
                            logger.info(
                                "[GenQueue] Job %s: the RUNNING %s allows %d-frame pieces (launch estimate was %d) — "
                                "%d piece(s), %d join(s) instead of %d join(s).",
                                job.job_id, _label_now, _actual, _planned, _n_new, max(0, _n_new - 1), max(0, _n_old - 1),
                            )
                        else:
                            logger.info(
                                "[GenQueue] Job %s: the RUNNING %s keeps %d-frame pieces (%d piece(s), %d join(s)).",
                                job.job_id, _label_now, _actual, _n_new, max(0, _n_new - 1),
                            )
            except Exception as exc:
                logger.info("[GenQueue] Card-sized piece planning skipped (%s) — the launch estimate stays.", exc)

        # 2c) VRAM PRE-FLIGHT WARNING (user decision 2026-10-01): the GPU was
        #     picked at launch for the LAUNCH-TIME model set. A later job on a
        #     REUSED pod can need MORE VRAM than the running GPU has (a bigger
        #     diffusion model, or a larger canvas) — ComfyUI would then run out
        #     of memory or offload heavily. Warn LOUDLY (log + UI) and let the
        #     user decide; NEVER auto-kill (the stall-threshold rule owns every
        #     early kill — AGENTS.md 5a).
        try:
            from backend.runpod_manager import _vram_floor_for_set
            _res = None
            _w = job.params.get("width")
            _h = job.params.get("height")
            if _w and _h:
                _res = (int(_w), int(_h))
            # SEGMENT-AWARE (seen live 2026-11-24): a long clip runs as N
            # chained segments, so the peak sampler working set is ONE
            # segment's frame count, not the whole clip's. Judging 720 frames as
            # one pass made a 6x124-frame job look like 55.6 GB on a 48 GB card.
            try:
                _fr = int(job.params.get("_video_segment_frames") or 0)
            except (TypeError, ValueError):
                _fr = 0
            if _fr <= 0:
                try:
                    _fr = int(job.params.get("frames") or 0) or None
                except (TypeError, ValueError):
                    _fr = None
            try:
                # REAL SIZES FIRST (fix 2026-11-23): the running-GPU warning must
                # not under-state a video job — a 26 GB H3 text encoder estimated
                # at the 5 GB default would hide an imminent OOM.
                await runpod_manager._resolve_floor_sizes([job.models])
            except Exception:
                pass
            _min_vram, _concurrent, _bump = _vram_floor_for_set(job.models, resolution=_res, frames=_fr)
            _label = runpod_manager.state.gpu_label or ""
            _m = re.search(r"(\d+(?:\.\d+)?)\s*GB", _label)
            _gpu_vram = float(_m.group(1)) if _m else 0.0
            if _gpu_vram > 0 and _min_vram > _gpu_vram:
                logger.warning(
                    "[GenQueue] Job %s needs ~%.1f GB of VRAM but the running GPU (%s) has only %.0f GB — "
                    "ComfyUI may run out of memory or slow down heavily. NOT killing anything; trim the model set or relaunch on a bigger GPU.",
                    job.job_id, _min_vram, _label or runpod_manager.state.gpu_id or "?", _gpu_vram,
                )
                await self._broadcast({"type": "vram_warning", "data": {
                    "job_id": job.job_id,
                    "needed_gb": round(_min_vram, 1),
                    "gpu_vram_gb": _gpu_vram,
                    "gpu_label": _label or runpod_manager.state.gpu_id or "",
                }})
        except Exception as exc:
            logger.debug("[GenQueue] VRAM pre-flight check skipped: %s", exc)

        # 2b) WARMUP (speed fix 2026-09-29, C1): ComfyUI loads the diffusion
        #     model + text encoder into VRAM on the FIRST execution (~14 s, seen
        #     live 22:29 run). Submit a tiny 1-step 64x64 warmup with the SAME
        #     models NOW so that load overlaps the model-visibility check + the
        #     real workflow build/submit instead of blocking the real generation.
        #     Fire-and-forget; once per pod (a warm pod needs no re-warm).
        _pod_key = runpod_manager.state.pod_id or ""
        if _pod_key and _pod_key not in self._warmed_pods:
            self._warmed_pods.add(_pod_key)
            asyncio.create_task(self._warmup_pod(job))

        # 3) PREFETCH ALL pending jobs' models while THIS job generates (user
        #    mandate 2026-09-21: every queued image's models download as early
        #    as possible so the download time overlaps generation instead of
        #    being serialized). Fire-and-forget; each job's own _ensure_models
        #    retries anything that fails.
        pending_others = await self._pending_jobs_except(job)
        if pending_others:
            asyncio.create_task(self._prefetch_models(pending_others))

        # 4) ENSURE THIS JOB'S MODELS are on the pod (live-download + wait).
        await self._ensure_models(job)
        self._check_cancelled(job)

        # 4a) SCENE STILLS 2+ ARE IMAGE-TO-IMAGE FROM SCENE 1 (user decision
        #     2026-11-24): a still for scene k>1 carries
        #     "reference_from_scene": 1, so the two women stay the SAME across
        #     every hard cut. At run time resolve scene 1's finished still and set
        #     it as this image job's img2img reference.
        _ref_scene = int(job.params.get("reference_from_scene") or 0)
        if _ref_scene > 0 and not job.reference_image:
            _ref_group = str(job.params.get("scene_group") or "").strip()
            _ref_found = ""
            for _other in self._jobs:
                if _other is job or _other.status != "done" or _other.session_id != job.session_id:
                    continue
                if _ref_group and str((_other.params or {}).get("scene_group") or "").strip() != _ref_group:
                    continue
                if _ref_group and int((_other.params or {}).get("scene_index") or 0) != _ref_scene:
                    continue
                for _f in (_other.output_files or []):
                    if str(_f).lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                        _ref_found = str(_f)
                        break
                if _ref_found:
                    break
            if _ref_found:
                from pathlib import Path as _RefPath
                from backend.reference_images import save_reference_image as _save_ref
                _stored_ref = _save_ref(_RefPath(_ref_found).read_bytes(), _RefPath(_ref_found).name)
                if _stored_ref:
                    job.reference_image = _stored_ref
                    logger.info(
                        "[GenQueue] Scene %d still uses scene %d still '%s' as its img2img reference (stored '%s') so the people stay the same.",
                        int(job.params.get("scene_index") or 0), _ref_scene, _RefPath(_ref_found).name, _stored_ref,
                    )
            else:
                logger.warning(
                    "[GenQueue] Scene %d still wanted scene %d as its img2img reference but that still was not found — "
                    "the still is text-only and identity may drift between scenes.",
                    int(job.params.get("scene_index") or 0), _ref_scene,
                )

        # 4b) AUTO FIRST FRAME / SCENE STILL (Mods_to_make.md line 45 + scenes
        #     Pass 2, user mandates 2026-11-24): when the AI planned an opening
        #     IMAGE first and then a MiniMax H3 video that must START from it
        #     (image-to-video beats text-to-video), the video job carries params
        #     "auto_first_frame": true and NO reference picture. For a multi-scene
        #     film each video job also carries "scene_group" and "scene_index",
        #     and its still is THAT SCENE's image job output — not the most recent
        #     image. The still is copied into the reference store and used as the
        #     video's first frame.
        #     HARD FAIL (user decision 2026-11-24): a video whose scene still
        #     failed, was never planned, or could not be stored is NOT generated
        #     (no text-to-video fallback) — the job fails with a plain-English
        #     reason and the queue's AI self-correct asks for a fix.
        _scene_group = str(job.params.get("scene_group") or "").strip()
        _scene_index = int(job.params.get("scene_index") or 0)
        if job.params.get("auto_first_frame") and not job.reference_image:
            # STILL GATE (user decision 2026-11-24): for a multi-scene film, pause
            # before the FIRST scene's video spend so the user can check the
            # stills. The job stays "preparing", so the queue never drains and the
            # pod is never killed.
            if _scene_group and _scene_index == 1:
                await self._wait_still_approval(_scene_group, job=job)
                self._check_cancelled(job)
            from pathlib import Path as _Path
            _image_exts = (".png", ".jpg", ".jpeg", ".webp")
            _candidate_ts = -1.0
            _candidate_path = ""

            def _first_image_file(_j) -> str:
                for _f in (_j.output_files or []):
                    if str(_f).lower().endswith(_image_exts):
                        return str(_f)
                return ""

            _mine = [j for j in self._jobs if j.session_id == job.session_id]  # never another session's pictures
            if _scene_group:
                for _other in _mine:
                    if _other is job or _other.status != "done":
                        continue
                    _other_group = str((_other.params or {}).get("scene_group") or "").strip()
                    _other_scene = int((_other.params or {}).get("scene_index") or 0)
                    if _other_group != _scene_group or _other_scene != _scene_index:
                        continue
                    _img = _first_image_file(_other)
                    if _img:
                        _ts = float(_other.finished_at or 0.0)
                        if _ts >= _candidate_ts:
                            _candidate_ts = _ts
                            _candidate_path = _img
            else:
                # Multi-concept / ungrouped still matching:
                # 1) Match by scene_index if set
                if _scene_index > 0:
                    for _other in _mine:
                        if _other is job or _other.status != "done":
                            continue
                        if int((_other.params or {}).get("scene_index") or 0) == _scene_index:
                            _img = _first_image_file(_other)
                            if _img:
                                _ts = float(_other.finished_at or 0.0)
                                if _ts >= _candidate_ts:
                                    _candidate_ts = _ts
                                    _candidate_path = _img
                # 2) Match by concept/title overlap if still unmatched
                if not _candidate_path:
                    def _job_title_text(_j) -> str:
                        _p = getattr(_j, "params", None)
                        _p_title = (
                            (_p.get("title") or _p.get("video_post_title") or _p.get("concept") or _p.get("prompt"))
                            if isinstance(_p, dict) else ""
                        )
                        return str(
                            getattr(_j, "title", None)
                            or getattr(_j, "label", None)
                            or _p_title
                            or ""
                        ).strip().lower()

                    _job_title = _job_title_text(job)
                    _job_words = {w for w in re.findall(r"[a-z0-9]+", _job_title) if len(w) >= 3 and w not in ("still", "video", "image", "scene", "clip", "opening")}
                    _best_overlap = 0
                    if _job_words:
                        for _other in _mine:
                            if _other is job or _other.status != "done":
                                continue
                            _img = _first_image_file(_other)
                            if not _img:
                                continue
                            _other_title = _job_title_text(_other)
                            _other_words = {w for w in re.findall(r"[a-z0-9]+", _other_title) if len(w) >= 3 and w not in ("still", "video", "image", "scene", "clip", "opening")}
                            _overlap = len(_job_words & _other_words)
                            if _overlap > _best_overlap:
                                _best_overlap = _overlap
                                _candidate_path = _img
                # 3) Nearest preceding done image job in queue order
                if not _candidate_path:
                    try:
                        _my_idx = _mine.index(job)
                    except ValueError:
                        _my_idx = len(_mine)
                    for _other in reversed(_mine[:_my_idx]):
                        if _other.status != "done":
                            continue
                        _img = _first_image_file(_other)
                        if _img:
                            _candidate_path = _img
                            break
                # 4) Single-scene fallback: most recently finished done image job
                if not _candidate_path:
                    for _other in _mine:
                        if _other is job or _other.status != "done":
                            continue
                        _img = _first_image_file(_other)
                        if _img:
                            _ts = float(_other.finished_at or 0.0)
                            if _ts >= _candidate_ts:
                                _candidate_ts = _ts
                                _candidate_path = _img
            _remembered = str(job.params.get("_first_frame_still") or "")
            if _remembered and _Path(_remembered).is_file():
                if _candidate_path != _remembered:
                    logger.info("[GenQueue] Job %s: using the remembered still file %s (queue record said %r).", job.job_id, _remembered, _candidate_path)
                _candidate_path = _remembered
            elif _candidate_path:
                _real = _resolve_still_path(_candidate_path)
                if _real:
                    if _real != _candidate_path:
                        logger.info("[GenQueue] Job %s: the queue's still %s is gone; using the moved copy %s.", job.job_id, _candidate_path, _real)
                    _candidate_path = _real
                else:
                    logger.warning("[GenQueue] Job %s: the queue's still %s is missing on disk and nothing else was found.", job.job_id, _candidate_path)
            elif _remembered:
                _real = _resolve_still_path(_remembered)
                if _real:
                    _candidate_path = _real
                    logger.info("[GenQueue] Job %s: the still's job record is gone — using the moved still file %s.", job.job_id, _real)
            if not _candidate_path:
                raise RuntimeError(
                    ("This video needs scene %d's still as its first frame, but no completed image job for that scene "
                     "was found in the queue. The video was NOT started. Generate the scene still first, then enqueue "
                     "the video.") % (_scene_index or 1)
                )
            from backend.reference_images import save_reference_image
            _src = _Path(_candidate_path)
            try:
                _stored = save_reference_image(_src.read_bytes(), _src.name)
            except OSError as _exc:
                raise RuntimeError(
                    f"The video's scene {_scene_index or 1} still '{_src.name}' could not be read ({_exc}), so the video was NOT started."
                )
            if not _stored:
                raise RuntimeError(
                    f"The video's scene {_scene_index or 1} still '{_src.name}' is not a storable image file, so the video was NOT started."
                )
            job.reference_image = _stored
            logger.info(
                "[GenQueue] Job %s auto-first-frame: using scene %d still '%s' as the video's first frame (stored as '%s').",
                job.job_id, _scene_index or 1, _src.name, _stored,
            )

        # 5) SUBMIT via the shared generate endpoint (per-job model set).
        _set_planned_canvas(job)  # again: a starting picture attached just above can change an image job's canvas
        self._check_cancelled(job)
        job.status = "generating"
        await self._broadcast_queue()
        _cur_pod_id = str(runpod_manager.state.pod_id or "")
        _media_counts = self._pod_media_counts.setdefault(_cur_pod_id, {})
        _gen_t0 = time.time()
        payload = {
            "workflow": job.workflow,
            "recipe_id": job.recipe_id,
            "params": dict(job.params),
            "models": [dict(m) for m in job.models],
            "reference_image": job.reference_image,
            "face_reference": job.face_reference,
            "control_reference": job.control_reference,
            "face_identities": list(job.face_identities or []),
            "skip_model_presence_check": True,  # queue just verified visibility
        }
        req = GenerateRequest(**payload)
        job_estimates.CURRENT_JOB.set(job)  # generate() registers this job's own graph for its progress
        from backend.comfy_client import set_prompt_times_listener
        set_prompt_times_listener(self._on_prompt_times)
        self._check_cancelled(job)
        result = await generate_endpoint(req)
        job.prompt_id = str(result.get("prompt_id") or "")
        if not job.prompt_id:
            raise RuntimeError("ComfyUI did not return a prompt_id for the job.")
        await self._stop_if_cancelled(job, wait_for_generation)
        if self._apply_exec_times(job):
            await self._broadcast_queue()

        # 6) WAIT for THIS job's exact prompt to finish (per-prompt event, not
        #    the fragile newest-file heuristic).
        #    VIDEO (2026-11-23): video generation samples per-frame and takes
        #    far longer than an image — scale the wait with the job's frame
        #    count (users can choose any length). This is a completion WAIT,
        #    never a stall kill — the FINAL stall thresholds in
        #    pod_status_helper / runpod_manager are untouched (§5a).
        _wait_s = 900.0
        try:
            _jf = int(job.params.get("frames") or 0)
            if _jf > 0:
                _wait_s = 900.0 + _jf * 12.0
                logger.info("[GenQueue] Job %s is a %d-frame video; completion wait widened to %.0fs.", job.job_id, _jf, _wait_s)
        except (TypeError, ValueError):
            pass
        outcome = await wait_for_generation(job.prompt_id, timeout=_wait_s)
        self._check_cancelled(job)
        # TRUNCATED-FILE RETRY (2026-12-23, seen live pod v47afz8204uhcw): ComfyUI read a model file
        # that was still being written ("extends past the end of the file"). Wait until every needed
        # download is finished, then submit the SAME job once more on the same pod (no new pod).
        _err_txt = str(outcome.get("error") or "")
        if not outcome.get("ok") and re.search(r"extends past the end of the file|header is too large|incomplete or corrupt", _err_txt, re.I):
            _m_file = re.search(r"File path:\s*(\S+)", _err_txt)
            logger.error(
                "[GenQueue] Job %s: TRUNCATED MODEL FILE - ComfyUI read %s before its download finished (%s). "
                "Waiting for the downloads to finish, then retrying the job ONCE on the same pod.",
                job.job_id, _m_file.group(1) if _m_file else "a model file", _err_txt[:160].replace("\n", " "),
            )
            self._pod_confirmed_visible.pop(str(runpod_manager.state.pod_id or ""), None)
            await self._wait_downloads_settle(
                {((m.get("filename") or "").strip() or (m.get("url") or "").rsplit("/", 1)[-1]).lower() for m in job.models} - {""},
                job.job_id,
            )
            self._clear_exec_times(job)
            self._check_cancelled(job)
            result = await generate_endpoint(GenerateRequest(**payload))
            job.prompt_id = str(result.get("prompt_id") or "")
            if not job.prompt_id:
                raise RuntimeError("ComfyUI did not return a prompt_id for the retried job.")
            await self._stop_if_cancelled(job, wait_for_generation)
            self._apply_exec_times(job)
            outcome = await wait_for_generation(job.prompt_id, timeout=_wait_s)
            self._check_cancelled(job)
        if not outcome.get("ok"):
            raise RuntimeError(str(outcome.get("error") or "Generation failed."))

        job.output_files = [str(p) for p in (outcome.get("files") or [])]
        if outcome.get("experiment_image_ids"):
            job.params["experiment_image_ids"] = [str(i) for i in outcome["experiment_image_ids"]]
        if not job.output_files:
            # A job that expected a picture or clip must never end DONE with nothing (seen live
            # 2026-12-20: a finished 2K video was counted done with 0 files). Fail it plainly and
            # record no timing sample.
            logger.error(
                "[GenQueue] Job %s finished on the pod but 0 output file(s) were downloaded (expected at least 1) — marking it FAILED, no timing recorded.",
                job.job_id,
            )
            raise RuntimeError("ComfyUI finished the render but reported no output file — nothing could be downloaded.")
        # AI-DESIGNED COLOUR GRADE (user decision 2026-12-21): a video job may carry params.color_grade
        # (numbers only). It is applied locally to the finished mp4 (after segments are joined); the
        # graded video keeps the file name and the original is kept as <stem>_ungraded.mp4. A failure
        # here is logged and the ungraded video is delivered - it never fails the job.
        # Video models write very quiet sound (measured mean -47..-61 dB): bring every video's audio to a normal level first.
        if int((job.params or {}).get("frames") or 0) > 0:
            try:
                from backend.video_stitch import normalize_video_loudness
                for _lf in list(job.output_files):
                    if str(_lf).lower().endswith(".mp4"):
                        await asyncio.to_thread(normalize_video_loudness, Path(_lf))
            except Exception as _ln_exc:
                logger.warning("[VideoStitch] Loudness step failed (%s) - videos keep their original sound level.", _ln_exc)
        _grade_spec = (job.params or {}).get("color_grade")
        # LONG-FORM 12: a scene-film shot is NOT graded alone - the plan's grade is applied ONCE to the joined film.
        if _grade_spec and int((job.params or {}).get("frames") or 0) > 0 and str((job.params or {}).get("scene_group") or "").strip():
            logger.info("[Film] Job %s is a film shot: its own grade is skipped; the plan's colour grade is applied once to the joined film.", job.job_id)
        elif _grade_spec and int((job.params or {}).get("frames") or 0) > 0:
            try:
                from backend.video_stitch import apply_designed_grade
                for _gf in list(job.output_files):
                    if str(_gf).lower().endswith(".mp4"):
                        _graded = await asyncio.to_thread(apply_designed_grade, Path(_gf), _grade_spec)
                        logger.info("[VideoGrade] Job %s: %s -> %s", job.job_id, Path(_gf).name, "graded" if _graded else "left ungraded")
            except Exception as _grade_exc:
                logger.error("[VideoGrade] Job %s: grade step failed (%s) - the ungraded video is delivered.", job.job_id, _grade_exc)
        self._check_cancelled(job)
        job.status = "done"
        job.finished_at = time.time()
        job_estimates.finish(job)
        self._apply_exec_times(job)
        # Render time for the timing records: ComfyUI's own run time when known, else the old
        # submit-to-saved time.
        _gen_secs = job.exec_secs if job.exec_secs > 0 else job.finished_at - _gen_t0
        try:
            from backend.gpu_stats import record_generation_timing
            _frames_n = int((job.params or {}).get("frames") or 0)
            _is_video_still = (_frames_n == 0) and bool(
                (job.params or {}).get("for_video") or (job.params or {}).get("media_purpose") == "video"
            )
            _media_kind = "video" if _frames_n > 0 else "image"
            _prior_cnt = int(_media_counts.get(_media_kind, 0))
            _steps_n = int((job.params or {}).get("steps") or 12)
            _w_raw = (job.params or {}).get("width")
            _h_raw = (job.params or {}).get("height")
            if (not _w_raw or not _h_raw) and (job.params or {}).get("resolution"):
                _res_m = re.match(r"^\s*(\d+)\s*[xX]\s*(\d+)\s*$", str((job.params or {}).get("resolution") or ""))
                if _res_m:
                    _w_raw = _w_raw or int(_res_m.group(1))
                    _h_raw = _h_raw or int(_res_m.group(2))
            if (not _w_raw or not _h_raw) and _frames_n > 0:
                # The canvas the job really rendered at (logged as "[VideoSpeed] ... render canvas WxH" by the graph builder).
                try:
                    from backend.recipe_library import last_video_render_canvas
                    _rc = last_video_render_canvas()
                    if _rc:
                        _w_raw = _w_raw or _rc[0]
                        _h_raw = _h_raw or _rc[1]
                except Exception:
                    pass
            _w_n = int(_w_raw or (1344 if _frames_n > 0 else 2048))
            _h_n = int(_h_raw or (768 if _frames_n > 0 else 1152))
            _v_pipeline = ""
            if _frames_n > 0:
                _m_names = " ".join(str(m.get("filename") or "").lower() for m in (job.models or []))
                if (job.params or {}).get("hybrid") or "hybrid" in str((job.params or {}).get("pipeline") or "").lower():
                    _v_pipeline = "hybrid"
                elif "hunyuan" in _m_names or "h3" in _m_names:
                    _v_pipeline = "h3"
                elif "wan" in _m_names:
                    _v_pipeline = "wan"
            if not _is_video_still:
                record_generation_timing(
                    runpod_manager.state.gpu_id,
                    runpod_manager.state.cloud_type,
                    _gen_secs,
                    media=_media_kind,
                    is_first=(_prior_cnt == 0),
                    steps=_steps_n,
                    width=_w_n,
                    height=_h_n,
                    frames=_frames_n,
                    pipeline=_v_pipeline,
                    price_per_hr=float(runpod_manager.state.cost_per_hr or 0.0),
                )
                _media_counts[_media_kind] = _prior_cnt + 1
            if _frames_n > 0 and _w_n > 0 and _h_n > 0:
                _base_url = str(getattr(runpod_manager.state, "comfy_url", "") or "").rstrip("/")
                if _base_url:
                    # Not awaited: nothing below may wait on this, or a session stop in that
                    # gap would skip the finished job's bookkeeping.
                    _task = asyncio.create_task(_sample_video_vram(
                        _base_url, list(job.models or []), _frames_n, _w_n, _h_n))
                    _VRAM_SAMPLES.add(_task)
                    _task.add_done_callback(_VRAM_SAMPLES.discard)
            if _frames_n > 0:
                # Diagnostics only: one plain-English line per finished video job.
                _vsecs = _gen_secs
                _vckpt = ", ".join(
                    str(m.get("filename") or "") for m in (job.models or [])
                    if str(m.get("type") or "").strip().lower() in ("checkpoints", "diffusion_models", "unet") and m.get("filename")
                ) or "(unknown)"
                _vlora = ", ".join(
                    str(m.get("filename") or "") for m in (job.models or [])
                    if str(m.get("type") or "").strip().lower() == "loras" and m.get("filename")
                ) or "none"
                _vcost = _vsecs / 3600.0 * float(runpod_manager.state.cost_per_hr or 0.0)
                logger.info(
                    "[GenerationQueue] Video render timing: %d frames at %dx%d, %d steps, checkpoint %s, LoRAs %s, rendered in %.1f s on %s (~$%.3f)",
                    _frames_n, _w_n, _h_n, _steps_n, _vckpt, _vlora, _vsecs,
                    runpod_manager.state.gpu_label or runpod_manager.state.gpu_id or "unknown GPU", _vcost,
                )
        except Exception as _gt_exc:
            logger.debug("[GenQueue] Generation timing record skipped: %s", _gt_exc)
        from backend.generation_facts import record_job
        record_job(job)  # when the job was asked for; never raises
        logger.info(
            "[GenQueue] Job %s DONE — %d output file(s): %s",
            job.job_id, len(job.output_files), ", ".join(job.output_files) or "(none)",
        )
        # AI WORKFLOW CLEANUP (user mandate 2026-09-22): AI-composed workflows
        # are ONE-SHOT — once the image is generated the workflow is never
        # executed again, so delete it (recipe workflows are never touched).
        try:
            from backend.recipe_library import prune_ai_workflows
            prune_ai_workflows()
        except Exception as exc:
            logger.warning("[GenQueue] Could not prune AI workflows after job %s: %s", job.job_id, exc)
        # POD DISK RECLAIM IS NOW ON-DEMAND (user decision 2026-10-01): the old
        # code deleted every model no queued job needed the MOMENT a job
        # finished. When the queue then DRAINED (the user kept the pod alive for
        # a second generation), the keep-set was empty, so it deleted ALL the
        # models from a pod the user was deliberately reusing — the next
        # generation had to re-download ~18 GB (seen live 2026-10-01 16:24 run).
        # Reclaim now runs ONLY when a live download actually needs the space
        # (see _ensure_disk_room, called before every live download). A kept pod
        # keeps its models; a long mixed-model queue still frees room when the
        # disk would otherwise fill.
        await self._broadcast_queue()

    async def _stop_if_cancelled(self, job: GenerationJob, wait_for_generation) -> None:
        """Cancelled while it was being submitted: stop the prompt and let its generation end, then give up."""
        if job.status != "cancelled":
            return
        await self._cancel_on_pod(job)
        # The session's generate slot is held until that generation ends.
        await wait_for_generation(job.prompt_id, timeout=120.0)
        self._check_cancelled(job)

    async def _warmup_pod(self, job: GenerationJob) -> None:
        """Preload the job's models into VRAM with a tiny 1-step warmup.

        SPEED (2026-09-29, C1): the first ComfyUI execution pays the model-load
        cost (~14 s, seen live 22:29 run). Submitting a 1-step 64x64 warmup the
        moment ComfyUI is ready overlaps that load with the queue's own model
        check + the real workflow build, so the real generation starts with the
        models already resident. Fire-and-forget — any failure is logged and
        ignored (the real generation is unaffected).
        """
        from backend.runpod_manager import runpod_manager
        from backend.comfy_client import ComfyClient
        from backend.recipe_library import build_workflow_from_models
        if not job.models or not runpod_manager.state.proxy_base_url:
            return
        # VIDEO JOBS (seen live 2026-11-24): the warmup builds a tiny
        # text-to-image graph from the queued models, but a MiniMax H3 video
        # checkpoint carries NO CLIP, so ComfyUI rejected the warmup with
        # "clip input is invalid: None" — it never warmed anything. A video
        # job's own graph loads its models, so skipping the warmup is the
        # honest behaviour; the real generation is unaffected.
        _frames = int((job.params or {}).get("frames") or 0)
        _video_model = any(
            marker in str(m.get("filename") or "").lower()
            for m in (job.models or [])
            for marker in ("minimax_h3", "wan2", "ltx-video", "ltxv")
        )
        if _frames > 0 or _video_model:
            logger.info(
                "[GenQueue] Warmup skipped: %s — a text-to-image warmup cannot preload a video graph "
                "(the video checkpoint carries no CLIP); the real video graph loads its own models.",
                f"{_frames}-frame video job" if _frames > 0 else "a video checkpoint is queued",
            )
            return
        try:
            graph = build_workflow_from_models(
                models=[dict(m) for m in job.models],
                prompt="warmup",
                negative_prompt="",
                steps=1, cfg=1.0, sampler="euler", scheduler="simple",
                width=64, height=64, seed=1,
                validate_resolution=False,
            )
            client = ComfyClient(runpod_manager.state.proxy_base_url)
            try:
                pid = await client.submit_workflow(graph)
                logger.info(
                    "[GenQueue] Warmup submitted (prompt_id=%s) to preload the models into VRAM while the job is prepared.",
                    pid,
                )
            finally:
                await client.close()
        except Exception as exc:
            logger.info("[GenQueue] Warmup skipped (%s) — the real generation is unaffected.", exc)

    async def _pending_jobs_except(self, job: GenerationJob) -> list[GenerationJob]:
        """Every pending job EXCEPT the given one (for prefetch)."""
        async with self._lock:
            return [j for j in self._jobs
                    if j.status == "pending" and j.job_id != job.job_id and j.session_id == job.session_id]

    async def _active_downloads_for(self, needed_lower: set[str]) -> list[dict[str, Any]]:
        """Which of the NEEDED model files are ACTIVELY downloading right now.

        Reads BOTH download stores on the pod (fix 2026-09-22, partial-file
        race): (1) the live-download store at /downloads (post-launch aria2c
        downloads, {"active": [...], "done": [...], "failed": [...]}) and
        (2) the boot-progress store at /progress.json ({"files": [...]}).
        A file entry counts as ACTIVE when its status is "active" (mid-download
        or stalled mid-download). Filenames are matched case-insensitively and
        by basename. Returns [{name, pct, downloaded_mb, total_mb, speed_mbs}].
        """
        from backend.runpod_manager import runpod_manager

        active: list[dict[str, Any]] = []

        def _consider(name: Any, status: Any, downloaded: Any, total: Any, speed: Any) -> None:
            base = str(name or "").replace("\\", "/").rsplit("/", 1)[-1].lower()
            if not base or base not in needed_lower:
                return
            if str(status or "").lower() != "active":
                return
            total_f = float(total) if isinstance(total, (int, float)) and total else 0.0
            dl_f = float(downloaded) if isinstance(downloaded, (int, float)) else 0.0
            # STALE-ENTRY GUARD (fix 2026-09-24; HARDENED 2026-09-28, seen live
            # 14:08 run pod i9tmrdap9d3u0p / job qj_fc93cc6897b8): the pod-side
            # watcher can leave a file entry in status "active" FOREVER after
            # the download actually finished. The 14:08 job sat ~2 minutes
            # AFTER ComfyUI was ready — "waiting for
            # thickthighssaveliveskrea.safetensors to finish downloading: 0%
            # (218/0 MB at 0 MB/s)" — because the old guard only ignored an
            # entry when downloaded AND total AND speed were ALL zero; this
            # leftover reported 218 MB with NO total and NO speed, so it looked
            # live forever and the settle-wait blocked to its full 300 s
            # timeout (the user terminated the pod before it ever submitted).
            #
            # REAL-PROGRESS RULE: an entry counts as STILL DOWNLOADING only
            # with real evidence of progress — a known total with a partial
            # byte count (0 < downloaded < total), OR a non-zero speed. A
            # complete file (downloaded >= total) and a phantom entry (bytes
            # but no total and no speed) are BOTH ignored. This never kills
            # anything — it only stops the queue's own wait-guard from blocking
            # on a download that is not actually happening.
            speed_f = float(speed) if isinstance(speed, (int, float)) else 0.0
            # NEAR-COMPLETE GUARD (fix 2026-10-01, seen live 14:46 run pod
            # adthk5e0gcgyer): the pod-side watcher deliberately caps its
            # "active" display at total - 0.1 MB, so a finished download can
            # read as "100% (4915/4915 MB)" while still being flagged active.
            # Treat anything within 1 MB of the total as settled — a download
            # at ~100% is done, not in flight.
            if total_f > 0 and dl_f >= total_f - 1.0:
                return  # ~100% complete — not in flight
            if not ((total_f > 0 and 0 < dl_f < total_f) or speed_f > 0):
                if base not in _PHANTOM_DL_LOGGED:
                    _PHANTOM_DL_LOGGED.add(base)
                    logger.info(
                        "[GenQueue] Ignoring a STALE 'active' download entry for %s "
                        "(downloaded %.0f MB, total %.0f MB, speed %.0f MB/s — no real progress): "
                        "it must not block the job.",
                        base, dl_f, total_f, speed_f,
                    )
                return  # no real progress — treat as settled
            pct = int(round(100 * dl_f / total_f)) if total_f else 0
            active.append({
                "name": base,
                "pct": pct,
                "downloaded_mb": dl_f,
                "total_mb": total_f,
                "speed_mbs": float(speed) if isinstance(speed, (int, float)) else 0.0,
            })

        _live_none = False
        _boot_none = False
        try:
            live = await runpod_manager._poll_live_downloads()
            _live_none = live is None
            if live:
                for f in live.get("active") or []:
                    _consider(f.get("name"), f.get("status") or "active", f.get("downloaded_mb"), f.get("total_mb"), f.get("speed_mbs"))
        except Exception as exc:
            _live_none = True
            logger.debug("[GenQueue] Live-download poll failed while waiting for models: %s", exc)

        try:
            boot = await runpod_manager._poll_boot_progress()
            _boot_none = boot is None
            if boot:
                for f in boot.get("files") or []:
                    _consider(f.get("name"), f.get("status"), f.get("downloaded_mb"), f.get("total_mb"), f.get("speed_mbs"))
        except Exception as exc:
            _boot_none = True
            logger.debug("[GenQueue] Boot-progress poll failed while waiting for models: %s", exc)
        # DOWNLOAD STATUS UNKNOWN (fix 2026-12-23, seen live pod v47afz8204uhcw): when the pod's
        # status server does not answer (it was busy with big downloads), an empty "active" list
        # used to mean "nothing is downloading" and the job was submitted on a half-written
        # model file. Remember that BOTH stores were unreadable so the settle wait keeps waiting.
        self._dl_status_unknown[session_ctx.current()] = bool(_live_none and _boot_none)

        # Dedupe by name (a file can appear in both stores).
        seen: set[str] = set()
        unique: list[dict[str, Any]] = []
        for a in active:
            if a["name"] not in seen:
                seen.add(a["name"])
                unique.append(a)
        return unique

    async def _failed_downloads_for(self, needed_lower: set[str]) -> list[dict[str, Any]]:
        """Which of the NEEDED model files the POD itself reported as FAILED
        (fix 2026-09-28, seen live 13:15 run).

        The live-download endpoint answers HTTP 200 ("queued") the moment aria2c
        is started — an HTTP 200 is NOT a promise the file will arrive. When the
        pod-side download later fails (dead URL, disk full, aria2c error) the
        file never appears, and the queue used to sit in its 5-minute visibility
        wait and then fail with a vague message. Reading the pod's OWN `failed`
        list lets the queue fail fast with the pod-side reason. A file that is
        also listed as `done` is NOT treated as failed (a successful retry wins).
        Returns [{name, reason}] with names lowercased by basename.
        """
        from backend.runpod_manager import runpod_manager

        failed: list[dict[str, Any]] = []
        try:
            live = await runpod_manager._poll_live_downloads() or {}
        except Exception as exc:
            logger.debug("[GenQueue] Live-download poll failed while checking for failures: %s", exc)
            return failed

        def _base(name: Any) -> str:
            return str(name or "").replace("\\", "/").rsplit("/", 1)[-1].lower()

        done_names = {_base(f.get("name")) for f in (live.get("done") or [])}
        pod_id = runpod_manager.state.pod_id or ""
        for name in done_names:
            rec = self._download_retries().get(f"{pod_id}|{name}")
            if rec and not rec.get("result_logged"):
                rec["result_logged"] = True
                logger.info("[GenQueue] Retry result: %s downloaded OK on pod %s with the fresh link.", name, pod_id)
        for f in live.get("failed") or []:
            base = _base(f.get("name"))
            if base and base in needed_lower and base not in done_names:
                failed.append({
                    "name": base,
                    "reason": str(f.get("error") or f.get("reason") or "pod-side download failed"),
                    "ts": f.get("ts"),
                })
        return failed

    def _download_retries(self) -> dict[str, dict[str, Any]]:
        """"pod_id|filename" -> the one retry already used for that file on that
        pod. Shared by every job, so a file is never retried twice (no loop)."""
        records = getattr(self, "_dl_retry_records", None)
        if records is None:
            records = self._dl_retry_records = {}
        return records

    async def _retry_failed_downloads(
        self, failed: list[dict[str, Any]], job_id: str
    ) -> tuple[list[dict[str, Any]], list[str]]:
        """Ask the pod ONCE more, with a fresh link, for each file it reports failed.

        Returns (still_failed, retrying_names). A file in retrying_names is not
        failed (yet): the caller keeps waiting for it. A failed entry is told
        apart from the old one by the pod's own timestamp, so the stale entry
        cannot fail the retried job.
        """
        from backend.runpod_manager import runpod_manager

        still_failed: list[dict[str, Any]] = []
        retrying: list[str] = []
        pod_id = runpod_manager.state.pod_id or ""
        records = self._download_retries()
        for f in failed:
            name = f["name"]
            key = f"{pod_id}|{name}"
            rec = records.get(key)
            if rec is None:
                source = runpod_manager.live_download_sources().get(key)
                if not source:
                    still_failed.append(f)
                    continue
                rec = records[key] = {"ts": f.get("ts"), "sending": True, "accepted": False, "note": ""}
                logger.warning(
                    "[GenQueue] Job %s: the pod reports %s FAILED (%s) — requesting it ONCE more with a fresh link.",
                    job_id, name, f["reason"],
                )
                try:
                    res = await runpod_manager.download_models_live([dict(source)], retry=True)
                    rec["accepted"] = bool(res.get("ok"))
                    if not rec["accepted"]:
                        rec["note"] = "; ".join(str(e) for e in (res.get("errors") or []))
                except Exception as exc:
                    rec["note"] = str(exc) or type(exc).__name__
                finally:
                    rec["sending"] = False
                if rec["accepted"]:
                    logger.info("[GenQueue] Job %s: the pod accepted the retry of %s — waiting for it.", job_id, name)
                else:
                    logger.warning("[GenQueue] Job %s: the retry request for %s was not accepted: %s", job_id, name, rec["note"])
                retrying.append(name)
                continue
            same_entry = f.get("ts") == rec["ts"]
            if rec["sending"] or (same_entry and rec["accepted"]):
                retrying.append(name)
                continue
            if same_entry:
                outcome = "a fresh download link was also tried, but the pod did not start it"
                if rec["note"]:
                    outcome += f": {rec['note']}"
            else:
                outcome = "a fresh download link was also tried and that failed too"
            if not rec.get("result_logged"):
                rec["result_logged"] = True
                logger.error("[GenQueue] Job %s: retry result for %s: %s (first failure: %s).", job_id, name, outcome, f["reason"])
            still_failed.append({**f, "reason": f"{f['reason']}; {outcome}"})
        return still_failed, retrying

    async def _wait_downloads_settle(self, needed_lower: set[str], job_id: str, timeout_s: float = 300.0) -> None:
        """Wait until NONE of the needed model files is still actively downloading.

        The partial-file race guard (fix 2026-09-22, seen live pod
        bfxc6gf2pqkwy2): ComfyUI's folder scan sees a PARTIAL file the moment
        aria2c creates it, so "the file is visible" does NOT mean "the download
        finished". Before the queue trusts visibility, wait (up to timeout_s)
        until no needed filename reports status "active" in either pod download
        store. On timeout this submits anyway with a loud warning — the boot
        budget rule (AGENTS.md 5a) owns every early kill, never the queue.

        A pod-side download FAILURE for a needed file (the pod's own `failed`
        list) raises immediately so the job fails fast with the real reason
        instead of waiting out the timeout (fix 2026-09-28).
        """
        from backend.runpod_manager import runpod_manager

        dl_deadline = time.time() + timeout_s
        last_pct: dict[str, int] = {}
        last_mb: dict[str, float] = {}
        waited = False
        _unknown_logged = False
        while time.time() < dl_deadline:
            self._check_cancelled_id(job_id)
            failed_needed = await self._failed_downloads_for(needed_lower)
            if failed_needed:
                _retries_before = len(self._download_retries())
                failed_needed, _retrying = await self._retry_failed_downloads(failed_needed, job_id)
                if len(self._download_retries()) > _retries_before:
                    # A retry just started: give it its own progress window.
                    for _name in _retrying:
                        last_mb.pop(_name, None)
                    dl_deadline = time.time() + timeout_s
                    _just_retried = True
                else:
                    _just_retried = False
                _records = self._download_retries()
                _pod = runpod_manager.state.pod_id or ""
                if not failed_needed and (_just_retried or any(_records.get(f"{_pod}|{n}", {}).get("sending") for n in _retrying)):
                    # Poll again before judging "settled": the list read above predates the retry.
                    waited = True
                    await asyncio.sleep(5)
                    continue
            if failed_needed:
                raise RuntimeError(
                    "The pod could not download %d model file(s) this job needs: %s"
                    % (len(failed_needed), ", ".join(f"{f['name']} ({f['reason']})" for f in failed_needed))
                )
            active_needed = await self._active_downloads_for(needed_lower)
            if not active_needed:
                if self._dl_status_unknown.get(session_ctx.current(), False):
                    # The pod could not tell us what is downloading - that is NOT "settled".
                    waited = True
                    if not _unknown_logged:
                        _unknown_logged = True
                        logger.warning(
                            "[GenQueue] Job %s: the pod did not answer the download-status request (expected a reply, got none) - "
                            "waiting for it instead of assuming the model files are complete.",
                            job_id,
                        )
                    await asyncio.sleep(5)
                    continue
                if waited:
                    logger.info("[GenQueue] Job %s: model download(s) settled — no needed file is still downloading.", job_id)
                logger.info("[GenQueue] Job %s: all %d model file(s) complete - submitting.", job_id, len(needed_lower))
                return
            _unknown_logged = False
            waited = True
            # Still making progress (more bytes than last look) -> keep waiting; the wait only
            # ends early when a download has stopped growing for the whole window.
            for a in active_needed:
                _mb = float(a.get("downloaded_mb") or 0)
                if _mb > last_mb.get(a["name"], -1.0):
                    last_mb[a["name"]] = _mb
                    dl_deadline = time.time() + timeout_s
            await asyncio.sleep(5)
            now = int(time.time())
            if now % 30 < 6:  # log progress ~every 30 s, not every poll
                for a in active_needed:
                    pct = int(a.get("pct") or 0)
                    if last_pct.get(a["name"]) != pct:
                        last_pct[a["name"]] = pct
                        logger.info(
                            "[GenQueue] Job %s waiting for %s to finish downloading (have %.0f MB of %.0f MB, %d%%, %.0f MB/s).",
                            job_id, a["name"],
                            a.get("downloaded_mb") or 0, a.get("total_mb") or 0, pct, a.get("speed_mbs") or 0,
                        )
        active_needed = await self._active_downloads_for(needed_lower)
        if active_needed or self._dl_status_unknown.get(session_ctx.current(), False):
            logger.warning(
                "[GenQueue] Job %s: model download(s) STILL ACTIVE or unreadable after %.0f s without progress — proceeding anyway (the boot budget rule owns early kills, NOT the queue): %s",
                job_id, timeout_s, ", ".join(a["name"] for a in active_needed) or "(status unreadable)",
            )

    async def _ensure_models(self, job: GenerationJob) -> None:
        """Live-download the job's models that are missing on the pod, then wait
        for ComfyUI's folder scan to see them (reuses the existing machinery)."""
        from backend.runpod_manager import runpod_manager
        from backend.comfy_client import ComfyClient, NON_LISTABLE_MODEL_TYPES

        if not job.models:
            return
        # WAIT FOR A REAL POD (fix 2026-09-28, seen live 13:08 run): a job could
        # reach here with a STALE proxy URL but NO pod id, so
        # download_models_live returned its early "no pod to download onto"
        # result and the job died instantly with the useless message
        # "Live download failed: None". Wait for a pod that is genuinely up
        # (with a heartbeat line every 5 min) — the queue is designed to persist
        # across terminations and resume the moment a new pod is running.
        waited = 0.0
        while (
            not runpod_manager.state.pod_id
            or runpod_manager.state.status not in ("running", "starting", "creating", "ready")
        ):
            if waited == 0.0:
                logger.info(
                    "[GenQueue] Job %s has models to place but no pod is up (status=%s) — waiting for a pod before touching models.",
                    job.job_id, runpod_manager.state.status,
                )
            await asyncio.sleep(5)
            self._check_cancelled(job)
            waited += 5.0
            if waited % 300.0 == 0.0:
                logger.info(
                    "[GenQueue] Job %s still waiting for a pod (%.0f min so far, status=%s) — $0.00 idle cost while waiting.",
                    job.job_id, waited / 60.0, runpod_manager.state.status,
                )
        if not runpod_manager.state.proxy_base_url:
            raise RuntimeError("No pod proxy URL — cannot verify models.")

        client = ComfyClient(runpod_manager.state.proxy_base_url)
        try:
            all_needed_lower = {
                ((m.get("filename") or "").strip() or (m.get("url") or "").rsplit("/", 1)[-1]).lower()
                for m in job.models
            } - {""}

            # WARM-POD FAST PATH (speed fix 2026-11-24): if this job's ENTIRE
            # model set was already confirmed visible on THIS pod (the previous
            # job used the same models), skip both the download-settle wait AND
            # the visibility re-check — the files are present, nothing is
            # downloading, and re-listing them costs ~36 s of silence between
            # jobs on a warm pod (measured 11-23 run). The full settle +
            # visibility path below still runs whenever ANY model is new, so a
            # genuinely missing/partial file is never trusted blindly.
            _pod_key_now = runpod_manager.state.pod_id or ""
            _confirmed = self._pod_confirmed_visible.get(_pod_key_now, set())
            if all_needed_lower and all_needed_lower <= _confirmed:
                logger.info(
                    "[GenQueue] Job %s: all %d model(s) already confirmed visible on warm pod %s — skipping download-settle + visibility re-check (fast path).",
                    job.job_id, len(all_needed_lower), _pod_key_now,
                )
                return

            # PARTIAL-FILE RACE GUARD, pass 1 (fix 2026-09-22, seen live pod
            # bfxc6gf2pqkwy2): the needed model may ALREADY be visible but only
            # PARTIALLY downloaded (a boot download that stalled mid-file) —
            # ComfyUI's folder scan sees the partial file, so the visibility
            # check below would pass immediately and submit a doomed workflow
            # ("The safetensors header is too large"). Wait for any in-flight
            # download of the job's models to settle FIRST.
            await self._wait_downloads_settle(all_needed_lower, job.job_id)

            # BATCHED VISIBILITY CHECK (speed fix 2026-09-29): the old loop asked
            # ComfyUI for the file list ONCE PER MODEL (6 calls for a 6-model
            # set). Ask once per TYPE instead (usually 3-4 calls) and reuse.
            _types_needed = {
                (m.get("type") or "checkpoints").strip().lower()
                for m in job.models
                if (m.get("filename") or "").strip() or (m.get("url") or "").rsplit("/", 1)[-1]
            }
            _visible_by_type: dict[str, set[str]] = {}
            # PARALLEL VISIBILITY (speed fix 2026-11-24): the per-type probes ran
            # one after another over the pod proxy; they are independent, so they
            # run together (one round trip instead of N).
            _types_list = sorted(_types_needed)
            _vis_results = await asyncio.gather(
                *(client.list_models_by_type(_t) for _t in _types_list),
                return_exceptions=True,
            )
            for _t, _vis in zip(_types_list, _vis_results):
                if isinstance(_vis, BaseException):
                    logger.warning(
                        "[GenQueue] Job %s: visibility probe for type '%s' failed (%s) - treating that type as empty.",
                        job.job_id, _t, _vis,
                    )
                    _visible_by_type[_t] = set()
                else:
                    _visible_by_type[_t] = {f.lower() for f in _vis}
            logger.info("[GenQueue] Job %s: checked %d model type(s) for visibility (parallel - one request per type).", job.job_id, len(_types_needed))
            missing: list[dict[str, Any]] = []
            for m in job.models:
                mtype = (m.get("type") or "checkpoints").strip().lower()
                filename = (m.get("filename") or "").strip() or (m.get("url") or "").rsplit("/", 1)[-1]
                if not filename:
                    continue
                if filename.lower() not in _visible_by_type.get(mtype, set()):
                    missing.append({"type": mtype, "filename": filename, "url": m.get("url") or ""})

            if missing:
                logger.info(
                    "[GenQueue] Job %s needs %d model(s) not yet on the pod: %s — live-downloading.",
                    job.job_id, len(missing),
                    ", ".join(f"{m['filename']} ({m['type']})" for m in missing),
                )
                # ON-DEMAND DISK ROOM (user decision 2026-10-01): free space
                # FIRST if the incoming models would not fit — never delete a
                # kept pod's models just because a job finished. Sizes come from
                # the job's own entries when present, else the recipe library.
                _needed_mb = 0.0
                for _mm in missing:
                    _sz = 0.0
                    for _m in job.models:
                        _fn = (_m.get("filename") or "").strip() or (_m.get("url") or "").rsplit("/", 1)[-1]
                        if _fn.lower() == _mm["filename"].lower():
                            _sz = float(_m.get("size_mb") or 0.0)
                            break
                    if _sz <= 0:
                        _sz = self._model_size_mb(_mm["filename"])
                    _needed_mb += _sz
                await self._ensure_disk_room(_needed_mb, job.job_id, strict=True)
                dl_models = [{"type": m["type"], "url": m["url"], "filename": m["filename"]} for m in missing]
                res = await runpod_manager.download_models_live(dl_models)
                if not res.get("ok"):
                    raise RuntimeError(f"Live download failed: {res.get('errors')}")
                # ALREADY-PRESENT (fix 2026-11-26): the reporter confirmed these files are
                # already on the pod (the download was skipped). Drop them so the wait
                # below does not spin on a download that will never run.
                _present_now = {str(n).lower() for n in (res.get("present") or [])}
                if _present_now:
                    _n_present = len(missing)
                    missing = [m for m in missing if m["filename"].lower() not in _present_now]
                    logger.info("[GenQueue] Job %s: %d model(s) were ALREADY on the pod (skipped download) — not waiting for them.", job.job_id, _n_present - len(missing))

                # PARTIAL-FILE RACE GUARD, pass 2: the live downloads just
                # STARTED — wait for them to finish before the visibility wait
                # (same race as pass 1: a mid-download file is visible too early).
                fresh_needed = {m["filename"].lower() for m in missing}
                await self._wait_downloads_settle(fresh_needed, job.job_id)

                # UNLISTABLE TYPES (fix 2026-11-25, seen live): ComfyUI has no
                # model folder for some types (the face-swap files in
                # `insightface/`), so list_models_by_type() can NEVER see them.
                # The visibility wait below would spin the full 300 s and then
                # fail "The pod is missing model(s) the job needs" even though
                # the file IS on the pod. The completed live download (and the
                # boot/launch download) is the proof of presence for these types,
                # so drop them from the wait + the final check.
                _unlistable = [m for m in missing if m["type"] in NON_LISTABLE_MODEL_TYPES]
                if _unlistable:
                    logger.info(
                        "[GenQueue] Job %s: %d model(s) of a type ComfyUI cannot list (%s) — "
                        "trusting the completed download (no visibility wait).",
                        job.job_id, len(_unlistable),
                        ", ".join(f"{m['filename']} ({m['type']})" for m in _unlistable),
                    )
                    missing = [m for m in missing if m["type"] not in NON_LISTABLE_MODEL_TYPES]

                # Wait for the files to appear (ComfyUI's folder scan lags the
                # file write). Up to 5 minutes for large models.
                deadline = time.time() + 300
                while missing and time.time() < deadline:
                    await asyncio.sleep(10)
                    self._check_cancelled(job)
                    still_missing: list[dict[str, Any]] = []
                    for m in missing:
                        visible = await client.list_models_by_type(m["type"])
                        if m["filename"].lower() not in {f.lower() for f in visible}:
                            still_missing.append(m)
                    missing = still_missing
                    if missing:
                        logger.info("[GenQueue] Job %s still waiting for %d model(s) to appear on the pod.", job.job_id, len(missing))
                if missing:
                    # AUTO-URL-REPAIR (fix 2026-09-21, seen live 17:06 run): a
                    # model that never appears is usually a DEAD download URL
                    # (e.g. the TeeKaysTittyTime LoRA -> civitai 101800 -> 404).
                    # The live-download failure event does not always reach the
                    # boot/live repair hooks, so the queue itself must try to
                    # repair + re-download before failing the job.
                    #
                    # NO-POD GUARD (fix 2026-09-27): "the file never appeared"
                    # only means something while a pod is actually running. If
                    # the pod is gone (terminated mid-wait, or the wait timed out
                    # after a termination) the missing files say NOTHING about
                    # the URLs — repairing here silently rewrote the whole model
                    # library (seen live 2026-09-27 10:06: the user terminated
                    # the pod and the app replaced the gold standard's URL, BOTH
                    # companion URLs and four working civitai.com LoRA links).
                    if runpod_manager.state.status not in ("running", "starting", "creating", "ready"):
                        logger.warning(
                            "[GenQueue] Job %s: %d model(s) never appeared, but no pod is running (status=%s) — "
                            "NOT repairing any URL (a missing file on a gone pod is not a dead link).",
                            job.job_id, len(missing), runpod_manager.state.status,
                        )
                    else:
                        try:
                            from backend.url_repair import auto_repair_failed_models
                            repairs = await auto_repair_failed_models(
                                [m["filename"] for m in missing],
                                [{"filename": m["filename"], "url": m["url"], "type": m["type"]} for m in missing],
                            )
                            ok = [r for r in repairs if r.get("ok")]
                            skipped = [r for r in repairs if r.get("skipped")]
                            if skipped:
                                logger.info(
                                    "[GenQueue] Job %s: %d model URL(s) left UNCHANGED (verified alive — the download failure was the pod/node): %s",
                                    job.job_id, len(skipped), ", ".join(r.get("filename", "?") for r in skipped),
                                )
                            if ok:
                                logger.info(
                                    "[GenQueue] Job %s auto-repaired %d dead model URL(s): %s — re-checking visibility.",
                                    job.job_id, len(ok), ", ".join(r.get("filename", "?") for r in ok),
                                )
                                await asyncio.sleep(15)  # let the re-download land
                                still_missing: list[dict[str, Any]] = []
                                for m in missing:
                                    visible = await client.list_models_by_type(m["type"])
                                    if m["filename"].lower() not in {f.lower() for f in visible}:
                                        still_missing.append(m)
                                missing = still_missing
                        except Exception as exc:
                            logger.warning("[GenQueue] Job %s auto-repair attempt failed: %s", job.job_id, exc)
                if missing:
                    raise RuntimeError(
                        "The pod is missing model(s) the job needs: "
                        + ", ".join(f"{m['filename']} ({m['type']})" for m in missing)
                        + ". The downloads may have failed or not finished."
                    )
                logger.info("[GenQueue] Job %s model check passed: %d model(s) visible on the pod.", job.job_id, len(job.models))
            # INCOMPLETE-FILE GUARD (2026-12-21, seen live 20:02: "4 model(s) visible" counted partial files
            # of failed downloads). ComfyUI lists a file the moment aria2c creates it, so visibility alone is
            # not proof. A file the pod reports as FAILED (this includes a leftover .aria2 control file) or as
            # still actively downloading is NOT present: stop this job with a clear message.
            _bad_failed = await self._failed_downloads_for(all_needed_lower)
            if _bad_failed:
                _bad_failed, _retrying = await self._retry_failed_downloads(_bad_failed, job.job_id)
                if _retrying and not _bad_failed:
                    # Wait for the retried file; this raises if it fails again.
                    await self._wait_downloads_settle(all_needed_lower, job.job_id)
            if _bad_failed:
                logger.error("[GenQueue] Job %s: %d model file(s) are INCOMPLETE on the pod (failed download / leftover .aria2): %s — stopping the job.",
                             job.job_id, len(_bad_failed), ", ".join(f"{f['name']} ({f['reason']})" for f in _bad_failed))
                raise RuntimeError(
                    "These model file(s) did not finish downloading, so the job was stopped: "
                    + ", ".join(f"{f['name']} ({f['reason']})" for f in _bad_failed)
                )
            _bad_active = await self._active_downloads_for(all_needed_lower)
            if _bad_active:
                logger.error("[GenQueue] Job %s: %d model file(s) are still only PARTIALLY downloaded: %s — stopping the job.",
                             job.job_id, len(_bad_active), ", ".join(f"{a['name']} ({int(a.get('pct') or 0)}%)" for a in _bad_active))
                raise RuntimeError(
                    "These model file(s) are still only partly downloaded, so the job was stopped: "
                    + ", ".join(f"{a['name']} ({int(a.get('pct') or 0)}%)" for a in _bad_active)
                )
            # WARM-POD MODEL CACHE (speed fix 2026-11-24; COMPLETENESS FIX 2026-11-26):
            # the visibility check just confirmed every needed model visible on THIS
            # pod — record the set so the next job with the same models takes the
            # fast path and skips the 4-38 s re-check. This MUST run whether or not
            # anything was downloaded: when NOTHING was missing (the common case
            # after boot) the old code sat INSIDE `if missing:` and never recorded
            # the confirmation, so EVERY job re-ran the full check (measured 7-38 s
            # of pure overhead between jobs, 11-25 run).
            if all_needed_lower:
                self._pod_confirmed_visible.setdefault(_pod_key_now, set()).update(all_needed_lower)
                runpod_manager.record_pod_models([
                    ((m.get("filename") or "").strip() or (m.get("url") or "").rsplit("/", 1)[-1])
                    for m in job.models
                ])
        finally:
            await client.close()

    async def _prefetch_models(self, jobs: list[GenerationJob]) -> None:
        """Download ALL given jobs' missing models (user mandate 2026-09-21).

        Called on job-add (pod already up) and before each job generates (all
        other pending jobs), so every queued image's models download as early
        as possible — the download time overlaps the previous image's
        generation instead of being serialized. Fire-and-forget: failures are
        logged, never fatal (each job's own _ensure_models retries when it
        becomes the active job).
        """
        if not jobs:
            return
        try:
            from backend.runpod_manager import runpod_manager
            from backend.comfy_client import ComfyClient, NON_LISTABLE_MODEL_TYPES
            if not runpod_manager.state.proxy_base_url:
                return
            client = ComfyClient(runpod_manager.state.proxy_base_url)
            try:
                # Group the wanted files by type so each type's visible list is
                # fetched ONCE (list_models_by_type can be slow).
                wanted: dict[str, list[dict[str, Any]]] = {}
                seen: set[str] = set()
                for job in jobs:
                    for m in job.models:
                        mtype = (m.get("type") or "checkpoints").strip().lower()
                        filename = (m.get("filename") or "").strip() or (m.get("url") or "").rsplit("/", 1)[-1]
                        if not filename or filename.lower() in seen:
                            continue
                        seen.add(filename.lower())
                        wanted.setdefault(mtype, []).append(
                            {"type": mtype, "url": m.get("url") or "", "filename": filename,
                             "size_mb": float(m.get("size_mb") or 0.0)}
                        )
                missing: list[dict[str, Any]] = []
                for mtype, items in wanted.items():
                    if mtype in NON_LISTABLE_MODEL_TYPES:
                        # ComfyUI cannot list this type (e.g. insightface) — the
                        # boot/launch download provides it; skip the ~60 s probe
                        # and the redundant live-download.
                        continue
                    visible = await client.list_models_by_type(mtype)
                    visible_lower = {f.lower() for f in visible}
                    for it in items:
                        if it["filename"].lower() not in visible_lower:
                            missing.append(it)
                if missing:
                    # ON-DEMAND DISK ROOM (user decision 2026-10-01): the same
                    # free-space check the job's own model placement uses.
                    _needed_mb = sum(
                        float(it.get("size_mb") or 0.0) or self._model_size_mb(it["filename"])
                        for it in missing
                    )
                    await self._ensure_disk_room(_needed_mb, "prefetch")
                    res = await runpod_manager.download_models_live(missing)
                    logger.info(
                        "[GenQueue] Prefetch: queued %d model(s) for %d pending job(s) (%s).",
                        len(missing), len(jobs), res.get("started") or res.get("errors") or "?",
                    )
            finally:
                await client.close()
        except Exception as exc:
            logger.warning("[GenQueue] Prefetch for %d pending job(s) failed (non-fatal): %s", len(jobs), exc)

    def set_reclaim(self, enabled: bool) -> None:
        """Enable/disable pod disk reclaim (queue panel toggle, default ON)."""
        self.reclaim_enabled = bool(enabled)
        logger.info("[GenQueue] Pod disk reclaim %s.", "ENABLED" if self.reclaim_enabled else "DISABLED")

    def set_auto_terminate(self, enabled: bool) -> None:
        """Enable/disable auto-terminate when the queue drains (default ON).

        Mods_to_make.md line 9 (2026-09-27): ON (default) keeps the $0-idle
        guarantee; OFF leaves the pod running after the queue is done.
        """
        self.auto_terminate_on_drain = bool(enabled)
        logger.info("[GenQueue] Auto-terminate on queue drain %s.", "ENABLED" if self.auto_terminate_on_drain else "DISABLED")

    def set_autofix(self, enabled: bool) -> None:
        """Enable/disable the AI self-correct (autofix) loop (user report 2026-11-28).

        Default OFF. Persisted so the choice survives a restart.
        """
        self.autofix_enabled = bool(enabled)
        _save_autofix_setting(self.autofix_enabled)
        logger.info("[GenQueue] AI autofix (self-correct) %s.", "ENABLED" if self.autofix_enabled else "DISABLED")

    def set_fast_boot(self, enabled: bool, timeout_min: float = 60.0) -> None:
        """Enable/disable Fast Boot Mode and set the network-volume idle timeout
        (user-approved design 2026-11-29). Persisted so the choice survives a
        restart; timeout is storage-only cleanup and never terminates a pod.
        """
        self.fast_boot_enabled = bool(enabled)
        self.fast_boot_timeout_min = max(5.0, float(timeout_min or 60.0))
        save_fast_boot_setting(self.fast_boot_enabled, self.fast_boot_timeout_min)
        logger.info("[GenQueue] Fast Boot Mode %s (volume idle timeout %.0f min).",
                    "ENABLED" if self.fast_boot_enabled else "DISABLED", self.fast_boot_timeout_min)

    def _model_size_mb(self, filename: str) -> float:
        """Best-known size (MB) for a model filename: the recipe library's
        stored size (0.0 when unknown). Used by the on-demand disk pre-check —
        a queued job's model entries usually carry no size_mb of their own."""
        try:
            from backend.recipe_library import get_model_entry
            entry = get_model_entry(filename) or {}
            return float(entry.get("size_mb") or 0.0)
        except Exception:
            return 0.0

    async def _pod_free_disk_mb(self) -> float | None:
        """The pod's REAL free container-disk space in MB, or None when the
        reporter cannot be reached (callers then proceed WITHOUT a disk check —
        the queue must never block on a missing diagnostic)."""
        try:
            from backend.runpod_manager import runpod_manager
            data = await runpod_manager._poll_disk()
            if not data:
                return None
            return float(data.get("free_mb") or 0.0)
        except Exception as exc:
            logger.debug("[GenQueue] Pod disk check failed: %s", exc)
            return None

    async def _ensure_disk_room(self, needed_mb: float, job_id: str, strict: bool = False) -> None:
        """ON-DEMAND POD DISK RECLAIM (user decision 2026-10-01).

        Called right BEFORE a live download. If the pod's free disk is too small
        for the incoming models, delete pod-side model files that NO queued job
        needs (the keep-set rule) so the download fits. A kept pod with room
        keeps EVERY model — nothing is deleted just because a job finished, so
        the next generation reuses what is already there.

        Never blocks and never kills: if the reporter is unreachable, or the
        disk is still short after reclaiming, the download proceeds and the
        pod's own failure report (read by _failed_downloads_for) explains it.
        """
        if not self.reclaim_enabled:
            return
        if needed_mb <= 0:
            # Sizes unknown — cannot estimate; skip the check (the download's
            # own failure path still reports a full disk).
            logger.debug("[GenQueue] Job %s: model sizes unknown — skipping the disk-space pre-check.", job_id)
            return
        free_mb = await self._pod_free_disk_mb()
        if free_mb is None:
            return
        buffer_mb = 2048.0
        if free_mb >= needed_mb + buffer_mb:
            logger.info(
                "[GenQueue] Job %s: pod disk has %.0f MB free (download needs ~%.0f MB) — no reclaim needed, keeping every model on the pod.",
                job_id, free_mb, needed_mb,
            )
            return
        logger.warning(
            "[GenQueue] Job %s: pod disk is LOW — %.0f MB free but the download needs ~%.0f MB. Reclaiming models no queued job needs.",
            job_id, free_mb, needed_mb,
        )
        await self._reclaim_unneeded_models(reason=f"job {job_id} needs ~{needed_mb:.0f} MB")
        free_after = await self._pod_free_disk_mb()
        if free_after is not None and free_after < needed_mb + buffer_mb:
            logger.warning(
                "[GenQueue] Job %s: pod disk is STILL short after reclaiming (%.0f MB free, needs ~%.0f MB) — "
                "proceeding; if the download fails, the pod's own reason will be reported.",
                job_id, free_after, needed_mb,
            )
            if strict and free_after < needed_mb:
                # STOP BEFORE RENDERING (2026-12-21, seen live 20:02: a job ran with 9 GB free for a ~40 GB
                # download and the model files were missing). The pod stays up; only this job stops.
                logger.error("[GenQueue] Job %s: STOPPING before the download — expected %.0f MB of free pod disk, found %.0f MB free.", job_id, needed_mb, free_after)
                raise RuntimeError(
                    "The pod's disk is too small for this job's models: needs %.0f MB, found %.0f MB free. "
                    "The pod is still running; start a new pod (the disk is now sized for the whole plan) or free space, then retry."
                    % (needed_mb, free_after)
                )

    async def _reclaim_unneeded_models(self, reason: str) -> None:
        """Delete pod-side model files that NO queued job needs (ON-DEMAND).

        Only ever called from _ensure_disk_room when a live download would not
        fit. The keep-set is every model any NON-TERMINAL job references
        (pending/preparing/generating), so a running or queued job is never
        stripped of what it needs. The reporter also removes each deleted
        model's leftover .aria2 control file so a re-download starts clean.
        """
        if not self.reclaim_enabled:
            return
        try:
            from backend.runpod_manager import runpod_manager, STATUS_PORT
            if runpod_manager.state.status not in ("running", "ready") or not runpod_manager.state.pod_id:
                return
            # Keep-set: every model filename any NON-TERMINAL job references
            # (pending = not started yet; preparing/generating = the job
            # currently running). A running or queued job is never stripped of
            # what it needs (seen live 2026-09-27: the LAST job of
            # exp-breast-size-2 and exp-skislope-size-1 had its models reclaimed
            # the instant it started, so it never generated).
            keep: set[str] = set()
            # This session's jobs only: its pod is its own (no session bound = all).
            _sid = session_ctx.current()
            _mine = [j for j in self._jobs if not _sid or j.session_id == _sid]
            for j in _mine:
                if j.status in ("pending", "preparing", "generating"):
                    for m in j.models:
                        fn = (m.get("filename") or "").strip() or (m.get("url") or "").rsplit("/", 1)[-1]
                        if fn:
                            keep.add(fn.lower())
            # Candidates: every model the queue has ever handled (all jobs),
            # minus the keep-set. Deduped by filename.
            candidates: list[dict[str, Any]] = []
            seen: set[str] = set()
            for j in _mine:
                for m in j.models:
                    fn = (m.get("filename") or "").strip() or (m.get("url") or "").rsplit("/", 1)[-1]
                    if not fn or fn.lower() in keep or fn.lower() in seen:
                        continue
                    seen.add(fn.lower())
                    candidates.append({
                        "type": (m.get("type") or "checkpoints").strip().lower(),
                        "filename": fn,
                    })
            if not candidates:
                logger.info(
                    "[GenQueue] Disk reclaim (%s): nothing can be freed — every model on the pod is still needed by a queued job.",
                    reason,
                )
                return
            # Ask the pod's status reporter (port 8189) to delete them. The
            # reporter sanitizes the paths and only touches /ComfyUI/models/.
            import httpx
            status_url = runpod_manager.status_base()
            async with httpx.AsyncClient(timeout=30.0, headers=runpod_manager.state.auth_headers or None) as client:
                resp = await client.post(f"{status_url}/delete", json={"files": candidates})
                if resp.status_code != 200:
                    logger.warning("[GenQueue] Pod disk reclaim: reporter returned HTTP %d — nothing deleted.", resp.status_code)
                    return
                data = resp.json()
            deleted = data.get("deleted") or []
            errors = data.get("errors") or []
            if deleted:
                logger.info(
                    "[GenQueue] Reclaimed %d file(s) from the pod disk (%s — no queued job needs them): %s",
                    len(deleted), reason, ", ".join(f"{d.get('filename')} ({d.get('type')})" for d in deleted),
                )
                # CONFIRMED-VISIBLE CACHE INVALIDATION (2026-11-26): a reclaimed
                # file is GONE from the pod, so drop it from this pod's confirmed
                # set — otherwise the warm-pod fast path would trust a deleted
                # file and submit a doomed workflow.
                _conf_rec = self._pod_confirmed_visible.get(runpod_manager.state.pod_id or "")
                if _conf_rec:
                    for _d in deleted:
                        _fn = str(_d.get("filename") or "").replace("\\", "/").rsplit("/", 1)[-1].lower()
                        _conf_rec.discard(_fn)
                        _conf_rec.discard(_fn.removesuffix(".aria2"))
                runpod_manager.remove_pod_models([str(_d.get("filename") or "") for _d in deleted])
            if errors:
                logger.warning(
                    "[GenQueue] Pod disk reclaim: %d file(s) could not be deleted: %s",
                    len(errors), ", ".join(f"{e.get('filename')} ({e.get('error')})" for e in errors),
                )
        except Exception as exc:
            logger.warning("[GenQueue] Pod disk reclaim failed (non-fatal): %s", exc)

    async def _maybe_auto_terminate(self) -> None:
        """$0-idle guarantee: when the queue drains, an AI-started pod stops.

        Mods_to_make.md line 9 (2026-09-27): the user can turn this OFF with the
        queue panel checkbox — the pod then stays running after the queue drains.
        """
        if not self.auto_terminate_on_drain:
            logger.info("[GenQueue] Queue drained but auto-terminate is OFF — leaving the pod running.")
            return
        try:
            from backend.runpod_manager import runpod_manager
            if (
                getattr(runpod_manager.state, "ai_started", False)
                and runpod_manager.state.status in ("running", "creating", "starting", "ready")
            ):
                logger.info("[GenQueue] Queue drained and the pod was AI-started — parking/keeping warm pod %s.", runpod_manager.state.pod_id)
                await runpod_manager.park_or_keep_warm(reason="generation queue drained — pod auto-stopped")
        except Exception as exc:
            logger.warning("[GenQueue] Auto-terminate on drain failed: %s", exc)

    # ------------------------------------------------------------------ Broadcast

    async def _broadcast_queue(self) -> None:
        try:
            from backend.main import broadcast
            await broadcast({"type": "queue_updated", "data": {"jobs": self.list_jobs()}})
            for event in job_estimates.run_events():
                await broadcast(event)
        except Exception as exc:
            logger.warning("[GenQueue] Could not broadcast queue_updated: %s", exc)

    async def _broadcast(self, event: dict[str, Any]) -> None:
        try:
            from backend.main import broadcast
            await broadcast(event)
        except Exception as exc:
            logger.warning("[GenQueue] Could not broadcast %s: %s", event.get("type"), exc)


# ------------------------------------------------------------------ Singleton

generation_queue = GenerationQueue()
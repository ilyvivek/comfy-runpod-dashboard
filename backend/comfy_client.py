"""ComfyUI API client — submits workflows, streams progress, downloads outputs.

Talks to the ComfyUI instance running inside the ephemeral pod through the
pod's public proxy URL (https://{pod_id}-8188.proxy.runpod.net).

All log messages are prefixed with [ComfyClient] and written in plain English
with actual values, per AGENTS.md.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

import httpx
import websockets

from backend import job_estimates, session_ctx, shared_tls
from backend.config import OUTPUT_DIR
from backend.video_stitch import segment_index, stitch_segments

logger = logging.getLogger("ComfyClient")

# Model types ComfyUI CANNOT list through /object_info (fix 2026-11-25, seen
# live): the face-swap files (reswapper_256.onnx, buffalo_l.zip) are read by the
# ReActor node from models/insightface/, which is NOT a ComfyUI model folder, so
# list_models_by_type() can NEVER see them. The model-visibility gate must SKIP
# these types — the boot/launch download (and the completed live download) is the
# proof of presence — otherwise a face-swap job waits the full 300 s and then
# fails "The pod is missing model(s) the job needs" even though the files ARE on
# the pod (seen live 2026-11-25 and 2026-10-02).
# facerestore_models (fix 2026-11-26, seen live): the face-RESTORE model
# (GFPGANv1.4.pth) is read by ReActor from models/facerestore_models/, which is
# ALSO not a ComfyUI model folder — same reason. Without it, a training-set job
# waited forever for GFPGAN and never generated.
NON_LISTABLE_MODEL_TYPES = frozenset({"insightface", "reswapper", "hyperswap", "facerestore_models"})

# RESULT-FETCH RETRY (user decision 2026-11-24): how long to keep asking the pod
# for a finished run before calling it failed. A 502/503/504 from the pod proxy
# is what RunPod answers while a pod's ComfyUI is restarting — a single such
# answer used to fail a fully rendered 30-second clip and terminate its pod.
_HISTORY_RETRY_DELAYS_S = (3.0, 5.0, 8.0, 10.0, 12.0, 15.0)

# SAMPLER/SCHEDULER ENUM CACHE (speed fix 2026-11-26): the sampler and scheduler
# option lists for a node class are fixed for a given ComfyUI build, so they do
# not change while a pod runs. Keyed by the pod's base URL (which carries the
# pod id), so a NEW pod always re-fetches. Saves one round trip per sampler
# class on every job after the first.
_SAMPLER_ENUM_CACHE: dict[str, dict[str, dict[str, list[str]]]] = {}

# PER-POD FULL SCHEMA CACHE (graph pre-flight, 2026-11-27): /object_info lists
# every node class the pod's ComfyUI has plus each loader's model-file enums. It
# changes only when a pack or model is installed, so cache it per pod URL for a
# short window instead of re-fetching for every job. Value: (fetched_at, data).
_OBJECT_INFO_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}


# ------------------------------------------------------------------ Live preview frames
# ComfyUI streams a small preview picture over the progress websocket as BINARY
# frames while it samples (it only does so when launched with --preview-method).
# Frame layout: 4 bytes big-endian event type, then the payload.
#   type 1 = PREVIEW_IMAGE: 4 bytes image format (1 = JPEG, 2 = PNG) + image bytes.
#   type 4 = PREVIEW_IMAGE_WITH_METADATA: 4 bytes JSON length N + N bytes JSON + image bytes.
# Only the LATEST preview per prompt is kept in memory; it is dropped when the
# prompt finishes. Binary frames never touch the stall watchdogs.
_LATEST_PREVIEWS: dict[str, dict[str, Any]] = {}

# PER-PROMPT TIMES (measuring only): when ComfyUI accepted the prompt, when it started executing it
# and when it finished - unix seconds on this computer's clock, 0 = not known (never guessed).
# pod_start / pod_end are ComfyUI's own message timestamps (seconds on the POD's clock).
_PROMPT_TIMES: dict[str, dict[str, float]] = {}
_PROMPT_ALIAS: dict[str, str] = {}  # resubmitted prompt id -> the id the caller knows
_TIMES_LISTENER: Optional[Callable[[str], None]] = None
_CANCELLED_PROMPTS: set[str] = set()  # cancelled on purpose: listen_progress stops waiting for them


def set_prompt_times_listener(listener: Optional[Callable[[str], None]]) -> None:
    global _TIMES_LISTENER
    _TIMES_LISTENER = listener


def _times_record(prompt_id: str) -> dict[str, float]:
    key = _PROMPT_ALIAS.get(str(prompt_id), str(prompt_id))
    rec = _PROMPT_TIMES.get(key)
    if rec is None:
        rec = _PROMPT_TIMES[key] = {"accepted": 0.0, "start": 0.0, "end": 0.0, "pod_start": 0.0, "pod_end": 0.0}
        while len(_PROMPT_TIMES) > 200:
            _PROMPT_TIMES.pop(next(iter(_PROMPT_TIMES)))
    return rec


def _notify_times(prompt_id: str) -> None:
    if _TIMES_LISTENER is not None:
        try:
            _TIMES_LISTENER(_PROMPT_ALIAS.get(str(prompt_id), str(prompt_id)))
        except Exception as exc:
            logger.debug("[ComfyClient] Prompt-times listener failed: %s", exc)


def note_prompt_event(prompt_id: str, which: str, data: Any = None, seen_ts: float = 0.0) -> None:
    """Record 'accepted', 'start' or 'end' of a prompt (first sighting wins). seen_ts is this
    computer's time when the event was watched happening (0 = read afterwards)."""
    rec = _times_record(prompt_id)
    changed = False
    stamp = data.get("timestamp") if isinstance(data, dict) else None
    if which != "accepted" and isinstance(stamp, (int, float)) and not rec["pod_" + which]:
        rec["pod_" + which] = float(stamp) / 1000.0  # ComfyUI stamps in milliseconds
    if seen_ts and not rec[which]:
        rec[which] = seen_ts
        changed = True
    if changed:
        _notify_times(prompt_id)


def alias_prompt(new_id: str, original_id: str) -> None:
    """A failed prompt was resubmitted: the caller keeps the original id, the times start over."""
    fresh = _PROMPT_TIMES.pop(str(new_id), None)
    _PROMPT_ALIAS[str(new_id)] = str(original_id)
    rec = _times_record(original_id)
    rec.update(fresh or {"accepted": 0.0, "start": 0.0, "end": 0.0, "pod_start": 0.0, "pod_end": 0.0})
    _notify_times(original_id)


def get_prompt_times(prompt_id: str) -> dict[str, float]:
    """{"accepted_at", "exec_started_at", "exec_finished_at", "exec_secs"} (0 = unknown)."""
    rec = _PROMPT_TIMES.get(str(prompt_id))
    if not rec:
        return {"accepted_at": 0.0, "exec_started_at": 0.0, "exec_finished_at": 0.0, "exec_secs": 0.0}
    start, end = rec["start"], rec["end"]
    pod_start, pod_end = rec["pod_start"], rec["pod_end"]
    duration = pod_end - pod_start if pod_start and pod_end and pod_end >= pod_start else 0.0
    if not (start and end) and (pod_start or pod_end):
        try:
            from backend.runpod_manager import boot_clock_offset
            offset = boot_clock_offset(rec.get("pod_id", ""))
        except Exception:
            offset = None
        if not start:
            if end and duration:
                start = end - duration
            elif offset is not None and pod_start:
                start = pod_start + offset
        if not end:
            if start and duration:
                end = start + duration
            elif offset is not None and pod_end:
                end = pod_end + offset
    if not duration and start and end >= start:
        duration = end - start
    return {"accepted_at": rec["accepted"], "exec_started_at": start,
            "exec_finished_at": end, "exec_secs": round(duration, 3)}


def _note_history_times(prompt_id: str, entry: Any) -> None:
    """Fill times missed on the live stream from /history's status messages."""
    try:
        for name, data in ((entry or {}).get("status") or {}).get("messages") or []:
            if name == "execution_start":
                note_prompt_event(prompt_id, "start", data)
            elif name == "execution_success":
                note_prompt_event(prompt_id, "end", data)
    except (TypeError, ValueError, AttributeError) as exc:
        logger.debug("[ComfyClient] Could not read the run times from /history for %s: %s", prompt_id, exc)


def parse_preview_frame(raw: bytes) -> Optional[tuple[str, bytes]]:
    """Return (mime, image_bytes) for a preview frame, or None for anything else.

    Never raises: a malformed or unknown frame simply returns None.
    """
    try:
        if not isinstance(raw, (bytes, bytearray)) or len(raw) < 8:
            return None
        etype = int.from_bytes(raw[0:4], "big")
        if etype == 1:
            fmt = int.from_bytes(raw[4:8], "big")
            img = bytes(raw[8:])
            mime = "image/png" if fmt == 2 else "image/jpeg"
        elif etype == 4:
            n = int.from_bytes(raw[4:8], "big")
            if n < 0 or 8 + n >= len(raw):
                return None
            img = bytes(raw[8 + n:])
            mime = "image/png" if img[:4] == b"\x89PNG" else "image/jpeg"
        else:
            return None
        if not img:
            return None
        # Trust the picture's own signature over the format field.
        if img[:3] == b"\xff\xd8\xff":
            mime = "image/jpeg"
        elif img[:4] == b"\x89PNG":
            mime = "image/png"
        return mime, img
    except Exception:
        return None


def get_latest_preview(prompt_id: str) -> Optional[dict[str, Any]]:
    """Latest preview for a prompt: {bytes, mime, n, ts} or None."""
    return _LATEST_PREVIEWS.get(str(prompt_id or ""))


def _silent_twin_of(bare_name: str, all_names) -> str:
    """The name of the copy WITH sound when `bare_name` is the silent copy of the same clip, else "".

    The save node writes both <name>.mp4 (no sound) and <name>-audio.mp4 (same picture, with sound).
    Only the -audio copy is ever used (the joiner and the gallery), so the silent twin is skipped
    ONLY when its -audio twin exists in the same set of names.
    """
    low = str(bare_name or "")
    if not low.lower().endswith(".mp4") or low.lower().endswith("-audio.mp4"):
        return ""
    twin = low[:-4] + "-audio.mp4"
    return twin if twin in set(all_names or ()) else ""


# STALL EVIDENCE (user decision 2026-12-22): silence of ComfyUI progress events alone must
# never cancel a generation (seen live 15:55: H3 "Model Initializing" sent no events for
# 125 s while the GPU was 100% busy and VRAM was rising). A generation is declared stalled
# only when the POD shows no sign of work for this many continuous seconds.
DEAD_EVIDENCE_SECONDS = 60.0
_GPU_BUSY_PCT = 5.0


def _manager_for(base_url: str) -> Any:
    """The pod manager a ComfyUI address belongs to, else the current session's; None when neither."""
    try:
        from backend.runpod_manager import pod_managers  # lazy: avoid a cycle
        mgr = pod_managers.by_base_url(base_url)
        if mgr is None and session_ctx.current():
            mgr = pod_managers.get(session_ctx.current())
        return mgr
    except Exception as exc:
        logger.warning("[ComfyClient] Could not find the pod for %s: %s", base_url, exc)
        return None


def _as_manager(mgr: Any):
    """Run a block as the session that manager belongs to."""
    sid = str(getattr(mgr, "session_id", "") or "")
    return session_ctx.use(sid) if sid else contextlib.nullcontext()


class _PodEvidence:
    """Samples the pod's own gpu.log and ComfyUI log to tell 'working' from 'stuck'.

    Working = latest GPU util > 5%, OR VRAM changed since the previous sample, OR the
    ComfyUI log grew. check() returns (state, detail) where state is "alive", "dead"
    (nothing for DEAD_EVIDENCE_SECONDS) or "unreadable" (gpu.log could not be read)."""

    def __init__(self, base_url: str = "") -> None:
        self.base_url = base_url
        self.last_alive_ts: Optional[float] = None
        self.prev_mem: Optional[float] = None
        self.first_mem: Optional[float] = None
        self.prev_log_sig: Optional[tuple] = None
        self.log_idle_since: Optional[float] = None
        self.log_new_lines = 0
        self.last_state: Optional[str] = None
        self.util: float = 0.0
        self.mem_mb: float = 0.0

    async def check(self) -> tuple[str, str]:
        from backend.gpu_live_api import parse_gpu_log
        _rm = _manager_for(self.base_url)
        if _rm is None:
            return "unreadable", "no pod is known for this generation"
        now = time.time()
        try:
            with _as_manager(_rm):
                res = await _rm.fetch_pod_logs(which="gpu")
        except Exception as exc:
            return "unreadable", f"{exc.__class__.__name__}: {exc}"
        if not res.get("ok"):
            return "unreadable", str(res.get("error") or "gpu.log fetch failed")
        sample = parse_gpu_log(str(res.get("logs") or ""))
        if sample is None:
            return "unreadable", "gpu.log has no GPU numbers yet"
        util = float(sample["util_pct"])
        mem = float(sample["vram_used_mb"])
        self.util, self.mem_mb = util, mem
        log_grew = False
        try:
            with _as_manager(_rm):
                cres = await _rm.fetch_pod_logs(which="comfyui")
            if cres.get("ok"):
                text = str(cres.get("logs") or "")
                nl = text.count("\n")
                sig = (len(text), hash(text[-2000:]), nl)
                if self.prev_log_sig is not None and sig[:2] != self.prev_log_sig[:2]:
                    log_grew = True
                    self.log_new_lines += max(1, nl - self.prev_log_sig[2])
                self.prev_log_sig = sig
        except Exception:
            pass  # the ComfyUI log is only a second witness; gpu.log decides readability
        mem_changed = self.prev_mem is not None and abs(mem - self.prev_mem) >= 1.0
        if self.first_mem is None:
            self.first_mem = mem
        working = util > _GPU_BUSY_PCT or mem_changed or log_grew
        self.prev_mem = mem
        if working or self.last_alive_ts is None:
            self.last_alive_ts = now
        if log_grew:
            self.log_idle_since = None
        elif self.log_idle_since is None:
            self.log_idle_since = now
        why = (
            f"GPU {util:.0f}% busy, VRAM {self.first_mem / 1024:.1f}->{mem / 1024:.1f} GB, "
            f"ComfyUI log {'+' + str(self.log_new_lines) + ' lines' if self.log_new_lines else 'no new lines'}"
        )
        if now - self.last_alive_ts >= DEAD_EVIDENCE_SECONDS:
            return "dead", why
        return ("alive" if working else "quiet"), why

    def dead_text(self) -> str:
        idle = (time.time() - self.log_idle_since) if self.log_idle_since else 0.0
        return (
            f"GPU {self.util:.0f}% busy, VRAM flat at {self.mem_mb / 1024:.1f} GB, ComfyUI log idle {idle:.0f} s"
        )


class ComfyClient:
    """One client instance per generation session, bound to the pod's proxy URL."""

    def __init__(self, base_url: str, headers: Optional[dict[str, str]] = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.client_id = str(uuid.uuid4())
        # WHERE-TO-GENERATE (2026-12-15): some providers (RunPod Serverless, Modal)
        # need auth headers on every request. When the caller passes none and this
        # client points at a session's ComfyUI URL, use that session's
        # headers — so every existing `ComfyClient(runpod_manager.state.proxy_base_url)`
        # caller is covered. RunPod pods have no headers (nothing changes).
        if headers is None:
            try:
                _rm = _manager_for(self.base_url)
                if _rm is not None and _rm.state.proxy_base_url and _rm.state.proxy_base_url.rstrip("/") == self.base_url:
                    headers = _rm.state.auth_headers
            except Exception:
                headers = None
        self._headers: dict[str, str] = dict(headers or {})
        self._http = httpx.AsyncClient(timeout=60.0, headers=self._headers or None)
        # NODE CLASS NAMES (user request 2026-09-26): the last submitted graph,
        # kept so the progress stream can label each executing node with its
        # class_type (e.g. "KSampler") for the dashboard's node indicator.
        self._last_workflow: dict[str, Any] = {}
        # PER-PIECE DOWNLOAD (user mandate 2026-11-24): a long clip is written as
        # ONE MP4 PER SEGMENT on the pod. Finished segments are fetched the moment
        # they appear (via the pod's 8189 reporter), so a pod failure late in a
        # clip can no longer lose the pieces that already rendered.
        self._prefetched_segments: dict[str, Path] = {}
        self._segment_sizes: dict[str, int] = {}
        self._announced_pieces: set[str] = set()
        self._submitted_at: float = 0.0
        self._last_prefetch_ts: float = 0.0
        self._has_video_output: bool = False
        logger.info("[ComfyClient] Created client for %s (browser session id %s).", self.base_url, self.client_id)

    # ------------------------------------------------------------------ Workflow injection

    @staticmethod
    def inject_parameters(
        workflow: dict[str, Any],
        params: dict[str, Any],
    ) -> dict[str, Any]:
        """Fill user parameters into an API-format workflow.

        Recognized params (applied wherever a matching node input exists):
          - prompt / negative_prompt  -> the CLIPTextEncode nodes wired into the
            sampler's "positive" / "negative" inputs (traced through the graph,
            so the right text always lands in the right node)
          - seed                      -> any node input named "seed" or "noise_seed"
          - steps                     -> KSampler "steps"
          - cfg                       -> KSampler "cfg"
          - sampler_name, scheduler   -> KSampler fields
          - lora triggers             -> appended to the positive prompt text

        Unknown params are logged and ignored (never crash a generation).
        """
        injected: list[str] = []
        wf = json.loads(json.dumps(workflow))  # deep copy so the template stays pristine

        # --- Trace which text-encode node is positive vs negative via the sampler wiring.
        positive_node_id = negative_node_id = None
        for node_id, node in wf.items():
            inputs = node.get("inputs", {})
            pos_ref, neg_ref = inputs.get("positive"), inputs.get("negative")
            if isinstance(pos_ref, list) and pos_ref:
                positive_node_id = str(pos_ref[0])
            if isinstance(neg_ref, list) and neg_ref:
                negative_node_id = str(neg_ref[0])
            if positive_node_id and negative_node_id:
                break
        logger.info("[ComfyClient] Graph trace: positive prompt node=%s, negative prompt node=%s.", positive_node_id, negative_node_id)

        prompt_text = params.get("prompt")
        if prompt_text is not None:
            if positive_node_id and positive_node_id in wf:
                wf[positive_node_id].setdefault("inputs", {})["text"] = prompt_text
                injected.append(f"prompt -> node {positive_node_id}")
            else:
                logger.warning("[ComfyClient] Could not trace a positive prompt node (expected a sampler 'positive' link) — prompt not injected.")

        negative_text = params.get("negative_prompt")
        if negative_text is not None:
            if negative_node_id and negative_node_id in wf:
                wf[negative_node_id].setdefault("inputs", {})["text"] = negative_text
                injected.append(f"negative_prompt -> node {negative_node_id}")
            else:
                logger.warning("[ComfyClient] Could not trace a negative prompt node (expected a sampler 'negative' link) — negative prompt not injected.")

        # Simple params (seed/steps/cfg/sampler/scheduler/denoise) go ONLY into
        # the PRIMARY sampler — the FIRST KSampler-class node in graph order
        # (fix 2026-08-29, seen live: recipe tmpl9evj_kd has a base sampler
        # (12 steps) plus a refine sampler (4 steps, denoise 0.5, er_sde), and
        # the old all-nodes injection overwrote the refine stage to 12 steps
        # and gave both stages the same seed — the "12 steps twice" the user
        # saw, and a likely source of the grainy output). Secondary samplers
        # (refine passes) keep the creator's graph values.
        primary_sampler_id = next(
            (
                node_id
                for node_id, node in wf.items()
                if isinstance(node, dict) and "sampler" in str(node.get("class_type", "")).lower()
            ),
            None,
        )
        simple_fields = {
            "seed": ("seed", "noise_seed"),
            "steps": ("steps",),
            "cfg": ("cfg",),
            "sampler_name": ("sampler_name",),
            "scheduler": ("scheduler",),
            "denoise": ("denoise",),
        }
        for param, candidate_inputs in simple_fields.items():
            value = params.get(param)
            if value is None:
                continue
            hits = 0
            for node_id, node in wf.items():
                if primary_sampler_id is not None and node_id != primary_sampler_id:
                    continue
                inputs = node.get("inputs", {})
                for field_name in candidate_inputs:
                    if field_name in inputs:
                        inputs[field_name] = value
                        hits += 1
            if hits:
                injected.append(f"{param}={value} -> {hits} node(s) (primary sampler {primary_sampler_id})")
            elif any(str(n.get("class_type", "")) in ("SamplerCustomAdvanced", "RandomNoise", "BasicScheduler") for n in wf.values() if isinstance(n, dict)):
                logger.info("[ComfyClient] Parameter %s=%s: this graph uses advanced sampler nodes (RandomNoise/BasicScheduler/guiders); the graph builder already wrote it into them, nothing to inject here.", param, value)
            else:
                logger.warning("[ComfyClient] Parameter %s=%s had no matching node input (expected one of %s) — workflow left unchanged for it.", param, value, list(candidate_inputs))

        # Checkpoint/model name: TYPE-AWARE (fix 2026-08-29, seen live). The old
        # code wrote the queued checkpoint into BOTH ckpt_name AND unet_name
        # inputs. A UNETLoader reads models/diffusion_models/, NOT models/
        # checkpoints/ — force-writing a checkpoint filename into it made
        # ComfyUI reject the whole prompt with
        # "unet_name: 'X' not in ['Y']" (seen live 2026-08-28 18:38 run: recipe
        # tmpl9evj_kd's UNETLoader wanted krea2_raw_int8_convrot.safetensors
        # but was force-fed the queued checkpoint instead). Now each value only
        # goes into the loader type it actually belongs to:
        #   - params["checkpoint"]      -> ONLY ckpt_name (CheckpointLoaderSimple)
        #   - params["diffusion_model"] -> ONLY unet_name (UNETLoader)
        checkpoint = params.get("checkpoint")
        if checkpoint:
            hits = 0
            for node in wf.values():
                inputs = node.get("inputs", {})
                if "ckpt_name" in inputs:
                    inputs["ckpt_name"] = checkpoint
                    hits += 1
            if hits:
                injected.append(f"checkpoint={checkpoint} -> {hits} ckpt_name loader node(s)")
            else:
                logger.warning("[ComfyClient] checkpoint=%s had no ckpt_name loader input (expected a CheckpointLoaderSimple node) — workflow left unchanged for it (a UNETLoader graph correctly keeps its own diffusion model).", checkpoint)

        diffusion_model = params.get("diffusion_model")
        if diffusion_model:
            hits = 0
            for node in wf.values():
                inputs = node.get("inputs", {})
                if "unet_name" in inputs:
                    inputs["unet_name"] = diffusion_model
                    hits += 1
            if hits:
                injected.append(f"diffusion_model={diffusion_model} -> {hits} unet_name loader node(s)")
            else:
                logger.info("[ComfyClient] diffusion_model=%s had no unet_name loader input (graph does not use a UNETLoader) — nothing to do.", diffusion_model)

        # PATH-NORMALIZATION (fix 2026-08-27, DEEPENED 2026-08-29, seen live):
        # recipe graphs exported from ComfyUI store model names WITH a subfolder
        # prefix, e.g. unet_name: "Krea2\\krea2_raw_int8_convrot.safetensors".
        # But the app downloads every model to the ROOT of its type folder
        # (models/diffusion_models/krea2_raw_int8_convrot.safetensors), so the
        # prefixed name never matches. The 2026-08-27 fix only handled TOP-LEVEL
        # inputs — it missed NESTED widget objects like the rgthree
        # "Power Lora Loader" node, whose entries look like
        #   "lora_1": {"on": true, "lora": "Krea2\\<file>.safetensors", "strength": 1}
        # (seen live 2026-08-28 19:29 run: ALL 7 LoRAs were silently skipped by
        # rgthree because of the prefix — the image generated from the RAW base
        # model with no LoRAs, destroying realism/nudity fidelity). Now the
        # normalization walks the ENTIRE inputs tree (dicts + lists, any depth)
        # and strips the prefix from EVERY model-file string it finds.
        _MODEL_EXT = (".safetensors", ".ckpt", ".pt", ".pth", ".bin", ".sft", ".gguf")

        def _strip_prefix(value: str) -> str | None:
            if not (isinstance(value, str) and value.lower().endswith(_MODEL_EXT)):
                return None
            if "\\" not in value and "/" not in value:
                return None
            base = value.replace("\\", "/").rsplit("/", 1)[-1].strip()
            return base if base and base != value else None

        def _deep_normalize(container: Any) -> int:
            hits = 0
            if isinstance(container, dict):
                for key, val in list(container.items()):
                    if isinstance(val, str):
                        base = _strip_prefix(val)
                        if base:
                            container[key] = base
                            hits += 1
                    elif isinstance(val, (dict, list)):
                        hits += _deep_normalize(val)
            elif isinstance(container, list):
                for idx, val in enumerate(container):
                    if isinstance(val, str):
                        base = _strip_prefix(val)
                        if base:
                            container[idx] = base
                            hits += 1
                    elif isinstance(val, (dict, list)):
                        hits += _deep_normalize(val)
            return hits

        norm_hits = 0
        for node in wf.values():
            norm_hits += _deep_normalize(node.get("inputs", {}))
        if norm_hits:
            logger.info("[ComfyClient] Normalized %d model-name input(s) by stripping subfolder prefixes (e.g. 'Krea2\\model.safetensors' -> 'model.safetensors') so they match the pod's root-of-type-folder layout — including nested widget values (rgthree Power Lora Loader etc.).", norm_hits)

        # LoRA trigger words appended to the positive prompt, if provided.
        trigger = params.get("lora_trigger")
        if trigger and positive_node_id and positive_node_id in wf:
            inputs = wf[positive_node_id].setdefault("inputs", {})
            text = str(inputs.get("text", ""))
            if trigger not in text:
                inputs["text"] = f"{text}, {trigger}".strip(", ")
                injected.append(f"lora_trigger '{trigger}' appended to node {positive_node_id}")

        logger.info("[ComfyClient] Parameter injection complete: %s (%d total).", "; ".join(injected) or "nothing to inject", len(injected))
        return wf

    @staticmethod
    def fingerprint(workflow: dict[str, Any]) -> None:
        """Log a one-line summary of the graph being submitted.

        DIAGNOSTIC (2026-09-01, user mandate, seen live 17:51:30 pod
        abxz5rus111que): ComfyUI accepted the workflow but never
        emitted a single progress event for 13 minutes (Krea-2 turbo
        set, 5 LoRAs). The dashboard had no record of which graph was
        submitted, so a postmortem was impossible. This fingerprints
        the graph so the next failure of the same shape leaves a
        permanent, greppable trail in dashboard.log.

        Logs ONE line containing:
        - the total node count
        - the class_type histogram (sorted)
        - the loader inputs (ckpt_name / unet_name / clip_name / vae_name)
        - the primary sampler's key parameters
        - the LoRA chain length + ordered LoRA filenames

        Pure logging; no mutation.
        """
        if not isinstance(workflow, dict) or not workflow:
            logger.info("[ComfyClient] GRAPH FINGERPRINT: <empty workflow>")
            return
        node_count = len(workflow)
        class_types: dict[str, int] = {}
        for node in workflow.values():
            if not isinstance(node, dict):
                continue
            ct = str(node.get("class_type") or "?")
            class_types[ct] = class_types.get(ct, 0) + 1
        # Primary sampler: the FIRST node whose class_type contains "sampler"
        # (KSampler, KSamplerAdvanced, SamplerCustom, etc.). Mirrors the
        # primary-sampler rule in inject_parameters (line 97).
        sampler: dict[str, Any] | None = next(
            (
                n for n in workflow.values()
                if isinstance(n, dict) and "sampler" in str(n.get("class_type", "")).lower()
            ),
            None,
        )
        sampler_summary = "(none)"
        if isinstance(sampler, dict):
            si = sampler.get("inputs", {}) or {}
            sampler_summary = (
                f"steps={si.get('steps')} cfg={si.get('cfg')} "
                f"sampler={si.get('sampler_name')}/{si.get('scheduler')} "
                f"denoise={si.get('denoise')}"
            )
        # Loader inputs (the files ComfyUI must be able to see).
        loaders: dict[str, str] = {}
        for node in workflow.values():
            if not isinstance(node, dict):
                continue
            ins = node.get("inputs", {}) or {}
            for field, key in (
                ("ckpt_name", "checkpoint"),
                ("unet_name", "diffusion"),
                ("clip_name", "clip"),
                ("vae_name", "vae"),
            ):
                if field in ins and isinstance(ins[field], str):
                    loaders[key] = ins[field]
        # LoRA chain: the ordered list of LoRA filenames (graph order is
        # not a chain by itself, but the LoRA chain LENGTH is the key
        # diagnostic — if it diverges from the queued count we have the
        # double-insert bug).
        lora_names: list[str] = [
            v for v in [
                (n.get("inputs") or {}).get("lora_name")
                for n in workflow.values()
                if isinstance(n, dict) and n.get("class_type") == "LoraLoader"
            ] if isinstance(v, str)
        ]
        logger.info(
            "[ComfyClient] GRAPH FINGERPRINT: %d node(s), class_types=%s, loaders=%s, sampler=%s, lora_chain=%d (%s)",
            node_count, sorted(class_types.items()), loaders, sampler_summary, len(lora_names), lora_names,
        )

    async def _diag_pod_progress_state(self) -> str:
        """Fetch ComfyUI's /system_stats so a watchdog can name the cause of a stall.

        DIAGNOSTIC (2026-09-01, user mandate, seen live 17:51:30 pod
        abxz5rus111que): the FIRST-EVENT and LONG-WINDOW watchdogs in
        listen_progress need a one-line cause description when they
        fire. ComfyUI's `/system_stats` returns per-device VRAM (used
        + total) and any python/load errors that are recent. A typical
        "model load still progressing" line looks like
        `VRAM 3.2/24.0 GB (model load still progressing)`. A typical
        "sampling stalled" line looks like `VRAM 23.8/24.0 GB (sampling
        stalled, GPU 0 at 0% util)`. Never raises: a network or
        serialization error returns a short "diag unavailable" string.
        """
        try:
            import httpx  # noqa: WPS433
        except ImportError:
            return "diag unavailable (httpx not importable)"
        try:
            async with httpx.AsyncClient(timeout=5.0, headers=self._headers or None) as hc:
                resp = await hc.get(f"{self.base_url}/system_stats")
            if resp.status_code != 200:
                return f"diag unavailable (/system_stats returned HTTP {resp.status_code})"
            stats = resp.json()
        except Exception as exc:
            return f"diag unavailable ({exc.__class__.__name__}: {exc})"
        # Build a one-line human-readable summary.
        vram_lines: list[str] = []
        try:
            for dev in (stats.get("devices") or []):
                used = float(dev.get("vram_used") or 0) / (1024 ** 3)
                total = float(dev.get("vram_total") or 0) / (1024 ** 3)
                vram_lines.append(f"{used:.1f}/{total:.1f} GB")
        except Exception:
            pass
        vram = ", ".join(vram_lines) or "unknown"
        return f"VRAM [{vram}]"

    async def _prompt_completed(self, prompt_id: str) -> bool:
        """True if ComfyUI's /history shows the prompt finished with outputs.

        FALSE-STALL GUARD (fix 2026-09-13, seen live 14:16/14:22 runs): the
        pod-side log proved the generation COMPLETED on the pod ("Prompt
        executed in 33-35 s") while the dashboard's event stream went quiet
        and the 120 s stall watchdog fired a FALSE alarm with "VRAM 0.0"
        (the model was already unloaded by then). Before declaring a stall,
        ask /history: if the prompt has outputs (or a completed status), the
        generation actually succeeded — the caller should download the image,
        not fail. Never raises: any error returns False (treat as a stall).
        """
        try:
            resp = await self._http.get(f"{self.base_url}/history/{prompt_id}")
            if resp.status_code != 200:
                return False
            history = resp.json().get(prompt_id, {})
            outputs = history.get("outputs") or {}
            status = history.get("status") or {}
            if outputs:
                return True
            return bool(status.get("completed") is True or status.get("status_str") == "success")
        except Exception:
            return False

    async def _prompt_history_status(self, prompt_id: str) -> tuple[Optional[str], str]:
        """Return ("completed" | "failed" | None, real_error_message) from /history.

        ERROR-SURFACING FIX (2026-09-24, seen live: 10+ pods in one day): ComfyUI
        records a FAILED prompt in /history with status.status_str == "error" and
        the full exception in status.messages — but the dashboard only ever
        checked /history for COMPLETION, so an instant workflow failure (e.g.
        "clip input is invalid: None", "Prompt executed in 0.13 s") surfaced as a
        vague 120 s "Progress stalled ... VRAM [0.0]" instead of the real error,
        and the AI's self-correct loop fixed the wrong thing every retry. This
        reads the REAL status so the caller can fail fast with the actual cause.
        Never raises: any error returns (None, "").
        """
        try:
            resp = await self._http.get(f"{self.base_url}/history/{prompt_id}")
            if resp.status_code != 200:
                return None, ""
            history = resp.json().get(prompt_id, {})
            outputs = history.get("outputs") or {}
            status = history.get("status") or {}
            if outputs:
                return "completed", ""
            if status.get("status_str") == "error":
                err = ""
                for m in status.get("messages") or []:
                    if isinstance(m, (list, tuple)) and m and m[0] == "execution_error":
                        payload = m[1] if len(m) > 1 else {}
                        err = f"{payload.get('exception_type')}: {payload.get('exception_message')}"
                        break
                return "failed", err or "unknown ComfyUI execution error"
            if status.get("completed") is True or status.get("status_str") == "success":
                return "completed", ""
            return None, ""
        except Exception:
            return None, ""

    # ComfyUI loader node class + its input field that lists the model files for
    # each models/ folder type. The loader-schema endpoint is the CANONICAL source
    # of what ComfyUI can actually load; on some ComfyUI builds /object_info/{type}
    # returns {} for loras while the LoraLoader schema lists every file (verified
    # live 2026-09-01: /object_info/loras returned {} but /object_info/LoraLoader
    # listed all the LoRAs). Mirrors runpod_manager._probe_models_ready mapping.
    _TYPE_LOADER_LOOKUP: dict[str, tuple[str, str]] = {
        "checkpoints": ("CheckpointLoaderSimple", "ckpt_name"),
        "diffusion_models": ("UNETLoader", "unet_name"),
        "text_encoders": ("CLIPLoader", "clip_name"),
        "vae": ("VAELoader", "vae_name"),
        "loras": ("LoraLoader", "lora_name"),
        "upscale_models": ("UpscaleModelLoader", "model_name"),
        "controlnet": ("ControlNetLoader", "control_net_name"),
    }

    @staticmethod
    def _extract_loader_names(data: dict[str, Any], loader_class: str, input_field: str) -> list[str]:
        """Pull the file list for a loader input from a /object_info node schema.

        data is the JSON of /object_info/{loader_class}: a dict keyed by class
        name whose value has input.required.{input_field} = [options, {tooltip}].
        Returns the sorted file list (strings only), or [] when not present.
        """
        for cls, schema in data.items():
            if not isinstance(schema, dict) or str(cls) != loader_class:
                continue
            opt = ((schema.get("input") or {}).get("required") or {}).get(input_field)
            if isinstance(opt, list) and opt and isinstance(opt[0], list):
                return sorted({n for n in opt[0] if isinstance(n, str) and n})
        return []

    async def list_loras(self) -> list[str]:
        """Ask ComfyUI which LoRA files it can ACTUALLY see on the pod.

        Delegates to list_models_by_type('loras') so it uses the LoraLoader node
        schema (the reliable source) instead of /object_info/loras, which returns
        {} on some ComfyUI builds (fix 2026-09-01, seen live: the boot probe via
        /object_info/LoraLoader saw the LoRAs while /object_info/loras said 0).
        """
        return await self.list_models_by_type("loras")

    @staticmethod
    def insert_lora_chain(
        workflow: dict[str, Any],
        lora_names: list[str],
        strength: float = 0.8,
        strengths: dict[str, float] | None = None,
    ) -> list[str]:
        """Insert LoraLoader nodes between the checkpoint and everything else.

        The shipped workflow templates contain NO LoraLoader node, so queued
        LoRAs used to silently do nothing. This rewires the graph:

            CheckpointLoader --model--> LoraLoader #1 --model--> ... --> KSampler
                              --clip -->             --clip--> ... --> CLIPTextEncode(s)

        Every existing reference to the checkpoint's MODEL output ([id,0]) or
        CLIP output ([id,1]) is redirected to the LAST LoRA in the chain; the
        VAE reference ([id,2]) is left untouched. Returns the names actually
        inserted (empty when nothing could be wired up).

        PER-LORA STRENGTHS (2026-09-25, user-approved blind-spot fix): the
        single `strength` applies to every LoRA in the chain, which made slider
        experiments impossible (an NSFW enforcer at 0.8 forced the tested
        slider LoRA to 0.8 too). `strengths` maps filename -> strength and
        OVERRIDES `strength` per LoRA (missing names fall back to `strength`).
        Negative values are allowed (ComfyUI LoraLoader accepts them; slider
        LoRAs use the negative direction deliberately).
        """
        strengths = strengths or {}
        if not lora_names:
            return []

        # Find the checkpoint loader node (the one carrying ckpt_name/unet_name).
        ckpt_id = None
        for node_id, node in workflow.items():
            inputs = node.get("inputs", {})
            if "ckpt_name" in inputs or "unet_name" in inputs:
                ckpt_id = node_id
                break
        if ckpt_id is None:
            logger.warning(
                "[ComfyClient] Cannot insert LoRA chain: no checkpoint loader node found "
                "(expected a node with a ckpt_name/unet_name input among %d nodes). LoRAs NOT applied.",
                len(workflow),
            )
            return []

        # Re-key every existing reference to the checkpoint's model/clip outputs.
        rewired = 0
        for node in workflow.values():
            for key, value in node.get("inputs", {}).items():
                if isinstance(value, list) and len(value) == 2 and str(value[0]) == str(ckpt_id):
                    if value[1] in (0, 1):
                        rewired += 1

        inserted: list[str] = []
        next_id = 9001  # high fixed ids can never collide with template node ids

        # UNETLoader (Krea-2 diffusion) has only ONE output: MODEL (0). It has
        # NO CLIP output, so the LoRA's clip input must come from the CLIPLoader
        # node (the graph's text-encoder node, clip_name), not from [ckpt_id,1].
        base_node = workflow.get(ckpt_id, {})
        is_unet = ("unet_name" in (base_node.get("inputs") or {})) or (
            "UNETLoader" in str(base_node.get("class_type", ""))
        )
        clip_source: list[Any]
        if is_unet:
            clip_id = next(
                (nid for nid, nd in workflow.items()
                 if isinstance(nd, dict) and "clip_name" in (nd.get("inputs") or {})),
                None,
            )
            clip_source = [clip_id, 0] if clip_id is not None else None
            if clip_source is None:
                logger.warning(
                    "[ComfyClient] UNET base (Krea-2) but NO CLIPLoader node found - "
                    "LoRA chain clip input will be left disconnected.",
                )
        else:
            clip_source = [ckpt_id, 1]

        prev_model: list[Any] = [ckpt_id, 0]
        prev_clip: list[Any] = list(clip_source) if clip_source is not None else []
        applied: list[tuple[str, float]] = []
        for name in lora_names:
            nid = str(next_id)
            next_id += 1
            # PER-LORA STRENGTH (2026-09-25): the mapping overrides the shared
            # default; a bad value falls back to `strength` rather than killing
            # the chain.
            try:
                lora_strength = float(strengths.get(name, strength))
            except (TypeError, ValueError):
                lora_strength = float(strength)
            applied.append((name, lora_strength))
            lora_inputs: dict[str, Any] = {
                "lora_name": name,
                "strength_model": lora_strength,
                "strength_clip": lora_strength,
                "model": prev_model,
            }
            if prev_clip:
                lora_inputs["clip"] = prev_clip
            workflow[nid] = {"class_type": "LoraLoader", "inputs": lora_inputs}
            prev_model = [nid, 0]
            if prev_clip:
                prev_clip = [nid, 1]
            inserted.append(name)

        last_id = prev_model[0]
        for node in workflow.values():
            if node.get("class_type") == "LoraLoader" and node["inputs"]["model"][0] == str(ckpt_id):
                continue  # the chain itself already points at the right place
            for key, value in node.get("inputs", {}).items():
                if isinstance(value, list) and len(value) == 2 and str(value[0]) == str(ckpt_id):
                    if value[1] == 0:
                        node["inputs"][key] = [last_id, 0]
                    elif value[1] == 1:
                        node["inputs"][key] = [last_id, 1]

        logger.info(
            "[ComfyClient] LoRA chain inserted after base loader node %s (UNET=%s): %s; %d model/clip reference(s) rewired.",
            ckpt_id, is_unet,
            ", ".join(f"{n}@{s:.2f}" for n, s in applied) or "(none)",
            rewired,
        )
        return inserted

    async def object_info(self, max_age_s: float = 300.0) -> dict[str, Any]:
        """The pod's FULL /object_info — every node class and its input schema.

        Used by the graph pre-flight (backend/graph_validate.py) to confirm that
        a graph's node classes actually exist on this ComfyUI build, and to read
        each loader's model-file enum. Cached per pod URL for `max_age_s` seconds
        so a burst of jobs costs one round trip. Returns {} when the schema
        cannot be read — callers MUST treat an empty dict as "unknown", never as
        "the pod has no nodes".
        """
        import time as _time
        cached = _OBJECT_INFO_CACHE.get(self.base_url)
        if cached and (_time.time() - cached[0]) < max_age_s and cached[1]:
            return cached[1]
        for endpoint in ("/object_info", "/api/object_info"):
            try:
                resp = await self._http.get(f"{self.base_url}{endpoint}")
                if resp.status_code != 200:
                    logger.warning("[ComfyClient] %s returned HTTP %d — node-schema pre-flight will be skipped.", endpoint, resp.status_code)
                    continue
                data = resp.json() or {}
                if isinstance(data, dict) and data:
                    _OBJECT_INFO_CACHE[self.base_url] = (_time.time(), data)
                    logger.info("[ComfyClient] /object_info read: %d node class(es) available on the pod.", len(data))
                    return data
            except Exception as exc:
                logger.warning("[ComfyClient] %s fetch failed (%s) — node-schema pre-flight will be skipped.", endpoint, exc)
        return cached[1] if cached else {}

    async def list_models_by_type(self, model_type: str) -> list[str]:
        """Ask ComfyUI which files it can ACTUALLY see for a model type.

        `model_type` is a ComfyUI models/ subfolder: checkpoints, diffusion_models,
        text_encoders, vae, loras, upscale_models, controlnet, clip, embeddings.

        PRIMARY SOURCE (fix 2026-09-01, seen live): the loader node's schema
        (/object_info/{loader_class}), because some ComfyUI builds answer
        /object_info/loras with {} while the LoraLoader schema lists every file.
        This matches what the boot probe reads (runpod_manager._probe_models_ready).
        Falls back to the legacy /object_info/{model_type} folder listing.

        RETRY-AWARE (same reason as list_checkpoints): ComfyUI's /object_info
        response is built from a FOLDER SCAN that lags the actual file write by
        a moment. Loops for ~60 s so a just-finished download is re-scanned and
        seen before we give up. Returns [] when unreachable or when nothing is
        installed.
        """
        import asyncio
        import time as _time

        loader_info = ComfyClient._TYPE_LOADER_LOOKUP.get(model_type)
        loader_class, input_field = loader_info if loader_info else (None, None)

        endpoints: list[str] = []
        if loader_class:
            endpoints.append(f"/api/object_info/{loader_class}")
            endpoints.append(f"/object_info/{loader_class}")
        endpoints.append(f"/api/object_info/{model_type}")
        endpoints.append(f"/object_info/{model_type}")

        deadline = _time.time() + 60
        while _time.time() < deadline:
            for endpoint in endpoints:
                try:
                    resp = await self._http.get(f"{self.base_url}{endpoint}")
                    if resp.status_code != 200:
                        continue
                    data = resp.json() or {}
                    names: list[str] = []
                    try:
                        names = ComfyClient._extract_loader_names(data, loader_class or "", input_field or "")
                    except Exception:
                        names = []
                    if not names:
                        # Legacy folder listing: the payload keys ARE the filenames.
                        # Only treat it that way when the payload is NOT a loader
                        # node schema (schema keys are class names).
                        is_schema = loader_class is not None and loader_class in data
                        if not is_schema:
                            names = [k for k in data.keys() if isinstance(k, str)]
                    if names:
                        return sorted({n for n in names if n})
                except Exception as exc:
                    logger.info("[ComfyClient] %s list %s failed: %s.", model_type, endpoint, exc)
            await asyncio.sleep(10)
        return []

    async def list_checkpoints(self) -> list[str]:
        """Ask ComfyUI which checkpoint files it can ACTUALLY see on the pod.

        Returns [] when unreachable or when nothing is installed (e.g. a model
        download failed) — callers use this to substitute a working checkpoint
        instead of letting ComfyUI reject the whole prompt.

        RETRY-AWARE (fixed 2026-08-25): ComfyUI's /object_info response is
        built from a FOLDER SCAN that lags the actual file write by a moment.
        The live log showed a freshly-downloaded checkpoint (100%, 4.2 GB on
        disk) listed as "0 checkpoints" — the file existed but the scan hadn't
        caught up, so generation used the workflow-default name and ComfyUI
        rejected it. This loops up to 6 times over ~60 s so a just-finished
        download is re-scanned and seen before we give up.
        """
        import asyncio
        import time as _time

        deadline = _time.time() + 60
        while _time.time() < deadline:
            for endpoint in ("/api/object_info/checkpoints", "/object_info/checkpoints"):
                try:
                    resp = await self._http.get(f"{self.base_url}{endpoint}")
                    if resp.status_code == 200:
                        names = sorted((resp.json() or {}).keys())
                        if names:
                            return names
                except Exception as exc:
                    logger.info("[ComfyClient] Checkpoint list %s failed: %s.", endpoint, exc)
            # Nothing yet — ComfyUI's folder scan may not have caught up with a
            # just-finished download. Wait and re-probe.
            await asyncio.sleep(10)
        return []

    # ------------------------------------------------------------------ Submit

    async def fix_enum_values(self, workflow: dict[str, Any]) -> dict[str, Any]:
        """Normalize sampler/scheduler values against the pod's REAL enums.

        FIX 2026-09-25 (seen live run ag_49b75d7b711d): the AI wrote
        scheduler 'sgmuniform' but ComfyUI requires 'sgm_uniform' — the whole
        workflow was rejected with HTTP 400 and the run burned a self-correct
        round-trip (the app's own error message even listed the valid values).
        Before every submission, the pod's /object_info enum for each sampler
        node is fetched and every sampler_name/scheduler value is matched
        IGNORING underscores, dashes, and case ('sgmuniform' == 'sgm_uniform',
        'dpmpp2m' == 'dpmpp_2m'). An unmatched value falls back to the pod's
        first listed option and the substitution is logged loudly — a wrong
        sampler name must never kill an otherwise-valid generation.
        """
        def _canon(s: Any) -> str:
            return re.sub(r"[^a-z0-9]", "", str(s).lower())

        # Only the sampler-class nodes carry these fields; fetch each distinct
        # class's schema once (small per-class GETs, not the multi-MB full map).
        classes = {
            str(node.get("class_type") or "")
            for node in workflow.values()
            if isinstance(node, dict) and "sampler" in str(node.get("class_type", "")).lower()
        }
        enums: dict[str, dict[str, list[str]]] = {}
        for cls in classes:
            if not cls:
                continue
            # PER-POD ENUM CACHE (speed fix 2026-11-26): the sampler/scheduler
            # option lists for a node class do not change while a pod runs, so
            # reuse this pod's already-fetched lists and skip the round trip.
            _cached_enums = _SAMPLER_ENUM_CACHE.get(self.base_url, {}).get(cls)
            if _cached_enums is not None:
                enums[cls] = _cached_enums
                continue
            try:
                resp = await self._http.get(f"{self.base_url}/object_info/{cls}")
                if resp.status_code != 200:
                    logger.warning("[ComfyClient] /object_info/%s returned HTTP %d — enum validation skipped for it.", cls, resp.status_code)
                    continue
                info = (resp.json() or {}).get(cls) or {}
                required = (info.get("input") or {}).get("required") or {}
                field_enums: dict[str, list[str]] = {}
                for field in ("sampler_name", "scheduler"):
                    spec = required.get(field)
                    if isinstance(spec, (list, tuple)) and spec and isinstance(spec[0], list):
                        opts = spec[0]
                        if opts and all(isinstance(o, str) for o in opts):
                            field_enums[field] = opts
                if field_enums:
                    enums[cls] = field_enums
            except Exception as exc:
                logger.warning("[ComfyClient] /object_info/%s fetch failed (%s) — enum validation skipped for it.", cls, exc)
        if not enums:
            return workflow
        # PERSIST the freshly fetched enums for this pod so the next job on the
        # same pod skips the round trip (speed fix 2026-11-26).
        _SAMPLER_ENUM_CACHE.setdefault(self.base_url, {}).update(enums)
        fixed = 0
        for node_id, node in workflow.items():
            if not isinstance(node, dict):
                continue
            cls = str(node.get("class_type") or "")
            field_enums = enums.get(cls)
            if not field_enums:
                continue
            node_inputs = node.setdefault("inputs", {})
            for field, options in field_enums.items():
                value = node_inputs.get(field)
                if value is None or value in options:
                    continue
                match = next((o for o in options if _canon(o) == _canon(value)), None)
                if match is None:
                    match = options[0]
                    logger.warning(
                        "[ComfyClient] Node %s (%s) field '%s': value '%s' matches NO allowed option %s — falling back to '%s'.",
                        node_id, cls, field, value, options[:9], match,
                    )
                else:
                    logger.info("[ComfyClient] Node %s (%s) field '%s': normalized '%s' -> '%s'.", node_id, cls, field, value, match)
                node_inputs[field] = match
                fixed += 1
        if fixed:
            logger.info("[ComfyClient] Enum validation normalized %d sampler/scheduler value(s) against the pod's real enums.", fixed)
        return workflow

    async def upload_image(self, local_path: Path, name: str | None = None) -> str:
        """Upload a local image to the pod's ComfyUI input folder.

        ComfyUI's built-in /upload/image endpoint accepts a multipart form with
        the file under the field "image" (plus optional "subfolder", "type",
        "overwrite") and returns {"name", "subfolder", "type"}. The returned
        "name" (with its subfolder prefix when present) is the value a
        LoadImage node's "image" input must use.

        Used by the reference-image feature (user request 2026-10-02): the
        picture the user wants to mimic is uploaded here, then referenced by a
        LoadImage node in the built graph.
        """
        local_path = Path(local_path)
        if not local_path.is_file():
            raise RuntimeError(f"Reference image not found on disk: {local_path}")
        upload_name = name or local_path.name
        try:
            with local_path.open("rb") as fh:
                files = {"image": (upload_name, fh, "application/octet-stream")}
                data = {"overwrite": "true", "type": "input"}
                resp = await self._http.post(f"{self.base_url}/upload/image", files=files, data=data)
        except Exception as exc:
            logger.error("[ComfyClient] Reference-image upload FAILED for %s: %s", upload_name, exc)
            raise RuntimeError(f"Could not upload the reference image to the pod: {exc}") from exc
        if resp.status_code != 200:
            logger.error("[ComfyClient] /upload/image returned HTTP %d (expected 200). Body: %s", resp.status_code, resp.text[:1000])
            raise RuntimeError(f"ComfyUI rejected the reference-image upload (HTTP {resp.status_code}).")
        try:
            body = resp.json()
        except ValueError:
            body = {}
        stored = str(body.get("name") or upload_name)
        subfolder = str(body.get("subfolder") or "")
        # LoadImage's "image" input is the name WITH the subfolder prefix when present.
        ref = f"{subfolder}/{stored}" if subfolder else stored
        logger.info(
            "[ComfyClient] Uploaded reference image '%s' to the pod (stored as '%s', type=%s).",
            upload_name, ref, body.get("type") or "input",
        )
        return ref

    async def submit_workflow(self, workflow: dict[str, Any]) -> str:
        """POST the workflow to /prompt and return the prompt_id."""
        # ENUM VALIDATION (fix 2026-09-25, seen live run ag_49b75d7b711d): a
        # misspelled scheduler ('sgmuniform' vs 'sgm_uniform') got the WHOLE
        # workflow rejected with HTTP 400. Normalize against the pod's real
        # enums BEFORE the POST so a wrong name can never kill a generation.
        try:
            workflow = await self.fix_enum_values(workflow)
        except Exception as exc:
            logger.warning("[ComfyClient] Enum validation crashed (%s) — submitting the workflow unchanged.", exc)
        # GRAPH FINGERPRINT (diagnostic, 2026-09-01, user mandate, seen live
        # 17:51:30 pod abxz5rus111que): ComfyUI accepted the workflow but
        # never started executing it for 13 minutes. The dashboard had no
        # record of WHICH graph was submitted, so we couldn't distinguish
        # "model load stuck" from "graph structurally invalid" from "ComfyUI
        # process died mid-load". This logs the EXACT graph so the next
        # failure of this shape is diagnosable from dashboard.log alone.
        ComfyClient.fingerprint(workflow)
        # Remember the graph so listen_progress can label executing nodes with
        # their class_type (user request 2026-09-26).
        self._last_workflow = workflow
        # A new submission is a NEW run: forget the previous run's prefetched
        # pieces and start the "finished segment" clock from now.
        self._prefetched_segments.clear()
        self._segment_sizes.clear()
        self._announced_pieces.clear()
        self._submitted_at = time.time()
        self._last_prefetch_ts = 0.0
        self._has_video_output = any(
            isinstance(node, dict) and node.get("class_type") == "VHS_VideoCombine"
            for node in workflow.values()
        )
        payload = {"prompt": workflow, "client_id": self.client_id}
        resp = await self._http.post(f"{self.base_url}/prompt", json=payload)
        if resp.status_code != 200:
            # ComfyUI returns validation errors in the body — log them fully.
            logger.error("[ComfyClient] /prompt returned HTTP %d (expected 200). Body: %s", resp.status_code, resp.text[:2000])
            # STRUCTURED ERROR (fix 2026-08-27, seen live): when a custom node
            # is missing, ComfyUI answers 400 with a body like
            #   {"error": {"type": "missing_node_type", "message": "Node 'Text
            #   Multiline' not found...", "extra_info": {"class_type": "Text
            #   Multiline"}}}
            # Parse it so the caller can surface an ACTIONABLE message (which
            # node is missing) instead of a raw httpx "400 Bad Request".
            try:
                body = resp.json()
                err = body.get("error") or {}
                etype = err.get("type") or ""
                emsg = err.get("message") or ""
                extra = err.get("extra_info") or {}
                missing_cls = extra.get("class_id") or extra.get("class_type") or ""
                if etype == "missing_node_type" or "not found" in emsg.lower():
                    node_name = missing_cls or emsg
                    raise RuntimeError(
                        f"ComfyUI is missing a custom node: '{node_name}'. "
                        "The pack that provides it did not install on the pod. "
                        "Terminate the pod, fix the custom-node install, and relaunch."
                    )
            except (ValueError, KeyError, TypeError):
                pass  # not JSON or not the missing-node shape — fall through
            resp.raise_for_status()
        data = resp.json()
        prompt_id = data.get("prompt_id")
        if not prompt_id:
            logger.error("[ComfyClient] /prompt response had no prompt_id. Full response: %s", data)
            raise RuntimeError("ComfyUI did not return a prompt_id")
        logger.info("[ComfyClient] Workflow submitted. prompt_id=%s, %d node(s) in graph.", prompt_id, len(workflow))
        note_prompt_event(prompt_id, "accepted", seen_ts=time.time())
        _mgr = _manager_for(self.base_url)
        _pod = str(getattr(getattr(_mgr, "state", None), "pod_id", "") or "")
        _times_record(prompt_id)["pod_id"] = _pod  # the pod whose clock stamps this prompt
        # POD-SIDE LOG ARCHIVE (2026-09-01, user mandate): record the prompt_id
        # in the archive's meta.json so a postmortem can correlate the
        # submitted graph with the pod's logs.
        try:
            from backend.pod_logs_archive import record_prompt_id as _archive_record
            _archive_record(prompt_id, _pod)
        except Exception:
            pass  # archive is best-effort; never block a submit
        return prompt_id

    async def cancel_prompt(self, prompt_id: str) -> None:
        """Ask ComfyUI to cancel a queued or running prompt (generation queue cancel).

        POST /queue {"delete": [prompt_id]} removes a WAITING prompt only; a running one needs
        POST /interrupt. Older ComfyUI ignores the interrupt body and stops whatever runs, so it
        is sent only when /queue shows OUR prompt is the running one. Best-effort: a failure is
        logged, never raised — the caller marks the job cancelled regardless.
        """
        _CANCELLED_PROMPTS.add(str(prompt_id))
        # A resubmitted prompt runs under a new id (alias_prompt).
        ids = [str(prompt_id)] + [new for new, orig in _PROMPT_ALIAS.items() if orig == str(prompt_id)]
        try:
            resp = await self._http.post(f"{self.base_url}/queue", json={"delete": ids})
            if resp.status_code != 200:
                logger.warning("[ComfyClient] Cancel prompt %s returned HTTP %d (expected 200). Body: %s", prompt_id, resp.status_code, resp.text[:500])
            else:
                logger.info("[ComfyClient] Cancel request sent for prompt %s.", prompt_id)
        except Exception as exc:
            logger.warning("[ComfyClient] Cancel prompt %s FAILED: %s", prompt_id, exc)
        try:
            resp = await self._http.get(f"{self.base_url}/queue", timeout=10.0)
            if resp.status_code != 200:
                logger.warning("[ComfyClient] Could not read the pod queue to stop prompt %s: HTTP %d (expected 200).", prompt_id, resp.status_code)
                return
            running = [str(item[1]) for item in (resp.json() or {}).get("queue_running") or []
                       if isinstance(item, list) and len(item) > 1]
            ours = next((r for r in running if r in ids), "")
            if not ours:
                logger.info("[ComfyClient] Prompt %s is not running on the pod (running: %s) - no interrupt sent.", prompt_id, running or "nothing")
                return
            resp = await self._http.post(f"{self.base_url}/interrupt", json={"prompt_id": ours})
            if resp.status_code != 200:
                logger.warning("[ComfyClient] Interrupt of prompt %s returned HTTP %d (expected 200).", ours, resp.status_code)
            else:
                logger.info("[ComfyClient] Interrupted the running prompt %s.", ours)
        except Exception as exc:
            logger.warning("[ComfyClient] Interrupt of prompt %s FAILED: %s", prompt_id, exc)

    # ------------------------------------------------------------------ Progress streaming

    @asynccontextmanager
    async def _progress_ws(self, ws_url: str, attempts: int = 3, backoff_s: float = 5.0):
        """Open the progress websocket with a SHORT connect retry.

        RELIABILITY FIX (2026-09-23, seen live job qj_602b9bd2ee55): the RunPod
        proxy occasionally answers the websocket open with 'timed out during
        opening handshake' right after the previous job's outputs downloaded —
        a transient proxy blip that used to FAIL the whole queued job and burn
        an AI self-correct round-trip. Retry the CONNECT a few times with a
        short backoff. This is a connection-establishment retry only — it never
        kills a download or terminates a pod (AGENTS.md 5a thresholds are
        untouched; the generation watchdogs are unchanged).
        """
        last_exc: Exception | None = None
        ws = None
        # Reuse one TLS setup; a ws:// address must get no ssl argument at all.
        tls = {"ssl": shared_tls.websocket_context()} if ws_url.lower().startswith("wss://") else {}
        for attempt in range(1, attempts + 1):
            try:
                if self._headers:
                    # Provider needs auth headers on the websocket handshake too.
                    ws = await websockets.connect(
                        ws_url, max_size=50 * 1024 * 1024,
                        additional_headers=self._headers, open_timeout=60, **tls,
                    )
                else:
                    ws = await websockets.connect(ws_url, max_size=50 * 1024 * 1024, **tls)
                break
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                logger.warning(
                    "[ComfyClient] Progress websocket connect attempt %d/%d failed: %s",
                    attempt, attempts, exc,
                )
                if attempt < attempts:
                    await asyncio.sleep(backoff_s)
        if ws is None:
            raise last_exc if last_exc else RuntimeError("Progress websocket could not be opened.")
        try:
            yield ws
        finally:
            await ws.close()

    async def listen_progress(
        self,
        prompt_id: str,
        on_event: Optional[Callable[[dict[str, Any]], None]] = None,
        timeout: float = 3600.0,
        first_event_timeout: float = 120.0,
    ) -> list[dict[str, Any]]:
        """Connect to ComfyUI's WebSocket and stream progress until this prompt finishes.

        on_event is called with each normalized event dict (for relaying to the
        dashboard). Returns the list of collected events. Logs only on change.

        first_event_timeout (fix 2026-09-01, seen live 2026-08-31 23:11/23:28):
        ComfyUI ACCEPTED the workflow (HTTP 200, prompt_id returned) but NEVER
        started executing it — zero progress/executing events for 3+ minutes.
        Root cause: a Krea-2 "checkpoint" loaded via CheckpointLoaderSimple
        hangs forever on the model load. If NO event arrives within
        first_event_timeout after the stream connects, raise a clear error so
        the user/AI sees "ComfyUI accepted the workflow but never started
        executing it" instead of a silent hang.
        """
        if not prompt_id:
            raise RuntimeError(
                "Internal error: listen_progress was called without a prompt_id — the workflow "
                "submission did not return one. This is a dashboard bug (submit_workflow must "
                "return the real prompt_id), not a pod problem."
            )
        ws_url = f"{self.base_url.replace('https://', 'wss://').replace('http://', 'ws://')}/ws?clientId={self.client_id}"
        events: list[dict[str, Any]] = []
        # PRE-CONNECT HISTORY CHECK (fix 2026-09-24, seen live: 10+ pods): a
        # workflow that fails INSTANTLY on the pod (e.g. a raw Krea-2 UNET loaded
        # via CheckpointLoaderSimple — "clip input is invalid: None", "Prompt
        # executed in 0.13 s") sends its execution_error event BEFORE this stream
        # connects, so the dashboard saw zero events and the 120 s stall watchdog
        # mislabeled the instant failure as a "stall". Ask /history FIRST: if the
        # prompt already finished or already failed, handle it NOW with the REAL
        # error instead of waiting out any watchdog. Thresholds untouched (5a).
        pre_status, pre_err = await self._prompt_history_status(prompt_id)
        if pre_status == "failed":
            logger.error(
                "[ComfyClient] Prompt %s ALREADY FAILED on the pod before the progress stream connected. Real error: %s",
                prompt_id, pre_err,
            )
            raise RuntimeError(
                f"ComfyUI failed this workflow immediately (the error landed before the progress stream connected): {pre_err}"
            )
        if pre_status == "completed":
            logger.info(
                "[ComfyClient] Prompt %s already COMPLETED on the pod before the stream connected — skipping the wait, the caller can download the outputs.",
                prompt_id,
            )
            return events
        logger.info("[ComfyClient] Connecting to progress stream at %s ...", ws_url)

        deadline = (asyncio.get_event_loop().time() + timeout) if timeout else None
        first_event_deadline = asyncio.get_event_loop().time() + first_event_timeout
        last_step = -1
        saw_any_event = False
        progress_stall_seconds = 120.0
        last_event_ts = time.time()
        _prev_n = 0
        _prev_last_ts = 0.0
        _prev_notified_ts = 0.0
        _preview_bad_logged = False
        completed = False
        reconnect_attempts = 0
        _max_reconnects = 20
        _ev_box: dict[str, Any] = {"ev": None, "alive_logged": False, "dead_logged": False, "unread_logged": False}

        async def _evidence_says_stuck(silent_s: float) -> tuple[bool, str]:
            """STALL EVIDENCE (user decision 2026-12-22): True only when the pod showed NO sign
            of work (GPU idle, VRAM flat, ComfyUI log silent) for DEAD_EVIDENCE_SECONDS in a row,
            or when the evidence cannot be read at all (then the old silence rule applies).
            Returns (stuck, dead-evidence text for the error message)."""
            ev = _ev_box["ev"]
            if ev is None:
                ev = _ev_box["ev"] = _PodEvidence(self.base_url)
            state, why = await ev.check()
            if state == "unreadable":
                if not _ev_box["unread_logged"]:
                    _ev_box["unread_logged"] = True
                    logger.warning(
                        "[ComfyClient] Prompt %s: no progress events for %.0f s and could not check pod evidence: %s - falling back to the silence rule.",
                        prompt_id, silent_s, why,
                    )
                return True, ""
            if state == "dead":
                if not _ev_box["dead_logged"]:
                    _ev_box["dead_logged"] = True
                    logger.error(
                        "[ComfyClient] Prompt %s: all signs dead since %s (%s).",
                        prompt_id, time.strftime("%H:%M:%S", time.localtime(ev.last_alive_ts or time.time())), ev.dead_text(),
                    )
                return True, ev.dead_text()
            _ev_box["dead_logged"] = False
            if not _ev_box["alive_logged"]:
                _ev_box["alive_logged"] = True
                logger.info(
                    "[ComfyClient] No progress events for %.0f s, but %s - still working.", silent_s, why,
                )
            return False, ""

        try:
            while True:
                if deadline is not None and asyncio.get_event_loop().time() >= deadline:
                    break
                try:
                    async with self._progress_ws(ws_url) as ws:
                        logger.info("[ComfyClient] Progress stream connected. Waiting for events for prompt %s ...", prompt_id)

                        while True:
                            if str(prompt_id) in _CANCELLED_PROMPTS or _PROMPT_ALIAS.get(str(prompt_id)) in _CANCELLED_PROMPTS:
                                logger.info("[ComfyClient] Prompt %s was cancelled - no longer waiting for it.", prompt_id)
                                raise RuntimeError("The generation was cancelled.")
                            remaining = (deadline - asyncio.get_event_loop().time()) if deadline is not None else 30.0
                            if remaining <= 0:
                                logger.error("[ComfyClient] Generation timed out after %.0f s for prompt %s.", timeout, prompt_id)
                                completed = True
                                break
                            try:
                                raw = await asyncio.wait_for(ws.recv(), timeout=min(remaining, 30.0))
                            except asyncio.TimeoutError:
                                # FIRST-EVENT WATCHDOG (fix 2026-09-01): if ComfyUI
                                # accepted the workflow but never started executing it
                                # (no progress/executing/execution_* event), fail loudly
                                # instead of hanging silently for the whole timeout.
                                if not saw_any_event and asyncio.get_event_loop().time() > first_event_deadline:
                                    # STALL EVIDENCE (user decision 2026-12-22): only give up when the
                                    # pod itself shows 60 s of no work (or its evidence is unreadable).
                                    _stuck, _dead_txt = await _evidence_says_stuck(first_event_timeout)
                                    if not _stuck:
                                        continue
                                    diag = await self._diag_pod_progress_state()
                                    logger.error(
                                        "[ComfyClient] ComfyUI accepted the workflow (prompt %s) but NO progress event arrived within %.0f s — "
                                        "the graph is stuck before execution (e.g. a Krea-2 checkpoint loaded via CheckpointLoaderSimple hangs "
                                        "on the model load). Diag: %s. Generation cancelled.",
                                        prompt_id, first_event_timeout, diag,
                                    )
                                    raise RuntimeError(
                                        "ComfyUI accepted the workflow but never started executing it (no progress for "
                                        f"{first_event_timeout:.0f} s). The graph is stuck before execution \u2014 " + diag + ". "
                                        "Terminate the pod and retry with a fresh workflow built from the queued models."
                                        if not _dead_txt else
                                        f"ComfyUI accepted the workflow but never started executing it: the pod showed no GPU activity, no memory change and no new log lines for {DEAD_EVIDENCE_SECONDS:.0f} s ({_dead_txt}) - the generation is stuck."
                                    )
                                # LONG-WINDOW WATCHDOG (2026-09-01): if ComfyUI
                                # DID start (saw_any_event) but has now been silent
                                # for progress_stall_seconds, fetch a /system_stats
                                # snapshot and raise with a cause-named error
                                # instead of hanging for the full timeout.
                                if saw_any_event and (time.time() - last_event_ts) > progress_stall_seconds:
                                    # FALSE-STALL GUARD (fix 2026-09-13, seen live 14:16/14:22 runs):
                                    # the pod-side log proved the generation COMPLETED on the pod
                                    # ("Prompt executed in 33-35 s") while the event stream went
                                    # quiet — the dashboard then falsely declared a stall with
                                    # "VRAM 0.0" (the model was already unloaded). Before raising,
                                    # ask ComfyUI's /history: if the prompt finished, treat it as
                                    # SUCCESS and let the caller download the outputs.
                                    if await self._prompt_completed(prompt_id):
                                        logger.info(
                                            "[ComfyClient] Progress stream went quiet for prompt %s but /history shows the prompt COMPLETED on the pod — treating as success, not a stall.",
                                            prompt_id,
                                        )
                                        completed = True
                                        break
                                    # REAL-ERROR GUARD (fix 2026-09-24, seen live: 10+ pods):
                                    # /history may show the prompt FAILED with the actual
                                    # exception (e.g. "clip input is invalid: None"). Raise
                                    # THAT instead of the generic stall message so the AI's
                                    # self-correct loop fixes the real cause.
                                    fail_status, fail_err = await self._prompt_history_status(prompt_id)
                                    if fail_status == "failed":
                                        logger.error(
                                            "[ComfyClient] Progress stream went quiet for prompt %s and /history shows the prompt FAILED on the pod. Real error: %s",
                                            prompt_id, fail_err,
                                        )
                                        raise RuntimeError(
                                            f"ComfyUI execution error (from /history): {fail_err}"
                                        )
                                    # STALL EVIDENCE (user decision 2026-12-22): 120 s of silence only
                                    # starts the pod checks; cancel only after 60 s of no GPU / VRAM / log activity.
                                    _stuck, _dead_txt = await _evidence_says_stuck(time.time() - last_event_ts)
                                    if not _stuck:
                                        continue
                                    diag = await self._diag_pod_progress_state()
                                    logger.error(
                                        "[ComfyClient] Progress STALLED for prompt %s (no event for %.0f s, threshold %.0f s). Pod evidence: %s. Diag: %s. Generation cancelled.",
                                        prompt_id, time.time() - last_event_ts, progress_stall_seconds, _dead_txt or "unreadable", diag,
                                    )
                                    if _dead_txt:
                                        raise RuntimeError(
                                            f"Progress stalled for prompt {prompt_id} (no event for {(time.time() - last_event_ts):.0f} s): "
                                            f"the pod showed no GPU activity, no memory change and no new log lines for {DEAD_EVIDENCE_SECONDS:.0f} s "
                                            f"({_dead_txt}) - the generation is stuck."
                                        )
                                    raise RuntimeError(
                                        f"Progress stalled for prompt {prompt_id} (no event for {(time.time() - last_event_ts):.0f} s). "
                                        + diag + ". The pod did not report completion for this prompt — terminate the pod and retry."
                                    )
                                continue  # no news yet; keep waiting within the deadline

                            if isinstance(raw, bytes):
                                # LIVE PREVIEW: keep the latest picture only. This runs BEFORE
                                # last_event_ts / saw_any_event are touched on purpose — a
                                # preview frame must never reset or arm any stall watchdog.
                                try:
                                    _parsed = parse_preview_frame(raw)
                                    if _parsed is None:
                                        if not _preview_bad_logged:
                                            _preview_bad_logged = True
                                            logger.info(
                                                "[ComfyClient] Ignored a binary frame for prompt %s that is not a preview picture (%d bytes, type %s).",
                                                prompt_id, len(raw), int.from_bytes(raw[0:4], "big") if len(raw) >= 4 else "?",
                                            )
                                    else:
                                        _pmime, _pimg = _parsed
                                        _prev_n += 1
                                        _prev_last_ts = time.time()
                                        _LATEST_PREVIEWS[str(prompt_id)] = {"bytes": _pimg, "mime": _pmime, "n": _prev_n, "ts": _prev_last_ts}
                                        if _prev_n == 1:
                                            logger.info(
                                                "[ComfyClient] First live preview received for prompt %s (%d bytes, %s).",
                                                prompt_id, len(_pimg), _pmime,
                                            )
                                        if on_event and (_prev_last_ts - _prev_notified_ts) >= 0.5:
                                            _prev_notified_ts = _prev_last_ts
                                            on_event({"type": "preview", "data": {"prompt_id": prompt_id, "n": _prev_n}})
                                except Exception as _pv_exc:
                                    if not _preview_bad_logged:
                                        _preview_bad_logged = True
                                        logger.warning("[ComfyClient] Could not handle a preview frame for prompt %s (%s) — previews ignored for this frame.", prompt_id, _pv_exc)
                                continue

                            msg = json.loads(raw)
                            mtype = msg.get("type")
                            data = msg.get("data", {})
                            event: dict[str, Any] = {"type": mtype, "data": data}
                            # Any JSON event (progress/executing/execution_*) means the
                            # graph is actually running — disarm the first-event watchdog
                            # and reset the long-window watchdog's clock.
                            saw_any_event = True
                            last_event_ts = time.time()
                            if _ev_box["ev"] is not None:  # a real event: forget the pod-evidence episode
                                _ev_box.update(ev=None, alive_logged=False, dead_logged=False)
                            # PER-PIECE DOWNLOAD (user mandate 2026-11-24): every ~15 s
                            # while a video graph runs, fetch any segment the pod has
                            # already finished so the completed work is safe on this PC.
                            if self._has_video_output and time.time() - self._last_prefetch_ts >= 15.0:
                                self._last_prefetch_ts = time.time()
                                try:
                                    await self._prefetch_finished_segments()
                                    self._announce_new_pieces(prompt_id, on_event, events)
                                except Exception as _pf_exc:
                                    logger.info(
                                        "[ComfyClient] Interim segment download skipped (%s) — the end-of-run download still fetches every piece.",
                                        _pf_exc,
                                    )

                            if data.get("prompt_id") == prompt_id:
                                if mtype == "execution_start":
                                    note_prompt_event(prompt_id, "start", data, time.time())
                                elif mtype == "execution_success" or (mtype == "executing" and data.get("node") is None):
                                    note_prompt_event(prompt_id, "end", data, time.time())

                            if mtype == "progress" and data.get("prompt_id") in (None, prompt_id):
                                # ComfyUI's progress frames carry "value"/"max" (verified
                                # against the SDXL run that logged "step 0 of 0" — the
                                # old "step"/"max_step" keys simply do not exist).
                                step = data.get("step", data.get("value", 0))
                                max_step = data.get("max_step", data.get("max", 0))
                                if step != last_step:  # log only on change, not every tick
                                    pct = round(100 * step / max_step) if max_step else 0
                                    logger.info("[ComfyClient] Progress: step %d of %d (%d%%).", step, max_step, pct)
                                    last_step = step
                            elif mtype == "executing" and data.get("prompt_id") == prompt_id:
                                node = data.get("node")
                                if node is None:
                                    logger.info("[ComfyClient] All nodes finished for prompt %s.", prompt_id)
                                    events.append(event)
                                    if on_event:
                                        on_event(event)
                                    completed = True
                                    break
                                # NODE CLASS NAME (user request 2026-09-26): attach the
                                # node's class_type (e.g. "KSampler") so the dashboard can
                                # show "Running node 3 (KSampler)" instead of a bare id.
                                try:
                                    _node_def = (self._last_workflow or {}).get(str(node)) or {}
                                    _cls = _node_def.get("class_type")
                                    if _cls:
                                        data["node_class"] = str(_cls)
                                except Exception:
                                    pass
                                logger.info("[ComfyClient] Executing node %s ...", node)
                            elif mtype == "execution_error" and data.get("prompt_id") == prompt_id:
                                logger.error("[ComfyClient] EXECUTION ERROR on node %s: %s — %s", data.get("node_id"), data.get("exception_type"), data.get("exception_message"))
                                events.append(event)
                                if on_event:
                                    on_event(event)
                                raise RuntimeError(f"ComfyUI execution error: {data.get('exception_type')}: {data.get('exception_message')}")
                            elif mtype == "execution_success" and data.get("prompt_id") == prompt_id:
                                logger.info("[ComfyClient] Execution succeeded for prompt %s.", prompt_id)
                                events.append(event)
                                if on_event:
                                    on_event(event)
                                completed = True
                                break

                            events.append(event)
                            if on_event:
                                on_event(event)
                        if completed:
                            break
                except websockets.exceptions.ConnectionClosed:
                    if completed:
                        break
                    try:
                        _hresp = await self._http.get(f"{self.base_url}/history/{prompt_id}", timeout=10.0)
                        if _hresp.status_code == 200 and (_hresp.json() or {}).get(prompt_id, {}).get("outputs"):
                            logger.info("[ComfyClient] Progress stream closed, but /history shows prompt %s already finished.", prompt_id)
                            completed = True
                            break
                    except Exception:
                        pass
                    _still_running = False
                    try:
                        _qresp = await self._http.get(f"{self.base_url}/queue", timeout=10.0)
                        if _qresp.status_code == 200:
                            _qdata = _qresp.json() or {}
                            for _qlist in (_qdata.get("queue_running") or [], _qdata.get("queue_pending") or []):
                                if any(isinstance(item, list) and len(item) > 1 and item[1] == prompt_id for item in _qlist):
                                    _still_running = True
                                    break
                    except Exception:
                        pass
                    if _still_running and reconnect_attempts < _max_reconnects and (deadline is None or asyncio.get_event_loop().time() < deadline):
                        reconnect_attempts += 1
                        logger.warning(
                            "[ComfyClient] Progress stream dropped while prompt %s is still running on the pod — reconnecting (attempt %d)...",
                            prompt_id, reconnect_attempts,
                        )
                        last_event_ts = time.time()
                        await asyncio.sleep(2.0)
                        continue
                    logger.warning("[ComfyClient] Progress stream closed by the pod before completion for prompt %s.", prompt_id)
                    break
        finally:
            _last = _LATEST_PREVIEWS.pop(str(prompt_id), None)
            if _last:
                logger.info(
                    "[ComfyClient] Prompt %s ended: %d preview frame(s) received, the last %.1f s before the end.",
                    prompt_id, _last["n"], time.time() - _last["ts"],
                )

        logger.info("[ComfyClient] Progress stream ended. %d event(s) collected for prompt %s.", len(events), prompt_id)
        return events

    # ------------------------------------------------------------------ Output download

    async def _history_with_retry(self, prompt_id: str) -> dict[str, Any]:
        """Read /history for a prompt, retrying a pod that briefly stops answering.

        A 502/503/504 from the pod's proxy (or a dropped connection) does NOT
        mean the run is gone. One attempt used to be enough to mark a finished
        run as failed (seen live 2026-11-24: a fully sampled 30-second clip was
        failed on a single 502 and its pod was terminated seconds later).
        """
        delays = _HISTORY_RETRY_DELAYS_S
        last_error = "(no attempt made)"
        for attempt in range(len(delays) + 1):
            try:
                resp = await self._http.get(f"{self.base_url}/history/{prompt_id}", timeout=20.0)
            except Exception as exc:
                last_error = f"{type(exc).__name__}: {exc}"
            else:
                if resp.status_code == 200:
                    if attempt:
                        logger.info(
                            "[ComfyClient] The pod answered on result-fetch attempt %d of %d — continuing normally.",
                            attempt + 1, len(delays) + 1,
                        )
                    return resp.json().get(prompt_id, {})
                last_error = f"HTTP {resp.status_code}"
                if resp.status_code < 500 and resp.status_code not in (408, 429):
                    raise RuntimeError(
                        f"the pod rejected the result request for prompt {prompt_id} ({last_error}) — the run cannot be fetched."
                    )
            if attempt < len(delays):
                logger.warning(
                    "[ComfyClient] Result fetch for prompt %s failed on attempt %d of %d (%s) — retrying in %.0f s. The finished run is NOT being discarded.",
                    prompt_id, attempt + 1, len(delays) + 1, last_error, delays[attempt],
                )
                await asyncio.sleep(delays[attempt])
        raise RuntimeError(
            f"the pod never returned the finished run {prompt_id} after {len(delays) + 1} attempt(s); "
            f"the last error was {last_error}."
        )

    async def _join_segments(self, segments: list[tuple[int, Path]]) -> Path | None:
        """Join the per-segment mp4s of one long clip into ONE local video."""
        indices = [index for index, _ in segments]
        missing = [n for n in range(1, max(indices) + 1) if n not in set(indices)]
        if missing:
            logger.warning(
                "[ComfyClient] The clip is MISSING segment(s) %s — joining the %d finished segment(s) so the work is not lost.",
                ", ".join(str(n) for n in missing), len(segments),
            )
        # OVERLAP TO DROP (Long-form 14): each later piece was started from the previous piece's last frame(s), so its
        # first frame(s) repeat the previous piece's end. The graph tells us how many saved frames to drop per piece
        # (VHS_VideoCombine _meta.crd_overlap_drop, written by the builder).
        drops: dict[int, int] = {}
        carries: dict[int, int] = {}
        expected_frames: dict[int, int] = {}
        try:
            for node in (self._last_workflow or {}).values():
                if not isinstance(node, dict) or node.get("class_type") != "VHS_VideoCombine":
                    continue
                prefix = str((node.get("inputs") or {}).get("filename_prefix") or "")
                m = re.search(r"_seg(\d+)$", prefix)
                meta = node.get("_meta") or {}
                if m and isinstance(meta, dict):
                    idx = int(m.group(1))
                    drops[idx] = int(meta.get("crd_overlap_drop") or 0)
                    carries[idx] = int(meta.get("crd_carry") or 0)
                    expected_frames[idx] = int(meta.get("crd_piece_frames") or 0)
        except Exception as exc:
            logger.warning("[ComfyClient] Could not read the overlap counts from the graph (%s) - the pieces are joined without trimming.", exc)
            drops, carries, expected_frames = {}, {}, {}
        trims = [drops.get(index, 0) for index, _ in segments]
        info = [(carries.get(index, 0), expected_frames.get(index, 0)) for index, _ in segments]
        return await asyncio.to_thread(stitch_segments, [path for _, path in segments], trims, info)

    def _announce_new_pieces(self, prompt_id: str, on_event, events: list) -> None:
        """Tell the screen about each long-video piece that has just been saved on this PC.

        The Outputs card shows "Piece N of M" and a playable chip per saved piece from these events
        (type "segment_ready"). Sent once per piece; any problem here is only logged, never raised.
        """
        try:
            total = sum(
                1 for node in (self._last_workflow or {}).values()
                if isinstance(node, dict) and node.get("class_type") == "VHS_VideoCombine"
                and str((node.get("inputs") or {}).get("filename_prefix") or "").startswith("ComfyRunPod_seg")
            )
            for bare, dest in sorted(self._prefetched_segments.items()):
                if bare in self._announced_pieces:
                    continue
                self._announced_pieces.add(bare)
                m = re.search(r"_seg(\d+)_", bare)
                event = {"type": "segment_ready", "data": {
                    "prompt_id": prompt_id, "index": int(m.group(1)) if m else 0, "total": total,
                    "name": dest.name, "date": dest.parent.name, "saved_count": len(self._announced_pieces),
                }}
                logger.info("[ComfyClient] Piece %s of %s is saved on this computer (%s) - telling the Outputs card.",
                            event["data"]["index"] or "?", total or "?", dest.name)
                events.append(event)
                if on_event:
                    on_event(event)
        except Exception as exc:
            logger.info("[ComfyClient] Could not announce a finished piece to the screen (%s) - the download itself is fine.", exc)
        # STAGE TIMINGS (2026-12-23): logging only - read the pod's ComfyUI log and say how long each stage took.
        try:
            if self._announced_pieces and len(self._announced_pieces) != getattr(self, "_stage_log_for_count", 0):
                self._stage_log_for_count = len(self._announced_pieces)
                asyncio.ensure_future(self._log_piece_stage_timings(len(self._announced_pieces)))
        except Exception as exc:
            logger.info("[ComfyClient] Could not start the stage-timing log (%s) - nothing else is affected.", exc)

    async def _log_piece_stage_timings(self, pieces_done: int) -> None:
        """Log, in plain English, how long each stage of the finished pieces took (read from the pod's ComfyUI log).

        Stages: model init ("Model Initializing"), each sampling run (steps and seconds per step), VAE decode, save.
        ComfyUI prints no timing for VAE decode or save, so those say "not found". Logging only; never raises.
        """
        try:
            m = re.match(r"(https?://[^/]*?)-8188(\.proxy\.runpod\.net)", self.base_url or "")
            if not m:
                logger.info("[ComfyClient] STAGE TIMING (%s piece(s) done): not found - base URL %r is not a RunPod proxy URL.", pieces_done, self.base_url)
                return
            url = f"{m.group(1)}-8189{m.group(2)}/comfylog"
            async with httpx.AsyncClient(timeout=15.0) as hc:
                r = await hc.get(url + "?offset=0")
                size = int(r.headers.get("X-Log-Size") or 0)
                if size > 512 * 1024:
                    r = await hc.get(f"{url}?offset={size - 512 * 1024}")
            if r.status_code != 200:
                logger.info("[ComfyClient] STAGE TIMING (%s piece(s) done): not found - the pod log answered HTTP %s.", pieces_done, r.status_code)
                return
            text = r.content.decode("utf-8", errors="replace")
            parts = re.split(r"[\r\n]+", text)
            init_s: list[str] = []
            samp: list[str] = []
            execs: list[str] = []
            bar = re.compile(r"(\d+)/(\d+) \[(\d+:\d+(?::\d+)?)<[^,\]]*,\s*([\d.]+)(s/it|it/s)")
            for seg in re.split(r"(?=\d+%\|)", text.replace("\r", "\n")):
                mm = bar.search(seg)
                if not mm:
                    continue
                done, total = int(mm.group(1)), int(mm.group(2))
                if done != total:
                    continue
                if "Model Initialization complete" in seg:
                    init_s.append(f"{mm.group(3)}")
                elif total > 1:
                    rate = float(mm.group(4))
                    spi = rate if mm.group(5) == "s/it" else (1.0 / rate if rate else 0.0)
                    samp.append(f"{total} steps in {mm.group(3)} ({spi:.1f} s/step)")
            for p in parts:
                pm = re.search(r"Prompt executed in ([\d.]+) seconds", p)
                if pm:
                    execs.append(pm.group(1) + " s")
            logger.info(
                "[ComfyClient] STAGE TIMING after %s piece(s) saved (from the pod's ComfyUI log, oldest first): "
                "model init (Model Initializing) = %s; sampling runs = %s; VAE decode = not found (ComfyUI prints no time for it); "
                "save = not found (ComfyUI prints no time for it); whole prompts = %s.",
                pieces_done, ", ".join(init_s[-6:]) or "not found", "; ".join(samp[-6:]) or "not found", ", ".join(execs[-3:]) or "not found yet",
            )
        except Exception as exc:
            logger.info("[ComfyClient] STAGE TIMING (%s piece(s) done): not found - could not read the pod log (%s: %s).", pieces_done, exc.__class__.__name__, exc)

    async def _prefetch_finished_segments(self) -> int:
        """Download every segment this run has finished, right now.

        The pod's port-8189 reporter lists the output directory with each file's
        size and modification time, so this can run WHILE ComfyUI is still
        generating the next segment. A file is only taken once its size has been
        unchanged across two polls AND it has not been touched for a few seconds,
        so a half-written mp4 is never grabbed. Returns how many were saved.
        """
        if not self._submitted_at:
            return 0
        runpod_manager = _manager_for(self.base_url)
        pod_id = getattr(getattr(runpod_manager, "state", None), "pod_id", "") or ""
        if not pod_id:
            return 0
        base = runpod_manager.status_base()
        try:
            resp = await self._http.get(f"{base}/outlist", params={"prefix": "ComfyRunPod_"}, timeout=15.0)
            if resp.status_code != 200:
                return 0
            files = (resp.json() or {}).get("files") or []
        except Exception as exc:
            logger.debug("[ComfyClient] Segment listing unavailable (%s) — will try again later.", exc)
            return 0
        newest_ts = self._submitted_at - 5.0
        saved_count = 0
        _listed = {str((e or {}).get("name") or "").replace("\\", "/").rsplit("/", 1)[-1] for e in files}
        for entry in files:
            name = str((entry or {}).get("name") or "")
            if not name.lower().endswith((".mp4", ".webm")):
                continue
            _twin = _silent_twin_of(name.replace("\\", "/").rsplit("/", 1)[-1], _listed)
            if _twin:
                if name not in self._segment_sizes:
                    logger.info("[ComfyClient] Skipped silent copy %s — the copy with sound %s has the same picture.", name, _twin)
                    self._segment_sizes[name] = -1
                continue
            try:
                size = int((entry or {}).get("size") or 0)
                modified = float((entry or {}).get("modified") or 0.0)
            except (TypeError, ValueError):
                continue
            if size <= 0 or modified < newest_ts:
                continue
            if name in self._prefetched_segments:
                continue
            previous = self._segment_sizes.get(name)
            self._segment_sizes[name] = size
            if previous is None or previous != size:
                continue  # not provably finished yet — never grab a half-written file
            if time.time() - modified < 3.0:
                continue  # still being written
            try:
                file_resp = await self._http.get(f"{base}/outfile", params={"name": name}, timeout=180.0)
            except Exception as exc:
                logger.warning("[ComfyClient] Could not fetch finished segment %s yet (%s) — will retry.", name, exc)
                continue
            if file_resp.status_code != 200 or not file_resp.content:
                logger.warning(
                    "[ComfyClient] Finished segment %s was not served yet (HTTP %d, %d bytes) — will retry.",
                    name, file_resp.status_code, len(file_resp.content or b""),
                )
                continue
            day_dir = OUTPUT_DIR / datetime.now().strftime("%Y-%m-%d")
            day_dir.mkdir(parents=True, exist_ok=True)
            bare_name = name.replace("\\", "/").rsplit("/", 1)[-1]
            dest = day_dir / f"{datetime.now().strftime('%H%M%S')}_{bare_name}"
            while dest.exists():
                dest = dest.with_name(f"{dest.stem}_x{dest.suffix}")
            dest.write_bytes(file_resp.content)
            self._prefetched_segments[bare_name] = dest
            saved_count += 1
            logger.info(
                "[ComfyClient] Downloaded finished segment %s (%.1f MB) while later pieces are still rendering — it is safe on this computer now.",
                dest.name, len(file_resp.content) / (1024 * 1024),
            )
        return saved_count

    async def _salvage_segment_outputs(self, prompt_id: str, why: str) -> list[Path]:
        """Rescue finished segment files straight from the pod's disk.

        Each segment of a long clip is written as its own mp4 the moment it
        finishes, so when ComfyUI dies mid-clip the finished segments are still
        on the pod even though /history is gone with it. The port-8189 status
        reporter is a SEPARATE process, so it still answers after a ComfyUI
        crash and lists/serves those files.
        """
        runpod_manager = _manager_for(self.base_url)
        pod_id = getattr(getattr(runpod_manager, "state", None), "pod_id", "") or ""
        if not pod_id:
            logger.error("[ComfyClient] No pod is recorded, so nothing can be rescued (%s).", why)
            return []
        base = runpod_manager.status_base()
        try:
            resp = await self._http.get(f"{base}/outlist", params={"prefix": "ComfyRunPod_seg"}, timeout=20.0)
            if resp.status_code != 200:
                logger.error(
                    "[ComfyClient] The pod could not list its finished segment files (%s; reporter HTTP %d) — nothing can be rescued.",
                    why, resp.status_code,
                )
                return []
            files = (resp.json() or {}).get("files") or []
        except Exception as exc:
            logger.error(
                "[ComfyClient] The pod could not list its finished segment files (%s; %s) — nothing can be rescued.",
                why, exc,
            )
            return []

        # ONE RUN'S FILES SHARE ONE COUNTER: VHS names them
        # "ComfyRunPod_seg01_00042-audio.mp4", so the counter number identifies
        # the run that wrote them. The highest counter is this run — older runs'
        # segments must never be mixed into the rescue.
        groups: dict[int, list[str]] = {}
        for entry in files:
            name = str((entry or {}).get("name") or "")
            match = re.search(r"_seg(\d+)_(\d+)", name)
            if not match:
                continue
            groups.setdefault(int(match.group(2)), []).append(name)
        if not groups:
            logger.error(
                "[ComfyClient] The pod holds no finished segment files for this run (%s) — there is nothing to rescue.",
                why,
            )
            return []
        newest = max(groups)
        _group_names = set(groups[newest])
        for _n in list(groups[newest]):
            _t = _silent_twin_of(_n, _group_names)
            if _t:
                logger.info("[ComfyClient] Skipped silent copy %s — the copy with sound %s has the same picture.", _n, _t)
                groups[newest].remove(_n)
        names = sorted(
            groups[newest],
            key=lambda name: int(re.search(r"_seg(\d+)_", name).group(1)),
        )
        logger.warning(
            "[ComfyClient] Rescuing %d finished segment(s) from the pod disk (%s): %s",
            len(names), why, ", ".join(names),
        )

        day_dir = OUTPUT_DIR / datetime.now().strftime("%Y-%m-%d")
        day_dir.mkdir(parents=True, exist_ok=True)
        saved: list[Path] = []
        segments: list[tuple[int, Path]] = []
        for name in names:
            bare_name = name.replace("\\", "/").rsplit("/", 1)[-1]
            _already = self._prefetched_segments.get(bare_name)
            if _already is not None and Path(_already).is_file():
                saved.append(Path(_already))
                index = segment_index(bare_name)
                if index is not None:
                    segments.append((index, Path(_already)))
                logger.info("[ComfyClient] Rescue reused the segment already saved while it rendered: %s", Path(_already).name)
                continue
            try:
                file_resp = await self._http.get(f"{base}/outfile", params={"name": name}, timeout=120.0)
            except Exception as exc:
                logger.error("[ComfyClient] Could not rescue segment %s (%s) — continuing with the rest.", name, exc)
                continue
            if file_resp.status_code != 200 or not file_resp.content:
                logger.error(
                    "[ComfyClient] Could not rescue segment %s (reporter HTTP %d, %d bytes) — continuing with the rest.",
                    name, file_resp.status_code, len(file_resp.content),
                )
                continue
            bare_name = name.replace("\\", "/").rsplit("/", 1)[-1]
            dest = day_dir / f"{datetime.now().strftime('%H%M%S')}_{bare_name}"
            while dest.exists():
                dest = dest.with_name(f"{dest.stem}_x{dest.suffix}")
            dest.write_bytes(file_resp.content)
            saved.append(dest)
            index = segment_index(bare_name)
            if index is not None:
                segments.append((index, dest))
            logger.info(
                "[ComfyClient] Rescued %s (%.1f MB) from the pod even though the run report was unavailable.",
                dest.name, len(file_resp.content) / (1024 * 1024),
            )
        if len(segments) < 2:
            logger.warning(
                "[ComfyClient] Only %d finished segment(s) could be rescued — they are kept as they are.",
                len(segments),
            )
            return saved
        segments.sort(key=lambda pair: pair[0])
        joined = await self._join_segments(segments)
        if joined is None:
            return saved
        segment_paths = {path for _, path in segments}
        saved = [path for path in saved if path not in segment_paths]
        saved.append(joined)
        return saved

    async def _wait_for_history_entry(
        self, prompt_id: str, history: dict[str, Any], max_wait_s: float = 60.0, poll_s: float = 2.0,
    ) -> dict[str, Any]:
        """Poll /history/<id> until the prompt is filed with outputs (up to max_wait_s).

        Cancel/terminate cancel the awaiting task, which ends the sleep at once; a pod that
        has gone away ends the wait early (its history fetch fails). Returns the last history seen."""
        logger.info(
            "[ComfyClient] History for prompt %s not filed yet — waiting up to %.0f s (expected the prompt key with outputs, found keys: %s).",
            prompt_id, max_wait_s, list(history.keys()),
        )
        loop = asyncio.get_event_loop()
        t0 = loop.time()
        while loop.time() - t0 < max_wait_s:
            await asyncio.sleep(poll_s)
            # No RunPod pod-id check here: other compute providers have no pod id, and a
            # pod that is really gone makes the history fetch below fail, which ends the wait.
            try:
                history = await self._history_with_retry(prompt_id)
            except Exception as exc:
                logger.info("[ComfyClient] History poll for prompt %s failed (%s) — stopping the wait.", prompt_id, exc)
                break
            if history.get("outputs"):
                n = sum(len(v) for no in history["outputs"].values() if isinstance(no, dict) for v in no.values() if isinstance(v, list))
                logger.info(
                    "[ComfyClient] History for prompt %s appeared after %.0f s with %d output(s).",
                    prompt_id, loop.time() - t0, n,
                )
                return history
        logger.warning(
            "[ComfyClient] History for prompt %s still has no outputs after %.0f s (found keys: %s).",
            prompt_id, loop.time() - t0, list(history.keys()),
        )
        return history

    async def download_outputs(self, prompt_id: str) -> list[Path]:
        """Fetch /history for the prompt, download every image/video to ./outputs/YYYY-MM-DD/."""
        # FINAL PIECE FETCH (user mandate 2026-11-24): one last listing so any
        # segment that landed between the last progress event and completion is
        # also saved before the history request.
        if self._has_video_output:
            try:
                await self._prefetch_finished_segments()
            except Exception as exc:
                logger.info("[ComfyClient] Final segment listing skipped (%s) — continuing with the normal download.", exc)
        try:
            history = await self._history_with_retry(prompt_id)
        except Exception as exc:
            logger.error(
                "[ComfyClient] Could not read the pod's report of the finished run (%s) — trying to RESCUE the finished segment files straight from the pod's disk.",
                exc,
            )
            rescued = await self._salvage_segment_outputs(prompt_id, str(exc))
            if rescued:
                return rescued
            raise
        outputs = history.get("outputs", {})
        if not outputs:
            # HISTORY FILING DELAY (seen live 2026-12-20 12:46: a finished 10-minute 2K video was lost):
            # ComfyUI announces execution_success BEFORE it files the prompt in /history, so a fetch a
            # fraction of a second later can return {}. Wait for the entry before giving up.
            history = await self._wait_for_history_entry(prompt_id, history)
        _note_history_times(prompt_id, history)
        outputs = history.get("outputs", {})
        if not outputs:
            logger.warning("[ComfyClient] History for prompt %s contained 0 outputs (expected at least one). Full history keys: %s", prompt_id, list(history.keys()))
            return await self._salvage_segment_outputs(prompt_id, "the pod reported no outputs")

        day_dir = OUTPUT_DIR / datetime.now().strftime("%Y-%m-%d")
        day_dir.mkdir(parents=True, exist_ok=True)

        saved: list[Path] = []
        # LONG-CLIP SEGMENTS: a per-segment file carries its segment number in
        # its name; the numbers are collected in pod order and joined at the end.
        segments: list[tuple[int, Path]] = []
        _all_out_names = {
            str(it.get("filename", "")).replace("\\", "/").rsplit("/", 1)[-1]
            for no in outputs.values() if isinstance(no, dict)
            for k in ("images", "gifs", "videos") for it in (no.get(k) or []) if isinstance(it, dict)
        }
        for node_id, node_output in outputs.items():
            for kind in ("images", "gifs", "videos"):
                for item in node_output.get(kind, []):
                    filename = item.get("filename", "")
                    subfolder = item.get("subfolder", "")
                    folder_type = item.get("type", "output")
                    if not filename:
                        logger.warning("[ComfyClient] Node %s had a %s entry with no filename: %s", node_id, kind, item)
                        continue
                    _silent_of = _silent_twin_of(filename.replace("\\", "/").rsplit("/", 1)[-1], _all_out_names)
                    if _silent_of:
                        logger.info("[ComfyClient] Skipped silent copy %s — the copy with sound %s has the same picture.", filename, _silent_of)
                        continue
                    # RELIABLE LOCAL SAVE (fix 2026-08-27, seen live): the recipe's
                    # SaveImage node can set a filename_prefix like "Krea2/...", so
                    # ComfyUI's history "filename" field itself carries a subfolder
                    # path (e.g. "Krea2\\26-08-10_0252_krea2_00001_.png"). Joining
                    # that raw value to day_dir created a "Krea2" subfolder and then
                    # failed with "No such file or directory" because the folder
                    # didn't exist. The image MUST always land DIRECTLY in
                    # outputs/YYYY-MM-DD/ with NO subfolder. Strip every directory
                    # component from the filename (and ignore the subfolder field)
                    # so the local path is always a bare file in the date folder.
                    bare_name = filename.replace("\\", "/").rsplit("/", 1)[-1]
                    # ALREADY FETCHED WHILE RENDERING (user mandate 2026-11-24):
                    # the interim prefetch saved this exact segment minutes ago;
                    # reuse it instead of downloading the same bytes again.
                    _prefetched = self._prefetched_segments.get(bare_name)
                    if _prefetched is not None and Path(_prefetched).is_file():
                        saved.append(Path(_prefetched))
                        _pre_index = segment_index(bare_name)
                        if _pre_index is not None:
                            segments.append((_pre_index, Path(_prefetched)))
                        logger.info(
                            "[ComfyClient] Reusing the segment already saved while it rendered: %s",
                            Path(_prefetched).name,
                        )
                        continue
                    if bare_name != filename or subfolder:
                        logger.warning(
                            "[ComfyClient] Stripping subfolder from pod-side output '%s' (subfolder='%s') so it saves DIRECTLY into the date folder as '%s' — never a subfolder.",
                            filename, subfolder, bare_name,
                        )
                    params = {"filename": filename, "subfolder": subfolder, "type": folder_type}
                    file_resp = None
                    view_error = "(no attempt made)"
                    for view_attempt in range(3):
                        try:
                            file_resp = await self._http.get(f"{self.base_url}/view", params=params, timeout=120.0)
                        except Exception as exc:
                            file_resp = None
                            view_error = f"{type(exc).__name__}: {exc}"
                        else:
                            if file_resp.status_code == 200:
                                break
                            view_error = f"HTTP {file_resp.status_code}"
                            if file_resp.status_code < 500 and file_resp.status_code not in (408, 429):
                                break
                        if view_attempt < 2:
                            await asyncio.sleep(2.0 * (view_attempt + 1))
                    if file_resp is None or file_resp.status_code != 200:
                        logger.error(
                            "[ComfyClient] /view did not return %s after 3 attempt(s) (%s) — skipping it; the file stays on the pod.",
                            filename, view_error,
                        )
                        continue
                    # UNIQUE local name: every fresh pod restarts ComfyUI's file
                    # counter at _00001_, so the bare filename COLLIDED across
                    # sessions and silently overwrote older images (seen live
                    # 2026-08-24). Prefix with the generation time (user choice:
                    # no random IDs) — same-second collisions get an _x suffix.
                    dest = day_dir / f"{datetime.now().strftime('%H%M%S')}_{bare_name}"
                    while dest.exists():
                        dest = dest.with_name(f"{dest.stem}_x{dest.suffix}")
                    dest.write_bytes(file_resp.content)
                    saved.append(dest)
                    logger.info("[ComfyClient] Saved %s (%.1f KB) from node %s (pod-side name was %s).", dest, len(file_resp.content) / 1024, node_id, filename)
                    index = segment_index(bare_name)
                    if index is not None:
                        segments.append((index, dest))

        if len(segments) >= 2:
            segments.sort(key=lambda pair: pair[0])
            joined = await self._join_segments(segments)
            job_estimates.joined(prompt_id)
            if joined is not None:
                segment_paths = {path for _, path in segments}
                saved = [path for path in saved if path not in segment_paths]
                saved.append(joined)

        logger.info("[ComfyClient] Download complete: %d file(s) saved to %s.", len(saved), day_dir)
        return saved

    async def close(self) -> None:
        await self._http.aclose()

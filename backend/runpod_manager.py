"""RunPod orchestrator — creates, monitors, and terminates ephemeral GPU pods.

Core guarantee: pods are 100% ephemeral. No network volumes are ever attached,
and every session ends with pod termination so idle cost is exactly $0.00.

All log messages are prefixed with [PodManager] and written in plain English
with the actual values involved, per AGENTS.md.
"""
from __future__ import annotations

import asyncio
import contextlib
import contextvars
import functools
import threading
import weakref
import json
import logging
import re
import shlex
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import httpx

from backend import session_ctx
from backend.spend_limit import SpendGate, SpendLimitReached, spend_message
from backend.config import CIVITAI_API_KEY, HF_TOKEN, RUNPOD_API_KEY
from backend.civitai import is_civitai_url, resolve_final_download_url
from backend.agent_loop import _sanitize as _sanitize_payload  # session 67: defense-in-depth for httpx json=
from backend.face_swap import (
    REACTOR_PACK_URL,
    FACE_SWAP_EXTRA_PIP,
    FACE_SWAP_EXTRA_PIP_FALLBACK,
)


# IN-FLIGHT LIVE-DOWNLOAD DEDUPE (fix 2026-10-01, seen live 18:58 run pod
# 2587nl17iwjrpq): the queue's prefetch + the job's own model check + the
# agent's add_model can all ask for the SAME file within milliseconds, and each
# request started ANOTHER aria2c for a file already downloading (the log showed
# the same model queued 5x in 2 ms). Re-queuing a file that is already in flight
# can restart/clobber it. Track recently-requested files per pod and skip a
# repeat within a short window. Keyed "<pod_id>|<filename-lower>".
_LIVE_DL_INFLIGHT: dict[str, float] = {}
_LIVE_DL_INFLIGHT_WINDOW_S = 15.0

# MULTI-POD SUPPORT (2026-11-26): EVERY pod id this app session has created —
# the generation pod AND every training pod. The generation manager tracks its
# own ids in self._all_pod_ids, but training pods live on their OWN
# RunPodManager instances, so the stray-pod scanner and terminate_foreign_pod
# must consult this SHARED set — otherwise the app's own training pods are
# wrongly flagged as strays.
_SESSION_POD_IDS: set[str] = set()
_ENDED_POD_IDS: set[str] = set()   # pods whose delete RunPod confirmed: a boot watcher stops on these and records no failure


class PodSoldOutError(RuntimeError):
    """Raised when the user's selected GPU is sold out and the app must ask the
    user which fallback strategy to use (fix 2026-08-27). Carries the sold-out
    GPU label and the two strategy options so the caller can prompt the user.
    """

    def __init__(self, sold_gpu_label: str, message: str = ""):
        self.sold_gpu_label = sold_gpu_label
        super().__init__(message or f"Selected GPU '{sold_gpu_label}' is sold out.")


async def resolve_hf_download_url(download_url: str) -> str:
    """Resolve a HuggingFace `resolve/main/...` URL to its final CDN URL.

    HuggingFace `resolve` links may return relative redirects on the first hop
    (e.g. `/Comfy-Org/Wan-2.2/resolve/main/...`) before redirecting to an
    external CDN (`cdn-lfs.huggingface.co` / `cas-bridge.xethub.hf.co`).
    Follow up to 5 redirect hops, sending `HF_TOKEN` ONLY while the host is
    `huggingface.co`, and stop as soon as a hop lands on a non-`huggingface.co`
    CDN URL or a non-redirect status.
    """
    if not download_url or "huggingface.co" not in download_url:
        return download_url
    from urllib.parse import urljoin, urlparse
    cur_url = download_url
    try:
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=False) as client:
            for _ in range(5):
                host = (urlparse(cur_url).hostname or "").lower()
                headers = {"Authorization": f"Bearer {HF_TOKEN}"} if (HF_TOKEN and host == "huggingface.co") else {}
                resp = await client.head(cur_url, headers=headers)
                if resp.status_code not in (301, 302, 303, 307, 308):
                    break
                loc = resp.headers.get("Location")
                if not loc:
                    break
                nxt = urljoin(cur_url, loc)
                if not nxt.startswith(("http://", "https://")):
                    break
                cur_url = nxt
                nxt_host = (urlparse(cur_url).hostname or "").lower()
                if nxt_host != "huggingface.co":
                    logger.info("[PodManager] Resolved HuggingFace URL: %s -> %s", download_url[:80], cur_url[:80])
                    return cur_url
        if cur_url != download_url and cur_url.startswith(("http://", "https://")):
            logger.info("[PodManager] Resolved HuggingFace URL: %s -> %s", download_url[:80], cur_url[:80])
            return cur_url
    except Exception as exc:
        logger.warning("[PodManager] Could not resolve HuggingFace URL for %s: %s (using original)", download_url[:80], exc)
    return download_url

logger = logging.getLogger("PodManager")

# Every RunPodManager that exists (session managers, the app one, training ones): lets a pod id find its boot clock.
_ALL_MANAGERS: "weakref.WeakSet[Any]" = weakref.WeakSet()

GRAPHQL_URL = "https://api.runpod.io/graphql"
# REST API v2 base (runpod.io retired REST v1 on 2026-11-15 — rest.runpod.io has
# NO DNS record anymore; verified live 2026-11-21 from this machine, 1.1.1.1 and
# 8.8.8.8, and it broke every launch with "getaddrinfo failed" since 11-21 14:24).
# v2 base + schemas per docs.runpod.io/api-reference-v2/overview.md; auth is the
# SAME Bearer API key as v1.
REST_URL = "https://api.runpod.io/v2"

# Private template (docker image + ports) created once via the REST API and
# reused for every pod deploy. The per-launch bootstrap script is passed as
# dockerArgs at deploy time. Image tag verified against RunPod's registry
# (2026-08) — it is the same image the RunPod console offers as "Pytorch 2.8".
TEMPLATE_NAME = "Comfy RunPod Ephemeral"
BASE_IMAGE = "runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404"
BLACKWELL_BASE_IMAGE = "runpod/pytorch:3.1.1-cu1300-torch290-ubuntu2404"

# LEGACY v1 GPU filter (kept unchanged on the v2 migration, 2026-11-21): REST v1's
# PodCreateInput.gpuTypeIds enum rejected these ids. REST v2's CreatePodRequest
# gpu.id accepts the catalog ids — VERIFIED LIVE 2026-11-21 via GET
# /v2/catalog/gpus (the v2 catalog lists the SAME id strings as the GraphQL
# gpuTypes catalog the app already fetches, e.g. 'NVIDIA GeForce RTX 3090').
# This set is therefore only a conservative guard: it does not limit the ladder
# beyond these few ids and cannot block a launch. Revisit removal with the user.
REST_INVALID_GPU_IDS = {
    "NVIDIA RTX PRO 4500 Blackwell Server Edition",
    "NVIDIA RTX PRO 6000 Blackwell Server Edition MIG 1g.24gb",
    "NVIDIA RTX PRO 6000 Blackwell Server Edition MIG 2g.48gb",
    "unknown",
    # v1-era fact (2026-09-21): GraphQL listed it but REST v1's enum did not.
    "AMD Instinct MI350X OAM",
}


# PRICE GUARD (user mandate 2026-11-24): the deploy ladder never attempts a
# GPU/cloud option priced above the user's cap (GPU panel, dollars per pod
# hour; 0 = no cap). When every fitting option costs more, the launch STOPS
# with a plain reason instead of silently deploying an expensive card.
#
# CAPACITY RETRY (user mandate 2026-11-24): RunPod's "no longer any instances"
# rejection is TRANSIENT capacity, not a bad GPU. A PROVEN GPU (high measured
# boot-success score) is retried in place for up to ~45 s before the ladder
# escalates to a pricier card, so a momentary sell-out never forces an
# expensive GPU. Untested/poor GPUs move on immediately. This only paces
# deploy ATTEMPTS - it never kills a pod (AGENTS.md 5a).
CAPACITY_RETRY_S = 45.0
CAPACITY_RETRY_PAUSE_S = 5.0
CAPACITY_RETRY_MIN_SCORE = 0.65
# PARALLEL LAUNCH RACE (user mandate 2026-11-27): fire deploys to the top few
# ranked GPUs at once and keep the CHEAPEST one whose deploy is ACCEPTED within
# this window; terminate every other accepted pod immediately. "Accepted" = the
# deploy returned a pod id (NOT ComfyUI-ready). This is the ONLY time more than
# one pod is deliberately created at once (besides LoRA training pods). It does
# NOT kill anything: a loser is a pod we ourselves created and immediately
# terminate, and losers are NEVER recorded as boot failures.
# USER DECISION 2026-11-30: the race is back to BATCHES (the pre-2026-11-29
# behavior) instead of firing every candidate at once. RACE_MAX_PODS is the
# BATCH size: 8, a plain batch size (there is no account pod cap). A batch is also
# trimmed to what RunPod's hourly spending limit has room for.
RACE_MAX_PODS = 8
RACE_REQUEST_TIMEOUT_S = 10.0
# BATCH-RACE RETRY BUDGET (user report 2026-11-28, "Failed GPU Race"): when a
# whole batch of RACE_MAX_PODS is rejected, race the NEXT batch; when a full
# sweep of the ladder finds nothing, restart from the top and keep sweeping until
# this many seconds have passed. This is a LAUNCH-RETRY bound only — it never
# kills or terminates a pod and is NOT a stall threshold (AGENTS.md 5a).
RACE_RETRY_S = 180.0
_CAPACITY_MARKERS = (
    "no instances currently available",
    "no longer any instances",
    "no instances available",
    "supply_constraint",
    "requested specifications",
    "sold out",
)


def _is_capacity_error(text: str) -> bool:
    """True when RunPod's error says the GPU is temporarily out of capacity.

    RunPod words this several ways ("There are no longer any instances
    available with the requested specifications", "SUPPLY_CONSTRAINT", "sold
    out"). All of them are TRANSIENT - the same GPU may deploy seconds later -
    so they must never be treated as a bad GPU id (before 2026-11-24 they were
    logged as schema rejections and never retried).
    """
    low = str(text or "").lower()
    return any(marker in low for marker in _CAPACITY_MARKERS)


def _redact(text: str) -> str:
    """Remove API keys/tokens from text before it goes anywhere near a log.

    Also collapses whitespace/newlines so raw API errors can never split a
    log line in two (seen in dashboard.log 2026-08).
    """
    text = re.sub(r"(hf_|rpa_|sk-or-)[A-Za-z0-9_\-]+", r"\1***", text)
    text = re.sub(r"Bearer [A-Za-z0-9_\-\.]+", "Bearer ***", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()

# Fallback GPU catalog used when the live RunPod GPU query is unavailable.
# Prices are approximate on-demand $/hr and shown in the UI for guidance only.
FALLBACK_GPU_CATALOG = [
    {"id": "NVIDIA GeForce RTX 4090", "label": "RTX 4090 · 24 GB VRAM", "vram_gb": 24, "cost_per_hr": 0.69, "community_price": 0.69, "secure_price": 0.69},
    {"id": "NVIDIA RTX A6000", "label": "RTX A6000 · 48 GB VRAM", "vram_gb": 48, "cost_per_hr": 1.69, "community_price": 1.69, "secure_price": 1.69},
    {"id": "NVIDIA RTX 6000 Ada", "label": "RTX 6000 Ada · 48 GB VRAM", "vram_gb": 48, "cost_per_hr": 2.29, "community_price": 2.29, "secure_price": 2.29},
    {"id": "NVIDIA L40S", "label": "L40S · 48 GB VRAM", "vram_gb": 48, "cost_per_hr": 1.19, "community_price": 1.19, "secure_price": 1.19},
    {"id": "NVIDIA H100", "label": "H100 · 80 GB VRAM", "vram_gb": 80, "cost_per_hr": 3.99, "community_price": 3.99, "secure_price": 3.99},
]


COMFYUI_DIR = "/ComfyUI"
COMFYUI_PORT = 8188
# FAST-BOOT NETWORK VOLUME (user-approved design 2026-11-29): when Fast Boot Mode
# is ON, every pod of a generation burst mounts a session-scoped network volume
# that persists ComfyUI + the base model set. The FIRST pod fills it (normal
# 3-5 min boot); every later pod mounts it ready (~30-60 s). The volume exists
# ONLY while a burst is active: it is deleted on app close, on the idle timeout,
# and by the startup sweep — so idle cost stays $0.00 (the volume is storage-only
# while it exists; it NEVER touches pod termination — AGENTS.md 5a).
FAST_BOOT_VOLUME_PREFIX = "crdfb-"          # namespace for session volumes
# Volume sizing (2026-11-29): models (~23 GB) + ComfyUI + custom nodes + ONE or
# TWO per-GPU-family Python venvs (cu128 ~5 GB, cu13 ~6 GB — verified wheel
# sizes 2026-11-29) + headroom.
FAST_BOOT_VOLUME_GB = 55
# NO FRESH-VOLUME CAP (user request 2026-11-29): the session keeps a network
# volume in EVERY data center it touches and reuses each when it returns there,
# so later generations have immediate availability on any NV-warm DC. Cleanup
# at close / idle timeout / startup deletes ALL of them across ALL DCs (the
# account-wide crdfb- sweep in _fast_boot_cleanup) — idle cost stays $0.00.
FAST_BOOT_DEFAULT_TIMEOUT_MIN = 60.0        # idle timeout fallback (settings override)
# Candidate data centers for the session volume (verified exist in Secure Cloud
# 2026-11-29; dc_stats.json ranking drives the real choice once data exists).
# Authoritative NV-capable data centers (live v2 catalog, verified 2026-11-29:
# GET /v2/catalog/datacenters -> networkVolumeTypes non-empty). Used only when the
# live availability call fails; otherwise the catalog itself decides.
DEFAULT_FAST_BOOT_DCS = [
    "AP-IN-1", "AP-JP-1",
    "CA-MTL-1", "CA-MTL-3", "CA-MTL-4",
    "EU-CZ-1", "EU-FR-1", "EU-NL-1", "EU-RO-1",
    "EUR-IS-1", "EUR-IS-3", "EUR-IS-4", "EUR-NO-1", "EUR-NO-2",
    "US-CA-2", "US-CO-1", "US-GA-2", "US-MO-1", "US-MO-2",
    "US-NC-1", "US-NC-2", "US-NC-3", "US-NE-1", "US-TX-3",
]
# FAST-BOOT DC HOPPING (user decision 2026-11-29): per data center, race every
# eligible GPU THREE full cycles before hopping to the next DC; ephemeral is the
# last resort after every candidate DC failed.
FAST_BOOT_DC_CYCLES = 3


def _parse_available_volume_dcs(text: str) -> list[str]:
    """Parse the API's "Available data centers: A, B, C" hint from a volume-
    creation rejection. Used to learn the REAL NV-capable DCs at runtime so the
    app never invents a data center id."""
    marker = "Available data centers:"
    idx = (text or "").find(marker)
    if idx < 0:
        return []
    tail = text[idx + len(marker):].replace("\n", ",").replace("|", ",")
    out: list[str] = []
    for part in tail.split(","):
        p = part.strip().strip(".").strip().strip('"')
        if p and p.count("-") >= 2 and p.upper() == p and any(ch.isdigit() for ch in p):
            if p not in out:
                out.append(p)
    return out
# Second HTTP port exposing LIVE SETUP PROGRESS. The bootstrap starts a tiny
# status server on it BEFORE anything else, and the dashboard polls it through
# the RunPod proxy during the readiness wait — so the user can SEE downloads
# moving (percent, speed, ETA) instead of staring at a blind health-check.
STATUS_PORT = 8189


def _pod_status_helper_source() -> str:
    """Read the pod-side status reporter source (backend/pod_status_helper.py).

    Works from source AND frozen (PyInstaller): the exe bundles the file via
    --add-data and PyInstaller extracts it under sys._MEIPASS/backend/.
    """
    if getattr(sys, "frozen", False):
        bundled = Path(getattr(sys, "_MEIPASS", "")) / "backend" / "pod_status_helper.py"
        if bundled.exists():
            return bundled.read_text(encoding="utf-8")
        logger.error("[PodManager] pod_status_helper.py NOT found in the bundle (expected at %s) — boot progress will be unavailable.", bundled)
        return ""
    return (Path(__file__).resolve().parent / "pod_status_helper.py").read_text(encoding="utf-8")


class _BootClock:
    """MEASURED BOOT STEP TIMES (display + diagnostics only; nothing decides from these).

    One per launch. Every step keeps its OWN measured start and end (unix seconds on THIS
    computer's clock); an unseen one stays None and is never guessed from a neighbour. The pod's
    stage times are moved onto this computer's clock with one offset, measured once per pod."""

    STEPS = ("race", "pod", "tools", "source", "models", "pip", "nodes", "launch", "ready")
    # step -> (pod label that marks its start, pod label that marks its end)
    POD_STEPS = {
        "tools": ("Preparing pod (installing download tools)", "Download tools ready"),
        "source": ("ComfyUI source started", "ComfyUI source ready"),
        "models": ("Downloading models", "Models downloaded"),
        "pip": ("Python packages started", "Python packages installed"),
        "nodes": ("Installing custom nodes", "Custom nodes installed"),
        "launch": ("Launching ComfyUI", "ComfyUI answering"),
    }
    # Labels recorded only for step_times (kept out of the older stage_secs field).
    EXTRA_LABELS = ("Download tools ready", "Custom nodes finished", "ComfyUI answering")

    def __init__(self, launch_t0: float) -> None:
        self.launch_t0 = float(launch_t0)
        self.pod_id: Optional[str] = None
        self.race_end: Optional[float] = None
        self._reset_pod()

    def _reset_pod(self) -> None:
        self.pod_start: Optional[float] = None
        self.pod_end: Optional[float] = None
        self.ready_at: Optional[float] = None
        self.offset: Optional[float] = None  # this computer's clock minus the pod's clock
        self.pod_times: dict[str, float] = {}

    def attach(self, pod_id: str, chosen_ts: float, created_ts: Optional[float] = None) -> None:
        """A pod was chosen for this launch (a different pod forgets the earlier pod's times)."""
        if pod_id != self.pod_id:
            self._reset_pod()
        self.pod_id = pod_id
        self.race_end = chosen_ts
        self.pod_start = created_ts if created_ts is not None else chosen_ts

    def forget_pod(self) -> None:
        self.pod_id = None
        self.race_end = None
        self._reset_pod()

    def running(self, pod_id: Optional[str], ts: float) -> None:
        if pod_id and pod_id == self.pod_id and self.pod_end is None:
            self.pod_end = ts

    def report(self, pod_id: Optional[str], progress: Any, sent_ts: float, recv_ts: float) -> None:
        if not isinstance(progress, dict) or not pod_id or pod_id != self.pod_id:
            return
        self.running(pod_id, recv_ts)
        pod_now = progress.get("pod_now")
        if self.offset is None and isinstance(pod_now, (int, float)):
            self.offset = (sent_ts + recv_ts) / 2.0 - float(pod_now)
            logger.info("[PodManager] Boot clock: pod %s clock differs from this computer by %.2f s (round trip %.2f s).",
                        pod_id, self.offset, recv_ts - sent_ts)
        stage_times = progress.get("stage_times")
        if isinstance(stage_times, dict):
            self.pod_times.update({k: float(v) for k, v in stage_times.items() if isinstance(v, (int, float))})

    def ready(self, pod_id: Optional[str], ts: float) -> None:
        if pod_id and pod_id == self.pod_id and self.ready_at is None:
            self.ready_at = ts

    def _local(self, label: str) -> Optional[float]:
        if self.offset is None or label not in self.pod_times:
            return None
        value = self.pod_times[label] + self.offset
        if value < self.launch_t0 - 30.0:  # left over from an earlier boot of the same pod
            return None
        return value

    def snapshot(self) -> dict[str, dict[str, Optional[float]]]:
        out: dict[str, list[Optional[float]]] = {k: [None, None] for k in self.STEPS}
        out["race"] = [self.launch_t0, self.race_end]
        out["pod"] = [self.pod_start, self.pod_end]
        for step, (start_label, end_label) in self.POD_STEPS.items():
            out[step] = [self._local(start_label), self._local(end_label)]
        # Custom nodes finish on their own; the "installed" stage is only reported after the Python
        # packages too, so prefer the pod's own finish mark once every install has ended.
        if out["nodes"][1] is not None and self._local("Custom nodes finished") is not None:
            out["nodes"][1] = self._local("Custom nodes finished")
        if self.ready_at is not None:
            launch_end = out["launch"][1]
            out["ready"] = [min(launch_end, self.ready_at) if launch_end is not None else self.ready_at, self.ready_at]
        result: dict[str, dict[str, Optional[float]]] = {}
        for step, (start, end) in out.items():
            if start is not None and end is not None and end < start:
                end = start
            result[step] = {"start": None if start is None else round(start, 2),
                            "end": None if end is None else round(end, 2)}
        return result


def boot_clock_offset(pod_id: str = "") -> Optional[float]:
    """This computer's clock minus a pod's clock, or None when it was not measured.

    By pod id when given, else the current session's pod (None without a session).
    """
    if pod_id:
        for mgr in list(_ALL_MANAGERS):
            clock = mgr._boot_clock
            if clock is not None and clock.pod_id == pod_id:
                return clock.offset
        return None
    sid = session_ctx.current()
    if not sid:
        return None
    clock = pod_managers.get(sid)._boot_clock
    return clock.offset if clock is not None else None


@dataclass
class PodState:
    """Everything the dashboard needs to know about the current pod session."""
    pod_id: Optional[str] = None
    template_id: Optional[str] = None  # ephemeral template carrying this launch's bootstrap
    status: str = "offline"          # offline | idle | creating | starting | running | terminating | error
    gpu_label: str = ""
    cost_per_hr: float = 0.0
    created_at: float = 0.0          # unix seconds when we requested creation
    running_since: float = 0.0       # unix seconds when the pod first reported RUNNING
    last_activity: float = 0.0       # unix seconds of last generation activity (idle watchdog)
    error: str = ""
    # TERMINATE-REQUESTED FLAG (2026-09-24): True once terminate_pod() was
    # called for the current session (user Terminate button, exit failsafe,
    # idle watchdog, auto-terminate). Lets the boot-abort path distinguish a
    # DELIBERATE terminate (neutral — no success/failure recorded) from a pod
    # CRASHING on its own (recorded as an ERROR on the GPU pair).
    terminate_requested: bool = False
    proxy_base_url: str = ""         # https://{pod_id}-8188.proxy.runpod.net
    comfy_ready: bool = False        # True once ComfyUI answered a health check
    ready_at: float = 0.0            # unix seconds when that happened (0 = not yet)
    # Models queued for download at launch (type/url/filename each). Kept so
    # generation can wire LoRA loaders for exactly what was requested.
    queued_models: list[dict[str, str]] = field(default_factory=list)
    # BOOT MODEL SET (fix 2026-09-24, seen live 23:41 run): the EXACT model set
    # the bootstrap script downloads at boot. The boot probe verifies against
    # THIS set — models queued AFTER the launch started (a racing add_model or
    # a queue job's models) are NOT in the bootstrap; they live-download after
    # ComfyUI is ready, so expecting them at boot caused false
    # "0 checkpoints visible" aborts that killed healthy boots.
    boot_models: list[dict[str, str]] = field(default_factory=list)
    # AI-STARTED FLAG (generation queue, 2026-09-21): True when the AI agent
    # launched this pod. The queue worker uses it to auto-terminate the pod
    # when the queue drains ($0-idle guarantee). User-started pods stay up
    # (the idle watchdog still guards them).
    ai_started: bool = False
    # GPU STATS ATTRIBUTION (2026-09-24): the winning deploy's GPU type id +
    # cloud (e.g. "NVIDIA GeForce RTX 4090" + "COMMUNITY") so boot completion,
    # stall relays, and generation results can be attributed to the right
    # GPU+cloud pair in the reliability stats (backend/gpu_stats.py —
    # diagnostics only; nothing reads these numbers to make decisions).
    gpu_id: str = ""
    cloud_type: str = ""
    # POD DISK GROUND TRUTH (2026-10-01): the pod's REAL container-disk usage,
    # polled from the reporter's /disk endpoint every ~30 s while the pod runs.
    # Diagnostics + UI only — the generation card shows "Disk X / Y GB" and the
    # queue's ON-DEMAND disk reclaim reads the live value through _poll_disk();
    # nothing here makes kill/terminate decisions.
    disk_total_gb: float = 0.0
    disk_used_gb: float = 0.0
    disk_free_gb: float = 0.0
    disk_alloc_gb: float = 0.0  # the pod's OWN allocated disk (set at launch)
    # WHERE-TO-GENERATE (2026-12-15): which compute provider runs this session.
    # "runpod_pod" = today's pods (every field above behaves exactly as before).
    # For other providers pod_id holds the provider's handle, status_base_url is
    # the status-helper URL and auth_headers are sent on every request to the
    # ComfyUI + status URLs. auth_headers values are NEVER put in to_dict.
    provider: str = "runpod_pod"
    # BOOT VIA LIVE DOWNLOAD (2026-12-15): True for providers whose worker does NOT
    # run the bootstrap (RunPod Serverless starts from a pre-built image). Models
    # not baked into the image live-download after the worker is up, so the boot
    # "0 checkpoints visible" abort must not fire for these sessions.
    boot_via_live: bool = False
    status_base_url: str = ""
    auth_headers: dict = field(default_factory=dict)
    # PARKED-POD POOL (2026-12-19): True when this RunPod pod was created with
    # mounts.persistent + PARK_PERSIST=1 so stopping it preserves /workspace.
    parkable: bool = False

    def to_dict(self) -> dict[str, Any]:
        now = time.time()
        runtime_hours = 0.0
        if self.running_since:
            runtime_hours = max(0.0, (now - self.running_since) / 3600)
        # The launch clock belongs to this state only while it is the same pod (or the GPU search
        # that has no pod yet). A pod this app did not launch itself has none: 0 / empty.
        # The clock of the manager that owns this state (each session has its own launch clock).
        managers = list(_ALL_MANAGERS)
        clock = next((m._boot_clock for m in managers if m.state is self), None)
        if clock is None and self.pod_id:
            clock = next((m._boot_clock for m in managers
                          if m._boot_clock is not None and m._boot_clock.pod_id == self.pod_id), None)
        if clock is not None and not (
            (self.pod_id and clock.pod_id == self.pod_id)
            or (not self.pod_id and clock.pod_id is None and self.status in ("creating", "starting"))
        ):
            clock = None
        return {
            "billing_started_at": self.running_since or 0,
            "ready_at": self.ready_at or 0,
            "server_now": now,
            "launch_started_at": clock.launch_t0 if clock else 0,
            "step_times": clock.snapshot() if clock else {},
            "pod_id": self.pod_id,
            "status": self.status,
            "gpu_label": self.gpu_label,
            # Mods_to_make.md line 15 (2026-09-27): the generation status card
            # shows the selected GPU + VRAM + cost; gpu_id lets the frontend look
            # up the catalog's vram_gb when the label does not already carry it.
            "gpu_id": self.gpu_id,
            # Mods_to_make.md line 15 (2026-09-28): the generation status card
            # shows a Secure/Community cloud tag under the GPU name, so the
            # frontend needs the cloud the pod actually launched on.
            "cloud_type": self.cloud_type,
            "cost_per_hr": self.cost_per_hr,
            "estimated_cost": round(runtime_hours * self.cost_per_hr, 4),
            "runtime_minutes": round((now - self.running_since) / 60) if self.running_since else 0,
            # SECOND-PRECISION RUNTIME (Mods_to_make.md "Now", 2026-09-23): the
            # dashboard's "Active time" line shows mm:ss, which needs seconds —
            # runtime_minutes stays for the AI snapshot and older consumers.
            "runtime_seconds": int(max(0.0, now - self.running_since)) if self.running_since else 0,
            "idle_minutes": round((now - self.last_activity) / 60) if self.last_activity else 0,
            "error": self.error,
            "comfy_url": self.proxy_base_url,
            "comfy_ready": self.comfy_ready,
            "provider": self.provider,
            "provider_label": _provider_label(self.provider),
            "has_auth_headers": bool(self.auth_headers),
            # POD DISK GROUND TRUTH (2026-10-01): the generation card's disk line
            # reads these; 0.0 = not polled yet (the frontend hides the line).
            "disk_total_gb": round(self.disk_total_gb, 2),
            "disk_used_gb": round(self.disk_used_gb, 2),
            "disk_free_gb": round(self.disk_free_gb, 2),
        }


def _provider_label(key: str) -> str:
    """Plain-English provider name (registry import kept lazy; never raises)."""
    try:
        from backend.providers.registry import label_for
        return label_for(key)
    except Exception:
        return {"runpod_pod": "RunPod Pod"}.get(key, key)


def _merge_model_sets(primary: list[dict[str, Any]], extra: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Union of two model lists by filename (primary order first, then any
    extra models not already present). Used by create_pod so models queued
    WHILE a launch/deploy is in flight are never silently wiped from the
    queue (seen live 2026-09-24 00:41 run ag_150a231d292c: the queue
    fluctuated 2->3->2->2->3 as each deploy attempt replaced the state, and
    4 of 7 models never reached the pod)."""
    def _key(m: dict[str, Any]) -> str:
        return (
            str(m.get("filename") or "").strip().lower()
            or str(m.get("url") or "").rsplit("/", 1)[-1].lower()
        )
    merged: list[dict[str, Any]] = [dict(m) for m in (primary or [])]
    seen = {_key(m) for m in merged if _key(m)}
    for m in (extra or []):
        k = _key(m)
        if k and k not in seen:
            merged.append(dict(m))
            seen.add(k)
    return merged


# VIDEO VRAM CALIBRATION (measured 2026-11-23): the working set of a video DiT
# sampler scales with the token count frames × (W/16) × (H/16). Calibrated
# from the MiniMax H3 failure: 360 frames @ 1920x1088 (2.94 M tokens) OOM'd a
# 48 GB A40, while 120 frames fits — ~15 KB per token (x1.25 safety) with a
# 4 GB floor. This pushes 15 s/1080p to an 80 GB card and lets 5 s/1080p stay
# on 48 GB, both matching the real behavior.
_VIDEO_BYTES_PER_TOKEN = 15_000.0
_VIDEO_EXTRA_FLOOR_GB = 4.0


def _effective_video_bytes_per_token(model_set: Any = None) -> float:
    """Return learned bytes/token for the video model family, or _VIDEO_BYTES_PER_TOKEN."""
    try:
        names = " ".join(str(m.get("filename") or "").lower() for m in (model_set or []) if isinstance(m, dict))
        has_wan = "wan" in names
        has_minimax = "minimax" in names
        if has_wan and has_minimax:
            pipeline = "wanh3"
        elif has_minimax:
            pipeline = "minimax"
        elif has_wan:
            pipeline = "wan22"
        else:
            pipeline = None
        # Calibrated for H3 / WanH3 with sparse_attention + int8_vae (~29-31 GB for 120f @ 2048x1152).
        _default_bpt = 5_000.0 if pipeline in ("minimax", "wanh3") else _VIDEO_BYTES_PER_TOKEN
        from backend import gpu_stats
        val, is_learned = gpu_stats.get_video_bytes_per_token(pipeline, default=_default_bpt)
        if is_learned:
            logger.info("[PodManager] Video VRAM sizing using learned %.0f bytes/token for %s (default %.0f).", val, pipeline, _default_bpt)
        return float(val)
    except Exception:
        return _VIDEO_BYTES_PER_TOKEN


# Seconds of zero download growth after which the app stops the pod (user-owned value, unchanged;
# one constant so the warning text and the auto-terminate always agree).
_BOOT_STALL_TERMINATE_S = 300
_ESTIMATE_WARNED: set[str] = set()   # models already warned about (size unknown -> estimate)


def _normalise_model_types(model_set: Any) -> int:
    """Make every model dict carry "type" (IN PLACE). The AI's plan writes the
    kind as "model_type" (checkpoints / text_encoders / vae / loras); the
    sizing code reads "type" only, which sized a 2K H3 video job at 0 GB.
    Returns how many entries were fixed; logs once per call when any were."""
    fixed: list[str] = []
    try:
        for m in model_set or []:
            if isinstance(m, dict) and not m.get("type") and m.get("model_type"):
                m["type"] = m["model_type"]
                fixed.append(str(m["model_type"]))
    except TypeError:
        return 0
    if fixed:
        logger.info(
            "[PodManager] Model entry used 'model_type' (%s) — treated as type for sizing (%d entr%s).",
            ", ".join(sorted(set(fixed))), len(fixed), "y" if len(fixed) == 1 else "ies",
        )
    return len(fixed)


_HYBRID_FLOOR_LOGGED: set[tuple] = set()  # WanH3 Hybrid floor lines already logged (log only on change)
_UPSCALER_STAGE_ON = False  # no upscaler by default (user decision 2026-12-22): the upscale stage is not part of the floor
_UPSCALER_STAGE_GB = 14.0  # conservative VRAM for the AI video upscale stage (FlashVSR / SeedVR2 3B fp8)


def _vram_floor_for_set(
    model_set: list[dict[str, Any]],
    resolution: tuple[int, int] | None = None,
    frames: int | None = None,
    _legacy_sum: bool = False,
) -> tuple[float, float, float]:
    """Compute the VRAM floor (GB) for ONE model set, mirroring the deploy
    ladder's CONCURRENT-LOAD floor (2026-08-27): only the models that load
    into VRAM AT THE SAME TIME count — diffusion/checkpoint + text encoder +
    vae — using the real file size when known (size_mb -> GB), else a
    conservative per-type default, plus 2 GB headroom, plus the
    resolution-aware bump for the set's base model (user mandate 2026-09-20).

    `resolution` (user decision 2026-10-01): when the caller knows the job's
    ACTUAL chosen (width, height) — the AI may now pick the canvas size per
    image — the bump is computed from THAT size instead of the base model's
    max, so a larger-than-max canvas still gets a big enough GPU.

    `frames` (video, 2026-11-23): when the caller knows the job's total frame
    count, the floor sizes the DiT sampler's working set from
    frames × (W/16) × (H/16) tokens (calibrated ~15 KB/token) — a 360-frame
    1080p clip demands an 80 GB card instead of OOM'ing a 48 GB one.

    Returns (min_vram, concurrent, bump). Used by create_pod for BOTH the
    per-job floor (generation queue — user mandate 2026-09-21) and the
    global-queue fallback, so the two paths can never drift apart.
    """
    CONCURRENT_TYPES = ("diffusion_models", "checkpoints", "text_encoders", "vae")

    def _model_vram_gb(m: dict[str, Any]) -> float:
        mtype = (m.get("type") or "").lower()
        size_mb = m.get("size_mb") or 0.0
        if size_mb > 0:
            # A real model file needs ~file GB in VRAM (verified live
            # 2026-08-26). Convert MB -> GB.
            return size_mb / 1024.0
        # Fallback per-type estimates when the real size is unknown.
        if mtype in ("diffusion_models", "checkpoints", "text_encoders", "vae"):
            _fn = str(m.get("filename") or m.get("name") or "?")
            if _fn not in _ESTIMATE_WARNED:
                _ESTIMATE_WARNED.add(_fn)
                logger.warning(
                    "[PodManager] Size unknown for %s (%s) — using the %.0f GB estimate for the VRAM floor.",
                    _fn, mtype, 13.0 if mtype in ("diffusion_models", "checkpoints") else 5.0 if mtype == "text_encoders" else 1.0,
                )
        if mtype in ("diffusion_models", "checkpoints"):
            return 13.0  # a large diffusion model / checkpoint (~12.8 GB)
        if mtype in ("text_encoders",):
            return 5.0   # qwen3vl 4B fp16 (~4.8 GB)
        if mtype in ("vae",):
            return 1.0   # small
        return 0.0       # loras/upscale/controlnet/embeddings swap in/out

    if not model_set:
        return 0.0, 0.0, 0.0
    # Wan long-video extras (Stable Video Infinity LoRAs + the I2V pair) are loaded one pair at a time; they never raise the floor.
    model_set = [m for m in model_set if not (isinstance(m, dict) and m.get("svi_extra"))]
    if not model_set:
        return 0.0, 0.0, 0.0
    _normalise_model_types(model_set)
    # MIXED QUEUE (2026-12-20, seen live 02:17): a plan that makes an opening still AND a video queues
    # BOTH model stacks, and a job with no explicit models copies the whole queue. Sizing the still for
    # the H3 files too (or the video for the image stack) produced a 55 GB floor that dropped every 48 GB
    # card. A job only loads ITS OWN family: for a video, drop the image stack; for an image, drop the
    # video-family files. Applied only when the set really holds both kinds.
    try:
        _VID_TOK = ("minimax", "h3_", "wan", "ltx", "vace", "umt5")
        _CORE = ("diffusion_models", "checkpoints", "text_encoders", "vae")
        def _is_vid(m: dict[str, Any]) -> bool:
            _fn = str(m.get("filename") or m.get("name") or "").lower()
            return any(t in _fn for t in _VID_TOK)
        _core = [m for m in model_set if isinstance(m, dict) and (m.get("type") or "").lower() in _CORE]
        _vid = [m for m in _core if _is_vid(m)]
        _img = [m for m in _core if not _is_vid(m)]
        if _vid and _img:
            _drop = _img if int(frames or 0) > 0 else _vid
            _keep_ids = {id(m) for m in _drop}
            model_set = [m for m in model_set if id(m) not in _keep_ids]
            logger.log(
                logging.DEBUG if _legacy_sum else logging.INFO,
                "[PodManager] VRAM floor for a %s job: ignoring %d %s-stack model(s) queued for other jobs in the same plan.",
                "video" if int(frames or 0) > 0 else "image", len(_drop), "image" if int(frames or 0) > 0 else "video",
            )
    except Exception as _mx_exc:
        logger.info("[PodManager] Mixed-queue VRAM split skipped (%s) — sizing the whole set.", _mx_exc)
    concurrent = sum(
        _model_vram_gb(m) for m in model_set
        if (m.get("type") or "").lower() in CONCURRENT_TYPES
    )
    if concurrent <= 0:
        # No real sizes and no concurrent types known — fall back to the
        # largest single model so we never under-size.
        concurrent = max((_model_vram_gb(m) for m in model_set), default=0.0)
    if concurrent <= 0:
        return 0.0, 0.0, 0.0
    min_vram = concurrent + 2.0  # headroom for activations + ComfyUI
    bump = 0.0
    # RESOLUTION-AWARE VRAM BUMP (user mandate 2026-09-20): the concurrent-load
    # floor above is sized for ~1024x1024. The default resolution now FOLLOWS
    # the model (Krea-2 -> 2K 2048x1152 since 2026-09-20; was 4K UHD 3840x2160),
    # and a larger latent needs more VRAM. Conservative estimate: scale the
    # concurrent load by the latent-pixel ratio, capped at +25 GB so a 4K
    # Krea-2 set (~19 GB concurrent) demands a 48 GB card (A6000/A40/L40) —
    # never a 24 GB card that would OOM. The exact number is tuned after the
    # first real 4K run.
    try:
        from backend.recipe_library import model_max_resolution
        _base = next(
            (m for m in model_set if (m.get("type") or "").lower() in ("diffusion_models", "checkpoints")),
            None,
        )
        if _base:
            # ACTUAL-JOB RESOLUTION (user decision 2026-10-01): when the caller
            # knows the job's chosen (width, height), size for THAT canvas —
            # the AI may now pick a portrait/square/larger canvas per image.
            if resolution and int(resolution[0]) > 0 and int(resolution[1]) > 0:
                _mw, _mh = int(resolution[0]), int(resolution[1])
                logger.info(
                    "[PodManager] VRAM floor sized for the job's ACTUAL canvas %dx%d (not the model max).",
                    _mw, _mh,
                )
            else:
                _mw, _mh = model_max_resolution(_base)
                # VIDEO CANVAS (2026-12-22, seen live in T1 H3 run 2): a VIDEO job with no canvas of its own ("0x0")
                # fell back to the base model's IMAGE max (2048x1152) and sized a 51.7 GB floor that refused a booted
                # 48 GB pod, while the early start sized the same job at 864x480 (31 GB). A video renders at its
                # family's render canvas (the same table the graph builder and the early start use), never the image max.
                if int(frames or 0) > 0:
                    try:
                        from backend.recipe_library import _detect_video_family as _dvf_c, _VIDEO_FAMILY_DEFAULTS as _vfd_c, models_have_wanh3_still as _mhs_c
                        _fam_c = _dvf_c([str(m.get("filename") or "") for m in model_set
                                         if (m.get("type") or "").lower() in ("diffusion_models", "checkpoints")],
                                        wanh3_still=_mhs_c(model_set))
                        _fd_c = _vfd_c.get(_fam_c) or {}
                        _fw_c, _fh_c = int(_fd_c.get("width") or 0), int(_fd_c.get("height") or 0)
                        if _fw_c > 0 and _fh_c > 0:
                            logger.info(
                                "[PodManager] Video VRAM floor canvas: expected a video canvas, found none on the job (image model max would be %dx%d) -> using the %s video render canvas %dx%d.",
                                _mw, _mh, _fam_c, _fw_c, _fh_c,
                            )
                            _mw, _mh = _fw_c, _fh_c
                        else:
                            logger.info("[PodManager] Video VRAM floor canvas: no video family found for the job's models (family '%s') - keeping the model max %dx%d.", _fam_c, _mw, _mh)
                    except Exception as _vc_exc:
                        logger.info("[PodManager] Video VRAM floor canvas lookup skipped (%s) - keeping %dx%d.", _vc_exc, _mw, _mh)
            _ratio = ((_mw / 8.0) * (_mh / 8.0)) / (128.0 * 128.0)
            _frames = int(frames or 0)
            if _frames > 0:
                # VIDEO BRANCH (2026-11-23): a video DiT samples a latent of
                # frames × (W/16) × (H/16) tokens — the working set grows with
                # FRAMES, which the image bump never saw (that is why 360 frames
                # @ 1080p OOM'd a 48 GB A40 while the floor said 24 GB). Floor =
                # max(concurrent weights, checkpoint + video working set).
                _tokens = _frames * (_mw // 16) * (_mh // 16)
                _video_extra = max(_tokens * _effective_video_bytes_per_token(model_set) / (1024 ** 3), _VIDEO_EXTRA_FLOOR_GB)
                _ckpt_gb = _model_vram_gb(_base)
                # PEAK-STAGE SIZING (user-approved 2026-12-20): ComfyUI runs with
                # --disable-smart-memory, so the text encoder is freed after the
                # prompt is encoded and is NOT resident while the sampler runs
                # (backend/video_segments.py sizes segments the same way). A video
                # job therefore needs max(text-encode stage, sampling stage), not
                # the sum of every model. The image resolution bump is NOT added on
                # top: the video working set already scales with the canvas
                # (frames x W/16 x H/16 tokens), so adding it would count the canvas twice.
                _te_gb = sum(_model_vram_gb(m) for m in model_set if (m.get("type") or "").lower() == "text_encoders")
                _dit_models = [m for m in model_set if (m.get("type") or "").lower() in ("diffusion_models", "checkpoints")]
                _wan22_high = any("wan" in str(m.get("filename") or "").lower() and "2.2" in str(m.get("filename") or "").lower() and "high" in str(m.get("filename") or "").lower() for m in _dit_models)
                _wan22_low = any("wan" in str(m.get("filename") or "").lower() and "2.2" in str(m.get("filename") or "").lower() and "low" in str(m.get("filename") or "").lower() for m in _dit_models)
                _is_wan22_moe = len(_dit_models) >= 2 and _wan22_high and _wan22_low
                if _is_wan22_moe:
                    _dit_gb = max(_model_vram_gb(m) for m in _dit_models)
                    logger.info("[PodManager] Wan 2.2 MoE sequential experts: sizing VRAM for ONE active expert (%.1f GB) instead of both.", _dit_gb)
                else:
                    _dit_gb = sum(_model_vram_gb(m) for m in _dit_models)
                if _dit_gb <= 0:
                    _dit_gb = _ckpt_gb
                _vae_gb = sum(_model_vram_gb(m) for m in model_set if (m.get("type") or "").lower() == "vae")
                _lora_models = [m for m in model_set if (m.get("type") or "").lower() == "loras"]
                if _is_wan22_moe:
                    _sum_high = sum(_model_vram_gb(m) for m in _lora_models if "high" in str(m.get("filename") or "").lower() and "low" not in str(m.get("filename") or "").lower())
                    _sum_low = sum(_model_vram_gb(m) for m in _lora_models if "low" in str(m.get("filename") or "").lower() and "high" not in str(m.get("filename") or "").lower())
                    _sum_shared = sum(_model_vram_gb(m) for m in _lora_models if not ("high" in str(m.get("filename") or "").lower() or "low" in str(m.get("filename") or "").lower()) or ("high" in str(m.get("filename") or "").lower() and "low" in str(m.get("filename") or "").lower()))
                    _lora_gb = max(_sum_high, _sum_low) + _sum_shared
                else:
                    _lora_gb = sum(_model_vram_gb(m) for m in _lora_models)
                _text_stage = (_te_gb + 2.0) if _te_gb > 0 else 0.0
                _sampling_stage = _dit_gb + _vae_gb + _lora_gb + _video_extra + 2.0
                # UPSCALE STAGE (Long-form 7, 2026-12-22): the finished frames are upscaled by an AI model
                # (FlashVSR by default; SeedVR2 3B fp8 is similar) AFTER sampling, when the sampler's weights are
                # freed (--disable-smart-memory), so it is another peak stage, never added on top. Conservative
                # working set; it can only raise the floor, never lower it.
                # User decision 2026-12-22: NO upscaler by default, so the stage counts only when an upscaler is on
                # (_UPSCALER_STAGE_ON, False by default: the launch has no per-job upscaler choice to read).
                _upscale_stage = _UPSCALER_STAGE_GB if _UPSCALER_STAGE_ON else 0.0
                min_vram = max(_text_stage, _sampling_stage, _upscale_stage)
                if _upscale_stage > max(_text_stage, _sampling_stage):
                    logger.info("[PodManager] Video VRAM floor raised by the upscaler stage: expected %.1f GB (text/sampling), upscale stage needs %.1f GB.", max(_text_stage, _sampling_stage), _upscale_stage)
                bump = _video_extra
                # WANH3 HYBRID (Long-form 8): say in plain words what the combined Wan + H3 set needs. The floor above
                # already sizes the biggest single stage (the experts and H3 never sit in VRAM together because ComfyUI
                # frees each model after use); the user allows a bigger, dearer card for the hybrid, so nothing caps it.
                try:
                    from backend.recipe_library import _detect_video_family as _dvf, models_have_wanh3_still as _mhs_h
                    _hy_family = _dvf([str(m.get("filename") or "") for m in _dit_models], wanh3_still=_mhs_h(_dit_models))
                    if _hy_family in ("wanh3", "wani2vh3"):
                        _fl = lambda m: str(m.get("filename") or "").lower()
                        _wan_set_gb = (max((_model_vram_gb(m) for m in _dit_models if "wan" in _fl(m)), default=0.0)
                                       + sum(_model_vram_gb(m) for m in model_set if (m.get("type") or "").lower() in ("text_encoders", "vae") and ("umt5" in _fl(m) or "wan" in _fl(m))))
                        _h3_set_gb = (sum(_model_vram_gb(m) for m in _dit_models if "minimax" in _fl(m))
                                      + sum(_model_vram_gb(m) for m in model_set if (m.get("type") or "").lower() in ("text_encoders", "vae") and "minimax" in _fl(m)))
                        _key = (round(min_vram, 1), round(_wan_set_gb, 1), round(_h3_set_gb, 1))
                        if _key not in _HYBRID_FLOOR_LOGGED:
                            _HYBRID_FLOOR_LOGGED.add(_key)
                            logger.info(
                                "[PodManager] %s needs %.1f GB of video memory: Wan set %.1f GB (one expert + UMT5 + VAE) + H3 set %.1f GB (model + Qwen3-VL + VAEs) "
                                "- sized by the biggest single stage plus the %d-frame working set (%.1f GB); no cap on the card size for the hybrid.",
                                "Pseudo-hybrid (Wan I2V -> H3 refine)" if _hy_family == "wani2vh3" else "WanH3 Hybrid",
                                min_vram, _wan_set_gb, _h3_set_gb, _frames, _video_extra,
                            )
                except Exception as _hy_exc:
                    logger.info("[PodManager] WanH3 Hybrid floor note skipped (%s).", _hy_exc)
                logger.info(
                    "[PodManager] Video VRAM floor (peak stage): text-encode %.1f GB, sampling %.1f GB (checkpoint %.1f + VAEs %.1f + LoRAs %.1f + working set %.1f for %d frames at %dx%d) -> floor %.1f GB.",
                    _text_stage, _sampling_stage, _dit_gb, _vae_gb, _lora_gb, _video_extra, _frames, _mw, _mh, min_vram,
                )
            elif _ratio > 1.0:
                # RESOLUTION BUMP (recalibrated 2026-09-21): the bump covers the
                # EXTRA activation VRAM for a larger latent — only activations
                # scale with latent pixels, the model weights do not. 2K
                # (2048x1152, ratio 2.25) needs only a small bump so a 2K
                # Krea-2 set (~19 GB concurrent with fallback sizes) fits a
                # 24 GB card again (the session-76 promise was never actually
                # delivered — the old 4K-era formula still forced ~44 GB).
                # 4K keeps the old conservative formula (capped +25 GB -> a
                # 48 GB card, the original intent).
                # Smooth activation ramp (2026-12-21): replaces the old 2.5x cliff
                # so extra activation VRAM scales smoothly with latent ratio.
                bump = min(25.0, round((_ratio - 1.0) * 2.5, 1))
                min_vram = concurrent + 2.0 + bump
                logger.info(
                    "[PodManager] Resolution-aware VRAM bump: base model max %dx%d -> latent ratio %.1fx, +%.0f GB (floor now %.0f GB).",
                    _mw, _mh, _ratio, bump, min_vram,
                )
    except Exception as exc:
        logger.warning("[PodManager] Resolution-aware VRAM bump could not run (%s) — using the model-size floor only.", exc)
    return min_vram, concurrent, bump


def _torch_variant_for_gpu(gpu_id: str) -> str:
    """Pick the Python/CUDA stack for an accepted GPU (2026-11-29).

    Blackwell GPUs (compute capability 12.0 / sm_120 — catalog ids contain
    "Blackwell") need CUDA-13 torch wheels, or ComfyUI hangs at "Model
    Initializing ... 0%" with "PYTORCH CUDA VERSION BELOW 13.0". Everything
    else (Ampere, Ada, Hopper) uses the base image's proven cu128 stack
    unchanged. The bootstrap builds/uses one venv per family on the volume.

    Verified 2026-11-29 from the live PyTorch indexes and the runpod/pytorch
    container sources: the base image (runpod/pytorch:1.0.2-cu1281-torch280-
    ubuntu2404) ships Python 3.12 + torch 2.8.0+cu128; download.pytorch.org/whl/
    cu130 has torch 2.9.0+cu130 cp312 + torchvision 0.24.0+cu130 cp312, and
    runpod's own containers README says Blackwell needs CUDA 13 with torch >= 2.9.
    """
    return "cu13" if "blackwell" in str(gpu_id or "").lower() else "cu128"


def _min_cuda_version_for_gpu(gpu_id: str) -> str:
    """Require CUDA 12.8+ hosts (13.0 for Blackwell) so RunPod never assigns an outdated driver."""
    return "13.0" if _torch_variant_for_gpu(gpu_id) == "cu13" else "12.8"


# USER DECISION 2026-12-19 ("Let's do your recommended 3 min"): a WOKEN parked pod
# (its disk already holds ComfyUI + the models) must be ready within 3 minutes or it
# is terminated. Fresh pods keep the normal 900 s default of wait_until_comfy_ready.
RESUME_READY_TIMEOUT_S = 180.0


def _load_parked_pod_settings() -> dict[str, Any]:
    """Load persisted parked-pod + keep-warm settings from data_file('parked_pod_settings.json')."""
    defaults: dict[str, Any] = {
        "park_enabled": True,
        "park_race_losers": True,
        "race_swap_enabled": True,
        "keep_warm_enabled": True,
        "keep_warm_minutes": 5,
        "parked_idle_terminate_minutes": 60,
    }
    try:
        from backend.data_paths import data_file
        path = data_file("parked_pod_settings.json")
        if path.exists():
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                kw_min = int(raw.get("keep_warm_minutes", defaults["keep_warm_minutes"]))
                idle_min = int(raw.get("parked_idle_terminate_minutes", defaults["parked_idle_terminate_minutes"]))
                return {
                    "park_enabled": bool(raw.get("park_enabled", defaults["park_enabled"])),
                    "park_race_losers": bool(raw.get("park_race_losers", defaults["park_race_losers"])),
                    "race_swap_enabled": bool(raw.get("race_swap_enabled", defaults["race_swap_enabled"])),
                    "keep_warm_enabled": bool(raw.get("keep_warm_enabled", defaults["keep_warm_enabled"])),
                    "keep_warm_minutes": max(1, min(120, kw_min)),
                    "parked_idle_terminate_minutes": max(5, min(1440, idle_min)),
                }
    except Exception as exc:
        logger.warning("[PodManager] Could not load parked_pod_settings.json (%s) — using defaults.", exc)
    return defaults


def _save_parked_pod_settings(settings: dict[str, Any]) -> None:
    """Save parked-pod + keep-warm settings to data_file('parked_pod_settings.json')."""
    try:
        from backend.data_paths import data_file
        path = data_file("parked_pod_settings.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    except Exception as exc:
        logger.warning("[PodManager] Could not save parked_pod_settings.json: %s", exc)


class SharedPods:
    """What every session's pod manager shares: the parked pool and its settings, the
    shutdown flag, app-run totals, the fast-boot volume and small caches. One object for
    the whole app; each training manager gets a private one of its own."""

    def __init__(self) -> None:
        self.managers: "weakref.WeakSet[RunPodManager]" = weakref.WeakSet()  # everyone using this object
        # PARKED-POD POOL + KEEP-WARM (2026-12-19):
        # Stop idle pods instead of terminating so /workspace persists across
        # sessions, with optional Keep-Warm window before parking and automatic
        # idle / shutdown termination.
        _ps = _load_parked_pod_settings()
        self.park_enabled: bool = bool(_ps["park_enabled"])
        self.park_race_losers: bool = bool(_ps.get("park_race_losers", True))
        self.race_swap_enabled: bool = bool(_ps.get("race_swap_enabled", True))
        self.keep_warm_enabled: bool = bool(_ps["keep_warm_enabled"])
        self.keep_warm_minutes: int = int(_ps["keep_warm_minutes"])
        self.parked_idle_terminate_minutes: int = int(_ps["parked_idle_terminate_minutes"])
        self._parked_pods: list[dict[str, Any]] = []
        # Parked pods taken out of the pool by a running wake-up or delete: pod id -> session id.
        self.claimed: dict[str, str] = {}
        self.claimed_entries: dict[str, dict[str, Any]] = {}
        self.deleting: set[str] = set()
        self.parking_pod_ids: set[str] = set()   # session pods being stopped into the pool right now
        self._terminate_all_parked_seq: int = 0
        self._last_park_activity_ts: float = 0.0
        # HOURLY SPENDING LIMIT: only pod_managers.shared's copies are used (training included).
        self.spend = SpendGate()
        # Race pods that bill but are no manager's session pod: pod id -> $/h.
        self.background_rates: dict[str, float] = {}
        self.listed_pod_ids: set[str] = set()   # every pod id an account listing has shown
        # SHUTDOWN FLAG (2026-11-29, seen live: 7 orphaned volumes): app close /
        # terminate-all sets this; the DC-hop loop checks it before creating a
        # NEW volume, so a shutdown in the middle of a hop cannot spawn another
        # volume that nothing will ever clean up.
        self.shutting_down = False
        # Totals for this run of the app.
        self._session_pod_count = 0
        self._session_dc_rejection_recorded = False  # one availability trial per app run
        self._session_dc_stats: dict[str, Any] = {"attempts": 0, "accepted": 0, "rejected": 0, "boots_ok": 0}
        self._last_pod_end_ts = 0.0
        # FAST-BOOT NETWORK VOLUME (2026-11-29): app-scoped volume state. The
        # volume exists only while a fast-boot burst is active; it is deleted on
        # app close, on the idle timeout, and by the startup sweep.
        try:
            from backend.generation_queue import load_fast_boot_setting
            _fbs = load_fast_boot_setting()
            self.fast_boot_enabled = bool(_fbs.get("enabled"))
            self.fast_boot_timeout_min = float(_fbs.get("timeout_min") or FAST_BOOT_DEFAULT_TIMEOUT_MIN)
        except Exception:
            self.fast_boot_enabled = True
            self.fast_boot_timeout_min = FAST_BOOT_DEFAULT_TIMEOUT_MIN
        self._fast_boot_volume: Optional[dict[str, Any]] = None   # {"id","dc","size"}
        self._fast_boot_dc = ""
        self._fast_boot_retired: dict[str, dict] = {}  # dc -> volume kept for reuse
        self._fast_boot_filled = False        # the session volume has ComfyUI+models
        # Account-wide lookups and caches.
        self._nv_available_dcs: list[str] = []  # learned from the API's 400 hint
        self._live_dc_avail: dict[str, Any] = {}   # catalog stock snapshot
        self._live_dc_avail_ts = 0.0
        self._model_size_cache: Optional[dict] = None
        self._resolved_url_cache: Optional[dict] = None
        self._last_account_email: Optional[str] = None
        self.last_launch_order: list[dict[str, Any]] = []  # newest ladder of any session (display only)

    def claim(self, pod_id: str, session_id: str = "", deleting: bool = False) -> Optional[dict[str, Any]]:
        """Take one parked pod out of the pool for a wake-up or a delete. Synchronous: call it
        BEFORE the first await on that pod. Returns the pool entry, or None if it is not free."""
        pid = str(pod_id or "")
        if not pid or pid in self.claimed:
            return None
        entry = next((p for p in self._parked_pods if str(p.get("pod_id") or "") == pid), None)
        if entry is None:
            return None
        self._parked_pods = [p for p in self._parked_pods if str(p.get("pod_id") or "") != pid]
        self.claimed[pid] = session_id
        self.claimed_entries[pid] = entry
        if deleting:
            self.deleting.add(pid)
        return entry

    def release(self, pod_id: str, put_back: bool) -> None:
        """End a claim. put_back returns the pod to the pool. Does nothing without a claim."""
        pid = str(pod_id or "")
        entry = self.claimed_entries.pop(pid, None)
        self.claimed.pop(pid, None)
        self.deleting.discard(pid)
        if entry is not None and put_back:
            self._parked_pods = [p for p in self._parked_pods if str(p.get("pod_id") or "") != pid] + [entry]


def _session_bound(fn):
    """Run a manager coroutine bound to the manager's own session, so everything under it
    (callbacks, tasks, events) works for that session even when another one called."""
    @functools.wraps(fn)
    async def wrapper(self, *args, **kwargs):
        with self._bound():
            return await fn(self, *args, **kwargs)
    return wrapper


# Spending reservations held by the launch running in this context.
_SPEND_HELD: "contextvars.ContextVar[list[int]]" = contextvars.ContextVar("crd_spend_held")


def _spend_scope(fn):
    """Whatever the wrapped launch step reserves is released however it ends."""
    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        token = _SPEND_HELD.set([])
        try:
            return await fn(*args, **kwargs)
        finally:
            _spend_done()
            _SPEND_HELD.reset(token)
    return wrapper


# The one-off template made by the launch running in this context.
_TEMPLATE_HELD: "contextvars.ContextVar[dict]" = contextvars.ContextVar("crd_template_held")


def _template_scope(fn):
    """A launch that ends without a pod (refused, failed, stopped) deletes the template it made."""
    @functools.wraps(fn)
    async def wrapper(self, *args, **kwargs):
        held: dict = {}
        token = _TEMPLATE_HELD.set(held)
        try:
            return await fn(self, *args, **kwargs)
        except BaseException:
            if held.get("id"):
                await asyncio.shield(self._drop_failed_template(held))
            raise
        finally:
            _TEMPLATE_HELD.reset(token)
    return wrapper


def _note_unsure_deploy() -> None:
    """A deploy request got no reply, so a pod may exist: the launch's template is kept."""
    held = _TEMPLATE_HELD.get(None)
    if held is not None:
        held["unsure"] = True


def _spend_take(rate: float) -> bool:
    """Reserve $/h for one request that can start billing. Synchronous; False = no room."""
    got = pod_managers.shared.spend.reserve(rate, pod_managers.app_spend_rate())
    if got is None:
        return False
    held = _SPEND_HELD.get(None)
    if held is not None:
        held.append(got)
    return True


def _forget_gone_pods(candidates: set, listed: set) -> None:
    """Stop counting extra pods that a full account listing no longer has. Ends nothing."""
    for pid in candidates - listed:
        rate = pod_managers.shared.background_rates.pop(pid, None)
        if rate is not None:
            logger.info("[PodManager] Pod %s is no longer on the account - its $%.2f/h is no longer counted under the spending limit.", pid, rate)


def _spend_done() -> None:
    """The request was refused, or its pod now counts in the app's own sum."""
    held = _SPEND_HELD.get(None) or []
    while held:
        pod_managers.shared.spend.release(held.pop())


# terminate_pod reasons that are the user's Stop (also used by a deleted session and Terminate all).
USER_STOP_REASONS = ("dashboard request", "user request", "agent plan", "app close", "server shutdown", "terminate-all endpoint")
_RESUME_STOPPED_MSG = "GPU race stopped by terminate: the parked pod's wake-up was cancelled."

STOPPING_MSG = "The app is stopping all pods (closing or Terminate all) — no new pod can be started."


class _LaunchStopped(RuntimeError):
    """A launch ended because stop-everything began."""


class RunPodManager:
    """Owns ONE chat session's ephemeral pod (training runs use their own instance too)."""

    def __init__(self, session_id: str = "", shared: Optional[SharedPods] = None, training: bool = False) -> None:
        self.session_id = str(session_id or "")
        self._is_app = False   # True only for the session-less app-wide manager: it can never launch
        self._shared = shared if shared is not None else SharedPods()
        self.state = PodState()
        self._boot_clock: Optional[_BootClock] = None  # the current launch's clock
        self._parking_pod_id: Optional[str] = None
        self._resuming = 0   # parked-pod wake-ups running for this manager
        # GPU-RACE CANCEL (2026-12-20): set by terminate / terminate-all / agent cancel / shutdown so a running race stops at once.
        self._race_cancel_reason = ""
        self._race_batches_run = 0
        # A launch remembers these numbers at its start, so a Stop still counts after a relaunch cleared the flag.
        self._launch_no = 0
        self._cancel_seq = 0      # every race cancel
        self._cancel_kind = ""
        self._user_stop_seq = 0   # the user's Stop only
        # TRAINING MANAGER (2026-11-26): a per-training-pod instance. It never
        # starts the idle watchdog (see create_pod) — a training run is a long,
        # user-started session with no generation activity to reset the timer.
        self._is_training_pod = bool(training)
        self._poll_task: Optional[asyncio.Task] = None
        self._watchdog_task: Optional[asyncio.Task] = None
        self._client = httpx.AsyncClient(timeout=30.0)
        # Every pod id created in this session. The dashboard only ever shows
        # ONE active pod (self.state.pod_id), but a race could create more than
        # one before the guard trips — so we track ALL of them and terminate
        # every one on shutdown/terminate. This guarantees no pod is ever left
        # running (double-cost bug fixed 2026-08-25).
        self._all_pod_ids: set[str] = set()
        self._creating = False  # in-flight guard against concurrent create_pod
        self._inflight_creates = 0   # create / wake requests sent, reply not yet handled
        self._failed_deletes: list[str] = []   # what the last terminate_pod could not delete
        self._provider_owner = ""    # tag on the items this manager's provider start creates
        # Live boot-progress / stall tracking (reset on every create_pod).
        self._boot_last_bytes = 0.0      # last seen downloaded MB total
        self._boot_last_growth = 0.0     # unix time of the last byte growth
        self._boot_stall_warned = False  # warned the user about a stall already
        self._boot_last_sig = None       # last broadcast progress signature
        self._boot_last_stage = ""
        self._boot_last_stage_secs = None
        self._boot_is_video = False      # True while booting for a video launch (picks the video boot limit)
        self._race_candidates_log = None  # the GPUs requested in the launch race (relayed to the app log)
        # DELIBERATE-TERMINATE TIMESTAMP (user report 2026-11-28, "Auto fix
        # inappropriately"): unix seconds of the last terminate_pod() call. Lets
        # the generation queue and the agent loop tell a user stop apart from a
        # real generation failure and skip the AI self-correct.
        self._last_terminate_ts: float = 0.0
        self._boot_progress_seen = False # got at least one status response
        self._boot_no_progress_warned = False  # warned that NO setup progress ever arrived
        self._boot_active_since: Optional[float] = None  # first time a download showed active
        # Mods_to_make.md line 5 (2026-09-28): the EXACT launch attempt order (the
        # ladder the app iterates) from the most recent create_pod, so the
        # generation card's GPU button can show it. Read by /api/gpu/launch-order.
        self._last_launch_order: list[dict[str, Any]] = []
        # PER-POD NODE-SCHEMA CACHE (speed fix 2026-11-26): the custom-node class
        # types already CONFIRMED present on this pod, keyed by pod id. A node
        # pack cannot uninstall while the pod runs, so jobs 2..N skip the probe
        # round trips (measured ~1 s per job, more on a slow pod proxy). Keyed by
        # pod id so a NEW pod always re-probes.
        self._node_classes_present: dict[str, set[str]] = {}
        # PER-POD BOOT-STATS GUARD (2026-12-13): both the early-launch watcher and
        # the generation queue worker can wait on the same pod concurrently. Track
        # pod IDs whose boot outcome has already been recorded so GpuStats / DC
        # stats / cooldowns record at most ONE sample per pod.
        self._boot_recorded_pod_ids: set[str] = set()
        # WOKEN PARKED PODS (2026-12-19): a pod resumed from the parked pool is NOT a
        # fresh boot — its boot time / boot failure must never enter GPU reliability.
        self._woken_pod_ids: set[str] = set()
        # PER-POD BOOT-FAILURE GUARD (2026-12-13): prevent two concurrent
        # wait_until_comfy_ready watchers from double-counting the 180 s boot
        # failure for the same pod in gpu_stats / gpu_cooldowns / dc_stats.
        self._boot_failure_recorded_pod_ids: set[str] = set()
        # WHERE-TO-GENERATE (2026-12-15): handle -> provider key for sessions
        # started on a NON-RunPod provider, so terminate / delete route to that
        # provider instead of the RunPod DELETE.
        self._provider_handles: dict[str, str] = {}
        # In-flight provider start (2026-12-15, $0-idle fix): a provider deploy can
        # take many minutes (a serverless worker pulling its image) before any handle
        # exists. terminate_pod cancels this task and stops everything on that
        # provider, so a Terminate during the start can never leave it billing.
        self._provider_deploy_task: Optional[asyncio.Task] = None
        self._provider_deploy_key: str = ""
        self._runner_up_tasks: dict[str, Any] = {}   # race runner-ups booting in the background (pod_id -> task)
        self._pod_purpose: str = "image"             # "image" or "video": what the CURRENT pod was started for (set in create_pod)
        self._deliberate_park_ts: float = 0.0        # when the app last parked a pod on purpose (crash-watch guard)
        self._background_boots: dict[str, dict[str, Any]] = {}   # race runner-up / early pod background boots shown in the parked panel
        self._keep_warm_task: Optional[asyncio.Task] = None
        self._keep_warm_deadline: float = 0.0
        self._current_pod_models: list[str] = []
        self._manual_terminate_ts: float = 0.0
        self._shared.managers.add(self)
        _ALL_MANAGERS.add(self)

    # ------------------------------------------------------------------ Sessions

    @contextlib.contextmanager
    def _bound(self):
        if self.session_id and session_ctx.current() != self.session_id:
            with session_ctx.use(self.session_id):
                yield
        else:
            yield

    def _task(self, coro) -> asyncio.Task:
        """Start a background task that stays with this manager's session."""
        with self._bound():
            return asyncio.ensure_future(coro)

    def _stopping(self) -> bool:
        """App close / Terminate all is running: nothing new may be started."""
        return bool(self._shutting_down or (self._is_training_pod and pod_managers.shared.shutting_down))

    def _refuse_if_stopping(self) -> None:
        if self._stopping():
            logger.warning("[PodManager] Refusing to start a pod (session '%s'): expected the app to be running, found it stopping all pods.", self.session_id)
            raise RuntimeError(STOPPING_MSG)

    @contextlib.contextmanager
    def _inflight(self):
        """Wraps one request that can start billing, so terminate-everything waits for its reply."""
        self._inflight_creates += 1
        try:
            yield
        finally:
            self._inflight_creates -= 1

    def _peers(self) -> list["RunPodManager"]:
        """This manager and every other one sharing its pool (training managers: only itself)."""
        return list(self._shared.managers)

    def is_live(self) -> bool:
        """True while this manager owns, is creating, parking or waking a pod."""
        deploying = self._provider_deploy_task is not None and not self._provider_deploy_task.done()
        return bool(
            self._creating or self.state.pod_id or self._all_pod_ids or self._parking_pod_id
            or self._resuming or deploying
            or self.state.status in ("creating", "starting", "running")
        )

    def owns_pod(self, pod_id: str) -> bool:
        return bool(pod_id) and (self.state.pod_id == pod_id or pod_id in self._all_pod_ids
                                 or pod_id in self._runner_up_tasks or self._parking_pod_id == pod_id)

    def status_base(self) -> str:
        """Base URL of the pod status helper for the CURRENT session: the
        provider-supplied URL, or the classic RunPod proxy URL for pods."""
        if self.state.status_base_url:
            return self.state.status_base_url.rstrip("/")
        return f"https://{self.state.pod_id}-{STATUS_PORT}.proxy.runpod.net"

    def auth_headers(self) -> dict:
        """Headers every request to the ComfyUI / status URLs must carry (empty for RunPod pods)."""
        return dict(self.state.auth_headers or {})

    # ------------------------------------------------------------------ GraphQL

    async def _graphql(self, query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
        """Run one GraphQL request against the RunPod API.

        Auth is the Bearer header ONLY. Adding the apiKey URL parameter as well
        makes user queries (myself) silently return null — verified live.

        NOTE: this is a machine-to-machine call to RunPod's programming
        interface (api.runpod.io), NOT a web page — nothing opens in a browser.
        Logged at DEBUG so the 10-second status poll doesn't spam the log;
        callers log their own clear "Calling RunPod API:" lines at INFO.
        """
        if not RUNPOD_API_KEY:
            raise RuntimeError("RUNPOD_API_KEY is not set. Copy .env.example to .env and add your key.")
        logger.debug("[PodManager] Calling RunPod API (GraphQL, machine-to-machine): %s", GRAPHQL_URL)
        payload = {"query": query, "variables": variables or {}}
        resp = await self._client.post(
            GRAPHQL_URL,
            json=payload,
            headers={"Authorization": f"Bearer {RUNPOD_API_KEY}"},
        )
        if resp.status_code != 200:
            # Include the API's own error text so failures are diagnosable from
            # logs alone — with any secrets redacted first.
            logger.error("[PodManager] RunPod API returned HTTP %d (expected 200). Response body: %s", resp.status_code, _redact(resp.text[:1000]))
            resp.raise_for_status()
        data = resp.json()
        if data.get("errors"):
            # Show the full API error so failures are diagnosable from logs alone.
            raise RuntimeError(f"RunPod API returned errors: {_redact(json.dumps(data['errors']))}")
        return data["data"]

    # ------------------------------------------------------------------ GPU catalog

    async def list_gpu_types(self, provider: Optional[str] = None) -> list[dict[str, Any]]:
        """Fetch available GPU types for the selected (or requested) compute provider."""
        prov = str(provider or "").strip().lower()
        if not prov:
            try:
                from backend.providers.registry import get_selected
                prov = get_selected()
            except Exception:
                prov = "runpod_pod"
        if prov == "modal":
            try:
                from backend.providers.modal_provider import list_gpu_types as _modal_gpus
                return _modal_gpus()
            except Exception as exc:
                logger.warning("[PodManager] Could not load Modal GPU catalog (%s).", exc)
                return []
        if prov in ("runpod_serverless", "vast"):
            return []
        query = """
        query {
          gpuTypes {
            id
            displayName
            memoryInGb
            securePrice
            communityPrice
            secureCloud
            communityCloud
          }
        }
        """
        try:
            data = await self._graphql(query)
            types = data.get("gpuTypes") or []
            if not types:
                logger.warning("[PodManager] RunPod GPU query returned 0 types, expected a list — using fallback catalog.")
                return [
                    {**g, "clouds": ["COMMUNITY", "SECURE"], "provider": "runpod_pod"}
                    for g in FALLBACK_GPU_CATALOG
                ]
            types = [g for g in types if g.get("id") not in REST_INVALID_GPU_IDS]
            if len(types) < len(data.get("gpuTypes") or []):
                logger.warning(
                    "[PodManager] Filtered %d GPU type(s) the REST deploy API cannot accept (gpuTypeIds enum): %s",
                    len(data.get("gpuTypes") or []) - len(types),
                    sorted(REST_INVALID_GPU_IDS),
                )
            catalog = []
            for g in types:
                has_comm = bool(g.get("communityCloud"))
                has_sec = bool(g.get("secureCloud"))
                clouds = (["COMMUNITY"] if has_comm else []) + (["SECURE"] if has_sec else [])
                if not clouds:
                    continue
                comm_price = (g.get("communityPrice") or 0.0) if has_comm else 0.0
                sec_price = (g.get("securePrice") or 0.0) if has_sec else 0.0
                catalog.append({
                    "id": g["id"],
                    "label": f"{g.get('displayName', g['id'])} · {g.get('memoryInGb', '?')} GB VRAM",
                    "vram_gb": g.get("memoryInGb"),
                    "cost_per_hr": sec_price or comm_price or 0.0,
                    "community_price": comm_price,
                    "secure_price": sec_price,
                    "clouds": clouds,
                    "provider": "runpod_pod",
                })
            logger.info("[PodManager] Fetched %d GPU types from RunPod (first: %s).", len(catalog), catalog[0]["label"])
            return catalog
        except Exception as exc:
            logger.warning("[PodManager] Could not fetch live GPU types (%s) — using fallback catalog with %d entries.", exc, len(FALLBACK_GPU_CATALOG))
            return [
                {**g, "clouds": ["COMMUNITY", "SECURE"], "provider": "runpod_pod"}
                for g in FALLBACK_GPU_CATALOG
            ]

    async def launch_order_report(self) -> dict[str, Any]:
        """The GPU launch-order report for the generation card's GPU button:
        the EXACT ladder the app iterated on the most recent launch plus EVERY GPU
        ranked by unified dollar-cost + speed + reliability score."""
        from backend.gpu_stats import (
            rank_key, pair_score, corrected_score, expected_session_seconds,
            expected_cost_usd,
        )
        try:
            from backend.providers.registry import get_selected
            prov = get_selected()
        except Exception:
            prov = "runpod_pod"
        default_cloud = "MODAL" if prov == "modal" else "COMMUNITY"
        try:
            gpus = await self.list_gpu_types(provider=prov)
        except Exception as exc:
            logger.warning("[PodManager] launch_order_report: could not fetch GPU types (%s).", exc)
            gpus = []

        def _price(g: dict[str, Any]) -> float:
            if prov == "modal":
                return float(g.get("cost_per_hr") or 0.0)
            return min(
                g.get("community_price") or g.get("cost_per_hr") or 0.0,
                g.get("secure_price") or g.get("cost_per_hr") or 0.0,
            )

        def _cloud_for(g: dict[str, Any]) -> str:
            if prov == "modal":
                return "MODAL"
            cp = g.get("community_price") or 0.0
            sp = g.get("secure_price") or 0.0
            if cp and (not sp or cp <= sp):
                return "COMMUNITY"
            return "SECURE" if sp else default_cloud

        priced = [g for g in gpus if _price(g) > 0]
        try:
            priced = sorted(priced, key=lambda g: rank_key(g.get("id", ""), _cloud_for(g), _price(g), media="image", queue_size=1))
        except Exception as exc:
            logger.warning("[PodManager] launch_order_report: ranking failed (%s) — using catalog order.", exc)

        ranked: list[dict[str, Any]] = []
        for g in priced:
            gid = g.get("id", "")
            cl = _cloud_for(g)
            p = _price(g)
            exp1 = expected_session_seconds(gid, cl, media="image", queue_size=1)
            exp5 = expected_session_seconds(gid, cl, media="image", queue_size=5)
            sc = pair_score(gid, cl)
            cs = corrected_score(gid, cl, p, media="image", queue_size=1)
            c1 = expected_cost_usd(gid, cl, p, media="image", queue_size=1)
            c5 = expected_cost_usd(gid, cl, p, media="image", queue_size=5)
            ranked.append({
                "label": g.get("label") or gid,
                "gpu_id": gid,
                "cloud": cl,
                "provider": prov,
                "vram_gb": g.get("vram_gb"),
                "price": round(p, 4),
                "score": round(sc, 3),
                "corrected": round(cs, 4),
                "avg_boot_s": exp1["boot_s"],
                "avg_first_image_s": exp1["first_s"],
                "avg_extra_image_s": exp1["extra_s"],
                "est_cost_1_img": round(c1, 4),
                "est_cost_5_img": round(c5, 4),
            })
        # The asking session's own ladder; without a session, the newest one (display only).
        sid = session_ctx.current()
        order = (pod_managers.get(sid)._last_launch_order if sid and self._is_app
                 else (self._shared.last_launch_order if self._is_app else self._last_launch_order))
        return {"provider": prov, "attempt_order": list(order), "ranked": ranked}

    async def get_account(self) -> dict[str, Any]:
        """Verify the API key's account link.

        READ-ONLY by design: this queries account data only. The app has NO
        code path to add funds, change billing, or touch checkout — the user
        adds balance manually on the RunPod website (see AGENTS.md).

        KNOWN LIMITATION (verified live against RunPod, 2026-08): RunPod's
        GraphQL and REST APIs do NOT expose the account credit balance to API
        keys. The dashboard therefore shows a link to RunPod's billing page
        instead of a number.
        """
        if not RUNPOD_API_KEY:
            logger.warning("[PodManager] Account check skipped: RUNPOD_API_KEY is empty (expected a key).")
            return {"balance": None, "email": None, "error": "RUNPOD_API_KEY is not set in .env"}
        query = """
        query {
          myself {
            id
            email
          }
        }
        """
        try:
            data = await self._graphql(query)
        except Exception as exc:
            logger.error("[PodManager] Account query FAILED: %s (expected a valid API key and network access).", exc)
            return {"balance": None, "email": None, "error": str(exc)}
        me = data.get("myself") or {}
        # THROTTLE (log hygiene 2026-08-26): the balance poll calls this every
        # 30 s, which flooded the log with identical "Account link verified"
        # lines and buried real signals. Log only on CHANGE (first time, or
        # when the email differs).
        email = me.get("email")
        if email != getattr(self, "_last_account_email", None):
            self._last_account_email = email
            logger.info("[PodManager] Account link verified: %s. Note: RunPod's API does not expose the credit balance — the dashboard links to the billing page instead.", email)
        return {"balance": None, "email": email, "error": None}

    async def list_all_pods(self) -> dict[str, Any]:
        """List EVERY pod on the user's RunPod account (READ-ONLY).

        USER MANDATE 2026-09-24 (Mods_to_make.md line 19): the user must be
        able to see — without opening the RunPod console — whether any pod is
        still running on the account (e.g. left by an app crash) so stray
        billing can be stopped. This lists pods via the REST API v2
        (GET https://api.runpod.io/v2/pods — the same route family the
        deploy ladder uses; verified in this repo's history) and returns a
        plain dict per pod. MONEY IS READ-ONLY: this only LISTS pods;
        termination goes through the existing DELETE route the app already
        uses, fired explicitly by the user's Terminate button.
        """
        if not RUNPOD_API_KEY:
            return {"ok": False, "pods": [], "error": "RUNPOD_API_KEY is not set in .env"}
        before = set(pod_managers.shared.background_rates)   # ids added during the listing stay counted
        complete = True   # False = some pods may be missing from this listing
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.get(f"{REST_URL}/pods", headers={"Authorization": f"Bearer {RUNPOD_API_KEY}"})
                if resp.status_code != 200:
                    logger.warning("[PodManager] Pod list returned HTTP %d (expected 200).", resp.status_code)
                    return {"ok": False, "pods": [], "error": f"RunPod returned HTTP {resp.status_code}."}
                raw = resp.json()
                # v2 wraps the list AND paginates: {"pods": [...], "pagination":
                # {"nextCursor", "hasNextPage"}} — v1's bare array never comes
                # back. Walk cursor pages (safety cap 20 pages of up to 1000).
                collected: list[dict[str, Any]] = []
                page_raw = raw
                for _page in range(20):
                    items = page_raw.get("pods") if isinstance(page_raw, dict) else page_raw
                    if isinstance(items, list):
                        collected.extend(items)
                    pag = (page_raw.get("pagination") if isinstance(page_raw, dict) else None) or {}
                    if not pag.get("hasNextPage") or not pag.get("nextCursor"):
                        break
                    resp = await client.get(
                        f"{REST_URL}/pods", params={"cursor": pag["nextCursor"]},
                        headers={"Authorization": f"Bearer {RUNPOD_API_KEY}"},
                    )
                    if resp.status_code != 200:
                        complete = False
                        break
                    page_raw = resp.json()
                else:
                    complete = False   # page cap reached
                raw = collected
        except httpx.TransportError as exc:
            # ADDRESS FALLBACK (2026-12-23): the REST address could not be reached at all (DNS /
            # connection failure). The GraphQL address is a separate RunPod address that may still work.
            logger.warning("[PodManager] Pod list: the REST address %s could not be reached (%s: %s) - trying the GraphQL address %s instead.", REST_URL, type(exc).__name__, exc, GRAPHQL_URL)
            try:
                _gq = await self._graphql("query { myself { pods { id name desiredStatus costPerHr } } }")
                raw = ((_gq.get("myself") or {}).get("pods"))
                complete = isinstance(raw, list)
                raw = raw or []
                logger.warning("[PodManager] Pod list: the GraphQL fallback worked - %d pod(s) listed.", len(raw))
            except Exception as exc2:
                logger.warning("[PodManager] Pod list: GraphQL fallback ALSO failed (%s) after the REST failure (%s).", exc2, exc)
                return {"ok": False, "pods": [], "error": f"REST: {exc}; GraphQL: {exc2}"}
        except Exception as exc:
            logger.warning("[PodManager] Pod list network error: %s", exc)
            return {"ok": False, "pods": [], "error": str(exc)}
        pods: list[dict[str, Any]] = []
        if not isinstance(raw, list):
            # A non-list means an unexpected shape — log it loudly and return
            # nothing rather than crash.
            logger.warning("[PodManager] Pod list returned an unexpected shape (%s) — expected a list.", type(raw).__name__)
            return {"ok": True, "pods": [], "error": None, "complete": False}
        for p in raw:
            if not isinstance(p, dict):
                continue
            # v2 renamed desiredStatus -> status and gpuTypeDisplayName -> gpu.id;
            # v2 cost is the `cost` number (per-hour $). Accept both defensively.
            desired = str(p.get("status") or p.get("desiredStatus") or "")
            gpu_id = (p.get("gpu") or {}).get("id") if isinstance(p.get("gpu"), dict) else None
            pods.append({
                "id": str(p.get("id", "")),
                "name": str(p.get("name") or p.get("podName") or "unnamed pod"),
                "desired_status": desired,
                "gpu": str(gpu_id or p.get("gpuTypeDisplayName") or p.get("gpuType") or "?"),
                "cost_per_hr": p.get("cost") if isinstance(p.get("cost"), (int, float)) else p.get("costPerHr"),
                "is_mine": str(p.get("id")) in _SESSION_POD_IDS,
                # Extra read-only facts, used only to adopt leftover parked pods at startup.
                "disk_gb": p.get("containerDiskInGb") if isinstance(p.get("containerDiskInGb"), (int, float)) else None,
                "template_id": p.get("templateId") or None,
                "cloud_type": ("SECURE" if p.get("secureCloud") else "COMMUNITY") if "secureCloud" in p else (p.get("cloudType") or None),
            })
        running = [p for p in pods if p["desired_status"] == "RUNNING"]
        logger.info(
            "[PodManager] Pod scan: %d pod(s) on the account, %d RUNNING (mine: %s).",
            len(pods), len(running),
            ", ".join(sorted(str(m.state.pod_id) for m in self._peers() if m.state.pod_id)) or "none",
        )
        listed = {p["id"] for p in pods}
        # Normal use: only a pod that an earlier listing showed counts as removed (a new pod can be listed late).
        if complete:
            _forget_gone_pods(before & pod_managers.shared.listed_pod_ids, listed)
        pod_managers.shared.listed_pod_ids |= listed
        return {"ok": True, "pods": pods, "error": None, "complete": complete}

    async def terminate_foreign_pod(self, pod_id: str) -> dict[str, Any]:
        """Terminate ONE pod by id — used by the homepage stray-pod scanner.

        USER MANDATE 2026-09-24 (Mods_to_make.md line 19): the user clicks
        Terminate next to a stray RUNNING pod on the dashboard so a pod the
        app no longer knows about stops billing. Reuses the existing
        _delete_one_pod (DELETE /v1/pods/{id}, HTTP 204). Refuses to run on
        the CURRENT session pod — that has its own path with state cleanup.
        """
        if str(pod_id) in _SESSION_POD_IDS:
            return {"ok": False, "error": "That is this app session's own pod — terminate it from its own control (the main Terminate button or the training panel)."}
        ok = await self._delete_one_pod(pod_id)
        if ok:
            return {"ok": True}
        return {"ok": False, "error": f"Both termination attempts failed for pod {pod_id} — check the RunPod console."}

    def request_race_cancel(self, reason: str = "terminate") -> None:
        """Stop a running GPU race at once (2026-12-20). The race itself has no give-up; only a
        deliberate terminate / cancel / shutdown ends it. The flag resets at the next launch."""
        r = str(reason or "").lower()
        if "terminate-all" in r:
            kind = "terminate-all"
        else:
            kind = "shutdown" if ("shutdown" in r or "app close" in r or "time" in r) else ("cancel" if "cancel" in r else "terminate")
        if self._creating and not self._race_cancel_reason:
            logger.warning("[PodManager] GPU race: stop requested by %s (reason text: %s) — the race will stop before its next batch.", kind, reason)
        self._race_cancel_reason = kind
        self._cancel_kind = kind
        self._cancel_seq += 1

    def _user_stopped_since(self, stop_seq: int) -> bool:
        """The user pressed Stop (or the session was deleted) after stop_seq was read."""
        return self._user_stop_seq != stop_seq or self.session_id in session_ctx.DELETED

    def _cancel_runner_ups(self) -> None:
        """Stop: cancel this session's race runner-ups. Their ids join the session's pods so the
        confirmed delete covers them too (also a task that never got to run)."""
        for pid, task in list(self._runner_up_tasks.items()):
            if task is not None and not task.done():
                self._all_pod_ids.add(pid)
                task.cancel()
                logger.warning("[PodManager] Stop (session '%s'): cancelled the background race runner-up %s.", self.session_id, pid)

    async def terminate_all_pods(self, reason: str = "app close") -> dict[str, Any]:
        """Same as pod_managers.terminate_everything."""
        return await pod_managers.terminate_everything(reason)

    async def _terminate_own(self, reason: str, terminated: list[str], failed: list[str]) -> None:
        """This manager's part of terminate-everything: its pods or provider start, and its runner-ups."""
        runner_ups = list(self._runner_up_tasks.items())
        # Race runner-ups still booting in the background: cancel (the task deletes its pod).
        for _ru_pid, _ru_task in runner_ups:
            if _ru_task is not None and not _ru_task.done():
                _ru_task.cancel()
            logger.warning("[PodManager] terminate_everything: cancelled the background race runner-up %s.", _ru_pid)

        async def _session() -> None:
            pid = self.state.pod_id
            if pid:
                self._all_pod_ids.add(pid)
            ids = list(self._all_pod_ids)
            deploying = self._provider_deploy_task is not None and not self._provider_deploy_task.done()
            if not ids and not deploying:
                return
            try:
                if ids and self.state.status == "terminating":
                    # Another terminate is already under way: send the deletes again (already gone = success).
                    res = await asyncio.gather(*[self._delete_one_pod(i) for i in ids], return_exceptions=True)
                    bad = [i for i, ok in zip(ids, res) if ok is not True]
                else:
                    self._failed_deletes = []
                    await self.terminate_pod(reason=reason)
                    bad = list(self._failed_deletes)
                terminated.extend(i for i in ids if i not in bad)
                failed.extend(bad)
            except Exception as exc:
                logger.error("[PodManager] terminate_everything: session pod %s (session '%s') failed: %s", pid, self.session_id, exc)
                failed.extend(ids or [f"session {self.session_id}"])

        async def _runner_up(ru_pid: str) -> None:
            try:
                from backend.pod_logs_archive import flush_now as _archive_flush, stop as _archive_stop
                try:
                    await asyncio.wait_for(_archive_flush(ru_pid), timeout=4.0)
                except Exception:
                    pass
                ok = await self._delete_one_pod(ru_pid)
                try:
                    await asyncio.wait_for(_archive_stop(ru_pid), timeout=4.0)
                except Exception:
                    pass
            except Exception as exc:
                logger.error("[PodManager] terminate_everything: runner-up %s failed: %s", ru_pid, exc)
                ok = False
            (terminated if ok else failed).append(ru_pid)

        await asyncio.gather(_session(), *[_runner_up(p) for p, _ in runner_ups])

    # ------------------------------------------------------------------ Bootstrap script

    async def generate_bootstrap_script(
        self,
        models: list[dict[str, str]],
        custom_nodes: list[str],
        baked_manifest: Optional[dict[str, Any]] = None,
        fast_boot: bool = False,
        park_persist: bool = False,
        priority_models: Optional[set[str]] = None,
    ) -> str:
        # FAST-BOOT: lives on /workspace/ComfyUI directly (network volume).
        # PARK-PERSIST: cold boot downloads onto fast local SSD (/ComfyUI) so
        # aria2c never thrashes networked /workspace storage, then syncs /ComfyUI
        # to /workspace/ComfyUI in the background while the first image renders.
        # On resume, /ComfyUI is symlinked to /workspace/ComfyUI immediately.
        _cdir = "/workspace/ComfyUI" if fast_boot else COMFYUI_DIR
        """Build the bash startup script that runs INSIDE the pod.

        models: list of {"type": "checkpoints"|"vae"|"loras"|"upscale_models"|..., "url": "...", "filename": "..."}
        custom_nodes: list of git URLs to clone into ComfyUI/custom_nodes.

        Downloads use aria2c with 16 connections for datacenter-speed fetches.
        Nothing is persisted outside the pod's own disk — the pod is destroyed
        at session end, wiping everything.

        NOTE: This is now async because it resolves Civitai download URLs
        (which return 307 redirects to Cloudflare R2) to their final URLs
        before embedding them in the bootstrap script. This avoids aria2c
        redirect issues with auth headers.
        """
        # Baked-image bookkeeping (2026-08-27, tiered GHCR design). When a
        # baked manifest is present, the pod is launched from a pre-baked image
        # that already has ComfyUI + the custom-node packs + the tier-2 models.
        baked_models: dict[str, dict[str, Any]] = {}
        baked_nodes: set[str] = set()
        if baked_manifest:
            for bm in baked_manifest.get("models") or []:
                if bm.get("filename"):
                    baked_models[bm["filename"]] = bm
            baked_nodes = {n for n in (baked_manifest.get("custom_nodes") or []) if n}
            logger.info(
                "[PodManager] Baked image manifest present: %d model(s) baked, %d custom node(s) baked. "
                "Skipping the ComfyUI clone + pip + custom-node install floor.",
                len(baked_models), len(baked_nodes),
            )
        logger.info("[PodManager] Generating bootstrap script for %d model(s) and %d custom node(s).", len(models), len(custom_nodes))

        # Collect clean entries first, then resolve Civitai/HuggingFace URLs in parallel.
        staged_models: list[dict[str, Any]] = []
        seen_filenames: set[str] = set()
        # SHARED CLASSIFIER (fix 2026-09-24, seen live: 10+ failed pods): the
        # inline "krea2" substring check missed the realismByStableYogi family
        # (raw Krea-2 UNETs whose filename says neither "krea2" nor a known
        # name) — the v30 file downloaded to models/checkpoints/ and every
        # workflow built on it failed instantly ("clip input is invalid: None").
        # Use the same family-aware classifier as build_workflow_from_models.
        from backend.recipe_library import _is_krea2_diffusion
        for m in models:
            mtype = m.get("type", "checkpoints")
            url = m.get("url", "")
            filename = m.get("filename") or url.rsplit("/", 1)[-1] or "model.bin"
            hf_mirror = (m.get("hf_url") or m.get("mirror_url") or "").strip()
            if hf_mirror and "huggingface.co" in hf_mirror and is_civitai_url(url):
                logger.info("[PodManager] Preferring HuggingFace mirror over Civitai for %s: %s", filename, hf_mirror[:80])
                url = hf_mirror
            # KREA-2 RECLASSIFICATION (fix 2026-09-01, seen live 2026-08-31
            # 23:11/23:28): a Krea-2 "checkpoint" is a raw UNET diffusion model.
            # It MUST download to models/diffusion_models/ (UNETLoader reads
            # that folder) — downloading it to models/checkpoints/ while the
            # workflow uses UNETLoader would make ComfyUI reject it with
            # "unet_name not in []". Mirrors build_workflow_from_models.
            if mtype == "checkpoints" and _is_krea2_diffusion(filename):
                logger.info(
                    "[PodManager] Reclassified Krea-2 checkpoint '%s' as diffusion_models for the download destination (raw UNET).",
                    filename,
                )
                mtype = "diffusion_models"
            if not url:
                logger.warning("[PodManager] Skipping model entry with empty URL: type=%s filename=%s", mtype, filename)
                continue
            # DEDUPLICATE by (type, filename) — the live log (2026-08-25) showed
            # the SAME filename downloaded twice at different sizes (1945 MB then
            # 8585 MB) because the model list had duplicate rows (e.g. the user
            # added the same model in two different browse cards). The second
            # download then overwrote the first and wasted bandwidth/time.
            key = (mtype, filename)
            if key in seen_filenames:
                logger.warning("[PodManager] Skipping DUPLICATE model %s (%s) — already queued once.", filename, mtype)
                continue
            seen_filenames.add(key)
            is_civitai = is_civitai_url(url)
            is_hf = "huggingface.co" in url
            staged_models.append({
                "type": mtype,
                "url": url,
                "filename": filename,
                "is_civitai": is_civitai,
                "is_hf": is_hf,
            })

        async def _resolve_entry(entry: dict[str, Any]) -> dict[str, Any]:
            orig_url = entry["url"]
            final_url = orig_url
            if entry["is_civitai"]:
                resolved = await resolve_final_download_url(orig_url)
                if resolved != orig_url:
                    logger.info("[PodManager] Resolved Civitai URL for %s: %s -> %s",
                                entry["filename"], orig_url[:80], resolved[:80])
                final_url = resolved
            elif entry["is_hf"]:
                resolved = await resolve_hf_download_url(orig_url)
                if resolved != orig_url:
                    logger.info("[PodManager] Resolved HuggingFace URL for %s: %s -> %s",
                                entry["filename"], orig_url[:80], resolved[:80])
                final_url = resolved
            if final_url != orig_url:
                try:
                    _rcache = getattr(self, "_resolved_url_cache", None)
                    if _rcache is None:
                        _rcache = self._resolved_url_cache = {}
                    _rcache[orig_url] = final_url
                except Exception:
                    pass
            return {
                "type": entry["type"],
                "url": final_url,
                "filename": entry["filename"],
                "is_civitai": entry["is_civitai"],
                "is_hf": entry["is_hf"],
            }

        resolved_models = list(await asyncio.gather(*(_resolve_entry(e) for e in staged_models))) if staged_models else []

        # The status reporter is embedded FIRST so every setup phase is visible
        # to the dashboard from the very first second of the pod's life.
        helper_src = _pod_status_helper_source()
        # HONEST STAGE LABEL (fix 2026-09-22, seen live): the stage used to say
        # "Downloading ComfyUI itself" even when the baked image already has
        # ComfyUI and the clone is skipped — which made the user think the
        # pre-built image was being ignored. Say what is actually happening.
        comfy_stage = (
            "ComfyUI already installed (pre-built image)"
            if baked_manifest else "Downloading ComfyUI itself"
        )
        # COMFYUI SOURCE MIRROR (user decision 2026-12-18): the user's private HF copy
        # of the ComfyUI master tarball (backend/comfy_mirror.py). "" = GitHub only.
        try:
            from backend import comfy_mirror as _cm
            _mirror_url = _cm.current_mirror_url().replace('"', "")
            _cm.refresh_in_background("pod launch")
        except Exception as _exc:
            logger.warning("[PodManager] ComfyUI source mirror unavailable (%s) — pods fetch the source from GitHub only.", _exc)
            _mirror_url = ""
        logger.info("[PodManager] ComfyUI source for this pod: %s.",
                    f"racing GitHub against the HuggingFace copy {_mirror_url}" if _mirror_url else "GitHub only (no HuggingFace copy yet)")
        lines: list[str] = [
            "#!/bin/bash",
            "set -euo pipefail",
            # FAST-BOOT VARS DEFINED FIRST (fix 2026-11-29, seen live): the pod
            # script died at the access block because FAST_BOOT was used before it
            # was defined and `set -u` aborted the whole setup — the pod never
            # downloaded anything and sat at "Waiting for ComfyUI". Define them
            # here, ONCE, before ANY use.
            'FAST_BOOT="${FAST_BOOT:-0}"',
            'PARK_PERSIST="${PARK_PERSIST:-0}"',
            'PERSIST_MODE="0"',
            'if [ "$FAST_BOOT" = "1" ] || [ "$PARK_PERSIST" = "1" ]; then PERSIST_MODE="1"; fi',
            "FAST_BOOT_MARKER=/workspace/.comfy-ready",
            # PER-GPU-FAMILY PYTHON STACK (2026-11-29): Blackwell GPUs (compute
            # capability 12.0 / sm_120) need CUDA-13 torch wheels, or ComfyUI
            # hangs at "Model Initializing ... 0%" with the warning "PYTORCH
            # CUDA VERSION BELOW 13.0". Ampere/Ada/Hopper keep the base image's
            # cu128 stack. The app passes TORCH_VARIANT per accepted GPU; each
            # family gets ONE venv on the volume (marker-gated), and ComfyUI
            # launches with that family's python.
            # VERIFIED 2026-11-29 against the live PyTorch indexes + the
            # runpod/pytorch container sources: the base image ships Python 3.12
            # + torch 2.8.0+cu128; cu128 has torch 2.8.0+cu128 cp312 wheels,
            # cu130 has torch 2.9.0+cu130 cp312 wheels (the first CUDA-13 build
            # with Blackwell sm_120 kernels; runpod's own containers README says
            # Blackwell needs CUDA 13 with torch >= 2.9). ComfyUI's
            # requirements.txt leaves torch/torchvision unpinned, so the family
            # torch installed first stays put.
            'TORCH_VARIANT="${TORCH_VARIANT:-cu128}"',
            'PIP_BIN="pip"',
            'PY_BIN="python"',
            # ONLY Blackwell builds a venv on Fast Boot; for PARK_PERSIST=1
            # (stop/resume), cu128 also creates a --system-site-packages venv on
            # /workspace so ComfyUI/node pip packages survive container stop/start
            # without re-downloading torch.
            'USE_VENV="0"',
            'VENV_SYS_PKGS="0"',
            # SPEED (2026-12-23): the log warns that cu128 torch performs terribly on newer GPUs. Non-Blackwell
            # pods switch to cu130 torch when the pod's driver supports CUDA >= 13.0 (read from the nvidia-smi
            # header). TORCH_AUTO13=1 marks this runtime switch so a failed install can fall back to cu128.
            'TORCH_AUTO13="0"',
            'TORCH_NOTE=""',
            'TORCH_INDEX="https://download.pytorch.org/whl/cu130"',
            'TORCH_PKGS="torch==2.9.0 torchvision==0.24.0"',
            'T13_T0="0"',
            # SPEED (2026-12-23): torch_install = uv (parallel downloads) first, the old single-connection pip as the
            # fallback. $1 = python, $2 = pip, $3 = log file. Sets TORCH_INSTALLER. Only torch/torchvision/torchaudio are
            # installed; every other package of the base image is reused. uv flags: `uv pip install --python <interpreter>
            # --index-url <url> <pkgs>` (documented uv pip interface).
            'TORCH_INSTALLER="pip"',
            'torch_install() {',
            '  U_T0=$(date +%s)',
            '  if command -v uv >/dev/null 2>&1; then',
            '    echo "[bootstrap] TORCH: uv already installed ($(command -v uv))"',
            '    mkdir -p /tmp/uv_cache',
            '    if timeout 900 env UV_CACHE_DIR=/tmp/uv_cache uv pip install --no-compile --python "$1" --index-url "$TORCH_INDEX" $TORCH_PKGS > "$3" 2>&1; then TORCH_INSTALLER="uv"; return 0; fi',
            '    echo "[bootstrap] WARNING: uv torch install FAILED - falling back to pip. Last lines:"; tail -n 8 "$3"',
            '  elif timeout 900 "$1" -m pip install -q uv > /tmp/pip_uv.log 2>&1; then',
            '    echo "[bootstrap] TORCH: uv installer ready in $(( $(date +%s) - U_T0 )) s"',
            '    mkdir -p /tmp/uv_cache',
            '    if timeout 900 env UV_CACHE_DIR=/tmp/uv_cache "$1" -m uv pip install --no-compile --python "$1" --index-url "$TORCH_INDEX" $TORCH_PKGS > "$3" 2>&1; then TORCH_INSTALLER="uv"; return 0; fi',
            '    echo "[bootstrap] WARNING: uv torch install FAILED - falling back to pip. Last lines:"; tail -n 8 "$3"',
            '  else echo "[bootstrap] WARNING: uv could not be installed - using pip for torch. Last lines:"; tail -n 5 /tmp/pip_uv.log; fi',
            '  TORCH_INSTALLER="pip fallback"',
            '  timeout 900 "$2" install $TORCH_PKGS --index-url "$TORCH_INDEX" > "$3" 2>&1',
            '}',
            'if [ "$TORCH_VARIANT" != "cu13" ]; then',
            '  DRV_CUDA="$(nvidia-smi 2>/dev/null | grep -o "CUDA Version: [0-9][0-9]*\\.[0-9]*" | head -n 1 | sed "s/CUDA Version: //" || true)"',
            '  DRV_MAJ="${DRV_CUDA%%.*}"',
            '  GPU_CC="$(nvidia-smi --query-gpu=compute_cap --format=csv,noheader 2>/dev/null | head -n 1 | tr -d "[:space:]" || true)"',
            '  GPU_CC_MAJ="${GPU_CC%%.*}"',
            '  if [ -n "$DRV_MAJ" ] && [ "$DRV_MAJ" -ge 13 ] 2>/dev/null && [ -n "$GPU_CC_MAJ" ] && [ "$GPU_CC_MAJ" -ge 9 ] 2>/dev/null; then TORCH_VARIANT="cu13"; TORCH_AUTO13="1"; TORCH_PKGS="torch==2.9.0 torchvision==0.24.0 torchaudio==2.9.0"; TORCH_NOTE="driver CUDA $DRV_CUDA >= 13.0 and GPU compute cap $GPU_CC >= 9.0, switching to cu130 torch (expected torch 2.9.0+cu130)";',
            '  elif [ -n "$DRV_MAJ" ] && [ "$DRV_MAJ" -ge 13 ] 2>/dev/null; then TORCH_NOTE="GPU compute cap ${GPU_CC:-unknown} < 9.0, staying on base cu128 torch";',
            '  else TORCH_NOTE="driver CUDA ${DRV_CUDA:-unknown} < 13.0 (or unreadable), staying on cu128"; fi',
            'fi',
            'BASE_HAS_CU13="0"',
            'if [ "$TORCH_VARIANT" = "cu13" ] && python -c "import torch; v=torch.__version__; raise SystemExit(0 if v.startswith(\'2.9.\') and \'+cu13\' in v else 1)" 2>/dev/null; then BASE_HAS_CU13="1"; TORCH_NOTE="base image already has $(python -c \'import torch;print(torch.__version__)\' 2>&1 | tail -n 1) - skipping cu130 reinstall"; fi',
            'if [ "$PERSIST_MODE" = "1" ]; then',
            '  case "$TORCH_VARIANT" in',
            # 2026-12-23: the driver-chosen cu13 (TORCH_AUTO13=1, Ada/Ampere/Hopper) must NOT build a fresh full venv (it
            # re-downloaded torch + every ComfyUI requirement and ComfyUI was not ready in time). It installs cu130 torch
            # over the base python instead: into the --system-site-packages venv when parking, else the system python.
            # torchaudio is upgraded together with torch (the base image's torchaudio 2.8 will not import against torch 2.9;
            # torchaudio 2.9.0+cu130 exists on the cu130 index and ComfyUI imports torchaudio).
            '    cu13) TORCH_INDEX="https://download.pytorch.org/whl/cu130"; TORCH_PKGS="torch==2.9.0 torchvision==0.24.0"; if [ "$BASE_HAS_CU13" = "1" ]; then USE_VENV="0"; else USE_VENV="1"; if [ "$TORCH_AUTO13" = "1" ]; then TORCH_PKGS="torch==2.9.0 torchvision==0.24.0 torchaudio==2.9.0"; if [ "$PARK_PERSIST" = "1" ]; then VENV_SYS_PKGS="1"; else USE_VENV="0"; fi; fi; fi ;;',
            '    *)    TORCH_VARIANT=cu128; TORCH_INDEX="https://download.pytorch.org/whl/cu128"; TORCH_PKGS="torch==2.8.0 torchvision==0.23.0"; USE_VENV="0" ;;',
            '  esac',
            '  if [ "$PARK_PERSIST" = "1" ] && [ "$VENV_SYS_PKGS" = "1" ]; then',
            '    VENV_DIR="/tmp/comfy_venv"',
            '    VENV_TAR="/workspace/comfy_venv_${TORCH_VARIANT}.tar"',
            '  else',
            '    VENV_DIR="/workspace/venvs/${TORCH_VARIANT}"',
            '    VENV_TAR=""',
            '  fi',
            '  VENV_MARKER="/workspace/ComfyUI/venv-${TORCH_VARIANT}.installed"',
            '  VENV_PIP="${VENV_DIR}/bin/pip"',
            '  VENV_PY="${VENV_DIR}/bin/python"',
            'fi',
            # FULL LOG CAPTURE (user mandate 2026-08-26): EVERY process's
            # output — apt, pip, git, the download watcher, ComfyUI itself —
            # is teed to /tmp/bootstrap.log and served by the status reporter
            # on /bootstraplog. No more blind failures.
            "exec > >(tee /tmp/bootstrap.log) 2>&1",
            'echo "[bootstrap] Starting ComfyUI pod setup at $(date -u)"',
            'echo "[bootstrap] TORCH: variant $TORCH_VARIANT - ${TORCH_NOTE:-Blackwell GPU, cu130 torch required}"',
            "",
            "# ---- LIVE SETUP-PROGRESS REPORTER (dashboard polls port 8189) ----",
        ]
        if helper_src:
            # TEMPLATE-SIZE SHRINK (2026-09-30, seen live): RunPod's template
            # save endpoint started rejecting LARGER launch payloads with HTTP
            # 500 "Error saving template" — every launch with 11+ queued
            # models (script ~62 KB+) failed on 2026-09-30 while 9-10 models
            # still worked the evening before. The embedded status reporter
            # source (34 KB of Python) was the bulk of the script. It is now
            # gzip-compressed + base64-encoded (34,310 -> 12,404 bytes) and
            # decoded ON THE POD by the same python3 that runs it — identical
            # behavior, one-third the payload. A 20-model script now lands
            # ~55 KB, safely under the old working 60 KB zone.
            import base64 as _b64
            import gzip as _gzip
            _helper_b64 = _b64.b64encode(_gzip.compress(helper_src.encode("utf-8"), 9)).decode("ascii")
            # Chunk the base64 across lines (a single 12 KB line is fragile
            # in shell heredocs); each chunk is a bash line continuation.
            _chunk = 480
            _b64_lines = [_helper_b64[i:i + _chunk] for i in range(0, len(_helper_b64), _chunk)]
            lines += [
                "cat > /tmp/pod_status.py.b64 <<'PODSTATUSB64EOF'",
                *_b64_lines,
                "PODSTATUSB64EOF",
                'python3 -c "import base64,gzip; open(\'/tmp/pod_status.py\',\'wb\').write(gzip.decompress(base64.b64decode(open(\'/tmp/pod_status.py.b64\').read())))"',
                # REPORTER DETACH (2026-08-26, seen live): the reporter came up
                # then DIED when the bootstrap's `set -euo pipefail` + the
                # `exec > >(tee ...)` redirect tore down the process group —
                # /alllogs returned 404 for the whole session and the app was
                # blind to a 9-minute hang. setsid puts the reporter in its own
                # session so it survives the bootstrap exiting or failing.
                "setsid nohup python3 /tmp/pod_status.py server >/dev/null 2>&1 &",
                "(while true; do python3 /tmp/pod_status.py heartbeat >/dev/null 2>&1; sleep 5; done) &",
            ]
        else:
            logger.warning("[PodManager] Boot-progress reporter NOT embedded (helper source unavailable) — setup will run blind as before.")
        lines += [
            'python3 /tmp/pod_status.py stage "Preparing pod (installing download tools)" 2>/dev/null || true',
            # DISK GROUND TRUTH (fix 2026-09-22, seen live): a full container disk
            # freezes the whole pod (every write fails) and the reporter dies with
            # it, so the failure was invisible. Log the free space at each stage
            # so disk exhaustion is provable from bootstrap.log alone.
            'echo "[bootstrap] Disk space at start:"; df -h / /tmp 2>/dev/null || true',
            # BOOT-PHASE TIMING (fix 2026-09-22): one epoch anchor so every
            # later phase logs "at N s" — the next slowdown is then
            # diagnosable from bootstrap.log alone (which phase ate the time).
            "BOOT_T0=$(date +%s)",
            "",
            # COMFYUI SOURCE PREFETCH RACE (user decision 2026-12-18, "cheap GPUs fail to
            # start"): on COMMUNITY machines the GitHub tarball took 100-144 s and only
            # started AFTER the apt step (up to 70 s), pushing boots past 180 s. Start the
            # fetch at second 0 (or right after apt when curl is missing) and race GitHub
            # against the user's private HuggingFace copy; the first valid download wins.
            # The per-source 120 s cap is the SAME as the existing tarball attempt; the
            # existing tarball attempts + git clone stay as the fallback. No stall
            # threshold or boot budget is touched.
            'SRC_PREFETCH_PID=""',
            f'COMFY_MIRROR_URL="{_mirror_url}"',
            "start_comfy_prefetch() {",
            f'  if [ -f {_cdir}/main.py ] || {{ [ "$PERSIST_MODE" = "1" ] && [ -f "$FAST_BOOT_MARKER" ]; }}; then return 0; fi',
            "  rm -rf /tmp/comfy_src.lock /tmp/comfy_src.winner /tmp/src_gh.tgz /tmp/src_hf.tgz /tmp/comfy_prefetch.tgz",
            '  if [ -n "$COMFY_MIRROR_URL" ] && [ -n "${HF_TOKEN:-}" ]; then _SRC_LIST="GitHub + the HuggingFace copy"; else _SRC_LIST="GitHub only (no HuggingFace copy)"; fi',
            '  echo "[bootstrap] ComfyUI source PREFETCH started at $(( $(date +%s) - BOOT_T0 )) s from: $_SRC_LIST"',
            '  python3 /tmp/pod_status.py detail "Fetching ComfyUI source from $_SRC_LIST" 2>/dev/null || true',
            '  python3 /tmp/pod_status.py mark "ComfyUI source started" 2>/dev/null || true',
            "  (",
            '    ( timeout 120 curl -fsSL --retry 2 --retry-all-errors --connect-timeout 15 -o /tmp/src_gh.tgz "https://codeload.github.com/comfyanonymous/ComfyUI/tar.gz/refs/heads/master" 2>/tmp/src_gh.err && gzip -t /tmp/src_gh.tgz && mkdir /tmp/comfy_src.lock 2>/dev/null && mv /tmp/src_gh.tgz /tmp/comfy_prefetch.tgz && echo GitHub > /tmp/comfy_src.winner ) &',
            "    _G=$!; _H=\"\"",
            '    if [ -n "$COMFY_MIRROR_URL" ] && [ -n "${HF_TOKEN:-}" ]; then',
            '      ( timeout 120 curl -fsSL --retry 2 --retry-all-errors --connect-timeout 15 --header "Authorization: Bearer ${HF_TOKEN:-}" -o /tmp/src_hf.tgz "$COMFY_MIRROR_URL" 2>/tmp/src_hf.err && gzip -t /tmp/src_hf.tgz && mkdir /tmp/comfy_src.lock 2>/dev/null && mv /tmp/src_hf.tgz /tmp/comfy_prefetch.tgz && echo HuggingFace > /tmp/comfy_src.winner ) &',
            "      _H=$!",
            "    fi",
            '    while [ ! -f /tmp/comfy_src.winner ]; do',
            '      if ! kill -0 "$_G" 2>/dev/null && { [ -z "$_H" ] || ! kill -0 "$_H" 2>/dev/null; }; then break; fi',
            "      sleep 1",
            "    done",
            "    sleep 1",
            '    if [ -f /tmp/comfy_src.winner ]; then',
            '      echo "[bootstrap] ComfyUI source PREFETCH won by $(cat /tmp/comfy_src.winner) at $(( $(date +%s) - BOOT_T0 )) s"',
            '      python3 /tmp/pod_status.py detail "ComfyUI source downloaded from $(cat /tmp/comfy_src.winner)" 2>/dev/null || true',
            "    else",
            '      echo "[bootstrap] WARNING: ComfyUI source PREFETCH failed on every source at $(( $(date +%s) - BOOT_T0 )) s — GitHub: $(tail -c 200 /tmp/src_gh.err 2>/dev/null) | HuggingFace: $(tail -c 200 /tmp/src_hf.err 2>/dev/null). The normal tarball attempts follow."',
            "    fi",
            '    kill $_G $_H 2>/dev/null || true; pkill -f "/tmp/src_(gh|hf).tgz" 2>/dev/null || true',
            "  ) &",
            "  SRC_PREFETCH_PID=$!",
            "}",
            'if command -v curl >/dev/null 2>&1; then start_comfy_prefetch; else echo "[bootstrap] curl not in the image yet — the ComfyUI source prefetch starts right after the download tools install."; fi',
            "",
            "# ---- GPU HEALTH SAMPLER (user request 2026-08-26) ----",
            "# Logs utilization, temperature, and VRAM every 5 s to /tmp/gpu.log",
            "# (served by the status reporter on /gpulog). This is the ONLY place",
            "# GPU health is visible — a hot/throttled GPU or an OOM is otherwise",
            "# invisible. nvidia-smi ships with the runpod/pytorch image.",
            "if command -v nvidia-smi >/dev/null 2>&1; then",
            "  (while true; do",
            "    echo \"[gpu] $(date -u +%H:%M:%S) $(nvidia-smi --query-gpu=utilization.gpu,temperature.gpu,memory.used,memory.total --format=csv,noheader,nounits 2>/dev/null | head -n1)\" >> /tmp/gpu.log;",
            "    sleep 5;",
            "  done) &",
            "else",
            "  echo '[gpu] nvidia-smi not found - GPU logging disabled' > /tmp/gpu.log;",
            "fi",
            "",
            "# aria2c for multi-connection downloads.",
            # curl is used for the ComfyUI source tarball (fix 2026-09-22).
            # Overlap hf_transfer install with apt-get so it never blocks model downloads.
            '( python3 -c "import hf_transfer" 2>/dev/null || python3 -m pip install -q hf_transfer >/dev/null 2>&1 || true ) &',
            # FAST-BOOT: a READY volume needs NO tools (no downloads, no clones),
            # so the apt phase is skipped entirely on skip-setup pods.
            'if [ "$PERSIST_MODE" = "1" ] && [ -f "$FAST_BOOT_MARKER" ]; then',
            '  echo "[bootstrap] PERSIST MODE: /workspace ready — skipping blocking apt"',
            '  if [ "$PARK_PERSIST" = "1" ] && ! command -v aria2c >/dev/null 2>&1; then',
            '    (apt-get -o Acquire::Languages=none -o Acquire::GzipIndexes=true update -qq && apt-get install -y -qq --no-install-recommends aria2 git curl ca-certificates >/dev/null 2>&1 && update-ca-certificates >/dev/null 2>&1 || true) &',
            '  fi',
            'elif command -v aria2c >/dev/null 2>&1 && command -v git >/dev/null 2>&1 && command -v curl >/dev/null 2>&1; then',
            '  echo "[bootstrap] Download tools already installed — skipping apt (0s)"',
            "else",
            "  apt-get -o Acquire::Languages=none -o Acquire::GzipIndexes=true update -qq && apt-get install -y -qq --no-install-recommends aria2 git curl ca-certificates >/dev/null 2>&1 && update-ca-certificates >/dev/null 2>&1 || true",
            "fi",
            # TIMING DIAGNOSTIC (2026-09-23): the apt install runs BEFORE the
            # tarball, but no TIMING line covered it — a slow apt phase was
            # invisible and got billed to the "tarball" time. Log it separately
            # so the boot-time split is exact.
            'echo "[bootstrap] TIMING: download tools (apt) ready at $(( $(date +%s) - BOOT_T0 )) s"',
            'python3 /tmp/pod_status.py mark "Download tools ready" 2>/dev/null || true',
            'if [ -z "$SRC_PREFETCH_PID" ] && command -v curl >/dev/null 2>&1; then start_comfy_prefetch; fi',
            # FAST-BOOT VOLUME (2026-11-29): /workspace is the network volume when
            # FAST_BOOT=1 (absent otherwise). A ready marker means this pod mounts
            # the filled volume and goes STRAIGHT to ComfyUI; the block CONFIRMS
            # the volume is present, readable, and usable — in the pod log and the
            # dashboard's boot stages.
            'if [ "$PERSIST_MODE" = "1" ]; then',
            '  echo "[bootstrap] PERSIST ACCESS: /workspace mount —"; df -h /workspace 2>/dev/null | tail -n1 || true',
            '  echo "[bootstrap] PERSIST ACCESS: marker=$([ -f "$FAST_BOOT_MARKER" ] && echo YES || echo NO) main.py=$([ -f /workspace/ComfyUI/main.py ] && echo YES || echo NO) checkpoints=$(ls /workspace/ComfyUI/models/checkpoints 2>/dev/null | wc -l) loras=$(ls /workspace/ComfyUI/models/loras 2>/dev/null | wc -l)"',
            '  if [ -f "$FAST_BOOT_MARKER" ]; then',
            '    if [ "$PARK_PERSIST" = "1" ] && [ -d /workspace/ComfyUI ]; then',
            '      rm -rf /ComfyUI && ln -s /workspace/ComfyUI /ComfyUI',
            '      echo "[bootstrap] PERSIST MODE: linked /ComfyUI -> /workspace/ComfyUI"',
            '    fi',
            '    python3 /tmp/pod_status.py stage "Boot cache ready — skipping setup and downloads" 2>/dev/null || true',
            '    echo "[bootstrap] PERSIST MODE: /workspace cache ready — skipping downloads, pip, and node installs; launching ComfyUI directly."',
            "  fi",
            "fi",
            "# __MODEL_DOWNLOADS_PLACEHOLDER__",
            # ---- Get ComfyUI ITSELF ----
            # Verified 2026-08: the runpod/pytorch base image does NOT ship
            # ComfyUI. Without this clone, `cd /ComfyUI` fails and the pod
            # runs forever with no web service (endless 404 health checks).
            # ComfyUI ITSELF (RESTORED 2026-08-26 to the last known-good state,
            # commit 542e197, which the user confirmed was working at 4pm 8/25).
            # The pinned pins (5f0c4e18cb7e then 236b9e211d4) caused slow/regressed
            # boots, so we go back to the plain `git clone --depth 1` (latest
            # ComfyUI, no pin) that worked. Verified 2026-08: the runpod/pytorch
            # base image does NOT ship ComfyUI — without this clone, `cd /ComfyUI`
            # fails and the pod runs forever with no web service.
            #
            # BAKED-IMAGE SKIP (2026-08-27, tiered GHCR design): when the pod is
            # launched from a pre-baked image, ComfyUI + its pip deps are ALREADY
            # installed (the image baked them). The clone + pip floor (~1.5-3 min)
            # is skipped entirely. The `if [ ! -f /ComfyUI/main.py ]` guard also
            # covers a baked image that already has the directory.
            #
            # STAGE vs DETAIL (reorder 2026-11-26): the ComfyUI fetch now runs
            # WHILE the model downloads continue, so it must NOT overwrite the
            # "Downloading models" stage (the download is the dominant activity).
            # Report the ComfyUI phase as a DETAIL line instead.
            f'python3 /tmp/pod_status.py detail "{comfy_stage}" 2>/dev/null || true',
            # HARD TIMEOUTS (fix 2026-08-26, seen live): the clone/pip step
            # HUNG for 9 minutes with no visibility and the pod was killed
            # having produced nothing. `timeout` caps each step so a stuck
            # install fails fast and loudly (the reporter's /alllogs then shows
            # the exact error) instead of silently burning the whole budget.
            # SUB-STAGE DETAIL (fix 2026-08-27): report which sub-step is
            # running so a slow clone/pip reads clearly instead of "stuck".
            #
            # TARBALL-FIRST COMFYUI ACQUISITION (fix 2026-09-22, seen live):
            # the plain `git clone` began STALLING intermittently on RunPod
            # nodes (first seen 2026-09-21 21:41; 4 of the next 7 launches
            # never booted — the pod-side bootstrap.log ended at
            # "Cloning into '/ComfyUI'..." and the 300 s timeout then killed
            # the pod). GitHub serves the SAME source as a single ~12 MiB
            # HTTP tarball from its codeload CDN (VERIFIED live 2026-09-22:
            # HTTP 200, 11.93 MiB, top-level dir "ComfyUI-master", contains
            # main.py) — one request, no git protocol round-trips, far more
            # reliable on a datacenter network. Order: tarball (2 tries,
            # 120 s each) -> the ORIGINAL `git clone` (unchanged 300 s
            # timeout) as the last-resort fallback. NO stall threshold, boot
            # budget, or auto-terminate window is touched (AGENTS.md 5a).
            'python3 /tmp/pod_status.py detail "Fetching ComfyUI source (tarball)" 2>/dev/null || true',
            # LIVE ELAPSED-TIME HEARTBEAT (fix 2026-09-22, seen live): a static
            # detail line for minutes reads as "stuck" in the dashboard — the
            # user killed healthy pods because of it. This background loop
            # refreshes the detail line every 10 s with the current phase and
            # its elapsed seconds. The phase is written as "<epoch>|<label>".
            "COMFY_PHASE_FILE=/tmp/comfy_phase.txt",
            'echo "$(date +%s)|Fetching ComfyUI source" > "$COMFY_PHASE_FILE"',
            "( while true; do sleep 10; "
            'IFS="|" read -r _P_T0 _P_LABEL < "$COMFY_PHASE_FILE" 2>/dev/null || true; '
            'if [ -n "${_P_T0:-}" ] && [ -n "${_P_LABEL:-}" ]; then '
            '_P_EL=$(( $(date +%s) - _P_T0 )); '
            'python3 /tmp/pod_status.py detail "$_P_LABEL - ${_P_EL} s elapsed" 2>/dev/null || true; '
            "fi; done ) &",
            "COMFY_HB_PID=$!",
            'if [ -n "$SRC_PREFETCH_PID" ]; then wait "$SRC_PREFETCH_PID" 2>/dev/null || true; fi',
            f"if [ ! -f {_cdir}/main.py ] && [ -f /tmp/comfy_src.winner ] && [ -f /tmp/comfy_prefetch.tgz ]; then "
            f"mkdir -p {_cdir} && tar -xzf /tmp/comfy_prefetch.tgz -C {_cdir} --strip-components=1 "
            '&& echo "[bootstrap] ComfyUI source extracted from the $(cat /tmp/comfy_src.winner) download." '
            '|| echo "[bootstrap] WARNING: extracting the prefetched ComfyUI source failed — the normal tarball attempts follow."; '
            "rm -f /tmp/comfy_prefetch.tgz; fi",
            f"if [ ! -f {_cdir}/main.py ]; then "
            'COMFY_TARBALL="https://codeload.github.com/comfyanonymous/ComfyUI/tar.gz/refs/heads/master"; '
            "for attempt in 1 2; do "
            'echo "[bootstrap] ComfyUI tarball attempt $attempt/2 ..."; '
            'CURL_LOG=/tmp/comfyui_curl_$attempt.log; '
            # --retry-all-errors (curl >= 7.71, Ubuntu 24.04 ships 8.x): plain
            # --retry SKIPS transient TLS/timeout failures, which is exactly
            # what a stalled codeload connection produces. --connect-timeout 15
            # fails a dead connection fast into the retry instead of hanging.
            # The 120 s per-attempt timeout is UNCHANGED (no stall threshold is
            # touched — AGENTS.md 5a).
            'if timeout 120 curl -fsSL --retry 2 --retry-all-errors --connect-timeout 15 '
            '-o /tmp/comfyui.tar.gz "$COMFY_TARBALL" 2>"$CURL_LOG" '
            f"&& mkdir -p {_cdir} "
            f"&& tar -xzf /tmp/comfyui.tar.gz -C {_cdir} --strip-components=1; then "
            'rm -f /tmp/comfyui.tar.gz "$CURL_LOG"; echo "[bootstrap] ComfyUI source extracted from the tarball (attempt $attempt)."; '
            # TARBALL DIAGNOSTICS (user request 2026-09-24, Mods_to_make.md):
            # surface the tarball outcome (success/failure + which path won) as a
            # status detail so it lands in dashboard.log — the pod bootstrap log
            # start was previously lost to rotation and the failure was invisible.
            # Diagnostics ONLY — no timeout, retry count, or stall threshold is
            # touched (AGENTS.md 5a).
            'python3 /tmp/pod_status.py detail "ComfyUI source fetched via tarball (attempt $attempt)" 2>/dev/null || true; break; fi; '
            'CURL_RC=$?; echo "[bootstrap] WARNING: ComfyUI tarball attempt $attempt failed (chain exit $CURL_RC)."; '
            'echo "[bootstrap] curl error tail (why it failed):"; tail -n 5 "$CURL_LOG" 2>/dev/null || true; '
            'python3 /tmp/pod_status.py detail "ComfyUI tarball attempt $attempt FAILED (exit $CURL_RC)" 2>/dev/null || true; '
            "rm -f /tmp/comfyui.tar.gz; "
            "done; fi",
            f"if [ ! -f {_cdir}/main.py ]; then "
            'echo "[bootstrap] Falling back to git clone of ComfyUI (up to 5 min)..."; '
            'python3 /tmp/pod_status.py detail "ComfyUI tarball failed — using the git clone fallback" 2>/dev/null || true; '
            'echo "$(date +%s)|Cloning ComfyUI (git clone fallback)" > "$COMFY_PHASE_FILE"; '
            # SAFE FALLBACK (reorder 2026-11-26): model downloads may already be
            # writing into /ComfyUI/models/, so NEVER rm -rf the ComfyUI dir here.
            # Clone into /tmp and copy the CODE over the top (cp -a merges and
            # never deletes the downloaded models).
            "rm -rf /tmp/comfy_src; "
            f"timeout 300 git clone --depth 1 https://github.com/comfyanonymous/ComfyUI /tmp/comfy_src "
            f"&& cp -a /tmp/comfy_src/. {_cdir}/ "
            f"|| {{ echo '[bootstrap] FATAL: could not obtain ComfyUI (tarball + git clone both failed)'; exit 1; }}; fi",
            'echo "[bootstrap] TIMING: ComfyUI source ready at $(( $(date +%s) - BOOT_T0 )) s"',
            'python3 /tmp/pod_status.py mark "ComfyUI source ready" 2>/dev/null || true',
            # OVERLAP THE PIP INSTALL WITH THE MODEL DOWNLOADS (fix 2026-09-22,
            # seen live): the pip install (37-184 s across today's nodes) used to
            # run BEFORE the ~19.5 GB of model downloads, so the two costs ADDED
            # UP and pushed a healthy boot past the 5-minute budget (measured:
            # 37 s setup + >214 s downloads on a good node = over the cap). The
            # pip install is mostly CPU/disk (the base image already ships
            # torch), so run it in the BACKGROUND and let the downloads proceed;
            # BOTH are awaited before ComfyUI launches. Expected saving: the
            # whole pip time on most nodes.
            'if [ "$PERSIST_MODE" = "1" ] && [ "$USE_VENV" = "1" ] && [ -n "$VENV_TAR" ] && [ -f "$VENV_TAR" ]; then '
            'echo "$(date +%s)|Restoring saved environment" > "$COMFY_PHASE_FILE"; '
            'python3 /tmp/pod_status.py detail "Restoring saved Python environment" 2>/dev/null || true; '
            'else '
            'echo "$(date +%s)|Installing ComfyUI Python dependencies" > "$COMFY_PHASE_FILE"; '
            'python3 /tmp/pod_status.py detail "Installing ComfyUI Python dependencies (pip, overlapped with the downloads)" 2>/dev/null || true; '
            'fi',
            # PER-GPU-FAMILY VENV (2026-11-29): ONLY for cu13 (Blackwell) — the base image
            # has no CUDA-13 torch, so that family installs torch 2.9.0+cu130 +
            # ComfyUI deps into a venv ON THE VOLUME, once per volume, in the
            # BACKGROUND so it overlaps the model downloads. cu128 (Ampere/Ada/
            # Hopper) keeps the ORIGINAL system-pip path: the base image already
            # ships torch 2.8.0+cu128, so no download and no extra minutes.
            f"PIP_PID=\"\"; if [ \"$PERSIST_MODE\" = \"1\" ] && [ \"$USE_VENV\" = \"1\" ]; then "
            f"  if [ -n \"$VENV_TAR\" ] && [ -f \"$VENV_TAR\" ]; then "
            f"    echo \"[bootstrap] PERSIST: restoring $TORCH_VARIANT Python environment from $VENV_TAR...\"; "
            f"    if tar -xf \"$VENV_TAR\" -C /tmp; then PIP_BIN=\"$VENV_PIP\"; echo \"[bootstrap] PERSIST: Python environment restored in $(( $(date +%s) - BOOT_T0 )) s\"; "
            # REPAIR CHECK (2026-12-24): a restored tar was once missing packages (tqdm) and ComfyUI crashed at start.
            # Re-run the requirements install in the background (a no-op when complete); awaited via PIP_PID, never fatal.
            f"      ( R_T0=$(date +%s); if timeout 600 \"$VENV_PIP\" install --no-compile -r {_cdir}/requirements.txt > /tmp/pip_restore_repair.log 2>&1; then "
            f"          R_NAMES=$(grep -h '^Successfully installed' /tmp/pip_restore_repair.log | sed 's/^Successfully installed //'); "
            f"          echo \"[bootstrap] PERSIST: checked the restored Python environment against ComfyUI's requirements in $(( $(date +%s) - R_T0 )) s\"; "
            f"          touch /tmp/venv_reqs_ok; "
            f"          if [ -n \"$R_NAMES\" ]; then echo \"[bootstrap] PERSIST: the restored Python environment was MISSING packages (installed: $R_NAMES) - re-saving the environment\"; "
            f"            tar -cf \"${{VENV_TAR}}.tmp\" -C /tmp comfy_venv 2>/dev/null && mv \"${{VENV_TAR}}.tmp\" \"$VENV_TAR\" && echo \"[bootstrap] PERSIST: re-saved the repaired Python environment to $VENV_TAR\"; fi; "
            f"        else echo \"[bootstrap] WARNING: the check of the restored Python environment FAILED - last 15 lines of /tmp/pip_restore_repair.log:\"; tail -n 15 /tmp/pip_restore_repair.log; false; fi ) & "
            f"      PIP_PID=$!; fi; "
            f"  elif [ ! -f \"$VENV_MARKER\" ] || [ ! -x \"$VENV_PY\" ]; then "
            f"    echo \"[bootstrap] TORCH: building the $TORCH_VARIANT Python environment ($VENV_DIR)...\"; "
            f"    if [ \"$VENV_SYS_PKGS\" = \"1\" ]; then "
            f"      python -m venv --system-site-packages \"$VENV_DIR\" 2>/dev/null || echo \"[bootstrap] WARNING: venv creation FAILED - the system python will be used\"; "
            f"      if [ -x \"$VENV_PIP\" ]; then PIP_BIN=\"$VENV_PIP\"; "
            f"        ( {{ if [ \"$BASE_HAS_CU13\" = \"1\" ]; then "
            f"            echo \"[bootstrap] TORCH: $TORCH_NOTE\"; "
            f"          elif [ \"$TORCH_AUTO13\" = \"1\" ]; then "
            f"            T13_T0=$(date +%s); echo \"[bootstrap] TORCH: cu130 over the base python - started\"; "
            f"            if torch_install \"$VENV_PY\" \"$VENV_PIP\" /tmp/pip_torch13.log; then "
            f"              echo \"[bootstrap] TORCH: cu130 over the base python - finished in $(( $(date +%s) - T13_T0 )) s via $TORCH_INSTALLER, torch=$(\"$VENV_PY\" -c 'import torch;print(torch.__version__)' 2>&1 | tail -n 1)\"; "
            f"            else echo \"[bootstrap] WARNING: cu130 torch install FAILED (expected torch 2.9.0+cu130) - FALLING BACK to the image's cu128 torch. Last lines:\"; tail -n 15 /tmp/pip_torch13.log; "
            f"              timeout 900 \"$VENV_PIP\" install torch==2.8.0 torchvision==0.23.0 torchaudio==2.8.0 --index-url https://download.pytorch.org/whl/cu128 > /tmp/pip_torch128.log 2>&1 || tail -n 10 /tmp/pip_torch128.log; fi; fi; "
            f"          if (command -v uv >/dev/null 2>&1 && timeout 600 env UV_CACHE_DIR=/tmp/uv_cache uv pip install --no-compile --python \"$VENV_PY\" -r {_cdir}/requirements.txt) || (python3 -m pip install -q uv >/dev/null 2>&1 && timeout 600 env UV_CACHE_DIR=/tmp/uv_cache python3 -m uv pip install --no-compile --python \"$VENV_PY\" -r {_cdir}/requirements.txt); then echo \"[bootstrap] ComfyUI Python dependencies installed via uv\"; else timeout 600 \"$VENV_PIP\" install --no-compile -q -r {_cdir}/requirements.txt; fi; }} "
            f"        && {{ mkdir -p \"$(dirname \"$VENV_MARKER\")\" 2>/dev/null; touch \"$VENV_MARKER\" 2>/dev/null || true; }} && touch /tmp/venv_reqs_ok ) & "
            f"        PIP_PID=$!; fi; "
            f"    else "
            f"      python3 -m venv \"$VENV_DIR\" 2>/dev/null || echo \"[bootstrap] WARNING: venv creation FAILED - the system python will be used\"; "
            f"      if [ -x \"$VENV_PIP\" ]; then PIP_BIN=\"$VENV_PIP\"; "
            f"        ( {{ torch_install \"$VENV_PY\" \"$VENV_PIP\" /tmp/pip_torch13.log "
            f"        || {{ if [ \"$TORCH_AUTO13\" = \"1\" ]; then echo \"[bootstrap] WARNING: cu130 torch install FAILED (expected torch 2.9.0+cu130) - FALLING BACK to cu128 torch 2.8.0\"; timeout 900 \"$VENV_PIP\" install torch==2.8.0 torchvision==0.23.0 --index-url https://download.pytorch.org/whl/cu128; else false; fi; }}; }} "
            f"        && {{ timeout 600 \"$VENV_PIP\" install -r {_cdir}/requirements.txt > /tmp/pip_requirements.log 2>&1 "
            f"        || {{ echo \"[bootstrap] WARNING: ComfyUI pip install FAILED - last 30 lines of /tmp/pip_requirements.log:\"; tail -n 30 /tmp/pip_requirements.log; false; }}; }} "
            f"        && {{ mkdir -p \"$(dirname \"$VENV_MARKER\")\" 2>/dev/null; touch \"$VENV_MARKER\" 2>/dev/null || true; }} ) & "
            f"        PIP_PID=$!; fi; "
            f"    fi; "
            f"  else PIP_BIN=\"$VENV_PIP\"; fi; "
            f"elif [ ! -f {_cdir}/requirements.txt.installed ]; then "
            f"  ( {{ if [ \"$TORCH_VARIANT\" = \"cu13\" ]; then "
            f"      if python -c \"import torch; v=torch.__version__; raise SystemExit(0 if v.startswith('2.9.') and '+cu13' in v else 1)\" 2>/dev/null; then "
            f"        echo \"[bootstrap] TORCH: base image already has $(python -c 'import torch;print(torch.__version__)' 2>&1 | tail -n 1) - skipping cu130 reinstall\"; "
            f"      else "
            f"        T13_T0=$(date +%s); echo \"[bootstrap] TORCH: cu130 over the base python - started (expected torch 2.9.0+cu130)\"; "
            f"        if torch_install python pip /tmp/pip_torch13.log; then "
            f"          echo \"[bootstrap] TORCH: cu130 over the base python - finished in $(( $(date +%s) - T13_T0 )) s via $TORCH_INSTALLER, torch=$(python -c 'import torch;print(torch.__version__)' 2>&1 | tail -n 1)\"; "
            f"        else echo \"[bootstrap] WARNING: cu130 torch install FAILED (expected torch 2.9.0+cu130) - FALLING BACK to the image's cu128 torch. Last lines:\"; tail -n 15 /tmp/pip_torch13.log; "
            f"          timeout 900 pip install torch==2.8.0 torchvision==0.23.0 torchaudio==2.8.0 --index-url https://download.pytorch.org/whl/cu128 > /tmp/pip_torch128.log 2>&1 || tail -n 10 /tmp/pip_torch128.log; fi; fi; fi; "
            f"    if (command -v uv >/dev/null 2>&1 && timeout 600 env UV_CACHE_DIR=/tmp/uv_cache uv pip install --system --no-compile -r {_cdir}/requirements.txt > /tmp/pip_requirements.log 2>&1) || (python3 -m pip install -q uv >/dev/null 2>&1 && timeout 600 env UV_CACHE_DIR=/tmp/uv_cache python3 -m uv pip install --system --no-compile -r {_cdir}/requirements.txt > /tmp/pip_requirements.log 2>&1); then "
            f"      echo \"[bootstrap] ComfyUI Python dependencies installed via uv\"; "
            f"    elif timeout 600 pip install --no-compile --break-system-packages -r {_cdir}/requirements.txt > /tmp/pip_requirements.log 2>&1 || timeout 600 pip install --no-compile -r {_cdir}/requirements.txt > /tmp/pip_requirements.log 2>&1; then "
            f"      echo \"[bootstrap] ComfyUI Python dependencies installed via pip\"; "
            f"    else echo \"[bootstrap] WARNING: ComfyUI pip install FAILED - last 30 lines of /tmp/pip_requirements.log:\"; tail -n 30 /tmp/pip_requirements.log; false; fi; }} "
            f"  && touch {_cdir}/requirements.txt.installed ) & "
            f"  PIP_PID=$!; fi",
            'echo "[bootstrap] TIMING: ComfyUI deps install STARTED in the background at $(( $(date +%s) - BOOT_T0 )) s (overlapped with the model downloads)"',
            'python3 /tmp/pod_status.py mark "Python packages started" 2>/dev/null || true',
            # SPLICE POINT for the custom-node block. This MUST be a real string
            # element: it used to be a Python comment, so lines.index() could
            # never find it and the node installs were APPENDED AFTER the
            # blocking ComfyUI launch (they never ran on a fresh volume) — seen
            # live 2026-11-29 in the warning "splice marker not found".
            "# __CUSTOM_NODES_BG_PLACEHOLDER__",
        ]

        # MODEL-DOWNLOAD BLOCK (reorder 2026-11-26): built as its own list so it
        # can be spliced in RIGHT AFTER the download tools are installed — BEFORE
        # the ComfyUI source fetch and pip install. The ~18-21 GB download then
        # runs CONCURRENTLY with the ComfyUI fetch, pip, and the custom-node
        # install instead of waiting behind them (it used to wait for the whole
        # ComfyUI tarball fetch first).
        dl_lines: list[str] = [
            # Define the phase file FIRST — this block now runs before the
            # ComfyUI-fetch block that used to define it.
            "COMFY_PHASE_FILE=/tmp/comfy_phase.txt",
            # Include diffusion_models + text_encoders (fix 2026-08-27, seen
            # live): Krea-2 recipes use UNETLoader (models/diffusion_models) and
            # CLIPLoader (models/text_encoders). Without these dirs the files
            # were downloaded to models/checkpoints/ and ComfyUI rejected the
            # graph with "unet_name/clip_name not in []".
            f"mkdir -p {_cdir}/models/{{checkpoints,diffusion_models,text_encoders,vae,loras,upscale_models,controlnet,clip,clip_vision,embeddings,insightface,reswapper,facerestore_models,FlashVSR,SEEDVR2}}",
            "",
            "# ---- Download models at datacenter speed (aria2c, 16 connections) ----",
            'echo "$(date +%s)|Downloading models" > "$COMFY_PHASE_FILE"',
            'python3 /tmp/pod_status.py stage "Downloading models" 2>/dev/null || true',
            "DL_N=0",
            # Arrays to track each parallel download's log + destination + watcher
            # PID, so the wait loop below can verify every one (fix 2026-08-27).
            "DL_LOGS=()",
            "DL_DESTS=()",
            "DL_WATCHES=()",
            "DL_PRIO_WATCHES=()",
            "DL_BG_WATCHES=()",
        ]

        _prio_set = {p for p in (priority_models or set()) if p}
        if _prio_set:
            resolved_models = sorted(
                resolved_models,
                key=lambda m: 0 if (m.get("filename") or m.get("url", "").rsplit("/", 1)[-1] or "model.bin") in _prio_set else 1,
            )

        for m in resolved_models:
            mtype = m.get("type", "checkpoints")
            url = m.get("url", "")
            filename = m.get("filename") or url.rsplit("/", 1)[-1] or "model.bin"
            hf_mirror = (m.get("hf_url") or m.get("mirror_url") or "").strip()
            if hf_mirror and "huggingface.co" in hf_mirror and is_civitai_url(url):
                logger.info("[PodManager] Preferring HuggingFace mirror over Civitai for %s: %s", filename, hf_mirror[:80])
                url = hf_mirror
            if not url:
                logger.warning("[PodManager] Skipping model entry with empty URL: type=%s filename=%s", mtype, filename)
                continue
            # BAKED-MODEL SKIP (2026-08-27, tiered GHCR design): a model that is
            # already baked into the image is present on disk at boot — do NOT
            # download it again. The bootstrap verifies it below (size check).
            if filename in baked_models:
                logger.info("[PodManager] Model '%s' is BAKED into the image — skipping its download at boot.", filename)
                continue
            # PLACEHOLDER GUARD (live failure 2026-08-25): an AI plan once
            # queued the literal text "PICKED_FROM_STEP_3" as a model URL. The
            # pod then burned its whole session failing to download it — the
            # UI froze at the previous file's "100%" and ComfyUI never came up.
            # A pod must NEVER be created with a non-URL in the download list:
            # fail LOUDLY here, before any money is spent.
            if not url.lower().startswith(("http://", "https://")):
                logger.error(
                    "[PodManager] REFUSING to launch: model entry has a NON-URL value (%.80s) for type=%s filename=%s. "
                    "Expected an http(s) download link — this usually means an AI plan proposed a placeholder "
                    "instead of a real pick. Nothing was created and nothing is being billed.",
                    url, mtype, filename,
                )
                raise ValueError(
                    f"Model '{filename}' has an invalid download link ('{url[:60]}'). "
                    "This looks like a placeholder from an AI plan instead of a real picked model. "
                    "Nothing was launched and nothing is billed — pick a model from the browse results and try again."
                )
            dest = f"{_cdir}/models/{mtype}/{filename}"
            headers: list[str] = []
            # Auth tokens are passed as POD ENVIRONMENT VARIABLES (see create_pod),
            # never embedded in the script — so they can never leak into logs.
            # Use the is_hf flag (not "huggingface.co" in url) so the bearer
            # header survives pre-resolution to the CDN URL, which no longer
            # contains "huggingface.co" (fix 2026-08-27).
            if m.get("is_hf") and HF_TOKEN:
                headers.append('--header="Authorization: Bearer $HF_TOKEN"')
            # CIVITAI AUTH FIX (verified from dashboard.log 2026-08-25): the
            # pre-resolved final URL is a PRESIGNED Cloudflare R2 address
            # (X-Amz-Signature=...). It carries its own authentication —
            # sending OUR "Authorization: Bearer" header on top makes S3
            # signature validation FAIL and the download is rejected (this
            # silently killed every Civitai checkpoint download). Only attach
            # the bearer header when the URL is STILL a Civitai address
            # (i.e. resolution failed / gated model served by Civitai itself).
            # Matches ANY Civitai domain (civitai.com, civitai.red, ...) —
            # VERIFIED LIVE 2026-08-27: civitai.red gated models answer 401
            # without the token and 307 (redirect) with it.
            if m.get("is_civitai") and CIVITAI_API_KEY and is_civitai_url(url):
                headers.append('--header="Authorization: Bearer $CIVITAI_API_KEY"')
            header_str = " ".join(headers)
            logger.info(
                "[PodManager] Bootstrap %s -> %s (auth mode: %s).",
                url[:120], dest,
                "bearer header (civitai URL)" if headers else "none (presigned/plain URL)",
            )
            # PARALLEL DOWNLOADS (fix 2026-08-27, seen live): the old code ran
            # each aria2c in the background but then BLOCKED on `watch` until
            # that download finished before starting the next — so a slow
            # download (e.g. a HuggingFace CDN throttling a 4.8 GB text encoder
            # to ~3 MB/s) blocked everything. Now we launch ALL aria2c
            # downloads in the background first, then wait for all of them
            # together, so a slow download no longer blocks the others.
            # --file-allocation=none is CRITICAL: with the default prealloc the
            # file is created at FULL size instantly, so measuring its size
            # would always show 100%. With none, the file grows as bytes arrive
            # and the watcher reports real progress.
            aria2_cmd = (
                f"aria2c -c -x16 -s16 -k4M --lowest-speed-limit=256K --timeout=15 --connect-timeout=10 --max-tries=8 --retry-wait=2 --file-allocation=none --summary-interval=2 {header_str} "
                f'-d "$(dirname {shlex.quote(dest)})" -o {shlex.quote(filename)} {shlex.quote(url)}'
            )
            if m.get("is_hf"):
                dl_cmd = (
                    f'( _HF_URL={shlex.quote(url)} _HF_DEST={shlex.quote(dest)} '
                    f'python3 -c "import os, hf_transfer; tok = os.environ.get(\'HF_TOKEN\', \'\').strip(); '
                    f'hdrs = {{\'Authorization\': f\'Bearer {{tok}}\'}} if tok else None; '
                    f'hf_transfer.download(os.environ[\'_HF_URL\'], os.environ[\'_HF_DEST\'], max_files=16, chunk_size=10485760, headers=hdrs)" '
                    f'|| {aria2_cmd} ) > "$DL_LOG" 2>&1 &'
                )
            else:
                dl_cmd = f'{aria2_cmd} > "$DL_LOG" 2>&1 &'
            dl_lines.append(
                f'DL_N=$((DL_N+1))\n'
                f'DL_LOG="/tmp/dl_${{DL_N}}.log"\n'
                f'DL_DEST={shlex.quote(dest)}\n'
                f'echo "[bootstrap] Downloading {filename} ({mtype})..."\n'
                f'{dl_cmd}\n'
                f'DL_PID=$!\n'
                f'python3 /tmp/pod_status.py watch {shlex.quote(filename)} "$DL_LOG" $DL_PID {shlex.quote(dest)} {shlex.quote(url)} &\n'
                f'DL_WATCH=$!\n'
                # Store the per-download log path + dest in indexed arrays so the
                # wait loop below can verify each one. Arrays are the clean way
                # to hold per-index values in bash (no fragile eval).
                f'DL_LOGS[$DL_N]="$DL_LOG"\n'
                f'DL_DESTS[$DL_N]="$DL_DEST"\n'
                f'DL_WATCHES[$DL_N]="$DL_WATCH"\n'
                + (
                    f'DL_PRIO_WATCHES+=("$DL_WATCH")\n'
                    if (not _prio_set or filename in _prio_set)
                    else f'DL_BG_WATCHES+=("$DL_WATCH")\n'
                )
            )
        # SPLICE THE MODEL-DOWNLOAD BLOCK IN after the download tools (apt) and
        # BEFORE the ComfyUI source fetch (reorder 2026-11-26). The marker sits
        # right after the apt TIMING line in `lines`; replacing it with dl_lines
        # launches the downloads first, and the ComfyUI fetch/pip then run
        # concurrently while the downloads proceed in the background.
        _dl_marker = "# __MODEL_DOWNLOADS_PLACEHOLDER__"
        # FAST-BOOT SKIP (2026-11-29): when the volume is ALREADY filled
        # (.comfy-ready exists), the boot-time model downloads are SKIPPED — the
        # volume already has the base set. Any per-run extras are downloaded LIVE
        # after ComfyUI is ready by the queue (only the missing ones, into the
        # volume). The FILL pod runs the normal download block.
        if fast_boot or park_persist:
            dl_lines = [
                'if [ "$PERSIST_MODE" != "1" ] || [ ! -f "$FAST_BOOT_MARKER" ]; then',
                *dl_lines,
                "fi",
            ]
        try:
            _dl_idx = lines.index(_dl_marker)
            lines[_dl_idx:_dl_idx + 1] = dl_lines
        except ValueError:
            logger.warning("[PodManager] Model-download splice marker not found — appending the downloads at the end of the bootstrap instead.")
            lines += dl_lines
        # OVERLAPPED BOOT (2026-12-21): custom-node pip installs and ComfyUI
        # startup run IN PARALLEL with the model downloads instead of sitting
        # serially after them. ComfyUI starts in the background while aria2c
        # finishes downloading, then we wait for all downloads, emit "Models
        # downloaded", and finally `wait "$COMFY_PID"` keeps the container alive.
        lines += [
            "",
            "# ---- Wait for ComfyUI deps & custom nodes (overlapped with model downloads) ----",
            'echo "[bootstrap] Disk space (downloads running):"; df -h / 2>/dev/null || true',
            'if [ -n "$PIP_PID" ]; then wait "$PIP_PID" || echo "[bootstrap] WARNING: pip install of ComfyUI requirements FAILED or timed out — launching anyway (some custom nodes may not import)."; fi',
            'echo "[bootstrap] TIMING: ComfyUI deps installed at $(( $(date +%s) - BOOT_T0 )) s"',
            'python3 /tmp/pod_status.py mark "Python packages installed" 2>/dev/null || true',
            'kill "$COMFY_HB_PID" 2>/dev/null || true',
            'NODE_FAIL=0',
            'for _np in "${NODE_PIDS[@]:-}"; do [ -n "$_np" ] || continue; wait "$_np" 2>/dev/null || NODE_FAIL=$((NODE_FAIL+1)); done',
            'if [ "$NODE_FAIL" != "0" ]; then echo "[bootstrap] WARNING: $NODE_FAIL custom-node install(s) failed (see above). Failed pack(s): $(sort -u /tmp/node_failed.txt 2>/dev/null | tr \'\\n\' \',\' | sed \'s/,$//\')"; [ -s /tmp/node_failed.txt ] || echo "[bootstrap] NOTE: no pack reported a clone/pip failure - the install subprocess itself exited non-zero (pack name not recorded)."; fi',
            "# __CUSTOM_NODES_PIP_PLACEHOLDER__",
            'if [ "$PERSIST_MODE" = "1" ] && [ "$NODE_FAIL" = "0" ]; then touch /workspace/ComfyUI/custom_nodes.installed 2>/dev/null || true; fi',
            'echo "[bootstrap] TIMING: custom nodes installed at $(( $(date +%s) - BOOT_T0 )) s"',
            'python3 /tmp/pod_status.py stage "Custom nodes installed" 2>/dev/null || true',
        ]
        # BAKED-MODEL VERIFICATION (2026-08-27, tiered GHCR design): models that
        # are baked into the image must be present on disk at boot. Verify each
        # one exists (size check against the manifest) so a missing/corrupt baked
        # file is caught BEFORE ComfyUI launches — and log "N models baked, M to
        # download" on every launch so the delta is always visible/auditable.
        if baked_models:
            baked_names = list(baked_models.keys())
            to_download_names = [m.get("filename") for m in resolved_models if m.get("filename") not in baked_models]
            logger.info("[PodManager] Baked-image launch: %d model(s) baked, %d to download at boot.",
                        len(baked_names), len(to_download_names))
            lines += [
                "",
                "# ---- Verify baked models are present on disk (tiered GHCR) ----",
                'echo "[bootstrap] Baked-image launch: %d model(s) baked, %d to download."' % (len(baked_names), len(to_download_names)),
            ]
            for bm in baked_models.values():
                fname = bm.get("filename")
                mtype = bm.get("type") or "models"
                size_mb = bm.get("size_mb") or 0.0
                dest = f"{_cdir}/models/{mtype}/{fname}"
                lines.append(
                    f'if [ ! -f {shlex.quote(dest)} ]; then '
                    f'echo "[bootstrap] WARNING: baked model {fname} is MISSING on disk (expected at {dest}) — it will be re-downloaded."; '
                    f'fi'
                )
        # ---- Custom nodes (backgrounded — see the node-bg splice below) ----
        # PER-NODE INSTALL (fix 2026-08-27, seen live): the old code cloned
        # every node with `|| echo WARNING` (non-fatal) and then installed ALL
        # requirements in ONE `pip install -r */requirements.txt 2>/dev/null
        # || true` — which SILENTLY swallowed every error. When one node's
        # requirements failed (e.g. the WAS node suite's heavy opencv/scipy
        # deps), pip aborted the whole glob, so NONE of the nodes' deps got
        # installed and ComfyUI never registered the pack (the "Text Multiline
        # not found" / "Patch Sage Attention not found" 400s). Now each node
        # is cloned and its requirements installed SEPARATELY with a timeout
        # and VISIBLE output, so a failure in one pack can never block the
        # others and the exact failing pack is diagnosable from the log.
        # CUSTOM-NODE INSTALL — BACKGROUNDED (user report 2026-11-28,
        # "Launching ComfyUI"): the clones + per-node pip used to run SERIALLY
        # AFTER the download wait — minutes of dead time between "models
        # downloaded" and "Launching ComfyUI". They only need the COMFYUI_DIR
        # (the tarball fetch above already created it), so each clone+install
        # now runs in a background subshell HERE, beside the still-running
        # model downloads. The bootstrap waits for every node PID right before
        # the ComfyUI launch (so a node can never hold up a ready launch).
        node_bg_lines: list[str] = [
            "NODE_PIDS=()",
            ": > /tmp/node_failed.txt",
        ]
        node_pip_lines: list[str] = []
        for node_url in custom_nodes:
            name = node_url.rstrip("/").rsplit("/", 1)[-1].removesuffix(".git")
            # BAKED-NODE SKIP (2026-08-27, tiered GHCR design): a custom node
            # that is baked into the image is already installed — skip cloning
            # it at boot (the image baked it).
            if node_url in baked_nodes:
                logger.info("[PodManager] Custom node %s is BAKED into the image — skipping its clone at boot.", name)
                continue
            logger.info("[PodManager] Bootstrap will clone custom node %s from %s.", name, node_url)
            node_bg_lines.append(f'python3 /tmp/pod_status.py detail "Installing custom node {name} (backgrounded)" 2>/dev/null || true')
            node_bg_lines.append("( _nc_rc=0;")
            # Step time only: the LAST pack to finish wins. An EXIT trap keeps the subshell's exit status.
            node_bg_lines.append("trap 'python3 /tmp/pod_status.py marklast \"Custom nodes finished\" >/dev/null 2>&1 || true' EXIT")
            node_bg_lines.append(f'echo "[bootstrap] Installing custom node {name}..."')
            node_bg_lines.append(f'if [ -d {_cdir}/custom_nodes/{shlex.quote(name)} ]; then rm -rf {_cdir}/custom_nodes/{shlex.quote(name)}; fi')
            node_bg_lines.append(f"timeout 180 git clone --depth 1 {shlex.quote(node_url)} {_cdir}/custom_nodes/{shlex.quote(name)} || {{ echo \"[bootstrap] WARNING: clone FAILED for {name} — its nodes will be missing\"; echo \"{name} (git clone)\" >> /tmp/node_failed.txt; _nc_rc=1; }}")
            # Custom-node pip installs run AFTER both PIP_PID (ComfyUI deps) and
            # NODE_PIDS (git clones) finish so two pip processes never race on
            # the same Python environment or pip cache.
            node_pip_lines.append(f'if [ -f "{_cdir}/custom_nodes/{shlex.quote(name)}/requirements.txt" ]; then')
            node_pip_lines.append(f'  python3 /tmp/pod_status.py detail "Installing Python deps for custom node {name}" 2>/dev/null || true')
            node_pip_lines.append(f'  echo "[bootstrap] Installing python deps for {name}..."')
            node_pip_lines.append(
                f'  timeout 300 "$PIP_BIN" install --no-compile --prefer-binary --no-input -q -r {_cdir}/custom_nodes/{shlex.quote(name)}/requirements.txt '
                f'|| timeout 300 "$PIP_BIN" install --no-compile --prefer-binary --no-input -r {_cdir}/custom_nodes/{shlex.quote(name)}/requirements.txt '
                f'|| {{ echo "[bootstrap] WARNING: pip install FAILED for {name} — the node may not load"; echo "{name} (pip install)" >> /tmp/node_failed.txt; }}'
            )
            node_pip_lines.append("fi")
            # REACTOR RUNTIME DEP (fix 2026-11-26, verified live): the ReActor pack's
            # OWN requirements.txt OMITS onnxruntime, which its nodes.py imports at
            # line 10 — so the pack fails to import and ReActorFaceSwap never registers,
            # making every face-swap job 409. Its vendored reactor_core needs no
            # insightface. Install the GPU build (the pod has CUDA); fall back to the
            # CPU build so the import at least succeeds.
            if node_url.rstrip("/").removesuffix(".git") == REACTOR_PACK_URL.rstrip("/").removesuffix(".git"):
                node_pip_lines.append('echo "[bootstrap] Installing the ReActor runtime dependency (onnxruntime)..."')
                node_pip_lines.append(
                    f'timeout 600 "$PIP_BIN" install --prefer-binary --no-input -q {" ".join(FACE_SWAP_EXTRA_PIP)} '
                    f'|| timeout 600 "$PIP_BIN" install --prefer-binary --no-input -q {" ".join(FACE_SWAP_EXTRA_PIP_FALLBACK)} '
                    f'|| echo "[bootstrap] WARNING: onnxruntime install FAILED for ReActor — the face-swap node will not load"'
                )
                # NSFW FILTER OFF (user decision 2026-12-01, report "Images come
                # back completely black"): the pack's NSFW detector has NO
                # toggle in this version — it runs on EVERY image, and when it
                # drops every frame the node returns a built 512x512 BLACK
                # image as the result (verified in the pack's own nodes.py:
                # the unconditional NSFW checker + the image_black fallback).
                # This app is built for explicit content, so patch the single
                # check line out at boot. The patch is idempotent (a fresh
                # clone always needs it; a missing line logs loudly and never
                # aborts the boot).
                node_bg_lines.append(f'if [ -f "{_cdir}/custom_nodes/{shlex.quote(name)}/nodes.py" ]; then')
                node_bg_lines.append(f"  sed -i 's|if not sfw\\.nsfw_image(img_byte_arr, NSFWDET_MODEL_PATH):|if True:  # NSFW filter disabled by the dashboard|' {_cdir}/custom_nodes/{shlex.quote(name)}/nodes.py")
                node_bg_lines.append(f'  if grep -q "NSFW filter disabled by the dashboard" {_cdir}/custom_nodes/{shlex.quote(name)}/nodes.py; then')
                node_bg_lines.append('    echo "[bootstrap] ReActor NSFW filter DISABLED at boot (user decision 2026-11-30) — the pack\'s detector has no toggle and turned censored images into black 512x512 frames."')
                node_bg_lines.append('  else')
                node_bg_lines.append('    echo "[bootstrap] WARNING: the ReActor NSFW-check line was NOT found — the pack may have changed; its censoring/black-frame behavior may persist."')
                node_bg_lines.append('  fi')
                node_bg_lines.append('else')
                node_bg_lines.append('  echo "[bootstrap] WARNING: ReActor nodes.py not found after the clone — the NSFW patch was not applied."')
                node_bg_lines.append('fi')
            node_bg_lines.append("exit $_nc_rc")
            node_bg_lines.append(") &")
            node_bg_lines.append("NODE_PIDS+=($!)")
        # INSTALLING STAGE ONLY WHEN SOMETHING INSTALLS (user decision
        # 2026-12-01): with zero custom nodes (or all baked) the "Installing
        # custom nodes" stage must never fire — light 3 goes straight to green
        # on the "Custom nodes installed" stage below.
        if len(node_bg_lines) > 1:
            node_bg_lines.insert(0, 'python3 /tmp/pod_status.py stage "Installing custom nodes" 2>/dev/null || true')
        # SPLICE THE NODE BLOCK right after the pip background start (the ComfyUI
        # source exists by then) so the clones + installs overlap the downloads.
        if fast_boot or park_persist:
            # FAST-BOOT NODE GATE (2026-11-29): skip the clone+pip block only when
            # the node marker exists (all node installs succeeded once). A failed
            # node install leaves the marker absent, so a later pod retries.
            # NSFW PATCH ON FAST BOOT (user decision 2026-12-01): the skipped
            # block above is where the ReActor NSFW patch lives, so a volume
            # with an already-cloned pack would keep the censoring. The
            # else-branch runs the SAME idempotent patch on the existing clone
            # (one sed + grep, guarded by the pack folder, loud on failure).
            _reactor_dir = REACTOR_PACK_URL.rstrip("/").rsplit("/", 1)[-1].removesuffix(".git")
            node_bg_lines = [
                'if [ ! -f /workspace/ComfyUI/custom_nodes.installed ]; then',
                *node_bg_lines,
                'else',
                f'if [ -d "{_cdir}/custom_nodes/{_reactor_dir}" ]; then',
                f"  sed -i 's|if not sfw\\.nsfw_image(img_byte_arr, NSFWDET_MODEL_PATH):|if True:  # NSFW filter disabled by the dashboard|' {_cdir}/custom_nodes/{_reactor_dir}/nodes.py",
                f'  if grep -q "NSFW filter disabled by the dashboard" {_cdir}/custom_nodes/{_reactor_dir}/nodes.py; then',
                '    echo "[bootstrap] ReActor NSFW filter DISABLED on the fast-boot volume (idempotent re-patch)."',
                '  else',
                '    echo "[bootstrap] WARNING: the fast-boot ReActor NSFW re-patch did not land — the check line was not found; the pack may have changed."',
                '  fi',
                'fi',
                "fi",
            ]
            if node_pip_lines:
                node_pip_lines = [
                    'if [ ! -f /workspace/ComfyUI/custom_nodes.installed ]; then',
                    *node_pip_lines,
                    "fi",
                ]
        _nodes_marker = "# __CUSTOM_NODES_BG_PLACEHOLDER__"
        try:
            _nn_idx = lines.index(_nodes_marker)
            lines[_nn_idx:_nn_idx + 1] = node_bg_lines
        except ValueError:
            logger.warning("[PodManager] Custom-node background splice marker not found — appending node installs at the end of the bootstrap.")
            lines += node_bg_lines
        _nodes_pip_marker = "# __CUSTOM_NODES_PIP_PLACEHOLDER__"
        try:
            _np_idx = lines.index(_nodes_pip_marker)
            lines[_np_idx:_np_idx + 1] = node_pip_lines
        except ValueError:
            logger.warning("[PodManager] Custom-node pip splice marker not found — appending node pip installs at the end of the bootstrap.")
            lines += node_pip_lines

        lines += [
            "",
            "# ---- Launch ComfyUI in background (overlapped with model downloads) ----",
            'COMFY_PID=""',
            'if [ "$PERSIST_MODE" = "1" ] && [ "$USE_VENV" = "1" ] && [ -x "$VENV_PY" ]; then PY_BIN="$VENV_PY"; echo "[bootstrap] TORCH: launching ComfyUI with the $TORCH_VARIANT environment ($VENV_DIR)"; fi',
        ]
        # SAGEATTENTION (2026-12-23, long-form video speed): faster attention for video DiTs. Installed on VIDEO launches only
        # (self._boot_is_video), after torch is final and after the custom-node pips, with --no-deps so it can never replace torch
        # (PyPI sageattention 1.0.6 is a pure-Python wheel; triton ships with torch). If it will not import, ComfyUI launches without the flag.
        _sage_lines: list[str] = ['SAGE_FLAG=""']
        if getattr(self, "_boot_is_video", False):
            _sage_lines += [
                'echo "[bootstrap] SAGE: installing sageattention (video pod, --no-deps so torch stays untouched)..."',
                'if timeout 300 "$PIP_BIN" install --no-deps --no-input sageattention > /tmp/pip_sage.log 2>&1; then',
                '  if "$PY_BIN" -c "import sageattention; print(\'sageattention imported OK\')" > /tmp/sage_import.log 2>&1; then',
                '    SAGE_FLAG="--use-sage-attention"; echo "[bootstrap] SAGE: sageattention installed and imports fine - launching ComfyUI with --use-sage-attention"',
                '  else echo "[bootstrap] WARNING: sageattention installed but will NOT import - launching ComfyUI WITHOUT --use-sage-attention. Error tail:"; tail -n 8 /tmp/sage_import.log',
                '  fi',
                'else echo "[bootstrap] WARNING: sageattention pip install FAILED - launching ComfyUI WITHOUT --use-sage-attention. pip error tail:"; tail -n 8 /tmp/pip_sage.log',
                'fi',
            ]
            # Version log (2026-12-24): python, sageattention, comfy-kitchen and triton versions land in the pod's bootstrap log.
            _sage_lines += [
                'echo "[bootstrap] VERSIONS: python $("$PY_BIN" -V 2>&1)"',
                '"$PY_BIN" -c "import importlib.metadata as m\nfor n in (\'sageattention\', \'comfy-kitchen\', \'triton\', \'torch\'):\n    try: print(\'[bootstrap] VERSIONS:\', n, m.version(n))\n    except Exception as e: print(\'[bootstrap] VERSIONS:\', n, \'not installed (\' + type(e).__name__ + \')\')" 2>&1 || true',
            ]
        else:
            _sage_lines.append('echo "[bootstrap] SAGE: not a video launch - sageattention skipped"')
        lines += _sage_lines
        # COMFYUI SPEED SWITCHES (2026-12-23): user-settable --fast values + --fast-disk, all default on, VIDEO launches only.
        # Each is checked on the pod against ComfyUI's own comfy/cli_args.py and dropped with a warning if this ComfyUI does not know it.
        _spd_lines: list[str] = ['SPEED_FLAGS=""']
        if getattr(self, "_boot_is_video", False):
            try:
                from backend.speed_switches import load_speed_switches, FAST_VALUES, fast_values_for
                _sw = load_speed_switches()
            except Exception as _sw_exc:
                logger.warning("[PodManager] Could not read the speed switches (%s) - launching ComfyUI without them.", _sw_exc)
                _sw, FAST_VALUES = {}, {}
                fast_values_for = lambda _s: []  # noqa: E731
            _fast_vals = fast_values_for(_sw)  # cuda_graphs on = autotune left out (see speed_switches.py)
            _want_disk = bool(_sw.get("fast_disk"))
            logger.info("[PodManager] ComfyUI speed switches: --fast %s%s (switches=%s; each is verified against the pod's ComfyUI before use).",
                        " ".join(_fast_vals) or "(none)", " --fast-disk" if _want_disk else "", _sw)
            _spd_lines.append(f'CLI_ARGS="{_cdir}/comfy/cli_args.py"; FAST_VALS=""')
            if _fast_vals:
                _spd_lines += [
                    f'for v in {" ".join(_fast_vals)}; do if grep -q -- "$v" "$CLI_ARGS" 2>/dev/null; then FAST_VALS="$FAST_VALS $v"; else echo "[bootstrap] SPEED: this ComfyUI does not know --fast $v - skipped"; fi; done',
                    'if [ -n "$FAST_VALS" ]; then SPEED_FLAGS="--fast$FAST_VALS"; fi',
                ]
            if _want_disk:
                _spd_lines.append('if grep -q -- "--fast-disk" "$CLI_ARGS" 2>/dev/null; then SPEED_FLAGS="$SPEED_FLAGS --fast-disk"; else echo "[bootstrap] SPEED: this ComfyUI does not know --fast-disk - skipped"; fi')
            _spd_lines.append('echo "[bootstrap] SPEED: ComfyUI speed switches in use: ${SPEED_FLAGS:-(none)}"')
        lines += _spd_lines
        lines += [
            'python3 /tmp/pod_status.py stage "Launching ComfyUI" 2>/dev/null || true',
            'python3 /tmp/pod_status.py detail "Starting ComfyUI (overlapped with model downloads)" 2>/dev/null || true',
            f'echo "[bootstrap] Launching ComfyUI on port {COMFYUI_PORT}"',
            f'( cd {_cdir} && mkdir -p /tmp/comfy-output && "$PY_BIN" main.py --listen 0.0.0.0 --port {COMFYUI_PORT} --disable-smart-memory $SAGE_FLAG $SPEED_FLAGS --preview-method auto --output-directory /tmp/comfy-output 2>&1 | tee /tmp/comfyui.log ) &',
            'COMFY_PID=$!',
            # Step time only: note when ComfyUI first answers on the pod itself (ends by itself after 15 minutes).
            f'( for _i in $(seq 1 900); do if curl -sf -m 2 -o /dev/null http://127.0.0.1:{COMFYUI_PORT}/system_stats; then python3 /tmp/pod_status.py mark "ComfyUI answering"; break; fi; sleep 1; done ) >/dev/null 2>&1 &',
            'echo "[bootstrap] TIMING: ComfyUI launched in background (overlapped with model downloads) at $(( $(date +%s) - BOOT_T0 )) s"',
            "",
            "# ---- Wait for parallel downloads (priority first if staged) ----",
            'echo "[bootstrap] All downloads launched in parallel — waiting for priority/required downloads..."',
            'if [ "${#DL_PRIO_WATCHES[@]}" -gt 0 ]; then',
            '  for _pw in "${DL_PRIO_WATCHES[@]}"; do',
            '    wait "$_pw" 2>/dev/null || true',
            '  done',
            'else',
            '  for i in $(seq 1 $DL_N); do',
            '    wait "${DL_WATCHES[$i]}" 2>/dev/null || true',
            '  done',
            'fi',
            'if [ "${#DL_BG_WATCHES[@]}" -gt 0 ]; then',
            '  echo "[bootstrap] Priority models ready — ${#DL_BG_WATCHES[@]} non-priority model(s) continuing in background"',
            '  ( for _bw in "${DL_BG_WATCHES[@]}"; do wait "$_bw" 2>/dev/null || true; done; echo "[bootstrap] Background non-priority model downloads finished at $(( $(date +%s) - BOOT_T0 )) s" ) &',
            'fi',
            "for i in $(seq 1 $DL_N); do",
            '  dest="${DL_DESTS[$i]}"',
            '  if [ ! -f "$dest" ] || [ -f "$dest.aria2" ]; then',
            '    echo "[bootstrap] WARNING: download FAILED for $dest — skipping it (the pod will boot without this model; the app will report it as missing if the workflow needs it)."',
            '    echo "[bootstrap] Last download log:"; tail -n 20 "${DL_LOGS[$i]}" 2>/dev/null || true;',
            "  fi",
            "done",
            f'echo "[bootstrap] Disk space after downloads:"; df -h / 2>/dev/null || true; du -sh {_cdir} 2>/dev/null || true',
            'echo "[bootstrap] TIMING: models downloaded at $(( $(date +%s) - BOOT_T0 )) s"',
            'python3 /tmp/pod_status.py stage "Models downloaded" 2>/dev/null || true',
            f'if [ -f {_cdir}/models/insightface/buffalo_l.zip ] && [ ! -d {_cdir}/models/insightface/models/buffalo_l ]; then\n'
            f'  echo "[bootstrap] Unzipping the insightface face-detection models (buffalo_l)..."\n'
            f'  mkdir -p {_cdir}/models/insightface/models\n'
            f'  (cd {_cdir}/models/insightface && unzip -q -o buffalo_l.zip -d models/ || echo "[bootstrap] WARNING: buffalo_l unzip FAILED — the face-swap node will report a missing detection model")\n'
            f'  ls {_cdir}/models/insightface/models/buffalo_l/ 2>/dev/null || true\n'
            f'fi',
            'if [ "$PARK_PERSIST" = "1" ] && [ ! -f "$FAST_BOOT_MARKER" ]; then',
            '  ( echo "[bootstrap] PERSIST: starting background sync of /ComfyUI + venv to /workspace (in parallel with generation)..."',
            '    if [ -n "$VENV_TAR" ] && [ -d "$VENV_DIR" ] && [ ! -f /tmp/venv_reqs_ok ]; then echo "[bootstrap] PERSIST: NOT saving the Python environment tarball - the ComfyUI requirements install did not finish OK"; elif [ -n "$VENV_TAR" ] && [ -d "$VENV_DIR" ]; then tar -cf "${VENV_TAR}.tmp" -C /tmp comfy_venv 2>/dev/null && mv "${VENV_TAR}.tmp" "$VENV_TAR" && echo "[bootstrap] PERSIST: saved Python environment tarball to $VENV_TAR"; fi',
            '    rm -rf /workspace/ComfyUI.tmp 2>/dev/null || true',
            '    if cp -a /ComfyUI /workspace/ComfyUI.tmp 2>/dev/null; then rm -rf /workspace/ComfyUI && mv /workspace/ComfyUI.tmp /workspace/ComfyUI && touch /workspace/ComfyUI/custom_nodes.installed "$FAST_BOOT_MARKER" && echo "[bootstrap] PERSIST: background sync to /workspace complete at $(( $(date +%s) - BOOT_T0 )) s"; else echo "[bootstrap] WARNING: background sync to /workspace failed"; fi',
            '  ) &',
            'elif [ "$FAST_BOOT" = "1" ] && [ ! -f "$FAST_BOOT_MARKER" ]; then',
            '  if [ -f /workspace/ComfyUI/main.py ] && [ -d /workspace/ComfyUI/models/checkpoints ]; then',
            '    touch "$FAST_BOOT_MARKER"',
            '    echo "[bootstrap] PERSIST FILL complete — models + code are on /workspace (deps: $([ -f "$VENV_MARKER" ] || [ -f /workspace/ComfyUI/requirements.txt.installed ] && echo installed || echo MISSING), nodes: $([ -f /workspace/ComfyUI/custom_nodes.installed ] && echo installed || echo MISSING))."',
            '  else',
            '    echo "[bootstrap] WARNING: PERSIST FILL incomplete — models/code missing on /workspace; the next pod redoes setup."',
            "  fi",
            "fi",
            *self._upscaler_download_lines(custom_nodes, _cdir),
            'wait "$COMFY_PID"',
        ]

        script = "\n".join(lines)
        logger.info("[PodManager] Bootstrap script generated (%d lines, %d downloads, %d nodes).", len(lines), len(resolved_models), len(custom_nodes))
        return script

    def _upscaler_download_lines(self, custom_nodes: list[str], _cdir: str) -> list[str]:
        """Bash lines that fetch the AI video upscaler's model files IN THE BACKGROUND (Long-form 7).

        Runs only when the launch installs the FlashVSR and/or SeedVR2 pack. It starts AFTER the main models
        finished (so it never slows the boot download), is fully detached (never blocks readiness, never fails
        the pod; any error is a logged warning) and downloads into a staging folder, then moves each finished
        file into place so the pack's own auto-download finds complete files and never a half-written one.
        Files are the verified HuggingFace repo files: 1038lab/FlashVSR (5 files, ~6.7 GB) and
        numz/SeedVR2_comfyUI (default DiT 3B fp8 + VAE, ~3.9 GB). The HF token comes from the pod env var."""
        _urls = " ".join(custom_nodes or [])
        want_flash = "ComfyUI-FlashVSR" in _urls
        want_seed = "ComfyUI-SeedVR2_VideoUpscaler" in _urls
        if not (want_flash or want_seed):
            return []
        jobs: list[tuple[str, str, str]] = []  # (folder, repo, file)
        if want_flash:
            for f in ("FlashVSR1_1.safetensors", "Wan2.1_VAE.safetensors", "LQ_proj_in.safetensors", "TCDecoder.safetensors", "Prompt.safetensors"):
                jobs.append(("FlashVSR", "1038lab/FlashVSR", f))
        if want_seed:
            for f in ("seedvr2_ema_3b_fp8_e4m3fn.safetensors", "ema_vae_fp16.safetensors"):
                jobs.append(("SEEDVR2", "numz/SeedVR2_comfyUI", f))
        out = [
            "",
            "# ---- AI video upscaler models: background download, detached, never blocks boot (Long-form 7) ----",
            "(",
            '  echo "[bootstrap] UPSCALER: background download of the AI upscaler model files started at $(( $(date +%s) - BOOT_T0 )) s (does not block ComfyUI)."',
            '  UP_AUTH=""; if [ -n "${HF_TOKEN:-}" ]; then UP_AUTH="--header=Authorization: Bearer ${HF_TOKEN}"; fi',
            '  UP_FAIL=0',
        ]
        for folder, repo, fname in jobs:
            dest_dir = f"{_cdir}/models/{folder}"
            url = f"https://huggingface.co/{repo}/resolve/main/{fname}"
            out.append(
                f'  mkdir -p {shlex.quote(dest_dir)} {_cdir}/models/.upscaler_stage\n'
                f'  if [ -f {shlex.quote(dest_dir + "/" + fname)} ]; then echo "[bootstrap] UPSCALER: {fname} already present."; else\n'
                f'    if aria2c -c -x16 -s16 -k4M --max-tries=5 --retry-wait=3 --file-allocation=none ${{UP_AUTH:+"$UP_AUTH"}} -d {_cdir}/models/.upscaler_stage -o {shlex.quote(fname)} {shlex.quote(url)} > /tmp/upscaler_dl.log 2>&1 '
                f'&& mv {_cdir}/models/.upscaler_stage/{shlex.quote(fname)} {shlex.quote(dest_dir + "/" + fname)}; then\n'
                f'      echo "[bootstrap] UPSCALER: {fname} ready ($(du -h {shlex.quote(dest_dir + "/" + fname)} 2>/dev/null | cut -f1)) at $(( $(date +%s) - BOOT_T0 )) s."\n'
                f'    else UP_FAIL=1; echo "[bootstrap] WARNING: UPSCALER download of {fname} failed - the upscale node will download it itself when it runs."; tail -n 5 /tmp/upscaler_dl.log 2>/dev/null || true; fi\n'
                f'  fi'
            )
        out += [
            '  echo "[bootstrap] UPSCALER: background download finished (failures: $UP_FAIL) at $(( $(date +%s) - BOOT_T0 )) s."',
            ") &",
            "disown 2>/dev/null || true",
        ]
        return out

    async def _create_ephemeral_template(self, bootstrap: str, container_disk_gb: int, image_name: Optional[str] = None) -> str:
        """Create a ONE-OFF template carrying THIS launch's bootstrap script.

        Verified live against RunPod's REST API v2 (2026-11-21): the per-launch
        bootstrap script travels inside the template's cmd field (exec form
        array, ["bash", "-lc", script]). v2 REQUIRES name + image and REJECTS
        unknown fields with HTTP 422, so the payload carries only v2 field
        names.
        The template is deleted again when the pod terminates (see
        terminate_pod), so nothing accumulates on the account.

        image_name: optional per-family baked GHCR image (tiered boot
        acceleration, 2026-08-27). When set, the pod is launched from that
        image (which already has ComfyUI + nodes + tier-2 models) instead of
        the default BASE_IMAGE. Falls back to BASE_IMAGE when None.
        """
        # SCHEMA-TYPE GUARD (live-confirmed BUG-#4, e2e 2026-09-02): RunPod's
        # templates REST API rejects the request with HTTP 400
        # "disk/type: got string, want integer" when the value is serialized
        # as a JSON string. Defensive int() coercion guarantees a literal
        # JSON number — even if a string leaked in from the agent's set_disk
        # action.
        _container_disk_gb = int(container_disk_gb) if container_disk_gb is not None else 30
        # v2 CreateTemplateRequest (verified against api.runpod.io/v2/openapi.json
        # 2026-11-21): ContainerConfig compose {name, image, disk, env, ports,
        # cmd, ...} + {name, image required}. There are NO volume fields —
        # omitting mounts means no persistent storage, which IS the $0-idle
        # ephemeral guarantee. startJupyter=False keeps the bootstrap as the
        # container's only process (the app never used Jupyter).
        # WHOLE-SCRIPT COMPRESSION (2026-11-25, seen live): RunPod's template-save
        # endpoint refuses LARGER launch payloads with HTTP 400 "Error saving
        # template". A 17-model video experiment produced a 64,906-byte bootstrap
        # script and EVERY launch failed, while 13-model (~56 KB) launches were
        # fine. The app already gzip+base64s the 34 KB status helper (34,310 ->
        # 12,404 bytes); the SAME trick is now applied to the ENTIRE bootstrap
        # script — the pod decodes it to /tmp/boot.sh with the same python3 that
        # runs it, then runs it. A ~65 KB script becomes ~15-20 KB of payload,
        # permanently removing the size ceiling for multi-model video jobs.
        import base64 as _b64
        import gzip as _gzip
        _boot_b64 = _b64.b64encode(_gzip.compress(bootstrap.encode("utf-8"), 9)).decode("ascii")
        # Chunk the base64 across lines (a single very long line is fragile in a
        # shell heredoc); 480-char chunks match the helper's own embedding.
        _chunk = 480
        _boot_lines = [_boot_b64[i:i + _chunk] for i in range(0, len(_boot_b64), _chunk)]
        _runner = "\n".join([
            "cat > /tmp/boot.b64 <<'BOOTB64EOF'",
            *_boot_lines,
            "BOOTB64EOF",
            "python3 -c \"import base64,gzip;open('/tmp/boot.sh','wb').write(gzip.decompress(base64.b64decode(open('/tmp/boot.b64').read())))\" && bash /tmp/boot.sh",
        ])
        payload = {
            "name": f"Comfy Ephemeral {int(time.time())} {uuid.uuid4().hex[:6]}",
            "image": image_name or BASE_IMAGE,
            "ports": [f"{COMFYUI_PORT}/http", f"{STATUS_PORT}/http"],
            "disk": _container_disk_gb,
            "env": {},
            "cmd": ["bash", "-lc", _runner],
            "startJupyter": False,
        }
        _payload_bytes = len(json.dumps(payload))
        logger.info("[PodManager] Calling RunPod API (machine-to-machine): creating ephemeral template at %s/templates (bootstrap %d line(s) gzip+base64 -> payload %d bytes) ...",
                    REST_URL, bootstrap.count(chr(10)) + 1, _payload_bytes)
        # LOCAL SIZE GUARD (2026-11-25, seen live): RunPod answers a too-large
        # template with a generic HTTP 400. Warn loudly BEFORE the call so a
        # too-large launch is diagnosable without guessing.
        if _payload_bytes > 58000:
            logger.warning(
                "[PodManager] The launch payload is TOO LARGE: %d bytes (RunPod's safe ceiling is ~58000) — the template-save call may fail with HTTP 400. Queue fewer models for ONE launch (split a large experiment into smaller batches).",
                _payload_bytes,
            )
        # session 67: _sanitize the payload because httpx serializes its `json=` kwarg WITHOUT a `default=` hook.
        # A non-JSON-safe value in `payload` (rare, but seen live in agent_loop _call_model) would otherwise
        # crash the templates-API call with "Object of type function is not JSON serializable".
        # TEMPLATE-500 RETRY (user mandate 2026-09-24, seen live 17:51-17:56):
        # RunPod's template-save endpoint intermittently answers HTTP 500
        # "Error saving template. Please contact support or try again later."
        # Four consecutive failures killed a whole 5-image batch plan while a
        # single-image run one minute later succeeded — a transient outage.
        # Retry up to 2 times with a short backoff (3 s, 6 s). This is an HTTP
        # reliability retry, NOT a stall threshold (rule 5a untouched).
        # RETRY EXTENDED (2026-09-30): the 09-30 outage kept 500-ing for MINUTES
        # straight — the old 3 attempts (9 s of retrying) burned out instantly
        # and the AI's self-correct loop just re-ran the same doomed launch.
        # 5 attempts with 3/6/12/24 s backoff (~45 s of patience) rides out a
        # short outage WITHOUT masking a real failure. This is an HTTP
        # reliability retry, NOT a stall threshold (rule 5a untouched).
        _template_resp = None
        for _attempt in range(1, 6):  # 1 initial + 4 retries
            try:
                async with httpx.AsyncClient(timeout=30.0) as client:
                    resp = await client.post(f"{REST_URL}/templates", json=_sanitize_payload(payload), headers={"Authorization": f"Bearer {RUNPOD_API_KEY}"})
                if resp.status_code in (200, 201):
                    _template_resp = resp
                    break
                logger.error("[PodManager] Ephemeral template creation FAILED (attempt %d/5, payload %d bytes): HTTP %d — %s", _attempt, len(json.dumps(payload)), resp.status_code, _redact(resp.text[:500]))
                if resp.status_code == 400 and len(json.dumps(payload)) > 58000:
                    logger.error(
                        "[PodManager] HTTP 400 with a %d-byte payload — RunPod refused the template most likely because it is TOO LARGE. Queue fewer models for ONE launch (split a large experiment into smaller batches) and try again.",
                        len(json.dumps(payload)),
                    )
                if resp.status_code < 500:
                    # A 4xx is a real request problem — retrying cannot help.
                    resp.raise_for_status()
            except httpx.HTTPStatusError:
                raise
            except Exception as exc:
                logger.error("[PodManager] Ephemeral template creation FAILED (attempt %d/5): %s", _attempt, exc)
            if _attempt < 5:
                import asyncio as _asyncio
                _backoff = 3.0 * (2 ** (_attempt - 1))  # 3, 6, 12, 24 s
                logger.info("[PodManager] Retrying ephemeral template creation in %.0f s (RunPod asked to try again later)...", _backoff)
                await _asyncio.sleep(_backoff)
        if _template_resp is None:
            logger.error("[PodManager] Ephemeral template creation gave up after 5 attempts (~45 s of retries) — the launch fails here.")
            raise RuntimeError("Ephemeral template creation failed after 5 attempts (RunPod's template-save endpoint kept erroring — try launching again in a minute).")
        # The create response returns the id as "id" (verified live).
        template_id = _template_resp.json().get("id")
        logger.info("[PodManager] Ephemeral template created: %s (deleted automatically when the pod terminates).", template_id)
        return template_id

    async def _drop_failed_template(self, held: dict) -> None:
        """Delete a failed launch's template, unless a pod may still use it. Never raises."""
        tid = str(held.get("id") or "")
        try:
            shared = pod_managers.shared
            pods = set(held.get("pods") or ())
            maybe_alive = (
                bool(held.get("unsure"))
                or bool(set(self._all_pod_ids) - set(held.get("before") or ()))
                or any(p in shared.background_rates or p in self._all_pod_ids for p in pods)
                or any(m.state.template_id == tid and m.state.pod_id and m.state.status != "offline"
                       for m in pod_managers._everyone())
                or any(str(e.get("template_id") or "") == tid
                       for e in [*shared._parked_pods, *shared.claimed_entries.values()])
            )
            if maybe_alive:
                logger.warning("[PodManager] Keeping ephemeral template %s of the failed launch - a pod may still use it.", tid)
                return
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.delete(f"{REST_URL}/templates/{tid}", headers={"Authorization": f"Bearer {RUNPOD_API_KEY}"})
            logger.info("[PodManager] Ephemeral template %s of the failed launch deleted (HTTP %d).", tid, resp.status_code)
        except Exception as exc:
            logger.warning("[PodManager] Could not delete ephemeral template %s of the failed launch: %s (harmless - templates are free).", tid, exc)

    # ------------------------------------------------------------------ Pod lifecycle

    @_session_bound
    @_spend_scope
    @_template_scope
    async def create_pod(
        self,
        gpu_id: str,
        gpu_label: str,
        cost_per_hr: float,
        models: list[dict[str, str]],
        custom_nodes: list[str],
        container_disk_gb: int = 30,
        gpu_candidates: list[dict[str, Any]] | None = None,
        on_boot: Optional[Any] = None,
        fallback_strategy: Optional[str] = None,
        use_baked_image: bool = False,
        on_live_download: Optional[Any] = None,
        per_job_sets: list[list[dict[str, Any]]] | None = None,
        per_job_resolutions: list[tuple[int, int] | None] | None = None,
        per_job_frames: list[int | None] | None = None,
        min_vram_gb: float = 0.0,
        bootstrap_override: Optional[str] = None,
        expected_queue_size: int = 0,
        user_picked: bool = True,
    ) -> PodState:
        """Deploy a fresh on-demand pod. Refuses if a pod is already active.

        gpu_candidates: ordered fallback list (cheapest first) of GPUs that
        meet the model's VRAM requirement. If the first choice has no
        available supply, the next cheapest is tried automatically.

        on_boot: optional async callback (stage:int, label:str, status:str)
        used to stream staged boot progress to the dashboard. Stage 1 is
        emitted here (template created); stages 2-4 come from
        wait_until_comfy_ready.
        """
        if self._is_app:
            raise RuntimeError("A pod can only be launched for a chat session.")
        self._refuse_if_stopping()
        # KEEP-WARM REUSE: if a pod is already running in the Keep-Warm window,
        # cancel the timer and reuse it immediately (zero wait).
        if (
            self._keep_warm_deadline > 0
            and self.state.pod_id
            and self.state.status == "running"
            and not self._is_training_pod
            and not bootstrap_override
            and not await self._keep_warm_pod_too_small(
                models=models,
                per_job_sets=per_job_sets,
                per_job_resolutions=per_job_resolutions,
                per_job_frames=per_job_frames,
                min_vram_gb=min_vram_gb,
            )
        ):
            self.cancel_keep_warm("new launch reusing keep-warm pod")
            self.touch_activity()
            self.state.queued_models = _merge_model_sets(models, self.state.queued_models)
            _cur_lower = {fn.lower() for fn in self._current_pod_models}
            _missing = [
                dict(m) for m in (models or [])
                if (m.get("filename") or "").strip().lower() not in _cur_lower
            ]
            if _missing:
                try:
                    await self.download_models_live(_missing)
                except Exception as _dl_exc:
                    logger.warning("[PodManager] Keep-warm reuse live download failed (non-fatal): %s", _dl_exc)
            logger.info("[PodManager] Reusing Keep-Warm pod %s immediately — zero launch wait.", self.state.pod_id)
            return self.state

        self.cancel_keep_warm("new pod launch")

        # Guard against CONCURRENT create_pod calls. The state.pod_id check
        # alone is not enough: two calls can both pass it before either sets
        # state to "creating" (the first await is the bootstrap generation),
        # which created TWO pods and doubled the cost (seen live 2026-08-25).
        # Set the in-flight flag and the state BEFORE any await.
        if self._creating or (self.state.pod_id and self.state.status not in ("offline", "idle", "error", "terminating")):
            logger.warning("[PodManager] Refusing to create pod: a pod is already active or being created (pod=%s, status=%s, creating=%s).",
                           self.state.pod_id, self.state.status, self._creating)
            raise RuntimeError("A pod is already running or launching. Terminate it first — never launch two pods at once (double cost).")
        self._refuse_if_stopping()
        # DELETED SESSION: no await may sit between this check and self._creating = True.
        if self.session_id:
            _blocked = pod_managers.launch_block_reason(self.session_id)
            if _blocked:
                logger.warning("[PodManager] Refusing to create a pod for session '%s': %s", self.session_id, _blocked)
                raise RuntimeError(_blocked)
        # VIDEO PACK ALWAYS-INSTALL (fix 2026-11-23, seen live): the app's own
        # text-to-video graphs end in VHS_VideoCombine, provided by the
        # ComfyUI-VideoHelperSuite pack. A launch that omits it used to make
        # every video job fail the custom-node pre-flight (409) and the
        # self-correct AI proposed no fix. GUARANTEE the pack here — on EVERY
        # pod launch (manual button AND AI agent) — so video generation works
        # first try with no AI memory required. Baked images already carry it
        # (image_builder.BAKED_CUSTOM_NODES), so the bootstrap skips the clone
        # for those; this only costs one small clone on the base-image path.
        _VIDEO_PACK_URL = "https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite"
        _is_video_pod = any((_f or 0) > 0 for _f in (per_job_frames or [])) or any(
            str(_m.get("media") or "").lower() == "video" for _m in (models or [])
        )
        if _is_video_pod:
            if _VIDEO_PACK_URL not in custom_nodes:
                custom_nodes = [*custom_nodes, _VIDEO_PACK_URL]
                logger.info("[PodManager] ComfyUI-VideoHelperSuite appended to the launch custom-nodes list (video pod).")
        else:
            logger.info("[PodManager] Skipping ComfyUI-VideoHelperSuite on image-only pod")
        # AI VIDEO UPSCALER PACK (Long-form 7, 2026-12-22): a launch that renders video gets the FlashVSR
        # pack (the default upscaler). Small pure-python clone; image-only launches do not install it.
        # SeedVR2 is installed only when it is in the custom-nodes list (the AI/user adds it on request).
        _FLASHVSR_PACK_URL = "https://github.com/1038lab/ComfyUI-FlashVSR"
        # User decision 2026-12-22: NO upscaler by default - the FlashVSR pack and its ~6.7 GB of files are installed ONLY when the
        # launch's custom-nodes list already names it (a job that picks FlashVSR / SeedVR2 adds the pack, like SeedVR2).
        if _FLASHVSR_PACK_URL in custom_nodes:
            logger.info("[VideoSpeed] ComfyUI-FlashVSR is in the launch custom-nodes list (upscaler: on).")
        elif any((_f or 0) > 0 for _f in (per_job_frames or [])):
            logger.info("[VideoSpeed] Video launch: upscaler off - ComfyUI-FlashVSR and its ~6.7 GB of files are NOT installed.")
        # WANH3 HYBRID PACK (Long-form 8, 2026-12-22): a launch whose model sets hold BOTH the Wan 2.2 T2V A14B pair
        # and an H3 file needs the ComfyUI-WanH3 pack (the two bridge nodes). It is a small git clone (torch only).
        try:
            from backend.recipe_library import _detect_video_family, _WANH3_PACK_URL, models_have_wanh3_still
            _hy_sets = [list(models or [])] + [list(_s or []) for _s in (per_job_sets or [])]
            _hy = any(
                _detect_video_family([str(_m.get("filename") or "") for _m in _set
                                      if str(_m.get("type") or _m.get("model_type") or "").lower() in ("diffusion_models", "checkpoints")],
                                     wanh3_still=models_have_wanh3_still(_set)) == "wanh3"
                for _set in _hy_sets
            )
            if _hy and _WANH3_PACK_URL not in custom_nodes:
                custom_nodes = [*custom_nodes, _WANH3_PACK_URL]
                logger.info("[PodManager] ComfyUI-WanH3 appended to the launch custom-nodes list (WanH3 Hybrid video: Wan 2.2 + H3 sets queued).")
        except Exception as _hy_exc:
            logger.info("[PodManager] WanH3 Hybrid pack check skipped (%s).", _hy_exc)
        # STABLE VIDEO INFINITY PACK (Long-form 14, 2026-12-22): a launch whose model sets carry the SVI continuation files (a Wan 2.2 A14B
        # video longer than one piece) needs ComfyUI-KJNodes (node WanImageToVideoSVIPro). Small git clone.
        try:
            from backend.recipe_library import _SVI_PACK_URL
            _svi_sets = [list(models or [])] + [list(_s or []) for _s in (per_job_sets or [])]
            _svi_has_extra = any(isinstance(_m, dict) and _m.get("svi_extra") and not _m.get("no_svi_pack") for _set in _svi_sets for _m in _set)
            # An EARLY start (pod launched before the plan, so the clip length is not known yet) carries no SVI extras; a Wan 2.2 A14B
            # set may still become a multi-piece video, so install the small KJNodes clone anyway (the SVI node then exists when needed).
            _svi_wan = False
            if not _svi_has_extra:
                from backend.recipe_library import _detect_video_family, wan_a14b_is_14b
                for _set in _svi_sets:
                    _core = [str(_m.get("filename") or "") for _m in _set if isinstance(_m, dict)
                             and str(_m.get("type") or _m.get("model_type") or "").lower() in ("diffusion_models", "checkpoints", "models") and not _m.get("svi_extra")]
                    if _core and _detect_video_family(_core) == "wan22" and wan_a14b_is_14b(_core):
                        _svi_wan = True
                        break
            if (_svi_has_extra or _svi_wan) and _SVI_PACK_URL not in custom_nodes:
                custom_nodes = [*custom_nodes, _SVI_PACK_URL]
                logger.info("[PodManager] ComfyUI-KJNodes appended to the launch custom-nodes list (%s).",
                            "Wan 2.2 long video: Stable Video Infinity continuation" if _svi_has_extra
                            else "a Wan 2.2 A14B set is queued; the clip length may need Stable Video Infinity pieces: no SVI extras found in the sets, installed the pack anyway")
        except Exception as _svi_exc:
            logger.info("[PodManager] Stable Video Infinity pack check skipped (%s).", _svi_exc)
        self._creating = True
        self._boot_clock = _BootClock(time.time())  # boot step times: the GPU search starts now
        self._race_cancel_reason = ""   # a new launch starts with the cancel flag cleared
        self._race_batches_run = 0
        self._launch_no += 1
        _my_launch, _my_cancel_seq, _my_stop_seq = self._launch_no, self._cancel_seq, self._user_stop_seq
        _my_pods: set[str] = set()   # pods THIS launch asked RunPod for

        def _cancel_why() -> str:
            """Why this launch is cancelled, or "". A later launch cannot undo it."""
            return self._race_cancel_reason or (self._cancel_kind if self._cancel_seq != _my_cancel_seq else "")

        def _superseded() -> bool:
            """Cancelled AND a newer launch owns the state now: touch nothing of it."""
            return self._launch_no != _my_launch and bool(_cancel_why())
        # CONCURRENT-ADD MERGE (fix 2026-09-24, seen live 23:41 run): models can
        # be queued WHILE this launch is starting (an agent plan's add_model
        # steps, a queue job's models). Merge anything already queued into the
        # captured set instead of wiping it; the BOOTSTRAP still downloads only
        # the captured set (boot_models) — merged extras live-download after
        # ComfyUI is ready.
        entry_merged = _merge_model_sets(models, self.state.queued_models)
        if len(entry_merged) > len(models):
            logger.info(
                "[PodManager] %d model(s) were queued WHILE this launch was starting — merged into the pod's queue (they live-download after boot): %s",
                len(entry_merged) - len(models),
                [m.get("filename") for m in entry_merged[len(models):]],
            )
        self.state = PodState(
            status="creating",
            # NO GPU LABEL YET (user report 2026-11-28/29, "GPU in Generation
            # card"): this state is published the moment the launch template is
            # created — BEFORE the race has picked a winner. Publishing the
            # USER-PICKED label here made the card show "A40 · 48 GB VRAM" with
            # its stats while the race was still running (that GPU was never
            # actually selected — it was even price-guard-dropped). The label
            # is set only AFTER a pod is confirmed: the race winner path and the
            # sequential-winner path both write the REAL gpu_label.
            gpu_label="",
            cost_per_hr=cost_per_hr,
            created_at=time.time(),
            last_activity=time.time(),
            queued_models=entry_merged,
            boot_models=list(models),
        )
        # WHERE-TO-GENERATE (2026-12-15): which compute provider runs this launch.
        # LoRA training (bootstrap_override / training manager) ALWAYS uses RunPod
        # pods. runpod_pod keeps every line below byte-for-byte as before.
        _provider_key = "runpod_pod"
        if not bootstrap_override and not self._is_training_pod:
            try:
                from backend.providers.registry import get_selected as _get_selected_provider
                _provider_key = _get_selected_provider()
            except Exception as _pv_exc:
                logger.warning("[PodManager] Could not read the compute-provider setting (%s) — using RunPod pods.", _pv_exc)
                _provider_key = "runpod_pod"
        if _provider_key != "runpod_pod":
            if use_baked_image:
                logger.info("[PodManager] Pre-built image skipped: it only applies to RunPod pods (provider is %s).", _provider_key)
            use_baked_image = False
        # TIERED GHCR IMAGE SELECTION (2026-08-27, user-approved design): when
        # GHCR is enabled and a per-family baked image covers the queued models,
        # launch the pod from that image (which already has ComfyUI + nodes +
        # tier-2 models) and pass its manifest to the bootstrap so it skips the
        # install floor and only downloads the non-baked models. Otherwise fall
        # back to the default base image + full bootstrap (exactly as today).
        #
        # USE-BAKED-IMAGE TOGGLE (2026-08-28, user request): the GPU tier panel
        # has a "Use pre-built ComfyUI image" toggle. When OFF, the pod uses the
        # default base image and downloads EVERYTHING at boot (the old behavior
        # before the image existed) — a safe fallback if the baked image is
        # broken or the user simply wants the classic flow.
        baked_image: Optional[str] = None
        baked_manifest: Optional[dict[str, Any]] = None
        self._launch_use_baked_image = bool(use_baked_image)
        self._launch_image_mode = "lean"
        self._launch_image_family = ""
        if use_baked_image:
            try:
                from backend.image_builder import select_image_for_models
                _cand_cloud = (gpu_candidates[0].get("cloud_type") or "") if gpu_candidates else ""
                sel = select_image_for_models(
                    models,
                    gpu_type=gpu_label or gpu_id or "",
                    cloud_type=_cand_cloud,
                )
                baked_image = sel.get("image")
                baked_manifest = sel.get("manifest")
                self._launch_image_mode = sel.get("image_mode") or "lean"
                self._launch_image_family = sel.get("family") or ""
            except Exception as exc:
                logger.warning("[PodManager] Baked-image selection failed (%s) — falling back to the default base image.", exc)
                baked_image = None
                baked_manifest = None
        else:
            logger.info("[PodManager] Baked image DISABLED by the user toggle — using the default base image + full bootstrap (everything downloads at boot).")
        if baked_image:
            logger.info("[PodManager] Launching pod from baked image %s (skips the ComfyUI install floor).", baked_image)
        elif use_baked_image:
            # LOUD (2026-09-22, seen live): the toggle was ON but no base image
            # was recorded, so the pod silently did a full ComfyUI bootstrap and
            # the user thought the toggle was ignored. Say exactly what happened.
            logger.warning(
                "[PodManager] Pre-built image toggle is ON but NO base image is available — falling back to the "
                "default base image + FULL bootstrap (ComfyUI will be cloned). Build/record the base image "
                "(scripts\\build_image.bat or the Rebuild button) to use the pre-built image."
            )
        # FAST-BOOT NETWORK VOLUME (2026-11-29): when Fast Boot Mode is ON, REUSE
        # the session volume if one already exists (created by an earlier pod of
        # this app session); otherwise create it BEFORE the template is built and
        # pin every deploy attempt to SECURE + the volume's data center. A
        # failure here is NON-FATAL: the launch falls back to the normal
        # ephemeral path (full download) and SAYS SO loudly.
        try:
            from backend.generation_queue import load_fast_boot_setting
            _fb_now = load_fast_boot_setting()
            self.fast_boot_enabled = bool(_fb_now.get("enabled"))
            self.fast_boot_timeout_min = float(_fb_now.get("timeout_min") or FAST_BOOT_DEFAULT_TIMEOUT_MIN)
        except Exception:
            pass
        if not self.fast_boot_enabled and self._fast_boot_volume:
            logger.info("[PodManager] FAST BOOT: switched OFF while a session volume exists — deleting it and launching ephemeral.")
            try:
                await self._fast_boot_cleanup("fast boot disabled")
            except Exception:
                pass
        _fb_on = self.fast_boot_enabled and _provider_key == "runpod_pod"
        if self.fast_boot_enabled and _provider_key != "runpod_pod":
            logger.info("[PodManager] FAST BOOT skipped: it only applies to RunPod pods (provider is %s).", _provider_key)
        if _fb_on and self._fast_boot_volume:
            logger.info("[PodManager] FAST BOOT: REUSING the session network volume %s in DC %s for this pod — no new volume, no new fill (the volume is deleted only on the idle timeout / app close).",
                        self._fast_boot_volume.get("id"), self._fast_boot_dc)
        elif _fb_on:
            self._fast_boot_volume = None
            self._fast_boot_dc = ""
            try:
                _fbv = await self._ensure_fast_boot_volume(gpu_candidates, on_boot)
                self._fast_boot_volume = _fbv
                self._fast_boot_dc = str(_fbv.get("dc") or "") if _fbv else ""
                if _fbv:
                    logger.info("[PodManager] FAST BOOT: network volume %s ready in DC %s (size %s GB) — every pod this burst will mount it.",
                                _fbv.get("id"), self._fast_boot_dc, _fbv.get("size"))
                    self._fast_boot_filled = False
                    self._session_dc_rejection_recorded = False
                else:
                    logger.warning("[PodManager] FAST BOOT NOT ACTIVE for this launch: no network volume could be created — deploying a normal EPHEMERAL pod (full model download).")
                    if on_boot:
                        try:
                            await on_boot(1, "Fast Boot unavailable (no compatible data center) — normal ephemeral launch", "active")
                        except Exception:
                            pass
            except Exception as exc:
                logger.warning("[PodManager] FAST BOOT: could not create the network volume (%s) — deploying EPHEMERAL without a volume (normal boot speed).", exc)
                self._fast_boot_volume = None
                self._fast_boot_dc = ""
        # PARKED-POD PURPOSE (user decision 2026-12-21): every pod is labelled with what it was started for.
        # Any video job in the request makes it a "video" pod; the label travels with the pod into the parked pool.
        _req_purpose = "video" if any((_f or 0) > 0 for _f in (per_job_frames or [])) else "image"
        self._pod_purpose = _req_purpose
        logger.info("[PodManager] Pod purpose for this launch: %s (frames per job: %s).", _req_purpose, list(per_job_frames or []))
        _park_persist = (
            self.park_enabled
            and not self._fast_boot_volume
            and not self._is_training_pod
            and not bootstrap_override
            and _provider_key == "runpod_pod"
        )
        # WHOLE-PLAN DISK SIZING (2026-12-21, seen live 19:58: a 32 GB disk was sized for the image
        # models while the queued video job needed ~40 GB more): count EVERY distinct model of the
        # boot set, every per-job set (the whole plan/queue) and any already-queued models.
        # Computed BEFORE _try_resume_parked_pod and _create_ephemeral_template so both use
        # the sized-up disk_gb instead of the raw container_disk_gb.
        _disk_models: list[dict[str, Any]] = []
        _disk_seen: set[str] = set()
        _disk_sources = [list(models or [])] + [list(_s or []) for _s in (per_job_sets or [])] + [
            [dict(_q) for _q in (self.state.queued_models or []) if isinstance(_q, dict)]]
        for _src in _disk_sources:
            for _m in _src:
                if not isinstance(_m, dict):
                    continue
                _k = str(_m.get("filename") or _m.get("url") or "").strip().lower()
                if not _k or _k in _disk_seen:
                    continue
                _disk_seen.add(_k)
                _disk_models.append(_m)
        _sized = await asyncio.gather(
            *(self._model_download_size_mb(_m) for _m in _disk_models),
            return_exceptions=True,
        )
        total_model_mb = 0.0
        logger.info("[PodManager] Disk sizing: counting %d distinct model(s) across the boot set (%d), %d per-job set(s) and the queued models.",
                    len(_disk_models), len(models or []), len(per_job_sets or []))
        for _m, _mb in zip(_disk_models, _sized):
            if isinstance(_mb, BaseException):
                logger.warning("[PodManager] Disk sizing: size lookup failed for %s: %s",
                               _m.get("filename") or _m.get("url"), _mb)
                _mb = 0.0
            total_model_mb += float(_mb)
            _fname = _m.get("filename") or ""
            if not (_m.get("size_mb") or 0.0):
                logger.warning(
                    "[PodManager] Disk sizing: model '%s' has NO stored size_mb (type=%s) — HEADed/fallback size %.0f MB. "
                    "If the real file is larger, the pod disk will be too small (seen live 2026-08-31: 28.4 GB checkpoint).",
                    _fname, _m.get("type") or "?", _mb,
                )
        try:
            _pend = getattr(self, "_pending_sizes", None)
            if _pend:
                from backend.recipe_library import record_model_sizes
                record_model_sizes(_pend)
                self._pending_sizes = {}
        except Exception as _sz_exc:
            logger.info("[PodManager] Could not persist measured model sizes (%s) — sizes only, launch continues.", _sz_exc)
        baked_image_gb = 0.0
        if baked_image:
            try:
                from backend.image_builder import base_image_size_gb
                baked_image_gb = float(base_image_size_gb() or 0.0)
            except Exception as exc:
                logger.info("[PodManager] Could not determine the baked image size (%s).", exc)
            if baked_image_gb <= 0:
                baked_image_gb = 15.0
            logger.info(
                "[PodManager] Baked image %s occupies ~%.1f GB of the container disk — budgeting for it "
                "(the old formula only allowed 3 GB for the plain base image).",
                baked_image, baked_image_gb,
            )
        image_budget_gb = max(20.0, baked_image_gb + 12.0) if baked_image else 20.0
        total_model_mb = total_model_mb * 1.25
        logger.info("[PodManager] Disk sizing: expected total of all planned models (+25%% margin) = %.0f MB across %d model(s).", total_model_mb, len(_disk_models))
        min_disk_gb = int((image_budget_gb * 1024.0 + total_model_mb) / 1024.0) + 1
        disk_gb = max(container_disk_gb, min_disk_gb)
        if disk_gb != container_disk_gb:
            logger.info(
                "[PodManager] Disk sized up to %d GB (user asked %d GB) to fit %s + %.0f MB of queued model(s).",
                disk_gb, container_disk_gb,
                f"the baked image (~{baked_image_gb:.1f} GB + 12 GB headroom)" if baked_image else "ComfyUI + headroom (~20 GB)",
                total_model_mb,
            )
        self.state.disk_alloc_gb = float(disk_gb)

        # PARKED-POD RESUME: when park_enabled is True, no fast-boot volume is
        # active, and parked pods exist in the pool, rank and try resuming one
        # before creating a fresh pod.
        if _park_persist and self._parked_pods:
            try:
                _resumed_state = await self._try_resume_parked_pod(
                    models=models,
                    per_job_sets=per_job_sets,
                    per_job_resolutions=per_job_resolutions,
                    per_job_frames=per_job_frames,
                    min_vram_gb=min_vram_gb,
                    min_disk_gb=float(disk_gb),
                    on_boot=on_boot,
                    on_live_download=on_live_download,
                    purpose=_req_purpose,
                    stop_seq=_my_stop_seq,
                )
                if _resumed_state is not None:
                    return _resumed_state
            except RuntimeError:
                if not _superseded():
                    self._creating = False
                raise
            except Exception as _res_exc:
                logger.warning("[PodManager] Parked-pod resume flow failed (%s) — launching a fresh pod.", _res_exc)

        # Set the video flag BEFORE the bootstrap is generated: the bootstrap reads it to
        # decide whether to install SageAttention (it was previously set only later, so the
        # script saw a stale value from the previous launch).
        self._boot_is_video = any((_f or 0) > 0 for _f in (per_job_frames or []))
        logger.info("[PodManager] Video launch for this pod: %s (SageAttention %s).", self._boot_is_video, "will be installed" if self._boot_is_video else "skipped")

        try:
            if bootstrap_override:
                # LORA TRAINING (Stage 3, 2026-10-02): a training pod runs a
                # DIFFERENT startup script (the trainer install + run) instead
                # of the generation bootstrap. Everything else (deploy ladder,
                # template, env vars, termination) is identical, so the
                # $0-idle guarantee and the exit failsafe still own this pod.
                logger.info("[PodManager] Using a CUSTOM bootstrap script (%d bytes) — training pod.", len(bootstrap_override))
                bootstrap = bootstrap_override
            else:
                if _provider_key == "modal":
                    # MODAL IMAGE (2026-12-15): the Modal image already carries
                    # ComfyUI + every BAKED_CUSTOM_NODES pack, so tell the
                    # bootstrap to skip cloning them (models still download,
                    # onto the persistent Modal volume, only when missing).
                    from backend.image_builder import BAKED_CUSTOM_NODES as _BAKED_NODES
                    baked_manifest = {"models": [], "custom_nodes": list(_BAKED_NODES)}
                    logger.info("[PodManager] Modal: bootstrap skips the %d custom-node pack(s) already in the Modal image.", len(_BAKED_NODES))
                bootstrap = await self.generate_bootstrap_script(
                    models, custom_nodes,
                    baked_manifest=baked_manifest,
                    # Fast Boot volumes are RunPod-pod only; never for other providers.
                    fast_boot=bool(self._fast_boot_volume) and _provider_key == "runpod_pod",
                    park_persist=_park_persist,
                )
        except Exception:
            self._creating = False
            self.state.status = "error"
            raise
        # WHERE-TO-GENERATE (2026-12-15): a non-RunPod provider skips the RunPod
        # template + deploy ladder/race entirely and deploys through its own module.
        if _provider_key != "runpod_pod":
            _eff_min_vram = float(min_vram_gb or 0.0)
            if _eff_min_vram <= 0 and (models or per_job_sets):
                try:
                    await self._resolve_floor_sizes([models] + [s for s in (per_job_sets or []) if s])
                except Exception:
                    pass
                try:
                    from backend.agent_loop import _min_vram_for_job_sets, _min_vram_for_models
                    _eff_min_vram = (
                        _min_vram_for_job_sets(per_job_sets, resolutions=per_job_resolutions, frames_list=per_job_frames)
                        if per_job_sets
                        else _min_vram_for_models(models)
                    )
                    if _eff_min_vram > 0:
                        logger.info("[PodManager] Provider VRAM floor computed: %.0f GB required.", _eff_min_vram)
                except Exception as _vf_exc:
                    logger.debug("[PodManager] Could not compute provider VRAM floor (%s).", _vf_exc)
            _prov_media = "video" if any((_f or 0) > 0 for _f in (per_job_frames or [])) else "image"
            try:
                from backend.generation_queue import generation_queue as _gq
                _pending_q = sum(1 for _j in _gq.list_jobs(self.session_id) if _j.get("status") in ("pending", "preparing", "generating"))
            except Exception:
                _pending_q = 0
            _prov_qsize = max(1, len(per_job_sets or []), _pending_q, int(expected_queue_size or 0))
            return await self._create_on_provider(
                _provider_key, bootstrap, models, custom_nodes, container_disk_gb,
                _eff_min_vram, on_boot, on_live_download,
                preferred_gpu_id=str(gpu_id or ""),
                media=_prov_media,
                queue_size=_prov_qsize,
                strict_gpu=(fallback_strategy is None and bool(gpu_id)),
            )
        # CRITICAL (fix 2026-08-29, seen live): _create_ephemeral_template was
        # OUTSIDE the try/except that resets _creating. When the RunPod template
        # API failed or timed out, the exception propagated WITHOUT resetting
        # _creating, so every later pod start was refused with "creating=True"
        # (the run ag_e94270b612a1 hung at template creation, then the user's
        # manual starts were blocked). Wrap it so ANY failure resets the flag.
        try:
            template_id = await self._create_ephemeral_template(bootstrap, disk_gb, image_name=baked_image)
        except Exception as _tpl_exc:
            # RED LIGHT (2026-09-30): a template-creation failure used to leave
            # the "Creating launch template..." light YELLOW forever (the user
            # read it as "stuck"). Broadcast a FAILED stage 1 so the light
            # turns red with the reason, THEN re-raise so the agent/queue
            # error handling still runs unchanged.
            if on_boot:
                try:
                    await on_boot(1, f"Launch template FAILED: {_redact(str(_tpl_exc))[:180]}", "failed")
                except Exception as exc:
                    logger.warning("[PodManager] Boot-progress callback failed for the template-failure stage: %s", exc)
            self._creating = False
            self.state.status = "error"
            raise

        _template_held = _TEMPLATE_HELD.get(None)
        if _template_held is not None:
            _template_held.update(id=template_id, pods=_my_pods, before=set(self._all_pod_ids))

        blackwell_template_id: Optional[str] = None
        _blackwell_tpl_lock = asyncio.Lock()

        async def _template_id_for_gpu(gpu_id: str) -> str:
            nonlocal blackwell_template_id
            if baked_image is None and _torch_variant_for_gpu(gpu_id) == "cu13":
                async with _blackwell_tpl_lock:
                    if blackwell_template_id is None:
                        logger.info("[PodManager] Creating Blackwell CUDA 13 / PyTorch 2.9 template (%s) for GPU %s.", BLACKWELL_BASE_IMAGE, gpu_id)
                        blackwell_template_id = await self._create_ephemeral_template(bootstrap, disk_gb, image_name=BLACKWELL_BASE_IMAGE)
                return blackwell_template_id
            return template_id

        # Boot stage 1 of 4: the launch template now exists.
        if on_boot:
            try:
                await on_boot(1, "Launch template created", "done")
            except Exception as exc:
                logger.warning("[PodManager] Boot-progress callback failed for stage 1: %s", exc)

        # Build the ordered attempt list: the user's pick first, then the
        # cheapest alternatives that still meet the VRAM requirement.
        # The user's pick must carry its vram_gb (from the candidates) so the
        # VRAM floor below does not wrongly drop it (fix 2026-08-26).
        user_vram = next((c.get("vram_gb") or 0 for c in (gpu_candidates or []) if c.get("id") == gpu_id), 0)
        # PICK PRICED PER CLOUD (fix 2026-12-19, seen live in the harness): the pick used to carry ONLY the
        # dropdown's single price (the SECURE price), so its COMMUNITY option was priced at the Secure rate and
        # the price guard silently dropped it (RTX 3090 Community $0.22 was checked as $0.50 against a $0.45 cap).
        # Merge the catalog candidate so community_price / secure_price are both known.
        _pick_cat = next((c for c in (gpu_candidates or []) if c.get("id") == gpu_id), None) or {}
        attempts: list[dict[str, Any]] = [{**_pick_cat, "id": gpu_id, "label": gpu_label or _pick_cat.get("label") or gpu_id,
                                           "cost_per_hr": cost_per_hr, "vram_gb": user_vram}]
        if user_picked:
            logger.info("[PodManager] Your picked GPU '%s' is priced per cloud: Community $%.2f/hr, Secure $%.2f/hr (dropdown price $%.2f/hr).",
                        attempts[0]["label"], float(_pick_cat.get("community_price") or cost_per_hr or 0),
                        float(_pick_cat.get("secure_price") or cost_per_hr or 0), float(cost_per_hr or 0))
        else:
            logger.info("[PodManager] GPU selection is on Auto (no manual GPU pinned; top auto candidate '%s', Community $%.2f/hr, Secure $%.2f/hr).",
                        attempts[0]["label"], float(_pick_cat.get("community_price") or cost_per_hr or 0),
                        float(_pick_cat.get("secure_price") or cost_per_hr or 0))
        for cand in (gpu_candidates or []):
            if cand.get("id") and cand["id"] != gpu_id and all(c["id"] != cand["id"] for c in attempts):
                attempts.append(cand)
        # LEGACY v1 GPU FILTER (2026-11-21): REST v1's gpuTypeIds enum rejected
        # a few GraphQL catalog ids (kept on the v2 migration as a conservative
        # guard). This covers a user manually picking one of those ids, or a
        # stale catalog entry. The ladder tries every other GPU.
        _before = len(attempts)
        attempts = [a for a in attempts if a.get("id") not in REST_INVALID_GPU_IDS]
        if len(attempts) < _before:
            logger.warning(
                "[PodManager] Dropped %d GPU(s) the REST deploy API cannot accept (gpuTypeIds enum): %s",
                _before - len(attempts),
                sorted(REST_INVALID_GPU_IDS),
            )
        if not attempts:
            self._creating = False
            self.state.status = "error"
            raise RuntimeError(
                "The selected GPU's id is not accepted by RunPod's deploy API. "
                "Pick a different GPU."
            )
        logger.info("[PodManager] GPU attempt order: %s", [a["label"] for a in attempts])

        # Field names verified live against RunPod's REST API v2 (2026-11-21):
        # gpu {id, count}, cloud (SECURE|COMMUNITY), ports (ARRAY), env (DICT),
        # disk (int). The old GraphQL mutation podFindAndDeployOnDemand rejects
        # EVERY deploy with a bogus SUPPLY_CONSTRAINT (while the console deploys
        # fine via REST) — the REST route POST /v2/pods is the only working
        # deploy path. Tokens travel as pod env vars — NEVER inside the script
        # or logs.
        env_map: dict[str, str] = {}
        if HF_TOKEN:
            env_map["HF_TOKEN"] = HF_TOKEN
        if CIVITAI_API_KEY:
            env_map["CIVITAI_API_KEY"] = CIVITAI_API_KEY
        # FAST-BOOT (2026-11-29): tells the pod-side bootstrap to use the network
        # volume at /workspace (the pod itself decides fill vs. skip-setup from
        # the ready marker — robust against crashes and restarts).
        if self._fast_boot_volume:
            env_map["FAST_BOOT"] = "1"
        elif _park_persist:
            env_map["PARK_PERSIST"] = "1"
        try:
            from backend.gpu_preferences import (
                boot_failure_threshold_s as _thr_s,
                boot_failure_threshold_video_s as _thr_vid_s,
            )
            _env_boot_limit = _thr_vid_s() if getattr(self, "_boot_is_video", False) else _thr_s()
        except Exception:
            _env_boot_limit = 180.0
        env_map["BOOT_LIMIT_S"] = str(int(round(float(_env_boot_limit))))

        # Build ONE globally price-sorted option ladder across BOTH clouds
        # (user request, 2026-08): every (GPU, cloud) pair is ranked by its
        # own price, so a cheap Community option is tried before a pricier
        # Secure one regardless of GPU order. The user's manually-picked GPU
        # still goes first. Supply constraints are NORMAL: when one option
        # is sold out, the next cheapest is tried.
        CLOUD_ORDER = ["COMMUNITY", "SECURE"]

        def _pair_price(gpu: dict[str, Any], cloud: str) -> float:
            if cloud == "COMMUNITY":
                return gpu.get("community_price") or gpu.get("cost_per_hr") or 0.0
            return gpu.get("secure_price") or gpu.get("cost_per_hr") or 0.0

        # GPU PREFERENCES (user request 2026-09-24; favorites removed 2026-09-27):
        # the user's blacklist re-shapes the ladder. Blacklisted (GPU type,
        # cloud) pairs are REMOVED entirely (never attempted — the user marked
        # them repeatedly problematic). The rest are ordered by the measured GPU
        # performance score (backend/gpu_stats.py): PROVEN pairs first (highest
        # boot-success score), then UNTESTED pairs cheapest-first, then POOR
        # pairs last — price breaks ties. The user's manual pick still goes
        # first. The VRAM floor and the REST-enum filter above are UNCHANGED.
        try:
            from backend.gpu_preferences import blacklisted_pairs, pair_key as _pair_key
            _black_keys = blacklisted_pairs()
        except Exception as _gp_exc:  # never let prefs break a launch
            logger.warning("[PodManager] GPU preferences unavailable (%s) — launching with the plain price ladder.", _gp_exc)
            _black_keys = set()
        try:
            # WEDGE GUARD (fix 2026-09-24, seen live 13:18 run): an unexpected
            # error in this prefs/ladder-prep code used to escape WITHOUT
            # resetting the in-flight guard, leaving creating=True forever —
            # every later launch was then refused with "a pod is already
            # active or being created". Reset the guard and re-raise.
            if _black_keys:
                # MANUAL PICK ON A BLACKLISTED TYPE: refuse honestly (never
                # silently substitute another GPU — user mandate 2026-09-24).
                if user_picked and _pair_key(gpu_id, "COMMUNITY") in _black_keys and _pair_key(gpu_id, "SECURE") in _black_keys:
                    raise RuntimeError(
                        f"The GPU you picked ('{gpu_label}') is blacklisted on BOTH clouds. "
                        "Remove it from the blacklist (GPU panel) or pick a different GPU."
                    )
                # A GPU blacklisted on BOTH clouds is dropped from the general
                # ladder entirely; a partially-blacklisted GPU keeps its allowed
                # cloud (the pair filter below drops just the blocked one).
                _fully = {a["id"] for a in attempts if (not user_picked or a.get("id") != gpu_id)
                          and _pair_key(a["id"], "COMMUNITY") in _black_keys
                          and _pair_key(a["id"], "SECURE") in _black_keys}
                if _fully:
                    attempts = [a for a in attempts if a.get("id") not in _fully]
                    logger.warning(
                        "[PodManager] Blacklist: dropped %d GPU type(s) blacklisted on BOTH clouds (never attempted): %s",
                        len(_fully), sorted(_fully),
                    )

            def _allowed_clouds(g: dict[str, Any]) -> list[str]:
                raw_clouds = g.get("clouds")
                if raw_clouds:
                    return [c for c in raw_clouds if _pair_price(g, c) > 0]
                return list(CLOUD_ORDER)

            if user_picked:
                user_gpu = attempts[0]
                rest = attempts[1:]
                user_options = sorted(((user_gpu, c) for c in _allowed_clouds(user_gpu)), key=lambda p: _pair_price(*p))
                rest_options = sorted(((g, c) for g in rest for c in _allowed_clouds(g)), key=lambda p: _pair_price(*p))
            else:
                user_options = []
                rest_options = []
                options = sorted(((g, c) for g in attempts for c in _allowed_clouds(g)), key=lambda p: _pair_price(*p))
            # PERFORMANCE ORDER (2026-09-27): proven pairs first (highest
            # boot-success score), then untested pairs cheapest-first, then poor
            # pairs last; price breaks ties. The user's manual pick stays first.
            try:
                from backend.gpu_stats import (
                    rank_key as _rank_key, pair_score as _pair_score,
                    expected_session_seconds as _exp_sess, expected_cost_usd as _exp_cost,
                    corrected_score as _corr_score,
                )
                _rp_media = "video" if any((_f or 0) > 0 for _f in (per_job_frames or [])) else "image"
                try:
                    from backend.generation_queue import generation_queue as _gq_rp
                    _rp_pending_q = sum(1 for _j in _gq_rp.list_jobs(self.session_id) if _j.get("status") in ("pending", "preparing", "generating"))
                except Exception:
                    _rp_pending_q = 0
                _rp_qsize = max(1, len(per_job_sets or []), _rp_pending_q, int(expected_queue_size or 0))
                try:
                    from backend.gpu_preferences import explore_new_gpus as _explore_new_fn
                    _explore_new = bool(_explore_new_fn())
                except Exception:
                    _explore_new = False
                if _explore_new:
                    logger.info("[PodManager] Explore new/least-used GPUs ON: ranking by fewest prior runs first (media=%s).", _rp_media)

                def _fmt_option(g, c):
                    pr = _pair_price(g, c)
                    sc = _pair_score(g.get("id", ""), c)
                    exp = _exp_sess(g.get("id", ""), c, media=_rp_media, queue_size=_rp_qsize)
                    ec = _exp_cost(g.get("id", ""), c, pr, media=_rp_media, queue_size=_rp_qsize)
                    cs = _corr_score(g.get("id", ""), c, pr, media=_rp_media, queue_size=_rp_qsize)
                    return (
                        f"{g['label']} @{c} (rel {sc:.2f}, ${pr:.2f}/hr, "
                        f"est {exp['expected_s']:.0f}s/${ec:.4f}, corr {cs:.3f})"
                    )

                if user_picked:
                    rest_options = sorted(
                        rest_options,
                        key=lambda p: _rank_key(p[0].get("id", ""), p[1], _pair_price(*p), media=_rp_media, queue_size=_rp_qsize, explore_new_gpus=_explore_new),
                    )
                    try:
                        from backend.gpu_cooldowns import recent_failure_streak as _cd_streak
                        _demoted = [p for p in rest_options if _cd_streak(p[0].get("id", ""), p[1]) > 0]
                        if _demoted:
                            rest_options = [p for p in rest_options if _cd_streak(p[0].get("id", ""), p[1]) == 0] + _demoted
                            logger.info("[PodManager] Demoted %d recently failed GPU+cloud pair(s) to end of retry ladder: %s", len(_demoted), ", ".join(f"{g['label']} @{c}" for g, c in _demoted))
                    except Exception:
                        pass
                    logger.info(
                        "[PodManager] GPU performance order (after your manual pick): %s — then the rest.",
                        [_fmt_option(g, c) for g, c in rest_options[:6]] + (["..."] if len(rest_options) > 6 else []),
                    )
                else:
                    options = sorted(
                        options,
                        key=lambda p: _rank_key(p[0].get("id", ""), p[1], _pair_price(*p), media=_rp_media, queue_size=_rp_qsize, explore_new_gpus=_explore_new),
                    )
                    try:
                        from backend.gpu_cooldowns import recent_failure_streak as _cd_streak
                        _demoted = [p for p in options if _cd_streak(p[0].get("id", ""), p[1]) > 0]
                        if _demoted:
                            options = [p for p in options if _cd_streak(p[0].get("id", ""), p[1]) == 0] + _demoted
                            logger.info("[PodManager] Demoted %d recently failed GPU+cloud pair(s) to end of ladder: %s", len(_demoted), ", ".join(f"{g['label']} @{c}" for g, c in _demoted))
                    except Exception:
                        pass
                    logger.info(
                        "[PodManager] GPU performance order (auto — all pairs ranked by score): %s — then the rest.",
                        [_fmt_option(g, c) for g, c in options[:6]] + (["..."] if len(options) > 6 else []),
                    )
            except Exception as _gs_exc:  # never let the score break a launch
                logger.warning("[PodManager] GPU performance score unavailable (%s) — using the plain price ladder.", _gs_exc)
            if user_picked:
                options = user_options + rest_options
            # FAST-BOOT CLOUD RULE (2026-11-29): a network volume is SECURE-only
            # and pinned to one data center, so in fast-boot mode the ladder is
            # restricted to SECURE pairs (Community GPUs cannot mount a volume).
            # If no SECURE pair fits, the launch falls back to EPHEMERAL (the
            # full ladder below) rather than stranding the session.
            if self._fast_boot_volume:
                _fb_secure = [(g, c) for (g, c) in options if c == "SECURE"]
                if not _fb_secure:
                    logger.warning("[PodManager] FAST BOOT: no SECURE options in the ladder — deploying EPHEMERAL without the volume (normal boot speed).")
                    self._fast_boot_volume = None
                    self._fast_boot_dc = ""
                else:
                    options = _fb_secure
            # BLACKLISTED PAIR FILTER: each blacklisted (GPU, cloud) attempt is
            # dropped with a loud, countable log line.
            _kept: list[tuple[dict[str, Any], str]] = []
            _skipped_pairs: list[str] = []
            for _g, _c in options:
                if _pair_key(_g.get("id", ""), _c) in _black_keys:
                    _skipped_pairs.append(f"{_g['label']} @{_c}")
                else:
                    _kept.append((_g, _c))
            if _skipped_pairs:
                logger.warning(
                    "[PodManager] Blacklist: %d ladder option(s) skipped (user-blacklisted GPU+cloud pairs, never attempted): %s",
                    len(_skipped_pairs), ", ".join(_skipped_pairs),
                )
            options = _kept
            # The ephemeral fallback ladder keeps every NON-BLACKLISTED pair (both
            # clouds) so a stock-less Fast Boot DC can never strand the session.
            options_full = list(options)
            # COOLDOWN FILTER (user request 2026-09-24): pairs on an AUTOMATIC
            # boot-failure cooldown are skipped by the LADDER so the next GPU
            # in line gets tried and more data is gathered. The user's MANUAL
            # PICK (attempts[0]) ALWAYS BYPASSES the cooldown — explicit intent
            # wins; a loud warning is logged instead of blocking. Cooldowns are
            # temporary and never kill anything (backend/gpu_cooldowns.py).
            try:
                from backend.gpu_cooldowns import remaining_s as _cd_remaining
                _cd_options = [(g, c) for (g, c) in options if _cd_remaining(g.get("id", ""), c) > 0]
                if _cd_options:
                    options = [(g, c) for (g, c) in options if _cd_remaining(g.get("id", ""), c) <= 0]
                    logger.warning(
                        "[PodManager] Cooldown: %d ladder option(s) skipped (automatic boot-failure cooldown active): %s",
                        len(_cd_options), ", ".join(f"{g['label']} @{c} ({_cd_remaining(g.get('id', ''), c) / 60.0:.0f} min left)" for g, c in _cd_options),
                    )
                _user_cd = [c for c in CLOUD_ORDER if _cd_remaining(gpu_id, c) > 0]
                if _user_cd:
                    logger.warning(
                        "[PodManager] Your manual pick '%s' is on cooldown for %s — launching it ANYWAY (manual picks bypass cooldowns).",
                        gpu_label, ", ".join(_user_cd),
                    )
                if not options:
                    raise RuntimeError(
                        "Every GPU/cloud option is on an automatic boot-failure cooldown right now. "
                        "Wait for one to expire (⏳ chip in the GPU Reliability panel) or clear it manually."
                    )
            except RuntimeError:
                raise
            except Exception as _cd_ladder_exc:  # never let cooldowns break a launch
                logger.warning("[PodManager] Cooldown filter unavailable (%s) — launching with the unfiltered ladder.", _cd_ladder_exc)
            if not options:
                raise RuntimeError(
                    "Every GPU/cloud option is blacklisted right now. "
                    "Remove some GPUs from the blacklist (GPU panel) and try again."
                )
        except Exception as _ladder_exc:
            logger.error(
                "[PodManager] GPU preferences/ladder-prep FAILED — pod-state guard reset so the app can never wedge: %s",
                _redact(str(_ladder_exc)),
            )
            self._creating = False
            self.state.status = "error"
            raise
        # PRICE GUARD (user mandate 2026-11-24; split image/video 2026-11-28): read
        # the persisted cap for THIS launch's medium and drop every ladder option
        # above it. A video launch uses the video cap, an image launch the image
        # cap. A launch that needs a pricier card STOPS with a plain reason
        # instead of silently overspending.
        _is_video_launch = any((_f or 0) > 0 for _f in (per_job_frames or []))
        # Remember the medium so the boot-failure watchdog can use the VIDEO limit (2026-12-20).
        self._boot_is_video = bool(_is_video_launch)
        try:
            from backend.gpu_preferences import max_price_hr as _max_price_pref
            _price_cap = float(_max_price_pref("video" if _is_video_launch else "image") or 0.0)
        except Exception as _pg_exc:  # never let the setting break a launch
            logger.warning("[PodManager] Price guard unavailable (%s) - launching with no cap.", _pg_exc)
            _price_cap = 0.0
        if _price_cap > 0:
            _allowed: list[tuple[dict[str, Any], str]] = []
            _too_pricey: list[str] = []
            for _g, _c in options:
                _opt_price = _pair_price(_g, _c)
                if _opt_price <= _price_cap + 1e-9:
                    _allowed.append((_g, _c))
                else:
                    _too_pricey.append(f"{_g['label']} @{_c}=${_opt_price:.2f}/hr")
            if _too_pricey:
                logger.warning(
                    "[PodManager] Price guard (%s): %d option(s) cost more than your $%.2f/hr cap and were NOT attempted: %s",
                    "video" if _is_video_launch else "image", len(_too_pricey), _price_cap, ", ".join(_too_pricey[:12]),
                )
                if any(_g.get("id") == gpu_id and _pair_price(_g, _c) > _price_cap + 1e-9 for _g, _c in options):
                    logger.warning(
                        "[PodManager] Price guard: the GPU '%s' you have selected costs more than your $%.2f/hr cap, so it will NOT be attempted. Raise the cap in the GPU panel or pick a cheaper GPU.",
                        gpu_label, _price_cap,
                    )
            if not _allowed:
                _cheapest_rejected = min((_pair_price(g, c) for g, c in options), default=0.0)
                _msg = (
                    f"No GPU at or below your ${_price_cap:.2f}/hr cap can run these models right now "
                    f"(the cheapest fitting GPU costs ${_cheapest_rejected:.2f}/hr). "
                    "Raise the cap in the GPU panel or try again later."
                )
                self._creating = False
                self.state.status = "error"
                self.state.error = _msg
                logger.error("[PodManager] Price guard: launch REFUSED - %s", _msg)
                raise RuntimeError(_msg)
            options = _allowed



        # VRAM FLOOR (fix 2026-08-26, seen live): the ladder used to walk
        # cheapest-first across ALL GPUs with NO VRAM check. When the user's
        # pick (24 GB) was sold out, it fell to an 8 GB RTX 3070 — which cannot
        # hold the 12.8 GB Krea-2 diffusion model. The pod became unresponsive
        # and the user saw nothing for 5+ minutes. Compute the minimum VRAM
        # needed from the queued model sizes and SKIP any GPU below it.
        #
        # DYNAMIC (user request 2026-08-27): the VRAM estimate now uses the
        # model's REAL file size (size_mb, sent by the frontend from Civitai /
        # the recipe library) when available, so a small SD1.5 checkpoint picks
        # the cheapest small GPU instead of demanding 40 GB. Only when a size
        # is unknown do we fall back to a conservative per-type default.
        #
        # CONCURRENT-LOAD FLOOR (user request 2026-08-27, revised 2026-08-27):
        # the VRAM floor must cover only the models that are loaded into VRAM
        # AT THE SAME TIME during a generation — the diffusion model/checkpoint
        # + text encoder + VAE. LoRAs, upscale models, controlnet and embeddings
        # are small and are swapped in/out one at a time, so they do NOT all sit
        # in VRAM at once. Summing EVERY queued model (the earlier SUM-ALL rule)
        # over-sized the floor: the Krea-2 recipe's ~24 GB of files forced a
        # 48 GB card even though only ~19 GB loads at once, roughly doubling the
        # hourly cost for no benefit. The DISK (pantry) still holds every file;
        # only the GPU (countertop) needs the concurrent-load number.
        # PER-JOB VRAM FLOOR (user mandate 2026-09-21): the generation queue
        # runs jobs ONE AT A TIME and each job loads only ITS OWN model set
        # into VRAM at once. Sizing the GPU for the SUM of every queued model
        # over-sized it (seen live 2026-09-21 11:47: a 3-image plan summed 3
        # diffusion models -> 47 GB + 25 GB resolution bump = 72 GB floor ->
        # 96 GB+ machines, while each image only needs ~22 GB). When the
        # caller knows the per-job model sets (generation queue / agent plan),
        # size for the LARGEST SINGLE JOB's concurrent load. Fall back to the
        # global-queue sum when no job sets are known (manual single launches).
        # REAL SIZES BEFORE THE FLOOR (fix 2026-11-23, seen live): the floor
        # used per-type defaults when a model had no stored size_mb — the
        # 26 GB H3 text encoder was estimated at 5 GB, the floor said 24 GB,
        # and a 48 GB pod OOM'd. HEAD every concurrent-load model first so the
        # floor sees the actual file sizes (cached by _model_download_size_mb).
        try:
            await self._resolve_floor_sizes([models] + [s for s in (per_job_sets or []) if s])
        except Exception as _rs_exc:
            logger.warning("[PodManager] Floor size resolution failed (%s) — using stored/per-type sizes.", _rs_exc)
        if models or min_vram_gb > 0:
            if models and per_job_sets:
                # PER-JOB RESOLUTIONS (user decision 2026-10-01): when the
                # caller knows each job's chosen (width, height), the floor for
                # that job is computed from ITS canvas — a portrait or larger
                # canvas gets the VRAM it actually needs. PER-JOB FRAMES
                # (2026-11-23): a video job's frame count enters the same floor.
                _res_list = per_job_resolutions or []
                _fr_list = per_job_frames or []
                _live_sets = [s for s in per_job_sets if s]
                floors = [
                    _vram_floor_for_set(
                        s,
                        resolution=(_res_list[i] if i < len(_res_list) else None),
                        frames=(_fr_list[i] if i < len(_fr_list) else None),
                    )
                    for i, s in enumerate(_live_sets)
                ]
                try:
                    for _ji, _js in enumerate(_live_sets):
                        _jf = _fr_list[_ji] if _ji < len(_fr_list) else None
                        _core_j = [m for m in _js if isinstance(m, dict) and (m.get("type") or "").lower() in ("diffusion_models", "checkpoints", "text_encoders", "vae")]
                        logger.info(
                            "[PodManager] VRAM floor job %d/%d (%s, floor %.1f GB): the set holds %d core model(s): %s",
                            _ji + 1, len(_live_sets), ("video, %d frames" % int(_jf)) if int(_jf or 0) > 0 else "image",
                            floors[_ji][0], len(_core_j),
                            "; ".join("%s (%s, %.1f GB)" % (m.get("filename") or m.get("name") or "?", (m.get("type") or "?"),
                                                           float(m.get("size_mb") or 0.0) / 1024.0) for m in _core_j) or "none",
                        )
                except Exception as _jl_exc:
                    logger.info("[PodManager] Per-job floor model listing skipped (%s).", _jl_exc)
                floors = [f for f in floors if f[0] > 0]
                if floors:
                    min_vram, concurrent, _bump = max(floors, key=lambda f: f[0])
                    logger.info(
                        "[PodManager] Per-job VRAM floor: %d queued job(s) -> the LARGEST single job needs >= %.0f GB (the legacy whole-queue sum, not a real job, would have been %.0f GB).",
                        len(per_job_sets), min_vram, _vram_floor_for_set(models, _legacy_sum=True)[0] or 0.0,
                    )
                else:
                    min_vram, concurrent, _bump = _vram_floor_for_set(models)
            elif models:
                min_vram, concurrent, _bump = _vram_floor_for_set(models)
            else:
                # TRAINING (user request 2026-11-26): training passes no models,
                # so there is no model-derived floor — the explicit min_vram_gb
                # below is the entire floor.
                min_vram, concurrent, _bump = 0.0, 0.0, 0.0
            # EXPLICIT VRAM FLOOR (user request 2026-11-26): a caller that knows
            # its own VRAM need (LoRA training: the 12B trainer needs >= 24 GB)
            # raises the floor directly, so the pod auto-picks the cheapest
            # reliable card that fits — the same ladder a generation uses.
            if min_vram_gb and min_vram_gb > 0:
                min_vram = max(min_vram, float(min_vram_gb))
            # USER-PICK-TOO-SMALL WARNING (user mandate 2026-09-20): when the
            # user manually picked a GPU below the resolution-aware floor, say so
            # clearly — the pick will be dropped (never silently downgraded) and
            # the ladder will use a bigger card or fail with a clear message.
            if user_vram > 0 and user_vram < min_vram:
                logger.warning(
                    "[PodManager] The user-selected GPU has %.0f GB VRAM but the queued models at the default resolution need >= %.0f GB — the pick is too small and will be skipped (the ladder will use a bigger card).",
                    user_vram, min_vram,
                )
            # FALLBACK STRATEGY (fix 2026-08-27, seen live): the ladder used to
            # fall back to the cheapest way that merely met the VRAM floor.
            # When the user's 48 GB A40 was sold out, it deployed a 24 GB RTX
            # 3090 — silently downgrading the user's explicit choice. The user
            # now chooses the strategy when a GPU is sold out:
            #   "same_grade"  -> keep GPUs with >= the selected GPU's VRAM
            #                    (never downgrade; min = max(floor, user_vram)).
            #   "cheapest_fit"-> the cheapest GPU that can run the models
            #                    (may go below the pick, but never below what
            #                    the models need; min = floor).
            #   None (not yet chosen) -> only the user's own pick is tried; if
            #                    it is sold out, PodSoldOutError is raised so the
            #                    frontend can ask the user which strategy to use.
            # user_vram is the selected GPU's VRAM (0 if the pick carried no
            # vram_gb, in which case the floor alone applies either way).
            if fallback_strategy == "same_grade":
                min_vram = max(min_vram, user_vram)
            elif fallback_strategy is None:
                # Not yet chosen: restrict the ladder to the user's own pick so
                # a sold-out pick surfaces as PodSoldOutError (not a silent
                # downgrade). The user's pick is attempts[0] (gpu_id).
                options = [(g, c) for (g, c) in options if g.get("id") == gpu_id]
                if not options:
                    # STRICT PICK FILTERED OUT (fix 2026-12-19, seen live): the price guard or the blacklist had
                    # already removed every option of the picked GPU, so strict mode left nothing. Refuse plainly
                    # and clear the in-flight state (it used to stay "creating" forever with no message).
                    _msg = (f"Your picked GPU '{gpu_label}' cannot be used with 'Use ONLY my picked GPU' on: every option "
                            "for it is above your price cap or blacklisted. Raise the cap, un-blacklist it, pick another GPU, "
                            "or turn the switch off.")
                    self._creating = False
                    self.state.status = "error"
                    self.state.error = _msg
                    logger.error("[PodManager] Strict GPU: launch REFUSED - %s", _msg)
                    raise RuntimeError(_msg)
            before = len(options)
            _max_avail = max(((g.get("vram_gb") or 0) for g, _ in options), default=0.0)
            options = [(g, c) for (g, c) in options if (g.get("vram_gb") or 0) >= min_vram]
            dropped = before - len(options)
            if not options and min_vram > 0:
                # LOUD REFUSAL BEFORE ANY SPEND (user mandate 2026-11-23): a
                # job that needs more VRAM than the biggest available GPU is a
                # GUARANTEED OOM — refuse now instead of deploying a doomed pod.
                # Clear the in-flight state first (fix 2026-12-19): this was the one refusal that left
                # status "creating" behind, so the screen showed a pod being created that never came.
                self._creating = False
                self.state.status = "error"
                logger.error("[PodManager] VRAM floor: launch REFUSED - no option has >= %.0f GB VRAM (largest left: %.0f GB).", min_vram, _max_avail)
                raise RuntimeError(
                    "Launch refused: the largest job needs %.0f GB of GPU memory; the chosen GPU has %.0f GB "
                    "(video jobs count frames, so a long/high-res clip can need far more than an image). "
                    "Shorten the clip, lower the resolution, or use a bigger GPU." % (min_vram, _max_avail)
                )
            if dropped:
                logger.warning(
                    "[PodManager] VRAM floor: %d GPU/cloud option(s) dropped (need >= %.0f GB VRAM for the queued models; %.1f GB loads at once; user's pick was %.0f GB). "
                    "This prevents deploying a model to a GPU too small to run it (seen live: 12.8 GB model on an 8 GB GPU) and never downgrades the user's selection.",
                    dropped, min_vram, concurrent, user_vram,
                )
        # DYNAMIC DISK SIZING (user request 2026-08-27): the pod's container
        # disk must hold ComfyUI itself (~3 GB) PLUS every queued model file.
        # A fixed 30 GB is wasteful for a small SD1.5 pod and too small for a
        # big multi-model set. Compute the minimum disk from the real model
        # sizes (size_mb when known, else a HEAD of the URL, else a conservative
        # per-type default) and use the LARGER of the user's requested disk or
        # this minimum. The user's manual disk input still wins when it is
        # bigger.
        #
        # FIX (2026-08-31, seen live): the old code used ONLY the stored
        # size_mb or a per-type fallback — a 28.4 GB checkpoint with no stored
        # size got 13 GB, so the pod launched with 30 GB disk and ran out of
        # space mid-boot. Now the shared _model_download_size_mb() HEADs the
        # URL (pre-resolved + auth headers) when size_mb is missing, so the
        # disk is sized to the REAL file.
        # PARALLEL SIZING (fix 2026-09-22, seen live): these HEADs used to run
        # one at a time (~1-4 s each) and the SAME sizes were then HEADed AGAIN
        # for the boot budget — ~24 s of pre-launch work in the 10:27 run. The
        # size cache makes the second pass free; gather() makes this pass cost
        # the slowest single HEAD instead of the sum.
        # WHOLE-PLAN DISK SIZING (2026-12-21, seen live 19:58: a 32 GB disk was sized for the image
        # models while the queued video job needed ~40 GB more): count EVERY distinct model of the
        # boot set, every per-job set (the whole plan/queue) and any already-queued models.
        # Disk sizing (disk_gb, self.state.disk_alloc_gb) was already computed above
        # before _try_resume_parked_pod and _create_ephemeral_template.
        total_attempts = len(options)
        logger.info("[PodManager] Option ladder (performance order, VRAM floor applied): %s",
                    [f"{g['label']} @{c}=${_pair_price(g, c):.2f}" for g, c in options[:8]] + (["..."] if len(options) > 8 else []))
        # Mods_to_make.md line 5 (2026-09-28): record the EXACT launch attempt
        # order (the ladder the app iterates) for the generation card's GPU button.
        try:
            self._last_launch_order = [
                {"label": g.get("label") or g.get("id"), "cloud": c,
                 "price": round(_pair_price(g, c), 2), "vram_gb": g.get("vram_gb")}
                for g, c in options
            ]
            self._shared.last_launch_order = self._last_launch_order
        except Exception as _lo_exc:
            logger.info("[PodManager] Could not record the launch attempt order (%s).", _lo_exc)
        last_error = "unknown error"
        # CAPACITY RETRY (user mandate 2026-11-24): see CAPACITY_RETRY_S above.
        _retry_deadline = time.time() + CAPACITY_RETRY_S
        _pending_options = list(options)

        def _option_score(g: dict[str, Any], c: str) -> float:
            try:
                from backend.gpu_stats import pair_score as _ps
                return float(_ps(g.get("id", ""), c))
            except Exception:
                return 0.0

        # ===== PARALLEL LAUNCH RACE (user mandate 2026-11-27) =====
        # Fire the deploy to the TOP FEW ranked GPUs AT ONCE and keep the
        # CHEAPEST one whose deploy is ACCEPTED (a pod id came back) within the
        # observation window; terminate every other accepted pod immediately so
        # only ONE pod ever proceeds into the boot steps. "Accepted" is a weak
        # signal on purpose (the user's decision): a pod that is accepted but
        # later fails to boot is handled by the existing boot timeout + GPU
        # score, exactly like a single-pod launch, and the losers are NEVER
        # recorded as boot failures. Disabled for training pods (their own
        # manager) and when the ladder holds only ONE option (a manual pick with
        # no fallback chosen — the pick is respected).
        _race_winner: Optional[tuple[dict[str, Any], str, str, float, str]] = None
        # Why each candidate that did NOT accept was dropped (relayed to the
        # in-app log — report "GPU race table", 2026-11-27).
        _race_reasons: dict[tuple[str, str], str] = {}
        # BATCH RACE (user report 2026-11-28, "Failed GPU Race"): race the ladder
        # in batches of RACE_MAX_PODS, walking DOWN the score-ordered list (batch 1
        # = ranks 1-5, batch 2 = ranks 6-10, …). A batch with no acceptance is
        # followed by the NEXT batch; a full sweep with no acceptance restarts from
        # the top and keeps sweeping until RACE_RETRY_S elapses. This replaces the
        # old one-shot race + sequential one-at-a-time fallback: for a normal
        # generation the ONLY way a pod is started is the race. Disabled for
        # training pods, the bootstrap-override path, and a single-option manual
        # pick (the pick is respected, unchanged).
        _race_enabled = (not self._is_training_pod) and not bootstrap_override and len(options) >= 2

        _race_held: dict[tuple[str, str], int] = {}   # (gpu id, cloud) -> spending reservation

        async def _race_take(_sweep: list) -> tuple[list, list]:
            """The next batch in the existing order, only as many as the spending limit has room
            for. Returns (batch, candidates still to try in this sweep)."""
            await self._spend_refresh()
            gate, app_rate = pod_managers.shared.spend, pod_managers.app_spend_rate()
            room_before = gate.room(app_rate)
            batch: list = []
            later: list = []
            for _g, _c in _sweep:
                price = _pair_price(_g, _c)
                got = gate.reserve(price, app_rate) if len(batch) < RACE_MAX_PODS else None
                if got is not None:
                    _race_held[(_g["id"], _c)] = got
                    batch.append((_g, _c))
                elif price <= room_before + 1e-9:
                    later.append((_g, _c))   # fits on its own: next batch
                else:
                    logger.info("[PodManager] RACE: %s @%s not tried - needs $%.2f/h, room under the spending limit is $%.2f/h.",
                                _g["label"], _c, price, max(0.0, room_before))
            return batch, later

        async def _race_batch(_race_candidates: list[tuple[dict[str, Any], str]]) -> Optional[tuple[dict[str, Any], str, str, float, str]]:
            """Race ONE batch of candidates at once; return the cheapest accepted
            winner (terminating every other accepted pod), or None if none accept."""
            nonlocal _race_winner
            # Keep the requested-pod list as STRUCTURED rows so the DASHBOARD APP
            # LOG can render it as a table (report "GPU Race Logging",
            # 2026-11-27): backend logger lines never reach the in-app log box,
            # so the list is relayed on the boot-stage event (at RACE TIME, not
            # late in the boot) and the frontend draws a small table.
            # THE CANDIDATES ARE ALREADY SORTED BY CORRECTED SCORE (pair_sort_key
            # in gpu_stats — score minus the cost-weight times effective price);
            # each row carries that SAME value so the in-app race table shows
            # exactly why each GPU was attempted (user report 2026-11-28, "GPU
            # race selection").
            if _cancel_why():
                for _g, _c in _race_candidates:
                    pod_managers.shared.spend.release(_race_held.pop((_g["id"], _c), None))
                return None
            self._race_batches_run += 1
            from backend.gpu_stats import corrected_score as _race_corr
            _race_m = "video" if any((_f or 0) > 0 for _f in (per_job_frames or [])) else "image"
            _race_q = max(1, len(per_job_sets or []))
            self._race_candidates_log = [
                {
                    "name": str(g.get("label") or g.get("id") or "").split(" · ")[0],
                    "vram_gb": int(g.get("vram_gb") or 0),
                    "cloud": c,
                    "price": round(_pair_price(g, c), 2),
                    "corrected": round(
                        _race_corr(g.get("id", ""), c, _pair_price(g, c), media=_race_m, queue_size=_race_q),
                        3,
                    ),
                }
                for g, c in _race_candidates
            ]
            logger.info(
                "[PodManager] PARALLEL LAUNCH RACE: firing ALL %d deploy request(s) at once: %s",
                len(_race_candidates),
                [f"{r['name']} {r['vram_gb']}GB @{r['cloud']} ${r['price']:.2f}/hr" for r in self._race_candidates_log],
            )
            if on_boot:
                try:
                    await on_boot(1, f"Racing {len(_race_candidates)} GPUs — keeping the highest-scoring that accepts…", "active", {"race_candidates": self._race_candidates_log})
                except Exception as exc:
                    logger.warning("[PodManager] Boot-progress callback failed for the race stage: %s", exc)

            async def _race_attempt(gpu: dict[str, Any], cloud_type: str) -> Optional[tuple[dict[str, Any], str, str, float, str]]:
                try:
                    return await _race_request(gpu, cloud_type)
                finally:
                    # Refused, or accepted and now in background_rates: the reservation is done.
                    pod_managers.shared.spend.release(_race_held.pop((gpu["id"], cloud_type), None))

            async def _race_request(gpu: dict[str, Any], cloud_type: str) -> Optional[tuple[dict[str, Any], str, str, float, str]]:
                try:
                    leg_template_id = await _template_id_for_gpu(str(gpu.get("id") or ""))
                    _body = {
                        "name": (f"comfy-parked-{int(time.time())}-{gpu['id'][:8]}" if _park_persist else f"comfy-race-{int(time.time() * 1000)}-{gpu['id'][:8]}"),
                        "templateId": leg_template_id,
                        "gpu": {"id": gpu["id"], "count": 1, "minCudaVersion": _min_cuda_version_for_gpu(str(gpu.get("id") or ""))},
                        "cloud": "SECURE" if self._fast_boot_volume else cloud_type,
                        "disk": disk_gb,
                        "ports": [f"{COMFYUI_PORT}/http", f"{STATUS_PORT}/http"],
                        # PER-GPU-FAMILY STACK (2026-11-29): each candidate
                        # carries the torch variant for ITS OWN GPU, so a
                        # Blackwell winner boots with cu13 and an Ada winner
                        # with cu128 — the env travels with the pod.
                        "env": {**env_map, "TORCH_VARIANT": _torch_variant_for_gpu(str(gpu.get("id") or ""))},
                        "startJupyter": False,
                    }
                    # FAST-BOOT (2026-11-29): pin the pod to the volume's data
                    # center and mount the session network volume at /workspace
                    # (verified against api.runpod.io/v2/openapi.json 2026-11-29).
                    if self._fast_boot_volume:
                        _body["dataCenterIds"] = [self._fast_boot_dc]
                        _body["mounts"] = {"network": [{"volumeId": self._fast_boot_volume.get("id"), "path": "/workspace"}]}
                    elif _park_persist:
                        _body["mounts"] = {"persistent": {"size": max(10, int(disk_gb)), "path": "/workspace"}}
                    if self._stopping() or _cancel_why():
                        return None
                    with self._inflight():
                        async with httpx.AsyncClient(timeout=RACE_REQUEST_TIMEOUT_S) as client:
                            resp = await client.post(f"{REST_URL}/pods", json=_sanitize_payload(_body), headers={"Authorization": f"Bearer {RUNPOD_API_KEY}"})
                            if resp.status_code in (400, 422) and ("mincudaversion" in resp.text.lower() or "allowedcudaversions" in resp.text.lower()):
                                logger.warning("[PodManager] RACE: RunPod rejected gpu.minCudaVersion (%s) — retrying without it.", _redact(resp.text[:200]))
                                _body_fallback = {**_body, "gpu": {k: v for k, v in _body["gpu"].items() if k != "minCudaVersion"}}
                                resp = await client.post(f"{REST_URL}/pods", json=_sanitize_payload(_body_fallback), headers={"Authorization": f"Bearer {RUNPOD_API_KEY}"})
                        if resp.status_code >= 400:
                            logger.info("[PodManager] RACE: %s @%s rejected (HTTP %d): %s", gpu["label"], cloud_type, resp.status_code, _redact(resp.text[:300]))
                            _race_reasons[(gpu["label"], cloud_type)] = f"rejected by RunPod (HTTP {resp.status_code})"
                            self._record_dc_rejected(gpu, cloud_type)
                            return None
                        pod = resp.json()
                        pid = pod.get("id")
                        if not pid:
                            logger.warning("[PodManager] RACE: %s @%s returned no pod id — ignoring.", gpu["label"], cloud_type)
                            _race_reasons[(gpu["label"], cloud_type)] = "no pod id returned"
                            self._record_dc_rejected(gpu, cloud_type)
                            return None
                        # REGISTER IMMEDIATELY so the exit failsafe owns this pod from
                        # the instant it exists — no orphan can survive a crash.
                        self._all_pod_ids.add(pid)
                        _my_pods.add(pid)
                        _SESSION_POD_IDS.add(pid)
                        cost = pod.get("cost") if isinstance(pod.get("cost"), (int, float)) else gpu.get("cost_per_hr", 0)
                        proxy = f"https://{pid}-{COMFYUI_PORT}.proxy.runpod.net"
                        # Billing from now on; stays in the sum until it is the session pod, parked or deleted.
                        pod_managers.shared.background_rates[pid] = float(cost or 0) or _pair_price(gpu, cloud_type)
                        if self._stopping() or _cancel_why():
                            # The reply arrived after a stop: delete it at once.
                            logger.warning("[PodManager] RACE: pod %s was accepted after the launch was stopped (%s) — deleting it now.", pid, _cancel_why() or "app stopping all pods")
                            if await self._delete_one_pod(pid):
                                self._all_pod_ids.discard(pid)
                            return None
                        logger.info("[PodManager] RACE: %s @%s ACCEPTED — pod id %s ($%.4f/hr).", gpu["label"], cloud_type, pid, float(cost or 0))
                        return (gpu, cloud_type, pid, float(cost or 0), proxy, time.time())
                except Exception as exc:
                    if isinstance(exc, httpx.TransportError) and not isinstance(exc, httpx.ConnectError):
                        _note_unsure_deploy()   # RunPod may have made the pod without replying
                    logger.warning("[PodManager] RACE: %s @%s deploy call failed: %s", gpu["label"], cloud_type, exc)
                    _race_reasons[(gpu["label"], cloud_type)] = f"deploy call failed ({exc})"
                    self._record_dc_rejected(gpu, cloud_type)
                    return None

            _race_results = await asyncio.gather(*[_race_attempt(g, c) for g, c in _race_candidates], return_exceptions=True)
            _accepted = [r for r in _race_results if isinstance(r, tuple) and r]
            if _accepted and _cancel_why():
                # Cancelled while this batch was in flight: every pod it created must go ($0 idle).
                logger.warning("[PodManager] RACE: cancelled (%s) while a batch was in flight — terminating the %d pod(s) it just created.",
                               _cancel_why(), len(_accepted))
                await asyncio.gather(*[self._delete_one_pod(a[2]) for a in _accepted], return_exceptions=True)
                for a in _accepted:
                    self._all_pod_ids.discard(a[2])
                _accepted = []
            if _accepted:
                # HIGHEST-SCORE WINS (user report 2026-11-28, "GPU race selection"):
                # the race already WAITS for every deploy (asyncio.gather, one
                # 10 s window each) and returns them in score order, so the FIRST
                # accepted is the highest-scoring pod that took the race — never
                # the one that merely answered first, and never the cheapest.
                from backend.gpu_preferences import explore_new_gpus as _race_explore_fn
                from backend.gpu_stats import load as _race_load_stats, prior_runs_for_media as _race_prior_runs, rank_key as _race_rk
                _race_explore = _race_explore_fn()
                if _race_explore:
                    _race_stats = _race_load_stats()
                    _accepted.sort(key=lambda a: (
                        _race_prior_runs(a[0].get("id", ""), a[1], _race_m, _race_stats),
                        -_race_corr(a[0].get("id", ""), a[1], a[3], media=_race_m, queue_size=_race_q),
                    ))
                else:
                    _accepted.sort(key=lambda a: _race_rk(a[0].get("id", ""), a[1], a[3], media=_race_m, queue_size=_race_q))
                _race_winner = _accepted[0]
                _losers = _accepted[1:]
                _win_corr = _race_corr(_race_winner[0].get("id", ""), _race_winner[1], _race_winner[3], media=_race_m, queue_size=_race_q)
                if _race_explore:
                    _win_runs = _race_prior_runs(_race_winner[0].get("id", ""), _race_winner[1], _race_m, _race_stats)
                    logger.info(
                        "[PodManager] RACE: %d of %d accepted. KEEPING the least-used (explore mode): %s @%s ($%.2f/hr, prior_runs=%d, corr=%.3f). Terminating %d loser(s) immediately.",
                        len(_accepted), len(_race_candidates), _race_winner[0]["label"], _race_winner[1], _race_winner[3], _win_runs, _win_corr, len(_losers),
                    )
                else:
                    logger.info(
                        "[PodManager] RACE: %d of %d accepted. KEEPING the highest-scoring: %s @%s ($%.2f/hr, corr %.3f). Terminating %d loser(s) immediately.",
                        len(_accepted), len(_race_candidates), _race_winner[0]["label"], _race_winner[1], _race_winner[3], _win_corr, len(_losers),
                    )
                if _losers:
                    # WASTED-SPEND RECORDING (user decision 2026-11-29): every
                    # accepted loser billed from its acceptance until termination.
                    # Compute it, log it, and persist it so the cost of firing ALL
                    # candidates at once is measurable (not guessed).
                    _now = time.time()
                    _waste = 0.0
                    _longest = 0.0
                    # LOSERS KEPT (user decisions 2026-12-21/22): with parking ON and the setting "park_race_losers"
                    # ON, EVERY accepted loser keeps booting in the background and is parked if ComfyUI is ready
                    # within the window (120 s), else deleted. With the setting OFF all losers are deleted (old behaviour).
                    _keep_ups: list = []
                    _can_keep = (self.park_enabled and not self._is_training_pod and not self._fast_boot_volume
                                 and not self._shutting_down and not _cancel_why())
                    logger.info("[PodManager] RACE: decided - %d loser(s); park_enabled=%s, park_race_losers=%s, can_keep=%s.",
                                len(_losers), self.park_enabled, self.park_race_losers, _can_keep)
                    if _can_keep and self.park_race_losers:
                        for _keep_up in _losers:
                            _keep_ups.append(_keep_up)
                            from backend.gpu_preferences import boot_failure_threshold_s, boot_failure_threshold_video_s
                            _ru_limit_s = float(boot_failure_threshold_video_s() if _req_purpose == "video" else boot_failure_threshold_s())
                            logger.info("[PodManager] RACE: parking is ON - keeping loser %s @%s (pod %s) to boot in the background; it is parked if ComfyUI is ready within %.0f s, else terminated.",
                                        _keep_up[0]["label"], _keep_up[1], _keep_up[2], _ru_limit_s)
                            self._runner_up_tasks[_keep_up[2]] = self._task(self._runner_up_boot_and_park(
                                _keep_up, disk_gb=disk_gb, models_list=[
                                    str(m.get("filename") or (m.get("url") or "").rsplit("/", 1)[-1]).strip() for m in (models or [])],
                                template_id=(blackwell_template_id if (baked_image is None and _torch_variant_for_gpu(str(_keep_up[0].get("id") or "")) == "cu13" and blackwell_template_id) else template_id), purpose=_req_purpose))
                    _losers = [l for l in _losers if not any(l is k for k in _keep_ups)]
                    for _l in _losers:
                        _secs = max(0.0, _now - float(_l[5] if len(_l) > 5 else _now))
                        _longest = max(_longest, _secs)
                        _waste += float(_l[3] or 0.0) * (_secs / 3600.0)
                    await asyncio.gather(*[self._delete_one_pod(l[2]) for l in _losers], return_exceptions=True)
                    for _l in _losers:
                        self._all_pod_ids.discard(_l[2])
                    logger.info("[PodManager] RACE: %d loser pod(s) terminated and de-registered (they are NEVER counted as boot failures).", len(_losers))
                    logger.warning("[PodManager] RACE COST: %d loser pod(s) billed for up to %.0f s before termination — estimated WASTED spend $%.4f (recorded).", len(_losers), _longest, _waste)
                    try:
                        from backend import dc_stats
                        dc_stats.record_race_waste(_waste, len(_losers), _longest)
                    except Exception as _rw_exc:
                        logger.info("[DcStats] race-waste record failed (%s) — stats only.", _rw_exc)
            elif _cancel_why():
                logger.info("[PodManager] RACE: batch of %d — none accepted; the race was stopped by %s, not racing another batch.", len(_race_candidates), _cancel_why())
            else:
                logger.warning("[PodManager] RACE: batch of %d — none accepted. Racing the next batch of GPUs.", len(_race_candidates))

            if _superseded():
                return None   # the race table belongs to the newer launch

            # GPU RACE RESULT RELAY (user report 2026-11-27, "GPU race table"):
            # report WHICH pod won and why every other candidate did not, so the
            # in-app log shows the full outcome beside the requested list. Rows
            # line up with _race_candidates (same order as the gather results).
            _race_results_log = []
            for _ri, (_rg, _rc) in enumerate(_race_candidates):
                _rrow = dict(self._race_candidates_log[_ri])
                _rres = _race_results[_ri] if _ri < len(_race_results) else None
                if isinstance(_rres, tuple) and _rres:
                    if _race_winner is not None and _rres[2] == _race_winner[2]:
                        _rrow["outcome"] = "SELECTED — highest-scoring pod that accepted"
                    else:
                        _rrow["outcome"] = "not selected — a higher-scoring pod accepted"
                else:
                    _rrow["outcome"] = "not selected — " + _race_reasons.get((_rg["label"], _rc), "did not accept")
                _race_results_log.append(_rrow)
            if on_boot:
                try:
                    await on_boot(
                        1,
                        f"Race complete — kept {(_race_winner[0]['label'] if _race_winner else 'none')}",
                        "active",
                        {"race_results": _race_results_log},
                    )
                except Exception as exc:
                    logger.warning("[PodManager] Race-results callback failed: %s", exc)
            return _race_winner

        if _race_enabled:
            # BATCH RACE (user decision 2026-11-30: return to the proven batch
            # race, sized at RACE_MAX_PODS = 8). Each batch fires the next 8
            # candidates in score order; a batch with no acceptance walks DOWN
            # the ladder, and a completed sweep cycles back to the top until the
            # RACE_RETRY_S window closes (Fast Boot keeps its per-DC cycle
            # bound so a DC hop still happens). 8 is the account's concurrent-GPU
            # allowance, so no batch can hit the 409 cap.
            _spend_blocked = False   # the last batch could not be filled: no room left
            _spend_need = 0.0
            _fb_hop_dcs: list[str] = []
            _fb_hop_tried: list[str] = []
            if self._fast_boot_volume:
                _fb_hop_dcs = list(await self._rank_fast_boot_dcs(gpu_candidates))
                _fb_hop_tried = [self._fast_boot_dc] if self._fast_boot_dc else []
            while True:
                if _cancel_why():
                    _race_winner = None
                    break
                if self._shutting_down:
                    logger.warning("[PodManager] FAST BOOT: shutdown began during the race — stopping the DC-hop loop WITHOUT creating another volume.")
                    _race_winner = None
                    break
                _race_deadline = time.time() + RACE_RETRY_S
                _fb_batches = 0
                _fb_max_batches = FAST_BOOT_DC_CYCLES * max(
                    1, (len(options) + RACE_MAX_PODS - 1) // max(1, RACE_MAX_PODS)
                )
                while _race_winner is None and not _cancel_why() and (
                    _fb_batches < _fb_max_batches
                    if self._fast_boot_volume
                    else time.time() < _race_deadline
                ):
                    _sweep = list(options)
                    while _sweep:
                        if _race_winner is not None or _cancel_why():
                            break
                        if self._fast_boot_volume and _fb_batches >= _fb_max_batches:
                            break
                        if not self._fast_boot_volume and time.time() >= _race_deadline:
                            break
                        from backend.gpu_preferences import explore_new_gpus as _exp_fn
                        if _exp_fn() and _sweep:
                            from backend.gpu_stats import load as _exp_load, prior_runs_for_media as _exp_runs
                            _exp_stats = _exp_load()
                            _exp_media = _rp_media or "image"
                            _min_runs = min(_exp_runs(g.get("id", ""), c, _exp_media, _exp_stats) for g, c in _sweep)
                            _tier = [(g, c) for g, c in _sweep if _exp_runs(g.get("id", ""), c, _exp_media, _exp_stats) == _min_runs]
                            _rest = [(g, c) for g, c in _sweep if _exp_runs(g.get("id", ""), c, _exp_media, _exp_stats) != _min_runs]
                            _batch, _tier_rem = await _race_take(_tier)
                            _sweep = _tier_rem + _rest
                            if _rest:
                                logger.info(
                                    "[PodManager] Explore mode: racing %d GPU(s) in least-used tier (prior_runs=%d); %d more-used GPU(s) held back as fallback.",
                                    len(_batch), _min_runs, len(_rest),
                                )
                        else:
                            _batch, _sweep = await _race_take(_sweep)
                        _spend_blocked = False
                        if not _batch:
                            if _cancel_why():
                                break
                            _spend_need = min(_pair_price(g, c) for g, c in options)
                            _gate = pod_managers.shared.spend
                            if _spend_need > _gate.room(pod_managers.app_spend_rate()) + 1e-9:
                                if not _gate.in_flight():
                                    await self._spend_refused(_spend_need, on_boot)
                                _spend_blocked = True   # held by launches in flight: keep retrying
                            break
                        try:
                            _race_winner = await _race_batch(_batch)
                        finally:
                            # Normally released per request; a batch that ends early must not keep the room.
                            for _g, _c in _batch:
                                pod_managers.shared.spend.release(_race_held.pop((_g["id"], _c), None))
                        _fb_batches += 1
                    if _race_winner is None and not _cancel_why() and (_spend_blocked or (not self._fast_boot_volume and time.time() < _race_deadline)):
                        if _spend_blocked and time.time() >= _race_deadline:
                            await self._spend_refused(_spend_need, on_boot)
                        # interruptible 2 s pause: a cancel ends it within 0.2 s
                        for _ in range(10):
                            if _cancel_why():
                                break
                            await asyncio.sleep(0.2)
                if _race_winner is not None or _cancel_why():
                    break
                if _spend_blocked:
                    await self._spend_refused(_spend_need, on_boot)
                if not self._fast_boot_volume:
                    last_error = "all GPUs within the price cap rejected across every batch"
                    logger.warning("[PodManager] RACE: all %d candidate(s) within the price cap were rejected across %d batch(es) — none accepted.", len(options), _fb_batches)
                    break
                last_error = "all GPUs in the selected data center rejected in the one race"
                try:
                    from backend import dc_stats
                    dc_stats.record_exhausted(self._fast_boot_dc)
                except Exception as _fb_exc:
                    logger.info("[DcStats] exhausted record failed (%s) — stats only.", _fb_exc)
                logger.warning("[PodManager] FAST BOOT: DC %s rejected ALL %d candidate GPU(s) in one race — deleting its volume and trying the next data center.", self._fast_boot_dc, len(options))
                _stale_vol = self._fast_boot_volume
                self._fast_boot_volume = None
                self._fast_boot_dc = ""
                self._fast_boot_filled = False
                self._session_dc_rejection_recorded = False
                if _stale_vol:
                    # KEEP THE CACHE (fix 2026-11-29, seen live): deleting it here
                    # threw away an already-downloaded ~21 GB volume, so the next DC
                    # re-downloaded everything. Retire it (per DC) and REUSE it if a
                    # later attempt returns here; session cleanup deletes them all.
                    _ret_dc = str(_stale_vol.get("dc") or "")
                    self._fast_boot_retired[_ret_dc] = _stale_vol
                    logger.info("[PodManager] FAST BOOT: keeping volume %s in %s for reuse (NOT deleted — it may hold downloaded models).",
                                _stale_vol.get("id"), _ret_dc)
                # REFRESH STOCK ON EVERY HOP (user decision 2026-11-29): stock
                # moves second-by-second, so re-read the catalog before choosing
                # the next DC (this also drops any DC that just went to NONE).
                self._live_dc_avail_ts = 0.0
                try:
                    _fb_hop_dcs = list(await self._rank_fast_boot_dcs(gpu_candidates))
                except Exception as _fb_exc:
                    logger.info("[PodManager] FAST BOOT: hop re-rank failed (%s) — continuing with the previous list.", _fb_exc)
                _next_vol = None
                while _fb_hop_dcs:
                    if self._shutting_down:
                        logger.warning("[PodManager] FAST BOOT: shutdown began during the hop — no NEW volume will be created.")
                        _next_vol = None
                        break
                    _cand = _fb_hop_dcs.pop(0)
                    if _cand in _fb_hop_tried:
                        continue
                    _fb_hop_tried.append(_cand)
                    _kept = self._fast_boot_retired.pop(_cand, None)
                    if _kept:
                        _next_vol = _kept
                        logger.info("[PodManager] FAST BOOT: reusing the kept volume %s in %s for this attempt.", _kept.get("id"), _cand)
                        break
                    _next_vol = await self._create_volume(
                        f"{FAST_BOOT_VOLUME_PREFIX}{int(time.time())}", FAST_BOOT_VOLUME_GB, _cand)
                    if _next_vol:
                        break
                if _next_vol:
                    self._fast_boot_volume = _next_vol
                    self._fast_boot_dc = str(_next_vol.get("dc") or "")
                    # CLOSE RACE (2026-11-29): a volume created in the tiny
                    # window after terminate-all's cleanup ran is in NEITHER map
                    # — nothing would ever delete it. If shutdown began while we
                    # were creating it, delete it IMMEDIATELY.
                    if self._shutting_down:
                        logger.warning("[PodManager] FAST BOOT: shutdown began while creating volume %s in %s — deleting it at once.", _next_vol.get("id"), self._fast_boot_dc)
                        await self._delete_volume(str(_next_vol.get("id") or ""))
                        self._fast_boot_volume = None
                        self._fast_boot_dc = ""
                        _race_winner = None
                        break
                    logger.warning("[PodManager] FAST BOOT: hopping to DC %s with a fresh volume — ONE race there.", self._fast_boot_dc)
                    continue
                logger.warning("[PodManager] FAST BOOT: EVERY candidate data center failed — falling back to an EPHEMERAL pod (no volume) via the full ladder. Fast Boot stays ON for the next generation.")
                _race_enabled = False
                _pending_options = list(options_full)
                break

        if _superseded():
            # Stopped, and a newer launch is under way: delete only what this launch created.
            _why = _cancel_why()
            _left = [pid for pid in _my_pods if pid in self._all_pod_ids]
            _res = await asyncio.gather(*[self._delete_one_pod(pid) for pid in _left], return_exceptions=True)
            for pid, ok in zip(_left, _res):
                if ok is True:
                    self._all_pod_ids.discard(pid)
            logger.warning("[PodManager] Old GPU race (stopped by %s) ended; the newer launch is left alone.", _why)
            raise RuntimeError(f"GPU race stopped by {_why}")
        if _cancel_why():
            # STOPPED BY THE USER / SHUTDOWN: leave nothing behind, then abort this launch.
            _why = _cancel_why()
            _left = [pid for pid in list(self._all_pod_ids) if pid != (self.state.pod_id or "")]
            if _left:
                await asyncio.gather(*[self._delete_one_pod(pid) for pid in _left], return_exceptions=True)
                for pid in _left:
                    self._all_pod_ids.discard(pid)
            logger.warning(
                "[PodManager] GPU race stopped by %s after %d batch(es) — no pod left running (verified: %d stray pod(s) deleted, %d pod id(s) still tracked).",
                _why, self._race_batches_run, len(_left), len(self._all_pod_ids),
            )
            self._creating = False
            self.state.status = "offline"
            self.state.error = f"GPU race stopped by {_why}"
            raise RuntimeError(f"GPU race stopped by {_why}")

        attempt_idx = 0
        _spend_deadline = 0.0
        while _pending_options and _race_winner is None and not _race_enabled:
            if _cancel_why():
                _why2 = _cancel_why()
                logger.warning("[PodManager] GPU launch stopped by %s before attempt %d — no pod left running (%d pod id(s) tracked).", _why2, attempt_idx + 1, len(self._all_pod_ids))
                if not _superseded():
                    self._creating = False
                    self.state.status = "offline"
                raise RuntimeError(f"GPU race stopped by {_why2}")
            gpu, cloud_type = _pending_options.pop(0)
            # SPENDING LIMIT: hold room before this attempt; a dearer card is skipped, cheaper ones still tried.
            _spend_done()
            _price = _pair_price(gpu, cloud_type)
            await self._spend_refresh()
            if _cancel_why():
                _pending_options.insert(0, (gpu, cloud_type))
                continue   # the check at the top ends the launch
            if not _spend_take(_price):
                _gate = pod_managers.shared.spend
                _room = _gate.room(pod_managers.app_spend_rate())
                if any(_pair_price(g, c) <= _room + 1e-9 for g, c in _pending_options):
                    logger.info("[PodManager] %s @%s not tried - needs $%.2f/h, room under the spending limit is $%.2f/h.",
                                gpu["label"], cloud_type, _price, max(0.0, _room))
                    continue
                _spend_deadline = _spend_deadline or time.time() + RACE_RETRY_S
                if not _gate.in_flight() or time.time() >= _spend_deadline:
                    await self._spend_refused(min(_pair_price(g, c) for g, c in [(gpu, cloud_type), *_pending_options]), on_boot)
                _pending_options.insert(0, (gpu, cloud_type))
                await asyncio.sleep(2.0)
                continue
            attempt_idx += 1
            # LADDER PROGRESS (fix 2026-09-28, Mods_to_make.md line 3): the boot
            # light used to sit on "Launch template created" for the WHOLE
            # ladder, so a run walking many sold-out options looked FROZEN ("it
            # just gets stuck at Launch template created"). Tell the dashboard
            # which option is being tried right now. VISIBILITY ONLY — it does
            # NOT change which GPUs are tried or their order (AGENTS.md 5a).
            if on_boot:
                try:
                    await on_boot(
                        1,
                        f"Trying {gpu['label']} @ {cloud_type} (attempt {attempt_idx} of {total_attempts})",
                        "active",
                    )
                except Exception as exc:
                    logger.warning("[PodManager] Boot-progress callback failed for a ladder attempt: %s", exc)
            # v2 CreatePodRequest (verified against api.runpod.io/v2/openapi.json
            # 2026-11-21): {name (required), templateId, cloud (SECURE|COMMUNITY
            # enum), gpu: {id, count}, disk, ports ("port/protocol"), env (dict),
            # startJupyter}. v2 has NO volumeInGb / supportPublicIp fields and
            # REJECTS unknown fields with 422 — the ephemeral guarantee is
            # simply "omit mounts" (no persistent storage). gpu.id takes the
            # catalog id strings (same as the GraphQL gpuTypes catalog).
            leg_template_id = await _template_id_for_gpu(str(gpu.get("id") or ""))
            body = {
                "name": (f"comfy-parked-{int(time.time())}" if _park_persist else f"comfy-ephemeral-{int(time.time())}"),
                "templateId": leg_template_id,
                "gpu": {"id": gpu["id"], "count": 1, "minCudaVersion": _min_cuda_version_for_gpu(str(gpu.get("id") or ""))},
                "cloud": "SECURE" if self._fast_boot_volume else cloud_type,
                "disk": disk_gb,
                "ports": [f"{COMFYUI_PORT}/http", f"{STATUS_PORT}/http"],
                "env": {**env_map, "TORCH_VARIANT": _torch_variant_for_gpu(str(gpu.get("id") or ""))},
                "startJupyter": False,
            }
            # FAST-BOOT (2026-11-29): pin to the volume's data center + mount the
            # session network volume at /workspace (verified against the live
            # api.runpod.io/v2/openapi.json 2026-11-29).
            if self._fast_boot_volume:
                body["dataCenterIds"] = [self._fast_boot_dc]
                body["mounts"] = {"network": [{"volumeId": self._fast_boot_volume.get("id"), "path": "/workspace"}]}
            elif _park_persist:
                body["mounts"] = {"persistent": {"size": max(10, int(disk_gb)), "path": "/workspace"}}
            logger.info("[PodManager] Deploy attempt %d/%d: cloud=%s, gpu=%s ($%.2f/hr for this cloud), disk=%d GB, %d model(s), %d custom node(s), volume=0 GB (ephemeral), %d env var(s).",
                        attempt_idx, total_attempts, cloud_type, gpu["label"], _pair_price(gpu, cloud_type), disk_gb, len(models), len(custom_nodes), len(env_map))
            logger.info("[PodManager] Calling RunPod API (machine-to-machine): deploying pod via REST at %s/pods — this is an app-to-API call, not a web page.", REST_URL)
            # CONCURRENT-ADD MERGE (fix 2026-09-24, seen live 23:41 run): each
            # deploy attempt used to REPLACE the whole state, wiping every model
            # queued during the deploy ladder (the log showed the queue
            # fluctuating 2->3->2->2->3 exactly at each attempt). Merge instead;
            # boot_models stays the captured bootstrap set.
            attempt_merged = _merge_model_sets(models, self.state.queued_models)
            if len(attempt_merged) > len(models):
                logger.info(
                    "[PodManager] %d model(s) were queued WHILE the pod was deploying — merged into the pod's queue (they live-download after boot): %s",
                    len(attempt_merged) - len(models),
                    [m.get("filename") for m in attempt_merged[len(models):]],
                )
            self.state = PodState(
                status="creating",
                gpu_label=gpu["label"],
                cost_per_hr=gpu.get("cost_per_hr", 0),
                created_at=time.time(),
                last_activity=time.time(),
                template_id=leg_template_id,
                queued_models=attempt_merged,
                boot_models=list(models),
                disk_alloc_gb=float(disk_gb),
                parkable=_park_persist,
            )
            try:
                # session 67: same defensive _sanitize as the templates-API above (httpx json= has no default hook).
                if self._stopping():
                    raise _LaunchStopped(STOPPING_MSG)
                if _cancel_why():   # stopped during the progress callback
                    raise _LaunchStopped(f"GPU race stopped by {_cancel_why()}")
                with self._inflight():
                    async with httpx.AsyncClient(timeout=30.0) as client:
                        resp = await client.post(f"{REST_URL}/pods", json=_sanitize_payload(body), headers={"Authorization": f"Bearer {RUNPOD_API_KEY}"})
                        if resp.status_code in (400, 422) and ("mincudaversion" in resp.text.lower() or "allowedcudaversions" in resp.text.lower()):
                            logger.warning("[PodManager] RunPod rejected gpu.minCudaVersion (%s) — retrying without it.", _redact(resp.text[:200]))
                            _body_fallback = {**body, "gpu": {k: v for k, v in body["gpu"].items() if k != "minCudaVersion"}}
                            resp = await client.post(f"{REST_URL}/pods", json=_sanitize_payload(_body_fallback), headers={"Authorization": f"Bearer {RUNPOD_API_KEY}"})
                    if _cancel_why() and not self._stopping():
                        # Stop was pressed while RunPod was answering: delete what it made.
                        _late = resp.json() if resp.status_code < 400 else {}
                        _lid = _late.get("id")
                        if _lid:
                            logger.warning("[PodManager] Pod %s was created after the launch was stopped (%s) — deleting it now.", _lid, _cancel_why())
                            self._all_pod_ids.add(_lid)
                            _SESSION_POD_IDS.add(_lid)
                            # counted under the spending limit until the delete is confirmed
                            pod_managers.shared.background_rates[_lid] = float(_late.get("cost") or 0) or _price
                            if await self._delete_one_pod(_lid):
                                self._all_pod_ids.discard(_lid)
                        raise _LaunchStopped(f"GPU race stopped by {_cancel_why()}")
                    if resp.status_code >= 400:
                        # FULL ERROR CAPTURE (fix 2026-09-01, seen live 08:50 run):
                        # the old [:300] truncation cut off RunPod's "problems" detail
                        # ("At /pods/properties...") that names the exact invalid
                        # field, so a schema rejection was undiagnosable. Capture up
                        # to 2000 chars (redacted) so the failing field is visible.
                        raise RuntimeError(f"HTTP {resp.status_code}: {_redact(resp.text[:2000])}")
                pod = resp.json()
                if self._stopping():
                    # The reply arrived after stop-everything began: delete it at once.
                    logger.warning("[PodManager] Pod %s was created after the app began stopping all pods — deleting it now.", pod["id"])
                    self._all_pod_ids.add(pod["id"])
                    _SESSION_POD_IDS.add(pod["id"])
                    with self._inflight():
                        if await self._delete_one_pod(pod["id"]):
                            self._all_pod_ids.discard(pod["id"])
                    raise _LaunchStopped(STOPPING_MSG)
                self.state.pod_id = pod["id"]
                self._all_pod_ids.add(pod["id"])
                _SESSION_POD_IDS.add(pod["id"])
                self.state.cost_per_hr = pod.get("cost") if isinstance(pod.get("cost"), (int, float)) else gpu.get("cost_per_hr", 0)
                self.state.proxy_base_url = f"https://{pod['id']}-{COMFYUI_PORT}.proxy.runpod.net"
                self.state.status = "starting"
                _spend_done()
                # GPU STATS ATTRIBUTION (2026-09-24): remember WHICH GPU type +
                # cloud actually won so later events (boot, stalls, generation
                # results) attribute to the right reliability row.
                self.state.gpu_id = gpu.get("id", "")
                self.state.cloud_type = cloud_type
                self.state.parkable = _park_persist
                self._current_pod_models = []
                self.record_pod_models([
                    str(m.get("filename") or (m.get("url") or "").rsplit("/", 1)[-1]).strip()
                    for m in models
                ])
                try:
                    from backend.gpu_stats import record_launch
                    record_launch(gpu.get("id", ""), cloud_type, gpu.get("label", ""))
                except Exception as _gs_exc:
                    logger.info("[PodManager] GPU stats launch record failed (%s) — stats only, launch continues.", _gs_exc)
                # FAST-BOOT DC TRACKING (2026-11-29): the FIRST pod of a burst is
                # the FILL pod (it pays the one-time ~21 GB setup); every later
                # pod mounts the ready volume (~30-60 s).
                if self._boot_clock is not None:
                    self._boot_clock.attach(pod["id"], time.time())
                self._session_pod_count += 1
                self._record_dc_accepted(gpu, cloud_type)
                logger.info("[PodManager] Pod created on attempt %d: cloud=%s, gpu=%s, id=%s, actual cost $%.4f/hr, ComfyUI will be at %s (session pods so far: %d).",
                            attempt_idx, cloud_type, gpu["label"], pod["id"], self.state.cost_per_hr, self.state.proxy_base_url, len(self._all_pod_ids))
                # POD-SIDE LOG ARCHIVE (2026-09-01, user mandate): once a pod is
                # created, start a background poller that copies every pod-side
                # log (bootstrap / ComfyUI / aria2c / GPU / disk listing) into
                # dist/pod_logs/<pod_id>/<timestamp>/ so a postmortem is
                # possible even after the pod is terminated (RunPod pods are
                # 100% ephemeral — AGENTS.md §4). See backend/pod_logs_archive.py.
                try:
                    from backend.pod_logs_archive import start as _archive_start
                    _archive_start(self.state.pod_id)
                except Exception as exc:
                    logger.warning("[PodManager] Could not start pod-side log archive for pod %s: %s (archiving disabled; rest of the app is unaffected).", self.state.pod_id, exc)
                last_error = ""
                break
            except _LaunchStopped:
                if not _superseded():
                    self._creating = False
                    self.state.status = "offline"
                raise
            except RuntimeError as exc:
                _spend_done()
                if _cancel_why():
                    _pending_options.insert(0, (gpu, cloud_type))
                    continue   # the check at the top ends the launch
                last_error = str(exc)
                self.state.status = "error"
                self.state.error = _redact(last_error)
                self._record_dc_rejected(gpu, cloud_type)
                if _is_capacity_error(last_error):
                    # CAPACITY RETRY (user mandate 2026-11-24): a PROVEN GPU
                    # that is momentarily sold out keeps its place at the head
                    # of the ladder for a short window instead of forcing an
                    # expensive card.
                    _opt_score = _option_score(gpu, cloud_type)
                    if _opt_score >= CAPACITY_RETRY_MIN_SCORE and time.time() < _retry_deadline:
                        logger.info(
                            "[PodManager] %s @%s is a PROVEN GPU (score %.2f) that is only sold out right now - "
                            "retrying the same option in %.0f s (%.0f s of cheap-tier retry left) instead of escalating to a pricier card.",
                            gpu["label"], cloud_type, _opt_score, CAPACITY_RETRY_PAUSE_S,
                            max(0.0, _retry_deadline - time.time()),
                        )
                        _pending_options.insert(0, (gpu, cloud_type))
                        await asyncio.sleep(CAPACITY_RETRY_PAUSE_S)
                        continue
                    # Log RunPod's RAW rejection so "sold out" claims are always
                    # verifiable from the log alone (user request, 2026-08).
                    logger.warning("[PodManager] Attempt %d/%d rejected (%s cloud, %s). RunPod said: %s — trying the next option.",
                                   attempt_idx, total_attempts, cloud_type, gpu["label"], _redact(last_error))
                    continue
                if "HTTP 400" in last_error:
                    # SCHEMA REJECTION (fix 2026-09-01, seen live 08:50 run):
                    # RunPod rejected the deploy body (e.g. a bad gpu.id).
                    # The enum filter above should prevent this, but if a NEW
                    # invalid GPU id appears, SKIP it and try the next option
                    # instead of killing the whole ladder. The full error is
                    # logged so the invalid field is diagnosable.
                    logger.warning(
                        "[PodManager] Attempt %d/%d REJECTED by schema (%s cloud, %s). RunPod said: %s — skipping this GPU and trying the next option.",
                        attempt_idx, total_attempts, cloud_type, gpu["label"], _redact(last_error),
                    )
                    continue
                # TRANSIENT RUNPOD ERRORS (fix 2026-09-13, seen live 15:14 run):
                # RunPod's generic "Something went wrong. Please try again later
                # or contact support." (HTTP 500) is a TRANSIENT server error —
                # the same class as "no instances". Aborting the whole ladder on
                # it left the user with a failed launch even though 56 more
                # options were available. Treat any HTTP 5xx / "try again later"
                # as "try the next option" too; only genuinely fatal errors
                # (auth, invalid key, local network) abort.
                if (
                    "HTTP 500" in last_error or "HTTP 502" in last_error or "HTTP 503" in last_error
                    or "Something went wrong" in last_error or "try again later" in last_error
                    or "temporarily" in last_error.lower()
                ):
                    logger.warning(
                        "[PodManager] Attempt %d/%d hit a TRANSIENT RunPod error (%s cloud, %s). RunPod said: %s — trying the next option.",
                        attempt_idx, total_attempts, cloud_type, gpu["label"], _redact(last_error),
                    )
                    continue
                logger.error("[PodManager] Pod creation FAILED on attempt %d: %s", attempt_idx, _redact(last_error))
                self._creating = False
                raise RuntimeError(_redact(last_error))
            except Exception as exc:
                if isinstance(exc, httpx.TransportError) and not isinstance(exc, httpx.ConnectError):
                    _note_unsure_deploy()
                if _cancel_why():
                    logger.warning("[PodManager] Deploy call failed after the launch was stopped (%s) — check the RunPod console if a pod appears.", _redact(str(exc)))
                    _pending_options.insert(0, (gpu, cloud_type))
                    continue
                self.state.status = "error"
                self.state.error = _redact(str(exc))
                logger.error("[PodManager] Pod creation FAILED on attempt %d: %s", attempt_idx, _redact(str(exc)))
                self._creating = False
                raise

        if _race_winner is not None:
            # RACE WON (user mandate 2026-11-27): the cheapest ACCEPTED pod of
            # the race becomes the ONE session pod; the losers are already
            # terminated. Record it exactly like a normal single-pod success.
            _wgpu, _wcloud, _wpid, _wcost, _wproxy, _waccepted_ts = _race_winner
            _winner_merged = _merge_model_sets(models, self.state.queued_models)
            _w_template_id = (
                blackwell_template_id
                if (baked_image is None and _torch_variant_for_gpu(str(_wgpu.get("id") or "")) == "cu13" and blackwell_template_id)
                else template_id
            )
            self.state = PodState(
                status="starting",
                gpu_label=_wgpu["label"],
                cost_per_hr=_wcost,
                created_at=time.time(),
                last_activity=time.time(),
                template_id=_w_template_id,
                queued_models=_winner_merged,
                boot_models=list(models),
                disk_alloc_gb=float(disk_gb),
                parkable=_park_persist,
            )
            self.state.pod_id = _wpid
            pod_managers.shared.background_rates.pop(_wpid, None)   # counted through the session state now
            if self._boot_clock is not None:
                self._boot_clock.attach(_wpid, time.time(), _waccepted_ts)
            self.state.proxy_base_url = _wproxy
            self.state.gpu_id = _wgpu.get("id", "")
            self.state.cloud_type = _wcloud
            self._current_pod_models = []
            self.record_pod_models([
                str(m.get("filename") or (m.get("url") or "").rsplit("/", 1)[-1]).strip()
                for m in models
            ])
            try:
                from backend.gpu_stats import record_launch
                record_launch(_wgpu.get("id", ""), _wcloud, _wgpu.get("label", ""))
            except Exception as _gs_exc:
                logger.info("[PodManager] GPU stats launch record failed (%s) — stats only, launch continues.", _gs_exc)
            # FAST-BOOT DC TRACKING (2026-11-29): same fill-vs-skip accounting as
            # the sequential success path, for the race winner.
            self._session_pod_count += 1
            self._record_dc_accepted(_wgpu, _wcloud)
            try:
                from backend.pod_logs_archive import start as _archive_start
                _archive_start(_wpid)
            except Exception as exc:
                logger.warning("[PodManager] Could not start pod-side log archive for pod %s: %s (archiving disabled; rest of the app is unaffected).", _wpid, exc)
            logger.info("[PodManager] RACE WINNER is now the session pod: %s @%s id=%s at %s.", _wgpu["label"], _wcloud, _wpid, _wproxy)
            if on_boot:
                try:
                    await on_boot(1, f"{_wgpu['label']} @ {_wcloud} accepted (highest-scoring of the race) — booting", "active")
                except Exception as exc:
                    logger.warning("[PodManager] Boot-progress callback failed for the race-winner stage: %s", exc)
            # Clear last_error so the post-loop "all attempts exhausted" branch
            # does NOT fire — the race succeeded.
            last_error = ""

        if last_error:
            # If the user hasn't chosen a fallback strategy yet, the ladder was
            # restricted to their own pick. A sold-out pick must surface as
            # PodSoldOutError so the frontend can ASK the user which strategy to
            # use (fix 2026-08-27) — never silently downgrade.
            if fallback_strategy is None:
                self.state.status = "error"
                self.state.error = f"Selected GPU '{gpu_label}' is sold out right now."
                logger.warning("[PodManager] Selected GPU '%s' is sold out — asking the user which fallback strategy to use. Raw last error: %s", gpu_label, _redact(last_error))
                # FAILED BOOT STAGE (fix 2026-09-28): mark the launch light red
                # instead of leaving it on "Launch template created" forever.
                if on_boot:
                    try:
                        await on_boot(1, f"{gpu_label}: sold out (no capacity)", "failed")
                    except Exception as exc:
                        logger.warning("[PodManager] Boot-progress callback failed for the sold-out stage: %s", exc)
                # Reset the in-flight guard so the follow-up request (with the
                # user's chosen fallback strategy) is NOT refused as a
                # "concurrent create" (fix 2026-08-27, seen live: the second
                # request was blocked with creating=True, so the chosen GPU was
                # never deployed).
                self._creating = False
                raise PodSoldOutError(gpu_label)
            friendly = (
                f"None of the {total_attempts} GPU/cloud option(s) had capacity "
                "right now. This is normal at busy times — try again in a few "
                "minutes, or pick a different GPU tier."
            )
            self.state.status = "error"
            self.state.error = friendly
            logger.warning("[PodManager] All %d attempts exhausted by availability. Raw last error: %s", total_attempts, _redact(last_error))
            # FAILED BOOT STAGE (fix 2026-09-28): without this the four boot
            # lights stayed frozen on "Launch template created" and the failed
            # launch was invisible on the card.
            if on_boot:
                try:
                    await on_boot(1, f"No GPU available ({total_attempts} option(s) tried)", "failed")
                except Exception as exc:
                    logger.warning("[PodManager] Boot-progress callback failed for the exhausted stage: %s", exc)
            self._creating = False
            raise RuntimeError(friendly)

        return self._start_session_tasks(on_live_download)

    async def _spend_refresh(self) -> None:
        """Read the account's limit and spend, right before a launch decision."""
        await pod_managers.shared.spend.refresh(self._graphql)

    async def _spend_refused(self, needed: float, on_boot: Optional[Any]) -> None:
        """End this launch because nothing fits under the hourly spending limit. Always raises."""
        gate = pod_managers.shared.spend
        exc = SpendLimitReached(gate.limit, gate.used(pod_managers.app_spend_rate()), needed)
        logger.warning("[PodManager] Launch REFUSED (session '%s'): %s", self.session_id, exc)
        self._creating = False
        self.state.status = "error"
        self.state.error = str(exc)
        if on_boot:
            try:
                await on_boot(1, str(exc), "failed")
            except Exception as cb_exc:
                logger.warning("[PodManager] Boot-progress callback failed for the spending-limit stage: %s", cb_exc)
        raise exc

    def _start_session_tasks(self, on_live_download: Optional[Any]) -> PodState:
        """Common tail of every launch (RunPod pod AND other providers): reset the
        boot-progress tracking, start the poller, idle watchdog and live-download
        watcher, release the in-flight guard."""
        # Reset live boot-progress / stall tracking for this new pod.
        self._boot_last_bytes = 0.0
        self._boot_last_growth = time.time()
        self._boot_stall_warned = False
        self._boot_last_sig = None
        self._boot_last_stage = ""
        self._boot_last_stage_secs = None
        self._boot_progress_seen = False
        self._boot_no_progress_warned = False
        self._boot_active_since = None

        # Start background poller + idle watchdog.
        self._poll_task = self._task(self._poll_loop())
        if not self._is_training_pod:
            self._watchdog_task = self._task(self._idle_watchdog())
        # LIVE-DOWNLOAD WATCHER (fix 2026-09-01, seen live 08:20 run): polls
        # the pod's /downloads endpoint while the pod is up so a model added to
        # a running pod shows live progress and a stalled live download fires
        # the stall popup (previously invisible — the generate hung silently).
        self._live_dl_task = self._task(self._watch_live_downloads_loop(on_progress=on_live_download))
        self._creating = False
        return self.state

    @staticmethod
    def _provider_cloud(provider_key: str) -> str:
        return {
            "modal": "MODAL",
            "runpod_serverless": "RUNPOD_SERVERLESS",
            "vast": "VAST",
        }.get(str(provider_key or "").strip().lower(), "")

    def _plan_modal_gpu_order(
        self,
        preferred_gpu_id: str = "",
        min_vram_gb: float = 0.0,
        media: str = "image",
        strict_gpu: bool = False,
        queue_size: int = 1,
    ) -> list[str]:
        """Rank Modal GPUs using unified cost+speed scoring, blacklist, cooldowns, and Modal price cap."""
        from backend.providers.modal_provider import list_gpu_types as _modal_gpus
        from backend.gpu_preferences import blacklisted_pairs, is_pair_blacklisted, max_price_hr as _max_price_pref
        from backend.gpu_cooldowns import remaining_s as _cd_remaining
        from backend.gpu_stats import (
            rank_key, corrected_score, expected_session_seconds, expected_cost_usd, pair_score,
        )
        catalog = _modal_gpus()
        pref = str(preferred_gpu_id or "").strip()
        if pref and pref not in {g["id"] for g in catalog}:
            pref = ""  # ignore non-Modal GPU id carried over from another provider
        if pref and is_pair_blacklisted(pref, "MODAL"):
            raise RuntimeError(
                f"The Modal GPU you picked ('{pref}') is blacklisted on MODAL. "
                "Remove it from the blacklist in the GPU panel or pick another GPU."
            )
        elig = [g for g in catalog if float(g.get("vram_gb") or 0) >= float(min_vram_gb or 0)] or list(catalog)
        blacks = blacklisted_pairs()
        elig = [g for g in elig if f"{g['id']}|MODAL" not in blacks]
        cap = float(_max_price_pref(media, provider="modal") or 0.0)
        if cap > 0:
            allowed = [g for g in elig if float(g.get("cost_per_hr") or 0.0) <= cap + 1e-9]
            if not allowed and elig:
                cheapest = min(float(g.get("cost_per_hr") or 0.0) for g in elig)
                raise RuntimeError(
                    f"No Modal GPU at or below your ${cap:.2f}/hr cap can run these models "
                    f"(cheapest fitting Modal GPU costs ${cheapest:.2f}/hr)."
                )
            elig = allowed
        if not elig:
            raise RuntimeError("Every fitting Modal GPU is blacklisted or filtered out.")
        cool_skip = [g["id"] for g in elig if _cd_remaining(g["id"], "MODAL") > 0 and g["id"] != pref]
        if cool_skip:
            elig = [g for g in elig if g["id"] not in set(cool_skip)]
            logger.warning("[PodManager] Modal cooldown skipped: %s", ", ".join(cool_skip))
        if pref and _cd_remaining(pref, "MODAL") > 0:
            logger.warning("[PodManager] Your manual Modal pick '%s' is on cooldown — attempting anyway.", pref)
        if not elig:
            raise RuntimeError("Every fitting Modal GPU is currently on cooldown.")

        qsize = max(1, int(queue_size or 1))
        ranked = sorted(
            elig,
            key=lambda g: rank_key(g["id"], "MODAL", float(g.get("cost_per_hr") or 0.0), media=media, queue_size=qsize),
        )
        if pref and any(g["id"] == pref for g in ranked):
            picked = [g for g in ranked if g["id"] == pref]
            rest = [g for g in ranked if g["id"] != pref]
            ordered = picked if strict_gpu else (picked + rest)
        else:
            ordered = ranked

        try:
            self._last_launch_order = []
            self._shared.last_launch_order = self._last_launch_order
            for g in ordered:
                gid = g["id"]
                pr = float(g.get("cost_per_hr") or 0.0)
                exp = expected_session_seconds(gid, "MODAL", media=media, queue_size=qsize)
                ec = expected_cost_usd(gid, "MODAL", pr, media=media, queue_size=qsize)
                cs = corrected_score(gid, "MODAL", pr, media=media, queue_size=qsize)
                self._last_launch_order.append({
                    "label": g.get("label") or gid,
                    "gpu_id": gid,
                    "cloud": "MODAL",
                    "price": round(pr, 4),
                    "vram_gb": g.get("vram_gb"),
                    "score": round(pair_score(gid, "MODAL"), 3),
                    "corrected": round(cs, 4),
                    "expected_s": exp["expected_s"],
                    "est_cost": round(ec, 4),
                })
        except Exception:
            pass
        order_ids = [g["id"] for g in ordered]
        logger.info("[PodManager] Modal GPU attempt order (%s, %d job(s)): %s", media, qsize, order_ids)
        return order_ids

    async def _reserve_serverless_spend(self, on_boot: Optional[Any]) -> None:
        """Hold room under the hourly spending limit for a serverless worker, or refuse the launch."""
        price, eid = 0.0, ""
        try:
            from backend.providers import runpod_serverless as _rps
            eid = _rps.load_endpoint_id()
            good, _msg, ep = await _rps.verify_endpoint(eid)
            if good and ep:
                price = float(_rps.describe_gpu(ep)[1] or 0.0)
        except Exception as exc:
            logger.warning("[PodManager] Spending limit: could not read the serverless endpoint's price (%s).", exc)
        if any(m.state.pod_id == eid and m.state.provider == "runpod_serverless" and m.state.status not in ("offline", "idle")
               for m in pod_managers._everyone()):
            return   # one endpoint with one worker: already counted
        if not price:
            logger.warning("[PodManager] Spending limit: no known hourly price for serverless - only an already passed limit refuses it.")
        await self._spend_refresh()
        if not _spend_take(price):
            await self._spend_refused(price, on_boot)

    async def _create_on_provider(
        self,
        provider_key: str,
        bootstrap: str,
        models: list[dict[str, str]],
        custom_nodes: list[str],
        container_disk_gb: int,
        min_vram_gb: float,
        on_boot: Optional[Any],
        on_live_download: Optional[Any],
        preferred_gpu_id: str = "",
        media: str = "image",
        queue_size: int = 1,
        strict_gpu: bool = False,
    ) -> PodState:
        """Start the session on a NON-RunPod provider (Where to generate, 2026-12-15)."""
        from backend.providers import registry
        from backend.providers.base import DeployRequest, ProviderUnavailable
        label = registry.label_for(provider_key)
        cloud_tag = self._provider_cloud(provider_key)
        logger.info("[PodManager] Provider %s selected — deploying via %s instead of RunPod pods.", label, label)

        async def _fail(msg: str, light: str) -> None:
            self.state.status = "error"
            self.state.error = _redact(msg)
            if on_boot:
                try:
                    await on_boot(1, light, "failed")
                except Exception as _exc:
                    logger.warning("[PodManager] Boot-progress callback failed for the provider failure stage: %s", _exc)
            self._creating = False

        prov = registry.get_provider(provider_key)
        if prov is None:
            msg = f"{label} is not available in this build of the app. Pick another option under Settings > Where to generate."
            logger.error("[PodManager] Provider %s selected but its module could not be loaded.", label)
            await _fail(msg, f"{label}: not available")
            raise RuntimeError(msg)
        try:
            _ok, _why = prov.configured()
        except Exception as exc:
            _ok, _why = False, str(exc)
        if not _ok:
            msg = f"{label} is not set up yet: {_why}. Finish its setup or pick another option under Settings > Where to generate."
            logger.error("[PodManager] Provider %s selected but NOT configured: %s", label, _why)
            await _fail(msg, f"{label}: not set up")
            raise RuntimeError(msg)

        gpu_order: list[str] = []
        if provider_key == "modal":
            try:
                gpu_order = self._plan_modal_gpu_order(
                    preferred_gpu_id=preferred_gpu_id,
                    min_vram_gb=float(min_vram_gb or 0.0),
                    media=media,
                    strict_gpu=strict_gpu,
                    queue_size=queue_size,
                )
            except Exception as exc:
                await _fail(str(exc), f"{label}: {exc}")
                raise

        try:
            _sized = await asyncio.gather(
                *(self._model_download_size_mb(_m) for _m in (models or [])), return_exceptions=True,
            )
            _total_mb = sum(float(x) for x in _sized if not isinstance(x, BaseException)) * 1.15
        except Exception as exc:
            logger.warning("[PodManager] Provider disk sizing failed (%s) — using the requested disk size.", exc)
            _total_mb = 0.0
        disk_gb = max(int(container_disk_gb or 0), int((8.0 * 1024.0 + _total_mb) / 1024.0) + 1)
        self.state.disk_alloc_gb = float(disk_gb)
        env_map: dict[str, str] = {}
        if HF_TOKEN:
            env_map["HF_TOKEN"] = HF_TOKEN
        if CIVITAI_API_KEY:
            env_map["CIVITAI_API_KEY"] = CIVITAI_API_KEY
        env_map["TORCH_VARIANT"] = "cu128"
        req = DeployRequest(
            bootstrap=bootstrap, models=list(models or []), custom_nodes=list(custom_nodes or []),
            min_vram_gb=float(min_vram_gb or 0.0), container_disk_gb=disk_gb, env=env_map, on_boot=on_boot,
            gpu_order=gpu_order, media=media, queue_size=max(1, int(queue_size or 1)), strict_gpu=strict_gpu,
        )
        if provider_key == "runpod_serverless":
            await self._reserve_serverless_spend(on_boot)
        self._refuse_if_stopping()
        self._provider_owner = f"{self.session_id or 'training'}:{uuid.uuid4().hex[:8]}"
        req.owner = self._provider_owner
        logger.info("[PodManager] %s deploy request: min VRAM %.0f GB, disk %d GB, %d model(s), %d custom node(s), %d env var(s).",
                    label, req.min_vram_gb, disk_gb, len(req.models), len(req.custom_nodes), len(env_map))
        self.state.provider = provider_key
        self._provider_deploy_key = provider_key
        self._provider_deploy_task = self._task(prov.deploy(req))
        try:
            res = await self._provider_deploy_task
        except asyncio.CancelledError:
            self._provider_deploy_task = None
            if not (self.state.terminate_requested or time.time() - float(getattr(self, "_last_terminate_ts", 0.0) or 0.0) < 60):
                raise
            msg = f"{label} start was stopped by Terminate before the machine was ready. Nothing is left running."
            logger.warning("[PodManager] %s", msg)
            await _fail(msg, f"{label}: stopped")
            self.state.status = "offline"
            raise RuntimeError(msg)
        except ProviderUnavailable as exc:
            if cloud_tag:
                _fail_gpu = gpu_order[0] if gpu_order else (preferred_gpu_id or label)
                if not self._is_training_pod:
                    try:
                        from backend.gpu_stats import record_boot_failure
                        from backend.gpu_cooldowns import record_outcome
                        record_boot_failure(_fail_gpu, cloud_tag, None)
                        record_outcome(_fail_gpu, cloud_tag, ok=False, reason=str(exc)[:160])
                    except Exception:
                        pass
            friendly = (
                f"{label} had no capacity right now ({_redact(str(exc))[:200]}). This is normal at busy times — "
                "try again in a few minutes, or pick another option under Settings > Where to generate."
            )
            logger.warning("[PodManager] %s deploy: no capacity: %s", label, _redact(str(exc)))
            await _fail(friendly, f"{label}: no capacity")
            raise RuntimeError(friendly)
        except Exception as exc:
            if cloud_tag and (gpu_order or preferred_gpu_id):
                _fail_gpu = gpu_order[0] if gpu_order else preferred_gpu_id
                if not self._is_training_pod:
                    try:
                        from backend.gpu_stats import record_boot_failure
                        from backend.gpu_cooldowns import record_outcome
                        record_boot_failure(_fail_gpu, cloud_tag, None)
                        record_outcome(_fail_gpu, cloud_tag, ok=False, reason=str(exc)[:160])
                    except Exception:
                        pass
            logger.error("[PodManager] %s deploy FAILED: %s", label, _redact(str(exc)))
            try:
                n = await asyncio.wait_for(prov.terminate_owned(self._provider_owner, "deploy failed"), timeout=30.0)
                logger.warning("[PodManager] %s: cleaned up %s item(s) after the failed deploy.", label, n)
            except Exception as _cx:
                logger.error("[PodManager] %s: cleanup after the failed deploy ALSO failed (%s) — check the provider's console for running items.", label, _cx)
            await _fail(f"{label} deploy failed: {exc}", f"{label}: deploy failed")
            raise
        finally:
            if self._provider_deploy_task is not None and self._provider_deploy_task.done():
                self._provider_deploy_task = None

        handle = str(res.handle)
        self._all_pod_ids.add(handle)
        self._provider_handles[handle] = provider_key
        if self._stopping():
            logger.warning("[PodManager] %s session %s became ready after the app began stopping all pods — stopping it now.", label, handle)
            with self._inflight():
                if await self._terminate_provider_handle(provider_key, handle):
                    self._all_pod_ids.discard(handle)
            self.state.status = "offline"
            raise RuntimeError(STOPPING_MSG)
        _merged = _merge_model_sets(models, self.state.queued_models)
        _eff_gpu_id = str(res.gpu_id or res.gpu_label or label)
        _container_start = float((res.detail or {}).get("container_start_ts") or time.time())
        self.state = PodState(
            status="starting",
            gpu_label=res.gpu_label or "",
            cost_per_hr=float(res.cost_per_hr or 0.0),
            created_at=_container_start,
            running_since=_container_start if provider_key in ("modal", "runpod_serverless") else 0.0,
            last_activity=time.time(),
            queued_models=_merged,
            boot_models=list(models),
            gpu_id=_eff_gpu_id,
            cloud_type=cloud_tag,
            disk_alloc_gb=float(disk_gb),
            provider=provider_key,
            status_base_url=str(res.status_url or "").rstrip("/"),
            auth_headers=dict(res.headers or {}),
            boot_via_live=(provider_key == "runpod_serverless" or (res.detail or {}).get("runs_bootstrap") is False),
        )
        self.state.pod_id = handle
        if self._boot_clock is not None:
            self._boot_clock.attach(handle, time.time(), _container_start)
        self.state.proxy_base_url = str(res.comfy_url or "").rstrip("/")
        self._session_pod_count += 1
        if cloud_tag:
            try:
                from backend.gpu_stats import record_launch
                record_launch(_eff_gpu_id, cloud_tag, self.state.gpu_label)
            except Exception:
                pass
        logger.info("[PodManager] %s session started: handle=%s, gpu=%s (%s), $%.4f/hr, ComfyUI at %s, status helper at %s (auth headers: %s).",
                    label, handle, self.state.gpu_label or "?", cloud_tag, self.state.cost_per_hr,
                    self.state.proxy_base_url, self.state.status_base_url,
                    "yes" if self.state.auth_headers else "no")
        try:
            from backend.pod_logs_archive import start as _archive_start
            _archive_start(handle)
        except Exception as exc:
            logger.warning("[PodManager] Could not start pod-side log archive for %s session %s: %s (archiving disabled; rest of the app is unaffected).", label, handle, exc)
        if on_boot:
            try:
                await on_boot(1, f"{label}: machine accepted ({self.state.gpu_label or 'GPU'}) — booting", "active")
            except Exception as exc:
                logger.warning("[PodManager] Boot-progress callback failed for the provider-accepted stage: %s", exc)
        _state = self._start_session_tasks(on_live_download)
        if self.state.boot_via_live and models:
            # The pre-built image skips the bootstrap: start the boot set's live
            # downloads NOW (the status helper skips files already in the image).
            logger.info("[PodManager] %s: starting live downloads for the %d boot model(s) (files already baked into the image are skipped by the worker).",
                        label, len(models))

            async def _kick_boot_downloads() -> None:
                try:
                    await self.download_models_live([dict(m) for m in models])
                except Exception as exc:
                    logger.warning("[PodManager] %s: boot-model live download request failed (%s) — each job still downloads its own models.", label, exc)
            self._task(_kick_boot_downloads())
        return _state

    async def _poll_loop(self, interval: float = 10.0) -> None:
        """Poll pod status via REST until RUNNING or gone. Logs only on change.

        GET /v2/pods/{id} (schema verified 2026-11-21): returns status
        (PodStatus enum: PROVISIONING/STARTING/RUNNING/EXITED/ERROR/TERMINATED)
        and startedAt (ISO-8601 string; may be null before the pod starts).
        """
        last_status = ""
        while self.state.pod_id and self.state.status in ("creating", "starting", "running"):
            if self.state.provider != "runpod_pod":
                # WHERE-TO-GENERATE (2026-12-15): ask the provider, not RunPod.
                await self._poll_provider_once(last_status)
                last_status = self._last_provider_status
                await asyncio.sleep(interval)
                continue
            try:
                async with httpx.AsyncClient(timeout=30.0) as client:
                    resp = await client.get(f"{REST_URL}/pods/{self.state.pod_id}", headers={"Authorization": f"Bearer {RUNPOD_API_KEY}"})
                if resp.status_code == 404:
                    logger.warning("[PodManager] Pod %s no longer exists on RunPod (expected after termination) — marking offline.", self.state.pod_id)
                    self.state.status = "offline"
                    break
                resp.raise_for_status()
                pod = resp.json()
                # v2 renamed desiredStatus -> status; accept both defensively.
                desired = str(pod.get("status") or pod.get("desiredStatus") or "")
                if desired == "RUNNING":
                    if self.state.status != "running":
                        self.state.status = "running"
                        started_at = pod.get("startedAt") or pod.get("lastStartedAt")
                        running_since = time.time()
                        if isinstance(started_at, str) and started_at:
                            # v2 startedAt is ISO-8601 (may end in Z); v1 used
                            # "YYYY-MM-DD HH:MM:SS.ffffff +0000 UTC". Parse both.
                            # TIMEZONE FIX (user report 2026-08-25): parse as
                            # UTC explicitly — the old mktime-with-local-offset
                            # math landed running_since ~1 hour IN THE PAST,
                            # so "Session" started at exactly one hour of
                            # billing instead of $0.
                            try:
                                from datetime import datetime as _dt
                                _s = started_at.strip().replace("Z", "+00:00")
                                running_since = _dt.fromisoformat(_s).timestamp()
                            except (ValueError, TypeError):
                                try:
                                    from datetime import datetime as _dt, timezone as _tz
                                    running_since = _dt.strptime(started_at[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=_tz.utc).timestamp()
                                except (ValueError, TypeError):
                                    pass
                        self.state.running_since = running_since
                        if self._boot_clock is not None:
                            self._boot_clock.running(self.state.pod_id, time.time())
                        logger.info("[PodManager] Pod %s is RUNNING. Billing is active at $%.4f/hr.", self.state.pod_id, self.state.cost_per_hr)
                elif desired in ("EXITED", "FAILED", "ERROR", "TERMINATED"):
                    logger.error("[PodManager] Pod %s reports status=%s (expected RUNNING) — marking error.", self.state.pod_id, desired)
                    self.state.status = "error"
                    self.state.error = f"Pod entered {desired} state"
                    break
                elif desired != last_status:
                    logger.info("[PodManager] Pod %s status: %s (waiting for RUNNING).", self.state.pod_id, desired)
                last_status = desired
            except Exception as exc:
                logger.warning("[PodManager] Status poll failed for pod %s: %s (will retry).", self.state.pod_id, exc)
            await asyncio.sleep(interval)

    _last_provider_status = ""

    async def _poll_provider_once(self, last_status: str) -> None:
        """One status check for a NON-RunPod session; maps the provider's
        running/starting/gone/error onto the same state changes the RunPod
        poller makes. Logs only on change."""
        key = self.state.provider
        handle = self.state.pod_id
        label = _provider_label(key)
        self._last_provider_status = last_status
        try:
            from backend.providers.registry import get_provider
            prov = get_provider(key)
            if prov is None:
                logger.warning("[PodManager] %s session %s: provider module unavailable — cannot poll (will retry).", label, handle)
                return
            st = str(await asyncio.wait_for(prov.status(handle), timeout=30.0) or "").lower()
        except Exception as exc:
            logger.warning("[PodManager] %s status poll failed for %s: %s (will retry).", label, handle, exc)
            return
        if st == "running":
            if self.state.status != "running":
                self.state.status = "running"
                if not self.state.running_since:
                    self.state.running_since = time.time()
                if self._boot_clock is not None:
                    self._boot_clock.running(self.state.pod_id, time.time())
                logger.info("[PodManager] %s session %s is RUNNING. Billing is active at about $%.4f/hr.", label, handle, self.state.cost_per_hr)
        elif st == "gone":
            logger.warning("[PodManager] %s session %s no longer exists (expected after termination) — marking offline.", label, handle)
            self.state.status = "offline"
        elif st == "error":
            logger.error("[PodManager] %s session %s reports an error state (expected running) — marking error.", label, handle)
            self.state.status = "error"
            self.state.error = f"{label} session entered an error state"
        elif st != last_status:
            logger.info("[PodManager] %s session %s status: %s (waiting for running).", label, handle, st or "unknown")
        self._last_provider_status = st

    async def _idle_watchdog(self, check_interval: float = 60.0) -> None:
        """Auto-terminate the pod after IDLE_TERMINATE_MINUTES of no generation activity.

        Set IDLE_TERMINATE_MINUTES=0 in .env to disable. This is the safety net
        that guarantees $0.00 idle cost even if the user walks away.
        """
        from backend.config import IDLE_TERMINATE_MINUTES

        if IDLE_TERMINATE_MINUTES <= 0:
            logger.info("[PodManager] Idle watchdog disabled (IDLE_TERMINATE_MINUTES=0).")
            return

        limit_seconds = IDLE_TERMINATE_MINUTES * 60
        while self.state.status in ("creating", "starting", "running"):
            idle_for = time.time() - self.state.last_activity
            if self.state.status == "running" and idle_for > limit_seconds:
                # QUEUE-AWARE (generation queue, 2026-09-21): never kill the pod
                # while the generation queue still has pending/running jobs —
                # the queue worker touches activity on each job, but a long
                # model download between jobs could otherwise trip the idle
                # limit mid-queue. The queue worker auto-terminates an
                # AI-started pod when the queue drains.
                try:
                    from backend.generation_queue import generation_queue
                    if generation_queue.has_pending(self.session_id):
                        await asyncio.sleep(check_interval)
                        continue
                except Exception:
                    pass  # queue module unavailable — fall through to the limit
                # MULTI-POD (2026-11-26): training pods are their OWN managers
                # now, so the generation pod's idle limit is INDEPENDENT of any
                # training — no training check belongs here (it would wrongly
                # keep an idle GENERATION pod alive while a training runs).
                logger.warning("[PodManager] IDLE LIMIT REACHED: no activity for %.1f minutes (limit %d minutes) — auto-terminating pod %s to stop billing.", idle_for / 60, IDLE_TERMINATE_MINUTES, self.state.pod_id)
                if self.park_enabled and self.state.parkable and not self._is_training_pod and self.state.provider == "runpod_pod":
                    # PARK INSTEAD OF DELETE (user decision 2026-12-21): parking is ON, so the idle pod is
                    # stopped and kept in the pool. Run it as its own task: parking cancels this watchdog task.
                    logger.info("[PodManager] Idle limit reached and parking is ON — parking pod %s instead of deleting it.", self.state.pod_id)
                    self._task(self.stop_pod_to_pool(reason="idle watchdog"))
                    return
                logger.info("[PodManager] Idle limit reached; park_enabled=%s, parkable=%s, training=%s, provider=%s — terminating pod %s.",
                            self.park_enabled, self.state.parkable, self._is_training_pod, self.state.provider, self.state.pod_id)
                await self.terminate_pod(reason="idle watchdog")
                return
            await asyncio.sleep(check_interval)

    def touch_activity(self) -> None:
        """Record that generation activity just happened (resets the idle timer)."""
        self.state.last_activity = time.time()

    # ------------------------------------------------------------------ Fast-boot network volume

    async def _list_volumes(self) -> list[dict[str, Any]]:
        """List network volumes on the account (REST v2 — verified 2026-11-29
        against the live OpenAPI: GET /v2/network-volumes and
        /v2/network-volumes/{id} with PATCH/DELETE)."""
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.get(f"{REST_URL}/network-volumes",
                                        headers={"Authorization": f"Bearer {RUNPOD_API_KEY}"})
            if resp.status_code >= 400:
                logger.warning("[PodManager] FAST BOOT: network-volume list failed (HTTP %d): %s",
                               resp.status_code, _redact(resp.text[:300]))
                return []
            data = resp.json()
            vols = data.get("data", data) if isinstance(data, dict) else data
            if isinstance(vols, dict):
                for key in ("networkVolumes", "items", "volumes"):
                    if isinstance(vols.get(key), list):
                        vols = vols[key]
                        break
                else:
                    vols = []
            if not isinstance(vols, list):
                return []
            return [v for v in vols if isinstance(v, dict)]
        except Exception as exc:
            logger.warning("[PodManager] FAST BOOT: network-volume list error (%s).", exc)
            return []

    async def _create_volume(self, name: str, size_gb: int, dc: str) -> Optional[dict[str, Any]]:
        """Create ONE network volume in a data center (REST v2, verified
        2026-11-29: POST /v2/network-volumes {name, size, dataCenter})."""
        body = {"name": name, "size": int(size_gb), "dataCenter": dc}
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                with self._inflight():
                    resp = await client.post(f"{REST_URL}/network-volumes", json=_sanitize_payload(body),
                                             headers={"Authorization": f"Bearer {RUNPOD_API_KEY}"})
            text = resp.text or ""
            if resp.status_code >= 400:
                avail = _parse_available_volume_dcs(text)
                if avail:
                    self._nv_available_dcs = avail
                    logger.warning("[PodManager] FAST BOOT: data center %s cannot host network volumes — the API says %d data centers can: %s. Retrying among them.",
                                   dc, len(avail), ", ".join(avail))
                else:
                    logger.warning("[PodManager] FAST BOOT: volume create rejected (HTTP %d): %s",
                                   resp.status_code, _redact(text[:300]))
                return None
            vol = resp.json()
            entry = vol.get("data") if isinstance(vol, dict) else None
            vid = (entry or vol).get("id") if isinstance(entry or vol, dict) else None
            if not vid:
                logger.warning("[PodManager] FAST BOOT: volume create returned no id (%s).", _redact(str(vol)[:200]))
                return None
            vtype = str((entry or vol).get("type") or "?") if isinstance(entry or vol, dict) else "?"
            logger.info("[PodManager] FAST BOOT: network volume %s created in %s (%d GB, %s storage).", vid, dc, size_gb, vtype)
            return {"id": vid, "dc": dc, "size": size_gb, "type": vtype}
        except Exception as exc:
            logger.warning("[PodManager] FAST BOOT: volume create error (%s).", exc)
            return None

    async def _delete_volume(self, volume_id: str) -> bool:
        """DELETE one network volume (REST v2, verified 2026-11-29). The volume
        survives pod termination; deleting it returns idle cost to $0.00."""
        if not volume_id:
            return False
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.delete(f"{REST_URL}/network-volumes/{volume_id}",
                                           headers={"Authorization": f"Bearer {RUNPOD_API_KEY}"})
            ok = resp.status_code < 400
            if ok:
                logger.warning("[PodManager] FAST BOOT: network volume %s DELETED (idle cost back to $0.00).", volume_id)
            else:
                logger.warning("[PodManager] FAST BOOT: volume delete failed (HTTP %d): %s",
                               resp.status_code, _redact(resp.text[:300]))
            return ok
        except Exception as exc:
            logger.warning("[PodManager] FAST BOOT: volume delete error (%s).", exc)
            return False

    async def _live_dc_availability(self, max_age_s: float = 90.0) -> dict[str, Any]:
        """Live per-DC GPU stock from the v2 catalog (verified 2026-11-29):
        GET /v2/catalog/datacenters?include=GPU_AVAILABILITY returns, for every
        data center, its networkVolumeTypes (non-empty = CAN host a volume) and
        gpuAvailability [{id, name, availability: NONE|LOW|MEDIUM|HIGH}].
        Cached briefly so one session's hops share a single snapshot.
        2026-11-29 FIX (seen live): LOW no longer counts as stock. When the
        fleet is effectively sold out the catalog reports LOW for everything,
        and treating LOW as stock sent the app hopping through 7 DCs creating a
        volume each; every race there was then rejected ("no longer any
        instances available"). Only MEDIUM / HIGH are deployable stock — a DC
        with no MEDIUM/HIGH GPU is treated as sold out and skipped instantly."""
        now = time.time()
        if self._live_dc_avail and (now - self._live_dc_avail_ts) < max_age_s:
            return self._live_dc_avail
        out: dict[str, Any] = {}
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.get(f"{REST_URL}/catalog/datacenters",
                                        params={"include": "GPU_AVAILABILITY"},
                                        headers={"Authorization": f"Bearer {RUNPOD_API_KEY}"})
            if resp.status_code >= 400:
                logger.warning("[PodManager] FAST BOOT: live availability fetch failed (HTTP %d) — falling back to the NV-capable data center list only.", resp.status_code)
                return self._live_dc_avail or {}
            data = resp.json()
            dcs = data.get("dataCenters") if isinstance(data, dict) else data
            if isinstance(dcs, dict):
                dcs = dcs.get("dataCenters") or dcs.get("items") or []
            for dc in dcs if isinstance(dcs, list) else []:
                if not isinstance(dc, dict):
                    continue
                dc_id = str(dc.get("id") or "")
                if not dc_id:
                    continue
                nv_types = [str(x) for x in (dc.get("networkVolumeTypes") or [])]
                gpus: dict[str, str] = {}
                for g in dc.get("gpuAvailability") or []:
                    if not isinstance(g, dict):
                        continue
                    lvl = str(g.get("availability") or "").upper()
                    if lvl in ("MEDIUM", "HIGH"):
                        gpus[str(g.get("id") or "")] = lvl
                out[dc_id] = {"nv": bool(nv_types), "gpus": gpus}
            self._live_dc_avail = out
            self._live_dc_avail_ts = now
            nv_ok = sum(1 for v in out.values() if v.get("nv"))
            stocked = sum(1 for v in out.values() if v.get("nv") and v.get("gpus"))
            logger.info("[PodManager] FAST BOOT: live catalog — %d data center(s), %d network-volume-capable, %d with GPU stock right now.",
                        len(out), nv_ok, stocked)
        except Exception as exc:
            logger.warning("[PodManager] FAST BOOT: live availability fetch error (%s) — falling back to the NV-capable data center list only.", exc)
        return out

    async def _rank_fast_boot_dcs(self, gpu_candidates: list[dict[str, Any]] | None) -> list[str]:
        """Rank data centers that can host this session's network volume AND
        currently have at least one of the session's fitting GPUs IN STOCK.

        Stock comes from the live catalog (gpuAvailability), so a DC with zero
        stock is skipped instantly instead of being ground for minutes. Ranking
        is the approved design: the fast-boot unified DC score minus a relative
        setup-cost premium (tested DCs use their REAL average setup cost, untested
        ones estimate from the cheapest fitting GPU's $/hr × the fleet-average
        setup time), with near-tie random jitter. A temporary cooldown skips a DC
        (reorders picks only, never blocks). Returns [] when live data exists but
        NO DC has stock — the caller then launches ephemeral without wasting time.
        """
        from backend import dc_stats
        import random as _rnd
        live = await self._live_dc_availability()
        cand_ids = {str(g.get("id") or "") for g in (gpu_candidates or []) if g.get("id")}
        cheapest: float | None = None
        for g in gpu_candidates or []:
            p = float(g.get("secure_price") or g.get("cost_per_hr") or 0.0)
            if p > 0 and (cheapest is None or p < cheapest):
                cheapest = p
        if live:
            dcs = [
                dc for dc, info in live.items()
                if info.get("nv") and (info.get("gpus") or {})
                and (not cand_ids or any(g in info["gpus"] for g in cand_ids))
            ]
        else:
            dcs = list(self._nv_available_dcs or DEFAULT_FAST_BOOT_DCS)
        ranked = []
        for dc in dcs:
            left = dc_stats.dc_cooldown_remaining(dc)
            if left > 0:
                logger.info("[PodManager] FAST BOOT: DC %s skipped — temporary cooldown active (%.0f min left).",
                            dc, left / 60.0)
                continue
            info = (live.get(dc) or {}) if live else {}
            gmap = info.get("gpus") or {}
            stock_ids = [g for g in (cand_ids or set(gmap)) if g in gmap]
            stock_count = len(stock_ids)
            level_w = sum({"LOW": 1, "MEDIUM": 2, "HIGH": 3}.get(gmap.get(g, ""), 1) for g in stock_ids)
            ranked.append((dc, round(dc_stats.dc_rank_value(dc, cheapest), 2),
                           stock_count, level_w, _rnd.random() * 1e-3))
        if not ranked:
            if live:
                # Live catalog data exists and NO DC has MEDIUM/HIGH stock for
                # these GPUs — the fleet is sold out right now. Return [] so the
                # caller launches EPHEMERAL immediately (no volume, no racing a
                # drought). 2026-11-29 FIX: this used to fall through to "rank
                # every DC" which sent the hop loop through 7 sold-out DCs,
                # creating a billing volume in each one.
                logger.warning("[PodManager] FAST BOOT: live catalog shows NO data center with MEDIUM/HIGH stock for these GPUs — launching EPHEMERAL (no volume, no drought race).")
                return []
            ranked = [(dc, round(dc_stats.dc_rank_value(dc, cheapest), 2), 0, 0, _rnd.random() * 1e-3)
                      for dc in dcs]
        # STOCK-AWARE TIE-BREAK (user decision 2026-11-29): when performance ranks
        # are equal, prefer the DC with MORE fitting GPUs in stock, then higher
        # stock levels; random jitter last so exact ties still rotate.
        ranked.sort(key=lambda r: (r[1], r[2], r[3], r[4]), reverse=True)
        logger.info("[PodManager] FAST BOOT: DC candidates with stock now: %s.",
                    (", ".join(f"{d} (rank {rv:.2f}, {sc} GPU(s), lvl {lw})" for d, rv, sc, lw, _ in ranked[:8])
                     or "(none)"))
        return [d for d, *_ in ranked]

    async def _ensure_fast_boot_volume(self, gpu_candidates: list[dict[str, Any]] | None,
                                       on_boot: Optional[Any] = None) -> Optional[dict[str, Any]]:
        """Create the session network volume in the best NV-capable DC.

        Tries the ranked DCs in order; when the API rejects a DC it parses the
        list of REAL capable DCs and retries among those. Returns the volume
        dict, or None (the launch then falls back to the normal ephemeral path
        — Fast Boot is an optimization, never a blocker). With live stock data
        an EMPTY candidate list means no DC currently has these GPUs: return
        None at once instead of creating a volume that cannot be filled."""
        candidates = await self._rank_fast_boot_dcs(gpu_candidates)
        live = self._live_dc_avail
        if live and not candidates:
            logger.warning("[PodManager] FAST BOOT: NO data center currently reports stock for these GPUs — launching EPHEMERAL immediately (no volume created, no time wasted).")
            return None
        tried: set[str] = set()
        for _round in range(2):
            pool = candidates if _round == 0 else [
                d for d in [*self._nv_available_dcs] if d not in tried
            ]
            for dc in pool[:6]:
                if dc in tried:
                    continue
                tried.add(dc)
                _kept = self._fast_boot_retired.pop(dc, None)
                if _kept:
                    logger.info("[PodManager] FAST BOOT: reusing the kept volume %s in %s (downloads already on it).", _kept.get("id"), dc)
                    return _kept
                if on_boot:
                    try:
                        await on_boot(1, f"Fast Boot: creating the network volume in {dc}…", "active")
                    except Exception:
                        pass
                vol = await self._create_volume(
                    f"{FAST_BOOT_VOLUME_PREFIX}{int(time.time())}", FAST_BOOT_VOLUME_GB, dc)
                if vol:
                    return vol
                if self._nv_available_dcs:
                    # The API just taught us the capable list — leave this loop
                    # and retry among the real DCs on the next round.
                    break
        logger.warning("[PodManager] FAST BOOT: could not create a network volume in any data center — this launch is a normal EPHEMERAL launch.")
        return None

    async def _fast_boot_cleanup(self, reason: str) -> None:
        """Record the session's DC outcome in the stats, then DELETE the session
        volume. Idle cost returns to $0.00."""
        try:
            if self._fast_boot_dc and (self._session_dc_stats.get("attempts") or 0) > 0:
                st = self._session_dc_stats
                clean = (st.get("accepted") or 0) > 0 and (st.get("boots_ok") or 0) > 0 and not (st.get("rejected") or 0)
                ragged = (st.get("accepted") or 0) > 0 and (st.get("boots_ok") or 0) > 0 and (st.get("rejected") or 0)
                from backend import dc_stats
                dc_stats.record_session_end(self._fast_boot_dc, bool(clean), bool(ragged))
        except Exception as exc:
            logger.info("[DcStats] session-end record failed (%s) — stats only.", exc)
        vol = self._fast_boot_volume
        self._fast_boot_volume = None
        self._fast_boot_dc = ""
        self._fast_boot_filled = False
        self._session_dc_rejection_recorded = False
        # Delete EVERY session volume — the current one AND any volume retired on
        # a DC hop (kept there so a returning launch could resume its downloads).
        for _r in list(self._fast_boot_retired.values()):
            await self._delete_volume(str(_r.get("id") or ""))
        self._fast_boot_retired.clear()
        if vol:
            await self._delete_volume(str(vol.get("id") or ""))
        # BELT-AND-BRACES (2026-11-29, seen live: a mid-hop close left 6 retired
        # volumes billing for hours): the two maps above are the complete set the
        # session created, but a close race can desync them — so ALSO sweep the
        # whole account for any remaining crdfb- volume and delete it. Idle cost
        # must be $0.00 no matter what in-memory state says. Runs even when the
        # current volume was None (mid-hop) — that gap is exactly when the leak
        # happened.
        try:
            listing = await self._list_volumes()
            for _v in listing:
                if str(_v.get("name") or "").startswith(FAST_BOOT_VOLUME_PREFIX):
                    await self._delete_volume(str(_v.get("id") or ""))
        except Exception as exc:
            logger.warning("[PodManager] FAST BOOT: final account-wide crdfb- volume sweep failed (%s) — the startup sweep will retry on the next launch.", exc)

    async def fast_boot_startup_sweep(self) -> dict[str, Any]:
        """Startup cleanup (2026-11-29): delete leftover session volumes from a
        crashed previous session so idle cost is $0.00. Only when NO pod is
        running (a stray pod may still mount a volume — the stray-pod scanner
        terminates those pods first; this sweep never touches pods)."""
        deleted: list[str] = []
        try:
            listing = await self.list_all_pods()
            pods = listing.get("pods") or [] if isinstance(listing, dict) else []
            live = [str(p.get("id") or "") for p in pods
                    if str(p.get("desired_status", "")).upper() not in ("EXITED", "TERMINATED")]
            if live:
                logger.info("[PodManager] FAST BOOT: startup sweep SKIPPED the volumes — %d pod(s) still running (the stray-pod scanner handles those first).", len(live))
                return {"ok": True, "deleted": deleted, "skipped": True}
        except Exception as exc:
            logger.warning("[PodManager] FAST BOOT: startup sweep pod check failed (%s) — sweeping anyway.", exc)
        for v in await self._list_volumes():
            vid = str(v.get("id") or "")
            vname = str(v.get("name") or "")
            if vname.startswith(FAST_BOOT_VOLUME_PREFIX) and vid:
                if await self._delete_volume(vid):
                    deleted.append(vid)
        logger.warning("[PodManager] FAST BOOT: startup sweep deleted %d leftover session volume(s).", len(deleted))
        return {"ok": True, "deleted": deleted}

    async def _volume_idle_watchdog(self, check_interval: float = 60.0) -> None:
        """Auto-delete the session network volume after the configured idle
        timeout of NO generation activity (no pod running AND no queued jobs).
        STORAGE-only cleanup — this NEVER terminates a pod (AGENTS.md 5a) and a
        re-fill costs only ~3-5 min on the next burst, so a generous timeout is
        the right trade (the volume costs ~$0.004/hr for 40 GB)."""
        while True:
            await asyncio.sleep(check_interval)
            try:
                if not self._fast_boot_volume:
                    continue
                timeout_min = float(self.fast_boot_timeout_min or FAST_BOOT_DEFAULT_TIMEOUT_MIN)
                active_pods = [m.session_id for m in self._peers() if m.is_live()]
                if active_pods:
                    continue
                try:
                    from backend.generation_queue import generation_queue
                    if generation_queue.has_pending():
                        continue
                except Exception:
                    pass
                if self._last_pod_end_ts <= 0:
                    continue
                idle_s = time.time() - self._last_pod_end_ts
                if idle_s >= timeout_min * 60:
                    logger.warning(
                        "[PodManager] FAST BOOT: no generation activity for %.0f min (limit %.0f) — deleting the session network volume (idle cost $0.00).",
                        idle_s / 60.0, timeout_min,
                    )
                    await self._fast_boot_cleanup("idle timeout")
            except Exception as exc:
                logger.info("[PodManager] FAST BOOT: volume idle check error (%s).", exc)

    # DC recording wrappers — guarded by "is a fast-boot volume active?", so the
    # legacy (fast-boot-off) universe is NEVER touched by these calls.
    def _record_dc_rejected(self, gpu: dict[str, Any], cloud_type: str) -> None:
        if not self._fast_boot_volume:
            return
        # PER-SESSION DEDUPE (fix 2026-11-29, seen live): the race re-tries the
        # same handful of GPUs every sweep, so ONE 3-minute availability drought
        # produced ~300 rejection "trials" and drove the DC score to ~0.003.
        # Availability is a DC-level fact: record ONE rejection trial per
        # session; exhaustion + cooldowns carry the rest.
        if self._session_dc_rejection_recorded:
            return
        self._session_dc_rejection_recorded = True
        self._session_dc_stats["attempts"] = int(self._session_dc_stats.get("attempts") or 0) + 1
        self._session_dc_stats["rejected"] = int(self._session_dc_stats.get("rejected") or 0) + 1
        try:
            from backend import dc_stats
            dc_stats.record_rejected(self._fast_boot_dc, gpu.get("id", ""), cloud_type)
        except Exception as exc:
            logger.info("[DcStats] rejection record failed (%s) — stats only.", exc)

    def _record_dc_accepted(self, gpu: dict[str, Any], cloud_type: str) -> None:
        if not self._fast_boot_volume:
            return
        self._session_dc_stats["attempts"] = int(self._session_dc_stats.get("attempts") or 0) + 1
        self._session_dc_stats["accepted"] = int(self._session_dc_stats.get("accepted") or 0) + 1
        try:
            from backend import dc_stats
            dc_stats.record_accepted(self._fast_boot_dc, gpu.get("id", ""), cloud_type, gpu.get("label", ""))
        except Exception as exc:
            logger.info("[DcStats] accepted record failed (%s) — stats only.", exc)

    def _record_dc_boot(self, boot_seconds: float | None, ok: bool, price_hr: float = 0.0) -> None:
        if not self._fast_boot_volume:
            return
        if ok:
            self._session_dc_stats["boots_ok"] = int(self._session_dc_stats.get("boots_ok") or 0) + 1
        try:
            from backend import dc_stats
            dc_stats.record_boot(self._fast_boot_dc, self.state.gpu_id or "", self.state.cloud_type or "SECURE",
                                 boot_seconds, ok, float(price_hr or 0.0), self.state.gpu_label or "")
        except Exception as exc:
            logger.info("[DcStats] boot record failed (%s) — stats only.", exc)

    def _is_fill_pod(self) -> bool:
        """True when the FIRST pod of this burst is booting (it pays the one-time
        ComfyUI + model setup; every later pod mounts the ready volume)."""
        return self._session_pod_count == 1

    async def _delete_one_pod(self, pod_id: str) -> bool:
        """DELETE one pod from RunPod. Returns True on success (with one retry).

        A POD THAT IS ALREADY GONE IS A SUCCESS, NOT A FAILURE (verified live
        2026-10-02 on v1; the "already gone" semantics are unchanged on v2,
        where errors use the RFC 9457 problem format): RunPod answers
        DELETE /v2/pods/{id} for an unknown or already-removed pod with HTTP
        404/410, and GET on that same id answers 404 too, so the pod cannot be
        billing. The old code retried twice and then logged "BOTH terminate
        attempts failed ... MANUAL CHECK REQUIRED at runpod.io/console!",
        which cried wolf over a pod that was safely gone (seen live in the
        18:11 harness run) and trains everyone to ignore the REAL $0-idle
        warning.
        """
        # WHERE-TO-GENERATE (2026-12-15): a handle that belongs to a non-RunPod
        # provider is stopped through that provider, never the RunPod DELETE.
        _prov_key = self._provider_handles.get(str(pod_id))
        if _prov_key:
            return await self._terminate_provider_handle(_prov_key, str(pod_id))
        # DELETE /v2/pods/{id} (schema verified 2026-11-21): HTTP 204 on success.
        for attempt in (1, 2):
            try:
                async with httpx.AsyncClient(timeout=30.0) as client:
                    resp = await client.delete(f"{REST_URL}/pods/{pod_id}", headers={"Authorization": f"Bearer {RUNPOD_API_KEY}"})
                if resp.status_code in (200, 202, 204):
                    logger.info("[PodManager] Pod %s terminated successfully (HTTP %d). Billing stopped for this pod.", pod_id, resp.status_code)
                    _SESSION_POD_IDS.discard(pod_id)
                    _ENDED_POD_IDS.add(pod_id)
                    pod_managers.shared.background_rates.pop(pod_id, None)
                    return True
                if resp.status_code in (404, 410):
                    logger.info(
                        "[PodManager] Pod %s was already gone (RunPod HTTP %d: %s). Nothing was billing, "
                        "so this counts as terminated — no manual check needed.",
                        pod_id, resp.status_code, resp.text[:200],
                    )
                    _SESSION_POD_IDS.discard(pod_id)
                    _ENDED_POD_IDS.add(pod_id)
                    pod_managers.shared.background_rates.pop(pod_id, None)
                    return True
                raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:300]}")
            except Exception as exc:
                logger.error("[PodManager] Terminate attempt %d/2 FAILED for pod %s: %s", attempt, pod_id, exc)
                if isinstance(exc, httpx.TransportError):
                    # ADDRESS FALLBACK (2026-12-23): REST address unreachable - try the GraphQL address.
                    try:
                        await self._graphql('mutation { podTerminate(input: {podId: "%s"}) }' % pod_id)
                        logger.warning("[PodManager] Pod %s terminated through the GraphQL fallback address (the REST address %s was unreachable). Billing stopped for this pod.", pod_id, REST_URL)
                        _SESSION_POD_IDS.discard(pod_id)
                        _ENDED_POD_IDS.add(pod_id)
                        pod_managers.shared.background_rates.pop(pod_id, None)
                        return True
                    except Exception as exc2:
                        logger.error("[PodManager] GraphQL fallback terminate ALSO failed for pod %s: %s", pod_id, exc2)
        logger.error("[PodManager] BOTH terminate attempts failed for pod %s — MANUAL CHECK REQUIRED at runpod.io/console!", pod_id)
        return False

    async def _terminate_provider_handle(self, provider_key: str, handle: str) -> bool:
        """Stop one session on a non-RunPod provider (2 tries). Already-gone == success."""
        label = _provider_label(provider_key)
        try:
            from backend.providers.registry import get_provider
            prov = get_provider(provider_key)
        except Exception:
            prov = None
        if prov is None:
            logger.error("[PodManager] Cannot stop %s session %s: provider module unavailable — MANUAL CHECK REQUIRED in that provider's console!", label, handle)
            return False
        release = getattr(prov, "release_shared", None)
        if release is not None and release(self._provider_owner, handle):
            logger.warning("[PodManager] %s %s is still in use by another chat session: leaving it running for them.", label, handle)
            self._provider_handles.pop(handle, None)
            return True
        for attempt in (1, 2):
            try:
                ok = await asyncio.wait_for(prov.terminate(handle, "session end"), timeout=60.0)
                if ok:
                    logger.info("[PodManager] %s session %s terminated successfully. Billing stopped.", label, handle)
                    self._provider_handles.pop(handle, None)
                    return True
                logger.error("[PodManager] %s terminate attempt %d/2 for %s returned False.", label, attempt, handle)
            except Exception as exc:
                logger.error("[PodManager] %s terminate attempt %d/2 FAILED for %s: %s", label, attempt, handle, exc)
        logger.error("[PodManager] BOTH terminate attempts failed for %s session %s — MANUAL CHECK REQUIRED in that provider's console!", label, handle)
        return False

    @_session_bound
    async def terminate_pod(self, reason: str = "user request") -> PodState:
        """Destroy EVERY pod created this session. Idempotent — safe to call multiple times.
        CRITICAL (fixed 2026-08-25): a race could create more than one pod
        before the guard trips. We track every pod id in _all_pod_ids and
        terminate ALL of them here, so no pod is ever left running (which
        would silently double the cost).
        FAST-BOOT (2026-11-29): sets the volume-idle anchor — the network
        volume's idle timeout counts from the moment the last pod ends.
        """
        # FAST-BOOT volume-idle anchor (2026-11-29): storage-only timeout, never
        # a pod-termination threshold — it only schedules the session volume's
        # deletion after this many minutes with no pod + no queue + no generation.
        self._last_pod_end_ts = time.time()
        self.request_race_cancel(reason)
        self.cancel_keep_warm(f"pod terminated ({reason})")
        if reason in USER_STOP_REASONS:
            self._manual_terminate_ts = time.time()
            self._user_stop_seq += 1
            if self._creating:
                self._last_terminate_ts = time.time()   # a launch stopped before its pod exists is a real stop too
            self._cancel_runner_ups()
        if self.state.status == "terminating":
            logger.info("[PodManager] Termination already in progress.")
            return self.state

        # DELIBERATE-TERMINATE TIMESTAMP (user report 2026-11-28, "Auto fix
        # inappropriately"): record WHEN a deliberate terminate happened so the
        # generation queue and the agent loop can tell a user stop (or the
        # boot-failure Retry button, the exit failsafe, the idle watchdog) apart
        # from a real generation failure, and skip the AI self-correct.
        pod_ids = list(self._all_pod_ids)
        _dtask = self._provider_deploy_task
        # Only a REAL stop counts as deliberate: a terminate call when no pod exists (for example after a launch
        # refusal) must not be mistaken for a user stop, or the agent loop reports the failed run as "stopped"
        # with no reason.
        if pod_ids or (_dtask is not None and not _dtask.done()):
            self._last_terminate_ts = time.time()
        if not pod_ids and _dtask is not None and not _dtask.done():
            # $0-idle (2026-12-15): a provider start is still in flight (no handle yet).
            # Cancel it and stop everything this app started on that provider.
            _pk = self._provider_deploy_key
            logger.warning("[PodManager] Terminate requested (%s) while a %s start is still in flight — cancelling the start and stopping everything on %s.", reason, _pk, _pk)
            _dtask.cancel()
            try:
                from backend.providers import registry as _reg
                _prov = _reg.get_provider(_pk)
                if _prov is not None:
                    # Only what THIS manager's start created. Twice: once now, once after the start has wound down.
                    _why = f"terminate during start ({reason})"
                    _n = await asyncio.wait_for(_prov.terminate_owned(self._provider_owner, _why), timeout=60.0)
                    await asyncio.wait([_dtask], timeout=60.0)
                    _n += await asyncio.wait_for(_prov.terminate_owned(self._provider_owner, _why), timeout=60.0)
                    logger.info("[PodManager] %s: stopped %s item(s) after cancelling the in-flight start. Billing stopped.", _pk, _n)
            except Exception as exc:
                logger.error("[PodManager] %s: stopping the in-flight start FAILED (%s) — check the provider's console for running items.", _pk, exc)
                self._failed_deletes = [f"{_pk} start"]
            self.state.status = "offline"
            return self.state
        if not pod_ids:
            logger.info("[PodManager] Terminate requested (%s) but no pod exists — nothing to do, cost is $0.00.", reason)
            self.state.status = "offline"
            return self.state

        logger.info("[PodManager] Terminating %d pod(s) (reason: %s) to stop billing: %s", len(pod_ids), reason, pod_ids)
        self.state.terminate_requested = True
        self.state.status = "terminating"
        # STOP BILLING FIRST, ARCHIVE SECOND (2026-10-02, $0-idle fix). The
        # archive flush used to run BEFORE the DELETE and it makes several
        # sequential HTTP calls to the pod's log reporter (10 s each). On a pod
        # that is still booting, the reporter is slow or not answering yet, so
        # the whole terminate budget was spent archiving and the DELETE was
        # never sent. Seen live 18:22:52: the harness asked to terminate pod
        # c1dwa2nkctfiz0, the app logged "Terminating 1 pod(s)", then the app
        # was killed 21 s later with NO "terminated successfully" line — and the
        # pod was still RUNNING and billing $0.49/hr afterwards.
        # The archive keeps polling continuously, so its last snapshot is
        # already on disk; losing a few final lines of pod logs is a far better
        # outcome than leaking a paying pod. The DELETE now goes out FIRST, and
        # the archive flush afterwards is capped so it can never delay anything.
        # POD-SIDE LOG ARCHIVE FLUSH (4 s cap) BEFORE DELETE so final pod-side
        # log lines are captured before RunPod destroys the container.
        try:
            from backend.pod_logs_archive import flush_now as _archive_flush, stop as _archive_stop
            await asyncio.wait_for(asyncio.gather(*[_archive_flush(p) for p in pod_ids]), timeout=4.0)
        except asyncio.TimeoutError:
            logger.warning("[PodManager] Pod-side log archive flush did not finish within 4 s; proceeding with terminate.")
        except Exception as exc:
            logger.warning("[PodManager] Could not flush pod-side log archive before terminate: %s (archive is best-effort).", exc)

        _res = await asyncio.gather(*[self._delete_one_pod(p) for p in pod_ids], return_exceptions=True)
        self._failed_deletes = [p for p, ok in zip(pod_ids, _res) if ok is not True]

        try:
            from backend.pod_logs_archive import stop as _archive_stop
            await asyncio.wait_for(asyncio.gather(*[_archive_stop(p) for p in pod_ids]), timeout=4.0)
        except Exception as exc:
            logger.warning("[PodManager] Could not stop pod-side log archive after terminate: %s (archive is best-effort).", exc)

        # Delete this launch's ephemeral template so nothing accumulates.
        template_id = self.state.template_id
        if template_id:
            try:
                async with httpx.AsyncClient(timeout=30.0) as client:
                    resp = await client.delete(f"{REST_URL}/templates/{template_id}", headers={"Authorization": f"Bearer {RUNPOD_API_KEY}"})
                logger.info("[PodManager] Ephemeral template %s deleted (HTTP %d).", template_id, resp.status_code)
            except Exception as exc:
                # Non-fatal: a leftover template costs nothing, but log it.
                logger.warning("[PodManager] Could not delete ephemeral template %s: %s (harmless — templates are free).", template_id, exc)

        # Cancel background tasks and reset state to a clean offline session.
        for task in (self._poll_task, self._watchdog_task, getattr(self, "_live_dl_task", None)):
            if task and not task.done():
                task.cancel()
        self._poll_task = None
        self._watchdog_task = None
        self._live_dl_task = None
        self._all_pod_ids.clear()
        self._current_pod_models = []
        self._creating = False
        self.state = PodState(status="offline")
        return self.state

    # ------------------------------------------------------------------ Parked-pod pool & Keep-Warm

    def record_pod_models(self, filenames: list[str]) -> None:
        """Track model filenames known to exist on the active pod."""
        existing = {fn.lower() for fn in self._current_pod_models}
        for raw in filenames or []:
            fn = str(raw or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
            if fn and fn.lower() not in existing:
                existing.add(fn.lower())
                self._current_pod_models.append(fn)

    def remove_pod_models(self, filenames: list[str]) -> None:
        """Remove model filenames deleted from the active pod."""
        drop = {str(raw or "").replace("\\", "/").rsplit("/", 1)[-1].strip().lower() for raw in (filenames or []) if raw}
        if drop:
            self._current_pod_models = [fn for fn in self._current_pod_models if fn.lower() not in drop]

    @staticmethod
    def _infer_vram_gb(gpu_id: str, gpu_label: str) -> float:
        m = re.search(r"(\d+(?:\.\d+)?)\s*GB", gpu_label or "", re.IGNORECASE)
        if m:
            try:
                return float(m.group(1))
            except ValueError:
                pass
        for item in FALLBACK_GPU_CATALOG:
            if item.get("id") == gpu_id:
                return float(item.get("vram_gb") or 0)
        return 0.0

    async def _broadcast_event(self, event: dict[str, Any]) -> None:
        # Pod events name their session (a copy: the caller's dict is never changed).
        if self.session_id and event.get("type") != "parked_pods_updated" and isinstance(event.get("data"), dict):
            event = {**event, "data": {"session_id": self.session_id, **event["data"]}}
        try:
            from backend.main import broadcast
            await broadcast(event)
        except Exception as exc:
            logger.debug("[PodManager] Could not broadcast %s: %s", event.get("type"), exc)

    async def _broadcast_parked_updated(self) -> None:
        await self._broadcast_event({"type": "parked_pods_updated", "data": self.get_parked_status()})

    def get_parked_status(self) -> dict[str, Any]:
        now = time.time()
        kw_rem = 0
        peers = self._peers()
        for mgr in peers:
            if (
                mgr._keep_warm_deadline > now
                and mgr.state.status == "running"
                and mgr._keep_warm_task is not None
                and not mgr._keep_warm_task.done()
            ):
                kw_rem = max(kw_rem, int(round(mgr._keep_warm_deadline - now)))
        # Idle-delete time (parked-idle timer; same rule as _parked_idle_watchdog): None while the timer is skipped.
        _idle_at: Optional[float] = None
        try:
            _timer_skipped = bool(
                any(m.is_live() for m in peers) or self._shared.claimed or self._last_park_activity_ts <= 0
            )
            if not _timer_skipped:
                from backend.generation_queue import generation_queue as _gq
                _timer_skipped = bool(_gq.has_pending())
            if not _timer_skipped:
                _idle_at = float(self._last_park_activity_ts) + max(5, int(self.parked_idle_terminate_minutes)) * 60.0
        except Exception:
            _idle_at = None
        parked = [
            {
                "purpose": str(p.get("purpose") or "image"),
                "parked_since": p.get("parked_at", 0.0),
                "idle_delete_at": _idle_at,
                "gpu": p.get("gpu_label") or p.get("gpu_id") or "",
                "pod_id": p["pod_id"],
                "session_id": str(p.get("session_id") or ""),  # the session that used it last ("" = none)
                "gpu_id": p.get("gpu_id", ""),
                "gpu_label": p.get("gpu_label", ""),
                "vram_gb": p.get("vram_gb", 0),
                "disk_gb": p.get("disk_gb", 0),
                "models": list(p.get("models") or []),
                "parked_at": p.get("parked_at", 0.0),
                "cloud_type": p.get("cloud_type", ""),
                "hourly_storage_usd": p.get("hourly_storage_usd", 0.0),
                "compute_per_hr": float(p.get("cost_per_hr") or 0.0),  # display only
                "waking": str(p.get("pod_id")) in self._shared.claimed and str(p.get("pod_id")) not in self._shared.deleting,
            }
            # Pods being woken or deleted stay listed until that finishes.
            for p in self._parked_pods + list(self._shared.claimed_entries.values())
        ]
        total_storage = round(sum(float(p.get("hourly_storage_usd") or 0.0) for p in parked), 4)
        return {
            "parked_pods": parked,
            "background_boots": self.background_boots_snapshot(),
            "count": len(parked),
            "hourly_storage_usd": total_storage,
            "keep_warm_remaining_s": kw_rem,
            "settings": {
                "park_enabled": bool(self.park_enabled),
                "park_race_losers": bool(self.park_race_losers),
                "race_swap_enabled": bool(self.race_swap_enabled),
                "keep_warm_enabled": bool(self.keep_warm_enabled),
                "keep_warm_minutes": int(self.keep_warm_minutes),
                "parked_idle_terminate_minutes": int(self.parked_idle_terminate_minutes),
            },
        }

    def update_parked_settings(
        self,
        *,
        park_enabled: Optional[bool] = None,
        park_race_losers: Optional[bool] = None,
        race_swap_enabled: Optional[bool] = None,
        keep_warm_enabled: Optional[bool] = None,
        keep_warm_minutes: Optional[int] = None,
        parked_idle_terminate_minutes: Optional[int] = None,
    ) -> dict[str, Any]:
        if park_enabled is not None:
            self.park_enabled = bool(park_enabled)
        if park_race_losers is not None:
            self.park_race_losers = bool(park_race_losers)
        if race_swap_enabled is not None:
            self.race_swap_enabled = bool(race_swap_enabled)
        if keep_warm_enabled is not None:
            self.keep_warm_enabled = bool(keep_warm_enabled)
        if keep_warm_minutes is not None:
            self.keep_warm_minutes = max(1, min(120, int(keep_warm_minutes)))
        if parked_idle_terminate_minutes is not None:
            self.parked_idle_terminate_minutes = max(5, min(1440, int(parked_idle_terminate_minutes)))
        settings = {
            "park_enabled": bool(self.park_enabled),
            "park_race_losers": bool(self.park_race_losers),
            "race_swap_enabled": bool(self.race_swap_enabled),
            "keep_warm_enabled": bool(self.keep_warm_enabled),
            "keep_warm_minutes": int(self.keep_warm_minutes),
            "parked_idle_terminate_minutes": int(self.parked_idle_terminate_minutes),
        }
        _save_parked_pod_settings(settings)
        logger.info(
            "[PodManager] Parked-pod settings updated: park=%s, park_race_losers=%s, race_swap_enabled=%s, keep_warm=%s (%d min), parked_idle_terminate=%d min.",
            self.park_enabled, self.park_race_losers, self.race_swap_enabled, self.keep_warm_enabled, self.keep_warm_minutes, self.parked_idle_terminate_minutes,
        )
        return self.get_parked_status()

    def cancel_keep_warm(self, reason: str = "") -> bool:
        had_timer = False
        task = self._keep_warm_task
        if task is not None and not task.done():
            task.cancel()
            had_timer = True
        if self._keep_warm_deadline > 0:
            had_timer = True
        self._keep_warm_task = None
        self._keep_warm_deadline = 0.0
        if had_timer:
            logger.info("[PodManager] Keep-Warm timer cancelled (%s).", reason or "activity")
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(self._broadcast_parked_updated())
            except RuntimeError:
                pass
        return had_timer

    @_session_bound
    async def park_or_keep_warm(self, reason: str = "work complete") -> PodState:
        """Keep the pod warm for the configured window or park/terminate it."""
        if (
            not self.park_enabled
            or self._fast_boot_volume
            or self._is_training_pod
            or self.state.provider != "runpod_pod"
            or not self.state.parkable
            or not self.state.pod_id
        ):
            if not self._all_pod_ids and not self.state.pod_id and not (
                self._provider_deploy_task is not None and not self._provider_deploy_task.done()
            ):
                logger.info("[PodManager] %s: no pod exists, so there is nothing to stop or park (cost is $0.00).", reason)
                return self.state
            return await self.terminate_pod(reason=reason)

        if self.keep_warm_enabled and self.keep_warm_minutes > 0:
            if self._keep_warm_task is not None and not self._keep_warm_task.done():
                self._keep_warm_task.cancel()
            wait_s = float(self.keep_warm_minutes) * 60.0
            self._keep_warm_deadline = time.time() + wait_s
            pod_id = self.state.pod_id
            logger.info(
                "[PodManager] Pod %s entering Keep-Warm window for %d min (%s) — staying ready before parking.",
                pod_id, self.keep_warm_minutes, reason,
            )

            async def _kw_wait() -> None:
                try:
                    await asyncio.sleep(wait_s)
                    self._keep_warm_deadline = 0.0
                    try:
                        from backend.generation_queue import generation_queue
                        if generation_queue.has_pending(self.session_id):
                            logger.info("[PodManager] Keep-Warm window ended for pod %s, but queue has pending jobs — staying up.", pod_id)
                            await self._broadcast_parked_updated()
                            return
                    except Exception:
                        pass
                    if self.state.pod_id == pod_id and self.state.status == "running":
                        await self.stop_pod_to_pool(reason="keep-warm window ended")
                except asyncio.CancelledError:
                    return
                except Exception as exc:
                    logger.warning("[PodManager] Keep-Warm task error for pod %s: %s", pod_id, exc)

            self._keep_warm_task = self._task(_kw_wait())
            await self._broadcast_parked_updated()
            return self.state

        return await self.stop_pod_to_pool(reason=reason)

    _RUNNER_UP_WINDOW_S = 120.0  # user-set (2026-12-21): a race runner-up must be ready within 2 min or it is deleted
    _BG_BOOT_KEEP_S = 300.0      # finished background-boot entries stay visible in the parked panel this long

    def _bg_boot_set(self, pid: str, **fields: Any) -> None:
        """Create/update one background-boot record (race runner-up or early pod) for the parked-pods panel."""
        rec = self._background_boots.setdefault(pid, {"pod_id": pid, "started_at": time.time()})
        rec.update(fields)
        if rec.get("stage") in ("parked", "deleted") and not rec.get("ended_at"):
            rec["ended_at"] = time.time()
        try:
            asyncio.get_running_loop().create_task(self._broadcast_parked_updated())
        except Exception:
            pass

    def background_boots_snapshot(self) -> list[dict[str, Any]]:
        """Background boots (all sessions) for the panel; finished ones are dropped after _BG_BOOT_KEEP_S."""
        now = time.time()
        out: list[dict[str, Any]] = []
        for mgr in self._peers():
            for _pid in [k for k, v in mgr._background_boots.items() if v.get("ended_at") and now - float(v["ended_at"]) > self._BG_BOOT_KEEP_S]:
                mgr._background_boots.pop(_pid, None)
            out.extend(dict(v) for v in mgr._background_boots.values())
        return out


    async def _runner_up_boot_and_park(self, loser: tuple, *, disk_gb: int, models_list: list[str], template_id: Any, purpose: str = "image") -> None:
        """Background: let a race runner-up boot (it carries the same queued models as the winner in its
        bootstrap); park it if ComfyUI answers within the boot threshold (180s image / 240s video), otherwise delete it. Never raises."""
        from backend.gpu_preferences import boot_failure_threshold_s, boot_failure_threshold_video_s
        _limit_s = float(boot_failure_threshold_video_s() if purpose == "video" else boot_failure_threshold_s())
        gpu, cloud_type, pid, cost, proxy = loser[0], loser[1], loser[2], float(loser[3] or 0.0), loser[4]
        label = str(gpu.get("label") or gpu.get("id") or "?")
        t0 = time.monotonic()
        self._bg_boot_set(pid, gpu=label, purpose=purpose, kind="runner_up", stage="booting",
                          started_at=time.time(), limit_s=_limit_s, ended_at=None, result_text="Booting in the background (kept from the GPU race)")
        # Not part of the session pod set: the winner's terminate must not touch it. It stays in
        # _SESSION_POD_IDS (exit failsafe) and app close deletes it (task cancel + account sweep).
        self._all_pod_ids.discard(pid)
        _SESSION_POD_IDS.add(pid)
        try:
            from backend.pod_logs_archive import start as _archive_start
            _archive_start(pid)
        except Exception:
            pass
        _park_seq_start = int(getattr(self, "_terminate_all_parked_seq", 0))
        ready = False
        try:
            async with httpx.AsyncClient(timeout=5.0) as hc:
                while time.monotonic() - t0 < _limit_s:
                    if self._shutting_down or pid in _ENDED_POD_IDS:
                        break
                    try:
                        r = await hc.get(f"{proxy}/api/system_stats")
                        if r.status_code == 200:
                            ready = True
                            break
                    except Exception:
                        pass
                    await asyncio.sleep(3.0)
            _el = time.monotonic() - t0
            if not ready and pid in _ENDED_POD_IDS:
                logger.info("[PodManager] RACE RUNNER-UP %s (%s): the pod was ended on purpose after %.0f s - no boot failure recorded.", pid, label, _el)
                self._all_pod_ids.discard(pid)
                self._bg_boot_set(pid, stage="deleted", result_text="Ended before it was ready")
                return
            if not ready:
                logger.info("[PodManager] RACE RUNNER-UP %s (%s): ComfyUI not ready after %.0f s (limit %.0f s) — terminating it.", pid, label, _el, _limit_s)
                if not self._is_training_pod and not self._shutting_down:
                    try:
                        from backend.gpu_stats import record_boot_failure
                        from backend.gpu_cooldowns import record_outcome
                        record_boot_failure(gpu.get("id"), cloud_type, None, media=purpose or "image")
                        record_outcome(gpu.get("id"), cloud_type, ok=False,
                                       reason=f"runner-up ComfyUI not ready after {_el:.0f} s")
                    except Exception as _gs_exc:
                        logger.info("[PodManager] Runner-up boot-failure gpu_stats record failed (%s) — stats only.", _gs_exc)
                try:
                    from backend.pod_logs_archive import flush_now as _archive_flush, stop as _archive_stop
                    await asyncio.wait_for(_archive_flush(pid), timeout=4.0)
                except Exception:
                    pass
                await self._delete_one_pod(pid)
                try:
                    from backend.pod_logs_archive import stop as _archive_stop
                    await asyncio.wait_for(_archive_stop(pid), timeout=4.0)
                except Exception:
                    pass
                _SESSION_POD_IDS.discard(pid)
                self._bg_boot_set(pid, stage="deleted", result_text=f"Not ready after {_el:.0f} s (limit {_limit_s:.0f} s) - deleted")
                return
            if (self.race_swap_enabled and self.state.pod_id and self.state.pod_id != pid
                    and not self.state.comfy_ready
                    and self.state.status in ("starting", "running", "creating", "booting")):
                old_pid = self.state.pod_id
                old_gpu_id = self.state.gpu_id
                old_gpu_label = self.state.gpu_label or str(old_gpu_id or "?")
                old_cloud = self.state.cloud_type or ""
                old_cost = float(self.state.cost_per_hr or 0.0)
                old_proxy = self.state.proxy_base_url or ""
                logger.info(
                    "[PodManager] RACE SWAP: runner-up %s (%s @%s) became ready first in %.0f s while %s was still %s — promoting to active pod.",
                    pid, label, cloud_type, _el, old_pid, self.state.status,
                )
                if old_cost:
                    pod_managers.shared.background_rates[old_pid] = old_cost   # still billing
                pod_managers.shared.background_rates.pop(pid, None)            # now the session pod
                _bg_entry = self._background_boots.get(pid) or {}
                _swap_started = float(_bg_entry.get("started_at") or (time.time() - _el))
                self.state.pod_id = pid
                self.state.gpu_id = gpu.get("id")
                self.state.gpu_label = label
                self.state.cloud_type = cloud_type
                self.state.cost_per_hr = cost
                self.state.proxy_base_url = proxy
                self.state.status = "running"
                self.state.comfy_ready = True
                self.state.ready_at = time.time()
                self.state.created_at = _swap_started
                self.state.running_since = _swap_started
                self.state.vram_gb = self._infer_vram_gb(str(gpu.get("id") or ""), label)
                self._all_pod_ids.add(pid)
                self._boot_recorded_pod_ids.add(pid)
                self._background_boots.pop(pid, None)
                self._runner_up_tasks.pop(pid, None)
                self._parked_pods = [e for e in self._parked_pods if e.get("pod_id") != pid]
                if not self._is_training_pod:
                    try:
                        from backend.gpu_stats import record_boot
                        from backend.gpu_cooldowns import record_outcome
                        record_boot(gpu.get("id"), cloud_type, _el, media=purpose or "image")
                        record_outcome(gpu.get("id"), cloud_type, ok=True,
                                       reason=f"runner-up promoted: ready in {_el:.0f} s")
                    except Exception as _gs_exc:
                        logger.info("[PodManager] Promoted runner-up gpu_stats record failed (%s) — stats only.", _gs_exc)
                # The replaced pod gets its new owner here, before the first await: this is the only place that decides
                # whether it boots on and parks (parking on) or is deleted.
                if (self.park_enabled and self.park_race_losers and not self._is_training_pod
                        and not self._fast_boot_volume and not self._shutting_down):
                    logger.info("[PodManager] RACE SWAP: parking is ON - the replaced pod %s (%s) keeps booting in the background, then parks.", old_pid, old_gpu_label)
                    _old_loser = ({"id": old_gpu_id, "label": old_gpu_label}, old_cloud, old_pid, old_cost, old_proxy)
                    self._runner_up_tasks[old_pid] = self._task(self._runner_up_boot_and_park(
                        _old_loser, disk_gb=disk_gb, models_list=models_list, template_id=template_id, purpose=purpose,
                    ))
                else:
                    logger.info("[PodManager] RACE SWAP: park_enabled=%s, park_race_losers=%s - deleting the replaced pod %s (%s).", self.park_enabled, self.park_race_losers, old_pid, old_gpu_label)
                    self._all_pod_ids.discard(old_pid)
                    self._task(self._delete_one_pod(old_pid))
                try:
                    await self._broadcast_parked_updated()
                    _swap_data = self.state.to_dict()
                    _swap_data["message"] = f"Swapped to {label} — it finished booting first."
                    await self._broadcast_event({"type": "pod_status", "data": _swap_data})
                    await self._broadcast_event({
                        "type": "pod_progress",
                        "data": {
                            "pod_id": pid,
                            "phase": "ready",
                            "stage": "ready",
                            "detail": f"Swapped to {label} — pod startup complete.",
                            "percent": 100,
                            "done": True,
                        },
                    })
                except Exception as _bc_exc:   # a display problem must not reach the delete handler below
                    logger.warning("[PodManager] RACE SWAP: could not tell the page about the swap to %s: %s", pid, _bc_exc)
                return
            self._bg_boot_set(pid, stage="parking", result_text=f"Ready after {_el:.0f} s - parking it")
            logger.info("[PodManager] RACE RUNNER-UP %s (%s): ComfyUI ready after %.0f s (limit %.0f s) — parking it.", pid, label, _el, _limit_s)
            if pid not in self._boot_recorded_pod_ids:
                self._boot_recorded_pod_ids.add(pid)
                if not self._is_training_pod:
                    try:
                        from backend.gpu_stats import record_boot
                        from backend.gpu_cooldowns import record_outcome
                        record_boot(gpu.get("id"), cloud_type, _el, media=purpose or "image")
                        record_outcome(gpu.get("id"), cloud_type, ok=True,
                                       reason=f"runner-up ready in {_el:.0f} s and parked")
                    except Exception as _gs_exc:
                        logger.info("[PodManager] Runner-up gpu_stats record failed (%s) — stats only.", _gs_exc)
            # PRE-PARK GUARD: custom-node installation must be complete; the runner-up window still applies.
            _setup = await self._wait_setup_complete_before_park(pid, deadline_mono=t0 + _limit_s)
            if _setup == "aborted":
                logger.info("[PodManager] RACE RUNNER-UP %s (%s): app closing or parked pods cleared during the setup check - deleting it.", pid, label)
                try:
                    from backend.pod_logs_archive import flush_now as _archive_flush, stop as _archive_stop
                    await asyncio.wait_for(_archive_flush(pid), timeout=4.0)
                except Exception:
                    pass
                await self._delete_one_pod(pid)
                try:
                    from backend.pod_logs_archive import stop as _archive_stop
                    await asyncio.wait_for(_archive_stop(pid), timeout=4.0)
                except Exception:
                    pass
                _SESSION_POD_IDS.discard(pid)
                self._bg_boot_set(pid, stage="deleted", result_text="Deleted while parking (app closing or parked pods cleared)")
                return
            # Let the first-boot /workspace sync finish (same wait as stop_pod_to_pool, max 45 s).
            try:
                async with httpx.AsyncClient(timeout=8.0) as sc:
                    _dl = time.monotonic() + 45.0
                    while time.monotonic() < _dl and not self._shutting_down:
                        lr = await sc.get(f"https://{pid}-{STATUS_PORT}.proxy.runpod.net/bootstraplog")
                        if lr.status_code != 200:
                            break
                        txt = lr.text or ""
                        if ("PERSIST: background sync to /workspace complete" in txt or "PERSIST MODE: /workspace cache ready" in txt
                                or "WARNING: background sync to /workspace failed" in txt or "PERSIST: starting background sync" not in txt):
                            break
                        await asyncio.sleep(3.0)
            except Exception:
                pass
            try:
                from backend.pod_logs_archive import flush_now as _archive_flush
                await asyncio.wait_for(_archive_flush(pid), timeout=4.0)
            except Exception:
                pass
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(f"{REST_URL}/pods/{pid}/action", json={"action": "stop"},
                                         headers={"Authorization": f"Bearer {RUNPOD_API_KEY}"})
            if resp.status_code >= 400:
                raise RuntimeError(f"HTTP {resp.status_code}: {_redact(resp.text[:300])}")
            pod_managers.shared.background_rates.pop(pid, None)   # stopped: no longer billed for a GPU
            if self._shutting_down or int(getattr(self, "_terminate_all_parked_seq", 0)) != _park_seq_start:
                logger.info("[PodManager] RACE RUNNER-UP %s: terminate-all ran while it was parking — deleting it.", pid)
                try:
                    from backend.pod_logs_archive import flush_now as _archive_flush, stop as _archive_stop
                    await asyncio.wait_for(_archive_flush(pid), timeout=4.0)
                except Exception:
                    pass
                await self._delete_one_pod(pid)
                try:
                    from backend.pod_logs_archive import stop as _archive_stop
                    await asyncio.wait_for(_archive_stop(pid), timeout=4.0)
                except Exception:
                    pass
                _SESSION_POD_IDS.discard(pid)
                self._bg_boot_set(pid, stage="deleted", result_text="Deleted while parking (parked pods were cleared)")
                return
            self._parked_pods = [e for e in self._parked_pods if e.get("pod_id") != pid]
            self._parked_pods.append({
                "pod_id": pid, "gpu_id": gpu.get("id"), "gpu_label": label,
                "vram_gb": self._infer_vram_gb(str(gpu.get("id") or ""), label),
                "disk_gb": int(disk_gb), "models": list(models_list), "parked_at": time.time(),
                "cloud_type": cloud_type, "cost_per_hr": cost,
                "hourly_storage_usd": round(max(0, int(disk_gb)) * 0.20 / 730.0, 4), "template_id": template_id,
                "purpose": purpose,
            })
            self._bg_boot_set(pid, stage="parked", result_text=f"Parked and ready for {purpose} jobs")
            self._last_park_activity_ts = time.time()
            logger.info("[PodManager] RACE RUNNER-UP %s (%s) parked in the pool (%d parked total).", pid, label, len(self._parked_pods))
            await self._broadcast_parked_updated()
        except asyncio.CancelledError:
            logger.warning("[PodManager] RACE RUNNER-UP %s: task cancelled — deleting the pod.", pid)
            self._bg_boot_set(pid, stage="deleted", result_text="Cancelled - deleted")
            try:
                await asyncio.shield(self._delete_one_pod(pid))   # forgets the id only once confirmed
            except BaseException:
                pass
            raise
        except Exception as exc:
            logger.error("[PodManager] RACE RUNNER-UP %s could not be parked (%s) — terminating it to guarantee $0 idle cost.", pid, exc)
            self._bg_boot_set(pid, stage="deleted", result_text=f"Could not be parked ({str(exc)[:80]}) - deleted")
            try:
                await self._delete_one_pod(pid)
                _SESSION_POD_IDS.discard(pid)
            except Exception as exc2:
                logger.error("[PodManager] RACE RUNNER-UP %s delete failed (%s) — terminate it from the Pod panel.", pid, exc2)
        finally:
            self._runner_up_tasks.pop(pid, None)

    async def _wait_setup_complete_before_park(self, pid: str, *, deadline_mono: float | None = None,
                                               abort_cb: Any = None) -> str:
        """PRE-PARK CHECK (2026-12-22): a QUICK look (a few tries over ~10 s, only to ride out network hiccups)
        at the pod's full bootstrap log for "custom nodes installed at". Returns "installed", "unconfirmed"
        (marker not found / log unreadable - the caller parks anyway, with a warning logged here) or "aborted".
        It never waits for the install and never causes a termination. deadline_mono only shortens the check."""
        t_start = time.monotonic()
        found = "nothing read"
        for attempt in range(1, 5):
            if self._shutting_down or (abort_cb is not None and abort_cb()):
                return "aborted"
            try:
                async with httpx.AsyncClient(timeout=6.0) as sc:
                    # ?offset=0 returns the log from its FIRST byte (up to 512 KB); the plain URL returns only the
                    # last 8000 characters, which hid the marker once later setup output pushed it out (2026-12-21).
                    lr = await sc.get(f"https://{pid}-{STATUS_PORT}.proxy.runpod.net/bootstraplog?offset=0")
                if lr.status_code == 200:
                    txt = lr.text or ""
                    if "custom nodes installed at" in txt:
                        logger.info("[PodManager] Pre-park setup check for %s: found marker 'custom nodes installed at' in the bootstrap log (%d chars read, try %d) - safe to park.", pid, len(txt), attempt)
                        return "installed"
                    found = f"HTTP 200, {len(txt)} chars read, marker absent"
                else:
                    found = f"HTTP {lr.status_code}"
            except Exception as exc:
                found = f"unreachable ({exc})"
            if deadline_mono is not None and time.monotonic() >= deadline_mono:
                break
            if attempt < 4:
                await asyncio.sleep(3.0)
        logger.warning("[PodManager] could not confirm custom nodes finished installing on %s (expected marker 'custom nodes installed at', found %s after %.0f s) - parking anyway; if it wakes missing nodes it is replaced.",
                       pid, found, time.monotonic() - t_start)
        return "unconfirmed"

    @_session_bound
    async def stop_pod_to_pool(self, reason: str = "parked", setup_deadline: float | None = None) -> PodState:
        """Stop the active RunPod pod (preserving /workspace) and record it in _parked_pods."""
        parking: list[str] = []   # the pod this call marked as parking
        try:
            return await self._park_active_pod(reason, setup_deadline, parking)
        finally:
            for _pid in parking:
                self._shared.parking_pod_ids.discard(_pid)
                if self._parking_pod_id == _pid:
                    self._parking_pod_id = None

    async def _park_active_pod(self, reason: str, setup_deadline: float | None, parking: list[str]) -> PodState:
        self.cancel_keep_warm(f"parking ({reason})")
        pid = self.state.pod_id
        if not pid or self.state.status in ("offline", "idle", "terminating"):
            return self.state
        if (
            not self.state.parkable
            or self._is_training_pod
            or self.state.provider != "runpod_pod"
            or self._fast_boot_volume
        ):
            return await self.terminate_pod(reason=reason)

        gpu_id = self.state.gpu_id
        gpu_label = self.state.gpu_label
        cloud_type = self.state.cloud_type
        cost_per_hr = float(self.state.cost_per_hr or 0.0)
        disk_gb = int(self.state.disk_alloc_gb or 20)
        vram_gb = self._infer_vram_gb(gpu_id, gpu_label)
        template_id = self.state.template_id
        self.record_pod_models([
            str(m.get("filename") or (m.get("url") or "").rsplit("/", 1)[-1]).strip()
            for m in (self.state.boot_models or [])
        ])
        models_list = list(self._current_pod_models)

        _park_seq_start = int(getattr(self, "_terminate_all_parked_seq", 0))
        self._parking_pod_id = pid
        self._shared.parking_pod_ids.add(pid)
        parking.append(pid)
        self._deliberate_park_ts = time.time()   # the boot watcher must not call this park a crash
        # PRE-PARK GUARD: never park a pod whose custom-node installation is still running.
        _setup = await self._wait_setup_complete_before_park(
            pid, deadline_mono=setup_deadline,
            abort_cb=lambda: int(getattr(self, "_terminate_all_parked_seq", 0)) != _park_seq_start)
        # Wait briefly if the first-boot background sync to /workspace is still running
        # so stopping the pod never cuts off an in-progress /ComfyUI -> /workspace copy.
        _sync_wait_deadline = time.time() + 45.0
        try:
            async with httpx.AsyncClient(timeout=8.0) as _sc:
                while time.time() < _sync_wait_deadline:
                    if int(getattr(self, "_terminate_all_parked_seq", 0)) != _park_seq_start:
                        break
                    _lr = await _sc.get(f"https://{pid}-{STATUS_PORT}.proxy.runpod.net/bootstraplog")
                    if _lr.status_code == 200:
                        _txt = _lr.text or ""
                        if (
                            "PERSIST: background sync to /workspace complete" in _txt
                            or "PERSIST MODE: /workspace cache ready" in _txt
                            or "WARNING: background sync to /workspace failed" in _txt
                        ):
                            break
                        if "PERSIST: starting background sync" not in _txt:
                            break
                    else:
                        break
                    await asyncio.sleep(3.0)
        except Exception:
            pass

        logger.info("[PodManager] Parking pod %s (%s, %d GB disk, %d model(s)) — reason: %s.", pid, gpu_label or gpu_id, disk_gb, len(models_list), reason)
        try:
            from backend.pod_logs_archive import flush_now as _archive_flush
            await asyncio.wait_for(_archive_flush(pid), timeout=4.0)
        except Exception:
            pass
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(
                    f"{REST_URL}/pods/{pid}/action",
                    json={"action": "stop"},
                    headers={"Authorization": f"Bearer {RUNPOD_API_KEY}"},
                )
            if resp.status_code == 404:
                logger.warning("[PodManager] Pod %s was already gone (404) when trying to park — clearing state.", pid)
                for task in (self._poll_task, self._watchdog_task, getattr(self, "_live_dl_task", None)):
                    if task and not task.done():
                        task.cancel()
                self._poll_task = None
                self._watchdog_task = None
                self._live_dl_task = None
                self._all_pod_ids.discard(pid)
                _SESSION_POD_IDS.discard(pid)
                self._current_pod_models = []
                self.state = PodState(status="idle", pod_id=None)
                await self._broadcast_parked_updated()
                await self._broadcast_event({"type": "pod_status", "data": self.state.to_dict()})
                return self.state
            if resp.status_code >= 400:
                raise RuntimeError(f"HTTP {resp.status_code}: {_redact(resp.text[:300])}")
        except Exception as exc:
            logger.error("[PodManager] Failed to stop pod %s for parking (%s) — terminating it to guarantee $0 idle cost.", pid, exc)
            return await self.terminate_pod(reason=f"park failed ({reason})")

        for task in (self._poll_task, self._watchdog_task, getattr(self, "_live_dl_task", None)):
            if task and not task.done():
                task.cancel()
        self._poll_task = None
        self._watchdog_task = None
        self._live_dl_task = None

        try:
            from backend.pod_logs_archive import flush_now as _archive_flush, stop as _archive_stop
            await asyncio.wait_for(_archive_flush(pid), timeout=3.0)
            await asyncio.wait_for(_archive_stop(pid), timeout=3.0)
        except Exception:
            pass

        self._all_pod_ids.discard(pid)
        self._shared.parking_pod_ids.discard(pid)
        if self._parking_pod_id == pid:
            self._parking_pod_id = None
        if int(getattr(self, "_terminate_all_parked_seq", 0)) != _park_seq_start:
            logger.info("[PodManager] Terminate-all parked ran while pod %s was parking — terminating %s instead of keeping it parked.", pid, pid)
            await self._delete_one_pod(pid)
            _SESSION_POD_IDS.discard(pid)
            self._current_pod_models = []
            self._creating = False
            self.state = PodState(status="idle", pod_id=None)
            await self._broadcast_parked_updated()
            await self._broadcast_event({"type": "pod_status", "data": self.state.to_dict()})
            return self.state
        self._parked_pods = [p for p in self._parked_pods if p.get("pod_id") != pid]
        hourly_storage = round(max(0, disk_gb) * 0.20 / 730.0, 4)
        self._parked_pods.append({
            "pod_id": pid,
            "gpu_id": gpu_id,
            "gpu_label": gpu_label,
            "vram_gb": vram_gb,
            "disk_gb": disk_gb,
            "models": models_list,
            "parked_at": time.time(),
            "cloud_type": cloud_type,
            "cost_per_hr": cost_per_hr,
            "hourly_storage_usd": hourly_storage,
            "template_id": template_id,
            "purpose": str(getattr(self, "_pod_purpose", "image") or "image"),
            "session_id": str(self.session_id or ""),
        })
        self._last_park_activity_ts = time.time()
        self._last_pod_end_ts = time.time()
        self._current_pod_models = []
        self._creating = False
        self.state = PodState(status="idle", pod_id=None)
        try:
            from backend.generation_queue import generation_queue
            generation_queue._pod_confirmed_visible.pop(pid, None)
        except Exception:
            pass
        logger.info(
            "[PodManager] Pod %s parked in pool (%d parked total, storage ~$%.4f/hr).",
            pid, len(self._parked_pods), sum(float(p.get("hourly_storage_usd") or 0.0) for p in self._parked_pods),
        )
        await self._broadcast_parked_updated()
        await self._broadcast_event({"type": "pod_status", "data": self.state.to_dict()})
        return self.state

    async def _compute_vram_floor(
        self,
        *,
        models: list[dict[str, str]],
        per_job_sets: list[list[dict[str, Any]]] | None = None,
        per_job_resolutions: list[tuple[int, int] | None] | None = None,
        per_job_frames: list[int | None] | None = None,
        min_vram_gb: float = 0.0,
    ) -> float:
        """Minimum GPU VRAM (GB) the requested models/jobs need (shared by wake-up and keep-warm reuse)."""
        eff_min_vram = float(min_vram_gb or 0.0)
        if models or per_job_sets:
            try:
                await self._resolve_floor_sizes([models] + [s for s in (per_job_sets or []) if s])
            except Exception:
                pass
            try:
                if models and per_job_sets:
                    _res_list = per_job_resolutions or []
                    _fr_list = per_job_frames or []
                    _live_sets = [s for s in per_job_sets if s]
                    floors = [
                        _vram_floor_for_set(
                            s,
                            resolution=(_res_list[i] if i < len(_res_list) else None),
                            frames=(_fr_list[i] if i < len(_fr_list) else None),
                        )
                        for i, s in enumerate(_live_sets)
                    ]
                    floors = [f for f in floors if f[0] > 0]
                    if floors:
                        eff_min_vram = max(eff_min_vram, max(floors, key=lambda f: f[0])[0])
                elif models:
                    eff_min_vram = max(eff_min_vram, _vram_floor_for_set(models)[0] or 0.0)
            except Exception:
                pass
        return eff_min_vram

    async def _keep_warm_pod_too_small(self, **floor_kwargs: Any) -> bool:
        """True (after parking the warm pod) when the new request needs more VRAM than the warm pod has."""
        try:
            need = await self._compute_vram_floor(**floor_kwargs)
            have = self._infer_vram_gb(self.state.gpu_id, self.state.gpu_label)
        except Exception as exc:
            logger.info("[PodManager] Keep-warm VRAM check failed (%s) — reusing the warm pod as before.", exc)
            return False
        if need > 0 and have > 0 and have < need:
            logger.info(
                "[PodManager] Keep-warm reuse check: expected >= %.0f GB VRAM, warm pod has %.0f GB — parking it and launching a fresh pod.",
                need, have,
            )
            await self.stop_pod_to_pool(reason="warm pod too small for the new request")
            return True
        return False

    async def _wake_claimed(self, pid: str, on_boot: Optional[Any], stop_seq: Optional[int] = None) -> Optional[tuple[dict[str, Any], float]]:
        """Claim one parked pod and ask RunPod to start it.

        Returns (pod, request time) once it runs with a GPU; the caller adopts it with no await
        in between. None = try the next one (the pod went back to the pool, or is gone).
        Raises when the parked pods were cleared meanwhile: that pod is deleted first.
        Raises when the user pressed Stop: the pod goes back to parked (deleted if it cannot).
        """
        self._refuse_if_stopping()
        entry = self._shared.claim(pid, self.session_id)
        if entry is None:
            logger.info("[PodManager] Parked pod %s is already taken or gone — trying the next one (session '%s').", pid, self.session_id)
            return None
        seq = self._terminate_all_parked_seq
        start_requested = False
        if stop_seq is None:
            stop_seq = self._user_stop_seq

        async def _stop_if_cleared() -> None:
            if self._terminate_all_parked_seq == seq and not self._stopping():
                if not self._user_stopped_since(stop_seq):
                    return
                logger.warning("[PodManager] Stop was pressed while pod %s was being woken for session '%s' — not adopting it.", pid, self.session_id)
                if start_requested:
                    await asyncio.shield(_abandon())
                else:
                    self._shared.release(pid, put_back=True)
                raise RuntimeError(_RESUME_STOPPED_MSG)
            logger.warning("[PodManager] Parked pods were cleared while pod %s was being woken for session '%s' — deleting it.", pid, self.session_id)
            ok = await self._delete_one_pod(pid)
            self._shared.release(pid, put_back=ok is not True)
            if ok is True:
                _SESSION_POD_IDS.discard(pid)
            await self._broadcast_parked_updated()
            raise RuntimeError("Pod resume cancelled: the parked pods were cleared." if ok is True else
                               f"Pod resume cancelled, but pod {pid} could not be deleted — check the RunPod console.")

        async def _stop_action() -> int:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    f"{REST_URL}/pods/{pid}/action",
                    json={"action": "stop"},
                    headers={"Authorization": f"Bearer {RUNPOD_API_KEY}"},
                )
            return resp.status_code

        async def _back_to_sleep() -> None:
            """Giving up on this pod after the start was sent: make sure it does not keep billing.
            One that will not stop and really runs cannot be parked, so it is deleted."""
            why = ""
            try:
                code = await _stop_action()
                if code < 400:
                    return
                why = f"HTTP {code}"
            except Exception as exc:
                why = str(exc) or type(exc).__name__
            try:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    gresp = await client.get(f"{REST_URL}/pods/{pid}", headers={"Authorization": f"Bearer {RUNPOD_API_KEY}"})
                pod = gresp.json() if gresp.status_code < 400 else {}
                desired = str(pod.get("status") or pod.get("desiredStatus") or "").upper() or f"HTTP {gresp.status_code}"
            except Exception as exc:
                desired = f"unknown ({exc})"
            if desired != "RUNNING":
                logger.warning("[PodManager] Parked pod %s: the stop was refused (%s); its status is %s (expected: not RUNNING) — kept parked.", pid, why, desired)
                return
            logger.warning("[PodManager] Parked pod %s is RUNNING and would not stop (%s) — deleting it so it does not bill.", pid, why)
            ok = await self._delete_one_pod(pid)
            if ok is not True:
                pod_managers.shared.background_rates[pid] = float(entry.get("cost_per_hr") or 0.0)   # may still bill
            self._shared.release(pid, put_back=ok is not True)
            if ok is True:
                _SESSION_POD_IDS.discard(pid)
            await self._broadcast_parked_updated()

        async def _abandon() -> None:
            # Cancelled mid wake-up: stop it again and keep it parked; delete it if it will not stop.
            try:
                code = await _stop_action()
            except Exception as exc:
                logger.warning("[PodManager] Could not stop pod %s after a cancelled wake-up (%s).", pid, exc)
                code = 599
            if code == 404:
                self._shared.release(pid, put_back=False)
                _SESSION_POD_IDS.discard(pid)
            elif code >= 400 or self._terminate_all_parked_seq != seq or self._stopping():
                ok = await self._delete_one_pod(pid)
                if ok is not True:
                    pod_managers.shared.background_rates[pid] = float(entry.get("cost_per_hr") or 0.0)   # may still bill
                self._shared.release(pid, put_back=ok is not True)
                if ok is True:
                    _SESSION_POD_IDS.discard(pid)
            else:
                pod_managers.shared.background_rates.pop(pid, None)
                self._shared.release(pid, put_back=True)
            await self._broadcast_parked_updated()

        try:
            if on_boot:
                try:
                    await on_boot(1, f"Resuming parked pod {entry.get('gpu_label') or pid}…", "active")
                except Exception:
                    pass
            await _stop_if_cleared()
            # SPENDING LIMIT: a wake-up starts billing too. No room = leave it parked.
            _spend_done()
            await self._spend_refresh()
            _price = float(entry.get("cost_per_hr") or 0.0)
            if not _spend_take(_price):
                logger.info("[PodManager] Parked pod %s not woken: it needs $%.2f/h, room under the spending limit is $%.2f/h.",
                            pid, _price, max(0.0, pod_managers.shared.spend.room(pod_managers.app_spend_rate())))
                return None
            _wake_req_ts = time.time()
            with self._inflight():
                try:
                    start_requested = True
                    async with httpx.AsyncClient(timeout=20.0) as client:
                        resp = await client.post(
                            f"{REST_URL}/pods/{pid}/action",
                            json={"action": "start"},
                            headers={"Authorization": f"Bearer {RUNPOD_API_KEY}"},
                        )
                except Exception as exc:
                    logger.warning("[PodManager] Parked pod %s GPU busy — leaving parked and trying next (%s).", pid, exc)
                    await _stop_if_cleared()
                    if not isinstance(exc, httpx.ConnectError):
                        await _back_to_sleep()   # RunPod may have started it without replying
                    return None

                if resp.status_code == 404:
                    logger.info("[PodManager] Parked pod %s no longer exists (404) — removing from parked pool.", pid)
                    self._shared.release(pid, put_back=False)
                    _SESSION_POD_IDS.discard(pid)
                    await self._broadcast_parked_updated()
                    return None
            await _stop_if_cleared()
            if resp.status_code >= 400:
                logger.warning("[PodManager] Parked pod %s GPU busy — leaving parked and trying next (HTTP %d: %s).", pid, resp.status_code, _redact(resp.text[:200]))
                return None
            started_pod: Optional[dict[str, Any]] = None
            gone = False
            zero_gpu_running = False
            for _ in range(10):
                await asyncio.sleep(2.0)
                await _stop_if_cleared()
                try:
                    async with httpx.AsyncClient(timeout=15.0) as client:
                        gresp = await client.get(
                            f"{REST_URL}/pods/{pid}",
                            headers={"Authorization": f"Bearer {RUNPOD_API_KEY}"},
                        )
                    if gresp.status_code == 404:
                        gone = True
                        break
                    if gresp.status_code >= 400:
                        continue
                    pod = gresp.json()
                    desired = str(pod.get("status") or pod.get("desiredStatus") or "").upper()
                    if desired == "TERMINATED":
                        gone = True
                        break
                    if desired == "RUNNING":
                        gpu_obj = pod.get("gpu")
                        gpu_cnt = gpu_obj.get("count") if isinstance(gpu_obj, dict) else pod.get("gpuCount")
                        has_gpu = (gpu_cnt is None or int(gpu_cnt) > 0) and (gpu_obj is not None or pod.get("gpuCount", 1) != 0)
                        if has_gpu:
                            started_pod = pod
                            break
                        zero_gpu_running = True
                        break
                    if desired in ("ERROR", "FAILED"):
                        break
                except Exception:
                    continue

            if gone:
                logger.info("[PodManager] Parked pod %s no longer exists — removing from parked pool.", pid)
                self._shared.release(pid, put_back=False)
                _SESSION_POD_IDS.discard(pid)
                await self._broadcast_parked_updated()
                return None
            await _stop_if_cleared()

            if started_pod is None:
                if zero_gpu_running:
                    logger.warning("[PodManager] Parked pod %s started with 0 GPUs — stopping it back into parked pool.", pid)
                logger.warning("[PodManager] Parked pod %s GPU busy — leaving parked and trying next.", pid)
                await _back_to_sleep()
                if pid not in self._shared.claimed:
                    return None   # it was deleted
                await _stop_if_cleared()
                return None

            self._shared.release(pid, put_back=False)   # adopted by the caller
            return started_pod, _wake_req_ts
        except asyncio.CancelledError:
            if start_requested and pid in self._shared.claimed:
                await asyncio.shield(_abandon())
            raise
        finally:
            # Any other way out leaves the pod parked (no effect once the claim has ended).
            self._shared.release(pid, put_back=True)

    @_session_bound
    @_spend_scope
    async def _try_resume_parked_pod(
        self,
        *,
        models: list[dict[str, str]],
        per_job_sets: list[list[dict[str, Any]]] | None = None,
        per_job_resolutions: list[tuple[int, int] | None] | None = None,
        per_job_frames: list[int | None] | None = None,
        min_vram_gb: float = 0.0,
        min_disk_gb: float = 0.0,
        on_boot: Optional[Any] = None,
        on_live_download: Optional[Any] = None,
        purpose: str = "image",
        stop_seq: Optional[int] = None,
    ) -> Optional[PodState]:
        """Try resuming a parked pod matching VRAM + model overlap; return ready PodState or None.
        Only parked pods whose purpose matches the request's purpose are considered (user decision 2026-12-21)."""
        self._refuse_if_stopping()
        if not self._parked_pods:
            return None
        self._resuming += 1
        try:
            return await self._resume_from_pool(
                models=models, per_job_sets=per_job_sets, per_job_resolutions=per_job_resolutions,
                per_job_frames=per_job_frames, min_vram_gb=min_vram_gb, min_disk_gb=min_disk_gb,
                on_boot=on_boot, on_live_download=on_live_download, purpose=purpose,
                stop_seq=self._user_stop_seq if stop_seq is None else stop_seq,
            )
        finally:
            self._resuming -= 1

    async def _resume_from_pool(
        self,
        *,
        models: list[dict[str, str]],
        per_job_sets: list[list[dict[str, Any]]] | None,
        per_job_resolutions: list[tuple[int, int] | None] | None,
        per_job_frames: list[int | None] | None,
        min_vram_gb: float,
        min_disk_gb: float,
        on_boot: Optional[Any],
        on_live_download: Optional[Any],
        purpose: str,
        stop_seq: int,
    ) -> Optional[PodState]:
        eff_min_vram = await self._compute_vram_floor(
            models=models,
            per_job_sets=per_job_sets,
            per_job_resolutions=per_job_resolutions,
            per_job_frames=per_job_frames,
            min_vram_gb=min_vram_gb,
        )

        req_names = {
            (str(m.get("filename") or "").strip() or str(m.get("url") or "").rsplit("/", 1)[-1]).lower()
            for m in (models or [])
            if (m.get("filename") or m.get("url"))
        }

        candidates = []
        for _pp in self._parked_pods:
            _pp_purpose = str(_pp.get("purpose") or "image")
            if _pp_purpose != purpose:
                logger.info(
                    "[PodManager] Parked pod %s (%s) is a %s pod; this request needs a %s pod — leaving it parked and untouched.",
                    _pp.get("pod_id"), _pp.get("gpu_label") or _pp.get("gpu_id") or "?", _pp_purpose, purpose,
                )
                continue
            candidates.append(_pp)
        if not candidates:
            logger.info("[PodManager] No parked %s pod exists — launching a fresh pod.", purpose)
            return None
        if eff_min_vram > 0:
            fitting = [
                p for p in candidates
                if float(p.get("vram_gb") or 0) <= 0 or float(p.get("vram_gb") or 0) >= eff_min_vram
            ]
            for _p in candidates:
                if _p not in fitting:
                    logger.info(
                        "[PodManager] Parked pod %s (%s, %.0f GB) is too small for this job (expected >= %.0f GB) — leaving it parked and untouched.",
                        _p.get("pod_id"), _p.get("gpu_label") or _p.get("gpu_id") or "?", float(_p.get("vram_gb") or 0), eff_min_vram,
                    )
            candidates = fitting
        if not candidates:
            logger.info("[PodManager] No parked pod meets the %.0f GB VRAM requirement — launching a fresh pod.", eff_min_vram)
            return None
        # Build filename -> size_mb map from request models, per_job_sets, and recipe library
        _size_by_name: dict[str, float] = {}
        try:
            from backend.recipe_library import load_library
            for _lm in (load_library().get("models") or []):
                if isinstance(_lm, dict):
                    _lfn = (str(_lm.get("filename") or "").strip() or str(_lm.get("url") or "").rsplit("/", 1)[-1]).lower()
                    if _lfn and float(_lm.get("size_mb") or 0) > 0:
                        _size_by_name[_lfn] = float(_lm.get("size_mb") or 0)
        except Exception:
            pass
        _req_all_names: set[str] = set()
        for _m_list in ([models or []] + list(per_job_sets or [])):
            for _m in (_m_list or []):
                if not isinstance(_m, dict):
                    continue
                _fn = (str(_m.get("filename") or "").strip() or str(_m.get("url") or "").rsplit("/", 1)[-1]).lower()
                if not _fn:
                    continue
                _req_all_names.add(_fn)
                if float(_m.get("size_mb") or 0) > 0:
                    _size_by_name[_fn] = float(_m.get("size_mb") or 0)

        disk_fitting = []
        for _p in candidates:
            _p_disk_gb = float(_p.get("disk_gb") or 0)
            _p_names = {str(_fn).strip().lower() for _fn in (_p.get("models") or []) if str(_fn).strip()}
            _union_names = _p_names | _req_all_names
            _combined_mb = sum(_size_by_name.get(_fn, 0.0) for _fn in _union_names)
            _combined_disk_gb = float(int((8.0 * 1024.0 + _combined_mb * 1.15) / 1024.0) + 1)
            _need_disk_gb = max(float(min_disk_gb or 0.0), _combined_disk_gb)
            if _p_disk_gb > 0 and _p_disk_gb < _need_disk_gb:
                logger.info(
                    "[PodManager] Parked pod %s (%s, %.0f GB disk) has too little disk (expected >= %.0f GB disk for existing + new models, found %.0f GB) — leaving it parked and untouched.",
                    _p.get("pod_id"), _p.get("gpu_label") or _p.get("gpu_id") or "?", _p_disk_gb, _need_disk_gb, _p_disk_gb,
                )
                continue
            disk_fitting.append(_p)
        candidates = disk_fitting
        if not candidates:
            logger.info("[PodManager] No parked pod meets the combined disk requirement — launching a fresh pod.")
            return None

        def _rank_parked(entry: dict[str, Any]) -> tuple[int, int, float]:
            vram = float(entry.get("vram_gb") or 0)
            vram_ok = 1 if (eff_min_vram <= 0 or vram >= eff_min_vram) else 0
            e_models = {str(fn).strip().lower() for fn in (entry.get("models") or [])}
            hits = len(req_names & e_models)
            return (vram_ok, hits, float(entry.get("parked_at") or 0.0))

        candidates.sort(key=_rank_parked, reverse=True)
        logger.info("[PodManager] Trying %d parked pod(s) before launching fresh (min VRAM %.0f GB).", len(candidates), eff_min_vram)

        try:
            from backend.main import _relay_boot_progress as _on_progress
        except Exception:
            _on_progress = None

        for entry in candidates:
            pid = str(entry.get("pod_id") or "")
            if not pid:
                continue
            woken = await self._wake_claimed(pid, on_boot, stop_seq)
            if woken is None:
                continue
            started_pod, _wake_req_ts = woken

            self._all_pod_ids.add(pid)
            _SESSION_POD_IDS.add(pid)
            self._node_classes_present.pop(pid, None)
            existing_models_list = list(entry.get("models") or [])
            existing_lower = {fn.strip().lower() for fn in existing_models_list}
            already_on_pod = [
                dict(m) for m in (models or [])
                if (str(m.get("filename") or "").strip() or str(m.get("url") or "").rsplit("/", 1)[-1]).lower() in existing_lower
            ]
            missing_from_pod = [
                dict(m) for m in (models or [])
                if (str(m.get("filename") or "").strip() or str(m.get("url") or "").rsplit("/", 1)[-1]).lower() not in existing_lower
            ]
            proxy_url = f"https://{pid}-{COMFYUI_PORT}.proxy.runpod.net"
            cost_hr = started_pod.get("cost") if isinstance(started_pod.get("cost"), (int, float)) else float(entry.get("cost_per_hr") or 0.0)
            self.state = PodState(
                pod_id=pid,
                template_id=entry.get("template_id"),
                status="running",
                gpu_label=str(entry.get("gpu_label") or entry.get("gpu_id") or ""),
                cost_per_hr=float(cost_hr or 0.0),
                created_at=time.time(),
                running_since=time.time(),
                last_activity=time.time(),
                proxy_base_url=proxy_url,
                comfy_ready=False,
                queued_models=_merge_model_sets(models, self.state.queued_models),
                boot_models=already_on_pod if already_on_pod else list(models),
                gpu_id=str(entry.get("gpu_id") or ""),
                cloud_type=str(entry.get("cloud_type") or ""),
                disk_alloc_gb=float(entry.get("disk_gb") or 0.0),
                boot_via_live=bool(missing_from_pod) and not already_on_pod,
                parkable=True,
            )
            _spend_done()   # the woken pod counts through the session state now
            pod_managers.shared.background_rates.pop(pid, None)
            if self._boot_clock is not None:
                self._boot_clock.attach(pid, time.time(), _wake_req_ts)
                self._boot_clock.running(pid, time.time())
            self._current_pod_models = list(existing_models_list)
            self._pod_purpose = str(entry.get("purpose") or purpose or "image")
            self._last_park_activity_ts = time.time()
            try:
                from backend.pod_logs_archive import start as _archive_start
                _archive_start(pid)
            except Exception as exc:
                logger.warning("[PodManager] Could not start pod-side log archive for resumed pod %s: %s", pid, exc)
            if on_boot:
                try:
                    await on_boot(1, f"Resumed parked pod {self.state.gpu_label or pid}", "done")
                    await on_boot(2, "Parked pod is running (billing active)", "done")
                except Exception:
                    pass
            await self._broadcast_parked_updated()
            if self._user_stopped_since(stop_seq):
                raise RuntimeError(_RESUME_STOPPED_MSG)   # the Stop already deleted the adopted pod
            self._start_session_tasks(on_live_download)
            logger.info(
                "[PodManager] Resumed parked pod %s (%s): %d requested model(s) already on /workspace, %d to live-download.",
                pid, self.state.gpu_label or pid, len(already_on_pod), len(missing_from_pod),
            )
            self._manual_terminate_ts = 0.0
            self._woken_pod_ids.add(pid)
            ready = await self.wait_until_comfy_ready(timeout=RESUME_READY_TIMEOUT_S, on_boot=on_boot, on_progress=_on_progress)
            if not ready:
                if self._shutting_down or self._manual_terminate_ts > 0:
                    # Cancelled/terminated while waking. The terminate normally already
                    # removed this pod; if it is STILL the session pod, delete it now so
                    # nothing keeps billing.
                    if str(self.state.pod_id or "") == str(pid) or pid in self._all_pod_ids:
                        logger.warning("[PodManager] Woken parked pod %s: resume cancelled (shutdown=%s, manual terminate=%s) but the pod is still tracked — terminating it to stop billing.", pid, self._shutting_down, self._manual_terminate_ts > 0)
                        try:
                            await self._delete_one_pod(pid)
                        except Exception as _del_exc2:
                            logger.warning("[PodManager] Could not delete cancelled woken pod %s: %s — check the RunPod console.", pid, _del_exc2)
                        self._all_pod_ids.discard(pid)
                        _SESSION_POD_IDS.discard(pid)
                        self._woken_pod_ids.discard(pid)
                        self._current_pod_models = []
                        self.state = PodState(status="offline")
                        await self._broadcast_event({"type": "pod_status", "data": self.state.to_dict()})
                        await self._broadcast_parked_updated()
                    raise RuntimeError("Pod resume cancelled.")
                logger.warning(
                    "[PodManager] Woken parked pod %s: expected ready within %.0f s, not ready — terminating it to stop billing.",
                    pid, RESUME_READY_TIMEOUT_S,
                )
                # wait_until_comfy_ready normally terminates the pod itself on a
                # timeout; make sure of it so a not-ready pod can never keep billing
                # while a second pod launches (double billing).
                _gone = False
                try:
                    _gone = await self._delete_one_pod(pid)
                except Exception as _del_exc:
                    logger.warning("[PodManager] Could not delete not-ready woken pod %s: %s", pid, _del_exc)
                if _gone is not True:
                    pod_managers.shared.background_rates[pid] = self.state.cost_per_hr   # may still bill
                self._all_pod_ids.discard(pid)
                _SESSION_POD_IDS.discard(pid)
                self._woken_pod_ids.discard(pid)
                self._current_pod_models = []
                self.state = PodState(status="offline")
                self._creating = True   # the launch goes on: other sessions stay blocked
                await self._broadcast_event({"type": "pod_status", "data": self.state.to_dict()})
                await self._broadcast_parked_updated()
                if self._boot_clock is not None:
                    self._boot_clock.forget_pod()  # the woken pod is gone: the GPU search goes on
                continue
            if missing_from_pod:
                try:
                    await self.download_models_live(missing_from_pod)
                except Exception as exc:
                    logger.warning("[PodManager] Live download of missing models on resumed pod %s failed (queue will retry): %s", pid, exc)
            self.state.last_activity = time.time()
            await self._broadcast_parked_updated()
            return self.state

        logger.warning("[PodManager] All %d parked pod(s) were unavailable — falling through to launch a fresh pod.", len(candidates))
        return None

    async def terminate_one_parked_pod(self, pod_id: str, reason: str = "manual delete") -> dict[str, Any]:
        """Manual user action: terminate ONE parked pod and drop it from the pool."""
        pid = str(pod_id or "").strip()
        if pid in self._shared.claimed and pid not in self._shared.deleting:
            logger.info("[PodManager] Delete parked pod %s requested (%s), but session '%s' is waking it.", pid, reason, self._shared.claimed[pid])
            return {"ok": False, "error": "That parked pod is being woken right now.", "pod_id": pid}
        entry = self._shared.claim(pid, "", deleting=True)   # no wake-up can take it while it is deleted
        if entry is None:
            logger.info("[PodManager] Delete parked pod %s requested (%s), but it is not in the parked pool (pool has: %s).",
                        pid, reason, [p.get("pod_id") for p in self._parked_pods])
            return {"ok": False, "error": "not in the parked pool", "pod_id": pid}
        logger.info("[PodManager] Deleting parked pod %s (%s) — %s.", pid, entry.get("gpu_label") or entry.get("gpu_id") or "?", reason)
        ok = False
        try:
            ok = await self._delete_one_pod(pid)
        finally:
            self._shared.release(pid, put_back=ok is not True)
        if ok is True:
            _SESSION_POD_IDS.discard(pid)
            tid = str(entry.get("template_id") or "")
            if tid:
                try:
                    async with httpx.AsyncClient(timeout=15.0) as client:
                        await client.delete(f"{REST_URL}/templates/{tid}", headers={"Authorization": f"Bearer {RUNPOD_API_KEY}"})
                except Exception:
                    pass
        else:
            logger.error("[PodManager] Could not delete parked pod %s — it stays in the pool; delete it from the RunPod console if it persists.", pid)
        await self._broadcast_parked_updated()
        return {"ok": ok is True, "pod_id": pid, "terminated": [pid] if ok is True else [], "failed": [] if ok is True else [pid]}

    async def terminate_all_parked_pods(self, reason: str = "user/shutdown") -> dict[str, Any]:
        """Terminate EVERY parked pod in parallel via DELETE /pods/{pod_id}."""
        self._terminate_all_parked_seq = int(getattr(self, "_terminate_all_parked_seq", 0)) + 1
        parked = list(self._parked_pods)
        self._parked_pods = []
        pids = [str(p.get("pod_id") or "") for p in parked if p.get("pod_id")]
        # Pods any session is parking right now. (Claimed pods are deleted by whoever holds them.)
        for in_flight in list(self._shared.parking_pod_ids):
            if in_flight not in pids:
                pids.append(in_flight)
        if not pids:
            await self._broadcast_parked_updated()
            return {"ok": True, "terminated": [], "failed": []}
        logger.info("[PodManager] Terminating %d parked pod(s) in parallel (%s): %s", len(pids), reason, pids)
        results = await asyncio.gather(*[self._delete_one_pod(pid) for pid in pids], return_exceptions=True)
        terminated: list[str] = []
        failed: list[str] = []
        for pid, ok in zip(pids, results):
            if ok is True:
                terminated.append(pid)
                _SESSION_POD_IDS.discard(pid)
            else:
                failed.append(pid)
        tids = [str(p.get("template_id") or "") for p in parked if p.get("template_id")]
        if tids:
            async def _del_tpl(tid: str) -> None:
                try:
                    async with httpx.AsyncClient(timeout=15.0) as client:
                        await client.delete(f"{REST_URL}/templates/{tid}", headers={"Authorization": f"Bearer {RUNPOD_API_KEY}"})
                except Exception:
                    pass
            await asyncio.gather(*[_del_tpl(t) for t in tids], return_exceptions=True)
        await self._broadcast_parked_updated()
        return {"ok": not failed, "terminated": terminated, "failed": failed}

    async def _parked_idle_watchdog(self, check_interval: float = 60.0) -> None:
        """Auto-terminate all parked pods after parked_idle_terminate_minutes of inactivity."""
        while True:
            await asyncio.sleep(check_interval)
            try:
                if not self._parked_pods:
                    continue
                if self._shared.claimed or any(m.is_live() for m in self._peers()):
                    continue
                try:
                    from backend.generation_queue import generation_queue
                    if generation_queue.has_pending():
                        continue
                except Exception:
                    pass
                if self._last_park_activity_ts <= 0:
                    continue
                idle_s = time.time() - self._last_park_activity_ts
                limit_s = max(5, int(self.parked_idle_terminate_minutes)) * 60.0
                if idle_s >= limit_s:
                    logger.warning(
                        "[PodManager] Parked-pod idle timeout reached (%.0f min >= %d min) — terminating %d parked pod(s).",
                        idle_s / 60.0, self.parked_idle_terminate_minutes, len(self._parked_pods),
                    )
                    await self.terminate_all_parked_pods(reason="parked idle timeout")
            except Exception as exc:
                logger.info("[PodManager] Parked-pod idle watchdog error (%s).", exc)

    async def sweep_leftover_parked_pods(self) -> list[str]:
        """Startup sweep: find and terminate any stopped/exited comfy-parked-* pods on RunPod."""
        if not RUNPOD_API_KEY:
            return []
        try:
            listing = await self.list_all_pods()
        except Exception as exc:
            logger.warning("[PodManager] Startup parked-pod sweep failed to list pods: %s", exc)
            return []
        if not listing.get("ok"):
            return []
        parked_known = {str(p.get("pod_id") or "") for p in self._parked_pods}
        targets: list[str] = []
        for p in listing.get("pods") or []:
            pid = str(p.get("id") or "")
            pname = str(p.get("name") or "")
            desired = str(p.get("desired_status") or "").upper()
            if (
                pid
                and pname.startswith("comfy-parked-")
                and desired in ("EXITED", "STOPPED", "PAUSED")
                and not any(m.owns_pod(pid) for m in self._peers())
                and pid not in self._shared.claimed
                and pid not in self._shared.parking_pod_ids
                and pid not in parked_known
            ):
                targets.append(pid)
        if not targets:
            logger.info("[PodManager] Startup sweep: no leftover parked pods found.")
            return []
        if self.park_enabled:
            # ADOPT INSTEAD OF DELETE (user decision 2026-12-21): the stopped pods were already paid for
            # when the app closed, so with parking ON they join the parked pool (resume + parked-idle timer apply).
            _info = {str(p.get("id") or ""): p for p in (listing.get("pods") or [])}
            adopted: list[str] = []
            for pid in targets:
                _p = _info.get(pid) or {}
                _gpu = str(_p.get("gpu") or "")
                _disk = int(_p.get("disk_gb") or 20)
                self._parked_pods = [e for e in self._parked_pods if e.get("pod_id") != pid]
                self._parked_pods.append({
                    "pod_id": pid,
                    "gpu_id": _gpu,
                    "gpu_label": _gpu,
                    "vram_gb": self._infer_vram_gb(_gpu, _gpu),
                    "disk_gb": _disk,
                    "models": [],
                    "parked_at": time.time(),
                    "cloud_type": _p.get("cloud_type") or "SECURE",
                    "cost_per_hr": float(_p.get("cost_per_hr") or 0.0),
                    "hourly_storage_usd": round(max(0, _disk) * 0.20 / 730.0, 4),
                    "template_id": _p.get("template_id"),
                })
                _SESSION_POD_IDS.add(pid)
                adopted.append(pid)
            self._last_park_activity_ts = time.time()
            logger.warning("[PodManager] Startup sweep: parking is ON — ADOPTED %d leftover parked pod(s) into the pool instead of deleting them: %s (parked-idle timer: %s min).",
                           len(adopted), adopted, self.parked_idle_terminate_minutes)
            try:
                await self._broadcast_parked_updated()
            except Exception as _bx:
                logger.info("[PodManager] Startup sweep: parked-pool broadcast failed (%s) — adoption still done.", _bx)
            return []
        logger.warning("[PodManager] Startup sweep: parking is OFF — terminating %d leftover parked pod(s) from a previous session: %s", len(targets), targets)
        results = await asyncio.gather(*[self._delete_one_pod(pid) for pid in targets], return_exceptions=True)
        terminated = [pid for pid, ok in zip(targets, results) if ok is True]
        logger.info("[PodManager] Startup sweep: terminated %d of %d leftover parked pod(s).", len(terminated), len(targets))
        return terminated

    async def _probe_models_ready(self) -> tuple[bool, int]:
        """Ask ComfyUI which of the QUEUED model types it can see.

        Returns (reachable, model_count). The bootstrap downloads all models
        BEFORE launching ComfyUI, so once it answers at all the models should
        already be on disk — this is a confirmation, not a wait.

        FIX (2026-08-26, seen live with the Krea-2 recipe): the old probe ONLY
        checked CheckpointLoaderSimple's ckpt_name options. Recipes that use
        NON-checkpoint models (diffusion_models, text_encoders, vae, loras)
        reported "0 checkpoints" and the abort logic KILLED a perfectly healthy
        pod. Now we probe the loader node class matching EACH queued model type
        and confirm at least one of the queued filenames is visible.
        """
        # Map a queued model type to the ComfyUI loader node class whose
        # required input lists the model filenames (the canonical source).
        TYPE_TO_LOADER = {
            "checkpoints": "CheckpointLoaderSimple",   # input: ckpt_name
            "diffusion_models": "UNETLoader",          # input: unet_name
            "text_encoders": "CLIPLoader",             # input: clip_name
            "vae": "VAELoader",                        # input: vae_name
            "loras": "LoraLoader",                     # input: lora_name
            "upscale_models": "UpscaleModelLoader",    # input: model_name
            "controlnet": "ControlNetLoader",          # input: control_net_name
        }
        # The input field name each loader uses for its model list.
        LOADER_INPUT = {
            "CheckpointLoaderSimple": "ckpt_name",
            "UNetLoader": "unet_name",
            "CLIPLoader": "clip_name",
            "VAELoader": "vae_name",
            "LoraLoader": "lora_name",
            "UpscaleModelLoader": "model_name",
            "ControlNetLoader": "control_net_name",
        }

        # BOOT-SET SCOPING (fix 2026-09-24, seen live 23:41 run): the probe must
        # verify the models the BOOTSTRAP downloads (boot_models) — NOT the live
        # queue, which can gain models AFTER the launch started (a racing
        # add_model or a queue job's models). Those live-download after ComfyUI
        # is ready, so expecting them here caused false "0 checkpoints visible"
        # aborts that killed healthy boots.
        queued = self.state.boot_models or self.state.queued_models or []
        # KREA-2 RECLASSIFICATION (fix 2026-09-01, seen live 2026-08-31
        # 23:11/23:28): a Krea-2 "checkpoint" downloads to diffusion_models/
        # and is loaded via UNETLoader. Probe it as diffusion_models so the
        # boot stage-4 check confirms the file is visible where the graph
        # will look for it.
        # SHARED CLASSIFIER (fix 2026-09-24): family-aware Krea-2 detection —
        # the inline "krea2" substring missed realismByStableYogi releases, so
        # the boot probe looked for the file in models/checkpoints/ while the
        # (fixed) workflow looks in models/diffusion_models/.
        from backend.recipe_library import _is_krea2_diffusion
        queued = [
            {**m, "type": "diffusion_models"}
            if str(m.get("type") or "").lower() == "checkpoints"
            and _is_krea2_diffusion(str(m.get("filename") or ""))
            else m
            for m in queued
        ]
        # The set of model types actually queued (deduped).
        queued_types = {m.get("type") for m in queued if m.get("type")}
        # The set of expected filenames (basenames) for those types.
        expected_names = {
            (m.get("filename") or "").strip() or (m.get("url") or "").rsplit("/", 1)[-1]
            for m in queued
            if m.get("type")
        }

        # If nothing was queued, there is nothing to verify — report reachable.
        if not queued_types:
            return True, 0

        # Probe each queued type's loader node. We consider the pod ready if
        # ANY queued type's loader lists at least one of the expected files.
        for mtype in queued_types:
            loader = TYPE_TO_LOADER.get(mtype)
            if not loader:
                logger.info("[PodManager] No loader mapping for queued model type '%s' — skipping its verification.", mtype)
                continue
            input_field = LOADER_INPUT.get(loader, "ckpt_name")
            for endpoint in (f"/api/object_info/{loader}", f"/object_info/{loader}"):
                try:
                    # FRESH PER-CALL CLIENT (2026-08-26): the shared self._client
                    # never completes against the pod proxy in this process.
                    async with httpx.AsyncClient(timeout=8.0, headers=self.state.auth_headers or None) as hc:
                        resp = await hc.get(f"{self.state.proxy_base_url}{endpoint}")
                    if resp.status_code != 200:
                        logger.info("[PodManager] Model probe %s returned HTTP %d (expected 200).", endpoint, resp.status_code)
                        continue
                    data = resp.json() or {}
                    names: list = []
                    for cls in data.values():
                        try:
                            opt = (((cls.get("input") or {}).get("required") or {}).get(input_field))
                            if isinstance(opt, list) and opt and isinstance(opt[0], list):
                                names = [n for n in opt[0] if isinstance(n, str)]
                        except Exception:
                            continue
                    if names:
                        # Confirm at least one EXPECTED filename is visible.
                        visible = [n for n in names if n in expected_names]
                        if visible:
                            logger.info("[PodManager] Model probe %s: %d model(s) visible for type '%s' (e.g. %s).",
                                        endpoint, len(visible), mtype, visible[0])
                            return True, len(visible)
                        logger.info("[PodManager] Model probe %s answered but none of the expected %s file(s) are visible yet (listed %d).",
                                    endpoint, mtype, len(names))
                except Exception as exc:
                    logger.info("[PodManager] Model probe %s failed: %s.", endpoint, exc)
        return False, 0

    async def _probe_custom_nodes_ready(self, required_class_types: list[str]) -> list[str]:
        """Ask ComfyUI which of the recipe's required node class_types are MISSING.

        Returns the list of class_types ComfyUI does NOT have registered. An
        empty list means every required node is present. This catches the
        "custom node not installed" failure EARLY (right after boot) instead of
        only when the user clicks Generate and ComfyUI rejects the workflow
        with a 400 (seen live 2026-08-27: 'Text Multiline' / 'Patch Sage
        Attention' missing).

        PARALLEL PER-CLASS PROBE (speed fix 2026-11-24, measured ~14 s): the
        full /api/object_info payload carries every node and every model list
        (several MB over the pod proxy). Asking for ONE class at a time is a
        small response and the requests run together, so the check costs about
        a second instead of fourteen.
        """
        if not required_class_types:
            return []
        # PER-POD CACHE (speed fix 2026-11-26): a class type CONFIRMED present on
        # this pod stays present for the pod's whole life, so jobs 2..N skip the
        # probe round trips entirely. Keyed by pod id so a NEW pod re-probes.
        _pod_key = self.state.pod_id or ""
        _present = self._node_classes_present.setdefault(_pod_key, set())
        if all(c in _present for c in required_class_types):
            logger.info(
                "[PodManager] Custom-node probe skipped: all %d required class type(s) already confirmed present on pod %s.",
                len(required_class_types), _pod_key or "?",
            )
            return []
        from urllib.parse import quote as _quote
        missing: list[str] = []
        unverified: list[str] = []
        confirmed: list[str] = []

        async def _one(hc: "httpx.AsyncClient", cls: str) -> None:
            try:
                resp = await hc.get(f"{self.state.proxy_base_url}/api/object_info/{_quote(cls, safe='')}")
            except Exception:
                unverified.append(cls)
                return
            if resp.status_code == 404:
                missing.append(cls)
                return
            if resp.status_code != 200:
                unverified.append(cls)
                return
            try:
                data = resp.json() or {}
            except Exception:
                data = {}
            if cls not in data:
                missing.append(cls)
            else:
                confirmed.append(cls)

        try:
            async with httpx.AsyncClient(timeout=7.0, headers=self.state.auth_headers or None) as hc:
                await asyncio.gather(*[_one(hc, c) for c in required_class_types])
        except Exception as exc:
            logger.warning("[PodManager] Custom-node probe failed: %s - cannot verify nodes.", exc)
            return []
        # SAFETY NET: if EVERY class answered 404 the pod may simply not serve
        # the per-class route. Fall back to the full list instead of falsely
        # reporting every node missing (that would block generation).
        if len(missing) == len(required_class_types):
            missing = []
            confirmed = []
            try:
                async with httpx.AsyncClient(timeout=8.0, headers=self.state.auth_headers or None) as hc2:
                    resp = await hc2.get(f"{self.state.proxy_base_url}/api/object_info")
                if resp.status_code != 200:
                    logger.warning("[PodManager] Custom-node probe /api/object_info returned HTTP %d (expected 200) - cannot verify nodes.", resp.status_code)
                    return []
                data = resp.json() or {}
                missing = [cls for cls in required_class_types if cls not in data]
                confirmed = [cls for cls in required_class_types if cls in data]
            except Exception as exc:
                logger.warning("[PodManager] Custom-node probe failed: %s - cannot verify nodes.", exc)
                return []
        if unverified:
            logger.warning(
                "[PodManager] %d custom node class type(s) could NOT be verified (%s) - not treated as missing.",
                len(unverified), sorted(set(unverified)),
            )
        # Record the classes this probe CONFIRMED present so later jobs skip them.
        if confirmed:
            _present.update(confirmed)
        missing = sorted(set(missing))
        if missing:
            logger.error(
                "[PodManager] ComfyUI is MISSING %d custom node class type(s) the recipe needs: %s. "
                "Generation will be rejected until these packs are installed.",
                len(missing), missing,
            )
        return missing

    async def _model_download_size_mb(self, m: dict[str, Any]) -> float:
        """Best-known download size (MB) for ONE queued model.

        Priority: (1) the stored size_mb (from Civitai/HF metadata), (2) a HEAD
        of the URL (pre-resolved + auth headers so gated URLs answer), (3) a
        CONSERVATIVE per-type fallback. Returns 0 when the model has no URL.

        FIX (2026-08-31, seen live): the old flat 2 GB fallback under-sized a
        28.4 GB checkpoint to 2 GB, which under-sized BOTH the boot budget AND
        the container disk and killed a healthy pod mid-download. The per-type
        fallback (13 GB checkpoint / 5 GB text encoder / 1 GB small) is far
        closer to reality, and the HEAD with auth headers usually gets the real
        size anyway.
        """
        stored = m.get("size_mb") or 0.0
        if stored > 0:
            return float(stored)
        url = (m.get("url") or "").strip()
        if not url:
            return 0.0
        # SIZE CACHE (fix 2026-09-22, seen live): the SAME model is sized TWICE
        # per launch — once for the container disk, once for the boot budget —
        # and each miss costs a URL resolve + HEAD (~1-4 s). The 10:27 run spent
        # ~24 s on these HEADs BEFORE the pod was even created. Cache by URL so
        # the second pass is free, and let the callers run the passes in
        # parallel (asyncio.gather) so the slowest single HEAD sets the cost
        # instead of the sum.
        cache = getattr(self, "_model_size_cache", None)
        if cache is None:
            cache = self._model_size_cache = {}
        if url in cache:
            return cache[url]
        fname = m.get("filename") or url.rsplit("/", 1)[-1]
        mtype = (m.get("type") or "").lower()
        size_mb = 0.0
        measured = False
        try:
            # RESOLVED-URL CACHE (speed fix 2026-09-29): reuse the URL the
            # bootstrap generator already resolved for this model, so the size
            # pass does NOT re-resolve it (saves a network round-trip per model
            # per launch — seen live 22:29 run: every URL resolved twice).
            _rcache = getattr(self, "_resolved_url_cache", None) or {}
            _cached = _rcache.get(url)
            head_url = _cached or url
            headers: dict[str, str] = {}
            if is_civitai_url(url):
                if _cached is None:
                    try:
                        head_url = await resolve_final_download_url(url)
                    except Exception:
                        pass
                if CIVITAI_API_KEY:
                    headers["Authorization"] = f"Bearer {CIVITAI_API_KEY}"
            elif "huggingface.co" in url:
                if _cached is None:
                    try:
                        head_url = await resolve_hf_download_url(url)
                    except Exception:
                        pass
                if HF_TOKEN:
                    headers["Authorization"] = f"Bearer {HF_TOKEN}"
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as hc:
                r = await hc.head(head_url, headers=headers)
                cl = r.headers.get("Content-Length")
                if cl and cl.isdigit():
                    size_mb = int(cl) / (1024 * 1024)
                    measured = True
                    logger.info("[PodManager] Size HEAD for %s: HTTP %d, Content-Length=%s (%.0f MB).",
                                fname, r.status_code, cl, size_mb)
                else:
                    logger.info("[PodManager] Size HEAD for %s: HTTP %d, no Content-Length — trying a 1-byte ranged GET next.",
                                fname, r.status_code)
                if not measured:
                    # RANGED GET (2026-12-20, seen live: the Civitai CDN answered HEAD with HTTP 400 for the H3 checkpoint,
                    # so a 13 GB guess replaced the real ~21 GB). Ask for byte 0 only and read the total from Content-Range.
                    # A pre-signed CDN link can also reject our Authorization header, so retry without it. Tokens are never logged.
                    for _with_auth in ((True, False) if headers else (False,)):
                        _h = dict(headers) if _with_auth else {}
                        _h["Range"] = "bytes=0-0"
                        try:
                            async with hc.stream("GET", head_url, headers=_h) as gr:
                                _cr = gr.headers.get("Content-Range", "")
                                _tot = _cr.rsplit("/", 1)[-1].strip() if "/" in _cr else ""
                                _cl2 = gr.headers.get("Content-Length", "")
                                if _tot.isdigit():
                                    size_mb = int(_tot) / (1024 * 1024)
                                elif gr.status_code == 200 and _cl2.isdigit() and int(_cl2) > 1:
                                    size_mb = int(_cl2) / (1024 * 1024)   # server ignored Range and sent the whole file's length
                                if size_mb > 0:
                                    measured = True
                                    logger.info("[PodManager] Size lookup for %s: ranged GET %s auth -> HTTP %d, total %.0f MB (source: ranged GET).",
                                                fname, "with" if _with_auth else "without", gr.status_code, size_mb)
                                    break
                                logger.info("[PodManager] Size lookup for %s: ranged GET %s auth -> HTTP %d, no total size in the reply.",
                                            fname, "with" if _with_auth else "without", gr.status_code)
                        except Exception as _rg_exc:
                            logger.info("[PodManager] Size lookup for %s: ranged GET failed (%.80s).", fname, _rg_exc)
        except Exception as exc:
            logger.info("[PodManager] Could not HEAD %s for size (%.80s) — using per-type fallback.", url[:80], exc)
        if size_mb <= 0:
            # LIBRARY RECORD (2026-12-20): before the generic guess, use the size stored on the model's library record.
            try:
                from backend.recipe_library import get_model_entry
                _ent = get_model_entry(str(fname)) or {}
                _lib_mb = float(_ent.get("size_mb") or 0.0)
                if _lib_mb > 0:
                    size_mb = _lib_mb
                    logger.info("[PodManager] Size lookup for %s: URL gave no size — using the model library's stored size %.0f MB (source: library record).", fname, size_mb)
            except Exception as _lib_exc:
                logger.info("[PodManager] Library size lookup for %s skipped (%.80s).", fname, _lib_exc)
        if size_mb <= 0:
            logger.info("[PodManager] Size lookup for %s: no real size found anywhere — using the per-type fallback guess (source: fallback).", fname)
            # CONSERVATIVE per-type fallback (fix 2026-08-31).
            if mtype in ("diffusion_models", "checkpoints"):
                size_mb = 13.0 * 1024.0  # ~12.8 GB
            elif mtype in ("text_encoders",):
                size_mb = 5.0 * 1024.0   # ~4.8 GB
            elif mtype in ("vae", "loras", "upscale_models", "controlnet", "embeddings"):
                size_mb = 1.0 * 1024.0   # small
            else:
                size_mb = 2.0 * 1024.0
        cache[url] = size_mb
        # PERSIST MEASURED SIZE (speed fix 2026-09-29): remember a REAL HEADed
        # size so the NEXT launch skips this HEAD entirely. Flushed in one batch
        # after the disk-sizing pass (see create_pod).
        if measured:
            try:
                _pend = getattr(self, "_pending_sizes", None)
                if _pend is None:
                    _pend = self._pending_sizes = {}
                _pend[fname] = size_mb
            except Exception:
                pass
        return size_mb

    def _fill_known_model_fields(self, model_sets: list[list[dict[str, Any]]]) -> int:
        """A plan job's own model list often carries only filename + model_type (no url, no size_mb).
        Without a url the size lookup cannot run and the floor falls back to a fixed estimate
        (seen live 2026-12-20 13:18: a 20 GB checkpoint counted as 13 GB, so the clip was split
        and the card was too small). Fill url / size_mb / type on EVERY copy from the queued
        models, then the model library, matched by filename."""
        known: dict[str, dict[str, Any]] = {}
        try:
            for m in (self.state.queued_models or []):
                if isinstance(m, dict) and m.get("filename"):
                    known.setdefault(str(m["filename"]).strip().lower(), m)
            from backend.recipe_library import load_library
            for fn, rec in ((load_library().get("models") or {}).items()):
                if isinstance(rec, dict):
                    known.setdefault(str(fn).strip().lower(), rec)
        except Exception as exc:
            logger.debug("[PodManager] Could not read the queue/library to fill model fields: %s", exc)
        filled = 0
        for _set in model_sets:
            for m in _set or []:
                if not isinstance(m, dict):
                    continue
                k = known.get(str(m.get("filename") or "").strip().lower())
                if not k or k is m:
                    continue
                changed = False
                for key in ("url", "size_mb", "type"):
                    if not m.get(key) and k.get(key):
                        m[key] = k[key]
                        changed = True
                filled += 1 if changed else 0
        if filled:
            logger.info("[PodManager] Filled the missing url / size / type of %d plan model(s) from the queue and the model library (matched by filename) so the VRAM floor uses real sizes.", filled)
        return filled

    async def _resolve_floor_sizes(self, model_sets: list[list[dict[str, Any]]]) -> None:
        """Patch REAL file sizes into concurrent-load models so the VRAM floor
        never uses a STALE or missing size (a 26 GB text encoder used to be
        estimated at 5 GB, and the H3 checkpoint carried 13,312 MB from the
        recipe library while the real file is 19,999 MB — seen live 2026-11-24).
        Every concurrent-load model is HEADed and its size OVERWRITTEN with the
        real Content-Length; a stored size is kept only when the HEAD fails.
        HEADs run in parallel and each result is cached by
        _model_download_size_mb, so the later disk/boot passes are free."""
        _tasks: list[tuple[dict[str, Any], Any]] = []
        _concurrent = ("diffusion_models", "checkpoints", "text_encoders", "vae")
        for _set in model_sets:
            _normalise_model_types(_set)
        self._fill_known_model_fields(model_sets)
        for _set in model_sets:
            for _m in _set or []:
                if (str(_m.get("type") or "")).lower() not in _concurrent:
                    continue
                _tasks.append((_m, self._model_download_size_mb(_m)))
        if not _tasks:
            return
        _results = await asyncio.gather(*(t[1] for t in _tasks), return_exceptions=True)
        for (_m, _), _res in zip(_tasks, _results):
            if isinstance(_res, Exception):
                logger.debug("[PodManager] Floor size resolution failed for %s: %.80s", _m.get("filename") or "?", _res)
                continue
            if _res and _res > 0:
                _m["size_mb"] = float(_res)
        logger.info("[PodManager] Floor sizes resolved: %d concurrent-load model(s) HEADed for the VRAM floor.", len(_tasks))

    async def _estimate_total_download_mb(self) -> float:
        """Estimate the total MB of model downloads queued for this pod.

        Used to compute a FAIR boot budget (180 s base + download time) so a
        small model boots fast while a 6.6 GB model gets enough time. HEADs
        each queued model URL for its Content-Length; if a HEAD fails (some
        hosts reject HEAD), falls back to a CONSERVATIVE per-type default so
        the budget is never under-sized.

        FIX (2026-08-31, seen live): the old flat 2 GB fallback under-sized a
        28.4 GB checkpoint to 2 GB, so the boot budget (222 s) killed a healthy
        pod mid-download. Now: (1) the URL is pre-resolved (Civitai R2 / HF CDN)
        and the HEAD carries the auth headers, so gated URLs return a real
        Content-Length; (2) the fallback is per-type and conservative (13 GB for
        a checkpoint/diffusion model, 5 GB for a text encoder, 1 GB for small
        types) — never a flat 2 GB. Returns 0 when nothing is queued.
        """
        models = self.state.queued_models or []
        if not models:
            return 0.0
        # PARALLEL SIZING (fix 2026-09-22, seen live): these HEADs used to run
        # one at a time (~1-4 s each, ~10-25 s for a 5-7 model set) BEFORE the
        # pod was even created. Run them together so the slowest single HEAD
        # sets the cost instead of the sum.
        sizes = await asyncio.gather(
            *(self._model_download_size_mb(m) for m in models),
            return_exceptions=True,
        )
        total = 0.0
        for m, size_mb in zip(models, sizes):
            if isinstance(size_mb, BaseException):
                logger.warning("[PodManager] Size lookup failed for %s: %s",
                               m.get("filename") or m.get("url"), size_mb)
                size_mb = 0.0
            total += float(size_mb)
            fname = m.get("filename") or (m.get("url") or "").rsplit("/", 1)[-1]
            logger.info("[PodManager] Model %s estimated %.0f MB.", fname, size_mb)
        logger.info("[PodManager] Total queued download estimate: %.0f MB across %d model(s).", total, len(models))
        return total

    async def _poll_boot_progress(self) -> Optional[dict[str, Any]]:
        """Fetch the pod's LIVE setup-status JSON through the port-8189 proxy.

        Returns None when the reporter is not up yet (pod still booting) or
        unreachable — the readiness wait simply stays blind, as before.
        """
        if not self.state.pod_id:
            return None
        url = f"{self.status_base()}/progress.json"
        try:
            async with httpx.AsyncClient(timeout=8.0, headers=self.state.auth_headers or None) as client:
                _sent = time.time()
                resp = await client.get(url)
                _recv = time.time()
            if resp.status_code != 200:
                logger.debug("[PodManager] Boot-progress endpoint returned HTTP %d (expected 200).", resp.status_code)
                return None
            data = resp.json()
            if self._boot_clock is not None:
                self._boot_clock.report(self.state.pod_id, data, _sent, _recv)
            return data
        except Exception as exc:
            logger.debug("[PodManager] Boot-progress fetch failed (reporter may not be up yet): %s", exc)
            return None

    def _assess_boot_progress(self, progress: dict[str, Any]) -> Optional[dict[str, Any]]:
        """Turn one raw status response into a UI event (or None if unchanged).

        Also runs STALL DETECTION (user mandate 2026-08-25):
          - zero byte growth for >60 s while a download is active -> warn;
          - zero byte growth for >300 s (5 min) -> auto-terminate the pod so
            billing never runs on a stuck download ($0-idle guarantee);
          - heartbeat older than 180 s counts as stalled too (reporter died).
        """
        now = time.time()
        files = progress.get("files") or []
        known = [f for f in files if isinstance(f.get("total_mb"), (int, float)) and f.get("total_mb")]
        downloaded = sum(min(f.get("downloaded_mb") or 0, f.get("total_mb") or 0) for f in known)
        total = sum(f["total_mb"] for f in known)
        pct = int(round(100 * downloaded / total)) if total else 0
        active = [f for f in files if f.get("status") == "active"]
        speed = sum(f.get("speed_mbs") or 0 for f in active)
        eta = max((f.get("eta_seconds") or 0 for f in active), default=0)
        # Record the LIVE measured download rate so the adaptive boot budget
        # (wait_until_comfy_ready) can size itself to the pod's real speed
        # instead of a fixed 15 MB/s guess (fix 2026-08-26).
        if speed > 0:
            self._boot_measured_rate_mbs = speed

        if downloaded > self._boot_last_bytes + 0.5:
            self._boot_last_bytes = downloaded
            self._boot_last_growth = now
        # WARM-UP GRACE (fix 2026-08-25, seen live): a fresh download spends
        # its first ~30-90s in DNS/connect/TLS/first-bytes before any file
        # grows. The watcher reported "0/0 MB" + stalled=True despite the
        # download completing seconds later at 9.5 MB/s. Only consider a stall
        # if the download has been ACTIVE for >90s with no growth. Track the
        # first time we saw an active file.
        active_since = self._boot_active_since or now
        if active and self._boot_active_since is None:
            self._boot_active_since = now
            active_since = now
        elif not active:
            self._boot_active_since = None
        active_running_for = now - active_since
        stalled_since = now - self._boot_last_growth
        hb = progress.get("heartbeat")
        heartbeat_stale = isinstance(hb, (int, float)) and (now - hb > 180)
        stalled = bool(active) and active_running_for > 90 and (stalled_since > 60 or heartbeat_stale)
        terminating = bool(active) and active_running_for > 90 and stalled_since > _BOOT_STALL_TERMINATE_S

        event = {
            "stage": progress.get("stage") or "",
            "detail": progress.get("detail") or "",
            "current_file": progress.get("current_file") or "",
            "overall_percent": pct,
            "downloaded_mb": round(downloaded, 1),
            "total_mb": round(total, 1),
            "speed_mbs": round(speed, 1),
            "eta_seconds": eta,
            "stalled": stalled,
            "stall_minutes": round(stalled_since / 60, 1),
            # Wording helpers for the stall warning (text only; no timing is decided from these).
            "stall_terminate_min": round(_BOOT_STALL_TERMINATE_S / 60),
            "stall_file_percent": next(
                (int(round(100 * min(f.get("downloaded_mb") or 0, f["total_mb"]) / f["total_mb"]))
                 for f in known if f.get("name") == progress.get("current_file")), pct),
            "stall_other_steps": bool(progress.get("stage")) and str(progress.get("stage")) != "Downloading models",
            "terminating": terminating,
            "failed_files": [f.get("name") for f in files if f.get("status") == "failed"],
            # STALLED FILES (2026-09-01): names of downloads the pod-side watcher
            # flagged with "stalled": true (popup-only — the download is NOT
            # killed). The backend enriches these with model metadata before
            # broadcasting so the frontend popup knows WHICH model + URL.
            # BACKEND-DETECTED STALL (fix 2026-09-01, seen live 09:46 run): when
            # the backend's own stall detection fires (no byte growth >60s), the
            # current file must ALSO be flagged — otherwise the stall popup never
            # fires (only the yellow banner) because the pod-side watcher's
            # per-file "stalled" flag wasn't set.
            "stalled_files": [
                f.get("name") for f in files if f.get("stalled")
            ] + ([progress.get("current_file") or ""] if stalled and (progress.get("current_file") or "") and not any(f.get("stalled") for f in files) else []),
            # MODEL COUNT (user request 2026-09-26): how many of the boot model
            # files are done, so the dashboard can show "3 of 5 models".
            "files_total": len(files),
            "files_done": len([f for f in files if f.get("status") == "done"]),
        }
        # TRUE STEP TIMES (2026-12-19): seconds since the FIRST recorded stage,
        # measured on the pod's own clock (offset-free), keyed by stage label.
        _st = progress.get("stage_times") if isinstance(progress.get("stage_times"), dict) else {}
        _st = {k: v for k, v in _st.items() if isinstance(v, (int, float)) and k not in _BootClock.EXTRA_LABELS}
        if self._boot_clock is not None and self._boot_clock.pod_id and self._boot_clock.pod_id == self.state.pod_id:
            event["step_times"] = self._boot_clock.snapshot()
        if _st:
            _base = min(_st.values())
            event["stage_secs"] = {k: round(v - _base, 1) for k, v in sorted(_st.items(), key=lambda kv: kv[1])}
            # AVERAGE DOWNLOAD SPEED (2026-12-19): total model MB / the pod-clock time
            # between "Downloading models" and "Models downloaded". Recorded ONCE per
            # pod for its GPU+cloud pair (display + diagnostics only — no score/kill change).
            _dl0, _dl1 = _st.get("Downloading models"), _st.get("Models downloaded")
            if isinstance(_dl0, (int, float)) and isinstance(_dl1, (int, float)) and _dl1 > _dl0 and total > 0:
                _avg = total / (_dl1 - _dl0)
                event["download_avg_mbs"] = round(_avg, 1)
                event["download_secs"] = round(_dl1 - _dl0, 1)
                if getattr(self, "_boot_speed_recorded_for", None) != self.state.pod_id:
                    self._boot_speed_recorded_for = self.state.pod_id
                    logger.info("[PodManager] Model downloads on this pod: %.0f MB in %.0f s = %.1f MB/s average (%s, %s cloud). For reference: Secure data-center pods measured ~350-520 MB/s, Community machines ~60-120 MB/s (network probe 2026-12-19).",
                                total, _dl1 - _dl0, _avg, self.state.gpu_label or self.state.gpu_id, self.state.cloud_type or "?")
                    if not self._is_training_pod:
                        try:
                            from backend.gpu_stats import record_download_speed
                            record_download_speed(self.state.gpu_id, self.state.cloud_type, _avg, total, _dl1 - _dl0)
                        except Exception as exc:
                            logger.warning("[PodManager] Could not record the download speed: %s", exc)
        if event.get("stage"):
            self._boot_last_stage = str(event["stage"])
        if event.get("stage_secs") and event["stage_secs"] != getattr(self, "_boot_last_stage_secs", None):
            self._boot_last_stage_secs = event["stage_secs"]
            logger.info("[PodManager] Pod step times (seconds after the first step, pod clock): %s", event["stage_secs"])
        sig = (event["stage"], event["detail"], event["current_file"], pct, stalled, terminating, tuple(event["failed_files"]), tuple(event["stalled_files"]), str(event.get("step_times") or ""))
        if sig == self._boot_last_sig:
            return None  # nothing changed — do NOT spam the websocket
        self._boot_last_sig = sig
        if stalled and not self._boot_stall_warned:
            self._boot_stall_warned = True
            logger.warning(
                "[PodManager] Download looks STALLED: %s has not grown for %.1f min (warn at 1 min, auto-terminate at 5 min) while stage: %s.",
                event["current_file"] or "the download", event["stall_minutes"], event["stage"] or "(none reported)",
            )
        return event

    async def _finish_boot_clock(self) -> None:
        """Read the pod's last step marks once and send the finished step times (never blocks readiness)."""
        try:
            await self._poll_boot_progress()
            data = self.state.to_dict()
            logger.info("[PodManager] Boot step times (unix seconds, null = not seen): %s", data.get("step_times"))
            await self._broadcast_event({"type": "pod_status", "data": data})
        except Exception as exc:
            logger.debug("[PodManager] Could not send the final boot step times: %s", exc)

    @_session_bound
    async def wait_until_comfy_ready(
        self,
        timeout: float = 900.0,
        interval: float = 5.0,
        on_boot: Optional[Any] = None,
        on_progress: Optional[Any] = None,
    ) -> bool:
        """Wait until ComfyUI answers HTTP on the pod's proxy URL.

        Returns True when ready, False on timeout. Model downloads can take
        many minutes, hence the generous default timeout (15 min).

        on_boot: optional async callback (stage:int, label:str, status:str)
        streaming boot stages 2-4 to the dashboard (stage 1 was emitted by
        create_pod when the launch template was created).
        """
        async def _emit(stage: int, label: str, status: str) -> None:
            if not on_boot:
                return
            try:
                await on_boot(stage, label, status)
            except Exception as exc:
                logger.warning("[PodManager] Boot-progress callback failed for stage %d: %s", stage, exc)

        if not self.state.proxy_base_url:
            logger.warning("[PodManager] wait_until_comfy_ready called but no proxy URL exists (status=%s).", self.state.status)
            await _emit(2, "No pod address available — cannot health-check", "failed")
            return False

        # DYNAMIC HEALTH-CHECK BUDGET (user mandate 2026-08-26, revised 2026-08-26):
        # a fair boot budget is a FIXED base for ComfyUI setup (git clone +
        # `pip install -r requirements.txt`, which pulls torch and all heavy
        # deps — measured live at ~2-3 min, NOT the old 60 s) PLUS the time to
        # download the queued models at datacenter speed. The 2026-08-26 15:39
        # run proved 60 s was far too tight: an 8-model pod (5460 MB) got a
        # 278 s budget but ComfyUI was still installing when it expired, so a
        # healthy pod was killed with a FALSE "did not become ready". Base is
        # now 180 s and the download rate is a conservative 15 MB/s (25 MB/s
        # was optimistic). The DOWNLOAD-STALL auto-terminate below (5 min of
        # ZERO byte growth) remains the true money-safety guarantee and aborts
        # regardless of this cap.
        total_mb = await self._estimate_total_download_mb()
        # ADAPTIVE DOWNLOAD RATE (fix 2026-08-26): a fixed 15 MB/s guess can
        # under-size the budget on a slow community machine and kill a healthy
        # pod right as it finishes. Use the LIVE measured speed from the
        # port-8189 reporter when available (it reports speed_mbs during the
        # wait), falling back to a conservative 15 MB/s. The 5-min zero-byte
        # auto-terminate remains the true money-safety net regardless.
        measured = getattr(self, "_boot_measured_rate_mbs", 0.0)
        rate = measured if measured > 1.0 else 15.0
        download_secs = total_mb / rate if total_mb else 0.0
        # TRAINING PODS GET A 5-MINUTE BASE (user decision 2026-11-26): a training
        # pod declares NO models, so the download term is 0 and the budget would be
        # just the 180 s base — too short for a boot that installs ComfyUI + torch
        # + the trainer. A healthy training pod was killed at 180 s (false "did not
        # become ready"). Training pods get a 300 s base; generation pods keep 180.
        base_secs = 300.0 if self._is_training_pod else 180.0
        budget = base_secs + download_secs
        # Hard ceiling so the budget can never hold a pod forever.
        budget = min(budget, 1500.0)
        timeout = min(timeout, budget)
        deadline = time.time() + timeout
        # DIAGNOSTIC (2026-08-31, seen live): the caller (main.py) computed a
        # 2025 s readiness wait from the queued model sizes, but this function
        # re-estimated the download total (HEADs) and capped the budget to
        # 222 s — so a pod downloading a 28.4 GB checkpoint was killed at
        # 222 s while still booting. Log BOTH numbers so a future budget
        # mismatch is visible from the log alone.
        logger.info(
            "[PodManager] Health-checking ComfyUI at %s (dynamic budget %.0f s = %.0f s base + %.0f s for %.0f MB of model downloads at %.1f MB/s; caller requested %.0f s)...",
            self.state.proxy_base_url, timeout, base_secs, download_secs, total_mb, rate, timeout,
        )
        if timeout < 900.0:
            logger.warning(
                "[PodManager] Boot budget capped to %.0f s (below the 900 s default) — a large model set may be killed mid-download. "
                "Total download estimate was %.0f MB at %.1f MB/s (measured rate %s).",
                timeout, total_mb, rate, measured,
            )
        stage2_done = False
        _logged_overlapped_wait = False
        t_start = time.time()
        last_heartbeat = 0.0
        last_waiting_broadcast = 0.0  # throttle for the "waiting for ComfyUI" UI event (fix 2026-09-20)
        # THRESHOLD-CROSSING FAILURE WATCHDOG (user decision 2026-09-24): a
        # FAILURE is recorded at the exact moment startup passes the user's
        # boot-failure threshold (default 180 s) — WHILE THE POD IS STILL
        # RUNNING — and counts ONCE no matter what happens afterwards
        # (successful generation, error, user termination). If the pod dies
        # BEFORE the threshold it never got a fair chance: that is also a
        # failure (handled by the abort path below). The watchdog NEVER kills
        # or terminates anything — the pod keeps booting normally.
        try:
            from backend.gpu_preferences import boot_failure_threshold_s as _thr_s
            from backend.gpu_preferences import boot_failure_threshold_video_s as _thr_vid_s
            if getattr(self, "_boot_is_video", False):
                _fail_threshold_s = _thr_vid_s()
                _thr_kind = "video"
            else:
                _fail_threshold_s = _thr_s()
                _thr_kind = "image"
        except Exception:
            _fail_threshold_s = 180.0
            _thr_kind = "image"
        # TRAINING PODS (user decision 2026-11-26): never record a boot failure
        # before the training pod's own 5-minute budget — a slow-but-healthy
        # training boot must not pollute the GPU score.
        if self._is_training_pod:
            _fail_threshold_s = max(float(_fail_threshold_s), 300.0)
        _failure_recorded = False
        _orig_pod_id = self.state.pod_id or ""
        _fill_log_last = 0.0  # throttle: the fill "still setting up" line once per 60 s
        while time.time() < deadline:
            # First check of every round: everything below reads self.state, which belongs to another pod after a swap.
            if self.state.pod_id and _orig_pod_id and self.state.pod_id != _orig_pod_id:
                # The race swap hands the replaced pod to its own background watcher (or deletes it), and a
                # park or terminate takes its pod out of the session set. Only a pod nobody took is deleted here.
                if _orig_pod_id in self._all_pod_ids and _orig_pod_id not in self._runner_up_tasks:
                    logger.warning(
                        "[PodManager] Pod %s was replaced by %s and nothing else looks after it - deleting it so it cannot keep billing.",
                        _orig_pod_id, self.state.pod_id,
                    )
                    self._all_pod_ids.discard(_orig_pod_id)
                    self._task(self._delete_one_pod(_orig_pod_id))
                else:
                    logger.info(
                        "[PodManager] Pod %s was replaced by %s - its health check stops here; the replaced pod is %s.",
                        _orig_pod_id, self.state.pod_id,
                        "booting in the background, then parked" if _orig_pod_id in self._runner_up_tasks else "already parked or deleted",
                    )
                return True
            # Watchdog: cross the threshold while still booting -> ONE failure.
            # CLOCK (user request 2026-09-24): use the SAME clock the top
            # panel's active-time display uses — running_since (billing
            # start) — so "the threshold crossed" matches what the user
            # SEES. Falls back to loop start only when running_since is
            # not set yet.
            _is_runpod_pod = (self.state.provider or "runpod_pod") == "runpod_pod"
            _clock_start = self.state.running_since if self.state.running_since > 0 else t_start
            _elapsed = time.time() - _clock_start
            if _is_runpod_pod and not _failure_recorded and not self.state.comfy_ready and _elapsed >= _fail_threshold_s and (self.state.pod_id or "") not in self._woken_pod_ids:
                # FAST-BOOT FILL EXEMPTION (fix 2026-11-29, seen live): the FILL pod
                # downloads ~21 GB straight onto the volume, so it legitimately
                # exceeds the edge threshold (the user's 180 s setting). A slow fill
                # is a CDN/volume matter, not a bad node — do NOT mark it failed
                # (marking it also used to SKIP the eventual success record, leaving
                # the DC with zero successes). The pod keeps booting; a genuinely
                # dead fill still records never-ready below.
                _fb_is_fill = bool(self._fast_boot_volume) and not self._fast_boot_filled
                _emit_slow_boot = True
                if _fb_is_fill:
                    # THROTTLED (fix 2026-11-29, user report "repeatedly firing the
                    # boot-failure notification"): this is an INFO line, not a
                    # failure record — but it fired every poll and looked like a
                    # repeated error. Once a minute is enough.
                    if _fill_log_last == 0.0 or (_elapsed - _fill_log_last) >= 60.0:
                        _fill_log_last = _elapsed
                        logger.info("[PodManager] FAST BOOT FILL: still setting up at the %.0f s mark — EXPECTED for the fill pod; NOT counted as a boot failure (success records when ComfyUI is ready).", _elapsed)
                else:
                    _failure_recorded = True
                    _fail_pod_id = self.state.pod_id or ""
                    if _fail_pod_id and _fail_pod_id in self._boot_failure_recorded_pod_ids:
                        _emit_slow_boot = False
                        logger.info("[PodManager] Boot failure already recorded for pod %s — skipping duplicate boot failure record.", _fail_pod_id)
                    else:
                        if _fail_pod_id:
                            self._boot_failure_recorded_pod_ids.add(_fail_pod_id)
                        logger.warning(
                            "[PodManager] BOOT FAILURE recorded at the %.0f s mark (user %s threshold %.0f s) — ComfyUI was not ready in time. The failure counts for this GPU+cloud pair no matter what happens next (the pod keeps booting and may still generate).",
                            _elapsed, _thr_kind, _fail_threshold_s,
                        )
                        if not self._is_training_pod:
                            try:
                                from backend.gpu_cooldowns import record_outcome
                                from backend.gpu_stats import record_boot_failure
                                record_outcome(self.state.gpu_id, self.state.cloud_type, ok=False,
                                               reason=f"ComfyUI was not ready at the {_fail_threshold_s:.0f} s mark (still booting)")
                                record_boot_failure(self.state.gpu_id, self.state.cloud_type, None,
                                                    media=getattr(self.state, "media", "image") or "image")
                                # FAST-BOOT (2026-11-29): over-threshold OR never-ready is the
                                # SAME failure trial for the DC/GPU-universe (binary by
                                # threshold — identical to gpu_stats semantics).
                                self._record_dc_boot(None, False)
                            except Exception as _cd_exc:
                                logger.info("[PodManager] GPU cooldown threshold record failed (%s) — cooldowns only.", _cd_exc)
                if on_progress and _emit_slow_boot:
                    try:
                        await on_progress({
                            "type": "slow_boot",
                            "slow_boot": True,
                            "threshold_s": round(_fail_threshold_s),
                            "elapsed_s": round(_elapsed),
                            "gpu": self.state.gpu_label or self.state.gpu_id or "",
                            "cloud": self.state.cloud_type or "",
                        })
                    except Exception as exc:
                        logger.warning("[PodManager] Slow-boot callback failed: %s", exc)
                    try:
                        from backend.main import maybe_auto_retry_failed_boot
                        from backend import session_ctx
                        if await maybe_auto_retry_failed_boot(session_ctx.current(), f"boot exceeded {_fail_threshold_s:.0f} s"):
                            return False
                    except Exception as _ar_exc:
                        logger.warning("[PodManager] Auto-retry check on slow_boot failed: %s", _ar_exc)
            if self.state.status not in ("starting", "running", "creating"):
                if self.state.terminate_requested or self.state.status == "terminating":
                    logger.info("[PodManager] Health check stopped — pod was deliberately terminated (status=%s).", self.state.status)
                else:
                    logger.warning("[PodManager] Aborting health check — pod status is now %s.", self.state.status)
                    await _emit(3, f"Health check aborted — pod entered state '{self.state.status}'", "failed")
                # BOOT OUTCOME (user decision 2026-09-24, REVISED twice): a
                # session that ends BEFORE the threshold is tracked by WHO
                # ended it. A DELIBERATE terminate (user button, exit failsafe,
                # idle/auto-terminate — terminate_requested True) is NEITHER
                # success NOR failure: the user chose to end it, and their own
                # action must never pollute the GPU data. A pod CRASHING on its
                # own (RunPod reports error/offline with NO terminate request)
                # is recorded as an ERROR on the pair. A failure already
                # counted by the threshold-crossing watchdog stays counted.
                if not self.state.comfy_ready and not _failure_recorded:
                    if self.state.terminate_requested or self.state.status == "terminating":
                        logger.info(
                            "[PodManager] Boot ended before ComfyUI ready (pod is now '%s', terminate was requested) — tracked as NEITHER success NOR failure.",
                            self.state.status,
                        )
                    elif _is_runpod_pod and (
                        self.state.status == "idle"
                        or (time.time() - float(getattr(self, "_deliberate_park_ts", 0.0) or 0.0)) < 90.0
                    ):
                        logger.info(
                            "[PodManager] Boot watch ended before ComfyUI ready (pod is now '%s'; the app parked it on purpose %.0f s ago) — not a crash, no GPU error recorded.",
                            self.state.status, time.time() - float(getattr(self, "_deliberate_park_ts", 0.0) or 0.0),
                        )
                    elif _is_runpod_pod:
                        logger.warning(
                            "[PodManager] Pod CRASHED before the %.0f s threshold (pod is now '%s', no terminate was requested) — recording an ERROR on this GPU+cloud pair.",
                            _fail_threshold_s, self.state.status,
                        )
                        if not self._is_training_pod:
                            try:
                                from backend.gpu_stats import record_generation
                                record_generation(self.state.gpu_id, self.state.cloud_type, ok=False)
                            except Exception as _gs_exc:
                                logger.info("[PodManager] GPU stats crash-error record failed (%s) — stats only.", _gs_exc)
                    else:
                        logger.warning(
                            "[PodManager] %s session ended unexpectedly before ComfyUI ready (status='%s') — recording boot failure.",
                            self.state.provider, self.state.status,
                        )
                        if not self._is_training_pod:
                            try:
                                from backend.gpu_cooldowns import record_outcome
                                from backend.gpu_stats import record_boot_failure
                                record_outcome(self.state.gpu_id, self.state.cloud_type, ok=False,
                                               reason=f"session crashed ({self.state.status}) before ComfyUI ready")
                                record_boot_failure(self.state.gpu_id, self.state.cloud_type, None)
                            except Exception as _gs_exc:
                                logger.info("[PodManager] Provider crash boot-failure record failed (%s).", _gs_exc)
                return False
            if not stage2_done and self.state.status == "running":
                # Boot stage 2 of 4: RunPod reports the pod as RUNNING.
                stage2_done = True
                logger.info("[PodManager] Boot stage 2/4 reached: pod is RUNNING (billing active).")
                await _emit(2, "Pod is running (billing active)", "done")
            try:
                # HEALTH CHECK (2026-08-26, root cause pinned by the live E2E
                # dump): port 8188 answers HTTP 200 to /api/system_stats from
                # ANY fresh httpx client, but through the long-lived shared
                # self._client it never completed — while the port-8189
                # reporter (which always uses a per-call fresh client) worked
                # every single time. The shared module-level AsyncClient is not
                # reliable in this process. FIX: use a fresh client per probe,
                # exactly like _poll_boot_progress already does.
                health_url = f"{self.state.proxy_base_url}/api/system_stats"
                async with httpx.AsyncClient(timeout=5.0, headers=self.state.auth_headers or None) as hc:
                    resp = await hc.get(health_url)
                    if resp.status_code != 200:
                        resp = await hc.get(f"{self.state.proxy_base_url}/system_stats")
                if resp.status_code == 200:
                    _stage_secs = getattr(self, "_boot_last_stage_secs", None) or {}
                    _models_done = ("Models downloaded" in _stage_secs) or (getattr(self, "_boot_last_stage", "") == "Models downloaded")
                    _dl_still_running = (
                        bool(self.state.boot_models)
                        and not self.state.boot_via_live
                        and not _models_done
                        and (self.state.pod_id or "") not in self._woken_pod_ids
                    )
                    if _dl_still_running:
                        if not _logged_overlapped_wait:
                            _logged_overlapped_wait = True
                            logger.info("[PodManager] ComfyUI is already up on port 8188 while model downloads finish (overlapped boot) — waiting for Models downloaded.")
                        progress = await self._poll_boot_progress()
                        if progress is not None:
                            event = self._assess_boot_progress(progress)
                            if event and on_progress:
                                try:
                                    await on_progress(event)
                                except Exception as exc:
                                    logger.warning("[PodManager] Boot-progress callback failed: %s", exc)
                                if event.get("terminating"):
                                    logger.error(
                                        "[PodManager] Model download STALLED: no byte growth for %.1f minute(s) (limit 5). "
                                        "Auto-terminating pod %s to stop billing.",
                                        event.get("stall_minutes", 0), self.state.pod_id,
                                    )
                                    await self.terminate_pod(reason="model download stalled — no progress for 5 minutes")
                                    return False
                            if on_progress:
                                try:
                                    await on_progress(progress)
                                except Exception:
                                    pass
                            _stage_secs_now = getattr(self, "_boot_last_stage_secs", None) or {}
                            if (
                                "Models downloaded" in _stage_secs_now
                                or getattr(self, "_boot_last_stage", "") == "Models downloaded"
                                or progress.get("stage") == "Models downloaded"
                            ):
                                _dl_still_running = False
                        if _dl_still_running:
                            await asyncio.sleep(2.0)
                            continue
                    self.state.comfy_ready = True
                    self.state.ready_at = self.state.ready_at or time.time()
                    if self._boot_clock is not None and self._boot_clock.ready_at is None:
                        self._boot_clock.ready(self.state.pod_id, time.time())
                        self._boot_clock_task = self._task(self._finish_boot_clock())
                    # CLEAR BOOT-COMPLETE MARKER (user request 2026-08-26): this
                    # is the ONE unambiguous line that means ComfyUI is fully
                    # booted and answering HTTP. It fires ONLY when the health
                    # check actually returned 200 inside its window — never from
                    # a post-timeout dump. Search the log for this exact string
                    # to know the boot succeeded.
                    _boot_again_id = self.state.pod_id or ""
                    if (_is_runpod_pod and _boot_again_id and _boot_again_id in self._boot_recorded_pod_ids
                            and _boot_again_id not in self._woken_pod_ids):
                        # A later launch step started a second health check on a pod whose real
                        # boot was already logged; its own clock started later, so a boot time
                        # printed here would be false.
                        logger.info("[PodManager] Second health check found pod %s already booted - real boot time was logged earlier.", _boot_again_id)
                    else:
                        logger.info(
                            "[PodManager] *** COMFYUI FULLY BOOTED *** at %s after %.0f s (health check HTTP 200). Ready to generate.",
                            self.state.proxy_base_url, timeout - (deadline - time.time()),
                        )
                    if _is_runpod_pod and (self.state.pod_id or "") in self._woken_pod_ids:
                        logger.info(
                            "[PodManager] Woken parked pod %s ready in %.0f s (not counted as a fresh boot).",
                            self.state.pod_id, max(0.0, time.time() - (self.state.running_since if self.state.running_since > 0 else t_start)),
                        )
                    elif _is_runpod_pod:
                        _boot_pod_id = self.state.pod_id or ""
                        if _boot_pod_id and _boot_pod_id in self._boot_recorded_pod_ids:
                            logger.info("[PodManager] Boot stats already recorded for pod %s — skipping duplicate boot record.", _boot_pod_id)
                        else:
                            if _boot_pod_id:
                                self._boot_recorded_pod_ids.add(_boot_pod_id)
                            _boot_clock_start = self.state.running_since if self.state.running_since > 0 else t_start
                            _boot_elapsed_s = max(0.0, time.time() - _boot_clock_start)
                            # GPU STATS BOOT RECORD (2026-09-24; BOOT-ONLY FIX 2026-09-27):
                            # attribute the boot time to the winning GPU+cloud pair. A boot
                            # that became ready AFTER the failure threshold is a FAILURE
                            # ONLY (user mandate) — the threshold-crossing watchdog above
                            # already counted it, so it must NOT also be recorded as a
                            # successful boot, and its late time must NOT enter the
                            # average boot time.
                            if not _failure_recorded and not self._is_training_pod:
                                try:
                                    from backend.gpu_stats import record_boot
                                    record_boot(self.state.gpu_id, self.state.cloud_type,
                                                _boot_elapsed_s,
                                                media=getattr(self.state, "media", "image") or "image")
                                    # FAST-BOOT (2026-11-29): success trial + real setup
                                    # cost (price_hr x boot seconds — the setup window
                                    # only, never generation time).
                                    self._record_dc_boot(_boot_elapsed_s, True,
                                                         float(self.state.cost_per_hr or 0.0))
                                    # The session volume is now filled: every later pod of
                                    # this session mounts it and skips setup + downloads.
                                    if self._fast_boot_volume:
                                        self._fast_boot_filled = True
                                except Exception as _gs_exc:
                                    logger.info("[PodManager] GPU stats boot record failed (%s) — stats only.", _gs_exc)
                            else:
                                logger.info(
                                    "[PodManager] ComfyUI became ready AFTER the failure threshold — NOT recorded as a successful boot (the failure already stands).",
                                )
                            # BOOT OUTCOME (user decision 2026-09-24, revised): the
                            # FAILURE was ALREADY recorded by the threshold-crossing
                            # watchdog in the loop above (at the 3-min mark, while the
                            # pod was still running) — a failure that was counted stays
                            # counted regardless of what happens after. HERE we only
                            # record a SUCCESS when ComfyUI became ready UNDER the
                            # threshold (that resets the cooldown streak + escalation).
                            if not _failure_recorded:
                                try:
                                    from backend.gpu_cooldowns import record_outcome
                                    record_outcome(self.state.gpu_id, self.state.cloud_type, ok=True,
                                                   reason=f"startup ready in {_boot_elapsed_s:.0f} s (under the {_fail_threshold_s:.0f} s threshold)")
                                except Exception as _cd_exc:
                                    logger.info("[PodManager] GPU cooldown outcome record failed (%s) — cooldowns only.", _cd_exc)
                            else:
                                logger.info(
                                    "[PodManager] ComfyUI became ready at %.0f s — AFTER the failure threshold, so the earlier failure stands (success streak NOT reset).",
                                    _boot_elapsed_s,
                                )
                    else:
                        # Non-RunPod providers (Modal / Serverless / Vast): NEVER apply
                        # RunPod's 180 s threshold — record real billed boot time & success cleanly.
                        _boot_pod_id = self.state.pod_id or ""
                        if _boot_pod_id and _boot_pod_id in self._boot_recorded_pod_ids:
                            logger.info("[PodManager] Provider boot stats already recorded for %s.", _boot_pod_id)
                        else:
                            if _boot_pod_id:
                                self._boot_recorded_pod_ids.add(_boot_pod_id)
                            _boot_clock_start = self.state.running_since if self.state.running_since > 0 else (self.state.created_at or t_start)
                            _boot_elapsed_s = max(0.0, time.time() - _boot_clock_start)
                            if self.state.gpu_id and self.state.cloud_type and not self._is_training_pod:
                                try:
                                    from backend.gpu_stats import record_boot
                                    from backend.gpu_cooldowns import record_outcome
                                    record_boot(self.state.gpu_id, self.state.cloud_type, _boot_elapsed_s,
                                                media=getattr(self.state, "media", "image") or "image")
                                    record_outcome(self.state.gpu_id, self.state.cloud_type, ok=True,
                                                   reason=f"startup ready in {_boot_elapsed_s:.0f} s")
                                except Exception as _p_exc:
                                    logger.info("[PodManager] Provider boot record failed (%s).", _p_exc)
                    # LOG COMFYUI LORALOADER SCHEMA STATUS (fix 2026-09-01): the
                    # fail was a ComfyUI that serves /object_info/loras as {} while
                    # the LoraLoader node schema lists the files — a version-skew
                    # clue. Fetch the SMALL single-node schema (not the whole
                    # registry) and log whether it lists the loras, so future
                    # regressions can be compared across days.
                    try:
                        async with httpx.AsyncClient(timeout=8.0, headers=self.state.auth_headers or None) as vc:
                            vresp = await vc.get(f"{self.state.proxy_base_url}/api/object_info/LoraLoader")
                            vdata = vresp.json() or {} if vresp.status_code == 200 else {}
                        lora_options = []
                        try:
                            for cls, schema in vdata.items():
                                opt = ((schema.get("input") or {}).get("required") or {}).get("lora_name")
                                if isinstance(opt, list) and opt and isinstance(opt[0], list):
                                    lora_options = [n for n in opt[0] if isinstance(n, str)]
                                    break
                        except Exception:
                            lora_options = []
                        logger.info(
                            "[PodManager] ComfyUI /object_info/LoraLoader present=%s, lists %d LoRA file(s) (e.g. %s).",
                            "LoraLoader" in vdata, len(lora_options),
                            lora_options[0] if lora_options else "none",
                        )
                    except Exception as vexc:
                        logger.info("[PodManager] Could not fetch the LoraLoader schema from the pod (%s).", vexc)
                    # Boot stage 3 of 4: ComfyUI answers HTTP.
                    await _emit(3, "ComfyUI is online", "done")
                    reachable, count = await self._probe_models_ready()
                    # BOOT-SET SCOPING (fix 2026-09-24): only the bootstrap's own
                    # model set must be visible at boot; models queued after the
                    # launch live-download later and must NOT trigger the abort.
                    boot_expected = self.state.boot_models or self.state.queued_models or []
                    models_expected = bool(boot_expected)
                    if reachable and count:
                        logger.info("[PodManager] Boot stage 4/4: ComfyUI lists %d checkpoint model(s).", count)
                        await _emit(4, f"Models ready — {count} checkpoint(s) visible to ComfyUI", "done")
                        # BUG FIX (2026-08-26, seen live): this success branch was
                        # MISSING its return — the loop logged "FULLY BOOTED" +
                        # "stage 4/4" four times, then fell through, kept polling
                        # until the dynamic budget expired, and reported a FALSE
                        # "ComfyUI did NOT become ready within 71 seconds" even
                        # though everything was healthy (generation still worked
                        # because comfy_ready was already True). Return immediately
                        # on confirmed success.
                        return True
                    elif models_expected and self.state.boot_via_live:
                        # PRE-BUILT IMAGE PROVIDER (2026-12-15): this worker never ran
                        # the bootstrap; its missing boot models are live-downloading
                        # right now (started by _create_on_provider) and every queued
                        # job waits for its own models (_ensure_models). Not a broken
                        # boot, so no abort here.
                        logger.info(
                            "[PodManager] Boot stage 4/4: ComfyUI is up on a pre-built image; %d boot model(s) not visible yet "
                            "are live-downloading (expected filenames: %s) — each job waits for its own models.",
                            len(boot_expected), [m.get("filename") for m in boot_expected],
                        )
                        await _emit(4, "ComfyUI ready — any missing models are downloading", "done")
                        return True
                    elif models_expected:
                        # ZERO-CHECKPOINT ABORT (user mandate 2026-08-26):
                        # ComfyUI is UP but cannot see the models we queued.
                        # Every generation would fail, and waiting burns money.
                        # Re-probe briefly (the listing can lag a few seconds),
                        # then grab diagnostics and TERMINATE immediately.
                        confirmed = count
                        # Mods_to_make.md line 23 (2026-09-27): probe on a faster
                        # 2 s cadence (up to ~20 s) so the wait between "ComfyUI
                        # is online" and "Submitting workflow..." is shorter. This
                        # is a readiness CONFIRMATION, not a stall threshold.
                        for i in range(10):
                            await asyncio.sleep(2)
                            reachable, count = await self._probe_models_ready()
                            confirmed = max(confirmed, count)
                            if confirmed:
                                break
                        if confirmed:
                            logger.info("[PodManager] Boot stage 4/4 (late): ComfyUI lists %d checkpoint(s) after re-probe.", confirmed)
                            await _emit(4, f"Models ready — {confirmed} checkpoint(s) visible to ComfyUI", "done")
                            return True
                        logger.error(
                            "[PodManager] ABORTING SESSION: ComfyUI is up but lists 0 checkpoints while %d boot model(s) are missing "
                            "(expected filenames: %s). Generation would fail, so the pod is being terminated NOW to stop billing.",
                            len(boot_expected), [m.get("filename") for m in boot_expected],
                        )
                        try:
                            progress = await self._poll_boot_progress()
                            if progress:
                                logger.error("[PodManager] Pod-side status at abort: %s", str(progress)[:600])
                        except Exception:
                            pass
                        await _emit(4, "ComfyUI sees none of the queued models — terminating to stop billing", "failed")
                        self._task(self.terminate_pod(reason="0 checkpoints visible despite queued models"))
                        return False
                    else:
                        logger.warning("[PodManager] Could not confirm models via object_info (no models queued) — continuing anyway.")
                        await _emit(4, "No models were queued — skipping model verification", "done")
                        return True
                # THROTTLE (log hygiene 2026-08-25): this fires every ~5 s for
                # up to 15 min — thousands of identical lines buried real
                # signals AND flooded the AI's 50-line snapshot with noise.
                # Log the first failure, then every 12th (~1/min).
                self._health_fail_count = getattr(self, "_health_fail_count", 0) + 1
                if self._health_fail_count == 1 or self._health_fail_count % 12 == 0:
                    logger.info("[PodManager] Health check got HTTP %d on %s (expected 200) — ComfyUI not ready yet (failure #%d). body[0:200]=%s",
                                resp.status_code, health_url, self._health_fail_count, resp.text[:200])
            except Exception as exc:
                # DIAGNOSTIC (2026-08-26): across 4 runs the health log was
                # SILENT — no 5xx throttle lines printed at all — which means
                # the 8188 requests were RAISING (timeout/connect error) rather
                # than returning HTTP status codes, and the old bare
                # `except: pass` hid that entirely. Log the FIRST exception with
                # its TYPE + message, then every 12th, so a stuck/hanging 8188
                # proxy is identifiable from logs alone (AGENTS.md 10b).
                self._health_exc_count = getattr(self, "_health_exc_count", 0) + 1
                if self._health_exc_count == 1 or self._health_exc_count % 12 == 0:
                    logger.info("[PodManager] Health check EXCEPTION %s on %s (expected 200) — ComfyUI not ready yet (#%d). %s",
                                type(exc).__name__, health_url, self._health_exc_count, exc)

            # HEARTBEAT (user mandate 2026-08-26): log once a minute so a
            # long boot is never a silent black hole — the user can see the
            # pod is still working, not stuck.
            elapsed = time.time() - t_start
            if elapsed - last_heartbeat >= 60:
                last_heartbeat = elapsed
                logger.info("[PodManager] Still waiting for ComfyUI... %.0f s elapsed (status=%s).", elapsed, self.state.status)

            # NO-SETUP-PROGRESS WARNING (fix 2026-09-22, seen live — the baked-
            # image freeze): when the container's disk fills, the WHOLE container
            # freezes — the port-8189 reporter dies with it, so the stall /
            # auto-terminate logic in _assess_boot_progress never runs and the UI
            # sits at "Waiting for ComfyUI" with no explanation. A healthy pod's
            # reporter comes up within ~30 s of the container starting, so if it
            # has NEVER reported after 5 minutes, say so LOUDLY and dump the
            # pod-side diagnostics so the failure is diagnosable.
            # WARNING ONLY (user mandate 2026-09-22: "do NOT adjust any of the
            # stall thresholds"): this NEVER kills the pod. The existing boot
            # budget and the 5-minute zero-byte auto-terminate remain the ONLY
            # kills.
            if (not self._boot_progress_seen) and elapsed > 300.0 and not self._boot_no_progress_warned:
                self._boot_no_progress_warned = True
                logger.error(
                    "[PodManager] Pod %s has produced NO setup progress after %.0f s (the port-%d reporter never "
                    "came up and ComfyUI never answered). A healthy pod reports within ~30 s of the container "
                    "starting, so this is either a very slow image pull or a frozen container (the disk-full "
                    "signature). NOT terminating — the boot budget and the 5-minute zero-byte auto-terminate "
                    "remain the only kills. Dumping the pod-side diagnostics now.",
                    self.state.pod_id, elapsed, STATUS_PORT,
                )
                await self._dump_pod_diagnostics()

            # LIVE SETUP PROGRESS: report download percent/speed/ETA to the UI,
            # and auto-terminate if the download is truly stuck (5 min, no bytes).
            if on_progress:
                progress = await self._poll_boot_progress()
                if progress is not None:
                    if not self._boot_progress_seen:
                        self._boot_progress_seen = True
                        logger.info("[PodManager] Boot-progress reporter is LIVE on port %d — setup is now visible to the dashboard.", STATUS_PORT)
                    # DEADLINE EXTENSION (fix 2026-08-31, seen live): the pre-boot
                    # size estimate can be far below the REAL download total (a
                    # 28.4 GB checkpoint estimated as 2 GB when the HEAD failed).
                    # The reporter now knows the real total — if it is larger than
                    # what the budget was sized for, extend the deadline so a
                    # healthy pod is never killed mid-download. The 5-min
                    # zero-byte auto-terminate still guards against a true stall.
                    _live_total = float(progress.get("total_mb") or 0.0)
                    if _live_total > total_mb * 1.2 and _live_total > 0:
                        _extra = (_live_total - total_mb) / rate
                        _new_deadline = time.time() + max(60.0, _extra)
                        if _new_deadline > deadline:
                            logger.warning(
                                "[PodManager] Live progress shows %.0f MB total (estimate was %.0f MB) — extending the boot deadline by %.0f s so the pod is not killed mid-download.",
                                _live_total, total_mb, _new_deadline - deadline,
                            )
                            deadline = _new_deadline
                    # DOWNLOADS-STILL-ACTIVE EXTENSION (fix 2026-09-21, seen live
                    # 18:39 run): the reporter can misread a download as 100%
                    # while aria2c is still going (fixed in pod_status_helper),
                    # and a big/slow model set can legitimately outlast the
                    # budget. While ANY download file is still "active", keep
                    # the deadline at least 120 s in the future so a healthy pod
                    # is never killed mid-download. The 5-min zero-byte
                    # auto-terminate still guards a true stall.
                    _active_files = [f for f in (progress.get("files") or []) if f.get("status") == "active"]
                    if _active_files:
                        _min_remaining = 120.0
                        if deadline - time.time() < _min_remaining:
                            _new_deadline = time.time() + _min_remaining
                            logger.warning(
                                "[PodManager] %d download(s) still active — extending the boot deadline by %.0f s so the pod is not killed mid-download.",
                                len(_active_files), _new_deadline - deadline,
                            )
                            deadline = _new_deadline
                    event = self._assess_boot_progress(progress)
                    if event:
                        try:
                            await on_progress(event)
                        except Exception as exc:
                            logger.warning("[PodManager] Boot-progress callback failed: %s", exc)
                        if event.get("terminating"):
                            logger.error(
                                "[PodManager] Model download STALLED: no byte growth for %.1f minute(s) (limit 5). "
                                "Auto-terminating pod %s to stop billing.",
                                event.get("stall_minutes", 0), self.state.pod_id,
                            )
                            await self.terminate_pod(reason="model download stalled — no progress for 5 minutes")
                            return False
                else:
                    # WAITING-FOR-COMFYUI BROADCAST (fix 2026-09-20, seen live
                    # 16:37 experiment run): when the port-8189 reporter is
                    # unreachable (progress is None), the dashboard's Live
                    # Progress panel goes SILENT — the user cannot tell if the
                    # pod is booting or stuck. Broadcast a "waiting" event every
                    # ~15 s so the progress-detail line shows the elapsed time
                    # and the log box gets a "Pod setup: Setting up pod —
                    # Waiting for ComfyUI" line instead of nothing.
                    if elapsed - last_waiting_broadcast >= 15:
                        last_waiting_broadcast = elapsed
                        try:
                            await on_progress({
                                "stage": "Waiting for ComfyUI",
                                "detail": f"Still waiting for ComfyUI... {elapsed:.0f} s elapsed (pod {self.state.status})",
                                "current_file": "",
                                "overall_percent": 0,
                                "downloaded_mb": 0,
                                "total_mb": 0,
                                "speed_mbs": 0,
                                "eta_seconds": 0,
                                "stalled": False,
                                "terminating": False,
                                "failed_files": [],
                            })
                        except Exception as exc:
                            logger.warning("[PodManager] Waiting-progress callback failed: %s", exc)
            await asyncio.sleep(interval)
        logger.error("[PodManager] ComfyUI did NOT become ready within %.0f seconds at %s.", timeout, self.state.proxy_base_url)
        await _emit(3, "ComfyUI did not come online in time", "failed")
        # BOOT OUTCOME (user decision 2026-09-24): the threshold-crossing
        # watchdog in the loop ALREADY counted this failure (the threshold is
        # always below this budget), so record NOTHING here — double-recording
        # would double the failure count and skip a cooldown cycle.
        if not _failure_recorded and (self.state.pod_id or "") not in self._woken_pod_ids:
            if not self._is_training_pod:
                try:
                    from backend.gpu_cooldowns import record_outcome
                    from backend.gpu_stats import record_boot_failure
                    record_outcome(self.state.gpu_id, self.state.cloud_type, ok=False,
                                   reason=f"ComfyUI never became ready within {timeout:.0f} s")
                    record_boot_failure(self.state.gpu_id, self.state.cloud_type, None,
                                        media=getattr(self.state, "media", "image") or "image")
                except Exception as _cd_exc:
                    logger.info("[PodManager] GPU cooldown boot-failure record failed (%s) — cooldowns only.", _cd_exc)
        # This terminate is the PRE-EXISTING $0-idle safety (never generates =
        # never idles); the cooldown itself never kills anything.
        # DIAGNOSTIC DUMP (user request 2026-08-27): the app used to go blind
        # here — it logged "did not become ready" and returned nothing, so the
        # reason ComfyUI failed to start was never captured. The pod's own logs
        # (bootstrap + ComfyUI stdout) hold the exact error (crash, OOM, model
        # scan). Fetch them NOW, while the pod is still up, so the failure is
        # diagnosable from dashboard.log alone — the same data the e2e test
        # script's _dump_pod_logs() captured.
        await self._dump_pod_diagnostics()
        # AUTO-TERMINATE ON BOOT FAILURE (user request 2026-08-27, seen live):
        # a pod that fails to boot ComfyUI can NEVER generate an image, so
        # leaving it running only burns money. The $0-idle guarantee means we
        # must terminate it here rather than wait for the user to notice. The
        # diagnostic dump above already captured the reason.
        logger.error("[PodManager] ComfyUI failed to boot — auto-terminating pod %s to stop billing (it cannot generate).", self.state.pod_id)
        await self.terminate_pod(reason="ComfyUI failed to boot within budget")
        try:
            from backend.main import maybe_auto_retry_failed_boot
            from backend import session_ctx
            await maybe_auto_retry_failed_boot(session_ctx.current(), "ComfyUI did not become ready in time")
        except Exception as _ar_exc:
            logger.warning("[PodManager] Auto-retry check on boot timeout failed: %s", _ar_exc)
        return False

    # ------------------------------------------------------------------ Post-launch model downloads

    @_session_bound
    async def download_models_live(self, models: list[dict[str, str]], retry: bool = False) -> dict[str, Any]:
        """Download ONE or MORE models onto the ALREADY-RUNNING pod (user mandate 2026-08-25).

        The pod's status server (port 8189) accepts /download?type=..&name=..&url=..
        and runs aria2c in the background — same flags as boot downloads, with
        progress measured from file growth. This is what allows a pod to be
        launched WITHOUT models and have them added later, and it also fixes
        the case where boot-time downloads silently failed (seen live: the pod
        started with 0 checkpoints and ComfyUI rejected the workflow).

        Returns {ok, started} where started lists each filename we queued.
        retry=True is the one re-request of a file the pod reported as failed:
        it skips the in-flight dedupe window so the request really goes out.
        """
        if not self.state.pod_id:
            # KEY CONSISTENCY (fix 2026-09-28, seen live 13:08 run): every caller
            # reads the PLURAL `errors` list, but this early return used the
            # SINGULAR `error`, so the queue logged the useless
            # "Live download failed: None" and the user could not tell the pod
            # was simply not up. Return BOTH keys so no caller can ever report a
            # bare None again.
            _msg = "No pod is running to download onto (the pod was terminated or never started)."
            logger.warning("[PodManager] Live download requested but no pod is running — nothing to download onto.")
            return {"ok": False, "started": [], "errors": [_msg], "error": _msg}
        status_url = self.status_base()
        started: list[str] = []
        present: list[str] = []
        errors: list[str] = []
        # DUPLICATE-DOWNLOAD SKIP (fix 2026-10-01, seen live 16:28 run): the
        # queue's prefetch + the job's own model check + the agent's add_model
        # can all ask for the SAME file within seconds, and each request started
        # ANOTHER aria2c for a file already downloading (the log showed the same
        # 8 models queued 3x). Re-queuing a file that is already in flight can
        # restart/clobber it and wastes the pod's bandwidth. Read the pod's own
        # live-download store first and skip anything already active.
        _already_active: set[str] = set()
        try:
            _live, _boot = await asyncio.gather(
                self._poll_live_downloads(),
                self._poll_boot_progress(),
                return_exceptions=True,
            )
            if isinstance(_live, dict):
                for _f in (_live.get("active") or []):
                    _b = str(_f.get("name") or "").replace("\\", "/").rsplit("/", 1)[-1].lower()
                    if _b:
                        _already_active.add(_b)
            if isinstance(_boot, dict):
                for _f in (_boot.get("files") or []):
                    if str(_f.get("status") or "").lower() == "active":
                        _b = str(_f.get("name") or "").replace("\\", "/").rsplit("/", 1)[-1].lower()
                        if _b:
                            _already_active.add(_b)
        except Exception as exc:
            logger.debug("[PodManager] Could not read in-flight downloads before queuing: %s", exc)
        # PARALLEL DOWNLOAD REQUESTS (user mandate 2026-12-13): the per-model work
        # (dedupe checks, URL pre-resolve, the pod /download request, result handling)
        # runs for ALL models at the same time. They used to run one after another,
        # and with a pod still booting each request waited its full 20 s timeout in
        # turn (10 models = 3m22s in the 2026-12-13 paid run). Every check, log line
        # and the return shape are unchanged; each model collects its own results and
        # they are merged in request order below.
        async def _one(m: dict[str, str], dup_in_call: bool = False) -> tuple[list[str], list[str], list[str]]:
            r_started: list[str] = []
            r_present: list[str] = []
            r_errors: list[str] = []
            url = (m.get("url") or "").strip()
            mtype = (m.get("type") or "checkpoints").strip()
            filename = (m.get("filename") or "").strip() or url.rsplit("/", 1)[-1]
            if not url or not filename:
                r_errors.append(f"missing url/filename for {filename or 'unknown'}")
                return r_started, r_present, r_errors
            if dup_in_call:
                r_started.append(filename)
                logger.info(
                    "[PodManager] %s appears more than once in this request on pod %s — requested once (in-call dedupe).",
                    filename, self.state.pod_id,
                )
                return r_started, r_present, r_errors
            if filename.lower() in _already_active:
                r_started.append(filename)
                logger.info(
                    "[PodManager] %s is ALREADY downloading on pod %s — skipped (no duplicate download).",
                    filename, self.state.pod_id,
                )
                return r_started, r_present, r_errors
            # IN-FLIGHT DEDUPE (fix 2026-10-01): a repeat request for the same
            # file within a few seconds is the SAME download being asked for
            # again (the pod's /downloads store has not updated yet) — skip it
            # so a second aria2c cannot clobber the first.
            _inflight_key = f"{self.state.pod_id}|{filename.lower()}"
            # The ORIGINAL (un-resolved) link, kept so a failed download can be
            # asked for once more with a freshly resolved link.
            self.live_download_sources()[_inflight_key] = {"type": mtype, "url": url, "filename": filename}
            if retry:
                _LIVE_DL_INFLIGHT.pop(_inflight_key, None)
            _now = time.time()
            _last = _LIVE_DL_INFLIGHT.get(_inflight_key, 0.0)
            if _now - _last < _LIVE_DL_INFLIGHT_WINDOW_S:
                r_started.append(filename)
                logger.info(
                    "[PodManager] %s was requested on pod %s %.1f s ago — skipped (in-flight dedupe).",
                    filename, self.state.pod_id, _now - _last,
                )
                return r_started, r_present, r_errors
            # PRE-RESOLVE THE DOWNLOAD URL (fix 2026-11-26, seen live 2026-11-25):
            # the LAUNCH path resolves a Civitai/HuggingFace link to its final CDN
            # address before handing it to the pod (see the launch pass above), but
            # the LIVE path sent the RAW link. aria2c on the pod then had to follow
            # Civitai's 307 redirect to b2.civitai.com and was rejected there with
            # HTTP 403, so the model never landed and every job that needed it
            # failed (the wetness LoRA, 2026-11-25: 3 jobs FAILED). Resolve here
            # exactly like the launch pass so the pod downloads the final address
            # directly and never follows a redirect. Falls back to the raw URL.
            # ALWAYS A FRESH LINK (fix 2026-12-30): the final CDN address carries
            # time-limited authorization, and reusing the one resolved at launch
            # (about an hour earlier) made a live LoRA download fail. Resolve the
            # original link again right before each request to the pod.
            _fresh = False
            try:
                _resolved_url = url
                if is_civitai_url(url):
                    _resolved_url = await resolve_final_download_url(url)
                elif "huggingface.co" in url:
                    _resolved_url = await resolve_hf_download_url(url)
                if _resolved_url and _resolved_url != url:
                    # The query part holds the link's token/signature - never log it.
                    logger.info(("[PodManager] Resolved Civitai URL for live download (fresh link) %s: %s -> %s" if is_civitai_url(url)
                                 else "[PodManager] Resolved HuggingFace URL for live download (fresh link) %s: %s -> %s"),
                                filename, url.split("?")[0][:80], _resolved_url.split("?")[0][:80])
                    url = _resolved_url
                    _fresh = True
            except Exception as _res_exc:
                logger.warning("[PodManager] Could not pre-resolve live-download URL for %s (%s) — sending it as-is.", filename, type(_res_exc).__name__)
            if retry:
                logger.info("[PodManager] Retry of %s: %s.", filename,
                            "sending a freshly resolved link" if _fresh
                            else "no separate fresh link came back, sending the original link")
            from urllib.parse import urlencode
            dl_url = f"{status_url}/download?{urlencode({'type': mtype, 'name': filename, 'url': url})}"
            try:
                resp = await self._client.get(dl_url, timeout=120.0, headers=self.state.auth_headers or None)
                # VERIFY THE POD ACTUALLY ACCEPTED THE DOWNLOAD (fix 2026-10-01,
                # seen live 18:58 run pod 2587nl17iwjrpq): the pod's status
                # server used to have NO /download route, so this request fell
                # through to its catch-all and returned the boot-status JSON
                # with HTTP 200 — the app logged a FALSE "Queued live download"
                # while NOTHING downloaded, and the job waited forever for a
                # model that never arrived. The pod now answers with a JSON body
                # {"ok": true, "queued": "<filename>"}; require that body so a
                # missing/broken route can NEVER silently pass again.
                _accepted = False
                if resp.status_code == 200:
                    try:
                        _body = resp.json()
                    except Exception:
                        _body = {}
                    _accepted = bool(_body.get("ok")) and str(_body.get("queued") or "") == filename
                if _accepted:
                    if _body.get("present"):
                        # ALREADY ON THE POD (fix 2026-11-26): the reporter found the
                        # file present and skipped the download. Record it as present so
                        # the queue drops it from its wait instead of waiting for a
                        # download that will never run (seen live: krea2/qwen3vl were
                        # re-requested after boot and the job sat "waiting for models").
                        r_present.append(filename)
                        logger.info("[PodManager] Live download skipped — %s is ALREADY on pod %s.", filename, self.state.pod_id)
                    elif _body.get("already_downloading"):
                        _LIVE_DL_INFLIGHT[_inflight_key] = _now
                        r_started.append(filename)
                        logger.info("[PodManager] Live download skipped — %s is ALREADY downloading on pod %s (pod-side guard).", filename, self.state.pod_id)
                    else:
                        _LIVE_DL_INFLIGHT[_inflight_key] = _now
                        r_started.append(filename)
                        logger.info("[PodManager] Queued live download on pod %s: %s -> models/%s/%s (reporter HTTP %d).",
                                    self.state.pod_id, filename, mtype, filename, resp.status_code)
                else:
                    r_errors.append(
                        f"{filename}: the pod did not accept the download "
                        f"(HTTP {resp.status_code}, body={str(resp.text)[:120]!r}) — the pod's /download route may be missing."
                    )
                    logger.warning(
                        "[PodManager] Live download request for %s was NOT accepted by the pod "
                        "(HTTP %d, body=%r) — the pod's /download route may be missing or broken.",
                        filename, resp.status_code, str(resp.text)[:200],
                    )
            except Exception as exc:
                # An exception with an empty message (a timeout) used to log a blank
                # "FAILED: " - fall back to the exception's type name (e.g. ReadTimeout).
                _exc_txt = str(exc) or type(exc).__name__
                if "timeout" in type(exc).__name__.lower():
                    # A ReadTimeout only means the pod did not ANSWER in time; the pod often
                    # starts the download anyway (seen live 2026-12-20: finished ~70 s later).
                    _exc_txt = (f"no reply within 120 s ({type(exc).__name__}) - the pod may still be "
                                f"downloading; watching for the file")
                    r_errors.append(f"{filename}: {_exc_txt}")
                    logger.warning("[PodManager] Live download request for %s: %s", filename, _exc_txt)
                else:
                    r_errors.append(f"{filename}: {_exc_txt}")
                    logger.warning("[PodManager] Live download request for %s FAILED: %s", filename, _exc_txt)
            return r_started, r_present, r_errors

        _names_this_call: set[str] = set()
        _coros = []
        for m in models:
            _fn = (m.get("filename") or "").strip() or (m.get("url") or "").strip().rsplit("/", 1)[-1]
            _dup = bool(_fn) and _fn.lower() in _names_this_call
            if _fn:
                _names_this_call.add(_fn.lower())
            _coros.append(_one(m, _dup))
        for _res in await asyncio.gather(*_coros):
            started.extend(_res[0])
            present.extend(_res[1])
            errors.extend(_res[2])
        if started or present:
            self.record_pod_models(started + present)
        return {"ok": not errors, "started": started, "present": present, "errors": errors}

    def live_download_sources(self) -> dict[str, dict[str, str]]:
        """"pod_id|filename" -> {type, url, filename} of every live download
        requested, holding the ORIGINAL link (never a resolved one)."""
        sources = getattr(self, "_live_dl_sources", None)
        if sources is None:
            sources = self._live_dl_sources = {}
        return sources

    async def _poll_live_downloads(self) -> Optional[dict[str, Any]]:
        """Fetch the pod's LIVE-DOWNLOAD progress from /downloads (port 8189).

        LIVE-DOWNLOAD VISIBILITY (fix 2026-09-01, seen live 08:20 run): a model
        added to a running pod downloads in the background, but the dashboard
        had NO way to see its progress or a stall — the generate hung silently
        for 5+ minutes. The pod-side watcher (cmd_watch_live) now writes
        progress + stall flags into /tmp/pod_downloads.json, served at
        /downloads. This method returns {active, done, failed} with per-file
        downloaded_mb/total_mb/speed_mbs/stalled so the backend can relay it to
        the frontend (stall popup) and the generate wait can show progress.
        """
        if not self.state.pod_id:
            return None
        url = f"{self.status_base()}/downloads"
        try:
            async with httpx.AsyncClient(timeout=8.0, headers=self.state.auth_headers or None) as client:
                resp = await client.get(url)
            if resp.status_code != 200:
                return None
            return resp.json()
        except Exception as exc:
            logger.debug("[PodManager] Live-download progress fetch failed: %s", exc)
            return None

    async def _poll_disk(self) -> Optional[dict[str, Any]]:
        """Fetch the pod's REAL container-disk usage from the reporter's /disk
        endpoint (port 8189) and store it on PodState (2026-10-01).

        The generation card shows "Disk X / Y GB" from PodState, and the queue's
        ON-DEMAND disk reclaim calls this right before a live download to decide
        whether models must be freed first. Returns the raw
        {total_mb, free_mb, used_mb} dict, or None when the pod/reporter is
        unreachable (callers proceed without a disk check — never blocked).
        """
        if not self.state.pod_id:
            return None
        url = f"{self.status_base()}/disk"
        try:
            async with httpx.AsyncClient(timeout=8.0, headers=self.state.auth_headers or None) as client:
                resp = await client.get(url)
            if resp.status_code != 200:
                return None
            data = resp.json()
        except Exception as exc:
            logger.debug("[PodManager] Disk-usage fetch failed: %s", exc)
            return None
        if not data.get("ok"):
            return None
        total_mb = float(data.get("total_mb") or 0.0)
        free_mb = float(data.get("free_mb") or 0.0)
        used_mb = float(data.get("used_mb") or 0.0)
        # DISK-LABEL FIX (2026-11-29, user screenshot "hundreds of thousands GB"):
        # the reporter measures a filesystem whose statvfs can report the HOST
        # volume (hundreds of GB / TB), not the pod's disk — the card then showed
        # absurd numbers. Report the pod's OWN allocated disk as the total and
        # clamp usage to it, so "Disk X / Y GB" is always meaningful.
        alloc_gb = float(getattr(self.state, "disk_alloc_gb", 0.0) or 0.0)
        total_gb = total_mb / 1024.0
        used_gb = used_mb / 1024.0
        if alloc_gb > 0:
            total_gb = alloc_gb
            used_gb = min(used_gb, alloc_gb)
        self.state.disk_total_gb = total_gb
        self.state.disk_used_gb = used_gb
        self.state.disk_free_gb = max(0.0, total_gb - used_gb)
        return {"total_mb": total_mb, "free_mb": free_mb, "used_mb": used_mb}

    async def _watch_live_downloads_loop(self, on_progress=None) -> None:
        """Background loop: poll live-download progress while a pod is running.

        Fires on_progress({type: "live_download", active: [...], done: [...],
        failed: [...]}) whenever the set of active/stalled downloads changes, so
        the frontend can show live progress and the stall popup can fire for a
        live download (fix 2026-09-01, seen live 08:20 run: no stall popup for
        a stalled live download).
        """
        last_sig: tuple = ()
        _disk_tick = 0
        while self.state.pod_id and self.state.status in ("running", "creating", "starting"):
            try:
                data = await self._poll_live_downloads()
                if data:
                    active = data.get("active") or []
                    done = data.get("done") or []
                    failed = data.get("failed") or []
                    stalled = [a for a in active if a.get("stalled")]
                    sig = (
                        tuple(sorted((a.get("name"), a.get("downloaded_mb"), a.get("total_mb"), a.get("speed_mbs"), a.get("stalled")) for a in active)),
                        tuple(sorted((d.get("name"), d.get("downloaded_mb")) for d in done)),
                        tuple(sorted((f.get("name"),) for f in failed)),
                    )
                    if sig != last_sig:
                        last_sig = sig
                        if on_progress:
                            try:
                                await on_progress({
                                    "type": "live_download",
                                    "active": active,
                                    "done": done,
                                    "failed": failed,
                                    "stalled": [a.get("name") for a in stalled],
                                })
                            except Exception as exc:
                                logger.warning("[PodManager] Live-download progress callback failed: %s", exc)
                        if stalled:
                            logger.warning(
                                "[PodManager] LIVE download stalled (popup-only, NOT killed): %s",
                                ", ".join(a.get("name") for a in stalled),
                            )
            except Exception as exc:
                logger.debug("[PodManager] Live-download watch loop error: %s", exc)
            # POD DISK GROUND TRUTH (2026-10-01): refresh the pod's disk usage
            # every ~30 s (6 x 5 s) so the generation card's disk line stays
            # current and the queue's ON-DEMAND reclaim reads a fresh value.
            _disk_tick += 1
            if _disk_tick % 6 == 1:
                try:
                    await self._poll_disk()
                except Exception as exc:
                    logger.debug("[PodManager] Disk poll in the live-download loop failed: %s", exc)
            await asyncio.sleep(5)

    async def fetch_pod_logs(self, which: str = "all") -> dict[str, Any]:
        """Fetch a pod-side log through the port-8189 reporter (user request 2026-08-26).

        The pod already produces full logs (bootstrap, ComfyUI, aria2c downloads,
        GPU sampler) but the dashboard never surfaced them. This bridges them to
        the UI. `which` is one of: all, bootstrap, comfyui, download, gpu, ls.

        Returns {"ok": True, "which": ..., "log": "<text>"} or {"ok": False, "error": ...}.
        """
        if not self.state.pod_id:
            return {"ok": False, "error": "No pod is running to fetch logs from."}
        base = self.status_base()
        path = {
            "all": "/alllogs",
            "bootstrap": "/bootstraplog",
            "comfyui": "/comfylog",
            "download": "/dllog",
            "gpu": "/gpulog",
            "ls": "/ls",
        }.get(which, "/alllogs")
        try:
            # FRESH PER-CALL CLIENT (same fix as the health check — the shared
            # self._client never completes against the pod proxy in this process).
            async with httpx.AsyncClient(timeout=15.0, headers=self.state.auth_headers or None) as hc:
                resp = await hc.get(f"{base}{path}")
            if resp.status_code != 200:
                logger.warning("[PodManager] Pod log fetch %s returned HTTP %d (expected 200).", path, resp.status_code)
                return {"ok": False, "error": f"Reporter returned HTTP {resp.status_code}"}
            text = resp.text
            # THROTTLE (log hygiene 2026-08-26): the pod-log card auto-refreshes
            # every ~5 s, which flooded the log with identical "Fetched pod log"
            # lines. Log only when the content actually CHANGED (or the first
            # time), so real progress is visible without the noise.
            sig = (which, len(text))
            if sig != getattr(self, "_last_pod_log_sig", None):
                self._last_pod_log_sig = sig
                logger.info("[PodManager] Fetched pod log '%s' (%d chars).", which, len(text))
            return {"ok": True, "logs": text}
        except Exception as exc:
            logger.warning("[PodManager] Pod log fetch %s FAILED: %s", path, exc)
            return {"ok": False, "error": str(exc)}

    async def _dump_pod_diagnostics(self) -> None:
        """Capture the pod's own logs at the moment of a boot failure.

        Called when ComfyUI fails to become ready (user request 2026-08-27).
        The pod's status reporter (port 8189) serves the bootstrap log, the
        ComfyUI stdout/stderr log, the aria2c download log, and a disk listing.
        These hold the EXACT reason ComfyUI never started (crash, OOM, model
        scan hang) — the data the app previously threw away on timeout. Logged
        so the failure is diagnosable from dashboard.log alone.
        """
        if not self.state.pod_id:
            logger.warning("[PodManager] Diagnostic dump skipped — no pod id to query.")
            return
        base = self.status_base()
        logger.error("[PodManager] ===== BOOT FAILURE DIAGNOSTIC DUMP (pod %s) =====", self.state.pod_id)
        # POD-SIDE LOG ARCHIVE FLUSH (2026-09-01): the archive runs in the
        # background and is the durable copy of the pod's logs. Tell it to
        # do one final snapshot RIGHT NOW (before this synchronous dump
        # below), so the boot-failure reason lands in the archive file
        # even if the pod is about to be terminated.
        try:
            from backend.pod_logs_archive import flush_now as _archive_flush
            await _archive_flush(self.state.pod_id or "")
        except Exception as exc:
            logger.warning("[PodManager] Archive flush_now during diagnostic dump FAILED: %s (archive is best-effort).", exc)
        # Each log is fetched with a fresh per-call client (the shared
        # self._client never completes against the pod proxy in this process).
        for label, path in (
            ("BOOTSTRAP LOG", "/bootstraplog"),
            ("COMFYUI LOG", "/comfylog"),
            ("DOWNLOAD LOG", "/dllog"),
            ("GPU LOG", "/gpulog"),
            ("DISK LISTING (checkpoints)", "/ls?dir=checkpoints"),
            ("DISK LISTING (loras)", "/ls?dir=loras"),
        ):
            try:
                async with httpx.AsyncClient(timeout=15.0, headers=self.state.auth_headers or None) as hc:
                    resp = await hc.get(f"{base}{path}")
                if resp.status_code != 200:
                    logger.warning("[PodManager]   [%s] reporter returned HTTP %d (expected 200).", label, resp.status_code)
                    continue
                text = resp.text
                # Redact any token that might have leaked into a log line.
                safe = _redact(text)
                # Print head + tail so both the start (errors) and the newest
                # lines (the crash) are visible without flooding the log.
                if len(safe) > 2000:
                    logger.error("[PodManager]   [%s] (HEAD) ---\n%s", label, safe[:1200])
                    logger.error("[PodManager]   [%s] (TAIL, newest) ---\n%s", label, safe[-2000:])
                else:
                    logger.error("[PodManager]   [%s] ---\n%s", label, safe)
            except Exception as exc:
                logger.warning("[PodManager]   [%s] fetch failed: %s", label, exc)
        logger.error("[PodManager] ===== END BOOT FAILURE DIAGNOSTIC DUMP =====")


# Single shared instance for the whole app.
# Shared attributes keep their old names on every manager.
def _shared_property(name: str, target: str) -> property:
    return property(lambda self: getattr(self._shared, target),
                    lambda self, value: setattr(self._shared, target, value))


_SHARED_ATTRS = (
    "park_enabled", "park_race_losers", "race_swap_enabled", "keep_warm_enabled", "keep_warm_minutes",
    "parked_idle_terminate_minutes", "_parked_pods", "_terminate_all_parked_seq", "_last_park_activity_ts",
    "_session_pod_count", "_session_dc_rejection_recorded", "_session_dc_stats", "_last_pod_end_ts",
    "fast_boot_enabled", "fast_boot_timeout_min", "_fast_boot_volume", "_fast_boot_dc", "_fast_boot_retired",
    "_fast_boot_filled", "_nv_available_dcs", "_live_dc_avail", "_live_dc_avail_ts", "_model_size_cache",
    "_resolved_url_cache", "_last_account_email",
)
for _name in _SHARED_ATTRS:
    setattr(RunPodManager, _name, _shared_property(_name, _name))
RunPodManager._shutting_down = _shared_property("_shutting_down", "shutting_down")


class PodManagers:
    """One RunPodManager per chat session, all sharing one SharedPods."""

    def __init__(self) -> None:
        self.shared = SharedPods()
        self._lock = threading.RLock()
        self._by_session: dict[str, RunPodManager] = {}
        self.app = RunPodManager(shared=self.shared)   # shared work only: it can never launch a pod
        self.app._is_app = True
        self._closing_running = 0   # terminate_everything calls for app close still running
        self._closing_seq = 0       # how many of those have ever started

    def get(self, session_id: str) -> RunPodManager:
        sid = str(session_id or "").strip()
        if not sid:
            raise session_ctx.MissingSession("This step needs a chat session, but none was given.")
        with self._lock:
            mgr = self._by_session.get(sid)
            if mgr is None:
                mgr = self._by_session[sid] = RunPodManager(session_id=sid, shared=self.shared)
            return mgr

    def current(self) -> RunPodManager:
        return self.get(session_ctx.require())

    def all(self) -> list[RunPodManager]:
        with self._lock:
            return list(self._by_session.values())

    def live(self) -> list[RunPodManager]:
        return [m for m in self.all() if m.is_live()]

    def by_pod_id(self, pod_id: str) -> Optional[RunPodManager]:
        pid = str(pod_id or "")
        return next((m for m in self.all() if m.owns_pod(pid)), None)

    def by_base_url(self, url: str) -> Optional[RunPodManager]:
        want = str(url or "").rstrip("/")
        if not want:
            return None
        for m in self.all():
            if m.state.pod_id and want in (str(m.state.proxy_base_url or "").rstrip("/"), m.status_base()):
                return m
        return None

    def owner_of(self, pod_id: str) -> str:
        mgr = self.by_pod_id(pod_id)
        return mgr.session_id if mgr else self.shared.claimed.get(str(pod_id or ""), "")

    def drop(self, session_id: str) -> None:
        with self._lock:
            mgr = self._by_session.get(session_id)
            if mgr is None:
                return
            if mgr.is_live() or any(not t.done() for t in mgr._runner_up_tasks.values()):
                raise RuntimeError("This chat session still has a pod. Stop it before deleting the session.")
            del self._by_session[session_id]
        self.shared.managers.discard(mgr)
        _ALL_MANAGERS.discard(mgr)

    def launch_block_reason(self, session_id: str) -> str:
        """"" unless the session was deleted. Money is checked by create_pod (spending limit)."""
        if session_id in session_ctx.DELETED:
            return "This chat session was deleted, so no pod is started for it."
        return ""

    def app_spend_rate(self) -> float:
        """$/h the app knows RunPod is billing: sessions, serverless, training and race extras."""
        rates = dict(self.shared.background_rates)
        for m in self._everyone():
            st = m.state
            if st.pod_id and st.provider in ("runpod_pod", "runpod_serverless") and st.status not in ("offline", "idle"):
                rates[st.pod_id] = float(st.cost_per_hr or 0.0)
        return sum(rates.values())

    async def spend_block_reason(self) -> str:
        """"" while there is any room under the hourly spending limit, else the message.
        An early notice only: create_pod decides."""
        try:
            from backend.providers.registry import get_selected
            if get_selected() not in ("runpod_pod", "runpod_serverless", ""):
                return ""
        except Exception:
            pass
        gate = self.shared.spend
        await gate.refresh(self.app._graphql)
        app_rate = self.app_spend_rate()
        return "" if gate.room(app_rate) > 0 else spend_message(gate.limit, gate.used(app_rate))

    def _everyone(self) -> list[RunPodManager]:
        """Every manager that can own a pod: the sessions', the app one and the training ones."""
        mine = list(self.shared.managers)
        return mine + [m for m in list(_ALL_MANAGERS) if m._is_training_pod and m not in mine]

    def reopen(self) -> None:
        """Allow launches again (after the Terminate-all button)."""
        self.shared.shutting_down = False
        for m in self._everyone():
            m._shutting_down = False

    async def terminate_everything(self, reason: str = "app close", closing: Optional[bool] = None) -> dict[str, Any]:
        """Every session's pod, training, the parked pool, providers, volumes and everything else on the account.

        closing=True leaves launches blocked. Not given: only a "terminate-all" reason reopens them.
        """
        if closing is None:
            closing = "terminate-all" not in str(reason or "").lower()
        if closing:
            self._closing_seq += 1
            self._closing_running += 1
        seq = self._closing_seq
        try:
            return await self._stop_everything(reason)
        finally:
            if closing:
                self._closing_running -= 1
            elif not self._closing_running and self._closing_seq == seq:
                self.reopen()
                logger.info("[PodManager] Terminate-all finished (reason: %s) — app keeps running, shutdown flag cleared.", reason)

    async def _stop_everything(self, reason: str) -> dict[str, Any]:
        app = self.app
        managers = self._everyone()
        # 1) Flag first: every race and launch checks it. 2) Races and keep-warm stop before any delete.
        self.shared.shutting_down = True
        for m in managers:
            m._shutting_down = True
        for m in managers:
            m.request_race_cancel(reason)
            m.cancel_keep_warm("terminate_everything")
        terminated: list[str] = []
        failed: list[str] = []
        listing_error: list[Optional[str]] = [None]

        def _busy() -> bool:
            return any(m._inflight_creates for m in self._everyone())

        async def _parked() -> None:
            if app._parked_pods or self.shared.claimed or self.shared.parking_pod_ids:
                res = await app.terminate_all_parked_pods(reason=reason)
                terminated.extend(res.get("terminated") or [])
                failed.extend(res.get("failed") or [])

        async def _providers() -> None:
            from backend.providers.registry import terminate_all_configured
            res = await terminate_all_configured(reason)
            logger.warning("[PodManager] terminate_everything (%s): other-provider sweep result: %s", reason, res or "no configured non-RunPod provider")
            failed.extend(f"{k}: {v}" for k, v in (res or {}).items() if isinstance(v, str))

        async def _account() -> None:
            """Delete every other pod on the account, all at once."""
            counted = set(self.shared.background_rates)
            try:
                listing = await app.list_all_pods()
            except Exception as exc:
                listing = {"ok": False, "error": str(exc)}
            if listing.get("ok") and listing.get("complete", True):
                _forget_gone_pods(counted, {str(p.get("id") or "") for p in listing.get("pods", [])})
            if not listing.get("ok"):
                listing_error[0] = str(listing.get("error"))
                logger.error("[PodManager] terminate_everything: could not list pods: %s", listing_error[0])
                return
            listing_error[0] = None
            ids = []
            for p in listing.get("pods", []):
                pid = str(p.get("id") or "")
                status = str(p.get("desired_status", "")).upper()
                # Skip pods that are already gone (unless it is a leftover comfy-parked-* pod).
                if not pid or pid in terminated or status == "TERMINATED":
                    continue
                if status == "EXITED" and not str(p.get("name") or "").startswith("comfy-parked-"):
                    continue
                ids.append(pid)
            res = await asyncio.gather(*[app._delete_one_pod(i) for i in ids], return_exceptions=True)
            for pid, ok in zip(ids, res):
                (terminated if ok is True else failed).append(pid)
                if ok is True:
                    for m in self._everyone():
                        m._all_pod_ids.discard(pid)

        async def _run(*steps) -> None:
            for res in await asyncio.gather(*steps, return_exceptions=True):
                if isinstance(res, BaseException):
                    logger.error("[PodManager] terminate_everything: a clean-up step FAILED: %r — check the RunPod and provider consoles.", res)
                    failed.append(f"clean-up step: {res}")

        async def _wait_creates(limit: Optional[float]) -> None:
            start = time.monotonic()
            while _busy() and (limit is None or time.monotonic() - start < limit):
                await asyncio.sleep(0.2)

        was_busy = _busy()
        # 3) + first half of 4): every delete goes out together, so a caller's time limit cuts off none of them.
        await _run(*[m._terminate_own(reason, terminated, failed) for m in managers],
                   _parked(), _providers(), app._fast_boot_cleanup(reason), _account())
        # 4) List again once in-flight creates have replied. If one is slow (its own request limit bounds it),
        #    list now anyway and once more when it is back.
        await _wait_creates(RACE_REQUEST_TIMEOUT_S)
        await _run(_account())
        if _busy():
            await _wait_creates(None)
            await _run(_account())
        if was_busy:
            await _run(app._fast_boot_cleanup(reason))
        # 5) Reset every manager.
        for m in self._everyone():
            if m.state.pod_id or m.state.status in ("creating", "starting", "running", "terminating"):
                m.state = PodState(status="offline")
            m._all_pod_ids.clear()
            m._runner_up_tasks.clear()
            m._current_pod_models = []
        done = list(dict.fromkeys(terminated))
        bad = [p for p in dict.fromkeys(failed) if p not in done]
        logger.warning("[PodManager] terminate_everything (%s): terminated %d pod(s) %s; %d failed %s; listing error: %s.",
                       reason, len(done), done, len(bad), bad, listing_error[0])
        return {"ok": not bad and listing_error[0] is None, "terminated": done, "failed": bad, "error": listing_error[0]}


pod_managers = PodManagers()


# Names that work without a chat session (account, prices, the shared parked pool, app-wide upkeep).
APP_WIDE = frozenset(_SHARED_ATTRS) | frozenset({
    "_shutting_down", "auth_headers", "_graphql", "get_account", "list_gpu_types", "launch_order_report",
    "list_all_pods", "terminate_foreign_pod", "get_parked_status", "update_parked_settings",
    "terminate_one_parked_pod", "terminate_all_parked_pods", "_broadcast_parked_updated",
    "background_boots_snapshot", "sweep_leftover_parked_pods", "_parked_idle_watchdog",
    "_volume_idle_watchdog", "fast_boot_startup_sweep", "_infer_vram_gb", "_provider_cloud",
    "_resolve_floor_sizes", "_fill_known_model_fields", "_model_download_size_mb",
})


class _ManagerProxy:
    """`runpod_manager`: the current session's manager, or the app one for APP_WIDE names."""

    @staticmethod
    def _target(name: str) -> RunPodManager:
        return pod_managers.app if name in APP_WIDE or name == "terminate_all_pods" else pod_managers.current()

    def __getattr__(self, name: str) -> Any:
        if name == "terminate_all_pods" and name not in vars(pod_managers.app):
            return pod_managers.terminate_everything
        return getattr(self._target(name), name)

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(self._target(name), name, value)

    def __delattr__(self, name: str) -> None:
        delattr(self._target(name), name)


runpod_manager = _ManagerProxy()

"""Live GPU numbers for the Create page's pod card (GET /api/pod/gpu-live).

The pod's bootstrap writes one line every 5 seconds to /tmp/gpu.log (runpod_manager.py,
the "GPU HEALTH SAMPLER"), served by the in-pod status reporter on /gpulog:

    [gpu] 12:34:56 85, 62, 12000, 24564      (utilization %, temperature C, VRAM used MiB, VRAM total MiB)

This module only READS that log (through the existing runpod_manager.fetch_pod_logs) and
parses the newest valid line. It never starts, stops or changes anything on a pod.

All log lines use the [PodGPU] prefix.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any

from fastapi import APIRouter

logger = logging.getLogger("PodGPU")

router = APIRouter(prefix="/api/pod", tags=["pod"])

_LINE_RE = re.compile(
    r"\[gpu\]\s+(?P<clock>\d{1,2}:\d{2}:\d{2})\s+"
    r"(?P<util>\d+(?:\.\d+)?)\s*,\s*(?P<temp>\d+(?:\.\d+)?)\s*,\s*"
    r"(?P<used>\d+(?:\.\d+)?)\s*,\s*(?P<total>\d+(?:\.\d+)?)\s*$"
)

_last_sig: dict = {}  # pod id -> last logged sample


def parse_gpu_log(text: str) -> dict[str, Any] | None:
    """Return the NEWEST valid sample in the log text, or None.

    Lines that are not in the sampler's format (a "[N/A]" reading, the "nvidia-smi not
    found" notice, the "(no gpu.log yet ...)" placeholder, a half-written last line) are
    skipped, so the newest GOOD line wins."""
    for raw in reversed(str(text or "").splitlines()):
        m = _LINE_RE.search(raw.strip())
        if not m:
            continue
        used = float(m.group("used"))
        total = float(m.group("total"))
        return {
            "util_pct": round(float(m.group("util")), 1),
            "temp_c": round(float(m.group("temp")), 1),
            "vram_used_mb": round(used, 1),
            "vram_total_mb": round(total, 1),
            "vram_pct": round(100.0 * used / total, 1) if total > 0 else 0.0,
            "sample_clock_utc": m.group("clock"),
        }
    return None


def _unavailable(reason: str) -> dict[str, Any]:
    return {"ok": True, "available": False, "reason": reason}


@router.get("/gpu-live")
async def gpu_live(session_id: str = "") -> dict[str, Any]:
    """Newest GPU utilization / temperature / VRAM sample of a session's running pod."""
    from backend import main as _main  # late import: main includes this router
    _main._bind_pod_request(session_id, "GET /api/pod/gpu-live")

    mgr = _main.runpod_manager
    st = mgr.state
    status = str(getattr(st, "status", "") or "offline").lower()
    provider = str(getattr(st, "provider", "") or "runpod_pod")
    if status != "running" or not getattr(st, "pod_id", None):
        return _unavailable("No machine is running.")
    if "serverless" in provider:
        return _unavailable("Serverless workers have no live GPU meter.")
    try:
        res = await mgr.fetch_pod_logs(which="gpu")
    except Exception as exc:  # never let a meter break the page
        logger.warning("[PodGPU] Could not read the GPU log: %s", exc)
        return _unavailable("The GPU log could not be read.")
    if not res.get("ok"):
        return _unavailable(str(res.get("error") or "The GPU log could not be read."))
    sample = parse_gpu_log(str(res.get("logs") or ""))
    if sample is None:
        return _unavailable("This machine has not reported GPU numbers yet.")
    sig = (sample["sample_clock_utc"], round(sample["util_pct"]), round(sample["temp_c"]))
    if sig != _last_sig.get(st.pod_id):
        _last_sig[st.pod_id] = sig
        logger.info(
            "[PodGPU] GPU now %s%% busy, %s C, VRAM %s / %s MB (sample at %s UTC, provider %s).",
            sample["util_pct"], sample["temp_c"], sample["vram_used_mb"], sample["vram_total_mb"],
            sample["sample_clock_utc"], provider,
        )
    return {"ok": True, "available": True, "provider": provider, "fetched_at": time.time(), **sample}

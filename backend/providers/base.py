"""Compute-provider contract (user-approved plan 2026-12-15: "Where to generate").

The whole app talks to "a machine running ComfyUI at a URL" (the generation
queue, the agent loop, live model downloads, boot lights). Every provider
therefore presents itself the SAME way RunPod pods do:

  comfy_url   - base URL of the ComfyUI HTTP API (+ websocket at /ws)
  status_url  - base URL of pod_status_helper.py (progress.json, /downloads,
                /disk, /logs ...) - the exact same helper the RunPod bootstrap runs
  headers     - extra HTTP headers every request to those URLs needs
                (e.g. RunPod Serverless needs "Authorization: Bearer <key>")

Providers (key -> module):
  runpod_pod         - today's RunPod pods (runpod_manager.py, UNCHANGED path)
  runpod_serverless  - backend/providers/runpod_serverless.py (load-balancing endpoint)
  modal              - backend/providers/modal_provider.py (+ modal_app/ deploy code)
  vast               - backend/providers/vast_provider.py (Vast.ai instance)

$0-IDLE RULE: terminate() must stop ALL billing for the handle and be
idempotent ("already gone" == success). terminate_all() is called on app
close / startup sweep and must stop everything this app ever started on that
provider (match by the label prefix LABEL_PREFIX).

STALL/BOOT TIMING VALUES ARE USER-OWNED: a provider never adds its own early
kill. Waiting loops may give up on a DEPLOY that never starts (no billing yet),
but once something bills, only the app's existing terminate paths stop it.

All log lines use the provider's prefix ("[Vast]", "[Modal]", "[RPServerless]")
in plain English with actual values.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Optional

# Every instance/endpoint/session this app creates is labelled with this prefix
# so terminate_all() can find (and only touch) the app's own resources.
LABEL_PREFIX = "crd-"

# on_boot(stage:int, label:str, status:str) - same callback create_pod uses.
# status is "active" | "done" | "failed". Stage 1 = "machine requested/accepted".
BootCallback = Optional[Callable[[int, str, str], Awaitable[None]]]


@dataclass
class DeployRequest:
    """Everything a provider needs to start one ComfyUI session."""
    bootstrap: str                       # the full bash bootstrap from generate_bootstrap_script()
    models: list[dict[str, Any]]         # boot model set (type/url/filename/size...)
    custom_nodes: list[str]              # git URLs
    min_vram_gb: float = 0.0             # smallest acceptable GPU VRAM
    container_disk_gb: int = 30
    env: dict[str, str] = field(default_factory=dict)  # pod env vars (tokens etc.) - NEVER log values
    on_boot: BootCallback = None
    gpu_order: list[str] = field(default_factory=list)
    media: str = "image"
    queue_size: int = 1
    strict_gpu: bool = False


@dataclass
class DeployResult:
    handle: str                          # provider-side id (instance id, call id, endpoint id)
    comfy_url: str                       # ComfyUI base URL, no trailing slash
    status_url: str                      # pod_status_helper base URL, no trailing slash
    headers: dict[str, str] = field(default_factory=dict)
    gpu_label: str = ""                  # e.g. "RTX 4090 · 24 GB VRAM"
    gpu_id: str = ""
    cost_per_hr: float = 0.0             # best-known $/hr while running
    detail: dict[str, Any] = field(default_factory=dict)  # provider extras for logs/report


class ProviderUnavailable(RuntimeError):
    """No capacity right now (normal at busy times) - the caller may retry later."""


class ComputeProvider:
    key: str = ""
    label: str = ""

    def configured(self) -> tuple[bool, str]:
        """(ready, plain-English reason if not) - e.g. missing API key / not deployed."""
        raise NotImplementedError

    async def deploy(self, req: DeployRequest) -> DeployResult:
        """Start one session. Raise ProviderUnavailable when there is no capacity."""
        raise NotImplementedError

    async def status(self, handle: str) -> str:
        """'starting' | 'running' | 'gone' | 'error'."""
        raise NotImplementedError

    async def terminate(self, handle: str, reason: str = "") -> bool:
        """Stop all billing for this handle. Idempotent; already-gone == True."""
        raise NotImplementedError

    async def terminate_all(self, reason: str = "") -> int:
        """Stop everything this app started on this provider. Returns how many were stopped."""
        raise NotImplementedError

"""RunPod Serverless (load-balancing endpoint) provider - "Where to generate" option.

The endpoint is created ONCE by the user in the RunPod console (see
serverless/SETUP.md); its worker image has ComfyUI + custom nodes + the
token-free default models baked in. This module only:
  - remembers the endpoint id (provider_runpod_serverless.json, next to app_settings.json),
  - starts a session  = REST v2 PATCH /v2/serverless/{id}  workers.max=1 (min=0), then
                         polls GET https://ID.api.runpod.ai/ping until 200,
  - ends a session    = PATCH workers.max=0 (forces the worker to scale down).

VERIFIED against https://api.runpod.io/v2/openapi.json on 2026-12-15 (see
serverless/runpod_endpoint_schema_notes.md): PATCH body {"workers": {"min", "max",
"idleTimeout", "initTimeout"}, "gpu": {"pools", "excludedTypes", "count"}, "env": {...}}.

The app talks to the worker with comfy_url=https://ID.api.runpod.ai and the header
"Authorization: Bearer <RunPod key>" on EVERY http AND websocket request; the status
helper is at comfy_url + "/__status" (lb_proxy.py maps it to pod_status_helper on 8189).
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Any

import httpx

from backend import config
from backend.providers.base import (
    ComputeProvider, DeployRequest, DeployResult, ProviderUnavailable,
)

logger = logging.getLogger("RPServerless")

CONFIG_FILE = "provider_runpod_serverless.json"
API_BASE = "https://api.runpod.io/v2"
ENDPOINT_HOST = "https://{id}.api.runpod.ai"

# Serverless $/hr per GPU pool (runpod.io/pricing, 2026-12-15).
POOL_PRICE = {
    "AMPERE_24": 0.75,     # L4 / A5000 / 3090
    "ADA_24": 1.34,        # 4090
    "ADA_32_PRO": 1.89,    # 5090
    "AMPERE_48": 1.22,     # A6000 / A40
    "ADA_48_PRO": 1.89,    # L40 / L40S / 6000 Ada
    "AMPERE_80": 2.99,     # A100
}
GB_PRICE_FALLBACK = {16: 0.58, 24: 0.75, 32: 1.89, 48: 1.22, 80: 2.99}

# Blackwell-based MIG slices sit inside the 24 GB / 48 GB pools but the worker image's
# torch (cu128) cannot drive Blackwell, so keep them out (catalog ids, GET /v2/catalog/gpus).
EXCLUDED_GPU_TYPES = [
    "NVIDIA RTX PRO 6000 Blackwell Server Edition MIG 1g.24gb",
    "NVIDIA RTX PRO 6000 Blackwell Server Edition MIG 2g.48gb",
]

# Safety cap on WAITING for a worker that never comes up (a deploy that never starts).
# Once a worker is billing, only the app's normal terminate paths stop it.
DEPLOY_WAIT_CAP_S = 2400
PING_POLL_S = 8
# THROTTLED RE-PLACEMENT (user-approved 2026-12-15, "3 min fix"): with max
# workers = 1, a worker RunPod parks on a busy host stays "THROTTLED" and never
# starts (seen live: 17+ min on an RTX 4090 in US-NC-1). After this many seconds
# of the ONLY worker(s) being throttled, set max 0 then 1 so RunPod places a
# fresh worker elsewhere. Acts only on a worker that never started; never on a
# running one. These values are the user's.
THROTTLE_REPLACE_S = 180
THROTTLE_MAX_REPLACEMENTS = 4
TOKEN_ENV_NAMES = ("HF_TOKEN", "CIVITAI_API_KEY")


# --------------------------------------------------------------------------- config
def _config_path():
    from backend.data_paths import data_file
    return data_file(CONFIG_FILE)


def load_endpoint_id() -> str:
    try:
        p = _config_path()
        if p.exists():
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return str(raw.get("endpoint_id") or "").strip()
    except Exception as exc:
        logger.warning("[RPServerless] Could not read %s: %s", CONFIG_FILE, exc)
    return ""


def save_endpoint_id(endpoint_id: str) -> str:
    """Persist the endpoint id (letters/digits only). Returns the cleaned id."""
    eid = re.sub(r"[^A-Za-z0-9_-]", "", str(endpoint_id or "").strip())
    if not eid:
        raise ValueError("The endpoint id is empty.")
    p = _config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"endpoint_id": eid}, indent=2), encoding="utf-8")
    tmp.replace(p)
    logger.info("[RPServerless] Saved the serverless endpoint id %s to %s", eid, p)
    return eid


# --------------------------------------------------------------------------- REST helpers
def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {config.RUNPOD_API_KEY}", "Content-Type": "application/json"}


async def _api(method: str, path: str, body: dict | None = None, timeout: float = 30.0) -> httpx.Response:
    async with httpx.AsyncClient(timeout=timeout) as c:
        return await c.request(method, API_BASE + path, headers=_headers(), json=body)


async def get_endpoint(endpoint_id: str) -> dict[str, Any] | None:
    """GET /v2/serverless/{id}. None when it does not exist (404)."""
    r = await _api("GET", f"/serverless/{endpoint_id}")
    if r.status_code == 404:
        return None
    if r.status_code >= 400:
        raise RuntimeError(f"RunPod answered HTTP {r.status_code} reading the endpoint: {r.text[:300]}")
    return r.json()


def _pool_gb(pool: str) -> int:
    m = re.search(r"(\d+)", pool or "")
    return int(m.group(1)) if m else 0


def describe_gpu(ep: dict[str, Any]) -> tuple[str, float, int]:
    """(gpu_label, cost_per_hr, min_vram_gb) from the endpoint's GPU pools."""
    pools = [str(p) for p in ((ep.get("gpu") or {}).get("pools") or [])]
    gbs = [g for g in (_pool_gb(p) for p in pools) if g]
    if not gbs:
        return "RunPod Serverless GPU", 0.0, 0
    prices = [POOL_PRICE.get(p) or GB_PRICE_FALLBACK.get(_pool_gb(p), 0.0) for p in pools]
    gb_min = min(gbs)
    gb_txt = f"{gb_min} GB" if len(set(gbs)) == 1 else f"{gb_min}-{max(gbs)} GB"
    return f"RunPod Serverless · {gb_txt} VRAM", float(max(prices)), gb_min


async def verify_endpoint(endpoint_id: str) -> tuple[bool, str, dict[str, Any] | None]:
    """Check an endpoint id with one GET and log its configuration (plain English)."""
    try:
        ep = await get_endpoint(endpoint_id)
    except Exception as exc:
        logger.warning("[RPServerless] Could not verify endpoint %s: %s", endpoint_id, exc)
        return False, f"Could not reach RunPod to check the endpoint: {exc}", None
    if ep is None:
        return False, f"RunPod has no endpoint with id {endpoint_id}.", None
    w = ep.get("workers") or {}
    g = ep.get("gpu") or {}
    logger.info(
        "[RPServerless] Endpoint %s (%r): type=%s, image=%s, workers min=%s max=%s idleTimeout=%ss, "
        "GPU pools=%s, disk=%s GB, ports=%s, flashboot=%s, timeout=%s ms.",
        endpoint_id, ep.get("name"), ep.get("type"), ep.get("image"), w.get("min"), w.get("max"),
        w.get("idleTimeout"), g.get("pools"), ep.get("disk"), ep.get("ports"), ep.get("flashboot"),
        ep.get("timeout"))
    if ep.get("type") != "LOAD_BALANCER":
        return False, (f"Endpoint {endpoint_id} is type {ep.get('type')}, not a Load Balancer endpoint. "
                       "Create it again with the Load Balancer type."), ep
    return True, "ok", ep


async def _set_workers(endpoint_id: str, mx: int, extra: dict | None = None) -> bool:
    body: dict[str, Any] = {"workers": {"min": 0, "max": mx}}
    if extra:
        body.update(extra)
    for attempt in (1, 2, 3):
        r = await _api("PATCH", f"/serverless/{endpoint_id}", body)
        # Two saves of one endpoint at the same moment: RunPod refuses one and asks to try again.
        if r.status_code != 400 or "changed during this save" not in r.text or attempt == 3:
            break
        logger.info("[RPServerless] Endpoint %s was being saved by another request (attempt %d of 3) - trying again.", endpoint_id, attempt)
        await asyncio.sleep(1.0)
    if r.status_code == 404:
        logger.info("[RPServerless] Endpoint %s no longer exists - nothing to scale.", endpoint_id)
        return True
    if r.status_code >= 400:
        logger.error("[RPServerless] Setting workers.max=%s on %s FAILED: HTTP %s %s",
                     mx, endpoint_id, r.status_code, r.text[:300])
        return False
    logger.info("[RPServerless] Endpoint %s set to workers min=0 max=%s.", endpoint_id, mx)
    return True


async def _ping(url: str) -> int:
    """GET <endpoint>/ping with auth. Returns the HTTP status, or 0 on a network error."""
    try:
        # Short request timeout: RunPod HOLDS a /ping for ~2 min when no worker is
        # ready, which made the throttle watch run only every ~2.3 min. This is a
        # per-request wait, not a kill rule - the loop simply asks again.
        async with httpx.AsyncClient(timeout=20.0) as c:
            r = await c.get(url + "/ping", headers={"Authorization": f"Bearer {config.RUNPOD_API_KEY}"})
            return r.status_code
    except Exception as exc:
        logger.info("[RPServerless] ping error (normal while the worker starts): %s", exc)
        return 0


# --------------------------------------------------------------------------- provider
class RunPodServerlessProvider(ComputeProvider):
    key = "runpod_serverless"
    label = "RunPod Serverless"

    def configured(self) -> tuple[bool, str]:
        if not config.RUNPOD_API_KEY:
            return False, "No RunPod API key is set."
        if not load_endpoint_id():
            return False, ("No serverless endpoint is set up yet. Create it in the RunPod console "
                           "(see serverless/SETUP.md) and give its id to the app.")
        return True, ""

    async def deploy(self, req: DeployRequest) -> DeployResult:
        ok, why = self.configured()
        if not ok:
            raise ProviderUnavailable(why)
        eid = load_endpoint_id()
        good, msg, ep = await verify_endpoint(eid)
        if not good or ep is None:
            raise ProviderUnavailable(msg)
        label, cost, gb = describe_gpu(ep)
        if req.min_vram_gb and gb and gb < req.min_vram_gb:
            logger.warning("[RPServerless] This job wants >= %.0f GB VRAM but the endpoint's GPU pools offer %s GB. "
                           "Starting anyway - the job may run out of memory.", req.min_vram_gb, gb)
        # RunPod rejects excludedTypes without pools (HTTP 422 "properties 'pools'
        # required, if 'excludedTypes' exists" - seen live 2026-12-15), so always
        # resend the endpoint's own current pools alongside the exclusions.
        _pools = list(((ep.get("gpu") or {}).get("pools")) or [])
        extra: dict[str, Any] = {"gpu": {"pools": _pools, "excludedTypes": EXCLUDED_GPU_TYPES}} if _pools else {}
        if not _pools:
            logger.warning("[RPServerless] Endpoint %s reports no GPU pools - leaving its GPU settings untouched.", eid)
        tokens = {k: v for k, v in (req.env or {}).items() if k in TOKEN_ENV_NAMES and v}
        if tokens:
            env = dict(ep.get("env") or {})
            env.update(tokens)
            extra["env"] = env
            logger.info("[RPServerless] Passing token env vars to the worker: %s (values not logged).", sorted(tokens))
        t0 = time.time()
        self.record(req.owner, eid)   # ONE endpoint, maybe several sessions
        if not await self._scale_up(req.owner, eid, extra):
            # Not a capacity problem: RunPod rejected the endpoint update itself
            # (the exact HTTP error is logged by _set_workers). Fail clearly instead
            # of retrying as if the GPUs were sold out.
            raise RuntimeError("RunPod rejected the serverless endpoint update (see the [RPServerless] log line for the exact error).")
        url = ENDPOINT_HOST.format(id=eid)
        if req.on_boot:
            await req.on_boot(1, "Serverless worker starting", "active")
        last = None
        throttled_since: float | None = None
        replacements = 0
        last_summary = None
        while True:
            st = await _ping(url)
            if st != last:
                logger.info("[RPServerless] %s/ping answered HTTP %s after %.0f s (200 = ready, 204 = starting).",
                            url, st, time.time() - t0)
                last = st
            if st == 200:
                break
            # Throttle watch: read the worker list (logs only on change).
            try:
                wr = await _api("GET", f"/serverless/{eid}/workers")
                summ = (wr.json() or {}).get("summary") or {} if wr.status_code == 200 else {}
                workers = (wr.json() or {}).get("workers") or [] if wr.status_code == 200 else []
            except Exception as exc:
                summ, workers = {}, []
                logger.info("[RPServerless] Could not read the worker list (%s) - throttle watch skipped this round.", exc)
            sig = (summ.get("total"), summ.get("throttled"), summ.get("initializing"), summ.get("running"),
                   tuple((w.get("gpuTypeId"), w.get("dataCenterId"), w.get("status")) for w in workers))
            if sig != last_summary:
                logger.info("[RPServerless] Workers now: %s", ", ".join(
                    f"{w.get('gpuTypeId')} in {w.get('dataCenterId')}: {w.get('status')}" for w in workers) or "none yet")
                last_summary = sig
            all_throttled = bool(summ.get("total")) and int(summ.get("throttled") or 0) >= int(summ.get("total") or 0)
            if all_throttled:
                throttled_since = throttled_since or time.time()
                stuck = time.time() - throttled_since
                if stuck >= THROTTLE_REPLACE_S and replacements < THROTTLE_MAX_REPLACEMENTS:
                    replacements += 1
                    logger.warning(
                        "[RPServerless] The only worker has been THROTTLED for %.0f s (limit %d s; expected it to start) - "
                        "asking RunPod for a fresh placement (max 0 -> 1), attempt %d/%d.",
                        stuck, THROTTLE_REPLACE_S, replacements, THROTTLE_MAX_REPLACEMENTS)
                    await _set_workers(eid, 0)
                    await asyncio.sleep(5)
                    if not await self._scale_up(req.owner, eid, extra):
                        raise RuntimeError("RunPod rejected the serverless endpoint update during re-placement (see the log).")
                    throttled_since = None
                    if req.on_boot:
                        await req.on_boot(1, f"Serverless: GPU host busy - requesting a new one ({replacements}/{THROTTLE_MAX_REPLACEMENTS})", "active")
            else:
                throttled_since = None
            if time.time() - t0 > DEPLOY_WAIT_CAP_S:
                logger.error("[RPServerless] No worker became ready within %.0f s - scaling the endpoint back to 0.",
                             DEPLOY_WAIT_CAP_S)
                if not self.release_shared(req.owner, eid):
                    await _set_workers(eid, 0)
                raise ProviderUnavailable("The serverless worker never became ready (no GPU available or the image failed to start).")
            await asyncio.sleep(PING_POLL_S)
        logger.info("[RPServerless] Worker ready in %.0f s on %s (%s, about $%.2f/hr).", time.time() - t0, eid, label, cost)
        if req.on_boot:
            await req.on_boot(1, "Serverless worker starting", "done")
        return DeployResult(
            handle=eid, comfy_url=url, status_url=url + "/__status",
            headers={"Authorization": f"Bearer {config.RUNPOD_API_KEY}"},
            gpu_label=label, gpu_id="runpod-serverless", cost_per_hr=cost,
            detail={"endpoint_id": eid, "ready_seconds": round(time.time() - t0, 1)})

    def release_shared(self, owner: str, handle: str) -> bool:
        owned = self._owned_map()
        owned.pop(owner, None)
        return any(handle in items for items in owned.values())

    async def _scale_up(self, owner: str, eid: str, extra: dict) -> bool:
        call = asyncio.ensure_future(_set_workers(eid, 1, extra))
        try:
            return await asyncio.shield(call)
        except asyncio.CancelledError:
            # Terminate during this call: wait for it to land, then scale back down unless others use it.
            await asyncio.wait([call])
            if not self.release_shared(owner, eid):
                await _set_workers(eid, 0)
            raise

    async def terminate_owned(self, owner: str, reason: str = "") -> int:
        items = list(self._owned_map().get(owner, ()))
        n = 0
        for eid in items:
            if self.release_shared(owner, eid):
                logger.warning("[RPServerless] Endpoint %s stays up: another chat session is using it.", eid)
            elif await self.terminate(eid, reason):
                n += 1
            else:
                self.record(owner, eid)
                raise RuntimeError(f"could not stop endpoint {eid}")
        return n

    async def status(self, handle: str) -> str:
        try:
            ep = await get_endpoint(handle)
        except Exception:
            return "error"
        if ep is None or int((ep.get("workers") or {}).get("max") or 0) == 0:
            return "gone"
        return "running" if await _ping(ENDPOINT_HOST.format(id=handle)) == 200 else "starting"

    async def terminate(self, handle: str, reason: str = "") -> bool:
        logger.info("[RPServerless] Stopping endpoint %s (%s).", handle, reason or "no reason given")
        try:
            return await _set_workers(handle, 0)
        except Exception as exc:
            logger.error("[RPServerless] Could not stop endpoint %s: %s", handle, exc)
            return False

    async def terminate_all(self, reason: str = "") -> int:
        eid = load_endpoint_id()
        if not eid or not config.RUNPOD_API_KEY:
            return 0
        was_up = 0
        try:
            ep = await get_endpoint(eid)
            if ep is None:
                return 0
            was_up = 1 if int((ep.get("workers") or {}).get("max") or 0) > 0 else 0
        except Exception as exc:
            logger.warning("[RPServerless] Could not read endpoint %s before stopping it: %s", eid, exc)
        self._owned_map().clear()
        await self.terminate(eid, reason or "terminate_all")
        return was_up

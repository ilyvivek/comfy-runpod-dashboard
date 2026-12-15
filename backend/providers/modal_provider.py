"""Modal compute provider ("Where to generate" -> Modal).

The app never imports the Modal SDK: it talks plain HTTPS to the four control
endpoints of the deployed Modal app "crd-comfy" (modal_app/comfy_session.py),
guarded by the shared secret header X-CRD-Secret. The endpoint URLs and the
secret live in provider_modal.json next to app_settings.json (NOT in .env).

handle = the session id (e.g. "crd-ab12cd34ef"); the Modal call id is kept in
DeployResult.detail["call_id"].
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from typing import Any

import httpx

from backend.providers.base import (
    LABEL_PREFIX, ComputeProvider, DeployRequest, DeployResult, ProviderUnavailable,
)

logger = logging.getLogger("ModalProvider")

SETTINGS_FILE = "provider_modal.json"

# Modal per-second prices (verified 2026-12-15) and nominal VRAM per GPU string.
PRICE_PER_SEC = {
    "L4": 0.000206, "A10": 0.000275, "L40S": 0.000553,
    "A100-40GB": 0.000608, "A100-80GB": 0.000747, "H100": 0.001192,
}
NOMINAL_VRAM_GB = {"L4": 24, "A10": 24, "L40S": 48, "A100-40GB": 40, "A100-80GB": 80, "H100": 80}

# Giving up on a DEPLOY that never gets a GPU (nothing bills before the machine
# starts). This is NOT a boot/stall timeout for a running session.
DEPLOY_WAIT_S = 600.0
POLL_S = 3.0


def _settings_path():
    from backend.data_paths import data_file
    return data_file(SETTINGS_FILE)


def _load() -> dict[str, Any]:
    try:
        p = _settings_path()
        if p.exists():
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return raw
    except Exception as exc:
        logger.warning("[Modal] Could not read %s: %s", SETTINGS_FILE, exc)
    return {}


def _gpu_key(raw_name: str) -> str:
    """Map nvidia-smi's name ('NVIDIA L40S', 'NVIDIA A100-SXM4-80GB'...) to a price key."""
    n = (raw_name or "").upper()
    if "L40S" in n:
        return "L40S"
    if "H100" in n:
        return "H100"
    if "A100" in n:
        return "A100-80GB" if "80" in n else "A100-40GB"
    if "A10" in n:
        return "A10"
    if "L4" in n:
        return "L4"
    return ""


class ModalProvider(ComputeProvider):
    key = "modal"
    label = "Modal"

    # -- helpers -----------------------------------------------------------
    def _headers(self, cfg: dict[str, Any]) -> dict[str, str]:
        return {"X-CRD-Secret": str(cfg.get("secret") or "")}

    def configured(self) -> tuple[bool, str]:
        cfg = _load()
        need = ("start_url", "status_url", "stop_url", "stop_all_url", "secret")
        missing = [k for k in need if not cfg.get(k)]
        if missing:
            return False, ("Modal is not set up yet: provider_modal.json is missing "
                           + ", ".join(missing) + " (deploy modal_app/comfy_session.py first).")
        return True, ""

    async def _req(self, method: str, url: str, cfg: dict[str, Any], *, json_body: Any = None,
                   params: dict | None = None, timeout: float = 60.0) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as c:
            r = await c.request(method, url, headers=self._headers(cfg), json=json_body, params=params)
        if r.status_code >= 400:
            raise RuntimeError(f"Modal control endpoint answered HTTP {r.status_code}: {r.text[:200]}")
        try:
            return r.json()
        except Exception:
            raise RuntimeError(f"Modal control endpoint returned non-JSON: {r.text[:200]}")

    # -- contract ----------------------------------------------------------
    async def deploy(self, req: DeployRequest) -> DeployResult:
        ok, why = self.configured()
        if not ok:
            raise ProviderUnavailable(why)
        cfg = _load()
        sid = LABEL_PREFIX + uuid.uuid4().hex[:10]
        t0 = time.time()
        logger.info("[Modal] Starting session %s (min VRAM %.0f GB, %d model(s), bootstrap %d bytes).",
                    sid, req.min_vram_gb, len(req.models or []), len(req.bootstrap))
        body = {
            "session_id": sid,
            "bootstrap": req.bootstrap,
            "env": {str(k): str(v) for k, v in (req.env or {}).items()},
            "min_vram_gb": req.min_vram_gb,
        }
        try:
            started = await self._req("POST", cfg["start_url"], cfg, json_body=body, timeout=120.0)
        except Exception as exc:
            raise ProviderUnavailable(f"Modal start request failed: {exc}") from exc
        call_id = started.get("call_id", "")
        tier = started.get("tier", "")
        logger.info("[Modal] Session %s accepted in %.1f s (call %s, tier %s); waiting for a GPU + tunnels.",
                    sid, time.time() - t0, call_id, tier)

        rec: dict[str, Any] = {}
        while time.time() - t0 < DEPLOY_WAIT_S:
            await asyncio.sleep(POLL_S)
            try:
                rec = await self._req("GET", cfg["status_url"], cfg, params={"session_id": sid}, timeout=30.0)
            except Exception as exc:
                logger.warning("[Modal] Status poll for %s failed (will retry): %s", sid, exc)
                continue
            if rec.get("state") == "gone":
                await self.terminate(sid, "session ended before it published URLs")
                raise ProviderUnavailable("Modal session ended before ComfyUI started (no GPU capacity or a start error).")
            if rec.get("comfy_url") and rec.get("status_url"):
                break
        else:
            await self.terminate(sid, "no GPU granted in time")
            raise ProviderUnavailable(
                f"Modal did not grant a GPU within {DEPLOY_WAIT_S:.0f} s (expected a published URL, found none). Nothing is running.")

        gkey = _gpu_key(rec.get("gpu_name", ""))
        vram_gb = NOMINAL_VRAM_GB.get(gkey) or int(round((rec.get("vram_mb") or 0) / 1024))
        gpu_name = gkey or str(rec.get("gpu_name") or "GPU")
        label = f"{gpu_name} · {vram_gb} GB VRAM"
        cost = PRICE_PER_SEC.get(gkey, 0.0) * 3600
        if req.on_boot:
            try:
                await req.on_boot(1, f"{gpu_name} on Modal accepted — booting", "active")
            except Exception as exc:
                logger.warning("[Modal] on_boot callback failed: %s", exc)
        logger.info("[Modal] Session %s is on %s (%.2f $/hr); ComfyUI %s, helper %s after %.1f s.",
                    sid, label, cost, rec["comfy_url"], rec["status_url"], time.time() - t0)
        return DeployResult(
            handle=sid,
            comfy_url=str(rec["comfy_url"]).rstrip("/"),
            status_url=str(rec["status_url"]).rstrip("/"),
            headers={},
            gpu_label=label,
            gpu_id=gkey or gpu_name,
            cost_per_hr=cost,
            detail={"call_id": call_id, "tier": tier, "accepted_s": round(time.time() - t0, 1)},
        )

    async def status(self, handle: str) -> str:
        ok, _ = self.configured()
        if not ok:
            return "error"
        cfg = _load()
        try:
            rec = await self._req("GET", cfg["status_url"], cfg, params={"session_id": handle}, timeout=30.0)
        except Exception as exc:
            logger.warning("[Modal] Status check for %s failed: %s", handle, exc)
            return "error"
        st = rec.get("state")
        if st == "gone" or st == "ended":
            return "gone"
        if st in ("spawned", "booting"):
            return "starting" if not rec.get("comfy_url") else "running"
        return "running"

    async def terminate(self, handle: str, reason: str = "") -> bool:
        ok, _ = self.configured()
        if not ok:
            return True
        cfg = _load()
        for attempt in (1, 2, 3):
            try:
                res = await self._req("POST", cfg["stop_url"], cfg, json_body={"session_id": handle}, timeout=60.0)
                logger.info("[Modal] Terminated session %s (%s): %s", handle, reason or "no reason given", res)
                return True
            except Exception as exc:
                logger.warning("[Modal] Terminate of %s failed (attempt %d/3): %s", handle, attempt, exc)
                await asyncio.sleep(2.0)
        return False

    async def terminate_all(self, reason: str = "") -> int:
        ok, _ = self.configured()
        if not ok:
            return 0
        cfg = _load()
        for attempt in (1, 2, 3):
            try:
                res = await self._req("POST", cfg["stop_all_url"], cfg, json_body={}, timeout=90.0)
                n = int(res.get("stopped") or 0)
                logger.info("[Modal] Stopped %d Modal session(s) (%s).", n, reason or "no reason given")
                return n
            except Exception as exc:
                logger.warning("[Modal] stop_all failed (attempt %d/3): %s", attempt, exc)
                await asyncio.sleep(2.0)
        return 0

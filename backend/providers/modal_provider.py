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

# CPU (4 cores @ $0.0000131/s) + RAM (24 GiB @ $0.00000222/s) container overhead $/hr
CPU_CORES = 4.0
RAM_GIB = 24.0
OVERHEAD_PER_HR = round(CPU_CORES * 0.0000131 * 3600 + RAM_GIB * 0.00000222 * 3600, 4)

# Verified Modal pricing (modal.com/pricing, 2026-12-15); Blackwell excluded until CUDA 13 image exists.
MODAL_GPU_CATALOG = [
    {"id": "T4", "displayName": "NVIDIA T4", "memoryInGb": 16, "gpu_price_hr": 0.54},
    {"id": "L4", "displayName": "NVIDIA L4", "memoryInGb": 24, "gpu_price_hr": 0.74},
    {"id": "A10", "displayName": "NVIDIA A10G", "memoryInGb": 24, "gpu_price_hr": 0.99},
    {"id": "L40S", "displayName": "NVIDIA L40S", "memoryInGb": 48, "gpu_price_hr": 1.99},
    {"id": "A100-40GB", "displayName": "NVIDIA A100 40GB", "memoryInGb": 40, "gpu_price_hr": 2.19},
    {"id": "A100-80GB", "displayName": "NVIDIA A100 80GB", "memoryInGb": 80, "gpu_price_hr": 2.69},
    {"id": "H100", "displayName": "NVIDIA H100", "memoryInGb": 80, "gpu_price_hr": 4.29},
    {"id": "H200", "displayName": "NVIDIA H200", "memoryInGb": 141, "gpu_price_hr": 4.99},
]
BLACKWELL_EXCLUDED = ("B200", "B300", "RTX PRO 6000")

PRICE_PER_SEC = {
    g["id"]: round((g["gpu_price_hr"] + OVERHEAD_PER_HR) / 3600.0, 6)
    for g in MODAL_GPU_CATALOG
}
NOMINAL_VRAM_GB = {g["id"]: g["memoryInGb"] for g in MODAL_GPU_CATALOG}


def list_gpu_types() -> list[dict[str, Any]]:
    """Curated Modal GPU catalog matching RunPod's /api/gpus item shape (all-in $/hr)."""
    out = []
    for g in MODAL_GPU_CATALOG:
        all_in = round(float(g["gpu_price_hr"]) + OVERHEAD_PER_HR, 4)
        vram = int(g["memoryInGb"])
        out.append({
            "id": g["id"],
            "label": f"{g['displayName']} · {vram} GB VRAM",
            "displayName": g["displayName"],
            "vram_gb": vram,
            "gpu_price_hr": g["gpu_price_hr"],
            "overhead_hr": OVERHEAD_PER_HR,
            "cost_per_hr": all_in,
            "community_price": all_in,
            "secure_price": all_in,
            "clouds": ["MODAL"],
            "provider": "modal",
        })
    return out


# Wait per candidate GPU to accept + open tunnels before trying the next ranked GPU
# (unaccepted containers bill $0). Overall cap matches DEPLOY_WAIT_S.
DEPLOY_WAIT_S = 600.0
ACCEPT_WAIT_S = 45.0
POLL_S = 2.0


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
    if "H200" in n:
        return "H200"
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
    if "T4" in n:
        return "T4"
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
    def list_gpu_types(self) -> list[dict[str, Any]]:
        return list_gpu_types()

    async def deploy(self, req: DeployRequest) -> DeployResult:
        ok, why = self.configured()
        if not ok:
            raise ProviderUnavailable(why)
        cfg = _load()
        candidates = [
            g for g in (req.gpu_order or [])
            if g in NOMINAL_VRAM_GB and not any(b in g.upper() for b in BLACKWELL_EXCLUDED)
        ]
        if not candidates:
            candidates = [
                g["id"] for g in MODAL_GPU_CATALOG
                if float(g["memoryInGb"]) >= float(req.min_vram_gb or 0)
            ]
        if not candidates:
            raise ProviderUnavailable(f"No Modal GPU meets >= {req.min_vram_gb:.0f} GB VRAM.")

        attempts: list[dict[str, Any]] = []
        last_err = "no Modal GPU granted capacity"
        total_start = time.time()

        for cand in candidates:
            if time.time() - total_start >= DEPLOY_WAIT_S:
                break
            sid = LABEL_PREFIX + uuid.uuid4().hex[:10]
            t0 = time.time()
            cat_entry = next((x for x in MODAL_GPU_CATALOG if x["id"] == cand), None)
            all_in_price = round((cat_entry["gpu_price_hr"] + OVERHEAD_PER_HR) if cat_entry else PRICE_PER_SEC.get(cand, 0.0) * 3600, 4)
            logger.info(
                "[Modal] Trying %s ($%.4f/hr all-in) session %s (min VRAM %.0f GB, %d model(s)).",
                cand, all_in_price, sid, req.min_vram_gb, len(req.models or []),
            )
            body = {
                "session_id": sid,
                "bootstrap": req.bootstrap,
                "env": {str(k): str(v) for k, v in (req.env or {}).items()},
                "min_vram_gb": req.min_vram_gb,
                "gpu": cand,
            }
            self.record(req.owner, sid)   # we made the id, so it is ours before Modal even answers
            try:
                post = asyncio.ensure_future(self._req("POST", cfg["start_url"], cfg, json_body=body, timeout=120.0))
                try:
                    started = await asyncio.shield(post)
                except asyncio.CancelledError:
                    # Terminate during the start call: wait for Modal's answer, then stop that session.
                    await asyncio.wait([post])
                    post.exception()
                    await self.terminate(sid, "deploy cancelled")
                    raise
            except Exception as exc:
                last_err = f"{cand} start error: {exc}"
                attempts.append({"gpu_id": cand, "cloud": "MODAL", "price": all_in_price, "ok": False, "error": str(exc)[:160]})
                if req.strict_gpu:
                    raise ProviderUnavailable(last_err) from exc
                continue

            call_id = started.get("call_id", "")
            cost_hr = float(started.get("cost_per_hr") or all_in_price)
            logger.info("[Modal] Session %s accepted in %.1f s (gpu %s, call %s); waiting for container + tunnels.",
                        sid, time.time() - t0, cand, call_id)

            rec: dict[str, Any] = {}
            tunnels_ready = False
            wait_limit = min(ACCEPT_WAIT_S if len(candidates) > 1 and not req.strict_gpu else DEPLOY_WAIT_S,
                             max(15.0, DEPLOY_WAIT_S - (time.time() - total_start)))
            while time.time() - t0 < wait_limit:
                await asyncio.sleep(POLL_S)
                try:
                    rec = await self._req("GET", cfg["status_url"], cfg, params={"session_id": sid}, timeout=30.0)
                except Exception as exc:
                    logger.warning("[Modal] Status poll for %s failed (will retry): %s", sid, exc)
                    continue
                if rec.get("state") == "gone":
                    last_err = f"{cand} container exited before publishing URLs"
                    break
                if rec.get("comfy_url") and rec.get("status_url"):
                    tunnels_ready = True
                    break

            if not tunnels_ready:
                await self.terminate(sid, f"{cand} did not become ready in time")
                reason = last_err if rec.get("state") == "gone" else f"{cand} no GPU/tunnels within {wait_limit:.0f}s"
                attempts.append({"gpu_id": cand, "cloud": "MODAL", "price": cost_hr, "ok": False, "error": reason})
                logger.warning("[Modal] %s failed (%s) — %s", cand, reason, "strict_gpu stops here" if req.strict_gpu else "trying next ranked GPU")
                if req.strict_gpu:
                    raise ProviderUnavailable(f"Strict GPU '{cand}' failed: {reason}")
                continue

            gkey = _gpu_key(rec.get("gpu_name", "")) or cand
            vram_gb = NOMINAL_VRAM_GB.get(gkey) or int(round((rec.get("vram_mb") or 0) / 1024))
            gpu_name = (next((x["displayName"] for x in MODAL_GPU_CATALOG if x["id"] == gkey), None)) or gkey
            label = f"{gpu_name} · {vram_gb} GB VRAM"
            attempts.append({"gpu_id": gkey, "cloud": "MODAL", "price": cost_hr, "ok": True})
            if req.on_boot:
                try:
                    await req.on_boot(1, f"{gpu_name} on Modal accepted — booting", "active")
                except Exception as exc:
                    logger.warning("[Modal] on_boot callback failed: %s", exc)
            logger.info("[Modal] Session %s is on %s ($%.4f/hr all-in); ComfyUI %s, helper %s after %.1f s.",
                        sid, label, cost_hr, rec["comfy_url"], rec["status_url"], time.time() - t0)
            return DeployResult(
                handle=sid,
                comfy_url=str(rec["comfy_url"]).rstrip("/"),
                status_url=str(rec["status_url"]).rstrip("/"),
                headers={},
                gpu_label=label,
                gpu_id=gkey,
                cost_per_hr=cost_hr,
                detail={
                    "call_id": call_id,
                    "gpu": gkey,
                    "gpu_price_hr": started.get("gpu_price_hr") or (cat_entry["gpu_price_hr"] if cat_entry else 0.0),
                    "overhead_hr": started.get("overhead_hr") or OVERHEAD_PER_HR,
                    "accepted_s": round(time.time() - t0, 1),
                    "container_start_ts": float(rec.get("created_at") or t0),
                    "attempts": attempts,
                },
            )

        raise ProviderUnavailable(f"Modal could not start any GPU ({last_err}). Nothing is running.")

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
                self.forget(handle)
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

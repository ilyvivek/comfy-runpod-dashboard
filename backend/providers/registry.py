"""Compute-provider registry ("Where to generate", user-approved plan 2026-12-15).

Four providers: runpod_pod (today's pods, the DEFAULT, handled inside
runpod_manager.py exactly as before), runpod_serverless, modal, vast.
The three non-pod providers live in their own modules and are imported LAZILY
(and with literal import statements so the packaged exe bundles them): a
missing or broken module is logged and that provider simply reports "not set
up" — it can never break the app.

The user's choice is stored in app_settings.json (key "compute_provider").
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

logger = logging.getLogger(__name__)

SETTING_KEY = "compute_provider"
DEFAULT_KEY = "runpod_pod"

# key -> (label, module path, class name). runpod_pod has no module: it is the
# existing pod code path in runpod_manager.py.
PROVIDERS: dict[str, tuple[str, Optional[str], Optional[str]]] = {
    "runpod_pod": ("RunPod Pod", None, None),
    "runpod_serverless": ("RunPod Serverless", "backend.providers.runpod_serverless", "RunPodServerlessProvider"),
    "modal": ("Modal", "backend.providers.modal_provider", "ModalProvider"),
    "vast": ("Vast.ai", "backend.providers.vast_provider", "VastProvider"),
}

_instances: dict[str, Any] = {}
_load_errors: dict[str, str] = {}


def label_for(key: str) -> str:
    return PROVIDERS.get(key, (key,))[0]


def _import_class(key: str):
    """Literal imports on purpose: PyInstaller only bundles modules it can see."""
    if key == "runpod_serverless":
        from backend.providers.runpod_serverless import RunPodServerlessProvider as cls
    elif key == "modal":
        from backend.providers.modal_provider import ModalProvider as cls
    elif key == "vast":
        from backend.providers.vast_provider import VastProvider as cls
    else:
        raise KeyError(key)
    return cls


def get_provider(key: str) -> Optional[Any]:
    """Provider instance for a non-pod key, or None (unknown key, runpod_pod, or module missing/broken)."""
    if key not in PROVIDERS or key == "runpod_pod":
        return None
    if key in _instances:
        return _instances[key]
    try:
        inst = _import_class(key)()
        _instances[key] = inst
        _load_errors.pop(key, None)
        return inst
    except Exception as exc:
        msg = f"{type(exc).__name__}: {exc}"
        if _load_errors.get(key) != msg:
            logger.warning("[Providers] Could not load the %s provider (%s) — it will show as not set up.", label_for(key), msg)
        _load_errors[key] = msg
        return None


def get_selected() -> str:
    try:
        from backend.generation_queue import _load_app_settings
        raw = str(_load_app_settings().get(SETTING_KEY) or DEFAULT_KEY)
    except Exception as exc:
        logger.warning("[Providers] Could not read the saved provider choice (%s) — using %s.", exc, DEFAULT_KEY)
        return DEFAULT_KEY
    if raw not in PROVIDERS:
        logger.warning("[Providers] Saved provider '%s' is unknown (expected one of %s) — using %s.", raw, sorted(PROVIDERS), DEFAULT_KEY)
        return DEFAULT_KEY
    return raw


def set_selected(key: str) -> str:
    if key not in PROVIDERS:
        raise ValueError(f"Unknown provider '{key}'. Choose one of: {', '.join(PROVIDERS)}.")
    from backend.generation_queue import _save_app_settings
    _save_app_settings({SETTING_KEY: key})
    logger.info("[Providers] Where to generate set to %s (%s).", label_for(key), key)
    return key


def _configured(key: str) -> tuple[bool, str]:
    if key == "runpod_pod":
        try:
            from backend.config import RUNPOD_API_KEY
            if RUNPOD_API_KEY:
                return True, ""
            return False, "RUNPOD_API_KEY is not set in .env"
        except Exception:
            return True, ""
    prov = get_provider(key)
    if prov is None:
        return False, "This provider is not installed in this build" + (f" ({_load_errors[key]})" if key in _load_errors else "")
    try:
        ok, reason = prov.configured()
        return bool(ok), str(reason or "")
    except Exception as exc:
        logger.warning("[Providers] %s configured() check failed: %s", label_for(key), exc)
        return False, f"Setup check failed: {exc}"


def list_providers() -> list[dict[str, Any]]:
    sel = get_selected()
    out = []
    for key, (label, _m, _c) in PROVIDERS.items():
        ok, reason = _configured(key)
        out.append({"key": key, "label": label, "configured": ok, "reason": "" if ok else reason, "selected": key == sel})
    return out


async def terminate_all_configured(reason: str = "app close", timeout: float = 12.0) -> dict[str, Any]:
    """$0-IDLE: call terminate_all() on EVERY configured non-pod provider, all at
    once. Each runs in its own try + timeout, so one failure or hang never blocks
    the others (or the RunPod sweep, which the caller runs separately)."""
    results: dict[str, Any] = {}

    async def _one(key: str, prov: Any) -> None:
        try:
            n = await asyncio.wait_for(prov.terminate_all(reason), timeout=timeout)
            results[key] = n
            logger.warning("[Providers] terminate_all on %s (%s): stopped %s item(s).", label_for(key), reason, n)
        except asyncio.TimeoutError:
            results[key] = "timeout"
            logger.error("[Providers] terminate_all on %s TIMED OUT after %.0f s (%s) — check that provider's console for running items.", label_for(key), timeout, reason)
        except Exception as exc:
            results[key] = f"error: {exc}"
            logger.error("[Providers] terminate_all on %s FAILED (%s): %s — check that provider's console for running items.", label_for(key), reason, exc)

    jobs = []
    for key in PROVIDERS:
        if key == "runpod_pod":
            continue
        prov = get_provider(key)
        if prov is None:
            continue
        try:
            ok, _why = prov.configured()
        except Exception:
            ok = False
        if ok:
            jobs.append(_one(key, prov))
    if jobs:
        await asyncio.gather(*jobs, return_exceptions=True)
    return results

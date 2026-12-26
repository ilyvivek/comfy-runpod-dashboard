"""Per-(model, provider) scoring and cooldown for OpenRouter.

Persists stats to ``data_dir() / "openrouter_provider_stats.json"`` so
providers that repeatedly fail or trigger hard content filters are
automatically cooled down for 24 hours. [ProviderScore] logs."""
from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any

from backend.data_paths import data_file

logger = logging.getLogger("AIEngine")

_FILE = "openrouter_provider_stats.json"
_LOCK = threading.RLock()
_COOLDOWN_SECONDS = 86400.0  # 24 hours


def _load() -> dict[str, Any]:
    path = data_file(_FILE)
    if not path.exists():
        return {"stats": {}, "manual_ignore": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {"stats": {}, "manual_ignore": {}}
        data.setdefault("stats", {})
        data.setdefault("manual_ignore", {})
        return data
    except Exception as exc:
        logger.warning("[ProviderScore] Could not read %s (%s); starting fresh.", path, exc)
        return {"stats": {}, "manual_ignore": {}}


def _save(data: dict[str, Any]) -> None:
    path = data_file(_FILE)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception as exc:
        logger.warning("[ProviderScore] Could not save %s (%s).", path, exc)


def _key(model: str, provider: str) -> str:
    return f"{model}|{provider}"


def record_success(model: str, provider: str, latency_s: float) -> None:
    if not model or not provider:
        return
    with _LOCK:
        data = _load()
        k = _key(model, provider)
        entry = data["stats"].get(k) or {}
        n = int(entry.get("successes") or 0) + 1
        old_avg = float(entry.get("avg_latency_s") or 0.0)
        new_avg = ((old_avg * (n - 1)) + float(latency_s)) / n if n > 1 else float(latency_s)
        entry.update({
            "successes": n,
            "failures": int(entry.get("failures") or 0),
            "consecutive_failures": 0,
            "avg_latency_s": round(new_avg, 3),
            "cooldown_until": 0.0,
            "last_error": str(entry.get("last_error") or ""),
            "last_updated": time.time(),
        })
        data["stats"][k] = entry
        _save(data)


def record_failure(model: str, provider: str, reason: str) -> None:
    if not model or not provider:
        return
    with _LOCK:
        data = _load()
        k = _key(model, provider)
        entry = data["stats"].get(k) or {}
        consec = int(entry.get("consecutive_failures") or 0) + 1
        failures = int(entry.get("failures") or 0) + 1
        reason_l = str(reason or "").lower()
        hard_filter = (
            "data_inspection_failed" in reason_l
            or "content_filter" in reason_l
            or ("finish_reason=error" in reason_l and "content=0" in reason_l)
        )
        cooldown_until = float(entry.get("cooldown_until") or 0.0)
        if consec >= 2 or hard_filter:
            cooldown_until = time.time() + _COOLDOWN_SECONDS
            logger.warning(
                "[ProviderScore] Cooling down %s for 24h (consecutive_failures=%d, hard_filter=%s, reason=%s).",
                k, consec, hard_filter, str(reason)[:200],
            )
        entry.update({
            "successes": int(entry.get("successes") or 0),
            "failures": failures,
            "consecutive_failures": consec,
            "avg_latency_s": float(entry.get("avg_latency_s") or 0.0),
            "cooldown_until": cooldown_until,
            "last_error": str(reason or "")[:300],
            "last_updated": time.time(),
        })
        data["stats"][k] = entry
        _save(data)


def ignored_providers(model: str) -> list[str]:
    if not model:
        return []
    now = time.time()
    out: list[str] = []
    seen: set[str] = set()
    prefix = f"{model}|"
    with _LOCK:
        data = _load()
        for k, entry in (data.get("stats") or {}).items():
            if not k.startswith(prefix) or not isinstance(entry, dict):
                continue
            if float(entry.get("cooldown_until") or 0.0) > now:
                prov = k[len(prefix):]
                if prov and prov not in seen:
                    seen.add(prov)
                    out.append(prov)
        manual = data.get("manual_ignore")
        if isinstance(manual, list):
            for prov in manual:
                p = str(prov or "").strip()
                if p and p not in seen:
                    seen.add(p)
                    out.append(p)
        elif isinstance(manual, dict):
            for key in ("*", model):
                for prov in (manual.get(key) or []):
                    p = str(prov or "").strip()
                    if p and p not in seen:
                        seen.add(p)
                        out.append(p)
    return out


def clear_cooldowns(model: str) -> None:
    if not model:
        return
    prefix = f"{model}|"
    with _LOCK:
        data = _load()
        changed = False
        for k, entry in (data.get("stats") or {}).items():
            if k.startswith(prefix) and isinstance(entry, dict):
                if float(entry.get("cooldown_until") or 0.0) > 0.0 or int(entry.get("consecutive_failures") or 0) > 0:
                    entry["cooldown_until"] = 0.0
                    entry["consecutive_failures"] = 0
                    changed = True
        if changed:
            _save(data)
            logger.info("[ProviderScore] Cleared active cooldowns for model=%s.", model)

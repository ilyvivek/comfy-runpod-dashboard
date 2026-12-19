"""CASES: batch1219_g_ai_refusal_reroute_offline

OFFLINE (no app, no pod, no AI call, $0) - harness finding 2026-12-19: the OpenRouter
endpoint "alibaba" refused 3 of 3 turns ("Output data may contain inappropriate content")
and was kept as the sticky previous endpoint, so the agent turn died with no plan.
  1 The endpoint chooser skips an endpoint listed in exclude_slugs and picks the next cheapest.
  2 AUTO selection skips an endpoint that refused in the last hour, even when it is the
    sticky previous endpoint; once the hour has passed it is allowed again.
  3 A PINNED endpoint (the user's own choice) is never overridden by the refusal memory.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1219_g_ai_refusal_reroute_offline
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

name = "batch1219_g_ai_refusal_reroute_offline"
needs_app = False

_ENDPOINTS = [
    {"slug": "alibaba", "provider_name": "Alibaba", "pricing": {"prompt": "0.0000001", "completion": "0.0000002"},
     "supports_streaming": True, "uptime": 99.0, "latency": 100},
    {"slug": "relace", "provider_name": "Relace", "pricing": {"prompt": "0.00000012", "completion": "0.00000024"},
     "supports_streaming": True, "uptime": 99.0, "latency": 100},
]


def _catalog():
    from backend import model_catalog as mc
    cat = mc.ModelCatalog.__new__(mc.ModelCatalog)

    async def _fetch(model, api_key, force=False):
        return {"endpoints": [dict(e) for e in _ENDPOINTS], "source": "test", "note": ""}

    cat.fetch_endpoints = _fetch
    return cat


async def setup(harness: dict) -> None:
    return None


async def teardown(harness: dict) -> None:
    try:
        from backend import assistant as a
        a._refused_endpoints_by_model.clear()
        a._last_endpoint_by_model.clear()
    except Exception:
        pass


async def check_chooser_excludes(harness: dict) -> dict:
    cat = _catalog()
    est = {"prompt_tokens": 1000, "completion_tokens": 500}
    plain = await cat.choose_endpoint("m", est, {"stream": True}, "k")
    excl = await cat.choose_endpoint("m", est, {"stream": True}, "k", exclude_slugs={"alibaba"})
    p1 = (plain.get("endpoint") or {}).get("slug")
    p2 = (excl.get("endpoint") or {}).get("slug")
    ok = p1 == "alibaba" and p2 == "relace" and excl.get("provider_obj", {}).get("only") == ["relace"]
    return {"ok": ok, "evidence": f"cheapest without exclusions={p1} (expected alibaba); with alibaba excluded={p2} (expected relace); provider object={excl.get('provider_obj')}"}


async def check_auto_skips_refused_sticky(harness: dict) -> dict:
    from backend import assistant as a
    orig_get = a.get_catalog
    orig_or = a._ai_router.thinking_is_openrouter
    a.get_catalog = _catalog
    a._ai_router.thinking_is_openrouter = lambda: True
    try:
        model = a._active_model
        msgs = [{"role": "user", "content": "Create image"}]
        sel = {"model": model, "mode": "auto", "provider": None, "allow_fallbacks": True}
        a._refused_endpoints_by_model.clear()
        a._last_endpoint_by_model[model] = {"slug": "alibaba", "ts": time.time()}
        _, before = await a._resolve_provider_for_request(msgs, 0, stream=True, api_key="k", selection=sel)
        a._refused_endpoints_by_model[model] = {"alibaba": time.time()}
        _, during = await a._resolve_provider_for_request(msgs, 0, stream=True, api_key="k", selection=sel)
        a._refused_endpoints_by_model[model] = {"alibaba": time.time() - a.REFUSAL_AVOID_SECONDS - 5}
        _, after = await a._resolve_provider_for_request(msgs, 0, stream=True, api_key="k", selection=sel)
        b, d, f = before.get("endpoint"), during.get("endpoint"), after.get("endpoint")
        ok = b == "alibaba" and d == "relace" and f == "alibaba"
        return {"ok": ok, "evidence": f"sticky alibaba, no refusal -> {b} (expected alibaba); refused <1 h ago -> {d} (expected relace); refusal older than {int(a.REFUSAL_AVOID_SECONDS)} s -> {f} (expected alibaba)"}
    finally:
        a.get_catalog = orig_get
        a._ai_router.thinking_is_openrouter = orig_or
        a._refused_endpoints_by_model.clear()
        a._last_endpoint_by_model.clear()


async def check_pinned_not_overridden(harness: dict) -> dict:
    from backend import assistant as a
    orig_or = a._ai_router.thinking_is_openrouter
    a._ai_router.thinking_is_openrouter = lambda: True
    try:
        model = a._active_model
        a._refused_endpoints_by_model[model] = {"alibaba": time.time()}
        sel = {"model": model, "mode": "pinned", "provider": "alibaba", "allow_fallbacks": False}
        obj, info = await a._resolve_provider_for_request([{"role": "user", "content": "x"}], 0, stream=True, api_key="k", selection=sel)
        ok = obj.get("only") == ["alibaba"] and info.get("endpoint") == "alibaba"
        return {"ok": ok, "evidence": f"pinned alibaba while it is in the refusal memory -> provider object {obj} (expected only alibaba)"}
    finally:
        a._ai_router.thinking_is_openrouter = orig_or
        a._refused_endpoints_by_model.clear()


checks = [
    {"name": "endpoint chooser skips an excluded endpoint", "fn": check_chooser_excludes},
    {"name": "auto selection skips an endpoint that refused, even when sticky", "fn": check_auto_skips_refused_sticky},
    {"name": "a pinned endpoint is never overridden", "fn": check_pinned_not_overridden},
]

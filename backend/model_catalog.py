"""OpenRouter model + endpoint catalog and the shared cost engine.

WHY THIS EXISTS (user request 2026-11-01): the assistant could only pick a
MODEL, never the provider endpoint that actually serves it. This module turns
the model selector into a two-level choice: model -> endpoint (provider +
quantization), and it can AUTOMATICALLY pick the cheapest endpoint for the
selected model from the request's expected token mix.

It mirrors the cost model the repo already validated in
`.kilo/tools/cheapest-model.ps1` and `scripts/model-probe.js`:

    cost = input * $prompt + cacheRead * $cache_read + cacheWrite * $cache_write
           + (output + reasoning) * $completion        + per-request fee
           + image fee * image_count

REASONING IS BILLED AT THE COMPLETION RATE (the repo reproduced the user's real
$0.101408 to 6 decimals with this formula). Never price a conversation without
counting reasoning inside completion.

PRICE STRINGS: OpenRouter returns pricing as STRINGS. Every price is cast to
Decimal BEFORE arithmetic; multiplying a string repeats it, it does not compute.

All log messages are prefixed [ModelCatalog] and written in plain English.
"""
from __future__ import annotations

import logging
import time
from decimal import Decimal, InvalidOperation
from datetime import datetime, timezone
from typing import Any, Optional

import httpx

logger = logging.getLogger("ModelCatalog")

OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"
OPENROUTER_ENDPOINTS_URL = "https://openrouter.ai/api/v1/models/{model}/endpoints"
OPENROUTER_GENERATION_URL = "https://openrouter.ai/api/v1/generation?id={gid}"

MODEL_CACHE_TTL = 300.0      # 5 minutes for the model list
ENDPOINT_CACHE_TTL = 120.0   # 2 minutes for a model's endpoint list

# Reliability floor for the AUTOMATIC (cheapest) choice. Endpoints below this
# uptime are only used when nothing healthier exists.
MIN_UPTIME = 90.0

# Stickiness tolerance: if the endpoint used on the previous turn of this model
# is at most this much more expensive than the absolute cheapest, keep it so the
# provider's prompt cache is not thrown away mid-conversation.
STICKY_TOLERANCE = 1.10

# Rough vision cost so an image request is not priced as pure text. The exact
# number is provider-specific; the real charge comes back in usage.cost anyway.
IMAGE_TOKEN_ESTIMATE = 1000


def _dec(value: Any) -> Optional[Decimal]:
    """Cast an OpenRouter price (usually a string) to Decimal BEFORE math."""
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None


def _fnum(value: Any) -> Optional[float]:
    """Best-effort float for JSON output (usage.cost may be int/float/string)."""
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def normalize_provider(name: Any) -> str:
    """Lower-case provider display name into the slug OpenRouter accepts.

    Matches the proven probe format: "Baidu" -> "baidu", "Together AI" ->
    "togetherai". The endpoint slug is provider + quantization ("baidu/fp8").
    """
    s = str(name or "").strip().lower()
    return "".join(ch for ch in s if not ch.isspace())


def endpoint_slug(provider_name: Any, quantization: Any, provider_slug: Any = None) -> str:
    """Build the provider.only endpoint slug, e.g. "baidu/fp8"."""
    base = normalize_provider(provider_slug) or normalize_provider(provider_name) or "unknown"
    quant = str(quantization or "").strip()
    return f"{base}/{quant}" if quant else base


def _rate_per_1m(value: Any) -> Optional[float]:
    d = _dec(value)
    if d is None:
        return None
    return float(d * Decimal(1_000_000))


def _pricing_rates(pricing: dict[str, Any]) -> dict[str, Optional[float]]:
    """Human-readable per-1M rates for the UI (None when the field is absent)."""
    return {
        "prompt_per_1m": _rate_per_1m(pricing.get("prompt")),
        "completion_per_1m": _rate_per_1m(pricing.get("completion")),
        "cache_read_per_1m": _rate_per_1m(pricing.get("input_cache_read")),
        "cache_write_per_1m": _rate_per_1m(pricing.get("input_cache_write")),
        "request_fee": _fnum(pricing.get("request")),
        "image_fee": _fnum(pricing.get("image")),
        "internal_reasoning_per_1m": _rate_per_1m(pricing.get("internal_reasoning")),
    }


def price_usage(tokens: dict[str, Any], pricing: dict[str, Any]) -> dict[str, Any]:
    """Price a token mix against ONE endpoint's pricing card.

    `tokens` fields: prompt_tokens, cached_tokens, cache_write_tokens,
    completion_tokens, reasoning_tokens, images. `prompt_tokens` is the TOTAL
    prompt (cached is a SUBSET), matching OpenRouter's usage object; the
    uncached prompt is priced at the prompt rate and the cached part at the
    cache-read rate. Missing cache prices fall back to the prompt rate (the
    repo's conservative fallback).
    """
    prompt = max(0, int(_fnum(tokens.get("prompt_tokens")) or 0))
    cached = max(0, int(_fnum(tokens.get("cached_tokens")) or 0))
    cache_write = max(0, int(_fnum(tokens.get("cache_write_tokens")) or 0))
    completion = max(0, int(_fnum(tokens.get("completion_tokens")) or 0))
    images = max(0, int(_fnum(tokens.get("images")) or 0))

    p_prompt = _dec(pricing.get("prompt"))
    p_completion = _dec(pricing.get("completion"))
    p_cache_read = _dec(pricing.get("input_cache_read"))
    p_cache_write = _dec(pricing.get("input_cache_write"))
    p_request = _dec(pricing.get("request"))
    p_image = _dec(pricing.get("image"))

    cache_read_fallback = p_cache_read is None
    cache_write_fallback = p_cache_write is None
    if p_cache_read is None:
        p_cache_read = p_prompt
    if p_cache_write is None:
        p_cache_write = p_prompt
    if p_prompt is None:
        p_prompt = Decimal(0)
    if p_completion is None:
        p_completion = p_prompt
    if p_request is None:
        p_request = Decimal(0)
    if p_image is None:
        p_image = Decimal(0)

    prompt_uncached = max(0, prompt - cached)
    cost_prompt = Decimal(prompt_uncached) * p_prompt
    cost_cache_read = Decimal(cached) * p_cache_read
    cost_cache_write = Decimal(cache_write) * p_cache_write
    # Reasoning is billed at the completion rate and rides inside
    # `completion_tokens`, so it must NOT be added again here.
    cost_completion = Decimal(completion) * p_completion
    cost_request = p_request
    cost_images = Decimal(images) * p_image
    total = cost_prompt + cost_cache_read + cost_cache_write + cost_completion + cost_request + cost_images

    return {
        "prompt": float(cost_prompt),
        "cache_read": float(cost_cache_read),
        "cache_write": float(cost_cache_write),
        "completion": float(cost_completion),
        "request": float(cost_request),
        "images": float(cost_images),
        "total": float(total),
        "currency": "USD",
        "assumptions": {
            "cache_read_fell_back_to_prompt": cache_read_fallback,
            "cache_write_fell_back_to_prompt": cache_write_fallback,
            "reasoning_included_in_completion": True,
        },
    }


def _content_chars(content: Any) -> int:
    """Text length of one message content, ignoring base64 image payloads."""
    if isinstance(content, str):
        return len(content)
    if isinstance(content, list):
        total = 0
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text":
                total += len(str(part.get("text") or ""))
        return total
    return len(str(content or ""))


def estimate_tokens_for_request(
    messages: list[dict[str, Any]],
    image_count: int = 0,
    last_usage: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Estimate the NEXT call's token mix for endpoint comparison.

    When the model has a previous call's exact usage, that is the best base:
    next prompt is roughly the previous prompt + the previous completion + the
    new message. Otherwise fall back to a chars/4 heuristic. Image data URLs are
    never counted as text; each image adds a flat token estimate.
    """
    last_usage = last_usage or {}
    last_prompt = int(_fnum(last_usage.get("prompt_tokens")) or 0)
    last_completion = int(_fnum(last_usage.get("completion_tokens")) or 0)
    last_reasoning = int(_fnum(last_usage.get("reasoning_tokens")) or 0)
    last_cached = int(_fnum(last_usage.get("cached_tokens")) or 0)
    last_cache_write = int(_fnum(last_usage.get("cache_write_tokens")) or 0)

    if last_prompt:
        new_chars = _content_chars(messages[-1].get("content")) if messages else 0
        prompt = last_prompt + last_completion + max(0, new_chars // 4)
        completion = last_completion or 800
        cached = last_cached
        cache_write = last_cache_write
        reasoning = last_reasoning
        basis = "last-usage"
    else:
        total_chars = sum(_content_chars(m.get("content")) for m in messages)
        prompt = max(100, total_chars // 4)
        completion = 800
        cached = 0
        cache_write = 0
        reasoning = 0
        basis = "chars/4"

    prompt += max(0, int(image_count)) * IMAGE_TOKEN_ESTIMATE
    return {
        "prompt_tokens": int(prompt),
        "completion_tokens": int(completion),
        "reasoning_tokens": int(reasoning),
        "cached_tokens": int(cached),
        "cache_write_tokens": int(cache_write),
        "images": max(0, int(image_count)),
        "basis": basis,
    }


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ModelCatalog:
    """Fetch/cache OpenRouter models + endpoints and choose the cheapest one."""

    def __init__(self) -> None:
        self._models: dict[str, Any] = {"data": None, "ts": 0.0, "note": None}
        self._endpoints: dict[str, dict[str, Any]] = {}

    # ------------------------------------------------------------- models
    async def fetch_models(self, api_key: str, force: bool = False) -> dict[str, Any]:
        now = time.monotonic()
        cached = self._models
        fresh = cached.get("data") is not None and (now - float(cached.get("ts") or 0)) < MODEL_CACHE_TTL
        if fresh and not force:
            return {
                "models": cached["data"],
                "source": "cache",
                "fetched_at": cached.get("fetched_at"),
                "note": cached.get("note"),
            }
        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                resp = await client.get(
                    OPENROUTER_MODELS_URL,
                    headers={"Authorization": f"Bearer {api_key}"},
                )
                if resp.status_code != 200:
                    raise RuntimeError(f"OpenRouter returned HTTP {resp.status_code}")
                data = resp.json()
        except Exception as exc:
            logger.warning("[ModelCatalog] Model list fetch failed: %s", exc)
            if cached.get("data") is not None:
                return {
                    "models": cached["data"],
                    "source": "cache",
                    "fetched_at": cached.get("fetched_at"),
                    "note": f"Live refresh failed ({exc}); using cached list.",
                }
            return {"models": [], "source": "error", "fetched_at": _iso_now(), "note": f"Could not reach OpenRouter: {exc}"}

        models: list[dict[str, Any]] = []
        for m in (data.get("data") or []):
            mid = m.get("id") or ""
            if not mid:
                continue
            arch = m.get("architecture") or {}
            inputs = arch.get("input_modalities") or arch.get("input_modality") or []
            if isinstance(inputs, str):
                inputs = [inputs]
            if inputs and "text" not in inputs:
                continue
            models.append({
                "id": mid,
                "name": m.get("name") or mid,
                "pricing": m.get("pricing") or {},
                "context_length": m.get("context_length"),
                "top_provider": m.get("top_provider") or {},
                "vision": "image" in inputs,
            })
        self._models = {"data": models, "ts": time.monotonic(), "fetched_at": _iso_now(), "note": None}
        logger.info("[ModelCatalog] Loaded %d chat-capable model(s).", len(models))
        return {"models": models, "source": "live", "fetched_at": self._models["fetched_at"], "note": None}

    def _cached_model(self, model: str) -> Optional[dict[str, Any]]:
        for m in (self._models.get("data") or []):
            if m.get("id") == model:
                return m
        return None

    # ---------------------------------------------------------- endpoints
    def _normalize_endpoint(self, e: dict[str, Any], model: str, model_vision: Optional[bool]) -> dict[str, Any]:
        provider_name = e.get("provider_name") or e.get("provider") or e.get("name") or "unknown"
        provider_slug = e.get("provider_slug")
        quantization = e.get("quantization") or ""
        pricing = e.get("pricing") or {}
        if not pricing:
            cached = self._cached_model(model)
            if cached:
                pricing = cached.get("pricing") or {}
        # EXACT ROUTING SLUG (fix 2026-11-01): the endpoints API exposes the
        # authoritative provider.only/order slug in `tag` — e.g.
        # "open-inference/fp4", "wafer/us", "deepinfra/fp8/priority". Building it
        # from provider_name is WRONG when the display name differs from the slug
        # ("OpenInference" -> should be "open-inference") and it collapses
        # service-tier/region variants (deepinfra/fp8 vs .../flex vs .../priority).
        tag = str(e.get("tag") or "").strip()
        if tag:
            slug = tag
            base_slug = tag.split("/", 1)[0]
        else:
            base_slug = normalize_provider(provider_slug) or normalize_provider(provider_name)
            slug = endpoint_slug(provider_name, quantization, provider_slug)
        prompt_rate = _dec(pricing.get("prompt"))
        completion_rate = _dec(pricing.get("completion"))
        is_free = bool(e.get("is_free")) or (
            prompt_rate is not None and completion_rate is not None
            and prompt_rate == 0 and completion_rate == 0
        )
        supports_vision = e.get("supports_vision")
        if supports_vision is None:
            supports_vision = model_vision
        context_length = e.get("context_length")
        if context_length is None:
            cached = self._cached_model(model)
            if cached:
                context_length = cached.get("context_length")
        return {
            "slug": slug,
            "tag": tag,
            "provider_name": provider_name,
            "provider_slug": base_slug,
            "quantization": quantization,
            "service_tier": e.get("service_tier"),
            "status": e.get("status"),
            "pricing": pricing,
            "rates": _pricing_rates(pricing),
            "context_length": context_length,
            "max_completion_tokens": e.get("max_completion_tokens"),
            "supports_streaming": bool(e.get("supports_streaming", True)),
            "supports_vision": supports_vision,
            "supported_parameters": e.get("supported_parameters") or [],
            "uptime": _fnum(e.get("uptime_last_30m", e.get("uptime"))),
            "latency": _fnum(e.get("latency_last_30m", e.get("latency"))),
            "throughput": _fnum(e.get("throughput_last_30m", e.get("throughput"))),
            "is_free": is_free,
        }

    async def fetch_endpoints(self, model: str, api_key: str, force: bool = False) -> dict[str, Any]:
        now = time.monotonic()
        cached = self._endpoints.get(model)
        fresh = cached and (now - float(cached.get("ts") or 0)) < ENDPOINT_CACHE_TTL
        if fresh and not force:
            return {
                "endpoints": cached["data"],
                "source": "cache",
                "fetched_at": cached.get("fetched_at"),
                "note": cached.get("note"),
            }
        url = OPENROUTER_ENDPOINTS_URL.format(model=model)
        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                resp = await client.get(url, headers={"Authorization": f"Bearer {api_key}"})
                if resp.status_code != 200:
                    raise RuntimeError(f"OpenRouter returned HTTP {resp.status_code}")
                data = resp.json()
        except Exception as exc:
            logger.warning("[ModelCatalog] Endpoint fetch failed for %s: %s", model, exc)
            if cached:
                return {
                    "endpoints": cached["data"],
                    "source": "cache",
                    "fetched_at": cached.get("fetched_at"),
                    "note": f"Live refresh failed ({exc}); using cached endpoints.",
                }
            return {"endpoints": [], "source": "error", "fetched_at": _iso_now(), "note": f"Could not reach OpenRouter: {exc}"}

        raw = ((data.get("data") or {}).get("endpoints")) or []
        model_info = self._cached_model(model)
        model_vision = model_info.get("vision") if model_info else None
        endpoints = [self._normalize_endpoint(e, model, model_vision) for e in raw if isinstance(e, dict)]
        endpoints.sort(key=lambda e: (
            _dec(e["pricing"].get("prompt")) or Decimal(0),
            _dec(e["pricing"].get("completion")) or Decimal(0),
        ))
        self._endpoints[model] = {"data": endpoints, "ts": time.monotonic(), "fetched_at": _iso_now(), "note": None}
        logger.info("[ModelCatalog] Loaded %d endpoint(s) for %s.", len(endpoints), model)
        return {"endpoints": endpoints, "source": "live", "fetched_at": self._endpoints[model]["fetched_at"], "note": None}

    # ----------------------------------------------------------- selection
    async def choose_endpoint(
        self,
        model: str,
        estimate: dict[str, Any],
        constraints: dict[str, Any],
        api_key: str,
        last_endpoint: Optional[dict[str, Any]] = None,
        allow_free: bool = False,
        allow_fallbacks: bool = True,
        exclude_slugs: Optional[set[str]] = None,
    ) -> dict[str, Any]:
        """Pick the cheapest usable endpoint for `model` and the given mix.

        `exclude_slugs`: endpoints that recently REFUSED this app's content
        (OpenRouter stream error "may contain inappropriate content") are skipped.
        """
        result = await self.fetch_endpoints(model, api_key)
        endpoints = result.get("endpoints") or []
        note = result.get("note")
        source = result.get("source")
        if not endpoints:
            return {
                "endpoint": None,
                "provider_obj": {},
                "expected_cost": None,
                "breakdown": None,
                "candidates": [],
                "estimate": estimate,
                "source": source,
                "note": note or "No endpoint data; OpenRouter will route automatically.",
            }

        stream = bool(constraints.get("stream"))
        wants_vision = bool(constraints.get("vision"))
        need_context = int(_fnum(estimate.get("prompt_tokens")) or 0) + int(_fnum(estimate.get("completion_tokens")) or 0)
        need_completion = int(_fnum(estimate.get("completion_tokens")) or 0)

        usable: list[dict[str, Any]] = []
        for e in endpoints:
            if exclude_slugs and e.get("slug") in exclude_slugs:
                continue  # this endpoint refused the app's content recently
            pricing = e.get("pricing") or {}
            if _dec(pricing.get("prompt")) is None and _dec(pricing.get("completion")) is None:
                continue
            status = e.get("status")
            if isinstance(status, int) and status < 0:
                continue  # OpenRouter flags a disabled/errored endpoint with a negative status
            if e.get("is_free") and not allow_free:
                continue
            if stream and not e.get("supports_streaming"):
                continue
            if wants_vision and e.get("supports_vision") is False:
                continue
            ctx = e.get("context_length")
            if ctx and need_context and int(ctx) < need_context:
                continue
            max_out = e.get("max_completion_tokens")
            if max_out and need_completion and int(max_out) < need_completion:
                continue
            priced = price_usage(estimate, pricing)
            usable.append({**e, "expected_cost": priced["total"], "breakdown": priced})

        if not usable:
            return {
                "endpoint": None,
                "provider_obj": {},
                "expected_cost": None,
                "breakdown": None,
                "candidates": [],
                "estimate": estimate,
                "source": source,
                "note": "No endpoint matched the request constraints; OpenRouter will route automatically.",
            }

        healthy = [e for e in usable if e.get("uptime") is None or float(e.get("uptime") or 0) >= MIN_UPTIME]
        pool = healthy or usable
        pool.sort(key=lambda e: (
            e["expected_cost"],
            -(float(e.get("uptime") or 0)),
            float(e.get("latency") or 1e9),
        ))
        cheapest = pool[0]

        chosen = cheapest
        if last_endpoint and last_endpoint.get("slug"):
            slug = last_endpoint["slug"]
            prev = next((e for e in pool if e.get("slug") == slug), None)
            if prev is not None and prev["expected_cost"] <= cheapest["expected_cost"] * STICKY_TOLERANCE:
                chosen = prev
        sticky = chosen is not cheapest

        candidates = [
            {
                "slug": e.get("slug"),
                "tag": e.get("tag"),
                "provider_name": e.get("provider_name"),
                "quantization": e.get("quantization"),
                "service_tier": e.get("service_tier"),
                "expected_cost": e.get("expected_cost"),
                "pricing": e.get("pricing"),
                "rates": e.get("rates"),
                "uptime": e.get("uptime"),
                "latency": e.get("latency"),
                "is_free": e.get("is_free"),
            }
            for e in pool[:5]
        ]
        chosen_slug = chosen.get("slug")
        if not chosen_slug:
            return {
                "endpoint": None,
                "provider_obj": {},
                "expected_cost": None,
                "breakdown": None,
                "candidates": candidates,
                "estimate": estimate,
                "source": source,
                "note": "Cheapest endpoint had no provider slug; OpenRouter will route automatically.",
            }
        return {
            "endpoint": chosen,
            "provider_obj": {"only": [chosen_slug], "allow_fallbacks": bool(allow_fallbacks)},
            "expected_cost": chosen["expected_cost"],
            "breakdown": chosen["breakdown"],
            "candidates": candidates,
            "estimate": estimate,
            "source": source,
            "note": (
                f"Kept the previous endpoint ({chosen_slug}) for prompt-cache continuity."
                if sticky else ""
            ),
        }


_CATALOG: Optional[ModelCatalog] = None


def get_catalog() -> ModelCatalog:
    """One process-wide catalog so prices/caches are shared across requests."""
    global _CATALOG
    if _CATALOG is None:
        _CATALOG = ModelCatalog()
    return _CATALOG

"""Pure unit checks for the assistant endpoint cost engine (no network).

Run from the project root:

    python scripts/test_model_catalog.py

These tests pin the cost formula the repo validated in
`.kilo/tools/cheapest-model.ps1` (reasoning billed at the completion rate,
cached tokens priced at the cache-read rate, price strings cast to Decimal
before arithmetic) and the cheapest-endpoint choice. They intentionally avoid
any network call so they can run anywhere.
"""
from __future__ import annotations

import asyncio
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.model_catalog import (  # noqa: E402
    ModelCatalog,
    endpoint_slug,
    estimate_tokens_for_request,
    price_usage,
)


def _approx(a: float, b: float, eps: float = 1e-9) -> bool:
    return abs(float(a) - float(b)) <= eps


def test_price_formula() -> None:
    # 1000 prompt (200 cached), 500 completion, one request fee.
    tokens = {"prompt_tokens": 1000, "cached_tokens": 200, "completion_tokens": 500, "reasoning_tokens": 100}
    pricing = {
        "prompt": "0.000002",       # $2 / 1M
        "completion": "0.000004",   # $4 / 1M
        "input_cache_read": "0.0000005",  # $0.50 / 1M
        "request": "0.0001",
    }
    out = price_usage(tokens, pricing)
    # uncached prompt 800 * 0.000002 = 0.0016
    assert _approx(out["prompt"], 0.0016), out
    # cached 200 * 0.0000005 = 0.0001
    assert _approx(out["cache_read"], 0.0001), out
    # reasoning rides inside completion: 500 * 0.000004 = 0.002
    assert _approx(out["completion"], 0.002), out
    assert _approx(out["request"], 0.0001), out
    assert _approx(out["total"], 0.0038), out
    # Price strings must never be multiplied as strings.
    assert isinstance(Decimal(str(pricing["prompt"])) * Decimal(1000), Decimal)


def test_cache_fallback() -> None:
    # No cache-read price -> conservative fallback to the prompt rate.
    tokens = {"prompt_tokens": 100, "cached_tokens": 100, "completion_tokens": 0}
    pricing = {"prompt": "0.00001", "completion": "0.00002"}
    out = price_usage(tokens, pricing)
    assert _approx(out["cache_read"], 100 * 0.00001), out
    assert out["assumptions"]["cache_read_fell_back_to_prompt"] is True


def test_slug_and_estimate() -> None:
    assert endpoint_slug("Baidu", "fp8") == "baidu/fp8"
    assert endpoint_slug("Together AI", "") == "togetherai"
    messages = [{"role": "system", "content": "x" * 400}, {"role": "user", "content": "y" * 400}]
    est = estimate_tokens_for_request(messages, image_count=0, last_usage=None)
    assert est["prompt_tokens"] >= 100
    assert est["basis"] == "chars/4"
    est2 = estimate_tokens_for_request(
        messages, image_count=1,
        last_usage={"prompt_tokens": 1000, "completion_tokens": 200, "cached_tokens": 0},
    )
    assert est2["basis"] == "last-usage"
    assert est2["prompt_tokens"] >= 1000 + 200
    assert est2["images"] == 1


def test_choose_cheapest_endpoint() -> None:
    catalog = ModelCatalog()

    async def fake_fetch(model: str, api_key: str, force: bool = False) -> dict:
        return {
            "endpoints": [
                {"slug": "expensive/fp8", "provider_name": "Expensive", "provider_slug": "expensive", "quantization": "fp8",
                 "pricing": {"prompt": "0.00001", "completion": "0.00002"}, "rates": {}, "context_length": 128000,
                 "max_completion_tokens": 8192, "supports_streaming": True, "supports_vision": True,
                 "uptime": 99.9, "latency": 1.0, "is_free": False},
                {"slug": "cheap/fp8", "provider_name": "Cheap", "provider_slug": "cheap", "quantization": "fp8",
                 "pricing": {"prompt": "0.000001", "completion": "0.000002"}, "rates": {}, "context_length": 128000,
                 "max_completion_tokens": 8192, "supports_streaming": True, "supports_vision": True,
                 "uptime": 98.0, "latency": 2.0, "is_free": False},
                {"slug": "free/fp8", "provider_name": "Free", "provider_slug": "free", "quantization": "fp8",
                 "pricing": {"prompt": "0", "completion": "0"}, "rates": {}, "context_length": 128000,
                 "max_completion_tokens": 8192, "supports_streaming": True, "supports_vision": True,
                 "uptime": 99.0, "latency": 1.0, "is_free": True},
            ],
            "source": "test",
            "fetched_at": "now",
            "note": None,
        }

    catalog.fetch_endpoints = fake_fetch  # type: ignore[assignment]
    estimate = {"prompt_tokens": 1000, "completion_tokens": 500, "cached_tokens": 0, "cache_write_tokens": 0, "reasoning_tokens": 0, "images": 0}

    async def run() -> None:
        rec = await catalog.choose_endpoint("m", estimate, {"stream": True, "vision": False}, "k", allow_free=False)
        assert rec["endpoint"]["slug"] == "cheap/fp8", rec
        assert rec["provider_obj"] == {"only": ["cheap/fp8"], "allow_fallbacks": True}
        # Stickiness only keeps the previous endpoint when it is within
        # STICKY_TOLERANCE; "expensive" costs 10x "cheap", so cheap still wins.
        sticky = await catalog.choose_endpoint(
            "m", estimate, {"stream": True, "vision": False}, "k",
            last_endpoint={"slug": "expensive/fp8", "ts": 0}, allow_free=False,
        )
        assert sticky["endpoint"]["slug"] == "cheap/fp8", sticky

    asyncio.run(run())


def test_sticky_keeps_close_endpoint() -> None:
    catalog = ModelCatalog()

    async def fake_fetch(model: str, api_key: str, force: bool = False) -> dict:
        return {
            "endpoints": [
                {"slug": "a/fp8", "provider_name": "A", "pricing": {"prompt": "0.0000010", "completion": "0.0000020"},
                 "context_length": 128000, "max_completion_tokens": 8192, "supports_streaming": True,
                 "supports_vision": True, "uptime": 99.0, "latency": 1.0, "is_free": False},
                {"slug": "b/fp8", "provider_name": "B", "pricing": {"prompt": "0.00000105", "completion": "0.0000021"},
                 "context_length": 128000, "max_completion_tokens": 8192, "supports_streaming": True,
                 "supports_vision": True, "uptime": 99.0, "latency": 1.0, "is_free": False},
            ],
            "source": "test", "fetched_at": "now", "note": None,
        }

    catalog.fetch_endpoints = fake_fetch  # type: ignore[assignment]
    estimate = {"prompt_tokens": 1000, "completion_tokens": 500, "cached_tokens": 0, "cache_write_tokens": 0, "reasoning_tokens": 0, "images": 0}

    async def run() -> None:
        # B is ~5% more than A but was used last; within tolerance it is kept.
        rec = await catalog.choose_endpoint(
            "m", estimate, {"stream": True, "vision": False}, "k",
            last_endpoint={"slug": "b/fp8", "ts": 0}, allow_free=False,
        )
        assert rec["endpoint"]["slug"] == "b/fp8", rec

    asyncio.run(run())


def test_endpoint_uses_tag_slug() -> None:
    """The endpoints API's `tag` is the authoritative routing slug.

    "OpenInference" must not become "openinference" (the real slug has a
    hyphen), and service-tier variants keep their suffix.
    """
    catalog = ModelCatalog()
    base = {"pricing": {"prompt": "0.000001", "completion": "0.000002"}, "quantization": "fp4"}
    tagged = catalog._normalize_endpoint({**base, "provider_name": "OpenInference", "tag": "open-inference/fp4"}, "m", None)
    assert tagged["slug"] == "open-inference/fp4", tagged
    assert tagged["provider_slug"] == "open-inference", tagged
    tiered = catalog._normalize_endpoint(
        {"pricing": {"prompt": "0.000001", "completion": "0.000002"}, "provider_name": "DeepInfra",
         "quantization": "fp8", "tag": "deepinfra/fp8/priority", "service_tier": "priority"}, "m", None)
    assert tiered["slug"] == "deepinfra/fp8/priority", tiered
    assert tiered["service_tier"] == "priority", tiered
    # No tag -> fall back to provider + quantization.
    fallback = catalog._normalize_endpoint({**base, "provider_name": "Baidu", "quantization": "fp8"}, "m", None)
    assert fallback["slug"] == "baidu/fp8", fallback


def main() -> int:
    tests = [
        test_price_formula,
        test_cache_fallback,
        test_slug_and_estimate,
        test_choose_cheapest_endpoint,
        test_sticky_keeps_close_endpoint,
        test_endpoint_uses_tag_slug,
    ]
    failed = 0
    for fn in tests:
        try:
            fn()
            print(f"PASS {fn.__name__}")
        except AssertionError as exc:
            failed += 1
            print(f"FAIL {fn.__name__}: {exc}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"ERROR {fn.__name__}: {type(exc).__name__}: {exc}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

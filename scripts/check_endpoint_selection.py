"""LIVE check of the assistant endpoint-selection engine (no app, no pod).

For each model in the user's list it prices a representative request against
every OpenRouter endpoint and prints which endpoint AUTO would pick, with the
expected cost and the top candidates — the same decision the app makes at send
time. This costs $0 (GET-only) and needs OPENROUTER_API_KEY (root .env / dist\.env).

    .\\venv\\Scripts\\python.exe scripts\\check_endpoint_selection.py
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.config import openrouter_api_key  # noqa: E402
from backend.model_catalog import get_catalog, price_usage  # noqa: E402

MODELS = [
    "deepseek/deepseek-v4.1-flash",          # Tier B (the requested model)
    "deepseek/deepseek-v4-flash-0731",       # Tier A
    "z-ai/glm-5.3-flash",                    # Tier C
]
# Preferred endpoint from .kilo/rules/01-model-routing.md §1, for comparison.
PREFERRED = {
    "deepseek/deepseek-v4.1-flash": "open-inference/fp4",
    "deepseek/deepseek-v4-flash-0731": "open-inference/fp4",
    "z-ai/glm-5.3-flash": "open-inference/fp4",
}
ESTIMATE = {
    "prompt_tokens": 8000, "completion_tokens": 1200, "reasoning_tokens": 0,
    "cached_tokens": 0, "cache_write_tokens": 0, "images": 0,
}


async def main() -> int:
    key = openrouter_api_key()
    if not key:
        print("ERROR: OPENROUTER_API_KEY is not set (root .env / dist\\.env).")
        return 2
    catalog = get_catalog()
    await catalog.fetch_models(key)
    print("estimate: prompt=8,000 completion=1,200 (representative request)\n")
    failures = 0
    for model in MODELS:
        rec = await catalog.choose_endpoint(
            model, ESTIMATE, {"stream": True, "vision": False}, key,
            allow_free=False, allow_fallbacks=True,
        )
        endpoint = rec.get("endpoint") or {}
        slug = endpoint.get("slug") or "(none)"
        expected = rec.get("expected_cost")
        preferred = PREFERRED.get(model, "?")
        print(f"{model}")
        print(f"  AUTO -> {slug}   expected ${expected:.8f}" if expected is not None else f"  AUTO -> {slug}")
        print(f"  §1 preferred: {preferred}   note: {rec.get('note') or '(none)'}")
        for c in (rec.get("candidates") or [])[:4]:
            rates = c.get("rates") or {}
            print(f"    - {c.get('slug'):<28} ${c.get('expected_cost'):.8f}  "
                  f"in ${rates.get('prompt_per_1m') or 0:.4f}/1M out ${rates.get('completion_per_1m') or 0:.4f}/1M "
                  f"up {c.get('uptime')}")
        if not endpoint:
            failures += 1
        if endpoint and endpoint.get("is_free"):
            failures += 1
            print("    !! picked a FREE endpoint (auto must exclude free)")
        print()
    print(f"models checked: {len(MODELS)}, without a choice: {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

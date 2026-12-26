"""OpenRouter as an engine. The assistant's own chat code keeps calling
OpenRouter exactly as before; this small wrapper exists for places that need an
engine-shaped call (testing a configuration, a fallback to an OpenRouter
configuration). It never changes the existing behaviour. [AIEngine] logs."""
from __future__ import annotations

import logging
import time
from typing import AsyncIterator

import httpx

from backend.ai_engines.base import EngineError, EngineRequest, EngineResult, make_usage, redact

logger = logging.getLogger("AIEngine")

ENGINE_ID = "openrouter"
URL = "https://openrouter.ai/api/v1/chat/completions"


async def run(req: EngineRequest, stream: bool = False) -> AsyncIterator[dict]:
    from backend.config import openrouter_api_key

    key = openrouter_api_key()
    if not key:
        raise EngineError("OpenRouter has no key yet. Add OPENROUTER_API_KEY to the .env file next to the app.", "auth")
    messages = [{"role": "system", "content": req.system}] if req.system else []
    messages += list(req.messages)
    payload: dict = {"model": req.model, "messages": messages, "usage": {"include": True}}
    if req.max_tokens:
        payload["max_tokens"] = int(req.max_tokens)
    if req.temperature is not None:
        payload["temperature"] = req.temperature
    if req.effort:
        payload["reasoning"] = {"effort": req.effort}
    t0 = time.monotonic()
    logger.info("[AIEngine] OpenRouter call starting (model=%s, role=%s, purpose=%s).", req.model, req.role, req.purpose)
    try:
        async with httpx.AsyncClient(timeout=min(req.timeout, 300.0)) as client:
            resp = await client.post(URL, json=payload, headers={"Authorization": f"Bearer {key}"})
    except httpx.TimeoutException:
        raise EngineError("OpenRouter took too long to answer.", "timeout")
    except httpx.HTTPError as exc:
        raise EngineError(f"Could not reach OpenRouter ({redact(exc)}).", "crash")
    if resp.status_code != 200:
        kind = "auth" if resp.status_code in (401, 403) else ("limit" if resp.status_code == 429 else "crash")
        raise EngineError(f"OpenRouter returned HTTP {resp.status_code}: {redact(resp.text)[:250]}", kind)
    data = resp.json()
    if "error" in data:
        raise EngineError("OpenRouter reported an error: " + redact(data["error"])[:250], "crash")
    try:
        msg = data["choices"][0]["message"]
    except (KeyError, IndexError):
        raise EngineError("OpenRouter sent a reply the app could not read.", "bad_reply")
    u = data.get("usage") or {}
    finish_reason = (data["choices"][0] or {}).get("finish_reason") or ""
    provider = data.get("provider") or ""
    duration_s = time.monotonic() - t0
    logger.info(
        "[AIEngine] OpenRouter call done in %.1fs (model=%s, provider=%s, finish_reason=%s): content=%d chars, reasoning=%d chars, tokens in=%d out=%d.",
        duration_s,
        data.get("model") or req.model,
        provider or "unknown",
        finish_reason or "unknown",
        len(str(msg.get("content") or "")),
        len(str(msg.get("reasoning") or "")),
        u.get("prompt_tokens") or 0,
        u.get("completion_tokens") or 0,
    )
    usage = make_usage(ENGINE_ID, data.get("model") or req.model,
                       input_tokens=u.get("prompt_tokens") or 0, output_tokens=u.get("completion_tokens") or 0,
                       cached_tokens=((u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0),
                       thinking_tokens=((u.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0),
                       duration_s=duration_s, role=req.role, served_by="OpenRouter")
    usage["cost_usd"] = float(u.get("cost") or 0.0)
    yield {"type": "done", "result": EngineResult(text=str(msg.get("content") or ""), reasoning=str(msg.get("reasoning") or ""), usage=usage)}

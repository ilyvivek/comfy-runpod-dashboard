"""Built-in AI assistant powered by OpenRouter.

The assistant receives a snapshot of the app's current state (pod status, GPU
catalog, workflows, outputs) so it can give relevant help. API keys are NEVER
included in the snapshot — only "configured: yes/no" flags, per AGENTS.md.

All log messages are prefixed with [Assistant] and written in plain English.
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

from backend.config import HF_TOKEN, OPENROUTER_API_KEY, OPENROUTER_MODEL, CIVITAI_API_KEY
from backend.comfy_client import ComfyClient
from backend.runpod_manager import runpod_manager

logger = logging.getLogger("Assistant")

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

SYSTEM_PROMPT = """You are the friendly built-in assistant of the "Comfy RunPod Dashboard", a Windows app \
that rents ephemeral RunPod GPU pods, runs ComfyUI on them, generates images, and saves them locally.

How the app works (explain this to the user when relevant):
1. The user picks a GPU and optional model download links, then clicks "Launch Pod". A fresh pod is created; \
models download inside it at datacenter speed; ComfyUI starts. First boot can take 5-15 minutes.
2. When the status pill turns green (RUNNING), the user types a prompt and clicks "Generate". \
Progress streams into the Live Progress panel.
3. Finished images/videos are saved to the local outputs folder and appear in the Gallery. \
Clicking an image opens it full size.
4. "Terminate" destroys the pod instantly and billing stops. Closing the app also terminates the pod. \
An idle watchdog auto-terminates after inactivity. Cost is $0.00 whenever no pod is running.

Your job: help the user pick GPUs, choose models, write and improve prompts, tune settings \
(steps, CFG, seed, samplers), navigate the app, and understand costs. Be concise, plain-spoken, and practical. \
Use the live app-state snapshot provided in each request as ground truth about the current session.

Money rule: you NEVER offer to add funds or change billing — the user adds balance manually on provider websites.

Current app state snapshot:
"""


def _build_state_snapshot() -> str:
    """Collect a compact, secret-free summary of the app's current state."""
    pod = runpod_manager.state.to_dict()
    lines = [
        f"- Pod status: {pod['status']}",
        f"- Pod GPU: {pod['gpu_label'] or 'none selected yet'}",
        f"- Current cost rate: ${pod['cost_per_hr']}/hr; estimated session spend: ${pod['estimated_cost']}",
        f"- Pod runtime: {pod['runtime_minutes']} min; idle for: {pod['idle_minutes']} min",
        f"- ComfyUI URL: {pod['comfy_url'] or 'not available yet'}",
    ]
    if pod["error"]:
        lines.append(f"- Last error: {pod['error']}")

    try:
        import asyncio

        gpus = asyncio.get_event_loop().run_until_complete(runpod_manager.list_gpu_types())
        # Keep the snapshot small: 8 cheapest options.
        cheapest = sorted([g for g in gpus if g.get("cost_per_hr")], key=lambda g: g["cost_per_hr"])[:8]
        gpu_lines = [f"    {g['label']} — ${g['cost_per_hr']}/hr" for g in cheapest]
        lines.append(f"- Available GPUs (8 cheapest of {len(gpus)}):")
        lines.extend(gpu_lines)
    except Exception as exc:
        lines.append(f"- GPU catalog unavailable right now: {exc}")

    try:
        workflows = sorted(p.name for p in _workflows_dir().glob("*.json"))
        lines.append(f"- Workflows available: {', '.join(workflows) or 'none'}")
    except Exception:
        lines.append("- Workflows folder unreadable")

    try:
        from backend.config import OUTPUT_DIR

        total = sum(1 for _ in OUTPUT_DIR.rglob("*") if _.is_file())
        lines.append(f"- Generated files saved locally so far: {total}")
    except Exception:
        pass

    lines.append(f"- HuggingFace token configured: {'yes' if HF_TOKEN else 'no'}")
    lines.append(f"- Civitai token configured: {'yes' if CIVITAI_API_KEY else 'no'}")
    lines.append("- (API keys themselves are never shared with the assistant)")

    snapshot = "\n".join(lines)
    logger.info("[Assistant] State snapshot built (%d lines).", len(lines))
    return snapshot


def _workflows_dir():
    from backend.main import WORKFLOWS_DIR

    return WORKFLOWS_DIR


async def chat(message: str, history: list[dict[str, str]]) -> str:
    """Send one assistant turn to OpenRouter and return the reply text."""
    if not OPENROUTER_API_KEY:
        logger.warning("[Assistant] Chat requested but OPENROUTER_API_KEY is not set in .env.")
        raise RuntimeError("OPENROUTER_API_KEY is not set. Add it to .env (get a free key at openrouter.ai).")

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT + _build_state_snapshot()},
        *history[-12:],  # keep the last 12 turns so costs stay low
        {"role": "user", "content": message},
    ]
    payload = {
        "model": OPENROUTER_MODEL,
        "messages": messages,
    }
    logger.info("[Assistant] Sending chat to OpenRouter (model=%s, %d turns of history, user message: %.80s).", OPENROUTER_MODEL, len(history), message)

    async with httpx.AsyncClient(timeout=90.0) as client:
        resp = await client.post(
            OPENROUTER_URL,
            json=payload,
            headers={"Authorization": f"Bearer {OPENROUTER_API_KEY}"},
        )
        if resp.status_code != 200:
            logger.error("[Assistant] OpenRouter returned HTTP %d (expected 200). Body: %s", resp.status_code, resp.text[:800])
            raise RuntimeError(f"OpenRouter error {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
        try:
            reply = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError):
            logger.error("[Assistant] Unexpected OpenRouter response shape: %s", str(data)[:500])
            raise RuntimeError("OpenRouter returned an unexpected response.")
        logger.info("[Assistant] Reply received (%d characters).", len(reply))
        return reply

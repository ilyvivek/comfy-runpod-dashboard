"""CASES: assistant_endpoint_auto

Verifies the assistant's AUTOMATIC cheapest-endpoint selection for the user's
model list, driving the REAL UI the way a user does and reading the app's own
log line:

    Streaming chat to OpenRouter (model=<M>, endpoint=<slug>, mode=auto, ...)

For each model it picks the model in the ⚙ menu (the same dropdown a user
uses), sends a SHORT QUESTION (no generation request -> no pod, no GPU spend),
waits for the streaming log line, and asserts an endpoint WAS auto-selected
(endpoint is a real slug, mode=auto). This is the multi-model companion to
`ai_agent_generate`, which does the full image generation with ONE model.

Models come from CRD_TEST_ENDPOINT_MODELS (comma list) or the list §1 tiers.
The prompt is CRD_TEST_ENDPOINT_PROMPT (default: a question that cannot trigger
the image-agent pipeline).
"""
from __future__ import annotations

import asyncio
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from helpers.app_driver import AppDriver  # noqa: E402

DEFAULT_MODELS = [
    "deepseek/deepseek-v4.1-flash",        # Tier B — the requested model
    "deepseek/deepseek-v4-flash-0731",     # Tier A
    "z-ai/glm-5.3-flash",                  # Tier C
]
MODELS = [m.strip() for m in os.getenv("CRD_TEST_ENDPOINT_MODELS", "").split(",") if m.strip()] or DEFAULT_MODELS
PROMPT = os.getenv("CRD_TEST_ENDPOINT_PROMPT", "Reply with exactly the word OK and nothing else.")
HEADLESS = os.getenv("CRD_TEST_HEADLESS", "1") in ("1", "true", "yes")

STREAM_RE = re.compile(
    r"Streaming chat to OpenRouter \(model=([^,]+), endpoint=([^,]+), mode=([^,)]+)"
)


def _log(harness: dict, msg: str) -> None:
    print(f"[harness assistant_endpoint_auto {time.strftime('%H:%M:%S')}] {msg}", flush=True)
    harness.setdefault("_progress", []).append(f"{time.strftime('%H:%M:%S')} {msg}")


async def _setup(harness: dict) -> None:
    driver = AppDriver(
        cdp_port=harness["cdp_port"],
        app_url=harness["app_url"],
        headless=HEADLESS,
        log=lambda msg: print("[harness assistant_endpoint_auto] " + msg, flush=True),
    )
    await driver.connect(timeout_s=60.0)
    harness["driver"] = driver
    await driver.open_assistant(timeout_s=20.0)


async def _teardown(harness: dict) -> None:
    # No generation should have launched, but keep the $0 idle guarantee.
    try:
        await asyncio.wait_for(asyncio.to_thread(harness["terminate_pod"]), timeout=12.0)
    except Exception:
        pass
    if harness.get("driver"):
        try:
            await asyncio.wait_for(harness["driver"].close(), timeout=15.0)
        except Exception:
            pass


async def _check_panel(harness: dict) -> dict:
    try:
        await harness["driver"].open_assistant(timeout_s=20.0)
        return {"ok": True, "evidence": "AI Assistant panel opened."}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "evidence": f"Could not open the assistant panel: {e}"}


async def _check_models(harness: dict) -> dict:
    """Set each model in the UI and assert the app AUTO-picked an endpoint."""
    driver = harness["driver"]
    watcher = harness["log_watcher"]
    lines: list[str] = []
    failures = 0

    for model in MODELS:
        _log(harness, f"Model {model}: setting via the ⚙ dropdown…")
        before = len(watcher.events)
        try:
            await driver.set_model_via_ui(model, timeout_s=15.0)
        except Exception as e:  # noqa: BLE001
            lines.append(f"{model}: UI model set FAILED: {e}")
            failures += 1
            continue

        models_res = harness["http_get"]("/api/assistant/models")
        active = (models_res or {}).get("active")
        selection = (models_res or {}).get("active_selection") or {}
        if active != model:
            lines.append(f"{model}: server active is {active!r} after the UI set")
            failures += 1
            continue
        if str(selection.get("mode")) != "auto":
            lines.append(f"{model}: selection mode is {selection.get('mode')!r} (expected 'auto')")
            failures += 1
            continue

        _log(harness, f"Model {model}: sending the probe prompt…")
        try:
            await driver.send_prompt(PROMPT, timeout_s=20.0)
        except Exception as e:  # noqa: BLE001
            lines.append(f"{model}: prompt send FAILED: {e}")
            failures += 1
            continue

        # Wait for the streaming log line for THIS model.
        deadline = time.time() + 90.0
        found = None
        while time.time() < deadline:
            for e in watcher.events[before:]:
                m = STREAM_RE.search(e["message"])
                if m and m.group(1).strip() == model:
                    found = m
                    break
            if found:
                break
            await asyncio.sleep(0.5)

        if not found:
            lines.append(f"{model}: NO 'Streaming chat to OpenRouter' line with endpoint= (mode={selection.get('mode')})")
            failures += 1
            continue

        endpoint = found.group(2).strip()
        mode = found.group(3).strip()
        if mode != "auto" or not endpoint or endpoint == "(auto)":
            lines.append(f"{model}: endpoint={endpoint!r} mode={mode!r} — expected a real auto-picked endpoint")
            failures += 1
        else:
            lines.append(f"{model}: AUTO endpoint={endpoint} (mode=auto)")
            _log(harness, f"Model {model}: auto endpoint = {endpoint}")

        # Let the reply finish before switching models (bounded).
        done_deadline = time.time() + 60.0
        while time.time() < done_deadline:
            if any("Streamed reply received" in ev["message"] for ev in watcher.events[before:]):
                break
            await asyncio.sleep(0.5)
        await asyncio.sleep(1.0)

    return {"ok": failures == 0, "evidence": "\n".join(lines)}


name = "assistant_endpoint_auto"
setup = _setup
teardown = _teardown
checks = [
    {"name": "AI Assistant panel opens", "fn": (lambda harness: _check_panel(harness))},
    {"name": "Auto endpoint selected for every listed model", "fn": (lambda harness: _check_models(harness))},
]

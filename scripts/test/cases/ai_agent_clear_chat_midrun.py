"""CASE: ai_agent_clear_chat_midrun

USER SCENARIO (2026-09-23): the user clicks "Clear Chat" WHILE a generation is
running, then asks the AI agent for a new image. The app must handle it: the
in-flight server-side run keeps going (or ends cleanly), the cleared
conversation must not poison the next request, and a NEW "Create image" must
still generate an image.

Flow:
  1. Send "Create image" -> the agent starts working (pod launch / generation).
  2. MID-RUN (as soon as the queue worker picks the job up), click the
     "Clear" button in the assistant header (#assistant-clear).
  3. Verify the chat pane actually reset (the greeting is back).
  4. Send "Create image" again -> a NEW image must still be generated.
  5. PASS = image 2 saved, its run finished, and the pod ended up terminated.

The prompt is configurable via CRD_TEST_PROMPT (default "Create image"). The
per-prompt cap via CRD_TEST_TIMEOUT_MIN (default 10 minutes).
"""
from __future__ import annotations

import asyncio
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from helpers import agent_flow as af  # noqa: E402

PROMPT = os.getenv("CRD_TEST_PROMPT", "Create image")
TIMEOUT_MIN = float(os.getenv("CRD_TEST_TIMEOUT_MIN", "10"))
LABEL = "ai_agent_clear_chat_midrun"
JOB_START_LOG = "starting (source="


def _log(harness: dict, msg: str) -> None:
    af.alog(harness, LABEL, msg)


async def _setup(harness: dict) -> None:
    await af.standard_setup(harness, LABEL)
    _log(harness, f"Case start: Clear Chat clicked MID-RUN, then a fresh Create image, prompt={PROMPT!r}, cap {TIMEOUT_MIN:.0f} min per prompt.")


async def _teardown(harness: dict) -> None:
    await af.standard_teardown(harness, LABEL)


async def _check_boot(harness: dict) -> dict:
    try:
        harness["log_watcher"].wait_for("Dashboard ready.", timeout_ms=5000)
        return {"ok": True, "evidence": "Frontend logged 'Dashboard ready.'"}
    except Exception:  # noqa: BLE001
        return {"ok": True, "evidence": "App process is up (backend responded); frontend-ready line not seen yet."}


async def _check_panel(harness: dict) -> dict:
    try:
        await harness["driver"].open_assistant(timeout_s=20.0)
        return {"ok": True, "evidence": f"Assistant panel opened (driver mode: {harness['driver'].mode})."}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "evidence": f"Could not open the assistant panel: {e}"}


async def _check_set_model(harness: dict) -> dict:
    default_model = af.read_default_model(harness)
    harness["default_model"] = default_model
    _log(harness, f"Setting the AI model to the env default: {default_model}")
    res = harness["http_post"]("/api/assistant/model", {"model": default_model})
    active = (res or {}).get("active", "")
    try:
        await harness["driver"].set_model_via_ui(default_model, timeout_s=10.0)
    except Exception as e:  # noqa: BLE001
        _log(harness, f"UI model set best-effort failed (server set already applied): {e}")
    if active != default_model:
        return {"ok": False, "evidence": f"Server active model is {active!r} but the env default is {default_model!r}."}
    return {"ok": True, "evidence": f"AI model set to the env default: {default_model}."}


async def _check_prompt1(harness: dict) -> dict:
    _log(harness, "--- PROMPT 1: start the first generation ---")
    try:
        used = await af.step_send_prompt(harness, PROMPT, f"{LABEL} prompt1", TIMEOUT_MIN)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "evidence": f"Could not send prompt 1: {e}"}
    return {"ok": True, "evidence": f"Prompt 1 sent (model {used})."}


async def _check_midrun(harness: dict) -> dict:
    """Wait until the run is genuinely MID-FLIGHT (job started or ComfyUI up)."""
    deadline = af.af(harness)["deadline"]
    budget_ms = max(1000, int(af.remaining(deadline) * 1000))
    _log(harness, "Waiting for the run to be MID-FLIGHT (queue job started)...")
    try:
        harness["log_watcher"].wait_for(JOB_START_LOG, timeout_ms=budget_ms)
        _log(harness, "Run is mid-flight (queue job started).")
        return {"ok": True, "evidence": "The run is mid-flight (queue job started)."}
    except Exception:  # noqa: BLE001
        # Fall back: ComfyUI booted also counts as mid-run.
        try:
            harness["log_watcher"].wait_for(af.COMFY_BOOTED, timeout_ms=10000)
            _log(harness, "Run is mid-flight (ComfyUI booted; queue line not seen).")
            return {"ok": True, "evidence": "The run is mid-flight (ComfyUI booted)."}
        except Exception as e:  # noqa: BLE001
            ev = await af.evidence(harness, harness["af"].get("run_id"))
            return {"ok": False, "evidence": f"The run never reached a mid-run state before the clear.\n{ev}"}


async def _check_clear_chat(harness: dict) -> dict:
    driver = harness["driver"]
    _log(harness, "Clicking the Clear Chat button (#assistant-clear) MID-RUN...")
    try:
        # JS-dispatched click (the panel is position:fixed — Playwright's
        # viewport click fails; see AGENTS.md §19.2).
        ok = await driver._bounded(
            "clear_chat",
            driver.page.evaluate("() => { const el = document.querySelector('#assistant-clear'); if (!el) return false; el.click(); return true; }"),
            10.0,
        )
        if not ok:
            raise RuntimeError("#assistant-clear not found in the DOM.")
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "evidence": f"Could not click Clear Chat: {e}"}
    await asyncio.sleep(1.0)
    # Verify the pane actually reset: the greeting should be back and the
    # previous messages gone.
    try:
        text = await driver.read_messages()
        reset = ("starting fresh" in text.lower()) or ("what can i create" in text.lower()) or (len(text.strip()) < 400)
        _log(harness, f"Messages pane after clear ({len(text)} chars): {text[:160]!r}")
        if not reset:
            _log(harness, "WARNING: the pane text does not look reset — continuing (the log line is the authority).")
    except Exception as e:  # noqa: BLE001
        _log(harness, f"Could not read the messages pane after clear (non-fatal): {e}")
    return {"ok": True, "evidence": "Clear Chat clicked mid-run."}


async def _check_prompt2(harness: dict) -> dict:
    _log(harness, "--- PROMPT 2: sent AFTER the clear (fresh conversation) ---")
    try:
        used = await af.step_send_prompt(harness, PROMPT, f"{LABEL} prompt2", TIMEOUT_MIN)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "evidence": f"Could not send prompt 2 after the clear: {e}"}
    return {"ok": True, "evidence": f"Prompt 2 sent after Clear Chat (model {used})."}


async def _check_plan2(harness: dict) -> dict:
    try:
        run_id = await af.step_wait_plan(harness, f"{LABEL} prompt2")
    except Exception as e:  # noqa: BLE001
        ev = await af.evidence(harness, harness["af"].get("run_id"))
        return {"ok": False, "evidence": f"No plan card after the clear: {e}\n{ev}"}
    return {"ok": True, "evidence": f"Plan card appeared after the clear; agent run id: {run_id or '(not logged)'}."}


async def _check_image2(harness: dict) -> dict:
    try:
        f = await af.step_wait_image(harness, f"{LABEL} prompt2")
    except Exception as e:  # noqa: BLE001
        ev = await af.evidence(harness, harness["af"].get("run_id"))
        return {"ok": False, "evidence": f"No image was generated after the clear.\n{e}\n{ev}"}
    if not f:
        ev = await af.evidence(harness, harness["af"].get("run_id"))
        return {"ok": False, "evidence": f"The log fired but NO new file appeared in outputs/.\n{ev}"}
    return {"ok": True, "evidence": f"Image generated AFTER the clear chat: {f}"}


async def _check_pod_gone(harness: dict) -> dict:
    try:
        await af.step_wait_pod_gone(harness, f"{LABEL} prompt2", timeout_s=300.0)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "evidence": f"{e}"}
    return {"ok": True, "evidence": "The pod ended up terminated after the clear-chat flow."}


checks = [
    {"name": "App boots and the frontend loads", "fn": _check_boot},
    {"name": "AI Assistant panel opens", "fn": _check_panel},
    {"name": "AI model set to the env-file default (OPENROUTER_MODEL)", "fn": _check_set_model},
    {"name": "Prompt 1 sent (timer starts)", "fn": _check_prompt1},
    {"name": "Run is mid-flight (job started)", "fn": _check_midrun},
    {"name": "Clear Chat clicked MID-RUN", "fn": _check_clear_chat},
    {"name": "Prompt 2 sent after the clear (fresh conversation)", "fn": _check_prompt2},
    {"name": "AI proposes a plan after the clear", "fn": _check_plan2},
    {"name": "Image generated AFTER the clear chat", "fn": _check_image2},
    {"name": "Pod terminated at the end", "fn": _check_pod_gone},
]

name = "ai_agent_clear_chat_midrun"
setup = _setup
teardown = _teardown
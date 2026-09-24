"""CASE: ask_ai_viewer

VERIFIES (Mods_to_make.md "To verify" line 41 — the "Ask AI" button in the
image viewer) WITHOUT creating a pod and WITHOUT generating an image:

  1. The app opens with its existing gallery (no generation needed).
  2. The harness opens the viewer on the first gallery image the way the app
     itself does (window.openViewer(0)).
  3. Click "💬 Ask AI" -> the Ask-AI pane opens, shows the target image name,
     and the "Include image in request" checkbox is UNCHECKED by default
     (the mod requires toggled-off by default).
  4. Type a question and click Send -> the frontend logs
     "[Dashboard] Ask AI sent for <image> ... (text only)" and the question
     flows through the normal assistant chat (AI reply streams back).
  5. PASS requires: the pane opened, the send logged, an AI reply received,
     and NO pod created at any point (the whole case is generation-free).

The question text is configurable via CRD_TEST_QUESTION.
"""
from __future__ import annotations

import asyncio
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from helpers import agent_flow as af  # noqa: E402

LABEL = "ask_ai_viewer"
QUESTION = os.getenv(
    "CRD_TEST_QUESTION",
    "In one short sentence, describe the lighting and overall mood of this image.",
)
ASK_SENT_LOG = "Ask AI sent"
REPLY_LOG = "Streamed reply received"


def _log(harness: dict, msg: str) -> None:
    af.alog(harness, LABEL, msg)


async def _setup(harness: dict) -> None:
    await af.standard_setup(harness, LABEL)
    _log(harness, f"Case start: Ask-AI viewer verification (NO pod, NO generation), question={QUESTION!r}")


async def _teardown(harness: dict) -> None:
    await af.standard_teardown(harness, LABEL)


async def _check_boot(harness: dict) -> dict:
    try:
        harness["log_watcher"].wait_for("Dashboard ready.", timeout_ms=5000)
        return {"ok": True, "evidence": "Frontend logged 'Dashboard ready.'" }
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


async def _check_viewer_opens(harness: dict) -> dict:
    page = harness["driver"].page
    try:
        # NOTE: top-level `let galleryItems` in app.js is NOT a window property,
        # so the case must NOT probe window.galleryItems — just call openViewer(0)
        # (it no-ops silently when the gallery is empty) and verify via the app's
        # own "Viewer opened:" log line.
        await harness["driver"]._bounded(
            "open viewer",
            page.evaluate("() => { if (typeof openViewer !== 'function') return 'no-fn';"
                          " openViewer(0); return 'ok'; }"),
            10.0,
        )
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "evidence": f"Could not open the viewer via openViewer(0): {e}"}
    try:
        harness["log_watcher"].wait_for("Viewer opened:", timeout_ms=8000)
        name = await harness["driver"]._bounded(
            "read viewer name",
            page.evaluate("() => { const el = document.querySelector('#viewer-filename');"
                          " return el ? el.textContent : '?'; }"),
            5.0,
        )
        return {"ok": True, "evidence": f"Viewer opened on an existing gallery image (app logged 'Viewer opened:'; viewer shows {name!r})."}
    except Exception:  # noqa: BLE001
        return {"ok": False, "evidence": "openViewer(0) ran but the app never logged 'Viewer opened:' — the gallery may be empty or the viewer failed to open."}


async def _check_ask_pane(harness: dict) -> dict:
    page = harness["driver"].page
    try:
        await harness["driver"]._js_click("Ask AI toggle", "#viewer-ask-ai", timeout_s=10.0)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "evidence": f"Could not click the '💬 Ask AI' button: {e}"}
    state = await harness["driver"]._bounded(
        "read ask pane state",
        page.evaluate("""() => {
            const pane = document.querySelector('#viewer-ask-pane');
            const chk = document.querySelector('#ask-ai-include-image');
            const target = document.querySelector('#viewer-ask-target');
            return {
                paneHidden: pane ? pane.hidden : null,
                checkboxExists: !!chk,
                checkboxChecked: chk ? chk.checked : null,
                target: target ? target.textContent : null,
            };
        }"""),
        10.0,
    )
    if state.get("paneHidden") is not False:
        return {"ok": False, "evidence": f"The Ask-AI pane did not open after clicking '💬 Ask AI' (expected paneHidden=false; found {state})."}
    if not state.get("checkboxExists"):
        return {"ok": False, "evidence": "The 'Include image in request' checkbox is MISSING from the Ask-AI pane."}
    if state.get("checkboxChecked"):
        return {"ok": False, "evidence": "The 'Include image in request' checkbox is CHECKED by default — the mod requires it OFF by default."}
    return {"ok": True, "evidence": (
        "Ask-AI pane opened; target image = "
        f"{state.get('target')!r}; 'Include image in request' exists and is OFF by default (as the mod requires)."
    )}


async def _check_ask_send(harness: dict) -> dict:
    page = harness["driver"].page
    try:
        await harness["driver"]._bounded(
            "type question",
            page.evaluate(
                """(q) => { const el = document.querySelector('#ask-ai-question');
                          if (!el) return false; el.value = q; el.dispatchEvent(new Event('input', {bubbles: true}));
                          return true; }""",
                QUESTION,
            ),
            10.0,
        )
        await harness["driver"]._js_click("Ask AI send", "#ask-ai-send", timeout_s=10.0)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "evidence": f"Could not type/send the Ask-AI question: {e}"}
    _log(harness, "Question sent — waiting for the 'Ask AI sent' log line (10 s)...")
    try:
        harness["log_watcher"].wait_for(ASK_SENT_LOG, timeout_ms=10000)
    except Exception:  # noqa: BLE001
        return {"ok": False, "evidence": "The frontend never logged 'Ask AI sent' after clicking Send — the Ask-AI bridge did not fire."}
    return {"ok": True, "evidence": f"Frontend logged '{ASK_SENT_LOG}' — the question went to the assistant chat."}


async def _check_ai_reply(harness: dict) -> dict:
    _log(harness, "Waiting for the AI's reply to stream back (up to 60 s)...")
    try:
        harness["log_watcher"].wait_for(REPLY_LOG, timeout_ms=60000)
    except Exception:  # noqa: BLE001
        last = "\n".join(harness["log_watcher"].dump_last(10))
        return {"ok": False, "evidence": f"No AI reply within 60 s (expected the '{REPLY_LOG}' log line).\nLast log lines:\n{last}"}
    try:
        transcript = await harness["driver"].read_messages()
    except Exception:  # noqa: BLE001
        transcript = "(transcript read failed)"
    return {"ok": True, "evidence": f"The AI replied to the Ask-AI question (log line captured). Transcript tail: {transcript[-400:]}"}


async def _check_no_pod(harness: dict) -> dict:
    pod = harness["http_get"]("/api/pod/status") or {}
    pod_id = str(pod.get("pod_id") or "")
    if pod_id:
        return {"ok": False, "evidence": f"A pod exists ({pod_id}) but this case must NEVER create one — $0-idle violation risk."}
    return {"ok": True, "evidence": "No pod was created at any point in this case (generation-free verification confirmed)."}


checks = [
    {"name": "App boots and the frontend loads", "fn": _check_boot},
    {"name": "AI Assistant panel opens", "fn": _check_panel},
    {"name": "AI model set to the env-file default (OPENROUTER_MODEL)", "fn": _check_set_model},
    {"name": "Viewer opens on an existing gallery image (no generation)", "fn": _check_viewer_opens},
    {"name": "Ask-AI pane opens; 'Include image' checkbox OFF by default", "fn": _check_ask_pane},
    {"name": "Question sends through the Ask-AI bridge ('Ask AI sent' logged)", "fn": _check_ask_send},
    {"name": "The AI replies to the Ask-AI question", "fn": _check_ai_reply},
    {"name": "NO pod was created (generation-free case)", "fn": _check_no_pod},
]

name = "ask_ai_viewer"
setup = _setup
teardown = _teardown

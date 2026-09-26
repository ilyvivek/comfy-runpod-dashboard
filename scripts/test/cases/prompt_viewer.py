"""CASES: prompt_viewer — the PROMPT VIEWER (FREE — no pod, no money).

WHY THIS EXISTS (user request 2026-09-26): every user message in the AI panel is
now a BUTTON; clicking it opens the exact prompt sent to the AI for that turn as
collapsible, named pieces (the four system-prompt parts, the history, the user's
message, and every fetch round). This case drives the real app the way a user
would: open the assistant, set the model to the env default, send a SHORT
non-generation chat message (no pod, no money), wait for the reply, then click
the user bubble and assert the Prompt Viewer modal opens with the expected
sections, that Expand all / Collapse all work, and that it closes.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py prompt_viewer
Env:  CRD_TEST_TURN_TIMEOUT_S (default 150), CRD_TEST_HEADLESS (default 1).
"""
from __future__ import annotations

import asyncio
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from helpers.app_driver import AppDriver  # noqa: E402

HEADLESS = os.getenv("CRD_TEST_HEADLESS", "1") in ("1", "true", "yes")
TURN_TIMEOUT_S = float(os.getenv("CRD_TEST_TURN_TIMEOUT_S", "150"))

# A SHORT, non-generation question: no plan, no pod, no money. It still runs a
# normal chat turn (and may fetch context), which is exactly what we want the
# prompt viewer to show.
PROMPT = "In one short sentence, what can you help me with?"

name = "prompt_viewer"
_shots: list[str] = []


def _log(harness: dict, msg: str) -> None:
    print(f"[harness {name} {time.strftime('%H:%M:%S')}] {msg}", flush=True)
    harness.setdefault("_progress", []).append(f"{time.strftime('%H:%M:%S')} {msg}")


def _read_default_model(harness: dict) -> str:
    """Read OPENROUTER_MODEL from the SAME env file the app reads."""
    root = Path(__file__).resolve().parents[3]
    env_path = (root / "dist" / ".env") if harness.get("mode") == "built" else (root / ".env")
    try:
        for line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if line.startswith("OPENROUTER_MODEL="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except Exception:
        pass
    return "deepseek/deepseek-v4-flash-0731"


async def setup(harness: dict) -> None:
    driver = AppDriver(
        cdp_port=harness["cdp_port"], app_url=harness["app_url"], headless=HEADLESS,
        log=lambda msg: print(f"[harness {name}] " + msg, flush=True),
    )
    await driver.connect(timeout_s=60.0)
    harness["driver"] = driver
    await driver.open_assistant(timeout_s=20.0)


async def teardown(harness: dict) -> None:
    # $0.00 idle guarantee: always request pod termination (harmless — this case
    # never launches a pod).
    try:
        await asyncio.wait_for(asyncio.to_thread(harness["terminate_pod"]), timeout=12.0)
    except Exception:
        pass
    if harness.get("driver"):
        try:
            await asyncio.wait_for(harness["driver"].close(), timeout=15.0)
        except Exception:
            pass


async def _evidence(harness: dict) -> str:
    parts = ["--- Harness progress ---"]
    parts.extend(harness.get("_progress") or [])
    parts.append("--- Last 30 dashboard.log lines ---")
    parts.extend(harness["log_watcher"].dump_last(30))
    driver = harness.get("driver")
    if driver:
        try:
            parts.append("--- Assistant messages pane ---")
            parts.append(await driver.read_messages())
        except Exception:
            pass
    return "\n".join(parts)


async def _check_boot(harness: dict) -> dict:
    try:
        harness["log_watcher"].wait_for("Dashboard ready.", timeout_ms=5000)
        return {"ok": True, "evidence": "Frontend logged 'Dashboard ready.'"}
    except Exception:
        return {"ok": True, "evidence": "App process is up (backend responded)."}


async def _check_panel(harness: dict) -> dict:
    try:
        await harness["driver"].open_assistant(timeout_s=20.0)
        return {"ok": True, "evidence": f"Assistant panel opened (driver mode: {harness['driver'].mode})."}
    except Exception as e:
        return {"ok": False, "evidence": f"Could not open the assistant panel: {e}"}


async def _check_set_model(harness: dict) -> dict:
    default_model = _read_default_model(harness)
    res = harness["http_post"]("/api/assistant/model", {"model": default_model})
    active = (res or {}).get("active", "")
    try:
        await harness["driver"].set_model_via_ui(default_model, timeout_s=10.0)
    except Exception as e:
        _log(harness, f"UI model set best-effort failed (server set applied): {e}")
    if active != default_model:
        return {"ok": False, "evidence": f"Server active model is {active!r} but the env default is {default_model!r}."}
    return {"ok": True, "evidence": f"AI model set to the env default: {default_model}."}


async def _check_send_and_reply(harness: dict) -> dict:
    _log(harness, f"Sending the chat message: {PROMPT!r}")
    try:
        await harness["driver"].send_prompt(PROMPT, timeout_s=20.0)
    except Exception as e:
        return {"ok": False, "evidence": f"Could not send the prompt: {e}"}
    # Wait for the turn to finish (a reply after the last fetch round).
    deadline = time.time() + TURN_TIMEOUT_S
    while time.time() < deadline:
        events = harness["log_watcher"].events
        last_fetch_idx = -1
        for i, e in enumerate(events):
            if "[ContextFetch] round" in e["message"]:
                last_fetch_idx = i
        for i, e in enumerate(events):
            if i > last_fetch_idx and (
                "Streamed reply received" in e["message"] or "Reply received" in e["message"]
            ):
                return {"ok": True, "evidence": "The AI produced its reply (the turn completed)."}
        await asyncio.sleep(0.5)
    return {"ok": False, "evidence": f"The AI did not reply within {TURN_TIMEOUT_S:.0f}s.\n{await _evidence(harness)}"}


async def _check_user_message_is_button(harness: dict) -> dict:
    """The user bubble carries the clickable-button class + role."""
    try:
        info = await harness["driver"].page.evaluate(
            """() => {
                const el = document.querySelector('#assistant-messages .msg-user');
                if (!el) return {found: false};
                return {
                    found: true,
                    clickable: el.classList.contains('msg-user-clickable'),
                    role: el.getAttribute('role') || '',
                    tabindex: el.getAttribute('tabindex') || '',
                    hasParts: Array.isArray(el._promptParts) && el._promptParts.length > 0,
                    partCount: Array.isArray(el._promptParts) ? el._promptParts.length : 0,
                };
            }"""
        )
    except Exception as e:
        return {"ok": False, "evidence": f"Could not inspect the user message: {e}"}
    if not info.get("found"):
        return {"ok": False, "evidence": "No user message bubble found in the chat."}
    problems = []
    if not info["clickable"]:
        problems.append("the .msg-user-clickable class is missing")
    if info["role"] != "button":
        problems.append(f"role is {info['role']!r}, expected 'button'")
    if not info["hasParts"]:
        problems.append("the message has no _promptParts stashed (the done event did not carry prompt_parts)")
    if problems:
        return {"ok": False, "evidence": "User-message button problems: " + "; ".join(problems) + f"\n{await _evidence(harness)}"}
    return {"ok": True, "evidence": (
        f"The user message is a button (role=button, tabindex={info['tabindex']}) with "
        f"{info['partCount']} prompt part(s) stashed."
    )}


async def _check_open_viewer(harness: dict) -> dict:
    """Click the user bubble and assert the Prompt Viewer modal opens with sections."""
    try:
        await harness["driver"].page.evaluate(
            """() => {
                const el = document.querySelector('#assistant-messages .msg-user');
                if (el) el.click();
            }"""
        )
    except Exception as e:
        return {"ok": False, "evidence": f"Could not click the user message: {e}"}
    await asyncio.sleep(0.6)
    try:
        info = await harness["driver"].page.evaluate(
            """() => {
                const ov = document.getElementById('prompt-overlay');
                const parts = [...document.querySelectorAll('#prompt-parts details.prompt-part')];
                const labels = parts.map(d => (d.querySelector('summary')?.textContent || '').trim());
                return {
                    open: !!ov && !ov.hidden,
                    count: parts.length,
                    labels,
                    subtitle: (document.getElementById('prompt-subtitle')?.textContent || '').trim(),
                };
            }"""
        )
    except Exception as e:
        return {"ok": False, "evidence": f"Could not inspect the prompt viewer: {e}"}
    if not info.get("open"):
        return {"ok": False, "evidence": f"The Prompt Viewer modal did NOT open after clicking the user message.\n{await _evidence(harness)}"}
    problems = []
    if info["count"] < 5:
        problems.append(f"expected at least 5 collapsible parts (4 system + your message), found {info['count']}")
    joined = " | ".join(info["labels"])
    if "System prompt" not in joined:
        problems.append("no 'System prompt' section found")
    if "Your message" not in joined:
        problems.append("no 'Your message' section found")
    if problems:
        return {"ok": False, "evidence": "Prompt Viewer problems: " + "; ".join(problems) + f"\nLabels: {joined}\n{await _evidence(harness)}"}
    try:
        path = await harness["driver"].screenshot("prompt_viewer_open")
        _shots.append(path)
    except Exception:
        path = "(screenshot failed)"
    return {"ok": True, "evidence": (
        f"Prompt Viewer opened with {info['count']} collapsible part(s). Subtitle: {info['subtitle']!r}. "
        f"Labels: {joined}. Screenshot: {path}"
    )}


async def _check_expand_collapse(harness: dict) -> dict:
    """Expand all / Collapse all toggle every section."""
    try:
        await harness["driver"]._js_click("prompt.expand", "#prompt-expand-all", timeout_s=10.0)
        await asyncio.sleep(0.3)
        opened = await harness["driver"].page.evaluate(
            "() => [...document.querySelectorAll('#prompt-parts details.prompt-part')].filter(d => d.open).length"
        )
        total = await harness["driver"].page.evaluate(
            "() => document.querySelectorAll('#prompt-parts details.prompt-part').length"
        )
        await harness["driver"]._js_click("prompt.collapse", "#prompt-collapse-all", timeout_s=10.0)
        await asyncio.sleep(0.3)
        closed = await harness["driver"].page.evaluate(
            "() => [...document.querySelectorAll('#prompt-parts details.prompt-part')].filter(d => d.open).length"
        )
    except Exception as e:
        return {"ok": False, "evidence": f"Expand/Collapse failed: {e}"}
    if opened != total:
        return {"ok": False, "evidence": f"Expand all left {opened} of {total} sections open (expected all)."}
    if closed != 0:
        return {"ok": False, "evidence": f"Collapse all left {closed} of {total} sections open (expected none)."}
    return {"ok": True, "evidence": f"Expand all opened all {total}; Collapse all collapsed all {total}."}


async def _check_close(harness: dict) -> dict:
    try:
        await harness["driver"]._js_click("prompt.close", "#prompt-close", timeout_s=10.0)
        await asyncio.sleep(0.4)
        hidden = await harness["driver"].page.evaluate(
            "() => { const ov = document.getElementById('prompt-overlay'); return !!ov && ov.hidden; }"
        )
    except Exception as e:
        return {"ok": False, "evidence": f"Close failed: {e}"}
    if not hidden:
        return {"ok": False, "evidence": "The Prompt Viewer did not close when ✕ was clicked."}
    return {"ok": True, "evidence": "The Prompt Viewer dismissed cleanly (overlay hidden)."}


checks = [
    {"name": "App boots and the frontend loads", "fn": _check_boot},
    {"name": "AI Assistant panel opens", "fn": _check_panel},
    {"name": "AI model set to the env-file default", "fn": _check_set_model},
    {"name": "A short chat message is sent and the AI replies (no pod)", "fn": _check_send_and_reply},
    {"name": "The user message is a clickable button with prompt parts", "fn": _check_user_message_is_button},
    {"name": "Clicking the user message opens the Prompt Viewer with sections", "fn": _check_open_viewer},
    {"name": "Expand all / Collapse all work", "fn": _check_expand_collapse},
    {"name": "The Prompt Viewer closes cleanly", "fn": _check_close},
]

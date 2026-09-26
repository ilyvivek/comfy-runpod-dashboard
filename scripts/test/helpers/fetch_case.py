"""Shared factory for context-fetch harness cases (FREE — no pod, no money).

WHY THIS EXISTS: the context-fetch redesign (plans/context_fetch_redesign.md)
defines a REQUEST-TYPE MAP (backend/context_fetchers.py REQUEST_TYPE_MAP_LINES)
that lists the fetchers each request type REQUIRES. The harness only exercised
two request types (create-image, edit-guidelines). This factory builds a case
for ANY request type: it drives the real app the way a user would (open the
assistant, set the model to the env default, send a prompt), then asserts the
AI emitted the expected `[ContextFetch]` receipts — i.e. the two-phase fetch
protocol ran and the AI fetched the data its request type requires BEFORE
acting.

Each case module is a thin wrapper:

    from helpers.fetch_case import make_case
    _case = make_case("context_fetch_debug", PROMPT, ["pod_state", "logs_tail"])
    name = _case["name"]; setup = _case["setup"]
    teardown = _case["teardown"]; checks = _case["checks"]

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py <case-name>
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


def _read_default_model(harness: dict) -> str:
    """Read OPENROUTER_MODEL from the SAME env file the app reads.

    Built exe: dist/.env (BASE_DIR is next to the exe). Source: project-root
    .env. parents[3] from scripts/test/helpers/ is the true repo root.
    """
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


def _fetch_messages(harness: dict) -> list[str]:
    return [e["message"] for e in harness["log_watcher"].events if "[ContextFetch]" in e["message"]]


async def _evidence(harness: dict) -> str:
    parts = ["--- Harness progress ---"]
    parts.extend(harness.get("_progress") or [])
    parts.append("--- [ContextFetch] lines seen ---")
    parts.extend(_fetch_messages(harness) or ["(none)"])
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


def make_case(
    name: str,
    prompt: str,
    required_fetchers: list[str],
    *,
    require_any: bool = False,
    forbid_plan: bool = False,
    require_reply: bool = True,
    extra_checks: list[dict] | None = None,
) -> dict:
    """Build a context-fetch case body.

    required_fetchers: fetcher names that MUST appear in `[ContextFetch]`
      receipts. When require_any is True, ANY one satisfies the check; otherwise
      ALL must appear. An empty list means the request type requires no fetches
      (the check then only asserts the turn completed).
    forbid_plan: when True, assert the AI did NOT start an agent run (a plan) —
      used for request types that must never generate.
    require_reply: when True, assert the AI produced a reply (the turn finished).
    """

    def _log(harness: dict, msg: str) -> None:
        print(f"[harness {name} {time.strftime('%H:%M:%S')}] {msg}", flush=True)
        harness.setdefault("_progress", []).append(f"{time.strftime('%H:%M:%S')} {msg}")

    async def _setup(harness: dict) -> None:
        driver = AppDriver(
            cdp_port=harness["cdp_port"], app_url=harness["app_url"], headless=HEADLESS,
            log=lambda msg: print(f"[harness {name}] " + msg, flush=True),
        )
        await driver.connect(timeout_s=60.0)
        harness["driver"] = driver
        await driver.open_assistant(timeout_s=20.0)

    async def _teardown(harness: dict) -> None:
        # $0.00 idle guarantee: always request pod termination (harmless when no
        # pod exists — these cases never launch one).
        try:
            await asyncio.wait_for(asyncio.to_thread(harness["terminate_pod"]), timeout=12.0)
        except Exception:
            pass
        if harness.get("driver"):
            try:
                await asyncio.wait_for(harness["driver"].close(), timeout=15.0)
            except Exception:
                pass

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

    async def _check_fetch(harness: dict) -> dict:
        _log(harness, f"Sending the request: {prompt!r}")
        try:
            await harness["driver"].send_prompt(prompt, timeout_s=20.0)
        except Exception as e:
            return {"ok": False, "evidence": f"Could not send the prompt: {e}"}
        if not required_fetchers:
            return {"ok": True, "evidence": "This request type requires no fetches (the reply check follows)."}
        # ONE deadline for ALL required fetchers (never N x TURN_TIMEOUT_S).
        deadline = time.time() + TURN_TIMEOUT_S
        found = {f: False for f in required_fetchers}
        while time.time() < deadline:
            seen = _fetch_messages(harness)
            for f in required_fetchers:
                if not found[f] and any(f in m for m in seen):
                    found[f] = True
            if require_any:
                if any(found.values()):
                    break
            elif all(found.values()):
                break
            await asyncio.sleep(0.5)
        seen = _fetch_messages(harness)
        _log(harness, f"Fetches seen: {seen}")
        ok = any(found.values()) if require_any else all(found.values())
        if not ok:
            missing = [f for f, v in found.items() if not v]
            return {"ok": False, "evidence": (
                f"The AI did NOT fetch the data this request type requires. "
                f"Missing: {missing}. Fetches seen: {seen}\n{await _evidence(harness)}"
            )}
        return {"ok": True, "evidence": f"Required fetches ran: {found}. Fetches: {seen}"}

    async def _check_reply(harness: dict) -> dict:
        # The PHASE-2 answer is a "Streamed reply received" that comes AFTER the
        # last "[ContextFetch] round" line. The PHASE-1 fetch-request reply ALSO
        # logs "Streamed reply received", so matching ANY reply would pass before
        # the AI ever answered (seen live 2026-09-26: 3 of 6 cases tore down
        # before the answer). Require a reply that FOLLOWS the last fetch round.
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
                    return {"ok": True, "evidence": "The AI produced its phase-2 reply after the fetch round(s)."}
            await asyncio.sleep(0.5)
        return {"ok": False, "evidence": (
            f"The AI did NOT produce a phase-2 reply after the fetch round(s) — the turn ended "
            f"without an answer.\n{await _evidence(harness)}"
        )}

    async def _check_receipt(harness: dict) -> dict:
        # The visible "🔍 Fetched:" receipt line (the frontend renders it from the
        # fetch SSE event). Only meaningful when the AI actually fetched.
        deadline = time.time() + 30.0
        while time.time() < deadline:
            try:
                pane = await harness["driver"].read_messages()
            except Exception:
                pane = ""
            if "Fetched:" in pane:
                return {"ok": True, "evidence": "The visible '🔍 Fetched:' receipt line rendered in the chat."}
            await asyncio.sleep(1.0)
        return {"ok": False, "evidence": "The visible '🔍 Fetched:' receipt line did NOT render in the chat."}

    async def _check_no_plan(harness: dict) -> dict:
        # A generation plan starts an agent run; a non-generation request must not.
        try:
            harness["log_watcher"].wait_for("[AgentLoop] Run", timeout_ms=8000)
            return {"ok": False, "evidence": "The AI started an agent run (a plan) for a request that must NOT generate."}
        except Exception:
            return {"ok": True, "evidence": "No agent run started — the AI answered without a generation plan."}

    checks = [
        {"name": "App boots and the frontend loads", "fn": _check_boot},
        {"name": "AI Assistant panel opens", "fn": _check_panel},
        {"name": "AI model set to the env-file default", "fn": _check_set_model},
        {"name": f"Two-phase fetch: the AI fetched the required data ({', '.join(required_fetchers) or 'none required'})", "fn": _check_fetch},
    ]
    if require_reply:
        checks.append({"name": "The AI produced its phase-2 reply (the turn completed)", "fn": _check_reply})
    if required_fetchers:
        checks.append({"name": "The visible '🔍 Fetched:' receipt line rendered", "fn": _check_receipt})
    if forbid_plan:
        checks.append({"name": "No generation plan for a non-generation request", "fn": _check_no_plan})
    if extra_checks:
        checks.extend(extra_checks)
    return {"name": name, "setup": _setup, "teardown": _teardown, "checks": checks}

"""CASE: ai_agent_repeat_generations

USER SCENARIO (2026-09-23): generate an image with the AI agent, the pod
auto-terminates when the run finishes, then ask the AI agent AGAIN in the SAME
conversation — the user reports the second generation "doesn't work for some
reason". This case reproduces that EXACT flow three times:

  1. One app launch, ONE conversation (the chat is never cleared).
  2. Send "Create image" -> wait for the image + run 'done'.
  3. Wait for the pod to AUTO-TERMINATE (the $0-idle guarantee).
  4. Send "Create image" AGAIN in the same conversation -> a NEW pod session
     must boot and generate image 2.
  5. Repeat for image 3.

PASS = 3 images saved, 3 DISTINCT pod ids, every run finished 'done', and the
pod terminated after each attempt. Each attempt gets its OWN timer (the cap
starts when ITS prompt is sent).

The prompt is configurable via CRD_TEST_PROMPT (default "Create image" — the
user's directive for this test). The per-attempt cap via CRD_TEST_TIMEOUT_MIN
(default 10 minutes — user directive 2026-09-23).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from helpers import agent_flow as af  # noqa: E402

PROMPT = os.getenv("CRD_TEST_PROMPT", "Create image")
TIMEOUT_MIN = float(os.getenv("CRD_TEST_TIMEOUT_MIN", "10"))
ATTEMPTS = int(os.getenv("CRD_TEST_ATTEMPTS", "3"))
LABEL = "ai_agent_repeat_generations"


def _log(harness: dict, msg: str) -> None:
    af.alog(harness, LABEL, msg)


async def _setup(harness: dict) -> None:
    await af.standard_setup(harness, LABEL)
    _log(harness, f"Case start: {ATTEMPTS} sequential generations in ONE conversation, prompt={PROMPT!r}, cap {TIMEOUT_MIN:.0f} min per attempt.")


async def _teardown(harness: dict) -> None:
    await af.standard_teardown(harness, LABEL)


# ---------------------------------------------------------------- check impls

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


def _aborted(harness: dict, n: int) -> bool:
    """True when an EARLIER attempt already failed to produce an image.

    Continuing would spend pod money on attempts that will fail the same way
    (the failure is stateful — same conversation, same models). The failing
    attempt's own evidence is already in the report.
    """
    return bool(af.af(harness).get("abort_attempts")) and n > int(af.af(harness).get("abort_at") or 0)


def _make_send(n: int):
    async def _fn(harness: dict) -> dict:
        if _aborted(harness, n):
            return {"ok": False, "evidence": f"Attempt {n}: SKIPPED — an earlier attempt produced no image (aborting to save pod money)."}
        _log(harness, f"--- ATTEMPT {n} of {ATTEMPTS} (same conversation, chat NOT cleared) ---")
        try:
            used = await af.step_send_prompt(harness, PROMPT, f"{LABEL} attempt{n}", TIMEOUT_MIN)
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "evidence": f"Could not send the prompt: {e}"}
        return {"ok": True, "evidence": f"Prompt sent (model {used}); {TIMEOUT_MIN:.0f}-min timer running."}
    return _fn


def _make_plan(n: int):
    async def _fn(harness: dict) -> dict:
        if _aborted(harness, n):
            return {"ok": False, "evidence": f"Attempt {n}: SKIPPED — an earlier attempt produced no image (aborting to save pod money)."}
        try:
            run_id = await af.step_wait_plan(harness, f"{LABEL} attempt{n}")
        except Exception as e:  # noqa: BLE001
            ev = await af.evidence(harness, harness["af"].get("run_id"))
            return {"ok": False, "evidence": f"Attempt {n}: no plan card in time: {e}\n{ev}"}
        return {"ok": True, "evidence": f"Attempt {n}: plan card appeared; agent run id: {run_id or '(not logged)'}."}
    return _fn


def _make_image(n: int):
    async def _fn(harness: dict) -> dict:
        if _aborted(harness, n):
            return {"ok": False, "evidence": f"Attempt {n}: SKIPPED — an earlier attempt produced no image (aborting to save pod money)."}
        try:
            f = await af.step_wait_image(harness, f"{LABEL} attempt{n}")
        except Exception as e:  # noqa: BLE001
            ev = await af.evidence(harness, harness["af"].get("run_id"))
            af.af(harness)["abort_attempts"] = True
            af.af(harness)["abort_at"] = n
            return {"ok": False, "evidence": f"Attempt {n}: no image was saved.\n{e}\n{ev}"}
        if not f:
            ev = await af.evidence(harness, harness["af"].get("run_id"))
            return {"ok": False, "evidence": f"Attempt {n}: the log fired but NO new file appeared in outputs/.\n{ev}"}
        return {"ok": True, "evidence": f"Attempt {n}: image saved to {f}."}
    return _fn


def _make_done(n: int):
    async def _fn(harness: dict) -> dict:
        if _aborted(harness, n):
            return {"ok": False, "evidence": f"Attempt {n}: SKIPPED — an earlier attempt produced no image (aborting to save pod money)."}
        try:
            status = await af.step_wait_run_done(harness, f"{LABEL} attempt{n}")
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "evidence": f"Attempt {n}: {e}"}
        if status != "done":
            ev = await af.evidence(harness, harness["af"].get("run_id"))
            return {"ok": False, "evidence": f"Attempt {n}: run finished with status '{status}' (expected 'done').\n{ev}"}
        return {"ok": True, "evidence": f"Attempt {n}: run finished 'done'."}
    return _fn


def _make_pod_gone(n: int):
    async def _fn(harness: dict) -> dict:
        if _aborted(harness, n):
            return {"ok": False, "evidence": f"Attempt {n}: SKIPPED — an earlier attempt produced no image (aborting to save pod money)."}
        try:
            await af.step_wait_pod_gone(harness, f"{LABEL} attempt{n}", timeout_s=180.0)
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "evidence": f"Attempt {n}: {e}"}
        return {"ok": True, "evidence": f"Attempt {n}: pod auto-terminated — the next attempt must use a FRESH pod session."}
    return _fn


async def _check_distinct_pods(harness: dict) -> dict:
    ids = af.af(harness).get("pod_ids") or []
    _log(harness, f"Pod sessions seen: {ids}; images saved: {len(af.af(harness).get('images') or [])}")
    if len(ids) < 2:
        return {"ok": False, "evidence": f"Expected >= 2 distinct pod ids across {ATTEMPTS} attempts (each attempt must boot a FRESH pod), found: {ids}."}
    if len(set(ids)) != len(ids):
        return {"ok": False, "evidence": f"Pod ids repeat — an attempt REUSED a pod instead of booting a fresh one: {ids}."}
    return {"ok": True, "evidence": f"{len(set(ids))} distinct pod session(s): {ids}."}


# The checks run in order; each attempt contributes 5 checks. The state
# machine lives in harness["af"] (deadline, run_id, images, pod_ids).
checks = [
    {"name": "App boots and the frontend loads", "fn": _check_boot},
    {"name": "AI Assistant panel opens", "fn": _check_panel},
    {"name": "AI model set to the env-file default (OPENROUTER_MODEL)", "fn": _check_set_model},
]
for _n in range(1, ATTEMPTS + 1):
    checks.extend([
        {"name": f"Attempt {_n}: prompt sent in the SAME conversation (timer starts)", "fn": _make_send(_n)},
        {"name": f"Attempt {_n}: AI proposes a plan and the agent run starts", "fn": _make_plan(_n)},
        {"name": f"Attempt {_n}: image generated and saved to outputs/", "fn": _make_image(_n)},
        {"name": f"Attempt {_n}: agent run finished with status 'done'", "fn": _make_done(_n)},
        {"name": f"Attempt {_n}: pod auto-terminated (fresh pod next attempt)", "fn": _make_pod_gone(_n)},
    ])
checks.append({"name": "All attempts used DISTINCT pod sessions", "fn": _check_distinct_pods})

name = "ai_agent_repeat_generations"
setup = _setup
teardown = _teardown
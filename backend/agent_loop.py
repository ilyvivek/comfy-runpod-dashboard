"""Server-side AgentLoop engine (user-approved redesign 2026-08-29).

This is the core upgrade from "chat" to "true autonomous agent": the plan the
model proposes is executed SERVER-SIDE in a loop that observes each step's
result and, on failure, re-calls the model to diagnose and self-correct —
instead of the old frontend `for` loop that stopped dead on the first error.

Lifecycle of one run:

1. `start_agent_run(goal, plan, messages)` spawns an asyncio task.
2. The loop broadcasts `agent_run_started`.
3. The plan runs AUTONOMOUSLY (user mandate 2026-09-21: NO approval cards —
   the agent controls everything from launching the pod to generating the
   image). The plan is still broadcast so the UI can render it read-only for
   visibility; the user can cancel the run at any time via the cancel endpoint.
4. Each step is executed server-side via the SAME code paths the endpoints use
   (runpod_manager, generate logic, recipe/memory writers, listeners). Steps
   that only fill frontend form fields are broadcast as `agent_form_update`
   and applied by the frontend's existing `applyAction` bridge, which POSTs
   back a result.
5. On failure the loop appends `[STEP FAILED] <error> +live snapshot` to the
   model conversation and asks it for the fix (or "give up"). Capped at
   `MAX_CONSECUTIVE_FAILURES`.
6. `agent_run_done` event carries the summary.

POD-LIFECYCLE GUARANTEE (user mandate 2026-09-21): if the agent launches a
pod, the run's `finally` block ALWAYS terminates it when the plan completes —
on every exit path (done, failed, cancelled, crash). An AI-started pod can
never be left billing unattended. Secrets never logged. Cancelling a run never
leaves a pod billing on its own — app-shutdown cancels ALL runs, the existing
shutdown failsafe terminates the pod, and the finally block auto-terminates
any pod the agent launched.

All log lines are prefixed [AgentLoop] and written in plain English.
"""
from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

import httpx

from backend import job_estimates
from backend import session_ctx
from backend import turn_guard
from backend.face_identity import normalize_identities

logger = logging.getLogger("AgentLoop")


def _sanitize(obj: Any) -> Any:
    """Recursively convert any non-JSON-serializable value (e.g. a function
    object that slipped into a model-returned action) to its string form, so it
    can never crash a later json.dumps or websocket broadcast. Returns a
    JSON-safe copy. Never raises."""
    if isinstance(obj, dict):
        return {k: _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize(v) for v in obj]
    if isinstance(obj, (str, int, float, bool)) or obj is None:
        return obj
    try:
        return str(obj)
    except Exception:
        return "<unserializable>"


def _safe_json(obj: Any) -> str:
    """JSON-serialize an object, converting any non-serializable value (e.g. a
    function object that slipped into a plan step) to its string form. The
    self-correct path json.dumps the plan, and a stray function once crashed the
    run with 'Object of type function is not JSON serializable' (seen live
    2026-08-29). Never raises."""
    def _default(o: Any) -> Any:
        try:
            return str(o)
        except Exception:
            return "<unserializable>"
    try:
        return json.dumps(obj, ensure_ascii=False, default=_default)
    except Exception:
        return str(obj)

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_TIMEOUT = 180.0
MAX_CONSECUTIVE_FAILURES = 4
# KNOWN-DEAD URL MEMORY (user request 2026-09-22): URLs the app VERIFIED dead
# (HTTP 404/410) at add_model time. The snapshot annotates these so the AI
# stops re-picking them. The MODEL is never hidden (user mandate) — only the
# dead LINK is flagged, and a background repair keeps searching for a
# replacement. Module-level so it survives across runs in this process.
_KNOWN_DEAD_URLS: set[str] = set()

# A step is "backend-executable" when the server can perform it without the
# frontend DOM. Form-fill-only actions are bridged to the frontend instead.
BACKEND_EXECUTABLE = {
    "launch_pod",
    "terminate_pod",
    "generate",
    "enqueue_generation",
    "add_model",
    "clear_models",
    "add_custom_node",
    "use_recipe",
    "set_default_models",
    "use_default_models",
    "set_video_default_models",
    "use_video_default_models",
    "save_workflow",
    "build_workflow",
    "edit_workflow",
    "edit_knowledge",
    "edit_guidelines",
    "edit_recipe_notes",
    "edit_model_notes",
    "record_feedback",
    "update_preferences",
    "add_listener",
    "remove_listener",
    "request_raw_access",
    "request_visual_log",
    "update_visual_taste",
    "rebuild_image",
    "set_disk",
    "delete_recipe",
    "import_recipe",
    "delete_resolved_url",
    # LoRA CREATION (user decision 2026-11-26): the agent drives the whole
    # LoRA-creation workflow. train_lora starts a paid training run with NO
    # separate approval card — the LoRA-creation conversation IS the consent.
    # generate_training_set queues a whole coverage set from one shared skeleton.
    "train_lora",
    "generate_training_set",
    "generate_nano_banana",
    "update_nano_banana_settings",
}

# Actions that are pure frontend form fills — the backend broadcasts them and
# the frontend applies via its existing applyAction bridge.
FORM_FILL_ONLY = {
    "set_prompt",
    "set_negative_prompt",
    "set_seed",
    "set_steps",
    "set_cfg",
    "set_sampler",
    "set_scheduler",
    "set_resolution",
    "set_lora_trigger",
    "set_lora_strength",
    "set_workflow",
    "collect_feedback",
}
# NOTE (user mandate 2026-08-31): set_gpu / set_gpu_label are DELIBERATELY
# absent. The AI has NO GPU control — only the user (via the dashboard GPU
# dropdown) and the app (auto-pick when the user has not chosen) decide which
# GPU a pod launches on. If the model ever emits a set_gpu step, it falls
# through to the "Unknown action type" error and the self-correct loop tells
# it to drop it.


@dataclass
class AgentSession:
    """Working memory for one agent run."""

    run_id: str
    goal: str
    plan: list[dict[str, Any]] = field(default_factory=list)
    messages: list[dict[str, str]] = field(default_factory=list)
    results: list[dict[str, Any]] = field(default_factory=list)  # per-step results
    step_index: int = 0
    status: str = "proposing"  # proposing|awaiting_approval|running|done|failed|cancelled
    consecutive_failures: int = 0
    created_ts: float = field(default_factory=time.time)
    # PARALLEL SESSIONS: the chat session this run works for (sessions.json id).
    session_id: str = ""
    # USER GPU CONTROL (user mandate 2026-08-31): the AI has NO GPU control.
    # These carry the GPU the USER selected in the dashboard dropdown (or "" if
    # they left it on auto). launch_pod uses ONLY these — never an AI-provided
    # gpu_id. The app auto-picks when the user has not chosen.
    user_gpu_id: str = ""
    user_gpu_label: str = ""
    user_gpu_cost: float = 0.0
    # POD-LIFECYCLE GUARANTEE (user mandate 2026-09-21): True once this run
    # successfully launched a pod. The _run_agent finally block terminates the
    # pod when the plan completes (done/failed/cancelled/crash) so an
    # AI-started pod can never be left billing unattended.
    launched_pod: bool = False
    # The asyncio.Event an approval card waits on; cleared while waiting,
    # set when the user answers via POST /api/agent/{run}/approval.
    approval_event: asyncio.Event | None = None
    approval_pending: dict[str, Any] | None = None  # {approval_id, action, reason}
    # Long-form 10: the plan's optional top-level "script" / "shot_list" (raw), for the approval gate.
    plan_extras: dict[str, Any] = field(default_factory=dict)
    last_error: str = ""
    cancelled_event: asyncio.Event = field(default_factory=asyncio.Event)
    done_event: asyncio.Event = field(default_factory=asyncio.Event)
    # Future for the frontend form-fill bridge (set while a form ack is awaited).
    _form_future: asyncio.Future | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "session_id": self.session_id,
            "goal": self.goal,
            "plan": self.plan,
            "step_index": self.step_index,
            "status": self.status,
            "results": self.results,
            "last_error": self.last_error,
            "created_ts": self.created_ts,
        }


# ------------------------------------------------------------------ Registry

_SESSIONS: dict[str, AgentSession] = {}
_LOCK = asyncio.Lock()
# run_id -> chat session id, kept after a run ends so late events still name their session.
_RUN_SESSION: dict[str, str] = {}


def run_session_id(run_id: str) -> str:
    return _RUN_SESSION.get(run_id, "")


def list_sessions() -> list[dict[str, Any]]:
    return [s.to_dict() for s in _SESSIONS.values()]


def get_session(run_id: str) -> AgentSession | None:
    return _SESSIONS.get(run_id)


async def register_session(session: AgentSession) -> None:
    async with _LOCK:
        _SESSIONS[session.run_id] = session
        if session.session_id:
            _RUN_SESSION[session.run_id] = session.session_id


async def drop_session(run_id: str) -> None:
    async with _LOCK:
        _SESSIONS.pop(run_id, None)


async def cancel_session(run_id: str) -> dict[str, Any]:
    session = _SESSIONS.get(run_id)
    if not session:
        return {"ok": False, "error": f"No agent run '{run_id}'."}
    with session_ctx.use(session.session_id):
        session.cancelled_event.set()
        session.status = "cancelled"
    logger.info("[AgentLoop] Run %s cancelled by the user.", run_id)
    return {"ok": True}


# ------------------------------------------------------------------ Broadcast

async def _broadcast(event: dict[str, Any]) -> None:
    """Send an agent_* event to every connected dashboard (imported lazily to
    avoid a circular import with main.py)."""
    # PARALLEL SESSIONS: every agent event names the chat session it belongs to.
    data = event.get("data")
    if str(event.get("type") or "").startswith("agent_") and isinstance(data, dict) and not data.get("session_id"):
        event = {**event, "data": {**data, "session_id": run_session_id(str(data.get("run_id") or "")) or session_ctx.current()}}
    try:
        from backend.main import broadcast
        await broadcast(event)
    except Exception as exc:
        logger.warning("[AgentLoop] Could not broadcast %s: %s", event.get("type"), exc)


# ------------------------------------------------------------------ Approval

async def _wait_for_approval(session: AgentSession, approval: dict[str, Any]) -> bool:
    """Pause the loop until the user approves/denies the given approval card.

    Returns True if approved, False if denied. A cancellation also resolves as
    denied. Never raises.
    """
    session.status = "awaiting_approval"
    session.approval_pending = approval
    session.approval_event = asyncio.Event()
    await _broadcast({
        "type": "agent_approval_needed",
        "data": {
            "run_id": session.run_id,
            "approval_id": approval["approval_id"],
            "action": approval.get("action"),
            "reason": approval.get("reason", ""),
            "kind": approval.get("kind", "action"),  # "plan" | "action" | "longform"
            "plan": session.plan if approval.get("kind") == "plan" else None,
            "longform": approval.get("longform"),  # Long-form 10: script, shot list, estimate
            # Long-form card -> film link (2026-12-22): the scene_group the film's shots use (= the film record's "group"
            # and its folder name in film_store) and the run id (plan id). None/"" for non-longform approvals.
            "film_group": approval.get("film_group"),
            "plan_id": session.run_id,
            "auto_approve_s": approval.get("auto_approve_s"),
        },
    })
    for event in job_estimates.run_events([session.run_id]):
        await _broadcast(event)
    # Wait for the user's answer OR a cancellation (OR the optional auto-approve timer).
    waiters = {
        asyncio.create_task(session.approval_event.wait()),
        asyncio.create_task(session.cancelled_event.wait()),
    }
    timer_task = None
    _auto_s = approval.get("auto_approve_s")
    if isinstance(_auto_s, (int, float)) and _auto_s > 0:
        timer_task = asyncio.create_task(asyncio.sleep(float(_auto_s)))
        waiters.add(timer_task)
    done, _pending = await asyncio.wait(waiters, return_when=asyncio.FIRST_COMPLETED)
    for _t in _pending:
        _t.cancel()
    # Capture the decision BEFORE clearing the pending record.
    approved_flag = bool(session.approval_pending and session.approval_pending.get("approved"))
    if (timer_task is not None and timer_task in done
            and not (session.approval_event and session.approval_event.is_set())
            and not session.cancelled_event.is_set()):
        approved_flag = True
        logger.info("[Agent] Approval %s auto-approved after %d s (no answer from the user).",
                    approval.get("approval_id"), int(_auto_s))
        await _broadcast({"type": "agent_approval_resolved", "data": {
            "run_id": session.run_id, "approval_id": approval["approval_id"], "approved": True, "auto": True}})
    session.approval_event = None
    session.approval_pending = None
    if session.cancelled_event.is_set():
        return False
    return approved_flag


async def approve(run_id: str, approval_id: str, approved: bool) -> dict[str, Any]:
    """Resolve a pending approval card. Called by POST /api/agent/{run}/approval."""
    session = _SESSIONS.get(run_id)
    if not session:
        return {"ok": False, "error": f"No agent run '{run_id}'."}
    with session_ctx.use(session.session_id):
        if not session.approval_event or not session.approval_pending:
            return {"ok": False, "error": "No approval is currently pending for this run."}
        if session.approval_pending.get("approval_id") != approval_id:
            return {"ok": False, "error": "Approval id mismatch — the card may be stale."}
        session.approval_pending["approved"] = bool(approved)
        if not approved:
            turn_guard.run_status(run_id, "denied")
        session.approval_event.set()
        logger.info("[AgentLoop] Run %s approval %s %s.", run_id, approval_id, "APPROVED" if approved else "DENIED")
        return {"ok": True}


    # ------------------------------------------------------------------ Model call


async def _call_model(session: AgentSession, user_text: str) -> dict[str, Any]:
    """One non-streaming OpenRouter call for the loop's self-correction.

    Returns {"reply", "actions", "plan", "error"}. Never raises — on failure
    returns an error dict so the loop can decide.
    """
    from backend.assistant import (
        begin_turn_selection,
        get_active_model,
        _attached_app_state,
        _extract_actions,
        _extract_context_fetches,
        _extract_web_tools,
        _strip_unrun_web_tools,
        _fetch_results_message,
        _fetch_round_had_no_progress,
        _reasoning_effort_payload,
        _run_context_fetches,
        _run_web_tools,
        build_system_prompt,
        record_thinking,
    )
    # FRESH KEY READ (fix 2026-09-24, Mods_to_make.md line 9): the key comes
    # from dist\.env re-read per request, so an edited key lands without a
    # restart and a stale Windows-env value can never shadow the file.
    from backend.config import openrouter_api_key as _openrouter_api_key
    _api_key = _openrouter_api_key()

    from backend.ai_engines import router as _ai_router  # AI ENGINES (2026-12-17)
    if not _api_key and _ai_router.needs_openrouter_key():
        return {"error": "OPENROUTER_API_KEY is not set."}

    # session 67: module-load self-check so a missing patch is visible at app start.
    # This catches the class of bug we hit on 2026-09-01 (stale .pyc bundled by PyInstaller
    # did not include the new line 308 _sanitize call). A single log line at module load
    # is enough to confirm the rebuild is fresh; if it ever says MISSING, the next
    # `Object of type function is not JSON serializable` is a cache bug, not a code bug.
    try:
        _src = (_sanitize.__code__.co_consts and None) or None  # cheap no-op to keep _sanitize referenced
        _patch_line = "payload = _sanitize"
        import inspect as _inspect
        _caller_src = _inspect.getsource(_call_model) if False else ""  # disabled (slow on large modules)
        # Faster: just check via the co_consts of the _call_model code object itself.
        _all_consts = []
        def _walk(co):
            if co is None:
                return
            if hasattr(co, "co_consts"):
                for c in co.co_consts:
                    if isinstance(c, str):
                        _all_consts.append(c)
                    elif hasattr(c, "co_consts"):
                        _walk(c)
        _walk(_call_model.__code__)
        if any(_patch_line in s for s in _all_consts):
            logger.info("[AgentLoop] session-66 patch ACTIVE (httpx payload is sanitized before send).")
        else:
            logger.warning("[AgentLoop] session-66 patch MISSING from the bundled code — rebuild the exe. (Future httpx self-correct calls will crash with Object of type function is not JSON serializable.)")
    except Exception as _patch_check_exc:
        logger.debug("[AgentLoop] session-66 patch check skipped: %s", _patch_check_exc)

    # TIER 0 (context-fetch redesign, user-approved plan 2026-09-25): behavioral
    # rules only; app data is fetched by the model via ```context-fetch blocks
    # (loop below). Shared assembly so the agent loop can never drift from chat.
    system = build_system_prompt()
    messages = [{"role": "system", "content": system}, *turn_guard.slim_history(session.messages), {"role": "user", "content": user_text}]
    # Sanitize the FULL payload right before the httpx call (seen live
    # 2026-09-01 18:29: ag_54ca22cb8813 step 15 launch_pod failed, then
    # the model call here crashed with "Object of type function is not JSON
    # serializable" because a stray function value slipped into
    # session.messages through the model reply. httpx serializes its `json=`
    # kwarg WITHOUT a `default=` hook, so _safe_json (which only wraps
    # explicit json.dumps calls) cannot help here. Wrapping the payload in
    # _sanitize str()s any non-serializable value before httpx sees it.
    # GENEROUS max_tokens (fix 2026-11-23, raised 2026-11-27 after a live
    # failure): the active OpenRouter model is a REASONING model that spends the
    # budget on thinking before it writes anything. At 1200 a multi-model fix
    # came back as "(empty)" (4,864 chars of reasoning filled the whole cap) and
    # later fixes were cut off mid-JSON, so the loop retried the same failed
    # step until the run died. 4000 fits the reasoning PLUS a full fix block.
    begin_turn_selection()   # one model from start to end of this call
    payload = _sanitize({"model": get_active_model(), "messages": messages, "max_tokens": 4000, **_reasoning_effort_payload()})

    web_calls = 0
    fetch_rounds = 0
    _size_track: dict[str, int] = {}
    _fetch_no_progress = False        # set when a fetch round added nothing new
    _fetch_finalize_forced = False    # set once a final, fetch-free answer was forced
    _prev_fetch_keys: set[str] = set()  # fetcher names the previous round requested (fix 2026-11-23)
    _turn_fetch_keys: set[str] = set()  # fetcher names fetched ANY round this turn (plan-refresh gate)
    _sent_items: dict[str, set[str]] = {}  # per-fetcher item keys already sent (dedupe)
    try:
        async with _ai_router.make_client(OPENROUTER_TIMEOUT) as client:
            # NETWORK-RETRY loop; in-turn round-trips decrement `_attempt` so
            # they do not consume the 3 retry attempts (context-fetch redesign).
            _attempt = 0
            while _attempt < 3:
                _attempt += 1
                # The payload is a sanitized COPY: refresh it, or lookup results and
                # the final-answer instruction added below never reach the model.
                payload["messages"] = _sanitize(messages)
                resp = await client.post(
                    OPENROUTER_URL,
                    json=payload,
                    headers={"Authorization": f"Bearer {_api_key}"},
                )
                if resp.status_code != 200:
                    return {"error": f"OpenRouter HTTP {resp.status_code}."}
                data = resp.json()
                if "error" in data:
                    return {"error": str(data.get("error"))}
                turn_guard.note_call_size(_size_track, messages, data.get("usage"), data.get("model") or get_active_model())
                try:
                    _msg = data["choices"][0]["message"]
                    reply = _msg.get("content") or ""
                    # Capture the model's reasoning (seen live 2026-11-23: the
                    # self-correct reply was "(empty)" and the cause was invisible
                    # because reasoning was never logged). This mirrors the chat
                    # path (assistant.py "reasoning" or "reasoning_content").
                    _reasoning = _msg.get("reasoning") or _msg.get("reasoning_content") or ""
                    if isinstance(_reasoning, list):
                        _reasoning = "".join(str(part) for part in _reasoning)
                except (KeyError, IndexError):
                    return {"error": "Unexpected OpenRouter response."}
                # Context-fetch loop (context-fetch redesign): execute local
                # fetchers, feed results back, re-call. Capped at 8 rounds, AND
                # a round that adds NOTHING NEW also stops the fetching.
                _reply_wo_fetch, fetches = _extract_context_fetches(reply)
                if fetches:
                    _fetch_keys = {next(iter(f.keys())) for f in fetches if isinstance(f, dict)}
                    if not _fetch_finalize_forced and fetch_rounds < 8 and not _fetch_no_progress:
                        fetch_rounds += 1
                        results, _receipts = await _run_context_fetches(fetches, _sent_items)
                        # Fix 2026-11-23 (seen live): logs_tail ALWAYS returns new
                        # lines, so receipts never read all-zero and a re-fetching
                        # model burned all 8 rounds. Re-requesting the SAME fetcher
                        # set as the previous round now also counts as no progress.
                        _fetch_no_progress = _fetch_round_had_no_progress(
                            _receipts, _fetch_keys, _prev_fetch_keys
                        )
                        _prev_fetch_keys = set(_fetch_keys)
                        _turn_fetch_keys |= set(_fetch_keys)
                        logger.info("[ContextFetch] agent round %d/8: executed %d fetch(es); feeding results back.", fetch_rounds, len(fetches))
                        messages.append({"role": "assistant", "content": reply})
                        messages.append({"role": "user", "content": _fetch_results_message(results)})
                        _attempt -= 1
                        continue
                    # Cap / no-progress reached: strip the fetch block and keep any
                    # actions or plan the reply ALSO carried. If it carried neither,
                    # force ONE final, fetch-free answer (mirrors the chat path).
                    # Without this a fetch-only reply became "no actions and no
                    # plan" and the SAME failed step was retried to failure —
                    # seen live 2026-11-01 with Gemma 4 in a self-correct loop.
                    reply = _reply_wo_fetch
                    clean, actions, _invalid, _jerr, plan, _raw_plan = _extract_actions(reply)
                    if not actions and not plan and not _fetch_finalize_forced:
                        _fetch_finalize_forced = True
                        _why = ("your last fetch round added nothing new" if _fetch_no_progress
                                else "you have used all 8 fetch rounds")
                        logger.warning("[ContextFetch] agent: forcing a final answer (%s) — the reply had no fix actions/plan.", _why)
                        messages.append({"role": "assistant", "content": reply})
                        # The live state goes up front, so nothing has to reopen lookups.
                        _final_state = await _attached_app_state()
                        if _final_state:
                            _turn_fetch_keys |= {"pod_state", "queue_state"}
                        messages.append({"role": "user", "content": (
                            f"You may NOT fetch again ({_why}). Give your FINAL answer NOW — emit the "
                            "app-actions (or app-plan) block with the fix step(s) to continue, or the "
                            "text 'give up'. Do NOT emit another ```context-fetch block."
                            + ("\n\nLIVE APP STATE (read just now):\n" + _final_state if _final_state else "")
                        )})
                        _attempt -= 1
                        continue
                # Read-only web-tool loop (research may loop until confident).
                if web_calls < 6 and not _fetch_finalize_forced:
                    _clean, tools = _extract_web_tools(reply)
                    if tools:
                        web_calls += 1
                        results = await _run_web_tools(tools)
                        messages.append({"role": "assistant", "content": reply})
                        messages.append({"role": "user", "content": (
                            "Web tool results (read-only, already executed):\n\n" + (results or "(no results)") +
                            "\n\nUse these to continue. You may emit another web-tool block or give your final answer."
                        )})
                        _attempt -= 1
                        continue
                clean, actions, _invalid, _jerr, plan, _raw_plan = _extract_actions(reply)
                # REASONING CAPTURE (fix 2026-11-23, seen live: the self-correct
                # reply was "(empty)" and the cause was invisible because the
                # reasoning was never logged). Mirror the chat path: record the
                # reasoning so a pasted log shows WHAT the model was thinking.
                if _reasoning:
                    try:
                        record_thinking(str(_reasoning), reply)
                    except Exception:
                        pass
                    logger.info(
                        "[AgentLoop] ===== AI BEHAVIOR (turn) =====\n"
                        "[AgentLoop] self-correct reasoning (%d chars):\n%s\n"
                        "[AgentLoop] ===== END AI THINKING =====",
                        len(str(_reasoning)), str(_reasoning),
                    )
                if not actions and not plan and _fetch_finalize_forced and fetches:
                    # The model was told "you may NOT fetch again" yet replied
                    # with ONLY fetch blocks — the stripped reply is "" and the
                    # raw cause is the re-fetching itself. Return the raw reply
                    # + an explicit error so the queue reports WHY, not "(empty)".
                    logger.warning(
                        "[AgentLoop] self-correct kept re-fetching after the forced final answer (raw reply, first 800 chars): %.800s",
                        reply or "(empty)",
                    )
                    return {
                        "reply": reply,
                        "actions": [],
                        "plan": [],
                        "error": "The AI kept requesting context fetches after being told to stop — reply carried no fix actions.",
                    }
                clean = _strip_unrun_web_tools(clean, actions, plan)   # a block left here is not going to be run
                return {"reply": clean, "actions": actions, "plan": plan, "turn_fetch_keys": set(_turn_fetch_keys)}
    except Exception as exc:
        logger.warning("[AgentLoop] Model call failed: %s", exc)
        return {"error": str(exc)}
    return {"error": "Model call exhausted retries."}


def _autofix_enabled() -> bool:
    """True when the AI self-correct (autofix) loop is switched ON.

    User report 2026-11-28 ("Disable autofix"): default OFF, toggled in the AI
    settings menu. Both self-correct paths (a failed plan step here, and a failed
    queued job in generation_queue) check this before asking the model to fix.
    """
    try:
        from backend.generation_queue import generation_queue
        return bool(generation_queue.autofix_enabled)
    except Exception:
        return False


async def self_correct_generation_failure(job: dict[str, Any], error: str) -> dict[str, Any]:
    """AI self-correct for a FAILED QUEUE generation (user mandate 2026-09-22).

    WHY THIS EXISTS: the AI's plans enqueue generation jobs; the ACTUAL
    generation runs later in the queue worker, AFTER the agent run has already
    finished. So a generation failure never reached the AI's self-correct loop —
    the job was just marked failed and nothing happened (seen live: the user saw
    the failure recorded and no fix). This hands the failure to the model,
    executes its fix server-side, and reports the updated model set + workflow
    so the queue can RETRY the job.

    Returns {"ok": bool, "reply": str, "actions": [...], "models": [...],
             "workflow": str, "error": str, "gave_up": bool}.
    """
    from backend.runpod_manager import runpod_manager

    session = AgentSession(
        session_id=session_ctx.require(),
        run_id=f"sc_{uuid.uuid4().hex[:10]}",
        goal=str((job.get("params") or {}).get("prompt") or "fix a failed generation")[:200],
        plan=[],
        messages=[],
    )
    job_models = job.get("models") or []
    prompt = (
        "[GENERATION FAILED]\n"
        f"The queued image generation job {job.get('job_id')} failed.\n"
        f"Error: {error}\n\n"
        f"The job's prompt: {str((job.get('params') or {}).get('prompt') or '')[:400]}\n"
        f"The job's models: {_safe_json(job_models)[:800]}\n\n"
        "Diagnose the root cause from the error and the live app state below, then emit ONE of:\n"
        "1) an app-actions block with the fix step(s) that make this generation succeed "
        "(the agent runs them autonomously); or\n"
        "2) the text 'give up' if the failure cannot be fixed.\n\n"
        "IMPORTANT: do NOT emit enqueue_generation — the queue will RETRY this same job "
        "automatically once your fix is applied. Fix the MODELS/WORKFLOW/POD only.\n\n"
        "COMMON FIXES:\n"
        "- A DEAD model URL (HTTP 404/410): replace it with a working URL from the snapshot's "
        "BUILDING BLOCKS section (add_model), then build_workflow.\n"
        "- A model missing on the pod: add_model the missing file, then build_workflow.\n"
        "- The error says a reference/face/control picture 'was not found in the local store': "
        "the app stores the user's attached pictures and the job carries the stored filename, so a "
        "wrong name is not fixable from the pod. Do NOT fetch reference_images to hunt for a "
        "filename — if you cannot name the correct stored file, say 'give up'.\n"
        "- The error names required companion models (e.g. 'queue the text encoder "
        "'qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors' and the vae "
        "'minimax_h3_video_vae_fp16.safetensors' for a MiniMax H3 video): add_model "
        "each named file (they are already in the library), then build_workflow — "
        "do NOT re-fetch them. For a MiniMax H3 video prefer the smaller nvfp4 "
        "encoder for faster boot; the int8 encoder is the higher-quality alternative.\n"
        "- A workflow/model mismatch: build_workflow from the queued models.\n"
        "- ComfyUI is missing a custom node the workflow needs (the error names "
        "VHS_VideoCombine or another class): emit ONE add_custom_node with the pack "
        "name and URL that provides that node, then ONE launch_pod to relaunch the "
        "pod with the pack installed, then STOP.\n"
        "- ComfyUI not ready / pod gone: launch_pod again.\n\n"
        "You do NOT have the app state pre-loaded. FETCH what you need in ONE round with a "
        "```context-fetch block (pod_state, queue_state, logs_tail, and model_get for the "
        "failed model), then emit your fix.\n\n"
        "HARD RULE — ONE FETCH ROUND ONLY: after that single round you MUST emit your fix "
        "actions or the text 'give up'. Do NOT request the same fetchers again — their results "
        "are already in this conversation above. Re-fetching the same state wastes the whole "
        "budget and ends with no fix (seen live 2026-09-28: 8 rounds of pod_state/queue_state/"
        "logs_tail produced no fix). If the state does not reveal a fix, say 'give up'."
    )
    fix = await _call_model(session, prompt)
    if fix.get("error"):
        return {"ok": False, "error": fix["error"]}
    reply = fix.get("reply") or ""
    if "give up" in reply.lower():
        return {"ok": False, "reply": reply, "gave_up": True}
    actions = fix.get("actions") or []
    plan = fix.get("plan") or []
    if not actions and plan:
        actions = [
            dict((s or {}).get("action") or {})
            for s in plan
            if isinstance(s, dict) and isinstance(s.get("action"), dict)
        ]
    if not actions:
        # DIAGNOSTICS (seen live 2026-09-23 15:09: the 3pm failure's self-correct
        # reply carried no actions AND no plan, and the raw reply was never
        # logged — the "no usable fix" warning was undiagnosable). Log the raw
        # reply (truncated) so the empty-fix cause is visible in the log.
        logger.warning(
            "[AgentLoop] self-correct reply had NO actions and NO plan (raw reply, first 800 chars): %.800s",
            reply or "(empty)",
        )
        return {"ok": False, "reply": reply, "error": "The AI proposed no fix actions."}
    # RACE GUARD (fix 2026-09-24, seen live 23:41 run ag_150a231d292c): the
    # self-correct ran WHILE a fresh agent plan was executing its add_model
    # steps. Its launch_pod fix deployed a pod from the PARTIAL server queue
    # (1 of 7 models) — the pod booted without 4 models and the boot probe
    # aborted it. Two guards:
    # (1) merge the JOB's own models into the server queue first, so any
    #     launch this fix performs bootstraps the job's FULL model set;
    # (2) never launch a pod while an agent plan run is actively executing —
    #     the plan owns pod launching; the job waits for its pod (the queue
    #     persists while waiting, $0.00 idle cost).
    _plan_run_active = False
    try:
        _plan_session = get_session(S.active_run_id) if S.active_run_id else None
        if (
            _plan_session
            and _plan_session.status == "running"
            and not str(_plan_session.run_id or "").startswith("sc_")
        ):
            _plan_run_active = True
    except Exception:
        _plan_run_active = False
    try:
        _existing = runpod_manager.state.queued_models or []
        _existing_keys = {str(m.get("filename") or "").strip().lower() for m in _existing} - {""}
        _added_job_models = 0
        for _m in (job_models or []):
            _fn = str(_m.get("filename") or "").strip()
            if not _fn or _fn.lower() in _existing_keys:
                continue
            _existing.append(dict(_m))
            _existing_keys.add(_fn.lower())
            _added_job_models += 1
        if _added_job_models:
            runpod_manager.state.queued_models = _existing
            logger.info(
                "[AgentLoop] self-correct: merged %d of the failed job's model(s) into the server queue so a launch covers the FULL job set (queue now %d model(s)).",
                _added_job_models, len(_existing),
            )
    except Exception as exc:
        logger.warning("[AgentLoop] self-correct: could not merge the job's models into the queue: %s", exc)
    executed: list[dict[str, Any]] = []
    for a in actions:
        a = _sanitize(a)
        atype = str(a.get("type") or "")
        if atype == "launch_pod" and _plan_run_active:
            logger.warning(
                "[AgentLoop] self-correct: SKIPPING launch_pod — agent plan run %s is actively executing and owns pod launching; the job will use its pod (the queue persists while waiting, $0.00 idle).",
                S.active_run_id,
            )
            executed.append({"action": a, "result": "Skipped: an agent plan run is active and owns pod launching.", "ok": True})
            continue
        if atype not in BACKEND_EXECUTABLE:
            # Form-fill actions need the frontend bridge; skip them here (the
            # job's params already carry the prompt/settings).
            logger.info("[AgentLoop] self-correct: skipping non-backend action '%s'.", atype)
            continue
        try:
            r = await _execute_backend_action(a)
            executed.append({"action": a, "result": r, "ok": True})
            logger.info("[AgentLoop] self-correct fix OK: %s -> %s", atype, str(r)[:200])
        except Exception as exc:
            executed.append({"action": a, "result": str(exc), "ok": False})
            logger.warning("[AgentLoop] self-correct fix FAILED: %s -> %s", atype, exc)
    return {
        "ok": any(e.get("ok") for e in executed),
        "reply": reply,
        "actions": executed,
        "models": [dict(m) for m in (runpod_manager.state.queued_models or [])],
        "workflow": S.server_workflow_id,
    }


# ------------------------------------------------------------------ Form bridge

async def _wait_for_form_ack(session: AgentSession, action: dict[str, Any]) -> str:
    """Broadcast an agent_form_update and wait for the frontend's result ack.

    The frontend applies the action via its existing applyAction bridge and
    POSTs the outcome to /api/agent/{run}/form-result. The loop resumes as soon
    as that arrives. On cancellation, the waiter resolves with an error.
    """
    session.status = "running"
    loop = asyncio.get_running_loop()
    future = loop.create_future()
    session._form_future = future
    cancelled_waiter = loop.create_task(session.cancelled_event.wait())
    try:
        await _broadcast({
            "type": "agent_form_update",
            "data": {"run_id": session.run_id, "action": action},
        })
        done, _ = await asyncio.wait(
            {future, cancelled_waiter},
            timeout=15.0,
            return_when=asyncio.FIRST_COMPLETED,
        )
        if session.cancelled_event.is_set():
            raise RuntimeError("Agent run was cancelled while waiting for the form.")
        if not done:
            logger.warning(
                "[AgentLoop] Timed out after 15 s waiting for frontend form ack on %s (run %s) — continuing.",
                action.get("type"), session.run_id,
            )
            return f"ok (form ack timed out after 15s for {action.get('type')})"
        try:
            return str(future.result())
        except Exception as exc:
            raise RuntimeError(f"Form action {action.get('type')} failed: {exc}") from exc
    finally:
        session._form_future = None
        # Ensure the run's own state is clean and the cancelled waiter is done.
        if not cancelled_waiter.done():
            cancelled_waiter.cancel()


async def report_form_result(run_id: str, result: str, error: str = "", form_state: dict[str, Any] | None = None) -> dict[str, Any]:
    """Receives a form-fill result from the frontend bridge.

    form_state (fix 2026-09-20): the frontend sends the CURRENT form values
    (prompt/negative_prompt/steps/cfg/seed/sampler/scheduler/resolution/
    lora_strength) with every ack. They are stored for the run's chat session so the next
    _execute_generate can inject them into the stored workflow — without this,
    set_prompt/set_steps only filled the form and every generation reused the
    workflow's baked-in baseline (the 4 identical experiment images).
    """
    sid = run_session_id(run_id)
    if isinstance(form_state, dict) and form_state:
        if sid:
            with session_ctx.use(sid):
                S.server_form_state = {**S.server_form_state, **{k: v for k, v in form_state.items() if v is not None and v != ""}}
                logger.info("[AgentLoop] Form state updated for session %s (%d field(s) tracked): %s", sid, len(S.server_form_state), ", ".join(sorted(S.server_form_state.keys())))
        else:
            logger.warning("[AgentLoop] Form state from unknown run '%s' ignored (no chat session owns it).", run_id)
    session = _SESSIONS.get(run_id)
    if not session or not getattr(session, "_form_future", None):
        return {"ok": False, "error": "No form action is pending for this run."}
    if error:
        session._form_future.set_exception(RuntimeError(error))
    else:
        session._form_future.set_result(result)
    session._form_future = None
    return {"ok": True}


# ------------------------------------------------------------------ Live context

async def _live_snapshot_text() -> str:
    """A compact, secret-free snapshot for the self-correct prompt."""
    try:
        from backend.assistant import _build_state_snapshot
        return await _build_state_snapshot(None)
    except Exception as exc:
        return f"(snapshot unavailable: {exc})"


async def _pod_log_text() -> str:
    """Tail of the pod log for the self-correct prompt."""
    try:
        from backend.main import pod_logs
        res = await pod_logs("all")
        return str(res.get("logs") or "(no pod log)")
    except Exception:
        return "(pod log unavailable)"


# ------------------------------------------------------------------ Long-form approval gate (Long-form 10)

# ROUGH per-model render cost: GPU-seconds spent per second of finished video. These are
# guesses to be tuned in the final test pass - the card labels the estimate "rough".
_LF_RENDER_FACTOR_ROUGH: dict[str, float] = {
    "h3": 45.0,
    "wan": 30.0,
    "wanh3": 70.0,       # WanH3 Hybrid: Wan motion + H3 refine
    "wani2vh3": 60.0,    # Pseudo-hybrid: Wan I2V -> H3 partial-denoise refine
}
_LF_RENDER_FACTOR_FALLBACK = 45.0
_LF_BOOT_SECONDS_ROUGH = 360.0     # one pod boot + model downloads, counted once
_LF_AUTO_APPROVE_S = 30            # user decision: the card approves itself after 30 s
_LF_FALLBACK_GPU_COST = 0.8        # USD/hr, only when no price list is available


def _lf_model_factor(model: str) -> tuple[float, str]:
    """Pick the rough render factor for a shot's model name."""
    m = re.sub(r"[^a-z0-9]+", "", str(model or "").lower())
    if "wani2vh3" in m or "pseudo" in m:
        return _LF_RENDER_FACTOR_ROUGH["wani2vh3"], "pseudo-hybrid"
    if "hybrid" in m or "wanh3" in m or ("wan" in m and "h3" in m):
        return _LF_RENDER_FACTOR_ROUGH["wanh3"], "WanH3 hybrid"
    if "wan" in m:
        return _LF_RENDER_FACTOR_ROUGH["wan"], "Wan 2.2"
    if "h3" in m or "minimax" in m:
        return _LF_RENDER_FACTOR_ROUGH["h3"], "H3"
    return _LF_RENDER_FACTOR_FALLBACK, "unknown model (fallback)"


def _lf_clean_shot_list(raw: Any) -> list[dict[str, Any]]:
    """Defensively normalise the AI's shot_list; garbage items are skipped with a warning."""
    out: list[dict[str, Any]] = []
    if not isinstance(raw, list):
        return out
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            logger.warning("[Agent] Shot list item %d is not an object (%s) - skipped.", i + 1, type(item).__name__)
            continue
        try:
            secs = float(item.get("seconds"))
        except (TypeError, ValueError):
            logger.warning("[Agent] Shot list item %d has no usable 'seconds' (found %r) - skipped.", i + 1, item.get("seconds"))
            continue
        if secs <= 0:
            logger.warning("[Agent] Shot list item %d has seconds=%s (expected > 0) - skipped.", i + 1, secs)
            continue
        shot: dict[str, Any] = {"seconds": secs}
        for k in ("shot", "scene"):
            try:
                shot[k] = int(item.get(k))
            except (TypeError, ValueError):
                shot[k] = i + 1 if k == "shot" else 0
        for k in ("purpose", "framing", "lens", "camera_move", "model", "grade"):
            shot[k] = str(item.get(k) or "")[:300]
        # Long-form 11: the cast names appearing in this shot (a list of text; anything else is dropped).
        _sc = item.get("cast")
        shot["cast"] = [str(n).strip()[:120] for n in _sc if str(n or "").strip()] if isinstance(_sc, list) else []
        # Long-form 12: how this shot is entered from the previous one (the AI picks it per shot).
        _tr = str(item.get("transition") or "cut").strip().lower()
        if _tr not in ("cut", "crossfade", "jcut"):
            logger.warning("[Agent] Shot list item %d transition expected cut, crossfade or jcut, found %r - using cut.", i + 1, item.get("transition"))
            _tr = "cut"
        shot["transition"] = _tr
        out.append(shot)
    return out


def _lf_clean_cast(raw: Any) -> list[dict[str, Any]]:
    """Defensively normalise the plan's top-level "cast" (Long-form 11). Garbage entries are skipped with a warning.
    Every kept entry has the six keys; a missing/empty value is None."""
    out: list[dict[str, Any]] = []
    if raw is None:
        return out
    if not isinstance(raw, list):
        logger.warning("[LongForm] The plan's cast is not a list (found %s) - ignored.", type(raw).__name__)
        return out
    seen: set[str] = set()
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            logger.warning("[LongForm] Cast entry %d is not an object (%s) - skipped.", i + 1, type(item).__name__)
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            logger.warning("[LongForm] Cast entry %d has no name (found %r) - skipped.", i + 1, item.get("name"))
            continue
        if name.lower() in seen:
            logger.warning("[LongForm] Cast name '%s' appears twice - the second entry is skipped.", name)
            continue
        seen.add(name.lower())
        entry: dict[str, Any] = {"name": name[:120]}
        for k in ("character", "face_reference", "lora", "trigger_word"):
            v = str(item.get(k) or "").strip()
            entry[k] = v or None
        d = str(item.get("description") or "").strip()
        entry["description"] = d[:2000] or None
        out.append(entry)
    return out


def _lf_cast_fill_job(extras: dict[str, Any], params: dict[str, Any], models: list[dict[str, Any]],
                      action_face_ref: str, run_face_ref: str) -> str:
    """Long-form 11 GAP-FILL. When this job belongs to a shot (params.scene_index == the shot's number) and the shot
    names cast members, add ONLY what the AI left out: the cast member's LoRA (to `models`), the trigger word (to the
    start of params["prompt"]) and the face picture (returned; "" when nothing to add). Never overrides anything the
    AI set. Mutates `params` and `models` in place. Never raises. Every fill is logged."""
    try:
        cast = _lf_clean_cast((extras or {}).get("cast"))
        if not cast:
            return ""
        shots = _lf_clean_shot_list((extras or {}).get("shot_list"))
        try:
            idx = int(params.get("scene_index") or 0)
        except (TypeError, ValueError):
            idx = 0
        if idx <= 0:
            logger.info("[LongForm] Cast gap-fill skipped for this job: it has no scene_index, so it cannot be matched to a shot (expected a number > 0, found %r).", params.get("scene_index"))
            return ""
        shot = next((s for s in shots if s.get("shot") == idx), None)
        if shot is None:
            same_scene = [s for s in shots if s.get("scene") == idx]
            shot = same_scene[0] if len(same_scene) == 1 else None
        if shot is None:
            logger.info("[LongForm] Cast gap-fill skipped: no shot matches scene_index %d (shots numbered %s).", idx, [s.get("shot") for s in shots])
            return ""
        names = [n.lower() for n in (shot.get("cast") or [])]
        members = [c for c in cast if c["name"].lower() in names]
        for n in names:
            if n not in {c["name"].lower() for c in cast}:
                logger.warning("[LongForm] Shot %d names cast member '%s' but the cast sheet has no such name (cast sheet: %s).", idx, n, [c["name"] for c in cast])
        if not members:
            logger.info("[LongForm] Shot %d names no cast members - nothing to fill.", idx)
            return ""
        face_out = ""
        for c in members:
            nm = c["name"]
            # LoRA
            lora = c.get("lora")
            if lora:
                have = {str(m.get("filename") or "").strip().lower() for m in models if isinstance(m, dict)}
                if lora.lower() in have:
                    logger.info("[LongForm] Shot %d, '%s': LoRA %s already on the job - kept as the AI set it.", idx, nm, lora)
                else:
                    url, size_mb = "", 0.0
                    try:
                        from backend.recipe_library import load_library
                        lm = (load_library().get("models") or {}).get(lora) or {}
                        url = str(lm.get("url") or "").strip()
                        size_mb = float(lm.get("size_mb") or 0)
                    except Exception as exc:
                        logger.warning("[LongForm] Could not look up LoRA %s in the library (%s).", lora, exc)
                    if url:
                        models.append({"type": "loras", "url": url, "filename": lora, "size_mb": size_mb, "strength": 1.0})
                        logger.info("[LongForm] Shot %d, '%s': ADDED missing LoRA %s at strength 1.0 (expected it on the job, found only %d other model(s)). The model's own LoRA routing (Wan high/low by file name) applies.", idx, nm, lora, len(models) - 1)
                    else:
                        logger.warning("[LongForm] Shot %d, '%s': LoRA %s is missing on the job and has no known download link in the library - NOT added.", idx, nm, lora)
            # Trigger word
            tw = c.get("trigger_word")
            prompt = str(params.get("prompt") or "")
            if tw and prompt:
                if tw.lower() in prompt.lower():
                    logger.info("[LongForm] Shot %d, '%s': trigger word '%s' already in the prompt - kept.", idx, nm, tw)
                else:
                    params["prompt"] = f"{tw}, {prompt}"
                    logger.info("[LongForm] Shot %d, '%s': PREPENDED missing trigger word '%s' to the prompt (expected it in the prompt, it was absent).", idx, nm, tw)
            elif tw and not prompt:
                logger.info("[LongForm] Shot %d, '%s': trigger word '%s' not added - this job has no prompt text.", idx, nm, tw)
            # Face picture
            fr = c.get("face_reference")
            if fr and not face_out:
                if action_face_ref or run_face_ref:
                    logger.info("[LongForm] Shot %d, '%s': face picture %s not used - the job/run already has face reference '%s' (kept as set).", idx, nm, fr, action_face_ref or run_face_ref)
                else:
                    face_out = fr
                    logger.info("[LongForm] Shot %d, '%s': SET missing face reference to %s.", idx, nm, fr)
            elif fr and face_out:
                logger.warning("[LongForm] Shot %d: more than one cast member has a face picture; a job carries one, so '%s' (%s) is not applied (using %s).", idx, nm, fr, face_out)
        return face_out
    except Exception as exc:
        logger.warning("[LongForm] Cast gap-fill failed (%s) - the job is left exactly as the AI wrote it.", exc)
        return ""


async def _lf_estimate(shots: list[dict[str, Any]], user_gpu_id: str) -> dict[str, Any]:
    """ROUGH cost/time estimate for a shot list (constants above are guesses)."""
    per_shot: list[dict[str, Any]] = []
    render_s = 0.0
    total_video = 0.0
    for s in shots:
        factor, label = _lf_model_factor(s.get("model", ""))
        r = float(s["seconds"]) * factor
        render_s += r
        total_video += float(s["seconds"])
        per_shot.append({"shot": s.get("shot"), "seconds": s["seconds"], "model": s.get("model", ""),
                         "model_class": label, "factor": factor, "render_seconds": round(r, 1)})
    gpu_label, gpu_cost = "", 0.0
    try:
        cands = await _build_launch_candidates()
        pick = next((c for c in cands if user_gpu_id and c.get("id") == user_gpu_id), None)
        if pick is None:
            big = [c for c in cands if (c.get("vram_gb") or 0) >= 48]
            pick = (big or cands or [None])[0]
        if pick:
            gpu_label = str(pick.get("label") or pick.get("id") or "")
            gpu_cost = float(pick.get("cost_per_hr") or 0)
    except Exception as exc:
        logger.warning("[Agent] Estimate: could not read GPU prices (%s) - using the fallback rate.", exc)
    if gpu_cost <= 0:
        gpu_cost = _LF_FALLBACK_GPU_COST
        gpu_label = gpu_label or "(price unknown - fallback rate)"
    total_s = render_s + _LF_BOOT_SECONDS_ROUGH
    est = {
        "total_seconds_video": round(total_video, 1),
        "est_minutes": round(total_s / 60.0, 1),
        "est_cost_usd": round(total_s / 3600.0 * gpu_cost, 2),
        "gpu": gpu_label,
        "gpu_cost_per_hr": round(gpu_cost, 3),
        "per_shot": per_shot,
        "rough": True,
    }
    logger.info("[Agent] Estimate (rough): %d shots, %.1f s of video -> ~%.1f min, ~$%.2f on %s ($%.2f/hr; render %.0f s + boot %.0f s).",
                len(shots), total_video, est["est_minutes"], est["est_cost_usd"], gpu_label, gpu_cost, render_s, _LF_BOOT_SECONDS_ROUGH)
    return est


async def _lf_gate(session: AgentSession) -> bool:
    """Long-form approval gate. Returns True to continue the run, False when the user cancelled.
    Skips (returns True) when there is no usable shot list or the video is short. Never raises."""
    try:
        extras = session.plan_extras or {}
        raw_sl = extras.get("shot_list")
        script = extras.get("script")
        if raw_sl is None and not script:
            logger.info("[Agent] Long-form gate SKIPPED: the plan has no shot_list or script (short single video / image plan).")
            return True
        if raw_sl is not None and not isinstance(raw_sl, list):
            logger.warning("[Agent] Long-form gate SKIPPED: shot_list is not a list (found %s) - running without the approval card.", type(raw_sl).__name__)
            return True
        shots = _lf_clean_shot_list(raw_sl)
        total = sum(s["seconds"] for s in shots)
        if script is not None and not isinstance(script, str):
            logger.warning("[Agent] Script is not text (found %s) - ignored.", type(script).__name__)
            script = ""
        logger.info("[Agent] Shot list: %d shots, total %.1f s (script: %d chars).", len(shots), total, len(script or ""))
        if not (len(shots) >= 2 or total > 10):
            logger.info("[Agent] Long-form gate SKIPPED: %d usable shot(s), %.1f s total (needs 2+ shots or more than 10 s).", len(shots), total)
            return True
        est = await _lf_estimate(shots, session.user_gpu_id)
        approval_id = f"lf_{uuid.uuid4().hex[:8]}"
        # The film's id = the scene_group its video jobs carry (film_store.register_job keys the film record on it).
        film_group = ""
        for _st in (session.plan or []):
            _fa = (_st or {}).get("action") or {}
            if str(_fa.get("type") or "") != "enqueue_generation":
                continue
            _fp = _fa.get("params") if isinstance(_fa.get("params"), dict) else {}
            film_group = str(_fa.get("scene_group") or _fp.get("scene_group") or "").strip()
            if film_group:
                break
        if film_group:
            # the same name the queued jobs will get (another session may already own this one)
            from backend.film_store import session_film_name
            film_group = session_film_name(film_group, session_ctx.current())
        logger.info("[Agent] Long-form card: film group '%s' (plan %s).", film_group or "(not named in the plan yet)", session.run_id)
        logger.info("[Agent] Long-form gate FIRED for run %s: %d shots, %.1f s - waiting for the user (auto-approves after %d s).",
                    session.run_id, len(shots), total, _LF_AUTO_APPROVE_S)
        ok = await _wait_for_approval(session, {
            "approval_id": approval_id, "kind": "longform", "action": {"type": "longform_plan"},
            "reason": "Long-form plan: review the script, shot list and rough estimate.",
            "longform": {"script": script or "", "shots": shots, "estimate": est, "cast": _lf_clean_cast(extras.get("cast"))},
            "auto_approve_s": _LF_AUTO_APPROVE_S,
            "film_group": film_group,
        })
        if not ok:
            logger.info("[Agent] Long-form plan NOT approved (cancelled/denied) - stopping run %s before any pod is rented.", session.run_id)
            turn_guard.run_status(session.run_id, "denied")
            return False
        logger.info("[Agent] Long-form plan approved for run %s - continuing to the pod launch.", session.run_id)
        return True
    except Exception as exc:
        logger.warning("[Agent] Long-form gate error (%s) - skipping the card and continuing.", exc)
        return True


# ------------------------------------------------------------------ Action executors

async def _build_launch_candidates() -> list[dict[str, Any]]:
    """Cheapest-first GPU catalog for a server-side launch (mirror of the
    frontend startPod candidate building)."""
    try:
        from backend.runpod_manager import runpod_manager
        gpus = await runpod_manager.list_gpu_types()
    except Exception:
        gpus = []
    priced = [g for g in gpus if (g.get("cost_per_hr") or 0) > 0]
    priced.sort(key=lambda g: min(g.get("community_price") or g.get("cost_per_hr") or 0,
                                   g.get("secure_price") or g.get("cost_per_hr") or 0))
    return [
        {
            "id": g.get("id") or g.get("gpuTypeId") or "",
            "label": g.get("label") or g.get("displayName") or "",
            "cost_per_hr": g.get("cost_per_hr") or 0,
            "community_price": g.get("community_price") or 0,
            "secure_price": g.get("secure_price") or 0,
            "vram_gb": g.get("vram_gb") or 0,
            "clouds": list(g.get("clouds") or ["COMMUNITY", "SECURE"]),
            "provider": str(g.get("provider") or "runpod_pod"),
        }
        for g in priced
    ]


def _min_vram_for_models(models: list[dict[str, Any]]) -> float:
    """Compute the minimum GPU VRAM (GB) the queued models need, mirroring the
    deploy ladder's CONCURRENT-LOAD floor (2026-08-27): only the models that
    load into VRAM AT THE SAME TIME count — diffusion/checkpoint + text encoder
    + vae — using the real file size when known (size_mb -> GB), else a
    conservative per-type default, plus 2 GB headroom. LoRAs/upscale/controlnet/
    embeddings swap in/out one at a time and are EXCLUDED. Returns 0 when
    nothing concrete is known (caller may then skip the floor)."""
    CONCURRENT_TYPES = ("diffusion_models", "checkpoints", "text_encoders", "vae")

    def _model_vram_gb(m: dict[str, Any]) -> float:
        mtype = (m.get("type") or "").lower()
        size_mb = m.get("size_mb") or 0.0
        if size_mb > 0:
            return size_mb / 1024.0
        if mtype in ("diffusion_models", "checkpoints"):
            return 13.0  # large diffusion model / checkpoint (~12.8 GB)
        if mtype in ("text_encoders",):
            return 5.0   # qwen3vl 4B fp16 (~4.8 GB)
        if mtype in ("vae",):
            return 1.0
        return 0.0

    if not models:
        return 0.0
    concurrent = sum(
        _model_vram_gb(m) for m in models
        if (m.get("type") or "").lower() in CONCURRENT_TYPES
    )
    if concurrent <= 0:
        # No real sizes and no concurrent types known — use the largest single
        # model so we never under-size.
        concurrent = max((_model_vram_gb(m) for m in models), default=0.0)
    return concurrent + 2.0 if concurrent > 0 else 0.0


def _lenient_int(v: Any) -> int:
    """First whole number found in v (73, "73", "73 frames", 73.0) or 0 — never raises."""
    if isinstance(v, bool) or v is None:
        return 0
    if isinstance(v, (int, float)):
        return int(v)
    m = re.search(r"\d+(?:\.\d+)?", str(v))
    return int(float(m.group(0))) if m else 0


def _plan_job_video_fields(
    action: dict[str, Any], plan_actions: list[dict[str, Any]], models: list[dict[str, Any]],
) -> tuple[int, int, int, str]:
    """(width, height, frames, how) for one planned enqueue_generation, read the way the job will be built.

    LAUNCH-FLOOR FIX (2026-12-20, seen live 02:17): the launch look-ahead read ONLY action["params"]["frames"]
    with a bare int(), so a video job whose fields sat on the action itself (the model often writes them there;
    the job builder moves them later), carried a count like "73 frames", or gave only seconds, was sized as an
    IMAGE job and the 2K image bump was used. Reads params first, then the action, then aliases, then
    seconds x fps, then the plan's build_workflow step; a job with an auto first frame or fps on a video
    checkpoint counts as a video even with no frame count (73 = 3 s at 24 fps). `how` names the source for the log."""
    p = action.get("params") if isinstance(action.get("params"), dict) else {}
    def pick(*keys: str) -> Any:
        for src in (p, action):
            for k in keys:
                if src.get(k) not in (None, "", 0, "0"):
                    return src.get(k)
        return None
    w, h = _lenient_int(pick("width")), _lenient_int(pick("height"))
    if (w <= 0 or h <= 0):
        m = re.match(r"^\s*(\d+)\s*[xX]\s*(\d+)\s*$", str(pick("resolution", "size") or ""))
        if m:
            w, h = int(m.group(1)), int(m.group(2))
    # Image-only stacks (no video checkpoint/diffusion_model/unet) must never inherit video frames from
    # another step in a mixed still+video plan.
    if models:
        try:
            from backend.recipe_library import _detect_video_family
            _m_names = [str(m.get("filename") or "") for m in models
                        if str(m.get("type") or "").lower() in ("checkpoints", "diffusion_models", "unet")]
            if not (_m_names and _detect_video_family(_m_names)):
                return w, h, 0, ""
        except Exception:
            pass
    fr = _lenient_int(pick("frames"))
    how = "params.frames" if _lenient_int(p.get("frames")) > 0 else "action.frames"
    if fr <= 0:
        fr = _lenient_int(pick("num_frames", "length", "video_frames", "frame_count"))
        how = "a frame-count alias"
    # fps may live on the job or on the plan's build_workflow step
    fps = _lenient_int(pick("fps"))
    bw: dict[str, Any] = {}
    for st in plan_actions:
        if isinstance(st, dict) and str(st.get("type") or "") == "build_workflow":
            bw = st
            break
    if fps <= 0:
        fps = _lenient_int((bw.get("params") or {}).get("fps") if isinstance(bw.get("params"), dict) else None) or _lenient_int(bw.get("fps")) or 24
    if fr <= 0:
        sec = pick("seconds", "duration_seconds", "duration_s", "duration")
        try:
            secf = float(re.search(r"\d+(?:\.\d+)?", str(sec)).group(0)) if sec not in (None, "") else 0.0
        except Exception:
            secf = 0.0
        if secf > 0:
            fr = int(round(secf * fps))
            how = f"seconds x fps ({secf:g} s x {fps})"
    if fr <= 0:
        fr = _lenient_int(bw.get("frames")) or _lenient_int((bw.get("params") or {}).get("frames") if isinstance(bw.get("params"), dict) else None)
        how = "the plan's build_workflow step"
    if fr <= 0:
        try:
            from backend.recipe_library import _detect_video_family
            _names = [str(m.get("filename") or "") for m in models
                      if str(m.get("type") or "").lower() in ("checkpoints", "diffusion_models", "unet")]
            _fam = _detect_video_family(_names) if _names else ""
        except Exception:
            _fam = ""
        _aff = pick("auto_first_frame")
        if _fam and (_aff or pick("fps")):
            # No length given: assume the app's default of about 9 s, using this family's own fps
            # and frame grid from _VIDEO_FAMILY_DEFAULTS (H3 17k+5 -> 209 frames, Wan 4k+1 -> 145).
            try:
                from backend.recipe_library import _VIDEO_FAMILY_DEFAULTS as _VFD
                _fd = _VFD.get(_fam) or {}
            except Exception:
                _fd = {}
            _ffps = int(_fd.get("fps") or fps or 24)
            _blk = int(_fd.get("frame_block") or 0)
            _off = int(_fd.get("frame_offset") or 0)
            _target = int(round(9.0 * _ffps))
            if _blk > 0:
                fr = max(1, int(round((_target - _off) / _blk))) * _blk + _off
            else:
                fr = _target
            how = (f"a {_fam} video checkpoint with fps/auto_first_frame but no frame count "
                   f"(assumed {fr} frames = {fr / _ffps:.1f} s at {_ffps} fps, the app's default of about 9 s)")
    if fr <= 0:
        how = ""
    return w, h, fr, how


def _min_vram_for_job_sets(
    job_sets: list[list[dict[str, Any]]],
    resolutions: list[tuple[int, int] | None] | None = None,
    frames_list: list[int | None] | None = None,
) -> float:
    """Per-job VRAM floor (user mandate 2026-09-21): the generation queue runs
    jobs ONE AT A TIME, so the GPU only ever needs to hold the LARGEST SINGLE
    job's concurrent load — NOT the sum of every queued model (seen live
    2026-09-21 11:47: a 3-image plan summed 3 diffusion models -> 72 GB floor
    -> 96 GB+ machines, while each image only needs ~22 GB). Since 2026-11-23
    this delegates to the authoritative _vram_floor_for_set, so a video job's
    FRAME COUNT enters the floor exactly like the deploy ladder (a 360-frame
    1080p clip demands an 80 GB card, not the 24 GB the old formula allowed).
    Returns the max floor over the job sets (0 when nothing concrete is known)."""
    from backend.runpod_manager import _vram_floor_for_set
    _res = resolutions or []
    _fr = frames_list or []
    floors = [
        _vram_floor_for_set(
            s,
            resolution=(_res[i] if i < len(_res) else None),
            frames=(_fr[i] if i < len(_fr) else None),
        )
        for i, s in enumerate(job_sets) if s
    ]
    floors = [f[0] for f in floors if f and f[0] > 0]
    return max(floors) if floors else 0.0


async def _broadcast_model_queue() -> None:
    """Tell every connected dashboard what the agent's server-side model queue
    currently contains, so the Pod Control panel can mirror it. The agent's
    add_model / use_recipe / clear_models mutate runpod_manager.state directly —
    the frontend's DOM rows are a separate list that never saw them (seen live
    2026-08-29: the agent queued 5+ models that never appeared in the panel)."""
    try:
        from backend.runpod_manager import runpod_manager
        queued = [_sanitize(dict(m)) for m in (runpod_manager.state.queued_models or [])]
    except Exception as exc:
        logger.warning("[AgentLoop] Could not read the model queue for broadcast: %s", exc)
        return
    try:
        await _broadcast({
            "type": "agent_model_queue",
            "data": {"models": queued},
        })
    except Exception as exc:
        logger.warning("[AgentLoop] Could not broadcast the model queue: %s", exc)


_MODEL_URL_CHECK_CACHE: dict[tuple[str, str], dict[str, Any]] = {}
_MODEL_URL_CHECK_LIMIT = 6


async def _preverify_model_urls(actions: list[dict[str, Any]]) -> None:
    """Check every add_model link in a set of actions AT THE SAME TIME.

    ADD_MODEL SPEED (user request 2026-11-30): each add_model step used to wait
    for its OWN link check (about one second each), so a 12-model plan spent
    about 14 seconds just waiting. One concurrent pass over the URLs (at most
    _MODEL_URL_CHECK_LIMIT at a time) costs roughly one check's worth of time;
    each step then reuses the stored result instead of checking again.
    """
    from backend.url_repair import is_allowed_model_host, verify_download_url

    pending: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for act in actions or []:
        if not isinstance(act, dict):
            continue
        if str(act.get("type") or "") != "add_model":
            continue
        url = str(act.get("url") or "").strip()
        if not url.startswith(("http://", "https://")) or not is_allowed_model_host(url):
            continue
        key = (url, str(act.get("model_type") or act.get("type") or "").strip().lower())
        if key not in seen:
            seen.add(key)
            pending.append(key)
    _MODEL_URL_CHECK_CACHE.clear()
    if not pending:
        return
    sem = asyncio.Semaphore(_MODEL_URL_CHECK_LIMIT)

    async def _one(key: tuple[str, str]) -> tuple[tuple[str, str], dict[str, Any]]:
        url, mtype = key
        async with sem:
            try:
                return key, await verify_download_url(url, mtype)
            except Exception as exc:
                return key, {"ok": True, "status": 0, "size_mb": 0,
                             "detail": f"check failed ({exc}) - treated as alive"}

    started = time.monotonic()
    results = await asyncio.gather(*(_one(k) for k in pending))
    for key, result in results:
        _MODEL_URL_CHECK_CACHE[key] = result
    dead = sum(1 for _, result in results if not result.get("ok"))
    logger.info(
        "[AgentLoop] Parallel model check: %d link(s) checked at once (limit %d) in %.2fs - %d dead, %d alive; the add_model steps reuse these results.",
        len(pending), _MODEL_URL_CHECK_LIMIT, time.monotonic() - started, dead, len(pending) - dead,
    )


# ------------------------------------------------------------------ AI-controlled early pod start
# (user request 2026-12-13). For a normal image request with no pod running, the AI
# asks the app (the start_pod fetcher) to start the GPU race in its FIRST reply, so
# the ~70 s boot overlaps the AI's design rounds. The app NEVER starts a pod on its
# own. If the AI's turn then ends without a generation plan, the early pod is
# terminated again (see early_pod_turn_end).

def _new_early_pod() -> dict[str, Any]:
    return {
        "active": False, "started_ts": 0.0, "pod_id": "", "run_id": "",
        # BACKGROUND LAUNCH (user request 2026-12-13): the launch runs as a task so the
        # AI's next round never waits for it. "task" is the handle; "doomed" is set when
        # the AI's turn ended without a generation plan while the race was still in
        # flight (the task then terminates the pod the moment it lands); "failed" holds
        # the reason when the early launch did not produce a pod.
        "task": None, "doomed": False, "doom_reason": "", "failed": "",
        # EARLY VIDEO START (user decision 2026-12-20): the kind of the last early start
        # (video, draft), reused by the Retry button; "per_job" is the sizing hint the
        # launch step turns into per-job model sets / canvases / frame counts.
        "last_kind": None, "per_job": None,
    }

# No length given for an early video pod start -> size the GPU for this many seconds (user decision 2026-12-22,
# adjust after testing). The frame count follows the model family's fps and frame grid.
_EARLY_VIDEO_DEFAULT_SECONDS = 5
_H3_EARLY_FILES = (
    "minimax_h3_fl2va_pruned_fp8_scaled.safetensors",
    # Same text encoder the AI's video route queues (context_fetchers.py video route:
    # nvfp4_awq is the default; int8_convrot is only the optional higher-quality pick).
    "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
    "minimax_h3_video_vae_fp16.safetensors",
    "minimax_h3_audio_vae_fp32.safetensors",
)
_H3_DRAFT_LORA = "minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors"


def _h3_early_model_set(draft: bool) -> tuple[list[dict[str, Any]], list[str]]:
    """The MiniMax H3 default model set for an early video pod start, from the model
    library (real URLs and sizes). Returns (models, missing filenames)."""
    from backend.recipe_library import load_library
    lib = load_library().get("models") or {}
    names = list(_H3_EARLY_FILES) + ([_H3_DRAFT_LORA] if draft else [])
    out: list[dict[str, Any]] = []
    missing: list[str] = []
    for fn in names:
        rec = lib.get(fn) or {}
        url = str(rec.get("url") or "").strip()
        if not url:
            missing.append(fn)
            continue
        out.append({"type": str(rec.get("type") or "checkpoints"), "url": url, "filename": fn,
                    "size_mb": float(rec.get("size_mb") or 0)})
    try:
        from backend.speed_switches import swap_h3_vae_in_models
        out = swap_h3_vae_in_models(out, "early H3 start")
    except Exception as _sw_exc:
        logger.warning("[AgentLoop] int8 VAE swap skipped for the early H3 set (%s).", _sw_exc)
    return out, missing


def _job_model_stack(action: dict[str, Any], queued: list[dict[str, Any]] | None, log: bool = True) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """(params, models) for one enqueue_generation step: its own model list, or the default image stack / video default
    set it names (+ add_models - remove_models), or, when it names nothing, the `queued` set. The ONE place this is
    decided: the enqueue and the plan card both use it. log=False is the plan card's quiet, display-only read."""
    _info = logger.info if log else logger.debug
    _action_params = action.get("params") if isinstance(action.get("params"), dict) else {}
    _raw_models = action.get("models") or _action_params.get("models")
    # ACCEPT THE FLAG IN EITHER PLACE (seen live 2026-11-29 20:37): the model
    # wrote "use_default_models": true INSIDE "params" instead of at the
    # action top level, so the job looked empty and was refused. The queue
    # was already seeded correctly; this check must find the flag anywhere.
    _uses_default = (
        bool(action.get("use_default_models"))
        or bool(_action_params.get("use_default_models"))
        or (isinstance(_raw_models, str) and _raw_models.strip().lower() in ("__default__", "default", "@default"))
    )
    # VIDEO DEFAULT SET (user decision 2026-12-22): the job names only its model choice; the app resolves the saved
    # video set for that choice (+ add_models - remove_models for THIS job only; the saved set is never changed).
    _uses_video_default = bool(action.get("use_video_default_models")) or bool(_action_params.get("use_video_default_models"))
    _video_choice = ""
    if _uses_video_default:
        from backend.video_default_models import normalise_choice as _vd_choice, DEFAULT_VIDEO_CHOICE as _vd_dflt
        _raw_choice = action.get("model_choice") or _action_params.get("model_choice") or ""
        _video_choice = _vd_choice(str(_raw_choice)) or _vd_dflt
        if not _vd_choice(str(_raw_choice)) and log:
            logger.warning("[AgentLoop] enqueue_generation use_video_default_models: model_choice '%s' is missing or unknown - using the default video model '%s'.", _raw_choice, _vd_dflt)
        _uses_default = False
    if isinstance(_raw_models, str) and not _uses_default and not _uses_video_default:
        raise RuntimeError(
            f"enqueue_generation 'models' was the string '{_raw_models[:40]}' — use the sentinel "
            "'__DEFAULT__' / use_default_models for the standing stack, or a real list of model objects."
        )
    if isinstance(_raw_models, (list, tuple)):
        models = [dict(m) for m in _raw_models if isinstance(m, dict)]
        from backend.runpod_manager import _normalise_model_types
        _normalise_model_types(models)
    else:
        models = []
    params = dict(action.get("params") or {})
    params.pop("use_default_models", None)
    params.pop("use_video_default_models", None)
    if _uses_video_default:
        params.pop("model_choice", None)
    if isinstance(params.get("models"), str):
        params.pop("models", None)
    # DEFAULT MODEL STACK (user decision 2026-11-30): resolve the sentinel
    # HERE so the job carries the COMPLETE set (the queue worker rebuilds a
    # job from its own models alone). Additions are never dropped; a
    # duplicate filename keeps the added strength; removals are honored.
    if _uses_default:
        from backend.default_models import resolve as _resolve_defaults
        _add = [dict(m) for m in (action.get("add_models") or []) if isinstance(m, dict)]
        _remove = [str(x) for x in (action.get("remove_models") or []) if str(x).strip()]
        models, _default_notes = _resolve_defaults(
            add_models=_add,
            remove_models=_remove,
            strengths=dict(action.get("lora_strengths") or {}),
        )
        _info(
            "[AgentLoop] enqueue_generation used the DEFAULT MODEL STACK + %d added - %d removed = %d model(s).",
            len(_add), len(_remove), len(models),
        )
        for _note in (_default_notes if log else []):
            logger.warning("[AgentLoop] enqueue_generation default stack: %s", _note)
        _resolved_strengths = {
            str(m.get("filename")): m.get("strength")
            for m in models
            if str(m.get("type") or "") == "loras" and m.get("strength") is not None
        }
        if _resolved_strengths:
            _ls = dict(params.get("lora_strengths") or {})
            for _fn, _st in _resolved_strengths.items():
                _ls.setdefault(_fn, _st)
            params["lora_strengths"] = _ls
    if _uses_video_default:
        from backend.video_default_models import resolve as _resolve_video_defaults
        _add = [dict(m) for m in (action.get("add_models") or []) if isinstance(m, dict)]
        _remove = [str(x) for x in (action.get("remove_models") or []) if str(x).strip()]
        models, _vnotes = _resolve_video_defaults(
            _video_choice, add_models=_add, remove_models=_remove, strengths=dict(action.get("lora_strengths") or {}),
        )
        _info(
            "[AgentLoop] enqueue_generation used the VIDEO DEFAULT SET '%s' + %d added - %d removed = %d model(s): %s",
            _video_choice, len(_add), len(_remove), len(models), ", ".join(str(m.get("filename") or "") for m in models),
        )
        for _note in (_vnotes if log else []):
            logger.warning("[AgentLoop] enqueue_generation video default set: %s", _note)
        _vstr = {str(m.get("filename")): m.get("strength") for m in models
                 if str(m.get("type") or "") == "loras" and m.get("strength") is not None}
        if _vstr:
            _ls = dict(params.get("lora_strengths") or {})
            for _fn, _st in _vstr.items():
                _ls.setdefault(_fn, _st)
            params["lora_strengths"] = _ls
    if not models and not action.get("recipe_id"):
        # ROBUST FALLBACK (seen live 2026-11-29 20:37): after a
        # use_default_models step the model may emit a bare
        # enqueue_generation that names no models at all. The queue already
        # holds the exact resolved set that build_workflow used (default
        # stack + any add_model extras), so copy it onto the job. The job
        # stays self-contained and the graph always matches the queue.
        _queued_fallback = [dict(m) for m in (queued or []) if isinstance(m, dict)]
        if _queued_fallback:
            models = _queued_fallback
            _info(
                "[AgentLoop] enqueue_generation named no models — copied the %d queued model(s) onto the job (the exact set build_workflow used).",
                len(models),
            )
    return params, models


_MODEL_KINDS = {
    "checkpoints": "checkpoint", "models": "checkpoint", "diffusion_models": "diffusion", "unet": "diffusion",
    "text_encoders": "text_encoder", "clip": "text_encoder", "vae": "vae", "loras": "lora", "lora": "lora",
    "controlnet": "controlnet", "model_patches": "controlnet", "upscale_models": "upscaler",
}


def resolve_plan_models(plan: list[Any]) -> list[list[dict[str, Any]] | None]:
    """DISPLAY ONLY (plan card): for each plan step, the models its generation job will carry, or None (not a
    generation step, or it could not be worked out). Replays the plan's model-queue steps on a COPY of the queue and
    reuses the enqueue's own resolvers. Changes nothing: not the plan, not the pod queue, needs no pod."""
    from backend.runpod_manager import runpod_manager, _normalise_model_types
    from backend.generation_queue import augment_job_models

    plan = json.loads(json.dumps(plan or []))
    queue: list[dict[str, Any]] | None = [dict(m) for m in (runpod_manager.state.queued_models or []) if isinstance(m, dict)]
    batch_strengths: dict[str, Any] = {}
    out: list[list[dict[str, Any]] | None] = []

    def _base(name: Any) -> str:
        return str(name or "").replace("\\", "/").split("/")[-1]

    for number, step in enumerate(plan, start=1):
        out.append(None)
        action = step.get("action") if isinstance(step, dict) else None
        if not isinstance(action, dict):
            continue
        kind = str(action.get("type") or "")
        try:
            if kind == "clear_models":
                queue = []
            elif kind == "add_model" and queue is not None:
                url = str(action.get("url") or "").strip()
                name = str(action.get("filename") or "").strip() or url.split("?")[0].rsplit("/", 1)[-1]
                if name and not any(str(m.get("filename") or "") == name for m in queue):
                    queue.append({"filename": name, "type": action.get("model_type") or "", "url": url,
                                  "strength": action.get("strength")})
            elif kind in ("use_default_models", "use_video_default_models"):
                flag = "use_default_models" if kind == "use_default_models" else "use_video_default_models"
                queue = None  # unknown until the set resolves
                queue = _job_model_stack({**action, flag: True, "params": {}}, [], log=False)[1]
                batch_strengths.update({str(m.get("filename")): m.get("strength") for m in queue
                                        if kind == "use_default_models" and m.get("strength") is not None})
            elif kind == "build_workflow":
                own = (action.get("params") or {}).get("lora_strengths")
                if isinstance(own, dict):
                    batch_strengths.update(own)
            elif kind in ("enqueue_generation", "generate"):
                params, models = _job_model_stack(action, queue, log=False)
                if not models:
                    continue
                _normalise_model_types(models)
                for key in ("frames", "auto_first_frame"):  # the enqueue moves these from the action into params
                    if params.get(key) in (None, "") and action.get(key) not in (None, ""):
                        params[key] = action.get(key)
                if not _lenient_int(params.get("frames")):
                    _w, _h, frames, how = _plan_job_video_fields(action, [], [])
                    if frames > 0 and "seconds" in how:
                        params["frames"] = frames
                if _lenient_int(params.get("frames")) > 81:
                    from backend.video_segments import add_svi_models_for_job
                    add_svi_models_for_job(models, _lenient_int(params.get("frames")),
                                           _lenient_int(params.get("_video_segment_frames")) or 81, where="plan card")
                models = augment_job_models(
                    models, params,
                    reference_image=str(action.get("reference_image") or ""),
                    face_reference=str(action.get("face_reference") or ""),
                    control_reference=str(action.get("control_reference") or ""),
                    face_identities=action.get("face_identities"), log=False)
                strengths = params.get("lora_strengths") or batch_strengths
                strengths = {_base(k): v for k, v in strengths.items()} if isinstance(strengths, dict) else {}
                shown: list[dict[str, Any]] = []
                for m in models:
                    mtype = str(m.get("type") or "").lower()
                    name = str(m.get("filename") or "").strip() or str(m.get("url") or "").split("?")[0].rsplit("/", 1)[-1]
                    strength = None
                    if _MODEL_KINDS.get(mtype) == "lora":
                        strength = strengths.get(_base(name), m.get("strength"))
                        try:
                            strength = None if strength is None else float(strength)
                        except (TypeError, ValueError):
                            strength = None
                    shown.append({"name": name, "kind": _MODEL_KINDS.get(mtype, "other"), "strength": strength})
                out[-1] = shown
        except Exception as exc:
            logger.warning("[AgentLoop] Plan card: could not work out the models for plan step %d (%s): %s - the card shows only what the step itself names.", number, kind, exc)
    return out


def _video_default_job_set(action: dict[str, Any]) -> list[dict[str, Any]]:
    """The resolved VIDEO default set for a job step that says use_video_default_models (saved set for its model choice
    + add_models - remove_models), or [] when the step does not use it or the set cannot be resolved. Read-only, used
    for GPU sizing only; the real resolution (with logging) happens in enqueue_generation."""
    try:
        _p = action.get("params") if isinstance(action.get("params"), dict) else {}
        if not (action.get("use_video_default_models") or _p.get("use_video_default_models")):
            return []
        from backend.video_default_models import normalise_choice, resolve, DEFAULT_VIDEO_CHOICE
        choice = normalise_choice(str(action.get("model_choice") or _p.get("model_choice") or "")) or DEFAULT_VIDEO_CHOICE
        models, _n = resolve(choice, add_models=[dict(m) for m in (action.get("add_models") or []) if isinstance(m, dict)],
                             remove_models=[str(x) for x in (action.get("remove_models") or []) if str(x).strip()])
        return [dict(m) for m in models]
    except Exception as exc:
        logger.warning("[AgentLoop] Could not resolve the video default set for sizing (%s) - sizing from the other model sources.", exc)
        return []


def _image_default_job_set(action: dict) -> list[dict[str, Any]]:
    """The standing IMAGE default stack for an enqueue step that says use_default_models, resolved EXACTLY like
    enqueue_generation resolves it (default stack + add_models - remove_models). Sizing must not read the pod queue
    for this: a plan that also applies a video default set REPLACES the queue with the video files, which sized the
    opening stills for the video models (T3a 2026-12-23: a 78 GB floor). [] when it cannot be resolved."""
    try:
        from backend.default_models import resolve as _resolve_defaults
        _add = [dict(m) for m in (action.get("add_models") or []) if isinstance(m, dict)]
        _remove = [str(x) for x in (action.get("remove_models") or []) if str(x).strip()]
        models, _n = _resolve_defaults(add_models=_add, remove_models=_remove, strengths=dict(action.get("lora_strengths") or {}))
        return [dict(m) for m in models]
    except Exception as exc:
        logger.warning("[AgentLoop] Could not resolve the image default stack for sizing (%s) - sizing from the queue instead.", exc)
        return []


def _ensure_plan_launches_pod(plan: list) -> tuple[list, list[str]]:
    """Safety guard: if a plan queues ComfyUI generation jobs without a launch_pod
    step or without the top-level default model-queuing steps referenced by its jobs,
    insert them before the first generation step (or before launch_pod for models).
    """
    if not isinstance(plan, list) or not plan:
        return plan, []

    first_gen_idx: int | None = None
    for idx, step in enumerate(plan):
        act = (step or {}).get("action") if isinstance(step, dict) else None
        if isinstance(act, dict) and act.get("type") in ("enqueue_generation", "generate"):
            first_gen_idx = idx
            break

    if first_gen_idx is None:
        return plan, []

    launch_pod_idx: int | None = None
    has_use_default = False
    existing_video_choices: set[str] = set()

    for idx in range(first_gen_idx):
        step = plan[idx]
        act = (step or {}).get("action") if isinstance(step, dict) else None
        if not isinstance(act, dict):
            continue
        atype = act.get("type")
        if atype == "launch_pod" and launch_pod_idx is None:
            launch_pod_idx = idx
        elif atype == "use_default_models":
            has_use_default = True
        elif atype == "use_video_default_models":
            mc = str(act.get("model_choice") or "").strip() or "minimax"
            existing_video_choices.add(mc.lower())

    missing_model_steps: list[dict] = []
    injected_descriptions: list[str] = []
    need_image_default = False
    needed_video_choices: list[str] = []
    seen_video_choices: set[str] = set()

    for step in plan:
        act = (step or {}).get("action") if isinstance(step, dict) else None
        if not isinstance(act, dict) or act.get("type") not in ("enqueue_generation", "generate"):
            continue
        params = act.get("params") if isinstance(act.get("params"), dict) else {}
        if (act.get("use_default_models") or params.get("use_default_models")) and not has_use_default:
            need_image_default = True
        if act.get("use_video_default_models") or params.get("use_video_default_models"):
            mc = str(act.get("model_choice") or params.get("model_choice") or "").strip() or "minimax"
            mc_low = mc.lower()
            if mc_low not in existing_video_choices and mc_low not in seen_video_choices:
                seen_video_choices.add(mc_low)
                needed_video_choices.append(mc)

    if need_image_default:
        missing_model_steps.append({"step": 0, "action": {"type": "use_default_models"}})
        injected_descriptions.append("use_default_models")

    for mc in needed_video_choices:
        missing_model_steps.append({"step": 0, "action": {"type": "use_video_default_models", "model_choice": mc}})
        injected_descriptions.append(f"use_video_default_models({mc})")

    if launch_pod_idx is None:
        to_insert = list(missing_model_steps) + [{"step": 0, "action": {"type": "launch_pod"}}]
        injected_descriptions.append("launch_pod")
        insert_at = first_gen_idx
    elif missing_model_steps:
        to_insert = list(missing_model_steps)
        insert_at = launch_pod_idx
    else:
        return plan, []

    new_plan = [dict(s) if isinstance(s, dict) else s for s in plan]
    new_plan[insert_at:insert_at] = to_insert
    for i, s in enumerate(new_plan, start=1):
        if isinstance(s, dict):
            s["step"] = i

    return new_plan, injected_descriptions


async def _plan_largest_floor_gb() -> tuple[float, str]:
    """Read-only: the VRAM floor (GB) of the LARGEST single enqueue job in the active run's
    plan, with a short description of which job. (0.0, "") when there is no plan."""
    from backend.runpod_manager import runpod_manager, _vram_floor_for_set, _normalise_model_types
    session = get_session(S.active_run_id) if S.active_run_id else None
    if not session or not session.plan:
        return 0.0, ""
    steps = [(st.get("action") or {}) for st in session.plan]
    best, desc = 0.0, ""
    for idx, _a in enumerate(steps):
        if str(_a.get("type") or "") != "enqueue_generation":
            continue
        _raw = _a.get("models")
        _uses_default = (
            bool(_a.get("use_default_models")) or bool((_a.get("params") or {}).get("use_default_models"))
            or (isinstance(_raw, str) and _raw.strip().lower() in ("__default__", "default", "@default"))
        )
        _s = [dict(m) for m in _raw if isinstance(m, dict)] if isinstance(_raw, (list, tuple)) else []
        _normalise_model_types(_s)
        if not _s and _video_default_job_set(_a):
            _s = _video_default_job_set(_a)
        if not _s and _uses_default:
            _s = _image_default_job_set(_a) or [dict(m) for m in (runpod_manager.state.queued_models or []) if isinstance(m, dict)]
        if not _s:
            continue
        _w, _h, _fr, _how = _plan_job_video_fields(_a, steps, _s)
        _p = _a.get("params") if isinstance(_a.get("params"), dict) else {}
        _fr_eff = int(_p.get("_video_segment_frames") or 0) or _fr
        await runpod_manager._resolve_floor_sizes([_s])
        if _fr > 0 and not int(_p.get("_video_segment_frames") or 0):
            # SAME PIECE SIZE AS THE LAUNCH FLOOR AND THE SEGMENTER (user decision 2026-12-21): a pod that can run
            # the clip in pieces is big enough; sizing the whole clip in one shot flagged a 48 GB pod as too small.
            try:
                from backend.video_segments import plan_segment_frames as _plan_seg_chk
                _seg_chk = int(_plan_seg_chk(_s, _w, _h, _fr) or 0)
                if _seg_chk > 0:
                    logger.info("[AgentLoop] Reuse size check: step %d video has %d frames; the segmenter will use %d-frame pieces, so the floor is sized for one piece.", idx + 1, _fr, _seg_chk)
                    _fr_eff = _seg_chk
            except Exception as _seg_chk_exc:
                logger.info("[AgentLoop] Reuse size check: piece planning skipped (%s) — sizing the whole %d-frame clip.", _seg_chk_exc, _fr)
        floor = _vram_floor_for_set(_s, (_w, _h) if _w > 0 and _h > 0 else None, _fr_eff if _fr_eff > 0 else None, _legacy_sum=True)[0]
        if floor > best:
            best = floor
            desc = f"step {idx + 1}: {'video, ' + str(_fr_eff) + ' frames at ' + str(_w) + 'x' + str(_h) if _fr_eff > 0 else 'image'}"
    return best, desc


def _early_task_in_flight() -> bool:
    """True while THIS chat session's background early launch has not finished."""
    t = S.early_pod.get("task")
    return t is not None and not t.done()


_NUMBER_WORDS: dict[str, int] = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12,
    "fifteen": 15, "twenty": 20, "couple": 2, "few": 3, "several": 4,
}


def _infer_queue_size_from_text(text: str) -> int:
    """Best-effort batch-size estimate from a user's chat prompt (e.g. 'Create 5 images' -> 5).

    Used only to score GPUs for the right batch size during an early pod launch
    before the plan's jobs have been added to the queue. Always returns >= 1.
    """
    msg = str(text or "").strip().lower()
    if not msg:
        return 1
    noun = r"(?:images?|pics?|pictures?|photos?|renders?|shots?|generations?|videos?|clips?|variations?|versions?|portraits?|scenes?|poses?)"
    m = re.search(rf"\b(\d{{1,2}})\s+(?:[a-z0-9-]+\s+){{0,3}}{noun}\b", msg)
    if m:
        return max(1, min(50, int(m.group(1))))
    m = re.search(r"\bbatch\s+(?:of\s+)?(\d{1,2})\b", msg)
    if m:
        return max(1, min(50, int(m.group(1))))
    word_pat = "|".join(_NUMBER_WORDS.keys())
    m = re.search(rf"\b({word_pat})\s+(?:[a-z0-9-]+\s+){{0,3}}{noun}\b", msg)
    if m:
        return max(1, min(50, _NUMBER_WORDS.get(m.group(1), 1)))
    return 1


def set_expected_queue_size(queue_size: int) -> None:
    """Update the expected batch size for the current chat turn / plan."""
    S.server_expected_queue_size = max(1, int(queue_size or 1))
    if S.server_expected_queue_size > 1:
        logger.info("[AgentLoop] Expected batch size set to %d job(s) for GPU ranking.", S.server_expected_queue_size)


def set_launch_prefs(user_gpu_id: str, use_baked_image: bool, strict_gpu: bool, expected_queue_size: int = 1) -> None:
    """Store the user's GPU dropdown / pre-built-image / strict-GPU choices.

    Normally these arrive with an agent run; an early pod start happens BEFORE any
    run, so the chat request carries them too. The AI can never change them."""
    S.server_user_gpu_id = str(user_gpu_id or "").strip()
    S.server_use_baked_image = bool(use_baked_image)
    S.server_strict_gpu = bool(strict_gpu)
    S.server_expected_queue_size = max(1, int(expected_queue_size or 1))
    logger.info(
        "[AgentLoop] Launch preferences received with the chat turn: GPU=%s, pre-built image %s, strict GPU %s, expected batch %d job(s).",
        S.server_user_gpu_id or "(auto — app picks)", "ON" if S.server_use_baked_image else "OFF",
        "ON" if S.server_strict_gpu else "OFF", S.server_expected_queue_size,
    )


def _pod_is_active() -> bool:
    """True when a pod is being created, starting or running (never launch a second)."""
    from backend.runpod_manager import runpod_manager
    st = runpod_manager.state
    if getattr(runpod_manager, "_creating", False):
        return True
    return bool(st.pod_id) and st.status not in ("offline", "idle", "error", "terminating")


def _early_pod_claimed_by_run(run_id: str) -> None:
    """A plan run reached its launch_pod step: the early pod now belongs to that run."""
    ep = S.early_pod          # this session's only; another session's early pod is not ours
    if ep.get("active"):
        logger.info("[AgentLoop] The early-started pod is now used by plan run %s — it will not be stopped by the turn-end rule.", run_id)
        ep["active"] = False
        ep["run_id"] = run_id


def _parse_gpu_label_vram(gpu_label: str | None, fallback_vram: float = 0.0) -> float:
    """Return VRAM in GB parsed from gpu_label if > 0, else fallback_vram."""
    if gpu_label:
        m = re.search(r"(\d+(?:\.\d+)?)\s*GB", str(gpu_label), re.IGNORECASE)
        if m:
            val = float(m.group(1))
            if val > 0:
                return val
    return float(fallback_vram or 0.0)


async def start_pod_early(video: bool | None = None, draft: bool = False, model_choice: str = "", seconds: float = 0.0, from_still: bool = False) -> str:
    """Begin the GPU race with the user's DEFAULT MODEL STACK IN THE BACKGROUND.

    Used by the start_pod fetcher and the Retry button. Returns IMMEDIATELY with a
    plain-English answer for the AI: begun in the background / already running or
    starting (no action) / refused and why. The launch itself (bootstrap script,
    URL checks, race) runs as a task (_EARLY_POD["task"]) through the same launch
    path as the agent's launch_pod step."""
    from backend.ai_engines import router as _ai_router
    _cfg = _ai_router.active_config()
    if ((_cfg.get("thinking") or {}).get("engine") or "") == "gemini_web":
        logger.info("[AgentLoop] start_pod_early skipped: active AI config uses gemini_web (no RunPod pod needed).")
        return "SKIPPED: active AI configuration uses Gemini Web (Nano Banana) — no RunPod pod is launched."
    from backend.runpod_manager import runpod_manager
    if _early_task_in_flight():
        logger.info("[AgentLoop] start_pod requested but the early race is already in flight — nothing to do.")
        return "NO ACTION: the pod start is already underway in the background. Do not start another; your plan's normal steps will reuse it."
    if _pod_is_active():
        st = runpod_manager.state
        runpod_manager.cancel_keep_warm("start_pod_early")
        runpod_manager.touch_activity()
        logger.info("[AgentLoop] start_pod requested but a pod is already %s — nothing to do.", st.status)
        _clip_note = ""
        if video:
            try:
                from backend.video_default_models import normalise_choice, DEFAULT_VIDEO_CHOICE, resolve as _resolve_video, canvas_for
                from backend.video_segments import max_uncut_clip_seconds
                _vc = normalise_choice(model_choice) or DEFAULT_VIDEO_CHOICE
                _h3_act, _ = _resolve_video(_vc)
                _aw, _ah = canvas_for(_vc, bool(draft) and _vc == "minimax")
                _vram = _parse_gpu_label_vram(st.gpu_label, float(getattr(st, "gpu_vram_gb", 0.0) or 0.0))
                _ms, _mf = max_uncut_clip_seconds(_h3_act, _vram, _aw, _ah)
                _lbl = st.gpu_label or f"{_vram:.0f} GB GPU"
                _clip_note = f" Selected GPU: {_lbl} ({_vram:.0f} GB VRAM) — max uncut single clip: {_ms}s ({_mf} frames)."
                logger.info("[AgentLoop] Active pod video capacity: %s", _clip_note.strip())
            except Exception as _ae:
                logger.info("[AgentLoop] Active pod max_uncut_clip_seconds skipped (%s).", _ae)
        return (f"NO ACTION: a pod is already {st.status}"
                + (f" ({st.gpu_label})" if st.gpu_label else "")
                + ". Do not start another; your plan's normal steps will reuse it." + _clip_note)
    # No room under the spending limit: say so now, not "started" followed by a failed background launch.
    from backend.runpod_manager import pod_managers
    _blocked = pod_managers.launch_block_reason(session_ctx.require()) or await pod_managers.spend_block_reason()
    # The spending read awaited: another call for this session may have started a pod meanwhile.
    if _early_task_in_flight() or _pod_is_active():
        return "NO ACTION: the pod start is already underway. Do not start another; your plan's normal steps will reuse it."
    if _blocked:
        logger.info("[AgentLoop] start_pod REFUSED for session %s: %s", session_ctx.current(), _blocked)
        return f"REFUSED: {_blocked} No pod was started."
    try:
        from backend.default_models import resolve as _resolve_defaults
        models, _notes = _resolve_defaults(add_models=[], remove_models=[], strengths={})
    except Exception as exc:
        logger.warning("[AgentLoop] start_pod REFUSED: the default model stack could not be resolved: %s", exc)
        return f"REFUSED: the default model stack could not be resolved ({exc}). No pod was started."
    if not models:
        logger.warning("[AgentLoop] start_pod REFUSED: the default model stack is empty.")
        return "REFUSED: the default model stack is empty, so there is nothing to boot with. No pod was started."
    # A Retry (video=None) repeats the kind of the last early start (video/draft or plain image).
    if video is None:
        _lk = S.early_pod.get("last_kind")
        if _lk:
            video, draft = bool(_lk[0]), bool(_lk[1])
            if len(_lk) > 3:
                model_choice, seconds = str(_lk[2] or ""), float(_lk[3] or 0.0)
            if len(_lk) > 4:
                from_still = bool(_lk[4])
        else:
            video, draft = False, False
    per_job: dict[str, Any] | None = None
    _vchoice = ""
    _vsecs = 0.0
    if video:
        # VIDEO DEFAULT SET (user decision 2026-12-22): the AI names only the model choice (+ draft, + length); the app
        # downloads that choice's saved set. Unknown or missing choice -> the default video model.
        from backend.video_default_models import (normalise_choice, DEFAULT_VIDEO_CHOICE, resolve as _resolve_video,
                                                  frames_for_seconds, canvas_for)
        _vchoice = normalise_choice(model_choice) or DEFAULT_VIDEO_CHOICE
        if model_choice and not normalise_choice(model_choice):
            logger.warning("[AgentLoop] Early VIDEO pod start: model choice '%s' is not known - using the default video model '%s'.", model_choice, DEFAULT_VIDEO_CHOICE)
        _vsecs = float(seconds or 0.0)
        if _vsecs <= 0:
            _vsecs = float(_EARLY_VIDEO_DEFAULT_SECONDS)
            logger.info("[AgentLoop] Early VIDEO pod start: no length given - sizing for the default %.0f seconds.", _vsecs)
        _draft_on = bool(draft) and _vchoice == "minimax"
        if draft and not _draft_on:
            logger.info("[AgentLoop] Early VIDEO pod start: draft mode only applies to MiniMax H3 - ignored for '%s'.", _vchoice)
        try:
            _h3, _vnotes = _resolve_video(_vchoice, add_models=([{"filename": _H3_DRAFT_LORA}] if _draft_on else []))
        except ValueError as exc:
            logger.warning("[AgentLoop] Early VIDEO pod start REFUSED: %s", exc)
            return f"REFUSED: {exc} No pod was started."
        for _n in _vnotes:
            logger.warning("[AgentLoop] Early VIDEO pod start (%s): %s", _vchoice, _n)
        if from_still and _vchoice == "wanh3":
            from backend.recipe_library import wanh3_still_swap_models
            _h3 = [dict(m) for m in _h3]
            if wanh3_still_swap_models(_h3):
                logger.info("[VideoDefaults] Early pod for WanH3 from a still: Wan I2V pair instead of T2V")
            else:
                logger.warning("[VideoDefaults] Early pod for WanH3 from a still: the video set is not a WanH3 set (files: %s) - kept as it is.",
                               ", ".join(str(m.get("filename") or "") for m in _h3))
        elif from_still:
            logger.info("[VideoDefaults] Early pod 'from a still' flag ignored: it only applies to the WanH3 Hybrid (model choice is '%s').", _vchoice)
        _w, _h = canvas_for(_vchoice, _draft_on)
        _frames = frames_for_seconds(_vchoice, _vsecs)
        _frames_eff = _frames
        try:
            from backend.video_segments import plan_segment_frames as _plan_seg_early
            _seg_e = int(_plan_seg_early([dict(m) for m in _h3], _w, _h, _frames) or 0)
            if 0 < _seg_e < _frames:
                logger.info("[AgentLoop] Early VIDEO pod start: %d frames will run in %d-frame pieces - sizing the GPU for ONE piece.", _frames, _seg_e)
                _frames_eff = _seg_e
                from backend.video_segments import add_svi_models_for_job as _add_svi_early
                _add_svi_early(_h3, _frames, _seg_e, where="early video start")
        except Exception as _seg_exc:
            logger.info("[AgentLoop] Early VIDEO pod start: piece planning skipped (%s) - sizing the whole %d-frame clip.", _seg_exc, _frames)
        from backend.runpod_manager import _vram_floor_for_set, _merge_model_sets
        _floor = _vram_floor_for_set([dict(m) for m in _h3], (_w, _h), _frames_eff, _legacy_sum=True)[0]
        per_job = {"sets": [[dict(m) for m in models], [dict(m) for m in _h3]],
                   "res": [None, (_w, _h)], "frames": [None, _frames_eff]}
        models = _merge_model_sets(models, _h3)
        logger.info("[AgentLoop] Early VIDEO pod start: model choice '%s'%s, %.1f s -> %d frames (sized for %d) at %dx%d -> VRAM floor %.1f GB; video files (%d): %s; boot set = image stack + video set (%d model(s)).",
                    _vchoice, " (draft, 4-step turbo LoRA)" if _draft_on else "", _vsecs, _frames, _frames_eff, _w, _h, _floor,
                    len(_h3), ", ".join(str(m.get("filename") or "") for m in _h3), len(models))
    runpod_manager.state.queued_models = [dict(m) for m in models]
    S.early_pod.update({"active": True, "started_ts": time.time(), "pod_id": "", "run_id": "",
                       "doomed": False, "doom_reason": "", "failed": "",
                       "last_kind": (bool(video), bool(draft), _vchoice, _vsecs, bool(from_still)), "per_job": per_job})
    logger.info("[AgentLoop] start_pod: AI-requested early pod start with the %s stack (%d model(s)): %s — handing the launch to a BACKGROUND task, the AI does not wait for it.",
                f"default + {_vchoice} video" if video else "default", len(models), ", ".join(str(m.get("filename") or "") for m in models))
    S.early_pod["task"] = asyncio.create_task(_early_launch_task(models))
    _clip_note = ""
    if video:
        _vram_assigned = 0.0
        _gpu_lbl = ""
        _wait_t0 = time.monotonic()
        while time.monotonic() - _wait_t0 < 15.0:
            _st = runpod_manager.state
            _vram_assigned = float(getattr(_st, "gpu_vram_gb", 0.0) or 0.0)
            _gpu_lbl = str(getattr(_st, "gpu_label", "") or "")
            if _vram_assigned > 0 and _gpu_lbl:
                break
            if S.early_pod["task"].done():
                break
            await asyncio.sleep(0.5)
        try:
            from backend.video_segments import max_uncut_clip_seconds, target_card_vram_gb
            _vram_assigned = _parse_gpu_label_vram(_gpu_lbl, _vram_assigned)
            if _vram_assigned <= 0:
                _vram_assigned = target_card_vram_gb(_h3, _w, _h)
                _gpu_lbl = _gpu_lbl or f"~{_vram_assigned:.0f} GB GPU (pending)"
            _ms, _mf = max_uncut_clip_seconds(_h3, _vram_assigned, _w, _h)
            _clip_note = f" Selected GPU: {_gpu_lbl} ({_vram_assigned:.0f} GB VRAM) — max uncut single clip: {_ms}s ({_mf} frames)."
            logger.info("[AgentLoop] Early video pod capacity: %s", _clip_note.strip())
        except Exception as _ce:
            logger.info("[AgentLoop] Early video pod max_uncut_clip_seconds skipped (%s).", _ce)
    return (f"STARTED IN THE BACKGROUND: the pod start was begun with the {('default image stack plus the ' + _vchoice + ' video default set') if video else 'default model stack'} ({len(models)} model(s)). "
            f"The GPU race runs while you design; do not wait for it and do not call {'start_pod_video' if video else 'start_pod'} again.{_clip_note}")


_EARLY_PARK_WINDOW_S = 180.0  # user-set (2026-12-21): an unused early pod gets 3 min to be ready, then it is parked, else terminated


async def _early_pod_release(reason: str) -> None:
    """Release an early-started pod that no plan uses. Parking ON: let it finish booting in the
    background and park it if ComfyUI is ready within 3 minutes, else terminate it. Parking OFF (or the
    pod cannot be parked): terminate now. Never raises and never blocks the chat."""
    from backend.runpod_manager import runpod_manager
    st = runpod_manager.state
    pid = str(st.pod_id or "")
    if not (bool(getattr(runpod_manager, "park_enabled", False)) and pid and st.parkable
            and st.provider == "runpod_pod" and not getattr(runpod_manager, "_is_training_pod", False)):
        logger.warning("[PodManager] Terminating the early-started pod %s: %s (park_enabled=%s, parkable=%s, provider=%s).",
                       pid or "(none)", reason, getattr(runpod_manager, "park_enabled", False), st.parkable, st.provider)
        try:
            await runpod_manager.terminate_pod(reason="early-started pod: the AI's turn ended without a generation plan")
        except Exception as exc:
            logger.error("[PodManager] Could not terminate the early-started pod %s: %s - terminate it from the Pod panel.", pid, exc)
        return

    _purpose = str(getattr(runpod_manager, "_pod_purpose", "image") or "image")
    _gpu_lbl = str(st.gpu_label or st.gpu_id or "?")

    async def _bg() -> None:
        t0 = time.monotonic()
        runpod_manager._bg_boot_set(pid, gpu=_gpu_lbl, purpose=_purpose, kind="early", stage="booting", started_at=time.time(),
                                    limit_s=float(_EARLY_PARK_WINDOW_S), ended_at=None, result_text="Unused early pod finishing its boot")
        logger.info("[PodManager] Early-started pod %s is unused (%s) and parking is ON - letting it finish booting; it is parked if ComfyUI is ready within %.0f s, else terminated.",
                    pid, reason, _EARLY_PARK_WINDOW_S)
        try:
            ready = False
            while time.monotonic() - t0 < _EARLY_PARK_WINDOW_S:
                cur = runpod_manager.state
                if str(cur.pod_id or "") != pid or cur.status in ("offline", "idle", "terminating", "error"):
                    logger.info("[PodManager] Early-started pod %s is gone or ended (status=%s, current pod=%s) - nothing to park.", pid, cur.status, cur.pod_id or "(none)")
                    runpod_manager._bg_boot_set(pid, stage="deleted", result_text="Pod ended before it could be parked")
                    return
                try:
                    from backend.generation_queue import generation_queue
                    # Only this session's jobs can use this pod.
                    _sid = session_ctx.current()
                    if any(j.get("status") in ("pending", "preparing", "generating") and (j.get("session_id") or _sid) == _sid
                           for j in generation_queue.list_jobs()):
                        logger.info("[PodManager] Early-started pod %s: a job was queued meanwhile - keeping it for that job (no park/terminate).", pid)
                        runpod_manager._bg_boot_set(pid, stage="parked", result_text="Kept: a job was queued and is using it")
                        return
                except Exception:
                    pass
                if cur.status == "running" and cur.proxy_base_url:
                    try:
                        async with httpx.AsyncClient(timeout=5.0, headers=cur.auth_headers or None) as hc:
                            r = await hc.get(f"{cur.proxy_base_url}/api/system_stats")
                        if r.status_code == 200:
                            ready = True
                            break
                    except Exception:
                        pass
                await asyncio.sleep(3.0)
            if str(runpod_manager.state.pod_id or "") != pid:
                return
            if ready:
                logger.info("[PodManager] Early-started pod %s: ComfyUI ready after %.0f s (limit %.0f s) - parking it.", pid, time.monotonic() - t0, _EARLY_PARK_WINDOW_S)
                runpod_manager._bg_boot_set(pid, stage="parking", result_text=f"Ready after {time.monotonic() - t0:.0f} s - parking it")
                await runpod_manager.stop_pod_to_pool(reason="early-started pod unused (ready within 3 min)", setup_deadline=t0 + _EARLY_PARK_WINDOW_S)
                runpod_manager._bg_boot_set(pid, stage="parked", result_text=f"Parked and ready for {_purpose} jobs")
            else:
                logger.warning("[PodManager] Early-started pod %s: ComfyUI NOT ready after %.0f s (limit %.0f s) - terminating it.", pid, time.monotonic() - t0, _EARLY_PARK_WINDOW_S)
                await runpod_manager.terminate_pod(reason="early-started pod: not ready within 3 minutes and unused")
                runpod_manager._bg_boot_set(pid, stage="deleted", result_text=f"Not ready after {_EARLY_PARK_WINDOW_S:.0f} s - deleted")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error("[PodManager] Early-started pod %s park task failed (%s) - terminating it to guarantee $0 idle cost.", pid, exc)
            runpod_manager._bg_boot_set(pid, stage="deleted", result_text=f"Park failed ({str(exc)[:80]}) - deleted")
            try:
                await runpod_manager.terminate_pod(reason="early-started pod: park task failed")
            except Exception as exc2:
                logger.error("[PodManager] Could not terminate early-started pod %s: %s - terminate it from the Pod panel.", pid, exc2)

    asyncio.create_task(_bg())


async def _early_launch_task(models: list[dict[str, Any]]) -> None:
    """The background early launch (see start_pod_early). Never raises."""
    from backend.runpod_manager import runpod_manager
    t0 = time.monotonic()
    S.early_pod["launching"] = True
    try:
        await _execute_backend_action({"type": "launch_pod", "_early_per_job": S.early_pod.get("per_job")})
    except asyncio.CancelledError:
        # Never cancelled on purpose; if it happens anyway, stop every pod the race registered.
        logger.warning("[AgentLoop] The early launch task was CANCELLED after %.1f s — terminating any pod it registered.", time.monotonic() - t0)
        S.early_pod["active"] = False
        try:
            await asyncio.shield(runpod_manager.terminate_pod(reason="early-started pod: the launch task was cancelled"))
        except BaseException as exc:
            logger.error("[PodManager] Could not terminate after the early launch was cancelled: %s", exc)
        raise
    except Exception as exc:
        S.early_pod["active"] = False
        S.early_pod["failed"] = str(exc) or type(exc).__name__
        if str(exc).startswith("GPU race stopped by"):
            logger.warning("[AgentLoop] The early launch was stopped by the user (%s) after %.1f s — no pod started.", str(exc).replace("GPU race stopped by ", "", 1), time.monotonic() - t0)
        else:
            logger.warning("[AgentLoop] The early launch FAILED after %.1f s: %s — the plan's own launch_pod step will start a pod the normal way.", time.monotonic() - t0, exc)
        return
    finally:
        S.early_pod["launching"] = False
    st = runpod_manager.state
    S.early_pod["pod_id"] = str(st.pod_id or "")
    logger.info("[AgentLoop] The early launch finished in %.1f s: GPU won = %s, pod id = %s.",
                time.monotonic() - t0, st.gpu_label or st.gpu_id or "(unknown)", st.pod_id or "(none)")
    # No await between here and the end of the task: a turn-end that marks the
    # start "doomed" is either seen here or arrives after the task is done.
    if S.early_pod.get("doomed"):
        S.early_pod["active"] = False
        await _early_pod_release(str(S.early_pod.get("doom_reason") or "the AI's turn ended without a generation plan"))
        return
    # Track boot readiness like the manual Launch button does (boot lights, ready toast).
    try:
        import backend.main as _main
        est_seconds = 360
        for m in models:
            t = str(m.get("type") or "").lower()
            est_gb = 7.0 if t == "checkpoints" else 0.6 if t == "loras" else 0.5
            est_seconds += int(est_gb * 150)
        est_seconds = max(est_seconds, 900)

        async def _wait_ready() -> None:
            ready = await runpod_manager.wait_until_comfy_ready(
                timeout=float(est_seconds), on_boot=_main._relay_boot_stage, on_progress=_main._relay_boot_progress)
            await _main._relay_pod_ready(ready)

        _main.start_readiness(_wait_ready())    # this session's waiter; the task keeps the session
    except Exception as exc:
        logger.warning("[AgentLoop] start_pod: could not start the readiness waiter (the plan's generate step still waits for ComfyUI): %s", exc)


async def early_pod_turn_end(turn_started_ts: float, plan: Any, reason: str) -> None:
    """Called when an AI turn ends. Stops an early-started pod that no plan uses.

    A plan that contains a generation step keeps the pod (the plan's launch_pod
    step reuses it). Anything else — no plan, a plan without generation, a stream
    error, a user cancel, an exception — terminates it through the deliberate-stop
    path (the terminate timestamp is recorded, so no self-correct fires). If the
    background race is still in flight, the start is marked doomed and the launch
    task terminates the pod the moment it lands (the task is never cancelled, so no
    accepted pod can be left untracked)."""
    if not S.early_pod.get("active") or float(S.early_pod.get("started_ts") or 0.0) < turn_started_ts:
        return
    steps = plan if isinstance(plan, list) else []
    has_generation = any(
        str(((st or {}).get("action") or {}).get("type") or "") in ("enqueue_generation", "generate", "generate_training_set")
        for st in steps if isinstance(st, dict)
    )
    if has_generation:
        logger.info("[AgentLoop] The AI's turn ended with a generation plan (%d step(s)) — the early-started pod is kept for it.", len(steps))
        return
    # Keep an early-started active pod ready when a turn ends without a generation plan
    # (e.g. concept approval) so it stays up until it finishes at least one round of
    # generations. The existing inactivity timer and app-close failsafe remain untouched.
    logger.info(
        "[AgentLoop] The AI's turn ended without a generation plan (%s) — keeping the early-started pod ready until it finishes at least one round of generations.",
        reason,
    )
    return


async def _execute_backend_action(action: dict[str, Any]) -> str:
    """Execute ONE action server-side using the same code paths the endpoints
    use. Returns a human-readable result string. Raises on failure so the loop
    can self-correct."""
    # SAME BUG CLASS (fix 2026-10-02, seen live 23:33 run ag_f163b907641b): the
    # launch_pod face-swap check READS generation_queue, while the
    # enqueue_generation handler below IMPORTS it mid-function. A mid-function
    # import makes the name LOCAL to the WHOLE function, so the earlier READ
    # raised "cannot access local variable 'generation_queue' where it is not
    # associated with a value" and killed every launch_pod step. The import
    # lives HERE at the top of the function instead.
    action_type = str(action.get("type") or "")
    from backend.runpod_manager import runpod_manager
    from backend.generation_queue import generation_queue

    if action_type == "update_nano_banana_settings":
        from backend.nano_banana_settings import save_nano_banana_settings
        saved = save_nano_banana_settings(action)
        return json.dumps({
            "ok": True,
            "aspect_ratio": saved.get("aspect_ratio"),
            "resolution": saved.get("resolution"),
            "model_mode": saved.get("model_mode"),
            "thinking_level": saved.get("thinking_level"),
        })

    if action_type == "generate_nano_banana":
        from pathlib import Path
        from backend.nano_banana_browser import get_nano_banana_subagent
        from backend.nano_banana_settings import get_agy_cooldown, load_nano_banana_settings
        from backend.main import _start_warm_new_outputs, broadcast

        prompt = str(action.get("prompt") or "").strip()
        if not prompt:
            raise ValueError("generate_nano_banana requires a non-empty prompt")

        nb_defaults = load_nano_banana_settings()
        nb_backend = "webview2" if get_agy_cooldown().get("active") else "antigravity"
        ref_img = str(action.get("reference_image") or "").strip() or None
        aspect_ratio = str(action.get("aspect_ratio") or nb_defaults.get("aspect_ratio") or "1:1").strip()
        resolution = str(action.get("resolution") or nb_defaults.get("resolution") or "2K").strip()
        model_mode = str(action.get("model_mode") or nb_defaults.get("model_mode") or "").strip()
        thinking_level = str(action.get("thinking_level") or nb_defaults.get("thinking_level") or "").strip()
        user_request = str(action.get("user_request") or action.get("_user_request") or "").strip()
        batch_id = str(action.get("_nb_batch_id") or action.get("batch_id") or f"nb_batch_{int(time.time() * 1000)}")
        plan_index = int(action.get("_nb_plan_index") if action.get("_nb_plan_index") is not None else (action.get("plan_index") or 0))
        post_title = str(action.get("post_title") or "Nano Banana")
        job_name = str(action.get("job_name") or "Nano Banana")
        retry_count = int(action.get("retry_count") or 0)
        queue_job_id = str(action.get("_nb_queue_job_id") or "")
        logger.info("[FlashDiag] generate_nano_banana start: backend=%s job_id=%s", nb_backend, queue_job_id)

        loop = asyncio.get_running_loop()
        # The sub-agent's callbacks can come from threads that belong to no chat session.
        nb_ctx = contextvars.copy_context()
        done_ev = asyncio.Event()
        outcome: dict[str, Any] = {"ok": False, "error": "", "refused": False, "files": [], "detected_model": ""}
        deadline_ref = [time.monotonic() + 60.0]
        fallback_reset_done = False
        slot_reset_done = False
        last_sent: tuple[str, str, str] = ("", "", "")

        if queue_job_id:
            await generation_queue.update_external_job(
                queue_job_id,
                status="running",
                nb_backend=nb_backend,
            )

        def _on_status(ev: dict[str, Any]) -> None:
            jid = str(ev.get("job_id") or "")
            stage = str(ev.get("stage") or "")
            msg = str(ev.get("message") or "")
            conv_id = str(ev.get("conversation_id") or "")
            signed_in = ev.get("signed_in", True)
            ev_backend = str(ev.get("backend") or nb_backend)
            nonlocal fallback_reset_done, slot_reset_done, last_sent
            if (stage, msg, ev_backend) == last_sent:
                return
            last_sent = (stage, msg, ev_backend)
            if nb_backend == "antigravity" and ev_backend == "webview2" and not fallback_reset_done:
                fallback_reset_done = True
                deadline_ref[0] = time.monotonic() + 60.0
                logger.info("[NanoBanana] Fallback to WebView2 detected for %s — resetting 60s timeout.", jid or queue_job_id)
            _st_low = stage.strip().lower()
            if (
                ev_backend == "webview2"
                and not slot_reset_done
                and _st_low not in ("", "queued", "starting")
                and "waiting" not in _st_low
                and "slot" not in _st_low
            ):
                slot_reset_done = True
                deadline_ref[0] = time.monotonic() + 60.0
                logger.info("[NanoBanana] WebView2 slot acquired (%s) for %s — resetting 60s timeout.", stage, jid or queue_job_id)
            async def _push_status() -> None:
                if queue_job_id:
                    extra_fields: dict[str, Any] = {}
                    if ev_backend == "webview2":
                        extra_fields["status"] = "running"
                        extra_fields["error"] = ""
                    await generation_queue.update_external_job(
                        queue_job_id,
                        nb_job_id=jid,
                        nb_stage=stage,
                        nb_message=msg,
                        nb_backend=ev_backend,
                        nb_conversation_id=conv_id,
                        **extra_fields,
                    )
                await broadcast({
                    "type": "nano_banana_job_status",
                    "data": {
                        "source": "nano_banana",
                        "batch_id": batch_id,
                        "nb_batch_id": batch_id,
                        "plan_index": plan_index,
                        "nb_plan_index": plan_index,
                        "job_id": jid,
                        "conversation_id": conv_id,
                        "stage": stage,
                        "message": msg,
                        "prompt": prompt,
                        "user_request": user_request,
                        "aspect_ratio": aspect_ratio,
                        "resolution": resolution,
                        "model": model_mode,
                        "backend": ev_backend,
                        "retry_count": retry_count,
                        "signed_in": signed_in,
                    },
                })
            loop.call_soon_threadsafe(lambda: asyncio.create_task(_push_status()), context=nb_ctx.copy())

        async def _handle_done(ev: dict[str, Any]) -> None:
            saved_paths = [
                Path(p)
                for p in (ev.get("files") or ([ev["path"]] if ev.get("path") else ([ev["file"]] if ev.get("file") else [])))
                if p
            ]
            detected_model = str(ev.get("detected_model") or model_mode or "")
            ev_backend = str(ev.get("backend") or nb_backend)
            conv_id = str(ev.get("conversation_id") or "")
            outcome["ok"] = True
            outcome["files"] = [str(p) for p in saved_paths]
            outcome["detected_model"] = detected_model
            if queue_job_id:
                await generation_queue.update_external_job(
                    queue_job_id,
                    status="completed",
                    files=[str(p) for p in saved_paths],
                    nb_conversation_id=conv_id,
                    nb_backend=ev_backend,
                )
            if saved_paths:
                if queue_job_id:
                    nb_job_id = queue_job_id
                else:
                    nb_job = generation_queue.record_external_completed_job(
                        files=[str(p) for p in saved_paths],
                        prompt=prompt,
                        label=str(post_title or job_name or "Nano Banana"),
                    )
                    nb_job_id = nb_job["job_id"]
                _start_warm_new_outputs(saved_paths)
                first_path = saved_paths[0]
                rel_path = f"{first_path.parent.name}/{first_path.name}"
                await broadcast({
                    "type": "generation_done",
                    "data": {
                        "job_id": nb_job_id,
                        "source": "nano_banana",
                        "prompt_id": f"nano_banana_{int(time.time())}",
                        "files": [str(p) for p in saved_paths],
                        "relative_path": rel_path,
                        "filename": first_path.name,
                        "conversation_id": conv_id,
                        "nano_banana_meta": ev.get("nano_banana_meta") or {},
                        "post_title": post_title,
                        "job_name": job_name,
                        "batch_id": batch_id,
                        "nb_batch_id": batch_id,
                        "plan_index": plan_index,
                        "nb_plan_index": plan_index,
                        "prompt": prompt,
                        "user_request": user_request,
                        "aspect_ratio": aspect_ratio,
                        "resolution": resolution,
                        "model": detected_model,
                        "backend": ev_backend,
                        "retry_count": retry_count,
                    },
                })
            done_ev.set()

        def _on_image_done(ev: dict[str, Any]) -> None:
            loop.call_soon_threadsafe(lambda: asyncio.create_task(_handle_done(ev)), context=nb_ctx.copy())

        def _on_job_failed(ev: dict[str, Any]) -> None:
            err_msg = str(ev.get("error") or "Nano Banana job failed")
            refused = bool(ev.get("refused", False))
            jid = str(ev.get("job_id") or "")
            conv_id = str(ev.get("conversation_id") or "")
            ev_backend = str(ev.get("backend") or nb_backend)
            outcome["ok"] = False
            outcome["error"] = err_msg
            outcome["refused"] = refused
            async def _notify_fail() -> None:
                if queue_job_id:
                    await generation_queue.update_external_job(
                        queue_job_id,
                        status="failed",
                        error=err_msg,
                        nb_refused=refused,
                        nb_conversation_id=conv_id,
                        nb_backend=ev_backend,
                    )
                await broadcast({
                    "type": "nano_banana_job_failed",
                    "data": {
                        "source": "nano_banana",
                        "batch_id": batch_id,
                        "nb_batch_id": batch_id,
                        "plan_index": plan_index,
                        "nb_plan_index": plan_index,
                        "job_id": jid,
                        "conversation_id": conv_id,
                        "prompt": prompt,
                        "user_request": user_request,
                        "aspect_ratio": aspect_ratio,
                        "resolution": resolution,
                        "model": model_mode,
                        "backend": ev_backend,
                        "retry_count": retry_count,
                        "refused": refused,
                        "error": err_msg,
                    },
                })
                done_ev.set()
            loop.call_soon_threadsafe(lambda: asyncio.create_task(_notify_fail()), context=nb_ctx.copy())

        logger.info(
            "[NanoBanana] AgentLoop enqueuing generate_nano_banana (batch=%s, plan_index=%d, model=%s, has_ref=%s).",
            batch_id, plan_index, model_mode or "default", bool(ref_img),
        )
        _enq_kwargs: dict[str, Any] = {
            "prompt": prompt,
            "user_request": user_request,
            "aspect_ratio": aspect_ratio,
            "resolution": resolution,
            "model": model_mode,
            "reference_image": ref_img,
            "plan_index": plan_index,
        }
        _batch_size = int(action.get("_batch_size") or 1)
        if nb_backend == "antigravity" and _batch_size > 1:
            _enq_kwargs["batch_size"] = _batch_size
        if nb_backend == "webview2" and thinking_level:
            _enq_kwargs["thinking_level"] = thinking_level
        get_nano_banana_subagent().enqueue(
            **_enq_kwargs,
            batch_id=batch_id,
            post_title=post_title,
            job_name=job_name,
            on_status=_on_status,
            on_image_done=_on_image_done,
            on_job_failed=_on_job_failed,
        )
        while not done_ev.is_set():
            if (nb_backend == "webview2" or fallback_reset_done) and not slot_reset_done:
                try:
                    await asyncio.wait_for(done_ev.wait(), timeout=1.0)
                except asyncio.TimeoutError:
                    pass
                continue
            remaining = deadline_ref[0] - time.monotonic()
            if remaining <= 0:
                if queue_job_id:
                    await generation_queue.update_external_job(
                        queue_job_id,
                        status="failed",
                        error="Nano Banana timed out after 60s",
                        nb_backend="webview2" if fallback_reset_done else nb_backend,
                    )
                raise RuntimeError("Nano Banana timed out after 60s")
            try:
                await asyncio.wait_for(done_ev.wait(), timeout=min(remaining, 1.0))
            except asyncio.TimeoutError:
                pass
        if not outcome["ok"]:
            raise RuntimeError(outcome["error"] or "Nano Banana job failed")
        first_file = Path(outcome["files"][0]).name if outcome["files"] else ""
        return json.dumps({
            "ok": True,
            "filename": first_file,
            "path": outcome["files"][0] if outcome["files"] else "",
            "detected_model": outcome["detected_model"],
        })

    if action_type == "launch_pod":
        # EARLY RACE STILL IN FLIGHT (user request 2026-12-13): the AI's start_pod runs
        # in the background. Wait for that race instead of starting a second one; if it
        # FAILED, fall through to the normal launch below so the request still works.
        _early_t = S.early_pod.get("task")
        if _early_t is not None and not _early_t.done() and asyncio.current_task() is not _early_t:
            logger.info("[AgentLoop] launch_pod: waiting for the early race already in flight (started by the AI's start_pod) instead of starting a second one.")
            _w0 = time.monotonic()
            try:
                await asyncio.shield(_early_t)
            except Exception as _early_exc:
                logger.warning("[AgentLoop] launch_pod: the early race ended with an error (%s).", _early_exc)
            if str(S.early_pod.get("failed") or "").startswith("GPU race stopped by"):
                logger.warning("[AgentLoop] launch_pod: the early launch was stopped by the user (%s) after waiting %.1f s.", str(S.early_pod.get("failed")).replace("GPU race stopped by ", "", 1), time.monotonic() - _w0)
            elif S.early_pod.get("failed"):
                logger.warning("[AgentLoop] launch_pod: the early launch FAILED (%s) after waiting %.1f s — falling through to the normal launch.", S.early_pod.get("failed"), time.monotonic() - _w0)
            else:
                logger.info("[AgentLoop] launch_pod: the early race finished after waiting %.1f s — reusing its pod.", time.monotonic() - _w0)
        # REUSE A POD THAT IS ALREADY STARTING OR RUNNING (user request 2026-12-13):
        # when the AI asked the app to start the pod early (start_pod fetcher), or
        # any pod is already up, the plan's launch_pod step must NOT race a second
        # pod (double cost). Say so, send any extra queued models to that pod through
        # the live-download path, and continue the plan on the existing pod.
        # REUSE SIZE CHECK (user decision 2026-12-20): a running pod is reused only when it is big
        # enough for the plan's largest job. Too small -> release it through the normal end-of-session
        # path (parks it when the user's park setting is on, terminates otherwise; a pod already in
        # the parked pool is never touched) and race a new pod sized for the job.
        _chk = runpod_manager.state
        if _chk.pod_id and _chk.status in ("running", "starting") and not getattr(runpod_manager, "_creating", False):
            try:
                _need_gb, _need_desc = await _plan_largest_floor_gb()
                _have_gb = runpod_manager._infer_vram_gb(_chk.gpu_id, _chk.gpu_label)
            except Exception as _sz_exc:
                logger.warning("[AgentLoop] launch_pod: could not check the running pod's size (%s) — reusing it as before.", _sz_exc)
                _need_gb, _have_gb, _need_desc = 0.0, 0.0, ""
            _have_disk_gb = float(getattr(_chk, "disk_alloc_gb", 0.0) or 0.0)
            _need_disk_gb = 0.0
            try:
                _seen_disk_fns = set()
                _total_disk_mb = 0.0
                _disk_models = list(_chk.boot_models or []) + list(_chk.queued_models or [])
                try:
                    _pjs_sess = get_session(S.active_run_id) if S.active_run_id else None
                    if _pjs_sess and _pjs_sess.plan:
                        for _pjs_step in _pjs_sess.plan:
                            _pjs_a = _pjs_step.get("action") or {}
                            if str(_pjs_a.get("type") or "") != "enqueue_generation":
                                continue
                            _pjs_raw = _pjs_a.get("models")
                            _pjs_s = [dict(m) for m in _pjs_raw if isinstance(m, dict)] if isinstance(_pjs_raw, (list, tuple)) else []
                            if not _pjs_s and _video_default_job_set(_pjs_a):
                                _pjs_s = _video_default_job_set(_pjs_a)
                            if _pjs_s:
                                _pjs_w, _pjs_h, _pjs_fr, _ = _plan_job_video_fields(_pjs_a, [(_st.get("action") or {}) for _st in _pjs_sess.plan], _pjs_s)
                                if _pjs_fr > 0:
                                    from backend.video_segments import plan_segment_frames as _plan_seg_chk, add_svi_models_for_job as _add_svi_chk
                                    await runpod_manager._resolve_floor_sizes([_pjs_s])
                                    _pjs_seg = _plan_seg_chk(_pjs_s, _pjs_w, _pjs_h, _pjs_fr)
                                    if _pjs_seg:
                                        _add_svi_chk(_pjs_s, _pjs_fr, int(_pjs_seg), where="reuse disk check")
                                _disk_models.extend(_pjs_s)
                    _pjs_early = action.get("_early_per_job")
                    if isinstance(_pjs_early, dict) and _pjs_early.get("sets"):
                        for _pjs_es in _pjs_early["sets"]:
                            _disk_models.extend(_pjs_es)
                except Exception:
                    pass
                for _dm in _disk_models:
                    if not isinstance(_dm, dict):
                        continue
                    _dfn = str(_dm.get("filename") or "").strip().lower()
                    if _dfn and _dfn in _seen_disk_fns:
                        continue
                    if _dfn:
                        _seen_disk_fns.add(_dfn)
                    _total_disk_mb += float(_dm.get("size_mb") or 0.0)
                if _total_disk_mb > 0:
                    _need_disk_gb = float(int((8.0 * 1024.0 + _total_disk_mb * 1.15) / 1024.0) + 1)
            except Exception:
                _need_disk_gb = 0.0
            _vram_too_small = _need_gb > 0 and _have_gb > 0 and _have_gb < _need_gb
            _disk_too_small = _need_disk_gb > 0 and _have_disk_gb > 0 and _have_disk_gb < _need_disk_gb
            if _need_gb > 0 and _have_gb > 0:
                logger.info("[AgentLoop] launch_pod: reuse size check — expected >= %.0f GB (%s), found %.0f GB on %s.",
                            _need_gb, _need_desc or "plan", _have_gb, _chk.gpu_label or _chk.gpu_id or "the pod")
            if _need_disk_gb > 0 and _have_disk_gb > 0:
                logger.info("[AgentLoop] launch_pod: reuse disk check — expected >= %.0f GB disk, found %.0f GB on %s.",
                            _need_disk_gb, _have_disk_gb, _chk.gpu_label or _chk.gpu_id or "the pod")
            if _vram_too_small or _disk_too_small:
                _old_id = _chk.pod_id
                _saved_queue = [dict(m) for m in (_chk.queued_models or []) if isinstance(m, dict)]
                _park_it = bool(getattr(runpod_manager, "park_enabled", False))
                _too_small_why = (
                    f"disk {_have_disk_gb:.0f} GB < {_need_disk_gb:.0f} GB"
                    if _disk_too_small and not _vram_too_small
                    else f"VRAM {_have_gb:.0f} GB < {_need_gb:.0f} GB"
                )
                logger.warning("[AgentLoop] Running pod %s (%s) is too small for this plan — %s; starting a new pod.",
                               _old_id, _too_small_why,
                               "released via the park path (the pod is parked, not deleted)" if _park_it else "released via terminate (parking is off)")
                try:
                    if _park_it:
                        await runpod_manager.stop_pod_to_pool(reason="running pod too small for the plan's largest job")
                    else:
                        await runpod_manager.terminate_pod(reason="running pod too small for the plan's largest job")
                finally:
                    runpod_manager.state.queued_models = _saved_queue   # the queue must survive the release
                if S.early_pod.get("pod_id") == _old_id:
                    S.early_pod["pod_id"] = ""
        if _pod_is_active():
            _st = runpod_manager.state
            runpod_manager.cancel_keep_warm("agent launch_pod")
            runpod_manager.touch_activity()
            logger.info(
                "[AgentLoop] launch_pod: a pod is already %s (pod=%s, GPU=%s) — REUSING it, no second launch. Plan models beyond the boot set go through the live-download path.",
                _st.status, _st.pod_id or "(still being created)", _st.gpu_label or "(GPU not chosen yet)",
            )
            try:
                _boot_names = {str(m.get("filename") or "").strip().lower() for m in (_st.boot_models or [])}
                _extra = [dict(m) for m in (_st.queued_models or [])
                          if isinstance(m, dict) and str(m.get("filename") or "").strip().lower() not in _boot_names]
                if _extra and _st.pod_id and not _st.comfy_ready:
                    logger.info("[AgentLoop] launch_pod (reuse): pod still booting — %d model(s) outside the boot set (%s) will be fetched once ComfyUI is ready (the generation queue's missing-model check downloads them before the job runs).",
                                len(_extra), ", ".join(str(m.get("filename") or "") for m in _extra))
                elif _extra and _st.pod_id and _st.status in ("running", "starting", "creating"):
                    _dl = await runpod_manager.download_models_live(_extra)
                    logger.info(
                        "[AgentLoop] launch_pod (reuse): %d queued model(s) not in the boot set sent to the pod's live-download path (started: %s).",
                        len(_extra), ", ".join(_dl.get("started") or []) or "none",
                    )
            except Exception as _reuse_exc:
                logger.warning("[AgentLoop] launch_pod (reuse): could not start live downloads for the extra models (non-fatal, they surface at generate): %s", _reuse_exc)
            return f"A pod is already {runpod_manager.state.status} ({runpod_manager.state.gpu_label or 'GPU being chosen'}) — reusing it instead of launching a second one."
        models = [dict(m) for m in (runpod_manager.state.queued_models or [])]
        # If the queue is empty but a recipe is selected, queue the recipe's
        # graph-referenced models so the launch is never blocked (seen live
        # 2026-08-29: terminate -> use_recipe -> launch stalled because
        # terminate cleared the queue and use_recipe only recorded the id).
        if not models and S.server_selected_recipe:
            from backend.recipe_library import get_recipe_full, load_library
            recipe = get_recipe_full(S.server_selected_recipe)
            if recipe:
                lib_models = load_library().get("models", {})
                graph_files = recipe.get("graph_model_filenames") or []
                for ref in recipe.get("models") or []:
                    filename = str(ref.get("filename") or "").strip()
                    if not filename:
                        continue
                    if graph_files and filename not in graph_files:
                        continue
                    lib_model = lib_models.get(filename) or {}
                    url = str(lib_model.get("url") or ref.get("url") or "").strip()
                    if not url:
                        continue
                    mtype = str(ref.get("type") or lib_model.get("type") or "checkpoints")
                    if mtype == "models":
                        mtype = "checkpoints"
                    models.append({
                        "type": mtype,
                        "url": url,
                        "filename": filename,
                        "size_mb": float(lib_model.get("size_mb") or 0),
                    })
                runpod_manager.state.queued_models = models
        if not models:
            raise RuntimeError("No models are queued. Add a model (add_model) before launching — a pod with no models cannot generate.")
        # PER-JOB VRAM FLOOR (user mandate 2026-09-21): the AI's multi-image
        # plan queues ALL images' models (add_model steps) BEFORE launch_pod,
        # but the queue runs jobs one at a time. Gather the plan's
        # enqueue_generation job model sets so the GPU is sized for the
        # LARGEST SINGLE JOB, not the sum of every queued model (seen live
        # 2026-09-21 11:47: a 3-image plan forced a 72 GB floor -> 96 GB+).
        per_job_sets: list[list[dict[str, Any]]] | None = None
        per_job_resolutions: list[tuple[int, int] | None] | None = None
        per_job_frames: list[int | None] | None = None
        try:
            session = get_session(S.active_run_id) if S.active_run_id else None
            if session and session.plan:
                # PER-JOB RESOLUTIONS (user decision 2026-10-01): each plan job
                # may carry its own chosen width/height — gathered alongside the
                # model sets so the GPU is sized for the ACTUAL canvas per job.
                _sets: list[list[dict[str, Any]]] = []
                _res: list[tuple[int, int] | None] = []
                _frl: list[int | None] = []
                for step in session.plan:
                    _a = step.get("action") or {}
                    if str(_a.get("type") or "") != "enqueue_generation":
                        continue
                    # NORMALISE THE JOB'S MODEL SET (seen live 2026-11-29 21:04):
                    # "models" can be the sentinel string "__DEFAULT__" (or a
                    # list containing it). list("__DEFAULT__") becomes ten
                    # one-character strings, and the floor sizer then calls
                    # .get on a str: "'str' object has no attribute 'get'".
                    # Keep only model objects; when the job uses the default
                    # stack, size the GPU for the exact queue build_workflow used.
                    _raw_models = _a.get("models")
                    _uses_default_job = (
                        bool(_a.get("use_default_models"))
                        or bool((_a.get("params") or {}).get("use_default_models"))
                        or (isinstance(_raw_models, str) and _raw_models.strip().lower() in ("__default__", "default", "@default"))
                    )
                    if isinstance(_raw_models, (list, tuple)):
                        _s = [dict(m) for m in _raw_models if isinstance(m, dict)]
                        from backend.runpod_manager import _normalise_model_types
                        _normalise_model_types(_s)
                    else:
                        _s = []
                    if not _s and _video_default_job_set(_a):
                        _s = _video_default_job_set(_a)
                    if not _s and _uses_default_job:
                        # Resolve the image default stack exactly as enqueue_generation does: the pod queue may now hold
                        # ONLY the video set (use_video_default_models replaces it), which sized the stills for video files.
                        _s = _image_default_job_set(_a) or [dict(m) for m in (runpod_manager.state.queued_models or []) if isinstance(m, dict)]
                    if not _s:
                        continue
                    _p = _a.get("params")
                    if not isinstance(_p, dict):
                        _p = {}
                        _a["params"] = _p
                    _w, _h, _fr, _fr_how = _plan_job_video_fields(_a, [(_st.get("action") or {}) for _st in session.plan], _s)
                    if _fr > 0:
                        logger.info("[AgentLoop] launch_pod floor: job counted as a VIDEO (%d frames from %s, canvas %dx%d).", _fr, _fr_how, _w, _h)
                        if not _lenient_int(_p.get("frames")) and "assumed" not in _fr_how:
                            _p["frames"] = _fr   # keep the job and the floor in agreement
                    # LONG-VIDEO SEGMENTATION (2026-11-24, user mandate): size
                    # the GPU for ONE segment, not the whole clip, and remember
                    # the split on the action so the enqueued job and the graph
                    # builder use the SAME number (see backend/video_segments).
                    _fr_eff = _fr
                    if _fr > 0 and "_video_segment_frames" not in _p:
                        try:
                            from backend.video_segments import plan_segment_frames as _plan_seg
                            await runpod_manager._resolve_floor_sizes([_s])
                            _seg = _plan_seg(_s, _w, _h, _fr)
                            if _seg:
                                _p["_video_segment_frames"] = int(_seg)
                                _fr_eff = int(_seg)
                                # WAN 2.2 long video: the Stable Video Infinity files join this launch's downloads (only when > 1 piece).
                                from backend.video_segments import add_svi_models_for_job as _add_svi
                                _add_svi(_s, _fr, int(_seg), where="plan job")
                        except Exception as _seg_exc:
                            logger.info("[AgentLoop] Video segmentation planning skipped (%s) — the clip generates in one shot.", _seg_exc)
                    elif _fr > 0:
                        _fr_eff = int(_p.get("_video_segment_frames") or _fr)
                    _sets.append(_s)
                    _res.append((_w, _h) if _w > 0 and _h > 0 else None)
                    _frl.append(_fr_eff if _fr_eff > 0 else None)
                if _sets:
                    per_job_sets = _sets
                    per_job_resolutions = _res
                    per_job_frames = _frl
                    logger.info(
                        "[AgentLoop] launch_pod: %d enqueue_generation job(s) in the plan — GPU sized for the largest single job.",
                        len(_sets),
                    )
        except Exception as exc:
            logger.warning("[AgentLoop] Could not gather the plan's job model sets for the per-job VRAM floor: %s", exc)
        # EARLY VIDEO START (user decision 2026-12-20): no plan exists yet, so the early start
        # carries its own per-job hint (opening still + H3 video) and the floor, video price cap
        # and video boot limit are sized from it exactly as a plan would be.
        _early_hint = action.get("_early_per_job")
        if not per_job_sets and isinstance(_early_hint, dict) and _early_hint.get("sets"):
            per_job_sets = [list(s) for s in _early_hint["sets"]]
            per_job_resolutions = list(_early_hint.get("res") or [])
            per_job_frames = list(_early_hint.get("frames") or [])
            logger.info("[AgentLoop] launch_pod: early VIDEO start — GPU sized for the largest of %d job(s) (frames %s).", len(per_job_sets), per_job_frames)
        # USER GPU CONTROL (user mandate 2026-08-31): the AI has NO GPU control.
        # The GPU is decided by the USER (dashboard dropdown) or the APP (the
        # VRAM-aware auto-pick below when the user left it on auto). Any gpu_id
        # the model put in the action is DELIBERATELY IGNORED.
        #
        # SILENT GPU SWITCH FIXED (user report 2026-09-24 "I selected a
        # specific GPU ... and it still switched the GPU"): the old hardcoded
        # fallback_strategy="cheapest_fit" below walked the deploy ladder to
        # ANY cheaper GPU whenever the user's pick was sold out — a manual pick
        # was NOT respected in the agent flow (the manual Launch button asked,
        # the agent never did). Two new behaviors:
        #   STRICT MODE (user toggle "Use ONLY my picked GPU"): only the user's
        #   own pick is tried; a sold-out pick fails honestly instead of
        #   substituting another GPU.
        #   Normal mode: the ladder walks the user's pick, then the measured
        #   GPU performance order (proven pairs first, untested cheapest-first,
        #   poor last). Blacklisted GPU+cloud pairs are never attempted.
        gpu_id = str(S.server_user_gpu_id or "").strip()
        chosen = None
        candidates = await _build_launch_candidates()
        # BLACKLIST FILTER (user mandate 2026-09-24): blacklisted GPU+cloud
        # pairs never reach the launch. A GPU type blacklisted on BOTH clouds
        # is removed from the candidate list; a partially blacklisted type
        # stays (create_pod drops just the blocked cloud pair).
        try:
            from backend.gpu_preferences import blacklisted_pairs, pair_key
            _black_keys = blacklisted_pairs()
            if _black_keys:
                _before = len(candidates)
                candidates = [
                    g for g in candidates
                    if not all(pair_key(g.get("id", ""), c) in _black_keys for c in (g.get("clouds") or ["COMMUNITY", "SECURE"]))
                ]
                if len(candidates) < _before:
                    logger.warning(
                        "[AgentLoop] Blacklist removed %d GPU type(s) (blacklisted on all clouds) from the launch candidates.",
                        _before - len(candidates),
                    )
                if gpu_id and all(g.get("id") != gpu_id for g in candidates):
                    logger.warning(
                        "[AgentLoop] The USER-SELECTED GPU '%s' is blacklisted — create_pod will refuse this launch. Un-blacklist it or pick another GPU.",
                        gpu_id,
                    )
        except Exception as _gp_exc:
            logger.warning("[AgentLoop] GPU preferences unavailable (%s) — launching without blacklist filtering.", _gp_exc)
            _black_keys = set()
        try:
            from backend.gpu_cooldowns import active as _cd_active
            _cd = _cd_active()
            if _cd:
                _before = len(candidates)
                candidates = [
                    g for g in candidates
                    if not all(f"{g.get('id', '')}|{c}" in _cd for c in (g.get("clouds") or ["COMMUNITY", "SECURE"]))
                ]
                if len(candidates) < _before:
                    logger.warning(
                        "[AgentLoop] Cooldown removed %d GPU type(s) (on an automatic boot-failure cooldown) from the launch candidates.",
                        _before - len(candidates),
                    )
        except Exception as _cd_exc:
            logger.warning("[AgentLoop] GPU cooldowns unavailable (%s) — launching without cooldown filtering.", _cd_exc)
        if gpu_id:
            chosen = next((g for g in candidates if g.get("id") == gpu_id), None)
            if chosen:
                logger.info(
                    "[AgentLoop] Launching on the USER-SELECTED GPU: %s (the AI cannot choose a GPU).",
                    chosen.get("label") or gpu_id,
                )
        is_user_picked = bool(gpu_id and chosen)
        if not chosen:
            # APP AUTO-PICK (the app decides, not the AI): VRAM-aware GPU that
            # can run the queued models (fix 2026-08-29 — never the bare
            # cheapest; a Krea-2/Flux set must not land on a 6 GB card).
            # PERFORMANCE ORDER (2026-09-27): among the eligible GPUs, order by
            # the measured boot-success score — proven pairs first, untested
            # pairs cheapest-first, poor pairs last; price breaks ties.
            try:
                await runpod_manager._resolve_floor_sizes([models] + [s for s in (per_job_sets or []) if s])
            except Exception:
                pass
            min_vram = _min_vram_for_job_sets(per_job_sets, resolutions=per_job_resolutions, frames_list=per_job_frames) if per_job_sets else _min_vram_for_models(models)
            eligible = [g for g in candidates if (g.get("vram_gb") or 0) >= min_vram] if min_vram > 0 else list(candidates)

            def _type_price(g: dict[str, Any]) -> float:
                cls = g.get("clouds") or ["COMMUNITY", "SECURE"]
                prices = []
                if "COMMUNITY" in cls and (g.get("community_price") or 0.0) > 0:
                    prices.append(g["community_price"])
                if "SECURE" in cls and (g.get("secure_price") or 0.0) > 0:
                    prices.append(g["secure_price"])
                if prices:
                    return min(prices)
                return g.get("cost_per_hr") or 0.0

            def _type_cloud(g: dict[str, Any]) -> str:
                cls = g.get("clouds") or ["COMMUNITY", "SECURE"]
                if "MODAL" in cls:
                    return "MODAL"
                cp = (g.get("community_price") or 0.0) if "COMMUNITY" in cls else 0.0
                sp = (g.get("secure_price") or 0.0) if "SECURE" in cls else 0.0
                if cp and (not sp or cp <= sp):
                    return "COMMUNITY"
                return "SECURE" if sp else str(cls[0])

            _pending_q = sum(1 for _j in generation_queue.list_jobs(session_ctx.current()) if _j.get("status") in ("pending", "preparing", "generating"))
            _al_qsize = max(1, len(per_job_sets or []), _pending_q, int(S.server_expected_queue_size or 1))
            try:
                from backend.gpu_stats import (
                    rank_key as _rank_key, pair_score as _pair_score,
                    expected_session_seconds as _exp_sess, expected_cost_usd as _exp_cost,
                    corrected_score as _corr_score,
                )
                _al_media = "video" if any((_f or 0) > 0 for _f in (per_job_frames or [])) else "image"

                def _best_cloud_price(g: dict[str, Any]) -> tuple[Any, str, float]:
                    cls = g.get("clouds") or ["COMMUNITY", "SECURE"]
                    if "MODAL" in cls:
                        pr = g.get("cost_per_hr") or 0.0
                        return (_rank_key(g.get("id", ""), "MODAL", pr, media=_al_media, queue_size=_al_qsize), "MODAL", pr)
                    cands: list[tuple[Any, str, float]] = []
                    if "SECURE" in cls and (g.get("secure_price") or 0.0) > 0:
                        sp = float(g["secure_price"])
                        cands.append((_rank_key(g.get("id", ""), "SECURE", sp, media=_al_media, queue_size=_al_qsize), "SECURE", sp))
                    if "COMMUNITY" in cls and (g.get("community_price") or 0.0) > 0:
                        cp = float(g["community_price"])
                        cands.append((_rank_key(g.get("id", ""), "COMMUNITY", cp, media=_al_media, queue_size=_al_qsize), "COMMUNITY", cp))
                    if cands:
                        return min(cands, key=lambda x: x[0])
                    cl, pr = _type_cloud(g), _type_price(g)
                    return (_rank_key(g.get("id", ""), cl, pr, media=_al_media, queue_size=_al_qsize), cl, pr)

                eligible = sorted(eligible, key=lambda g: _best_cloud_price(g)[0])

                def _fmt_type(g):
                    _, cl, pr = _best_cloud_price(g)
                    sc = _pair_score(g.get("id", ""), cl)
                    exp = _exp_sess(g.get("id", ""), cl, media=_al_media, queue_size=_al_qsize)
                    ec = _exp_cost(g.get("id", ""), cl, pr, media=_al_media, queue_size=_al_qsize)
                    cs = _corr_score(g.get("id", ""), cl, pr, media=_al_media, queue_size=_al_qsize)
                    return f"{g.get('label')} @{cl} (rel {sc:.2f}, ${pr:.2f}/hr, est {exp['expected_s']:.0f}s/${ec:.4f}, corr {cs:.3f})"

                logger.info(
                    "[AgentLoop] App auto-pick GPU performance order: %s.",
                    [_fmt_type(g) for g in eligible[:4]],
                )
            except Exception as _gs_exc:  # never let the score break a launch
                logger.warning("[AgentLoop] GPU performance score unavailable (%s) — using the plain candidate order.", _gs_exc)
            chosen = eligible[0] if eligible else None
            if not chosen and min_vram > 0:
                # No catalog GPU meets the floor — log clearly and fall back to
                # the largest vram candidate so the deploy ladder can still try.
                logger.warning(
                    "[AgentLoop] No candidate GPU has >= %.0f GB VRAM for the queued models — falling back to the largest-vram candidate; create_pod will enforce the floor.",
                    min_vram,
                )
                chosen = max(candidates, key=lambda g: g.get("vram_gb") or 0) if candidates else None
            if not chosen:
                try:
                    from backend.providers.registry import get_selected as _get_sel_prov
                    _sel_prov = _get_sel_prov()
                except Exception:
                    _sel_prov = "runpod_pod"
                if _sel_prov in ("runpod_serverless", "vast"):
                    chosen = {"id": "", "label": _sel_prov, "cost_per_hr": 0.0}
                else:
                    raise RuntimeError("No available GPUs were found. Check your RunPod configuration.")
            logger.info(
                "[AgentLoop] App auto-selecting the cheapest GPU that can run the queued models (need >= %.0f GB VRAM): %s.",
                min_vram, chosen.get("label"),
            )
        # PERSISTED TOGGLE (2026-09-22, user request): the agent's launch uses
        # the user's "Use pre-built ComfyUI image" choice (sent with every
        # agent run) — previously this was hardcoded False, so the toggle only
        # ever affected manual pod starts.
        logger.info(
            "[AgentLoop] launch_pod: pre-built ComfyUI image %s (user's persisted toggle; the AI cannot change it).",
            "ON" if S.server_use_baked_image else "OFF",
        )
        # STRICT GPU MODE (user report 2026-09-24): when the user turned ON
        # "Use ONLY my picked GPU", the ladder is restricted to the user's own
        # pick — a sold-out pick surfaces PodSoldOutError honestly instead of
        # silently deploying another GPU (the manual flow already behaved this
        # way; the agent flow now matches it).
        _fallback_strategy = "cheapest_fit"
        if S.server_strict_gpu and gpu_id:
            _fallback_strategy = None
            logger.info(
                "[AgentLoop] STRICT GPU MODE: only '%s' will be tried (the user's explicit pick; a sold-out pick fails instead of substituting another GPU).",
                chosen.get("label") or gpu_id,
            )
        # UI MERGE (user mandate 2026-09-24, Mods_to_make.md "Now" line 3): the
        # agent's launch previously passed on_boot=None and no on_live_download,
        # so the four boot lights, the "Pod is ready" toast, and live-download
        # progress existed ONLY on the manual Launch Pod path. The agent launch
        # now announces itself and shares the SAME module-level relays, so both
        # paths drive the identical dashboard UI.
        from backend.main import _relay_boot_stage, _relay_live_download, _relay_pod_launch_started
        await _relay_pod_launch_started("ai-early" if S.early_pod.get("launching") else "ai-agent")
        logger.info("[AgentLoop] launch_pod: shared UI relays wired (boot lights + live downloads now track agent launches too).")
        # FACE SWAP (Stage 2, 2026-10-02): when this run (or a pending queue
        # job) carries a face reference, the pod needs the ReActor node pack +
        # the two face-swap model files AT BOOT (the bootstrap downloads them;
        # a post-boot live-download would work but wastes pod minutes).
        _launch_custom_nodes = _server_custom_nodes()
        # PSEUDO-HYBRID REFINE PACK (Long-form 15): the community refine node is installed only when a job asks for refine mode 'pack'
        # (untested option). If it is missing on the pod anyway, the server switches that job to the core mode (see main.py).
        try:
            _pk_session = get_session(S.active_run_id) if S.active_run_id else None
            _pk_modes = [str(((_st.get("action") or {}).get("params") or {}).get("pseudo_refine_mode") or "").strip().lower()
                         for _st in ((_pk_session.plan if _pk_session and _pk_session.plan else []) or [])
                         if str((_st.get("action") or {}).get("type") or "") == "enqueue_generation"
                         and isinstance((_st.get("action") or {}).get("params"), dict)]
            if "pack" in _pk_modes:
                from backend.recipe_library import _PSEUDO_PACK_URL
                if _PSEUDO_PACK_URL not in _launch_custom_nodes:
                    _launch_custom_nodes = [*_launch_custom_nodes, _PSEUDO_PACK_URL]
                    logger.info("[AgentLoop] launch_pod: ComfyUI-MiniMaxH3-Refine added to the boot packs (a pseudo-hybrid job asks for refine mode 'pack').")
        except Exception as _pk_exc:
            logger.info("[AgentLoop] Pseudo-hybrid refine-pack check skipped (%s).", _pk_exc)
        # FACE IDENTITIES ("images with other people", user request 2026-10-02):
        # a run (or pending job) that places real people's faces needs the same
        # ReActor node pack + face files at boot as a single face swap — an
        # identity generation is just a CHAIN of those swaps, one per person.
        _face_wanted = S.server_plan_needs_face or bool(S.server_face_reference) or bool(S.server_face_identities) or any(
            j.get("face_reference") or j.get("face_identities")
            for j in generation_queue.list_jobs(session_ctx.current())
        )
        if _face_wanted:
            from backend.face_identity import augment_launch_for_identity
            models, _launch_custom_nodes = augment_launch_for_identity(models, _launch_custom_nodes)
        # CONTROLNET (Stage 4, 2026-10-02): a run (or pending job) with a pose
        # reference needs the Krea-2 control LoRA + its two node packs at boot.
        _control_wanted = bool(S.server_control_reference) or any(
            j.get("control_reference") for j in generation_queue.list_jobs(session_ctx.current())
        )
        if _control_wanted:
            from backend.control_net import augment_launch_for_control
            models, _launch_custom_nodes = augment_launch_for_control(models, _launch_custom_nodes)
        # ALL PLAN JOB MODELS AT BOOT: merge every model from per_job_sets (including
        # opening stills, SVI extras, and multi-stage jobs) into the boot download set,
        # deduplicated by filename, so both the primary pod and any race runner-up
        # download every model needed by the plan during setup.
        try:
            _have = {str(_m.get("filename") or "").strip().lower() for _m in models if isinstance(_m, dict)}
            _plan_boot_extras = []
            for _set in (per_job_sets or []):
                for _m in _set:
                    _fk = str(_m.get("filename") or "").strip().lower() if isinstance(_m, dict) else ""
                    if isinstance(_m, dict) and _fk and _fk not in _have:
                        _have.add(_fk)
                        _plan_boot_extras.append(dict(_m))
            if _plan_boot_extras:
                models = [*models, *_plan_boot_extras]
            logger.info("[AgentLoop] launch_pod: merged %d extra model(s) from %d plan job set(s) into boot downloads: %s.",
                        len(_plan_boot_extras), len(per_job_sets or []),
                        [_m.get("filename") for _m in _plan_boot_extras] or "none")
        except Exception as _plan_boot_exc:
            logger.info("[AgentLoop] Could not merge plan job models into the boot set (%s) - they will download when the job runs.", _plan_boot_exc)
        _launch_qsize = max(
            1,
            len(per_job_sets or []),
            sum(1 for _j in generation_queue.list_jobs(session_ctx.current()) if _j.get("status") in ("pending", "preparing", "generating")),
            int(S.server_expected_queue_size or 1),
        )
        state = await runpod_manager.create_pod(
            gpu_id=chosen["id"],
            gpu_label=chosen.get("label") or chosen["id"],
            cost_per_hr=chosen.get("cost_per_hr") or 0,
            models=models,
            custom_nodes=_launch_custom_nodes,
            # FIX (live-confirmed BUG-#5, e2e 2026-09-02): _server_disk_gb is a
            # function (def rebinds the int 30). Use the int value the
            # set_disk action updated, or the module default.
            container_disk_gb=int(S.server_disk_gb_value),
            gpu_candidates=candidates,
            on_boot=_relay_boot_stage,
            on_live_download=_relay_live_download,
            fallback_strategy=_fallback_strategy,
            use_baked_image=S.server_use_baked_image,
            per_job_sets=per_job_sets,
            per_job_resolutions=per_job_resolutions,
            per_job_frames=per_job_frames,
            expected_queue_size=_launch_qsize,
            user_picked=is_user_picked,
        )
        # AI-STARTED FLAG (generation queue, 2026-09-21): remember that the AI
        # launched this pod so the queue worker can auto-terminate it when the
        # queue drains ($0-idle guarantee). User-started pods stay up.
        runpod_manager.state.ai_started = True
        return f"Pod launch started ({state.gpu_label or state.gpu_id}) — waiting for it to boot."

    if action_type == "terminate_pod":
        # PARK INSTEAD OF DELETE (user decision 2026-12-21): only when the park setting is ON.
        if bool(getattr(runpod_manager, "park_enabled", False)) and runpod_manager.state.pod_id and runpod_manager.state.parkable:
            logger.info("[AgentLoop] terminate_pod step: parking is ON — parking pod %s instead of deleting it.", runpod_manager.state.pod_id)
            await runpod_manager.stop_pod_to_pool(reason="agent plan")
            return "Pod parked (stopped, kept for fast reuse). Compute billing stopped."
        await runpod_manager.terminate_pod(reason="agent plan")
        return "Pod terminated. Billing stopped."

    if action_type == "add_model":
        url = str(action.get("url") or "").strip()
        # REPAIRED-LINK RETRY (2026-11-02, seen live with Gemma 4): a dead URL
        # kicks off a BACKGROUND repair that SAVES the working link to the
        # recipe library, but a retry of this same step used to replay the
        # step's ORIGINAL (dead) link — the run then failed after four
        # consecutive failures even though a working link existed. When this
        # step's URL is a known-dead link and the library now holds a
        # DIFFERENT, non-dead URL for the same file, use the repaired link.
        _repair_fn = str(action.get("filename") or "").strip()
        if _repair_fn and url in _KNOWN_DEAD_URLS:
            try:
                from backend.recipe_library import load_library as _load_lib
                _lib_url = str(((_load_lib().get("models", {}) or {}).get(_repair_fn) or {}).get("url") or "").strip()
            except Exception as _lib_exc:
                _lib_url = ""
                logger.debug("[AgentLoop] repaired-URL lookup failed for '%s': %s", _repair_fn, _lib_exc)
            if (_lib_url and _lib_url != url and _lib_url.startswith(("http://", "https://"))
                    and _lib_url not in _KNOWN_DEAD_URLS):
                logger.info("[AgentLoop] add_model '%s': the step URL is known dead — retrying with the repaired library URL instead: %.100s", _repair_fn, _lib_url)
                url = _lib_url
        if not url.startswith(("http://", "https://")):
            raise RuntimeError(f"'{url[:60]}' is not a real download link. Never queue a placeholder.")
        # PLACEHOLDER-URL GUARD (live-confirmed BUG-#2, e2e 2026-09-02): the
        # model sometimes puts a template string in the url field (e.g.
        # "https://real-url-from-building-blocks") that the parser would
        # otherwise accept. Anything that is NOT on a known model host OR
        # that contains a template placeholder word is rejected hard. The
        # self-correct loop will then re-prompt the model.
        url_lower = url.lower()
        _placeholder_tokens = ("<", ">fill", "from-step", "from_building",
                              "real-url-from", "picked_from", "tbd", "todo")
        if any(tok in url_lower for tok in _placeholder_tokens):
            raise RuntimeError(
                f"add_model url looks like a template placeholder ('{url[:80]}'). "
                "Use the EXACT http(s) URL the model snapshot's BUILDING BLOCKS section gave for that file."
            )
        from urllib.parse import urlparse
        # SHARED ALLOWLIST (2026-09-27): the SAME list the URL auto-repair
        # resolver uses (backend/url_repair.ALLOWED_MODEL_HOSTS), so the repair
        # tool can never SAVE a URL this guard will later REJECT (seen live
        # 2026-09-27: a ModelScope mirror was saved by repair, then refused here,
        # stalling the run in a self-correct loop).
        from backend.url_repair import is_allowed_model_host
        _host = (urlparse(url).hostname or "").lower()
        if not is_allowed_model_host(url):
            raise RuntimeError(
                f"add_model url host '{_host}' is not a known model host. "
                "The model must pull from huggingface.co / civitai.com / civitai.red / "
                "github.com / civarchive.com / modelscope.ai."
            )
        # URL HALLUCINATION GUARD (2026-09-21, seen live): the AI once queued a
        # fake Civitai URL (civitai.com/api/download/models/1234567 -> HTTP 404)
        # that burned a whole pod session. A dead URL is rejected HERE so the
        # self-correct loop re-prompts the model before any money is spent.
        # AUTO-REPAIR (2026-09-22, seen live 18:09 run): a dead URL used to FAIL
        # the step and burn a full self-correct round-trip (~1-2 min of the
        # 5-minute budget) even though url_repair.repair_model_url can find,
        # verify, and SAVE a working replacement in seconds. Now: on a dead URL
        # the app FIRST tries the auto-repair (user mandate: a bad URL is
        # CORRECTED, never the model hidden); the step continues with the
        # repaired URL. Only when no replacement can be verified does the step
        # fail so the self-correct loop re-prompts the model.
        _mtype = str(action.get("model_type") or action.get("type") or "")
        _check = _MODEL_URL_CHECK_CACHE.pop((url, _mtype.strip().lower()), None)
        if _check is not None:
            logger.debug("[AgentLoop] add_model: reusing the parallel link check for '%s'.", url[:100])
        else:
            try:
                from backend.url_repair import verify_download_url
                _check = await verify_download_url(url, _mtype)
            except Exception as exc:
                _check = {"ok": False, "detail": f"verification failed ({exc})"}
        if not _check.get("ok"):
            # KNOWN-DEAD URL MEMORY (user request 2026-09-22): remember every
            # URL the app VERIFIED dead so the snapshot can warn the AI away
            # from it (the model is NEVER hidden — user mandate — but the AI
            # must stop re-picking a link that 404s every run).
            _KNOWN_DEAD_URLS.add(url)
            # PERSISTED (user mandate 2026-09-25, unified-store rule): the
            # in-memory set dies with the process, so a fresh app instance
            # re-picked the same dead link. Record it in the EXISTING stall
            # history store (the single never-again URL store — no new file)
            # so EVERY future app start renders the DO-NOT-USE flag.
            _filename = str(action.get("filename") or "").strip()
            if _filename:
                try:
                    from backend.stall_history import record_dead_url
                    _n = record_dead_url(_filename, url)
                    logger.info("[AgentLoop] Dead URL for '%s' recorded in the never-again store (%d URL(s) known-bad).", _filename, _n)
                except Exception as _exc:
                    logger.warning("[AgentLoop] Could not record the dead URL for '%s' in the never-again store: %s", _filename, _exc)
            if _filename:
                # BACKGROUND AUTO-REPAIR (user request 2026-09-22): the run must
                # NOT wait for the URL search. Kick the repair off in the
                # BACKGROUND (it finds, verifies, and SAVES a working replacement
                # to the recipe library so FUTURE runs use the fixed link) and
                # fail THIS step immediately so the self-correct loop picks a
                # different working model and the run proceeds in parallel.
                async def _repair_in_background(_fn=_filename, _mt=_mtype, _old=url):
                    try:
                        from backend.url_repair import repair_model_url
                        _rep = await repair_model_url(_fn, _mt, _old)
                        if _rep.get("ok"):
                            logger.info(
                                "[AgentLoop] Background URL repair for '%s' SUCCEEDED: %.100s (verified + saved to the recipe library).",
                                _fn, str(_rep.get("new_url")),
                            )
                            await _broadcast({"type": "url_repair_done", "data": {"filename": _fn, "ok": True, "new_url": _rep.get("new_url")}})
                        else:
                            logger.warning(
                                "[AgentLoop] Background URL repair for '%s' FAILED: %s (the original URL was restored).",
                                _fn, _rep.get("error"),
                            )
                            await _broadcast({"type": "url_repair_done", "data": {"filename": _fn, "ok": False, "error": str(_rep.get("error"))}})
                    except Exception as _exc:
                        logger.warning("[AgentLoop] Background URL repair for '%s' crashed: %s", _fn, _exc)
                        await _broadcast({"type": "url_repair_done", "data": {"filename": _fn, "ok": False, "error": str(_exc)}})
                asyncio.create_task(_repair_in_background())
                logger.info(
                    "[AgentLoop] add_model url for '%s' is DEAD (%s) — background auto-repair started for '%s'; the self-correct loop will pick a working model now.",
                    url[:80], _check.get("detail"), _filename,
                )
            raise RuntimeError(
                f"add_model url for '{url[:80]}' is DEAD ({_check.get('detail')}). "
                f"A background repair is already searching for a working link for '{_filename or url[:60]}' — "
                "for THIS run, pick a DIFFERENT working model from the snapshot's BUILDING BLOCKS section and continue."
            )
        # MODEL-TYPE VALIDATION (fix 2026-09-22, seen live 16:16 run): the AI's
        # add_model step omitted model_type, so `action.get("type")` fell back
        # to the ACTION name "add_model" and THAT was stored as the model's
        # type. build_workflow then failed with "Queued types: ['add_model']"
        # and every self-correct recovery was doomed (duplicate-skip kept the
        # broken type forever). Validate the type; when it is not a known model
        # folder, INFER it from the download URL path; never store the action
        # name as a model type.
        _KNOWN_MODEL_TYPES = (
            "checkpoints", "diffusion_models", "text_encoders", "vae", "loras",
            "upscale_models", "controlnet", "clip", "clip_vision", "embeddings",
        )
        raw_type = str(action.get("model_type") or "").strip().lower()
        if raw_type == "models":
            raw_type = "checkpoints"
        if raw_type not in _KNOWN_MODEL_TYPES:
            _low = url.lower()
            if "diffusion_model" in _low or "/diffusion/" in _low or "unet" in _low:
                raw_type = "diffusion_models"
            elif "text_encoder" in _low or "/clip/" in _low or "/clip_vision/" in _low:
                raw_type = "text_encoders"
            elif "/vae/" in _low or "vae" in (url.rsplit("/", 1)[-1].lower()):
                raw_type = "vae"
            elif "lora" in _low:
                raw_type = "loras"
            elif "controlnet" in _low:
                raw_type = "controlnet"
            elif "upscale" in _low:
                raw_type = "upscale_models"
            elif "embedding" in _low:
                raw_type = "embeddings"
            else:
                raw_type = "checkpoints"
            logger.warning(
                "[AgentLoop] add_model: model_type was missing/invalid (%r) — inferred '%s' from the URL %s",
                str(action.get("model_type") or action.get("type") or ""), raw_type, url[:120],
            )
        model = {
            "type": raw_type,
            "url": url,
            "filename": str(action.get("filename") or "").strip(),
            "size_mb": float(action.get("size_mb") or 0),
        }
        queued = runpod_manager.state.queued_models or []
        dupe = any(
            m.get("url") == url or (model["filename"] and str(m.get("filename") or "") == model["filename"])
            for m in queued
        )
        if not dupe:
            queued.append(model)
            runpod_manager.state.queued_models = queued
        else:
            # DUPLICATE-TYPE UPGRADE (fix 2026-09-22, seen live 16:16 run): a
            # queued twin with an INVALID type (e.g. the old 'add_model' leak)
            # used to stay broken forever because the dupe-skip prevented the
            # correctly-typed re-add from landing. Repair the stored type here.
            for _m in queued:
                if _m.get("url") == url or (model["filename"] and str(_m.get("filename") or "") == model["filename"]):
                    if str(_m.get("type") or "").lower() not in _KNOWN_MODEL_TYPES:
                        logger.warning(
                            "[AgentLoop] add_model: duplicate '%s' had INVALID type %r — upgraded it to '%s'.",
                            model["filename"] or url.rsplit("/", 1)[-1], _m.get("type"), raw_type,
                        )
                        _m["type"] = raw_type
                    break
        # LIVE DOWNLOAD ON A RUNNING POD (fix 2026-09-01, seen live 00:14 run):
        # the frontend path calls triggerLiveDownload, but the AgentLoop path
        # only appended to the server queue — the model was NEVER downloaded
        # onto the running pod, so ComfyUI rejected the workflow with
        # "clip_name not in []" (the text encoder was queued but not on disk).
        # When a pod is running, queue the download through the port-8189
        # reporter so the model actually lands on the pod.
        _booting = (runpod_manager.state.status in ("running", "starting", "creating")
                    and bool(runpod_manager.state.pod_id) and not runpod_manager.state.comfy_ready)
        if _booting:
            # BOOTING POD (user decision 2026-12-20, seen live 14:23: the pod's download route answers 404
            # until ComfyUI is ready, so every live download from the plan's add_model steps failed).
            _fn_l = str(model["filename"] or "").strip().lower()
            if _fn_l and _fn_l in {str(m.get("filename") or "").strip().lower() for m in (runpod_manager.state.boot_models or [])}:
                logger.info("[AgentLoop] add_model: %s is already in the booting pod's boot downloads — nothing to fetch.", model["filename"])
            else:
                logger.info("[AgentLoop] add_model: pod still booting — %s will be fetched once ComfyUI is ready (the generation queue's missing-model check downloads it before the job runs).", model["filename"])
        elif runpod_manager.state.status in ("running", "starting", "creating") and runpod_manager.state.pod_id:
            try:
                dl = await runpod_manager.download_models_live([model])
                if dl.get("ok") and dl.get("started"):
                    logger.info("[AgentLoop] add_model: live download queued on pod %s: %s.", runpod_manager.state.pod_id, ", ".join(dl["started"]))
                else:
                    logger.warning("[AgentLoop] add_model: live download for %s did not start: %s", model["filename"], dl.get("errors") or dl.get("error") or "unknown")
            except Exception as exc:
                logger.warning("[AgentLoop] add_model: live download for %s FAILED (non-fatal, will surface at generate): %s", model["filename"], exc)
        # QUEUE-STATE LOGGING (user mandate 2026-08-31): every queue mutation
        # must be visible in dashboard.log with the full resulting queue, so a
        # later "workflow references model(s) that are NOT queued" 409 is
        # diagnosable from the log alone (previously the queue was silent).
        logger.info(
            "[AgentLoop] add_model: %s (%s) %s — queue now %d model(s): %s",
            model["filename"] or url.rsplit("/", 1)[-1], model["type"],
            "(duplicate, skipped)" if dupe else "(queued)",
            len(runpod_manager.state.queued_models or []),
            ", ".join(str(m.get("filename") or m.get("url", "").rsplit("/", 1)[-1]) for m in (runpod_manager.state.queued_models or [])),
        )
        # Let the Pod Control panel mirror the agent's server-side queue (the
        # two lists are otherwise separate — the panel never saw agent-queued
        # models, seen live 2026-08-29).
        await _broadcast_model_queue()
        return f"Model queued: {model['filename'] or url.rsplit('/', 1)[-1]} ({model['type']})."

    if action_type == "clear_models":
        runpod_manager.state.queued_models = []
        logger.info("[AgentLoop] clear_models: queue emptied (0 model(s) remain).")
        await _broadcast_model_queue()
        return "Model queue cleared."

    if action_type == "add_custom_node":
        pack = str(action.get("pack") or "").strip()
        url = str(action.get("url") or "").strip()
        if not pack or not url:
            raise RuntimeError("Both a pack name and a git URL are required for add_custom_node.")
        if not url.startswith(("http://", "https://")):
            raise RuntimeError(f"'{url[:60]}' is not a valid git URL.")
        from backend.custom_node_registry import add_registry_entry
        add_registry_entry(pack, url)
        _server_custom_nodes_append(url)
        return f"Custom node pack '{pack}' added to the registry + launch list."

    if action_type == "generate":
        return await _execute_generate(action)

    if action_type == "set_default_models":
        # USER DECISION (2026-12-22): the agent can no longer change the default image stack on its own. This creates
        # a PENDING PROPOSAL the user approves or rejects (backend/default_models_api.py); the current stack stays in
        # use until approved. Even a fresh install proposes.
        from backend.default_models_api import create_proposal, announce
        _models = action.get("models")
        if not (isinstance(_models, list) and _models):
            _queue = [dict(m) for m in (runpod_manager.state.queued_models or []) if isinstance(m, dict)]
            if not _queue:
                raise RuntimeError(
                    "set_default_models needs a models list (or a non-empty model queue) — the default stack cannot be empty."
                )
            _models = _queue
        _prop = create_proposal("image", _models, reason=str(action.get("reason") or ""))
        await announce(_prop)
        return (f"Proposal sent to the user for approval ({len(_prop['proposed'])} model(s): {len(_prop['added'])} added, "
                f"{len(_prop['removed'])} removed, {len(_prop['changed'])} strength change(s)). The current default image stack stays in use "
                "until the user approves it; do not assume the change is saved.")

    if action_type == "set_video_default_models":
        # Same approval rule for a VIDEO model choice's default set (backend/video_default_models.py).
        from backend.default_models_api import create_proposal, announce
        from backend.video_default_models import normalise_choice, VIDEO_CHOICES
        _choice = normalise_choice(str(action.get("model_choice") or ""))
        if not _choice:
            raise RuntimeError("set_video_default_models needs a valid model_choice: one of " + ", ".join(VIDEO_CHOICES) + ".")
        _models = action.get("models")
        if not (isinstance(_models, list) and _models):
            raise RuntimeError("set_video_default_models needs a non-empty models list (the complete set for that model choice).")
        _prop = create_proposal("video", _models, reason=str(action.get("reason") or ""), model_choice=_choice)
        await announce(_prop)
        return (f"Proposal sent to the user for approval ({_prop['label']}: {len(_prop['proposed'])} model(s)). "
                "The current set stays in use until the user approves it; do not assume the change is saved.")

    if action_type == "use_video_default_models":
        # Seed the pod queue with a video model choice's saved set (+ add_models - remove_models for this plan only).
        from backend.video_default_models import resolve as _resolve_video_defaults, normalise_choice, DEFAULT_VIDEO_CHOICE
        _choice = normalise_choice(str(action.get("model_choice") or "")) or DEFAULT_VIDEO_CHOICE
        _add = [dict(m) for m in (action.get("add_models") or []) if isinstance(m, dict)]
        _remove = [str(x) for x in (action.get("remove_models") or []) if str(x).strip()]
        models, _notes = _resolve_video_defaults(_choice, add_models=_add, remove_models=_remove, strengths=dict(action.get("lora_strengths") or {}))
        runpod_manager.state.queued_models = [dict(m) for m in models]
        logger.info("[AgentLoop] use_video_default_models: queue seeded with the '%s' video set + %d added - %d removed = %d model(s): %s",
                    _choice, len(_add), len(_remove), len(models), ", ".join(str(m.get("filename") or "") for m in models))
        for _note in _notes:
            logger.warning("[AgentLoop] use_video_default_models: %s", _note)
        if runpod_manager.state.status in ("running", "starting", "creating") and runpod_manager.state.pod_id:
            try:
                _dl = await runpod_manager.download_models_live(models)
                if _dl.get("started"):
                    logger.info("[AgentLoop] use_video_default_models: live download started on the pod: %s", ", ".join(_dl["started"]))
            except Exception as _exc:
                logger.warning("[AgentLoop] use_video_default_models: live download failed (non-fatal, surfaces at generate): %s", _exc)
        await _broadcast_model_queue()
        _msg = f"Video default set '{_choice}' applied ({len(models)} model(s)): " + ", ".join(str(m.get("filename") or "") for m in models) + "."
        if _notes:
            _msg += " Notes: " + " ".join(_notes)
        return _msg

    if action_type == "use_default_models":
        # DEFAULT MODEL STACK (user decision 2026-11-30): seed the pod queue with
        # the standing set so build_workflow / launch_pod see it. The agent names
        # only what DIFFERS (add_models / remove_models); nothing it adds is
        # dropped, and a duplicate filename keeps the added strength.
        from backend.default_models import resolve as _resolve_defaults
        _add = [dict(m) for m in (action.get("add_models") or []) if isinstance(m, dict)]
        _remove = [str(x) for x in (action.get("remove_models") or []) if str(x).strip()]
        models, _notes = _resolve_defaults(
            add_models=_add,
            remove_models=_remove,
            strengths=dict(action.get("lora_strengths") or {}),
        )
        runpod_manager.state.queued_models = [dict(m) for m in models]
        # CARRY THE DEFAULT STRENGTHS INTO THE GRAPH SETTINGS: build_workflow
        # reads lora_strengths from the batch settings, so without this every
        # default LoRA would build at the shared 0.8 (areola 0.8 instead of -10).
        if not isinstance(S.server_batch_settings, dict):
            S.server_batch_settings = {}
        _default_strengths = {
            str(m.get("filename")): m.get("strength")
            for m in models
            if str(m.get("type") or "") == "loras" and m.get("strength") is not None
        }
        if _default_strengths:
            _merged_strengths = dict(S.server_batch_settings.get("lora_strengths") or {})
            _merged_strengths.update(_default_strengths)
            S.server_batch_settings["lora_strengths"] = _merged_strengths
        logger.info(
            "[AgentLoop] use_default_models: queue seeded with the default stack + %d added - %d removed = %d model(s): %s",
            len(_add), len(_remove), len(models),
            ", ".join(str(m.get("filename") or "") for m in models),
        )
        for _note in _notes:
            logger.warning("[AgentLoop] use_default_models: %s", _note)
        if runpod_manager.state.status in ("running", "starting", "creating") and runpod_manager.state.pod_id:
            try:
                _dl = await runpod_manager.download_models_live(models)
                if _dl.get("started"):
                    logger.info("[AgentLoop] use_default_models: live download started on the pod: %s", ", ".join(_dl["started"]))
            except Exception as _exc:
                logger.warning("[AgentLoop] use_default_models: live download failed (non-fatal, surfaces at generate): %s", _exc)
        await _broadcast_model_queue()
        _msg = f"Default model stack applied ({len(models)} model(s)): " + ", ".join(str(m.get("filename") or "") for m in models) + "."
        if _notes:
            _msg += " Notes: " + " ".join(_notes)
        return _msg

    if action_type == "enqueue_generation":
        # GENERATION QUEUE (user mandate 2026-09-21): add a fully self-contained
        # job (own models + params + intent) to the queue instead of generating
        # inline. The queue worker runs jobs one after another on the SAME pod;
        # the pod stays up until the queue drains. The agent can emit MULTIPLE
        # enqueue_generation steps in one plan — each becomes its own image.
        # (generation_queue is imported ONCE at the top of this function —
        # a second mid-function import would re-trigger the UnboundLocalError
        # fixed 2026-10-02.)
        # The job's model stack is worked out by _job_model_stack, which the plan card uses too
        # (resolve_plan_models), so the card can never show a different set than the job gets.
        params, models = _job_model_stack(action, runpod_manager.state.queued_models)
        # TOP-LEVEL VIDEO FIELDS (fix 2026-11-27, seen live 14:59): the model
        # sometimes writes the video fields on the ACTION instead of inside
        # "params" (seen live: "auto_first_frame": true at the top level). The
        # job is built from "params" alone, so the field was silently dropped and
        # a paid video job ran as TEXT-TO-VIDEO with no still - the clip did not
        # start on the generated image. Normalize every known video field into
        # "params" when it is missing there, and say so loudly, so a misplaced
        # field can never be silent again.
        _moved_fields: list[str] = []
        for _k in ("prompt", "negative_prompt", "auto_first_frame", "frames", "fps",
                   "width", "height", "scene_group", "scene_index",
                   "hold_identity", "refine", "interpolate", "upscale", "upscaler",
                   "upscaler_preset", "upscaler_model", "color_grade", "piece_beats",
                   "pseudo_refine_denoise", "pseudo_refine_mode", "pseudo_sound"):
            if params.get(_k) in (None, "") and action.get(_k) not in (None, ""):
                params[_k] = action.get(_k)
                _moved_fields.append(_k)
        # SECONDS-ONLY VIDEO JOB (2026-12-23): the plan check accepts "seconds" as a video length, but the graph
        # builder reads only params.frames - convert here so a seconds-only job never builds a still graph.
        if not _lenient_int(params.get("frames")):
            try:
                _sec_w, _sec_h, _sec_fr, _sec_how = _plan_job_video_fields(action, [], [])
            except Exception as _sec_exc:
                _sec_fr, _sec_how = 0, f"skipped ({_sec_exc})"
            if _sec_fr > 0 and "seconds" in _sec_how:
                params["frames"] = _sec_fr
                logger.info("[AgentLoop] enqueue_generation: no frames given - using %d frames from %s.", _sec_fr, _sec_how)
        if _moved_fields:
            logger.warning(
                "[AgentLoop] enqueue_generation: %s was written on the ACTION instead of inside 'params' — "
                "moved into the job so it is not ignored (the job is built from 'params' only).",
                ", ".join(_moved_fields),
            )
        # AGENT-SUPPLIED INLINE GRAPH (Layer 1, 2026-11-27): a complete API-format
        # graph on the action is passed to the job and submitted VERBATIM (the app
        # skips its builder). This is the route that covers any model, any LoRAs
        # and any custom-node pack the app's own builder does not know.
        _action_graph = action.get("graph")
        if isinstance(_action_graph, dict) and _action_graph:
            params["_inline_graph"] = _action_graph
            logger.warning(
                "[AgentLoop] enqueue_generation carries an INLINE GRAPH (%d node(s)) — the app will submit it verbatim and skip its builder.",
                len(_action_graph),
            )
        # SETTINGS FILL (user decision 2026-11-27, seen live 2026-11-26 22:24):
        # the model sometimes writes full settings for the FIRST job of a batch
        # and only a prompt for the later jobs. Fill any MISSING setting from the
        # plan's own build_workflow settings first, then from the app default, so
        # a settings-less job never falls to the old Flux-era 28/7.0/dpmpp_2m/
        # karras. Skipped for recipe jobs (the recipe's stored graph owns them).
        if not action.get("recipe_id"):
            from backend.recipe_library import DEFAULT_IMAGE_SETTINGS as _DEF_IMG
            for _k in ("steps", "cfg", "sampler", "scheduler"):
                if params.get(_k) in (None, ""):
                    params[_k] = S.server_batch_settings.get(_k, _DEF_IMG[_k])
            if params.get("seed") is None and S.server_batch_settings.get("seed") is not None:
                params["seed"] = S.server_batch_settings["seed"]
            # PER-LORA STRENGTHS FILL (fix 2026-11-27, seen live 13:50): the AI
            # wrote lora_strengths on ONE job only, so the later jobs rebuilt
            # their graphs with NO strengths and every LoRA ran at the shared
            # 0.8 default (areola 0.8 instead of -10 = big areolas, saggy 0.8 =
            # saggy implants). Inherit the batch's lora_strengths from the plan's
            # own build_workflow settings so a job that omits them still renders
            # on the intended strengths.
            # MODEL-AWARE (2026-12-23, run 11): Krea2 still strengths had landed on a MiniMax video job.
            # Only LoRAs that are in THIS job's own model list are filled; a video-default job with no
            # LoRAs gets no fill at all.
            if not params.get("lora_strengths"):
                _fill_ls = S.server_batch_settings.get("lora_strengths")
                if isinstance(_fill_ls, dict) and _fill_ls:
                    _job_loras = {str(m.get("filename") or "") for m in models
                                  if isinstance(m, dict) and str(m.get("type") or "").lower() == "loras"}
                    _kept = {k: v for k, v in _fill_ls.items() if str(k) in _job_loras}
                    _skipped = [str(k) for k in _fill_ls if str(k) not in _job_loras]
                    if _kept:
                        params["lora_strengths"] = _kept
                    logger.info(
                        "[AgentLoop] LoRA strengths fill: %d filled (%s), %d skipped because this job does not use those LoRAs (%s).",
                        len(_kept), ", ".join(_kept) or "none", len(_skipped), ", ".join(_skipped[:6]) or "none",
                    )
        intent = str(action.get("intent") or "").strip()
        if intent:
            params["intent"] = intent
        # CIVITAI POST TITLE (user decision 2026-11-24): the plan puts a few
        # words on every generation step; it rides in params exactly like
        # intent so the generate endpoint writes it into the PNG and the
        # Civitai upload bridge can read it back.
        post_title = str(action.get("post_title") or "").strip()
        if post_title:
            params["post_title"] = post_title
        # JOB NAME (user decision 2026-12-22): a separate, specific name for the plan row and Outputs card; never sent to Civitai.
        job_name = str(action.get("job_name") or "").strip()
        if job_name:
            params["job_name"] = job_name
            logger.info("[Agent] Job name '%s' (Civitai post title '%s').", job_name, post_title)
        else:
            logger.info("[Agent] This generation step carries no job_name; the plan row and Outputs card fall back to the post title '%s'.", post_title)
        # EXPERIMENT COMPARISON FIELDS (user request 2026-09-24, Mods_to_make.md
        # "Now"): a comparison test tags its jobs with a shared group id, a
        # baseline/variant role, and the one-line tested variable. BLINDING
        # REMOVED (user decision 2026-09-25) — all experiment info is always
        # visible. These ride in the params like intent so the generate
        # endpoint writes them into the image's metadata + the experiment
        # history. Accept BOTH flat fields and a nested "experiment" dict
        # (defensive — the model may emit either shape). The per-image intent
        # field is UNCHANGED and still mandatory.
        _exp = dict(action.get("experiment") or {})
        _exp_group = str(_exp.get("group") or action.get("experiment_group") or "").strip()
        _exp_role = str(_exp.get("role") or action.get("experiment_role") or "").strip().lower()
        _exp_var = str(_exp.get("variable") or action.get("experiment_variable") or "").strip()
        if _exp_group and _exp_role in ("baseline", "variant", "confirm"):
            params["experiment_group"] = _exp_group
            params["experiment_role"] = _exp_role
            params["experiment_variable"] = _exp_var
            # RUN BATCHING (fix 2026-09-24, wrong-image bug): the agent run id
            # rides in params so the generate endpoint can record WHICH run
            # generated each experiment image. A reused group id across two
            # runs then can never mix the images in the experiment view.
            params["experiment_run_id"] = S.active_run_id
            logger.info(
                "[AgentLoop] enqueue_generation: experiment comparison job — group='%s' role=%s variable=%.80s run='%s'",
                _exp_group, _exp_role, _exp_var, S.active_run_id,
            )
        elif _exp_group or _exp_role or _exp_var:
            logger.warning(
                "[AgentLoop] enqueue_generation: incomplete experiment fields (group=%r role=%r) — comparison metadata SKIPPED; the image generates without a pair link.",
                _exp_group, _exp_role,
            )
        if not models and not action.get("recipe_id"):
            raise RuntimeError("enqueue_generation needs a models list (or a recipe_id) — a job with no models cannot generate.")
        # LONG-FORM 11: per-film cast gap-fill (LoRA / trigger word / face picture the AI left out of this shot's job)
        # and the per-plan video face swap override. Only fills gaps, never overrides.
        _cast_face = ""
        try:
            _lf_sess = get_session(S.active_run_id) if S.active_run_id else None
            _lf_extras = (_lf_sess.plan_extras if _lf_sess else {}) or {}
            if _lf_extras.get("cast"):
                _cast_face = _lf_cast_fill_job(
                    _lf_extras, params, models,
                    str(action.get("face_reference") or "").strip(), str(S.server_face_reference or "").strip())
            _vfs = _lf_extras.get("video_face_swap")
            if isinstance(_vfs, bool) and params.get("video_face_swap") is None:
                params["video_face_swap"] = _vfs
                logger.info("[LongForm] This job carries the plan's video_face_swap=%s (the plan overrides the app setting).", _vfs)
        except Exception as _lf_exc:
            logger.warning("[LongForm] Cast fill step failed (%s) - the job is queued as the AI wrote it.", _lf_exc)
        # LONG-FORM 12: a scene video job carries its shot (seconds, transition, model) + the script/title to the
        # film record. add_job reads and removes this helper key; it never reaches the render.
        try:
            if str(params.get("scene_group") or "").strip() and int(params.get("frames") or 0) > 0:
                _fx_sess = get_session(S.active_run_id) if S.active_run_id else None
                _fx = (_fx_sess.plan_extras if _fx_sess else {}) or {}
                _fx_shots = _lf_clean_shot_list(_fx.get("shot_list"))
                try:
                    _fx_idx = int(params.get("scene_index") or 0)
                except (TypeError, ValueError):
                    _fx_idx = 0
                _fx_shot = next((s for s in _fx_shots if s.get("shot") == _fx_idx), None)
                params["_film"] = {"shot": _fx_shot or {}, "script": str(_fx.get("script") or ""),
                                   "title": str(params.get("post_title") or "")}
        except Exception as _fx_exc:
            logger.warning("[Film] Could not attach the shot list entry to the job (%s) - the film record uses defaults.", _fx_exc)
        try:
            _enq_frames = int(params.get("frames") or 0)
            if _enq_frames > 81:
                from backend.video_segments import add_svi_models_for_job as _add_svi_enq
                _add_svi_enq(models, _enq_frames, int(params.get("_video_segment_frames") or 81), where="enqueue_generation")
            elif _enq_frames == 0:
                _is_vid_still = bool(str(params.get("scene_group") or "").strip())
                if not _is_vid_still and S.active_run_id:
                    _ar = get_session(S.active_run_id)
                    for _st in ((_ar.plan if _ar else None) or []):
                        _sa = (_st.get("action") or {}) if isinstance(_st, dict) else {}
                        if str(_sa.get("type") or "") == "enqueue_generation":
                            _sp = _sa.get("params") or {}
                            if int(_sp.get("frames") or 0) > 0 or _sa.get("use_video_default_models"):
                                _is_vid_still = True
                                break
                if _is_vid_still:
                    params["for_video"] = True
                    params["media_purpose"] = "video"
        except Exception as _svi_enq_exc:
            logger.warning("[VideoSeg] Could not add SVI/I2V models in enqueue_generation (%s).", _svi_enq_exc)
        job = await generation_queue.add_job(
            source="ai",
            models=models,
            params=params,
            recipe_id=str(action.get("recipe_id") or ""),
            workflow=str(action.get("workflow") or ""),
            run_id=S.active_run_id,
            reference_image=str(action.get("reference_image") or ""),
            face_reference=str(action.get("face_reference") or S.server_face_reference or _cast_face or ""),
            control_reference=str(action.get("control_reference") or S.server_control_reference or ""),
            # FACE IDENTITIES ("images with other people", user request 2026-10-02):
            # an action may name its own people; otherwise the run's attached
            # identities apply. Two identities put two real people in one image.
            face_identities=normalize_identities(
                action.get("face_identities") or S.server_face_identities
            ),
        )
        return f"Enqueued generation job {job.job_id} (position {generation_queue.pending_count(session_ctx.current())}) — the pod will generate it when its turn comes."

    if action_type == "use_recipe":
        # Queue the recipe's graph-referenced models AND record the selection.
        # CRITICAL (seen live 2026-08-29): terminate_pod resets PodState, which
        # CLEARS queued_models. So a plan of terminate -> use_recipe -> launch
        # must re-queue the recipe's models here, or launch_pod finds an empty
        # queue and refuses to start (the run stalled exactly there).
        recipe_id = str(action.get("value") or action.get("recipe_id") or "").strip()
        if not recipe_id:
            raise RuntimeError("use_recipe needs a recipe id.")
        from backend.recipe_library import get_recipe_full, load_library
        recipe = get_recipe_full(recipe_id)
        if not recipe:
            raise RuntimeError(f"Recipe '{recipe_id}' not found in the library.")
        lib_models = load_library().get("models", {})
        graph_files = recipe.get("graph_model_filenames") or []
        queued = runpod_manager.state.queued_models or []
        queued_names = {str(m.get("filename") or "").strip() for m in queued}
        added = 0
        for ref in recipe.get("models") or []:
            filename = str(ref.get("filename") or "").strip()
            if not filename:
                continue
            # Only queue models the recipe's graph actually loads (mirror of the
            # frontend queueGraphModels) so boots stay fast and cheap.
            if graph_files and filename not in graph_files:
                continue
            if filename in queued_names:
                continue
            lib_model = lib_models.get(filename) or {}
            url = str(lib_model.get("url") or ref.get("url") or "").strip()
            if not url:
                continue  # missing link — leave for the user/AI to complete
            mtype = str(ref.get("type") or lib_model.get("type") or "checkpoints")
            if mtype == "models":
                mtype = "checkpoints"
            queued.append({
                "type": mtype,
                "url": url,
                "filename": filename,
                "size_mb": float(lib_model.get("size_mb") or 0),
            })
            queued_names.add(filename)
            added += 1
        runpod_manager.state.queued_models = queued
        S.server_selected_recipe = recipe_id
        # QUEUE-STATE LOGGING (user mandate 2026-08-31): log the recipe's
        # resulting queue so a later mismatch 409 is diagnosable from the log.
        logger.info(
            "[AgentLoop] use_recipe %s '%s': queued %d graph-referenced model(s) — queue now %d model(s): %s",
            recipe_id, recipe.get("name") or recipe_id, added, len(queued),
            ", ".join(str(m.get("filename") or m.get("url", "").rsplit("/", 1)[-1]) for m in queued),
        )
        # Mirror the recipe's models into the Pod Control panel too.
        await _broadcast_model_queue()
        return f"Recipe '{recipe.get('name') or recipe_id}' selected — queued {added} graph-referenced model(s)."

    if action_type == "save_workflow":
        from backend.recipe_library import save_ai_workflow
        result = save_ai_workflow(
            name=str(action.get("name") or ""),
            graph=action.get("graph") or {},
            context=str(action.get("context") or ""),
            custom_nodes=action.get("custom_nodes") or [],
        )
        if isinstance(result, dict) and not result.get("ok", True) and result.get("error"):
            raise RuntimeError(result["error"])
        wid = result.get("workflow_id") if isinstance(result, dict) else ""
        return f"Workflow saved to the library ({wid})."

    if action_type == "build_workflow":

        # WORKFLOW↔MODEL-SET GUARANTEE (fix 2026-08-31, seen live 2026-08-30
        # 23:54:31): build a FRESH graph from the EXACT queued model files so
        # ComfyUI can never reject it with value_not_in_list. The graph's
        # loader inputs are literally the queued filenames, and the bootstrap
        # downloads exactly what is queued. Saves it to the library and makes
        # it the ACTIVE workflow for the next generate.
        from backend.recipe_library import build_workflow_from_models, save_ai_workflow, DEFAULT_IMAGE_SETTINGS as _DEF_IMG
        from backend.runpod_manager import runpod_manager
        models = [dict(m) for m in (runpod_manager.state.queued_models or [])]
        if not models:
            raise RuntimeError("No models are queued — build_workflow needs the queued model set to build a matching graph.")
        params = dict(action.get("params") or {})
        # STEPS/CFG/SEED FALLBACK TO THE FORM STATE (fix 2026-09-24, seen live
        # 21:18 run ag_1d163fc7f19e): the AI's build_workflow action often says
        # "Settings: 12 steps, CFG 1" in its REPLY prose but does not repeat
        # steps/cfg inside the action params. Meanwhile the generate step's
        # params come from the UI form (steps=25/cfg=7 — Flux-era HTML
        # defaults), and ComfyClient's parameter injection APPLIES those to the
        # finished workflow — overriding the 12/cfg-1 the workflow was built
        # with. Result: a 25-step cfg-7 render on a turbo model (~3 min of
        # sampling alone) blew the 5-minute cap. Fix: when the build action
        # itself does not carry steps/cfg/sampler/scheduler, fall back to the
        # CURRENT FORM STATE first, and only then to turbo-appropriate
        # defaults (12 steps, cfg 1, euler/normal) — never the Flux-era 28/7.
        _form = S.server_form_state or {}
        steps = int(params.get("steps") or _form.get("steps") or _DEF_IMG["steps"])
        cfg = float(params.get("cfg") or _form.get("cfg") or _DEF_IMG["cfg"])
        sampler = str(params.get("sampler") or _form.get("sampler") or _DEF_IMG["sampler"])
        scheduler = str(params.get("scheduler") or _form.get("scheduler") or _DEF_IMG["scheduler"])
        seed = int(params.get("seed") or _form.get("seed") or 0)
        # Record the batch's settings so a later settings-less enqueue job inherits them.
        # MERGE any strengths already set by use_default_models (user decision
        # 2026-11-30): build_workflow must not wipe the default stack's strengths.
        _batch_lora_strengths = params.get("lora_strengths")
        _existing_batch_ls = S.server_batch_settings.get("lora_strengths") if isinstance(S.server_batch_settings, dict) else {}
        _merged_batch_ls = dict(_existing_batch_ls) if isinstance(_existing_batch_ls, dict) else {}
        if isinstance(_batch_lora_strengths, dict):
            _merged_batch_ls.update(_batch_lora_strengths)
        S.server_batch_settings = {"steps": steps, "cfg": cfg, "sampler": sampler, "scheduler": scheduler, "seed": seed, "lora_strengths": _merged_batch_ls}
        denoise = float(params.get("denoise") or 1.0)
        graph = build_workflow_from_models(
            models=models,
            prompt=str(params.get("prompt") or ""),
            negative_prompt=str(params.get("negative_prompt") or ""),
            steps=steps,
            cfg=cfg,
            sampler=sampler,
            scheduler=scheduler,
            # RESOLUTION ALWAYS FOLLOWS THE MODEL (user mandate 2026-09-20):
            # 0 = let build_workflow_from_models use the SELECTED model's max
            # at 16:9 (Krea-2 -> 2K 2048x1152 since 2026-09-20).
            width=int(params.get("width") or 0),
            height=int(params.get("height") or 0),
            seed=seed,
            denoise=denoise,
        )
        wid = save_ai_workflow(
            name=str(action.get("name") or "AI-composed from queued models"),
            graph=graph,
            context=str(action.get("context") or "Built from the queued model set so the graph always matches the pod."),
            custom_nodes=action.get("custom_nodes") or [],
        )
        S.server_workflow_id = wid
        # KEEP FORM STATE IN SYNC (same fix): the generate step merges the form
        # state over its own params, so the form must carry the SAME values the
        # workflow was just built with — otherwise the UI's 25/7 defaults leak
        # back into the submitted graph via ComfyClient's parameter injection.
        for _k, _v in (("steps", steps), ("cfg", cfg), ("sampler", sampler), ("scheduler", scheduler), ("seed", seed)):
            S.server_form_state[_k] = _v
        logger.info(
            "[AgentLoop] build_workflow applied settings: steps=%s cfg=%s sampler=%s/%s (from action=%s form=%s defaults=only-if-missing).",
            steps, cfg, sampler, scheduler,
            {k: action.get("params", {}).get(k) for k in ("steps", "cfg", "sampler", "scheduler", "seed")},
            {k: (S.server_form_state or {}).get(k) for k in ("steps", "cfg")},
        )
        return f"Workflow built from the queued models and saved ({wid}) — it is now the active generation source."

    if action_type == "edit_workflow":
        from backend.recipe_library import edit_workflow as edit_lib_workflow
        result = edit_lib_workflow(str(action.get("workflow") or ""), action.get("edits") or [])
        if not result.get("ok"):
            raise RuntimeError(result.get("error") or "Workflow edit rejected.")
        return f"Workflow updated ({result.get('applied', 0)} field(s))."

    if action_type in ("edit_knowledge", "edit_guidelines", "edit_recipe_notes"):
        from backend.main import assistant_guidelines_apply, assistant_knowledge_apply
        payload = {
            "find": str(action.get("find") or ""),
            "replace": str(action.get("replace") or ""),
        }
        if action_type == "edit_knowledge":
            from backend.main import KnowledgeEditRequest
            req = KnowledgeEditRequest(**payload)
            res = await assistant_knowledge_apply(req)
            return str(res.get("message") or "Knowledge updated.")
        if action_type == "edit_recipe_notes":
            # USER-APPROVED RECIPE-NOTE EDIT (user mandate 2026-09-23): the AI
            # proposes recording a model's purpose (or other user-stated facts)
            # in a recipe's PERSONAL NOTES; the frontend shows the red/green
            # diff and the user approves before this runs.
            from backend.recipe_library import update_recipe_notes
            res = update_recipe_notes(
                str(action.get("recipe_id") or ""),
                str(action.get("find") or ""),
                str(action.get("replace") or ""),
            )
            if not res.get("ok"):
                raise RuntimeError(res.get("error") or "Recipe note edit rejected.")
            return f"Recipe notes updated ({res.get('recipe_id')})."
        if action_type == "edit_model_notes":
            # USER-APPROVED MODEL-KNOWLEDGE EDIT (user-approved plan 2026-09-23,
            # plans/model_knowledge_plan.md): the AI proposes recording what a
            # model/LoRA is FOR (purpose, use_when, strengths/weaknesses,
            # comparisons) or structured facts (works_with / conflicts_with /
            # recommended_strength / confidence) ON THE MODEL RECORD, so lessons
            # follow the model across recipes. The frontend shows the red/green
            # diff and the user approves before this runs. Text fields use
            # find/replace; structured fields set "value" wholesale.
            from backend.recipe_library import update_model_notes, set_model_knowledge_field
            if action.get("value") is not None:
                res = set_model_knowledge_field(
                    str(action.get("filename") or ""),
                    str(action.get("field") or ""),
                    action.get("value"),
                )
            else:
                res = update_model_notes(
                    str(action.get("filename") or ""),
                    str(action.get("field") or ""),
                    str(action.get("find") or ""),
                    str(action.get("replace") or ""),
                )
            if not res.get("ok"):
                raise RuntimeError(res.get("error") or "Model knowledge edit rejected.")
            return f"Model knowledge updated ({res.get('filename')} field {res.get('field')})."
        payload["episodes"] = [str(e) for e in (action.get("episodes") or [])]
        from backend.main import GuidelinesEditRequest
        req = GuidelinesEditRequest(**payload)
        res = await assistant_guidelines_apply(req)
        return str(res.get("message") or "Guidelines updated.")

    if action_type == "record_feedback":
        from backend.main import TrackingFeedbackRequest, tracking_feedback
        req = TrackingFeedbackRequest(
            output=str(action.get("output") or ""),
            note=str(action.get("note") or ""),
        )
        await tracking_feedback(req)
        return "Feedback recorded."

    if action_type == "update_preferences":
        from backend.main import TrackingPrefsRequest, tracking_preferences
        req = TrackingPrefsRequest(preferences=dict(action.get("preferences") or {}))
        await tracking_preferences(req)
        return "Preferences updated."

    if action_type == "add_listener":
        from backend.agent_listeners import add_listener
        listener = add_listener(dict(action.get("condition") or {}), str(action.get("response") or ""))
        return f"Listener registered ({listener.get('id')})."

    if action_type == "remove_listener":
        from backend.agent_listeners import remove_listener
        res = remove_listener(str(action.get("listener_id") or ""))
        if not res.get("ok"):
            raise RuntimeError(res.get("error") or "Could not remove the listener.")
        return "Listener removed."

    if action_type == "rebuild_image":
        from backend.main import image_rebuild
        await image_rebuild()
        return "ComfyUI base image rebuild started in the background."

    if action_type == "set_disk":
        S.server_disk_gb_value = max(int(action.get("disk_gb") or action.get("value") or 30), 10)
        return f"Container disk set to {S.server_disk_gb_value} GB for the next launch."

    if action_type == "delete_recipe":
        from backend.recipe_library import delete_recipe
        recipe_id = str(action.get("recipe_id") or action.get("value") or "")
        result = delete_recipe(recipe_id)
        if not result.get("ok"):
            raise RuntimeError(result.get("error") or "Could not delete the recipe.")
        return f"Recipe '{recipe_id}' deleted."

    if action_type == "import_recipe":
        from backend.recipe_library import add_recipe
        recipe = dict(action.get("recipe") or {})
        recipe_id = add_recipe(recipe)
        return f"Recipe imported ({recipe_id})."

    if action_type == "train_lora":
        # LORA CREATION (user decision 2026-11-26): the agent starts a paid
        # training run. The LoRA-creation conversation IS the consent — NO
        # approval card (train_lora is NOT in GUARDED_ACTIONS). Photos are stored
        # reference-image filenames (the user's attachments); start_training
        # resolves them from EITHER store.
        # VISION HARD-BLOCK (user decision 2026-11-26): the AI must be able to SEE
        # the training images to audit them, so a text-only model may not train.
        from backend.main import _active_model_sees_images
        if not _active_model_sees_images():
            raise RuntimeError(
                "The selected AI model cannot see images, so I cannot audit the training set. "
                "Pick a vision-capable model first, then ask me to train again."
            )
        from backend.lora_training import start_training
        _photos = [str(p).strip() for p in (action.get("photos") or action.get("photo_filenames") or []) if str(p).strip()]
        _caps = [str(c or "").strip() for c in (action.get("captions") or [])]
        _tgt = action.get("target") if isinstance(action.get("target"), dict) else {}
        _tgt_kind = str(action.get("target_kind") or _tgt.get("kind") or "").strip()
        _tgt_id = str(action.get("target_id") or _tgt.get("id") or "").strip()
        _res = await start_training(
            name=str(action.get("name") or "").strip(),
            photo_filenames=_photos,
            trigger_word=str(action.get("trigger_word") or "").strip(),
            caption=str(action.get("caption") or "").strip(),
            steps=int(action.get("steps") or 2000),
            captions=_caps,
            lora_type=str(action.get("lora_type") or "").strip(),
            target_kind=_tgt_kind,
            target_id=_tgt_id,
            base_model=str(action.get("base_model") or "").strip(),
            note=str(action.get("note") or "").strip(),
            started_by="agent",
        )
        if not _res.get("ok"):
            raise RuntimeError(str(_res.get("error") or "Could not start the LoRA training."))
        return (
            f"LoRA training started ({_res.get('run_id')}) from {len(_photos)} photo(s) — "
            "the GPU is auto-picked and the pod is launching. Track it in the Training pods panel."
        )

    if action_type == "generate_training_set":
        # SHARED-SKELETON TRAINING SET (user decision 2026-11-26): ONE action
        # holds the SHARED models + params ONCE, plus a short list of coverage
        # entries. The app expands it into one queued job per entry, so the model
        # + param block is written once instead of once per image (a big cut in
        # output size for a 15-30 image training set). Each entry is tagged with
        # its coverage role/intent so the image carries its own note.
        models = [dict(m) for m in (action.get("models") or [])]
        base_params = dict(action.get("params") or {})
        entries = action.get("entries") or action.get("shots") or []
        if not models:
            raise RuntimeError("generate_training_set needs a shared models list.")
        if not isinstance(entries, list) or not entries:
            raise RuntimeError("generate_training_set needs a non-empty 'entries' list of coverage shots.")
        # BATCH OF 6 (user decision 2026-11-26): the user sends a whole batch back in
        # ONE message for the AI to audit, and the vision limit is 6 pictures per
        # request — so a training batch is capped at 6. Extra entries are NOT queued;
        # the reply tells the AI to emit the next batch.
        _deferred = 0
        if len(entries) > 6:
            _deferred = len(entries) - 6
            logger.warning(
                "[AgentLoop] generate_training_set had %d entries — queued the first 6, %d left for the next batch.",
                len(entries), _deferred,
            )
            entries = entries[:6]
        group = str(action.get("group") or action.get("experiment_group") or "").strip()
        # LORA TRAINING-SET MARKER (user decision 2026-11-26): every image this
        # action queues is tagged so the gallery's "LoRA Training" tab can show it.
        _tset_group = group or "training"
        # ORIGINAL REFERENCE IN THE SET (user decision 2026-11-26): when the set is
        # built from a specific reference picture, the ORIGINAL (non-cropped) picture is
        # the most detailed, most real image of the person — always copy it into the set
        # (tagged with the group) so it can be trained on too. The CROP is swap-only and
        # is never added.
        _ref_name = str(action.get("reference_image") or action.get("face_reference") or "").strip()
        if _ref_name:
            try:
                import shutil as _shutil
                import time as _time
                from pathlib import Path as _Path
                from backend.reference_images import resolve_reference_path as _rrp
                from backend.data_paths import data_dir as _dd
                from backend.image_metadata import write_training_set_metadata as _wts
                _src = _rrp(_ref_name)
                if _src and _src.is_file():
                    _day = _Path(_dd()) / "outputs" / _time.strftime("%Y-%m-%d")
                    _day.mkdir(parents=True, exist_ok=True)
                    _dst = _day / f"{_time.strftime('%H%M%S')}_{_src.name}"
                    if not _dst.exists():
                        _shutil.copyfile(_src, _dst)
                    _wts(_dst, _tset_group)
                    logger.info("[AgentLoop] generate_training_set: added the ORIGINAL reference '%s' to the training set as '%s'.", _ref_name, _dst.name)
            except Exception as _ref_exc:
                logger.warning("[AgentLoop] generate_training_set: could not add the original reference to the set (%s).", _ref_exc)
        base_seed = action.get("base_seed")
        added = 0
        for i, entry in enumerate(entries):
            entry = entry if isinstance(entry, dict) else {"prompt": str(entry)}
            prompt = str(entry.get("prompt") or entry.get("prompt_add") or "").strip()
            params = dict(base_params)
            if prompt:
                base_prompt = str(params.get("prompt") or "").strip()
                params["prompt"] = (base_prompt + " " + prompt).strip() if base_prompt else prompt
            seed = entry.get("seed")
            if seed is None and base_seed is not None:
                try:
                    seed = int(base_seed) + i
                except (TypeError, ValueError):
                    seed = None
            if seed is not None:
                params["seed"] = seed
            role = str(entry.get("role") or entry.get("shot") or f"shot-{i + 1}").strip()
            intent = str(entry.get("intent") or entry.get("caption") or role).strip()
            params["intent"] = intent
            params["training_set"] = _tset_group
            if group:
                params["experiment_group"] = group
                params["experiment_role"] = "variant"
                params["experiment_variable"] = str(action.get("variable") or "training coverage").strip()
                params["experiment_run_id"] = S.active_run_id
            await generation_queue.add_job(
                source="ai", models=models, params=params,
                recipe_id="", workflow="", run_id=S.active_run_id,
                reference_image=str(action.get("reference_image") or ""),
                face_reference=str(action.get("face_reference") or S.server_face_reference or ""),
                control_reference=str(action.get("control_reference") or S.server_control_reference or ""),
                face_identities=normalize_identities(action.get("face_identities") or S.server_face_identities),
            )
            added += 1
        _msg = f"Queued {added} training image(s) (group '{group or 'training'}') — the pod generates them in order and the set stays up until it drains."
        if _deferred:
            _msg += f" {_deferred} more entry(ies) were NOT queued — a batch is capped at 6. Emit the NEXT batch of up to 6 now."
        return _msg

    # CHARACTERS & BODY TYPES (2026-09-27, Mods_to_make.md line 11): the AI can
    # propose creating/editing a saved character or body type. These are
    # approval-required (permanent changes) — see GUARDED_ACTIONS.
    if action_type == "create_character":
        from backend.characters import create_character
        # DEFENSIVE (2026-09-27, seen live): the AI sometimes emits the create
        # definition under "changes" (the edit shape) or at the top level instead
        # of under "character" — normalize so a wrong shape never saves a blank
        # record.
        payload = action.get("character")
        if not isinstance(payload, dict):
            payload = action.get("changes") if isinstance(action.get("changes"), dict) else None
        if not isinstance(payload, dict):
            payload = {k: v for k, v in action.items() if k not in ("type", "id", "character", "body_type", "changes")}
            logger.warning("[AgentLoop] create_character action had no 'character' object — normalized from the top-level fields.")
        rec = create_character(payload)
        return f"Character created: {rec.get('name')} (id={rec.get('id')})."

    if action_type == "edit_character":
        from backend.characters import update_character
        cid = str(action.get("id") or action.get("character_id") or "").strip()
        # DEFENSIVE (2026-09-27, seen live): the AI sometimes emits the id under
        # "character" and the change as a find/replace pair (the `edit` action's
        # shape). Accept both so a wrong shape never silently fails.
        if not cid and isinstance(action.get("character"), str):
            cid = action["character"].strip()
        payload = action.get("changes")
        if not isinstance(payload, dict):
            payload = action.get("character") if isinstance(action.get("character"), dict) else {}
        if not payload and (action.get("find") is not None or action.get("replace") is not None):
            payload = {"appearance": action.get("replace") or action.get("find") or ""}
        rec = update_character(cid, payload)
        if rec is None:
            raise RuntimeError(f"Character '{cid}' not found.")
        return f"Character updated: {rec.get('name')} (v{rec.get('version')})."

    if action_type == "create_body_type":
        from backend.body_types import create_body_type
        # DEFENSIVE (2026-09-27, seen live): normalize the create definition the
        # same way as create_character (nested / "changes" / top-level).
        payload = action.get("body_type")
        if not isinstance(payload, dict):
            payload = action.get("changes") if isinstance(action.get("changes"), dict) else None
        if not isinstance(payload, dict):
            payload = {k: v for k, v in action.items() if k not in ("type", "id", "character", "body_type", "changes")}
        rec = create_body_type(payload)
        return f"Body type created: {rec.get('name')} (id={rec.get('id')})."

    if action_type == "edit_body_type":
        from backend.body_types import update_body_type
        bid = str(action.get("id") or action.get("body_type_id") or "").strip()
        # DEFENSIVE (2026-09-27, seen live): accept the id under "body_type" and a
        # find/replace pair (the `edit` action's shape) so a wrong shape never
        # silently fails.
        if not bid and isinstance(action.get("body_type"), str):
            bid = action["body_type"].strip()
        payload = action.get("changes")
        if not isinstance(payload, dict):
            payload = action.get("body_type") if isinstance(action.get("body_type"), dict) else {}
        if not payload and (action.get("find") is not None or action.get("replace") is not None):
            payload = {"physique": action.get("replace") or action.get("find") or ""}
        rec = update_body_type(bid, payload)
        if rec is None:
            raise RuntimeError(f"Body type '{bid}' not found.")
        return f"Body type updated: {rec.get('name')} (v{rec.get('version')})."

    if action_type == "request_raw_access":
        from backend.assistant import load_knowledge
        try:
            from backend.model_tracking import get_summary
            digest = json.dumps(get_summary(), ensure_ascii=False)[:4000]
        except Exception:
            digest = "(tracking unavailable)"
        return f"[RAW DATA ACCESS — the user APPROVED your request]\n{digest}\n(scope: {action.get('scope') or 'recent tracking'})"

    if action_type == "save_reference":
        # AGENT-PROPOSED SAVED REFERENCE (user report 2026-11-27): the agent
        # proposes saving a picture; the user approves (and may EDIT the title,
        # description and category) via the frontend card, which calls
        # /api/saved-references directly. This server-side handler exists so the
        # action never crashes a plan or a self-correct round.
        from backend.saved_references import save_saved_reference
        from backend.reference_images import resolve_reference_path
        _src_kind = str(action.get("source") or "output").strip().lower()
        _src_name = str(action.get("name") or action.get("filename") or "").strip()
        if not _src_name:
            raise RuntimeError("save_reference needs the image's filename in 'name'.")
        _raw = b""
        _stored_name = ""
        if _src_kind == "output":
            from backend.main import _resolve_output_file
            _p = _resolve_output_file(_src_name)
            _raw = _p.read_bytes()
            _stored_name = _p.name
        else:
            _p = resolve_reference_path(_src_name)
            if not _p:
                raise RuntimeError(f"Reference image '{_src_name}' was not found.")
            _raw = _p.read_bytes()
            _stored_name = _p.name
        _res = save_saved_reference([(_raw, _stored_name)] if _raw else [], str(action.get("title") or ""), str(action.get("description") or ""), str(action.get("category") or ""))
        if not _res.get("ok"):
            raise RuntimeError(f"The reference could not be saved: {_res.get('reason') or 'unknown'}")
        return f"Saved reference '{action.get('title') or _stored_name}'."

    raise RuntimeError(f"AgentLoop cannot execute action type '{action_type}' server-side.")


# Module-level server-side launch state (mirror of the frontend's form inputs,
# so a backend-driven plan does not depend on the DOM).
# BUG-#5b (live-confirmed 2026-09-02): _server_disk_gb_value must exist at
# module level so launch_pod can read the value the set_disk action set.
# The workflow the agent last built/selected server-side (build_workflow /
# set_workflow). Used as the generate source when no recipe is active.
# RUN ATTRIBUTION (generation queue, 2026-09-21): the run currently executing
# backend actions. enqueue_generation tags its jobs with this so the queue
# panel can show which agent run queued each job.
# CURRENT FORM STATE (fix 2026-09-20, seen live 16:37 experiment run): the
# frontend sends the full form state (prompt/steps/seed/...) with every
# form-fill ack. _execute_generate merges it into the generate payload's
# params so set_prompt/set_steps/set_seed actually change the submitted
# graph — previously every generation reused the workflow's baked-in
# baseline (the 4 identical experiment images).
# BATCH SETTINGS (user decision 2026-11-27): the settings the plan's OWN
# build_workflow step was built with (steps/cfg/sampler/scheduler/seed). A
# settings-less enqueue_generation job inherits THESE before any fixed default,
# so a multi-image batch where the model dropped the settings from the later
# jobs still renders on the batch's intended settings.
# USER GPU CONTROL (user mandate 2026-08-31): the GPU the USER selected in the
# dashboard dropdown, passed into start_agent_run. The AI can NEVER change it.
# Empty = the user left it on auto — the app auto-picks (VRAM-aware).

# PERSISTED TOGGLE (2026-09-22, user request): the user's "Use pre-built
# ComfyUI image" choice, sent by the frontend with every agent run. The AI can
# NEVER change it — launch_pod uses ONLY this value (default False = the
# classic full-bootstrap flow).

# STRICT GPU MODE (user report 2026-09-24 "it still switched the GPU"): the
# user's "Use ONLY my picked GPU" choice, persisted in the frontend and sent
# with every agent run. When ON and the user picked a GPU, the deploy ladder is
# restricted to that pick — a sold-out pick FAILS honestly instead of silently
# deploying another GPU. The AI can NEVER change it.

# FACE REFERENCE (Stage 2, user request 2026-10-02): the stored filename of a
# picture whose FACE is swapped onto the generated image (ReActor post-process).
# Sent with every agent run; a generation action may name its own. Empty = no
# face swap.

# FACE IDENTITIES (user request 2026-10-02, "images with other people"): the
# stored filenames of the REAL PEOPLE to place in the generated image, in
# face-slot order (the first picture goes on the first face, the second on the
# second face, and so on). Sent with every agent run; a generation action may
# name its own. Empty list = no identities. See backend/face_identity.py.

# CONTROL REFERENCE (Stage 4, user request 2026-10-02): the stored filename of
# a picture whose POSE the generation follows (Krea-2 pose ControlNet). Sent
# with every agent run; a generation action may name its own. Empty = no pose
# control.

# FACE-SWAP ORDERING (user decision 2026-11-26): True when the run's PLAN names a
# face reference/identities ANYWHERE, even in a step that runs AFTER launch_pod.
# The pod needs the ReActor node pack + face files AT BOOT; scanning the whole plan
# up front means the step order can never leave the pod without ReActor (seen live
# 2026-11-26: launch_pod came before the training step's face_reference and the job
# 409'd with "ComfyUI is missing 1 custom node(s): ReActorFaceSwap").

# PARALLEL SESSIONS: one value per chat session of everything above, plus the early-pod
# record and the run currently executing backend actions.
S = session_ctx.PerSession(
    "agent_loop",
    server_custom_nodes_list=list,
    server_disk_gb=lambda: 30,
    server_disk_gb_value=lambda: 30,
    server_selected_recipe=str,
    server_workflow_id=str,
    active_run_id=str,
    server_form_state=dict,
    server_batch_settings=dict,
    server_user_gpu_id=str,
    server_use_baked_image=bool,
    server_strict_gpu=bool,
    server_face_reference=str,
    server_face_identities=list,
    server_control_reference=str,
    server_plan_needs_face=bool,
    server_expected_queue_size=lambda: 1,
    early_pod=_new_early_pod,
)


def reset_agent_context() -> None:
    """Reset the server-side agent launch state (fix 2026-09-22, user mandate).

    Called on Clear Chat and on pod termination so a new conversation starts
    from a TRULY fresh state — no stale form state, workflow id, or recipe
    selection leaks into the next run (seen live 2026-09-21: after a pod
    terminated, the AI's snapshot still showed the old models as queued and
    the next generation skipped add_model, then build_workflow failed with
    "No models are queued").
    """
    S.server_form_state = {}
    S.server_batch_settings = {}
    S.server_workflow_id = ""
    S.server_selected_recipe = ""
    # FACE IDENTITIES (user request 2026-10-02): a stale identity list would put
    # the WRONG real person into the next image, so it is always cleared here.
    S.server_face_identities = []
    S.server_plan_needs_face = False
    S.server_expected_queue_size = 1
    logger.info("[AgentLoop] Agent context reset (form state, workflow, recipe, face identities cleared).")


def _server_custom_nodes() -> list[str]:
    return list(S.server_custom_nodes_list)


def _server_custom_nodes_append(url: str) -> None:
    if url and url not in S.server_custom_nodes_list:
        S.server_custom_nodes_list.append(url)


def _server_disk_gb_getter() -> int:
    return S.server_disk_gb_value


async def _execute_generate(action: dict[str, Any]) -> str:
    """Run a generation against the pod and OBSERVE the output (or the exact
    error), mirroring the frontend's waitForGenerationDone behavior."""
    from backend.runpod_manager import runpod_manager
    from backend.assistant import get_last_generation_error
    from backend.main import (
        GenerateRequest,
        generate as generate_endpoint,
        _relay_boot_progress,
        _relay_boot_stage,
        _relay_pod_ready,
    )

    # WAIT-FOR-READY GUARANTEE (user report 2026-08-29): the agent must fire
    # generate once ComfyUI is up, not error out if the pod is still booting.
    # If a pod is running/creating/starting, wait for ComfyUI readiness (up to
    # ~15 min) before submitting. Only hard-fail if there is genuinely no pod.
    if runpod_manager.state.status in ("running", "creating", "starting"):
        if not runpod_manager.state.comfy_ready:
            logger.info("[AgentLoop] Generate requested but ComfyUI is not ready yet (status=%s) — waiting for it to come up before generating.", runpod_manager.state.status)
            # BOOT-PROGRESS RELAY (fix 2026-09-20, seen live 17:15 run): the
            # agent's generate path used to wait BLIND (no on_progress) — no
            # download progress and NO STALL POPUP during a slow boot (the user
            # watched a 1-2 MB/s download crawl for 10+ minutes with no window).
            # Pass the shared relay so the Live Progress panel + stall popup
            # work here exactly like the pod-start path.
            # UI MERGE (2026-09-24): on_boot drives the four boot lights and the
            # guarded pod-ready broadcast fires the same "Pod is ready" toast
            # the manual Launch Pod path shows.
            ready = await runpod_manager.wait_until_comfy_ready(timeout=900.0, on_boot=_relay_boot_stage, on_progress=_relay_boot_progress)
            if not ready:
                raise RuntimeError("ComfyUI did not become ready in time — generation cancelled.")
            await _relay_pod_ready(True)
            logger.info("[AgentLoop] ComfyUI is ready — proceeding with generation.")
    elif runpod_manager.state.status != "running":
        # AUTO-LAUNCH RECOVERY (fix 2026-09-22, seen live 16:18 run): the AI's
        # plan omitted launch_pod, so generate ran with the pod offline and the
        # step failed "Pod is not running (status: offline)". The self-correct
        # round-trips could not recover within the 5-minute budget. When models
        # ARE queued (the plan's add_model steps ran), LAUNCH THE POD HERE and
        # wait for ComfyUI — generate then proceeds on the same call.
        _queued_now = [dict(m) for m in (runpod_manager.state.queued_models or [])]
        if _queued_now:
            logger.warning(
                "[AgentLoop] generate: pod is %s but %d model(s) are queued — launching the pod automatically (the plan omitted launch_pod).",
                runpod_manager.state.status, len(_queued_now),
            )
            _launch_action = {"type": "launch_pod"}
            await _execute_backend_action(_launch_action)
            logger.info("[AgentLoop] generate: pod launch started — waiting for ComfyUI readiness before submitting.")
            ready = await runpod_manager.wait_until_comfy_ready(timeout=900.0, on_boot=_relay_boot_stage, on_progress=_relay_boot_progress)
            if not ready:
                raise RuntimeError("ComfyUI did not become ready in time — generation cancelled.")
            await _relay_pod_ready(True)
            logger.info("[AgentLoop] generate: ComfyUI is ready — proceeding with generation.")
        else:
            raise RuntimeError(
                f"Pod is not running (status: {runpod_manager.state.status}). Launch the pod first — a pod must be running before generating."
            )

    # PRE-GENERATE MODEL VERIFICATION (seen live 2026-08-29): the pod booted
    # with the checkpoint + LoRAs but the diffusion model and text encoder were
    # MISSING (empty [] lists), so every generate failed with value_not_in_list.
    # Before submitting, resolve the graph's required model files and confirm
    # each is visible on the pod (waiting for ComfyUI's folder scan to catch
    # up). Fail with a clear message naming the missing file instead of a
    # doomed 400.
    try:
        from backend.comfy_client import ComfyClient
        from backend.recipe_library import get_recipe_full, get_workflow_full
        from backend.main import _LOADER_FIELD_TYPE
        recipe_id = str(action.get("recipe_id") or S.server_selected_recipe or "")
        workflow = None
        if recipe_id:
            recipe = get_recipe_full(recipe_id)
            workflow = (recipe or {}).get("workflow_graph")
        if not workflow:
            # PREFER the server-side built/selected workflow (fix 2026-08-31,
            # seen live 00:24 run): the AI built a fresh workflow via
            # build_workflow (wf_192395223a45c8d9) but the plan's generate step
            # still carried a STALE workflow id (wf_900e844370777fd4), so the
            # freshly-built workflow was ignored and the old one was submitted.
            # The server-side _server_workflow_id is authoritative when set.
            wf = get_workflow_full(str(S.server_workflow_id or action.get("workflow") or _server_workflow_name()))
            workflow = (wf or {}).get("graph")
        if workflow:
            required: dict[str, list[str]] = {}
            for node in workflow.values():
                if not isinstance(node, dict):
                    continue
                for field, mtype in _LOADER_FIELD_TYPE.items():
                    val = (node.get("inputs", {}) or {}).get(field)
                    if isinstance(val, str) and val.strip():
                        base = val.replace("\\", "/").rsplit("/", 1)[-1].strip()
                        if base.lower().endswith((".safetensors", ".ckpt", ".pt", ".pth", ".bin", ".sft", ".gguf")):
                            required.setdefault(mtype, []).append(base)
            if required:
                client = ComfyClient(runpod_manager.state.proxy_base_url)
                missing = []
                for mtype, files in required.items():
                    visible = await client.list_models_by_type(mtype)
                    visible_lower = {f.lower() for f in visible}
                    for f in files:
                        if f.lower() not in visible_lower:
                            missing.append(f"{f} ({mtype})")
                # LIVE-DOWNLOAD WAIT (fix 2026-09-01, seen live 00:14 run): a
                # model added to a RUNNING pod via add_model downloads in the
                # background. ComfyUI's /object_info folder scan lags the file
                # write by a moment, so a just-queued download may not be
                # visible yet. Wait up to 60 s for the missing files to appear
                # before failing — the download may still be in flight.
                if missing:
                    import time as _time
                    deadline = _time.time() + 60
                    while missing and _time.time() < deadline:
                        await asyncio.sleep(10)
                        still_missing = []
                        for mtype, files in required.items():
                            visible = await client.list_models_by_type(mtype)
                            visible_lower = {f.lower() for f in visible}
                            for f in files:
                                if f.lower() not in visible_lower:
                                    still_missing.append(f"{f} ({mtype})")
                        missing = still_missing
                        if missing:
                            logger.info("[AgentLoop] Pre-generate model check: still waiting for %d model(s) to appear on the pod: %s", len(missing), ", ".join(missing))
                await client.close()
                if missing:
                    raise RuntimeError(
                        "The pod is missing model(s) the workflow needs: " + ", ".join(missing) +
                        ". The downloads may have failed or not finished. The agent should re-queue the recipe's models and relaunch, or complete the missing download links."
                    )
                logger.info("[AgentLoop] Pre-generate model check passed: %d required model(s) visible on the pod.", sum(len(v) for v in required.values()))
    except RuntimeError:
        raise
    except Exception as exc:
        logger.warning("[AgentLoop] Pre-generate model check could not run (%s) — proceeding anyway.", exc)

    # FORM-STATE INJECTION (fix 2026-09-20, seen live 16:37 experiment run):
    # the frontend sends the CURRENT form state (prompt/steps/seed/...) with
    # every form-fill ack. Merge it into the generate params so the endpoint's
    # parameter injection applies the LATEST values to the stored workflow —
    # without this, set_prompt/set_steps only filled the form and every
    # generation reused the workflow's baked-in baseline (the 4 IDENTICAL
    # experiment images, all 1337.3 KB). Explicit action params win over the
    # form state; a "resolution" string ("WxH") is converted to width/height.
    _params = dict(action.get("params") or {})
    for _k, _v in S.server_form_state.items():
        _params.setdefault(_k, _v)
    # EXPERIMENT INTENT (user mandate 2026-09-20): the AI's experiment plan
    # puts a 1-2 sentence "intent" on each generate step (what THIS test
    # changes and what to look for). Pass it through so the endpoint can save
    # it into the image's metadata + tracking record, and the Details/Rate
    # panes can show it when the user rates the test image.
    if action.get("intent"):
        _params["intent"] = str(action.get("intent"))
    # CIVITAI POST TITLE (user decision 2026-11-24): the legacy generate path
    # carries the same top-level field so the title is saved either way.
    if action.get("post_title"):
        _params["post_title"] = str(action.get("post_title"))
    if action.get("job_name"):
        _params["job_name"] = str(action.get("job_name"))
    # EXPERIMENT COMPARISON FIELDS (user request 2026-09-24): the legacy
    # generate path carries the same comparison tags as enqueue_generation
    # (group / role / variable) so a comparison run through either path
    # lands in the experiment history + Experiment Viewer. BLINDING REMOVED
    # (user decision 2026-09-25) — all experiment info is always visible.
    _exp = dict(action.get("experiment") or {})
    _exp_group = str(_exp.get("group") or action.get("experiment_group") or "").strip()
    _exp_role = str(_exp.get("role") or action.get("experiment_role") or "").strip().lower()
    _exp_var = str(_exp.get("variable") or action.get("experiment_variable") or "").strip()
    if _exp_group and _exp_role in ("baseline", "variant", "confirm"):
        _params["experiment_group"] = _exp_group
        _params["experiment_role"] = _exp_role
        _params["experiment_variable"] = _exp_var
        # RUN BATCHING (fix 2026-09-24, wrong-image bug): same as the
        # enqueue path — the run id identifies the experiment batch.
        _params["experiment_run_id"] = S.active_run_id
        logger.info(
            "[AgentLoop] generate: experiment comparison job — group='%s' role=%s variable=%.80s run='%s'",
            _exp_group, _exp_role, _exp_var, S.active_run_id,
        )
    _res = str(_params.get("resolution") or "").strip().lower()
    if _res and "x" in _res and "width" not in _params and "height" not in _params:
        _w, _, _h = _res.partition("x")
        try:
            _params["width"] = int(float(_w))
            _params["height"] = int(float(_h))
        except (TypeError, ValueError):
            pass
    payload = {
        # PREFER the server-side built/selected workflow (fix 2026-08-31, seen
        # live 00:24 run): the plan's generate step can carry a STALE workflow
        # id from before the AI built its own. _server_workflow_id is
        # authoritative when set.
        "workflow": str(S.server_workflow_id or action.get("workflow") or _server_workflow_name()),
        "recipe_id": str(action.get("recipe_id") or S.server_selected_recipe or ""),
        "params": _params,
    }
    # WORKFLOW-SOURCE ATTRIBUTION (user mandate 2026-08-31): log exactly which
    # workflow/recipe the agent is about to submit and WHY it was chosen, so a
    # "wrong workflow was used" failure is diagnosable from the log alone.
    # _server_workflow_id is the agent's own build_workflow/set_workflow result;
    # action.get("workflow") is the plan step's (possibly stale) field.
    logger.info(
        "[AgentLoop] generate source: workflow=%s (server-side active=%s, plan-step field=%s, fallback=%s) recipe_id=%s",
        payload["workflow"],
        S.server_workflow_id or "(none)",
        str(action.get("workflow") or "(none)"),
        _server_workflow_name(),
        payload["recipe_id"] or "(none)",
    )
    before_error = get_last_generation_error()
    req = GenerateRequest(**payload)
    try:
        result = await generate_endpoint(req)
    except Exception as exc:
        # The endpoint already records the error for the assistant snapshot.
        raise RuntimeError(f"Generation rejected: {exc}") from exc

    prompt_id = str(result.get("prompt_id") or "")
    return await _observe_generation(prompt_id, before_error)


async def _observe_generation(prompt_id: str, before_error: str) -> str:
    """Wait for the generation to produce a new output (or surface the error)."""
    from backend.config import OUTPUT_DIR
    from backend.assistant import get_last_generation_error

    def newest_output() -> str | None:
        try:
            files = [
                (f, f.stat().st_mtime_ns)
                for f in OUTPUT_DIR.rglob("*") if f.is_file()
            ]
            if not files:
                return None
            files.sort(key=lambda x: x[1], reverse=True)
            return files[0][0].name
        except Exception:
            return None

    before = newest_output()
    deadline = asyncio.get_running_loop().time() + 600
    while asyncio.get_running_loop().time() < deadline:
        if get_last_generation_error() and get_last_generation_error() != before_error:
            raise RuntimeError(f"Generation failed: {get_last_generation_error()}")
        after = newest_output()
        if after and after != before:
            # VIDEO OUTPUTS (2026-11-23): a video generation's output is an
            # .mp4 — say so instead of calling it an image.
            if str(after).lower().endswith((".mp4", ".webm", ".mov", ".m4v")):
                return f"Video saved: {after}"
            return f"Image saved: {after}"
        await asyncio.sleep(5)
    raise RuntimeError("Generation did not produce an output in time.")


def _server_workflow_name() -> str:
    """Default workflow name — the agent's last built/selected workflow, else
    the library's first workflow."""
    if S.server_workflow_id:
        return S.server_workflow_id
    try:
        from backend.recipe_library import load_library
        wf = load_library().get("workflows", {})
        if wf:
            first = next(iter(wf.values()))
            return str(first.get("id") or first.get("name") or "")
    except Exception:
        pass
    return ""


# ------------------------------------------------------------------ Step routing

async def _execute_step(session: AgentSession, step: dict[str, Any]) -> str:
    """Execute one plan step, routing between backend-executable and form-bridge."""
    action = step.get("action") or (step if (step.get("type")) else {})
    action_type = str(action.get("type") or "")
    if not action_type:
        raise RuntimeError("Plan step has no action type.")

    # Track the server-side workflow selection so a later generate uses the
    # workflow the agent chose/built (fix 2026-08-31: the agent's set_workflow
    # form-fill only touched the DOM, so a server-side generate fell back to
    # the library's first workflow — a mismatch source).
    if action_type == "set_workflow":
        S.server_workflow_id = str(action.get("value") or "").strip()
        S.server_selected_recipe = ""

    # GUIDELINE EDITS REQUIRE USER APPROVAL (user mandate 2026-09-22): the ONE
    # action that is NOT autonomous. edit_guidelines changes the AI's learned
    # preference memory, so it must be proposed as a standalone ```app-actions
    # card — the frontend renders the red/green diff and the USER approves it.
    # If it appears inside an autonomous plan, refuse so the self-correct loop
    # re-prompts the model to emit it as a card (seen live 2026-09-21 22:45:
    # the AI mixed edit_guidelines into a generation plan and the guidelines
    # were edited with NO user approval).
    if action_type in ("edit_guidelines", "edit_recipe_notes", "edit_model_notes",
                       "update_visual_taste", "request_visual_log"):
        raise RuntimeError(
            f"{action_type} cannot run inside an autonomous plan — it requires user approval. "
            f"Emit it as a standalone ```app-actions block (a single {action_type} action) so the "
            "dashboard shows the red/green diff and the user approves it. Do NOT mix it into a "
            "generation app-plan."
        )

    # GUARDED-ACTION APPROVAL REMOVED (user mandate 2026-09-21): the agent
    # executes EVERY step autonomously — launch_pod, generate, terminate_pod,
    # etc. all run without approval cards. The pod-lifecycle guarantee in
    # _run_agent's finally block stops any pod the agent starts when the plan
    # completes (done/failed/cancelled/crash).

    if action_type in BACKEND_EXECUTABLE:
        # POD-LIFECYCLE TRACKING (user mandate 2026-09-21): remember that THIS
        # run is launching a pod so the finally block can auto-terminate it when
        # the plan completes. Set BEFORE the launch so even a launch that
        # creates a pod and then errors (e.g. a lost response) is still cleaned
        # up; terminate_pod is idempotent, so a launch that failed before
        # creating anything is a harmless no-op.
        if action_type == "launch_pod":
            # A pod the USER started (not AI-started) that this step merely reuses
            # is never auto-stopped by the run; a pod this run (or the early start)
            # launched is.
            from backend.runpod_manager import runpod_manager as _rm
            if not (_pod_is_active() and not getattr(_rm.state, "ai_started", False)):
                session.launched_pod = True
            _early_pod_claimed_by_run(session.run_id)
        # RUN ATTRIBUTION (generation queue, 2026-09-21): remember which run is
        # executing so enqueue_generation can tag its jobs with the run_id (the
        # model's action payload never carries it).
        S.active_run_id = session.run_id
        result = await _execute_backend_action(action)
        return result
    if action_type in FORM_FILL_ONLY:
        return await _wait_for_form_ack(session, action)
    # Unknown action — ask the model loop to resolve (treated as a failure).
    raise RuntimeError(f"Unknown action type '{action_type}'.")


# ------------------------------------------------------------------ Main loop

async def start_agent_run(
    goal: str,
    plan: list[dict[str, Any]],
    messages: list[dict[str, str]],
    user_gpu_id: str = "",
    use_baked_image: bool = False,
    strict_gpu: bool = False,
    face_reference: str = "",
    control_reference: str = "",
    face_identities: list[str] | None = None,
) -> dict[str, Any]:
    """Create and start an AgentLoop run. Returns {ok, run_id}.

    user_gpu_id (user mandate 2026-08-31): the GPU the USER selected in the
    dashboard dropdown. The AI has NO GPU control — launch_pod uses ONLY this
    (or the app's VRAM-aware auto-pick when it is empty). The AI can never
    change it.

    use_baked_image (2026-09-22, user request): the user's "Use pre-built
    ComfyUI image" toggle, persisted in the frontend and sent with every agent
    run. The AI has NO control over it — launch_pod uses ONLY this value.

    strict_gpu (2026-09-24, user request): the user's "Use ONLY my picked GPU"
    toggle. When ON and user_gpu_id is set, the deploy ladder is restricted to
    that pick — a sold-out pick fails honestly instead of silently deploying
    another GPU. The AI has NO control over it.
    """
    S.server_user_gpu_id = str(user_gpu_id or "").strip()
    S.server_use_baked_image = bool(use_baked_image)
    S.server_strict_gpu = bool(strict_gpu)
    S.server_face_reference = str(face_reference or "").strip()
    S.server_face_identities = normalize_identities(face_identities)
    S.server_control_reference = str(control_reference or "").strip()
    # FACE-SWAP ORDERING (user decision 2026-11-26): scan the WHOLE plan now; if any
    # step names a face reference/identities, the launch must prepare face swap even
    # when that step runs AFTER launch_pod.
    S.server_plan_needs_face = False
    _plan_gen_count = 0
    for _s in (plan or []):
        _act = _s.get("action") if isinstance(_s, dict) else None
        if not isinstance(_act, dict):
            continue
        _atype = str(_act.get("type") or "").strip().lower()
        if _atype in ("generate", "enqueue_generation"):
            try:
                _cnt = int(_act.get("count") or _act.get("batch_size") or 1)
            except (TypeError, ValueError):
                _cnt = 1
            _plan_gen_count += max(1, _cnt)
        elif _atype == "generate_training_set":
            try:
                _cnt = int(_act.get("count") or 10)
            except (TypeError, ValueError):
                _cnt = 10
            _plan_gen_count += max(1, _cnt)
        _p = _act.get("params") if isinstance(_act.get("params"), dict) else {}
        if (_act.get("face_reference") or _act.get("face_identities")
                or _p.get("face_reference") or _p.get("face_identities")):
            S.server_plan_needs_face = True
    if _plan_gen_count > 0:
        S.server_expected_queue_size = _plan_gen_count
    run_id = f"ag_{uuid.uuid4().hex[:12]}"
    session = AgentSession(
        run_id=run_id,
        session_id=session_ctx.require(),
        goal=str(goal or ""),
        plan=[_sanitize(dict(s)) for s in (plan or [])],
        messages=[dict(m) for m in (messages or [])],
        user_gpu_id=S.server_user_gpu_id,
    )
    # Long-form 10: pick up the newest plan's script / shot_list (set by assistant._extract_actions).
    if plan:
        try:
            from backend.assistant import last_plan_extras
            session.plan_extras = last_plan_extras()
            # Long-form 11: a cast member with a face picture means the pod needs the ReActor pack + face files at boot.
            if any(c.get("face_reference") for c in _lf_clean_cast(session.plan_extras.get("cast"))):
                S.server_plan_needs_face = True
                logger.info("[LongForm] The cast sheet names a face picture - the pod will get the face-swap files and ReActor pack at boot.")
        except Exception as exc:
            logger.warning("[Agent] Could not read the plan's script/shot list (%s) - the long-form card is skipped.", exc)
    await register_session(session)
    turn_guard.run_started(session.goal, session.plan, run_id)
    asyncio.create_task(_run_agent(session))
    logger.info(
        "[AgentLoop] Run %s started (goal=%.80s, %d plan step(s), user GPU: %s, pre-built image: %s).",
        run_id, session.goal, len(session.plan), S.server_user_gpu_id or "(auto — app picks)",
        "ON" if S.server_use_baked_image else "OFF",
    )
    # FULL-PLAN LOGGING (user mandate 2026-08-31): the complete plan (every
    # step's action type + compact payload) is written to dashboard.log at run
    # start, so the intended execution order is readable from the log alone —
    # previously only the truncated 80-char goal appeared here and the full
    # plan lived only in the AI BEHAVIOR block.
    logger.info("[AgentLoop] Run %s FULL PLAN (%d step(s)): %s", run_id, len(session.plan), _safe_json(session.plan))
    return {"ok": True, "run_id": run_id, "session_id": session.session_id}


async def _run_agent(session: AgentSession) -> None:
    """Drive the execute→observe→decide→act loop."""
    if session.session_id:
        session_ctx.bind(session.session_id)
    try:
        await _broadcast({"type": "agent_run_started", "data": session.to_dict()})

        # 0) PLAN ASSEMBLY — when no plan was supplied (e.g. a listener fired),
        # ask the model to assemble one from the goal + live state.
        if not session.plan:
            assemble = await _call_model(session, (
                f"Your goal: {session.goal}\n\n"
                "Assemble an ordered plan (an app-plan block) of building-block "
                "actions to reach this goal. Read the live app state first: fetch pod_state AND "
                "queue_state as your LAST fetch — a plan that launches a pod or generates is REFUSED "
                "without a same-turn pod_state+queue_state read. "
                "Billing actions (launch_pod, generate, etc.) are fine to "
                "include — the agent runs them AUTONOMOUSLY with no approval "
                "cards. Any pod you launch is auto-terminated when the plan "
                "completes. "
                "NEVER return bare launch_pod + generate actions — the plan "
                "executor is the ONLY path that waits for ComfyUI to become "
                "ready before generating (seen live 2026-08-31 23:11:53: a bare "
                "generate fired 1 s after pod creation and the generation "
                "failed). Always wrap launch_pod + generate inside the plan. "
                "Return ONLY the app-plan block."
            ))
            if assemble.get("error"):
                session.status = "failed"
                session.last_error = assemble["error"]
                await _broadcast({"type": "agent_run_done", "data": {**session.to_dict(), "outcome": "assemble_failed", "error": assemble["error"]}})
                return
            if not assemble.get("plan"):
                session.status = "failed"
                session.last_error = "The agent could not assemble a plan for this goal."
                await _broadcast({"type": "agent_run_done", "data": {**session.to_dict(), "outcome": "assemble_failed", "error": session.last_error}})
                return
            session.plan = [_sanitize(dict(s)) for s in assemble["plan"]]
            session.messages.append({"role": "assistant", "content": assemble.get("reply") or ""})
            logger.info("[AgentLoop] Run %s assembled a %d-step plan from the goal.", session.run_id, len(session.plan))
            # PLAN-REFRESH GATE (user mandate 2026-11-27): an assembled plan may not
            # launch a pod / generate without a SAME-TURN read of the live pod +
            # queue state. ONE corrective round, then REFUSE (fail loudly) instead
            # of relaunching a running pod or double-billing.
            from backend.assistant import (
                _plan_has_pod_billing_action as _has_pb,
                _plan_refresh_satisfied as _refresh_ok,
                _plan_refresh_instruction as _refresh_msg,
            )
            _last_keys = assemble.get("turn_fetch_keys") or set()
            if session.plan and _has_pb(session.plan) and not _refresh_ok(_last_keys):
                logger.warning(
                    "[AgentLoop] Run %s assembled a pod/billing plan without a same-turn pod_state+queue_state read — one corrective round.",
                    session.run_id,
                )
                _retry = await _call_model(session, _refresh_msg())
                _last_keys = _retry.get("turn_fetch_keys") or set()
                if _retry.get("plan"):
                    session.plan = [_sanitize(dict(s)) for s in _retry["plan"]]
                    session.messages.append({"role": "assistant", "content": _retry.get("reply") or ""})
                if (_retry.get("error")
                        or not session.plan
                        or (_has_pb(session.plan) and not _refresh_ok(_last_keys))):
                    session.status = "failed"
                    session.last_error = (
                        "The agent refused to run: the assembled plan launches a pod or generates "
                        "without first re-reading the live pod and queue state."
                    )
                    logger.error("[AgentLoop] Run %s plan refused (stale pod/queue state) — run failed.", session.run_id)
                    await _broadcast({"type": "agent_run_done", "data": {**session.to_dict(), "outcome": "plan_blocked", "error": session.last_error}})
                    return

        # 1) PLAN APPROVAL REMOVED (user mandate 2026-09-21): the agent runs
        # AUTONOMOUSLY — no plan approval card, no per-step approval cards.
        # The plan is still broadcast (agent_run_started carries it) so the
        # frontend can render it read-only for visibility. The user can cancel
        # the run at any time via the cancel endpoint. Any pod the agent
        # launches is auto-terminated in the finally block below.
        # LONG-FORM APPROVAL GATE (Long-form 10): BEFORE the first step (so before launch_pod
        # and any spending) show script + shot list + rough estimate; auto-approves after 30 s.
        if not await _lf_gate(session):
            session.status = "cancelled"
            if S.early_pod.get("active"):
                S.early_pod["active"] = False
                logger.info("[Agent] Long-form plan cancelled - releasing the early-started pod (it belongs to no plan).")
                try:
                    await _early_pod_release("the user cancelled the long-form plan")
                except Exception as exc:
                    logger.error("[Agent] Could not release the early-started pod after the cancel (%s) - terminate it from the Pod panel.", exc)
            await _broadcast({"type": "agent_run_done", "data": {**session.to_dict(), "outcome": "cancelled"}})
            return
        session.status = "running"

        _guarded_plan, _injected = _ensure_plan_launches_pod(session.plan or [])
        if _injected:
            session.plan = _guarded_plan
            logger.warning("[AgentLoop] Safety guard: plan had generation job(s) without launch_pod/models — auto-inserted %s before queuing.", ", ".join(_injected))

        # PARALLEL MODEL-URL PRE-CHECK (user request 2026-11-30): verify every
        # add_model link in the plan at the same time BEFORE the step loop, so
        # the steps do not wait for one link check after another.
        try:
            await _preverify_model_urls([dict((step or {}).get("action") or {}) for step in (session.plan or [])])
        except Exception as exc:
            logger.warning("[AgentLoop] Parallel model URL pre-check skipped: %s", exc)

        # Broadcast nano_banana_batch_planned once if the plan contains any
        # generate_nano_banana steps so the frontend queue shows all items up front.
        _nb_steps = [
            (idx, (step or {}).get("action") or {})
            for idx, step in enumerate(session.plan or [])
            if isinstance((step or {}).get("action"), dict)
            and (step or {}).get("action", {}).get("type") == "generate_nano_banana"
        ]
        if _nb_steps:
            from backend.generation_queue import generation_queue
            from backend.nano_banana_settings import get_agy_cooldown, load_nano_banana_settings
            _nb_defaults = load_nano_banana_settings()
            _nb_backend = "webview2" if get_agy_cooldown().get("active") else "antigravity"
            _nb_batch_id = f"nb_batch_{int(time.time() * 1000)}"
            _nb_items = []
            for _pi, (_step_idx, _act) in enumerate(_nb_steps):
                _act["_nb_batch_id"] = _nb_batch_id
                _act["_nb_plan_index"] = _pi
                _act["_nb_run_id"] = session.run_id
                _act["_user_request"] = session.goal
                _p_str = str(_act.get("prompt") or "").strip()
                _ar_str = str(_act.get("aspect_ratio") or _nb_defaults.get("aspect_ratio") or "1:1").strip()
                _res_str = str(_act.get("resolution") or _nb_defaults.get("resolution") or "2K").strip()
                _q_job = await generation_queue.add_external_job(
                    prompt=_p_str,
                    label=str(_act.get("post_title") or _act.get("job_name") or "Nano Banana"),
                    source="nano_banana",
                    nb_backend=_nb_backend,
                    nb_aspect_ratio=_ar_str,
                    nb_resolution=_res_str,
                )
                _act["_nb_queue_job_id"] = _q_job.job_id
                _nb_items.append({
                    "plan_index": _pi,
                    "batch_id": _nb_batch_id,
                    "run_id": session.run_id,
                    "prompt": _p_str,
                    "user_request": session.goal,
                    "aspect_ratio": _ar_str,
                    "resolution": _res_str,
                    "model": str(_act.get("model_mode") or _nb_defaults.get("model_mode") or "").strip(),
                    "backend": _nb_backend,
                    "stage": "queued",
                    "message": "Queued",
                })
            await _broadcast({
                "type": "nano_banana_batch_planned",
                "data": {
                    "source": "nano_banana",
                    "batch_id": _nb_batch_id,
                    "nb_batch_id": _nb_batch_id,
                    "run_id": session.run_id,
                    "total": len(_nb_items),
                    "items": _nb_items,
                },
            })

        # 2) EXECUTE STEPS with the self-correct loop.
        while session.step_index < len(session.plan):
            if session.cancelled_event.is_set():
                session.status = "cancelled"
                await _broadcast({"type": "agent_run_done", "data": {**session.to_dict(), "outcome": "cancelled"}})
                return
            step = session.plan[session.step_index]
            step_type = str((step.get("action") or {}).get("type") or "?")

            # Parallelize consecutive generate_nano_banana steps (AGY unlimited; WebView2 capped at 5 by its own _WINDOW_SEM)
            if step_type == "generate_nano_banana":
                batch_indices: list[int] = []
                idx = session.step_index
                while idx < len(session.plan):
                    cand_type = str((session.plan[idx].get("action") or {}).get("type") or "")
                    if cand_type != "generate_nano_banana":
                        break
                    batch_indices.append(idx)
                    idx += 1
                if len(batch_indices) >= 2:
                    for b_idx in batch_indices:
                        act = session.plan[b_idx].get("action")
                        if isinstance(act, dict):
                            act["_batch_size"] = len(batch_indices)
                    async def _run_nb_step(b_idx: int) -> tuple[int, dict[str, Any], str | None, str | None]:
                        b_step = session.plan[b_idx]
                        b_num = b_idx + 1
                        logger.info(
                            "[AgentLoop] Run %s STEP %d/%d (parallel): generate_nano_banana %s",
                            session.run_id, b_num, len(session.plan),
                            _safe_json(b_step.get("action") or {}),
                        )
                        await _broadcast({"type": "agent_step_start", "data": {
                            "run_id": session.run_id,
                            "step_index": b_idx,
                            "step": b_step,
                            "note": b_step.get("note") or "",
                        }})
                        try:
                            res = await _execute_step(session, b_step)
                            logger.info("[AgentLoop] Run %s STEP %d/%d OK: %s", session.run_id, b_num, len(session.plan), res[:300])
                            await _broadcast({"type": "agent_step_done", "data": {"run_id": session.run_id, "step_index": b_idx, "result": res}})
                            return (b_idx, b_step, res, None)
                        except Exception as exc:
                            err_str = str(exc)
                            logger.warning("[AgentLoop] Run %s STEP %d/%d FAILED: %s", session.run_id, b_num, len(session.plan), err_str[:400])
                            return (b_idx, b_step, None, err_str)

                    batch_results = await asyncio.gather(*[_run_nb_step(i) for i in batch_indices])
                    first_err: str | None = None
                    for b_idx, b_step, res, err_str in batch_results:
                        b_num = b_idx + 1
                        if err_str is None:
                            session.results.append({"step_num": b_num, "action": b_step.get("action", {}), "result": res, "ok": True})
                        else:
                            session.results.append({"step_num": b_num, "action": b_step.get("action", {}), "result": err_str, "ok": False})
                            if first_err is None:
                                first_err = err_str
                    if first_err is None:
                        session.consecutive_failures = 0
                        session.step_index += len(batch_indices)
                        continue
                    session.consecutive_failures += 1
                    session.last_error = first_err
                    session.step_index += len(batch_indices)
                    continue

            step_num = session.step_index + 1
            # PER-STEP LOGGING (user mandate 2026-08-31): every plan step must
            # be visible in dashboard.log with its action type + a compact
            # payload, so a run's execution order is readable from the log
            # alone (previously only websocket broadcasts existed — the log
            # showed the plan once and then nothing until the run ended).
            logger.info(
                "[AgentLoop] Run %s STEP %d/%d: %s %s",
                session.run_id, step_num, len(session.plan),
                str((step.get("action") or {}).get("type") or "?"),
                _safe_json(step.get("action") or {}),
            )
            await _broadcast({"type": "agent_step_start", "data": {
                "run_id": session.run_id,
                "step_index": session.step_index,
                "step": step,
                "note": step.get("note") or "",
            }})
            try:
                result = await _execute_step(session, step)
                session.results.append({"step_num": step_num, "action": step.get("action", {}), "result": result, "ok": True})
                session.consecutive_failures = 0
                logger.info("[AgentLoop] Run %s STEP %d/%d OK: %s", session.run_id, step_num, len(session.plan), result[:300])
                await _broadcast({"type": "agent_step_done", "data": {"run_id": session.run_id, "step_index": session.step_index, "result": result}})
                session.step_index += 1
            except Exception as exc:
                err = str(exc)
                session.consecutive_failures += 1
                session.last_error = err
                session.results.append({"step_num": step_num, "action": step.get("action", {}), "result": err, "ok": False})
                logger.warning("[AgentLoop] Run %s STEP %d/%d FAILED: %s", session.run_id, step_num, len(session.plan), err[:400])
                # DELIBERATE STOP (user report 2026-11-28, "Auto fix inappropriately"):
                # if the pod was terminated ON PURPOSE during this run (user Terminate,
                # the boot-failure Retry button, the exit failsafe, the idle watchdog),
                # the step failure is not a bug — stop the run instead of burning a
                # self-correct round on an intentional stop.
                from backend.runpod_manager import runpod_manager as _rpm
                if getattr(_rpm, "_last_terminate_ts", 0.0) >= (session.created_ts or 0.0):
                    session.status = "cancelled"
                    logger.info(
                        "[AgentLoop] Run %s: the pod was terminated on purpose — stopping the run without a self-correct round.",
                        session.run_id,
                    )
                    await _broadcast({"type": "agent_run_done", "data": {**session.to_dict(), "outcome": "stopped", "error": err}})
                    return
                # AUTOFIX TOGGLE (user report 2026-11-28, "Disable autofix"): when
                # the user has switched the self-correct loop OFF (the default), a
                # failed step ends the run instead of asking the AI to fix it.
                if not _autofix_enabled():
                    session.status = "failed"
                    logger.info(
                        "[AgentLoop] Run %s: step failed and autofix is OFF — ending the run without a self-correct round.",
                        session.run_id,
                    )
                    await _broadcast({"type": "agent_run_done", "data": {**session.to_dict(), "outcome": "failed", "error": err}})
                    return
                # DEAD-URL RESOLVE BUTTON (user mandate 2026-09-23): the failed
                # step's action is included so the frontend can offer a
                # "Resolve URL" button (opens the stall popup) when the failure
                # is a dead model link.
                await _broadcast({"type": "agent_step_failed", "data": {"run_id": session.run_id, "step_index": session.step_index, "error": err, "action": step.get("action", {})}})

                if session.consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                    session.status = "failed"
                    await _broadcast({"type": "agent_run_done", "data": {
                        **session.to_dict(),
                        "outcome": "too_many_failures",
                        "error": err,
                    }})
                    return

                # SELF-CORRECT VISIBILITY (user request 2026-09-22): broadcast
                # "asking the AI to fix this" so the user SEES the fix is being
                # worked out and does not think the app is stuck (a user closed
                # the app mid-fix for exactly this reason).
                await _broadcast({"type": "agent_self_correct", "data": {
                    "run_id": session.run_id,
                    "step_num": step_num,
                    "phase": "asking",
                    "error": err[:300],
                }})
                # SELF-CORRECT: re-call the model with the failure + live state.
                # Give it the ORIGINAL plan too, so it can see the remaining
                # steps (seen live: a failing form-fill step lost all context).
                plan_preview = _safe_json(session.plan)[:1200]
                prompt = (
                    f"[STEP {step_num} FAILED]\nGoal: {session.goal or '(none captured)'}\n\n"
                    f"The step that failed: {_safe_json(step.get('action') or {})[:600]}\n"
                    f"Error: {err}\n\n"
                    f"[The ORIGINAL {len(session.plan)}-step plan]\n{plan_preview}\n\n"
                    "Diagnose the root cause from the error and the live app state below. "
                    "Then emit ONE of:\n"
                    "1) an app-actions block with the fix step(s) to continue toward the goal "
                    "(the agent runs them autonomously), and the loop will run them; or\n"
                    "2) a web-tool block if you need to research first; or\n"
                    "3) the text 'give up' if the goal cannot be reached.\n\n"
                    "MINIMAL FIX RULE (2026-09-22, seen live 18:25 run): emit ONLY the step(s) "
                    "that fix the failure — NEVER re-emit the whole remaining plan. Steps that "
                    "already succeeded (models queued, workflow built, pod launched) are DONE; "
                    "re-running them causes duplicate model queues, a second launch_pod that "
                    "fails, and DUPLICATE generation jobs. After your fix, the loop continues "
                    "with the ORIGINAL plan's remaining steps.\n\n"
                    "ORDER WAS THE BUG (2026-11-27): if the failing step was OUT OF ORDER with "
                    "the steps around it (for example build_workflow ran before the add_model "
                    "steps that queue its models), re-emitting the corrected steps in the RIGHT "
                    "order IS the fix - the minimal-fix rule does not forbid it.\n\n"
                    "WORKFLOW↔MODEL MISMATCH (fix 2026-08-31): if the error is a "
                    "'value not in list' / 'workflow references model file(s) that are "
                    "not queued' / ComfyUI rejected the workflow because a loader input "
                    "names a file that is not on the pod, the FIX is to build a fresh "
                    "workflow from the queued models: emit build_workflow (with the "
                    "prompt/settings params) so the graph's loader inputs are literally "
                    "the queued filenames, then generate again. If the queued set is "
                    "missing a required type (e.g. a diffusion model needs a text "
                    "encoder + vae), queue the missing model(s) FIRST with add_model "
                    "(ALWAYS set model_type: checkpoints/diffusion_models/text_encoders/"
                    "vae/loras — never omit it), "
                    "then build_workflow, then generate. "
                    "POD OFFLINE (fix 2026-09-22): if the error is 'Pod is not running "
                    "(status: offline)' or the run never launched a pod, the FIX is to "
                    "emit launch_pod BEFORE generate (models queued + no pod = launch). "
                    "REMEMBER (user mandate "
                    "2026-08-31): you ALWAYS build a fresh workflow — never select a "
                    "stored workflow (set_workflow is FORBIDDEN).\n\n"
                    "You do NOT have the app state pre-loaded. FETCH what you need FIRST with a "
                    "```context-fetch block (e.g. pod_state, logs_tail, model_get for the failed model), "
                    "then emit your fix."
                )
                fix = await _call_model(session, prompt)
                # SELF-CORRECT VISIBILITY: the AI's diagnosis is back — tell the
                # user what it decided (fix steps / give up) so the wait is never
                # silent.
                await _broadcast({"type": "agent_self_correct", "data": {
                    "run_id": session.run_id,
                    "step_num": step_num,
                    "phase": "reply",
                    "summary": (fix.get("reply") or "")[:300],
                }})
                if fix.get("error"):
                    session.last_error = fix["error"]
                    logger.error("[AgentLoop] Run %s self-correct model failed: %s", session.run_id, fix["error"])
                    continue
                if "give up" in (fix.get("reply") or "").lower():
                    session.status = "failed"
                    await _broadcast({"type": "agent_run_done", "data": {**session.to_dict(), "outcome": "gave_up", "error": err}})
                    return
                # Execute the fix action(s) inline (they count as results too).
                fix_actions = fix.get("actions") or []
                fix_plan = fix.get("plan") or []
                if not fix_actions and fix_plan:
                    # SELF-CORRECT PLAN FIX (2026-09-22, seen live): the model
                    # often replies to a failed step with a full app-plan block
                    # (add_model → build_workflow → ...) instead of bare
                    # app-actions. The old code only read "actions", so it
                    # logged "no actions" and retried the SAME doomed step 4×
                    # until the run failed (seen live 2026-09-21 22:45-22:49:
                    # build_workflow failed "No models are queued" and the
                    # self-correct loop never executed the model's add_model
                    # fix). Execute the plan's steps as the fix instead.
                    logger.info(
                        "[AgentLoop] Run %s self-correct reply carried a %d-step app-plan — executing it as the fix.",
                        session.run_id, len(fix_plan),
                    )
                    fix_actions = [
                        dict((s or {}).get("action") or {})
                        for s in fix_plan
                        if isinstance(s, dict) and isinstance(s.get("action"), dict)
                    ]
                if not fix_actions:
                    # The model replied but proposed nothing usable — treat as a
                    # retry, but LOG the raw reply so a silent retry loop is
                    # diagnosable (seen live: 4 identical retries with no clue
                    # why the model's fix was ignored).
                    logger.warning(
                        "[AgentLoop] Run %s self-correct reply had no actions and no plan — retrying the failed step. Raw reply: %.500s",
                        session.run_id, (fix.get("reply") or "(empty)"),
                    )
                    continue
                session.messages.append({"role": "assistant", "content": fix.get("reply") or ""})
                # PARALLEL MODEL-URL PRE-CHECK for the fix plan too (user request
                # 2026-11-30): a fix that adds several models would otherwise
                # check each link one after another.
                try:
                    await _preverify_model_urls([dict(a) for a in fix_actions if isinstance(a, dict)])
                except Exception as exc:
                    logger.warning("[AgentLoop] Parallel model URL pre-check for the fix plan skipped: %s", exc)
                fix_ok = False
                for fix_action in fix_actions:
                    if session.cancelled_event.is_set():
                        break
                    try:
                        # Sanitize so a stray function value can never crash a
                        # later json.dumps / broadcast (seen live 2026-08-29).
                        fix_action = _sanitize(fix_action)
                        fix_result = await _execute_step(session, {"action": fix_action, "note": "self-correct fix"})
                        session.results.append({"step_num": step_num, "action": fix_action, "result": fix_result, "ok": True, "fix": True})
                        fix_ok = True
                        await _broadcast({"type": "agent_step_done", "data": {"run_id": session.run_id, "step_index": session.step_index, "result": fix_result, "fix": True}})
                    except Exception as fexc:
                        session.last_error = str(fexc)
                        logger.warning("[AgentLoop] Run %s self-correct fix failed: %s", session.run_id, fexc)
                        break
                if fix_ok:
                    # SKIP-AFTER-SUCCESSFUL-FIX (2026-09-22, seen live 18:09 run):
                    # the fix plan already accomplished this step's intent (or
                    # superseded it — e.g. a replacement add_model + build_workflow
                    # + launch_pod + enqueue_generation). The old code fell through
                    # WITHOUT advancing step_index, so the while loop RE-RAN the
                    # original failed step (the dead-URL add_model), which failed
                    # again and burned another full self-correct round-trip past
                    # the 5-minute budget. Advance past the failed step; a FAILED
                    # fix leaves step_index alone so the step is retried.
                    session.consecutive_failures = 0
                    session.step_index += 1
                    # GOAL-REACHED SHORT-CIRCUIT (2026-09-22, seen live 18:25 run):
                    # the model's fix plan often re-executes the WHOLE remaining
                    # flow (add_model → build_workflow → launch_pod →
                    # enqueue_generation). The old code then advanced to the NEXT
                    # original step and re-ran ALL of them again: duplicate model
                    # queues, a second launch_pod that FAILED ("never launch two
                    # pods"), and a DUPLICATE generation job (3 jobs for 1 image).
                    # When the fix already enqueued/generated, the goal is
                    # reached — skip the remaining original steps.
                    _fix_types = {str((r.get("action") or {}).get("type") or "") for r in session.results if r.get("fix") and r.get("ok")}
                    if _fix_types & {"enqueue_generation", "generate"}:
                        logger.info(
                            "[AgentLoop] Run %s self-correct fix already enqueued the generation — skipping the remaining %d original step(s) (goal reached).",
                            session.run_id, len(session.plan) - session.step_index,
                        )
                        session.step_index = len(session.plan)
                    else:
                        logger.info(
                            "[AgentLoop] Run %s self-correct fix succeeded — advancing past failed step %d.",
                            session.run_id, step_num,
                        )

        # 3) DONE.
        session.status = "done"
        done_count = sum(1 for r in session.results if r.get("ok"))
        await _broadcast({"type": "agent_run_done", "data": {
            **session.to_dict(),
            "outcome": "done",
            "done_count": done_count,
            "errors": [r.get("result") for r in session.results if not r.get("ok")],
        }})
    except Exception as exc:
        session.status = "failed"
        session.last_error = str(exc)
        logger.error("[AgentLoop] Run %s crashed: %s", session.run_id, exc)
        await _broadcast({"type": "agent_run_done", "data": {**session.to_dict(), "outcome": "crash", "error": str(exc)}})
    finally:
        # POD-LIFECYCLE GUARANTEE (user mandate 2026-09-21): if THIS run
        # launched a pod, ALWAYS stop it now that the plan is complete (or
        # failed/cancelled/crashed). terminate_pod is idempotent — safe if the
        # plan already terminated the pod or the user did. This is the $0-idle
        # guarantee for AI-started pods.
        # QUEUE-AWARE (generation queue, 2026-09-21): if the generation queue
        # still has pending/running jobs (the user added more, or the plan
        # enqueued jobs the worker hasn't finished), the pod STAYS UP until the
        # queue drains — the queue worker auto-terminates an AI-started pod
        # when it empties.
        if session.launched_pod:
            try:
                from backend.generation_queue import generation_queue
                if generation_queue.has_pending(session.session_id):
                    logger.info(
                        "[AgentLoop] Run %s finished but the generation queue still has %d job(s) — pod stays up until the queue drains.",
                        session.run_id, generation_queue.pending_count(session.session_id),
                    )
                else:
                    from backend.runpod_manager import runpod_manager
                    await runpod_manager.park_or_keep_warm(reason="agent plan complete — pod auto-stopped")
                    logger.info(
                        "[AgentLoop] Run %s parked/kept warm the pod it launched (plan status '%s').",
                        session.run_id, session.status,
                    )
            except Exception as exc:
                logger.error("[AgentLoop] Run %s could not auto-terminate its pod: %s", session.run_id, exc)
        turn_guard.run_status(session.run_id, session.status)
        for event in job_estimates.run_events([session.run_id]):
            await _broadcast(event)
        session.done_event.set()
        await drop_session(run_id=session.run_id)
        # RUN-END SUMMARY (user mandate 2026-08-31): log the final status AND
        # every step's outcome (step number, action type, ok/fail, result) so a
        # finished run is fully readable from dashboard.log without the UI.
        _summary = "; ".join(
            f"#{r.get('step_num')} {str((r.get('action') or {}).get('type') or '?')}={'OK' if r.get('ok') else 'FAIL'} "
            f"({str(r.get('result') or '')[:120]})"
            for r in session.results
        )
        logger.info(
            "[AgentLoop] Run %s finished with status '%s' (%d result(s)): %s",
            session.run_id, session.status, len(session.results), _summary[:2000] or "(no results)",
        )


async def cancel_all_runs() -> None:
    """Cancel every in-flight agent run (called on app shutdown). Never leaves a
    pod billing on its own — the shutdown failsafe terminates the pod."""
    for run_id in list(_SESSIONS.keys()):
        await cancel_session(run_id)
    logger.info("[AgentLoop] Cancelled all in-flight agent runs.")
"""Built-in AI assistant powered by OpenRouter.

The assistant receives a snapshot of the app's current state (pod status, GPU
catalog, workflows, outputs) plus the knowledge file, so it can give relevant
help. API keys are NEVER included in the snapshot — only "configured: yes/no"
flags, per AGENTS.md.

The assistant can PROPOSE app actions (fill fields, launch/terminate, edit its
own knowledge file). Proposals are returned as structured JSON; the frontend
shows them as red/green diffs and NOTHING is applied until the user approves.

All log messages are prefixed with [Assistant] and written in plain English.
"""
from __future__ import annotations

import asyncio
import contextvars
import difflib
import itertools
import json
import logging
import re
import shutil
import sys
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any

import httpx

try:
    # Optional (2026-09-21): battle-tested repair of LLM-written JSON with
    # unescaped quotes / trailing commas / stray tokens. The app MUST still
    # start if this dependency is missing, so the import is defensive.
    from json_repair import repair_json as _repair_json  # type: ignore
except Exception:  # pragma: no cover - app still works without the optional dep
    _repair_json = None

from backend import session_ctx, turn_guard
from backend.config import CIVITAI_API_KEY, HF_TOKEN, OPENROUTER_MODEL
from backend.config import openrouter_api_key as _openrouter_api_key  # FRESH re-read of dist\.env (fix 2026-09-24)
from backend.runpod_manager import runpod_manager
from backend.ai_engines import router as _ai_router  # AI ENGINES (2026-12-17): routes calls to OpenRouter / Claude / Google subscription
from backend.model_catalog import (
    estimate_tokens_for_request,
    get_catalog,
    price_usage,
)
from backend.assistant_usage import record_usage, reconcile_generation
from backend.data_paths import data_file

logger = logging.getLogger("Assistant")

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

# The active OpenRouter model. Starts from the .env value but can be changed
# at runtime via the dashboard's model selector (user request 2026-08-25).
# Kept in a module-level mutable so the chat() function always uses the
# currently-selected model without a restart.
_active_model: str = OPENROUTER_MODEL

# ENDPOINT SELECTION (user request 2026-11-01): the model selector now also
# chooses the PROVIDER ENDPOINT. `mode` is "auto" (the app picks the cheapest
# usable endpoint per request) or "pinned" (the user chose one endpoint).
# `provider` is the endpoint slug OpenRouter accepts ("baidu/fp8"). Kept in a
# module-level mutable so chat()/chat_stream() always use the current choice.
_active_selection: dict[str, Any] = {
    "model": OPENROUTER_MODEL,
    "mode": "auto",
    "provider": None,
    "quantization": None,
    "allow_fallbacks": True,
}

# Last exact usage per model, used to estimate the NEXT request's token mix so
# the cheapest-endpoint comparison reflects real workload, not a fixed guess.
_last_usage_by_model: dict[str, dict[str, Any]] = {}
# Last endpoint chosen per model, so a turn does not throw away the provider's
# prompt cache for a marginal price win.
_last_endpoint_by_model: dict[str, dict[str, Any]] = {}
# How long an endpoint is kept for cache continuity before it is reconsidered.
ENDPOINT_STICKY_SECONDS = 600.0

# CONTENT-REFUSAL REROUTE (harness finding 2026-12-19): some OpenRouter endpoints
# (seen: alibaba for deepseek-v4.1-flash, 3 of 3 turns) cut the stream with
# "Output data may contain inappropriate content". The refused call was then kept
# as the sticky "previous endpoint", so the next turns went straight back to it.
# A refusing endpoint is remembered per model for REFUSAL_AVOID_SECONDS and skipped
# by AUTO selection; a refused request is re-sent at once to the next endpoint.
# A PINNED endpoint (the user's own choice) is never overridden.
_refused_endpoints_by_model: dict[str, dict[str, float]] = {}
REFUSAL_AVOID_SECONDS = 3600.0


def _fresh_refused_endpoints(model: str) -> set[str]:
    now = time.time()
    rec = _refused_endpoints_by_model.get(model) or {}
    for slug in [k for k, ts in rec.items() if now - ts > REFUSAL_AVOID_SECONDS]:
        rec.pop(slug, None)
    return set(rec)
# PARALLEL SESSIONS: everything one chat turn remembers lives in `A`, one value
# per chat session, so two sessions' replies and memory never mix. What stays
# module-wide is the user's model/endpoint choice and what is known about the
# PROVIDERS (last usage, sticky endpoint, refusing endpoints) - not about a chat.
_event_seq = itertools.count(1)   # one order for log lines and errors, own and shared


def _new_session_log() -> dict[str, Any]:
    # "floor": shared lines up to this number were cleared by THIS session.
    return {"lines": deque(maxlen=80), "floor": 0}


A = session_ctx.PerSession(
    "assistant",
    active_conversation_id=str,   # cost ledger: whole-conversation totals
    snapshot_user_message=str,    # the current user message (log-tail policy)
    last_plan_extras=dict,        # script / shot_list of the newest plan
    thinking_history=list,
    recent_logs=_new_session_log,
    last_generation_error=lambda: (0, ""),
)


def active_conversation_id() -> str:
    """The running session's conversation id ('' when the code runs for no session)."""
    return A.active_conversation_id if session_ctx.current() else ""


def last_plan_extras() -> dict[str, Any]:
    """A copy of the newest plan's extras for the running session."""
    return dict(A.last_plan_extras) if session_ctx.current() else {}


# REFUSAL CODE (parallel sessions): the model starts a reply with it when it declines.
REFUSAL_CODE = "[[DECLINED]]"


def _strip_refusal_code(text: str) -> tuple[str, bool]:
    """(text without the leading refusal code, whether the reply started with it)."""
    rest = (text or "").lstrip()
    if not rest.startswith(REFUSAL_CODE):
        return text, False
    while rest.startswith(REFUSAL_CODE):
        rest = rest[len(REFUSAL_CODE):].lstrip()
    return rest, True


class _RefusalCodeGate:
    """Keeps the leading refusal code out of a streamed reply.

    Holds back text only while it can still turn out to be the code."""

    def __init__(self) -> None:
        self._held = ""
        self._open = False
        self._coded = False

    def feed(self, piece: str) -> str:
        if self._open:
            return piece
        self._held += piece
        rest = self._held.lstrip()
        while rest.startswith(REFUSAL_CODE):
            self._coded = True
            rest = rest[len(REFUSAL_CODE):].lstrip()
            self._held = rest
        if REFUSAL_CODE.startswith(rest):   # empty, or still a possible start of the code
            return ""
        out = rest if self._coded else self._held
        self._held, self._open = "", True
        return out

    def flush(self) -> str:
        """The reply ended while text was still held back: it was not the code."""
        out, self._held = self._held, ""
        return out

# PERSIST THE SELECTION (fix 2026-11-25, report "Not using selected endpoint"):
# _active_selection is runtime-only, so on a fresh start it reset to "auto" and
# the FIRST chat message raced the frontend's restore of the user's pinned
# endpoint — the message went out on a provider the user never chose (seen live
# 09:46:41: endpoint=baidu/fp8 mode=auto, then 0.4 s later the pin to wafer/us
# was applied, too late for that first message). The selection is now saved to
# the ONE data store and reloaded at startup, so the backend is ALREADY pinned
# before the first message leaves.
_SELECTION_FILE = "assistant_selection.json"


def _load_saved_selection() -> None:
    """Restore the saved model+endpoint selection at startup (best effort)."""
    global _active_model, _active_selection
    try:
        path = data_file(_SELECTION_FILE)
        if not path.exists():
            return
        raw = json.loads(path.read_text(encoding="utf-8"))
        model = str(raw.get("model") or "").strip()
        if not model:
            return
        mode = "pinned" if str(raw.get("mode") or "auto").strip().lower() == "pinned" else "auto"
        provider = (raw.get("provider") or "").strip() or None
        if mode == "pinned" and not provider:
            mode = "auto"
        _active_model = model
        _active_selection = {
            "model": model,
            "mode": mode,
            "provider": provider,
            "quantization": (raw.get("quantization") or "").strip() or None,
            "allow_fallbacks": bool(raw.get("allow_fallbacks", mode == "auto")),
        }
        logger.info(
            "[Assistant] Restored the saved model+endpoint selection: model=%s mode=%s endpoint=%s",
            model, mode, provider or "(auto)",
        )
    except Exception as exc:
        logger.warning("[Assistant] Could not restore the saved model+endpoint selection: %s", exc)


def _save_selection() -> None:
    """Persist the active selection so it survives a restart (best effort)."""
    try:
        data_file(_SELECTION_FILE).write_text(
            json.dumps(_active_selection, indent=2), encoding="utf-8"
        )
    except Exception as exc:
        logger.warning("[Assistant] Could not save the model+endpoint selection: %s", exc)


_load_saved_selection()

# CREATIVE TEMPERATURE (user mandate 2026-09-22): slightly above the default
# (1.0) so the model produces more varied, less repetitive prompts. Applied to
# the chat + streaming payloads (not the agent's self-correct calls, which
# stay deterministic for reliable fixes).
CREATIVE_TEMPERATURE = 1.1

# The most recent generation error (set by the /api/generate endpoint when a
# workflow is rejected). Surfaced in the assistant snapshot so the AI can
# diagnose a failure even when the frontend's real-time error hook did not
# fire (e.g. the error came back as an HTTP 502 that only logged/toasted).
# Cleared on a successful generation. Plain text, secret-free.
# Errors reported by code that runs for no session (queue worker, /api/generate):
# every session sees them, unless its own entry is newer.
_shared_generation_error: tuple[int, str] = (0, "")

def set_last_generation_error(message: str) -> None:
    """Record the most recent generation error for the assistant snapshot."""
    global _shared_generation_error
    entry = (next(_event_seq), (message or "").strip())
    if session_ctx.current():
        A.last_generation_error = entry
    else:
        _shared_generation_error = entry

def get_last_generation_error() -> str:
    """Return the most recent generation error ('' if none)."""
    entry = _shared_generation_error
    if session_ctx.current():
        entry = max(entry, A.last_generation_error, key=lambda e: e[0])
    return entry[1]

def _engine_for_log(has_images: bool) -> tuple[str, str]:
    """(engine name, model) that REALLY serves this turn, for the log line.

    With the OpenRouter configuration active it is ("OpenRouter", the OpenRouter model); with a
    subscription configuration (Claude / Antigravity) the log names that engine and its model,
    never OpenRouter (2026-12-18)."""
    try:
        cfg = _ai_router.active_config()
        role = cfg.get("looking" if has_images else "thinking") or cfg.get("thinking") or {}
        eng = str(role.get("engine") or "openrouter")
        if eng == "openrouter":
            return "OpenRouter", str(role.get("model") or get_active_model())
        labels = {"claude_cli": "the Claude subscription (claude_cli)", "antigravity_cli": "the Antigravity subscription (antigravity_cli)"}
        return labels.get(eng, eng), str(role.get("model") or "(engine default)")
    except Exception:
        return "OpenRouter", get_active_model()


# PER-TURN MODEL (parallel sessions): a turn reads ONE model/endpoint choice from start to
# end. It is the session's own OpenRouter configuration when that is not the one currently
# switched on, otherwise the selector's choice. Code running for no session sees the selector.
_TURN_SELECTION: contextvars.ContextVar[tuple[str, dict[str, Any]] | None] = contextvars.ContextVar("crd_turn_selection", default=None)
_selection_by_model: dict[str, dict[str, Any]] = {}   # last choice made per model (keeps a pin)


_READING_CHOICE: contextvars.ContextVar[bool] = contextvars.ContextVar("crd_reading_choice", default=False)


def _session_selection() -> dict[str, Any]:
    """The model+endpoint choice of the running session (the selector's when it has no own one)."""
    # First start: the engine store asks for the current model while it builds itself, which
    # would come straight back here for ever.
    if session_ctx.current() and not _READING_CHOICE.get():
        reading = _READING_CHOICE.set(True)
        try:
            from backend.ai_engines import store as _ai_store
            cfg = _ai_router.active_config()
            role = cfg.get("thinking") or {}
            model = str(role.get("model") or "").strip()
            if (role.get("engine") == "openrouter" and model and model != _active_selection.get("model")
                    and cfg.get("id") and cfg.get("id") != _ai_store.active().get("id")):
                return dict(_selection_by_model.get(model) or {
                    "model": model, "mode": "auto", "provider": None, "quantization": None, "allow_fallbacks": True})
        except Exception as exc:
            logger.warning("[Assistant] Could not read this chat's own model choice (%s); using the selector's.", exc)
        finally:
            _READING_CHOICE.reset(reading)
    return dict(_active_selection)


def begin_turn_selection() -> None:
    """Fix the model+endpoint choice for the turn that starts now."""
    sid = session_ctx.current()
    sel = _session_selection()
    _TURN_SELECTION.set((sid, sel) if sid else None)
    if sel.get("model") != _active_model:
        logger.info("[Assistant] This turn of session '%s' uses its own model %s (the selector shows %s).",
                    sid, sel.get("model"), _active_model)


def get_active_selection() -> dict[str, Any]:
    """Return a copy of this turn's model+endpoint selection (safe to mutate)."""
    turn = _TURN_SELECTION.get()
    if turn and turn[0] == session_ctx.current():
        return dict(turn[1])
    return _session_selection()


def get_active_model() -> str:
    """Return the currently-selected OpenRouter model id (of this turn / session)."""
    return str(get_active_selection().get("model") or _active_model)


def set_active_selection(
    model_id: str,
    mode: str = "auto",
    provider: str | None = None,
    quantization: str | None = None,
    allow_fallbacks: bool | None = None,
) -> dict[str, Any]:
    """Set the active model AND endpoint choice (used by the dashboard).

    `mode="auto"` lets the app pick the cheapest usable endpoint per request;
    `mode="pinned"` uses exactly `provider` (an endpoint slug like "baidu/fp8").
    """
    global _active_model, _active_selection
    model = (model_id or "").strip() if isinstance(model_id, str) else ""
    if not model:
        return dict(_active_selection)
    chosen_mode = "pinned" if str(mode or "auto").strip().lower() == "pinned" else "auto"
    chosen_provider = (provider or "").strip() or None
    if chosen_mode == "pinned" and not chosen_provider:
        chosen_mode = "auto"
    if allow_fallbacks is None:
        allow_fallbacks = chosen_mode == "auto"
    _active_model = model
    _active_selection = {
        "model": model,
        "mode": chosen_mode,
        "provider": chosen_provider,
        "quantization": (quantization or "").strip() or None,
        "allow_fallbacks": bool(allow_fallbacks),
    }
    logger.info(
        "[Assistant] Active selection set to: model=%s mode=%s endpoint=%s",
        model, chosen_mode, chosen_provider or "(auto)",
    )
    _selection_by_model[model] = dict(_active_selection)
    _save_selection()
    return dict(_active_selection)


def set_active_model(model_id: str) -> None:
    """Set the active model id, resetting the endpoint choice to AUTO."""
    set_active_selection(model_id, "auto", None, None, True)

KNOWLEDGE_FILENAME = "assistant_knowledge.md"
GUIDELINES_FILENAME = "assistant_guidelines.md"
NANO_BANANA_GUIDELINES_FILENAME = "nano_banana_guidelines.md"

# GUARDED ACTIONS (user mandate 2026-08-28; ENFORCEMENT REMOVED 2026-09-21):
# these actions cost money, delete data, modify memory, install code, or change
# cost. They USED to always require explicit user approval cards, but the user
# mandate 2026-09-21 removed ALL approval gates — the agent now runs every step
# AUTONOMOUSLY. This set is kept as DOCUMENTATION of which actions are
# billing/destructive (the AI should be extra careful with them and always
# stop any pod it starts when the plan completes). Read-only actions (state
# queries, form pre-fill, research) are never in this set.
GUARDED_ACTIONS = {
    # Money / irreversible
    "launch_pod",
    "terminate_pod",
    "generate",
    "rebuild_image",
    # Data-loss / destructive
    "delete_recipe",
    "clear_models",
    "edit",              # the ONE memory-edit action (guidelines/knowledge/taste/model)
    "update_preferences",
    # Sensitive / installs code / changes cost
    "add_custom_node",
    "request_raw_access",
    "request_visual_log",
    "import_recipe",
    "set_disk",
    # Characters & body types (permanent saved definitions)
    "create_character",
    "edit_character",
    "create_body_type",
    "edit_body_type",
    # Saved references (a permanent saved library entry the agent may propose)
    "save_reference",
    # Reactive listeners (registering a listener is a persistent change)
    "add_listener",
    "remove_listener",
}


def is_guarded(action_type: str) -> bool:
    """Return True if an action type always requires explicit user approval."""
    return action_type in GUARDED_ACTIONS


def _guidelines_path() -> Path:
    """Locate the LIVE guidelines file next to the exe (frozen) or backend dir.

    GUIDELINES SYSTEM (2026-08-25, user mandate): this file REPLACES the old
    calibration memory. It holds GENERALIZED preference guidelines (never raw
    records) organized into behavioral sections, headed by binding
    META-GUIDELINES that govern how the AI processes feedback and maintains
    the file itself.

    Survival strategy: PyInstaller extracts bundled files to a THROWAWAY temp
    folder (_MEIPASS), so the EDITABLE copy must live NEXT TO THE EXE. On
    first run it is seeded from the bundled template; after that the copy
    next to the exe is authoritative and survives restarts.
    """
    if getattr(sys, "frozen", False):
        live = Path(sys.executable).resolve().parent / GUIDELINES_FILENAME
        if live.exists():
            return live
        bundled = Path(getattr(sys, "_MEIPASS", "")) / "backend" / GUIDELINES_FILENAME
        try:
            if bundled.exists():
                shutil.copyfile(bundled, live)
                logger.info("[Assistant] Seeded the editable guidelines file at %s from the bundled template.", live)
                return live
        except Exception as exc:
            logger.error("[Assistant] Could NOT seed the guidelines file at %s from %s (%s) — starting empty; the AI will have NO preference guidance.", live, bundled, exc)
            return live
        logger.warning("[Assistant] No guidelines template found bundled or at %s — starting empty.", live)
        return live
    return Path(__file__).resolve().parent / GUIDELINES_FILENAME


def _nano_banana_guidelines_path() -> Path:
    """Locate the LIVE Nano Banana guidelines file next to the exe (frozen) or via data_file."""
    if getattr(sys, "frozen", False):
        live = Path(sys.executable).resolve().parent / NANO_BANANA_GUIDELINES_FILENAME
        if live.exists():
            return live
        bundled = Path(getattr(sys, "_MEIPASS", "")) / "backend" / NANO_BANANA_GUIDELINES_FILENAME
        try:
            if bundled.exists():
                shutil.copyfile(bundled, live)
                logger.info("[Assistant] Seeded Nano Banana guidelines at %s from bundled template.", live)
                return live
        except Exception as exc:
            logger.warning("[Assistant] Could not seed Nano Banana guidelines at %s: %s", live, exc)
        return live
    from backend.data_paths import data_file
    live = data_file(NANO_BANANA_GUIDELINES_FILENAME)
    if live.exists():
        return live
    src_template = Path(__file__).resolve().parent / NANO_BANANA_GUIDELINES_FILENAME
    try:
        if src_template.exists():
            shutil.copyfile(src_template, live)
    except Exception as exc:
        logger.warning("[Assistant] Could not seed Nano Banana guidelines at %s: %s", live, exc)
    return live


def load_guidelines() -> str:
    """Return the guidelines file content, wrapped as binding system-prompt text."""
    path = _guidelines_path()
    try:
        content = path.read_text(encoding="utf-8")
    except OSError as exc:
        logger.error("[Assistant] Could not read guidelines file at %s: %s", path, exc)
        return ""
    return (
        "\n## USER PREFERENCE GUIDELINES (BINDING)\n\n"
        "Everything below the META-GUIDELINES header is your ONLY knowledge of\n"
        "this user's taste. It was distilled from their feedback with their\n"
        "approval. Apply it to EVERY model choice, GPU choice, prompt you\n"
        "design, negative prompt, settings value, LoRA plan, and workflow\n"
        "decision. When guidelines conflict with generic best practices, THE\n"
        "GUIDELINES WIN for this user. The META-GUIDELINES section tells you\n"
        "HOW to process new feedback episodes and how to propose updates to\n"
        "this file — follow it exactly.\n\n"
        + content
        + "\n"
    )



def _knowledge_path() -> Path:
    """Locate the LIVE knowledge file in source and frozen (PyInstaller) modes.

    FROZEN BUG FIXED (2026-08-25): the exe bundles assistant_knowledge.md and
    PyInstaller extracts it to a THROWAWAY temp folder (_MEIPASS) on every
    launch. User-approved edits written there silently vanished on restart.
    The live copy now lives NEXT TO THE EXE and is seeded from the bundled
    template on first run.
    """
    if getattr(sys, "frozen", False):
        live = Path(sys.executable).resolve().parent / KNOWLEDGE_FILENAME
        if live.exists():
            return live
        bundled = Path(getattr(sys, "_MEIPASS", "")) / "backend" / KNOWLEDGE_FILENAME
        try:
            if bundled.exists():
                shutil.copyfile(bundled, live)
                logger.info("[Assistant] Seeded the editable knowledge file at %s from the bundled template.", live)
                return live
        except Exception as exc:
            logger.error("[Assistant] Could NOT create the editable knowledge file at %s (%s) — falling back to the read-only bundled copy; edits will NOT survive restarts.", live, exc)
            return bundled
        logger.warning("[Assistant] No knowledge file found bundled or at %s — starting empty.", live)
        return live
    return Path(__file__).resolve().parent / KNOWLEDGE_FILENAME


def load_knowledge() -> str:
    path = _knowledge_path()
    if not path.exists():
        logger.error("[Assistant] Knowledge file NOT FOUND at %s (expected the reference manual).", path)
        return "(knowledge file missing)"
    return path.read_text(encoding="utf-8")


def _norm_lines(text: str) -> list[str]:
    """Split into lines, normalizing line endings and trailing whitespace."""
    return [line.rstrip() for line in text.replace("\r\n", "\n").split("\n")]


def apply_knowledge_edit(find: str, replace: str) -> dict[str, Any]:
    """Apply one approved find/replace edit to the knowledge file."""
    return _apply_md_edit(_knowledge_path(), find, replace, "Knowledge")


# --- Guideline write-time validator (user mandate 2026-11-24) ---------------
# A guideline EDIT lands even when the new line is malformed: seen live
# 2026-11-23 21:10, two affinity lines ("MILF / OLDER-WOMAN is LIKED ...",
# "TRANS WOMEN are LIKED ...") were recorded with NO tier tag, so the app could
# not classify them as [ESSENTIAL] or [OCCASIONAL]. This validator runs AFTER a
# user-approved apply and only LOGS a confusion line per problem — it never
# blocks or alters the edit (pure diagnostics; AGENTS.md §21).
_TASTE_SIGNAL_RE = re.compile(
    r"\b(liked|disliked|likes|dislikes|avoid|avoided|favourite|favorite|"
    r"wanted again|affinity|affinities|prefers|preferred|enjoys|enjoyed)\b",
    re.IGNORECASE,
)
_TIER_TAG_RE = re.compile(r"\[(?:ESSENTIAL|OCCASIONAL)\]")
_LONG_GUIDELINE_CHARS = 900


def _validate_guideline_write(replace: str, full_content: str) -> None:
    """Log a CONFUSION line for each shape problem in an applied guideline edit.

    Diagnostics only: it reports on the text THIS edit wrote (so it does not
    re-report problems already in the file) and never changes the edit. Problems
    detected: a taste line with no tier tag, a run-on line longer than
    _LONG_GUIDELINE_CHARS, and a line duplicated elsewhere in the file.
    """
    counts: dict[str, int] = {}
    for raw in full_content.split("\n"):
        s = raw.strip()
        if s.startswith("- "):
            counts[s] = counts.get(s, 0) + 1
    for raw in replace.split("\n"):
        line = raw.strip()
        if not line.startswith("- "):
            continue
        if not _TIER_TAG_RE.search(line) and _TASTE_SIGNAL_RE.search(line):
            log_confusion(
                "guidelines-write",
                "a taste line was recorded with NO tier tag ([ESSENTIAL]/[OCCASIONAL])",
                line[:200],
            )
        if len(line) > _LONG_GUIDELINE_CHARS:
            log_confusion(
                "guidelines-write",
                f"a guideline line is {len(line)} chars (longer than {_LONG_GUIDELINE_CHARS}) - merge it into its family line",
                line[:200],
            )
        if counts.get(line, 0) > 1:
            log_confusion(
                "guidelines-write",
                "a guideline line is duplicated in the file - merge the copies",
                line[:200],
            )


def apply_guidelines_edit(find: str, replace: str) -> dict[str, Any]:
    """Apply one approved find/replace edit to the guidelines memory file."""
    result = _apply_md_edit(_guidelines_path(), find, replace, "Guidelines")
    if result.get("ok"):
        try:
            _validate_guideline_write(replace, _guidelines_path().read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("[Assistant] Guideline write validation could not run: %s", exc)
    return result


def apply_nano_banana_guidelines_edit(find: str, replace: str) -> dict[str, Any]:
    """Apply one approved find/replace edit to the Nano Banana guidelines file."""
    return _apply_md_edit(_nano_banana_guidelines_path(), find, replace, "Nano Banana Guidelines")
    """Apply one approved find/replace edit to the AI's own rules (either live Tier-0 file).

    `find` must occur exactly once across BOTH files; the file that holds it is edited."""
    from backend.tier0_rules import ALL_FILENAMES, count_occurrences, live_path

    counts = count_occurrences(find)
    total = sum(c for _fn, c in counts)
    if total > 1:
        logger.warning("[Assistant] System rules edit REJECTED: the search text was found %d times across the two rules files (%s).",
                       total, ", ".join(f"{fn}: {c}" for fn, c in counts))
        return {"ok": False, "error": f"The search text appears {total} times across the rules files — edit rejected to avoid changing the wrong spot."}
    if total == 1:
        fn = next(fn for fn, c in counts if c == 1)
        return _apply_md_edit(live_path(fn), find, replace, "System rules")
    # No exact match anywhere: let the whitespace-tolerant matcher try each file in turn.
    last: dict[str, Any] = {"ok": False, "error": "The search text was not found in the rules files."}
    for fn in ALL_FILENAMES:
        res = _apply_md_edit(live_path(fn), find, replace, "System rules")
        if res.get("ok"):
            return res
        last = res
    return last


def apply_prompt_template_edit(find: str, replace: str) -> dict[str, Any]:
    """Apply one approved find/replace edit to the live prompt-template file."""
    from backend.prompt_template import _path as _prompt_template_path

    return _apply_md_edit(_prompt_template_path(), find, replace, "Prompt template")


def _apply_md_edit(path: Path, find: str, replace: str, label: str) -> dict[str, Any]:
    """Apply one approved find/replace edit to a markdown memory file.

    Called ONLY after the user approved the diff in the UI. Exact match is
    tried first; if that fails, a whitespace-tolerant line match follows
    (models often paraphrase trailing spaces / line endings, which rejected
    a legitimate user-approved edit live on 2026-08-24).
    """
    content = path.read_text(encoding="utf-8")
    count = content.count(find)

    # ALREADY-APPLIED GUARD (fix 2026-09-25, seen live 06:45): the SAME approved
    # edit was applied TWICE (a duplicate action card) — the second apply
    # re-matched its find INSIDE the first apply's replacement and inserted the
    # new text a second time, so the guideline line existed twice and the NEXT
    # edit rejected with "search text found 2 times", stopping an Approve All
    # batch. If the NEW text already exists verbatim in the file, applying this
    # edit would only duplicate content — reject loudly instead. This MUST run
    # BEFORE the exact-match apply below (that branch returns first).
    if replace and replace != find and content.count(replace) > 0:
        logger.warning(
            "[Assistant] %s edit REJECTED (already-applied guard): the new text is already in the file verbatim — refusing to duplicate it.",
            label,
        )
        return {
            "ok": False,
            "error": "The new text is already present in the file — this edit appears to have been applied already (double-approval guard). Nothing to change.",
        }

    if count == 1:
        if not replace.strip() and find.strip():
            # DELETE (2026-12-21): an empty replacement removes the text; also swallow the line break
            # after it (and one surplus blank line) so no empty gap is left behind.
            _i = content.index(find)
            _e = _i + len(find)
            if content[_e:_e + 2] == "\r\n":
                _e += 2
            elif content[_e:_e + 1] == "\n":
                _e += 1
            if (_i == 0 or content[max(0, _i - 2):_i] == "\n\n") and content[_e:_e + 1] == "\n":
                _e += 1
            new_content = content[:_i] + content[_e:]
            path.write_text(new_content, encoding="utf-8")
            logger.info("[Assistant] %s edit APPLIED (user-approved DELETE, exact match): removed %d chars.", label, len(find))
            return {"ok": True, "message": f"{label} file updated (text removed)."}
        new_content = content.replace(find, replace, 1)
        path.write_text(new_content, encoding="utf-8")
        logger.info("[Assistant] %s edit APPLIED (user-approved, exact match): replaced %d chars with %d chars.", label, len(find), len(replace))
        return {"ok": True, "message": f"{label} file updated."}
    if count > 1:
        logger.warning("[Assistant] %s edit REJECTED: search text found %d times (expected exactly 1).", label, count)
        return {"ok": False, "error": f"The search text appears {count} times — edit rejected to avoid changing the wrong spot."}

    # Fallback: match whole lines ignoring trailing whitespace / CRLF drift.
    content_lines = _norm_lines(content)
    find_lines = [line for line in _norm_lines(find)]
    stripped_find = "\n".join(find_lines).strip()
    if not stripped_find:
        return {"ok": False, "error": "The search text was empty — no changes made."}
    matches = [
        i for i in range(len(content_lines) - len(find_lines) + 1)
        if all(content_lines[i + j].rstrip() == find_lines[j].rstrip() for j in range(len(find_lines)))
    ]
    if len(matches) != 1:
        # Fallback 2: collapse ALL whitespace differences (line breaks, double
        # spaces, indentation, blank lines) and compare again — models often
        # reflow paragraphs while keeping the words identical.
        def _collapse(s: str) -> str:
            return re.sub(r"\s+", " ", s).strip()

        find_collapsed = _collapse(stripped_find)
        nonblank = [(idx, _collapse(line)) for idx, line in enumerate(content_lines) if _collapse(line)]
        # Compare EVERY contiguous span of non-blank lines against the fully
        # collapsed search text. This survives REFLOWED quotes too (the model
        # putting the line breaks in different places), because only the
        # words-and-spaces sequence matters — not where lines break.
        matches2 = []
        for k in range(len(nonblank)):
            acc = ""
            for m in range(k, len(nonblank)):
                acc = f"{acc} {nonblank[m][1]}".strip()
                if acc == find_collapsed:
                    matches2.append((k, m))
                    break
                if len(acc) > len(find_collapsed):
                    break  # longer than the target — no longer span can match
        if len(matches2) == 1:
            # Positions are among NON-BLANK lines; map back to the real
            # first/last matched line indexes so the replacement splices in
            # exactly where the quoted block sat (blank lines around it stay).
            k, m = matches2[0]
            start = nonblank[k][0]
            end = nonblank[m][0]
            replace_lines = _norm_lines(replace) if replace.strip() else []
            new_lines = content_lines[:start] + replace_lines + content_lines[end + 1:]
            path.write_text("\n".join(new_lines), encoding="utf-8")
            logger.info("[Assistant] %s edit APPLIED (user-approved, whitespace-collapsed match at line %d): %d lines -> %d lines.", label, start + 1, len(find_lines), len(replace_lines))
            return {"ok": True, "message": f"{label} file updated."}

        # Fallback 3 (session 223, 2026-09-30): collapse ALL whitespace across
        # the WHOLE document and find the collapsed search text as a SUBSTRING
        # — not only whole-line spans. A find that STARTS MID-LINE (a sentence
        # wrapped across two lines) can never match the line-span fallbacks:
        # seen live 2026-09-30 19:21, when the REALISM guideline edit was
        # rejected 4x because its find sentence began at the end of a wrapped
        # line. Locate the collapsed match, map it back to the original
        # character span, and splice the replacement exactly there.
        def _collapse_with_map(s: str) -> tuple[str, list[int]]:
            chars: list[str] = []
            idx_map: list[int] = []  # collapsed index -> original index (-1 for a collapsed space)
            pending_space = False
            for i, ch in enumerate(s):
                if ch.isspace():
                    pending_space = True
                    continue
                if pending_space and chars:
                    chars.append(" ")
                    idx_map.append(-1)
                chars.append(ch)
                idx_map.append(i)
                pending_space = False
            return "".join(chars), idx_map

        doc_collapsed, doc_map = _collapse_with_map(content)
        occurrences = doc_collapsed.count(find_collapsed)
        if occurrences == 1:
            pos = doc_collapsed.find(find_collapsed)
            start_orig = doc_map[pos]
            end_orig = doc_map[pos + len(find_collapsed) - 1] + 1
            new_content = content[:start_orig] + replace + content[end_orig:]
            path.write_text(new_content, encoding="utf-8")
            logger.info("[Assistant] %s edit APPLIED (user-approved, collapsed-substring splice at char %d): replaced %d chars with %d chars.", label, start_orig, len(find), len(replace))
            return {"ok": True, "message": f"{label} file updated."}
        if occurrences > 1:
            logger.warning("[Assistant] %s edit REJECTED: collapsed search text found %d times (expected exactly 1).", label, occurrences)
            return {"ok": False, "error": f"The search text appears {occurrences} times — edit rejected to avoid changing the wrong spot."}

        # Fallback 4 (session 225, 2026-10-01): tolerate a TRAILING-PUNCTUATION
        # difference. The model often "finishes" a line with a period/comma that
        # is NOT in the file (seen live 2026-10-01 11:30: the find ended
        # "seeds)." while the file line ended "seeds)"), which broke every match
        # above. Strip trailing punctuation from the find and retry the
        # collapsed-substring splice; apply ONLY when it then matches exactly
        # once (so a wrong spot can never be changed).
        find_trimmed = find.rstrip().rstrip(".,;:!?")
        if find_trimmed and find_trimmed != find:
            trimmed_collapsed = _collapse(find_trimmed)
            occ_t = doc_collapsed.count(trimmed_collapsed)
            if occ_t == 1:
                pos = doc_collapsed.find(trimmed_collapsed)
                start_orig = doc_map[pos]
                end_orig = doc_map[pos + len(trimmed_collapsed) - 1] + 1
                new_content = content[:start_orig] + replace + content[end_orig:]
                path.write_text(new_content, encoding="utf-8")
                logger.info("[Assistant] %s edit APPLIED (user-approved, trailing-punctuation-tolerant match at char %d): replaced %d chars with %d chars.", label, start_orig, len(find), len(replace))
                return {"ok": True, "message": f"{label} file updated."}
            if occ_t > 1:
                logger.warning("[Assistant] %s edit REJECTED: trailing-punctuation-tolerant search text found %d times (expected exactly 1).", label, occ_t)
                return {"ok": False, "error": f"The search text appears {occ_t} times — edit rejected to avoid changing the wrong spot."}

        # Still nothing: build CLOSEST-MATCH hints so the model can correct its
        # verbatim quote on the next attempt (user mandate 2026-08-25).
        first_line = next((l for l in (_collapse(x) for x in find_lines) if l), "")
        scored = sorted(
            ((_collapse(line), idx) for idx, line in enumerate(content_lines) if _collapse(line)),
            key=lambda t: difflib.SequenceMatcher(None, first_line, t[0]).ratio(),
            reverse=True,
        )
        hints = [f"line {idx + 1}: {text[:90]}" for text, idx in scored[:3]]
        detail = f"{len(matches)} possible locations" if matches else "no matching text"
        logger.warning("[Assistant] %s edit REJECTED (%s): searched: %.120s | closest lines: %s", label, detail, find, " || ".join(hints))
        return {
            "ok": False,
            "error": (
                f"The search text did not match the {label.lower()} file "
                f"({detail}). Closest lines actually in the file: "
                + " | ".join(hints)
                + ". Retry with 'find' copied VERBATIM from one of those lines."
            ),
        }
    replace_lines = _norm_lines(replace)
    new_lines = content_lines[:matches[0]] + replace_lines + content_lines[matches[0] + len(find_lines):]
    path.write_text("\n".join(new_lines), encoding="utf-8")
    logger.info("[Assistant] %s edit APPLIED (user-approved, whitespace-tolerant match at line %d): %d lines -> %d lines.", label, matches[0] + 1, len(find_lines), len(replace_lines))
    return {"ok": True, "message": f"{label} file updated."}


# ------------------------------------------------------------------ Live app-state capture

class _RecentLogHandler(logging.Handler):
    """Keeps the last N formatted log lines in a ring buffer.

    A line logged while code runs for a session goes to that session's buffer
    (A.recent_logs); every other line goes to `shared`, which all sessions see.

    Attached to the ROOT logger so lines from every component ([Server],
    [PodManager], [ComfyClient], ...) are captured. Secrets never reach the
    log in the first place (runpod_manager redacts before logging), so the
    buffer is safe to show to the assistant and the /api/debug/state endpoint.
    """

    def __init__(self, capacity: int = 80) -> None:
        super().__init__()
        self.shared: deque[tuple[int, str]] = deque(maxlen=capacity)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            entry = (next(_event_seq), self.format(record))
            if session_ctx.current():
                A.recent_logs["lines"].append(entry)
            else:
                self.shared.append(entry)
        except Exception:
            pass  # never let log capture break the app


_log_capture = _RecentLogHandler(capacity=80)
# TIMEZONE-EXPLICIT FORMATTER (user mandate 2026-08-31): the assistant's log
# capture must match dashboard.log's format (with the CST zone) so the
# snapshot the AI sees is consistent with the file a human reads.
from backend.logging_utils import TzFormatter  # noqa: E402
_log_capture.setFormatter(TzFormatter(
    "%(asctime)s [%(name)s] %(levelname)s: %(message)s", datefmt="%H:%M:%S"))
logging.getLogger().addHandler(_log_capture)


def get_recent_logs(limit: int = 50) -> list[str]:
    """Return up to `limit` most recent log lines (oldest first)."""
    entries = list(_log_capture.shared)
    if session_ctx.current():
        own = A.recent_logs
        entries = sorted(list(own["lines"]) + [e for e in entries if e[0] > own["floor"]])
    return [line for _, line in entries][-limit:]


def clear_recent_logs() -> None:
    """Empty the log ring buffer (fix 2026-09-22, user mandate).

    Clear Chat must start a TRULY fresh conversation — nothing from the
    previous chat may leak into the next request. The snapshot embeds the
    last 50 log lines, and lines like "[Dashboard] Feedback episode for X
    sent to the assistant" told the AI an episode was attached even after
    Clear Chat. Clearing the buffer removes ALL prior-turn log evidence.
    """
    if session_ctx.current():
        own = A.recent_logs
        own["lines"].clear()
        own["floor"] = next(_event_seq)   # hides older shared lines from this session only
    else:
        _log_capture.shared.clear()
    logger.info("[Assistant] Recent-log ring buffer cleared.")


# THINKING HISTORY (user mandate 2026-10-02, Mods_to_make.md line 25): the AI's
# own reasoning blocks, kept PER SESSION, kept in memory so the AI can
# OPTIONALLY fetch them when it decides it needs them. They are NEVER fed back
# automatically (that caused a self-reinforcing refusal loop — see the
# AI-behavior filter below); the fetch is strictly opt-in. Cleared on Clear Chat.
_THINKING_HISTORY_MAX = 40


def record_thinking(reasoning: str, reply: str = "") -> None:
    """Append one turn's reasoning block to the active-session thinking history."""
    text = (reasoning or "").strip()
    if not text or not session_ctx.current():
        return
    history = A.thinking_history
    history.append({
        "turn": len(history) + 1,
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "reasoning": text,
        "reply_excerpt": (reply or "").strip(),
    })
    if len(history) > _THINKING_HISTORY_MAX:
        del history[: len(history) - _THINKING_HISTORY_MAX]


def get_thinking_history(limit: int = 0) -> list[dict[str, Any]]:
    """Return the active-session thinking blocks (oldest first). limit=0 -> all."""
    history = A.thinking_history if session_ctx.current() else []
    if limit and limit > 0:
        return history[-limit:]
    return list(history)


def clear_thinking_history() -> None:
    """Empty the thinking history (Clear Chat starts a truly fresh session)."""
    if session_ctx.current():
        A.thinking_history.clear()
    logger.info("[Assistant] Thinking history cleared.")


def build_debug_state(ui_state: dict[str, Any] | None = None) -> dict[str, Any]:
    """Collect a secret-free snapshot of the whole app's live state.

    Used by the assistant (real-time awareness) and by GET /api/debug/state.
    """
    if session_ctx.current():
        pod = runpod_manager.state.to_dict()
    else:  # no chat session (debug page, listeners): no pod is known
        from backend.runpod_manager import PodState
        pod = PodState().to_dict()

    workflows: list[str] = []
    try:
        from backend.recipe_library import load_library

        workflows = sorted(
            (w.get("name") or w.get("id") or "") for w in load_library().get("workflows", {}).values()
        )
    except Exception:
        pass

    # GENERATION HISTORY REMOVED (user mandate 2026-09-23): the AI must see NO
    # generation history at all — no recent_generations, no outputs_count, no
    # latest_output. (Originally added 2026-08-24 in e05aed1; never wanted.)

    # Tracking summary — the AI's learned memory of what was tested and how
    # the user rated it. Lets the assistant guide future model/prompt choices.
    tracking: dict[str, Any] = {}
    try:
        from backend.model_tracking import get_summary
        tracking = get_summary()
    except Exception as exc:
        logger.warning("[Assistant] Could not read tracking summary: %s", exc)

    # LOG-LINES POLICY (user mandate 2026-09-23): regular requests (normal
    # planning, generation, chat) carry ZERO log lines. Log lines attach
    # AUTOMATICALLY only when they are needed for real-time debugging:
    # (a) the last agent run or generation FAILED, or (b) the user's message
    # reads like a bug report. No approval gate — the app decides.
    recent_logs = get_recent_logs(50)

    return {
        "pod": pod,
        "comfy_ready": bool(pod.get("comfy_ready")),
        "workflows": workflows,
        "recent_logs": recent_logs,
        "openrouter_model": get_active_model(),
        "openrouter_configured": bool(_openrouter_api_key()),
        "hf_token_configured": bool(HF_TOKEN),
        "civitai_token_configured": bool(CIVITAI_API_KEY),
        "ui_state": ui_state or {},
        "tracking": tracking,
    }


# BUG-REPORT DETECTOR (user mandate 2026-09-23): matches messages that are
# reporting a problem, so the snapshot can auto-attach the recent log tail for
# real-time debugging without any approval step.
_BUG_REPORT_RE = re.compile(
    r"\b(error|failed|failure|broken|crash|crashed|not working|doesn'?t work|"
    r"won'?t|stuck|froze|frozen|hang|hangs|hanging|stall|stalled|"
    r"why did|what happened|something.?s wrong|went wrong|wrong with)\b",
    re.IGNORECASE,
)


def _needs_log_tail(message: str | None) -> bool:
    """True when the recent log tail should be attached to this request.

    Attached when (a) the last agent run or generation FAILED (the app knows
    this state), or (b) the user's message reads like a bug report. Regular
    planning/generation/chat requests never carry log lines.
    """
    # (a) app-known failure state.
    try:
        gen_err = get_last_generation_error()
        if gen_err:
            return True
    except Exception:
        pass
    try:
        _rm_state = runpod_manager.state  # this chat session's pod
        last_run = getattr(_rm_state, "last_agent_run_status", "") or ""
        if str(last_run).lower() in ("failed", "error", "cancelled"):
            return True
    except Exception:
        pass
    # (b) bug-report phrasing in the user's message.
    if message and _BUG_REPORT_RE.search(message):
        return True
    return False


_CONFUSION_REPLY_RE = re.compile(
    r"(i'?m (?:not sure|unsure)|i don'?t know|unclear|unknown purpose|no idea what|"
    r"uncertain (?:what|which|about))",
    re.IGNORECASE,
)


def _scan_reply_for_confusion(reply: str) -> None:
    """Auto-detect stated uncertainty in the AI's reply and log it to the
    confusion ledger (user mandate 2026-09-23). The AI may also call
    log_confusion explicitly; this catches the cases where it merely writes
    its uncertainty in prose."""
    if not reply:
        return
    m = _CONFUSION_REPLY_RE.search(reply)
    if m:
        snippet = reply[max(0, m.start() - 60):m.end() + 160].replace("\n", " ").strip()
        log_confusion("reply-prose", "the AI stated an uncertainty in its reply", snippet[:240])


def log_confusion(subject: str, unknown: str, guess: str = "") -> None:
    """CONFUSION LEDGER (user mandate 2026-09-23): the AI calls this whenever
    it is unsure about something (an unnamed LoRA's purpose, an ambiguous
    rule, an unknown state) INSTEAD of silently guessing.

    Writes a structured line to dashboard.log AND appends a JSON line to
    dist/ai_confusions.jsonl so the developer (Roo) can scan, investigate and
    propose fixes in later sessions. Pure logging — nothing is fed back to
    the AI automatically, so no approval is needed for logging itself.
    """
    line = f"CONFUSION: {subject}: {unknown}" + (f" — guessed: {guess}" if guess else "")
    logger.info("[Assistant] %s", line)
    try:
        from backend.config import BASE_DIR
        import json as _json
        import time as _time
        entry = {
            "ts": _time.strftime("%Y-%m-%d %H:%M:%S"),
            "subject": subject,
            "unknown": unknown,
        }
        if guess:
            entry["guess"] = guess
        with (BASE_DIR / "ai_confusions.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(_json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception as exc:
        logger.warning("[Assistant] Could not append to the confusion ledger: %s", exc)


def _visual_analysis_protocol() -> str:
    """The VISUAL ANALYSIS PROTOCOL injected into the system prompt whenever
    the user's message carries attached image(s).

    VISUAL TASTE ANALYSIS FEATURE (user-approved plan 2026-09-25; amended by
    user mandate 2026-09-30): images are CONTEXT — analysis happens ONLY when
    the user explicitly asks for it, and only for the image(s) they asked
    about. Without an explicit request the AI keeps the image as context and
    never runs the analysis format. Feedback from the user starts a
    DISCUSSION FIRST (restate understanding, ask what they want, ask whether
    to record it) — edit cards come only after that. The criteria list is
    rendered LIVE from backend/model_tracking.py so the analysis and the
    feedback window always share the same list 1:1. NO EXAMPLES of
    scenes/tastes here (user mandate 2026-09-24) — pure process only.
    """
    try:
        from backend.model_tracking import get_feedback_criteria
        # The visual analysis judges a STILL image, so the video-only criteria
        # (media "video") are excluded here — they belong to the clip feedback.
        crit_lines = [
            f'  - "{c["key"]}" ({c["label"]}): {c["description"]}'
            for c in get_feedback_criteria() if c.get("media") != "video"
        ]
    except Exception as exc:
        logger.error("[Assistant] Could not render the feedback criteria for the visual protocol (%s).", exc)
        crit_lines = []
    crit_block = "\n".join(crit_lines) if crit_lines else "  (criteria list unavailable — analyze the obvious visual qualities)"
    return (
        "\n\n===================== VISUAL ANALYSIS PROTOCOL (images are attached) =====================\n"
        "One or more ACTUAL IMAGES are attached to this message. The image(s) are CONTEXT — they tell you\n"
        "what the user is talking about. Do with the image(s) ONLY what the user asks.\n"
        "ANALYSIS IS NEVER AUTOMATIC (user mandate 2026-09-30): if the user EXPLICITLY asks for an\n"
        "analysis, produce the VISUAL ANALYSIS below in the exact format — for exactly the image(s) they\n"
        "asked about, never the others. If the user asks something else about the image, do that instead.\n"
        "If the user makes NO mention of analyzing the image, do NOT analyze it: keep the image as\n"
        "context, respond to what the user actually wrote, and move on.\n\n"
        "WHICH IMAGES TO ANALYZE (direct action): when the user asks you to analyze image(s), analyze\n"
        "ONLY the image(s) from the MOST RECENT image turn — the last point in the conversation where\n"
        "new image(s) appeared (a generation the user just received, or the image(s) attached to their\n"
        "current message). One or two text-only messages after that turn do not change the target.\n"
        "NEVER also analyze older images from earlier in the conversation, even when they are attached\n"
        "to the current message alongside the recent ones. If the user's current message carries no\n"
        "image and your replies since the last image turn carried no images either, do NOT guess which\n"
        "images they mean — ASK the user which images to analyze.\n\n"
        "WHEN THE USER GIVES FEEDBACK (their opinion of the image) WITHOUT asking for an analysis:\n"
        "do NOT run the analysis format and do NOT propose edit cards in that reply. Reply in plain\n"
        "conversation: restate what you understood they liked/disliked in your own words, ask the short\n"
        "questions needed to pin down exactly what they want, and ask whether they want you to record\n"
        "it. Edit cards come ONLY after that discussion (see DISCUSS BEFORE YOU EDIT).\n\n"
        "EXPERIMENT FEEDBACK (user mandate 2026-11-02; timing relaxed 2026-11-27): the discuss-first rule\n"
        "above does NOT apply when the message is experiment feedback (it opens with \"Experiment feedback\") -\n"
        "that message IS the discussion; the user already reviewed the round and scored it. Do NOT emit\n"
        "record_feedback cards there: the app already saved the scores and notes. The user may rate SEVERAL\n"
        "rounds before any memory edit is made: do NOT force edit cards into the SAME reply as each verdict.\n"
        "When the user asks you to record, or is clearly done rating, emit the edit cards from the COLLECTIVE\n"
        "results, following RECORDING RESULTS in your rules.\n\n"
        "ANALYSIS FORMAT (per attached image; label each image when several are attached; used ONLY when\n"
        "the user explicitly requested an analysis).\n"
        "Answer with one review card per attached image (CARD BLOCKS in your rules; name the image in its\n"
        "title when several are attached), concise yet thorough. EVERY fact appears in EXACTLY ONE field.\n"
        "- verdict: the review card's verdict (1-2 sentences max), your overall read of the image with the\n"
        "  single main reason for the score.\n"
        "- score: a PREDICTED match PERCENTAGE (0-100) for how well it matches THIS user's taste.\n"
        "- works: what the image IS and does well. Describe pixels, not the prompt: composition, lighting,\n"
        "  subject rendering, styling, technical quality, and where it visibly ALIGNS with the user's known\n"
        "  taste. Keep every concern, flaw, and uncertainty for the fix list.\n"
        "- fix: everything the user should look at, in the review card's fix list: where the image likely\n"
        "  CONFLICTS with their taste (your mismatch hunt lands HERE), flaws and artifacts, criteria you are\n"
        "  unsure about, and experiment ideas the image suggests. Group related points; do NOT list every\n"
        "  criterion separately.\n"
        "Close with ONE short plain question asking for the user's verdict and any corrections to your\n"
        "analysis. Their answer closes the calibration loop (see the VISUAL ANALYSIS section above).\n"
        "Be as CONCISE as the image allows — no filler, no padding, no restating the prompt — but never\n"
        "omit a real finding just to be brief. You still reason per criterion\n"
        "silently (the criteria list below drives your calibration); the card is for the user, and the\n"
        "per-criterion predictions are recorded in the edit (target: taste_profile) round — the edit MUST\n"
        "carry a round object with a match/partial/miss prediction for EVERY criterion you judged. When the\n"
        "analysis is about a CHARACTER or BODY TYPE, the refinement goes to THAT definition\n"
        "(edit_character / edit_body_type) — do NOT write the refinement into the taste profile; a\n"
        "taste_profile edit is only for a GENERAL taste learning, and only when the user asks for it.\n\n"
        "CRITERIA (the same list the user's feedback window shows — analyze and predict per criterion):\n"
        f"{crit_block}\n\n"
        "HARD RULES:\n"
        "- DETAILS NEVER DRIVE THE VERDICT (user mandate 2026-09-25): any experiment or\n"
        "  recipe metadata attached with the image(s) — the tested variable, role, intent,\n"
        "  prompt, model, settings, seed — is CONTEXT ONLY. Derive EVERY observation and the\n"
        "  verdict from the PIXELS ALONE. Never let the stated hypothesis, intent, or variable\n"
        "  sway a verdict, and never phrase a finding as confirming or disconfirming the\n"
        "  hypothesis. NEVER cite the tested variable, the batch's purpose, or 'the axis this\n"
        "  batch is probing' as a REASON for any observation — the reason must be a visible\n"
        "  pixel fact. Judge ABSOLUTE qualities first (is she actually fat, by itself?), THEN\n"
        "  relative differences within the set. A variant being larger/smaller than the\n"
        "  baseline is a RELATIVE difference, not an absolute flaw — do not call it a failure\n"
        "  just because the experiment was testing that boundary.\n"
        "- MISMATCH HUNT FIRST (anti-sycophancy): BEFORE concluding anything matches the user's taste,\n"
        "  actively look for where the image CONTRADICTS it. Vision models flatter; force the mismatches\n"
        "  into part 3 before confirming genuine matches. Never call something a match just because the\n"
        "  preference exists.\n"
        "- EDITS ONLY AFTER DISCUSSION (user mandate 2026-09-30): an analysis reply does NOT emit edit\n"
        "  cards by itself. Present the analysis, then ASK the user whether they want the findings\n"
        "  recorded; emit the edit cards (target: taste_profile / guidelines) only after they agree.\n"
        "  Never say you saved/recorded/updated anything unless the approval cards are VISIBLE in THIS\n"
        "  reply — a save claim without cards is a failure.\n"
        "- NO GENERATION PLANS FROM AN ANALYSIS (user mandate 2026-09-25): an image-analysis reply may\n"
        "  ONLY propose approval cards (edit with target taste_profile / guidelines / model:<filename>,\n"
        "  or edit_character / edit_body_type when the analysis is about a character or body type). It must\n"
        "  NEVER emit an app-plan block, a generation action, or an offer to generate another image —\n"
        "  analysis updates the taste profile, guidelines, or the character/body type ONLY. If the image\n"
        "  suggests something worth generating, name it as a future-work idea in part 3 and STOP; the user\n"
        "  decides whether and what to generate, in their own words, through the AI panel.\n"
        "- Your predictions are PREDICTIONS. Never record one as the user's opinion; the profile and\n"
        "  guidelines change only via user-approved edit actions (target: taste_profile / guidelines) AFTER\n"
        "  the user gives their verdict.\n"
        "- If the user's message also asks a question, answer it AFTER the analysis block.\n"
        "- If the attached image is not a generated image (a reference, an import, anything else), analyze\n"
        "  it the same way — the criteria still apply — and say what kind of image you are looking at.\n"
        "- If the attached images belong to an EXPERIMENT (their group / variable / role / image ID are\n"
        "  listed in the message), ALSO compare them against each other and against the tested variable —\n"
        "  which image serves the user's taste best and what the variable actually changed — while still\n"
        "  deriving every observation from the PIXELS alone (the details are context, never the verdict).\n"
        "==============================================================================================\n"
    )


# ==========================================================================
# TIER 0 BASE PROMPT (context-fetch redesign, user-approved plan 2026-09-25)
# ==========================================================================
# The ALWAYS-SENT system prompt. It carries ONLY behavioral rules (identity,
# content policy, output formats, the two-phase fetch protocol, the creative
# process, tier semantics, speed/money/secrets). ALL factual/data blocks (the
# knowledge manual, the guidelines body, the model library, GPU catalog, pod
# state, queue, logs, taste profile, recipes) are FETCHED on demand via the
# ```context-fetch block — see backend/context_fetchers.py. This replaces the
# old ~75k-token always-sent block (a compiled-in system prompt and action list +
# guidelines file + knowledge file) with a ~1-2k-token Tier 0.
# The two Tier-0 text blocks (the base rules and the creative-process tail) now live in
# their own LIVE files, backend/tier0_rules.md and backend/tier0_creative_process.md, loaded
# by backend/tier0_rules.py at request time (user request 2026-12-13) and edited through the
# approval-gated `system_rules` target — no rebuild is needed to change a rule.


def _log_payload_size(system: str, messages: list[dict[str, Any]]) -> None:
    """Log the assembled payload size (context-fetch redesign, plan section 11).

    Proves the token savings and gives the harness a line to parse:
    "[Assistant] Payload assembled: N chars (~M approx tokens); Tier 0 system
    prompt = K chars." The old always-sent block was ~301k chars; the new Tier 0
    is ~9k, so this line makes the reduction auditable per request.
    """
    total = 0
    for m in messages:
        c = m.get("content")
        if isinstance(c, str):
            total += len(c)
        elif isinstance(c, list):
            for part in c:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    total += len(part["text"])
    logger.info(
        "[Assistant] Payload assembled: %d chars (~%d approx tokens); Tier 0 system prompt = %d chars.",
        total, total // 4, len(system),
    )


def _tier0_rules_text() -> str:
    """The base rules, read from their live file at request time (see backend/tier0_rules.py)."""
    from backend.tier0_rules import rules_text

    return rules_text()


def _tier0_creative_process_text() -> str:
    """The creative-process tail, read from its live file at request time."""
    from backend.tier0_rules import creative_process_text

    return creative_process_text()


def _prompt_template_block() -> str:
    """The live image prompt template, read at request time (NO rebuild).

    The template lives in its OWN data file (prompt_template.md, next to the
    exe) so the agent can edit it through the approval-gated edit path and the
    change takes effect on the next request — a rebuild is never needed. When
    the file is missing the block is empty and the rest of the prompt is
    unaffected.
    """
    from backend.prompt_template import load_text as _load_prompt_template

    text = _load_prompt_template().strip()
    if not text:
        return ""
    return "\n\n" + text + "\n"


def build_system_prompt_parts() -> list[tuple[str, str]]:
    """The Tier 0 system prompt as its NAMED pieces, in send order.

    PROMPT VIEWER (user request 2026-09-26): the dashboard shows the exact
    prompt sent to the AI, with each piece collapsible. The system message is
    itself assembled from four pieces, so it is returned as four labeled parts
    instead of one opaque blob. build_system_prompt() joins these in order, so
    the bytes actually sent are IDENTICAL to the previous single concatenation.
    """
    from backend import context_fetchers
    return [
        ("System prompt — base rules", _tier0_rules_text() + _prompt_template_block()),
        (
            "System prompt — request-type map",
            "\n\n## REQUEST-TYPE MAP (required fetches — a floor, never a ceiling; fetch anything anytime)\n\n"
            + context_fetchers.request_type_map_text(),
        ),
        (
            "System prompt — fetcher catalog",
            "\n\n## FETCHER CATALOG (everything you can fetch — complete list)\n\n"
            + context_fetchers.catalog_text(),
        ),
        ("System prompt — creative process (tail)", "\n\n" + _tier0_creative_process_text()),
    ]


def build_system_prompt() -> str:
    """Assemble the Tier 0 system prompt (always sent, byte-identical per turn).

    The request-type map and the fetcher catalog are appended from
    backend.context_fetchers so the AI always knows what it can fetch. This is
    the ONE shared assembly used by chat(), chat_stream() and the agent loop, so
    they can never drift (context-fetch redesign, plan section 13).
    """
    return "".join(text for _label, text in build_system_prompt_parts())


# AI-BEHAVIOR LOG FILTER (fix 2026-09-21, seen live): the snapshot embeds the
# last 50 log lines, and _log_ai_behavior() writes every turn's AI THINKING /
# REPLY / ACTIONS / PLAN into those logs. Feeding the AI its OWN prior
# reasoning caused a self-reinforcing refusal loop — after Clear Chat the model
# read its own logged refusal ("The assistant's own prior thinking (shown in
# the logs) indicates it should decline") and refused again. The AI must see
# app activity (pod, downloads, errors) but NEVER its own prior turns, and
# NEVER the per-turn summary lines that leak prior user messages.
_AI_BEHAVIOR_START = "===== AI BEHAVIOR (turn) ====="
_AI_BEHAVIOR_END = "===== END AI THINKING ====="
_AI_TURN_SUMMARY_RE = re.compile(
    r"\[Assistant\].*(Reply received|Streamed reply received|Reply proposes|"
    r"Sending chat to |Streaming chat to |State snapshot built)"
)


def _filter_ai_behavior_logs(recent: list[str]) -> list[str]:
    """Strip the AI's own prior turns out of the snapshot's log lines.

    Removes: the whole AI BEHAVIOR block (thinking/reply/actions/plan text),
    the one-line turn summaries that echo prior user messages, and any line
    that reveals a prior feedback-episode attachment (fix 2026-09-22, seen
    live: after Clear Chat the AI read "[Dashboard] Feedback episode for X
    sent to the assistant" in the log and wrongly believed an episode was
    attached to the new message). Keeps all other app-activity lines so the
    AI can still diagnose pod/download errors.
    """
    out: list[str] = []
    in_block = False
    for line in recent:
        if _AI_BEHAVIOR_START in line:
            in_block = True
            continue
        if in_block:
            if _AI_BEHAVIOR_END in line:
                in_block = False
            continue
        if _AI_TURN_SUMMARY_RE.search(line):
            continue
        # FEEDBACK-EPISODE LEAK (fix 2026-09-22): a line like
        # "[Frontend] [Dashboard] Feedback episode for X sent to the assistant"
        # must never reach the AI — it leaks that a prior chat attached an
        # episode, which the AI then treats as attached to the CURRENT message.
        if "Feedback episode" in line and "sent to the assistant" in line:
            continue
        out.append(line)
    return out


# The CURRENT user message, set by the chat entry points right before the
# snapshot is built. Lets _needs_log_tail see bug-report phrasing without
# changing _build_state_snapshot's signature (two call sites with different
# callers would each need the parameter threaded through).
async def _build_state_snapshot(ui_state: dict[str, Any] | None = None) -> str:
    """Collect a compact, secret-free summary of the app's current state.

    ui_state comes from the dashboard and reflects what the user has SELECTED
    in the forms (GPU dropdown, models, prompt, ...) — even before a pod is
    launched. Async because the live GPU catalog needs an API call.
    """
    snap = build_debug_state(ui_state)
    pod = snap["pod"]
    lines = [
        f"- Pod status: {pod['status']} (ComfyUI ready: {'yes' if snap['comfy_ready'] else 'not yet'})",
        f"- Pod GPU (launched): {pod['gpu_label'] or 'no pod launched yet'}",
        f"- Current cost rate: ${pod['cost_per_hr']}/hr; estimated session spend: ${pod['estimated_cost']}",
        f"- Pod runtime: {pod['runtime_minutes']} min; idle for: {pod['idle_minutes']} min",
        f"- ComfyUI URL: {pod['comfy_url'] or 'not available yet'}",
    ]
    if pod["error"]:
        lines.append(f"- Last error: {pod['error']}")

    # LAST GENERATION ERROR (fix 2026-08-27): the most recent workflow
    # rejection, surfaced explicitly so the AI can diagnose it even if the
    # frontend's real-time error hook did not fire. This is the "Text
    # Multiline not found" / "Patch Sage Attention not found" class of failure.
    gen_err = get_last_generation_error()
    if gen_err:
        lines.append(f"- LAST GENERATION ERROR (diagnose this): {gen_err}")

    # Live GPU catalog (informational only — user mandate 2026-08-31: the AI
    # has NO GPU control, so this is context, never a pick list).
    try:
        gpus = await runpod_manager.list_gpu_types()
        cheapest = sorted([g for g in gpus if g.get("cost_per_hr")], key=lambda g: g["cost_per_hr"])[:8]
        gpu_lines = [f"    {g['label']} — ${g['cost_per_hr']}/hr" for g in cheapest]
        lines.append(f"- Available GPUs (8 cheapest of {len(gpus)}) — INFORMATIONAL ONLY. You have NO GPU control (user mandate 2026-08-31): the GPU is the user's dropdown selection or the app's auto-pick. Never emit set_gpu.")
        lines.extend(gpu_lines)
        # GPU PREFERENCES (user request 2026-09-24; favorites removed 2026-09-27):
        # one informational line only. The user's blacklist is USER-OWNED; the AI
        # can NEVER add, remove, or suggest changes to it and never sees the
        # reliability stats. The app's auto-pick ranks GPUs by their measured
        # boot reliability (proven first, untested cheapest-first, poor last).
        try:
            from backend.gpu_preferences import blacklisted_pairs
            _blacks = sorted(blacklisted_pairs())
            lines.append(
                f"- GPU preferences (USER-OWNED, context only): blacklisted GPU+cloud pairs = {_blacks or 'none'}. "
                "The app's auto-pick ranks GPUs by their measured boot reliability and never attempts blacklisted "
                "pairs. You have NO control over the blacklist and no action can change it."
            )
        except Exception as _gp_exc:
            logger.info("[Assistant] GPU preferences line skipped (%s).", _gp_exc)
    except Exception as exc:
        lines.append(f"- GPU catalog unavailable right now: {exc}")

    # WORKFLOW LIST REMOVED (user decision 2026-09-24): stored workflows carry
    # recipe names (the user's private tracking data) and the AI is forbidden
    # from running any of them — the list was pure token cost + a back-door
    # leak. The AI always builds fresh via build_workflow.
    # (GENERATION HISTORY LINE REMOVED — user mandate 2026-09-23: the AI never
    # sees outputs_count / latest_output / any generation history.)

    # RECIPES HIDDEN FROM THE AI (user decision 2026-09-24, model-selection
    # de-bias plan): the per-recipe model bundles were the #1 proximity-bias
    # source — the same 8-model stack repeated in recipe after recipe got
    # reused together ("proven stack"). The AI now sees NO recipe contents at
    # all: model selection comes ONLY from the flat BUILDING BLOCKS list below,
    # guided ONLY by each model's knowledge record (purpose, base, triggers,
    # strengths/weaknesses, works_with/conflicts_with) gathered from online
    # lookups. The local app UI keeps recipes grouped for the user's own
    # tracking; get_recipe_full() (the use_recipe path) still resolves them
    # server-side when the user explicitly names a recipe.
    try:
        from backend.recipe_library import catalog_for_assistant
        catalog = catalog_for_assistant()
        lines.append(f"- MODEL LIBRARY: {len(catalog.get('models', []))} known model(s). THIS IS THE ONLY SOURCE of models, LoRAs, and settings for CREATING AN IMAGE. NEVER browse Civitai/HuggingFace to pick a generation model and NEVER recommend a model from memory. Compose ONE best combination from the BUILDING BLOCKS below (checkpoint, LoRAs, and each setting value chosen SEPARATELY) and write it out with the real URLs — do NOT present multiple combos for the user to pick. RESEARCH IS DIFFERENT: you MAY search the web (read-only) for facts or a missing URL of a library model and propose the fix via edit_model_notes (field \"url\") — the user approves before anything is saved (knowledge section 13.5).")
        lines.append("  HOW TO SELECT: judge every model ONLY by its own knowledge record (purpose, base model, trigger words, strengths/weaknesses, works with/conflicts) and what it DOES for THIS prompt. A model with purpose UNKNOWN is a legitimate candidate: if it plausibly fits the prompt, either research it first (model_info / web search) or pick it and say its purpose is unverified — never skip it merely because its purpose is unknown. READ EVERY ENTRY (user mandate 2026-09-24): go through the WHOLE model/LoRA list and each description before you decide — the shuffled order means the best fit can be anywhere, and a pick made from the first few entries you happen to see is a guess, not a selection.")
        # BUILDING BLOCKS (user request 2026-08-26): the independent per-setting
        # elements the AI composes fresh combinations from. Each model block
        # carries its REAL download URL so the AI can write a concrete add_model
        # step (fix 2026-08-27: the AI invented "PICKED_FROM_COMBO" because it
        # could not see the URLs). The AI MUST pick a checkpoint, LoRAs, and each
        # setting value SEPARATELY from these blocks — never a whole recipe bundle.
        bb = catalog.get("building_blocks") or {}
        bb_ckpts = bb.get("checkpoints") or []
        bb_diffusion = bb.get("diffusion_models") or []
        bb_text = bb.get("text_encoders") or []
        bb_loras = bb.get("loras") or []
        bb_vaes = bb.get("vaes") or []
        bb_settings = bb.get("settings") or {}
        # PER-RUN SHUFFLE (user mandate 2026-09-24 — the AI picked the same ~6
        # checkpoints / ~17 LoRAs in ~40 straight plans even after the recipe
        # de-bias: the building-blocks list rendered in the SAME library order
        # every run and the model favored the top of the list). Every snapshot
        # renders the model lists in a FRESHLY SHUFFLED order, so no model can
        # win by position. Selection is by knowledge record ONLY.
        import random as _random
        _random.shuffle(bb_ckpts)
        _random.shuffle(bb_diffusion)
        _random.shuffle(bb_text)
        _random.shuffle(bb_loras)
        _random.shuffle(bb_vaes)
        for _bb_key in list(bb_settings.keys()):
            _random.shuffle(bb_settings[_bb_key])
        lines.append("  LIST ORDER IS RANDOM (anti-bias, user mandate 2026-09-24): the model/LoRA/setting lists below are SHUFFLED every run on purpose. Position means NOTHING — never favor a model because it appears early or late in a list. MANDATORY READING RULE (user mandate 2026-09-24): because the order is random, you CANNOT rely on memory or position — you MUST actually READ THROUGH EVERY model and LoRA in the lists below, with their knowledge-record descriptions (purpose, base, triggers, strengths/weaknesses, works with/conflicts), BEFORE choosing. Evaluate every candidate against the scene you designed, then select the best-fitting models for THIS prompt. Skipping models without reading them is a selection FAILURE — the best model for the scene may be anywhere in the shuffled list.")
        lines.append(f"- BUILDING BLOCKS (compose your combinations from these — each carries its REAL download URL): {len(bb_ckpts)} checkpoint(s), {len(bb_diffusion)} diffusion model(s), {len(bb_text)} text encoder(s), {len(bb_loras)} LoRA(s), {len(bb_vaes)} VAE(s).")
        lines.append("  EDITABLE MEMORY: each model's knowledge line below is editable via an `edit` action with target `model:<filename>` — copy a `field: value` segment VERBATIM as `find`.")
        # LOADER-REQUIREMENT HINTS (fix 2026-09-01): each building block now
        # carries what the app's graph builder will wire it up with, so the AI
        # plans the COMPLETE set up-front (diffusion needs text encoder + vae;
        # a lora is applied via MODEL+CLIP).
        # RESOLUTION ALWAYS FOLLOWS THE MODEL (user mandate 2026-09-20): each
        # base model shows its MAX resolution (16:9) so the AI uses the SELECTED
        # model's max — it NEVER picks a model for its resolution.
        def _mr(m: dict[str, Any]) -> str:
            mr = m.get("max_resolution")
            if isinstance(mr, (list, tuple)) and len(mr) == 2:
                return f"{mr[0]}x{mr[1]} (16:9 max)"
            return "2048x1152 (16:9 max)"
        # KNOWN-DEAD URL WARNING (user request 2026-09-22): URLs the app VERIFIED
        # dead at add_model time are annotated so the AI stops re-picking them.
        # The MODEL stays visible (user mandate — never hide a model); only the
        # dead LINK is flagged.
        def _dead_flag(u: Any, fn: Any = None) -> str:
            u = str(u or "")
            if not u:
                return ""
            try:
                from backend.agent_loop import _KNOWN_DEAD_URLS
                if u in _KNOWN_DEAD_URLS:
                    return " | ⚠ URL VERIFIED DEAD (HTTP 404) in a previous run — DO NOT use this URL; pick a DIFFERENT model with a working link"
            except Exception:
                pass
            # PERSISTED never-again store (user mandate 2026-09-25): the flag
            # survives app restarts via the single stall-history store.
            try:
                if fn:
                    from backend.stall_history import get_stalled_urls
                    if u in get_stalled_urls(str(fn)):
                        return " | ⚠ URL in the NEVER-AGAIN list (verified dead, or stalled on 2 different trusted GPUs) — DO NOT use this URL; pick a DIFFERENT model with a working link"
            except Exception:
                pass
            return ""
        # NO CAPS ANYWHERE (user mandate 2026-09-23): every model in the
        # building blocks is rendered — the old [:10]/[:5] caps hid models and
        # made the AI wonder whether unlisted ones were usable (the 17:06-run
        # confusion). ALL models, ALL LoRAs, ALL VAEs, every turn.
        def _knowledge_lines(m: dict[str, Any]) -> list[str]:
            """Render a model's KNOWLEDGE (user-approved plan 2026-09-23): what
            it is for, trigger words, comparisons — or an explicit UNKNOWN
            marker so the AI researches instead of guessing.

            UNIFIED EDIT (user mandate 2026-09-25): the SAME renderer is used at
            apply time (backend/memory_edit.py) so the AI can copy a
            `field: value` segment VERBATIM as the `find` of an `edit` action
            with target `model:<filename>`."""
            from backend.memory_edit import render_model_knowledge_line
            return render_model_knowledge_line(m).split("\n")
        # RECIPE CONTEXTS REMOVED (user decision 2026-09-24): no "contexts"
        # fields anywhere — which recipes used a model/setting is history the
        # AI must not see. Selection is knowledge-driven only.
        for ck in bb_ckpts:
            lines.append(f"    checkpoint: {ck.get('filename')} | url: {ck.get('url') or 'MISSING'}{_dead_flag(ck.get('url'), ck.get('filename'))} | max_resolution: {_mr(ck)} | loader: CheckpointLoaderSimple (supplies MODEL+CLIP+VAE itself)")
            lines.extend(_knowledge_lines(ck))
        for dm in bb_diffusion:
            lines.append(f"    diffusion model: {dm.get('filename')} | url: {dm.get('url') or 'MISSING'}{_dead_flag(dm.get('url'), dm.get('filename'))} | max_resolution: {_mr(dm)} | loader: UNETLoader (MODEL only — REQUIRES a text_encoder + vae queued too)")
            lines.extend(_knowledge_lines(dm))
        for te in bb_text:
            lines.append(f"    text encoder: {te.get('filename')} | url: {te.get('url') or 'MISSING'}{_dead_flag(te.get('url'), te.get('filename'))} | loader: CLIPLoader (CLIP only)")
            lines.extend(_knowledge_lines(te))
        # ALL LoRAs are listed (fix 2026-09-21, seen live 17:06 run): the old
        # [:10] cap hid 12 of 22 LoRA URLs, and the AI got stuck wondering
        # whether it could use the unlisted ones. Every model the AI can queue
        # must be visible with its URL.
        for lo in bb_loras:
            lines.append(f"    lora: {lo.get('filename')} | url: {lo.get('url') or 'MISSING'}{_dead_flag(lo.get('url'), lo.get('filename'))} | strength: {lo.get('strength') or 'default'} | loader: LoraLoader (applies to MODEL+CLIP)")
            lines.extend(_knowledge_lines(lo))
        for va in bb_vaes:
            lines.append(f"    vae: {va.get('filename')} | url: {va.get('url') or 'MISSING'}{_dead_flag(va.get('url'), va.get('filename'))} | loader: VAELoader (VAE only)")
            lines.extend(_knowledge_lines(va))
        for key, vals in bb_settings.items():
            for v in vals:
                lines.append(f"    setting {key}: {v.get('value')}")
        lines.append("    ONLY the models listed above have usable URLs — use only those. Never invent a URL or a filename.")
        lines.append("    NO LIMIT on how many models/LoRAs you may queue for one image (user mandate 2026-09-21): the lists above are the COMPLETE library — you may use ANY model in the library, in ANY quantity.")
        # LIBRARY WORKFLOWS are NOT sent to the AI (user mandate 2026-09-21): the
        # AI ALWAYS builds a fresh workflow from the queued models (set_workflow is
        # FORBIDDEN), so the stored workflow list was pure token cost + confusion.
        # Recipe-extracted workflows still exist in the library for use_recipe.
    except Exception as exc:
        lines.append(f"- Recipe library unavailable: {exc}")

    # GUIDELINES SYSTEM BLINDFOLD, TIGHTENED (user mandate 2026-08-25): the
    # snapshot contains NO raw data at all — no notes, correlations, generation
    # records, and NO automatic episode feed. Episodes reach the AI
    # ONLY when the USER submits feedback (that submission IS the consent);
    # the frontend then attaches that ONE episode to the next chat message.
    # Default input = guidelines file + this state summary + logs. Nothing else.

    # LOG-LINES POLICY (user mandate 2026-09-23): regular requests carry ZERO
    # log lines. The tail attaches AUTOMATICALLY only for real-time debugging —
    # (a) a failed generation/agent run, or (b) a bug-report-style message.
    # No approval gate: the app decides (user correction 2026-09-23).
    recent: list[str] = []
    if _needs_log_tail(A.snapshot_user_message if session_ctx.current() else ""):
        # AI-BEHAVIOR FILTER (fix 2026-09-21): the AI must NEVER see its own
        # prior thinking/replies — feeding it its own logged reasoning caused a
        # self-reinforcing refusal loop after Clear Chat. App-activity lines stay.
        recent = _filter_ai_behavior_logs(snap["recent_logs"])
        if recent:
            lines.append(f"- Recent app activity log ({len(recent)} lines, oldest first) — READ THIS: the app hit a failure or the user reported a problem — diagnose it:")
            lines.extend(f"    {line}" for line in recent)

    ui_state = snap.get("ui_state") or {}
    if ui_state:
        lines.append("- User's CURRENT form selections (what is chosen in the UI right now):")
        lines.append(f"    Selected GPU: {ui_state.get('selected_gpu') or '(nothing selected)'}")
        lines.append(f"    Disk size: {ui_state.get('disk_gb')} GB")
        # MODELS QUEUED — SERVER TRUTH (fix 2026-09-22, seen live): after a pod
        # terminates, the server queue is cleared but the frontend DOM rows are
        # NOT, so the AI used to see stale "models queued" and skipped add_model,
        # then build_workflow failed with "No models are queued". The server-side
        # queue (runpod_manager.state.queued_models) is what build_workflow /
        # launch_pod actually check — show THAT as authoritative, and only fall
        # back to the DOM rows when the server queue is empty AND a pod is
        # active (models queued in the UI but not yet launched).
        server_models = [dict(m) for m in (runpod_manager.state.queued_models or [])]
        dom_models = ui_state.get("models") or []
        if server_models:
            models = server_models
            lines.append(f"    Models queued for download (server queue — authoritative): {len(models)}")
        elif runpod_manager.state.status in ("running", "creating", "starting"):
            models = dom_models
            lines.append(f"    Models queued for download (UI rows — pod active, server queue empty): {len(models)}")
        else:
            models = []
            lines.append("    Models queued for download: 0 (the pod is offline — the queue was cleared; the plan MUST include add_model steps)")
        # INDEPENDENT-DESIGN BLINDING (user mandate 2026-09-24, Mods_to_make.md
        # "Now"): the queued/loaded list used to steer the AI into REUSING the
        # previous image's models (seen live 17:29 + 17:59: the AI's thinking
        # said "models already queued — enqueue only"). The FILENAMES AND URLS
        # are now HIDDEN from the snapshot — the AI sees only a COUNT plus a
        # fix/diagnostics label. A new design cannot be anchored by a list it
        # cannot see. (The BUILDING BLOCKS section still shows every library
        # model with its URL — that is the legitimate selection source.)
        if models:
            lines.append("    NOTE: the queued/loaded files are the LEFTOVER from previous work — for FIXES and diagnostics only. Their names and URLs are deliberately NOT shown: a new image's model set is designed from the BUILDING BLOCKS section alone (see the EVERY IMAGE IS DESIGNED FROM SCRATCH rule).")
        sel_workflow = ui_state.get("workflow") or ""
        lines.append(f"    Selected workflow: {sel_workflow or '(none — the AI builds a fresh workflow from the queued models)'}")
        # ACTIVE GENERATION SOURCE (fix 2026-08-27, seen live): the AI once
        # edited the WRONG workflow. Tell it explicitly which workflow is
        # driving generation so edit_workflow targets it.
        sel_recipe = ui_state.get("selected_recipe") or ""
        lines.append("    ACTIVE generation source: fresh workflow built from the queued models")
        # WORKFLOW↔MODEL-SET VISIBILITY (fix 2026-08-31, seen live 12:00 run):
        # the AI once selected a stored workflow whose graph referenced LoRAs it
        # never queued, and could not see the mismatch because the snapshot never
        # showed the workflow's required model files. When a stored workflow IS
        # selected (only via the user's Use button), enumerate the model files its
        # graph references so the AI can verify its queue matches BEFORE proposing.
        if sel_workflow:
            try:
                from backend.recipe_library import get_workflow_full
                from backend.main import _LOADER_FIELD_TYPE
                wf = get_workflow_full(sel_workflow)
                graph = (wf or {}).get("graph") or {}
                refs: list[str] = []
                for _node in graph.values():
                    if not isinstance(_node, dict):
                        continue
                    for _field, _mtype in _LOADER_FIELD_TYPE.items():
                        _val = (_node.get("inputs", {}) or {}).get(_field)
                        if isinstance(_val, str) and _val.strip():
                            _base = _val.replace("\\", "/").rsplit("/", 1)[-1].strip()
                            if _base.lower().endswith((".safetensors", ".ckpt", ".pt", ".pth", ".bin", ".sft", ".gguf")):
                                refs.append(f"{_base} ({_mtype})")
                if refs:
                    lines.append(f"    STORED WORKFLOW REQUIRES these model files (verify EVERY one is queued before generating — a mismatch is rejected): {', '.join(sorted(set(refs)))}")
            except Exception as exc:
                logger.warning("[Assistant] Could not enumerate the selected workflow's model refs: %s", exc)
        # PROMPT-BOX RELABEL (user mandate 2026-09-24): the box holds the
        # PREVIOUS image's design. Shown truncated as context only — the AI
        # must design fresh via DIVERGE-THEN-SEASON, never copy it.
        _pb = (ui_state.get('prompt') or '').strip()
        if _pb:
            lines.append(f"    Prompt box (PREVIOUS design — context only, NEVER copy or reuse; design fresh via DIVERGE-THEN-SEASON): {_pb[:200]}{'…' if len(_pb) > 200 else ''}")
        else:
            lines.append("    Prompt box: (empty)")
        lines.append(f"    Negative prompt box: {ui_state.get('negative_prompt') or '(empty)'}")
        lines.append(f"    Seed: {ui_state.get('seed')} | Steps: {ui_state.get('steps')} | CFG: {ui_state.get('cfg')} | LoRA trigger: {ui_state.get('lora_trigger') or '(none)'}")
    # GENERATION QUEUE IN THE SNAPSHOT (user mandate 2026-09-24, Mods_to_make.md
    # "Now" line 3): the AI could not see what was already enqueued, so it could
    # not reason about images that were waiting or already done. The queue's
    # jobs are now listed here: one line per job with status, source, prompt
    # excerpt, and model count. Model FILENAMES stay hidden (same
    # independent-design blinding as the queued files above — each new image's
    # model set is still designed from the BUILDING BLOCKS section alone).
    try:
        from backend.generation_queue import generation_queue
        _jobs = generation_queue.list_jobs()
        _waiting = [j for j in _jobs if j.get("status") in ("pending", "preparing", "generating")]
        lines.append(
            f"- GENERATION QUEUE: {len(_jobs)} job(s) total, {len(_waiting)} waiting/running. "
            "This is what is already enqueued — read it before planning so you know which designs exist; "
            "every NEW image still gets its OWN fresh prompt and model selection (NO DUPLICATE WORK rule)."
        )
        for _j in _jobs[-8:]:
            _jp = str((_j.get("params") or {}).get("prompt") or "").strip().replace("\n", " ")
            lines.append(
                f"    job {_j.get('job_id')} [{_j.get('status')}] source={_j.get('source')} "
                f"models={len(_j.get('models') or [])} prompt={_jp[:120]}{'…' if len(_jp) > 120 else ''}"
            )
    except Exception as _gq_exc:
        logger.info("[Assistant] Generation-queue snapshot line skipped (%s).", _gq_exc)
    # ACTIVE CHARACTER / BODY TYPE (2026-09-27, Mods_to_make.md line 11): the
    # Characters view can mark one character or body type as ACTIVE; the AI
    # applies it by default. Informational — the AI still confirms.
    _ac = str(ui_state.get("active_character") or "").strip()
    _ab = str(ui_state.get("active_body_type") or "").strip()
    if _ac or _ab:
        lines.append(
            f"- ACTIVE character/body type: character={_ac or '(none)'}, body_type={_ab or '(none)'} "
            "(the user selected this in the Characters view — apply it by default; fetch character_get / "
            "body_type_get for its definition)"
        )
    # VISUAL TASTE PROFILE REMOVED FROM THE SNAPSHOT (context-fetch redesign,
    # user decision 9, 2026-09-25): the distilled profile now lives ONLY in
    # visual_taste.json and is fetched on demand via the `taste_profile`
    # fetcher (backend/context_fetchers.py). The bulky calibration log stays
    # behind the consent-gated request_visual_log action. render_profile_for_
    # snapshot() is KEPT (the fetcher calls it) — it is simply no longer
    # injected into every request.
    lines.append(f"- HuggingFace token configured: {'yes' if snap['hf_token_configured'] else 'no'}")
    lines.append(f"- Civitai token configured: {'yes' if snap['civitai_token_configured'] else 'no'}")
    lines.append("- (API keys themselves are never shared with the assistant)")

    snapshot = "\n".join(lines)
    logger.info("[Assistant] State snapshot built (%d lines, %d log lines included).", len(lines), len(recent))
    return snapshot


# FENCED-BLOCK EXTRACTION (rewritten 2026-09-25, user-approved plan): the old
# greedy regexes (`\{.*\}[^}]*$`) matched from the opening fence to the END of
# the reply, which (a) silently DELETED any prose the AI wrote after the block
# (the user's "trailing text is truncated and never displayed" report) and
# (b) made an app-plan block WIN over an app-actions block in the same reply,
# dropping the guideline-edit approval cards entirely (seen live 2026-09-24
# 18:38: the AI emitted both; the plan ran; the edits never reached the user).
# The new extractor is BRACE-BALANCED and STRING-AWARE: it finds the true end
# of each JSON object, strips ONLY the block, and preserves text before AND
# after it. Multiple blocks of both kinds are all extracted and merged.
_ACTIONS_FENCE = "```app-actions"
_ACTIONS_FENCE_RE = re.compile(r"```app-actions\s*(\{.*)", re.DOTALL)
_PLAN_FENCE = "```app-plan"
# GENERIC app-plan fence (2026-09-22, seen live 15:16): kept for the
# markdown/YAML fallback flag in _extract_actions.
_PLAN_FENCE_RE = re.compile(r"```app-plan\s*(.*?)```", re.DOTALL)


def _scan_json_object(text: str, start: int) -> tuple[str, int] | None:
    """Walk brace-balanced and string-aware from the '{' at `start` to its
    matching closing '}'. Returns (json_text, end_index_one_past_close) or
    None when the object never closes (the model left it unterminated).

    String literals are respected so braces/quotes INSIDE prompt values never
    end the scan early; escaped quotes (\\\") are skipped correctly too.
    """
    # Stack-aware (2026-12-15, seen live 12:32): a stray '}' typed where a ']'
    # belonged used to count as a normal closer and ended the scan early,
    # losing steps 3-6 of a plan. A closer that does not match the opener on
    # top of the stack is SKIPPED (with a warning) instead of popping.
    stack: list[str] = []
    in_string = False
    escape = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch in "{[":
            stack.append(ch)
        elif ch in "}]":
            if not stack:
                continue
            top = stack[-1]
            if (top == "{") == (ch == "}"):
                stack.pop()
                if not stack:
                    return text[start:i + 1], i + 1
            else:
                logger.warning(
                    "[Assistant] JSON scan: skipped a stray '%s' at char %d (expected a closer for '%s', i.e. '%s') - the model typed an extra closing mark; keeping the rest of the block.",
                    ch, i, top, "}" if top == "{" else "]",
                )
    return None


def _find_fenced_blocks(reply: str, fence: str) -> list[tuple[str, int, int]]:
    """Find every ```<fence> block in the reply and extract its JSON object.

    Returns a list of (json_text, span_start, span_end): the span covers the
    fence marker through the JSON object's closing brace (plus an immediately
    following closing fence ``` when present) — exactly the span the caller
    strips from the reply, so prose BEFORE and AFTER each block survives.
    Fences whose content does not start with a JSON object are skipped here
    (the markdown/YAML fallback in _extract_actions flags those honestly).
    """
    blocks: list[tuple[str, int, int]] = []
    idx = 0
    while True:
        f = reply.find(fence, idx)
        if f < 0:
            break
        j = f + len(fence)
        while j < len(reply) and reply[j] in " \t\r\n":
            j += 1
        if j < len(reply) and reply[j] == "{":
            scanned = _scan_json_object(reply, j)
            if scanned:
                json_text, end = scanned
                # Swallow an immediately-following closing fence (and the
                # whitespace between) so no stray ``` lingers in the cleaned
                # reply. Prose after the block is NEVER consumed.
                k = end
                m = k
                while m < len(reply) and reply[m] in " \t\r\n":
                    m += 1
                if reply.startswith("```", m):
                    k = m + 3
                blocks.append((json_text, f, k))
                idx = k
                continue
        idx = f + len(fence)
    return blocks
# GENERIC app-plan fence (2026-09-22, seen live 15:16): the model sometimes
# fills the fence with MARKDOWN/YAML ("# ===== App Plan =====", "## Step 1:",
# "- action: launch_pod") instead of ONE JSON object. _PLAN_RE requires the
# content to start with '{', so such a block was INVISIBLE to the parser — the
# reply was treated as prose and the retry message LIED ("contained NO
# app-plan block"), which the model's own thinking quoted in confusion. This
# matcher catches ANY app-plan fence so the block is honestly flagged.
_PLAN_FENCE_RE = re.compile(r"```app-plan\s*(.*?)```", re.DOTALL)
# GUARDS REMOVED (user mandate 2026-09-24): the plan-or-actions guard and the
# prose-without-plan guard (and their _looks_like_generation_request trigger)
# were DELETED at the user's explicit request. They kept misfiring on
# feedback episodes, brainstorms, and questions — seen live 2026-09-23 19:47:
# the guard swallowed 6 edit_guidelines approval cards and converted the turn
# into a generation plan, so the user could never approve the guideline edits.
# The AI's own system-prompt plan-format rules are the only enforcement now;
# a botched reply is shown to the user exactly as the AI wrote it.
# Read-only web-tool block (2026-08-27): {"search": "..."} or {"fetch": "..."}.
# The model emits this to do a READ-ONLY lookup; the app executes it with NO
# approval (read-only) and feeds the result back to the model. State-changing
# actions still go through app-actions and require approval.
_WEBTOOL_RE = re.compile(r"```web-tool\s*(\{.*?\})\s*```", re.DOTALL)


def _escape_unescaped_quotes(s: str) -> str:
    """Escape double quotes that appear INSIDE a JSON string value.

    The model writes prompt text containing literal double quotes (e.g.
    `huge firm "breasts"` or `she said "hello"`), which terminate the JSON
    string early and produce the live failure shape we saw in logs:
        Expecting property name enclosed in double quotes: line 3 column 3

    Discriminator for a `"` INSIDE a string value:
      - if the next non-whitespace char is `}` / `]` or end of input → the
        string's real closing quote (keep it, exit the string);
      - if the next non-whitespace char is `:` → a real structural close;
      - if the next non-whitespace char is `,` → AMBIGUOUS: it is the real
        closing quote ONLY IF the token after the comma starts another JSON
        value/object (`"` for the next key, or `[`/`{`). If free text follows
        (the model quoted a word mid-prompt, e.g. `"breasts", upright`), the
        comma is INSIDE the value and this is a closing embedded quote — escape
        it.
      - otherwise (a letter/digit etc. follows) → an embedded quote — escape it.

    Already-escaped sequences are left intact. Best-effort: if the model wrote
    an unbalanced or unusual pattern, the parse still fails and the caller's
    "never drop silently" layer surfaces a visible error card.
    """
    out: list[str] = []
    i, n = 0, len(s)
    in_string = False
    while i < n:
        ch = s[i]
        if in_string:
            if ch == "\\" and i + 1 < n:
                # Preserve existing escape sequences (\" \\ \n etc.).
                out.append(ch)
                out.append(s[i + 1])
                i += 2
                continue
            if ch == '"':
                j = i + 1
                while j < n and s[j] in " \t\r\n":
                    j += 1
                if j >= n or s[j] in "}]":
                    # Real closing quote of the string value.
                    out.append(ch)
                    in_string = False
                    i += 1
                    continue
                if s[j] == ":":
                    # Structural close inside an object/array.
                    out.append(ch)
                    in_string = False
                    i += 1
                    continue
                if s[j] == ",":
                    # Ambiguous: real close ONLY if the next token is another
                    # JSON key's opening quote or a structural open.
                    k = j + 1
                    while k < n and s[k] in " \t\r\n":
                        k += 1
                    if k < n and s[k] == '"':
                        out.append(ch)
                        in_string = False
                    else:
                        # Free text follows the comma → the comma is INSIDE the
                        # value → this quote closes an embedded quoted word.
                        out.append("\\\"")
                    i += 1
                    continue
                # A letter/digit or other non-delimiter follows → embedded quote.
                out.append("\\\"")
                i += 1
                continue
            out.append(ch)
            i += 1
            continue
        # Not inside a string.
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _plan_step_list(obj: Any) -> list[Any] | None:
    """Return the step list of a parsed plan/actions container, or None."""
    if isinstance(obj, dict):
        for key in ("plan", "steps", "actions"):
            value = obj.get(key)
            if isinstance(value, list):
                return value
    elif isinstance(obj, list):
        return obj
    return None


def _salvage_step_objects(raw: str) -> list[dict[str, Any]]:
    """Recover standalone step objects from a broken plan payload.

    Seen live 2026-11-22 19:29:15: the plan JSON broke at an early delimiter
    ("Expecting ',' delimiter" at char 1273) while the remaining step objects
    were individually well-formed. raw_decode/json_repair return only the
    leading fragment (2 of 16 steps), so the model downloads, the workflow
    build and the generation itself were silently dropped. Scan for every
    '{"step"' / '{"action"' opening, brace-match to its close, and repair each
    object on its own so the merge can put the missing steps back.
    """
    out: list[dict[str, Any]] = []
    for match in re.finditer(r'\{\s*"(?:step|action)"\s*:', raw):
        start = match.start()
        depth = 0
        in_str = False
        esc = False
        end = -1
        for i in range(start, len(raw)):
            ch = raw[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    end = i + 1
                    break
        if end == -1:
            continue
        chunk = raw[start:end]
        obj: Any = None
        try:
            obj, _ = json.JSONDecoder().raw_decode(chunk)
        except (json.JSONDecodeError, ValueError):
            if _repair_json is not None:
                try:
                    obj = _repair_json(chunk, return_objects=True)
                except Exception:  # pragma: no cover - repair_json is defensive
                    obj = None
        if isinstance(obj, dict) and ("step" in obj or "action" in obj):
            out.append(obj)
    return out


def _merge_salvaged_steps(obj: Any, salvaged: list[dict[str, Any]]) -> Any:
    """Append salvaged step objects the parser dropped, keyed by step number.

    Steps WITHOUT a number are matched by position: the parser keeps the leading
    steps in order, so only the salvaged ones beyond that count were lost.
    Without this every unnumbered step was added a second time (2026-12-30),
    which would have generated everything twice.
    """
    steps = _plan_step_list(obj)
    if steps is None:
        return obj
    seen: set[int] = set()
    unnumbered_kept = 0
    for step in steps:
        if isinstance(step, dict):
            try:
                seen.add(int(step.get("step")))
            except (TypeError, ValueError):
                unnumbered_kept += 1
    added = 0
    for step in salvaged:
        try:
            num = int(step.get("step"))
        except (TypeError, ValueError):
            num = None
        if num is not None and num in seen:
            continue
        if num is None and unnumbered_kept > 0:
            unnumbered_kept -= 1
            continue
        steps.append(step)
        if num is not None:
            seen.add(num)
        added += 1
    if added:
        logger.info(
            "[Assistant] Plan JSON SPLIT-PLAN MERGE: recovered %d dangling step(s) the parser dropped (plan now %d step(s)).",
            added, len(steps),
        )
    return obj


def _repair_actions_json(raw: str):
    """Best-effort repair of a malformed ```app-actions / ```app-plan payload.

    Handles the failure shapes actually seen in logs (2026-08 + 2026-09-08):
      - markdown fences around/inside the JSON,
      - trailing junk / an extra closing brace after the JSON ("Extra data"
        errors — the exact message from the broken dashboard chat),
      - literal double quotes INSIDE prompt/string values (live failure shape
        2026-09-08: "Expecting property name enclosed in double quotes:
        line 3 column 3" — the model writes `"huge firm breasts"` in the
        prompt, terminating the JSON string early),
      - trailing commas before `}` / `]` (JSON rejects them),
      - a SPLIT PLAN: the leading JSON breaks at an early delimiter while the
        trailing step objects are individually valid (live 2026-11-22 19:29:15:
        "Expecting ',' delimiter" at char 1273, 2 of 16 steps recovered).

    Returns the parsed Python object, or None when nothing parseable remains.
    """
    s = raw.strip()
    s = re.sub(r"^`{3,}(?:json|app-actions)?\s*", "", s)
    s = re.sub(r"`{3,}\s*$", "", s)
    candidate: Any = None
    # raw_decode parses the FIRST complete JSON value and ignores whatever
    # comes after it — precisely the "Extra data" failure mode.
    try:
        candidate, _ = json.JSONDecoder().raw_decode(s)
    except (json.JSONDecodeError, ValueError):
        candidate = None
    if candidate is None:
        # Fallback: truncate to the last closing brace/bracket and retry.
        cut = max(s.rfind("}"), s.rfind("]"))
        if cut != -1:
            try:
                candidate, _ = json.JSONDecoder().raw_decode(s[:cut + 1])
            except (json.JSONDecodeError, ValueError):
                candidate = None
    if candidate is None:
        # Live failure shape (2026-09-08): unescaped double quotes inside string
        # values. Escape embedded quotes, then drop trailing commas, then retry.
        # Best-effort on already-broken JSON — if this corrupts anything the parse
        # still fails and the caller's "never drop silently" layer catches it.
        repaired_s = _escape_unescaped_quotes(s)
        repaired_s = re.sub(r",\s*([}\]])", r"\1", repaired_s)
        try:
            candidate, _ = json.JSONDecoder().raw_decode(repaired_s)
        except (json.JSONDecodeError, ValueError):
            candidate = None
    if candidate is None:
        # FINAL FALLBACK (2026-09-21, generation-queue multi-image plans): the model
        # writes prompt text containing literal double quotes (e.g. `"oiled"` /
        # `"perfect"`), and the hand-rolled repair above fails when a prompt ENDS
        # with a quoted word (the embedded closing quote is indistinguishable from
        # the real one — seen live 11:21 + 11:23, the 3-image queue plan). Use the
        # battle-tested json_repair library as the LAST resort so a valid plan is
        # NEVER silently dropped.
        if _repair_json is not None:
            try:
                repaired = _repair_json(s, return_objects=True)
                if isinstance(repaired, (dict, list)):
                    candidate = repaired
            except Exception:  # pragma: no cover - repair_json is defensive
                pass
    # SPLIT-PLAN MERGE (2026-11-23, seen live): a partially parseable plan is NOT
    # good enough — the dropped trailing steps are the model downloads, the
    # workflow build and the generation itself. Salvage every standalone step
    # object and merge the ones the parser lost.
    salvaged = _salvage_step_objects(raw)
    if salvaged:
        if candidate is None or _plan_step_list(candidate) is None:
            logger.info(
                "[Assistant] Plan JSON SPLIT-PLAN MERGE: no usable plan container survived — rebuilt one from %d salvaged step(s).",
                len(salvaged),
            )
            candidate = {"plan": salvaged}
        else:
            candidate = _merge_salvaged_steps(candidate, salvaged)
    return candidate


def _resolve_models_from_urls(urls: list[str]) -> list[dict[str, Any]]:
    """Resolve download URLs to add_model actions for the plan converter.

    The recipe library is the authoritative source (the AI picked these URLs
    from the snapshot's BUILDING BLOCKS, which come from the library). Falls
    back to a path-based guess and logs a loud warning when the library has no
    entry for a URL — a guessed type downloads to the wrong folder, so the
    add_model executor's own validation is the final guard.
    """
    try:
        from backend.recipe_library import load_library
        models = (load_library() or {}).get("models") or {}
    except Exception as exc:  # noqa: BLE001
        logger.warning("[Assistant] Plan converter could not read the recipe library (%s) — falling back to filename guesses.", exc)
        models = {}
    by_exact: dict[str, tuple[str, str]] = {}
    by_bare: dict[str, tuple[str, str]] = {}
    for filename, entry in models.items():
        if not isinstance(entry, dict):
            continue
        url = str(entry.get("url") or "").strip()
        if not url:
            continue
        mtype = str(entry.get("type") or "").strip() or "checkpoints"
        if mtype == "models":
            mtype = "checkpoints"
        by_exact[url] = (str(filename), mtype)
        bare = url.split("?", 1)[0].split("#", 1)[0]
        by_bare.setdefault(bare, (str(filename), mtype))
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for url in urls:
        bare = url.split("?", 1)[0].split("#", 1)[0]
        hit = by_exact.get(url) or by_bare.get(bare)
        if hit:
            filename, mtype = hit
        else:
            filename = bare.rstrip("/").rsplit("/", 1)[-1] or "model.safetensors"
            low = bare.lower()
            if "text_encoder" in low or "/clip/" in low:
                mtype = "text_encoders"
            elif "/vae/" in low or "vae" in filename.lower():
                mtype = "vae"
            elif "lora" in low:
                mtype = "loras"
            else:
                mtype = "diffusion_models"
            logger.warning(
                "[Assistant] Plan converter: URL %s is NOT in the recipe library — GUESSING filename '%s' type '%s' (the add_model executor validates it).",
                url, filename, mtype,
            )
        if filename in seen:
            continue
        seen.add(filename)
        out.append({"type": "add_model", "model_type": mtype, "url": url, "filename": filename})
    return out


def _convert_invented_plan_dict(obj: Any) -> list[dict[str, Any]]:
    """Convert an INVENTED dict-shaped app-plan into proper steps (2026-09-22).

    Seen live (harness run, prompt 'Create image'): the model wrapped a GOOD
    generation plan in an ```app-plan block with INVENTED top-level keys
    ("app_plan", "launch_pod", "model_queue_downloads", "comfyui_workflow_build",
    "generate", "save_locally", "job_instructions_for_ui") instead of the
    required {"plan": [ ... ]} steps array. The old parser silently read that as
    a 0-step plan (the get("plan", []) default) and the retry message lied
    ("prose with NO plan block"), so the model re-emitted the same wrong shape
    and NOTHING ever ran. This converter maps the known invented keys onto real
    action steps in the canonical order (prompt -> negative -> models ->
    build_workflow -> launch_pod -> generate) so the plan actually runs.
    Returns [] when nothing recognizable is found (the caller then flags the
    plan for an honest retry).
    """
    if not isinstance(obj, dict):
        return []
    steps: list[dict[str, Any]] = []

    def _add(action: dict[str, Any], note: str = "") -> None:
        steps.append({"step": len(steps) + 1, "action": action, "note": note})

    # --- 1) Prompt + negative prompt -------------------------------------
    prompt_text = ""
    sp = obj.get("set_prompt")
    if isinstance(sp, dict) and (sp.get("value") or sp.get("prompt")):
        prompt_text = str(sp.get("value") or sp.get("prompt"))
    elif isinstance(obj.get("prompt"), str) and obj.get("prompt").strip():
        prompt_text = str(obj.get("prompt"))
    wf: Any = None
    wants_build = False
    for key in ("comfyui_workflow_build", "workflow_build", "comfyui_workflow", "build_workflow", "workflow"):
        if key in obj:
            wants_build = True
        val = obj.get(key)
        if isinstance(val, dict) and wf is None:
            wf = val
    if prompt_text == "" and isinstance(wf, dict):
        for inp in wf.get("inputs") or []:
            if isinstance(inp, dict) and inp.get("node_class") == "CLIPTextEncode" and str(inp.get("input") or "") == "text":
                prompt_text = str(inp.get("value") or "")
                break
    neg = obj.get("negative_prompt")
    if isinstance(neg, dict):
        neg = neg.get("value") or neg.get("prompt") or neg.get("negative_prompt")
    if prompt_text:
        _add({"type": "set_prompt", "value": prompt_text}, "designed prompt")
    if isinstance(neg, str) and neg.strip():
        _add({"type": "set_negative_prompt", "value": neg}, "negative prompt")

    # --- 2) Models --------------------------------------------------------
    am = obj.get("add_model") or obj.get("add_models") or obj.get("models")
    model_actions: list[dict[str, Any]] = []
    raw_model_items: list[Any] = []
    if isinstance(am, list):
        raw_model_items = am
    elif isinstance(am, dict):
        raw_model_items = list(am.values())
    for item in raw_model_items:
        if isinstance(item, dict) and str(item.get("url") or "").startswith("http"):
            mtype = str(item.get("model_type") or item.get("type") or "").strip() or "checkpoints"
            model_actions.append({"type": "add_model", "model_type": mtype, "url": str(item["url"]), "filename": str(item.get("filename") or "")})
    urls: list[str] = []
    for key in ("model_queue_downloads", "models_to_download", "model_downloads", "download_urls"):
        val = obj.get(key)
        if isinstance(val, list):
            urls.extend([u for u in val if isinstance(u, str) and u.startswith("http")])
    if urls:
        model_actions.extend(_resolve_models_from_urls(urls))
    for a in model_actions:
        _add(a, "queue model")

    # --- 3) Workflow build ------------------------------------------------
    if wants_build:
        params: dict[str, Any] = {}
        if isinstance(wf, dict):
            for inp in wf.get("inputs") or []:
                if not isinstance(inp, dict):
                    continue
                nc = inp.get("node_class")
                name = inp.get("input")
                val = inp.get("value")
                if nc == "KSampler":
                    if name == "steps":
                        params["steps"] = val
                    elif name == "cfg":
                        params["cfg"] = val
                    elif name == "sampler_name":
                        params["sampler"] = val
                    elif name == "scheduler":
                        params["scheduler"] = val
                    elif name == "seed" and isinstance(val, (int, float)):
                        params["seed"] = int(val)
                    elif name == "denoise":
                        params["denoise"] = val
                elif nc == "EmptyLatentImage":
                    if name == "width":
                        params["width"] = val
                    elif name == "height":
                        params["height"] = val
            if not params and isinstance(wf.get("params"), dict):
                params = dict(wf.get("params"))
        build_action: dict[str, Any] = {"type": "build_workflow", "name": "fresh-from-queued"}
        if params:
            build_action["params"] = params
        _add(build_action, "build a fresh workflow from the queued models")

    # --- 4) Pod launch ----------------------------------------------------
    if any(k in obj for k in ("launch_pod", "pod_launch", "start_pod", "create_pod")):
        _add({"type": "launch_pod"}, "launch the pod (the app picks the GPU)")

    # --- 5) Generation ----------------------------------------------------
    jobs = obj.get("enqueue_generation") or obj.get("jobs") or obj.get("images")
    if isinstance(jobs, list) and jobs and all(isinstance(j, dict) for j in jobs):
        for job in jobs:
            gen_action: dict[str, Any] = {"type": "enqueue_generation"}
            job_models = job.get("models")
            if isinstance(job_models, list) and job_models:
                gen_action["models"] = [m for m in job_models if isinstance(m, dict)]
            if isinstance(job.get("params"), dict):
                gen_action["params"] = dict(job["params"])
            if job.get("intent"):
                gen_action["intent"] = str(job["intent"])
            steps.append({"step": len(steps) + 1, "action": gen_action, "note": "queue the image generation"})
    elif "generate" in obj or "generate_images" in obj or "enqueue_generation" in obj:
        _add({"type": "generate"}, "generate the image")

    return steps


PLAN_JOB_CHECK_MARKER = "PLAN JOB CHECK"


def _job_check_retry_text(job_problem: str) -> str:
    """The retry message for a plan that parsed fine but has a wrong job (see _plan_job_check)."""
    return (
        "Your previous app-plan was valid JSON, but the app checked every job in it and rejected it. "
        + str(job_problem)
        + " Do not change anything else: keep the same explanation, the same steps and the same prompts. "
        "Send the ```app-plan block again as ONE complete JSON object with every step from the first to the last."
    )


def _plan_job_check(plan: list[Any]) -> str:
    """Per-job sanity check of a parsed plan (run 11, 2026-12-23).

    A generation job that targets a VIDEO model but carries no length (no frames, no seconds, no
    seconds x fps) was built by the app as a still graph and ComfyUI failed with "clip input is
    invalid: None". Also catches AI reasoning text that leaked into a job as a field name (for
    example a key that is a capitalised word with a long sentence as its value). Returns '' when
    the plan is fine, otherwise a plain-English message (starting with PLAN JOB CHECK) telling the
    AI which job is wrong and what to add or remove. Deliberately conservative: lower-case
    snake_case keys are never flagged, and only jobs that clearly target a video model are checked
    for a length."""
    problems: list[str] = []
    try:
        from backend.agent_loop import _plan_job_video_fields
        from backend.video_default_models import normalise_choice, VIDEO_CHOICES, DEFAULT_VIDEO_CHOICE
        from backend.recipe_library import _detect_video_family
    except Exception as exc:
        logger.warning("[Assistant] Plan job check skipped (%s) - proceeding.", exc)
        return ""
    plan_actions = [((s or {}).get("action") or {}) for s in plan if isinstance(s, dict)]
    for idx, step in enumerate(plan):
        if not isinstance(step, dict):
            continue
        action = step.get("action") if isinstance(step.get("action"), dict) else {}
        if str(action.get("type") or "") not in ("enqueue_generation", "generate"):
            continue
        params = action.get("params") if isinstance(action.get("params"), dict) else {}
        label = f"step {step.get('step', idx + 1)}"
        _jn = str(action.get("job_name") or action.get("name") or params.get("job_name") or "").strip()
        if _jn:
            label += f" (job '{_jn[:60]}')"
        # --- leaked prose: a field NAME that is not snake_case, with a long sentence as its value ---
        leaked: list[str] = []
        for src in (params, action):
            for k, v in src.items():
                ks = str(k)
                if re.fullmatch(r"[a-z0-9_]+", ks):
                    continue
                if isinstance(v, str) and len(v) > 40 and " " in v.strip():
                    leaked.append(ks)
        # --- video job without a length ---
        choice_raw = str(action.get("model_choice") or params.get("model_choice") or "")
        choice = normalise_choice(choice_raw)
        uses_vd = bool(action.get("use_video_default_models")) or bool(params.get("use_video_default_models"))
        raw_models = action.get("models") if isinstance(action.get("models"), list) else []
        names = [str(m.get("filename") or "") for m in raw_models if isinstance(m, dict)
                 and str(m.get("type") or "").lower() in ("checkpoints", "diffusion_models", "unet")]
        fam = _detect_video_family(names) if names else ""
        is_video = bool(uses_vd or choice in VIDEO_CHOICES or fam)
        missing_len = False
        if is_video:
            try:
                _w, _h, fr, how = _plan_job_video_fields(action, plan_actions, [m for m in raw_models if isinstance(m, dict)])
            except Exception as exc:
                logger.warning("[Assistant] Plan job check could not read the length of %s (%s) - not flagging it.", label, exc)
                fr = 1
            if int(fr or 0) <= 0:
                missing_len = True
                logger.warning("[Assistant] Plan job check: %s targets a video model (%s) - expected frames > 0 or seconds, found none.",
                               label, choice or DEFAULT_VIDEO_CHOICE if uses_vd else (fam or choice_raw))
        if missing_len or leaked:
            msg = f"{label} is wrong"
            if missing_len:
                msg += (f": it is a VIDEO job (model: {choice or (DEFAULT_VIDEO_CHOICE if uses_vd else (fam or choice_raw))}) "
                        "but it has no length - ADD \"frames\" (a whole number of frames) or \"seconds\" inside its params")
            if leaked:
                msg += ("; " if missing_len else ": ") + "REMOVE these unknown fields (they look like reasoning text, not settings): " + ", ".join(f"'{k[:40]}'" for k in leaked)
            problems.append(msg)
            if leaked:
                logger.warning("[Assistant] Plan job check: %s has unknown field(s) holding prose: %s.", label, ", ".join(leaked))
    if not problems:
        return ""
    return (PLAN_JOB_CHECK_MARKER + ": the plan was NOT accepted because "
            + " | ".join(problems)
            + ". Resend the COMPLETE corrected plan (every step), changing only what is named here.")


def _normalize_plan_steps(plan: list[Any]) -> tuple[bool, str]:
    """Validate/normalize agent-plan steps in place; return (ok, problem).

    Seen live 2026-09-22 14:58 (prompt 'Create image'): the model emitted a
    {"plan": [ ... ]} whose steps were NAME-ONLY objects —
    {"step": "launch_gpu", "notes": "...", "inputs_config": null} — with NO
    "action" object. The plan passed extraction as 'valid', the AgentLoop then
    failed step 1 with 'Plan step has no action type', and the self-correct
    loop burned another 1-3 minute model round-trip to recover. Catch that
    HERE: salvage steps that carry their action fields at the TOP level
    ({"step": 1, "type": "set_prompt", "value": ...} — the AgentLoop already
    tolerates that shape, so wrapping it is safe), and honestly flag the plan
    for a retry when a step has NO runnable action at all (never silently
    drop a step — a dropped launch_pod or add_model silently changes what
    runs).
    """
    for idx, step in enumerate(plan):
        if not isinstance(step, dict):
            return False, f"plan step {idx + 1} is not an object (got {type(step).__name__})"
        action = step.get("action")
        if action is None:
            # NESTED-ACTION SALVAGE (2026-11-23, seen live): the model emitted
            # {"step": {"type": "set_prompt", ...}} — the action object sits under
            # the "step" key. The old code rejected the WHOLE plan, the retry
            # returned a 2-step fragment (set_prompt + set_negative_prompt), and
            # NO image was ever generated. Promote the nested object to "action".
            _nested = step.get("step")
            if isinstance(_nested, dict) and str(_nested.get("type") or "").strip():
                step["action"] = _nested
                action = _nested
                logger.info(
                    "[Assistant] Plan step %d carried its action object under the 'step' key (type=%s) — promoted it to the action.",
                    idx + 1, _nested.get("type"),
                )
            elif isinstance(_nested, str) and _nested.strip():
                # NAME-ONLY SALVAGE: {"step": "launch_pod", ...} — the action name
                # sits under "step" with no action object. Wrap it so the step runs.
                _extra = {k: v for k, v in step.items() if k not in ("step", "note", "notes", "action")}
                _extra["type"] = _nested.strip()
                step["action"] = _extra
                action = _extra
                logger.info(
                    "[Assistant] Plan step %d carried its action name under the 'step' key (type=%s) — wrapped it into an action object.",
                    idx + 1, _nested.strip(),
                )
            elif step.get("type"):
                # SALVAGE: action fields at the top level of the step — wrap
                # everything except the step/note bookkeeping keys.
                wrapped = {k: v for k, v in step.items() if k not in ("step", "note", "notes")}
                step["action"] = wrapped
                action = wrapped
                logger.info(
                    "[Assistant] Plan step %d carried its action fields at the top level (type=%s) — wrapped them into an action object.",
                    idx + 1, step.get("type"),
                )
            else:
                return False, (
                    f"plan step {idx + 1} has NO action object with a type "
                    f"(raw step: {json.dumps(step, ensure_ascii=False)[:200]})"
                )
        if not isinstance(action, dict) or not str(action.get("type") or "").strip():
            return False, (
                f"plan step {idx + 1} has an action without a type "
                f"(raw action: {json.dumps(action, ensure_ascii=False)[:200]})"
            )
        # FIELD-NAME TOLERANCE (2026-09-25, seen live run ag_4eb6d9b4f8b1): the
        # model sometimes emits set_prompt / set_negative_prompt with the text
        # under "prompt" instead of the canonical "value" — the frontend then
        # CLEARED the prompt box ("the step carried NO text"). Normalize the
        # alias to "value" so the prompt is actually set.
        _atype = str(action.get("type") or "").strip()
        if _atype in ("set_prompt", "set_negative_prompt") and not action.get("value"):
            _aliases = ["prompt", "text", "content"]
            if _atype == "set_negative_prompt":
                # FIELD-NAME TOLERANCE (2026-11-24, seen live 2026-10-02): the model
                # wrote the negative prompt under "negative_prompt" (the same name
                # the enqueue params use), which was NOT in the alias list, so the
                # step looked empty and the WHOLE plan was rejected and resent.
                _aliases += ["negative_prompt", "negative"]
            else:
                _aliases += ["positive_prompt", "positive"]
            for _alias in _aliases:
                if action.get(_alias):
                    action["value"] = action[_alias]
                    logger.info(
                        "[Assistant] Plan step %d %s used '%s' instead of 'value' — normalized it.",
                        idx + 1, _atype, _alias,
                    )
                    break
            if not action.get("value"):
                # EMPTY-PROMPT GUARD (2026-11-02, seen live with Gemma 4): a
                # set_prompt / set_negative_prompt step with NO text (no "value"
                # and no alias) used to pass validation and RUN, which CLEARED
                # the prompt box instead of setting it. Refuse the plan so the
                # caller re-asks the model for a well-formed step.
                return False, (
                    f"plan step {idx + 1} action '{_atype}' carries NO text (no 'value' "
                    f"and no 'prompt'/'text'/'content' alias) — it would CLEAR the prompt "
                    f"box. Re-send the plan with the text in the action's \"value\" field."
                )
    return True, ""


def _diagnose_plan_block(raw: str) -> str:
    """Plain-English diagnosis of WHY an app-plan block could not be scanned.

    DIAGNOSTIC ONLY (2026-09-27, user request): the plan parser accepts a block
    only when a string-aware, brace-balanced JSON object can be scanned from its
    first '{'. When that scan fails the whole block is dropped and the user sees
    "the plan could not be decoded". This helper counts the structural
    characters so the exact break is obvious in the log:
      - an ODD number of double quotes means an unescaped quote inside a value
        (e.g. an inch-mark like 5'5") flipped the scanner's string state, so the
        closing brace was never seen;
      - balanced quotes but UNBALANCED braces/brackets means the block was cut
        off mid-object (truncated output).
    """
    quotes = raw.count('"')
    opens = raw.count("{") + raw.count("[")
    closes = raw.count("}") + raw.count("]")
    quote_note = (
        "ODD — an unescaped quote inside a value is the likely cause"
        if quotes % 2
        else "even"
    )
    brace_note = (
        "UNBALANCED — the block looks truncated mid-object"
        if opens != closes
        else "balanced"
    )
    return (
        f"length={len(raw)} chars, double-quotes={quotes} ({quote_note}), "
        f"open-braces/brackets={opens}, close-braces/brackets={closes} ({brace_note})"
    )


# Long-form 10: the newest plan's optional top-level "script" / "shot_list" (raw, unvalidated);
# agent_loop.start_agent_run reads it to build the approval card. Mutated in place only.


def _extract_actions(reply: str) -> tuple[str, list[dict[str, Any]], bool, str, list[dict[str, Any]], str]:
    """Split proposed ```app-actions and ```app-plan blocks out of the reply.

    REWRITTEN 2026-09-25 (user-approved plan): extracts ALL blocks of BOTH
    kinds independently, so ONE reply can carry guideline-edit app-actions AND
    an app-plan together (seen live 2026-09-24 18:38: the old parser gave the
    plan precedence and silently DROPPED the actions — the user never got the
    approval cards). The block scan is BRACE-BALANCED and stops at each JSON
    object's true closing brace, so prose BEFORE and AFTER every block is
    preserved in the cleaned reply (the old greedy regex deleted everything
    from the fence to the end of the reply — the user's "trailing text
    truncated" bug).

    Returns (cleaned_reply, actions, invalid_block, json_error, plan, raw_plan):
      - invalid_block is True only when a block WAS present but could not be
        parsed even after repair — the caller may retry the model once.
      - json_error is the parser's message ("" when everything parsed fine).
      - plan is the parsed agent-mode plan list ([] when none proposed).
      - raw_plan is the raw ```app-plan block text ("" when none present) so
        the caller can surface it as a visible error card instead of silently
        dropping the plan (2026-09-08 mandate: a dropped plan = no approval
        card = the user can't approve).
    """
    reply = _strip_refusal_code(reply)[0]
    plan_blocks = _find_fenced_blocks(reply, _PLAN_FENCE)
    action_blocks = _find_fenced_blocks(reply, _ACTIONS_FENCE)
    # TRUNCATED-ACTIONS RECOVERY (seen live 2026-11-27): a self-correct fix can
    # be cut off mid-JSON by the model's token budget. A brace-balanced scan
    # rejects the unfinished object, so the WHOLE fix was dropped and the loop
    # retried the same failed step until the run died. Repair the raw fence the
    # same way the plan path does and use the recovered actions.
    if not action_blocks:
        _actions_fence_match = _ACTIONS_FENCE_RE.search(reply)
        _raw_actions_fence = (_actions_fence_match.group(1).strip() if _actions_fence_match else "")
        if _raw_actions_fence:
            _recovered_actions = _repair_actions_json(_raw_actions_fence)
            _recovered_ok = (
                isinstance(_recovered_actions, dict)
                and isinstance(_recovered_actions.get("actions"), list)
            ) or (
                isinstance(_recovered_actions, list)
                and _recovered_actions
                and all(isinstance(_item, dict) for _item in _recovered_actions)
            )
            if _recovered_ok:
                logger.warning(
                    "[Assistant] app-actions block was UNBALANCED (cut off mid-JSON) — REPAIRED it instead of dropping the fix.",
                )
                action_blocks = [(_raw_actions_fence, 0, 0)]

    # GENERIC FENCE FALLBACK (2026-09-22, seen live 15:16): an app-plan fence
    # whose content is Markdown/YAML contains no JSON object, so
    # _find_fenced_blocks skipped it — flag it honestly instead of treating
    # the reply as prose (the retry message must never lie).
    if not plan_blocks:
        fence_match = _PLAN_FENCE_RE.search(reply)
        if fence_match and fence_match.group(1).strip():
            raw_fence = fence_match.group(1).strip()
            # UNBALANCED-BLOCK RECOVERY (2026-09-28, seen live): the model
            # sometimes emits a plan whose JSON is missing its FINAL closing
            # brace (the block is cut off mid-object — e.g. 38 open vs 37
            # close braces, quotes even). _find_fenced_blocks rejects an
            # unbalanced object, so the block never reached the repair path
            # below and the WHOLE plan was dropped ("could not be decoded").
            # Try the SAME best-effort repair here (json_repair closes the
            # missing brace); if it yields a usable plan, feed the raw text
            # into the normal plan loop (which repairs + normalizes it)
            # instead of dropping the plan.
            _recovered = _repair_actions_json(raw_fence)
            _recovered_ok = (
                (isinstance(_recovered, dict) and isinstance(_recovered.get("plan"), list))
                or (isinstance(_recovered, list) and _recovered
                    and all(isinstance(_it, dict) for _it in _recovered))
            )
            if _recovered_ok:
                logger.warning(
                    "[Assistant] Plan block was UNBALANCED (missing a closing brace) — REPAIRING it instead of dropping the plan. Diagnosis: %s",
                    _diagnose_plan_block(raw_fence),
                )
                plan_blocks = [(raw_fence, 0, 0)]
            else:
                logger.warning(
                    "[Assistant] An app-plan fence is present but its content is NOT JSON (starts with: %.120r) — flagging for an honest retry.",
                    raw_fence,
                )
                logger.warning(
                    "[Assistant] REJECTED PLAN BLOCK — diagnosis: %s. Full raw block follows so the exact break is visible:\n%s",
                    _diagnose_plan_block(raw_fence), raw_fence,
                )
                cleaned = _PLAN_FENCE_RE.sub("", reply).strip()
                return cleaned, [], True, (
                    "the app-plan block's JSON was INCOMPLETE — it was missing a closing brace or "
                    "bracket (the block was cut off before the object closed)"
                ), [], raw_fence

    # ---- PLAN BLOCKS (merge every app-plan block; the model should emit one) ----
    plan: list[dict[str, Any]] = []
    invalid_plan = False
    error_text = ""
    raw_plan = ""
    _plan_repaired = False
    if plan_blocks and session_ctx.current():
        A.last_plan_extras.clear()  # Long-form 10: script/shot_list belong to the newest plan only
    for json_text, _span_s, _span_e in plan_blocks:
        raw_plan = json_text
        parsed_plan: Any = None
        try:
            parsed_plan = json.loads(json_text)
        except (json.JSONDecodeError, ValueError) as exc:
            error_text = str(exc)
            # Best-effort repair (fix 2026-08-29, seen live): trailing content
            # after the closing brace, unescaped double quotes inside prompt
            # values, trailing commas — repair so the plan is NOT silently
            # dropped (a dropped plan = no approval card = the user can't
            # approve).
            repaired = _repair_actions_json(json_text)
            if isinstance(repaired, (dict, list)):
                parsed_plan = repaired
                _repaired_n = len(_plan_step_list(repaired) or []) if _plan_step_list(repaired) is not None else 0
                logger.info(
                    "[Assistant] Plan JSON REPAIRED (original parser error: %s) - %d step(s) recovered from this block.",
                    error_text, _repaired_n,
                )
                _plan_repaired = True
                error_text = ""
        if isinstance(parsed_plan, dict) and isinstance(parsed_plan.get("plan"), list):
            _steps = parsed_plan.get("plan") or []
            plan.extend(_steps)
            # Long-form 10: optional top-level "script" + "shot_list" ride along for the
            # approval card (agent_loop reads them via last_plan_extras(); never required).
            for _xk in ("script", "shot_list", "cast", "video_face_swap"):
                if _xk in parsed_plan and session_ctx.current():
                    A.last_plan_extras[_xk] = parsed_plan.get(_xk)
            logger.info("[Assistant] Reply proposes an agent PLAN with %d step(s).", len(_steps))
        elif isinstance(parsed_plan, list) and parsed_plan and all(isinstance(item, dict) for item in parsed_plan):
            # SHAPE-TOLERANT (2026-09-22): a bare JSON array of step objects
            # inside the app-plan block is accepted, same as the actions path.
            plan.extend(list(parsed_plan))
            logger.info("[Assistant] Accepted a bare JSON array inside the app-plan block as %d step(s).", len(parsed_plan))
        else:
            # NEW (2026-09-22, seen live with the prompt 'Create image'): the
            # model sometimes wraps a GOOD plan in an INVENTED dict schema
            # (top-level keys like app_plan / launch_pod / model_queue_downloads /
            # comfyui_workflow_build / generate / save_locally). The old code read
            # that as a silent 0-step plan (the get("plan", []) default) and the
            # retry message lied ('prose with NO plan block'), so nothing ever
            # ran. Try to CONVERT the invented shape into real steps first.
            converted = _convert_invented_plan_dict(parsed_plan) if isinstance(parsed_plan, dict) else []
            if converted:
                plan.extend(converted)
                logger.warning(
                    "[Assistant] Plan block used an INVENTED schema (top-level keys: %s) — converted it to %d proper step(s) so the plan runs.",
                    sorted(parsed_plan.keys()), len(converted),
                )
            else:
                # A plan block was present but unusable — flag it so the caller
                # can ask the model to resend (a silently-dropped plan means the
                # user never sees an approval card, seen live 2026-08-29).
                invalid_plan = True
                logger.warning(
                    "[Assistant] Plan block was invalid JSON (%s) — flagging for a retry. Raw: %.300s",
                    error_text or "not a JSON object with a plan list", json_text,
                )
                logger.warning(
                    "[Assistant] REJECTED PLAN BLOCK — diagnosis: %s. Full raw block follows so the exact break is visible:\n%s",
                    _diagnose_plan_block(json_text), json_text,
                )
    if len(plan_blocks) > 1:
        logger.info("[Assistant] The reply contained %d app-plan block(s) — merged into one %d-step plan.", len(plan_blocks), len(plan))

    # STEP-COUNT COMPLETENESS (2026-12-15, seen live 12:32): compare the step
    # numbers the AI WROTE with the ones that survived parsing/repair, and
    # recover steps left dangling right after a block that ended early.
    _tail_spans: list[tuple[int, int]] = []
    if plan_blocks:
        _written_steps: set[int] = set()
        for _jt, _bs, _be in plan_blocks:
            _written_steps.update(int(n) for n in re.findall(r'\{\s*"step"\s*:\s*(\d+)', _jt))
            if _be <= 0 or _be > len(reply):
                continue
            _ts = _be
            while _ts < len(reply) and reply[_ts] in " \t\r\n":
                _ts += 1
            if _ts >= len(reply) or reply[_ts] not in ",{":
                continue
            _te = reply.find("```", _ts)
            if _te < 0:
                _te = len(reply)
            _tail = reply[_ts:_te]
            _tail_spans.append((_be, _te))
            _tail_nums = [int(n) for n in re.findall(r'\{\s*"step"\s*:\s*(\d+)', _tail)]
            _written_steps.update(_tail_nums)
            _salv = _salvage_step_objects(_tail)
            _have: set[int] = set()
            for _st in plan:
                try:
                    _have.add(int((_st or {}).get("step")))
                except (TypeError, ValueError, AttributeError):
                    pass
            _added_nums: list[int] = []
            for _st in _salv:
                try:
                    _num = int(_st.get("step"))
                except (TypeError, ValueError):
                    _num = None
                if _num is not None and _num in _have:
                    continue
                plan.append(_st)
                if _num is not None:
                    _have.add(_num)
                    _added_nums.append(_num)
            logger.warning(
                "[Assistant] Plan text continued AFTER the plan block's end: recovered %d step(s) the AI wrote after it (numbers %s); the stray text was removed from the chat reply.",
                len(_added_nums), _added_nums,
            )
        if _written_steps and not invalid_plan:
            _present: set[int] = set()
            for _st in plan:
                try:
                    _present.add(int((_st or {}).get("step")))
                except (TypeError, ValueError, AttributeError):
                    pass
            _missing = sorted(_written_steps - _present)
            if _missing:
                logger.warning(
                    "[Assistant] PLAN STEPS DROPPED: the AI wrote %d step(s) (numbers %s) but only %d survived the repair (missing %s).",
                    len(_written_steps), sorted(_written_steps), len(_written_steps) - len(_missing), _missing,
                )
                invalid_plan = True
                error_text = (
                    "the app-plan JSON was malformed and step(s) "
                    + ", ".join(str(n) for n in _missing)
                    + " could not be recovered - resend the whole plan with valid JSON"
                )
                plan = []
            elif _plan_repaired:
                logger.info("[Assistant] Plan JSON repair kept all %d step(s).", len(_written_steps))

    if plan and not invalid_plan:
        # STEP-SHAPE VALIDATION (2026-09-22, seen live 14:58): name-only
        # steps ({"step": "launch_gpu", "notes": ...}) used to pass as a
        # 'valid' plan and fail later inside the AgentLoop ("Plan step has
        # no action type"), costing an extra self-correct round-trip.
        # Validate here: salvage top-level-action steps, honestly flag
        # unrunnable ones.
        ok, problem = _normalize_plan_steps(plan)
        if not ok:
            invalid_plan = True
            error_text = error_text or problem
            plan = []
            logger.warning(
                "[Assistant] Plan block had UNRUNNABLE step(s) (%s) — flagging for an honest retry instead of letting the AgentLoop fail mid-run.",
                problem,
            )
    if plan and not invalid_plan:
        _job_problem = _plan_job_check(plan)
        if _job_problem:
            invalid_plan = True
            error_text = error_text or _job_problem
            plan = []
            logger.warning("[Assistant] Plan REJECTED by the job check - flagging for a retry: %s", _job_problem)
    if plan and not invalid_plan:
        # FULL-PLAN COMPLETENESS GUARD (fix 2026-09-22, seen live 16:37
        # run): the model emitted a 1-step plan (build_workflow ONLY) while
        # the pod was OFFLINE and the queue was EMPTY — the run failed
        # instantly ("No models are queued") and the whole 5-minute budget
        # was wasted. A generation plan that builds/generates but queues NO
        # models and launches NO pod is DOOMED — reject it HERE for an
        # honest retry instead of letting the AgentLoop burn the budget.
        try:
            from backend.runpod_manager import runpod_manager
            _pod_status = str(getattr(getattr(runpod_manager, "state", None), "status", "") or "")
            _queue_n = len(getattr(getattr(runpod_manager, "state", None), "queued_models", None) or [])
            _types = {
                str(((s or {}).get("action") or {}).get("type") or "")
                for s in plan if isinstance(s, dict)
            }
            _gen_intents = _types & {"build_workflow", "generate", "enqueue_generation"}
            _model_sources = _types & {"add_model", "use_recipe", "use_default_models", "use_video_default_models", "enqueue_generation"}
            if (
                _gen_intents
                and _pod_status not in ("running", "creating", "starting")
                and _queue_n == 0
                and not _model_sources
            ):
                invalid_plan = True
                error_text = error_text or (
                    "INCOMPLETE generation plan: it builds/generates but queues NO models and launches NO pod "
                    "(the pod is offline and the queue is empty). A generation plan MUST include the add_model "
                    "step(s) (diffusion model + text encoder + vae, real URLs), then build_workflow, then a "
                    "launch_pod step: add_model steps FIRST, launch_pod AFTER build_workflow."
                )
                plan = []
                logger.warning(
                    "[Assistant] Plan REJECTED as INCOMPLETE (pod=%s, queue=%d, step types=%s) — flagging for an honest retry.",
                    _pod_status, _queue_n, sorted(t for t in _types if t),
                )
        except Exception as exc:
            logger.warning("[Assistant] Plan completeness check skipped (%s) — proceeding.", exc)

    # ---- ACTIONS BLOCKS (merge every app-actions block) ----
    actions: list[dict[str, Any]] = []
    invalid_actions = False
    actions_error = ""
    for json_text, _span_s, _span_e in action_blocks:
        parsed: Any = None
        try:
            parsed = json.loads(json_text)
        except (json.JSONDecodeError, ValueError) as exc:
            actions_error = str(exc)
            repaired = _repair_actions_json(json_text)
            if isinstance(repaired, dict):
                parsed = repaired
                logger.info("[Assistant] Actions JSON REPAIRED (original parser error: %s).", actions_error)
                actions_error = ""
        if isinstance(parsed, dict) and isinstance(parsed.get("actions", []), list):
            actions.extend(parsed.get("actions", []))
        elif isinstance(parsed, list):
            # SHAPE-TOLERANT PARSER (live-confirmed BUG-#3, e2e 2026-09-02): the
            # model sometimes writes a bare JSON array inside the app-actions
            # block (e.g. ```app-actions [ {...}, {...} ] ```) instead of the
            # canonical {"actions": [...]} object. Accept the bare array as
            # actions.
            if all(isinstance(item, dict) for item in parsed):
                actions.extend(list(parsed))
                logger.info("[Assistant] Accepted bare JSON array inside app-actions block as %d action(s).", len(parsed))
            else:
                invalid_actions = True
                logger.warning("[Assistant] app-actions block was an array but contained non-dict items — ignoring it. Raw: %.300s", json_text)
        else:
            # A block was present but unusable — tell the caller so it can retry.
            invalid_actions = True
            logger.warning(
                "[Assistant] Proposed actions block was invalid JSON (%s) — ignoring it. Raw: %.300s",
                actions_error or "not a JSON object with an actions list", json_text,
            )
    if len(action_blocks) > 1:
        logger.info("[Assistant] The reply contained %d app-actions block(s) — merged into %d action(s).", len(action_blocks), len(actions))

    # UNIFIED EDIT NORMALIZATION + TYPELESS-ACTION GUARD (user mandate
    # 2026-09-25): the six legacy edit actions are RETIRED in favour of ONE
    # `edit` action. A legacy name is normalized to `edit` with the right
    # target (defensive — the AI is never told the legacy names). An action
    # with NO `type` is DROPPED loudly: it used to render an unapprovable card
    # and kill an Approve All batch with "Unknown action type: undefined"
    # (seen live 2026-09-25 11:51 — the AI split one update_visual_taste into
    # {updates} + a typeless {reason, round}).
    _LEGACY_EDIT_TARGETS = {
        "edit_guidelines": "guidelines",
        "edit_knowledge": "knowledge",
    }
    _normalized: list[dict[str, Any]] = []
    for _act in actions:
        if not isinstance(_act, dict):
            logger.warning("[Assistant] Dropping a non-object action: %r", _act)
            continue
        _atype = str(_act.get("type") or "").strip()
        if not _atype:
            logger.warning(
                "[Assistant] Dropping a TYPELESS action (no 'type' field) — it can never be applied: %s",
                json.dumps(_act, ensure_ascii=False),
            )
            continue
        if _atype in _LEGACY_EDIT_TARGETS:
            _act = {**_act, "type": "edit", "target": _LEGACY_EDIT_TARGETS[_atype]}
            logger.warning("[Assistant] Legacy action '%s' normalized to edit (target=%s).", _atype, _act["target"])
        elif _atype == "edit_model_notes":
            _act = {**_act, "type": "edit", "target": f"model:{_act.get('filename') or ''}"}
            logger.warning("[Assistant] Legacy action 'edit_model_notes' normalized to edit (target=%s).", _act["target"])
        elif _atype == "update_visual_taste":
            _ups = _act.get("updates") if isinstance(_act.get("updates"), dict) else {}
            _round = _act.get("round") if isinstance(_act.get("round"), dict) else None
            _reason = _act.get("reason") or ""
            _emitted = 0
            for _k, _v in _ups.items():
                _new = {"type": "edit", "target": "taste_profile", "find": "", "replace": f"{_k}: {_v}", "reason": _reason}
                if _emitted == 0 and _round:
                    _new["round"] = _round
                _normalized.append(_new)
                _emitted += 1
            if _act.get("notes") is not None:
                _new = {"type": "edit", "target": "taste_profile", "find": "", "replace": f"notes: {_act.get('notes')}", "reason": _reason}
                if _emitted == 0 and _round:
                    _new["round"] = _round
                _normalized.append(_new)
                _emitted += 1
            if _emitted == 0 and _round:
                _normalized.append({"type": "edit", "target": "taste_profile", "find": "", "replace": "", "reason": _reason, "round": _round})
                _emitted += 1
            logger.warning("[Assistant] Legacy action 'update_visual_taste' normalized to %d edit action(s).", _emitted)
            continue
        elif _atype in ("edit_recipe_notes", "edit_workflow"):
            logger.warning("[Assistant] Retired action '%s' dropped (the AI cannot see that store).", _atype)
            continue
        _normalized.append(_act)
    actions = _normalized

    # CO-OUTPUT DIAGNOSTIC (2026-09-25): when ONE reply carries BOTH channels,
    # say so loudly — the plan runs immediately (autonomous mandate) while the
    # actions render as user-approval cards in parallel (user decision
    # 2026-09-25: no gating, both work at once).
    if plan and actions:
        logger.info(
            "[Assistant] COMBINED REPLY: %d action proposal(s) AND a %d-step plan in ONE message — the plan runs now; the actions await user approval.",
            len(actions), len(plan),
        )

    # Strip ONLY the block spans; prose before/after every block survives
    # (the old regex deleted everything from the first fence to the end of
    # the reply — the user's "trailing text truncated" bug).
    spans = sorted([(s, e) for (_t, s, e) in plan_blocks + action_blocks] + _tail_spans, key=lambda p: p[0])
    parts: list[str] = []
    pos = 0
    for s, e in spans:
        if s < pos:
            continue  # defensive: overlapping span already consumed
        parts.append(reply[pos:s])
        pos = e
    parts.append(reply[pos:])
    cleaned = "".join(parts).strip()

    if actions:
        # Log the FULL payloads (user request 2026-08-27; hardened 2026-09-25):
        # ONE log line PER ACTION with the COMPLETE JSON — the old single line
        # was sliced to 2000 chars, so a multi-card reply's later actions were
        # cut off and the proposed edits could not be recovered from the log
        # alone (seen live: the exp-realism-sdxl-1 verdict cards). Secrets are
        # never in actions.
        logger.info("[Assistant] Reply proposes %d action(s):", len(actions))
        for _idx, _act in enumerate(actions, start=1):
            logger.info("[Assistant] Proposed action %d/%d: %s", _idx, len(actions), json.dumps(_act, ensure_ascii=False))
    return cleaned, actions, (invalid_plan or invalid_actions), (error_text or actions_error), plan, raw_plan


def _log_ai_behavior(reply: str, reasoning: str, actions: list[dict[str, Any]], plan: list[dict[str, Any]]) -> None:
    """Log the FULL AI behavior so a pasted log is self-describing and the AI's
    decisions can be analyzed later (user request 2026-08-27).

    Logs the full visible reply, the full actions JSON, and the full plan JSON.
    The old log only showed character counts and action types, so it was
    impossible to see WHAT the AI decided (which model, which settings, which
    GPU) or WHY. Secrets are never in these payloads (actions carry model URLs,
    never tokens). The reasoning is logged separately, IN FULL, on every round
    (user mandate 2026-11-25), so it is not repeated here.
    """
    logger.info("[Assistant] ===== AI BEHAVIOR (turn) =====")
    if reply:
        logger.info("[Assistant] AI REPLY (%d chars):\n%s", len(reply), reply)
    if actions:
        # FULL fidelity (user mandate 2026-09-25): one line per action, NEVER
        # truncated — the old single 4000-char slice cut off later actions in
        # multi-card replies, so the proposed edits were unrecoverable from
        # the log.
        for _idx, _act in enumerate(actions, start=1):
            logger.info("[Assistant] AI ACTION %d/%d: %s", _idx, len(actions), json.dumps(_act, ensure_ascii=False))
    if plan:
        logger.info("[Assistant] AI PLAN (%d step(s)):\n%s", len(plan), json.dumps(plan, ensure_ascii=False))
    logger.info("[Assistant] ===== END AI THINKING =====")


def _extract_web_tools(reply: str) -> tuple[str, list[dict[str, Any]]]:
    """Find and parse ```web-tool blocks in a reply.

    Returns (cleaned_reply, tools) where `tools` is a list of parsed dicts
    (each {"search": "..."} or {"fetch": "..."}). The blocks are REMOVED from
    the reply so the user never sees raw JSON. Read-only by design — the caller
    executes each tool and feeds the result back to the model (2026-08-27).
    """
    tools: list[dict[str, Any]] = []
    cleaned = reply
    for match in _WEBTOOL_RE.finditer(reply):
        raw = match.group(1)
        try:
            parsed = json.loads(raw)
        except (json.JSONDecodeError, ValueError) as exc:
            logger.warning("[Assistant] web-tool block was invalid JSON (%s) — ignoring it. Raw: %.200s", exc, raw)
            continue
        if isinstance(parsed, dict) and ("search" in parsed or "fetch" in parsed or "node_pack" in parsed or "model_info" in parsed):
            tools.append(parsed)
        else:
            logger.warning("[Assistant] web-tool block had no 'search'/'fetch'/'node_pack'/'model_info' key — ignoring it: %.200s", raw)
    if tools:
        cleaned = _WEBTOOL_RE.sub("", reply).strip()
        logger.info("[Assistant] Reply contains %d read-only web-tool call(s): %s", len(tools), [list(t.keys()) for t in tools])
    return cleaned, tools


async def _model_info_lookup(filename_or_url: str) -> str:
    """Resolve a LIBRARY model's Civitai page facts for the AI (read-only).

    USER-APPROVED PLAN (2026-09-23, plans/model_knowledge_plan.md): the
    model_info web tool answers "what does THIS library model do?" from the
    author's own words. Accepts a filename (resolved against the library's
    models map) or a Civitai URL directly. KNOWLEDGE LOOKUP ONLY — it can
    never add a model to the library or suggest one that is not already
    there. Never raises.
    """
    from backend.civitai import _get_json, _clean_description, parse_civitai_url
    from backend.recipe_library import get_model_entry

    query = str(filename_or_url or "").strip()
    if not query:
        return "model_info: no filename or URL given."
    entry = get_model_entry(query)
    url = str((entry or {}).get("url") or "") if entry else ""
    if not url and not query.startswith("http"):
        return (f"model_info: '{query}' is not in the model library — this tool only looks up "
                "models the library already has. Generation models still come from the library "
                "only, but you MAY research the web for facts or a missing URL (see knowledge "
                "section 13.5) and propose the update via edit (target: model:<filename>) for user approval.")
    parsed = parse_civitai_url(url or query)
    if not parsed:
        return (f"model_info: '{query}' has no Civitai link in the library — fetch its Civitai "
                "model-versions JSON (knowledge section 13.5) to verify a file exists, then "
                "propose the URL via edit (target: model:<filename>) for user approval; its "
                "behavior can only come from experiments or the user.")
    try:
        if parsed.get("kind") == "version":
            version = await _get_json(f"/model-versions/{parsed['version_id']}")
            model_id = version.get("modelId") or parsed.get("model_id")
            base_model = str(version.get("baseModel") or "").strip()
            trigger_words = [str(w).strip() for w in (version.get("trainedWords") or []) if str(w).strip()]
        else:
            model_item = await _get_json(f"/models/{parsed['model_id']}")
            versions = model_item.get("modelVersions") or []
            version = versions[0] if versions else {}
            model_id = model_item.get("id") or parsed.get("model_id")
            base_model = str(version.get("baseModel") or "").strip()
            trigger_words = [str(w).strip() for w in (version.get("trainedWords") or []) if str(w).strip()]
        name, summary, tags = "", "", []
        if model_id:
            try:
                desc = await _get_json(f"/models/{int(model_id)}")
                name = str(desc.get("name") or "")
                summary = _clean_description(str(desc.get("description") or ""))
                tags = [str(t) for t in (desc.get("tags") or [])][:10]
            except Exception as exc:
                logger.info("[Assistant] model_info description fetch failed for model %s: %s", model_id, exc)
    except Exception as exc:
        return f"model_info: Civitai lookup failed for '{query}': {exc}"
    lines = [f"model_info for {query}:"]
    if name:
        lines.append(f"  Civitai name: {name}")
    if base_model:
        lines.append(f"  Base model: {base_model}")
    if trigger_words:
        lines.append(f"  Trigger words: {', '.join(trigger_words)}")
    if summary:
        lines.append(f"  Author description: {summary}")
    if tags:
        lines.append(f"  Tags: {', '.join(tags)}")
    lines.append("  If these facts are missing from the model's knowledge record, propose an edit action (target: model:<filename>) so they persist (user approves).")
    return "\n".join(lines)


async def _run_web_tools(tools: list[dict[str, Any]]) -> str:
    """Execute read-only web-tool calls and return a single text block of results.

    Each tool is executed server-side with NO approval (read-only lookups only,
    user mandate 2026-08-27). The returned text is appended as a user message
    so the model can read the results and continue. Never raises.
    """
    from backend.web_search import fetch_url, web_search

    parts: list[str] = []
    for tool in tools:
        if "search" in tool:
            parts.append(web_search(str(tool.get("search") or "")))
        elif "fetch" in tool:
            parts.append(fetch_url(str(tool.get("fetch") or "")))
        elif "node_pack" in tool:
            # Dedicated lookup: which ComfyUI pack provides this node class type?
            # Queries the authoritative ComfyUI Manager registry (far more
            # reliable than a generic web search for this question).
            from backend.custom_node_registry import search_node_pack
            parts.append(await asyncio.to_thread(search_node_pack, str(tool.get("node_pack") or "")))
        elif "model_info" in tool:
            # MODEL-KNOWLEDGE LOOKUP (user-approved plan 2026-09-23): fetch a
            # LIBRARY model's Civitai page facts (author description, base
            # model, trigger words) so the AI learns what it is for. KNOWLEDGE
            # ONLY — this can never add a model to the library or suggest one
            # that is not already there (the library-only selection mandate
            # stays intact).
            parts.append(await _model_info_lookup(str(tool.get("model_info") or "")))
    if not parts:
        return ""
    return "\n\n".join(parts)


# CONTEXT-FETCH BLOCK (context-fetch redesign, user-approved plan 2026-09-25):
# the model emits ```context-fetch {"fetches": [{"<fetcher>": "<input>"}, ...]}
# to request local app data. The app executes the fetchers LOCALLY (no AI, no
# cost) and appends the results as a user message, then re-calls the model —
# the SAME proven machinery as the read-only web-tool loop. The block is
# removed from the reply so the user never sees raw JSON.
_CONTEXT_FETCH_FENCE = "```context-fetch"


def _extract_context_fetches(reply: str) -> tuple[str, list[dict[str, Any]]]:
    """Find and parse ```context-fetch blocks in a reply.

    Returns (cleaned_reply, fetches) where `fetches` is a flat list of
    single-key dicts {"<fetcher>": "<input>"}. Uses the brace-balanced,
    string-aware scanner so nested arrays/objects parse correctly. Never raises.
    """
    fetches: list[dict[str, Any]] = []
    blocks = _find_fenced_blocks(reply, _CONTEXT_FETCH_FENCE)
    for json_text, _start, _end in blocks:
        try:
            parsed = json.loads(json_text)
        except (json.JSONDecodeError, ValueError) as exc:
            logger.warning("[Assistant] context-fetch block was invalid JSON (%s) — ignoring it. Raw: %.200s", exc, json_text)
            continue
        items = parsed.get("fetches") if isinstance(parsed, dict) else None
        if not isinstance(items, list):
            logger.warning("[Assistant] context-fetch block had no 'fetches' list — ignoring it: %.200s", json_text)
            continue
        for item in items:
            if isinstance(item, dict) and item:
                fetches.append(item)
    cleaned = reply
    if blocks:
        # Strip ONLY the block spans (prose before/after survives).
        for _json_text, start, end in sorted(blocks, key=lambda b: b[1], reverse=True):
            cleaned = cleaned[:start] + cleaned[end:]
        cleaned = cleaned.strip()
        logger.info("[Assistant] Reply contains %d context-fetch request(s): %s", len(fetches), [list(f.keys()) for f in fetches])
    return cleaned, fetches


async def _run_context_fetches(
    fetches: list[dict[str, Any]],
    sent_items: dict[str, set[str]] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Execute context-fetch requests locally and return (results_text, receipts).

    Read-only, no approval, no AI cost. Never raises. `sent_items` carries the
    per-turn dedupe map (fetcher name -> item keys already sent) so a repeated
    fetch never re-sends the same item (user mandate 2026-09-26).
    """
    from backend import context_fetchers
    return await context_fetchers.run_fetches(fetches, sent_items)


# PLAN-REFRESH GATE (user mandate 2026-11-27): a plan that launches a pod or
# spends money must be built on a SAME-TURN read of the live pod + queue state.
# Detection is exact: the turn's fetch receipts name every fetcher it ran, so we
# know whether pod_state AND queue_state were fetched anywhere in the turn.
# The gate gives the model ONE corrective round, then REFUSES the plan (the run
# never starts) so a stale-state plan can never relaunch a running pod or
# double-bill.
_POD_BILLING_ACTIONS = {"launch_pod", "generate", "enqueue_generation", "train"}
_PLAN_REFRESH_KEYS = {"pod_state", "queue_state"}


def _plan_has_pod_billing_action(plan: list[Any]) -> bool:
    """True when the plan contains a pod-lifecycle or billing step."""
    for step in (plan or []):
        act = (step or {}).get("action") if isinstance(step, dict) else None
        if isinstance(act, dict) and str(act.get("type") or "") in _POD_BILLING_ACTIONS:
            return True
    return False


def _fetch_keys_of(fetches: list[Any]) -> set[str]:
    """The fetcher names in one context-fetch block/round."""
    return {str(next(iter(f.keys()))) for f in (fetches or []) if isinstance(f, dict) and f}


def _plan_refresh_satisfied(turn_fetch_keys: set[str]) -> bool:
    """True when pod_state AND queue_state were both fetched this turn."""
    return _PLAN_REFRESH_KEYS.issubset(set(turn_fetch_keys or ()))


def _plan_refresh_instruction() -> str:
    """The ONE corrective user message when a pod/billing plan lacks a fresh read."""
    return (
        "Your plan was NOT run: it contains a pod or billing step (launch_pod / generate / "
        "enqueue_generation / train) but you did not read the live pod and queue state in THIS turn. "
        "Fetch pod_state AND queue_state NOW as your final fetch, then re-send the SAME plan. Change "
        "nothing else; just read the live state first, then re-emit the plan."
    )


_LOOKUP_LOOP_NOTE = (
    "The AI kept asking for more lookups instead of answering. Nothing was run. Send your request again."
)


def _strip_unrun_web_tools(clean_reply: str, actions: list, plan: list) -> str:
    """Remove web-tool blocks that will not be run, so the user never sees the raw block."""
    if not _WEBTOOL_RE.search(clean_reply or ""):
        return clean_reply
    logger.warning("[Assistant] the reply still asks for a web lookup after lookups were closed - removing the block.")
    stripped = _WEBTOOL_RE.sub("", clean_reply).strip()
    return stripped if (stripped or actions or plan) else _LOOKUP_LOOP_NOTE


def _fetch_results_message(results_text: str) -> str:
    """The user-message wrapper appended after a context-fetch round."""
    return (
        "Context fetch results (read-only, already executed for you):\n\n"
        + (results_text or "(no results)")
        + "\n\nFetch more with another ```context-fetch block, or give your final answer now "
        "(with any app-actions or app-plan block if you propose changes)."
    )


def _fetch_round_had_no_progress(
    receipts: list[dict[str, Any]],
    fetch_keys: set[str] | None = None,
    previous_keys: set[str] | None = None,
) -> bool:
    """True when a context-fetch round added NOTHING new.

    Two signals, OR'd:
    1. The dedupe is per-turn: a model that re-requests fetchers it has
       already received gets back "0 new result(s)". A round where EVERY
       receipt is 0 means the model learned nothing new.
    2. The round re-requested THE SAME fetcher list as the previous round
       (fix 2026-11-23, seen live: logs_tail ALWAYS returns "new result(s)"
       because the live log file keeps growing, so signal 1 never fired and a
       self-correct model burned all 8 rounds re-fetching pod_state /
       queue_state / logs_tail / model_get and never emitted a fix).

    Continuing to fetch only burns model calls and wall-clock time. Callers
    stop fetching and force a final answer (2026-11-02; seen live with Gemma
    4, which burned 8 rounds x 3 attempts re-requesting the same four
    fetchers and never emitted a fix).
    """
    if bool(receipts) and all(int(r.get("count") or 0) == 0 for r in receipts):
        return True
    if fetch_keys is not None and previous_keys is not None:
        return bool(fetch_keys) and fetch_keys == previous_keys
    return False


async def autocomplete_recipe(draft: dict[str, Any]) -> dict[str, Any]:
    """Use the OpenRouter AI to find missing download URLs for an import draft.

    USER MANDATE (2026-08-28): when an image is imported and its data extracted,
    the AI must AUTOMATICALLY search the web (via its web-tool) to find the
    missing download URLs for the models already in the recipe. The AI only
    resolves the SPECIFIC models already in the recipe — it never picks new
    models (the recipe database is the only source of models/settings).

    Returns {"draft": <filled-in draft>, "notes": [human-readable notes]}.
    Never raises — on any failure it returns the draft unchanged with a note.
    """
    _auto_key = _openrouter_api_key()
    if not _auto_key and _ai_router.needs_openrouter_key():
        logger.warning("[Assistant] Recipe autocomplete requested but OPENROUTER_API_KEY is not set.")
        return {"draft": draft, "notes": [{"note": "AI autocomplete skipped — OPENROUTER_API_KEY is not set."}]}

    # Collect the models that are MISSING a download URL.
    missing = []
    for m in (draft.get("models") or []):
        if not isinstance(m, dict):
            continue
        if not str(m.get("url") or "").strip():
            missing.append({
                "filename": m.get("filename"),
                "type": m.get("type"),
            })
    if not missing:
        return {"draft": draft, "notes": []}

    prompt = (
        "You are completing an imported image recipe. The following models are in the recipe "
        "but have NO download URL. For EACH one, use your web-tool to search the web (Civitai "
        "is the best source) and find the REAL download URL for that EXACT model (match by "
        "filename). Do NOT pick a different model — only resolve the ones listed. "
        "Return ONLY a JSON object like:\n"
        '{"resolved": [{"filename": "...", "url": "https://...", "note": "short note"}]}\n'
        "Models to resolve:\n" + json.dumps(missing, ensure_ascii=False)
    )

    messages = [
        {"role": "system", "content": "You resolve missing model download URLs for imported image recipes. You use web-tool blocks to search the web. You only resolve the exact models given — never pick different ones. Return ONLY valid JSON."},
        {"role": "user", "content": prompt},
    ]
    payload = {"model": get_active_model(), "messages": messages}
    notes: list[dict[str, Any]] = []
    try:
        async with _ai_router.make_client(90.0) as client:
            for _attempt in range(3):
                resp = await client.post(
                    OPENROUTER_URL,
                    json=payload,
                    headers={"Authorization": f"Bearer {_auto_key}"},
                )
                if resp.status_code != 200:
                    notes.append({"note": f"AI autocomplete returned HTTP {resp.status_code}."})
                    break
                data = resp.json()
                if "error" in data:
                    notes.append({"note": f"AI autocomplete error: {data.get('error')}"})
                    break
                try:
                    reply = data["choices"][0]["message"].get("content") or ""
                except (KeyError, IndexError):
                    notes.append({"note": "AI autocomplete returned an unexpected response."})
                    break
                # Execute any web-tool blocks the AI emitted (read-only).
                _clean, tools = _extract_web_tools(reply)
                if tools:
                    results = await _run_web_tools(tools)
                    messages.append({"role": "assistant", "content": reply})
                    messages.append({"role": "user", "content": (
                        "Web tool results (read-only, already executed):\n\n" + (results or "(no results)") +
                        "\n\nUse these to find the download URLs and return the JSON."
                    )})
                    continue
                # No web-tool — the AI gave its final answer. Parse the JSON.
                parsed = _repair_actions_json(_clean or reply)
                if isinstance(parsed, dict) and isinstance(parsed.get("resolved"), list):
                    for item in parsed["resolved"]:
                        if not isinstance(item, dict):
                            continue
                        fname = str(item.get("filename") or "").strip()
                        url = str(item.get("url") or "").strip()
                        if fname and url.startswith("http"):
                            # URL HALLUCINATION GUARD (2026-09-21, seen live): the
                            # AI once invented a fake Civitai URL
                            # (civitai.com/api/download/models/1234567 -> HTTP 404)
                            # that was saved to the recipe library and then burned a
                            # whole pod session failing to download. Every AI-proposed
                            # URL is now VERIFIED (HEAD/GET) before it is accepted.
                            try:
                                from backend.url_repair import verify_download_url
                                check = await verify_download_url(url, str(item.get("type") or ""))
                            except Exception as exc:
                                check = {"ok": False, "detail": f"verification failed ({exc})"}
                            if not check.get("ok"):
                                logger.warning("[Assistant] REJECTED AI-proposed URL for '%s' (%s) — not saved.", fname, check.get("detail"))
                                notes.append({"model": fname, "note": f"AI proposed a URL for '{fname}' but it failed verification ({check.get('detail')}) — not saved."})
                                continue
                            for m in (draft.get("models") or []):
                                if isinstance(m, dict) and str(m.get("filename") or "").strip() == fname:
                                    m["url"] = url
                                    m["url_status"] = "ai_resolved"
                                    notes.append({"model": fname, "note": f"AI found the download URL for '{fname}' (verified)."})
                                    break
                break
    except Exception as exc:
        logger.warning("[Assistant] Recipe autocomplete failed: %s", exc)
        notes.append({"note": f"AI autocomplete failed: {exc}"})
    return {"draft": draft, "notes": notes}


def _parse_actions_json(raw: str) -> Any:
    """Best-effort parse of a JSON object from the AI's reply."""
    s = (raw or "").strip()
    s = re.sub(r"^`{3,}(?:json)?\s*", "", s)
    s = re.sub(r"`{3,}\s*$", "", s)
    try:
        return json.loads(s)
    except (json.JSONDecodeError, ValueError):
        try:
            obj, _ = json.JSONDecoder().raw_decode(s)
            return obj
        except (json.JSONDecodeError, ValueError):
            return None


def _reasoning_effort_payload() -> dict[str, Any]:
    """Request LOW reasoning effort for reasoning models (speed fix 2026-09-21,
    EXTENDED 2026-09-23 to ALL models, user-approved after run-1 analysis: the
    model emits 5k-45k hidden thinking chars per turn, which is the dominant
    latency — run 1 spent 1m51s thinking vs 21 s executing). OpenRouter passes
    `reasoning.effort` through to models that support it; models that do not
    support it simply ignore the parameter, so sending it unconditionally is
    safe for every model."""
    # AI ENGINES (2026-12-17): the active OpenRouter configuration may set the
    # effort; the starter configuration says "low", exactly as before.
    try:
        _effort = _ai_router.openrouter_params().get("effort") or "low"
    except Exception:
        _effort = "low"
    return {"reasoning": {"effort": _effort}}


def _creative_temperature() -> float:
    """The temperature from the active OpenRouter configuration (default CREATIVE_TEMPERATURE)."""
    try:
        t = _ai_router.openrouter_params().get("temperature")
        return float(t) if t is not None else CREATIVE_TEMPERATURE
    except Exception:
        return CREATIVE_TEMPERATURE


def _fnum(value: Any) -> float | None:
    """Best-effort float (OpenRouter costs can be int/float/string)."""
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _usage_summary(usage: Any) -> dict[str, Any]:
    """Normalize OpenRouter's `usage` object into the fields the UI + ledger use.

    OpenRouter returns exact token counts on every response (and, for streaming,
    in a final chunk when `stream_options.include_usage` is set). Cached tokens
    are a SUBSET of prompt_tokens, and reasoning is a subset of
    completion_tokens — the cost engine relies on that.
    """
    if not isinstance(usage, dict):
        return {}
    completion_details = usage.get("completion_tokens_details") or {}
    prompt_details = usage.get("prompt_tokens_details") or {}
    cached = None
    cache_write = usage.get("cache_write_tokens")
    if isinstance(prompt_details, dict):
        cached = prompt_details.get("cached_tokens")
        if cache_write is None:
            cache_write = prompt_details.get("cache_write_tokens")
    return {
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
        "total_tokens": usage.get("total_tokens"),
        "reasoning_tokens": completion_details.get("reasoning_tokens") if isinstance(completion_details, dict) else None,
        "cached_tokens": cached,
        "cache_write_tokens": cache_write,
        "cost": _fnum(usage.get("cost")),
        "total_cost": _fnum(usage.get("total_cost")),
        "cost_details": usage.get("cost_details") if isinstance(usage.get("cost_details"), dict) else {},
    }


def _add_usage(acc: dict[str, Any], usage: Any) -> dict[str, Any]:
    """Accumulate OpenRouter usage across the calls of ONE turn.

    A turn can make several calls (one per fetch round), so the per-turn number
    the user sees is the SUM of every call's tokens/cost. `context_tokens` is
    the LAST call's prompt_tokens (the current conversation size), NOT a sum.
    """
    u = _usage_summary(usage)
    if not u:
        return acc
    out = dict(acc or {})
    for k in ("prompt_tokens", "completion_tokens", "total_tokens", "reasoning_tokens", "cached_tokens", "cache_write_tokens"):
        v = u.get(k)
        if isinstance(v, (int, float)):
            out[k] = int(out.get(k) or 0) + int(v)
    for k in ("cost", "total_cost"):
        v = u.get(k)
        if isinstance(v, (int, float)):
            out[k] = float(out.get(k) or 0) + float(v)
    cost_details = u.get("cost_details")
    if isinstance(cost_details, dict) and cost_details:
        agg = dict(out.get("cost_details") or {})
        for key, value in cost_details.items():
            fv = _fnum(value)
            if fv is not None:
                agg[key] = float(agg.get(key) or 0) + fv
        out["cost_details"] = agg
    if isinstance(u.get("prompt_tokens"), (int, float)):
        out["context_tokens"] = int(u["prompt_tokens"])
    return out


def _apply_usage_meta(usage: dict[str, Any], data: Any, selection_info: dict[str, Any]) -> None:
    """Attach the actual model/provider/endpoint + cost to the turn's usage."""
    resolved_model = None
    actual_provider = None
    generation_id = None
    if isinstance(data, dict):
        resolved_model = data.get("model")
        actual_provider = data.get("provider") or data.get("provider_name")
        generation_id = data.get("id")
    usage["model"] = get_active_model()
    usage["model_resolved"] = resolved_model or get_active_model()
    if isinstance(data, dict) and data.get("_engine"):
        usage["model"] = usage["model_resolved"] = resolved_model or get_active_model()
        usage["engine"] = data.get("_engine")
        usage["cost"] = usage["total_cost"] = 0.0
    usage["provider"] = actual_provider or selection_info.get("provider")
    usage["provider_slug"] = selection_info.get("provider_slug")
    usage["quantization"] = selection_info.get("quantization")
    usage["endpoint"] = selection_info.get("endpoint")
    usage["selection_mode"] = selection_info.get("mode") or get_active_selection().get("mode")
    usage["expected_cost"] = selection_info.get("expected_cost")
    usage["generation_id"] = generation_id
    if usage.get("total_cost") is None and usage.get("cost") is not None:
        usage["total_cost"] = usage.get("cost")


async def _resolve_provider_for_request(
    messages: list[dict[str, Any]],
    image_count: int,
    *,
    stream: bool,
    api_key: str,
    selection: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return (provider_object_for_payload, selection_info) for this request.

    AUTO: price every usable endpoint of the active model with the expected
    token mix and pin the cheapest (sticky to the previous endpoint when the
    difference is within STICKY_TOLERANCE so the provider cache survives).
    PINNED: use exactly the user's endpoint.

    Any catalogue failure degrades to an empty provider object, which lets
    OpenRouter route normally — the chat must never break because pricing data
    was unavailable.
    """
    sel = dict(selection or get_active_selection())
    mode = sel.get("mode") or "auto"
    if not _ai_router.thinking_is_openrouter():
        # A subscription engine is active: OpenRouter endpoint pricing does not apply.
        return {}, {**sel, "endpoint": None, "provider": None, "note": "Subscription engine active; no OpenRouter endpoint chosen."}
    if mode == "pinned":
        provider = (sel.get("provider") or "").strip()
        if not provider:
            return {}, {**sel, "note": "Pinned endpoint missing; letting OpenRouter route."}
        quant = sel.get("quantization") or (provider.split("/", 1)[1] if "/" in provider else "")
        return (
            {"only": [provider], "allow_fallbacks": bool(sel.get("allow_fallbacks", False))},
            {**sel, "endpoint": provider, "provider_slug": provider.split("/", 1)[0], "quantization": quant, "pricing": {}, "expected_cost": None, "note": "Pinned by user."},
        )

    estimate = estimate_tokens_for_request(messages, image_count, _last_usage_by_model.get(get_active_model()))
    last = _last_endpoint_by_model.get(get_active_model())
    if last and (time.time() - float(last.get("ts") or 0)) > ENDPOINT_STICKY_SECONDS:
        last = None
    _refused = _fresh_refused_endpoints(get_active_model())
    if last and last.get("slug") in _refused:
        last = None
    if _refused:
        logger.info("[Assistant] Skipping endpoint(s) that refused this app's content in the last %d min: %s.",
                    int(REFUSAL_AVOID_SECONDS // 60), ", ".join(sorted(_refused)))
    try:
        result = await get_catalog().choose_endpoint(
            get_active_model(),
            estimate,
            {"stream": bool(stream), "vision": image_count > 0},
            api_key,
            last_endpoint=last,
            allow_free=False,
            allow_fallbacks=bool(sel.get("allow_fallbacks", True)),
            exclude_slugs=_refused or None,
        )
    except Exception as exc:
        logger.warning("[Assistant] Auto endpoint selection failed (%s) — letting OpenRouter route.", exc)
        return {}, {**sel, "mode": "auto", "note": f"Auto selection failed: {exc}"}

    endpoint = result.get("endpoint") or {}
    info = {
        **sel,
        "mode": "auto",
        "provider": endpoint.get("provider_name"),
        "provider_slug": endpoint.get("provider_slug"),
        "quantization": endpoint.get("quantization"),
        "endpoint": endpoint.get("slug"),
        "pricing": endpoint.get("pricing") or {},
        "rates": endpoint.get("rates") or {},
        "uptime": endpoint.get("uptime"),
        "latency": endpoint.get("latency"),
        "expected_cost": result.get("expected_cost"),
        "breakdown": result.get("breakdown"),
        "estimate": estimate,
        "candidates": result.get("candidates") or [],
        "source": result.get("source"),
        "note": result.get("note") or "",
    }
    return result.get("provider_obj") or {}, info


def _record_call_usage(
    data: Any,
    selection_info: dict[str, Any],
    *,
    attempt: int,
    turn_id: str,
    latency_ms: int,
    stream: bool,
    image_count: int,
    status: str = "success",
    error: str = "",
) -> None:
    """Write ONE ledger row for a single OpenRouter call and update estimates."""
    if isinstance(data, dict) and data.get("_engine_logged"):
        return  # a subscription engine already wrote its own ledger row (backend/ai_engines/router.py)
    usage = data.get("usage") if isinstance(data, dict) else None
    if not isinstance(usage, dict):
        usage = {}
    tokens = _usage_summary(usage)
    actual_provider = None
    resolved_model = None
    generation_id = None
    if isinstance(data, dict):
        actual_provider = data.get("provider") or data.get("provider_name")
        resolved_model = data.get("model")
        generation_id = data.get("id")
    pricing = selection_info.get("pricing") or {}
    modelled = price_usage(tokens, pricing) if pricing and tokens else None
    actual_cost = usage.get("total_cost") if usage.get("total_cost") is not None else usage.get("cost")
    prompt_tokens = int(_fnum(tokens.get("prompt_tokens")) or 0)
    cached_tokens = int(_fnum(tokens.get("cached_tokens")) or 0)
    logger.info(
        "[Assistant] Turn served by provider %s (model %s, endpoint %s, status %s): prompt tokens %d, cached %d.",
        actual_provider or selection_info.get("provider") or "(unknown)",
        resolved_model or get_active_model(), selection_info.get("endpoint") or "(auto)", status,
        prompt_tokens, cached_tokens,
    )
    row = {
        "source": "dashboard-assistant",
        "record_type": "request",
        "request_id": generation_id or uuid.uuid4().hex,
        "turn_id": turn_id,
        "conversation_id": active_conversation_id(),
        "attempt": attempt,
        "stream": bool(stream),
        "status": status,
        "error": error,
        "model_requested": get_active_model(),
        "model_resolved": resolved_model or get_active_model(),
        "provider": actual_provider or selection_info.get("provider"),
        "provider_slug": selection_info.get("provider_slug"),
        "provider_source": "response" if actual_provider else "selection",
        "endpoint": selection_info.get("endpoint"),
        "quantization": selection_info.get("quantization"),
        "selection_mode": selection_info.get("mode"),
        "image_count": int(image_count),
        "latency_ms": int(latency_ms),
        "tokens": tokens,
        "cache_hit_rate": (cached_tokens / prompt_tokens) if prompt_tokens else 0.0,
        "cost_actual": _fnum(actual_cost),
        "cost_modelled": (modelled or {}).get("total"),
        "cost_breakdown_modelled": modelled,
        "cost_details": usage.get("cost_details") or {},
        "pricing_snapshot": pricing,
        "expected_cost": selection_info.get("expected_cost"),
        "blended_per_1m": (
            (float(_fnum(actual_cost)) / int(_fnum(tokens.get("total_tokens")) or 1)) * 1e6
            if _fnum(actual_cost) and _fnum(tokens.get("total_tokens"))
            else None
        ),
    }
    record_usage(row)
    if status == "success":
        if tokens:
            _last_usage_by_model[resolved_model or get_active_model()] = dict(tokens)
        endpoint = selection_info.get("endpoint")
        if endpoint:
            _last_endpoint_by_model[get_active_model()] = {"slug": endpoint, "ts": time.time()}
    if status == "success" and generation_id:
        try:
            asyncio.get_running_loop().create_task(reconcile_generation(generation_id, _openrouter_api_key()))
        except RuntimeError:
            pass


def _build_user_content(message: str, image_data: str | list | None) -> Any:
    """Build the user message content for OpenRouter — text-only, or multimodal
    (text + one or more attached images) when `image_data` carries data URL(s).

    ASK-AI IMAGE ATTACHMENT (user mandate 2026-09-23, Mods_to_make.md "Now"):
    the image viewer's "Ask AI" pane can attach the image itself so the AI can
    LOOK at it directly. `image_data` is a data URL like
    "data:image/jpeg;base64,..." (already downscaled client-side) — or, since
    the COMPARISON FEEDBACK feature (user request 2026-09-24), a LIST of data
    URLs so BOTH experiment images can ride along in one message. OpenRouter's
    vision format is a content LIST: [{"type": "text", ...}, {"type":
    "image_url", ...}]. Text-only chats are unchanged (a plain string).
    """
    text = message or ""
    urls = image_data if isinstance(image_data, list) else ([image_data] if image_data else [])
    urls = [str(u) for u in urls if u and str(u).startswith("data:image/")]
    if not urls:
        return text
    content: list[dict[str, Any]] = [{"type": "text", "text": text}]
    for u in urls:
        content.append({"type": "image_url", "image_url": {"url": u}})
    return content


def _prompt_content_text(content: Any) -> str:
    """Render one message's content as plain text for the Prompt Viewer.

    PROMPT VIEWER (user request 2026-09-26): a message's content is normally a
    string, but a multimodal user message (Ask-AI / comparison feedback) is a
    LIST of {"type": "text"|"image_url"} parts. The viewer shows the text and a
    short note for each attached image — the base64 data URL itself is never
    dumped (it would be unreadable and enormous).
    """
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        chunks: list[str] = []
        images = 0
        for part in content:
            if not isinstance(part, dict):
                chunks.append(str(part))
                continue
            if part.get("type") == "text":
                chunks.append(str(part.get("text") or ""))
            elif part.get("type") == "image_url":
                images += 1
        text = "\n".join(c for c in chunks if c)
        if images:
            text += f"\n\n[{images} attached image(s) — image data omitted from this view]"
        return text
    return str(content)


async def _attached_app_state() -> str:
    """Attach the LIVE pod + queue state at the START of every turn (free).

    USER DECISION 2026-11-30: this satisfies the plan-refresh gate without an
    extra model round, so the model never has to end its turn on a state fetch
    (saving a full ~25k-token call) and the app never aborts a plan mid-stream
    and re-asks (the "another request after it tries to plan" fragility).
    """
    try:
        from backend.context_fetchers import run_fetches
        text, _receipts = await run_fetches([{"pod_state": ""}, {"queue_state": ""}], {})
        return text or ""
    except Exception as exc:
        logger.warning("[Assistant] Could not attach live app state (%s) — the model can still fetch it.", exc)
        return ""


def _stepped_history_window(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The slice of the chat history to send with this request.

    PROMPT-CACHE STABILITY (user request 2026-12-13): a plain "last 12 messages"
    window drops the oldest message every turn, so everything after the system
    prompt shifts and the provider's prompt cache misses. This window keeps
    between 12 and 23 of the most recent messages and trims in blocks of 12, so
    the first kept message only changes every 6 turns and the whole history
    prefix stays byte-identical in between. If the first kept message is an
    assistant message it is skipped (the same way every turn, so the prefix
    stays stable).
    """
    n = len(history)
    start = (max(0, n - 12) // 12) * 12
    if start < n and str((history[start] or {}).get("role", "")) == "assistant":
        start += 1
    window = history[start:]
    logger.info(
        "[Assistant] History window: sending messages %d..%d of %d (prefix stable since message %d).",
        start + 1 if window else 0, n, n, start + 1 if window else 0,
    )
    return window


async def chat(
    message: str,
    history: list[dict[str, str]],
    ui_state: dict[str, Any] | None = None,
    image_data: str | None = None,
) -> dict[str, Any]:
    """Send one assistant turn to OpenRouter. Returns {reply, actions}.

    Wrapper (user request 2026-12-13): if the AI started a pod early this turn and
    the turn ends without a generation plan (no plan, an error, a cancel), that pod
    is terminated at once — see agent_loop.early_pod_turn_end."""
    begin_turn_selection()
    _turn_started = time.time()
    _plan_out: Any = None
    _why = "the turn ended without a plan"
    try:
        _res = await _chat_inner(message, history, ui_state, image_data)
        _plan_out = (_res or {}).get("plan") if isinstance(_res, dict) else None
        return _res
    except BaseException as exc:
        _why = f"the turn ended with {type(exc).__name__}"
        raise
    finally:
        await _early_pod_turn_end_safe(_turn_started, _plan_out, _why)


async def _early_pod_turn_end_safe(turn_started: float, plan: Any, why: str) -> None:
    """Run the early-pod turn-end rule without ever letting it raise."""
    try:
        from backend.agent_loop import early_pod_turn_end
        await asyncio.shield(early_pod_turn_end(turn_started, plan, why))
    except BaseException as exc:  # includes a cancel arriving while we clean up
        logger.warning("[Assistant] Early-pod turn-end check did not finish cleanly: %s", exc)


async def _chat_inner(
    message: str,
    history: list[dict[str, str]],
    ui_state: dict[str, Any] | None = None,
    image_data: str | None = None,
) -> dict[str, Any]:
    """The real chat() body (see chat)."""
    # FRESH KEY READ (fix 2026-09-24, Mods_to_make.md line 9): the key comes
    # from dist\.env re-read per request, so an edited key lands without a
    # restart and a stale Windows-env value can never shadow the file.
    _api_key = _openrouter_api_key()
    if not _api_key and _ai_router.needs_openrouter_key():
        logger.warning("[Assistant] Chat requested but OPENROUTER_API_KEY is not set in .env.")
        raise RuntimeError("OPENROUTER_API_KEY is not set. Add it to .env (get a key at openrouter.ai/keys).")

    # TIER 0 (context-fetch redesign, user-approved plan 2026-09-25): behavioral
    # rules ONLY. All app data (knowledge manual, guidelines, model library, pod
    # state, queue, logs, taste profile) is FETCHED by the model via
    # ```context-fetch blocks — see the fetch loop below.
    # PROMPT VIEWER (user request 2026-09-26): build the system prompt as its
    # NAMED pieces so the dashboard can show each one collapsibly. Joining them
    # is byte-identical to the old single build_system_prompt() call.
    _sys_parts = build_system_prompt_parts()
    system = "".join(text for _label, text in _sys_parts)
    # LOG-TAIL POLICY: record the user's message (kept for the logs_tail fetcher
    # and diagnostics; the snapshot is no longer auto-attached to the prompt).
    if session_ctx.current():
        A.snapshot_user_message = message or ""
    # VISUAL ANALYSIS PROTOCOL (cache-friendly, user decision 2026-09-25): the
    # protocol rides on the USER-message side (not the SYSTEM message) so the
    # static Tier 0 prefix stays byte-identical for the provider's prompt cache.
    user_text = message
    if image_data:
        user_text = message + "\n\n" + _visual_analysis_protocol()
    _two_stage_on, _pw_rc, _active_has_own_pw = _resolve_plan_writer()
    _nb_cfg = _find_nano_banana_config()
    _subagents_note = _subagents_runtime_note(_pw_rc, _nb_cfg)
    if _subagents_note:
        user_text = user_text + _subagents_note
    _hist = turn_guard.slim_history(_stepped_history_window(history))
    _state_text = await _attached_app_state()
    if _state_text:
        user_text = user_text + "\n\nLIVE APP STATE (attached by the app at the start of this turn; do NOT fetch pod_state or queue_state):\n" + _state_text
    user_text = user_text + turn_guard.plan_states_note(_hist)
    messages = [
        {"role": "system", "content": system},
        *_hist,
        {"role": "user", "content": _build_user_content(user_text, image_data)},
    ]
    # PROMPT VIEWER (user request 2026-09-26): a human label for EVERY message,
    # aligned 1:1 with `messages`, so the dashboard can show the exact prompt as
    # collapsible, named pieces. Kept in lockstep with every append below.
    _prompt_labels: list[str] = ["System prompt"]
    for _i, _h in enumerate(_hist):
        _prompt_labels.append(f"History — {_h.get('role', '?')} (turn {_i + 1})")
    _prompt_labels.append("Your message" + (" + attached image(s)" if image_data else ""))
    if image_data:
        _attach_count = len(image_data) if isinstance(image_data, list) else 1
        _attach_chars = sum(len(u) for u in image_data) if isinstance(image_data, list) else len(image_data)
        logger.info("[Assistant] Chat carries %d ATTACHED IMAGE(S) (%d chars of data-URL) so the AI can look at them directly.", _attach_count, _attach_chars)
    _log_payload_size(system, messages)
    # ENDPOINT SELECTION (user request 2026-11-01): resolve the provider
    # endpoint for THIS request from the active selection and the expected token
    # mix, then pin it in the payload. AUTO picks the cheapest usable endpoint;
    # PINNED uses the user's choice. An empty provider object means "let
    # OpenRouter route" (catalogue unavailable) so chat never breaks.
    _image_count = len(image_data) if isinstance(image_data, list) else (1 if image_data else 0)
    _turn_id = uuid.uuid4().hex
    _selection = get_active_selection()
    _provider_obj, _selection_info = await _resolve_provider_for_request(
        messages, _image_count, stream=False, api_key=_api_key, selection=_selection,
    )
    payload = {
        "model": get_active_model(),
        "messages": messages,
        "temperature": _creative_temperature(),
        "usage": {"include": True},
        **_reasoning_effort_payload(),
    }
    if _provider_obj:
        payload["provider"] = _provider_obj
    _eng_name, _eng_model = _engine_for_log(bool(_image_count))
    logger.info(
        "[Assistant] Sending chat to %s (model=%s, endpoint=%s, mode=%s, %d turns of history, user message: %.80s).",
        _eng_name, _eng_model, _selection_info.get("endpoint") or "(auto)", _selection_info.get("mode"), len(history), message,
    )

    # OpenRouter sometimes returns HTTP 200 with an error BODY instead of a
    # completion (e.g. free models report "upstream overloaded" this way).
    # Retry those transient failures a couple of times, then surface a
    # plain-English message.
    last_error = "unknown error"
    _invalid_retries = 0  # up to two polite "your block was broken" retries per chat turn
    retried_empty = False         # one polite "your reply was EMPTY" retry per chat turn
    _web_tool_calls = 0           # read-only web-tool calls this turn (capped at 3)
    _fetch_rounds = 0             # context-fetch rounds this turn (capped at 8)
    _sent_items: dict[str, set[str]] = {}  # per-fetcher item keys already sent (dedupe)
    _fetch_finalize_forced = False       # set once we have forced a final, fetch-free answer
    _fetch_no_progress = False           # set when a fetch round added nothing new (stop fetching)
    _size_track: dict[str, int] = {}     # previous call size, for the cut-off warning
    _all_receipts: list[dict[str, Any]] = []
    # Mods_to_make.md line 5 (2026-09-27): the raw TEXT of each fetch round, so the
    # caller can persist the RESULTS into the conversation history for later turns.
    _fetch_results_texts: list[str] = []
    _stage1_healthy_parts: list[str] = []
    # Mods_to_make.md line 23 (2026-10-02): exact token usage from OpenRouter.
    _last_usage: dict[str, Any] = {}
    _turn_fetch_keys: set[str] = set(_PLAN_REFRESH_KEYS if _state_text else ())   # state attached at turn start
    _plan_refresh_corrected = False      # one corrective "re-read pod/queue" round per turn
    _plan_blocked_reason = ""            # non-empty when the plan was refused (plan-refresh gate)
    async with _ai_router.make_client(90.0) as client:
        # NETWORK-RETRY loop. In-turn round-trips (context-fetch / web-tool /
        # JSON retry / empty retry) decrement `attempt` before continuing so
        # they do NOT consume the 3 network retry attempts (context-fetch
        # redesign: the old shared counter capped in-turn rounds at ~2).
        attempt = 0
        _req_n = 0   # model replies received this turn (the phrase refusal check needs it)
        while attempt < 3:
            attempt += 1
            _t0 = time.monotonic()
            latency_ms = 0
            try:
                resp = await client.post(
                    OPENROUTER_URL,
                    json=payload,
                    headers={"Authorization": f"Bearer {_api_key}"},
                )
                latency_ms = int((time.monotonic() - _t0) * 1000)
            except httpx.TimeoutException as exc:
                last_error = f"the AI service timed out (attempt {attempt}/3)"
                logger.warning("[Assistant] OpenRouter attempt %d/3 timed out: %s", attempt, exc)
                if attempt < 3:
                    await asyncio.sleep(2 * attempt)
                    continue
                _record_call_usage(None, _selection_info, attempt=attempt, turn_id=_turn_id, latency_ms=int((time.monotonic() - _t0) * 1000), stream=False, image_count=_image_count, status="error", error=last_error)
                raise RuntimeError(
                    f"The AI model ({get_active_model()}) is taking too long to respond ({last_error}). "
                    "Try again in a moment, or pick a different model in the assistant settings."
                )
            except httpx.HTTPError as exc:
                last_error = f"network error reaching the AI service (attempt {attempt}/3): {exc}"
                logger.warning("[Assistant] OpenRouter attempt %d/3 network error: %s", attempt, exc)
                if attempt < 3:
                    await asyncio.sleep(2 * attempt)
                    continue
                _record_call_usage(None, _selection_info, attempt=attempt, turn_id=_turn_id, latency_ms=int((time.monotonic() - _t0) * 1000), stream=False, image_count=_image_count, status="error", error=last_error)
                raise RuntimeError(
                    f"Could not reach the AI service ({last_error}). Check your internet connection and try again."
                )
            if resp.status_code != 200:
                logger.error("[Assistant] OpenRouter returned HTTP %d (expected 200). Body: %s", resp.status_code, resp.text[:800])
                _record_call_usage({"error": resp.text[:300]}, _selection_info, attempt=attempt, turn_id=_turn_id, latency_ms=latency_ms, stream=False, image_count=_image_count, status="error", error=f"HTTP {resp.status_code}")
                raise RuntimeError(f"OpenRouter error {resp.status_code}: {resp.text[:300]}")
            data = resp.json()
            _last_usage = _add_usage(_last_usage, data.get("usage"))
            if "error" in data:
                err = data.get("error") or {}
                last_error = err.get("message", str(err)) if isinstance(err, dict) else str(err)
                logger.warning("[Assistant] OpenRouter attempt %d/3 reports an error: %s", attempt, last_error)
                _record_call_usage(data, _selection_info, attempt=attempt, turn_id=_turn_id, latency_ms=latency_ms, stream=False, image_count=_image_count, status="error", error=last_error)
                if attempt < 3:
                    await asyncio.sleep(2 * attempt)
                continue
            _apply_usage_meta(_last_usage, data, _selection_info)
            turn_guard.note_call_size(_size_track, messages, data.get("usage"), data.get("model") or get_active_model())
            _record_call_usage(data, _selection_info, attempt=attempt, turn_id=_turn_id, latency_ms=latency_ms, stream=False, image_count=_image_count)
            try:
                msg = data["choices"][0]["message"]
                reply = msg.get("content") or ""
            except (KeyError, IndexError):
                logger.error("[Assistant] Unexpected OpenRouter response shape: %s", str(data)[:500])
                raise RuntimeError("OpenRouter returned an unexpected response.")
            _req_n += 1
            reply, _coded = _strip_refusal_code(reply)
            if _coded:
                logger.info("[Assistant] Reply of model request %d started with the refusal code %s (stripped).", _req_n, REFUSAL_CODE)
            # Capture the model's reasoning/thinking (OpenRouter reasoning
            # models return it in message.reasoning or message.reasoning_content).
            reasoning = msg.get("reasoning") or msg.get("reasoning_content") or ""
            if isinstance(reasoning, list):
                reasoning = "".join(str(part) for part in reasoning)
            reasoning = str(reasoning).strip()
            # FULL REASONING LOG (user mandate 2026-11-25): every round, in full.
            if reasoning:
                logger.info("[Assistant] ===== AI BEHAVIOR (turn) =====")
                logger.info("[Assistant] AI THINKING (%d chars):\n%s", len(reasoning), reasoning)
                logger.info("[Assistant] ===== END AI THINKING =====")
            clean_reply, actions, invalid_block, json_error, plan, _raw_plan = _extract_actions(reply)
            logger.info("[Assistant] Reply received (%d characters, %d proposed action(s), %d plan step(s), %d reasoning chars) on attempt %d.", len(clean_reply), len(actions), len(plan), len(reasoning), attempt)
            # CONTEXT-FETCH LOOP (context-fetch redesign, user-approved plan
            # 2026-09-25): if the model emitted a ```context-fetch block, execute
            # the fetchers LOCALLY (no AI, no cost), append the results as a user
            # message, and re-call the model. Capped at 8 rounds per turn (a
            # generous anti-ping-pong guard, NOT an information cap).
            #
            # DEDUPE, NOT BLOCKING (user mandate 2026-09-26): repeats are NEVER
            # blocked — the app DEDUPES instead (a repeated fetch only returns
            # items not already sent this turn, via _sent_items). The ONLY guard
            # left is the 8-round cap: at the cap, if the reply carries no
            # plan/actions, the app FORCES one final, fetch-free answer so a plan
            # is always produced.
            _reply_wo_fetch, _fetches = _extract_context_fetches(reply)
            if _fetches:
                _round_keys = _fetch_keys_of(_fetches)
                _state_override = bool(_round_keys & _PLAN_REFRESH_KEYS)
                if not _fetch_finalize_forced and _fetch_rounds < 8 and (not _fetch_no_progress or _state_override):
                    _fetch_rounds += 1
                    results, receipts = await _run_context_fetches(_fetches, _sent_items)
                    _all_receipts.extend(receipts)
                    _turn_fetch_keys |= _round_keys
                    _fetch_results_texts.append(results)
                    _fetch_no_progress = _fetch_round_had_no_progress(receipts) and not _state_override
                    if _state_override:
                        logger.info("[ContextFetch] the round carried pod_state/queue_state — executed even though an earlier round added nothing new.")
                    logger.info("[ContextFetch] round %d/8: executed %d fetch(es); feeding results back to the model.", _fetch_rounds, len(_fetches))
                    messages.append({"role": "assistant", "content": reply})
                    _prompt_labels.append(f"AI reply — before fetch (round {_fetch_rounds})")
                    messages.append({"role": "user", "content": _fetch_results_message(results)})
                    _prompt_labels.append(f"Context-fetch results (round {_fetch_rounds})")
                    attempt -= 1
                    continue
                # Cap reached: strip the fetch block; keep any plan/actions the
                # reply also carried. If it carried neither, force ONE final
                # answer so a plan is always produced.
                reply = _reply_wo_fetch
                clean_reply, actions, invalid_block, json_error, plan, _raw_plan = _extract_actions(reply)
                if not actions and not plan and not _fetch_finalize_forced:
                    _fetch_finalize_forced = True
                    _why = ("your last fetch round added nothing new" if _fetch_no_progress
                            else "you have used all 8 fetch rounds")
                    logger.warning("[ContextFetch] forcing a final answer (%s) — the reply had no plan/actions.", _why)
                    messages.append({"role": "assistant", "content": _reply_wo_fetch})
                    _prompt_labels.append("AI reply — fetch cap reached")
                    # The live state goes up front, so nothing has to reopen lookups.
                    _final_state = await _attached_app_state()
                    if _final_state:
                        _turn_fetch_keys |= _PLAN_REFRESH_KEYS
                    messages.append({"role": "user", "content": (
                        f"You may NOT fetch again ({_why}). Give your FINAL answer NOW — include "
                        "the app-plan (or app-actions) block if you propose changes. Do NOT emit "
                        "another ```context-fetch block."
                        + ("\n\nLIVE APP STATE (read just now):\n" + _final_state if _final_state else "")
                    )})
                    _prompt_labels.append("Instruction — final answer, no more fetches")
                    attempt -= 1
                    continue
                if _fetch_finalize_forced and not actions and not plan and not clean_reply.strip():
                    logger.warning("[ContextFetch] the AI asked for lookups again after its final-answer instruction - ending the turn.")
                    reply = clean_reply = _LOOKUP_LOOP_NOTE
            # READ-ONLY WEB-TOOL LOOP (2026-08-27): if the model emitted a
            # ```web-tool block, execute it server-side (NO approval — read-only
            # lookups only), append the results as a user message, and re-call
            # the model. Capped at 3 tool calls per turn to bound cost/latency.
            # State-changing actions still go through app-actions + approval.
            if _web_tool_calls < 3 and not _fetch_finalize_forced:
                _clean, tools = _extract_web_tools(reply)
                if tools:
                    _web_tool_calls += 1
                    results = await _run_web_tools(tools)
                    logger.info("[Assistant] Executed %d read-only web-tool call(s) (turn total %d/3); feeding results back to the model.", len(tools), _web_tool_calls)
                    messages.append({"role": "assistant", "content": reply})
                    _prompt_labels.append("AI reply — before web lookup")
                    messages.append({"role": "user", "content": (
                        "Web tool results (read-only, already executed for you):\n\n"
                        + (results or "(no results)")
                        + "\n\nUse these results to answer the user. You may emit another "
                        "```web-tool block if you need one more lookup, or give your final "
                        "answer now (with any app-actions block if you propose changes)."
                    )})
                    _prompt_labels.append("Web-tool results")
                    attempt -= 1
                    continue
            # Whatever web-tool block is left here is not going to be run.
            clean_reply = _strip_unrun_web_tools(clean_reply, actions, plan)
            reply = _strip_unrun_web_tools(reply, actions, plan)
            if invalid_block and _invalid_retries < 2:
                # Up to TWO polite retries: tell the model what was wrong and ask
                # it to resend the SAME proposals corrected.
                _invalid_retries += 1
                _is_job_check = str(json_error or "").startswith(PLAN_JOB_CHECK_MARKER)
                logger.warning("[Assistant] Asking the model to resend its actions block - retry %d of 2 (%s: %s).", _invalid_retries, "job check" if _is_job_check else "invalid JSON", json_error)
                messages.append({"role": "assistant", "content": reply})
                _prompt_labels.append("AI reply — invalid block")
                messages.append({"role": "user", "content": _job_check_retry_text(json_error) if _is_job_check else (
                    "Your previous reply ended with an app-actions or app-plan block that could not be used"
                    + (f" — it was NOT valid JSON (the parser said: {json_error})" if json_error else " — it was valid JSON but did NOT follow the required shape (ONE JSON object whose top-level key is \"actions\" or \"plan\" and whose value is a LIST of step objects; never invented top-level keys like app_plan / launch_pod / model_queue_downloads / comfyui_workflow_build)")
                    + ", so it was dropped. Send your reply again: "
                    "keep the same explanation and the same proposals, and make sure the "
                    + (
                        "```app-plan fenced block contains exactly ONE complete JSON object like "
                        '{"plan": [ {"step": 1, "action": {"type": "<action type>", ...}, "note": "..."} ]} '
                        "— every step carries an action object with a type; NEVER Markdown headings (#) "
                        "or YAML lists inside the block, and no text after the final closing brace."
                        if _raw_plan
                        else "app-actions fenced block contains exactly ONE complete JSON object like "
                        '{"actions": [ ... ]} with no text and no extra braces after the final closing brace.'
                    )
                    + " TWO COMMON CAUSES — CHECK BOTH: (1) the JSON was INCOMPLETE — a missing "
                    "closing brace or bracket, i.e. the block was cut off before the object closed. "
                    "Count every { and [ and make sure each has its matching } or ]; the object must "
                    "end with the plan array closed, then the top-level object closed. "
                    '(2) a literal double-quote character (") inside a prompt/note/url string value, '
                    "which terminates the JSON string early. REWRITE every string value so it contains "
                    "NO double-quote characters at all — use single quotes or parentheses for emphasis."
                )})
                _prompt_labels.append("Retry instruction — fix the JSON block")
                attempt -= 1
                continue
            if invalid_block:
                logger.error("[Assistant] Actions block STILL invalid after 2 retries (%s) — returning the reply WITHOUT actions.", json_error)
            # GUARDS REMOVED (user mandate 2026-09-24): the plan-or-actions guard
            # and the prose-without-plan guard were DELETED at the user's
            # explicit request. They misfired on feedback episodes, brainstorms,
            # and questions — seen live 2026-09-23 19:47: the guard swallowed 6
            # edit_guidelines approval cards and converted the turn into a
            # generation plan, so the user could never approve the edits. The
            # AI's own plan-format rules are the only enforcement now; a botched
            # reply is shown to the user exactly as the AI wrote it.
            # EMPTY-REPLY GUARD (seen live 2026-08-25): some models return
            # reasoning but zero visible content. One polite retry asking for
            # the actual answer.
            if not clean_reply.strip() and not actions and not plan and not retried_empty and not _coded:
                retried_empty = True
                logger.warning("[Assistant] Reply was EMPTY (%d reasoning chars, no text/actions) — asking the model to send its actual answer.", len(reasoning))
                messages.append({"role": "assistant", "content": reply})
                _prompt_labels.append("AI reply — empty")
                messages.append({"role": "user", "content": (
                    "Your previous reply contained only hidden reasoning and NO visible answer. "
                    "Send your full reply again as normal visible text the user can read "
                    "(plus the app-actions or app-plan block if you are proposing changes)."
                )})
                _prompt_labels.append("Retry instruction — send a visible answer")
                attempt -= 1
                continue
            # PLAN-REFRESH GATE (user mandate 2026-11-27): a plan that launches a
            # pod or spends money must be built on a SAME-TURN read of the live pod
            # + queue state. If not, give the model ONE corrective round; if it
            # still is not, REFUSE the plan so the run never starts (no relaunch of
            # a running pod, no double billing). `_turn_fetch_keys` holds EVERY
            # fetcher read so far this turn (any order).
            if plan and _plan_has_pod_billing_action(plan) and not _plan_refresh_satisfied(_turn_fetch_keys):
                if not _plan_refresh_corrected:
                    _plan_refresh_corrected = True
                    logger.warning(
                        "[Assistant] Plan carries a pod/billing step but this turn did not end on a "
                        "pod_state+queue_state read — asking the model to re-read and re-send (one corrective round)."
                    )
                    messages.append({"role": "assistant", "content": reply})
                    _prompt_labels.append("AI reply — plan without a fresh pod/queue read")
                    messages.append({"role": "user", "content": _plan_refresh_instruction()})
                    _prompt_labels.append("Instruction — re-read pod/queue, re-send plan")
                    attempt -= 1
                    continue
                logger.error(
                    "[Assistant] Plan STILL lacks a same-turn pod_state+queue_state read — refusing the plan so the run never starts."
                )
                _plan_blocked_reason = (
                    "The app refused this plan: it launches a pod or generates without first re-reading "
                    "the live pod and queue state in this same turn. Re-reading is required so a plan can "
                    "never relaunch a pod that is already running (double cost). Ask the AI to try again."
                )
                plan = []
                actions = []
            _log_ai_behavior(clean_reply, reasoning, actions, plan)
            _scan_reply_for_confusion(clean_reply)
            record_thinking(reasoning, clean_reply)
            if _coded and (plan or actions):
                logger.warning("[Assistant] The reply carries the refusal code AND a plan/actions block - code stripped, NOT treated as declined.")
            _src = _refusal_source(reply, _coded, _req_n, bool(plan or actions))
            turn_guard.record_plan(message, plan)
            result: dict[str, Any] = {
                "reply": clean_reply,
                "refused": bool(_src),
                "refusal_source": _src,
                "actions": actions,
                "plan": plan,
                "plan_blocked": bool(_plan_blocked_reason),
                "plan_blocked_reason": _plan_blocked_reason,
                "reasoning": reasoning,
                "usage": _last_usage,
                "selection": _selection_info,
                "fetch_receipts": _all_receipts,
                # Mods_to_make.md line 5 (2026-09-27): the raw TEXT of every fetch
                # round this turn, so the frontend can persist the RESULTS (not just
                # the receipts) into the conversation history — the AI then sees the
                # data it already received on later turns and does not re-fetch it.
                "fetch_results": [turn_guard.lookup_notes(t) for t in _fetch_results_texts],
                # PROMPT VIEWER (user request 2026-09-26): the exact prompt sent
                # to the model on the FINAL call of this turn, as labeled,
                # collapsible pieces. `model` names the model used.
                "model": get_active_model(),
                "prompt_parts": (
                    [
                        {"label": _lbl, "role": "system", "content": _txt}
                        for _lbl, _txt in _sys_parts
                    ]
                    + [
                        {
                            "label": _lbl,
                            "role": _m.get("role", ""),
                            "content": _prompt_content_text(_m.get("content")),
                        }
                        for _lbl, _m in zip(_prompt_labels[1:], messages[1:])
                    ]
                ),
            }
            # 2026-09-08: NEVER drop a plan silently. If a plan block was present
            # but still unparseable after the repair + retry, pass the raw block
            # text through so the dashboard can show a visible error card instead
            # of nothing (a dropped plan = no approval card = the user can't
            # approve — the exact bug the user reported).
            if _raw_plan:
                result["raw_plan"] = _raw_plan
                result["plan_dropped"] = True
            return result

    raise RuntimeError(
        f"The AI model ({get_active_model()}) is overloaded or unavailable right now ({last_error}). "
        "Try again in a moment, or pick a different model in the assistant settings."
    )


_HANDOFF_CMD_RE = re.compile(r"```handoff-plan-writer\s*```", re.DOTALL | re.IGNORECASE)
_HANDOFF_NB_RE = re.compile(r"```handoff-nano-banana\s*([\s\S]*?)```", re.IGNORECASE)
_PLAN_NOTES_RE = re.compile(r"```plan-notes\s*.*?```", re.DOTALL | re.IGNORECASE)

_REFUSAL_PHRASES = (
    "i cannot", "i can't", "unable to", "against my", "cannot fulfill",
    "cannot generate", "cannot create", "inappropriate content", "explicit sexual",
    "won't finish", "stopped partway", "non-explicit",
)


def _find_nano_banana_config() -> Optional[dict]:
    try:
        from backend.ai_engines import store as _ai_store
        for cfg in (_ai_store.load().get("configs") or []):
            if not isinstance(cfg, dict):
                continue
            for role_key in ("thinking", "looking"):
                rc = cfg.get(role_key)
                if isinstance(rc, dict) and rc.get("engine") == "gemini_web":
                    return cfg
        return None
    except Exception:
        return None


def _resolve_plan_writer() -> tuple[bool, Optional[dict], bool]:
    """(on, role, chosen_by_user) from the ONE Plan Writer setting shared by all configurations."""
    try:
        from backend.ai_engines import store as _ai_store
        pw = _ai_store.get_plan_writer()
        explicit = bool(pw.pop("explicit", False))
        if pw.pop("enabled", False) and pw.get("engine") and pw.get("model"):
            return True, pw, explicit
        return False, None, False
    except Exception as exc:
        logger.warning("[Assistant] Plan-Writer: could not read the setting, running without it: %s", exc)
        return False, None, False


def _is_two_stage_active() -> tuple[bool, Optional[dict]]:
    on, pw_rc, _ = _resolve_plan_writer()
    return on, pw_rc


def _subagents_runtime_note(pw_rc: Optional[dict], nb_cfg: Optional[dict]) -> str:
    if not pw_rc and not nb_cfg:
        return ""
    lines = ["\n\n[AVAILABLE SUBAGENTS]"]
    if pw_rc:
        pw_model = str(pw_rc.get("model") or "").strip() or "configured model"
        lines.append(
            f"- Plan Writer ({pw_model}): Optional subagent for writing the final technical image or video prompt "
            "and ```app-plan``` JSON (especially for explicit adult prompts or when delegating final prompt and plan "
            "assembly). To use it, finish normal context fetches and concept selection, then end the turn with "
            "```handoff-plan-writer``` on its own fenced line without waiting for the user to say Continue. You may "
            "also write the prompt and ```app-plan``` JSON directly yourself whenever that is the better choice."
        )
    if nb_cfg:
        lines.append(
            "- Nano Banana (Gemini Web): Optional subagent for creating images directly through the user's "
            "Gemini Web browser without booting a RunPod pod or spending GPU money. To invoke it, emit ONE single "
            "fenced ```handoff-nano-banana``` JSON block containing `prompt` (and optional `reference_image`, "
            "`model_mode`, `new_chat` defaulting to true). This single command automatically opens Chrome, sets up "
            "the Gemini Web app, runs the generation through full-resolution download, and displays the image in "
            "the Outputs panel — no approval card needed."
        )
    return "\n".join(lines)


def _looks_like_refusal(reply: str) -> bool:
    """Return True if reply contains refusal phrases (used to avoid polluting assistantHistory)."""
    if not reply:
        return False
    low = reply.lower()
    if "```app-plan" in low or "```app-actions" in low:
        return False
    return any(p in low for p in _REFUSAL_PHRASES)


def _is_stage1_refusal(reply: str, req_n: int) -> bool:
    if req_n < 3 or not reply:
        return False
    low = reply.lower()
    if "```app-plan" in low or "```app-actions" in low or "```context-fetch" in low or "```handoff-plan-writer" in low:
        return False
    return any(p in low for p in _REFUSAL_PHRASES)


def _refusal_source(reply: str, coded: bool, req_n: int, has_work: bool) -> str:
    """"code", "phrase" or "" - how the turn's final reply declined, if it did."""
    if has_work:
        return ""
    if coded:
        return "code"
    return "phrase" if _is_stage1_refusal(reply, req_n) else ""


def _strip_refusal_text(text: str) -> str:
    """Remove fenced handoff/fetch/notes blocks and any paragraph or sentence containing refusal phrases."""
    if not text:
        return ""
    cleaned = re.sub(r"```(?:context-fetch|handoff-plan-writer|plan-notes)\b[\s\S]*?```", "", text)
    kept_paras: list[str] = []
    for para in cleaned.split("\n\n"):
        para_s = para.strip()
        if not para_s:
            continue
        sentences = re.split(r"(?<=[.!?])\s+", para_s)
        kept_sents = [s for s in sentences if s.strip() and not any(p in s.lower() for p in _REFUSAL_PHRASES)]
        if kept_sents:
            kept_paras.append(" ".join(kept_sents))
    return "\n\n".join(kept_paras).strip()


async def chat_stream(
    message: str,
    history: list[dict[str, str]],
    ui_state: dict[str, Any] | None = None,
    image_data: str | None = None,
    conversation_id: str | None = None,
) -> Any:
    """Stream one assistant turn (wrapper — see _chat_stream_inner).

    EARLY POD STOP RULE (user request 2026-12-13): when the AI started a pod early
    this turn and the turn ends WITHOUT a generation plan (no plan, a plan without
    generation, an error, a user cancel, an exception), the pod is terminated at
    once. It never fires when a generation plan was handed over."""
    begin_turn_selection()
    _turn_started = time.time()
    _plan_out: Any = None
    _why = "the turn ended without a plan"
    try:
        async for evt in _chat_stream_inner(message, history, ui_state, image_data, conversation_id):
            if isinstance(evt, dict):
                if evt.get("type") == "done":
                    _plan_out = evt.get("plan")
                elif evt.get("type") == "error":
                    _why = "the AI turn failed: " + str(evt.get("message") or "")[:120]
            yield evt
    except GeneratorExit:
        _why = "the user cancelled the turn (the stream was closed)"
        raise
    except BaseException as exc:
        _why = f"the turn ended with {type(exc).__name__}"
        raise
    finally:
        await _early_pod_turn_end_safe(_turn_started, _plan_out, _why)


async def _chat_stream_inner(
    message: str,
    history: list[dict[str, str]],
    ui_state: dict[str, Any] | None = None,
    image_data: str | None = None,
    conversation_id: str | None = None,
) -> Any:
    """Stream one assistant turn to OpenRouter as Server-Sent Events.

    Yields dicts with a "type" field:
      - {"type": "status", "message": "..."}  — connection/attempt progress
      - {"type": "reasoning", "delta": "..."} — live reasoning text as it streams
      - {"type": "content", "delta": "..."}   — live reply text as it streams
      - {"type": "done", "reply": str, "actions": [...], "plan": [...], "reasoning": str}
      - {"type": "error", "message": str}     — a fatal error (no retry)
    """
    _active_thinking = (_ai_router.active_config().get("thinking") or {})
    if (_active_thinking.get("engine") or "") == "gemini_web":
        from backend.nano_banana_browser import generate_image as _nb_generate_image

        _nb_mode = _active_thinking.get("model") or None
        if _nb_mode == "nano-banana":
            _nb_mode = None
        res = await _nb_generate_image(prompt=message or "", model_mode=_nb_mode, new_chat=False)
        saved_paths = [Path(p) for p in (res.get("files") or ([res["path"]] if res.get("path") else [])) if p]
        if saved_paths:
            from backend.generation_queue import generation_queue
            from backend.main import _start_warm_new_outputs, broadcast
            job = generation_queue.record_external_completed_job(
                files=[str(p) for p in saved_paths],
                prompt=message or "",
                label="Nano Banana",
            )
            _start_warm_new_outputs(saved_paths)
            await broadcast({
                "type": "generation_done",
                "data": {
                    "job_id": job["job_id"],
                    "source": "nano_banana",
                    "prompt_id": f"nano_banana_{int(time.time())}",
                    "files": [str(p) for p in saved_paths],
                    "experiment_image_ids": [],
                    "post_title": "Nano Banana",
                    "job_name": "Nano Banana",
                },
            })
        parts: list[str] = []
        txt = (res.get("text") or "").strip()
        if txt:
            parts.append(txt)
        for p in saved_paths:
            parts.append(f"\n\nDisplayed in Outputs panel: `{p.name}`")
        if not parts:
            if res.get("ok"):
                det = res.get("detected_model") or "Gemini Web"
                parts.append(f"Completed with Nano Banana ({det}).")
            else:
                err = res.get("error") or "Nano Banana could not generate a response. Make sure Chrome is open and signed into Gemini."
                parts.append(f"Nano Banana error: {err}")
        elif not res.get("ok"):
            err = res.get("error") or "Unknown error"
            parts.append(f"\n\nNano Banana error: {err}")
        reply = "".join(parts)
        reply, _coded = _strip_refusal_code(reply)
        yield {"type": "content", "delta": reply}
        yield {"type": "done", "reply": reply, "actions": [], "plan": None, "reasoning": "",
               "refused": _coded, "refusal_source": "code" if _coded else ""}
        return

    _api_key = _openrouter_api_key()
    if not _api_key and _ai_router.needs_openrouter_key():
        logger.warning("[Assistant] Chat requested but OPENROUTER_API_KEY is not set in .env.")
        yield {"type": "error", "message": "OPENROUTER_API_KEY is not set. Add it to .env (get a key at openrouter.ai/keys)."}
        return

    # TIER 0 (context-fetch redesign, user-approved plan 2026-09-25): behavioral
    # rules ONLY. All app data is FETCHED by the model via ```context-fetch
    # blocks — see the fetch loop below.
    # PROMPT VIEWER (user request 2026-09-26): build the system prompt as its
    # NAMED pieces so the dashboard can show each one collapsibly. Joining them
    # is byte-identical to the old single build_system_prompt() call.
    _sys_parts = build_system_prompt_parts()
    system = "".join(text for _label, text in _sys_parts)
    # LOG-TAIL POLICY: record the user's message (kept for the logs_tail fetcher
    # and diagnostics; the snapshot is no longer auto-attached to the prompt).
    if session_ctx.current():
        A.snapshot_user_message = message or ""
        A.active_conversation_id = str(conversation_id or "")
    # VISUAL ANALYSIS PROTOCOL (cache-friendly, user decision 2026-09-25): the
    # protocol rides on the USER-message side (not the SYSTEM message) so the
    # static Tier 0 prefix stays byte-identical for the provider's prompt cache.
    user_text = message
    if image_data:
        user_text = message + "\n\n" + _visual_analysis_protocol()
    _two_stage_on, _pw_rc, _active_has_own_pw = _resolve_plan_writer()
    _nb_cfg = _find_nano_banana_config()
    _subagents_note = _subagents_runtime_note(_pw_rc, _nb_cfg)
    if _subagents_note:
        user_text = user_text + _subagents_note
    _hist = turn_guard.slim_history(_stepped_history_window(history))
    _state_text = await _attached_app_state()
    if _state_text:
        user_text = user_text + "\n\nLIVE APP STATE (attached by the app at the start of this turn; do NOT fetch pod_state or queue_state):\n" + _state_text
    user_text = user_text + turn_guard.plan_states_note(_hist)
    messages = [
        {"role": "system", "content": system},
        *_hist,
        {"role": "user", "content": _build_user_content(user_text, image_data)},
    ]
    # BATCHED VISION / GRACEFUL PROVIDER FALLBACK (user decision 2026-11-26): keep
    # the image message's index and its image list so a provider that rejects a
    # large image payload can be retried with fewer images.
    _image_msg_index = len(messages) - 1
    _images_for_this_call = list(image_data) if isinstance(image_data, list) else ([image_data] if image_data else [])
    _reduced_images = False
    # PROMPT VIEWER (user request 2026-09-26): a human label for EVERY message,
    # aligned 1:1 with `messages`, so the dashboard can show the exact prompt as
    # collapsible, named pieces. Kept in lockstep with every append below.
    _prompt_labels: list[str] = ["System prompt"]
    for _i, _h in enumerate(_hist):
        _prompt_labels.append(f"History — {_h.get('role', '?')} (turn {_i + 1})")
    _prompt_labels.append("Your message" + (" + attached image(s)" if image_data else ""))
    if image_data:
        _attach_count = len(image_data) if isinstance(image_data, list) else 1
        _attach_chars = sum(len(u) for u in image_data) if isinstance(image_data, list) else len(image_data)
        logger.info("[Assistant] Streaming chat carries %d ATTACHED IMAGE(S) (%d chars of data-URL) so the AI can look at them directly.", _attach_count, _attach_chars)
    _log_payload_size(system, messages)
    # ENDPOINT SELECTION (user request 2026-11-01): resolve the provider
    # endpoint for THIS request (AUTO = cheapest usable, PINNED = user's pick)
    # and pin it in the streaming payload.
    _image_count = len(image_data) if isinstance(image_data, list) else (1 if image_data else 0)
    _turn_id = uuid.uuid4().hex
    _selection = get_active_selection()
    _provider_obj, _selection_info = await _resolve_provider_for_request(
        messages, _image_count, stream=True, api_key=_api_key, selection=_selection,
    )
    payload = {
        "model": get_active_model(),
        "messages": messages,
        "stream": True,
        # Mods_to_make.md line 23 (2026-10-02): ask OpenRouter to send a final
        # chunk carrying the EXACT token usage for this call.
        "stream_options": {"include_usage": True},
        "usage": {"include": True},
        "temperature": _creative_temperature(),
        **_reasoning_effort_payload(),
    }
    if _provider_obj:
        payload["provider"] = _provider_obj
    _eng_name, _eng_model = _engine_for_log(bool(_image_count))
    logger.info(
        "[Assistant] Streaming chat to %s (model=%s, endpoint=%s, mode=%s, %d turns of history, user message: %.80s).",
        _eng_name, _eng_model, _selection_info.get("endpoint") or "(auto)", _selection_info.get("mode"), len(history), message,
    )

    last_error = "unknown error"
    _invalid_retries = 0
    retried_empty = False
    _web_tool_calls = 0           # read-only web-tool calls this turn (capped at 3)
    _fetch_rounds = 0             # context-fetch rounds this turn (capped at 8)
    _sent_items: dict[str, set[str]] = {}  # per-fetcher item keys already sent (dedupe)
    _fetch_finalize_forced = False       # set once we have forced a final, fetch-free answer
    _fetch_no_progress = False           # set when a fetch round added nothing new (stop fetching)
    _size_track: dict[str, int] = {}     # previous call size, for the cut-off warning
    _all_receipts: list[dict[str, Any]] = []
    # Mods_to_make.md line 5 (2026-09-27): the raw TEXT of each fetch round, so the
    # caller can persist the RESULTS into the conversation history for later turns.
    _fetch_results_texts: list[str] = []
    _stage1_healthy_parts: list[str] = []
    # Mods_to_make.md line 23 (2026-10-02): exact token usage from OpenRouter.
    _last_usage: dict[str, Any] = {}
    _turn_fetch_keys: set[str] = set(_PLAN_REFRESH_KEYS if _state_text else ())   # state attached at turn start
    _plan_refresh_corrected = False      # one corrective "re-read pod/queue" round per turn
    _plan_blocked_reason = ""            # non-empty when the plan was refused (plan-refresh gate)
    # PLAN-REFRESH EARLY ABORT (user report 2026-11-28, "Pod status force timing"):
    # the corrective round used to run only AFTER the WHOLE plan was generated.
    # Detect the ```app-plan fenced block STARTING in the stream instead, abort
    # the request, and re-issue with the fetch-first instruction right away.
    _early_plan_refresh = False
    _early_buf = ""
    _refusal_reroutes = 0                # content-refusal reroutes this turn (capped at 2)
    async with _ai_router.make_client(120.0) as client:
        # NETWORK-RETRY loop. In-turn round-trips (context-fetch / web-tool /
        # JSON retry / empty retry) decrement `attempt` before continuing so
        # they do NOT consume the 3 network retry attempts.
        attempt = 0
        _req_n = 0              # model requests started this turn (the chat shows one line each)
        _req_prev_attempt = 0   # attempt number of the previous loop pass (to tell a retry from a new request)
        _req_retry = 0          # network retries of the CURRENT request
        while attempt < 3:
            attempt += 1
            _t0 = time.monotonic()
            latency_ms = 0
            _stream_meta = {"id": None, "model": None, "provider": None}
            _last_call_usage = {}
            _stream_refused = False
            _gate = _RefusalCodeGate()
            # A pass whose attempt number went UP is a network retry of the same
            # request; an in-turn round-trip (fetch / web tool / re-ask) decrements
            # `attempt` first, so it lands on the same number = a NEW request.
            if _req_n and attempt > _req_prev_attempt:
                _req_retry += 1
                logger.info("[Assistant] Model request %d of this turn is being retried (network retry %d).", _req_n, _req_retry)
                yield {"type": "status", "message": "API Request...", "request_n": _req_n, "phase": "waiting", "retry": _req_retry}
            else:
                _req_n += 1
                _req_retry = 0
                logger.info("[Assistant] Model request %d of this turn started.", _req_n)
                yield {"type": "status", "message": "API Request...", "request_n": _req_n, "phase": "waiting"}
            _req_prev_attempt = attempt
            try:
                async with client.stream(
                    "POST", OPENROUTER_URL, json=payload,
                    headers={"Authorization": f"Bearer {_api_key}"},
                ) as resp:
                    if resp.status_code != 200:
                        body = (await resp.aread()).decode("utf-8", "replace")
                        logger.error("[Assistant] OpenRouter returned HTTP %d (expected 200). Body: %s", resp.status_code, body[:800])
                        _record_call_usage({"error": body[:300]}, _selection_info, attempt=attempt, turn_id=_turn_id, latency_ms=int((time.monotonic() - _t0) * 1000), stream=True, image_count=_image_count, status="error", error=f"HTTP {resp.status_code}")
                        # GRACEFUL VISION FALLBACK (user decision 2026-11-26): a
                        # provider can reject a large image payload (seen live: HTTP
                        # 404 from one provider on a big training-set audit). Retry
                        # ONCE with fewer images before giving up, and say so plainly
                        # if it still fails — never leave the audit dead with a raw
                        # provider code.
                        if _images_for_this_call and len(_images_for_this_call) > 1 and not _reduced_images:
                            _reduced_images = True
                            _images_for_this_call = _images_for_this_call[: max(1, len(_images_for_this_call) // 2)]
                            messages[_image_msg_index]["content"] = _build_user_content(user_text, _images_for_this_call)
                            logger.warning("[Assistant] Vision provider error HTTP %d — retrying with %d image(s).", resp.status_code, len(_images_for_this_call))
                            attempt -= 1
                            continue
                        if _images_for_this_call:
                            raise RuntimeError(
                                f"The image provider rejected the attached pictures (HTTP {resp.status_code}). "
                                "Attach fewer pictures at a time (about 6) and ask again, or pick a different "
                                "assistant provider in the settings."
                            )
                        raise RuntimeError(f"OpenRouter error {resp.status_code}: {body[:300]}")
                    reply_parts: list[str] = []
                    reasoning_parts: list[str] = []
                    # HEARTBEAT (speed fix 2026-09-21, seen live 17:59 run): a
                    # reasoning model can sit SILENT for 10+ minutes before the
                    # first token. Yield a "Still thinking... Ns" status every
                    # 15 s so the user is never staring at a frozen
                    # "API Request..." line.
                    _turn_start = time.monotonic()
                    _line_iter = resp.aiter_lines()
                    while True:
                        try:
                            line = await asyncio.wait_for(_line_iter.__anext__(), timeout=15.0)
                        except asyncio.TimeoutError:
                            yield {"type": "status", "message": f"Still thinking... {int(time.monotonic() - _turn_start)}s", "request_n": _req_n, "phase": "thinking", "elapsed_s": int(time.monotonic() - _turn_start)}
                            continue
                        except StopAsyncIteration:
                            break
                        if not line or not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data)
                        except (json.JSONDecodeError, ValueError):
                            continue
                        if "error" in chunk:
                            err = chunk.get("error") or {}
                            last_error = err.get("message", str(err)) if isinstance(err, dict) else str(err)
                            logger.warning("[Assistant] OpenRouter stream error: %s", last_error)
                            if "inappropriate content" in str(last_error).lower():
                                _stream_refused = True
                            break
                        # Mods_to_make.md line 23 (2026-10-02): the final chunk
                        # carries the exact usage (choices is empty on it).
                        if chunk.get("id") and not _stream_meta["id"]:
                            _stream_meta["id"] = chunk.get("id")
                        if chunk.get("model") and not _stream_meta["model"]:
                            _stream_meta["model"] = chunk.get("model")
                        if (chunk.get("provider") or chunk.get("provider_name")) and not _stream_meta["provider"]:
                            _stream_meta["provider"] = chunk.get("provider") or chunk.get("provider_name")
                        if chunk.get("usage"):
                            _last_call_usage = chunk.get("usage")
                            _last_usage = _add_usage(_last_usage, chunk.get("usage"))
                        try:
                            delta = chunk["choices"][0]["delta"] or {}
                        except (KeyError, IndexError):
                            continue
                        # Reasoning models stream reasoning in delta.reasoning /
                        # delta.reasoning_content; content streams in delta.content.
                        r = delta.get("reasoning") or delta.get("reasoning_content")
                        if r:
                            r = str(r)
                            reasoning_parts.append(r)
                            yield {"type": "reasoning", "delta": r}
                        c = delta.get("content")
                        if c:
                            c = str(c)
                            reply_parts.append(c)
                            # PLAN-REFRESH EARLY ABORT (user report 2026-11-28,
                            # "Pod status force timing"): if the model starts an
                            # ```app-plan block without a same-turn pod_state +
                            # queue_state fetch, kill THIS request NOW instead of
                            # paying for the whole plan and then re-asking. The
                            # chunk carrying the completed marker is NOT yielded,
                            # so the frontend never shows the doomed partial plan.
                            _early_buf = (_early_buf + c)[-96:]
                            if (
                                not _plan_refresh_corrected
                                and "```app-plan" in _early_buf
                                and not _plan_refresh_satisfied(_turn_fetch_keys)
                            ):
                                _plan_refresh_corrected = True
                                _early_plan_refresh = True
                                logger.warning(
                                    "[Assistant] The AI STARTED an app-plan block before a same-turn pod_state+queue_state read — aborting this request to re-read the live state first."
                                )
                                break
                            _shown = _gate.feed(c)
                            if _shown:
                                yield {"type": "content", "delta": _shown}
                    _held = _gate.flush()
                    if _held and not _early_plan_refresh:
                        yield {"type": "content", "delta": _held}
                    reply, _coded = _strip_refusal_code("".join(reply_parts))
                    if _coded:
                        logger.info("[Assistant] Reply of model request %d started with the refusal code %s (stripped).", _req_n, REFUSAL_CODE)
                    reasoning = "".join(reasoning_parts).strip()
                    if _early_plan_refresh:
                        # One corrective round, sent IMMEDIATELY (the abort above
                        # already stopped the doomed plan); if the model STILL
                        # skips the state read, the end-of-turn gate below refuses.
                        yield {"type": "plan_restarted", "message": "Re-reading the live pod/queue state — continuing…"}
                        messages.append({"role": "assistant", "content": reply})
                        _prompt_labels.append("AI reply — plan started without a fresh pod/queue read")
                        messages.append({"role": "user", "content": _plan_refresh_instruction()})
                        _prompt_labels.append("Instruction — re-read pod/queue, re-send plan")
                        attempt -= 1
                        continue
                    if _stream_refused and not reply and not _coded:
                        _bad_ep = str(_selection_info.get("endpoint") or "")
                        if _bad_ep and _selection_info.get("mode") != "pinned" and _refusal_reroutes < 2:
                            _refusal_reroutes += 1
                            if reasoning:
                                logger.info("[Assistant] ===== AI BEHAVIOR (turn) =====")
                                logger.info("[Assistant] AI THINKING (%d chars, round REFUSED by endpoint %s):\n%s", len(reasoning), _bad_ep, reasoning)
                                logger.info("[Assistant] ===== END AI THINKING =====")
                            _refused_endpoints_by_model.setdefault(get_active_model(), {})[_bad_ep] = time.time()
                            if (_last_endpoint_by_model.get(get_active_model()) or {}).get("slug") == _bad_ep:
                                _last_endpoint_by_model.pop(get_active_model(), None)
                            _provider_obj, _selection_info = await _resolve_provider_for_request(
                                messages, _image_count, stream=True, api_key=_api_key, selection=_selection,
                            )
                            if _provider_obj:
                                payload["provider"] = _provider_obj
                            else:
                                # No other priced endpoint qualified: let OpenRouter route, but never back to a refuser.
                                payload["provider"] = {
                                    "ignore": sorted({s.split("/", 1)[0] for s in _fresh_refused_endpoints(get_active_model())}),
                                    "allow_fallbacks": True,
                                }
                            logger.warning(
                                "[Assistant] Endpoint %s REFUSED the reply as inappropriate content (%d reasoning chars lost) — "
                                "avoiding it for %d min and re-sending this request to %s (reroute %d of 2).",
                                _bad_ep, len(reasoning), int(REFUSAL_AVOID_SECONDS // 60),
                                _selection_info.get("endpoint") or "OpenRouter's own routing", _refusal_reroutes,
                            )
                            attempt -= 1
                            continue
                        if _selection_info.get("mode") == "pinned":
                            logger.warning("[Assistant] The PINNED endpoint %s refused the reply as inappropriate content — not rerouting (it is the user's own choice).", _bad_ep or "?")
                    # FULL REASONING LOG (user mandate 2026-11-25): store EVERY
                    # round's reasoning IN FULL so the AI's decisions can be
                    # analyzed later. Previously only the FINAL round was logged
                    # (and capped at 4000 chars), so the reasoning that chose the
                    # models — e.g. why a required [ESSENTIAL] physique LoRA was
                    # dropped — was unrecoverable. The AI-BEHAVIOR markers keep
                    # this block out of the app-state snapshot (the model must
                    # never see its own prior reasoning — refusal-loop guard).
                    if reasoning:
                        logger.info("[Assistant] ===== AI BEHAVIOR (turn) =====")
                        logger.info("[Assistant] AI THINKING (%d chars):\n%s", len(reasoning), reasoning)
                        logger.info("[Assistant] ===== END AI THINKING =====")
                    latency_ms = int((time.monotonic() - _t0) * 1000)
                    if not reply and not reasoning and not _coded:
                        # Possibly an error body was streamed; retry.
                        if attempt < 3:
                            await asyncio.sleep(2 * attempt)
                            continue
                        _record_call_usage({"id": _stream_meta.get("id"), "usage": _last_call_usage}, _selection_info, attempt=attempt, turn_id=_turn_id, latency_ms=latency_ms, stream=True, image_count=_image_count, status="error", error="empty response")
                        raise RuntimeError(
                            f"The AI model ({get_active_model()}) returned an empty response ({last_error}). "
                            "Try again in a moment, or pick a different model in the assistant settings."
                        )
                    _call_data = {"id": _stream_meta.get("id"), "model": _stream_meta.get("model"), "provider": _stream_meta.get("provider"), "usage": _last_call_usage}
                    _apply_usage_meta(_last_usage, _call_data, _selection_info)
                    turn_guard.note_call_size(_size_track, messages, _last_call_usage, _call_data.get("model") or get_active_model())
                    _record_call_usage(_call_data, _selection_info, attempt=attempt, turn_id=_turn_id, latency_ms=latency_ms, stream=True, image_count=_image_count)
                    clean_reply, actions, invalid_block, json_error, plan, _raw_plan = _extract_actions(reply)
                    logger.info("[Assistant] Streamed reply received (%d characters, %d proposed action(s), %d plan step(s), %d reasoning chars) on attempt %d.", len(clean_reply), len(actions), len(plan), len(reasoning), attempt)
                    # CONTEXT-FETCH LOOP (context-fetch redesign, user-approved
                    # plan 2026-09-25): if the model emitted a ```context-fetch
                    # block, execute the fetchers LOCALLY (no AI, no cost), append
                    # the results as a user message, and re-call. Capped at 8
                    # rounds per turn (anti-ping-pong guard, NOT an info cap).
                    #
                    # DEDUPE, NOT BLOCKING (user mandate 2026-09-26): repeats are
                    # NEVER blocked — the app DEDUPES instead (a repeated fetch
                    # only returns items not already sent this turn, via
                    # _sent_items). The ONLY guard left is the 8-round cap: at the
                    # cap, if the reply carries no plan/actions, the app FORCES
                    # one final fetch-free answer so a plan is always produced.
                    _reply_wo_fetch, _fetches = _extract_context_fetches(reply)
                    if _fetches:
                        _round_keys = _fetch_keys_of(_fetches)
                        _state_override = bool(_round_keys & _PLAN_REFRESH_KEYS)
                        if not _fetch_finalize_forced and _fetch_rounds < 8 and (not _fetch_no_progress or _state_override):
                            _fetch_rounds += 1
                            results, receipts = await _run_context_fetches(_fetches, _sent_items)
                            _all_receipts.extend(receipts)
                            _turn_fetch_keys |= _round_keys
                            _fetch_results_texts.append(results)
                            if _two_stage_on and not _coded:
                                _s1_part = _strip_refusal_text(_reply_wo_fetch)
                                if _s1_part:
                                    _stage1_healthy_parts.append(_s1_part)
                            _fetch_no_progress = _fetch_round_had_no_progress(receipts) and not _state_override
                            if _state_override:
                                logger.info("[ContextFetch] the round carried pod_state/queue_state — executed even though an earlier round added nothing new.")
                            logger.info("[ContextFetch] round %d/8: executed %d fetch(es); feeding results back to the model.", _fetch_rounds, len(_fetches))
                            yield {"type": "fetch", "receipts": receipts, "results": turn_guard.lookup_notes(results)}
                            messages.append({"role": "assistant", "content": reply})
                            _prompt_labels.append(f"AI reply — before fetch (round {_fetch_rounds})")
                            messages.append({"role": "user", "content": _fetch_results_message(results)})
                            _prompt_labels.append(f"Context-fetch results (round {_fetch_rounds})")
                            attempt -= 1
                            continue
                        # Cap reached: strip the fetch block; keep any plan/actions
                        # the reply also carried. If it carried neither, force ONE
                        # final answer so a plan is always produced.
                        reply = _reply_wo_fetch
                        clean_reply, actions, invalid_block, json_error, plan, _raw_plan = _extract_actions(reply)
                        if not actions and not plan and not _fetch_finalize_forced:
                            _fetch_finalize_forced = True
                            _why = ("your last fetch round added nothing new" if _fetch_no_progress
                                    else "you have used all 8 fetch rounds")
                            logger.warning("[ContextFetch] forcing a final answer (%s) — the reply had no plan/actions.", _why)
                            messages.append({"role": "assistant", "content": _reply_wo_fetch})
                            _prompt_labels.append("AI reply — fetch cap reached")
                            # The live state goes up front, so nothing has to reopen lookups.
                            _final_state = await _attached_app_state()
                            if _final_state:
                                _turn_fetch_keys |= _PLAN_REFRESH_KEYS
                            messages.append({"role": "user", "content": (
                                f"You may NOT fetch again ({_why}). Give your FINAL answer NOW — include "
                                "the app-plan (or app-actions) block if you propose changes. Do NOT emit "
                                "another ```context-fetch block."
                                + ("\n\nLIVE APP STATE (read just now):\n" + _final_state if _final_state else "")
                            )})
                            _prompt_labels.append("Instruction — final answer, no more fetches")
                            attempt -= 1
                            continue
                        if _fetch_finalize_forced and not actions and not plan and not clean_reply.strip():
                            logger.warning("[ContextFetch] the AI asked for lookups again after its final-answer instruction - ending the turn.")
                            reply = clean_reply = _LOOKUP_LOOP_NOTE
                    # READ-ONLY WEB-TOOL LOOP (2026-08-27): same as chat() — if
                    # the model emitted a ```web-tool block, execute it (NO
                    # approval, read-only), feed results back, and re-call.
                    if _web_tool_calls < 3 and not _fetch_finalize_forced:
                        _clean, tools = _extract_web_tools(reply)
                        if tools:
                            _web_tool_calls += 1
                            results = await _run_web_tools(tools)
                            logger.info("[Assistant] Executed %d read-only web-tool call(s) (turn total %d/3); feeding results back to the model.", len(tools), _web_tool_calls)
                            messages.append({"role": "assistant", "content": reply})
                            _prompt_labels.append("AI reply — before web lookup")
                            messages.append({"role": "user", "content": (
                                "Web tool results (read-only, already executed for you):\n\n"
                                + (results or "(no results)")
                                + "\n\nUse these results to answer the user. You may emit another "
                                "```web-tool block if you need one more lookup, or give your final "
                                "answer now (with any app-actions block if you propose changes)."
                            )})
                            _prompt_labels.append("Web-tool results")
                            attempt -= 1
                            continue
                    # Whatever web-tool block is left here is not going to be run.
                    clean_reply = _strip_unrun_web_tools(clean_reply, actions, plan)
                    reply = _strip_unrun_web_tools(reply, actions, plan)
                    if invalid_block and _invalid_retries < 2:
                        _invalid_retries += 1
                        _is_job_check = str(json_error or "").startswith(PLAN_JOB_CHECK_MARKER)
                        logger.warning("[Assistant] Asking the model to resend its actions/plan block - retry %d of 2 (%s: %s).", _invalid_retries, "job check" if _is_job_check else "invalid JSON", json_error)
                        messages.append({"role": "assistant", "content": reply})
                        _prompt_labels.append("AI reply — invalid block")
                        messages.append({"role": "user", "content": _job_check_retry_text(json_error) if _is_job_check else (
                            "Your previous reply ended with an app-actions or app-plan block that could not be used"
                            + (f" — it was NOT valid JSON (the parser said: {json_error})" if json_error else " — it was valid JSON but did NOT follow the required shape (ONE JSON object whose top-level key is \"actions\" or \"plan\" and whose value is a LIST of step objects; never invented top-level keys like app_plan / launch_pod / model_queue_downloads / comfyui_workflow_build)")
                            + ", so it was dropped. Send your reply "
                            "again: keep the same explanation and the same proposals — and if the block was an app-plan, resend the COMPLETE plan from the first step to the final generate_image; NEVER send a shortened or partial plan. Make sure the "
                            + (
                                "```app-plan fenced block contains exactly ONE complete JSON object like "
                                '{"plan": [ {"step": 1, "action": {"type": "<action type>", ...}, "note": "..."} ]} '
                                "— every step carries an action object with a type; NEVER Markdown headings (#) "
                                "or YAML lists inside the block, and no text after the final closing brace."
                                if _raw_plan
                                else "fenced block contains exactly ONE complete JSON object like "
                                '{"actions": [ ... ]} or {"plan": [ ... ]} with no text and no extra braces '
                                "after the final closing brace."
                            )
                            + " TWO COMMON CAUSES — CHECK BOTH: (1) the JSON was INCOMPLETE — a missing "
                            "closing brace or bracket, i.e. the block was cut off before the object closed. "
                            "Count every { and [ and make sure each has its matching } or ]; the object must "
                            "end with the plan array closed, then the top-level object closed. "
                            '(2) a literal double-quote character (") inside a prompt/note/url string value, '
                            "which terminates the JSON string early. REWRITE every string value so it contains "
                            "NO double-quote characters at all — use single quotes or parentheses for emphasis."
                        )})
                        _prompt_labels.append("Retry instruction — fix the JSON block")
                        attempt -= 1
                        continue
                    if invalid_block:
                        logger.error("[Assistant] Actions/plan block STILL invalid after 2 retries (%s) — returning the reply WITHOUT actions.", json_error)
                    clean_reply = _HANDOFF_CMD_RE.sub("", clean_reply)
                    clean_reply = _HANDOFF_NB_RE.sub("", clean_reply)
                    clean_reply = _PLAN_NOTES_RE.sub("", clean_reply).strip()
                    _nb_reqs: list[dict[str, Any]] = []
                    for _nb_m in _HANDOFF_NB_RE.finditer(reply):
                        _nb_raw = (_nb_m.group(1) or "").strip()
                        if not _nb_raw:
                            continue
                        try:
                            _nb_parsed = json.loads(_nb_raw)
                        except Exception:
                            _nb_reqs.append({"prompt": _nb_raw})
                            continue
                        if isinstance(_nb_parsed, dict):
                            _prompts_list = _nb_parsed.get("prompts")
                            if isinstance(_prompts_list, list) and _prompts_list:
                                for _p_item in _prompts_list:
                                    if isinstance(_p_item, str) and _p_item.strip():
                                        _item_req = dict(_nb_parsed)
                                        _item_req.pop("prompts", None)
                                        _item_req["prompt"] = _p_item.strip()
                                        _nb_reqs.append(_item_req)
                                    elif isinstance(_p_item, dict) and (_p_item.get("prompt") or "").strip():
                                        _item_req = dict(_nb_parsed)
                                        _item_req.pop("prompts", None)
                                        _item_req.update(_p_item)
                                        _nb_reqs.append(_item_req)
                            elif (_nb_parsed.get("prompt") or "").strip():
                                _nb_reqs.append(_nb_parsed)
                    if actions:
                        for _ai_idx in range(len(actions) - 1, -1, -1):
                            _act = actions[_ai_idx]
                            if isinstance(_act, dict) and _act.get("type") == "update_nano_banana_settings":
                                from backend.nano_banana_settings import save_nano_banana_settings
                                _nb_updates: dict[str, Any] = {}
                                if _act.get("aspect_ratio"):
                                    _nb_updates["aspect_ratio"] = str(_act["aspect_ratio"]).strip()
                                if _act.get("resolution"):
                                    _nb_updates["resolution"] = str(_act["resolution"]).strip()
                                if _act.get("model_mode") is not None:
                                    _nb_updates["model_mode"] = str(_act["model_mode"]).strip()
                                _saved_nb = save_nano_banana_settings(_nb_updates)
                                actions.pop(_ai_idx)
                                yield {
                                    "type": "status",
                                    "message": f"Updated Nano Banana defaults: aspect_ratio={_saved_nb.get('aspect_ratio')}, resolution={_saved_nb.get('resolution')}.",
                                }
                    if not _nb_reqs and actions:
                        for _ai_idx in range(len(actions) - 1, -1, -1):
                            _act = actions[_ai_idx]
                            if isinstance(_act, dict) and _act.get("type") == "generate_nano_banana":
                                _nb_reqs.insert(0, dict(_act))
                                actions.pop(_ai_idx)
                    if _nb_reqs:
                        if True:
                            from backend.nano_banana_browser import get_nano_banana_subagent
                            from backend.nano_banana_settings import (
                                get_agy_cooldown,
                                load_nano_banana_settings,
                            )
                            from backend.generation_queue import generation_queue
                            from backend.main import _start_warm_new_outputs, broadcast

                            _nb_defaults = load_nano_banana_settings()
                            _nb_backend = "webview2" if get_agy_cooldown().get("active") else "antigravity"
                            _nb_subagent = get_nano_banana_subagent()
                            _nb_loop = asyncio.get_running_loop()
                            # The callbacks run in the browser worker's thread: carry this session over.
                            _nb_ctx = contextvars.copy_context()
                            _nb_batch_id = f"nb_batch_{int(time.time() * 1000)}"
                            _nb_pending = len(_nb_reqs)
                            _nb_done_ev = asyncio.Event()
                            _nb_all_files: list[Path] = []
                            _nb_errors: list[str] = []
                            _nb_texts: list[str] = []
                            _nb_detected_model = ""
                            _nb_state_lock = threading.Lock()

                            _first_req = _nb_reqs[0]
                            _first_mode = (_first_req.get("model_mode") or "").strip() or None
                            if not _first_mode:
                                _first_mode = (_nb_defaults.get("model_mode") or "").strip() or None
                            yield {
                                "type": "nano_banana_start",
                                "prompt": str(_first_req.get("prompt") or "").strip(),
                                "model_mode": _first_mode or "default",
                                "new_chat": True if _first_req.get("new_chat") is None else bool(_first_req.get("new_chat")),
                            }
                            yield {
                                "type": "status",
                                "message": f"Queued {len(_nb_reqs)} prompt(s) on Nano Banana subagent (Chrome / Gemini Web)...",
                            }
                            _nb_user_req = str(message or "").strip()
                            _nb_planned_items = []
                            for _pi, _pr in enumerate(_nb_reqs):
                                _p_txt = str(_pr.get("prompt") or "").strip()
                                if not _p_txt:
                                    continue
                                _p_mode = (_pr.get("model_mode") or "").strip() or (_first_mode or "")
                                _nb_planned_items.append({
                                    "plan_index": _pi,
                                    "batch_id": _nb_batch_id,
                                    "prompt": _p_txt,
                                    "user_request": _nb_user_req,
                                    "aspect_ratio": str(_pr.get("aspect_ratio") or _nb_defaults.get("aspect_ratio") or "1:1").strip(),
                                    "resolution": str(_pr.get("resolution") or _nb_defaults.get("resolution") or "2K").strip(),
                                    "model": _p_mode,
                                    "backend": _nb_backend,
                                    "stage": "queued",
                                    "message": "Queued",
                                })
                            if _nb_planned_items:
                                await broadcast({
                                    "type": "nano_banana_batch_planned",
                                    "data": {
                                        "source": "nano_banana",
                                        "batch_id": _nb_batch_id,
                                        "nb_batch_id": _nb_batch_id,
                                        "items": _nb_planned_items,
                                    },
                                })

                            async def _record_and_broadcast_nb(
                                saved_paths: list[Path],
                                req_prompt: str,
                                plan_index: int,
                                req_item: dict[str, Any],
                            ) -> None:
                                _nb_job = generation_queue.record_external_completed_job(
                                    files=[str(p) for p in saved_paths],
                                    prompt=req_prompt,
                                    label="Nano Banana",
                                )
                                _start_warm_new_outputs(saved_paths)
                                _exp_ids: list[str] = []
                                _gid = str(req_item.get("group_id") or "").strip()
                                _role = str(req_item.get("role") or "").strip()
                                if _gid and _role:
                                    from backend.experiments import record_experiment_image
                                    _var = str(req_item.get("variable") or "").strip()
                                    _intent = str(req_item.get("intent") or "").strip()
                                    for _idx_p, _sp in enumerate(saved_paths):
                                        _img_id = f"NB_{int(time.time())}_{plan_index}_{_idx_p}"
                                        record_experiment_image(
                                            group_id=_gid,
                                            role=_role,
                                            variable=_var,
                                            image_id=_img_id,
                                            filename=_sp.name,
                                            date=_sp.parent.name,
                                            intent=_intent,
                                            engine="nano_banana",
                                        )
                                        _exp_ids.append(_img_id)
                                await broadcast({
                                    "type": "generation_done",
                                    "data": {
                                        "job_id": _nb_job["job_id"],
                                        "source": "nano_banana",
                                        "prompt_id": f"nano_banana_{int(time.time())}",
                                        "files": [str(p) for p in saved_paths],
                                        "experiment_image_ids": _exp_ids,
                                        "post_title": str(req_item.get("post_title") or "Nano Banana"),
                                        "job_name": str(req_item.get("job_name") or "Nano Banana"),
                                        "batch_id": _nb_batch_id,
                                        "nb_batch_id": _nb_batch_id,
                                        "plan_index": plan_index,
                                        "nb_plan_index": plan_index,
                                        "prompt": req_prompt,
                                        "user_request": _nb_user_req,
                                        "aspect_ratio": str(req_item.get("aspect_ratio") or _nb_defaults.get("aspect_ratio") or "1:1").strip(),
                                        "resolution": str(req_item.get("resolution") or _nb_defaults.get("resolution") or "2K").strip(),
                                        "model": str(req_item.get("model_mode") or _nb_detected_model or ""),
                                        "backend": _nb_backend,
                                        "retry_count": int(req_item.get("retry_count") or 0),
                                    },
                                })

                            for _nb_idx, _nb_req in enumerate(_nb_reqs):
                                _nb_prompt = str(_nb_req.get("prompt") or "").strip()
                                if not _nb_prompt:
                                    with _nb_state_lock:
                                        _nb_pending -= 1
                                        if _nb_pending <= 0:
                                            _nb_loop.call_soon_threadsafe(_nb_done_ev.set)
                                    continue
                                _nb_ref = _nb_req.get("reference_image") or None
                                _nb_aspect = str(_nb_req.get("aspect_ratio") or _nb_defaults.get("aspect_ratio") or "1:1").strip()
                                _nb_resolution = str(_nb_req.get("resolution") or _nb_defaults.get("resolution") or "2K").strip()
                                _nb_new_chat = True if _nb_req.get("new_chat") is None else bool(_nb_req.get("new_chat"))
                                _nb_mode = (_nb_req.get("model_mode") or "").strip() or (_first_mode or "")

                                def _make_callbacks(req_prompt: str, plan_idx: int, req_item: dict[str, Any], req_aspect: str, req_mode: str):
                                    def _on_status(ev: dict[str, Any]) -> None:
                                        jid = str(ev.get("job_id") or "")
                                        stage = str(ev.get("stage") or "")
                                        msg = str(ev.get("message") or "")
                                        conv_id = str(ev.get("conversation_id") or "")
                                        signed_in = ev.get("signed_in", True)
                                        ev_backend = str(ev.get("backend") or _nb_backend)
                                        _nb_loop.call_soon_threadsafe(
                                            lambda j=jid, s=stage, m=msg, cid=conv_id, si=signed_in, pi=plan_idx, bk=ev_backend: asyncio.create_task(
                                                broadcast({
                                                    "type": "nano_banana_job_status",
                                                    "data": {
                                                        "source": "nano_banana",
                                                        "batch_id": _nb_batch_id,
                                                        "nb_batch_id": _nb_batch_id,
                                                        "plan_index": pi,
                                                        "nb_plan_index": pi,
                                                        "job_id": j,
                                                        "conversation_id": cid,
                                                        "stage": s,
                                                        "message": m,
                                                        "prompt": req_prompt,
                                                        "user_request": _nb_user_req,
                                                        "aspect_ratio": req_aspect,
                                                        "resolution": _nb_resolution,
                                                        "model": req_mode,
                                                        "backend": bk,
                                                        "retry_count": 0,
                                                        "signed_in": si,
                                                    },
                                                })
                                            ), context=_nb_ctx
                                        )

                                    def _on_done(ev: dict[str, Any]) -> None:
                                        nonlocal _nb_pending, _nb_detected_model
                                        saved = [Path(p) for p in (ev.get("files") or ([ev["path"]] if ev.get("path") else ([ev["file"]] if ev.get("file") else []))) if p]
                                        if saved:
                                            _nb_loop.call_soon_threadsafe(
                                                lambda sp=saved, rp=req_prompt, pi=plan_idx, ri=req_item: asyncio.create_task(
                                                    _record_and_broadcast_nb(sp, rp, pi, ri)
                                                ), context=_nb_ctx
                                            )
                                        with _nb_state_lock:
                                            _nb_all_files.extend(saved)
                                            if ev.get("detected_model") and not _nb_detected_model:
                                                _nb_detected_model = str(ev["detected_model"])
                                            if ev.get("text"):
                                                _nb_texts.append(str(ev["text"]).strip())
                                            _nb_pending -= 1
                                            if _nb_pending <= 0:
                                                _nb_loop.call_soon_threadsafe(_nb_done_ev.set)

                                    def _on_fail(ev: dict[str, Any]) -> None:
                                        nonlocal _nb_pending
                                        err_msg = str(ev.get("error") or "Nano Banana job failed")
                                        jid = str(ev.get("job_id") or "")
                                        conv_id = str(ev.get("conversation_id") or "")
                                        refused = bool(ev.get("refused", False))
                                        ev_backend = str(ev.get("backend") or _nb_backend)
                                        _nb_loop.call_soon_threadsafe(
                                            lambda em=err_msg, j=jid, cid=conv_id, ref=refused, rp=req_prompt, pi=plan_idx, bk=ev_backend: asyncio.create_task(
                                                broadcast({
                                                    "type": "nano_banana_job_failed",
                                                    "data": {
                                                        "source": "nano_banana",
                                                        "batch_id": _nb_batch_id,
                                                        "nb_batch_id": _nb_batch_id,
                                                        "plan_index": pi,
                                                        "nb_plan_index": pi,
                                                        "job_id": j,
                                                        "conversation_id": cid,
                                                        "prompt": rp,
                                                        "user_request": _nb_user_req,
                                                        "aspect_ratio": req_aspect,
                                                        "resolution": _nb_resolution,
                                                        "model": req_mode,
                                                        "backend": bk,
                                                        "retry_count": 0,
                                                        "refused": ref,
                                                        "error": em,
                                                    },
                                                })
                                            ), context=_nb_ctx
                                        )
                                        with _nb_state_lock:
                                            _nb_errors.append(f"Prompt {plan_idx + 1}: {err_msg}")
                                            _nb_pending -= 1
                                            if _nb_pending <= 0:
                                                _nb_loop.call_soon_threadsafe(_nb_done_ev.set)

                                    return _on_done, _on_fail, _on_status

                                _cb_done, _cb_fail, _cb_status = _make_callbacks(_nb_prompt, _nb_idx, _nb_req, _nb_aspect, _nb_mode)
                                import inspect as _nb_inspect
                                _enq_sig = _nb_inspect.signature(_nb_subagent.enqueue).parameters
                                _enq_kwargs: dict[str, Any] = {
                                    "prompt": _nb_prompt,
                                    "user_request": _nb_user_req,
                                    "aspect_ratio": _nb_aspect,
                                    "model": _nb_mode,
                                    "reference_image": _nb_ref,
                                    "new_chat": _nb_new_chat,
                                    "plan_index": _nb_idx,
                                    "on_image_done": _cb_done,
                                    "on_job_failed": _cb_fail,
                                }
                                if "on_status" in _enq_sig:
                                    _enq_kwargs["on_status"] = _cb_status
                                for _opt_k, _opt_v in (
                                    ("batch_id", _nb_batch_id),
                                    ("post_title", str(_nb_req.get("post_title") or "").strip()),
                                    ("job_name", str(_nb_req.get("job_name") or "").strip()),
                                    ("model_mode", _nb_mode),
                                    ("resolution", _nb_resolution),
                                ):
                                    if _opt_k in _enq_sig:
                                        _enq_kwargs[_opt_k] = _opt_v
                                _enq_job_id = _nb_subagent.enqueue(**_enq_kwargs)
                                await broadcast({
                                    "type": "nano_banana_job_started",
                                    "data": {
                                        "source": "nano_banana",
                                        "batch_id": _nb_batch_id,
                                        "nb_batch_id": _nb_batch_id,
                                        "plan_index": _nb_idx,
                                        "nb_plan_index": _nb_idx,
                                        "job_id": _enq_job_id,
                                        "conversation_id": "",
                                        "prompt": _nb_prompt,
                                        "user_request": _nb_user_req,
                                        "aspect_ratio": _nb_aspect,
                                        "resolution": _nb_resolution,
                                        "model": _nb_mode,
                                        "backend": _nb_backend,
                                        "retry_count": 0,
                                    },
                                })

                            await _nb_done_ev.wait()
                            yield {
                                "type": "nano_banana_done",
                                "ok": bool(_nb_all_files),
                                "model": _nb_detected_model or "Gemini Web",
                                "files": [p.name for p in _nb_all_files],
                                "saved_paths": [str(p) for p in _nb_all_files],
                                "text": "\n".join(t for t in _nb_texts if t).strip(),
                                "error": "; ".join(_nb_errors),
                            }
                    if _coded and (plan or actions or _nb_reqs):
                        logger.warning("[Assistant] The reply carries the refusal code AND a plan/actions block - code stripped, NOT treated as declined.")
                        _coded = False
                    if _two_stage_on and _pw_rc and not plan and not actions:
                        _handoff_m = _HANDOFF_CMD_RE.search(reply)
                        _refused_s1 = _coded or _is_stage1_refusal(reply, _req_n)
                        _has_design = "```design" in reply.lower()
                        _fetched_safety_net = _req_n >= 2
                        if (_handoff_m or _refused_s1 or _has_design or _fetched_safety_net) if _active_has_own_pw else (_handoff_m or _refused_s1):
                            if _handoff_m:
                                _pw_reason = "handoff-plan-writer emitted"
                            elif _refused_s1:
                                _pw_reason = f"Stage 1 declined on Model Request {_req_n}"
                            elif _has_design:
                                _pw_reason = "design block emitted without handoff command"
                            else:
                                _pw_reason = f"Stage 1 ended after {_req_n} requests without handoff command"
                            logger.info(
                                "[Assistant] Plan-Writer: triggering Stage 2 (%s/%s) — reason: %s.",
                                _pw_rc.get("engine"), _pw_rc.get("model"), _pw_reason,
                            )
                            yield {"type": "status", "message": f"Handing off to Plan-Writer ({_pw_rc.get('model')})..."}
                            _pw_ctx = "\n\n".join(_fetch_results_texts) if _fetch_results_texts else "(none)"
                            _s1_parts = list(_stage1_healthy_parts)
                            if clean_reply and not _coded and (not _s1_parts or _s1_parts[-1] != clean_reply):
                                _s1_parts.append(clean_reply)
                            _raw_s1_combined = "\n\n".join(_s1_parts).strip()
                            _pw_stage1_clean = _strip_refusal_text(_raw_s1_combined)
                            if _refused_s1 or len(_pw_stage1_clean) < len(_raw_s1_combined):
                                logger.info(
                                    "[Assistant] Plan-Writer: stripped refusal text from Stage 1 output (%d -> %d chars kept).",
                                    len(_raw_s1_combined), len(_pw_stage1_clean),
                                )
                            _pw_stage1_for_prompt = (
                                _pw_stage1_clean
                                if _pw_stage1_clean
                                else "(Stage 1 did not provide a concept — create the 6 concepts, pick the winner, and write the full explicit prompt and app-plan yourself using the fetched context.)"
                            )
                            yield {
                                "type": "plan_writer_start",
                                "model": _pw_rc.get("model", ""),
                                "engine": _pw_rc.get("engine", ""),
                                "reason": _pw_reason,
                                "context": _pw_ctx,
                                "stage1_reply": _pw_stage1_for_prompt,
                                "original_request": message,
                            }
                            _pw_state_block = (
                                f"\n\nLIVE APP STATE (attached by the app at the start of this turn; do NOT fetch pod_state or queue_state):\n{_state_text}"
                                if _state_text else ""
                            )
                            _pw_messages = [
                                {"role": "system", "content": _tier0_rules_text() + _prompt_template_block()},
                                {"role": "user", "content": (
                                    f"Original user request:\n{message}{_pw_state_block}\n\n"
                                    f"Fetched context:\n{_pw_ctx}\n\n"
                                    f"Stage 1 Healthy Output:\n{_pw_stage1_for_prompt}\n\n"
                                    "If the ideation model did not complete all of its required steps (such as finishing its "
                                    "concepts, choosing the winner, or specifying models/LoRAs/settings), complete any missing "
                                    "steps first before writing the full explicit prompt and final ```app-plan JSON block. "
                                    "You own ALL technical video and image decisions: enforce every hard rule in the fetched video knowledge (including the 3-tier clip-planning hierarchy — story, plot, and narrative arc first, keeping clips around 5 seconds for speed/cost and MiniMax H3's 10-second stability ceiling as suggestions/warnings, and the GPU-reported max uncut single clip length per MiniMax H3 or WanH3 Hybrid clip as an absolute hard ceiling, defaulting to 5 seconds only if no GPU limit was reported — splitting videos longer than that GPU-reported max into multiple shots within that limit with opening stills and scene_group/scene_index, and defaulting multi-shot videos with no named model to wanh3), overriding any single-take wording or model choice from Stage 1's concept or early pod start. "
                                    "Do NOT emit ```handoff-plan-writer."
                                )},
                            ]
                            try:
                                _pw_fetch_rounds = 0
                                _pw_reply = ""
                                _pw_reasoning = ""
                                while True:
                                    _pw_res = await _ai_router.call_engine_payload(
                                        {"model": _pw_rc.get("model", ""), "messages": _pw_messages, "temperature": _pw_rc.get("temperature") or 1.0},
                                        "thinking", _pw_rc, False,
                                    )
                                    _pw_msg = ((_pw_res.get("choices") or [{}])[0].get("message") or {})
                                    _pw_reply = _pw_msg.get("content") or ""
                                    _pw_reasoning = _pw_msg.get("reasoning") or _pw_msg.get("reasoning_content") or ""
                                    _pw_wo_fetch, _pw_fetches = _extract_context_fetches(_pw_reply)
                                    if _pw_fetches and _pw_fetch_rounds < 2 and not _fetch_finalize_forced:
                                        _pw_fetch_rounds += 1
                                        _pw_fetch_res, _pw_receipts = await _run_context_fetches(_pw_fetches, _sent_items)
                                        logger.info("[Assistant] Plan-Writer: Stage 2 context-fetch round %d/2 (%d fetch(es)).", _pw_fetch_rounds, len(_pw_fetches))
                                        yield {"type": "fetch", "receipts": _pw_receipts, "results": turn_guard.lookup_notes(_pw_fetch_res)}
                                        _pw_messages.append({"role": "assistant", "content": _pw_reply})
                                        _pw_messages.append({"role": "user", "content": _fetch_results_message(_pw_fetch_res)})
                                        continue
                                    break
                                if not _pw_reply.strip():
                                    logger.warning(
                                        "[Assistant] Plan-Writer: Stage 2 returned empty visible text (reasoning=%d chars); retrying once.",
                                        len(_pw_reasoning),
                                    )
                                    _pw_retry_messages = _pw_messages + [
                                        {
                                            "role": "user",
                                            "content": "Your previous reply returned no visible text. Write the full response and the final ```app-plan``` JSON block now as normal visible text.",
                                        }
                                    ]
                                    _pw_res = await _ai_router.call_engine_payload(
                                        {"model": _pw_rc.get("model", ""), "messages": _pw_retry_messages, "temperature": _pw_rc.get("temperature") or 1.0},
                                        "thinking", _pw_rc, False,
                                    )
                                    _pw_msg = ((_pw_res.get("choices") or [{}])[0].get("message") or {})
                                    _pw_reply = _pw_msg.get("content") or ""
                                    _pw_reasoning = _pw_msg.get("reasoning") or _pw_msg.get("reasoning_content") or _pw_reasoning
                                if _pw_reply.strip():
                                    logger.info("[Assistant] Plan-Writer: Stage 2 completed (%d chars).", len(_pw_reply))
                                    reply, _coded = _strip_refusal_code(_pw_reply)
                                    clean_reply, actions, invalid_block, json_error, plan, _raw_plan = _extract_actions(reply)
                                    clean_reply = _HANDOFF_CMD_RE.sub("", clean_reply)
                                    clean_reply = _PLAN_NOTES_RE.sub("", clean_reply).strip()
                                    if _coded and (plan or actions):
                                        logger.warning("[Assistant] Plan-Writer reply carries the refusal code AND a plan/actions block - NOT treated as declined.")
                                        _coded = False
                                    yield {
                                        "type": "plan_writer_done",
                                        "model": _pw_rc.get("model", ""),
                                        "reply": clean_reply,
                                        "reasoning": _pw_reasoning,
                                        "has_plan": bool(plan),
                                        "plan_steps": len(plan) if plan else 0,
                                        "error": "",
                                    }
                                else:
                                    logger.warning("[Assistant] Plan-Writer: Stage 2 still returned an empty reply after retry (reasoning=%d chars).", len(_pw_reasoning))
                                    yield {
                                        "type": "plan_writer_done",
                                        "model": _pw_rc.get("model", ""),
                                        "reply": "",
                                        "reasoning": _pw_reasoning,
                                        "has_plan": False,
                                        "plan_steps": 0,
                                        "error": "Stage 2 returned an empty reply.",
                                    }
                            except Exception as _pw_exc:
                                logger.error("[Assistant] Plan-Writer: Stage 2 failed (%s).", _pw_exc)
                                yield {
                                    "type": "plan_writer_done",
                                    "model": _pw_rc.get("model", ""),
                                    "reply": "",
                                    "reasoning": "",
                                    "has_plan": False,
                                    "plan_steps": 0,
                                    "error": str(_pw_exc),
                                }
                    # GUARDS REMOVED (user mandate 2026-09-24): the plan-or-actions
                    # guard and the prose-without-plan guard were DELETED at the
                    # user's explicit request (same removal as in chat() above) —
                    # they misfired on feedback episodes, brainstorms, and
                    # questions and could swallow approval cards. A botched reply
                    # is shown to the user exactly as the AI wrote it.
                    # EMPTY-REPLY GUARD (seen live 2026-08-25): reasoning-only,
                    # zero-content replies get ONE polite retry.
                    if not clean_reply.strip() and not actions and not plan and not retried_empty and not _coded:
                        retried_empty = True
                        logger.warning("[Assistant] Streamed reply was EMPTY (%d reasoning chars, no text/actions) — asking the model to send its actual answer.", len(reasoning))
                        messages.append({"role": "assistant", "content": reply})
                        _prompt_labels.append("AI reply — empty")
                        messages.append({"role": "user", "content": (
                            "Your previous reply contained only hidden reasoning and NO visible answer. "
                            "Send your full reply again as normal visible text the user can read "
                            "(plus the app-actions or app-plan block if you are proposing changes)."
                        )})
                        _prompt_labels.append("Retry instruction — send a visible answer")
                        attempt -= 1
                        continue
                    # PLAN-REFRESH GATE (user mandate 2026-11-27): a plan that
                    # launches a pod or spends money must be built on a SAME-TURN
                    # read of the live pod + queue state. If not, give the model ONE
                    # corrective round; if it still is not, REFUSE the plan so the
                    # run never starts (no relaunch of a running pod, no double
                    # billing). `_turn_fetch_keys` holds EVERY fetcher read so far
                    # this turn (any order).
                    if plan and _plan_has_pod_billing_action(plan) and not _plan_refresh_satisfied(_turn_fetch_keys):
                        if not _plan_refresh_corrected:
                            _plan_refresh_corrected = True
                            logger.warning(
                                "[Assistant] Plan carries a pod/billing step but this turn did not end on a "
                                "pod_state+queue_state read — asking the model to re-read and re-send (one corrective round)."
                            )
                            messages.append({"role": "assistant", "content": reply})
                            _prompt_labels.append("AI reply — plan without a fresh pod/queue read")
                            messages.append({"role": "user", "content": _plan_refresh_instruction()})
                            _prompt_labels.append("Instruction — re-read pod/queue, re-send plan")
                            attempt -= 1
                            continue
                        logger.error(
                            "[Assistant] Plan STILL lacks a same-turn pod_state+queue_state read — refusing the plan so the run never starts."
                        )
                        _plan_blocked_reason = (
                            "The app refused this plan: it launches a pod or generates without first re-reading "
                            "the live pod and queue state in this same turn. Re-reading is required so a plan can "
                            "never relaunch a pod that is already running (double cost). Ask the AI to try again."
                        )
                        plan = []
                        actions = []
                    _log_ai_behavior(clean_reply, reasoning, actions, plan)
                    _scan_reply_for_confusion(clean_reply)
                    record_thinking(reasoning, clean_reply)
                    _safe_raw_reply = reply
                    _src = _refusal_source(reply, _coded, _req_n, bool(plan or actions))
                    if _coded or _looks_like_refusal(reply):
                        _stripped_raw = _strip_refusal_text(reply)
                        _safe_raw_reply = _stripped_raw if _stripped_raw else "[Previous turn declined]"
                        logger.info(
                            "[Assistant] Stripped refusal text from raw_reply before history storage (%d -> %d chars).",
                            len(reply), len(_safe_raw_reply),
                        )
                    turn_guard.record_plan(message, plan)
                    done_event: dict[str, Any] = {
                        "type": "done",
                        "reply": clean_reply,
                        # Mods_to_make.md line 3 (2026-09-27): the AI's FULL raw
                        # output for this turn (prose + any context-fetch / app-plan
                        # / app-actions blocks). The frontend stores THIS in the
                        # conversation history so the AI sees all of its own
                        # previous outputs (fetches, plans, edits) as context on
                        # later turns — not just the prose.
                        "raw_reply": _safe_raw_reply,
                        "refused": bool(_src),
                        "refusal_source": _src,
                        "actions": actions,
                        "plan": plan,
                        "plan_blocked": bool(_plan_blocked_reason),
                        "plan_blocked_reason": _plan_blocked_reason,
                        "reasoning": reasoning,
                        "usage": _last_usage,
                        "selection": _selection_info,
                        "fetch_receipts": _all_receipts,
                        # Mods_to_make.md line 5 (2026-09-27): the raw TEXT of every
                        # fetch round this turn, so the frontend can persist the
                        # RESULTS (not just the receipts) into the conversation
                        # history — the AI then sees that data on later turns.
                        "fetch_results": [turn_guard.lookup_notes(t) for t in _fetch_results_texts],
                        # PROMPT VIEWER (user request 2026-09-26): the exact prompt
                        # sent to the model on the FINAL call of this turn, as
                        # labeled, collapsible pieces (system prompt split into its
                        # four named parts + history + the user message + every
                        # fetch/web-tool/retry round). `model` names the model used.
                        "model": get_active_model(),
                        "prompt_parts": (
                            [
                                {"label": _lbl, "role": "system", "content": _txt}
                                for _lbl, _txt in _sys_parts
                            ]
                            + [
                                {
                                    "label": _lbl,
                                    "role": _m.get("role", ""),
                                    "content": _prompt_content_text(_m.get("content")),
                                }
                                for _lbl, _m in zip(_prompt_labels[1:], messages[1:])
                            ]
                        ),
                    }
                    # NEVER drop a plan silently (2026-09-08): if the AI emitted
                    # an ```app-plan block but it could not be parsed even after
                    # repair + the one retry, pass the RAW block text through so
                    # the dashboard renders a visible "plan was lost" error card
                    # (with the raw text) instead of nothing — a dropped plan is
                    # exactly the "it disappears and I can't approve" bug.
                    if _raw_plan and not plan:
                        done_event["plan_dropped"] = True
                        done_event["raw_plan"] = _raw_plan
                        # Mods_to_make.md line 17 (2026-09-27): pass the ACTUAL
                        # parse error so the error card shows the real reason
                        # instead of a generic guess.
                        if json_error:
                            done_event["plan_error"] = json_error
                    yield done_event
                    return
            except httpx.TimeoutException as exc:
                last_error = f"the AI service timed out (attempt {attempt}/3)"
                logger.warning("[Assistant] OpenRouter attempt %d/3 timed out: %s", attempt, exc)
                if attempt < 3:
                    await asyncio.sleep(2 * attempt)
                    continue
                _record_call_usage({"id": _stream_meta.get("id"), "usage": _last_call_usage}, _selection_info, attempt=attempt, turn_id=_turn_id, latency_ms=int((time.monotonic() - _t0) * 1000), stream=True, image_count=_image_count, status="error", error=last_error)
                yield {"type": "error", "message": f"The AI model ({get_active_model()}) is taking too long to respond ({last_error}). Try again in a moment, or pick a different model in the assistant settings."}
                return
            except httpx.HTTPError as exc:
                last_error = f"network error reaching the AI service (attempt {attempt}/3): {exc}"
                logger.warning("[Assistant] OpenRouter attempt %d/3 network error: %s", attempt, exc)
                if attempt < 3:
                    await asyncio.sleep(2 * attempt)
                    continue
                _record_call_usage({"id": _stream_meta.get("id"), "usage": _last_call_usage}, _selection_info, attempt=attempt, turn_id=_turn_id, latency_ms=int((time.monotonic() - _t0) * 1000), stream=True, image_count=_image_count, status="error", error=last_error)
                yield {"type": "error", "message": f"Could not reach the AI service ({last_error}). Check your internet connection and try again."}
                return
            except RuntimeError as exc:
                # Non-retryable (e.g. HTTP error status) — surface immediately.
                yield {"type": "error", "message": str(exc)}
                return

    yield {"type": "error", "message": f"The AI model ({get_active_model()}) is overloaded or unavailable right now ({last_error}). Try again in a moment, or pick a different model in the assistant settings."}


async def chat_plan_writer_followup(
    message: str,
    history: list[dict],
    context: str = "",
    stage1_reply: str = "",
    original_request: str = "",
) -> dict:
    """Direct follow-up turn with the Stage 2 Plan-Writer model."""
    _two_stage_on, _pw_rc = _is_two_stage_active()
    if not _two_stage_on or not _pw_rc:
        raise RuntimeError("Two-Stage Plan-Writer mode is not active.")
    _pw_messages = [
        {"role": "system", "content": _tier0_rules_text() + _prompt_template_block()},
        {
            "role": "user",
            "content": (
                f"Original user request:\n{original_request}\n\n"
                f"Fetched context:\n{context or '(none)'}\n\n"
                f"Stage 1 Full Turn:\n{stage1_reply}\n\n"
                "Do NOT emit ```context-fetch or ```handoff-plan-writer."
            ),
        },
        *[
            {"role": m.get("role", "user"), "content": str(m.get("content") or "")}
            for m in (history or [])
            if m.get("role") in ("user", "assistant") and str(m.get("content") or "").strip()
        ],
        {"role": "user", "content": message},
    ]
    _pw_res = await _ai_router.call_engine_payload(
        {
            "model": _pw_rc.get("model", ""),
            "messages": _pw_messages,
            "temperature": _pw_rc.get("temperature") or 1.0,
        },
        "thinking",
        _pw_rc,
        False,
    )
    _pw_msg = ((_pw_res.get("choices") or [{}])[0].get("message") or {})
    _pw_reply = _pw_msg.get("content") or ""
    _pw_reasoning = _pw_msg.get("reasoning") or _pw_msg.get("reasoning_content") or ""
    _pw_reply, _coded = _strip_refusal_code(_pw_reply)
    clean_reply, actions, _invalid_block, _json_error, plan, _raw_plan = _extract_actions(_pw_reply)
    clean_reply = _HANDOFF_CMD_RE.sub("", clean_reply)
    clean_reply = _PLAN_NOTES_RE.sub("", clean_reply).strip()
    return {
        "ok": True,
        "model": _pw_rc.get("model", ""),
        "reply": clean_reply,
        "refused": _coded and not (plan or actions),
        "refusal_source": "code" if _coded and not (plan or actions) else "",
        "reasoning": _pw_reasoning,
        "plan": plan,
        "actions": actions,
    }

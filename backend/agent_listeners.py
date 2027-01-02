"""Reactive agent event listeners (user mandate 2026-08-28).

The AI can register EVENT LISTENERS: conditions on live app state that, when
they fire, automatically trigger the agent to act. This is the core upgrade
from "chat" to "agent" — the AI watches the app and acts on approved
conditions instead of only answering when asked.

A listener is:
  {
    "id": "lst_...",
    "condition": {"event": "pod_ready" | "generation_error" | "generation_done"
                  | "pod_idle" | "model_downloaded" | "gpu_available",
                  "params": {...}},
    "response": "a stored instruction/plan the agent runs when the condition fires",
    "enabled": true,
    "created_ts": ...,
  }

Listeners run AUTONOMOUSLY (user mandate 2026-09-21: no approval cards — the
agent controls everything). The user can delete a listener at any time. Any
pod the agent launches (inside a listener or a plan) is auto-terminated when
the plan completes.

Storage: ONE JSON file next to the exe (like recipe_library.json). All log
messages are prefixed [AgentListeners] and written in plain English.
"""
from __future__ import annotations

import json
import logging
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from backend import session_ctx

logger = logging.getLogger("AgentListeners")

LISTENERS_FILENAME = "agent_listeners.json"


def _listeners_path() -> Path:
    """The listeners file lives in the ONE data store (user mandate 2026-09-25)."""
    from backend.data_paths import data_file
    return data_file(LISTENERS_FILENAME)


def load_listeners() -> list[dict[str, Any]]:
    path = _listeners_path()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return data
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("[AgentListeners] Could not read %s (%s) — starting empty.", path, exc)
    return []


def save_listeners(listeners: list[dict[str, Any]]) -> None:
    path = _listeners_path()
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(listeners, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
        logger.info("[AgentListeners] Saved %d listener(s) -> %s", len(listeners), path)
    except OSError as exc:
        logger.error("[AgentListeners] Could not write %s: %s", path, exc)


def add_listener(condition: dict[str, Any], response: str) -> dict[str, Any]:
    """Register a new listener. Returns the created listener."""
    listeners = load_listeners()
    listener = {
        "id": f"lst_{uuid.uuid4().hex[:12]}",
        "condition": condition or {},
        "response": response or "",
        # PARALLEL SESSIONS: the chat session that asked for this listener; it fires there.
        "session_id": session_ctx.current(),
        "enabled": True,
        "created_ts": time.time(),
    }
    listeners.append(listener)
    save_listeners(listeners)
    logger.info("[AgentListeners] Added listener %s (condition=%s).", listener["id"], condition)
    return listener


def remove_listener(listener_id: str) -> dict[str, Any]:
    """Remove a listener by id. Returns {ok, error?}."""
    listeners = load_listeners()
    before = len(listeners)
    listeners = [l for l in listeners if l.get("id") != listener_id]
    if len(listeners) == before:
        return {"ok": False, "error": f"Listener '{listener_id}' not found."}
    save_listeners(listeners)
    logger.info("[AgentListeners] Removed listener %s.", listener_id)
    return {"ok": True}


def set_enabled(listener_id: str, enabled: bool) -> dict[str, Any]:
    """Enable/disable a listener. Returns {ok, message?}."""
    listeners = load_listeners()
    for l in listeners:
        if l.get("id") == listener_id:
            l["enabled"] = bool(enabled)
            save_listeners(listeners)
            logger.info("[AgentListeners] Listener %s %s.", listener_id, "enabled" if enabled else "disabled")
            return {"ok": True}
    return {"ok": False, "error": f"Listener '{listener_id}' not found."}


def list_listeners() -> list[dict[str, Any]]:
    """Return all listeners (for the UI panel)."""
    return load_listeners()


def has_listener_for(event_type: str) -> bool:
    """True when an enabled listener waits for this event (cheap: needs no app snapshot)."""
    return any(l.get("enabled") and (l.get("condition") or {}).get("event") == event_type
               for l in load_listeners())


def matching_listeners(event_type: str, state: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the enabled listeners whose condition matches the given event.

    `event_type` is one of the condition event names (pod_ready,
    generation_error, generation_done, pod_idle, model_downloaded,
    gpu_available). `state` is the current app state snapshot used to evaluate
    parameterized conditions (e.g. pod_idle with a minutes threshold).
    """
    out: list[dict[str, Any]] = []
    for l in load_listeners():
        if not l.get("enabled"):
            continue
        cond = l.get("condition") or {}
        if cond.get("event") != event_type:
            continue
        # Evaluate any parameterized condition against the state.
        if not _condition_matches(cond, state):
            continue
        out.append(l)
    return out


def _condition_matches(cond: dict[str, Any], state: dict[str, Any]) -> bool:
    """Evaluate a listener condition's params against the live state.

    Supported params:
      - pod_idle: {"minutes": N} — fires when the pod has been idle >= N min.
      - gpu_available: {"gpu_id": "..."} — fires when that GPU is available.
      - generation_error: {"contains": "..."} — fires when the error contains
        the substring (optional).
    Unknown params are treated as matching (the event itself is the trigger).
    """
    params = cond.get("params") or {}
    event = cond.get("event")
    if event == "pod_idle":
        minutes = params.get("minutes")
        if minutes is not None:
            idle = state.get("pod", {}).get("idle_minutes") or 0
            return idle >= int(minutes)
        return True
    if event == "gpu_available":
        gpu_id = params.get("gpu_id")
        if gpu_id:
            gpus = state.get("gpus") or []
            return any(g.get("id") == gpu_id for g in gpus)
        return True
    if event == "generation_error":
        contains = params.get("contains")
        if contains:
            err = state.get("last_generation_error") or ""
            return contains.lower() in err.lower()
        return True
    return True
"""Keeps one chat turn's text small and truthful, for every AI model and path.

Three jobs, all plain data plumbing (nothing here judges what the AI decides):
  * stored lookup dumps in saved chats are reduced to one line each when the
    history is loaded for the AI (the saved chat itself is never rewritten);
  * every plan the AI proposed is noted down with what really happened to it,
    so the AI is told each earlier plan's current state;
  * log warnings when a prompt is very large or looks cut off.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
import uuid
from typing import Any

from backend import session_ctx

logger = logging.getLogger("TurnGuard")

# ---------------------------------------------------------------- lookup dumps

FETCH_HISTORY_MARKER = "[FETCH RESULTS ALREADY RECEIVED"
_BLOCK_RE = re.compile(r'^=== (\w+)(?: "(.*)")? \(\d+ new result\(s\)\) ===$', re.MULTILINE)
_NOTE_RE = re.compile(r"^- lookup \w+.*: \d+ characters$", re.MULTILINE)


def lookup_notes(results_text: str) -> str:
    """One line per lookup (which lookup, size) in place of the returned data."""
    text = results_text or ""
    heads = list(_BLOCK_RE.finditer(text))
    lines = []
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        query = f' "{m.group(2)}"' if m.group(2) else ""
        lines.append(f"- lookup {m.group(1)}{query}: {len(text[m.start():end].strip())} characters")
    return "\n".join(lines)


def slim_content(content: str) -> str:
    """Replace a stored lookup dump at the end of a history message with its notes."""
    start = content.find(FETCH_HISTORY_MARKER)
    if start < 0:
        return content
    section = content[start:]
    notes = lookup_notes(section) or "\n".join(_NOTE_RE.findall(section)) or f"- lookups: {len(section)} characters"
    return (
        content[:start].rstrip()
        + "\n\n[Lookups made in that earlier turn (their contents are not kept; fetch again if you need them):\n"
        + notes + "]"
    ).strip()


def slim_history(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A copy of the history with stored lookup dumps slimmed. The input is not changed."""
    out: list[dict[str, Any]] = []
    saved = 0
    for h in history or []:
        content = h.get("content") if isinstance(h, dict) else None
        if isinstance(content, str) and FETCH_HISTORY_MARKER in content:
            slim = slim_content(content)
            saved += len(content) - len(slim)
            h = {**h, "content": slim}
        out.append(h)
    if saved:
        logger.info("[TurnGuard] Left %d characters of stored lookup data out of the chat history sent to the AI.", saved)
    return out


# ---------------------------------------------------------------- plan states

_LOCK = threading.Lock()
_BOOT_ID = uuid.uuid4().hex[:8]
_MAX_ENTRIES = 200
_PLAN_BLOCK_RE = re.compile(r"```app-plan(.*?)(?:```|\Z)", re.DOTALL)
_TYPE_RE = re.compile(r'"type"\s*:\s*"(\w+)"')
_GENERATION_TYPES = {"generate", "enqueue_generation", "generate_nano_banana", "generate_training_set"}


def _path():
    from backend.data_paths import data_file
    return data_file("plan_ledger.json")


def _load() -> list[dict[str, Any]]:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        return [e for e in data if isinstance(e, dict)] if isinstance(data, list) else []
    except FileNotFoundError:
        return []
    except Exception as exc:
        logger.warning("[TurnGuard] Could not read the plan record (%s) - earlier plans will show as unknown.", exc)
        return []


def _save(entries: list[dict[str, Any]]) -> None:
    try:
        path = _path()
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(entries[-_MAX_ENTRIES:], indent=1, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except Exception as exc:
        logger.warning("[TurnGuard] Could not save the plan record (%s).", exc)


def _plan_types(plan: list[Any]) -> list[str]:
    out = []
    for step in plan or []:
        action = step.get("action") if isinstance(step, dict) else None
        if isinstance(action, dict):
            out.append(str(action.get("type") or ""))
    return out


def _history_plan_types(block: str) -> list[str]:
    """The step action types of one stored app-plan block (the same ones record_plan keeps).

    A "type" elsewhere in the plan (a model's type, a cast entry) is not a step.
    """
    text = str(block or "").strip()
    try:
        parsed: Any = json.loads(text)
    except ValueError:
        try:
            from backend.assistant import _repair_actions_json
            parsed = _repair_actions_json(text)
        except Exception as exc:
            logger.warning("[TurnGuard] Could not repair a stored plan block (%s).", exc)
            parsed = None
    steps = parsed.get("plan") if isinstance(parsed, dict) else parsed
    if not isinstance(steps, list):
        logger.info("[TurnGuard] A stored plan block is not readable JSON - taking every \"type\" in its text instead.")
        return _TYPE_RE.findall(text)
    out = []
    for step in steps:
        if not isinstance(step, dict):
            continue
        # The same step shapes the plan normaliser accepts.
        nested = step.get("action", step.get("step"))
        if isinstance(nested, dict):
            out.append(str(nested.get("type") or ""))
        elif isinstance(nested, str) and "action" not in step:
            out.append(nested.strip())
        elif step.get("type"):
            out.append(str(step.get("type")))
    return out


def _norm(text: str) -> str:
    return " ".join(str(text or "").split())[:200]


def _new_entry(request: str, types: list[str]) -> dict[str, Any]:
    return {"session_id": session_ctx.current(), "request": _norm(request), "types": types, "ts": time.time(), "boot": _BOOT_ID,
            "run_id": "", "run_status": "not run", "jobs": {}}


def _same_session(record: dict[str, Any], session_id: str) -> bool:
    """False only when both name a session and they differ (old records name none)."""
    theirs = str(record.get("session_id") or "")
    return not theirs or not session_id or theirs == session_id


def record_plan(request: str, plan: list[Any]) -> None:
    """A chat turn proposed a plan. It stays 'not run' until a run starts for it."""
    types = _plan_types(plan)
    if not types:
        return
    with _LOCK:
        entries = _load()
        entries.append(_new_entry(request, types))
        _save(entries)


def run_started(goal: str, plan: list[Any], run_id: str) -> None:
    types = _plan_types(plan)
    with _LOCK:
        entries = _load()
        sid = session_ctx.current()
        waiting = [e for e in reversed(entries) if e.get("run_status") == "not run" and e.get("boot") == _BOOT_ID
                   and _same_session(e, sid)]
        waiting.sort(key=lambda e: str(e.get("session_id") or "") != sid)   # own records before old unnamed ones
        match = next((e for e in waiting if types and e.get("types") == types), None)
        if match is None:
            match = next((e for e in waiting if e.get("request") and _norm(goal).startswith(e["request"])), None)
        if match is None:
            match = _new_entry(goal, types)
            entries.append(match)
        match.update({"run_id": run_id, "run_status": "running", "boot": _BOOT_ID})
        _save(entries)


def run_status(run_id: str, status: str) -> None:
    """Note how a run ended ('done', 'failed', 'cancelled' or 'denied'). 'denied' is never overwritten."""
    with _LOCK:
        entries = _load()
        for e in entries:
            if e.get("run_id") == run_id and e.get("run_status") != "denied":
                e["run_status"] = status
                _save(entries)
                return


def _live_jobs() -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    try:
        from backend.generation_queue import generation_queue
        for job in generation_queue.list_jobs():
            out.setdefault(str(job.get("run_id") or ""), []).append(job)
    except Exception as exc:
        logger.warning("[TurnGuard] Could not read the live queue for plan states (%s).", exc)
    return out


def _state_of(entry: dict[str, Any], live: dict[str, list[dict[str, Any]]]) -> str:
    """Plain words for what really happened to one recorded plan."""
    run_state = str(entry.get("run_status") or "")
    if run_state == "not run":
        return "not run"
    jobs = dict(entry.get("jobs") or {})
    owner = str(entry.get("session_id") or "")
    present = {str(j.get("job_id")): str(j.get("status") or "") for j in live.get(entry.get("run_id") or "\0", [])
               if _same_session(j, owner)}
    jobs.update(present)
    entry["jobs"] = jobs
    same_boot = entry.get("boot") == _BOOT_ID
    # A job (or run) last seen unfinished that no longer exists has an unknown outcome.
    open_states = {"pending", "preparing", "generating"}
    lost = [k for k, v in jobs.items() if v in open_states and k not in present]
    active = [v for k, v in jobs.items() if k in present and v in open_states]
    total = len(jobs)
    done = sum(1 for v in jobs.values() if v == "done")
    failed = sum(1 for v in jobs.values() if v == "failed")
    cancelled = sum(1 for v in jobs.values() if v == "cancelled")
    counts = f" ({done} of {total} queued job(s) finished, {failed} failed, {cancelled} cancelled)" if total else ""
    if run_state == "denied":
        return "denied by the user" + counts
    if run_state == "running" and same_boot:
        try:
            from backend.agent_loop import get_session
            session = get_session(entry.get("run_id") or "")
            if session and session.status == "awaiting_approval":
                run_state = "awaiting_approval"
        except Exception:
            pass
    if any(v in ("preparing", "generating") for v in active):
        return "running" + counts
    if run_state in ("running", "awaiting_approval"):
        if not same_boot:
            return "unknown" + counts
        return ("waiting for the user's approval" if run_state == "awaiting_approval" else "running") + counts
    if active:
        return "waiting" + counts
    if run_state == "cancelled":
        return "cancelled" + counts
    if run_state == "failed" or (total and failed):
        return "failed" + counts
    if lost or run_state != "done":
        return "unknown" + counts
    if total:
        return ("finished" if done == total else "cancelled") + counts
    if _GENERATION_TYPES.intersection(entry.get("types") or []):
        return "unknown (the plan run ended; no queued job is recorded for it)"
    return "finished"


def plan_states_note(history: list[dict[str, Any]]) -> str:
    """The current state of every plan visible in the history ('' when there is none)."""
    seen: list[tuple[str, list[str]]] = []
    request = ""
    for h in history or []:
        if not isinstance(h, dict) or not isinstance(h.get("content"), str):
            continue
        if h.get("role") == "user":
            request = h["content"]
            continue
        # One reply is one recorded plan, even when it carries several app-plan blocks.
        types = [t for block in _PLAN_BLOCK_RE.findall(slim_content(h["content"])) for t in _history_plan_types(block)]
        if types:
            seen.append((_norm(request), types))
    if not seen:
        return ""
    with _LOCK:
        entries = _load()
        live = _live_jobs()
        sid = session_ctx.current()
        used: set[int] = set()
        lines: list[str] = []
        # Newest first, so repeated identical requests pair with the newest record.
        for number in range(len(seen), 0, -1):
            req, types = seen[number - 1]
            matches = [i for i in range(len(entries) - 1, -1, -1)
                       if i not in used and entries[i].get("request") == req and entries[i].get("types") == types
                       and _same_session(entries[i], sid)]
            # This session's own records first, then old records that name no session.
            index = next((i for i in matches if str(entries[i].get("session_id") or "") == sid), matches[0] if matches else None)
            if index is None:
                state = "unknown"
            else:
                used.add(index)
                state = _state_of(entries[index], live)
            lines.append(f'- earlier plan {number} (for the request "{req[:100]}"; steps: {", ".join(types)}): {state}')
        if used:
            _save(entries)
    lines.reverse()
    logger.info("[TurnGuard] Told the AI the current state of %d earlier plan(s): %s", len(lines), "; ".join(lines)[:600])
    return ("\n\nEARLIER PLANS IN THIS CHAT AND THEIR CURRENT STATE (read by the app from the live queue "
            "at the start of this turn):\n" + "\n".join(lines))


# ---------------------------------------------------------------- size warnings

_GENERIC_WINDOW_TOKENS = 128_000
_CHARS_PER_TOKEN = 4


def _chars(messages: list[dict[str, Any]]) -> int:
    total = 0
    for m in messages:
        c = m.get("content")
        if isinstance(c, str):
            total += len(c)
        elif isinstance(c, list):
            total += sum(len(p["text"]) for p in c if isinstance(p, dict) and isinstance(p.get("text"), str))
    return total


def note_call_size(track: dict[str, int], messages: list[dict[str, Any]], usage: Any, model: str) -> None:
    """Log-only warnings, after one AI call. Never blocks or changes anything.

    `track` carries the previous call of the same turn.
    """
    try:
        chars = _chars(messages)
        try:
            from backend.ai_engines.limits import known_context_window
            window = known_context_window(model)
        except Exception:
            window = None
        source = "the model's known limit" if window else "a generic limit, this model's is not known"
        window = window or _GENERIC_WINDOW_TOKENS
        tokens = int((usage or {}).get("prompt_tokens") or 0) if isinstance(usage, dict) else 0
        estimate = max(tokens, chars // _CHARS_PER_TOKEN)
        if estimate > window * 0.75:
            logger.warning("[TurnGuard] Prompt is near the model's input limit: %d characters sent (about %d tokens, %d reported) against %d tokens (%s), model %s.",
                           chars, estimate, tokens, window, source, model)
        prev_chars, prev_tokens = track.get("chars", 0), track.get("tokens", 0)
        if tokens and prev_tokens and chars - prev_chars > 50_000 and chars > prev_chars * 1.3 and tokens < prev_tokens * 1.1:
            logger.warning("[TurnGuard] The prompt was probably cut off: characters sent grew from %d to %d, but reported input tokens went from %d to %d (model %s).",
                           prev_chars, chars, prev_tokens, tokens, model)
        track["chars"], track["tokens"] = chars, tokens
    except Exception as exc:
        logger.debug("[TurnGuard] size check skipped: %s", exc)

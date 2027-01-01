"""Which chat session the running code belongs to, and state kept per session.

Sessions run in parallel. Every request, agent run and long-lived task says which
session it works for (bind / use); everything below it finds its own state through
that id. Code that needs a session and has none gets MissingSession: it never
falls back to another session's state or pod.

asyncio tasks and asyncio.to_thread copy the id automatically. Plain threads,
run_in_executor and tasks created at app start do NOT: they must bind it themselves.
"""
from __future__ import annotations

import contextlib
import contextvars
import logging
import threading
from typing import Any, Callable, Iterator

logger = logging.getLogger(__name__)

_CURRENT: contextvars.ContextVar[str] = contextvars.ContextVar("crd_session_id", default="")


class MissingSession(RuntimeError):
    """Session-owned state was used by code that is not running for any session."""


def current() -> str:
    """The session id of the running code, or "" when it runs for none."""
    return _CURRENT.get()


def require() -> str:
    sid = _CURRENT.get()
    if not sid:
        raise MissingSession("This step needs a chat session, but none was given.")
    return sid


def bind(session_id: str) -> None:
    """Set the session for the rest of this request or task (top level only)."""
    sid = str(session_id or "").strip()
    if not sid:
        raise MissingSession("Cannot bind an empty session id.")
    _CURRENT.set(sid)


@contextlib.contextmanager
def use(session_id: str) -> Iterator[str]:
    """Run a block for one session, then restore the previous one.

    Not for async generators: they can be closed from another context. Use bind there.
    """
    sid = str(session_id or "").strip()
    if not sid:
        raise MissingSession("Cannot use an empty session id.")
    token = _CURRENT.set(sid)
    try:
        yield sid
    finally:
        _CURRENT.reset(token)


_STORES: list["PerSession"] = []


class PerSession:
    """Attributes with a separate value per session.

        S = PerSession("agent_loop", form_state=dict, workflow_id=str)
        S.form_state = {...}      # only the current session's value changes

    Each keyword gives a factory for the starting value. Reading or writing an
    undeclared name raises AttributeError; using any name without a session
    raises MissingSession.
    """

    def __init__(self, store_name: str, **factories: Callable[[], Any]):
        object.__setattr__(self, "_name", store_name)
        object.__setattr__(self, "_factories", factories)
        object.__setattr__(self, "_data", {})
        object.__setattr__(self, "_lock", threading.RLock())
        _STORES.append(self)

    def _values(self, session_id: str = "") -> dict[str, Any]:
        sid = session_id or require()
        with self._lock:
            vals = self._data.get(sid)
            if vals is None:
                vals = self._data[sid] = {k: f() for k, f in self._factories.items()}
            return vals

    def __getattr__(self, key: str) -> Any:
        if key not in self._factories:
            raise AttributeError(f"{self._name}: no per-session value named '{key}'")
        return self._values()[key]

    def __setattr__(self, key: str, value: Any) -> None:
        if key not in self._factories:
            raise AttributeError(f"{self._name}: no per-session value named '{key}'")
        self._values()[key] = value

    def peek(self, session_id: str, key: str) -> Any:
        """Another session's value, or None if that session has no state yet."""
        with self._lock:
            return (self._data.get(session_id) or {}).get(key)

    def reset(self, *keys: str) -> None:
        """Give the current session fresh starting values (all, or only these keys)."""
        vals = self._values()
        for k in keys or tuple(self._factories):
            vals[k] = self._factories[k]()

    def session_ids(self) -> list[str]:
        with self._lock:
            return list(self._data)

    def drop(self, session_id: str) -> None:
        with self._lock:
            self._data.pop(session_id, None)


DELETED: set[str] = set()   # ids are never reused: work still under way for one of these may not start a pod


def drop_session(session_id: str) -> None:
    """Forget every per-session value of a deleted session."""
    DELETED.add(session_id)
    for store in _STORES:
        store.drop(session_id)
    logger.info("[Sessions] Per-session state of '%s' dropped (%d store(s)).", session_id, len(_STORES))

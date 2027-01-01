"""Routing: every place the assistant used to open an OpenRouter connection now
asks `make_client()` for a client. With the OpenRouter configuration active it is
the plain httpx client (behaviour unchanged). With a subscription configuration
active it is a drop-in client that answers in OpenRouter's reply shape, so the
assistant's reply handling, fetch loop, plan parsing and retries stay untouched.

[AIEngine] log lines; all errors are plain English.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from typing import Any, Optional

import httpx

from backend import session_ctx
from backend.ai_engines import limits as limits_mod
from backend.ai_engines import store
from backend.ai_engines.base import EngineError, EngineRequest, EngineResult, has_images, redact

logger = logging.getLogger("AIEngine")

LIVE: dict = {"last": {}, "last_error": None, "conversation": {}}


def active_config() -> dict:
    """The configuration saved on the running chat session when it still exists,
    else the global active one."""
    try:
        sid = session_ctx.current()
        if sid:
            from backend.sessions_api import session_ai_config_id
            cid = session_ai_config_id(sid)
            cfg = store.get(cid) if cid else None
            if cfg:
                return cfg
        return store.active()
    except Exception as exc:
        logger.warning("[AIEngine] Could not read the active configuration (%s); treating it as OpenRouter.", exc)
        return {"id": "", "name": "OpenRouter", "thinking": {"engine": "openrouter", "model": ""}, "looking": {"engine": "openrouter", "model": ""}, "fallback": {"mode": "stop"}}


def thinking_is_openrouter() -> bool:
    return (active_config().get("thinking") or {}).get("engine", "openrouter") == "openrouter"


def needs_openrouter_key() -> bool:
    """The OpenRouter key is only required when the active thinking role uses it."""
    return thinking_is_openrouter()


def openrouter_params() -> dict:
    """Reasoning effort / temperature of the active OpenRouter thinking role."""
    r = active_config().get("thinking") or {}
    return {"effort": r.get("effort") or "low", "temperature": r.get("temperature"), "max_tokens": r.get("max_tokens") or 0}


def _plain_client_ok(cfg: dict) -> bool:
    t, l = cfg.get("thinking") or {}, cfg.get("looking") or {}
    return t.get("engine") == "openrouter" and l.get("engine") == "openrouter" and (l.get("model") == t.get("model") or not l.get("model"))


def make_client(timeout: float):
    """httpx.AsyncClient (unchanged path) or the dispatching client."""
    cfg = active_config()
    if _plain_client_ok(cfg):
        return httpx.AsyncClient(timeout=timeout)
    return DispatchClient(timeout)


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(p.get("text") or "") for p in content if isinstance(p, dict) and p.get("type") == "text")
    return str(content or "")


def pick_role(messages: list, cfg: dict) -> tuple:
    name = "looking" if has_images(messages) else "thinking"
    return name, dict(cfg.get(name) or cfg.get("thinking") or {})


class _FakeResponse:
    def __init__(self, status_code: int, data: Optional[dict] = None, lines: Any = None):
        self.status_code = status_code
        self._data = data or {}
        self._lines = lines
        self.text = json.dumps(self._data)

    def json(self) -> dict:
        return self._data

    async def aread(self) -> bytes:
        return self.text.encode("utf-8")

    def aiter_lines(self):
        return self._lines


class _LineIter:
    """Cancel-safe async iterator over queued lines (the assistant waits on it
    with a 15 s timeout for its 'Still thinking' heartbeat; a generator would
    die on that cancel, a queue wait does not)."""

    def __init__(self, q: asyncio.Queue):
        self.q = q

    def __aiter__(self):
        return self

    async def __anext__(self) -> str:
        item = await self.q.get()
        if item is None:
            raise StopAsyncIteration
        if isinstance(item, BaseException):
            raise item
        return item


class _StreamCM:
    def __init__(self, client: "DispatchClient", payload: dict):
        self.client, self.payload = client, payload
        self.task: Optional[asyncio.Task] = None

    async def __aenter__(self):
        role_name, rc = pick_role(self.payload.get("messages") or [], active_config())
        if rc.get("engine") == "openrouter":
            self._inner = self.client._http().stream("POST", self.client.url, json=self.client._or_payload(self.payload, rc), headers=self.client.headers)
            return await self._inner.__aenter__()
        q: asyncio.Queue = asyncio.Queue()
        self.task = asyncio.get_running_loop().create_task(_produce_stream(self.payload, role_name, rc, q))
        return _FakeResponse(200, lines=_LineIter(q))

    async def __aexit__(self, *exc):
        if self.task is not None:
            if not self.task.done():
                self.task.cancel()
            try:
                await self.task
            except BaseException:
                pass
            return False
        return await self._inner.__aexit__(*exc)


class DispatchClient:
    def __init__(self, timeout: float):
        self.timeout = timeout
        self._client: Optional[httpx.AsyncClient] = None
        self.url = ""
        self.headers: dict = {}

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self.timeout)
        return self._client

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        if self._client is not None:
            await self._client.aclose()
        return False

    def _or_payload(self, payload: dict, rc: dict) -> dict:
        p = dict(payload)
        if rc.get("model") and rc["model"] != p.get("model"):
            logger.info("[AIEngine] OpenRouter call uses the configuration's '%s' model '%s' (the call said '%s').", "looking" if has_images(p.get("messages") or []) else "thinking", rc["model"], p.get("model"))
            p["model"] = rc["model"]
            p.pop("provider", None)
        return p

    async def post(self, url: str, json: Optional[dict] = None, headers: Optional[dict] = None, **kw):
        payload = json or {}
        role_name, rc = pick_role(payload.get("messages") or [], active_config())
        if rc.get("engine") == "openrouter":
            return await self._http().post(url, json=self._or_payload(payload, rc), headers=headers)
        data = await call_engine_payload(payload, role_name, rc, stream=False)
        return _FakeResponse(200, data)

    def stream(self, method: str, url: str, json: Optional[dict] = None, headers: Optional[dict] = None, **kw):
        self.url, self.headers = url, headers or {}
        return _StreamCM(self, json or {})


def _build_request(payload: dict, role_name: str, rc: dict, cfg: dict) -> EngineRequest:
    msgs = list(payload.get("messages") or [])
    system = ""
    rest: list = []
    for m in msgs:
        if m.get("role") == "system" and not rest and not system:
            system = _text_of(m.get("content"))
        else:
            rest.append(m)
    mt = int(rc.get("max_tokens") or 0) or int(payload.get("max_tokens") or 0)
    return EngineRequest(system=system, messages=rest, model=rc.get("model") or "", effort=rc.get("effort") or "",
                         max_tokens=mt, temperature=rc.get("temperature"), role=role_name, purpose="assistant")


def _engine_module(engine: str):
    if engine == "claude_cli":
        from backend.ai_engines import claude_cli as m
    elif engine == "antigravity_cli":
        from backend.ai_engines import antigravity_cli as m
    else:
        from backend.ai_engines import openrouter as m
    return m


async def run_engine(engine: str, req: EngineRequest, stream: bool, on_event=None) -> EngineResult:
    """Run one engine call to completion, forwarding text/reasoning events."""
    mod = _engine_module(engine)
    result: Optional[EngineResult] = None
    async for ev in mod.run(req, stream) if engine != "openrouter" else mod.run(req, stream):
        t = ev.get("type")
        if t == "done":
            result = ev["result"]
        elif on_event is not None:
            await on_event(ev)
    if result is None:
        raise EngineError("The AI engine finished without a reply.", "bad_reply")
    return result


def _fallback_target(cfg: dict, role_name: str) -> Optional[dict]:
    fb = cfg.get("fallback") or {}
    if fb.get("mode") != "config" or not fb.get("config_id") or fb.get("config_id") == cfg.get("id"):
        return None
    other = store.get(fb["config_id"])
    if not other:
        return None
    return dict(other.get(role_name) or other.get("thinking") or {})


async def _run_with_fallback(payload: dict, role_name: str, rc: dict, stream: bool, on_event=None, emitted: Optional[list] = None) -> EngineResult:
    cfg = active_config()
    req = _build_request(payload, role_name, rc, cfg)
    try:
        res = await run_engine(rc["engine"], req, stream, on_event)
        LIVE["last_error"] = None
        return res
    except EngineError as exc:
        logger.error("[AIEngine] %s call failed (%s): %s", rc.get("engine"), exc.kind, redact(exc.message))
        LIVE["last_error"] = {"message": exc.message, "kind": exc.kind, "engine": rc.get("engine"), "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                              "fallback": cfg.get("fallback"), "config": cfg.get("id")}
        target = _fallback_target(cfg, role_name) if (exc.fallback_ok and not (emitted and emitted[0])) else None
        if target:
            fb_cfg = store.get((cfg.get("fallback") or {}).get("config_id")) or {}
            logger.warning("[AIEngine] Falling back from '%s' to configuration '%s' (%s/%s) because: %s", cfg.get("name"), fb_cfg.get("name"), target.get("engine"), target.get("model"), exc.message)
            req2 = _build_request(payload, role_name, target, cfg)
            try:
                res = await run_engine(target["engine"], req2, stream, on_event)
                res.usage["fallback_from"] = cfg.get("name")
                res.usage["fallback_reason"] = exc.message
                LIVE["last_error"] = dict(LIVE["last_error"], handled_by_fallback=fb_cfg.get("name"))
                return res
            except EngineError as exc2:
                raise _plain(f"{exc.message} The fallback configuration '{fb_cfg.get('name')}' also failed: {exc2.message}")
        mode = (cfg.get("fallback") or {}).get("mode")
        hint = " Pick another configuration from the pill above the chat." if mode == "ask" else ""
        raise _plain(exc.message + hint)


class EngineRuntimeError(RuntimeError):
    """A plain-English failure the assistant shows to the user as is."""


def _plain(msg: str) -> EngineRuntimeError:
    return EngineRuntimeError(msg)


def _to_openrouter_usage(u: dict) -> dict:
    inp, out = int(u.get("input_tokens") or 0), int(u.get("output_tokens") or 0)
    return {"prompt_tokens": inp, "completion_tokens": out, "total_tokens": inp + out,
            "prompt_tokens_details": {"cached_tokens": int(u.get("cached_tokens") or 0)},
            "completion_tokens_details": {"reasoning_tokens": int(u.get("thinking_tokens") or 0)}, "cost": 0.0, "total_cost": 0.0}


def _log_ledger(res: EngineResult, stream: bool) -> None:
    """One row in assistant-usage.jsonl with the engine fields (cost 0)."""
    try:
        from backend.assistant_usage import record_usage
        import backend.assistant as _a
        u = res.usage
        record_usage({
            "source": "dashboard-assistant", "record_type": "request", "request_id": uuid.uuid4().hex,
            "conversation_id": _a.active_conversation_id(), "attempt": 1, "stream": bool(stream), "status": "success", "error": "",
            "engine": u.get("engine"), "served_by": u.get("served_by"), "role": u.get("role"),
            "model_requested": u.get("model"), "model_resolved": u.get("model"), "provider": u.get("served_by"),
            "latency_ms": int(float(u.get("duration_s") or 0) * 1000),
            "tokens": {"prompt_tokens": u.get("input_tokens"), "completion_tokens": u.get("output_tokens"),
                       "total_tokens": int(u.get("input_tokens") or 0) + int(u.get("output_tokens") or 0),
                       "reasoning_tokens": u.get("thinking_tokens"), "cached_tokens": u.get("cached_tokens")},
            "cost_actual": 0.0, "cost_modelled": None, "list_price_usd": u.get("list_price_usd"), "limits": u.get("limits"),
            "context_window": u.get("context_window"), "fallback_from": u.get("fallback_from"),
        })
    except Exception as exc:
        logger.warning("[AIEngine] Could not write the usage row: %s", exc)


def _note_live(res: EngineResult) -> None:
    u = dict(res.usage)
    LIVE["last"] = u
    limits_mod.remember_last_usage(u)


async def call_engine_payload(payload: dict, role_name: str, rc: dict, stream: bool) -> dict:
    res = await _run_with_fallback(payload, role_name, rc, False)
    _note_live(res)
    _log_ledger(res, False)
    u = res.usage
    return {"id": None, "model": u.get("model"), "provider": u.get("served_by"), "_engine": u.get("engine"), "_engine_logged": True,
            "choices": [{"message": {"role": "assistant", "content": res.text, "reasoning": res.reasoning}}],
            "usage": _to_openrouter_usage(u)}


async def _produce_stream(payload: dict, role_name: str, rc: dict, q: asyncio.Queue) -> None:
    emitted = [False]
    streamed: list = []   # every text piece already sent, to reconcile with the engine's final text

    async def on_event(ev: dict) -> None:
        if ev.get("type") == "text":
            emitted[0] = True
            streamed.append(ev["delta"])
            await q.put("data: " + json.dumps({"choices": [{"delta": {"content": ev["delta"]}}]}))
        elif ev.get("type") == "reasoning":
            await q.put("data: " + json.dumps({"choices": [{"delta": {"reasoning": ev["delta"]}}]}))

    try:
        res = await _run_with_fallback(payload, role_name, rc, True, on_event, emitted)
        if not emitted[0] and res.text:
            await q.put("data: " + json.dumps({"choices": [{"delta": {"content": res.text}}]}))
        elif res.text:
            # STREAM TAIL RECONCILE (fix 2026-12-18): an engine can deliver its last piece only in
            # the final result (seen live: a Gemini reply cut mid-word at 552 chars, so its
            # context-fetch block never closed and no plan was made). Send whatever the final
            # text has beyond what was already streamed.
            sent = "".join(streamed)
            if len(res.text) > len(sent) and res.text.startswith(sent):
                tail = res.text[len(sent):]
                logger.info("[AIEngine] Stream tail recovered: %d char(s) arrived only in the final result (streamed %d of %d).",
                            len(tail), len(sent), len(res.text))
                await q.put("data: " + json.dumps({"choices": [{"delta": {"content": tail}}]}))
            elif res.text.strip() != sent.strip():
                logger.warning("[AIEngine] Streamed text differs from the final result (streamed %d chars, final %d) — "
                               "the streamed version was kept.", len(sent), len(res.text))
        _note_live(res)
        _log_ledger(res, True)
        u = res.usage
        await q.put("data: " + json.dumps({"id": None, "model": u.get("model"), "provider": u.get("served_by"), "choices": [], "usage": _to_openrouter_usage(u)}))
        await q.put("data: [DONE]")
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        msg = exc.args[0] if exc.args else str(exc)
        logger.error("[AIEngine] Stream failed: %s", redact(msg))
        await q.put(exc if isinstance(exc, RuntimeError) else EngineRuntimeError(redact(msg)))
    finally:
        await q.put(None)

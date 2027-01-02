"""Run the assistant on the user's Google (Antigravity) SUBSCRIPTION through the
Antigravity command-line program (agy.exe). It serves Gemini 4 models AND the
Claude models included in the Google plan.

Isolation: the call runs as a throw-away CUSTOM AGENT defined in a dedicated empty
workspace folder with `excludeDefaultComponents: true` (drops the built-in system
prompt, rules and tools) and `tools: []`; the app's own system prompt is the agent
body. For calls that carry pictures the agent gets ONE read-only tool (view_file)
because this program's stdin accepts text only. All log lines carry [AIEngine].
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import time
import uuid
from typing import AsyncIterator

from backend.ai_engines import limits as limits_mod
from backend.ai_engines.base import (
    EngineError, EngineRequest, EngineResult, ProcRun, flatten_messages, fmt_local_time, make_usage,
    parts_to_text, redact, save_images, strip_reply_label, work_root,
)
from backend.ai_engines.discovery import find_agy, _run

logger = logging.getLogger("AIEngine")

ENGINE_ID = "antigravity_cli"
EFFORT_SUFFIXES = ("xhigh", "high", "medium", "low")


def split_effort(model_id: str) -> tuple:
    """('gemini-4-neon', 'medium') from 'gemini-4-neon-medium'; ('x','') when no suffix."""
    for s in EFFORT_SUFFIXES:
        if model_id.endswith("-" + s):
            return model_id[: -(len(s) + 1)], s
    return model_id, ""


def parse_models(text: str) -> list:
    """Parse `agy models` output (id<TAB>name per line) into catalog rows."""
    rows: list = []
    for raw in (text or "").splitlines():
        cols = raw.split("\t")
        if len(cols) < 2 or not cols[0].strip() or " " in cols[0].strip():
            continue
        mid, name = cols[0].strip(), cols[1].strip()
        family_id, eff = split_effort(mid)
        rows.append({"id": mid, "name": name, "family_id": family_id, "effort": eff,
                     "vendor": "claude" if mid.startswith("claude") else "gemini"})
    return rows


async def list_models() -> list:
    exe = find_agy()
    if not exe:
        return []
    loop = asyncio.get_running_loop()
    rc, so, se = await loop.run_in_executor(None, lambda: _run([exe, "models"], 40))
    if rc != 0:
        logger.warning("[AIEngine] `agy models` failed (exit %s): %s", rc, (se or so)[:200])
        return []
    return parse_models(so)


def _agent_file(name: str, system: str, with_view: bool) -> str:
    tools = "[view_file]" if with_view else "[]"
    body = system or "You are a helpful assistant."
    if with_view:
        body += "\n\nWhen the user message lists picture files, open each one with the view_file tool and look at it before answering."
    return f"---\nname: {name}\ndescription: Plain text assistant for the dashboard\nexcludeDefaultComponents: true\ntools: {tools}\n---\n{body}\n"


def _limit_message(model: str, limits: dict) -> tuple:
    fam = "Claude" if str(model).startswith("claude") else "Gemini"
    worst = None
    for k, label in (("five_hour", "5-hour"), ("weekly", "weekly")):
        w = limits.get(k) or {}
        if w.get("used_pct") is not None and w["used_pct"] >= 99:
            worst = (label, w.get("resets_at") or "")
            break
    if not worst:
        worst = ("5-hour", (limits.get("five_hour") or {}).get("resets_at") or "")
    t = fmt_local_time(worst[1])
    return f"Your Google plan's {worst[0]} {fam} limit is used up" + (f" — it resets at {t}." if t else "."), worst[1]


async def run(req: EngineRequest, stream: bool = True) -> AsyncIterator[dict]:
    exe = find_agy()
    if not exe:
        raise EngineError("The Antigravity program (agy) was not found. Install Antigravity and sign in, then try again.", "not_installed")
    parts = flatten_messages(req.messages)
    n_img = sum(1 for p in parts if p[0] == "image")
    ws = work_root() / f"agy_{uuid.uuid4().hex[:10]}"
    name = "crd_" + ws.name.split("_", 1)[1]
    (ws / ".agents" / "agents").mkdir(parents=True, exist_ok=True)
    try:
        image_paths: list = []
        if n_img:
            pics = ws / "pictures"
            pics.mkdir(exist_ok=True)
            image_paths = save_images(parts, pics)
        (ws / ".agents" / "agents" / f"{name}.md").write_text(_agent_file(name, req.system, bool(n_img)), encoding="utf-8")
        prompt = parts_to_text(parts, image_paths)
        cmd = [
            exe, "--agent", name, "--input-format", "stream-json", "--output-format", "stream-json",
            "--model", req.model, "--no-server", "--disable-slash-commands",
            f"--print-timeout={int(req.timeout)}s",
        ]
        fam, eff_in_id = split_effort(req.model)
        if req.effort and not eff_in_id:
            cmd += ["--effort", req.effort]
        cmd.append("-p=")
        stdin = json.dumps({"event": "user", "message": {"content": prompt}}) + "\n"
        logger.info("[AIEngine] Antigravity call starting (model=%s, role=%s, purpose=%s, %d picture(s), prompt %d chars + system %d chars).",
                    req.model, req.role, req.purpose, n_img, len(prompt), len(req.system or ""))
        proc = ProcRun(cmd, str(ws), dict(os.environ), stdin)
        t0 = time.monotonic()
        text_parts: list = []
        init: dict = {}
        result: dict | None = None
        tool_steps = 0
        last_step_input = 0
        async for line in proc.lines(req.timeout):
            if not line:
                yield {"type": "heartbeat"}
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            kind = ev.get("event")
            if kind == "init":
                init = ev.get("init") or {}
                logger.info("[AIEngine] Isolation check (Antigravity): agent=%s (expected %s), served model=%s, working folder=%s -> %s",
                            init.get("agent"), name, init.get("model"), init.get("cwd"), "CLEAN" if init.get("agent") == name else "NOT CLEAN")
            elif kind == "step_update":
                su = ev.get("step_update") or {}
                st = su.get("step_type")
                if st == "tool" and su.get("state") == "ACTIVE":
                    tool_steps += 1
                    tname = su.get("tool_name")
                    if tname and not (n_img and tname in ("view_file", "read_file")):
                        logger.warning("[AIEngine] Isolation WARNING: the Antigravity model used the tool '%s' (no tools were expected).", tname)
                elif st == "agent_response":
                    d = su.get("text_delta")
                    if d and su.get("state") in ("ACTIVE", "DONE"):   # the DONE update can carry the last piece
                        text_parts.append(d)
                        yield {"type": "text", "delta": d}
                    u = su.get("usage")
                    if su.get("state") == "DONE" and isinstance(u, dict):
                        last_step_input = int(u.get("input_tokens") or 0)
            elif kind == "result":
                result = ev.get("result") or {}
        dur = time.monotonic() - t0
        if result is None:
            err = proc.stderr_text
            logger.error("[AIEngine] Antigravity ended without a result (exit %s). stderr: %s", proc.returncode, err[-600:])
            raise EngineError("Antigravity stopped before answering. " + (err[-200:] if err else "No details were given."), "crash", err)
        if str(result.get("status") or "").upper() != "SUCCESS":
            body = str(result.get("error") or result.get("finished_reason") or "unknown error")
            logger.error("[AIEngine] Antigravity reported an error after %.1fs: %s | stderr: %s", dur, redact(body)[:500], proc.stderr_text[-300:])
            low = (body + " " + proc.stderr_text).lower()
            if any(w in low for w in ("quota", "exhaust", "rate limit", "429", "limit reached", "too many requests")):
                lim = await limits_mod.agy_limits(req.model, force=True)
                msg, resets = _limit_message(req.model, lim)
                raise EngineError(msg, "limit", body, resets_at=resets)
            if any(w in low for w in ("sign in", "log in", "login", "unauthenticated", "credentials", "no longer supported")):
                raise EngineError("Antigravity is not signed in (or the sign-in expired). Run `agy login` once, then try again.", "auth", body)
            raise EngineError("Antigravity returned an error: " + redact(body)[:300], "crash", body)
        text = strip_reply_label(str(result.get("response") or "") or "".join(text_parts))
        u = result.get("usage") or {}
        limits = await limits_mod.agy_limits(req.model)
        if not limits:
            limits = limits_mod.last_limits(ENGINE_ID + ":" + limits_mod.agy_family(req.model))
        cache_read = int(u.get("cache_read_tokens") or 0)
        usage = make_usage(
            ENGINE_ID, init.get("model") or req.model,
            # this CLI counts cached input apart; everywhere else the input total includes it
            input_tokens=int(u.get("input_tokens") or 0) + cache_read, output_tokens=int(u.get("output_tokens") or 0),
            cached_tokens=cache_read, thinking_tokens=int(u.get("thinking_tokens") or 0),
            context_window=limits_mod.known_context_window(req.model), duration_s=float(result.get("duration_seconds") or dur),
            limits=limits, role=req.role, served_by="Google plan (Antigravity)",
        )
        usage["context_tokens"] = last_step_input or usage["input_tokens"]
        usage["isolation"] = {"agent": init.get("agent"), "expected_agent": name, "tool_steps": tool_steps}
        logger.info("[AIEngine] Antigravity call done in %.1fs (model=%s): input %d, output %d (thinking %d), tool steps %d, limits: %s",
                    dur, usage["model"], usage["input_tokens"], usage["output_tokens"], usage["thinking_tokens"], tool_steps,
                    limits_mod.limit_sentence(limits) or "(none cached yet)")
        # Warm the limits cache for the pill (does not delay the reply).
        try:
            asyncio.get_running_loop().create_task(_refresh_limits(req.model))
        except RuntimeError:
            pass
        yield {"type": "done", "result": EngineResult(text=text, reasoning="", usage=usage)}
    finally:
        shutil.rmtree(ws, ignore_errors=True)


async def _refresh_limits(model: str) -> None:
    try:
        lim = await limits_mod.agy_limits(model, force=True)
        if lim:
            limits_mod.remember_limits(ENGINE_ID + ":" + limits_mod.agy_family(model), lim)
    except Exception as exc:
        logger.debug("[AIEngine] Limits refresh failed: %s", exc)

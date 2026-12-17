"""Run the assistant on the user's Claude SUBSCRIPTION through the Claude Code
program (claude.exe) — isolated: no tools, no MCP servers, no skills, no user or
project settings; the app's own system prompt REPLACES the default one; nothing
is saved to disk. All log lines are prefixed [AIEngine].
"""
from __future__ import annotations

import base64
import json
import logging
import os
import shutil
import time
import uuid
from typing import Any, AsyncIterator

from backend.ai_engines import limits as limits_mod
from backend.ai_engines.base import (
    EngineError, EngineRequest, EngineResult, ProcRun, flatten_messages, fmt_local_time, make_usage,
    redact, strip_reply_label, work_root,
)
from backend.ai_engines.discovery import find_claude

logger = logging.getLogger("AIEngine")

ENGINE_ID = "claude_cli"
CLAUDE_MODELS = {
    # alias -> (id, label, plain description). The CLI accepts the alias.
    "opus": ("claude-opus-5-5", "Claude Opus 5.5", "Strongest reasoning"),
    "sonnet": ("claude-sonnet-5-5", "Claude Sonnet 5.5", "Balanced speed and quality"),
    "haiku": ("claude-haiku-5-5", "Claude Haiku 5.5", "Fastest, lightest on your limit"),
}
EFFORTS = ["low", "medium", "high", "xhigh", "max"]


def _env(max_tokens: int) -> dict:
    env = dict(os.environ)
    # Make sure the SUBSCRIPTION is used, never a stray API key.
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX"):
        env.pop(k, None)
    env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"
    env["DISABLE_TELEMETRY"] = "1"
    if max_tokens and max_tokens > 0:
        env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] = str(int(max_tokens))
    return env


def _content_blocks(parts: list) -> list:
    blocks: list = []
    for p in parts:
        if p[0] == "text":
            if p[1]:
                blocks.append({"type": "text", "text": p[1]})
        else:
            blocks.append({"type": "image", "source": {"type": "base64", "media_type": p[1], "data": p[2]}})
    return blocks or [{"type": "text", "text": "(empty message)"}]


def _limit_error(limits: dict, status_event: dict | None) -> EngineError:
    info = (status_event or {}).get("rate_limit_info") or {}
    kind = info.get("rateLimitType") or ""
    resets = info.get("resetsAt")
    window = {"five_hour": "5-hour", "seven_day": "weekly"}.get(kind, "usage")
    t = fmt_local_time(resets) if resets else ""
    msg = f"Claude says your {window} limit is used up" + (f" — it resets at {t}." if t else ".")
    from backend.ai_engines.base import epoch_to_iso
    return EngineError(msg, "limit", resets_at=epoch_to_iso(resets) if resets else "")


async def run(req: EngineRequest, stream: bool = True) -> AsyncIterator[dict]:
    """Yield {"type":"text"|"reasoning"|"heartbeat"|"done"} events."""
    exe = find_claude()
    if not exe:
        raise EngineError("The Claude program was not found. Install the Claude Code extension in VS Code (or Claude Code) and sign in, then try again.", "not_installed")
    parts = flatten_messages(req.messages)
    run_dir = work_root() / f"claude_{uuid.uuid4().hex[:10]}"
    run_dir.mkdir(parents=True, exist_ok=True)
    try:
        (run_dir / "mcp_empty.json").write_text('{"mcpServers":{}}', encoding="utf-8")
        (run_dir / "system.txt").write_text(req.system or "You are a helpful assistant.", encoding="utf-8")
        cwd = work_root() / "claude_cwd"
        cwd.mkdir(parents=True, exist_ok=True)
        cmd = [
            exe, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
            "--model", req.model or "sonnet",
            "--tools", "", "--strict-mcp-config", "--mcp-config", str(run_dir / "mcp_empty.json"),
            "--setting-sources", "", "--disable-slash-commands", "--no-session-persistence",
            "--system-prompt-file", str(run_dir / "system.txt"), "--exclude-dynamic-system-prompt-sections",
        ]
        if stream:
            cmd.append("--include-partial-messages")
        if req.effort:
            cmd += ["--effort", req.effort]
        msg = {"type": "user", "message": {"role": "user", "content": _content_blocks(parts)}}
        n_img = sum(1 for p in parts if p[0] == "image")
        logger.info("[AIEngine] Claude call starting (model=%s, effort=%s, role=%s, purpose=%s, %d picture(s), prompt %d chars).",
                    req.model, req.effort or "default", req.role, req.purpose, n_img, len(req.system or "") + sum(len(p[1]) for p in parts if p[0] == "text"))
        proc = ProcRun(cmd, str(cwd), _env(req.max_tokens), json.dumps(msg) + "\n")
        t0 = time.monotonic()
        text_parts: list = []
        reasoning_parts: list = []
        init: dict = {}
        limit_event: dict | None = None
        rejected_event: dict | None = None
        final: dict | None = None
        saw_partial = False
        assistant_text = ""
        async for line in proc.lines(req.timeout):
            if not line:
                yield {"type": "heartbeat"}
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            et = ev.get("type")
            if et == "system" and ev.get("subtype") == "init":
                init = ev
                clean = not ev.get("tools") and not ev.get("mcp_servers") and not ev.get("skills") and not ev.get("slash_commands")
                logger.info("[AIEngine] Isolation check (Claude): tools=%d, MCP servers=%d, skills=%d, commands=%d, key source=%s, served model=%s -> %s",
                            len(ev.get("tools") or []), len(ev.get("mcp_servers") or []), len(ev.get("skills") or []),
                            len(ev.get("slash_commands") or []), ev.get("apiKeySource"), ev.get("model"), "CLEAN" if clean else "NOT CLEAN")
            elif et == "rate_limit_event":
                limit_event = ev
                if (ev.get("rate_limit_info") or {}).get("status") not in ("allowed", "allowed_warning", None):
                    rejected_event = ev
            elif et == "stream_event":
                e = ev.get("event") or {}
                if e.get("type") == "content_block_delta":
                    d = e.get("delta") or {}
                    if d.get("type") == "text_delta" and d.get("text"):
                        saw_partial = True
                        text_parts.append(d["text"])
                        yield {"type": "text", "delta": d["text"]}
                    elif d.get("type") == "thinking_delta" and d.get("thinking"):
                        reasoning_parts.append(d["thinking"])
                        yield {"type": "reasoning", "delta": d["thinking"]}
            elif et == "assistant":
                for b in (ev.get("message") or {}).get("content") or []:
                    if b.get("type") == "text":
                        assistant_text += b.get("text") or ""
                    elif b.get("type") == "thinking" and b.get("thinking") and not saw_partial:
                        reasoning_parts.append(b["thinking"])
                        yield {"type": "reasoning", "delta": b["thinking"]}
            elif et == "result":
                final = ev
        dur = time.monotonic() - t0
        limits = limits_mod.parse_claude_limits(limit_event) if limit_event else {}
        if limits:
            limits_mod.remember_limits(ENGINE_ID, limits)
        if final is None:
            err = proc.stderr_text
            logger.error("[AIEngine] Claude ended without a result (exit %s). stderr: %s", proc.returncode, err[-600:])
            if rejected_event:
                raise _limit_error(limits, rejected_event)
            low = err.lower()
            if "login" in low or "not logged" in low or "authenticat" in low or "sign in" in low:
                raise EngineError("Claude is not signed in. Open Claude Code in VS Code, sign in, then try again.", "auth", err)
            raise EngineError("Claude stopped before answering. " + (err[-200:] if err else "No details were given."), "crash", err)
        if final.get("is_error"):
            body = str(final.get("result") or "")
            logger.error("[AIEngine] Claude reported an error after %.1fs: %s", dur, redact(body)[:500])
            low = body.lower()
            if rejected_event or "limit" in low and ("reset" in low or "reached" in low or "hit" in low):
                raise _limit_error(limits, rejected_event or limit_event)
            if "login" in low or "api key" in low or "authenticat" in low or "sign in" in low or "/login" in low:
                raise EngineError("Claude is not signed in. Open Claude Code in VS Code, sign in, then try again.", "auth", body)
            raise EngineError("Claude returned an error: " + redact(body)[:300], "crash", body)
        text = str(final.get("result") or "") or assistant_text or "".join(text_parts)
        text = strip_reply_label(text)
        u = final.get("usage") or {}
        mu = final.get("modelUsage") or {}
        served = (init.get("model") or "") or (next(iter(mu), "") if mu else "")
        window = None
        for k, v in mu.items():
            if isinstance(v, dict) and v.get("contextWindow"):
                window = int(v["contextWindow"])
                served = served or k
                break
        if window:
            limits_mod.remember_context_window(req.model, window)
            limits_mod.remember_context_window(served, window)
        cache_read = int(u.get("cache_read_input_tokens") or 0)
        cache_new = int(u.get("cache_creation_input_tokens") or 0)
        usage = make_usage(
            ENGINE_ID, served or req.model,
            input_tokens=int(u.get("input_tokens") or 0) + cache_read + cache_new,
            output_tokens=int(u.get("output_tokens") or 0),
            cached_tokens=cache_read,
            thinking_tokens=int((u.get("output_tokens_details") or {}).get("thinking_tokens") or 0),
            context_window=window or limits_mod.known_context_window(served or req.model),
            duration_s=float(final.get("duration_api_ms") or 0) / 1000.0 or dur,
            list_price_usd=final.get("total_cost_usd"),
            limits=limits, role=req.role, served_by="Claude subscription",
        )
        usage["isolation"] = {"tools": len(init.get("tools") or []), "mcp_servers": len(init.get("mcp_servers") or []), "skills": len(init.get("skills") or []), "api_key_source": init.get("apiKeySource")}
        logger.info("[AIEngine] Claude call done in %.1fs (model=%s): input %d (cached %d), output %d (thinking %d), list-price estimate $%s (not charged), limits: %s",
                    dur, usage["model"], usage["input_tokens"], usage["cached_tokens"], usage["output_tokens"], usage["thinking_tokens"],
                    final.get("total_cost_usd"), limits_mod.limit_sentence(limits) or "(none reported)")
        yield {"type": "done", "result": EngineResult(text=text, reasoning="".join(reasoning_parts), usage=usage)}
    finally:
        shutil.rmtree(run_dir, ignore_errors=True)

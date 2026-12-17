"""Shared pieces for the AI engines (Claude subscription, Antigravity/Google
subscription, OpenRouter): the request/result shapes, plain-English errors,
conversation flattening, secret redaction and a safe child-process runner.

All log lines carry the [AIEngine] prefix and are written in plain English.
"""
from __future__ import annotations

import asyncio
import base64
import logging
import os
import re
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncIterator, Optional

logger = logging.getLogger("AIEngine")

CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_PROCESS_GROUP = 0x00000200


class EngineError(Exception):
    """A failure with a plain-English message and a machine-readable kind.

    kind: limit | auth | not_installed | timeout | crash | bad_reply | cancelled
    fallback_ok says whether trying another configuration makes sense.
    """

    def __init__(self, message: str, kind: str = "crash", detail: str = "", resets_at: str = ""):
        super().__init__(message)
        self.message = message
        self.kind = kind
        self.detail = detail
        self.resets_at = resets_at

    @property
    def fallback_ok(self) -> bool:
        return self.kind in ("limit", "auth", "not_installed", "timeout", "crash", "bad_reply")


@dataclass
class EngineRequest:
    """One model call. `messages` use the OpenAI chat shape WITHOUT the system
    message (it travels in `system`); content is a string or a list of parts
    ({"type":"text"} / {"type":"image_url"})."""

    system: str
    messages: list
    model: str
    effort: str = ""
    max_tokens: int = 0
    temperature: Optional[float] = None
    role: str = "thinking"
    timeout: float = 900.0
    purpose: str = "chat"


@dataclass
class EngineResult:
    text: str = ""
    reasoning: str = ""
    usage: dict = field(default_factory=dict)  # the usage record (see make_usage)


# ------------------------------------------------------------------ small helpers

_SECRET_RE = re.compile(
    r"(sk-[A-Za-z0-9_\-]{12,}|ya29\.[A-Za-z0-9_\-]{12,}|AIza[A-Za-z0-9_\-]{20,}|"
    r"eyJ[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{10,}|Bearer\s+[A-Za-z0-9._\-]{16,}|"
    r"(?:api[_-]?key|token|secret|password)\s*[=:]\s*\S{6,})",
    re.IGNORECASE,
)


def redact(text: Any) -> str:
    """Strip anything key-like before it reaches a log or an error message."""
    return _SECRET_RE.sub("[redacted]", str(text or ""))


def work_root() -> Path:
    """The dedicated folder every CLI call runs in (empty, owned by the app)."""
    root = Path(tempfile.gettempdir()) / "crd_ai_engines"
    root.mkdir(parents=True, exist_ok=True)
    return root


def fmt_local_time(iso_or_epoch: Any) -> str:
    """'11:40 PM' style local time for a reset moment (ISO string or epoch)."""
    from datetime import datetime, timezone

    try:
        if isinstance(iso_or_epoch, (int, float)):
            dt = datetime.fromtimestamp(float(iso_or_epoch), tz=timezone.utc)
        else:
            s = str(iso_or_epoch or "").strip()
            if not s:
                return ""
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        local = dt.astimezone()
        now = datetime.now().astimezone()
        hour = local.strftime("%I:%M %p").lstrip("0")
        if local.date() == now.date():
            return hour
        return f"{local.strftime('%a')} {hour}"
    except Exception:
        return ""


def epoch_to_iso(epoch: Any) -> str:
    from datetime import datetime, timezone

    try:
        return datetime.fromtimestamp(float(epoch), tz=timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    except Exception:
        return ""


def make_usage(engine: str, model: str, *, input_tokens: int = 0, output_tokens: int = 0,
               cached_tokens: int = 0, thinking_tokens: int = 0, context_window: Optional[int] = None,
               duration_s: float = 0.0, list_price_usd: Optional[float] = None,
               limits: Optional[dict] = None, role: str = "thinking", served_by: str = "") -> dict:
    """The ONE usage record shape every engine returns (cost_usd is what the
    user pays per call: 0 for a subscription)."""
    return {
        "engine": engine,
        "model": model,
        "role": role,
        "input_tokens": int(input_tokens or 0),
        "output_tokens": int(output_tokens or 0),
        "cached_tokens": int(cached_tokens or 0),
        "thinking_tokens": int(thinking_tokens or 0),
        "context_window": context_window,
        "duration_s": round(float(duration_s or 0.0), 2),
        "cost_usd": 0.0,
        "list_price_usd": list_price_usd,
        "limits": limits or {},
        "served_by": served_by or engine,
        "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }


# ------------------------------------------------------------------ flattening

_IMG_RE = re.compile(r"^data:(image/[A-Za-z0-9.+\-]+);base64,(.*)$", re.DOTALL)


def _parts_of(content: Any) -> list:
    """Normalise one message's content to [("text", str) | ("image", mime, b64)]."""
    out: list = []
    if isinstance(content, str):
        return [("text", content)]
    if isinstance(content, list):
        for part in content:
            if isinstance(part, str):
                out.append(("text", part))
            elif isinstance(part, dict):
                if part.get("type") == "text":
                    out.append(("text", str(part.get("text") or "")))
                elif part.get("type") == "image_url":
                    url = (part.get("image_url") or {}).get("url") if isinstance(part.get("image_url"), dict) else part.get("image_url")
                    m = _IMG_RE.match(str(url or ""))
                    if m:
                        out.append(("image", m.group(1), m.group(2)))
                    else:
                        out.append(("text", "[a picture was attached but could not be read]"))
        return out
    return [("text", str(content or ""))]


def has_images(messages: list) -> bool:
    for m in messages or []:
        c = m.get("content") if isinstance(m, dict) else None
        if isinstance(c, list) and any(isinstance(p, dict) and p.get("type") == "image_url" for p in c):
            return True
    return False


_ROLE_LABELS = {"user": "USER", "assistant": "ASSISTANT", "system": "SYSTEM NOTE", "tool": "TOOL RESULT"}


def flatten_messages(messages: list) -> list:
    """Turn a chat history into ONE prompt: a list of text/image parts.

    A single user message goes through untouched. A longer conversation is
    written out as a labelled transcript (oldest first) ending with an
    instruction to write the next ASSISTANT reply — the CLIs take one prompt,
    not a message list.
    """
    msgs = [m for m in (messages or []) if isinstance(m, dict)]
    if len(msgs) == 1 and msgs[0].get("role", "user") == "user":
        return _parts_of(msgs[0].get("content"))
    parts: list = [("text", "Below is the conversation so far, oldest message first. Each message is labelled with who wrote it.\n")]
    for m in msgs:
        role = str(m.get("role") or "user")
        label = _ROLE_LABELS.get(role, role.upper())
        parts.append(("text", f"\n===== {label} =====\n"))
        parts.extend(_parts_of(m.get("content")))
    parts.append(("text", "\n===== END OF CONVERSATION =====\nWrite the next ASSISTANT message now. Reply with the message text only, without a label."))
    return parts


def parts_to_text(parts: list, image_paths: Optional[list] = None) -> str:
    """Join parts to plain text; pictures become '[Picture N]' markers (with the
    file path when the engine opens pictures from disk)."""
    chunks: list = []
    n = 0
    for p in parts:
        if p[0] == "text":
            chunks.append(p[1])
        else:
            n += 1
            if image_paths and n <= len(image_paths):
                chunks.append(f"\n[Picture {n} — open this file to see it: {image_paths[n - 1]}]\n")
            else:
                chunks.append(f"\n[Picture {n}]\n")
    return "".join(chunks)


def save_images(parts: list, folder: Path) -> list:
    """Write every image part to `folder`; returns the file paths in order."""
    paths: list = []
    n = 0
    for p in parts:
        if p[0] != "image":
            continue
        n += 1
        ext = {"image/png": "png", "image/jpeg": "jpg", "image/jpg": "jpg", "image/webp": "webp", "image/gif": "gif"}.get(p[1], "png")
        fp = folder / f"picture_{n}.{ext}"
        fp.write_bytes(base64.b64decode(p[2]))
        paths.append(str(fp))
    return paths


_LABEL_RE = re.compile(r"^\s*(?:=+\s*)?(?:ASSISTANT|Assistant)(?:\s*=+|\s*:)\s*\n?", re.MULTILINE)


def strip_reply_label(text: str) -> str:
    """Remove a leading 'ASSISTANT:' style label the model may have copied."""
    t = text or ""
    m = _LABEL_RE.match(t)
    if m:
        t = t[m.end():]
    return t.strip("\n") if t.startswith("\n") else t


# ------------------------------------------------------------------ child process

def kill_tree(pid: int) -> None:
    """Kill a process and everything it started (Windows: taskkill /T /F)."""
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=CREATE_NO_WINDOW, timeout=15)
    except Exception as exc:
        logger.warning("[AIEngine] Could not stop process %s cleanly: %s", pid, exc)


class ProcRun:
    """Run a CLI with a prompt on STDIN and read its output lines asynchronously.

    Uses threads (not asyncio subprocesses) so it works under any Windows event
    loop. Cancelling the awaiting task kills the whole process tree.
    """

    def __init__(self, cmd: list, cwd: str, env: dict, stdin_text: str):
        self.cmd = cmd
        self.cwd = cwd
        self.env = env
        self.stdin_text = stdin_text
        self.proc: Optional[subprocess.Popen] = None
        self.stderr_buf: list = []
        self.returncode: Optional[int] = None

    async def lines(self, timeout: float) -> AsyncIterator[str]:
        loop = asyncio.get_running_loop()
        q: asyncio.Queue = asyncio.Queue()
        try:
            self.proc = subprocess.Popen(
                self.cmd, cwd=self.cwd, env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
            )
        except FileNotFoundError as exc:
            raise EngineError("The program for this AI engine could not be started (file not found).", "not_installed", str(exc))
        proc = self.proc
        data = self.stdin_text.encode("utf-8")

        def _write():
            try:
                proc.stdin.write(data)
            except Exception:
                pass
            finally:
                try:
                    proc.stdin.close()
                except Exception:
                    pass

        def _read_out():
            try:
                for raw in iter(proc.stdout.readline, b""):
                    loop.call_soon_threadsafe(q.put_nowait, raw.decode("utf-8", "replace").rstrip("\r\n"))
            except Exception:
                pass
            finally:
                loop.call_soon_threadsafe(q.put_nowait, None)

        def _read_err():
            try:
                for raw in iter(proc.stderr.readline, b""):
                    self.stderr_buf.append(raw.decode("utf-8", "replace").rstrip("\r\n"))
            except Exception:
                pass

        for fn in (_write, _read_out, _read_err):
            threading.Thread(target=fn, daemon=True).start()
        deadline = time.monotonic() + timeout
        try:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise EngineError(f"The AI engine did not answer within {int(timeout)} seconds.", "timeout")
                try:
                    line = await asyncio.wait_for(q.get(), timeout=min(remaining, 15.0))
                except asyncio.TimeoutError:
                    yield ""  # heartbeat so the caller can show "still thinking"
                    continue
                if line is None:
                    break
                yield line
            try:
                self.returncode = await loop.run_in_executor(None, lambda: proc.wait(timeout=20))
            except Exception:
                self.returncode = proc.poll()
        except BaseException:
            self.kill()
            raise
        finally:
            if proc.poll() is None:
                self.kill()

    def kill(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            kill_tree(self.proc.pid)

    @property
    def stderr_text(self) -> str:
        return redact("\n".join(self.stderr_buf)[-2000:])

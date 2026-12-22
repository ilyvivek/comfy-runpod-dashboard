"""Shared bits for the batch1213_* harness cases (the 2026-12-13 batch).

Offline checks import the REAL backend modules, work in temp folders and never touch
the network, a pod or the user's live data (read-only reads of dist/ at most).
"""
from __future__ import annotations

import asyncio
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def blog(label: str, msg: str) -> None:
    print(f"[harness {label} {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def norm(text: str) -> str:
    """Collapse all whitespace so a marker matches across line breaks."""
    return re.sub(r"\s+", " ", text)


def log_lines(harness: dict) -> list[str]:
    return list(harness["log_watcher"].raw_lines)


async def wait_log(harness: dict, needle: str, start_idx: int, timeout_s: float) -> str | None:
    """Wait for a log line containing `needle` at index >= start_idx. Returns the line or None."""
    end = time.time() + timeout_s
    while time.time() < end:
        lines = harness["log_watcher"].raw_lines
        for ln in lines[start_idx:]:
            if needle in ln:
                return ln
        await asyncio.sleep(0.5)
    return None


def lines_since(harness: dict, start_idx: int, needle: str) -> list[str]:
    return [ln for ln in harness["log_watcher"].raw_lines[start_idx:] if needle in ln]


def raw_get(harness_url: str, path: str, timeout: float = 20.0):
    """GET returning (status, headers dict, body bytes)."""
    with urllib.request.urlopen(f"{harness_url}{path}", timeout=timeout) as r:
        return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()


def post_json(base: str, path: str, payload: dict, timeout: float = 240.0) -> dict:
    req = urllib.request.Request(
        f"{base}{path}", data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def app_base(harness: dict) -> str:
    url = str(harness.get("app_url") or "http://127.0.0.1:8777/")
    return url.rstrip("/")


async def noop(harness: dict) -> None:
    return None


def stream_chat(base: str, message: str, history: list, conversation_id: str, timeout_s: float = 240.0) -> dict:
    """POST one turn to the REAL streaming chat endpoint and read it to the end.

    Returns {"done": <done event or None>, "error": <message or "">, "events": N, "seconds": float}.
    """
    t0 = time.time()
    body = json.dumps({"message": message, "history": history, "ui_state": {}, "conversation_id": conversation_id}).encode("utf-8")
    req = urllib.request.Request(f"{base}/api/assistant/chat/stream", data=body,
                                 headers={"Content-Type": "application/json"}, method="POST")
    done = None
    error = ""
    n = 0
    with urllib.request.urlopen(req, timeout=timeout_s) as r:
        for raw in r:
            if time.time() - t0 > timeout_s:
                error = "client-side time limit reached"
                break
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            try:
                evt = json.loads(line[5:].strip())
            except Exception:
                continue
            n += 1
            if evt.get("type") == "done":
                done = evt
                break
            if evt.get("type") == "error":
                error = str(evt.get("message") or evt)
                break
    return {"done": done, "error": error, "events": n, "seconds": time.time() - t0}


def usage_rows_since(path: Path, skip_lines: int) -> list[dict]:
    """Ledger rows appended after the first `skip_lines` lines."""
    rows: list[dict] = []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return rows
    for ln in lines[skip_lines:]:
        try:
            rows.append(json.loads(ln))
        except Exception:
            pass
    return rows


def count_lines(path: Path) -> int:
    try:
        return len(path.read_text(encoding="utf-8", errors="replace").splitlines())
    except OSError:
        return 0


# live timing: wrap every public helper action (scripts/test/live.py)
try:
    import live as _live
    _live.instrument(__name__)
except Exception:  # noqa: BLE001
    pass

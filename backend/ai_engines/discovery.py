"""Find the Claude and Antigravity command-line programs and report their status.

Nothing is hard-coded to one version: the Claude program lives inside the VS Code
(or Antigravity) extension folder whose name changes on every update, so the
newest match wins. All log lines are prefixed [AIEngine].
"""
from __future__ import annotations

import glob
import json
import logging
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Optional

from backend.ai_engines.base import CREATE_NO_WINDOW

logger = logging.getLogger("AIEngine")

_CACHE: dict = {}
_TTL = 60.0


def _ver_key(path: str) -> tuple:
    m = re.search(r"anthropic\.claude-code-(\d+(?:\.\d+)*)", path.replace("\\", "/"))
    if not m:
        return (0,)
    return tuple(int(x) for x in m.group(1).split("."))


def find_claude() -> Optional[str]:
    """Path to claude.exe (newest extension copy first, then PATH)."""
    home = os.path.expanduser("~")
    found: list = []
    for base in (".vscode", ".antigravity", ".cursor", ".vscode-insiders"):
        pattern = os.path.join(home, base, "extensions", "anthropic.claude-code-*", "resources", "native-binary", "claude.exe")
        found.extend(glob.glob(pattern))
    if found:
        found.sort(key=_ver_key, reverse=True)
        return found[0]
    return shutil.which("claude")


def find_agy() -> Optional[str]:
    """Path to the Antigravity command-line program (agy.exe)."""
    p = Path(os.path.expanduser("~")) / ".gemini" / "bin" / "agy.exe"
    if p.exists():
        return str(p)
    return shutil.which("agy")


def _run(cmd: list, timeout: float = 25.0) -> tuple:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=CREATE_NO_WINDOW,
                           encoding="utf-8", errors="replace")
        return r.returncode, (r.stdout or ""), (r.stderr or "")
    except Exception as exc:
        return -1, "", str(exc)


def claude_status(force: bool = False) -> dict:
    c = _CACHE.get("claude")
    if c and not force and time.time() - c["t"] < _TTL:
        return c["v"]
    path = find_claude()
    out: dict[str, Any] = {"engine": "claude_cli", "installed": bool(path), "path": path or "", "version": "", "signed_in": False, "account": ""}
    if path:
        rc, so, _ = _run([path, "--version"], 20)
        out["version"] = so.strip().splitlines()[0] if so.strip() else ""
        rc, so, se = _run([path, "auth", "status"], 25)
        try:
            d = json.loads(so)
            out["signed_in"] = bool(d.get("loggedIn"))
            out["account"] = str(d.get("authMethod") or "")
        except Exception:
            out["signed_in"] = False
            out["note"] = (se or so)[:200]
    _CACHE["claude"] = {"t": time.time(), "v": out}
    logger.info("[AIEngine] Claude program: installed=%s, signed in=%s, version=%s, path=%s", out["installed"], out["signed_in"], out["version"], out["path"])
    return out


def agy_status(force: bool = False) -> dict:
    c = _CACHE.get("agy")
    if c and not force and time.time() - c["t"] < _TTL:
        return c["v"]
    path = find_agy()
    out: dict[str, Any] = {"engine": "antigravity_cli", "installed": bool(path), "path": path or "", "version": "", "signed_in": False, "account": ""}
    if path:
        rc, so, _ = _run([path, "--version"], 20)
        out["version"] = so.strip().splitlines()[0] if so.strip() else ""
        rc, so, se = _run([path, "login", "--status"], 25)
        out["signed_in"] = rc == 0
        m = re.search(r"Signed in as\s+(\S+)", so or "")
        if m:
            out["account"] = m.group(1)
    _CACHE["agy"] = {"t": time.time(), "v": out}
    logger.info("[AIEngine] Antigravity program: installed=%s, signed in=%s, version=%s, path=%s", out["installed"], out["signed_in"], out["version"], out["path"])
    return out

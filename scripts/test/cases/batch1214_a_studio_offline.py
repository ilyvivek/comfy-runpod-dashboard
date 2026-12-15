"""CASES: batch1214_a_studio_offline

OFFLINE (needs_app = False; no pod, no network, no mutation of live dist/ data).
Tests all pure-logic and local-file pieces of the 2026-12-14 Comfy Studio +
"Use VS Code for Agent" integration:
  1. load_use_vscode_agent_setting / save_use_vscode_agent_setting round-trip in a temp store
  2. Comfy Studio Flash-only PreInvocation hook (allows Flash, blocks Pro/High/auto)
  3. Comfy Studio no-code-edit PreToolUse hook (blocks edit_file/write_file/mutating commands)
  4. Antigravity plugin manifest, bundled side-pane HTML, stdio MCP handshake, and
     approval-gate refusal when user_confirmed=false
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers.b1213 import ROOT, noop  # noqa: E402

name = "batch1214_a_studio_offline"
needs_app = False

STUDIO_DIR = Path(r"f:\Stash\comfy-studio")
PLUGIN_DIR = Path.home() / ".gemini" / "config" / "plugins" / "comfy-studio"


async def setup(harness: dict) -> None:
    return None


async def teardown(harness: dict) -> None:
    return None


async def _check_setting_roundtrip(harness: dict) -> dict:
    import backend.data_paths as dp
    import backend.generation_queue as gq

    orig_data_file = dp.data_file
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        dp.data_file = lambda fn: tmp_path / fn
        try:
            default_val = gq.load_use_vscode_agent_setting()
            if default_val is not False:
                return {"ok": False, "evidence": f"expected default False, got {default_val!r}"}
            gq.save_use_vscode_agent_setting(True)
            on_val = gq.load_use_vscode_agent_setting()
            gq.save_use_vscode_agent_setting(False)
            off_val = gq.load_use_vscode_agent_setting()
            raw = json.loads((tmp_path / "app_settings.json").read_text(encoding="utf-8"))
            if on_val is not True or off_val is not False or raw.get("use_vscode_agent") is not False:
                return {"ok": False, "evidence": f"round-trip mismatch: on={on_val}, off={off_val}, raw={raw}"}
            return {"ok": True, "evidence": "default=False -> save(True)=True -> save(False)=False in temp app_settings.json"}
        finally:
            dp.data_file = orig_data_file


def _run_hook(script: Path, payload: dict) -> dict:
    proc = subprocess.run(
        ["node", str(script)],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        timeout=15,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"hook exited {proc.returncode}: {proc.stderr}")
    return json.loads(proc.stdout.strip() or "{}")


async def _check_flash_guard_hook(harness: dict) -> dict:
    hook = STUDIO_DIR / ".agents" / "hooks" / "flash_guard.js"
    if not hook.exists():
        return {"ok": False, "evidence": f"missing hook: {hook}"}
    try:
        allow_low = _run_hook(hook, {"modelName": "gemini-4-hydrogen-low"})
        allow_med = _run_hook(hook, {"modelName": "gemini-4-hydrogen-medium"})
        allow_son_low = _run_hook(hook, {"modelName": "claude-sonnet-5-5-low"})
        allow_son_med = _run_hook(hook, {"modelName": "claude-sonnet-5-5-medium"})
        block_h_high = _run_hook(hook, {"modelName": "gemini-4-hydrogen-high"})
        block_son_high = _run_hook(hook, {"modelName": "claude-sonnet-5-5-high"})
        block_opus = _run_hook(hook, {"modelName": "claude-opus-5-5-low"})
        block_carbon = _run_hook(hook, {"modelName": "gemini-4-carbon-low"})
        block_neon = _run_hook(hook, {"modelName": "gemini-4-neon-high"})
        block_auto = _run_hook(hook, {"modelName": "auto"})
    except Exception as exc:
        return {"ok": False, "evidence": f"hook execution error: {exc}"}

    if allow_low != {} or allow_med != {}:
        return {"ok": False, "evidence": f"Hydrogen Low/Medium unexpectedly blocked: low={allow_low}, med={allow_med}"}
    if allow_son_low != {} or allow_son_med != {}:
        return {"ok": False, "evidence": f"Sonnet Low/Medium unexpectedly blocked: low={allow_son_low}, med={allow_son_med}"}
    for label, res in [("hydrogen-high", block_h_high), ("sonnet-high", block_son_high), ("opus", block_opus), ("carbon", block_carbon), ("neon", block_neon), ("auto", block_auto)]:
        if res.get("terminationBehavior") != "terminate":
            return {"ok": False, "evidence": f"{label} was not terminated: {res}"}
        steps = res.get("injectSteps") or []
        msg = (steps[0].get("errorMessage") or {}).get("userMessage", "") if steps else ""
        if "Hydrogen" not in msg:
            return {"ok": False, "evidence": f"{label} error message missing Hydrogen guidance: {msg!r}"}
    return {"ok": True, "evidence": "flash_guard.js allowed Hydrogen and Sonnet Low/Medium and terminated High effort, Opus, Carbon, Neon, and auto"}


async def _check_studio_guard_hook(harness: dict) -> dict:
    hook = STUDIO_DIR / ".agents" / "hooks" / "studio_guard.js"
    if not hook.exists():
        return {"ok": False, "evidence": f"missing hook: {hook}"}
    try:
        d_edit = _run_hook(hook, {"toolCall": {"name": "edit_file", "args": {"Path": str(ROOT / "backend/main.py")}}})
        d_write = _run_hook(hook, {"toolCall": {"name": "write_file", "args": {"Path": str(ROOT / "dist/assistant_guidelines.md")}}})
        d_git = _run_hook(hook, {"toolCall": {"name": "run_command", "args": {"CommandLine": "git commit -m test"}}})
        d_build = _run_hook(hook, {"toolCall": {"name": "run_command", "args": {"CommandLine": "scripts\\build_exe.bat"}}})
        a_read = _run_hook(hook, {"toolCall": {"name": "run_command", "args": {"CommandLine": "Get-Date"}}})
    except Exception as exc:
        return {"ok": False, "evidence": f"hook execution error: {exc}"}

    for lbl, res in [("edit_file", d_edit), ("write_file", d_write), ("git commit", d_git), ("build_exe", d_build)]:
        if res.get("decision") != "deny":
            return {"ok": False, "evidence": f"expected deny for {lbl}, got {res}"}
    if a_read.get("decision") != "allow":
        return {"ok": False, "evidence": f"expected allow for safe read command, got {a_read}"}
    return {"ok": True, "evidence": "studio_guard.js denied edit_file/write_file/git/build_exe and allowed benign command"}


async def _check_plugin_and_mcp_protocol(harness: dict) -> dict:
    pjson = PLUGIN_DIR / "plugin.json"
    mjson = PLUGIN_DIR / "mcp_config.json"
    server = PLUGIN_DIR / "server.mjs"
    ui_html = PLUGIN_DIR / "ui" / "studio_pane.html"
    missing = [str(p) for p in (pjson, mjson, server, ui_html) if not p.exists()]
    if missing:
        return {"ok": False, "evidence": f"missing plugin files: {missing}"}

    html_bytes = ui_html.stat().st_size
    html_text = ui_html.read_text(encoding="utf-8")
    if html_bytes <= 1000 or html_bytes >= 10 * 1024 * 1024 or '<script type="module">' not in html_text:
        return {"ok": False, "evidence": f"unexpected studio_pane.html size={html_bytes} or missing module script"}

    # Stdio MCP protocol + approval-gate refusal check (no running dashboard needed)
    reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "harness", "version": "1.0"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        {"jsonrpc": "2.0", "id": 3, "method": "resources/list", "params": {}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "preview_memory_edit", "arguments": {"target": "guidelines", "find": "old", "replace": "new", "reason": "harness test"}}},
        {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "apply_approved_memory_edit", "arguments": {"user_confirmed": False, "confirmation_quote": "none", "target": "guidelines", "find": "old", "replace": "new"}}},
    ]
    proc = subprocess.Popen(
        ["node", str(server)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    responses = {}
    try:
        for r in reqs:
            proc.stdin.write(json.dumps(r) + "\n")
        proc.stdin.flush()
        proc.stdin.close()
        out, err = proc.communicate(timeout=15)
        for line in out.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
                if "id" in msg:
                    responses[msg["id"]] = msg
            except Exception:
                pass
    finally:
        if proc.poll() is None:
            proc.kill()

    tools = (responses.get(2, {}).get("result") or {}).get("tools") or []
    resources = (responses.get(3, {}).get("result") or {}).get("resources") or []
    preview_res = (responses.get(4, {}).get("result") or {})
    refuse_res = responses.get(5, {})

    pane_tool = next((t for t in tools if t.get("name") == "open_studio_pane"), None)
    if not pane_tool:
        return {"ok": False, "evidence": f"open_studio_pane tool missing (found {len(tools)} tools)"}
    entrypoints = ((pane_tool.get("_meta") or {}).get("com.google.antigravity/ui") or {}).get("entrypoints") or []
    if not any(ep.get("type") == "aux_pane" for ep in entrypoints):
        return {"ok": False, "evidence": f"aux_pane entrypoint missing on open_studio_pane: {pane_tool.get('_meta')}"}
    if not any(r.get("uri") == "ui://comfy-studio/pane.html" and r.get("mimeType") == "text/html;profile=mcp-app" for r in resources):
        return {"ok": False, "evidence": f"UI resource missing or wrong MIME: {resources}"}
    preview_text = ((preview_res.get("content") or [{}])[0]).get("text", "")
    if "AWAITING USER APPROVAL" not in preview_text:
        return {"ok": False, "evidence": f"preview_memory_edit missing approval warning: {preview_text[:180]}"}
    refuse_is_err = bool((refuse_res.get("result") or {}).get("isError")) or ("error" in refuse_res)
    if not refuse_is_err:
        return {"ok": False, "evidence": f"apply_approved_memory_edit did NOT refuse user_confirmed=false: {refuse_res}"}

    return {
        "ok": True,
        "evidence": f"{len(tools)} tools, aux_pane entrypoint OK, studio_pane.html={html_bytes // 1024} KB, preview+refusal gate verified",
    }


checks = [
    {"name": "Use VS Code for Agent setting round-trip (temp store)", "fn": _check_setting_roundtrip},
    {"name": "Comfy Studio Flash-only PreInvocation hook", "fn": _check_flash_guard_hook},
    {"name": "Comfy Studio no-code-edit PreToolUse hook", "fn": _check_studio_guard_hook},
    {"name": "Comfy Studio plugin, side-pane bundle, and approval gate", "fn": _check_plugin_and_mcp_protocol},
]

"""CASES: batch1214_b_vscode_agent_live

LIVE but FREE (real packaged exe + real Playwright UI + real stdio MCP bridge;
no pod, no AI call, no money). Tests:
  1. New backend API endpoints (/api/settings/agent-mode, /api/queue/settings,
     /api/default-models/resolve valid + invalid 422, /api/studio/launch-pod 409 on 0 models)
  2. Real UI "Use VS Code for Agent" toggle in System view: hides #assistant-panel,
     shows #vscode-agent-banner and two-column Generations + Queue panels, Settings button
     jumps back to System, and turning OFF restores #assistant-panel (screenshots captured
     for every visual state!)
  3. Live Comfy Studio MCP server calls against the running dashboard (open_studio_pane,
     get_dashboard_state, resolve_default_models, search_models, list_recipes,
     list_characters_and_body_types, list_recent_outputs, app_get_live_snapshot with thumbs)
"""
from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import app_base, blog, post_json  # noqa: E402

name = "batch1214_b_vscode_agent_live"
LABEL = "batch1214_b"
PLUGIN_SERVER = Path.home() / ".gemini" / "config" / "plugins" / "comfy-studio" / "server.mjs"
SHOTS_DIR = Path(__file__).resolve().parent.parent / "results" / "screenshots"


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)
    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    # Remember original agent-mode setting so teardown restores it cleanly.
    orig = harness["http_get"]("/api/settings/agent-mode", timeout=10.0) or {}
    harness["b1214_orig_agent_mode"] = bool(orig.get("use_vscode_agent", False))


async def teardown(harness: dict) -> None:
    try:
        orig = bool(harness.get("b1214_orig_agent_mode", False))
        post_json(app_base(harness), "/api/settings/agent-mode", {"use_vscode_agent": orig}, timeout=10.0)
    except Exception:
        pass
    await aflow.standard_teardown(harness, LABEL)


def _post_expect_status(base: str, path: str, payload: dict) -> tuple[int, str]:
    req = urllib.request.Request(
        f"{base}{path}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15.0) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


async def _check_backend_endpoints(harness: dict) -> dict:
    base = app_base(harness)
    qs = harness["http_get"]("/api/queue/settings", timeout=10.0)
    if not qs or not qs.get("ok") or not isinstance(qs.get("auto_terminate"), bool):
        return {"ok": False, "evidence": f"unexpected /api/queue/settings: {qs}"}

    # Toggle agent-mode via API and verify GET reflects it
    r_on = post_json(base, "/api/settings/agent-mode", {"use_vscode_agent": True}, timeout=10.0)
    g_on = harness["http_get"]("/api/settings/agent-mode", timeout=10.0)
    r_off = post_json(base, "/api/settings/agent-mode", {"use_vscode_agent": False}, timeout=10.0)
    g_off = harness["http_get"]("/api/settings/agent-mode", timeout=10.0)
    if not (r_on.get("use_vscode_agent") is True and g_on.get("use_vscode_agent") is True and r_off.get("use_vscode_agent") is False and g_off.get("use_vscode_agent") is False):
        return {"ok": False, "evidence": f"agent-mode API mismatch: {r_on}, {g_on}, {r_off}, {g_off}"}

    # Default models resolve (valid + invalid double-base 422)
    resolved = post_json(base, "/api/default-models/resolve", {}, timeout=15.0)
    if not resolved.get("ok") or not resolved.get("models"):
        return {"ok": False, "evidence": f"/api/default-models/resolve returned empty: {resolved}"}
    bad_code, bad_body = _post_expect_status(
        base,
        "/api/default-models/resolve",
        {"add_models": [{"filename": "fake_second_base.safetensors", "type": "checkpoints"}]},
    )
    if bad_code != 422:
        return {"ok": False, "evidence": f"expected 422 for second base model, got {bad_code}: {bad_body[:160]}"}

    # Studio launch-pod with 0 queued models must refuse with 409 (no pod launched!)
    post_json(base, "/api/queue/cancel-all", {}, timeout=10.0)
    post_json(base, "/api/queue/clear", {}, timeout=10.0)
    zero_code, zero_body = _post_expect_status(base, "/api/studio/launch-pod", {"models": [], "use_default_models": False})
    if zero_code != 409:
        return {"ok": False, "evidence": f"expected 409 on 0-model /api/studio/launch-pod, got {zero_code}: {zero_body[:160]}"}

    return {
        "ok": True,
        "evidence": f"/api/queue/settings OK (auto_terminate={qs['auto_terminate']}), agent-mode round-trip OK, default-models resolved {len(resolved['models'])} models (+422 guard), 0-model launch refused with 409",
    }


async def _check_ui_agent_mode_toggle(harness: dict) -> dict:
    page = harness["driver"].page
    base = app_base(harness)

    # Start with mode OFF and navigate to System view
    post_json(base, "/api/settings/agent-mode", {"use_vscode_agent": False}, timeout=10.0)
    await asyncio.sleep(0.6)
    await page.evaluate("() => { const b = document.getElementById('rail-system'); if (b) b.click(); }")
    await asyncio.sleep(0.8)

    card_info = await page.evaluate("""() => {
        const card = document.getElementById('agent-mode-card');
        const chk = document.getElementById('toggle-use-vscode-agent');
        const lbl = card ? card.querySelector('.toggle-label') : null;
        return {
            hasCard: !!card,
            hasChk: !!chk,
            checked: chk ? chk.checked : null,
            labelText: lbl ? lbl.textContent.trim() : '',
            systemActive: document.getElementById('view-system')?.classList.contains('active') || false,
        };
    }""")
    if not (card_info["hasCard"] and card_info["hasChk"] and card_info["labelText"] == "Use VS Code for Agent"):
        return {"ok": False, "evidence": f"System Agent Mode card mismatch: {card_info}"}

    shot_sys = SHOTS_DIR / "batch1214_b_01_system_toggle_off.png"
    await page.screenshot(path=str(shot_sys))
    blog(LABEL, f"Saved screenshot: {shot_sys}")

    # Toggle ON through the real checkbox in System view
    await page.evaluate("""() => {
        const chk = document.getElementById('toggle-use-vscode-agent');
        chk.checked = true;
        chk.dispatchEvent(new Event('change', { bubbles: true }));
    }""")
    await asyncio.sleep(1.0)

    # Switch to Chat/Home view and verify chatbox hidden, banner + 2-column panels visible
    await page.evaluate("() => { const b = document.getElementById('rail-chat'); if (b) b.click(); }")
    await asyncio.sleep(0.8)

    on_state = await page.evaluate("""() => {
        const bodyOn = document.body.classList.contains('vscode-agent-mode');
        const panel = document.getElementById('assistant-panel');
        const banner = document.getElementById('vscode-agent-banner');
        const gen = document.getElementById('chat-gen-panel');
        const queue = document.getElementById('chat-queue-panel');
        const pStyle = panel ? getComputedStyle(panel) : null;
        const bStyle = banner ? getComputedStyle(banner) : null;
        const gRect = gen ? gen.getBoundingClientRect() : null;
        const qRect = queue ? queue.getBoundingClientRect() : null;
        return {
            bodyOn,
            panelDisplay: pStyle ? pStyle.display : '',
            bannerHidden: banner ? banner.hidden : true,
            bannerDisplay: bStyle ? bStyle.display : '',
            genWidth: gRect ? Math.round(gRect.width) : 0,
            genHeight: gRect ? Math.round(gRect.height) : 0,
            queueWidth: qRect ? Math.round(qRect.width) : 0,
            queueHeight: qRect ? Math.round(qRect.height) : 0,
            sideBySide: !!(gRect && qRect && qRect.left > gRect.left + 100),
        };
    }""")
    shot_on = SHOTS_DIR / "batch1214_b_02_vscode_agent_on.png"
    await page.screenshot(path=str(shot_on))
    blog(LABEL, f"Saved screenshot: {shot_on}")

    if not (
        on_state["bodyOn"]
        and on_state["panelDisplay"] == "none"
        and not on_state["bannerHidden"]
        and on_state["bannerDisplay"] != "none"
        and on_state["genWidth"] > 200
        and on_state["queueWidth"] > 200
        and on_state["sideBySide"]
    ):
        return {"ok": False, "evidence": f"External agent ON layout wrong: {on_state}"}

    # Click the banner's "Agent settings" button -> must switch back to System view
    await page.evaluate("() => { const b = document.getElementById('btn-vscode-agent-settings'); if (b) b.click(); }")
    await asyncio.sleep(0.6)
    sys_active = await page.evaluate("() => document.getElementById('view-system')?.classList.contains('active') || false")
    if not sys_active:
        return {"ok": False, "evidence": "Clicking #btn-vscode-agent-settings did not switch to System view"}

    # Toggle OFF and verify built-in chatbox is restored cleanly
    await page.evaluate("""() => {
        const chk = document.getElementById('toggle-use-vscode-agent');
        chk.checked = false;
        chk.dispatchEvent(new Event('change', { bubbles: true }));
    }""")
    await asyncio.sleep(0.8)
    await page.evaluate("() => { const b = document.getElementById('rail-chat'); if (b) b.click(); }")
    await asyncio.sleep(0.8)

    off_state = await page.evaluate("""() => {
        const bodyOn = document.body.classList.contains('vscode-agent-mode');
        const panel = document.getElementById('assistant-panel');
        const banner = document.getElementById('vscode-agent-banner');
        return {
            bodyOn,
            panelDisplay: panel ? getComputedStyle(panel).display : '',
            bannerHidden: banner ? banner.hidden : false,
        };
    }""")
    shot_off = SHOTS_DIR / "batch1214_b_03_restored_in_app_chat.png"
    await page.screenshot(path=str(shot_off))
    blog(LABEL, f"Saved screenshot: {shot_off}")

    if off_state["bodyOn"] or off_state["panelDisplay"] == "none" or not off_state["bannerHidden"]:
        return {"ok": False, "evidence": f"In-app chat did not restore cleanly when toggled OFF: {off_state}"}

    return {
        "ok": True,
        "evidence": f"Toggle ON hid chatbox + showed banner + 2-col panels (gen={on_state['genWidth']}px, queue={on_state['queueWidth']}px); banner jump to System worked; toggle OFF restored chatbox. Screenshots saved.",
    }


def _mcp_batch(calls: list[tuple[str, dict]]) -> dict[int, dict]:
    reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "harness-live", "version": "1.0"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
    ]
    for idx, (tool_name, tool_args) in enumerate(calls, start=2):
        reqs.append({"jsonrpc": "2.0", "id": idx, "method": "tools/call", "params": {"name": tool_name, "arguments": tool_args}})
    proc = subprocess.Popen(
        ["node", str(PLUGIN_SERVER)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    out_map = {}
    try:
        for r in reqs:
            proc.stdin.write(json.dumps(r) + "\n")
        proc.stdin.flush()
        proc.stdin.close()
        out, err = proc.communicate(timeout=30)
        for line in out.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
                if "id" in msg:
                    out_map[msg["id"]] = msg
            except Exception:
                pass
    finally:
        if proc.poll() is None:
            proc.kill()
    return out_map


async def _check_live_mcp_tools(harness: dict) -> dict:
    calls = [
        ("open_studio_pane", {}),
        ("get_dashboard_state", {"output_limit": 5}),
        ("resolve_default_models", {}),
        ("search_models", {"type": "loras", "limit": 5}),
        ("list_recipes", {}),
        ("list_characters_and_body_types", {}),
        ("list_recent_outputs", {"limit": 5}),
        ("app_get_live_snapshot", {}),
    ]
    res_map = await asyncio.to_thread(_mcp_batch, calls)
    for idx, (tool_name, _) in enumerate(calls, start=2):
        msg = res_map.get(idx)
        if not msg or "error" in msg or (msg.get("result") or {}).get("isError"):
            return {"ok": False, "evidence": f"MCP tool {tool_name} failed: {msg}"}

    pane_sc = (res_map[2].get("result") or {}).get("structuredContent") or {}
    snap_sc = (res_map[9].get("result") or {}).get("structuredContent") or {}
    if not pane_sc.get("reachable") or not snap_sc.get("reachable"):
        return {"ok": False, "evidence": f"MCP bridge reported dashboard unreachable: {pane_sc}"}
    # Verify open_studio_pane stays lightweight (no base64 thumbs) while app_get_live_snapshot carries thumbs!
    pane_has_thumbs = any(bool(o.get("thumb_data_uri")) for o in (pane_sc.get("outputs") or []))
    snap_thumbs = sum(1 for o in (snap_sc.get("outputs") or []) if str(o.get("thumb_data_uri") or "").startswith("data:image/"))
    if pane_has_thumbs:
        return {"ok": False, "evidence": "open_studio_pane unexpectedly embedded thumbnails (risking 1 MiB trajectory cap)"}
    if (snap_sc.get("outputs") or []) and snap_thumbs == 0:
        return {"ok": False, "evidence": "app_get_live_snapshot returned outputs but 0 base64 thumbnails for side pane"}

    resolved_txt = ((res_map[4].get("result") or {}).get("content") or [{}])[0].get("text", "{}")
    resolved_obj = json.loads(resolved_txt)
    return {
        "ok": True,
        "evidence": f"All 8 live MCP tools succeeded (default stack={len(resolved_obj.get('models') or [])} models, side-pane snapshot thumbs={snap_thumbs}/{len(snap_sc.get('outputs') or [])})",
    }


checks = [
    {"name": "Backend agent-mode, queue settings, default-models resolve, and 0-model guard", "fn": _check_backend_endpoints},
    {"name": "UI Use VS Code for Agent toggle, two-column layout, restore, and screenshots", "fn": _check_ui_agent_mode_toggle},
    {"name": "Live Comfy Studio MCP tools & side-pane snapshot against running exe", "fn": _check_live_mcp_tools},
]

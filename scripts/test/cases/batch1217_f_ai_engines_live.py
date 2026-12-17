"""CASES: batch1217_f_ai_engines_live

LIVE UI + subscription verification (real app via debug port; no pod, no RunPod spend):
  1 Shortlist pill (#ai-cfg-pill) and Context & Usage pill (#ai-usage-pill) render below the chat header
  2 Shortlist popover opens on click and Ctrl+M, listing the seeded configurations
  3 Model Browser & Configuration Builder modal opens, switches engine filters, filters models
  4 Claude subscription endpoint test + Usage Details popover (limits, usage, context window)
  5 Google/Antigravity plan endpoint test + Usage Details popover (Gemini/Claude remaining %, context)

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1217_f_ai_engines_live
"""
from __future__ import annotations

import asyncio
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import app_base, post_json  # noqa: E402

name = "batch1217_f_ai_engines_live"
LABEL = "batch1217_f"
needs_app = True


def _get_json(base: str, path: str, timeout: float = 20.0) -> dict:
    with urllib.request.urlopen(f"{base}{path}", timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)
    try:
        await harness["driver"].switch_view("chat")
        await asyncio.sleep(0.4)
    except Exception:
        pass
    base = app_base(harness)
    try:
        cfgs = await asyncio.to_thread(_get_json, base, "/api/ai/configs")
        harness["_orig_ai_cfg"] = cfgs.get("active") or "everyday"
    except Exception:
        harness["_orig_ai_cfg"] = "everyday"


async def teardown(harness: dict) -> None:
    base = app_base(harness)
    orig = harness.get("_orig_ai_cfg") or "everyday"
    try:
        await asyncio.to_thread(post_json, base, f"/api/ai/configs/{orig}/activate", {})
    except Exception:
        pass
    try:
        page = harness["driver"].page
        await page.evaluate("() => { if (window.aiConfigUI) { window.aiConfigUI.closeBrowser(); window.aiConfigUI.setPopovers(false, false); } }")
    except Exception:
        pass
    await aflow.standard_teardown(harness, LABEL)


async def _check_pills_render(harness: dict) -> dict:
    page = harness["driver"].page
    await page.wait_for_selector("#ai-cfg-pill", state="visible", timeout=15000)
    await page.wait_for_selector("#ai-usage-pill", state="visible", timeout=15000)
    info = await page.evaluate("""() => ({
        cfgName: document.getElementById('ai-cfg-pill-name')?.textContent?.trim(),
        cfgEng: document.getElementById('ai-cfg-pill-eng')?.textContent?.trim(),
        ctxText: document.getElementById('ai-ctx-text')?.textContent?.trim(),
        meter: document.getElementById('ai-usage-meter')?.textContent?.trim(),
    })""")
    await harness["driver"].screenshot(f"{LABEL}_1_pills")
    if not info.get("cfgName"):
        return {"ok": False, "evidence": f"shortlist pill name empty: {info}"}
    return {"ok": True, "evidence": f"pills visible: {info}"}


async def _check_shortlist_popover(harness: dict) -> dict:
    page = harness["driver"].page
    await page.click("#ai-cfg-pill")
    await page.wait_for_selector("#ai-cfg-popover", state="visible", timeout=8000)
    names = await page.evaluate("""() => Array.from(document.querySelectorAll('#ai-cfg-list .ai-cfg-item-name')).map(el => el.textContent.trim())""")
    await harness["driver"].screenshot(f"{LABEL}_2_shortlist_popover")
    # Test Ctrl+M closes and re-opens
    await page.keyboard.press("Control+m")
    hidden_after = await page.evaluate("() => document.getElementById('ai-cfg-popover')?.hidden")
    await page.keyboard.press("Control+m")
    open_after = await page.evaluate("() => !document.getElementById('ai-cfg-popover')?.hidden")
    await page.keyboard.press("Escape")
    for want in ("Everyday", "Claude Sonnet", "Deep thinker", "Gemini"):
        if want not in names:
            return {"ok": False, "evidence": f"missing seeded config {want!r} in {names}"}
    if not hidden_after or not open_after:
        return {"ok": False, "evidence": f"Ctrl+M toggle failed (hidden_after={hidden_after}, open_after={open_after})"}
    return {"ok": True, "evidence": f"shortlist shows {names}; Ctrl+M toggle verified"}


async def _check_model_browser(harness: dict) -> dict:
    page = harness["driver"].page
    await page.click("#ai-cfg-pill")
    await page.wait_for_selector("#ai-cfg-open-browser", state="visible", timeout=8000)
    await page.click("#ai-cfg-open-browser")
    await page.wait_for_selector("#ai-browser-overlay", state="visible", timeout=8000)
    await page.wait_for_selector("#ai-model-rows .ai-model-row", state="visible", timeout=15000)
    await asyncio.sleep(0.3)
    counts = {}
    for fid in ("openrouter", "claude_cli", "antigravity_gemini", "antigravity_claude", "all"):
        btn = page.locator(f".ai-eng-btn[data-eng-filter='{fid}']")
        await btn.click()
        await asyncio.sleep(0.2)
        counts[fid] = await page.locator("#ai-model-rows .ai-model-row").count()
    await harness["driver"].screenshot(f"{LABEL}_3_model_browser")
    await page.click("#ai-browser-close")
    if counts.get("claude_cli", 0) < 3:
        return {"ok": False, "evidence": f"expected >= 3 Claude sub models in browser, got {counts}"}
    return {"ok": True, "evidence": f"model browser opened and filtered cleanly: {counts}"}


async def _check_claude_sub_live(harness: dict) -> dict:
    base = app_base(harness)
    page = harness["driver"].page
    engs = await asyncio.to_thread(_get_json, base, "/api/ai/engines")
    cl = next((e for e in engs.get("engines", []) if e.get("engine") == "claude_cli"), {})
    if not cl.get("installed") or not cl.get("signed_in"):
        return {"ok": False, "evidence": f"Claude CLI not installed/signed in on this machine: {cl}"}

    await asyncio.to_thread(post_json, base, "/api/ai/configs/claude-sonnet/activate", {})
    test_res = await asyncio.to_thread(post_json, base, "/api/ai/test", {"config_id": "claude-sonnet"}, 150.0)
    results = test_res.get("results") or []
    limit_only = bool(results) and all(r.get("kind") == "limit" for r in results)
    if not test_res.get("ok") and not limit_only:
        return {"ok": False, "evidence": f"Claude subscription live test failed: {test_res}"}

    live = await asyncio.to_thread(_get_json, base, "/api/ai/live")
    await page.evaluate("() => window.aiConfigUI && window.aiConfigUI.refreshAll()")
    await asyncio.sleep(0.4)
    await page.click("#ai-usage-pill")
    await page.wait_for_selector("#ai-usage-popover", state="visible", timeout=8000)
    await harness["driver"].screenshot(f"{LABEL}_4_claude_usage")
    await page.keyboard.press("Escape")
    return {"ok": True, "evidence": f"Claude sub live OK; limits={list((live.get('limits') or {}).keys())}; context={live.get('context')}"}


async def _check_google_plan_live(harness: dict) -> dict:
    base = app_base(harness)
    page = harness["driver"].page
    engs = await asyncio.to_thread(_get_json, base, "/api/ai/engines")
    ag = next((e for e in engs.get("engines", []) if e.get("engine") == "antigravity_cli"), {})
    if not ag.get("installed") or not ag.get("signed_in"):
        return {"ok": False, "evidence": f"Antigravity CLI not installed/signed in on this machine: {ag}"}

    await asyncio.to_thread(post_json, base, "/api/ai/configs/gemini/activate", {})
    test_res = await asyncio.to_thread(post_json, base, "/api/ai/test", {"config_id": "gemini"}, 150.0)
    if not test_res.get("ok"):
        return {"ok": False, "evidence": f"Google plan live test failed: {test_res}"}

    live = await asyncio.to_thread(_get_json, base, "/api/ai/live")
    await page.evaluate("() => window.aiConfigUI && window.aiConfigUI.refreshAll()")
    await asyncio.sleep(0.4)
    await page.click("#ai-usage-pill")
    await page.wait_for_selector("#ai-usage-popover", state="visible", timeout=8000)
    await harness["driver"].screenshot(f"{LABEL}_5_google_usage")
    await page.keyboard.press("Escape")
    return {"ok": True, "evidence": f"Google plan live OK; limits={live.get('limits')}; context={live.get('context')}"}


checks = [
    {"name": "shortlist & usage pills render in UI", "fn": _check_pills_render},
    {"name": "shortlist popover & Ctrl+M shortcut", "fn": _check_shortlist_popover},
    {"name": "model browser modal & engine filters", "fn": _check_model_browser},
    {"name": "Claude subscription live test & usage popover", "fn": _check_claude_sub_live},
    {"name": "Google plan live test & usage popover", "fn": _check_google_plan_live},
]

"""CASES: batch1218_g_engines_live

LIVE, REAL CHAT (free for subscriptions; one tiny OpenRouter reply at the end, no pod, no RunPod spend):
  For each engine - "Claude Sonnet" (Claude plan), "Gemini" (Google plan), and a temporary
  "Claude via Google plan" configuration - the case
    1 activates it, sends "Reply with one short sentence about candlelight." through the REAL chat box,
      waits for a reply bubble, then checks the log shows the right engine and "Isolation check ... CLEAN",
      and that the usage pill / popover shows THIS engine's numbers (no leftovers from another engine);
    2 attaches a real picture from the outputs folder through the chat's reference picker and asks the
      AI to describe it ("Looking" path), checking a reply appears.
  Finally "Everyday" is re-activated and the log must show OpenRouter serving a reply.
  An engine that says its limit is used up is recorded as a SKIP with the reset time, not a failure.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1218_g_engines_live
"""
from __future__ import annotations

import asyncio
import json
import re
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import app_base, post_json  # noqa: E402

name = "batch1218_g_engines_live"
LABEL = "batch1218_g"
needs_app = True
PROMPT = "Reply with one short sentence about candlelight."
LIMIT_RE = re.compile(r"limit|used up|exhaust|quota|resets?", re.I)


def _get_json(base: str, path: str, timeout: float = 20.0) -> dict:
    with urllib.request.urlopen(f"{base}{path}", timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _delete(base: str, path: str) -> None:
    req = urllib.request.Request(f"{base}{path}", method="DELETE")
    urllib.request.urlopen(req, timeout=20).read()


def _pick_image(harness: dict) -> Path | None:
    out = aflow.outputs_dir_for(harness)
    if not out.is_dir():
        return None
    for p in sorted(out.rglob("*.png"), reverse=True):
        try:
            if 20_000 < p.stat().st_size < 4_000_000:
                return p
        except OSError:
            continue
    return None


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)
    base = app_base(harness)
    try:
        await harness["driver"].switch_view("chat")
    except Exception:
        pass
    try:
        cfgs = await asyncio.to_thread(_get_json, base, "/api/ai/configs")
        harness["_orig_ai_cfg"] = cfgs.get("active") or "everyday"
        harness["_cfg_list"] = cfgs.get("configs") or []
    except Exception:
        harness["_orig_ai_cfg"] = "everyday"
        harness["_cfg_list"] = []
    # temporary "Claude via Google plan" configuration (a Claude model served by the Google plan engine)
    try:
        cat = await asyncio.to_thread(_get_json, base, "/api/ai/catalog", 90.0)
        claude_g = next((m for m in (cat.get("models") or []) if m.get("group") == "Claude via Google plan"), None)
        if claude_g:
            effs = claude_g.get("efforts") or []
            mid = claude_g["id"]
            role = {"engine": "antigravity_cli", "model": mid, "effort": "", "max_tokens": 0}
            res = await asyncio.to_thread(post_json, base, "/api/ai/configs", {"name": "Claude via Google plan", "note": "temporary test", "thinking": role, "looking": role, "fallback": {"mode": "stop", "config_id": ""}})
            harness["_temp_cfg_id"] = (res.get("config") or {}).get("id") or ""
            harness["_temp_cfg"] = bool(harness["_temp_cfg_id"])
        else:
            harness["_temp_cfg"] = False
    except Exception as exc:  # noqa: BLE001
        aflow.alog(harness, LABEL, f"could not create the temporary configuration: {exc}")
        harness["_temp_cfg"] = False


def _id_for(harness: dict, name_: str) -> str:
    for c in harness.get("_cfg_list") or []:
        if (c.get("name") or "").strip().lower() == name_.lower():
            return c.get("id")
    return ""


def _gemini_id(harness: dict) -> str:
    """The user's Gemini configuration, whatever its name ('Gemini 4 Carbon', ...): the first one whose thinking
    role is a Gemini model on the Google plan engine (a fixed name 'Gemini' gave HTTP 404 on 2026-12-18)."""
    for c in harness.get("_cfg_list") or []:
        t = c.get("thinking") or {}
        if t.get("engine") == "antigravity_cli" and str(t.get("model") or "").lower().startswith("gemini"):
            return c.get("id") or ""
    return ""


async def teardown(harness: dict) -> None:
    base = app_base(harness)
    orig = harness.get("_orig_ai_cfg") or "everyday"
    try:
        await asyncio.to_thread(post_json, base, f"/api/ai/configs/{orig}/activate", {})
    except Exception:
        pass
    if harness.get("_temp_cfg"):
        try:
            await asyncio.to_thread(_delete, base, f"/api/ai/configs/{harness.get('_temp_cfg_id')}")
        except Exception as exc:  # noqa: BLE001
            aflow.alog(harness, LABEL, f"temporary configuration delete failed: {exc}")
    await aflow.standard_teardown(harness, LABEL)


async def _count_replies(page) -> int:
    return await page.evaluate("() => document.querySelectorAll('#assistant-messages .msg-ai, #assistant-messages .msg-agent').length")


async def _new_chat(page) -> None:
    try:
        await page.evaluate("() => { const b = document.getElementById('assistant-clear'); if (b) b.click(); }")
        await asyncio.sleep(0.8)
    except Exception:
        pass


async def _wait_reply(page, before: int, timeout_s: float = 150.0) -> str:
    end = asyncio.get_event_loop().time() + timeout_s
    while asyncio.get_event_loop().time() < end:
        n = await _count_replies(page)
        if n > before:
            await asyncio.sleep(3.0)
            txt = await page.evaluate("() => { const l = document.querySelectorAll('#assistant-messages .msg-ai, #assistant-messages .msg-agent'); return l.length ? l[l.length-1].innerText : ''; }")
            if txt.strip():
                return txt.strip()
        await asyncio.sleep(1.0)
    return ""


def _log_since(harness: dict, idx: int) -> list[str]:
    return [e["message"] for e in harness["log_watcher"].events[idx:]]


async def _engine_round(harness: dict, cfg_id: str, cfg_name: str, engine_key: str, tag: str) -> dict:
    base = app_base(harness)
    page = harness["driver"].page
    drv = harness["driver"]
    act = await asyncio.to_thread(post_json, base, f"/api/ai/configs/{cfg_id}/activate", {})
    if act.get("ok") is False:
        return {"ok": False, "evidence": f"could not activate {cfg_name}: {act}"}
    await page.evaluate("() => window.aiConfigUI && window.aiConfigUI.refreshAll()")
    await _new_chat(page)
    idx = len(harness["log_watcher"].events)
    before = await _count_replies(page)
    await drv.send_prompt(PROMPT, timeout_s=20.0)
    reply = await _wait_reply(page, before)
    await drv.screenshot(f"{LABEL}_{tag}_chat")
    lines = _log_since(harness, idx)
    joined = "\n".join(lines)
    if not reply:
        if LIMIT_RE.search(joined):
            m = re.search(r"(resets?[^\n]{0,60})", joined, re.I)
            return {"ok": True, "evidence": f"SKIP {cfg_name}: the plan reports its limit is used up ({m.group(1) if m else 'reset time not given'})."}
        return {"ok": False, "evidence": f"{cfg_name}: no reply appeared in 150 s; log tail: {lines[-6:]}"}
    iso = [l for l in lines if "Isolation check" in l]
    clean = [l for l in iso if "CLEAN" in l and "NOT CLEAN" not in l]
    if not clean:
        return {"ok": False, "evidence": f"{cfg_name}: reply OK but no 'Isolation check ... CLEAN' line (saw {iso[-2:]})"}
    want = {"claude_cli": "(Claude)", "antigravity_cli": "(Antigravity)"}[engine_key]
    if want not in clean[-1]:
        return {"ok": False, "evidence": f"{cfg_name}: isolation line is for the wrong engine: {clean[-1]}"}
    # usage pill / popover belongs to this engine
    await page.evaluate("() => window.aiConfigUI && window.aiConfigUI.refreshAll()")
    await asyncio.sleep(0.6)
    await page.click("#ai-usage-pill")
    await page.wait_for_selector("#ai-usage-popover", state="visible", timeout=8000)
    pop = await page.evaluate("() => document.getElementById('ai-usage-popover').innerText")
    pill = await page.evaluate("() => document.getElementById('ai-usage-pill').innerText")
    await drv.screenshot(f"{LABEL}_{tag}_usage")
    await page.keyboard.press("Escape")
    leftovers = [w for w in ("Served by Relace", "OpenRouter") if w in pop]
    if leftovers:
        return {"ok": False, "evidence": f"{cfg_name}: usage popover shows another engine's data {leftovers}: {pop[:200]!r}"}
    return {"ok": True, "evidence": f"{cfg_name}: reply {reply[:70]!r}; {clean[-1][-90:]}; pill={pill!r}"}


async def _look_round(harness: dict, cfg_id: str, cfg_name: str, tag: str) -> dict:
    base = app_base(harness)
    page = harness["driver"].page
    drv = harness["driver"]
    img = _pick_image(harness)
    if not img:
        return {"ok": True, "evidence": "SKIP: no picture found in the outputs folder."}
    await asyncio.to_thread(post_json, base, f"/api/ai/configs/{cfg_id}/activate", {})
    await _new_chat(page)
    try:
        await page.set_input_files("#reference-file", str(img))
        await asyncio.sleep(2.5)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "evidence": f"{cfg_name}: could not attach {img.name}: {exc}"}
    idx = len(harness["log_watcher"].events)
    before = await _count_replies(page)
    await drv.send_prompt("Describe the attached picture in one short sentence.", timeout_s=20.0)
    reply = await _wait_reply(page, before, 180.0)
    await drv.screenshot(f"{LABEL}_{tag}_look")
    joined = "\n".join(_log_since(harness, idx))
    if not reply:
        if LIMIT_RE.search(joined):
            return {"ok": True, "evidence": f"SKIP {cfg_name} looking: plan limit used up."}
        return {"ok": False, "evidence": f"{cfg_name}: no picture reply; log: {joined[-300:]!r}"}
    return {"ok": True, "evidence": f"{cfg_name} read {img.name}: {reply[:90]!r}"}


async def _c_sonnet(h): return await _engine_round(h, _id_for(h, "Claude Sonnet"), "Claude Sonnet", "claude_cli", "1_sonnet")
async def _c_gemini(h): return await _engine_round(h, _gemini_id(h), "Gemini", "antigravity_cli", "2_gemini")


async def _c_temp(h):
    if not h.get("_temp_cfg"):
        return {"ok": True, "evidence": "SKIP: no Claude-through-Google-plan model is listed, so the temporary configuration could not be made."}
    return await _engine_round(h, h["_temp_cfg_id"], "Claude via Google plan", "antigravity_cli", "3_claude_google")


async def _l_sonnet(h): return await _look_round(h, _id_for(h, "Claude Sonnet"), "Claude Sonnet", "1_sonnet")
async def _l_gemini(h): return await _look_round(h, _gemini_id(h), "Gemini", "2_gemini")


async def _l_temp(h):
    if not h.get("_temp_cfg"):
        return {"ok": True, "evidence": "SKIP: temporary configuration not available."}
    return await _look_round(h, h["_temp_cfg_id"], "Claude via Google plan", "3_claude_google")


async def _c_everyday(h):
    base = app_base(h)
    page = h["driver"].page
    await asyncio.to_thread(post_json, base, f"/api/ai/configs/{_id_for(h, 'Everyday') or 'everyday'}/activate", {})
    await _new_chat(page)
    idx = len(h["log_watcher"].events)
    before = await _count_replies(page)
    await h["driver"].send_prompt(PROMPT, timeout_s=20.0)
    reply = await _wait_reply(page, before, 120.0)
    await h["driver"].screenshot(f"{LABEL}_4_everyday")
    lines = _log_since(h, idx)
    served = [l for l in lines if "Streaming chat to OpenRouter" in l]
    if not reply or not served:
        return {"ok": False, "evidence": f"Everyday: reply={bool(reply)}, OpenRouter log lines={len(served)}; tail={lines[-4:]}"}
    return {"ok": True, "evidence": f"Everyday served by OpenRouter: {served[-1][:120]}; reply {reply[:60]!r}"}


checks = [
    {"name": "Claude Sonnet - real chat reply, isolation CLEAN, own usage", "fn": _c_sonnet},
    {"name": "Gemini (Google plan) - real chat reply, isolation CLEAN, own usage", "fn": _c_gemini},
    {"name": "Claude via Google plan (temp config) - reply, isolation CLEAN, own usage", "fn": _c_temp},
    {"name": "Claude Sonnet reads a real picture", "fn": _l_sonnet},
    {"name": "Gemini reads a real picture", "fn": _l_gemini},
    {"name": "Claude via Google plan reads a real picture", "fn": _l_temp},
    {"name": "Everyday re-activated - OpenRouter serves again", "fn": _c_everyday},
]

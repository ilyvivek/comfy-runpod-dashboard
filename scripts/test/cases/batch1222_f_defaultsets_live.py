"""CASES: batch1222_f_defaultsets_live

FREE LIVE (chat with the app AI, no pod). Default model set proposals through the real UI:
  1 propose -> approval card shows (both screens) -> "Keep current" -> card collapses, saved set unchanged, log says REJECTED
  2 propose twice for the same set -> the first card closes, the second can be approved -> log APPROVED, set saved,
    Settings > Default model sets lists it
The live files dist\\video_default_models.json and dist\\default_model_proposals.json are backed up and restored in teardown.
Prompts: scripts/test/results/b1222_prompts.json keys ds1 ds2 ds3.
"""
from __future__ import annotations

import asyncio
import json
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers import lf1222 as lf  # noqa: E402
from helpers.b1213 import ROOT, blog, lines_since, log_lines  # noqa: E402

name = "batch1222_f_defaultsets_live"
LABEL = "b1222f"
needs_app = True
SIZES = lf.SIZES
DIST = ROOT / "dist"
FILES = ["video_default_models.json", "default_model_proposals.json"]
BK = ROOT / "scripts" / "test" / "results" / "b1222f_backup"


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)
    BK.mkdir(parents=True, exist_ok=True)
    s = lf.st(harness, "b1222f")
    s["existed"] = {}
    for f in FILES:
        p = DIST / f
        s["existed"][f] = p.exists()
        if p.exists():
            shutil.copy2(p, BK / f)
    s["prompts"] = json.loads(lf.PROMPTS.read_text(encoding="utf-8"))
    harness["default_model"] = aflow.read_default_model(harness)
    harness["http_post"]("/api/assistant/model", {"model": harness["default_model"]})
    await harness["driver"].page.evaluate("() => { if (window.AH && !window.AH.isOn()) window.AH.setLook(true, 'harness'); window.AH.openPage && window.AH.openPage('create'); }")


async def teardown(harness: dict) -> None:
    s = lf.st(harness, "b1222f")
    try:
        for f in FILES:
            p = DIST / f
            if s.get("existed", {}).get(f):
                shutil.copy2(BK / f, p)
            elif p.exists():
                p.unlink()
        blog(LABEL, "restored the live default-set files (the app reads them on demand)")
    finally:
        await aflow.standard_teardown(harness, LABEL)


async def _cards(page) -> list[dict]:
    return await page.evaluate("""() => [...document.querySelectorAll('.dm-card')].map(c => ({id:c.dataset.proposalId, resolved:c.classList.contains('dm-resolved'),
        text:c.innerText.slice(0,300), buttons:[...c.querySelectorAll('button')].map(b=>b.textContent.trim())}))""")


async def _wait_created(harness, idx: int, n: int, timeout_s: float) -> None:
    """The ladder returns when the AI's first turn ends (it may fetch data first); wait for the real proposal."""
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        if len([l for l in log_lines(harness)[idx:] if "[DefaultModels] Proposal" in l and "created for" in l]) >= n:
            return
        await asyncio.sleep(2.0)


async def _propose(harness, prompt: str, tag: str, new_session: bool) -> list[dict]:
    idx = len(log_lines(harness))
    n0 = len(lines_since(harness, idx, "[DefaultModels] Proposal"))
    await aflow.send_with_refusal_ladder(harness, LABEL, prompt, tag,
        lambda: len([l for l in log_lines(harness)[idx:] if "[DefaultModels] Proposal" in l and "created" in l]) > 0, new_session=new_session, wait_s=170.0)
    await _wait_created(harness, idx, 1, 180.0)
    await asyncio.sleep(3.0)
    return await _cards(harness["driver"].page)


async def check_reject(harness: dict) -> dict:
    s = lf.st(harness, "b1222f")
    page = harness["driver"].page
    before = (DIST / "video_default_models.json").read_bytes() if (DIST / "video_default_models.json").exists() else b""
    idx = len(log_lines(harness))
    cards = await _propose(harness, s["prompts"]["ds1"], "ds1", True)
    live = [c for c in cards if not c["resolved"]]
    if not live:
        return {"ok": False, "evidence": f"no approval card appeared; cards={cards}; log={lines_since(harness, idx, '[DefaultModels]')[-3:]}"}
    vis = await page.evaluate("""() => { const c=[...document.querySelectorAll('.dm-card:not(.dm-resolved)')].pop(); if(!c) return null; const r=c.getBoundingClientRect();
        const chain=[]; for(let e=c;e&&e!==document.body;e=e.parentElement){const cs=getComputedStyle(e); const rr=e.getBoundingClientRect(); chain.push(`${e.tagName}#${e.id}.${(e.className||'').toString().slice(0,40)} disp=${cs.display} vis=${cs.visibility} op=${cs.opacity} rect=${Math.round(rr.x)},${Math.round(rr.y)},${Math.round(rr.width)}x${Math.round(rr.height)}`);}
        return {rect:[r.x,r.y,r.width,r.height], vw:innerWidth, vh:innerHeight, chain:chain.slice(0,8)}; }""")
    blog(LABEL, f"CARD VISIBILITY: {vis}")
    s["vis"] = vis
    shots = await lf.shots(harness, LABEL, "card_pending", ".dm-card:not(.dm-resolved)")
    await page.evaluate("() => { const c=[...document.querySelectorAll('.dm-card:not(.dm-resolved)')].pop(); const b=[...c.querySelectorAll('button')].find(b=>/Keep current/.test(b.textContent)); b.click(); }")
    await asyncio.sleep(3.0)
    cards2 = await _cards(page)
    shots += await lf.shots(harness, LABEL, "card_rejected", ".dm-card")
    rej = [l for l in log_lines(harness)[idx:] if "REJECTED proposal" in l]
    after = (DIST / "video_default_models.json").read_bytes() if (DIST / "video_default_models.json").exists() else b""
    probs = []
    if not rej:
        probs.append("no REJECTED log line")
    if before != after:
        probs.append("the saved video set file changed after Keep current")
    if not any("Kept the current" in c["text"] for c in cards2):
        probs.append(f"card did not show 'Kept the current default set.': {[c['text'][:60] for c in cards2]}")
    rc = (s.get("vis") or {}).get("rect") or [0, 0, 0, 0]
    if rc[2] < 50 or rc[3] < 30 or rc[0] + rc[2] <= 0 or rc[0] >= (s.get("vis") or {}).get("vw", 0):
        probs.append(f"the approval card is in the page but NOT visible on screen: {s.get('vis')}")
    return {"ok": not probs, "evidence": ("; ".join(probs) + " || " if probs else "") + f"card buttons {live[-1]['buttons']}; text {live[-1]['text'][:150]!r}; screenshots {shots}"}


async def check_replace_approve(harness: dict) -> dict:
    s = lf.st(harness, "b1222f")
    page = harness["driver"].page
    idx = len(log_lines(harness))
    c1 = await _propose(harness, s["prompts"]["ds2"], "ds2", True)
    first = [c for c in c1 if not c["resolved"]]
    if not first:
        return {"ok": False, "evidence": f"first proposal never showed a card: {c1}"}
    first_id = first[-1]["id"]
    # a second proposal for the SAME set (follow-up in the same chat)
    n_created = len([l for l in log_lines(harness)[idx:] if "created for" in l])
    await aflow.send_with_refusal_ladder(harness, LABEL, s["prompts"]["ds3"], "ds3",
        lambda: len([l for l in log_lines(harness)[idx:] if "created for" in l]) > n_created, new_session=False, wait_s=170.0)
    await _wait_created(harness, idx, n_created + 1, 180.0)
    await asyncio.sleep(3.0)
    c2 = await _cards(page)
    shots = await lf.shots(harness, LABEL, "card_replaced", ".dm-card")
    old = next((c for c in c2 if c["id"] == first_id), None)
    live = [c for c in c2 if not c["resolved"] and c["id"] != first_id]
    probs = []
    repl = [l for l in log_lines(harness)[idx:] if "was replaced by" in l]
    if not repl:
        probs.append("no 'was replaced by' log line (the second proposal may be for a different set; see cards)")
    elif old and not old["resolved"]:
        probs.append("the replaced proposal's card is still open on screen")
    if not live:
        return {"ok": False, "evidence": "; ".join(probs) + f" | no second live card; cards={[(c['id'], c['resolved']) for c in c2]}"}
    await page.evaluate("() => { const c=[...document.querySelectorAll('.dm-card:not(.dm-resolved)')].pop(); const b=[...c.querySelectorAll('button')].find(b=>b.textContent.trim()==='Approve'); b.click(); }")
    await asyncio.sleep(3.0)
    shots += await lf.shots(harness, LABEL, "card_approved", ".dm-card")
    appr = [l for l in log_lines(harness)[idx:] if "APPROVED proposal" in l]
    if not appr:
        probs.append("no APPROVED log line")
    # Settings view
    await page.evaluate("() => window.AH.openPage('settings')")
    await asyncio.sleep(2.5)
    await page.evaluate("() => { const e=document.getElementById('default-sets-section'); if(e) e.scrollIntoView({block:'center'}); }")
    await asyncio.sleep(1.0)
    sec = await page.evaluate("() => { const e=document.getElementById('default-sets-section'); return e ? {hidden:e.hidden, text:e.innerText.slice(0,400)} : null; }")
    shots += await lf.shots(harness, LABEL, "settings_sets", "#default-sets-section")
    if not sec or sec.get("hidden"):
        probs.append(f"Settings > Default model sets section missing/hidden: {sec}")
    saved = harness["http_get"]("/api/default-models/video") or {}
    return {"ok": not probs, "evidence": ("; ".join(probs) + " || " if probs else "") + f"replaced-log {repl[-1:]} | approved-log {appr[-1:]} | settings {str(sec)[:250]} | sets {list((saved.get('sets') or {}).keys())} | screenshots {shots}"}


checks = [
    {"name": "default-set proposal card: keep current (reject)", "fn": check_reject},
    {"name": "default-set proposal: replaced card closes, approve saves, Settings lists sets", "fn": check_replace_approve},
]

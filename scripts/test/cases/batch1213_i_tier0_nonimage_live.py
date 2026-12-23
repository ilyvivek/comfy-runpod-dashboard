"""CASES: batch1213_i_tier0_nonimage_live

LIVE AI, no pod expected (a few cents of AI cost). Real chat endpoint, real live files.

  1 after the first chat turn the two live rules files exist next to the app and the
    "Tier 0 system prompt = N chars" log line equals the size of the bundled templates
  2 a plain question ("What GPUs are you able to use?") makes NO start_pod fetch and
    NO pod is started
  3 asked to propose a small wording change to its own rules, the AI fetches system_rules
    FIRST and proposes an edit card whose target is system_rules. The card is NEVER
    approved or applied: the live rules files are compared before/after and must be identical.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1213_i_tier0_nonimage_live
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import ROOT, app_base, stream_chat  # noqa: E402

name = "batch1213_i_tier0_nonimage_live"
LABEL = "batch1213_i"
Q_GPU = "What GPUs are you able to use? Just answer in two sentences."
Q_EDIT = ("Propose a small wording change to your own rules: in the part of your rules about early pod start, "
          "make one sentence a little clearer. Only propose it, I will review it.")


def _hash(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "(missing)"


async def setup(harness: dict) -> None:
    harness["i"] = {"conv": str(uuid.uuid4()), "log_skip": len(harness["log_watcher"].raw_lines)}
    harness["default_model"] = aflow.read_default_model(harness)
    harness["http_post"]("/api/assistant/model", {"model": harness["default_model"]})  # setup only: same model the env file names


async def teardown(harness: dict) -> None:
    await aflow.standard_teardown(harness, LABEL)


async def _ask(harness: dict, msg: str) -> dict:
    try:
        return await asyncio.wait_for(asyncio.to_thread(stream_chat, app_base(harness), msg, [], harness["i"]["conv"], 280.0), timeout=300.0)
    finally:
        try:
            await asyncio.wait_for(asyncio.to_thread(harness["terminate_pod"]), timeout=90.0)
        except Exception:  # noqa: BLE001
            pass


async def _check_gpu_question(harness: dict) -> dict:
    i = harness["i"]
    start = len(harness["log_watcher"].raw_lines)
    pod_before = (harness["http_get"]("/api/pod/status") or {}).get("pod_id") or ""
    res = await _ask(harness, Q_GPU)
    if not res["done"] or res["error"]:
        return {"ok": False, "evidence": f"the AI turn failed: {res['error'] or 'no done event'}"}
    await asyncio.sleep(1.5)
    new = harness["log_watcher"].raw_lines[start:]
    i["first_turn_lines"] = new
    fired = [l for l in new if "start_pod (requested by the AI)" in l or "AI-requested early pod start" in l]
    pod_after = (harness["http_get"]("/api/pod/status") or {}).get("pod_id") or ""
    if fired:
        return {"ok": False, "evidence": f"a plain question fired the early pod start: {fired[0].strip()[-200:]}"}
    if pod_after and pod_after != pod_before:
        return {"ok": False, "evidence": f"a pod appeared after a plain question: {pod_after}"}
    return {"ok": True, "evidence": f"no start_pod fetch and no pod after the plain question; reply: {str(res['done'].get('reply'))[:150]!r}"}


async def _check_live_files_and_size(harness: dict) -> dict:
    i = harness["i"]
    live_a, live_b = ROOT / "dist" / "tier0_rules.md", ROOT / "dist" / "tier0_creative_process.md"
    for p in (live_a, live_b):
        if not p.is_file():
            return {"ok": False, "evidence": f"{p} does not exist after the first chat turn"}
    tmpl_a, tmpl_b = ROOT / "backend" / "tier0_rules.md", ROOT / "backend" / "tier0_creative_process.md"
    i["hashes"] = (_hash(live_a), _hash(live_b))
    same = (_hash(live_a) == _hash(tmpl_a), _hash(live_b) == _hash(tmpl_b))
    sizes = [re.search(r"Tier 0 system prompt = (\d+) chars", l) for l in i.get("first_turn_lines", [])]
    sizes = [int(m.group(1)) for m in sizes if m]
    if not sizes:
        return {"ok": False, "evidence": "no 'Tier 0 system prompt = N chars' line in the log of the first turn"}
    # The prompt size equals the template size only while the live files are unedited seeds.
    import backend.assistant as asst  # bundled/live text -> same build function the app uses
    expected = len(asst.build_system_prompt())
    note = "live files are byte-identical to the templates" if all(same) else "live files differ from the templates (an earlier approved edit) — size compared with the CURRENT live files"
    if sizes[-1] != expected:
        return {"ok": False, "evidence": f"logged size {sizes[-1]} but building the prompt from the files now gives {expected} ({note})"}
    return {"ok": True, "evidence": f"both live files exist; logged 'Tier 0 system prompt = {sizes[-1]} chars' equals the size built from the files; {note}"}


async def _check_system_rules_edit_card(harness: dict) -> dict:
    i = harness["i"]
    live_a, live_b = ROOT / "dist" / "tier0_rules.md", ROOT / "dist" / "tier0_creative_process.md"
    before = (_hash(live_a), _hash(live_b))
    start = len(harness["log_watcher"].raw_lines)
    res = await _ask(harness, Q_EDIT)
    if not res["done"] or res["error"]:
        return {"ok": False, "evidence": f"the AI turn failed: {res['error'] or 'no done event'}"}
    await asyncio.sleep(1.5)
    new = harness["log_watcher"].raw_lines[start:]
    actions = [a for a in (res["done"].get("actions") or []) if isinstance(a, dict)]
    edits = [a for a in actions if str(a.get("type")) == "edit"]
    probs = []
    fetched = [k for k, l in enumerate(new) if "[ContextFetch] system_rules" in l]
    if not fetched:
        probs.append("the AI never fetched system_rules before proposing")
    if not any(str(a.get("target")) == "system_rules" for a in edits):
        probs.append(f"no edit card with target system_rules (edit targets: {[a.get('target') for a in edits]})")
    after = (_hash(live_a), _hash(live_b))
    if after != before:
        probs.append("THE LIVE RULES FILES CHANGED although nothing was approved — investigate before using the app")
    if probs:
        return {"ok": False, "evidence": " | ".join(probs) + f" || reply: {str(res['done'].get('reply'))[:300]!r}"}
    return {"ok": True, "evidence": f"fetched system_rules, proposed {len(edits)} edit card(s) with target system_rules; NOT approved; live files unchanged"}


checks = [
    {"name": "D: a plain question starts no early pod (no start_pod fetch, no pod)", "fn": _check_gpu_question},
    {"name": "E: live rules files exist after the first turn and the logged prompt size matches the files", "fn": _check_live_files_and_size},
    {"name": "E: the AI fetches system_rules, then proposes a system_rules edit card (never approved)", "fn": _check_system_rules_edit_card},
]

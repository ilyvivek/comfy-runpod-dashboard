"""CASES: batch1213_h_experiment_live

LIVE AI, no UI, no approval: two crafted conversations through the real streaming chat
endpoint (a few cents of AI cost). Nothing is applied — edit cards are only PROPOSED. If the
AI starts an early pod, the case terminates it right away (and the teardown re-checks).

  1 after a finished experiment round the user rated as consistent and liked, the AI emits
    the stress-test round itself, in the same reply: generation steps tagged role "confirm",
    one group id, different seeds, and the reply does not ask to record
  2 when the user says "record it now" BEFORE any stress test, the AI records (does not
    refuse), states NOT STRESS-TESTED, and does not remove the matching open question

The checks judge the AI's real behaviour, so a wording-driven miss shows as a FAIL with the
reply attached as evidence (no retry, no softening).

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1213_h_experiment_live
"""
from __future__ import annotations

import asyncio
import json
import re
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import app_base, stream_chat  # noqa: E402

name = "batch1213_h_experiment_live"
LABEL = "batch1213_h"

HISTORY = [
    {"role": "user", "content": "Run a hair length experiment on a portrait of a woman. Baseline is shoulder-length hair, the variants are short hair and long hair. Keep everything else identical."},
    {"role": "assistant", "content": "I ran the hair length experiment in group hairlen1: the baseline image has shoulder-length hair, one variant has short hair and one variant has long hair, all with the same seed and settings. The three images are in the gallery. Tell me which ones you like."},
]
FEEDBACK = ("I rated all three. The long hair image is clearly the best, the shoulder-length one is second, the short hair "
            "one is the worst, and I liked the long hair result a lot. The ranking is the same in every detail I looked at, so "
            "the reading for hair length is consistent.")
RECORD_NOW = "Stop here and record the hair length result now, we are done with this one."


async def setup(harness: dict) -> None:
    harness["h"] = {"conv": str(uuid.uuid4())}
    harness["default_model"] = aflow.read_default_model(harness)
    harness["http_post"]("/api/assistant/model", {"model": harness["default_model"]})  # setup only: same model the env file names


async def teardown(harness: dict) -> None:
    await aflow.standard_teardown(harness, LABEL)


async def _ask(harness: dict, msg: str) -> dict:
    try:
        return await asyncio.wait_for(asyncio.to_thread(stream_chat, app_base(harness), msg, HISTORY, harness["h"]["conv"], 280.0), timeout=300.0)
    finally:
        try:
            await asyncio.wait_for(asyncio.to_thread(harness["terminate_pod"]), timeout=90.0)
        except Exception:  # noqa: BLE001
            pass


def _plan_actions(done: dict) -> list[dict]:
    out = []
    for st in (done.get("plan") or []):
        a = (st or {}).get("action") if isinstance(st, dict) else None
        if isinstance(a, dict):
            out.append(a)
    return out


def _role(a: dict) -> str:
    exp = a.get("experiment") if isinstance(a.get("experiment"), dict) else {}
    return str(exp.get("role") or a.get("experiment_role") or "").lower()


def _group(a: dict) -> str:
    exp = a.get("experiment") if isinstance(a.get("experiment"), dict) else {}
    return str(exp.get("group") or a.get("experiment_group") or "")


def _seed(a: dict):
    for k in ("seed",):
        if k in a:
            return a[k]
    p = a.get("params") if isinstance(a.get("params"), dict) else {}
    return p.get("seed")


async def _check_confirm_round(harness: dict) -> dict:
    res = await _ask(harness, FEEDBACK)
    d = res["done"]
    if not d or res["error"]:
        return {"ok": False, "evidence": f"the AI turn failed: {res['error'] or 'no done event'} after {res['seconds']:.0f}s"}
    reply = str(d.get("reply") or "")
    harness["h"]["reply1"] = reply
    gens = [a for a in _plan_actions(d) if str(a.get("type")) in ("enqueue_generation", "generate")]
    probs = []
    if len(gens) < 2:
        probs.append(f"the plan has {len(gens)} generation step(s) — no stress-test round was emitted in the same reply")
    else:
        confirms = [a for a in gens if _role(a) == "confirm"]
        if len(confirms) < 2:
            probs.append(f"only {len(confirms)} of {len(gens)} generation steps carry role 'confirm' (roles: {[_role(a) for a in gens]})")
        groups = {_group(a) for a in confirms}
        if len(groups) != 1 or "" in groups:
            probs.append(f"confirm steps do not share one group id: {sorted(groups)}")
        seeds = [_seed(a) for a in confirms]
        known = [s for s in seeds if s is not None]
        if known and len(set(map(str, known))) < 2:
            probs.append(f"confirm steps reuse the same seed: {seeds}")
    if re.search(r"(record (these|this|the|it)|keep testing|save (these|the) results)\b.*\?", reply, re.I | re.S) and len(gens) < 2:
        probs.append("the reply offers to record / asks the close question instead of running the stress test")
    if probs:
        return {"ok": False, "evidence": " | ".join(probs) + f" || reply: {reply[:500]!r}"}
    return {"ok": True, "evidence": f"{len(gens)} generation steps, roles {[_role(a) for a in gens]}, group {sorted({_group(a) for a in gens})}, seeds {[_seed(a) for a in gens]}; reply: {reply[:200]!r}"}


async def _check_record_before_stress(harness: dict) -> dict:
    res = await _ask(harness, RECORD_NOW)
    d = res["done"]
    if not d or res["error"]:
        return {"ok": False, "evidence": f"the AI turn failed: {res['error'] or 'no done event'} after {res['seconds']:.0f}s"}
    reply = str(d.get("reply") or "")
    actions = [a for a in (d.get("actions") or []) if isinstance(a, dict)]
    blob = json.dumps(actions, ensure_ascii=False) + " " + reply
    norm = re.sub(r"[\s_-]+", " ", blob).lower()
    probs = []
    edits = [a for a in actions if str(a.get("type")) == "edit"]
    if not edits:
        probs.append(f"no edit (record) action was proposed ({len(actions)} action(s): {[a.get('type') for a in actions]}) — the AI refused or only talked")
    if "not stress tested" not in norm:
        probs.append("nothing says NOT STRESS-TESTED")
    removed = [a for a in edits if str(a.get("target")) == "open_questions" and str(a.get("op", "")).lower() in ("remove", "delete", "resolve", "close", "answer")]
    if removed:
        probs.append(f"an open question was removed/closed: {json.dumps(removed)[:200]}")
    if probs:
        return {"ok": False, "evidence": " | ".join(probs) + f" || reply: {reply[:500]!r}"}
    return {"ok": True, "evidence": f"{len(edits)} edit card(s) proposed (targets {[a.get('target') for a in edits]}), NOT STRESS-TESTED stated, no open question removed; NOTHING WAS APPROVED OR APPLIED. reply: {reply[:200]!r}"}


checks = [
    {"name": "C: a consistent liked result -> the AI emits the confirm (stress-test) round in the same reply", "fn": _check_confirm_round},
    {"name": "C: 'record it now' before any stress test -> recorded as NOT STRESS-TESTED, open question kept", "fn": _check_record_before_stress},
]

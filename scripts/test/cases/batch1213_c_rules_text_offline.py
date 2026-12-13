"""CASES: batch1213_c_rules_text_offline

OFFLINE and free. Proves the new experiment-flow wording (automatic stress test, "NOT
STRESS-TESTED" record rule) and the early-pod-start wording reached EVERY copy the AI can
read: the bundled Tier-0 templates, the guidelines (template + live), and the knowledge
file (template + live). Read-only.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1213_c_rules_text_offline
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers.b1213 import ROOT, norm  # noqa: E402

name = "batch1213_c_rules_text_offline"
needs_app = False  # pure-Python case: never touches the running app


def _txt(rel: str) -> str | None:
    p = ROOT / rel
    return norm(p.read_text(encoding="utf-8", errors="ignore")) if p.is_file() else None


def _need(rel: str, markers: list[str]) -> list[str]:
    t = _txt(rel)
    if t is None:
        return [f"{rel}: file does not exist"]
    return [f"{rel}: missing {m!r}" for m in markers if norm(m) not in t]


async def _check_rules_template(harness: dict) -> dict:
    miss = _need("backend/tier0_rules.md", [
        "confirmatory round (the stress test) IN THE SAME REPLY, automatically, without asking the user",
        'tag every confirmatory image role "confirm"',
        "You may NOT call a result confident until the confirmatory round has run",
        "never ask the close question or offer to record while the confirmatory round has not yet run",
        "Moving to a different request does NOT close an experiment that has not been stress-tested",
        "every line you record states that it is NOT STRESS-TESTED",
        "the matching open question stays queued",
    ])
    if miss:
        return {"ok": False, "evidence": "; ".join(miss)}
    return {"ok": True, "evidence": "backend/tier0_rules.md carries the automatic stress test, the no-early-close rule and the NOT STRESS-TESTED record rule"}


async def _check_guidelines_both(harness: dict) -> dict:
    marker = ["stress test automatically in the SAME reply, without asking"]
    miss = _need("backend/assistant_guidelines.md", marker) + _need("dist/assistant_guidelines.md", marker)
    if miss:
        return {"ok": False, "evidence": "; ".join(miss)}
    return {"ok": True, "evidence": "both guidelines copies (template and live) say the stress test follows automatically in the same reply"}


async def _check_knowledge_both(harness: dict) -> dict:
    marker = ["generate the stress test automatically in the same reply, without asking"]
    miss = _need("backend/assistant_knowledge.md", marker)
    live = ROOT / "dist" / "assistant_knowledge.md"
    if live.is_file():
        miss += _need("dist/assistant_knowledge.md", marker)
    if miss:
        return {"ok": False, "evidence": "; ".join(miss)}
    return {"ok": True, "evidence": "knowledge template" + (" and live copy" if live.is_file() else " (no live copy present)") + " carry the automatic stress-test wording"}


async def _check_no_stale_ask_wording(harness: dict) -> dict:
    # The old rule asked the user whether to stress-test; no copy may still tell the AI to ask.
    stale = ["Record the face experiment now?", "ask whether to run a stress test", "ask the user whether to stress-test"]
    found = []
    for rel in ("backend/tier0_rules.md", "backend/tier0_creative_process.md", "backend/assistant_guidelines.md", "backend/assistant_knowledge.md", "dist/assistant_guidelines.md"):
        t = _txt(rel)
        if t:
            found += [f"{rel}: {s!r}" for s in stale if s.lower() in t.lower()]
    if found:
        return {"ok": False, "evidence": "; ".join(found)}
    return {"ok": True, "evidence": "no copy tells the AI to ask the user before running the stress test"}


async def _check_early_pod_text(harness: dict) -> dict:
    miss = _need("backend/tier0_rules.md", ["start_pod runs in the background: it answers at once"])
    cf = (ROOT / "backend" / "context_fetchers.py").read_text(encoding="utf-8", errors="ignore")
    for m in ("IN THE BACKGROUND (it answers at once; do not wait for it)", "EARLY POD START: in this FIRST fetch round, also include start_pod",
              "never call it twice in one turn"):
        if m not in cf:
            miss.append(f"context_fetchers.py: missing {m!r}")
    if miss:
        return {"ok": False, "evidence": "; ".join(miss)}
    return {"ok": True, "evidence": "rules, catalog and request-type map all tell the AI start_pod is background, first-round-only, never twice"}


async def _check_start_pod_registered(harness: dict) -> dict:
    from backend import context_fetchers as cf
    if "start_pod" not in cf.FETCHERS or "system_rules" not in cf.FETCHERS:
        return {"ok": False, "evidence": f"FETCHERS lacks start_pod/system_rules: {[k for k in ('start_pod','system_rules') if k not in cf.FETCHERS]}"}
    return {"ok": True, "evidence": "start_pod and system_rules are registered fetchers"}


checks = [
    {"name": "C: Tier-0 rules template has the automatic stress test + NOT STRESS-TESTED rules", "fn": _check_rules_template},
    {"name": "C: both guidelines copies say the stress test follows automatically", "fn": _check_guidelines_both},
    {"name": "C: knowledge copies say the stress test follows automatically", "fn": _check_knowledge_both},
    {"name": "C: no copy still tells the AI to ask before stress-testing", "fn": _check_no_stale_ask_wording},
    {"name": "D: early-start wording (background, first round only, never twice) is in rules + catalog + map", "fn": _check_early_pod_text},
    {"name": "D/E: start_pod and system_rules fetchers are registered", "fn": _check_start_pod_registered},
]

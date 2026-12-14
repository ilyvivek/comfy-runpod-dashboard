"""CASES: batch1213_m_prompt_style_offline

OFFLINE (needs_app = False) — verifies the 2026-12-13 compact cinematic prompt
skeleton, curvy hourglass body baseline, varied girl-next-door beauty rule,
high-priority occasional tattoos/bikini tan lines, and context-fetcher sync.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1213_m_prompt_style_offline
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers.b1213 import ROOT, noop  # noqa: E402

name = "batch1213_m_prompt_style_offline"
needs_app = False
setup = noop
teardown = noop


def _txt(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8", errors="ignore")


async def _check_prompt_templates(harness: dict) -> dict:
    issues: list[str] = []
    for rel in ("backend/prompt_template.md", "dist/prompt_template.md"):
        t = _txt(rel)
        for req in (
            "PROMPT SKELETON & CRITERIA — COMPACT CINEMATIC FLOOR",
            "large natural supple breasts with small pale areolae",
            "with toned fullness not vascularity",
            "bad anatomy, bad hands",
            "girl-next-door beauty",
            "high-priority occasional seasoning",
        ):
            if req not in t:
                issues.append(f"{rel} missing {req!r}")
        for banned in (
            "RIGID PROMPT SKELETON",
            "with large bright expressive eyes with vivid sparkling catchlights",
            "THE TEMPLATE (copy verbatim",
        ):
            if banned in t:
                issues.append(f"{rel} still contains old phrase {banned!r}")
    if issues:
        return {"ok": False, "evidence": "; ".join(issues)}
    return {"ok": True, "evidence": "backend + dist prompt_template.md both carry the compact cinematic criteria skeleton"}


async def _check_live_guidelines(harness: dict) -> dict:
    t = _txt("dist/assistant_guidelines.md")
    issues: list[str] = []
    for req in (
        "large natural supple breasts with small pale areolae",
        "[OCCASIONAL] TATTOOS ARE HIGH-PRIORITY LIKED SEASONING",
        "[OCCASIONAL] BIKINI TAN LINES ARE HIGH-PRIORITY LIKED SEASONING",
        "SIX DISTINCT OPTIONS",
    ):
        if req not in t:
            issues.append(f"dist/assistant_guidelines.md missing {req!r}")
    for banned in (
        "[ESSENTIAL] TATTOOS ARE MANDATORY",
        "[ESSENTIAL] BIKINI TAN LINES ARE MANDATORY",
        "SCENE-INDEPENDENT FACE BEAUTY MODULE",
        "PHONE SCREENSHOT",
        "phone screenshots",
        "BOOKING-APP / DM thread screenshot",
    ):
        if banned in t:
            issues.append(f"dist/assistant_guidelines.md still has {banned!r}")
    if t.count("[OCCASIONAL] BROTHELS ARE LIKED") != 1:
        issues.append(f"BROTHELS ARE LIKED count={t.count('[OCCASIONAL] BROTHELS ARE LIKED')} (expected 1)")
    if t.count("[OCCASIONAL] ESCORT / PROSTITUTION / PAID-SEX TERRITORY") != 1:
        issues.append("ESCORT line duplicated or missing")
    if issues:
        return {"ok": False, "evidence": "; ".join(issues)}
    return {"ok": True, "evidence": "dist/assistant_guidelines.md cleanly updated (verbatim body anchor, occasional tattoos/tan lines, phone screenshot removed, deduped lines)"}


async def _check_loader_and_fetchers(harness: dict) -> dict:
    import backend.context_fetchers as cf
    import backend.prompt_template as pt

    loaded = pt.load_text()
    issues: list[str] = []
    if "PROMPT SKELETON & CRITERIA — COMPACT CINEMATIC FLOOR" not in loaded:
        issues.append("prompt_template.load_text() did not return the updated live template")
    cats = dict(cf.PROMPT_SKELETON_CATEGORIES)
    if "RIGID PROMPT SKELETON" in cats.get("Anatomy", ""):
        issues.append("context_fetchers Anatomy category still references RIGID PROMPT SKELETON")
    if "large natural supple breasts" not in cats.get("Anatomy", ""):
        issues.append("context_fetchers Anatomy category missing large natural supple breasts")
    if "soft hourglass figure" not in cats.get("Anatomy", ""):
        issues.append("context_fetchers Anatomy category missing soft hourglass figure")
    if "girl-next-door beauty" not in cats.get("Subject", ""):
        issues.append("context_fetchers Subject category missing girl-next-door beauty")
    for rel in ("backend/tier0_rules.md", "dist/tier0_rules.md"):
        rt = _txt(rel)
        if "RIGID PROMPT SKELETON" in rt:
            issues.append(f"{rel} still references RIGID PROMPT SKELETON")
    if issues:
        return {"ok": False, "evidence": "; ".join(issues)}
    return {"ok": True, "evidence": "prompt_template.load_text(), context_fetchers, and tier0_rules.md all synced cleanly"}


checks = [
    {"name": "Prompt template files carry compact cinematic skeleton", "fn": _check_prompt_templates},
    {"name": "Live guidelines updated (occasional tattoos/tan, varied beauty, curvy body, deduped)", "fn": _check_live_guidelines},
    {"name": "Template loader, context fetchers, and Tier-0 rules synced", "fn": _check_loader_and_fetchers},
]

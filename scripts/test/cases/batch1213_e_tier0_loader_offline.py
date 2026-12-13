"""CASES: batch1213_e_tier0_loader_offline

OFFLINE and free. The Tier-0 rules now live in two editable files. All work happens in a
TEMP data folder (backend.data_paths.data_dir is pointed at it), so the user's real dist/
is never written. Covers: seeding, bundled fallback, live edits reaching the prompt, the
system_rules edit rules (unique-match, rejection of 0 / 2+ matches), the memory_edit target
and the fetcher.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1213_e_tier0_loader_offline
"""
from __future__ import annotations

import contextlib
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers.b1213 import ROOT  # noqa: E402

name = "batch1213_e_tier0_loader_offline"
needs_app = False  # pure-Python case: never touches the running app


@contextlib.contextmanager
def _temp_store():
    import backend.data_paths as dp
    import backend.tier0_rules as t0
    old = dp.data_dir
    with tempfile.TemporaryDirectory() as td:
        dp.data_dir = lambda: Path(td)
        t0._logged_sources.clear()
        try:
            yield Path(td)
        finally:
            dp.data_dir = old
            t0._logged_sources.clear()


async def _check_seed(harness: dict) -> dict:
    import backend.tier0_rules as t0
    with _temp_store() as td:
        for fn in t0.ALL_FILENAMES:
            if (td / fn).exists():
                return {"ok": False, "evidence": f"{fn} existed before seeding in a fresh temp store"}
        a = t0.rules_text(); b = t0.creative_process_text()
        for fn in t0.ALL_FILENAMES:
            live = td / fn
            bundled = ROOT / "backend" / fn
            if not live.exists():
                return {"ok": False, "evidence": f"{fn} was not seeded into the live folder"}
            if live.read_text(encoding="utf-8") != bundled.read_text(encoding="utf-8"):
                return {"ok": False, "evidence": f"seeded {fn} differs from the bundled template"}
        if not a.strip() or not b.strip():
            return {"ok": False, "evidence": f"empty rulebook part: rules={len(a)} chars, creative={len(b)} chars"}
        return {"ok": True, "evidence": f"both live files seeded byte-for-byte from the templates ({len(a)} + {len(b)} chars)"}


async def _check_fallback(harness: dict) -> dict:
    import backend.tier0_rules as t0
    real_copy = t0.shutil.copyfile
    def boom(*a, **k):
        raise OSError("simulated: the folder is read-only")
    with _temp_store() as td:
        t0.shutil.copyfile = boom
        try:
            text = t0.rules_text()
        finally:
            t0.shutil.copyfile = real_copy
        bundled = (ROOT / "backend" / t0.RULES_FILENAME).read_text(encoding="utf-8")
        if (td / t0.RULES_FILENAME).exists():
            return {"ok": False, "evidence": "a live file exists although seeding was made to fail"}
        if text != bundled or not text.strip():
            return {"ok": False, "evidence": f"fallback did not return the bundled text (got {len(text)} chars, expected {len(bundled)})"}
        # an EMPTY live file must also fall back, never send an empty rulebook
        (td / t0.RULES_FILENAME).write_text("   \n", encoding="utf-8")
        text2 = t0.rules_text()
        if text2 != bundled:
            return {"ok": False, "evidence": "an empty live file produced an empty/changed rulebook instead of the bundled text"}
        return {"ok": True, "evidence": "seeding failed -> bundled text returned; empty live file -> bundled text returned"}


async def _check_live_edit_reaches_prompt(harness: dict) -> dict:
    import backend.assistant as asst
    import backend.tier0_rules as t0
    with _temp_store() as td:
        before = asst.build_system_prompt()
        live = td / t0.RULES_FILENAME
        marker = "ZZZ-TEST-LINE-batch1213"
        live.write_text(live.read_text(encoding="utf-8") + "\n" + marker + "\n", encoding="utf-8")
        after = asst.build_system_prompt()
        if marker in before or marker not in after:
            return {"ok": False, "evidence": f"marker in before={marker in before}, in after={marker in after}"}
        if len(after) <= len(before):
            return {"ok": False, "evidence": "prompt did not grow"}
        return {"ok": True, "evidence": f"an edit to the live rules file appeared in build_system_prompt() on the next call ({len(before)} -> {len(after)} chars)"}


async def _check_prompt_identical_to_templates(harness: dict) -> dict:
    import backend.assistant as asst
    import backend.tier0_rules as t0
    with _temp_store():
        p = asst.build_system_prompt()
    rules = (ROOT / "backend" / t0.RULES_FILENAME).read_text(encoding="utf-8")
    tail = (ROOT / "backend" / t0.CREATIVE_FILENAME).read_text(encoding="utf-8")
    if rules not in p or tail not in p:
        return {"ok": False, "evidence": f"template text not contained verbatim in the prompt (rules in: {rules in p}, tail in: {tail in p})"}
    if p.index(rules) > p.index(tail):
        return {"ok": False, "evidence": "creative-process tail comes BEFORE the base rules"}
    return {"ok": True, "evidence": f"the prompt ({len(p)} chars) contains the base rules, then the creative-process tail, verbatim"}


async def _check_edit_rules(harness: dict) -> dict:
    import backend.assistant as asst
    import backend.tier0_rules as t0
    with _temp_store() as td:
        t0.rules_text(); t0.creative_process_text()  # seed both
        a = td / t0.RULES_FILENAME
        b = td / t0.CREATIVE_FILENAME
        a.write_text("alpha unique line\nshared line\nend a\n", encoding="utf-8")
        b.write_text("beta unique line\nshared line\nend b\n", encoding="utf-8")
        r_dup = asst.apply_system_rules_edit("shared line", "changed")
        if r_dup.get("ok"):
            return {"ok": False, "evidence": "a find text present once in EACH file (twice overall) was applied"}
        if "shared line" not in a.read_text() or "shared line" not in b.read_text():
            return {"ok": False, "evidence": "a rejected edit still changed a file"}
        r_none = asst.apply_system_rules_edit("text that exists nowhere zq9", "x")
        if r_none.get("ok"):
            return {"ok": False, "evidence": "a find text found nowhere was applied"}
        r_ok = asst.apply_system_rules_edit("beta unique line", "beta CHANGED line")
        if not r_ok.get("ok"):
            return {"ok": False, "evidence": f"a unique find was rejected: {r_ok}"}
        if "beta CHANGED line" not in b.read_text() or "beta" in a.read_text():
            return {"ok": False, "evidence": "the edit did not land in the file that holds the text (or leaked into the other)"}
        return {"ok": True, "evidence": "2+ matches rejected, 0 matches rejected, a unique match applied to the right file (all in a temp folder)"}


async def _check_memory_edit_target(harness: dict) -> dict:
    import backend.memory_edit as me
    import backend.tier0_rules as t0
    if "system_rules" not in me.VALID_TARGETS_HINT:
        return {"ok": False, "evidence": f"VALID_TARGETS_HINT lacks system_rules: {me.VALID_TARGETS_HINT}"}
    with _temp_store() as td:
        t0.rules_text(); t0.creative_process_text()
        f = td / t0.RULES_FILENAME
        f.write_text("only line qq7\n", encoding="utf-8")
        res = me.apply_edit("system_rules", "only line qq7", "only line qq7 edited")
        if not res.get("ok") or "edited" not in f.read_text():
            return {"ok": False, "evidence": f"memory_edit.apply_edit(system_rules) failed: {res}"}
    bad = me.apply_edit("no_such_target", "a", "b")
    if bad.get("ok") or "system_rules" not in str(bad.get("error")):
        return {"ok": False, "evidence": f"unknown-target error does not list system_rules: {bad}"}
    return {"ok": True, "evidence": "target system_rules is accepted, dispatched to the rules files, and listed in the unknown-target error"}


async def _check_fetcher(harness: dict) -> dict:
    from backend import context_fetchers as cf
    with _temp_store():
        text0, n0, _ = await cf._f_system_rules("", set())
        if n0 <= 0 or "tier0_rules.md" not in str(text0):
            return {"ok": False, "evidence": f"no-query call did not list headings (n={n0}): {str(text0)[:200]}"}
        text1, n1, _ = await cf._f_system_rules("confirmatory round", set())
        if n1 <= 0 or "confirmatory" not in str(text1).lower():
            return {"ok": False, "evidence": f"phrase query returned nothing useful (n={n1}): {str(text1)[:200]}"}
        text2, n2, _ = await cf._f_system_rules("zzqqxx-not-in-any-rule", set())
        if n2 != 0:
            return {"ok": False, "evidence": f"a phrase that is nowhere returned {n2} result(s)"}
        return {"ok": True, "evidence": f"headings listed ({n0}); phrase query returned {n1} passage(s); unknown phrase returned 0"}


checks = [
    {"name": "E: first run seeds both live rules files from the bundled templates", "fn": _check_seed},
    {"name": "E: failed seeding or an empty live file falls back to the bundled text", "fn": _check_fallback},
    {"name": "E: an edit to the live rules file reaches build_system_prompt()", "fn": _check_live_edit_reaches_prompt},
    {"name": "E: prompt contains base rules then creative tail verbatim", "fn": _check_prompt_identical_to_templates},
    {"name": "E: system_rules edit rejects 0 or 2+ matches, applies a unique one", "fn": _check_edit_rules},
    {"name": "E: memory_edit accepts target system_rules", "fn": _check_memory_edit_target},
    {"name": "E: system_rules fetcher lists headings and finds phrases", "fn": _check_fetcher},
]

"""Backfill per-model KNOWLEDGE into the recipe library from Civitai (one-time).

USER-APPROVED PLAN (2026-09-23, plans/model_knowledge_plan.md Phase 1): the AI
agent cannot see WHAT each library model/LoRA is for, so it under-uses the
library. Civitai's API already provides base model, LoRA trigger words, and
the author's description — the app just never stored them. This script:

  1. BACKS UP dist/recipe_library.json first (recipe_library.backup-<ts>.json).
  2. Enriches EVERY model whose URL is a Civitai link with:
       base_model       — the training base (e.g. "Krea 2", "SDXL 1.0")
       trigger_words    — LoRA trigger words from trainedWords
       civitai_summary  — the author's model-page description, trimmed
       knowledge_ts     — when this was fetched
  3. NEVER touches: purpose / use_when / works_with / conflicts_with /
     comparisons / recommended_strength / confidence / source — those are
     USER/EXPERIMENT lessons that only the user approves (Phase 2's
     edit_model_notes action). Non-Civitai URLs (HF/Zenodo/R2) are skipped —
     they learn via experiments and user answers.
  4. Prints a plain-English report: enriched / failed / skipped counts and
     one line per model.

Run:  .\\venv\\Scripts\\python.exe scripts\\backfill_model_knowledge.py
Close the dashboard app first (the exe owns the library file while running).

All log messages are prefixed [Backfill] and written in plain English.
"""
from __future__ import annotations

import asyncio
import json
import re
import shutil
import sys
import time
from pathlib import Path

# Make the project root importable so the script reuses the app's OWN Civitai
# client (auth header + 503 retry + URL parsing — no re-implemented logic).
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend.civitai import _get_json, parse_civitai_url  # noqa: E402
from backend.config import CIVITAI_API_KEY  # noqa: E402

LIBRARY_PATH = PROJECT_ROOT / "dist" / "recipe_library.json"

# Trim the author description to this many characters — enough for the agent
# to learn the model's purpose, small enough not to drown the snapshot.
MAX_SUMMARY_CHARS = 600

# Boilerplate patterns that carry no knowledge (civitai buttons, hashes, tips).
_BOILERPLATE_RE = re.compile(
    r"(?is)<br\s*/?>|<[^>]+>|!?\[[^\]]*\]\([^)]*\)|https?://\S+|"
    r"discord\.gg/\S+|buymeacoffee\.com\S*|ko-fi\.com\S*|patreon\.com\S*"
)


def _clean_description(raw: str) -> str:
    """Strip HTML/markdown/links from a Civitai description and trim it."""
    text = _BOILERPLATE_RE.sub(" ", raw or "")
    text = re.sub(r"#+\s*", "", text)          # markdown headers
    text = re.sub(r"\*\*?|__?", "", text)      # bold/italic markers
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > MAX_SUMMARY_CHARS:
        cut = text[:MAX_SUMMARY_CHARS]
        # Cut at the last word boundary, never mid-word.
        text = cut[: cut.rfind(" ")] + "…" if " " in cut else cut + "…"
    return text


def _knowledge_fields_empty(entry: dict) -> bool:
    """True when the model record has NO knowledge yet (never overwrite)."""
    return not any(entry.get(k) for k in ("base_model", "trigger_words", "civitai_summary"))


async def enrich_one(filename: str, entry: dict) -> tuple[bool, str]:
    """Enrich ONE library model from Civitai. Returns (changed, human note)."""
    url = str(entry.get("url") or "")
    parsed = parse_civitai_url(url)
    if not parsed:
        return False, f"{filename}: not a Civitai URL — skipped (learns via experiments instead)"

    # A download link pins the version; a model page link uses the default.
    if parsed.get("kind") == "version":
        version = await _get_json(f"/model-versions/{parsed['version_id']}")
    else:
        model_item = await _get_json(f"/models/{parsed['model_id']}")
        versions = model_item.get("modelVersions") or []
        if not versions:
            return False, f"{filename}: Civitai model {parsed['model_id']} has 0 versions — skipped"
        version = versions[0]

    model_id = version.get("modelId") or parsed.get("model_id")
    base_model = str(version.get("baseModel") or "").strip()
    trigger_words = [str(w).strip() for w in (version.get("trainedWords") or []) if str(w).strip()]

    # The description lives on the MODEL page (one extra GET per unique model).
    summary = ""
    if model_id:
        try:
            model_item = await _get_json(f"/models/{model_id}")
            summary = _clean_description(str(model_item.get("description") or ""))
        except Exception as exc:
            print(f"  [Backfill]   description fetch failed for model {model_id} ({filename}): {exc}")

    if not (base_model or trigger_words or summary):
        return False, f"{filename}: Civitai answered but provided no knowledge fields — nothing stored"

    if base_model:
        entry["base_model"] = base_model
    if trigger_words:
        entry["trigger_words"] = trigger_words
    if summary:
        entry["civitai_summary"] = summary
    entry["knowledge_ts"] = time.time()
    bits = [f"base={base_model or '?'}", f"{len(trigger_words)} trigger word(s)", f"summary={len(summary)} char(s)"]
    return True, f"{filename}: enriched ({', '.join(bits)})"


async def main() -> None:
    print("=" * 78)
    print("[Backfill] MODEL KNOWLEDGE BACKFILL — one-time Civitai enrichment")
    print(f"[Backfill] Library: {LIBRARY_PATH}")
    print(f"[Backfill] Civitai key: {'present' if CIVITAI_API_KEY else 'MISSING (public models only will work)'}")
    print(f"[Backfill] Started: {time.strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 78)

    if not LIBRARY_PATH.exists():
        print(f"[Backfill] FATAL: library file not found at {LIBRARY_PATH} — nothing to do.")
        sys.exit(1)

    data = json.loads(LIBRARY_PATH.read_text(encoding="utf-8"))
    models: dict = data.get("models", {})
    print(f"[Backfill] Library holds {len(models)} model(s).")

    # 1. BACKUP FIRST — a corrupt write must never destroy the user's library.
    backup = LIBRARY_PATH.with_name(f"recipe_library.backup-{time.strftime('%Y%m%d-%H%M%S')}.json")
    shutil.copy2(LIBRARY_PATH, backup)
    print(f"[Backfill] Backup written: {backup.name}")

    enriched = failed = skipped = 0
    for filename, entry in sorted(models.items()):
        if not isinstance(entry, dict):
            skipped += 1
            print(f"  [Backfill] {filename}: malformed entry — skipped")
            continue
        if not _knowledge_fields_empty(entry):
            skipped += 1
            print(f"  [Backfill] {filename}: already has knowledge — skipped (never overwrite)")
            continue
        try:
            changed, note = await enrich_one(filename, entry)
        except Exception as exc:
            failed += 1
            print(f"  [Backfill] {filename}: FAILED ({exc})")
            await asyncio.sleep(2)  # be polite to the API after an error
            continue
        if changed:
            enriched += 1
            print(f"  [Backfill] {note}")
        else:
            skipped += 1
            print(f"  [Backfill] {note}")
        await asyncio.sleep(1.0)  # throttle: stay well under Civitai rate limits

    # 2. Write only when something actually changed.
    if enriched:
        LIBRARY_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"[Backfill] Library saved: {enriched} model(s) enriched.")
    else:
        print("[Backfill] Nothing changed — library NOT rewritten.")

    # 3. Self-verification: the file must still parse and the loader must see it.
    recheck = json.loads(LIBRARY_PATH.read_text(encoding="utf-8"))
    assert isinstance(recheck.get("models"), dict), "models map lost after write!"
    print(f"[Backfill] VERIFY: JSON re-parsed OK; {len(recheck['models'])} model(s) present "
          f"(expected {len(models)}).")
    print("=" * 78)
    print(f"[Backfill] DONE — enriched: {enriched}, skipped: {skipped}, failed: {failed}")
    print(f"[Backfill] Backup: {backup}")
    print("=" * 78)


if __name__ == "__main__":
    asyncio.run(main())

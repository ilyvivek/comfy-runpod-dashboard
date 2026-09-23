# Model/LoRA Knowledge Plan — teach the agent what every model IS for

Written 2026-09-23 (Architect mode). Status: FINAL — all scope decisions made by the user (Section 8). Ready for Code mode.

## 1. Problem (diagnosed with evidence)

The AI agent under-uses the recipe library because it cannot see WHAT each
model/LoRA does. What the snapshot shows today for each building block
(`backend/assistant.py` ~line 1826-1843):

```
lora: SBBT_B_e46.safetensors | url: https://... | strength: default | loader: LoraLoader | contexts: Drowned Nymph
```

That is a filename, a URL, and recipe names. Nothing about purpose, trigger
words, base model, strengths/weaknesses, or how it compares to other models.
The library's `models` collection (`backend/recipe_library.py` ~626-633) stores
ONLY `filename / type / url / url_status / directory` — there is no place for
knowledge to live.

Result: the agent picks the same few models whose recipe notes happen to
praise them, and ignores the rest because using them would be a guess.

Key fact: **Civitai already tells us almost everything** — the app already
fetches and discards it. Verified in `backend/civitai.py` `_describe()`
(~line 233-259): every resolve/search already receives `base_model`,
`trainedWords` (LoRA trigger words), `nsfw_label`, version name — and the
model-page JSON also carries the author's DESCRIPTION ("photorealistic skin
tuning, use strength 0.6...") which we never fetch. None of it is stored.

So this is a DATA-STORAGE gap, not an intelligence gap.

Second gap: lessons from experiments/feedback die inside ONE recipe's
`personal_notes`. If an experiment proves LoRA X does ski-slope chests, that
fact is invisible when X appears in a different recipe's model list.

## 2. Design — a per-model knowledge record

Add knowledge fields to each entry in the library's existing `models` map
(same file `recipe_library.json`, same key = filename, one source of truth —
user decision 2026-09-23):

```
models[filename] = {
  filename, type, url, url_status, directory,        (existing)
  base_model:        "Krea 2",                       (from Civitai — already fetched)
  trigger_words:     ["tktt", "ski slope breasts"],  (from Civitai trainedWords)
  civitai_summary:   "author description, trimmed",  (from model page JSON — NEW fetch)
  purpose:           "Ski-slope chest shape for Krea-2 checkpoints",   (plain English)
  use_when:          "image features breasts; pairs with realism LoRAs",
  recommended_strength: 0.7,                        (from author notes or experiments)
  strengths:         "clean chest geometry, no artifacts",
  weaknesses:        "washes out at strength > 0.9",
  works_with:        ["realismByStableYogi_v25FP8Turbo.safetensors"],
  conflicts_with:    ["SBBT_B_e46.safetensors — double-face at 0.8+0.8"],
  comparisons:       "vs moodyKrea2Mix_v40: better chest shape, weaker skin",
  source:            "civitai | user | experiment",
  confidence:        "tentative | supported | confirmed",   (same tags as guidelines)
  knowledge_ts:      1695...
}
```

Rules carried over from the guidelines system:
- knowledge is a FACT or a TASTE note with a confidence tag — never a
  configuration mandate;
- user-approved edits only for user/experiment lessons (same red/green diff
  flow as edit_recipe_notes); auto-enriched fields are facts from the author
  and need no approval;
- knowledge is keyed by FILENAME — a URL repair/replacement must never clear
  or overwrite knowledge fields.

## 3. How knowledge gets in

### A. One-time backfill — separate script, run NOW (user decision 2026-09-23)
- New standalone script `scripts/backfill_model_knowledge.py`: reads the LIVE
  library (`dist/recipe_library.json` — the exe's data file; fall back to the
  project root copy for source mode), enriches EVERY model whose URL is a
  Civitai link (base_model + trigger_words + author description summary),
  backs up the JSON first (`recipe_library.backup-<date>.json`), writes a
  plain-English report of what it found / could not find, and exits.
- Verified AFTER the run: counts enriched vs unenriched, spot-check 3 models,
  confirm the JSON still loads via the app's own loader, confirm no knowledge
  was written onto non-Civitai (HF/Zenodo/R2) models.
- Non-Civitai models get NO auto-knowledge — they learn via C (experiments)
  and B (user answers), which is correct.
- Backoff/retry on Civitai 503s already exists in `backend/civitai.py`; the
  script reuses that module (via the venv python) instead of re-implementing.

### B. App-side enrichment for future models (user decision: at import + free extras)
The app enriches at these moments, cheapest first:
1. **add_model / URL resolve time** (FREE — zero extra requests): the resolver
   already holds base_model + trainedWords for Civitai URLs; store them on the
   models map entry at the same moment. The one extra GET for the description
   runs once per model, in the background, non-blocking.
2. **confirm_import time** (user decision: "definitely when adding a recipe"):
   when a recipe is confirmed, any Civitai model missing knowledge gets the
   same background enrichment.
3. **Startup catch-up sweep** (self-healing): once per app launch, a quiet
   background pass enriches any library model that still has no knowledge
   fields (throttled, resumable, plain-English log lines; never blocks
   startup). This covers anything the backfill script could not reach and
   models whose enrichment failed transiently.

### C. Experiments + user feedback (empirical, highest confidence)
- **Experiment-time lookup (user decision: "also when experimenting"):**
  BEFORE designing an experiment batch, the agent runs the model_info web
  tool (Section 4) for every involved model whose purpose is UNKNOWN, so the
  test design starts from the author's own words instead of a guess.
- Isolation tests (baseline vs +one LoRA, same seed) fill the purpose gap for
  models Civitai cannot describe (HF/Zenodo re-hosts).
- Model showdowns (same prompt+seed, two checkpoints) record their verdict as
  a `comparisons` entry on BOTH models.
- LoRA combination verdicts land in `works_with` / `conflicts_with`
  (mirrored into recipe notes as today, so nothing is lost).
- After the user rates, verdicts go onto the MODEL record via the new
  `edit_model_notes` action (user-approved diff) — so the lesson follows the
  model across recipes instead of dying in one recipe's notes.

## 4. New read-only web tool: `model_info` (user-approved 2026-09-23)

- New kind in the existing ```web-tool block: `{"tool": "model_info",
  "filename": "TeeKaysTittyTime.safetensors"}` (or a Civitai URL directly).
- Resolves the filename against the library's models map → fetches the Civitai
  model-page JSON → returns name, author description (trimmed), base model,
  trigger words, NSFW label, version list.
- KNOWLEDGE LOOKUP ONLY: the "pick models ONLY from the library" mandate
  stays fully intact — this tool can never ADD a model to the library or
  suggest one that is not already there. It answers "what does THIS library
  model do?" from the author's own words.
- On lookup, if the fetched facts are missing from the record, the agent may
  PROPOSE saving them via edit_model_notes (user approves).

## 5. New user-approved action: `edit_model_notes`

- Mirrors `edit_recipe_notes` (`backend/agent_loop.py` ~1179): the AI proposes
  `{"type": "edit_model_notes", "filename": "...", "field": "purpose",
  "find": "...", "replace": "..."}` targeting a text field of the model
  record (`purpose`, `use_when`, `strengths`, `weaknesses`, `comparisons`);
  the frontend shows the red/green diff; user approves; the app writes it.
- Also accepts structured field proposals (`recommended_strength`,
  `works_with`, `conflicts_with`, `confidence`) as their own proposal type.
- NEVER auto-applied — approval is mandatory, same as recipe notes.

## 6. Snapshot rendering (what the AI finally sees)

Building-block lines gain the knowledge when present:

```
lora: TeeKaysTittyTime.safetensors | url: https://... | strength: 0.7 | loader: LoraLoader
    purpose: ski-slope chest shape for Krea-2 [confirmed, experiment 2026-09-23]
    trigger words: tktt, ski slope | use when: image features breasts
    works with: realismByStableYogi_v25FP8Turbo | conflicts: none known
```

And when unknown, an explicit marker instead of silence:

```
lora: SBBT_B_e46.safetensors | url: ... | purpose: UNKNOWN —
    run a model_info lookup, or design an isolation test, or ask the user;
    do NOT guess silently
```

Recipe model lines stay as-is (compact); the knowledge lives in the building
blocks. Contexts line unchanged.

## 7. Ambiguity → questions/experiments loop (the "two realism models" case)

When 2+ models ADVERTISE the same quality (e.g. two "realism" checkpoints)
and the guidelines don't already settle it:
1. The agent picks one for TODAY's image (it must always decide — no hedging)
   and SAYS the other candidate exists.
2. It proposes an experiment (manual 🧪 batch or semi-auto single test):
   same prompt + seed, one generation per candidate — the standing [model]
   showdown format.
3. After the user rates, the verdict goes to `comparisons` on both models via
   `edit_model_notes`, and the taste lesson goes to guidelines via
   `edit_guidelines` — the two-track routing that already exists for
   purpose lessons, extended to comparisons.
4. Next time the same choice appears, the recorded comparison decides
   instantly — no re-deliberation (directly attacks the confusion-ledger
   latency problem).

Instruction text lands in: assistant.py system prompt (EXPERIMENTATION +
MODEL/LORA PURPOSE section), assistant_guidelines.md §9 + Model selection,
assistant_knowledge.md (new §: model knowledge record + model_info tool).

## 8. Decisions made (user, 2026-09-23)

1. **Backfill**: separate standalone script run NOW (not in the app), then
   VERIFY its results, then build the app-side path for future models.
2. **model_info web tool**: YES — read-only knowledge lookup for library
   models; model selection stays library-only.
3. **Storage**: knowledge lives INSIDE `recipe_library.json`'s models map.
4. **App enrichment moments**: (a) when adding a recipe (confirm_import),
   (b) when experimenting (lookup before designing, verdict recording after),
   (c) free extras: at add_model/URL-resolve time, plus a startup catch-up
   sweep so the system self-heals.

## 9. Implementation phases (for Code mode)

**Phase 1 — backfill script (this task):**
- [ ] `scripts/backfill_model_knowledge.py`: backup → enrich all Civitai
  models in `dist/recipe_library.json` (venv python, reuses backend/civitai.py)
  → plain-English report. Also update the project-root copy if one exists.
- [ ] Verification pass: enriched counts, 3 spot checks, JSON loads via
  `recipe_library.load_library()`, no writes to non-Civitai models.
- [ ] Rebuild exe NOT needed for Phase 1 alone (script is standalone) — but
  Phase 2 lands in the same task, so one rebuild at the end covers both.

**Phase 2 — app-side (same task, before the single rebuild):**
- [ ] `backend/recipe_library.py`: knowledge fields, `update_model_notes()`,
  `enrich_model_knowledge()` helpers; building blocks carry knowledge;
  URL-repair preserves knowledge.
- [ ] `backend/civitai.py`: `fetch_model_description(model_id)` (GET
  /models/{id}, trim description to ~500 chars, strip marketing boilerplate).
- [ ] `backend/main.py`: background enrichment hook at confirm_import + at
  add_model resolve; startup catch-up sweep; apply endpoint for
  edit_model_notes.
- [ ] `backend/agent_loop.py`: `edit_model_notes` action (approval-required).
- [ ] `backend/assistant.py`: snapshot rendering (knowledge lines + UNKNOWN
  marker); `model_info` web tool in `_run_web_tools`; system-prompt
  instructions (experiment-time lookup, comparison loop).
- [ ] `frontend/app.js` + `index.html`: approval card for edit_model_notes
  (reuse the existing red/green diff renderer).
- [ ] `backend/assistant_knowledge.md` + `backend/assistant_guidelines.md`:
  document the record, the tool, the lookup-before-experiment mandate.
- [ ] `scripts/verify_built_exe.py`: new verify markers.
- [ ] Single `scripts\build_exe.bat` run at the end; commit + push.

## 10. Flow diagram

```mermaid
flowchart LR
  A[Library model imported or resolved] --> B{Civitai URL?}
  B -- yes --> C[Store base_model + trigger words + description summary]
  B -- no --> D[Record stays knowledge-empty]
  C --> E[Snapshot shows purpose on building-block line]
  D --> E2[Snapshot shows purpose UNKNOWN marker]
  E2 --> F{Agent path}
  F -- lookup --> G[model_info web tool fetches page facts]
  F -- ask --> H[Ask user in chat after run]
  F -- test --> I[Isolation or showdown experiment]
  G --> J[edit_model_notes proposal]
  H --> J
  I --> K[User rates] --> L[Verdict to comparisons + guidelines]
  J --> M[User approves diff] --> N[Knowledge saved on MODEL record]
  L --> N
  N --> E
```

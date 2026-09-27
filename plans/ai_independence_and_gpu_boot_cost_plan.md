# AI Creation Independence + Boot-Time-Aware GPU Cost — Plan (2026-09-27)

## Part A — New creations must be independent of past creations

### Problem
The AI anchors new work on past work. Live example: a realism experiment was
designed around a character from a previous experiment because the
experiment-design request-type map told the AI to fetch past experiment groups
(`experiments_history`, `experiment_get`), and `experiment_get` renders each past
image's role, filename, and intent. The same anchoring risk exists in every
creation flow (images, characters, body types).

### Decisions (user-approved 2026-09-27)
1. **Independence wins.** Every new creation is designed from the CURRENT
   request + the user's guidelines/preferences ONLY.
2. **Comparability is WITHIN a batch only** (the tests of one batch share a
   baseline, prompt, and seed). Cross-experiment reuse is dropped — it is the
   bias vector.
3. **"Avoid rerunning a variable" is preserved** by `guidelines_open_questions`
   (the queue of untested questions). A tested question is removed from that
   block, so designing from the queue cannot rerun a tested variable.
4. `experiments_history` / `experiment_get` stay in the fetcher CATALOG (so the
   AI can fetch them when the user EXPLICITLY asks to compare with a past
   experiment) but are REMOVED from the automatic experiment-design map.

### Changes
- `backend/context_fetchers.py`
  - Experiment-design map line: remove `experiments_history, experiment_get`.
    State that the batch is designed from the current request +
    `guidelines_open_questions` only.
  - Create-character map line: scope `characters_and_body_types` to unique
    naming only.
- `backend/assistant.py` (Tier 0)
  - NEW HARD RULE "NEW CREATIONS ARE INDEPENDENT" (general — images,
    experiments, characters, body types): design from the current request + the
    user's guidelines only; never anchor on a past creation's subject,
    character, model, seed, prompt, or style; past creations may be consulted
    only for a specific mechanical need (a unique name) or when the user
    explicitly references one.
  - EXPERIMENTATION section: an experiment is independent; design from the
    current request + `guidelines_open_questions`; comparability is within-batch.
  - CHARACTERS section: the existing list is fetched ONLY for unique naming,
    never for copying attributes.
- `backend/assistant_knowledge.md` + `dist/assistant_knowledge.md`: mirror.
- `scripts/verify_built_exe.py`: add markers.

## Part B — Boot-time-aware GPU cost

### Problem
The ranking is `score − COST_WEIGHT(0.1) × price_per_hour`. The cost term uses
price per hour only, so a GPU that boots slowly (but under the failure
threshold) is never penalized for the extra minutes it bills.

### Decisions (user-approved 2026-09-27)
1. The score is BOOT-ONLY: reliability, cheapness, and quickness of the BOOT
   sequence. Nothing after boot (generation, gallery download) is scored.
2. The boot average is over ALL runs with the pair (cumulative), not the last 20.
3. The average is over SUCCESSFUL recorded boot times (failed boots already
   count against reliability in `score`; including their time would
   double-penalize the same event).
4. `REFERENCE_BOOT_S = 90 s (1.5 min)` — a FIXED reference, NOT the fleet
   average (undertesting could skew a fleet average toward slow GPUs).

### Formula
```
effective_price_per_hour = price_per_hour × (avg_boot_seconds ÷ REFERENCE_BOOT_S)
rank = score − COST_WEIGHT(0.1) × effective_price_per_hour
```
- Untested pair (no boot samples) → factor 1.0 → effective price = listed price
  (neutral; cheap unknown GPUs are still explored).
- 45 s average → factor 0.5 → treated as half price.
- 180 s average → factor 2.0 → treated as double price.

Meaning: a GPU that takes twice as long to boot effectively costs twice as much
per boot.

### Changes
- `backend/gpu_stats.py`
  - Add cumulative `boot_seconds_total` (float) to the pair record; backfill
    from the existing rolling list on first read (historical data only has the
    last 20 — the cumulative average becomes fully accurate going forward).
  - `record_boot()` increments `boot_seconds_total`.
  - NEW `avg_boot_seconds(gpu_id, cloud)` = `boot_seconds_total / boots_ok`.
  - NEW `REFERENCE_BOOT_S = 90.0` and `effective_price(price, avg_boot_s)`.
  - `pair_sort_key` / `type_sort_key` use the effective price.
  - `summary()` reports the cumulative `avg_boot_s`.
- `backend/runpod_manager.py` + `backend/agent_loop.py`: log lines print the
  effective price and the average boot time so the choice is explainable.
- `backend/main.py` `/api/gpus`: expose `avg_boot_s` per GPU.
- `frontend/app.js` `gpuPerfCompare`: mirror the effective-price ranking.
- `plans/gpu_performance_score_plan.md`: add the time-aware revision.
- `scripts/verify_built_exe.py`: add markers.

## Verification
- Temp test: `avg_boot_seconds` cumulative math; `effective_price` for
  untested / 45 s / 90 s / 180 s; the sort keys order a fast cheap GPU above a
  slow expensive one at equal reliability.
- `py_compile` + `node --check` PASS.
- Rebuild the exe once; ALL MARKERS IN BUNDLE.
- Commit + push; update HANDOFF.md.
- Suggest a harness run in a fresh subtask (AGENTS.md section 22).
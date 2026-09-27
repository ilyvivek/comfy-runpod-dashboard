# GPU Performance Score — Plan (2026-09-27)

## Goal

Replace the user's manual **GPU favorites** with an automatic, self-tuning GPU
selection that maximizes the probability the next generation succeeds, at the
cheapest price possible, while still discovering new GPUs.

## Decisions (user-approved 2026-09-27)

1. **Favorites are REMOVED.** The blacklist (per GPU type + cloud pair) and the
   boot-failure threshold stay. The automatic cooldowns stay.
2. **The metric is BOOT-ONLY.** A good bootup is what the GPU/node controls; a
   failure AFTER bootup is an app-side issue to fix, not a GPU probability. So
   generation errors are deliberately NOT counted.
3. **The score is the Wilson lower bound** of the boot success rate:
   - successes = `boots_ok` (pods that reached ComfyUI-ready)
   - failures = `boot_failures` (startup over the user's threshold, or never ready)
   - `score = wilson_lower(successes, failures)` at 95% confidence.
   Wilson is bounded 0..1, accounts for sample size, and will not crown a GPU on
   one lucky boot or ignore a strong GPU with fewer boots.
4. **Tiered ordering with passive exploration:**
   - **Tier 0 PROVEN** (`boots_ok > boot_failures`): highest Wilson score first,
     price breaks ties.
   - **Tier 1 NEUTRAL/UNTESTED** (`boots_ok == boot_failures`, includes a
     brand-new pair with no data): **cheapest first** — the exploration engine.
   - **Tier 2 POOR** (`boots_ok < boot_failures`): last resort.
5. **Price is the tie-break** everywhere (cheapest first within a tier / at
   equal scores). The app pays more only when the reliability difference is real.
6. **GPU performance reset** (user action): wipes the reliability stats AND the
   cooldowns (both backed up first) so the app starts fresh. Every GPU then
   becomes untested → cheapest-first exploration until new data accumulates.
7. **Stall-history trust gate aligned** to the same Wilson formula:
   `is_trusted_pair` = `boots_ok >= 5` AND `wilson_lower(boots_ok, boot_failures) >= 0.5`.

## Why Wilson (vs the earlier add-1 ratio)

The add-1 ratio `(s+1)/(f+1)` is unbounded and grows with volume — it measures
"how proven is this GPU", not "what is the chance the next run succeeds". The
user's goal is the latter, so a bounded, confidence-adjusted rate (Wilson) is
the right tool. Laplace `(s+1)/(s+f+2)` is the simpler cousin; Wilson is the
standard for ranking items by success rate with unequal sample sizes.

## Data model

`backend/gpu_stats.py` per (GPU type + cloud) pair:
- `boots_ok` — NEW cumulative counter (backfilled from `boot_seconds` length for
  older rows; `boot_seconds` stays capped at 20 for the avg-boot display).
- `boot_failures`, `generations_ok`, `generations_bad`, `stalls`, `launches`.

Shared helpers (the ONE definition every caller reads):
`wilson_lower`, `pair_score`, `type_score`, `pair_tier`, `type_tier`,
`pair_sort_key`, `type_sort_key`, `is_trusted_pair`, `reset`.

## Callers updated

- `backend/runpod_manager.py` — the deploy ladder orders the non-manual-pick
  options by `pair_sort_key` (proven first, untested cheapest-first, poor last).
  The manual pick stays first; blacklist, cooldown, and VRAM-floor filters are
  unchanged.
- `backend/agent_loop.py` — the AI-run auto-pick orders the VRAM-eligible
  candidates by `type_sort_key`.
- `frontend/app.js` — `gpuPerfCompare` mirrors the backend; the dropdown, the
  auto-select, and the candidate list all use it. The favorites UI (button,
  chips, optgroup, handlers) is removed. The reliability rows show the score and
  sort by it by default. A "Reset performance" button calls the reset endpoint.
- `backend/main.py` — `/api/gpus` annotates each GPU with `success_ratio` +
  `ratio_tier` (no more `favorite`); `/api/gpu/preferences` drops favorites;
  NEW `POST /api/gpu/stats/reset`.
- `backend/gpu_preferences.py` — favorites removed (store key, helpers) with a
  one-time migration that drops the stored `favorites` key on load.
- `backend/gpu_cooldowns.py` — NEW `reset()`.
- AI-facing text (`backend/assistant.py` snapshot line,
  `backend/context_fetchers.py` fetcher + catalog line,
  `backend/assistant_knowledge.md` + the dist copy) now names only the blacklist
  and cooldowns, and describes the measured-reliability auto-pick.

## Verification

- `wilson_lower` hand-computed checks PASS (20/0 → 0.84, 20/2 → 0.72, 5/0 →
  0.57, 7/2 → 0.45, 1/0 → 0.21, 0/0 → 0.0).
- Tier checks PASS.
- The favorites migration drops the stored key (verified live).
- `py_compile` + `node --check` PASS; build → ALL MARKERS IN BUNDLE.
- Live GPU data reset (backups: `gpu_stats.json.bak-*`, `gpu_cooldowns.json.bak-*`).

## Watch items

- The Wilson score is boot-only by design; if a GPU pair boots reliably but
  generations keep failing, that is an app-side bug to fix, not a GPU signal.
- Passive exploration means untested GPUs are tried when no proven pair is
  available (sold out / cooling / blacklisted). If more exploration is wanted
  later, add a deliberate ε-greedy rule (every Nth launch tries the cheapest
  untested GPU).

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

## REVISION 2 (2026-09-27) — the tier system was WRONG; replaced by one score

The first implementation (tiers: PROVEN > UNTESTED > POOR) had a real flaw that
showed up live: **one lucky boot made a GPU "PROVEN" (tier 0), and tier 0
outranked EVERY untested GPU regardless of price.** So the first GPU to record a
success locked in forever — and because the cheap GPUs are so often sold out,
the one that got data tended to be the pricier one. A second bug: the frontend's
auto-selection wrote the chosen GPU into the dropdown, so every later launch
treated it as a MANUAL pick and skipped the ranking entirely.

**The fix (user-approved):**

1. **ONE score, no tiers.** `score = NEUTRAL_SCORE (0.5)` when there is no data
   (or fewer than `MIN_BOOTS = 3` good boots and no failures); otherwise the
   Wilson lower bound. A GPU must **beat 0.5** with real evidence before it can
   outrank an untested (cheap) GPU.
2. **Cost-aware rank.** `rank = score − COST_WEIGHT (0.1) × price_per_hour`,
   cheapest as the tie-break. The cheapest GPU wins at equal reliability; a
   pricier GPU must be measurably MORE reliable to justify its cost.
3. **Auto-select reset.** The frontend tracks whether the dropdown GPU was
   auto-selected and CLEARS it when the pod terminates (auto or manual), so the
   next launch auto-selects again. A GPU the user picked by hand persists.
4. **Visible rationale.** The deploy-ladder and auto-pick logs now print each
   option's score and price, so the choice is explainable from the log alone.

**Verified:** the untested $0.27 A5000 now sorts BEFORE the 2-boots/1-failure
$0.72 PRO 4500 — the lock-in is gone.

## REVISION 3 (2026-09-27) — the cost term is now TIME-AWARE (boot time)

The cost term used the listed $/hr only, so a GPU that boots slowly (but under
the failure threshold) was never penalized for the extra minutes it bills. The
user's framing: total cost = price per hour × time in use, and a GPU that takes
longer to boot costs more.

**The fix (user-approved):**

1. **Effective price.** `effective_price = price_per_hour × (avg_boot_seconds ÷
   REFERENCE_BOOT_S)`, with `REFERENCE_BOOT_S = 90 s (1.5 min)` FIXED (not the
   fleet average — undertesting could skew a fleet average toward slow GPUs).
   A pair that boots in 90 s is charged its listed price; a pair that boots
   twice as long is charged twice as much. An untested pair (no boot samples)
   is charged its listed price (factor 1.0) so cheap unknown GPUs are still
   explored.
2. **Rank.** `rank = score − COST_WEIGHT(0.1) × effective_price`, cheapest as
   the tie-break.
3. **BOOT-ONLY.** Nothing after boot (generation, gallery download) enters the
   score. The score answers one question: how reliably, cheaply, and quickly
   does this GPU boot?
4. **Cumulative boot average.** A new `boot_seconds_total` accumulates every
   recorded boot; the average is `boot_seconds_total / boots_ok` (over ALL
   runs, not the rolling 20 kept for display). Backfilled from the rolling
   samples on first read; fully accurate going forward.
5. **The average is over SUCCESSFUL boots.** Failed boots already count against
   reliability in `score`; including their time would double-penalize the same
   event.

**Callers updated:** `pair_sort_key` / `type_sort_key` (deploy ladder + agent
auto-pick), `/api/gpus` (exposes `avg_boot_s`), the frontend `gpuPerfCompare`
(mirrors `effective_price`), and the ranking log lines (print score, $/hr, boot
time, and effective $/hr).

**Data reset (user request):** `gpu_stats.json` and `gpu_cooldowns.json` were
reset (backups: `gpu_stats.json.bak-20260927-130427`,
`gpu_cooldowns.json.bak-20260927-130427`) so the new logic starts fresh.

## REVISION 4 (2026-09-27) — Wilson was too harsh; replaced by an add-one smoothed boot-success rate (user-approved)

Wilson punished small samples far too hard: L4 (4 boots, 1 failure) showed 38% and the break-even RTX 3090 (1/1) showed 9-10%, so reliably-booting GPUs looked bad. The MIN_BOOTS=3 gate also contradicted the "beat 0.50" intent (3/0 scored 0.44, below neutral).

1. ONE score — the add-one smoothed boot-success rate: score = (boots_ok + 1) / (boots_ok + boot_failures + 2). 0 boots = 0.50; successes == failures = 0.50; successes > failures is ALWAYS > 0.50; failures leading is < 0.50. More successes raise it, more failures lower it, and it converges to the true rate as data grows.
2. NO MIN_BOOTS gate — every boot counts immediately.
3. Boot-only — generations and errors never enter the score.
4. Reference boot time -> 120 s (was 90 s): effective_price = price_per_hour × (avg_boot_s ÷ 120).
5. Cost weight -> 0.2 (was 0.1): rank = score − 0.2 × effective_price, cheapest as the tie-break. 0.2 reorders close calls without dragging reliable GPUs below 0.50 (0.5 did).
6. A boot ready AFTER the 3-minute threshold counts as a FAILURE ONLY — never also a success, and its time never enters the average boot time (fixes a real double-count seen live).
7. Definitions: "success" = a successful BOOT (ComfyUI ready within 3 minutes); "generation" = one produced image. The reliability panel shows them as two separate metrics.

Sample (live pairs, 120 s reference, weight 0.2):

| Pair | boots OK | fails | avg boot | $/hr | eff $/hr | score | cost penalty | rank |
|---|---|---|---|---|---|---|---|---|
| A40 SECURE | 2 | 0 | 67.9 s | 0.49 | 0.28 | 0.75 | 0.06 | 0.69 |
| L4 SECURE | 4 | 1 | 150.2 s | 0.49 | 0.61 | 0.71 | 0.12 | 0.59 |
| RTX 3090 SECURE | 1 | 0 | 91.4 s | 0.50 | 0.38 | 0.67 | 0.08 | 0.59 |
| RTX PRO 4000 SECURE | 1 | 0 | 99.1 s | 0.57 | 0.47 | 0.67 | 0.09 | 0.57 |
| RTX A5000 SECURE | 2 | 1 | 129.9 s | 0.27 | 0.29 | 0.60 | 0.06 | 0.54 |
| RTX 3090 COMMUNITY | 1 | 1 | 65.5 s | 0.22 | 0.12 | 0.50 | 0.02 | 0.48 |

Callers to update: pair_sort_key / type_sort_key, the /api/gpus annotation, the frontend gpuPerfCompare + gpuEffectivePrice (REFERENCE 120) + the reliability panel labels, the ranking log lines, and the AI knowledge.

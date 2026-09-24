# GPU Boot-Failure Tracking + Automatic Cooldown (2026-09-24, user-approved design)

## Goal

Give the user a sense of which GPUs start pods FASTEST, and automatically rotate
auto-selection away from pairs that repeatedly start too slowly — so more GPUs
get tried and real trends accumulate. Money-safety untouched: cooldown only
reorders/skips deploy ATTEMPTS (like the user blacklist); the existing dynamic
boot budget and the 5-minute zero-byte auto-terminate remain the ONLY kills.
No new pod-kill threshold anywhere.

## Definitions (user decisions 2026-09-24)

- **Error** (renamed from "failed"): a generation that threw and saved no image.
  Tracked separately — reflects workflow/models, not the GPU. UI label becomes
  "N error(s)". Internal field `generations_bad` kept for data compatibility;
  `summary()` also emits `errors`.
- **Failure** (NEW): a pod session whose ENTIRE startup (deploy -> ComfyUI HTTP
  200, i.e. the `*** COMFYUI FULLY BOOTED ***` moment) took longer than the
  user's failure threshold — **default 180 s (3 minutes), user-owned, editable
  in the UI** — OR never became ready (the readiness wait gave up). Stats and
  ladder-ordering only; never kills anything.
- **Stall thresholds are NOT touched** (AGENTS.md 5a): stalls remain the
  pod-side download watcher (popup-only). Failure is about the WHOLE startup,
  a separate, user-owned number.

## Cooldown rules (user decisions 2026-09-24)

- Per **GPU + cloud pair** (same granularity as the user blacklist).
- **2 consecutive boot failures** -> cooldown starts: **base 30 minutes**.
- Each REPEAT trigger doubles the duration (60, 120, ... **capped at 24 h**).
- After a cooldown expires the pair is eligible again (streak fresh, escalation
  level KEPT). Two more consecutive failures -> next longer cooldown.
- **Any success resets** the streak AND the escalation level to base.
- **Manual GPU picks BYPASS cooldown** (explicit user intent wins; loud warning
  logged). Cooldown steers AUTO-selection only: the create_pod ladder
  alternatives AND the agent-loop auto-pick.
- Favorites cool down too (else the user is stuck retrying a slow favorite).
- Cooldown state lives in its OWN module/file so gpu_stats.py stays
  diagnostics-only and the user's gpu_preferences.json blacklist stays pristine.

## Implementation

### Backend

1. **NEW `backend/gpu_cooldowns.py`** + `gpu_cooldowns.json` next to the exe.
   Per pair key `<gpu id>|<CLOUD>`: `streak`, `level`, `cooldown_until_ts`,
   `last_reason`. API: `record_outcome(gpu_id, cloud, ok)` (transitions above,
   loud plain-English logs), `remaining_s(gpu_id, cloud)`, `active()`,
   `clear(gpu_id, cloud)`, `prune_unknown(valid_ids)`.
2. **`backend/gpu_preferences.py`**: store `boot_failure_threshold_s`
   (default 180) — user-owned via the existing prefs file; helper
   `boot_failure_threshold_s()`.
3. **`backend/gpu_stats.py`**: new per-pair counter `boot_failures` +
   `record_boot_failure(gpu_id, cloud, boot_seconds=None)`; `summary()` adds
   `boot_failures` and `errors` (alias of generations_bad). Docstring updated:
   stats stay diagnostics-only; the cooldown module is the user-mandated
   decision-maker fed by the same hooks.
4. **Hooks in `backend/runpod_manager.py`**:
   - At `*** COMFYUI FULLY BOOTED ***` (next to `record_boot`): ok =
     boot_seconds <= threshold -> `gpu_cooldowns.record_outcome(ok)`; on slow
     boot also `gpu_stats.record_boot_failure(boot_seconds)`.
   - On readiness-wait give-up (never ready): same with ok=False,
     boot_seconds=None. Locate the exact give-up return path(s).
   - **Ladder**: skip ladder alternatives whose pair is cooling (loud log,
     same pattern as blacklist removal). The user's manual pick (attempts[0])
     is NEVER filtered; warn when it is cooling.
5. **`backend/agent_loop.py`**: auto-pick candidate filtering also drops pairs
   on active cooldown (same place as the both-clouds-blacklist filter).
6. **`backend/main.py`**:
   - `GET /api/gpus` annotation: per-GPU `cooldowns: {COMMUNITY: s, SECURE: s}`.
   - `GET /api/gpu/stats`: merge `cooldown_remaining_s` into each row.
   - `POST /api/gpu/cooldowns/clear` `{gpu_id, cloud}` (USER-ONLY).
   - `POST /api/gpu/preferences` new action `set_threshold` (minutes) ->
     `boot_failure_threshold_s`; `GET /api/gpu/preferences` returns it.
7. **AI knowledge sync**: one sentence in `backend/assistant_knowledge.md`
   (GPU preferences section): cooldowns exist, are automatic + temporary, the
   AI cannot see/change them; auto-pick respects them. Sync the dist copy.

### Frontend

8. **Reliability panel** (`frontend/app.js` `refreshGpuStats`):
   - "N failed" -> "N error(s)" (uses `errors`).
   - New counter `N failure(s)` (boot failures, bad color) when > 0.
   - Cooldown chip `⏳ ~23 min` + ✕ clear button (calls the clear endpoint).
9. **GPU card settings**: number box "Failure = startup longer than [3] min"
   (persists via set_threshold); loaded at init from GET /api/gpu/preferences.
10. **Dropdown**: GPU options show "(cooling)" when any cloud pair is cooling
    (informational; manual pick still allowed).
11. **CSS**: cooldown chip style matching the existing tokens.

### Gates

12. `scripts/build_exe.bat`: + hidden import `gpu_cooldowns`.
13. `scripts/verify_built_exe.py`: markers for gpu_cooldowns (real string
    constants — log messages), prefs threshold helper, stats boot-failure.
14. `.gitignore`: + `gpu_cooldowns.json`.
15. Verify: py_compile + AST structure check + node --check + frontend IDs +
    build -> ALL MARKERS IN BUNDLE. ONE rebuild at the end.
16. Commit + push; HANDOFF.md session entry; test instructions in chat.

# GPU Favorites + Blacklist + Reliability Stats — Plan

Written 2026-09-24 (architect mode). Goal: the user reports unstable GPU nodes causing
slow pod setup / ComfyUI / model downloads. Add user-owned GPU favorites + blacklist,
make auto-selection prefer favorites, never select blacklisted GPUs, and add a strict
"this GPU only" mode. Optionally track per-GPU reliability stats (diagnostics only).

## Answers to the user's questions

1. **Select a specific GPU without auto-switching?** Manual launch already respects the
   pick (sold-out -> strategy prompt, never silent downgrade, runpod_manager.py ~1580).
   Gaps: (a) the AI-agent flow hardcodes `fallback_strategy="cheapest_fit"`
   (agent_loop.py ~852) so a sold-out pick is silently substituted; (b) auto-pick when
   the dropdown is empty grabs the absolute cheapest (app.js ~1567). Fix = strict toggle
   + favorites-aware auto-pick.
2. **Favorites / blacklist with auto-selection:** favorites first (cheapest-first inside
   the group), then the general pool, blacklist never attempted. Implemented in the
   deploy ladder (covers manual, AI agent, and queue callers in one place) + in the two
   auto-pick sites.

## Design

### Storage — new `backend/gpu_preferences.py`
- `gpu_preferences.json` next to the exe (same pattern as model_blacklist.json /
  stall_history.json). Shape: `{ "favorites": ["<gpu id>", ...], "blacklist": [...] }`.
- Guard: an id can never be in both lists (adding to one removes it from the other).
- `prune_unknown(ids)` — drop ids no longer in the live catalog (harmless, logged).
- Helpers: `favorite_ids()`, `blacklisted_ids()`, `add_favorite(id)`,
  `remove_favorite(id)`, `add_blacklist(id)`, `remove_blacklist(id)`.

### API — `backend/main.py`
- `GET /api/gpu/preferences` -> `{ favorites: [...], blacklist: [...] }`.
- `POST /api/gpu/preferences` -> body `{ action: "favorite"|"unfavorite"|"blacklist"|
  "unblacklist", gpu_id: "..." }`; validates the id exists in the catalog; loud logs.
- `GET /api/gpus` -> each GPU gains `favorite: bool` and `blacklisted: bool` so the
  frontend renders groups without extra calls.

### Deploy ladder — `backend/runpod_manager.py create_pod`
- Read prefs at ladder-build time. Order: user's manual pick first (explicit choice
  wins) -> favorites by per-cloud price -> general pool by per-cloud price.
- Blacklisted GPUs removed from the ladder entirely (log: "GPU X is blacklisted —
  skipped; N option(s) dropped"). Blacklisted ids are also removed from favorites
  defensively.
- Manual pick that IS blacklisted: refuse with a clear plain-English error telling the
  user to un-blacklist it first (recommended default; confirm with user).
- VRAM floor + REST-enum filter unchanged. No new kill thresholds (AGENTS.md 5a).

### Auto-pick sites
- `frontend/app.js startPod` auto-select: prefer the cheapest favorite that exists;
  fallback to cheapest general. Candidates list sent to the backend: blacklist removed,
  favorites first (then price order) — belt and braces with the backend filter.
- `backend/agent_loop.py launch_pod` auto-pick (VRAM-aware): same preference order.
  Never proposes/changes GPU prefs (GPU control is user-only, 2026-08-31 mandate).

### Strict mode (answers question 1 fully)
- Frontend toggle "Use ONLY my picked GPU (never substitute)", persisted in
  localStorage like the baked-image toggle, sent with every agent start
  (`strict_gpu: bool` in AgentRunStartRequest) and used by `startPod`.
- When ON and the user picked a GPU: agent launch passes `fallback_strategy=null`
  (sold-out surfaces the existing prompt/handling instead of walking the ladder).
  Manual flow already behaves this way; the toggle makes it explicit.

### Frontend UI (glassmorphic, existing tokens)
- `#gpu-select` grouped: optgroup "★ Favorites" first, then "All GPUs"; cheapest-first
  inside each group; placeholder "— Select a GPU —" unchanged (no preselect mandate
  2026-08-25 preserved).
- Two small buttons next to the dropdown: "★ Favorite" / "🚫 Blacklist" acting on the
  currently selected GPU; a chips row underneath lists current favorites + blacklisted
  GPUs, each with an ✕ to remove. Blacklisted GPUs are hidden from the dropdown but
  visible as chips.
- Toast + log when the ladder skips a blacklisted GPU or drops off favorites to the
  general pool.

### Decisions (user, 2026-09-24)
- Blacklist granularity: per GPU + CLOUD PAIR (e.g. "RTX 3090 on COMMUNITY only") —
  more precise. Favorites stay per GPU TYPE (a favorite GPU is good on any cloud).
- Manual pick of a partially-blacklisted GPU: the ladder simply skips the blacklisted
  cloud for that GPU (the dropdown has no cloud choice). A GPU blacklisted on BOTH
  clouds is hidden from the dropdown entirely.
- GPU reliability stats + the GPU Reliability card: APPROVED — in scope.
- No other QoL upgrades.

### Enhancement — GPU reliability stats (APPROVED)
- New `backend/gpu_stats.py`: `gpu_stats.json` next to the exe. Per key
  `<gpu id>|<cloud>`: pods launched, boot seconds (from wait_until_comfy_ready
  completion), stall events (existing stall relays), generation success/fail counts,
  last used timestamp. Written on pod creation (winning gpu + cloud), boot completion,
  stall relays, and generation completion. DIAGNOSTICS ONLY — no thresholds, no
  auto-kills, no auto-blacklisting (AGENTS.md 5a; blacklist is always user action).
- Homepage "GPU Reliability" card (compact, glassmorphic): per GPU a row with
  launches / avg boot / stalls / pass-fail; the favorites/blacklist buttons can also
  act from these rows.
- The AI stays blind to raw stats by default (no snapshot feed) — a single
  informational line in the snapshot ("GPU favorites: X, Y; blacklisted: Z — the AI
  never picks GPUs") is the only AI-facing addition, plus assistant_knowledge.md sync.

## Files touched
- NEW `backend/gpu_preferences.py`
- NEW `backend/gpu_stats.py` (optional item)
- `backend/main.py` (endpoints, /api/gpus annotation, agent start passthrough, stall
  relay hooks for stats)
- `backend/runpod_manager.py` (ladder reorder + blacklist filter + stats hooks)
- `backend/agent_loop.py` (auto-pick preference order + strict_gpu passthrough)
- `frontend/index.html`, `frontend/app.js`, `frontend/style.css` (dropdown groups,
  buttons, chips, strict toggle, reliability card)
- `backend/assistant.py` + `backend/assistant_knowledge.md` (+ dist copies) — one
  informational line + facts section
- `scripts/build_exe.bat` (hidden imports for the two new modules),
  `scripts/verify_built_exe.py` (markers for the new modules)

## Constraints honored
- MONEY IS READ-ONLY: this feature only reorders/skips deploy attempts; nothing touches
  billing beyond the existing deploy path.
- Stall thresholds untouched (AGENTS.md 5a). Stats are diagnostics only.
- The AI agent cannot modify favorites/blacklist and cannot pick GPUs.
- $0.00 idle guarantee untouched — ladder changes do not affect termination paths.

## Verification (user runs in the app; AI runs no pods)
- Favorite a GPU -> dropdown regroups with the star section on top.
- Blacklist a GPU -> it disappears from the dropdown, appears in the chips row.
- Launch with a favorite available -> log shows the favorite first in the ladder.
- All favorites sold out -> log/toast says it fell to the general pool.
- Try launching a blacklisted GPU manually -> clear refusal message.
- Strict toggle ON + agent run with a sold-out pick -> sold-out prompt, no substitution.

## Open decisions (asked 2026-09-24)
1. Blacklist granularity: GPU type only (recommended) vs GPU + cloud pair?
2. Manual pick of a blacklisted GPU: refuse (recommended) vs warn-and-allow?
3. Include the GPU reliability stats card in the same pass (recommended) or later?

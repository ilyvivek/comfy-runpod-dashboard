# UI Overhaul Plan — "AI-First Cockpit" (2026-09-26)

## Goal

Replace the cluttered two-column dashboard with a minimal, modern, glassy,
AI-agent-centered UI. The AI agent chat becomes the main surface. All current
features survive — they are re-homed into views, drawers, and windows. Nothing
is deleted without explicit user instruction (AGENTS.md §6).

## User decisions (2026-09-26)

1. Layout = AI-first cockpit: chat in the center, slim icon rail on the left,
   views for Gallery / Queue / Library / System.
2. ONE bar at the top (no bottom strip): brand + status dot + boot lights +
   progress bar + cost + Terminate + logs button.
3. Inline image results in the chat; images already auto-save to the gallery —
   the chat card is a live preview of the gallery item (click → viewer).
4. Everything else in the brainstorm approved (quick-action chips, manual-mode
   fold-away, diagnostics window, notification center, remembered state).

## Target layout

```
+------------------------------------------------------------------+
| TOP BAR (one slim glass bar, always visible)                     |
| [◈ brand] [● status] [boot lights] [====progress====] [$cost]    |
|                                                [Terminate] [Logs]|
+------+-----------------------------------------------------------+
| rail |  CENTER VIEW (switched by the rail)                       |
| icon |   Chat (default, full height)                             |
| rail |   Gallery                                                 |
|      |   Queue                                                   |
|      |   Library                                                 |
|      |   System                                                  |
+------+-----------------------------------------------------------+
```

- **Rail** (~64 px, left): Chat / Gallery / Queue / Library / System icons.
  Collapses to labels-off at narrow window widths.
- **Top bar**: merges today's topbar + the planned bottom status strip.
  Boot lights become compact dots with tooltips; the progress bar is the
  flexible middle segment; cost block compresses to Session + Balance;
  Terminate + a Logs button (opens the Diagnostics window) on the right.
- **Chat view (default)**: the AI agent conversation, full height, hero input
  box, quick-action chips, inline image result cards, approval/plan cards,
  thinking toggles — all existing assistant machinery, re-skinned.
  - Collapsible **Manual mode** panel under the input: the generation form
    (workflow, prompt, negative, seed, steps, CFG, LoRA trigger/strength,
    batch box) — same element IDs, folded away by default.
  - **Launch settings** drawer button: Pod Control contents (GPU select,
    favorites/blacklist, failure threshold, strict GPU, disk size, baked-image
    toggle, model rows, Civitai resolve, custom nodes textarea, Launch Pod).
- **Gallery view**: Gallery + Experiment history cards.
- **Queue view**: Generation Queue card (reclaim toggle, GPU note, clear).
- **Library view**: Recipe Library (+ Import), Custom Nodes Registry,
  Baked Image.
- **System view**: GPU reliability (with sort controls), stray-pod scanner,
  Active Listeners, GPU failure threshold, and pointers to Diagnostics.
- **Diagnostics window** (new overlay, tabbed): app log + pod logs — opened
  from the top-bar Logs button. The on-page log panes move here.
- **Unchanged windows**: image viewer, experiment viewer, stall popup, recipe
  import/edit, GPU fallback, confirm modal, toasts.

## Hard constraints (from AGENTS.md)

- NO feature removal; every existing element ID must keep working or the
  223-ID verifier (`scripts/verify_built_exe.py` / verify_frontend_ids) must be
  updated in the same pass.
- The AI agent's form-fill targets (prompt box, negative, seed, steps, CFG,
  LoRA strength, model rows, GPU select…) keep their IDs — the agent breaks
  silently otherwise.
- Money stays read-only; Terminate stays one click away; $0-idle guarantees
  untouched; stall thresholds untouched.
- Glassmorphic aesthetic per AGENTS.md §10 — refine tokens, never bolt on.
- Rebuild the exe ONCE at the end (build_exe.bat) + verify markers; commit and
  push.

## Phases

### Phase 0 — See the app (screenshot harness capability)
- Add a `screenshot(name)` helper to `scripts/test/helpers/app_driver.py`
  (Playwright `page.screenshot()` over the existing WebView2 CDP connection),
  saving PNGs to `scripts/test/results/screenshots/`.
- New NO-MONEY harness case `ui_look`: spawns the app, captures full-window
  screenshots of the default page and each view/drawer/window open, writes a
  plain-English report. No pod, no spending.
- This lets the AI look at real pixels and iterate on the design before the
  user ever judges it.

### Phase 1 — Shell skeleton
- New layout in `frontend/index.html`: top bar (merged), rail, view
  containers. Existing cards are MOVED into their new homes (DOM relocation,
  not recreation) so `app.js` wiring and IDs survive.
- View-switching logic + rail active states + localStorage-remembered last
  view.
- Boot lights + progress + cost + Terminate + Logs button wired into the top
  bar (reuse existing update functions: `updatePodUi`, `setBootStage`,
  `handleBootProgress`, `refreshBalance`).

### Phase 2 — Re-home every card
- Chat view: assistant panel content becomes the center column (in-place, not
  the slide-in drawer); quick-action chips; inline image result cards wired to
  the existing progress/gallery events; Manual mode fold-away; Launch settings
  drawer.
- Gallery / Queue / Library / System views populated from the moved cards.
- Diagnostics window with app-log + pod-log tabs (reuse `#log` and `#pod-log`
  nodes).
- Update `verify_frontend_ids` expectations in the same pass.

### Phase 3 — Visual polish
- Style tokens: softer frosted glass, spacing rhythm, one accent, consistent
  radius/typography; 150–200 ms fade/slide motion on view switches, drawers,
  cards.
- Notification center (bell) collecting toasts.
- Ctrl+K command palette (jump to view/window) — optional, cut if it risks
  scope.
- Remembered state: last view, drawer widths, collapsed sections.

### Phase 4 — Harness + verification
- Update harness cases whose selectors changed (assistant panel is no longer
  a slide-in `.open` drawer — the §19.2 quirks get re-verified and the driver
  helpers adjusted).
- Run `ui_look` (free) + `ai_agent_generate`-style flow ONLY with user
  approval (money); iterate on screenshots until the design looks right.
- Full-log review + confusion-ledger scan after any run (AGENTS.md mandates).

### Phase 5 — Ship
- `node --check frontend/app.js`, py_compile untouched backend, build exe ONCE,
  verify markers, commit + push, HANDOFF.md update, concise test instructions
  for the user (bullet steps → expected → failure looks like).

## Risks / blind spots

- Harness selector breakage (expected; fixed in Phase 4).
- Agent form-fill targets must keep IDs (guarded by the ID verifier).
- pywebview window resizing: rail collapses, drawers go near-fullscreen at
  small widths.
- Scope: phases land independently — the app stays usable between phases.
- The assistant panel's fixed-position quirks (§19.2) disappear once it becomes
  the center column; harness helpers must be re-verified, not assumed.

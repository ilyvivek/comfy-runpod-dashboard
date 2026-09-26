# UI Refinement Round 2 — Plan (2026-09-26)

## Goal

Refine the "AI-first cockpit" shell and, above all, redesign the AI panel so it
matches the rest of the app's glassmorphic aesthetic. Make the pod/generation
progress card a **per-generation inline card** that appears only when a
generation is triggered and freezes in place as a record when it finishes.

## User decisions (2026-09-26)

1. The 🧾 Logs button **stays inside the status card** — logs are only relevant
   during a generation, so no permanent home is needed.
2. The manual "Launch Pod" path is **intentionally ignored** (the AI agent runs
   everything; the user never launches manually).
3. **Deferred (valid, think later):** multiple generations in one chat, and the
   fact that the same progress bar serves both boot and generation.
4. **Implement ALL proposed QoL upgrades.**
5. **Per-generation progress cards:** each generation gets its own card below
   its plan card; when it finishes it freezes in place as a record; a new
   generation gets a fresh card.
6. Run the free `ui_look` harness first to see the current pixels.

## Hard constraints (AGENTS.md)

- Every element ID referenced by `$("...")` in app.js must keep existing in
  index.html ([`scripts/verify_frontend_ids.js`](../scripts/verify_frontend_ids.js)).
- No feature removal; money read-only; $0-idle guarantees and stall thresholds
  untouched.
- Glassmorphic tokens only ([`frontend/style.css`](../frontend/style.css) `:root`).
- Rebuild the exe ONCE at the end; verify markers; commit + push; update HANDOFF.

---

## Part A — Shell tweaks

### A1. Center the rail buttons vertically
- [`frontend/style.css:2261`](../frontend/style.css:2261) `.rail`: add
  `justify-content: center;` (there is no `.rail-spacer` in the markup, so the
  5 buttons will center as a group).

### A2. Top bar reorder + spacing
- [`frontend/index.html:35`](../frontend/index.html:35): move the
  `#status-pill` block to AFTER the `.cost-block`, immediately before
  `.topbar-actions` (Terminate). New order: brand → metrics → status pill →
  Terminate.
- [`frontend/style.css:78`](../frontend/style.css:78) `.topbar`: add extra
  spacing between the brand and the metrics (e.g. a larger gap or a
  `margin-left` on `.cost-block`), so the branding is visually separated from
  the numbers.

---

## Part B — Per-generation progress card (the core change)

### B1. Turn `#status-card` into a hidden template
- Keep the element and ALL its IDs in index.html (so `$("...")` refs and
  `verify_frontend_ids` stay valid), but hide it by default
  (`hidden` attribute + a `.status-card-template` class).
- It is never shown directly; it is only a source to clone.

### B2. Progress-card controller in app.js
Add a small controller (near the boot-stage code, ~line 520):

- `activeProgressCard` — an object holding direct element references for the
  CURRENT generation's card: `{ root, stages, stageEls, fill, pct, label,
  detail, banner, bannerText, reopenBtn, startedAt, costEl }`.
- `createProgressCard(anchorEl)` — clones the template, **strips every `id`
  attribute** from the clone and its descendants (so IDs stay unique), inserts
  the clone after `anchorEl` (or appends to `#assistant-messages` when there is
  no anchor), wires the Logs button + stall-terminate + stall-reopen handlers
  on the clone, sets `activeProgressCard`, and returns it.
- `getProgressEl(name)` — returns the element from `activeProgressCard`, falling
  back to the template's ID element when no card is active (so nothing throws).
- `freezeProgressCard(state)` — marks the card done/failed (green/red stamp),
  stops the elapsed timer, and clears `activeProgressCard`.

### B3. Refactor the progress functions to target the active card
Rewrite these to use `getProgressEl(...)` / `activeProgressCard` instead of
`$("progress-fill")` etc.:
- `setBootStage` / `resetBootStages` ([`frontend/app.js:529`](../frontend/app.js:529))
- `handleBootProgress` ([`frontend/app.js:563`](../frontend/app.js:563))
- generation progress / done / failed handlers
  ([`frontend/app.js:1028`](../frontend/app.js:1028), `:1099`, `:1131`)
- `updatePodUi` offline branch ([`frontend/app.js:328`](../frontend/app.js:328))

### B4. Lifecycle
- **Trigger:** on the `boot_launch` event ([`frontend/app.js:1047`](../frontend/app.js:1047))
  — create the card below the most recent plan card (tracked as
  `window.__lastPlanCard` when a plan card is created at
  [`frontend/app.js:7980`](../frontend/app.js:7980)), then call
  `resetBootStages()` so the new card's lights start at stage 1.
- **Finish:** on `generation_done` → `freezeProgressCard("done")`; on
  `generation_failed` → `freezeProgressCard("failed")`; on pod offline while a
  card is active → `freezeProgressCard("ended")`.
- The frozen card stays in the conversation as a record.

---

## Part C — AI panel redesign (all QoL upgrades)

All styling in [`frontend/style.css`](../frontend/style.css); structural changes
in [`frontend/app.js`](../frontend/app.js) where noted.

### C1. Generation block grouping
- When a plan card is created, wrap it in a `.gen-block` container appended to
  `#assistant-messages`; store it as `activeGenBlock`.
- The progress card, agent step lines, and the result image card are appended
  INTO the active block, so each generation reads as one discrete job.

### C2. Messages + empty state
- Refine `.msg` bubbles: consistent radius/spacing, a subtle role accent (a
  small ✦ glyph on AI messages), better typography and link/code styling.
- Add a friendly empty state for a fresh chat (replaces the single greeting
  bubble with a styled intro card).

### C3. Plan card
- Numbered steps with a per-step type icon, a collapsible body, and a clear
  running/done state header. Keep the read-only agent behaviour and the
  `_markStatus` API intact.

### C4. Edit / action cards
- One consistent card shell: a colored left accent bar, a header row with an
  icon + title, and a body. Edit cards get a clear red/green diff header with a
  target label. Keep the existing approve/deny wiring and `_actionKey` dedupe.

### C5. Agent steps as a timeline
- Restyle `.msg-agent` into a timeline row (status dot + label) and group
  consecutive agent lines under a shared left rail.

### C6. Thinking block
- Subtle collapsible with a brain glyph and a live "thinking…" pulse while
  streaming; keep the per-block copy button and the scroll-lock algorithm.

### C7. Image card + fetch receipt + input row + header
- Refine `.msg-image` (caption row, hover), `.fetch-receipt` (small chip row),
  the input row (focus ring, send button), and the panel header buttons.

### C8. Progress card content
- Add elapsed time (mm:ss) and live cost to the card, plus the frozen
  done/failed stamp from B2.

---

## Part D — Verification

1. **Phase 0 (first):** run the free `ui_look` harness
   (`.\venv\Scripts\python.exe scripts\test\run.py ui_look`), open the saved
   PNGs in `scripts/test/results/screenshots/`, and judge the current AI panel
   before editing.
2. Update `ui_look` checks if the shell structure changes (e.g. the status card
   is now a hidden template — the `logsBtn` check still passes because the ID
   remains in the DOM).
3. `node --check frontend/app.js`; `node scripts/verify_frontend_ids.js`;
   `py_compile` any touched backend (none expected).
4. Re-run `ui_look`, read the new screenshots, iterate until the design looks
   right.
5. Build the exe ONCE (`scripts\build_exe.bat`); confirm ALL MARKERS IN BUNDLE.
6. Commit + push; update [`HANDOFF.md`](../HANDOFF.md); deliver short bullet
   test instructions (step → expected → failure looks like).

## Risks / blind spots

- **ID duplication:** the clone MUST have its IDs stripped, or
  `getElementById` will resolve to the hidden template and updates will silently
  go nowhere.
- **No active card:** every progress function must no-op safely when
  `activeProgressCard` is null (e.g. a stray event after a freeze).
- **Harness selectors:** `ui_look` asserts `#btn-open-logs` exists — it still
  does (template), but the check may need to look inside the active card.
- **Deferred items** (multiple generations, shared progress bar) are explicitly
  out of scope for this round.

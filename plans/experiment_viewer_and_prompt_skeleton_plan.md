# Plan — Prompt Skeleton + Experiment Viewer (Mods_to_make.md Now lines 3 + 5)

Status: APPROVED brainstorm 2026-09-25. All decisions below are USER decisions made in chat.

## User decisions (final)

1. **Prompt skeleton** = a checklist of element CATEGORIES that must be addressed in every
   prompt — never specifics. The AI tailors each element to the current concept (wiggle
   room), which preserves concept diversity. Applies to EVERY generation, not just experiments.
2. **Visible self-check line** in every generation reply listing the categories covered.
3. **AI notes layer kept**: a guidelines subsection where the AI records prompting lessons
   via `edit_guidelines` proposals (user approves each) — sits on top of the app-side floor.
4. **Blinding feature REMOVED completely** — all experiment info always visible to user AND AI.
5. **Experiment Viewer** replaces the old comparison pane entirely (compare pane deleted).
6. Viewer always shows the ENTIRE experiment — ALL runs grouped and labeled by run.
7. The ⚖ Compare button becomes **"Open Experiment"**, visible ONLY when the image open in
   the viewer belongs to an experiment; it opens the Experiment Viewer.

---

## Part A — Prompt skeleton (Mods line 3)

### A1. `backend/assistant.py` — new PROMPT SKELETON hard-rule section
Added to the system prompt (visible to BOTH the chat path and `agent_loop.py`, which imports
`SYSTEM_PROMPT`). Categories only — NO example scenes, NO example wording (no-examples rule):

Every positive prompt must contain a clause for each of:
1. Subject & anatomy — who/what, physical description
2. Pose & action — what the subject is doing, body positioning
3. Camera & composition — shot distance, angle, framing
4. Lighting — its character (the AI picks the kind)
5. Environment — where it happens, surroundings
6. Color & grade — palette/tone direction
7. Skin/texture/material detail — surface realism cues
8. Style & render quality — fidelity/medium feel
9. Mood/story — the emotional or narrative thread

Rules attached:
- Each element = ONE short clause (never a paragraph; over-specification fights the model).
- During experiments: the tested variable lives in ONE category; the other categories stay
  SUBSTANTIVELY the same across variants (wording may vary, meaning must not). Seed stays
  identical across variants.
- Negative prompt: the same idea — a set of categories the negative prompt must always
  address (the AI picks the terms), so negatives never drift between variants.
- **Visible self-check line**: every generation reply carries ONE short line listing the
  categories covered (e.g. a compact checklist line after the CONCEPT TRAIL). A missing
  category is a visible failure the user can catch instantly.

### A2. `backend/assistant_guidelines.md` — AI notes layer
New subsection under the existing `## Prompt design` section: the AI's OWN prompting notes
(what element orderings/wordings produced better images). Maintained ONLY via approved
`edit_guidelines` proposals. Seeded with the skeleton categories as headings, no examples.
Sync the `dist/` copy.

### A3. `backend/assistant_knowledge.md` — document the skeleton
New section: the 9 categories, the one-clause rule, the experiment hold-constant rule, the
self-check line requirement, and the notes-layer behavior. Sync the `dist/` copy.

### A4. Verify gate
`scripts/verify_built_exe.py`: + markers for the skeleton section (assistant module string
constant) + a data-file marker for the knowledge section. Build ONCE at the end.

---

## Part B — Experiment Viewer (Mods line 5 + decisions 4-7)

### B1. Remove blinding everywhere
- `backend/experiments.py`: drop `blinded` from group creation/updates; DELETE `lift_blind()`;
  `load_history()` strips `blinded` from old records (same pattern as the verdict strip).
- `backend/main.py`: DELETE `POST /api/experiments/unblind` + `ExperimentUnblindRequest`;
  the record path stops writing `blinded` (PNG chunk + history entry).
- `backend/agent_loop.py`: both experiment-tag sites (enqueue_generation ~L1216, generate
  ~L1752) stop reading/forwarding `experiment_blinded`.
- `backend/image_metadata.py`: stop writing the blinded field; reader ignores it in old files.
- `backend/assistant.py` + `backend/assistant_knowledge.md` (+ dist copy): remove the
  `experiment_blinded` action field + COMPARISON TAGS blinding text — the AI always sees and
  sends full details.
- `frontend/app.js`: remove blind-note UI + role-hiding in compare rendering (pane is being
  replaced anyway) and the `lift_blind` call in the feedback send path.

### B2. New Experiment Viewer window (replaces the compare pane)
- **Shell**: full-screen overlay in the existing glassmorphic pattern (like `.viewer-overlay`),
  inherits the scroll-containment rules (style.css ~L987 pattern). New CSS uses the design
  tokens (frosted surfaces, 20px rhythm, accent palette, radius/typography).
- **Left**: auto-fit grid of ALL images in the experiment — CSS grid, orientation-aware
  reorientation to maximize tile size (portrait-heavy → more columns; landscape → fewer),
  NO checkboxes, always every image. Images grouped and labeled by agent run
  (`experiment_run_id` batch, legacy batch last) — the whole experiment is always shown.
  Click a tile → opens that image in the main viewer.
- **Right**: info panel — group id, variable, per-image rows (thumbnail, short ID, role,
  intent, run label), per-image feedback textboxes (reuse the compare-feedback-slot pattern,
  10-line height) + the combined "Send feedback to AI" behavior from the compare pane
  (saves both/all notes via /api/tracking/feedback, fetches episodes, sends ONE combined
  message — NO lift_blind call anymore).
- **"Send Experiment to AI Vision" button**: attaches ALL experiment images (downscaled
  1024px JPEG via the existing downscale helper; warn instead of silently dropping if the
  set is huge) + the experiment details (variable, roles, intents, image IDs). The reply
  flow is IDENTICAL to Analyze with AI Vision: same analysis presentation, refinement
  messages, approval cards rendered pane-local (Approve All bar, thinking toggle, copyable
  text, no-plan rule — all inherited from the session-142 machinery by reusing the same
  bridge + render code with a container argument).
- **Backend**: new endpoint `GET /api/experiments/group/{group_id}` returning the FULL group
  (all runs) + the gallery filenames resolved, so the viewer can render without relying on
  the currently-open image's batch.

### B3. Frontend rewiring
- `#viewer-compare` button becomes **"Open Experiment"** (`#viewer-open-experiment`): shown
  only when `currentViewerExperiment()` is truthy; opens the Experiment Viewer.
- DELETE the compare pane: `viewerToggleCompare`, `renderComparePane`, the split-view
  compare wiring that belongs to the pane, `#viewer-compare-pane` markup + CSS. Keep the
  main-viewer split view only where it is not compare-specific (verify each reference —
  split view was compare-pane-only, so it goes with the pane).
- Homepage "Experiment history" card: clicking an entry now opens the Experiment Viewer for
  that group (instead of only opening one image).
- `verify_frontend_ids` updated (removed IDs replaced by new ones).

### B4. AI-facing text updates
- `assistant.py` COMPARISON TAGS + knowledge: no blinding; mention the Experiment Viewer
  exists (informational only — the AI never opens UI).

---

## Flow diagram

```mermaid
flowchart LR
    A[Open image in viewer] --> B{Image belongs to experiment?}
    B -- no --> C[Open Experiment button hidden]
    B -- yes --> D[Open Experiment button visible]
    D --> E[Experiment Viewer window]
    E --> F[Left grid - ALL images - ALL runs labeled]
    E --> G[Right info panel - variable - roles - intents - feedback boxes]
    G --> H[Send Experiment to AI Vision]
    H --> I[All images + details attached]
    I --> J[AI analysis - approval cards only - no generation plans]
    J --> K[User refines + approves edits]
```

## Execution order (Code mode)

1. Part B1 (blinding removal — backend first, then AI texts, then frontend remnants).
2. Part B2 backend endpoint + Part A backend/instruction changes (all edits BEFORE build).
3. Part B2/B3 frontend (viewer window, button rewiring, history card).
4. Part A guidelines/knowledge + dist sync.
5. Checks: `node --check`, `verify_frontend_ids`, `py_compile`, AST structure check after
   any structural edit.
6. `scripts\build_exe.bat` ONCE at the end + `verify_built_exe.py` ALL MARKERS PASS.
7. Commit + push; update HANDOFF.md; deliver short test instructions (Section 8 format).

## Test handoff (draft, for the completion summary)

- Open an image that is part of an experiment → "Open Experiment" button visible → opens the
  viewer with ALL images of that experiment in the grid, grouped by run.
- Click "Send Experiment to AI Vision" → analysis streams with Thinking toggle; reply has
  approval cards only; Approve All bar present; text selectable.
- Ask the AI for any image → reply contains the skeleton self-check line; prompt covers all
  9 categories.
- Old compare pane gone; no console errors from removed IDs.
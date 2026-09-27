# Plan — Latest Experiment Analysis + Edit-Card Rendering Fix

Status: APPROVED (user decisions 2026-09-27). Ready for Code mode.

Scope: the latest experiment (`exp-skislope-1`, run `ag_8b5196441fbd`, 2026-09-26 19:50 CST,
4 images JYBE / ZXTP / ANMC / UX9E) plus the follow-up analysis turn (19:58) and the
"agreed" turn (20:03). Evidence: `dist/dashboard.log` lines ~38600-41700,
`dist/experiment_history.json`, `backend/context_fetchers.py`, `backend/assistant.py`,
`backend/model_tracking.py`, `frontend/app.js`, `frontend/style.css`.

---

## PART 1 — FINDINGS (answers to the user's questions)

### 1a. What the AI FETCHED during the experiment DESIGN turn (19:49, run ag_8b5196441fbd)
- Round 1 (16 fetches): `guidelines_essential`; `guidelines_section` x11 (Model selection,
  Prompt design, Negative prompt design, Workflow settings, LoRA usage, Composition & camera,
  Mood/lighting/atmosphere, Subject & anatomy priorities, Prompting notes, Speed discipline,
  Experimentation strategy); `taste_profile`; `experiments_history`; `pod_state`; `queue_state`.
- Round 2: `models_search` x4; `settings_library` x2.
- Round 3: `models_search` x2; `model_get` x2 (SkiSlope LoRA, breast_size_v2); `settings_library` x2.
- Round 4: `models_search` x3. Round 5: `models_search` x3.
- Then a valid 12-step plan with the experiment tags as TOP-LEVEL fields
  (`experiment_group=exp-skislope-1`, `experiment_role`, `experiment_variable`).

### 1b. What the AI did NOT fetch (the gaps)
- **`feedback_criteria` — NEVER fetched during design.** The 25 grading criteria are the exact
  list the user's feedback window uses. The AI designed the experiment without knowing how the
  images would be graded. (It only fetched them later, in the analysis turn.)
- **`experiment_get` for past experiments — NOT fetched in this run** (only the
  `experiments_history` list). The earlier 19:36 run DID fetch `experiment_get` x3.
- **`image_metadata` for past experiment images — NOT fetched** (minor; the AI cannot see past
  pixels anyway).

### 1c. Did the AI design the images to indicate an experiment?
- YES for TAGGING: the three experiment tags were emitted as top-level fields and the app
  recorded them (`[Experiments] New comparison group 'exp-skislope-1'`, image IDs JYBE/ZXTP/
  ANMC/UX9E, `[Server] Experiment comparison recorded`). The images carry experiment PNG
  metadata and the "Open Experiment" button works.
- PARTIAL for VISIBILITY: the design intent said "framed so her breast silhouette reads
  cleanly", but images 2-4 cropped the face at the eyes (the AI itself flagged this).

### 1d. The prompt was short — did it cover the criteria?
Prompt used (identical for all 4 jobs):
`explicit fully nude photograph of a single adult woman, full body, soft hourglass figure,
large natural supple breasts, small pale areolae, smooth luminous skin with fine natural
texture, standing in a sunlit bedroom, warm golden light, medium-wide frame, face in frame,
photorealistic, sharp focus, 1girl, solo`
- Skeleton coverage: Subject/anatomy YES; Pose/action THIN ("standing"); Camera/composition YES;
  Lighting YES; Environment THIN ("sunlit bedroom"); Color/grade IMPLIED; Skin/texture YES;
  Style/quality YES; Mood/story MISSING.
- Root cause: the SPEED rule says "one short clause per category — complete but never a
  paragraph", which the model reads as "keep it minimal". The user wants MORE deliberate detail.

### 1e. Did the AI send the images twice?
- The images were attached to the ANALYSIS message (19:58:06) AND again to the "agreed" message
  (20:03:54) because the "Include images in messages" checkbox is PERSISTENT (attaches to EVERY
  message while ON). This is BY DESIGN (user decision 2026-09-27: keep it persistent).
- The AI's own `image_metadata` fetches returned 0 (it passed image IDs JYBE/ZXTP/ANMC/UX9E
  instead of filenames), so those did NOT send images.

### 1f. Did the analysis analyze properly / per-criterion / unbiased?
- The AI produced a per-image verdict + predicted match % + analysis + "worth your attention"
  for all 4 images, derived from pixels. Good structure.
- It did NOT walk all 25 criteria in the prose (the protocol says reason per criterion
  SILENTLY and record the per-criterion predictions in the edit round). It focused on
  breast_shape, framing, realism, skin, composition.
- It did NOT record the per-criterion predictions: the follow-up edit had NO `round` object.
- Bias: mostly pixel-derived, but it referenced "the axis this batch is probing" — a slight
  lean toward the experiment intent (the protocol forbids letting the variable sway the verdict).

### 1g. After "Agreed", did it behave properly?
- Mostly YES: it applied the SILENT AGREEMENT rule and proposed ONE `taste_profile` edit
  folding the ski-slope finding into the breast_shape line (verbatim `find`).
- GAPS: (1) no `round` object with the per-criterion predictions; (2) no `guidelines` edit.

### 1h. The edit card did not render the diff
- The card shows only the title "Proposed: edit" and the GLOBAL bottom action bar
  ("1 proposal(s) pending" + Approve All / Deny All). The red/green diff (find + replace) is
  not visible. The card code path (`renderActionCard` -> `addEditableDiff`) looks correct, so
  the cause needs a live DOM check (see Fix A step 1).

---

## PART 2 — FIXES (user decisions incorporated)

### Fix A — Edit-card rendering + per-reply Approve All / Deny All (frontend)
1. DIAGNOSE: add a temporary console/DOM dump (or inspect the live card) to confirm whether
   the diff elements exist but are hidden, or are never appended. Fix the real cause.
2. Ensure the `edit` card ALWAYS renders the red/green diff: a "current" box with the verbatim
   `find` text and an editable "new text" area with the `replace` text, plus the target label.
3. **USER DECISION:** each card keeps its OWN Approve / Deny buttons (one edit per card).
   ADDITIONALLY, group the action cards produced by ONE assistant reply in a container
   (e.g. `.action-group`) and render ONE Approve All / Deny All bar INSIDE that group, applying
   ONLY to that reply's cards. Retire/repurpose the global `#assistant-actionbar` so it no
   longer spans the whole conversation.
4. Keep the stop-on-failure rule and the permanent per-card status lines.

### Fix B — Prompt detail: skeleton + grading criteria (AI instructions, instruction-first)
1. Reconcile the SPEED "concise prompt" rule with the user's demand for detail: require a FULL
   clause per skeleton category (not a single word), still never a paragraph.
2. **USER DECISION:** the skeleton AND the grading criteria are ALWAYS used to design a prompt,
   so they are delivered TOGETHER in ONE fetch, with the text SEPARATED into a SKELETON section
   and a GRADING CRITERIA section. Implement a single fetcher (e.g. `prompt_blueprint`) that
   returns both sections; add it to the create-image and experiment-design request-type maps.
   The AI must design the prompt so the image can score well on the criteria that matter for
   the concept. Applies to EVERY generation.
3. Keep the mandatory SKELETON self-check line; make a missing category a visible failure.

### Fix C — Experiment-design fetches (AI instructions + fetcher map)
1. Add the combined `prompt_blueprint` (skeleton + grading criteria) to the experiment-design
   and create-image request-type maps.
2. Add `experiment_get` (for the most relevant past groups) to the experiment-design map so the
   AI sees how past experiments were structured, not just the list.

### Fix D — Analysis per-criterion recording (AI instructions)
1. Require the calibration `round` object in the taste_profile edit (per-criterion
   match/partial/miss predictions), as the visual-analysis protocol already states.
2. Reinforce "DETAILS NEVER DRIVE THE VERDICT" so the analysis never references the tested
   variable as a reason.

### Fix E — Image attachment behavior (frontend, small)
1. **USER DECISION:** the "Include images in messages" checkbox STAYS PERSISTENT (no change).
2. Make the experiment/analysis message list the FILENAMES prominently so the AI uses them for
   `image_metadata` (it used image IDs and got 0 results). Optionally let `image_metadata`
   accept an image ID and resolve it to the filename.

### Fix F — Rebuild + commit
- Rebuild the exe (`scripts\build_exe.bat`) after all bundled-file edits; verify ALL MARKERS.
- Commit + push; update HANDOFF.md.

---

## USER DECISIONS (2026-09-27)
1. "Include images in messages" checkbox: **PERSISTENT** (unchanged).
2. Skeleton + grading criteria: **one combined fetch, two separate sections** (SKELETON section
   + GRADING CRITERIA section); both always used to design a prompt.
3. Approve All / Deny All: **one bar per reply's card group** (applies only to that reply's
   edits); **each card also keeps its own Approve / Deny buttons**.

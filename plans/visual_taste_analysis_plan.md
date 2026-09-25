# Visual Taste Analysis — AI Vision Calibration Feature

Status: PLANNED (brainstormed + user-approved direction 2026-09-25, Architect mode)
Origin: Mods_to_make.md "Later:" item (automatic image analysis) + user brainstorm.

## Goal

Whenever an actual image (pixels, not just text details) is sent to the AI, the AI
MUST automatically perform a visual analysis — regardless of what the user asked —
predicting the user's reaction per feedback criterion, then asking for the user's
verdict. The user's refinements close the loop: the AI self-scores its prediction,
updates its visual taste profile (user-approved), and proposes guideline edits
grounded in what it literally SAW. This gives the agent a visual understanding of
the user's taste, not just text qualities.

## User decisions (2026-09-25)

- Separate storage file (NOT inside assistant_guidelines.md); AI instructions must
  cover updating BOTH files after an analysis.
- All 6 new criteria added to FEEDBACK_CRITERIA (shared by feedback window + analysis).
- "Analyze with AI Vision" button lives ONLY in the image viewer (single image);
  the comparison pane's existing bulk-send stays as-is. NO gallery batch mode.
- Calibration accuracy tracking: YES (in-reply summary first; panel stat later).
- NO pre-generation taste checking (user keeps control of which images are analyzed).
- Experiments: no new field — the AI writes a "what to look for" brief in its reply
  at plan time (saved via the existing intent metadata) and re-reads it when
  comparison images come back.
- Downscaling stays as-is (1024px JPEG q0.85) for now.
- Storage: hybrid — distilled profile AUTO-INJECTED in every snapshot (small,
  deterministic, no round-trip); full calibration log behind an on-demand action.
  Rationale: a fetch-mandate for the profile risks silent forgetting + adds a
  round-trip to the 5-minute generation budget; the distilled profile is a few
  hundred tokens.

## Architecture

### New file: visual_taste.json (next to assistant_guidelines.md)

Bundled template seeded on first run (same pattern as the guidelines file; added
to --add-data in build_exe.bat). Two layers:

1. `profile` (SMALL — auto-injected in every snapshot):
   - Per-criterion distilled taste summary (what the user's preferences LOOK like),
     e.g. lighting: "warm golden-hour side light preferred; cool blue tones called
     'clinical' twice".
   - `accuracy` block: running tally per criterion — full_matches / partial / misses
     (from calibration rounds), plus overall counts.
2. `calibration_log` (LARGE — on-request only): every round = image filename,
   timestamp, per-criterion prediction, user verdict, per-criterion agreement mark
   (match/partial/miss), the AI's self-score notes.

### New criteria (backend/model_tracking.py FEEDBACK_CRITERIA)

- depth_of_field — "Depth of field & focus — sharpness falloff, bokeh, where the focus lands."
- hands_feet — "Hands & feet — anatomy, finger count, natural placement (a common AI failure point)."
- hair — "Hair rendering — strand realism, how it catches light, vs painted clumps."
- eyes — "Eye quality — symmetry, catchlights, gaze direction, believability."
- background — "Background & environment coherence — does the setting hold together."
- artifacts — "Technical artifacts — generation noise, banding, warped edges, melted details."

### AI instruction changes (backend/assistant.py system prompt + knowledge)

1. VISUAL ANALYSIS PROTOCOL (mandatory whenever image_data is present):
   - BEFORE answering the user's actual question, produce an analysis block:
     a) per-criterion observation (all 22 criteria — what it literally SEES),
     b) per-criterion PREDICTION of the user's reaction, guided by the injected
        visual profile + text guidelines,
     c) explicit mismatch hunt FIRST (anti-sycophancy: find where the image
        CONTRADICTS the profile before confirming matches),
     d) end by asking for the user's verdict + corrections.
   - Predictions are always labeled predictions; the AI NEVER self-confirms.
2. CALIBRATION LOOP (after the user responds to an analysis):
   - Compare its prediction vs the user's words per criterion; self-score
     match/partial/miss; state what it got wrong and why.
   - Propose visual_taste profile updates + edit_guidelines changes grounded in
     what it SAW. Profile writes go through a new approval-gated action
     (update_visual_taste) — same consent model as edit_guidelines. Nothing is
     stored permanently until the user approves.
3. ON-DEMAND LOG ACCESS: new action `request_visual_log` (mirrors
   request_raw_access consent pattern) — the AI may ASK to see its calibration
   log (optionally scoped to one criterion); the app attaches it to the NEXT
   message only after the user approves.
4. GENERATION USE: the auto-injected profile is BINDING input for prompt design
   (DIVERGE-THEN-SEASON STEP 4 seasoning reads it alongside the guidelines tiers).
5. EXPERIMENT BRIEF: at plan time the AI writes a per-test "what to look for"
   brief (which criteria the variable should move, what good/failure looks like)
   in its visible reply; it is saved into the experiment intent metadata. When
   comparison images return, the AI re-reads its brief and reports what it
   literally SEES changed before asking the user.

### Backend changes

- backend/visual_taste.py (NEW): load/save/seed visual_taste.json; profile
  rendering for the snapshot; log append; accuracy tally update; template seed.
- backend/assistant.py:
  - _build_state_snapshot: inject the distilled profile + accuracy summary
    (compact, capped) under a VISUAL TASTE PROFILE heading.
  - chat()/chat_stream(): when image_data present, append the VISUAL ANALYSIS
    PROTOCOL instruction block to the system prompt (auto-trigger, no user ask).
  - new action types: update_visual_taste (approval-gated profile edit),
    request_visual_log (consent-gated raw log attach).
  - _extract_actions: register the new action types.
- backend/main.py: endpoints for the new actions (apply visual-taste edit with
  user approval; fetch calibration log on approval); wire agent_loop execution.
- backend/agent_loop.py: execute the new action types in the server AgentLoop.
- backend/assistant_knowledge.md: document the feature, the file, the actions,
  the accuracy tally, and the experiment-brief behavior (SYNC dist copy).

### Frontend changes

- Image viewer: new "Analyze with AI Vision" button (next to Details / Rate /
  Compare). Sends the current image (downscaled data-URL) with a fixed prompt
  ("Analyze this image...") — no typing. One image at a time (viewer-only).
- No gallery batch mode. Comparison pane keeps its existing include-images send.
- (Later, optional) Visual-calibration accuracy panel card — NOT in this build;
  the in-reply accuracy summary ships first.

### Consent & safety invariants (unchanged)

- Attaching an image IS the user's action; the AI never receives images the user
  did not send. No auto-attach of anything.
- Profile/log writes are approval-gated; predictions never self-confirm into rules.
- Money stays read-only; no new spend paths.

## Implementation order

1. Add the 6 criteria to FEEDBACK_CRITERIA (frontend renders them automatically).
2. Create backend/visual_taste.py + bundled template + build_exe.bat --add-data.
3. Snapshot injection of the distilled profile + accuracy block.
4. System-prompt VISUAL ANALYSIS PROTOCOL (auto on image_data) + calibration-loop
   instructions + experiment-brief rule.
5. New actions: update_visual_taste + request_visual_log (assistant.py, main.py,
   agent_loop.py, _extract_actions).
6. Frontend "Analyze with AI Vision" viewer button.
7. assistant_knowledge.md + dist copy sync; verify_built_exe.py markers.
8. Build exe ONCE at the end; commit + push; hand test steps to the user.

## Test plan (user runs in the app)

- Open any gallery image → click "Analyze with AI Vision" → expect a per-criterion
  analysis + predictions + a closing question (no typing needed).
- Send any image-attached chat message with an unrelated question → expect the
  analysis block FIRST, then the answer to the actual question.
- Reply to an analysis with your verdict → expect self-scoring + proposed
  visual-taste/guideline edits awaiting approval.
- Feedback window shows the 6 new criteria.
- Experiment comparison with images attached → AI references its own brief and
  describes what it sees changed before asking for your opinion.

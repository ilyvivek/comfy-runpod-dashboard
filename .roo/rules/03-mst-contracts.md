# MST Contract Registry

<!-- ====================================================================
     THE CONTRACT NOTES LIVE OFF-FILE (2026-10-20, the always-loaded
     context shrink). This file now carries the OPERATING contract; the
     dated notes — the per-contract history that explains WHY each contract
     looks the way it does, and the traps that caused the last three
     incidents — live in:

         .roo/rules/03-mst-contracts-notes.md

     READ THAT FILE BEFORE CHANGING ANYTHING the table below names. The
     note is the regression firewall for that feature; skipping it is how
     a fixed bug comes back.
     ==================================================================== -->

## 0.9 THE CONTRACT NOTES INDEX (read on demand)
- **#137 / #103 / #118 . 2026-10-31** — the reports + Stage 1 + Archive Quiz round (MULTIPLE screenshots per report stored as repeated `Screenshot:` lines; the `Track After Fix: yes` checkbox; the reports-panel text-shadow halo removed; the page rail above the Reports/Mods panels; left/bottom rail tooltips; the panel's slide-in mirrored for a left position; Space = play/pause in Stage 1; the Archive Quiz's own Slides tab). Full note in the notes file.
- **#151 / #152 / #153 / #154 . 2026-10-31** — the OPEN-REPORTS ROUND (the scroll-speed setting; the flat question document; the notes-generation status badge with real percentages + the merged AI Studio phase + live sweep progress; the transcription metrics ledger + the exact whisper percentage). Full note in the notes file.
- **#150 . 2026-10-31** - the provider + real-cost addendum (the header was unreliable: 2/2 successful rows null; the provider now comes from `/generation?id=`, the real charge from `usage.cost`/`total_cost`, the endpoint catalog shape fixed, nested cache-write/reasoning tokens read, `advisor:update-usage` patches the row after the reply). Full note in the notes file.
- **#150 . 2026-10-31 (third pass)** - the ten blind spots: stopped/failed rows patch real tokens+charge (costUnknown instead of a false zero), page-agent + failed vision rows are logged, per-request fee + conservative cache-price fallback, native token basis, actual-vs-modelled reconciliation, archive rotation (no history loss), BYOK badge, resolvedModelId for alias price lookups, retryOf/attempt + 429 counters, upstream latency/finishReason/provider_responses in the drill-down, and the Markdown export split.
- **#150 . 2026-10-30** - the MODELS & AI round (the granular token/cost tracker: per-request tokens, cost with the pricing snapshot, the real serving provider, latency, request type, session/topic and outcome; getUsageDetailed aggregations + JSON/CSV/Markdown export; the budget-aware advisor ranking by EMPIRICAL session cost; the live provider-endpoint recommendation; the standalone Models page merged into Settings Models & AI). Full note in the notes file under 2026-10-30.
- **#108 / #103 / #118 · 2026-10-27** — the AUTO-SLIDE-ADVANCE TRIGGER REDESIGN (the trigger moved to the transcript watcher's radar sweep — the sweeper's dead post-verify hook never fired because the download loops drained `missingAudios` before the verify block read it; the 3 due Stage 1 topics backfilled once via `scripts/backfill-slide-advance.js`) — full note in the notes file under the same date
- **#137 · 2026-10-26** — the PV-procedure + new status tiers (the report status vocabulary grows to SIX: OPEN / PENDING VERIFICATION / FIXED / **Verified Failure** (orange) / TRACKING / **Suspended** (grey); the PV check scans for BOTH positive AND negative evidence and appends proof for a Verified Failure without fixing it; behavior rule §0a.9) — full note in the notes file under the same date
- **#111 / #118 / #137 / #143 / #117 · 2026-10-26** · the OPEN-reports fix round (the module-scope applySidePanelLayout + the guarded boot restore - the Archive Quiz card vanished after a ↻ reload because the boot data-load aborted; `>= 80%` is Good; Tab on the last answer wraps to Submit; the card shows its question number with no "Incorrect" chip; the resume prompt is a single panel) - the full note is in the notes file under the same date
- **#92 / #97 / #108 / #110 / #95 / #111 / #144 / #118 / #137 · 2026-10-26** — the ALL-OPEN-REPORTS round (the reopen-every-tick auto-sweep; the visible-through-setup auto-focus sequence; the Brainstorm + Refine tags; the Create-page white buttons; the annotation-dot color breathe; the auto-slide-advance mapping) — full note in the notes file under the same date
- **#137 / #92 / #123 / #97 · 2026-10-25** — the OPEN-REPORTS batch (the Reports-panel bubbles/in-line edit/filters/TRACKING tier, the all-artifacts-finished sweep gate, the pre-pass detect-and-continue) — the full note is in the notes file.
- **#112 / #130 / #131 . 2026-10-25** - the AI Configuration rework (the homepage model dropdown removed; a configuration bundles the review model + the vision model, each with its own reasoning/temperature/provider/tokens; the profile save + rename + the boot data-load crash fixed) - the full note is in the notes file.
- **#111 / #143 / #144 / #116 / #92 / #149 . 2026-10-25** - the review-fix round (the live action button + the live ✕ score; a map-less/text-only session demands Regenerate; the scorecard renders from the RAW JSON and never shows a fabricated number; THE GROUP-QUALIFIED CONCEPT KEYS — the AI emits `ParentGroup::Concept`, the app validates + falls back, the ledger keys are `exam::group::concept`, the card-✕ keys are qualified, the one-time flat-key migration; the annotation columns → on-slide dots; the concept tabs refresh only the right panel; the browse capture-channel fix + staging toast; the quiz question readability) - the full note is in the notes file.
- **#137 / #116 . 2026-10-24** - the reports-feature + settings-tabs round (the report block Title/Tags/Priority + search/expand/Edit/Delete + the new update/delete IPC; the 7 Settings tabs; the preload-order + Archive-Quiz-last settings) - the full note is in the notes file.
- **#92 / #97 / #111 / #145 / #133 . 2026-10-24** - the reports batch (the Review pre-pass library wait + the always-logged zero; the best-effort coverage load + the slide-map diagnostics; the self-contained-question rule v4.18) - the full note is in the notes file.

Every dated contract note, newest first is NOT guaranteed — they are in file order. Each line names the note; the full text is in the notes file.
- **#111 / #144 / #92 / #117 / #118 · 2026-10-26** — the PASS A round (the exact-qualified slide lookup replaces the scored ladder in the card path + the fence/vision union + the four card buttons + the click-time action button + the combine visibility + the reports-panel scroll) — the full note is in the notes file.
- **#111 / #144 / #92 / #117 / #118 · 2026-10-26** — the PASS C round (the QUALIFIED "Group::Concept" coverage vocabulary — the shared-child audit found 30/51 topics, the 22-topic re-map ran to 51/51 complete; the weakness whole-topic grading; the Edit-Tracking auto-update fields; the normal-title-bar drag; the side-panel position setting; the logo/background folder; the quiz-surface guard) — the full note is in the notes file.
- **#111 / #142 · 2026-10-26** — the PASS B round (the APP-ENFORCED coverage completeness gate: the pure coverage-completeness module, the alias repair pass, the ≤2 best-fit vision rounds in the generator, the loud incomplete notification, the retired residual allowlist, the permanent check script) — the full note is in the notes file.
- **#92 / #97 / #111 / #121 · 2026-10-21** — Contract #92 note (2026-10-21, THE REPORTS BATCH — the sweep waits for the artifact library; the paste is identity-based; one feedback card per concept) — the full note is in the notes file.

- **#103 · 2026-10-20** — Contract #103 note addendum (2026-10-20, THE REPORTS BATCH- **#111 · 2026-10-20** — Contract #111 / #144 / #103 note update (2026-10-20, THE REPORTS BATCH — the structured JSON feedback contract + the concept-level slide map + the concept slide lookup) — the feedback is a JSON object, the cards fill in live, the slide lookup is a ladder, and the `slide-coverage` fence now names the SPECIFIC concept on every row.
 — the Aided review's slide view now looks EXACTLY like St…
- **#103 · 2026-10-19** — Contract #103 note addendum (2026-10-19, COVERAGE BATCH 2 — the NEXT 5 converted topics' `slide-coverage` fences re-…
- **#103 · 2026-10-19** — Contract #103 note addendum (2026-10-19, COVERAGE BATCH 1 — the first 5 converted topics' `slide-coverage` fences re…
- **#103 · 2026-10-19** — Contract #103 note addendum (2026-10-19, COVERAGE BATCH 1 — the first 5 converted topics' `slide-coverage` fences re…
- **#103 · 2026-10-18** — Contract #103 note update (2026-10-18 — THE STAGE-1 LAYOUT RESTRUCTURE + THE CONCEPT-TAB SCROLL FIX; the user's two …
- **#145 · 2026-10-18** — Contract #145 note addendum (2026-10-18 — the concept-tab slide renderer fix, found by the user's retest of the Show…
- **#145 · 2026-10-18** — Contract #145 — 2026-10-18: THE "NOW" SECTION BATCH
- **#144 · 2026-10-17** — Contract #144 — 2026-10-17: THE FEEDBACK-CARD CONTROLS + THE SLIDE-DISPLAY REWORK + THE PER-SLIDE COVERAGE INDEX + T…
- **#142 · 2026-10-17** — Contract #142 note update (2026-10-17, THE PER-CONCEPT SECTIONS QUIZ ROUND — user-approved: "it should send all of t…
- **#143 · 2026-10-17** — Contract #143 — 2026-10-17: THE FEEDBACK SCORECARD + CONCEPT CARDS (user-approved; plan: `plans/2026-10-17_feedback-…
- **#143 · 2026-10-17** — Contract #143 note update (2026-10-17, the preload-staleness fix — the user`s first real run after the feature shipp…
- **#141 · 2026-10-15** — Contract #141 — 2026-10-15: THE "NOW" SECTION BATCH (7 items, user-approved in chat; the weakness-annotation behavio…
- **#140 · 2026-10-14** — Contract #140 — 2026-10-14: SEND-TIMEOUT PARKING + RESUMABLE GENERATION JOBS + THE SHIMMER FALSE-FAILURE FIX (user-a…
- **#139 · 2026-10-14** — Contract #139 — 2026-10-14: THE "NOW" SECTION BATCH (10 items, user-approved in chat).** (1) **NO-OP OPENS STOP SAVI…
- **#138 · 2026-10-13** — Contract #138 note update (2026-10-13, THE FIRST REAL RUN — THE REGENERATION DELETED THE OLD LECTURE AND DOWNLOADED …
- **#138 · 2026-10-13** — Contract #138 — 2026-10-13: "REGENERATE AI LECTURE" + THE NEURO EXAM
- **#138 · 2026-10-13** — Contract #138 — 2026-10-13: "REGENERATE AI LECTURE" + THE NEURO EXAM / NEUROLOGY LESION LOCALIZATION MIX-UP (user re…
- **#116 · 2026-10-12** — Contract #116 note update (2026-10-12, THE QUIZ PRELOAD WAS CLEARED BY THE TOPIC PRUNE SCAN — user-reported, user-ap…
- **#137 · 2026-10-21** — Contract #137 note update (2026-10-21, THE REPORT STATUS TIERS) — OPEN → PENDING VERIFICATION → FIXED, and the app colours the tag red / yellow / green.
- **#137 · 2026-10-11** — Contract #137 — 2026-10-11: THE MODS-TO-MAKE EDITOR + THE REPORT PANEL (user-approved; user mandate 2026-10-11).** T…
- **#135 · 2026-10-10** — Contract #135 note update (2026-10-10, the notes-hidden + reusable Generating screen round, user request).** Three c…
- **#135 · 2026-10-10** — Contract #135 note update (2026-10-10, the invisible-resume-prompt fix + the scroll-together rows + Clear Progress, …
- **#136 · 2026-10-10** — Contract #136 — 2026-10-10: THE "NOW" SECTION BATCH (user-approved; plan: `plans/2026-10-10_now-section-batch.md`).*…
- **#135 · 2026-10-10** — Contract #135 note update (2026-10-10, the Clear-Annotations + Aided single-panel round, user request).** Three chan…
- **#135 · 2026-10-09** — Contract #135 note update (2026-10-09, the favorites + card-style + beside-the-slides + card-menu round, user reques…
- **#135 · 2026-10-09** — Contract #135 — ANNOTATIONS: SLIDE-CENTERED AI STUDY (2026-10-09, user-approved; plan: `plans/2026-10-09_annotations…
- **#111 · 2026-10-09** — Contract #111 note update (2026-10-09 round 4 — THE COVERAGE FAILURE + THE VISUAL/SPATIAL FORMAT + WIDER PANELS, use…
- **#111 · 2026-10-09** — Contract #111 note update (2026-10-09 round 3 — THE CHIPS REMOVED + THE BULLET-DISCIPLINE RULE, user request).** The…
- **#111 · 2026-10-09** — Contract #111 note update (2026-10-09 round 2 — THE CHEAT-SHEET FIX ROUND: four defects from the user's FIRST REAL R…
- **#111 · 2026-10-09** — Contract #111 note update (2026-10-09 — THE CHEAT-SHEET TABS + CARD GRID, user-approved; plan: `plans/2026-10-09_aid…
- **#134 · 2026-10-08** — Contract #134 note update (2026-10-08 round 2 — THE STAGE 1 GLASS BESIDE THE NOTES PANEL, user report after LOOKING …
- **#134 · 2026-10-08** — Contract #134 — ONE ACTIVE TOPIC SURFACE + STAGE 1 SLIDE/PANEL SIZING + AI SUMMARY READABILITY + LOG QUALITY (2026-1…
- **#133 · 2026-10-07** — Contract #133 — QUESTION CLARITY: THE AI'S QUESTIONS MUST BE UNAMBIGUOUS (2026-10-07, user-approved).** The user rep…
- **#132 · 2026-10-07** — Contract #132 — THE AI SUMMARY RENDERS AS A WALL OF TEXT (2026-10-07, user report; user-approved).** The Aided Revie…
- **#128 · 2026-10-06** — Contract #128 â€” MICROSOFT TO DO INTEGRATION (2026-10-06, user-approved; plan: `plans/2026-10-06_ms-todo-integratio…
- **#129 · 2026-10-07** — Contract #129 — 2026-10-07: THE RECOVERY SCRIPT CAN NEVER OVERWRITE NOTES + THE DOCX-ARCHIVE CONSISTENCY + THE AUTO-…
- **#125 · 2026-10-05** — Contract #125 + #126 round 2 (2026-10-05) â€” WHAT THE SCREENSHOTS CAUGHT.** The first pass of the My Notes feature …
- **#125 · 2026-10-05** — Contract #125 + #126 (2026-10-05, user-approved) â€” THE STUDENT'S OWN NOTES, and a top-pill drag that behaves like …
- **#119 · 2026-10-04** — Contract #119 note update (2026-10-04, round 4 â€” THE ELECTRIC PULSE REBUILT, and two real bugs found while doing i…
- **#123 · 2026-10-04** — Contract #123 â€” THE SWEEP IS A SINGLE RECONNAISSANCE PASS, NOT A WATCHDOG (2026-10-04, user-approved redesign).** …
- **#122 · 2026-10-04** — Contract #122 â€” WAIT FOR PROOF, NEVER FOR A STOPWATCH (2026-10-04, user-approved: "get back to studying").** The u…
- **#121 · 2026-10-03** — Contract #121 â€” WEBPAGE INTERACTION RECORDING TOOL (2026-10-03, user-approved; DEV TOOL, NOT PART OF THE APP).** G…
- **#120 · 2026-10-03** — Contract #120 note update (2026-10-03, round 5 â€” FIRST WORKING END-TO-END RUN + the harness asked for Send too ear…
- **#120 · 2026-10-03** — Contract #120 note update (2026-10-03, round 4 â€” WHY THE AGENT WAS SLOW + WHY IT CLICKED "CODE AND CHAT", and thre…
- **#120 · 2026-10-02** — Contract #120 note update (2026-10-02, round 3 â€” the FIRST REAL JOB, the kill-switch, and a false-success bug the …
- **#120 · 2026-10-03** — Contract #120 note update (2026-10-03, the Test1 GNB-handoff crash â€” THE ENTIRE NOTES PIPELINE HAD BEEN DEAD):** t…
- **#123 · 2026-10-04** — Contract #123 note update (2026-10-04, round 2 â€” A SCOPE BUG STRANDED EVERY AUDIO, and a wait that LIED about why)…
- **#121 · 2026-10-03** — Contract #121 note update (2026-10-03, round 2 â€” ONE RECORDING PER JOURNEY + per-group drafts + the clipboard-slot…
- **#121 · 2026-10-03** — Contract #121 note update (2026-10-03, round 3 â€” WHAT THE RECORDINGS ACTUALLY PROVED, and the three real breakages…
- **#121 · 2026-10-04** — Contract #121 note update (2026-10-04, round 4 â€” THE DUPLICATED LOOKUP: four copies of one button, three of them d…
- **#121 · 2026-10-04** — Contract #121 note update (2026-10-04, round 5 â€” EVERYTHING VERIFIED LIVE; the pipeline is whole again):** after t…
- **#99 · 2026-10-06** — Contract #99 note update (2026-10-06, user report — the marker is not always at the END):** AI Studio sometimes appe…
- **#103 · 2026-10-06** — Contract #103 note update (2026-10-06, user-approved key bindings + the notes-panel focus fix):** the Stage 1 keyboa…
- **#116 · 2026-09-19** — Contract #116 note update (2026-09-19, round 2 â€” parallel preloads + mid-preload click + queue abort + progress + …
- **#111 · 2026-09-18** — Contract #111 note (2026-09-18, Phase A render-path fix + Stop/Retry in the thoughts panel):** Phase A NOW builds th…
- **#110 · 2026-09-17** — Contract #110 note (2026-09-17, auto-hide reveal zone):** the window-controls pill is hidden by default (`wc-hidden`…
- **#110 · 2026-09-18** — Contract #110 note update (2026-09-18, MANUAL DRAG + one-click close + no error popup â€” all user-approved):** (1) …
- **#110 · 2026-09-18** — Contract #110 note update (2026-09-18, round 2 â€” drag flicker fix + menu border + separator centering â€” all user…
- **#103 · 2026-09-18** — Contract #103 note update (2026-09-18, Stage 1 progress auto-save + default audio speed â€” all user-approved):** (1…
- **#111 · 2026-09-18** — Contract #111 note update (2026-09-18, Copy button + auto-expand setting â€” all user-approved):** (1) **Copy button…
- **#111 · 2026-09-18** — Contract #111 note update (2026-09-18, round 2 â€” auto-expand live setting + Copy "Copied!" feedback + direct toggl…
- **#67 · 2026-09-18** — Contract #67 note update (2026-09-18, tag colors â€” user request):** the **Overdue** tag (`Overdue Â· MM/DD/YYYY`) …
- **#98 · 2026-09-17** — Contract #98 note (2026-09-17, post-queue client re-lookup):** the
- **#98 · 2026-09-17** — Contract #98/#99 note (2026-09-17, tab-focus â€” the Test1-3 run):** the
- **#111 · 2026-09-18** — Contract #111 note update (2026-09-18, Model Thoughts toggle moved into the LOADING AREA + heart-pulse SVG render fi…
- **#111 · 2026-09-18** — Contract #111 note update (2026-09-18, AUTO-HIDE on content start + the streaming freeze fix):** the user reported t…
- **#111 · 2026-09-18** — Contract #111 note update (2026-09-18, THE REAL FREEZE ROOT CAUSE â€” the markdown renderer infinite loop):** the th…
- **#111 · 2026-09-18** — Contract #111 note update (2026-09-18, Phase D single panel + streaming ops + today's date + session-log sync + stal…
- **#111 · 2026-09-18** — Contract #111 note update (2026-09-18, round 5 - inline heart-pulse SVG + shared Exit button + slide-fit panel sizin…
- **#111 · 2026-09-19** — Contract #111 note update (2026-09-19, OpenRouter instructions v2.4 â€” session-type progression + always-tomorrow +…
- **#111 · 2026-09-19** — Contract #111 note update (2026-09-19, OpenRouter instructions v2.5 â€” positive-only rewrites + first-line verifica…
- **#111 · 2026-09-19** — Contract #111 note update (2026-09-19, OpenRouter instructions v2.6 â€” Unaided + Weakness-Focused branches added):*…
- **#111 · 2026-09-19** — Contract #111 note update (2026-09-19, OpenRouter instructions v2.7 â€” genericized trigger + Unaided count referenc…
- **#117 · 2026-09-19** — Contract #117 â€” HOME SCREEN THREE-PANEL LAYOUT (2026-09-19, user-approved):** the single topics panel is SPLIT int…
- **#117 · 2026-09-19** — Contract #117 note update (2026-09-19, round 3 follow-up â€” the popup's CSS selectors are STANDALONE):** the card â…
- **#117 · 2026-09-19** — Contract #117 note update (2026-09-19, round 4 â€” one-column menu + equal corner radii, user request):** (1) **The …
- **#117 · 2026-09-19** — Contract #117 note update (2026-09-19, round 5 â€” more transparent + less blur, user request):** the card â‹¯ popup…
- **#118 · 2026-09-19** — Contract #118 â€” ARCHIVE REVIEW QUIZ (2026-09-19, user-approved):** a GLOBAL daily quiz over the next exam's ARCHIV…
- **#118 / #142 / #143 · 2026-10-26** — Contract #118 note update (2026-10-26, THE LEDGER-SYNC ROUND — the quiz-path seed-call bug fixed; the one-time additive ledger sync (all 51 Sum 3 topics seeded, 0 "Uncategorized", full status + last-review coverage); the zero-uncategorized rule (children -> their `## ` parent; flat names -> same-named group else "Topic Overview"; review-derived -> "Topic Overview"; the commit fallbacks); the quiz order now sorts the Needs-Work AND due buckets by LEAST-RECENTLY-TESTED first (the 10-09 archived topics — Intro to DSM5, Normal Cycle, Renal Correlates — now lead the quiz)) - the full note is in the notes file.
- **#120 · 2026-10-02** — Contract #120 â€” AI PAGE AGENT (2026-10-02, user-approved; PHASES 1-3 IMPLEMENTED, FLOW MIGRATION PENDING):** the h…
- **#120 · 2026-10-02** — Contract #120 note update (2026-10-02, PHASES 4-9 IMPLEMENTED Ã¢â‚¬â€ shadow trigger + agent-owned flow layer + not…
- **#120 · 2026-10-02** — Contract #120 note update (2026-10-02, DEFAULT-ON + kill-switch + full pipeline migration):** the agent is now the D…
- **#120 · 2026-10-03** — Contract #120 note update (2026-10-03, PHASES 2-4 â€” THE SCRIPT STORE + REPLAY RUNNER, the deterministic executor):…
- **#120 · 2026-10-03** — Contract #120 note update (2026-10-03, PHASES 2-4 fix round 1 â€” THREE defects the first end-to-end real-run expose…

### READ BEFORE TOUCHING (the trigger table)

If your task changes any of these, read the matching note FIRST:

| You are about to change… | Read this note (in `.roo/rules/03-mst-contracts-notes.md`) |
|---|---|
| the artifact AUTO-SWEEP (the 5-minute reopen loop, the disk-based completion, the give-up notice) | the 2026-10-26 note (#92 / #123 / #43 — the auto-sweep round) + the 2026-10-25 note (the all-artifacts-finished gate + the pre-pass detect-and-continue) |
| the SLIDE-ADVANCE mapping (whisper word timestamps, the "Slide N" boundaries, slide-advance.json, the Stage 1 Auto chip, the audio-time alignment, the no-backfill rule) | the 2026-10-26 note (#108 / #103 / #118 — the auto-slide-advance round) + **the 2026-10-27 note (#108/#103/#118 — the TRIGGER REDESIGN: the trigger MOVED to the transcript watcher's radar sweep; the sweeper's dead post-verify hook removed; the 3 due Stage 1 topics backfilled once via `scripts/backfill-slide-advance.js`)** |
| the Aided review's slides, annotations or panel layout | the 2026-10-20 note (#103) — the Stage-1-style slide view + the deck-owner id |
| the concept tabs / "Show Slide for this Concept" / the slide-coverage fences | the 2026-10-18 notes (#145, #103) + the 2026-10-19 coverage notes |
| Stage 1 (the viewer, the glass, the gallery, the keys) | the 2026-10-18 note (#103, the #stage1-area restructure) + the 2026-10-08 notes (#134) + the 2026-10-31 note (#155 - the checkpoint dock, the closing quiz, the weakness pass) + the 2026-11-01 amendment (#103/#144/#155/#156 - the Stage 1 appearance round: glass hugs the slide, gallery + annotation columns + line hidden, questions panel beside the slide, closing quiz shows the slides) |
| the Stage 1 checkpoint dock / question pack / closing quiz / Stage 1 weakness write | contract #155 + the 2026-10-31 note (#155) in `03-mst-contracts-notes.md` + the 2026-11-01 note (#155 amendment — the pack in the tracking doc, the cheap size/mtime signature, the read-only viewer) |
| the feedback cards, the scorecard, the /updateSRS packaging | the 2026-10-17 notes (#144, #143, #142) |
| the Archive Review Quiz, the quiz concept selection, the concept-mastery ledger (the sync, the zero-uncategorized mapping) | the 2026-09-19 note (#118) + the 2026-10-26 note (#118 / #142 / #143 — the ledger-sync round) + the 2026-10-31 note (#118 — the quiz's own Slides tab) |
| the notifications (bell, pulse, styles, history) | the 2026-09-19 + 2026-09-20 notes (#119) |
| the page agent, the script store, the replay runner | the 2026-10-02 + 2026-10-03 notes (#120) |
| the recording tool / the page automation waits | the 2026-10-03 + 2026-10-04 notes (#121, #122) |
| the artifact sweep (download, dedup, cleanup) | the 2026-09-04 + 2026-09-12 notes (#92, #123) + the 2026-10-23 note (the Review → Proceed pre-pass) + the 2026-10-25 note (the all-artifacts-finished download gate + the pre-pass detect-and-continue) |
| the AI Studio extraction / the doublecheck marker | the 2026-09-09 + 2026-10-06 notes (#99, #87) |
| the tracker doc format / the fences (srs, notes, user-notes, slide-coverage) | Section 6 below (the format itself) + the #125 note |
| the models, the advisor, the watchlist | the 2026-10-07 note (#130) + the 2026-10-30 note (#150 - the granular usage tracker, the budget-aware advisor, the provider endpoints, the Models & AI tab) |
| the Usage & Expenses panel / the granular usage log (`advisor:log-usage`, `advisor:update-usage`, `getUsageDetailed`, `exportUsage`) / the provider resolution (`/generation`) / the budget config (`advisorBudget`) / the vision usage rows | the 2026-10-30 note (#150) + the 2026-10-31 provider/real-cost addendum in `03-mst-contracts-notes.md` |
| the Reports panel / the report block format (Title, Tags, Priority, search, expand, Edit, Delete, in-line edit, filters, the TRACKING status tier) | the 2026-10-24 note (#137 in the notes file) + the 2026-10-25 note (#137 addendum — the bubbles + in-line edit + TRACKING tier in the notes file) + the 2026-10-26 note (#137 — the Verified Failure + Suspended tiers and the both-ways PV procedure) + the 2026-10-31 note (#137 — multiple screenshots + the Track After Fix field) |
| Microsoft To Do | the 2026-10-06 note (#128) |
| Combine Weakness Reviews | §8.3 below (the combined behaviour) + the 2026-10-21 note (#92 / #97 / #111 / #121) + the 2026-10-22 lessons in `01-mst-behavior-lessons.md` |
| the GNB queues (paste, /create_lecture, the WS-aware reconnect) | §8.6 below (the GNB WS-drop recovery) + the 2026-10-23 lesson in `02-mst-architecture-lessons.md` |
| the tutor chat (the Chat page, the tools, the AI-controlled fetches) | §8.4 below (#148) + the 2026-10-22 lessons in `01-mst-behavior-lessons.md` (the chat round) |
| the school-portal browse (D2L / Panopto, the staged files) | §8.4 below (#149) + the #149 note (2026-10-22) in `03-mst-contracts-notes.md` |
| the slide OCR / the Slides-tab search / alias matching / canonical coverage | §8.5 below (the OCR round) + the 2026-10-22 lessons in `01-mst-behavior-lessons.md` |
| the topic-card generation status badge / progress bar / whisper percentage / sweep progress / AI Studio merged phase | contract #152 + the 2026-10-31 note in `03-mst-contracts-notes.md` |
| the transcription ledger / whisper worker / transcription timing / progress estimation | contract #151 + the 2026-10-31 note in `03-mst-contracts-notes.md` |
| the scroll speed / wheel damping | contract #153 + the 2026-10-31 note in `03-mst-contracts-notes.md` |
| the question/answer rendering surfaces | contract #154 + the 2026-10-31 note in `03-mst-contracts-notes.md` |
| the Home page / the home layouts / the Today (Microsoft web) or Studio panels / the clear glass recipe / the startup animation / the Microsoft web windows | contract #156 + the 2026-10-31 note (#156) in `03-mst-contracts-notes.md` |
| the review feedback cards / the scorecard / the action bar | the 2026-10-21 note (#92 / #97 / #111 / #121) + the 2026-10-17 notes (#144, #143, #142) |
| the qualified slide-coverage data (the generator, the completeness check, the repair script) + the exact slide lookup + the coverage union | the 2026-10-26 note (#111/#144/#92 — the PASS C round) in the notes file |
| the Edit Tracking form's deterministic auto-update, the weakness whole-topic scoring, the top-pill drag, the side-panel setting, the logo/background folder, the quiz preload surface guard | the 2026-10-26 note (#111/#144/#92/#117/#118 — the PASS C round) in the notes file |
| the tracking derivation (Mark as Complete, the /updateSRS retirement, the app-owned topic fields), the mapped/assumption grading, per-aspect resolution, the Review-2 feedback contract (mapped/constraints/excluded) | the 2026-10-24 note (#118 / #116 / #142 / #143 / #144 / #52 — the app-derived tracking + group quiz round) + §8.7 (the tested-only scoring, the token-overlap re-open, the resolveExam guard, the end-state tracking form) |

**Maintenance rule (2026-10-23):** when a task adds a feature, it MUST add or
update that feature's READ-BEFORE-TOUCHING row in THIS table in the SAME
commit — a table that does not name the new feature is why the 2026-10-22
round shipped regressions (combined feedback, Regenerate Questions) with no
note to read. A task that adds a feature and leaves this table stale is
incomplete.

If a note is NOT in the index but the feature has history, grep the notes
file (`rg "<keyword>" .roo/rules/03-mst-contracts-notes.md`) — it holds every
note ever written.























































> **Tier 0 â€” READ THIS FILE BEFORE ANY ANALYSIS.**
> Auto-loaded by Roo Code AND by Kilo Code at the start of every session (Kilo loads this exact file through the `instructions` array in `.kilo/kilo.jsonc`). The next AI MUST read
> this file before opening any other file. Update this file in the SAME task
> as any code change that adds, removes, or renames a contract listed below.
> A contract change without a registry update is an incomplete task.
>
> **Source of truth:** THE CODE. If a contract entry below disagrees with
> the actual code found in a search, the CODE WINS. Fix the entry in the
> same edit and mention the correction in your response.
>
> **What this file replaces:** the old `.roo/rules/02-behavior-spec.md` (B-XX
> entries) and `.roo/rules/03-frozen-behaviors.md` (FB-XX entries). Those
> files were a postmortem log, not a contract. The old project shipped 100+
> fix commits in 2 weeks; the behavior spec was updated in the same commits
> and therefore did not prevent regressions. THIS file is the regression
> firewall, but it works only if every code change updates it in the same
> commit.

---





## 0. The contract-update rule

When the AI adds, removes, or renames any of the following:

- An IPC channel
- A renderer bridge method (anything under `window.mst.*`)
- A module-level singleton (`chromeProc`, `denialSeen`, `verifiedClean`, `aiStudioClient`, `gnbClient`, etc.)
- A log scope name (the `[Scope]` part of `[MST hh:mm:ss.ms]: [Scope] message`)
- A hidden-window partition (`persist:mst`, `persist:panopto`)
- A v3 doc section format
- A per-job isolation field (`jobId`, `topicName`)
- A behavior the user has approved (B-XX entries that the user explicitly wants locked)

the AI MUST:

1. Update this file in the SAME commit.
2. Bump the line numbers if they change.
3. Reference the commit hash in the entry's `Updated:` line.

---

## 1. IPC channels (renderer â†” main)

All IPC channels go through `electron/preload.js`. The `ALLOWED_INVOKE` set in
that file is the security boundary. Every channel below is registered there
OR will be registered there in the same commit as the code change.

### 1.1 Files + Settings (existing, kept)

| Channel | Preload method | Calls into main | Returns |
|---|---|---|---|
| `app:get-info` | `window.mst.app.getInfo()` | inline | `{ name, version, userDataDir, courseFilesRoot, backgroundImagesDir }` — **UPDATED 2026-10-26 (report 14:27):** gains `backgroundImagesDir` (Documents/MST/Background_Images) so the background picker opens in the user's own images folder. |
| `app:get-log-path` | `window.mst.app.getLogPath()` | inline | string (the mst-app.log path) |
| `app:clear-logs` (2026-09-18) | `window.mst.app.clearLogs()` | inline â€” truncates ALL of the app's log files: `mst-app.log` (APP_LOG_FILE), `startup-error.log` (STARTUP_ERROR_LOG), and the pre-ready temp fallback (`mst-startup-error.log` in the OS temp dir). The files are emptied (not deleted) so the app keeps appending | `{ cleared: number }` |
| `app:show-item-in-folder` | `window.mst.app.revealInFolder(p)` | `shell.openPath` or equivalent | void |
| `app:read-image-data-url` | `window.mst.app.readImageDataUrl(p)` | fs.readFileSync + toDataURL | base64 data URL |
| `app:log` (send) | `window.mst.log(level, msg)` | writes to mst-app.log + console | void |
| `dialog:pick-folder` | `window.mst.dialog.pickFolder()` | `dialog.showOpenDialog` | path or null |
| `dialog:pick-files` | `window.mst.dialog.pickFiles(opts)` | `dialog.showOpenDialog` — **UPDATED 2026-10-26 (report 14:27):** honors `opts.defaultPath` (the background picker sends the Background_Images folder; the Add Topic picker sends none and keeps the OS default) | string[] or null |
| `transcript:get-status` | `window.mst.transcript.getStatus()` | `transcriptWatcher.getStatus()` | `{ watching, watchRoot, model, processingCount }` |
| `transcript:start` | `window.mst.transcript.start()` | `transcriptWatcher.start()` | void |
| `transcript:stop` | `window.mst.transcript.stop()` | `transcriptWatcher.stop()` | void |
| `transcript:set-watch-root` | `window.mst.transcript.setWatchRoot(dir)` | `transcriptWatcher.setWatchRoot(dir)` | void |
| `transcript:set-model` | `window.mst.transcript.setModel(m)` | `transcriptWatcher.setModel(m)` | void |
| `transcript:check-bins` | `window.mst.transcript.checkBins()` | inline (checks ffmpeg + python + openai-whisper) | `{ ffmpeg, python, whisper }` |
| `notif:get-status` | `window.mst.notifications.getStatus()` | `notificationPoller.getStatus()` | `{ enabled, watchRoot, activeJobCount }` |
| `notif:enable` / `notif:disable` | `window.mst.notifications.enable()/disable()` | `notificationPoller.enable()/disable()` | void |
| `notif:listen` (send) | `window.mst.notifications.listen()` | registers mainâ†’renderer channel | void |
| `notif:event` (receive) | `window.mst.notifications.onEvent(cb)` | from main when a new file is detected | `{ kind, text, jobId?, topicName?, lectureFolder?, fileName? }` |
| `notify:listen-os` (2026-09-19) | `window.mst.notify.listenOs()` | registers the OS-notification push channel (the listener worker captures Windows notifications from OTHER apps â€” fullscreen suppresses the native toasts) | boolean |
| `notify:os-event` (receive, 2026-09-19) | `window.mst.notify.onOsEvent(cb)` | from main when the listener worker captured a Windows notification from another app | `{ kind: 'os', app, title, body, time, id, injected }` |
| `notify:show-native` (2026-09-19) | `window.mst.notify.showNative(payload)` | asks main to fire a NATIVE Windows toast â€” the service only fires it when the window is HIDDEN (the in-app toast covers the visible case); clicking the native toast brings the app to the front | boolean (whether a native toast was shown) |
| `notify:test-inject` (2026-09-19, TEST-ONLY) | `window.mst.notify.testInject(payload)` | injects a synthetic OS notification through the SAME pipeline as a real captured one (registered ONLY when the test CDP marker is present â€” production never exposes it) | boolean |
| `notify:get-history` (2026-09-19) | `window.mst.notify.getHistory()` | the persistent notification history (newest first) from `notifications.json` | `Notification[]` |
| `notify:add-history` (2026-09-19) | `window.mst.notify.addHistory(entry)` | appends ONE notification to the persistent history (capped at 200) | boolean |
| `notify:mark-read` (2026-09-19) | `window.mst.notify.markRead()` | marks every history entry read (the unread count survives restarts) | number (changed) |
| `notify:clear-history` (2026-09-19) | `window.mst.notify.clearHistory()` | empties the persistent history | number (removed) |
| `openrouter:get-status` / `set-key` / `clear-key` / `list-models` / `chat` / `abort` / `structured-json` / `get-instructions` | `window.mst.openRouter.*` | `openRouterService.*` | varies |
| `openrouter:stream:<ts>` (receive) | `window.mst.openRouter.onStream(channel, cb)` | from main during streaming | `{ type: 'reasoning'|'content'|'done'|'error', text?, error? }` |
| `data:get-settings` / `data:set-settings` | `window.mst.data.getSettings()/setSettings(patch)` | `sqlite.getSettings()/setSettings(patch)` | `{ ...settings }` |
| `data:get-all-threads` / `data:get-thread` / `data:append-thread` / `data:set-thread` / `data:clear-thread` | `window.mst.data.*` | `sqlite.*` | varies |
| `data:get-favorites` / `data:add-favorite` / `data:remove-favorite` | `window.mst.data.*` | `sqlite.*` | varies |
| `aiStudio:open` | `window.mst.aiStudio.open(payload)` | `chromeAiStudio.openTab()` | void |
| `gnb:open` | `window.mst.gnb.open(payload)` | `chromeAiStudio.openGnbTab()` | void |
| `gnb:inject-source` / `gnb:delete-topic-sources` / `gnb:trigger-artifact` | `window.mst.gnb.*` | `gnbTab.*` | varies |
| `panopto:open` | `window.mst.panopto.open(opts)` | `panoptoWindow.createPanoptoWindow()` | void |
| `gen:create-job` (2026-09-09: `gen:list-jobs` / `gen:get-job` / `gen:cancel-job` REMOVED â€” the renderer never called them; jobs are in-memory only) | `window.mst.generator.createJob(input)` | `notesGenerator.createJob(input)` | the created job |
| `gen:list-jobs` (2026-10-31, contract #152) | `window.mst.generator.listJobs()` | `notesGenerator.getJobsSnapshot()` + `artifactSweeper.getStatus().progress` | `{ ok, jobs, sweeper }` — the renderer's boot/hydration read |
| `gen:jobs-changed` (receive, 2026-10-31, contract #152) | `window.mst.generator.onJobsChanged(cb)` | pushed on EVERY job status change, on the throttled progress ticks, and on the artifact sweep's progress | `{ reason, activeJobs, jobs, sweeper? }` |
| `transcript:get-metrics` (2026-10-31, contract #151) | `window.mst.transcript.getMetrics()` | `transcriptionMetrics.list(500)` — the local transcription ledger | `{ ok, rows }` |
| `transcript:export-metrics` (2026-10-31, contract #151) | `window.mst.transcript.exportMetrics()` | `transcriptionMetrics.exportCsv()` | `{ ok, filename, content }` |
| `artifacts:run-sweep` (2026-09-08) | `window.mst.artifacts.runSweep()` | `artifactSweeper.runSweep()` | `{ ok, checked, missing, downloaded, failed, examName? }` |
| `artifacts:regenerate-lecture` (2026-10-13, contract #138) | `window.mst.artifacts.regenerateLecture({ topic })` | main.js handler (guards: no concurrent regeneration, no active notes jobs, no sweep in progress) → `chromeSvc.regenerateAiLecture({ topicName, notesText, numLectures, jobId })` (Chrome + GNB prep → QUEUE 1 paste notes → QUEUE 2 send /create_lecture → shimmer verify) → rename existing AI Lecture files to " Old" → `sweeper.downloadMissingForTopic(topic)` → delete the " Old" files ONLY after the new files are verified on disk | `{ ok, reason?, renamed, deleted, audio, slides, expectedSlides }` |
| `artifacts:regenerate-notes-lecture` (2026-10-27, contract #138 addendum — the FULL notes pipeline in one click) | `window.mst.artifacts.regenerateNotesLecture({ topic })` | main.js handler (the SAME guards, sharing `regenerateInProgress` with the lecture-only flow) → build the AI Studio upload set from the topic's lecture folder (contract #23: everything EXCEPT `_archive`/`.Archive`/`Originals`/`AI Lecture` folders + doc/pptx originals) → `chromeSvc.runWorkflow({ ..., skipGnbHandoff: true })` — the AI Studio NOTES leg ONLY (user presses Send, contract #87), NO GNB handoff — → replace the tracker doc's notes fence via `fileOrganizer.writeTopicSection` with a CLEAN reconstructed srs (tracking state preserved verbatim; the old notes are replaced ONLY after the new notes exist, the user's explicit ordering) → THEN the GNB artifact leg: `chromeSvc.regenerateAiLecture({ topicName, notesText: <new notes>, numLectures, jobId })` (paste NEW notes → /create_lecture → shimmer) → rename old files to " Old" → `sweeper.downloadMissingForTopic(topic)` → delete the " Old" files ONLY after the new files are verified (>=1 audio + >=1 slide + >= the expected count — never a vacuous complete, the #138 data-loss ordering) | `{ ok, reason?, notesReplaced?, notesChars?, renamed?, deleted?, audio?, slides?, expectedSlides? }` |
| `stage1:get-lecture-files` (2026-09-10; **UPDATED 2026-10-26 — AUTO-SLIDE ADVANCE**) | `window.mst.stage1.getLectureFiles({ topic })` | inline (locates the topic's AI Lecture audio + slide PDFs on disk) + `services.slideAdvance.getForTopic` for the boundary mapping | `{ ready, audio, slides, slideMeta, folder, topicName, autoAdvance }` — **2026-11-01: `slideMeta` = `[{ path, size, mtimeMs }]` (one cheap stat per deck) so the Stage 1 pack freshness check never parses a PDF** — `autoAdvance` = the cached per-audio slide-boundary mapping `{ perAudio: [{ audioName, boundaries: [{slide, startSec, confidence}] }] }` or null (a mapping only exists for lectures generated AFTER the auto-slide-advance feature — no backfill) |
| `stage1:scan` (2026-11-01 - the boot-perf root-cause fix) | `window.mst.stage1.scan(topics)` | main.js handler - ONE batched Stage 1 freshness scan for the WHOLE topic list (directory reads + file stats only; never a PDF parse, never a tracker-doc read). Replaces the per-topic `get-lecture-files` loop + the per-topic doc read at boot | `{ ok, results: [{ name, ready, slides, slideMeta, audios }] }` |
| `stage1:get-instructions` (2026-10-31, contract #155) | `window.mst.stage1.getInstructions()` | main.js handler - reads `AI_Instructions/Stage1_Questions.md` (the generation + grading prompt contracts) | `{ ok, content }` |
| `stage1:get-questions` (2026-10-31; **UPDATED 2026-11-01 — the pack lives in the tracking doc**) | `window.mst.stage1.getQuestions(topic)` | main.js handler → `fileOrganizer.getStage1Questions({ docPath, topicName })` — reads the topic's ```stage1-questions``` fence (or null) | `{ ok, pack }` |
| `stage1:save-questions` (2026-10-31; **UPDATED 2026-11-01 — the pack lives in the tracking doc**) | `window.mst.stage1.saveQuestions(topic, pack)` | main.js handler → `fileOrganizer.writeStage1Questions({ docPath, topicName, pack })` — writes the topic's ```stage1-questions``` fence (never bumps lastUpdated) | `{ ok, reason? }` |
| `files:read-file-bytes` (2026-09-10) | `window.mst.files.readFileBytes(filePath)` | inline (reads a file's raw bytes for PDF.js; path validated inside Course_Files) | `Uint8Array` or null |
| `slides:get-text` (2026-10-22) | `window.mst.slides.getText({ topicId, pdfPaths })` | `slideOcr.ensure(topicId, pdfPaths)` — runs the Python OCR worker (PyMuPDF render + the installed Tesseract CLI) ONCE per topic + deck set, caches the per-page text in `slide-text.json` (keyed by topicId + the PDFs' size/mtime), and returns it for the Slides tab search | `{ ok, pages: [{ path, page, text }] }` |
| `aided:get-session` (2026-09-18; **UPDATED 2026-09-19**) | `window.mst.aided.getSession(topicId)` | `sqlite.getAidedReviewSession(topicId)` â€” the permanent per-topic REVIEW session store (Aided / Unaided / Weakness-Focused â€” the session carries a `type` field so Resume runs the right flow) | the saved session object or null |
| `aided:save-session` (2026-09-18; **UPDATED 2026-09-19**) | `window.mst.aided.saveSession(session)` | `sqlite.saveAidedReviewSession(session)` â€” upserts the in-progress review (type, phase, summary, questions, answers, feedback, messages, model) | boolean |
| `aided:clear-session` (2026-09-18) | `window.mst.aided.clearSession(topicId)` | `sqlite.clearAidedReviewSession(topicId)` â€” deletes the session (called after Phase D Save) | boolean |
| `stage1:get-session` (2026-09-18) | `window.mst.stage1.getSession(topicId)` | `sqlite.getStage1Session(topicId)` â€” the per-topic Stage 1 progress store (audio time + slide number) | the saved session object or null |
| `stage1:save-session` (2026-09-18) | `window.mst.stage1.saveSession(session)` | `sqlite.saveStage1Session(session)` â€” upserts the viewer progress `{ topicId, topicName, slideIndex, currentTime, updatedAt }` | boolean |
| `stage1:clear-session` (2026-09-18) | `window.mst.stage1.clearSession(topicId)` | `sqlite.clearStage1Session(topicId)` â€” deletes the progress (called after "Mark as Complete" succeeds) | boolean |
| `preload:list` (2026-09-19) | `window.mst.preload.list()` | `sqlite.listPreloads()` â€” returns today's preloads keyed by topicId; **prunes entries from a previous day first** (the daily reset, user mandate 2026-09-19) | `{ [topicId]: preloadEntry }` |
| `preload:save` (2026-09-19) | `window.mst.preload.save(entry)` | `sqlite.savePreload(entry)` â€” upserts a preload `{ topicId, topicName, type, model, systemPrompt, full, summary, questions, preloadedAt, preloadDate, lastUpdatedAt }` (the model is stored but NEVER displayed or used â€” user decision) | boolean |
| `preload:clear` (2026-09-19) | `window.mst.preload.clear(topicId)` | `sqlite.clearPreload(topicId)` â€” deletes a preload (Clear preload menu item, Regenerate, verified tracking save) | boolean |
| `aided:list-sessions` (2026-09-19) | `window.mst.aided.listSessions()` | `sqlite.listInProgressSessions()` â€” which topics have a saved in-progress review session (phase != 'complete'); the card's "In-Progress" tag (saved progress wins over a preload) | `{ [topicId]: phase }` |
| `archivequiz:get-log` (2026-09-19) | `window.mst.archiveQuiz.getLog()` | `sqlite.getArchiveQuizAttempts()` â€” the full Archive Review Quiz log (a list of attempt objects: date, completedAt, repeatNumber, scorePct, correctCount, totalQuestions, concepts[{question, topic, topicId, concept}]) | `Attempt[]` |
| `archivequiz:add-attempt` (2026-09-19) | `window.mst.archiveQuiz.addAttempt(entry)` | `sqlite.addArchiveQuizAttempt(entry)` â€” records ONE completed quiz (a repeat quiz today is a SECOND attempt object) | boolean |
| `window:toggle-fullscreen` (2026-09-17) | `window.mst.window.toggleFullscreen()` | `mainWindow.setFullScreen(!isFullScreen())` â€” the pill menu's â›¶ button toggles the WINDOW's native fullscreen (the old HTML5 document fullscreen API did nothing because the window is already native-fullscreen) | boolean (the new fullscreen state) |
| `window:minimize` (2026-09-17, contract #110) | `window.mst.window.minimize()` | `mainWindow.minimize()` â€” the window-controls pill's minimize button | boolean |
| `window:close` (2026-09-17, contract #110; **UPDATED 2026-09-18**) | `window.mst.window.close()` | `mainWindow.close()` â€” triggers the existing close-to-tray handler (contract #6): the window hides to the system tray, the transcript watcher + notification poller keep running, the user quits via the tray icon. **2026-09-18 (user request):** if the window is fullscreen, `setFullScreen(false)` FIRST so ONE click both exits fullscreen AND hides to tray (a fullscreen window can swallow the first hide â€” the user saw the first click only exit fullscreen) | boolean |
| `window:get-state` (2026-09-17, contract #110; UPDATED 2026-10-05) | `window.mst.window.getState()` | returns `{ isFullScreen, isMaximized }` â€” the renderer reads it at boot so BOTH the fullscreen and the maximize icons start correct. 2026-10-05: `isMaximized` was added; before this the maximize icon was wrong on first paint | `{ isFullScreen: boolean, isMaximized: boolean }` |
| `window:toggle-maximize` (2026-10-05, contract #110 update) | `window.mst.window.toggleMaximize()` | `mainWindow.isMaximized() ? unmaximize() : maximize()`. **Maximize is NOT fullscreen** â€” it fills the work area and leaves the taskbar visible; fullscreen keeps its own button | `boolean` (the new maximized state) |
| `window:snap-on-release` (2026-10-05, contract #110 update) | `window.mst.window.snapOnRelease({ cursorX, cursorY })` | Windows 11 snap, decided in the MAIN process because only it knows `screen.getDisplayMatching().workArea`. Top edge â†’ maximize; left/right edge (within 12px) â†’ half screen; released in the middle â†’ no snap (and un-maximize if it was maximized). Exits fullscreen FIRST, or the bounds call fights the fullscreen layout and the window lands nowhere | `{ snapped: boolean, mode: 'maximized'\|'left'\|'right'\|'restored'\|'none' }` |
| `window:maximize-changed` (receive, 2026-10-05, contract #110 update) | `window.mst.window.onMaximizeChanged(cb)` | pushed from main on `maximize`/`unmaximize`. Covers every way the state changes â€” the button, a double-click on the top pill, AND an edge snap â€” not only the ones the renderer started | `boolean` (the new maximized state) |
| `window:prepare-drag` (2026-09-17, contract #110; **UPDATED 2026-09-18 â€” manual drag**) | `window.mst.window.prepareDrag()` | called on `mousedown` of the top-pill drag handle: if the window is fullscreen, `setFullScreen(false)` FIRST, then returns the window's position AFTER the exit (`{ wasFullScreen, x, y }`) so the renderer can run the MANUAL drag from the correct origin. The `leave-full-screen` handler sets `manualFullscreenExit` (non-blur exit), so auto-fullscreen pauses after a drag | `{ wasFullScreen: boolean, x: number, y: number }` |
| `window:set-position` (2026-09-18, contract #110 â€” manual drag) | `window.mst.window.setPosition({ x, y })` | `mainWindow.setPosition(x, y)` â€” the renderer moves the window during the manual top-pill drag (absolute position = drag origin + mouse delta). The OS-native drag region was REMOVED from the top pill because it cannot move a fullscreen window in one gesture | boolean |
| `window:fullscreen-changed` (receive, 2026-09-17, contract #110) | `window.mst.window.onFullscreenChanged(cb)` | pushed from main on `enter-full-screen` / `leave-full-screen` with the new state â€” keeps the window-controls pill's fullscreen icon in sync (covers F11, the â›¶ menu button, the focus-driven auto-fullscreen, and top-pill drags) | boolean (the new fullscreen state) |
| `agent:run-goal` (2026-10-02, contract #120) | `window.mst.agent.runGoal({ goal, target, shadow, schemaKey })` | `pageAgent.runGoal(...)` â€” runs an AI page-agent goal against a tab (`target` = 'gnb' or a jobId). Shadow mode (the default) logs what the agent WOULD do without acting. Used for manual testing + shadow mode before the flows are migrated | `{ ok, reason?, steps, tokensUsed, summary?, artifacts?, blocked? }` |

| `advisor:get-usage-detailed` (2026-10-30, contract #150) | `window.mst.advisor.getUsageDetailed(budget)` | `getUsageDetailed(budget)` - the granular usage aggregate: raw rows + summary + byModel / byModelKind / byProvider / bySessionType / byDay + the budget spend | `{ ok, raw, summary, byModel, byModelKind, byProvider, bySessionType, byDay, budget, generatedAt }` |
| `advisor:export-usage` (2026-10-30, contract #150) | `window.mst.advisor.exportUsage(format)` | `exportUsage('json' / 'csv' / 'md')` - the raw log + aggregates as a copyable export | `{ ok, format, filename, content }` |
| `advisor:update-usage` (2026-10-31, contract #150 addendum) | `window.mst.advisor.updateUsage(patch)` | `updateUsage({ requestId, provider, providerName, providerSource, generationId, actualCostCents, pricing, nativeTokens, ... })` - patches the row already written when OpenRouter's `/generation` record resolves (the streaming reply is never delayed). Re-prices the modelled split from the endpoint snapshot, applies the real charge, recomputes the effective $/1M. PATCHES IN PLACE by `requestId`; never appends | `{ ok, row? }` (`reason: 'not-found'` when the row is gone) |
| `mods:read` (2026-10-11, contract #137) | `window.mst.mods.read()` | reads `mods_to_make.md` from `Documents/MST/` — `{ ok, exists, content, path, reports }` |
| `mods:write` (2026-10-11, contract #137) | `window.mst.mods.write({ content, snapshot })` | writes the whole file back (backs up the previous copy first; `snapshot:true` also drops a timestamped backup) — `{ ok, bytes, unchanged }` |
| `mods:append-report` (2026-10-11, contract #137) | `window.mst.mods.appendReport({ text, screenshot })` | appends one report to the `## Reports` section via a fresh read-modify-write — `{ ok, path, bytes }` |
| `mods:capture-screenshot` (2026-10-11, contract #137) | `window.mst.mods.captureScreenshot()` | captures the app window (`capturePage`) → saves a PNG to `Documents/MST/reports/` — `{ ok, fileName, relPath, dataUrl }` |
| `mods:list-reports` (2026-10-11, contract #137) | `window.mst.mods.listReports()` | parses the `## Reports` section — `{ ok, reports: [{ title, status, screenshot, text }] }` |

| `chat:get-instructions` (2026-10-22, contract #148) | `window.mst.chat.getInstructions()` | main.js handler → reads `AI_Instructions/Chat_Instructions.md` from disk. The chat's OWN prompt — the spaced-repetition tutor prompt is NEVER sent to the chat | `{ ok, content, path }` |
| `files:search-all-notes` (2026-10-22, contract #148) | `window.mst.files.searchAllNotes(query, { limit })` | main.js handler → `fileOrganizer.searchAllTrackerNotes()` — searches EVERY tracker document on disk (past exams included) and returns the matching passages with their source topic + exam. READ-ONLY | `[{ topicName, examName, semester, docPath, score, excerpt }]` (an empty array on failure) |
| `files:chat-library` (2026-10-22, contract #148) | `window.mst.files.chatLibrary({ action, topicName })` | main.js handler → `fileOrganizer.listAllTrackerTopics()` (action `list`) or `fileOrganizer.readTopicMaterial(topicName)` (action `read`). The chat's own tools — READ-ONLY, local, and there is NO web tool | `{ ok, found, topics? }` / `{ ok, found, material }` |
| `browse:open` (2026-10-22, contract #149; **UPDATED 2026-10-25 — OPEN report 09:54: the two browse buttons now use the SAME browser AI Studio uses**) | `window.mst.browse.open(target)` | main.js handler → `chromeSvc.openBrowseTab(url, stagingDir)` — opens (or reuses) a BROWSE TAB in the REAL Chrome the orchestrator drives (the same Chrome AI Studio uses) on the user's own "Default D2L URL" or "Default Panopto URL" (settings `defaultD2lUrl` / `defaultPanoptoUrl`), and points that Chrome's downloads at the app's staging folder. **"Find Panopto URL" also ARMS CAPTURE MODE:** a persistent in-browser "Add Panopto URL" button then shows on EVERY page (any site) and captures whatever address the user is on (`browseCapture`/`browseStaged` page-script commands, read by the main-process browse poll). **THE APP NEVER FINDS ANYTHING** — the user browses by hand. The old in-app Electron school-browser window (`createBrowseWindow` + `d2l-preload.js`) is kept DORMANT | `{ ok, url }` |
| `browse:snapshot` (2026-10-22, contract #149) | `window.mst.browse.snapshot()` | the staging list + the browse tab's current address and title | `{ files: [{name, path, size}], urls: [{url, title}], currentUrl, currentTitle, isPanoptoPage, windowOpen }` |
| `browse:capture-url` (2026-10-22, contract #149) | `window.mst.browse.captureUrl()` | captures the address of the recording page the school browser is standing on (the app's own "Add this page's Panopto URL" button) | `{ ok, record? }` |
| `browse:forget-url` (2026-10-22, contract #149) | `window.mst.browse.forgetUrl(url)` | the user removed a captured recording from the form, so the staging list must forget it too | `{ ok, removed }` |
| `browse:clear` (2026-10-22, contract #149; **UPDATED 2026-10-25 — the "Clear downloaded files" fix**) | `window.mst.browse.clear(what)` | clears the staged files ('files' — **also DELETES them from the staging folder**; the staging area is only a temporary home, so clearing means deleting; claimed files under `claimed/<jobId>/` are never touched), the captured addresses ('urls'), or both | `{ ok }` |
| `browse:close` (2026-10-22, contract #149) | `window.mst.browse.close()` | closes the school-browser window (the job creation closes it too) | `{ ok }` |
| `browse:changed` (receive, 2026-10-22, contract #149) | `window.mst.browse.onChanged(cb)` | pushed when a file is staged or a recording is captured | the same shape as `browse:snapshot` |
### 1.2 v3 tracking doc (existing, kept)

| Channel | Calls | Returns |
|---|---|---|
| `files:get-root` | `fileOrganizer.getRoot()` | string (absolute path to `Course_Files/`) |
| `files:list-tree` | `fileOrganizer.listTree()` | `{ semesters: [{ name, blocks: [{ name, courses: [{ name, lectures: [] }] }] }] }` |
| `files:list-videos` | `fileOrganizer.listVideos()` | `[{ name, path }]` |
| `files:list-tracking-docs` (v2) | `fileOrganizer.listTrackingDocs()` | `[{ name, path, semester, block, examDate }]` â€” KEPT for back-compat only; the renderer MUST migrate to v3 |
| `files:list-exam-trackers` (v3) | `fileOrganizer.listExamTrackers()` | `[{ path, semester, examName, examDate }]` |
| `files:create-exam-tracker` (v3) | `fileOrganizer.createExamTracker({ semester, examName, examDate })` | `{ path, semester, examName, examDate, alreadyExisted }` |
| `files:list-v3-topics` (v3) | `fileOrganizer.readAllFutureTrackerTopicsForRenderer()` â€” **NEXT-EXAM ONLY (2026-09-17, user rule):** scans every tracker in Course_Files, keeps only the trackers whose exam date is the EARLIEST STRICTLY-FUTURE date (today counts as past); multiple trackers sharing that date are ALL included; later-future and past trackers are ignored. The renderer then filters to topics due today or in the past (`isDueForStudy`) | `Topic[]` (see shape below) |
| `files:list-archive-quiz-topics` (v3, 2026-09-19) | `fileOrganizer.readArchivedTopicsForArchiveQuiz()` â€” the ARCHIVE REVIEW QUIZ data source: the NEXT exam's tracker(s) (same earliest-strictly-future rule, multiple docs for the same exam ALL included), filtered to topics with `nextSessionType === 'Topic Archive'`, with their full notes. No future or past exams | `Topic[]` (the flat shape with notes) |
| `files:parse-srs-sections` (v3) | `fileOrganizer.parseSrsSections(content, docPath)` | `Section[]` |
| `files:write-topic-section` (v3) | `fileOrganizer.writeTopicSection({ docPath, topicName, srs, notes, newName? })` | `{ ok, startLine, newName? }` |
| `files:read-user-notes` (2026-10-05, contract #125) | `fileOrganizer.getUserNotes({ docPath, topicName })` â€” reads the topic's THIRD fenced block, ```user-notes``` (what the STUDENT wrote). Scoped to the topic's own section range, so it can never return a sibling topic's notes | `{ ok, userNotes, reason? }` |
| `files:write-user-notes` (2026-10-05, contract #125) | `fileOrganizer.writeUserNotes({ docPath, topicName, userNotes })` â€” the ONLY writer of that block. Replaces the fence in place, or appends one to a topic written before the feature existed. NEVER creates a section, NEVER touches the srs or notes fences. Runs under `withDocLock`. **`userNotes: null/undefined` is REFUSED** (returns `missing-args`, writes nothing) so an upstream bug cannot blank the student's work; an empty STRING is a real value and clears the notes | `{ ok, startLine, length }` or `{ ok: false, reason }` |
| `files:append-topic-section` (v3) | `fileOrganizer.appendTopicSection({ docPath, topicName, srs, notes })` | `{ ok, startLine }` |
| `files:remove-topic-section` (v3) | `fileOrganizer.removeTopicSection({ docPath, topicName })` | `boolean` |
| `files:delete-lecture-folder` (v3) | `fileOrganizer.deleteLectureFolder(folderPath)` | `void` |
| `files:apply-ops-to-topic` (v3) | `fileOrganizer.applyOpsToTopic(topic, ops)` | `Topic` (post-change) |
| `files:complete-stage1` (v3, 2026-09-17) | `fileOrganizer.completeStage1Session({ docPath, topicName })` â€” HARDCODED Stage 1 completion (no AI, no confirmation): performance Needs Work, next review tomorrow, next session type per the progression, session log object; read-modify-write under withDocLock | `{ ok, topic?, reason? }` |
| `files:render-topic-state-for-ai` (v3) | `fileOrganizer.renderTopicStateForAi(topic)` | `string` (natural-language block) |
| `files:strip-illegal-folder-chars` (v3) | `fileOrganizer.stripIllegalFolderChars(name)` | `string` |
| `tracking:request-ops` (v3) | OpenRouter structured JSON + apply ops + return post-change. **UPDATED 2026-09-18 (Phase D single panel):** the payload may carry `streamChannel` â€” when present, the handler relays the model's REASONING deltas on that channel (`openrouter:stream:<ts>_<rand>`, the same mechanism `openrouter:chat` uses) so the Aided Review's Model Thoughts block shows the AI's thinking while the ops request is in flight. The ops JSON itself is NEVER streamed to the renderer â€” the app extracts it and only shows the Edit Tracking form afterwards | `{ ops, postChange }` |
| `tracking:derive-update` (2026-10-24, user-approved — app-derived tracking) | `window.mst.tracking.derive(payload)` | main.js handler — the app computes the post-change topic (performance, streak, session log, session type per v7.0 Rule 1, next review = tomorrow) from the session's Request-2 feedback and PREVIEWS the concept rows (tested = mapped ∪ confidence ∪ incorrect; tested − incorrect = assumed correct). NO AI call, NO /updateSRS. Rows commit ONLY on the Edit Tracking Save (files:write-topic-section). Returns `{ ok, postChangeTopic, conceptResults, unrecognizedConcepts, constraints, resolvedAspects }` | `{ ok: boolean, postChangeTopic?, conceptResults?, unrecognizedConcepts?, constraints?, resolvedAspects? }` (reason on failure) |
| `topics:changed` (receive) | `window.mst.files.onTopicsChanged(cb)` | from main every 5s polling cycle OR on first poll | `Topic[]` |

### 1.3 Topic shape (v3, returned by `files:list-v3-topics`)

```js
{
  id: string,           // stable UUID v4, generated at Add Topic time
  name: string,         // "## <name>" heading text
  course: string,       // from meta.course, fallback to parent folder name
  semester: string,     // from the doc's front matter
  examName: string,     // from the doc's front matter
  numberOfLectures: number,  // from srs.meta.numberOfLectures (2026-09-08, artifact sweep â€” how many slide decks to expect)
  aiLectureReady: boolean,   // (2026-09-16) whether the AI Lecture audio + slides are on disk
  aiLectureAudios: string[], // (2026-10-21) the absolute paths of the topic's AI Lecture AUDIO files (one per lecture). The renderer reads their lengths to show the expected Stage 1 time (the SUM of the audios, divided by the default playback speed). [] when the folder is missing â€” the renderer's "No AI Lecture" tag shows only when false
  docPath: string,      // absolute path to the tracker .md
  notes: string,        // (2026-09-18) the topic's notes fence text â€” READ-ONLY; the Aided Review builds the AI's system message from it. Nothing in the app ever edits the notes after they are written
  userNotes: string,    // (2026-10-05, contract #125) the topic's THIRD fence, ```user-notes``` â€” what the STUDENT wrote while listening to the AI Lecture. '' when absent. Carried on the flat topic so the note viewer opens straight from a card and the AI prompt builder sends it without a second file read
  slideCoverageManual: [{ slideIndex: number, concepts: string[] }],  // (2026-10-18, subtask 15a) the authored ```slide-coverage``` fence (the FOURTH block, between notes and user-notes), VALIDATED against the notes' canonical concepts at read time (stale rows drop, partial rows keep their surviving names) and converted to 0-based slideIndex. [] when absent/empty. The renderer prefers this over the vision model's coverage when non-empty
  srsState: {
    nextReviewDate: string | null,    // YYYY-MM-DD or null
    performanceLevel: 'Good' | 'Needs Work',
    lastSession: string | null,       // YYYY-MM-DD or null
    streak: number,
    nextSessionType: 'Stage 1' | 'Aided Comprehensive Review' | 'Unaided Comprehensive Review' | 'Weakness-Focused Review' | 'Topic Archive' | '',
    userConstraints: string[],
    weaknessesLog: { unresolved: [{concept, detail, firstSeen, lastSeen, sessionN}], resolved: [{concept, detail, sessionN}] },
    sessionLog: [{n, date, type, level}],
    lastUpdated: string | null,  // ISO 8601 UTC â€” bumped on ANY tracking write (2026-09-19, preload reviews); the preload staleness check compares this to the preload's stored lastUpdatedAt
  }
}
```

### 1.4 Hidden-window IPC (electron/services/chrome-ai-studio.js, internal)

These are NOT in `ALLOWED_INVOKE`; they are internal CDPs from the main
process to the per-job tab clients.

| Channel | Direction | Payload | Use |
|---|---|---|---|
| `aistudio:log` (send) | preload â†’ main | `(level, line)` | per-page console relay |
| `aistudio:focus-window` (send) | preload â†’ main | none | read clipboard with focus |
| `aistudio:upload-files` (invoke) | main â†’ preload | `string[]` file paths | CDP file upload (we use DataTransfer, NOT CDP) |
| `aistudio:notes-ready` (send) | preload â†’ main | `{ lectureTitle, notes, semester?, course?, jobId, windowId }` | the AI Studio extraction result |
| `gnb:log` (send) | preload â†’ main | `(level, line)` | per-page console relay |
| `gnb:inject-source` (invoke) | main â†’ preload | `(notesText)` | insert "Copied text" source |
| `gnb:delete-topic-sources` (invoke) | main â†’ preload | none | delete all MST Topic Notes sources |
| `gnb:trigger-artifact` (invoke) | main â†’ preload | `(commandText)` | type + send /create_lecture |
| `gnb:prepare-copied-text` (invoke) | main â†’ preload | none | open "Copied text" dialog |
| `gnb:paste-and-insert` (invoke) | main â†’ preload | `(notesText)` | paste + click Insert |
| `gnb:ensure-notebook-open` (invoke) | main â†’ preload | none | gatekeeper |
| `gnb:check-instructions` (invoke) | main â†’ preload | none | read live System Instructions version |
| `gnb:update-instructions` (invoke) | main â†’ preload | none | install new System Instructions |
| `panopto:log` (send) | preload â†’ main | `(level, line)` | per-page console relay |
| `panopto:download-ready` (send) | preload â†’ main | `{ url, fileName, destDir }` | report the MP4 URL for silent download |
| `panopto:hide-window` (send) | preload â†’ main | none | hide the window after video page reached |
| `panopto:show-window` (send) | preload â†’ main | none | show + focus the window when the page is NOT a video page (login redirect) so the user can log in (2026-09-12) |
| `panopto:get-task` (invoke) | main â†’ preload | none | return the queued download task |

---

## 2. The split modules (after the rewrite â€” for the next AI reading this AFTER commits 5-8)

The `chrome-ai-studio.js` monolith is split into 6 modules. **AS OF REWRITE
COMMIT 5 COMPLETION (2026-09-05, commit after `922d386`): the split is LIVE.
The orchestrator (`electron/services/chrome-ai-studio.js`) delegates all four
remaining concerns to the modules â€” Chrome lifecycle to `chrome-controller.js`,
the denial flags to `denial-state.js`, the tmCommand CDP bridge to
`tm-command.js`, and the shared-GNB recipe to `gnb-tab.js`. The orchestrator
keeps byte-identical MIRROR locals only where the workflow bodies read/write
them directly. The per-job tab registry was already delegated in `922d386`.**

| Module | Owns | Exports |
|---|---|---|
| `chrome-controller.js` | real-Chrome lifecycle (launch, health check, restart on crash, kill) | `launch()`, `isRunning()`, `kill()`, `getEndpoint()` |
| `per-job-tab-registry.js` | the per-job `aiStudioTabsByJob` Map + LRU eviction at 3 | `registerAiStudioTab(jobId, entry)`, `getAiStudioTab(jobId)`, `unregisterAiStudioTab(jobId, reason)`, `evictOldestTabIfAtCapacity()` |
| `denial-state.js` | `denialSeen` + `verifiedClean` flags (hoisted, module-scope) + the gate functions | `getDenialSeen()`, `setDenialSeen(v)`, `getVerifiedClean()`, `setVerifiedClean(v)`, `shouldSkipGnbPrep()`, `shouldMinimize()` |
| `gnb-tab.js` | the shared GNB tab recipe | `open()`, `ensureNotebookOpen()`, `checkInstructions()`, `deleteTopicSources()`, `prepareCopiedTextDialog()`, `pasteAndInsert(notesText)`, `triggerArtifact(commandText)`, `refreshPage()`, `refocusWindow()` |
| `tm-command.js` | the `tmCommand(command, payload, client)` CDP bridge with WS-aware + context-loss retry | `tmCommand()`, `waitForTmReady(client)`, `isWsClosedError(e)`, `isContextLostError(e)` |
| `chrome-ai-studio.js` (the orchestrator) | the 5-step workflow: setup â†’ file upload â†’ run â†’ wait â†’ doublecheck â†’ extract | `start()`, `openAiStudioTab(jobId, topicName)`, `openGnbTab()`, `runWorkflow(payload)`, `setArtifactsReadyListener(fn)`, `reconnectAfterWsDrop(payload, lectureTitle, wsErr)` (used by `tm-command.js`) |

The orchestrator is the only file that calls the 5 modules. The orchestrator
does NOT manage state, tabs, or WS itself; the modules own their state.

---

## 3. Module-scope state (the hoisted flags)

The following flags are the split-module state. **As of rewrite commit 8 COMPLETION (2026-09-05):** the flags ARE owned by their modules and the orchestrator has NO mirror locals anymore â€” every read goes through the module's getter, every write through the module's setter. `denial-state.js` (the denialSeen + verifiedClean flags + the gate functions), `chrome-controller.js` (the Chrome process + `isRunning()`/`getProcess()`/`kill()`), `per-job-tab-registry.js` (the per-job tab pool). The byte-identical mirror locals that commit 5 kept (so workflow bodies stayed byte-identical) are REMOVED (plan Â§6.3, commit 8).

| Flag / state | Owned by | Mirror in the orchestrator? | Who syncs it | Read by |
|---|---|---|---|---|
| `denialSeen` | `denial-state.js` (`setDenialSeen`) | NO (removed in commit 8) | `denialState.setDenialSeen()` (the orchestrator's denial block) | the workflow reads `denialState.getDenialSeen()`; `shouldSkipGnbPrep()` / `shouldMinimize()` (module gates) |
| `verifiedClean` | `denial-state.js` (`setVerifiedClean`) | NO (removed in commit 8) | `denialState.setVerifiedClean()` (1 reset + 3 flip sites) | the workflow reads `denialState.getVerifiedClean()` (GNB-prep gate, minimize gate, think-turn param, DELTA-check paths) |
| `chromeProc` / `chromeUserDataDir` / `DEBUG_PORT` | `chrome-controller.js` (launch/kill/isRunning/getEndpoint/getProcess) | NO (removed in commit 8) | `chromeController.launch()` + the module's own `on('exit')` (via the factory's `onExit` callback) | the workflow reads `chromeController.isRunning()`; `start()`/`stop()`/`reconnectAfterWsDrop` use `isRunning()`/`kill()` |
| `gnbClient` / `gnbTab` | the orchestrator (module singletons, still the shared-tab handles) | NO mirror needed | `openGnbTab` + `reconnectAfterWsDrop` | the gnb-tab factory accessors + the workflow |
| `aiStudioTabsByJob` | `per-job-tab-registry.js` (the Map<jobId, ...>) | NO (fully delegated) | `registerAiStudioTab`/`unregisterAiStudioTab`/`evictOldestTabIfAtCapacity` | `runWorkflow` (looks up the right tab by jobId), `setChromeWindowState` (first-entry fallback) |

**Rule:** the orchestrator never re-implements a module's concern â€” it delegates through the module's API. There are NO mirror locals (commit 8). `denial-state.js` is the single source of truth for `denialSeen` + `verifiedClean`; `chrome-controller.js` for the Chrome process. The orchestrator keeps ONLY the real tab handles (`aiStudioClient`/`aiStudioTab`/`gnbClient`/`gnbTab`) and the per-job registry delegation.

---

## 4. Hidden windows

| Window | Partition | Visibility | Driver |
|---|---|---|---|
| AI Studio | `persist:mst` | hidden, unthrottled (`backgroundThrottling: false`) | per-job tab (B-101); each job gets its own tab keyed by jobId |
| GNB | `persist:mst` | hidden, unthrottled | SHARED across jobs (B-101 step 4); serialized via `gnbQueueTail` |
| Panopto | `persist:panopto` | hidden, unthrottled, modern Chrome UA spoof | one window reused per job |
| D2L login | `persist:panopto` | VISIBLE (one-time) | one window per school session |

**Why two `persist:mst` partitions for AI Studio + GNB and one `persist:panopto`:** the school session is COMPLETELY isolated from the personal Google login (school SSO vs Google). AI Studio and GNB share the Google login, so they share `persist:mst`.

---

## 5. The log format (enforced by the test harness)

Every line the app writes to stdout/stderr matches:

```
[MST hh:mm:ss.ms]: [Scope] message
```

- `hh:mm:ss.ms` is 24-hour time with milliseconds, zero-padded.
- `Scope` is one of: `Main`, `AI Studio`, `GNB`, `Renderer`, `Panopto`, `Transcript Watcher`, `Notes Generator`, `File Organizer`, `Notification Poller`, `OpenRouter`.
- The prefix comes ONLY from the centralized helper in `electron/main.js` (`log()`, `warn()`, `err()`) and the preload's `console.log` relay. The AI MUST NOT construct log timestamps manually.
- Any line not matching this format is logged but flagged as a regression on the next test run. The harness's log-watcher parses this exact regex.
- The `app:log` IPC channel relays renderer console lines through the same helper, so they hit the same prefix in the main-process stdout.

---

## 6. The v3 doc format (B-93)

One tracking doc per exam at:

```
Course_Files/<Semester>/<Exam Name>/<Exam Name> <Semester> Tracker.md
```

The H1 is the parser's sentinel: `# <Exam Name> <Semester> Tracker`. Front
matter (under the H1, before any topic section):

```
- Exam: <name>
- Semester: <semester>
- Exam Date: <M/D/YYYY>
```

**There is NO `Block:` line and NO `Week:` line.** The legacy v2 `*SRS + Notes.md` files in `Block/...` folders are NOT read by the home panel. v2 migration is a one-time tool, not live behavior.

Per-topic section shape (every `## <Topic Name>` block):

```markdown
## <Topic Name>

- Topic ID: <uuid v4>
- Added: <YYYY-MM-DD>
- Number of lectures: <N>

```srs
{ "name": "...", "meta": {...}, "nextReviewDate": "...",
  "performance": {...}, "nextSessionType": "...",
  "userConstraints": [...], "weaknessesLog": {...},
  "sessionLog": [...], "lastUpdated": "2026-09-19T11:48:00.000Z" }
```

```notes
...the topic's notes content...
```

```slide-coverage
1: Concept A; Concept B
2: -
```

```stage1-questions
{ "deckSignature": "...", "notesHash": "...", "totalSlides": 42,
  "checkpoints": [ ... ], "finalQuiz": [ ... ] }
```

```user-notes
...the STUDENT's own notes for this topic...
```

---
```

The Topic ID is a stable UUID v4 generated by the renderer at Add Topic time.
It NEVER changes (renaming a topic updates the `## ` heading and `srs.name`,
the id stays).

The parser (`fileOrganizer.parseSrsSections()`) is **lenient** on partial
data: missing or empty `srs` fence â†’ empty defaults; missing or empty
`notes` fence â†’ empty string; missing/empty `slide-coverage` fence â†’ `[]`
(malformed lines are skipped with one plain-English log, never thrown). It
never throws on partial data. Missing or empty `stage1-questions` fence → no
saved pack (parsed to `null` at flat-topic assembly; a malformed body is treated
the same, logged once per topic).

**UNBALANCED FENCES (2026-10-25, the in-fence heading
bug):** `findSectionRange()`'s section-START match is fence-aware like the
end-walk already was — a `## <Topic Name>` heading that sits INSIDE another
topic's ```notes fence is body content, never the topic's section. Before
this, Add Topic "Endometriosis" no-op'd against the in-fence heading (the real
topic lost its srs block), then the notes append split the host topic's notes
fence in two and the parse produced phantom sections. `parseSrsSections` also
warns **once per doc per process** when a doc ends with an unclosed fence (the
output after the break is unreliable — phantom topics + missing real ones); a
corrupted doc must be seen in the log, and the repair is a one-time script
(`scripts/repair-endometriosis-section.js` is the 2026-10-25 example), never
boot code.

### THE THIRD BLOCK: `user-notes` (2026-10-05, contract #125)

Each topic section carries a THIRD fenced block, ```` ```user-notes ````, placed
AFTER the ```` ```notes ```` block. It holds what the STUDENT wrote while
listening to the AI Lecture. **No AI ever writes it and nothing regenerates it â€”
it is the only content in the tracker doc that would be permanently lost if it
were ever clobbered.**

**Why a separate block and not a field inside `srs`:** the `srs` fence is machine
state that the op-emitter rewrites wholesale; a field there would be at the mercy
of every tracking write. A separate fence is untouched by all of them, because
`writeTopicSection` splices ONLY the `srs` and `notes` line ranges â€” so the
student's block survives every save *by construction*, not by remembering to
preserve it. That property is asserted by `scripts/test/cases/user-notes.js`.

**The invariants (all guarded by that case):**
- `writeUserNotes` is the ONLY writer, and it NEVER touches `srs` or `notes`.
- Its fence lookup is SCOPED to the topic's own section range. An unbounded
  search finds a later topic's block and writes the wrong notes there.
- It NEVER creates a section (same rule as `appendNotesToSection`, B-98 step 6).
- An EMPTY string is a real value (it clears the notes); `null`/`undefined` is
  REFUSED at the IPC boundary so an upstream bug cannot blank the block by
  accident.
- A topic written before this feature had no block; the first write appends one
  at the END of its section â€” the same position `renderV3Section` uses, so the
  file is byte-identical in shape whether a topic is new or merely upgraded.
- Stored as MARKDOWN, not HTML: the editor produces HTML and `htmlToMarkdown`
  converts on save, so the block stays readable in any text editor and the AI
  prompt stays clean text.

### THE FOURTH BLOCK: `slide-coverage` (2026-10-18, subtask 15a / plan §5a)

Each topic section may carry a FOURTH fenced block, ```` ```slide-coverage ````,
placed AFTER the ```` ```notes ```` block and BEFORE ```` ```user-notes ````
(the 32 converted tracker topics all carry one). Authored by hand (Roo reads
the actual slides), it maps each 1-BASED global slide number (app playback
order, decks concatenated) to the CANONICAL concept names that slide covers;
`-` = no concepts on that slide:

    ```slide-coverage
    1: Concept A; Concept B
    2: -
    ```

**The invariants:**
- **Survives every tracking write BY CONSTRUCTION:** `writeTopicSection`
  splices ONLY the srs and notes fence ranges (traced 2026-10-18 — a fence
  placed between the notes fence's close line and the user-notes fence can
  never be touched by the srs splice, the notes splice, the rename, or
  `appendNotesToSection` / `writeUserNotes`).
- **Parsed leniently at read time:** `parseSrsSections` reads it into
  `slideCoverageManual` with 0-based `slideIndex`; missing/empty → `[]`;
  a malformed line (no `N:` prefix, non-integer N, no names and not `-`) is
  SKIPPED with one plain-English log (never thrown; deduped per line).
- **VALIDATED against the notes' canonical concepts at flat-topic assembly**
  (`readTrackerTopicsForRenderer`, via `concept-registry.js#parseConceptGroups`
  + `normalizeConceptName` — case/punctuation-insensitive; the canonical set
  is every group's NAME + every `###` child under it, so a parent group's
  name is allowed when the slide covers the group as a whole — plan §4;
  live 2026-10-18: "Precocious Puberty" in Puberty and Adolescent Gyn is a
  group WITH children named in its fence): stale names drop,
  a partial row KEEPS its surviving names, a row with zero surviving names is
  dropped entirely; "kept X of Y rows" logged once per topic per session. Both
  read paths (the v3 topics panel AND the Archive Quiz) go through this
  function.
- **The renderer PREFERS the manual coverage:** `slideCoverageForTopic`
  returns the topic's `slideCoverageManual` when non-empty, else the vision
  model's `annotationsState.byTopic[id].slideCoverage` (unchanged fallback);
  `slideCoverageForConcept` / `jumpToSlideForConcept` / the Stage 1 concept
  finder consume the same function unchanged.

**HOW THE FENCE IS PRODUCED (2026-10-20; the map is a MERGE, never a replacement).** Three layers, in this order: (1) the vision model's per-slide index (`annotations.json` -> `slideCoverage`), resolved onto the notes' canonical headings; (2) the SINGLE-CHILD rule — a slide the vision could only tie to a group whose group has exactly ONE canonical child IS that child's slide, and the child is ADDED to the row (the group name STAYS); (3) the hand-authored assignments, produced by reading the actual slides. The applier is merge-only: it unions new names into the existing rows, never removes a surviving canonical name, and never touches the `srs` / `notes` / `user-notes` fences or the headings (a byte-identical safety check proves that after every write). It also CREATES the fence for a topic that has none, in the conventional place (right after the `notes` block, before the `user-notes` block). **THE MAP IS FLAT AND NAME-KEYED:** a topic that reuses the same child name under two groups (e.g. three "Pathophysiology" children) cannot be disambiguated by the map alone — a known limitation of the format, not a data error.

### THE FIFTH BLOCK: `stage1-questions` (2026-11-01, contract #155 amendment)

Each topic section carries a FIFTH fenced block, ```` ```stage1-questions ````,
holding the app-generated Stage 1 checkpoint pack (JSON): the deck signature,
the notes hash, the checkpoint list and the closing-quiz list. It sits AFTER
```` ```slide-coverage ```` (or after ```` ```notes ```` when there is no
coverage) and BEFORE ```` ```user-notes ````.

**The invariants:**
- **Written ONLY by `writeStage1Questions`** (mirrors `writeUserNotes`): scoped to
  the topic's own section range, never creates a section, never touches
  `srs` / `notes` / `slide-coverage` / `user-notes`.
- **A pack write NEVER bumps `lastUpdated`.** A pack is not a tracking write;
  bumping the timestamp would needlessly invalidate the topic's Preloads.
- **Survives every tracking write BY CONSTRUCTION** (outside the srs/notes ranges).
- **NEVER sent to any AI prompt** — the prompt builders read only `notes` +
  `userNotes`; `stage1Questions` is carried on the flat topic for the Stage 1
  viewer alone.
- **The freshness key is CHEAP:** the pack stores a deck signature of each
  slide's path + byte size + modified-time (`stage1:get-lecture-files`'s
  `slideMeta`), plus the notes hash. Deciding "is this pack still fresh?" is one
  stat per deck — NEVER a PDF parse (the old page-count key forced the boot pass
  to open ~900 MB of slides).
- **The pack is generated by the notes-sequence pipeline** (once the slides are
  on disk + mapped + the audio transcribed), and opening a Stage 1 lecture is
  READ-ONLY — it never asks the AI. Guarded by
  `scripts/test/cases/stage1-questions-doc.js`.

---

## 7. Per-job isolation (B-100)

Every payload that leaves the main process and crosses into a hidden window
(AI Studio, GNB, Panopto) carries `jobId` AND `topicName`. The main
process keeps `Map<windowId, jobId>` (or `Map<jobId, ...>` for the per-job
tab pool) and verifies on every result. A mismatched jobId on a result
REJECTS the result with a logged warning (the new AI must NOT swallow the
mismatch).

**Per-client outer context (2026-09-06, multi-generation session).** The
`tmCommand` audit context (`jobId` + `topicName` merged into every dispatched
payload) is stored in a `WeakMap` keyed by the job's CDP client
(`outerContextByClient` in `electron/services/chrome-ai-studio.js`) â€” NOT in
shared module locals. The old `aiStudioOuterJobId` / `aiStudioOuterTopicName`
module locals were overwritten by whichever concurrent `runWorkflow` entered
last (seen live: Test3's extraction call carried Test2's jobId, and after
Test3 exited, Test2's audits showed `(unset)`). Set at runWorkflow entry via
`setOuterContextForClient(entry.client, { jobId, topicName })`; read by
`tm-command.js` via `getOuterContext(c)`; cleared per-client in the
runWorkflow `finally`.

`MST_FORCE_DENIAL=1` (env var on the test driver) makes the AI Studio
backend deterministically return the permission-denied phrase, so the
B-104 / B-108 path can be tested without a real flaky backend.

---

## 8. Closed behaviors (USER-APPROVED, USER-OWNED)

These are the behaviors the user has explicitly approved. They MUST NOT be
changed without a new user message in the chat. If the next AI thinks one
of these is wrong, it must raise it as a question, NOT silently change it.

| # | Behavior | Where enforced |
|---|---|---|
| 1 | Single-instance lock focuses existing window (no error dialog, no quit) | `electron/main.js` `app.requestSingleInstanceLock()` |
| 2 | Transcript watcher auto-starts at boot, runs continuously | `electron/main.js` boot calls `transcriptWatcher.start()` |
| 3 | Tray menu has NO "File Processor" submenu | `electron/main.js` `buildTrayMenu()` |
| 4 | Transcription uses ORIGINAL OpenAI Whisper (not faster-whisper) | `electron/services/transcript-watcher.js` spawns `python whisper-worker.py` |
| 5 | NO medical prompt in transcription | same |
| 6 | Close-to-tray (NOT close-to-quit) | `electron/main.js` `mainWindow.on('close', ...)` |
| 7 | Window state persists across restarts | `electron/main.js` `window-state.json` (400ms debounce) |
| 8 | External links open in default browser | `electron/main.js` `setWindowOpenHandler` |
| 9 | Hidden Google windows (AI Studio, GNB) are unthrottled | `electron/main.js` `webPreferences.backgroundThrottling: false` |
| 10 | Google session persists via `persist:mst` | `electron/main.js` session partition |
| 11 | Rate-limited error dialogs (1 per 10s, max 3 per session) | `electron/main.js` `captureMainError` |
| 12 | Unified `_archive/` folder (NO separate `Originals/`) | `electron/services/transcript-watcher.js` + `convertDoc` |
| 13 | AI Lecture folder inside each lecture folder | `electron/services/chrome-ai-studio.js` artifact phase |
| 14 | Track New Exam modal fields: Exam Name, Semester, Exam Date (NO Block, NO Week) | `renderer/index.html` + `renderer/js/renderer.js` |
| 15 | Immediate archiving after processing (transcript goes to `_archive/`) | `electron/services/transcript-watcher.js` |
| 16 | Transcripts STAY in the lecture folder (only recording is archived) | same |
| 17 | Add Topic modal fully resets every open (no cached data) | `renderer/js/renderer.js` `openAddTopicModal` |
| 18 | Add Topic modal re-fetches tracking docs every open | same |
| 19 | Add Topic fields: Lecture Title, Course, Other Files, Video Source, Model, Lectures count, Target Tracking Doc, Schedule Date | same |
| 20 | Job state machine: queued â†’ d2l â†’ downloading â†’ transcribing â†’ uploading â†’ generating â†’ extracting â†’ appending â†’ verifying-artifacts â†’ done (2026-09-08: done = shimmer PASS; the artifact DOWNLOAD is handled by the boot sweep). **UPDATED 2026-10-05 (user request): the `staging` + `converting` states are GONE from the flow â€” the file prep (stage the extra files + docx/pptx â†’ PDF) now runs in PARALLEL with the transcription.** `stepTranscribe` starts `startParallelPrep(job)` (a promise stored on `job.prepPromise`) the moment the transcription is requested; `stepUpload` awaits it before computing the upload set. The `staging`/`converting` switch cases are kept as legacy no-ops that route to `stepUpload`. **Jobs are IN-MEMORY ONLY (2026-09-09)** â€” no jobs.json persistence, no resume-on-boot; a quit/crash abandons in-flight jobs (the artifact sweeper is the recovery path) | `electron/services/notes-generator.js` |
| 21 | Panopto â†’ transcription â†’ AI Studio bridge (silent download) | `electron/panopto-preload.js` |
| 22 | Document conversion is synchronous (blocks until all + archiving done) | `electron/main.js#convertDocsToPdf` |
| 23 | AI Studio upload set = all files in lecture folder EXCEPT `_archive/`, `AI Lecture/`, AND any doc/pptx ORIGINAL (`.pptx`/`.ppt`/`.docx`/`.doc`). **UPDATED 2026-10-05:** the doc/pptx originals are excluded because their PDF is the upload â€” if the archive step failed (e.g. the file was locked by a concurrent conversion), the original would otherwise be uploaded and AI Studio rejects it ("Unsupported file: ...pptx", seen live 2026-10-05) | `electron/services/notes-generator.js` `stepUpload` |
| 24 | AI Studio uses real Chrome + script injection (NOT TamperMonkey extension) | `electron/services/chrome-ai-studio.js` |
| 25 | AI Studio denial detection: two phrases + count INCREASE (NOT presence) | `mst-automation.user.js` `countPageDenials` |
| 26 | AI Studio denial recovery: resend without files â†’ indefinite manual wait | same |
| 27 | AI Studio workflow sequence (5 steps) | `mst-automation.user.js` `aiStudio.*` |
| 28 | Chrome window minimizes only after GNB prep succeeded | `electron/services/chrome-ai-studio.js` `setChromeWindowState` |
| 29 | Radar sweep every 5s, mtime+size short-circuit. **UPDATED 2026-10-05 (truncated-transcript fix): a video is transcribed ONLY after its SIZE is unchanged since the previous sweep** â€” a file being downloaded is NOT "locked" on Windows (a reader can open it while the downloader writes it), so `isFileUnlocked()` alone let the sweep transcribe a PARTIAL file (seen live 2026-10-05: all four topics were transcribed mid-download and produced truncated transcripts). The notes generator ALSO registers its download + staged files via `ignoreFile(path)` (adds to the baseline ignore set) so the sweep never touches them | `electron/services/transcript-watcher.js` `sweep` + `ignoreFile` |
| 30 | Transcription pipeline (ffmpeg â†’ Whisper â†’ SRT â†’ per-sentence TXT â†’ archive) | same |
| 31 | Per-sentence transcript timestamps (abbreviation-aware) | same `groupSrtToTxt` |
| 32 | Transcription model applied at boot from `settings.transcriptModel` | `electron/main.js` boot |
| 33 | Chrome launch parameters (CDP port 9333, dedicated temp profile, unthrottled) | `electron/services/chrome-ai-studio.js` `launchChrome` |
| 34 | Automation script injection (Page.addScriptToEvaluateOnNewDocument) | same `injectAutomationScript` |
| 35 | Page console capture (Runtime.on('consoleAPICalled')) | same `openTab` |
| 36 | tmCommand context-loss retry (3x, 2s between, re-inject each time) | `mst-automation.user.js` `tmCommand` (or the new `tm-command.js`) |
| 37 | GNB notebook gatekeeper (direct URL, verify title) | same `gnbEnsureNotebookOpen` |
| 38 | GNB System Instructions sync (version compare, delete-all + re-insert) | same `gnbCheckInstructions` + `installInstructions` |
| 39 | GNB two-phase "Copied text" (open dialog, then paste) â€” 2026-09-09: the dialog is opened ON DEMAND at paste time (`gnbPasteAndInsert` opens it if the textarea is absent), NOT during GNB prep | same `gnbPrepareCopiedTextDialog` + `gnbPasteAndInsert` |
| 40 | GNB artifact trigger (`/create_lecture <topic>` shadow-DOM-aware) | same `gnbTriggerArtifact` |
| 41 | Shimmer verification (shimmer-only, NO thought check) | same `gnbWaitForShimmerVerification` |
| 42 | Chat history cleared after shimmer PASS (immediate) | same |
| 43 | **SUPERSEDED 2026-10-04 by #123 â€” "Artifact watch loop: NO timeout, indefinite" is REMOVED.** The sweeper's download is now a bounded, progress-driven pass that ends the moment a pass downloads nothing (a pass that cannot be interrupted was a lock in disguise: it silently blocked every Refresh press for the whole session). The historical wording is kept here so the change is traceable â€” do NOT reintroduce an unbounded loop. | `electron/services/artifact-sweeper.js` `downloadMissingArtifactsHardcoded` |
| 44 | Artifact detection via `.unseen-dot` + Traceability matching | `electron/services/gnb-tab.js` `gnbScanAndMatchArtifacts` |
| 45 | Artifact watch refresh every 60s, refocus every 5min | `electron/services/gnb-tab.js` `gnbRefreshPage` + `gnbRefocusWindow` |
| 46 | Artifact download naming (2026-09-17: one audio per lecture, matching the slide decks): `AI Lecture Audio for <topic>.m4a` (single) / `AI Lecture Audio for <topic> Part N.m4a` (multi), `AI Lecture Slides for <topic>.pdf` (single) / `AI Lecture Slides for <topic> Part N.pdf` (multi). The part number is parsed from each artifact's Traceability note ("Part #"). **UPDATED 2026-09-17 (global matching):** the artifact is matched to a missing (topic, part, type) via its Traceability prompt â€” NOT by title (two artifacts can share a title); the verified file is MOVED from the staging dir to the topic's `AI Lecture/` folder with the expected name | `electron/services/gnb-tab.js` `gnbScanAndMatchArtifacts` |
| 47 | Artifact cleanup: delete from Studio panel (2026-09-08: the sweep deletes after download, same as today; the "report file names" â†’ tracker-doc line is REMOVED) | `electron/services/gnb-tab.js` `gnbDeleteArtifactsFromStudio` |
| 48 | Chat message send (button OR Ctrl+Enter; plain Enter = new line) | `renderer/js/renderer.js` chat send |
| 49 | Per-topic conversation threads (`threads.json`) | `electron/services/sqlite.js` |
| 50 | Model favorites (`favorites.json`, deduped by id) | same |
| 51 | Thinking block shows `reasoning` (NOT for non-reasoning models) | same |
| 52 | SRS updates ONLY at session end (via `/updateSRS` op-emitter flow). **UPDATED 2026-10-05 (user request):** the topic card's "Update Tracking" menu item and its `runUpdateTracking` wrapper are REMOVED (the user will never update tracking outside a study session). **UPDATED 2026-10-24 (app-derived tracking — the op-emitter is CHAT-ONLY now):** app-driven reviews (Aided / Unaided / Weakness-Focused) no longer call /updateSRS — Mark as Complete derives the update in-app via `tracking:derive-update` (no AI); the user reviews/edits the Edit Tracking form before Save. â€” The `tracking:request-ops` channel + its preload bridge + the main-process handler are KEPT for the non-review paths — do not remove them. | `renderer/js/renderer.js` (the review's final phase â€” `runUpdateTracking` is GONE as of 2026-10-05) + `electron/main.js` `tracking:request-ops` |
| 53 | Topics panel: due-for-today only; NO "Update SRS" button on cards | same `renderTopicsPanel` |
| 54 | Note panel "Send to AI" converts rich text â†’ markdown; chatbox NEVER narrows | same |
| 55 | Stage 1 viewer for `format: 'stage1'` topics | same |
| 56 | OpenRouter API key via Electron `safeStorage` (DPAPI) | `electron/services/openrouter.js` `loadKey` + `saveKey` |
| 57 | OpenRouter model catalog via `GET /api/v1/models` | same `listModels` |
| 58 | Settings modal preserves all settings; z-index 100 | `renderer/index.html` + `main.css` |
| 59 | Background image picker â†’ base64 data URL | `renderer/js/renderer.js` + `electron/main.js#app:read-image-data-url` |
| 60 | Theme color extraction (64Ã—64, 1.7Ã— brighten) | same |
| 61 | Default background: solid zinc-gray `#18181b` (NOT black) | `renderer/styles/main.css` `--mst-bg` |
| 62 | Data layer: structured JSON files (NOT better-sqlite3) | `electron/services/sqlite.js` |
| 63 | Topics NOT in data layer (tracking doc v3 is single source of truth) | same |
| 64 | Per-job topic isolation (`jobId` + `topicName` in every payload) | `electron/services/chrome-ai-studio.js` + `notes-generator.js` |
| 65 | Home screen: indicator pill + central topics panel (no notches, no central chat) | `renderer/index.html` + `renderer/styles/main.css` |
| 66 | MST menu opens on hover of top pill, separate frosted panel | `renderer/js/renderer.js` + `main.css` |
| 67 | Topic ordering: SRS urgency first (overdue > due today > new), alphabetical within. **UPDATED 2026-10-21 (user request):** the home-screen columns sort by SESSION TYPE first (Aided → Unaided → Weakness-Focused → the New Topics catch-all) and then by the TRACKING DOC's order — so the Unaided reviews always sit above the Weakness-Focused ones in the right-hand column. The card no longer shows the course + semester line (the topic name and the tags carry it) | same `renderTopicsPanel` (+ `sessionTypeRank()`) |
| 68 | Two-column topic card layout (CSS grid, 600px breakpoint) | `renderer/styles/main.css` |
| 69 | v3 doc per exam (no Block), one ## section per topic, UUID id, fenced srs + notes | `electron/services/file-organizer.js` |
| 70 | Per-job AI Studio tab pool (B-101); LRU eviction cap at 3 (2026-09-08: eviction only closes IDLE tabs â€” a mid-flight tab (waiting for the user's Send or streaming the doublecheck) is NEVER evicted; the registry may temporarily exceed 3 until a tab frees up) | `electron/services/per-job-tab-registry.js` `evictOldestTabIfAtCapacity` + `chrome-ai-studio.js` `runWorkflow` (busy/idle marking) |
| 71 | On-disk download verification (B-102): dismiss unseen-dot ONLY after file verified on disk. **UPDATED 2026-09-17:** the dot is dismissed by title â€” SAFE because the dedup pre-pass (contract #92) guarantees every unseen artifact title is unique before any download starts | `gnb-tab.js` `gnbDismissArtifactDot` |
| 72 | Radar sweep auto-converts .pptx/.docx to PDF (Phase A, B-103) | `electron/services/transcript-watcher.js#convertDoc` + `services/doc-converter.js` |
| 73 | AI Studio stays visible + GNB prep skipped on denial (B-104) | `electron/services/chrome-ai-studio.js` `denialSeen` |
| 74 | Verified-clean reversal resumes GNB prep + minimize (B-108) | same `verifiedClean` |
| 75 | Post-stream denial DELTA-based detection (B-105) | same |
| 75a | Chrome window maximized at boot via GNB-tab fallback (B-106) â€” `setChromeWindowState` falls back to `gnbClient`+`gnbTab` when the module singletons AND the per-job registry are empty (fresh boot, Phase D removed the bootstrap tab) | same `setChromeWindowState` |
| 75b | No window controls during `/doublecheck` stream (B-107) â€” NO `Page.bringToFront()` fires between `sendDoublecheck` and the doublecheck stream closing; `restoreChromeWindow()` is the ONLY legitimate window-restore point, fired inside `if (dblStreamClosed)` | same `restoreChromeWindow` |
| 76 | WS-aware reconnect on denial-recovery WS drop (B-110) | same `reconnectAfterWsDrop` |
| 77 | Generic `withWsReconnect` + tmCommand WS-aware wrapper + setChromeWindowState retry + `MST_FORCE_DENIAL` test driver (B-111) | same |
| 78 | Studio panel "Delete Slide Deck?" confirm-button selector (B-112) | same `gnbDeleteArtifactsFromStudio` |
| 79 | Edit Tracking modal is the user's one path to edit tracking state (B-97) | `renderer/js/renderer.js` `openEditTrackingModal` |
| 80 | AI sees topic state as natural language (B-95) | `electron/services/file-organizer.js#renderTopicStateForAi` |
| 81 | AI returns ops, not full state (op-emitter, B-96) | same `#applyOpsToTopic` |
| 82 | Notes append is immediate, not after artifact phase (B-83) | `electron/services/notes-generator.js` `stepAppend` |
| 83 | Notes-append writes INTO existing section fence (B-98) | same + `withDocLock` |
| 84 | Auto-start on login (OFF by default, configurable) | `electron/main.js` `app.setLoginItemSettings` |
| 85 | Tray icon: programmatic SVG heart (16Ã—16); real icon deferred | `electron/main.js` `createTray` |
| 86 | AI Studio model split (REWRITE COMMIT 9, user mandate 2026-09-06): real usage uses the user's chosen model (Gemini Pro Latest by default) â€” the app NEVER forces/overrides it; TEST runs (real-run + any AI Studio driver + manual `electron .` verification) MUST use `Gemini Flash Latest` | `renderer/js/renderer.js` `#at-notes-model` + `scripts/test/cases/real-run.js` `setNotesModel('Gemini Flash Latest')` |
| 87 | AI Studio sends the prompt ONLY when the user sends it (REWRITE COMMIT 9): the app injects files + types the prompt, then waits for the user to press Send (no auto-Run). On ANY denial (even a user-sent prompt), hold off + wait for the user to successfully start a generation, then continue â€” never auto-send or auto-retry. **UPDATED 2026-09-17 (Test12):** the denial-after-Send path is now WIRED â€” the page-side `aiStudio.waitForManualRun` returns `DENIAL_DETECTED` when a FRESH denial phrase appears at the Stop-button moment (count INCREASED vs the wait-start baseline), and the orchestrator holds off (B-29) + waits for the user to retry manually before continuing. The clean-path `waitForInitialStreamClose` returning `ERROR_PERMISSION`/`ERROR_INTERNAL` is a SAFETY NET that also enters the denial recovery (set `denialSeen`, focus the tab, wait for the user's manual retry) â€” a denied generation can NEVER reach `/doublecheck` (Test12's exact failure: the app sent `/doublecheck` on a page where the conversation never started, the tab stayed on `new_chat`, and the job was abandoned) | `mst-automation.user.js` `aiStudioSetupAndRun` returns `PROMPT_READY`; `aiStudioWaitForManualRun` returns `DENIAL_DETECTED` on a fresh count increase; `chrome-ai-studio.js` `waitForManualRun` + `recoverFromDenial` returns `WAIT_FOR_MANUAL` + the readiness-queue `DENIAL_DETECTED` branch + the clean-path `waitForInitialStreamClose` safety net |
| 88 | On PROMPT_READY + every other manual-run wait, the app brings the per-job AI Studio tab to the front via CDP `Page.bringToFront` BEFORE the wait (REWRITE COMMIT 10, 2026-09-06). Ensures the user sees the correct tab when they press Send / retry. Per-job isolation: the `tabId` logged matches the job's per-job registry entry | `chrome-ai-studio.js` `focusAiStudioTabForManualRun()` â€” called at 4 sites: PROMPT_READY (initial), post-recovery WAIT_FOR_MANUAL, B-109 THINKING-TURN fast-fail, PHASE E new-denial mid-stream |
| 89 | The source deletion respects in-flight jobs (REWRITE COMMIT 10, 2026-09-06; UPDATED 2026-09-09; **UPDATED 2026-10-06 â€” EXACT match**): GNB prep NO LONGER deletes any sources â€” the deletion moved to the artifact sweeper, which deletes a topic's source ONLY AFTER all its artifacts are downloaded + deleted from the Studio panel. The page-side `gnbDeleteTopicSource(topicName)` (singular) deletes ONLY the source whose title EQUALS the topic name (case-insensitive, trimmed â€” **never** a substring match); `gnbDeleteTopicSources(onlyTopicName)` in `gnb-tab.js` accepts the same optional parameter (legacy no-arg = delete all except System Instructions). **2026-10-06 (the Renal I/II prefix-collision bug):** the old substring match (`title.includes(onlyStr)`) deleted the WRONG topic's source whenever one topic's name is a prefix of another â€” seen live 2026-10-05 19:50:22: cleaning up "Renal Disease Correlates I" ALSO deleted "Renal Disease Correlates II"'s source (the log said "Deleted 2 topic-notes source(s)" for a topic that has one) while Renal II's artifacts were still generating, destroying the input to an unfinished job and leaving its AI Lecture folder empty. All topic-name-vs-source-title comparisons are now EXACT (`===`): `gnb-tab.js` `gnbDeleteTopicSources` (the delete filter AND its `countMatching` verify helper), `mst-automation.user.js` `gnbDeleteTopicSource` (delete) + `gnbDeleteTopicSources` (preserve), `gnb-preload.js` `findMstTopicSourceCards` (preserve). An exact match can only fail to delete (a lingering source â€” safe), never delete the wrong one. Guarded by `scripts/test/cases/artifact-studio-delete.js` (the prefix-collision check, proven non-vacuous: the regex matches all four pre-fix `.includes(` patterns) | `mst-automation.user.js` `gnbDeleteTopicSource` + `electron/services/gnb-tab.js` `gnbDeleteTopicSources(onlyTopicName)` + `electron/services/artifact-sweeper.js` `downloadMissingArtifacts`/`downloadMissingArtifactsHardcoded` |
| 90 | The `/create_lecture` command embeds the lecture count (`/create_lecture <topic> with N lectures`) (REWRITE COMMIT 10, 2026-09-06). The GNB AI prefers the explicit count over parsing the source notes. `numLectures` travels: renderer Add Topic form â†’ `gen:create-job` â†’ job â†’ `runWorkflow` payload â†’ orchestrator. `parseExpectedLectureCount` (renamed from `parseExpectedSlideCount` 2026-09-17) prefers `payload.numLectures`, falls back to notes parsing only when missing. GNB_Instructions.md bumped to v1.5 (2026-09-17: `/create_lecture` now generates N audios + N slide decks â€” one audio per lecture â€” all Default length). **UPDATED 2026-09-11:** the page-side topic-segment check in `gnbTriggerArtifact` now STRIPS the "with N lectures" suffix before comparing to `currentJob.topicName` â€” the check was written when the command was just `/create_lecture <topic>`, so once per-job isolation was restored (contract #97, 2026-09-11) every command aborted with TOPIC_MISMATCH (expected "Test1", found "Test1 with 1 lecture", seen live 2026-09-11 8:33pm). The main process also now FAILS the job immediately when the page returns a non-OK trigger result instead of running a pointless shimmer wait | `renderer/js/renderer.js` `#at-lecture-count` â†’ `gen:create-job` `numLectures`; `electron/services/notes-generator.js` `createJob`; `electron/main.js` `openAiStudio` hook; `electron/services/chrome-ai-studio.js` `artifactCommand` + `parseExpectedLectureCount`; `mst-automation.user.js` `gnbTriggerArtifact` (suffix-stripping topic check); `AI_Instructions/GNB_Instructions.md` v1.5 |
| 91 | The artifact phase is SHIMMER-ONLY (2026-09-08, user-approved): the notes job verifies the shimmer (the proof that GNB started generating the right number of audio + slide decks), deletes the GNB chat history, and ends. The job is marked DONE at shimmer PASS (via `onShimmerVerified`) and FAILED at shimmer FAIL (via `onShimmerFailed`). The DOWNLOAD flow is NOT in the job. **UPDATED 2026-09-10 (Bug A):** the "Try again" shimmer retry result is now HONORED â€” a PASSED retry REPLACES the first (failed) result, so a successful retry marks the job DONE (the old code discarded the retry and marked the job FAILED even when the retry passed â€” seen live 2026-09-10 21:11:40). **UPDATED 2026-09-17 (N audios per lecture):** the shimmer DELTA is now N audio shimmers + N slide shimmers (was 1 + N) â€” a topic with N lectures generates N audios + N slide decks | `electron/services/chrome-ai-studio.js` `runArtifactPhase` (truncated) + `setShimmerResultListener`; `electron/services/notes-generator.js` `onShimmerVerified` / `onShimmerFailed` |
| 92 | The artifact sweeper (2026-09-08, user-approved; **UPDATED 2026-09-17 â€” GLOBAL MISSING-SET MATCHING, user redesign**): runs at app start + on the MST menu's refresh button (`artifacts:run-sweep`). It finds the NEXT exam tracker (earliest STRICTLY-future exam date; TODAY counts as past), checks each topic's `AI Lecture/` folder (N audios + N PDFs where N = `numberOfLectures` â€” one audio per lecture, matching the slide decks), skips complete topics, and builds a GLOBAL missing set with part-level detail (`buildMissingSet` â€” which parts of which topics are missing, parsed from the on-disk filenames). The download is ONE pass over the missing set (NOT the old per-topic loop): (1) a DEDUP PRE-PASS (`gnbEnsureUniqueArtifactTitles`) renames duplicate unseen-artifact titles via â‹® â†’ Rename so every title is unique (the old `skipTitles` check matched by title and skipped BOTH of Test2's slide decks after one was downloaded â€” they shared the title "Medical School Tutor" â€” so Test2 never completed and Test3 never started, seen live 2026-09-17 13:02:38); (2) the scan is ARTIFACT-FIRST â€” for each unseen artifact it reads the Traceability prompt to link title â†’ topic + part, and downloads it ONLY if (topic, part, type) is in the missing set; unmatched artifacts are SKIPPED (no download, no delete) and logged (`[MST TM] Artifact scan: SKIPPED`); (3) the artifact is re-found BY TITLE after the prompt dialog closes (a re-render can shuffle the DOM) before the Download click; (4) downloads land in a STAGING dir and verified files are MOVED to the matched topic's `AI Lecture/` folder with the expected name; (5) per-topic cleanup (delete from Studio + delete source) runs when a topic's entry completes. Artifact tracking is PURELY the files on disk â€” the "AI Lecture Source Files:" tracker-doc line is REMOVED **UPDATED 2026-10-31 (OPEN report 22:02 - the mislabelled-part fix): the Traceability read must be PROVEN FRESH (its dialog text CHANGED from the pre-open snapshot) and SETTLED (two identical reads about 120ms apart), accepted only when TWO independent reads agree on (topic, part), and RE-CONFIRMED immediately before the Download click - the part becomes the FILE NAME, so an unproven read is permanent corruption (a stale read saved the Headache Part 2 audio as Part 1.m4a on 2026-10-30, after which the real Part 1 audio was skipped forever). A topic whose remaining unseen artifacts ALL claim parts already on disk (and there are enough of them to cover the missing parts) is logged loudly as `Artifact MISMATCH` and reported to the main log - waiting can never finish it; the topic needs a regeneration or a rename. Guarded by scripts/test/cases/artifact-sweep-traceability.js.** | `electron/services/artifact-sweeper.js` `runSweep` + `buildMissingSet` + `downloadMissingArtifacts`; `electron/services/gnb-tab.js` `gnbEnsureUniqueArtifactTitles` + `gnbScanAndMatchArtifacts`; `electron/main.js` boot trigger + `artifacts:run-sweep` IPC; `renderer/js/renderer.js` `pill-refresh` |
| 93 | The sweep is guarded against in-flight jobs (2026-09-08): it never opens GNB while an active job is mid-flow (the GNB tab is shared). A refresh during an in-progress sweep is a no-op. **UPDATED 2026-10-04 â€” THE GUARD MUST COVER THE WHOLE WATCH LOOP, NOT JUST THE ENTRY (the Test9/Test10 incident):** the contract was correct but the implementation had a hole. The "never touch GNB while a job is running" check existed at the sweep's ENTRY and once per artifact in the AGENT download loop, but NOT inside `downloadMissingArtifactsHardcoded`'s watch loop â€” which is INDEFINITE by design (contract #43). **A guard checked once at the entry of an endless loop is worthless**: the 2026-10-03 boot sweep started with zero jobs (entry check passed), Test9 launched 106 seconds later, and the loop's 60s page refresh reloaded NotebookLM at 22:58:05 (killing Test9's artifact phase with "Inspected target navigated or closed") and again at 22:59:11 (destroying Test10's brand-new source card, which had appeared with its spinner ON 1.5s earlier â€” the paste then waited 71s / 43 polls for a card that no longer existed and failed `TM_CONTEXT_LOST`). **THE RULE:** "is a job in flight?" is defined in exactly ONE place (`jobsAreBusy()`), and the watch loop stands down ENTIRELY (skips the reload, the refocus, the scan, AND the per-topic cleanup) whenever it returns non-empty â€” re-checking IMMEDIATELY BEFORE each timed page action, because a job can start during the 10s sleep. The stand-down is BOUNDED (10 min, then one warning) so a hung job cannot park the sweeper forever, and the refresh/refocus timers are RESET on resume so the page is never reloaded the instant the last job finishes (the same bug moved). Test: `scripts/test/cases/artifact-sweep-job-guard.js` (5 checks, source-level, no app â€” proven non-vacuous: 5/5 fail against the pre-fix source) | `electron/services/artifact-sweeper.js` `jobsAreBusy()` (the single definition) + `runSweep` (sweepInProgress flag) + `downloadMissingArtifacts` (entry guard) + `downloadMissingArtifactsHardcoded` (per-iteration stand-down + pre-action re-checks) |
| 94 | GNB prep is MINIMAL + runs at start (2026-09-09, user-approved): the prep opens the notebook + verifies the System Instructions version ONLY. NO source deletion (moved to the artifact sweeper) and NO "Copied text" dialog (opened on demand at paste time). The prep runs at `start()` while the window is minimized. **UPDATED 2026-09-17 (GNB-first ordering, Test10/Test11):** `start()` no longer short-circuits on `chromeController.isRunning()` (which is true the moment Chrome SPAWNS â€” long before the CDP endpoint, the GNB tab, and the GNB prep are done). A second job's `runWorkflow` used to bypass the in-flight launch+prep, open its AI Studio tab early, and GNB prep's own `bringToFront` then stole the focus (seen live 2026-09-17 10:46:02-13: Test11's tab opened at 03.573, GNB prep stole focus at 04.805). `start()` now shares the in-flight `_startPromise` (which includes GNB prep) and returns `true` only after a FULLY-completed start (the `_started` flag, reset in `stop()`). Every `runWorkflow` therefore waits for GNB prep, so the first AI Studio tab opens + is focused for the user's Send only after GNB is set up | `electron/services/chrome-ai-studio.js` `runGnbPrepAtStart()` + `start()` (the `_started` flag) |
| 95 | Window-minimize sequence (2026-09-09, user-approved): Chrome opens MINIMIZED; GNB prep runs while minimized; the per-job AI Studio tab is focused for the manual Send; after the Thinking block appears WITHOUT a denial, the window minimizes again WITHOUT switching back to GNB. A second job opens a new AI Studio tab in the same window (no window-state churn) | `electron/services/chrome-ai-studio.js` `start()` (minimize) + `runWorkflow` (minimize-after-Thinking) + `focusAiStudioTabForManualRun` |
| 96 | Chrome closes immediately when all jobs are done (2026-09-09, user-approved): when the LAST active job reaches a terminal state (done/failed/cancelled), the notes-generator fires `setAllJobsDoneListener` and main.js calls `chromeAiStudio.stop()`. The artifact sweeper also closes Chrome after its download pass when no jobs are active | `electron/services/notes-generator.js` `setAllJobsDoneListener` + `notifyAllJobsDone`; `electron/main.js` wiring; `electron/services/artifact-sweeper.js` `downloadMissingArtifacts` |
| 97 | GNB two-queue serialization (2026-09-09, user-approved): the GNB tab is SHARED across jobs, so the notes injection AND the `/create_lecture` trigger are each serialized. QUEUE 1 (notes injection) accepts a topic the moment its notes are extracted; the GNB tab pastes + inserts ONE topic at a time (one Copied text window) and waits for the source to finish processing. QUEUE 2 (create lecture) accepts a topic ONLY after its source finished processing; the queue tail advances only after the FULL shimmer verification PASSED + the chat was deleted, so the next topic's `/create_lecture` is never sent while GNB is still generating the previous topic's artifacts. The shimmer baseline is captured INSIDE queue 2 (concurrent triggers never capture baselines at the same time). FAIL FAST (user decision, option c): a topic whose notes never reached GNB (no tab / prep not ready / paste failed / source never processed within 90s) is marked failed â€” no `/create_lecture` is sent for a topic without a processed source; the boot sweep is the recovery path. **UPDATED 2026-09-10 (Bug C):** a QUEUE 1 or QUEUE 2 CRASH (e.g. the shimmer wait's own page refresh killing the in-flight CDP evaluate â€” "Inspected target navigated or closed") now calls `failJob(...)` so the job reaches a terminal state and Chrome closes; the old code only WARNED, leaving the job stuck in "verifying-artifacts" forever. **UPDATED 2026-09-11 (source-wait false-positive):** the page-side "spinner gone" check in `gnbPasteAndInsert` had a fallback that matched ANY non-System-Instructions source card â€” since contract #89 (2026-09-09) old topic sources are no longer deleted before each run, that fallback matched OLD cards (no spinner) and returned TRUE on poll #1 at 0ms, so `/create_lecture` was sent while the new source was still processing (GNB's AI then said it "could not find the notes" â€” the user's exact bug, confirmed live 2026-09-11). The check now waits ONLY for the NEW card (title matches the first line of the pasted notes AND the title was not present before the paste) and for its processing indicator (`mat-spinner`, `mat-progress-spinner`, `[role="progressbar"]`, `[class*="spinner"]`, `[class*="loading"]`) to disappear. The `gnb.pasteAndInsert` and `gnb.triggerArtifact` payloads now carry `jobId` + `topicName` (per-job isolation B-100 restored â€” the page-side topic-mismatch protections are active again). **UPDATED 2026-10-23 (case-insensitive first line):** the paste's first-line-vs-topicName check in `gnbPasteAndInsert` now compares CASE-INSENSITIVELY (the exact words still required) — aligned with the main-process `ensureNotesStartWithTopic` normalizer (already case-insensitive) and contract #89's "exact, case-insensitive, trimmed" standard. Before this, a topic whose notes began with the topic name in a different case (2026-10-23, "Osteopathic Considerations in Renal") passed every other gate and then aborted the paste with TOPIC_MISMATCH, so its AI Lecture was never generated (the user saw GNB open and then do nothing). | `electron/services/chrome-ai-studio.js` `enqueueGnbNotesInjection` + `enqueueGnbCreateLecture` (Promise-tail queues) + `runWorkflow` GNB step + `runArtifactPhase` (moved INSIDE queue 2) + `mst-automation.user.js` `gnbPasteAndInsert` (new-card-only wait) |
| 98 | AI Studio READINESS QUEUE (2026-09-09 prompt-ready focus queue â†’ 2026-09-16 readiness queue, user-approved): the ENTIRE readiness sequence â€” tab open, setupAndRun, PROMPT_READY, wait-for-Send, thinking-turn, and the denial recovery â€” is ONE serialized queue item (`enqueueAiStudioReadiness`). Only ONE tab is ever mid-setup or waiting-for-Send at a time, so the user can never press Send on a second primed tab (the exact failure seen live 2026-09-16 14:05:03 â€” Test2's waitForManualRun started after the user had already sent on Test2's tab, so it waited for a NEW manual run that never came and the doublecheck was never sent). The queue HALTS until the user sends the prompt AND the Thinking block appears WITHOUT a denial; only then does it move to the next tab. The TAB OPEN is part of the queue item (2026-09-16 user request â€” a second topic's tab must NOT appear while the first is waiting for Send; seen live 15:06:50 Test4's tab opened while Test5 waited). `activePromptReadyWait` tracks the tab being readied / waiting for Send so denial-recovery focus calls for a DIFFERENT job skip the window raise. The `aiStudio.waitForManualRun` page command accepts `treatRunningAsSent` (2026-09-16): on the normal PROMPT_READY path it is `true` â€” a running generation at wait start means the user ALREADY pressed Send, so the wait returns `GENERATION_STARTED` immediately instead of waiting for a NEW manual run; the denial-recovery sites keep the default `false` (the app's own resend must stop before watching for the user's manual retry). **UPDATED 2026-09-17 (GNB-first ordering):** the first AI Studio tab opens ONLY after `start()`'s GNB prep completes â€” `start()` shares the in-flight `_startPromise` (which includes GNB prep) instead of short-circuiting on `isRunning()`, so every `runWorkflow` (and thus the readiness queue item that opens the tab) waits for GNB setup. **UPDATED 2026-09-17 (Test12 â€” DENIAL_DETECTED):** the page-side `aiStudio.waitForManualRun` now returns `DENIAL_DETECTED` (instead of `GENERATION_STARTED`) when a FRESH denial phrase appears at the Stop-button moment (count INCREASED vs the wait-start baseline). The queue item handles it: set `denialSeen`, focus the tab, wait for the user's manual retry (a second `waitForManualRun` with the default `treatRunningAsSent=false`), wait for the retry's stream to close (DELTA check), flip `verifiedClean` on a clean close, then return `GENERATION_STARTED` so the post-queue think-turn gate runs | `chrome-ai-studio.js` `enqueueAiStudioReadiness` + `activePromptReadyWait` + `openAiStudioTab` (called INSIDE the queue item) + `focusAiStudioTabForManualRun` (guard) + the `DENIAL_DETECTED` branch in the queue item + `mst-automation.user.js` `aiStudioWaitForManualRun(timeoutMs, { treatRunningAsSent })` (returns `DENIAL_DETECTED` on a fresh count increase) |
| 99 | Extraction is Edit-button-only (2026-09-09, user-approved): the notes are ALWAYS extracted by clicking the Edit button on the DOUBLECHECK turn and reading the `ms-autosize-textarea` data-value. The â‹® "Copy as markdown" fallback and the `.model-prompt-container` DOM-scrape fallback are REMOVED (both broken: the menu never writes the clipboard, and the scrape reads the prompt, not the response). If the Edit button cannot be found after a ~15s patient retry, the app hard-refreshes the AI Studio tab (CDP `Page.reload` + re-inject) and re-looks for the DOUBLECHECK turn by the exact end sentence (`DOUBLECHECK_MARKER`). Only if the Edit button STILL cannot be found for the doublecheck notes specifically does the job fail. **UPDATED 2026-09-17 (Test10/Test11 â€” the thinking-block turn bug):** AI Studio renders the model's THINKING BLOCK as a SEPARATE `ms-chat-turn` (class `thought-activity-host`) whose own `.model-prompt-container` text CONTAINS the marker sentence (the AI drafts the ending in its reasoning) and which has NO Edit button (only Rerun + Open options). The old finder (`turn.querySelector('.model-prompt-container')` + `includes()`) matched that thinking turn â†’ `EDIT_BUTTON_NOT_FOUND` (seen live 2026-09-17 10:47:16-50, Test10). The finder now: (a) excludes turns containing `ms-thought-chunk`; (b) requires the marker at the END of the turn's text (whitespace-normalized, optional trailing period â€” the response ends with it, the thinking block has it in the middle); (c) prefers the LAST matching turn; (d) skips turns whose `.turn-content` is empty (AI Studio virtual-scrolls out-of-view turns out of the DOM); (e) the caller verifies the Edit button. On failure the log dumps per-turn diagnostics (id, thought flag, Edit presence, rendered flag, marker position) + the matched turn's OuterHTML (truncated). **UPDATED 2026-09-17 (Test13 â€” the response-turn find now has the same ~15s patient retry as the Edit button):** the doublecheck stream can "close" while the response is still rendering / virtual-scrolled out (empty `.turn-content`), so the old finder returned `NO DOUBLECHECK RESPONSE turn found` instantly and the job failed with 0 notes (seen live 2026-09-17 11:37:34, Test13: the response turns had edit=true but rendered=false, and the marker was only in the MIDDLE of a thinking turn). The finder now re-scans the turns every 1s for up to ~15s before giving up (the failure log says "after the patient retry"). `aiStudio.waitForDoublecheckDone` was ALSO tightened to match the finder: it returns true only when the marker is at the END of a NON-THINKING turn whose `.turn-content` is non-empty â€” a presence check alone can fire while the response is still rendering, starting the extraction too early | `mst-automation.user.js` `aiStudioCopyAsMarkdown` (returns `'EDIT_BUTTON_NOT_FOUND'`; the response-turn find has a ~15s patient retry) + `aiStudioWaitForDoublecheckDone` (marker-at-END + rendered-turn requirement) + `chrome-ai-studio.js` `hardRefreshAiStudio` + the extraction call site |
| 100 | Google-login gate on the first tab (2026-09-09, user-approved): if the FIRST tab (GNB) lands on Google's sign-in page (`accounts.google.com/*` â€” the shared MST profile is logged out), `start()` WAITS (user-driven, indefinite â€” same contract as the D2L login wait and the manual Send wait) for the user to complete the login BEFORE returning. Because the notes-generator awaits `start()` before it calls `openAiStudioTab()`, the AI Studio tab is NOT opened until the login completes â€” the user's exact request ("if the first tab detects Google is not logged in, the app should not open the next tab until I do log in"). The window is brought to the front + restored so the user can log in; the wait polls the GNB tab URL every 2s until it leaves `accounts.google.com` (or the tab navigates to the notebook) | `electron/services/chrome-ai-studio.js` `start()` (login-gate wait block) |
| 101 | Native menu bar removed (2026-09-10, user-approved): the default File/Edit/View/Window/Help menu is removed via `Menu.setApplicationMenu(null)` in `createMainWindow()`. The app's own pill menu (Add Topic, Track New Exam, Settings) replaces it. Text copy/paste in fields is unaffected | `electron/main.js` `createMainWindow()` |
| 102 | Fullscreen on app focus (2026-09-10 taskbar-hide â†’ **REPLACED 2026-09-17 with fullscreen, user-approved; UPDATED 2026-09-17 â€” manual control**): the app enters FULLSCREEN at START (ready-to-show) and whenever the window is focused â€” Windows natively hides the taskbar for fullscreen windows (no registry change, nothing global to restore). On close/quit the window leaves fullscreen and the taskbar reappears. **UPDATED 2026-10-21 (user-approved):** on BLUR the app now STAYS fullscreen — leaving fullscreen resized the window, and the resize rebuilt the review's slides and content, which is what made the screen "reset" (the slides jumped back to the top and the questions disappeared). Windows shows the taskbar of whatever app is in the FOREGROUND, so nothing is lost by staying fullscreen in the background. **MANUAL CONTROL (2026-09-17):** the pill menu's â›¶ button toggles the WINDOW's native fullscreen via the `window:toggle-fullscreen` IPC (the old HTML5 document fullscreen API did nothing visible because the window is already native-fullscreen). Once the user manually leaves fullscreen, `manualFullscreenExit` is set and the focus handler STOPS forcing fullscreen â€” the user's choice wins until they re-enter fullscreen (which clears the flag) or restart the app. The app no longer leaves fullscreen on blur at all (2026-10-21), so the `leavingForBlur` guard is no longer reachable from that path — every remaining fullscreen exit is a USER action and pauses the auto-fullscreen. The OLD approach (2026-09-10) flipped the GLOBAL Windows "Automatically hide the taskbar" setting (`StuckRects3` â†’ `Settings` byte 12) and restarted explorer.exe on every focus change; it was destructive â€” a hard kill (taskkill /F, crash, power loss) left the taskbar hidden with no app running to restore it (seen live 2026-09-17: the user's taskbar stayed hidden after the app closed), and the app window did not expand to fill the freed space (a black strip remained). The fullscreen approach has neither problem and needs no admin/elevation. The window-state saver uses `getNormalBounds()` when fullscreen so the saved size is the pre-fullscreen size. **CUSTOM TITLE BAR (2026-09-17, contract #110):** the native Windows title bar is REMOVED (`frame: false` on the main BrowserWindow) â€” the app's own glassy window-controls pill (`#window-controls`, top-right) handles minimize / fullscreen / close, and the top indicator pill (`#top-pill`) is the window's drag handle (dragging while fullscreen exits fullscreen first via `window:prepare-drag`; double-clicking toggles fullscreen). Test case: `scripts/test/cases/taskbar.js` (log-watcher-only â€” verifies "entering fullscreen" on start/focus and that no "Taskbar:" lines remain) | `electron/main.js` `ready-to-show` â†’ `setFullScreen(true)` (start) + `mainWindow.on('focus')` â†’ `setFullScreen(true)` (unless `manualFullscreenExit`) + `on('blur')`/`on('close')`/`app.on('will-quit')` â†’ `setFullScreen(false)` + `on('enter-full-screen')`/`on('leave-full-screen')` (the `manualFullscreenExit`/`leavingForBlur` flags) + `ipcMain.handle('window:toggle-fullscreen')` + `saveWindowState()` (`getNormalBounds()` when fullscreen); `electron/preload.js` (`window:toggle-fullscreen` in ALLOWED_INVOKE + `window.mst.window.toggleFullscreen()`); `renderer/js/renderer.js` (`#pill-fullscreen` â†’ `window.mst.window.toggleFullscreen()`) |
| 103 | Stage 1 lecture viewer (2026-09-10, user-approved; **UPDATED 2026-09-16**; **UPDATED 2026-09-17 â€” N audios per lecture**): clicking a topic card whose SRS session type is `Stage 1` (`srsState.nextSessionType === 'Stage 1'` â€” the field the Add Topic form + Edit Tracking modal actually write) opens a glassmorphic presentation viewer that replaces the topics panel. The old `format === 'stage1'` gate was REMOVED â€” `format` was read from `s.meta.format`, a field NO code ever wrote, so every topic's `format` was `''` and the viewer could never open (the 2026-09-13 stage1-format-gate repro; seen live again 2026-09-16 on Test4/Test5). One PDF page renders as one slide (multi-lecture topics concatenate Part 1..N back to back into one continuous slideshow), scaled to fill the window while preserving the page's aspect ratio with comfortable padding. The AI Lecture audios (.m4a â€” one per lecture, `stage1:get-lecture-files` returns the `audios` array sorted by part) play through an HTML5 `<audio>` element; the viewer swaps to the next deck's audio when the slide counter enters that deck (audio K â†” deck K), resuming playback across the switch. Spacebar / right-half click â†’ next slide; left-half click â†’ previous. Left/right arrow keys skip Â±10s; the Play/Pause media key toggles playback. An X button (top-right) returns to the topics panel. All other session types do nothing yet (built later). **PILL/PLAYER RESTRUCTURE (2026-09-16, user-approved):** the indicator pill NEVER morphs away â€” hovering it opens a SEPARATE player panel (`#pill-player`, `.open` class) just below the pill (JS sets its top to the pill's bottom + 12px). The MST menu opens on HOVER of the player's down-arrow and positions itself below the PLAYER panel (measured live); the speed popover opens DOWNWARD (below the Speed button) so it never cuts off at the top. ALL floating surfaces (pill, player, speed popover, MST menu) share ONE 150ms close timer â€” the mouse leaving every surface closes them all together. The slide counter lives IN the pill (`#pill-slide-counter`, battery Â· audio time Â· slide counter Â· clock, uniform 10px gap, pill padding trimmed to 7px 12px); the bottom counter chip is REMOVED. The slide stage is sized BY JS to the slide's exact PDF aspect ratio (largest fit in the viewer minus 48px per side) and a window resize re-renders (no squish). The viewer's glass matches `#home-topics-panel` exactly. The X button is never highlight-able (`tabindex="-1"` + mousedown preventDefault + outline suppression) | `renderer/js/renderer.js` `isStage1Topic()` + `openStage1Viewer()` + `closeStage1Viewer()` + the Stage 1 module + the unified pill-hover block; `renderer/index.html` (pill + `#pill-player` panel); `renderer/styles/main.css` (`#pill-player`, `.pill-speed-popover`, `#stage1-viewer`); `electron/main.js` `stage1:get-lecture-files` + `files:read-file-bytes`; `renderer/vendor/pdf.min.js` (vendored PDF.js) |
| 104 | Red "No AI Lecture" tag (2026-09-10, user-approved; **UPDATED 2026-09-16**): Stage 1 topic cards (identified by `isStage1Topic()` â€” `srsState.nextSessionType === 'Stage 1'`) whose AI Lecture files are missing show a red tag identical in shape to the green "New Topic" tag, reading "No AI Lecture". Clicking it logs only (it is not an action button â€” the card click itself decides what to do) | `renderer/js/renderer.js` `renderTopicsPanel()` (the `.topic-badge.no-ai-lecture` span, gated by `isStage1Topic()`) + `renderer/styles/main.css` `.home-topic-card .topic-badge.no-ai-lecture` |
| 105 | Panopto window shows itself on a non-video page (2026-09-12, user-approved): if the hidden Panopto window lands on a URL without a video id/tid (e.g. the school SSO login redirect), the preload asks the main process to SHOW the window (after a 5s grace so normal fast redirects to the video page don't flash) so the user can log in. Once shown, the downloader waits INDEFINITELY for the video page (the user drives the pace â€” same contract as the D2L login wait); when the video page is reached, the window hides again and the download proceeds silently. The old behavior kept the window hidden for the full 60s poll and then gave up â€” pointless when the page is a login page (seen live 2026-09-12 5:49 PM: the window sat on login.microsoftonline.com for 60s and no download started) | `electron/panopto-preload.js` `initPanoptoWhenReady` (the `panopto:show-window` send + the indefinite wait once shown) + `electron/main.js` `panopto:show-window` handler |
| 106 | Two-panel settings model browser (2026-09-16, user-approved): the "Browse Models" button opens a SECOND glass panel to the right of the main settings menu â€” the shell widens and the main panel shifts smoothly left, the two panels centering together. The browse panel lists ALL models from the OpenRouter catalog (`openRouter.listModels()`), **sorted alphabetically by name**, with a **search box** (`#set-model-search`) that filters the list live by name/id. Each row has a star button that FILLS with the accent color when clicked, adding/removing that model from favorites. Favorites populate the main panel's "Model Favorites" list ONLY from star clicks â€” the catalog NEVER auto-adds models (the old behavior auto-added the first 20 on key save; that auto-call is REMOVED). The browse panel has its own âœ• that collapses back to the single menu; the main panel has NO âœ• â€” the Done button closes the menu (user request 2026-09-16). The Google Docs Backup option is REMOVED entirely (the `gasSyncEnabled` setting is no longer read or written by the UI; `electron/services/gas-sync.js` remains inert/unwired). All settings persist immediately on change (toggles + selects on `change`, text fields on debounced `input`, API key on blur/Enter, favorites on add/remove) â€” the Done button only closes the modal. The saved OpenRouter API key is RESTORED into the Settings field at boot via the `openrouter:get-key` IPC (the field is type=password, so the key stays masked) | `renderer/index.html` (`#settings-modal` two-panel shell + `#settings-browse-panel` + `#set-model-search` + `#set-model-catalog`), `renderer/styles/main.css` (`.settings-panel`, `.browse-open`, `.model-search`, `.model-catalog`, `.model-row`, `.model-star`), `renderer/js/renderer.js` (`browseModels()`, `renderModelCatalog()`, `toggleFavorite()`, `makeStar()`, `closeBrowsePanel()`, `debouncePersist()`), `electron/main.js` (`openrouter:get-key` handler), `electron/preload.js` (`openrouter:get-key` in ALLOWED_INVOKE + `openRouter.getKey()`) |
| 107 | Stage 1 "Mark as Complete" button + Exit button (2026-09-17, user-approved): the X button in the Stage 1 viewer's top-right is REMOVED. A separate **Exit** button sits to the RIGHT of the top indicator pill, styled EXACTLY like the legacy AutoMST menu's Exit button (red `#ff4757` text, transparent bg, 1px `rgba(255,255,255,0.14)` border, 4px 12px padding, 11px/500 font, radius 12px, letter-spacing 0.5px, hover bg `rgba(255,71,87,0.08)` + border `#ff4757`), and closes the viewer. On the LAST slide a **"Mark as Complete"** button appears BELOW the pill (shifting below the player panel when it is open), same shape but ACCENT-colored (`var(--mst-accent)`), and HARDCODES the Stage 1 tracking update â€” NO AI involvement and NO confirmation dialog: `performance.level = "Needs Work"` (v7.0 Rule 4: the first Stage 1 session is always Needs Work), `performance.lastSession = today`, `nextReviewDate = tomorrow` (Rule 2/3: interval 1 day), `nextSessionType = "Aided Comprehensive Review"` (Rule 1: after Stage 1 â†’ Aided; the full cycle is implemented in `nextSessionTypeAfter()`), and a session-log OBJECT `{ n, date, type: "Stage 1", level: "Needs Work" }` (Rule 7; the log is an array of objects for ANY session type, deduped by date+type). The update is a READ-MODIFY-WRITE (`completeStage1Session`) that preserves every other srs field + the notes fence. On success the viewer closes and the topics panel refreshes via `topics:changed` (the topic's next review becomes tomorrow, so it drops out of the due-today panel). The button is disabled while the write is in flight (double-click guard) and shows a notification + stays open on failure | `renderer/index.html` (`#stage1-exit` + `#stage1-complete`), `renderer/styles/main.css` (`#stage1-exit`, `#stage1-complete`), `renderer/js/renderer.js` (`positionStage1PillButtons()`, `updateStage1CompleteVisibility()`, the Exit + Mark-as-Complete click handlers), `electron/services/file-organizer.js` (`completeStage1Session` + `nextSessionTypeAfter` + `addDaysIsoDate`), `electron/main.js` (`files:complete-stage1` handler), `electron/preload.js` (`files:complete-stage1` in ALLOWED_INVOKE + `window.mst.files.completeStage1`) |
| 108 | All `/create_lecture` audios are Default length (2026-09-17, user-approved): a topic with N lectures generates N audios + N slide decks (one audio per lecture), and EVERY audio uses Default length â€” Long is NEVER used for a lecture audio. The GNB instructions (v1.5) mandate it; the app's shimmer delta expects N audio + N slide shimmers; the sweeper expects N audios + N slides on disk; the Stage 1 viewer plays the N audios in sequence aligned to the decks | `AI_Instructions/GNB_Instructions.md` v1.5 (`/create_lecture`); `electron/services/chrome-ai-studio.js` `gnbWaitForShimmerVerification`; `electron/services/artifact-sweeper.js` `topicIsComplete` + `downloadOneTopic`; `electron/main.js` `stage1:get-lecture-files`; `renderer/js/renderer.js` Stage 1 module |
| 109 | Quit watchdog (2026-09-17, user-approved): the "Boot: Quitting" line in `mst-app.log` is written at the START of the quit sequence (`app.on('before-quit')`), NOT after the process exits. A shutdown that hangs (a child process that refuses to die, a stuck hidden window, etc.) leaves the process alive with no further log lines â€” a zombie that blocks the exe at the OS level so a new click produces NO boot attempt at all (not even a "lock DENIED" line). Seen live 2026-09-17: the app quit at 4:00:09 pm, clicks at 4:02 pm (pinned taskbar icon) and 4:08 pm (the exe directly in `dist/win-unpacked/`) both did NOTHING with zero log evidence, and only a full restart fixed it. The fix: `before-quit` arms a 10s watchdog timer (`quitWatchdogTimer`) that calls `app.exit(0)` if the process is still alive â€” a hung shutdown can never leave a blocking zombie. The timer is cleared in `will-quit` when the quit completes normally. TEST-ONLY: `test:quit-app` IPC (registered ONLY when `MST_TEST_CDP_PORT` is set) triggers a REAL `app.quit()` so the `zz-quit-watchdog` harness case can exercise the path end-to-end (armed â†’ normal quit completes â†’ no force-exit) | `electron/main.js` (`before-quit` watchdog + `will-quit` timer-clear + `test:quit-app` handler), `electron/preload.js` (`test:quit-app` in ALLOWED_INVOKE + `window.mst.test.quitApp()`), `scripts/test/cases/zz-quit-watchdog.js` |
| 110 | Custom title bar / window-controls pill (2026-09-17, user-approved): the native Windows title bar is REMOVED (`frame: false` on the main BrowserWindow in `createMainWindow()` â€” the hidden AI Studio/GNB/Panopto/D2L windows keep their native frames). A glassy pill (`#window-controls`, top-right, matching the top indicator pill's glass: `rgba(24,24,27,0.5)` + `blur(16px)` + radius 16px) holds three buttons: **minimize** (`window:minimize` â†’ `mainWindow.minimize()`), **fullscreen** (`window:toggle-fullscreen`; the icon swaps expand/compress via the `window:fullscreen-changed` push + the boot `window:get-state` query), and **close** (`window:close` â†’ `mainWindow.close()` â†’ the existing close-to-tray handler, contract #6 â€” the transcript watcher + notification poller keep running; quit via the tray icon). The pill is CLICKABLE-ONLY â€” it is NOT a drag handle. **The top indicator pill (`#top-pill`) is the window's drag handle** (`-webkit-app-region: drag`): on `mousedown` the renderer calls `window:prepare-drag` which exits fullscreen FIRST if needed (the OS will not move a fullscreen window â€” the native title-bar restore-on-drag behavior; the `leave-full-screen` handler sets `manualFullscreenExit`, so auto-fullscreen pauses after a drag) and closes any open menu/player; double-clicking the top pill toggles fullscreen (native title-bar double-click behavior). The top of the app looks EXACTLY as it did in fullscreen â€” no drag strip, no extra chrome. Test case: `scripts/test/cases/titlebar.js` (written 2026-09-17; NOT run this task â€” the user tests manually) | `electron/main.js` (`frame: false` + boot log + `window:minimize`/`window:close`/`window:get-state`/`window:prepare-drag` handlers + `window:fullscreen-changed` sends in the enter/leave-full-screen handlers), `electron/preload.js` (4 new ALLOWED_INVOKE entries + `window:fullscreen-changed` in ALLOWED_ON + `window.mst.window.{minimize,close,getState,prepareDrag,onFullscreenChanged}`), `renderer/index.html` (`#window-controls` pill), `renderer/styles/main.css` (`#window-controls` + `-webkit-app-region: drag` on `#top-pill`), `renderer/js/renderer.js` (button wiring + top-pill mousedown/dblclick + icon sync), `scripts/test/cases/titlebar.js` |

| 111 | Aided Comprehensive Review flow (2026-09-18, user-approved): clicking a topic card whose SRS session type is `Aided Comprehensive Review` (`srsState.nextSessionType === 'Aided Comprehensive Review'`) opens the review â€” TWO topics-panel-styled panels side by side (no cards) with a slim glass phase header. **Phase A (Aided):** the AI streams the [Detailed Notes] summary into the LEFT panel; the slide decks render as a scrollable column in the RIGHT panel (reusing `stage1:get-lecture-files` + PDF.js); the AI returns the summary AND the question set in ONE request, separated by the exact marker `===END OF SUMMARY===` â€” the app streams only the summary and silently buffers the questions (the user must not see them until "Continue to questions"). Buttons: Continue to questions, Regenerate summary, Copy summary. **Phase B (Questions):** ONE combined WYSIWYG document â€” the questions as read-only rich text, each followed by an editable answer area (contenteditable); Submit assembles one numbered message for the AI. **Phase C (Feedback):** the AI's feedback streams into the LEFT panel; the RIGHT panel shows the questions with the user's answers (read-only); a "Show summary and slides" toggle in the header re-reads the aided portion. **Phase D (Complete):** "Mark as Complete" â†’ the app-derived tracking derivation (`tracking:derive-update` — no AI call; the app computes the post-change state and previews the concept rows) â†’ the two panels are removed â†’ the single Edit Tracking panel opens pre-filled â†’ the user edits/confirms â†’ Save writes to the tracker doc (the notes are NEVER touched). The whole session auto-saves (debounced) to a permanent per-topic store (`aided-review-sessions.json`); clicking the topic again offers Resume / Start Over; the session is cleared after Phase D Save. NO audio in Aided reviews. The prompt packaging: system message = OpenRouter instructions v2.2 + the natural-language tracking state (every field) + the notes verbatim + the lecture count; Request 1 = summary+questions (one call, split on the marker); Request 2 = the assembled numbered answers â†’ feedback; Request 3 = /updateSRS â†’ ops JSON | `renderer/js/renderer.js` (the Aided Review module: `openAidedReview`, `startAidedReview`, `renderPhaseA/B/C`, `markAidedComplete`, `resumeAidedSession`, `closeAidedReview`, `populateModelDropdown`), `renderer/index.html` (`#aided-review` shell + `#pill-model-select`), `renderer/styles/main.css` (`.aided-*`), `renderer/js/markdown.js` (the markdown renderer), `electron/main.js` (`tracking:request-ops` + `aided:*` handlers), `electron/services/sqlite.js` (the aided-review-sessions collection), `AI_Instructions/OpenRouter_Instructions.md` v2.2. **UPDATED 2026-10-21 (the user's reports):** the feedback phase's bottom action bar ("Mark as Complete" + "Regenerate Feedback") is ALWAYS in the panel — the live streaming render may no longer replace the panel (it writes into the same `.aided-output` the final render uses) and the final render cancels any pending live render, so a late timer can never orphan the buttons. The "N marked correct by you" line is REMOVED from the scorecard (the card still greys out, still carries its own chip, and the count still travels to the AI). The right panel gains a topic-wide **"Slides" tab** (every slide of the topic) with a search box that matches the words ON the slide AND the concept names mapped to it. |
| 112 | **REWORKED 2026-10-25 (user-approved — the "AI Model Config Settings" report): the homepage/MST-menu model dropdown (`#pill-model-select`) is REMOVED; the preload model control disappeared with it (the Preload All button STAYS).** The review model is now a field of the ACTIVE **AI Configuration** (Settings → Models & AI → AI Configuration, `#set-config-review-model`), beside the **vision model** (`#set-config-vision-model`); each model carries its OWN reasoning effort / temperature / provider routing / max output tokens. The active configuration is the single source of truth: its review model drives every review / preload / quiz (resolved into `state.reviewModel`, mirrored to `settings.reviewModelId`), and its vision model + options are mirrored to `settings.annotationModelId` / `settings.annotationOptions` for the annotation generator. A legacy flat profile migrates on read. (2026-09-18 history: the dropdown listed favorites, restored `settings.reviewModelId`, persisted on change, disabled while streaming.) | `renderer/js/renderer.js` (`configProfiles` / `normalizeConfigProfile` / `activeConfigProfile` / `applyActiveProfile` / `renderConfigProfiles` / `refreshModelSelects` / `saveActiveConfigField` / `persistConfigProfiles`; `populateModelDropdown` now resolves from the config), `renderer/index.html` (the AI Configuration card), `renderer/styles/main.css` (`.config-*`), `electron/services/annotation-generator.js` (passes `settings.annotationOptions`) |
| 113 | Notes are NEVER displayed or edited in the tracking panel (2026-09-18, user-approved): once the notes are written to the tracker doc, nothing in the app edits them â€” only reads. The Edit Tracking modal's notes section is REMOVED, and `writeTopicSection` PRESERVES the existing notes fence when `notes` is `undefined` (the old Edit Tracking Save passed `notes: ""` and silently EMPTIED the topic's notes â€” the 2026-09-17 pre-existing bug). The Aided Review's Phase D Save passes `notes: undefined` so the notes survive | `electron/services/file-organizer.js` `writeTopicSection` (the `notes === undefined` preserve branch), `renderer/js/renderer.js` (the Edit Tracking modal â€” notes section removed + `notes: undefined` on Save) |
| 114 | Unaided Comprehensive Review flow (2026-09-19, user-approved): clicking a topic card whose SRS session type is `Unaided Comprehensive Review` opens the SAME review module as #111, but **type-aware** (`aided.type = 'unaided'`). NO summary/slides step â€” the app shows the shared loading state (heart-pulse SVG + "Generatingâ€¦" + the Model Thoughts block, `renderQuestionsLoading()`) while Request 1 generates ONLY the question set (the v2.7 instructions mandate NO [Detailed Notes], NO `===END OF SUMMARY===` marker for Unaided; the FULL response is parsed as the question set). Then Phase B (questions, one narrow panel) â†’ Phase C (feedback; the "Show summary and slides" toggle is REPLACED by a **"Show slides"** button that swaps the RIGHT panel between questions+answers and the slides â€” LAZY-LOADED on first click, hidden when the topic has no AI Lecture files; the LEFT panel keeps showing the feedback) â†’ Phase D (tracking, unchanged). Session resume, the red Exit button, the model dropdown, Stop/Retry, the stall watchdog, and the first-line verification all work identically. The card tag is "Unaided Review" (purple `stage1` class, unchanged) | `renderer/js/renderer.js` (the review module: `aided.type`, `reviewTypeFor()`, `sessionTypeName()`, `reviewLabel()`, `reviewLogPrefix()`, `renderQuestionsLoading()`, the `startAidedReview` type branch, the `renderPhaseC` "Show slides" branch, `isUnaidedReviewTopic()`, the card-click branch), `AI_Instructions/OpenRouter_Instructions.md` v2.7 (the Unaided branch) |
| 115 | Weakness-Focused Review flow (2026-09-19, user-approved): clicking a topic card whose SRS session type is `Weakness-Focused Review` opens the SAME type-aware review module as #114 (`aided.type = 'weakness'`). Identical flow to Unaided (loading â†’ questions â†’ feedback â†’ tracking), except Request 1 targets EVERY weakness in the log (Resolved + Unresolved) per the Weakness-Focused count rule, and the AI grades with the 25-denominator Weakness-Focused exception. The card tag is "Weakness Review" (orange `weakness` class, unchanged). **Topic Archive terminal state (user decision):** after a Weakness-Focused session (>= Good), v7.0 Rule 1 sends the topic to `Topic Archive` â€” the AI emits `set_next_session_type: "Topic Archive"` + the NEW `clear_next_review_date` op (sets `nextReviewDate` to null). `VALID_SESSION_TYPES` + `VALID_OP_NAMES` in `file-organizer.js` accept both; the Edit Tracking form's `SESSION_TYPES` dropdown includes "Topic Archive"; `isDueForStudy` returns false for archived topics (they never show in the due panel); `sessionTypeTag` shows "Archived" if one is ever rendered | `renderer/js/renderer.js` (the review module type branch + `isWeaknessReviewTopic()` + the card-click branch + `isDueForStudy` archive exclusion + `sessionTypeTag` "Archived" + `SESSION_TYPES`), `electron/services/file-organizer.js` (`VALID_SESSION_TYPES` += "Topic Archive", `VALID_OP_NAMES` += "clear_next_review_date", the new `case` in `applyOpsToTopic`), `AI_Instructions/OpenRouter_Instructions.md` v2.7 (the Weakness-Focused branch) + v2.8 (the Topic Archive value + the `clear_next_review_date` op + the archiving rule) |
| 116 | Preload reviews (2026-09-19, user-approved): a glassy **Preload** button sits in the bottom-right corner of every review-type topic card (Aided / Unaided / Weakness â€” NOT Stage 1, NOT archived). Clicking it sends Request 1 (summary + questions for Aided; questions for Unaided/Weakness) AHEAD of time and parks the parsed result in `preloads.json` (the data layer). Clicking a preloaded topic starts the review INSTANTLY from the stored response â€” no request, no Generating screen. **Card corner priority:** "In-Progress" tag (a saved review session exists â€” saved progress wins) > "Preloaded" tag (a valid preload exists â€” preload wins) > the Preload button. No separate badge â€” the button/tag IS the indicator. **Staleness (all instant + local):** a preload is valid iff (a) `preloadDate` is today (the daily reset â€” `preload:list` prunes previous-day entries whenever the topics panel re-populates: boot, `topics:changed`, â†»), (b) `preload.type` matches the topic's current session type, and (c) the topic's `lastUpdated` is NOT newer than the preload's stored `lastUpdatedAt`. The `lastUpdated` field is bumped on ANY tracking write (`writeTopicSection` is the single choke point) and set at creation (`appendTopicSection`); `appendNotesToSection` does NOT bump it (notes are not tracking). **Click priority in `openAidedReview`:** saved session (Resume prompt) > valid preload (`startAidedReviewFromPreload` â€” no request) > fresh request. **Preload lifecycle:** Start Over clears the SESSION but KEEPS the preload (restarts from it); Regenerate clears the preload; Mark as Complete â†’ Save clears the session AND the preload ONLY after the tracking write is verified (never on the Mark-as-Complete click itself â€” progress can never be lost between the click and the write). The model is stored in the preload but NEVER displayed or used (the current dropdown model drives Requests 2/3). **Extras:** "Preload all due" in the MST menu (serialized, progress notifications), an opt-in "Auto-preload at boot" Settings toggle (`settings.autoPreloadOnBoot`, default OFF), and "Clear preload" in each card's â‹¯ menu | `renderer/js/renderer.js` (the preload engine: `preloadTopic`, `preloadAllDue`, `clearPreload`, `preloadFor`, `loadPreloads`, `loadInProgressSessions`, `startAidedReviewFromPreload`, `formatPreloadTime`; the card corner + Clear-preload menu item; the MST-menu item + Settings toggle wiring + boot hook; the `streamChat` model override), `renderer/index.html` (`#pill-preload-all` + `#set-auto-preload-toggle`), `renderer/styles/main.css` (`.topic-preload-corner` / `.topic-preload-btn` / `.topic-preload-tag`), `electron/services/sqlite.js` (`preloads.json` + `getPreload`/`savePreload`/`clearPreload`/`listPreloads` + `listInProgressSessions`), `electron/main.js` (`preload:list`/`preload:save`/`preload:clear`/`aided:list-sessions` handlers), `electron/preload.js` (the 4 new ALLOWED_INVOKE entries + `window.mst.preload.*` + `aided.listSessions`), `electron/services/file-organizer.js` (`lastUpdated` in `parseSrsSections`/`writeTopicSection`/`appendTopicSection`), `scripts/test/cases/preload.js` |
| 150 | THE MODELS & AI TAB + THE GRANULAR USAGE TRACKER + THE BUDGET-AWARE ADVISOR (2026-10-30, user-approved; the brainstorm report "Models Features Enhancements"). **THE STANDALONE MODELS PAGE IS GONE** - the Model Advisor, Model Watchlist and Usage & Expenses are cards in Settings Models & AI (a quick-jump row anchors them; `switchPage('models')` redirects to the tab; a saved `lastPage='models'` lands on the tab). **EVERY OpenRouter request is recorded with the full granular schema**: identity (modelId, provider slug + display, requestId, requestIndex), classification (kind: review-summary / review-feedback / review-ops / preload / quiz / chat / slide-annotation / slide-coverage; sessionType; topicId and topicName), the nested token breakdown (prompt / completion / reasoning / cache-read / cache-write / total), the nested cost breakdown + the pricing snapshot actually used (formula: (input minus cached) times $prompt + cached times $cache_read + cacheWrite times $cache_write + output times $completion + the per-request fee - reasoning is ALREADY INSIDE completion (proven 2026-10-31 on real charged rows), so it is never added again; stored to 4-decimal cents so a sub-cent request survives), latency (total + first-token + stall), outcome (success + a normalized error {type, code, message, detail}), the exact model config (reasoning effort / temperature / maxTokens / provider routing), and appVersion. **THE PROVIDER IS THE REAL ONE** from OpenRouter's `x-openrouter-provider` response header; the vision rows come from `structuredJsonVision`'s additive `onUsage` which main.js prices from a cached catalog and passes to the advisor's `logUsage`. `getUsageDetailed()` returns every aggregation (model, model x kind, provider, session type, day) + the budget spend; `exportUsage()` emits JSON, CSV or Markdown. **THE BUDGET-AWARE ADVISOR**: `settings.advisorBudget { enabled, period, maxCents, alertThresholdPct }` + ranking mode `budget` - it ranks by how many sessions the budget buys at the user's EMPIRICAL per-request cost (`computeEmpiricalSessionCost`, clean rows only; a model with no history is flagged `projected`), marks `budgetFits` from the RAW quotient (never a rounded 0.95 to 1.0), and falls back to balanced when no budget is enabled. **PROVIDER INTELLIGENCE**: for the top models only, `listEndpointsForModel` fetches the live endpoint catalog and `bestProviderFor` names the cheapest endpoint; a model with no live endpoint data falls back to the catalog top provider (`providerSource`: live, catalog or none). | `electron/services/model-advisor.js` (the granular log + getUsageDetailed / exportUsage / computeCostFromPricing / computeEmpiricalSessionCost + budget mode + bestProviderFor) + `electron/services/openrouter.js` (`listEndpointsForModel` + `x-openrouter-provider` in the done delta + `onUsage` on structuredJsonVision) + `electron/services/annotation-generator.js` (reportVisionUsage) + `electron/main.js` (fetchEndpoints injection + `advisor:get-usage-detailed` / `advisor:export-usage` + the vision `onUsageRecorded` hook) + `electron/preload.js` (the two channels + bridge methods) + `renderer/index.html` (models page/rail removed; three cards added) + `renderer/js/renderer.js` (`modelCostBreakdown` with cache pricing, the enriched `streamChat`, `renderModelsAiTab`, the tabbed usage panel + drill-down + export + SVG chart, the redirect) + `renderer/js/chat.js` (usageMeta chat) + `renderer/styles/main.css` (the MODELS & AI section). **2026-10-31 (user request) - THE PROVIDER + REAL-COST ADDENDUM:** the `x-openrouter-provider` header proved UNRELIABLE (of 962 logged rows the only 2 successful ones were both null), so the serving provider is now resolved from OpenRouter's **`/generation?id=`** record (`provider_name`), which is also the authoritative `total_cost`. The streaming path NEVER waits for it: `done` carries the real charge from `usage.cost` plus the generation id, and a follow-up **`serving`** delta (1-8s later) patches the row in place via the new **`advisor:update-usage`** channel (matched by `requestId`, never a second row). The endpoint catalog response shape was also wrong (`{ data: { endpoints: [...] } }` was read as a bare array and always yielded 0 providers — which silently starved the advisor's cheapest-provider recommendation); it is fixed. The nested `prompt_tokens_details.cache_write_tokens` and `completion_tokens_details.reasoning_tokens` are read (the flat names silently recorded 0). Each row stores the REAL charge beside the modelled estimate, the price snapshot ACTUALLY applied (endpoint prices when known, catalog otherwise, with provider + capturedAt so a provider price change is visible), and effective $/1M in/out. Test: `scripts/test/cases/model-advisor.js` (20 checks, behavioural). **2026-10-31 (third pass):** stopped/failed rows may carry `costUnknown` and are patched by the generation lookup; `pricing.request` is billed; missing cache prices fall back to the prompt rate (`cacheReadSource`/`cacheWriteSource`); `tokens.native` + `tokens.basis` drive the split; `resolvedModelId`, `retryOf`/`attempt`, `providerResponses`, `finishReason`, `upstreamLatencyMs` and `cost.isByok` are stored; the log rotates into `model-usage-archive.json`; `getUsageDetailed` carries reconciliation + retry/429/BYOK counters. |
| 148 | THE TUTOR CHAT (2026-10-22, user-approved): the Chat page (a rail button — the third sheet of the page shell) is a READ-ONLY conversation with the OpenRouter tutor. It streams over the app's EXISTING secure bridge (`openrouter:chat` → `openrouter:stream:<ts>` + `openrouter:abort`), sends its OWN instructions (`AI_Instructions/Chat_Instructions.md` — never the spaced-repetition tutor prompt, so a question never carries the review rules), can ATTACH a topic (its notes + the student's own `user-notes` fence + the tracking state) or attach one of that topic's SLIDES as an image, and uses NATIVE TOOL CALLING (the model asks by name; the API enforces the schema) for THREE READ-ONLY LOCAL TOOLS: `list_topics`, `search_notes` and `read_topic` — the app runs them against the student's own tracker documents and feeds the result back, so the assistant is grounded in the student's material and can answer multi-step questions. **THE FETCHES ARE ENTIRELY AI-CONTROLLED: the app never searches or reads anything on its own initiative.** **There is NO web search, no shell, and no path outside Course_Files.** The lookup budget is 4 per answer, every lookup is shown as an activity card, the oldest turns are compacted LOCALLY when the conversation grows, and the cost meter counts turns, requests, tokens and dollars. The chat NEVER emits tracking operations and NEVER writes a tracker document — it can only offer the student their OWN Edit Tracking form. | `renderer/js/chat.js` (the whole feature) + `renderer/index.html` (the Chat page markup) + `renderer/styles/main.css` (the chat styles) + `AI_Instructions/Chat_Instructions.md` v1.2 + `electron/services/openrouter.js` (`tools` + the `tool_call` delta) + `electron/services/file-organizer.js` (`searchAllTrackerNotes` / `listAllTrackerTopics` / `readTopicMaterial`) + `electron/main.js` (`chat:get-instructions` + `files:search-all-notes` + `files:chat-library`) + `electron/preload.js` (`window.mst.chat` + `window.mst.files.searchAllNotes` / `chatLibrary` + the `openRouter.chat` tools parameter) + `renderer/js/renderer.js` (`window.mstAppBridge` + the `switchPage` chat branch + `streamChat`'s `opts`). Test: `scripts/test/cases/chat.js` |
| 149 | THE SCHOOL-PORTAL BROWSE (2026-10-22, user-approved): the Add Topic form's files and recordings can be filled by browsing D2L and the school's Panopto INSIDE the app. **THE APP NEVER FINDS ANYTHING** — the user browses by hand in the SAME real Chrome that AI Studio uses (the "Browse D2L" / "Find Panopto URL" buttons open a browse tab in the orchestrator's Chrome on the user's own "Default D2L URL" / "Default Panopto URL" — **UPDATED 2026-10-25, OPEN report 09:54**), and the app only (1) **CATCHES** the downloads they start (that Chrome's download folder IS the staging folder — `openBrowseTab` sets `Browser.setDownloadBehavior` — and the main-process browse poll stages each new file with a human name), and (2) **CAPTURES** the address of a recording page: "Find Panopto URL" ARMS CAPTURE MODE, so a persistent "Add Panopto URL" button shows on EVERY page of the browser and captures whatever address the user is on (the old in-app window's "button on the page" worked only on pages that looked like Panopto — the 2026-10-25 report: "it is still not showing anything for the panopto video"; **UPDATED 2026-10-25, OPEN report 10:24 — the button persists on EVERY tab of the browse session** (Panopto opens recording pages in NEW tabs, and a new tab is a new CDP target where the automation script was never injected — the button and the last-clicked-link naming died there. The browse session now tracks every tab the user opens from the browse tab (`browseChildTabs`): the poll's `browseSyncSessionTabs()` attaches + injects the script into each new page target that is not an app-owned tab — not the browse tab, not GNB, not a per-job AI Studio tab; a user's blank tab is skipped until it has a real page — the capture button is armed and its clicks are read across ALL session tabs, the "✓ Added to notes generation" confirmation shows on every session tab, and the last-clicked link is the newest across tabs)). **PER-GENERATION CLAIM + MOVE (2026-10-25, the parallel carry-over fix): each staged file a generation takes is CLAIMED at job creation — moved into `<staging>/claimed/<jobId>/` (`browseStagingSvc.claimFiles`), out of the poll's sight — and the job's `extraFiles` are rewritten to the claimed paths; `notes-generator#runParallelPrep` copies each into the topic folder and DELETES the staging copy (true move: the staging area is only a home until the topic exists; the poll skips `claimed/`, so a leftover download can never be re-offered to the next topic — the user's "it showed the first topic's file" report). `browse:changed` is now pushed only when the browse state actually changed (no more 800-ms form-refresh spam; the poll's unconditional push is gone).** The pre-2026-10-25 behavior — a leftover staged file re-staged for the next topic every poll tick — is the bug this fixes. **THE STAGED FILE'S TEMPORARY PATH IS THE TRACKING TOKEN:** the path joins the SAME "Other Files" list the native file picker fills, so the notes job receives it as `extraFiles` and the existing pipeline copies it into the topic folder the job creates — a file can never land in the wrong topic folder, and nothing has to exist at browse time. The captured address becomes a ROW in the SAME Panopto URL list the job receives, so the capture order IS the part order and the "Number of lectures" follows it. The two views (the selection view and the browse view) show ONE set of lists. **The old in-app Electron school-browser window (the "persist:panopto" partition + its `will-download` staging branch that runs BEFORE the Panopto video path — a course file must never be treated as a video download) is kept DORMANT** (2026-10-25: browsing moved to the real Chrome; the `will-download` branch still guards the Panopto video path). **Chrome stays up while a browse tab is open** (`stop()` skips the kill while `isBrowseActive()`; `closeBrowseTab()` closes Chrome when the browse is over and no notes work is active). The browse tab closes when the generation starts. The D2L login window now re-checks the school session when it closes (the old code always said "not signed in", which parked every job in the "d2l" step forever) | `electron/main.js` (`createBrowseWindow` + `stageBrowseDownload` + the browse IPC handlers + the `gen:create-job` merge) + `electron/services/browse-staging.js` (the staging area) + `electron/d2l-preload.js` (the page's link + "Add Panopto URL" button) + `electron/preload.js` (`window.mst.browse`) + `renderer/js/renderer.js` (the browse view) + `renderer/index.html` (the two address fields). Test: `scripts/test/cases/browse-school-files.js` |
| 151 | THE TRANSCRIPTION TRACKING LEDGER (2026-10-31, user request): every local whisper run appends ONE JSON row to `<userData>/transcription-metrics.jsonl` recording every candidate predictor of runtime — source type (lecture-recording / lecture-recording-archived / ai-lecture-audio / audio-other / other), file name + extension + bytes, exact audio duration (computed from the extracted 16kHz mono PCM WAV), model + engine, ffmpegMs / whisperMs / wallMs, realtimeFactor + speedX, segment/char/word counts, language, cpu count + total memory + platform/arch + appVersion, topic name, transcript path, success/error. The whisper worker runs `verbose=True` so the Node side parses each finished segment's END timestamp against the known duration for a REAL percentage (the tqdm percentage is the fallback) and prints ONE `__MST_RESULT__ {json}` line at the end for the ledger. Append-only, and a metrics failure NEVER breaks a transcription. `transcript:get-metrics` reads it; `transcript:export-metrics` returns CSV for plotting. | `electron/services/transcription-metrics.js` + `electron/services/transcript-watcher.js` (`setTranscribeProgressListener`, `classifyTranscriptionSource`, the metric object + `finishMetric`) + `electron/services/whisper-worker.py` (`--total-seconds`, `verbose=True`, `__MST_RESULT__`) + `electron/main.js` (the two IPC handlers) + `electron/preload.js` |
| 152 | THE NOTES-GENERATION STATUS ON THE TOPIC CARD (2026-10-31, report 08:35): a topic with a job shows a status badge + a thin progress bar — Queued / Preparing download / Downloading N% (Panopto bytes) / Transcribing N% · ETA (whisper segments vs the exact audio duration) / **AI Studio: Generating** (the user-approved MERGE of uploading + generating + extracting) / Waiting for Send (amber) / Saving notes / Generating AI Lecture / Downloading AI Lecture N/M · % (the artifact sweep's live parts-done counter) / Ready (green) / Failed: <stage> (red; the failure detail is the tooltip). Progress ticks PATCH the badge in place (no panel re-render, so scroll is preserved); a change in the SET of statuses re-renders once. Jobs are in-memory; after a restart the durable resumable record still offers Resume, and the badge appears when work starts again. | `electron/services/notes-generator.js` (`progress`, `jobSnapshot`, `failedStageOf`, `setDownloadProgress`, `setTranscribeProgress`, broadcast on every transition) + `electron/services/artifact-sweeper.js` (`sweepProgress` + the progress hook + `getStatus().progress`) + `electron/main.js` (the jobs listener → `gen:jobs-changed`, `gen:list-jobs`, the Panopto `updated` byte counter) + `electron/preload.js` + `renderer/js/renderer.js` (`generationStatusFor`, `buildGenerationBar`, `applyGenerationPayload`, `refreshGenerationBadgesInPlace`, `loadGenerationStatus`) + `renderer/styles/main.css` |
| 153 | SCROLL SPEED SETTING (2026-10-31, report 09:53): Settings → Appearance → Scroll speed (Slower / Normal / Faster; default Slower = 55%). ONE document-level capture-phase wheel handler finds the nearest scrollable ancestor of the pointer's target and scrolls it by delta × factor (deltaMode-aware), then prevents the browser's own scroll so movement is never applied twice. A target with nothing scrollable is left alone (the page rail's own wheel switcher keeps working). Persisted as `settings.scrollSpeed`; `installScrollDamping()` is idempotent and runs at boot + on change. | `renderer/index.html` (`#set-scroll-speed`) + `renderer/js/renderer.js` (`SCROLL_SPEED_FACTORS`, `nearestScrollable`, `installScrollDamping`, `wireSettingsExtras`, the boot restore) |
| 154 | THE FLAT QUESTION DOCUMENT (2026-10-31, report 14:55, user-approved): ALL question surfaces (Aided/Unaided/Weakness Phase B + read-only feedback, the combined review, the Archive Quiz) render as ONE continuous note-panel surface — `.aided-doc` draws the single border/background/padding, `.aided-question-block` is transparent and borderless, and `.aided-answer` is a thin underline area (no box). A nested `.aided-doc` (the combined review's per-topic group) draws nothing. Questions are plain, non-editable text. | `renderer/styles/main.css` (`.aided-doc`, `.aided-doc .aided-doc`, `.aided-question-block`, `.aided-answer`) |
| 155 | THE STAGE 1 CHECKPOINT LAYER (2026-10-31, user-approved; the Brainstorm report "Redesign Passive Stage 1"). Stage 1 stays a lecture player, but the app now adds a LIGHT recall pass on top of it: (1) ONE generated pack per topic (cached in `stage1-questions.json`, keyed by topicId + DECK SIGNATURE + NOTES HASH, regenerated only when either changed; the cache has NO other consumer yet - the user's explicit instruction) with 4-5 CHECKPOINTS (each anchored to the first slide of an AI-chosen stretch) and 3-5 NEW end-of-lecture questions; questions are BROAD slide-interpretation prompts answered WITH THE SLIDE VISIBLE, never detail recall (the comprehensive reviews own detail). (2) The pack is generated by the review model from `AI_Instructions/Stage1_Questions.md` + the notes + the slide-concept map, in the background (the lecture never waits). (3) At each checkpoint's slide the audio PAUSES and a BOTTOM DOCK (a normal flex child of `#stage1-area`, so the slide re-fits above it and is NEVER covered) asks 1-2 questions with a typed one-line/2-line answer, a "Didn't get it" pill that reveals a free-text confusion note, Skip and Continue; the dock collapses to give the whole slide back. (4) Checkpoints fire on SLIDE ARRIVAL (auto-advance already moves the slides), never for a position already passed on resume, and never twice. (5) When the LAST audio ends the dock offers the closing quiz of NEW questions; it opens in the SAME review shell (`aided.type = 'stage1quiz'`, Quiz + Slides tabs, flat question document) and ONE grading request covers EVERY checkpoint and closing question. (6) The feedback is rendered exactly like the other reviews/quizzes (scorecard + concept cards + Regrade/Mark as Complete). (7) Mark as Complete calls the UNCHANGED hardcoded completion (Needs Work -> Aided Comprehensive Review, next review tomorrow) WITH the graded misses and the student's own confusion notes as unresolved weaknesses (merged case-insensitively, resolved concepts never re-opened), then runs the usual vision weakness-annotation pass so the confusion notes steer the annotations. The progression rule is untouched. | `renderer/js/renderer.js` (`stage1Quiz*`, `renderStage1Quiz*`, `finishStage1Quiz`, `stage1QuizOnSlideChange`, `stage1QuizOnAudioEnded`) + `renderer/index.html` (`#stage1-dock`) + `renderer/styles/main.css` (`.stage1-dock*`) + `electron/services/stage1-questions.js` + `electron/main.js` (the three channels + the weakness pass-through) + `electron/services/file-organizer.js` (`completeStage1Session({ weaknesses })`) + `electron/preload.js` + `AI_Instructions/Stage1_Questions.md` v1.0 |

| 156 | THE HOME DECK + STARTUP ANIMATION + MICROSOFT WEB PANELS + THE ONE CLEAR GLASS (2026-10-31, OPEN reports 11:03 / 11:06 / 11:20, user-approved). **HOME:** `#home-topics-panel` is a layout-switchable deck; `settings.homeLayout` = `command` \| `timeline` \| `focus` (default `command`), switched in Settings → Appearance, applied instantly. `renderTopicsPanel()` still builds the three source columns; `arrangeHomeLayout()` then presents them — command = the columns stacked as compact sections inside the glass `#home-study-area`, timeline = the three columns as lit lanes, focus = the FIRST topic card as the hero in `#home-focus-hero` and the rest in the horizontally scrolling `#home-focus-rail`. The SAME card nodes are moved between layouts, so every tag, ⋯ menu, Preload button, Combine tick and click behaves identically. `#home-today-panel` shows Microsoft Calendar + To Do; `#home-studio-panel` shows live generation lanes (`renderStudioPanel()`, fed by `gen:jobs-changed`). A card's ⋯ popup closes on a WINDOW-level capture `scroll` listener (a card may live in the rail or a lane, not in a column). **MICROSOFT WEB:** `electron/services/ms-web.js` owns TWO hidden BrowserWindows with SEPARATE partitions (`persist:mstodo`, `persist:mscalendar` — so To Do and Calendar can be different accounts) loading `https://to-do.office.com/tasks/` and `https://outlook.office.com/calendar/view/day` (overridable by `settings.msTodoWebUrl` / `settings.msCalendarWebUrl`). IPC: `msweb:status`, `msweb:show`, `msweb:open-external`, `msweb:scrape-todo`, `msweb:scrape-calendar`, `msweb:toggle-task`, `msweb:add-task`, `msweb:add-event`; preload `window.mst.msWeb`; renderer `renderer/js/ms-web.js` (`window.mstMsWeb.renderToday / refresh`). Every scrape returns exactly what the live page showed (`{ ok, items, signedOut, url }`); every interaction returns `{ ok:false, reason }` honestly and the panel then offers Open. The API-based To Do surfaces are RETIRED from the UI (the `Microsoft To Do` settings card + the To Do rail page carry `ms-api-legacy` and are `display:none`; the API code is kept dormant) and `switchPage('todo')` redirects to Home. **THE GLASS:** ONE clear recipe — transparent fill + `blur(16px)` + `16px 16px 29px 29px` radius + `0 25px 50px -12px rgba(0,0,0,.6)` — on every page panel, settings card, the page rail, the top pill, the player, the menus/popovers and the chat glass; inner cards are a faint white wash (`rgba(255,255,255,.045)`) with NO backdrop blur. This reproduces the Reports panel's real rendered look (its two-colour background declaration never painted, so it has always been transparent glass). **STARTUP:** `#mst-splash` in `renderer/index.html`, variant `settings.startupAnimation` = `writeLock` \| `focusPull` \| `portal` \| `glassSlab` \| `writeOnly` \| `none` (default `writeLock`), logo from `Documents/MST/Background_Images/MST Logo.jpg` (fallback `assets/icon.svg`), dismissed by `dismissSplash()` when the boot data load finishes (min 1.5 s, 5 s safety timer, a click or any key skips), docking into the measured top-pill position; Settings → Appearance carries a Preview button. | `renderer/index.html`, `renderer/styles/main.css`, `renderer/js/renderer.js` (`applyHomeLayout`, `arrangeHomeLayout`, `renderStudioPanel`, `renderHomeSidePanels`, `startSplashAnimation`, `dismissSplash`, `previewStartupAnimation`), `renderer/js/ms-web.js`, `electron/services/ms-web.js`, `electron/main.js`, `electron/preload.js` |

**#155 AMENDMENT (2026-10-31, user request — the pack becomes part of the notes-generation sequence).** The pack is NOT only generated when a Stage 1 lecture is opened: the renderer runs `stage1QuizAutoGeneratePass()` immediately after every after-sweep/boot vision-mapping pass (`runAnnotationAndStage1Pass`), for every topic that has slides on disk + notes + a slide map. It is skipped (with a log) for a topic with no map yet, and it shares ONE in-flight generation per topic with the viewer (`stage1PackInFlight`), so an opened lecture can never race a duplicate call. Both steps are named in the topic card's generation badge (contract #152): `Mapping slides` while the vision map is produced, `Preparing Stage 1 questions` while the pack generates, then `Ready`. The cache is still keyed by deck signature + notes hash, so the automatic pass costs nothing when nothing changed.

**2026-11-01 amendment (the boot resource-storm follow-up).** The pack is now STORED IN THE TRACKING DOC (the ```stage1-questions``` fence, THE FIFTH BLOCK above) and its freshness key is a CHEAP file signature (each slide's path + size + modified-time) instead of the page count — so the boot pass opens NO PDF to check it (before, it read ~900 MB of slides per start). Opening a Stage 1 lecture is READ-ONLY: it adopts a saved matching pack or plays without checkpoints, and NEVER asks the AI. `stage1:get-questions` / `stage1:save-questions` take the whole `topic` and read/write the doc; the JSON store (`electron/services/stage1-questions.js`) is retired (a one-time script, `scripts/migrate-stage1-question-packs-to-docs.js`, moved existing packs into the docs). Guard: `scripts/test/cases/stage1-questions-doc.js`.

**#156 AMENDMENT (2026-10-31, OPEN report 18:44 - the boot resource storm).** The two hidden Microsoft web windows (`electron/services/ms-web.js`, partitions `persist:mstodo` / `persist:mscalendar`) are NOT opened while the feature is not live: `renderer/js/ms-web.js` carries `MS_WEB_ENABLED = false`, so loading it schedules no read, `refresh()` is a no-op, and `#home-today-panel` renders an honest "not set up" state whose button opens the user's own browser instead of a hidden window. Flip that flag (once the feature is actually built) to restore the hidden-window behaviour; everything else in #156 is unchanged. Also 2026-10-31: the automatic annotation + Stage 1 pass now BATCHES the home-deck renders (`panelRenderBatchDepth`) - it previously rebuilt the whole 58-topic deck ~86 times in 24 seconds on every start - and the Stage 1 question cache is read once (mtime/size keyed).

**#103 / #144 / #155 / #156 AMENDMENT (2026-11-01 — the "Stage 1 appearance" report, user-approved).** Stage 1's visible surface is reworked to match the rest of the app: (1) the bottom thumbnail gallery (and its "Find a concept" box, which lives inside it), the two side annotation columns and the hover pointer line are HIDDEN (code kept; the on-slide hollow circle that MORPHS into the card is the only annotation surface); (2) `#stage1-viewer` HUGS the slide — `renderCurrentSlide` sizes the glass to the slide's exact ratio from `#stage1-layout`'s free area (minus the questions panel when open), `#stage1-layout` CENTRES it (`align-items:center`), and the glass carries a width/height transition so it glides; (3) the checkpoint questions moved OUT of the bottom dock into a glass panel BESIDE the slide — `#stage1-dock` is now a flex SIBLING of the glass inside `#stage1-layout` (on the reports-panel side; `order:-1` when `body[data-side-panel="left"]`), width animates 0→400px with a fixed-width inner wrapper, and the questions render as the SAME flat `.aided-doc` a review uses (never per-question nested boxes); (4) the closing quiz shows the SLIDES while answering — `#aided-panels` gains `.aided-reversed` (`flex-direction: row-reverse`, so the questions sit on the reports-panel side and the slides on the left) and `renderStage1QuizQuestions` loads + renders the topic's decks into the slides panel (it no longer hides it); (5) every Stage 1 panel uses the ONE clear glass (contract #156). Guard: `scripts/test/cases/stage1-appearance.js`.

**Round 2 (2026-11-01 — the user's tested feedback on the above).** (a) The slide glass matches the slide's RATIO with a small PROPORTIONAL padding (the exact-size box looked cramped) — `renderCurrentSlide` picks the largest ratio-correct box in the free area and insets the slide to 94% of it. (b) The questions panel is ABSOLUTE against the layout row's side (`#stage1-layout` is `position: relative`; `right: 0`, mirrored to `left: 0` by `body[data-note-side="left"]`) so it is FLUSH — the wasted outer padding is gone; the glass gets an animated `margin-right`/`margin-left` (`body.stage1-dock-open`) so the slide glides over with no jump. (c) The panel is CONTENT-HEIGHT (`max-height: 100%`, the body scrolls) — never stretched full height. (d) The panel title sits on its OWN line under the kicker and WRAPS (no ellipsis); the checkpoint's "Looking at the slide is allowed…" status line is REMOVED. (e) Inside the panel the flat `.aided-doc` draws no second box/padding (the panel is the one glass surface).

**Round 3 (2026-11-01 — the user's full-screen screenshot).** (a) The glass is now the slide's dimensions PLUS an equal 24px padding on ALL four sides (`const PAD = 24`; a same-ratio box gave uneven padding on different sides — the slide is fitted into the free area minus `2 * PAD`). (b) The questions panel seats FLUSH with the WINDOW's edge: `left/right: calc(18px - 3vw)` cancels `#stage1-area`'s 3vw inset, leaving the app's standard 18px page padding. (c) The panel header is two lines: "Checkpoint" and the Hide button share ONE row, and the title sits on the line BELOW (wrapping, never cut off); the title no longer shows the concept names (they repeated the group/child labels) — it is the pack's checkpoint title, else just the slide range.

**Round 4 (2026-11-01 — the user's tested feedback).** (a) The SLIDE NUMBERS sit next to "Checkpoint" in the kicker row (`Checkpoint · Slides 2-4`); the title below is the pack's checkpoint title with a trailing slide range stripped (no repetition) and still no concept names. (b) The slide glass sits RIGHT NEXT TO the questions panel: `#stage1-viewer` has `margin-left/right: auto` (centred while the panel is closed); when open, the side margin is `calc(18px - 3vw + var(--stage1-dock-w) + 14px)` — `--stage1-dock-w` is set on `<body>` by the dock (400 open / 150 collapsed / 0 closed) — so the leftover row space is left free instead of appearing as a gap between the panel and the slide. (c) "Hide" COLLAPSES the panel to a slim 150px strip that still shows a "Show questions" button (it can never be lost), and hiding restores the auto margins so the slide re-centres rather than staying pushed off the right.













---

## 8.1 The 2026-10-21 behaviour clarifications (from the user's four reports of 2026-10-20)

These CLARIFY the closed behaviours above; they add no new behaviour and change no user-approved rule.

- **Contract #92 / #123 (the artifact sweep) — the pass may only END on a READING it actually made.** The Studio panel's artifact library is read with a POSITIVE verdict: the page has a loading marker (`role="status" aria-label="Loading studio items"`, class `artifact-library-shimmer`) and a loaded-and-empty marker (class `artifact-library-empty-state`, "Studio output will be saved here.") — both confirmed by the user's recording on 2026-10-21. A scan that sees NEITHER the artifact rows NOR the empty marker has simply looked too early: the pass WAITS (bounded: 20 checks x 750ms) and looks again. Only a scan that positively read the library may end the pass with "nothing to download". **Chrome is NEVER closed on an inconclusive observation** — the page stays open for the next sweep. (Before this, the scan ran 12-112ms after the page loaded and read zero rows on a library that held six: 6 of the 7 sweeps on 10/20 evening.)
- **Contract #97 (the GNB paste) — the new source card is found by IDENTITY, the paste is IDEMPOTENT, and the timeout LOOKS before it fails.** Every source card that is on screen before the paste is TAGGED; the new card is the one that is NOT tagged (the title is a sanity check only — the old title-based test could never be satisfied by a retried paste, which is what failed the "Renal Function Test" job on 10/20 with a false reason). A source with this EXACT title already on screen means a retry: the old copy is removed first (the existing exact-match delete, before the paste dialog opens), so the notes are never pasted twice. At the 90-second timeout the page is inspected: if the source IS on screen with its spinner gone, the notes ARE in NotebookLM and the job CONTINUES instead of failing.
- **Contract #111 / #144 (the feedback cards) — ONE card per concept+answer.** The two card lists are merged before they are drawn: a concept the AI put in BOTH "incorrect" and "confidence" becomes ONE card carrying BOTH chips ("Incorrect" + "Confidence Noted"), living in the Incorrect section. The scorecard counts the CARDS the user sees. The AI's own instructions (OpenRouter_Instructions.md v4.11) state the three-way rule: wrong → "incorrect" only; right but clearly hesitant → "confidence" only; wrong AND clearly hesitant → both.
- **Contract #121 (the recording tool) — the tool must SURVIVE the moment it is asked to record.** A page reload destroys the page's JS context, so the session, the action list and the panel are mirrored into `sessionStorage` and restored when the page comes back (the session is restored BEFORE the API is published, so the "is the user finished?" check cannot fire in the gap and wipe the recording). The panel is drawn on `DOMContentLoaded` (at document-start the page has no body to hang it on). The desktop video is finalized by telling ffmpeg to quit with `q` on stdin (on Windows a SIGINT is a hard kill, so the MP4 never got its index). `scripts/recorder/selftest-reload.js` proves all of this in a real Chrome, and a recording-dependent fix waits for the recording (§16.1a/§16.1b of the behaviour rules).

## 8.2 The 2026-10-21 evening round (the sweep's close rule, the resume, the Stage 1 save)

These CLARIFY the closed behaviours above; they add no new user-facing
behaviour and change no user-approved rule.

- **Contract #92 / #43 (the artifact sweep) — THE PAGE IS ONLY CLOSED AFTER A
  TRUSTED READING.** The app closes NotebookLM ONLY after it has positively
  read one of the two states the page can be in: **(a) the exact empty
  library** (the "Studio output will be saved here." marker with no artifact
  rows — markup confirmed by the user's recording of 2026-10-21) or **(b) a
  settled list of artifacts where NOT ONE carries the unseen dot.** "Settled"
  means the previous scan read the SAME list (the same rows, the same
  unseen-dot state) — NotebookLM draws the artifact list one row at a time,
  so a scan that lands mid-draw sees a partial list, and treating that as
  "nothing to download" is what closed the page while artifacts were still on
  their way. The app NEVER closes on a timer. While the list is still being
  drawn the pass keeps looking (bounded at 30s per pass); if it is still
  changing when the bound is reached, the pass ends and **the page is left
  OPEN** so the next sweep can read it. A list that is still generating does
  NOT by itself keep Chrome open — that behaviour is unchanged.
- **Contract #140 (the resume) — THE RECORDING IS LOOKED FOR IN "_archive\"
  TOO.** The transcript watcher moves the recording into "_archive\" as soon
  as it is transcribed (contract #12), so a topic whose notes never reached
  the tracker has no recording in the topic folder — the file is in
  "_archive\". The resume now looks in both places, so it no longer reports
  "the recording is no longer on disk" while the file is on the disk, and it
  re-uses the transcripts that are already there.
- **Contract #103 (Stage 1) — THE PROGRESS IS SAVED WHILE THE LECTURE
  PLAYS.** The save was a pure debounce and the audio's timeupdate tick fires
  about four times a second, so the pending timer was re-armed before it could
  ever fire and the saved position froze at the moment playback started. The
  save is now a debounce WITH A MAXIMUM WAIT (it fires 2s after the last
  event, or at the latest 10s after the last real save), and it also fires
  when the audio is paused and when a slide changes.
- **The topic card has ONE resume control.** The amber "Resume Generation"
  tag was removed; the bottom-right corner button carries that label (and
  "Waiting for Send" when the job is parked). The old "Continue with lecture
  generation" wording is gone.

- **Contract #140 (the resume) - A TRANSCRIPT THAT IS ALREADY ON DISK IS
  NEVER TRANSCRIBED AGAIN.** A recording that was already transcribed has
  been MOVED into "_archive\", so the ".txt" BESIDE the video no longer
  exists - the transcript lives in the LECTURE folder (that is the copy AI
  Studio uploads). The transcription step therefore looks for the transcript
  in BOTH places and reuses the one it finds. Before this, a resumed job
  re-transcribed the whole recording (seen live 2026-10-21: 10.5 minutes of
  Whisper for 900 MB of video whose transcripts were already on disk).
- **Contract #12 / #140 (the archive) - THE ARCHIVE FOLDER HANGS OFF THE
  LECTURE FOLDER, NEVER OFF ITSELF.** A recording that is already inside
  "_archive\" is left where it is; the app can no longer create
  "_archive\_archive". The transcript of an archived recording is written
  into the LECTURE folder, so the upload set (which skips "_archive\") still
  finds it.
- **Contract #97 (the GNB paste) - THE OLD SOURCE IS REMOVED BEFORE A RETRY,
  ON PURPOSE.** A source whose title is EXACTLY the topic's name that is
  already on screen means this is a retry: the old copy is removed first, so
  the notes are never pasted into NotebookLM twice. This is the idempotent
  paste, not a cleanup bug.

## 8.3 The 2026-10-22 round (COMBINE WEAKNESS REVIEWS)

A new user-approved behaviour. Nothing else changes.

- **Only WEAKNESS-FOCUSED reviews can be combined.** The tick box appears on a
  topic card ONLY when the topic's nextSessionType is
  "Weakness-Focused Review", and the list is filtered again before the
  session starts. No Aided, Unaided, Stage 1 or Archive topic can ever be
  part of a combination.
- **ONE REQUEST PER TOPIC - NEVER ONE MERGED REQUEST.** The combined session
  asks each picked topic for its questions on its own request, and grades each
  topic's answers on its own request. The Weakness-Focused prompt carries the
  topic's OWN tracking state, notes and weakness log, so a merged request
  would grade every topic against the wrong log.
- **The requests go out ALL AT ONCE, with a fallback.** The user's decision:
  every topic's question request (and then every topic's feedback request and
  tracking request) is sent together, and a request that errors is sent once
  more before the topic is given up on.
- **A review that is ALREADY IN PROGRESS keeps its saved progress.** Its
  saved questions and answers are shown as they are - no fresh request.
- **The slides have a SUB-TAB PER TOPIC** (each topic has its own decks).
- **The session store stays per topic.** aided-review-sessions.json is keyed
  by topicId, so N topics keep N independent records and a crash
  mid-combination leaves every topic resumable on its own.

### 8.4 The 2026-10-22 round (THE TUTOR CHAT)

- **THE CHAT IS READ-ONLY.** The chat never writes a tracker document. The
  app's only writer for tracking state is the review's tracking phase (the
  op-emitter). The chat's "Open Edit Tracking" button opens the student's OWN
  form — the student makes the change, not the chat.
- **THE CHAT SENDS ITS OWN INSTRUCTIONS.** `AI_Instructions/Chat_Instructions.md`
  (v1.2) is a SEPARATE file from the spaced-repetition tutor prompt
  (`OpenRouter_Instructions.md` — 285 lines of review rules). The chat sends
  ONLY the chat file, so a question never carries the review rules and every
  turn stays small. The guard case asserts the chat never calls
  `openRouter.getInstructions`.
- **NOTHING IS FETCHED AUTOMATICALLY.** The app does not pre-search the
  student's notes before a reply and it attaches no excerpts of its own
  initiative: the assistant receives the student's material ONLY when it asks
  for it with a tool call. (An earlier round did pre-search, and the student
  saw a row of arbitrary topics under the composer that the assistant had
  never asked for — 2026-10-22.)
- **THE TOOLS ARE LOCAL, READ-ONLY AND BOUNDED.** The model asks for one of
  three tools BY NAME (native tool calling — the API enforces the schema, so a
  multi-step chain cannot drift): `list_topics`, `search_notes`, `read_topic`.
  The app runs them against the student's own tracker documents and feeds the
  result back. **There is NO web search and no shell** — the assistant is
  grounded in the student's material, like the reviews. The budget is 4 lookups
  per answer, every lookup is shown as an activity card, and the guard case
  asserts that the tool names are exactly those three and that no URL or
  web-search tool exists.
- **THE CROSS-EXAM SEARCH IS READ-ONLY AND COMPLETE.** The home screen only
  ever loads the NEXT exam's tracker document, so the chat is the one place
  that can reach the student's other material (past exams included). The
  search walks EVERY tracker document, so it must never write — the guard
  case asserts its body calls none of the tracker writers, and proves on a
  real temp document that it finds the right topic with the right passage.
- **THE COST IS VISIBLE AND BOUNDED.** The meter shows turns, REQUESTS, tokens
  and dollars for the current conversation (a lookup round is another real
  request), and the oldest turns are compacted LOCALLY (no extra AI call) once
  the conversation passes the budget. The privacy line under the composer says
  plainly that the messages — and any notes sent with them — go to a
  third-party service outside the app.

## 8.5 The 2026-10-22 round (SLIDE OCR + ALIAS MATCHING + CANONICAL COVERAGE)

- **THE SLIDE DECKS ARE IMAGE-ONLY.** The AI Lecture PDFs carry no text layer (PyMuPDF reads 0 characters from all 21 pages of Uterine Pathology), so PDF.js `getTextContent()` can never find a slide word. The Slides tab search now includes a CACHED OCR layer (`electron/services/slide-ocr.py` via `slide-ocr.js`) alongside the annotations and the concept→slide mapping. The first open of a topic's Slides tab runs the OCR (Tesseract); later opens use the cache. `slide-text.json` is keyed by topicId + the PDFs' size/mtime.
- **THE VISION PROMPT CARRIES THE CANONICAL CONCEPT REGISTRY.** `annotation-generator.js` builds the registry block from the notes (`parseConceptGroups`) and appends it to the vision prompt; `normalizeSlideCoverage` maps every returned name to its canonical spelling (parenthetical abbreviation aliases included) and DROPS a non-canonical name. The AI is still required to name the exact canonical concept; the app now enforces it.
- **THE LOOKUP IS ALIAS-AWARE, WITH EXACT MATCHES WINNING.** `conceptAliasKeys` / `conceptMatchScore` in `renderer.js` try exact/alias (3) > whole-word substring (2) > conservative token overlap (1), and only the BEST-scoring rows are returned. This makes "Pelvic inflammatory disease" find "Pelvic Inflammatory Disease (PID)" and "BUN" find "Blood Urea Nitrogen (BUN)" without letting "Renal I" match "Renal II" (token overlap requires two significant tokens on both sides).
- **THE COMBINED REVIEW'S SHOW SLIDE KEEPS THE FEEDBACK.** In a combined review, a feedback card's "Show Slide" switches the right panel to the owning topic's Slides tab and scrolls to the mapped slide; it never calls the single-review `renderPhaseC()` (which would wipe the combined feedback). The owning topic travels with the card callback.
- **THE COMBINED TRACKING PANEL IS THE SINGLE PANEL + FORM.** It reuses `buildEditTrackingForm` inside a scrollable wrapper (`.combined-tracking-form`) with one tab per topic; the real Edit Tracking modal scrolls as a whole so Save is always reachable.

## 8.6 The 2026-10-23 round (the GNB WS-drop recovery — the shared GNB tab's reconnect)

These CLARIFY the closed behaviours above; they add no new user-facing
behaviour and change no user-approved rule. The contract #97/#98 queues still
serialize exactly as before; the only change is that a dropped GNB WebSocket is
now RECOVERED before a paste/trigger instead of crashing the job.

- **Contract #97 (the GNB queues) — the GNB client is verified alive before EVERY paste and /create_lecture trigger.** The GNB WebSocket can sever at ANY moment (the user closes Chrome, the notebook tab navigates to a Chrome error page, a transient Chromium hiccup). On 2026-10-23 a single drop at 08:07:48 killed all 4 morning jobs at the QUEUE 1 paste — the notes were extracted by AI Studio and written to the tracker doc, but never pasted into NotebookLM ("WebSocket is not open: readyState 3 (CLOSED)", log lines 920391–921462). The fix (`ensureGnbClientAlive()` in `chrome-ai-studio.js`) runs at the TOP of both the QUEUE 1 notes-injection and the QUEUE 2 /create_lecture callbacks: it treats a client with a recorded WS drop (`getWsDroppedAt`) as dead (plus a cheap `evalJs('1')` liveness probe for a client whose reuse path never wired the disconnect tracker), reconnects via the EXISTING `openGnbTab()` (reuse the notebook tab or open a fresh one) + `runGnbPrepAtStart()` (re-verify the notebook is open + instructions), and returns FALSE (never throws) when recovery fails — so the caller's normal fail-fast path and the boot-sweep recovery run unchanged. One bounded attempt, no retry loop.
- **Contract #110/#111 (the WS-aware reconnect) — the PHASE 14 null-payload reconnect can FIND the GNB tab again.** Its `/json/list` search matched the GNB tab ONLY by `notebooklm\.google\.com` while the tab lives at `notebook\.google\.com` (the 2026-10-03 recording proved the move), so even the AI Studio side's recovery could not re-attach the GNB client after a drop. Both the `targets.find` regex and the `else if` patch branch now match `notebook(?:lm)?\.google\.com`. Also: a CDP client created by `openGnbTab`'s REUSE branch now wires `client.on('disconnect') → markWsDropped` at creation, so a drop on a reused client is recorded like every other tab.

## 8.7 The 2026-10-24 round (the concept-based scoring model + the ledger repair)

- **THE SCORE IS CONCEPT-BASED AND TESTED-ONLY (user mandate, 2026-10-24).** The only basis for a review's grade is the user's answers mapped to the CONCEPTS they tested — the question count is irrelevant. `tested` = the distinct concepts the session's feedback graded (mapped ∪ confidence ∪ incorrect); `correct` = tested − the concepts graded incorrect (+ the student's card-X overrides); a concept the session never tested is never a penalty; confidence never subtracts ("answered correctly" is the test). >80% of tested concepts correct = Good. The renderer recomputes this (`buildReviewDerivePayloadFor`) and NO LONGER trusts the AI's score field; the AI's `mapped` output must list every concept each response addressed (one entry per distinct concept — question numbers repeat when one response tests several).
- **THE ASPECT RE-OPEN MATCHES BY SIGNIFICANT WORDS, NOT EXACT TEXT** (the Propofol duplicate-aspect fix). A repeated miss re-opens the existing aspect whose detail shares >= 50% significant-token overlap (Dice); a genuinely different detail still gets its own aspect; an unrelated miss never re-opens a resolved aspect.
- **THE LEDGER CAN NO LONGER BE KEYED UNDER "Unknown Exam".** The derive preview read `topic.examName` but received the srs-fenced topic whose exam lives at `meta.examName` — seeding every concept of the topic as an orphan. `resolveExam(topic)` (top-level → meta.examName → exam) is used by seed/preview/commit and warns loudly when empty. ~1,000 legacy orphan keys were MERGED/re-keyed into "Sum 3" (2026-10-24; a timestamped backup sits beside the file) — the file now holds zero "Unknown Exam" keys.
- **THE TRACKING FORM SHOWS THE FINAL STATE AFTER SAVE** (user design): one section, editable verdicts on the tested concepts, red/green change markers, "resolves on Save" aspect styling, and a live "N tested · M correct (P%) → verdict · W weakness(es) resolve" summary; the reviewable delta stays on the feedback cards. The post-save notification carries the same numbers (QoL: "surface proven weaknesses" + one consistent number everywhere).

### 8.8 The 2026-10-26 round (the exact-qualified slide lookup + the coverage union + the four card buttons)

- **THE CARD-PATH SLIDE LOOKUP IS EXACT-QUALIFIED (OPEN reports 05:35 + 04:51 — user design).** The AI emits "Group::Concept" verbatim; the name resolves EXACTLY against the coverage rows and the group part is VERIFIED against the notes' `## group` → `### concept` structure. NO alias/substring/token-overlap fallback in the card path — a name that does not resolve exactly is an AI-SIDE failure (logged with both sides, notified, no tab), never a guess. The Slides-tab word search keeps its alias matching (a different surface). The quiz's owning topic comes from the QUESTION's Request-1 tag; a Request-2 concept whose group mismatches that topic is an AI-SIDE failure.
- **THE COVERAGE IS A UNION.** `slideCoverageForTopic` unions the authored fence with the vision entry per slide (fence first, vision fills, never a double-show) and lazily reloads a lost disk entry; neither layer may hide the other (the 05:34:37 "coverage row(s)=0" data-loss class).
- **FOUR BUTTONS PER FEEDBACK CARD.** ✕ / + (the student's own empty input) / ⛔ (pre-fills the only-what-I-missed sentence, dispatches the input event so the action button flips live, NEVER auto-sends) / slide (always visible; a no-mapped-slides click still notifies). The ⋯ menu and the "Go to slide" footer are gone — zero references remain.
- **THE MERGED ACTION BUTTON RE-DECIDES AT CLICK TIME** (label and click always agree; the refresher replaces the node and rebinds — never a stacked listener). **The Combine button shows only when 2+ Weakness-Focused reviews are due** (visible while selecting). **The filed-reports list scrolls inside the panel.**

### 8.9 The 2026-10-26 PASS B round (the APP-ENFORCED coverage completeness gate)

- **THE MAPPING IS GENERATED IMMEDIATELY** when the artifact sweep verifies a topic's slides on disk (the existing sweep → `annotations:auto-generate` → renderer rasterize → `annotations:generate` chain) and when Regenerate AI Lecture lands new slides — non-blocking for the sweep.
- **COMPLETENESS IS ENFORCED IN BOTH DIRECTIONS** in `generate()` itself (one choke point): `coverage-completeness.js` (PURE, shared by the app + the scripts) computes the canonical CHILDREN vocabulary (`## group` headings are containers, not content) and BOTH failure sets — every concept ≥1 slide AND every slide ≥1 concept. (1) ONE alias-tolerant repair pass over the RAW names the canonicalization dropped (`callVision` now returns `droppedCoverage` [{name, slideIndex}]; `aliasRepair` accepts BOTH the flat and rows shapes; measured: "Pre-gestational DM" → "Pre-gestational Diabetes" — every repair logged with BOTH sides, a name that cannot be repaired safely stays unresolved, never invented). (2) Then at most TWO forced best-fit vision rounds (`callBestFitCoverage`) carrying ONLY the missing concepts + the uncovered slides' images, required to anchor every remaining concept to its nearest-context slide and fill every empty slide; the result is UNIONED in (never removes). A topic still incomplete is logged loudly + notified (`coverageComplete`/`coverageMissing`/`coverageEmptySlides` travel in the generate result + the cache entry — additive fields).
- **THE ALLOWLIST IS GONE.** `_verify-coverage-full.js` fails on ANY unmapped concept (the 411-entry residual allowlist masked whole topics). The permanent repo-side net is `scripts/check-coverage-completeness.js` (the union audit made permanent; `runAudit` is importable for the harness). The one-time data repair is a SCRIPT run in-session (the migration pattern), never boot code.

### 8.10 The 2026-10-26 PASS C round (the QUALIFIED coverage vocabulary + the reports batch)

- **THE SLIDE-COVERAGE MAP IS QUALIFIED "Group::Concept" (reports 13:12 + 05:48 + 10-18/10-22 slide reports).** The AI notes reuse `### <Concept>` headings under several `## <Group>`s ("Clinical Presentation and Pathology" under every tumor type; the "Low Yield" groups duplicate real concepts — an audit found 30 of 51 topics with shared child names). A BARE coverage name for a shared child is UNATTRIBUTABLE — the vision model could not tell the groups apart when it wrote it, so it can never answer a slide lookup. `coverage-completeness.js` (PURE) now builds the QUALIFIED children vocabulary (`parents` child→groups, `qualified` ["Group::Child"], `qualifiedByKey`); `coverageFailures` runs in QUALIFIED space (a bare row covers a child ONLY when it has exactly one parent; the legacy `all`-only call keeps the old behavior); `aliasRepair` recovers the qualified canonical (a raw QUALIFIED name resolves only by exact alias; a raw BARE name fuzzy-scores only against single-parent children — a group is NEVER guessed); `canonicalVocabulary` returns all the old fields plus the new ones. The generator + the repair script pass the vision model a "SLIDE-COVERAGE CONCEPT NAMES" block of qualified entries and grade against it (`Annotations_Instructions.md` v1.4 mandates the qualified form); `callBestFitCoverage`/`bestFitPrompt` place the QUALIFIED missing names. The CARD path passes the qualified name: `buildFeedbackCard`'s slide button builds `Group::Concept` from `item.group` + `item.name` (a card that already holds a qualified name is passed as-is) and `exactSlideHitsForConcept` attributes each ROW to its own group (a qualified row to its group; a bare row to its single parent) — a qualified query matching only unattributable bare rows returns the loud `coverage-not-qualified` miss (the topic needs the qualified re-map), NEVER a wrong-slide union. The 22-topic re-map ran 2026-10-26: `scripts/check-coverage-completeness.js` → 51/51 complete (a re-run processes 0). The RENDERER's row attribution uses `conceptParentGroupsForTopic` (the notes heading map); the Slides-tab word search + the fence READ-side validation are UNCHANGED (different surfaces; never remove data).
- **WEAKNESS REVIEWS GRADE THE WHOLE TOPIC (report 17:22).** `appScoreFromFeedback(structure, overrides, opts)` gained `opts.total`: for a Weakness-Focused review (single OR combined — combined is always weakness, §8.3) the app assumes EVERY concept of the topic was tested: total = the topic's distinct-concept count (`topicConceptCountForReview`, via `conceptParentGroupsForTopic`), and `total − tested` concepts count as answered correctly (3/5 tested on a 25-concept topic = 23/25). The scorecard, the derive payload and the log all use the SAME number (`assumedCorrect` travels; the log states the assumption). Untested concepts are never a penalty for any OTHER session type; the >80% threshold and the card-X boost are unchanged.
- **THE EDIT TRACKING FORM AUTO-UPDATES THE DETERMINISTIC FIELDS (report 17:24).** `buildEditTrackingForm` gains `recomputePerfFields(lvl)` on the Performance radio change: streak (Good → pre-session +1, Needs Work → 0), next session type (v7.0 Rule 1, mirrored verbatim from `file-organizer.js nextSessionTypeAfter`), next review date (always tomorrow, or NONE when the type becomes Topic Archive) — all re-derived from the PRE-session state (a resumed review re-derives the same numbers a fresh derive would; nothing commits until Save).
- **THE TOP-PILL DRAG IS A NORMAL TITLE BAR (report 19:06).** `window:set-position` no longer clamps to the display's work area (the clamp was EXACTLY the "left border won't move past the screen edge / can't reach a second monitor" defect) — the window follows the cursor anywhere, other displays included, even partly off-screen. `window:snap-on-release` now snaps against the display the CURSOR is on (`getDisplayMatching({x,y})`), so a release on a second monitor's edge snaps on THAT monitor. `pillDragPendingFullscreenExit` (renderer) skips setPosition while the fullscreen exit settles, so a drag started in fullscreen now exits AND moves in one gesture.
- **THE SIDE PANEL POSITION SETTING (report 10:09).** New Settings → Appearance selects `sidePanel` (right/left/bottom) + `notePanelsSide` (right/left, shown only when the rail is at the bottom). `applySidePanelLayout()` sets `body[data-side-panel]`/`body[data-note-side]`; CSS mirrors the rail auto-hide sliver/hover-bridge for left/bottom. Restored at boot.
- **THE APP LOGO + BACKGROUND FOLDER (report 14:27).** The background-image picker passes `defaultPath = Documents/MST/Background_Images` (`app:get-info` gained `backgroundImagesDir`; `dialog:pick-files` honors `opts.defaultPath`). The window icon + the tray (the hidden-icons area) use the user's `MST Logo.jpg` (`mstLogoIcon(size)` in main.js; `nativeImage` fallback, never breaks when the file is missing).
- **THE QUIZ PRELOAD RENDER IS SURFACE-SAFE (report 13:57).** A review's tracking derive captures its surface identity (`surfaceKey`/`surfaceOpenToken`) before the async call and REFUSES to draw the tracking panel when the surface changed (a review closed while deriving cannot wipe the Archive Quiz's freshly rendered questions). `startArchiveQuizFromPreload` renders on the next frame + `renderArchiveQuestions` bails loudly when the panels/surface are not ready.

### 8.11 The 2026-10-26 round (AUTO-SWEEP + AUTO-FOCUS + AUTO-SLIDE ADVANCE + THE NEW TAGS)

- **THE AUTO-SWEEP FOR ARTIFACTS (report 16:18).** After a notes job's shimmer PASSES, main.js seeds `sweeper.scheduleAutoSweep(topicName)`. ONE rolling 5-minute timer reopens Chrome + GNB and runs the ORDINARY sweep (which includes the Review → Proceed pre-pass) every 5 minutes until every started topic's AI Lecture files are complete ON DISK — a deck generated WITHOUT Review downloads in the same pass, so one completion rule covers both. Guards: the tick SKIPS while a notes job is active or a sweep is in progress; bounded at `AUTO_SWEEP_MAX_TICKS` (36 = 3 hours) with a loud log + an in-app notice on give-up; an app quit between ticks loses nothing (the boot sweep is the recovery path). EVERY tick reopens Chrome + GNB and closes it after the pass (the user's explicit decision — the job flow itself is unchanged).
- **THE AUTO-FOCUS SEQUENCE (report 16:12 — AMENDS the 2026-09-09 #95 minimize-at-start contract).** Chrome launches with `--start-maximized` (the 2026-09-09 `--start-minimized` is GONE) and stays visible + focused through GNB prep + AI Studio setup. The ONLY minimize points: (1) after the user sends + the app detects Thinking (unchanged), and (2) after the queue-2 trigger confirms `/create_lecture` was SENT (new — "the stop button will appear"), gated by the B-104 keep-visible branch. After the trigger-OK minimize there is NO further re-raise; the window closes when the jobs finish.
- **THE TWO NEW REPORT TAGS (report 16:08).** `Brainstorm` (a report to EXPLORE with the user first — behavior rule §0a.8) and `Refine` (nothing broken, a polish) in the report form, the in-line editor and the Filters menu.
- **THE AUTO-SLIDE ADVANCE (report 08:40).** New service `electron/services/slide-advance.js` + `slide-advance.json` (userData) hold per-audio boundaries from whisper WORD timestamps + sequential "Slide N" announcements (mandated by GNB_Instructions.md; the worker gained a `--word_timestamps` json mode). The mapping is produced ONLY when NEW audio lands — the sweep's verification hook (guarded by `missingAudios.length > 0`) or the Regenerate flow — NEVER for pre-existing decks (no backfill). A boundary is trusted only when sequential + short (confidence high/low; LOW never auto-jumps). The mapping is keyed by each audio's size/mtime, so a regenerated/re-downloaded audio invalidates it and the remap runs automatically + silently. `stage1:get-lecture-files` returns `autoAdvance`; the Stage 1 pill player shows an **Auto chip** (a play/pause-style control INDEPENDENT of the audio): ON = the slide always matches the RAW audio position (`stage1Audio.currentTime`, never currentTime/rate), re-engaging the correct slide after manual navigation; OFF = the mapping is ignored. The deck switch stays at the END of the previous audio; auto-advance never crosses a deck.

## 9. The "behavior additions the next AI may propose" rule

The next AI may identify a NEW behavior the user wants. The workflow:

1. The AI proposes the addition in the chat, with the rationale.
2. The user approves.
3. The AI adds the new behavior to BOTH the code AND this file (Section 8, with a new row).
4. The AI commits in a single commit. Two separate commits = incomplete.

The next AI may NOT add new behaviors without user approval. The list in Section 8 is the closed set of behaviors the user has signed off on.

---

## 10. The error contract

- All uncaught main-process errors are written to the persistent log (`mst-app.log`).
- Error dialogs are rate-limited to 1 per 10 seconds, max 3 per session.
- EPIPE on stdout/stderr is caught; the app never crashes from a broken console pipe.
- The persistent log path is `Documents\MST\mst-app.log` (moved from %APPDATA% on 2026-08-29). The startup error log is `Documents\MST\startup-error.log` (fallback to OS temp dir).

---

## 11. The single-instance lock contract

`electron/main.js` calls `app.requestSingleInstanceLock()` at module scope
(before `app.whenReady()`). If denied:
- A line is appended to the fixed-path startup error log.
- **UPDATED 2026-09-18 (user request):** the "Already Running" error dialog is
  REMOVED. Clicking the taskbar icon while the app is hidden in the tray
  launches a second instance; the FIRST instance's `second-instance` handler
  opens the existing window. This copy quits silently â€” no popup.
- The second instance exits with code 0.

If granted: the `second-instance` event focuses the existing main window
(restores from minimized if needed).

The single-instance lock is held even when the window is hidden in the
tray. Closing the window does NOT release the lock; the user must use
tray â†’ Quit to release it. (Intentional per B-06.)

---

## 12. The audio flow contract (B-25 + B-26)

- `electron/main.js#convertDocsToPdf` is SYNCHRONOUS. It blocks until all conversions AND their archiving have completed before returning. Returns the number of files converted.
- The PowerShell COM script is launched with a 120s timeout.
- Originals are moved into `_archive/` ONLY after the PDF is verified on disk.
- The shared helper `services/doc-converter.js#convertOneDoc` is used by BOTH the Launch Generation pipeline AND the transcript watcher's radar sweep (B-103).

---

## 13. The "exhaustive logging" contract

This is the single most important behavioral rule for the next AI. It
comes from the user's prior project (the `01-automst-behavior.md` that
worked). The user is not a coder; the logs are the debugging tool. The next
AI MUST log:

- Every script action: navigation, clicks, things searched, values read/written, messages between panels.
- Every user interaction (clicks, key presses) via global capture-phase listeners.
- Comparisons showing BOTH sides: "expected X, but found Y".
- On failure, the exact page state: how many items were found, their labels (truncated ~80 chars), so the failure is diagnosable from the log alone.
- Plain English only. No jargon ("DOM", "payload", "dispatch", "flag", "selector soup", "boolean", "registry") as the main content. Say "the page", "the message being sent", "the watch list", etc.
- CSS selectors / internal ids may appear only as a parenthetical hint at the end of a line.

**Rule:** if a log line is unhelpful, it is a defect in the log call. Update
the log call. Never remove a log line to "fix" a noisy log; instead, make
the log line useful.

---

## 13a. The ask-during test contract (REWRITE COMMIT 9, 2026-09-05)

The harness supports a THIRD test outcome beside PASS/FAIL: **SKIP** â€” a case
that needs a user-provided input (furnishing) OR a user-performed action
(ask-during) which is missing/missing.

Rules for the next AI:

1. **`harness.askUser(instruction, { scope, milestone, timeoutMs })`** â€” ask the
   user to perform a real action (Google/D2L login, click Run in AI Studio,
   send the prompt, drop a file), then WAIT on the app's own log for the
   `milestone` (scope + substring) that proves it completed. On timeout, the
   check FAILs with the last app log as evidence. The instruction is printed to
   stderr so it shows in the chat.
2. **`harness.requireInput('PANOPTO_URL', label)`** â€” read an env `MST_TEST_*`
   input. If missing, returns null AND prints the exact thing the user must
   provide. A check that needs it should return `{ ok: true, skipped: true,
   evidence }` so the case is SKIP (not FAIL) and the report says what was not
   run.
3. **The AI may NOT claim "all tests pass" while a case is SKIP.** The report
   prints "N skipped (need user input)" and the AI must quote it, saying which
   flow was not exercised and what the user needs to provide.
4. **Scripted test inputs** (env vars):
   - `MST_TEST_PANOPTO_URL` â€” a real Panopto lecture link for the `real-run` case.

---

## 14. The contract-update rule (repeated from Section 0)

When the AI adds, removes, or renames any contract listed in this file,
the AI MUST update this file in the same commit. A contract change without
a registry update is an incomplete task.

---




 #111 note update (2026-09-18, round 4 - Exit button + full-width layout + SVG path fix, all user-approved):** (1) **Red Exit button:** setAidedHeaderActions() now ALWAYS prepends an Exit button (.aided-header-btn.danger - the red Stage-1-style pill) in every phase. exitAidedReview() aborts any in-flight stream (stopAidedStream), saves the session explicitly (saveAidedSessionNow -, closes the review, and notifies 'progress saved - you can resume it from the topic card'. The existing Resume / Start Over prompt (openAidedReview - is the continue-later path. (2) **Full-width Phase A:** #aided-review is now width: 100vw (was 94vw/1400px cap) - the two panels split the whole window at the midline. #aided-header is width: fit-content; margin: 0 auto - the glass bar shrinks to its content and stays centered (no empty middle). (3) **Narrower panels:** .aided-panel.aided-panel-narrow { flex: 0 1 60%; margin: 0 auto } - the questions panel (Phase B) and the tracking-update panel (Phase D) are ~40% narrower than the container, centered; Phase A/C remove the class so the two-panel views stay 50/50. (4) **SVG path fix (the broken loading animation):** relative URLs resolve against the DOCUMENT (
enderer/index.html), NOT the JS file - the old img.src = '../../assets/heart-pulse-loading.svg' resolved one level ABOVE the app root - - broken-image icon with the alt text 'Generating' next to the real 'Generating...' text (seen live 2026-09-18). The file exists and is packaged (ssets/**/* in the builder iles list). FIXED: '../assets/heart-pulse-loading.svg'. Tests: ided-review.js gained an Exit-button + SVG-loads + header-narrower + midline-split check; ided-review-real.js gained Phase B + Phase D ~60%-width checks.
















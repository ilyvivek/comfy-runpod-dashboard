# MST Architecture Notes (free-form)

<!-- ====================================================================
     THE ARCHITECTURE LESSONS LIVE OFF-FILE (2026-10-20, the
     always-loaded context shrink). This file now carries the OPERATING
     architecture; the dated round-lessons — the post-mortems that explain
     WHY the architecture looks the way it does — live in:

         .roo/rules/02-mst-architecture-lessons.md

     READ THAT FILE BEFORE CHANGING ANYTHING the table below names.
     ==================================================================== -->

## 0.9 THE ARCHITECTURE LESSONS INDEX (read on demand)

- **2026-10-31** — THE HOME DECK + STARTUP ANIMATION + MICROSOFT WEB PANELS + THE ONE CLEAR GLASS (contract #156): the Home page is a layout-switchable deck (command / timeline / focus) over the SAME card nodes; the Today panel reads Microsoft To Do + Calendar from two hidden windows with separate sessions; the Studio panel mirrors live generation lanes; the app-wide glass is the Reports panel's real rendered recipe (transparent + 16px blur — its two-colour background declaration never painted); the startup splash lives inside index.html so the window never flashes its half-built UI.

- **2026-11-01** — THE STAGE 1 PACK MOVES INTO THE TRACKING DOC (contract #155 amendment; the 18:44 follow-up): the checkpoint pack is now a FIFTH fence (```stage1-questions```) written by the notes pipeline, the freshness key is a cheap size/mtime signature (no PDF read — the boot pass went from ~908 MB of slide reads to zero), and opening a Stage 1 lecture is READ-ONLY.
- **2026-10-31** — the STAGE 1 CHECKPOINT LAYER (contract #155): the question pack (review model + `AI_Instructions/Stage1_Questions.md`, cached per topicId + deck signature + notes hash in `stage1-questions.json`), generated AUTOMATICALLY at the end of the notes sequence (`stage1QuizAutoGeneratePass` chained after the after-sweep vision mapping, one in-flight generation per topic, named in the card status as "Mapping slides" -> "Preparing Stage 1 questions"), the bottom dock as a FLEX CHILD of `#stage1-area` (never an overlay - the slide re-fits above it), the slide-arrival trigger (never a passed position on resume, never twice), the closing quiz in the shared review shell (`aided.type = 'stage1quiz'`), and the weakness write (graded misses + the student's own confusion notes -> `completeStage1Session({ weaknesses })` -> the usual vision weakness-annotation pass). The progression rule is untouched (Needs Work -> Aided).

- **2026-10-26** — 2026-10-26, THE ALL-OPEN-REPORTS ROUND (the reopen-every-tick auto-sweep; the visible-through-setup auto-focus sequence; the auto-slide-advance mapping — whisper word timestamps + "Slide N" detection, the Stage 1 Auto chip, the no-backfill rule) — the full note is in the contracts notes file.

- **2026-10-27** — 2026-10-27, THE AUTO-SLIDE-ADVANCE TRIGGER REDESIGN (the trigger moved to the transcript watcher's radar sweep — the sweeper's dead verify hook never fired because the download loops drained `missingAudios` before the verify block read it; the 3 due Stage 1 topics backfilled once in parallel via `scripts/backfill-slide-advance.js`) — the full note is in the contracts notes file.

- **2026-10-26** — 2026-10-26, THE PASS C ROUND (the "Group::Concept" coverage vocabulary — the shared-child audit found 30/51 topics; the vision generator + completeness check + the card-path exact lookup all work in qualified space; the 22-topic re-map ran to 51/51 complete; the weakness whole-topic grading, the Edit-Tracking auto-update fields, the normal-title-bar drag, the side-panel setting, the logo/background folder, the quiz-surface guard) — the full note is in the contracts notes file.
- **2026-10-25** — 2026-10-25, THE OPEN-REPORTS BATCH (the all-artifacts-finished sweep gate, the pre-pass detect-and-continue, the morphing annotation circle) — three lessons.
- **2026-10-25** — 2026-10-25, THE BROWSE CHILD-TAB ROUND (contract #149 — the capture button must persist on the tabs Panopto opens; a new tab is a new CDP target, so the browse session now tracks every user-opened tab) — one lesson.
- **2026-10-23** — 2026-10-23, THE PASTE FIRST-LINE CASE ROUND (contract #97 — the page guard was the only case-sensitive check in the notes→GNB chain; now aligned with the normalizer + #89) — full entry in `01-mst-behavior-lessons.md`.- **2026-10-22** — 2026-10-22, THE SCHOOL-PORTAL BROWSE ROUND (contract #149 — the user browses D2L and the school's Panopto inside the app; the app never finds anything) — three lessons.
- **2026-10-21** — 2026-10-21, THE REPORTS BATCH ROUND 2 (the live render must never replace a panel; the app stays fullscreen on blur; the card tags carry real numbers) — four lessons.
- **2026-10-20** — 2026-10-20, THE REPORTS BATCH (the Aided review's slide view = Stage 1's anatomy + the "wrong slides" bug)- **2026-10-20** — 2026-10-20, THE CONCEPT-LEVEL SLIDE MAP (how a topic's `slide-coverage` fence is produced: the vision index + the single-child rule + the hand-authored slide reads; the merge-only applier; the flat name-keyed limit) — the map is a MERGE, never a replacement, and the vision cache is LIVE input (the running app rewrites it).
 — four le…
- **#103 · 2026-10-18** — 2026-10-18, THE STAGE-1 LAYOUT RESTRUCTURE ROUND (contract #103 note) — four lessons.** The user's two OPEN reports …
- **#145 · 2026-10-18** — 2026-10-18, THE CONCEPT-TAB DECK-SHAPE LESSON (the Show-Slide fix's second-order bug).** The user's retest of the Sh…
- **#142 · 2026-10-17** — 2026-10-17, THE PER-CONCEPT-SECTIONS QUIZ ROUND (contract #142 update) — three lessons.** The user specified how the…
- **#141 · 2026-10-17** — 2026-10-17, THE WEAKNESS-ANNOTATION COLLAPSED-FOLDER BUG (contract #141) — one lesson.** After a "Needs Work" review…
- **#143 · 2026-10-17** — 2026-10-17, THE FEEDBACK SCORECARD ROUND (contract #143) — three lessons.** The user replaced the Request-2 feedback…
- **#142 · 2026-10-16** — 2026-10-16, THE CONCEPT-MASTERY ROUND (contract #142) — four lessons.** The user replaced topic-only tracking with a…
- **#141 · 2026-10-15** — 2026-10-15, THE "NOW" BATCH ROUND (contract #141) — five lessons.** The Mods editor's blank lines were tripling on s…
- **#140 · 2026-10-14** — 2026-10-14, THE SEND-TIMEOUT PARKING ROUND (contract #140) — four lessons.** The morning run failed Bipolar at the m…
- **#139 · 2026-10-14** — 2026-10-14, THE "NOW" BATCH ROUND (contract #139) — four lessons.** (1) **AN EMPTY `<div>` HAS ZERO HEIGHT — A "REND…
- **#138 · 2026-10-13** — 2026-10-13, THE REGENERATE DATA-LOSS + CHROME-STAYED-OPEN ROUND (contract #138 note) — four lessons.** The first rea…
- **#138 · 2026-10-13** — 2026-10-13, THE NEUROLOGY LESION LOCALIZATION MIX-UP + "REGENERATE AI LECTURE" (contract #138) — two lessons.
- **#138 · 2026-10-13** — 2026-10-13, THE NEUROLOGY LESION LOCALIZATION MIX-UP + "REGENERATE AI LECTURE" (contract #138) — two lessons.** The …
- **#135 · 2026-10-10** — 2026-10-10, THE NOTES-HIDDEN + REUSABLE GENERATING SCREEN ROUND (contract #135 note) — three lessons.** The user rep…
- **#135 · 2026-10-10** — 2026-10-10, THE INVISIBLE RESUME PROMPT + THE SCROLL-TOGETHER ROWS + CLEAR PROGRESS (contract #135 note) — three les…
- **#136 · 2026-10-10** — 2026-10-10, THE "NOW" SECTION BATCH (contract #136) — the MST menu is GONE, and three lessons.
- **#111 · 2026-10-09** — 2026-10-09 round 4, THE COVERAGE FAILURE + THE VISUAL/SPATIAL FORMAT + WIDER PANELS (contract #111) — THE LESSON THA…
- **#111 · 2026-10-09** — 2026-10-09 round 3, THE CHIPS REMOVED + THE BULLET-DISCIPLINE RULE (contract #111) — TWO LESSONS.** The user reporte…
- **2026-10-09** — 2026-10-09 round 2, THE CHEAT-SHEET FIX ROUND — FOUR DEFECTS FROM THE FIRST REAL RUN ("Antidepressants"), AND THE LE…
- **#111 · 2026-10-09** — 2026-10-09, THE CHEAT-SHEET TABS + CARD GRID (contract #111) — WHY THE SUMMARIES WERE DENSE, AND THE THREE LESSONS.*…
- **#6 · 2026-10-08** — 2026-10-08, THE NOTES CASCADE — a tracking write put a topic's notes into the NEXT topic (FIXED; v3 doc writer, cont…
- **#134 · 2026-10-08** — 2026-10-08 round 2, THE STAGE 1 GLASS BESIDE THE NOTES PANEL (contract #134) — THREE LESSONS.** The user reviewed th…
- **#134 · 2026-10-08** — 2026-10-08, THE MISSING "ONE ACTIVE TOPIC SURFACE" RULE (contract #134) — TWO FEATURES THAT SHARE A SCREEN NEED A LI…
- **#133 · 2026-10-07** — 2026-10-07, THE QUESTION CLARITY RULE (contract #133) — the AI's questions were "super unclear" because the instruct…
- **#132 · 2026-10-07** — 2026-10-07, THE AI SUMMARY RENDERS AS A WALL OF TEXT (contract #132) — the renderer, not the AI, is the reliable fix…
- **2026-10-07** — 2026-10-07, THE /updateSRS WEAKNESS-OPS GAP (Intro to DSM5 Aided review).** The AI's feedback identified 3 incorrect…
- **#130 · 2026-10-07** — 2026-10-07, THE MODEL ADVISOR + MODEL WATCHLIST (contract #130) — the app researches the OpenRouter market itself.**…
- **#128 · 2026-10-06** — 2026-10-06, MICROSOFT TO DO INTEGRATION (contract #128) — WHAT THE LIVE PROBE PROVED.** The user asked for Outlook C…
- **2026-10-06** — 2026-10-06, THE SOURCE DELETION DELETED THE WRONG TOPIC'S SOURCE — A PREFIX-COLLISION SUBSTRING MATCH.** The user re…
- **2026-10-06** — 2026-10-06, THE CREATE PAGE'S TWO FORMS + THE STAGE 1 KEYS (user request, mods_to_make.md "Now" section).** Three ch…
- **2026-10-05** — 2026-10-05, THE TRANSCRIPT WATCHER TRANSCRIBED A VIDEO WHILE IT WAS STILL DOWNLOADING — EVERY TOPIC'S TRANSCRIPT WAS…
- **2026-10-05** — 2026-10-05, THE FILE PREP NOW RUNS IN PARALLEL WITH THE TRANSCRIPTION (user request).** Staging the extra files and …
- **#127 · 2026-10-05** — 2026-10-05, THE PANOPTO URL WAS LOST ON LAUNCH — A FORM REBUILT BEFORE THE JOB READ IT.** The user reported that "In…
- **2026-10-05** — 2026-10-05, THE SECOND PASS: WHAT THE SCREENSHOTS CAUGHT THAT 21 SOURCE CHECKS DID NOT.** The My Notes feature passe…
- **2026-10-05** — 2026-10-05, THE SECOND PASS: WHAT THE SCREENSHOTS CAUGHT THAT 21 SOURCE CHECKS DID NOT.** The My Notes feature passe…
- **2026-10-05** — THE STUDENT'S OWN NOTES, A NATIVE TITLE-BAR DRAG, AND A CONDENSING NOTIFICATION CENTRE (2026-10-05).** Three changes…
- **#93 · 2026-10-04** — THE PAGE AUTOMATION WAITS FOR PROOF NOW (2026-10-04, "get back to studying").** The user was NOT chasing total runti…
- **#93 · 2026-10-04** — THE PAGE AUTOMATION WAITS FOR PROOF NOW (2026-10-04, "get back to studying").** The user was NOT chasing total runti…
- **2026-10-04** — THE tSetup CRASH — A RUNTIME BUG `node --check` CANNOT SEE (2026-10-04, Test7).** The user ran "test7" at 08:44 and …
- **2026-10-04** — THE PAGE AUTOMATION WAITS FOR PROOF NOW (2026-10-04, "get back to studying").** The ~140 hardcoded `sleep()` calls i…
- **#93 · 2026-10-04** — THE SHARED-TAB RULE HAS A THIRD ENFORCEMENT POINT NOW (2026-10-04, the Test9/Test10 incident).** The artifact sweepe…
- **2026-10-04** — THE PANEL-CLOSE BUG WAS A DUPLICATE BUTTON, NOT A MISSING ONE (2026-10-04, Test8/9/10 + the hand recording).** The S…
- **#111 · 2026-09-18** — Contract #111 note update (2026-09-18, round 6 - hardcoded panel width + centered pair + unified Exit styling + acce…

### READ BEFORE TOUCHING (the trigger table)

| You are about to change… | Read this lesson (in `.roo/rules/02-mst-architecture-lessons.md`) |
|---|---|
| the Models & AI settings tab / the Model Advisor / the Watchlist / the Usage & Expenses tracker / the budget config | the 2026-10-30 note (#150) in `03-mst-contracts-notes.md` (the granular schema, the per-token cost formula, the empirical-vs-projected rule, the budget rounding trap, the vision `onUsage` hook) |
| the artifact auto-sweep (the 5-minute reopen ticks, the disk-based completion, the give-up notice) | the 2026-10-26 lesson (the auto-sweep round — reuse the ordinary sweep for the ticks; a deck generated without Review completes on disk like any other) |
| the slide-advance mapping (whisper word timestamps, the "Slide N" boundaries, slide-advance.json, the Stage 1 Auto chip) | the 2026-10-26 lesson (the auto-slide-advance round — RAW audio-time alignment, per-audio deck scoping, high-confidence-only jumps, no backfill) + **the 2026-10-27 note in `03-mst-contracts-notes.md` (the TRIGGER REDESIGN: the trigger moved to the transcript watcher's radar sweep — the sweeper's dead verify hook never fired because the download loops drained `missingAudios` before the verify block read it)** |
| the Aided review's slides / annotations / panel layout | the 2026-10-20 lessons (the Stage-1 anatomy + the stale-deck leak) + the 2026-10-25 lesson (the annotation circle MORPHS into the card — one entity, no popup beside the circle; the glyph-halo readability shared with the reports panel) |
| Stage 1 (the glass, the layout row, the gallery, the concept tab) | the 2026-10-18 lessons (the #stage1-area restructure, the deck-shape bug) + the 2026-10-31 contract note (Space = play/pause) + the 2026-10-31 note (#155 - the checkpoint dock, the closing quiz, the weakness pass) + the 2026-11-01 amendment (#103/#144/#155/#156 - the Stage 1 appearance round: glass hugs the slide, gallery + annotation columns + line hidden, questions panel beside the slide, closing quiz shows the slides) |
| the Stage 1 checkpoint dock / question pack / closing quiz / Stage 1 weakness write | contract #155 + the 2026-10-31 note (#155) in `03-mst-contracts-notes.md` + the 2026-11-01 note (#155 amendment — the pack in the ```stage1-questions``` fence, the cheap size/mtime signature, the read-only viewer) |
| the Stage 1 AUTO pass / the batched freshness scan (`stage1:scan`) / the home-deck render coalescing (`renderTopicsPanelNow`, `panelRenderBatchDepth`, `skipRender`) | the 2026-11-01 contract note (the boot-perf root-cause round) in `03-mst-contracts-notes.md` + the #156 (home deck) + #152 (generation status) + #116 (preload) notes |
| the notes pipeline (AI Studio → GNB → artifacts) | the 2026-10-23 lessons (the GNB WS-drop recovery — the shared GNB tab needs its own reconnect; the paste first-line case round — the page guard is case-insensitive, exact words still required) + the 2026-10-13 + 2026-10-03 lessons (the regenerate data loss, the GNB handoff scope bug) |
| the artifact sweep (download, dedup, the shared-tab rule) | the 2026-10-04 lessons (the sweep is one pass; the third enforcement point) + the 2026-10-23 lesson (the Review → Proceed pre-pass) |
| the tracker doc writer (the fences, the notes cascade) | the 2026-10-08 lesson (the notes cascade) |
| the page automation (waits, the recording tool) | the 2026-10-03 + 2026-10-04 lessons (wait for proof, never for a stopwatch) |
| the transcript watcher (the radar sweep, the conversion) | the 2026-10-05 lessons (the truncated transcript, the parallel prep) |
| the opener / the window / the drag | the 2026-10-05 + 2026-09-17 lessons (the drag must not wait for the main process) |
| the quiz / the concept mastery ledger | the 2026-10-16 + 2026-10-17 lessons (the per-concept sections, the scorecard) + the 2026-10-26 lesson (the ledger-sync round — the seed-call bug, the one-time sync, the zero-uncategorized rule, the least-recently-tested order) |
| the coverage fences (slide-coverage) | the 2026-10-18 + 2026-10-19 lessons (the child-level fences, the umbrella names) || the coverage fences (slide-coverage) | the 2026-10-20 lesson (how the map is produced; the merge-only applier) + the 2026-10-18 + 2026-10-19 lessons (the child-level fences, the umbrella names) |
| Combine Weakness Reviews (the tick box, the per-topic requests, the sub-tabs, the combined feedback/tracking) | the 2026-10-22 lesson in `01-mst-behavior-lessons.md` (the combine round: one request per topic, saved progress, the sub-tab slides) |
| the tutor chat (the Chat page, the tools, the AI-controlled fetches) | the 2026-10-22 lessons in `01-mst-behavior-lessons.md` (the chat round: AI-controlled fetches, read-only local tools) |
| the school-portal browse (D2L / Panopto inside the app, the staged files) | the 2026-10-22 lesson in this file (the browse round: the app never finds anything; the temp path is the token) + the #149 note in `03-mst-contracts-notes.md` |
| the slide OCR / the Slides-tab search / alias matching / canonical coverage | the 2026-10-22 lesson in `01-mst-behavior-lessons.md` (the OCR round: image-only decks, the canonical registry, the alias ladder) |
| the feedback cards / the review feedback render | the 2026-10-21 lessons in this file (round 2: the live render must never replace a panel; a fix must not cost the user their work) |
| the feedback ACTION BAR + the scorecard + the live ✕/input state (refreshFeedbackActionBar / refreshFeedbackScorecardIn, the text-only Regenerate rule, the no-fabricated-score display) | the 2026-10-25 lesson in this file (the review-fix round: patch the DOM in place, never re-render) + the 2026-10-25 note (#111/#143/#144/#116/#92/#149) in `03-mst-contracts-notes.md` |
| the group-qualified concept identity (feedback concept names, the ledger keys, the card-✕ keys, the derive payload, the slide-coverage fence) | the 2026-10-25 lesson in this file (the qualified identity + the enriched feedbackStructure) + the 2026-10-25 note (#111/#143/#144/#116/#92/#149) in `03-mst-contracts-notes.md` |
| the Reports panel / mods_to_make.md reporting (Title, Tags, Priority, search, expand, Edit/Delete) | the 2026-10-24 note (#137) in `03-mst-contracts-notes.md` + the 2026-10-31 note (multiple screenshots, Track After Fix, rail/panel layering, the removed halo) |
| the Settings page tabs + the preload-order / Archive-Quiz-last settings + the AI Configuration card (the two model dropdowns, the per-model reasoning/temperature/provider/tokens, the profile New/Duplicate/Rename/Delete) | the 2026-10-24 note (#137 / #116) AND the 2026-10-25 note (#112 / #130 / #131) in `03-mst-contracts-notes.md` |
| the review tracking derivation (/updateSRS retirement, Mark as Complete), per-aspect weakness resolution, the Edit Tracking modal (full per-concept display), the archive quiz group selection + per-member grading | the 2026-10-24 lessons (the app-derived tracking + group quiz round, in `01-mst-behavior-lessons.md`) — plus the second 2026-10-24 entry: the tested-only score model, the token-overlap aspect matching, and the Unknown-Exam ledger merge + resolveExam guard |

| the feedback-card controls (✕/+ ⛔/slide), the exact-qualified slide lookup, the coverage union, the coverage completeness gate | the 2026-10-26 lessons in this file (the PASS A + PASS B rounds) + the 2026-10-25 lessons (the live action bar, the qualified identity) + the 2026-10-26 note (the PASS C round — the QUALIFIED coverage vocabulary) in `03-mst-contracts-notes.md` |
| the topic-card generation status badge / progress bar / whisper percentage / sweep progress | contract #152 + the 2026-10-31 note in `03-mst-contracts-notes.md` |
| the transcription ledger / whisper worker / transcription timing | contract #151 + the 2026-10-31 note in `03-mst-contracts-notes.md` |
| the scroll speed / wheel damping | contract #153 + the 2026-10-31 note in `03-mst-contracts-notes.md` |
| the Home page / the home layouts / the Today (Microsoft web) or Studio panels / the clear glass recipe / the startup animation | contract #156 + the 2026-10-31 note (#156) in `03-mst-contracts-notes.md` |
**Maintenance rule (2026-10-23):** when a task adds a feature, it MUST add or
update that feature's READ-BEFORE-TOUCHING row in THIS table in the SAME
commit — a table that does not name the new feature is why the 2026-10-22
round shipped regressions (combined feedback, Regenerate Questions) with no
note to read. A task that adds a feature and leaves this table stale is
incomplete.
















































---

## 0. The big picture (one paragraph)

The Medical School Tutor (MST) is a standalone Windows Electron app that
helps a medical student (the user) study by:

1. Watching lecture recordings (downloaded from Panopto or dropped into `Course_Files/`).
2. Transcribing those recordings locally with OpenAI Whisper.
3. Pasting the transcripts into Google AI Studio (via real Chrome + CDP, NOT Electron) to generate structured notes via Gemini Pro Latest.
4. Pasting the notes into Google NotebookLM (via the same Chrome, shared GNB tab) to generate Audio Overviews and Slide Decks.
5. Storing the notes in a per-exam **v3 tracking doc** (one markdown file per exam) on the user's local disk.
6. Chatting with an OpenRouter-powered tutor about those notes.
7. Tracking SRS (Spaced Repetition System) state per topic, with an op-emitter contract that lets the user edit the AI's proposed updates in a structured modal.

---

## 1. The render path (how a note gets from a recording to a tracker doc)

```
1. Recording lands in Course_Files/<Semester>/<Exam>/<Course>/<Topic>/
   (downloaded by Panopto window OR dropped manually by the user)

2. Transcript Watcher (radar sweep every 5s) sees the new file
   - Skips files in _archive/, AI Lecture/, .Archive/
   - Skips files with 0 size, 0 mtime change, or 0 size+ext match
   - Calls Whisper via the Python worker (whisper-worker.py)
   - Whisper emits SRT â†’ groupSrtToTxt() converts to per-sentence TXT
   - TXT is written to the lecture folder
   - Recording is moved to _archive/ (B-13, B-16)

3. Notes Generator picks up the TXT (via onTranscriptComplete callback)
   - Notes are pasted into AI Studio via the CDP-injected page script
   - AI Studio workflow: setup â†’ upload â†’ run â†’ wait â†’ doublecheck â†’ extract
   - Notes are extracted via the Edit-button trick (B-29)
   - Notes are appended to the v3 doc's `## <Topic>` section's `notes` fence
     (B-98, B-83 â€” the append is immediate, not after the artifact phase)

4. AI Studio â†’ GNB pipeline kicks off (after the notes are saved)
   - GNB is opened (shared tab; B-101 step 4)
   - GNB prep: delete old MST Topic Notes sources, open "Copied text" dialog
   - The notes are pasted into the open dialog
   - /create_lecture <Topic> is sent
   - Shimmer verification (audio + slides, B-44) â€” the artifact generation
     starts; the job verifies the shimmer and ENDS (2026-09-08 â€” the job
     does NOT watch or download)
   - The chat history is cleared after shimmer PASS (B-86)
   - The job is marked DONE at shimmer PASS (onShimmerVerified) / FAILED at
     shimmer FAIL (onShimmerFailed)

5. The ARTIFACT SWEEPER (2026-09-08; **GLOBAL MISSING-SET MATCHING 2026-09-17**)
   runs at app start + on the MST menu's refresh button (artifacts:run-sweep):
   - Finds the NEXT exam tracker (earliest STRICTLY-future exam date; TODAY
     counts as past)
   - For each topic, checks <Topic>/AI Lecture/ for N audios + N PDFs
     (N = numberOfLectures â€” 2026-09-17: one audio per lecture, matching the
     slide decks)
   - Skips complete topics; builds a GLOBAL missing set with part-level detail
     (buildMissingSet â€” which parts of which topics are missing, parsed from
     the on-disk filenames)
   - ONE download pass over the missing set (NOT the old per-topic loop):
     (1) a DEDUP PRE-PASS renames duplicate unseen-artifact titles via â‹® â†’
     Rename so every title is unique; (2) the scan is ARTIFACT-FIRST â€” for
     each unseen artifact it reads the Traceability prompt to link title â†’
     topic + part, and downloads it ONLY if (topic, part, type) is in the
     missing set; unmatched artifacts are SKIPPED (no download, no delete) and
     logged; (3) the artifact is re-found BY TITLE after the prompt dialog
     closes (a re-render can shuffle the DOM) before the Download click;
     (4) downloads land in a STAGING dir and verified files are MOVED to the
     matched topic's AI Lecture/ folder; (5) per-topic cleanup (delete from
     Studio + delete source) runs when a topic's entry completes
   - Artifact tracking is PURELY the files on disk â€” the "AI Lecture Source
     Files:" tracker-doc line is REMOVED
```

---

## 2. The main process modules and what they own

| Module | Owns | Key exports |
|---|---|---|
| `electron/main.js` | App lifecycle: single-instance lock, tray, hidden windows, IPC routing, error capture, the v3 doc watcher (mtime+size short-circuit, polls every 5s) | IPC handlers; `getService()` lazy loader |
| `electron/preload.js` | contextBridge surface (`window.mst.*`); `ALLOWED_INVOKE` set is the security boundary | per-namespace bridges for app/dialog/log/transcript/notifications/openRouter/data/files/generator/tracking |
| `electron/services/transcript-watcher.js` | Radar sweep + ffmpeg + Whisper Python worker; per-file completion callback | `start()`, `stop()`, `getStatus()`, `setModel()`, `setWatchRoot()`, `setTranscriptCompleteListener(cb)`, `transcribeFile(path)` |
| `electron/services/notes-generator.js` | Job state machine + per-job registry + queues; done = shimmer PASS (2026-09-08). **Jobs are IN-MEMORY ONLY (2026-09-09)** â€” no jobs.json persistence, no resume-on-boot; a quit/crash abandons in-flight jobs (the artifact sweeper is the recovery path). The legacy jobs.json is deleted once at init | `createJob(input)`, `listJobs()`, `getJob(id)`, `cancelJob(id)`, `failJob(id, detail)`, `setHooks(hooks)`, `setJobsChangedListener(fn)`, `enqueueAiStudio`, `enqueueGnb`, `registerAiStudioTab`, `getAiStudioTab`, `unregisterAiStudioTab`, `onShimmerVerified`, `onShimmerFailed` |
| `electron/services/artifact-sweeper.js` | **NEW (2026-09-08)**: the boot/refresh artifact sweep â€” finds the NEXT exam tracker, checks each topic's `AI Lecture/` folder (N audios + N PDFs â€” 2026-09-17: one audio per lecture), downloads missing ones via GNB | `setHooks(hooks)`, `runSweep()`, `getStatus()`, `topicIsComplete(topic)`, `countAiLectureFiles(topic)`, `lectureFolderFor(topic)` |
| `electron/services/file-organizer.js` | v3 doc parser + op-emitter + `renderTopicStateForAi` + per-doc write mutex | `readAllFutureTrackerTopicsForRenderer()`, `listExamTrackers()`, `createExamTracker(args)`, `parseSrsSections(content, docPath)`, `writeTopicSection(args)`, `appendTopicSection(args)`, `removeTopicSection(args)`, `deleteLectureFolder(path)`, `applyOpsToTopic(topic, ops)`, `renderTopicStateForAi(topic)`, `stripIllegalFolderChars(name)`, `withDocLock(docPath, fn)` |
| `electron/services/openrouter.js` | OpenRouter HTTP client + safeStorage encryption (DPAPI) | `isConfigured()`, `setApiKey(k)`, `clearApiKey()`, `listModels()`, `chatCompletion({model, messages, stream, onDelta})`, `structuredJson({model, systemPrompt, userPrompt})`, `requestOps({model, systemPrompt, userPrompt})`, `getInstructions()` |
| `electron/services/sqlite.js` | JSON data layer: `threads.json`, `settings.json`, `favorites.json` | `getSettings()`, `setSettings(patch)`, `getAllThreads()`, `getThread(id)`, `appendToThread(id, entry)`, `setThread(id, entries)`, `clearThread(id)`, `getFavorites()`, `addFavorite(model)`, `removeFavorite(id)` |
| `electron/services/notification-poller.js` | Tray-resident poller; per-job aware (B-100 step 6) | `enable()`, `disable()`, `getStatus()`, `setWatchRoot(dir)`, `setIpcSender(fn)`, `setActiveJobs(jobs)`, `poll()` |
| `electron/services/os-notifications.js` | **NEW (2026-09-19, contract #119)**: owns the Python listener worker (`notification-listener.py`) that captures Windows notifications from OTHER apps (fullscreen suppresses the native toasts). Spawn at boot, restart on crash (bounded backoff), parse JSON lines, THE HIDDEN-WINDOW RULE (forward only when the window is VISIBLE), `showNative` (native toast only when hidden), `injectSynthetic` (TEST-ONLY) | `start()`, `stop()`, `getStatus()`, `setIpcSender(fn)`, `setWindowVisible(fn)`, `showNative(payload)`, `injectSynthetic(payload)` |
| `electron/services/notification-listener.py` | **NEW (2026-09-19, contract #119)**: the Python worker â€” `winsdk` `UserNotificationListener` (POLL-PRIMARY every 2s, diff by id, with a PUSH accelerator feeding the SAME dedupe set; winsdk 1.0.0b10's event registration can throw `ELEMENT_NOT_FOUND` on some systems). First poll = BASELINE (existing notifications marked seen, NOT emitted). Emits one JSON line per notification. SELF-FILTER by app name + `--self-titles` blocklist. `--inject` reads synthetic notifications from stdin | (spawned by os-notifications.js) |
| `electron/services/doc-converter.js` | Shared PowerShell COM helper (B-103): Word.Application for .doc/.docx, PowerPoint.Application for .ppt/.pptx | `listDocCandidatesInFolder(folder)`, `buildPowerShellScript(full, pdfPath, ext)`, `convertOneDoc(ctx, folder, candidate)` |
| `electron/services/transcription-metrics.js` | The append-only transcription ledger (`<userData>/transcription-metrics.jsonl`): one row per local whisper run with every candidate predictor of runtime (source type, bytes, exact duration, model, ffmpeg/whisper/wall ms, realtime factor, segment/char/word counts, CPU/memory, success/error). Exposed as `record()` / `list()` / `exportCsv()` / `summary()`; read by the `transcript:get-metrics` and `transcript:export-metrics` IPC channels. | `record(entry)`, `list(limit)`, `exportCsv()`, `summary()`, `metricsFile()` |
| `electron/services/chrome-ai-studio.js` (**the orchestrator**, 2,799 lines as of rewrite commit 5 COMPLETION 2026-09-05) | **The orchestrator**: the 5-step workflow ONLY. Chrome lifecycle â†’ `chrome-controller.js`, per-job tab pool â†’ `per-job-tab-registry.js`, denial flags â†’ `denial-state.js` (byte-identical mirror locals synced at every write site), tmCommand bridge â†’ `tm-command.js`, shared-GNB recipe â†’ `gnb-tab.js` (delegating aliases). The 5 modules own all state + bridges | `start()`, `openAiStudioTab(jobId, topicName)`, `openGnbTab()`, `runWorkflow(payload)`, `setArtifactsReadyListener(fn)`, `reconnectAfterWsDrop(payload, lectureTitle, wsErr)`, `withWsReconnect(payload, lectureTitle, fn, options)` (B-111), `registerAiStudioTab`/`getAiStudioTab`/`unregisterAiStudioTab`/`getAiStudioTabRegistry`/`evictOldestTabIfAtCapacity` (delegated) |

**REWRITE COMMIT 5 COMPLETION (2026-09-05):** the split is LIVE. The 6
concerns all have their own module â€” `chrome-controller.js`
(Chrome lifecycle), `per-job-tab-registry.js` (the per-job tab Map + LRU),
`denial-state.js` (denialSeen + verifiedClean + the gates), `tm-command.js`
(the CDP bridge with WS-aware + context-lost retry), `gnb-tab.js` (the shared
GNB tab recipe), and `chrome-ai-studio.js` (the orchestrator that delegates
to all five). **Test-only CDP hook:** `electron/main.js` honors
`MST_TEST_CDP_PORT` (default OFF) â†’ `app.commandLine.appendSwitch(
'remote-debugging-port', ...)` so the Playwright app-driver
(`scripts/test/helpers/app-driver.js`) can drive the app's OWN home screen
for the add-topic case. The shipped exe / normal dev runs are unaffected.

---

## 3. The renderer (UI) modules

| Module | Owns |
|---|---|
| `renderer/index.html` | The static HTML skeleton: top pill, MST menu, central topics panel, modals (settings, dispatch, artifacts, edit-tracking), notification center, edit-tracking modal skeleton |
| `renderer/styles/main.css` | Design tokens, dark glassmorphic theme, home screen layout, pill menu, central topics panel, modals |
| `renderer/js/renderer.js` | The home screen render logic, Add Topic modal, Edit Tracking modal, MST pill menu hover, per-topic card click, settings persistence, theme accent application, OpenRouter bridge, background image picker |
| `mst-automation.user.js` | The TamperMonkey body injected via CDP into every AI Studio / GNB / Panopto page. Exposes `window.mstTM.runCommand(command, payload)`. **The orchestrator calls this for ALL page interactions.** |
| `mst-tampermonkey-header.txt` | TM header template for manual browser testing |

---

## 4. The v3 doc format (the data structure behind every topic)

One tracker doc per exam at:
```
Course_Files/<Semester>/<Exam Name>/<Exam Name> <Semester> Tracker.md
```

H1 sentinel: `# <Exam Name> <Semester> Tracker`. Front matter (under the
H1, before any topic section):
```
- Exam: <name>
- Semester: <semester>
- Exam Date: <M/D/YYYY>
```

**There is NO `Block:` line and NO `Week:` line.** The legacy v2
`*SRS + Notes.md` files in `Block/...` folders are NOT read by the home
panel. v2 migration is a one-time tool, not live behavior.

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
  "sessionLog": [...] }
```

```notes
...the topic's notes content...
```

---
```

The Topic ID is a stable UUID v4 generated by the renderer at Add Topic time.
The id NEVER changes (renaming a topic updates the `## ` heading and
`srs.name`, the id stays).

The parser (`fileOrganizer.parseSrsSections()`) is **lenient** on partial
data: missing or empty `srs` fence â†’ empty defaults; missing or empty
`notes` fence â†’ empty string. It never throws on partial data.

Topics are loaded via `fileOrganizer.readAllFutureTrackerTopicsForRenderer()`
which filters to **future exam dates only** (today and later; past is
excluded per user rule). The v3 home panel NEVER shows past-dated topics.

---

## 5. The denial state (hoisted, module-scope)

In `chrome-ai-studio.js`, two boolean flags are MODULE-SCOPE (not workflow-scope):
- `denialSeen` â€” "any denial recovery has run in this workflow"
- `verifiedClean` â€” "a clean generation has been verified for this workflow"

These are hoisted so `recoverFromDenial` (a sibling function, not a closure)
can read them. After the rewrite, they'll live in `denial-state.js` as
explicit getters/setters (`getDenialSeen()`, `setDenialSeen(v)`).

The contract:
- When `denialSeen === true AND verifiedClean === false`: skip GNB prep
  (B-104) AND keep Chrome window visible (don't minimize).
- When `denialSeen === true AND verifiedClean === true`: REVERSE â€” GNB
  prep runs, window minimizes, workflow continues (B-108).
- When `denialSeen === false`: normal flow.

The DENIAL is detected by `countPageDenials()` (the page-side script that
scans `document.documentElement.textContent` recursively for the two
specific phrases: `"Failed to generate content: permission denied. Please
try again."` and `"An internal error has occurred."`).

The DELTA check (B-105) compares counts BEFORE and AFTER a stream close â€”
a stale phrase from a previous failed run does NOT trigger recovery.

---

## 6. The per-job isolation (B-100)

Every payload that leaves the main process and crosses into a hidden window
(AI Studio, GNB, Panopto) carries `jobId` AND `topicName`. The main
process keeps `Map<windowId, jobId>` (or `Map<jobId, ...>` for the per-job
tab pool) and verifies on every result. A mismatched jobId on a result
REJECTS the result with a logged warning.

`MST_FORCE_DENIAL=1` (env var on the test driver) makes the AI Studio
backend deterministically return the permission-denied phrase, so the
B-104 / B-108 path can be tested without a real flaky backend.

---

## 7. The op-emitter contract (B-96)

The AI returns OPS, not full state. Closed vocabulary:
- `set_next_review_date` â€” `value: "MM/DD/YYYY"`
- `clear_next_review_date` â€” (no fields) â€” **NEW 2026-09-19 (user decision):** sets `nextReviewDate` to null. Emitted ONLY when archiving a topic (with `set_next_session_type: "Topic Archive"`).
- `set_performance` â€” `value: "Good" | "Needs Work"`
- `set_next_session_type` â€” `value: <session type>` (Stage 1, Aided Comprehensive Review, Unaided Comprehensive Review, Weakness-Focused Review, **Topic Archive** â€” the terminal state, 2026-09-19)
- `set_streak` â€” `value: <int â‰¥ 0>`
- `add_user_constraint` â€” `value: <string>`
- `remove_user_constraint` â€” `value: <string>`
- `add_unresolved_weakness` â€” `concept: <string>`, `detail: <string>`
- `move_to_resolved` â€” `concept: <string>`
- `log_session` â€” `type: <session type>`, `level: "Good" | "Needs Work"`

Idempotency rules (the app enforces; the AI can be slightly careless):
- `set_*` always overwrites
- `add_unresolved_weakness` dedupes by `concept` (case-insensitive); updates `detail` and bumps `lastSeen`
- `move_to_resolved` is a no-op if the concept is not in `unresolved`
- `log_session` dedupes by `date + type`
- `add_user_constraint` dedupes by exact string match
- `remove_user_constraint` is a no-op if absent

The app validates every op BEFORE applying (warn + skip on invalid). The
app NEVER aborts the whole update on a single bad op.

---

## 8. The Edit Tracking modal (B-97)

The user's one path to edit tracking state. The AI is an assistant, not an
autocrat â€” the user can override the AI's ops by editing the form and saving.

Form fields (in order): Topic Name, Next review date, Performance level,
Streak, Last session date, Next session type, User constraints,
Unresolved weaknesses, Resolved weaknesses, Session log (READ-ONLY),
Notes (READ-ONLY).

Buttons: Save (reads form state at click time), Cancel, Delete (gated by
typing the topic name).

`Save` writes the section back via `fileOrganizer.writeTopicSection()`,
preserving the notes fence verbatim.

`Delete` calls `fileOrganizer.removeTopicSection()` + `deleteLectureFolder()`
+ `data.clearThread()` atomically.

---

## 9. The log format (enforced by the test harness)

Every line the app writes to stdout/stderr matches:
```
[MST hh:mm:ss.ms]: [Scope] message
```

- `hh:mm:ss.ms` is 24-hour time with milliseconds, zero-padded.
- `Scope` is one of: `Main`, `AI Studio`, `GNB`, `Renderer`, `Panopto`, `Transcript Watcher`, `Notes Generator`, `File Organizer`, `Notification Poller`, `OpenRouter`.
- The prefix comes ONLY from the centralized helper in `electron/main.js` (`log()`, `warn()`, `err()`) and the preload's `console.log` relay. The AI MUST NOT construct log timestamps manually.
- The `app:log` IPC channel relays renderer console lines through the same helper.

---

## 10. Known project facts (avoid re-diagnosing solved problems)

- **The taskbar-hide approach was REPLACED with fullscreen-on-focus (2026-09-17, contract #102):** the old approach (2026-09-10) flipped the GLOBAL Windows "Automatically hide the taskbar" setting (`StuckRects3` â†’ `Settings` byte 12) and restarted explorer.exe on every focus change. It was destructive â€” a hard kill (taskkill /F, crash, power loss) left the taskbar hidden with no app running to restore it (seen live 2026-09-17: the user's taskbar stayed hidden after the app closed), and the app window did not expand to fill the freed space (a black strip remained). The app now enters FULLSCREEN at start + on focus (`mainWindow.setFullScreen(true)`) â€” Windows natively hides the taskbar for fullscreen windows, no registry change, nothing global to restore â€” and leaves fullscreen on blur/close/quit. **Manual control (2026-09-17):** the pill menu's â›¶ button toggles the WINDOW's native fullscreen via the `window:toggle-fullscreen` IPC (the old HTML5 document fullscreen API did nothing visible because the window is already native-fullscreen). A manual exit sets `manualFullscreenExit` so the focus handler stops forcing fullscreen until the user re-enters or restarts; blur-triggered leaves are guarded by `leavingForBlur` so Alt-Tab auto-fullscreen keeps working. `saveWindowState()` uses `getNormalBounds()` when fullscreen so the saved size is the pre-fullscreen size. **CUSTOM TITLE BAR (2026-09-17, contract #110):** the native Windows title bar is REMOVED (`frame: false` on the main BrowserWindow â€” the hidden AI Studio/GNB/Panopto/D2L windows keep their native frames). A glassy pill (`#window-controls`, top-right, matching the top-pill's glass) holds three buttons: minimize (`window:minimize`), fullscreen (`window:toggle-fullscreen`; the icon swaps expand/compress via the `window:fullscreen-changed` push + the boot `window:get-state` query), and close (`window:close` â†’ the existing close-to-tray handler, contract #6). The pill is CLICKABLE-ONLY. **The top indicator pill (`#top-pill`) is the window's drag handle** (`-webkit-app-region: drag`): on `mousedown` the renderer calls `window:prepare-drag` which exits fullscreen FIRST if needed (the OS will not move a fullscreen window â€” the native title-bar restore-on-drag behavior; the `leave-full-screen` handler sets `manualFullscreenExit`, so auto-fullscreen pauses after a drag) and closes any open menu/player; double-clicking the top pill toggles fullscreen. The top of the app looks EXACTLY as it did in fullscreen â€” no drag strip, no extra chrome. Test case: `scripts/test/cases/taskbar.js` + `scripts/test/cases/titlebar.js` (titlebar written 2026-09-17; NOT run that task â€” the user tests manually).
- **The window-controls pill AUTO-HIDES (2026-09-17, contract #110 update):** the pill starts with the `wc-hidden` class (opacity 0 + visibility hidden + pointer-events none â€” NOT the global `.hidden` utility, which is `display:none !important` and would collapse the pill's layout, breaking the reveal-zone rect math) and the renderer reveals it ONLY while the mouse hovers in a zone around it â€” 2Ã— the pill's width and 2Ã— the pill's height, centered on the pill (`updateWindowControlsVisibility` on a document `mousemove`; the zone is a computed rect, no extra DOM element, nothing to block clicks). Leaving the zone fades it away (0.2s opacity/visibility transition). The pill stays laid out while hidden so `getBoundingClientRect()` keeps returning its real position for the zone math. **MST-menu hover (2026-09-17 fix):** the top-pill is a drag region, and on Windows a REAL mouse over a `-webkit-app-region: drag` element does NOT fire `mouseenter`/`mouseleave` (the OS treats the region as the window caption) â€” so the MST menu now opens/closes from a document-level `mousemove` rect check (`updatePillMenuHover`, the same pattern as the reveal zone; a `pillDragSuppressUntil` guard stops a drag from re-opening the menu). The harness's CDP-injected mouse bypasses the OS hit-test, so a harness PASS does NOT prove the real-mouse hover works â€” the user must verify the menu opens with a real mouse.
- **NotebookLM's page CSS gives `<body>` `isolation: isolate`**, which traps every element attached to `<body>` in a stacking layer BELOW the overlay skin and left panel (both attached to `<html>`). All pop-up windows created by the page script MUST be mounted via `document.documentElement.appendChild()` â€” never `document.body.appendChild`.
- **NotebookLM enforces TrustedScripts:** Tailwind CDN, `<script>` injection, and remote code loading are blocked. PDF.js is INLINED in the page script (in `mst-automation.user.js`); use `window.ensurePdfJsReady()` to get it.
- **Radix dropdown menus in Open Notebook toggle on pointerdown:** opening them requires a pointerdown-only sequence (no trailing native click()), and they must be looked up per-trigger via `aria-labelledby`.
- **Open Notebook is a React app:** NEVER move (`appendChild` elsewhere) or remove React-rendered DOM nodes â€” moving breaks reconciliation (`NotFoundError: removeChild`) and a moved node's click never reaches React's delegated listener, so its handlers silently die. To make React content vanish, HIDE an ancestor panel with `style.display='none'` instead of deleting it; hidden-but-in-place nodes stay alive and clickable for automation.
- **AI INSTRUCTION VERSIONS (CRITICAL):** the system instructions live in `AI_Instructions/AI_Studio_Notes_Algorithm.md`, `AI_Instructions/GNB_Instructions.md`, and `AI_Instructions/OpenRouter_Instructions.md` (the OpenRouter file is the tutor's system prompt â€” the ENTIRE file is sent with every OpenRouter request). ANY modification to any of these files MUST increment its version number (v1.0 â†’ v1.1 â†’ â€¦) in the SAME edit. The version lives in the title line. Forgetting the bump means the sync will never detect the change. **NO CHANGELOG (user mandate 2026-09-18):** the instruction files contain ONLY the current instructions â€” no version history, no "what changed" notes (the v2.3 OpenRouter file shipped an 18-line changelog the AI read on every request; the user banned it). Change history goes in this file instead.
- **Instruction-sync safety:** never update an AI's instructions when the live version cannot be read unambiguously, and never while a Stage 1 session is running.
- **AI Studio tab focus on manual-run waits (REWRITE COMMIT 10, contract #88):** with concurrent jobs, Chrome shows ONE window with N tabs. The user could press Send on the WRONG tab. `focusAiStudioTabForManualRun()` brings the per-job tab to the front via CDP `Page.bringToFront` BEFORE every `waitForManualRun` (4 sites: PROMPT_READY, post-recovery WAIT_FOR_MANUAL, B-109 THINKING-TURN fast-fail, PHASE E new-denial).
- **Lecture count in the /create_lecture command (REWRITE COMMIT 10, contract #90):** the GNB AI no longer parses the source notes for 'Number of lectures:'. The count travels from the Add Topic form (`#at-lecture-count`) â†’ `gen:create-job` `numLectures` â†’ job â†’ `runWorkflow` payload â†’ `/create_lecture <topic> with N lectures`. `parseExpectedSlideCount(notes, numLectures)` prefers the payload count; the notes parser is the defensive fallback. GNB_Instructions.md is at v1.4.
- **GNB source titles are the TOPIC NAME (REWRITE COMMIT 10, contract #89):** the AI Studio notes algorithm v2.1 removed the 'MST Topic Notes:' prefix AND the 'Number of lectures:' header. The source card title is auto-named from the FIRST LINE of the pasted text, which is the topic name. `findMstTopicSourceCards` in `gnb-preload.js` was updated to match 'anything except System Instructions' (the old `startsWith('MST Topic Notes:')` matched NOTHING â€” `deleteTopicSources` was a silent no-op). The TamperMonkey `gnbDeleteTopicSources(exceptTopicName)` in `mst-automation.user.js` already had the per-job filter.
- **AI Studio extraction is Edit-button-ONLY (2026-09-09, contract #99):** the notes are ALWAYS extracted by clicking the Edit button on the DOUBLECHECK turn and reading the `ms-autosize-textarea` data-value. The â‹® "Copy as markdown" fallback and the `.model-prompt-container` DOM-scrape fallback are REMOVED (both broken: the menu never writes the clipboard, and the scrape reads the PROMPT, not the response â€” Test1 2026-09-09 11:43:48 scraped 1869 chars with no topic name â†’ TOPIC_MISMATCH â†’ 0 notes). If the Edit button is not found after a ~15s patient retry, the page returns `'EDIT_BUTTON_NOT_FOUND'` and the orchestrator hard-refreshes the tab (CDP `Page.reload` + re-inject) and re-calls ONCE, re-looking for the DOUBLECHECK turn by the exact end sentence (`DOUBLECHECK_MARKER`). Only if the Edit button STILL cannot be found for the doublecheck notes specifically does the job fail.
- **The artifact â‹® button is a WRAPPER (2026-09-16):** Google wrapped the GNB Studio-panel â‹® button in an `<nb-icon-button>` â€” the `.artifact-more-button` class is now on the WRAPPER and the real menu-trigger is the inner `<button class="mat-mdc-menu-trigger">`. Clicking the wrapper does NOT open the menu (seen live 2026-09-16 15:32-16:24: "menu was []" for every artifact; the user's manual click on the inner button worked and the app's next scan pass completed the download). The sweep's download/traceability/delete-from-Studio code in `gnb-tab.js` (and the sources-panel delete in `mst-automation.user.js`) now resolve the inner button first (`el.querySelector('button') || el`) before clicking. The sources-panel â‹® (`.source-item-more-button`) got the same defensive fix.
- **The settings modal is a TWO-PANEL shell (2026-09-16, contract #106):** `#settings-modal` is a transparent flex ROW holding two identical glass `.settings-panel` children. `#settings-panel` is the main menu (NO âœ• â€” the Done button closes it); `#settings-browse-panel` is the "Browse Models" catalog that slides in to the right. The shell's `width` transitions 460px â†’ 932px (`.browse-open`) while `transform: translate(-50%, -50%)` re-centers it every frame, so the main panel slides left and the two panels center together. The catalog (`#set-model-catalog`) lists ALL models from `openRouter.listModels()` (cached in `state.modelCatalog`), **sorted alphabetically by name**, with a **search box** (`#set-model-search`) that filters live by name/id; each row's `.model-star` is an SVG 5-point star that fills with `var(--mst-accent)` when the model is a favorite. Favorites come ONLY from star clicks (`toggleFavorite`) â€” the old auto-add of the first 20 models on key save is REMOVED. The Google Docs Backup option is gone; `gas-sync.js` remains inert/unwired. Text fields persist on debounced `input` (400ms) so nothing is lost if the app closes without blurring; the API key stays on blur/Enter (never encrypt per keystroke). The saved OpenRouter API key is RESTORED into the Settings field at boot via the `openrouter:get-key` IPC (the field is type=password, so the key stays masked).
- **The topics panel is NEXT-EXAM ONLY (2026-09-17, user rule):** `readAllFutureTrackerTopicsForRenderer()` scans every tracker in Course_Files and keeps ONLY the trackers whose exam date is the EARLIEST STRICTLY-FUTURE date (today counts as past); multiple trackers sharing that date are ALL included; later-future and past trackers are ignored. The renderer then filters to topics due today or in the past (`isDueForStudy` â€” `nextReviewDate <= today`; new topics with no date count as due today). This is the data source for BOTH the renderer's boot load (`files:list-v3-topics`) AND the tracking-doc watcher's `topics:changed` push.
- **The tracking-doc watcher was BROKEN and is FIXED (2026-09-17):** the watcher's start condition checked `f.listTopicsFromDocs` â€” a v2 function REMOVED in the v3 rewrite â€” so it never started in the packaged app ("Boot: The file organizer is not available â€” cannot start the tracking-doc watcher") and the topics panel never auto-refreshed after a tracking-doc change (the Stage 1 "Mark as Complete" button wrote the doc but the panel stayed stale). The condition now accepts the v3 read path (`readAllFutureTrackerTopicsForRenderer`), which the tick body already used. The panel now auto-refreshes within 5s of any tracking-doc change.
- **`parseSrsSections` was MISSING `nextReviewDate` (2026-09-17, pre-existing bug):** the parsed section object had `id, name, meta, performance, nextSessionType, userConstraints, weaknessesLog, sessionLog, notes, docPath` but NOT `nextReviewDate` â€” so every topic's `srsState.nextReviewDate` was `null` in the renderer, `isDueForStudy` treated EVERY topic as a new topic ("study today"), and the topics panel showed all topics (all tagged "New Topic") and never dropped a completed one. FIXED: the section now carries `nextReviewDate` (the raw srs field), so the due-today filter works and a completed topic (next review tomorrow) leaves the panel.
- **Topic-card tags (2026-09-17, user request):** EVERY card shows a SESSION-TYPE tag with a CONDENSED label â€” "New Topic" (for Stage 1 / empty / unknown), "Aided Review", "Unaided Review", "Weakness Review". "Stage 1" is NEVER shown as a tag. The full session type name is retained in the tracker doc + Edit Tracking modal; only the card tag is condensed (`sessionTypeTagLabel`). Separately, an "Overdue Â· MM/DD/YYYY" tag shows ONLY when the topic was due in the past (`nextReviewDate < today`); due-today and new topics show ONLY the session-type tag (the old "Due Today" / "New Topic" status badges are gone). The red "No AI Lecture" tag (contract #104) is unchanged and still shows on Stage 1 cards whose AI Lecture files are missing.
- **Stage 1 Exit + "Mark as Complete" buttons (2026-09-17, contract #107):** the X in the viewer's top-right is REMOVED. A separate **Exit** button sits to the RIGHT of the top indicator pill (JS-positioned from the pill's bounding rect â€” `positionStage1PillButtons()` â€” because the pill's width changes as the audio time + slide counter update), styled EXACTLY like the legacy AutoMST Exit button (red `#ff4757`, transparent, 1px border, 4px 12px, 11px, radius 12px, letter-spacing 0.5px). On the LAST slide a **"Mark as Complete"** button appears BELOW the pill (shifting below the player panel when it is open), accent-colored, and HARDCODES the Stage 1 tracking update â€” NO AI, NO confirmation. The update is a READ-MODIFY-WRITE (`file-organizer.js#completeStage1Session`): it re-reads the tracker doc, applies ONLY performance Needs Work + lastSession today + nextReviewDate tomorrow + nextSessionType per the v7.0 Rule 1 progression (`nextSessionTypeAfter()` â€” Stage 1 â†’ Aided Comprehensive Review) + a session-log OBJECT `{n, date, type, level}`, and writes back under `withDocLock`. The notes fence is extracted and passed back so it is NEVER wiped. On success the viewer closes and the topics panel refreshes via `topics:changed` (the topic's next review becomes tomorrow, so it drops out of the due-today panel).
- **~~`tracking:request-ops` has NO main.js handler~~ — CORRECTED 2026-10-04, THE CODE WINS.** This 2026-09-17 note was WRONG: `ipcMain.handle('tracking:request-ops', ...)` **does exist** in `electron/main.js` (it normalizes the topic to the srs-fenced shape, builds the system prompt from `renderTopicStateForAi` + the notes, calls `openRouter.requestOps`, applies the ops and returns the post-change topic — ~line 4240). It is also what the Aided Review's Phase D calls every day.
- **THE CARD MENU'S "Open in Explorer" + "Update Tracking" ARE GONE (2026-10-05, user request).** The user will never update tracking outside a study session and never wants the tracking doc in Explorer. Both buttons were dead code: "Open in Explorer" called `window.mst.app.openInExplorer`, which the preload NEVER exposes (the bridge is `revealInFolder`), so it always fell through to a log line; "Update Tracking" called `runUpdateTracking`, which gated on `state.activeModel` (only ever set by the deleted chat screen) and passed no model, so main always answered `no-model`. **THE AI TRACKING FLOW IS UNTOUCHED AND STILL LIVE** — the review's final phase runs the same `tracking:request-ops` channel with a real model. **`state.activeModel` also STAYS** — it still picks the AI Studio notes model at job creation (renderer.js ~6442), so do not "clean it up" with the chat screen. **THE CARD `⋯` MENU NOW OPENS ON HOVER, NOT ON CLICK** (user request, same change): `mouseenter` on the button opens it; leaving EITHER the button or the body-mounted popup only SCHEDULES a 250ms close and entering either CANCELS it, because the popup sits 4px below the button and a naive close-on-leave would shut it mid-movement. Click still toggles (and still stops propagation so it cannot start a study session). Outside-click and column-scroll closes are unchanged. Applied to the topic card menu AND the Archive Quiz card menu. Tests: `home-layout.js` `popupStyle` + `archive-quiz.js` now dispatch `mouseenter`, and `popupStyle` also asserts the two removed items are absent and "Edit Tracking" remains.
- **Edit Tracking Save WIPES the notes fence (2026-09-17, pre-existing bug):** the Edit Tracking modal passes `notes: ""` to `files:write-topic-section` (renderer.js ~2604, commented "preserve the existing notes fence"), but `writeTopicSection` REPLACES the notes body with the passed value â€” so saving the Edit Tracking modal EMPTIES the topic's notes. `completeStage1Session` avoids this by extracting + passing the actual notes. Flagged, NOT fixed in this task (it needs its own test + user sign-off).
- **N audios per lecture (2026-09-17, contract #108):** a topic with N lectures generates N audios + N slide decks â€” one audio per lecture, ALL Default length (Long is NEVER used for a lecture audio). The GNB instructions are at v1.5. The shimmer delta (`gnbWaitForShimmerVerification`) expects N audio + N slide shimmers. The sweeper (`topicIsComplete` / `downloadOneTopic`) expects N audios + N slides on disk. The download renames audios to `AI Lecture Audio for <topic> Part N.m4a` (multi) and parses each artifact's part from its Traceability note ("Part #") â€” the scan opens the Traceability dialog for EVERY artifact on multi-lecture topics and downloads ONE artifact per scan pass (serialized) so each file maps to the right part. `stage1:get-lecture-files` returns the `audios` array (sorted by part); the Stage 1 viewer plays them in sequence, swapping when the slide counter enters the next deck (audio K â†” deck K). `aiLectureReadyFor` requires the FULL set (N audios + N slides).

- **Per-window Panopto file names (2026-09-17, Test9):** the preload's part-number lookup (`findIndex` over the task's URL list) returns the FIRST match when two URLs are identical â€” so two windows with the same link BOTH named their file "Part 1" and the second download overwrote the first (only ONE video + ONE transcript resulted). FIXED: `startPanoptoDownloads` (main.js) now passes `expectedFileName` (the name `notes-generator.js` already computed, with the " - Part N" suffix) in each window's task, and the preload uses it verbatim (the URL-matching lookup remains only as a fallback). Two identical links now save as "Part 1" + "Part 2" and both are downloaded + transcribed. The user explicitly REJECTED a duplicate-URL guard in the Add Topic modal â€” the app must download each URL under its own name, not refuse to launch.
- **GNB-first ordering (2026-09-17, Test10/Test11):** `start()` used to short-circuit on `chromeController.isRunning()` â€” which is `!!chromeProc`, true the moment Chrome SPAWNS, long before the CDP endpoint, the GNB tab, and the GNB prep. A second job's `runWorkflow` therefore bypassed the in-flight launch+prep, opened its AI Studio tab early, and GNB prep's own `bringToFront` then stole the focus (seen live 2026-09-17 10:46:02-13: Test11's tab opened at 03.573, GNB prep stole focus at 04.805). FIXED: `start()` now shares the in-flight `_startPromise` (which includes GNB prep) and returns `true` only after a FULLY-completed start (the `_started` flag, set after `runGnbPrepAtStart()`, reset in `stop()` and at the top of every launch attempt). Every `runWorkflow` therefore waits for GNB prep, so the first AI Studio tab opens + is focused for the user's Send only after GNB is set up â€” the user's exact request.
- **AI Studio chat DOM â€” the thinking block is a SEPARATE `ms-chat-turn` (2026-09-17, Test10/Test11):** AI Studio renders the model's THINKING BLOCK as its own `<ms-chat-turn class="text-chunk-host thought-activity-host">` containing an `<ms-thought-chunk>` â€” it has NO Edit button (only Rerun + Open options). The doublecheck RESPONSE is a DIFFERENT `<ms-chat-turn class="text-chunk-host">` (no `thought-activity-host`) whose text ENDS with the marker sentence ("Doublecheck audit completed and finalized notes rendered on screen", no trailing period â€” the thinking block has the same sentence WITH a period in the MIDDLE of its text). The old Edit-extraction finder (`turn.querySelector('.model-prompt-container')` + `includes()`) matched the thinking turn â†’ `EDIT_BUTTON_NOT_FOUND` (seen live 2026-09-17 10:47:16-50, Test10). FIXED: the finder excludes turns containing `ms-thought-chunk`, requires the marker at the END of the turn's text (whitespace-normalized, optional trailing period), prefers the LAST matching turn, and skips turns whose `.turn-content` is empty â€” AI Studio VIRTUAL-SCROLLS out-of-view turns out of the DOM (their `.model-prompt-container` exists but `.turn-content` is an empty shell), so a finder that reads `textContent` of a scrolled-out turn gets nothing. The user-provided OuterHTML (2026-09-17) is the ground truth for this structure.
- **Tab focus at extraction (2026-09-17, Test1-3 run):** the stream-close bringToFront (after the doublecheck stream closes) used to fire UNCONDITIONALLY, so an EARLIER job's extraction stole the focus from a LATER job's tab that was waiting for the user's Send (seen live 12:20:33: Test1's stream-close raise stole the focus from Test2's tab, which was waiting for the user's Send at 12:20:39 â€” the user had to manually click Test2's tab). FIXED (3 layers): (a) the stream-close bringToFront now SKIPS the raise when a DIFFERENT job's tab is waiting for Send (`activePromptReadyWait.jobId !== payload.jobId` â€” the same guard `focusAiStudioTabForManualRun` already used); (b) the extraction queue item + the GNB QUEUE 1 paste RE-FOCUS the waiting tab after their work (the "Re-focused the waiting tab" log line); (c) `restoreChromeWindow(jobId)` now re-looks up the JOB'S OWN client by jobId (B-100) before falling back to the first registry entry â€” the old fallback always brought the FIRST job's tab to the front (the module-scope `aiStudioClient` is NULL on the normal path, the 2026-09-17 null-client bug), so Test2's and Test3's restores both brought Test1's tab to the front (seen live 12:21:21 + 12:21:34). The extraction queue item also logs an "after bringToFront" DIAG (`thisJobTabIsActive=true`) that the multi-generation test asserts for every topic. NOTE: the GNB QUEUE 2 (create lecture) still runs on the GNB tab without re-focusing a waiting tab â€” a follow-up if the user reports the GNB tab stealing focus during a wait.
- **Aided Review Phase A render-path fix (2026-09-18, contract #111):** Phase A now builds the SAME `.aided-output` + `.aided-thoughts` structure as Phase C (`buildAidedOutputPanel()`). The OLD `renderPhaseA` built a plain `.aided-markdown` box, so the streaming callbacks' `querySelector('.aided-output')` / `.aided-thoughts-body` returned null and BOTH the summary and the model's thoughts were silently dropped (seen live 2026-09-18: DeepSeek V4 Flash streamed 383K+ chars of reasoning with zero content â€” the user saw only the loading animation forever). The header now has the "Model Thoughts" toggle in Phase A. The expanded thoughts panel has **Stop** + **Retry** (user-approved): Stop aborts the in-flight OpenRouter stream via the new `openrouter:abort` IPC (main.js keeps a per-channel `AbortController`; `chatCompletion` accepts a `signal`; the renderer's `streamChat` returns `{ promise, abort }` and rejects with the `AIDED_STOPPED` sentinel so the catch suppresses the failure UI); Retry re-packages the prompt (re-reads instructions/tracking/notes) and re-sends the current phase's request. Also fixed: the heart-pulse loading SVG path (`../assets/` â†’ `../../assets/` from `renderer/js/` â€” the old path resolved to the non-existent `renderer/assets/`).
- **Aided Review streaming freeze fix (2026-09-18, contract #111):** a 674K-char reasoning run froze the app for 15 minutes (the pill clock stopped; Task Manager showed 4GB + "Very High" power). Root cause: EVERY reasoning delta did (a) a `log('Aided Review: reasoning delta +N chars')` â†’ IPC â†’ disk write (~22,000 lines in one run), (b) `body.textContent = aided.thoughts` (full accumulated text per delta), and EVERY content delta re-rendered the ENTIRE accumulated markdown (`updateAidedOutput` â†’ `renderInto` â†’ `el.innerHTML` â€” the 08:14/08:46 "Invalid array length" RangeErrors came from setting innerHTML to a huge mid-stream string). FIXED: (1) AUTO-HIDE â€” the Model Thoughts panel hides itself the moment real summary/feedback content starts (`aided.thoughtsAutoHidden`); (2) the per-delta reasoning log is REMOVED, replaced by a once-per-second `Aided Review: reasoning streamed â€” N chars so far.`; (3) the thoughts-panel DOM write is rAF-throttled (once per frame); (4) the markdown re-render is coalesced to ~10/sec (`scheduleAidedRender`, 100ms timer); (5) the `onContent`/`onReasoning` catches now include the first 3 stack lines. The full reasoning is still kept in `aided.thoughts` for the session save. Tests: `aided-review-real.js` gained an auto-hide check + a no-log-storm check (zero `reasoning delta +` lines).

- **THE REAL FREEZE ROOT CAUSE â€” the markdown renderer infinite loop (2026-09-18, contract #111):** the throttling fixes stopped the log storm but the app STILL froze while the summary streamed (seen live 12:04â€“12:18: the stream finished at 12:11:13 but the renderer did not process `done` until 12:13:14 â€” a 2-minute main-thread block, then `RangeError: Invalid array length` at `markdown.js:180` `html.push`). `renderer/js/markdown.js` `render()` infinite-loops on ANY line starting with `|` whose NEXT line is not a table separator (a lone `|`, a table row at the end of the streamed content, or a `|` line followed by a paragraph): the table branch is skipped (next line not a separator), the paragraph loop's stop-condition regex included `^\s*\|` so it REFUSED the line, no other branch matched, `i` never advanced, and the loop pushed empty `<p></p>` to `html` until the array hit 2^32-1 and threw. The AI's summary contains a markdown table (`| Pillar | How | Why |`), and while streaming a `|` line is always at the end of the partial content. FIXED: (a) `^\s*\|` removed from the paragraph stop-condition (a `|` line that is not a parsed table degrades to a plain paragraph); (b) a GUARD forces `i++` if the paragraph fallback ever consumes nothing. This also explains the earlier 08:14/08:46 "Invalid array length" runs and the 06:31 15-minute freeze.
- **Phase D single panel + streaming ops + today's date + session-log sync + stall watchdog (2026-09-18, contract #111):** (1) "Mark as Complete" now closes the two panels and shows ONE centered panel (`.aided-panel-single`) with the heart-pulse loading animation + "Generatingâ€¦" + the Model Thoughts block while the /updateSRS request streams; the Edit Tracking form renders IN that panel (`renderEditTrackingInPanel` â†’ `buildEditTrackingForm` â€” the same form builder the modal uses; `openEditTrackingModal` is now a thin modal wrapper). Cancel returns to the feedback view. (2) `openrouter.js` `requestOps` gained an optional `onDelta` (SSE parsing like `chatCompletion` â€” REASONING deltas only; the ops JSON is buffered and parsed at the end, never shown to the user); `main.js` `tracking:request-ops` accepts `payload.streamChannel` and relays reasoning deltas on it; the preload's `tracking.requestOps(topic, transcript, model, streamChannel)` passes it through. (3) `file-organizer.js` `renderTopicStateForAi` now prepends `Today's date: YYYY-MM-DD` (feeds BOTH the Aided Review system prompt AND the /updateSRS prompt); `AI_Instructions/OpenRouter_Instructions.md` bumped to **v2.3** â€” the next review date is ALWAYS calculated from TODAY'S date, never from the previous due date (the 2026-09-18 bug where the AI set nextReviewDate = today for an overdue session completed today). (4) In the Edit Tracking form, changing the Performance radio re-renders the session log's LAST entry to match, and Save writes the last entry's level = the chosen performance. (5) `streamChat` warns + notifies after 30s of silence ("The AI hasn't responded in N seconds â€” you can keep waiting, or press Stop and Retry.") â€” the AI provider can accept a request and send no data for minutes (seen live 12:14:28 â†’ 12:16:05, Request 2 produced zero reasoning + zero content for 1m37s; the retry worked in 23s). We cannot force the model to respond; the watchdog makes the stall visible and actionable.

- **OS NOTIFICATION SYSTEM (2026-09-19, contract #119, PHASES 1-2 DONE):** the app runs FULLSCREEN, which suppresses Windows' native toasts from OTHER apps. `notification-listener.py` (a `winsdk` Python worker) captures them — POLL-PRIMARY (`get_notifications_async` every 2s, diff by id) with a PUSH accelerator (`UserNotificationListener.add_notification_changed`) feeding the SAME dedupe set, because winsdk 1.0.0b10's event registration can throw `ELEMENT_NOT_FOUND` on some systems (seen live 2026-09-19). The first poll is a BASELINE (existing notifications marked seen, NOT emitted). The worker emits one JSON line per notification `{app, title, body, time, id, injected}` and SELF-FILTERS the app's own toasts (app name Medical School Tutor + a `--self-titles` blocklist — the app's own native notifications are the ones whose `app_info` getter is STUBBED in winsdk, so the title blocklist is the reliable filter). `os-notifications.js` (the main-process bridge) spawns the worker at boot, restarts it on crash (bounded backoff), applies THE HIDDEN-WINDOW RULE (only forward to the renderer when the window is VISIBLE — when hidden in the tray, Windows shows the native toasts itself, so forwarding would double them), and exposes `showNative` (native toast ONLY when hidden; click brings the app to the front) + `injectSynthetic` (TEST-ONLY). New IPC: `notify:listen-os` / `notify:os-event` / `notify:show-native` / `notify:test-inject` (test-only). The worker is packaged via `extraResources` → `<resources>/services/notification-listener.py` (Python cannot read inside the asar). The notif tester (`scripts/test/helpers/notif-tester.py`) is a modernized copy of the user's legacy `Notif_Tester.py` + `Custom_Notif.bat` (originals untouched) — fires REAL Windows toasts via PowerShell's `ToastNotificationManager` with `--once` / `--count N` / `--continuous` modes and a configurable `--app` name (so the harness can verify the self-filter by sending a toast as Medical School Tutor). PHASES 3-7 (DONE): the renderer engine (`renderer/js/notifications.js` — the `notify()` bus, severity taxonomy, queue/stack/lifecycle, live progress toasts, persistent history + unread count, focus mode, privacy), the bell + Electric Pulse style (circular bell left of the pill, diameter = the pill's height, minimal bell emoji, NO count badge; the pulse travels bell to the pill's CENTER only, then a yellow circle appears below the pill and MORPHS into the card - NO beam; on dismiss the card reverses into the circle, the reverse pulse travels back to the bell, and the bell STAYS amber until hover; the toast stack is pointer-events:none + hidden when empty so it never blocks clicks), the other 4 styles (Liquid Glass Droplet bottom-right, Gravity Well top-center, Ink Drop bottom-left, Morphing Blob center), the Settings dropdown + live preview + focus/privacy/native toggles (`notifStyle`/`notifFocusMode`/`notifHideContent`/`notifNativeEnabled`), and the `notifications.js` harness case. PHASE 8 (the final contract/docs pass + the user's manual verification) is PENDING.
- **OS NOTIFICATION SYSTEM round 2 (2026-09-19, the user's manual-test fixes):** (1) **FULLSCREEN CAPTURE FIXED — the worker is now POLL-PRIMARY.** The winsdk PUSH callback only fires when Windows actually DISPLAYS the toast; a fullscreen app suppresses the display, so the push-first design missed EVERY silenced notification. Polling reads the notification STORE (populated regardless of display) — the old script's proven approach. (2) **PAIRS FIXED — shared id-dedupe.** Both the push callback and the poll check ONE `seen` set keyed by notification id, so a notification can never be emitted twice (the old push path had no dedupe — the "pairs" the user saw, ). (3) **BELL IS A STATIC YELLOW BUTTON** (user request) — the infinite `mstBellPulse` box-shadow animation is REMOVED (distracting + constant repaints — a major contributor to the "Very High" power usage); the bell emoji is 40% of the button (was 55%). (4) **ELECTRIC PULSE IS SMOOTH (transform-only)** — the pulse is a glowing DOT (`#mst-notif-pulse::before`) animated with ONLY `transform: translateX()` + `opacity` (graphics-card accelerated) from the bell's center (`--pulse-origin`) to the pill's center (`--pulse-travel`); the card morph keeps the glass static and uses a yellow circle OVERLAY (`::before`, transform + opacity only). (5) **STACK POSITIONING BUG FIXED** — `applyStackPlacement` now RESETS every position property (left/top/right/bottom/transform) before applying the current style (a leftover transform from a previously-used style shifted the next style's stack up-left and cut it off). (6) **MORPHING BLOB MOVED** from dead-center to top-center below the pill (same as Gravity Well). (7) **POWER FIXES** — the 500ms bell re-position interval skips when the pill rect is unchanged; the infinite box-shadow animations are gone. (8) **HARNESS** — `notif-tester.py` logs a `HH:MM:SS.mmm` timestamp per line; the `notifications.js` case gained a delay + no-duplicates check (3 real toasts at 2s intervals, each shown exactly once within an 8s budget, delays reported) and now creates the AppDriver (it was missing). (9) **REVERSE-PULSE BOUNCE FIXED (2026-09-20)** — the "bounce back to the middle" was NOT the duplicates: `playElectricPulse`/`playReversePulse` only removed the class they were about to add, so the other class stayed on `#mst-notif-pulse`; when the reverse timer removed `reverse`, the still-present `active` rule RESTARTED the forward animation (bell → center). Both functions now clear BOTH classes before adding their own, so each pulse plays exactly once.
---

## 11. The hidden-window partitions

- `persist:mst` â€” the personal Google login. Used by AI Studio (per-job tabs) and GNB (shared tab).
- `persist:panopto` â€” the school login. Used by Panopto (hidden) and D2L (one-time visible).

The school session is COMPLETELY isolated from the personal Google login
(school SSO vs Google). AI Studio and GNB share the Google login, so they
share `persist:mst`.

---

## 12. The two main hidden-window flows (B-31 + B-46)

**AI Studio flow** (per-job, B-101):
1. Renderer calls `notesGenerator.createJob()`.
2. Notes Generator serializes through `enqueueAiStudio` (the AI Studio launch queue).
3. The orchestrator opens a DEDICATED tab for the job, runs the 5-step workflow, sends notes back.
4. The per-job tab pool (`aiStudioTabsByJob` Map) is keyed by `jobId`. LRU eviction caps at 3 concurrent tabs.

**AI Studio READINESS QUEUE** (2026-09-09 prompt-ready focus queue â†’
2026-09-16 readiness queue, user-approved): the ENTIRE readiness sequence â€”
tab open, `setupAndRun`, PROMPT_READY, wait-for-Send, thinking-turn, and the
denial recovery â€” is ONE serialized queue item (`enqueueAiStudioReadiness`,
a Promise-tail queue, same pattern as the GNB queues). Only ONE tab is ever
mid-setup or waiting-for-Send at a time, so the user can never press Send on
a second primed tab (the exact failure seen live 2026-09-16 14:05:03:
Test2's waitForManualRun started after the user had already sent on Test2's
tab, so it waited for a NEW manual run that never came and the doublecheck
was never sent). The queue HALTS until the user sends the prompt AND the
Thinking block appears WITHOUT a denial; only then does it move to the next
tab. The TAB OPEN is part of the queue item (2026-09-16 user request â€” a
second topic's tab must NOT appear while the first is waiting for Send; seen
live 15:06:50 Test4's tab opened while Test5 waited). `activePromptReadyWait`
tracks the tab being readied / waiting for the user's Send so (a)
denial-recovery focus calls for a DIFFERENT job skip the window/tab raise
(only the notification is shown), and (b) a new tab opened while a wait is
active opens SILENTLY (`openAiStudioTab` re-focuses the waiting tab). The
think-turn wait runs INSIDE the queue item; the post-guard code reuses its
result (the `if (thinkingResult === undefined)` guard skips a second wait on
the denial-recovery path). The `aiStudio.waitForManualRun` page command
accepts `treatRunningAsSent` (2026-09-16): on the normal PROMPT_READY path it
is `true` â€” a running generation at wait start means the user ALREADY pressed
Send, so the wait returns `GENERATION_STARTED` immediately; the
denial-recovery sites keep the default `false` (the app's own resend must
stop before watching for the user's manual retry).

**GNB flow** (shared, B-101 step 4; TWO-QUEUE serialization 2026-09-09, B-97):
1. After AI Studio notes are extracted, the orchestrator enqueues the topic
   into QUEUE 1 (notes injection) â€” the GNB tab pastes + inserts ONE topic's
   notes at a time (one Copied text window) and waits for the source to
   finish processing (spinner gone).
2. When the source is processed, the topic moves to QUEUE 2 (create
   lecture): capture the shimmer baseline â†’ send `/create_lecture` â†’ run the
   artifact phase (shimmer verify + delete chat + onShimmerVerified/
   onShimmerFailed) INSIDE the queue. The queue tail advances only after the
   shimmer PASSED + the chat was deleted, so the next topic's
   `/create_lecture` is never sent while GNB is still generating the
   previous topic's artifacts.
3. FAIL FAST (user decision, option c): a topic whose notes never reached
   GNB (no tab / prep not ready / paste failed / source never processed
   within 90s) is marked failed â€” no `/create_lecture` for a topic without
   a processed source; the boot sweep is the recovery path.
4. The artifact DOWNLOAD is handled by the artifact sweeper (boot / refresh),
   NOT the job. The job is DONE at shimmer PASS (2026-09-08).

The B-31 contract: minimize only after GNB prep succeeded. The window is
restored when the doublecheck stream closes (the 2nd close, B-81).

---

## 13. The Document Sync via the transcript watcher's radar sweep (B-103)

The radar sweep in `transcript-watcher.js` runs every 5s. It watches
`Course_Files/`. When a new file appears:

- **Video files** (.mp4/.mkv/.avi/.mov/.webm) â†’ transcribed by Whisper
- **Doc files** (.pptx/.ppt/.docx/.doc) â†’ converted to PDF via PowerShell COM (B-103)

Both kinds are processed in priority order: one video at a time, then one
doc per tick. Pre-existing files at boot are added to `baselineIgnore` and
NEVER reprocessed (B-32).

`baselineIgnore` is keyed by NORMALIZED path (case-insensitive on Windows).
`processing` prevents the same file from being processed twice. On success,
the file is added to `baselineIgnore`. On failure, the file is ALSO
added to `baselineIgnore` (quarantine) so the next sweep does not loop on
the same broken file.

---

## 14. The transcript watcher's auto-conversion path (B-103)

`convertDoc(filePath)` in `transcript-watcher.js`:
1. Skip if not `.pptx`/`.ppt`/`.docx`/`.doc`.
2. Skip if already in `processing`.
3. Build the PowerShell COM script (`doc-converter.js#buildPowerShellScript`).
4. Launch via `execFile('powershell.exe', ...)` with 120s timeout.
5. On success: PDF verified on disk â†’ original moved to `_archive/`.
6. On failure: original stays in place; `baselineIgnore` is added so the next sweep does not loop.

The shared helper is `doc-converter.js#convertOneDoc()` â€” used by BOTH the
Launch Generation pipeline (`convertDocsToPdf` in main.js) AND the radar
sweep (B-103).

---

## 15. The "Lessons from the 100 fix commits"

These are observations from the project's history. The next AI should
recognize them as patterns to avoid:

| Pattern | What went wrong | How the rewrite prevents it |
|---|---|---|
| Module-scope flags accumulating | `denialSeen`, `verifiedClean`, `chromeProc`, `aiStudioClient`, `gnbClient` all in one file. Every fix added new state to coordinate. | After the rewrite: state goes in `denial-state.js`, `chrome-controller.js`, etc. â€” one module per concern. |
| The behavior spec files as postmortem log | 100 fix commits in 2 weeks, all "fixing" the spec | The contract registry is the source of truth, updated in the same commit as the code change. |
| "Fails when the user actually runs it" | AI tests in the chat context verified that JS files loaded, not that the app worked | The new harness runs the REAL app on the user's REAL machine and reports plain English PASS/FAIL with diagnostic evidence. |
| The 3,571-line chrome-ai-studio.js | One file, six concerns, every fix in the same file | After the rewrite: 6 modules, ~200-600 lines each, each fix touches one file. |
| The legacy userscripts (`gemini-notebook-overlay.user.js` 9,123 lines, `open-notebook-ui-manager.user.js` 2,146 lines) | Dead code in the new architecture, but still in the working copy | After the chaff delete: only `mst-automation.user.js` remains (the slim CDP-injected version). |
| `chrome-ai-studio-manual-send.js` (the PHASE 16 copy) | A 3,834-line copy of the 3,571-line file with one opt-in branch | After the rewrite: the manual-send branch is inlined as an opt-in in the orchestrator. One file. |

---

## 15c. The Test1 GNB-handoff crash (2026-10-03) — a scope bug that silently killed the entire notes pipeline

The user ran Test1. AI Studio generated the notes quickly, the app clicked Edit
and read 3,732 characters, and the notes were even written into the tracker
document — then Chrome closed and the notes never reached NotebookLM.

**The whole notes pipeline had been dead since 2026-10-02** (when the
notes-integrity fingerprint was added), on every topic, and nobody noticed
because the symptom looked like a Google/NotebookLM problem.

### Root cause: three sibling closures, one shared value

`chrome-ai-studio.js#runWorkflow` drives three **sibling** callbacks — they are
all direct children of `runWorkflow`, not nested inside one another:

1. `enqueueExtraction(jobId, async () => { ... })` — clicks Edit, reads the notes
2. `enqueueGnbNotesInjection(jobId, async () => { ... })` — pastes into NotebookLM
3. `enqueueGnbCreateLecture(jobId, async () => { ... })` — sends `/create_lecture`

`extractedNotesHash` was declared with `const` inside #1 and read inside #2.
Sibling closures cannot see each other's locals, so JavaScript threw
`ReferenceError: extractedNotesHash is not defined` on every single run, before
a single character was pasted.

**THE RULE:** a value that step N produces and step N+1 consumes must be declared
in a scope that ENCLOSES BOTH — i.e. in the `runWorkflow` body, never inside
either callback. The queue callbacks are siblings, not parent/child.

### Two lessons that cost the most time

1. **A diagnostic must never be able to fail a job.** The fingerprint is purely
   informational (logged at each hop so a human can verify byte-exact transfer).
   It was computed outside any guard, so a one-word bug in a *log line* killed
   the entire pipeline. Diagnostics get wrapped in try/catch.
2. **Never discard a failure reason.** `failJob()` dropped its `reason` and
   called `onShimmerFailed(jobId, topicName)`; the notes generator then
   hardcoded "Shimmer verification failed". So a code crash — which happened
   long before any shimmer check — was reported to the user as a shimmer
   problem. **That mislabel sent the entire investigation in the wrong
   direction**, and it is the single most expensive part of this incident. The
   reason is now threaded through every hop: `chrome-ai-studio.js` →
   `main.js`'s `setShimmerResultListener` wrapper → `notes-generator.js`.
   **A signature change that is not threaded through EVERY hop is a no-op** —
   `main.js` wires the listener with a two-argument arrow, which silently
   swallowed the new third argument until it was checked.

### The test, and why it was proven against the broken code

`scripts/test/cases/gnb-handoff.js` — four deterministic checks, no page, no
model, no network, no app. Before trusting it, it was run against **both** the
current source (4/4 pass) **and** the pre-fix source from git (4/4 FAIL, naming
`extractedNotesHash` exactly).

**That verification caught two bugs in the test itself**, both now documented in
its header:

- A scanner that blanks template literals reports the BROKEN code as CLEAN,
  because the offending reference sat inside a `${ ... }` interpolation.
  Content analysis must **keep** `${ ... }` and drop only the surrounding prose.
- Quoted strings must be blanked too, or `.split('\n')` contributes a phantom
  identifier `n`.

**A test that has never been run against the broken code is not evidence.**

---

## 16. Open questions for future AIs (write here when you hit them)

Use this section to track questions that the next AI encounters but can't
answer without user input. The user reads this section first when they
return.

- **Quit watchdog (IMPLEMENTED 2026-09-17, contract #109):** the app "won't
  open" incident at 4:02/4:08 pm was a HUNG QUIT â€” the app logged "Boot:
  Quitting" at 4:00:09 pm (written at the START of the quit sequence,
  `before-quit`), but a leftover process blocked the exe at the OS level so
  clicks produced NO boot attempt at all (not even a lock denial). Only a
  full restart fixed it. FIXED: `before-quit` now arms a 10s watchdog timer
  (`quitWatchdogTimer`) that calls `app.exit(0)` if the process is still
  alive â€” a hung shutdown can never leave a zombie that blocks relaunch. The
  timer is cleared in `will-quit` when the quit completes normally. Tested by
  `scripts/test/cases/zz-quit-watchdog.js` (drives a REAL graceful quit via
  the test-only `test:quit-app` IPC and verifies the watchdog arms + the quit
  completes without a force-exit). See `01-mst-behavior.md` Â§2d cause #4 for
  the full incident.

---

## 17. The test harness contract (read this before writing test code)

> **STAGE 1 TESTS USE THE REAL TOPICS (2026-09-16, user request):**
> `stage1-format-gate.js` and `stage1-viewer.js` are READ-ONLY tests against the
> user's real "Testing" tracker topics â€” they click the card and
> verify the viewer opens/renders. They create NO fixtures and modify nothing.
> The `artifact-sweep-download.js` case accepts BOTH sweep terminal states
> ("DOWNLOAD START" when topics are missing, "nothing to download" when they
> are complete) with STRICT 60s caps â€” it must never hang.

The harness lives in `scripts/test/`:

```
scripts/test/
  run.js                  â† THE entry point. `node scripts/test/run.js` runs all tests.
  harness.js             â† spawns the app, watches its logs, drives Playwright
  helpers/
    app-driver.js         â† Playwright wrapper
    log-watcher.js        â† parses [MST hh:mm:ss.ms]: [Scope] lines
    file-watcher.js       â† watches Course_Files for new files
    screenshot.js         â† saves PNGs for failed checks
    report.js            â† writes plain-English + JSON summary
  cases/
    boot.js              â† first test (app launches, v3 docs load, watcher polls)
    add-topic.js
    denial.js
    delete.js
  fixtures/
    sample-lecture.mp4
    test-tracker.md
  results/               â† gitignored, written on every run
    last-run.txt
    last-run.json
    screenshots/
```

The harness's job is to make AI claims of "done" falsifiable. A test that
"should pass" is not a passing test â€” the harness runs the test, reports
PASS/FAIL, and the AI quotes the result in the chat.

The harness is NEVER auto-run (user mandate 2026-09-18). The next AI's final
response gives the user plain-English manual test instructions and asks
whether they want the harness run, offering to run it afterwards. The
harness runs only on the user's explicit request; when it runs, the
response must include its PASS/FAIL output. This is the "claim of done"
rule (Section 5 of `01-mst-behavior.md`).

---

## 18. The context-bundle tooling (2026-09-08, user-approved)

The full source is ~24,600 lines / ~300k tokens â€” too large for one context
window. Two tools make whole-app context loading cheap WITHOUT condensing
the real source (the project was deliberately split into small modules; a
rewrite to "simplify" would undo that and is high-risk):

### 18.1 `scripts/context-bundle.js` â€” the condensed-snapshot generator

- Reads the LIVE source and writes `context-bundle/` (gitignored â€” never
  committed). Comments + blank lines are stripped by a small string-safe
  lexer (NOT a regex): `//` inside a URL, `/*` inside a string, and
  backtick template literals with `${...}` interpolation are preserved.
- Five volumes (see `01-mst-behavior.md` Â§Tier 2.5 for the table):
  `volume-01-core.md`, `volume-02-renderer.md`, `volume-03-automation.md`,
  `volume-04-tests.md`, `volume-05-instructions.md` (the AI_Instructions
  are copied as-is â€” content, not comments).
- Flags: `--volume <name>`, `--out <dir>`, `--check` (stale vs source
  mtimes), `--stats` (sizes only), `--help`.
- Excludes `package-lock.json` (~50k tokens of auto-generated noise) and
  `Course_Files/` (user content).

### 18.2 `AI_HANDBOOK.md` â€” the one-page map

Read right after the three `.roo/rules/` files (Tier 0.5). Contains: the
30-second mental model, the full file inventory with line counts, the
routing table ("to change X, edit Y"), the bundle workflow, the top 12
gotchas, and the test-harness quick reference. It is a MAP, not a
contract â€” the contract registry and the code win if it disagrees.

### 18.3 Why this beats shrinking the app

- The bundle is GENERATED from the live code on every run â€” it can never
  drift out of date (the danger with any hand-written condensed mirror).
- Edits are always made to the REAL files, never the bundle.
- The existing "re-read the real file before editing" rule is preserved:
  the bundle strips the `// === Why this exists ===` blocks, which the AI
  must still read in the file it plans to modify.

---

## 19. The Stage 1 lecture viewer (2026-09-10)

The Stage 1 viewer turns a topic's AI Lecture into a prerecorded-lecture
experience. It lives ENTIRELY in the renderer (`renderer/js/renderer.js` +
`renderer/index.html` + `renderer/styles/main.css`) â€” no main-process
service owns it. The main process only LOCATES the files
(`stage1:get-lecture-files`) and serves their bytes (`files:read-file-bytes`).

### How it works

1. **Entry:** clicking a topic card whose SRS session type is `Stage 1`
   (`srsState.nextSessionType === 'Stage 1'` â€” checked by `isStage1Topic()`)
   calls `openStage1Viewer(topic)`. (2026-09-16: the old `format === 'stage1'`
   gate was REMOVED â€” `format` came from `s.meta.format`, a field no code ever
   wrote, so the viewer could never open.) The renderer asks the main process
   for the topic's AI Lecture files (audio + slide PDFs) via
   `window.mst.stage1.getLectureFiles({ topic })`.
   **PDF.js v3 API (2026-09-16):** the vendored `pdf.min.js` is the 2022
   Mozilla build (v3), but the viewer used the v1.x API â€” `pdfjsLib.load()`
   (removed in v2), synchronous `getPage()`, and
   `render({scaleFactor, canvasContext, view})`. Every PDF failed with
   "window.pdfjsLib.load is not a function" (seen live 2026-09-16: the audio
   loaded, the slides never did). The viewer now uses
   `pdfjsLib.getDocument({ data }).promise`, `await pdf.getPage(n)` (1-based),
   and `page.render({ canvasContext, viewport }).promise`.
   **"No AI Lecture" tag (2026-09-16):** the tag used to render
   UNCONDITIONALLY for every Stage 1 card â€” the user saw it on Test4/Test5
   even though the files existed. The topic object now carries
   `aiLectureReady` (computed in `file-organizer.js` by checking the disk) and
   the tag shows only when `isStage1Topic(topic) && !topic.aiLectureReady`.
2. **File location:** the main process builds the lecture folder the SAME
   way the artifact sweeper does (`fileOrganizer.buildLecturePath`) and
   scans `<folder>/AI Lecture/` for:
   - `AI Lecture Audio for <Topic>.m4a`
   - `AI Lecture Slides for <Topic>.pdf` (single) or `Part N.pdf` (multi)
   The slides are sorted by the numeric part suffix (Part 2 before Part 10).
3. **Slide rendering:** PDF.js is vendored locally under
   `renderer/vendor/pdf.min.js` + `pdf.worker.min.js` (the CSP blocks remote
   scripts). The worker is configured via
   `pdfjsLib.GlobalWorkerOptions.workerSrc = 'vendor/pdf.worker.min.js'`.
   Each PDF page renders to a `<canvas>` at 2x scale, then the canvas is
   scaled to fit the stage while preserving the page's aspect ratio.
   Multi-lecture topics concatenate Part 1..N back to back into ONE
   continuous slide sequence.
4. **Audio:** an HTML5 `<audio>` element (created via `new Audio()`, appended
   to the body, hidden) plays the `.m4a` from a `file:///` URL. The CSP
   allows `media-src 'self' file: data:`.
5. **The pill as a player (RESTRUCTURED 2026-09-16):** the indicator pill
   NEVER disappears. Hovering it opens a SEPARATE player panel (`#pill-player`,
   `.open` class) just below the pill (JS sets its top to the pill's bottom
   + 12px). The collapsed pill shows `battery Â· audio time Â· slide counter Â·
   clock` while a lecture is loaded (the slide counter moved INTO the pill â€”
   the bottom chip is gone). The player panel has a seekable time bar,
   âˆ’10s/play/+10s buttons, a YouTube-style Speed popover that opens DOWNWARD
   (below the Speed button â€” never cut off at the top), and a down-arrow that
   opens the MST menu ON HOVER, positioned below the player panel. ALL
   floating surfaces share ONE 150ms close timer â€” leaving every surface
   closes them all together (no orphaned menus).
6. **Keyboard:** spacebar toggles play/pause, left/right arrows skip Â±10s,
   the Play/Pause media key toggles playback. Keys are ignored while the
   user is typing in a text field.

### Gotchas

- **The audio element MUST be in the DOM** for its events to fire â€” it is
  appended to `<body>` at boot (hidden).
- **The pill hover behavior (2026-09-16):** hovering the pill opens the
  player PANEL below it (when a lecture is loaded) â€” the pill itself stays.
  The MST menu opens on HOVER of the player's down-arrow and sits below the
  player panel. When NO lecture is loaded, hovering the pill opens the menu
  directly below the pill (legacy).
- **The "No AI Lecture" tag** is shown on Stage 1 cards whose AI Lecture
  files are missing. It is a passive indicator â€” clicking it logs only.
- **`files:read-file-bytes` validates the path** is inside `Course_Files/`
  (defense in depth â€” the renderer cannot read arbitrary files).

---

## 20. The three notes-generation bugs fixed 2026-09-10 (multi-generation repro)

A 3-generation harness run (2026-09-10, Panopto link `0c4b64c5-...`, no extra
files) exposed THREE distinct bugs in the notes-generation â†’ shimmer â†’
Chrome-close flow. All three are fixed in `chrome-ai-studio.js`:

1. **Bug A â€” the "Try again" shimmer retry result was DISCARDED.** In
   `runArtifactPhaseInner`, the first shimmer verification failed
   (`NO_SHIMMER_AFTER_REFRESH`), "Try again" was sent, and the SECOND
   verification PASSED (`audio 1 >= 1, slides 1 >= 1`) â€” but the final
   `shimmerOk` used the ORIGINAL (failed) `shimmer`, so the job was marked
   FAILED anyway. Seen live 2026-09-10 21:11:40: "Shimmer verification - PASS
   after refresh" immediately followed by "Shimmer FAIL". Fix: the retry
   result now REPLACES `shimmer` (`shimmer = shimmer2`), so a successful
   retry is honored.

2. **Bug B â€” concurrent jobs raced Chrome's still-booting CDP endpoint.**
   `start()` short-circuits on `chromeController.isRunning()` (which is
   `!!chromeProc` â€” the process handle exists the moment Chrome spawns, but
   the debug port takes ~3.7s to listen). A concurrent job's `start()`
   returned immediately, then its `openAiStudioTab` â†’ `fetch /json/new` â†’
   `fetch failed`. Seen live 2026-09-10 21:04:57: Repro2 + Repro1's tabs
   failed 122ms after Repro3 launched Chrome, while "Chrome is up" landed at
   21:05:00.900. Fix: `openTab` now waits for the CDP endpoint
   (`/json/version` probe, up to 20s) before opening the tab.

3. **Bug C â€” a QUEUE 1/2 crash left the job stuck in "verifying-artifacts"
   forever.** The `.catch()` on `enqueueGnbCreateLecture` /
   `enqueueGnbNotesInjection` only WARNED, so a crash (e.g. the shimmer
   wait's own page refresh killing the in-flight CDP evaluate â€” "Inspected
   target navigated or closed", seen live 2026-09-09 18:19:32 / 20:27:45 /
   20:42:12) never marked the job failed. The job hung in
   "verifying-artifacts", the all-jobs-done listener never fired, and Chrome
   never closed. Fix: both `.catch()` handlers now call `failJob(...)` so the
   job reaches a terminal state and Chrome closes.

---

## 20a. The GNB source-wait false-positive (2026-09-11, user-reported)

The user reported (Test1 7:50pm, Test2 8:00pm, 2026-09-11) that GNB's AI
said it "could not find the notes" for a topic â€” the app sent `/create_lecture`
while the pasted notes source was still processing (the spinning icon was
still showing).

**Root cause (confirmed by a live reproduction test 2026-09-11 8:19pm):** the
"spinner gone" check in `gnbPasteAndInsert` (`mst-automation.user.js`) had a
fallback that matched ANY non-System-Instructions source card:

```js
if (firstLine && title.startsWith(firstLine)) return true;
return !title.startsWith('System Instructions');   // â† the bug
```

Since contract #89 (2026-09-09) moved source deletion from GNB prep to the
artifact sweeper, OLD source cards from previous topics linger in the
notebook. The fallback matched those old cards (no spinner) and the check
returned TRUE on poll #1 at 0ms â€” BEFORE the new card even appeared. The
reproduction DIAG showed: `poll #1, elapsed 0ms, totalCards=3, matchedCards=2,
decision=true` with the matched cards being "Sum 2 Week 7 Fall 2026 SRS +
Notes" and "Test2" (an old card from the user's 8pm run).

**Why it worked "a few days ago":** before 2026-09-09, GNB prep deleted all
topic sources, so the fallback had nothing to match and the check had to wait
for the new card.

**The fix (2026-09-11):** the check now waits ONLY for the NEW card â€” its
title must match the first line of the pasted notes (either direction, since
GNB may truncate a long title) AND the title must NOT have been present before
the paste (a pre-paste snapshot). Old cards are never considered. The
processing indicator is detected robustly (`mat-spinner`,
`mat-progress-spinner`, `[role="progressbar"]`, `[class*="spinner"]`,
`[class*="loading"]`). The `gnb.pasteAndInsert` / `gnb.triggerArtifact`
payloads now carry `jobId` + `topicName` (per-job isolation B-100 restored).

**Lesson:** a "wait for X to finish" check must scope itself to the NEW
artifact it created â€” never fall back to "any existing thing that looks
similar." When a cleanup step is moved elsewhere (contract #89), re-audit
every check that previously relied on the cleanup having run.

**Follow-up (2026-09-11 8:33pm, Test1):** restoring per-job isolation on the
GNB commands (the fix above) ACTIVATED a dormant page-side check in
`gnbTriggerArtifact` that had been silently disabled while `currentJob` was
null. That check compared the `/create_lecture` topic segment to
`currentJob.topicName` but did NOT strip the "with N lectures" suffix
(contract #90) â€” so every command aborted with TOPIC_MISMATCH (expected
"Test1", found "Test1 with 1 lecture") and /create_lecture was never sent.
The main process also ignored the non-OK trigger result and ran a pointless
shimmer wait. Fix: the page-side check now strips the suffix, and the main
process fails the job immediately on a non-OK trigger result. **Lesson 2:**
when a dormant safety check is re-activated, re-audit it against the CURRENT
command format â€” a check that was correct when written can be wrong for the
commands the app sends today.

---

## 20b. The artifact-sweep rename bug + deadlock + extraction fragility (2026-09-12)

Three confirmed bugs fixed in one session (all diagnosed from the live logs +
on-disk state; the user runs the tests):

1. **The sweep rename bug destroyed Test1's audio.** `gnbScanAndMatchArtifacts`
   (`gnb-tab.js`) picked "the new file" as the FIRST file not in
   `pending._renamedFiles`. After an app restart the fresh `pending` has an
   EMPTY `_renamedFiles`, so when the slide deck downloaded, the code grabbed
   the ALREADY-renamed audio (`AI Lecture Audio for Test1.m4a`) and renamed it
   to `AI Lecture Slides for Test1.pdf` â€” destroying the audio and leaving the
   real slide with GNB's name (on disk: 2 PDFs, no audio; the 39.9 MB "slide"
   is the audio bytes). **Fix:** the pre-scan folder snapshot
   (`pending._preScanFiles`) is now taken BEFORE the page eval clicks Download,
   and the rename selection picks the file that appeared DURING this scan (not
   in the pre-scan snapshot and not already renamed).

2. **The sweep deadlocked on the first topic, so later topics never
   downloaded.** `downloadOneTopic` (`artifact-sweeper.js`) started with
   `audiosCompleted: 0` / `slidesCompleted: 0` and only counted files it
   downloaded in THIS session. Files already on disk from a prior session were
   not counted, and their unseen-dots were gone â€” so the topic could never
   reach "complete", the watch loop spun forever, and the sequential loop never
   reached Test2/Test3. **Fix:** the pending counts are seeded from
   `countAiLectureFiles(topic)` at the start, so the watch loop only waits for
   the MISSING files.

3. **The AI Studio extraction ran on a hidden/throttled tab.** With two
   concurrent jobs, each job's doublecheck-stream-close fired
   `restoreChromeWindow` + `Page.bringToFront`; the LAST one won the tab focus.
   A job whose extraction started after another job's bringToFront ran on a
   BACKGROUND tab, where Chrome throttles rendering â€” the hover-triggered
   "Edit" button never rendered â†’ `EDIT_BUTTON_NOT_FOUND` (15 retries) â†’ hard
   refresh â†’ the re-extraction ran on a still-hidden page
   (`document.visibilityState="hidden"`) â†’ 0 chars â†’ job FAILED (seen live
   2026-09-12 18:06:14-26, Test2). **Fix:** the Edit-extraction is now
   serialized through a Promise-tail queue (`enqueueExtraction`, same pattern
   as the GNB queues) and the per-job tab is brought to the front right before
   EACH attempt (initial + post-refresh retry).

Also fixed in the same session (user-approved, contract #105): the Panopto
window shows itself on a non-video page (e.g. the school SSO login redirect)
after a 5s grace so the user can log in, and waits indefinitely once shown.

4. **The sweep deleted artifacts it did NOT download.** `gnbDeleteArtifactsFromStudio`
   (`gnb-tab.js`) deleted ANY artifact with a non-empty title in the Studio
   panel â€” not just the artifacts the sweep downloaded. And `downloadOneTopic`
   (`artifact-sweeper.js`) ran the deletion BEFORE verifying the download.
   Seen live 2026-09-12 18:56:59: "Deleted 4 artifact(s)" when only Test5's 2
   were downloaded â€” Test6's artifacts (and the user's separately-generated
   artifacts) were deleted even though the sweep never downloaded them. This
   also caused Test6's audio to never download: its artifacts were deleted
   from the Studio panel BEFORE the sweep started Test6's download, so the
   scan found nothing. **Fix:** the deletion now (a) only deletes artifacts
   whose titles are in the downloaded set (`pending.nameMap`) and (b) runs
   ONLY after the download is VERIFIED on disk (an incomplete download leaves
   the artifacts in place for the next sweep to retry).

5. **The second artifact in a scan was never renamed.** When TWO artifacts
   (audio + slide) are downloaded in the SAME scan, the file verification for
   the SECOND artifact used `files.length > _lastFileCount` â€” but
   `_lastFileCount` is only updated at the END of the scan, so the second
   artifact saw the FIRST artifact's file as "new" and broke out immediately,
   without waiting for its OWN download (still in progress). The rename then
   found no candidate and left the file with GNB's name. Seen live 2026-09-12
   19:56:46: Test7's slide was renamed (`AI Lecture Slides for Test7.pdf`) but
   the audio kept GNB's name (`Navigating_CEE_academic_and_library_resources.m4a`).
   **Fix:** the file verification now waits for a file that appeared DURING
   this scan (not in the pre-scan snapshot) and is not already renamed â€”
   instead of the stale `_lastFileCount` check.

6. **The skipTitles title-collision bug (2026-09-17, the 13:01 sweep).** The
   page-side scan built a `skipTitles` list from the titles of already-
   downloaded artifacts and skipped any artifact whose title was in it. Test2's
   two slide decks BOTH had the title "Medical School Tutor" (the title comes
   from the source card, not the topic; only the Traceability prompt
   distinguishes them â€” "...for [Test2] Part 1" vs "Part 2"). After Part 2's
   slide was downloaded, its title went into skipTitles and BOTH "Medical
   School Tutor" artifacts were skipped forever â€” Part 1's slide was never
   downloaded, Test2 never completed, and Test3 never started (seen live
   2026-09-17 13:02:38 â†’ 13:05:19: the "Medical School Tutor" artifacts never
   appeared in the traceability checks again, and the watch loop spun with
   "Handling 0 matched artifact(s)"). **Fix (user redesign, contract #92):**
   the sweep now (a) runs a DEDUP PRE-PASS (`gnbEnsureUniqueArtifactTitles`)
   that renames duplicate unseen titles via â‹® â†’ Rename so every title is
   unique, and (b) matches each unseen artifact against a GLOBAL missing set
   (topic + part + type) via its Traceability prompt â€” the old skipTitles
   check is REMOVED. Unmatched artifacts are SKIPPED (no download, no delete)
   and logged. The artifact is re-found BY TITLE after the prompt dialog
   closes (a re-render can shuffle the DOM) before the Download click, and the
   dot is dismissed by title (safe because titles are unique). Downloads land
   in a staging dir and verified files are MOVED to the matched topic's
   `AI Lecture/` folder.

---

## 20c. The readiness-queue null-client bug (2026-09-17, Test6/Test7)

The 2026-09-16 readiness-queue refactor (plan
`2026-09-16_ai-studio-readiness-queue-and-doublecheck-fix.md`) moved
`setupAndRun` INSIDE the serialized queue item. The queue callback declares
its OWN local `const aiStudioClient = entry.client;` (line ~1937) that
SHADOWS the module-scope `let aiStudioClient = null;` (line 236). The
module-scope variable is ONLY assigned on the WS-reconnect path (line 729)
and nulled in `stop()` (line 2903) â€” so on the NORMAL path it stays `null`
forever. Every post-queue command (countDenials, waitForInitialStreamClose,
sendDoublecheck, waitForDoublecheckDone, the extraction bringToFront) ran
with a NULL client.

Seen live 2026-09-17 07:58:48 (Test7) + 07:59:12 (Test6): both jobs failed
with "no usable notes", the doublecheck was never sent, and the extraction's
`Page.bringToFront` crashed with "Cannot read properties of null (reading
'Page')". Because the error string "NO_CLIENT" is truthy, the loose
`if (dblStarted)` / `if (dblStreamClosed)` checks treated it as "the
doublecheck started + the stream closed" â€” so the app restored the window
(which came back showing the WRONG tab â€” Test7's, since the bringToFront
crashed) and then both jobs failed â†’ "All jobs are done â€” closing Chrome".

**Fix (2026-09-17):** the post-queue code re-looks up the per-job client from
the registry right after the queue item returns
(`const _postQueueEntry = getAiStudioTab(payload.jobId); const aiStudioClient =
_postQueueEntry && _postQueueEntry.client;` â€” per-job safe, B-100), and the
doublecheck gates are now strict `=== true` checks. The multi-generation test
case gained a check that asserts the doublecheck RESULT (DOUBLECHECK_SENT, not
NO_CLIENT) + notes extracted > 50 chars + no "produced no usable notes" â€” the
old readiness-queue check only counted the AUDIT line, which fires even when
the command returns NO_CLIENT, so it would have PASSED with the bug.

---

## 20d. The denial-after-Send gap + the extraction-too-early race (2026-09-17, Test12/Test13)

Two more multi-generation failures, both diagnosed from the live log:

1. **Test12 â€” a denial after the user's Send was NOT handled (contract #87 gap).**
   The user pressed Send at 11:36:40 and Google DENIED it (permission=1,
   COUNT_INCREASED=true â€” the page-side `waitForManualRun` logged the fresh
   denial but returned `GENERATION_STARTED` anyway because the Stop button was
   visible). `denialSeen` stayed false (it is only set when `setupAndRun`
   returns a denial), so the clean-path `waitForInitialStreamClose` returned
   `ERROR_PERMISSION` (STALE=true â€” the count did not increase DURING that
   wait) and the app proceeded to send `/doublecheck` on a page where the
   conversation never started. The tab stayed on `new_chat`, the doublecheck
   never produced a response, `waitForDoublecheckDone` hung, the WS dropped at
   11:40:19, and the job was abandoned. **Fix (3 layers):** (a) the page-side
   `aiStudioWaitForManualRun` now returns `DENIAL_DETECTED` when a FRESH denial
   phrase appears at the Stop-button moment (count INCREASED vs the wait-start
   baseline); (b) the readiness-queue item handles `DENIAL_DETECTED` â€” set
   `denialSeen`, focus the tab, wait for the user's manual retry (B-29), wait
   for the retry's stream to close (DELTA check), flip `verifiedClean` on a
   clean close, then continue; (c) the clean-path `waitForInitialStreamClose`
   returning `ERROR_PERMISSION`/`ERROR_INTERNAL` is a SAFETY NET that also
   enters the denial recovery â€” a denied generation can NEVER reach
   `/doublecheck`. **Lesson:** the denial contract (#87) must be enforced at
   EVERY point a denial can appear (setup, manual-run detection, post-stream),
   not just the setup path â€” a "STALE" label on one wait does not mean the
   denial was not fresh at an earlier wait.

2. **Test13 â€” the extraction ran before the response was rendered.**
   The doublecheck stream "closed" at 11:37:31 and the extraction ran at
   11:37:34 â€” but the response turn's `.turn-content` was still empty
   (virtual-scrolled out / still rendering): the per-turn diagnostics showed
   the response turns with `edit=true rendered=false` and the marker only in
   the MIDDLE of a thinking turn. The finder's `NO DOUBLECHECK RESPONSE turn
   found` path returned INSTANTLY (the ~15s patient retry was only for the
   Edit button, not the response-turn find), so the job failed with 0 notes.
   **Fix (2 layers):** (a) the response-turn find now has the same ~15s
   patient retry as the Edit button â€” it re-scans the turns every 1s until the
   response is actually rendered (marker at the END, non-empty content); (b)
   `aiStudio.waitForDoublecheckDone` was tightened to match the finder â€” it
   returns true only when the marker is at the END of a NON-THINKING turn
   whose `.turn-content` is non-empty, so the extraction only starts when the
   response is actually in the DOM. **Lesson:** a "stream closed" signal is
   NOT the same as "the response is rendered" â€” any wait that gates a
   DOM-dependent action must verify the DOM state it depends on, and any
   finder that can race a render needs the same patience as the action it
   feeds.

---

## 20e. The review test topics (2026-10-05) + two lessons that cost real time

**THE FIXTURES.** `scripts/test/setup-review-test-topics.js` builds EIGHT throw-away topics — two Aided, two Unaided, two Weakness-Focused, and two archived — in a SEPARATE tracker at `Course_Files/Sandbox/Review Testing/Review Testing Sandbox Tracker.md`. The user runs it by double-clicking `SETUP-REVIEW-TEST-TOPICS.cmd` and undoes it with `REMOVE-REVIEW-TEST-TOPICS.cmd` (behavior rule 18: the user is never given a command to type). The test tracker copies the exam date from the real tracker ON PURPOSE: `readAllFutureTrackerTopicsForRenderer()` keeps every tracker sharing the EARLIEST strictly-future date, so the same date is what lets the fake topics and the user's real ones appear side by side. The two archived topics deliberately have NO card (`isDueForStudy` returns false for `Topic Archive`) — they exist only so the Archive Review Quiz card has a real question pool. The notes are the user's REAL Test1 notes and the AI Lecture files are HARD LINKS to the real Test1 files (zero extra disk for eight 43 MB pairs; deleting a link never touches the original). Every write is confined to `Course_Files/Sandbox/` and `test-fixtures/` by an `assertSafePath()` rail, and the script REFUSES to run rather than inventing media when no real source topic exists.

**LESSON 1 — A CASE-SENSITIVE PATH FILTER PRODUCED A VACUOUS PASS.** The guard case filters topics with `docPath.startsWith(SANDBOX_FOLDER)`. The app resolves its Course_Files root from the OS documents folder (`C:\Users\...`) while a script resolves its own paths from `__dirname` (`c:\Users\...`). The comparison matched NOTHING, so four of the seven checks "passed" over an EMPTY list while the app was in fact returning all ten topics. **A check that iterates a list must assert the list is non-empty before it asserts anything about its contents.** Both the fixture script and the guard case now compare lowercased paths.

**LESSON 2 — AN OFF-BY-ONE PATH MADE A PERFECT MACHINE LOOK BROKEN.** The source lookup found the `AI Lecture` folder and then stripped one directory level too many, so it listed the TOPIC folder (which holds only the transcript and `_archive/`) and concluded the user had no AI Lecture files at all. The honest failure message ("no source material found") sent the diagnosis in exactly the wrong direction — the machine had 69 MB of media sitting right there. **When a lookup reports that the user's data is missing, print the folder you actually listed and its contents before believing it.**

---

## 21. The "self-update this file" rule

When the next AI learns something new about the architecture, it adds
an entry to this file in the same commit. Examples:
- "I just discovered that `renderer.js` line 1234 has an off-by-one in the SRS urgency sort â€” fixed in commit X."
- "I just verified that `MST_FORCE_DENIAL=1` also forces a denial on the SECOND initial prompt, not just the first â€” added to `03-mst-contracts.md` Section 7."
- "I just discovered the artifact watch loop's poll interval is hardcoded to 2s in `gnb-tab.js#refreshArtifacts()` â€” that's the source of the slow poll behavior the user reported."

This file is the **running log of what the next AI knows**. It is the
opposite of the contract registry: the contract registry is the
*commit-time* source of truth; this file is the *running-time* running
log. **THE DATED ROUND-LESSONS LIVE OFF-FILE (2026-10-20):** the post-mortems
that explain WHY the architecture looks the way it does are in
`.roo/rules/02-mst-architecture-lessons.md` (indexed in §0.9 above, with a
"read before touching" table). Append a NEW dated round-lesson there, and
keep the one-line-per-subsystem facts in this section's list below.
- **Aided Review follow-up fixes (2026-09-18, from the user's manual test):** (1) **Duplicate slide deck** â€” `renderAidedSlides` is async and was called CONCURRENTLY (renderPhaseA + the loadAidedSlides callback + the post-Request-1 re-render); two overlapping calls interleaved their per-page appends â†’ the SAME deck rendered TWICE stacked (it "fixed" itself when the AI finished and renderPhaseA re-rendered). FIXED with a render token (`aidedSlidesRenderToken`) â€” a newer call abandons an older in-flight one. (2) **Phase D "Show thinking" toggle** â€” during the /updateSRS single panel `aided.phase` is still "feedback", so the toggle re-rendered the two-panel feedback view (Mark as Complete greyed out). FIXED with an `aided.inPhaseD` flag that routes the toggle to `renderPhaseD()` (set in renderPhaseD, cleared in renderPhaseA/C). (3) **Edit Tracking form styling in the panel** â€” the form's CSS was scoped to `#edit-tracking-modal .edit-tracking-*`, so inside the single panel it rendered UNSTYLED. FIXED: the selectors are now `.edit-tracking-*` (form-only classes), so the form looks identical in the modal and the panel.> **Contract #111 note update (2026-09-18, round 3 â€” ops thoughts + session-type cycle + panel form integration):** (1) **Ops request now streams REASONING** â€” the /updateSRS request used OpenRouter's `response_format: { type: "json_object" }`, which SUPPRESSES the model's reasoning entirely (seen live 13:48:04 â†’ 13:49:12: 0 reasoning chars, so the Model Thoughts block stayed empty even though the AI was working). The format is REMOVED; the system prompt still demands a single JSON object, and `openrouter.js` `extractJson()` recovers it from the streamed content (strips ```json fences, takes the outermost `{...}` span). The model now reasons like the summary/feedback requests, so the thoughts block fills. (2) **Session-type cycle rule** â€” the AI set Weakness-Focused Review directly after an Aided session; the fixed cycle is Stage 1 â†’ Aided â†’ Unaided â†’ Weakness-Focused â†’ Topic Archive. `file-organizer.js` `nextSessionTypeAfter()` now advances by type (Aided â†’ Unaided regardless of level), and `OpenRouter_Instructions.md` v2.3 states the cycle explicitly. (3) **Panel form integration** â€” the in-panel `.edit-tracking-box` no longer carries the popup's background/border/shadow; the form fields flow directly on the panel's glass.
- **Aided Review Exit + layout + SVG path (2026-09-18, round 4):** (1) setAidedHeaderActions() always prepends the red Exit button (.aided-header-btn.danger) in every phase; exitAidedReview() = abort stream + saveAidedSessionNow() + closeAidedReview() + a 'progress saved' notification - the Resume / Start Over prompt is the continue-later path. (2) #aided-review is now width: 100vw (the two panels split the whole window at the midline) and #aided-header is width: fit-content; margin: 0 auto (the bar shrinks to its content, centered). (3) .aided-panel.aided-panel-narrow { flex: 0 1 60%; margin: 0 auto } narrows the Phase B questions panel and the Phase D tracking panel to ~60% of the container, centered. (4) **SVG path gotcha (IMPORTANT):** relative URLs in the renderer resolve against the DOCUMENT (
enderer/index.html), NOT the JS file - img.src in 
enderer/js/renderer.js must use '../assets/...' (one level up), never '../../assets/...' (one level above the app root - - icon). The old comment claiming 'two levels up from renderer/js/' was wrong.
- **Aided Review round 5 (2026-09-18):** (1) **Heart-pulse SVG is INLINED** (`HEART_PULSE_SVG` in renderer.js) â€” the `<img src>` approach was blocked by the CSP (`img-src 'self' data:` does not match file:// subresources in the packaged app; 'self' is an opaque origin for file:// documents). The CSP now includes `file:` in `img-src` as defense. (2) **Shared `#review-exit` button** next to the top pill (positioned by `positionStage1PillButtons`, exactly like the Stage 1 Exit), styled like `.aided-header-btn.danger` (red text + red border at rest, red fill on hover) with the Stage 1 Exit's compact size; `setReviewExitVisible(visible, onClick)` is the reusable toggle for future reviews. (3) **Slide-fit sizing:** `renderAidedSlides` derives the panel width so the right panel fits exactly 2 slides (panelContentHeight = 2*slideHeight + 2*gap; `.aided-slides` padding 9px 0 = gap/2 above/below); the inline flex is cleared in Phases B/C/D; a debounced resize handler re-sizes. (4) `#aided-review` width is `calc(100vw - 36px)` (18px side padding matching the 18px below the panels).
- **OpenRouter instructions v2.4 (2026-09-19, user-approved rewrite):** (1) **Session-type progression now follows v7.0 Rule 1** â€” a 'Needs Work' performance ALWAYS sends the topic back to Aided Comprehensive Review regardless of the last session type (the v2.3 "advance by type" rule was WRONG per the user; the v7.0 hierarchy is: Needs Work â†’ Aided; else Stage 1 â†’ Aided; else Aided (>= Good) â†’ Unaided; else Unaided (>= Good) â†’ Weakness-Focused; else Weakness-Focused (>= Good) â†’ Topic Archive). `file-organizer.js` `nextSessionTypeAfter()` still implements the old rule â€” it only affects the hardcoded Stage 1 completion (Stage 1 â†’ Aided, where both rules agree), so it is safe for now but MUST be updated to v7.0 Rule 1 when Unaided/Weakness-Focused sessions are implemented. (2) **Next review date is ALWAYS tomorrow** (today + 1 day), never calculated from the previous due date; the "interval" concept is not used. (3) **The 18-line changelog block is REMOVED** â€” instruction files now carry ONLY the version line + current instructions (user mandate; see `01-mst-behavior.md` Â§15b). (4) **The Post-Action Audio Overview Prompt is REMOVED** from the OpenRouter instructions (the GNB AI generates artifacts automatically). (5) **The debug tools (/debug_full, /debug_next, /simulate, /analyze, /modify) are MOVED to the bottom of the file, verbatim** (user wants them kept for future implementation). (6) **"Assume 1 lecture" rule added** to /review (if the notes don't specify the lecture count). (7) **Packaging verification (user request):** `buildAidedSystemPrompt` (renderer.js) + `renderTopicStateForAi` (file-organizer.js) reliably send the FULL tracking state (topic, today's date, course/exam, lecture count, next review date, performance, session type, constraints, both weakness logs, session history) + the notes. KNOWN MINOR REDUNDANCY: `renderTopicStateForAi` already appends `--- NOTES ---` at its end AND `buildAidedSystemPrompt` appends the notes a second time â€” the notes appear twice in the Aided Review system prompt (harmless, but a token waste; fix in a follow-up).
- **OpenRouter instructions v2.5 (2026-09-19, user-approved):** (1) **Positive-only rewrites** â€” the negative instructions that quoted forbidden phrases ("Do NOT ask the user to type 'Ready'", "Do NOT output the 'Answer in a single message' prompt", "Do NOT prompt the user to run '/updateSRS'", "The 'Read-Modify-Write' rule is GONE", the Repeat-Requests refusal ban) are rewritten as pure positive statements so the AI never reasons about phrases it must suppress. (2) **Source Scan "Done" trigger removed** from /review Step 4 (the app sends the answers in the packaged prompt; the Tier 1+2 grading constraint stays). (3) **HARD STOP removed** â€” replaced with "End your response after the Feedback section. The app's 'Mark as Complete' button triggers the tracking update." (4) **Vestigial v7.0 references resolved** â€” "Future Directive" â†’ "user constraints" (3 spots), "SRS log" â†’ "tracking state", and /review Step 2 now reads the 'Recommended next session type' from the tracking state as the session type being run. (5) **First-line session-type verification (NEW app feature):** `verifySessionFirstLine` in renderer.js parses the AI's first output line ("[Session type] for [Topic name].") and verifies it matches `topic.srsState.nextSessionType` + the topic name â€” wired into the Aided Review Phase A stream handler; non-fatal (logs both sides on mismatch). MUST be linked to Unaided/Weakness-Focused/Archive Quiz when those become app-driven (see `01-mst-behavior.md` Â§15c). (6) Deferred per user: Stage 1 (incl. its Prioritized Plan line), Archive Quiz (20/30 inconsistency, SRS rows, "convert to source"), general chat, and all other enhancements.
- **OpenRouter instructions v2.6 (2026-09-19):** added the **Unaided Comprehensive** and **Weakness-Focused** branches to /review Step 2 â€” NO [Detailed Notes], NO summary, NO `===END OF SUMMARY===` marker; go DIRECTLY to Step 3 (The Question Set). The generic Step 3/4 rules (15/25/35 counts, Categorical Dumping for Aided+Unaided, Weakness-Focused count + 25-denominator grading) already covered both; only the Step 2 branch was missing (the AI would otherwise follow the Aided example and emit a summary + marker â€” the plan file's #1 blind spot, confirmed against the live file). The app does NOT drive these session types yet â€” this is the instruction-side preparation for the Unaided Review implementation (see `plans/2026-09-19_unaided-review-session-type.md`).
- **OpenRouter instructions v2.7 (2026-09-19):** (1) **Genericized the /updateSRS trigger** â€” "the Aided Review Phase D" â†’ "the review's final phase" (the trigger now applies to ANY app-driven review type, not just Aided). (2) **Unaided branch count reference** â€” the Unaided Comprehensive branch now explicitly references the Count (Comprehensive) rule (15/25/35 by lecture count), matching the Weakness-Focused branch's explicit count reference. Both branches now have full parity with the v7.0 behavior (question counts, categorical dumping, weakness targeting, grading, feedback format) minus the app-adaptations (no typed prompts, app collects answers, app triggers tracking).
- **Unaided + Weakness-Focused Review IMPLEMENTED (2026-09-19, contracts #114/#115):** the Aided Review module in `renderer.js` is now SESSION-TYPE-AWARE â€” `aided.type` ('aided' | 'unaided' | 'weakness') is set from the topic's `nextSessionType` at `openAidedReview`. Unaided/Weakness skip the summary/slides step: `renderQuestionsLoading()` (one narrow panel, heart-pulse + "Generatingâ€¦" + Model Thoughts) shows while Request 1 generates ONLY the question set (the v2.7 instructions mandate NO summary, NO marker for those types â€” the FULL response is parsed as the question set), then `renderPhaseB()` (questions) â†’ `renderPhaseC()` (feedback; the toggle is a **"Show slides"** button that swaps the RIGHT panel between questions+answers and the slides â€” LAZY-LOADED on first click, hidden when `!topic.aiLectureReady`; the LEFT panel keeps the feedback) â†’ `renderPhaseD()` (tracking, unchanged). Session resume, the red Exit button, the model dropdown, Stop/Retry, the stall watchdog, and the first-line verification all work identically (the saved session carries `type` so Resume runs the right flow). Log prefixes + notifications + the resume title are genericized via `reviewLabel()` / `reviewLogPrefix()`. `buildAidedSystemPrompt` â†’ `buildReviewSystemPrompt` (generic). **Topic Archive terminal state (user decision):** `VALID_SESSION_TYPES` += "Topic Archive", `VALID_OP_NAMES` += "clear_next_review_date" (sets `nextReviewDate` to null), the Edit Tracking form's `SESSION_TYPES` += "Topic Archive", `isDueForStudy` returns false for archived topics, `sessionTypeTag` shows "Archived". The AI emits `set_next_session_type: "Topic Archive"` + `clear_next_review_date` together (OpenRouter instructions v2.8). **`nextSessionTypeAfter()` status (UPDATED):** Unaided + Weakness-Focused are now implemented, and the function is STILL only used by the hardcoded Stage 1 completion (Stage 1 â†’ Aided, where both the old rule and v7.0 Rule 1 agree) â€” the app-driven reviews set the next type via the AI's ops, which follow v7.0 Rule 1. The function remains safe as-is; it only needs the v7.0 Rule 1 update if a future feature calls it for a non-Stage-1 completion.
- **FULL AI RESPONSE DUMP (2026-09-19, user request):** `openrouter.js` now ALWAYS logs the ENTIRE AI response â€” success or failure, every session type, every request â€” via `logFullAiResponse(label, content)` at all 5 completion points: `chatCompletion` (streaming + non-streaming), `structuredJson`, and `requestOps` (streaming + non-streaming). The content is newline-escaped (`\n` â†’ `\\n`) so it stays ONE log line (the harness enforces the `[MST ...]: [Scope]` format; a raw multi-line dump would break it). The `log()` helper has no length limit, so the full text lands in `mst-app.log`. This was prompted by the 2026-09-19 /updateSRS failure where the log only showed the first 80 chars of the AI's non-JSON reply ("Topic: Test1â€¦") â€” the full reply is now always diagnosable from the log alone.
- **PRELOAD REVIEWS (2026-09-19, contract #116):** a glassy **Preload** button in the bottom-right of every review-type card sends Request 1 ahead of time and parks the parsed result in `preloads.json` (the data layer). Clicking a preloaded topic starts the review INSTANTLY from the stored response (`startAidedReviewFromPreload` â€” no request). The card corner shows "In-Progress" (saved session wins) > "Preloaded" (valid preload wins) > the Preload button. **Staleness is three local checks** (`preloadFor`): same-day `preloadDate` (the daily reset â€” `preload:list` prunes previous-day entries on every topics-panel re-population: boot, `topics:changed`, â†»), matching session type, and the topic's `lastUpdated` NOT newer than the preload's stored `lastUpdatedAt`. The `lastUpdated` field is bumped in `writeTopicSection` (the single choke point for every tracking write) and set at creation in `appendTopicSection`; `appendNotesToSection` does NOT bump it (notes are not tracking). **Lifecycle:** Start Over clears the session but KEEPS the preload; Regenerate clears it; Mark as Complete â†’ Save clears session + preload ONLY after the tracking write is verified (the `onSaved` callback â€” never on the click itself). The model is stored but never used (the current dropdown model drives Requests 2/3). Extras: "Preload all due" in the MST menu (serialized), opt-in `settings.autoPreloadOnBoot`, "Clear preload" in the card â‹¯ menu. `streamChat` gained a 4th `modelOverride` param so the preload engine doesn't depend on `aided.model`. Test: `scripts/test/cases/preload.js` (seeds preloads via the app's own bridge + reloads the app to re-run the boot-time prune scan).
- **PRELOAD REVIEWS round 2 (2026-09-19, user-approved):** (1) **"Preload all" is PARALLEL** â€” a 3-worker pool (`preloadAllDue`) preloads the due topics concurrently; each response is tied to its own stream channel + verified by the first line, so responses can never be mixed up. (2) **Mid-preload click** â€” `preloadTopic` now returns a promise (stored in `preload.promises[topicId]`) resolving to `'ok' | 'no-model' | 'stopped' | 'failed'`; `startReviewFromPreloadOrFresh` (the no-session click path in `openAidedReview`) shows the Generating screen and AWAITS the in-flight preload, then starts from it (no fresh request); a failed preload falls back to a fresh request. (3) **Queue abort** â€” the pool ABORTS on the first failure (no model / network / key). (4) **Progress on the button** â€” `updatePreloadAllButton` shows "Preloading 2/5â€¦" on `#pill-preload-all` while the queue runs. (5) **Pause setting** â€” `settings.pausePreloadDuringReview` (default OFF) makes the pool WAIT while a review is open (`isReviewOpen()`). (6) A preload with 0 questions is NOT saved.
- **HOME SCREEN THREE-PANEL LAYOUT (2026-09-19, user request):** the single topics panel is SPLIT into THREE side-by-side glass panels, each 1/3 of the old panel's width (the wrapper `#home-topics-panel` is now TRANSPARENT â€” it only positions + hides via `.viewer-open`; the glass moved to the `.home-topics-column` children), ONE column of cards each, NO headers. `#home-topics-list` is the flex row holding the three columns. **Column mapping (data-panel):** `new` = New Topics (Stage 1 + empty/unknown session types â€” the catch-all; **the future Archive Review Quiz belongs in THIS column when implemented, NOT shown yet**), `aided` = Aided Comprehensive Reviews, `unaided-weakness` = Unaided + Weakness-Focused Reviews. Each column keeps the SAME urgency + alphabetical sort (`srsUrgencyRank` then name) and shows its OWN empty message when empty ("No more new topics for today" / "No more Aided Comprehensive Reviews for today" / "No more Unaided Reviews for today" â€” the New Topics column also keeps the "Add a topic via the MST pill menu" hint). `renderTopicsPanel()` classifies + renders per column. **Tag colors (user request; round 2 â€” the TEXT never fades):** ALL session-type tags use the THEME ACCENT (`var(--mst-accent)`, via `color-mix`) and FADE as the session type progresses â€” New Topic/Archive strongest â†’ Aided â†’ Unaided â†’ Weakness faintest. The fade is ONLY the fill + border alpha (background 15/12/9/6%, border 40/32/24/16%); the text stays full-strength accent. Overdue + No AI Lecture stay RED; the preload button/tag types are unchanged. **Overdue date:** MM/DD only (the year is dropped). **â‹¯ menu button:** the dark circle is REMOVED (transparent, no border, no radius â€” the clickable zone is unchanged; hover brightens the glyph). **Round 2 (user request):** the panels are ~25% WIDER (wrapper `max-width` 900px â†’ 1125px) with the TOP padding reduced (24px â†’ 8px). **Round 3 (user request):** the card â‹¯ menu AND the MST menu (`#pill-menu`) are styled EXACTLY like the three topics panels â€” same glass fill (`rgba(24,24,27,0.5)` / `var(--mst-glass)`), same 16px blur, same corner radii (`16px 16px 29px 29px`), same shadow, NO border. The card â‹¯ popup is MOUNTED ON `document.body` when opened (renderer.js `openPopup`/`closePopup`) so its backdrop-filter blurs the WALLPAPER like the panels â€” a popup inside the card's own backdrop-filter context blurs only the card's dark glass, which looked like "no blur" (the user's report). It is positioned `fixed` at the button's rect, closes on outside clicks + column scroll. Test: `scripts/test/cases/home-layout.js` (read-only against the user's real topics).
- **HOME SCREEN THREE-PANEL LAYOUT round 3 follow-up (2026-09-19):** the card â‹¯ popup's CSS selectors are STANDALONE (`.home-topic-menu-popup` / `.home-topic-menu-item` â€” NO `.home-topic-card` ancestor) because the popup lives on `document.body`; the old descendant selector matched NOTHING once the popup moved to body, so it rendered bare + UNDER the panel (z-index auto vs the panel's 20) â€” seen live 2026-09-19. The `home-layout` test gained a popup-style check (mounted on body, `position: fixed`, `z-index: 60`, glass background, no border).
- **HOME SCREEN THREE-PANEL LAYOUT round 4 (2026-09-19, user request):** (1) **The menu items now stack in ONE vertical column** â€” `openPopup` (renderer.js) sets `popup.style.display = 'flex'` (NOT `'block'`); the CSS class already had `display:flex; flex-direction:column`, but the inline `'block'` overrode it, so the buttons rendered as inline-block items side by side (seen live 2026-09-19). (2) **Equal corner radii** â€” the card â‹¯ popup AND the MST menu (`#pill-menu`) now use `border-radius: 16px` (all four corners equal); the old `16px 16px 29px 29px` (copied from the topics panels) made the bottom corners look "weird" on a small menu. The `home-layout` popup-style check now also asserts `display: flex` + equal corner radii.
- **HOME SCREEN THREE-PANEL LAYOUT round 5 (2026-09-19, user request):** the card â‹¯ popup AND the MST menu (`#pill-menu`) are a little MORE transparent (`rgba(24,24,27,0.4)` â€” was 0.5) and a little LESS blurry (`blur(12px)` â€” was 16px) than the topics panels. The panels themselves are unchanged.
- **ARCHIVE REVIEW QUIZ IMPLEMENTED (2026-09-19, contract #118):** a GLOBAL daily quiz over the next exam's ARCHIVED topics (`nextSessionType === 'Topic Archive'`). The card is ALWAYS the FIRST item in the LEFT column when archived topics exist: not taken today â†’ a theme-color-FILLED card (streak tag, Preload button, â‹¯ menu with Quiz History + Clear preload); taken today â†’ the card is REPLACED by a small grey "Take another Archive Review Quiz" button (the two NEVER coexist); no archived topics â†’ neither. The flow reuses the review shell (`aided.type = 'archive'`): loading â†’ questions â†’ feedback. Request 1 packages EVERY archived topic's tracking state + full notes + a quiz-context block (today's date, the question count from Settings, the concepts tested earlier today, recent scores) into ONE system message; the AI returns ONE JSON object `{ firstLine, questions: [{text, topic, concept}] }` â€” the app shows only the question texts and stores the topic + concept silently. Request 2 sends the answers back WITH the per-question topic + concept; the AI returns `{ feedback, scorePct, correctCount, totalQuestions }`. The attempt is recorded in `archive-quiz-log.json` (a list of attempt objects; a repeat today is a SECOND object). **The two-axis distribution:** (1) recency-weighted topic allocation (no floor â€” the most-forgotten topics get the most questions); (2) ~50% clean + ~50% weakness concepts (weakness half filled first), each ~half vignettes + ~half categorical recall, 1-3 discriminator challenges, all shuffled blind. **The daily "forgetting" rule:** the AI is told which concepts were tested TODAY and must not repeat them; the app forgets them tomorrow. **The quiz log powers** the streak tag, the Quiz History modal, the "taken today" state, and the per-topic recency. **Session persistence:** a mid-quiz close can resume (the aided-review-sessions store under the reserved `__archive_quiz__` key). **Preload:** the quiz's Request 1 is preloadable (the `preloads.json` store under the reserved `__archive_quiz__` key, type 'archive') and is included in "Preload all due". **Settings:** "Questions per quiz" field (`settings.archiveQuizQuestionCount`, 5-50, default 20). **The AI instructions:** `OpenRouter_Instructions.md` v2.9 â€” the new `COMMAND: /archivequiz` (app-driven, JSON output contract, Key Takeaways "Targeted Review Checklist" concept pool, two-axis distribution, no SRS changes â€” the quiz NEVER emits ops). The old chat-flow Archive Quiz Exception (20-question/5-5-5-5, "Answer in a single message", Read-Modify-Write SRS rows, Learning Objectives) and the Step 4 10/30-question contradiction are REMOVED. **Verified:** the AI Studio instruction sync already auto-replaces stale instructions on every run (mst-automation.user.js `aiStudio.setupAndRun` compares the live textarea to the local file and replaces on mismatch) â€” no change needed there.


- **AI PAGE AGENT (2026-10-02, contract #120):** the hardcoded page navigation/interaction in AI Studio + GNB is being replaced by an AI agent that OBSERVES a condensed page map and decides every action from a natural-language goal. **Why:** every recent pipeline failure was hardcoded page logic meeting a page that changed (the GNB source-wait false-positive, the â‹® wrapper, the thinking-block turn, the skipTitles collision, the readiness-queue null client, and the 2026-10-02 GNB redesign). **The split:** the deterministic skeleton (job state machine, queues, per-job tab scoping, Chrome lifecycle, tracker/file/disk I/O, the manual-Send gate, success predicates, budgets, logging) STAYS in the app; page interaction becomes agent-owned. **UI-agnostic primitives** live in `mst-automation.user.js` (the PAGE AGENT section, `window.mstTM.agent.*`): `observe` (full/delta condensed map with stable refs e1..eN), `click`, `type`, `pressKey`, `scroll`, `readText`, `waitFor`, `navigate` (allowlisted hosts only), `extractResponse` (raw text + SHA-256), `pageSignature`, `sha256`. Refs are valid only until the next observe; a stale ref returns STALE_REF (never a wrong click). **The loop** lives in `electron/services/page-agent.js` (`runGoal`): observe â†’ plan (2-6 actions per model call) â†’ execute â†’ ground â†’ verify. Two-model routing (first-line + escalation, Settings `agentModelId`/`agentEscalationModelId`), learned self-healing page schemas (`page-schemas/<key>.json` via the `remember` tool), step/token budgets, loop detection (same signature + action twice â†’ escalate), and a prompt-caching-friendly stable prefix (instructions â†’ schema â†’ goal; variable delta last). **The durable rules** live in `AI_Instructions/Page_Agent_Instructions.md` (v1.0). **NOTES-INTEGRITY INVARIANT:** large content (the notes) is NEVER routed through the model â€” `extractResponse` returns the raw text to the CALLER as an artifact and only a length + hash to the model; the app verifies SHA-256 at every hop (extraction â†’ local write â†’ GNB paste). **The AI Studio manual-Send gate (contract #87) stays app-owned** â€” the agent has no Send tool. Screenshots are a fallback only (crop + downscale + WebP/JPEG ~80; runs locally in ms). **Manual test surface:** the `agent:run-goal` IPC (`window.mst.agent.runGoal`) runs a goal against a tab in shadow mode by default. **Migration is phased** (shadow â†’ GNB artifact sweep â†’ GNB paste/create-lecture â†’ AI Studio setup/extraction â†’ denial recovery); old hardcoded page functions are deleted only after each flow is verified (no-silent-removals). Plan: `plans/2026-10-02_ai-page-agent-automation.md`.


- **AI PAGE AGENT â€” Phases 4-9 (2026-10-02, contract #120 note):** the shadow-mode trigger is an MST-menu item (`#pill-agent-shadow`) that opens a goal modal (`#agent-shadow-modal`); the Run button calls `window.mst.agent.runGoal({ goal, target, shadow })` (shadow by default). The agent-owned flow layer lives in `electron/services/agent-flows.js` (a factory: `gnbPasteNotes`, `gnbCreateLecture`, `gnbDownloadArtifact`, `aiStudioPrepare`, `aiStudioExtract`, `aiStudioObserveDenial`), each a goal + an APP-OWNED verify predicate, gated behind `settings.agentLiveMode` (default OFF). The orchestrator exposes `setAgentFlows(flows)`; main.js's `getAgentFlows()` constructs the layer with `callPage = chromeSvc.tmCommand` and injects it. **Wired behind the flag:** the GNB paste (QUEUE 1), the GNB `/create_lecture` (QUEUE 2), and the AI Studio extraction. **Defined but not yet wired:** the GNB artifact download, the AI Studio prepare (needs the app to own the file upload + prompt construction), and the denial observation. **Notes-integrity:** `agent.setClipboard {text}` (app-only, direct CDP) + `agent.pasteClipboard {ref}` (a model tool, NO text argument) keep the notes out of the model's token stream; `notesSha256` (Node crypto) logs the hash at the extraction, local-write, and GNB-paste hops. `runGoal` now re-observes AFTER the actions and passes the POST-action observation to the verify predicate. `Page_Agent_Instructions.md` is at v1.1. Test: `scripts/test/cases/page-agent.js`.


- **AI PAGE AGENT â€” DEFAULT-ON + kill-switch (2026-10-02, contract #120 note):** the agent is now the DEFAULT driver of the whole Add Topic â†’ AI Studio notes â†’ GNB paste â†’ `/create_lecture` â†’ AI Lecture download-and-verify pipeline (the Panopto download step stays as-is). The kill-switch is `settings.agentHardcodedMode` (default OFF; Settings â†’ Browser Agent â†’ "Use hardcoded page automation (fallback)"); `agentFlows.liveMode()` = `!agentHardcodedMode && !!agentModelId` (no agent model â†’ hardcoded fallback). The hardcoded page functions are KEPT but inactivated (behavior rule 13). **AI Studio setup is agent-owned** (`aiStudioPrepare` owns model + system instructions + grounding + files + prompt; the manual-Send gate stays app-owned). **New app-owned primitives:** `agent.setFiles`/`agent.attachFiles` (file bytes never through the model) and NAMED clipboard slots (`agent.setClipboard {text, slot?}` / `agent.pasteClipboard {ref, slot?}`; the setup uses `prompt` + `instructions`). **GNB artifact download is agent-owned** (`artifact-sweeper.js#downloadMissingArtifactsViaAgent` runs `gnbDownloadArtifact` per missing part, then the app verifies on disk + moves/renames; the hardcoded watch loop is `downloadMissingArtifactsHardcoded`). **Denial:** `recoverFromDenial` calls `aiStudioObserveDenial` when live (extra reading; the app-owned hold-off stays). The shadow modal is kept as a permanent manual diagnostic ("Agent (Diagnostic)"). Tests: `page-agent.js` (modal-Close regression) + NEW `page-agent-live.js` (live shadow run; SKIPs without a model/tab). `Page_Agent_Instructions.md` v1.2.

## 22. THE TUTOR CHAT (2026-10-22)

- **THE PAGE.** The Chat page is the third sheet of the page shell
  (contract #127) — a rail button switches to it. `renderer/js/chat.js` owns
  it; `renderer.js` only calls `window.mstChat.renderChatPage()` from
  `switchPage` and exposes the few internals the chat cannot reach on its own
  through `window.mstAppBridge` (the topics, the current model, the
  flat-to-srs conversion, the cost helper, the tool-capability check,
  `openEditTrackingModal`, `streamChat` and `addNotification`).
- **THE LOOK** is the legacy overlay's central chat workspace
  (`Open_Notebook/MST_Code/gemini-notebook-overlay.user.js`): a full-height
  glass panel (`rgba(24,24,27,0.5)` + `blur(16px)`, radius
  `16px 16px 36px 36px`), messages that fade out at the top and the bottom (a
  90px alpha mask), a Gemini-style input capsule (`rgba(255,255,255,0.07)` +
  `blur(12px)`, radius 29px, 58px at rest, auto-growing to a third of the
  panel), and a circular 40px send button painted with the wallpaper theme's
  gradient. Ctrl+Enter sends; plain Enter is a newline.
- **THE TRANSPORT** is the app's existing streaming bridge, not a local HTTP
  server: `openrouter:chat` (main) -> `chatCompletion({onDelta})` parses
  OpenRouter's SSE in the MAIN process -> the deltas are pushed to the
  renderer on `openrouter:stream:<ts>`, and `openrouter:abort` kills the
  in-flight request with the per-channel AbortController. The OpenRouter key
  stays in the main process (DPAPI) and never reaches the renderer.
- **THE TOOL LOOP** is native tool calling (the same mechanism an agent
  harness uses): the model emits a structured tool call, `openrouter.js`
  merges the streamed argument pieces and relays them as a `tool_call` delta,
  the renderer runs the app's own read-only lookup, and the result goes back
  as a `role: 'tool'` message. The loop is bounded (`MAX_TOOL_STEPS` = 4
  lookups per answer). When no tools are sent — every review, quiz and
  preload — the streaming path is byte-for-byte unchanged.
- **THE CONTEXT** of one turn = the chat's own instructions + (optionally) the
  attached topic's notes / tracking state / `user-notes` fence + up to 3
  excerpts from the automatic cross-exam search + the compacted conversation.
- **THE STORE** is `threads.json` under a reserved key: `__chat__:general` or
  `__chat__:<topicId>` — the same pattern the Archive Review Quiz uses.


- **MODELS & AI (2026-10-30, contract #150).** The standalone Models page became three cards in Settings Models & AI, and the usage log became the app's granular cost tracker. The advisor service (`model-advisor.js`) is the single cost authority: `computeCostFromPricing(pricing, tokens)` is the validated formula (per-token prices; reasoning at the completion rate; 4-decimal cents), and `getUsageDetailed(budget)` is the one aggregation the Usage panel renders (model / model x kind / provider / session type / day + budget spend). The budget-aware research mode ranks by EMPIRICAL session cost from clean history, flags a never-used model as `projected`, and marks `budgetFits` from the raw sessions quotient. Provider recommendations fetch the live per-model endpoint catalog only for the top models and fall back to the catalog top provider. The renderer prices each request with the same formula from the boot-loaded catalog and sends the full row; the vision path reports through `structuredJsonVision`'s optional `onUsage`. The tab's three card bodies render on first activation, and `switchPage('models')` redirects to the tab (old `lastPage` values still work).

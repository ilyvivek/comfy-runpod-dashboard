# MST Behaviour Lessons — the dated running lessons log

<!-- Moved out of .roo/rules/01-mst-behavior.md on 2026-10-20 (the
     always-loaded context shrink). VERBATIM. Every retrospective writes
     its entry HERE (the §0c mandate in the behaviour file points at this
     file) and adds one line to the TOP TRAPS list in the behaviour file.
     Read the entry for a trap before you repeat it. -->
### 2026-11-01 — THE ASSISTANT ENDPOINT-SELECTION + USAGE-LEDGER ROUND (user request: the dashboard's assistant could pick only a MODEL, never the provider ENDPOINT; add per-request token/cost tracking and auto-pick the cheapest endpoint for the selected model; then run the harness with "Create image" across the user's models). Real cost $0.399683 / 104 steps / 83.5% cache hit, user-supplied.

Delivered: `backend/model_catalog.py` (OpenRouter models + `/models/{model}/endpoints` catalog with TTL caches; shared cost engine `price_usage`/`estimate_tokens_for_request`; `choose_endpoint` filters free endpoints, `status<0`, streaming/vision/context/max-output, keeps uptime>=90 when healthier options exist, and is sticky to the previous endpoint within 10% to protect prompt cache; the routing slug is the endpoints API's `tag`, NOT a display-name slug); `backend/assistant_usage.py` (JSONL ledger at `dist/assistant-usage.jsonl` in the ONE store, background `/generation?id=` reconciliation, `summarize_usage`); `backend/assistant.py` (active selection state, per-request provider resolution in `chat()`/`chat_stream()`, extended usage with cached/cache-write/cost, per-call success/error ledger rows); `backend/main.py` (models now return `active_selection`, new `/api/assistant/endpoints?model=`, set-model takes `mode`/`provider`/`quantization`/`allow_fallbacks` with pinned-slug validation, new `/api/assistant/usage/summary`); `frontend/index.html`+`frontend/app.js` (two-level model->endpoint selector, localStorage persistence, endpoint + real-$ in the usage line); build/test: `scripts/build_exe.bat` hidden imports, `scripts/test_model_catalog.py` (6/6), `scripts/check_endpoint_selection.py` (live, $0), `scripts/test/cases/assistant_endpoint_auto.py`, plus `_check_endpoint_auto` in `ai_agent_generate.py`. Verified: unit 6/6; build exit 0 ("ALL MARKERS IN BUNDLE"); `assistant_endpoint_auto` PASS 2/2 (v4.1-flash->open-inference/fp4, v4-flash-0731->deepinfra/fp8, glm-5.3-flash->relace/fp4); `ai_agent_generate` PASS 12/12 (image saved, endpoint auto-selected). Also fixed a PRE-EXISTING uncommitted corruption in `backend/generation_queue.py` line 1 (`een` prepended; HEAD was correct) that broke the build verifier.

**WENT WELL (follow these):** (COST) The rules were read first and reads were batched; the pure unit tests and the live GET-only `scripts/check_endpoint_selection.py` ran BEFORE the expensive build/harness, and that pre-flight caught the slug bug for $0 instead of after a rebuild+pod run. (SPEED) The cheap multi-model harness case (no pod) was created and run before the expensive image case; the long image run was finally completed with the `background_process` monitor, which survives the shell cap. (RECORDED-LEARNINGS EFFECTIVENESS) The repo's own model-routing example (`open-inference/fp4`) exposed the display-name slug bug on first contact; the harness rule "run only the relevant cases" kept pod spend to one image run.

**COULD HAVE BEEN OPTIMIZED (fix this):** (COST) (1) THE SHELL 120s CAP: the build ran once with no timeout and was killed; the harness ran twice with no `timeout` field and each time was killed at 120s, forcing two orphan-pod checks and two partial runs — and a THIRD attempt that DID pass `timeout: 1200000` was STILL killed at 120s, proving the shell call is hard-capped here regardless of the field. Long runs must use `background_process` from the first attempt. (2) The first slug implementation built the routing slug from `provider_name` + quantization, which is WRONG for providers whose display name differs from the slug ("OpenInference" must be "open-inference") and collapses service-tier variants (`deepinfra/fp8` vs `/fp8/flex` vs `/fp8/priority`); the endpoints API's `tag` is the authoritative slug and should have been used from the start. (3) Editing `ComfyRunPodDashboard.spec` to add the hidden imports was redundant — `build_exe.bat` regenerates the spec from its own `--hidden-import` flags, so the batch-file flags were the only edit that mattered. (SPEED) The PyInstaller rebuild was the slowest serial step and had to follow the source changes, but the first wasted kill/rebuild cycle was pure loss. (RECORDED-LEARNINGS EFFECTIVENESS) The existing TOP TRAPS line said "pass the timeout parameter"; the field WAS passed on the third try and the shell still capped at 120s — a text-only trap cannot beat a hard tool cap, so the fix is structural (§0b rule 22: long commands use the background-process runner).

**THE MEASURE (real numbers, user-supplied):** 104 steps · $0.399683 · In 4,443,762 / Cache R 22,478,171 (83.5% hit) / Out 58,289 / Reason 205,232. About 6-8 avoidable requests: the killed build + re-run (~2), the two killed harness runs + the cleanup/orphan checks (~4), and the redundant spec edit (~1). The dominant cost was the legitimate implementation plus the one requested image-generation verification; the avoidable portion was the 120s-cap kill cycle, now fixed by §0b rule 22.

### 2026-11-01 — THE STAGE 1 APPEARANCE REFINE (OPEN report 19:54, tagged Refine: hide the thumbnail gallery + concept finder, hide the side annotation columns + the pointer line, size the slide panel to the slide, move the checkpoint questions AND the closing quiz into a glass panel beside the slide, one clear glass on every Stage 1 panel). Four user feedback rounds. Committed 9430d00, 85c6e08, 957dd80, b7cb254, 70a2c03 (+876e584 docs). Real cost $0.212723 / 111 steps / 90.2% cache hit, user-supplied.

The report asked for six visible changes to the Stage 1 lecture surface. Delivered: the thumbnail gallery (and its "Find a concept" box) hidden; the two side annotation columns and the pointer line hidden, keeping only the on-slide hollow circle that morphs into the card; the slide glass sized to the slide's dimensions plus an EQUAL padding on all four sides; the checkpoint questions moved out of the bottom dock into a glass panel BESIDE the slide, flush to the window's reports-panel side, content-height with a scrolling body, rendered as the same flat `.aided-doc` a review uses, with "Checkpoint · Slides 2-4" on one row (Hide beside it) and a wrapping title on the next; the closing quiz shows the slides beside the questions (the `#aided-panels` row reversed); every Stage 1 panel uses the contract #156 clear glass. New guard case `scripts/test/cases/stage1-appearance.js` (12 checks, proved 9/9 FAIL at HEAD via a detached worktree).

**WENT WELL (follow these):**
- COST: the plan gate ran first (§0e) and the user approved in one message; the read-before-touch gate and the Tier-1 reads were done once and reused; every layer landed as ONE batch of `edit` calls per file with `node --check` + a marker grep in the same call; the ONE guard case was written before the change and PROVED non-vacuous against HEAD with `git worktree add --detach` (the `git archive | tar` trap avoided); the commit staged explicit paths and left another session's dirty `.kilo/*` + `scripts/model-probe.js` untouched.
- SPEED: the HTML restructure was two disjoint, order-independent edits (cut the old dock, insert the new) so no duplicate `id` ever existed — verified by counting ids in the same call; the build and the commit were batched per round.
- RECORDED-LEARNINGS EFFECTIVENESS: the read/verify/one-build/validate-anchors traps held all round; the worktree trap and the no-leading-whitespace anchor trap were applied correctly on the first try.

**COULD HAVE BEEN OPTIMIZED:**
- COST: (1) THE GUESSED GEOMETRY: the glass sizing cycled exact-slide → ratio+proportional-padding → slide+uniform-padding, three rebuilds, and the "left padding" complaint was resolved only after two rounds because I could not tell from the screenshot whether it meant the panel's inner padding, the gap to the slide, or the outer margin to the window. One question at the plan gate would have pinned all of it. (2) THE WRONG ATTRIBUTE: the dock's side mirror was written against `body[data-side-panel="left"]`, but the notes/reports/mods panels use `data-note-side` (`applySidePanelLayout`) — a real bug shipped in round 1 and only caught in round 3. (3) THE HIDE REGRESSION: round 3's "Hide" removed the panel and its only restore control, and left the slide cut off — a usability regression the user reported. (4) One no-op `edit` (identical old/new) cost a request.
- SPEED: four `npm run dist` builds + five commit/push cycles for ONE report; the round-3 hide fix and the flush-offset fix could have been one pass. The builds were unavoidable given the user tested between rounds, but the rounds themselves were caused by (1)-(3).
- RECORDED-LEARNINGS EFFECTIVENESS: the mechanics were strong; the gap is DESIGN, not discipline — nothing told me to (a) resolve WHICH element/side/gap a visual spacing complaint names before editing, (b) state the exact sizing FORMULA in the plan and get it confirmed, or (c) never ship a hide/collapse with no visible way back. (a)+(b) are now §0b rule 20, (c) is §0b rule 21, and both are TOP TRAPS lines.

THE MEASURE: about 2 avoidable rounds (the exact-size glass + the wrong-attribute / no-way-back regressions), each a build + commit + user retest. Disciplines: name the element, the side and the gap in a spacing report (and read the attribute the app writes); state the sizing formula and confirm it at the plan gate; a hide control always leaves a visible way back and the freed surface re-centres.

### 2026-10-31 - THE BOOT RESOURCE-STORM ROUND (OPEN report 18:44: the app above 30% CPU, over 2 GB RAM and high power; three of four causes fixed, the largest left open)

The report’s cost was three things, all proven from the live log on the 18:29 boot: the automatic annotation + Stage 1 pass rebuilt the whole 58-topic home deck ~86 times in 24 s (258 `Topics panel: Rendered` lines) because `setStage1Pipeline` rendered on every per-topic status change; the pass asked for 58 Stage 1 packs and each call re-read + re-parsed the 190 KB cache; and two hidden Microsoft web windows (To Do + Calendar) were created at boot and kept alive unthrottled the whole session. FIXED: `panelRenderBatchDepth` batches the pass to ONE render at its end; the pack cache is parsed once (mtime/size); `MS_WEB_ENABLED = false` opens NO Microsoft window and the Today panel degrades honestly. Measured after: 258 -> 33 render lines, one render in the 22 s pass, zero Microsoft windows. Committed dd6da4a. Real cost $0.085663 / 46 steps / 89.9% cache hit, user-supplied.

**WENT WELL (follow these):**
- COST: the diagnosis came from ONE batched log analysis (render count per minute, top repeated messages, the boot window), so the report was localised to three causes before any source file was read; the fix was nine `edit` calls in ONE message plus one validated doc script; the guard was written once and proved 3/3 FAIL at HEAD and 3/3 PASS at the change (a temp MST_SOURCE_ROOT copy of HEAD, no git mutation); the commit staged seven explicit paths and left four unrelated dirty files alone.
- SPEED: the whole layer - three source files, a new case, three rule files, the report status flip - landed in two write calls plus one build, and the freshly built app was then read for before/after numbers instead of asking the user to test first.
- RECORDED-LEARNINGS EFFECTIVENESS: the TOP TRAP about the boot-time re-render storm was loaded and pointed straight at the defect, and the batch flag encodes it structurally so the trap no longer depends on a future session remembering it.

**COULD HAVE BEEN OPTIMIZED:**
- COST: (1) THE MIS-ATTRIBUTION: I attributed the 24 s pass to the deck renders and promised "~1 s after the fix", but the wall clock was dominated by 908 MB of slide-PDF reads per start - and the `files:read-file-bytes` lines were ALREADY in the log I had read, one of them naming 33,182,885 bytes. The renders were real (86 -> 1) but the tail stayed 22 s, so the completion had to correct its own promise. (2) The doc patch script set `ROOT = __dirname` while living in the temp dir, so it aborted with MISSING FILE and cost one retry. (3) The approved plan item "read all 58 packs in ONE call" was delivered as a main-side parse cache; the 58 round trips stayed (and were not the bottleneck). (4) The lessons script applied TWO replacements to the SAME file, each computed from the original text, so the second write silently reverted the first (the new TOP TRAPS lines vanished) and cost one repair call - splice multiple edits to one file back-to-front, or recompute after each.
- SPEED: the mis-attribution is the slowest step of the round - a per-step cost measurement (bytes read, IPC round trips, DOM rebuilds) before the promise would have shown the PDF reads immediately, and the fix could have covered four causes in one pass instead of three.
- RECORDED-LEARNINGS EFFECTIVENESS: every MECHANICAL discipline held this round (offset AND limit on every ranged read, one batch of edits, one build, one commit, validate every anchor before writing, no PowerShell on source files) - the one miss was analytical: the traps are strong on "measure and verify", but nothing said "attribute a wall-clock cost by measurement before you promise a number". That is now §0b rule 13.

THE MEASURE: about 3 avoidable requests (the ROOT-wrong script abort, the two-edits-one-file clobber, and the follow-up round the un-measured promise forces for the 908 MB slide reads). Disciplines: sum the measured per-unit cost of EVERY step in a slow loop before attributing the cost to one of them; pass an explicit project ROOT to a script that lives outside the repo.

> **STRUCTURE (user mandate 2026-10-26):** every dated entry analyzes THREE dimensions — COST, SPEED, and RECORDED-LEARNINGS EFFECTIVENESS — and each dimension appears in BOTH the "went well" part and the "could have been optimized" part. An entry that skips a dimension (or covers it on only one side) is incomplete; see the §0c mandate in `01-mst-behavior.md`.

### 2026-10-31 — THE HOME DECK TIMELINE TITLE ROUND (the Timeline lane's topic names were invisible; one read-only diagnosis, a runtime-only proof, one fix commit)

In the Timeline layout the Unaided & Weakness lane (9 cards) squeezed every card below its content: the lane is a fixed-height flex column that scrolls, the cards were `flex-shrink: 1` and the timeline rule set `min-height: 0`, so the `nowrap`/`overflow:hidden` `.topic-name` collapsed to **0px height** while badges and the Preload button stayed visible. Only the lane with more cards than the column could fit was affected, which is why Aided (2 cards) looked fine. FIX: `.home-topic-card` and `.home-group-head` are `flex: 0 0 auto` (content height kept; the lane scrolls), `.topic-name` carries a `title` for the narrow focus rail, and `home-layouts.js` now asserts every card title is non-empty, visible, has a real box, sits inside its card, and is untruncated in command/timeline. Committed 231084c. Real cost $0.164646 / 61 steps / 95.0% cache hit, user-supplied.

**WENT WELL (follow these):**
- COST: the diagnosis was ONE CDP session: set Timeline, read the DOM, then inject `flex: 0 0 auto` at runtime and re-measure — the fix was PROVEN before a single file was edited (title 0px → 17px, lane `scrollHeight` 1120 > 940). No app code was touched until the user approved. The commit staged four explicit paths and left every unrelated working-tree change alone.
- SPEED: the layout switch, DOM measurement, screenshots and the runtime experiment were single batched scripts, not one probe per question. The fix itself was three small edits, one build, one commit.
- RECORDED-LEARNINGS EFFECTIVENESS: the #156 note/index mismatch was caught by grepping the note file (the index claimed an entry that did not exist) and the missing note was written in the same commit; the new guard directly encodes the 2026-10-31 TOP TRAP "a green layout check can ship blank cards" — but at the ELEMENT level, which the old case never checked.

**COULD HAVE BEEN OPTIMIZED:**
- COST: (1) THREE `read` calls passed `limit` with NO `offset` and re-sent the file top — the exact trap already listed twice in TOP TRAPS, and it cost ~3 requests before switching to `Get-Content -Skip/-First`. (2) TWO harness runs were killed at the 120s shell default because the `timeout` parameter was omitted on the call — the trap that says "every long-running shell command passes an explicit timeout" was loaded and still missed twice, costing two relaunch/cleanup cycles and two partial runs. (3) The first full harness attempt bundled three cases in one call, so the kill landed mid-startup and produced no results at all.
- SPEED: those five request-equivalents were pure waste; a ranged read with both fields and a per-case timeout (or one case per call) removes them.
- RECORDED-LEARNINGS EFFECTIVENESS: the traps were diagnosis-strong and prevention-weak AGAIN — the mechanical rule exists, but it was not applied at the moment of the call. The harness finding itself was handled per the new §2c.3 gate (report → wait), which prevented an unapproved test-stability edit; the user then narrowed the scope to the title fix, exactly as the gate intends.

THE MEASURE: about 5 avoidable requests (3 top-of-file re-reads, 2 killed harness runs). Disciplines: pass `offset` AND `limit` on every ranged read (switch to a bash range read after two identical tops); pass an explicit `timeout` on every long shell call and run one harness case per call.

### 2026-10-31 — THE OPEN-REPORTS ROUND (seven reports; the sweep report skipped at the user's request)

Seven OPEN reports were fixed in one pass: multiple screenshots per report (a list, one `Screenshot:` line each, read EVERY image), the `Track After Fix: yes` checkbox (implementing its fix flips the report straight to TRACKING), the page rail above the Reports/Mods panels, the reports-panel text-shadow halo removed, left/bottom side-panel tooltips + a mirrored panel slide-in, Space = play/pause in Stage 1, and the Archive Quiz's own Slides tab (a selector built only from the quiz's own topics). Real cost $0.124738 / 65 steps / 93.6% cache hit, user-supplied.

**WENT WELL (follow these):**
- COST: the investigation was batched into three parallel reads (report blocks + code greps), the implementation was one validated patch script per layer (store, renderer/HTML/CSS, rules), the guard suite and the non-vacuous proof ran in single calls, and the build/commit/push were one pass each. The new guard case was written once and proved against HEAD in a throwaway git worktree.
- SPEED: the plan gate posted all seven reports as per-report blocks and collected the two open decisions in one message; the user's "ignore the sweep" reply arrived before implementation, so nothing was built twice. The archive-quiz fix reused `renderAllSlidesTab` instead of duplicating the slide viewer.
- RECORDED-LEARNINGS EFFECTIVENESS: the reports/Stage 1/Archive Quiz read-before-touching notes and the no-data-loss rule drove the design; the `updateReport` preservation fix came directly from reading the existing store code against the new fields, and the "read all screenshots" behaviour rule was updated with the feature in the same commit.

**COULD HAVE BEEN OPTIMIZED:**
- COST: (1) FOUR ranged `read` calls passed a limit with NO offset and re-sent the file top each time — the exact trap already in TOP TRAPS; it cost ~4 requests. (2) The first multi-file patch script copied a trigger-table row from the ARCHITECTURE file and applied it to the CONTRACTS file, so the third file's anchor missed AFTER the first file had already been written — one failed run + a second patch script. (3) A `git archive | tar` attempt to build the HEAD comparison produced a mangled archive and a long retry loop — one wasted request plus a wall of output.
- SPEED: each of those cost a round trip; the offset omission is the slowest repeated step in the round.
- RECORDED-LEARNINGS EFFECTIVENESS: the range-read trap was loaded and still repeated four times, so diagnosis alone keeps failing; the structural fix is now in §0b as a mechanical rule (offset AND limit on every call; switch to a bash range read after two identical tops). The anchor trap was about "never build an anchor from memory" — which happened again — so §0b now requires validating EVERY anchor in EVERY target before writing ANY file, and `git worktree add --detach` replaces the archive pipe for pre-change proofs.



### 2026-10-27 — ### 2026-10-31 - THE ARTIFACT-DOWNLOAD MISLABELLED-PART ROUND (report 2026-10-30 22:02, "Unable to Download after AI Lecture", Headache; the ONE report in scope, now TRACKING at the user's request with an in-block addendum). NotebookLM had generated all four artifacts; the app saved the PART 2 audio as "AI Lecture Audio for Headache Part 1.m4a" because it read the part number from the REUSED "View prompt and sources" dialog while that dialog still held the previous row's text (its own reads 8 seconds earlier said Part 2) - and the genuine Part 1 audio was then skipped as "already downloaded" on every pass, so the topic sat at 1/2 audio while the auto-sweep waited for a part no row could ever supply. PROOF: a local Whisper transcription of the saved file's first 75 seconds says "This is part two ...". FIX (gnb-tab.js): the dialog read must be FRESH (text changed vs the pre-open snapshot) and SETTLED (two identical reads ~120ms apart); a part needs TWO agreeing reads; the chosen artifact is RE-READ and must still match immediately before Download; a topic whose remaining unseen artifacts all claim parts already on disk logs Artifact MISMATCH loudly instead of waiting. DATA REPAIR: the file was renamed to Part 2 after the proof and the rebuilt app's boot sweep downloaded the real Part 1 (log 22:34:36; topic COMPLETE 2/2 audio + 2/2 slides). Guard: scripts/test/cases/artifact-sweep-traceability.js (7 checks, non-vacuous). Real cost $0.090895 / 57 steps / 96.8% cache hit, user-supplied.

**WENT WELL (follow these):**
- COST: the diagnosis was ONE log window + ONE folder listing + ONE tracker read before any code was touched, and the disproof of "NotebookLM failed" came from the app's own traceability history (alternating Part 1/Part 2 reads, plus an AUDIO row once read as a SLIDE DECK prompt). The fix was three small edits in one file, one guard case, one rebuild, one commit, one ledger add. The rebuilt app's relaunch ran the boot sweep, so the proof run cost no extra requests.
- SPEED: the plan gate was ONE post with a per-report block and three decisions collected in ONE question call; the user answered all three at once. The proof (ffmpeg 75s cut + Whisper base) ran in one command and produced a quotable sentence instead of an inference.
- RECORDED-LEARNINGS EFFECTIVENESS: the sweep trigger rows (#44/#46/#92/#123) and the 2026-10-25 all-artifacts-finished lesson were read FIRST, which is why the part-number path was inspected before the download code; "verify the artifact, not the exit code" made me check the exe mtime; "a report without a screenshot is diagnosed from the app log" set the method.

**COULD HAVE BEEN OPTIMIZED:**
- COST: (1) THREE read calls passed a limit with NO offset and re-sent the file TOP each time - the exact trap already listed in TOP TRAPS. (2) The first patch script emitted the page-side regexes with SINGLE backslashes because the script built them inside a template literal, so the first build shipped a reader that could never match and the live sweep reported NO_TRACEABILITY_TEXT - one extra build + sweep cycle; a guard pin now asserts the doubled form. (3) The report write computed the insert index BEFORE changing the Status line, and the 10-character shrink shifted it, splicing the addendum into the next report's heading - one repair.
- SPEED: each of those cost a round trip; all three were avoidable by discipline the rules already name.
- RECORDED-LEARNINGS EFFECTIVENESS: the ranged-read trap was IN the always-loaded list and still happened three times - diagnosis-strong, prevention-weak. It is now restated as a mechanical check ("a limit with no offset is a top-of-file read"), and the index-shift trap is added as a procedure, because neither was actionable at the moment of the call.

THE MEASURE: about 5 avoidable requests (3 top-of-file re-reads, 1 build+sweep cycle lost to the escape collapse, 1 seam repair). The disciplines that remove them: pass offset+limit on every ranged read; double the escape count for every template-literal layer a patch emits; recompute any splice index after mutating the same string.

THE AUTO-SLIDE-ADVANCE RADAR-TRIGGER + BACKFILL ROUND (report 17:21 — "Is the Auto-Advance slides feature implemented? Why is it not working?"; the ONE report in scope). The feature was FULLY implemented (service + chip + wiring since 10-26) but its only trigger was DEAD: the mapping was gated on `entry.missingAudios.length > 0` inside the artifact sweeper's post-download verification loop, yet BOTH download paths (gnb-tab.js splice at ~1297 + the agent filter in artifact-sweeper.js) had already removed the parts from that list — so the guard was ALWAYS false by the time the verify block read it, and `ensureForTopic` never ran ONCE (evidence: no `Slide Advance:` line in the log ever, no `slide-advance.json`, no `slide-advance-transcripts/`, while real audio downloads did verify). THE FIX (the user's own redesign, approved): the trigger MOVED to the transcript watcher's radar sweep — the same "a new file landed in Course_Files" detection that transcribes Panopto videos — now detecting the `.m4a` itself in the topic's AI Lecture folder (PHASE B: `isAiLectureAudio` + the settle guard + `dispatchAiAudioMapping` → `setSlideAdvanceHook` → `ensureForTopic`), with pre-existing audios baselined at boot (no boot backfill). The dead sweeper hook was removed; the Regenerate direct call stays. THE BACKFILL (the user's explicit choice — ONLY the 3 Stage 1 topics due today): `scripts/backfill-slide-advance.js` (one-time migration, never boot code) transcribed CNS Simulants (1 audio, 20 boundaries), Disorders of Childhood and Adolescence I II (2 audios, 40), Somatic Therapies (1 audio, 20) — ALL IN PARALLEL (the user's explicit "run all the audios in parallel" correction after the first sequential run). Guard case rewritten (reports-2026-10-26-round.js, 7/7) + stale 13:05/12:40 status-pin fixed in the same commit. Real cost $0.202064 / 112 steps / 90.8% cache hit, user-supplied.

**WENT WELL (follow these):**
- COST: the diagnosis was THREE evidence-proof greps + TWO code reads before any fix — the "never ran" conclusion came from the absence trio (no log line, no cache file, no transcripts dir) plus the drained-list confirmation, so the fix was ONE change (the trigger), not a new feature. The report stayed the only scope item. One rebuild (after the code edits, before the parallel-rewrite which is dev-side only), one commit, one push, one ledger `--add`. The wakeup-based waits (background_process + schedule_wakeup) replaced sleep-loops entirely.
- SPEED: the plan gate was ONE post: a definitive yes/no answer to the user's design question ("would the radar watcher work? — yes, here's why, with the one correction: route to ensureForTopic, not the video/archive path") plus the file-by-file list and ONE open question (remove the dead hook? — approved in one word). The backfill ran in the background; the transcription was monitored by scheduled wakeups, never blocking turns.
- RECORDED-LEARNINGS EFFECTIVENESS: the 2026-10-05 truncated-transcript lesson (never read a file mid-write; require a settled size) was applied to the new AI-audio dispatch BEFORE it was written — the settle guard is in the radar hook, not added later. The read-before-touch helper named the #108/#103/#118 auto-slide-advance note, and the guard case for the chip/tick (RAW audio time, per-deck, high-confidence-only) was VERIFIED CORRECT and left untouched — the round only fixed the trigger, not the parts that worked.

**COULD HAVE BEEN OPTIMIZED (fix this):**
- COST: TWO small wastes. (1) The backfill script was FIRST written sequential and started; the user immediately asked for parallel — the sequential run was stopped and the script rewritten. The parallel requirement should have been asked in the same instant the backfill was offered (it takes 4 whisper worker command lines either way). (2) The `git push` PowerShell "RemoteException" noise appeared again (the push itself succeeds; the wrapper is cosmetic) — the previous round already logged this and the fix (`2>&1 | Out-String`) still was not applied. (3) The TRACKING OFFER was accepted with a SECOND, brand-new TRACKING report even though the fix came from the EXISTING 17:21 report — the user's 2026-10-27 mandate: the tracked fix's info goes INTO the same report block as a `TRACKING ADDENDUM` (original complaint/status/screenshot unchanged), and a new report is created only when none exists. The duplicate 23:20 block was collapsed into 17:21 and the rule written into §0a.7 point 3.
- SPEED: nothing serial burned time — the slowest wall-clock steps (whisper on ~30–58 MB audios, ~15 wall-minutes for 4 in parallel on a laptop CPU) were correct background waits, and the guess "CNS json is 7 bytes = wrong spot" was disproven in ONE read (the file was mid-write and already carried real word timestamps). No parallel path existed for the raw whisper jobs themselves (the user's parallel request WAS the optimization).
- RECORDED-LEARNINGS EFFECTIVENESS: the DEEPEST lesson is a NEW trap whose structure the 10-26 rollout violated: **a guard that tests a list the preceding loop already mutated is dead code — verify a trigger against the ground truth (the file on disk), not the sweeper's bookkeeping.** The 2026-10-26 round shipped the auto-slide-advance feature with a verify-guard that could never fire; the 10-27 diagnosis found it in minutes because "did the code ever run?" is answerable from ABSENT side effects, but the FEATURE sat broken for a day the user could have been using. This earns a TOP-TRAPS line + a §0b tightening. The stale-pin handling also worked: the 13:05/12:40 screenshot check was proven already-failing at HEAD via `git show HEAD:` (the reports were promoted to PENDING in a LATER round) and the pin updated in the SAME commit — pre-existing staleness never blocked the round.

### 2026-10-27 — THE REGENERATE-NOTES-AND-LECTURE ROUND (report 15:26, the only report in scope: the topic-card ⋯ menu gained "Regenerate Notes and AI Lecture" — a FULL notes-pipeline re-run from the EXISTING transcript, reusing runWorkflow with a new `skipGnbHandoff` early-return for the AI Studio notes leg, a main.js `artifacts:regenerate-notes-lecture` handler that replaces the tracker notes ONLY after the new notes exist and deletes the old artifacts ONLY after the new files are verified on disk, a preload bridge, the renderer item + wrapper, a 7-check guard case, a non-vacuous proof, and a stale GNB v1.7→v1.8 pin fix; one code commit 529d51d + this rules commit; real cost $0.150915 / 100 steps / 94.1% cache hit, user-supplied)

**WENT WELL (follow these):**
- COST: the feature REUSED both proven engines (runWorkflow for the AI Studio leg, regenerateAiLecture + downloadMissingForTopic for the GNB leg) instead of writing a new generation path — the new code is orchestration only (~250 lines in main.js + one 6-line branch in runWorkflow + the renderer item/wrapper). The read-before-touch helper named the #138 notes; they were read FULLY (the genuinely-load-bearing entry: the delete-gate ordering) before the first edit. One `node --check` pass covered all 5 edited JS files; one guard run covered both the new case and the existing regenerate-ai-lecture case; one rebuild; one commit; one push; one ledger `--add`. The guard needles were chosen so the non-vacuous proof (git HEAD absence) is a copy of the case's own strings.
- SPEED: the plan gate was presented in ONE consolidated per-report post; the user's "implement the regenerate feature, forget the brainstorm + archive quiz" instant-scoped the round. The implementation read path was a straight line: existing handler → helpers → runWorkflow GNB block → exports → renderer item — each region read once.
- RECORDED-LEARNINGS EFFECTIVENESS: the #138 data-loss lesson (never a vacuous complete; delete old ONLY after >=1 audio + >=1 slide + >= expected verified on disk) shaped the new handler's `filesVerified` gate AND the guard case asserts it — the lesson was applied at the moment of writing, not just logged. The stale GNB pin was proven red at HEAD via `git stash` before being declared pre-existing, and the pin-update-in-the-same-commit lesson was applied (v1.8, with a note naming the low-yield round that shipped it).

**COULD HAVE BEEN OPTIMIZED (fix this):**
- COST: ONE avoidable request — the first attempt to isolate the main.js handler's body for the guard case used the channel string as the search origin, and the check-5/6 attitude (notes-replace gate + delete gate) read TWO overlapping slices of the same handler body that could have been one slice used twice. Also the "prove the pin was stale at HEAD" check ran `git stash` ... `git stash pop` in a separate request from the guard re-run — they could have been one chained command (the stash pop risk was real; the chain would have made it atomic).
- SPEED: nothing serial burned time — the diagnosis was complete before the plan gate, and post-approval the only serial steps were build → verify-mtime (both quick).
- RECORDED-LEARNINGS EFFECTIVENESS: the "never shorten a SEARCH block / anchor on a short unique marker" lesson was NOT initially applied to the `03-mst-contracts-notes.md` splice — the first new-note anchor assumed a heading that did not exist ("#138 · 2026-10-27 — THE DUPLICATE-STATUS BUG" was actually `#137`), failed `oldString not found`, and the retry with the real line landed first try. Same trap as the 2026-10-26 round's truncated-anchor failure — worth a TOP-TRAPS line. The read-before-touch helper's outputs were cleared from context mid-session, and the required #138 reads were re-done BEFORE any edit (correct per the gate; noted so a future session does not treat a cleared read as permission to skip the gate).

**WENT WELL (follow these):**
- COST: six report blocks were flipped / collapsed with SIX `edit` calls in ONE turn (no read → write → verify churn); the code fixes were batched two edits per file in the same turn; the guard additions (two new checks in mods-panel.js) were written from the fresh read of the file; the dated contract + architecture notes were added as short anchored splices; ONE `node --check` pass covered all five edited JS files; ONE guard run covered five cases; ONE rebuild; ONE commit; one ledger `--add`.
- SPEED: the Chrome-close diagnosis was a two-grep trace (the AUTO-SWEEP window + the launch context) plus one code read; the duplicate-Status root cause was found with two greps + two reads (mods-store.js + the renderer's in-line editor) before any edit; the icon regeneration reused a committed one-shot script instead of a hand session.
- RECORDED-LEARNINGS EFFECTIVENESS: the "spawned-handle exit-0 lie" warning (from §2d and the controller's launch notes) made the 19:06 "Chrome exited (code 0)" line immediately suspicious — the endpoint probe fix is the controller-level version of that lesson. The "read the WHOLE Reports section / enumerate ALL Status: OPEN lines" rule found the two dual-status blocks that a top-of-section scan would have missed.

**COULD HAVE BEEN OPTIMIZED (fix this):**
- COST: ONE avoidable request — the first attempt to splice the date-lesson into `03-mst-contracts-notes.md` used a long oldString that included an already-truncated read line ("(line truncated to 2000 chars)") and failed with `oldString not found`; the retry with a short unique anchor landed first try. The rule already exists (short unique anchor; never quote a truncated read); the failure was not applying it on the first attempt.
- SPEED: nothing serial burned time — the commit's `git push` printed a PowerShell "RemoteException" wrapper around normal git stderr output (the push itself succeeded); a `2>&1 | Out-String` would have hidden the noise and made the success obvious at a glance.
- RECORDED-LEARNINGS EFFECTIVENESS: the stale-pin proof worked as designed — the four `now-batch-2` failures (v4.22 vs the v4.9 pin, the removed model selector) and the reports-round dual-status flips (13:05/12:40 were already PENDING in the working copy) were shown to be pre-existing via `git show HEAD:` and the pre-session `git status`, and deliberately left out of scope. The lesson: when a guard fails on a file you did not touch, prove the pin is stale at HEAD BEFORE blaming yourself, and do NOT let it block the round.

### 2026-10-26 — THE PV-PROCEDURE + STATUS-TIERS ROUND (the user's behavior change for Pending Verification reports: Verified Failure = orange + appended log evidence, Suspended = grey + ignored, the both-ways evidence scan, the six-tier status vocabulary, the renderer + CSS + contract + rules updates; one code commit + one rules commit)

**WENT WELL (follow these):**
- COST: the rules-text change was ONE `edit` (the whole §0a.9 block); the renderer/CSS changes were three batched `edit` calls in one turn; the contract-registry index + read-before-touch row + the contract-note were three more batched edits; the stale-reference cleanups were two batched edits. No re-reads; every anchor was a fresh read in the same pass.
- SPEED: the status-key function, the status-select, and the two CSS blocks were all found with a single batched grep pass (± the CSS anchor retry was one cheap read); the contract/lessons files were read once each to get their exact append anchors.
- RECORDED-LEARNINGS EFFECTIVENESS: the "re-search the anchor after a failed edit" trap worked as designed — the first CSS `edit` failed on a comment line I had not included, a fresh 20-line read showed the exact text, and the retry landed first try. The "verify what actually landed with a grep" rule caught nothing missed (all three renderer edits confirmed present).

**COULD HAVE BEEN OPTIMIZED (fix this):**
- COST: ONE avoidable request — the first CSS `edit` used a two-line oldString that skipped the comment sitting between the rules (`/* The same colour … */`); the anchor was reconstructed from memory instead of the fresh read in context. The fix already exists in the rules (never reconstruct a multi-line anchor from memory); the failure was the reflex, not the rule.
- SPEED: nothing serial burned time — the whole change (rules + renderer + CSS + registry + notes + lessons) was ~12 tool calls across two turns.
- RECORDED-LEARNINGS EFFECTIVENESS: the "user's own words beat your reading" lesson applied — the user's instruction explicitly said 'you need to create a new status tag for this', which is what drove the renderer change (a rules-only edit would have left the Report panel unable to colour the two new tags). The lesson that a NEW status value needs app-side rendering, not just a rule line, is now baked into the §0a.9 note itself.

**ADDENDUM (the user's 2026-10-26 scope clarification):** a PV check is EVIDENCE-ONLY — no fixes, no code changes, no app edits, no rebuild; the ONLY writes are the `Status:` line and the appended Verified-Failure evidence. The status-tag feature above was an explicit "adjust your behavior" request, NOT a PV pass; a routine Pending Verification check must not repeat any of it (the §0a.9 NO-CODE rule + the TOP TRAP).

### 2026-10-26 — THE ALL-OPEN-REPORTS ROUND (six implemented: reopen auto-sweep, visible-through-setup focus, Brainstorm/Refine tags, white Create-page buttons, ann-dot colour breathe, auto-slide-advance; two held; three screenshot reports untouched; the standing PENDING-pass promoted 06:25 to FIXED; guard 7/7 non-vacuous; one commit 2c4113e; real cost $0.124135 / 59 steps / 89.2% cache hit, user-supplied)

**WENT WELL (follow these):**
- COST: one planned pass per layer — 9 backend edits + 13 renderer/rules edits in two batched turns, one syntax-check pass, one guard run + non-vacuity probe, ONE rebuild, ONE commit. No re-reads; every `edit` matched on the first attempt because each anchor was freshly read in the same pass.
- SPEED: the reads were batched per feature (2-3 parallel calls each); the pre-rebuild app kill was mandatory and real (the app was running with six processes); the new guard case was written, run, and proven non-vacuous in one turn.
- RECORDED-LEARNINGS EFFECTIVENESS: the image-report rule caught THREE screenshot reports (13:05, 12:40, and the mid-session 14:18) before they could be touched; the re-read-before-final-commit rule caught 14:18 itself; the CRLF rules-file lesson steered the rules/mods edits to node scripts instead of multi-line `edit` calls.

**COULD HAVE BEEN OPTIMIZED (fix these):**
- COST: two failed script attempts cost ~3 requests — (a) a PowerShell here-string died with "missing the terminator" because the closing `"@` was NOT on its own line; (b) the first status-flip node script called `process.exit(1)` on the one already-flipped report and therefore NEVER ran `writeFileSync` — the flips PRINTED but no bytes hit the disk (the file was untouched until the corrected run). Fix: the write-before-abort rule below.
- SPEED: the notes-file anchor was double-encoded mojibake; one failed character-exact `edit` there was avoidable by using the encoding-agnostic node-script insert ("first \`- **\` line" anchor) from the start.
- RECORDED-LEARNINGS EFFECTIVENESS: "anchor from a fresh read" + "never shorten a search block" both worked as designed; nothing underdelivered structurally this round.

### 2026-10-26 — THE PASS A + PASS B + MAPPING-REPAIR ROUND (six OPEN reports implemented and flipped to PENDING VERIFICATION; the app-enforced coverage gate; the one-time repair — 51/51 topics complete both directions, idempotent; 28/28 guard checks green; 3 code commits 985315f/7196f9c/41cac71 + 1 rules commit; real cost $0.484641 / 88 steps / 78.1% cache hit, user-supplied) — THE SPEED PRIORITY JOINS THE MANDATE (edits-first, cost-second, speed-third)

**WENT WELL (follow these):** (1) **GUARDS-FIRST, WATCHED RED** — the PASS A guard ran 0/8 on the pre-change source and the PASS B guard 0/7; the guards then caught the AI's OWN fixture bugs before shipping (the single-shape alias helper, the extraction slice scope), which is the system working: a guard that cannot fail proves nothing, and a guard that fails on the FIX is also doing its job. (2) **THE ONE-REQUEST SMOKE before the 21-topic batch** caught the best-fit bail (no empty slides → no anchor) — a full batch would have silently "completed" only half the topics. (3) **`git show HEAD:` BEFORE self-blame** — old-topic-conversion's two red pins (buildConceptTabsBar's `refresh` signature, the ann-dot construction) predated the session; updated as stale pins in the same commit, not "fixed regressions". (4) **PARALLEL EXECUTION** — the 21-topic repair ran in the background (3 workers) while the commits and verification proceeded; builds ran in the background with exe-mtime verification; 19 edits landed in ONE batched turn. (5) **THE FRESH REPORTS READ before the close** caught two mid-session reports (12:39, 12:40) — the standing trap, working.

**COULD HAVE BEEN OPTIMIZED (fix this):** (1) **TWO INLINE-POWERSHELL REFLEXES AFTER THE TRAP EXISTED** — the status flip (`$1Status` mangled by PowerShell, one aborted request) and the 12:45 flip (same mangling again, one more aborted request). The trap ("regex/patch work goes in a temp script file, always") was IN CONTEXT both times; the inline reflex beat the recall. FIX THE HABIT, not the rule: any `node -e` containing `$` goes to a temp script file FIRST. (2) **A CRLF-NAIVE PATCH REGEX** aborted the allowlist patch once (`;\n}` vs `;\r\n}` — a clean abort, nothing written, but one request). Procedural rule added to §0b: new-file patch regexes assume `\r?\n`. (3) **THE SPLICE ATE THE `];` ARRAY CLOSER** sitting between CHECK 8 and CHECK 9 — node --check caught it in the same call, then the re-insertion landed at the WRONG nesting level once more. Two extra steps for a free boundary assert. (4) **THE BEST-FIT FULL-DECK BRANCH WAS NOT IN PASS B** — the data (10 of 21 topics with 0 empty slides) exposed the gap, costing a post-build generator edit + a THIRD rebuild; writing the "whole deck when no empty slides" branch during PASS B would have saved one build tail (~2 min). (5) **THE REPAIR SCRIPT COULD HAVE BEEN DRAFTED DURING THE PASS B BUILD** (it only depends on the committed module) — ~4 minutes of serial time.

**THE MEASURE:** 88 steps; of these, ~5 were avoidable (~6%): the two PowerShell manglings, the CRLF abort, the splice's two-step repair. The discipline that removes them is now procedural in §0b (temp-script-first, CRLF-assumed, boundary-asserted). SPEED (the new third priority): the serial tails were the three build waits (~6 min total, partly overlapped) and the repair wait (well parallelized via the scheduled wakeup); the next lever is drafting the NEXT pass's guard/scripts during a build's tail, and starting the one-time repair immediately after its dependencies commit rather than after the pass's rules work.

**WERE THE RECORDED LEARNINGS EFFECTIVE? (the user's meta-question, asked 2026-10-26):** mixed, and the structure is now adjusted. WORKED: the trigger-table reads changed real designs (the 2026-10-25 review-fix note dictated the patch-in-place action bar; the migration pattern shaped the repair; the benchmark's cost model shaped the repair's mirror-the-app request); guards-first, smoke-first, and git-show-before-blame all fired correctly; the fresh-Reports-read trap caught two mid-session reports. UNDERDELIVERED: **the TOP TRAPS list has grown past its retrieval value** — proof from this very session: the "regex → temp script" trap sat in context and the inline reflex fired twice anyway. Diagnosis of the structure: the traps are DIAGNOSIS-strong (they recognize a failure instantly) but PREVENTION-weak (they do not fire at typing time); PROCEDURAL §0b rules ("never patch a JS file with PowerShell", "new-file patch regexes assume CRLF") are what actually changed behavior this session. ACTIONS TAKEN in this entry: the duplicated migration trap line (the SAME trap twice on ONE physical line — physical proof of decay) is deduped; the new traps are added as compact one-liners; the two prevention rules moved UP into §0b's batch discipline where typing-time decisions happen. Standing instruction: keep TOP TRAPS lean; when a trap's lesson can be phrased as a DO-THIS-PROCEDURALLY rule, put it in §0b, not in the trap list.

### 2026-10-26 — THE OPEN-REPORTS DIAGNOSIS + VISION-BENCHMARK ROUND (all 6 OPEN reports root-caused with evidence; the slide↔concept union audits; the 24-request vision benchmark; 2 feature reports filed; NO app code — implementation handed off as a paste-ready paragraph) — real cost $0.330739 / 57 steps, user-supplied

**WENT WELL (follow these):** (1) **LOG FORENSICS BEFORE THEORIZING** — the exact failing line (05:34:37 "coverage row(s)=0" four minutes AFTER a 05:30:06 store of 21 rows) turned a vague complaint into a provable defect pair (in-memory loss + incomplete generation), and the quiz-log audit surfaced the 21% = 18/85 score and the 6 "Uncategorized" tags without asking the user for anything. (2) **THE BENCHMARK WAS BOUNDED AND MEASURED** — hard cost cap, first-shot reliability as part of the grade, real usage numbers per model, and the decisive SAME-CEILING finding (all 8 producing models missed the exact same concepts: 64%/72% — the decks omit notes content, e.g. the entire Ovarian Cancer group absent from the Pelvic Masses deck) which reframed the whole fix from "better model" to "completion round + best-fit policy + admin notes". (3) **THE USER'S SCOPING WAS HONOURED END TO END** — no app code; the two file appends to mods_to_make.md were backup-anchored-verified; the implementation left as a self-contained paste-ready paragraph. (4) **THE AUDITS REUSED THE APP'S OWN PARSERS** (file-organizer stub + concept-registry), so the numbers (245/1,757 unmapped; 1 empty slide; 0 Uncategorized) are the app's own semantics, not an approximation.

**COULD HAVE BEEN OPTIMIZED (fix this):** (1) **THE BENCHMARK DID NOT READ THE APP'S OPTIONS FIRST.** settings.annotationOptions (reasoning effort HIGH, provider pin streamlake/fp8, maxTokens EMPTY) existed before the first request; I sent a 4000 max_tokens cap with no reasoning field and got 12 empty replies across two full runs. Mirror applyRequestOptions exactly, THEN vary one field at a time. (2) **A POWERSHELL -F FORMAT STRING ATE ${1}** (pre-interpolation) and printed blank prices — one wasted ranking pass; never mix $ interpolation with -f. (3) **A WHOLE 24-REQUEST RUN FAILED ON A FIELD-NAME MISMATCH** (built jobs with `model`, read `job.id`) — node --check cannot see this class; a 10-second one-request smoke call before the batch would have caught it free. (4) **A PLACEHOLDER WAIT PROCESS was spawned to "wait" for the benchmark instead of reading its logs directly** — one wasted call. (5) **THE LEDGER PATH WAS GUESSED** (mst-data\concept-mastery.json; the service reads the userData ROOT via path.join) — grep the service for the data path before guessing. (6) The temp audit script shipped with a variable typo (topic vs t) — one avoidable rerun.

**THE MEASURE (real numbers, user-supplied):** 57 steps · $0.330739 · In 4,946,117 / Cache R 11,213,120 (69.4% hit) / Out 31,473 / Reason 92,860. Avoidable: ~4-6 of 57 steps (~8%) — two benchmark runs killed by the options mismatch + the field-name bug, one ranking re-run, one placeholder wait, one wrong data-path guess. The dominant cost was legitimate: three evidence rounds (log forensics + tracker-doc audits + the live benchmark, $0.0595 of the total inside the $0.30 cap) held to batched reads (one message per layer).

**THE LESSON (broad enough for the coming Model Benchmark Lab feature):** a replicated app request starts from the app's OWN options object (read the settings + applyRequestOptions first, mirror them, then vary one field); smoke-call one cheap request before any multi-model batch; and a benchmark's grade must separate MODEL quality from CONTENT ceilings (every model missed the same concepts — the deck-vs-notes gap), or the ranking lies.

### 2026-10-26 — THE LEDGER-SYNC ROUND (the quiz-path seed-call bug — nothing had EVER seeded via the quiz path; the one-time additive ledger sync; the zero-uncategorized rule; the least-recently-tested quiz order; the TRACKING-offer miss the user called out) — real cost $0.516541 / 114 steps, user-supplied

**WENT WELL (follow these):** (1) **THE GUARD TESTS WERE WRITTEN FIRST AND PROVEN TO FAIL.** All five new checks (the seed-call shape, the checklist-only seeding, the least-recently-tested group order, the zero-uncategorized selection, the syncTopic idempotency) failed against the pre-change code and went green after — non-vacuity by construction, before a single app line changed. (2) **THE FINAL SELECTION VERIFICATION RAN THE REAL MODULE, NOT A SIMULATION.** A hand-copied simulation of the selection logic had drifted from the real code (it still used the old nextTest sort), which produced a confidently-wrong "all ANY / no last-tested" reading; the fix was a driver that calls the REAL `selectQuizGroups` against the real synced ledger — the acceptance test (the 10-09 archived topics lead the quiz) then passed with ground truth. (3) **THE SYNC WAS ONE IDEMPOTENT SCRIPT** (backed up, additive, never overwrites committed statuses) — its own PASS-2 idempotency check caught the multi-topic group-refresh ping-pong (an entry shared by two topics has two legitimate canonical groups), fixed with a single-topic guard, and the re-run moved 0. (4) **THE LEGACY-DUPLICATE QUESTION WAS ANSWERED WITH DATA, NOT A GUESS.** The 66 duplicate pairs the merge pass surfaced were inspected: they are distinct history generations (old Inactive rows from before notes regenerations vs. the active rows — e.g. `Narcolepsy` Inactive/10-17 vs Needs-Work/10-20), so the merge kept them + reported them rather than auto-deleting real history. (5) **THE CONTRACT REGISTRY + TRIGGER TABLES + NOTES FILE WERE UPDATED IN THE SAME COMMIT** as the code, and the read-before-touch notes were gathered before the first edit.

**COULD HAVE BEEN OPTIMIZED (fix this):** (1) **THE TRACKING-REPORT OFFER WAS OMITTED — the user called it out.** The round implemented a NEW feature (the ledger sync + the quiz-selection overhaul) and closed with the harness offer + the numbers ask but NO §0a.7(2) tracking offer. The close of a new-feature task is now a THREE-PART block (tracking offer + harness offer + numbers ask — §0a.7, tightened 2026-10-26). (2) **THE PRE-COMMIT REPORTS CHECK READ THE WRONG END OF `mods_to_make.md`.** Reports are newest-first at the TOP; the check grepped the bottom (`-Last 5`), so a report filed at 04:51 predating the commit ("Unable to View Slides for Concepts After Archive Quiz") was missed. A pre-commit reports check must read the TOP. (3) **THE HAND-COPIED SIMULATION DRIFTED** (see above) — the real-module driver should have been the first verification tool, not a fix after the sim produced a confusing reading. (4) ~6-8 total avoidable requests.

**THE MEASURE (real numbers, user-supplied):** 114 steps · $0.516541 · In 2,673,799 / Cache R 36,540,160 (93.2% hit) / Out 58,784 / Reason 203,991. The dominant cost was the legitimate migration + selection round, held to ONE build and ONE code commit (+ this rules-and-lessons commit). The avoidable estimate (~6-8 requests) is under 7% of the steps; the two process errors (the missing tracking offer, the wrong-end reports check) cost no tokens but cost the user a correction round — the §0a.7 three-part close and the newest-first reports-check lesson are now in the rules.

**THE LESSON (broad enough to tighten §0a.7):** a new-feature task's close ALWAYS presents three parts together — the §0a.7 tracking-report offer, the §5 harness-run offer, and the §0c token/price ask — one block, never one without the others. And a pre-commit check of `mods_to_make.md` reads the TOP of the `## Reports` section (newest-first), never the bottom.

### 2026-10-25 — THE OPEN-REPORTS BATCH (reports 15:16 / 15:13 / 15:10 / 14:56 / 09:49; the image-report rule; the TRACKING tier; the all-artifacts-finished sweep gate; the pre-pass detect-and-continue; the morphing annotation circle) — real cost $0.327382 / 157 steps, user-supplied

**WENT WELL (follow these):** (1) **THE "OPEN REPORTS ONLY" SCOPE + THE PLAN GATE KEPT THE BATCH SIZED.** The user opened the session with "Open reports only" — a scoped trigger that selected the OPEN reports and deferred the PENDING VERIFICATION ones — and the findings+plan gate surfaced the readability design BEFORE implementation, so the big report (15:10) got its approach locked first (glass + glyph halo, not luminance sampling). (2) **THE DELAY BUG WAS PINNED BY LOG + CODE, NOT GUESSED.** Report 15:13 ("3 second delay") was traced to the pre-pass settle loop's break condition — `if (now > 0 && now === __prevPending) break` NEVER breaks on 0 pending rows, so the loop burned the full 20×250ms = 5s AFTER the library rendered. One read of the loop showed the exact mechanism; the user's directive ("wait for it to render, but continue the instant it detects") produced a tighter fix than my first proposal. (3) **THE STRAY-ARTIFACT BUG GOT AN ATOMIC-CONSUMPTION FIX** — download only a topic whose WHOLE missing set is present as finished rows, never one part as it arrives; the gate is provable from source and the non-vacuous check (patterns absent from HEAD) was run the same session. (4) **THE IMAGE-REPORT RULE WAS BOTH WRITTEN AND HONOURED** — the two screenshot reports (15:10, 14:56) were flagged as image-specified, then processed because the user gave a per-conversation override ("continue with all reports, even with screenshots"); the rule §0a.7 now makes the deferral automatic for text-only sessions. (5) **THE TRACKING TIER + BEHAVIOUR RULES WERE SHIPPED WITH THE FEATURE** — `Status: TRACKING` is parsed, rendered blue, never promotable from a log check, and the "offer to track a new feature" duty is written into the rules in the same commit as the panel that displays it.

**COULD HAVE BEEN OPTIMIZED (fix this):** (1) **THE IMAGE-READ ATTEMPT COST TWO CALLS WITH ZERO YIELD.** This model cannot read images; the two screenshot reads returned useless content. The image-report rule now prevents that for future text-only sessions, but the cheapest version of "I cannot see it" should be tested once, not twice. (2) **THE GUARD-REGEX FIRST DRAFT WAS TOO STRICT TWICE** — `const chosen` vs `let chosen`, and `class="report-priority-bubble"` vs the real `"report-priority-bubble prio-low"` string (with a colour class inside the quotes) — two guard runs failed on MY regex before the code, costing two quick re-runs. The regex should be written to the ACTUAL markup (the colour class sits inside the same quoted attribute), which is what the second draft did. (3) **SMALL DELAY: THE PLACEHOLDER DEFERRAL ENTRY IN THE LESSONS FILE** — the §0c-deferral placeholder I wrote during implementation had to be replaced by the real entry now; that's the designed flow (the retrospective needs the numbers), but the replacement edit was still one extra pass. (4) ~4-6 total avoidable requests (the two image reads, the two overly-strict guard re-runs, one redundant status-flip verification).

**THE MEASURE (real numbers, user-supplied):** 157 steps · $0.327382 · In 5,214,577 / Cache R 49,127,936 (90.4% hit) / Out 60,483 / Reason 135,882. The cost model validated against the ledger convention: input + cache-read + (output+reasoning at the completion rate) — the cache-domination (90.4%) is exactly why the pre-pass fast path matters (fewer dead seconds = fewer page interactions = fewer tokens). The avoidable estimate (~4-6 requests) is under 4% of the step count; the dominant cost was the legitimate full-batch implementation, which the layer-batching held to one build/commit (+ the rules-and-lessons update in the same session).

### 2026-10-25 — THE REVIEW-FIX + GROUP-QUALIFIED-KEYS + FOUR-OPEN-REPORTS ROUND (the user's two live bug reports; the qualified `Group::Concept` identity; the boot-time migration that blocked startup ~16s; the user's directive: "you were supposed to do it here, not build it into the app"; real cost $1.659989 / 172 steps — the user supplied the numbers)

**WENT WELL (follow these):** (1) **THE USER'S LIVE REPORTS WERE DIAGNOSED WITH HARD EVIDENCE, NOT ASSUMED** — the "button didn't flip" was proven by reading the input handler (it set `dirty` but nothing re-rendered the bar) and the "0/4 on resume" by reading the saved session file (text-only feedback, no `feedbackRaw`) + the log (the resume at 07:57:11 was on the PRE-fix build) — and the deeper find: the scorecard was ALWAYS fed the TEXT form (`aided.feedback`), never the raw JSON, so even live sessions showed a fabricated ~0/N. (2) **THE QUALIFIED-KEY DESIGN WAS LOCKED WITH THE USER FIRST** — the plan gate surfaced the design fork (AI emits `ParentGroup::Concept` vs app guessing) and the user's instinct (AI emits; app validates + falls back) was adopted as the PRIMARY, which is simpler AND matches the briefing's intended path. (3) **THE LEDGER SEED BUG WAS CAUGHT BY A LOGIC TEST** — the flat `groupFor` map collapsed duplicate children (the last group silently won, LAM's "Mechanism of Action" was never seeded); a 30-second node test on the real registry exposed it before the round shipped. (4) **THE ONE-TIME MIGRATION WAS EVENTUALLY RUN AS A SCRIPT** (see below) and its idempotency was PROVEN twice (0 moved on the re-run; the 505 leftovers diagnosed as non-canonical sub-fact bullet names — genuinely unresolvable, never guessed).

**COULD HAVE BEEN OPTIMIZED (fix this):** (1) **THE FLAT-KEY MIGRATION WAS BUILT INTO THE APP'S BOOT PATH** — the runtime should never contain a one-time data migration. The first boot ran it synchronously (526 rows migrated, 505 left); the SECOND boot re-checked all 505 leftovers, each a full `readTopicMaterial` (tracker-doc walk + parse), and BLOCKED STARTUP ~16.6 SECONDS (log 09:32:35.460 → migration done 09:32:53.430) before the window appeared. The user caught it ("it took forever") and gave the directive: "you were supposed to do it here, not build it into the app." The fix: a standalone script (`scripts/migrate-flat-ledger-keys.js`) run ONCE here against the real ledger (backed up, idempotent), and ALL migration logic removed from the app. (2) **THE SCORECARD/VERIFY PIPELINE HAD A SPLIT SOURCE** — the derive used `feedbackRaw` (fixed 12:45) but the DISPLAY used `aided.feedback` (the text) — the 12:45 round fixed one side of the display/derive pipeline and not the other; both now render from the raw JSON. (3) **THE GUARD'S CONST EXTRACTOR WAS A ONE-LINER** — the new multi-line const arrows (splitQualifiedName) broke it at the first internal `;`; it needed brace-awareness (fixed in the guard itself).

**THE MEASURE (real numbers, user-supplied):** 172 steps · $1.659989 · In 2,978,215 / Cache R 54,979,584 (94.9% hit) / Out 63,292 / Reason 133,994. The dominant waste was the BOOT-MIGRATION DESIGN — ~16 seconds of the USER'S time every start + a corrective round, caused by treating a one-time migration as a feature. In-request waste was low (~2-3 avoidable requests: the guard-extractor re-run and one redundant re-read), because the layer-batching held.

**THE LESSON (broad enough to tighten §0b):** a ONE-TIME data migration is a SCRIPT you run IN the session, never boot/runtime code. If it is a migration, it is not a feature — write `scripts/…`, run it once against the real data with a backup, prove idempotency, and ship ZERO migration logic in the app. A migration in the boot path is a per-start tax on the user, and re-running it re-pays the tax for rows that can never resolve.

### 2026-10-25 — THE REVIEW-DERIVE CRASH + SCORECARD-TRUTH + MERGED-BUTTON ROUND (the "previewResolved is not defined" scope bug that blocked every Mark-as-Complete; the session-save gap that would have made RESUME derive from empty data; the app-computed scorecard; the one state-driven action button; the excluded-vs-constraints instruction fix v4.19; ~1 avoidable request — the failed edit on the 19:05 report addendum whose anchor skipped the report body)

**WENT WELL (follow these):** (1) **THE LOG + THE SESSION FILE + THE TRACKER DOC PROVED THE WHOLE PICTURE** — two derive attempts logged "threw (previewResolved is not defined)" after previewing 23 rows; the saved session (aided-review-sessions.json) still held the feedback phase; the tracker doc showed no commit (nextReviewDate unchanged). (2) **THE GUARD SUITE WAS TRIAGED, NOT BLINDLY TRUSTED** — reports-2026-10-21 + concept-mastery went ALL_PASS after the v4.19 pin bump; the fb-card-controls/feedback-cards failures were PROVEN pre-existing stale pins at HEAD (git show HEAD proved `buildFeedbackCard(item, kind, overrides, topic)` was already 4-arg and the version was already v4.18), so they were not this round's regression. (3) **THE DERIVE MATH WAS EXTRACTED ONCE** — `appScoreFromFeedback` (renderer) is now the single source of truth for the score the page shows, the derive payload, and the form, so the display can never disagree with the commit. (4) **THE AI-ONLY FIX RESPECTED THE USER'S SCOPE** — the constraint issue got ONLY the instruction change (v4.19), no app-side guard, exactly as the user directed. (5) **THE RECOMPUTE WAS VERIFIED QUESTION-BY-QUESTION** against the notes, the 19 answers, the AI's two feedback responses and the 6 card-X overrides — the 19/22 (86%) the app computed was arithmetically right and the mapping was accurate on all 19 questions.

**COULD HAVE BEEN OPTIMIZED (fix this):** (1) **THE RESUME DATA GAP WAS FOUND LATE** — the saved session object never persisted `feedbackRaw` (the raw feedback JSON that carries `mapped`) or `cardOverrides`, and `resumeAidedSession` set `feedbackRaw = ''`; without the fix, the rebuild would have let the user resume Contraception and derive from EMPTY data (zero concept rows). The session save/restore round-trip should have been audited THE MOMENT the derive was introduced on 2026-10-24 — a "what survives a save → resume → derive" walk is cheap. (2) **ONE EDIT ANCHOR FAILED WITH A SKIPPED-BODY REASON** — the addendum edit for the 19:05 report anchored on a short heading line and the oldString's implied span skipped the report body, so the first attempt failed with "oldString not found"; re-reading the exact region and re-anchoring fixed it (the §0b "never shorten an anchor" lesson, on a markdown file). (3) **THE MULTI-REQUEST EXPLORATION AT THE START** (grep for the log path, the reports, the v4.18 pins) could have been one batched message; each independent probe cost a round trip. THE MEASURE: ~3-4 avoidable requests out of the whole session — the biggest single waste was the missing save/restore audit at derive-introduction time (which cost nothing THIS session but was a latent bug that would have eaten a whole next session).

**THE LESSON (broad enough to tighten §0b):** a feature whose data must SURVIVE a save → app-restart → resume round-trip must be audited for that round-trip in the same commit the feature ships — a session object that omits a field the resume path reads (feedbackRaw) is a silent empty-data regression that only appears AFTER a rebuild, exactly like the 2026-10-03 dangling-reference class. Rule to keep: when a feature adds a field to a payload that the RESUME path derives from, the save and restore sites are edited in the SAME commit, and the guard asserts BOTH sides (persist + restore) — never just the save.

### 2026-10-25 — THE CHEAPEST-MODEL BATCHING ROUND (price check + config read + config edit could be 2 turns instead of 3; ~1 avoidable turn)
### 2026-10-23 — THE PASTE FIRST-LINE CASE-SENSITIVITY ROUND (the "Generate Lecture" that opened GNB and then did nothing; ~12 requests, one code commit + one rules commit)

**WENT WELL (follow these):** (1) **THE LOG TOLD THE WHOLE STORY IN ONE WINDOW** — the regenerate flow's `TOPIC_MISMATCH` at 18:42:16 (expected "Osteopathic Considerations in Renal", found "osteopathic considerations in renal") with its repeat at 17:36, and the app continuing to work normally afterwards (the Antipsychotic review opened minutes later) — so the "freeze" was the GNB window, not the app. (2) **THE GUARD-FIRST DISCIPLINE PROVED NON-VACUOUS** — the new pin FAILED against the pre-change source with BOTH needles (the case-insensitive comparison absent AND the old case-sensitive one present) and PASSED after the fix; the other 13 checks in the file stayed green. (3) **THE FIX ALIGNED THE ONE OUT-OF-STEP COMPARISON** — the main-process `ensureNotesStartWithTopic` normalizer was already case-insensitive and contract #89's source-deletion is exact-but-case-insensitive; the page-side paste guard was the ONLY case-sensitive check in the whole notes→GNB chain, so it fired on a topic whose notes began with the name in a different case. (4) **THE BUILD + ARTIFACT-MTIME CHECK + SINGLE COMMIT** finished the task in one pass.

**COULD HAVE BEEN OPTIMIZED (do not repeat):** (1) **THE FIRST HEADER-EDIT FAILED ON THE LONG @description oldString** (an em-dash/encoding nuance on line 5) — the existing "anchor on ONE short unique line" rule was available and I still led with a full-line match; the retry with a short unique tail anchor cost 1 request. (2) **THE DURABLE FINDING: TWO CODE PATHS THAT VALIDATE THE SAME INVARIANT MUST USE THE SAME COMPARISON.** The normalizer said "the first line matches the topic name" (case-insensitively) and returned the notes UNCHANGED; the page guard then said "no match" (case-sensitively) and aborted. A case-sensitive guard placed after a case-insensitive normalizer is a silent trap that only fires on real data — and the char counts in the log looked identical, so nothing else flagged it.

**THE MEASURE:** ~1 request avoidable (the header-edit retry — the "anchor on ONE short unique line" rule already covered it); everything else was one guard-first round, one edit batch, one guard-green run, one rebuild + mtime check, one commit. The case-sensitivity-agreement finding is new and is added to the TOP TRAPS list.

**TOKEN TRACKER:** this conversation's real input/cache/output totals were not visible in this session — the ledger was left UNTOUCHED (the §0c rule); supply the numbers and they will be added as a real entry.

### 2026-10-23 — THE REVIEW-PRE-PASS ROUND (the recording re-run + the sweep-only Review→Proceed click-through)

**WENT WELL (follow these):** (1) **The user asked to re-run the recording tool directly and it worked smoothly** — the recorder's own prep discipline (close the app, free the port, self-check before launching) meant the second run captured the flow WITH the generation starting (the first run had ended on the Gemini usage-limit page). (2) **The plan gate was honoured**: the user's 'sweep only' decision on the job-vs-sweep fork was captured BEFORE the first edit, and the implementation matched it exactly. (3) **The non-vacuous proof ran against the pre-change source from git** (4/5 checks fail there) — the guard is real evidence, not a wish. (4) **One temp-script doc patch** (CRLF-safe insert-after with an exactly-once anchor assertion) updated all three rules files in a single request.

**COULD HAVE BEEN OPTIMIZED (do not repeat):** (1) **The first `edit` on the CRLF contracts-notes file failed on the multi-line anchor** — the multi-line CRLF lesson (§0d TOP TRAPS) was already in the rules and I still led with a multi-line `edit` instead of going straight to the temp-script pattern. Cost: 1 wasted request. (2) **The screenshots from the recording could not be read by this model (no image input)** — the element HTML in recording.md plus the user's live confirmation covered the evidence, so nothing was blocked, but the read attempt itself cost a request; when image input is unavailable, say so up front and rely on the recording's per-action HTML.

**THE MEASURE:** ~2 requests were avoidable (the failed multi-line edit + the image reads); the discipline that eliminates them: (a) CRLF rules files are ALWAYS patched via temp scripts with exactly-once anchors, never via multi-line `edit`; (b) when a model cannot read images, state it in the first response and use the recording's element HTML as the evidence source.

**TOKEN TRACKER:** this conversation's real input/cache/output totals were not visible in this session — the ledger was left UNTOUCHED (the §0c rule); supply the numbers and they will be added as a real entry.

### 2026-10-23 — THE TOKEN-LEDGER PLACEHOLDER FAILURE (a 0,0,0 triplet was written to scripts/token-usage.jsonl as this conversation's usage — a CRITICAL failure the user called out: the ledger prices the cheapest-model check, and a zero/estimate entry corrupts the average and defeats its entire purpose)

**WENT WELL (follow these):** nothing — this was a pure failure. The §0c mandate already said "NEVER write a placeholder, zero, or estimated triplet”, and it was violated anyway because the conversation's real totals were not visible in the session and a placeholder was written instead of leaving the ledger untouched.

**COULD HAVE BEEN OPTIMIZED (do not repeat):** (1) **WHEN THE REAL TOTALS ARE NOT VISIBLE, THE LEDGER IS LEFT UNTOUCHED, PERIOD.** The rule says record the missing numbers in the retrospective so the user can supply them — it does NOT say write anything to the ledger. A placeholder is worse than no entry: it is a REAL wrong number in the dataset that prices the model check. (2) **THE RETROSPECTIVE MUST NAME THE MISSING NUMBERS EXPLICITLY** ("input/cache/output totals were not visible in this session; supply them and they will be added as a real entry"), never a 0,0,0 stand-in. (3) **A USER-SUPPLIED CORRECTION IS WRITTEN AS A REAL ENTRY**, never as an estimate of the earlier placeholder.

**THE MEASURE:** 1 request to write the bad entry + 1 to remove it — both avoidable; the discipline that eliminates them: the ledger is a DO-NOT-TOUCH-UNLESS-REAL file, and "I don't have the numbers" means "I write nothing and say so", not "I'll put something in".

### 2026-10-23 — THE ASAR-VERIFICATION SPIRAL (the rebuild was already proven fresh two ways; the waste was ~6-8 requests trying to grep inside app.asar to "confirm" the renderer changes — and the extraction tool's path quirks made the check itself lie)

**WENT WELL (follow these):** nothing about the asar spelunking — but the two PROOFS that made it unnecessary were correct and cheap: (1) the exe's mtime (fresh, one minute before the check), and (2) the asar's CONTENTS already showed the new instruction files (v4.14 / v1.4) — those strings ONLY exist in a build made from the current sources, so the asar was provably fresh.

**COULD HAVE BEEN OPTIMIZED (do not repeat):** (1) **AN ASAR IS PACKED FROM THE LIVE SOURCES ON EVERY `npm run dist` — THE BUILD ALREADY PROVED ITSELF.** Verifying the asar's renderer.js after a successful dist is re-verifying the build step the build just ran. The mtime + the fresh instruction files inside the same asar were conclusive; the renderer.js re-extraction added nothing. (2) **@electron/asar's extractFile LIED ABOUT THE MISSING FILE** — `listPackage` returns `\renderer\js\renderer.js` (leading backslash) and `extractFile` rejects it with "was not found in this archive" even though the file is there; the check script's key normalization fought the tool's real format for 6+ rounds. (3) **A TOOL THAT CANNOT READ THE ARTIFACT IS NOT EVIDENCE THE ARTIFACT IS BAD** — the first extract attempt returned "repairJsonMissingClosers: false" because the normalization returned a DIFFERENT file; reading "false" as "the build is stale" would have triggered a needless rebuild chase.

**THE MEASURE:** ~6-8 of the requests avoidable; the discipline that eliminates them: after `npm run dist` succeeds AND the exe mtime is fresh, verification is OVER — the packaged asar is regenerated from the sources on every build, so "does the asar contain my change" is answered by "the build succeeded from the current sources", not by prying the asar open. Only when the mtime is STALE is the asar worth opening.

### 2026-10-23 — THE GNB WS-DROP RECOVERY ROUND (the 4 notes jobs whose AI Studio extraction succeeded but whose notes never reached NotebookLM; ~30 requests, one code commit + one docs commit)

**WENT WELL (follow these):** (1) **THE LOG DIAGNOSED THE WHOLE CHAIN IN THREE READS** — the "WebSocket is not open: readyState 3 (CLOSED)" paste crash at 920391/921462, the `wsDroppedAt=… (source=chrome, reason="client.on(disconnect) fired")` line naming WHICH client died and WHEN (08:07:48), and the AI Studio side's PHASE 14 reconnect succeeding 18s later while the GNB client stayed dead — the job trace was complete before the first edit. (2) **THE STALE-BUILD QUESTION WAS SETTLED BEFORE ANY CHANGE** — the dist asar (10-22 11:22) was the SAME build that pasted notes successfully at 15:15 on 10-22 (log 895219/895240), so this was NOT a recent-modification regression and reverting the 10-21/10-22 commits would not have fixed it; the honest finding (a long-standing GNB-side recovery gap, documented as far back as 2026-10-04's "both jobs failed because the USER closed Chrome") was presented to the user with the evidence instead of a fabricated revert target. (3) **THE FIX REUSED THE EXISTING MACHINERY** — `openGnbTab()` (reuse-or-open), `runGnbPrepAtStart()`, `getWsDroppedAt()`/`markWsDropped()`/`isWsClosedError()` all already existed; the new `ensureGnbClientAlive()` is a health-check + one bounded reconnect, NOT a new recovery subsystem. (4) **THE GUARD CASE IS NON-VACUOUS AND PROVEN** — `scripts/test/cases/gnb-ws-reconnect.js` (4 checks) FAILS 4/4 against `git show HEAD:electron/services/chrome-ai-studio.js` and PASSES 4/4 against the fixed source.

**COULD HAVE BEEN OPTIMIZED (do not repeat):** (1) **ONE REGEX IN THE SAME FUNCTION WAS MISSED ON THE FIRST PASS** — the PHASE 14 reconnect's /json/list `targets.find` regex was fixed to `notebook(?:lm)?\.google\.com`, and a grep proved the *patching* `else if` branch one line below used the SAME stale `notebooklm\.google\.com` — a reconnect that finds the tab but then fails to PATCH `gnbClient` would be a silent no-op. Rule: after fixing a stale selector/regex, grep the WHOLE enclosing function for sibling copies before closing the edit. (2) **A DISCONNECT TRACKER WAS MISSING ON THE REUSE PATH** — `openGnbTab`'s reuse branch attached a fresh CDP client but never wired `client.on('disconnect')`, so a drop on a reused client was invisible to `getWsDroppedAt` and the liveness probe had to cover it. Rule: every CDP client a module creates needs the disconnect tracker at creation, not just the ones created by the main tab-opener.

**THE MEASURE:** ~2 of ~30 requests avoidable (the sibling-regex re-grep + the disconnect-tracker gap were found by code reading, not by a test run — a function-level grep for sibling copies of a fixed pattern is nearly free); one rebuild + one commit at the end.

### 2026-10-23 — THE POST-FIX VERIFICATION SPIRAL (the GNB WS-drop fix was correct and verified; the waste was AFTER it — ~8-10 avoidable requests re-auditing documentation provenance that could not change the outcome)

**WENT WELL (follow these):** the diagnosis (3 batched reads), the fix (6 edits in ONE batch), the guard case (written, then PROVEN non-vacuous — 4/4 FAIL on the pre-fix source, 4/4 PASS on the fixed source), one regression run, one rebuild + artifact mtime check, one commit staging ONLY my files. That was the whole task and it was done efficiently. The spiral did NOT touch the fix — it never modified a byte of the verified code.

**COULD HAVE BEEN OPTIMIZED (do not repeat):** THE PROVENANCE RABBIT HOLE. After the code was fixed, tested, rebuilt and committed, I noticed the session's loaded rules contained GNB WS-drop entries that `git diff HEAD` attributed to me while `git show HEAD` showed none — and instead of noting it once and moving on, I ran ~8-10 rounds of entry counts, HEAD greps, region reads and diff reads trying to attribute who wrote documentation PROSE. TWO compounding traps: (1) **A QUESTION THAT CANNOT CHANGE THE OUTCOME IS NOT A GATE** — the fix, the test and the build were already verified; the author of a rule line could change none of them, so every round in the spiral answered a question that did not matter; (2) **CLEARED TOOL RESULTS TEMPTED RE-GATHERING** — "[Old tool result content cleared]" between turns made me re-run audits I had already run instead of trusting my recorded conclusions.

**THE MEASURE:** ~8 of ~10 avoidable requests, all after the fix was verified; the discipline that eliminates them: verification ENDS at (fix syntax-checked + guard non-vacuous + regression suite green + build artifact fresh) — anything after that must first answer "can this change what I ship?" and a settled area is never re-audited just because an earlier tool result was cleared.

### 2026-10-23 — THE TOKEN-LEDGER + REGRESSION-FIREWALL ROUND (the cheapest-model check is now priced with REAL tracked token mixes from scripts/token-tracker.js, and the read-before-touch gate is a named, checkable deliverable; ~1 request, one rules commit)

**WENT WELL (follow these):** (1) **THE LEDGER IS SEEDED WITH THIS CONVERSATION'S REAL NUMBERS** (898k in / 10.8M cache / 19.7k out), and `cheapest-model.ps1` prices one SIMULATED REQUEST with the running averages — no more guessed ratios. (2) **THE CLEAR IS GUARDED TWICE** — the script refuses `--clear` without `--confirm`, and the rules forbid the AI from clearing on its own initiative; only the user's explicit words authorize a wipe. (3) **THE REGRESSION FIREWALL IS A NAMED DELIVERABLE, NOT A HABIT** — Tier 1.5 requires the AI to name the read-before-touch notes in the tier transparency, and `scripts/read-before-touch.ps1` turns the search into one command. (4) **THE LIVE RUN PROVED THE MATH** — the top endpoint's ~$0.0578/request reproduced exactly from the per-1M prices × the ledger mix.

**COULD HAVE BEEN OPTIMIZED (do not repeat):** (1) **THE `turn_usage` TABLE EXISTED BUT WAS EMPTY** — Kilo's session DBs have a `turn_usage` schema, but no populated rows were readable for the live session; the seed came from the user's reported totals. RULE: when a feature depends on harness usage data, verify a POPULATED row exists before promising automatic capture; the tracker's `--add` is the reliable path, the DB read is the future path. (2) **CMD-ISMS IN POWERSHELL** — `2>nul` is a cmd redirect, not PowerShell (`2>$null`); `head` does not exist (`Select-Object -First`); `$pid` is a READ-ONLY built-in (never assign it). All three cost a failed command or two. RULE: PowerShell scripts use PowerShell syntax; probing scripts go in a temp FILE (the inline `-c` quoting is mangled by the shell), and a one-shot probe is one request — a wrong guess at its syntax is an avoidable second. (3) **THE INLINE PROBES SHOULD HAVE BEEN TEMP SCRIPTS FROM THE START** — the quoted `python -c` and `powershell -Command` both mangled; the rule already existed ("inline node -e regex is mangled"). RULE: any inline interpreter probe with quoting goes straight to a temp file, never the command line.

**THE MEASURE:** ~4 of ~12 requests avoidable (the three PowerShell/cmd syntax failures + the inline-probe mangling); temp-file scripts and PowerShell-native syntax eliminate them.

### 2026-10-23 — THE CHEAPEST-MODEL-ON-REQUEST ROUND (the price check is now user-triggered only; the §0b cost & quality confirmation stays mandatory; ~2 requests, one rules commit)

**WENT WELL (follow these):** (1) **THE USER DICTATED THE BEHAVIOUR AND THE RULES FOLLOWED VERBATIM** — "find the cheapest model" / "cheapest model" triggers the check; otherwise the AI proceeds with the conversation's actual request normally; the cost & quality confirmation is never skipped. (2) **THE REMOVED OBLIGATION WAS GREPPED ACROSS THE WHOLE RULES SET** — the "first response must name the model" rule lived in THREE places (the §0b STOP paragraph, the TOP TRAPS list, and the model-routing §3.1) and all three were re-pointed in the same pass.

**COULD HAVE BEEN OPTIMIZED (do not repeat):** (1) **NONE THIS ROUND** — the change was one planned pass over two rule files, with a line-ending check first (the behaviour + lessons files are CRLF; single-line anchors avoided the CR trap).

**THE MEASURE:** ~0 of ~2 requests avoidable; the whole change was one batch + one commit.

---

### 2026-10-22 — THE REPORTS ROUND (the 7 OPEN reports + 5 live reports; OCR, alias matching, canonical coverage; ~65 requests, 5 builds, 5 commits)

**WENT WELL (follow these):** (1) **THE TIME-SENSITIVE REPORTS WERE FIXED FIRST, ONE BUILD EACH** — the combined-feedback render, the combined Show Slide, and the combined tracking panel each got its own build + commit before the next report was touched, so the user could test the urgent ones immediately. (2) **THE OCR WAS PROVEN ON THE ACTUAL DECK BEFORE THE FEATURE WAS BUILT** — PyMuPDF read 0 characters from the Uterine PDF, Tesseract read "Depot Lupron" on page 19; the design followed the evidence, not a guess. (3) **THE COMBINED FEEDBACK BUG WAS A SHARED TOKEN, NOT A RENDERING BUG** — `renderFeedbackStructured` increments one global token, so every concurrent block but the last bailed; awaiting each block fixed it. (4) **THE BATCHED PATCHES + ONE SYNTAX CHECK PER LAYER** caught nothing broken, and the build/commit checkpoints kept the urgent fixes isolated. (5) **THE CONTRACT/ARCHITECTURE/LESSONS UPDATES WERE DONE AS A SEPARATE DOCS COMMIT** after the code landed (the honest repair for the registry update that should have been in the code commit).

**COULD HAVE BEEN OPTIMIZED (do not repeat):** (1) **THE FIRST RESPONSE SKIPPED THE MODEL/COST GATE** — the user caught it; the rule already existed. It cost two requests and the user's trust. (2) **THE REPORTS FILE WAS NOT RE-READ AFTER EACH BUILD** — the user filed three reports, then two more, while I worked; the rule says re-read right before the final commit, and I only saw them when the user said so. RULE: after every build/commit in a reports round, re-read the TOP of `mods_to_make.md` before starting the next fix. (3) **THE FIRST OCR WORKER OUTPUT WAS PARSED FROM THE WHOLE STDOUT** — PyMuPDF's deprecation warning sat before the JSON and broke the parse; one extra test. RULE: a worker's stdout may carry a warning; parse from the first `{` and import `pymupdf`, not `fitz`. (4) **THE FIRST DEPOT-SEARCH PLAN WAS A NOTES FALLBACK** — the user corrected it; the real cause was an image-only PDF. RULE: before designing a fallback, check whether the source has any text at all (PyMuPDF text length) — a fallback for a source that cannot work is wasted design. (5) **THE COMBINED TRACKING PANEL WAS A CUSTOM WRAPPER** — the user asked for the SAME panel; the wrapper's missing flex/overflow is what hid Save. RULE: reuse the single-review panel + form, and make the wrapper the scroll container.

**THE MEASURE:** ~9 of ~65 requests avoidable (the missed gate, the late report re-reads, the OCR parse retry, the wrong depot design, the custom tracking wrapper); the rules above eliminate them. The urgent fixes each shipped in one build + one commit.

---

### 2026-10-22 — THE SCHOOL-PORTAL BROWSE ROUND (browse D2L and Panopto inside the app; ~30 requests, one feature + one guard + one build)

**WENT WELL (follow these):** (1) **THE PLAN WENT IN THE CHAT AND THE THREE REAL FORKS WERE ASKED IN ONE ROUND** — the user answered all three (one shared list; close the browser at launch; one recording covering both page types) and the implementation had no ambiguity left. (2) **THE USER CAUGHT THE OVER-BUILDING, AND THE USER WAS RIGHT.** I had planned a RECORDING of the D2L page — and the recording would have told me the page's markup, which the app never needs, because the app never looks for anything. The decisive fact ("does clicking a D2L Download fire Electron's download event?") is answerable ONLY live, in the app, because the recorder drives REAL CHROME and the app's window is Electron's own Chromium. The recording was deleted; the flow file, the launcher and the .cmd went with it. (3) **THE GUARD WAS PROVEN AGAINST THE PRE-CHANGE SOURCE** — the same case was run against `git show HEAD:` copies of the five files: 7 of 7 checks FAILED there and named the missing piece. It then caught **TWO REAL DEFECTS IN MY OWN CODE**: the file-name rule (a link's own text has no extension, so my "no extension = machine-made" test rejected the human name and kept "d2lFile_12345.pdf"), and one of my own assertions that pinned a STRING property (the name has no dots) instead of the property that matters (the file lands inside the staging folder). (4) **ONE BATCHED PASS PER LAYER** — the whole feature went in as one batch of edits per layer, one syntax check over all five files, one guard run, one build, one commit. (5) **THE NUL BYTE WAS CAUGHT BY GIT SAYING "Bin"** — one look at `git diff --stat` showed a source file counted as binary, and the byte scan found the literal NUL inside a regex character class.

**COULD HAVE BEEN OPTIMIZED (do not repeat):** (1) **THE RECORDING TOOL WAS THE WRONG INSTRUMENT, AND THE REQUEST ALREADY SAID SO.** The user's message said the app must not drive the browsing. I read that as "the app's automATION must not drive it" and built a recording to learn the page. RULE: **list the facts the feature needs, and write down WHO can answer each one.** A fact only the live app can answer is never a recording's job; a fact the app never needs (because it never looks for it) is never worth a recording. (2) **A `let` DECLARED BELOW ITS FIRST ASSIGNMENT IS A BOOT CRASH, AND `node --check` CANNOT SEE IT.** `browseStagingSvc` was assigned at line 749 and declared at line 1600 — a temporal-dead-zone ReferenceError on the very first boot, invisible to the syntax check. RULE: every module-level `let` that a boot-time assignment touches is declared NEXT TO THE OTHER SERVICE VARIABLES, above the assignment; and after a big edit, re-read the DECLARATION ORDER, not just the syntax. (3) **A PARALLEL SESSION'S `git add -A` CAN SWEEP UP YOUR WORK.** Another session (the tutor chat) was working in the SAME workspace and committed with `git add -A` while I was editing — my whole feature went into ITS commit, under its message. Nothing was lost, but the history is now confusing and the commit message does not describe the code. RULE: before committing, run `git status` AND `git log --since=10.minutes --oneline`; if another session touched the tree, do NOT blind-commit — check whether your files are already committed, and SAY SO PLAINLY in the summary. (4) **A GUARD THAT ASSERTS A PROXY FAILS ON CORRECT CODE.** The "a file name can never escape the folder" check asserted the name contains no "..", which is a STRING property; the real property is that the joined path stays inside the folder ("....evil.pdf" is an odd name, not an escape). RULE: assert the property that matters; a proxy assertion produces a false failure and trains you to patch correct code. (5) **A LITERAL CONTROL CHARACTER IN A REGEX CHARACTER CLASS MAKES GIT CALL THE FILE BINARY.** `[<>:"/\\|?*<NUL>-<0x1f>]` looked fine on screen and cost a "Bin" entry in every diff. RULE: write control-character classes as escapes (`[\u0000-\u001f]`) and check `git diff --stat` for "Bin" after writing a new source file.

**THE MEASURE:** ~5 of ~30 requests avoidable (the recording detour — the biggest one; the TDZ crash; the parallel-session commit surprise; the proxy assertion; the NUL byte); the five rules above eliminate them. The feature itself cost ONE guard run, ONE build and ONE commit.

---

### 2026-10-20 — THE RULES SHRINK ROUND (the always-loaded context: 200k → 95k tokens per request) + the model STOP gate + the plan gate

**WENT WELL (follow these):** (1) **THE DRY RUN CAME FIRST.** `scripts/_split-rules-history.js` printed the resulting sizes before a single byte was written (801,663 B → 356,450 B for the three files). (2) **THE APP'S OWN SPEC ANCHOR WAS CAPTURED BEFORE AND AFTER** — `getSpecAnchor()` returned ok=true, group 6, 12 behaviours, title intact, both times. The registry is read by the app at RUNTIME; a split that broke it would have broken the app, and the check is the app's own function, not a grep. (3) **THE GUARD CAUGHT TWO REAL DEFECTS IN THE SPLIT ITSELF** (the behaviour file's per-note index lines were never emitted; the index gist kept the heading marker) — because the guard is a BIJECTION (every moved block has exactly one index line and vice versa), not a smoke test. (4) **THE COST MEASUREMENT WAS MEASURED, NOT ESTIMATED**: the always-loaded set was 801,663 bytes and the eight images read that session were measured by their real dimensions.

**COULD HAVE BEEN OPTIMIZED (do not repeat):** (1) **THE MIGRATION SCRIPT WAS NOT IDEMPOTENT.** It MOVES the dated blocks out of the always-loaded file into the appendices — so a second `--apply` run would have found no dated blocks left and written EMPTY appendices, destroying 450 KB of history in one command. RULE: a migration that moves content either refuses to re-run (assert the source still holds the blocks; refuse if the destination already exists) or is idempotent by construction. (2) **THE GUARD WAS WRITTEN AFTER THE CHANGE, SO IT WAS NEVER SEEN TO FAIL.** A guard written after the fact cannot prove it can fail — the red state is the evidence. RULE: write the guard FIRST, run it against the PRE-change state (it must fail), then make the change, then run it again (it must pass). (3) **EVERY REFERENCE TO THE MOVED CONTENT MUST BE RE-POINTED, AND THE CHECK IS A GREP.** The retrospective mandate, the closing paragraph, the §0d heading and the architecture file's §21 all pointed at content that had just moved; two of them were found only after the split. (4) **THE TOKEN-COST PROBE TOOK EIGHT COMMANDS TO CONCLUDE "the exact counters are not readable".** The FIRST probe should have been the extension's own global state (the `kilocode.kilo-code` key — where the per-model CALL COUNT lives); the VS Code `state.vscdb` keys were a detour. RULE: probe the KNOWN storage location first, then widen.

**THE MEASURE:** ~4 of ~55 requests avoidable (the non-idempotent script, the guard written too late, the two late reference re-points, the storage probe detour); the four rules above eliminate them.

---

### 2026-10-20 — THE REPORTS BATCH (the Aided review's slide view = Stage 1's anatomy + the "wrong slides" fix; ~40 requests, one code commit + one rules commit)
**WENT WELL (follow these):** (1) **THE REPORT WITHOUT A SCREENSHOT WAS DIAGNOSED FROM THE APP LOG IN THREE LINES** — `Aided Review: Loaded slide deck "<path>"` vs `Concept tabs: Opened/activated the tab for "X" (N slides, topic "Y")` proved the tab's TOPIC was right and the DECK was stale; a temp node script printed the matching lines with their numbers, which is the only way to read a log that spans days. (2) **THE FIX REUSED STAGE 1'S STRUCTURE INSTEAD OF DESIGNING A PARALLEL ONE** — the right panel became a transparent host holding [the plain column][the glass][the plain column] with the gallery as its own panel below, the SAME `renderAnnotationsPanel` helper, the SAME `alignAnnotationPass`, the SAME "largest fit in BOTH dimensions" math; the old per-slide-row layout was DELETED (with its guard pins rewritten, never patched around). (3) **THE VISUAL CHANGE WAS VERIFIED AGAINST THE PACKAGED APP** — `node scripts/test/capture-annotations.js` on the fresh build produced a screenshot that shows the big slide in the glass, the cards in the plain columns, the pointer lines and the gallery below; the tool's stale selectors were updated in the same commit and the second run came back with zero "STILL WRONG" lines. (4) **THE OWNER-ID FIX WAS PROVEN NON-VACUOUSLY** — the new guard case asserts that NO raw `aided.topic =` assignment bypasses the single choke point, counted over the whole file (it caught the assignment inside the helper itself on the first run). 195 app-free checks ALL_PASS.
**COULD BE OPTIMIZED (do not repeat):** (1) **THE FIRST LOG WINDOW WAS WRITTEN BACKWARDS** (`769900..722300` — from > to) and returned nothing, because the log's line numbers are NOT monotonic in TIME (the file spans days; the same clock time appears on several days). RULE: every log window is written in ASCENDING line order, and the timestamps are sanity-checked against the report's time before the evidence is believed. (2) **THE CAPTURE TOOL'S PROBES WERE STALE AND REPORTED A LAYOUT THAT WAS ACTUALLY CORRECT** ("the Aided annotations overview has 0 cards", "slide canvases: 0") — the screenshot showed the cards and the slides. RULE: **a layout change updates the CAPTURE tool's selectors in the SAME commit** — the capture's REPORT is what the next session reads, and a stale probe turns a PASS into a mystery. (3) **THE APP-FREE RUNNER WAS ASKED FOR APP-DRIVER CASES** (aided-review, unaided-review, weakness-review, home-layout, page-agent) and produced five blocks of "Cannot read properties of undefined" noise. RULE: the app-free list contains ONLY the app-free cases; the app-dependent ones are the harness's job (and the harness is never auto-run). (4) **THE `edit` OLD-STRING WAS RE-TYPED FROM A CONTEXT THAT HAD BEEN CLEARED**, costing one failed apply + one re-read. RULE: when a region was read earlier in the session but its output is no longer in context, RE-READ it before quoting it in an edit (the re-read is the cheap path; a failed apply is not).
**THE MEASURE:** ~4 of ~40 requests avoidable (the backwards log window, the stale capture probes, the app-driver noise, the re-read of a cleared region); the four rules above eliminate them. The coverage chain (the report's "only the slides for THAT concept" half) is a DATA task with its own budget (3 sheet reads per topic + the authoring) and did NOT fit beside the code work — it continues as its own chain, one topic at a time.


---

### 2026-10-20 — The Roo→Kilo rules conversion (the model/provider routing round; one commit 880f04e)


**WENT WELL (follow these):** (1) The state claim was VALIDATED FIRST — `electron/services/file-organizer.js:53` reads `.roo/rules/03-mst-contracts.md` at RUNTIME (the spec anchor), so the rules files CANNOT be moved; Kilo loads the SAME files through its `instructions` array (one source of truth, zero drift) instead of a converted copy. (2) The conversion was SURGICAL: 12 exact-match replacements in a temp script, each asserting exactly ONE match (a silent no-op is impossible), the app's own `getSpecAnchor()` re-verified afterwards (`ok=true`, group 6, 12 behaviors, title intact). (3) Normative text was converted to Kilo tool names; the §0d HISTORY entries were left verbatim (they describe what Roo did at the time) and the header carries the Roo→Kilo map. (4) The price helper was RUN before it went into the rules — the first version had a real bug (below).
**COULD BE OPTIMIZED (do not repeat):** (1) THE PRICE HELPER'S FIRST VERSION PRODUCED 13 MB OF OUTPUT — OpenRouter returns pricing as STRINGS, and `"0.00000001208" * 1e6` is PowerShell STRING REPETITION (a 15-million-character line), not multiplication. RULE: cast every OpenRouter price with `[double]` BEFORE any arithmetic. (2) A MULTI-LINE `edit` FAILS ON A CRLF FILE unless the search text carries the CR — these rule files are CRLF, so the multi-line edits went through a temp script instead of the editor (the repo's own temp-script pattern).
**THE MEASURE:** ~2 of ~20 requests avoidable (the string-repetition price bug + the CRLF edit mismatch); the `[double]`-cast rule and the temp-script pattern for CRLF files eliminate them.


---

### 2026-10-19 — COVERAGE BATCH 2 (the next 5 topics' child-level coverage fences; ~$0.50, ~45 requests, one commit eada655 + this rules commit)
**WENT WELL (follow these):** (1) The briefing's 482 premise was RE-VALIDATED FIRST and the drift found BEFORE any work — the count was 483 because a NEW unconverted topic had appeared; the backup was refreshed before editing. (2) Canonical names + current fence rows for all 5 topics were dumped in ONE temp-script run against the app's own parser, and the full dump was WRITTEN TO A FILE so the truncated terminal output could be re-read without re-running. (3) All 30 contact sheets were read 2 PER REQUEST (15 reads for 105 slides) — the exact batch-1 budget. (4) The one-shot applied ALL 133 names in ONE run with ZERO warnings (the exact-name discipline made validation a no-op), and the idempotent second run (+5 fix-up names after the first sweep check) was free. (5) State-drift re-check after the apply caught TWO MORE new topics growing live mid-batch — recorded honestly in the registry + plan rather than chased.
**COULD BE OPTIMIZED (do not repeat):** (1) `mods_to_make.md` is TRACKED in git, NOT gitignored (§0a's "gitignored by default" claim is stale; `git check-ignore` returns nothing and earlier commits already include it) — `git add -A` silently commits the user's app-written Reports with every batch commit. RULE: after every `git add -A`, check `git show --stat` BEFORE pushing; if the user's scratch file rode along with USER-authored content (e.g. a Report they filed via the app), it may stand as a private-repo backup, but never commit AI-visible-only churn there and never edit the file to make it clean. (2) The registry addendum's SEARCH block anchored on a giant one-line note and FAILED (24% match) — the §0b anchor rule again; re-anchor on the short unique H1 line instead. (3) The batch-2 ADD map omitted 5 names that later turned out to have obvious slide homes (Benign Renal Tumors; Urothelial "...of the Renal Pelvis" variant; the two "ultimate goal..." G1 children; "Reflex evaluation assesses side-to-side symmetry.") — costing one fix-up round; author the fence rows against the group-child list of EACH topic BEFORE the sheets are read.
**THE MEASURE:** ~3 of ~45 requests avoidable (the giant-anchor retry + the fix-up round); the stat-check-before-push rule and pre-sheet child-list authoring eliminate them.


---

### 2026-10-19 — COVERAGE BATCH 1 (the first 5 topics' slide-coverage fences re-authored at the `### child` level; ~$0.60, ~50 requests, one code commit 85a1265 + this rules commit)
**WENT WELL (follow these):** (1) The briefing's state claims were RE-VALIDATED FIRST (the §0d stale-briefing rule): the 605-unmapped premise + the 32/32 conversion state were both confirmed by one batched command pair before any work. (2) The tracker's backup + the full worklist extraction + the sheet inventory ran in TWO batched commands. (3) Contact sheets were read 2 PER REQUEST (8 slide frames — inside the stated "ONE SHEET PER REQUEST or ~8 frames" budget), halving the image reads for 30 sheets. (4) The one-shot applied ALL 190 names in ONE run with ZERO warnings — the exact-name discipline (dumping `allConceptNames` per topic BEFORE authoring) made validation a no-op instead of a fix loop. (5) The idempotent second run (+5 missed names) made the fix-up free.
**COULD BE OPTIMIZED (do not repeat):** (1) An inline `node -e` regex containing `^` was SILENTLY MANGLED by cmd.exe (the caret is cmd's escape character and is REMOVED) — the probe reported "### headings: 0" for a file full of them. RULE (extends the temp-script rule): NEVER pass a regex through an inline `node -e` on cmd.exe; regex work goes in a temp script file, always. (2) A naive `^## ` topic-boundary parser is WRONG in the nested notes format (`## group` headings live INSIDE each topic) — 3 wasted probes before switching to the app's own parser (`factory.readTrackerTopicsForRenderer` + `parseConceptGroups`). RULE: in this tracker, topic/section parsing ALWAYS goes through file-organizer's parser, never regex sectioning. (3) The `Object.entries` string keys vs a numeric Map cost one FATAL + one failed apply_diff: a string row key silently reads as "missing row" and must be `Number()`-converted before `Map.get` (now recorded in the registry addendum). (4) One apply_diff carried a malformed trailing `=======` separator and failed the whole file — the §0b complete-line discipline again.
**THE MEASURE:** ~6 of ~50 requests were avoidable (the caret-mangled probe ×1, the naive-parser probes ×3, the Map-key round ×2); the three rules above eliminate them.


---

### 2026-10-19 — The stale-briefing continuation (the "DATA BATCH 1" subtask: nothing to convert; ~$0.08, ~10 requests, one plan+rules commit)
**WENT WELL (follow these):** (1) The briefing's state claim was VALIDATED against Tier-0 + a one-command audit BEFORE any authoring or applying — the "26 FLAT topics remaining" premise was disproven by three independent committed sources (the contract #103 registry note: "1019 `###` headings at HEAD"; `scripts/_verify-conversion-full.js` 32/32 ALL PASS; the git conversion chain 307be9d→fbdd172→aac5fa7→abae8c5). ZERO writes touched the tracker; the only work shipped was the state-correction record (plan file + this lesson). (2) The guard suite (69/70; the one fail = the documented 605-unmapped coverage worklist signal) and the AI_Studio_Notes_Algorithm v2.1 nested-mandate check closed the remaining verification in one batched pass.
**COULD BE OPTIMIZED (do not repeat):** (1) THE BRIEFING WAS THE AVOIDABLE ARTIFACT — its premise was never true at its cited commit, and ~7 of ~10 requests went to disproving it. RULE: a continuation subtask briefing's STATE CLAIMS must be re-validated against the Tier-0 contract registry + a one-command audit BEFORE any planning or writing; when a briefing and the registry disagree, the registry/code/data win (staleness policy §11). Subtask generators: re-run the audit immediately before writing the handoff. (2) A RECORDED lesson was REPEATED: `| head -30` inside a cmd.exe chain died ("'head' is not recognized") — Windows command chains must use `findstr` or read_file, never Unix coreutils.
**THE MEASURE:** the state validation itself was unavoidable given the false premise; the wasted cost lives in the briefing, not the verification — and the re-validation rule above makes a false handoff catchable in ONE request next time.


---

### 2026-10-18 — The Reports batch subtask (the two OPEN reports: Stage-1 layout restructure + concept-tab scroll; ~$0.40, ~45 requests, one rebuild+commit)
**WENT WELL (follow these):** (1) ONE batched read pass (5 parallel range reads) covered the whole Stage-1 surface before any edit; the design was locked before implementation. (2) ONE multi-block apply_diff per file (index.html ×1, main.css ×6 blocks, renderer.js ×8 blocks) + ONE grep-verification pass (a temp script asserting every marker) caught all landed blocks in one run. (3) The stale annotations.js check was REWRITTEN to the new contract (columns-outside), never patched around — the 2026-10-17 lesson applied on first contact. (4) The 605-unmapped coverage-sweep failure was diagnosed as PRE-EXISTING committed data state before being left honestly failing (git status empty + 1019 `###` headings at HEAD) — not treated as a regression, not patched around.
**COULD BE OPTIMIZED (do not repeat):** (1) The post-edit verifier's multi-line needles were written with `\n` against CRLF files — 3 false failures in the first verify run. RULE: a NEW verifier normalizes `read().replace(/\r\n/g, '\n')` before ANY needle is written (the 2026-10-04 CRLF lesson applied proactively, not reactively). (2) The old-topic-conversion check-9 insertion dropped ONE closer (`    },`) from the replaced structural tail — a malformed-tail syntax error caught only by the editor's problem report. RULE: when a SEARCH block is a structural tail (`    },\n  },\n];`), count the closers and reproduce every one in the REPLACE. (3) Two wrong expectations cost a rerun: `#stage1-area {` is a SUBSTRING of `body.mst-note-open #stage1-area {` (count with a `\n` anchor), and the kept `slide-gallery-thumb` builder line is present in old AND new code (check what the needle matches before asserting absence). (4) `head` is a Unix utility — used it in a cmd.exe chain and burned a run (a repeat of the recorded lesson).
**THE MEASURE:** ~5 of ~45 requests avoidable (the LF needles + the brace drop + the two wrong expectations + the head detour); the four rules above eliminate them.


---

### 2026-10-18 — SUBTASK 17 (the report batch + the full no-loss re-verification; ~$0.65, ~30 requests, no tracker edits)
**WENT WELL (follow these):** (1) The report was diagnosed CODE-FIRST against the screenshot: the never-appearing "Add Input" textbox was a REAL logic bug found by reading the click handler — `hideFbCardMenu()` NULLS `fbCardMenuOnAdd` BEFORE the `typeof` check reads it, so the callback never ran (the previous fix round had patched a different, non-existent race). Capture the callback FIRST, then hide. (2) All 5 report fixes went in ONE batched apply_diff per file with content anchors (no line hints), and after the "partial apply" warning a code-shaped grep proved every block landed — no wasted re-read. (3) When extending existing verifiers, the second draft STOLE the proven pattern: my first naive `## ` splitter produced 574 false "topics" (concept-group headings live INSIDE the notes fences); the fence-state-aware rewrite passed 32/32 in one run. (4) The six srs byte-diffs were diagnosed key-level BEFORE judging: all six are the user's own post-backup review sessions (identity fields name/meta intact) — expected-diff documented, not patched around.
**COULD BE OPTIMIZED (do not repeat):** (1) I wrote the full-sweep verifier's section splitter BEFORE reading how the passing `_verify-notes-conversion.js` parses sections — one failed run + rewrite. RULE: when extending an existing verifier, reuse its proven extraction code FIRST. (2) `parseConceptGroups` returns `{format, groups, mismatch}` — I assumed an array in the same script and burned the same run. RULE: check an existing caller's usage of a function's return shape before calling it blind. (3) A `node -e` one-liner died on cmd.exe quoting (~1 request); the tiny temp-script pattern (`scripts/_tmp-*.js`, deleted after) is now the standard for multi-needle greps.
**THE MEASURE:** ~3 of ~30 requests avoidable (the naive-splitter draft + the blind return-shape + the quoting detour); the three rules above eliminate them.


---

### 2026-10-18 — The old-topic conversion part 4 (SUBTASK 16 closing pass: guard case + non-vacuous proof + docs + rebuild; cost ~$0.62, ~35 requests, one commit 0dfd244)
**WENT WELL (follow these):** (1) The stale-check diagnosis was RUN-FIRST, not read-first — `node scripts/_run-source-cases.js` on the five renderer-touching cases named the ONE stale check (`annotations.js` check 22) in a single command. (2) One base probe (`git show 511ecd2^` + work-tree comparison in one node -e) locked the inverse pins AND the CSS needles before any authoring. (3) The non-vacuous proof itself CAUGHT two wrong pins (two renderer helpers predate the subtask's base — they came from the 2026-10-17 contract #144 round) before they could ship as false "new needle" claims; re-scoped, then 36/36 hold. (4) Build hygiene: kill → verify dead (the FIRST kill left two stragglers; the re-kill + ALL_DEAD check ran before the build), artifact mtime verified (never the exit code), one commit + push.
**COULD BE OPTIMIZED (do not repeat):** (1) A 6-block apply_diff with explicit `:start_line:` hints landed only its first blocks — inserting content in an earlier block shifts every later block's line numbers. When a batch carries BOTH insertions and later anchored blocks, drop the `:start_line:` hints (the SEARCH content is the anchor) or re-search between batches. (2) **A partial-apply grep must use a needle that appears ONLY in the replacement CODE, never in prose/comments** — my "did block 3 land?" grep searched `Test Group`, which also matched the header comment the SAME batch had inserted, so I wrongly concluded the notes fix had landed and burned a full diagnose cycle on a phantom. (3) The FIRST probe of the read path used an OBJECT srs while the guard fixture used a STRING — the real lesson: `writeTopicSection` takes the srs as an OBJECT (`{ ...srs }` — spreading a JSON string silently writes a per-character map; no error, just a corrupted fence). A fixture must pass arguments in the CALLER'S real shape, discovered from the function's first lines, not assumed.
**THE MEASURE:** ~8 of ~35 requests were avoidable (the phantom-landed grep + the string-srs detour + the no-op apply). The code-shaped-grep rule and the drop-the-line-hints rule eliminate them.


---

### 2026-10-18 — The old-topic conversion part 3 (final 9 topics: Epilepsy → Gyn Infections; data-only; ~$0.55, ~50 requests, one commit aac5fa7)
**WENT WELL (follow these):** (1) The checklist-variant grep ran at READ time, BEFORE authoring (the subtask-2 lesson) — it confirmed only the known OsteoPsych two-line variant and no new surprises. (2) ONE verify script carried BOTH modes (`--authored` pre-flight vs the post-splice tracker check), so pre-flight and final verification shared identical logic. (3) The pre-flight caught 69 dropped parent/framing lines + broken indentation across 6 of 9 topics BEFORE the splice — the exact failure class that would otherwise have shipped silent content loss. (4) The fixers asserted each needle's occurrence count (a silent no-op is impossible), and one combined command ran apply → all three verifiers (26/26 topics PASS).
**COULD BE OPTIMIZED (do not repeat):** (1) The first authoring pass dropped parent/header lines and stripped original leading indentation in 6 of 9 files (69 lost lines, 3 fix rounds). **THE RULE: indentation IS content for a nothing-lost comparison** — when moving old bullet lines into per-group sections, copy them with their original leading whitespace untouched, and never drop a parent header line when splitting its children across groups (the parent goes under the framing group). (2) A fixer needle without leading-space context matched INSIDE an already-indented line and over-indented it to 6 spaces — a replacement needle must always carry enough leading whitespace to anchor uniquely. (3) The pre-flight dumped only 5 lost lines per topic, costing one extra re-run — dump the full list on the first run.
**THE MEASURE:** ~4 of ~50 requests were avoidable (two of the three fix rounds + one truncated re-dump); the indent-as-content rule and full-dump-on-first-run eliminate them.


---

### 2026-10-18 — The "Now" section batch (5 reported issues; log-first diagnosis + instructions-only fixes; cost ~$0.52, ~55 requests)
**WENT WELL (follow these):** (1) **The log-first diagnosis nailed every issue with hard evidence** — the Estrogen ops JSON proved the AI honored the X'd concepts PER-CONCEPT (Q4 + Q7 re-graded `correct`) but returned `set_performance: "Needs Work"` (11+2=13/15 should be Good); the Gyn Infections two feedbacks proved the Regenerate "worse score" was a DENOMINATOR change (12/21 → 13/25), not ignored corrections; the Menopause TOPIC_MISMATCH line pointed straight at the orphan first line, and the tracker + extraction logs confirmed the notes were fine except the leading relegation note (which the Low Yield section already carried — so deleting it lost nothing). (2) **The user's decisions were settled in ONE consolidating question** (instructions-only + keep the 15/25/35 floor + a ±20% ceiling). (3) One v4.8 pin-bump one-shot (mirroring `_bump-v47-pins.js`) covered 8 guard cases; 123 checks ALL_PASS; the non-vacuous proof + `node --check` were batched into two commands. (4) **A design discovery that became the fix:** `cardInputBox` was never assigned (the `if (!cardInputBox)` guard could never block), so the Add Input failure was the CLICK path (no click handler + the 150ms hover-close), not the box — clicking to open + a `mousedown` cancel fixed it.
**COULD BE OPTIMIZED (do not repeat; each became a §0b rule):** (1) A partial apply_diff reported "unable to apply all diff parts" and I re-read — but all 4 blocks HAD landed (the failure was a no-op SEARCH/REPLACE block). The lesson: after a "partial apply" message, VERIFY BY GREP (which needles landed?) before a full re-read — a no-op block makes the tool complain while everything is fine. (2) The notes-first-line guard needed THREE call sites (extraction before the hash, `regenerateAiLecture` for the resume route which hands the persisted record's RAW notes, and `onAiStudioNotesReady`) because the notes flow through three paths — discovered mid-implementation and fixed in one batched pass; the helper is deliberately duplicated in both services (the same pattern as `notesSha256`). (3) The AI_Studio_Notes_Algorithm v2.0 pin had NO guard case, so the v2.1 bump wasn't caught by any pin — I added the pin in the new check; the next bump of that file should check for an existing pin first.
**THE MEASURE:** ~2 of ~55 requests were avoidable (the renderer re-read after the false "partial apply", and the first broad Gyn/Estrogen log filters that returned noise before the targeted filters). The log-first + one-question + one-bump + batched-verify discipline is what kept it to ~55.


---

### 2026-10-18 — The `completeWrap` dangling-reference incident (the live "Epilepsy generates forever" report — an app bug my own batch introduced, found in the log, fixed the same evening)
**THE INCIDENT:** after I moved "Mark as Complete" + the Send Input caret out of `renderPhaseC` (the 2026-10-17 batch), ONE line at the end of that function still referenced the removed local `completeWrap` (`setAidedHeaderActions(toggleBtn ? [completeWrap, toggleBtn] : [completeWrap])`). Every Request 2 threw "completeWrap is not defined" BEFORE the stream started — the review sat on "Generating" forever with no reasoning and no request — the SAME runtime-reference class as the 2026-10-03 `tSetup` crash. The guard suite passed because its pins asserted the removed CODE was gone, not that NO reference to the removed identifiers survived. `node --check` cannot see a ReferenceError.
**THE FIX + THE PREVENTION (now §0b + a guard pin):** after ANY removal edit, grep the WHOLE enclosing file for EVERY removed identifier and assert its ABSENCE in a guard pin (`fb-card-controls.js` now fails if `completeWrap`/`caretBtn`/`positionSendMenu`/`scheduleSendClose`/`cancelSendClose` appear anywhere). The executable check that would have caught it the second it shipped: treat a removal as a WHOLE-FUNCTION change — read the whole function after the edit, never needle-verify a removal.
**THE COST-TRAP LESSON (the user's own question: "cost efficiency → more errors?"):** the pressure to batch + verify cheaply can make a large REMOVAL the highest-risk edit in the app — a dangling reference ships a broken Review for the user to find. Removals/relocations are the ONE class where the budget rules must yield to an extra whole-function read + the identifier grep, every time. "Cost is second to correctness" means the removal invariants are protected FIRST, not last.
**WENT WELL:** the user's log-first report (no guessing); the §15a routing found it in two filtered queries; the fix was one line + a pin.
**MEASURE:** this was an avoidable regression (one missing post-removal grep); the §0b rule + the guard pin now make it structurally impossible.


---

### 2026-10-17 — The "Now" batch (feedback-card controls + slide-display rework + the per-slide coverage index + the concept-once rule + debug decluttering; cost ~$0.44, ~75 requests, +1407/−293 shipped clean, commit e9eff6f)
**WENT WELL (follow these):**
- ONE consolidating question settled every design fork; one plan file; one pass per layer with single batched applies; ONE verification command ran the proof + 15 cases = 202 checks; one rebuild; one commit+push.
- Re-anchored after every large edit (the file moved 4 times during the batch); the non-vacuous proof (11 new needles ABSENT at `git show HEAD:`, 5 inverse pins PRESENT at HEAD then gone) passed on the first run.
- The user-directed debug decision — keep the functionality, hide the button, and move the ~50-line debug block OUT of the always-sent tutor file into a file injected only on use — was confirmed with evidence before building and is the cheapest real token saving in the app.
**COULD BE OPTIMIZED (do not repeat; each became a §0b rule):**
- Three apply-diff batches failed because SEARCH lines were truncated mid-cell/paragraph (the instructions first attempt, a handbook row, and a giant contract-note paragraph) — ~4 failed applies + retries. FIX ADOPTED (→ §0b): never shorten a SEARCH block; anchor big inserts on one short unique line.
- One diff had a malformed trailing separator (a typo) that rejected a whole file. FIX ADOPTED (→ §0b): the same complete-line discipline.
- Ran `script-runner.js` in the app-free runner — it needs the harness context, so it produced context errors that were NOT regressions. FIX ADOPTED (→ §0b): only true source-level cases belong in the direct-run list.
- The guard-case lazy-extract CAPs (3600/5600) broke against legitimately-grown functions and misreported them "not found". FIX ADOPTED (→ §0b): grow the cap with the function in the same commit.
- A stale-guard incident: `now-batch-3.js`'s send-menu check failed after the removal — correctly rewritten to assert the new reality (creation gone + the action bar present), never patched around.
**THE MEASURE:** ~5 of ~75 requests were avoidable; the four §0b rules adopted above are the discipline that eliminates them.


---

### 2026-10-16 — Concept-based tracking (cost $0.57, ~90 requests, +2073 lines shipped clean)
**WENT WELL (follow these):**
- Locked the design in two clarifying rounds (one consolidating question; one genuinely-open fork waived with recommended defaults) — zero design drift during implementation.
- One `plans/` file + a 5-item consolidated todo; implementation never re-asked a settled question.
- Pass-based implementation with ONE multi-block `apply_diff` per file per layer; verification batched (one command ran 6 cases = 91 checks); one rebuild; one commit+push.
- Read each region once, in parallel; never re-read session-observed content.

**COULD BE OPTIMIZED (do not repeat):**
- **Two multi-block diff batches applied PARTIALLY and it went undetected** — the `concepts:*` IPC handlers and the Settings wiring silently did not land; only a guard-case failure surfaced them. FIX ADOPTED (→ §0b): after every multi-block batch, one grep per file confirming every block landed.
- **Anchored edits to remembered line numbers after large edits moved the file** — three failed blocks needed re-searches. FIX ADOPTED (→ §0b): re-search anchors before the next batch.
- **A chained `taskkill … & npm run dist` returned 0 without building** — the exe mtime caught it. FIX ADOPTED (→ §0b): after any build, verify the artifact's mtime; never trust the exit code alone.
- **The `Learning` state surfaced mid-implementation** instead of in the planning round — cost a tiny instruction tweak. FIX ADOPTED (→ §0b): surface every load-bearing state during planning.
- **The quiz coverage-retry infinite-loop risk was caught during final review, not during the edit.** FIX ADOPTED (→ §0b): control-flow self-review of each new diff (retry loops, async guards) before finalizing.
- Minor: a dead-code variable cleanup and two re-applies for anchor drift — each small, but the batch-verify + re-anchor disciplines absorb them too.


---

### 2026-10-20 — The reports batch + the concept-level slide map (the rules batch, the JSON feedback contract, the 796-row map)
**WENT WELL (follow these):**
- **The plan gate was chat-only.** Nothing was written to `plans/`; the design, the findings and the questions went to the chat, and the user answered in the chat. One `plans/2026-10-20_reports-batch-...md` file was created early in the session and DELETED the same turn (the rules now forbid plan files — §0b, §0e items 6-7, TOP TRAPS).
- **One applier, one validator, one counter.** The slide-map work ran through three small tools: an applier (fence-state aware, merge-only), a canonical-name validator (every name checked against the topic's own `## group` / `### child` set), and a RESIDUAL COUNTER that reported exactly which rows still needed a human read. The counter is the single most valuable tool of the round: it turned "39 topics" into "13 rows to read" and it is what made the round finish at all.
- **One read per contact sheet, written to disk in the same turn.** Every sheet I read was turned into a `slide -> [concept names]` assignment and appended to a durable `assignments.json` BEFORE the next read, so a session compaction could never lose the expensive part. The applier is idempotent (a union), so the tracker was re-applied after every batch.
- **The merge is a UNION, never a replacement.** The auto-derived names were ADDED to the existing rows; the group name always stayed in the row. That is what made the cheap "single child" rule safe.
- **A safety check on the real data.** A script compares the tracker against a pre-work backup and proves that every `srs` / `notes` / `user-notes` fence and every heading is byte-identical — only the `slide-coverage` fence changed. It ran before every write to the real tracker. (It also caught the APP's own tracking write mid-session, which proved the check works.)
- **Non-vacuity proven, not asserted.** `scripts/_verify-concept-slides-nonvacuous.js` runs both guard cases against `git show HEAD:` copies of the pre-change source: all 12 NEW checks fail there, and every pre-existing guard still passes there. "PROOF OK" is printed only when both hold.

**COULD HAVE BEEN OPTIMIZED (do not repeat):**
- **I printed the canonical concept list one topic at a time (~8 wasted requests).** ONE batched call for all topics would have covered it. FIX: print the canonical lists for every topic you are about to author, in ONE call, before reading any sheet.
- **My first residual counter was WRONG and nearly tripled the work.** It counted a row as unfinished when it named a group that has NO `###` children (e.g. "Erectile Disorder") — but such a group IS already the most specific concept the notes offer. The count said 159 rows; the truth was 75. FIX: **a row is only unfinished if it names a group that HAS children** (so a narrower concept exists that the slide might cover).
- **The applier was run on the LIVE tracker before the fence-CREATION path had been proven on a copy.** The first creation run also created a fence for a topic I had not read. FIX: every new code path in an applier runs on a COPY first, and the byte-identical safety check runs before every write to the real tracker.
- **Media attachments compacted the session TWICE.** 4 slides per JPEG and ~20 sheets is enough to blow the context. FIX: read the sheets in SMALL batches and write the derived assignments in the SAME turn, so a read is the only thing at risk.
- **The "single child" auto rule (116 slides, none of them read by me) was only safe because it was ADDITIVE.** A rule that REPLACED the group name with the child would have produced wrong slides for every concept card. FIX: any auto-derived map entry must be additive; the merge is a union, never a replacement.
- **The vision cache was regenerated by the RUNNING APP mid-session** (`annotations.json` changed under me at 19:16 and 19:22, adding two topics' coverage). Every applier run therefore re-reads the cache, and the map is re-applied after each run. FIX: treat the vision cache as LIVE input, not a snapshot.
- Minor: two turns were spent reading a sheet I did not need (the residual list was computed before the "group with no children" rule was applied).

**THE MEASURE:** ~15 of ~120 requests were avoidable — the per-topic canonical dumps, the two mis-targeted sheet reads, and the one live-tracker apply that should have been a copy run first.

### 2026-10-21 — The report status tiers (the three-state workflow + the request-batching correction)
**WENT WELL (follow these):**
- **One script per layer, not one call per file.** The whole app-side change (the status vocabulary in the store, the renderer's tag, the CSS colours, the new guard checks) went in as ONE script that asserted every anchor, and the rules + the contract note + the user's scratch file went in as a SECOND script. 13 edits + 4 rule files + 1 user-file edit = 2 calls, then 1 verification, 1 build, 1 commit + push = 6 messages for the whole round.
- **The proof came before the claim.** All four new checks were re-run against `git show HEAD:` and every one of them FAILED there, so the guards are not vacuous.
- **The user's file was touched ONCE, by ONE script, for ONE line each.** The script flipped exactly the two reports this round fixed, printed the result, and the app's OWN parser then confirmed the final state (2 pending / 3 open / 4 fixed).

**COULD HAVE BEEN OPTIMIZED (do not repeat):**
- **THE MAP ROUND READ ~20 CONTACT SHEETS ONE PER TURN.** The tools exist to be called N times in the SAME message; 2-3 sheets per turn would have saved ~12 round trips at the same context cost. This is now a §0b rule.
- **The canonical concept lists were dumped ONE TOPIC PER TURN** (~8 calls) where ONE call for every topic would have done.
- **The applier ran once per topic** (~12 runs) where every 3-4 topics would have done — it is idempotent and the assignments live in a file, so nothing was at risk.
- **The same residual audit was re-run four times** after the batches that could not have changed it.

**THE MEASURE:** ~20 of the map round's ~56 requests were avoidable. The status round (this one) did 13 edits + 5 files in 6 messages — that is the target shape.

### 2026-10-21 — The GNB artifact-library recording (two lost runs, one tool fix, three defects)
**WENT WELL (follow these):**
- **The rule was written BEFORE the work.** The user's new mandate ("if the recording tool is ever required for a fix, it must always be run and all necessary information gathered before implementing any changes") went into §16.1a before the first line of app code was touched. That is what stopped the fix from being written on a guess.
- **The fact list was written down, with a place in the recording for each fact.** "What does the panel look like while loading?" / "what does it look like when empty?" / "is there a positive marker?" — each one was marked FOUND or MISSING against a named action in `recording.json`. The third run answered all of them.
- **The log was reconstructed rather than guessed at.** Seven sweeps on 10/20 evening were replayed line by line: six read zero rows on a library that provably held six. The clincher was a clean A/B in the same afternoon (0 rows at 15:24:20, 8 rows at 15:24:35 with nothing created or deleted in between) — which proved the scan was racing the library's render, not measuring an empty library.
- **The tool was fixed and PROVEN before the user was asked again.** `selftest-reload.js` was written first and seen to FAIL (5 of 6 — the panel did not come back), then the tool was fixed, then the test passed 6 of 6, and only then did the user run the session a third time.

**COULD HAVE BEEN OPTIMIZED (do not repeat):**
- **THE FIRST FLOW ASKED THE USER TO PRESS F5 MID-RECORDING, AND THE TOOL COULD NOT SURVIVE A RELOAD.** The recording died twice: the reload wiped the in-page recorder, no report was written, and the user had to be asked twice. The AI knew the flow involved a reload (the whole point was a page that loads) and did NOT check that the tool could record one. FIX (now §16.1b): list the hard moments of the flow FIRST; if the tool cannot capture one, fix the tool and prove it with the tool's own test before the user is asked to do anything.
- **THE TOOL'S "IS THE USER FINISHED?" CHECK WAS A LANDMINE.** It asked "is the recorder running?" — and in the window between the page coming back and the recorder restoring itself, the answer was NO, so the tool concluded the user had pressed Done, wiped the panel and killed the session. FIX: the check now refuses to fire on a page that has not restored its session.
- **THE VIDEO WAS BROKEN ON EVERY SINGLE RECORDING AND NOBODY NOTICED.** ffmpeg was killed with SIGINT, which Windows turns into TerminateProcess, so the MP4 never got its index. Two runs produced an unreadable video. FIX: `q` on stdin + wait for the exit; the video is now a real source of evidence (37 s, readable, frame-extracted).
- **THE PANEL WAS DRAWN BEFORE THE PAGE HAD A BODY.** `document.documentElement` exists at document-start but the append threw, so the panel silently vanished even though the session had been restored — the user saw "the panel disappeared" and had no way to know the data was still there. FIX: draw the panel on `DOMContentLoaded`.
- **THE FIRST TWO RUNS WERE SPENT BEFORE THE TOOL WAS EXAMINED AT ALL.** The natural first move after a failed recording is to read the recording's own output — the `WHAT-HAPPENED.txt` says exactly what happened ("Something stopped the recorder before it could write recording.json / recording.md") — that file named the problem in the first minute, and the AI went looking in the app log instead.

**THE MEASURE:** ~10 avoidable requests and TWO avoidable user sessions. The sessions are the expensive part: every minute the user spends repeating a recording is a minute the tool should have been tested. A recording that fails for a reason the tool owns is a bug report for the tool, not a task for the user.


---

### 2026-10-21 — THE REPORTS ROUND (five reports fixed, two found too late, one guard proven non-vacuous)
**WENT WELL (follow these):**
- **The status tiers were honoured honestly:** every report whose fix was implemented went to PENDING VERIFICATION, never to FIXED, and the two reports the user filed at 07:58 and 08:04 stayed OPEN until their fixes actually existed. The report list is now a truthful picture of the work, not a wish list.
- **The fact list came before the code, and every fact was pointed at.** "What does the panel look like while loading?" / "what does it look like when empty?" / "is there a positive marker?" — each was marked FOUND or MISSING against a named action in `recording.json`, and the sweep's fix rests on markers the RECORDING produced, not on a guess.
- **The guard was proven non-vacuous against the pre-change source** (`git show HEAD:` into a temp tree, then the case run with `MST_SOURCE_ROOT`): 12/12 failed on the old source, 13/13 pass on the new. A guard written after the change cannot prove it can fail; this one was made to.
- **The log was the primary evidence and it answered both morning reports on its own**: the sweep's clean A/B (0 rows at 15:24:20, 8 rows at 15:24:35, nothing created or deleted in between) and the "Vision JSON — FULL AI RESPONSE (0 chars)" line that turned "the model returned invalid JSON" into "the model returned NOTHING".
- **One build, one commit per layer.** Three commits, each with a plain-English label, pushed as they landed.

**COULD HAVE BEEN OPTIMIZED (do not repeat):**
- **THE REPORTS SECTION WAS READ ONCE, AT THE START — AND THE USER FILED TWO MORE REPORTS WHILE THE WORK WAS HAPPENING.** They were invisible until after the first commit, and the round was nearly closed claiming "every report is handled". FIX (now a TOP TRAPS line): re-read the `## Reports` section immediately before the final commit and before every status flip — the app writes that file on its own, so the list at the start of the session is not the list at the end.
- **THE CONCEPT→SLIDE RESOLUTION IS NOT LOGGED WITH BOTH SIDES.** Proving the "irrelevant slide" report took three places: the notes' heading structure, the vision's per-slide map, and the authored fence. One log line ("card concept X resolved to slides Y via Z") would have made it a single read. The app logs both sides everywhere else — this path is the exception.
- **THE GUARD'S FIRST RUN FAILED 4 OF 12, AND THREE OF THOSE WERE MY OWN OVER-STRICT ASSERTIONS** (a class name built dynamically, a wording mismatch, a check that looked in the wrong place). The rule is still right — a guard that cannot fail is worthless — but the assertion must target the real invariant, not a literal string that happens to be there.
- **AN INLINE `node -e` WITH ESCAPED QUOTES BROKE ONCE** (the rules already say: regex work goes in a temp script file, always). The temp-script pattern was used for every other patch and cost one wasted message.

**THE MEASURE:** ~8 avoidable requests and one avoidable near-miss (closing the round without seeing two of the user's reports). The near-miss is the expensive one: a report the user filed is a request, and a request that is never read is a request that is never answered.

### 2026-10-21 — THE REPORTS BATCH ROUND 2 (six OPEN reports + seven PENDING VERIFICATION, one batch)

**WENT WELL (follow these):**
- **THE APP'S OWN LOG ANSWERED EVERY OPEN QUESTION BEFORE A LINE OF CODE WAS WRITTEN.** "Which job failed on 10/20 and why" was two log lines (`pasteAndInsert returned 'TOPIC_MISMATCH'`, `the source ... did not finish processing within 90s`); "why did the weakness annotations for Uterine Pathology fail" was one line (`the model replied with text that was not valid JSON`); the missing-buttons bug was found by reading the live render's TARGET (`renderFeedbackLive(aidedLeft`) and then the ordering, without a single guess. Log-first diagnosis is cheaper than any reproduction.
- **ONE SELF-CHECKING SCRIPT PER LAYER, EVERY ANCHOR EXACTLY ONCE.** Three scripts (the feedback panel, the cards, the slides tab + fullscreen + CSS), each aborting before writing if an anchor is not unique. Two anchors DID fail (a duplicated line, a wrong resize handler) and the scripts caught both before any half-apply — the exact failure mode a multi-block edit invites.
- **THE GUARD WAS PROVEN NON-VACUOUS AGAINST THE PRE-CHANGE SOURCE.** `scripts/_verify-reports-2026-10-21b-nonvacuous.js` runs the new case against `git show HEAD:` in a throwaway tree: 9 of the 10 checks FAIL there (the 10th is a regression guard for the resume path, which was already intact). A guard written after the change cannot prove it can fail; this one was made to.
- **A DANGLING-REFERENCE SCAN CAUGHT WHAT `node --check` CANNOT.** Removing the "N marked correct by you" helper left one call site behind — a runtime ReferenceError that no parse check sees. The scan for the removed identifiers ran immediately after the edit batch and found it.
- **THE USER'S LIVE SESSION WAS TREATED AS A REQUIREMENT, NOT A DETAIL.** The Infertility and PMOS review (15 answers saved, stuck in the feedback phase) had to survive the fix: the resume path was checked end to end and pinned by a guard.

**COULD HAVE BEEN OPTIMIZED (do not repeat):**
- **THE REMOVED HELPER HAD THREE CALL SITES AND I REMOVED TWO.** The third (the card's X toggle) survived the batch and would have thrown a ReferenceError on the first click — a runtime failure invisible to every static check. FIX (now a TOP TRAPS line): after a removal batch, grep the WHOLE file for EVERY removed identifier, not just the ones the edit script happened to touch.
- **THE FIRST ANCHOR SCRIPT RUN FAILED TWICE ON MY OWN OVER-SPECIFIC STRINGS** (a duplicated one-line anchor, and the wrong resize handler — there are five `resize` listeners in the renderer). The anchor must be scoped by its surrounding context, and a "grep the anchor first" step is cheaper than a failed run.
- **THE CARD-TAG DESIGN QUESTION (the exact count vs a band) WAS ASKED LATE** — it was knowable from the preloads' shape before the first edit. The rule stands (one consolidating question before the work), but the candidate answers should have been derived from the data model first.
- **THE INITIALLY WRITTEN GUARD CHECKS USED CRLF-SENSITIVE NEEDLES** (two checks failed on a file that was correct) and one needle used a variable name (`ty`) that the implementation did not use. A guard must normalise the file's line endings and target the invariant, not a literal that happens to be there.

**THE MEASURE:** ~6 avoidable requests (two failed anchor runs, one dangling-reference fix, one guard re-run, two doc round-trips). The expensive part was NOT a request but a risk: a leftover ReferenceError on the card's X toggle would have shipped if the dangling-reference scan had not run.

---

### 2026-10-21 — THE REQUEST-COST ROUND (how this conversation spent its requests, and the rules it earned)
**WENT WELL (follow these):**
- **Parallel tool calls were the default.** Most turns carried 2-6 independent calls (a read + a grep + a log search; a patch script + a background-process status), and the two long subagent investigations ran concurrently with my own reads. The "one request per file" waste the rules warn about did not happen.
- **The heavy reading went to a subagent.** The 790k-line log reconstruction and the feedback-card pipeline read were delegated, which kept ~200k tokens of log OUT of this context; the subagent answered with a dense report instead of raw log.

**COULD HAVE BEEN OPTIMIZED (do not repeat):**
- **ELEVEN PATCH SCRIPTS, ELEVEN SEPARATE RUNS.** I created a temp script, then ran it in the NEXT request, then sometimes verified in a THIRD. That is 3 requests per edit layer where 1 does the job. FIX (now a §0b bullet): the here-string writes the script AND runs it AND verifies it in one command.
- **THE ANCHORS WERE LONG BLOCKS, WHICH FORCED read -> write -> run.** The harness clears old tool results, so a long old-text anchor had to be re-read from disk. FIX (now a §0b bullet): anchor on a short unique marker so the script can be written from memory and the "exactly once" assertion still guards it.
- **ONE BLOCKING `Start-Sleep` WAITING FOR THE BUILD.** A whole request spent asleep. FIX (now a §0b bullet): `background_process monitor` returns when the process exits.
- **THE ALWAYS-LOADED RULES GREW WITH THIS ROUND'S OWN ADDITIONS** (§16.1a, §16.1b, the TOP TRAPS lines, the §8.1 clarifications) — roughly 4k tokens added to EVERY future request of every future session. FIX: keep an always-loaded addition to the OPERATIVE rule and push the detail into the off-file notes (the contract notes, the lessons log), where it costs nothing until it is read.
- **THE SUBAGENT REPORTS WERE LONGER THAN THE FACTS REQUIRED.** A subagent answer lands in this context and is re-sent until it is cleared; the brief should demand a fixed shape ("ten lines, a table, no preamble") and the answer should be distilled into a file in the same turn.

**THE MEASURE:** ~22 avoidable requests in a ~57-request round (the script/run/verify chain alone was ~17 of them), plus one avoidable blocking sleep. At this conversation's average context, that is roughly a third of the round's input tokens. The rule it earns: one call per layer, written from memory, verified in the same call.

### 2026-10-21 (evening) - the reports round: the recording gate, the sweep close rule, and the resume in "_archive"
COST: one model pass per layer, one patch script for 6 files, one
verification, one build, one commit. The recording was the gate for the sweep
fix and it paid for itself: one run gave the exact empty-library markup, and
the fix was written from that markup plus the live log instead of from a
guess.

WHAT WENT WELL
  1. The recording was run as a GATE, not as a verification. The flow file
     named the two states the app must tell apart, the user walked it once
     (14 actions, including deleting every artifact to reach the empty
     state), and the report carried the exact markup.
  2. One atomic patch script covered gnb-tab.js, artifact-sweeper.js,
     notes-generator.js, renderer.js, the contract registry and the two
     report status lines. Every anchor was verified BEFORE anything was
     written, so a drifted anchor fails loudly instead of half-applying.
  3. The fix was driven by the USER'S RULE, not by my reading of the log: the
     page closes only on a positive reading (the exact empty library, or a
     settled list with no unseen dot), never on a timer.

WHAT COULD HAVE BEEN OPTIMIZED
  1. I proposed a mechanism ("keep Chrome open while artifacts are being
     generated") from a misreading of the log, and the user corrected it.
     The lesson: when the user says they SAW something, the recording comes
     FIRST and the mechanism second. A proposal built on an unconfirmed
     reading costs a whole round of the user's time to unpick.
  2. I analysed the log tail from before the 17:38-18:06 sweeps and then
     called the "latest sweep" the one I had read. The log tail must be
     re-read AT THE MOMENT the question is asked - the app had run four more
     sweeps in the meantime, and the one the user watched was the best
     evidence in the whole log (it had downloaded the two missing decks).
  3. Three round trips went into the recorder's own plumbing (map the tool,
     read record.js, read the launcher) before the run started. The launcher
     pattern was already known from record-gnb-notes.ps1 and the CLI was
     inferable from the flows folder - the run could have started two calls
     earlier.

THE MEASURE: about 4 avoidable requests. The discipline that removes them:
read the live evidence in the same call that answers the question, and put
the recording in front of any mechanism proposal that depends on a page.

### 2026-10-22 - COMBINE WEAKNESS REVIEWS (the design-before-code round)
COST: the design was settled in the chat (the user answered the four open
questions) before a single line of code was written. One atomic patch script
for 6 files, one verification pass, one build, one commit.

WHAT WENT WELL
  1. The user answered the four design questions BEFORE the code, so the plan
     did not change under the implementation. The two decisions that shaped
     everything - one request per topic, and the requests all at once - were
     the user's, not mine.
  2. The patch script verified EVERY anchor before writing anything, so a
     drifted anchor failed loudly instead of half-applying. Two anchors did
     drift (a CSS comment and an em-dash in a JS comment) and the script
     caught both in one run.
  3. The guard case was proven non-vacuous in the same session: all 6 checks
     FAIL against the pre-fix source and all 6 pass after. The seven
     existing guard cases were re-run and still pass.

WHAT COULD HAVE BEEN OPTIMIZED
  1. The patch script was written with the new code inside TEMPLATE LITERALS,
     and a newline escape inside a template literal is a REAL newline - the
     script wrote a broken string literal into renderer.js and the syntax
     check was the only thing that caught it. The discipline: a patch script
     that injects code with escape sequences must double them, and must be
     verified with a syntax check in the SAME command.
  2. The guard case's first "no cap on the number of topics" check was a
     loose regex - it matched unrelated message truncations elsewhere in the
     file, so the check would have passed for the wrong reason. A guard's
     regex must be specific to the feature it guards.
  3. Five large regions of renderer.js were read before writing anything.
     That was necessary (the review module is 14,900 lines and the feature
     had to fit inside it), but the reads could have been narrowed to the
     four functions that actually had to change.

THE MEASURE: about 3 avoidable requests - the escape-sequence bug and the
loose regex were both mine, and both were caught before the build.

### 2026-10-22 — 2026-10-22 — THE TUTOR CHAT (the first free-form surface over the student's own material)

The chat went from a placeholder page to a working feature in one session:
a glass chat workspace in the legacy overlay's style, its OWN instructions
file (never the spaced-repetition tutor prompt), a read-only cross-exam
search over EVERY tracker document, native tool calling with three local
read-only tools (list_topics / search_notes / read_topic), a cost meter, and
an 11-check guard case.

WHAT WENT WELL
  1. ONE plan in the chat, then ONE patch script with 30 ASSERTED edits
     (every anchor must appear exactly once, and the script validates ALL of
     them BEFORE writing anything). The feature landed in a single pass.
  2. The guard case proves the three promises that matter: the chat never
     calls a tracker writer, it never reads the tutor prompt, and its tool
     set is exactly three local read-only lookups with no URL and no shell.
     It also proves the search WORKS on a real tracker document (a temp
     tree), not just that the function exists.
  3. The other guard cases failed, and instead of guessing, a stash test
     (stash -> run -> pop) proved the failures were PRE-EXISTING at HEAD:
     stale "instructions at v4.9" pins, a case that needs the Electron
     runtime, and three pins for a My Notes refactor. That is the cheapest
     possible proof and it took one command.
  4. The design decisions that mattered were settled in the CHAT before any
     code: the transport, the scope, the read-only rule, the separate
     instructions file, and (after the user said so) NO web access at all.

WHAT COULD HAVE BEEN OPTIMIZED
  1. Four of the thirty anchors failed on the first run: a DUPLICATE anchor
     in openrouter.js (the same two lines exist in chatCompletion and in
     requestOps), a lowercase word in a main.js comment, an INDENTED script
     tag, and a contract row number that was two behind. The abort was
     clean (nothing was written) - that design is the reason this cost two
     rounds instead of a broken build. The lesson: an anchor must be a line
     you have actually READ, and a duplicate two-line block needs a THIRD
     line of context to become unique.
  2. Twice I patched a JavaScript file with a PowerShell string
     replacement, and PowerShell mangled the quoting (`''string''` -> a
     broken JS literal; a double-quoted string did not double the escaping
     the way I assumed). The lesson: never patch a JS file with PowerShell
     string replacement - use the Edit tool or a node script.
  3. The guard's "no shell in the chat" check banned the bare text `exec(`,
     which matched `RegExp.exec(` in the chat's own action parser - a FALSE
     POSITIVE that would have failed a correct file. The lesson: a banned
     pattern must not match ordinary code (the same lesson as the "no cap"
     check in the entry above, and it is now a rule).
  4. The tool design changed twice mid-session (marker protocol -> native
     tool calling; web tools -> no web) and the instructions file was written
     three times (v1.0 -> v1.1 -> v1.2). Each change was cheap BECAUSE the
     tool layer was app-owned, but the lesson is that the BEHAVIOURAL
     decision (what the assistant may reach) is the expensive part of a tool
     design: settle it before writing the schema.

THE MEASURE: about 4 avoidable requests - the two quoting mishaps, the naive
banned-pattern list, and one anchor that a single read would have caught.

### 2026-10-22 - 2026-10-22 - THE CHAT HARNESS ROUND (four kinds of real question against the student's real notes)

WHAT WENT WELL
  1. A LIVE harness case (scripts/test/cases/chat-live.js) that asks the app
     FOUR KINDS of real question against the student's real notes and
     CAPTURES SCREENSHOTS. The screenshots are what found the empty bubble
     under the Thinking button, the unstyled markdown and the chips covering
     the last line of an answer - none of which a source check can see.
  2. THE PROOF that the cross-topic pull works: a concept that lives in EIGHT
     of the student's topics, and the assistant fetched FIVE of them ITSELF
     and named them in the answer.
  3. Every round went through the app-free guard case (11 checks), the live
     case (8 checks) AND the boot case in the same session.

WHAT COULD HAVE BEEN OPTIMIZED
  1. THE FETCHES WERE NOT ENTIRELY AI-CONTROLLED AT FIRST: the app ran its
     own keyword search before every message and attached the matching
     excerpts (a row of arbitrary topics under the composer). The user
     caught it. The lesson: in an agentic UI the APP must never put
     material in front of the model on its own initiative - every passage
     must be the model's own request.
  2. The tool budget REFUSED the model's whole batch of lookups and ended
     the reply with "I stopped here", so the student got NO answer at all.
     The lesson: a budget must bound the LOOKUPS, never the ANSWER - when it
     is spent, ask for a final answer with what you already have.
  3. The guard's fetch-card selector went stale after the redesign
     (.chat-tool-activity -> .agent-activity) and reported "the assistant
     never asked for the material" when it had. The lesson: a renamed class
     is a broken guard - re-read every selector when the DOM changes.
  4. The notes search matched single WORDS, so "medication-induced" found
     every topic that merely said "medication" and missed the topics that
     carry the phrase. The lesson: a search over a user's own material must
     match the PHRASE (quoted text, hyphenated words) as well as the words.
  5. The chat's markdown had NO styles: the app's markdown recipes are
     scoped to .aided-markdown, so a well-structured answer rendered as an
     unformatted wall of text. The lesson: a new surface that renders
     markdown must be given the recipes, or it looks broken.
  6. The live run ended with the app dying silently while a 29 MB slide
     deck was held open at the same time as the app's own annotation
     generator rasterised 21 slide images. The lesson: a surface that opens
     a big file must RELEASE it, and the app's memory ceiling is shared with
     every background job.

THE MEASURE: about 6 avoidable requests - the stale guard selector, a build
started before its edit landed, and three rounds of patch-script anchor fixes.

## 2026-10-24 — THE LEDGER-ASK MANDATE

The user supplied this conversation's real token totals (249.9k in / 4.8M cache / 11.7k out) and mandated: always ask the user at the end of conversations/tasks for the token counts to add to the ledger. Before this, the retrospective said "the totals are not visible — supply them," which worked only when the user happened to notice. The ask is now an explicit part of every completion: when the totals are not visible, the final response asks for them, and the ledger entry is written from what the user supplies.

WHAT WENT WELL: the ledger entry was written from the user's real supplied totals the moment they were provided; the pending-reports verification round closed four reports with hard live evidence.

WHAT COULD HAVE BEEN OPTIMIZED: nothing in this round — the verification was the task; the rule change is the preventive fix for the missing-totals gap.

THE MEASURE: zero avoidable requests this round; the ledger now holds three real conversations.

### 2026-10-24 — THE SHOW-SLIDE FEEDBACK-CARD CRASH ROUND (the "Show Slide for this Concept" click that did nothing; ~35 requests, one code commit + one rules commit)

**THE USER'S QUESTION:** "the latest feedback sessions logs where I tried to open the slides for specific feedback cards. Why didn't it work? Is it because the AI did not provide the exact concept?"

**WHAT THE LOGS PROVED (THREE DISTINCT FAILURES, TWO CAUSES):**
1. **THE CRASH (the LATEST sessions, 10/22 20:46 + 10/23 20:03):** every "Show Slide for this Concept" click threw `ReferenceError: topic is not defined` at renderer.js:5264 (`onShowSlide`). Commit `abb0dd3` (the 10/22 OCR/alias round) changed `openConceptSlideTabFromCard(name)` to `openConceptSlideTabFromCard(name, topic)` inside `buildFeedbackCard(item, kind, overrides)` — but that function has NO `topic` in scope. The click died with an uncaught error; NO tab opened and NO toast appeared. The guard pin in `old-topic-conversion.js` still pinned the pre-OCR `(name)` form, so the guard was RED at HEAD — a stale pin that both hid the regression and would have been blamed as "pre-existing." **A guard pin asserting the OLD form of a changed call site is a silent license to regress the NEW form.**
2. **THE NAME-BRIDGE GAP (earlier sessions):** "Danazol-Induced Hot Flash Etiology" — a sub-fact name, not a canonical heading — failed the conservative name bridge (`resolveConceptToGroup` resolved 4 of 5 in that session; the one that failed is exactly the card the user clicked). The dashboard lesson: the AI's feedback cards DO sometimes carry sub-fact names, and the bridge correctly refuses an ambiguous guess — but the AI instructions (v4.9+) already demand exact canonical headings, so the fix is BOTH instruction tightening AND the bridge, not either alone.
3. **THE GENUINE DATA GAPS:** "Leiomyoma Management" is a real `##` heading, and "Proteinuria and Albuminuria" is a real `###` heading — but the coverage sweep proved 367 concepts across the converted topics resolve to zero slides. Some are canonical headings with no slide authored; the user chose NOT to author mappings in this session (no vision model), so the sweep's `KNOWN_RESIDUAL` allowlist was expanded to the live set — the sweep still FAILS on any NEW unmapped concept.

**WENT WELL:** (1) the git-blame focused the diagnosis in one call — `git log -L` on the crashing line named `abb0dd3` as the exact introducer, so the crash was proven a regression, not the AI's naming. (2) The 10/22 commit's INTENT was right (the combined review needs the per-block OWNING topic; the quiz resolves its own from question tags) — the repair THREADED `topic` through `buildFeedbackCard` + `buildFeedbackSections` instead of reverting, which fixes the single review, the combined review AND the quiz in one pass. (3) The fix's guard pins were written to the THREADED signatures so the pin proves the thread exists, not just that a call does.

**WHAT COULD HAVE BEEN OPTIMIZED:** the `v4.14` version pins lived in EIGHT guard files (cheat-sheet, concept-mastery, feedback-cards, markdown-render, now-batch-3, reports-2026-10-21, reports-2026-10-23, old-topic-conversion reference) — an instruction bump touches every pin in one pass; batching them all in ONE grep + replace pass would have saved a request. The PowerShell `-replace 'v4\.14'` also silently escaped one regex (`/v4.15/` became a wildcard dot) — verify every replaced pattern still matches its intent after a bulk replace.

**THE MEASURE:** ~2 avoidable requests (one extra guard re-run; the regex-escape hunt). The lesson: when a change set includes MANY identical version pins, do them in ONE scripted pass and then assert the count of remaining old-version references is zero.

## 2026-10-24 — THE APP-DERIVED TRACKING + GROUP QUIZ ROUND (reviews derive in-app, /updateSRS retired, archive quiz tests whole concept groups)

The user asked the Archive Review Quiz be made to work properly. Four things were broken or missing, all found with on-machine evidence:
- **THE PRELOAD WAS DEAD**: `preloadArchiveQuiz` built the system prompt WITHOUT running `quizSelectConcepts()` (the fresh-quiz path did), so the REQUIRED-CONCEPTS/GROUPS block was empty, and the AI either refused ("the blocks are missing") or replied with only the first line — the log showed "Packaged 0 required concept(s)" at 05:06 and 11:31, and preloads.json had no `__archive_quiz__` key. Fix: select first, abort loudly on empty.
- **NO WEAKNESS HAD EVER RESOLVED**: log "re-derived the weakness log (7 unresolved, 0 resolved)" — `computeEntryUpdate` never touched the per-aspect `weaknesses` on a correct answer, and `deriveWeaknessLog` only outputs `resolved` when a flag exists that nothing ever set. Fix (user-approved): a CONFIDENT correct resolves every currently-unresolved aspect of the concept; a low-confidence correct resolves nothing; a repeat miss re-opens ONLY the matched aspect. The user chose app-controlled streak (Good +1 / Needs Work 0), app-controlled dates (next review = always tomorrow, null on archive), app-appended session-log.
- **THE REVIEW CALLED /updateSRS FOR EVERYTHING**: the app now derives the whole tracking update from the Step-4 feedback JSON (`tracking:derive-update` IPC; performance verdict + `mapped`/`incorrect`/`confidence`/`constraints`/`excluded`). The assumption model: mapped = the TESTED set; tested-minus-flagged = correct + confident; untested = untouched — the app never grades what was not mapped, so un-reviewed material can never be falsely marked or falsely resolved. The op-emitter stays for the chat path only.
- **THE QUIZ TESTED ONE CONCEPT PER QUESTION**: now GROUP-based (one question covering the whole group, ~2.4x the ground per quiz — 475 groups / 1,116 concepts across the 32 archived topics), with per-member grades committed so every quizzed concept performance is tracked and a miss re-enters the retest window.
- **Settings**: the five quiz/concept fields never restored from disk at boot (they were wired at script-load from an empty settings object) — fixed in boot().

**WHAT WENT WELL**: the log-led diagnosis (one targeted tail read found the 0-concepts signature); the real-data sanity checks (the fence-aware structure sweep proved all 32 archived topics parse — 475 groups/1,116 concepts); the guard case extended with the resolution + group-selection behavioral checks and run green against the new code.
**WHAT COULD HAVE BEEN OPTIMIZED**: (1) the FIRST structure-check script was buggy (a naive `## ` splitter treated the notes' own headings as new topic sections) and reported "all 32 topics have no structure" — a false alarm that cost re-runs; the lesson: when a check contradicts reality, dump the RAW file and verify the parser before believing the conclusion. (2) Three temp-script runs broke on apostrophe escaping (`1\'s` type literals) — the Write tool does NOT collapse a doubled backslash in a single-quoted JS string the way a shell does; the durable fix: avoid apostrophes in temp-script strings entirely. (3) ~4-6 avoidable requests total (the false alarm + the escape fixes) — the batched passes themselves were efficient.
**THE MEASURE**: roughly 5 avoidable requests; the script-parser-verification + no-apostrophes-in-temp-scripts disciplines would have eliminated them.

============================================================================
THE TESTED-ONLY SCORE + LEDGER-REPAIR ROUND (2026-10-24 — the user's Anesthetic
Agents I II Unaided review + the follow-up implementation round)
============================================================================
WHAT THE ROUND FIXED (all found with on-machine evidence):
- THE SCORE LIED: the app printed the AI's 18/29 — the AI's own arithmetic
  subtracted all 11 flagged concepts including 3 that were never in its mapped
  list and double-subtracted the multi-flag questions (Q28/Q29). The app's
  "recompute" never recomputed — it kept the AI's numerator and swapped only
  the denominator. The user's rule (now the spec): score = distinct concepts
  TESTED (mapped ∪ confidence ∪ incorrect); correct = tested − incorrect (±
  card-X overrides); untested never penalized; confidence never subtracts; >80%
  of TESTED = Good; NO accumulation ("proven" = answered correctly this
  session; the 2-consecutive-corrects rule is archive-only).
- THE DUPLICATE-ASPECT BUG: Propofol got TWO unresolved aspect rows because
  the re-open match compared exact normalized wording, and the AI restates the
  same weakness differently every session. Fix: significant-token overlap
  (Dice >= 0.5) identifies "the same weakness"; refresh it, never duplicate; a
  genuinely different detail still gets its own row; an unrelated miss never
  re-opens a resolved aspect.
- THE LEDGER ORPHANS (~1,000 "unknown exam::" keys): root cause in CODE —
  previewOpsRows/seedFromTopic read topic.examName but received the srs-fenced
  topic whose exam lives at meta.examName, so every preview seeded the WHOLE
  topic's concept list under "Unknown Exam". Fix: resolveExam() (top-level →
  meta.examName → exam; warns loudly when empty) at seed/preview/commit + a
  one-time idempotent merge (421 merged + 394 re-keyed; 1419 -> 998 keys;
  timestamped backup beside the ledger). The tracking form now shows ONE
  end-state section after Save (change markers + live summary + "resolves on
  Save" aspects), and the post-save notification carries the same numbers.
WHAT WENT WELL: the log+ledger verification of the user's live Save ("3
resolved" was the first-ever aspect resolution); the merge script aborted TWICE
instead of corrupting the ledger (ambiguous merges + my own exam-check regex
bug — failed safe both times); the format scan dodged the documented naive
`##`-splitter trap on the second pass (real topics = the `- Topic ID:`
delimiter); the guard suite caught my own stale pins before the build.
WHAT COULD HAVE BEEN OPTIMIZED (~7 avoidable requests):
  (1) inline-PowerShell regex quoting mangled THREE one-liners ($-interpolation,
  backtick fencing, regex quoting) — write temp node scripts from the start;
  (2) the tracking-form section anchor was REBUILT FROM MEMORY after the read
  was context-cleared — failed twice and smuggled an extra trailing brace. This
  exact trap was ALREADY in the TOP-TRAPS list, which proves logging alone does
  not change behavior: the session must SEARCH its own rules before editing.
  A failed `edit` is a re-read signal, never a retry-from-memory signal (now a
  top-trap + a §0b discipline);
  (3) the merge script's own bugs cost two abort iterations (caught safely);
  (4) the §8.7 registry insert accidentally swallowed the "## 9." heading
  (restored in the same pass).
THE MEASURE: ~7 avoidable requests; the temp-script-for-regex + re-read-before-
edit disciplines would have eliminated them all.


### 2026-10-24 - THE REPORTS BATCH (the swept Review buttons that were never clicked; the slide-map diagnostics)

**WENT WELL (follow these):** (1) The app log plus the on-disk state answered BOTH of the user's questions with no recording - the missing-Review-buttons mechanism came from ONE log window (a sweep that downloaded 3 audios while the library read "loaded=NO" the instant the pre-pass queried it), and the "not mapped" question was answered by showing the coverage data was present and the failure was a card-time name miss. (2) The three code fixes went in as seven edit calls in ONE turn and were verified with one grep-per-file plus a node --check. (3) The user’s correction ("loading coverage must never withhold a card") was honoured in the same pass.

**COULD HAVE BEEN OPTIMIZED (fix this):** (1) **The pre-pass was the ONLY reader of the GNB Studio panel without the artifact-library readiness wait** - when one reader waits for a region to draw, every reader must. (2) **A zero result was silent** - only approved>0 logged, so the missed buttons were invisible; log the zero. (3) **An optional load was awaited before the content it decorates** - loading slide coverage could delay the feedback cards; decorative data loads must be bounded + try/catch. (4) No recording was needed, which the user also decided - the mechanism was provable from the log alone; costs avoided by not running the recorder.

**MEASURE:** ~4 avoidable requests. The pre-pass bug had been visible in the 06:24:56 log window the whole time - reading the ONE window that showed a download pass would have found it in the first pass. The doc/index updates were batched into one script (one request) rather than one edit per file.

### 2026-10-24 - THE REPORTS-FEATURE + SETTINGS-TABS ROUND (the second layer of the 10/24 reports batch)

**WENT WELL (follow these):** (1) The report block format was extended backward-compatibly, so every already-filed report still parses and the AI can keep appending Status-only edits. (2) The Settings tabs were built by MOVING the existing cards (keyed on their heading text) rather than rewriting the 330-line markup - every id and all wiring stayed intact, and the risk of a mis-anchored HTML edit was avoided entirely. (3) The new behaviour was proven by driving the REAL mods-store against an in-memory fs (6 checks, ALL_PASS), and the checks are non-vacuous: `updateReport`/`deleteReport` and the new DOM ids are absent at HEAD (verified with git show).

**COULD HAVE BEEN OPTIMIZED (fix this):** (1) **Bumping the instructions to v4.18 broke the v4.17 pin in `reports-2026-10-21.js`** - a stale version pin must be updated in the SAME commit as the bump; caught here before the commit, but it is the same stale-pin trap the TOP TRAPS already warns about. (2) The first attempt at the settings tabs reused the `settings-grid` multicol container, which would have nested multicols; removing that class in JS was the correct, small fix and cost no extra request because it was caught while writing.

**MEASURE:** ~1 avoidable request. Everything else was batched: one markup edit per file, one script for all docs, one build, one guard run. The docs (contract notes + index + both read-before-touch tables + lessons + traps) landed in ONE scripted call.

### 2026-10-24 - THE COST-LEDGER UPGRADE (the ledger becomes a full cost & conversation tracker)

**WENT WELL:** (1) The cost model was VALIDATED before it was trusted: the user’s own reported $0.101408 was reproduced to 6 decimals against the live endpoint prices, pinning BOTH the endpoint (Baidu/fp8) AND the billing rule (reasoning is billed as completion). (2) The upgrade kept the three original keys (`input`, `cache`, `output`) so the existing `cheapest-model.ps1` never broke, and the price script was upgraded in the same pass to price each model with its OWN observed mix. (3) The ledger was cleared ONLY on the user’s explicit request and the first entry was written from exactly the numbers the user supplied.

**COULD HAVE BEEN OPTIMIZED:** (1) A naive design would have stored only `output`; the user’s own data (out 38,021 vs reason 73,789) is what exposed that reasoning must be added to the COMPLETION volume — had it been missed, every price would be understated by ~66% on this conversation. Capture the raw fields faithfully BEFORE computing anything. (2) A `write($a, $a)` typo in a docs script would have written to a stray file; caught by reading the script before running it (0 requests lost).

**MEASURE:** ~1 avoidable request. The endpoint fetch that validated the cost model also discovered the provider (Baidu/fp8); the docs landed in one scripted call.

### 2026-10-24 - THE LEDGER v2 + TWO-BASIS PRICING ROUND

**WENT WELL:** (1) The apples-to-apples question ("how can a tiny conversation for model X be compared with a massive one for model Y?") was answered by NAMING the ambiguity: a fair comparison must hold something constant, and there are exactly two honest choices - SAME-SIZE (shared token profile) and SAME-WORK (each model at its own size). The script now prints both and names a winner under each, so the disagreement is visible instead of hidden. (2) The cost model was re-verified end to end: `--predict` with the real Baidu/fp8 rates reproduced $0.101408 exactly, so the ledger, the tracker and the price script all agree. (3) The ledger gained real safety + diagnostics: a backup on every `--add`, `--verify`, `--by-task`, `--predict`, `--csv`, and model auto-detect from `.kilo/kilo.jsonc`.

**COULD HAVE BEEN OPTIMIZED:** (1) The first shrinkage design hard-coded K=3 and was over-eager; the user correctly challenged it, and the correct answer was to DEFAULT to the raw per-model mean (K=0) and make shrinkage an opt-in flag - a design that imposes a statistical prior should default to the user's stated preference. (2) A single-line oldString for a WRAPPED sentence failed once (the file breaks the sentence across two lines); anchor on the real wrapped text. (3) A `write($a,$a)` typo was caught before running - read the script you are about to run.

**MEASURE:** ~1 avoidable request. The tracker rewrite, the price-script rewrite and the rule updates were batched; validation (5 tracker commands + 2 parse checks) ran in ONE call.

### 2026-10-24 - THE PROBE ROUND (a fully autonomous, MEASURED cross-model comparison)

**WENT WELL:** (1) The user’s requirement was autonomy ("I just ask and it spits out the cheapest model"), so the probe was built as a SCRIPT the AI runs with no manual step - one fixed identical request per model, read the REAL cost from OpenRouter’s own `usage` object, so the comparison is MEASURED, not estimated. (2) The probe’s rows are `taskType: "benchmark"` and are EXCLUDED from the real-work averages (they would otherwise drag a model’s per-conversation average down), and they double as the best cold-start proxy. (3) The rule now wires the whole flow: "find me the cheapest model" = price script (rate basis) + probe (measured basis), report both winners.

**COULD HAVE BEEN OPTIMIZED:** (1) The probe’s default endpoint pick is "cheapest by prompt price", which can choose a model whose OUTPUT price is very high; for a probe with a small output this is fine, but it is a real sharp edge worth a `--endpoint` override. (2) The benchmark-vs-real-work exclusion should have been designed WITH the probe, not after noticing it (caught before commit).

**MEASURE:** ~1 avoidable request. The probe, the price-script patches (real/probe row split + the cold-start PROBE tier) and the rule update were batched; validation was one call (syntax + parse + dry run).

### 2026-10-24 - THE PROBE-RUN VERIFICATION (running the actual flow found two real defects)

**WENT WELL:** (1) The user asked the AI to RUN the flow rather than trust it - and running it was the only way to find the bugs; a written-but-unrun tool was two defects away from working. (2) The failure chain was diagnosable from the tool’s own output each time (404 body, then the endpoint-field dump), so each fix was evidence-driven. (3) The final run produced the complete picture: SAME-SIZE and SAME-WORK both pick deepseek-v4-flash-0731 @ baidu/fp8, while the probe picks z-ai/glm-5.3-flash @ relace for the fixed small task.

**COULD HAVE BEEN OPTIMIZED (the defects):** (1) **A benchmark proxy was unsound** - the probe’s ~5k-token measurement was wired in as a cold-start proxy for a 14M-token conversation, producing a $0.0002 "conversation" (~400x off). Removed; the probe is a SEPARATE basis (BASIS 3), never mixed into SAME-WORK. (2) **Benchmark rows polluted the tracker table** - the report showed "DeepSeek V4.1 Flash n=2 avg cost/conv $0.0509" by averaging a probe into a real conversation. The model table now excludes benchmark rows (visible under --by-task). (3) **The provider slug is the endpoint `tag`** ("baidu/fp8"), NOT the display name ("OpenInference" != "open-inference") and NOT provider/quant guesses - two failed probe runs (~$0.001 wasted) taught it.

**MEASURE:** The two probe failures cost ~$0.001 and 2 requests each; the real cost was NOT running the flow before handing it over. LESSON: when a tool’s output is claimed, RUN IT on real data - a dry run would never have caught the 404 or the 400x proxy error.

### 2026-10-24 - THE TOKEN-NON-TRANSFERABILITY CORRECTION (the user caught a borrowed-token "measurement")

**WENT WELL:** The user pushed on a number that looked measured but was not (v4-flash-0731's 8.6c, a never-used model). The fix was immediate and structural: the SAME-WORK basis now ranks ONLY models with real history, and every borrowed row is shown apart as "PROJECTIONS - NOT COMPARABLE" with an explicit "borrowed tokens cannot estimate this model" note. The SAME-SIZE basis was kept (and re-labelled a FIXED shared yardstick) because its profile is identical for every model, so the cross-model RANKING is fair even though the profile came from one model.

**COULD HAVE BEEN OPTIMIZED:** (1) The FAMILY fallback should never have produced a "winner" - a borrowed token count presented as a same-work number is a false measurement, exactly the class of error the project keeps punishing. It was built into the ORIGINAL per-model design and only caught because the user ran the numbers. (2) The distinction that resolves it (a fixed yardstick for RATES vs a borrowed profile for USAGE) should have been stated when per-model averaging was first proposed.

**MEASURE:** ~1 avoidable request. LESSON: a number that is DERIVED from another model's data must never be labelled or ranked as that model's own.

### 2026-10-25 - THE PRICE-ERA ROUND (does a discount day skew the ledger?)

**THE ANSWER:** No, not the PREDICTION - and the reason is structural. The cheapest-model check never uses historic dollars; it re-prices each model's historic TOKENS with LIVE endpoint prices. Since tokens are price-independent, a past discount cannot move an estimate. Historic DOLLARS are a spend log, and averaging them DOES blend price eras - correct for "what I spent", wrong as a rate.

**WENT WELL:** (1) The user asked a subtle question and the answer was already true by design (tokens, not dollars, feed the prediction) - but the REPORT hid it: `--report` grouped only by model, so a provider switch or a discount was invisible in the mean. (2) The fix surfaces it: `--report` now prints the effective $/1M ACTUALLY PAID per provider and flags a rate that VARIED (the run showed baidu/fp8 at $0.0069/1M vs open-inference/fp4 at $0.0642/1M for the same model - a 9x rate difference that a dollar mean would have buried). (3) `--verify` now medians per model+provider, so a legitimate provider change is not false-flagged as an anomaly.

**COULD HAVE BEEN OPTIMIZED:** The per-provider rate view should have been part of the report from the first ledger design - a grouping that hides the rate era is the same class of error as ranking a borrowed-token projection. Also, `--verify` initially flagged benchmark rows for "no step count" (a probe has no agent steps); the check now exempts benchmark rows.

**MEASURE:** ~1 avoidable request. LESSON: when a metric can be averaged across heterogeneous conditions (price eras, providers), REPORT the breakdown or the mean will mislead.


### 2026-10-25 - THE AI CONFIGURATION REWORK (the "AI Model Config Settings" report)

**WENT WELL (follow these):** (1) The three defects were found from HARD evidence before any edit - the app log carried the exact `ReferenceError: dataApi is not defined (renderer.js:13718)` at 20:39 (once per New click) and `Uncaught Error: prompt() is not supported.`, and the earlier boots carried `Boot: FAILED to load data. Reason: ratioValueEl is not defined` (14:07 / 15:07 / 17:07 / 18:53) - so the "my data is gone" report was correctly diagnosed as a boot crash that skipped the favorites/API-key restore, NOT data loss (the files were intact on disk: `favorites.json` + the encrypted key both loaded). (2) The Settings cards are grouped by their `h3` text, so the new card was renamed AND the tab-group list updated in the same pass (no stray card in General). (3) The stale `#pill-model-select` pins in five guard cases were found by grepping the whole test-cases folder for every identifier the change touched and updated in the same commit (the stale-pin trap). (4) The rework kept ONE source of truth (the active configuration) and MIRRORED it to the settings the main process already reads (`annotationModelId` + the new `annotationOptions`), so the annotation generator needed a one-line change.

**COULD HAVE BEEN OPTIMIZED (fix this):** (1) The four new guard checks failed their FIRST run for two of the exact reasons this project's traps already name: a lazy-extract cap of 400 chars was too small for the guarded function (`persistConfigProfiles` now carries a 4-line comment), and the CRLF `\r?\n` was missing from a multi-line regex while the repo files are CRLF. Both cost one extra verify round each. (2) One check asserted the wrong regex key (`models: [` instead of `cards: [`) - a from-memory guess instead of reading the exact line.

**MEASURE:** ~3 avoidable requests (the two guard-regex slips + the wrong key), all caught BEFORE the commit. The code edits landed as one batched set of `edit` calls, one build, one guard run (new checks proven non-vacuous against HEAD).


### 2026-10-25 - THE PROVIDER-ROUTING 400 FOLLOW-UP (the "why did preload fail" round)

**WENT WELL:** (1) The whole failure was diagnosed from the log in one pass — every preload (and the Archive Quiz preload) failed at 21:16 with the SAME OpenRouter reply, \`expected HTTP 200, but got 400. provider: Invalid input: expected object, received string\`, and the saved configuration showed \`providerRouting: "baidu/fp8"\` (a STRING). (2) The fix was put in ONE authority (a new pure module \`electron/services/provider-routing.js\`) that every request path already flows through via \`openrouter.js#applyRequestOptions\` — so the review path, the annotation path (\`structuredJsonVision\`) and any future caller are all covered by one change. (3) The new guard check is BEHAVIORAL (it requires the real module and asserts the five cases), so it is non-vacuous against HEAD by construction (the module does not exist there).

**COULD HAVE BEEN OPTIMIZED:** (1) The defect was predictable from the ORIGINAL 2026-10-07 profile code — \`body.provider = o.providerRouting\` forwarded a free-text box verbatim into a field that must be an object; the rework made the field MORE prominent (two of them) without guarding it, which is when the user hit it. A free-text field that feeds an API must be validated at the point it is READ, in the same change that makes it prominent. (2) The first attempt at the non-vacuous proof used a nested PowerShell subexpression that failed to parse — a reminder to keep the proof command flat.

**MEASURE:** ~1 avoidable request (the malformed proof command). The code + guard + docs landed as one batched set, one build, one guard run.

### 2026-10-25 — THE CHEAPEST-MODEL BATCHING ROUND (the price check + config read + config edit could have been 2 turns instead of 3)

**WENT WELL (follow these):** the price check ran correctly and identified the winner; the config edit used the exact anchor from the read.

**COULD HAVE BEEN OPTIMIZED (do not repeat):** (1) **INDEPENDENT TOOL CALLS WERE SPREAD ACROSS 3 TURNS** — the price check (bash), the config read (read), and the config edit (edit) were sequential when the first two are INDEPENDENT and could run in parallel in ONE message. The edit depends on the read, so it needs the next turn. Total: 3 turns, minimum possible: 2 turns. (2) **THE §0b "ONE CALL PER LAYER" RULE ALREADY EXISTED** — "NEVER SEND INDEPENDENT TOOL CALLS ONE PER TURN... a batch of greps, a batch of reads, a batch of image reads and a batch of `edit` calls all belong in one turn" — and I still did it turn-by-turn.

**THE MEASURE:** 1 of 3 turns avoidable (the price check + config read should have been parallel); the discipline that eliminates it: plan the whole layer's independent reads/operations FIRST, batch them in one message, then issue dependent writes in the next. A task that needs N independent facts should gather them in ONE parallel batch, not N sequential turns.

### 2026-10-25 - THE PARALLEL-GENERATION CARRY-OVER + THE ENDOMETRIOSIS IN-FENCE ROUNDS (the staging claim/move, the tracker doc repair, and the ONLY-explorer-boots-it launcher lesson)

**WENT WELL (follow these):** (1) The Endometriosis "random topics on the homepage" was diagnosed by running the APP'S OWN parser against the real tracker doc (48 -> 55 sections; the 7 phantom names matched the notes' in-fence headings EXACTLY), and the true root cause was the log no-op at 10:40:57 (`appendTopicSection - section "Endometriosis" already exists ... no-op`) - findSectionRange matched a `## Endometriosis` heading INSIDE the Estrogens-and-Progestins notes fence, so the real topic's srs block was never written and the later notes append SPLIT the host fence in two. (2) Both guard cases were written FIRST and proven RED against the pre-change code (`in-fence-heading-not-topic` failed on the no-op; `browse-staging-claim` failed on the missing claimFiles and the list-only clearFiles) before the fixes turned them GREEN. (3) The one-time tracker repair followed the migration rule exactly: backup to tracker-backups/, content-preserving reassembly (the displaced Estrogens notes tail moved back inside its fence), validated with the real parser BEFORE writing (49 real topics, 0 phantoms), idempotent re-run. (4) The staged-files claim runs against the MERGED extraFiles list - the renderer pre-adds staged paths into `otherFiles`, so a "new staged files" count guard would have skipped the claim entirely (caught in the same edit pass, before any run). (5) The launcher was verified on the REAL exe end-to-end (build -> boot line -> running processes) before being trusted in the dist script.

**COULD HAVE BEEN OPTIMIZED (do not repeat):** (1) THE LAUNCHER INVESTIGATION - after the first `npm run dist && start` failed to launch, the standing rule (§2d) already said "ALWAYS launch via explorer.exe"; instead I tested `start` in a cmd chain (hung the tool 2 minutes), `Start-Process -PassThru` (spawned PID exited 0 within 4s, no boot line), and `Start-Process` with redirected stdio (same), before applying the rule. The new fact worth keeping: on THIS machine even `start` and `Start-Process` exhibit the exit-0-without-boot trap - explorer.exe is the ONLY mechanism - but 3 of the 4 attempts were avoidable. (2) A PowerShell `git show ... > file` redirect writes UTF-16, so node failed with "Invalid or unexpected token" on the pre-change proof file - redirect via `cmd /c "git show ... > file"` or `Out-File -Encoding utf8`, not a bare `>`. (3) The first guard draft checked file existence AFTER the claim/clear had already moved/deleted the files (check-1 ordering bug) - one redo.

**THE MEASURE:** ~4-5 avoidable requests of ~122 steps (~4%): 3 of the launcher attempts, the UTF-16 proof-file redo, the guard check-1 redo. The disciplines: (a) when a standing rule names THE mechanism and one alternative fails, apply the rule - do not enumerate further alternatives; (b) never feed a shell-`>` redirected `git show` output to node; (c) capture the scenario "before" state before mutating it. Real cost recorded in the ledger: $0.201516 (2,861,848 in / 35,150,848 cache / 47,911 out + 136,851 reasoning, 92.5% hit, 122 steps).

### 2026-10-26 - THE QUALIFIED-COVERAGE + REPORTS-BATCH ROUND (all OPEN reports, tracked slide mapping)

**WENT WELL (cost):** (1) The 22-topic vision repair ran in the BACKGROUND (ackground_process start) while I implemented the other 7 fixes in parallel � the repair's 25 vision calls (613,258 in / 118,898 out / 80,253 reasoning, glm-5.3-flash) cost ZERO conversation turns and its progress was read in one logs call. (2) The coverage pipeline change was one coherent pass: the pure module (coverage-completeness.js) gained the qualified vocabulary, every consumer (the generator, the repair script, the check script, the harness case, the renderer lookup) was updated with batched edits, then ONE syntax-check batch, ONE guard run, ONE build. (3) The guard pins for the NEW semantics were updated in the SAME pass (the qualified vocabulary would have red'd the old bare-name pins � the stale-pin-in-the-same-commit lesson). (4) The 3 older bug reports (auto-update fields, weakness grading, title-bar drag) were each fixed after ONE targeted code read (uildEditTrackingForm radio handler, ppScoreFromFeedback, window:set-position � the drag clamp was found in one grep, exactly the reported symptom). (5) The user-supplied numbers were written to the ledger exactly as given (no placeholder).

**COULD HAVE BEEN OPTIMIZED (cost/speed/recorded-learnings):** (1) THE REPORTS SCOPE � I planned the round from the TOP of the Reports section only (7 reports); the user corrected mid-round: "Look at all the open reports regardless of how old" (there were 14 OPEN). The re-plan cost ~2-3 turns. Fix added to the �0a trigger: read the ENTIRE Reports section first � OPEN blocks sit among PENDING/TRACKING/FIXED blocks and the file is NOT strictly newest-first (an 08:40 report sat ABOVE 05:xx ones; the 2026-10-24 reports live at line ~360). (2) THE REPAIR-SIZE AUDIT � my custom shared-child audit counted 30 topics, but the repair (which keys on coverageFailures in qualified space) flagged 22; I told the user "30 topics" and the plan's number was wrong. The lesson: size a repair with the SAME computation the repair keys on, never a different (overcounting) custom audit. (3) The audit also hit both classic parser traps (	xt.indexOf('\n## ') matches \n### , and PowerShell mangled inline backtick regex) � each caught by switching to the app's own parser; the "use the app's parser for tracker analysis" instinct saved 3-4 wrong turns. (4) The stale user-notes guard FAILs looked like my regression; the git show HEAD proof cost 1 request (correct and cheap � but grep-HEAD + run could have been one batched call). (5) Recorded-learnings effectiveness: the read-before-touching trigger tables + the off-file notes ledger WORKED (the PASS-A/B notes and #103/#118/#110 notes were found and read before the edits); the underdelivering structure was the �0a "Reports" phrase-trigger (no "whole section" instruction) � tightened in �0a this round.

**THE MEASURE:** ~5-7 avoidable requests of 145 (~4-5%): the scope re-plan, the audit duplicate, the stale-pin proof ordering, 2-3 anchor re-reads. Real cost user-supplied: .221429, 145 steps, 2,973,604 in / 46,022,656 cache (93.9% hit) / 68,268 out + 113,296 reasoning. The separate repair spend is documented in the ledger note (ungriced � 25 vision calls; fold its OpenRouter cost in when known). The qualified slide mapping became a TRACKING report (the user asked to track only that feature).

## 2026-10-26 - THE OPEN-REPORTS FIX ROUND (five reports, one pass)

THE FIVE FIXES. (1) **17:29 "Missing Archive Review Quiz" - the boot data-load
aborted.** Pressing the refresh button reloads the renderer (`window.location.reload()`),
and the boot data-load threw `ReferenceError: applySidePanelLayout is not defined`
(the helper was declared NESTED inside `wireSettingsExtras`, so the boot scope could not
see it). The `.catch` swallowed it and re-rendered the panel, so `loadPreloads` /
`loadInProgressSessions` / `loadArchiveQuizData` / `loadResumableTopics` after it were
ALL skipped - the Archive Quiz card (and, silently, the preload and In-Progress tags)
vanished. FIX: hoist `applySidePanelLayout` to MODULE scope and guard the optional
settings restores so one bad value can never abort the load. (2) **17:23** the pass
test was a strict `> 80` in four places - now `>= 80`. (3) **14:18** the answer boxes had
no Tab handling, so tabbing off the last one moved focus out of the review and the page
sheet shifted (stuck until a restart) - Tab on the LAST answer now wraps to the Submit
button (wired on the review, combined and quiz surfaces). (4) **13:05** a card the AI
marked both wrong and hesitant dropped its question number (it showed "Incorrect"/
"Confidence Noted" chips instead) - every card now shows its red question-number tag, the
red "Incorrect" chip is REMOVED, the amber "Confidence Noted" chip STAYS, and the
instructions (v4.22) now MANDATE a question number on every card item. (5) **12:40** the
resume prompt left an empty right panel - it is now ONE centered panel identical to the
"Generating..." screen.

WHAT WENT WELL. The log-first diagnosis was decisive for #1: `readArchivedTopicsForArchiveQuiz`
and `archiveQuiz.topics` looked innocent, and the real cause was three screens away in the
boot block (`Boot: FAILED to load data. Reason: applySidePanelLayout is not defined`, log
line 1200216 at 17:28:29.646 - exactly the user's "5:28pm refresh"). Reading the log TAIL
(not the whole 1.2M-line file) and using `Select-String | Select-Object -Last N` kept that
cheap. The 4 test version pins and the 2 "> 80%" instruction lines were found by ONE
repo-wide grep BEFORE editing, so the version bump did not break a guard.

WHAT COULD HAVE BEEN OPTIMIZED (COST). The renderer patch took TWO runs: the first script
merged the hoist-insert and the nested-remove into ONE edit and nested a second
`function wireSettingsExtras` (unbalanced brace, caught immediately by `node --check` in the
same call). The fix was `git checkout -- renderer/js/renderer.js` + a corrected 17-edit
script. The lesson: when a change is "insert A before X" AND "remove B inside X", that is TWO
edits with TWO different anchors - never one edit whose replacement re-emits the anchor line.
Avoidable: ~1 request. The `node --check` in the same call as the patch is what turned a
broken build into a one-request recovery instead of a broken commit.

WHAT COULD HAVE BEEN OPTIMIZED (SPEED). The log diagnosis used ~6 greps/bashes; the
`readArchived` grep initially misled because the log spans MANY days and the first 120
matches were old days - the fix was reading the TAIL (highest line numbers) not the first
matches. Doing the tail read FIRST would have skipped the false "0 archived" lead.

RECORDED-LEARNINGS EFFECTIVENESS (the third dimension). The §0d trap "A BOOT DATA-LOAD THAT
THROWS SKIPS EVERYTHING AFTER THE THROW" was READ and directly produced fix #1's guard; the
trap "A GUARD PINNED TO AN OLD VERSION STRING GOES RED THE MOMENT YOU BUMP IT" produced the
pre-edit version-pin grep. What underdelivered: the traps were diagnosis-strong but the
PREVENTION (a structural rule) was weak - so the fix adds a structural rule to §0b: a helper
called from the boot data-load MUST be module-scope, and the boot's optional restores MUST be
guarded (one bad value must never skip the loads that follow).

## 2026-10-27 - THE LOW-YIELD FILTER ROUND (the complexity report -> AI Studio v2.2-v2.4)

The user's long-standing complaint (reported 10-27 07:16): the review AI tests and grades on low-yield detail. Evidence: Pelvic Masses notes kept the 2025 case/death counts and the full 11-gene NCCN panel; earlier reviews asked for both verbatim; the 10-27 review still graded "Genetic Testing and Prophylaxis" incorrect (4 of 18 cards user-overridden). Root causes: (1) AI Studio had a RETENTION bias ("preserve the full complexity...") so trivia survived inside concepts; (2) the review prompt sent the whole ## Low Yield section to the paid model with only a prose "ignore it" instruction; (3) the /doublecheck audit text was stored INTO the notes.
THE FIX: the notes algorithm became v2.2 -> v2.4: the EXAM-QUESTION TEST (two prongs: directly-tested vs necessary-foundation) with a DEMOTE-BY-DEFAULT flip; the SIMPLIFICATION RULE (keep the trend/principle, demote the precise details, iff the simplification answers reliably); HIGH YIELD / LOW YIELD vocabulary; the /doublecheck audit-log REMOVED; a clinical-emphasis clause; and a vanishing-fact audit. The app now STRIPS the ## Low Yield section from the review prompt (renderer.js, verified against all 55 tracker topics). OpenRouter v4.23 gained a constraint pre-read + pre-pass.
VALIDATED with the new preview tool (scripts/preview-ai-studio-notes.js): 4 topics generated (Diabetes and Thyroid Disease in Pregnancy x2, CNS Stimulants, Disorders of Childhood and Adolescence, Somatic Therapies) and compared old-vs-new. The Simplification Rule demonstrably works (cocaine BBB kept / hydrophobic-domains demoted; "vast majority" kept / 3-4 fraction demoted). The two discovered gaps (inverse-BMI principle, GDM long-term risk) drove the v2.3 wording.

COST dimension: $0.12012 / 115 steps / 97.5% cache hit (user-supplied). Avoidable requests: ~4 - two whole-patch retries (em-dash anchor mismatch; a JS-escaping error in an inline script), one CDP-port-9222 diagnosis loop, and one aborted multi-topic preview run (topic-1 TOPIC_MISMATCH killed all 3; per-topic isolation added after). The four user-Send waits were necessary (contract #87).
SPEED dimension: the slowest serial steps were the user-driven Send waits (unavoidable). Fast paths that worked: batched reads, one temp-script patch per file, the ready-pattern background_process launch. The fastest route missed: the preview tool should have had per-topic try/catch + a --dry pre-flight from the first version.
RECORDED-LEARNINGS effectiveness: the temp-script + exactly-once-assert + write-before-exit patterns all served. TWO failures: (a) the Tier-1.5 read-before-touch gate was NOT run before the renderer.js edit - the strip was small and verified, but the gate is mandatory; (b) the em-dash anchor trap repeated the existing "never retype an anchor" lesson - see the TOP TRAPS additions. The "dev-tool first runs fail on seams (require path, CDP default port, injection race)" lesson is new.
THE MEASURE: ~4 avoidable requests. Discipline: em-dash-aware anchors, per-item failure isolation, explicit CDP ports, dry-run before the real run.

## 2026-10-30 - THE MODELS & AI ROUND (granular usage tracking + budget-aware advisor + the merged Models & AI tab; report "Models Features Enhancements" implemented in full)

WHAT WAS BUILT: every OpenRouter request is recorded with its full token breakdown (prompt/completion/reasoning/cache-read/cache-write), the cost from a pricing snapshot (validated formula, 4-decimal cents), the REAL serving provider (x-openrouter-provider), latency + first-token + stalls, the request type + session type + topic, the exact model config, and the outcome. getUsageDetailed builds every aggregation (model / model-kind / provider / session type / day) + the budget spend; exportUsage emits JSON/CSV/Markdown. The advisor gained a budget-aware mode (ranks by how many sessions the budget buys at the EMPIRICAL per-request cost; a never-used model is flagged projected) and a cheapest-live-provider recommendation per model. The standalone Models page was merged into Settings Models & AI (quick-jump row, on-demand render, switchPage redirect). The Usage & Expenses panel: KPI tiles, budget ring, five views, per-model drill-down, inline SVG time-series chart, exports.

WENT WELL:
- COST: one service rewrite + one splice script + one CSS insert + one docs script = the whole layer in a handful of calls; the guard suite ran twice and found FOUR real defects before any build. 95 steps / $0.177883 / 97.2% cache hit for a feature this size is proportionate.
- SPEED: the build was one pass; the splice script (assert both markers, write once, node --check in the same call) avoided a read-write-run cycle on a 900-line insert.
- RECORDED-LEARNINGS EFFECTIVENESS: the "prove a guard non-vacuous" rule paid for itself immediately - the behavioural cost check caught a pre-existing 1e6 cost error that would have made the ENTIRE feature silently useless (costs near zero). The "one script per layer" and "assert anchor count" patterns both held.

COULD HAVE BEEN OPTIMIZED:
- COST: ~5-6 avoidable requests. (a) Three inline PowerShell/node invocations failed on shell parsing (`&&`, em-dash, regex escaping) - use a temp script file for ANY non-trivial shell work (an existing rule, repeated). (b) One docs verification call used `[regex]::Escape` together with `-SimpleMatch`, which always fails - verify text edits with node `includes`. (c) The docs `edit()` helper wrote inside the callback AND at the helper level, so it threw after a successful write - helpers return content, the caller writes once.
- SPEED: the slowest serial steps were the many small post-edit verification greps. A single node `includes` batch per layer would have covered them.
- RECORDED-LEARNINGS EFFECTIVENESS: TWO misses. (1) The Tier-1.5 read-before-touch helper was NOT run and its reads were NOT named in the chat - the contract/architecture/behavior files were loaded and the #130 context was read, but the gate is a checkable deliverable and it was skipped. (2) A guard pin (`now-batch`) asserted the OLD Models tab card list; it was only discovered when the broader suite ran, not by grepping the old literal BEFORE changing the list.

THE MOST VALUABLE FINDING: the 1e6 cost error. The OpenRouter catalog price is USD PER TOKEN; the old renderer did `tokens * price / 1e6 * 100` (a second 1e6 division), so every recorded cost was 1e6 too small. The ledger validator (cheapest-model.ps1) multiplied directly and was right - the two disagreed for weeks and nothing compared them. The fix lives in ONE shared formula (`computeCostFromPricing`) mirrored by the renderer; a future "normalise to per-1M" change must touch BOTH or the cost silently drifts.

THE MEASURE: ~5-6 avoidable requests (three shell-parse failures, one bad verify, one wrapper-dropping edit, one stale-pin discovery). Discipline: temp scripts for shell, node `includes` for verification, `git diff` the hunk of any wrapper edit, grep old pinned literals before changing them, and run the read-before-touch helper.
- **2026-10-30** - the stale-pin near-miss: changing the Models tab cards array silently invalidated a `now-batch` pin asserting the old array; the broader suite caught it. Grep for the exact pinned string before editing it.

## 2026-10-31 - THE MODELS & AI VERIFICATION + REAL-PROVIDER/REAL-COST ROUND

WENT WELL:
- COST: the whole verification layer was one boot crash fix, one new harness case, one visual-audit helper, one layout pass, and one tracking fix - each landed in a single batch and was proven once. The read-before-touching files (#130/#150 + the harness sections) were read and named BEFORE the first edit, and the contract registry (#150 row + channel table + index + notes addendum) was updated in the same commit as the code.
- SPEED: the live probes were run EARLY and settled the two decisive unknowns in one pass each (the provider header is dead: 2/2 successful rows null; the endpoint catalog shape is `{data:{endpoints}}`, not an array). The final build + the 3-case harness run was one serial pass (~4 minutes total), and the exe mtime was verified rather than trusting the exit code.
- RECORDED-LEARNINGS EFFECTIVENESS: three existing rules paid for themselves - "prove a guard non-vacuous" (the new behavioural check was run against `git show HEAD:...model-advisor.js` and FAILED there: old 2.6c modelled vs 2.5c actual, provider/actual/effective all undefined); "an asar is regenerated on every build" (no re-inspection); and "verify the artifact mtime". The new visual-audit gate (behaviour rule 2c.2) turned two clipped tables into a permanent, automatic failure instead of a screenshot review a human must remember to do.

COULD HAVE BEEN OPTIMIZED:
- COST: ~9 avoidable requests of ~40. (a) THREE `read` calls were issued without an `offset` (the tool returned the file top) - compose the offset with the limit or use the bounded CLI range print. (b) Two edits failed on anchors: one on a header comment whose real text differed (`the REQUEST TYPE (kind), the session`), one on a trigger row I edited in the WRONG FILE (it lives in `03-mst-contracts.md`, not `02-mst-architecture.md`) - grep the owning file first. (c) The first Electron probe ran under `ELECTRON_RUN_AS_NODE`, so `require('electron')` failed - clear the env var in the launcher. (d) The guard needle typo (`cost_write_tokens` vs `cache_write_tokens`) cost one rerun - read the needle list against the source you just wrote. (e) Two /generation probes: the first already measured 404-at-0/0.7/1.5s, and the second had to be written to discover the 3s success - one probe with a longer ladder would have served both.
- SPEED: the layout fixes and the tracking fix were done in two separate build cycles; they could have shared one rebuild (the second touched only main/renderer source, so one dist at the end was enough - the first build was only needed to run the harness early). Also, attaching several full-resolution screenshots in one turn exceeded the provider's size limit and compacted the conversation; read 1-2 screenshots per turn, or downscale first (the existing "media attachments blow the context" trap, violated once).
- RECORDED-LEARNINGS EFFECTIVENESS: the biggest hole was structural - there was NO trap saying "a fact you get from an external API must be proven on real traffic before you build on it". The provider header was documented as the source in the 2026-10-30 notes and it was simply never sent; 962 rows recorded nothing and nobody noticed because the field defaulted to null. That is now a TOP TRAP plus a procedural rule.

THE MOST VALUABLE FINDING: an API field that ALWAYS reads null/0 is a silent outage, not a default. Two independent instances in one day: the provider header (never sent) and the nested reasoning/cache-write counters (wrong paths, always 0). Both looked like "the feature works, the data is just empty". The fix pattern is the same: capture ONE real response, print the raw object, and assert the field is non-empty before trusting the integration.

THE MEASURE: ~9 avoidable requests of ~40 (22%). Discipline: always pass `offset` with `limit`; grep for the owning file of a rule/trigger row before editing; clear `ELECTRON_RUN_AS_NODE`; re-read your own needle list; one long-ladder probe instead of two; one rebuild at the end of a multi-layer round; small screenshot batches.

### 2026-10-31 - THE PV + TRACKING SWEEP ROUND (user request: "Pending verification reports", plus a new mandate that every PV request must also check the TRACKING reports). One evidence-only pass over 34 PENDING VERIFICATION blocks + 1 Verified Failure + 12 TRACKING blocks, with NO code change and NO rebuild (behavior rule 0a.9). Status corrections: 2026-10-25 09:49 (its own block already recorded the positive log evidence and said "Promoted to FIXED" - the status line had simply never been written) and 2026-10-27 17:21 Auto Advance Slides (promoted at the user's explicit later instruction). One stale duplicate `Status:` line removed (the 2026-10-27 double-Status bug). The rule was extended: 0a.9 item 1 now scopes a PV request to the PV reports PLUS the TRACKING reports, item 7 defines the TRACKING verdicts (WORKING / NOT EXERCISED / BROKEN, never re-statused), and the TRACKING report that mirrored the old scope got an ADDENDUM. Real cost $0.093727 / 61 steps / 96.2% cache hit, user-supplied.

**WENT WELL (follow these):**
- COST: the whole pass was ONE batched evidence sweep - one status grep + one full read of the Reports section, then three batched log greps and two on-disk data reads answered almost every report; one read-only audit script (`check-coverage-completeness.js`) replaced a live-UI test that could not be performed, and ZERO code was touched. The rules edit + the ledger `--add` were each a single call, and only the rules file was committed (the user's report file stayed uncommitted, per 0a).
- SPEED: the decisive evidence was on DISK, not in the log - `slide-advance.json` showed the 10-27 fix had already auto-mapped TWO brand-new topics on 10-29 (mappedAt + 19-20 high-confidence boundaries each) even though the current log holds no `Slide Advance:` line at all (the log had been cleared). Reaching for the artifact instead of the log settled the report in one read.
- RECORDED-LEARNINGS EFFECTIVENESS: 0a.9's evidence-only rule held (no fixes, no rebuild); the "never fabricate / never declare a defect from a missing-looking field" rule prevented a FALSE bug report - the usage rows looked like they had an empty `timestamp` until the row's full key list showed it is stored as `at`; and the "mods_to_make.md is the user's file" rule prevented an unwanted commit of the report file.

**COULD HAVE BEEN OPTIMIZED (fix this):**
- COST: FOUR identical reads of the same 340-line region, all because `offset` was omitted from the call (the same trap the 2026-10-30 entry logged three times - a bullet buried in a retrospective was not enough, so it is now a 0b procedural rule AND a TOP TRAP). One aborted patch run because the newline helper used `indexOf('\r\n') >= 0` on a MIXED-EOL file (the first CRLF sat at offset 23,220 inside an app-written block, so every anchor was rebuilt as CRLF and the duplicate-Status anchor missed) - the helper now derives the newline from the file's first newline. Two probes guessed `annotations.json`'s shape (byTopic then by-topicId) before reading its key list - one `PSObject.Properties.Name` first would have saved both.
- SPEED: the repeated reads were the only avoidable wall-clock cost; every other step was a single batched call.
- RECORDED-LEARNINGS EFFECTIVENESS: the structural failure was the MIRRORED PROCEDURE - 0a.9 said "only PV + Verified Failure", and a TRACKING report restated the same sentence. Changing the rule alone would have left a contradictory instruction on disk (and the next session reads the Reports section FIRST). The fix is now rule: a procedure restated in two places is one edit.

**FINDINGS THIS ROUND (not fixes - the PV pass fixed nothing):**
- `node scripts/check-coverage-completeness.js` FAILED: 57 topics, 56 complete; **Opioid Analgesics has 18/18 concepts unmapped**, with NO annotation entry at all and NO authored `slide-coverage` fence, while its audio and slide PDF are on disk. Its feedback cards can never show a slide until the mapping is generated. This needs an OPEN-reports round (not a PV pass).
- The Verified Failure (Pathology of Breast Disease unmapped concepts) stays ORANGE: its coverage data is now complete, but no live card click has exercised it since.
- 2026-10-30 20:31: all 6 of 6 preloads failed with HTTP 429 from the provider (correctly recorded as failed/unknown cost by the tracker).
- The tracker's reconciliation flags a -36.3% drift for deepseek-v4-flash (real charge below the modelled estimate) - a price-snapshot question, not an error.

THE MEASURE: ~6 avoidable requests of ~30 (20%). Discipline: pass `offset` WITH `limit` on every ranged read (and switch to a CLI range read after one repeat); make a patch helper derive its newline from the file's first newline; print an unknown JSON file's key list before guessing its shape; when a behaviour changes, patch its mirrors in the same pass.

### 2026-10-31 — THE OPEN-REPORTS ROUND (scroll-speed setting, flat question document, generation status with real percentages, transcription metrics ledger) — real cost $0.147619 / 86 steps / 93.5% cache hit, user-supplied.

**WENT WELL (follow these):**
- COST: nine OPEN reports were triaged in TWO batched reads (status enumeration + evidence greps), the plan was ONE chat post with a per-report block, and the implementation landed as two code commits plus two rules/doc commits — one script flipped all report statuses and inserted the TRACKING addendum, one guard case covered all four shipped features, and the docs (contract rows #151-#154, trigger tables, handbook) went in as one script. The image report was actually OPENED and judged (the screenshot showed box-per-question, which is what the CSS fix removed). The token ledger was written only after the user supplied the real numbers, with no placeholder.
- SPEED: the slow operations (two electron-builder runs) were unavoidable; every read was a bounded range or a targeted grep. The second build existed because the first genuinely shipped a misleading label, not because of process noise.
- RECORDED-LEARNINGS EFFECTIVENESS: the image-report rule (0a.7.4) was applied because the model is vision-capable; the write-the-file-before-abort lesson shaped the report script (all anchors asserted, one write at the end, then a 118/118 report/status sanity count); the "never add a panel re-render on a progress tick" principle came from the feedback-card lessons and became the in-place badge patch.

**COULD HAVE BEEN OPTIMIZED (fix this):**
- COST: (1) ONE speculative edit — a stray `void hasFeedback;` line was issued as part of a batch I had not planned for that file, landed, and had to be reverted: one wasted request and a dirty diff. (2) The guard case shipped with a malformed timestamp regex (`/-->\s\*\(\\d\{2\}\)/`), so the first run failed for the TEST, not the code; a plain `includes()` of the literal snippet would have passed first time. (3) The first build labelled a finished job "Ready" while its AI Lecture files were still missing; the self-review caught it before the user did, but the second build was the price of not writing down what each terminal state guarantees.
- SPEED: nothing serial blocked the round. The two rebuilds are the only wall-clock cost, and the second one is quality spend, not waste (a green "Ready" on an empty folder is the kind of lie that costs a future round).
- RECORDED-LEARNINGS EFFECTIVENESS: the Tier 1.5 gate asks for the named NOTES to be read before the first edit; this round read the indexes and the CODE and only grepped the notes file at the end for conflicts. It found none, but the gate was followed in letter, not spirit — the read-before-touch helper should be run and its hits read BEFORE the plan post, not as a post-flight check.

THE MEASURE: ~3 avoidable requests of ~86 (3.5%): the stray edit + its revert (1), the malformed guard regex (1), and one additional build that a terminal-state review would have avoided (1). Discipline: decide every edit anchor before issuing a batch; express guard snippets as `includes()` unless a pattern is genuinely needed, and test the pattern against the real line in the same call; write down what each pipeline terminal state guarantees before turning it into a user-facing label.

### 2026-10-31 - THE STAGE 1 CHECKPOINT LAYER (open reports: reports-panel appearance, the decision-model brainstorm suspended, the passive-Stage-1 brainstorm + implementation, automatic pack generation) - real cost $0.247626 / 144 steps / 95.1% cache hit, user-supplied.

**WENT WELL (follow these):**
- COST: the report scope was taken from ONE batched status/heading read and both screenshots were actually opened (the image-report rule). The plan was ONE chat post with a per-report block. The implementation landed as two code commits plus one rules/docs commit; the dock+quiz module was written as ONE spliced block whose start/end markers were asserted exactly once before the single write; one guard case (5 checks) covered the feature, the report-panel fix and the automatic pass; the non-vacuous proof used a throwaway `git worktree` (not `git archive | tar`) and failed 3/3 at HEAD; the ledger was written only after the user supplied the real numbers, with no placeholder.
- SPEED: reads were bounded greps and range reads; the two large feature edits were batched into single calls; the model/dev tools were not re-run needlessly.
- RECORDED-LEARNINGS EFFECTIVENESS: the "a procedure restated in two places is one edit" rule was applied in the direction it was written for - the user's scope change (ignore mid-session reports) updated the section AND superseded the old re-read trap AND added the new 0a.10 in ONE script; the "validate every anchor before writing" rule shaped the splice; the worktree trap was followed.

**COULD HAVE BEEN OPTIMIZED (fix this):**
- COST: (1) FOUR ranged `read` calls omitted `offset` and returned the top of the file - the exact trap logged on 2026-10-30 (three times) and again in this round's own earlier entry. The rule text did not prevent it; the thing that finally worked was switching to a bounded `Get-Content -Skip N -First M` range read. (2) FOUR electron-builder rebuilds in one round; TWO were avoidable - the boot-signal race (signal 11:42:29, renderer 11:42:30) and the boot pass rasterizing every deck because it checked the in-memory map instead of the persisted cache were both discoverable by reading the existing trigger/caching code BEFORE the first build. (3) Two `/api/v1/models` lookups for the decision model when the endpoints response already carried the description. (4) The design put pack generation in the viewer; the user's real requirement (generate automatically in the notes pipeline) had to be added afterwards. The plan gate should have asked "WHERE in the notes sequence does this run?" explicitly.
- SPEED: the four builds were the wall-clock cost (~4 x 60-90 s). At runtime, the automatic Stage 1 pass waits for the whole annotation loop (58 topics) before it starts - discovered live, not before.
- RECORDED-LEARNINGS EFFECTIVENESS: the offset trap was in BOTH 0b and the TOP TRAPS list and still repeated four times - a text-only trap is structurally ineffective against an optional-field omission in a tool call, so the procedural rule now defaults to the bash range read instead of "remember to pass offset". The two-place rule itself worked and saved a contradictory-instruction round.

THE MEASURE: ~8 avoidable requests of ~144 (5.6%): four top-of-file reads, two redundant model lookups, one extra verification read after the avoidable build, and one re-read caused by writing the design before asking where the generation belongs. Discipline: use the bounded bash range read by DEFAULT for any ranged read; before a rebuild, list every trigger the change touches (boot signal ordering, persisted-cache reads) and fix them in the same pass; ask where a new step belongs in the existing pipeline during the plan gate.

### 2026-10-31 — THE HOME DECK + CLEAR GLASS + STARTUP ANIMATION ROUND (three switchable home layouts, the app-wide clear glass, six startup variants; the Microsoft To Do/Calendar web panels were added but the user told the next round to ignore them)

The Home page became a layout-switchable deck over the SAME card nodes (command / timeline / focus, chosen in Settings → Appearance), every page panel adopted the Reports panel's real rendered glass (transparent + 16px blur — its two-colour background declaration never painted), and five startup animations plus "None" were built around the actual MST monogram, previewable in Settings. The Microsoft To Do/Calendar web panels (two hidden windows, separate accounts) were added, then explicitly excluded from the follow-up verification. Real cost $0.152338 / 97 steps / 96.5% cache hit, user-supplied.

**WENT WELL (follow these):**
- COST: the plan gate posted all four reports as per-report blocks and collected five design decisions in ONE question call, so no code was written before the fork was settled. The three layouts RE-HOME the existing card nodes instead of duplicating the ~400-line card builder — the single biggest saving of the round. The Microsoft feature landed as a self-contained service + renderer pair, so the review pipeline was never touched. One build per source state, one commit, one push.
- SPEED: reads and edits were batched into parallel calls; the syntax checks for five files ran in one call; the report-status flips, contract row, architecture row and handbook row landed with the code, not a separate round.
- RECORDED-LEARNINGS EFFECTIVENESS: the "same nodes, one behaviour" design came straight from the no-silent-removals and one-surface lessons; the "new chat" rule produced a complete, paste-ready hand-off the moment the user signalled it, instead of leaving half-finished work.

**COULD HAVE BEEN OPTIMIZED (fix this):**
- COST: (1) A four-string `img.src` fix was done with `Get-Content -Raw` + `Set-Content`, which DECODED the whole 1 MB `renderer/js/renderer.js` with the ANSI codepage and rewrote it as UTF-8 (BOM) — 1,171 mojibake matches, the diff ballooned to 1,361 lines, and recovery needed a backup, a CP1252 round-trip and a verification pass (~5-6 requests). (2) A second full build was required because that fix landed after the first build. (3) Several CSS regions were read in separate small bash calls that could have been one range read.
- SPEED: the encoding recovery (backup → assess recoverability → round-trip → verify → re-check syntax and diff) was the slowest serial step of the round, and the second build added another ~60-90 s.
- RECORDED-LEARNINGS EFFECTIVENESS: the existing trap "NEVER PATCH A JS FILE WITH POWERSHELL STRING REPLACEMENT" was loaded and still violated, because the change looked like "only four identical strings" — exactly the rationalization the rule exists to stop. A trap aimed at "string replacement" did not obviously cover "read the whole file and write it back", so the structural fix is a new TOP TRAP that names the round-trip explicitly AND a §0b rule: any change to a source file, however small, goes through `edit` or a Node script with explicit UTF-8 — never a `Get-Content -Raw` / `Set-Content` rewrite.

THE MEASURE: ~7 avoidable requests of ~97 (7.2%): the encoding rewrite + recovery (~5-6) and the extra build (~1-2). Discipline: treat EVERY source-file change, even one string, as `edit`/Node-only; run `git diff --numstat` immediately after any scripted file write (a per-file count in the hundreds means the file was re-encoded, not patched).

### 2026-10-31 — THE HARNESS VERIFICATION + SPLASH REBUILD ROUND (Home deck, six startup variants; the timeline unaided-title miss) — real cost $0.467078 / 275 steps / 98.6% cache hit, user-supplied.

The Home deck was verified with the harness and screenshots: the tinted glass I had introduced was reverted to the transparent `blur(16px)` recipe, the Archive Quiz accent fill and focus rail were fixed, and the splash was rebuilt (logo + wordmark + loader + grid/aura + slab/portal). New `home-layouts.js` and `startup.js` cases cover every layout, empty state, a 45-card list, all six variants, Settings Appearance and restart restore. The user later found that in **Timeline** the Unaided column's cards have NO visible topic names — a defect the screenshots showed and the checks missed.

**WENT WELL (follow these):**
- COST: the final harness set was green in targeted runs (boot 5/5, home-layout 8/8, home-layouts 8/8, startup 3/3, settings 12/12, page-nav 10/10, models-ai-tab 8/8); the visual pass was driven by actually opening the screenshots, which caught the blank Archive Quiz card, the stretched focus rail and the sparse splash.
- SPEED: CDP `Page.captureScreenshot` replaced Playwright's slow screenshot; a test-mode splash hold removed the timing race; the side-aware rail helper unblocked every Settings/Page-Nav case in one change.
- RECORDED-LEARNINGS EFFECTIVENESS: the harness-findings approval gate was applied for the final test decision; the "same card nodes" design kept all three layouts consistent; the new screenshot cases made the previously invisible states checkable.

**COULD HAVE BEEN OPTIMIZED (fix this):**
- COST: (1) SIX harness calls were killed at 120s because the shell `timeout` parameter was omitted; each partial run wasted an app launch and several requests. (2) TWO `Get-Content -Raw` + `Set-Content` rewrites on test files produced mojibake and needed a repair pass — the loaded trap named "source files" and did not feel applicable to test files. (3) ~9 rebuilds chased splash-capture timing before CDP screenshots + a test-mode hold solved it. (4) A broad tinted-glass restyle was applied and then reverted after the user saw it — the screenshots should have been shown BEFORE changing the shared panel recipe. (5) The layout cases asserted card counts, lane geometry and menu buttons but never that each card's `.topic-name` was present and visible, so the Timeline/Unaided blank-title bug shipped.
- SPEED: the six dead harness runs and nine builds were the wall-clock cost; batching the Home/splash changes into one build before verification would have removed several cycles. The app's boot-time Stage 1/PDF work also made every action slow, which should be accounted for when sizing test budgets.
- RECORDED-LEARNINGS EFFECTIVENESS: the encoding rule was loaded and still rationalized away because the files were "only tests" — the structural fix widens it to EVERY text file and names `Set-Content` explicitly. The visual-review rule said "open every screenshot" but did not say "verify the content rendered, not just the frame"; a layout check must assert the visible title. Finally, "New Chat" was read as cancelling the lessons write; the user corrected that — the hand-off paragraph is the last WORK output, but the lessons/ledger write is mandatory.

THE MEASURE: ~15 avoidable requests of ~275 (5.5%): six timeout-killed harness runs, two encoding repairs, several redundant builds, and the tinted-glass revert cycle. Discipline: pass an explicit shell timeout and split harness runs under two minutes; use `edit`/Node `utf8` for EVERY text file; assert a visible title on every card in every layout; show a shared visual change before applying it; and write the lessons even after "New Chat".

---

## 2026-11-01 — THE STAGE 1 PACK MOVES INTO THE TRACKING DOC (the 18:44 follow-up): a freshness key that needed the file's CONTENT

**GOAL:** the leftover from the boot resource-storm round — the automatic Stage 1 pass read ~908 MB of slide PDFs on EVERY start, purely to check whether each topic's saved question pack was still fresh.

**WHAT SHIPPED (one code commit `6dc1b22`; this is the rules commit):** the pack is stored in the topic's tracking doc (a FIFTH fence, ```stage1-questions```); the freshness key is a cheap slide path+size+mtime signature (one stat per deck, no PDF); opening a Stage 1 lecture is READ-ONLY; a one-time migration (39 packs) moved AND re-keyed the existing packs with a backup and proved idempotent (second run moved 0).

**WENT WELL (follow these):**
- COST: the whole code layer landed in ONE batched pass (renderer 5 edits, file-organizer 7, main.js 4, preload 1) with `node --check` + a dangling-reference grep + `git diff --numstat` in ONE call; the guard case was written to fail at HEAD and proven non-vacuous; the migration was dry-run before the real run. The user's plan-gate question ("why not save them in the tracking doc?") arrived BEFORE any edit and improved the design at zero cost — the answer was evidence-backed (I had already traced that the MAPPING pass was cache-first and the QUESTIONS pass was the only offender).
- SPEED: reads were batched (one grep/read turn per decision point); the migration ran in seconds; ONE `npm run dist`. The pre-existing `user-notes` stale pins were PROVEN at HEAD with a throwaway `git worktree` rather than guessed — no wasted repair.
- RECORDED-LEARNINGS EFFECTIVENESS: the never-`Get-Content -Raw`/`Set-Content` rule held (every source edit was `edit`; numstat showed targeted sizes, no re-encode). The "prove a stale pin at HEAD" trap paid off immediately. The plan-gate (§0e) averted a design the user would have corrected later.

**COULD HAVE BEEN OPTIMIZED (fix this):**
- COST: (1) FOUR failed indentation `edit`s — leading whitespace at the START of oldString/newString is silently trimmed, so `"  // x"` matched `"// x"` and the edit no-op'd with "identical". The fix: NEVER start an anchor with indentation — include the preceding line. (2) The FIRST migration moved the packs but kept their OLD page-count key, so all 39 would have read stale and regenerated; caught only by reading a migrated doc's key. Built into the SAME pass now. (3) One `glob` on `Course_Files/**/*Tracker.md` returned nothing (the folder is gitignored) — a `Get-ChildItem` found the doc in one call. A gitignored USER folder is reached with the shell, not `glob`.
- SPEED: the migration ran two real passes (move, then re-key) plus a dry-run; one pass with the re-key built in = one fewer full-doc rewrite and one fewer backup set. Wall-clock: ~3 min, dominated by `npm run dist`.
- RECORDED-LEARNINGS EFFECTIVENESS: the "never shorten an anchor" and "re-read before quoting" traps were followed, but the LEADING-WHITESPACE trap was not recorded and cost four failed edits — recorded now. The root cause ("a freshness key must not need the content") had been noted in the hand-off only in prose; it is now a TOP TRAP and a §0b rule so the next session sees it as an operating rule.

THE MEASURE: ~5 avoidable requests of 47 (≈11%): four indentation no-op edits, one wasted `glob`, and the second migration pass. Discipline: an anchor never begins with whitespace (include the preceding line); a migration that changes a key recomputes it in the same pass; reach a gitignored user folder with the shell, not `glob`.

## 2026-11-01 - THE CPU-STORM ROOT-CAUSE ROUND

THE REPORT: the app was holding >30% CPU and slowing other apps. The user also
believed preloads were no longer saved between restarts, and said both problems
started with today's mods.

WHAT WENT WELL
- COST: the whole fix was delivered as FOUR asserted patch scripts (34 + 6 + 5
  + 1 replacements) that each validated every anchor and aborted BEFORE writing
  when one drifted - the CRLF failure cost zero writes and zero rework, and the
  small diffs (64/4/97/8 lines) proved no whole-file re-encoding.
- COST: one guard case extended (not a new file), and its non-vacuity proven
  against a HEAD worktree (11 failures at HEAD, ALL_PASS on current) instead of
  assumed.
- COST: the boot-persistence question was answered by REPEATED RESTARTS and a
  doc-hash comparison, not by reasoning - which is what exposed the real cause.
- SPEED: the app-free source guard suite was run once for regressions, and the
  three unrelated failures were proven pre-existing at HEAD in one worktree run.
- RECORDED-LEARNINGS EFFECTIVENESS: the "no silent removals" and "re-read the
  region before anchoring" habits held; the stale-pin rule (update a pin the
  same commit as the change) was applied to performance-boot check 1, which the
  change had invalidated.

WHAT COULD HAVE BEEN OPTIMIZED
- COST: MY OWN GUARD CAP, TWICE. The new guard extracted the pass with
  slice(+2600) - too short, so a correct function read as failing - then
  slice(+4200) - which spilled into the NEXT handler and falsely reported "the
  scan handler reads a file". Two extra requests, both self-inflicted, both
  already warned about in the traps list. The fix (bound by '\n});') should have
  been the FIRST form.
- COST: MY OWN ANCHOR SHAPE. The first patch script asserted 22 anchors with
  \n in a CRLF file and indentation-only needles that matched deeper-indented
  lines as substrings; both failure modes are already in the traps list. The
  script aborted safely (no damage) at the cost of one request.
- COST: THE FIRST BUILD WAS AIMED PARTLY AT THE WRONG TERM. The storm was
  attributed to the deck render (the mod's obvious suspect) before any
  per-process measurement; after the rebuild and a per-process sample, the boot
  spike was shown to be dominated by the GPU process (glass painting) and main
  doc parses. A per-process sample BEFORE the first fix would have redirected
  that build.
- SPEED: the fix was split across two rebuilds (render/scan, then log+preload).
  Batching every root cause found in the measurement into ONE rebuild would
  have saved one build+measure cycle.
- RECORDED-LEARNINGS EFFECTIVENESS: the traps list was READ but the CAP and
  ANCHOR traps were not applied at the moment of WRITING code - they are
  diagnosis-shaped, not prevention-shaped. Tightened into §0b rules 15 and 16
  so the first form is the correct one.

THE MEASURE: roughly 3 avoidable requests of 82 (about 4%): the two
guard-cap retries and the first-patch-script anchor abort, plus one avoidable
build cycle from attributing the storm before measuring per process.

THE RESULT (measured, packaged exe, per-process + log correlation): idle ~2%
before and after; the boot spike 186-203% for ~15 s fell to ~150-200% for
~10-15 s; the 20-72% window that lasted ~30 s while auto-preload re-requested
11 topics every launch is GONE - 0 preload requests and 0 preload saves across
two restarts, with the 12 saved preloads honoured. Deck rebuilds at boot fell
~9 to 3 and the 58 per-topic Stage 1 IPCs (+ per-topic 1.7 MB doc reads) became
ONE batched stage1:scan. Remaining, honestly: the first ~10-15 s of every start
is still a spike, dominated by the GPU process painting the glass/deck (~80%
of it) plus a few full 1.7 MB tracker-doc parses in main - a one-time start
cost, not sustained, and a named follow-up (metadata-keyed parse memo).

REAL COST: $0.113727, 82 steps, DeepSeek V4.1 Flash, 94.3% cache hit
(user-supplied).

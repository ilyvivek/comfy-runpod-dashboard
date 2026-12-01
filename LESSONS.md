# LESSONS.md — dated lessons, the lessons index, TOP TRAPS, and KNOWN PROJECT FACTS (this dashboard)

This file is the read-on-demand home of everything this project learned the hard way:
the KNOWN PROJECT FACTS (reference facts to read before touching a feature), the
POST-MORTEMS (why the operating rules look the way they do), the dated lessons, and the
TOP TRAPS. It belongs to the Comfy RunPod Dashboard only. The Medical School Tutor
lessons log (`.roo/rules/01-mst-behavior-lessons.md`) is a different app's record and is
NEVER read from or appended to here.

It is NOT auto-discovered — not every task needs it. Open it on demand: read the KNOWN
PROJECT FACTS section and the TOP TRAPS before touching a feature that has a recorded
fact or trap (the read-before-touch table in `AGENTS.md` §6a names exactly what to read
per feature). `AGENTS.md` carries only the current operating rules; the why and the
reference detail live here.

The close-out script (`node scripts/finish-retrospective.js`, §25.4) writes here in one
run: the dated entry at the bottom, one index line, the TOP TRAPS lines, and the ledger
entry. Append by hand only when the script cannot run.

## HOW TO WRITE AN ENTRY

Each dated entry carries: the round name, what shipped, what went well, what could have
been optimized (cost and speed), and the REAL MEASURE from the user's pasted usage block
(steps, input, cache-read, cache-write, output, reasoning, hit rate, dollars). Never
invent a number. A trap is written as one bold sentence in CAPITALS naming the failure and
the fix, with the date in parentheses — a future session must be able to act on it without
reading the whole entry.

### THE LESSONS INDEX (every dated entry, one line each
- **2026-12-01** - Reports round: NSFW censoring fix + boot-light honesty (7 OPEN reports implemented (ReActor NSFW boot patch incl. fast-boot re-patch, explicit models/nodes stages with the new 4th-light column, retry plan-card re-home, plan-image marks, result captions, toast position); 2 user-marked FIXED without implementation; analysis delivered for 3 reports. Build passed ALL MARKERS IN BUNDLE; commit d169436.)
- **2026-12-01** - PHYSIQUE REGRESSION - WORDING VS LEVER (Diagnosed and fixed the breast/physique regression in the LIVE guidelines; levers left untouched; real cost $0.368321 total over 105 steps across two models; cache read 25,409,920; hit ~94.4%)
- **2026-11-29** - REPORTS, FAVORITE-SAFE CLEANUP, PARALLEL MODEL CHECKS (Worked the OPEN reports as analysis only (no fixes approved for metadata/cost/speed). Added a standalone favorite-safe deletion script and ran it: 2,052 files (4.91 GB) to the Recycle Bin, 110 favorites intact. Parallelized the agent's per-model link checks, rebuilt the exe, and re-anchored 5 stale build markers so the bundle verifies.)
- **2026-11-29** - FAST BOOT MODE FOUNDATION (Shipped a session-scoped RunPod network volume (fill once, skip-setup pods), one race with ALL candidates, live per-DC GPU stock, dual score universes, and fixed six live failures the first tests exposed)
- **2026-11-29** - Creative standard, experiment loop and design output blocks (Unified frozen-moment creative standard + batch-spread range rule (no quotas); open experiment loop with confirm rounds and close-time write-up; two JSON design blocks (collapsed concepts accordion + per-image cards) rendering on fence close and never removed; removed the multi-figure fear line; dropped the model rationale; merged the plan status line.)
- **2026-11-28** - REPORTS BATCH: RACE SCORES, CARD GPU TIMING, PLAN INDICATOR, FREEZE, BOOT OVERLAP (Six reports fixed: corrected-score column in race table (M1), no GPU label until race winner (M2), plan run line waits for all image downloads with per-image status only (M4), mid-stream plan-refresh abort (M5), frame-batched stream render (M6), backgrounded custom-node installs (M9); exe rebuilt with all markers; commit 520ccff; user verification pending.)
- **2026-11-28** - Verification sweep, retry cleanup, random piercing style (Ran the pending-verification pass; promoted 8 reports, marked Retry failed GPU a Verified Failure, fixed the failed-launch Retry to clear the generation panel, and made the nipple-piercing style a random ESSENTIAL choice. Rebuilt the exe.)
- **2026-11-28** - PREFERENCE RECORDING REVIEW 2026-11-28 (Reviewed how a ~100-item preference list was recorded into dist/assistant_guidelines.md; added missing liked items (two-women sensual kiss, just-married kiss, airplane, pool-in-a-jet, Indian, doctor), made the extreme close-up a volunteered [OCCASIONAL] framing, kept the agent's cinematic Broad theme and added the user's verbatim movie line, and moved trans-cis porn from Broad themes to [OCCASIONAL].)
- **2026-11-28** - Open reports round 2026-11-28 (Implemented 9 open reports: whole-conversation cost projection, mandatory per-subject gaze, GPU race keeps highest score, clean retry (clear jobs + freeze card), billing-start timer reset, autofix toggle default-off, single race table, faves-folder mirror; plus a standalone one-time faves copy script. Exe rebuilt, all markers in bundle; committed 3a4e8a3 + c302188.)
- **2026-11-28** - OPEN REPORTS ROUND 2026-11-28 (Shipped the deliberate-pod-stop fix (no AI self-correct on user stop/Retry/failsafe), instant boot-failure banner, inline LoRA strengths in the plan card, GPU race results table, and the Show All GPUs button; confirmed open-questions and saved-references already implemented; diagnosed pod failures and speed (the ~21 GB boot model download dominates, not bad nodes).)
- **2026-11-27** - VARY HEAD ORIENTATION AND GAZE; ANCHOR HEAD-IN-FRAME (Found and removed the instruction cause of the every-image camera-facing pose; head-in-frame kept, face free to turn; verified present in the parallel rebuild.; real cost 0.072412 USD / 35 steps / 95.6 percent cache hit)
- **2026-11-27** - REPORTS PENDING-VERIFICATION PASS (Verified all seven PENDING reports to FIXED from live log and on-disk evidence, gave two TRACKING verdicts WORKING, and changed no code; real cost $0.029652 / 19 steps / 93.5% cache hit)
- **2026-11-27** - REPORTS ROUND: BLACKLIST + STALL WINDOW REMOVAL, RETRY BUTTON, GPU LOGGING (Removed the model blacklist feature and the pod-side slow-download stall window (kept URL repair and the GPU blacklist), added a failed-launch Retry button and VRAM/price launch logging, fixed current-generations image deletion, flipped 5 implemented reports, and added a rule that a report's fix is not done until its status flips.)
- **2026-11-26** - Plan-refresh gate: refuse pod/billing plans built on stale pod/queue state (Gate added in chat + agent-loop assemble (one corrective round, then refusal); trigger relaxed to accept the read anywhere in the turn; real cost $0.131411 / 52 steps / 94.6% cache hit)
- **2026-11-26** - Open-question edit shape: move the fix from dead code to the live Tier-0 prompt (The AI emitted 26 open-question removals as find/replace, so every card was malformed and nothing saved; the shape now lives in the live Tier-0 prompt and the exact model-append tokens are named. Removals applied; fix committed and build-verified (pending user verification).)
- **2026-11-26** - LoRA creation: face swap, plan format, and training fixes (Fixed the LoRA-creation workflow end to end: ReActor deps + per-family model folders, reswapper_256 + CodeFormer restore, generate_training_set/train_lora as plans, reference-image metadata lookup, character attributes/form, attractiveness prompts, original-image default, in-chat training card.)
- **2026-11-26** - AGENT-DRIVEN LORA CREATION (Added agent-driven LoRA creation: train_lora + generate_training_set (live Tier-0), per-image captions, a LoRA-creation knowledge section, a permanent character architecture (identity = trained LoRA), piecewise stages + resume, and a build-verify marker pass.)
- **2026-11-26** - MULTI-POD LORA TRAINING + TRAINING-POD BOOT FIX (Each LoRA training run now owns its own pod so many run alongside the one generation pod; the training UI moved to the Characters page; the training pod's ComfyUI boot crash (old PyAV) is fixed and verified; the trainer still exits code 1 and its log is now captured for the next session.)
- **2026-11-26** - SIX-CONCEPTS-PER-IMAGE: CONTRADICTION, EXEMPTION, PREREQUISITE (Three more instruction-only iterations on the six-concepts-per-image rule: removed a self-contradiction I had introduced (six written out vs show only selected), exempted the write-out from the SPEED FACT / Speed discipline / WRITE EACH THING ONCE, and made it a prerequisite (no selected concept until the six for every image are written). Rebuilt and committed each time; the last full run wrote concepts for all five images.)
- **2026-11-25** - THE JEWELRY SEASONING ROUND (The seasoning round fetched only four named sections, so any [OCCASIONAL] preference stored elsewhere was invisible when seasonings were drawn; a new guidelines_occasional fetcher now returns EVERY [OCCASIONAL] line in the file in one fetch, and the jewelry then rendered with no nudge.; real cost USD 0.167341 / 58 steps / 95.5% cache hit)
- **2026-11-25** - GENERATION DEAD-TIME SPEEDUPS (warm-pod model cache fills on a clean check; per-pod node-schema and sampler-enum caches; bootstrap starts the model downloads before the ComfyUI fetch; real cost 0.218644 USD / 59 steps / 91.1 percent cache hit)
- **2026-11-25** - VIEWER STRIP REQUEST FLOOD (The viewer no longer builds the thumbnail strip while it is hidden; it renders only a window of 40 previews either side of the current image and sets loading before src. The gallery grid got the same loading-order fix. The newest image now paints in seconds instead of minutes.)
- **2026-11-25** - REPORTS VERIFICATION AND THE SIX-CONCEPTS-PER-IMAGE MANDATE (Verified the pending reports (six flipped to FIXED on live evidence) and fixed the six-concepts-per-image rule in two instruction-only passes: first made it register, then required the six written out one line each with a discard line and forbade doing it mentally.)
- **2026-11-25** - THE DEAD-CODE post_title ROUND (Plan-card names and CivitAI titles came from a mandate in dead code; moved post_title into the always-sent Tier-0 and hardened the card name parser; real cost $0.116133 / 65 steps / 97.6% cache hit)
- **2026-11-25** - OPEN-REPORTS ROUND - hardcore expectation + result-card images (Added the clause 'and hardcore sexual content, not only softcore posing' to the round-1 concept-pass expectation in 6 places; fixed the Current Generations result card (append to a connected container, re-scroll on image load, thumb/full/retry fallback, cache-buster) and a dead panel CSS selector. Commit 2d1d4f8; exe verified ALL MARKERS.)
- **2026-11-25** - THE ATTACHMENT OVERHAUL (Built the chat-attachment overhaul: + nested menu, tray with chat-unique numbering that moves into the sent message, vision warning re-evaluated on model switch, multi-image saved references as ONE attachment, save-from-viewer on top, gallery picker; removed audio muxing; restricted reference uses to those actually supported (Krea-2 image uses + MiniMax H3 video uses).)
- **2026-11-25** - Reasoning logging, auto-launch, broad-themes review (Reviewed post-fix generations (batch now spans the broad themes); added full per-round reasoning logging and app auto-launch after rebuild.)
- **2026-11-25** - THE IMAGE-DISPLAY ROUND (Stopped the background gallery refresh; made the outputs, thumb and metadata endpoints non-blocking; result cards load at once; the viewer resolves one image and shows a 1280px preview. Exe rebuilt (ALL MARKERS IN BUNDLE), committed 6850b52.)
- **2026-11-25** - THE REPORTS ROUND - GALLERY THUMBNAILS, PERSISTED ENDPOINT, SETTINGS WARNING (Implemented all 5 open reports: cached gallery thumbnails + paged rendering (fixes image-display lag and WebView2 CPU), server-side persistence of the model+endpoint selection (fixes the first message racing to an unselected provider), a Tier-0 settings rule + a plan-card missing-settings warning, and no default report priority. Exe rebuilt ALL MARKERS IN BUNDLE; pushed 6aa06d3.; real cost USD 0.076668 / 46 steps / 98.4% cache hit)
- **2026-11-25** - BROAD THEMES + CONCEPT VIBE (Added a Broad themes list (fetched in round 1) that steered the concept pass into real explicit acts without a menu; added the seasoning vibe-fit and concept-vibe rules; tried and reverted a 'story moment' change; added a refusal rule for too-specific Broad themes additions; updated the tracking report and filed a six-concepts-per-image report.)
- **2026-11-25** - TASTE AS SEASONING (Moved the built-in AI's taste to a late seasoning round in its own fetch, made the concept pass per-image and treatment-diverse, added a two-part concept walkthrough, and removed the exploration/known-like rule.)
- **2026-11-25** - KREA-2 VAE NEVER-AGAIN CLEANUP (The AI invented the filenames krea2_vae.safetensors and ae.safetensors; their 404s were auto-recorded as never-again and then hid the whole Krea-2 VAE route from the AI. Removed both bogus entries plus the junk recipe record, and named the real image VAE file in the knowledge.)
- **2026-11-24** - REPORTS ROUND - EQUAL-WIDTH CHATBOX + GENERATIONS PANEL CLEAR BUTTON (chatbox and Current Generations share one width; chatbox stays centered when the panel is hidden; new panel Clear button; real cost $0.057189 / 52 steps / 99.2% cache hit)
- **2026-11-24** - Long-video scenes: card-sized pieces, per-piece download, audio fade, scenes + still gate (Pass 1 user-verified (continuous 6-piece clip, audio fade works). Pass 2 scenes shipped but not yet user-verified.)
- **2026-11-24** - LONG VIDEO: SAVE EACH SEGMENT, JOIN LOCALLY (A 30-second H3 clip was lost after the whole clip rendered: one graph held all 744 frames for a single final encode, the pod died there, and the app failed the run on one 502 and deleted the pod. Each segment is now saved as its own mp4 on the pod and joined into one file on the user's computer; the result fetch retries and finished segments are rescued from the pod disk. User verified with a 15-second run (3 segments joined into one 15.53 s mp4).)
- **2026-11-24** - MINIMAX H3 SEGMENT FALLBACK FIX (A 30s clip is six chained segments with one reference node each; the fallback converted only the first, so node 250 still received the rejected ref_image_1. The rewrite now converts every node in place and keeps each segment's own frame-0 chain, and the VRAM pre-flight judges one segment instead of the whole clip.)
- **2026-11-24** - THE REPORTS PANEL ROUND (Reports rail button, creation form with screenshots, searchable list, a dedicated reports file in the app data store, adapted AI reporting rules, and a verified exe rebuild; real cost 0.065478 USD / 53 steps / 91.7% cache hit)
- **2026-11-24** - THE MODS-BATCH ROUND - PANEL MOVE, VIDEO RECIPES, REFERENCE SHEETS (Moved the plan, generation and result cards into a Current Generations side panel and restored the queue; added video recipe sidecars and viewer metadata; added the approved reference-sheet composition; fixed plan value-field aliases; rebuilt the exe with all markers verified.; real cost $0.112633 / 158 steps / 96.5% cache hit)
- **2026-11-24** - MINIMAX H3 REFERENCE PICTURE FALLBACK (Node 21 failures traced to two wrong picture-input shapes; the adapter now uses the pod's autogrow slot only when the schema lists it and otherwise falls back to the proven first_frame graph. A 121-frame video completed and the pod auto-terminated.)
- **2026-11-24** - Long H3 video: real segmentation and the stall diagnosis (Sized long H3 clips on resident weights + working set + headroom so they actually split, exempted video canvases from the 2MP image minimum, HEAD-verified real model sizes; the earlier stalls were a tight-carded H3 init crossing the 120s watchdog.; real cost \.275674)
- **2026-11-24** - Civitai upload investigation (Verified legacy Civitai REST upload is dead; MCP upload+create_post cannot attach models (strict schema); confirmed only the real civitai.com web form can attach models. Handed off to new chat: build a TamperMonkey bridge driving the logged-in Chrome in background + one-time manual recording pass.)
- **2026-11-23** - THE MODS NOW BATCH (Implemented the Now: mods - image-viewer preload and inline image menu (already committed in a39d39a), queue-panel scroll, and AI instructions: state video params, auto image-to-video first frame (generation-queue bridge), app/pod state always the last fetch, seed fixed for variable tests but changeable to stress-test a liked result. Exe rebuilt (ALL MARKERS IN BUNDLE); code committed 3dfd605. Reported the To verify audits; Mods_to_make.md reorganised but left uncommitted.)
- **2026-11-23** - Approve-All skip fix + open-questions edit-shape (Stopped Approve All silently skipping open-question and model-append cards; accepted op append; tightened the open-questions edit-shape rule; manually applied the three lost experiment edits.)
- **2026-11-23** - IMAGE-TO-VIDEO FROM GENERATED IMAGES (the animate button and the reference recipe bridge, both verified in the app; real cost $0.199394 / 86 steps / 93.7% cache hit)
- **2026-11-23** - GUIDELINE MEMORY-WRITE HARDENING (Fixed 2 untagged affinity lines; added a taste-tier rule to both guidelines files + Tier 0 and a non-blocking guideline write-time validator; rebuilt+verified the exe; manually re-applied the dropped open-questions edit.)
- **2026-11-23** - MINIMAX H3 VIDEO QUALITY + SPEED (Prefer the nvfp4 text encoder (quality confirmed comparable). Align the hand-built MiniMax video graph with Comfy-Org's official t2v template: res_multistep/simple sampler, frames snapped UP to the 17k+5 grid, LoRAs applied model-only, audio VAE + VAEDecodeAudio muxed into VHS_VideoCombine's audio input; MiniMax default canvas 864x480; add the official 4-step turbo LoRA. Exe rebuilt, RESULT: ALL MARKERS IN BUNDLE. Pending user verification.)
- **2026-11-21** - Realism & experiment engineering round (2026-11-21) (Root-caused the realism decline (template collapse + reduced experiment fetch set + half-applied recordings), shipped the photograph-first prompt skeleton, made experiments run as normal generation plus one variable, added record-everywhere rules, and set the 12-step settled default.)
- **2026-11-21** - RUNPOD REST V1->V2 MIGRATION (v1 retired 2026-11-15) (App migrated to api.runpod.io/v2; live-verified template round-trip; user's 7-image run succeeded; exe rebuilt + pushed 22472bf; real cost .046493 / 47 steps / in 587,587 / out 26,883 / reason 58,571 / cacheR 6,685,184 / cacheW 0 / hit 91.9%)
- **2026-11-07** - REUSE-POD PLAN OMITTED TEXT ENCODER + VAE (Experiment plan on a running pod queued only diffusion+LoRAs; app 409'd missing text_encoders/vae and self-correct gave up searching. Added instruction-first rules: reuse does not skip model setup, and re-queue missing TE/VAE via add_model.)
- **2026-11-07** - REUSE-POD PLAN OMITTED TEXT ENCODER + VAE (Experiment plan on a running pod queued only diffusion+LoRAs; app 409'd missing text_encoders/vae and self-correct gave up searching. Added instruction-first rules: reuse does not skip model setup, and re-queue missing TE/VAE via add_model.)
- **2026-11-07** - ALWAYS-LOADED CONTEXT GUARD (MST PORT) (Port _verify_rules_size budget guard into the close-out; no rebuild (rules-only); real cost .169063 / 36 steps / 90.0% cache hit)
- **2026-11-07** - KREA-2 VIDEO-VAE CRASH ROUND 2 (instruction + fetch flag) (19:28 generation crashed on the video VAE despite the existing rule. Added pick-time KREA-2 IMAGE VAE RULE to assistant_knowledge.md + a loud VIDEO-FORMAT VAE warning in the model-search renderer (context_fetchers.py) + a build-verify data-file marker. Exe rebuilt ALL MARKERS IN BUNDLE, commit 551c911 pushed. Pending user verification.)
- **2026-11-07** - ComfyUI not-launched diagnosis (node pip-install variability) (Diagnosed: ComfyUI did not launch because the bootstrap gate waits on a backgrounded pip install that ran slow on this node; same model set/bootstrap as 2 prior fast runs today. Read-only.)
- **2026-11-07** - KREA-2 GENERATION FIXES (VIDEO-VAE + LIVE-DL AUTH) (Fixed AI picking the video VAE for Krea-2 and the live-download Bearer-header gap on resolved Xet CDN URLs; exe rebuild interrupted, pending)
- **2026-11-07** - BEHAVIOR RULES RESTRUCTURE + MST-STYLE ADOPTION (Split operating rules from facts/post-mortems into LESSONS.md; adopted 9 MST-style behavioral rules; fixed the §22/§23 harness-commit inconsistency; verified tracking data is fully separate from MST)
- **2026-11-02** - THE PART 2 MIGRATION CLOSE-OUT (ported the MST cost/quality behaviors into the dashboard's own rules; deleted six dead MST scripts; ignored the ledger backup))

<!-- The close-out script inserts each index line directly under this anchor. -->

### TOP TRAPS (the compact form of the lessons log
- **UTC-vs-local timestamps misread as a stale process**
- **fast-boot gate skips clone-block patches so idempotent patches need an else-branch re-apply**
- **A LEVER BUMP DID NOT FIX THE BREAST SIZE - logged jobs at breast_size 3.0 still rendered small while a 2.5 job was the best result; the wording was the lever (2026-12-01)**
- **THIN HOOP PIERCINGS RENDER AS NOTHING - the DEFAULT BREAST SHAPE rule described the hoop as thin, so only thick-gauge barbells rendered; word both styles thick-gauge (2026-12-01)**
- **DISABLING A MANDATORY INSTRUCTION DELETES THE CUES ITS TEXT SUPPLIED - the removed body baseline carried large natural supple breasts, curvy muscular gym and hourglass; deleting it dropped chest size and build consistency (2026-12-01)**
- **A BUILD ENDING 'N MARKERS MISSING' IS USUALLY A STALE MARKER, NOT A STALE BUNDLE - grep the current source for each failing string, re-anchor or remove it, then re-run verify_built_exe.py against the existing exe; the bundle is often already correct (2026-11-30: 5 context-fetcher markers whose rules a previous session had reworded).**
- **A CONCURRENT WRITER'S UNCOMMITTED HUNK IN THE SAME MODULE MUST NEVER BE COMMITTED - stage explicit paths only, and omit any such file from the close-out --files list (2026-11-30: use_default_models WIP in backend/agent_loop.py during the build).**
- **A USER-DATA DELETION SCRIPT MUST DEFAULT TO PREVIEW, DELETE VIA THE RECYCLE BIN, PROTECT FAVORITES FROM BOTH THE JSON AND THE MIRROR FOLDER, AND RE-VERIFY EVERY FAVORITE AFTERWARDS (2026-11-30).**
- **POWERSHELL 5.1 MEASURE-OBJECT -Property with a scriptblock FAILS on nested JSON fields - aggregate nested usage data with a temp Python script instead (2026-11-30).**
- **Generated bootstrap runs under set -u: one undefined  aborted the whole pod setup silently, pods sat at 'Preparing pod' with zero downloads**
- **A fatal pip wait plus a persistence marker gated on pip left the volume unmarked, so every next pod re-downloaded 21 GB**
- **Deleting a fast-boot volume on a DC hop threw away downloaded models; retire it per DC and reuse it**
- **Rejection trials from a race must be deduped per session per DC (300 trials from one drought drove a DC score to 0.003)**
- **Never invent provider data-center ids; take them from the provider's own error/catalog**
- **STATE A PROCESS PRINCIPLE, NEVER A LIST OF CONTENT OPTIONS OR A QUOTA, WHEN THE USER ASKS FOR A GENERALIZABLE RULE**
- **CONFIRM A REPORTED ERROR IN THE APP'S OWN LOGS BEFORE 'FIXING' IT - it may come from the coding agent, not the app**
- **A DONE EVENT'S reply CARRIES ONLY THE LAST ROUND - never re-render the accumulated stream segments from it or earlier blocks pop and vanish**
- **A SPLICE EDIT CAN SILENTLY CONSUME A BUILD-VERIFY MARKER SOURCE LINE (pip-overlap TIMING echo died under the node-bg splice, surfaced only as STALE BUNDLE after the build)**
- **BUILD-VERIFY FAILURE: READ THE MARKER NAME BEFORE DELETING THE BUILD DIR**
- **THE NEWEST EXE IS UNVERIFIED UNTIL A GENERATION RUNS ON IT - compare the run timestamp with the build time, not the report date**
- **AN OCCASIONAL ITEM MEANS THE MODEL MAY DRAW NONE - anything wanted on EVERY image must be ESSENTIAL, and a mandatory RANDOM choice must be the stated exception to fit-the-scene**
- **AN ITEM THE USER WANTS VOLUNTEERED NEEDS ITS OWN [OCCASIONAL] LINE - recording the extreme close-up of breasts only as an exception inside the [ESSENTIAL] head-in-frame rule lets the AI do it when asked but never offer it (2026-11-28)**
- **RECORDING A LONG PREFERENCE LIST: VERIFY EACH SPECIFIC ITEM SURVIVED - a named animal plus matching eye colour was generalized to 'any species, never one specific animal', and 'two women kissing' was dropped entirely (2026-11-28)**
- **THE Broad themes LIST IS FOR SUBJECT-MATTER TERRITORIES - tone and quality items (something really funny; high-budget cinematic quality) are a mismatch that dilutes its purpose (2026-11-28)**
- **Retrying a failed launch without clearing the failed run's queued jobs double-enqueues them (the queue persists across terminations) - clear them first**
- **A reworded AI-facing string quoted by a build-verify marker needs the marker updated in the same pass**
- **The endpoint picker's per-request est figure is useless for cost awareness - whole-conversation cost needs a conversation id sent with every turn**
- **A POD TERMINATED ON PURPOSE MUST NOT TRIGGER THE AI SELF-CORRECT - record a deliberate-terminate timestamp and check it in the generation queue AND the agent loop (2026-11-28)**
- **THE 3-MIN POD FAILURES ARE THE BOOT MODEL DOWNLOAD (~21 GB), NOT BAD NODES - on community nodes it crosses the 180 s score mark and the user often terminates right after the warning (2026-11-28)**
- **AN IN-APP BANNER WHOSE FLAG IS SET AFTER ITS OWN BLOCK LAGS ONE EVENT BEHIND THE TOAST - set the flag before the block (2026-11-28)**
- **THE CAMERA-FACING IMAGE BIAS: an [ESSENTIAL] face-visible rule plus a describe-the-face-to-hold-the-head-in-frame method note plus a catchlight-in-both-eyes skeleton line force a front-facing posed subject on EVERY image; decouple head-in-frame from face-at-camera (anchor on the hair when the head is turned, always state the head placement), never by adding more rules (2026-11-27).**
- **THE VERIFY WALKER MISSES NESTED TUPLES: scripts/verify_built_exe.py _collect descends only ONE tuple level, so a marker whose string sits inside a list-of-tuples (e.g. PROMPT_SKELETON_CATEGORIES) is reported MISSING though it is bundled; recurse fully before trusting a MISSING verdict (2026-11-27).**
- **A VERIFICATION PASS CANNOT TRUST THE REPORTS FILE TO STAY STILL: the app or another session can rewrite a block and flip a status WHILE you verify, so scope to the blocks present at the FIRST read and never touch a block whose status changed under you (seen live 2026-11-27: a new OPEN report appeared and an OPEN report became PENDING VERIFICATION mid-pass)**
- **A REPORT'S FIX IS NOT DONE UNTIL ITS STATUS FLIPS - flip to PENDING VERIFICATION in the same task and re-read the file before ending (2026-11-27)**
- **THE POD-SIDE SLOW-DOWNLOAD WINDOW IS POPUP-ONLY AND PER-MODEL - the 180s boot budget and 5-min zero-byte auto-terminate are separate and stay (section 5a) (2026-11-27)**
- **A GATE THAT REQUIRES A LIVE-STATE FETCH TO BE THE LAST ACTION FALSE-REJECTS VALID WORK - require the fetch anywhere in the turn (2026-11-27)**
- **A FETCH ROUND THAT HITS THE 8-ROUND CAP IS STRIPPED AND NOT EXECUTED - do not count a stripped fetch as a fresh read (2026-11-27)**
- **A FIX PLACED IN ACTION_INSTRUCTIONS/SYSTEM_PROMPT IS DEAD CODE - the live prompt is TIER0_SYSTEM_PROMPT + request-type map + fetcher catalog + TIER0_SYSTEM_PROMPT_TAIL, so a shape fix there never reaches the model (seen live 2026-11-26)**
- **AN OPEN-QUESTIONS EDIT USES op/section/kind/text, NEVER find/replace - a find-shaped edit renders a MALFORMED card and silently saves nothing (26 removals lost, 2026-11-26)**
- **ReActor swap models live in PER-FAMILY folders - reswapper_256.onnx goes in models/reswapper/, inswapper_128 in models/insightface/; the wrong folder fails at the swap node with Model file not found (2026-11-26)**
- **ReActor's own requirements.txt OMITS onnxruntime, so the pack fails to import and ReActorFaceSwap never registers (2026-11-26)**
- **ComfyUI cannot list the insightface/reswapper/hyperswap/facerestore_models folders, so a job waits forever for a model that IS on the pod unless those types are in NON_LISTABLE_MODEL_TYPES (2026-11-26)**
- **A face swap rebuilds the face at the swap model's resolution and every face-restore model smooths the skin - the swap is the detail ceiling (2026-11-26)**
- **NEW AGENT ACTIONS MUST GO IN THE LIVE TIER-0 ACTION LIST (ACTION_INSTRUCTIONS/SYSTEM_PROMPT IS DEAD CODE)**
- **NEW KNOWLEDGE MUST BE A '## N' HEADING TO APPEAR IN knowledge_toc AND BE FETCHABLE**
- **AN ATTACHED IMAGE'S FILENAME IS NOT CARRIED INTO LATER TURNS - the agent guesses it and image_metadata returns empty; carry prior attachments forward**
- **A LARGE ATTACHED IMAGE SET MADE THE VISION PROVIDER 404 AND KILLED THE AUDIT - batch the audit**
- **REWORDING TEXT QUOTED BY verify_built_exe.py BREAKS THE BUILD - update every marker in the same pass**
- **ON A 'ComfyUI DID NOT BECOME READY' FAILURE READ dist/pod_logs/<pod>/.../comfyui.log FIRST - the pod-side log had the exact ImportError**
- **A SPAWNED SUBPROCESS'S EXIT MUST ALWAYS LOG ITS LAST LINES - a fast trainer failure was silently swallowed**
- **A BOOTSTRAP DEPENDENCY UPGRADE RUNS TOO EARLY AND A LATER pip INSTALL CAN UNDO IT - run the repair LAST, immediately before the service starts**
- **An edit that puts the reasoning requirement inside the 'in your visible reply' clause creates a self-contradiction the model quotes back - keep the six (reasoning) and the selected concept (visible) in separate clauses**
- **A rule the model CAN follow but sometimes skips is usually blocked by a CONFLICTING rule (brevity/speed), not by its own wording - find and exempt the conflict before rewording again**
- **The user can swap the model mid-session (deepseek -> glm-5.3-flash), which confounds any before/after comparison of the same wording**
- **AN [OCCASIONAL] PREFERENCE OUTSIDE THE SEASONING ROUND'S FETCH SET IS INVISIBLE AT SEASONING TIME - the round named only Genre/Mood/Composition/taste_profile, so the jewelry line in 'Subject & anatomy priorities' was never drawn until the user typed 'follow my jewelry preferences'; pull EVERY [OCCASIONAL] line with one fetcher (guidelines_occasional), never a fixed section list (2026-11-26).**
- **THE WARM-POD MODEL CACHE WAS FILLED ONLY INSIDE THE 'if missing:' BRANCH - a clean visibility check (the normal case after boot) never recorded the confirmation, so EVERY queued job re-ran the 4-38 s check; record the confirmed set on EVERY passing check (2026-11-26).**
- **THE BOOTSTRAP LAUNCHED THE MODEL DOWNLOADS AFTER THE ComfyUI TARBALL FETCH - start them right after apt (guard the tarball on main.py, make the git-clone fallback non-destructive) so the ~20 GB download overlaps the fetch and pip (2026-11-26).**
- **VIEWER STRIP FLOOD: renderViewerStrip built an <img> for every library item on every viewer open, even when the strip was hidden, and set loading='lazy' AFTER src (the browser ignores loading set after src) - so the browser fetched ~1485 previews at once and the just-generated image sat queued behind them for minutes (log: 102419 thumb requested 3.5 min after its card was added).**
- **HIDDEN DOM STILL FETCHES: hiding an element with the hidden attribute/display:none does NOT stop the browser downloading <img> tags inside it - only lazy-loading does, and that is defeated by the loading-after-src order.**
- **A RULE THE MODEL STATES BUT DOES NOT EXECUTE NEEDS A WRITE-OUT REQUIREMENT, NOT JUST A STATEMENT - the agent named '6 concepts per image = 30' then wrote five and claimed it did the rest 'mentally'**
- **The six-concept pass is PER IMAGE, never one shared pool for the whole batch**
- **Reports verification: the PNG image path is clean (0 404s) but the thumb URL is built for every output file including .mp4, so video tiles 404**
- **POST_TITLE WAS 0 IN EVERY PLAN BECAUSE ITS MANDATE LIVED IN DEAD CODE. The plan-card image names AND the CivitAI post title both silently fell back (the card to 'Image 1', CivitAI to the prompt's first words); the fix is to put a load-bearing AI rule in the ALWAYS-SENT Tier-0 (assistant.py TIER0_SYSTEM_PROMPT / _TAIL) or a fetched file, never in the dead SYSTEM_PROMPT/ACTION_INSTRUCTIONS block (seen live 2026-11-26).**
- **A BRITTLE 'Selected concept' PARSER SILENTLY FELL BACK TO 'Image 1'. The AI writes the name with a colon OR an em dash, singular OR plural, bold or not; a colon-only regex misses most of them.**
- **A build-verify marker quoting the exact instruction line you reworded fails the bundle gate - a '1 MARKER MISSING' result is a STALE MARKER, not a stale build; update the marker in the same pass (recurred 2026-11-25)**
- **A persistent build from a parallel session on the same repo can delete and recreate the exe in dist mid-task and collide on the _internal flatten - check background_process list before starting a build and after any 'exe missing' observation**
- **CLEAR THE BUILD LOG BEFORE WATCHING FOR THE TERMINAL RESULT LINE - a rebuild that reuses the same build_report.log lets the watcher read the PREVIOUS build's RESULT and return early (seen live 2026-11-25, twice).**
- **DO NOT REBUILD UNTIL THE WHOLE AGREED SCOPE IS DONE - a rebuild mid-scope forces a second build (seen live 2026-11-25, several times).**
- **KREA-2 HAS ONLY A POSE CONTROL LORA - thedeoxen publishes depth/canny/lineart/normal control LoRAs only for MOSS-Image and FLUX, so composition-only matching is impossible on the Krea-2 recipe (verified 2026-11-25 via the HF API).**
- **VIDEO USES MINIMAX H3, NOT KREA-2 - when trimming reference options to 'supported only', never strip the video options; video has its own model.**
- **ATTACHMENTS SENT THE FILENAME, NOT THE PIXELS - the AI could not see an attached image; the app must send the image bytes to a vision-capable model.**
- **A FEATURE REMEMBERED AS WORKING MAY NEVER HAVE EXISTED - verify code + full git history before believing it (the rebuild never launched the app)**
- **AN AI-BEHAVIOR LOG CAP HIDES THE CAUSE - a 4000-char reasoning cap plus logging only the final round made the model-selection reasoning invisible**
- **BLOCKING CPU WORK IN AN async def HANDLER FREEZES THE WHOLE SERVER - move the gallery scan, thumbnail build and metadata read to a worker thread, or one request stalls every other (2026-11-25)**
- **A BACKGROUND GALLERY REFRESH AFTER EVERY GENERATION IS WASTE - the result card carries its own URL; refresh the gallery only when it is on screen (2026-11-25)**
- **A RESULT IMAGE WITH loading=lazy AND NO onerror FALLBACK SITS AS AN EMPTY CARD - load it eagerly and fall back to the full file (2026-11-25)**
- **THE VIEWER'S INSTANT PREVIEW MUST NOT BE THE 360px TILE - serve a larger preview size or it looks soft while the full image loads (2026-11-25)**
- **FULL-RESOLUTION TILES ARE A CPU TRAP: a gallery that loads the full image for every tile (1484 outputs at 2-3 MB) both crawls and pins WebView2 at 30-40% - serve a small cached thumbnail and page the grid (2026-11-25)**
- **A RUNTIME-ONLY MODEL+ENDPOINT SELECTION RESETS TO AUTO ON RESTART AND RACES THE FRONTEND RESTORE - the first message goes out on a provider the user never chose (baidu/fp8 auto, then the wafer/us pin 0.4 s later); persist it server-side and load at startup (2026-11-25)**
- **A pool in the concept pass risks repetition - keep Broad themes BROAD (a lens, never a menu)**
- **A build-verify marker is checked only against its OWN module: a context_fetchers string placed in the assistant block always FAILs, and splitting a source line breaks any marker that spanned it**
- **A rule that makes the AI label each image against a pool (known-like vs exploration) forces that pool into the concept pass and causes repetition**
- **The AI designs concepts at the END of its reasoning, so fetch ordering alone cannot keep an early fetch out of the concept - verify with the log fetch rounds and the thinking position**
- **A HALLUCINATED MODEL FILENAME THAT 404s IS AUTO-RECORDED NEVER-AGAIN AND THEN HIDES THE WHOLE MODEL-FAMILY ROUTE - name the real file in the knowledge and clear the bogus entry**
- **CHATBOX WIDTH TIED TO A SIDE PANEL MUST BE TOGGLED ON EVERY OPEN/CLOSE PATH AND ON RESIZE - a class set in only one path drifts (2026-11-24)**
- **A TWO-CLASS CSS RULE (.assistant-panel.gen-open) BEATS A ONE-CLASS MEDIA-QUERY OVERRIDE REGARDLESS OF ORDER - repeat the compound selector inside the media query (2026-11-24)**
- **A companion binary (ffprobe) must never be assumed beside ffmpeg - derive the data from the binary you already require**
- **A LONG H3 CLIP RENDERED AS ONE GRAPH HOLDS EVERY SEGMENT'S FRAMES FOR A SINGLE FINAL ENCODE AND CAN KILL A 48 GB POD AT THE LAST STEP - save each segment as its own file and join on the user's PC**
- **ONE 502 FROM /history MUST NEVER FAIL A FINISHED RUN - retry the fetch and keep every finished part so a crash cannot discard the work**
- **A GRAPH FALLBACK MUST REWRITE EVERY NODE OF THE CLASS IT REPLACES - a long-video graph holds one reference node per segment, so converting only the first leaves the rest rejected (node 250, 2026-11-24)**
- **VIDEO VRAM PRE-FLIGHT MUST USE THE SEGMENT FRAME COUNT - judging a 6x124-frame job as one 720-frame pass made it look like 55.6 GB on a 48 GB card**
- **A BLOCK KEYED BY A GENERATED HEADING MUST KEEP THAT EXACT HEADING ON EVERY REWRITE - the stamp needs seconds plus a (2) suffix on a tie, or edit/delete silently address the wrong report and blocks glue together (2026-11-24)**
- **THE REPORTS FILE IS dist/Reports_to_make.md IN THE APP ONE DATA STORE - never merge it with Mods_to_make.md, never commit it, and never reformat the users words (2026-11-24)**
- **BUILD_EXE.BAT TASKKILLS THE RUNNING APP BEFORE IT BUILDS - confirm the app is closed and the log shows 0 pods first, or the exit failsafe terminates the paid session (2026-11-24)**
- **Killing the running app while a pod is up terminates the paid session - wait for the user to close it before rebuilding**
- **A single-statement anchor like refreshQueue() can land in another function body - anchor with surrounding lines**
- **The user rejected the right-column Pod and Latest cards - move only the existing plan, generation and result cards and leave the Queue behaviour untouched**
- **A POD THAT ADVERTISES AN AUTOGROW GROUP (ref_images WITH A TEMPLATE) MAY STILL REJECT ITS SLOT (ref_image_1) WITH 'unexpected keyword argument' - require the slot name in the schema, else use the first_frame graph**
- **THE FIRST_FRAME GRAPH IS THE PROVEN-WORKING SHAPE ON THE CURRENT POD BUILD (a 121-frame job completed after the fallback)**
- **A long video clip must be sized by RESIDENT weights (text encoder + VAEs included) + the clip working set + headroom, never the floor's checkpoint-only fit test, or it is packed onto a card it thrashes**
- **A video family's canvas is legitimately small (H3 864x480); the 2MP image minimum must not inflate it to the model max**
- **A stored model size can be stale (H3 checkpoint 13,312 MB vs real 19,999 MB); HEAD-verify every concurrent-load model before sizing**
- **Legacy Civitai POST /api/v1/images is dead (returns GET feed) - use MCP upload_image+create_post**
- **MCP create_post is strict (single modelVersionId, no meta/nsfw) - models only attach via the real web form's client parser**
- **A1111 parameters chunk with real hashes gets dumped into the prompt field, NOT attached as models**
- **CONCURRENT-WRITER SWEEP: a prior session's close-out --files commit swept this session's uncommitted frontend/app.js edits into a39d39a, a fresh instance of rule 12.1#15**
- **DEEP-INDENT PROMPT EDITS: a 52-space-indent block fails on guessed whitespace - dump exact bytes first, or rewrite the block by line index in a tiny script that reuses the file's own indent**
- **The close-out script stages EVERY path in --files and commits it, so listing a code file (e.g. frontend/app.js) sweeps a CONCURRENT writer uncommitted hunks into your close-out commit - seen live 2026-11-24 (a viewer/gallery app.js change landed in the retrospective commit)**
- **Close-out --files must list only files whose working-copy content is entirely yours; never a file a concurrent session may have touched**
- **Approve All silently skips any card whose render path returns BEFORE _applyAll is assigned (open_questions and model-append cards) - seen live 2026-11-24**
- **The open_questions edit is the structured form only: op add/remove, the text in the text field, never find/replace and never op append**
- **A REFERENCE PICTURE'S CONTENT MUST BE GIVEN TO THE AI (2026-11-24): the attached-picture note named only the file, so the AI designed video concepts blind; an app-generated PNG carries its full prompt and settings, which the app now passes via recipe_for_path.**
- **background_process monitor KILLS A BUILD HERE AT ~30s (2026-11-24): run builds with start plus persistent:true and a redirected log, then poll; never re-run monitor after a kill and never start a second build.**
- **A CONCURRENT WRITER'S git add -A SWEPT AN UNSTAGED EDIT INTO ITS COMMIT (2026-11-24, seen live): verify_built_exe.py had no diff of mine yet was in HEAD; always stage explicit paths.**
- **A find/replace edit aimed at open_questions renders an EMPTY card and is DROPPED - the queue needs the structured op/section/kind/text shape, never find/replace**
- **A taste line recorded WITHOUT a tier tag is unclassifiable - the app can neither apply it every time nor draw it as seasoning**
- **backend/assistant.py often carries unrelated uncommitted user WIP - stage explicit paths or splice foreign hunks aside; a blanket commit sweeps it**
- **MINIMAX H3 VIDEO GRAPH IS HAND-BUILT: diff backend/recipe_library.py's video branch against Comfy-Org's official video_minimax_h3_t2v.json before trusting it (res_multistep/simple, frames snapped to 17k+5, LoRAs model-only, audio VAE + VAEDecodeAudio into VHS_VideoCombine's audio input).**
- **THE NEW-CHAT CONTINUATION PARAGRAPH MUST BE OUTPUT IN ONE FENCED CODE BLOCK (user mandate 2026-11-24) - a prose hand-off is hard to copy.**
- **REWORDED LINES MUST KEEP VERIFY-MARKER SUBSTRINGS CONTIGUOUS (or update the marker in the same edit pass) - a reworded 'CONFIRMED REALISM LoRA' line broke the bundle verify**
- **FOLLOWING UP A BACKGROUND BUILD WITH ANOTHER monitor START IS FORBIDDEN - it spawns a SECOND concurrent build and the two collide on the _internal flatten (Access is denied); use status/logs instead**
- **RunPod retired REST v1 (rest.runpod.io) on 2026-11-15 - its DNS answers NXDOMAIN so every launch died with getaddrinfo failed; v2 lives at api.runpod.io/v2 with REJECTS-unknown-fields (HTTP 422), nested gpu{id,count} deploy bodies, wrapped+cursor-paginated list responses, and status/startedAt renames**
- **REST v2 OpenAPI schemas compose via allOf (ContainerConfig + inline part); the bash(powershell) wrapper strips /$-variables from inline python -c the same way it strips \ - write schema dump code to a temp .py and run it with the venv python from the FIRST attempt (repeat of rule 12.1#5, seen again 2026-11-21)**
- **A reused running pod makes the AI trim the job's models list and omit the text_encoder+vae; reusing must not skip listing the full model set**
- **Self-correct searched for krea2 TE/VAE (0 results) and gave up instead of re-queueing the missing types via add_model**
- **A reused running pod makes the AI trim the job's models list and omit the text_encoder+vae; reusing must not skip listing the full model set**
- **Self-correct searched for krea2 TE/VAE (0 results) and gave up instead of re-queueing the missing types via add_model**
- **THE EXE NEED NOT BE STALE FOR A REPEATED RULE FAILURE - verify the exe build time + the bundled knowledge BEFORE assuming a stale bundle; a rule can exist in source AND bundle yet be ignored by the model**
- **A RESOLVED HF CDN URL (us.aws.cdn.hf.co) IS NOT huggingface.co - a url-string auth check silently drops the Bearer header; use an is_hf flag or match the resolved domains**
- **THE KREA-2 VAE MUST BE THE 2-D IMAGE VAE, NEVER THE 5-D VIDEO VAE - the wrong pick crashes AutoencoderKL with a size-mismatch RuntimeError**
- **A PORTED RULE CAN CONTRADICT THE RULE IT MERGES INTO - after merging a new rule, re-read every cross-reference that named the old behavior (the §22 brief still said commit/push after §23 made the subtask NOT commit)**
- **TRACKING SEPARATION IS ONLY AS GOOD AS THE SCRIPT PATHS - verify each project's ledger/lessons resolve relative to its own folder; a project-name string in a probe file is filler text, not a data link**
- **A DEAD MST SCRIPT LEFT IN THE DASHBOARD REPO IS A SECOND COPY OF A BEHAVIOR - delete it in the same task once the rules carry the behavior. (2026-11-02)**
- **VERIFY A HANDOFF GAP AGAINST THE LIVE FILE BEFORE ACTING - the tool-map dead-reference gap was already fixed when the work started. (2026-11-02)** — read this before touching a feature)

<!-- The close-out script inserts each new trap line directly under this anchor. -->

## KNOWN PROJECT FACTS (read on demand — before touching the named feature)

These are the verified reference facts of this app. `AGENTS.md` §6a's read-before-touch
table routes the AI to these before the first edit of a feature. Add a new verified fact
here (and a one-line note in the AI-facing knowledge if the built-in assistant needs it).

- **AS OF SESSION 236 (2026-11-07/08): THE PACKAGED EXE IS ABSENT/STALE — REBUILD BEFORE TESTING.** The Krea-2 VAE + live-download auth fixes are in the SOURCE files (`backend/pod_status_helper.py`, `backend/assistant_knowledge.md`, the live `dist/recipe_library.json`), but `dist\ComfyRunPodDashboard.exe` was deleted and the rebuild was interrupted. A future chat touching the build (§6a → §4) must delete `build\` and the exe, run `scripts\build_exe.bat` via `background_process`, confirm `scripts\verify_built_exe.py` prints MARKERS IN BUNDLE, and only then have the user test against the exe. Do NOT delete `dist\` (live data).
- **Backend default port `8777`** (from `APP_PORT` in `.env`); desktop app opens at `http://127.0.0.1:8777/`.
- **Python venv is `venv/`** (Python 3.14); always invoke via `.\venv\Scripts\python.exe`; all pip installs use the venv executable, never global pip.
- **The exe build bundles `frontend/` and `workflows/` via `--add-data`**; if new static asset folders are added, update `scripts/build_exe.bat` AND the backend path-resolution logic so paths work from source and frozen (PyInstaller `sys._MEIPASS`).
- **RunPod pods are created WITHOUT network volumes**; models download at startup inside the pod via `aria2c`. Never persist anything on the pod side.
- **RUNPOD NETWORK VOLUMES SUPPORT IS LIVE IN REST v2 (verified 2026-11-29 against the live `api.runpod.io/v2/openapi.json` — supersedes the "v2 has NO volume fields" note in `runpod_manager.py` (accurate 2026-11-21; v1's flat `volumeInGb` fields are still gone and still 422, but the schema has grown a `mounts` object):** `POST /v2/pods` accepts `mounts.network: [{volumeId, path}]` (+ optional `persistent` and `global`); volumes are created with `POST /v2/network-volumes {name, size, dataCenter}` and managed via `/v2/network-volumes` (GET list, PATCH, DELETE by id; `NetworkVolume` = `{id, name, size, dataCenter}`). Rules (docs.runpod.io/network-volumes, Nov 2026): **Secure Cloud ONLY — never Community**; the volume **replaces the pod's default disk, mounted at `/workspace`**; it must be attached **at deploy time** (cannot be attached/detached later without deleting the pod); **one volume per data center** and the pod must deploy in the volume's DC (`dataCenterIds` must match, else rejected); **Standard tier $0.07/GB/month** for the first 1 TB ($0.05/GB beyond), billed hourly (≈ $0.0034/hr for 35 GB) with no attach/detach fees; 200–400 MB/s NVMe (10 GB/s peak); High-Performance tier ~$0.14/GB/mo in select DCs — unnecessary for sequential model weight reads. **Pod GPU billing is per second, and the meter starts at container init** — every clone/pip/download second is billed at the full GPU rate. Data **survives pod termination** and any Secure pod in the same DC can reattach it; multiple pods MAY mount the same volume simultaneously, but concurrent writes to the same file can corrupt it. Risks: if the account balance hits $0, pods with the volume are stopped, storage keeps accruing, and the volume can eventually be deleted with data loss. **RunPod has NO pod/VM snapshot feature** (the word "snapshot" only means serverless model caches); the closest $0-idle equivalent is a custom Docker image with deps baked + a NV for models. An S3-compatible API can manage volume files without launching compute.
- **RunPod deploy MUST use the REST API** (`https://api.runpod.io/v2/pods` — v1 rest.runpod.io was retired 2026-11-15; its DNS answers NXDOMAIN, which broke every launch with "getaddrinfo failed"), NOT the GraphQL `podFindAndDeployOnDemand` mutation — the mutation rejects every deploy with a bogus `SUPPLY_CONSTRAINT` error while the RunPod console (REST) works. v2 field shapes: `gpu` = {`id`, `count`} (catalog id strings — same as the GraphQL `gpuTypes` query), `cloud` = SECURE|COMMUNITY, `disk` (int GB), `ports` (array), `env` (dict); templates take `cmd` as an ARRAY (Docker exec form). v2 REJECTS unknown request fields (HTTP 422). List = `GET /v2/pods` → wrapped `{"pods": [...], "pagination": {nextCursor, hasNextPage}}` (cursor-paginate; a bare array never comes back). Terminate = `DELETE /v2/pods/{id}` (204); template delete = `DELETE /v2/templates/{id}` (204). Status = `GET /v2/pods/{id}` (has `status`: PROVISIONING/STARTING/RUNNING/EXITED/ERROR/TERMINATED, and `startedAt` ISO-8601 — renamed from v1's `desiredStatus`/`lastStartedAt`).
- **The `runpod/pytorch` base image does NOT ship ComfyUI** — the bootstrap script must clone it (`git clone https://github.com/comfyanonymous/ComfyUI`) and `pip install -r requirements.txt` before launching.
- **Deploy ladder:** every (GPU, cloud) pair is ranked on ONE global cheapest-first ladder (Community and Secure combined); the user's manually-picked GPU goes first. Availability fluctuates per cloud per minute — rejections are normal and the ladder walks up.
- **Civitai REST API (verified live 2026-08-25):** base `https://civitai.com/api/v1`, auth header `Authorization: Bearer <CIVITAI_API_KEY>`. `GET /models?query=&types=Checkpoint,LORA&sort=&limit=` → `{items:[...], metadata}`; each item has `id, name, type, nsfw(bool), nsfwLevel(int), creator{username}, tags[], baseModels[], modelVersions[]`; each version has `id, name, baseModel, downloadUrl, files[], trainedWords[], nsfwLevel`; each file has `name, sizeKB, downloadUrl, primary(bool), hashes{}`. `GET /models/{id}` and `GET /model-versions/{vid}` return the same shapes. Download links (`civitai.com/api/download/models/<vid>`) answer HTTP 307 redirecting to Cloudflare R2 — public models redirect even WITHOUT auth. The search endpoint intermittently answers HTTP 503 "Model search is temporarily overloaded" — ALWAYS retry with backoff. Query params `nsfw` / `hidden` / `sfwOnly` are REJECTED with HTTP 400 (ZodError) — filter locally instead; `nsfwLevel` is a BITMASK (1=SFW, 2=Mild, 4=Mature, 8=X, 16=extreme, 32=blocked). Resolver/search live in `backend/civitai.py`; endpoints `POST /api/civitai/resolve`, `POST /api/civitai/search`.
- **LoRA wiring (2026-08-25):** workflow templates contain NO LoraLoader node. At generate time the backend inserts a LoraLoader chain for every queued LoRA that actually exists on the pod (`ComfyClient.insert_lora_chain`), strength from the UI "LoRA strength" box (default 0.8). Queued models are stored on `PodState.queued_models`.
- **Live boot progress (2026-08-25):** the pod bootstrap embeds `backend/pod_status_helper.py` (bundled via `--add-data`, read via `_pod_status_helper_source`) and starts a status server on pod port **8189** before anything else. The dashboard polls `https://{pod_id}-8189.proxy.runpod.net/progress.json` during the readiness wait; port 8189/http MUST stay in BOTH the ephemeral template ports AND the pod deploy body. aria2c downloads run with `--summary-interval=2` (NOT console-log-level=warn) so summary lines exist to parse. Stall policy: warn at >60 s zero byte growth, AUTO-TERMINATE at 5 min ($0-idle guarantee).
- **Preference guidelines system (2026-08-25, user mandate — REPLACED calibration memory):** `assistant_guidelines.md` lives next to the exe (seeded from the BUNDLED template on first run; also added to `--add-data` in build_exe.bat) and is injected into EVERY assistant system prompt as BINDING guidance, headed by META-GUIDELINES. The AI is BLINDFOLDED to raw data: NO ratings/notes/correlations/history and NO automatic episode feed in any snapshot. Episodes reach the AI ONLY when the USER submits feedback (that submission IS the consent): the frontend fetches `GET /api/tracking/episode/{filename}` once and attaches that ONE episode to the next chat message; re-rating preserves `previous_feedback` so the AI sees the direction of change. Default input = guidelines file + pod/UI/log state ONLY. Guidelines are qualities, never configurations; named specifics are generalization anchors only; conflicts split into context-scoped rules or `(contested)` tags; every rule carries one confidence tag (tentative/supported/confirmed/context-dependent/contested/stale/revised). Changes proposed via `edit_guidelines` (`POST /api/assistant/guidelines/apply`, optional `episodes` list marks them consumed); every change needs user approval. Experimentation: 🧪 button (manual batch plan) + semi-auto single-test suggestions; each section has an `Open questions:` block. `request_raw_access` action lets the AI ASK permission for a one-off raw digest — never fed by default (refinement ideas in plans/future_ideas.md).
- **A GRAPH LOADS ONE TEXT ENCODER (2026-09-27):** the queued-model workflow builder uses ONE text encoder; it prefers a Krea-2 / Qwen3-VL one when a Krea-2 diffusion model is in the set and logs "Text encoder choice: using '<file>'". The Krea-2 encoder family test is case- AND punctuation-insensitive, so any Qwen3-VL variant (abliterated, bf16, fp8) loads with CLIPLoader type 'krea2'. A non-Krea-2 encoder on a Krea-2 diffusion model logs a loud pre-spend WARNING.
- **URL AUTO-REPAIR IS VERIFY-BEFORE-REPAIR (2026-09-27):** a model URL is replaced ONLY when the CURRENT url is proven dead (HTTP 404/410). "The file never appeared on the pod" is NOT evidence about the URL (the pod may have been terminated mid-wait) — the queue skips the repair entirely when no pod is running. Seen live 2026-09-27 10:06: a pod termination caused the app to silently rewrite the gold standard's URL, both companion URLs and four working civitai.com LoRA links; all three restored originals answered HTTP 200.
- **PER-RUN BUILDING-BLOCKS SHUFFLE (2026-09-24):** the snapshot's checkpoint/diffusion/text-encoder/LoRA/VAE lists are SHUFFLED fresh on every snapshot build (`backend/assistant.py` `_build_state_snapshot`) so no model can win by list position. Never "optimize" the shuffle away or sort the lists before rendering.
- **KREA-2 VAE: USE THE 2-D IMAGE VAE, NOT THE 5-D VIDEO VAE (2026-11-07, seen
  live Oct 2 / Nov 2 / Nov 7):** the only VAE that loads in a Krea-2/Qwen-Image
  image workflow is the image VAE record `qwen_image_vae.safetensors` (2-D conv
  weights). The video-format VAE record `Qwen_Image-VAE.safetensors` (hosted
  under the Qwen-Image repo) carries 5-D conv weights and crashes ComfyUI's
  image `AutoencoderKL` with a size-mismatch RuntimeError. A direct fix is in
  the AI knowledge file; the video VAE's library record carries a weaknesses
  note telling the AI to use the image VAE instead.
- **LIVE-DOWNLOAD AUTH HEADER WAS UNQUOTED - BASH SPLIT IT AND aria2c FETCHED A
  URL NAMED "Bearer" (2026-11-25; the real root cause of the Nov 2 / Nov 7
  failures):** `pod_status_helper.py` `cmd_download` built the live-download
  command as `aria2c ... --header=Authorization: Bearer $TOKEN <url>` with the
  header UNQUOTED, so bash split it into `--header=Authorization:` plus a bare
  `Bearer` word, and aria2c tried to fetch a URL literally named `Bearer` —
  every live download that carried an auth header (all HuggingFace models, and
  Civitai models whose URL was not pre-resolved to its R2 CDN) failed instantly
  with `Unrecognized URI or unsupported protocol: Bearer`. The BOOTSTRAP path
  (`runpod_manager.py`) already QUOTED the header (`'--header="Authorization:
  Bearer $HF_TOKEN"'`) and attached it only when the token env var was set, so
  boot downloads worked. FIX (2026-11-25): `cmd_download` now quotes both header
  strings and guards each on `os.environ.get("HF_TOKEN")` /
  `os.environ.get("CIVITAI_API_KEY")`, matching the bootstrap. The HF domain
  matching (raw link + resolved Xet CDN domains) added 2026-11-07 is still
  correct and retained — the header must survive pre-resolution.
- **PYLANCE FALSE POSITIVE ON A UTF-8 TEMP FILE (seen live 2026-09-27):** Pylance reported "String literal is unterminated" for a temp test file whose docstring contained an em-dash; `py_compile` passed and the file ran correctly. When an editor diagnostic contradicts a clean `py_compile`/run, trust the run — do not rewrite working code to chase the editor.

## POST-MORTEMS (why the operating rules look the way they do — read on demand)

These are the dated incident histories that shaped `AGENTS.md`. The operating rule is in
`AGENTS.md`; the forensic detail is here. Read the matching post-mortem before a fix that
touches the named subsystem so a fixed bug does not come back.

- **BUILD-VERIFY MARKERS (2026-09-22 / 09-24 / 10-02):** `scripts/verify_built_exe.py` extracts string constants from the bundled module to prove the exe is not stale. (a) CPython compiles a LIST LITERAL of constants as a single TUPLE constant + `BUILD_LIST`, so a marker in a `lines += [...]` list is NOT directly in `co_consts` — the walker must recurse into tuples/frozensets/lists or it reports a FALSE "STALE BUNDLE" on a fresh exe. (b) A `# comment` never reaches `co_consts`, so a comment-based marker ALWAYS fails the gate — markers must be real string literals. (c) A marker is matched as a contiguous SUBSTRING against the compiled constant, and the Tier 0 prompt contains REAL newlines — a phrase WRAPPED across two source lines NEVER matches (false "STALE BUNDLE"); pick a phrase wholly on one line, and when a rule is REWORDED update every marker that quoted it.
- **STALE-PYC / EXE FLATTEN (2026-09-01 / 09-27 / 10-01):** (a) PyInstaller 6.x `--clean` does NOT always evict the per-module `.pyc` cache under `build\ComfyRunPodDashboard\localpycs\` — a patch can be committed, the build reports `[OK] Build complete`, yet the bundled module still runs OLD bytecode (a stale `Object of type function is not JSON serializable` crash). `scripts\build_exe.bat` now deletes that ONE vault itself before every PyInstaller run (2026-12-01, user decision); the REST of build\ is safe reusable cache — delete the whole build\ only as a fallback (verify gate failing on a fresh bundle, or an explicit clean-rebuild request). (b) The flatten is stage-then-swap: the new `_internal` MUST move to a STAGING name (`dist\_internal.new`) FIRST, then remove the old `dist\_internal`, then rename — deleting the working `_internal` first means a single locked file leaves the exe with NO `_internal` → "Failed to load Python DLL ... python314.dll". (c) STEP 3 (the final `dist\_internal.new` → `dist\_internal` rename) previously had no retry and caused REPEATED "Access is denied" failures while antivirus/indexer scanned the freshly-moved files — it now retries up to 8 times, then falls back to `robocopy /MOVE`, before failing loudly. (d) **A STEP-3 failure also SKIPS STEP 4** (moving the fresh exe from `dist_onedir\ComfyRunPodDashboard\` into `dist\`), so `dist\ComfyRunPodDashboard.exe` is the OLD build while `dist\_internal` is fresh; repairing only the rename leaves a STALE exe. After repairing the rename ALSO run `move /Y "dist_onedir\ComfyRunPodDashboard\ComfyRunPodDashboard.exe" "dist\ComfyRunPodDashboard.exe"`. On any flatten error the app is NOT broken — close it fully and re-run the script.
- **CSS FLEX + OVERLAY `[hidden]` + SCREENSHOTS (2026-09-27 / 10-02):** (a) `align-self: flex-start` on a COLUMN flex item SHRINKS it to content — use `align-self: stretch` + `max-width` to fill a percentage; a flex item's default `min-width: auto` keeps a "collapsed" panel a visible slim strip until `min-width: 0`; never resize an unrelated element to make room for a new one. (b) SIDE panels must never resize the main panel — no `flex-shrink`, position the new panel ABSOLUTELY in the empty gap and animate with `transform` + `opacity` ONLY (a first attempt animated five properties incl. `margin-left` and was reverted as janky). (c) A CSS rule setting `display:flex/grid/block` BEATS the HTML `hidden` attribute, so a toggled element stays painted and blocks clicks — every overlay/drawer toggled with `el.hidden` needs a matching `.thing[hidden] { display: none; }` rule AND `el.style.display` set in the show/hide function, and never hardcode a fact on screen — fill it from the server. (d) Screenshots: switch to the view you are photographing and take a close-up; a full-window shot of a 3840x2020 window makes a chip/badge impossible to judge and an element in an INACTIVE view photographs what is behind it.
- **EDIT-DISCIPLINE POST-MORTEMS (2026-09-20 / 21 / 26 / 27):** these shaped the `AGENTS.md` §6 edit rules: a SEARCH that matches only a function's signature/docstring while REPLACE holds the full body DUPLICATES the body; a SEARCH/REPLACE whose REPLACE is long fails when a second block's separator is misread — split into one block per call; the matcher is LINE-BASED (100% whole-line similarity) — a partial-line SEARCH always fails; a REPLACE ending with a trailing blank line (or omitting the closing marker) fails the parse; inserting a new module-level function before a class METHOD silently ENDS the class and nests every later method inside the helper (verify structure with `ast.parse` / the build gate after any structural edit); deleting a definition and leaving its USE causes a runtime ReferenceError that `node --check` does NOT catch (grep for the name after deleting); for files with very long lines anchor the SEARCH on a short unique line.
- **KREA-2 VIDEO-VAE CRASH + LIVE-DOWNLOAD AUTH GAP (2026-11-07):** the AI's
  Krea-2 plans queued the video-format VAE (`Qwen_Image-VAE.safetensors`) for
  image generation; ComfyUI's image `AutoencoderKL` refused its 5-D weights
  (size-mismatch RuntimeError) and every job failed. The assistant self-corrected
  to the image VAE (`qwen_image_vae.safetensors`), but that live download
  silently failed because `cmd_download`'s `"huggingface.co" in url` test is
  false once the app resolves the link to a Xet CDN URL, so the Bearer header
  was dropped and the CDN rejected the download. Fixes: (1) the video VAE's
  library record now carries a weaknesses note steering the AI to the image
  VAE; (2) the AI knowledge file has an explicit rule to queue the 2-D image
  VAE for Krea-2; (3) `cmd_download` now recognizes the raw HF link AND the
  resolved Xet domains so live HF downloads always get the Bearer header.
- **HARNESS APP-CLOSE DETECTION (2026-09-21 / 22):** closing the pywebview window leaves the EXE running with the backend still serving, so watching the app PROCESS, `page.is_closed()` AND an HTTP probe ALL look healthy — the harness must use TWO signals: (1) the WebView2 CDP debug port (`--remote-debugging-port=9334`) closes within ~1 s of the window closing (probe every 0.5 s, abort after two failed connects); (2) fallback: no new log line for 20 s. This is a property of the HARNESS CORE (`_run_check_with_app_watch` / `_watch_app_exit` in `scripts/test/harness.py`), never of an individual case, and it must be present in every future case. The report must say "THE USER CLOSED THE APP WINDOW (detected at HH:MM:SS, signal: ...)".

## DATED ENTRIES

<!-- The close-out script appends each dated entry at the end of this file. -->


## 2026-11-02 - THE PART 2 MIGRATION CLOSE-OUT

WHAT WENT WELL - COST: the gap list was verified in two batched calls; SPEED: one diff/status/read batch answered every open question; RECORDED LEARNINGS: sections 25.1-25.5 and 6a were read before acting. WHAT COULD HAVE BEEN OPTIMIZED - COST: the handoff repeated a tool-map gap already fixed in the working tree; SPEED: AGENTS.md was read in four slices instead of one; RECORDED LEARNINGS: the dead-reference note was stale, so verify against the live file first. MEASURE: pending - the user has not pasted a usage block; no numbers invented.


## 2026-11-07 - BEHAVIOR RULES RESTRUCTURE + MST-STYLE ADOPTION


## 2026-11-07 - KREA-2 GENERATION FIXES (VIDEO-VAE + LIVE-DL AUTH)

WHAT WENT WELL - COST: the diagnosis was made with batched `grep`+`read` pairs and a handful of targeted line-range reads, not a full-file scan; the final edit was one block. SPEED: the two root causes were found in a few turns. WHAT COULD HAVE BEEN OPTIMIZED - COST (the user's explicit feedback: 96 steps / $0.71 is TOO EXPENSIVE): this session sent FAR too many tiny single-line investigation reads and re-reads — the `read` tool ignored `offset` here, so a small `read` of a range silently returned the file head and forced repeat calls; each `read`/`grep`/`bash` call is an API request. The fix for every future session: (1) batch ALL investigation reads/greps into ONE parallel message; (2) use `grep -C <n>` or a full-function `read` instead of many small single-line reads; (3) when a `read` with `offset` returns the head instead of the requested range, STOP and use `bash` line-range printing (`$lines[$i..$j]`) or `Select-String -Context` — do not keep re-calling `read`; (4) do not re-verify already-seen state. THE MEASURE: 96 steps · $0.705837 · In 2,386,070 · Out 54,737 · Reason 23,303 · Cache R 16,539,136 · W 0 · Hit Rate 87.4% (DeepSeek V4 Flash 0731). The investigation (not the fix) was the cost; batch every read and grep.


## 2026-11-07 - ComfyUI not-launched diagnosis (node pip-install variability)


## 2026-11-07 - ComfyUI not-launched diagnosis (node pip-install variability)


## 2026-11-07 - KREA-2 VIDEO-VAE CRASH ROUND 2 (instruction + fetch flag)


## 2026-11-07 - ALWAYS-LOADED CONTEXT GUARD (MST PORT)

WHAT WENT WELL - COST: one batched investigation (glob + size read + read of the MST operating rules and its size-guard script), one guard script written, one close-out wire-in, one selftest, one commit/push. SPEED: parallel glob/read calls; no rebuild needed (rules-only per section 25). RECORDED LEARNINGS: the MST rules were read before porting, and the guard now proves the always-loaded set stays under budget instead of assuming it. WHAT COULD HAVE BEEN OPTIMIZED - COST: three inline PowerShell attempts failed because this shell's wrapper strips every $ variable (so  /  vanish and the command fails to parse), wasting ~3 steps before falling back to temp .ps1 files and the read/grep tools. THE MEASURE: 36 steps - .169063 - In 441,599 - Out 11,909 - Reason 24,997 - Cache R 3,966,464 - W 0 - Hit Rate 90.0%.

REAL COST: .169063 / 36 steps / 90.0% cache hit (user-supplied).


## 2026-11-07 - REUSE-POD PLAN OMITTED TEXT ENCODER + VAE


## 2026-11-07 - REUSE-POD PLAN OMITTED TEXT ENCODER + VAE


## 2026-11-21 - RUNPOD REST V1->V2 MIGRATION (v1 retired 2026-11-15)

WHAT: RunPod retired REST v1 (rest.runpod.io) on 2026-11-15; its DNS answers NXDOMAIN, so every launch died with 'getaddrinfo failed' from 11-21 14:24 (3-resolver NXDOMAIN + live probe proved it was server-side). FIX: migrated backend/runpod_manager.py to REST v2 (https://api.runpod.io/v2) - REST_URL, template create (image/disk/cmd/startJupyter, v1 volume fields removed), pod deploy (gpu{id,count}/cloud/disk/env, no supportPublicIp), wrapped+paged pod-list parse, status/startedAt poll renames, cost field; synced assistant_knowledge.md (+dist mirror), LESSONS.md fact, main.py + image_builder.py comments; two new build-verify markers. VERIFIED: live template create+delete round-trip via the app's own code (ifb0r5jpkb, delete 204), py_compile + ast, gate ALL MARKERS IN BUNDLE, pushed 22472bf; user ran 7 image generations - pod created attempt 3, RUNNING, queue drained, terminated HTTP 204, 0 stray pods, template deleted. WHAT WENT WELL: one research pass with live-verified facts only (no guessed identifiers); user's run confirmed end-to-end. WHAT COULD HAVE BEEN OPTIMIZED: the first two PowerShell schema dumps were wasted - the bash(powershell) wrapper strips dollar-signs/variables from inline python -c, so every referenced field came back empty; a temp .py file from the FIRST attempt would have saved both calls.

REAL COST: .046493 / 47 steps / in 587,587 / out 26,883 / reason 58,571 / cacheR 6,685,184 / cacheW 0 / hit 91.9% (user-supplied).


## 2026-11-21 - Realism & experiment engineering round (2026-11-21)


## 2026-11-23 - MINIMAX H3 VIDEO QUALITY + SPEED


## 2026-11-23 - GUIDELINE MEMORY-WRITE HARDENING


## 2026-11-23 - IMAGE-TO-VIDEO FROM GENERATED IMAGES

WHAT WENT WELL
- COST: three changes landed in one pass each (i2v first_frame wiring, the animate button, the recipe bridge) with one rebuild each.
- The recipe bridge was proven by reading the reference PNG's embedded prompt and matching it to the AI's own concept wording.
WHAT COULD HAVE BEEN OPTIMIZED
- COST: the build orchestration - monitor killed the build three times before switching to start plus persistent plus a redirected log (now a recorded rule).
THE MEASURE: 86 steps, in 928,527, cache-read 13,715,968, out 31,889, reasoning 82,803, 93.7% cache hit, 0.199394 USD.

REAL COST: $0.199394 / 86 steps / 93.7% cache hit (user-supplied).


## 2026-11-23 - Approve-All skip fix + open-questions edit-shape


## 2026-11-23 - THE MODS NOW BATCH


## 2026-11-24 - Civitai upload investigation


## 2026-11-24 - Long H3 video: real segmentation and the stall diagnosis


REAL COST: \.275674 (user-supplied).


## 2026-11-24 - MINIMAX H3 REFERENCE PICTURE FALLBACK


## 2026-11-24 - THE MODS-BATCH ROUND - PANEL MOVE, VIDEO RECIPES, REFERENCE SHEETS


REAL COST: $0.112633 / 158 steps / 96.5% cache hit (user-supplied).


## 2026-11-24 - THE REPORTS PANEL ROUND

WHAT WENT WELL: the MST reports design was read in three batched calls and the dashboard surfaces were read in one pass, so the whole feature was designed before the first edit. A store selftest ran BEFORE the build and caught two real defects - duplicate report headings colliding (same-minute filings) and a rebuild that retimed a report heading - plus a lost blank line between blocks; both were fixed and proved by rerunning the selftest. One build only, all markers in bundle, and the app was confirmed closed with 0 pods before the build so no paid session was disturbed. WHAT COULD HAVE BEEN OPTIMIZED: the textarea min-height tweak came after the build and had to be reverted rather than trigger a second build, so the final-edit-before-build check should have caught it. The block-identity rule was already appended to section 12.1 by hand instead of through this close-out, so it is recorded there rather than added again. THE MEASURE: 0.065478 USD, 53 steps, in 789,198, cache-read 8,699,648, cache-write 0, out 34,990, reasoning 47,080, hit rate 91.7%.

REAL COST: 0.065478 USD / 53 steps / 91.7% cache hit (user-supplied).


## 2026-11-24 - MINIMAX H3 SEGMENT FALLBACK FIX


## 2026-11-24 - LONG VIDEO: SAVE EACH SEGMENT, JOIN LOCALLY


## 2026-11-24 - Long-video scenes: card-sized pieces, per-piece download, audio fade, scenes + still gate


## 2026-11-24 - REPORTS ROUND - EQUAL-WIDTH CHATBOX + GENERATIONS PANEL CLEAR BUTTON

WHAT WENT WELL
- COST: batched reads and one planned pass per requirement; no re-reads; two edits and two builds (one per spec change).
- The build-verify gate passed both times (ALL MARKERS IN BUNDLE); no stale-bundle churn.
WHAT COULD HAVE BEEN OPTIMIZED
- COST: the first design narrowed the chatbox UNCONDITIONALLY, so with no panels it sat off-center; the user's follow-up forced a second edit + rebuild. Handling every visibility state up front would have saved one build.
- The layout maths (equal widths, pinned right edge) were derived in the plan gate and approved before editing, so no wasted code passes.
THE MEASURE: 52 steps / $0.057189 / In 44,986 / Cache R 5,661,696 / W 0 / Out 13,239 / Reason 51,313 / 99.2% cache hit.

REAL COST: $0.057189 / 52 steps / 99.2% cache hit (user-supplied).


## 2026-11-25 - KREA-2 VAE NEVER-AGAIN CLEANUP


## 2026-11-25 - TASTE AS SEASONING


## 2026-11-25 - BROAD THEMES + CONCEPT VIBE


## 2026-11-25 - THE REPORTS ROUND - GALLERY THUMBNAILS, PERSISTED ENDPOINT, SETTINGS WARNING

WHAT WENT WELL
- COST: one batched diagnosis (reports procedure + LESSONS + code + log greps), one planned pass, one build, one commit.
- Correctness: thumbnails verified on a real file (2.9 MB PNG -> 16.6 KB JPEG); the two new build markers PASS.
WHAT COULD HAVE BEEN OPTIMIZED
- COST: the initial report diagnosis spanned about 13 tool calls; two of the log greps were near-duplicates.
THE MEASURE: 46 steps / USD 0.076668 / In 126,853 / Cache R 7,578,624 / W 0 / Out 19,607 / Reason 44,866 / 98.4% cache hit.

REAL COST: USD 0.076668 / 46 steps / 98.4% cache hit (user-supplied).


## 2026-11-25 - THE IMAGE-DISPLAY ROUND


## 2026-11-25 - Reasoning logging, auto-launch, broad-themes review


## 2026-11-25 - THE ATTACHMENT OVERHAUL


## 2026-11-25 - OPEN-REPORTS ROUND - hardcore expectation + result-card images


## 2026-11-25 - THE DEAD-CODE post_title ROUND

WHAT WENT WELL
- The diagnosis reached the real root cause (the post_title mandate sat in dead-code ACTION_INSTRUCTIONS) instead of re-wording the same ignored rule.
- One batched edit pass, verified with greps + syntax checks, then ONE rebuild.
WHAT COULD HAVE BEEN OPTIMIZED
- The first fix was made before confirming WHERE the model reads its plan spec, costing an extra edit+build cycle; read the prompt-assembly path BEFORE editing an AI-facing rule.
- The rebuild was blocked by a live pod; checking the app/pod state earlier would have avoided the blocked turn.
THE MEASURE: 65 steps, $0.116133, In 246,749, Cache R 10,044,928, Cache W 0, Out 22,387, Reason 71,421, 97.6% cache hit.

REAL COST: $0.116133 / 65 steps / 97.6% cache hit (user-supplied).


## 2026-11-25 - REPORTS VERIFICATION AND THE SIX-CONCEPTS-PER-IMAGE MANDATE


## 2026-11-25 - VIEWER STRIP REQUEST FLOOD


## 2026-11-25 - GENERATION DEAD-TIME SPEEDUPS


REAL COST: 0.218644 USD / 59 steps / 91.1 percent cache hit (user-supplied).


## 2026-11-25 - THE JEWELRY SEASONING ROUND

WHAT WENT WELL: one batched diagnosis, one planned edit pass, one build, one commit, no rework; the fix was verified on a real generation (jewelry rendered with no nudge). WHAT COULD HAVE BEEN OPTIMIZED: two turns were spent re-deriving which sections the seasoning round fetches - read the fetch-map round split up front. THE MEASURE: 58 steps, USD 0.167341, In 479164, Cache R 10167552, Cache W 0, Out 21818, Reason 115217, 95.5% cache hit.

REAL COST: USD 0.167341 / 58 steps / 95.5% cache hit (user-supplied).


## 2026-11-26 - SIX-CONCEPTS-PER-IMAGE: CONTRADICTION, EXEMPTION, PREREQUISITE


## 2026-11-26 - MULTI-POD LORA TRAINING + TRAINING-POD BOOT FIX


## 2026-11-26 - AGENT-DRIVEN LORA CREATION


## 2026-11-26 - LoRA creation: face swap, plan format, and training fixes


## 2026-11-26 - Open-question edit shape: move the fix from dead code to the live Tier-0 prompt


## 2026-11-26 - Plan-refresh gate: refuse pod/billing plans built on stale pod/queue state

WHAT WENT WELL: batched reads, one planned pass, one rebuild and one commit per round; the log located the exact fetch order in two reads. WHAT COULD HAVE BEEN OPTIMIZED: the first trigger (last-fetch) cost a round-trip; requiring the read anywhere in the turn from the start would have avoided it. THE MEASURE: 52 steps / $0.131411 / In 447,111 / Out 20,316 / Reason 64,758 / Cache R 7,877,248 / W 0 / 94.6% hit.

REAL COST: $0.131411 / 52 steps / 94.6% cache hit (user-supplied).


## 2026-11-27 - REPORTS ROUND: BLACKLIST + STALL WINDOW REMOVAL, RETRY BUTTON, GPU LOGGING


## 2026-11-27 - REPORTS PENDING-VERIFICATION PASS

WHAT WENT WELL: batched the reports-procedure and reports-file read, then ran focused log greps; all seven verdicts came from live log and on-disk evidence with no guesses. WHAT COULD HAVE BEEN OPTIMIZED: the reports file was rewritten by another session during the pass, forcing a re-read to notice it; checking the file LastWriteTime and git status up front would have saved that request. THE MEASURE: 19 steps, 117090 input, 1676544 cache-read, 7594 output, 24860 reasoning, 93.5 percent hit rate, 0.029652 dollars.

REAL COST: $0.029652 / 19 steps / 93.5% cache hit (user-supplied).


## 2026-11-27 - VARY HEAD ORIENTATION AND GAZE; ANCHOR HEAD-IN-FRAME

WHAT WENT WELL
- ROOT CAUSE FOUND: the every-image camera-facing pose came from an [ESSENTIAL] face-visible rule plus a describe-the-face-to-hold-the-head-in-frame method note plus a catchlight-in-both-eyes skeleton line. The fix removed the face-at-camera force and made the head anchor follow the composition (face features when the face shows, hair when the head is turned) with an always-stated head placement. Instruction-first, no new guards.
- BATCHED WORK: one investigation pass of parallel greps and reads, six edits in a single turn, one verification batch, one commit.
WHAT COULD HAVE BEEN OPTIMIZED
- COST: a few early single-purpose greps could have been one wider grep; and I re-read the dist knowledge region after line numbers drifted instead of anchoring on content first.
- The verify-walker nested-tuple gap cost one extra probe; recursing fully on the first attempt would have saved it.
THE MEASURE: 35 steps, 235851 input, 5155456 cache-read, 0 cache-write, 14761 output, 70578 reasoning, 95.6 percent hit rate, 0.072412 USD.

REAL COST: 0.072412 USD / 35 steps / 95.6 percent cache hit (user-supplied).


## 2026-11-28 - OPEN REPORTS ROUND 2026-11-28


## 2026-11-28 - Open reports round 2026-11-28


## 2026-11-28 - PREFERENCE RECORDING REVIEW 2026-11-28


## 2026-11-28 - Verification sweep, retry cleanup, random piercing style


## 2026-11-28 - REPORTS BATCH: RACE SCORES, CARD GPU TIMING, PLAN INDICATOR, FREEZE, BOOT OVERLAP


## 2026-11-29 - Creative standard, experiment loop and design output blocks


## 2026-11-29 - FAST BOOT MODE FOUNDATION


## 2026-11-29 - REPORTS, FAVORITE-SAFE CLEANUP, PARALLEL MODEL CHECKS


## 2026-12-01 - PHYSIQUE REGRESSION - WORDING VS LEVER

WHAT WENT WELL: batched reads kept the investigation cheap; the regression was pinned to concrete causes with evidence (removed baseline, rewritten fullness rule, thin hoops, PornMaster-era no-gap gathering); the logged strengths proved the lever does not track size. WHAT COULD HAVE BEEN OPTIMIZED: repeated premise checks and log passes cost extra steps; one consolidated per-batch dump would have been cheaper. THE MEASURE: 105 steps total (86 V4.1 Flash + 19 V4 Flash 0731); $0.368321; In 1,507,017; Out 55,065; Reason 230,224; Cache R 25,409,920; W 0; Hit ~94.4%.

REAL COST: $0.368321 total over 105 steps across two models; cache read 25,409,920; hit ~94.4% (user-supplied).


## 2026-12-01 - Reports round: NSFW censoring fix + boot-light honesty


# LOG.md — dated retrospectives (Claude Code + Antigravity)

Read on demand only (NOT loaded every chat). Newest entry at the bottom. Each entry:
date, tool, task, the numbers, what wasted limits, the strategy for next time. Rules that
proved themselves get promoted (with the user's yes) into `LEARNINGS.md`.

---

## 2026-12-19 — Claude Code — baseline measurement (why this system exists)

Measured from the saved chat records of the last 10 Claude Code chats on this app.

| Chat (start) | Opus steps | Avg conversation size per Opus step | Sonnet steps | Summarize-and-continue |
|---|---|---|---|---|
| 2026-12-17 | 1,453 | ~225k tokens | 1,195 | 4 |
| 2026-12-18 | 1,067 | ~221k tokens | 325 | 2 |
| 2026-12-15 | 741 | ~230k tokens | 370 | 1 |
| 2026-12-19 | 749 | ~216k tokens | 56 | 1 |
| small chats (5) | 40–230 | 61k–91k tokens | 0–61 | 0 |

What burned the limits:
- **Opus watched the harness itself.** In the 2026-12-17 chat, 461 of 1,173 Opus tool calls
  were harness runs, polls and result reads; 2026-12-18: 237 of 798; 2026-12-19: 188 of
  569. Each one re-sent a ~220k-token conversation.
- **Chats ran far too long.** Several tasks per chat, conversations near the size limit, up to
  4 summarize-and-continue cycles. Small one-task chats averaged ~70k tokens per step —
  about a third of the cost per step.
- **Opus did log reads and app-log digging directly** (51–106 per big chat).
- Sonnet helpers were already used for implementing, which worked — but the main seat
  still did most of the volume.

How the old chats behaved (second pass over the same records):
- **Unbatched steps:** 78–94% of Opus steps in the four big chats called ONE tool only.
  Antigravity's latest chat (2026-12-19, 93 main steps): 43% batched.
- **Repeated builds:** 14 exe builds in one Claude chat (2026-12-18); 6 builds in one
  Antigravity chat, all run by the main model.
- **Same file read 10x** in one chat (`runpod_manager.py`, `race.py`, `ah_create.js`) —
  reads in small slices instead of one whole-function read.
- **Mixed topics in one chat:** UI overhaul + design mockups + "check what Antigravity
  changed" + harness runs, all in one Opus conversation.
- **Double checking across tools:** the user asked Claude to re-verify Antigravity's harness
  work in a long Opus chat — a full main-model pass on work already reviewed.
- **The user had to step in:** "What is still taking so long?", "check again", "stop doing
  anything here, Antigravity is running the tests" — waits and monitoring were happening in
  the expensive seat.
- **Antigravity main model ran the harness 10 times itself** in an 84-minute chat
  (34.8M cached tokens re-read).

Strategy adopted (now in LEARNINGS.md): helpers run and watch the harness and return one
short report; one task per chat; fresh chat early; review by diff; the fix-until-clean harness loop (kept by user decision 2026-12-19) runs through helpers.

## 2026-12-19 — Claude Code — Shared usage-limit system set-up

Task: set up the shared usage-limit system (LEARNINGS.md, LOG.md, record.js, harness-runner and investigator helpers, Hydrogen helpers in Antigravity, automatic retros).

Numbers (scorecard): Opus ~27 steps, average conversation ~120k tokens per step, 46k output; one Sonnet implementer helper, 5 steps at ~61k per step. 0 foreground waits over 60 s; no app touched; no Kilo files written.

Went well: the two script jobs (record.js + both scorecard upgrades) ran in a Sonnet helper in the background while Opus edited the rule files, which saved a serial wait. Measurement came before advice (real per-chat token numbers from the saved records).

Misses: (1) the first scorecard upgrade counted rule TEXT that mentions "harness"/"build" as main-model jobs, giving false alarms; fixed to count only real commands and read targets. (2) The scratch folder vanished mid-chat, so a temp script failed once. (3) One edit anchor was quoted from memory and missed; one agent-file frontmatter edit had to be resent whole. (4) Only ~40% of Opus steps were batched.

Strategy next time: verify a new measuring tool against a chat whose answer you already know before trusting its flags; recreate the scratch folder before writing to it; copy anchors from a fresh read.

## 2026-12-20 — Claude Code — Cheap/quick H3 video: defaults, draft mode, settings comparison

Task: explore cheap/quick video (MiniMax H3): measured old runs, web research, set default 1344x768 + draft mode + video timing log, paid A-G comparison.
Numbers: main 30 steps (76k avg ctx); helpers: harness-runner 93 steps (140k avg ctx, 13.0M sent), investigator 21, implementer 14, researcher 5.
Went well: research + log digging ran in parallel helpers; implementer correctly refused to build while a user pod was running; plan-before-edit respected.
Misses: (1) first paid run wasted (~$0.04 + ~10 min) because the H3 model set (~42 GB) could not boot inside the user's 180 s boot-failure threshold that aborts harness runs - should have been foreseen from the download size and asked up front; (2) main ran the build itself instead of the implementer (after the implementer had to defer it); (3) harness-runner context grew to 140k avg per step - long single helper run.
Next time: before a paid case that boots >30 GB of models, compare expected download time against the boot-failure threshold and ask the user about a one-off exception in the same question round; hand deferred builds back to the implementer.

## 2026-12-20 — Claude Code — H3 video: player, defaults, AI video plan, VRAM floor (continued)

Task (continued, same chat): H3 realism verdict, custom video player, video tiles (File missing), 2K 8-step default, video boot limit 300 s, AI video-plan fixes, video VRAM floor by peak stage, race stops on terminate, video counts, Civitai size lookup. Harness: free UI checks all PASS; 3 paid attempts never launched ($0).
Numbers: main 101 steps, 146k avg context (14.8M sent) - far too long a chat; implementer 104 steps at 216k avg; harness-runner 149 steps at 177k avg.
Misses: (1) chat ran far past one task - should have moved the player redesign and the fix rounds to a new chat; (2) two wrong diagnoses of the paid failure (image-stack blamed, then inherited models) before reading the per-job floor evidence; my Tier-0 edit banned the user's opening-still flow and had to be reverted - I did not check what the image steps in the plan were FOR; (3) a 2nd quality judge was needed because the harness-runner's first-pass quality scores missed the turbo "oily skin" look; (4) live dist copies of AI files were not updated by the first implementer brief, so two fix rounds never reached the model; (5) helpers were continued so long their context averaged 177-216k per step.
Next time: before changing AI plan rules, read the WHOLE plan and the related route text (first-frame route) and ask what each step is for; for "AI did X" bugs, check the sizing/log evidence of each job before blaming instructions; every brief touching AI instruction files names BOTH backend and dist copies; start a fresh helper when one passes ~150k context.

## 2026-12-20 — Antigravity — MiniMax H3 video harness proof and fix-until-clean loop

Task: Finish proving MiniMax H3 video features with the test harness (batch1220_d paid + free offline/live checks) in a fix-until-clean loop.
Numbers: Main chat 32 steps (47% batched, longest single-look run 4), 2 Hydrogen helpers reused across all rounds (harness-runner 143 steps, implementer 16 steps). Total 191 steps, 0s foreground waits >60s, 97% prompt cache hit, 0 protected Claude/Kilo files touched, 6 explicit commits (no git add -A), 2 exe builds (one per fix batch).
What went well: Reused the same 2 Hydrogen helpers across all 3 harness rounds and 2 fix batches; main model never babysat a build or harness run (used schedule timer for the 4:20 PM Claude limit reset instead of polling); caught and fixed the concurrent pip-install race that caused VideoHelperSuite 409 failures and >4.5-min boots, plus 4 other real bugs; proved the last 2 items (#ah-v-title and Kept finished still) with  free checks on the fresh H3 videos instead of paying for a 4th pod.
Misses: Main chat had one 4-step run of single look-only calls while tracing ah-v-title -> openViewerWithList -> resolveGalleryItem; could have read outputsPanelItems + resolveGalleryItem in one batch. Harness-runner used Start-Sleep in 4 small launcher checks instead of pure event waits.
Strategy for next time: When tracing a UI bug across two frontend files (e.g. ah_create.js -> ah_gallery.js), batch both greps/reads in one turn; keep reusing free checks against fresh on-disk outputs whenever only UI/sidecar wiring remains to prove.

## 2026-12-20 — Antigravity — Video generation overhaul, Wan 2.2 A14B MoE, LoRAs, and cinema UI

Task: Explore and enhance video generation, get Wan 2.2 A14B High+Low MoE working and frame-tested against MiniMax H3, repair/add video LoRAs, add H3-vs-Wan open questions, and ship glassmorphic video UI tools.
Numbers: 37m 11s total, 4 subagents (2 investigators, 1 Hydrogen implementer, 1 Hydrogen harness-runner), 159 steps (46 main / 113 helpers), 52% batched, 0s foreground wait >60s, 2 builds (initial + post-harness fix), 0 Claude/Kilo files touched, 0 pods left running.
What went well: Delegated broad code investigation, full multi-file implementation/build, and full harness execution + visual inspection to Gemini Hydrogen helpers; caught 3 real bugs (HF relative redirect 502, viewer not closing on Extend, still-gate banner overlap) before any pod spend; verified Wan 2.2 A14B High+Low MoE live end-to-end and compared actual frames against H3.
Misses: (1) Main chat ran 1 small Civitai discovery script twice due to a quote syntax error and a wrong keyword arg (`model_type` vs `types`) — checking function signature first would have saved 2 turns; (2) Main chat checked `hunt_results.txt` twice while a buffered python script was still running (use `-u` and wait for task notification); (3) Harness runner did 4 sequential look-only steps once.
Next time: Always pass `-u` to background Python scripts, check helper function signatures before scripting, and remind harness-runner to batch screenshot/log reads.

## 2026-12-20 — Antigravity — Wan 2.2 full-MoE realism, Extend fix, WS reconnect, and overlapped pod boot

Task: Fix Extend end-of-clip bug, fix Wan 2.2 A14B realism (shift=5.0, no LightX2V, sequential MoE VRAM sizing, ComfyClient WS reconnect, overlapped ComfyUI+custom-node pip boot), and verify clean 720p full-MoE Wan 2.2 frames against MiniMax H3.
Numbers: 3h 35m total (across follow-up rounds), 4 subagents (2 investigators, 1 Hydrogen implementer, 1 Hydrogen harness-runner), 355 steps (88 main / 267 helpers), 39% batched, 0s foreground wait >60s, 7 builds (1 per fix batch), 97% cache hit, 0 Claude/Kilo files touched, 0 pods left running.
What went well: Every real bug caught by the live harness was fixed systematically (Extend end-of-clip, Wan shift=5.0 + node order, sequential MoE VRAM sizing for 24 GB cards, ComfyClient WS reconnect at 15m, overlapped pod boot cutting 33.9 GB boot to 84.7s), and 720p 16-step full-MoE Wan 2.2 (NO LightX2V, CFG 3.5) achieved dramatic photorealism matching H3's lighting/identity fidelity with zero artifacts.
Misses: (1) Main chat ran 5 sequential look-only steps once while inspecting runpod_manager.py (`PodState` / `wait_until_comfy_ready`) — batching those 3 reads into one turn would have saved steps; (2) Main chat checked `PodState` fields only after the implementer guessed `boot_downloads` — verifying dataclass fields in the implementer brief prevents a wasted rebuild+pod attempt; (3) Chat grew to 88 main steps (~209k avg context/step) across the iterative Wan tuning loop — starting a fresh chat for the next video experiment batch will keep context lean.
Next time: Always include exact dataclass field names (`PodState`, `RunPodManager`) in implementer briefs, batch all related file reads into one turn, and start a fresh chat once a multi-hour tuning loop closes.

## 2026-12-20 — Antigravity — Fix start_pod image VRAM hijack and add Create generator controls

Task: Diagnose image 48 GB VRAM floor bug (start_pod video hijack) and implement Create view Options A + C Generator Controls UI.
Numbers: 8m 10s total; main 13 steps (77% batched), Hydrogen implementer 15 steps (67% batched); 89% cache hit; 1 background exe build (RESULT: ALL MARKERS IN BUNDLE); 0 protected file writes; 0 app kills; 1 explicit-path commit (7874119).
What went well: Diagnosed root cause cleanly with exact log + code evidence (backend/context_fetchers.py:600 missing video=False), presented one consolidated plan and waited for approval, delegated the 5-file implementation + exe rebuild + commit/push to a Gemini Hydrogen helper in one shot, and verified by diff.
Misses: One PowerShell syntax error on the first log-search command cost 1 retry step; 8 main-model log/code reads could have been ~2 steps fewer with a wider initial Select-String pattern for the pod launch timestamp.
Next time: Use Select-String directly (not piped foreach blocks) when searching large logs on Windows PowerShell 5.1, and pull the pod-launch window in the very first log search alongside the reuse window.

## 2026-12-21 — Antigravity — Simplify Create controls, fix blur/attach/session-plan, add keep-app-open rule

Task: Follow-up fixes — simplify Create controls ("Guide the Agent") with real document.body portal blur and Base Model Families, smart Mode: Auto guidance, fix duplicate Plan card on session switch, fix Animate-into-a-video attachment bug, verify parked pods, and add keep-app-open Antigravity rule.
Numbers: 9 main steps (67% batched, 87% cache hit), reused existing Hydrogen implementer helper in parallel with main-model rule edits; 1 background exe rebuild (RESULT: ALL MARKERS IN BUNDLE); 0 protected Claude/Kilo writes; 2 clean explicit-path commits (35eba26 + rules/retro).
What went well: Reused the existing Hydrogen helper instead of cold-starting a new one; edited Antigravity rule files on the main model in parallel while the helper implemented the 4 code files and rebuilt the exe; caught that the detached app process had not stayed open after the background build shell exited and immediately launched it for the user.
Misses: Average main-model context reached ~222k/step because this was a second task in the same chat — next time suggest /newchat right after closing the first task. Also verified Get-Process ComfyRunPodDashboard explicitly instead of trusting build_report.log's "Launching the dashboard" line.
Next time: After any background build_exe.bat finishes, always verify with Get-Process ComfyRunPodDashboard and Start-Process if it isn't running so the user never has to open it manually.

## 2026-12-21 — Antigravity — Open reports batch + video flicker fix

- Tool: Antigravity (Gemini Neon main + 4 Gemini Hydrogen helpers)
- Task: Open reports batch (5 fixes: aria2c flags, double-P & anchored Civitai confirm, persistent Published status, zero-flash hide-images startup, gallery video thumbnail flicker) + GPU race price cap diagnosis
- Numbers: 18 main steps / 41 helper steps (59 total, 64% batched); 91% cache hit; 1 background build; 0 foreground waits >60s; 15m 3s total
- What went well: Parallel 3-way Hydrogen investigation + single Hydrogen implementer for 13 files and exe rebuild kept main chat lean; clean diff review and exact report status flips.
- Misses: Took 3 sequential slices of backend/agent_loop.py while tracing the auto-pick bug instead of one wider read; verified app wasn't running after build and re-launched it.
- Next time: Read the full launch_pod handler in one 250-line read when tracing GPU selection, and always verify ComfyRunPodDashboard.exe is running right after build.

## 2026-12-21 — Antigravity — GPU race cloud filter + ffmpeg CREATE_NO_WINDOW

- Tool: Antigravity (Gemini Neon main + reused Gemini Hydrogen implementer)
- Task: Follow-up — GPU race auto-pick pinning fix, filter unavailable RunPod clouds (secureCloud/communityCloud), hide ffmpeg console window (CREATE_NO_WINDOW)
- Numbers: 26 main steps / 49 helper steps cumulative (75 total, 57% batched); 93% cache hit; 2 builds total (1 per approved batch); 0 foreground waits >60s; 25m 25s total
- What went well: Reused existing Hydrogen implementer (avoided cold start); verified live RunPod GraphQL secureCloud/communityCloud fields before editing; clean diff and app left running (PID 9688).
- Misses: First ffmpeg thumbnail implementation omitted Windows CREATE_NO_WINDOW, causing console window flashes in the packaged GUI exe and requiring a second build; implementer ran 1 brief sleep checking post-build process.
- Next time: Always include creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) in every Windows subprocess brief from the start.

## 2026-12-21 — Antigravity — Fix overlapped-boot ComfyUI deadlock

- Tool: Antigravity (Gemini Neon main + Hydrogen investigator & implementer)
- Task: Diagnose A40 boot failure & fix overlapped-boot _poll_boot_progress deadlock in backend/runpod_manager.py
- Numbers: 34 main steps / 78 helper steps cumulative (112 total, 40% batched); 94% cache hit; 3 builds total (1 per approved round); 0 foreground waits >60s; 57m 19s total
- What went well: Hydrogen log investigator pinpointed the exact overlapped-boot continue deadlock and live aria2c 339 MiB/s recovery; 6-line fix applied, verified, rebuilt (ALL MARKERS IN BUNDLE), app re-launched, and pushed cleanly.
- Misses: Ran the 3rd exe rebuild from the main chat instead of delegating to the warm Hydrogen implementer; log investigator ran 29 mostly unbatched steps (3% batched).
- Next time: Even for a 1-file fix that requires an exe rebuild, hand the rebuild to the warm Hydrogen implementer so main-chat builds stay at 0; remind investigators to batch parallel log reads.

## 2026-12-21 — Antigravity — ETA-based aria2c throttle reset + Models downloaded fix

- Tool: Antigravity (Gemini Neon main + reused Gemini Hydrogen implementer + Hydrogen log investigator)
- Task: Fix Models downloaded stuck-wait check, add ETA-based aria2c throttle reset, relax speed floor to 256K
- Numbers: 43 main steps / 96 helper steps cumulative (139 total, 37% batched); 95% cache hit; 4 builds total (1 per approved round; this round delegated to helper); 0 foreground waits >60s; 1h 17m total
- What went well: Delegated both the log investigation (10 steps) and the full implementation + exe rebuild + app-running check (8 steps) to Hydrogen helpers; zero main-chat builds this round; clean diff review.
- Misses: Earlier round's --lowest-speed-limit=1M was too strict for slow Community LoRA links (caused 17 aborts / 2 failed LoRAs before we relaxed it to 256K + ETA reset).
- Next time: Test per-file download floors against slow Community multi-file bandwidth (~1-6 MiB/s per file) before shipping; keep delegating every build to the warm Hydrogen helper.

## 2026-12-21 — Antigravity — Fix ETA throttle reset crash and sparse-file progress

- **Task:** Diagnose why the `aria2c` ETA throttle reset did not work on the `02:00-02:09 CST` run and fix it (+ sparse-file progress/speed measurement).
- **Numbers:** 23 total steps (Main: 7 steps, 57% batched; Hydrogen investigator: 7 steps, 86% batched; Hydrogen implementer: 9 steps, 44% batched). 1 background build (`RESULT: ALL MARKERS IN BUNDLE`), 1 explicit-path commit (`04e831b`), 0 foreground waits >60s, 0 protected files touched, 0 app kills. Tokens: In 522,931 / Cache R 2,130,092 (80% hit) / Out 29,275.
- **What went well:** Plan-before-edit followed cleanly; broad log digging went to a Hydrogen investigator; multi-file edits + exe rebuild + commit/push went to a Hydrogen implementer; reading `pod_status_helper.py` in parallel with defining the investigator immediately caught the missing `subprocess` import, and checking the investigator's open question caught the sparse-file (`os.path.getsize` vs `st_blocks`) progress/speed bug in the same pass.
- **Real misses:** None major. Minor: main chat read 120 lines of `all.log` directly to verify the investigator's open question (flagged as 1 app-log read in main chat, though it was a targeted 1-file lookup).
- **Strategy for next time:** Keep this exact split (Hydrogen investigator for logs -> Neon diagnosis & plan -> Hydrogen implementer for edits + background build + push), and ask the investigator upfront to include the exact `aria2c` summary line alongside any discrepancy it flags.

## 2026-12-21 — Antigravity — Fix overlapped-boot Models downloaded deadlock and 2.5x image VRAM cliff

- **Task:** Diagnose and fix the 44.4 GB image VRAM cliff (`1440x1920`) and the overlapped-boot `Models downloaded` deadlock in `wait_until_comfy_ready`.
- **Numbers:** 6m 9s total; main chat: 4 steps, 0 builds, 0 app-log reads, 0 foreground waits >60s, 0 protected files touched; reused both existing Hydrogen helpers (`investigator` + `implementer`) via `send_message`. Tokens (main): In 18,495 / Cache R 551,810 (97% hit) / Out 6,767. Build (`RESULT: ALL MARKERS IN BUNDLE`) and commit (`bcdce57`) ran in the Hydrogen implementer.
- **What went well:** Reused both warm Hydrogen helpers instead of spawning new ones; diagnosed both root causes in one investigator pass, proposed a clear plain-English plan, waited for user approval, and shipped in 6 minutes total.
- **Real misses:** None.
- **Strategy for next time:** Continuing existing Hydrogen helpers via `send_message` on follow-up bugs in the same area keeps main-model cost tiny (4 steps, 97% cache hit).

## 2026-12-21 — Antigravity — Overhaul usage-limit rules, scorecard, and learnings loop

- **Task:** Diagnose rapid Antigravity weekly quota burn (184M tokens in 36h) and overhaul the shared usage-limit rules, retrospective scorecard, and learnings feedback loop for both Antigravity and Claude Code.
- **Numbers:** Main chat (`gemini-4-neon-medium`): 15 API steps (55% batched, 1.25M prompt, 25k out, avg 83k/step). Helper (`gemini-4-hydrogen-low`): 5 API steps (50% batched, 172k prompt, 10k out, avg 34k/step). 0 foreground waits >60s, 0 builds needed, 0 protected Claude/Kilo files touched, 0 app kills.
- **What went well:** Measured actual 36h transcript data before recommending fixes (caught that 73% of spend was helpers, 88M tokens from 76 `schedule` timer-polling loops, and 200k+ helper bloat); delegated script upgrades to a `Gemini Hydrogen (Low)` helper in parallel while the main model edited the policy/skill docs; diff review immediately caught two subtle bugs in `record.js` (repeat-miss regex scanning "What went well" lines and missing Claude `subagents/` transcripts) before committing.
- **Real misses:** Briefly mis-stated Gemini Carbon as lighter than Neon before checking the live docs (user caught it; verified immediately with `search_web`).
- **Strategy for next time:** Always verify Antigravity model hierarchy against live docs before naming tiers; keep delegating code/script tasks to `Gemini Hydrogen (Low)` helpers in parallel with main-model policy edits.

## 2026-12-21 — Claude Code — Claude usage-limit fixes: scorecard thresholds, window rollup, size hook

- Tool: Claude Code (Opus main + 1 Sonnet implementer)
- Task: Diagnose early weekly-limit burn; scorecard 50/40-step + 100k thresholds and --window rollup; chat-size warning hook; helper SIZE LIMIT hand-off
- Numbers: main ~20 AI turns at ~74k avg; helper 6 turns at 62k avg; 0 builds, 0 foreground waits, 1 commit (8bd9290)
- Findings: last 7 days Opus 2,212 turns / 459M context; 4 marathon chats (670/502/351/338 turns, ~220k avg, 2-8 compactions) were ~90% of Opus usage; helpers of 100-240 turns at ~200k. Output tokens are tiny vs context (1.7M vs 459M).
- Went well: measured before proposing; rule wording by main in parallel with helper on code; diff review only.
- Misses: low batching % (sequential lookups in investigation phase could have been one step).
- Next time: rely on the chat-size hook; start fresh chats at the warning; fresh helpers past ~35 steps.

## 2026-12-21 — Claude Code — Claude usage-limit gaps: stall watcher, helper polling flag, retro repeat-miss rule

- Tool: Claude Code (Opus main + 1 Sonnet implementer)
- Task: Close gaps vs Antigravity's usage overhaul: background stall watcher for harness-runner (no polling), scorecard helper-polling flag, retro repeat-miss rule + limit checklist
- Numbers: main ~35 AI turns this chat in total (under 50); helper 9 tool uses; 0 builds; commit c201eef
- Findings: 7-day helper polling counts: harness-runner 73 / 44 / 36 calls - the main cause of 150-240 step helpers.
- Misses: first pass of the usage fix missed Antigravity's polling ban; a side-by-side diff of the other tool's overhaul commit should have come first.
- Next time: when mirroring another tool's rule change, diff its whole commit before planning.

## 2026-12-21 — Claude Code — Long-form video stage 1

Task: long-form video stage 1 (8-10 s default, remove anchor examples, director-level originality, physics prompting, AI-designed colour grade) plus 14 tracking reports.
Numbers: main 18 steps / 84k avg; investigator 7 / 53k; web research 8 / 65k; implementer 60 / 119k (over the 40/100k cap).
Went well: research and app audit ran in parallel in the background; plan gated; main model did no build or polling; review by diff.
Misses: one five-item implementer brief made a 60-step, 119k-average helper; the 3 s example had slipped past the existing no-examples rule because that rule only loaded with the instruction files.
Next time: split large instruction-plus-code briefs into two parallel helpers (text edits / code+build) so each stays under 40 steps.

## 2026-12-21 — Claude Code — Long-form stage 1 test review

Task: long-form stage 1 test review + hand-off. Test video failed (pod disk sized only for first job's models; model check counted a partial file); image AI asked a question instead of planning; amber/blue palette attractor seen. Diagnosis by investigator (12 steps), main model reviewed only. Test-prompt rules added to CLAUDE.md on user request. Hand-off to new chat for fixes + open long-form reports + no-auto-terminate change.
Miss: chat passed ~30 main steps across two tasks; handed off at the right time.

## 2026-12-21 — Claude Code — Park pods, disk sizing, edit-card redesign

Task: park-instead-of-terminate, disk sizing for whole plan, short-disk/missing-model stop, edit-card redesign, AI plan-now/fresh-palette/model-reason rules.
Numbers: main 16 steps 72k avg; code implementer 57 steps 136k avg (over cap); others small.
Misses: the code brief mixed three unrelated items (pods, disk, edit-card UI) in one helper -> bloated past 40 steps.
Strategy: split code work by area into parallel helpers when a brief has 3+ unrelated items.

## 2026-12-21 — Claude Code — Parked pod labels, panel, confirm cards

Task: parked-pod purpose labels, one size rule, parked-pods panel, edit confirmation cards, park-only-when-set-up + replace woken pods missing nodes.
Misses: an implementer invented a new 300 s cap that terminates pods (a user-owned kill threshold) without asking; briefs must forbid inventing any new time limit that can kill a pod. Frontend/backend parallel helpers guessed different endpoint paths - fix the API contract in both briefs up front.

## 2026-12-22 — Claude Code — Park quick-check, all race losers, gallery pieces, session/card fixes

Task: park check/race losers/gallery pieces/session fixes + New Chat suggested-task rule. Main 35 steps, 99k avg; 6 helpers (screen implementer 49 steps / 98k avg - too big, 8 items + mid-run add-on). Misses: main avg context at the 100k line because the chat absorbed 4 user mid-turn additions instead of handing to a new chat sooner; screen helper overloaded (5 items + 3 add-ons via SendMessage); early log reads were noisy (no uvicorn/PodGPU filter on the first grep); I misread a 34-byte file as "empty" (Get-Item rounding to KB). Went well: parallel pod/screen helpers, build waited safely for pod stop, every helper briefed one-shot. Next time: filter noise (uvicorn|PodGPU|TimeLock|NodeReg) on the first log grep; split screen briefs at 4 items; check exact byte sizes before calling a file empty.

## 2026-12-22 — Claude Code — Long-form stage 2: 768p+upscale, piece card

Long-form stage 2 start (768p+upscale, piece card). Main 18 steps / 68k avg; helpers 27/90k, 25/71k, 4/48k. Plan-before-edit OK, parallel helpers, one build by helper. Misses: brief assumed lower-fps rendering saves time without checking the H3/Wan nodes have no fps input (helper caught it); FlashVSR named in plan before verifying a ComfyUI pack exists; build helper ran a 1m41s foreground wait. Next time: verify a speed idea's mechanism (node inputs) before putting it in a plan.

## 2026-12-22 — Claude Code — Long-form 7 AI upscaler

Task: Long-form 7 real AI video upscaler (FlashVSR default, SeedVR2/lanczos options, early background model download). Commit c1e0e7c.
Numbers: main 15 steps / 71k avg; investigator 6/43k; web research 7/54k; implementer 30/95k (near cap).
Went well: parallel investigator + web research, one question round, implementer did all edits, review by diff, no rebuild per mandate.
Misses: implementer near 100k avg context (brief covered 7 items incl. AI text) - should have split text vs code per rule 15; web helper got interrupted by user (resumed fine).
Next time: split AI-instruction edits into a second parallel helper when a brief has 5+ items.

## 2026-12-22 — Claude Code — Long-form 7 rule promotion

Task: Long-form 7 real AI video upscaler (FlashVSR default, SeedVR2/lanczos options, early background model download). Commit c1e0e7c.
Numbers: main 15 steps / 71k avg; investigator 6/43k; web research 7/54k; implementer 30/95k (near cap).
Went well: parallel investigator + web research, one question round, implementer did all edits, review by diff, no rebuild per mandate.
Misses: implementer near 100k avg context (brief covered 7 items incl. AI text) - should have split text vs code per rule 15; web helper got interrupted by user (resumed fine).
Next time: split AI-instruction edits into a second parallel helper when a brief has 5+ items.

## 2026-12-22 — Claude Code — Long-form 9 motion recipes

Task: Long-form 9 built-in Wan 2.2 motion LoRA recipes (c56378a) + new report Long-form 14.
Numbers: main 13 steps avg 66k; investigator 10 steps avg 45k; implementer 9 steps avg 66k; no waits.
Misses: two single look-ups early (report heading grep twice) could have been one; otherwise clean plan gate, helpers did research and code.
Next time: grep report headings with a broad pattern once.

## 2026-12-22 — Claude Code — Long-form 8 WanH3 Hybrid

Long-form 8 WanH3 Hybrid chat (2026-12-22). Main 25 steps / 85k avg. Helpers: investigator 8, web-fetch 3, implementer ac2ade 38 steps at 124k avg (too big), two follow-up implementers 5 and 8 steps (good, run in parallel, text vs code split).
Misses: first implementer brief bundled pack research + 4 code items + frontend -> 124k avg; first brief also let the helper decide to skip Wan LoRAs, the core of the feature (brief should have said "Wan LoRAs must apply"). Low batching (18%).
Strategy: briefs state the feature's must-keep goal explicitly; split research-then-code briefs into a short research helper first.

## 2026-12-22 — Claude Code — Long-form 14 continuity

Task: Long-form 14 continuity across chained pieces (H3/hybrid 5-frame carry, overlap trim, timed beats, Wan 2.2 long videos via SVI). Main 22 steps / 84k avg; 8 helpers. Good: plan gated twice, measured real joins before fixing (dropped colour-match/blend), parallel text+code helpers, no builds by main. Misses: Wan implementer ran 45 turns at 137k avg and H3 implementer 102k avg (briefs too big: Wan chaining + planner + boot set + fallback + edge fix in one); a helper ran a 2-minute foreground repo grep. Strategy: split chaining work into planner/boot-set helper and graph helper; helpers run long greps in background or scoped to backend/.

## 2026-12-22 — Claude Code — Long-form 15 pseudo-hybrid

Long-form 15 pseudo-hybrid. Main 13 steps, 74k avg; research + investigator helpers in parallel (7 steps each); two parallel implementers (text 7 steps; code 27 steps at 127k avg - over the 100k cap).
Misses: code brief combined graph builder + plumbing + frontend + fallbacks in one helper -> high context. The text helper's brief did not list every file the code would require (interpolation model, umt5, Wan VAE), so the main model had to patch the AI rule afterwards.
Next time: split graph-builder and plumbing/frontend into two helpers; once code finishes, pass its "requirements" list to the text helper (or run text after code).

## 2026-12-22 — Claude Code — Long-form 10 script and shot list

Task: Long-form 10 (script + shot list approval card, rough estimate, 30 s auto-approve). Main 13 steps, avg 68k; investigator 5 steps; two parallel implementers (text 9 steps, code 16 steps, 82k avg). Plan gated, user approved once. Misses: the hand-off delete and the report-heading listing ran as one foreground PowerShell call (71 s wait); two single look-ups in a row after the investigator report. Strategy: keep the text/code split with a fixed field contract up front; it kept both helpers small.

## 2026-12-22 — Claude Code — Long-form 11 cast sheet

Task: Long-form 11 character consistency (cast sheet, gap-fill, video face swap option). Main 13 steps avg 64k; text helper 5 steps; code helper 25 steps avg 95k (near cap); investigator 4 steps. No builds/tests (user decision). Plan gated, one question round. Miss: code helper near 100k avg context with 4 items across 7 files - could have split UI/setting from graph swap. Strategy: split code briefs touching graph builders + UI into two helpers.

## 2026-12-22 — Claude Code — Long-form 11 rule promotion

Task: Long-form 11 character consistency (cast sheet, gap-fill, video face swap option). Main 13 steps avg 64k; text helper 5 steps; code helper 25 steps avg 95k (near cap); investigator 4 steps. No builds/tests (user decision). Plan gated, one question round. Miss: code helper near 100k avg context with 4 items across 7 files - could have split UI/setting from graph swap. Strategy: split code briefs touching graph builders + UI into two helpers.

## 2026-12-22 — Claude Code — Long-form 12

Long-form 12 (timeline, film record, transitions, film-wide grade). Main 29 steps / 88k avg; investigator 9; frontend implementer 19 / 78k; backend implementer 30 / 113k (over 100k cap). Misses: backend brief bundled film store + queue hooks + drafts + report edits -> bloated helper; only 16% batched steps. Incident: dist\Reports_to_make.md had been re-saved with wrong encoding (mojibake "â€”") so the app parsed only 2 reports; repaired by line-wise cp1252->utf8 round-trip, 108 parse. Strategy: split backend briefs by store/queue vs. re-render/drafts; never edit dist text with re-encoding tools; verify report count after edits.

## 2026-12-22 — Claude Code — Long-form pre-test audit + video default sets

Long-form pre-test audit + video default model sets (2026-12-22). Main ~35 steps; 6 helpers (2 investigators audit, 1 investigator early-pod research, backend/frontend implementers in parallel, then text implementer). Audit found no missing LF feature; gaps fixed: approval-card film id, tracking report tidy, examples sweep, seeds verified. New: per-model video default sets, approval for default-set changes (image+video), early pod sized from length (8 s fallback), settings view + approval card. Misses: backend implementer reached 29 turns at 115k avg (over 100k) - brief combined 6 items incl. film-id + seeds investigation; main chat did a few small single lookups (handoff delete history, default_models) in sequence. Strategy: split backend briefs over ~4 items; batch main lookups.

## 2026-12-22 — Claude Code — LF final rebuild + harness pass (handed off)

Task: LF final rebuild + paid harness pass (not finished; handed off).
Numbers: main 56 turns / ~100k avg; helpers: 3 harness-runners (48/117k, 12, 41/95k), 5 implementers (largest 31/132k).
Went well: one question round up front; builds and harness all in helpers; parallel implementers (cards / WanH3); found+fixed proposal routing, card placement, WanH3 pseudo-hybrid, harness live control + timing.
Misses: first harness brief did not demand extensive screenshots or real-user prompts (user had to ask); I first claimed "card never appears" without checking that cards rendered are not logged; harness-runners still used sleep/wait checks (26 calls total) despite the stall-watcher rule; WanH3 helper ran 132k avg; main chat passed 50 turns.
Next time: harness brief template always includes screenshots+frames, priority order, real-user minimal prompts from past history, Haiku start for explicit cases; hand off main chat at ~40 turns.

## 2026-12-22 — Claude Code — LF stall diagnosis + speed defaults + consolidated tests

Task: LF final harness pass - stall diagnosis, speed defaults (small canvas + upscale), AI text, consolidated T1-T4 cases.
Numbers: main 33 steps / 88k avg; helpers 7 (largest harness-runner 52 steps/91k with 15 wait calls; case writer 35/125k).
Misses: used PowerShell after the user had said Bash only (now memory + briefs). Brief asked for low-fps+RIFE for all videos without first checking H3/Wan have an fps input (rule 20 repeat; helper caught it). Harness-runner polled 15x despite the no-loop line. Case writer passed 125k avg. Case writer asserted H3 fps<24 against the approved plan.
Good: plan gate kept, parallel helpers, root cause from pod log in 3 steps, rules for whole-app testing added.
Next time: verify node inputs before proposing a speed technique; split case-writing briefs (T1 film steps vs T2-T4).

## 2026-12-22 — Claude Code — Long-form paid loop T1/T2

Long-form paid test loop (T1/T2) chat. 53 main turns ~100k avg. Misses: test prompts never named a model so T1 tested WanH3 not H3 (user had to catch it) - verify each test case actually exercises its target before a paid run; harness runners exceeded 40 turns and polled (7-12 sleep/check calls); main did one-at-a-time look-ups. Good: parallel implementers while harness ran, one build per batch. Next: check prompt -> expected model/path offline before any paid run.

## 2026-12-22 — Claude Code — Long-form loop: T1 fixes, H3 1344x768, job_name

Task: long-form test loop - T1 H3 diagnosis, VRAM floor fix, canvas rules, T1 run, H3 1344x768, job_name, build-then-test.
Numbers: main 32 steps, 87k avg. Helpers 8; implementer a87b84 28 turns 103k avg (continued past cap for build); harness-runner 41 turns, 20 sleep/wait calls (polling again despite brief).
Misses: harness-runner still polls; continued an implementer for the build instead of fresh; runner forgot case timeouts (now in cases).
Strategy: use the new CRD_BUILD_THEN_TEST so one helper builds+tests; runner brief must name stall_watch.js explicitly.

## 2026-12-22 — Claude Code — Long-form T1 H3: evidence stall check, shot-list rule, single-instance guard

Main chat stayed short; all edits, builds and paid runs went to helpers. Misses: two build-then-test harness runners ran 45-49 turns (~85k avg) because build + 45-min paid run + analysis sat in one helper; one runner did 7 wait/check calls. Round 2 was wasted by a self-made bug (build script and harness each opened an app). "build 3" main-chat count is greps of build_exe.bat, not builds. Next time: split build (implementer) from the long paid run (runner) so neither passes 40 turns.

## 2026-12-22 — Claude Code — H3 smoothness, film fixes, T1 on L40, GPU ladder

Task: H3 smoothness diagnosis, film/queue/thumbnail fixes, T1 on L40 with 5 H3 LoRAs, GPU ladder.
Numbers: main 50 steps / 88k avg; harness-runner a6f170 69 turns / 119k avg (over cap); runners polled 5x and 4x.
Misses: the paid T1 runner did setup (LoRA data repair, case changes) + run + analysis in one helper and bloated; runners still used sleep/check calls; the main model took a wrong hypothesis (LoRAs) to the user before checking native render size vs upscale history (git log showed the upscale-by-default commit in one grep).
Next time: before diagnosing a quality regression, compare the good and bad outputs' resolution/fps/frames AND git log of render-default changes between their dates first; split paid runs into setup helper + run/analyse helper.

## 2026-12-23 — Claude Code — Full-size video + T1 PRO 5000

Task: full-size video default, Wan RIFE fps, 5 s clips, frontend fixes, paid T1 on RTX PRO 5000.
Numbers: main 20 steps 82k avg; 5 implementers 9-24 steps fine; harness-runner 78 steps 112k avg, 40 sleep/wait calls (polling again despite brief naming stall_watch.js).
Misses: harness-runner bloated and polled; frontend/backend parallel helpers had no agreed settings endpoint (fixed by SendMessage mid-run).
Strategy: split paid run into a setup/launch runner and a short analyse runner; fix the exact endpoint path in parallel briefs before launch.

## 2026-12-23 — Claude Code — Outputs redesign + stills/gallery/grade fixes

Task: Outputs panel chronological redesign, moved-stills 404 fix, gallery hides film clips + viewer clips strip, colour grade off by default, T1 fixes a-e. Main 14 steps / 73k avg; 1 investigator + 5 implementers (7-25 steps each, 54-82k avg), all under caps. Plan gated; 4 parallel helpers split by file ownership worked with no conflicts. Miss: AI-text helper changed wording that build markers quote, causing a first stale-bundle result; next time any brief that edits AI rule text also updates scripts/verify_built_exe.py markers.

## 2026-12-23 — Claude Code — Long-form test loop + crash pod leak

Task: outputs redesign + autonomous long-form test loop. Main ~55 steps, ~115k avg (over cap; user asked to stay in chat). Helpers all under 35 steps. Misses: (1) a paid pod billed ~7 h after VS Code crash killed the app hard - the main model did not check pod state on resume until the user asked; (2) chat ran past the 50-step cap.

## 2026-12-23 — Claude Code — Pod watchdog + T3a + parking audit

Task: pod watchdog after hard app kill; T3a pseudo-hybrid paid run; parking audit.
Numbers: main ~30 steps; implementer 23 turns/100k avg; harness-runner 41 turns/90k avg, 13 wait checks.
Misses: harness-runner exceeded 40 turns and polled 13x despite stall_watch rule; implementer brief bundled guard+startup marker+fallback+harness (5 items) in one helper (rule 21/24); T3a launched without checking the case wait cap vs expected film length (~25 min/shot) -> paid run wasted.
Good: pod check first, evidence-based diagnosis, guard live-verified, parking audit found park setting OFF before any code change.
Next time: before a paid long-form run, compute expected render time vs case timeout offline.

## 2026-12-23 — Claude Code — Time-lock off, Park button, speed research

Task: time-lock off switch, Park button + harness parking, speed research for long-form video.
Numbers: main 37 steps / 86k avg; implementer 31 steps / 91k avg; harness-runner 39 steps, 16 sleep/check calls.
Misses: launched a paid H3 run before sweeping every speed option although speed was the stated goal of the long-form reports (user lost money on a useless run). Runner polled 16x despite stall_watch rule. Stop order to runner was not delivered in time; main had to delete pods via GraphQL. Raised the negative-prompt issue after the user said to ignore it. Implementer brief missed teardown kill-all paths, needed 2 follow-ups.
Strategy next time: before any paid test, read the feature's stated goal and exhaust every fix for it first; to stop a paid run, TaskStop the runner and terminate pods directly.

## 2026-12-23 — Claude Code — Repeat-miss promotion: batching

Promotion of repeat miss: unbatched steps.

## 2026-12-23 — Claude Code — Long-form speed fixes + H3 run attempts

Task: long-form video speed fixes (sage, cu130 on Ada, speed switches, stage timing, gallery hides segments) + paid H3 run attempts.
Numbers: main 55 turns / 103k avg; harness-runner af33aa 48 turns / 96k avg, 8 sleep/check calls.
Misses: (1) I stopped the first paid run and briefed the runner "stop at the first sign of trouble", so the run restarted 4 times (refusal, sold-out GPU) instead of recovering in-run; user corrected this. (2) cu130 first built a whole new venv (184 s boot) - should have reused base python from the start. (3) I continued the same runner past 35 turns via SendMessage. (4) Main read the app log 8 times instead of an investigator.
Good: parallel helpers for code; caught the video-flag ordering bug before any paid run.
Next time: runner briefs say "recover in the same run"; fresh runner after ~35 turns; one investigator for log digging.

## 2026-12-23 — Claude Code — H3 speed paid runs + harness/app fixes

Task: long-form H3 speed paid runs (5 runs, none rendered). Main 59 turns / 105k avg (over limit). Misses: claimed a GPU fallback existed without wiring it; first harness restart without root-causing (first-send race found only on run 3); runner briefs did not pre-check VRAM floor vs clip length (8 s H3 clip = 53 GB > 48 GB); runners still did 6 sleep/check calls each. Good: harness bugs found from log evidence and fixed; app download-wait bug fixed; cleanup verified each run. Next time: offline pre-check of a paid case (prompt -> plan VRAM floor vs card) before spending; hand off at ~40 turns.

## 2026-12-23 — Claude Code — H3 5s clip rule + segmenter canvas fix + L40S run

Task: H3 5 s clip rule + segmenter missing-canvas fix + paid H3 run on L40S. Main 31 steps / 86k avg; implementer 11 steps / 62k; harness-runner 54 steps / 108k (over cap), 4 wait checks.
Misses: (1) the segmenter canvas fix was not checked offline against its own free-room budget, so it began cutting every 5 s H3 clip into 2x90 pieces (45% wasted frames, seams, 7.3 s clips) - found only in a paid run. (2) Runner passed 40 turns / 100k. (3) Several single look-ups in the main chat.
Strategy: after any change to video sizing, run plan_segment_frames offline for the common case (124 frames H3 on 48 GB) and compare with the VRAM floor before paying for a run.

## 2026-12-23 — Claude Code — H3 LoRA explainer + 8 long-form fixes + run 9

Task: LoRA explainer + 8 approved H3 long-form fixes + paid H3 run 9. Main 20 steps, 82k avg; helpers 5/9/15/17/34 steps (all under 35; one implementer at 96k avg). Misses: (1) LoRA explainer was folded into the helper-launch message, omitted add-ons, and repeated the hand-off's unverified claim that the AI chose the stack - the test case itself forced all 5 LoRAs (batch1222_b_t1_h3_film_paid line 34-48), so fix 4 targeted the wrong cause; (2) harness-runner did 7 wait/check calls despite stall_watch rule; (3) fix 5 was briefed on a hand-off claim (draft after finals) that a 1-line grep would have disproved; (4) run 9 wasted on a slow pod boot (torch cu130 308 s) that rule 46 already warned about. Next time: verify every hand-off "fact" that drives a fix with one grep before briefing; answer an info-first request as its own message with every asked part (incl. add-ons and intent).

## 2026-12-23 — Claude Code — uv torch install + H3 run 10/11

Task: pod boot variance fix (uv torch install) + H3 film run 10/11. Main 14 steps/73k avg; investigator 4; implementer 8; harness-runner 65 turns/86k avg (over 35-turn cap; it ran two runs incl. AI ladder). Boot fix proven: torch 16 s via uv vs 135/308 s. Miss: runner cap not enforced when the run needed an AI-ladder restart. Next: split runs - one runner per run attempt.

## 2026-12-23 — Claude Code — Video job send-back + H3 run 12

Task: video job send-back to AI (0a4699a, aaa1539), DeepSeek report filed, paid H3 film run 12 + analysis.
Numbers: main 46 steps @111k avg; harness-runner 51 steps @86k with 8 wait/check calls; investigators 6-21 steps.
Misses: harness try-2 dead end (0-plan reply) idled 25 min with a pod billing ~$0.40 - runner relied only on ATTENTION and nobody noticed; runner passed its 35-turn cap; reports-file insert first landed in the intro text (index of '### Report' matched the header prose) - caught by the count check and restored; main chat absorbed several new asks after 100k avg instead of handing off earlier.
Went well: parallel investigators, split code helper, rebuild/harness via helpers, run stopped and pods verified at once.
Next time: hand off at ~40 main turns; harness briefs must treat "slower than expected" soft warnings with no AI progress as a stall; insert report blocks with an anchor that includes the heading date pattern.

## 2026-12-24 — Claude Code — Speed switches, actor log, GPU retry, LoRA search

Task: LoRA search/gallery/drafts/thrust rule + H3 speed switches + actor logging + harness GPU-capacity retry. Numbers: main 52 turns at 113k avg (over limit); helpers mostly 9-26 turns, one at 100k avg.
Misses: followed a hand-off that named a shelved test (pseudo-hybrid) without checking older decisions; hand-off had deferred the user's speed-research decision to an unowned "later chat"; chat ran past 50 turns because new asks were absorbed; a paid run was spent on the wrong test.
Strategy: restate the hand-off decisions list first (new rule in CLAUDE.md); before any paid run, grep past chats/reports for "shelved"/"ignore" on the case's model/path; move new asks to New Chat past ~40 turns.

## 2026-12-24 — Claude Code — WanH3 hybrid rerun + 5 s hybrid rule

Task: rerun paid WanH3 hybrid test; diagnose launch refusal; extend 5 s clip rule to the hybrid (5720adc); runner ALERT rule (d3b2373).
Misses: my run3 brief said "stop if refused again" so the runner killed a recovering run; did not check offline that the planned clip fits the pinned 48 GB card before paying (rule 47 repeat); runners still did 7-8 wait/check calls each; only 8% of steps batched.
Next time: briefs never name a stop condition for an event the app may recover from; run the offline plan/segment check for the pinned card before any paid video run.

## 2026-12-24 — Antigravity — Sync Antigravity rules, skills, hooks, and tools with Claude Code

Task: Sync Antigravity rules, skills, hooks, and tools with Claude Code (Dec 20–24 updates + user decisions on /newchat, chat-size warning hook, MST read-only).
Numbers: 15 main steps (67% batched, 0 longest look-only streak, 0 foreground waits >60s, 0 builds, avg 144k/step across 16 API steps, 2.31M prompt, 79k out, 76% cache hit).
Real misses:
- Average context reached 144k/step because many full Claude rule/memory/transcript files were read directly in the main chat instead of summarizing transcripts through a Hydrogen investigator helper.
- First dry-run test command put protected filenames and write keywords directly in CommandLine, so protect_files.js properly blocked it; moved to a scratch JS script cleanly on the second run.
- Initial GEMINI.md draft hit 25,285 bytes (over the 24,000-byte per-file cap) and needed a trimming pass.
What went well:
- Batched parallel edits/writes per layer (67% batched, 0 single look-only streaks).
- Zero Claude/Kilo/dist/Mods_to_make.md files touched; all syntax checks, hook dry tests, and scorecard checks passed cleanly.
Strategy for next time:
- Delegate broad transcript/log sweeps across 30+ sessions to a Hydrogen investigator helper to keep main-chat context under 100k avg.
- When editing GEMINI.md or always-on rule files, keep an eye on the 24,000-byte cap before writing.

## 2026-12-24 — Antigravity — Add stop guard, pod billing banner, and Orchestrator Neon default

Task: Add Stop guard (auto-launch app + forgot-to-commit/rebuild), SessionStart informational RunPod pod-billing banner, and update /newchat default model to Orchestrator (Neon).
Numbers: Check retro_scorecard.js output after committing.
Real misses:
- Chat grew past 30 steps / 200k avg context because follow-up hook feature requests were added to an already-large chat instead of starting fresh.
- First inline node command for listing recorded model IDs failed twice due to PowerShell quote escaping before switching to Select-String.
What went well:
- Implemented both hooks, registered them, and updated /newchat + GEMINI.md in one parallel batch.
- Verified with dry-run tests covering loop prevention, uncommitted edits, missing rebuilds, and RunPod API key safety.
Strategy for next time:
- Avoid inline `node -e` with quotes in PowerShell 5.1; use a scratch `.js` file or native PowerShell cmdlets directly.
- After finishing a major task when chat_size_warn fires, move follow-up work into the newly created chat.

## 2026-12-24 — Claude Code — WanH3 hybrid paid reruns 6-9

WanH3 hybrid rerun cycle (runs 6-9). Run 6 died: restored pod venv missing tqdm (fixed ba10f3f); harness waited 10 min on a crashed ComfyUI (fixed 414320e: 150 s no-recovery stop). Run 7: harness pressed Retry (= terminate pod) on single rejected race legs, killing won pods; runner then restarted the run (run 8) against the rule (fixed 35e0447). Run 9 succeeded: L40S, 516 s/clip, film made.
Misses: all 3 runners ran 43-48 turns and polled 6-21 times despite stall_watch rule; main model read app logs 8 times itself instead of an investigator.
Next time: runner briefs must cap at 35 turns hard and hand back; main uses investigator for multi-log digging.

## 2026-12-24 — Antigravity — Usage-limit hooks and Fresh Chat escape hatch

- **Task:** Usage-limit optimization hook suite, Fresh Chat escape hatch, and Antigravity/Claude history audits
- **Numbers:** Main 15 steps (50k avg ctx, 77% cache hit); 5 Hydrogen Low helpers (2-7 steps each, 20k-43k avg ctx); 8m 12s total; 0 polling, 0 re-reads, 0 main-chat builds.
- **Misses:** First two read-only investigators had EnableWriteTools=false (no run_command), requiring a quick re-launch with EnableWriteTools=true (5 extra helper steps).
- **Strategy for next time:** Use EnableWriteTools=true with strict read-only prompt whenever an investigator needs to run a Node/PowerShell audit script.

## 2026-12-24 — Antigravity — WanH3-from-still end-to-end fix & paid harness

Task: WanH3-from-still end-to-end fix, reports/rules sync, and paid harness verification (commits 608f298, 40eed56).
Numbers: 49 main API steps (80.6k avg, 94% cache), 4 lean Gemini Hydrogen Low helpers (6-8 steps each, 25k-67k avg), 0 foreground waits >60s, 0 polling/timers, 1 build (in helper), 0 protected files touched.
Misses: 4 sequential single look-only steps in main chat while discovering the local app port (8777) and /api/studio/launch-pod route instead of checking both in one call.
Next time: combine port discovery and OpenAPI route lookup into a single command.

## 2026-12-25 — Antigravity — T2 Wan 2.2 disk sizing fixes and switch to manual testing

- **Task:** Paid long-form video testing (T2 Wan 2.2), parked-pod disk guard, container disk-sizing order fix, stall_watch.js fix, GPU scoring report, and switching to manual testing.
- **Numbers:** 58m 52s; Main 41 API steps (avg 80k, 90% cache); 5 Hydrogen Low helpers (2–14 steps, avg 24k–33k); 0 foreground waits >60s; 0 polling/timers; 2 builds (both in helpers).
- **What went well:** Zero polling loops; all builds and harness runs delegated to Hydrogen Low helpers (all well under 35 steps / 100k avg); caught two real app bugs (parked-pod resume skipping disk-size check + ephemeral template created with 30 GB before 71 GB disk sizing ran); 0 pods left running.
- **Misses:** Main chat had a 4-step run of single look-only calls during initial diagnosis; T2 Run 1 & 2 failed on disk sizing before we checked the template-creation vs disk-sizing order in `runpod_manager.py`.
- **Next time:** Batch all related log + code greps into one turn before diagnosing; when a pod hits disk-full, check BOTH parked-pod resume AND fresh-pod template creation order in the first lookup.

## 2026-12-25 — Antigravity — GPU scoring per-pipeline + stop_guard fix + weekly audit threshold tuning

- Tool: Antigravity (Gemini Neon Low + 3 Gemini Hydrogen Low helpers)
- Task: Fixed stop_guard.js self-match bug, re-shelved LF15 pseudo-hybrid, upgraded GPU scoring (media-specific rolling 20-boot reliability/time + per-pipeline video timing & normalized cost per generation), and added chat-size/step-count threshold re-evaluation to weekly_usage_audit.js.
- Numbers: Main 28 API steps (avg 66.5k/step, 88% cache hit); 3 helpers on Hydrogen Low (6, 4, 13 API steps; avg 30k–53k/step); 46% batched; 1 background build in helper; 0 foreground waits >60s.
- Misses: 1 tiny `Start-Sleep -Seconds 1` during the `stop_guard.js` diagnostic command.
- Strategy for next time: keep helpers short and focused (all 3 stayed <=13 steps) and avoid even 1-second sleeps in diagnostic commands.

## 2026-12-25 — Antigravity — Fix parked-pod combined disk sizing & lower _VIDEO_EXTRA_FLOOR_GB

- **Task:** Fix parked-pod combined disk sizing (_try_resume_parked_pod) + lower _VIDEO_EXTRA_FLOOR_GB back to 4.0 + rebuild exe
- **Numbers:** Main 10 steps (52.7k avg context, 74% cache hit); 1 Gemini Hydrogen (Low) helper: 18 steps (36.0k avg context, 89% cache hit); 5m 6s total; 0 foreground waits >60s; 0 polling; 1 build (in helper).
- **What went well:** Fast log diagnosis (pinpointed the exact 4-second park-then-rewake loop), clean plan-before-edit, delegated edit + rebuild cleanly to Hydrogen Low, zero misses.
- **Misses:** None.
- **Next time:** Keep this exact pattern — targeted log grep in main, one-shot brief to Hydrogen Low for edit + build.

## 2026-12-25 — Antigravity — Multi-segment Wan 2.2 disk sizing, remove Hunyuan option, weekly audit & 2 open reports

- **Task:** Fix multi-segment (>5s) Wan 2.2 disk sizing, remove Hunyuan Video from Options menu, expand weekly_usage_audit.js, and add 2 open reports to dist\Reports_to_make.md
- **Numbers:** Main 20 steps (70k avg context, 83% cache hit); 3 Gemini Hydrogen (Low) helpers: 18/13/7 steps (36k/39.5k/30.4k avg context, 80-89% cache hit); 23m 41s total; 0 foreground waits >60s; 0 polling; 2 builds (one per approved batch, both in helpers).
- **What went well:** Clean parallel split (code+build helper vs hook+reports helper), fast diagnosis of the multi-segment Wan 2.2 I2V+SVI continuation disk gap, all helpers stayed well under 20 steps and 40k avg context.
- **Misses:** None.
- **Next time:** Keep splitting independent code/non-code work into parallel Hydrogen Low helpers.

## 2026-12-25 — Antigravity — Opening-still default for all video models + newchat clarification

- Tool: Antigravity (main: gemini-4-neon-low, 12 steps, avg 52.6k; helper: gemini-4-hydrogen-low, 9 steps, avg 33.8k)
- Task: Opening-still default for all supporting video models + exe rebuild, newchat skill auto-launch clarification, shelve Wan 2.2 standalone & LF15 in Reports_to_make.md.
- What went well: Fast 12-step main chat, 56% batched, delegated AI-instruction edits + exe build + commit to a single 9-step Hydrogen Low helper, zero polling, zero foreground waits.
- Misses: Combined Remove-Item with env-file read in one shell call (tripped protect_files hook); passed file path instead of text to reports_store.parse_reports on first verify.
- Strategy for next time: Keep shell deletes separate from commands referencing the env file; pass file contents to parse_reports.

## 2026-12-25 — Antigravity — Revert video VRAM default to 15k + automatic peak-VRAM learning

- Tool: Antigravity (main: gemini-4-neon-low, 29 steps total, avg 69.8k, 91% cache hit; helper 2: gemini-4-hydrogen-low, 12 steps, avg 37.5k, 87% cache hit)
- Task: Diagnosed WanH3 80 GB VRAM jump to commit c070d73 (_VIDEO_BYTES_PER_TOKEN 38k), reverted default to 15k, added automatic per-model peak-VRAM learning in gpu_stats.json, rebuilt exe.
- What went well: Pinpointed exact root cause in 2 batched lookups; fresh 12-step Hydrogen Low helper implemented all 5 files, ran offline verification, rebuilt exe cleanly, and pushed 9e64aa1; zero polling, zero foreground waits.
- Misses: None in this second task (2 builds total across the chat only because the user asked for this follow-up fix after the first task closed).
- Strategy for next time: Continue keeping follow-up implementations in fresh short Hydrogen Low helpers.

## 2026-12-25 — Antigravity — Fix target_card_vram_gb for WanH3 48 GB targeting

- Tool: Antigravity (main: gemini-4-neon-low; helper 3: gemini-4-hydrogen-low)
- Task: Fixed target_card_vram_gb in backend/video_segments.py (frames=1 instead of None) so 10 s 2K WanH3 targets 48 GB cards instead of 80 GB cards, rebuilt exe, pushed 38386af.
- What went well: Diagnosed in 1 log search + 1 file read; delegated 1-line fix + rebuild + push to a fresh Hydrogen Low helper cleanly.
- Misses: None.
- Strategy for next time: Keep diagnosing with evidence first and delegating builds to fresh Hydrogen Low helpers.

## 2026-12-25 — Antigravity — GPU reliability tabs, explore-new-GPUs toggle, and WanH3 opening-still crop fix

- **Task:** Add Image/Video tabs to GPU reliability panel, add "Explore new / least-used GPUs" toggle in launch settings, fix WanH3 opening-still center-crop zoom, check latest WanH3/H3 generations, review pending verification & tracking reports, and compare video vs image boot timings.
- **Numbers:** 9m 30s; Main 11 API steps (avg 43.8k/step, 83% batched); 4 Hydrogen Low helpers (6–13 steps each, avg 35k–47k/step); 1 background build by helper; 0 polling/timers/re-reads.
- **Misses:** None significant; one minor shell command was blocked on turn 2 because it combined `Remove-Item` with reading `dist/.env` in the same command, costing 1 extra step.
- **Strategy:** Keep delegating parallel investigations and implementation+build to Hydrogen Low helpers; keep shell commands reading `.env` separate from file-deletion commands.

## 2026-12-25 — Antigravity — Outputs flood, 4-min video boot, quick fixes, AI prompt & fetch cleanup

- **Task:** Outputs panel flood fix, 4-min video boot limit, refusals fix, quick fixes (session config, gallery flicker, bg timer), anatomy attribution move, dynamic fetch list, output streamline, reports triage & cleanup.
- **Scorecard:** Main 22 steps (68% batched, avg 89k/step); 12 Hydrogen Low helpers (all <=37 steps, avg 27k-69k/step); 0 foreground waits >60s; 3 builds (all delegated); 0 protected files touched.
- **Misses:** (1) Held back on quick fixes for one extra turn after user already said to implement them; (2) Subagent 21f18115 ran 7 single look-only steps in a row; (3) Read-only investigator helpers had no shell/grep tool, requiring main chat to run 7 quick log/grep checks.
- **Next time:** Act immediately when the user approves a batch; keep helper briefs pointing to exact verified files so they batch cleanly.

## 2026-12-25 — Antigravity — Gallery hover preview fix + Two-Stage Plan-Writer subagent

- **Task:** Fix Gallery video hover preview cut-offs (`ah_gallery.js`) + implement Plan-Writer Subagent / Two-Stage AI hand-off.
- **Numbers:** 11m 24s total. Main: 12 steps (avg 49k/step, 0 builds/polling/harness). 4 Hydrogen Low helpers (5, 4, 15, 3 steps; avg 29k–51k/step). 85% cache hit. 1 build, 1 commit (`79b2ece`).
- **What went well:** Clean parallel split (Gallery fixer + Plan-Writer implementer in parallel, then 1 build+commit helper). Caught the real root cause (`#views` `subtree: true` MutationObserver in `ah_gallery.js`) in 1 extra grep after the investigator only checked `app.js`.
- **Misses:** Investigator helper initially checked `frontend/app.js` instead of `frontend/ah/ah_gallery.js` because the hand-off named `app.js` (cost 2 extra lookup steps in main chat).
- **Next time:** When investigating UI features, explicitly include `frontend/ah/` in the investigator brief alongside `frontend/app.js`.

## 2026-12-25 — Antigravity — Dedicated Plan-Writer config + single-command hand-off

- **Task:** Redesign Plan-Writer as a dedicated AI Configuration type + single-command `handoff-plan-writer` + hidden `plan-notes` + automatic safety net.
- **What went well:** Fast log diagnosis caught the exact mid-brief refusal + unclosed fence; clean parallel split of UI/store and runtime/rules helpers; caught wrapped marker without a second full PyInstaller build.
- **Miss:** `tier0_rules.md` wrapped the marker phrase across two lines, causing a 1-step verify_built_exe fix.
- **Next time:** Always verify new marker strings in `verify_built_exe.py` appear wholly on a single line in the target file.

## 2026-12-25 — Antigravity — Nested Plan-Writer mini-chat and Stage 1 handoff

- Tool: Antigravity (Gemini Neon Low + 2 parallel Gemini Hydrogen Low helpers)
- Task: Inspect Two-Stage Plan-Writer log, hide plan-notes/handoff-plan-writer tags, strengthen Stage 1 handoff, add nested Plan-Writer (Stage 2) mini-chat card
- Numbers: 10 main steps, avg 36,979 prompt tokens/step (87% cache hit), 2 parallel helpers, 1 build (1m45s)
- What went well: Parallelized backend+rules and frontend helpers cleanly with fixed SSE/API contract; single exe rebuild; kept main chat short and fast.
- Misses: Initial plan suggested telling Stage 1 to be non-explicit, which the user corrected before implementation.
- Next time: Keep Stage 1 instruction tweaks strictly scoped to the user's exact request (emitting the handoff command) without adding extra content constraints.

## 2026-12-25 — Antigravity — Two-Stage ideation scope, Plan-Writer restyle, and live video flipbook

- Tool: Antigravity (Gemini Neon Low + 2 parallel Gemini Hydrogen Low helpers)
- Task: Scope Two-Stage Stage 1 to ideation only, keep normal configs untouched, restyle Plan-Writer card to match app aesthetic, add live video flipbook preview
- Numbers: 7 steps (57% batched), 89% cache hit, 2 parallel helpers, 1 build (1m41s)
- What went well: Parallelized backend+rules and frontend cleanly; zero foreground waits; single exe rebuild; added permanent UI aesthetic-matching rule.
- Misses: None this pass.
- Next time: Keep styling new UI cards against existing CSS classes (.agent-activity, glassmorphic tokens) on the first pass.

## 2026-12-25 — Antigravity — Stage 1 full fetches restore + OpenRouter diagnostics + Stage 2 retry

- Tool: Antigravity (Gemini Neon Low + 1 Gemini Hydrogen Low helper)
- Task: Restore Stage 1 full Round 1+2 fetches and 6-concept pass, add OpenRouter response diagnostics and Stage 2 empty-reply retry
- Numbers: 1 focused helper (edit + py_compile + build + relaunch + commit/push + retro scorecard), 0 foreground waits
- What went well: Single focused helper handled the 2-file edit and build end-to-end cleanly; left max_tokens at model default per user feedback.
- Misses: Earlier pass shortened Stage 1 runtime note too much, causing it to skip Round 1/2 fetches.
- Next time: When scoping Stage 1, always explicitly preserve Round 1+2 fetches, 6-concept pass, and winning-concept selection.

## 2026-12-25 — Antigravity — OpenRouter provider scoring/cooldown and Stage 2 full parity

- Tool: Antigravity (Gemini Neon Low + 1 Gemini Hydrogen Low helper)
- Task: Add OpenRouter per-(model, provider) scoring & 24h cooldown + Stage 2 full live-snapshot and context-fetch parity
- Numbers: 1 focused helper (3 files + py_compile + build + relaunch + commit/push + retro scorecard), 0 foreground waits
- What went well: Diagnostic log line from previous pass pinpointed Alibaba finish_reason=error immediately; single focused helper built provider_scoring.py, openrouter.py retry/ignore, and Stage 2 parity cleanly.
- Misses: None this pass.
- Next time: Keep diagnostic logging (provider, finish_reason) on every new engine integration from day one.

## 2026-12-26 — Antigravity — Fix Two-Stage Plan-Writer single-clip minimax 240f issue

- **Task:** Fix Two-Stage Plan-Writer single-clip (`minimax` 240f) issue on 10s video prompts.
- **Numbers:** Main 10 API steps (avg 50.6k, 75% cache hit), 1 Hydrogen Low helper 9 API steps (avg 34.0k, 83% cache hit), 57% batched, 0 polling/timers, 1 background build, 7m 43s total.
- **What went well:** Diagnosed the 2-part root cause (missing 5s clip limit in Tier 0 + Stage 2 trusting Stage 1's `minimax 10s` pod start) in 3 batched lookup turns; delegated edits, rebuild, relaunch, and commit to one Hydrogen Low helper.
- **Misses / next time:** None significant; all repeat-miss rules (batching, helper cap, no polling) were followed cleanly.

## 2026-12-26 — Antigravity — Open reports batch (5 fixes + reports flip + GPU/storage checks)

- **Chat:** 4435b51a-23f4-4671-9625-926ba477d126 (17m 42s)
- **Numbers:** Main 25 API steps (avg 71.5k/step, 89% cache); 7 Hydrogen Low helpers (4–15 steps each, 27k–41k avg); 55% batched; 1 background build; 0 foreground waits >60s.
- **What went well:** Clean plan-before-edit, parallel frontend/backend implementers + parallel GPU/storage investigators kept every helper tiny and fast; zero protected-file touches; single rebuild with all markers verified.
- **Misses:** Edited `GEMINI.md` while implementers were running, causing two Stop-guard bounces until committed separately; backend helper's report-flip regex didn't match `Title:` lines, requiring a quick main-chat flip.
- **Next time:** Save main-chat rule edits until right before the final commit (or commit immediately in the same turn) so Stop guard doesn't bounce while helpers run.

## 2026-12-26 — Antigravity — H3 quality diagnosis, Outputs logging, AI storytelling rules

- Main: 54 API steps, avg 82.4k/step (92% cache hit), 0 foreground waits >60s, 0 builds/harness on main.
- Helpers: 11 Gemini Hydrogen (Low) helpers, all under 41 steps and 56k avg context; 1 clean build + commit (892182).
- Misses: (1) Non-AI harness runner guessed /api/queue/add with empty ecipe_id and launched a tiny RTX 3070 (8 GB); (2) Later runner reused an old sidecar ecipe_id (c_url_000a76bd4094dc26) without checking live /api/recipes, causing 8 jobs to fail with 404; (3) Two harness helpers ran 4-7 unbatched look-only steps in a row.
- Strategy for next time: For any non-AI pod run, always verify ecipe_id + workflow against live GET /api/recipes before launching, and prefer manual in-app tests when the user wants 1-variable-at-a-time isolation.

## 2026-12-26 — Antigravity — H3 quality isolation tests and Outputs panel post-stitch fix

- Tool: Antigravity
- Task: H3 quality manual isolation tests (Tests 1-3), speed/cost/quality comparison, and New Look Outputs panel post-stitch fix
- Numbers: Main 30 tool steps (38 API steps, avg 82.7k/step, 90% cache hit), 1 Hydrogen Low implementer helper (7 tool steps, 10 API steps, avg 33.3k/step). 0 foreground waits >60s, 0 polling, 1 build (in helper).
- Misses: (1) Experimental design slip: kept 5 H3 LoRAs ON across Tests 1-3 while easycache was already false in dist/speed_switches.json instead of resetting to 1 variable at a time. (2) Main chat ran 4 look-only steps in a row while inspecting .recipe.json format.
- Strategy for next time: Check all active switches/LoRAs before starting an isolation matrix so only 1 variable changes per test; batch file-format inspection with the first read.

## 2026-12-26 — Antigravity — Dynamic clip lengths (H3 and WanH3)

- Task: Explained WanH3 vs H3 long single takes and implemented Dynamic Clip Lengths (calibrated VRAM formula, real-time GPU max-clip calculation in start_pod_video, AI rules + visible output requirement, report flip, single rebuild).
- Numbers: ~10 main steps (Gemini Neon), 2 parallel Gemini Hydrogen (Low) helpers (backend code+build, AI instructions+reports), 0 polling loops, 1 build.
- What went well: Batched all initial reads/greps; verified real VRAM peaks (27-30 GB on 48 GB) from dashboard.log before planning; split code vs AI-instruction edits into parallel helpers; single rebuild after both finished.
- Misses: None.

## 2026-12-26 — Antigravity — GPU race corrected_score per cloud, Final output fix, VRAM readout fix

- Task: Diagnosed WanH3 vs H3 frame quality, fixed Final output per-plan film matching, fixed stale 32 GB VRAM readout in start_pod_video, and fixed GPU auto-pick + race winner to score (GPU, cloud) separately by corrected_score.
- Numbers: ~8 main steps after resume (Gemini Neon), 3 short Gemini Hydrogen (Low) helpers (investigator + 2 fix/build helpers), 0 polling loops.
- What went well: Live RunPod pod check on resume (0 pods); real frame inspection + log evidence; caught 1 stale build marker immediately and fixed it in the next pass (RESULT: ALL MARKERS IN BUNDLE).
- Misses: Two sequential read_file calls on runpod_manager.py instead of batching into one.

## 2026-12-26 — Antigravity — Remove leftover 5s H3 clip cap in assistant_knowledge.md

- **Task:** Remove leftover 5-second MiniMax H3 / WanH3 clip cap in `backend/assistant_knowledge.md` + `dist/assistant_knowledge.md` and add `max uncut single clip` build markers in `scripts/verify_built_exe.py`.
- **Numbers:** Main chat 6 API steps (avg 43k/step, 62% cache hit); 1 Gemini Hydrogen (Low) helper 11 API steps (avg 32k/step, 84% cache hit); total 4m 10s, 1 background build, 0 polling, 0 foreground waits >60s.
- **What went well:** Batched hand-off read + LEARNINGS.md + grep in turn 1; concise plan-then-stop; delegated all edits, single rebuild (`RESULT: ALL MARKERS IN BUNDLE`), app relaunch, and explicit-path commit/push to a lean Hydrogen (Low) helper.
- **Misses:** First `Select-String` pattern was slightly too broad (`HARD RULE|5s`) and truncated, requiring a second targeted `Select-String` alongside the hand-off deletion.
- **Strategy for next time:** Use a tight exact heading pattern in the first `Select-String` so one lookup gets the exact lines without truncation.

## 2026-12-26 — Antigravity — Remove Stage 2 Plan-Writer 5s H3 clip cap

- **Task:** Follow-up fix — remove the last hardcoded 5-second MiniMax H3 / WanH3 clip cap from Stage 2 Plan-Writer (`backend/assistant.py:6797`), add bundle marker, sweep all `backend/` + `dist/*.md` files, rebuild, relaunch, and push.
- **Numbers:** Main chat 16 API steps (avg 54.8k/step, 85% cache hit); 2 Gemini Hydrogen (Low) helpers (11 + 9 API steps, avg ~32k/step); total 11m 59s, 2 background builds, 0 polling, 0 foreground waits >60s.
- **What went well:** Quickly pinpointed the exact Stage 2 Plan-Writer line from the AI's reply in `dist\dashboard.log`; second helper swept all `backend\*.py`, `backend\*.md`, and `dist\*.md` in 9 steps (50% batched) and rebuilt cleanly (`RESULT: ALL MARKERS IN BUNDLE`).
- **Misses:** In the first pass, trusted the hand-off's single-file scope (`assistant_knowledge.md`) without sweeping `backend/*.py` for other copies of the old 5-second rule, which forced a second rebuild.
- **Strategy for next time:** Whenever removing or updating a rule that the AI follows, sweep BOTH `backend/*.py` (inline prompts like Stage 2 Plan-Writer) AND all `backend/*.md` + `dist/*.md` files in the first lookup pass before building.

## 2026-12-26 — Antigravity — Remove 10s single-clip cap and audit all AI-facing files

- **Task:** Remove the 10-second single-clip/single-shot cap in `SCRIPT AND SHOT LIST` across `assistant_knowledge.md` + `tier0_creative_process.md` (`backend/` and `dist/`), audit all 12 AI-facing files for any remaining clip-length caps, update build markers, rebuild, relaunch, and push.
- **Numbers:** Main chat 25 API steps (avg 64k/step, 90% cache hit); 3 Gemini Hydrogen (Low) helpers (11 + 9 + 11 steps, avg 32k–40k/step); total 25m 34s, 3 background builds, 0 polling, 0 foreground waits >60s.
- **What went well:** Pinpointed the exact `SCRIPT AND SHOT LIST` 10s rule from the AI's reply in `dist\dashboard.log`; helper 3 audited all 12 AI-facing files cleanly in 11 steps and rebuilt with `RESULT: ALL MARKERS IN BUNDLE`.
- **Misses:** Needed 3 passes/rebuilds because passes 1 and 2 searched narrowly for `5s` caps instead of auditing all AI-facing files for ANY clip/shot length cap (5s, 8s, 10s, one-take bans) in one pass up front.
- **Strategy for next time:** When changing a numeric limit the AI follows (like clip length), audit all 12 AI-facing files (`backend/` + `dist/` `.md` files + `assistant.py` + `context_fetchers.py`) for EVERY competing cap on that same concept in pass 1 so it takes 1 build, not 3.

## 2026-12-26 — Antigravity — 2 GB LoRA headroom and 3-tier clip-length hierarchy

- Task: Add 2 GB LoRA headroom to max_uncut_clip_seconds and 3-tier clip-length hierarchy (8s provisional H3 stability ceiling)
- Numbers: Main ~6 steps, Helper bcc27a47 (Gemini Hydrogen Low) did all edits, rebuild (RESULT: ALL MARKERS IN BUNDLE), relaunch, and commit/push.
- What went well: Batched initial reads + hand-off cleanup, clean plan-before-edit gate, single Hydrogen Low helper handled all edits + build + commit/push cleanly.
- Misses: Helper bcc27a47 had a 3-step run of single look-only calls and needed a tiny follow-up commit (e335cd0) to remove 2 obsolete markers.
- Next time: Remind helpers to grep verify_built_exe.py in the same initial read batch as the code files.

## 2026-12-26 — Antigravity — Nano Banana Gemini Web integration, Models section, and agent action

- **Metrics:** Main 18 tool / 33 API steps (avg 67k, 94% cache hit); 5 Gemini Hydrogen (Low) helpers (3–15 steps, avg 27k–62k); 53% batched; 0 polling/timers; 1 build (in helper); 0 protected-file touches.
- **What went well:** Clean 2-phase split (recorder setup + user hand recording -> parallel backend/frontend helpers -> single build/commit helper). Zero bloated helpers; all 7 new open reports + Nano Banana integration + Models Gemini Web section + agent action landed cleanly.
- **Misses:** First batch of 3 new reports in dist/Reports_to_make.md reused the same second timestamp (21:25:00); parse_reports caught it immediately and we separated them to :01/:02/:03.
- **Next time:** Always give each new report heading a distinct second timestamp on the first write.

## 2026-12-27 — Antigravity — H3 10s stability ceiling, 5s speed suggestion, and _runs NameError fix

- Task: Update H3 stability ceiling to 10s (suggest ~5s for speed, story first) + fix _runs NameError in agent_loop.py
- Numbers: Main ~11 steps total across chat, 3 clean Gemini Hydrogen (Low) helpers (all under 25 steps, avg ~54k context).
- What went well: Investigator helper checked live RunPod pods (0 live), logs, AI reasoning, extracted frames, and timing curve in one pass; second implementer helper fixed both items, rebuilt (RESULT: ALL MARKERS IN BUNDLE), relaunched, and pushed 905d96c cleanly.
- Misses: None on this pass.
- Next time: Keep delegating log/frame investigations and rebuilds to fresh Hydrogen (Low) helpers.

## 2026-12-27 — Antigravity — Complete Gemini Web (Nano Banana) front-end integration

- Main: 9 steps (avg 52.6k), Helper (Hydrogen Low): 12 steps (avg 45.9k), 4m 14s total, 89% cache hit.
- Batching: 63% main, longest single look-only run: 1. One background build in helper, 0 polling, 0 foreground waits >60s.
- Misses: none significant; clean one-shot diagnosis + helper implementation + exe rebuild + push.
- Strategy for next time: keep the same batched lookup -> single Hydrogen Low implementer pattern.

## 2026-12-27 — Antigravity — Nano Banana Outputs panel, zero-delay Chrome, full-res download

- Follow-up fixes (Outputs panel queue record, zero-delay Chrome controls, full-res Lightbox Download): delegated cleanly to two fresh Hydrogen Low helpers (9f5a4d1, 7d840d6).
- Misses: none; both builds ran in helpers, zero polling, app left open.

## 2026-12-27 — Antigravity — Nano Banana auto-browser, new-chat sync, model scraping, Outputs & full-res fix

- Parallelized backend+driver helper and frontend helper, then single build+commit helper (127c5f8).
- Zero polling, zero foreground waits >60s, all 7 files syntax-checked and built cleanly.

## 2026-12-27 — Antigravity — Nano Banana prepare Create image, New Session sync & Chrome anti-throttling

- **Tool:** Antigravity
- **Task:** Nano Banana prepare Create image activation, New Session sync, and Chrome anti-throttling flags
- **Numbers:** Main 12 API steps (avg 56k/step, 81% cache hit), 1 Gemini Hydrogen (Low) helper 19 API steps (avg 37k/step, 90% cache hit), 5m 12s total, 0 foreground waits >60s, 0 polling.
- **What went well:** Batched all 5 initial reads in turn 1, delegated all edits + builds + commits to a single compact Hydrogen Low helper, answered the MST/Electron question cleanly in parallel while the first build ran.
- **Misses:** 2 builds in one chat because the user asked for the Chrome anti-throttling flags while the first build was already running (unavoidable mid-chat follow-up).
- **Strategy for next time:** Keep initial read batches complete and continue delegating all edits and builds to compact Hydrogen Low helpers.

## 2026-12-27 — Antigravity — Nano Banana startup/session sync, Electron trial & minimized-Chrome diagnosis

- **Tool:** Antigravity
- **Task:** Nano Banana startup auto-prepare, New Session sync, Electron trial & fallback to Chrome, Create image fix & hand-off
- **Numbers:** Main 59 API steps (avg 89k/step, 93% cache hit), 7 compact Gemini Hydrogen (Low) helpers (9–19 steps each, avg 29–37k/step, 82–90% cache hit), 1h 17m total, 0 foreground waits >60s.
- **What went well:** Every single helper stayed compact (<=19 steps, <=37k avg context), 0 builds in main chat, cleanly diagnosed every live issue (wrong `ai_config_store` import, Playwright `isVisible` vs `waitFor`, `ELECTRON_RUN_AS_NODE`, `bard-mode-menu-button`, minimized Chrome detaching popup menus), and handed off cleanly at ~55 steps.
- **Misses:** 10 app-log reads and 1 short `Start-Sleep -Seconds 3` stderr capture ran in the main chat during live interactive debugging; 8 incremental builds across user test iterations.
- **Strategy for next time:** Hand off to a fresh chat earlier (~40–45 steps) during multi-round interactive debugging.

## 2026-12-27 — Antigravity — Nano Banana restore-before-interact and logging

Tool: Antigravity
Task: Nano Banana restore-before-interact and extensive Chrome/Gemini logging
Numbers: Main ~6 steps, Helper 074cd08c 10 steps (avg 49k/step, 86% cache hit), 0 polling/timers, 0 main-model builds.
What went well: Batched all 5 initial reads in turn 1, presented concise plan and waited for approval, delegated edits + build + commit/push to a Gemini Hydrogen (Low) helper which finished in 10 steps cleanly.
Misses: None.
Strategy for next time: Keep using single-batch reads and concise one-shot helper briefs.

## 2026-12-27 — Antigravity — Optional Nano Banana & Plan Writer subagents for any AI config

Tool: Antigravity
Task: Expose optional Nano Banana and Plan Writer subagents to any main AI config + OPEN UI report
Numbers: Main ~13 steps total across both tasks, 2 lean Gemini Hydrogen (Low) helpers (10 steps and ~12 steps), 0 polling/timers, 0 main-model builds.
What went well: Cleanly delegated both tasks to fresh Hydrogen Low helpers, verified all diffs and build markers, zero protected files touched.
Misses: Second helper returned while its background build was still running; sent one follow-up message to wait for build completion.
Strategy for next time: Remind implementer helpers in the brief to wait for the background build notification before reporting back.

## 2026-12-27 — Antigravity — Embedded Nano Banana subagent via handoff-nano-banana

Tool: Antigravity
Task: Embedded Nano Banana subagent via handoff-nano-banana and remove SFW restriction
Numbers: 3rd lean Gemini Hydrogen (Low) helper in this chat, 0 polling loops, 0 main-model builds, waited for background build before reporting back.
What went well: Clean single-command handoff-nano-banana design, matching embedded UI card, zero SFW mentions, clean build and push.
Misses: None.
Strategy for next time: Start a fresh chat soon since main chat is past ~30 steps.

## 2026-12-27 — Antigravity — Nano Banana two-queue daemon, metadata, live outputs & AutoMIG protection

Tool: Antigravity | Task: Nano Banana two-queue daemon, PNG metadata, live outputs, Chrome exit cleanup, AutoMIG read-only protection
- Main chat stayed super lean (~10 steps), delegating all investigation (2 parallel Hydrogen Low), implementation (3 parallel helpers: driver, backend+metadata, reports), and build+commit (1 Hydrogen Low) cleanly.
- Zero polling loops, zero main-chat builds, batched reads and edits, and AutoMIG speed rule forwarded live to the active driver helper.
- Minor note: Driver Implementer auto-committed its own file via stop_guard before the final build commit; harmless, and final build+commit landed cleanly.

## 2026-12-27 — Antigravity — Fix Nano Banana OUTPUT_DIR import and add separate guidelines + experiment tracking

- **Tool:** Antigravity
- **Task:** Fix Nano Banana OUTPUT_DIR ImportError + separate nano_banana_guidelines.md & engine="nano_banana" experiment tracking
- **Scorecard:** 4m 10s total; main 9 API steps (avg 50k, 85% cache); 1 Hydrogen (Low) helper 13 API steps (avg 53k, 89% cache); 1 background build in helper; 0 protected files touched; 0 polling.
- **What went well:** Batched initial reads (4 files in 1 turn) and delegated all 10 file edits + exe rebuild + commit/push in one shot to a single Hydrogen (Low) helper that finished in 13 steps.
- **Misses / notes:** None on workflow; erify_built_exe.py had 1 pre-existing unrelated marker failure (pply_system_rules_edit).

## 2026-12-28 — Antigravity — Nano Banana fixes & hand-off for Outputs panel + speedups

- **Tool:** Antigravity
- **Task:** Nano Banana OUTPUT_DIR fix, separate guidelines + experiment tracking, maximized Chrome, silent DOM poll, dated outputs, parent-PID Chrome exit
- **Scorecard:** 53 main steps (latest 123k, avg 87k); 3 Hydrogen (Low) helpers; 0 protected files touched; 0 foreground waits >60s.
- **What went well:** All edits and builds delegated cleanly to fresh Hydrogen (Low) helpers; verified real log timestamps and disk outputs.
- **Misses:** Did not check frontend/app.js Outputs panel wiring during the first Outputs fix, causing one extra test round before spotting that nano_banana_done never refreshed Outputs.

## 2026-12-28 — Antigravity — Nano Banana live Outputs + speedups

- Tool: Antigravity
- Task: Nano Banana live Outputs display, failure cards, 45s timeout, 1x refusal retry, parallel tab priming + exe rebuild
- Numbers: 4m 7s total; Main 9 API steps (avg 54.7k, 85% cache hit); 1 Hydrogen (Low) helper 13 API steps (avg 43.4k, 88% cache hit); 0 polling; 1 background build.
- Misses: Helper reported back while background build was still running, requiring 1 short follow-up message to wait for build completion and delete build_report.log.
- Strategy for next time: Explicitly remind implementer helpers to wait for the background build completion notification before sending their final report.

## 2026-12-28 — Antigravity — App Icon Tint CPU fix, AH Outputs NB failures, lighter Chrome, Weekly Audit hook

- Tool: Antigravity
- Task: App Icon Tint CPU storm fix, Agent Hub Outputs Nano Banana failure cards, lighter Chrome MutationObserver driver (no tab cap), Weekly Usage Audit PreInvocation fix + live chat creation
- Numbers: Parallel Hydrogen (Low) helpers handled edits and rebuilds; main model diagnosed root causes and verified diffs.
- Misses: First pass looked only in frontend/app.js for #ah-outputs-scroll instead of checking frontend/ah/ up front, causing a second rebuild.
- Strategy for next time: Always grep across the whole frontend/ tree (including frontend/ah/) before briefing UI fixes.

## 2026-12-28 — Antigravity — Nano Banana file-key Outputs fix + Temp Chat + AutoMIG watcher

- Tool: Antigravity
- Task: Nano Banana image_done file-key fix + Temp Chat + AutoMIG in-page watcher + 2s tab cycler (no 45s timeout, no tab cap) + exe rebuild
- Numbers: Fresh Gemini Hydrogen (Low) helper implemented 2 files, rebuilt once, committed 692d910, and pushed cleanly.
- Misses: Earlier pass missed the singular "file" vs plural "files" key mismatch in backend/assistant.py:7018.
- Strategy for next time: Always compare the exact emitted JSON keys against the consumer's ev.get(...) keys on the first read.

## 2026-12-28 — Antigravity — Weekly usage-limit audit (2026-12-28) & 30/40-step auto-handoff

- **Task:** Weekly usage-limit reset audit (2026-12-28) and rule/hook updates.
- **Numbers:** Main chat 8 API steps (avg 45k/step, 75% cache hit); 1 Hydrogen Low investigator helper 9 API steps (avg 51k/step, 84% cache hit); 0 builds, 0 polling, 60% main batching.
- **What went well:** Delegated the 203-transcript scan to a Hydrogen Low helper in turn 1; applied all 3 approved rule/hook edits in one parallel turn.
- **Misses:** None.
- **Next time:** Keep delegating broad transcript/log sweeps on turn 1.

## 2026-12-28 — Antigravity — Nano Banana in-app WebView2 + live Agent Chat cards

Main: 11 steps (avg 51.7k). Helper (Gemini Hydrogen Low): 18 steps (avg 55.4k), 73% batched, 1 background build, 1 clean commit (848557e). Zero main-model builds, zero polling, zero foreground waits. Plan-before-edit followed cleanly. Strategy: keep delegating multi-file + build tasks in one complete brief to Gemini Hydrogen (Low).

## 2026-12-28 — Antigravity — Antigravity Nano Banana bridge + WebView2 import fix

- Task: Antigravity Nano Banana bridge (Option A) + WebView2 data_dir import fix + prior-chat review.
- Numbers: Main 13 steps (avg 49k, 82% cache); Helper 1 (history) 8 steps (avg 27k); Helper 2 (implement+build) 16 steps (avg 47k, 90% cache); 16m 27s total; 0 polling/waits; 1 build (helper).
- Misses: None major; 2 sequential log reads in main chat (first filtered tail missed the older attempt due to 10s slideshow log noise).
- Strategy: Next time searching dashboard.log with slideshow active, start with `-Tail 3000` filtered to exclude Appearance/AppIcon noise on the first try.

## 2026-12-28 — Antigravity — Antigravity Nano Banana bridge full session

- Task: Antigravity Nano Banana bridge (Option A) end-to-end build, live debugging (id parsing, subagent polling, exact-order numbering, atomic staging, placeholder guard), and brainstorm for unified Plan/Outputs UI + auto-mute + retry-in-chat.
- Numbers: Main 37 API steps (avg 74k, 93% cache); 5 Gemini Hydrogen (Low) helpers (8-16 steps each, avg 27k-47k, 0 bloated); 0 foreground waits >60s, 0 polling, 4 commits (2050326, fa0af95, 11a290f, 878154e).
- Misses: 4 iterative fix-rebuild cycles during live testing (CreateConversation id field, subagent IDLE gap, placeholder guard) because we didn't test CreateConversation response shape before first build.
- Strategy: Verify live local API response shapes with one quick read-only/dry-run check before briefing the first implementation helper.

## 2026-12-28 — Antigravity — Nano Banana auto-mute, unified Outputs queue, transcript progress, rich metadata, and Retry

- Task: Nano Banana Antigravity refinements (auto-mute `agy`, unified Outputs queue `#1..#N` with failed/refused persistence, live `transcript.jsonl` progress & refusal feedback, rich `nano_banana_meta` + `conversation_id`, Retry endpoint, exe rebuild & push `a00457c`).
- Numbers: 8m 28s total; Main chat 14 API steps (avg 59.9k/step, 83% cache hit); 4 Hydrogen Low helpers (8, 9, 11, 5 API steps; avg 28.8k–47.9k/step); 50% batched; 0 foreground waits >60s; 0 polling/timers; 1 background build.
- What went well: Parallel backend/frontend split with locked WebSocket/API contract kept every helper tiny (<=11 steps, <48k avg) and finished cleanly on the first pass with one single exe rebuild.
- Misses: None.
- Strategy for next time: Keep locking exact backend/frontend contracts up front before parallelizing helpers.

## 2026-12-28 — Antigravity — Nano Banana built-in image model, Antigravity cooldown + WebView2 fallback, and local settings

- Task: Treat Nano Banana as built-in image model (unlink from AI Settings), add local nano_banana_settings.json + Antigravity cooldown parser + automatic WebView2 fallback + backend card indicator + updated tier0_rules (commit `3b5b852`).
- Numbers: 29m 19s total across 2 shipped batches; Main chat 29 API steps (avg 73.8k/step, 91% cache hit); 9 Hydrogen Low helpers (5–11 steps each, avg 28.8k–47.9k/step); 47% batched; 0 foreground waits >60s; 0 polling/timers; 1 build per shipped batch (2 total).
- What went well: Splitting into 3 parallel Hydrogen Low helpers (backend, frontend, AI instructions) kept every helper tiny (<=10 steps, <48k avg) and landed cleanly on the first pass.
- Misses: None.
- Strategy for next time: Continue 3-way parallel splits for full-stack + AI-instruction changes.

## 2026-12-28 — Antigravity — Nano Banana WebView2 sign-in, async JS, Plan card, and Retry fixes

- **Task:** Nano Banana GenerationQueue unification rebuild, WebView2 sign-in & async JS fixes, Plan card unification, Retry button fix, and two-account OPEN report.
- **Numbers:** Main 37 API steps (avg 71.5k, 93% cache hit); 4 Hydrogen Low helpers (7, 7, 12, 18 steps; avg 28k-38k). Total 54 tool steps, 28% batched, 0 foreground waits >60s.
- **What went well:** Every build and multi-file edit went to fresh Hydrogen Low helpers (all under 20 steps / 40k avg context); root causes diagnosed quickly from `dashboard.log` + targeted reads; stale `verify_built_exe.py` marker cleaned up so `RESULT: ALL MARKERS IN BUNDLE` passes again.
- **Misses:** Main chat ran `verify_built_exe.py` directly once instead of via a helper; 2 helpers used a brief sleep checking app launch.
- **Next time:** Keep all build/verify commands inside Hydrogen helpers and remind helpers not to use sleep when checking app startup.

## 2026-12-28 — Antigravity — Nano Banana Outputs titles, WebView2 submit/logging, and AGY multi-account report

- Tool: Antigravity (main: Gemini Neon Low, helper: Gemini Hydrogen Low)
- Task: Fix Nano Banana Outputs card titles, WebView2 prompt submit/logging/timeout, live stage updates, and extend multi-account OPEN report to AGY.
- Numbers: Main 8 API steps (avg 51k/step), 1 helper 11 API steps (avg 37k/step), 4m 14s total, 81% cache hit, 0 polling, 1 background build in helper.
- Misses: None — clean batched reads, plan-before-edit, single-pass Hydrogen Low helper, clean build & push.
- Strategy: Keep this exact pattern (batch initial reads + handoff, plan in 1 turn, delegate edits + report update + background build + push to 1 Hydrogen Low helper).

## 2026-12-28 — Antigravity — Nano Banana WebView2 CORS download, idle re-submit, and View live button

- Tool: Antigravity (main: Gemini Neon Low, helpers: 2x Gemini Hydrogen Low)
- Task: Fix Nano Banana WebView2 CORS image download (canvas/fetch/httpx fallback), first-attempt idle re-submit, and View live button re-render.
- Numbers: Clean 2nd round — 1 log search, 1 plan, 1 Hydrogen Low helper for edits + background build + push (`1e0dddc`), `RESULT: ALL MARKERS IN BUNDLE`.
- Misses: None — fast evidence-first diagnosis from dashboard.log, zero polling, fresh helper per pass.
- Strategy: Keep delegating each fix+build pass to a fresh Hydrogen Low helper.

## 2026-12-28 — Antigravity — Nano Banana queue status normalization and white-flash fix

- Tool: Antigravity (main: Gemini Neon Low, helpers: 3x Gemini Hydrogen Low)
- Task: Fix Nano Banana queue status normalization ("running"->"generating", "completed"->"done"), 1x1 minimized hidden window to stop white flash, and poll heartbeat diagnostics.
- Numbers: Clean 3rd round — 1 fresh Hydrogen Low helper for edits + background build + push (`f7bc2b5`), `RESULT: ALL MARKERS IN BUNDLE`.
- Misses: None — verified Retry already saved via canvas end-to-end, zero polling, fresh helper per pass.
- Strategy: Keep delegating each fix+build pass to a fresh Hydrogen Low helper.

## 2026-12-28 — Antigravity — Nano Banana settings, adaptive loop, parallel runs, and Plan card updates

- Tool: Antigravity (main: Gemini Neon Low, helpers: Gemini Hydrogen Low — parallel backend + frontend + build)
- Task: Add Nano Banana Settings (Hide Gemini window + scraped model picker), adaptive setup loop (Temp Chat -> Create Image only constraint), parallel execution (up to 4), and Plan card status/thumbnails.
- Numbers: Parallel backend + frontend helpers finished in ~1.5 min, single build+commit helper (`c362d7b`, `RESULT: ALL MARKERS IN BUNDLE`).
- Misses: None — clean parallel split kept every helper small and fast, zero polling, zero wasted rebuilds.
- Strategy: Splitting backend + frontend across parallel Hydrogen Low helpers + 1 quick build helper is the fastest and cleanest pattern for 5-file changes.

## 2026-12-28 — Antigravity — Nano Banana AH Settings & verified prompt submit

- Tool: Antigravity
- Task: Move Nano Banana settings to AH Settings panel & fix verified prompt submit
- Numbers: Main 7 API steps (avg 52.6k), 1 Hydrogen-Low helper 10 API steps (avg 40.6k, 92% cache hit), 4m 38s total, 58% batched, 0 look-only streaks, 0 polling, 1 background build.
- Misses: none — clean batching, plan-before-edit, single-shot helper brief, background build, and zero wasted turns.
- Next time: keep the same pattern (batch initial reads, concise plan, single Hydrogen-Low helper for edits + build + commit).

## 2026-12-28 — Antigravity — Nano Banana native WebView2 download + parallel/plan/flash fixes

- Tool: Antigravity
- Task: Nano Banana native WebView2 download interception, model menu, parallel isolation, Plan card status, and window flash fix
- Numbers: Main 7 API steps (56.7k avg), 1 Hydrogen Low helper 13 API steps (44.0k avg), 60% batched, 1 background build, 0 polling, 7m 25s total
- Misses: None — clean batched investigation, plan-then-stop respected, single Hydrogen Low helper did all edits/build/commit/push well under caps
- Next time: Keep this exact pattern (2 batched main-chat lookup turns -> concise plan -> 1 Hydrogen Low helper for edits + background build + commit/push)

## 2026-12-28 — Antigravity — Nano Banana polish + app resource/battery audit

- **Task:** Nano Banana Settings model menu + hidden-window download/submit + overall app CPU/GPU/battery audit
- **Numbers:** 7m 45s; Main 14 steps (avg 51.7k, 82% cache hit, 78% batched); 4 Hydrogen Low helpers (5-8 steps each, 31k-38k avg context); 1 background build, 1 commit, 0 polling.
- **What went well:** Clean plan-then-stop, parallel read-only resource audit while main diagnosed NB Settings/hidden-window bugs, parallel backend + frontend implementers, single background build + commit helper.
- **Misses:** Frontend helper skipped replacing static panel ackdrop-filter: blur(...) rules (kept glass look intact, paused animations + timers instead); could revisit static blur trimming if heat persists.
- **Next time:** Keep this exact parallel-helper pattern (5-8 steps per helper) and verify every CSS item in the diff if a helper omits an optional visual change.

## 2026-12-28 — Antigravity — Fix SW_RESTORE un-maximize and NB Plan sheet tracking

- **Task:** Fix window un-maximize (SW_RESTORE) + Nano Banana Plan sheet 0-of-N tracking
- **Numbers:** 1 lean Hydrogen Low helper fixed both files, built exe (RESULT: ALL MARKERS IN BUNDLE), re-launched app, and pushed 7336c24.
- **What went well:** Fast root-cause diagnosis from dist\dashboard.log (SW_RESTORE at 16:00:02 and updateSheet() missing _nbList()), zero polling, single rebuild.
- **Misses:** None.
- **Next time:** Keep delegating targeted fixes + single rebuild to one Hydrogen Low helper.

## 2026-12-28 — Antigravity — Fix AGY Settings models and NB planned cards run_id

- **Task:** Fix AGY Settings Gemini model dropdown + NB planned cards/run_id in Outputs and Plan sheet
- **Numbers:** 1 lean Hydrogen Low helper fixed all 3 files, built exe (RESULT: ALL MARKERS IN BUNDLE), re-launched app, and pushed 2ca1613.
- **What went well:** Pinpointed exact root cause in 
ano_banana_antigravity.py:177 (hardcoded [_MODEL_NAME]) and gent_loop.py missing un_id in 
ano_banana_batch_planned; single rebuild and push.
- **Misses:** Earlier pass only fixed 
ano_banana_browser.py without checking 
ano_banana_antigravity.py (which is the default backend).
- **Next time:** Always check the active default backend (ntigravity) first when fixing status/settings endpoints.

## 2026-12-28 — Antigravity — Nano Banana unified Outputs cards and nested Settings dropdown

- **Tool:** Antigravity (Gemini Neon Low main + Gemini Hydrogen Low implementer)
- **Task:** Unify Nano Banana experiment/normal Outputs panel cards + build custom nested Gemini model dropdown UI in Settings.
- **Numbers:** Main chat ~7 steps (all batched), 1 Hydrogen Low helper (11 API steps, 39.6k avg context, 2m 31s total including exe build + marker check). Zero polling, zero re-reads, zero foreground waits >60s.
- **What went well:** Fast 2-turn diagnosis with exact code + log evidence; clean plan-then-stop; single Hydrogen Low helper did all 4 file edits + background `build_exe.bat` + marker verification + app relaunch in 2m 31s at 39.6k avg context.
- **Misses:** None — clean run.
- **Strategy for next time:** Keep delegating multi-file frontend edits + exe builds to a single Hydrogen Low helper with exact `file:line` briefs.

## 2026-12-28 — Antigravity — Sessions Recovery, Separate NB Thinking Dropdown, WebView2 5-Window Cap

- Task: Restore 47 sessions + harden sessions_api.py, separate NB Thinking level dropdown (WebView2 only), answer AGY vs WebView2 question, fix 12-image WebView2 freeze (5-window cap + serialize create_window + remove cross-thread ShowInTaskbar).
- Numbers: Main 18 steps (avg 65k, 86% cache); Helper 1 (Hydrogen Low) 19 steps (avg 59k); Helper 2 (Hydrogen Low) 10 steps (avg 32k); 0 foreground waits >60s, 0 polling/timers, 46% batched.
- Misses: 2 builds (second fix requested while first helper was already building); 3-step single-lookup streak in main chat while diagnosing the 12-image freeze.
- Strategy: Kept both helpers small and focused (<20 steps, <60k avg), batched initial reads cleanly, delegated all edits and builds to Hydrogen Low.

## 2026-12-28 — Antigravity — Fix WebView2 UI freeze in _on_shown_diag

- **Tool:** Antigravity
- **Task:** Fix WebView2 UI freeze (`ShowInTaskbar = False` in `_on_shown_diag`) and verify live Nano Banana build
- **Numbers:** Main 13 API steps (avg 45.7k, 83% cache hit), Helper 8 API steps (avg 32.0k, 91% cache hit), 1 build (background in helper), 0 polling, 6m 43s total.
- **Misses:** Main chat had 4 sequential look-only steps during diagnosis (log tail -> line read -> Select-String -> second line read); could have grepped `stage=create_window` and read the surrounding lines in one step.
- **Next time:** Always grep for the exact log marker first before reading a guessed line range.

## 2026-12-28 — Antigravity — Remove 4-job semaphore on Nano Banana batches

- **Tool:** Antigravity
- **Task:** Remove 4-job semaphore on Nano Banana batches so AGY runs unlimited
- **Numbers:** Main 21 API steps (avg 54.7k, 88% cache hit), 2 Gemini Hydrogen (Low) helpers (8 + 9 API steps, avg ~32k each), 2 background builds (one per user-requested fix), 0 polling, 18m 16s total.
- **Misses:** Earlier 4-step sequential lookup during first diagnosis (already noted); second fix investigation was properly batched (2 parallel calls, then 2 parallel calls).
- **Next time:** Keep batching log + code searches together in one turn.

## 2026-12-28 — Antigravity — Fix WebView2 focus/fallback settings and speed up AGY image pickup

- **Tool:** Antigravity
- **Task:** Fix WebView2 model-picker focus & fallback settings, and speed up AGY image pickup
- **Numbers:** Main 33 API steps (avg 69.0k, 92% cache hit), 3 Gemini Hydrogen (Low) helpers (8, 9, 10 API steps, avg 32k–40k each), 3 background builds (one per approved fix), 0 polling, 57m 51s total.
- **Misses:** Two single `read_file` calls in a row on `nano_banana_antigravity.py` (330-390 then 425-485) that could have been one wider read.
- **Next time:** Read the full function/caller range in one wider `read_file` call instead of two adjacent slices.

## 2026-12-28 — Antigravity — Fix WebView2 modelDone verification for parenthesized model names

- **Task:** Fix WebView2 `modelDone` verification for parenthesized model names (`Everyday help (Helium)` vs `Open mode picker, currently Helium`) using live recorder capture.
- **Numbers:** Main 17 API steps (avg 44.9k/step, 85% cache hit); 1 Hydrogen (Low) helper 8 API steps (avg 31.3k/step, 91% cache hit); 1 build (`RESULT: ALL MARKERS IN BUNDLE`), 1 commit (`2fb0f22`), 0 polling loops.
- **What went well:** Batched initial reads (hand-off + LEARNINGS + target file), deleted hand-off cleanly, planned and stopped before editing, verified exact Gemini `aria-label` strings from the user's recording, and delegated edit + rebuild + push to a tiny 8-step Hydrogen (Low) helper.
- **Misses:** When the user closed the recorder Chrome window, `record.js` stayed open waiting for its in-page Done button; sending a newline to stdin didn't exit it, causing a ~5 min wait before we killed the task and read `recorder.log` directly.
- **Next time:** Remind the user to click the recorder's in-page Done button (or if they close Chrome directly, check `recorder.log` right away instead of waiting on stdin).

## 2026-12-28 — Antigravity — Replace WebView2 hardcoded sleeps with MutationObserver waitFor and cap 3 windows

- **Task:** Replace all WebView2 hardcoded JS `sleep(...)` calls with AutoMIG-style `MutationObserver` `waitFor`, skip re-clicking already-selected model, lower WebView2 concurrent cap 5 -> 3, and start 60s timeout when queued WebView2 job acquires its window slot.
- **Numbers:** Main 30 API steps total (avg 53.4k/step, 90% cache hit); Helper 2 (`a2d9f663`, Hydrogen Low) 13 API steps (avg 56.3k/step, 92% cache hit); 1 build for this pass (`RESULT: ALL MARKERS IN BUNDLE`), commit `bb6b951`.
- **What went well:** Checked `dist\dashboard.log` with a single filtered search, inspected AutoMIG's `MutationObserver` pattern in one batched turn, planned and stopped before editing, and delegated the 2-file edit + rebuild + push cleanly to a fresh 13-step Hydrogen (Low) helper with zero `sleep(` left in WebView2 JS.
- **Misses:** First `dist\dashboard.log` tail (300 lines) missed the Nano Banana entries due to uvicorn/poll noise, requiring a second tail (2500 lines).
- **Next time:** Use a wider tail (e.g. 2500+ lines) or direct `Select-String` on `dist\dashboard.log` on the first pass when looking for recent generation runs.

## 2026-12-29 — Antigravity — AGY single-conversation parallel batch, fallback on any error, UI lag fix, 30-step rule

- **Task:** Shipped WebView2 `modelDone` parenthesized-name verification (`2fb0f22`), AutoMIG-style `MutationObserver` `waitFor` with zero hardcoded JS sleeps + 3-window cap + slot-acquire 60s timeout reset (`bb6b951`), and AGY single-conversation parallel batching + fallback on any AGY refusal/error + UI queue lag fix + 30-step rule update (`908102c`).
- **Numbers:** Main ~44 API steps (avg ~65k context); 5 Hydrogen (Low) helpers used cleanly (modelDone 8 steps, waitFor 13 steps, parallel backend + frontend + build/push); 3 clean builds, 0 polling loops.
- **What went well:** Used live recorder capture to verify exact Gemini `aria-label` strings (`Open mode picker, currently Helium`), parallelized backend + frontend edits cleanly into separate Hydrogen (Low) helpers, and auto-handed off at the 40-step hard cutoff.
- **Misses:** Suggested `/newchat` at 35 steps before the 40-step hard cutoff (corrected immediately by user; updated `GEMINI.md` and `chat_size_warn.js`).
- **Next time:** Treat 30 steps strictly as a quiet wrap-up warning and keep implementing until the 40-step hard cutoff.

## 2026-12-29 — Antigravity — Fix AGY batch re import, archiving, slot timeout, and outputs rAF

Task: Fix AGY batch missing import re & archiving, WebView2 slot timeout reset, and outputs panel rAF coalescing.
Numbers: Main 16 steps (avg 62k), 1 Hydrogen Low helper 10 steps (avg 34k, 57% batched). 1 background build, 0 bloated helpers.
Misses: 1 brief Start-Sleep when restarting frozen app on startup; could have batched 2 startup checks.
Next time: Keep delegating cleanly to Hydrogen Low helpers and avoid Start-Sleep in main chat.

## 2026-12-29 — Antigravity — AGY batch parent-folder image pickup & WebView2 waiting-slot fix

Task: Fix AGY batch parent-folder image pickup and WebView2 waiting-slot timeout reset.
Numbers: 2 Hydrogen Low helpers (10 steps avg 34k + ~10 steps), 0 bloated helpers, 2 background builds, all edits cleanly delegated.
Misses: None in round 2 (all reads batched, exact file:line evidence before planning).
Next time: Keep this exact fast diagnose -> plan -> delegate to Hydrogen Low workflow.

## 2026-12-29 — Antigravity — AGY batch quota cooldown & WebView2 no-image response logging

Task: Detect AGY batch quota errors for 4h cooldown and log full Gemini response on WebView2 no-image failure.
Numbers: 3 Hydrogen Low helpers (10 steps each, avg 34k-38k), 0 bloated helpers, 3 background builds, all edits cleanly delegated.
Misses: None in round 3 (1 log check, 1 plan, 1 clean helper).
Next time: Keep this exact fast diagnose -> plan -> delegate workflow.

## 2026-12-29 — Antigravity — WebView2 queue timeout, model_mode fix, and Settings Refresh models

- **Task**: Fix WebView2 queue-wait 60s timeout, pass `model_mode` to WebView2, remove per-generation model scraping, add manual "Refresh models" button in Settings.
- **Numbers**: Main 11 steps (avg 64k, 79% cache), Helper 14 steps (Hydrogen Low, avg 55k, 90% cache). 1 background build, 0 polling, 0 foreground waits >60s.
- **What went well**: Batched investigation reads, caught missing `"model": model_mode` in `_enq_kwargs` immediately, clean one-shot Hydrogen Low implementer brief, single rebuild + commit.
- **Misses**: None.
- **Next time**: Keep this exact pattern — verify settings vs. `_enq_kwargs` when checking why a setting wasn't applied.

## 2026-12-29 — Antigravity — True-parallel WebView2 setup, scrape_models fix, Gemini-said flicker

- **Task**: True-parallel WebView2 optimization (`requestAnimationFrame`-coalesced `MutationObserver`, model-first menu selection + `aria-checked` skip, 400ms `_eval_async_js` poll, `scrape_models` `_eval_js_sync` fix, `"Gemini said"` flicker fix).
- **Numbers**: Main 21 steps (avg 77k, 89% cache), Helper #2 10 steps (Hydrogen Low, avg 40k, 85% cache). 0 polling, 0 foreground waits >60s.
- **What went well**: Found the true root cause of 3-window contention (shared renderer thread + unthrottled `MutationObserver` + 150ms UI-thread polling + double Thinking-level open) without needing a serializing lock; helper #2 finished in 10 steps.
- **Misses**: Helper #1 introduced an undefined `_eval_js_sync` typo in `scrape_models()` that wasn't caught before rebuild.
- **Next time**: When a helper adds a new function, verify every helper call name it uses against existing module functions before building.

## 2026-12-29 — Antigravity — Fix scrapedModels, scrape_models IIFE, modelBtn text matching

- **Task**: Fix `scrapedModels` ReferenceError, `_JS_SCRAPE_MODELS` trailing `()`, and `modelBtn` `innerText`+`aria-label` matching + sub-timings.
- **Numbers**: Helper #3 ran cleanly on Hydrogen Low, 1 background build (`RESULT: ALL MARKERS IN BUNDLE`), 1 commit (`54eb4be`).
- **What went well**: Pinpointed all 3 issues in 1 log search and landed the fix in a single short helper pass.
- **Misses**: Earlier helper left a stale `scrapedModels` reference and an IIFE trailing `()`.
- **Next time**: Always grep for removed JS variable names and double-check async JS wrapper signatures before building.

## 2026-12-29 — Antigravity — Mid-batch AGY quota detection, clear fallback UI status, 6s idle resubmit

- **Task**: Detect AGY quota limits mid-batch for immediate WebView2 fallback, show clear step-by-step fallback status on job cards (flipping timed-out cards back to running), and cut WebView2 idle re-submit wait from 12s to 6s.
- **Numbers**: Helper #4 (`Gemini Hydrogen (Low)`) completed cleanly with 1 background build (`RESULT: ALL MARKERS IN BUNDLE`) and 1 commit (`1681211`).
- **What went well**: Pinpointed the exact 4-second race between AGY quota reporting (64s) and the 60s timeout, plus the 12s idle re-submit delay, in one log check; helper landed all 4 files cleanly.
- **Misses**: None.
- **Next time**: Keep helper briefs tight and focused so each pass stays well under 15 steps.

## 2026-12-29 — Antigravity — Nano Banana guidelines, route separation, and WebView2 import re fix

Main chat [gemini-4-neon-low]: ~22 API steps, ~57k avg context, 85% cache hit. 5 Hydrogen Low helpers (all <=15 steps, <=56k avg). Zero main-model builds, harness runs, or polling loops. Delivered 3-part Nano Banana research, AutoMIG-derived guidelines (zero examples), dedicated Nano Banana AI route + Tier-0 separation (8edcfa1), and missing import re refusal-check fix (9c46005). Misses: none major; 1 minor look-only pair before briefing. Strategy: keep parallel Hydrogen investigators + reusing under-cap implementer for quick follow-up fixes.

## 2026-12-29 — Antigravity — Pre-flight build safety guard

- Tool: Antigravity | Task: Pre-flight build safety guard in the exe build script
- Numbers: Main 8 steps (avg 50.5k) | Helper 7 steps (avg 39.0k) | Total 3m 29s | 42% batched, 0 polling, 0 foreground waits.
- What went well: Batched initial reads + MST read-only reference + live RunPod check; planned and stopped for approval; delegated all 3 file edits + unit tests + live read-only check to a single fast Gemini Hydrogen (Low) helper; left running app and live pod completely untouched.
- Misses: None (pre-tool hook matched the script filename inside a git show command; switched to git show --stat).
- Next time: Use git show --stat when reviewing commits that touch the exe build script.

## 2026-12-29 — Antigravity — Experiment UI redesign, 10-star ratings, refusal guard & manual-stop fix

- **Task:** Experiment UI redesign (10-star ratings, per-round grouping/feedback, all jobs/stills shown), refusal-history guard, manual pod-stop fix, and context-truncation report.
- **Numbers:** 8 main API steps, avg 33.8k context/step (82% cache hit), 0 foreground waits >60s, 0 identical re-reads; 3 parallel research helpers + 2 parallel implementer helpers + 1 build/commit helper (all Gemini Hydrogen Low).
- **What went well:** Parallelized investigation and implementation cleanly; caught the After Hours Experiment UI (`ah_create.js`) immediately; one rebuild (`2m7s`, `ALL MARKERS IN BUNDLE`) and clean push (`e9b4fac`).
- **Misses:** First research helper checked Classic `app.js` instead of `ah_create.js` for the Experiment UI, costing 2 quick follow-up lookups in main chat.
- **Next time:** Include `frontend/ah/` explicitly in UI research briefs so helpers don't stop at Classic `frontend/app.js`.

## 2026-12-29 — Antigravity — Video reports (live preview, Civitai video upload) + assistant NameError fix

- Task: Video reports (Live preview for videos, Automated Civitai video upload, H3 interpolation research) + Experiment-plan NameError crash fix.
- Numbers: Main 35 API steps (avg 61k, 93% cache hit); 7 Hydrogen Low helpers (5-18 steps, 25k-47k avg); 54% batched; 0 foreground waits >60s; 0 main-model builds/polling/log-reads.
- What went well: Parallel 3-way research at start; caught and fixed `_looks_like_refusal` NameError immediately; recorded live Civitai Red flow and built full one-click Playwright/CDP uploader reusing `dist/crd-chrome-profile`.
- Misses: Main chat had a 3-step run of single look-only steps; second exe rebuild was blocked by active RunPod pod (left for user to trigger once pod stops).
- Next time: Batch adjacent single file/grep lookups in main chat into one turn.

## 2026-12-29 — Antigravity — Revert Experiment UI redesign + exe rebuild

- **Task:** Revert Experiment UI redesign (keeping pre-completion job cards) + rebuild/relaunch exe (bundling dcab000 Civitai video upload).
- **Numbers:** Main 6 steps (avg 47k, 62% cache) · Helper 9 steps (avg 34k, 83% cache) · 1 background build · 0 polling · 0 foreground waits >60s.
- **What went well:** Batched hand-off read + LEARNINGS.md + git diff in turn 1; concise plan-before-edit; delegated revert + commit + build + relaunch to a single Hydrogen Low helper cleanly.
- **Misses:** None.
- **Next time:** Keep the same tight batching and one-shot Hydrogen Low delegation.

## 2026-12-29 — Claude Code — Gemini rules port, experiment view, ratings, compare and chat fixes

- **Task:** Port Gemini rules and checks to Claude; experiment view on normal cards; 10-star ratings; video comparison; chat stop, line breaks, copy, revert. Build, full review and push handed to the next chat.
- **Numbers:** Main 16 steps at 193k average context; 5 Sonnet implementers (9-24 steps, 107k-134k average) and 1 web-fetch; 0 builds, 0 polling.
- **What went well:** Causes found in code before the plan; five helpers with separate files and a fixed shared API ran in parallel with no clashes.
- **Misses:** The first look printed whole hooks, skills and log lines into the main chat, so it passed the 150k limit by step 5. All five implementers went over 100k average context.
- **Next time:** Let an investigator compare large rule and hook sets and return only the differences.

## 2026-12-30 — Claude Code — Review of experiment cards, ratings, chat revert; rebuild blocked

Main 11 steps, avg 147k context; implementer 17 steps, avg 74k. Review found and fixed 4 frontend problems (0788d0e). Rebuild did not happen: pre-build check blocked it (app reports pod status "offline", counted as active) - no force used, app untouched.
Misses: read about 130 KB of diffs plus all hooks in one step, so the chat hit the size cutoff by step 10; the build brief did not run the pre-build check first, and the build procedure deletes the exe before that check.
Next time: review large diffs one commit per chat stage or via a read-only helper that returns suspect hunks; run scripts/pre_build_check.py before promising a rebuild.

## 2026-12-30 — Claude Code — Pre-build check fix, rebuild and push

Finished the blocked rebuild: "offline" counted as an active pod in the pre-build check; fixed, committed, rebuilt once by a helper (all markers present), pushed.
Numbers: main 11 API steps at 82k average context; one Sonnet helper, 9 steps at 60k; 6 minutes in total; one build.
Good: the check was tested against five pod states before use; timing the endpoint found the second cause of the block (3 s timeout against a cold Nano Banana status check).
Misses: the build brief told the helper to look for "Ratings migration" in dashboard.log without checking where the frontend writes that line.
Next time: confirm where a log line is written before asking a helper to find it.

## 2026-12-30 — Antigravity — Add plan safety guard for missing launch_pod and default models

- **Task:** Diagnose why plans sometimes queue jobs without starting a pod, and add an automatic plan safety guard (`_ensure_plan_launches_pod`) in `backend/agent_loop.py`.
- **Numbers:** Main (Neon Low) 14 steps (avg 56.7k, 89% cache); Investigator (Hydrogen Low) 7 steps (avg 93.3k); Implementer (Hydrogen Low) 12 steps (avg 34.4k). 62% batched, 0 polling/timers, 1 background build (`RESULT: ALL MARKERS IN BUNDLE`), 8m 28s total.
- **Misses:** The read-only investigator (`EnableWriteTools: false`) lacked shell access to grep the 9k-line log, so the main chat ran 4 quick PowerShell searches on `dashboard.log` / `dashboard.log.2026-12-29` (1 had a minor PowerShell piping syntax error).
- **Next time:** Keep log searches batched into 1 PowerShell command when the read-only investigator hits a large rotated log.

## 2026-12-30 — Claude Code — Pod card regression fix and hand-off

After the rebuild the user reported the pod card missing in the experiment view: a regression from the experiment-cards work.
Cause: the experiment refresh keeps the card in place, and the next line hid the card because no empty slot was left. Reproduced with the app's own functions in a headless page, fixed in ah_create.js (ddfa1d2), not rebuilt.
Second regression reported: the four-character image ID badge was dropped when the experiment cards were replaced by the normal cards.
Misses: the earlier review read the refresh code but never ran it for two refreshes, and nobody listed what the old experiment card showed before replacing it.
Next time: run a changed refresh function twice in a headless page before building, and compare the old and new element lists.

## 2026-12-30 — Claude Code — UI review and approved fix batch (part 1)

- Task: 11-item UI/AI-rules batch: investigation, plan, then six implementation commits (1e77c69, eeccf3b, 37004d6, 354bb45, ed07e22, 1ebc2f0, e43faa1). No build yet.
- Numbers: main 36 steps, 124k avg; 11 helpers, 6 over 100k avg (worst: viewer 179k, 22 turns).
- Good: plan before edits, no harness/build in the main chat, helpers owned separate files so parallel commits did not clash.
- Misses: main chat passed the cutoff because implementation of 6 workstreams started at ~110k context; two UI/feature briefs were too big; one helper's headless check hung 11 minutes without a time limit; the first UI review captured unhidden media and was stopped by a safety check.
- Next time: hand off right after the user approves a big plan if context is already near 100k; give each headless check a hard timeout; hide media before any screenshot.

## 2026-12-30 — Claude Code — UI and AI-rules batch part 2, flashing and load investigations

Task: UI / AI-rules batch part 2 (IDs, Compare, Experiments rating, confirm boxes, dead AI rules) plus two read-only investigations (flashing, load). No rebuild yet.
Numbers: main 18 steps, 112k avg context; 8 Sonnet helpers, 8-27 steps each, avg 66k-150k; 23% of steps batched.
Real misses: main chat passed 100k average by step 12, mostly from reading a whole 29 KB diff itself and long briefs; the Create page helper had 7 items (150k avg) and the Experiments helper 7 items plus 2 added mid-run (127k); parallel helpers shared one scratch folder and one overwrote another's script; two helpers left a stray python prompt running (one wrote a 148 MB junk file).
False flags: "build 1" and "app-log reads 1" in the main chat were the pod/app-state check, no build ran.
Went well: file ownership per helper, no edit collisions across five parallel implementers; investigations ran while code was written.
Next time: at most 4 items per UI helper; own scratch subfolder per helper; diffs over 20 KB go to the reviewing helper.

## 2026-12-30 — Claude Code — Screen fixes, crash reload and AI manual corrections

Numbers: main 19 steps, avg 103k context; 4 helpers (27 steps/133k, 27/134k, 21/122k, 11/88k). Chat about 15 min.
Good: live pod check first (explicit API answer, not the silent banner); four independent helpers in parallel; no file conflicts; main chat fixed the AI manual while waiting.
Misses: main context jumped to 111k by step 11 (long hand-off plus wide code prints of the manual, memory_edit and main.py). Three helpers passed 100k average. The scorecard's "build 4" are read-only pre_build_check/py_compile calls, no build ran.
Found: renaming a retired command in the manual was not enough; the surrounding steps told the AI to do things the app always rejects.
Next time: hand AI-manual corrections to a text helper; print only the lines needed.

## 2026-12-30 — Claude Code — Still video thumbnails, note autosave fix and rebuild

Task: review two commits, still pictures for video thumbnails, picture retry glitches, note autosave fix, one rebuild, findings on load behind other windows.
Numbers: main 17 steps, 127k avg context; 2 Sonnet helpers (15 steps/105k, 12 steps/62k). About 20 min.
Good: review before build, edit and build in separate helpers, live pod check before the build, one build only. Idle load behind other windows 26% -> 4.3% of one core.
Misses: main context jumped to about 100k by step 3 because two whole diffs plus wide code prints were read in one go. An outdated bundle check failed the build script: commit 6097e8c reworded the AI manual without updating its marker (repeat of rule 38), and the pre-build step did not look for it.
Next time: run the marker search against source before building; send diffs over 20 KB to a reviewing helper.

## 2026-12-30 — Claude Code — Cards, viewer, timings, AI lookups, video upload

Task: UI corrections, pod/image cards, true timings, viewer restore, AI lookup loop, Civitai video upload. 7 Sonnet helpers, 7 commits, no build (handed on).
Numbers: main 25 API steps at 116k avg context (over the 100k limit); helpers 10-26 steps at 100k-155k avg. No re-reads, no polling by the main chat, no app closed.
Good: field names fixed up front between backend and UI helpers; helpers never shared a file; review caught left-out model names being truncated; the publish check compared the live post with an image post and found missing details.
Misses: main context jumped about 60k from printing whole publish code, the upload driver and a full diff in the main chat; helpers with 5-6 items ran at 137-155k average; five diffs left unreviewed for the next chat.
Next time: an investigator traces a feature end to end; the main chat reads only the deciding hunks.

## 2026-12-30 — Claude Code — Details panel, video publishing, review

Task: review of yesterday's unreviewed diffs, video publishing like images, facts store (GPU, times, cost), Details panel redesign. 7 Sonnet helpers, 7 commits, no build (handed on).
Numbers: main 23 steps at 103k avg context; helpers 10-19 steps at 83k-128k avg. No re-reads, no polling, app left alone. About 25 min.
Good: three read-only checks ran in parallel first; one written data format let backend and UI helpers work at the same time; a review caught a stale build marker before the build; a helper's side finding (repair doubled unnumbered plan steps) was reproduced and fixed.
Misses: the chat started near 75k context and passed the cutoff before the build; briefs with 6-8 items ran at 113-128k average.
Next time: keep the build and final review for a chat of their own when a hand-off already holds three workstreams.

## 2026-12-30 — Claude Code — Final review of Details panel batch

Final review of the Details panel and publishing batch. 15 main steps at 114k avg context, 1 investigator (14 steps, 103k avg), under 5 minutes.
Good: review helper ran in parallel with an offline join test using REAL backend replies; found a caching bug, a long-video crash risk and misleading Nano Banana rows; all fixed, tested and pushed in one commit.
Misses: the main chat hit the 150k cutoff before the build because it printed whole modules and long search results; one page test failed twice because the wait condition named a function.
Next time: keep whole-file prints out of the main chat; the new chat only runs the build.

## 2026-12-30 — Claude Code — Final rebuild of the Details panel batch

Task: one rebuild of the finished cards/viewer/gauges/publishing/Details batch, plus one small viewer fix (Edit image hidden for videos, where the upload always refuses them).
Numbers: main 7 steps (57% batched), avg 86k context; one implementer 11 steps, avg 76k; one build, all markers present, 7c5bce3 pushed.
Misses: the build helper used one sleep 5 for the startup check and batched only 18% of its steps. Main chat printed long code and report excerpts in one step.
Good: the button was checked before the build, so one build was enough. A dead Civitai link found in the log was traced; several candidates, so left for the user to pick.
Next time: the build brief gives the startup check as one single command.

## 2026-12-30 — Antigravity — Non-UI investigations & generation facts timing fix

- **Task:** 4 non-UI investigations (pod boot failures, failed still, missing generation time/cost, broken Civitai LoRA) + fix for _note_history_times in ackend/comfy_client.py.
- **Numbers:** Main 8 API steps (avg 52k/step, 80% batched); 2 parallel Gemini Hydrogen (Low) investigators (13 steps / 40k avg, 5 steps / 33k avg); 0 polling, 0 foreground waits >60s.
- **What went well:** Parallel Hydrogen Low investigators gathered all 4 evidence-backed answers in ~2 minutes; 1-line fix committed and pushed cleanly (e40338) without touching rontend/ or overlapping Claude Code's build.
- **Misses:** One initial dist\dashboard.log scan ran in the main chat (could have been delegated entirely to the investigators).
- **Next time:** Keep even the first log scan inside the parallel investigator helpers when launching them on turn 1.

## 2026-12-30 — Claude Code — UI round: pod cards, job cards, viewer bar, scrolling

- Task: 21-item UI round (pod cards, job cards, viewer, laggy scrolling), 5 implementers plus 1 build helper.
- Numbers: main 23 steps, avg 104k; helpers 14-21 steps each but avg 109-161k context.
- Good: helpers split by file ownership, no edit clashes; lag measured before/after (frame avg about 35 to 23 ms headless); one rebuild after the last edit; no look-only streaks.
- Misses: every helper passed 100k average context within 21 steps, mainly from ah_create.js / ah_gallery.js reads; main chat printed the /newchat file, a whole test script and a long diff; one 90 s page check ran in the foreground.
- Next time: tell helpers to read functions by grep + short ranges, and review diffs by suspect hunks only.

## 2026-12-30 — Claude Code — UI rebuild and first real-run check

Task: final rebuild of the UI round, check of the user's first real run, one pod-card fix (deleted images dropped out of the figures), second rebuild.
Numbers: main about 20 steps at about 87k avg context (latest 117k); two implementers, one build each; no polling.
Good: the build waited for the parked pod; the user's own run was used as evidence; the saved pod record was compared with the log, which exposed the wrong first-image time; the fix was tested on the real functions.
Misses: long log excerpts were printed in the main chat; four look-up rounds where an investigator could have traced the run; a second build was needed.
Next time: an investigator compares each saved card figure with the log after a real run.

## 2026-12-30 — Antigravity — Agent form-ack timeout, GPU reliability formula & race runner-up promotion

- **Task:** Follow-up H3 video LoRA experiment + retry + GPU scoring/race-swap investigations, fixes (ackend/agent_loop.py, ackend/gpu_stats.py, ackend/runpod_manager.py), and single clean exe rebuild.
- **Numbers:** Main 29 API steps (avg 70k/step, 91% cache hit); 5 Gemini Hydrogen (Low) helpers (5–13 steps each, 33k–48k avg); 1 background build in helper; 0 polling, 0 foreground waits >60s.
- **What went well:** Every helper stayed tiny and fast; all 4 backend fixes bundled into ONE clean exe rebuild (ebc0e35, RESULT: ALL MARKERS IN BUNDLE).
- **Misses:** None significant (had 2 short stop-guard pauses while intentionally waiting for user approval before rebuilding).
- **Next time:** Keep delegating all multi-file investigations and builds to short Hydrogen Low helpers.

## 2026-12-30 — Antigravity — RACE SWAP UI broadcast & superseded-winner cleanup + hard-cutoff hand-off

- **Task:** Final RACE SWAP UI broadcast + superseded-winner cleanup (122c800) and clean exe rebuild, followed by automatic 40-step hard-cutoff /newchat hand-off.
- **Numbers:** Main ~44 API steps (avg 80k/step); 7 Hydrogen (Low) helpers total (all short, 5–13 steps except final implementer which hit 35-step hook right after finishing); 2 builds total (both in helpers).
- **What went well:** Diagnosed the invisible RACE SWAP UI bug and double-billing bug immediately, fixed both cleanly in 122c800, verified RESULT: ALL MARKERS IN BUNDLE, and handed off cleanly at the 40-step cutoff.
- **Misses:** Final implementer hit the 35-step cap right at its final send_message (still completed all edits, commit, push, and build cleanly).
- **Next time:** Keep helper briefs tight so implementers stay under 25 steps.

## 2026-12-30 — Antigravity — Fix wait_for_comfyui _fail_pod_id UnboundLocalError and early pod start rule

- **Tool:** Antigravity
- **Task:** Diagnose and fix `wait_for_comfyui` `_fail_pod_id` UnboundLocalError and clarify `EARLY POD START` rule for concept-approval / follow-up turns
- **Numbers:** Main 12 API steps (avg 54k/step, 72% cache hit); 1 Implementer helper on Gemini Hydrogen (Low) 12 API steps (avg 39k/step, 87% cache hit); 1 background build; 0 foreground waits >60s; 0 polling/timers; longest single look-only run = 1.
- **What went well:** Found both root causes from `dist\dashboard.log` (including the AI's own thinking block) in 3 batched lookup turns, got plan approval before editing, delegated both edits + rebuild + commit/push cleanly to a single compact Hydrogen Low helper.
- **Misses / next time:** None significant; keep keeping main-chat log queries compact and delegating edits + builds to Hydrogen Low helpers.

## 2026-12-30 — Antigravity — Fix RACE SWAP queue+UI, runner-up boot stats, faster rebuild+launch

- **Tool:** Antigravity
- **Task:** Fix `RACE SWAP` queue stall (`status=ready`) and pod-card UI false-failure, record runner-up boot success/failure stats, remove `--clean` from normal rebuilds, and defer `desktop_app.py` backend imports
- **Numbers:** Main 25 API steps (avg 76k/step, 88% cache hit); 2 parallel Hydrogen Low helpers (7 steps / 34k avg; 20 steps / 43k avg); 1 background build per fix batch; 0 foreground waits >60s; 0 polling/timers; longest single look-only run = 1.
- **What went well:** Split the 5 approved items across 2 parallel Hydrogen Low helpers with disjoint files, then ran a single rebuild + push (`f7c370f` + `c6a6f1f`).
- **Misses / next time:** None significant; keep splitting multi-layer work into parallel Hydrogen Low helpers.

## 2026-12-30 — Antigravity — Fix remaining ready-status checks, race_swap_enabled toggle, keep early-started pods ready

- **Tool:** Antigravity
- **Task:** Fix remaining `status=ready` checks in `generation_queue.py`, add `race_swap_enabled` Settings toggle, and keep early-started active pods ready across concept-approval turns
- **Numbers:** Main ~34 API steps; 2 parallel Hydrogen (Low) helpers completed all 5 files + single background rebuild (`105.4s`, `RESULT: ALL MARKERS IN BUNDLE`) + commit `0ebc67f`.
- **What went well:** Clean parallel split (backend + frontend), exact shared API field name (`race_swap_enabled`), single rebuild, fast turnaround (~3 min end-to-end).
- **Misses / next time:** Earlier audit of `generation_queue.py` only checked `("running", "creating", "starting")` instead of all `state.status` checks; grep `state.status` broadly on the first pass.

## 2026-12-31 — Antigravity — open_questions prefix fallback and Approve All error UI

Tool: Antigravity
Task: Apply Round 3 open_questions update, add unambiguous title-prefix fallback in backend/open_questions.py, and unify Approve All error handling in frontend/app.js.
Numbers: Main chat 8 API steps (avg 59k/step), Hydrogen Low helper 12 API steps (avg 35.6k/step, 84% cache hit), 1 background build, 0 foreground waits >60s, 0 main-model builds/harness/polling.
Misses: One PowerShell quoting typo on the resume pod check; otherwise clean.
Strategy: Keep delegating code+build to Hydrogen Low with tight line-range briefs.

## 2026-12-31 — Antigravity — Clarify open_questions replace rule in tier0_rules

Tool: Antigravity
Task: Clarify open_questions replace rule in backend/tier0_rules.md and dist/tier0_rules.md so text holds only old text.
Numbers: Follow-up delegated cleanly to fresh Hydrogen Low helper; 1 background build; 0 main-model builds/harness/polling.
Misses: Helper did not relaunch ComfyRunPodDashboard.exe when Get-Process returned empty; fixed immediately in main.
Strategy: Keep reminding build helpers to relaunch dist\ComfyRunPodDashboard.exe if not running after build.

## 2026-12-31 — Claude Code — Job progress and edit window, part 1

Job progress batch, part 1 of 2: data format, backend stages/time left (5b966cf, 7ff499d), expanded edit window (876ccf6). No build yet.
Numbers: main 17 API steps, 107k avg. Helpers: backend 26 steps at 151k avg, edit window 35 steps at 136k avg. No builds, no harness, no foreground waits.
Good: one written data format before any helper; two helpers with separate files ran in parallel; diff review found that a plan's time left ignored jobs queued ahead, fixed and tested.
Misses: both helpers passed 100k average; the backend brief held a new module, history, wiring and an endpoint. Main reached the size limit after half the batch (large first look-ups).
Next time: split a new backend module from its wiring; one item group per UI helper.

## 2026-12-31 — Claude Code — Job cards part 2: redesign and progress bars

Task: job cards part 2 (review of the edit window, card redesign, progress bars on cards).
Numbers: main 20 steps, 139k average context; helper C 28 steps at 141k; helper D1 18 steps at 113k. No builds, no pods, no harness.
Went well: the main model judged the redesign from its own screenshots and fixed it in one pass; four page checks ran in parallel.
Misses: main context jumped by printing a whole diff, the full style sections and ten tall screenshots; a repeated test difference was first called a timing blip and was only traced (to the mock's empty pod status) after it came back.
Next time: open cropped or downsized screenshots; trace any test difference before calling it noise.

## 2026-12-31 — Claude Code — Progress bar review, plan card time left, rebuild

Task: reviewed and restyled the job-card progress bars, added whole-plan time left to the plan card, one rebuild.
Numbers: main ~14 steps at ~105k average context (hand-off, full diff and pictures loaded early); helper D2 19 steps at 117k average; one build, in a helper; mock checks 25/25 passed.
Good: independent checks ran in parallel; look judged from one combined picture; both new backend modules added to the exe verifier.
Real misses: D2 passed 100k average although it had one item (large reads of ah_create.js); a quoting mistake in a patched test script cost one repeat run; the full 500-line diff was printed in the main chat.
False flags: "build 4" are greps and the pre-build check, no build ran in the main chat.
Next time: give a UI helper the exact line ranges to read; judge a progress design by which words belong to which bar.

## 2026-12-31 — Claude Code — Bundle the Civitai upload driver

Task: bundle the Civitai upload driver in the exe (344c153). No build (goes in the next one), no upload.
Numbers: main ~7 steps at ~78k average context (mostly the fixed start-up load); no helpers, builds or harness.
Good: read the driver before bundling it; the hand-off's one-line change would have moved the saved Civitai login into a folder every rebuild wipes. Launch settings checked offline with a stand-in process.
Misses: the first verifier entry checked the source copy, which proves nothing about the exe; caught before commit.
False flags: "build 6" are reads and edits of the build script; no build ran.

## 2026-12-31 — Antigravity — Fix 409 on ready pods, normalize multi-job GPU cost, demote failed GPUs on retry

- **Task:** Diagnose 13-job experiment GPU selection (RTX PRO 4500), retry behavior, parked-pod/race swap, and 409 on still; implement 3 approved fixes (ready-pod 409, per-job GPU cost normalization, demote recently failed GPUs on retry), rebuild exe, and push.
- **Scorecard:** 6m 21s total. Main [Neon Low]: 7 API steps, avg 45k/step (82% cache). Investigator [Hydrogen Low]: 4 API steps, avg 36k/step. Implementer+Builder [Hydrogen Low]: 10 API steps, avg 40k/step (86% cache). 57% batched, 0 polling, 0 foreground waits >60s, 1 background build in helper.
- **Misses:** None.
- **Next time:** Keep delegating log digging and implementation+build to short, focused Hydrogen Low helpers.

## 2026-12-31 — Antigravity — Include all plan job models in pod boot, fix 20s live-download timeout, sync race-swap timings

- **Task:** Diagnose why 13-job run failed (Krea2 still models left out of boot downloads + 20s live-download ReadTimeout), explain GPU race scores (A40 vs RTX 6000 Ada) and race-swap UI accuracy; implement all 3 fixes (merge all `per_job_sets` models into pod boot, raise live-download timeout 20s -> 120s, sync `created_at`/`running_since` on race swap), rebuild exe, and push (`d805cd9`).
- **Scorecard:** 32m 49s cumulative (2 user tasks). Main [Neon Low]: 18 API steps, avg 54.5k/step (91% cache). 5 Hydrogen Low helpers: 4–13 steps each, avg 31k–50k. 56% batched, 0 polling, 0 foreground waits >60s, 1 background build per task (in helper).
- **Misses:** None.
- **Next time:** Keep delegating log digging and implementation+build to short, focused Hydrogen Low helpers.

## 2026-12-31 — Antigravity — Do not stamp video frames onto image-only jobs during launch_pod pre-scan

- **Task:** Diagnose why opening still `qj_2a4c8fc9b3e7` was rejected as a video job (`_plan_job_video_fields` stamped `frames: 107` and `_video_segment_frames: 39` onto image-only job during `launch_pod` pre-scan); fix `_plan_job_video_fields` in `backend/agent_loop.py`, rebuild exe, and push (`3420893`).
- **Scorecard:** 43m 43s cumulative (3 user tasks). Main [Neon Low]: 31 API steps, avg 63k/step (94% cache). 8 Hydrogen Low helpers: 4–13 steps each, avg 25k–50k. 0 polling, 0 foreground waits >60s, 1 background build per task (in helper).
- **Misses:** None.
- **Next time:** Keep delegating log digging and implementation+build to short, focused Hydrogen Low helpers.

## 2026-12-31 — Antigravity — Require CUDA 12.8+ RunPod hosts, build from .spec, background startup sweeps

- **Task:** Fix RunPod CUDA driver mismatch (`allowedCudaVersions`), speed up exe rebuilds (`.spec` build + `upx=False` + drop duplicate `pre_build_check.py`), and speed up app startup (background startup sweeps + fast `time_lock` check), rebuild exe (`113.7s`), push (`f795ffd`), and auto-handoff at 41-step hard cutoff.
- **Scorecard:** 1h 4m cumulative (4 user tasks). Main [Neon Low]: 42 API steps, avg 70k/step (95% cache). 11 Hydrogen Low helpers: 4–15 steps each, avg 25k–50k. 0 polling, 0 foreground waits >60s, 4 background builds (1 per task, all in helpers).
- **Misses:** None.
- **Next time:** Keep delegating log digging and implementation+build to short, focused Hydrogen Low helpers, and hand off cleanly at the 40-step cutoff.

## 2026-12-31 — Antigravity — Fix RunPod v2 gpu.minCudaVersion 422

- **Task:** Diagnose HTTP 422 on RunPod v2 pod creation (`allowedCudaVersions`) and move CUDA 12.8+/13.0 floor into `gpu.minCudaVersion` with 400/422 fallback.
- **Scorecard:** Main 15 API steps (avg 50.6k/step, 84% cache); Hydrogen Low helper 11 API steps (avg 31.9k/step, 85% cache). 0 bloated helpers, 0 polling, 1 build in helper, 0 protected files touched.
- **What went well:** Verified `CreateGpuConfig.minCudaVersion` directly against live `https://api.runpod.io/v2/openapi.json` before planning; delegated edit + rebuild + commit/push cleanly to a Hydrogen Low helper (11 steps).
- **Misses:** 2 small PowerShell/OpenAPI one-liner retries (`KeyError: '/pods'` and regex quote escaping) when inspecting the live OpenAPI JSON.
- **Next time:** Keep OpenAPI inspection queries simple (avoid regex quotes in PowerShell `-c` strings).

## 2027-01-01 — Antigravity — Fix race-swap UI, multi-concept stills, Civitai upload, experiment rules, resource monitor

- **Task:** Investigate Exp 1 & Exp 2 runs + Civitai upload + guidelines, then implement 6 approved fixes (race-swap boot UI, multi-concept still matching, resource monitor, Civitai upload detection, default within-vs-between-batch experiment rules, 5 tracking reports), rebuild exe, and push (`069df5a`).
- **Scorecard:** Main 34 API steps (avg 74.5k/step, 90% cache); 4 parallel/sequential Hydrogen Low helpers (5–9 steps each, avg 27k–39k/step); 2 read-only investigators (5–8 steps; `4fbcee20` hit 112.5k avg because `EnableWriteTools: false` had no shell/grep to filter `dashboard.log`). 0 polling, 1 build per fix batch in helper, 0 protected files touched.
- **What went well:** Splitting the 6 items across 3 non-overlapping parallel Hydrogen Low helpers + 1 final build/commit helper kept every implementation helper under 9 steps and <40k avg context, finishing all 6 items + rebuild in ~4 minutes.
- **Misses:** Defining `investigator` with `EnableWriteTools: false` left it without shell/grep, so it had to read chunks of `dashboard.log` (hitting 112.5k avg) and the main chat had to run 3 targeted log queries.
- **Next time:** Give log investigators read-only shell/grep capability (or run one compact Python log-summary script first) so they never page through raw logs.

## 2027-01-01 — Claude Code — Time left, cards and experiments, part 1

Task: answers on time-left accuracy, job cards and experiments (3 investigators); approved 8-item batch, part 1: 3 implementers (estimates, experiment ids/canvas/feedback store, job cards); agent intent rule (e776be2); tracking reports. No build yet.
Numbers: main ~22 steps at ~108k average (cutoff hit). Helpers: investigators 11, 24 and 25 tool calls; implementers 21, 34 and 22 tool calls, final sizes 142-191k tokens.
Good: one shared format file before three parallel helpers; files split so none collided; a check before writing found another chat had changed the build and already filed two of the planned reports.
Misses: the approved batch was started at ~111k context although rule 67 says hand off first; the experiment-id brief held four items and ended at 191k tokens; the main chat printed whole report blocks and a long store function.
Next time: hand off right after the plan is approved when the chat is already near 100k.

## 2027-01-01 — Claude Code — Viewer rating panel, clear X, sent feedback; plan for sessions panel and plan card

Numbers: main chat 13 steps, 109k average context (9 min); investigator 7 steps at 66k; implementer 28 steps at 126k (3 frontend items). No builds, harness runs or pods.
Good: review, tests and exe markers were done while the helper worked; new requests got an evidence-based plan and waited for approval; finished batch committed (dc62dd1) before hand-off.
Misses: the main chat printed whole backend and frontend diffs in one step (about 50k context), so the cutoff came at step 9. The 3-item UI helper passed 100k average because ah_create.js and ah_gallery.js were both in one brief.
Next time: review large diffs only as suspect hunks, and split a UI brief that touches both ah_create.js and ah_gallery.js.

## 2027-01-01 — Antigravity — Fix idle CPU/battery drain and track WebView2 in ResourceMonitor

- **Task:** Checked `5919f7e` test status in `dist/dashboard.log`, investigated and fixed idle CPU/battery drain (`ah_create.js` chat-skin/MutationObserver/auto-save loop + idle 1s timers, WebView2 child tracking in `resource_monitor.py`), rebuilt exe, and pushed (`53f28fd`).
- **Numbers:** 8m 22s total. Main chat: 11 API steps, avg 43.6k/step (78% cache hit), 0 main-model builds/log-reads/polling. 3 Hydrogen Low helpers: 4 steps (25.9k avg), 9 steps (27.7k avg), 12 steps (36.6k avg). Total 81% cache hit, 1 background build.
- **Misses:** None significant — clean delegation, parallel investigation, one-shot implementer brief, and single rebuild.
- **Strategy for next time:** Keep splitting log verification and code investigation into parallel Hydrogen Low helpers and giving exact line ranges in implementer briefs.

## 2027-01-01 — Claude Code — Session cards, plan card details, empty chat

Session cards, hidden empties, plan card details and placeholders, empty chat, two experiment fixes. Main 24 steps at 113k average (over 100k); helpers 9/14/27 steps, plan-card helper averaged 136k. 7m 37s foreground waits, all headless page tests. No build in this chat: cutoff reached before it.
Misses: the start context was already large and the main chat printed a whole 30 KB UI diff plus full screenshots; the plan-card helper took two items plus a matching investigation in one brief.
Good: backend/UI contract written up front, no clashes; review caught a zeroed video count, wiped Gallery pictures, wrong pod cost, and another chat's save check that compared only data length.
Another session committed our half-finished ah_create.js and built an exe from it mid-edit.
Next time: commit our own finished item as soon as its review passes, so a parallel session cannot pick up half of it.

## 2027-01-01 — Claude Code — Plan-card review, leftover fixes and one rebuild

- Task: review of the plan-card commit, mock-page checks, leftover fixes, one rebuild (commit 49c021f).
- Numbers: main 17 steps at 119k average; three helpers, 14-30 steps at 104-145k average; one build; one commit before this entry.
- Went well: the review found a frozen parked-pod countdown in another session's commit; fixes and page checks ran side by side; the fixes were page-tested before the build.
- Misses: the review printed about 35k tokens of code and diffs into the main chat in the second look-up, which set the high average. All three helpers passed 100k average. The computer went idle for about 8 hours in the middle of a helper's check.
- Next time: review a large diff by function with a helper naming the suspect hunks.
- Scorecard note: "build 3 in main" is a false hit (read-only pre-build check and file listings); the 7h53m wait was the computer being idle.

## 2027-01-01 — Claude Code — Agent reply cards, job card pills, plan card models

Redesigned agent replies as JSON cards, one-line job stage pills with node list, real models on the plan card. 22 main steps, 115k avg context; 8 helpers, four of them 104-125k avg. No build, no pod.
Misses: main chat passed the cutoff because full diffs and five long helper reports came back into it; implementer helpers were again over 100k average.
Good: one written data contract let five helpers work at the same time without clashing; live AI text was kept out of dist until the rebuild.
Next time: for a 4+ part redesign, hand off to a new chat right after the investigations.

## 2027-01-01 — Claude Code — Session status tags and findings pictures

Main 14 steps at 96k average; helpers: tags 22 steps at 132k average, findings pictures 7 steps at 82k. No builds, no polling.
Good: two parallel helpers, each reviewed by diff; the helper's own find (a pod flag never set) was fixed in the same chat.
Misses: the tags helper passed 100k average because one brief held the tags plus four small fixes across ah_create.js. The main chat briefly added a wrong exception for "sold out" before reading the sender's code; caught by reading it and reverted before commit.
Next time: small fixes go to their own helper; read the code that sends an event before changing how it is shown.

## 2027-01-01 — Antigravity — GHCR lean base image build & baked-image selection fix

- **Tool:** Antigravity
- **Task:** Verify GHCR lean base image build, fix disk-space failure & baked-image selection bug, bake sageattention
- **Numbers:** Main 32 steps (avg 55k, 91% cache hit); 2 Hydrogen Low helpers (9 steps / 37k avg, 9 steps / 28k avg); 1 background build via helper; 0 foreground waits >60s.
- **Misses:** Two tiny misses: (1) split two edits to `.github/workflows/build-image.yml` across two turns instead of one `Edits` array; (2) hit the 3rd `schedule` timer hook block when checking GH Actions.
- **Next time:** Put all edits to the same file in one `Edits` array; keep timer check-ins to at most 2 per chat.

## 2027-01-01 — Claude Code — Chat look fixes and parallel sessions plan

- Main chat 16 API steps, 111k average context; implementer 23 steps at 139k average; three investigators 70-78k.
- Good: no polling, no build, causes proven from the log before planning, UI work and the parallel-session trace ran side by side.
- Miss: a log search that did not filter the 30-second "Pod scan" line filled a whole output.
- Miss: a 4-item UI brief in app.js again averaged over 100k context.
- Next time: filter Pod scan at the first search; give the plan-writer panel its own helper.

## 2027-01-01 — Claude Code — Parallel sessions stage 1

Task: stage 1 of parallel chat sessions (backend per-session state, screen per-session chats and form, refusal code). 4 Sonnet helpers, 16 main steps, 121k average context; helpers 117k-167k average.
Good: one shared foundation module and a written contract first, so three helpers ran in parallel with no clash; every part reviewed by diff and tests rerun before each commit; no build, as the user asked.
Misses: main chat crossed the cutoff at 12 steps because two review steps printed about 600 and 330 diff lines; every helper passed 100k average context (big files, four to six items each); a running helper could not be messaged because the size guard blocks it.
Next time: see new rules.

## 2027-01-01 — Antigravity — Model-baked GHCR family images & per-GPU image selection

- **Tool:** Antigravity
- **Task:** Model-baked GHCR family images workflow & evidence-based per-GPU image selection
- **Numbers:** Main chat 11 API steps (avg 57.9k, 78% cache), 1 Hydrogen-Low helper 17 API steps (avg 44.6k, 90% cache), 55% batched, 0 foreground waits >60s.
- **Misses:** Ran `verify_built_exe.py` once in main chat to inspect the 1 missing marker (which turned out to be a pre-existing `dist/tier0_rules.md` marker).
- **Strategy for next time:** Have the implementer helper report the exact failing marker line whenever `verify_built_exe.py` exits non-zero, so the main chat never needs to re-run it.

## 2027-01-01 — Claude Code — Parallel sessions: stage 1 gaps, panel look, stage 2 core

Task: parallel sessions, stage 1 gaps, new look for analysis panels, stage 2 core (pod manager per session).
Numbers: main 23+ steps at 118k average, latest over 150k; helpers 21/20/9/15 steps at 129k/130k/92k/139k average. No builds, no harness. 4 commits.
Good: three helpers in parallel from one contract file; tests run side by side; a page check that failed led to a real old bug (escapeHtml did nothing, so HTML in replies ran as page code).
Misses: main chat passed the cutoff; two whole backend diffs plus the full map, contract and panel code were printed in the main chat; all three implementers passed 100k average.
Next time: after writing a stage contract, hand off; review only the risky functions by name.

## 2027-01-01 — Claude Code — Parallel sessions stage 2 part B

Numbers: main 18 steps, 121k average; 6 helpers (4 implementers, 2 investigators), three implementers over 100k average (112k, 124k, 142k); no build, no harness; 10 minutes in total.
Good: one contract file with settled function names let four implementers work at once on separate files; all seven test sets passed together at the end; the next two stages were mapped meanwhile.
Misses: the main chat listed every caller again although the hand-off already held a map (about 40k of context); the eight-file helper and the safe-exit helper ran over the context limit.
Next time: brief helpers straight from the hand-off's map; at most four files per helper.

## 2027-01-01 — Claude Code — Parallel sessions stage 3: queue per session

Parallel sessions stage 3 (queue per session), stage 4 contract written. Not built (user's wish).
Numbers: main 14 steps at 112k avg (over the cutoff after 10); 3 parallel helpers: films/sizing 12 steps/91k, generate step 22/112k, queue 23/147k. No polling, no build, no rework. 10 test files run side by side.
Good: contract file with exact names first; three helpers on separate files needed no follow-up; tests proven able to fail.
Misses: queue helper bloated (one 2,600-line file, 5 items incl. tests and a second file); main chat printed ~500 lines of queue/main code to write the contract although the map already held it.
Next time: for a rewrite of one big module use two helpers in sequence (code, then tests); write the contract from the map and open only the unclear functions.

## 2027-01-01 — Claude Code — Parallel sessions stage 4 part 1

Stage 4 of parallel sessions: backend delete, screen requests, events, tags, queue panel (4 implementers + 1 more for side paths, 1 investigator). No build, no pod.
Numbers: main chat 17 steps, 107k average; helpers 17-23 steps, 103-126k average; 25% of steps batched.
Worked: a contract with exact request places before launch meant three helpers' work fitted together first time; the main chat reviewed only named functions; all 11 offline sets ran at once.
Misses: every code helper passed 100k average although each had under 25 steps (4 items each in app.js / ah_create.js); reading the whole hand-off plus map cost the main chat ~25k at the start.
Next time: 2 items per helper in app.js or ah_create.js.

## 2027-01-01 — Claude Code — Parallel sessions: costs per session, hourly spending limit

Task: parallel sessions, rest of stage 4 (costs per session, page check) and stage 5 backend (hourly spending limit instead of a pod maximum).
Numbers: main 23 steps, avg ~113k (over), helpers: costs 12 steps/102k, investigator 8/84k, spend limit 19/136k (over), page check ~20 steps.
Real misses: the main chat started at ~80k (hand-off + contract + broad greps) and printed a 235-line diff plus the newchat/retro files; one runpod_manager.py helper again over 100k; both helpers stopped once at the 5-hour limit; the Park edit anchor was written before seeing the lines and cost one extra test run.
Good: no build; RunPod limit verified live before the contract; AI text, hazards check, costs and backend ran side by side; every test suite run in parallel; a review caught a possible double count.
Next time: see the exact lines before writing an edit script, and review a backend diff function by function.

## 2027-01-01 — Claude Code — Parallel sessions: Stop fixes, delete question, menu backend

- Numbers: main chat ~23 steps, avg ~110k context; 5 helpers, 11-21 steps, avg 89-128k. No builds, no harness.
- Done: Stop during launch/wake/race spares, delete question, per-session stop controls, menu backend, Gallery view of one session.
- Good: five helpers worked at once on separate files from one contract; every diff's risky hunks reviewed before commit.
- Miss: main chat started at ~60k and passed the cutoff at step 16; the first look printed whole menu code and the session store.
- Miss: the 5-item stop-fix helper averaged 128k on one large file.
- Miss: a repo-wide grep walked node_modules and dist and ran slowly; a Windows TEMP path inside xargs sh -c broke, so one batch of checks did not run and was repeated.
- Next time: search only backend/ frontend/ scripts/; use the /c/... scratch path for check output.

## 2027-01-01 — Claude Code — Three-dots session menu, pod gaps, feature review

Three-dots session menu (both halves), pod gaps, review of the feature. Main 25 steps at 116k average; helpers 36 steps/156k, 21/135k, 16/~100k.
Good: two helpers ran beside each other; main reviewed while part 2 was written; an own undefined-name scan found a crash in the single Antigravity picture route that no test covered.
Misses: main chat passed the cutoff before the build; menu helper part 1 carried a 60-check page test as well as the code; the feature-wide review printed whole classes.
Next time: page tests for a large menu go to their own helper; the whole-feature review starts in a fresh chat.

## 2027-01-01 — Claude Code — Parallel sessions review, part 2

Task: personal review of parallel sessions (menu part 2, app.js, agent loop, assistant, films, estimates, pod logs, providers) and fixes.
Numbers: 12 main steps, 92% batched, 137k average context (1.65M sent), 0 helpers, 0 builds, one 3m 7s foreground wait for the page checks.
Misses: average context over the 100k limit, because five ~30k-character diff prints came in two steps; the review stopped before runpod_manager.py and the gallery.
Found: a plan for a background session replaced the open session's last plan; Save chat and two exports used a download the app window may not have; a struct relied on another module importing ctypes.wintypes.
Next time: review at most two large files per chat, and start the page checks in the background while reading on.

## 2027-01-01 — Claude Code — Parallel sessions: last review, rebuild and bundle check

Finished the personal review of parallel sessions, fixed 2 money gaps in pod waking/racing plus a serverless stop clash, one rebuild, checked the built app against the source.
Numbers: main chat 26 steps at 183k average (user lifted the cutoff mid-chat); helper 18 steps at 71k; one build.
Good: all offline and page checks run side by side; every bundled module and screen file compared with the source after the build.
Misses: main chat far over the size limit (about 90k of diffs were read in 5 steps); the build stopped on an outdated marker (repeat of rule 71) because only data-file markers were checked before it, not code markers.
Next time: run every code marker against the compiled source before a build, and check what the user sees when the helper launches the app.

## 2027-01-01 — Antigravity — Remove model-baked GHCR images and optimize lean comfy-base

- **Task:** Optimize and test model-baked GHCR images, then pivot to lean `comfy-base:latest` with RunPod layer cache reuse.
- **Numbers:** Main 32 steps (avg 65k, 85% cache hit); 1 Hydrogen (Low) helper 11 steps (avg 43k, 86% cache hit); 0 foreground waits >60s; 1 background exe rebuild in helper.
- **Misses:** Asked the user to trigger GitHub Actions manually before automating it via the GitHub API; initially added `force-compression=true` to `build-image.yml` before catching that it changes `runpod/pytorch` layer digests and breaks RunPod host cache reuse.
- **Strategy for next time:** Always trigger and monitor GitHub Actions workflows via the GitHub API directly in a background script, and avoid `force-compression=true` on images built `FROM runpod/pytorch` so host layer caches stay valid.

## 2027-01-01 — Antigravity — Pod boot speed-ups (uv, hf_transfer, aria2c 16x, HF mirrors) + weekly audit check

- Tool: Antigravity
- Task: Speed up pod boot & model downloads (uv pip install, hf_transfer, aria2c 16x, HF mirror preference) + add incomplete/unverified work check to weekly usage audit hook
- Numbers: 12 main steps (avg 62.7k, 80% cache), 1 Hydrogen Low helper (10 steps, avg 42.4k, 86% cache), 6m 17s, 0 polling, 0 foreground waits >60s, 1 background build.
- Misses: None major. Minor: `.agents/hooks/weekly_usage_audit.js` was edited while waiting for the helper and committed only after the stop guard reminded us.
- Strategy for next time: Commit small main-chat hook/rule edits immediately after editing instead of waiting for the helper to finish.

## 2027-01-01 — Claude Code — Session lag and tidy-up, part 1

Task: session lag, wrong-session pod card, plan card model list, looks (part 1, not built). Main 17 steps at 108k average, 3 implementers (107-122k) and 1 investigator (69k), 21 minutes, all four in parallel on separate files.
Good: contract file first, no file shared between helpers, each item committed after it finished, the "missing reply" disproved before anyone fixed it.
Misses: a diff of two test files with different line endings printed both whole files; three helpers passed 100k average; one helper briefly removed a block of ah_create.js with a wrong anchor; the screen part was committed without a main review because of the cutoff.
Next time: compare files with line endings ignored and a line cap; keep a whole-module rewrite and its tests in separate helpers.

## 2027-01-01 — Antigravity — Fix RACE SWAP billed-time reset and stuck pod card header

- Tool: Antigravity
- Task: Fix RACE SWAP billed-time reset and stuck pod card header (follow-up in same chat)
- Numbers: 2 Hydrogen Low helpers total (~10 steps each, <50k avg), 0 polling, 0 foreground waits >60s, clean 2-file fix + rebuild.
- Misses: None.
- Strategy for next time: Keep delegating targeted 1-2 file fixes + rebuilds to fresh Hydrogen Low helpers with exact line ranges.

## 2027-01-01 — Claude Code — Session lag and tidy-up, part 2

- Numbers: main 18 steps, average context ~120k (over the 100k limit); one page-check helper, ~96k average at 16 steps. 2 code commits, no build by this chat (Antigravity built at 17:46 with these fixes inside).
- Done: review of f065647 (no faults found), menu opens right, Current job wording, cheaper session list redraw, verifier markers, session move compared with its backup (150 of 150).
- Misses: the main chat printed the whole review diff, long function listings and the verifier's marker list, so it passed the cutoff by step 10. The "Current job" fix left a blank 64 px band because the preview box takes space with no picture; it shipped in Antigravity's build. The session backup was first made of sessions.json, which was already frozen, because another tool had built and moved the sessions before this chat noticed.
- Next time: check the exe time and dist/_internal first when others also build; look at a changed card in a page before committing it; run independent slow checks side by side.

## 2027-01-01 — Antigravity — Overlap hf_transfer install + multi-session pod card refresh

- Tool: Antigravity
- Task: Overlap hf_transfer install with apt tools + fix multi-session pod card refresh
- Numbers: 3 Hydrogen Low helpers total (all <=12 steps, <50k avg), 0 polling, 0 foreground waits >60s, clean 2-file fix + rebuild.
- Misses: None.
- Strategy for next time: Continue keeping each follow-up fix brief targeted to 1-2 files with exact line ranges.

## 2027-01-01 — Claude Code — Session tags, parked pill, pod card ready check

- Task: new-results / parked tags, parked pods pill in Outputs, pod card ready check, log review of parallel sessions.
- Numbers: main ~18 steps, ~140k average context; 1 investigator (9 steps, 78k). No build. Page tests and 133 offline pod checks passed.
- Miss: committed a prepared copy of two files while another session had just committed the same files; the commit undid four of its lines. Noticed from the small diffstat, restored within minutes.
- Miss: first read steps printed whole functions, CSS blocks and hand-off scripts (main chat over the cutoff after 8 steps).
- Good: the mock page test exposed the other session's line that made a booting pod look ready.
- Next time: check HEAD right before an index-only commit; split reading of ah_create.js areas.

## 2027-01-01 — Antigravity — Blackwell GPU boot speed-ups (CUDA 13 base image + uv --no-compile)

- **Task:** Blackwell GPU boot speed-ups (official CUDA 13 / PyTorch 2.9 base image + `uv --no-compile` / reuse in `torch_install`), exe rebuild, commit, push.
- **Numbers:** 4m 39s total. Main chat: 10 API steps, avg 53k/step (86% cache). Helper (`Gemini Hydrogen Low`): 11 API steps, avg 42k/step (86% cache). 1 background build, 0 foreground waits >60s, 0 polling, 0 protected files touched.
- **What went well:** Hand-off deleted immediately, Docker Hub tag verified live (`runpod/pytorch:3.1.1-cu1300-torch290-ubuntu2404`), implementation + rebuild + commit/push cleanly delegated in one shot to a Hydrogen Low helper.
- **Misses:** First Docker Hub query hit SSL cert error due to system clock (2027-01-01) and needed a second call with unverified SSL context.
- **Next time:** Keep the same tight main-chat + Hydrogen Low helper split; no new rule needed.

## 2027-01-01 — Claude Code — Swapped-out pods park; log-finding fixes

Numbers: main 20 steps, 133k average context, over the cutoff by step 12; page helper 15 steps, 101k average; 2 commits; build in a helper.
Good: one batch of reads found the whole swap path; a new offline test (24 checks) runs swap, park, delete and false-failure cases; both existing-test failures were traced to test fakes, not the app.
Misses: several overlapping code prints of runpod_manager.py filled the chat early; an edit script matched the wrong "reset" function and cost a re-run; another session committed the pod changes under its own message while they were still untested.
Next time: give the pod-file part its own chat, and cap code prints to the named functions.

## 2027-01-01 — Antigravity — Fix Blackwell PERSIST_MODE cu13 venv skip + in-chat weekly audit

- **Task:** Fix Blackwell `PERSIST_MODE=1` cu13 venv rebuild bug + simplify `weekly_usage_audit.js` to trigger in chat instead of HTTP sidebar creation.
- **Numbers:** 19 main API steps total across chat (avg 66k/step, 86% cache); 3 Hydrogen Low helpers (11 / 8 / 10 steps, avg 40–75k/step). 0 foreground waits >60s, 0 polling, 0 protected files touched.
- **What went well:** Investigator helper pinpointed both the 114 s image-pull wait and the `PERSIST_MODE=1` cu13 venv bug in 8 steps; Hydrogen Low implementer fixed both files, rebuilt (`RESULT: ALL MARKERS IN BUNDLE`), committed (`f9cfd86`), and pushed in 10 steps.
- **Misses:** First Blackwell boot fix missed the `PERSIST_MODE=1` (`USE_VENV=1`) branch in `backend/runpod_manager.py`, requiring a second fix + rebuild.
- **Next time:** When adding a skip-check to a bootstrap branch in `runpod_manager.py`, check BOTH `PERSIST_MODE=1` and `PERSIST_MODE=0` paths in the first pass.

## 2027-01-01 — Antigravity — Parked-venv uv, skip VideoHelperSuite on image pods, container pull indicator

- **Task:** Parked-venv `uv` speed-up, skip `ComfyUI-VideoHelperSuite` on image-only pods, and show container image pull status in UI (`ah_create.js`).
- **Numbers:** 30 main API steps total across chat (avg 79k/step, 91% cache); 5 Hydrogen Low helpers (11 / 8 / 10 / 5 / 11 steps, avg 37–75k/step). 0 foreground waits >60s, 0 polling, 0 protected files touched.
- **What went well:** Every helper stayed tiny (5–11 steps, <=75k avg), all 3 builds ran in the background via helpers, and all 3 fixes landed cleanly (`9f81a4d`).
- **Misses:** Main chat had 1 run of 3 single look-only steps when locating `VideoHelperSuite` and `Machine is running`; could have batched those two greps into one command.
- **Next time:** Batch independent greps across backend and frontend in a single command.

## 2027-01-01 — Claude Code — Server freezes that slowed session switches

- Task: find and fix server freezes that delay session switches. Causes: a new TLS setup per httpx client (~200 ms each, 10 at once = 2.7 s), a blocking node-pack list download (7.9 s), and the usage display re-reading a 9 MB ledger every few seconds.
- Numbers: main ~14 steps at 110k average context; 1 implementer (18 steps, 108k average). Plan before edits, one helper build planned.
- Misses: two look-ups printed too much (session code, start-up log); helper passed 100k average; the ledger freeze was found only after the first commit, so a second rebuild is needed.
- Next time: for a freeze, scan async endpoints for file reads and polling as well as network calls before planning.

## 2027-01-01 — Claude Code — Leftover server pauses

- Task: check server freezes after 25ba31f; fix two leftover pauses (ae19ae1). Main chat only, no helper, about 92k average context (long hand-off and rules load).
- Good: live pod seen, so no rebuild; the failed pod swap test was traced before committing.
- Miss: tests first ran one after another; the swap test was compared on four old commits before its imports were timed. The cause was a 6 s first load of backend.main inside a case with a 1.5 s limit.
- Next time: time a test's slow imports first when it fails the same way on old code.

## 2027-01-01 — Antigravity — UI design skills, DESIGN.md, and prototype-first rules

- Tool: Antigravity (Gemini Neon Low)
- Task: Set up UI design skills (frontend-design, ui-ux-pro-max), DESIGN.md contract, and mandatory interactive prototype-first workflow rules.
- Numbers: 5 main steps, 80% batched, 0 subagents, avg 51,657 tokens/step (76% cache hit), 1m 27s.
- What went well: Batched initial reads + web research + CLI check in turn 1; installed both skills in parallel with reading existing rules/tokens in turn 2; wrote DESIGN.md and updated all 3 rule files in parallel in turn 4.
- Misses: None — clean, fast, zero protected files touched, no unnecessary rebuild.
- Strategy for next time: Keep batching independent installs, reads, and rule edits into single turns.

## 2027-01-01 — Antigravity — Fix uv binary invocation in bootstrap and allow unselecting GPU back to Auto

- **Task:** Fix `uv` binary invocation in `backend/runpod_manager.py` (both parked-venv and non-persist branches) and allow unselecting GPU back to Auto in `frontend/app.js`.
- **Numbers:** 39 main API steps total across chat (avg 88k/step, 90% cache); 7 Hydrogen Low helpers (5–11 steps each; 1 investigator `e1ec67da` averaged 129k in 6 steps from reading boot logs, implementer `30838a8b` took 11 steps at avg 33k). 0 foreground waits >60s, 0 polling, 0 protected files touched.
- **What went well:** Clean 2-file fix (`0520a99`), background build passed (`RESULT: ALL MARKERS IN BUNDLE`), app left running.
- **Misses:** Investigator `e1ec67da` averaged 129k in 6 steps (likely printed a large log slice before filtering).
- **Next time:** Remind investigators to cap `Select-String` / log outputs strictly to <=80 lines per command.

## 2027-01-01 — Antigravity — Boot speed-ups (system Python uv), custom-node rc fix, and always-save pod logs

- Task: Verify 0520a99 boot speed-ups & L4 failure, then implement system-Python uv fix, custom-node exit-code fix, and pre-terminate pod-log flushing across all termination paths + rebuild.
- Numbers: 12m 45s | Main 18 API steps (avg 55k/step, 86% cache hit) | 3 Gemini Hydrogen (Low) helpers: 9 steps (44k avg), 8 steps (42k avg), 16 steps (48k avg) | 1 background build (2m8s, ALL MARKERS IN BUNDLE) | 0 polling, 0 foreground waits >60s.
- What went well: Clean delegation to 3 lean helpers (all <50k avg), pre_build_check.py caught 2 parked pods before rebuild, single background build after user closed app, explicit git staging.
- Misses: 3 single-command dashboard.log checks in main chat (date-format mismatch on first grep) that could have been asked of the first investigator helper or batched into one command.
- Strategy for next time: Include exact pod-creation/termination lines in the investigator brief so the main chat needs 0 follow-up log greps.

## 2027-01-01 — Antigravity — Audit Claude UI work and implement reliability batch

Task: Audit Claude Code's 2026-12-31/2027-01-01 UI work, implement reliability & smoothness batch (live guidelines sync, global JS error catcher, background thread-safe saves for model_tracking and gpu_stats), rebuild exe, and audit overall UI/UX against DESIGN.md.
Numbers: Main chat 13 API steps (avg 58k, 83% batched, 89% cache hit); 5 Gemini Hydrogen (Low) helpers (3-11 steps each, 27-38k avg); 1 background build in implementer helper; 0 foreground waits >60s.
Misses: Subagent 693c5059 ran 5 single look-only steps in a row; verify_built_exe.py still has 4 old dist/assistant_guidelines.md markers left from commit a4b46eb.
Next time: Remind every investigator brief to batch git + file checks in 1-2 turns, and check verify_built_exe.py markers whenever syncing a live dist/ text file.

## 2027-01-01 — Antigravity — Fix RACE SWAP pod_ready card, park-pod log flush, and empty NODE_PIDS wait

- Task: Follow-up pass — diagnose RTX A5000 stuck on "Launching ComfyUI" after RACE SWAP, missing bootstrap.log on parked pods, and false NODE_FAIL warning; implement all 3 fixes and rebuild exe.
- Numbers: 1h 7m total (2 fix batches) | Main 31 API steps (avg 65k/step, 91% cache hit) | 5 Gemini Hydrogen (Low) helpers: 8-16 steps each (avg 42k-53k/step) | 2 background builds (1 per batch, 0 main-model builds) | 0 polling, 0 foreground waits >60s.
- What went well: Every helper stayed under 16 steps and 54k avg context; pre_build_check.py safely paused both builds while parked pods were active; all Python/JS bundle markers passed.
- Misses: Unrelated live dist/assistant_guidelines.md had 4 missing verify_built_exe.py markers (not touched by this chat).
- Strategy for next time: Continue keeping helpers lean (<20 steps, <55k avg) with exact line-range briefs.

## 2027-01-01 — Antigravity — Fast rebuilds, build/startup timing logs, and Explore mode Option A

- Tool: Antigravity (Gemini Neon Low + 2 Gemini Hydrogen Low helpers)
- Task: Revert noarchive=True for fast rebuilds, add rebuild + app startup timing logs, fix explore_new_gpus load_stats crash and race only least-used GPU tier first (Option A)
- Numbers: 10m 22s total; main 25 API steps (avg 75k, 91% cache); helper 1 (10 steps, avg 39k), helper 2 (12 steps, avg 29k); 1 background build (2m 1s, down from 6m 4s); 0 polling loops; 0 foreground waits >60s.
- Misses: 1) Two PowerShell quoting retries when checking/terminating RunPod pods inline before using a scratch Python script; 2) 3 sequential log-filter commands when diagnosing the crashed race.
- Strategy for next time: Use a scratch `.py` file immediately for any GraphQL/JSON Python call on PowerShell 5.1; filter `uvicorn.access` and `[Server]` noise on the first log grep.

## 2027-01-01 — Antigravity — Fix splash CORS redirect in desktop_app.py

- **Task:** Fix parallel-startup splash screen stuck on "Starting..." in `desktop_app.py` (WebView2 CORS blocked JS `fetch()`), verify 0-second direct launcher startup (`3.81s` total), and provide 1-step manual test for Explore mode Option A.
- **Numbers:** 10 main API steps, 0 helpers, avg 48k prompt/step (77% cache hit), 38% batched, 0 foreground waits >60s.
- **What went well:** Batched hand-off read + `LEARNINGS.md` + `desktop_app.py` + RunPod pod check in turn 1; clean 1-file fix with lock-guarded navigation; verified live `3.81s` startup with `dist\` data loaded.
- **Misses:** One PowerShell `Where-Object { $_.CommandLine -like '*desktop_app.py*' }` accidentally matched its own command line; a short Python poll script in `run_command` was flagged as main-chat polling.
- **Next time:** Always filter by process name (`$_.Name -like 'python*'`) when stopping Python processes, and avoid inline sleep loops in main-chat verification commands.

## 2027-01-01 — Antigravity — Fix RACE SWAP pod status & Retry button on boot failure

- **Task:** Investigated 22:15–22:28 live run (launch speed, L40S Civitai throttle, Explore mode stats, RACE SWAP UI bug, Retry button bug), added permanent `launch_dashboard.vbs` rule, and fixed both UI bugs (`dbcc8e5`).
- **Numbers:** Main 27 API steps (avg 62k, 85% cache hit); 2 Gemini Hydrogen (Low) helpers (6 steps / 51k avg; 10 steps / 38k avg); 48% batched overall.
- **What went well:** Delegated full log/code investigation and multi-file bug fix + relaunch to tiny Hydrogen (Low) helpers; both finished in 6–10 steps with exact evidence and clean diffs.
- **Misses:** Helper `538da233` included a brief wait after relaunching; earlier in the chat, `python.exe` was used once before the permanent `launch_dashboard.vbs` rule was added.
- **Next time:** Always launch via `scripts\launch_dashboard.vbs` from the first attempt (now codified in `.agents/rules/active-preferences.md`).

## 2027-01-02 — Antigravity — LoRA training fixes, Nano Banana stale-draft fix, and Character card prototype

- Tool: Antigravity (Gemini Neon Low main + 9 Gemini Hydrogen Low helpers)
- Task: LoRA training audit, backend/AI-guide fixes, Nano Banana stale-draft fix, GEMINI.md source-launch update, and Character card prototype v2
- Numbers: Main 42 API steps (avg 75k, 92% cache); 9 helpers all 4-19 steps (avg 26k-44k); 0 foreground waits >60s; 0 polling/timers.
- Misses: Ran an unnecessary exe rebuild before updating GEMINI.md §6 to reflect source-run via launch_dashboard.vbs; main chat had one 3-step run of single look-only calls.
- Strategy: GEMINI.md §6 is now updated to skip exe rebuilds by default; keep batching look-ups and hand off at the 40-step cutoff.

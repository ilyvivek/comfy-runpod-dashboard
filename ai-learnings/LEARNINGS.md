# LEARNINGS.md — how Claude Code and Antigravity save usage limits on this app

Shared by **Claude Code** and **Antigravity**; every chat in either tool follows it.
Kilo Code does NOT use it (Kilo pays per token through an API and has its own
`AGENTS.md` + `LESSONS.md`, which stay untouched). Keep this file at or under 300 lines: it is
read in every chat. History and evidence go in `ai-learnings/LOG.md` (read on demand only).

Words used below:
- **Main model** = the smart, expensive seat that plans, diagnoses and reviews:
  Claude Opus (Claude Code) / Gemini Neon (Antigravity). Its model and thinking level are
  NEVER switched by the user mid-chat.
- **Helper** = a subagent on a cheaper model and/or lower thinking level that does legwork:
  Sonnet (Claude Code) / Gemini Hydrogen (Low) by default in Antigravity (`Medium` only for
  tricky multi-file code logic).
- **Context** = the whole conversation so far. EVERY step re-sends all of it, so a long chat
  makes every later step cost more. This is the #1 limit burner (LOG.md 2026-12-19).

## 1. Who does what

| Job | Who |
|---|---|
| Understand the request, decide, plan, diagnose causes, talk to the user | Main model |
| Targeted lookups (1–5 known files, one grep) | Main model (a helper's cold start costs more) |
| Broad searches, log digging, "find where X happens" across many files | Investigator helper |
| Implementing an approved plan (more than ~2 small edits in one file), building the exe | Implementer helper |
| Writing harness cases, running AND watching the harness, reading results + screenshots | Harness-runner helper |
| Reviewing helpers' work, final verdict, closing message | Main model |

**Any job that a cheaper model or a lower thinking level can do just as well goes to a
helper** — the user never has to switch the main chat's model or thinking level.

## 2. Main-model rules (the expensive seat)

1. **The main model never babysits.** No watching a running harness, build or race, no
   polling logs. A helper runs it, watches it live, stops it at the first sign of trouble,
   and returns ONE short report.
2. **Ask helpers for conclusions, not dumps.** Reports are capped (~40 lines): verdict,
   evidence (file:line or one log line each), what changed, what is uncertain.
3. **Review by diff, not by re-reading.** `git show --stat` plus the hunks that matter
   (guards, conditions, loops, build markers). Don't re-read files a helper already edited.
4. **Briefs are complete and one-shot:** the approved plan item by item, exact
   files/functions, known facts with file:line, what must NOT change, rebuild yes/no, commit
   message, report format. A vague brief = a second helper run.
5. **Cap helper lifespans (hard rule):** continue a helper for follow-up work on the same topic
   ONLY while it is under **~35 steps and ~100k avg context**. Past that, start a fresh helper
   with a short hand-off summary — a 150–230 step helper at 200k context burns more quota than
   the main model.
6. **One question round.** Gather everything, then ask all the user's decisions in ONE message.
7. **Short messages.** Plain English, no essays. Output words are the most expensive words.

## 3. Chat length rules

1. **One task (or one mods/reports batch) per chat.** After a task is closed, the next
   unrelated task goes in a NEW chat (`/newchat`).
2. **Start a fresh chat early:** 30-step / ~85k avg context heads-up; **hard cutoff at 40
   main-model steps or ~100k avg context** (wait for the current reply/helper to finish, then
   automatically create the new chat with a full hand-off). Also start fresh after the first
   summarize-and-continue, or when moving to an unrelated area. The hand-off carries what
   matters.
3. **Don't drag big outputs into the chat:** no whole logs, JSON files, big diffs or long
   command output. Grep with a pattern, take the tail, count, or let a helper summarise.
4. **Images are costly in the main chat.** Helpers judge screenshots; the main model opens
   only the ones a helper flags as needing a decision.
5. **Don't leave a chat idle for hours and resume it** — after ~1 hour idle the next step
   re-loads the whole conversation at full price. Start a new chat instead.
6. **One tool per task.** Don't have Claude re-check work Antigravity already tested (or the
   reverse) unless the user asks. Use the two subscriptions on DIFFERENT tasks in parallel.

## 4. Grouping and batching (adapted from Kilo's cost mandate)

1. **Batch every independent read/search into ONE step** — never one call per fact.
2. **Read a whole function in ONE read** — never a series of tiny slices of the same file.
3. **Don't re-read what you already saw this chat**; re-search with a grep if unsure.
4. **All edits to a file in one pass**; independent files edited in the same step.
5. **All verification greps in one step** after an edit batch, confirming every block landed.
6. **Long things run in the background — NO timer-polling loops:** start builds/harness/big
   scripts in the background and wait for the completion notification. Never poll with shell
   `sleep` OR repeated `schedule` timers (max 2 wide check-ins on a long paid pod run).
   Investigators filter logs with one search command first — never page through raw log files.
7. **Build ONCE per fix batch, after the last edit** (`git diff --stat` first).
8. **Never start the harness while a build is still running** — the build must pass first.

## 5. Harness and test runs — the fix-until-clean loop

1. Only when the user asks; the request is the approval (paid cases included). The main model
   picks the checks that prove the changes, then briefs the harness-runner helper completely.
2. The helper writes/runs/watches the cases, reads the log, AI confusions and EVERY screenshot,
   reports every issue with evidence, fixes harness bugs itself; app issues go to the main model.
3. Main model diagnoses app issues → implementer fixes (one rebuild) → same runner re-runs.
4. **Repeat until completely clean** — zero failures, anomalies or screenshot problems, related
   or not (user mandate). Stop only for a user-owned threshold, money, hiding a model or an
   unsettled product choice. An issue that survives two fix rounds gets a fresh diagnosis.
5. **App AI during a harness run (user mandates 2026-12-20):** chat cases use the cheapest config
   of the OTHER subscription than the coder (Claude Code → "Gemini 4 Hydrogen"; Antigravity →
   "Claude Haiku"); the coder's own cheapest only if that one hit its limit. A refusal over sexual
   content → retry the same config in a NEW session; 3 refusals in a row (first try + 2 retries, user decision 2026-12-22) → next higher model
   (other subscription first, then the coder's: Hydrogen → Carbon → Haiku → Sonnet), same rule;
   OpenRouter only after all refuse. Test prompts are ALWAYS explicit, except video cases, which use plain prompts (user decision 2026-12-25). Teardown restores the config.
   **Exception (user decision 2026-12-22, updated):** Hydrogen and Haiku refuse explicit prompts, so
   explicit generation cases start at "Claude Sonnet" (Claude Code) / "Gemini Neon" (Antigravity);
   skip configs that do not exist.

## 6. End-of-task retrospective — AUTOMATIC (every task that changed a file)

1. Run the scorecard + rolling budget check: `node .claude/tools/retro_scorecard.js` or
   `node .agents/tools/retro_scorecard.js` (plus `--window 24h` and `node ai-learnings/record.js --budget`).
2. Judge: main vs helper steps and avg context, bloated helpers (>40 steps or >100k avg),
   timer-polling (>3 `schedule` calls), main-model jobs a helper should have done, anything
   redone, the slowest step, plan-before-edit, batching.
3. Write "How this chat went" (5–8 plain lines) in the closing message.
4. **Record it automatically, no approval needed:** write the entry (tool, task, numbers,
   misses, strategy for next time) and any new rules to temp files, then ONE command:
   `node ai-learnings/record.js --tool <claude|antigravity> --title "<task>" --entry <file> [--rules <file>]`.
   **Repeat-miss promotion rule:** if a miss appears 2+ times in recent retros (flagged by
   `record.js`), you MUST add a concrete 1-line rule to §8 in the same step. Tell the user in
   one line which rules were added.
5. If it reports OVER CAP (>300 lines), merge or drop the weakest rules in this file now.
6. Commit `ai-learnings/` with the task's other files (only your own LOG entry — `git diff`
   first; another session may be writing too).

## 7. Working with the other tools

- `ai-learnings/` is the ONLY shared rules place. Each tool otherwise edits only its own
  rulebook (`CLAUDE.md` + `.claude/` / `GEMINI.md` + `.agents/`); Kilo files stay off-limits.
- Kilo's `LESSONS.md` (TOP TRAPS, KNOWN PROJECT FACTS) stays a read-only reference for app
  facts; Kilo's cost-ledger and cheapest-model rules do not apply here.

## 8. Rules learned from retrospectives (newest last)
1. Before writing a temp file to the scratch folder, recreate it first (mkdir -p) - it can vanish mid-chat. (Claude Code, 2026-12-19)
2. Rule-file and policy wording that needs the main model's judgment stays with the main model; hand the code/tool parts of the same task to a helper running in parallel. (Claude Code, 2026-12-19)
3. Before trusting a new or changed measuring tool, run it on a chat whose answer is already known and confirm its flags are real. (Claude Code, 2026-12-19)
4. Before a paid harness case whose boot set is over ~30 GB (e.g. MiniMax H3), estimate download time against the user's 180 s boot-failure threshold and, if it may not fit, ask about a one-off CRD_TEST_ALLOW_SLOW_BOOT exception in the same question round as the run approval. (Claude Code, 2026-12-20)
5. Before changing the app AI's plan rules, read the WHOLE logged plan plus the related route text (e.g. the opening-still route) and state what each step is for; never ban a step whose purpose you have not checked. (Claude Code, 2026-12-20)
6. Every brief that edits the app AI's instruction files (tier0_rules.md, assistant_knowledge.md, prompt_template.md, guidelines) names BOTH the backend template and the live dist copy; verify both with a diff afterwards. (Claude Code, 2026-12-20)
7. Never poll a background harness or build with repeated `schedule` timers; wait for the completion notification (max 2 wide check-ins on a long paid run). (Antigravity, 2026-12-21)
8. Start a fresh helper once an active helper passes ~35 steps or ~100k avg context; continuing a 150–230 step helper burns more quota than the main model. (Antigravity, 2026-12-21)
9. Default Antigravity helpers (investigator, harness-runner, routine implementer) to `Gemini Hydrogen (Low)`; use `Gemini Hydrogen (Medium)` only for tricky multi-file logic. (Antigravity, 2026-12-21)
10. Investigators filter `dist\dashboard.log` and pod logs with one search command (`Select-String`/regex) before reading; never page through raw logs with dozens of `read_file` calls. (Antigravity, 2026-12-21)
11. When the chat-size warning hook fires, finish the current task and recommend New Chat; never continue a chat or helper past its limit to save a hand-off. (Claude Code, 2026-12-21)
12. When mirroring a rule or tool change made by the other coding tool, read that tool's whole commit diff before planning, so no part is missed. (Claude Code, 2026-12-21)
13. Before sending any look-up (read, search, grep, log check), list every other look-up the next decision needs and send them all in the same step; a run of single look-ups is the most repeated miss (7x). (Claude Code, 2026-12-21)
14. The main model never starts or re-runs a build; every build (including a fix-up rebuild) goes to the implementer helper, once per fix batch after the last edit (repeated miss 4x). (Claude Code, 2026-12-21)
15. Split an implementer brief that mixes many AI-instruction edits with new app code into two parallel helpers (text / code+build) so neither passes ~40 steps or ~100k average context. (Claude Code, 2026-12-21)
16. - Split a code brief with 3 or more unrelated items (e.g. backend pods + frontend UI) into separate parallel implementer helpers so none passes ~40 steps. (Claude Code, 2026-12-21) (Claude Code, 2026-12-21)
17. - Every implementer brief touching pod lifecycle says: never invent a new time limit or rule that can terminate a pod; stop and report instead. Parallel frontend/backend briefs fix the exact endpoint paths and field names up front. (Claude Code, 2026-12-21) (Claude Code, 2026-12-21)
18. - Filter known log noise (uvicorn, PodGPU, TimeLock, NodeReg) in the FIRST dashboard.log search, never a second pass. (Claude Code, 2026-12-22) (Claude Code, 2026-12-22)
19. - When the user adds new asks mid-chat after the main avg context nears ~90k, finish the current batch and move the new asks into the New Chat hand-off instead of absorbing them (repeat miss 4x). (Claude Code, 2026-12-22) (Claude Code, 2026-12-22)
20. - Before proposing a speed/quality technique in a plan, verify the model's nodes actually support it (e.g. an fps input) and that the named tool has a verified ComfyUI pack. (Claude Code, 2026-12-22) (Claude Code, 2026-12-22)
21. Any implementer brief with 5+ items or AI-instruction text plus code is split into two parallel helpers up front, so neither nears ~100k average context. (Claude Code, 2026-12-22)
22. Every implementer brief names the feature's must-keep goal (e.g. "Wan LoRAs must apply") so a helper never drops it as a simplification; and a brief that needs live pack/source research first gets a short research helper before the code helper. (Claude Code, 2026-12-22) (Claude Code, 2026-12-22)
23. - A brief that adds a new model's graph AND its boot-set/install plumbing goes to two helpers (graph / plumbing) so neither passes ~40 turns or ~100k avg context. (Claude Code, 2026-12-22) (Claude Code, 2026-12-22)
24. Before launching an implementer, count its items x files touched; if it looks like more than ~25 turns, split the brief before launch, never after it bloats (repeat miss 6x: long helper / high context). (Claude Code, 2026-12-22)
25. - A text helper writing AI rules for a new model runs AFTER (or is given the output of) the code helper, so the rule lists every file/param the code requires. (Claude Code, 2026-12-22) (Claude Code, 2026-12-22)
26. A code brief that touches video graph builders AND adds a UI setting goes to two helpers (graph / setting+UI) so neither nears ~100k average context. (Claude Code, 2026-12-22)
27. - After any edit to dist\Reports_to_make.md (by you or a helper), parse it with backend.reports_store and confirm the report count did not drop and no "â€" appears; helpers edit dist text only with UTF-8-safe tools. (Claude Code, 2026-12-22)
28. - A backend implementer brief that bundles a new data store + API + action changes with unrelated small fixes (UI id field, investigations) is split: small fixes go to a separate helper. (Claude Code, 2026-12-22) (Claude Code, 2026-12-22)
29. - Every harness-runner brief says "no sleep/wait/check loops: watch events.jsonl ATTENTION via ONE stall watcher" and starts from a template with priority order, screenshots+frames, and real-user prompts copied from past history (repeat miss: runner polling 3x). (Claude Code, 2026-12-22)
- A fix-until-clean harness loop hands off to a new chat at ~40 main turns (after the current runner reports); the loop continues there, never in a 50+ turn chat (repeat miss 7x). (Claude Code, 2026-12-22)
30. - Every helper brief and every main-model shell call uses the Bash tool, never PowerShell (user mandate 2026-12-22). (Claude Code, 2026-12-22)
31. - Before briefing a speed change (fps, steps, canvas), confirm the model's nodes expose that input with one grep; if not, ask the user before briefing (repeat miss: rule 20). (Claude Code, 2026-12-22)
32. - Before any paid harness run, confirm offline that each case's prompt drives the intended model/path (named model, expected plan type); a case that doesn't name its target model is a bug. (Claude Code, 2026-12-22) (Claude Code, 2026-12-22)
33. - Every harness-runner brief names .claude/tools/stall_watch.js as the ONLY way to wait, and forbids grep/sleep checks on the console file (repeat miss: runner polling 20x). (Claude Code, 2026-12-22)
34. - Build-then-test of a paid run longer than ~20 min is split: implementer builds, a fresh harness-runner only runs+analyses, so neither passes 40 turns. (Claude Code, 2026-12-22) (Claude Code, 2026-12-22)
35. - Before diagnosing a quality regression between old and new outputs, check both files' resolution/fps/frames and the git log of render-default changes between their dates, in the first lookup step. (Claude Code, 2026-12-22) (Claude Code, 2026-12-22)
36. - A paid harness run that also needs data repair or case edits gets a separate short setup helper first; the run+analyse runner only runs and reports. (Claude Code, 2026-12-22) (Claude Code, 2026-12-22)
37. - A paid harness run expected to exceed ~45 min is split into two runners: one launches and stops at film done, a fresh one analyses; the brief caps each at 35 turns. (Claude Code, 2026-12-23) (Claude Code, 2026-12-23)
38. - Any brief that edits AI instruction wording also greps scripts/verify_built_exe.py for the old text and updates those markers in the same commit. (Claude Code, 2026-12-23) (Claude Code, 2026-12-23)
39. - On resuming after any crash, idle gap or "I'm back", the FIRST action is a live RunPod pod check (account API), before any other reply; terminate own test pods if no run is live. (Claude Code, 2026-12-23) (Claude Code, 2026-12-23)
40. - Before any paid long-form harness run, estimate total render time (shots x per-shot time) against the case's wait cap offline; if it does not fit, ask the user before launching. (Claude Code, 2026-12-23) (Claude Code, 2026-12-23)
41. Before any paid test of a feature, re-read the feature's stated goal (e.g. long-form = speed/cost) and confirm every fix serving that goal is implemented first; never spend money testing a path that will be changed. (Claude Code, 2026-12-23)
42. To stop a paid harness run: TaskStop the runner and delete its pods directly (GraphQL) at once; never rely on a queued SendMessage. (Claude Code, 2026-12-23)
43. When the user says to ignore an item, drop it from every later plan and message. (Claude Code, 2026-12-23)
44. Every helper brief says: batch all independent reads/greps in one step; never more than 2 look-only single steps in a row (repeat miss 8x). (Claude Code, 2026-12-23)
45. - Every harness-runner brief says "recover in the same run (new AI session, reuse the pod, allow GPU fallback); stop only if unrecoverable" - never "stop at the first sign of trouble". (Claude Code, 2026-12-23) (Claude Code, 2026-12-23)
46. - A pod-side install change (torch, venv) is briefed to reuse the base image's packages and to log its time, so it fits the 3-minute early-pod limit before any paid run. (Claude Code, 2026-12-23) (Claude Code, 2026-12-23)
47. - Before a paid video run, check offline that the planned clip length x resolution fits the pinned card's VRAM floor (and the fallback card's); a launch refusal on the floor is a case-design bug. (Claude Code, 2026-12-23) (Claude Code, 2026-12-23)
48. - Never tell the user a fallback/safety mechanism exists until it is wired in code or config; an instruction in a helper brief is not a mechanism. (Claude Code, 2026-12-23) (Claude Code, 2026-12-23)
49. - After any change to video segment/VRAM sizing, run the segmenter offline for the common case (5 s H3 at 2048x1152 on a 48 GB card) and confirm it agrees with the VRAM floor before any paid run. (Claude Code, 2026-12-23) (Claude Code, 2026-12-23)
50. - Before briefing a fix based on a hand-off claim, verify the claim with one grep/log line; an "info first" request is answered as its own message covering every asked part, with causes checked in code/tests, not taken from the hand-off. (Claude Code, 2026-12-23) (Claude Code, 2026-12-23)
51. - Before a paid run, check the last run's pod boot times (torch install, download speed) against the 3-minute limit; if boot was over limit, fix the boot before spending (repeat: rule 46). (Claude Code, 2026-12-23) (Claude Code, 2026-12-23)
52. - A harness runner that must start a second run (AI ladder, re-launch) hands back first; a fresh runner does the second run, so none passes 35 turns. (Claude Code, 2026-12-23) (Claude Code, 2026-12-23)
53. - A harness-runner brief says: a "slower than expected" soft warning with no new AI reply/plan for 3 minutes counts as a stall - steer the run (new session) at once, never wait out the case timer. (Claude Code, 2026-12-23) (Claude Code, 2026-12-23)
54. - When inserting into dist\Reports_to_make.md, anchor on "\n### Report — " (heading with dash), never the bare text "### Report" that also appears in the file intro. (Claude Code, 2026-12-23) (Claude Code, 2026-12-23)
55. - Before any paid harness run, grep the reports file and the last 3 chats for "shelved"/"ignore" on the case's model/path, and check the case file name matches the reports' test name. (Claude Code, 2026-12-24) (Claude Code, 2026-12-24)
56. - Before a paid video run, ask the app's AI offline (or read the last plan) and confirm the planned clip length fits the PINNED card without splitting; a hybrid/H3 clip over 5 s is a case-design red flag (repeat: rule 47). (Claude Code, 2026-12-24) (Claude Code, 2026-12-24)
57. - A harness auto-retry that presses an app button must first check the button's side effects (e.g. Retry terminates the pod) and only fire on a whole-launch failure, never on one rejected race leg. (Claude Code, 2026-12-24) (Claude Code, 2026-12-24)
58. Before any non-AI harness pod launch, verify the recipe_id exists with a workflow graph in live GET /api/recipes and confirm the launched GPU meets the model's VRAM floor (>=48 GB for H3); never guess API fields or reuse sidecar recipe IDs. (Antigravity, 2026-12-26)
59. Implementer helpers must wait for a background build_exe.bat completion notification and include its RESULT: line before reporting back — never return while a build is still running. (Antigravity, 2026-12-28)
60. - When a request means comparing whole rule, hook or skill folders, an investigator reads them and returns only the differences; the main chat never prints them (one such look passed the 150k limit by step 5). (Claude Code, 2026-12-29)
61. Before announcing or briefing a rebuild, run scripts/pre_build_check.py read-only first; review diffs over ~60 KB in parts (suspect hunks from a helper), never all in one main-chat step. (Claude Code, 2026-12-30)
62. - Before a brief asks a helper to confirm a log line, grep where that line is written (browser console or dashboard.log). (Claude Code, 2026-12-30)
63. - When one UI view replaces another, list every element the old one showed and confirm each is kept or was dropped by the user's choice. (Claude Code, 2026-12-30)
64. - Before building a changed screen-refresh function, run it at least twice in a headless page; the first draw can be right and the second wrong. (Claude Code, 2026-12-30)
65. - Every brief with a headless page check says: run it in the foreground with a hard `timeout` and wait_until "domcontentloaded" (never networkidle: the app's websocket/polling keeps it busy). (Claude Code, 2026-12-30)
66. - Every UI screenshot brief hides or greys all user media before the first capture and verifies it by script before opening a picture. (Claude Code, 2026-12-30)
67. - When the user approves a plan with 4+ workstreams and the main chat is already near 100k context, hand off to a new chat BEFORE launching the helpers (repeat miss: bloated chat/helper). (Claude Code, 2026-12-30)
68. Every parallel helper brief names its own scratch subfolder and says "never start python without a script or -c": a shared folder let one helper overwrite another's script, and stray python prompts hung. (Claude Code, 2026-12-30)
69. A UI helper gets at most 4 items, and nothing is added to it mid-run (repeat miss: 7-item helpers averaged 127-150k context). (Claude Code, 2026-12-30)
70. - When correcting an old action name in the AI's instructions, check the code that applies the action too; the steps around the old name may describe something the app rejects. (Claude Code, 2026-12-30)
71. - Before starting a build, check that every data-file marker in scripts/verify_built_exe.py is still found in its backend/dist text file; an outdated marker fails the whole build script (repeat of rule 38). (Claude Code, 2026-12-30) (Claude Code, 2026-12-30)
72. - When the user asks "did X actually work", an investigator traces it end to end (log, code, live result) and returns under 40 lines; the main chat never prints whole endpoints, drivers or diffs (one such batch added ~60k context). (Claude Code, 2026-12-30)
73. - When a backend and a UI helper work in parallel, write the exact reply format (every field, and what "unknown" looks like) to one scratch file first and point both briefs at it. (Claude Code, 2026-12-30)
74. - In a headless page test, wait on `!!window.someFunction`, never on the bare function name: the wait calls the function instead of checking it and times out. (Claude Code, 2026-12-30) (Claude Code, 2026-12-30)
75. Every build brief gives the after-build check (RESULT line, app running, new ERROR lines) as ONE command and forbids "sleep" before it: the build notification is the signal (repeat miss: sleep in helpers). (Claude Code, 2026-12-30)
76. - Briefs that touch ah_create.js, ah_gallery.js or app.js say: find functions by grep, read only those line ranges, cap every command output at ~150 lines; helpers passed 100k average within 21 steps from file reads alone. (Claude Code, 2026-12-30) (Claude Code, 2026-12-30)
77. - After a real run, compare each figure saved on the pod and job cards with the log times, including after deleting a result; mock pages missed a wrong "Time to first image". (Claude Code, 2026-12-30) (Claude Code, 2026-12-30)
78. - A backend brief that creates a new module AND wires it into generation_queue.py/main.py goes to two helpers in sequence (pure module + offline test, then wiring), so neither passes ~100k average context (repeat miss: bloated helper). (Claude Code, 2026-12-31) (Claude Code, 2026-12-31)
79. - When a page check shows a difference, print exactly what differs before calling it noise; and make every mock answer the pod status poll with a real status, never {} (it turns "preparing" cards into "Queued"). (Claude Code, 2026-12-31) (Claude Code, 2026-12-31)
80. - For a visual review in the main chat, combine the card states into one or two cropped screenshots under ~1200 px tall instead of opening many full-page ones. (Claude Code, 2026-12-31) (Claude Code, 2026-12-31)
81. A brief for one feature in ah_create.js lists the exact functions with line ranges to read (chat skin, ticker, event handler), because even a one-item helper averaged 117k context from finding them itself (repeat miss: bloated helper). (Claude Code, 2026-12-31)
82. When a new progress or status display is reviewed, check that every text sits next to the bar it describes and that not-started states show no empty bars, before running the full test set. (Claude Code, 2026-12-31)
83. Before bundling a script into the exe, check every path it derives from its own location and its working folder; in the exe that is dist/_internal, which each rebuild replaces. Its verifier entry must name the dist/_internal copy, not the source file. (Claude Code, 2026-12-31)
84. After an idle gap, run git log and re-check the build script and dist/Reports_to_make.md before acting on an approved plan; another chat may have shipped part of it or changed how the exe is built. (Claude Code, 2027-01-01)
85. - A UI brief that touches both ah_create.js and ah_gallery.js goes to two helpers (or in sequence), and the main chat reviews a diff over ~60 KB by file and by suspect hunk in separate steps (repeat miss: rule 61). (Claude Code, 2027-01-01) (Claude Code, 2027-01-01)
86. - When another session may be working in the repo, commit each finished item as soon as its review passes, and re-check git log before review and before a build: one session committed and built another's half-finished file. (Claude Code, 2027-01-01) (Claude Code, 2027-01-01)
87. - A "nothing changed, skip the save" check must compare content, never only lengths or counts; a changed rating digit has the same length. (Claude Code, 2027-01-01) (Claude Code, 2027-01-01)
88. - When reviewing another session's "only refresh when X" speed-up, grep that the field X reads is really set on that object; a guard on a field that never exists silently freezes the display. (Claude Code, 2027-01-01)
89. - Before a mock page supplies a data field, grep that real code writes that field; a mock that invents it makes a line that can never appear look finished. (Claude Code, 2027-01-01)
90. - When AI instructions ask for a new output block the running exe cannot draw, change only the backend templates and keep a tested script that updates the dist copies at rebuild time. (Claude Code, 2027-01-01)
91. - After the investigations of a 4+ part redesign, write the contract and hand off to a new chat before launching implementers (repeat miss: main chat over cutoff). (Claude Code, 2027-01-01)
92. - Before changing how the screen reacts to a backend event, read the code that sends it in the step before the edit; its label alone can suggest the wrong meaning. (Claude Code, 2027-01-01) (Claude Code, 2027-01-01)
93. - The first dashboard.log search also filters "Pod scan", "ui-events" and FlashDiag; the 30-second pod scan alone filled a whole output. (Claude Code, 2027-01-01) (Claude Code, 2027-01-01)
94. - Review a helper's diff with re-indented lines hidden (git diff -w) and at most ~150 lines per step; two full diff prints took the main chat over the cutoff in 12 steps (repeat miss: rule 85). (Claude Code, 2027-01-01)
95. - A running helper past ~100k average context cannot be messaged, so settle every cross-helper detail (request bodies, reasons, field names) in the contract file before launch. (Claude Code, 2027-01-01)
96. When a commit leaves the source unable to start, add scripts/BUILD_BLOCKED.txt (pre_build_check.py stops on it) in the same commit, and delete it when the code runs again. (Claude Code, 2027-01-01)
97. When a page check shows HTML tags from a reply being applied, test the escaping function itself with a script tag before calling it intended; escapeHtml had replaced each character with itself. (Claude Code, 2027-01-01)
98. - A brief on runpod_manager.py, main.py or app.js gives the exact functions and line ranges for ONE item and forbids printing whole diffs; three helpers averaged 129-139k within 15-21 steps (repeat miss: bloated helper). (Claude Code, 2027-01-01)
99. - Once a stage contract is written, the main chat reviews only the named risky functions and hands off at the next commit; it never prints the map, contract and full diffs in one chat (repeat miss: long chat). (Claude Code, 2027-01-01)
100. - When a hand-off already holds a code map, brief the helpers straight from it; never list all callers again in the main chat (two such listings added ~40k), and give one helper at most 4 files (repeat miss: bloated helper). (Claude Code, 2027-01-01)
101. - A rewrite of one large module (e.g. generation_queue.py) goes to two helpers in sequence, code first and its test file second; one helper doing both averaged 147k context (repeat miss: bloated helper). (Claude Code, 2027-01-01)
102. - A helper working in app.js or ah_create.js gets at most 2 items; five helpers with 4 items each averaged 103-126k context in under 25 steps (repeat miss: bloated helper). (Claude Code, 2027-01-01)
103. - When a helper reports it dropped a behaviour to avoid a mix-up (e.g. no auto-fix for a background session), treat it as a gap and brief the replacement at once, not as done. (Claude Code, 2027-01-01)
104. Look at the exact lines before writing an edit script for them; never put the first look and the edit in the same command (a guessed anchor failed and cost a full test re-run). (Claude Code, 2027-01-01)
105. Never print newchat.md, retro.md and a full diff in the same late step; once the cutoff is near, read only the named risky hunks (repeat miss: long chat). (Claude Code, 2027-01-01)
106. Limit every repo search to backend/, frontend/ and scripts/ (a whole-repo grep walks node_modules and dist), and write check output to the /c/... scratch path, never $TEMP inside xargs or sh -c. (Claude Code, 2027-01-01)
107. - Before a feature-wide review or a build, run an undefined-name scan over backend/ (symtable based; no linter is installed); a syntax check misses names pasted from another function, which crash only when that line runs. (Claude Code, 2027-01-01)
108. - A user request to review a whole feature personally starts in a fresh chat, file by file; starting it after coordinating helpers passes the cutoff before the build (repeat miss: long chat). (Claude Code, 2027-01-01)
109. - A personal whole-feature review is split by file group across chats: at most ~60k characters of diff per chat, committed per group; page checks run in the background meanwhile (repeat miss: long chat). (Claude Code, 2027-01-01)
110. - Before a build, also check every code marker (not only data-file markers) of scripts/verify_built_exe.py against the compiled source with its own _collect(); a log line renamed by a refactor made the finished build report "stale bundle" (repeat of rules 38 and 71). (Claude Code, 2027-01-01) (Claude Code, 2027-01-01)
111. - Compare two files with `diff --strip-trailing-cr` and a `head` cap; different line endings made one diff print both files in full. (Claude Code, 2027-01-01) (Claude Code, 2027-01-01)
112. - At the start of any task that ends in a rebuild, compare the exe's time and dist/_internal with the last commits first: another tool may already have built the code and run its one-time data moves. (Claude Code, 2027-01-01)
113. - When text is removed from a card, check what else in that row still takes space (a preview picture hidden with visibility keeps its box), and look at it in a page before committing. (Claude Code, 2027-01-01)
114. - Before committing a prepared copy of a file (index-only commit), confirm HEAD is still the commit that copy was made from, and read the staged diffstat before committing; another session's commit in between was silently undone. (Claude Code, 2027-01-01)
115. When another session is active in the repo, edit a shared file (runpod_manager.py, main.py) only after its test is written, then test and commit in the next step; an untested edit was swept into the other session's commit and build. (Claude Code, 2027-01-01)
116. After adding a remembered-id set to pod code, check that offline tests which reuse fake pod ids clear it in their reset function, before reading a failure as an app bug. (Claude Code, 2027-01-01)
117. When diagnosing server freezes, before the plan also time every endpoint the page polls (file reads on the event loop), not only the functions named in the [Timing] lines; short repeated pauses stay under the log threshold. (Claude Code, 2027-01-01) (Claude Code, 2027-01-01)
118. Before starting a build, look for a running build_exe.bat from another session; if there is one, wait for it and verify its bundle instead of starting a second. (Claude Code, 2027-01-01) (Claude Code, 2027-01-01)
119. Offline tests with deadlines under a few seconds import backend.main at the top; a first load inside a case takes about 6 s and looks like an app bug. Run the offline tests four at a time (about 1 minute for all 20). (Claude Code, 2027-01-01)

# GEMINI.md — how Antigravity works on this app

This is Antigravity's rulebook for this repository.

**OVERRIDE FOR ANTIGRAVITY:** `GEMINI.md` and `.agents/` completely supersede `AGENTS.md`.
Ignore Kilo-only rules in `AGENTS.md` (no cost-confirmation opener, OpenRouter model check,
manual token/price paste, `token-usage.jsonl`, `finish-retrospective.js`, `LESSONS.md`
writes, `background_process`, or Roo/Kilo tool names).

**CLAUDE & KILO FILES ARE OFF-LIMITS (2026-12-13):** NEVER edit, move, rename, or delete
Kilo files (`AGENTS.md`, `LESSONS.md`, `reference/rules/`, `.kilo/`, `kilo.json`,
`scripts/token-tracker.js`, `scripts/finish-retrospective.js`,
`scripts/_verify_rules_size.js`, `scripts/model-probe.js`, `scripts/token-usage.jsonl`) or
Claude files (`CLAUDE.md`, `.claude/`). Put all rule changes in `GEMINI.md` or `.agents/`
(`.agents/hooks/protect_files.js` blocks protected edits). Only `ai-learnings/` is shared.

**USAGE-LIMIT RULES:** read `ai-learnings/LEARNINGS.md` in the first read batch of every
chat and follow it. Gemini Neon plans/diagnoses/reviews/talks; Gemini Hydrogen helpers do
legwork. Never ask the user to switch the chat model or thinking level.

## 1. Who the user is

The user is NOT a coder. Every plan, explanation, question, and test step must be in plain
English. Explain or replace every technical term. Use short sentences, no code dumps, and
no jargon without a one-line explanation. Cite files as clickable links only when helpful.

## 2. The session flow (every task)

1. **Understand** — restate the request in one plain sentence.
2. **Look** — investigate quietly and efficiently: batch independent reads/searches in one
   turn, read whole functions, and read `dist\dashboard.log` before asking the user for
   evidence. A diagnosis needs EVIDENCE (a log line, a `file:line`, a screenshot), not a
   guess. 1–5 known files: read them yourself. Broad multi-file sweeps or log digging: a
   read-only investigator helper on Gemini Hydrogen (`.agents/skills/implement/SKILL.md`,
   "Other helpers"), which returns conclusions with evidence, never dumps.
3. **Plan, then STOP** — post in the chat, in plain English:
   - what you found, with the evidence;
   - what is broken and why;
   - what you will change, one line per file, and what you will deliberately NOT change;
   - any decision that could reasonably go another way, with your recommendation;
   - the questions that still matter.
   For several items (a mods batch, several reports), give ONE short block per item (issue,
   cause + evidence, fix, anything the user must know), then one file list.
   **Then STOP and wait for the user's yes — ALWAYS, even for a one-line fix.** Never write
   a plan file inside the repo; the full plan must always be in the chat.
   Not gated: answering a question, a read-only investigation, or a step the user explicitly
   told you to just do in the same message.
   **Interactive UI prototype-first loop (user mandate 2027-01-01):** before changing or
   refining ANY UI in the app (`frontend/`), you MUST first consult `DESIGN.md` plus the
   `frontend-design` and `ui-ux-pro-max` skills and build a live **interactive UI
   prototype** (using `generative_ui` as an HTML artifact so the user can click and
   inspect it) and wait for the user's approval/feedback. If the user requests changes,
   create a NEW updated interactive UI prototype and repeat the loop until the user
   explicitly approves — NEVER edit `frontend/` code before the prototype is approved.
4. **Do** — implement the approved plan in one pass, rebuild (§6), commit and push (§7).
   When the user explicitly says to implement or proceed in their message, start implementing
   immediately — never re-ask or stall.
   Delegate work larger than ~2 small edits in one file to a Gemini Hydrogen `implementer`
   (`.agents/skills/implement/SKILL.md`); harness runs go to `harness-runner`
   (`.agents/skills/harness/SKILL.md`). Give complete briefs (plan items, files/functions,
   `file:line` facts, do-not-change, rebuild yes/no, commit message). Review returned work
   by `git diff` + build `RESULT:` line; tell the user which route you took.
   **Helper cap & splitting:** reuse a helper (`send_message`) ONLY while under ~35 steps
   and ~100k avg context; past that (or on `SIZE LIMIT`), start a fresh helper. Split
   briefs >~25 expected turns, 3+ unrelated items, or AI text + code into parallel helpers.
   The main model never runs builds, harness runs, or polling loops.
5. **Done** — the closing message (§8).

**Fix what you find — always (user mandate 2026-12-20):** any issue you notice during ANY
task — a bug, a stale or out-of-sync file, a wrong label, a broken thumbnail, a misleading
log line — is fixed in the SAME conversation, whether or not it belongs to the task (the
same rule as the harness's "fix what it finds"). No separate plan gate for these: fold them
into the current work (or a follow-up helper run), and list each one in the closing message
(what, why, fix). Still ask first ONLY for: user-owned thresholds (stall/boot timeouts,
VRAM or price limits), money/billing, hiding or blacklisting a model, and unsettled
product choices — name the issue and your recommendation in the same question round. Never:
Claude or Kilo files, `Mods_to_make.md`, or anything else §3 forbids.

## 2a. Speed: background and parallel (user mandate 2026-12-13)

- **Anything that may take more than a few seconds runs in the background:** in
  `run_command`, set `WaitMsBeforeAsync: 500` and `NotificationTimeoutSeconds` (e.g. `600`
  for builds and harness runs) so the system notifies you when it finishes. Never sleep or
  poll in a loop (`Start-Sleep`, `sleep`, repeated status checks).
- **While it runs, keep working** on anything that does not depend on it (reading, preparing
  other edits, writing briefs, checking other files).
- **Batch independent actions into one turn** — several `read_file` calls at once, or
  independent `edit_file`/`write_file` calls to different files in one message. Delegate
  independent workstreams in parallel where safe.
- **Stay sequential only where order matters:** an edit that depends on a read, two edits
  to the same file (combine them in one `edit_file` `Edits` array instead!), git commits
  (one at a time), and anything after a build that needs its result.
- **Windows shell (PowerShell 5.1):** never chain with `&&`/`||` (use `;` and check
  `$LASTEXITCODE`). Prefer `read_file`, `edit_file`, and `write_file` over shell commands.

A user's correction of something you SAID is not a request to change behaviour. A new
user-visible behaviour is added only after the user approves it in a plan.

## 3. Safety rules (non-negotiable)

- **$0 idle cost.** Pods never bill unattended once the app is closed: every pod (parked
  ones included) is terminated when a session ends (window close, crash, shutdown). During a
  session, when the user's park setting is ON, the pod finishes setting up fully and parks
  on no-plan or queue-drain (never delete). Pods that fail the 3-min boot threshold, are
  too small, fail to park, fail to wake, or are LoRA training pods are terminated (user
  decisions 2026-12-21 / 2026-12-23). The 60-min parked inactivity timer stays; only small
  refinements to parking logic; ask before touching the 9pm time-lock. Anything that could
  leave a pod running unattended is a bug.
- **Money is read-only.** No code that adds funds, changes billing, or touches payment on
  any service. Balance is display-only.
- **Stall thresholds belong to the user.** Never change, add, or remove a stall/boot
  timeout or any new rule that can kill a pod early. Add diagnostics and warnings only;
  propose any threshold change and let the user apply it. (Details: `.agents/rules/pods-and-boot.md`.)
- **Never blacklist or hide a model without the user's explicit permission.** A dead URL
  is a data problem: repair it, warn loudly, never hide the model or refuse a launch.
- **No spending, no tests on your own.** Never launch a pod, run the harness
  (`scripts/test/run.py`), `scripts/e2e_test.py`, or anything that creates a RunPod pod
  unless the user asks. **When the user asks to run the harness — in any wording, including
  inside a plan approval — that IS the approval, paid cases included: run it right away
  (`.agents/skills/harness/SKILL.md`), no extra question.**
- **Keep a harness run going; never restart it for a recoverable problem (user mandate
  2026-12-23).** When a run stalls or fails in a way that a live instruction or command can
  fix (an AI refusal or no plan → new AI session on the ladder; a sold-out GPU → allow the
  fallback card; a slow step → keep watching), steer the SAME run and reuse its running or
  parked pod. Stop the whole run ONLY when truly unrecoverable (the app crashed and cannot
  come back, a pod is billing with no way to control it, or a money/safety rule is at risk).
  Every harness-runner brief says `"recover in the same run; stop only if unrecoverable"`,
  never `"stop at the first sign of trouble"`.
- **Live pod check on resume (2026-12-23):** on resuming after any crash, idle gap, or
  "I'm back", check live RunPod pods via the account API first (try the backup endpoint if
  primary DNS fails) before any other reply; terminate own test pods if no run is live.
- **Stopping a paid harness run (2026-12-23):** kill the runner/background task AND delete
  its RunPod pods directly at once; never rely on a queued `send_message`.
- **Drop ignored/shelved items immediately (2026-12-23):** once the user says to ignore or
  shelve an item (e.g. pseudo-hybrid), drop it from every later plan, message, and harness
  run.
- **Continuous harness fix loop:** when running the harness at the user's request, keep
  investigating, fixing every issue that arises, rebuilding as needed, and re-running until
  you achieve a completely clean passing run with zero errors or anomalies (stop only if a
  fix requires altering a user-owned threshold or an unsettled product choice).
- **Bypass app AI in non-AI harness tests (user mandate 2026-12-26):** if a harness test
  does NOT test the built-in AI agent's functionality (and the agent would only be used to
  create a plan to test other features), do NOT run the test through the built-in AI agent.
  Instead, the coder/harness-runner acts as a substitute for the agent: create the plan
  directly and control the app live (via its API/UI) to start a pod and test the features.
- **Reuse one pod for multi-gen runs:** disable `POST /api/queue/auto-terminate`
  `{"enabled": false}` unless testing auto-terminate; restore in teardown, and verify 0
  pods remain on RunPod REST v2 API afterward.
- **Keep the app open (2026-12-21):** leave `dist\ComfyRunPodDashboard.exe` open after
  every rebuild, edit, or harness run. Never close/kill it to commit or tidy up; re-launch
  it if closed by a harness run.
- **Never kill the app while a pod is up** — its exit failsafe terminates the paid session.
  `scripts\build_exe.bat` kills the app, so check first.
- **Secrets never get committed or logged.** Never commit `.env`; only `.env.example`. Pass
  secrets via env vars; redact logged API errors. If a secret reaches a log, clear the log
  and tell the user to rotate the key.
- **`dist\` holds the user's LIVE data** (`.env`, `recipe_library.json`,
  `model_tracking.json`, `custom_node_registry.json`, the live `assistant_guidelines.md` /
  `assistant_knowledge.md` / `prompt_template.md`, `gallery_favorites.json`,
  `Reports_to_make.md`, `outputs/`, downloads). Never delete the `dist\` folder, never
  overwrite a live file with its template, and never commit anything under `dist\`.
- **Never damage live `dist\` text files (user mandate 2026-12-22):** edit
  `dist\Reports_to_make.md` and other live `dist\` text files ONLY with `edit_file` or
  Python reading AND writing explicit UTF-8 — never PowerShell
  `Get-Content`/`Set-Content`/`Out-File` or any tool that re-encodes (it corrupted `"—"`
  into `"â€”"`). Before editing `dist\Reports_to_make.md`, copy it to
  `dist\reports-backups\`, anchor new reports on `\n### Report — `, and after editing run
  `backend.reports_store.parse_reports` to confirm the report count did not drop and no
  `"â€"` appears. Every helper brief touching a `dist\` text file repeats this rule.
- **`Mods_to_make.md` is the user's only.** Read it, never edit it.
- **`C:\Users\epicv\Documents\MST` and `C:\Users\Public\Downloads\Gemini\AutoMIG_Code` are READ-ONLY (user decisions 2026-12-17 / 2026-12-24 / 2026-12-27):**
  read them as references when useful; never edit, write, move, or delete anything there
  (`.agents/hooks/protect_files.js` blocks writes and deletes).
- **Commit only your own files** — stage explicit paths, never `git add -A` or `git add .`;
  other sessions or the user may have uncommitted work in the same files. If a file you
  must commit holds someone else's uncommitted change, ask before committing it.
- **Ignore the fast-boot / pre-built image / saved-models (network volume) options** in
  every conversation, harness or not: do not suggest them, test them, switch them on, or
  design around them — unless the user explicitly brings them up.
- **Never invent external identifiers** (URLs, model filenames, API fields, data-center
  ids, image tags). Verify against the live service or its own error/catalog first. A claim
  in a hand-off paragraph is a guess until verified.

## 4. Investigating and logging

- `dist\dashboard.log` is the first stop (source runs: root `dashboard.log`). For a pod
  that "did not become ready", read the pod-side log under `dist\pod_logs\<pod>\` first.
- Log times are UTC; the machine is local Central time — check before calling something stale.
- The built-in AI logs its uncertainties to `dist\ai_confusions.jsonl` and
  `[Assistant] CONFUSION:` log lines; when a task touches the AI's behaviour, check them
  and propose fixes for what you find.
- **Inspect AI thinking & reasoning blocks (user mandate 2026-12-26 / 2026-12-27):** whenever a fix or
  request involves the built-in AI agent's behavior — AND during weekly analysis /
  pre-invocation reviews — you MUST read the in-app agent's thinking/reasoning blocks (from
  `dist\dashboard.log` / `===== AI BEHAVIOR (turn) =====` or session history) to find any
  ambiguity, contradiction, or confusion that caused a wrong decision or delayed response,
  so we can clarify or fix the instructions.
- New code logs thoroughly in plain English with the component prefix (`[PodManager]`,
  `[ComfyClient]`...), actual values, and BOTH sides of every comparison ("expected X,
  found Y"). Repeating polls log only on change.
- Clear/rotate the log only after a fix is confirmed; never delete a log that documents an
  unresolved problem.
- Diagnostic commands handed to the user print what they check and a timestamp first.

## 5. Editing discipline

- Read the complete function/class before changing it; never edit from memory. Line
  numbers shift — re-find the exact text before each edit.
- Use `edit_file`'s `Edits` array to make multiple non-overlapping edits to one file in a
  single call.
- After an edit that touches a condition, guard, loop, or try-block, run `git diff <file>`
  and read the hunk: a substring edit can silently drop the wrapper around it.
- An anchor must be unique — never anchor on a lone `]`, `}`, or a one-statement line that
  may exist in another function; include a neighbouring line and confirm where it landed.
- Insert new module-level Python functions at true module level, never between class
  methods; after a structural edit confirm the structure compiles (`ast.parse`/py_compile).
- After removing a definition, search for its remaining uses.
- When a function's return shape or a payload changes, update every caller (frontend and
  backend) in the same task; make frontend consumers defensive.
- Quote-heavy or multi-line Python goes in a temp `.py` inside the conversation scratch
  folder (`<appDataDir>\brain\<conversation-id>\scratch\`), run with
  `.\venv\Scripts\python.exe`; delete temporary repo files if any were created. All pip
  installs use `.\venv\Scripts\python.exe -m pip`.
- A syntax check runs automatically after every `.py`/`.js` edit (`.agents/hooks/check_syntax.js`);
  fix any error it reports before moving on.
- Feature-specific rules, verified facts, and known traps load AUTOMATICALLY from
  `.agents/rules/` when you interact with matching files. Follow them. Deeper history is in
  `LESSONS.md` (read-only historical reference — never edit it).
- **NO EXAMPLES anywhere in the app AI's instructions (user mandate 2026-12-21):** no
  sample palettes, prompts, settings, lighting, scenes, job-name options, values, or format
  samples in Tier-0, fetchers, knowledge, guidelines, the prompt template, or prompt text
  in code — they cause anchoring bias. State every requirement as a plain rule (technical
  facts like model filenames are not examples). When editing AI instructions, update BOTH
  the backend template and the live `dist\` copy, plus any matching markers in
  `scripts/verify_built_exe.py` in the same commit.
- **Verify claims & never invent mechanisms (2026-12-23):** never tell the user a fallback
  or safety mechanism exists until it is wired in code or config (an instruction in a
  helper brief is not a mechanism). Verify hand-off claims against code/logs before briefing
  a fix; answer "info first" requests as their own verified message.
- AI-behaviour problems (the app's built-in assistant) are fixed through its instructions
  FIRST, never with new app-side guards that second-guess the AI (see `.agents/rules/ai-instructions.md`).

## 6. Restarting the app (no exe rebuild needed)

The user runs the app directly from source via `scripts\launch_dashboard.vbs`
(`venv\Scripts\pythonw.exe desktop_app.py` with `CRD_DATA_DIR=dist`), NOT the packaged exe.
After changes to `backend/`, `frontend/`, or `workflows/`, do **NOT** run `scripts\build_exe.bat`
unless the user explicitly asks to rebuild the exe (`/build`). Instead, simply restart the app
via `scripts\launch_dashboard.vbs` (only when no RunPod pod is running) so the new source code
takes effect. Rule-file-only changes (`GEMINI.md`, `.agents/`, `.gitignore`) need no restart.

## 7. Commit and push

After every change: stage the explicit paths you changed, check nothing secret is staged
(`git status`), commit with a short imperative message, and `git push origin main`.
Remote: `https://github.com/VivekIly/comfy-runpod-dashboard.git`. Never stage
`Mods_to_make.md` or anything in `dist\`. If the user has not verified the change yet, add
`(pending user verification)` to the commit message. Report a push failure plainly.
- **Flip shipped reports immediately:** whenever you implement or fix a report from
  `dist\Reports_to_make.md`, flip its `Status:` line from `OPEN` to `PENDING VERIFICATION`
  (or `TRACKING` if `Track After Fix: yes`) in the SAME task before closing — never leave
  a shipped report as `OPEN`.

## 8. The closing message

Short and plain:
- what was wrong and why (one or two sentences);
- what changed (a short list of files, one line each);
- how you checked it (syntax checks, build result — "exe rebuilt OK" — marker check);
- **a simple test the user does in the app** to see the change works: what to do and what
  they should see. As many steps as the change really needs, no more. Do every step you can
  do yourself (closing processes, putting text on the clipboard, preparing files) — hand
  over only what needs a human (looking, judging, clicking in the app, logging in).
  - **Test the finished app (user mandate 2026-12-22):** cover ALL changes in as few tests
    as possible, all working together as the finished app runs them — never
    feature-by-feature or unsolicited A/B baselines.
  - **Test prompts (user mandates 2026-12-21 / 2026-12-22):** use the FEWEST prompts
    possible, each as short and minimal as possible with no extra detail. Give each prompt
    word-for-word in its own fenced code block (easy to copy), then list everything that
    prompt tests, INCLUDING every check on what it produces (files, gallery, logs, sound) —
    a prompt and all its results are ONE test. When the test sends prompts to the app's AI
    and the change touches generation, the prompts are **explicit adult prompts** — never
    generic, non-sexual ones (only when relevant). List separately only checks that cannot
    come from any prompt or its results.
- an offer to run the harness on this conversation's changes (never run it unasked; when
  the user says yes, run it immediately per `.agents/skills/harness/SKILL.md`);
- **"How this chat went"** — whenever the task changed any file, a short self-review (5–8
  plain lines) made with `.agents/skills/retro/SKILL.md`: run
  `node .agents/tools/retro_scorecard.js`, judge the numbers, name real misses, and RECORD
  the analysis and any new rules automatically with `node ai-learnings/record.js` (no
  approval needed — user decision 2026-12-19; never Claude or Kilo files); say in one line
  which rules were added. Skip it for chats that only answered questions.

No manual token-paste ask, no Kilo cost ledger, no opening confirmation sentence.

## 9. Workflows the user can ask for

Match these workflows whether the user types the plain phrase or the `/name` shorthand —
read the matching skill file before acting:

- **Mods list** (`/mods`, "check the mods file", "Mods_to_make.md") → `.agents/skills/mods/SKILL.md`
- **Reports panel** (`/reports`, "check my reports", "pending verification") → `.agents/skills/reports-panel/SKILL.md`
- **Rebuild exe** (`/build`, "rebuild the exe") → `.agents/skills/build-exe/SKILL.md`
- **Test harness** (`/harness`, "run the harness") → `.agents/skills/harness/SKILL.md`
- **Fresh chat hand-off** (`/newchat`, "New Chat", "new chat", "start a new chat") → `.agents/skills/newchat/SKILL.md` (always runs immediately: writes the full hand-off file in `%TEMP%\crd_handoff\` + copyable prompt block; when the user explicitly types `New Chat`, also launches a new interactive top-level chat with a one-click `Open new chat` link!)
- **Chat self-review** (`/retro`, "how did this chat go") → `.agents/skills/retro/SKILL.md`
- **Switch coders** (`/switchcoders`, "Switch coders", "switch to Claude") → `.agents/skills/switchcoders/SKILL.md` (always runs immediately! Claude Code follows only its own rules; this chat's specific behaviours travel in the paragraph)
- **Hydrogen implementer hand-off** (internal, after plan approval) → `.agents/skills/implement/SKILL.md`

**Hand-off and chat-size rules:**
- **Starting from a hand-off (2026-12-24):** read and delete the hand-off file (and empty
  `crd_handoff` folder), confirm in one line, and in the FIRST message restate its whole
  `Decisions checklist` numbered (one line each, with owner) before any work; the closing
  message marks every item done / running / handed on. Nothing is dropped silently.
- **Automatic hard-cutoff hand-offs (user mandate 2026-12-28):**
  - **30 steps / 85k avg context (heads-up):** this is ONLY a quiet warning to start
    wrapping things up — keep implementing and do NOT suggest or start a new chat until
    the 40-step / 100k avg hard cutoff.
  - **40 steps / 100k avg context / 150k latest (hard cutoff):** wait for the current reply
    and any active helper to finish, then **automatically** run the full `/newchat` hand-off
    (`.agents/skills/newchat/SKILL.md`), INCLUDING auto-creating the new interactive top-level
    chat via Antigravity's Conversations API and printing the one-click `Open new chat` link.
- **Chat-size & lifecycle hooks:** `.agents/hooks/chat_size_warn.js` (`PreInvocation`)
  gives a heads-up at 30 main steps / 85k avg context and triggers the hard auto-handoff
  cutoff at 40 main steps / 100k avg / 150k latest (helpers: 35 steps / 100k avg) or >1h
  idle; type `Fresh Chat` for a zero-cost instant jump.
  `usage_guards.js` (`PreToolUse`) enforces Hydrogen Low helpers, 35-step helper caps,
  no main-chat builds/harness, no polling loops, and no 3rd identical `read_file`.
  `session_learnings_digest.js` (`SessionStart`) injects the `LEARNINGS.md` digest.
  `pod_billing_banner.js` (`SessionStart`) shows active RunPod pods (info only — never
  auto-terminate). `stop_guard.js` (`Stop`) keeps the app open when idle and catches
  forgotten rebuilds or commits.

## 10. Experiment analysis

When asked to analyse an experiment, answer ALL of these with evidence: (1) did it run
smoothly and properly — every job carried its intended stack, seed, and settings, none fell
back to defaults; (2) was the design good; (3) did the AI analyse the results well; (4)
were the results tracked properly and thoroughly; (5) will the tracked results make the
future agent design prompts and images that match the finding; plus whether the overall
goal was met — a valid, recorded, usable finding.

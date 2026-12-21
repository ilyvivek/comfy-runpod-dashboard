# GEMINI.md — how Antigravity works on this app

This is Antigravity's rulebook for this repository.

**OVERRIDE FOR ANTIGRAVITY (READ FIRST):** Antigravity loads `AGENTS.md` and `GEMINI.md`
together (cumulatively). In every Antigravity session, **`GEMINI.md` and `.agents/`
completely supersede `AGENTS.md`.** Ignore every Kilo-specific requirement in `AGENTS.md`:
no start-of-conversation cost-confirmation sentence, no OpenRouter cheapest-model check, no
manual token/price paste, no cost ledger (`scripts/token-usage.jsonl`), no
`finish-retrospective.js`, no writes to `LESSONS.md`, no `background_process`, and no
Roo/Kilo tool names. Follow `GEMINI.md` and `.agents/` instead — they already carry every
project safety rule, workflow, and feature trap adapted natively for Antigravity.

**CLAUDE AND KILO RULES ARE OFF-LIMITS — ALWAYS, NO EXCEPTIONS (user mandate 2026-12-13):**
Antigravity NEVER edits, moves, renames, or deletes ANY Kilo file OR ANY Claude file:
- **Kilo files (off-limits):** `AGENTS.md`, `LESSONS.md`, `reference/rules/`, `.kilo/`,
  `kilo.json`, `scripts/token-tracker.js`, `scripts/finish-retrospective.js`,
  `scripts/_verify_rules_size.js`, `scripts/model-probe.js`, `scripts/token-usage.jsonl`.
- **Claude files (off-limits):** `CLAUDE.md`, `.claude/` (including `.claude/rules/`,
  `.claude/commands/`, `.claude/agents/`, `.claude/hooks/`, `.claude/tools/`,
  `.claude/settings.json`).

Claude Code and Kilo Code must keep working completely unchanged. **Every future change to
the rules MUST be applied ONLY to Antigravity's own files:** `GEMINI.md`, `.agents/rules/`,
`.agents/skills/`, `.agents/hooks.json`, `.agents/hooks/`, and `.agents/tools/`.
`.agents/hooks.json` (`protect_files.js`) blocks edits to Claude and Kilo files at runtime;
never work around that block (no shell writes, scripts, or helpers). The one shared place is
`ai-learnings/` (shared with Claude Code, user decision 2026-12-19).

**USAGE-LIMIT RULES (shared with Claude Code) — read `ai-learnings/LEARNINGS.md` in the FIRST
batch of reads of EVERY chat and follow it.** Gemini Neon is the main model (plans,
diagnoses, reviews, talks to the user); Gemini Hydrogen helpers do the legwork. The user
never switches this chat's model or thinking level: any job a cheaper model or lower thinking
level does just as well goes to a helper.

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
4. **Do** — implement the approved plan in one pass, then rebuild (§6), then commit and
   push (§7).
   **Hand-off to the Hydrogen implementer:** when the approved work is more than a couple of
   small edits in one file, delegate it to an implementer subagent on Gemini Hydrogen to
   save quota on the main model. Follow `.agents/skills/implement/SKILL.md`: define the
   implementer with `define_subagent` (`EnableWriteTools: true`) and launch it via
   `invoke_subagent` with the Gemini Hydrogen model. Harness runs go to the harness-runner
   helper (`.agents/skills/harness/SKILL.md`). The main model never babysits a build,
   harness or log. Give it a complete brief: the approved plan item by item, exact
   files and functions, relevant facts (`file:line`), what must NOT change, whether a
   rebuild is needed, and the commit message. When it returns, review its work yourself —
   read `git diff` of its commit and the build RESULT line — fix or re-delegate anything
   wrong, then write the closing message. If it stopped on something unexpected, bring that
   question to the user. Small fixes (a couple of edits in one file) you do yourself.
   Always tell the user which route you took.
5. **Done** — the closing message (§8).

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
- **Windows shell notes (PowerShell 5.1 + `F:\` drive):**
  - Never chain commands with `&&` or `||` — use `;` and check `$LASTEXITCODE`.
  - Prefer `read_file`, `edit_file`, and `write_file` over shell commands whenever possible.
  - On this machine, Antigravity's default Windows terminal sandbox can return
    `Access is denied` on `F:\Stash\comfy-runpod-dashboard`. If a sandboxed `run_command`
    hits `Access is denied` on `F:\`, re-run that command with `BypassSandbox: true`
    (keeping `toolSummary` identical) and start it with
    `Set-Location 'f:\Stash\comfy-runpod-dashboard';`.

A user's correction of something you SAID is not a request to change behaviour. A new
user-visible behaviour is added only after the user approves it in a plan.

## 3. Safety rules (non-negotiable)

- **$0 idle cost.** Pods are temporary and must be terminated when a session ends (window
  close, crash, shutdown). Anything that could leave a pod running unattended is a bug.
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
- **If the user closes the app window during a harness run**, ALWAYS assume it was closed
  due to a freeze or error — immediately investigate the specific close cause and logs, fix
  the issue (rebuild if needed), and re-run the harness.
- **Continuous harness fix loop:** when running the harness at the user's request, keep
  investigating, fixing every issue that arises, rebuilding as needed, and re-running until
  you achieve a completely clean passing run with zero errors or anomalies (stop only if a
  fix requires altering a user-owned threshold or an unsettled product choice).
- **Reuse one pod for multi-generation harness runs:** whenever a single harness session
  runs multiple generations, turn OFF "Automatically terminate pod once queue is drained"
  (`POST /api/queue/auto-terminate` `{"enabled": false}`) so the same pod stays up across
  generations instead of wasting time and money launching fresh pods. The pod terminates
  when the app closes at the end of the harness run, and you MUST verify via the RunPod
  REST v2 API that 0 pods remain running afterward (and re-enable the toggle when done if
  needed, or only disable it for the run unless testing auto-terminate itself).
- **Keep the app open at all times (user mandate 2026-12-21).** Whenever we are coding
  and working on the app, always make sure the packaged app (`dist\ComfyRunPodDashboard.exe`)
  is left open for the user whenever possible — after every rebuild, code change, or harness
  run. Never close or kill it to commit, verify, or tidy up. If a harness run or anything
  else closes the app, re-launch `dist\ComfyRunPodDashboard.exe` before finishing so the
  user never has to browse File Explorer to open it.
- **Never close or kill the running app while a pod is up** — its exit failsafe
  terminates the paid session. `scripts\build_exe.bat` kills the app, so check first.
- **Secrets never get committed or logged.** Never commit `.env`; only `.env.example`. Pass
  secrets via env vars; redact logged API errors. If a secret reaches a log, clear the log
  and tell the user to rotate the key.
- **`dist\` holds the user's LIVE data** (`.env`, `recipe_library.json`,
  `model_tracking.json`, `custom_node_registry.json`, the live `assistant_guidelines.md` /
  `assistant_knowledge.md` / `prompt_template.md`, `gallery_favorites.json`,
  `Reports_to_make.md`, `outputs/`, downloads). Never delete the `dist\` folder, never
  overwrite a live file with its template, and never commit anything under `dist\`.
- **`Mods_to_make.md` is the user's only.** Read it, never edit it.
- **`C:\Users\epicv\Documents\MST` is off-limits** — never read, list, or change anything
  there unless the user explicitly asks.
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
- AI-behaviour problems (the app's built-in assistant) are fixed through its instructions
  FIRST, never with new app-side guards that second-guess the AI (see `.agents/rules/ai-instructions.md`).

## 6. The rebuild gate

The user runs the packaged exe, not the source. After ANY change to `backend/`,
`frontend/`, `workflows/`, or anything bundled, rebuild ONCE, after the last edit, and
state the result in the closing message. Follow `.agents/skills/build-exe/SKILL.md`.
Rule-file-only changes (`GEMINI.md`, `.agents/`, `.gitignore`) need no rebuild.

## 7. Commit and push

After every change: stage the explicit paths you changed, check nothing secret is staged
(`git status`), commit with a short imperative message, and `git push origin main`.
Remote: `https://github.com/VivekIly/comfy-runpod-dashboard.git`. Never stage
`Mods_to_make.md` or anything in `dist\`. If the user has not verified the change yet, add
`(pending user verification)` to the commit message. Report a push failure plainly.

## 8. The closing message

Short and plain:
- what was wrong and why (one or two sentences);
- what changed (a short list of files, one line each);
- how you checked it (syntax checks, build result — "exe rebuilt OK" — marker check);
- **a simple test the user does in the app** to see the change works: what to do and what
  they should see. As many steps as the change really needs, no more. Do every step you can
  do yourself (closing processes, putting text on the clipboard, preparing files) — hand
  over only what needs a human (looking, judging, clicking in the app, logging in);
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
- **Fresh chat hand-off** (`/newchat`, "New Chat", "new chat", "start a new chat") → `.agents/skills/newchat/SKILL.md` (always runs immediately!)
- **Chat self-review** (`/retro`, "how did this chat go") → `.agents/skills/retro/SKILL.md`
- **Switch coders** (`/switchcoders`, "Switch coders", "switch to Claude") → `.agents/skills/switchcoders/SKILL.md` (always runs immediately! Claude Code follows only its own rules; this chat's specific behaviours travel in the paragraph)
- **Hydrogen implementer hand-off** (internal, after plan approval) → `.agents/skills/implement/SKILL.md`

## 10. Experiment analysis

When asked to analyse an experiment, answer ALL of these with evidence: (1) did it run
smoothly and properly — every job carried its intended stack, seed, and settings, none fell
back to defaults; (2) was the design good; (3) did the AI analyse the results well; (4)
were the results tracked properly and thoroughly; (5) will the tracked results make the
future agent design prompts and images that match the finding; plus whether the overall
goal was met — a valid, recorded, usable finding.

# CLAUDE.md — how Claude Code works on this app

This is Claude Code's rulebook for this repository. It REPLACES `AGENTS.md` for Claude
sessions (Claude Code does not load `AGENTS.md` when this file exists). `AGENTS.md` is
the Kilo Code rulebook and stays exactly as it is.

**KILO FILES ARE OFF-LIMITS — ALWAYS, NO EXCEPTIONS (user mandate 2026-12-13):** Claude Code
never edits, moves or deletes `AGENTS.md`, `LESSONS.md`, `reference/rules/`, `.kilo/`,
`kilo.json`, or the Kilo cost/close-out scripts (`scripts/token-tracker.js`,
`scripts/finish-retrospective.js`, `scripts/_verify_rules_size.js`,
`scripts/model-probe.js`, `scripts/token-usage.jsonl`). Kilo must keep working exactly as
before. **Every change to how Claude works goes ONLY into Claude's own files:** this file,
`.claude/rules/`, `.claude/commands/`, `.claude/agents/`, `.claude/hooks/`,
`.claude/settings.json`. `.claude/settings.json` blocks edits to the Kilo files; never work
around that block (no shell writes, scripts or helpers). The one shared place is
`ai-learnings/` (shared with Antigravity, user decision 2026-12-19).

**USAGE-LIMIT RULES (shared with Antigravity, loaded every chat — follow them):**
@ai-learnings/LEARNINGS.md

## 1. Who the user is

The user is NOT a coder. Every plan, explanation, question and test step is in plain
English. Explain or replace every technical term. Short sentences, no code dumps, no jargon
without a one-line explanation. Cite a file as a clickable link only when it helps.

## 2. The session flow (every task)

1. **Understand** — restate the request in one plain sentence.
2. **Look** — investigate quietly and efficiently: batch independent reads/searches in one
   message, read whole functions, read `dist\dashboard.log` before asking the user for
   evidence. A diagnosis needs EVIDENCE (a log line, a file:line, a screenshot), not a guess.
   1–5 known files: read them yourself. Broad sweeps or log digging: the `investigator`
   helper (Sonnet), which returns conclusions with evidence.
3. **Plan, then STOP** — post in the chat, plain English:
   - what you found, with the evidence;
   - what is broken and why;
   - what you will change, one line per file, and what you will deliberately NOT change;
   - any decision that could reasonably go another way, with your recommendation;
   - the questions that still matter.
   For several items (a mods batch, several reports) give ONE short block per item
   (issue, cause + evidence, fix, anything the user must know), then one file list.
   **Then STOP and wait for the user's yes — ALWAYS, even for a one-line fix.** This applies
   in every permission mode, including Auto. Plan mode's own private plan file is fine, but
   the full plan must also be in the chat. Never write a plan file inside the repo.
   Not gated: answering a question, a read-only investigation, or a step the user has
   explicitly told you to just do in the same message.
4. **Do** — implement the approved plan in one pass, then rebuild (§6), then commit and push (§7).
   **Hand-off to the Sonnet implementer:** when the approved work is more than a couple of
   small edits in one file, delegate it to the `implementer` subagent (it runs on Sonnet to
   save the user's Opus limits). Give it a complete brief: the approved plan item by item,
   the exact files and functions, the relevant facts you found (with file:line), what must
   NOT change, whether a rebuild is needed, the commit message and the Co-Authored-By line.
   When it returns, review its work yourself — read `git diff` of its commit and the build
   RESULT line — fix or re-delegate anything wrong, then write the closing message. If it
   stopped on something unexpected, bring that question to the user. Small fixes (a couple
   of edits in one file) you do yourself. Always tell the user which route you took.
   **Helpers (user mandate 2026-12-19):** `implementer` (edits, build, commit),
   `harness-runner` (writes/runs/watches the harness, reads every result and screenshot),
   `investigator` (read-only digging). The user never switches this chat's model or thinking
   level: any job a cheaper model or lower thinking level does just as well goes to a helper.
   Continue a helper (SendMessage) for follow-up work on the same topic instead of starting
   a new one — but ONLY while it is under ~35 steps and ~100k average context; past that (or
   when it hands back a "size limit" summary) start a fresh helper with that summary as its
   brief. Opus plans, diagnoses, reviews by diff and talks to the user — it never
   babysits a build, harness or log.
5. **Done** — the closing message (§8).

**Fix what you find — always (user mandate 2026-12-20):** any issue you notice during ANY task
— a bug, a stale or out-of-sync file, a wrong label, a broken thumbnail, a misleading log line —
is fixed in the SAME conversation, whether or not it belongs to the task (the same rule as the
harness's "fix what it finds"). No separate plan gate for these: fold them into the current
work (or a follow-up helper run), and list each one in the closing message (what, why, fix).
Still ask first for: user-owned thresholds (stall/boot timeouts, VRAM or price limits), money/
billing, hiding or blacklisting a model, and unsettled product choices — name the issue and
your recommendation in the same question round. Never: Kilo files, `Mods_to_make.md`, the
read-only MST folder, or anything else §3 forbids.

## 2a. Speed: background and parallel (user mandate 2026-12-13)

- **Anything that may take more than a few seconds runs in the background**
  (`run_in_background: true`): builds, the harness, long scripts, downloads, big searches.
  Whenever a background option exists, use it. Wait for the completion notification — never
  sleep or poll.
- **While it runs, keep working** on whatever does not depend on it (reading, preparing the
  next edits, writing the brief, checking other files).
- **Batch independent actions into one step** — several reads, searches or checks at once;
  independent edits to different files in one message. Hand independent workstreams to
  helpers in parallel (for example: the implementer builds code while you edit rule files).
- **Stay sequential only where order matters:** an edit that depends on what a read shows,
  two edits to the same file, git commits (one at a time), and anything after the build
  that needs its result.

A user's correction of something you SAID is not a request to change behaviour. A new
user-visible behaviour is only added after the user approved it in a plan.

## 3. Safety rules (non-negotiable)

- **$0 idle cost.** Pods never bill unattended once the app is closed: every pod (parked
  ones included) is terminated when a session ends (window close, crash, shutdown). During a
  session, when the park setting is on, the app parks pods instead of deleting them; with it
  off it terminates as before. Pods that failed to boot, can't be parked, or are LoRA training
  pods are terminated (user decision 2026-12-21). Anything that could leave a pod running
  unattended is a bug.
- **Money is read-only.** No code that adds funds, changes billing or touches payment on
  any service. Balance is display-only.
- **Stall thresholds belong to the user.** Never change, add or remove a stall/boot
  timeout or any new rule that can kill a pod early. Add diagnostics and warnings only;
  propose any threshold change and let the user apply it. (Details: pods rule file.)
- **Never blacklist or hide a model without the user's explicit permission.** A dead URL
  is a data problem: repair it, warn loudly, never hide the model or refuse a launch.
- **No spending, no tests on your own.** Never launch a pod, run the harness
  (`scripts/test/run.py`), `scripts/e2e_test.py` or anything that creates a RunPod pod
  unless the user asks. **When the user asks to run the harness — in any wording, including
  inside a plan approval — that IS the approval, paid cases included: run it right away
  (`/harness` procedure), no extra question.**
- **Keep a harness run going; never restart it for a recoverable problem (user mandate
  2026-12-23).** When a run stalls or fails in a way that a live instruction or command can fix
  (an AI refusal or no plan → new AI session on the ladder; a sold-out GPU → allow the fallback
  card; a slow step → keep watching), steer the SAME run and reuse its running or parked pod. Stop the
  whole run ONLY when it is truly unrecoverable (the app crashed and can't come back, a pod is
  billing with no way to control it, a money/safety rule is at risk). Every harness-runner
  brief says "recover in the same run; stop only if unrecoverable", never "stop at the first
  sign of trouble".
- **Leave the app alone.** The build script opens the app on purpose for the user — never
  close or kill it to commit, verify or tidy up. Only the harness restarts it (by design).
- **Never close or kill the running app while a pod is up** — its exit failsafe
  terminates the paid session. `scripts\build_exe.bat` kills the app, so check first.
- **Secrets never get committed or logged.** Never commit `.env`; only `.env.example`. Pass
  secrets via env vars; redact logged API errors. If a secret reaches a log, clear the log
  and tell the user to rotate the key.
- **`dist\` holds the user's LIVE data** (`.env`, `recipe_library.json`,
  `model_tracking.json`, `custom_node_registry.json`, the live `assistant_guidelines.md` /
  `assistant_knowledge.md` / `prompt_template.md`, `gallery_favorites.json`,
  `Reports_to_make.md`, `outputs/`, downloads). Never delete the `dist\` folder, never
  overwrite a live file with its template, never commit anything under `dist\`.
- **Never damage the user's live text files (user mandate 2026-12-22, after every report
  vanished from the Reports panel):** edit `dist\Reports_to_make.md` and other live `dist\`
  text files only with the Edit tool or Python reading AND writing UTF-8 — never PowerShell
  `Get-Content`/`Set-Content`/`Out-File` or any tool that re-encodes (it turned every "—"
  into "â€”" and the app could no longer read the headings). Before editing, copy the file to
  `dist\reports-backups\`; after editing, count the reports with
  `backend.reports_store.parse_reports` and confirm the count did not drop and no "â€" appears.
  Every helper brief that touches a `dist\` text file repeats this rule.
- **`Mods_to_make.md` is the user's only.** Read it, never edit it.
- **`C:\Users\epicv\Documents\MST` is READ-ONLY** (user decision 2026-12-17): read it as a
  reference when useful; never edit, write, move or delete anything there (settings.json
  blocks Edit/Write).
- **Commit only your own files** — stage explicit paths, never `git add -A` / `git add .`;
  other sessions or the user may have uncommitted work in the same files. If a file you
  must commit holds someone else's uncommitted change, ask before committing it.
- **Ignore the fast-boot / pre-built image / saved-models (network volume) options** in
  every conversation, harness or not: do not suggest them, test them, switch them on, or
  design around them — unless the user explicitly brings them up.
- **Never invent external identifiers** (URLs, model filenames, API fields, data-center
  ids, image tags). Verify against the live service or its own error/catalog first. A
  claim in a hand-off paragraph is a guess until verified.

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
- After an edit that touches a condition, guard, loop or try-block, run `git diff <file>`
  and read the hunk: a substring edit can silently drop the wrapper around it.
- An anchor must be unique — never anchor on a lone `]`, `}` or a one-statement line that
  may exist in another function; include a neighbouring line and confirm where it landed.
- Insert new module-level Python functions at true module level, never between class
  methods; after a structural edit confirm the structure compiles (`ast.parse`/py_compile).
- After removing a definition, search for its remaining uses.
- When a function's return shape or a payload changes, update every caller (frontend and
  backend) in the same task; make frontend consumers defensive.
- Quote-heavy or multi-line Python goes in a temp `.py` in the scratchpad, run with
  `.\venv\Scripts\python.exe`; delete it after. All pip installs use the venv python.
- A syntax check runs automatically after every `.py`/`.js` edit (a hook); fix any error
  it reports before moving on.
- Feature-specific rules, verified facts and known traps load AUTOMATICALLY from
  `.claude/rules/` when you open that feature's files. Follow them. Deeper history is in
  `LESSONS.md` (read-only reference for Claude; KNOWN PROJECT FACTS and POST-MORTEMS).
- **NO EXAMPLES anywhere in the app AI's instructions** (user mandate 2026-12-21): no sample
  palettes, prompts, settings, lighting, scenes, values or format samples in Tier-0, fetchers,
  knowledge, guidelines, the prompt template or prompt text in code. They cause anchoring bias.
  State every requirement as a plain rule. Technical facts (model filenames) are not examples.
- AI-behaviour problems (the app's built-in assistant) are fixed through its instructions
  FIRST, never with new app-side guards that second-guess the AI (see the ai-instructions
  rule file).

## 6. The rebuild gate

The user runs the packaged exe, not the source. After ANY change to `backend/`,
`frontend/`, `workflows/` or anything bundled, rebuild ONCE, after the last edit, and say
the result in the closing message. Use the `/build` procedure (`.claude/commands/build.md`).
Rule-file-only changes (this file, `.claude/`, `AGENTS.md`, `.gitignore`) need no rebuild.

## 7. Commit and push

After every change: stage the explicit paths you changed, check nothing secret is staged
(`git status`), commit with a short imperative message plus the required Co-Authored-By
line, and `git push origin main`. Remote: `https://github.com/VivekIly/comfy-runpod-dashboard.git`.
Never stage `Mods_to_make.md` or anything in `dist\`. If the user has not verified the
change yet, say "pending user verification" in the message. Report a push failure plainly.

## 8. The closing message

Short and plain:
- what was wrong and why (one or two sentences);
- what changed (a short list of files, one line each);
- how you checked it (syntax checks, build result — "exe rebuilt OK" — marker check);
- **a simple test the user does in the app** to see the change works: what to do and what
  they should see. As many steps as the change really needs, no more. Do every step you
  can do yourself (closing processes, putting text on the clipboard, preparing files) —
  hand over only what needs a human (looking, judging, clicking in the app, logging in).
  **Test the finished app (user mandate 2026-12-22):** every test suggested after a fix or
  change — to the user or in the harness — covers ALL the features and changes in as few tests
  as possible, all working together the way the finished app uses them; never one test per
  feature for features that run together in real use.
  **Test prompts (user mandate 2026-12-21):** use the FEWEST prompts possible (one prompt may
  test several features) and make each as short and minimal as possible — no extra detail.
  Give each prompt word-for-word in its own code block (easy to copy), then list everything
  that prompt tests, INCLUDING every check on what it produces (files, gallery, logs, sound) —
  a prompt and all its results are ONE test. **When the test sends prompts to the app's AI and
  the change touches generation, the prompts are explicit adult prompts that test adult
  generation — never generic, non-sexual ones** (user mandate 2026-12-22; only when relevant). List separately only checks that cannot come
  from any test prompt or its results;
- an offer to run the harness on this conversation's changes (never run it unasked; when
  the user says yes, run it immediately per `/harness`).
- **"How this chat went"** — when the task changed any file, a short self-review (5–8 plain
  lines) made with the `/retro` procedure: run `node .claude/tools/retro_scorecard.js`, judge
  the numbers, name real misses, and RECORD the analysis and any new rules automatically with
  `node ai-learnings/record.js` (no approval needed — user decision 2026-12-19); say in one
  line which rules were added. Skip it for chats that only answered questions.
No token ledger, no cost report, no opening confirmation sentence.

## 9. Commands the user can type

- `/mods` — work through `Mods_to_make.md`.
- `/reports` — work through the Reports panel file `dist\Reports_to_make.md`.
- `/build` — rebuild and verify the exe.
- `/harness` — test exactly this conversation's changes with the harness (creates the
  cases needed; runs at once, paid cases included).
- `/newchat` — write the paste-ready paragraph, ALWAYS a full hand-off file in
  `%TEMP%\crd_handoff\` (any task size; the next chat reads then deletes it), and a
  Suggested task pointing to that file; then stop work. Multi-chat features do this at the
  end of every implementation chat.
- `/retro` — review how well this chat followed the speed and safety rules.
- `/switchcoders` — stop work and write the paste-ready paragraph that hands the task to
  Antigravity (it follows only its own rules; this chat's specific behaviours travel in
  the paragraph).

If the user uses the matching words without the slash ("check the mods file", "check my
reports"), follow the same command file. **"New Chat"** typed without the slash (or "new
chat", "start a new chat", or an unmistakable equivalent) always runs `/newchat` at once.
**Starting from a hand-off (user mandate 2026-12-24):** the FIRST message after reading a
hand-off restates its whole Decisions checklist as a numbered list (one line each, with its
owner) before any work, so the user can catch anything missing; the closing message marks
every item done / running / handed on (with its Suggested task). Nothing is dropped silently.
**Claude may start the hand-off itself** (user mandate 2026-12-22): at a natural junction
(item committed and pushed), on the size warning, or when context grows large, write the
hand-off paragraph + file + Suggested task (always all three; using them is the user's choice) unprompted — see `/newchat` step 3d. The
user can still keep going in this chat.
**Chat size warning:** a hook warns (to you and the user) once this chat passes 50 AI steps,
~150k context on one step or ~100k average. Say so in one line, finish the current task, and
recommend New Chat — never start another task in the same chat.
**"Switch coders"** (or "switch to Antigravity", or an unmistakable equivalent) always runs
`/switchcoders` at once.

## 10. Experiment analysis

When asked to analyse an experiment, answer ALL of these with evidence: (1) did it run
smoothly and properly — every job carried its intended stack, seed and settings, none fell
back to defaults; (2) was the design good; (3) did the AI analyse the results well; (4)
were the results tracked properly and thoroughly; (5) will the tracked results make the
future agent design prompts and images that match the finding; plus whether the overall
goal was met — a valid, recorded, usable finding.

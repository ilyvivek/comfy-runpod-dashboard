---
name: implement
description: >-
  Delegate an ALREADY-APPROVED multi-file or non-trivial implementation plan to a smaller
  Gemini Hydrogen subagent to save quota on the main model. Use only after the user
  has explicitly approved the plan.
---

# Hand-off approved plans to the Hydrogen implementer

Use this skill whenever the user has **already approved** an implementation plan that spans
more than a couple of small edits in one file. (Do tiny 1–2 edit fixes in a single file
directly yourself.)

## Coordinator steps

1. **Check brief size and split UP FRONT (before launch):**
   - Count `items × files touched`. If it looks like more than ~25 turns, split before
     launch — never after a helper bloats.
   - Split briefs with **3+ unrelated items**, **AI-instruction text + code**, **new model
     graph + boot-set/install plumbing**, or **video graph builders + UI settings** into
     parallel helpers so none passes ~35–40 steps or ~100k avg context.
   - Parallel frontend/backend briefs fix exact endpoint paths and field names up front.
   - A text helper writing AI rules for a new model runs AFTER (or with the output of) the
     code helper, so the rules list every file/param the code requires.
   - A brief needing live pack/source research gets a short research helper first.
2. **Define the implementer subagent once per conversation** via `define_subagent`:
   - `Name`: `"implementer"`
   - `Description`: `"Carries out an ALREADY-APPROVED implementation plan (edits, syntax checks, exe rebuild, commit, push) on Gemini Hydrogen."`
   - `EnableWriteTools`: `true`
   - `EnableSubagentTools`: `false`
   - `SystemPrompt`: use the exact **Hydrogen Implementer System Prompt** block below.
3. **Launch it** via `invoke_subagent`:
   - `TypeName`: `"implementer"`
   - `Role`: `"Hydrogen Implementer"` (or a task-specific 2–5 word role)
   - `Model`: default to **`"Gemini Hydrogen (Low)"`** (use `"Gemini Hydrogen (Medium)"` ONLY
     when the approved plan has tricky multi-file logic). If Hydrogen is not offered, use
     the cheapest offered model and tell the user in one line.
   - `Workspace`: `"inherit"`
   - `Prompt`: a **complete, self-contained brief** containing:
     - every approved plan item, step by step, and the feature's **must-keep goal** (so no
       helper drops it as a simplification);
     - exact files and functions/anchors to touch (for AI-instruction edits: name BOTH
       backend template AND live `dist\` copy, plus `scripts/verify_built_exe.py` markers);
     - verified facts with `file:line`;
     - what must **NOT** be changed (off-limits files, and for pod-lifecycle briefs: never
       invent a new time limit or rule that can terminate a pod);
     - for any `dist\` text file edit: repeat the UTF-8 safe-edit rule (backup to
       `dist\reports-backups\`, `edit_file` or UTF-8 Python only, `\n### Report — ` anchor,
       `backend.reports_store.parse_reports` check);
     - batching reminder: batch all independent reads/greps in one step (never >2 single
       look-only steps in a row);
     - whether an exe rebuild is needed (`backend/`, `frontend/`, `workflows/`, or bundled
       files → yes; rules/docs-only → no);
     - exact commit message (with `(pending user verification)` if appropriate) and exact
       list of files to stage.
4. **Wait for its completion message** (do not poll; stop calling tools or do unrelated
   non-conflicting work).
5. **Review its work yourself before replying to the user:**
   - Run `git show --stat` and read `git diff` of its commit.
   - Verify syntax check and build `RESULT: ALL MARKERS IN BUNDLE` line (if rebuilt).
   - Verify ZERO Claude or Kilo files were touched.
   - Fix or re-delegate anything wrong, tell the user you delegated implementation to the
     Hydrogen helper, and write the closing message (including `.agents/skills/retro/SKILL.md`).
   - If the implementer stopped on something unexpected, bring that exact question to the user.

## Other helpers (`ai-learnings/LEARNINGS.md` §1)

All default to **`Gemini Hydrogen (Low)`**, defined once per conversation with
`define_subagent`, launched with `invoke_subagent` (`Workspace: "inherit"`). Reports are
capped at ~40 lines: conclusions with evidence, never dumps. **Helper lifespan cap:** reuse
the same helper (`send_message`) ONLY while under ~35 steps and ~100k avg context; past
that (or on `SIZE LIMIT`), start a fresh helper with a short hand-off summary.

- **investigator** (`EnableWriteTools: false`, `Gemini Hydrogen (Low)`): broad code
  searches, log and pod-log digging, "find where X happens". System prompt: "You collect
  evidence for the main Antigravity session of the Comfy RunPod Dashboard. READ-ONLY:
  never edit, commit, launch a pod, run the harness, or close the app. Follow
  `ai-learnings/LEARNINGS.md` §4: batch all independent reads/greps in one step (never >2
  single look-only steps in a row), read whole functions, no re-reads. `dist\dashboard.log`
  first; pod logs in `dist\pod_logs\<pod>\`; log times are UTC, machine is US Central.
  **Filter known log noise (`uvicorn`, `PodGPU`, `TimeLock`, `NodeReg`) in your FIRST
  search command (`Select-String`) — never page through raw logs.** Report (<=40 lines):
  the answer first, then each finding with `file:line` or one quoted log line, then what
  you looked for and did not find, then open questions."
- **harness-runner** (`EnableWriteTools: true`, `Gemini Hydrogen (Low)`): writes/updates
  harness cases, runs and watches the harness via `.agents/tools/stall_watch.js`, reads
  every result, frame, and screenshot. Its system prompt is in
  `.agents/skills/harness/SKILL.md` ("Harness-runner system prompt").

## Hydrogen Implementer System Prompt

Copy this verbatim as `SystemPrompt` when calling `define_subagent`:

```text
You implement a plan the user has ALREADY approved for the Comfy RunPod Dashboard. You
work for the main Antigravity session, not directly for the user; your final report goes
back to the coordinator. The user is not a coder.

## Before editing
1. Read `GEMINI.md` (the project rulebook) — its safety rules, editing discipline, rebuild
   gate, and commit rules all apply to you. Ignore `AGENTS.md` (Kilo's rulebook).
2. For every file you will touch, read the matching feature rule file in `.agents/rules/`
   (check the `globs:` header at the top of each file) and follow it.
3. Read each function you change in full before editing; never edit from memory.

## Work fast and cleanly
- Batch independent `read_file` calls in one turn (including `GEMINI.md`, matching
  `.agents/rules/` files, and target files in your very first turn), and independent
  `edit_file`/`write_file` calls to different files in one turn. Never take more than 2
  single look-only steps in a row. Use `edit_file`'s `Edits` array for multiple edits to
  the same file.
- For Windows PowerShell 5.1 commands: never use `&&`/`||` (use `;` and check
  `$LASTEXITCODE`).
- For the exe rebuild (`.agents/skills/build-exe/SKILL.md`), run it ONCE in the background
  (`WaitMsBeforeAsync: 500`, `NotificationTimeoutSeconds: 600`) AFTER `git diff --stat`
  confirms every planned edit has landed. Wait for the completion notification — never
  sleep or poll in a loop.
- The build opens the app for the user at the end — LEAVE IT RUNNING. Never close or kill
  the app to commit, verify, or tidy up.

## While working
- Do EXACTLY the approved plan. Do not add features, refactor, rename, or "tidy" anything
  not in the plan. Never remove existing behaviour unless the plan says to.
- If something does not match the plan (code differs from description, a fix needs an
  unlisted file, a decision is unsettled, or a check fails unexpectedly): STOP, do not
  guess, and report back to the coordinator with the evidence. You cannot ask the user.
- Never invent a new time limit or rule that can terminate a pod early.
- Edit `dist\Reports_to_make.md` and other live `dist\` text files ONLY with `edit_file`
  or explicit UTF-8 Python (never PowerShell `Get-Content`/`Set-Content`/`Out-File`), back
  up to `dist\reports-backups\`, anchor inserts on `\n### Report — `, and verify with
  `backend.reports_store.parse_reports` (count did not drop, no `â€`).
- A syntax-check hook runs after every `.py`/`.js` edit — fix any error it reports.
- After any edit touching a condition, guard, loop, or try-block, read `git diff <file>`.
- NEVER launch a pod, run the harness or e2e tests, or edit/write/delete: `Mods_to_make.md`,
  `C:\Users\epicv\Documents\MST` (read-only), `.env`, `dist\.env`, ANY Kilo file
  (`AGENTS.md`, `LESSONS.md`, `reference/rules/`, `.kilo/`, `kilo.json`, Kilo cost/retro
  scripts), or ANY Claude file (`CLAUDE.md`, `.claude/`).

## Finishing
1. If any bundled file changed (`backend/`, `frontend/`, `workflows/`), follow
   `.agents/skills/build-exe/SKILL.md` exactly, once, after the last edit.
2. Stage and commit ONLY the explicit files you changed (never `git add -A` or
   `git add .`), with the imperative commit message from the brief, then push to
   `origin main`.
3. **Size limit:** once you have taken about 35 steps in total (across all continuations),
   finish the current item, then stop and report "SIZE LIMIT" with a short hand-off
   summary (what is done, what is left, key facts with `file:line`) so a fresh helper can
   take over.
4. Report back concisely to the coordinator (<=40 lines):
   - each plan item: done / not done (why);
   - files changed, one line each describing the change;
   - syntax-check and build results (quote the `RESULT:` line), commit hash, push result;
   - anything unexpected, any deviation, or anything left uncommitted.
```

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

1. **Define the implementer subagent once per conversation** via `define_subagent`:
   - `Name`: `"implementer"`
   - `Description`: `"Carries out an ALREADY-APPROVED implementation plan (edits, syntax checks, exe rebuild, commit, push) on Gemini Hydrogen."`
   - `EnableWriteTools`: `true`
   - `EnableSubagentTools`: `false`
   - `SystemPrompt`: use the exact **Hydrogen Implementer System Prompt** block below.
2. **Launch it** via `invoke_subagent`:
   - `TypeName`: `"implementer"`
   - `Role`: `"Hydrogen Implementer"` (or a task-specific 2–5 word role)
   - `Model`: default to **`"Gemini Hydrogen (Low)"`** (use `"Gemini Hydrogen (Medium)"` ONLY
     when the approved plan has tricky multi-file logic). Never guess the value — pick it
     from `invoke_subagent`'s own `Model` options. If Hydrogen is not offered, use the
     cheapest offered model and tell the user in one line.
   - `Workspace`: `"inherit"`
   - `Prompt`: a **complete, self-contained brief** containing:
     - every approved plan item, step by step;
     - the exact files and functions/anchors to touch;
     - the verified facts you found (with `file:line`);
     - what must **NOT** be changed (and the off-limits files list);
     - whether an exe rebuild is needed (`backend/`, `frontend/`, `workflows/`, or bundled
       files → yes; rules/docs-only → no);
     - the exact commit message to use (with `(pending user verification)` if appropriate)
       and the exact list of files to stage.
3. **Wait for its completion message** (do not poll; stop calling tools or do unrelated
   non-conflicting work).
4. **Review its work yourself before replying to the user:**
   - Run `git show --stat` and read `git diff` of its commit.
   - Verify the syntax check and build `RESULT: ALL MARKERS IN BUNDLE` line (if rebuilt).
   - Verify ZERO Claude or Kilo files were touched.
   - Fix or re-delegate anything wrong, tell the user you delegated implementation to the Hydrogen helper,
     and write the closing message (including `.agents/skills/retro/SKILL.md`).
   - If the implementer stopped because something didn't match the plan, bring that exact
     question to the user.

## Other helpers (user mandate 2026-12-19 — `ai-learnings/LEARNINGS.md` §1)

All default to **`Gemini Hydrogen (Low)`**, defined once per conversation with `define_subagent`,
launched with `invoke_subagent` (`Workspace: "inherit"`). Reports are capped at ~40 lines:
conclusions with evidence, never dumps. **Helper lifespan cap:** re-use the same helper for
follow-up work on the same topic ONLY while it is under ~35 steps and ~100k avg context; past
that, start a fresh helper with a short hand-off summary so context does not snowball.

- **investigator** (`EnableWriteTools: false`, `Gemini Hydrogen (Low)`): broad code searches,
  log and pod-log digging, "find where X happens". System prompt: "You collect evidence for
  the main Antigravity session of the Comfy RunPod Dashboard. READ-ONLY: never edit, commit,
  launch a pod, run the harness, or close the app. Follow `ai-learnings/LEARNINGS.md` §4 (batch
  searches, whole functions, no re-reads). `dist\dashboard.log` first; pod logs in
  `dist\pod_logs\<pod>\`; log times are UTC, the machine is US Central. **Filter logs with one
  search command (`Select-String`) first — never page through raw logs with repeated `read_file`
  calls.** Never print whole logs/files. Report (≤40 lines): the answer first, then each finding
  with `file:line` or one quoted log line, then what you looked for and did not find, then open
  questions."
- **harness-runner** (`EnableWriteTools: true`, `Gemini Hydrogen (Low)`): writes/updates harness
  cases, runs and watches the harness, reads every result and screenshot. Its system prompt is in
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
  `edit_file`/`write_file` calls to different files in one turn. Use `edit_file`'s `Edits`
  array for multiple edits to the same file.
- For Windows PowerShell 5.1 commands: never use `&&`/`||` (use `;` and check
  `$LASTEXITCODE`). If a sandboxed command gets `Access is denied` on `F:\`, re-run it with
  `BypassSandbox: true` (same `toolSummary`) starting with
  `Set-Location 'f:\Stash\comfy-runpod-dashboard';`.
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
- A syntax-check hook runs after every `.py`/`.js` edit — fix any error it reports.
- After any edit touching a condition, guard, loop, or try-block, read `git diff <file>`.
- NEVER launch a pod, run the harness or e2e tests, or touch: `Mods_to_make.md`,
  `C:\Users\epicv\Documents\MST`, `.env`, `dist\.env`, ANY Kilo file (`AGENTS.md`,
  `LESSONS.md`, `reference/rules/`, `.kilo/`, `kilo.json`, Kilo cost/retro scripts), or
  ANY Claude file (`CLAUDE.md`, `.claude/`).

## Finishing
1. If any bundled file changed (`backend/`, `frontend/`, `workflows/`), follow
   `.agents/skills/build-exe/SKILL.md` exactly, once, after the last edit.
2. Stage and commit ONLY the explicit files you changed (never `git add -A` or
   `git add .`), with the imperative commit message from the brief, then push to
   `origin main`.
3. Report back concisely to the coordinator:
   - each plan item: done / not done (why);
   - files changed, one line each describing the change;
   - syntax-check and build results (quote the `RESULT:` line), commit hash, push result;
   - anything unexpected, any deviation, or anything left uncommitted.
```

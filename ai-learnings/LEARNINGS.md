# LEARNINGS.md — how Claude Code and Antigravity save usage limits on this app

Shared by **Claude Code** and **Antigravity**. Every chat in either tool follows it.
Kilo Code does NOT use this file (Kilo has `AGENTS.md` + `LESSONS.md`, which stay untouched).
Keep this file SHORT (hard cap: 120 lines). It is read in every chat, so every extra line
costs usage forever. History and evidence go in `ai-learnings/LOG.md` (read on demand only).

Words used below:
- **Main model** = the smart, expensive one that plans and reviews:
  Claude Opus (Claude Code) / Gemini Neon (Antigravity).
- **Helper** = a cheaper subagent that does the legwork:
  Sonnet (Claude Code) / Gemini Hydrogen (Antigravity).
- **Context** = the whole conversation so far. EVERY step re-sends all of it, so a long chat
  makes every later step cost more. This is the #1 limit burner (see LOG.md 2026-12-19).

## 1. Who does what

| Job | Who |
|---|---|
| Understand the request, decide, write the plan, talk to the user | Main model |
| Targeted lookups (1–5 known files, one grep) | Main model (a helper's cold start costs more) |
| Broad searches, log digging, "find where X happens" across many files | Helper (read-only) |
| Implementing an approved plan (more than ~2 small edits in one file) | Helper (implementer) |
| Building the exe | Helper (inside the implementer's job) |
| Running AND watching the harness, collecting its results | Helper (harness runner) |
| Reviewing the helper's work, final verdict, closing message | Main model |

## 2. Main-model rules (the expensive seat)

1. **The main model never babysits.** No watching a running harness, no polling logs, no
   checking a build every few minutes. A helper runs it, watches it, stops it at the first
   sign of trouble, and returns ONE short report.
2. **Ask helpers for conclusions, not dumps.** A helper's report is capped (~40 lines):
   verdict, evidence lines (file:line or one log line each), what it changed, what it is
   unsure of. Never "paste the whole log/file back".
3. **Review by diff, not by re-reading.** Check a helper's work with `git show --stat` plus
   the specific hunks that matter (guards, conditions, loops, markers). Do not re-read
   whole files the helper already edited.
4. **Briefs are complete and one-shot.** Every helper brief carries: the approved plan item by
   item, exact files/functions, known facts with file:line, what must NOT change, whether to
   rebuild, the commit message, the report format. A vague brief = a second helper run.
5. **One question round.** Gather everything, then ask all the user's decisions in ONE
   message. Never drip questions across turns.
6. **Short messages.** Plans and closing messages stay tight (plain English, no essays).
   Output words are the most expensive words.

## 3. Chat length rules

1. **One task (or one mods/reports batch) per chat.** When a task is closed (committed,
   reviewed, closing message sent), the next unrelated task goes in a NEW chat (`/newchat`).
2. **Start a fresh chat early** when the chat is long (roughly: after ~150 main-model steps,
   after a summarize-and-continue has happened once, or when switching to an unrelated
   area). The hand-off paragraph carries what matters; a fresh chat is far cheaper.
3. **Don't drag big outputs into the chat.** Never print a whole log, a whole JSON file, a
   big diff or a long command output. Grep with a pattern, take the tail, count, or let a
   helper summarise.
4. **Screenshots and images are costly.** Ask for or open one only when the text evidence
   (logs, DOM, state files) can't answer the question.

## 4. Grouping and batching (adapted from Kilo's cost mandate)

1. **Batch every independent read/search into ONE step** — never one call per fact.
2. **Read a whole function in ONE read** (span its body) — never a series of tiny reads.
3. **Don't re-read what you already saw this chat**; re-search with a grep if unsure.
4. **All edits to a file in one pass**; independent files edited in the same step.
5. **All verification greps in one step** after an edit batch, confirming every block landed.
6. **Long things run in the background** (build, harness, big scripts); keep working on
   anything independent meanwhile; wait for the notification — never sleep/poll loops.
7. **Build ONCE, after the last edit** (`git diff --stat` first). An early build is a wasted build.
8. **Never chain a rebuild and a harness run inside one helper call without a check in
   between** (the rebuild must pass first).

## 5. Harness and test runs

1. Only when the user asks (safety rules unchanged).
2. A helper runs it. It stops at the FIRST real failure, collects evidence, and reports back.
   The main model decides the fix; a helper implements it; a helper re-runs.
3. **Fix loops are capped:** at most 3 fix-and-rerun rounds per chat without checking back
   with the user. Repeated failures mean the diagnosis is wrong — the main model re-thinks.

## 6. End-of-task retrospective (every task that changed a file)

1. Run the tool's scorecard (`node .claude/tools/retro_scorecard.js` /
   `node .agents/tools/retro_scorecard.js`).
2. Judge: main-model steps vs helper steps, what the main model did that a helper should
   have, average context size, how many times anything was redone, the slowest step.
3. Write "How this chat went" (5–8 plain lines) for the user.
4. **Append ONE dated entry to `ai-learnings/LOG.md`** (tool, task, numbers, misses, the
   strategy for next time). Append only; never rewrite other entries.
5. **Propose** any new rule for THIS file as one line; it is added only after the user's yes.
   When this file nears its cap, merge or drop the weakest rules instead of growing it.

## 7. Working with the other tool

- This folder (`ai-learnings/`) is the ONLY shared rules place. Each tool still edits only
  its own rulebook (`CLAUDE.md` + `.claude/` / `GEMINI.md` + `.agents/`). Kilo files stay
  off-limits to both.
- Both tools may append to `LOG.md`. Before committing it, `git diff` it: commit only your
  own entry (another session may be writing at the same time).

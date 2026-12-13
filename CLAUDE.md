# Claude Code Tool Map (ALWAYS APPLY in Claude Code sessions)

`AGENTS.md` is auto-loaded by Claude Code and stays the ONE rulebook. It was written for
Roo, then Kilo (`.kilo/rules/00-kilo-tool-map.md` is the Kilo map; Kilo still uses it — do
not edit or remove any `.kilo/` file or `kilo.json`). This file is the Claude Code map: the
BEHAVIOUR every rule demands is unchanged, only the tool names and mechanics change. Do NOT
`@import` AGENTS.md here — it is already loaded and would load twice.

| Rule wording (Roo/Kilo) | Claude Code | Notes |
|---|---|---|
| `read` / `read_file` | `Read` | Renders `.png`/`.jpg` — the "AI CAN see images" rules apply. |
| `edit` / `apply_diff` | `Edit` | Atomic exact-string replacement, must match once — same discipline as AGENTS.md §6. Several edits = several `Edit` calls in ONE message. |
| `write` / `write_to_file` | `Write` | Whole-file write; Read the file first. |
| `grep` / `glob` | `Grep` / `Glob` | |
| `bash` | `PowerShell` tool (Windows PowerShell 5.1) or `Bash` (Git Bash) | Pick the syntax of the tool you call. |
| `background_process start/monitor` | `Bash`/`PowerShell` with `run_in_background: true` | You are re-invoked when it exits. No polling, no sleep, no ~30 s kill, no 120 s cap. Start ONE build only (rule 12.1 #38 still applies). This replaces the workarounds in 12.1 #13 and #19. |
| `task` | `Agent` | §22 harness runs in a fresh subagent; otherwise spawn only when the user asks. |
| `question` | `AskUserQuestion` | One consolidating question (§7). |
| `todowrite` | the todo/task list tool if offered | Same discipline. |
| plan agent / Architect mode | Plan mode (Shift+Tab) | See the plan-gate note below. |
| `attempt_completion` | the normal final message | |

## Differences that change behaviour

- **`$` is NOT stripped.** Rules 12.1 #5 and #8 describe a Kilo shell-wrapper bug. Claude's
  `PowerShell` tool keeps `$_`/`$var`, so inline PowerShell is fine. Still put quote-heavy or
  multi-line Python in a temp file (§16); use the session scratchpad, not `scripts/`.
- **Plan gate (§7a), user decision 2026-12-13:** Plan mode may keep its own private plan file
  (it lives in the user folder, never in the repo). The COMPLETE plan — findings, evidence,
  per-file changes, decisions, questions — must STILL be posted in the chat, then stop for
  approval. Never write a plan file inside the repo.
- **Model routing (§0 on-request check, §25.1) is Kilo-only.** In Claude Code the model is
  chosen with `/model`; never run `cheapest-model.ps1`/`model-probe.js` and never edit
  `kilo.json`/`.kilo/kilo.jsonc` for a Claude session.
- **Cost ledger (§25.3/§25.4), user decision 2026-12-13 — Pro/Max subscription:** there is no
  per-chat price. At close-out ASK the user for the token counts from `/usage` or `/cost`
  (never a price), pass `--cost 0`, and ALWAYS pass the model explicitly:
  `--model "Claude <name>" --modelid <claude model id> --provider anthropic`. The tracker
  refuses to auto-detect inside Claude Code (it would mislabel the entry with the Kilo model).
- **Memory:** `LESSONS.md` stays the only store of project facts, traps and lessons. Claude's
  auto-memory holds only user preferences — never a copy of a project fact.
- **Runtime enforcement:** `.claude/settings.json` denies edits to `Mods_to_make.md`, `.env`,
  `dist/.env` and the MST folder, and asks before editing `dist/assistant_guidelines.md`,
  `git add -A`, or a force-push. A denied call is the rule working — do not work around it.
- **Commit attribution:** add the Co-Authored-By line the harness supplies; §1 (commit + push
  after every change, explicit paths only) still applies.

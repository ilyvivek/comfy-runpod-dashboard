# Kilo Code Tool & Mode Map (ALWAYS APPLY)

This project's rules were originally written for Roo Code. They now live in
`.roo/rules/AGENTS.md`, which is injected by `kilo.json` and `.kilo/kilo.jsonc`
alongside this map. The MST rule files in `.roo/rules/` are reference-only and
are NOT injected; do not load them unless the user explicitly asks.

**This file is the translation table. When a rule names a Roo tool, use the Kilo
equivalent below. The BEHAVIOUR the rule demands is unchanged.**

| Roo Code | Kilo Code | Notes |
|---|---|---|
| `read_file` | `read` | Exact same read semantics. Renders `.png`/`.jpg` as an image attachment — the "THE AI CAN see images" mandate in §19.1 works identically. |
| `apply_diff` | `edit` | Kilo's `edit` is an EXACT string replacement: the search text must match 100%, character for character, including whitespace and markdown table cells. The `.roo/rules/AGENTS.md` §6 "never shorten a SEARCH block" mandate applies verbatim. **Kilo has no single multi-block diff call** — a Roo "one batched apply_diff with N blocks" becomes N `edit` calls issued **in the SAME turn** (parallel tool calls in one message), never one turn per block. |
| `execute_command` | `bash` | Windows PowerShell 5.1, same as Roo. |
| `background_process` | `background_process` | Kilo has the same tool. Use `start` for servers and watchers and `monitor` for builds and runs that finish on their own. Never rely on the shell's default 120 s cap for long work. |
| `list_files` | `glob` / `read` | `glob` for pattern searches, `read` a directory for its contents. |
| `search_file_content` | `grep` | Regex search, with `include` filters. |
| `write_to_file` | `write` (whole file) or `edit` (exact replacement) | Kilo has both tools. Use `write` for a new or fully rewritten file; use `edit` for a targeted change. |
| `ask_followup_question` | `question` | Use for the ONE consolidating question that `.roo/rules/AGENTS.md` §7's diagnosis step demands. |
| `new_task` | `task` | Same subagent delegation. |
| `switch_mode` | `tab` / `shift+tab`, or `/agents` to pick | Roo's `architect` mode = Kilo's **`plan`** agent. `code` = `code`, `ask` = `ask`, `debug` = `debug`. |
| `attempt_completion` | the normal final response | No separate tool. |
| `update_todo_list` | `todowrite` | Same discipline: one list, exactly one `in_progress` item, update in real time. |
| `fetch_instructions` | `read` the file when needed | The app's rules file and this tool map ARE already in context via the `instructions` array. The long model-routing procedure (`.kilo/rules/01-model-routing.md`) is NOT — read it on demand when a task needs it. |
| browser tooling | `webfetch` / `websearch` for the web; `scripts/recorder/` + CDP for the app | The rules' "browser" references are about **the app's own embedded browser and the recorder scripts** — not an agent browsing tool. Use the app's tooling as the rules describe. |

### Behavioural difference that matters: partial applies

Roo's `apply_diff` could apply SOME blocks of a multi-block diff and report
"unable to apply all diff parts" — which is the source of several recorded
lessons in `.roo/rules/LESSONS.md`. **Kilo's `edit` is atomic: one call either replaces the exact
search text or fails with "oldString not found".** The equivalent discipline is
therefore, and it is the SAME discipline the rules already teach:

- A failed `edit` = "the anchor did not match" → **re-search the current
  anchor** (never trust a remembered line number) and re-issue. This is the
  `.roo/rules/AGENTS.md` §6 "re-search the anchor" rule, unchanged.
- **After a multi-block batch, run ONE grep per file confirming every block
  landed** (`.roo/rules/AGENTS.md` §6, unchanged) — in Kilo this catches a block that was never
  issued, and it is still worth one request.
- A no-op replacement (search text identical to the replacement) is an ERROR in
  Kilo ("oldString and newString are identical"), not a silent complaint — if a
  block errors, check whether it was a no-op before re-reading the file (`.roo/rules/AGENTS.md` §6/§6a
  lesson: verify by grep, not by re-read).

### What Kilo adds on top of Roo (use it, it is free parity)

- **Snapshots / undo** — Kilo snapshots file changes, so an accidental edit is
  reversible with the session's undo. Roo's checkpoint equivalent.
- **Runtime-enforced permissions** — some Roo rules were honoured only by the
  model's discipline. Where a rule says "the AI MUST NEVER write X", it can now
  be enforced by the runtime; see `.roo/rules/AGENTS.md` §20 about `Mods_to_make.md`.
- **Subagents** — the `task` tool is the same delegation Roo had, with the same
  cost discipline (one brief per subtask, never a briefing you have to disprove).

### What Kilo cannot do (never claim otherwise)

- **The model picker in the interface is user-interactive.** The agent writes
  the model into the config and the USER selects it — see
  `.kilo/rules/01-model-routing.md` §2. Never state that a model was switched.
- The agent cannot read the user's screen or click the UI. For UI verification
  the app's own recorder/CDP scripts are the tool (§19).

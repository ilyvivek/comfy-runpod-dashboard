---
description: Review how well this chat followed the speed, usage-limit and safety rules, and record the learnings
argument-hint: "[optional: since when, e.g. the start of the last task]"
---

# /retro — how well did this chat follow the rules?

Also runs automatically at the end of every task that changed files (CLAUDE.md §8).
Write it for a NON-CODER: plain words, short lines, no jargon.

1. **Measure** (one command):
   `node .claude/tools/retro_scorecard.js` (add `--since <time the task started>` when the chat
   held several tasks), then `node .claude/tools/retro_scorecard.js --window 24h` for the
   rolling 24-hour picture (judge main chats against 40 steps / 100k average context and helpers
   against 35 steps / 100k). It reports batching, background use, foreground waits, builds,
   re-reading, the app, Kilo files, commits, harness runs, usage per model (Opus vs helpers,
   average context per step) and main-model jobs a helper should have done.
2. **Judge what the numbers cannot show** (follow `ai-learnings/LEARNINGS.md` §6):
   - Did the plan come before every edit, and did I wait for the user's yes?
   - Did Opus do anything a helper should have (harness, builds, log digging, broad searches,
     big implementations)? Were helper briefs complete, reports short, helpers continued
     instead of restarted?
   - Was the chat too long — main chat over 40 steps, 100k average or 150k latest context (one
     task per chat; fresh chat early)? Did any helper pass 35 steps or 100k average context, or run
     more than 3 sleep/wait/check calls instead of one background stall watcher?
   - Did I hand the user only what truly needed a human? Was the closing test right?
   - Did the harness test exactly this chat's changes?
   - Did anything need redoing? Why? What was the slowest step?
   A flagged number is not automatically a mistake (the scorecard's keyword matching can
   count a read that merely mentions "harness") — say which flags were real misses.
3. **Write the review — 5 to 8 short lines**, under a heading "How this chat went":
   one line per area that matters, each with the number behind it; the biggest saver for
   next time.
4. **Record it automatically (no approval needed — user decision 2026-12-19):** write the
   entry (task, the numbers, real misses, strategy for next time) to a temp file in the
   scratchpad, and any new rules (one per line; concrete trigger + action) to another, then:
   `node ai-learnings/record.js --tool claude --title "<task>" --entry <file> [--rules <file>]`.
   **Repeat-miss rule:** if `record.js` prints REPEAT MISS (the same miss in 2+ recent
   retros), you MUST add a concrete one-line rule for it to `ai-learnings/LEARNINGS.md` §8 in
   the same step (re-run `record.js` with `--rules`). Also glance at its 24h/7d budget lines
   and mention in the review if Claude's usage is running hot.
   If it says OVER CAP, merge or drop the weakest rules in `ai-learnings/LEARNINGS.md` now.
   Claude-only mechanics (tool names, commands) may also be tightened in Claude's own files
   (`CLAUDE.md`, `.claude/`) in the same step. Never a Kilo file. Say in one line which rules
   were added, then commit `ai-learnings/` (only your own LOG entry — `git diff` first).

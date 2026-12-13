---
description: Review how well this chat followed the speed and safety rules, and propose rule fixes
argument-hint: "[optional: since when, e.g. the start of the last task]"
---

# /retro — how well did this chat follow the rules?

Also runs automatically at the end of every task that changed files (CLAUDE.md §8).
Write it for a NON-CODER: plain words, short lines, no jargon.

1. **Measure** (one command):
   `node .claude/tools/retro_scorecard.js` (add `--since <time the task started>` when the chat
   held several tasks). It reads this chat's saved record and its helpers' records and reports
   batching, background use, foreground waits, builds, re-reading, the app, Kilo files,
   commits and harness runs.
2. **Judge what the numbers cannot show:**
   - Did the plan come before every edit, and did I wait for the user's yes?
   - Did I hand the user only what truly needed a human?
   - Was the closing test simple and right for the change?
   - Did the harness test exactly this chat's changes — nothing untested, nothing unrelated?
   - Did anything need redoing? Why?
   - What was the slowest step — could it have started earlier or run alongside other work?
   A flagged number is not automatically a mistake (some steps really must go one after
   another) — say which flags were real misses and which were fine.
3. **Write the review — 5 to 8 short lines**, under a heading "How this chat went":
   - one line per area that matters (good or bad), each with the number behind it;
   - the biggest time saver for next time, in plain words.
4. **Propose fixes:** for each real miss, one plain-English rule tweak and the Claude file it
   would go in (`CLAUDE.md`, `.claude/rules/`, `.claude/commands/`, `.claude/agents/`). Never a
   Kilo file. The tweak waits for the user's yes like any other change. No ledger, no history
   file — improvements live in the rules themselves.

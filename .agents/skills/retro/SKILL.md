---
name: retro
description: >-
  Measure and review how well this Antigravity chat followed the speed, batching, and safety
  rules, and propose Antigravity-only rule tweaks. Runs automatically at the end of every
  task that changed files, or whenever the user asks "how did this chat go" or types /retro.
---

# How well did this chat follow the rules?

Runs automatically at the end of every task that changed any file (`GEMINI.md` §8), or on
request. Write it for a NON-CODER: plain words, short lines, no jargon.

1. **Measure** (one command from the project root):
   ```powershell
   Set-Location 'f:\Stash\comfy-runpod-dashboard'; node .agents/tools/retro_scorecard.js; node .agents/tools/retro_scorecard.js --window 24h
   ```
   (Pass `--id <conversation-id>` to target a specific conversation, or `--since <ISO time>`
   when the chat held several tasks.) It reads Antigravity's saved conversation transcript
   (`transcript.jsonl`) and any subagent transcripts, reporting steps, batching, background
   use, foreground waits, builds, re-reading, app kills, protected Claude/Kilo file writes,
   commits, harness runs, **main vs. helper token breakdown & avg context, bloated helpers
   (>40 steps or >100k avg), timer-polling (>3 `schedule` calls), helper thinking tier**, and
   your rolling 24h Antigravity spend.
2. **Judge what the numbers cannot show:**
   - Did the plan come before every edit, and did I wait for the user's yes?
   - Did I delegate larger approved edits to the Hydrogen implementer when appropriate?
   - Did I hand the user only what truly needed a human?
   - Was the closing test simple and right for the change?
   - Did the harness test exactly this chat's changes — nothing untested, nothing unrelated?
   - Did any helper exceed 40 steps / 100k avg context, or poll (>3 sleep/wait/schedule
     calls instead of `.agents/tools/stall_watch.js`)?
   - Did anything need redoing? Why?
   - What was the slowest step — could it have started earlier or run alongside other work?
   A flagged number is not automatically a mistake (some steps genuinely must go one after
   another) — say which flags were real misses and which were fine.
3. **Write the review — 5 to 8 short lines**, under the heading **"How this chat went"**:
   - one line per area that matters (good or bad), each with the number behind it;
   - the biggest time saver for next time, in plain words.
4. **Record it automatically (no approval needed — user decision 2026-12-19):** also judge
   main vs helper work (did Gemini Neon do harness runs, builds, log digging or big
   implementations a Hydrogen Low helper should have done? did any helper exceed 40 steps or
   100k avg context? were `schedule` timers used to poll? was the main chat over 50 steps or
   100k avg context?). Write the entry (task, the numbers, real misses, strategy for next time)
   to a temp file in the conversation scratch folder, and any new rules (one per line; concrete
   trigger + action) to another, then run:
   `Set-Location 'f:\Stash\comfy-runpod-dashboard'; node ai-learnings/record.js --tool antigravity --title "<task>" --entry <file> [--rules <file>]`.
   **Repeat-miss rule:** if `record.js` flags any recurring miss (2+ times in recent retros),
   you MUST add a 1-line rule for it to `ai-learnings/LEARNINGS.md` §8 in the same step.
   Glance at `record.js`'s 24h/7d budget lines and mention in the review if Antigravity's
   usage is running hot. If it says OVER CAP (>300 lines), merge or drop the weakest rules
   in `ai-learnings/LEARNINGS.md` now. Antigravity-only mechanics may also be tightened in Antigravity's own files in the same
   step. **NEVER edit a Claude or Kilo file**, no cost ledger, no `LESSONS.md`. Say in one line
   which rules were added, then commit `ai-learnings/` (only your own LOG entry — `git diff`
   first).

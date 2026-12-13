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
   Set-Location 'f:\Stash\comfy-runpod-dashboard'; node .agents/tools/retro_scorecard.js
   ```
   (Pass `--id <conversation-id>` to target a specific conversation, or `--since <ISO time>`
   when the chat held several tasks.) It reads Antigravity's saved conversation transcript
   (`transcript.jsonl`) and any subagent transcripts, reporting steps, batching, background
   use, foreground waits, builds, re-reading, app kills, protected Claude/Kilo file writes,
   commits, harness runs, and logged token counts.
2. **Judge what the numbers cannot show:**
   - Did the plan come before every edit, and did I wait for the user's yes?
   - Did I delegate larger approved edits to the Flash implementer when appropriate?
   - Did I hand the user only what truly needed a human?
   - Was the closing test simple and right for the change?
   - Did the harness test exactly this chat's changes — nothing untested, nothing unrelated?
   - Did anything need redoing? Why?
   - What was the slowest step — could it have started earlier or run alongside other work?
   A flagged number is not automatically a mistake (some steps genuinely must go one after
   another) — say which flags were real misses and which were fine.
3. **Write the review — 5 to 8 short lines**, under the heading **"How this chat went"**:
   - one line per area that matters (good or bad), each with the number behind it;
   - the biggest time saver for next time, in plain words.
4. **Propose fixes (Antigravity files ONLY):** for each real miss, propose one plain-English
   rule tweak and the exact Antigravity file it would go in (`GEMINI.md`, `.agents/rules/`,
   `.agents/skills/`, `.agents/hooks.json`, `.agents/hooks/`, `.agents/tools/`). **NEVER
   propose editing a Claude or Kilo file.** Wait for the user's yes before applying any rule
   tweak. No manual cost ledger and no `LESSONS.md` edits — improvements live directly in
   Antigravity's rules.

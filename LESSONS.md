# LESSONS.md — dated lessons, the lessons index, and TOP TRAPS (this dashboard)

This file is the history of what this project learned the hard way. It belongs to the
Comfy RunPod Dashboard only. The Medical School Tutor lessons log
(`.roo/rules/01-mst-behavior-lessons.md`) is a different app's record and is NEVER read
from or appended to here.

It is NOT in the `instructions` array — not every task needs it. Open it on demand, and
always open the TOP TRAPS section before touching a feature that has a recorded trap
(`.roo/rules/AGENTS.md` §6a).

The close-out script (`node scripts/finish-retrospective.js`, §25.4) writes here in one
run: the dated entry at the bottom, one index line, the TOP TRAPS lines, and the ledger
entry. Append by hand only when the script cannot run.

## HOW TO WRITE AN ENTRY

Each dated entry carries: the round name, what shipped, what went well, what could have
been optimized (cost and speed), and the REAL MEASURE from the user's pasted usage block
(steps, input, cache-read, cache-write, output, reasoning, hit rate, dollars). Never
invent a number. A trap is written as one bold sentence in CAPITALS naming the failure and
the fix, with the date in parentheses — a future session must be able to act on it without
reading the whole entry.

### THE LESSONS INDEX (every dated entry, one line each
- **2026-11-02** - THE PART 2 MIGRATION CLOSE-OUT (ported the MST cost/quality behaviors into the dashboard's own rules; deleted six dead MST scripts; ignored the ledger backup))

<!-- The close-out script inserts each index line directly under this anchor. -->

### TOP TRAPS (the compact form of the lessons log
- **A DEAD MST SCRIPT LEFT IN THE DASHBOARD REPO IS A SECOND COPY OF A BEHAVIOR - delete it in the same task once the rules carry the behavior. (2026-11-02)**
- **VERIFY A HANDOFF GAP AGAINST THE LIVE FILE BEFORE ACTING - the tool-map dead-reference gap was already fixed when the work started. (2026-11-02)** — read this before touching a feature)

<!-- The close-out script inserts each new trap line directly under this anchor. -->

## DATED ENTRIES

<!-- The close-out script appends each dated entry at the end of this file. -->


## 2026-11-02 - THE PART 2 MIGRATION CLOSE-OUT

WHAT WENT WELL - COST: the gap list was verified in two batched calls; SPEED: one diff/status/read batch answered every open question; RECORDED LEARNINGS: sections 25.1-25.5 and 6a were read before acting. WHAT COULD HAVE BEEN OPTIMIZED - COST: the handoff repeated a tool-map gap already fixed in the working tree; SPEED: AGENTS.md was read in four slices instead of one; RECORDED LEARNINGS: the dead-reference note was stale, so verify against the live file first. MEASURE: pending - the user has not pasted a usage block; no numbers invented.

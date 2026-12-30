---
description: Work through the Reports panel file dist/Reports_to_make.md
disable-model-invocation: true
---

# /reports — the Reports panel file

The procedure is shared with Kilo and lives in `reference/rules/02-reports.md`. READ it
first and follow it (format, status tiers, allowed writes, open-reports round,
evidence-only verification pass, image reports, tracking, scope). Never edit that file.

Claude-specific differences:
- Ignore anything in it about the token/price ask, the cost ledger, the close-out script or
  the retrospective — Claude sessions have none of these.
- The plan still stops for the user's yes before any fix (CLAUDE.md §2).
- Screenshots named in a report (`Screenshot:` lines, files in `dist\reports\`) must be
  opened with Read — they render as images.

Load-bearing points, in case of doubt:
1. `dist\Reports_to_make.md` is user data — never commit or reformat it. The `Status:` line
   is the only line you change: `OPEN` → `PENDING VERIFICATION` in the SAME task that ships
   the fix (or `TRACKING` when the block says `Track After Fix: yes`). Re-read the file
   before ending to confirm no shipped report still says `OPEN`.
2. A verification pass is evidence-only: no code edits, no rebuild. `FIXED` needs hard proof
   in the log and the data; otherwise it stays `PENDING VERIFICATION`.
3. Only reports present at your FIRST read and in the approved plan are in scope; the file
   can change under you — never touch a block whose status changed meanwhile.
4. **Open-reports round: diagnose and plan at once** (never just list them and ask which).
   Investigate every in-scope `OPEN` report with evidence (skip `Brainstorm` ones with one
   line; treat `Refine` like bugs), post ONE plan with a short block per report, then stop.
5. Edit the file UTF-8-safe only and keep long-form tracking in sync (rule file
   `data-references-reports.md`).

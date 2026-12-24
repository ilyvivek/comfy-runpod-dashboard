---
name: reports-panel
description: >-
  Work through the in-app Reports panel file (dist\Reports_to_make.md) for open reports,
  evidence-only pending verification passes, or tracking verdicts. Use when the user says
  "check my reports", "open reports", "pending verification", "tracking reports",
  "Reports_to_make", or types /reports.
---

# Work through the Reports panel file

The shared reports procedure lives in `reference/rules/02-reports.md` (**read-only — never
edit that file**). Read it first and follow it (block format, status tiers, allowed writes,
open-reports round, evidence-only verification pass, image reports, tracking watch, and
scope boundary).

Antigravity-specific differences:
- Ignore anything in `reference/rules/02-reports.md` about Kilo's manual token/price ask,
  cost ledger, or close-out script — Antigravity uses `.agents/skills/retro/SKILL.md`
  instead.
- The plan still stops for the user's yes before any fix (`GEMINI.md` §2).
- Screenshots named in a report (`Screenshot:` lines, files in `dist\reports\`) must be
  opened with `read_file` — images render directly.

Load-bearing points, in case of doubt:
1. `dist\Reports_to_make.md` is live user data — never commit or reformat it. The `Status:`
   line is the ONLY line you change: `OPEN` → `PENDING VERIFICATION` in the SAME task that
   ships the fix (or `TRACKING` when the block says `Track After Fix: yes`). Re-read the
   file before ending to confirm no shipped report still says `OPEN`.
2. A verification pass is **evidence-only**: no code edits, no rebuild. `FIXED` needs hard
   proof in `dist\dashboard.log` (source runs: root `dashboard.log`) plus on-disk data;
   otherwise it stays `PENDING VERIFICATION`.
3. Only reports present at your FIRST read and included in the approved plan are in scope;
   the file can change while you work — never touch a block whose status changed meanwhile.
4. **UTF-8 safe edits only (user mandate 2026-12-22):** edit `dist\Reports_to_make.md` ONLY
   with `edit_file` or Python reading AND writing explicit UTF-8 — never PowerShell
   `Get-Content`/`Set-Content`/`Out-File` (re-encoding turned `"—"` into `"â€”"` and hid
   every report). Back up the file to `dist\reports-backups\` before editing. Anchor new
   inserts on `"\n### Report — "` (heading with dash), never bare `"### Report"`. After
   editing, run `backend.reports_store.parse_reports` to confirm the report count did not
   drop and no `"â€"` appears.
5. **Long-form tracking sync (2026-12-22):** any addition, decision, or status update to a
   long-form video/film report also updates `"Long-form video and films: overall tracking"`
   (`ALL ASPECTS` / `STATUS`) in the same edit pass.

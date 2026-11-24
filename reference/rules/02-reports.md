# The Reports workflow (read on demand)

This project has an in-app **Reports panel** (the flag button in the icon rail).
The user files bug reports and change requests there instead of editing files by
hand. The app writes the user's words into a dedicated reports file; a later
chat reads that file and works the reports. This file is the whole procedure.
Open it whenever the user names reports, or before touching a report block.

## Where everything lives

| Thing | Path |
|---|---|
| The reports file (user data) | `dist/Reports_to_make.md` — both source runs and the packaged exe, because `backend/data_paths.py` gives the app ONE store location |
| Attached screenshots | `dist/reports/` — served to the panel at `/reports/<file>` |
| Automatic previous copies | `dist/reports-backups/` |
| The store module (all disk writes) | `backend/reports_store.py` |
| The panel | rail flag button → `#view-reports` in `frontend/index.html`; the REPORTS PANEL module in `frontend/app.js`; styles at the end of `frontend/style.css` |
| The API | `GET /api/reports`, `POST /api/reports`, `POST /api/reports/update`, `POST /api/reports/delete`, `POST /api/reports/screenshot` in `backend/main.py` |

`Mods_to_make.md` is a DIFFERENT file and stays user-only (AGENTS.md §20). Never
merge the two, never write a report into the mods file, and never treat a report
as a mods "Now" item.

The reports file is gitignored and is the user's data. Read it when the user
asks; never commit it; never reformat it; never overwrite it with a template.

## The block format (contract)

The app writes one block per report, newest first, directly under `## Reports`.
A block is a heading line, its field lines, one blank line, then the user's
complaint text:

```
### Report — YYYY-MM-DD HH:MM:SS
Status: OPEN
Priority: Low | Medium | High
Tags: comma-separated tags
Title: the short title
Track After Fix: yes        (only when the user ticked it)
Screenshot: reports/<file>  (one line per attached image; may be several, may be absent)

<the user's complaint text, verbatim>
```

The heading line is the report's identity: the panel edits and deletes by an
exact heading match, so the app keeps headings unique (a second report inside
the same second gets a ` (2)` suffix). Never renumber or retime a heading.

Only `### Report` starts a new block. A block ends at the next `### Report` or
the next markdown heading. If a block ever carries two `Status:` lines the FIRST
one is the real status (the app warns about the duplicate and keeps the first).

## The triggers

* **"check my reports" / "the reports" / "open reports"** — read the file, then
  work the `Status: OPEN` blocks (the open-reports round below).
* **"check pending verification" / "the pending reports"** — the evidence-only
  verification pass below.
* **"tracking reports"** — read-only verdict pass for `Status: TRACKING`.
* **A report's title, time or content named in the user's own words** — that one
  report is the scope, even if it is old.
* **"Reports_to_make" / "the reports file"** — treat as "the reports".

## The status tiers

| Status | Meaning | Who moves it |
|---|---|---|
| `OPEN` | Filed, not worked on yet. | the app files it this way |
| `PENDING VERIFICATION` | The fix is implemented but not proved on the live app. | the AI, right after implementing |
| `FIXED` | Implemented AND proved with hard evidence on the live app. | the AI, only after a verification pass |
| `Verified Failure` | Implemented but the live app proves it still broken. | the AI, during a verification pass |
| `TRACKING` | A working feature under a long-term regression watch. | the AI when the user accepts tracking |
| `Suspended` | Deliberately ignored: no verification, no fixes. | the user (or the AI with the user's agreement) |

The panel colours these red, yellow, green, orange, blue and grey respectively,
so the user sees at a glance what still needs checking.

## The only writes the AI may make

1. **A report's `Status:` line**, and only the value on that line. The heading
   line above it is the unique anchor; the same status word appears many times
   in the file, so always edit the heading plus the status line together and
   never a bare status string.
2. **A tracking addendum appended after the user's complaint text** in the SAME
   block, when a tracked fix needs its long-term watch recorded. It never edits
   or replaces the user's words.
3. **Appended Verified-Failure evidence** in the SAME block, after the complaint
   text: the exact log lines, why it broke, and how it would be fixed.
4. **Appended brainstorm notes** in the SAME block, only when the user has
   approved a brainstorm and is not ready to implement yet.

Nothing else. Never touch the complaint text, the title, the tags, the priority,
the screenshot lines, `Track After Fix`, or any other block. Never reorder or
reformat the file. Never add a second `Status:` line.

## The open-reports round

1. **Scope first.** Read the whole `## Reports` section ONCE when the
   conversation starts and enumerate every `Status: OPEN` block. That list is
   the scope. A report that appears later is ignored (see the scope boundary).
2. **Skip Brainstorm reports unless asked.** Read them, mention their existence
   in one short line, and do not design or implement them unless the user asks.
   A `Refine` report is fixed like a bug — nothing is broken, it is a polish.
3. **Diagnose with evidence, then use the plan gate.** For each in-scope report
   post, in the chat: what was found with the evidence (log line, `file:line`,
   screenshot), what is broken and why in plain English, what will change file
   by file, what will deliberately NOT change, and the decisions that could have
   gone the other way. Then STOP for approval (AGENTS.md §7a) unless the user
   already said to just do it.
4. **Read before you touch.** For every feature a report names, follow the §6a
   trigger table and name the read-before-touching notes you read.
5. **Implement, then flip.** The moment a report's fix is implemented, change
   ONLY its `Status:` line to `PENDING VERIFICATION`. Never straight to
   `FIXED`. When the block carries `Track After Fix: yes`, set `TRACKING`
   instead and append the tracking addendum to the same block.
6. **Build and commit per this project's rules.** Rebuild once at the end
   (AGENTS.md §4) unless the user says not to (for example, a generation or a
   pod is running — then say the rebuild is deferred). Commit only the files you
   touched, never `git add -A`, and never commit `dist/` or the reports file.
7. **Report the outcome in the chat**: which reports were implemented, which
   remain, and any blocker.

The reports file is a specification, NOT a permission slip: a report that asks
for a new user-visible behavior still obeys AGENTS.md §14a, and a report that
asks to change a stall threshold is still forbidden (§5a).

## The Pending Verification pass (evidence only)

A verification pass makes NO code edits, NO app changes and NO rebuild. It is a
read-and-judge pass.

1. **Scope:** every `PENDING VERIFICATION` and `Verified Failure` block may be
   re-statused; every `TRACKING` block is read and evidence-checked but NEVER
   re-statused; `OPEN` and `FIXED` are out of scope; `Suspended` gets one short
   line in the chat and nothing else.
2. **Scan the live evidence:** `dist/dashboard.log` for the packaged app (the
   project-root `dashboard.log` for a source run), and the on-disk data files.
   Read the WHOLE log section for the runs in question, not a lucky line.
3. **Look for both sides:** positive evidence (the expected behavior happened,
   no errors) AND negative evidence (an error, the original symptom, a crash).
4. **Decide:**
   * Positive and no negative → `FIXED`.
   * Negative and it is the reported symptom → `Verified Failure`, with the
     exact log lines appended after the complaint text. Do NOT fix it; wait for
     the user's explicit ask.
   * Nothing either way (the flow was not exercised) → leave it
     `PENDING VERIFICATION` and say which test would produce the evidence.
5. **Never promote on a hunch.** "The code changed" is not evidence; "the log
   shows the expected behavior and the original symptom is absent" is.

## The tracking watch

`TRACKING` means a defined feature the user wants watched across sessions. For
every TRACKING block report one verdict with its evidence:

* **WORKING** — the log line or on-disk artifact that proves it.
* **NOT EXERCISED** — the feature was not run since the last check (not a
  failure).
* **BROKEN** — the exact evidence; recommend an open-reports round, and do not
  fix it in the verification pass.

A TRACKING status never becomes `FIXED`. Only the user closes it.

## New features and tracking

When a task implements a NEW user-visible behavior, the close ASKS whether the
user wants it tracked. If yes, append a NEW `Status: TRACKING` report (a
feature with no existing report gets its own; a fix that came from an existing
report gets the addendum inside that same block). The report states the goal,
what was built, every user-visible behavior, the load-bearing invariants, the
step-by-step verification with the expected result at each step, and what a
regression looks like.

That offer belongs in ONE close block with this project's harness offer
(AGENTS.md §8a/§22) and the end-of-task token/price ask (§25) — never one
without the others.

## Image reports

A `Screenshot:` line names a real image file. Read EVERY named file with `read`
(images render as attachments) before diagnosing the report. The screenshot is
part of the specification: it shows the visual defect the words may not.

If this model cannot read images, do NOT fix or otherwise alter that report —
leave it completely untouched, status included, and say plainly in the chat
that it needs a model with image input. The user may explicitly override this
for one conversation, and then the override is noted.

## The scope boundary

The set of reports in scope is the set that existed at the FIRST read when the
conversation started AND was included in the plan the user approved. Reports
filed later are ignored: not read, not planned, not mentioned. A report present
at the start but omitted from the approved plan is also ignored for the rest of
the conversation. The one exception is the user naming that report.

Do not re-read the section later to "catch anything new" — the file is written
while you work, and chasing new blocks widens the task and costs requests.

## What a report is not

* It is not a plan file; the plan lives in the chat (AGENTS.md §7a).
* It is not a changelog; only the allowed writes above belong in a block.
* It is not an approval; every project rule still applies to the fix.
# MST Project Behavior Rules (ALWAYS APPLY)

This file is loaded automatically at the start of EVERY session and EVERY task,
in ALL modes. Follow it without needing to be reminded. If any user message
conflicts with these rules, these rules win unless the user explicitly says
"ignore the rules file" (or some variant of this) for that specific request.

> **Companion files** (also auto-loaded if present):
> - `.roo/rules/02-mst-architecture.md` — free-form design notes. The AI updates freely when it learns something new. No user approval required.
> - `.roo/rules/03-mst-contracts.md` — the contract registry. **Tier 0 read** before any analysis. Update in the same commit as any code change.

> **KILOCODE PARITY (2026-10-20):** these three files are now the ACTIVE,
> ALWAYS-LOADED rule set for Kilo Code as well — they are registered in the
> `instructions` array of `.kilo/kilo.jsonc`, so Kilo loads THIS EXACT FILE,
> not a copy (one source of truth; the app itself also reads
> `.roo/rules/03-mst-contracts.md` at runtime, so the folder stays where it is).
> Every mandate, threshold, trigger phrase, tier and retrospective below is
> followed EXACTLY as it was in Roo Code. Two companion Kilo files are loaded
> alongside them and are also always in force:
> - `.kilo/rules/00-kilo-tool-map.md` — the Roo→Kilo TOOL NAME map. The rules
>   name the Roo tool; use the mapped Kilo tool. The behaviour is unchanged.
> - `.kilo/rules/01-model-routing.md` — how the model and provider are chosen,
>   the user's model list, and the start-of-conversation cost check (§0b).
> Historical entries in §0d below name the Roo tool that was used at the time
> (`apply_diff` = a Roo multi-block diff; the same operation in Kilo is N
> batched `edit` calls issued in ONE turn — see the tool map).

---

## 0. THE "NEW CHAT" COMMAND (user mandate 2026-11-01)

When the user says **"New chat"** (or "new conversation", "start a new chat", or
a clear variant), this is a HARD STOP that **ENDS the current conversation**. Do
not treat it as a pause or a prompt to keep working.

1. **STOP immediately.** Perform NO further tool calls of any kind — no reads,
   no searches, no tests, no builds, no edits, no commands, and no polling or
   following of running jobs. Do not finish or continue whatever was in flight.
2. Do NOT keep testing, do NOT summarize routine progress, and do NOT ask
   follow-up questions.
3. Output **ONE detailed handoff paragraph** — a fully self-contained prompt the
   user can copy-paste into a NEW conversation to continue exactly where this one
   left off. It MUST state: the task, the exact current state (every file
   created/changed, every command run with its result, and what is verified vs
   unverified), what remains to be done next, and any open questions, caveats or
   blockers. Make it detailed enough that a fresh AI with no memory of this
   conversation can resume without re-discovery.
4. The **ONLY** other thing allowed after that is the §0c token-count/price ask.
5. **Nothing else may be performed in this conversation afterwards.** The
   "New chat" command ends the conversation; it is not permission to continue.

---

## 0a. The user's personal scratch file (`mods_to_make.md`) + the Reports section

`mods_to_make.md` in the workspace root is the USER'S OWN reference file — a
scratchpad of things THEY want to change. It is NOT app code, NOT a plan file,
and NOT context for the AI. The AI MUST NOT read it, reference it, or treat it
as a source of truth unless the user explicitly asks. It is gitignored by
default (so `git add -A` never picks it up); whether to include it in a commit
is the USER'S call, not the AI's. (User mandate 2026-09-18.)

**THE AI IS READ-ONLY ON THIS FILE — BUT THE APP IS NOT (2026-10-11).** The AI
is NEVER allowed to add, remove, or modify the file's contents directly (not
even a typo or a reformat) — only the user changes it by hand. HOWEVER, the APP
now edits it FOR the user, through two features the user drives (user mandate
2026-10-11):
  * the **Mods editor** — a WYSIWYG panel (rail button "Mods to Make") that
    shows the whole file rendered as rich text and saves it back when the user
    saves/edits; and
  * the **Report panel** — the rail button "Report an issue" appends ONE
    complaint to the file's `## Reports` section (with an optional screenshot).
The app keeps a backup of the previous copy (`Documents/MST/mods-backups/`)
before every write, so nothing is ever lost. The AI itself still never writes
the file (except the single scoped `Status:` edit below) — it only READS it
when the user asks.

**THE PHRASE TRIGGERS (user mandate 2026-10-11).** When the user names this
file in a new chat, the AI must know exactly what to do:
  * **"Reports section of mods to make"** (or "the Reports section", "mods to
    make Reports", "check my reports", etc.) — the user is REPORTING BUGS. The
    AI MUST read the `## Reports` section, then FIX/IMPLEMENT every reported
    issue (each report is a defect to diagnose and resolve — a bug-fix task,
    not a wishlist). **READ THE WHOLE SECTION (2026-10-26):** OPEN reports sit
    among PENDING/TRACKING/FIXED blocks at ANY depth, the file is not strictly
    newest-first, and "reports" spans every age — enumerate ALL `Status: OPEN`
    lines (grep) among the reports that existed WHEN THIS CONVERSATION STARTED (see §0a.10) before planning, or the round must be re-planned mid-flight
    ("look at all the open reports regardless of how old", 2026-10-26). After IMPLEMENTING the fix for one, the AI MUST (this is
    the ONE allowed write on the file) flip that block's `Status: OPEN` line to
    `Status: PENDING VERIFICATION` — NEVER straight to `Status: FIXED`. A
    report only becomes FIXED after a LATER session has verified the LIVE app
    with hard, undoubtable evidence (see §0a.6). The AI must NEVER touch the
    complaint text or the screenshot reference.
  * **"Mods to make"** (or "mods to make", "mods", etc.) WITHOUT the word
    "Reports" — treat it EXACTLY like the old **"Now"** section: read the file's
    "Now/not working:" section and IMPLEMENT every change listed there.
  * If both are meant, the user will say so; otherwise the word "Reports"
    selects the bug-fix reading, and its absence selects the "Now" reading.
**BRAINSTORM REPORTS ARE SKIPPED UNLESS ASKED FOR (user mandate 2026-10-31).**
When the user asks to check or handle the open reports WITHOUT specifically
naming brainstorm reports (e.g. "open reports only", "check the open
reports"), the AI MUST ignore every report tagged `Brainstorm` and MUST NOT
design, brainstorm or implement them. It only mentions, in ONE short line,
that those brainstorm reports exist, so the user knows they can be looked
into if wanted. A brainstorm report is worked on ONLY when the user
explicitly asks for it (or names that report).

**THE `## Reports` FORMAT (contract).** The app writes one block per report,
NEWEST FIRST, at the TOP of the file (above "Now/not working:"):

    ## Reports

    ### Report — YYYY-MM-DD HH:MM
    Status: OPEN
    Priority: High
    Tags: Bug, UI/Visual
    Title: Short summary
    Track After Fix: yes
    Screenshot: reports/shot-YYYY-MM-DD-HHMMSS-xxxx.png
    Screenshot: reports/shot-YYYY-MM-DD-HHMMSS-yyyy.png

    <the user's complaint text>

The `Status:` line is one of `OPEN`, `PENDING VERIFICATION`, `FIXED`,
`Verified Failure`, `TRACKING` or `Suspended` (see §0a.6 + §0a.9). The app
shows it as a coloured tag: OPEN = RED, PENDING VERIFICATION = YELLOW,
FIXED = GREEN, Verified Failure = ORANGE, TRACKING = BLUE, Suspended = GREY.

Screenshots live in `Documents/MST/reports/` and are referenced by FILE NAME
only — markdown cannot embed images, so the AI reads the named file with
`read` when it needs to see the visual. **A report may carry SEVERAL
`Screenshot:` lines — read EVERY named file before diagnosing it.**

`Track After Fix: yes` is the report form's checkbox: after implementing that
fix the AI moves the report straight to `TRACKING` (never straight to
`PENDING VERIFICATION`) and adds the tracking addendum to the SAME report.

**WHAT THIS IS FOR (2026-10-11).** The user wanted a way to jot changes/bugs
INTO the app (not by hand-editing markdown) and have the AI pick them up in a
later chat. The Mods editor gives WYSIWYG editing (the app converts to/from
markdown via the same renderer My Notes uses); the Report panel gives a
one-click "file a bug, optionally with a screenshot" path. See
`.roo/rules/03-mst-contracts.md` (contract #137) for the IPC channels, and
`AI_HANDBOOK.md` for the file map.

### 0a.5 THE VERIFICATION-PARAGRAPH TRIGGER (user mandate 2026-10-17)

When the user types **"paragraph to confirm working"**, **"tracking paragraph"**,
**"verification paragraph"** — or anything clearly similar ("give me the
verification paragraph", "the long-term tracking paragraph", etc.) — the user is
asking for ONE detailed paragraph they can paste into the **"To confirm working"**
section of `mods_to_make.md`. The paragraph is written for the NEXT AI (not for
the user): it must be self-contained and list, in detail, EVERY feature/behavior
that was implemented in THIS conversation that a future session must verify still
works (the long-term regression checklist). Requirements:

1. **Directed to the next AI** — written as instructions a future session reads
   before touching the code ("Verify that …", "Check that …", "If X regresses,
   …").
2. **Exhaustive for the conversation's features** — every user-visible behavior
   and every load-bearing contract (IPC channel, prompt structure, marker text,
   status values, schedule math, file locations) that was added or changed.
3. **Concrete and checkable** — name the exact expected behavior, the exact
   marker/status/format strings where they matter, and how to verify each item
   (open the app, read the tracker doc, run the named guard case, check the
   ledger file).
4. **Plain but technical where needed** — this one artifact is exempt from the
   "no jargon" rule (it goes into the user's scratch file as the tracking spec),
   but every term must still be understandable.
5. Delivered IN THE CHAT as one paste-ready paragraph (not written into the file
   by the AI — the AI is read-only on `mods_to_make.md`; the USER pastes it).

---

### 0a.6 THE REPORT STATUS TIERS — OPEN → PENDING VERIFICATION → FIXED (user mandate, 2026-10-21)

A filed report has THREE states, and its `Status:` line says which one it is in:

| Status | What it means | Who moves it |
|---|---|---|
| `Status: OPEN` | Not worked on yet. | the app files it that way |
| `Status: PENDING VERIFICATION` | The fix is IMPLEMENTED in the app, but NOT yet proved on the LIVE app. | the AI, the moment it finishes implementing the fix (this is the ONE allowed write on the file) |
| `Status: FIXED` | The fix is implemented AND proved, with hard evidence, on the live app. | the AI, only after the verification pass below |

**THE RULES (follow them every time, in every conversation):**
1. **IMPLEMENT → PENDING VERIFICATION.** The moment you finish implementing the
   fix for a report, flip that block's `Status: OPEN` line to
   `Status: PENDING VERIFICATION`. NEVER flip it straight to FIXED — that is
   the exact bug this rule exists to prevent (a fix that COMPILES is not a fix
   that WORKS).
   **THE `Track After Fix: yes` OVERRIDE (user mandate 2026-10-31).** When the
   report block carries that line, flip it to `Status: TRACKING` instead (and
   append the tracking addendum to the SAME report). When the line is absent,
   the normal rule applies: offer to track it; without a yes, Pending
   Verification.
2. **VERIFY → FIXED.** On EVERY later session that reads the `## Reports`
   section, handle the PENDING VERIFICATION reports FIRST: verify each one
   against the LIVE app — the app's own log (`Documents/MST/mst-app.log`) plus
   the on-disk / on-screen evidence that the reported symptom is GONE. Only
   when you have HARD, UNDOUBTABLE evidence that the live app no longer shows
   the reported symptom may you promote the report to `Status: FIXED`.
   "The code changed" is NOT evidence. "The old log line still shows the bug" is
   NOT evidence. "After the fix, the log shows the expected behaviour AND the
   original symptom is absent" IS evidence.
3. **NO EVIDENCE → IT STAYS PENDING.** A pending report you cannot prove (the
   user has not run that flow yet, the log has no record of it) STAYS
   PENDING VERIFICATION. Say so in the chat and ask the user for the missing
   run. Never promote a report on a hunch.
4. **THE APP SHOWS THE TIER.** The Report panel's list shows the status as a
   coloured tag — OPEN = RED, PENDING VERIFICATION = YELLOW, FIXED = GREEN,
   Verified Failure = ORANGE, TRACKING = BLUE, Suspended = GREY (see the
   expanded table in §0a.9; the Mods editor colours the `Status:` line the
   same way) — so the user can see at a glance what still needs checking.
5. **NEVER TOUCH ANYTHING ELSE IN THE FILE.** Only a report's `Status:` line
   may be written — never the complaint text, never the screenshot reference,
   never the "Now/not working:" section.

### 0a.7 THE TRACKING STATUS TIER + THE IMAGE-REPORT RULE (user mandate, 2026-10-25)

1. **`Status: TRACKING` IS A FIFTH TIER — A LONG-TERM FEATURE WATCH** (report
   15:10, 2026-10-25). It means: the feature is implemented and WORKING, and
   the user wants it watched across sessions so a future regression is caught.
   A TRACKING report documents the feature's INTENT and HOW TO VERIFY it (the
   structure of the "Tested only scoring" and "App derived tracking" reports
   is the model). **A TRACKING report is NEVER promoted to `Status: FIXED`**
   — the log-check duty that promotes OPEN → PENDING VERIFICATION → FIXED does
   NOT apply: the AI may note in the chat that logs show the feature still
   working, but the status stays TRACKING until the USER says otherwise. The
   Report panel and the Mods editor render it blue, distinct from the
   verification tiers.
2. **IMPLEMENTATION-DUTY: ALWAYS OFFER TRACKING FOR A NEW FEATURE.** In the end
   of a task that implemented a NEW feature (a new behavior, a new surface, a
   new flow — not a bug fix to an existing one), the AI ASKS the user whether
   they want that feature tracked. If yes, the AI APPENDS a TRACKING report to
   the Reports section in the SAME conversation (via the app's report path /
   the usual file append, matching the report-block format, `Status: TRACKING`)
   describing the feature: what was built, the intention/goal, and step-by-step
   how the user can verify it still works later. This is the mechanism that
   turns "it worked once" into "watch it forever".
**THE THREE-PART CLOSE (user mandate 2026-10-26):** the tracking offer is ALWAYS
    presented as ONE close block WITH the §5 harness-run offer and the §0c
    end-of-task token/price ask — never one without the others, and never skipped
    because the feature "seems small". A completion that offers the harness and
    asks for the numbers but omits the tracking offer is INCOMPLETE (the
    2026-10-26 ledger-sync round closed that way and the user called it out; the
    TRACKING report was then created on request).
3. **WHEN THE FIX CAME FROM AN EXISTING REPORT, TRACK THAT SAME REPORT — THE
   TRACKING INFORMATION GOES INSIDE IT, NEVER IN A NEW REPORT (user mandate,
   2026-10-27).** The point-2 "APPEND a TRACKING report" applies ONLY when the
   feature under discussion has NO existing report block. When the tracking
   offer is accepted for a FIX that came from an EXISTING report (an OPEN /
   PENDING VERIFICATION / FIXED block that already documents the feature), the
   AI MUST NOT create a second report — it adds the tracking information INTO
   that same block as a `TRACKING ADDENDUM` section appended after the original
   complaint text, WITHOUT changing the original report: the complaint text, the
   `Status:` line and the screenshot reference all stay exactly as they were
   (the addendum is new content below the existing block fields, matching the
   report-block format). A NEW TRACKING report is created ONLY when no report
   for the feature exists. (The 2026-10-27 auto-slide-advance round created a
   separate 23:20 TRACKING report for a fix that came from report 17:21 — the
   user called it out: "if the fix that is being tracked came from an existing
   report, that same report should be the one that is tracked (and the tracking
   info added to that same report without changing the original report) instead
   of creating a new one. A new one should be created only if the respective
   report does not exist." The duplicate was collapsed into 17:21 and this rule
   written.)
4. **THE IMAGE-REPORT RULE (user mandate, 2026-10-25; extended 2026-10-31).**
   A report whose block carries a `Screenshot:` line contains IMAGE evidence
   that is part of the report's specification. **Read EVERY screenshot line on
   the report — a report may attach several images and all of them are
   evidence.** **If the active model cannot read image input, the
   AI MUST NOT fix or otherwise alter that report** — analysing it from the
   text alone risks misreading the very visual the user captured. The report is
   left completely untouched (status included) and the AI says so plainly in
   the chat: "report X carries a screenshot I cannot see this conversation, so
   I did not process it — it needs a model with image input." Only an
   image-capable model may fix/alter that report. **The ONE exception: the user
   explicitly says to proceed anyway for this conversation** (a per-conversation
   override, exactly as with §16.1 approvals) — in which case the AI still
   notes that the report has a screenshot it cannot see.

---

### 0a.8 THE BRAINSTORM + REFINE TAGS (user mandate, 2026-10-26)

The Reports panel tags include **Brainstorm** and **Refine** (alongside Bug, New Feature, Question, UI/Visual).

- **A report tagged `Brainstorm`** is an idea to EXPLORE, not a bug to fix. When the AI is pointed at a Brainstorm report (or the user files one), the AI MUST brainstorm it with the user EXTENSIVELY first — come up with ideas, explore creatively, and think hard about blind spots, enhancements, and quality-of-life upgrades. Keep going through the brainstorm until the user is happy with the design and ready to implement. If the user is NOT ready to implement yet, the AI MUST append the brainstormed ideas + design decisions INTO the report block itself (the one exception to the write-only-the-Status-line rule of section 0a.6, granted by this mandate) so a later session can revisit them without re-deriving everything. A Brainstorm report is implemented only after that brainstorm-and-approval loop.
- **A report tagged `Refine`** means nothing is broken — a behavior that works but needs a small adjustment or polish. Fix it like a bug (implement -> PENDING VERIFICATION), but the diagnosis says plainly 'nothing is broken; this is a polish change'.

When a session finishes a brainstorm the user approved AND implemented the feature in the same session, it flips the Brainstorm report to PENDING VERIFICATION like any other implemented report.

### 0a.9 THE PENDING VERIFICATION PROCEDURE (user mandate, 2026-10-26; scope extended 2026-10-31)

**THE NO-CODE RULE (user mandate, 2026-10-26): a PV check is EVIDENCE-ONLY.** The AI makes NO fixes, NO code changes, NO app edits, and runs NO rebuild during a Pending Verification check. Implementation + rebuilds belong to the OPEN-reports round, never the PV pass. The ONLY writes a PV check may make are (a) a report's `Status:` line and (b) the appended Verified-Failure evidence. A `Status: TRACKING` report is READ and EVIDENCE-CHECKED in the same pass but NEVER written - its status always stays `TRACKING` (item 7). If a PV report turns out broken, the AI does NOT fix it — it fires the `Verified Failure` status with the appended evidence and waits for the user's explicit ask.

When the user asks to check Pending Verification (PV) reports, the AI MUST:

1. **SCOPE: the PV reports PLUS the TRACKING reports (user mandate, 2026-10-31).** A "check the Pending Verification reports" request means the AI looks at EVERY report with `Status: PENDING VERIFICATION` or `Status: Verified Failure` (it may re-status these) AND EVERY report with `Status: TRACKING` (it MUST read and evidence-check these in the SAME pass, but NEVER re-status them - item 7). The OPEN / FIXED / Suspended reports stay out of scope (`Suspended` gets one chat line only, per item 6), and so does the file's other content. If the user wants the OPEN or FIXED reports handled, they will say so separately. (User mandates 2026-10-26 + 2026-10-31.)
2. **Scan the live app log** (`Documents/MST/mst-app.log`) and any on-disk evidence for EACH report with `Status: PENDING VERIFICATION` AND `Status: Verified Failure`.
3. **Look for BOTH positive AND negative evidence**:
   - **Positive evidence (working)**: log lines showing the expected behavior, successful operations, no error messages for the feature.
   - **Negative evidence (broken)**: log lines showing errors, failures, exceptions, or the original reported symptom still occurring.
4. **Update the status based on evidence**:
   - **Positive evidence found, NO negative evidence** → change `Status: PENDING VERIFICATION` to `Status: FIXED`.
   - **Negative evidence found (direct proof of failure)** → change `Status: PENDING VERIFICATION` to `Status: Verified Failure` (new tier). **Append** to the report block (do NOT modify original complaint): the exact log lines proving failure, why it broke (root cause if visible), and how to fix it. Do NOT fix it unless the user explicitly asks.
   - **No evidence either way** (feature not tested at all) → leave as `Status: PENDING VERIFICATION`. Say so in chat.
5. **Handle `Status: Verified Failure` reports**: on subsequent PV checks, re-verify. If still broken, inform the user. Do NOT fix unless explicitly asked.
6. **Handle `Status: Suspended` reports** (new tier): do nothing — no verification, no fixes. Only briefly mention in chat that suspended reports exist (no details).
7. **Handle the TRACKING reports (user mandate, 2026-10-31).** For EVERY report with `Status: TRACKING`, scan the same live evidence for BOTH sides and report the verdict in the chat: **WORKING** (with the log line / on-disk artifact that proves it), **NOT EXERCISED** (the feature was simply not run since the last check - not a failure), or **BROKEN** (with the exact evidence). A TRACKING report's `Status:` line NEVER changes - `TRACKING` is a permanent long-term watch and is never promoted to `FIXED` (§0a.7 rule 1). If a TRACKING feature is proven BROKEN, say so plainly in the chat with the evidence and RECOMMEND an OPEN-reports round; the PV pass still fixes nothing (the NO-CODE rule above).
8. **NEVER touch the complaint text or screenshot reference** - only the `Status:` line and the optional appended evidence for Verified Failure.

**THE EXPANDED REPORT STATUS TIERS (in order):**

| Status | What it means | Who moves it |
|---|---|---|
| `Status: OPEN` | Not worked on yet. | the app files it that way |
| `Status: PENDING VERIFICATION` | Fix implemented, NOT yet proved on live app. | AI after implementing fix |
| `Status: FIXED` | Fix implemented AND proved with hard evidence. | AI after verification pass |
| `Status: Verified Failure` | Fix implemented but PROVEN BROKEN on live app (log evidence). | AI during PV check |
| `Status: TRACKING` | Feature working; long-term regression watch. | AI when implementing new feature (user agrees) |
| `Status: Suspended` | Deliberately ignored; no verification or fixes. | User or AI (with user awareness) |

**COLOR TAGS (app renders):**
- OPEN = RED
- PENDING VERIFICATION = YELLOW
- FIXED = GREEN
- Verified Failure = ORANGE
- TRACKING = BLUE
- Suspended = GREY

**THE PV CHECK SEQUENCE (every session that reads the Reports section):**
1. Grep for `Status: PENDING VERIFICATION`, `Status: Verified Failure` AND `Status: TRACKING`. All three are read every pass; only the first two may be re-statused.
2. For each, search the log for the feature's keywords (topic name, error phrases, operation names).
3. Apply the evidence rules above.
4. Report findings in chat: which reports became FIXED, which became Verified Failure (with log excerpts), which remain PENDING (untested), which Verified Failure persist, AND for EVERY TRACKING report its verdict (WORKING / NOT EXERCISED / BROKEN) with the evidence.
5. If any Verified Failure reports still fail, inform the user explicitly.

---

### 0a.10 REPORTS FILED AFTER THE CONVERSATION STARTED ARE IGNORED (user mandate 2026-10-31)

The set of reports that are in scope for a conversation is the set that existed
WHEN THE CONVERSATION STARTED. The app keeps writing `mods_to_make.md` while the
AI works, so NEW report blocks can appear mid-conversation. They are **completely
ignored**: the AI does NOT read them, does NOT plan for them, does NOT handle
them, and does NOT even mention that they exist — unless the user explicitly
points at one in their own words.

Concretely:
- Take the report list from the FIRST read of the `## Reports` section in the
  conversation. That list is the whole scope.
- Do NOT re-read the section later "to catch anything new". A report that was
  not there at the start is not part of this conversation.
- The old "re-read right before the final commit" habit is SUPERSEDED (it was the
  2026-10-21 rule). A mid-session report is not a defect to fix, not a discovery
  to report, and not a reason to widen the task.
- The ONE exception is the user naming that report (its title, its time, or its
  content) and asking for it — then it is in scope from that moment.
- This does not change the PV/tracking duties for the reports that DID exist at
  the start, nor the status writes the AI is allowed to make on those.

WHY: the user wants the conversation to stay on the work they asked for. Surprise
reports appearing mid-round caused scope creep and wasted requests (2026-10-31:
four new reports were surfaced and none of them were part of the requested work).

---

## 0b. THE CONVERSATION COST & QUALITY MANDATE (user mandate 2026-10-17) — EMPHATIC AND PERMANENT

**THE THREE PRIORITIES, IN ORDER (user mandate 2026-10-26):** (1) **THE EDITS LAND EFFECTIVELY AND THOROUGHLY, PREVENTING REGRESSION** — always first; (2) **COST and the number of API requests**; (3) **SPEED** — work as fast as possible: parallelize what can be parallelized (builds, background runs, batched reads and edits), start long operations early, and take faster routes whenever they cost nothing in quality — but never ahead of (1) or (2). Speed is part of every retrospective: name the slowest serial steps and whether a parallel or earlier-started path existed.

**Two procedural speed rules that cost nothing in quality (2026-10-26):** every patch regex on a file not read fresh this session assumes CRLF (`\r?\n`, never a bare `\n` — the _verify-coverage-full patch aborted once on exactly this); every comment-anchored splice asserts the block-boundary markers it spans before writing (the `];` that closed the old-topic-conversion checks array sat BETWEEN the CHECK 8 and CHECK 9 comment blocks and the splice ate it — `node --check` caught it in the same call, but the assert is free).

**Four more procedural rules that cost nothing in quality (2026-10-31):**
1. **Every ranged read passes `offset` AND `limit` explicitly, on every call.** A read that returns the file TOP is a call whose offset was never applied - re-reading it unchanged just re-sends the same lines. If two consecutive reads return the same first line, switch to a bounded `bash` range read (`Get-Content -Skip N -First M`) instead of retrying. (2026-10-30 logged 3 of these; 2026-10-31 repeated it FOUR times in one pass.)
2. **A newline-detecting patch helper decides CRLF vs LF from the FIRST newline in the file, never `indexOf('\r\n') >= 0`.** One CRLF inside an app-written block otherwise flips every anchor to CRLF, the patch aborts, and the rewrite costs a whole extra request. The `mods_to_make.md` report file is MIXED-EOL for exactly this reason.
3. **A procedure restated in more than one place is updated EVERYWHERE in the same pass.** When the user changes a behaviour (2026-10-31: a PV check must now also evidence-check TRACKING reports), patch the rule AND every block that mirrors it (the TRACKING report that described the old scope), or the next session reads two contradictory instructions.
4. **`mods_to_make.md` is the USER'S file and is NOT gitignored in this repo** (`git check-ignore` returns nothing). Stage explicit paths only - NEVER `git add -A` - and never commit that file unless the user says so.
5. **A PATCH THAT EMITS CODE FOR ANOTHER TEMPLATE LITERAL DOUBLES ITS ESCAPES TWICE.** When a script builds text that will itself live inside a template literal, every regex escape needs four backslashes in the script to leave two in the file and one on the page. Check the emitted file with a `Select-String` of the pattern in the same call, and pin the doubled form in the guard case - an under-escaped pattern fails silently as "never matched", not as a syntax error (2026-10-31).
6. **RECOMPUTE ANY SPLICE INDEX AFTER MUTATING THE SAME STRING.** Two edits to one file must not share an index: a status flip that shortens a line by N characters shifts every later offset. Splice back-to-front or recompute after the last mutation, and re-read the seam before moving on (2026-10-31: a 10-character shrink split the next report heading).
7. **VALIDATE EVERY ANCHOR BEFORE WRITING ANY FILE.** A multi-file patch script builds every replacement for every target, asserts every anchor exactly once, and only THEN writes — a file-by-file writer leaves a half-applied batch when a later anchor drifts (2026-10-31: a contracts row copied from the architecture file failed after the behaviour file had already landed).
8. **EVERY RANGED READ PASSES `offset` AND `limit` — NO EXCEPTIONS.** A limit without an offset is a top-of-file read; after two reads return the same first line, switch to a bounded `Get-Content -Skip N -First M` instead of retrying (2026-10-31 repeated the offset omission four times in one pass).
9. **USE `git worktree add --detach` FOR A PRE-CHANGE COMPARISON.** `git archive | tar` corrupts binaries through PowerShell; a throwaway worktree at HEAD runs the guard suite against the real old sources with `MST_SOURCE_ROOT` and is removed afterwards (2026-10-31).
10. **A CHANGE TO ANY TEXT FILE OF ANY SIZE GOES THROUGH `edit` OR NODE WITH EXPLICIT UTF-8 — NEVER A `Get-Content -Raw` / `Set-Content` REWRITE.** This covers SOURCE, TEST, RULE and DOC files alike (2026-10-31: "it is only a test file" rationalized two `Set-Content` rewrites of harness cases, corrupting every non-ASCII character and costing a repair pass). A read-whole-file + write-back is not a string replace: PowerShell decodes with the ANSI codepage and writes UTF-8 (BOM), corrupting every non-ASCII character and changing line endings (2026-10-31: a four-string `img.src` fix turned `renderer/js/renderer.js` into 1,361 changed lines and needed a CP1252 round-trip). After ANY scripted file write, run `git diff --numstat <file>` — a per-file count in the hundreds means it was re-encoded, not patched, and must be recovered before anything else.
11. **EVERY LONG-RUNNING SHELL COMMAND PASSES AN EXPLICIT TIMEOUT, AND A HARNESS RUN IS SPLIT SO EACH CALL FINISHES INSIDE IT.** The shell tool defaults to 120s; a harness run that needs longer is killed MID-CASE, leaving the app launched, the marker behind, and no report (2026-10-31: SIX runs died this way). Pass the timeout parameter on the call, or split the cases into under-two-minute groups. A killed run is not evidence — do not quote a partial run.
12. **A LAYOUT/SCREEN CHECK MUST ASSERT THE CONTENT, NOT ONLY THE FRAME.** A case that checks column counts, card counts, lane geometry and menu buttons can pass while every card is BLANK: the 2026-10-31 Timeline/Unaided cards had no visible `.topic-name` and every home case was green. Every layout assertion includes: each card's title is non-empty, has a rendered box, and is not clipped/truncated. A screenshot the AI opens is not a substitute for the assertion — both are required.
13. **ATTRIBUTE A WALL-CLOCK COST BY MEASUREMENT BEFORE YOU PROMISE A NUMBER - SUM EVERY STEP, NOT JUST THE ONE YOU ARE CHANGING.** A slow loop's cost (the 24 s boot pass) must be decomposed per step with real numbers (bytes read, IPC round trips, DOM rebuilds, per-call latency) taken from the log or a measurement, never inferred from the step that looks biggest. On 2026-10-31 the pass was attributed to its 86 deck rebuilds and the promised "~1 s after the fix" was contradicted by an unchanged 22 s tail - the 908 MB of slide-PDF reads per start (the `files:read-file-bytes ... 33182885 bytes` line was already in the read log) was the dominant term and went unfixed for a further round.
14. **A FRESHNESS KEY MUST NOT REQUIRE THE CONTENT OF THE FILE IT IS CHECKING — KEY ON METADATA.** The Stage 1 checkpoint pack's freshness was keyed on each slide PDF's PAGE COUNT, so deciding "is the saved pack still fresh?" forced the app to open and parse ~908 MB of decks on EVERY start — the exact read the check existed to avoid, and the dominant term of the boot pass left unfixed in the previous round. Key freshness on file METADATA (path + byte size + modified-time) or a hash computed and STORED at write time, never on content that must be re-read to compare. AND: when the key's form changes, RE-KEY the stored records in the SAME one-time migration — otherwise every record reads stale and triggers a needless regeneration (2026-11-01: the migration moved 39 packs and re-keyed them so 0 regenerated; the first version moved them but kept the old key and would have regenerated all 39).

15. **BOUND A GUARD'S EXTRACTION BY A STRUCTURAL END MARKER, NEVER A LENGTH CAP.** A `slice(start, start + 2600)` cap is a length budget, not a boundary: too small and a correct function reads as "not found"; too large and the slice spills into the NEXT function and the guard asserts on the wrong code (2026-11-01: the new perf guard failed a correct pass because the 2600 cap was short, then - widened to 4200 - falsely reported "the scan handler reads a file" because the slice reached the following handler's `readFileSync`). Extract to the `indexOf` of the closing delimiter (`'\n});'`, `'\n  }'`) and assert the end marker was found.

16. **A PATCH SCRIPT MUST DETECT THE FILE'S EOL FROM ITS FIRST NEWLINE, AND EVERY LINE ANCHOR MUST BEGIN WITH A NEWLINE.** These files are CRLF: a multi-line anchor built with `\n` fails the whole batch (2026-11-01: 22 anchors, one abort). An indentation-only anchor also matches as a SUBSTRING of a deeper-indented line (10 leading spaces matched 12), so `loadPreloads();` matched three call sites. Normalize to LF for matching, write back the DETECTED EOL, and prefix each line-anchor with `\n` so it is line-start exact.

17. **MEASURE A PERFORMANCE BUG PER PROCESS BEFORE ATTRIBUTING IT TO THE MOST RECENTLY-CHANGED CODE.** The 2026-11-01 CPU storm looked like the newly-added home deck (the mod's obvious suspect), so a render-coalescing fix was built - and only the per-process sample after the rebuild showed the boot spike was dominated by the GPU process painting the glass and by main-process doc parses, NOT the renderer: one build cycle aimed partly at the wrong term. Sample the per-process split (main / renderer / GPU / children) AND the log-activity-per-bucket BEFORE designing the fix.
18. **THE SECTION 0C CLOSE-OUT IS ONE SCRIPTED TURN - PLAN IT TO SAVE MONEY. Run `node scripts/finish-retrospective.js` ONCE for the ledger entry, the dated lessons entry, the index line, the TOP TRAPS lines, any new section 0b rule, and the commit+push. Never RE-READ a rule file to write the retrospective (its anchors are fixed and the script knows them), and keep the chat receipt under about 150 words - the detail belongs in the log, not the chat. WHY: cost is per STEP times context size, so a close-out spread over about 8 turns costs about $0.05 in an 82-step conversation (measured 2026-11-01).**
19. **PRICE A CONVERSATION AS STEPS TIMES CONTEXT, NOT WORDS. Measured 2026-11-01: 26.2M tokens divided by 82 steps = about 319k tokens re-sent on EVERY step at $0.018372 per 1M = about $0.006 per step; the always-loaded rules are about 95k of that and are paid on every step. Fewer, bigger turns beat many small ones - and a turn LATE in a conversation costs the most because the context is largest. When planning any multi-turn task (the retrospective included), plan the FEWEST turns.**

20. **A VISUAL "SPACING/PADDING" REPORT NAMES AN ELEMENT AND A COORDINATE - RESOLVE BOTH BEFORE EDITING (2026-11-01).** "Too much padding on the left of the panel, between the panel and the left edge of the window" can mean the panel's INNER padding, the gap to its neighbour, or the outer margin to the window edge - three different fixes. Before the first edit, name the exact element, WHICH side, and WHICH gap (inner vs sibling vs window), and read the layout code that sets it - including the side attribute the app ACTUALLY writes (`applySidePanelLayout` sets `data-note-side` for the notes/reports/mods panels, NOT `data-side-panel`; a CSS rule against the wrong attribute silently never applies). When the geometry is genuinely ambiguous from a screenshot, ask ONE question at the §0e plan gate rather than guessing (the 2026-11-01 Stage 1 round shipped a wrong-attribute side mirror and a "glass is the exact slide" reading the user never asked for, and each cost a rebuild cycle).

21. **A HIDE/COLLAPSE CONTROL MUST ALWAYS LEAVE A VISIBLE WAY BACK (2026-11-01).** A control that removes a surface entirely - and with it the only thing on screen that could restore it - strands the user. "Hide" must collapse to something clickable that restores it (a slim strip carrying the re-open button), never to nothing. And when the collapsed/closed surface frees space, the surface that grows must RE-CENTRE, not stay where the panel had pushed it (the 2026-11-01 round-3 "Hide" vanished the questions panel with no way back and left the slide cut off on the right).

22. **A LONG-RUNNING COMMAND USES THE BACKGROUND-PROCESS RUNNER, NOT THE SHELL'S `timeout` FIELD (2026-11-01).** In this Kilo environment the shell tool hard-caps a call at about 120 s REGARDLESS of the `timeout` value passed (observed 2026-11-01: the PyInstaller build ran with no timeout and died; two harness runs with no timeout died; a third run that DID pass `timeout: 1200000` ALSO died at 120 s). Anything that may exceed ~100 s — builds, the test harness, long test runs, long downloads — MUST be started with the `background_process` tool (`start`/`monitor`, which survive the shell cap and are tracked in the sidebar) from the FIRST attempt, or split into under-two-minute groups. A killed run can orphan the app AND a billing RunPod pod, so every kill is followed by an immediate pod/app cleanup check.



**THE START-OF-CONVERSATION CONFIRMATION (user mandate 2026-10-17):** at the START of EVERY conversation, in EVERY mode, the AI MUST EXPLICITLY CONFIRM in its visible response — before any work begins — that it is following this cost & quality mandate and is acting to minimize the number of API requests and the overall cost while keeping thoroughness and regression-prevention first. One short plain-English sentence is enough (e.g. "I am following the cost & quality mandate: batched reads, one planned pass, batched verification, one rebuild/commit — with correctness always ahead of token savings."). **THE READ-BEFORE-TOUCH CLAUSE (user mandate 2026-10-23):** the confirmation MUST ALSO promise that the AI will read and NAME the read-before-touching notes for every feature it touches (the §1 Tier 1.5 gate) — one appended clause is enough ("…and I will read and name the read-before-touching notes for every feature I touch."). The AI MUST NOT begin gathering context or asking questions until this confirmation has been stated. The purpose: the user can verify, at a glance, that the AI is behaving properly and not wasting money unnecessarily. **THIS CONFIRMATION IS STATED IN EVERY CONVERSATION, ALWAYS — it is never skipped and never replaced; the model/provider statement (only when the user requested the price check, see below) is folded into it, never the other way around.** (User mandates 2026-10-17 + 2026-10-23.)

**THE ON-REQUEST MODEL & PROVIDER CHECK (user mandate 2026-10-20; ISOLATED 2026-10-23):** the cheapest-model lookup described in `.kilo/rules/01-model-routing.md` section 3 (ONE command, all models in the user's list, live prices from the OpenRouter endpoints API) is performed ONLY when the user explicitly requests it — "find the cheapest model", "cheapest model", "what's the cheapest endpoint", or any clear variant. **When the user does NOT request it, the AI does NOT run the check, does NOT write `.kilo/kilo.jsonc`, does NOT name a model, and does NOT wait — it states the cost & quality confirmation above and proceeds with the user's request normally.** When the user DOES request it, the AI runs the ONE command, writes the winning model+provider into `.kilo/kilo.jsonc` only if it changed, and TELLS THE USER WHICH MODEL TO SELECT IN THE INTERFACE (the model picker is user-interactive - the AI cannot drive it and must never claim it did), then follows the STOP gate below. (User mandate 2026-10-23.)

**THE STOP — ONLY AFTER AN EXPLICITLY-REQUESTED CHECK (user mandate, 2026-10-20; scoped 2026-10-23):** after an explicitly-requested model statement, the AI **STOPS AND WAITS for the user to confirm the model selection** before it begins the work (reads, searches, the plan, any edit). The whole point is that the work must not run on the wrong (more expensive) model while the user is still switching. **IF THE USER SAYS TO CONTINUE WITHOUT SWITCHING** (they are trying a model that is not on the list), the AI **CONTINUES ON THE CURRENT MODEL** - and it does NOT add that model to the list, re-tier a row, or widen the price check's universe (the list is user-owned: `.kilo/rules/01-model-routing.md` §1). **WHEN NO CHECK WAS REQUESTED, THERE IS NO STOP** — the AI gives the §0b confirmation and proceeds with the user's request immediately; no model is named, and "the first response must name the model" is no longer a rule (removed 2026-10-23).

**THE END-OF-TASK PERFORMANCE-REVIEW STATEMENT (user mandate 2026-10-17, second clause):** the SAME start-of-conversation confirmation MUST ALSO state that the AI WILL CLOSE the task with the end-of-task retrospective from §0c — an explicit analysis of the ENTIRE conversation for performance and adherence to THIS cost & quality mandate (what went well, what could have been optimized, and the avoidable-request measure). One appended clause is enough ("…and I will close the task with the §0c retrospective — an honest review of this conversation's performance against this mandate."). This guarantees the user knows the cost behavior will be audited at the end, not just promised at the start. (User mandate 2026-10-17.)

EVERY conversation, in EVERY mode, MUST be brainstormed, designed, planned, implemented, built, committed, and verified in THE MOST EFFICIENT WAY POSSIBLE, to minimize the number of API requests and the overall cost for the conversation. This is a standing mandate, not an afterthought — it governs how the AI operates from the first message to the final completion:

- **Brainstorm + design in as few turns as possible.** Batch the analysis reads; settle the user's decisions in as few clarifying exchanges as feasible (one consolidating question beats five small ones); lock the design before any code is written — an ambiguous design costs far more than the planning it saved. Surface every load-bearing state/question DURING the planning round, not mid-implementation.
- **Plan in the CHAT, never in a file.** The whole design is presented in ONE consolidated chat post (the §0e post) so implementation never re-asks; the todo list mirrors it. NEVER write a plan file (user mandate, 2026-10-20).
- **Implement in the fewest passes.** Group every related change into one coherent pass per layer (instructions → backend → renderer → docs); edit with ONE batched set of `edit` calls per file (all of them issued in the SAME turn); verify with ONE batched direct-execution command per pass — never one request per micro-edit.
- **After every multi-block batch, verify every block landed** — one grep per file confirming each marker exists costs pennies and catches silently-unapplied blocks (this exact failure cost real requests twice on 2026-10-16). After any failed or partially-applied diff, RE-SEARCH the current anchors instead of trusting remembered line numbers — line drift after large edits is normal and guessing at it costs more.
- **Do a control-flow self-review of each new diff before finalizing** (especially retry loops and guards around async paths) — catching an infinite-loop risk during the edit is nearly free; catching it after the build is not.
- **After ANY edit that touches a condition, a guard, a loop header or a call-wrapper, run `git diff <file>` and read the hunk before moving on.** A substring edit can replace only the call and silently delete the `if (...)`, `try {`, or loop that wrapped it — the edit still reports success, `node --check` still passes, and the bug only appears when the unwrapped path runs (2026-10-30: the streaming done-delta lost its `if (onDelta)` guard).
- **Never shorten a SEARCH/ANCHOR block mid-line or mid-cell — `edit` matching is EXACT (100% required).** A truncated line (a markdown table cell, a long paragraph) silently fails the WHOLE multi-block batch even when every other block is right; on 2026-10-17 three doc/case edits cost retries this way. Write SEARCH lines complete (re-read the exact line when unsure); for big markdown/instruction inserts, anchor on ONE short unique line and let the replacement carry the bulk. Each `edit` call is ATOMIC: a failed call names its own block (it fails with "oldString not found") and leaves the other blocks of the batch untouched - re-search that anchor and re-issue only the failed block.
- **The app-free runner (`node scripts/_run-source-cases.js`) can only run TRUE source-level cases.** It calls every check with an empty context — a case that needs the harness's services/log-watcher (e.g. `script-runner.js`'s store + boot checks) fails with context errors that look like regressions but are not. Verify a case is context-free (reads files / VM-executes pure functions only) before adding it to a direct-run batch; never diagnose those context errors as code regressions.
- **The lazy-extract CAPS in guard-case regexes are length budgets, not structural claims.** `[\s\S]{0,3600}?\n  \}` style anchors break the moment a legitimately-grown function passes the cap, and the guard misreports a correct function as "not found". When a guarded function grows, grow the cap in the same commit (3600→12000, 5600→12000 on 2026-10-17); a "not found" on an extract that should exist is a stale cap until proven otherwise.
- **After ANY text-removal batch, grep the WHOLE file for every removed identifier — a dangling reference is a runtime ReferenceError that `node --check` cannot see.** On 2026-10-18 the header "Mark as Complete"/Send-Input removal left ONE `completeWrap` reference at the end of `renderPhaseC`, just past the replaced block: every Request 2 threw "completeWrap is not defined" BEFORE the stream started, so the review sat on "Generating" forever with no stream and no visible thoughts (the same runtime-reference class as the 2026-10-03 `tSetup` crash). The guard suite passed because its pins asserted the removed code was ABSENT, not that NO reference to the removed identifiers remained anywhere. The fix + the durable rule: after removing a declared block, search the whole enclosing file for each removed name (`completeWrap`, `caretBtn`, `positionSendMenu`, `scheduleSendClose`, `sendSessionInput`, …) and assert their ABSENCE in a guard pin — a dangling reference is invisible to every parse/syntax check.
- **Build once, commit once (or at natural checkpoints).** One `npm run dist` at the end, one comprehensive `git add -A` + commit + push. **After a build, verify the artifact** (the exe's mtime), never trust the exit code alone — a chained command can return 0 without running the build.
- **Verify with batched, app-free guard executions of the REAL modules** (each command exercises all affected cases at once) — and ALWAYS run the guard suite against the CURRENT source before declaring done, so stale pins and shadowed phrases are caught in the same session (the harness itself stays user-triggered and is never auto-run).
- **Reuse context.** Read each region ONCE for the whole task (batch parallel range reads); never re-read a file this session already observed unless the rules require re-confirmation before a specific edit.
- **BATCH THE API REQUESTS — ONE CALL PER LAYER (user mandate, 2026-10-21).** Every
  request costs the user money AND a round trip. The discipline:
  * **PLAN THE WHOLE LAYER BEFORE THE FIRST TOOL CALL.** List every file to
    edit, every command to run and every check to make; then execute the layer
    as ONE script that edits N files and ASSERTS each anchor appears exactly
    once (so a drifted anchor fails loudly instead of half-applying); then ONE
    verification call; then ONE build; then ONE commit + push. The 2026-10-21
    status round did 13 code edits + 3 rule files + the user's scratch file in
    TWO scripts, then one verification, one build and one commit = 6 messages.
  * **WRITE THE PATCH SCRIPT, RUN IT AND VERIFY IT IN THE SAME CALL.** The
    2026-10-21 reports round created ELEVEN patch scripts and ran each one in
    a separate request - eleven avoidable round trips, each re-sending the whole
    history. The script, its run and its verification (a syntax check + a
    dangling-reference grep) belong in ONE command: a PowerShell here-string
    writes the script to the temp folder and runs it in the same call.
  * **A PATCH SCRIPT'S OUTPUT IS NOT SAVED UNTIL THE WRITE — REVIEW THE CONTROL FLOW BEFORE RUNNING.** A script that `process.exit(1)`s (or throws) partway NEVER runs `writeFileSync`: the status-flip script printed "Flipped X" for every in-memory replacement and then exited on the one already-done report, so the FILE was untouched (2026-10-26). Write the file BEFORE any abort path, or log-and-continue; after the run, print a manifest / grep the file to confirm what actually landed. Same rule for a PowerShell here-string: its closing `"@` must be on its own line or the parse dies before anything runs.
  * **ANCHOR A PATCH ON A SHORT UNIQUE MARKER, NOT A LONG BLOCK.** A script
    built around a one-line marker can be written FROM MEMORY (no re-read),
    and the "the marker appears exactly once" assertion still makes a drifted
    anchor fail loudly instead of half-applying. A long multi-line old-text
    block forces read -> write -> run (three requests) and must be re-read
    after the harness clears the read.
  * **ANCHOR PUNCTUATION AND PER-UNIT FAILURE ISOLATION ARE FREE.** The instruction files use em-dashes/typographic quotes: ASCII stand-ins abort the whole patch (diff the live line before retyping). And a NEW dev script's first run is a debugging session: syntax-check + a --dry pass that resolves paths/ports FIRST, and wrap each unit (each topic) in its own try/catch so one TOPIC_MISMATCH cannot abort the rest of the batch (2026-10-27).
  * **NEVER BLOCK ON A SLEEP.** A `Start-Sleep` waiting for a build or a
    background process is a wasted request: use `background_process` with
    `monitor` (it returns when the process exits) and a `schedule_wakeup` for
    anything longer than a minute.
  * **NEVER SEND INDEPENDENT TOOL CALLS ONE PER TURN.** The tools exist to be
    called N times in the SAME message: a batch of greps, a batch of reads, a
    batch of image reads and a batch of `edit` calls all belong in one turn.
    The 2026-10-20 map round read ~20 contact sheets ONE PER TURN — the single
    biggest waste of that round (~12 avoidable requests).
  * **A FEATURE THAT ADDS A FIELD THE RESUME PATH READS MUST EDIT SAVE + RESTORE IN THE SAME COMMIT, AND THE GUARD ASSERTS BOTH SIDES (2026-10-25).** The derive's `feedbackRaw` and the card `cardOverrides` were saved-and-forgotten: the session object omitted them and resume zeroed `feedbackRaw`, so a resumed review derived from EMPTY data (zero concept rows) after a rebuild. When a feature adds a payload field the resume path derives from, the save and restore sites are ONE change, and the guard pin asserts the field appears on BOTH sides — a session saved without a field the resume reads is a silent empty-data regression.
  * **A REQUIRED FACT FROM AN EXTERNAL API IS PROVEN ON REAL TRAFFIC BEFORE IT IS BUILT ON (2026-10-31).** Before a feature depends on a header, a lookup endpoint or a nested response path, make ONE real request, print the raw response, and assert the field is non-empty. The provider header was documented as the source and had never been sent (962 rows, 2/2 successful null); reasoning/cache-write counters read the wrong nested paths and logged 0 for weeks. A required field that is always empty is a broken integration, not an empty dataset — and a guard that only asserts the field EXISTS cannot see it.
  * **A RECORD THAT LAGS THE RESPONSE IS A FOLLOW-UP PATCH, NOT A BLOCKER (2026-10-31).** When the authoritative fact arrives seconds AFTER the reply (measured: `/generation` 404 at 0/0.7/1.5s, 200 at 3s), emit the reply immediately with what is known, keep the channel open for the follow-up, and PATCH the row already written by its requestId. Blocking `done` on the lookup adds seconds to every reply; writing a second row splits one request's history. And read every response SHAPE from a real response (the endpoint catalog is `{data:{endpoints}}`, not an array; the model id's slash is encoded per segment).
  * **A TRIGGER GUARD MUST TEST GROUND TRUTH, NEVER A BOOKKEEPING LIST THE PRECEDING LOOPS MUTATE (2026-10-27).** The auto-slide-advance mapping was FULLY implemented 2026-10-26 but its only trigger gated on `entry.missingAudios.length > 0` AFTER the download loops drained that list — so it could never fire and the feature silently did nothing for a day. When a condition decides "did NEW X arrive?", decide it from the X itself (the file on disk, the row in the DB, the event object) at the moment the question is asked — a derived list that other code empties is a check you must PROVE is non-dead by tracing every mutation of its inputs before trusting it.
  * **PRE-COMPUTE IN ONE CALL.** Every canonical list, every residual list and
    every raw dump for the WHOLE task comes from ONE command, never one per
    item.
  * **A TERMINAL STATE'S LABEL MUST NAME WHAT IT ACTUALLY GUARANTEES (2026-10-31).** Before a pipeline's
    terminal state becomes a user-facing label, write down what that state guarantees ("done" = the notes
    and the artifact GENERATION finished; it does NOT mean the AI Lecture files are on disk). A label that
    promises more than the state guarantees (a green 100% "Ready" on a topic with no files) is a lie the
    user will act on. Review every terminal state this way BEFORE the first build.
  * **A ONE-TIME DATA MIGRATION IS A SCRIPT YOU RUN IN THE SESSION, NOT BOOT/RUNTIME CODE (2026-10-25).** If it is a migration, it is not a feature: write it as a standalone script (`scripts/`), run it ONCE against the real data with a backup, verify it is idempotent (a re-run moves 0), and ship ZERO migration logic in the app. The 2026-10-25 flat-key ledger migration built into the boot path blocked startup ~16s re-checking rows that can never resolve, and cost the user a corrective round.
  * **VERIFY ONCE, AT THE END.** Each verification call must answer a NEW
    question. Re-running the same audit "to be sure" is a waste; the final
    read-back is the only full pass. A re-check of a SETTLED area (docs
    provenance, an audit already run) must first answer "can this change what
    I ship?" — if no, it is not a gate: note it once and move on (the
    2026-10-23 post-fix provenance spiral).
  * **WRITE WHAT YOU LEARNED WHILE YOU WAIT.** When a turn has to wait for an
    image or a long command, write the PREVIOUS batch's findings to disk in
    the same message — the expensive part is then the only thing at risk.

BUT — cost is ALWAYS SECOND to QUALITY. The user's own words: the efficiency mandate "must always prioritize THOROUGHNESS and EFFECTIVENESS of the modifications to prevent regression in the code and introducing errors that will require spending more money in the future trying to fix." **A cheap conversation that ships a bug is the most expensive outcome possible.** Every efficiency shortcut must survive the test: "if this costs one more request now but prevents one bug later, take it." Specifically, never skip, on cost grounds: the Tier-0 contract-registry read, the `// === Why this exists ===` block read, the instruction version bump, the contract-registry update in the same commit, a non-vacuous guard test, the rebuild, or the post-edit verification read. A missed contract, a stale build, or a vacuous test IS a future bug at much higher cost. When in doubt, prioritize correctness and future-AI visibility — the user has repeatedly stated this beats token savings.

## 0c. THE END-OF-TASK RETROSPECTIVE — PERFORM IT EVERY TIME (user mandate 2026-10-17)

At the end of EVERY task — in the final completion, before declaring done — the AI MUST perform this very analysis again for the ENTIRE conversation and take DETAILED notes:

**THE OPTIMIZATION-TRACKING MANDATE (user mandate 2026-10-17; re-pointed 2026-10-20):** EVERY "could have been optimized" finding from this retrospective MUST be written as part of the retrospective — a dated entry in the RUNNING LESSONS LOG, **which lives in `.roo/rules/01-mst-behavior-lessons.md`** (the dated log moved out of the always-loaded context on 2026-10-20 to cut the per-request cost; the file stays committed and greppable), AND one line in the TOP TRAPS list in §0d below (the compact form that must stay in the AI's head), AND — when the mistake is broad enough to recur in any future task — a tightening of the relevant §0b procedural rule. A retrospective that names a waste but does not add the preventive rule is INCOMPLETE. (If the task's code commit already landed, the rules update is a separate, clearly-labelled rules-and-lessons commit immediately after — never skipped, never deferred to "later".) **THE RETROSPECTIVE IS FOR FUTURE CONVERSATIONS, NOT FOR THE USER (user mandate 2026-10-24).** The chat post is the receipt; the LOG is the memory. "Did I tell the user?" is not the test — the test is: does a dated entry exist in `01-mst-behavior-lessons.md`, is its one-line index row present in the §0d dated list, and did any broad-enough lesson tighten the relevant §0b procedural rule? A final completion that names its mistakes but leaves the lessons file UNTOUCHED is INCOMPLETE, and the task must NOT be declared done until the log entry is written IN THE SAME SESSION — a noted-but-deferred log entry evaporates, because the next conversation starts with no memory of it. Every "could have been optimized" finding above MUST land in all three places (the dated log, the TOP TRAPS line, the §0b tightening) before the final response is sent.

1. **WHAT WENT WELL (the teachings):** name the concrete decisions that saved time/requests (batched reads, one consolidating question, pass-based implementation, batched verification, one rebuild/commit) — future conversations follow them.
2. **WHAT COULD HAVE BEEN OPTIMIZED (the mistakes):** name every wasted-request incident CONCRETELY — a partially-applied batch that went undetected, an anchor that drifted, a build that didn't run, a state question asked too late — with the specific fix that would have avoided it.

**THE THREE RETROSPECTIVE DIMENSIONS — MANDATED IN BOTH SECTIONS (user mandate 2026-10-26):** EVERY future retrospective analyzes THREE dimensions — **(a) COST** (requests, tokens, dollars, and where any of them was avoidable), **(b) SPEED** (the slowest serial steps, what could have been parallelized or started earlier, and which faster route cost nothing in quality), and **(c) RECORDED-LEARNINGS EFFECTIVENESS** (were the rules/traps/trigger-table entries actually read, actually followed at the moment of decision, and actually effective — where their structure underdelivered and what structural change fixes it) — and EACH dimension is addressed in BOTH the "Went well" section AND the "Could have been optimized" section. A retrospective that covers a dimension in only one of the two sections (or skips a dimension entirely) is INCOMPLETE and the task is not done. The lessons-log entry carries the same three-dimension analysis, and a dimension whose structure underdelivered tightens the relevant procedural rule (the 2026-10-26 precedent: the traps were diagnosis-strong but prevention-weak, so the effective lessons moved UP into §0b as procedural rules).
3. **THE MEASURE:** state, roughly, how many requests were avoidable and what discipline would have eliminated them. Never soften or omit a genuine waste; an honest failure is the cheapest lesson.
4. **THE COST & CONVERSATION LEDGER (user mandate 2026-10-23; EXPANDED 2026-10-24):** append this conversation's REAL data to `scripts/token-usage.jsonl` via `node scripts/token-tracker.js --add …`. It is NO LONGER tokens only — record the MODEL (auto-detect it from `.kilo/kilo.jsonc`'s `model` when it is known; otherwise ASK), the endpoint/provider if known, the reasoning effort, the agent STEPS, the token breakdown (input / cache-read / cache-write / output / reasoning), the cache-hit rate, the task label, the outcome, and **the PRICE the user paid**. **THE VALIDATED COST MODEL:** `cost = input*$prompt + cacheRead*$cache_read + (output + reasoning)*$completion` — reasoning is billed at the completion rate (proven to 6 decimals on 2026-10-24). **THE MANDATORY ASK — THE LAST BLOCK, AND THE RETROSPECTIVE IS DEFERRED UNTIL THE NUMBERS ARRIVE (user mandate 2026-10-25; supersedes the 2026-10-24 ask):** the LAST block of the AI's final response of EVERY conversation/task MUST be the ask for the conversation's REAL token counts (input / cache / output) AND its price (and any richer fields: steps, reasoning, cache-write, hit rate, model/provider) — with the option to decline the numbers ("…or just give me the analysis without the numbers"). **THE RETROSPECTIVE ANALYSIS IS NOT WRITTEN IN THAT RESPONSE AT ALL, AND NOT PERFORMED BEFORE IT** — the AI provides NO §0c retrospective (and writes NO dated lessons-log entry derived from it) until the user supplies the numbers OR explicitly says to continue without them. Only after the user's reply does the AI (a) write the ledger entry from exactly what the user supplied (or none, when declined — never a placeholder, zero, or estimate), and (b) produce the §0c retrospective, with THE MEASURE citing the real totals when supplied. If the user has not replied with either, the retrospective is not yet due. NEVER invent a number and never write a placeholder, zero, or estimate (2026-10-23: a 0,0,0 placeholder was written and the user called it out as a critical failure that defeats the ledger's purpose — the ledger must contain ONLY real measured values; when a value is not visible the ledger is left UNTOUCHED and the retrospective names the missing numbers so the user can supply them). `node scripts/token-tracker.js --report` prints the per-model long-term table (avg tokens, avg steps, avg cost per conversation) — the "which model/settings combination is cheapest" view; `--report --by-task` adds the model × task like-for-like view (a model used for only one kind of work has an average that reflects THAT task, not the model), `--verify` flags a mistyped total or wrong provider, and `--predict` projects the next conversation. Every `--add` writes a backup to `scripts/ledger-backups/` (the ledger itself is gitignored, so the backup is what keeps the history from being a single un-backed-up file). The cheapest-model check reports TWO bases — SAME-SIZE (one shared token profile; a pure rate comparison) and SAME-WORK (each model at its own observed size; the real cost per conversation) — because a fair cross-model comparison must hold something constant (`.kilo/rules/01-model-routing.md` §3). The ledger is cleared ONLY when the user explicitly asks (`.kilo/rules/01-model-routing.md` §3).

**THE RULES FILE IS A CONTINUOUSLY UPDATING SET OF BEHAVIORS AND LEARNINGS.** The durable findings of each retrospective are written in the same commit as the task: a dated entry in the RUNNING LESSONS LOG (`.roo/rules/01-mst-behavior-lessons.md` — off-file since 2026-10-20; the compact TOP TRAPS list in §0d below carries the load-bearing ones), and — when a lesson is broad enough to govern all future work — a tightening of the relevant procedural rule in §0b. Over time this file self-optimizes: cost keeps falling while thoroughness and regression-prevention stay the top priority. **THE 2026-10-20 SHRINK IS THAT RULE IN ACTION: the dated history moved OUT of the always-loaded context (the appendices stay committed, greppable, and indexed); the operating rules, the pointer index and the read-before-touching triggers stayed IN.**

## 0d. RUNNING LESSONS LOG (dated entries — append after every task's retrospective; the entries live in `.roo/rules/01-mst-behavior-lessons.md`, and the TOP TRAPS list below is the always-loaded form)

<!-- ====================================================================
     THE RUNNING LESSONS LIVE OFF-FILE (2026-10-20, the always-loaded
     context shrink). The dated lessons — the full post-mortems of every
     mistake this project has made — live in:

         .roo/rules/01-mst-behavior-lessons.md

     The TOP TRAPS list below is the part that must stay in your head;
     the full entries are in the file (read the one that matters before
     you repeat it).
     ==================================================================== -->

### THE LESSONS INDEX (every dated entry, one line each
- **2026-11-01** - THE STAGE 1 APPEARANCE REFINE (OPEN report 19:54 "Stage 1 appearance", tagged Refine: the thumbnail gallery + its concept finder hidden, the side annotation columns + the pointer line hidden (only the on-slide hover circle kept), the slide glass sized to the slide PLUS equal padding on all sides, the checkpoint questions AND the closing quiz moved into a glass panel beside the slide (flush to the window side, content-height with scroll, the flat review document, a wrapping title, slide numbers next to "Checkpoint"), Hide collapses to a re-openable strip; FOUR user feedback rounds because the glass sizing and the "left padding" were GUESSED rather than pinned, plus a wrong side attribute (`data-side-panel` vs the app's `data-note-side`) and a Hide-with-no-way-back regression shipped mid-round; real cost $0.212723 / 111 steps / 90.2% cache hit, user-supplied) — the full text is in `.roo/rules/01-mst-behavior-lessons.md`)
- **2026-11-01** - THE CPU-STORM ROOT-CAUSE ROUND (the >30% CPU report: a boot LOAD-ORDER RACE made the auto-preload fire before the saved preloads were in memory, so every launch re-sent all 11 AI requests; the Stage 1 auto pass did 58 per-topic IPCs + a full 1.7 MB tracker-doc read per pack-less topic; the home deck rebuilt ~9 times per boot. Fixed with ONE batched `stage1:scan`, an AWAITED boot preload list, render coalescing (renderTopicsPanelNow + endPanelRenderBatch) and skipRender on the reload bursts. Measured: idle ~2%, the sustained 20-72% preload window GONE (0 re-requests across restarts); the remaining ~10-15 s boot spike is GPU-paint + doc-parse bound. Waste: 2 self-inflicted guard-cap retries + 2 anchor-shape retries. real cost $0.113727 / 82 steps / 94.3% cache hit, user-supplied)
- **2026-11-01** - THE STAGE 1 PACK MOVES INTO THE TRACKING DOC (the 18:44 follow-up: a freshness key that needed the file's CONTENT — ~908 MB of slide reads per start; the pack now lives in the tracking doc's ```stage1-questions``` fence, the key is a cheap size/mtime signature, the viewer is read-only, a one-time migration moved+re-keyed 39 packs; four leading-whitespace no-op edits, one wasted `glob`; real cost $0.099833 / 47 steps / 88.6% cache hit, user-supplied) — the full text is in `.roo/rules/01-mst-behavior-lessons.md`)
- **2026-10-31** - THE HARNESS VERIFICATION + SPLASH REBUILD ROUND (transparent glass restored after the tinted attempt, splash redesigned, new home-layouts/startup cases; six 120s-killed harness runs, two PowerShell test-file corruptions, nine splash-timing builds, and the Timeline/Unaided blank-title miss; real cost $0.467078 / 275 steps / 98.6% cache hit, user-supplied) — the full text is in `.roo/rules/01-mst-behavior-lessons.md`)
- **2026-10-31** - THE HOME DECK + CLEAR GLASS + STARTUP ROUND (three switchable home layouts, the unified clear glass, six startup variants, the Microsoft web panels; the PowerShell round-trip encoding corruption and its CP1252 recovery; real cost $0.152338 / 97 steps / 96.5% cache hit, user-supplied) — the full text is in `.roo/rules/01-mst-behavior-lessons.md`)
- **2026-10-31** - THE OPEN-REPORTS ROUND (seven reports: multiple screenshots per report, the Track After Fix checkbox, rail above the panels, the reports halo removed, left/bottom tooltips + mirrored slide-in, Space = pause, the Archive Quiz Slides tab; the sweep report skipped; real cost $0.124738 / 65 steps / 93.6% cache hit, user-supplied)
- **2026-10-31** - THE ARTIFACT-DOWNLOAD MISLABELLED-PART ROUND (report 22:02 on 10-30: the Headache Part 2 audio was saved as Part 1 because the reused Traceability dialog was read while it still showed the previous row; the genuine Part 1 was then skipped forever. Fix: fresh+settled reads, two agreeing reads, a re-read confirmation immediately before Download, and a loud Artifact MISMATCH diagnosis. Repaired the file, proved on the live sweep, report moved to TRACKING. ~5 avoidable requests.)
- **2026-10-31** — — THE OPEN-REPORTS ROUND (scroll-speed setting; flat question document; generation status with real percentages + merged AI Studio phase + live sweep progress; transcription metrics ledger; 07:16 and 08:35 moved to TRACKING; real cost $0.147619 / 86 steps / 93.5% cache hit, user-supplied)
- **2026-10-31** - 2026-10-31 - THE PV + TRACKING SWEEP ROUND (34 PV + 1 Verified Failure + 12 TRACKING reports evidence-checked in one pass; the new user mandate folded into §0a.9 - a PV request now also reads and verdicts every TRACKING report, never re-statuses one; 2 status corrections (2026-10-25 09:49 → FIXED, 2026-10-27 17:21 → FIXED at the user's later instruction), 1 duplicate Status line removed, 1 TRACKING addendum; FINDINGS: the coverage audit FAILED on Opioid Analgesics 18/18 unmapped (no annotation entry, no fence), the 10-30 preloads all hit HTTP 429, and the advisor flags a -36.3% cost drift; real cost $0.093727 / 61 steps / 96.2% cache hit, user-supplied)
- **2026-10-31** - 2026-10-31 - THE MODELS & AI VERIFICATION + REAL-PROVIDER/REAL-COST ROUND (harness verification + the visual-audit gate + rule §2c.2; the layout repair; the provider header proven dead → `/generation` follow-up patch via `advisor:update-usage`; the real charge + per-request endpoint price snapshot; nested reasoning/cache-write tokens; the endpoint-catalog shape fix; real cost $0.301742 / 199 steps / 96.1% cache hit, user-supplied)
- **2026-10-30** - 2026-10-30 - THE MODELS & AI ROUND (granular per-request token/cost tracking with the pricing snapshot + real provider + request type; the budget-aware advisor ranking by empirical session cost + cheapest live provider endpoints; the Models page merged into Settings Models & AI with the tabbed Usage & Expenses panel + export; fixed a pre-existing 1e6 cost error; real cost $0.177883 / 95 steps / 97.2% cache hit, user-supplied)
- **2026-10-27** - 2026-10-27 - THE AUTO-SLIDE-ADVANCE RADAR-TRIGGER + BACKFILL ROUND (the feature was FULLY implemented but its ONLY trigger was dead — the sweeper's post-download verify guard read `missingAudios.length > 0` AFTER the download loops had already drained the list, so the mapping never ran once (no Slide Advance log, no slide-advance.json, no transcripts dir); the trigger MOVED to the transcript watcher's radar sweep (the user's design: detect the landed .m4a in Course_Files like the Panopto transcription) + a one-time parallel backfill of the 3 due Stage 1 topics; real cost $0.202064 / 112 steps / 90.8% cache hit, user-supplied)
- **2026-10-27** - 2026-10-27 - THE LOW-YIELD FILTER ROUND (the complexity report -> AI Studio notes algorithm v2.2-v2.4: the Exam-Question Test + demote-by-default flip + the Simplification Rule (keep the trend, demote the detail) + High/Low Yield vocabulary + /doublecheck audit-log removal + the vanishing-fact audit; GNB v1.8; OpenRouter v4.23 constraint pre-read/pre-pass; the renderer Low-Yield strip; the preview-notes tool + 4-topic old-vs-new comparisons; real cost $0.12012 / 115 steps / 97.5% cache hit, user-supplied)
- **2026-10-27** - 2026-10-27 - THE REGENERATE-NOTES-AND-LECTURE ROUND (report 15:26: the topic-card ⋯ menu "Regenerate Notes and AI Lecture" — the FULL notes pipeline in ONE click from the EXISTING transcript; runWorkflow gained a `skipGnbHandoff` early-return (AI Studio notes leg only), main.js `artifacts:regenerate-notes-lecture` replaces the tracker notes ONLY after the new notes exist + deletes the old artifacts ONLY after the new files are verified (the #138 filesVerified gate), the upload set is contract #23's exclusions, a clean `srsForWrite` is reconstructed so the tracker write preserves srs/user-notes/slide-coverage; 7-check guard + nonvacuous proof; a stale GNB v1.7→v1.8 pin fixed; one code commit 529d51d; real cost $0.150915 / 100 steps / 94.1% cache hit, user-supplied)
- **2026-10-27** - 2026-10-27 - THE OPEN-REPORTS-ONLY ROUND (the date-log banner on date change — startup, midnight rollover and refresh all emit it; the exe icon regenerated from MST Logo.jpg via scripts/make-exe-icon.ps1; the detached-Chrome close — isRunning() now probes the debug endpoint because the spawned handle can exit 0 while Chrome keeps running; the duplicate-Status root cause — updateReport double-wrote `Status:` and parseReports let the LAST line win; the user's scope: ignore the brainstorm + skip the quiz-slides report, suspend two, flip three to PENDING; real cost $0.413422 / 94 steps / 96.2% cache hit, user-supplied)
- **2026-10-26** - 2026-10-26 - THE PV-PROCEDURE + STATUS-TIERS ROUND (the report status vocabulary grows to SIX — Verified Failure (orange, with appended log proof, never auto-fixed) + Suspended (grey, ignored) join OPEN/PENDING/FIXED/TRACKING; the PV check scans for BOTH positive and negative evidence; behavior rule §0a.9)
- **2026-10-26** - 2026-10-26 - THE ALL-OPEN-REPORTS ROUND (reopen auto-sweep, visible-through-setup focus, Brainstorm/Refine tags, the auto-slide-advance mapping + the Stage 1 Auto chip; 06:25 promoted to FIXED; the write-before-exit script lesson; real cost $0.124135 / 59 steps, user-supplied)
- **2026-10-26** - 2026-10-26 - THE QUALIFIED-COVERAGE + REPORTS-BATCH ROUND (all 14 OPEN reports fixed in one round; the "Group::Concept" coverage vocabulary + the 22-topic qualified re-map to 51/51; the quiz-surface derive guard, the auto-update fields, the weakness whole-topic grading, the title-bar drag, the side-panel setting, the logo/background folder; real cost $0.221429 / 145 steps, user-supplied)
- **2026-10-26** - 2026-10-26 - THE LEDGER-SYNC ROUND (the quiz-path seed-call bug — nothing had EVER seeded via the quiz path; the one-time additive ledger sync + the zero-uncategorized rule + the least-recently-tested quiz order; the TRACKING-offer miss the user called out; real cost $0.516541 / 114 steps, user-supplied)
- **2026-10-25** - 2026-10-25 - THE OPEN-REPORTS BATCH (the all-artifacts-finished sweep gate, the pre-pass detect-and-continue, the Reports-panel bubbles/in-line-edit/filters/TRACKING tier, the morphing annotation circle, the image-report rule; real cost $0.327382 / 157 steps, user-supplied)
- **2026-10-25** - 2026-10-25 - THE PARALLEL-GENERATION CARRY-OVER + THE ENDOMETRIOSIS IN-FENCE ROUNDS (the staging claim/move, the tracker doc repair, and the only-explorer-boots-it launcher lesson)
- **2026-10-24** - 2026-10-24 - THE PROBE-RUN VERIFICATION (running the real flow exposed TWO defects: the Probe cold-start proxy used a ~5k-token benchmark as a full-conversation proxy (off ~400x) and was removed; the tracker table mixed benchmark rows into real averages; the provider slug is the endpoint `tag`, not the display name)
- **2026-10-24** - 2026-10-24 - THE PROBE ROUND (the fully autonomous MEASURED comparison: model-probe.js sends one identical request per model and reads the real cost from OpenRouter usage; benchmark rows excluded from the real averages and used as the cold-start proxy; ~1 avoidable request)
- **2026-10-24** - 2026-10-24 - THE LEDGER v2 + TWO-BASIS PRICING ROUND (the tracker gains --verify / --by-task / --predict / --csv / auto-detect / ledger backups; the price script reports SAME-SIZE and SAME-WORK bases; ~1 avoidable request)
- **2026-10-24** - 2026-10-24 - THE COST-LEDGER UPGRADE (the ledger becomes a full cost & conversation tracker: model/provider/steps/tokens/price/task/outcome per conversation; the VALIDATED cost model = in*$prompt + cache*$cache_read + (out+reasoning)*$completion; the price check now prices each model with its OWN observed mix; ~1 avoidable request)
- **2026-10-24** - 2026-10-24 - THE REPORTS-FEATURE + SETTINGS-TABS ROUND (Title/Body, tags, priority, search, expand, Edit/Delete; the Settings page regrouped into 7 tabs; the preload-order dropdown + Archive-Quiz-last; ~1 avoidable request)
- **2026-10-24** - 2026-10-24 - THE REPORTS BATCH (the Review pre-pass that ignored 3 slide Review buttons because it read the Studio panel before it drew; the slide-map diagnostics + the best-effort coverage load; ~4 avoidable requests)
- **2026-10-24** — 2026-10-24 — THE TESTED-ONLY SCORE + LEDGER-REPAIR ROUND (the user's scoring model: tested-only, questions irrelevant, untested never penalized, no accumulation; the Unknown-Exam ledger merge + the resolveExam recurrence fix; the token-overlap aspect re-open; the single end-state tracking form; ~7 avoidable requests — inline-powerShell regex quoting x3, multi-line anchors rebuilt from memory x2, merge-script safe-aborts x2, all caught before any data write)
- **2026-10-24** — 2026-10-24 — THE SHOW-SLIDE FEEDBACK-CARD CRASH ROUND
- **2026-10-24** — 2026-10-24 — THE APP-DERIVED TRACKING + GROUP QUIZ ROUND (reviews derive the whole tracking update in-app via `tracking:derive-update` — /updateSRS retired from reviews; the preload was dead because it skipped `quizSelectConcepts`; no weakness had EVER resolved before the per-aspect fix; the archive quiz now selects concept GROUPS; the five quiz settings finally restore at boot) (a call site gained an argument whose variable was never in scope — `openConceptSlideTabFromCard(name, topic)` where `topic` does not exist in `buildFeedbackCard`; every click threw ReferenceError; the guard pin still asserted the OLD `(name)` form, so the guard was red at HEAD and the regression hid)
- **2026-10-24** — 2026-10-24 — THE LEDGER-ASK MANDATE (the completion now always asks the user for the conversation's token counts when they are not visible; the ledger gets a REAL entry from the totals the user supplies)
- **2026-10-23** — 2026-10-23 — THE PASTE FIRST-LINE CASE-SENSITIVITY ROUND (the main-process normalizer said the first line matched case-insensitively while the page guard aborted it case-sensitively — two sides of a pipeline must agree on the comparison; a topic whose notes began with the name in lowercase could never generate its AI Lecture, and the failure notice was queued in focus mode so the user saw only "GNB opened and did nothing")
- **2026-10-23** — 2026-10-23 — THE GNB WS-DROP RECOVERY ROUND (the shared GNB tab had no WebSocket recovery while the AI Studio side had the PHASE 13.5/14 reconnect — a Chrome-side drop at 08:07:48 killed all 4 morning jobs at the QUEUE 1 paste; `ensureGnbClientAlive()` now reconnects before every paste/trigger; the PHASE 14 regex missed `notebook.google.com`)
- **2026-10-23** — 2026-10-23 — THE TOKEN-LEDGER + REGRESSION-FIREWALL ROUND (the cheapest-model check is priced with REAL tracked token mixes; the read-before-touch gate is a named deliverable; the ledger clears only on explicit user request)
- **2026-10-23** — 2026-10-23 — THE CHEAPEST-MODEL-ON-REQUEST ROUND (the price check now runs ONLY when the user explicitly asks — "find the cheapest model" / "cheapest model"; the §0b cost & quality confirmation stays mandatory every conversation; the STOP gate applies only after an explicitly-requested check)
- **2026-10-20** — 2026-10-20 — THE RULES SHRINK ROUND (the always-loaded context: 200k → 95k tokens per request) + the model STOP gate…
- **2026-10-20** — 2026-10-20 — THE REPORTS BATCH (the Aided review's slide view = Stage 1's anatomy + the "wrong slides" fix; ~40 requ…
- **2026-10-20** — 2026-10-20 — The Roo→Kilo rules conversion (the model/provider routing round; one commit 880f04e)
- **2026-10-19** — 2026-10-19 — COVERAGE BATCH 2 (the next 5 topics' child-level coverage fences; ~$0.50, ~45 requests, one commit eada…
- **2026-10-19** — 2026-10-19 — COVERAGE BATCH 1 (the first 5 topics' slide-coverage fences re-authored at the `### child` level; ~$0.6…
- **#103 · 2026-10-19** — 2026-10-19 — The stale-briefing continuation (the "DATA BATCH 1" subtask: nothing to convert; ~$0.08, ~10 requests, …
- **2026-10-18** — 2026-10-18 — The Reports batch subtask (the two OPEN reports: Stage-1 layout restructure + concept-tab scroll; ~$0.4…
- **2026-10-18** — 2026-10-18 — SUBTASK 17 (the report batch + the full no-loss re-verification; ~$0.65, ~30 requests, no tracker edits)
- **#144 · 2026-10-18** — 2026-10-18 — The old-topic conversion part 4 (SUBTASK 16 closing pass: guard case + non-vacuous proof + docs + rebui…
- **2026-10-18** — 2026-10-18 — The old-topic conversion part 3 (final 9 topics: Epilepsy → Gyn Infections; data-only; ~$0.55, ~50 requ…
- **2026-10-18** — 2026-10-18 — The "Now" section batch (5 reported issues; log-first diagnosis + instructions-only fixes; cost ~$0.52,…
- **2026-10-18** — 2026-10-18 — The `completeWrap` dangling-reference incident (the live "Epilepsy generates forever" report — an app b…
- **2026-10-17** — 2026-10-17 — The "Now" batch (feedback-card controls + slide-display rework + the per-slide coverage index + the con…
- **2026-10-16** — 2026-10-16 — Concept-based tracking (cost $0.57, ~90 requests, +2073 lines shipped clean)


### TOP TRAPS (the compact form of the lessons log
- **A VISUAL "SPACING" REPORT NAMES AN ELEMENT AND A COORDINATE - RESOLVE BOTH, AND READ THE ATTRIBUTE THE APP ACTUALLY WRITES.** "Too much padding on the left of the panel" can be the panel's inner padding, the gap to its neighbour, or the outer margin to the window; a wrong reading ships a rebuild cycle. And a CSS rule against a guessed side attribute silently never applies (`applySidePanelLayout` writes `data-note-side`, not `data-side-panel`). Ask ONE question when a screenshot is ambiguous (2026-11-01: the glass-sizing cycled three times and the panel's side mirror was wired to the wrong attribute).
- **A HIDE/COLLAPSE CONTROL MUST LEAVE A WAY BACK, AND THE SURFACE THAT REGAINS SPACE MUST RE-CENTRE.** "Hide" closed the Stage 1 questions panel to nothing with no way to restore it, and the slide stayed where the panel had pushed it (cut off on the right) (2026-11-01).
- **A SAVED VALUE THAT LOOKS UNSAVED IS A LOAD-ORDER RACE, NOT A SAVE BUG.** The boot auto-preload ran at +1.5 s while the preload list only finished loading at +3.5 s, so the in-memory map was still empty and every launch re-sent all 11 preload requests - the user read it as "my preloads are not being saved". When refreshed state drives a decision, AWAIT the load that populates it (2026-11-01).
- **A GUARD THAT EXTRACTS CODE MUST BOUND BY A STRUCTURAL END MARKER, NEVER A LENGTH CAP.** A 2600-char cap failed a correct function; widening it to 4200 spilled into the NEXT handler and falsely accused it of a file read. Extract to the closing delimiter and assert it was found (2026-11-01).
- **A PATCH ANCHOR MUST DETECT THE FILE'S EOL AND BEGIN WITH A NEWLINE.** CRLF files fail every `\n` multi-line anchor (22 anchors, one batch), and an indentation-only anchor matches as a substring of a deeper-indented line (10 spaces matched 12 in three call sites) (2026-11-01).
- **A FRESHNESS KEY MUST NOT NEED THE CONTENT OF THE FILE IT IS CHECKING.** The Stage 1 pack check used each slide PDF's PAGE COUNT, so deciding "is the saved pack fresh?" made every start open and parse ~908 MB of decks — the exact read the check existed to avoid. Key on METADATA (path + byte size + mtime) or a hash stored at write time, and RE-KEY stored records in the same one-time migration when the key's form changes, or every record reads stale and regenerates needlessly (2026-11-01: 39 packs moved + re-keyed, 0 regenerated; the first migration kept the old key and would have regenerated all 39).
- **A PACK/RECORD WRITE MUST NOT GO THROUGH THE TRACKING WRITER.** `writeTopicSection` bumps `lastUpdated`, which is the Preload staleness key — a Stage 1 pack written through it would discard every Preload for the topic. A generated side-record mirrors `writeUserNotes` (splice only its own fence, never bump `lastUpdated`) (2026-11-01).
- **AN `edit` ANCHOR MUST NOT BEGIN WITH LEADING WHITESPACE.** Leading spaces/tabs at the very start of oldString/newString are trimmed, so `"  // x"` matches `"// x"` — the edit silently reports "identical" and never applies. Include the PRECEDING line so the indentation sits inside the string (2026-11-01: four no-op edits).
- **A WALL-CLOCK COST MUST BE ATTRIBUTED BY MEASUREMENT, NOT BY GUESS.** The 24 s boot pass looked render-bound (86 deck rebuilds) and was dominated by 908 MB of slide-PDF reads per start - the `files:read-file-bytes` lines were already in the log I had read (one naming 33,182,885 bytes). Sum every step's measured cost (bytes read, IPC round trips, DOM rebuilds) BEFORE promising a post-fix number; a fix aimed at the wrong term ships a promise the next log contradicts (2026-10-31, the boot resource-storm round).
- **AN APPROVED PLAN ITEM IS NOT DELIVERED BY A LOOK-ALIKE CHANGE.** "Read all 58 packs in one call" was implemented as a main-side parse cache: the 58 round trips stayed and the parse was never the bottleneck. Deliver the measurement the plan named, or say plainly which item changed and why (2026-10-31).
- **TWO EDITS TO ONE FILE MUST NOT EACH BE COMPUTED FROM THE ORIGINAL TEXT.** A two-replacement script read the file twice and computed both results from the SAME original string, so the second write silently reverted the first (the new TOP TRAPS lines vanished). Splice back-to-front, or recompute after each mutation, and grep the file afterwards to confirm every replacement landed (2026-10-31).
- **A TRUNCATION CHECK IS NOT A VISIBILITY CHECK.** The home-layouts case passed 8/8 while every Timeline lane title rendered at **0px height**: its only name check was `scrollWidth > clientWidth` (horizontal ellipsis), which a zero-height element satisfies vacuously. Every layout assertion about a title must assert a RENDERED BOX (height ≥ ~10px, width ≥ ~20px, visible display/visibility/opacity, inside its card) as well as the text — not just overflow (2026-10-31).
- **A CARD IN A SCROLLING FLEX COLUMN MUST NOT BE ABLE TO SHRINK.** `flex-shrink: 1` (plus `min-height: 0`) lets a fixed-height lane compress cards below their content; the `nowrap`/`overflow:hidden` title is the child that silently collapses to 0px. A scrolling deck's items are `flex: 0 0 auto`; the container scrolls (2026-10-31).
- **A BOOT-TIME PASS THAT RE-RENDERS THE UI PER ITEM MAKES EVERY UI TEST RACY.** The Stage 1 auto-generate pass rebuilt the topics panel about twice per topic across 58 topics (~35s at boot), so a test that paints a temporary empty state inside that window is overwritten — the failure is the app's render storm, not the test's assertion. Tests that manipulate the deck must wait for the boot passes to finish, and the pass should batch its renders into one (FIXED 2026-10-31, OPEN report 18:44: the pass now batches a single deck render at its end - see `panelRenderBatchDepth` in renderer/js/renderer.js).
- **A `Get-Content -Raw` + `Set-Content` ROUND-TRIP IS NOT A STRING REPLACE — IT RE-ENCODES THE WHOLE FILE.** Decoding with the ANSI codepage and rewriting as UTF-8 (BOM) corrupts every non-ASCII character and changes line endings: on 2026-10-31 a four-string `img.src` fix ballooned `renderer/js/renderer.js` to 1,361 changed lines (1,171 mojibake matches) and needed a CP1252 round-trip to recover. Use `edit`, or a Node script with explicit `utf8`, for EVERY source-file change, however small — then `git diff --numstat` (hundreds of lines = re-encoded, not patched). — never repeat these)
- **A HARNESS/BUILD RUN MUST USE THE BACKGROUND-PROCESS RUNNER — THE SHELL IS HARD-CAPPED AT ~120s AND IGNORES ITS OWN `timeout` FIELD (2026-11-01).** In this Kilo environment the shell call dies at 120 s even when `timeout: 1200000` is passed; six 2026-10-31 runs and three 2026-11-01 runs died this way, and each kill can orphan the app and a billing RunPod pod (check pods immediately). Use `background_process` `start`/`monitor` from the first attempt, or split cases into under-two-minute groups; never quote a partial run.
- **A GREEN LAYOUT CHECK CAN SHIP BLANK CARDS.** The 2026-10-31 Timeline/Unaided cards had no visible `.topic-name` while column counts, lane dots, card counts and menu buttons all passed. Every layout check asserts each card's title is non-empty, rendered and unclipped — and the AI still opens the screenshot.
- **THE LESSONS WRITE IS NOT CANCELLED BY "NEW CHAT".** The hand-off paragraph is the last WORK output, but the dated lessons entry, the TOP TRAPS line, the §0b tightening and the ledger entry (when the user supplied numbers) are still written in the SAME session; only the next task's implementation is deferred (user mandate 2026-10-31).
- **A MULTI-FILE PATCH SCRIPT MUST VALIDATE EVERY ANCHOR BEFORE WRITING ANY FILE.** Writing file-by-file leaves a half-applied batch when a later anchor drifts: on 2026-10-31 a trigger-table row copied from the architecture file failed in the contracts file AFTER the behaviour file had already been written, forcing a second patch script. Build every replacement, assert every anchor, then write.
- **A RANGED `read` WITH A LIMIT BUT NO OFFSET IS A TOP-OF-FILE READ.** The 2026-10-31 round did it four times in one pass even with the trap loaded. Pass `offset` AND `limit` every time; if two reads return the same first line, switch to `Get-Content -Skip N -First M`.
- **`git archive | tar` MANGLES BINARIES THROUGH POWERSHELL.** The first pre-change proof produced "Damaged tar archive (bad header checksum)" forever. Use `git worktree add --detach <temp> HEAD` for the HEAD comparison, run the case with `MST_SOURCE_ROOT`, then remove the worktree.


- **A PATCH SCRIPT THAT EMITS CODE FOR ANOTHER TEMPLATE LITERAL MUST DOUBLE THE ESCAPES TWICE.** The page-side scan lives inside `gnbEval(\`...\`)`; a patch script that builds that text inside ITS OWN template literal must write FOUR backslashes (`\\\\s`) to leave `\\s` in the file. The first 2026-10-31 build wrote `\s`, the file got `\s`, the page got `s`, and the traceability reader silently never matched (NO_TRACEABILITY_TEXT) - a code bug that looked exactly like a page change. Guard: the escape pin in `artifact-sweep-traceability.js`.
- **NEVER REUSE AN INDEX COMPUTED BEFORE AN EARLIER EDIT OF THE SAME STRING.** Changing `Status: PENDING VERIFICATION` to `Status: TRACKING` shortened the text by 10 characters, so an insert index computed beforehand landed 10 characters into the NEXT report heading and split it. Do all edits in one pass, recompute indices after the last mutation, or splice back-to-front - then re-read the seam.
- **A RANGED READ WITH A LIMIT BUT NO OFFSET IS A TOP-OF-FILE READ.** Passing `limit` alone re-sends the file top; the 2026-10-31 round did it three times on one 1692-line file. Pass `offset` AND `limit` together; if two consecutive reads return the same first line, switch to a bounded `bash` range read instead of retrying.
- **A SPECULATIVE `edit` IS A LANDED CHANGE.** An edit issued without a concrete, pre-decided anchor (a stray `void hasFeedback;` added to a file I had not planned to touch) matches and lands like any other; the revert costs a second request and leaves a dirty diff. Decide every anchor BEFORE the batch; issue nothing you cannot name in the plan.
- **A GUARD CASE'S OWN REGEX IS CODE — TEST IT AGAINST THE REAL SNIPPET IN THE SAME CALL.** A malformed pattern (`/-->\s\*\(\\d\{2\}\)/`) failed the first run for the TEST, not the code. Prefer `includes()` for a fixed snippet; only when a pattern is truly needed, prove it matches the actual line before shipping.
- **A TERMINAL PIPELINE STATE IS NOT THE USER-VISIBLE RESULT.** `done` means the notes and the artifact GENERATION finished — NOT that the AI Lecture files are on disk. Mapping a terminal state to a strong label ("Ready", green 100%) without stating what it guarantees ships a lie the user acts on (the first build of 2026-10-31 did exactly that).

- **A RANGED READ THAT RETURNS THE FILE TOP RE-READS THE FILE - the offset was never applied.** Four consecutive reads of the same 340-line region in one 2026-10-31 pass, all because `offset` was omitted from the call. Pass `offset` + `limit` together on every call; two identical first lines = switch to a `bash` range read, do not retry. (A 2026-10-30 entry logged the same trap three times.)
- **A PROCEDURE RESTATED IN TWO PLACES MUST BE UPDATED IN BOTH.** When the user changes how a check works, the rule file AND the report/instruction block that mirrors it are ONE edit - a stale mirror is a contradictory instruction the next session will follow. (2026-10-31: the PV scope had a mirrored copy inside a TRACKING report.)
- **`mods_to_make.md` IS NOT GITIGNORED IN THIS REPO.** `git add -A` would commit the user's private scratch/report file; stage explicit paths only, and leave that file uncommitted unless the user asks.
- **A GREEN CASE CAN SHIP AN UNREADABLE SCREEN.** A passing functional check says nothing about clipped columns, fields running off panels, text truncated with no tooltip, or controls buried under other elements. The built-in visual audit (§2c.2) must pass, and the AI must OPEN every screenshot and judge function + intuitiveness + readability + understandability + aesthetics. A layout that clips data is a FAIL even when every value is correct in the DOM (2026-10-30: the Usage tables' Share/Failures columns ran off a ~320px CSS-column card and the advisor report scrolled under the top pill; the first report missed it because it read source, not the pixels).
- **AN `edit` THAT REPLACES A CALL INSIDE A WRAPPER CAN DROP THE WRAPPER — diff the hunk.** The tool matched `onDelta({ type: 'done', … })` as a substring of `if (onDelta) onDelta({ type: 'done', … })`; the replacement deleted the `if (onDelta)` guard and the edit still reported success (2026-10-30). After ANY edit touching a condition, guard, loop header or call-wrapper, run `git diff <file>` and READ the hunk — the diff is the only proof the wrapper survived ("Edit applied" is not).
- **AN EXTERNAL FIELD THAT ALWAYS READS NULL/0 IS A SILENT OUTAGE, NOT A DEFAULT.** The provider header (`x-openrouter-provider`) was documented as the source and was NEVER sent — 962 rows, the only 2 successful ones both null; the nested reasoning/cache-write counters read wrong paths and were always 0. Capture ONE real response, print the raw object, and assert the required field is non-empty BEFORE calling the feature done (2026-10-31).
- **A RECORD THAT LAGS THE REPLY IS A FOLLOW-UP PATCH, NEVER A BLOCKER.** OpenRouter's `/generation` record 404s at 0/0.7/1.5s and succeeds at ~3s; blocking the done delta on it would add seconds to every reply. Emit what is known now (the real charge from `usage.cost`), keep the stream channel open, and patch the SAME row by `requestId` when the record lands — never a duplicate row (2026-10-31).
- **AN API RESPONSE SHAPE IS READ FROM A REAL RESPONSE, NEVER ASSUMED.** `/models/<id>/endpoints` returns `{ data: { id, name, endpoints: [...] } }`; reading `data.data` as an array yielded ZERO providers for a day and silently killed the advisor's cheapest-provider recommendation. A model id's `/` must be encoded per SEGMENT (encoding the whole id 404s) (2026-10-31).
- **NEVER FABRICATE HISTORY TO "FIX" OLD ROWS.** Usage rows written before a capture existed stay blank and are labelled unknown; inventing a provider/cost for them is fabricated data, not a fix (2026-10-31).
- **THE CATALOG PRICE IS PER TOKEN — NEVER DIVIDE BY 1e6 AGAIN.** OpenRouter's `pricing.prompt` is USD per token; the cost is `tokens × price × 100` cents. The old renderer divided by 1e6 a second time, so every logged cost was 1e6 too small (2026-10-30; the behavioural cost check caught it). The renderer and the advisor share `computeCostFromPricing` — change them together.
- **A POST-DOWNLOAD VERIFY GUARD MUST NOT TEST A LIST THE DOWNLOAD LOOP ALREADY DRAINED.** The auto-slide-advance trigger (2026-10-26) gated `ensureForTopic` on `entry.missingAudios.length > 0` inside the sweeper's verify block — but both download paths (gnb-tab.js splice + the agent filter) removed each part from that list the moment it verified on disk, so the condition was ALWAYS false when the verify block ran: the fully-implemented feature NEVER ran once (no log line, no slide-advance.json, no transcripts dir — the absence trio is how the diagnosis was proven). VERIFY A TRIGGER AGAINST THE GROUND TRUTH: "did new audio land?" is answerable from the FILE (the radar sweep detects the .m4a itself, 2026-10-27 the user's design), never from a sweeper bookkeeping list the loops mutate (2026-10-27, the auto-slide-advance round).
- **A PATCH ANCHOR'S UNICODE IS PART OF THE MATCH.** The instruction/rules files use em-dashes (—) and typographic quotes; an anchor retyped with ASCII hyphens fails the WHOLE patch. When a patch aborts with ANCHOR NOT FOUND on a line you are sure you read, diff the punctuation first (2026-10-27: two whole-patch retries died on em-dash vs hyphen).
- **AN ANCHOR THAT ASSUMES A HEADING YOU HAVE NOT READ IS A RETRY YOU DID NOT NEED.** The first splice into `03-mst-contracts-notes.md` anchored on a heading I remembered ("#138 · 2026-10-27 — THE DUPLICATE-STATUS BUG") that was actually `#137` — `oldString not found` on the first attempt, and the retry with the line I had genuinely read landed first try. NEVER build the first anchor from memory of a heading/number; grep the real line in the same pass you write the splice (2026-10-27, the regenerate round; same class as the 2026-10-26 truncated-anchor failure).
- **A DEV TOOL'S FIRST RUN FAILS ON SEAMS, NOT LOGIC.** The preview tool hit a wrong require path (scripts/ -> ../), a CDP default-port fallback (9222 for a 9333 endpoint), and an injection-vs-navigation race; and ONE TOPIC_MISMATCH aborted a multi-topic run because per-topic work was not isolated (2026-10-27). Budget one run-fix-run cycle, resolve paths/ports in a --dry pass first, and wrap per-unit (per-topic) failures.
- **THE SPAWNED-PROCESS EXIT EVENT IS NOT LIFECYCLE TRUTH — PROBE THE RESOURCE, NOT THE HANDLE.** The auto-sweep's Chrome launched, the debug endpoint came up, then the chrome.exe handle exited code 0 while the REAL Chrome kept running detached — `isRunning()` (which read only `!!chromeProc`) flipped false and the sweep's close-after-pass skipped the close, leaving Chrome open and focused (2026-10-27, report 19:08). The endpoint (`/json/version`) is the source of truth: probe it at exit, at launch (reuse an answering port), and in kill (Browser.close the detached browser). Same exit-0 lie as §2d's exe, arriving through the controller.
- **A REBUILD THAT APPENDS A HARDCODED STATUS LINE + A PARSER THAT LETS THE LAST LINE WIN = THE APP DISPLAYS THE WRONG STATUS.** `updateReport` rebuilt a report block as `[heading, 'Status: ' + requested, ...buildReportBlock(...).slice(1)]` — but buildReportBlock bakes its own `'Status: OPEN'` first line, so every in-line status edit wrote TWO Status lines, and parseReports overwrote on each `Status:` line so the stale OPEN won. A block has EXACTLY ONE Status (the first is real; a second is a stale duplicate — warn + keep first) (2026-10-27, reports 15:07/15:05).
- **A PENDING-VERIFICATION CHECK IS EVIDENCE-ONLY — NO FIXES, NO CODE, NO REBUILD.** A "check the Pending Verification reports" request means OTHERS scan the logs for positive/negative evidence and may write ONLY the `Status:` line + the appended Verified-Failure evidence. Fixing a broken PV report, or touching the app to "help" the check, turns a PV pass into an implementation round the user did NOT ask for — the fix belongs to the OPEN-reports round or an explicit user ask (2026-10-26, the user's scope clarification).
- **A PATCH SCRIPT THAT CAN ABORT MUST WRITE ITS OUTPUT BEFORE THE FIRST ABORT PATH.** The status-flip script called `process.exit(1)` when one report was already flipped and never ran `writeFileSync` — the flips PRINTED but nothing hit the disk. Log and continue, or write first; never exit before the write. AND: a PowerShell here-string's closing `"@` belongs on its OWN line, or the parser reports "missing the terminator" and nothing runs (2026-10-26).
- **A NEW-FEATURE CLOSE HAS THREE MANDATORY PARTS: the §0a.7 TRACKING offer, the §5 harness offer, and the §0c token/price ask — ONE close block, never one without the others** (2026-10-26: the ledger-sync round closed with the harness offer + the numbers ask but NO tracking offer, and the user called it out; the tracking report was created on request). And a pre-commit check of `mods_to_make.md` reads the TOP of the `## Reports` section (newest-first), never the bottom — the 2026-10-26 round grepped the bottom and missed a report filed before the commit.
- **A "WAIT UNTIL STABLE" LOOP WHOSE BREAK DEMANDS A NONZERO READING BURNS ITS FULL BUDGET ON THE ZERO CASE.** The sweep pre-pass settle loop (`while (__settleGuard < 20)` with `if (now > 0 && now === __prevPending) break`) NEVER broke when 0 pending rows existed — every sweep with nothing to approve stared at the rendered library for the full 5 s. A settle loop breaks on FIRST DETECTION or after a few quick reads; a zero reading is a legitimate state (2026-10-25, report 15:13).
- **A SWEEP CONSUMING A TOPIC'S ARTIFACTS MUST CONSUME THE TOPIC ATOMICALLY — NOT PART BY PART AS EACH PART ARRIVES.** Downloading the first completed artifact + clearing its dot leaves a stray "seen" artifact when the sibling finishes later and the per-topic cleanup had nothing to pair it with. Probe ALL unseen artifacts, build per-topic finished-coverage, and download ONLY a topic whose entire missing set is finished (2026-10-25, report 15:16).
- **A MORPH IS ONE ELEMENT GROWING BETWEEN TWO CSS STATES — IT IS NOT A POPUP BESIDE THE CIRCLE.** The annotation circle should transition into the card shape (one entity); a separate popup element is a different element with different constraints and reads as a popup, not a morph. Put the card INSIDE the dot; width/height/border-radius transition from circle to card at the same origin (2026-10-25, report 14:56).
- **A REPORT WITH A SCREENSHOT IS SPECIFIED BY THE IMAGE — A TEXT-ONLY MODEL MUST NOT TOUCH IT.** If the active model cannot read image input, the report is left completely untouched (status included) and the user is told plainly; only an image-capable model (or an explicit per-conversation override) may alter it (2026-10-25, §0a.7).
- **ONLY EXPLORER.EXE BOOTS THE APP ON THIS MACHINE - `start` AND `Start-Process` BOTH EXHIBIT THE EXIT-0-WITHOUT-BOOT TRAP.** Verified 2026-10-25 with `-PassThru` (the spawned PID exited 0 within ~4 s, no boot line) and with redirected stdio (same). When a standing rule names THE launch mechanism ("ALWAYS launch via explorer.exe", §2d), apply it after ONE failed alternative - do not enumerate more. The `dist` auto-launch therefore uses explorer.exe; a brief File Explorer window may appear (that is the shell's launch path, not a bug).
- **A ONE-TIME MIGRATION IS A SCRIPT YOU RUN IN THE SESSION — NEVER BOOT CODE.** The 2026-10-25 flat-key ledger migration ran in the app's boot path and blocked startup ~16s (log 09:32:35→53) re-checking 505 unresolvable legacy rows with a full tracker-doc read each. The user's directive: "you were supposed to do it here, not build it into the app." It now lives in `scripts/migrate-flat-ledger-keys.js`, ran once against the real ledger (backed up, idempotent), and the app contains NO migration logic. If it is a migration, it is not a feature (2026-10-25).
- **INDEPENDENT TOOL CALLS SPREAD ACROSS TURNS WASTE REQUESTS.** The price check (bash), config read (read), and config edit (edit) were 3 sequential turns when the first two are INDEPENDENT — they should run in PARALLEL in ONE message. The edit depends on the read, so 2 turns minimum, not 3. Plan the whole layer's independent ops FIRST, batch them in one message (2026-10-25).
- **A REQUEST FIELD THAT MUST BE AN OBJECT MUST BE NORMALIZED — never forwarded verbatim.** The Settings "Provider routing" box holds plain text; OpenRouter's `provider` field must be a JSON object, so a plain slug ("baidu/fp8") sent as-is gets the WHOLE request rejected (HTTP 400 "provider: Invalid input: expected object, received string") and every preload/annotation fails. Accept the easy input (a bare slug becomes `{ only: [slug] }`) and IGNORE an unusable value instead of failing the request (2026-10-25).
- **A BOOT DATA-LOAD THAT THROWS SKIPS EVERYTHING AFTER THE THROW.** The settings-restore in `boot()` referenced a block-scoped `ratioValueEl` declared up in the settings wiring (out of scope), so the load aborted with "ratioValueEl is not defined" and the favorites list, the API-key restore and the ready notification were ALL silently skipped — the user read that as "my data was cleared" (2026-10-25). Declare a helper in the scope where it is USED; a ReferenceError mid-`.then` is a silent feature outage, not a visible error.
- **`window.prompt()` IS UNSUPPORTED IN ELECTRON** ("Uncaught Error: prompt() is not supported.") — a rename flow must use an inline input (2026-10-25). And a function that references a module name declared only as ANOTHER function's LOCAL throws and saves nothing — check the scope before reusing a name like `dataApi` (2026-10-25).
- **A LEDGER'S DOLLAR AVERAGE IS SPEND, NOT A RATE.** If prices fluctuate (a discount day) or the provider changes, averaging the ACTUAL dollars blends rate eras. A PREDICTION must re-price the historic TOKENS with LIVE prices, never historic dollars. Show the effective $/1M paid per provider and flag a rate that VARIED (2026-10-25).
- **TOKEN COUNTS DO NOT TRANSFER BETWEEN MODELS.** A different model has its own reasoning tokens and its own step count, so borrowing one model's tokens to estimate another is INVALID. SAME-SIZE is fine because it uses ONE fixed token profile as a rate yardstick, identical for every model (a rate comparison, never a usage prediction); but a never-used model has NO same-work number and must be shown as a labelled projection, never ranked (2026-10-24).
- **A SESSION OBJECT THAT OMITS A FIELD THE RESUME PATH READS IS A SILENT EMPTY-DATA REGRESSION.** When a feature adds a payload field the RESUME path derives from (the derive's eedbackRaw, the card cardOverrides), save AND restore are edited in the SAME commit and a guard asserts BOTH sides - a session saved without them let a resumed review derive from EMPTY data after a rebuild (2026-10-25).
- **A CROSS-MODEL PRICE COMPARISON MUST HOLD SOMETHING CONSTANT.** Comparing each model at its OWN observed conversation size compares the TASKS, not the models - two honest bases exist: SAME-SIZE (one shared token profile: a pure rate comparison) and SAME-WORK (each model's own size: real cost per conversation). Report BOTH and compare like-for-like within a `taskType` (2026-10-24).
- **A GUARD PINNED TO AN OLD VERSION STRING GOES RED THE MOMENT YOU BUMP IT.** Bumping the instructions to v4.18 broke the v4.17 pin in the same file - update the pin IN THE SAME commit as the bump (2026-10-24).
- **A FORMAT CHANGE MUST STAY BACKWARD-COMPATIBLE.** The report block gained Priority/Tags/Title lines; an old block without them still parses (title = its date stamp, no tags, no priority) and the file is only ever rewritten one block at a time, matched by its heading (2026-10-24).
- **A PANEL MUST BE READY BEFORE YOU MOVE ITS CHILDREN.** The Settings tabs MOVED each .settings-card into a tab panel; the grouping is keyed on the card's heading text, so an unmapped heading silently strands a panel - the builder sends leftovers to General and logs the tab count (2026-10-24).
- **DECORATIVE DATA MUST NEVER WITHHOLD CONTENT.** Awaiting the slide-coverage load before the feedback cards rendered could delay or hide a card for an optional "Show Slide" feature; an optional load must be bounded + try/catch so it can never block the content it decorates (2026-10-24).
- **A RESULT OF ZERO MUST BE LOGGED.** A pass that does nothing logs nothing, so "found 0" is invisible - only "approved N>0" logged and the missed Review buttons hid for days. Log the zero (2026-10-24).
- **A PANEL READER WITHOUT THE PANEL’S READINESS WAIT SILENTLY READS NOTHING.** The Review pre-pass queried the GNB Studio panel the instant it opened, before the artifact list drew, found zero pending-review rows and approved nothing - while the same pass downloaded 3 audios. When one reader of a page region waits for it to draw, EVERY reader of that region must wait the same way (2026-10-24).

- **TWO SIDES OF A PIPELINE MUST AGREE ON CASE-SENSITIVITY.** `ensureNotesStartWithTopic` (case-insensitive) passed the notes through unchanged; the page-side paste guard (case-sensitive) then aborted with TOPIC_MISMATCH — a case-sensitive guard after a case-insensitive normalizer is a silent trap that only fires on real data. Align the guard with the normalizer + contract #89's exact-but-case-insensitive standard (2026-10-23, "Osteopathic Considerations in Renal").
- **A log line that can FAIL a job is a defect.** Diagnostics go in try/catch; the failure reason travels to every hop.
- **A FACT ONLY THE LIVE APP CAN ANSWER IS NEVER A RECORDING'S JOB.** The recorder drives real Chrome; the app's window is Electron's own Chromium. And a fact the app never needs (because it never looks for it) is worth nothing.
- **A `let` DECLARED BELOW ITS FIRST ASSIGNMENT IS A BOOT CRASH.** `node --check` cannot see a temporal-dead-zone error — declare every module-level variable next to the others, above its first use.
- **A PARALLEL SESSION'S `git add -A` CAN SWEEP UP YOUR WORK.** Before committing: `git status` AND `git log --since=10.minutes` — then say plainly in the summary if your code landed in someone else's commit.
- **A GUARD THAT ASSERTS A PROXY FAILS ON CORRECT CODE.** Assert the property that matters (the file lands inside the folder), not a string proxy (the name has no dots).
- **A removed block leaves DANGLING REFERENCES.** After any removal, grep the whole file for every removed identifier — `node --check` cannot see a ReferenceError.
- **A guard that was ALREADY FAILING at HEAD is a stale pin, not your regression.** Prove it with `git show HEAD:<file>` before blaming yourself.
- **Never shorten a SEARCH/ANCHOR block.** Kilo's `edit` is an EXACT match — a truncated line fails the whole call.
- **A multi-line `edit` on a CRLF file needs the CR.** The rules files are CRLF — use a temp script for multi-line edits there.
- **An inline `node -e` regex with `^` is MANGLED by cmd.exe.** Regex work goes in a temp script file, always.
- **A capture tool's probes go stale with the layout.** Update the selectors in the SAME commit — the capture's REPORT is what the next session reads.
- **A source-level check proves the CODE, not the SCREEN.** Visual claims need a screenshot you actually OPEN.
- **A cache that outlives its owner needs an OWNER ID.** Clearing it at the next write is not enough when the next write is conditional.
- **Never trust a substring match against a human-chosen name.** "Renal I" is a prefix of "Renal II" — use exact matching.
- **Never measure a box that is mid-transition.** Wait for the transition to end (with a fallback) before sizing from it.
- **A test that has never been seen to fail is not evidence.** Run it against the pre-change source.
- **A guard that iterates a list must assert the list is NON-EMPTY first.** Otherwise it passes vacuously.
- **The app log has a TIME but no DATE.** It spans days: read the window in ASCENDING line order and check the timestamps.
- **A script's exit code is not proof.** Verify the artifact's mtime (the build), or the disk (the notes).
- **A multi-line `edit` OLD-STRING re-typed from a cleared context fails.** Re-read the region before quoting it.
- **The first visible response MUST carry the cost & quality confirmation, always.** The model name is stated ONLY when the user explicitly requested the price check — see §0b (the "must name the model" rule was removed 2026-10-23).
- **A task that edited app code but names no read-before-touching notes is INCOMPLETE** — the off-file notes only work if the AI searches them; the §1 Tier 1.5 gate makes the named reads a checkable deliverable (2026-10-23).
- **Before implementing, post the findings + the plan and STOP for the user's approval** — see §0e (the plan gate).
- **Never write a plan file.** Everything presented before implementing goes in the CHAT, only (§0e items 6-7).
- **Never run the harness automatically** (`node scripts/test/run.js`): offer it, and run it only on the user's explicit word.
- **A GUARD WRITTEN AFTER THE CHANGE CANNOT PROVE IT CAN FAIL.** Write the guard FIRST, watch it go red against the pre-change state, then make the change.
- **A MIGRATION THAT MOVES CONTENT MUST BE IDEMPOTENT** (or it empties the destination on the second run). Assert the source still holds the blocks; refuse if the destination exists.
- **A HELPER MUST ACCEPT EVERY SHAPE ITS CALLERS HOLD.** The alias pass read `e.name` (the flat drop shape) and silently did NOTHING on rows-shaped entries `{ slideIndex, concepts }` — the guard EXECUTES helpers, which is how it was caught (2026-10-26). A helper that works for one caller can be a silent no-op for the next.
- **A SPLICE SPANNING COMMENT BLOCKS MUST ASSERT WHAT IT SPANS — and run `node --check` in the SAME call.** The `];` that closed the checks array sat between the CHECK 8 and CHECK 9 comment blocks; the comment-anchored splice ate it (2026-10-26). Re-inserting a brace at the right NESTING LEVEL is the second failure mode: inside the object is not after it.
- **A BEST-FIT ANCHOR ROUND WITH NO EMPTY SLIDES MUST SCAN THE WHOLE DECK.** A missing concept with a fully covered deck still needs its nearest-context anchor — bailing when `subImages.length === 0` strands the concept forever (2026-10-26, live repair: 10 of 21 topics had 0 empty slides).
- **A REPORT FILED MID-SESSION IS VISIBLE ONLY ON A FRESH READ.** Two reports (12:39, 12:40) arrived while the implementation ran; the fresh top-of-Reports read before the close caught them — the existing lesson worked exactly as designed (2026-10-26).
- **A GROUP WITH NO `###` CHILDREN IS ALREADY CONCEPT-LEVEL.** Do not count it as an unfinished mapping — there is nothing narrower to map it to (this mistake inflated a real count from 75 rows to 159).
- **AN AUTO-DERIVED MAP ENTRY MUST BE ADDITIVE.** When a rule infers a more specific name, the group name STAYS in the row; a rule that REPLACES it produces wrong slides for every card.
- **MEDIA ATTACHMENTS BLOW THE CONTEXT.** Read image batches in small pieces (2-3 at a time) and write what you derived to disk in the SAME turn, so the expensive read is the only thing at risk.
- **ONE CALL PER LAYER — never one request per file, per read, or per verify.** Plan the layer, then execute it in one script.
- **THE COST LEDGER HOLDS ONLY REAL MEASURED NUMBERS.** Never write a placeholder, zero, or estimate to `scripts/token-usage.jsonl` — not for tokens, not for the price, not for the model (2026-10-23: a 0,0,0 triplet was written and the user called it a critical failure) — when a value is not visible, the ledger is left UNTOUCHED and the retrospective names the missing values so the user can supply them.
- **THE COMPLETION ASKS FOR THE TOKENS *AND* THE PRICE *AND* THE MODEL.** The ledger only fills when every conversation reports its real data — at the end of EVERY task, when the numbers are not visible, the AI MUST ask the user for input/cache/output AND the price (and the model — auto-detect it from `.kilo/kilo.jsonc` when possible, otherwise ask) in the final response, and write the ledger from exactly what they supply (user mandate 2026-10-24).
- **REASONING TOKENS ARE BILLED AS COMPLETION — never price a conversation without them.** A cost model that uses only `output` is WRONG: the validated model is `input*$prompt + cacheRead*$cache_read + (output + reasoning)*$completion`, proven to 6 decimals against a real $0.101408 conversation (2026-10-24).
- **A RETROSPECTIVE THAT ONLY TALKS TO THE USER REMEMBERS NOTHING.** The dated entry in `01-mst-behavior-lessons.md` + the TOP-TRAPS line + the §0b tightening ARE the memory — written in the SAME session, before "done" (user mandate 2026-10-24). A completion that names its waste but logs nothing ships that waste to the next conversation.
- **NEVER RECONSTRUCT A MULTI-LINE EDIT ANCHOR FROM MEMORY.** Re-read the target region in the same pass and copy the text verbatim — on 2026-10-24 the tracking-form section anchor rebuilt from a cleared read cost three retries, and an extra trailing brace was smuggled in that way. A failed `edit` is a re-read signal, never a retry-from-memory signal (the same lesson as the stale-pin trap).
- **AN ASAR IS REGENERATED FROM THE LIVE SOURCES ON EVERY BUILD.** After `npm run dist` succeeds and the exe mtime is fresh, verification is OVER — do NOT pry the asar open to "confirm" a change; the build already did (2026-10-23: ~6-8 wasted requests, and @electron/asar's leading-backslash key made the check itself lie).
- **A CONVERSATION COSTS THE SUM OF EVERY REQUEST'S CONTEXT — the rules AND the history are re-sent every turn.** Fewer, bigger turns beat many small ones; print only what the next step needs (a narrow `Select-String`, not a whole file); a subagent's report lands in YOUR context, so ask for ten lines, not a page; and a long chat reply costs twice (its own output, then the next request's input).
- **A TOOL THAT CANNOT SURVIVE THE MOMENT YOU ARE RECORDING DESTROYS THE EVIDENCE.** Prove the recorder can capture the flow's hard moment (a reload, a shadow root) with its OWN test BEFORE asking the user to run it. A failed run that names a tool defect is an engineering task, not a user task (see §16.1b).
- **A RECORDING-DEPENDENT FIX WAITS FOR THE RECORDING.**
- **A GUARD PIN ASSERTING THE OLD FORM OF A CHANGED CALL IS A LICENSE TO REGRESS THE NEW FORM.** When a call site gains (or loses) an argument, the pin asserting the OLD text starts failing at HEAD — a red guard that "predates your change" — while the NEW broken form passes. Update the pin to the NEW form IN THE SAME STALE-PIN PASS, and pin the signature that makes the new form valid (2026-10-24: `openConceptSlideTabFromCard(name, topic)` crashed because `topic` was never in `buildFeedbackCard`'s scope; the old `(name)` pin was red at HEAD and hid it).
- **A REMOVED HELPER LEAVES CALL SITES BEHIND.** After a removal batch, grep the WHOLE file for EVERY removed identifier — `node --check` cannot see a ReferenceError, and a call site inside an event handler only fires when the user clicks it.
- **A LIVE RENDER THAT REPLACES A PANEL CAN ORPHAN THE FINAL RENDER.** The final render's buttons were built into a detached element. The live render must target the SAME element the final render uses, and the final render must claim ownership (cancel the pending timer, refuse a later live render).
- **REPORTS FILED AFTER YOUR CONVERSATION STARTED ARE IGNORED — DO NOT RE-READ FOR NEW ONES (user mandate 2026-10-31).** The scope is the report list from the FIRST read of the section in this conversation; a block the app writes later is not part of this round, is not read, is not fixed and is not even mentioned unless the user names it. This SUPERSEDES the old "re-read right before the final commit" rule. (The 2026-10-21 originals — two reports filed at 07:58/08:04 — were a real problem then; the user's 2026-10-31 mandate replaced that behaviour.)

- **A PAGE THAT DRAWS ITS LIST ONE ROW AT A TIME CAN BE READ HALF-BUILT.** A scan that finds "no new items" must prove the list STOPPED CHANGING before it may end a pass. Only a positive "the list is empty" marker is an instant proof; a settled reading is the other one. Closing on the first zero is how the sweep threw away artifacts that were still on their way (2026-10-21).
- **THE USER'S OWN BROWSER BEATS YOUR LOG.** When the user says they SAW something, record the page and re-read the live state before theorising. My log reading produced a confident, wrong mechanism; the user's own browser check was the truth.
- **A PATCH SCRIPT THAT INJECTS CODE NEEDS ITS ESCAPES DOUBLED.** A
newline escape inside a template literal is a REAL newline: the script writes a
broken string literal into the source and only a syntax check catches it. And a
guard's regex must be specific to the feature it guards - a "no cap" check that
also matches an unrelated "slice(0, 120)" in the same file proves nothing.
- **A BANNED-PATTERN LIST MUST NOT MATCH ORDINARY CODE.** A guard that banned
the bare text `exec(` to prove "no shell" matched `RegExp.exec(` in correct
code and failed a good file. Ban the SHELL (`execSync`, `spawnSync`,
`child_process`), never a substring that ordinary code contains.
- **NEVER PATCH A JS FILE WITH POWERSHELL STRING REPLACEMENT.** PowerShell
mangled the quoting twice in one session (`''string''` became a broken literal,
and a double-quoted string did not double its escapes). Use the Edit tool or a
node script for source files; PowerShell is for running things.
- **AN ANCHOR MUST BE A LINE YOU HAVE READ, AND A DUPLICATE BLOCK NEEDS A
THIRD LINE.** Four of thirty anchors failed on the first run: a two-line block
that exists twice in the same file, a lowercase word, an indented tag, and a
row number that had moved. A patch script that asserts every anchor and
writes NOTHING if one fails turns that into a clean abort instead of a broken
build.
- **AN IMAGE-ONLY PDF HAS NO TEXT LAYER — OCR IT.** Before designing a search fallback, measure the PDF's text (`PyMuPDF get_text`); 0 chars means PDF.js can never find a word.
- **A SHARED RESOURCE'S RECOVERY PATH IS PART OF THE RESOURCE.** Two clients on one CDP connection need TWO drop-recoveries — fixing the AI Studio side's reconnect does not cover the shared GNB tab (2026-10-23: 4 jobs died at the paste while AI Studio sailed on).
- **A STALE SELECTOR IS NEVER A SINGLE COPY.** After fixing a regex/selector, grep the WHOLE enclosing function for sibling copies — a find that matches but a patch that misses is a silent no-op.
- **A READINESS RESULT IS A SNAPSHOT, NOT A LEASE.** `PREP_DONE` at start() proves nothing about the socket minutes later at paste time — re-verify right before the action that needs the resource.
- **A SHARED RENDER TOKEN MAKES CONCURRENT BLOCKS BAIL.** A renderer with one global token can render only the last of N concurrent calls; await each block.
- **A QUESTION WHOSE ANSWER CANNOT CHANGE THE OUTCOME IS NOT A GATE.** After the fix is syntax-checked, the guard proven non-vacuous, the regression suite green and the build artifact fresh, verification is OVER — documentation provenance (who wrote which rule line), and any re-audit of a settled area, cannot change what ships. Note it once and move on (2026-10-23: the post-fix provenance spiral burned ~8-10 requests).
- **THE VISION MODEL'S COVERAGE MUST BE VALIDATED AGAINST THE CANONICAL REGISTRY.** An unvalidated concept name is a dead lookup; send the registry and drop non-canonical names.
- **A REPLICATED APP REQUEST STARTS FROM THE APP'S OWN OPTIONS OBJECT.** Read the settings + applyRequestOptions FIRST and mirror them (reasoning effort, provider pin, maxTokens EMPTY) — a max_tokens cap on a reasoning model returns empty content (12 empty replies across two benchmark runs, 2026-10-26). Smoke-call ONE cheap request before any multi-model batch (a field-name bug can kill a whole run), never spawn a placeholder wait process (read the running process's logs), and a benchmark's grade must separate MODEL quality from CONTENT ceilings — every model missed the same concepts because the DECKS omit notes content, so the ranking must not blame the models for a deck-vs-notes gap.

- **A SIGNAL SENT DURING BOOT CAN ARRIVE BEFORE THE RENDERER SUBSCRIBES.** The sweep sends `annotations:auto-generate` while the window is still loading (measured 2026-10-31: signal 11:42:29, renderer boot 11:42:30), so a subscriber-only trigger silently loses the whole pass. Any boot-critical pass needs a run-after-data-load fallback as well.
- **AN IN-MEMORY CACHE MAP IS EMPTY AT BOOT - READ THE PERSISTED CACHE FIRST.** A pass that checks the in-memory annotation map before loading the disk cache treats every topic as uncached and rasterizes every slide deck before the service reports its cache hit. One `loadAnnotationsForTopic` IPC read first keeps a boot pass cheap.
- **DEFAULT TO THE BASH RANGE READ FOR RANGED READS.** The `read` tool's `offset` is a separate optional field that was omitted FOUR times in the 2026-10-31 round despite the trap being listed twice; `Get-Content -Skip N -First M` cannot silently return the top of the file.

## 0e. THE PLAN GATE — post the findings + the plan, then STOP for the user's approval (user mandate, 2026-10-20)

**THE RULE.** Before ANY implementation pass — any code edit, any rebuild, any commit — the AI posts in the chat:

1. **WHAT IT FOUND**, with the evidence (the log line, the `file:line`, the screenshot, the sweep output). A finding without evidence is an opinion.
2. **WHAT IS BROKEN AND WHY**, in plain English (the user is not a coder).
3. **WHAT IT WILL CHANGE**, file by file — AND what it will deliberately NOT change (rule 13, no silent removals).
4. **EVERY DECISION THAT COULD REASONABLY HAVE GONE ANOTHER WAY**, with its recommendation (the ambiguous readings, the fork in the road).
5. **THE QUESTIONS THAT STILL MATTER** — this is the ONE chance to clarify anything ambiguous BEFORE the work, because after the first edit the interpretation is baked in.
6. **NO PLAN FILE — THE CHAT IS THE ONLY PLACE.** The AI MUST NOT write a plan file (no `plans/` artifact, no `open_plan`, no separate document of any kind). EVERYTHING presented to the user before implementing is presented IN THE CONVERSATION CHAT, and nowhere else — there is no other place for the user to look for it, find it and read it. (User mandate, 2026-10-20: "you are not supposed to ever write a separate plan file. Everything that you are presenting to me before implementing needs to be presented in the conversation chat only, not anywhere else for the user to look for and find and read.")

7. **THE CHAT POST IS COMPLETE AND UN-PADDED.** The chat carries ALL of it: the finding + its evidence, what changes (one line per file), the decisions (one line each), and the questions. It is NOT a summary of a document and it does NOT point at one — there is no document (item 6). Plain English, no duplicated text, no re-quoting the user's own words back at them, no code dumps. The user reads the chat and nowhere else, so anything missing from the chat is NOT communicated. (User mandate, 2026-10-20: "I just want you to give me all the info I need in this conversation.")


8. **PER-REPORT STRUCTURE - ONE BLOCK PER REPORT (user mandate, 2026-10-23).** When the plan covers MULTIPLE reports or issues (a "Reports" batch, a multi-item "Now" batch), the findings are presented PER REPORT - never spread by information type. For EACH report, in the SAME block, give: (a) a brief plain-English description of the issue, (b) what caused it, with the evidence (the log line / file:line / screenshot), (c) how you intend to fix it, and (d) anything else the user needs to know about that report (a decision the user must make, a limitation such as "I cannot see the screenshot in this session", a re-run the user must do to verify, what you are deliberately NOT changing). Then ONE short consolidated "what I will change, file by file" list plus the questions. Do NOT write one "findings" section, then a "causes" section, then a "fixes" section - the user reads each report as one unit. Keep the post concise: 3-6 lines per report, plain English (the user is not a coder), complete picture without an essay.

**Then the AI STOPS** and waits for the user's approval or corrections. The "carry on to the next message" reflex is exactly the failure this rule exists to prevent (2026-10-20: the Reports batch diagnosed four reports, IMPLEMENTED two of them, rebuilt, committed and pushed — and only then handed the user a summary of decisions the user never got to weigh in on, including one genuinely ambiguous layout reading).

**THE MODE LIMIT (and what replaces it).** The AI CANNOT read the session's mode and CANNOT switch it — there is no `switch_mode` tool in this harness (`tab` / `shift+tab` are CLIENT keybindings the USER presses; `/agents` picks the agent). So the plan gate is the EXECUTABLE substitute for Plan mode: the chat post gives the user the same review step, in any mode — with NO plan file to open. The AI should also REMIND the user, in its first response, that shift+tab (or `/agents`) puts the session in Plan mode for the next chat.

**WHAT IS NOT GATED:** answering a question the user asked (answering is not implementing); a read-only investigation; a task the user explicitly said to just DO ("fix it now", "run it", "make the change"); a one-line typo fix.

## 0. Who this project is for

The user is NOT a coder. Every explanation, log message, test instruction, and
plan must be understandable in plain English. Never assume programming
knowledge when communicating with the user.

The user tests the actual app on their real machine. The next AI's claim of
"done" is only valid when the user has verified the change manually (or,
when the user asks for it, the test harness `scripts/test/run.js` returns
exit code 0). **The harness is NEVER auto-run (user mandate 2026-09-18):**
the next AI's final response in every task MUST include plain-English
manual test instructions AND an explicit offer to run the harness — the
harness runs only on the user's request.

---

## 1. Context loading — TIERED BY TASK RISK

THE USER'S GOAL — verbatim priorities that guide every decision in this
section and every other section of this file:
- "Tasks must be performed COMPREHENSIVELY without introducing issues now or later down the line."
- "Future AI sessions must be able to understand and modify this codebase reliably."
- "Token usage should be cost-effective." (THIRD in priority — see below.)
- "When in doubt, prioritize functionality and visibility for the AI, even if it uses tokens. I want the AI to be able to properly make modifications efficiently, even if it is slightly more cost."
- Standing risk to design against (user's own words): "if you don't load the entire script, you might not consider the rest of the script when making modifications, which might break some functions or cause inefficiency."
- Scope discipline: "account for every single function, activity, and feature that exists currently so you don't remove anything."

In short: correctness first, future-AI visibility second, token savings
third. A saved read that causes a silent regression is the worst possible
outcome and must never be risked for cost reasons alone.

Context is loaded in tiers. The intent: full visibility where hidden coupling
lives, cheap targeted reads everywhere else. Whatever the tier, NEVER edit
from truncated or remembered views of code (see "Always, regardless of tier").

### TIER TRANSPARENCY (mandatory output, every task)

In the visible response — not hidden reasoning — state briefly and in plain
English:
1. WHICH tier was selected for this task and the specific trigger that
   justified it (or why no Tier 2 trigger applied).
2. WHAT was actually read (files/regions) and what was deliberately skipped.
3. Any contract-registry lookups performed and which contracts were touched.
4. If the tier changed mid-task (e.g., targeted reads failed and escalated to
   Tier 2), say so and why.

Purpose: the user reviews these statements afterwards to retroactively tune
the tiers, triggers, and rules. Never omit or soften this report.

### Tier 0 — Contract registry (ALWAYS FIRST, every task)

Before analyzing anything, read `.roo/rules/03-mst-contracts.md`. It lists
every IPC channel, module singleton, hidden-window partition, log scope, and
v3 doc section format. Most cross-file questions are answered there without
opening whole files.

Then read the `// === Why this exists ===` block at the top of every file
the next AI plans to modify. These blocks are the code-level regression
firewall.

### Tier 0.5 — The AI Handbook (read right after the rules files)

After the three `.roo/rules/` files, read `AI_HANDBOOK.md` (the one-page
map). It is the routing table: which file owns what, which context-bundle
volume to load for which task, and the top gotchas. It is a MAP, not a
contract — the contract registry and the code win if it disagrees. Update
it when the layout changes (same commit as the change).

### Tier 2.5 — The context bundle (how to load the WHOLE app cheaply)

The full source is ~24,600 lines / ~300k tokens — too large for one context
window. `scripts/context-bundle.js` generates a condensed, READ-ONLY
snapshot (comments stripped string-safely, blank lines removed) split into
five volumes under `context-bundle/` (gitignored):

| Volume | Contents |
|---|---|
| `volume-01-core.md` | main.js + services + preloads + whisper-worker.py |
| `volume-02-renderer.md` | renderer/ (HTML + JS + CSS) |
| `volume-03-automation.md` | mst-automation.user.js |
| `volume-04-tests.md` | harness + cases + fixtures |
| `volume-05-instructions.md` | AI_Instructions/*.md (as-is) |

**When to use it:** a Tier 2 full-load is needed (the task spans the whole
app, or the user asks for a holistic explanation). Instead of reading every
source file, run `node scripts/context-bundle.js` (or `--volume <name>` for
one) and read the volumes.

**Rules (non-negotiable):**
1. **Regenerate before use** — the bundle is generated from the live files
   on every run; never read a stale copy. `--check` warns if a volume is
   older than its sources.
2. **The bundle is a LENS, not a source of truth.** The real files in
   `electron/`, `renderer/`, `scripts/` are the source of truth. If the
   bundle and the code disagree, THE CODE WINS (same staleness policy as
   the contract registry).
3. **Never edit the bundle** — it is gitignored and regenerated. Edits go
   in the real files.
4. **Re-read the REAL file before editing it** — the bundle strips the
   `// === Why this exists ===` blocks and history comments, which the AI
   must still read in the file it plans to modify (Tier 0 rule above).
5. **`package-lock.json` is never read** — auto-generated dependency noise
   (~50k tokens). The AI must not open it for context.

### Tier 1 — Targeted load (DEFAULT for localized changes)

For adding/modifying logic inside ONE known feature:
1. Search the target file for the feature's anchors and read each enclosing
   function COMPLETELY — never from a truncated slice.
2. For every contract touched (IPC channel, module singleton, hidden window),
   also read the other side's region listed in the contract registry.
3. Line numbers shift after every edit: re-search immediately before each
   write to confirm the exact anchor text and line.

### Tier 1.5 — THE READ-BEFORE-TOUCH GATE (MANDATORY before the FIRST edit — user mandate 2026-10-23)

Before the first edit of ANY task that touches app code, the AI MUST:

1. **Run the trigger tables** — `.roo/rules/02-mst-architecture.md` §0.9 and
   `.roo/rules/03-mst-contracts.md` §0.9 — for EVERY feature the task touches.
   Read the named lesson/note FULLY (the helper below does this in one command).
2. **Grep the off-file notes** — `.roo/rules/02-mst-architecture-lessons.md`,
   `.roo/rules/03-mst-contracts-notes.md`, and `.roo/rules/01-mst-behavior-lessons.md` —
   for each feature keyword, and read every matching entry fully.
3. **NAME the reads in the chat** — the tier transparency MUST list them:
   "Read before touching: <file> — <entry>." A task that edited app code and
   names no read-before-touch notes is INCOMPLETE.

**The one-command helper:** `powershell -ExecutionPolicy Bypass -File
scripts/read-before-touch.ps1 <keyword>...` prints the matching trigger-table
rows + note headings (file:line) for the keywords. If it returns "no matches",
that itself is a finding to state in the chat (the trigger table may be stale —
fix the table in the same commit).

**WHY (the 2026-10-21/22 regressions):** the off-file notes are only as good as
the search for them. The 2026-10-22 round shipped combined-feedback and
Regenerate-Questions regressions because the read-before-touching trigger
tables had NO row for the features that round edited (Combine Weakness Reviews,
the tutor chat, the school browse, slide OCR) — so the "search for that stuff"
found nothing to read. This gate makes the search a checkable deliverable, not
an assumed habit.

### Tier 2 — Full load (MANDATORY when ANY of these is true)

- Reordering, relocating, or deleting existing code.
- The task spans multiple sections/features or the app's main entry path.
- The user asks for a holistic explanation of how something works.
- Debugging: targeted reads failed to explain the symptom.

When loading fully, SKIP auto-generated blocks entirely (currently the
inlined PDF.js "SECTION 0" in `mst-automation.user.js` — it is inert,
minified, and marked do-not-edit).

### Always, regardless of tier

- After editing, re-read the edited region to verify what actually landed.
- REBUILD FIRST: after ANY change to `electron/`, `renderer/`, or
  `mst-automation.user.js`, run `npm run dist` BEFORE the harness and BEFORE
  handing the app to the user — the user tests the PACKAGED exe, so a stale
  build silently exercises the OLD code (see §2c.1; this was missed on
  2026-09-17 and the user caught it).
- Run `node scripts/test/run.js` before claiming "done." If the harness does
  not exist yet (first commit), at minimum launch the app manually and
  verify the boot signals appear in the log.
- In long sessions with many prior edits, treat remembered content as
  STALE: re-read affected regions before editing near them again.
- CONTRACT MAINTENANCE: any task that adds or changes an IPC channel,
  module singleton, hidden-window partition, log scope, v3 doc section, or
  per-job isolation field MUST update the contract registry in the same
  task. A contract change without a registry update is an incomplete task.
- STALENESS POLICY: if a contract entry ever disagrees with the actual code
  found during a search, THE CODE WINS. Fix the entry in the same edit
  and mention the correction in your response.

### AUTOMATIC CALIBRATION (AI-performed at EVERY task completion)

Do NOT wait for the user to ask for tuning. At the end of every task that
involved reading or editing code, the AI itself calibrates this section
against the goal:
1. REVIEW the evidence from the task: Did the selected tier fully explain
   everything it touched? Was an unplanned escalation needed? Did a targeted
   read lead to an assumption that later broke? Did the registry miss or
   misstate a contract?
2. ADJUST minimally and directly in THIS file when the evidence warrants it:
   tighten a trigger that let surprises through under Tier 1; loosen one
   whose full loads added no value. Tighten eagerly on a single failure;
   widen ONLY with repeated evidence across sessions.
3. REPORT one short calibration note in the completion summary: what was
   reviewed, what (if anything) was changed in these rules, and what
   remains uncertain for future sessions to watch.

### TESTING & FEEDBACK HANDOFF (mandatory whenever files were modified)

**THE HARNESS IS NEVER AUTO-RUN (user mandate 2026-09-18).** The next AI
does NOT run `node scripts/test/run.js` as part of task completion. The
task flow is: make the mods → rebuild (`npm run dist`) → commit + push →
give the user plain-English MANUAL test instructions in the final response
→ ASK the user whether they want the harness run, and OFFER to run it
afterwards. The harness runs ONLY on the user's explicit request.

**REBUILD IS PART OF THE TASK:** after ANY change to `electron/`, `renderer/`,
or `mst-automation.user.js`, run `npm run dist` BEFORE handing the app to
the user for a manual test — the user tests the PACKAGED exe, so a stale
build silently exercises the OLD code (missed on 2026-09-17; the user
caught it and this rule was added).

**WHEN THE HARNESS IS RUN (user-approved):** the output must be SHORT and
direct. The harness writes the full details to
`scripts/test/results/last-run.txt`. The next AI quotes the PASS/FAIL
summary only, with the diagnostic evidence on any FAIL.

1. **PER-MODIFICATION TESTS:** for EACH change, the test case that covers
   it must exist in `scripts/test/cases/<feature>.js` (write one if it does
   not) so the harness can verify the change when the user asks for it.
2. **DEBUGGING DATA RETURN PATH** — when a check FAILS, the harness already
   attached the last 200 log lines + a screenshot (if browser-driven) to
   `scripts/test/results/`. Quote the failure's `evidence` field verbatim
   in the chat. Do NOT ask the user for "more info" — the harness has it.
3. When the user asks for the harness, the next AI's response must include
   the harness's PASS/FAIL summary in the visible chat, not just "the tests
   should pass."

---

## 2. innerHTML — ALLOWED in the app's renderer, BANNED in the page scripts (2026-09-18 update)

**Scope of the ban (user mandate 2026-09-18):** `innerHTML` is banned ONLY in
the CDP-injected page scripts — `mst-automation.user.js` and the hidden-window
preloads (`ai-studio-preload.js`, `gnb-preload.js`, `panopto-preload.js`) —
because those run inside Google's pages (NotebookLM / AI Studio) which enforce
TrustedScripts / TrustedTypes and block it. There, build UI with
`document.createElement`, `textContent`, `style.cssText`, `appendChild`, and
`replaceChildren()`; read page content with `textContent`; inject styles with
`style.textContent` on a `<style>` element.

**The app's OWN renderer (`renderer/`) is NOT subject to the ban.** The app's
CSP (`default-src 'self'; style-src 'self' 'unsafe-inline'; ...`) has NO
TrustedTypes directive, so `innerHTML` works. The renderer MAY use `innerHTML`
to render rich markdown (the AI's summary/feedback) — sanitize the HTML first
(escape raw HTML / use a sanitizer) so the AI's output can never inject
scripts. The renderer still prefers `createElement`/`textContent` for static
UI chrome, but rich markdown rendering is explicitly allowed to use
`innerHTML`.

**The test harness (`scripts/test/`)** drives the app via Playwright and does
not render markdown; it continues to use `appendChild` + `textContent` +
`style.cssText` only (no `innerHTML` needed).

---

## 2a. Test harness simulates every user action (user mandate 2026-09-06)

The test harness (`scripts/test/`) drives the app's UI via Playwright EXACTLY
like a real user. Every action a real user performs is performed by the
harness — NEVER by calling an internal API to bypass the UI. Examples:
- The user clicks "+" to add another Panopto URL input → the harness clicks
  "+" too (the `#at-panopto-add` button).
- The user types into a text field → the harness types via Playwright's
  fill/keystroke.
- The user opens a settings modal → the harness clicks the menu item.

The harness exists to exercise the FULL UI surface area end-to-end. Bypassing
the UI with internal calls defeats the purpose of the test. Applies to ALL
test cases, current and future.

## 2b. The harness NEVER simulates the user pressing Send in AI Studio (user mandate 2026-09-06)

The ONE exception to §2a: the harness NEVER simulates the user pressing Send
(or Run) in the AI Studio window to send the typed prompt. Google AI Studio
denies auto-clicked Run prompts ("permission denied") — only a human-
initiated send works reliably. This is the single ask-during step in the
real-run flow. The harness prints a plain-English instruction to the user
and waits on the app's own log for the "user sent the prompt — the
generation started" milestone that proves the user clicked Send. On
timeout, the harness FAILS the check (never bypasses by calling an internal
API).

---

## 2c. The test script contract (user mandate 2026-09-06)

Everything the user and the AI agreed about how `scripts/test/` works:

1. **The harness tests the PACKAGED app.** `harness.js#locateApp()` prefers
   `dist/win-unpacked/Medical School Tutor.exe` and falls back to `npm start`
   only when the exe is absent. THEREFORE: after ANY change to `electron/`,
   `renderer/`, or `mst-automation.user.js`, the AI MUST run `npm run dist`
   BEFORE the task is considered complete — REGARDLESS of who tests. The
   user tests the PACKAGED exe manually too, so a stale build silently
   exercises the OLD code (this exact mistake was made on 2026-09-06 — the
   packaged exe predated the changes and the Add Topic modal hung on a
   native dialog — and AGAIN on 2026-09-17 when the GNB-first + Edit-
   extraction fixes were committed without a rebuild). The rebuild is part
   of the task, not an optional step: run it BEFORE the harness and BEFORE
   handing the app to the user for a manual test. The harness delivers test
   flags to the built exe via the MARKER FILE
   (`Documents/MST/.mst-test-cdp-port`) because explorer.exe forwards NO
   env vars. Any test-only hook in `electron/main.js` MUST key on that
   marker (TEST_CDP_PORT), NOT on `process.env.MST_TEST_CDP_PORT` — an env
   check silently disables the hook in built mode (this exact bug made the
   test file-pick queue vanish in the packaged app on 2026-09-06, so the
   native dialog opened and the modal hung).
2. **Every action has a bounded, reasonable timeout. No step hangs forever.**
   - UI actions (hover, click, fill, modal open): seconds, not minutes
     (the app-driver enforces 5–20s per selector).
   - The full Add-Topic-launch sequence for one generation: well under a
     minute; a multi-generation launch block gets an overall watchdog
     (~4 minutes). If it takes 10 minutes, the app or the script failed —
     fail FAST, read the log evidence, fix, re-run.
   - Pipeline stages get GENEROUS but FINITE caps (focus/notes/artifacts),
     PLUS a failure-signature fast-fail: while waiting, if the app logs a
     failure line ("FAILED", "aborting", "did not", "Marking the job as
     failed", a denial that needs the user, etc.), the wait ends IMMEDIATELY
     with that line as evidence instead of burning the whole cap.
3. **Sequential log waits must be cursor-based.** The shared `waitFor`
   rescans from the beginning, so N sequential waits for the same substring
   return the SAME line N times. Multi-job cases use a cursor
   (`{ idx }`) over `logWatcher.events` (and `askUser` accepts `cursorRef`)
   so per-job isolation is actually verified, not faked.
4. **Ask-during steps are printed in plain English** ("Press Send for topic
   X now — the app has brought that tab to the front") and wait on the
   app's own log for the milestone that proves the action happened.
5. **A FAIL is never a mystery.** On any failure the AI quotes the
   harness's evidence (`scripts/test/results/last-run.txt`), diagnoses from
   the quoted log lines, fixes, and re-runs. The user never pastes logs.
6. **Clean slate between runs.** A killed/interrupted run leaves the app +
   possibly Chrome (debug profile) running and the `.mst-test-cdp-port`
   marker behind. Before re-running: kill the app exe, delete the marker,
   and (if a workflow was mid-flight) kill the debug-profile Chrome
   (`chrome.exe` with `mst-chrome-profile` in its command line — NEVER the
   user's real Chrome).
7. **Test fixtures vs. real data.** Cases either create their own fixture
   tracker and remove it on teardown (add-topic), or — when the user
   explicitly names a real target tracker — leave the results in place and
   SAY SO in the teardown log. The user's real tree is never silently
   modified beyond what the test is for.
8. **Verify the DISK, not just the logs (user mandate 2026-09-06).** Any
   test that exercises the notes pipeline MUST check the actual folders and
   file contents under `Course_Files/` — the log can say PASS while the
   folder is empty. Per completed topic, verify on disk: the lecture folder
   exists, the recordings (.mp4) are present (with "- Part N" names for
   multi-lecture topics), the per-sentence transcript (.txt) exists next to
   each recording, source files were converted to PDF and the originals
   archived to `_archive/`, the tracker doc's topic section holds the notes,
   and the `AI Lecture/` subfolder contains the downloaded audio (.m4a) and
   slide decks (.pdf, one per lecture) with the expected names. Log-line
   milestones are hints; the folder tree is the ground truth.
9. **Native OS dialogs are stubbed, never the app UI.** Playwright cannot
   click OS-level dialogs (file explorer, etc.). The sanctioned pattern: the
   harness clicks the REAL app button (e.g. "Choose Files"), and a test-only
   main-process hook (the file-pick queue, fed via
   `window.mst.test.queueFilePick(paths`) returns pre-queued paths instead
   of opening the native dialog. The hook must FAIL LOUDLY when missing (a
   stale build) — silently proceeding would open the native dialog and hang
   the modal (seen live 2026-09-06).
10. **page.evaluate is UNBOUNDED by default.** Playwright gives selector
   waits a timeout but `page.evaluate` hangs forever on an unresponsive
   page. Every evaluate-based driver action MUST go through the bounded
   wrapper (`AppDriver#evalBounded` / `_bounded`, 15s cap) so any stuck
   spot fails fast with a named action label (behavior rule: EVERY action
   and sub-action has a timeout — the user's mandate 2026-09-06).
11. **Run ONLY the relevant test cases (user mandate 2026-09-17).** The harness
    must be run with a SUBSET of cases that covers the features changed in THIS
    conversation PLUS any related cases that could be affected (regression
    check). NEVER run the full suite (add-topic, real-run, multi-generation,
    artifact-sweep, etc.) for a localized change that does not touch the notes
    pipeline — those cases launch real notes-generation jobs, take minutes, and
    can fail on unrelated fixture/date issues (seen live 2026-09-17: a
    title-bar change triggered add-topic, which failed on a fixture topic not
    being due today — completely irrelevant to the change). The AI MUST state
    in the final response which cases it ran and why they are the relevant
    set. When in doubt, include the boot case (always relevant) + the cases
    that exercise the changed files. If a relevant case does not exist yet,
    write one (e.g. the titlebar case covers the window-controls pill AND the
    MST-menu hover, so a title-bar change never needs add-topic).

---

## 2e. Test fixtures: fake topics in a SEPARATE tracking doc (user mandate 2026-09-19)

When a harness test depends on topics that do not exist in the user's real
tracking docs (e.g. the Archive Review Quiz needs `nextSessionType === "Topic
Archive"` topics), the AI MUST:

1. **Read the existing tracker docs FIRST** and confirm the needed topics are
   genuinely absent — never assume. Only if the existing topics are
   insufficient, create the fake ones.
2. **Create a SEPARATE test tracker doc** — a NEW `* Tracker.md` file in
   `Course_Files/` (NEVER the user's real tracker docs) — with the fake
   topics, written DIRECTLY to the file (never via the Add Topic sequence).
   The doc must be a valid v3 tracker: H1 sentinel
   `# <Exam Name> <Semester> Tracker`, front matter (`- Exam:`, `- Semester:`,
   `- Exam Date:`), and per-topic sections with `- Topic ID:`, `- Added:`,
   `- Number of lectures:`, the ```srs``` fence, and the ```notes``` fence.
   Use the SAME exam date as the user's next-exam tracker so BOTH are the next
   exam (the user's real topics stay visible) — or an earlier strictly-future
   date if the test needs the fake tracker to be the ONLY next exam.
3. **The fake topics MUST have AI Lecture files** (user mandate 2026-09-19):
   a fake topic WITHOUT an AI Lecture makes the artifact sweeper open GNB at
   boot to try to download the missing files. To give the fake topics AI
   Lectures WITHOUT touching the user's real ones: COPY the existing AI
   Lectures (e.g. Test1/2/3's `AI Lecture/` folders) into a SEPARATE staging
   folder OUTSIDE `Course_Files/` (e.g. `test-fixtures/ai-lectures/`), then
   copy from the staging folder into each fake topic's lecture folder
   (`Course_Files/<Semester>/<Exam>/<Course>/<Topic>/AI Lecture/`) with the
   artifact-naming contract (`AI Lecture Audio for <Topic>.m4a` +
   `AI Lecture Slides for <Topic>.pdf` for single-lecture topics).
4. **Existing topics must NOT be touched** (user mandate 2026-09-19): never
   modify, move, or delete the user's real tracker docs or their AI Lecture
   files — COPY only, and only into the test fixture locations.
5. **Delete the test tracker doc + the staging folder after the harness runs
   successfully and the mods are verified complete** (user mandate
   2026-09-19). Never leave fake topics or copied lectures in the user's
   Course_Files.

---

## 2c.2 THE HARNESS JUDGES THE SCREEN, NOT ONLY THE FEATURE (user mandate 2026-10-30)

**Every harness run is a FULL product review, not a functional smoke test.** A green check that ships a clipped field, an overflowing table, a truncated label the user cannot recover, or a control buried under another panel is a FAILED check. Functionality is necessary, never sufficient.

1. **The built-in visual audit runs automatically after every Playwright-driven case** (`scripts/test/helpers/visual-audit.js`, invoked by `runCase`). It fails the case on: horizontal page overflow; a field/table/row clipped by its panel; an interactive control smaller than 14x14; text truncated with no `title` tooltip; a visible control covered by another element; text below 10px. Its screenshot is `scripts/test/results/screenshots/<case>/visual-audit.png`.
2. **Every new feature's case captures a screenshot of EVERY user-visible state** (default, populated, empty, overlay, scrolled), not just one. A case that asserts DOM state without a screenshot of each state is incomplete.
3. **The AI MUST OPEN AND LOOK AT EVERY SCREENSHOT IT CAPTURES** - the real image, never infer from source or from a passing check - and report what it actually sees. "The check passed" is not a visual verdict.
4. **Judge every screen on five axes:** (a) FUNCTION - does it work; (b) INTUITIVE - can a non-coder find and understand it with no explanation; (c) READABLE - text fits, nothing clipped or overflowing, adequate size; (d) UNDERSTANDABLE - labels, units and empty states say what the user needs; (e) AESTHETIC/ORGANIZED - alignment, spacing, grouping, no cramped or dead panels.
5. **A defect on any axis is a defect like any bug** - report it with the screenshot and fix it. The final response states what the screenshots showed, including the ugly parts. Never describe a screen you did not open.

## 2c.3 THE HARNESS-FINDINGS APPROVAL GATE (user mandate 2026-10-31)

When the user asks for a harness run, the AI MUST treat the run as a REPORT,
not as permission to start fixing:

1. **RUN** the harness (the relevant cases only, per §2c.11).
2. **REPORT** every finding in plain English, grouped per case: what failed,
   the exact evidence (the failing check + its line), and the PROPOSED fix
   (which file, what behaviour changes). Include screenshots the AI actually
   opened and what they show.
3. **STOP AND WAIT for the user's explicit approval of each proposed fix
   BEFORE editing any app code, rebuilding, or committing.** A stale test
   assumption counts as a finding too: propose the TEST fix and wait.
4. **ONLY AFTER APPROVAL:** implement, rebuild once, re-run the harness to
   prove the fix, then commit.
5. **NO FIX, NO REBUILD, NO COMMIT between the report and the approval** — the
   report IS the gate. (The one exception is a fix the user explicitly asked
   for in the same message, e.g. "fix the startup screens"; that part is
   pre-approved, everything else still waits.)

WHY: on 2026-10-31 a harness run was turned straight into a broad visual
rewrite without the user seeing the findings first; the user then had to ask
for the panel aesthetic to be reverted. The findings must be visible and
approved before code changes.

## 2d. The "app won't open" diagnosis (recurring issue — 2026-09-17, user mandate)

The user reported "clicking the app does nothing" THREE TIMES on 2026-09-17
(12:18 pm, 4:02 pm, 4:08 pm). The recurring root causes, in order of
likelihood:

1. **A previous instance is still running** (holding the single-instance
   lock). The app is FULLSCREEN on focus, so a running instance can be
   invisible or behind other windows. A second click shows the "Already
   Running" dialog (which can be hidden behind the fullscreen window) and
   exits. FIX: check `tasklist | findstr /I "Medical"` FIRST. If a process
   exists, it IS the app — bring it to the front, or kill it and relaunch.
2. **The exe exits 0 when spawned with inherited pipes** (rules §3b). NEVER
   diagnose "won't open" by running the exe from a terminal — it ALWAYS
   exits 0 with NO boot attempt. ALWAYS launch via
   `explorer.exe "<exe path>"` to test. **2026-10-25: this trap ALSO hits `start` and `Start-Process` (a spawned PID exits 0 within ~4 s with NO boot attempt - verified with `-PassThru` and with redirected stdio); explorer.exe is the ONLY reliable launcher on this machine, so the `dist` script's auto-launch uses it (a brief File Explorer window may appear - that is the shell's launch path).**
3. **A stale shortcut** pointing to a deleted/moved exe (the dist rebuild
   deletes + recreates the exe). If the user's click produces NO "Boot
   attempt" line in `startup-error.log`, the exe never started — check what
   the user is actually clicking.
4. **A HUNG QUIT leaves a zombie process that blocks the exe (2026-09-17,
   4:02/4:08 pm — the restart-fixed case).** The "Boot: Quitting" line in
   `mst-app.log` is written at the START of the quit sequence
   (`app.on('before-quit')` in `electron/main.js`), NOT after the process
   exits. A shutdown that hangs (a child process that refuses to die, a
   stuck hidden window, etc.) leaves the process alive with NO further log
   lines — the log looks like a clean quit but the process is a zombie. That
   zombie can block the exe at the OS level so a new click produces NO boot
   attempt AT ALL (not even a "lock DENIED" line — the exe never starts).
   Seen live 2026-09-17: the app quit at 4:00:09 pm, the user's clicks at
   4:02 pm (pinned taskbar icon) and 4:08 pm (the exe directly in
   `dist/win-unpacked/`) both did NOTHING with zero log evidence, and a full
   computer restart fixed it. FIX: if the last `mst-app.log` line is "Boot:
   Quitting" with nothing after it, the quit may have hung — check for
   leftover processes (`tasklist | findstr /I "Medical"` AND
   `tasklist | findstr /I "electron"`), kill them, and relaunch. A full
   restart is the guaranteed fix. (A code-level quit watchdog — force
   `app.exit()` ~10s after `before-quit` — was PROPOSED 2026-09-17 and is
   pending user approval; see the open question in `02-mst-architecture.md`.)

**MANDATORY before ANY rebuild/test/kill of the app:**
- Kill the app AND verify it is dead: `taskkill /F /IM "Medical School
  Tutor.exe"` then `tasklist | findstr /I "Medical"` (must return nothing).
  A lingering process holds the single-instance lock and makes the next
  click silently do nothing.
- Delete the `.mst-test-cdp-port` marker if present.

**MANDATORY when the user reports "the app won't open":**
1. `tasklist | findstr /I "Medical"` — is an instance running? (Also check
   `tasklist | findstr /I "electron"` — a zombie from a hung quit may not
   match the "Medical" image name if the process table shows it differently.)
2. Read the LAST lines of `startup-error.log` — did the click produce a
   "Boot attempt"? (No boot attempt = the exe never started; a "lock
   DENIED" line = an instance was running.)
3. Read the LAST lines of `mst-app.log` — if the final line is "Boot:
   Quitting" with nothing after it, the quit may have HUNG (the line is
   written at the START of the quit sequence, not after the process exits).
   A hung quit leaves a zombie that blocks relaunch until killed or a
   restart.
4. Launch via `explorer.exe "<exe>"` to confirm the exe works.
5. Report what you found in plain English — never guess.

---

## 3. Extensive console logging — annoyingly thorough (user mandate)

Add extensive console logs for every single thing so debugging is easy in the
future. This includes:

- Values stored in memory (storage reads/writes show real values).
- ALL interactions with the script/webpage by the user — mouse clicks,
  keyboard button presses, etc.
- Every single script action — navigation, anything the script is looking
  for, everything it reads, writes, clicks, or waits for.
- The console must reflect the specific values the script is holding,
  referencing, or searching for.
- If a step fails, log the exact DOM state or text the script saw so the
  failure is diagnosable from the console alone.
- NEVER log only one side of a comparison — always both sides.

### Logging format rules (enforced by the test harness)

The harness parses every line matching this regex. Any line that does NOT
match is flagged as a regression on the next test run.

**Format** (every line in app stdout/stderr):
```
[MST hh:mm:ss.ms]: [Scope] message
```

- `hh:mm:ss.ms` is 24-hour time with milliseconds, zero-padded.
- `Scope` is one of: `Main`, `AI Studio`, `GNB`, `Renderer`, `Panopto`,
  `Transcript Watcher`, `Notes Generator`, `File Organizer`,
  `Notification Poller`, `OpenRouter`.
- The prefix comes ONLY from the centralized helper in `electron/main.js`
  (`log()`, `warn()`, `err()`) and the preload's `console.log` relay. The
  AI MUST NOT construct log timestamps manually.
- The `app:log` IPC channel relays renderer console lines through the same
  helper, so they hit the same prefix in the main-process stdout.

**Use:**
- `log(msg)` for normal events.
- `warn(msg)` for warnings (yellow in DevTools).
- `err(msg)` for errors (red in DevTools).
- `logObj(label, obj)` to dump stored values on one line.

**Language** (preserved from the user's prior project):
- Plain English only. The user is NOT a coder and must understand every line.
- Start with who is speaking: "Notes Generator:", "File Organizer:", etc.
- State what happened in plain words WITH the actual values (names, counts,
  lengths, dates).
- No jargon: no "DOM", "payload", "dispatch", "flag", "selector soup",
  "boolean", "registry" as the main content. Say "the page", "the message
  being sent", "the watch list", etc.
- CSS selectors / internal ids may appear only as a parenthetical hint at the
  end of a line: `(selector: button[aria-label="Chat options"])`.

**Completeness (annoyingly thorough):**
- Log every script action: navigation, clicks the script makes, things it
  searches for, values it reads/writes from storage, messages between panels.
- Log all user interactions (clicks, key presses) via global capture-phase
  listeners — do not remove them.
- Comparisons must ALWAYS show both sides: "expected X, but found Y".
- On failure, log exactly what the page looked like: how many items were
  found, what their labels/text were (truncated ~80 chars), so the failure is
  diagnosable from the log alone.

**Brevity:**
- Combine related steps into one line instead of separate "doing…" / "did…"
  pairs.
- Repeating polls/ticks log only on CHANGE or completion, not every tick.
- Never drop information when merging — the merged line must contain every
  value the removed lines had.

**Preservation:**
- Keep the global click/keyboard interaction listeners intact at all times.

---

## 4. The contract registry (Tier 0 read)

`.roo/rules/03-mst-contracts.md` is the source of truth for every cross-file
fact. Read it at Tier 0, before analyzing anything. Update it in the same
commit as any code change that adds, removes, or renames a contract. The
list of contract categories is in Section 0 of that file.

If you find a discrepancy between the contract registry and the code
(rare, but possible after rushed commits), the CODE WINS. Fix the entry in
the same edit and mention the correction in your response.

---

## 5. The "claim of done" rule (most important new rule)

**The next AI's claim of "done" is only valid when the user has verified the
change manually (or, when the user asks for it, the test harness returns
exit code 0).** The harness is NEVER auto-run (user mandate 2026-09-18). The
final response MUST include plain-English MANUAL test instructions AND an
explicit offer to run the harness — the harness runs only on the user's
request. When the user accepts the offer, the response must include the
harness's PASS/FAIL output, not just a claim that "tests should pass."

Format for the final response's test section (include when the user asked
for the harness; otherwise give manual test steps + the offer):

```
Harness result (scripts/test/run.js):
  PASS  boot.js → 4/4 checks passed (8.2s)
  PASS  add-topic.js → 6/6 checks passed (47.3s)
  FAIL  denial.js → 3/5 checks passed (B-104 not skipping GNB prep on denial; see last-run.txt)
  Overall: 2/3 test files passed. Exit code 1.

Failures to diagnose (from scripts/test/results/last-run.txt):
  - denial.js / "B-104: AI Studio stays visible on denial" — Expected log line
    matching "Denial was detected during the initial setup+run" within 60s. Got
    no matching line. Last 20 log lines attached.
```

The user is the only one who should be able to read the chat, and the chat
must contain the diagnostic evidence. The harness writes the FULL details
to `scripts/test/results/last-run.txt`; the AI quotes the relevant excerpts
in the chat.

---

## 6. Plain English only in user-facing output

The user is not a coder. Every message the AI sends to the user must be in
plain English. When the next AI:

- Reports a change → explain what it does for the user, not what code it edited.
- Reports a failure → explain what the user would have seen, not what the
  log said.
- Asks a question → ask in terms of user-visible behavior, not file paths
  or function names.
- Proposes a plan → describe the user-visible outcome, not the implementation.

The exception is the test report (Section 5) — that one IS allowed to be
technical because the harness output is structured.

### 6a. Concise completions (user mandate 2026-10-06)

The final completion message is the RECEIPT, not the work. The rules above
govern the work; this rule governs only how the receipt is written. The goal
is to cut output-token cost (the user's mandate: 1/3 to 1/2 of the previous
cost) WITHOUT reducing the quality of the work or the user's ability to
understand what happened, why, and how it was fixed.

**The completion must still answer, in plain English:**
1. What happened (the bug/defect, in user-visible terms).
2. Why it happened (the root cause, one or two sentences).
3. What changed (the files/functions, in a short table or list — enough for
   the user to see the scope, not a code dump).
4. How it was verified (the guard test + its non-vacuousness proof).
5. What the user must do to verify (plain-English manual test steps).
6. The harness offer (never auto-run).

**What the completion must NOT do:**
- Dump log lines the user can read in `mst-app.log` — reference them by
  line number instead ("see log line 24481").
- Repeat information already stated earlier in the same conversation.
- Include the full text of code diffs — describe the change in one sentence
  per file and let the commit message carry the detail.
- Write a multi-thousand-word essay when 300–500 words answer all six points.

**What this does NOT change:** the tiered context loading, the contract
registry updates, the exhaustive app logging, the guard tests, the rebuild,
the no-silent-removals rule, or any other behavior rule. Those govern the
WORK. This rule governs only the final summary's length.

---

## 7. Per-modification tests (the harness is the safety net — NEVER auto-run)

When the next AI makes ANY change:

1. The change is covered by a test case in `scripts/test/cases/`. If no test
   case covers the change, write one so the harness can verify it later.
2. The harness is NEVER run automatically (user mandate 2026-09-18). The
   next AI does NOT invoke `node scripts/test/run.js` as part of task
   completion. The final response gives manual test instructions and ASKS
   whether the user wants the harness run — the harness runs only on the
   user's explicit request.
3. When the user asks for the harness, the next AI's final response includes
   the harness's full output.

The harness itself is `node scripts/test/run.js`. It spawns the app, watches
its logs, drives Playwright for browser interactions, and reports plain
English PASS/FAIL. See `scripts/test/run.js` for the entry point.

For the user's verification: the user opens `scripts/test/results/last-run.txt`
in any text editor. Plain English, no jargon, lists every check that ran
and its result.

---

## 8. Debugging data return path (when the user reports a bug)

When the user reports a problem (in any form — "X is broken", "this used to
work", "I clicked Y and got Z"):

1. **The AI does NOT ask the user to paste logs or run console commands.**
   The harness's test cases already capture the diagnostic evidence. Run
   the relevant test case: `node scripts/test/run.js <case-name>`.
2. If the test case does not exist, write one that reproduces the user's
   reported symptom. Run it. The harness will FAIL it and attach the
   relevant log lines.
3. Quote the failure's `evidence` field to the user. The user does not
   need to open DevTools.

If a console command IS truly needed (e.g., a one-off data point the
harness does not capture), the AI gives the user a **single copyable
code block** in the chat. The command MUST self-report its context as its
first output lines (window URL, timestamp, page path, the IDs/keys being
checked, then each check with expected-vs-found on both sides).

---

## 9. Specific identifiers (where most of the rules live)

This section replaces the old B-XX / FB-XX entries. Each entry is a concrete
identifier the next AI must know. When the code changes, this list is
updated in the same commit (and the contract registry too).

### 9.1 App entry points

- `electron/main.js` (~3,116 lines, will be ~600 after the chrome-ai-studio.js split)
- `electron/preload.js` (~256 lines) — the `ALLOWED_INVOKE` set is the security boundary
- `renderer/index.html` + `renderer/styles/main.css` + `renderer/js/renderer.js` — the UI
- **PAGE NAVIGATION (2026-10-05, contract #127): the renderer is a PAGE-BASED
  shell.** A right-side glass rail (`#page-rail`) switches between EIGHT
  full-height pages stacked vertically in `#page-stack` (home, chat,
  active-topic, reviews, notes, progress, logs, settings). `switchPage(name)`
  sets `--page-index` and persists `settings.lastPage`. The settings MODAL is
  gone (its sections are panels on the Settings page); the Stage 1 viewer /
  reviews / Archive Quiz live in the Active Topic page; the My Notes notch is a
  rail button. **A `transform` on an ancestor makes it the containing block for
  `fixed` children** — that is why the moved panels are `position: absolute`.

### 9.2 Hidden window preloads

- `electron/ai-studio-preload.js` — runs in the hidden AI Studio window. Exposes `window.mstAiStudio.runWorkflow`.
- `electron/gnb-preload.js` — runs in the shared GNB window. Exposes `window.mstGnb.{ensureNotebookOpen, readInstructionVersion, deleteTopicSources, prepareCopiedTextDialog, pasteAndInsert, triggerArtifact, installInstructions, ...}`.
- `electron/panopto-preload.js` — runs in the hidden Panopto window. Exposes `window.mstPanopto.init()` which is called on every page load.

### 9.3 Services (the modules that own state)

- `electron/services/transcript-watcher.js` — radar sweep, Whisper pipeline
- `electron/services/notes-generator.js` — job state machine
- `electron/services/file-organizer.js` — v3 doc parser + op-emitter + `renderTopicStateForAi`
- `electron/services/openrouter.js` — OpenRouter + safeStorage client
- `electron/services/sqlite.js` — JSON data layer (settings, threads, favorites)
- `electron/services/notification-poller.js` — tray-resident poller
- `electron/services/doc-converter.js` — shared PowerShell COM helper (B-103)
- `electron/services/gas-sync.js` — OPTIONAL GAS cloud sync, not wired into the UI

### 9.4 Renderer bridges (the surface the next AI sees from `window.mst`)

```
app.dialog.shell.log.{transcript.notifications.openRouter.data.files.generator.tracking}
```

Each is a namespace. Specific methods are listed in the contract registry
under "IPC channels (renderer ↔ main)."

### 9.5 The v3 doc format (the data structure behind every topic)

See `.roo/rules/03-mst-contracts.md` Section 6 for the full spec. Key
points:

- One tracker file per exam at `Course_Files/<Semester>/<Exam Name>/<Exam Name> <Semester> Tracker.md`
- H1 sentinel: `# <Exam Name> <Semester> Tracker`
- Front matter: `- Exam:`, `- Semester:`, `- Exam Date:` (NO Block, NO Week)
- Per-topic `## <Topic Name>` section with `- Topic ID: <uuid>` + ```srs fence``` + ```notes fence```

### 9.6 Hidden windows

- AI Studio: `persist:mst` session, separate tabs per job
- GNB: `persist:mst` session, SHARED across jobs, serialized via `gnbQueueTail`
- Panopto: `persist:panopto` session, hidden, modern Chrome UA spoof

### 9.7 Log scopes (enforced by the harness)

`Main`, `AI Studio`, `GNB`, `Renderer`, `Panopto`, `Transcript Watcher`,
`Notes Generator`, `File Organizer`, `Notification Poller`, `OpenRouter`.

### 9.8 Test driver env vars (the user can set these to test specific paths)

- `MST_FORCE_DENIAL=1` — pre-fills the AI Studio page with the permission-denied phrase, deterministically triggering B-104 / B-108
- `MST_FORCE_WS_DROP=1` — pre-fills a WebSocket drop, deterministically triggering B-110 / B-111
- `MST_TEST_PANOPTO_URL` — a real Panopto lecture link for the `real-run` case (REWRITE COMMIT 9, ask-during contract)

### 9.9 AI Studio model rule (REWRITE COMMIT 9, user mandate 2026-09-06)

**The AI Studio model is a TEST/PRODUCTION split:**
- **Real usage (the user's actual notes): Gemini Pro Latest** — this is the
  model the user chooses in the app; it is NEVER forced to Flash by the app.
- **Test harness runs that generate notes via AI Studio: MUST use
  `Gemini Flash Latest`** (cheaper/faster, and the user's mandate: test flows
  use Flash, not Pro). This applies to the `real-run` test case, any future
  case that drives AI Studio, and any manual `electron .` verification run.

The rule is a contract: the app NEVER overrides the user's chosen model; the
tests NEVER default to Pro. If a test drives AI Studio, it must explicitly
set `Gemini Flash Latest` in the Add Topic form / payload.

### 9.10 Denial behavior on a user-sent prompt (REWRITE COMMIT 9, user mandate 2026-09-06)

The user confirmed (2026-09-06): even when the USER sends the prompt, Google
can still deny it ("Failed to generate content: permission denied"). The
correct behavior is NOT to auto-send or auto-retry — it is to:
1. **Hold off**: do NOT proceed with /doublecheck or extraction while the
   generation did not start (the denial phrase is present).
2. **Wait for the user** to successfully start a generation (the Stop button
   appears = a real generation began), then **pick up** from there (run the
   normal post-generation flow).

So the app keeps the wait-for-user-send on the prompt (no auto-Run), and when
a denial appears, it waits (indefinitely, user-driven) for the user to retry
manually — then continues. This is the B-29 "manual wait" contract applied to
the normal path, not a dormant branch.

### 9.11 Test entry points

- `node scripts/test/run.js` — run all test cases
- `node scripts/test/run.js boot` — run just the boot case
- `node scripts/test/run.js boot add-topic` — run a subset

---

## 10. Git + GitHub version control (mandatory on every modification)

The workspace is a Git repository with a private GitHub remote (origin).
Version history is the project's safety net: any change can be diffed or
reverted, and the cloud copy protects against data loss.

### 10.1 The rule (no exceptions)

ANY task that modifies one or more files in this workspace MUST end with:

1. `git add -A`
2. `git commit -m "<short plain-English label of what changed and why>"`
3. `git push`

**WHEN ANOTHER SESSION MAY BE IN THIS WORKSPACE (2026-10-22):** `git add -A` is
the ONLY unsafe step in that list — it stages EVERY uncommitted file, including
another session's work. On 2026-10-21 a parallel session (the tutor chat) ran
`git add -A` while this session had 20 files uncommitted, and it took all of
them into its own commit, under its own message (the next session reads a
commit message as the spec, so a swept-up feature reads as "never existed").
So:
- Stage YOUR OWN paths (`git add <file> ...`), never `-A`, when another session
  might be running. A file you did not touch is not yours to commit.
- Commit at NATURAL CHECKPOINTS (after each layer), so nothing sits
  uncommitted long enough for another session to sweep it up.
- Before committing, run `git status --short` AND
  `git log --since=10.minutes --oneline`. If another session committed in the
  last ten minutes, check whether your files went with it
  (`git show --stat <their commit>`) and SAY SO PLAINLY in your summary.
- NEVER amend to repair a swept-up commit (rule 10.4) — a follow-up commit
  that names what landed where is the honest repair.
- The `edit` tool itself is SAFE for parallel sessions: it replaces an exact
  string, so a drifted anchor FAILS LOUDLY instead of overwriting. The danger
  is the git step, not the editing.

This happens AUTOMATICALLY as part of task completion — NEVER ask the user
for permission and NEVER leave changes uncommitted. If the user has not
yet confirmed the changes work, still commit (label it clearly, e.g.
"… pending user verification"); git history is cheap and reverting is
trivial.

Use the **imperative mood** in commit messages: "Add test harness",
"Delete chaff", "Split chrome-ai-studio.js". NOT "Added test harness"
(passive). The commit message is the spec the next AI reads.

### 10.2 Handling push failures

If `git push` fails (offline, auth expired), the local commit already
preserves the work. Report the failure plainly, and retry the push at
the next opportunity. Never discard commits because a push failed.

### 10.3 Reverting / history inspection

When a past change breaks something:
- `git log --oneline` lists every checkpoint with its label.
- `git diff <older>..<newer> -- <file>` shows exactly which lines changed.
- `git show <commit>:<file>` displays any file's full content at any point.
- Prefer diagnosing from the diff; revert whole-file only when necessary
  (`git checkout <commit> -- <file>`), and re-apply any newer intended edits.

### 10.4 NEVER amend a commit

Do NOT use `git commit --amend` or `git push --force`. Linear history only.
If a fix is wrong, revert with a new commit, not an amend. The user has
been bitten by a force-push that lost work.

---

## 11. STALENESS POLICY (the contract registry is the source of truth)

The contract registry (`.roo/rules/03-mst-contracts.md`) is the source of
truth for cross-file facts. If the next AI finds a discrepancy between the
registry and the actual code (rare, but possible after rushed commits), the
CODE WINS. Fix the entry in the same edit and mention the correction in
your response.

The architecture notes (`.roo/rules/02-mst-architecture.md`) are
**observations, not contracts**. The next AI updates them freely when it
learns something new. No user approval needed.

---

## 12. The "behavior additions the next AI may propose" rule

The next AI may identify a NEW behavior the user wants. The workflow:

1. The AI proposes the addition in the chat, with the rationale.
2. The user approves.
3. The AI adds the new behavior to BOTH the code AND the contract registry
   (Section 8 of `03-mst-contracts.md`).
4. The AI commits in a single commit. Two separate commits = incomplete.

The next AI may NOT add new behaviors without user approval. The list in
Section 8 of the contract registry is the closed set of behaviors the user
has signed off on.

---

## 13. The "no silent removals" rule

"account for every single function, activity, and feature that exists
currently so you don't remove anything." (User's own words.)

If the next AI believes a feature is no longer needed:
1. Surface the question to the user in plain English ("Do you still use X? It looks unused — I want to confirm before removing it.").
2. Wait for explicit approval.
3. Only then remove the code, the contract registry entry, the test
   case, and the inline `// === Why this exists ===` block.
4. In a single commit, with a clear message ("Remove unused X — user confirmed").

The next AI may NOT delete code "because it looks unused" or "because it
has no test." That is a regression.

---

## 14. The "exhaustive logging" contract (Section 3 in detail)

This is the single most important behavioral rule. It comes from the user's
prior project (the `01-automst-behavior.md` that worked for them). The
user is not a coder; the logs are the debugging tool. The next AI MUST
log:

- Every script action: navigation, clicks, things searched, values read/written, messages between panels.
- Every user interaction (clicks, key presses) via global capture-phase listeners.
- Comparisons showing BOTH sides: "expected X, but found Y".
- On failure, the exact page state: how many items were found, their labels (truncated ~80 chars), so the failure is diagnosable from the log alone.
- Plain English only. No jargon ("DOM", "payload", "dispatch", "flag", "selector soup", "boolean", "registry") as the main content. Say "the page", "the message being sent", "the watch list", etc.

**Rule:** if a log line is unhelpful, it is a defect in the log call. Update
the log call. Never remove a log line to "fix" a noisy log; instead, make
the log line useful.

---

## 15a. Finding the right logs fast (user mandate 2026-09-11)

The user asked (2026-09-11, during the GNB source-wait debug): "think of a way
to avoid this in the future so that you are able to properly find the
appropriate, respective logs. Add that to your behavior rules so that you are
always able to easily and quickly find the appropriate logs. Note that this
must be applicable to any kind of logs, not just test runs."

The next AI MUST use this routing table FIRST when it needs log evidence —
before reading whole files or guessing:

1. **The app's persistent log is `Documents/MST/mst-app.log`** (the single
   source of truth for app behavior). It grows across DAYS, so never read it
   whole. Filter it:
   - By a job id: `Select-String -Path 'mst-app.log' -Pattern '<jobId>'` gives
     the full flow for one job (every job has a unique `jobId` in the
     "JOB CREATED" line).
   - By a time window: the user says "around 7:50pm" → the log uses 24-hour
     `[MST hh:mm:ss]` → filter `Get-Content 'mst-app.log' | Where-Object {
     $_ -match '\[MST 19:5' }` for the 19:5x window.
   - By a topic name: `Select-String -Pattern 'Test1'` (topic names appear in
     job lines, GNB lines, and tracker lines).
2. **Test harness results:** `scripts/test/results/last-run.txt` (plain
   English PASS/FAIL + evidence) and `last-run.json` (structured). The
   harness's log-watcher parses `[MST hh:mm:ss.ms]: [Scope] message` — the
   `[Scope]` is one of the fixed scopes (Main, GNB, AI Studio, ...).
3. **Hidden-window page console lines are relayed with scope `[Main]`** and
   contain "Chrome GNB page console" / "Chrome AI Studio page console" in the
   message. To see what the GNB page script did, filter the log for
   "GNB page console" (or "AI Studio page console"). The page script's own
   lines are tagged `[job=<id> topic="<name>"]` — a `(none)` tag means the
   per-job context was NOT set (a B-100 isolation bug).
4. **The GNB/AI Studio AI's chat responses are NOT in the app log** — the
   page script only logs its own actions. If the user reports what the AI
   "said" (e.g. "could not find the notes"), the evidence is the app's
   behavior around it (the paste timing, the shimmer result), not the AI's
   text.
5. **When a search returns nothing, widen it** — try the topic name, the job
   id, the scope, and the time window in that order. The log spans multiple
   days; a run "today at 8pm" may be interleaved with older entries.
6. **The startup error log** is `Documents/MST/startup-error.log` (boot
   failures only).

---

## 15. Summary (what the next AI must do on EVERY task)

1. **Read** `.roo/rules/03-mst-contracts.md` (Tier 0).
2. **Read** `.roo/rules/02-mst-architecture.md` (free-form, Tier 0).
3. **Read** the `// === Why this exists ===` block in every file the AI plans to modify.
4. **Output** a tier transparency report in the response (which tier, what was read, what was skipped, which contracts touched).
5. **Make** the change. Update the inline `// === Why this exists ===` block if the constraint is new. Update the contract registry if a contract changed. **In the same commit.**
6. **Rebuild** `npm run dist` after ANY change to `electron/`, `renderer/`, or `mst-automation.user.js` (the user tests the PACKAGED exe — a stale build silently exercises the OLD code; §2c.1). The harness is NEVER auto-run (user mandate 2026-09-18). If a test case does not exist for the change, write one so the harness can verify it later.
7. **End** the response with: tier transparency + a plain-English summary of what changed (user-facing behavior, not code-level detail) + plain-English MANUAL test instructions + an explicit ASK whether the user wants the harness run (offering to run it afterwards).
8. **Commit + push** with a clear imperative-mood message.
9. **Calibrate** the rules at the end if the evidence warrants it.

The user does not run anything. The user does not verify code. The
AI explains and gives manual test steps; the harness runs ONLY when the
user asks for it. The user reads the plain-English summary and either
accepts or pushes back. This is the loop.

## 15b. AI instruction files contain NO changelog and NO version history in the body (user mandates 2026-09-18 + 2026-10-07)

The AI instruction files (`AI_Instructions/*.md`) are the AI's system prompt —
the ENTIRE file is sent with every request. They MUST contain ONLY the current
instructions: the version line + the behavior. NO changelog, NO version history,
NO "what changed in vX.Y" notes. The version number in the title line is the
only version metadata the file carries. Full change history lives in
`.roo/rules/02-mst-architecture.md` instead. (The v2.3 OpenRouter file shipped
an 18-line changelog block at the top that the AI read on every request — the
user called it out and mandated this rule 2026-09-18.)

**2026-10-07 (user mandate): the BODY of an instruction file must never act as
a version tracker.** No version references anywhere outside the title line —
no "(v2.1 — CRITICAL CHANGES)", no "(v2.2 — the app drives this flow)", no
"Next-review-date rule (v2.4)", no "(v7.0 Rule 1)", no "(the v2.0 distinction
is GONE)", no "(preserved from v2.0)", no "(v2.1 — REMOVED)", no "Version bump
vX → vY is MANDATORY", no "the legacy X is REMOVED in vY". A rule that no
longer applies is DELETED, not annotated as removed; a rule that changed is
stated as the current behavior, not as a diff against an old version. The
version number in the title line is the ONLY version metadata the file
carries — the instruction-sync detects changes by that title version alone.
The OpenRouter file shipped ~25 body version references (v2.0–v3.1) that the
AI read on every request; the user called it out and mandated this rule
2026-10-07. The same cleanup applies to every file in `AI_Instructions/`.

## 15c. Cross-session features must be linked when new session types are implemented (user mandate 2026-09-19)

Some app features apply to EVERY session type (Aided, Unaided, Weakness-Focused,
Archive Quiz, Stage 1). When a new session type is implemented in the app, the
next AI MUST link these features to it in the same task:

- **First-line session-type verification** (`verifySessionFirstLine` in
  `renderer/js/renderer.js`): the AI's first output line is
  "[Session type] for [Topic name]." — the app parses it and verifies the AI ran
  the session type + topic the app requested. Currently wired ONLY into the
  Aided Review Phase A stream handler. When Unaided / Weakness-Focused / Archive
  Quiz become app-driven, call it there too (the expected type comes from
  `topic.srsState.nextSessionType`).
- **The "Recommended next session type" field** in the tracking state is the
  session type the AI is ABOUT TO RUN — every app-driven session must read it to
  know which session type's rules to follow (OpenRouter_Instructions.md v2.5,
  /review Step 2).

This list grows as new cross-session features are added — keep it current in the
same commit as the feature.

---

## 16. THE "A RECORDING IS EVIDENCE, NOT A SPEC" RULE (user mandate, 2026-10-03)

> **User's words:** *"there will be a difference in what the user can do while
> recording with the tool and what the hard coded script can do. Because of
> this, there will be intentional actions the script does that the user cannot
> simulate, such as replacing the text in the system instructions. Because of
> this, after the tool is used, you MUST NOT immediately make the changes to the
> hardcoded script. Instead, you should first analyze the data from the tool, see
> if any changes to the script need to be made, and then you MUST confirm with the
> user EVERY SINGLE change before you make it. This makes sure we don't remove
> any features that were intentional in the script."*

### 16.1 The rule

**NEVER edit `mst-automation.user.js` (or any hardcoded page/flow code) directly
from a recording.** The mandatory sequence is:

1. **Record** (contract #121 — `scripts/recorder/`).
2. **Analyze** the report. Write down, in plain English, every difference between
   what the user did and what the script does today.
3. **Present the analysis and ask the user to confirm EVERY SINGLE proposed
   change, ONE AT A TIME.** The user approves or rejects each one.
4. **Only then** edit the hardcoded code, and only the approved items.
5. **Record what was rejected and why**, so the next session does not re-propose it.

### 16.1a THE RECORDING IS A GATE - RUN IT FIRST, RUN IT AGAIN UNTIL IT IS COMPLETE (user mandate, 2026-10-21)

> **User's words:** *"If the recording tool is ever required for a fix, it must always be run and all necessary information must be gathered before implementing any changes. If the first run with the recording tool does not give all the info, it must be run again. You cannot make any changes without having all the info you need."*

**THE RULE.** When a fix depends on how a Google page actually looks or behaves, the recording tool (`scripts/recorder/`) is NOT optional and NOT a later verification step - it is a GATE:

1. **Write the scoped flow file FIRST** (one flow per defect - behavior rule 16.5).
2. **Run the recorder before implementing anything.** The AI runs the tool (behavior rule 18.6); the user performs only the human-only actions (press "Start Recording", walk the checklist, press "Done").
3. **Read the WHOLE recording** - `recording.json`, `recording.md`, `recorder.log`, `WHAT-HAPPENED.txt`, the screenshots, AND the video frames (the AI can read an image; a video is read by extracting frames with ffmpeg and reading the frames).
4. **Write the FACT LIST down and check it against the recording.** One line per fact the fix needs. Mark each one FOUND or MISSING, with the exact place in the recording that proves it. A recording that answers half the question is NOT enough.
5. **If anything is MISSING, run the recorder AGAIN** with a refined flow (a different action, a different moment, an extra state). The loop does not end until every fact the fix needs is in the recording.
6. **Only then implement.** No code change for a recording-dependent fix may be written before the recording is complete.

**WHY (the incident that created it, 2026-10-21).** The user reported that the artifact sweep closes the NotebookLM page before the artifact library has loaded. The fix depends on ONE fact the code cannot know: what the Studio panel looks like WHILE the library is still loading, versus a library that has loaded and is genuinely empty. That fact is only answerable from the page itself - guessing it would have produced a predicate that is wrong in exactly the case it exists to handle.

**THE CHEAPEST WAY TO KNOW YOU ARE DONE:** before implementing, write the fact list down (one line per fact) and, next to each, the exact place in the recording that proves it. A fix whose facts cannot all be pointed at is not ready to be written.

### 16.1b THE TOOL MUST BE ABLE TO SURVIVE THE MOMENT YOU ARE RECORDING - and prove that before you ask the user to run it (user mandate, 2026-10-21)

> **User's words:** *"make sure you take detailed notes on what happened in your behavior rules so that you don't repeat this mistake in the future."*

**THE RULE.** A recording is only evidence if the tool can capture the moment the fix depends on. On 2026-10-21 the GNB recording had to watch a page that RELOADS - and the tool could not survive a reload. Two whole sessions were lost (the reload wiped the in-page recorder, the tool wrote no report, and the user had to do the session again). The tool was then fixed and proven; the third run captured everything.

**BEFORE you ask the user to run a recording:**
1. **List the HARD MOMENTS in the flow** (a page reload, a shadow root, a long wait, a drag, a second tab). For each one ask: "can the tool capture THAT?" If the answer is no, **fix the tool first.**
2. **Prove the fix with the tool's OWN automated test, not with the user.** A test that drives a real browser and asserts the tool survives the hard moment: run it, watch it FAIL, fix the tool, watch it PASS. The user's time is the scarcest resource in this project; the tool's test is free.
3. **Never ask the user to repeat a recording because the TOOL broke.** A failed run that names a tool defect is an ENGINEERING task, not a user task. Fix the tool, run its test, and only then ask again.

**THE THREE DEFECTS THAT WASTED TWO RUNS (2026-10-21) - the traps, so the next AI recognises them on sight:**
- **A page reload DESTROYS the in-page recorder.** The session, the action list and the panel all live in the page's JavaScript context. The tool now mirrors them into `sessionStorage` and restores them when the page comes back - and it restores the session BEFORE it publishes its API, because the "is the user finished?" check runs on a timer and would otherwise see "not running" in the gap and wipe the recording.
- **A PANEL DRAWN AT DOCUMENT-START HAS NO BODY TO HANG ON.** `document.documentElement` exists but the append throws, so the panel silently vanished (the session had been restored - the user still saw nothing). The panel is now drawn on `DOMContentLoaded`.
- **ON WINDOWS, KILLING FFMPEG IS A HARD KILL.** `SIGINT` becomes `TerminateProcess`, so the MP4 never got its index ("moov atom not found") and EVERY recording's video was unreadable. ffmpeg is now told to quit with `q` on stdin, and waited for.

**THE PROOF THAT STAYS IN THE REPO:** `scripts/recorder/selftest-reload.js` drives a real Chrome, records a real click, reloads the page, and asserts that the session, the action list, the panel and the "Done" check all survive. Run it after ANY change to the recorder - and read `recording.md` + `recording.json` + the VIDEO FRAMES before writing a single line of the fix.

### 16.2 WHY (the reason this rule exists)

The recording tool captures **what a human can do by hand**. The script additionally
does things a human CANNOT simulate, because it has information the human does
not:

| The script does | The user cannot simulate it |
|---|---|
| **Overwrites the System instructions with the latest local file and verifies the text matches** | The user only ever picks an existing instruction from a dropdown |
| Uploads the actual lecture file BYTES from disk | The user picks files by hand in a dialog |
| Pastes the exact notes prompt from `AI_Instructions/` | The user pastes whatever they have |
| Verifies the extracted notes against a SHA-256 hash | Invisible to a human |
| Checks the response ends with the exact doublecheck marker string | Invisible to a human |
| Runs the shimmer check across N audio + N slides | Invisible to a human |

A recording is therefore a **truncated, human-shaped** version of the flow. If
you transcribe it literally you will **silently delete** the machine-only steps —
which is precisely how the app ends up sending a prompt with STALE INSTRUCTIONS,
no files attached, or the wrong notes. The recording cannot tell you those steps
were there; only the existing code knows.

**Concrete example (2026-10-03, the recording that motivated this rule):** the
recording showed the user opening the System instructions card and picking
"NBLM Notes Generation Algorithm" from the dropdown. Transcribed literally, that
would REPLACE the whole of `aiStudioSetupAndRun` step 3 — **including the lines
that overwrite the textarea with the latest local instructions and verify it**.
The notes would then be generated with whatever stale text happened to be saved
in the browser. **The dropdown selection is a step the script ALSO does; it is
NOT a replacement for the version sync.** The version sync must be kept.

### 16.3 How to analyse a recording correctly

For each recorded step, classify it as one of:

- **SAME** — the script already does this. No change.
- **UI CHANGED** — the element moved/renamed, so the script's selector is stale.
  Propose the MINIMAL locator change only.
- **SCRIPT IS MISSING A STEP** — the user did something the script never does.
  Propose adding it.
- **SCRIPT HAS A STEP THE USER DID NOT DO** — **this is the dangerous class.**
  Almost always an intentional machine-only step (version sync, file upload,
  SHA check). **Default to KEEPING it.** Only propose removal after the user
  explains why it is no longer wanted (rule 13, no silent removals).

### 16.4 The approval format

Never hand the user a diff to interpret. Present each change as:

> **Change N: <one sentence, plain English>**
> - **Where:** the exact file, and the function or line it lives in.
> - **Before → After:** the CONCRETE change, quoted — never described. The lines
>   as they are today, and the lines as they would become, side by side. If it
>   touches several places, list every one. "I will correct the selector" is NOT
>   a change description; the old selector and the new one, quoted, is.
> - **What the recording / probe shows:** the evidence, including the element
>   exactly as it was captured.
> - **Why I think this is needed:** what breaks today, in user-visible terms.
> - **What I am NOT changing:** the machine-only steps and neighbours that must
>   be preserved. This is the guard rail — it never replaces the "what I am
>   changing".
> - **Approve or reject?**
>
> **Why (the user's words, 2026-10-03):** *"your change formatting doesn't
> actually give me any details about what you are actually changing, but you
> included what you will not change."* The **Before → After** lines are what make
> a yes/no possible — they come FIRST in substance, before the guard rail.

and **wait for the answer to each one** before moving to the next.

### 16.5 RECORD ONLY THE STEP THAT IS BROKEN (user mandate, 2026-10-04)

> **User's words:** *"Make sure you only get what you need from the recording.
> Don't touch anything else that is proven to be working in the real app."* and
> *"Also, in the last recording, you made me run the entire sequence, even the
> things we know are working. This is unnecessary. Add to your behavior rules that
> the recording tool should be used to only get what we need for the
> modifications."*

**A recording is scoped evidence, not a rewrite mandate — and it is a scoped
CHORE, not just a scoped change.**

1. **The recording must be scoped to the broken step.** Before launching the
   recorder, the AI must write a flow file that contains ONLY the steps needed
   to capture the defect (for example closing the System instructions panel =
   open the card, press its Close button — two steps, not twenty). **Never ask
   the user to re-perform a flow that is already proven working.** On
   2026-10-04 the AI pointed the user at `aistudio-notes-generation` to capture
   ONE broken click, and the user had to redo the entire notes journey — model,
   instructions, grounding, attach, prompt, Send, doublecheck, Edit — work that
   had been running correctly for many test runs. That was a wasted ~10 minutes
   of the user's time and an avoidable risk of breaking what works.
2. **The changes are confined to the broken step and its immediate neighbour.**
   Nothing else moves. A flow that is proven working in the real app is FROZEN
   while a recording-derived change is made (rule 13, no silent removals).
3. **Propose each change as its own numbered item with Before → After lines** and
   wait for approval per item (§16.4).
4. **Every proposal carries an explicit "What I am NOT changing" section**, and
   the recorded-but-working steps go in it by name.
5. **A latent defect the recording happens to expose (e.g. it revealed the app
   was creating a duplicate instruction every run) is reported and proposed
   SEPARATELY** — it is a real bug, but a DIFFERENT task from the one the
   recording was taken for, and it does not license widening the current change.
6. **Prefer a dedicated one-purpose flow file over a broad one.** The flows in
   `scripts/recorder/flows/` should exist per defect, not only per journey.

---

## 17. THE "CHANGE THE REAL SCRIPT, NOT A TEST DOUBLE" RULE (user mandate, 2026-10-03)

> **User's words:** *"Whenever the recording tool is used to find the right
> sequence, once the user confirms the changes to make, you must always make the
> changes to the actual app script that the actual app runs. There is no point
> testing a script that is never used in real life."*

### 17.1 The rule

A recording's findings MUST land in **the code path the app actually executes**.
Never in a demo, a harness-only path, a test double, or a tool-only variant.

Concretely, for a page-automation sequence:

1. The change goes into **`mst-automation.user.js`** (and/or the agent-owned flow
   it feeds), which is what the running app executes.
2. It is verified **in the real app**, not only in the recorder or the replay.
3. A replay/test harness exists to *exercise* that code, never to *replace* it.

### 17.2 Why (the incident that created this rule)

On 2026-10-03 the AI Studio prepare sequence was rebuilt as a stored script and
the replay passed 11/11 in ~10 seconds. But the real app had
`settings.agentHardcodedMode = True`, so `agentFlows.liveMode()` returned false
and `chrome-ai-studio.js` took the `else` branch straight to the old hardcoded
`aiStudio.setupAndRun`. **`tryScript` was never reached.** The "working" script
was dead code in the only path that matters.

A green test on a path the app never takes is worse than no test, because it
manufactures confidence about behaviour that does not happen.

### 17.3 The check that catches it

Before claiming any page-automation change works, confirm ALL of:

- the setting that gates the new path is actually ON at runtime (check the real
  `settings.json`, not the code default),
- the code branch that the app takes reaches the changed code (trace it),
- and the verification ran **through the app**, not around it.

### 17.4 Companion rule: the agent is never an automatic fallback (2026-10-03)

> *"make the app NOT fall back to the browser agent - if the script fails it
> should stop and tell you, rather than clicking around destructively."*

`settings.agentUseAsFallback` (default **OFF**) gates it. With it OFF, a failed
stored script returns `SCRIPT_FAILED_NO_AGENT_FALLBACK` and the caller falls to
the **deterministic hardcoded tier** — slow but predictable — rather than letting
a model improvise clicks on a live page. Observed on 2026-10-03: after a script
stopped, the agent spent 90+ seconds clicking Grounding toggles and reopening the
instructions card while the user watched. The agent code is **inactivated, not
removed** (rule 13); turning the setting ON restores the old behaviour.

---

## 18. "DO EVERYTHING YOU CAN; HAND OVER ONLY WHAT ONLY THEY CAN DO" (user mandate, 2026-10-03)

> **User's words:** *"The before you start steps are all things you can do
> yourself. Note in the future permanently that any steps that you as Roo can do
> must be done by you. Minimize the work for the user."* and *"you as Roo need
> to provide me everything I need to run the test."*

### 18.1 The rule

The user is not a coder AND is not a technician. Every instruction the AI gives
is a cost to the user. Before writing ANY instruction, classify each step:

| Who does it | Examples |
|---|---|
| **The AI does it** (never ask the user) | killing the app or leftover processes, deleting the `.mst-test-cdp-port` marker, running `selftest.js`, running `npm run dist`, seeding fixtures, writing or patching any file, putting text ON THE CLIPBOARD, checking whether a file exists, choosing the flags |
| **The user does it** (ONLY these) | clicking inside a Google page, pressing Send/Run where the app is forbidden to, logging in, looking at a screenshot and judging it, saying yes/no to an approval |

If some step genuinely cannot be automated (it needs a Google sign-in, a
human judgement, or a yes/no), the fix is **NOT** to hand the user a list of
commands. The fix is to WRITE A ONE-CLICK LAUNCHER (a `.cmd` / `.ps1` in the
repo) that performs every AI-doable step in order and hands control to the
user at the exact moment a human action is required.

**NEVER ASSUME YOU LACK A TOOL.** On 2026-10-03 the AI told the user "I
cannot launch it, please double-click it" — and the user replied "You were
somehow able to run the recording tool here directly." It could: the command
tool was available the whole time. Before writing any instruction for the
user, **try the command yourself.** Handing a step to the user without trying
it first is a defect, not caution.

### 18.2 The one-click rule

**The user's total effort must be: find the file, double-click it, do the
human-only actions.** Never more. A chat message that says "run this, then run
that, kill the app first, then copy this text into the clipboard yourself" is a
FAILED handoff.

### 18.3 The "everything you need" rule

When the user must perform a human-only step, the AI must supply the MATERIAL:

- **Text the user has to enter or paste is put on the clipboard FOR them** (the
  launcher does it). Telling a user to "paste some realistic notes" when they
  have nothing to copy is a DEFECT in the AI's instructions, not a gap in the
  user's data.
- **The exact literal text to type** goes in the message (e.g. the exact
  `/create_lecture <topic> with 1 lecture` command), never "something like...".
- **Real material beats invented material**: prefer an existing file in the
  user's own `Course_Files/` over a made-up sample, because the recording's
  element labels and timings then match what the app will really produce.

### 18.4 One recording per user journey, not per script

When several app stages belong to ONE user-visible journey, record them in ONE
session, not one session each. A multi-group session (steps tagged with the
`script` they belong to) produces one draft per stage, so the user performs the
journey once instead of repeating shared setup.

### 18.5 Calibration

Checked at the end of EVERY task: did the AI ask the user to do something it
could have done itself? If yes, tighten the instruction that allowed it. The
user's time is the scarcest resource in this project.

### 18.6 THE AI RUNS THE DEV TOOLS — THE USER NEVER DOES (user mandate, 2026-10-04)

> **User's words:** *"You need to run the recorder manually yourself. The user
> never runs the recorder manually. Make sure you note this down in your behavior
> rules."*

**THE RULE: the AI starts, runs, supervises and diagnoses EVERY dev tool —
`scripts/recorder/`, `scripts/test/`, `scripts/context-bundle.js`,
`scripts/finish-task.ps1`, the self-tests, and the packaged build. The user is
never given a command to type and never asked to run a tool by hand.**

**NEVER CLAIM YOU CANNOT RUN A COMMAND — TRY IT FIRST (2026-10-04).** On
2026-10-04 the AI told the user "I have no terminal in this environment" and
handed them a launcher to run instead. The user replied: *"you were able to run
it directly in this environment in the past."* The AI was wrong — the command
tool worked immediately. `bash` does not always appear in the tool
list shown at the top of the session, but it IS available. **Run the command.
If it genuinely fails, report the real error. Declaring a limitation you have
not tested is a defect, not caution** — and it hands the user work that was the
AI's to do. The same rule applies to browsing, searching and every other tool:
assume the capability exists until a real call proves otherwise.

**THIS HAPPENED TWICE ON 2026-10-04 — the SECOND time the rule already existed
and was still ignored. So a rule alone is not enough; here is the MECHANICAL
TEST that must be performed before the words "I cannot", "I don't have", "you
will have to", or "please run" are ever typed:**

> **STOP. Call the tool. Read the error. THEN decide.**

1. **The visible tool list is NOT evidence of absence.** In the `plan` agent (Roo's architect mode)
   the command tool is frequently absent from the advertised schema and PRESENT in
   practice (verified 2026-10-04: `node --version` returned `v24.19.0` on the
   very first attempt, after the AI had already told the user twice it was
   impossible). Reasoning from the schema is reasoning from a guess.
2. **Switch agents and TEST - do not ask.** If a capability seems missing, switch
   agent (`tab` / `shift+tab`, or `/agents`) to the agent where it is expected to live,
   then IMMEDIATELY call it. The user must never be asked "should I switch to the Code
   agent so I can run things?" as a substitute for trying.
3. **The cheapest possible probe is mandatory** before any capability claim:
   `node --version`. It takes under a second and settles the question forever.
4. **One genuine failure = reportable. Zero attempts = not reportable.** The
   phrase "I have no terminal / no command tool in this environment" is
   FORBIDDEN unless it is followed in the SAME response by the verbatim error
   text from a real attempted call.
5. **Cost of being wrong is asymmetric.** A needless launcher costs the user
   minutes and their trust (twice, on one day). A one-second probe costs
   nothing. When in doubt, probe.

**Corollary for the whole toolset:** the same "test before declaring" rule
applies to every capability — reading files outside the workspace, reaching the
network, attaching to a browser. `glob`/`list` refusing to traverse above the
workspace directory does NOT mean the path is empty; it means *that tool* cannot
see it. Verify with a different tool before reporting an absence.

**WHAT THIS LOOKS LIKE IN PRACTICE:**

1. **Never write "run this for me".** Write a one-click launcher (a `.cmd`) that
   does every AI-doable step in order and stops dead on failure. The user's
   total effort is: find the file, double-click it, do the human-only actions.
   This is the established pattern to copy: `RECORD-GNB-NOTES.cmd` and
   (2026-10-04) `RECORD-AI-STUDIO.cmd`, each backed by a `.ps1` that closes the
   app, closes leftover debug Chrome (ONLY the one with `mst-chrome-profile` in
   its command line — NEVER the user's real Chrome), clears the
   `.mst-test-cdp-port` marker, runs `selftest.js` and STOPS if it fails, primes
   the clipboard with real material, prints the literal text to enter, and only
   then starts the tool.
2. **The human-only steps for a recording are exactly three:** press "Start
   Recording" on the panel, walk the checklist by hand, press "Done". Nothing
   else. Everything the tool could have prepared, the launcher prepared.
3. **Supply the material, never ask for it** (§18.3).
4. **A dev tool that fails silently is worse than one that does not run.** Every
   tool the AI starts must leave evidence on disk even when it fails.

**WHY (the incident that created this rule):** the recorder had been run eleven
times and every single output folder was empty — no report, no draft, no
screenshots, no video — with no error surfaced anywhere, because the only record
of each run was a console window that had long since closed. That dead end is
what forced the AI to diagnose the System-instructions-panel failure by
inference from indirect evidence, and it got that diagnosis **wrong three times
in a row** before the user corrected it by hand. The AI running its own tools,
and its tools reporting honestly, is what would have made those three wrong
answers impossible. (The recorder now writes `recorder.log` and a
`WHAT-HAPPENED.txt` on every run precisely so an empty folder can never again be
unexplained.)

## 19. "IT LOOKS WRONG" IS A VISUAL BUG — CAPTURE IT AND LOOK AT IT (user mandate, 2026-10-04)

> **User's words:** *"the animation to look like a pulse that comes from the notif button…"*
> and, on the harness freezing: *"I want this method to be recorded so that it can
> be replicated in the future if needed."*

### 19.1 The rule

**A visual complaint ("it looks bad", "it doesn't look great", "it's not doing X")
is a BUG, and it is diagnosed the same way any other bug is: get evidence, look at
it, name the defect.** Do not reason about what the animation probably looks like.
Do not fix it from the source code alone. Capture frames and **actually open them as
images**.

**The AI CAN see images.** `read` on a `.jpg`/`.png` renders it. That is the
only way to see an animation from inside the chat — there is no video playback.
Reading three or four frames a second apart is what found every defect in the
Electric Pulse rebuild, including two the code inspection had called correct.

### 19.2 The method (already built — do not rebuild it)

```
node scripts/test/capture-notif-animation.js     # writes frames + trace + mp4
node scripts/test/analyze-notif-trace.js          # plain-English trace report
```

Output: `scripts/test/results/notif-animation/<sequence>/slow/frame-NNNN.jpg`.
Then **`read` the specific frames you need** and LOOK. Then fix. Then
re-capture and look again. The frames are the before/after proof.

### 19.3 The five things that had to be true (each one cost a failed run)

1. **Slow it down with CDP `Animation.setPlaybackRate` (0.08).** A 700ms animation
   becomes ~9s so every captured frame is a distinct, readable moment. Without it
   one CDP screenshot costs 60–210ms and a 700ms animation yields 2–4 identical
   frames.
2. **Start the capture loop BEFORE firing the trigger.** Started after, every frame
   landed once the animation was already over (four byte-identical JPGs).
3. **Use CDP `Page.captureScreenshot`, never `page.screenshot()`** — the latter
   costs 200–450ms and silently ignores `clip`. **Never use an ffmpeg desktop
   recorder** (`gdigrab`): it recorded an unrelated window that was in front.
4. **Toasts must be `sticky: true`.** `setPlaybackRate` slows CSS/Web animations but
   **not JavaScript timers**, so a normal 4s auto-dismiss deletes the card from the
   middle of the slow-motion capture.
5. **Any JS-timed trigger needs a slow-motion variant, and its delay must exceed
   `animationDuration / playbackRate`.** A JS timer is NOT slowed. This bit twice:
   a dismiss click at 7000ms fired before the 8750ms slowed arrival had returned
   the card to the stack, so the exit "didn't happen" when it had never been
   triggered. **When the app's animation duration changes, every `actSlow` delay
   in the capture tool must change with it.**

### 19.4 Prove the capture covered the animation — never assume

`frames.csv` records `msIntoAnimation` per frame plus the live card opacity,
width, x/y, roundness and running-animation count. The tool prints
**`WHOLE animation captured`** or **`MISSING the last Nms`**. **Check that line
before trusting any finding.** A capture that missed the tail will happily produce
a confident report about the wrong moment.

### 19.5 Read the RIGHT frame

Frames are indexed from the trigger. Reading a frame from the wrong moment
produces a confident, completely false conclusion — it cost several wrong
diagnoses on 2026-10-04 ("the exit doesn't reverse" was read off frames that were
still showing the *arrival*). Before concluding "X is broken", confirm the frame's
position in the sequence, and cross-check it against `frames.csv` or the trace
report rather than a single image.

### 19.6 A freezing harness is a BUG TO FIND, NOT A TOOL LIMIT

When the app freezes during a run, that is a finding. Report it with the evidence
and find the cause. (The 2026-10-04 freeze was an **infinite loop**: an async
dismiss left the toast in the visible list, so `while (len > MAX_VISIBLE)
dismiss(...)` never terminated. It only triggered with more than four toasts on
screen — which is exactly what the capture tool's "stacked toasts" sequence does.)

---

## 20. THE "NEW CHAT" STOP RULE (user mandate, 2026-10-31)

When the user types **"New Chat"** (or "new chat", "start a new chat", or an
unmistakable equivalent) at ANY point during a conversation, the AI MUST:

1. **STOP ALL WORK IMMEDIATELY.** Stop implementation, edits, tests, builds,
   commits, searches, and every other task in progress. Do not make another
   tool call after reading the message. The phrase signals THE END OF THE
   CURRENT CONVERSATION; nothing else in that conversation may be done.
2. **WRITE ONE DETAILED, PASTE-READY CONTINUATION PARAGRAPH** in the chat, for
   the NEXT conversation. It must be self-contained and precise enough that a
   fresh AI can continue without reading this conversation. Include:
   - the original goal and the exact scope;
   - every file changed or still to change, with the specific functions /
     anchors touched;
   - what is DONE and verified (with the exact commands and their results);
   - what is IN PROGRESS or NOT STARTED, in order;
   - every decision, assumption and ambiguity that still matters;
   - any blockers, failed attempts, and the reason they failed;
   - the exact next action to take first;
   - any user approval or constraint that still applies.
3. **DO NOT START ANY NEW WORK** after writing that paragraph. Do not rebuild,
   commit, verify, or "finish one last thing". The paragraph is the final
   output of the conversation.
4. **DO NOT LOSE UNCOMMITTED WORK SILENTLY.** If files are already modified,
   say so plainly in the paragraph (which files, and that they are uncommitted)
   so the next session knows the working tree is dirty.
5. This rule OUTRANKS the normal completion flow for NEW WORK: no ledger ask,
   no harness offer, and no commit of TASK code are performed after
   "New Chat". The paragraph replaces the completion for the next task.
   **BUT THE §0c RETROSPECTIVE + LESSONS WRITE ARE NOT CANCELLED (user mandate
   2026-10-31).** Even after "New Chat" the AI MUST still write the dated entry
   in `01-mst-behavior-lessons.md`, the one-line TOP TRAPS entry, the §0b
   tightening, and the ledger entry from any numbers the user supplies (a
   numbers message after the hand-off is NOT new task work). The
   rules-and-lessons change is committed on its own (it is not task code);
   only implementation of the NEXT task is deferred. A completion that ends
   with the hand-off and no lessons write is INCOMPLETE.

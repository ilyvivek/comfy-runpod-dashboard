---
description: Test exactly this conversation's changes with the harness (creates the cases needed, runs at once)
disable-model-invocation: true
argument-hint: "[optional notes]"
---

# /harness — test this conversation's changes

Notes from the user: $ARGUMENTS

**The user asking for the harness IS the approval — paid cases included. Do not stop to ask
which cases to run.** Go straight through these steps.

1. **List what changed in THIS conversation** — every fix, feature or behaviour change that
   was made (from the approved plan(s) and the commits of this conversation).
2. **Match every change to a test, and nothing else:**
   - Every change gets at least one check that proves it works in the real app. No change
     goes untested.
   - No check tests anything that was NOT changed in this conversation. Never run the old
     general cases "just in case".
   - Reuse an existing case only when it tests exactly a changed behaviour. Otherwise write
     a new case named `batch<MMDD>_<letter>_<topic>_<offline|live|paid>.py` in
     `scripts/test/cases/` (see the harness rule file for the case format and helpers).
   - Prefer the cheapest test that truly proves the change: an offline check
     (`needs_app = False`, real backend code, temp folders) when the change is pure logic; a
     free live check through the real UI when it is user-visible; a paid pod case ONLY when
     the change can only be proven with a real pod / real generation — and then ONE paid case
     that covers all pod-dependent changes together.
   - Post a short table: change → case/check that tests it → free or paid.
3. **Run it, in the background, in ONE run:** offline cases first, then free live, then paid
   last: `.\venv\Scripts\python.exe scripts\test\run.py <case names>` with
   `run_in_background: true`. The harness restarts the app itself (pod-safe); if a pod is up
   from the user's own session, say so before starting. While it runs, keep doing other
   useful work. A killed or partial run is not evidence — afterwards check for a leftover app
   process and a billing pod.
4. **Read everything:** `scripts/test/results/last-run.txt`, the WHOLE `dist\dashboard.log`
   section of the run (every FAILED/WARNING/ERROR/self-correct line),
   `[Assistant] CONFUSION:` lines and `dist\ai_confusions.jsonl`, and open every screenshot
   (judge function, clarity, readability, wording, layout). A PASS score alone does not mean
   the run was clean.
5. **Report:** per change — PASS/FAIL with the evidence, every anomaly found in the log,
   every confusion with a proposed fix, what the screenshots showed. Proposed fixes go through
   the normal plan gate (stop for the user's yes); after approval fix, `/build`, re-run only
   the affected cases, commit. Commit the new case files with the work.
6. If the user closed the app mid-run: say so plainly, read the log for what went wrong
   before the close, and report it.

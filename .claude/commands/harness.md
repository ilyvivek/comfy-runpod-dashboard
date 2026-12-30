---
description: Test exactly this conversation's changes with the harness (creates the cases needed, runs at once)
disable-model-invocation: true
argument-hint: "[optional notes]"
---

# /harness — test this conversation's changes

Notes from the user: $ARGUMENTS

**The user asking for the harness IS the approval — paid cases included. Do not stop to ask
which cases to run.** Go straight through these steps.

**Who does what (user mandate 2026-12-19, `ai-learnings/LEARNINGS.md` §5):** Opus does steps
1–2 (the change → check table) and decides app fixes. Everything else — writing the cases,
running, watching live, reading results/logs/screenshots (steps 3–4), and harness/test-code
fixes — goes to the `harness-runner` helper with a complete brief (the table, `--checks`
filters, which runs are paid, the Co-Authored-By line). For step 5, Opus diagnoses each app
issue from the runner's report, sends the fixes to the `implementer` (edit + one `/build` +
commit), then CONTINUES the same harness-runner (SendMessage) to re-run only the unverified
checks (only while it is under ~35 steps / ~100k average context; else a fresh runner). Loop
until completely clean. Opus never runs or polls the run itself. A paid run expected to pass
~45 minutes is split into two runners (one launches and stops at done, a fresh one analyses);
a runner that must start a second run hands back first. Every brief says "recover in the same
run; stop only if unrecoverable" and carries the table, GPU to try, the LoRA stack and the
prompt style (GPU ladder, stats table and LoRA rules: `.claude/rules/active-preferences.md`).
To stop a paid run, stop the runner AND delete its pods at once.

**One helper can build AND test:** when the changes also need a rebuild, the harness-runner (or
implementer) can start the build with `CRD_BUILD_THEN_TEST="<case names>"` (see `.claude/commands/build.md`
step 5a): the build script runs the cases itself after `ALL MARKERS IN BUNDLE`, writing
`scripts\test\results\build-then-test-console.txt`, so no second request is needed to start the run.
A long paid case sets its own time caps (`case_timeout_s` / `check_timeout_s` in the case file).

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
2-pre. **Offline pre-run checks before any paid run:** no report or recent chat shelved the
   case's model/path and the case name matches the report's test name; every prompt drives the
   intended model/path; total render time fits the case time cap; clip length x resolution fits
   the pinned and fallback cards' VRAM floor; the last pod boot was within the 3-minute limit;
   every fix serving the feature's goal is already in.
2a. **Run only what is still unverified (user mandate 2026-12-18).** A check that already
   PASSED in this conversation is NOT run again unless its feature code or its test code
   changed after that pass. Before every run (first or re-run) list each check as
   "verified — skip" or "unverified — run (why)". Run a whole case only when every check in
   it is unverified; otherwise run just the needed checks with
   `--checks "part of name|part of another"` (case-insensitive name match; setup and
   teardown still run; `case:part` narrows one case only, e.g. `batch1218_b:touch`). A run stopped by something outside the change (slow pod, app
   closed) re-runs only the checks it never reached. Never re-run passed cases "to be safe".
3. **Run it, in the background** (the harness runs cases in NAME order, not the order typed, so a
   paid case goes in its OWN run after the free run — a boot-failure abort stops the whole run): offline cases first, then free live, then paid
   last: `.\venv\Scripts\python.exe scripts\test\run.py <case names>` with
   `run_in_background: true`. The harness restarts the app itself (pod-safe); if a pod is up
   from the user's own session, say so before starting. The runner watches it with ONE
   background stall watcher (`node .claude/tools/stall_watch.js --file <output file> --log
   dist/dashboard.log`), which wakes it only on finish, ~90 s of silence or a red-flag line —
   never with repeated check-ins. While it runs, keep doing other useful work. A killed or partial run is not evidence — afterwards check for a leftover app
   process and a billing pod.
4. **Read everything:** `scripts/test/results/last-run.txt`, the WHOLE `dist\dashboard.log`
   section of the run (every FAILED/WARNING/ERROR/self-correct line),
   `[Assistant] CONFUSION:` lines and `dist\ai_confusions.jsonl`, and open every screenshot
   (judge function, clarity, readability, wording, layout). **Look thoroughly and closely at
   every aspect of every screenshot and result — the whole screen, not just the element a
   check measured — to find every related or unrelated issue (user mandate 2026-12-19).**
   A PASS score alone does not mean
   the run was clean. Every UI check and screenshot runs on two screens, 1920x1080 and
   2560x1440, and never resizes the user's window (see the harness rule file; check the
   `[RealWindow]` lines). A white strip at an edge means the screenshot is not what the
   user sees — fix the harness before judging the UI from it.
5. **Fix everything the run reveals, then report (user mandate 2026-12-19):** every issue the
   run turns up gets fixed in the same task — failures, log anomalies, confusions, screenshot
   problems, harness/test bugs, AND issues unrelated to this conversation's changes. The
   harness request is the approval for these fixes: no plan gate. Still stop and ask ONLY for
   a user-owned threshold, a money/billing rule, hiding a model, or an unsettled product
   choice. After fixing: add a check for each fix, `/build` once, re-run only the affected or
   still-unverified checks, and repeat until clean. Then report per change — PASS/FAIL with
   evidence, every anomaly and what was done about it, what the screenshots showed — and
   commit (new case files included).
5a. **Most important first (user mandate 2026-12-22):** order every run by priority, not by
   cost or name. The core result of the feature (for video: the actual generations, their
   frames, joins and sound) runs FIRST; UI cards, settings views and edge cases after. Name
   cases so the harness's name order matches that priority. Free checks that only prove a
   small detail never delay the core paid generation.
5b. **Timing and speed review — every run (user mandate 2026-12-22):** the harness records a
   timestamp for every action and the duration of every step at the finest level it can
   (setup, app restart, each UI action, each AI turn, pod launch → boot → ready, each
   download, each generation/piece, each check, teardown), into the run's results file. After
   EVERY run, analyse it: total time, the slowest steps, idle/waiting time, anything
   repeated or redundant, and how the run could go faster and waste less time while still
   running every needed test and collecting all the evidence. Put that analysis in the report
   and apply the harness-side speed-ups before the next run.
5d. **Test the finished app, never feature by feature (user mandate 2026-12-22):** cover every
   feature and change in the FEWEST cases possible, all switched on together as the finished
   app will use them (e.g. lower fps + interpolation + lower canvas + upscale + pieces + sound
   in ONE generation). Never split features that run together in real use into separate
   cases. A separate case only for features that cannot coexist in one run.
5c. **Prompts sent to the app's AI follow the same rules as the user's test prompts (CLAUDE.md
   §8, user mandate 2026-12-22):** the FEWEST prompts possible (one prompt may test several
   features), each as short and minimal as possible with no extra detail; when the test
   touches generation the prompts are explicit adult prompts, never generic ones. Steering a
   reply that went wrong is a new minimal prompt, not a longer first one. **The goal is to
   copy real use:** the user only says WHAT they want (e.g. the subject and length), never
   how — no model names, settings, step lists or file names — and expects the AI to handle
   everything else. A test that only passes with a detailed prompt is a FAIL of the AI.
   **Before writing prompts, read the user's real past prompts** (the chat history in
   `dist\sessions.json` and `[Assistant] Streaming chat ... user message:` lines in
   `dist\dashboard.log`) and copy that style and length. Where past use does not reach a
   changed feature, add only the minimum wording needed to reach it.
6. If the user closed the app mid-run: say so plainly, classify the close (user vs
   crash/failsafe/time-lock vs harness), read the minutes before it, fix the root cause and
   continue. Never block or undo the user's clicks during a run.
7. **A test that does not need the app's AI bypasses it (2026-12-26):** create the plan and
   drive the app directly. Multi-generation runs reuse one pod (harness rule file).

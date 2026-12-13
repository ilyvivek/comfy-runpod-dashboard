---
description: Run the Playwright test harness against the real app (pod cases spend money)
disable-model-invocation: true
argument-hint: "[case names]"
---

# /harness — run the test harness

Cases requested: $ARGUMENTS

1. **Classify before running.** Read each requested case file in `scripts/test/cases/`
   (or, with no names, list all cases) and tell the user, in one short table, which ones
   launch a paid RunPod pod and which are free, and whether each still matches the current
   app (selectors, flows, check names). The harness was last run 2026-11-02 and the app has
   changed a lot since — a case that no longer matches the app is a finding, not a pass.
   STOP for the user's yes on exactly which cases to run.
2. **Check nothing is running:** no other harness run, no build in progress. The harness
   kills a running app; if a pod is up, ask the user first.
3. **Run in the background:** `.\venv\Scripts\python.exe scripts\test\run.py <case names>`
   with `run_in_background: true`; wait for the completion notification. A killed or partial
   run is not evidence — afterwards check for a leftover app process and a billing pod.
4. **Read everything:** `scripts/test/results/last-run.txt`, the WHOLE `dist\dashboard.log`
   section for the run (start to end — scan every FAILED/WARNING/ERROR/self-correct line),
   `[Assistant] CONFUSION:` lines and `dist\ai_confusions.jsonl`, and open every screenshot
   the run took (judge function, clarity, readability, wording, layout). A PASS score does
   not mean the run was clean.
5. **Report, then stop:** per case — what passed, what failed with the exact evidence, every
   anomaly in the log, every confusion with a proposed fix, and what the screenshots showed
   (including ugly parts). Propose fixes (AI-behaviour fixes go through the instructions
   first). Fix nothing until the user approves; then fix, `/build`, re-run the relevant
   cases, and commit.
6. If the user closed the app mid-run: say so plainly, read the log for what went wrong
   before the close, and report it.

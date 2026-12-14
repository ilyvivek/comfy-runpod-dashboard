---
name: harness
description: >-
  Run targeted Playwright UI / backend test harness checks covering exactly this
  conversation's changes (creates needed cases, runs in background, reviews full logs and
  screenshots). Use ONLY when the user asks to run the harness (or types /harness) — never
  run unasked.
---

# Test this conversation's changes with the harness

**The user asking for the harness IS the approval — paid cases included. Do not stop to ask
which cases to run.** Go straight through these steps.

*(Context isolation: if this conversation is already long, you may run the harness execution
and log inspection in a fresh `self` subagent via `invoke_subagent` with a complete brief so
the parent conversation stays clean — the subagent reports findings back and does NOT fix or
commit without your/user approval.)*

1. **List what changed in THIS conversation** — every fix, feature, or behaviour change made
   (from the approved plans and commits of this conversation).
2. **Match every change to a test, and nothing else:**
   - Every change gets at least one check that proves it works in the real app. No change
     goes untested.
   - No check tests anything that was NOT changed in this conversation. Never run the old
     general cases "just in case".
   - Reuse an existing case only when it tests exactly a changed behaviour. Otherwise write a
     new case named `batch<MMDD>_<letter>_<topic>_<offline|live|paid>.py` in
     `scripts/test/cases/` (see `.agents/rules/harness.md` for the case format and helpers).
   - Prefer the cheapest test that truly proves the change: an offline check
     (`needs_app = False`, real backend code, temp folders) for pure logic; a free live check
     through the real UI for user-visible behaviour; ONE paid pod case ONLY when a real pod
     or generation is required (covering all pod-dependent changes together).
   - Post a short table in chat: change → case/check that tests it → free or paid.
3. **Run it in the background in ONE run:** offline cases first, then free live, then paid
   last, using `run_command` with `WaitMsBeforeAsync: 500` and
   `NotificationTimeoutSeconds: 600` (and `BypassSandbox: true` since the harness launches
   the app and may reach RunPod/localhost):
   ```powershell
   Set-Location 'f:\Stash\comfy-runpod-dashboard'; .\venv\Scripts\python.exe scripts\test\run.py <case names>
   ```
   The harness restarts the app itself (pod-safe); if a pod is up from the user's own
   session, warn before starting. Do not poll or sleep — wait for the completion
   notification. A killed or partial run is not evidence; afterwards check for a leftover app
   process and verify 0 pods remain running via the RunPod REST v2 API.
   - **Multi-generation pod reuse:** whenever a single harness session runs multiple
     generations (unless specifically testing queue-drain auto-termination), deselect
     "Automatically terminate pod once queue is drained" (`POST /api/queue/auto-terminate`
     `{"enabled": false}`) during setup so one pod is reused across all generations without
     wasting time and money booting new pods. Re-enable it in teardown, let the app's exit
     failsafe + teardown terminate the pod when the run finishes, and verify 0 pods remain on
     RunPod.
4. **Read everything:**
   - `scripts/test/results/last-run.txt`
   - The WHOLE `dist\dashboard.log` section of the run (every FAILED, WARNING, ERROR, or
     self-correct line)
   - `[Assistant] CONFUSION:` lines and `dist\ai_confusions.jsonl`
   - Every screenshot captured — open each image with `read_file` and judge function,
     clarity, readability, wording, and layout. A PASS score alone does not mean the run was
     clean.
5. **Fix, rebuild, and re-run until completely clean:** when running the harness at the
   user's request, keep investigating every anomaly/failure/confusion, fixing each issue
   (instruction-first for AI behaviour; stop for user approval ONLY if a fix requires
   altering a user-owned threshold or an unsettled product choice), running the `build-exe`
   skill once per fix batch, and re-running until you achieve a completely clean PASS with
   zero errors or anomalies. Only then report per change (PASS/FAIL with evidence, logs,
   confusions, and screenshot reviews) and commit (including any new case files).
6. **If the user closed the app window mid-run:** ALWAYS assume it was closed due to a
   freeze or error — immediately read the harness's close-cause diagnosis (`CAUSE: ...`
   plus `Last events before close`) and the full `dist\dashboard.log`, fix the underlying
   issue, rebuild if needed, and re-run the harness until completely clean.
7. **Boot-failure threshold abort (harness ONLY — user mandate 2026-12-14):** `harness.py`
   watches `dist\dashboard.log` for `BOOT FAILURE recorded at the` during every check. If
   a pod hits the user's boot-failure threshold during a harness run, the harness
   immediately terminates the pod and stops the entire run so it never wastes time or
   RunPod money. Never alter the app's own user-owned stall/boot thresholds; this abort
   lives in the test harness only.

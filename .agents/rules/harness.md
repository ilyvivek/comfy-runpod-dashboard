---
trigger: glob
globs: "scripts/test/**, scripts/e2e_test.py"
description: "Playwright UI test harness architecture, WebView2 quirks, case contract, and visual review rules."
---

# The test harness (scripts/test/)

The procedure for running it is `.agents/skills/harness/SKILL.md`. Never run it unasked;
when the user asks, that is the approval (paid cases included) — run at once.

**Fix what it finds (user mandate 2026-12-19):** every issue a harness run reveals is fixed
in the same task, including issues unrelated to the change being tested and bugs in the
harness itself — no separate approval step. Exceptions that still need the user's yes:
user-owned thresholds, money/billing, hiding a model, unsettled product choices.

**Look closely at everything (user mandate 2026-12-19):** when analysing a run, examine every
screenshot and every result thoroughly — every panel, label, edge, thumbnail, spacing, cut-off
text, wrong wording, stale value and log line — not just the element the check measured.
List every related OR unrelated issue found; each one is then fixed (rule above).

## What gets tested
- Exactly the changes of the current conversation: every change has at least one check, and
  no check covers anything unchanged. New cases are named
  `batch<MMDD>_<letter>_<topic>_<offline|live|paid>.py`; shared helpers for a batch go in
  `helpers/` (see `helpers/b1213.py` for the pattern: `blog`, `wait_log`, `raw_get`,
  `post_json`, `stream_chat`, `app_base`, `noop`).
- Cheapest proof first: offline checks (real backend modules, temp folders, read-only on
  `dist\`) mark the module `needs_app = False` so the harness runs them first and does not
  start the app for them; free live checks go through the real UI; ONE paid case covers
  everything that needs a real pod.
- The harness writes `last-run.txt` after every case, so a stopped run still leaves a
  current report.
- A stopped run skips teardown, and stopping the harness kills the app it started WITHOUT its
  shutdown cleanup, so parked pods survive. After stopping one: list the account's pods and
  delete every `comfy-parked-*` test pod; delete the run's leftover chat sessions (check their
  text first); restore what the case changed (`dist\parked_pod_settings.json`, the active AI
  configuration in `dist\ai_configurations.json`, the open session in `dist\sessions.json`).
- The ~24 general cases from Sept–Nov 2026 are not part of normal runs; many may no longer
  match the app.

## How it is built
- `harness.py` spawns the packaged exe (falls back to source), tails `dist\dashboard.log`
  with a `LogWatcher`, waits for `"Connected to live progress stream."` (not `"Dashboard
  ready."`, so startup skips the ~38 s cold gallery disk scan), runs cases, and writes
  `scripts/test/results/last-run.txt` + `.json`. If port 8777 is in use it kills the running
  app first (its exit failsafe terminates pods).
- `helpers/app_driver.py` drives the real UI through WebView2's debug port
  (`WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9334 --remote-allow-origins=*`,
  `chromium.connect_over_cdp`), or a Chromium browser at `http://127.0.0.1:8777/`.
- Each case in `cases/` exports `name`, `setup`, `teardown`, `checks=[{name, fn}]`. Every
  check returns `{"ok": bool, "evidence": str}` — a tuple crashes the run after teardown.
- Every driver step has a strict timeout and logs a timestamped progress line; the approval
  loop fails after 60 s of no progress.
- App-close detection lives ONLY in the core (`_run_check_with_app_watch`): the CDP port
  closing (probe every 0.5 s) plus a 20 s log-stall fallback. Never bypass the wrapper.
  `harness.py` (`_app_closed_evidence`) diagnoses and prints the specific reason the app
  closed (`USER CLOSED THE APP WINDOW` vs `APP CRASHED` vs `APP FROZE` vs `TIME-LOCK`)
  plus the last 5 non-polling events before close. Any user close during a harness run
  always means investigate, fix, rebuild if needed, and re-run until completely clean.
- Teardown always terminates the pod, even on failure.
- **Harness-only boot-failure abort (user mandate 2026-12-14):** inside `harness.py` ONLY
  (never changing the app's own user-owned stall/boot thresholds), if `dist\dashboard.log`
  records `BOOT FAILURE recorded at the` during any harness check, the watcher immediately
  fires `POST /api/pod/terminate`, fails the check, and stops the entire harness run so no
  time or RunPod money is wasted on a slow pod.
- **Split paid pod-boot cases into stages:** split launch/reuse, ComfyUI boot-ready wait,
  and generation/auto-terminate into separate checks inside a paid case so no single check
  hits the 360 s per-check cap.
- **Multi-generation pod reuse:** when one harness session runs multiple generations (and is
  not specifically testing queue-drain auto-termination), disable "Automatically terminate
  pod once queue is drained" (`POST /api/queue/auto-terminate` `{"enabled": false}`) so the
  same pod stays open across generations; restore it in teardown, let app close + teardown
  terminate the pod, and verify 0 pods remain running on RunPod afterward.

## UI quirks (do not re-diagnose)
- The assistant panel is `position: fixed` and slides off-screen when closed — check the
  `.open` class, never `is_visible()`.
- Clicks on panel elements use a JavaScript `el.click()` (`_js_click`) to avoid "outside
  of the viewport".
- Approve the SERVER plan card: `.action-card:not(.agent-readonly) button:has-text('Approve Plan')`.

## Case rules
- Every generation case sends exactly `Create image` by default (`CRD_TEST_PROMPT` may
  override for a one-off).
- The harness sets the AI model to the env-file default (`OPENROUTER_MODEL`) via
  `POST /api/assistant/model` and verifies it from the log.
- No size assertion on the Tier-0 prompt, ever.
- Every new user-visible state gets a screenshot, and every screenshot is opened with
  `read_file` and judged on function, clarity, readability, wording, and layout.

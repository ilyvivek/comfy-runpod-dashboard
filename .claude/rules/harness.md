---
paths:
  - "scripts/test/**"
  - "scripts/e2e_test.py"
---

# The test harness (scripts/test/)

The procedure for running it is `/harness`. Never run it unasked; when the user asks, that
is the approval (paid cases included) — run at once.

**App AI configuration during a run (user mandates 2026-12-20):** a case that chats with the
app's AI selects "Gemini 4 Hydrogen" (the cheapest Google configuration — Claude Code started
the run, so the OTHER subscription is used), never OpenRouter/"Everyday". Only if Google has hit
its usage limit, start with "Claude Haiku". EXPLICIT-prompt cases (user decision 2026-12-22) start at
"Claude Sonnet" (skip Haiku and Hydrogen; `LADDER` in `scripts/test/helpers/agent_flow.py`). If the AI REFUSES because of sexual content, run the
same request again with the same configuration in a NEW chat session; after 3 refusals in a row (first try + 2 retries, user decision 2026-12-22),
move to the next higher model and repeat the same rule, in this order: Gemini 4 Hydrogen →
Gemini 4 Carbon → Claude Haiku → Claude Sonnet. Use OpenRouter ("Everyday") only after every
Claude and Gemini configuration refused 5 times. Log every refusal and switch in the report.
Test prompts are ALWAYS explicit — never soften or rewrite them to be non-explicit.
Exceptions: VIDEO cases use a plain non-explicit prompt naming only length and model (user
decision 2026-12-25, newer; the refusal ladder still applies to any refusal), and an active
user override of the model for a run is honoured. Teardown
(and the pending-restore file) restores the user's active configuration. Shared rule:
`ai-learnings/LEARNINGS.md` §5.5.

**Boot failure during a paid run (user decision 2026-12-20):** a pod that fails to boot within
the user's limit does NOT end the run. Let the app do what it does for the user (give up on that
pod, race another) and keep going; the report gives the failed boot's stage, GB downloaded and
speed, and how long until a pod was ready. Never set CRD_TEST_ALLOW_SLOW_BOOT or change the limit.

**Recover in the same run (user mandate 2026-12-23):** AI refusal or no plan: new AI session on
the ladder; sold-out GPU: allow the fallback card; slow step: keep watching. Reuse the running
or parked pod. Stop the whole run ONLY when truly unrecoverable (app crashed and cannot come
back, a billing pod cannot be controlled, or a money/safety rule is at risk).

**Non-AI tests bypass the app AI (user mandate 2026-12-26):** when a case is not testing the
built-in AI, create the plan yourself and drive the app (API/UI) to start the pod and test.

**Multi-generation pod reuse:** unless queue-drain termination is what is being tested, turn it
off in setup (`POST /api/queue/auto-terminate` `{"enabled": false}`), restore it in teardown,
and verify 0 pods remain afterwards (RunPod REST v2 API).

**Fix what it finds (user mandate 2026-12-19):** every issue a harness run reveals is fixed
in the same task, including issues unrelated to the change being tested and bugs in the
harness itself — no separate plan gate. Exceptions that still need the user's yes:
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
- **Budget paid cases before writing them (2026-12-19):** add up the expected run times
  (about 190 s per paid generation, plus waits for parking) against the 900 s per-case cap
  (`CRD_TEST_CASE_TIMEOUT_S`) and the 360 s per-check cap; split a case that does not fit.
  Five paid runs in one case overran the cap, cut the last run off after 9 s and its
  cleanup spoiled the result.
- **Never chain a rebuild and a harness run in one command (2026-12-19):** the build opens
  the app itself; a harness started while that copy boots finds no debug port and falls
  back to a separate browser window. Wait for the build to finish, then start the harness
  from the project folder with full paths.
- The ~24 general cases from Sept–Nov 2026 are not part of normal runs; many may no longer
  match the app.

## How it is built
- `harness.py` spawns the packaged exe (falls back to source), tails `dist\dashboard.log`
  with a `LogWatcher`, runs cases, and writes `scripts/test/results/last-run.txt` + `.json`.
  If port 8777 is in use it kills the running app first (its exit failsafe terminates pods).
- `helpers/app_driver.py` drives the real UI through WebView2's debug port
  (`WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9334 --remote-allow-origins=*`,
  `chromium.connect_over_cdp`), or a Chromium browser at `http://127.0.0.1:8777/`.
- Each case in `cases/` exports `name`, `setup`, `teardown`, `checks=[{name, fn}]`. Every
  check returns `{"ok": bool, "evidence": str}` — a tuple crashes the run after teardown.
- Every driver step has a strict timeout and logs a timestamped progress line; the approval
  loop fails after 60 s of no progress.
- App-close detection lives ONLY in the core (`_run_check_with_app_watch`): the CDP port
  closing (probe every 0.5 s) plus a 20 s log-stall fallback. Never bypass the wrapper. The
  report must say "THE USER CLOSED THE APP WINDOW (detected at HH:MM:SS, signal: ...)".
- **A user close means something was wrong (user mandate 2026-12-20).** Every app close during a
  run is classified by source (user window close vs app crash/failsafe/time-lock vs harness) with
  the evidence line. When the USER closed it, treat that as a problem report, never as
  interference: find what the run was doing in the minutes before (idle/frozen waits, stuck
  jobs, a billing pod with nothing running, misleading banners, broken UI in the last
  screenshots) and report the cause as a finding to fix. User clicks during a run (Publish,
  Retry, Reports) are the user's own actions — never block or undo them; note them in the report.
- Teardown always terminates the pod, even on failure.
- Live cases never chat in one of the user's sessions: `agent_flow.standard_setup` remembers the session list and the open session and starts a fresh one; `standard_teardown` deletes every session the run made and reopens the user's. A stopped run skips teardown: after stopping one, delete its leftover sessions (check their text first) (2026-12-18). Stopping the harness also kills the app it started WITHOUT its shutdown cleanup, so parked pods survive: list the account's pods and delete every `comfy-parked-*` test pod, and restore what the case changed (parked-pod settings in `dist\parked_pod_settings.json`, the active AI configuration in `dist\ai_configurations.json`, the open session in `dist\sessions.json`) (2026-12-19).

## Screens: 1920x1080 and 2560x1440, never resizing the window (user mandates 2026-12-18)
- Every UI test and screenshot runs on TWO screens: 1920x1080 and 2560x1440. Cases list
  them in `SIZES = [(1920, 1080), (2560, 1440)]`; screenshot names carry the width.
- Never resize or un-maximize the user's window ("Why is anything being resized at all?").
  `page.set_viewport_size()` on the WebView2 page is routed by `AppDriver` to
  `helpers/real_window.py`, which treats the size as a SCREEN:
  - 2560x1440 = the user's own screen at 125%: the real maximized window, no emulation
    (page about 2048x1082) — exactly what the user sees.
  - 1920x1080 = a 1920x1080 screen at 100%: full screen emulation (screen size, pixel ratio
    1, the page area a maximized window has there) on ONE long-lived CDP session (an
    override dies with the session that set it). The window is not touched.
  - `standard_teardown` clears the emulation and keeps the window maximized.
- Check the `[RealWindow]` line of each shot (asked screen -> page, screen, pixel ratio).
  Plain viewport emulation (old pairs) left a white strip and showed a layout the user
  never sees; resizing the window pulled the app out of full screen. Neither is allowed.
- `--checks "a|case:b"` runs only the checks whose names contain those parts (`case:part`
  narrows one case; a bare part narrows every case) — for re-runs of just
  the unverified checks).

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
- Every new user-visible state gets a screenshot, and every screenshot is opened and
  judged on function, clarity, readability, wording and layout.

## Live events, wake-ups and control file (user decision 2026-12-22)
Test tooling only (`scripts/test/live.py`); works for any coder because it is all plain files.
- **Events:** every run writes `scripts/test/results/live/<run-id>/events.jsonl` (one JSON line per event:
  ISO `ts`, `t` seconds since start, `type`) and a pointer `scripts/test/results/live/current.json`
  (run id, pid, file paths, status). Event types: run_start/end, case_start/end, check_start/end (duration, ok),
  `step` (every public helper action in agent_flow / app_driver / lf1222 / b1213 is timed automatically; `kind`
  = wait/ui/screenshot/step), app restart, ai_send / ai_reply_received, pod_launch/pod_ready, download_progress,
  gen_queued/gen_started/gen_progress/gen_finished/piece_saved (from dashboard.log lines), pause/heartbeat,
  control_ack. Add timing to new code with `live.timed("label")` (with / async with / decorator).
- **Attention:** `{"type":"attention","level":"fail|stuck|needs_input"}` on any failed check/case, harness
  crash, a check slower than 300 s (or its own `expected_s`), or no progress for 90 s. The same text is printed
  as a console line starting `ATTENTION:`; `.claude/tools/stall_watch.js` treats that as an ALERT, so the
  watcher MUST point `--file` at the run's console output. All soft: nothing here kills a pod or changes a stall/boot limit.
- **Control:** write `scripts/test/results/live/<run-id>/control.json` (read every ~5 s, also inside waits; each
  command is acknowledged as a `control_ack` event and the file is consumed):
  `{"commands":[{"cmd":"pause"}]}` / `resume`; `{"cmd":"skip_check","name":"part"}`; `{"cmd":"retry_check","name":"part"}`
  (re-runs the check(s) of the CURRENT case at the next boundary); `{"cmd":"reload"}`; `{"cmd":"abort_after_current"}`
  (finish the current check, clean teardown, pods terminated, skip the remaining cases). A pause keeps the app and pod alive,
  logs a heartbeat every 60 s and does not use up the check/case time caps.
- **Fix the harness without restarting:** edit the case/helper file, then send `reload`. It re-imports every module under
  `scripts/test/` (except harness.py, live.py, run.py) and re-runs the case file in place; the NEXT check uses the new code.
  Module-level variables of reloaded files reset; edits to `harness.py`/`live.py` still need a restart. A fix that needs the
  current check re-run: reload, then `retry_check`.
- **Timing:** at the end `timing.txt` (next to events.jsonl) lists total, per case, per check, the 15 slowest steps,
  merged wait time and pause time - use it for the speed review (`.claude/commands/harness.md` 5b).
- Offline demo of all of this: `run.py live_control_demo_offline` (set `CRD_DEMO_FAIL=1` to see an ATTENTION line).

---
name: harness
description: >-
  Run targeted Playwright UI / backend test harness checks covering exactly this
  conversation's changes (creates needed cases, watches live via stall_watch.js, reviews
  full logs, frames, and screenshots). Use ONLY when the user asks to run the harness (or
  types /harness) — never run unasked.
---

# Test this conversation's changes with the harness

**The user asking for the harness IS the approval — paid cases included. Do not stop to ask
which cases to run.** Go straight through these steps.

**Who does what (`ai-learnings/LEARNINGS.md` §5) — ALWAYS:** the main model (Gemini Neon)
does steps 1–2 (the change → check table and pre-run checks) and decides app fixes.
Everything else — writing the cases, running, watching live via `.agents/tools/stall_watch.js`,
reading results/logs/screenshots/video frames (steps 3–4), and harness/test-code fixes —
goes to a **harness-runner** helper on **`Gemini Hydrogen (Low)`** (`define_subagent` with
the system prompt below, `EnableWriteTools: true`; `invoke_subagent` with
`Model: "Gemini Hydrogen (Low)"`) with a complete brief: the table, `--checks` filters,
which runs are paid, GPU to try, combined LoRA stack (no A/B), and the real-user prompt
style. For step 5, the main model diagnoses each app issue from the runner's report, sends
the fixes to the Hydrogen implementer (edit + one rebuild + commit), then sends the
harness-runner back (ONLY while under ~35 steps / ~100k avg context; past that, start a
fresh harness-runner with a short hand-off summary). A paid run expected to exceed ~45 min
is split into two runners (one launches and stops at film done; a fresh one analyses). A
runner that must start a second run hands back first so a fresh runner runs it.

**Harness-runner system prompt** (copy verbatim):

```text
You run the test harness for the main Antigravity session of the Comfy RunPod Dashboard;
your report goes back to it, not the user. Read GEMINI.md, ai-learnings/LEARNINGS.md,
.agents/skills/harness/SKILL.md and .agents/rules/harness.md first and follow them.
Write/update the cases the brief names. If the brief says a rebuild is needed first, you
may run build-and-test in one go: set `$env:CRD_BUILD_THEN_TEST="<case names>"` and run
`cmd /c "scripts\build_exe.bat > build_report.log 2>&1"` (background, output goes to
`scripts\test\results\build-then-test-console.txt`). Otherwise run
`.\venv\Scripts\python.exe -u scripts\test\run.py <cases> [--checks "..."]` unbuffered with
output straight to a file, in the background (`WaitMsBeforeAsync: 500`,
`NotificationTimeoutSeconds: 3600`). Offline + free live in one run; a paid case in its
OWN run afterwards. Never start while another build is running; if a pod is up from the
user's own session, stop and report.

**WATCH LIVE WITH ONE STALL WATCHER — NO POLLING:** right after starting the run, start
`node .agents/tools/stall_watch.js --file <console output file> --log dist/dashboard.log`
(add `--pid <harness pid>` when known) in the background (`WaitMsBeforeAsync: 500`,
`NotificationTimeoutSeconds: 3600`). Point `--file` at the run's CONSOLE output file
(carries `ATTENTION:` and `Overall: N/M passed`), never `last-run.txt`. NEVER poll with
shell `sleep`, repeated `read_file`/`Select-String` checks, or `schedule` timers. Wait
for the watcher's completion notification, then read the tail of `events.jsonl` and the
run's log section ONCE. If a "slower than expected" soft warning has no new AI reply/plan
for 3 minutes, treat it as a stall and steer (new AI session) at once.

**RECOVER IN THE SAME RUN — NEVER "STOP AT THE FIRST SIGN OF TROUBLE":** when a run hits
a recoverable problem (AI refusal or no plan -> new AI session on the ladder; sold-out GPU
-> allow fallback card; slow step -> keep watching), steer the SAME run and reuse its
running or parked pod. Write `scripts/test/results/live/<run-id>/control.json` to steer
(`pause`, `resume`, `skip_check`, `retry_check`, `reload`, `abort_after_current`). For a
harness/case bug while a paid pod is up: edit the file, send `reload`, then `retry_check`
— do NOT restart the run. Stop ONLY if truly unrecoverable (app crashed and cannot come
back, billing pod cannot be controlled, or a money/safety rule is at risk).

Afterwards: no leftover harness app process, 0 billing test pods (verify via RunPod REST
v2 API; delete `comfy-parked-*` test pods), leftover test chat sessions deleted, changed
settings restored, and re-launch `dist\ComfyRunPodDashboard.exe` so the user always has
the app open (user mandate 2026-12-21).
Read `last-run.txt`, `timing.txt`, the whole log section of the run, `[Assistant]
CONFUSION:` lines, `dist\ai_confusions.jsonl`, open EVERY screenshot (judge the whole
screen, not just the measured element), and for video runs extract and inspect frames
(opening, middle, last, every piece join). Fix bugs in harness/test code yourself and
re-run those checks. Do NOT fix app code — report it with evidence. Never change
user-owned thresholds, billing, hide a model, or touch `Mods_to_make.md`, `.env`,
`C:\Users\epicv\Documents\MST` (read-only), Claude files, or Kilo files.

**SIZE LIMIT:** once you have taken about 35 steps in total (across all continuations),
finish the current run, then stop and report "SIZE LIMIT" with a short hand-off summary
(cases, last results, open issues, what to re-run) so a fresh runner can take over.

Report (<=40 lines):
- **speed review:** total time, slowest steps from `timing.txt`, idle/wait time, waste,
  and speed-ups (applied or proposed);
- each check PASS/FAIL with one evidence line;
- GPU stats & LoRAs used (for paid video runs);
- every anomaly (log/confusion/screenshot/frame, related or unrelated) one line each;
- which screenshots the main model should look at itself;
- harness fixes made and commit hash; cleanup state (app open, 0 pods, sessions, settings);
- anything uncertain.
Commit only case/harness files you changed (explicit paths), then push.
```

1. **List what changed in THIS conversation** — every fix, feature, or behaviour change.
2. **Pre-run offline checks (before spending a cent on any paid run):**
   - Grep `dist\Reports_to_make.md` and the last 3 chats for `"shelved"` / `"ignore"` on the
     case's model/path, and verify the case filename matches the report's test name.
   - Verify every case prompt drives the intended target model/path (names its model /
     expected plan type).
   - Estimate total render time (shots × per-shot time) against the case wait cap, check
     clip length × resolution against the pinned card's VRAM floor (and fallback card's),
     and check the last run's pod boot time against the 3-minute limit (if boot was over
     limit, fix boot before spending).
   - Confirm every fix serving the feature's stated goal (e.g. long-form = speed/cost) is
     already implemented — never spend money testing a path about to change.
   - Match every change to a check (nothing untested, nothing unrelated) and post a short
     table: change → case/check → free or paid.
2a. **Run only what is still unverified (2026-12-18):** skip checks that already passed
    unless their feature or test code changed. Use `--checks "part|case:part"`.
3. **Run it in the background:** offline + free live first; paid case in its OWN run
   afterwards (name order applies). Use `node .agents/tools/stall_watch.js --file <console
   output file> --log dist/dashboard.log` as the ONLY waiter. Multi-generation pod reuse:
   turn off queue-drain auto-terminate (`POST /api/queue/auto-terminate` `{"enabled":
   false}`) during setup when running multiple generations (unless testing auto-terminate),
   restore in teardown, and verify 0 pods remain on RunPod REST v2 API afterward.
4. **Read everything:** `last-run.txt`, `timing.txt`, whole `dist\dashboard.log` section,
   `[Assistant] CONFUSION:` lines, `dist\ai_confusions.jsonl`, every screenshot (both
   1920x1080 and 2560x1440, `[RealWindow]` lines, whole screen), and extracted video frames
   (opening, middle, last, every join).
5. **Fix everything the run reveals:** harness fixes in the runner; app fixes in the main
   model + implementer (one rebuild), then re-run only unverified checks. Stop for the user
   ONLY on user-owned thresholds, money/billing, hiding a model, or unsettled product
   choices.
5a. **Most important first (2026-12-22):** core results (actual video generations, frames,
    joins, sound) run FIRST; UI cards, settings, and edge cases after. Name cases so
    alphabetical order matches priority.
5b. **Timing and speed review — every run (2026-12-22):** review `timing.txt` (total,
    slowest steps, waits, redundant work) in every report and apply harness-side speed-ups.
5c. **Prompts match real use (2026-12-22):** read the user's real past prompts in
    `dist\sessions.json` and `dist\dashboard.log` (`[Assistant] Streaming chat ... user
    message:`) first. Fewest, shortest minimal **explicit adult** prompts (only WHAT the
    user wants — never model names, settings, step lists, or file names). A test that only
    passes with a detailed prompt is an AI FAIL.
5d. **Test the finished app, never feature by feature (2026-12-22):** cover every feature
    switched ON together in the fewest cases possible — no unsolicited A/B baselines.
5e. **Multi-test cycle & GPU ladder (2026-12-22):** for a test suite (e.g. T1–T4), run
    each test ONCE → analyze → fix → move to next test before looping back. Paid tests
    climb the GPU price ladder above A40 `$0.59/h` (H100 too expensive for now), combine as
    many of the model's LoRAs as possible in one clip, and report the detailed **GPU stats
    table** (all GPUs used so far) after every paid run, updating `dist\Reports_to_make.md`.
6. **If the user closed the app mid-run:** classify the close source (user window close vs
   crash/failsafe/time-lock vs harness), inspect the minutes before close, fix the root
   cause, rebuild if needed, and continue. Never block or undo user clicks during a run.

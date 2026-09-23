# Queue-Scenario Test Campaign (deferred 2026-09-23)

**Status: PAUSED by the user ("let's put these tests off for now. They are not
too urgent") after 2 harness runs. Everything needed to resume is below.**

## 1. What the user wanted tested (directives, 2026-09-23)

1. **Same app session, different pod sessions.** Generate an image with the AI
   agent; the pod auto-terminates when the run finishes; then ask the AI agent
   AGAIN in the SAME conversation. The user reports the second generation
   "doesn't work for some reason". Figure out why and make the AI agent able
   to generate regardless of the app state.
2. **Add to the queue while a pod is already running.** Start a generation,
   then WHILE that image is generating, get the agent to create another image
   and add it to the queue, so the SAME pod generates multiple images
   back-to-back.
3. **Prompt for every generation attempt: exactly `Create image`. Queue/run at
   least THREE images per scenario.**
4. **Clear Chat clicked MID-RUN** must also be tested: after the clear, a new
   "Create image" must still generate.
5. **Terminating a pod must NOT clear the queue** — the queue persists and
   picks up where it left off (user mandate 2026-09-23; SUPERSEDES the
   2026-09-21 "cancel queued jobs on manual termination" mandate).
6. **Harness timeout raised to 10 minutes** for the entire harness (user
   directive 2026-09-23).
7. Extra scenarios the user DEFERRED (do not test unless asked): second prompt
   while the pod is still booting; manual pod termination mid-queue; cancelling
   a queued job while another generates; app window close mid-queue.

## 2. What was BUILT (all in the repo, committed)

Three new harness cases + one shared helper (none are bundled in the exe —
`scripts/test/` is a sidecar):

- [`scripts/test/cases/ai_agent_repeat_generations.py`](../scripts/test/cases/ai_agent_repeat_generations.py)
  — Scenario 1. ONE app launch, ONE conversation (never cleared). Sends
  "Create image" 3 times sequentially; after each image it waits for the pod
  to auto-terminate, then sends the prompt again. PASS = 3 images, 3 DISTINCT
  pod ids, every run 'done', pod terminated after each attempt. Per-attempt
  10-min cap (env `CRD_TEST_ATTEMPTS` to change the count).
- [`scripts/test/cases/ai_agent_queue_midrun.py`](../scripts/test/cases/ai_agent_queue_midrun.py)
  — Scenario 2. Prompt 1 launches the pod + enqueues job 1; prompts 2 and 3
  are sent WHILE job 1 runs. PASS = the AI ENQUEUES (queue reaches 3 jobs, no
  second pod, no bare `generate` bypassing the queue), 3 images from ONE pod,
  queue drains, pod auto-terminates.
- [`scripts/test/cases/ai_agent_clear_chat_midrun.py`](../scripts/test/cases/ai_agent_clear_chat_midrun.py)
  — Scenario 3. Sends "Create image", waits until the run is mid-flight
  (queue job started), clicks `#assistant-clear` (JS click), then sends
  "Create image" again. PASS = image 2 generated after the clear + pod
  terminated at the end.
- [`scripts/test/helpers/agent_flow.py`](../scripts/test/helpers/agent_flow.py)
  — shared step functions (send/plan/image/done/pod-gone/queue-poll/output-
  poll) + the terminate-and-verify teardown. Used by all three new cases.

## 3. What was ALREADY FIXED this session

Harness-side (no exe rebuild needed — `scripts/test/` is not bundled):

- **Pod-terminated detection** (`agent_flow.step_wait_pod_gone`): the pod can
  be terminated by the agent's finally block ("auto-terminated the pod it
  launched") OR by the queue worker when the queue drains ("generation queue
  drained — pod auto-stopped"). Run 1 failed because the helper waited for the
  agent wording only, sat blocked ~2 min, and the user closed the window. Now
  a NON-BLOCKING async poll accepts BOTH wordings + the pod status
  (offline/terminating).
- **`outputs_before` baseline bug**: the baseline was stored at the harness
  top level but read from the state dict, so ALL historical images counted as
  "new" (run 1 reported 41 "new" files). Fixed in `step_wait_image` +
  `wait_output_count`.
- **Teardown REST verify**: `rest_kill_all_pods` imports `backend.config` —
  needs the REPO ROOT on sys.path (`parents[3]` from `helpers/`; `parents[2]`
  is `scripts/` — this bug fired TWICE live: "No module named 'backend'").
- **Timeout default 10 min** in `ai_agent_generate.py` + the harness docstring
  (user directive).

App-side (BUNDLED — the exe was rebuilt with these):

- **QUEUE PERSISTS ACROSS TERMINATION** (user mandate 2026-09-23):
  [`backend/main.py`](../backend/main.py) `pod_terminate` no longer calls
  `cancel_all_pending` — it logs that the queue KEEPS its pending jobs.
  [`backend/generation_queue.py`](../backend/generation_queue.py)
  `_process_job` step 1 now waits INDEFINITELY for a pod (was 900 s then
  fail) with a 5-min heartbeat log. $0-idle unaffected: no pod = no cost while
  waiting; the app-shutdown path still terminates the pod and logs lost jobs.

## 4. What the two runs showed (evidence, 2026-09-22 21:59-22:14)

- **Run 1 (21:59)**: attempt 1 PASSED end-to-end — plan (13 steps: set_prompt,
  set_negative_prompt, 8 add_model, build_workflow, launch_pod,
  enqueue_generation), image in ~6 min, run 'done', pod terminated by the
  QUEUE worker at 22:06:25 (`reason: generation queue drained — pod
  auto-stopped`). The harness then got stuck on the wrong log line (fixed) and
  the user closed the window at 22:08:18 — attempt 2 never ran.
- **Run 2 (22:11)**: plan card appeared 38 s after the prompt; the user closed
  the window at 22:14:17 during the boot/image wait (nothing failed — the
  close aborted the run).
- **The actual "second generation in the same conversation" bug has NOT been
  observed yet** — attempt 2 never ran in either session. Prime suspects to
  check FIRST when resuming (from code reading, NOT yet confirmed):
  1. `_server_workflow_id` / `_server_selected_recipe` in
     [`backend/agent_loop.py`](../backend/agent_loop.py) are module-level and
     NEVER reset on pod termination — the second run's generate step may
     target the PREVIOUS run's workflow, which `prune_ai_workflows()` DELETED
     after the first successful generation (AI workflows are one-shot).
  2. The chat history still contains the first plan; the model may skip
     add_model/build_workflow because it "remembers" them, but the server
     queue was cleared by the termination.
  3. The snapshot has NO generation-queue section — for scenario 2 the AI
     cannot see that a job is already running, so it may emit a bare
     `generate` (bypassing the queue) or a `launch_pod` that FAILS ("never
     launch two pods"). Likely fix: add a GENERATION QUEUE section to
     `_build_state_snapshot` in [`backend/assistant.py`](../backend/assistant.py).
- No `[Assistant] CONFUSION:` lines in the log; no confusion ledger file
  exists yet (`dist/ai_confusions.jsonl` absent).

## 5. How to resume (exact commands)

```
set "CRD_TEST_PROMPT=Create image" && .\venv\Scripts\python.exe scripts\test\run.py ai_agent_repeat_generations
set "CRD_TEST_PROMPT=Create image" && .\venv\Scripts\python.exe scripts\test\run.py ai_agent_queue_midrun
set "CRD_TEST_PROMPT=Create image" && .\venv\Scripts\python.exe scripts\test\run.py ai_agent_clear_chat_midrun
```

- The harness kills any running app instance first; do not use the app while
  it runs. Each run spends real pod money (~$0.10-0.50 per attempt).
- After EVERY run: read the ENTIRE run section of `dist/dashboard.log`
  (FAILED/WARNING/ERROR/self-correct lines) + scan for
  `[Assistant] CONFUSION:` lines (AGENTS.md mandates).
- After the campaign: `.\venv\Scripts\python.exe scripts\kill_pods.py` must
  report 0 pods (the teardown also verifies via the RunPod REST API directly).
- If backend/frontend files change while fixing: rebuild the exe
  (`scripts\build_exe.bat`) BEFORE re-running (the harness tests the exe).

## 6. Open watch items for the resume session

- The app-close watcher's 20 s log-stall fallback can FALSE-fire during long
  QUIET waits (e.g. waiting for a pod to terminate after everything went
  idle). The pod-gone poll is now fast (<20 s normally), but if a false
  "THE USER CLOSED THE APP WINDOW (signal: the app stopped writing to
  dashboard.log for 20 s)" appears while the window is actually open, that is
  the cause — the CDP-port signal is the reliable one.
- Attempt 2+ of `ai_agent_repeat_generations` is where the user-reported bug
  should appear. Capture the AI's plan + the exact failure from the log before
  changing any code (AGENTS.md rule 7: diagnosis BEFORE fixes).
- The queue-persistence change (Section 3) is IN the rebuilt exe but has NOT
  been verified live yet — scenario: queue 2+ jobs, terminate the pod manually,
  relaunch, the jobs must resume on the new pod.
# True Agent Loop — Server-Side AgentLoop Engine

Status: PLAN for user review. No code changes until approved.

## 1. Goal

Turn the built-in AI into a **goal-driven autonomous agent**: it assembles an
algorithm (plan) from building blocks, the user approves it once, and a
SERVER-SIDE **AgentLoop** executes each step, OBSERVES the result, and on
failure re-calls the model to DIAGNOSE + SELF-CORRECT — instead of today's
frontend `for` loop that stops dead on the first error.

## 2. Architecture

```mermaid
flowchart TD
    U[User types a goal] --> C[assistant chat return plan]
    C -- plan + approval request --> B[POST api/agent runs]
    B --> L[AgentLoop background task]
    L --> S1[Run next step in plan]
    S1 -- guarded action? --> A[Broadcast approval_needed]
    A --> P[User approves via api/agent approval]
    A --> L
    S1 -- execute --> R[Observe step result]
    R -- success --> S1
    R -- failure --> M[Re-call model with error + live state]
    M -- new step to fix --> S1
    M -- give up after cap --> Q[Ask user]
    L -- progress events --> W[websocket ws/progress]
    W --> F[Frontend renders agent status and approval cards]
    L --> DONE[Verify + optionally collect feedback]
```

## 3. New backend module: `backend/agent_loop.py`

- **`AgentSession`** dataclass — the loop's working memory that today does not
  exist:
  ```
  {
    "run_id": "ag_...",
    "goal": str,
    "plan": [steps],
    "step_index": int,
    "results": [per-step result strings],
    "errors": [per-step errors],
    "messages": [the model conversation for self-correction],
    "status": "proposing" | "awaiting_approval" | "running" | "done" | "failed" | "cancelled",
    "retries_in_a_row": int,
  }
  ```
- A session registry (dict keyed by `run_id`). Guarded by an asyncio lock.
- **`start_agent_run(goal, plan, messages)`** — spawns the AgentLoop as an
  `asyncio.create_task`.
- **`approve(run_id, approval_id, approved)`** — resolves an awaited
  `asyncio.Event` so the loop continues after a guarded action or plan
  approval. Denied guarded actions abort the run (or offer "edit the step").
- **Cancellation** — `cancel(run_id)`: on user cancel, terminate the loop; on
  app shutdown, cancel ALL runs (preserves the $0-idle guarantee).

## 4. The loop (execute → observe → decide → act)

1. Emit `agent_run_started` (run_id, goal).
2. **Plan approval**: if the run came from a fresh plan, broadcast
   `agent_approval_needed` with the whole plan (same shape the frontend's
   `renderPlanCard` uses today) and WAIT. User's Approve → run; Deny → abort.
3. For each step:
   - **Guarded action** (launch_pod, generate, add_model, add_custom_node,
     edit_workflow, terminate_pod, etc. — reuse `GUARDED_ACTIONS`):
     broadcast `agent_approval_needed` for THAT step and WAIT. This preserves
     the user mandate: billing/destructive actions ALWAYS require approval,
     even inside an approved algorithm or listener.
   - **Backend-executable action** — execute directly against existing
     endpoints/logic (see section 5).
   - **Form-fill action** (set_prompt, set_seed, set_gpu, …) — broadcast
     `agent_form_update` with the action; the frontend applies it to the DOM
     via its existing `applyAction` switch and POSTs back a step-result ack.
   - **Observe**: record the result string into `results[]`. For a generate
     step, reuse the existing readiness/output-done waiters so the loop knows
     the image was saved (or the exact error).
4. **On failure (the self-correct loop):**
   - Append a user message to `session.messages`: `[step N failed: <error>]
     <live state snapshot> Diagnose the root cause and emit the next action(s)
     to fix it and continue toward the goal — or say 'give up' if it cannot be
     fixed.` The model gets the SAME system prompt + guidelines + knowledge.
   - Execute whatever it returns (guarded → approval again). Cap at
     `MAX_CONSECUTIVE_FAILURES = 4`; past that, ask the user.
   - This is the observe→decide→act loop that makes it an agent. Today the
     plan executor `throw`s and stops.
5. **Verify**: when the plan is done, emit `agent_run_done` with a summary
   (steps run, images saved). The AI's Verify step (check output exists)
   happens inside the loop like any other step.
6. **Learn**: `collect_feedback` / `record_feedback` steps stay in the plan;
   listener runs re-use them.

## 5. Backend-executable actions (execute server-side)

Replicate the frontend `applyAction` outcomes using existing server code so the
agent can run WITHOUT the frontend being the executor:

- `launch_pod` / `terminate_pod` — the existing `runpod_manager` + `/api/pod/start` logic.
- `generate` — existing `/api/generate` logic (workflow + recipe graph +
  params + type-aware injection already in `comfy_client.py`).
- `add_model` — push into the server-side queued-models store
  (`PodState.queued_models`, the same one the launch/generate read) so the
  frontend rows stay in sync via the existing state broadcast.
- `add_custom_node` — custom-node registry write (exists).
- `edit_workflow` / `save_workflow` — existing endpoints' logic.
- `edit_knowledge` / `edit_guidelines` — existing find/replace apply.
- `record_feedback` / `update_preferences` — tracking writes.
- `add_listener` / `remove_listener` — agent_listeners module.
- `propose_combos`, `search_civitai` — recipe library + Civitai API.
- `delete_recipe` / `import_recipe` / `rebuild_image` / `set_disk` —
  existing guarded endpoints.
- Research: `web_search`, `fetch_url`, `node_pack` — reuse `_run_web_tools`,
  but for the loop raise the cap: research may loop until confidence is high,
  then the model must state confidence before proposing (redesign §2.4).

Any action the backend cannot execute (form-field only) falls to the
frontend-bridge ack (section 4, form-fill).

## 6. Live-context tools (on-demand— fixes gap 1.5)

The loop can call these on demand between steps (new, small functions in
`agent_loop.py` calling existing modules):

- `get_pod_log()` → `/api/pod/logs` logic.
- `get_workflow(id)` → workflows list/detail logic.
- `get_recipe(id)` → recipe detail logic.
- `get_output_metadata(filename)` → outputs metadata logic.
- `list_outputs()` → outputs list logic.

Result is fed to the model in the self-correct / next-decision call. This
replaces "one prebaked snapshotper turn" with live inspection.

## 7. Frontend changes (`frontend/app.js` + `index.html`)

- New websocket event handlers for `agent_run_started`, `agent_step_*`,
  `agent_form_update`, `agent_approval_needed`, `agent_run_done`:
  - **Agent status card** — a compact live step tracker in the assistant panel
    (run_id + goal + current step + step index). Frosted-glass, matches style.
  - **Approval card** — reuse `renderPlanCard`-approachmarkup; Buttons now
    POST to `/api/agent/{run_id}/approval {approval_id, approved}`.
  - **Form bridge** — a small dispatcher that applies `agent_form_update`
    actions using the EXISTING `applyAction` code path and POSTs
    `agent_step-result`.
- The old frontend `renderPlanCard` executor loop (`app.js` ~3074–3271) becomes
  **legacy/read-only for display** — it must NOT run steps itself anymore for
  agent runs. Non-agent single-action proposals keep working today.
- `refreshListeners`/listener panel unchanged.

## 8. Listener integration (reactive agent)

`_run_listener` in `main.py` currently drains `chat_stream` into the void and
stops. CHANGE: it starts an `AgentLoop` run whose goal is the listener's stored
response; approvals surface in the UI; the run's progress events are visible.
This makes listeners real autonomous agents instead of invisible one-shot
turns. Listeners remain approve-once, removable, billing still gated.

## 9. Consistency rules kept intact

- `GUARDED_ACTIONS` table unchanged: every billing/destructive/data-modifying
  action requires approval, including inside the loop and inside listeners.
- Read-only research in the loop needs NO approval.
- Secrets never logged; `_redact` still applied.
- $0.00 idle: an AgentLoop run must not keep a pod alive by itself; loop
  cancellation fires pod termination on shutdown. Listeners never auto-approve
  billing — they PROPOSE and surface a card.
- The model-name-invention guard (fix 2026-08-29) stays: edit values must be
  exact filenames from the snapshot's queued models.

## 10. Testing (per AGENTS.md rule 8a — THE USER runs these in the app)

- Test 1 — Minimal-input generation: type a goal; the rule proposes one plan;
  approve once; the loop runs to completion (launch → models → generate →
  save → feedback) with NO further input, streaming step status.
- Test 2 — Self-correction: launch a recipe that fails (missing node/model);
  expect the loop to detect the failure, re-call the model, propose a fix
  (approval card if guarded), apply it, and continue WITHOUT a manual retry.
- Test 3 — Guarded billing inside an approved plan: insert a launch_pod step;
  expect an approval card to appear and the loop to WAIT (no auto-second-
  launch, no double billing).
- Test 4 — Listener fires: add "when generation_error fires, diagnose and
  propose a fix"; fail a generation; expect an agent run to appear in the UI
  with a proposed fix card.
- Test 5 — Cancel: click cancel mid-run; expect the pod to terminate (no idle
  cost) and the run to stop cleanly.
- Test 6 — Regression: a normal Q&A chat turn still works; single-action
  proposals still render red/green diffs.

## 11. Build + handoff

- All backend + frontend + prompt/knowledge edits FIRST, then
  `scripts\build_exe.bat` ONCE (standing rule), then commit + push.
- Update `backend/assistant_knowledge.md` with the agent-loop protocol in the
  same task (AI reference manual sync rule).
- Update HANDOFF.md pending-work section; clear the log after verification.
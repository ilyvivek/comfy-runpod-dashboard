# Generation Queue — Multi-Image Pod Sessions (implementation plan)

Status: APPROVED by user 2026-09-21 (All-in: full queue). Architect plan — Code mode implements.
Related: session 76 "batch generation" idea (skipped then), now built properly.

---

## 1. Goal

Let the user AND the AI agent queue MULTIPLE image generations that run one
after another on the SAME pod session, each with its OWN models, prompt, and
settings. The pod stays alive until the queue drains; an AI-started pod is
auto-terminated once the queue is empty (the $0-idle guarantee). The user can
add jobs while the pod is running and generating.

## 2. Current state (verified from source, 2026-09-21)

- ONE generation at a time, globally: `_generation_task` single-flight lock in
  [`backend/main.py`](../backend/main.py) line 739 rejects with 409 while a
  generation runs.
- The AI agent's plan executes steps sequentially (`_run_agent` in
  [`backend/agent_loop.py`](../backend/agent_loop.py) line 1300). A plan CAN
  already contain multiple `generate` steps; each waits for its own output via
  `_observe_generation` (line 1173) which watches for "the newest file in
  OUTPUT_DIR to change" — fragile with concurrent generations.
- The model queue is GLOBAL: `PodState.queued_models`
  ([`backend/runpod_manager.py`](../backend/runpod_manager.py) line 159). The
  generate endpoint builds a fresh workflow from ALL queued models
  (`build_workflow_from_models`). Per-image model sets are impossible today.
- Live downloads onto a running pod ALREADY work:
  `download_models_live()` (runpod_manager.py line 2024) + the port-8189
  reporter + the pre-submission model-presence waits (60 s / 30 s). This is
  the machinery the queue needs for "different models per job".
- ComfyUI itself has a NATIVE FIFO queue (`POST /prompt` returns a prompt_id;
  `/history/{prompt_id}` returns exact outputs). The app never uses it — it
  submits one prompt and waits. We will NOT use the native queue for
  submission (a later job's models may not be downloaded yet → value_not_in_list
  → paid pod minute burned). We use an APP-LEVEL queue with a worker.
- Pod termination today: the agent's `finally` block terminates the pod it
  launched when the plan completes (agent_loop.py line 1472). The idle
  watchdog (`_idle_watchdog`, runpod_manager.py line 1293) auto-terminates
  after `IDLE_TERMINATE_MINUTES` of no `touch_activity()`.
- Experiment feature: the 🧪 button pre-fills the assistant input asking for
  an experiment session; the AI proposes an app-plan of 2-4 test generations,
  each `generate` step carrying an `intent` field, with `collect_feedback`
  steps after each (assistant.py line 575; frontend/app.js line 5014).

## 3. Architecture

New module: `backend/generation_queue.py` — a job list + an asyncio worker.

```mermaid
flowchart TD
    A[User: Add to Queue button / batch prompt box] --> Q[(GenerationQueue)]
    B[AI agent enqueue_generation step] --> Q
    C[Experiment plan enqueue steps] --> Q
    Q --> W{Queue worker loop}
    W -->|next pending job| D[Ensure pod running + ComfyUI ready]
    D --> E[Prefetch: live-download missing models + wait]
    E --> F[Build workflow from THIS job's models + params]
    F --> G[Submit prompt_id]
    G --> H[Wait /history prompt_id + download outputs]
    H --> I[Mark done, broadcast queue_updated]
    I --> Q
    Q -->|queue empty + no agent run| T[Auto-terminate AI-started pod]
```

### 3.1 `GenerationJob` dataclass

```python
@dataclass
class GenerationJob:
    job_id: str                 # "qj_" + uuid hex
    source: str                 # "ai" | "user" | "experiment"
    status: str                 # pending|preparing|generating|done|failed|cancelled
    models: list[dict]          # [{type, url, filename}] — THIS job's model set
    params: dict                # prompt, negative_prompt, steps, cfg, seed,
                                # sampler, scheduler, width, height, lora_strength, intent
    workflow: dict | None       # optional pre-built graph (recipe-driven jobs)
    recipe_id: str = ""
    prompt_id: str = ""
    output_files: list[str] = field(default_factory=list)
    error: str = ""
    created_at: float = 0.0
    started_at: float = 0.0
    finished_at: float = 0.0
    run_id: str = ""            # agent run that enqueued it (for attribution)
```

### 3.2 Queue worker loop

- Single asyncio task, started at app startup (lazy on first enqueue).
- Pops the next `pending` job (FIFO), sets `preparing` → `generating` → `done`/`failed`.
- Per job:
  1. If no pod running → wait for one (the AI/user launches; the worker waits
     up to a timeout, then marks the job `failed` with a clear message).
  2. Wait for ComfyUI ready (reuse `wait_until_comfy_ready` with the boot
     progress relay so the stall popup still works).
  3. **Prefetch**: for the NEXT pending job, kick off `download_models_live`
     for models not already on the pod (fire-and-forget task) so the next
     job's downloads overlap this job's generation.
  4. For THIS job: live-download any missing models + wait for them to appear
     (reuse the existing pre-submission model-presence wait).
  5. Build the workflow from THIS job's `models` + `params` (reuse
     `build_workflow_from_models`; recipe jobs use their stored graph).
  6. Submit via `ComfyClient.submit_workflow` → prompt_id.
  7. Wait for completion via `listen_progress` + `download_outputs(prompt_id)`
     (exact per-job outputs — NOT the newest-file heuristic).
  8. Write `intent` metadata if present; broadcast `generation_done` +
     `queue_updated`; `touch_activity()`.
- On ANY per-job failure: mark `failed` with the error, log loudly, CONTINUE
  to the next job (failure isolation). Broadcast `queue_updated`.
- When the queue is empty: broadcast `queue_drained`. If the pod was
  AI-started AND no agent run is active → auto-terminate (see §5).

### 3.3 Endpoints (all in `backend/main.py`)

| Method | Path | Body / Purpose |
|---|---|---|
| POST | `/api/queue` | Add a job `{models[], params{}, recipe_id?, workflow?}` → `{job_id}` |
| GET | `/api/queue` | List all jobs (full state for the panel) |
| DELETE | `/api/queue/{job_id}` | Remove a PENDING job (not running) |
| POST | `/api/queue/{job_id}/cancel` | Cancel pending; for a RUNNING job, cancel the ComfyUI prompt + mark cancelled |
| POST | `/api/queue/clear` | Remove done/failed/cancelled jobs (keep pending/running) |
| POST | `/api/queue/reorder` | `{job_ids: [...]}` — new FIFO order for pending jobs |

### 3.4 The 409 lock is replaced

- `_generation_task` single-flight lock is REMOVED from the manual path.
- The manual "Generate" button becomes "enqueue" (POST `/api/queue`).
- The AI's `generate` action becomes `enqueue_generation` (see §4).
- The queue worker is the ONLY consumer of the GPU.

## 4. AI agent integration

### 4.1 New action: `enqueue_generation`

- Shape: `{"type": "enqueue_generation", "models": [...], "params": {...}, "intent": "..."}`
- Backend-executable (add to `BACKEND_EXECUTABLE` in agent_loop.py line 90).
- `_execute_enqueue_generation`: validates the model set (required-type check
  for diffusion sets), POSTs to the queue, returns `{job_id, position}`.
- The agent's plan can contain MULTIPLE `enqueue_generation` steps — each
  becomes a queue item with its OWN models + params + intent.
- The agent's `generate` step is REPLACED by `enqueue_generation` in the
  instructions. The old `generate` action stays for backward compat but is
  deprecated in the instructions (it enqueues a single job and waits).

### 4.2 Agent run completion vs queue

- The agent's `finally` block (agent_loop.py line 1472) currently terminates
  the pod it launched when the plan completes. NEW RULE:
  - If the queue still has pending/running jobs → do NOT terminate; log
    "queue still has N job(s) — pod stays up until the queue drains".
  - If the queue is empty → terminate as today.
- The agent's run should also be able to WAIT for its own jobs: after the
  plan's enqueue steps, the run can poll the queue for its `run_id` jobs and
  report per-job outcomes in the run summary. (Simplest correct behavior:
  the run ends when its plan steps finish; the queue worker continues; the
  run's summary lists the enqueued job_ids. The pod stays up until the queue
  drains regardless of run end.)

### 4.3 Experiment feature uses the queue

- The experiment plan (assistant.py line 575) already emits 2-4 `generate`
  steps with `intent`. Change the instruction to emit `enqueue_generation`
  steps instead. Each test becomes a queue item with its own models/params
  and its `intent` preserved (already written into image metadata by the
  worker, §3.2 step 8).
- `collect_feedback` steps stay as-is (they are UI/form actions).
- The 🧪 button text (frontend/app.js line 5020) is updated to mention the
  tests run through the queue and the pod stays up until all tests finish.

## 5. Pod lifecycle & the $0-idle guarantee

- **Idle watchdog** (`_idle_watchdog`): must NOT kill the pod while the queue
  has pending/running jobs. Add a check: if the queue is non-empty, treat the
  pod as active (skip termination). `touch_activity()` is already called on
  each job start/finish by the worker.
- **Agent finally block**: terminate only when the queue is empty (§4.2).
- **Queue drained**: broadcast `queue_drained`; if the pod was AI-started
  (`launched_pod` on the session that started it, or a new
  `PodState.ai_started` flag) → auto-terminate. If the user started the pod,
  leave it running (user's pod, user's choice) — the idle watchdog still
  guards it.
- **App shutdown / window close**: the existing shutdown failsafe terminates
  the pod. The queue is in-memory and dies with the app (jobs are NOT
  persisted — pods are ephemeral; a restart starts fresh). Log a warning if
  jobs were lost.

## 6. Frontend changes

### 6.1 Queue panel (new, glassmorphic per style.css tokens)

- Collapsible panel (like the assistant panel pattern) showing job cards:
  - Job #, source chip (AI / You / 🧪 Experiment), status chip
    (waiting / downloading / generating / done / failed / cancelled)
  - Prompt preview (truncated), model count, resolution, steps
  - Per-job progress bar (from `progress` events, keyed by prompt_id)
  - Output thumbnail when done (click → viewer)
  - Error text when failed
  - Cancel button (pending/running) + remove button (done/failed)
- Running cost total at the top (sum of `cost_per_hr * runtime` — display
  only, money stays read-only).
- Reorder controls (▲/▼) for pending jobs.

### 6.2 Manual form

- "Generate" button becomes "Add to queue" (POST `/api/queue` with the current
  form state + the current model rows as THIS job's model set).
- New "Batch prompts" textarea: one prompt per line → one job each (same
  models/settings, per-line prompt).
- The form's model rows are COPIED into the job (not the global queue), so
  later form changes don't affect already-queued jobs.

### 6.3 WebSocket events

- `queue_updated` (full job list) — the panel re-renders.
- `queue_drained` — toast + (if AI-started pod) "pod will auto-stop".
- `generation_done` / `generation_error` continue to work (the worker
  broadcasts them per job).

## 7. AI knowledge sync (mandatory, same task)

- [`backend/assistant.py`](../backend/assistant.py): replace `generate` with
  `enqueue_generation` in ACTION_INSTRUCTIONS; document the queue, per-job
  models, prefetch, pod-until-drain, and the experiment flow.
- [`backend/assistant_knowledge.md`](../backend/assistant_knowledge.md): new
  section on the generation queue (how to plan multi-image runs, per-job
  model sets, live downloads between jobs, pod termination rules, queue
  endpoints, failure isolation).
- [`backend/assistant_guidelines.md`](../backend/assistant_guidelines.md):
  experiment section updated — tests are queue items; the pod stays up until
  the batch drains; keep batches short (cost).
- The AI must be told: it can enqueue jobs while a pod is generating, it can
  mix models across jobs, and it should PREFER reusing models already on the
  pod to avoid re-downloads.

## 8. Files touched (implementation checklist)

Backend:
- NEW `backend/generation_queue.py` (job dataclass + worker + prefetch)
- `backend/main.py` (queue endpoints, remove 409 lock, wire worker, queue-aware
  shutdown log)
- `backend/agent_loop.py` (`enqueue_generation` action, finally-block queue
  check, run summary lists job_ids)
- `backend/runpod_manager.py` (idle watchdog queue check, `ai_started` flag)
- `backend/assistant.py` (action instructions)
- `backend/assistant_knowledge.md` (queue section)
- `backend/assistant_guidelines.md` (experiment section)
- `backend/comfy_client.py` (only if a helper is needed — e.g. cancel prompt
  via `/queue` DELETE; verify against ComfyUI API first)

Frontend:
- `frontend/index.html` (queue panel markup, batch prompt box)
- `frontend/style.css` (panel styles matching the glassmorphic aesthetic)
- `frontend/app.js` (queue panel render, add-to-queue, batch prompts, cancel/
  reorder, websocket handlers, experiment button text)

Docs:
- `plans/plan.md` (architecture decision)
- `HANDOFF.md` (this task's completion + pending verification)

## 9. Verification (user runs in the app — per rules §8)

- Step → Open the app, queue 2 jobs with DIFFERENT prompts but the SAME model set, click "Add to queue" twice.
- Expected → Both appear in the queue panel; the pod boots once; image 1 generates, then image 2; both saved; pod auto-stops after the queue drains (if AI-started).
- Failure → Second job errors with "generation already in progress" (the 409 lock was not removed) or the pod stops after job 1.

- Step → Queue job A (model X), then job B (model Y, different). Start the pod.
- Expected → Job A generates; while it runs, job B's model Y downloads (prefetch); job B generates without a long pause; no `value_not_in_list` error.
- Failure → Job B fails with a missing-model error (prefetch or model-presence wait broken).

- Step → Ask the AI: "Generate 3 images: [prompt 1] with [model A], [prompt 2] with [model B], [prompt 3] with [model A]".
- Expected → The AI plans 3 `enqueue_generation` steps; the queue shows 3 jobs; the pod stays up until all 3 finish; then auto-stops.
- Failure → The AI still emits a single `generate` step, or the pod stops after the first image.

- Step → Click 🧪 Experiment; approve the plan.
- Expected → The experiment's 2-4 tests appear as queue items with 🧪 chips and intents; they run sequentially on one pod; the pod stops when the batch drains.
- Failure → Tests run as separate pod sessions, or intents are missing from the Details pane.

- Step → While a job is generating, click "Add to queue" with a new prompt.
- Expected → The new job is added as pending and runs after the current one; no 409 error.
- Failure → The app rejects the add while generating.

- Step → Cancel a pending job; cancel a running job.
- Expected → Pending job is removed; running job is cancelled and the next job starts.
- Failure → Cancel does nothing, or the pod terminates.

## 10. Build & commit checklist (rules §1, §4)

- [ ] All code + knowledge + doc edits done FIRST
- [ ] `scripts\build_exe.bat` run ONCE at the end (bundles backend/, frontend/,
      workflows/, assistant_knowledge.md, assistant_guidelines.md)
- [ ] `git add -A && git commit && git push origin main`
- [ ] Completion summary states the exe rebuild result explicitly
- [ ] HANDOFF.md updated (completed work + pending verification)
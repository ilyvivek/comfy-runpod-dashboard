# Queue GPU Cost + AI Plan-Format Fix (plan)

Status: PROPOSED (UPDATED 2026-09-21 — user clarified the per-image model rule) — Architect plan, awaits user approval. Code mode implements.

## 1. What the user asked

1. Explain how the queue system works re GPU selection — does it pick bigger/more
   expensive GPUs when more images are queued?
2. Evaluate the alternative: instead of renting a larger GPU to run many images,
   **clear everything from the pod that ComfyUI doesn't need for the NEXT image**
   (including the finished image, already downloaded to local storage), so each
   image starts from a fresh pod state — more images on the SAME cheap pod.
   Would it work? Blind spots? Enhancements? QoL upgrades?
3. Fix the AI agent's plan format — the latest request (2026-09-21 12:57) emitted
   a completely wrong format (YAML-style `app-actions` with an invented
   `generate_images` action instead of the JSON `app-plan` block).
4. Instruct the AI that the **plan must ALWAYS be the last thing in its reply** —
   anything after it is cut off. User-facing info goes BEFORE the plan.
5. (CLARIFIED 2026-09-21) The per-image rule is NOT "use a different model per
   image". Each image's models + settings must be DECIDED INDIVIDUALLY — the
   result may be the SAME models (genuinely the best fit for multiple images) or
   DIFFERENT ones. The current wording "Reusing the same models/settings for
   every image is a HARD RULE violation" (assistant.py:757-765) is wrong on two
   counts: it BANS sameness, and it contradicts the parenthetical that already
   permits reuse. Rewrite it to PER-IMAGE DECISION wording (section 4.4).

## 2. How GPU selection actually works today (verified from source + log)

### 2.1 The recipe: models -> VRAM floor -> cheapest GPU

- [`backend/runpod_manager.py`](../backend/runpod_manager.py) `create_pod` builds
  a ONE-GLOBAL-cheapest-first ladder of (GPU, cloud) pairs.
- A **VRAM floor** is computed from the models PASSED TO create_pod (the global
  `PodState.queued_models` at launch time):
  - `_model_vram_gb(m)` = real `size_mb`/1024 when known, else conservative
    per-type fallback (13 GB diffusion/checkpoint, 5 GB text encoder, 1 GB vae).
  - `CONCURRENT_TYPES = diffusion_models, checkpoints, text_encoders, vae` —
    these are summed; LoRAs/upscale/controlnet/embeddings are EXCLUDED (they
    swap in/out one at a time).
  - `min_vram = concurrent + 2.0 (headroom)` plus a **resolution-aware bump**:
    latent-pixel ratio of the base model's max resolution vs 1024x1024, capped
    at +25 GB (Krea-2 @ 2048x1152 = 2.25x -> +25 GB).
- Ladder keeps only options with `vram_gb >= min_vram`, cheapest first.

### 2.2 Does the queue "select a larger GPU because more images are queued"?

**NO — not by image count, but YES by the wrong proxy.** The floor sums the
CONCURRENT-LOAD VRAM of EVERY model in the GLOBAL queue at launch. When the AI
queues 3 images with 3 DIFFERENT diffusion models (multi-image plan, per-image
independence mandate), the global queue holds all 3 diffusion models + text
encoder + vae at launch time. The floor sums ALL of them:

- Seen LIVE 2026-09-21 11:47 (3-image request, `ag_2ff32ddf6142`):
  `need >= 47 GB` then "Resolution-aware VRAM bump: ... +25 GB (floor now 72 GB)".
  The ladder was forced to 96 GB+ machines (MI300X/MI350X/H200/A100) even though
  each job generates ONE image at a time and only ONE diffusion model is loaded
  into VRAM at any moment.
- The queue worker (`generation_queue.py`) runs jobs SEQUENTIALLY on one pod and
  each job builds a workflow from ONLY its own model set — so the real
  concurrent VRAM demand is the **largest single job's set**, not the sum of
  every queued model.

The user's question contains the right instinct: the current floor is a
**SUM-ALL at launch over a queue that runs jobs one at a time**, which
over-sizes the GPU (and raises cost) exactly in the multi-image scenario the
queue was built for.

## 3. The "clear the pod between images" idea — assessment

### 3.1 Would it work?

Partly, yes — but it's the WRONG lever for the GPU-selection problem, and it has
a real cost. Details:

- **GPU selection happens ONCE at pod creation**, from the models queued at
  that moment. Clearing the pod later does NOT shrink an already-deployed GPU.
- Clearing models on the pod frees **DISK** (container disk on the pod), which
  matters only when the pod's disk runs out (disk is auto-sized at launch from
  the queued models, so it already fits the launch set; ADDING jobs with NEW
  models after launch can exceed it — live downloads fill the remaining disk).
- Clearing does NOT free the VRAM the GPU was sized for — VRAM is used by the
  ACTIVE job's loaded diffusion/text/vae then freed when the next job's models
  load (ComfyUI swaps in the new job's models). The deployment size is already
  dictated by the biggest single model set, NOT by how many files sit on disk.
- Deleting downloaded images on the pod saves a few MB of disk (images are small
  vs multi-GB models); they are already saved locally — harmless but trivial.

### 3.2 Blind spots of "clear the pod" as the cost fix

1. **Re-download cost:** deleting a model that a LATER job (or a retry) needs
   forces a re-download from Civitai/HF at full speed cost. The queue PREFETCH
   exists precisely to avoid re-downloads between jobs.
2. **Model-availability risk:** a re-download can fail (dead URL, CDN throttle —
   see session 81 URL-repair machinery). Deleting a healthy local copy trades a
   guarantee for a risk.
3. **ComfyUI file-scan lag:** ComfyUI's folder scan lags the file write; the
   queue's `_ensure_models` waits up to 300 s for a file to appear. Deleting +
   re-downloading re-introduces that latency between EVERY job.
4. **The GPU size problem is not solved by clearing:** the floor is computed from
   the launch-time queue BEFORE any clearing can happen.
5. **Deleting is destructive without a safe-keep rule:** must NEVER delete a model
   another queued job references (the queue worker can compute the union of all
   pending jobs' models and keep those).

### 3.3 The RIGHT fix (cheap pod, many images)

**Per-job VRAM floor** — size the GPU for the LARGEST SINGLE queued job's
concurrent load, not the sum of all queued models:

- In `create_pod` (or the caller), when the generation queue has pending jobs,
  compute `min_vram` from the MAX over jobs of (job's concurrent types + 2.0 +
  job's resolution bump), instead of the global-queue sum.
- Fall back to the current global-queue logic when there are no queued jobs
  (manual single launches / bare add_model queues) — unchanged behavior.
- Because the AI's multi-image plan queues ALL models BEFORE launch_pod, the
  callers must know which models belong to which job. The queue worker already
  has per-job model sets; the agent's plan has `enqueue_generation` steps. The
  agent ALSO runs `add_model` steps before launch — so the floor must be derived
  from the PLANNED JOBS, not merely from what is queued at launch.

### 3.4 Where the "clear/reclaim" idea still helps (as an ENHANCEMENT)

Even after the per-job floor fix, long queues with MANY different models can hit
the pod DISK limit (live downloads of later jobs' models onto a disk sized for
the launch set). A **pod disk reclaim** feature is the legitimate version of the
user's idea:

- After a job finishes (image saved locally), the queue worker can SAFELY delete
  model files on the pod that:
  - are NOT referenced by any still-pending job's model set, AND
  - are NOT needed by the currently-generating job's workflow.
- This keeps a LONG mixed-model queue fitting in a small pod disk, without
  re-download risk (anything a future job needs is kept / prefetched).
- Guard: never delete during generation; only between jobs; log reclaimed MB.
- This is a QoL/cost-saver for disk, SEPARATE from the GPU floor fix.

### 3.5 QoL upgrades to include

- Show the per-job VRAM estimate + the selected GPU's VRAM in the queue panel
  (glassmorphic, matches style.css tokens) so the user SEES why that GPU was
  picked and that a 24 GB card suffices for a 3-image queue.
- Log the per-job floor vs the old global-queue floor explicitly
  (`[PodManager] Per-job VRAM floor: job <id> needs X GB (largest of N queued
  jobs) — old global-queue floor would have been Y GB`).
- Add a "Reclaim pod disk" toggle (default ON) in the queue panel / Pod Control.

## 4. AI plan-format fix (the 12:57 failure)

### 4.1 What the log shows (verified)

- 2026-09-21 12:57 `[Assistant] AI REPLY` — the model output a **YAML-style
  ```app-actions block** with `actions: - action: generate_images` and nested
  `images:` lists — an INVENTED schema that does not exist in
  `ACTION_INSTRUCTIONS`. The parser (`_ACTIONS_RE` = ```` ```app-actions\s*(\{.*\})[^}]*$ ````) only
  accepts a JSON OBJECT; a YAML block yields 0 actions, 0 plan steps, and the
  reply was effectively unusable.
- The AI's own "thinking" (logged 11:47 `ag_2ff32ddf6142`) shows it is
  CONFUSED by the prompt: *"the system says 'If you propose any changes, the
  app-actions block MUST be in this reply'. For autonomous mode, 'app-plan' is
  the block format. Both app-actions and app-plan are mentioned."* — the
  contradiction is REAL and lives in TWO places:
  - [`backend/assistant.py`](../backend/assistant.py) lines 1978 + 2185:
    `[Reminder] If you propose any changes, the ```app-actions block MUST be in
    THIS reply.` — this is the NON-STREAM and STREAM chat paths, appended to
    EVERY user turn, and it directly contradicts every PLAN instruction that
    demands an ```app-plan``` block.
  - [`backend/assistant_knowledge.md`](../backend/assistant_knowledge.md) lines
    904-906 + 992-994 still describe the old app-actions approval model
    ("made via an app-actions block ... AUTONOMOUSLY") and mix app-actions /
    app-plan wording.
- The JSON-escaping rule (session 80) is in place but does not help when the
  model emits YAML instead of JSON.

### 4.2 Fixes

1. **Eliminate the contradiction** — both chat-path reminders (assistant.py
   1978, 2185) change to:
   `[Reminder] If your reply proposes a PLAN, the ```app-plan block MUST be in
   THIS reply and MUST be the LAST thing you output (nothing after it). Prose
   for the user comes BEFORE the block.`
2. **One authoritative PLAN FORMAT spec** — add a single "PLAN FORMAT (HARD
   RULE)" block to the system prompt + knowledge file that states, in order:
   - A plan is ONE JSON object: ```` ```app-plan\n{"plan": [ {step, action, note}, ... ]}\n``` ````
   - No YAML. No `app-actions` blocks for plans. No invented action types —
     every `action.type` MUST be one of the listed action types
     (set_prompt / set_negative_prompt / add_model / build_workflow /
     launch_pod / enqueue_generation / terminate_pod / use_recipe / etc.).
   - The block MUST be the absolute LAST content of the reply — the app cuts
     off (and the parser fails on) anything after it.
   - Multi-image plans: N `enqueue_generation` steps, one per image.
   - JSON-escaping rule (no literal `"` inside string values) repeated here.
3. **Knowledge + guidelines sync** — rewrite the app-actions references in
   [`backend/assistant_knowledge.md`](../backend/assistant_knowledge.md) so the
   file never mentions an app-actions path for plans (plans = app-plan only),
   and add the "plan is LAST" rule. (assistant_guidelines.md has no plan-format
   text to fix — verified.)
4. **Self-correct prompt** (agent_loop.py `_call_model` assemble message) — the
   "Return ONLY the app-plan block" text stays; it already matches.

### 4.3 Also: the 5-min budget vs pod-boot overlap

Not part of this task, but the 12:57 run's problem was preceded by 11:47's 72 GB
GPU chase. Fixing the per-job floor (section 3.3) ALSO cuts multi-image plan
cost + boot time (a 24 GB card boots the same models in the same wall-time but
at ~1/2 the hourly rate or less).

### 4.4 Per-image decision clarification (user mandate 2026-09-21)

The user clarified the PER-IMAGE INDEPENDENCE rule (session 81): the point is NOT
to force different models per image, and NOT to force the same ones. Each
image's models + settings must be DECIDED INDIVIDUALLY on that image's own
merits. Rewrite the block at [`backend/assistant.py`](../backend/assistant.py)
lines 757-765 from "PER-IMAGE INDEPENDENCE (HARD RULE)" to PER-IMAGE DECISION
wording:

- Each queued image's models AND settings (prompt, negative prompt, steps, cfg,
  sampler, scheduler, resolution, seed, lora strength) are chosen INDIVIDUALLY
  for that image — evaluate each prompt separately and pick the combination that
  best fits THAT image.
- Do NOT assume a combination used for one image automatically applies to
  another (no blind copy-paste across images), and do NOT force images to
  differ. Two images may end up with the SAME models and settings (genuinely the
  best fit for both) or DIFFERENT ones — both are fine. The rule is that the
  choice is made per image, never that the choices must differ.
- Sync into [`backend/assistant_knowledge.md`](../backend/assistant_knowledge.md)
  if it carries any "must differ" language (its multi-image section says "each
  with its own models + params" — already correct, keep).
- The HANDOFF 3AL verification wording ("possibly different models ... never one
  shared combination") is consistent — keep.

Files: `backend/assistant.py` (lines 757-765), `backend/assistant_knowledge.md`
(multi-image sections, only if "must differ" wording exists).

## 5. Files touched (checklist)

Backend:
- `backend/runpod_manager.py` — per-job VRAM floor when the generation queue has
  jobs (new helper `_per_job_vram_floor(jobs)` + pass the job list / planned
  jobs into create_pod or compute before), keep global-queue fallback.
- `backend/generation_queue.py` — pod disk reclaim step between jobs (safe
  delete rules, logging, broadcast), expose per-job VRAM estimate in
  `to_dict()` / list_jobs.
- `backend/agent_loop.py` — pass the plan's `enqueue_generation` job model sets
  into launch_pod's floor computation (the agent queues models BEFORE launch), so
  the floor uses the planned jobs; `_execute_launch_pod` gathers job sets.
- `backend/main.py` — wire per-job floor into `pod_start` (compute from
  `/api/queue` jobs when present); add a `reclaim_pod_disk` knob if needed.
- `backend/assistant.py` — fix the 2 reminders (1978, 2185), add the PLAN
  FORMAT (HARD RULE) block.
- `backend/assistant_knowledge.md` — plan-format + plan-is-last rules; remove
  stale app-actions-for-plans wording.

Frontend:
- `frontend/app.js` — queue panel per-job VRAM + "GPU sized for the largest
  single job" note; reclaim toggle (if added).
- `frontend/style.css` — only if new UI tokens are needed (match glass tokens).

Docs:
- `plans/plan.md` (architecture decision),
- this file, `HANDOFF.md` (completion + pending verification).

## 6. Verification (user runs in the app — rules §8)

- Step -> Ask the AI: "Create 3 images, each with a different diffusion model
  and its own settings." Before approving, read the log line
  `[PodManager] ... floor ...`.
- Expected -> The log shows a per-job floor for the LARGEST single job
  (e.g. ~22-24 GB for one Krea-2 set at 2K), NOT a sum-all floor (72 GB); the
  ladder lists 24 GB cards; the pod deploys a 24 GB-class GPU (~$0.22-0.69/hr).
- Failure -> The floor still reads 72 GB / the ladder still needs 96 GB+
  (stale exe or the job-set plumbing did not reach create_pod).

- Step -> Queue 3 jobs with the SAME small model set (e.g. one Krea-2 set) and
  a 4th job with a DIFFERENT model set; start the pod; after each job completes,
  check the queue panel + log for `[GenQueue] Reclaimed ... MB`.
- Expected -> The pod keeps the SAME GPU the whole time; models shared by still-
  pending jobs are NOT deleted; only unreferenced models (and finished images)
  are deleted between jobs; no re-download of still-needed models; the queue
  drains with no `value_not_in_list`.
- Failure -> A still-pending job's model is deleted (log shows a bad reclaim
  decision) or the queue stalls waiting on a re-download that never finishes.

- Step -> Send a generation prompt that would make the AI verbose (long prompt,
  quoted words). Open the AI panel.
- Expected -> The reply text (prompt/explanation) appears first, then the
  `app-plan` JSON block, and the plan card / agent run starts — no "could not
  be decoded" error, no YAML.
- Failure -> "The AI's plan could not be read", an `app-actions` YAML block, or
  text after the plan block.

- Step -> Ask a NON-generation question (e.g. "what GPUs are available?").
- Expected -> Normal text answer, NO plan block, no error.
- Failure -> The reminder still forces an app-plan on non-generation turns.

## 7. Build & commit checklist (rules §1, §4)

- All code + knowledge + doc edits FIRST.
- `scripts\build_exe.bat` ONCE at the end.
- `git add -A && git commit && git push origin main`.
- Completion summary states the exe rebuild result.
- HANDOFF.md updated (completed + pending verification).
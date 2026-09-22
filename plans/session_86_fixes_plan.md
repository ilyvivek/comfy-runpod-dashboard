# Session 86 — Workflow storage, LoRA caps, stall popup reopen, queue prefetch, plan-decode + ComfyUI boot fixes

Written 2026-09-21 (Architect). All findings below are VERIFIED from `dist/dashboard.log`,
`scripts/test/results/last-run.txt`, the archived pod logs in `dist/pod_logs/`, and source.

---

## 1. What the app does with stored workflows (user question 1)

**Facts (verified in source):**
- Workflows live in `recipe_library.json` under `workflows` (deduped by graph content hash).
- **Recipe-extracted workflows ARE used again**: every recipe references a `workflow_id`, and
  `use_recipe` runs that stored graph. Deleting them would break "Use" on a recipe.
- **AI-composed workflows are NEVER executed again**: the AI is instructed to ALWAYS build a
  fresh workflow from the queued models (`build_workflow_from_models`); `set_workflow` is
  FORBIDDEN. The `build_workflow` agent action saves the graph to the library
  (`save_ai_workflow`) purely as "study material" — the library now has **55 workflows**.
- Every chat turn, the snapshot sends the AI a **"LIBRARY WORKFLOWS (study these...)"** list
  (up to 10, with context) — this is the token cost the user is worried about.

**Recommendation (user's instinct is right):**
- **Stop sending the LIBRARY WORKFLOWS list to the AI** in `_build_state_snapshot`
  (`backend/assistant.py` ~line 1495). The AI builds fresh workflows anyway; the recipes
  already carry the context. This removes confusion and saves tokens on every turn.
- **Keep storing recipe-referenced workflows** (needed for `use_recipe`).
- **Stop auto-saving AI-composed workflows** (or prune them): the `build_workflow` /
  `save_workflow` agent actions call `save_ai_workflow`. Change `build_workflow` to build the
  graph WITHOUT persisting it (the graph is already the active generation source via
  `_server_workflow_id`). Keep the `save_workflow` action for explicit user requests.
  Optionally add a prune step that deletes AI-composed workflows older than N days.

## 2. LoRA / model cap (user question 2)

**Facts (verified in source):**
- **There is NO cap on how many models/LoRAs can be used** for one image. The workflow
  builder (`build_workflow_from_models`) and LoRA chain (`insert_lora_chain`) accept any
  number. The AI can queue as many as it wants.
- The only caps are **display caps in the AI snapshot** (`backend/assistant.py`):
  checkpoints/diffusion/text encoders `[:10]`, VAEs `[:5]`, settings `[:6]`, recipes `[:12]`.
  LoRAs are already uncapped (fix 2026-09-21). With the current library (6 checkpoints,
  6 diffusion, 2 text, 22 LoRAs, 1 VAE) the 10-caps don't even truncate — only settings (6)
  and recipes (12) truncate.

**Recommendation:**
- Add an explicit line to the snapshot: "There is NO limit on how many models/LoRAs you may
  queue for one image — the lists above are truncated for brevity only."
- Remove the `[:6]` settings cap (or keep it with the note). Keep the recipe cap (12) with
  the existing "... and N more" line.

## 3. Stall popup reopen (user question 3)

**Facts (verified in source):**
- `showStallPopup` (`frontend/app.js` line 505) shows **once per model per session**
  (`shownStallModels` set). After the user acts (Terminate / Replace / Override / Upload),
  `hideStallPopup()` hides the overlay and there is **no way to reopen it** — even though
  `currentStallModel` still holds the model.

**Fix:**
- Add a **"⚠ Stall actions"** button to the Live Progress card (`frontend/index.html` ~line
  195, next to the boot-stall banner) that calls a new `reopenStallPopup()` in `app.js`
  (re-shows the overlay for `currentStallModel`; disabled/hidden when no model is set).
- Wire the listener in the startup block (~line 3425).

## 4. Queue model download (user question 4)

**Facts (verified in source):**
- The queue worker (`backend/generation_queue.py`) prefetches **only the NEXT job's** models
  (`_peek_next_pending_after` → `_prefetch_models`). Jobs 3+ do NOT download until they
  become the "next" job. The user is right — this wastes the download time.

**Fix:**
- Change `_prefetch_models` to prefetch **ALL pending jobs'** missing models (dedupe by
  filename), not just the next one.
- Trigger a prefetch pass: (a) when a job is added while the pod is running (`add_job`),
  (b) when the pod becomes ComfyUI-ready (in `_process_job` step 2, after the ready wait),
  and (c) keep the existing per-job prefetch.
- Keep it fire-and-forget and non-fatal (a failed prefetch is retried by the job's own
  `_ensure_models`).

## 5. "The AI's plan could not be decoded" — fix once and for all (user question 5a)

**Facts (verified in log):**
- **11:23 case** (session-80 territory): invalid JSON (`Expecting property name enclosed in
  double quotes: line 7 column 3`) — the `json_repair` fallback should handle this; verify it
  is bundled in the exe.
- **18:36 case (the one the user hit)**: the AI emitted **53,158 reasoning chars** and a
  215-char prose reply with an **EMPTY app-plan block** (`{"plan": []}`). The log shows
  "Reply proposes an agent PLAN with 0 step(s)" then the frontend error card. The
  prose-without-plan guard (`backend/assistant.py` line 2489) SHOULD have re-prompted
  (`not plan` is True for `[]`, `_looks_like_generation_request` matches "Create an image")
  but the log shows the AI BEHAVIOR block was logged on attempt 1 — the guard did NOT fire.
  **This needs a small investigation in Code mode** (add a log line showing the guard's
  inputs) — the likely culprit is the guard being skipped by an earlier `continue` or the
  `message` value.
- **17:44 harness run**: the AI reply truncated to 42 chars after 28k reasoning chars — no
  plan at all.
- **18:45 SUCCESS**: only **2,112 reasoning chars**, a clean 10-step plan, real URLs.

**Root cause:** `deepseek/deepseek-v4-flash-0731` is a reasoning model that emits 28k-53k
hidden thinking chars per turn; when it thinks that long it truncates its reply or forgets
the plan block. The successful run had short reasoning.

**Fixes:**
1. **Harden the plan-decode path** (`backend/assistant.py`): treat an EMPTY plan block
   (`{"plan": []}`) exactly like "no plan" and re-prompt; add a log line with the guard's
   inputs (`plan`, `actions`, `_retried_prose`, `_looks_like_generation_request(message)`)
   so a future miss is diagnosable from the log alone.
2. **Better error message** (`frontend/app.js` line 5078): distinguish "the AI wrote a plan
   but it was invalid JSON" from "the AI did not include a plan" — the latter should say
   "The AI didn't include a plan in its reply — ask it to try again" instead of the
   JSON-specific "could not be decoded" card.
3. **Reduce reasoning/truncation risk** (`backend/assistant.py` `_reasoning_effort_payload`):
   cap the reasoning effort for plan generation (e.g. `reasoning: {"effort": "low"}` or
   `max_tokens` on the reply), and/or evaluate a non-reasoning model as the default
   (`OPENROUTER_MODEL`). The 18:45 run proves short reasoning → clean plan.

## 6. "Unable to run ComfyUI after downloading all the models" (user question 5b)

**Facts (verified in `dist/pod_logs/kd6zefonu1rgje/20260921_182521/` + dashboard.log):**
- Pod `kd6zefonu1rgje` (18:25-18:39): the bootstrap launched 6 downloads; 5 completed fast,
  but the **24 GiB `krea2Raw_v10_2951485.safetensors`** crawled at 20-30 MiB/s.
- The dashboard's boot progress **MISREAD the download as "100%"** at 18:35:29
  (`31065.6/31065.6 MB (100%) at 2.0 MB/s stalled=True`) while the pod's own aria2c log shows
  the file at **86%** at 18:36:32. The app then moved to "Waiting for ComfyUI" while the pod
  was still downloading.
- The 900 s boot deadline expired before ComfyUI could start → "ComfyUI did not become ready
  in time — job cancelled". The pod-side reporter also started returning 404 (it died or the
  pod was unhealthy).

**Fixes:**
1. **Fix the progress reporter's size parsing** (`backend/pod_status_helper.py` `cmd_watch`):
   the `total_mb` came from `_content_length_mb(url)` (the HEAD size) but the aria2c summary
   showed a different total; when the parsed aria2c total differs, prefer the aria2c total
   and never report 100% while the destination file is still growing / the `.aria2` control
   file exists. Log both totals on mismatch.
2. **Never move to "Waiting for ComfyUI" while downloads are active**: in
   `runpod_manager.wait_until_comfy_ready`, if the reporter still shows active downloads
   (or the `.aria2` file exists), keep the "Downloading models" stage and **extend the
   deadline** (the session-51 extension only fired when the reporter showed a LARGER total —
   the misread showed a wrong 100%, so it never extended).
3. **Queue worker boot cap** (`backend/generation_queue.py` line 306): `wait_until_comfy_ready(timeout=900.0)`
   hard-caps the wait at 900 s even when the dynamic budget is larger. Use the dynamic budget
   (or a larger cap, e.g. 1800 s) so a big/slow model set is not killed mid-download.

## 7. Build, commit, push, handoff

- Make ALL code + knowledge edits first, then run `scripts\build_exe.bat` ONCE.
- Verify the build gate (`scripts\verify_built_exe.py`), commit + push, update HANDOFF.md
  (Section 2 current state, Section 3 pending verification, Section 4 new facts).
- Hand the user short bullet test steps per AGENTS.md §8.

## Files touched (planned)

- `backend/assistant.py` — snapshot: drop LIBRARY WORKFLOWS list, add no-limit note, remove
  settings cap; plan-decode: empty-plan re-prompt + guard logging; reasoning-effort cap.
- `frontend/app.js` — stall popup reopen button handler; clearer plan-missing error card.
- `frontend/index.html` — "⚠ Stall actions" button in the Live Progress card.
- `backend/generation_queue.py` — prefetch ALL pending jobs; trigger on add + pod-ready;
  dynamic boot budget.
- `backend/pod_status_helper.py` — fix total-size parsing / 100% misread.
- `backend/runpod_manager.py` — extend deadline while downloads active.
- `backend/agent_loop.py` — `build_workflow` no longer persists the graph (optional).
- `backend/assistant_knowledge.md` — sync new facts (no workflow list, no model limit,
  prefetch-all, boot-deadline behavior).
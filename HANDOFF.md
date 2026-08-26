# HANDOFF — Comfy RunPod Dashboard

Written 2026-08-25 (eleventh handoff). Next chat: read `AGENTS.md` (auto-loaded)
plus this file, then continue with the pending work in Section 3.

## 1. Project summary

Native Windows desktop app (pywebview + FastAPI backend on port 8777) that
rents ephemeral RunPod GPU pods, runs ComfyUI on them, generates images, and
saves outputs locally. Core guarantee: $0.00 idle cost. Full rules in
`AGENTS.md` — do not duplicate them here.

## 2. Current state

- Latest commit: pushed (see git log). Exe in `dist/` REBUILT from it.
- **AI-panel fixes (2026-08-25, second round):** `.assistant-messages` was
  missing `min-height: 0`, so once a conversation outgrew the panel the box
  expanded past it and scrolling died entirely (messages appeared fused).
  Fixed; auto-scroll now only follows the stream while the user is already
  near the bottom. Malformed edit_knowledge/edit_guidelines proposals
  (missing find/replace — seen live from a model JSON-retry) now render a
  clear "skipped" card instead of "undefined" diffs. The AI panel now opens
  at MAXIMUM width (900 px) by default, double-click reset updated to match,
  and the closed-panel offset scales with width (`calc(var(--ai-width) * -1 - 40px)`)
  so no sliver stays on-screen.
- This session implemented the **preference guidelines system** (replaces the
  old calibration memory; all Python compiles, episode lifecycle smoke-tested,
  app.js passes `node --check`):
  - **`backend/assistant_guidelines.md`** (NEW): seed template headed by
    binding META-GUIDELINES + 10 sections (Model selection … Experimentation
    strategy), each with Guidelines + `Open questions:` blocks. Bundled via
    `--add-data`; live copy seeded next to the exe on first run.
  - **AI blindfolded to raw data:** `_build_state_snapshot()` no longer feeds
    ratings/notes/averages/correlations/past-generation recipes. The ONLY raw
    material is UNPROCESSED EPISODES (`get_unprocessed_episodes()` in
    `model_tracking.py`, capped at 8, newest-first selection).
  - **Episode lifecycle (CONSENT MODEL, tightened after user review):** NO
    automatic episode feed exists anymore. Submitting feedback is the ONLY
    trigger: the frontend fetches `GET /api/tracking/episode/{filename}`
    (`get_episode()` in model_tracking.py) once and attaches that ONE episode
    to the next chat message. Re-rating preserves `previous_feedback` so the
    AI sees the direction of change; approving an `edit_guidelines` action
    that names episodes marks them consumed (`mark_episodes_distilled`).
    Default chats = guidelines file + pod/UI/log state ONLY.
  - **`edit_guidelines` action** replaces `edit_calibration`
    (`POST /api/assistant/guidelines/apply`, optional `episodes` list).
    Calibration code removed from assistant.py; endpoint replaced in main.py.
  - **Experimentation:** 🧪 Experiment button in the assistant panel (manual
    batch plan via app-plan) + semi-auto single-test suggestions written into
    the system prompt.
  - **`request_raw_access` action:** AI asks permission; approval attaches a
    bounded one-off raw digest (last 20 tracked generations) as the next chat
    message. Refinement ideas in `plans/future_ideas.md`.
  - Docs synced: `assistant_knowledge.md`, `AGENTS.md` §18.
- Old `backend/assistant_calibration.md` is RETIRED (file still exists but is
  no longer read by any code).

## 3. Pending work — the next chat does THIS FIRST

### A. CRITICAL — finish the live end-to-end verification (in progress)

The independent E2E test (`scripts/e2e_test.py`) has NEVER completed a full
generation yet. Cost so far ~$0.42 from test pods; terminate orphan pods with
`.\venv\Scripts\python.exe scripts\kill_pods.py` before/after testing.

**ROOT-CAUSE HORIZON (confirmed via live pod, 2026-08-26):**
- ComfyUI comes up in ~50 s and the RealVisXL checkpoint downloads fine
  (pod's `/ls?dir=checkpoints` showed the file ON DISK, 6616.6 MB, status
  "done"), BUT the app's model probe `/object_info/checkpoints` returned an
  EMPTY dict — so the readiness gate (and my abort) saw "0 checkpoints".
- **Fix applied but NOT yet verified live:** `_probe_models_ready()` in
  `backend/runpod_manager.py` now first queries the canonical
  `CheckpointLoaderSimple` node's ckpt_name options and falls back to the
  legacy route. Re-run `scripts\e2e_test.py` — it should now pass stage 4.
- The earlier ComfyUI-version theory was disproven (STILL 0 on the pinned
  old commit) — so the probe fix is the real fix. Pin `5f0c4e18cb7e` in the
  bootstrap stays (determinism is still good).

**Next steps:**
1. Run `.\venv\Scripts\python.exe scripts\e2e_test.py` → expect: pod →
   ComfyUI READY ~50 s → "Checkpoint visible" → submit workflow → progress
   steps → OUTPUT verified on disk → pod terminated.
2. If stage 4 still shows 0: check what `GET /object_info/CheckpointLoaderSimple`
   actually returns on the pod (the abort dumps pod logs incl. `/ls`); the
   node-options parser in `_probe_models_ready` may need adjusting.
3. Once green: rebuild exe (`scripts\build_exe.bat`), commit, push, and tell
   the user the FIRST fully-verified generation succeeded.

### B. Permanent protections already implemented (verify they behave)
- **Zero-checkpoint ABORT** (user mandate): if ComfyUI is up but sees none of
  the queued models (after a 25 s re-probe), the app logs, dumps pod status,
  and AUTO-TERMINATES the pod instead of waiting/burning money.
- **5-minute hard cap** on `wait_until_comfy_ready` (any boot).
- **Full pod log capture (PERMANENT):** bootstrap is now
  `exec > >(tee /tmp/bootstrap.log) 2>&1`; ComfyUI runs
  `... | tee /tmp/comfyui.log`. The status reporter now serves `/bootstraplog`,
  `/comfylog`, and `/ls?dir=<type>` (disk ground truth). This replaced the
  blind "502 forever" as the diagnosis mechanism — written to the real app,
  not just tests.
- **Boot heartbeat:** 1/minute log line during the readiness wait so a long
  boot is never a silent black hole.
- Test still needs: `node --check frontend\app.js` + `py_compile` (all edited).

### C. Guidelines system — still in need of a REAL run (user's priority list)
1. First exe launch seeds `assistant_guidelines.md` next to the exe.
2. Rate an image → one `[FEEDBACK EPISODE]` message → AI proposes
   `edit_guidelines` red/green diff; approve → episode consumed.
3. Re-rating shows "PREVIOUS feedback … user CHANGED their mind".
4. Chat feedback ("that one's too dark") → guideline-edit proposal same reply.
5. 🧪 Experiment button → short test plan targeting Open questions.
6. `request_raw_access` → one-off raw digest only on approval.
7. Old-image feedback rebuilds the episode from PNG metadata.

### D. Frontend items (all built, unverified by user)
- Thinking-pane **lock algorithm** (locked by default → scroll-up unlocks →
  bottom re-locks) + `overscroll-behavior: contain` on
  `.assistant-thinking-body` — the wheel-chaining that fought the lock.
- AI panel opens at max width (900px); Session cost TZ bug fixed
  (`running_since` parsed as UTC); "(attempt 1/3)" removed;
  `add_model` and bootstrap REFUSE non-http placeholders;
  model-pick pause now waits for a NEW pick (baseline count).
- **AI workflow control:** not built — user asked for it (GIVE THE AI control
  over workflows for compatibility). The transcript loops partly came from the
  model being confused about WORKFLOW-vs-MODEL (SD1.5 vs SDXL). Recorded idea:
  let the AI propose `set_workflow` (sd15 vs sdxl) automatically from the
  picked model's base, and consider an `edit_workflow` power-up later.

### E. Carried-over watch items
- Paid deepseek model emits rambling reasoning/invalid JSON sometimes — if it
  recurs, revisit JSON repair or recommend a stronger model in ⚙.
- `dist/dashboard.log` rotation at next confirmed-good milestone.
- Resolution control, video gen, custom workflow import: future work.

## 4. Verified facts to keep (do not re-diagnose)

- RunPod deploy MUST use REST (`https://rest.runpod.io/v1/pods`); GraphQL
  mutation broken (bogus SUPPLY_CONSTRAINT). Details in AGENTS.md 18.
- Presigned Civitai/R2 URLs: NO Authorization header (see AGENTS.md 18).
- Port 8189/http MUST stay in BOTH template ports AND pod deploy body.
- aria2c needs `--file-allocation=none` and `--summary-interval=2`.
- ComfyUI /object_info lags freshly-written files — probes must retry.
- GPU ladder verified live walking DOWN on rejection ($0.19 → $0.13).
- Every fresh pod restarts ComfyUI output numbering at _00001_.
- HuggingFace search needs `full=true`.
- Pod race lesson: any guard must be set BEFORE the first await.
- RunPod exposes NO console logs via API — port-8189 reporter only.
- The `.safetensors` in R2 URLs is R2's internal name; bootstrap `-o` overrides.
- **WebView2 blocks `navigator.clipboard`** — use the pywebview ClipboardApi.
- **Feedback lives in BOTH `model_tracking.json` AND the PNG's `feedback`
  tEXt chunk** so image+recipe+feedback stay together.
- **`model_tracking._basename` must stay module-level** — the episode
  functions and record_feedback share it (a nested-only def caused a real
  NameError, caught by the episode smoke test).

## 5. Transfer sentence (for the user)

Read HANDOFF.md and AGENTS.md in the project root, then continue with the
pending modifications in HANDOFF.md section 3.

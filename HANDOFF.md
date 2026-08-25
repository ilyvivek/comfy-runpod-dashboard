# HANDOFF — Comfy RunPod Dashboard

Written 2026-08-25 (sixth handoff) at user request ("new chat"). Next chat:
read `AGENTS.md` (auto-loaded) plus this file, then VERIFY the pending tests
in Section 3 FIRST — the user explicitly wants the new features tested before
anything else is built.

## 1. Project summary

Native Windows desktop app (pywebview + FastAPI backend on port 8777) that
rents ephemeral RunPod GPU pods, runs ComfyUI on them, generates images, and
saves outputs locally. Core guarantee: $0.00 idle cost. Full rules in
`AGENTS.md` — do not duplicate them here.

## 2. Current state

- Latest commit: `52d86e6` (pushed). Exe in `dist/` REBUILT from it.
- This session shipped a LOT (all pushed, most NOT yet user-verified):
  - **Live boot progress**: pod bootstrap embeds `backend/pod_status_helper.py`
    (bundled via --add-data), starts a status server on pod port **8189**
    BEFORE anything else; per-file download progress (bytes/total/speed/ETA
    measured from file growth via --file-allocation=none); backend polls
    `https://{pod_id}-8189.proxy.runpod.net/progress.json` during readiness
    wait and broadcasts `boot_progress` over the websocket; frontend fills the
    main progress bar. Stall policy: >90 s active with zero growth → warn
    banner + Terminate button; 5 min zero growth → AUTO-TERMINATE pod.
    Warm-up grace added because a healthy download showed a false "stalled"
    during its first ~60 s (DNS/connect phase).
  - **Calibration memory**: `assistant_calibration.md` seeded NEXT TO THE EXE
    (code-seeded, NOT bundled), injected into EVERY assistant system prompt as
    BINDING guidance before the knowledge file. New action `edit_calibration`
    (verbatim find/replace like edit_knowledge) applied via
    `POST /api/assistant/calibration/apply`. Snapshot includes
    `feedback_notes` (written notes + ratings) as evidence. AI-proposed only —
    every rule change needs user approval (user's explicit choice).
  - **Civitai auth fix (CRITICAL)**: pre-resolved Civitai URLs are PRESIGNED
    Cloudflare R2 addresses — they must be downloaded with NO Authorization
    header (our Bearer header broke S3 signature validation and silently
    failed every Civitai download). Bearer header attached ONLY when the URL
    is still civitai.com. Verified live: downloads then succeeded.
  - **Post-launch model downloads (NEW, NEVER TESTED LIVE)**:
    `POST /api/models/download` → RunPodManager.download_models_live() →
    pod helper `/download?type=&name=&url=` runs aria2c in background on the
    RUNNING pod. Frontend `triggerLiveDownload()` fires when a model is added
    while a pod is active. This makes model selection NOT a launch prereq.
    THE /download ROUTE HAS NEVER BEEN EXERCISED AGAINST A REAL POD — test it.
  - **Retry-aware probes**: `ComfyClient.list_checkpoints()/list_loras()`
    retry up to 60 s (10 s interval) because ComfyUI's /object_info folder
    scan lags a just-finished download (live log: 4.2 GB file at "0
    checkpoints" while complete on disk). Plus queued-filename fallback in
    main.py generate(): if probe still returns 0 but a checkpoint was queued,
    use ITS filename instead of the workflow default.
  - **Prompt-first agent flow**: plan order = set_prompt →
    set_negative_prompt → browse_models → add_model → set_gpu → launch_pod →
    generate. HARD RULE: never invent a prompt without the user describing
    what they want (a vague "generate an image" must trigger a clarifying
    question; may offer to base it on past rated generations).
  - **Prerequisite gates (per-step, direct prereq ONLY)**:
    - browse_models → requires a real user request (state.lastUserRequest).
    - launch_pod → requires GPU selected AND ≥1 model queued.
    - generate → requires non-empty prompt box AND ≥1 model queued.
    - everything else → no gate.
    Implemented in frontend `directPrereqs()`; documented to the agent as
    "PREREQUISITE GATES" in ACTION_INSTRUCTIONS.
  - **GPU handling**: NO default GPU (placeholder "— Select a GPU —",
    disabled); dropdown sorted cheapest-first (min of community/secure);
    NEW `set_gpu` action (exact GPU id from snapshot, which lists ids in
    parentheses); dropdown SYNCED to the ACTUAL running GPU and LOCKED while
    a pod is active (backend ladder often starts a cheaper GPU than the AI
    proposed — verified live: V100 $0.19 proposed → RTX 3070 $0.13 started).
  - **Model dedupe**: frontend skips duplicate model rows (same filename);
    bootstrap dedupes by (type, filename). Live log showed the same file
    downloaded twice at different sizes due to duplicate rows.
  - **Readiness guard**: `/api/generate` waits for comfy_ready (up to 15 min)
    before submitting — fixes live HTTP 404 on /prompt when the plan reached
    generate before ComfyUI accepted requests.
  - **Auto-recovery**: on generation_error the assistant panel automatically
    sends itself a diagnose-and-fix request (`window.__assistantError`).
  - **pod_ready websocket event wakes the plan executor instantly** (was a
    10 s poll gap).

## 3. Pending work — the next chat does THIS FIRST

### A. Verify the newest batch with a REAL pod run (user's explicit priority)
Test checklist (from this session's fixes — confirm each against logs):
1. GPU dropdown: placeholder selected on startup, cheapest-first order,
   syncs to actual running GPU + locks during session.
2. Duplicate models: adding the same model twice keeps one row
   (log: "Skipped duplicate model row").
3. Stall grace: big download shows NO false stall banner in first ~90 s;
   a REAL stall (>90 s active, zero growth) still warns, and 5 min still
   auto-terminates.
4. Prompt-first: vague "generate an image" → AI asks what you want, does NOT
   invent a prompt. After description → plan starts with set_prompt steps.
5. Prereq gates: approve a plan without GPU → stops at launch listing the
   missing items only; generate without prompt → blocked with prompt message.
6. POST-LAUNCH DOWNLOADS (never tested!): launch pod with few/no models →
   add a model while running → toast "Downloading … on the pod..." → check
   log for "Queued live download on pod" and that the file lands in
   /ComfyUI/models/<type>/ and ComfyUI sees it (generate works).
7. Generate-after-download: fresh download → immediate generate succeeds
   (probe retries + queued-filename fallback; log shows "using queued
   filename").
8. Auto-recovery: force a generation error → assistant panel auto-posts a
   diagnosis + fix plan.

### B. Carried-over watch items
- Assistant model (paid deepseek/deepseek-v4-flash-0731) STILL emitted an
  invalid-JSON plan once this session. If it recurs, revisit a paid fallback
  or stronger JSON repair.
- `dist/dashboard.log` rotation at next confirmed-good milestone.
- Resolution control (SDXL up to ~2048) OFFERED, not approved.
- Video generation: user said NOT yet. Custom workflow import / LoRA training:
  future work.

## 4. Verified facts to keep (do not re-diagnose)

- RunPod deploy MUST use REST (`https://rest.runpod.io/v1/pods`); GraphQL
  mutation broken (bogus SUPPLY_CONSTRAINT). Details in AGENTS.md 18.
- Presigned Civitai/R2 URLs: NO Authorization header (see AGENTS.md 18).
- Port 8189/http MUST stay in BOTH template ports AND pod deploy body.
- aria2c needs `--file-allocation=none` (progress = file growth) and
  `--summary-interval=2`; its console output is block-buffered when
  redirected — never rely on parsing it for progress.
- ComfyUI /object_info lags freshly-written files — probes must retry.
- GPU ladder verified live walking DOWN on rejection ($0.19 → $0.13).
- Every fresh pod restarts ComfyUI output numbering at _00001_.
- HuggingFace search needs `full=true`.
- Pod race lesson: any guard must be set BEFORE the first await.
- RunPod exposes NO console logs via API — the port-8189 reporter is the only
  window into pod setup.

## 5. Transfer sentence (for the user)

Read HANDOFF.md and AGENTS.md in the project root, then continue with the
pending modifications in HANDOFF.md section 3.

# HANDOFF — Comfy RunPod Dashboard

Updated 2026-08-25 (sixth revision) after implementing live boot progress +
calibration memory. Next chat: read `AGENTS.md` (auto-loaded) plus this file,
then continue from Section 3.

## 1. Project summary

Native Windows desktop app (pywebview + FastAPI backend on port 8777) that
rents ephemeral RunPod GPU pods, runs ComfyUI on them, generates images, and
saves outputs locally. Core guarantee: $0.00 idle cost. Full rules in
`AGENTS.md` — do not duplicate them here.

## 2. Current state (all verified working unless noted)

- Latest commit: `9ac342c` (pushed). Exe in `dist/` REBUILT from it.
- **Structured image feedback (IMPLEMENTED 2026-08-25, needs user verify):**
  - 12 rating criteria (1–10 sliders each) defined in
    `backend/model_tracking.py::FEEDBACK_CRITERIA`: realism, cinematic,
    breast_shape, posing, mood, facial_beauty, skin_texture,
    body_proportions, creativity, prompt_adherence, framing, angles.
    Shared via `GET /api/tracking/criteria`.
  - `POST /api/tracking/feedback` accepts `ratings` dict; averages stored in
    `get_summary().average_ratings` which the assistant snapshot includes.
  - Modal (`frontend/index.html` `#feedback-overlay`) auto-opens after every
    generation and from the gallery "★ Rate" button. Image pane is sized
    EXACTLY to the image's aspect ratio by JS in `openFeedbackModal`
    (onload handler); feedback panel has guaranteed width (340–460px).
    `.feedback-overlay[hidden] { display:none }` MUST stay in style.css or
    the modal shows on startup (bug seen live).
  - New assistant action `collect_feedback` opens the form on demand.
- **Agent plan hardening (IMPLEMENTED 2026-08-25):**
  - Plans MUST include model selection before launch_pod (instructions +
    knowledge file).
  - Plan executor PAUSES after `browse_models` (`waitForModelSelection`)
    until the user picks a combination; placeholder `add_model` steps
    (URL like `<from step 1 pick>`) are SKIPPED.
  - `launch_pod` step checks pod status BEFORE calling startPod and skips
    duplicate launches.
- **Double-pod bug FIXED (CRITICAL, 2026-08-25):** two concurrent
  `startPod()` calls both passed the old guard because state was set after
  an await. Now `create_pod` sets `_creating=True` and status="creating"
  BEFORE any await; `terminate_pod` deletes EVERY id in `_all_pod_ids`.
- **Browse combos:** `browse_models` renders THREE combination cards
  (checkpoint + LoRA + settings) with "Add this combination" and "Launch pod
  with this combination"; picking one removes the other cards and shows a
  summary. Civitai gets a +1000 ranking priority over HuggingFace.
- **Adaptive readiness timeout:** wait = max(900s, 360s + 150s × est-GB),
  checkpoints est. 7 GB, loras 0.6 GB (in `main.py::pod_start`). Reason: a
  6.6 GB checkpoint took >12 min to download on community cloud.
- **AI log awareness:** instructions tell the agent to READ the "Recent app
  activity log" section of its snapshot and react to failures from evidence.
- Model-family names (Pony/Illustrious/Juggernaut/RealVis/AlbedoBase)
  REMOVED from all AI-facing files (user mandate — AI must pull purely from
  live APIs).

## 3. Pending work — the next chat continues from HERE

### A. Verify the newest batch (user has NOT confirmed these yet)
- LIVE BOOT PROGRESS (implemented 2026-08-25): during pod setup the progress
  bar shows stage, current file, MB done/total, speed, ETA. Stall >60 s shows
  an amber warning banner with a Terminate button; 5 min zero growth
  auto-terminates the pod. Verify on a real launch.
- CALIBRATION MEMORY (implemented 2026-08-25): assistant_calibration.md is
  seeded next to the exe, injected into every chat as binding rules. After
  giving feedback/ratings, the AI should propose edit_calibration rules;
  approving applies them via POST /api/assistant/calibration/apply.
- Earlier unverified items: feedback modal sizing; no double pod on
  combination launch; terminate kills ALL pods; auto-generate after ready;
  adaptive timeout log line.

### B. Resolution control (user asked; awaiting go-ahead)
SDXL native 1024×1024, usable to ~2048×2048. OFFERED (not approved): a
resolution control in the Generation panel and/or AI-set via edit_workflow.

### C. Carried-over watch items
- Free OpenRouter model still occasionally misbehaves/overloaded; discuss a
  paid fallback model with the user (their OpenRouter key).
- `dist/dashboard.log` rotation at the next confirmed-good milestone.
- Custom workflows import + LoRA/checkpoint training ("vibe creating") =
  future work (design needed; hours-long GPU sessions = real cost).
- Video generation remains future work — user said NOT yet.
- If boot progress never appears on a real pod (bar stays at 0% with no
  speed), suspect port 8189 not exposed or the status server dying inside
  the pod — check dashboard.log for "Boot-progress reporter is LIVE".

## 4. Verified facts to keep (do not re-diagnose)

- RunPod deploy MUST use REST (`https://rest.runpod.io/v1/pods`); GraphQL
  mutation is broken (bogus SUPPLY_CONSTRAINT). Details in AGENTS.md 18.
- ComfyUI progress frames use `value`/`max`; NOT `step`/`max_step`.
- ComfyUI embeds the full prompt graph inside every saved PNG ("prompt"
  tEXt chunk) — parsed by `backend/image_metadata.py`.
- Every fresh pod restarts ComfyUI output numbering at _00001_ — hence the
  time-prefixed local filenames.
- Workflow templates hardcode ckpt_name; `main.py` substitutes whatever the
  pod actually lists before submitting.
- Civitai API facts (verified live 2026-08-25) in AGENTS.md Section 18:
  repeated `types` params, 503 retry, no nsfw query params (filter locally),
  nsfwLevel bitmask, download links 307→R2, pre-resolve final URL before
  embedding in bootstrap.
- HuggingFace search needs `full=true`; split long queries into terms.
- **Pod race lesson (2026-08-25):** ANY guard on pod creation must be set
  BEFORE the first await — two async calls can both pass a check that is
  only validated against state mutated later.
- **RunPod exposes NO console logs via API** — boot progress inside the pod
  is invisible; health-check polling is the only signal. Slow boots on
  community cloud are normal (model download bandwidth varies wildly).

## 5. Transfer sentence (for the user)

Read HANDOFF.md and AGENTS.md in the project root, then continue with the
pending modifications in HANDOFF.md section 3.

# Plan: Ephemeral RunPod & ComfyUI Orchestration Dashboard

## Confirmed Decisions
- **Frontend:** HTML5 + Tailwind CDN + Vanilla JS served by FastAPI static files.
- **App shell:** pywebview — launches as a native Windows window titled "Comfy RunPod Dashboard".
- **Packaging:** PyInstaller standalone `.exe` built from day one (`build_exe.bat` → `dist/ComfyRunPodDashboard.exe`).
- **Shortcuts:** Script creates `.lnk` shortcuts with custom icon on Desktop and Start Menu (taskbar-pinnable).
- **Tiered GHCR boot acceleration (2026-08-27, user-approved):** pre-bake ComfyUI
  + custom-node packs + tier-2 (1-10 GB) models into PUBLIC GHCR images so pods
  skip the ~1.5-3 min install floor. Tier 1 (<1 GB) downloads at boot; Tier 2
  (1-10 GB) baked per-family; Tier 3 (>=10 GB) downloads at boot. GHCR is free
  for public images (verified); 10 GB layer cap + 10-min push limit. $0-idle
  untouched (pods stay ephemeral, image is free infrastructure). Config via
  `GHCR_ENABLED/GHCR_USER/GHCR_IMAGE_PREFIX/GHCR_TAG/GHCR_TOKEN` in `.env`; build
  via `scripts/build_image.bat` or the "Baked Image" card; stale family images
  auto-rebuild at end of session.
- **Image viewer + text-only feedback (2026-09-20, user-approved):** clicking a
 gallery image opens a full-screen in-app viewer (new overlay reusing the
 feedback-modal shell) instead of a new browser tab — ←/→ navigate, Esc
 close, wheel zoom, drag pan, zoom controls, a toggleable thumbnail filmstrip
 (persisted in localStorage), a Details panel (embedded recipe + feedback
 note, Copy prompt / Copy all), ★ Rate, a fullscreen button (pywebview
 `WindowApi.toggle_fullscreen` bridge), and Save as recipe (new
 `POST /api/recipes/import-output` reusing the normal import pipeline).
 Feedback is TEXT-ONLY (user mandate): no numeric ratings, no like/dislike
 buttons, no `liked`/`ratings` fields anywhere — the rating window shows the
 12 criteria as a 2-column list built from `GET /api/tracking/criteria` and a
 free-text box. The AI's `record_feedback` action records only `{output,
 note}`; the episode/guidelines learning loop is unchanged.
- **Full AI autonomy + pod auto-stop (2026-09-21, user-approved):** ALL approval
 cards are REMOVED — the agent runs every plan step autonomously (launch_pod,
 generate, terminate_pod, add_model, memory writes, listeners, etc.) with no
 plan approval and no per-step approval. The plan card is rendered read-only
 for visibility; the user can cancel the run at any time. POD-LIFECYCLE
 GUARANTEE: if the agent launches a pod, the run's `finally` block ALWAYS
 terminates it when the plan completes (done/failed/cancelled/crash) — the
 $0-idle guarantee for AI-started pods. `GUARDED_ACTIONS` in assistant.py is
 kept as documentation only. The AI instructions/knowledge/guidelines were
 updated to say the agent runs autonomously and must NOT try to keep a pod
 alive after the plan. Viewer fixes in the same session: `object-fit: contain`
 + re-fit on image load (no more stretching), and the metadata cache is
 invalidated on every gallery refresh (experiment images 2+ now show their
 recipe in the Details pane).
- **Per-job GPU sizing + pod disk reclaim (2026-09-21, user-approved):** the
 generation queue runs jobs ONE AT A TIME, so the GPU is now sized for the
 LARGEST SINGLE queued job's concurrent VRAM load (diffusion/checkpoint +
 text encoder + vae + 2 GB + resolution bump), NOT the sum of every queued
 model (the old sum forced a 72 GB floor -> 96 GB+ machines for a 3-image
 plan; seen live 2026-09-21 11:47). `create_pod` takes `per_job_sets`;
 `pod_start` passes the queue's pending job model sets, the agent's
 `launch_pod` gathers the plan's `enqueue_generation` job sets. The
 resolution bump was recalibrated for 2K (a 2K Krea-2 set now floors at
 ~23.6 GB -> a 24 GB card; 4K keeps the old +25 GB cap -> 48 GB). POD DISK
 RECLAIM: between jobs the queue worker safely deletes pod-side model files
 no pending job needs (the finished image is already saved locally) via a new
 `/delete` endpoint on the pod's port-8189 reporter; toggleable in the queue
 panel (`POST /api/queue/reclaim`). The AI plan format is now a HARD RULE:
 one JSON `app-plan` block, NEVER YAML/`app-actions`, and it MUST be the LAST
 thing in the reply (anything after is cut off). Per-image model/settings are
 DECIDED INDIVIDUALLY per image — same or different across images is fine;
 the rule is the choice is made per image, never that choices must differ.

## Core Constraint
$0.00 idle cost — 100% ephemeral pods, no network volumes, terminate on session end, models downloaded at pod startup via `aria2c`.

## Architecture Overview

```mermaid
flowchart LR
    UI[Frontend Dashboard] -->|REST + WS| API[FastAPI Backend]
    API -->|GraphQL podFindAndDeployOnDemand| RP[RunPod API]
    API -->|POST /prompt + /ws| C[ComfyUI on Pod :8188]
    RP -->|creates| P[Ephemeral GPU Pod]
    P -->|startup script aria2c| M[Models: HF / Civitai]
    C -->|/view outputs| D[Local ./outputs/YYYY-MM-DD]
    API -->|podTerminate| RP
```

## Execution Steps

### Step 0 — Virtual Environment (Windows 11)
- Run `python -m venv venv` in project root.
- All subsequent installs use `.\venv\Scripts\python.exe -m pip install ...` (never global pip).

### Step 1 — Scaffold Project Structure
```
comfy-runpod-dashboard/
├── backend/
│   ├── __init__.py
│   ├── main.py            # FastAPI app, REST + WebSocket endpoints, static mount
│   ├── runpod_manager.py  # Pod lifecycle + dynamic bootstrap script generation
│   ├── comfy_client.py    # ComfyUI HTTP + WebSocket client, asset downloader
│   └── config.py          # .env loading (RUNPOD_API_KEY, CIVITAI_API_KEY, HF_TOKEN, OUTPUT_DIR)
├── frontend/
│   ├── index.html         # Dashboard: pod control, generation form, progress, gallery
│   ├── app.js             # Vanilla JS logic, WebSocket client for live progress
│   └── style.css          # Tailwind CDN or custom CSS
├── workflows/
│   └── example_workflow.json  # ComfyUI API-format workflow template
├── outputs/               # Local asset storage (YYYY-MM-DD subfolders)
├── requirements.txt
├── .env.example
├── .gitignore             # venv/, outputs/, .env
└── venv/
```

**requirements.txt**
- fastapi
- uvicorn[standard]
- httpx
- websockets
- python-dotenv
- pydantic

### Step 2 — RunPod Orchestrator (`backend/runpod_manager.py`)
- `generate_bootstrap_script(models, loras, custom_nodes)` → bash script:
  - Install ComfyUI deps, `aria2c` multi-connection downloads (`-x16 -s16`) from HuggingFace (with `HF_TOKEN` header) and Civitai (with `CIVITAI_API_KEY` header).
  - Clone custom nodes into `custom_nodes/`, install their requirements.
  - Launch ComfyUI listening on `0.0.0.0:8188`.
- `create_pod(gpu_id, ...)` → GraphQL `podFindAndDeployOnDemand`, cloud type secure/community, on-demand (NOT spot), no network volume.
- `poll_until_running(pod_id)` → poll `pod` status until `RUNNING`, then TCP health-check port 8188 until ComfyUI responds.
- `terminate_pod(pod_id)` → GraphQL `podTerminate`, verify billing stops.
- Optional idle watchdog: auto-terminate after N minutes without generation activity.

### Step 3 — ComfyUI Client (`backend/comfy_client.py`)
- `submit_workflow(workflow_json, params)` → inject prompt/negative/seed/steps/sampler/LoRA triggers into API-format JSON nodes → `POST http://<pod-ip>:8188/prompt`.
- `listen_progress(prompt_id)` → WebSocket `/ws?clientId=...`, stream node execution + step/K-step progress events to frontend via backend WS relay.
- `fetch_outputs(history)` → parse `/history/<prompt_id>`, download images/videos from `/view` → save to `./outputs/YYYY-MM-DD/`.

### Step 4 — FastAPI Server (`backend/main.py`)
- `POST /api/pod/start` — body: gpu tier + model selection → provisions pod, returns pod id.
- `GET  /api/pod/status` — current pod state + elapsed runtime + estimated cost.
- `POST /api/pod/terminate` — kill pod immediately.
- `GET  /api/gpus` — list available GPU tiers.
- `GET  /api/workflows` — list workflow JSONs in `workflows/`.
- `WS   /api/ws/progress` — relays ComfyUI generation progress to dashboard.
- `GET  /api/outputs` — list local generated assets; static mount of `outputs/`.
- Serves `frontend/` as static files.

### Step 5 — Frontend Dashboard

**Design language (user-mandated):** prestinely designed, modern, minimalistic **glassmorphic dark theme** — frosted-glass panels (`backdrop-filter: blur` + translucent backgrounds), subtle borders, soft shadows, refined spacing/typography, restrained accent color. Extremely aesthetically pleasing and well organized.

- **Pod Control panel:** GPU selector, model/LoRA/custom-node checkboxes, Start/Terminate buttons, prominent red/green RUNNING badge + live cost ticker to prevent accidental idle billing.
- **Generation form:** workflow picker, prompts, seed, steps, sampler, LoRA trigger.
- **Live progress:** WebSocket-driven progress bar + node status log.
- **Output gallery:** grid of local assets grouped by date, click-to-open.

## Civitai-First Model Pipeline (added 2026-08-25)

- **[`backend/civitai.py`](../backend/civitai.py)** — parses every Civitai
  link form (any `civitai.*` domain, incl. the `civitai.red` mirror — extended
  2026-08-27) and resolves it through the API (`/models/{id}`,
  `/model-versions/{vid}`); searches `/models?query=&types=&sort=&limit=`.
  All URLs/filenames come from Civitai's own answers — nothing is guessed.
  Search retries on the 503; NSFW filtering is local (the API
  rejects nsfw query params; `nsfwLevel` is a bitmask).
- **Civitai Red (verified live 2026-08-27):** the recipe library stores some
  gated model links on `civitai.red`. These answer 401 without the bearer
  token and 307 (redirect) with it; the Civitai API key grants access there.
  `is_civitai_url()` matches any `civitai.*` host so these are pre-resolved to
  their final presigned R2 link (no auth header needed) or downloaded with the
  bearer header when still a Civitai address. Before this fix the app only
  matched `civitai.com`, so civitai.red gated models failed with 401 (seen
  live: 5 of 8 models failed to boot).
- **Endpoints:** `POST /api/civitai/resolve`, `POST /api/civitai/search`.
- **Frontend:** paste-a-Civitai-link box next to "+ Add model" auto-fills a
  model row with the correct type, real filename, and direct download URL.
- **Assistant:** new `search_civitai` proposed action — approving runs the
  search server-side and shows pickable result cards in chat. The assistant
  never constructs Civitai URLs.
- **LoRA wiring:** templates have no LoraLoader node; at generate time a
  LoraLoader chain is inserted for every queued LoRA present on the pod
  (`ComfyClient.insert_lora_chain`), strength from the "LoRA strength" box.

## Recipe Library as the ONLY AI model/settings source (2026-08-26)

- The user's recipe library (`recipe_library.json`) is the ONLY source of
  models, LoRAs, and settings for the AI agent. The AI never browses
  Civitai/HuggingFace for model selection and never recommends a model from
  memory.
- The AI proposes THREE distinct combinations from the library via the
  `propose_combos` action (ranked against the prompt by the context each
  element was used in); the user picks one. It may pull elements from different
  recipes to compose the best combination.
- Each recipe keeps one image's elements linked so the AI can see the context
  each model/LoRA/setting was used in.
- Workflows live in the library (AI-created or recipe-extracted); the old
  `workflows/*.json` template files are removed. The AI builds a fresh workflow
  each time, informed by existing workflows' context, and saves each via
  `save_workflow` with a context description.
- Recipes are editable: each recipe row has an Edit panel to fill in missing
  download links and adjust prompt/settings (`POST /api/recipes/{id}/update`).
- Civitai/HF APIs are kept ONLY for server-side resolution of a pasted link
  when filling a recipe's missing download URL.

## Generation Queue (implemented 2026-09-21 — see plans/generation_queue_plan.md)

- **App-level queue with a single worker** (`backend/generation_queue.py`):
  each `GenerationJob` is fully self-contained (own models + params + intent).
  The worker is the ONLY consumer of the GPU: ensure pod → prefetch next job's
  models → live-download this job's missing models → build workflow from the
  job's own model set → submit → wait for that job's exact prompt_id via
  `/history` → download outputs → next. Per-job failures are isolated.
- **Endpoints:** `POST/GET /api/queue`, `DELETE /api/queue/{id}`,
  `POST /api/queue/{id}/cancel`, `POST /api/queue/clear`, `POST /api/queue/reorder`.
- **AI agent:** new `enqueue_generation` action (replaces `generate` for new
  plans); the agent can plan MULTIPLE jobs with different models; the
  experiment 🧪 flow emits queue items with intents. The agent's finally block
  and the idle watchdog both check the queue before terminating; an AI-started
  pod auto-terminates when the queue drains ($0-idle guarantee).
- **Frontend:** queue panel (status chips, per-job progress, cancel/reorder,
  clear finished), "Add to queue" button, batch-prompt box (one per line).

## Future work

- **Custom workflows / training your own models ("vibe creating"):** the user
  wants assistant-driven creation of workflows and LoRA/checkpoint training.
  Training requires a long-running GPU session (hours, real cost) and tooling
  (kohya-ss etc.) — design needed before committing. Custom workflow builder:
  let users import ComfyUI API-format JSON into `workflows/` via the UI.

## Safety Design Notes
- Pod state kept in a single backend singleton; terminate is idempotent and also fired on server shutdown (atexit) as a failsafe.
- No persistent volumes ever requested in the deploy mutation.
- Idle timer default suggestion: auto-terminate after configurable inactivity window.

## Open Decisions (to confirm with user)
1. Frontend stack: Tailwind CDN + Vanilla JS (zero build step) vs React/Vite.
2. RunPod integration: official `runpod` SDK vs direct GraphQL via `httpx`.

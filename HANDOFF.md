# HANDOFF — Comfy RunPod Dashboard

Written 2026-08-25 (fourth handoff of the day) at user request to start a new
chat. Next chat: read `AGENTS.md` (auto-loaded) plus this file, then plan and
implement Section 3.

## 1. Project summary

Native Windows desktop app (pywebview + FastAPI backend on port 8777) that
rents ephemeral RunPod GPU pods, runs ComfyUI on them, generates images, and
saves outputs locally. Core guarantee: $0.00 idle cost. Full rules in
`AGENTS.md` — do not duplicate them here.

## 2. Current state (all verified working)

- Latest commit: `ec041c5` (pushed). Exe in `dist/` REBUILT from it (rebuild
  rule is standing in AGENTS.md Section 4 — always rebuild after changes).
- Everything from the previous handoff is DONE and user-verified: boot staged
  progress checklist, resize-lag fix + dblclick reset, assistant live-state
  awareness (+ `GET /api/debug/state`), JSON repair/retry, generation detail
  logging, sampler progress fix (`value`/`max`), unique output filenames
  `<HHMMSS>_<original>.png`, gallery cache-busting, PNG embedded-metadata
  reader, checkpoint substitution before submit, whitespace-tolerant
  knowledge-edit matching, persistent approve/deny stamps, Approve locked
  until model-URL verification passes.
- **Civitai-first model pipeline (IMPLEMENTED 2026-08-25):** `backend/civitai.py`
  (parse/resolve/search with 503 retry), endpoints `POST /api/civitai/resolve`
  and `POST /api/civitai/search`, paste-a-link box, `search_civitai` action,
  LoRA chain wiring. Facts in AGENTS.md Section 18.
- **AI-driven model discovery (IMPLEMENTED 2026-08-25):**
  - `POST /api/models/browse` searches BOTH Civitai and HuggingFace live APIs,
    returns combined ranked results. `browse_models` assistant action shows
    pickable result cards.
  - **Civitai `types` fix (verified live):** the API requires `types` as
    REPEATED query params (`types=Checkpoint&types=LORA`), NOT comma-separated
    (comma form → HTTP 400 ZodError). Fixed in `civitai.py`.
  - **HuggingFace fix (verified live):** search needs `full=true` to return
    file lists + tags; long multi-keyword queries return 0, so the app splits
    the query into individual terms and merges.
  - **Recency ranking:** results ranked by popularity + recency (updated
    within ~90 days).
- **Model tracking / learning memory (IMPLEMENTED 2026-08-25):**
  - `backend/model_tracking.py` stores every generation (model, LoRA, workflow,
    prompt, seed, steps, CFG, sampler, output) + user feedback in
    `model_tracking.json` next to the exe.
  - Every generation is auto-recorded after it completes.
  - Gallery images have 👍/👎 feedback buttons (hover to reveal).
  - Tracking summary is included in every assistant state snapshot so the AI
    learns preferences over time.
  - Endpoints: `GET /api/tracking`, `GET /api/tracking/summary`,
    `POST /api/tracking/record`, `POST /api/tracking/feedback`,
    `POST /api/tracking/preferences`.
- **AI Agent (plan-and-execute, IMPLEMENTED 2026-08-25):**
  - Assistant can propose a multi-step PLAN in a ```app-plan block; user
    approves the whole plan; app executes steps in sequence.
  - **Stateful execution (critical fix):** after `launch_pod` the app WAITS
    for the pod to boot and models to install before the next step. This fixed
    the "generated before models installed" bug (6.6 GB model download hadn't
    finished → "Pod lists 0 checkpoints").
  - **3-combination model selection:** agent proposes exactly 3 curated
    "recipes" (checkpoint + LoRA + sampler + steps + CFG) instead of dumping a
    huge list.
- **OpenRouter model selector (IMPLEMENTED 2026-08-25):** ⚙ button in the AI
  panel opens a dropdown of available OpenRouter models; favorites remembered
  (★) in localStorage; runtime switch without restart. Endpoints
  `GET /api/assistant/models`, `POST /api/assistant/model`.
- **Default model REMOVED (user mandate 2026-08-25):** the app no longer
  autofills RealVisXL. The agent browses and proposes combinations instead.
- **Workflow adjustment (IMPLEMENTED 2026-08-25):** `edit_workflow` action +
  `POST /api/workflows/edit` lets the AI adjust a workflow's node settings
  (sampler, resolution, steps, CFG) based on feedback.
- **Knowledge file updated** with all new features (agent mode, 3-combo
  selector, tracking, model selector, workflow editing, default-model removal).

## 3. Pending work — the next chat implements THIS

### A. Custom workflows + training own LoRAs/checkpoints ("vibe creating")
User wants assistant-driven creation of workflows and LoRA/checkpoint training.
Training requires a long-running GPU session (hours, real cost) and tooling
(kohya-ss etc.) — design needed before committing. Custom workflow builder:
let users import ComfyUI API-format JSON into `workflows/` via the UI.
(Noted in plans/plan.md Future work and plans/pending_modifications.md.)

### B. Carried-over watch items
- Free OpenRouter model still occasionally misbehaves; if bad URLs persist
  discuss a paid fallback model with the user (their OpenRouter key).
- `dist/dashboard.log` is long again; rotate at the next confirmed-good
  milestone.
- Video generation feature (old item F) remains future work — user explicitly
  said NOT to implement it yet.

### C. Future ideas stored in plans/pending_modifications.md
- Model/asset tracking file with weighting/temperature/exploration setting
  (how much the AI deviates from known-good models vs. exploring).
- AI as "master database manager" / learning system (long-term vision).
- Generation queue / batch generation.
- Custom workflow import via UI.
- Persistent assistant panel width.

### D. Structured image feedback (IMPLEMENTED 2026-08-25, pending user verify)
- Replaced the gallery 👍/👎 buttons with a structured rating form: one slider
  per criterion (realism, cinematic, breast shape & size, posing, overall
  mood, facial beauty, skin & texture, body proportions, creativity, prompt
  adherence) plus a free-text note. Ratings are stored per-image in
  `model_tracking.json` and averaged in the tracking summary the AI reads.
- The form auto-opens after each generation and from the gallery "★ Rate"
  button. New `collect_feedback` assistant action opens it on demand.
- Plan executor now: (1) BLOCKS generating with no model queued, (2) WAITS
  for the generation to finish and detects the saved output, (3) auto-opens
  the feedback form. Generation errors surface to the assistant panel so the
  agent can propose a fix instead of silently stopping.
- Agent instructions + knowledge file now REQUIRE model selection
  (browse_models → add_model) before launch_pod in any image-generation plan.
- New endpoint `GET /api/tracking/criteria`; `POST /api/tracking/feedback`
  now accepts a `ratings` dict.
- **Needs user verification** (see completion summary test steps) before
  marking fully done.

## 4. Verified facts to keep (do not re-diagnose)

- RunPod deploy MUST use REST (`https://rest.runpod.io/v1/pods`); GraphQL
  mutation is broken (bogus SUPPLY_CONSTRAINT). Details in AGENTS.md 18.
- ComfyUI progress frames use `value`/`max`; NOT `step`/`max_step`.
- ComfyUI embeds the full prompt graph inside every saved PNG ("prompt"
  tEXt chunk) — parsed by `backend/image_metadata.py`.
- Every fresh pod restarts ComfyUI output numbering at _00001_ — hence the
  time-prefixed local filenames.
- Workflow templates hardcode ckpt_name; `main.py` now substitutes whatever
  checkpoint the pod actually lists before submitting.
- **Civitai REST API (verified live 2026-08-25):** base `https://civitai.com/api/v1`,
  auth header `Authorization: Bearer <CIVITAI_API_KEY>`. `GET /models` returns
  `{items:[...], metadata}`; item/version/file shapes in AGENTS.md Section 18.
  Download links answer HTTP 307 redirecting to Cloudflare R2. Search
  intermittently answers HTTP 503 — ALWAYS retry with backoff. Query params
  `nsfw`/`hidden`/`sfwOnly` are REJECTED (HTTP 400 ZodError) — filter locally;
  `nsfwLevel` is a BITMASK. **`types` must be REPEATED params, not comma-joined.**
- **HuggingFace search (verified live 2026-08-25):** needs `full=true` to
  return siblings (file list) + tags; long multi-keyword queries return 0, so
  split into individual terms.
- **LoRA wiring (2026-08-25):** workflow templates contain NO LoraLoader node.
  At generate time the backend inserts a LoraLoader chain for every queued LoRA
  that actually exists on the pod (`ComfyClient.insert_lora_chain`), strength
  from the UI "LoRA strength" box (default 0.8). Queued models are stored on
  `PodState.queued_models`.
- **Civitai download reliability (fixed 2026-08-25):** Civitai download URLs
  answer HTTP 307 to Cloudflare R2. The backend pre-resolves the final R2 URL
  before embedding it in the pod bootstrap script, and keeps the Civitai auth
  header even after the URL changes to an R2 address.

## 5. Transfer sentence (for the user)

Read HANDOFF.md and AGENTS.md in the project root, then continue with the
pending modifications in HANDOFF.md section 3.

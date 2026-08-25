# HANDOFF — Comfy RunPod Dashboard

Written 2026-08-25 (third handoff of the day) at user request to start a new
chat. Next chat: read `AGENTS.md` (auto-loaded) plus this file, then plan and
implement Section 3.

## 1. Project summary

Native Windows desktop app (pywebview + FastAPI backend on port 8777) that
rents ephemeral RunPod GPU pods, runs ComfyUI on them, generates images, and
saves outputs locally. Core guarantee: $0.00 idle cost. Full rules in
`AGENTS.md` — do not duplicate them here.

## 2. Current state (all verified working)

- Latest commit: `fd4b3a7` (pushed). Exe in `dist/` REBUILT from it (rebuild
  rule is now standing in AGENTS.md Section 4 — always rebuild after changes).
- Everything from the previous handoff is DONE and user-verified: boot staged
  progress checklist, resize-lag fix + dblclick reset, assistant live-state
  awareness (+ `GET /api/debug/state`), JSON repair/retry, generation detail
  logging, sampler progress fix (`value`/`max`, not `step`/`max_step`),
  unique output filenames `<HHMMSS>_<original>.png`, gallery cache-busting,
  PNG embedded-metadata reader (`backend/image_metadata.py`,
  `GET /api/outputs/metadata`, last ~5 recipes in assistant snapshot),
  checkpoint substitution before submit (fixes "ckpt_name not in []"),
  whitespace-tolerant knowledge-edit matching, persistent approve/deny stamps
  on proposal cards, Approve locked until model-URL verification passes.
- **Civitai-first model pipeline (IMPLEMENTED 2026-08-25):**
  - `backend/civitai.py` — parses every Civitai link form, resolves via API,
    searches with 503 retry; facts in AGENTS.md Section 18.
  - Endpoints: `POST /api/civitai/resolve`, `POST /api/civitai/search`.
  - Frontend: paste-a-Civitai-link box next to "+ Add model" auto-fills
    type/filename/URL.
  - Assistant: new `search_civitai` action shows pickable result cards in chat.
  - LoRA fix: `ComfyClient.insert_lora_chain` wires queued LoRAs at generate
    time; "LoRA strength" box added (default 0.8).
  - Knowledge file updated: Civitai = priority source; "only user-provided
    URLs" restriction removed.
- **Approve-doesn't-apply bug FIXED (2026-08-25):**
  - Verbatim mandate in ACTION_INSTRUCTIONS.
  - Whitespace-collapsed span matching with closest-line hints (5/5 tests pass).
  - Frozen-mode knowledge file now lives next to the exe
    (`dist\assistant_knowledge.md`), seeded from bundled template on first run
    — edits survive restarts.
- User CONFIRMED the assistant reads PNG metadata accurately (quoted exact
  prompts/settings from real files).
- Known unrecoverable loss: the 21:59 image from 2026-08-24 was overwritten
  by the old filename-collision bug (fixed since).

## 3. Pending work — the next chat implements THIS

### A. Custom workflows + training own LoRAs/checkpoints ("vibe creating")
User wants assistant-driven creation of workflows and LoRA/checkpoint training.
Training requires a long-running GPU session (hours, real cost) and tooling
(kohya-ss etc.) — design needed before committing. Custom workflow builder:
let users import ComfyUI API-format JSON into `workflows/` via the UI.
(Noted in plans/plan.md Future work.)

### B. Carried-over watch items
- Free OpenRouter model still occasionally misbehaves; if bad URLs persist
  discuss a paid fallback model with the user (their OpenRouter key).
- `dist/dashboard.log` is long again; rotate at the next confirmed-good
  milestone.
- Video generation feature (old item F) remains future work.

## 4. Verified facts to keep (do not re-diagnose)

- RunPod deploy MUST use REST (`https://rest.runpod.io/v1/pods`); GraphQL
  mutation is broken (bogus SUPPLY_CONSTRAINT). Details in AGENTS.md 18.
- ComfyUI progress frames use `value`/`max`; NOT `step`/`max_step`.
- ComfyUI embeds the full prompt graph inside every saved PNG ("prompt"
  tEXt chunk) — parsed by `backend/image_metadata.py`.
- Every fresh pod restarts ComfyUI output numbering at _00001_ — hence the
  time-prefixed local filenames.
- RealVisXL V4.0 HF URL is VERIFIED working; Juggernaut-XL v9 URLs the
  assistant guessed were both 404 (repo has v1–v8 + `Juggernaut-XL.safetensors`).
- Workflow templates hardcode ckpt_name; `main.py` now substitutes whatever
  checkpoint the pod actually lists before submitting.
- **Civitai REST API (verified live 2026-08-25):** base `https://civitai.com/api/v1`,
  auth header `Authorization: Bearer <CIVITAI_API_KEY>`. `GET /models?query=&types=Checkpoint,LORA&sort=&limit=`
  → `{items:[...], metadata}`; each item has `id, name, type, nsfw(bool), nsfwLevel(int),
  creator{username}, tags[], baseModels[], modelVersions[]`; each version has
  `id, name, baseModel, downloadUrl, files[], trainedWords[], nsfwLevel`; each file has
  `name, sizeKB, downloadUrl, primary(bool), hashes{}`. `GET /models/{id}` and
  `GET /model-versions/{vid}` return the same shapes. Download links
  (`civitai.com/api/download/models/<vid>`) answer HTTP 307 redirecting to
  Cloudflare R2 — public models redirect even WITHOUT auth. The search endpoint
  intermittently answers HTTP 503 "Model search is temporarily overloaded" —
  ALWAYS retry with backoff. Query params `nsfw` / `hidden` / `sfwOnly` are
  REJECTED with HTTP 400 (ZodError) — filter locally instead; `nsfwLevel` is a
  BITMASK (1=SFW, 2=Mild, 4=Mature, 8=X, 16=extreme, 32=blocked). Resolver/search
  live in [`backend/civitai.py`](backend/civitai.py); endpoints
  `POST /api/civitai/resolve`, `POST /api/civitai/search`.
- **LoRA wiring (2026-08-25):** workflow templates contain NO LoraLoader node.
  At generate time the backend inserts a LoraLoader chain for every queued LoRA
  that actually exists on the pod (`ComfyClient.insert_lora_chain`), strength
  from the UI "LoRA strength" box (default 0.8). Queued models are stored on
  `PodState.queued_models`.

## 5. Transfer sentence (for the user)

Read HANDOFF.md and AGENTS.md in the project root, then continue with the
pending modifications in HANDOFF.md section 3.

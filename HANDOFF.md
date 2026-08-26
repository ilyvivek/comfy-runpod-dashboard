# HANDOFF — Comfy RunPod Dashboard

Written 2026-08-26 (eighteenth handoff). Next chat: read `AGENTS.md` (auto-loaded)
plus this file, then continue with the pending work in Section 3.

## 1. Project summary

Native Windows desktop app (pywebview + FastAPI backend on port 8777) that
rents ephemeral RunPod GPU pods, runs ComfyUI image generation, and saves
outputs locally. Core guarantee: $0.00 idle cost. Full rules in `AGENTS.md` —
do not duplicate them here.

## 2. Current state

- Latest commit: `d961576` (pushed). Exe in `dist/` REBUILT from this commit.
- **2026-08-26 FIXES (exe REBUILT, pending user verification).** All six fixes
  from the 15:39 test-run analysis are implemented:
  - **Boot budget fixed** — `wait_until_comfy_ready` now uses
    `180 s base + (queued MB / 15 MB/s)` (capped 1500 s) instead of the old
    `60 s + MB/25`. The 60 s base was too tight: an 8-model pod (5460 MB) got a
    278 s budget but ComfyUI was still installing (git clone + pip install of
    torch) when it expired, so a healthy pod was killed with a FALSE "did not
    become ready". The 5-min zero-byte auto-terminate remains the money-safety
    net.
  - **GPU logging added** — the pod bootstrap now runs a background
    `nvidia-smi` sampler (utilization %, temp, VRAM used/total) every 5 s into
    `/tmp/gpu.log`, served by the port-8189 reporter on `/gpulog`.
  - **Pod logs surfaced** — new `GET /api/pod/logs?which=all|bootstrap|comfyui|
    download|gpu|ls` endpoint + a "Pod Logs" card in the UI (left column) that
    auto-refreshes while a pod is active and lets the user switch between all
    the pod-side logs (bootstrap, ComfyUI, aria2c downloads, GPU, models-on-disk).
  - **propose_combos reworked** — the response now includes a `building_blocks`
    object: independent per-setting elements (every checkpoint, LoRA, VAE, and
    every distinct steps/CFG/sampler/scheduler/resolution value, each tagged
    with the recipe context it came from). The AI is instructed to tune EACH
    setting independently instead of selecting a whole recipe bundle. The
    existing `combos` contract is preserved so the frontend cards still work.
  - Assistant knowledge file updated with the new pod-log/GPU/budget facts.
- **FALSE-TIMEOUT BUG FIXED (commit `670f3f3`, pending user verification).**
  `wait_until_comfy_ready` in `backend/runpod_manager.py` was missing
  `return True` in its SUCCESS branch — it logged "COMFYUI FULLY BOOTED" four
  times, fell through, hit the dynamic budget, and reported a false "did NOT
  become ready" error. Fixed; generation always worked (comfy_ready was set).
- **RECIPE LIBRARY = ONLY AI MODEL/SETTINGS SOURCE (2026-08-26, pending user
  verification).** The AI now pulls models/LoRAs/settings EXCLUSIVELY from the
  recipe library — never browsing Civitai/HuggingFace for model selection.
  - New `propose_combos` action + `POST /api/recipes/combos` builds 3
    combinations from the library (ranked by context); the user picks one.
  - New `use_recipe` action (mirrors the "Use" button) and `save_workflow`
    action + `POST /api/workflows/save` (saves AI-composed workflows with a
    context description).
  - Recipe EDIT panel: each recipe row has an Edit button opening a modal to
    fill in missing download links and adjust prompt/settings, saved via
    `POST /api/recipes/{id}/update` (wires the previously-unused
    `update_recipe()`). New `GET /api/recipes/{id}` detail endpoint.
  - Workflows now live in the library (AI-created or recipe-extracted); the
    Generation dropdown lists them with name + context. The two template files
    `workflows/sd15_text2img.json` and `workflows/sdxl_text2img.json` were
    DELETED; `generate()` and `edit_workflow` now use library workflows.
  - Assistant snapshot + ACTION_INSTRUCTIONS + knowledge/guidelines files all
    updated to the library-only mandate.
  - Exe REBUILT from this change (commit `d961576`).
- **RECIPE LIBRARY IMPLEMENTED (commit `6095272`, 2026-08-26, pending user
  verification).** THREE linked collections in ONE JSON file
  (`recipe_library.json` next to the exe, gitignored): `models`, `workflows`,
  `recipes`. Import from civitai-red PNG/MP4, confirm, browse, delete. AI
  access is READ-ONLY (`catalog_for_assistant`).
- **RECIPE-DRIVEN GENERATION IMPLEMENTED (2026-08-26, pending user
  verification).** Clicking "Use" on a recipe now submits the recipe's OWN
  stored graph (not a `workflows/*.json` template):
  - `GenerateRequest` gained optional `recipe_id`; `generate()` loads the
    recipe's graph via `get_recipe_full()` when set, else the template file.
  - LoRA chain insertion is SKIPPED for recipe graphs (they already contain
    their own LoraLoader nodes — inserting another would double-apply).
  - New `backend/custom_node_registry.py` + `custom_node_registry.json`
    (bundled via `--add-data`, seeded next to the exe) maps ComfyUI-Registry
    pack names → git clone URLs. `GET /api/recipes` now augments each recipe
    with `custom_node_urls` and `custom_node_missing`; new endpoints
    `GET/POST /api/custom-nodes/registry`.
  - Frontend tracks `state.selectedRecipe`; "Use" fills model URLs (from the
    library models collection) + custom-node git URLs into the nodes box,
    shows a "using recipe" hint, and surfaces any pack without a URL. Changing
    the workflow dropdown clears the recipe selection. `generate()` sends
    `recipe_id` when a recipe is selected.
  - Exe REBUILT from this change.
- **AUTOMATIC DATA BACKUP (2026-08-26, pending user verification).** On app
  close (and on server shutdown) the app copies the live data files
  (`recipe_library.json`, `model_tracking.json`, `custom_node_registry.json`)
  into a timestamped folder under `backups/` next to the exe. New
  `backend/data_backup.py`; wired into `desktop_app.py` (after window close)
  and `main.py` `on_shutdown`. `backups/` added to `.gitignore`. Exe REBUILT.
- **THIS SESSION (2026-08-26, commit `d961576`):** Completed the six fixes from
  the 15:39 test-run analysis: boot budget fix, GPU logging, pod logs endpoint
  + UI panel, propose_combos building_blocks, assistant knowledge update, exe
  rebuild. All changes committed and pushed.
- **CUSTOM NODES REGISTRY UI IMPLEMENTED (commit `e206058`, 2026-08-26).** New
  "Custom Nodes Registry" card in the left column (below Recipe Library) lists
  all pack→URL mappings from `custom_node_registry.json` and provides an inline
  form to add new entries via `POST /api/custom-nodes/registry`. The registry is
  seeded with 10 well-known packs on first run; unknown packs from recipes are
  surfaced in the "Use" flow so the user can fill them in here. Exe REBUILT.

## 3. Pending work — the next chat does THIS FIRST

### A. Verify the 2026-08-26 fixes (one app run)
The exe was REBUILT with all of the following. Verify each:
1. Launch the exe, start a pod: boot must show "COMFYUI FULLY BOOTED" ONCE
   with NO false "did not come online in time" error. The boot budget is now
   `180 s base + (queued MB / 15 MB/s)` (capped 1500 s) so an 8-model pod is
   NOT killed while ComfyUI is still installing.
2. Generate an image; confirm it saves; terminate the pod ($0 idle).
3. While a pod is running, open the new "Pod Logs" card (left column): confirm
   it shows live logs and the dropdown switches between All / Setup / ComfyUI /
   Downloads / GPU / Models-on-disk. The GPU view must show nvidia-smi lines
   (utilization %, temp, VRAM) every ~5 s.
4. Ask the AI to generate an image: confirm it proposes `propose_combos` and
   that the response now includes per-setting `building_blocks` (checkpoints,
   LoRAs, VAEs, and distinct steps/CFG/sampler values) so the AI can tune each
   setting independently rather than picking a whole recipe.
5. Confirm a recipe whose custom node pack has no registry URL is flagged in
   the UI so the user can fill it in.
6. Close the app; confirm a `backups/<timestamp>/` folder appears next to the
   exe containing the data files.
7. Open the new "Custom Nodes Registry" card (left column, below Recipe Library):
   confirm it lists the seeded packs (rgthree-comfy, ComfyUI-Manager, etc.) and
   the "Add" form lets you add a new pack→URL mapping that persists.

### B. Cleanup
- `dist/dashboard.log` rotation at the next confirmed-good milestone.

## 4. Verified facts to keep (do not re-diagnose)

- RunPod deploy MUST use REST (`https://rest.runpod.io/v1/pods`); GraphQL
  mutation broken. Details in AGENTS.md 18.
- Port 8189/http MUST stay in BOTH template ports AND pod deploy body.
- aria2c needs `--file-allocation=none` and `--summary-interval=2`.
- ComfyUI /object_info lags freshly-written files — probes must retry.
- **The shared module-level httpx.AsyncClient in runpod_manager silently fails**
  against the pod proxy; fresh per-call clients work.
- **ComfyUI bootstrap is `git clone --depth 1` (no pin)** — do NOT re-add a
  pin without a real pod test.
- **civitai-red file metadata (verified live 2026-08-26 across 10 files):**
  PNGs carry `prompt` (executable API graph) + `workflow` (UI graph with
  `properties.models` download URLs) tEXt chunks. MP4s carry the SAME JSON in
  `data`-atom blobs (marker bytes `data\x00\x00\x00\x01\x00\x00\x00\x00{`).
  Only HuggingFace base models have embedded URLs; civitai-hosted LoRA
  filenames appear in rgthree Power Lora Loader entries with on/strength but
  NO URLs. Embedded URLs can point to a DIFFERENT variant than the file used
  (fp8 vs int8_convrot) — always compare filenames. JPEGs, re-encoded
  ("processed") PNGs, and some MP4s have metadata stripped — reject cleanly.
  Video graphs use SaveVideo (no SaveImage), split steps/CFG across nodes,
  and may zero the negative via ConditioningZeroOut; prompts can sit in
  PromptFinder nodes under the `prompt` key.
- **Recipe graphs already contain their own LoraLoader nodes** — the automatic
  LoRA chain insertion must be skipped for recipe-driven generation.
- **The recipe library is the ONLY source of models/LoRAs/settings for the AI
  (user mandate 2026-08-26).** The AI uses `propose_combos` (library-sourced 3
  combos), never `browse_models`/`search_civitai` for model selection. Civitai/
  HF APIs are used only to resolve a pasted link when filling a recipe's
  missing download URL. Workflows live in the library (no `workflows/*.json`
  templates). Recipes are editable via `POST /api/recipes/{id}/update`.
- **Custom-node git URLs are external identifiers (AGENTS.md rule 13)** — never
  invent them. The registry is seeded with well-known packs; unknown packs are
  surfaced for the user to fill in.
- WebView2 blocks `navigator.clipboard` — use the pywebview ClipboardApi.
- Feedback lives in BOTH `model_tracking.json` AND the PNG's `feedback` tEXt
  chunk. `model_tracking._basename` must stay module-level.
- **Boot budget (2026-08-26):** `180 s base + (queued MB / 15 MB/s)`, capped
  1500 s. The old `60 s + MB/25` killed healthy 8-model pods with a false
  "did not become ready" while ComfyUI was still installing (git clone + pip
  install of torch takes ~2-3 min). The 5-min zero-byte auto-terminate is the
  real money-safety net.
- **Pod-side logs (2026-08-26):** the port-8189 reporter serves `/bootstraplog`,
  `/comfylog`, `/dllog`, `/gpulog` (nvidia-smi sampler every 5 s), `/ls`, and
  `/alllogs`. The dashboard surfaces them via `GET /api/pod/logs?which=...` and
  a "Pod Logs" UI card. GPU health is ONLY visible through `/gpulog`.
- **propose_combos building_blocks (2026-08-26):** the response now includes a
  `building_blocks` object (checkpoints, loras, vaes, settings) so the AI can
  tune each setting independently. The `combos` list contract is preserved for
  the frontend cards.

## 5. Transfer sentence (for the user)

Read HANDOFF.md and AGENTS.md in the project root, then continue with the
pending modifications in HANDOFF.md section 3.

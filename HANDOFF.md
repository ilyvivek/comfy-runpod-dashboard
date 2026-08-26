# HANDOFF — Comfy RunPod Dashboard

Written 2026-08-26 (sixteenth handoff). Next chat: read `AGENTS.md` (auto-loaded)
plus this file, then continue with the pending work in Section 3.

## 1. Project summary

Native Windows desktop app (pywebview + FastAPI backend on port 8777) that
rents ephemeral RunPod GPU pods, runs ComfyUI image generation, and saves
outputs locally. Core guarantee: $0.00 idle cost. Full rules in `AGENTS.md` —
do not duplicate them here.

## 2. Current state

- Latest commit: `6095272` (pushed). Exe in `dist/` REBUILT from this commit.
- **FALSE-TIMEOUT BUG FIXED (commit `670f3f3`, pending user verification).**
  `wait_until_comfy_ready` in `backend/runpod_manager.py` was missing
  `return True` in its SUCCESS branch — it logged "COMFYUI FULLY BOOTED" four
  times, fell through, hit the dynamic budget, and reported a false "did NOT
  become ready" error. Fixed; generation always worked (comfy_ready was set).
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

## 3. Pending work — the next chat does THIS FIRST

### A. User verification of the recipe-driven generation (one app run)
1. Launch the exe, start a pod: boot must show "COMFYUI FULLY BOOTED" ONCE
   with NO false "did not come online in time" error.
2. Generate an image; confirm it saves; terminate the pod ($0 idle).
3. Click "+ Import" in the Recipe Library card, drop a civitai-red PNG/MP4,
   paste missing links, save; confirm the recipe appears.
4. Click "Use" on a saved recipe: confirm the form fills (model URLs + custom
   node URLs), the "using recipe" hint appears, and generation submits the
   recipe's OWN graph (log shows `source=recipe:<id>`).
5. Confirm a recipe whose custom node pack has no registry URL is flagged in
   the UI so the user can fill it in.
6. Close the app; confirm a `backups/<timestamp>/` folder appears next to the
   exe containing the data files.

### B. Custom-node registry UI (next build step, NOT yet started)
The registry is backend-complete and the "Use" flow pre-fills known URLs, but
there is no dedicated UI to add/repair a pack→URL mapping. Next: a small
"Custom nodes" management panel (or inline in the Recipe Library card) that
lists the registry and lets the user add/update entries via
`POST /api/custom-nodes/registry`.

### C. AI-driven recipe generation (identified gap, NOT yet started)
The AI can reuse a recipe's models/settings but CANNOT trigger recipe-driven
generation (submitting the recipe's OWN graph) — there is no `use_recipe`
action in the assistant's toolset, and `state.selectedRecipe` is only set by
the "Use" button. To let the AI fully drive recipe-based generation, add a
`use_recipe` action that sets the selected recipe (mirroring the "Use" button)
so a plan can include it before `generate`.

### D. Cleanup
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
- **Custom-node git URLs are external identifiers (AGENTS.md rule 13)** — never
  invent them. The registry is seeded with well-known packs; unknown packs are
  surfaced for the user to fill in.
- WebView2 blocks `navigator.clipboard` — use the pywebview ClipboardApi.
- Feedback lives in BOTH `model_tracking.json` AND the PNG's `feedback` tEXt
  chunk. `model_tracking._basename` must stay module-level.

## 5. Transfer sentence (for the user)

Read HANDOFF.md and AGENTS.md in the project root, then continue with the
pending modifications in HANDOFF.md section 3.

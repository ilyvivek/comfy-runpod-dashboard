# HANDOFF — Comfy RunPod Dashboard

Written 2026-08-26 (fifteenth handoff). Next chat: read `AGENTS.md` (auto-loaded)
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
  verification).** User-approved design: THREE linked collections in ONE JSON
  file (`recipe_library.json` next to the exe, gitignored):
  `models` (each resource ONCE — filename, type, download link),
  `workflows` (each graph ONCE — the PRUNED executable API-format graph +
  required custom node packs), `recipes` (one per imported file — workflow id,
  model refs, prompt, negative, settings). Implementation:
  - `backend/recipe_library.py` — storage + `import_from_png` (works for PNG
    tEXt chunks AND MP4 `data`-atom JSON — civitai-red videos carry the same
    ComfyUI graph), active-graph tracing from SaveImage/SaveVideo backward
    (drops orphan nodes), filename harvest incl. rgthree Power Lora Loader,
    URL join from `properties.models` with WRONG-VARIANT guard, prompt trace
    backward from sampler (handles PromptFinder's `prompt` key and
    ConditioningZeroOut zeroed negatives), settings fallback scan for video
    graphs, dedup by graph hash (re-import updates, never duplicates).
  - Endpoints in `backend/main.py`: `POST /api/recipes/import` (base64 body),
    `POST /api/recipes/confirm`, `GET /api/recipes`, `DELETE /api/recipes/{id}`.
  - Frontend: "Recipe Library" card (left column) + Import modal (drag-drop,
    preview, per-resource link inputs, problems banner) in index.html/app.js/
    style.css, matching the glassmorphic tokens. "Use" fills the generation
    form + queues the recipe's models.
  - AI integration: `catalog_for_assistant()` (compact, capped at 12 recipes)
    injected into the snapshot in `backend/assistant.py` with READ-ONLY
    mandate; facts recorded in `backend/assistant_knowledge.md`.
- Verified live against 10 downloaded files: 4 parse fully (2 PNGs + 2 MP4s),
  6 correctly rejected (JPEG, processed/stripped PNGs, cover PNG, stripped
  MP4s) with plain-English reasons.

## 3. Pending work — the next chat does THIS FIRST

### A. User verification of BOTH features (one app run covers both)
1. Launch the exe, start a pod: boot must show "COMFYUI FULLY BOOTED" ONCE
   with NO false "did not come online in time" error.
2. Generate an image; confirm it saves; terminate the pod ($0 idle).
3. Click "+ Import" in the Recipe Library card, drop a civitai-red PNG/MP4,
   paste missing links, save; confirm the recipe appears and "Use" fills the form.
4. Ask the AI for an image that matches a saved recipe; confirm it prefers
   the library models.

### B. Recipe-driven generation (next build step, NOT yet started)
Recipes are stored and browsable, but generation still uses the fixed
`workflows/*.json` templates. Next: when a recipe is selected, submit the
recipe's OWN stored graph (inject prompt/seed/steps into it) instead of a
template, and auto-install the recipe's custom node packs at pod launch.
Design note: the stored graph is already API-format and pruned, so submission
is direct; the existing parameter-injection logic in `ComfyClient` needs
generalizing to arbitrary graphs.

### C. Cleanup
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
- WebView2 blocks `navigator.clipboard` — use the pywebview ClipboardApi.
- Feedback lives in BOTH `model_tracking.json` AND the PNG's `feedback` tEXt
  chunk. `model_tracking._basename` must stay module-level.

## 5. Transfer sentence (for the user)

Read HANDOFF.md and AGENTS.md in the project root, then continue with the
pending modifications in HANDOFF.md section 3.

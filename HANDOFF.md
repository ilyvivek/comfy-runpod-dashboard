# HANDOFF — Comfy RunPod Dashboard

Written 2026-08-26 (twelfth handoff). Next chat: read `AGENTS.md` (auto-loaded)
plus this file, then continue with the pending work in Section 3.

## 1. Project summary

Native Windows desktop app (pywebview + FastAPI backend on port 8777) that
rents ephemeral RunPod GPU pods, runs image generation, and saves outputs
locally. Core guarantee: $0.00 idle cost. Full rules in `AGENTS.md` — do not
duplicate them here.

## 2. Current state

- Latest commit: `ad8229e` (pushed). Exe in `dist/` is STALE — NOT rebuilt
  from the uncommitted changes below.
- **UNCOMMITTED WORK (this session, NOT pushed, NOT built):** the user is
  pivoting away from ComfyUI because its cold boot takes ~3+ min (and the
  comfy-kitchen/comfy-aimdo pin took 8+ min). The decision (user-approved) is
  to REPLACE ComfyUI with a HuggingFace **diffusers** + tiny FastAPI server
  for ~60-90 s boots. Files changed/added:
  - `backend/diffusers_server.py` (NEW): pod-side diffusers server. Loads a
    single `.safetensors` checkpoint via `from_single_file` (SDXL or SD1.5),
    exposes `GET /health`, `GET /progress`, `POST /generate` (returns base64
    PNG). Listens on 0.0.0.0:8188. **NOT yet wired into the bootstrap.**
  - `backend/runpod_manager.py`: added `_diffusers_server_source()` helper
    (mirrors `_pod_status_helper_source`); changed ComfyUI pin to pre-kitchen
    commit `236b9e211d4`; health check + model probe now use fresh per-call
    httpx clients (the shared module-level client silently failed); added
    dynamic boot budget (60 s base + download time, capped 900 s); added
    `*** COMFYUI FULLY BOOTED ***` log marker; added `_estimate_total_download_mb()`.
  - `backend/pod_status_helper.py`: added `/dllog` (aria2c download log) and
    `/alllogs` (concatenates bootstrap + comfyui + all dl logs) endpoints.
  - `scripts/e2e_test.py`: added real-time live logger (`_live_logger`),
    `/dllog` + `/alllogs` in the dump, raised readiness timeout to 900 s so the
    dynamic budget is the effective cap.
  - `scripts/probe_civitai_collections.py` + `scripts/probe_civitai_collection_raw.py`
    (TEMP, delete after use): Civitai collections compatibility check.
  - `scripts/civitai_compat_report.txt` (TEMP, delete after use): report output.
- **Civitai collections compatibility check (IN PROGRESS):** the user wants to
  know which models/LoRAs in their Civitai collections are diffusers-compatible
  before committing to the rewrite. `GET /api/v1/collections` returns 100
  collections, but `GET /api/v1/collections/{id}` returns ONLY collection
  metadata (no `items` field), and `GET /api/v1/collections/{id}/items` returns
  404. The correct items endpoint is NOT yet found — this is the immediate
  blocker. (The Civitai API key is in the local `.env`; never paste it in chat.)

## 3. Pending work — the next chat does THIS FIRST

### A. Finish the Civitai collections compatibility check (blocker)
1. Find the correct Civitai API endpoint that lists a collection's items
   (models/LoRAs). The `/items` sub-route 404s. Check the Civitai OpenAPI spec
   (`https://civitai.com/api/v1/openapi.json` or the docs) for the real route.
   Possibly `GET /api/v1/collections/{id}/items` needs a different base, or
   items come from `GET /api/v1/models?collectionId=...`, or the collection
   `type` (Model vs Image) matters.
2. For each model/LoRA in the user's collections, read its `baseModel` and
   classify diffusers compatibility:
   - OK: SD 1.5, SD 1.4, SDXL 1.0, SDXL Turbo, SD 2.x, LCM variants
   - RISK: Pony, Illustrious, Flux, SD 3.x, Hunyuan, Other (custom archs)
3. Produce a clear list: every compatible model/LoRA and every incompatible one.
4. Report to the user BEFORE finishing the rewrite, so they can confirm the
   pivot is safe for their actual models.

### B. Finish the diffusers rewrite (user-approved direction)
1. Wire `diffusers_server.py` into the bootstrap in `runpod_manager.py`:
   - Embed its source (like `_pod_status_helper_source`) and write it to
     `/tmp/diffusers_server.py` on the pod.
   - `pip install diffusers` (free, runs on the pod GPU — NO extra cost).
   - Launch it with `--checkpoint <path> --pipeline sdxl|sd15` instead of
     launching ComfyUI. Keep the model download flow (aria2c) unchanged.
   - Determine pipeline type from the model's baseModel (SDXL vs SD1.5).
2. Create a `DiffusersClient` (backend) that POSTs to `/generate` and saves the
   returned base64 PNG to `outputs/YYYY-MM-DD/` (reuse the existing save logic
   from `comfy_client.download_outputs`).
3. Update `main.py` `/api/generate` to use `DiffusersClient` instead of
   `ComfyClient` (workflow injection, LoRA chain, /object_info probes all go
   away — diffusers takes prompt/negative/seed/steps/cfg directly).
4. Update `scripts/e2e_test.py` to verify the diffusers pipeline end-to-end in
   the isolated env: pod -> diffusers server ready -> generate -> image on disk
   -> terminate. Confirm a FAST boot (~60-90 s).
5. Update `scripts/build_exe.bat` to bundle `backend/diffusers_server.py` via
   `--add-data` (like pod_status_helper.py).
6. Rebuild the exe (`scripts\build_exe.bat`), commit, push.

### C. Cleanup
- Delete the TEMP probe scripts and the compat report once the check is done.
- `dist/dashboard.log` rotation at the next confirmed-good milestone.

## 4. Verified facts to keep (do not re-diagnose)

- RunPod deploy MUST use REST (`https://rest.runpod.io/v1/pods`); GraphQL
  mutation broken. Details in AGENTS.md 18.
- Port 8189/http MUST stay in BOTH template ports AND pod deploy body.
- aria2c needs `--file-allocation=none` and `--summary-interval=2`.
- ComfyUI /object_info lags freshly-written files — probes must retry.
- **ComfyUI cold boot is ~3 min even on the pre-kitchen pin** (clone + pip +
  model load). The comfy-kitchen/comfy-aimdo pin (5f0c4e18cb7e) took 8+ min.
  This is WHY the user is pivoting to diffusers.
- **Model download is FAST** (750 MiB/s at datacenter speed) — download is NOT
  the bottleneck; ComfyUI boot is.
- **The shared module-level httpx.AsyncClient in runpod_manager silently fails**
  against the pod proxy; fresh per-call clients work. Health check + model
  probe now use fresh clients.
- Civitai API: `GET /api/v1/collections` works (100 collections); collection
  items endpoint NOT yet found (see Section 3A).
- Civitai model `baseModel` is the key signal for diffusers compatibility.
- WebView2 blocks `navigator.clipboard` — use the pywebview ClipboardApi.
- Feedback lives in BOTH `model_tracking.json` AND the PNG's `feedback` tEXt
  chunk.
- `model_tracking._basename` must stay module-level.

## 5. Transfer sentence (for the user)

Read HANDOFF.md and AGENTS.md in the project root, then continue with the
pending modifications in HANDOFF.md section 3.

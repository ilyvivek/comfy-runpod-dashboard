# HANDOFF — Comfy RunPod Dashboard

Written 2026-08-26 (thirteenth handoff). Next chat: read `AGENTS.md` (auto-loaded)
plus this file, then continue with the pending work in Section 3.

## 1. Project summary

Native Windows desktop app (pywebview + FastAPI backend on port 8777) that
rents ephemeral RunPod GPU pods, runs ComfyUI image generation, and saves
outputs locally. Core guarantee: $0.00 idle cost. Full rules in `AGENTS.md` —
do not duplicate them here.

## 2. Current state

- Latest commit: `855a2e6` (pushed). Exe in `dist/` REBUILT from this commit.
- **ComfyUI RESTORED to the last known-good state (user priority, 2026-08-26).**
  The user confirmed generation was working at 4pm on 8/25. Git timestamps
  pinpointed that as commit `542e197`. The two things that broke ComfyUI after
  that were:
  1. `ad8229e` — introduced a PINNED ComfyUI commit `5f0c4e18cb7e` that pulled
     in comfy-kitchen + comfy-aimdo (8+ min boots).
  2. `791d24b` — the unfinished diffusers pivot.
  The surgical fix (commit `29a49b1`) restored the working bootstrap
  (`git clone --depth 1`, no pin) in `backend/runpod_manager.py`, deleted
  `backend/diffusers_server.py` and its `_diffusers_server_source()` helper,
  and removed the TEMP Civitai collections probe scripts + compat report.
  The AI assistant features (guidelines system, feedback learning) and the
  fresh-per-call httpx health-check fix were KEPT — they were not part of the
  breakage.
- **The diffusers pivot is ABANDONED** (user reversed it). Do NOT re-introduce
  it unless the user explicitly asks again.
- **FULL AI PLAN GENERATION RESTORED (commit `855a2e6`, 2026-08-26).** The
  two-phase plan split (introduced in `3abcc44`) truncated the AI's plan at
  `browse_models`. Restored the single full plan that runs all the way to
  `generate`: set_prompt → set_negative_prompt → browse_models → add_model →
  set_gpu → launch_pod → generate. The frontend already executes full plans
  (pauses at browse_models for the pick, skips placeholder add_model steps),
  so only `backend/assistant.py` instructions changed.

## 3. Pending work — the next chat does THIS FIRST

### A. Verify the restored ComfyUI with a REAL pod run (user's explicit priority)
The code is restored and the exe is rebuilt, but the user has NOT yet confirmed
generation works end-to-end. Run a real pod and confirm:
1. Pod boots and ComfyUI comes online (health check HTTP 200).
2. A queued model downloads and ComfyUI sees it.
3. Generation produces an image saved to `outputs/YYYY-MM-DD/`.
4. Pod terminates on session end ($0 idle cost).
If any step fails, the returned data should be enough to diagnose without a
round-trip.

### B. Build the local "Recipe Library" database (user request, 2026-08-26)
The user wants a MANUAL database of generation recipes that the AI reads from
INSTEAD of searching the Civitai API. Design agreed so far:
- Each recipe stores: resource names (often multiple), resource type
  (checkpoint / LoRA / upscaler / etc.), a download link for each resource,
  and the workflow (ComfyUI API format).
- The AI pools all saved recipes to pick the best model/settings for a prompt.
- The AI must be restricted to read ONLY from this local library, never from
  the Civitai search API.
- **Blind spot to solve:** a recipe gives a model NAME but not a working
  download link. civitai.red blocks automated access (Cloudflare "Just a
  moment..." wall — verified live 2026-08-26), so the app cannot fetch files
  from there. Each recipe needs a download link the user provides (civitai.com
  or HuggingFace). Also record the base model (SDXL vs SD1.5) so the right
  pipeline is used.
- Design decision needed: exact storage format (JSON file next to the exe,
  like `model_tracking.json`), the UI for adding/editing recipes, and how the
  AI is told to use only the library.

### C. Cleanup
- `dist/dashboard.log` rotation at the next confirmed-good milestone.

## 4. Verified facts to keep (do not re-diagnose)

- RunPod deploy MUST use REST (`https://rest.runpod.io/v1/pods`); GraphQL
  mutation broken. Details in AGENTS.md 18.
- Port 8189/http MUST stay in BOTH template ports AND pod deploy body.
- aria2c needs `--file-allocation=none` and `--summary-interval=2`.
- ComfyUI /object_info lags freshly-written files — probes must retry.
- **The shared module-level httpx.AsyncClient in runpod_manager silently fails**
  against the pod proxy; fresh per-call clients work. Health check + model
  probe use fresh clients.
- **ComfyUI bootstrap is `git clone --depth 1` (no pin)** — this is the
  restored working state. Do NOT re-add a pin without a real pod test.
- **civitai.red is behind Cloudflare** ("Just a moment..." 403 for automated
  requests). The app cannot scrape it. civitai.com image API returns
  `meta: null` (no generation recipe) for all images. So recipes must be
  entered manually by the user.
- WebView2 blocks `navigator.clipboard` — use the pywebview ClipboardApi.
- Feedback lives in BOTH `model_tracking.json` AND the PNG's `feedback` tEXt
  chunk.
- `model_tracking._basename` must stay module-level.

## 5. Transfer sentence (for the user)

Read HANDOFF.md and AGENTS.md in the project root, then continue with the
pending modifications in HANDOFF.md section 3.

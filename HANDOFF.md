# HANDOFF — Comfy RunPod Dashboard

Written 2026-08-26 (fourteenth handoff). Next chat: read `AGENTS.md` (auto-loaded)
plus this file, then continue with the pending work in Section 3.

## 1. Project summary

Native Windows desktop app (pywebview + FastAPI backend on port 8777) that
rents ephemeral RunPod GPU pods, runs ComfyUI image generation, and saves
outputs locally. Core guarantee: $0.00 idle cost. Full rules in `AGENTS.md` —
do not duplicate them here.

## 2. Current state

- Latest commit: `670f3f3` (pushed). Exe in `dist/` REBUILT from this commit.
- **FALSE- TIMEOUT BUG FIXED (commit `670f3f3`, 2026-08-26, pending user
  verification).** `wait_until_comfy_ready` in `backend/runpod_manager.py` was
  missing `return True` in its SUCCESS branch (`if reachable and count:`).
  Live evidence in `dist/dashboard.log` (00:27:07–00:27:32): the loop logged
  "COMFYUI FULLY BOOTED" + "Boot stage 4/4" FOUR times (50 s, 57 s, 63 s, 70 s),
  fell through each time, hit the 71 s dynamic budget, and reported a false
  "ComfyUI did NOT become ready within 71 seconds". Generation still worked
  because `comfy_ready` was already True and the pod was never terminated.
  Fix: `return True` immediately after the stage-4 emit. The exe was rebuilt.
- ComfyUI was previously restored to the last known-good state (commit
  `29a49b1`): bootstrap is `git clone --depth 1` (no pin), diffusers pivot
  ABANDONED. Full AI plan generation restored in `855a2e6`.

## 3. Pending work — the next chat does THIS FIRST

### A. Verify the false-timeout fix with a REAL pod run (user priority)
The fix is built into the exe but NOT yet user-verified. Run a real pod and
confirm:
1. Boot shows "COMFYUI FULLY BOOTED" ONCE and the dashboard shows ready —
   with NO "did NOT become ready" error afterwards.
2. Generation produces an image saved to `outputs/YYYY-MM-DD/`.
3. Pod terminates on session end ($0 idle cost).

### B. Build the local "Recipe Library" database (user request, 2026-08-26)
**PNG metadata verification is DONE (2026-08-26).** A civitai-red PNG
(`citivai-red-downloads/26-08-10_0252_krea2ksam_00001-vv_.png`, gitignored)
was fully parsed with the existing `backend/image_metadata.py` reader. EVERY
detail civitai red shows is present in the PNG: all 6 resources (checkpoint +
5 LoRAs with exact filenames, strengths, on/off states), full prompt, negative
prompt, seed/steps/cfg/sampler/scheduler/denoise, and the exact node count
(61). The PNG contains MORE: download URLs for the Comfy-Org base models (in
the `workflow` chunk's `properties.models`), the full executable API graph
(`prompt` chunk), and the wildcard prompt template.
**The ONLY gap: civitai-hosted LoRAs have filenames but NO download URLs in
the PNG** (only HuggingFace base models carry URLs). Those links must come
from the civitai page or be resolved by name via the Civitai API later.
**Design decision is STILL OPEN — the user explicitly said "don't make a
decision on how we should process this data yet".** The sample recipe is a
complex Krea-2/LTX/SAM3 workflow needing custom nodes the app doesn't install;
how to handle such recipes (store as-is + install nodes / adapt to standard
workflow / reject) is undecided. Ask the user before building anything.
Agreed so far: recipes are entered manually; the AI reads ONLY from the local
library (never Civitai search); the AI must NEVER write/modify recipes
(read-only, at least for now); storage next to the exe like
`model_tracking.json`; record base model (SDXL/SD1.5/etc.).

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
- **ComfyUI bootstrap is `git clone --depth 1` (no pin)** — do NOT re-add a
  pin without a real pod test.
- **civitai.red is behind Cloudflare** for automated access, but images
  DOWNLOADED from it (by the user, in a browser) carry full ComfyUI metadata
  in `prompt` + `workflow` tEXt chunks — readable with the existing
  `backend/image_metadata.py` (`_read_png_text_chunks`). Download URLs for
  base models live in the `workflow` chunk under each loader node's
  `properties.models` (`name`, `url`, `directory`). Civitai-hosted LoRA
  filenames appear in `Power Lora Loader (rgthree)` widgets_values with
  `on`/`strength` per entry, but WITHOUT URLs.
- WebView2 blocks `navigator.clipboard` — use the pywebview ClipboardApi.
- Feedback lives in BOTH `model_tracking.json` AND the PNG's `feedback` tEXt
  chunk.
- `model_tracking._basename` must stay module-level.

## 5. Transfer sentence (for the user)

Read HANDOFF.md and AGENTS.md in the project root, then continue with the
pending modifications in HANDOFF.md section 3.

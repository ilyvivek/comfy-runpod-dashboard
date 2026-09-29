# Generation Speed Plan (2026-09-29)

**User request:** maximize generation speed. Find which steps take the longest and how to
make them faster — specifically (1) connecting to and launching a pod, (2) launching
ComfyUI and submitting a workflow, (3) the actual generation.

**Method:** measured the most recent full run in `dist/dashboard.log`
(2026-09-28 22:29, prompt `create image`, GPU A40, 6 models ~19 GB) plus the 15:23/15:26
runs, and read the responsible code paths.

---

## 1. Measured timing — the 22:29 run (prompt -> image)

| # | Phase | Duration | Where it happens |
|---|-------|----------|------------------|
| 1 | AI deliberation (4 fetch rounds) | **18 s** | OpenRouter (deepseek-v4.1-flash) |
| 2 | Plan execution (2 prompt steps + 6 add_model + build_workflow) | **7 s** | app (agent_loop) |
| 3 | launch_pod -> ephemeral template created | **5 s** | app + RunPod templates API |
| 4 | template created -> "stage 1" emitted | **5 s** | app (unexplained gap) |
| 5 | URL re-resolution + size HEADs | **4 s** | app (runpod_manager) |
| 6 | Deploy ladder (4 attempts, 3 sold out) | **5 s** | RunPod REST |
| 7 | Pod created -> RUNNING | **3 s** | RunPod |
| 8 | Container start (RUNNING -> bootstrap reporter live) | **26 s** | RunPod (image pull + init) |
| 9 | Model downloads (~19 GB) | **49 s** | pod (node network speed) |
| 10 | Launching ComfyUI -> booted | **12 s** | pod |
| 11 | ComfyUI ready -> Generate requested | **2 s** | app (queue worker) |
| 12 | Generate -> workflow submitted | **4 s** | app + ComfyUI |
| 13 | submitted -> progress stream connected | **2 s** | app + ComfyUI |
| 14 | stream connected -> step 1 (model load into VRAM) | **14 s** | pod (ComfyUI) |
| 15 | 8 sampling steps | **~10 s** | pod (GPU) |
| 16 | decode + save + download image | **~5 s** | pod + app |
| | **TOTAL** | **~2 m 57 s** | |

### The three biggest blocks
1. **Model downloads — 49 s (28%)** — pod-side, node-network dependent.
2. **Container start — 26 s (15%)** — RunPod-side image pull + container init.
3. **App-side launch prep — ~21 s (12%)** — steps 2-6 above (plan execution, template,
   URL resolution, HEADs, ladder).

AI deliberation is now only 18 s (deepseek is fast) — it is no longer the bottleneck.
Generation itself (model load 14 s + sampling 10 s) is ~24 s.

---

## 2. Levers, grouped by the user's three questions

### A. Connect to and launch a pod faster (~21 s app-side, the most fixable)

- **A1. Double URL resolution (~3-4 s).** The bootstrap generator resolves every model URL
  (`Resolved HuggingFace URL for <file>`), then the size-HEAD pass resolves the SAME URLs
  AGAIN (`Resolved HuggingFace URL: <url> -> <url>`). Resolve once and reuse the result.
- **A2. Size HEADs (~4 s).** All 6 models logged `has NO stored size_mb`, so 6 HEADs ran
  before the pod was created. The recipe library ALREADY has a `size_mb` field
  ([`backend/recipe_library.py:1113`](../backend/recipe_library.py:1113)) — it is just not
  populated. Persist the HEADed size back into the library so future launches skip the HEAD
  entirely (and disk sizing becomes exact).
- **A3. The 5 s gap between "template created" and "stage 1"** — needs a code read to find
  the serial await (candidate: template-creation retry/verify or a synchronous disk-sizing
  step). Investigate.
- **A4. Deploy ladder (~5 s).** 3 of 4 attempts were rejected (sold out). Availability is
  per-minute and the ladder is already cheapest-first — little to gain, but the ladder could
  start from the most-recently-available pair.

### B. Launching ComfyUI and submitting a workflow

- **B1. Container start (26 s)** — RunPod-side. The pre-built (baked) image skips the
  ComfyUI clone + pip install, but session 92 found it FREEZES (disk sizing) and session 54
  found it not faster (node cold-start dominates). Worth RE-TESTING now that the disk-sizing
  fix landed — the toggle is currently OFF.
- **B2. Model downloads (49 s)** — the dominant cost. The baked image can carry Tier-2
  models (1-10 GB, e.g. the 5 GB text encoder) but the 12.5 GB krea2 diffusion model exceeds
  the GHCR 10 GB layer cap. Realistically limited; node speed dominates.
- **B3. ComfyUI ready -> submit (6 s)** — the queue worker's `_ensure_models` settle wait +
  the pre-submission model check. Could be trimmed (the models are already visible).

### C. Actual generation

- **C1. Model load into VRAM (14 s)** — ComfyUI loads the 12.5 GB UNET + 5 GB text encoder
  on the FIRST execution. Unavoidable per pod, but a MULTI-JOB queue pays it only once
  (subsequent jobs reuse the loaded models). Could be pre-warmed by submitting a tiny warmup
  workflow right after ComfyUI is ready (overlaps the ready->submit gap) at a small GPU cost.
- **C2. Sampling (10 s for 8 steps)** — already fast on A40; GPU-dependent.

---

## 3. Proposed changes (prioritized, all app-side unless noted)

1. **A2 — persist model sizes** into the recipe library after the first HEAD (removes the
   HEAD pass on every later launch; also makes disk sizing exact). Highest value / lowest risk.
2. **A1 — resolve each model URL once** and reuse it for the bootstrap + the size pass.
3. **A3 — investigate and remove the 5 s template->stage-1 gap.**
4. **B3 — trim the ready->submit path** (skip the settle wait when the models are already
   visible; the pre-submission check is already fast).
5. **B1 — re-test the baked image** (toggle ON) now that the disk-sizing fix landed; if it
   boots cleanly and faster, recommend it.
6. **C1 — optional warmup** to overlap the first model load with the ready->submit gap.

## 4. Out of scope / mandates
- NO persistent volumes ($0-idle, AGENTS.md §5).
- NO stall-threshold changes (AGENTS.md §5a).
- NO AI-behavior guards (AGENTS.md §21) — the AI deliberation is already fast.
- All testing by the USER in the app (AGENTS.md §8a).

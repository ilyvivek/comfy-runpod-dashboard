# HANDOFF — Comfy RunPod Dashboard

Written 2026-08-25 (seventh handoff) at user request ("New chat"). Next chat:
read `AGENTS.md` (auto-loaded) plus this file, then VERIFY the pending tests in
Section 3 FIRST — the user wants new features/fixes tested before anything else
is built.

## 1. Project summary

Native Windows desktop app (pywebview + FastAPI backend on port 8777) that
rents ephemeral RunPod GPU pods, runs ComfyUI on them, generates images, and
saves outputs locally. Core guarantee: $0.00 idle cost. Full rules in
`AGENTS.md` — do not duplicate them here.

## 2. Current state

- Latest commit: `a1138fe` (pushed). Exe in `dist/` REBUILT from it.
- This session diagnosed and FIXED the download/launch loop (user's explicit
  priority — "why did it download models multiple times? why did ComfyUI never
  become ready?"). Root causes, all confirmed from `dist/dashboard.log`:
  - **Double-pod race (02:57):** two pods created seconds apart
    (`h10pkazoly1m4a` + `2xg3a24wa5r4yv`), each ran its own bootstrap → every
    model downloaded twice. The single-flight guard (`_creating` set before any
    await in `create_pod`) was ALREADY in source but the exe was a STALE build
    without it. Fix = rebuild the exe (no code change needed).
  - **Failed downloads did not abort:** the bootstrap only warned and kept
    going, so ComfyUI launched with a missing model and the health check looped
    on 502. FIXED: bootstrap now `exit 1` if a model's dest is missing or has a
    `.aria2` control file, printing the last 20 log lines
    ([`runpod_manager.py`](backend/runpod_manager.py:390)).
  - **False boot loop in UI:** the pod-side status reporter could regress its
    stage label. FIXED: `pod_status_helper.py` now enforces a monotonic stage
    order (Preparing → Downloading ComfyUI → Downloading models → Installing
    custom nodes → Launching ComfyUI), never regressing.
  - **Stale Civitai auth:** the old exe sent `Authorization: Bearer` to
    presigned R2 URLs (broke S3 auth, silently failed Civitai downloads). The
    fix was in source but not in the build. Rebuild ships it.
- Knowledge file [`backend/assistant_knowledge.md`](backend/assistant_knowledge.md)
  updated with the abort-on-failed-download, single-flight guard, and monotonic
  stage facts.

## 3. Pending work — the next chat does THIS FIRST

### A. Verify the download/launch-loop fixes with a REAL pod run (user's priority)
1. Launch a pod with a model → Live Progress advances forward ONLY
   (Downloading ComfyUI → Downloading models → Installing custom nodes →
   Launching ComfyUI → "ComfyUI is UP"). No stage ever jumps backward.
2. Confirm only ONE pod is created per launch (log shows one "Pod created"
   line, never two at the same timestamp — the 02:57 double-pod must not recur).
3. Confirm a successful download → generation works (image saves to `outputs/`).
4. (Optional, hard to force) a failed download now logs
   "FATAL: download failed ... aborting" and the pod terminates instead of
   looping.

### B. Still-unverified features from the previous handoff (need a live run)
- **Post-launch downloads** (`POST /api/models/download` → `download_models_live`
  → pod helper `/download`): NEVER exercised against a real pod. Launch with
  few/no models, add a model while running, confirm the file lands in
  `/ComfyUI/models/<type>/` and ComfyUI sees it.
- **Prereq gates** (frontend `directPrereqs()`): approve a plan without GPU →
  stops at launch listing missing items; generate without prompt → blocked.
- **Auto-recovery**: force a generation error → assistant panel auto-posts a
  diagnosis + fix plan.
- **Duplicate-model-row skip** (log: "Skipped duplicate model row").

### C. Carried-over watch items
- Assistant model (paid deepseek/deepseek-v4-flash-0731) STILL emitted
  invalid-JSON plans this session (10:16, 11:44). If it recurs, revisit a paid
  fallback or stronger JSON repair.
- `dist/dashboard.log` rotation at next confirmed-good milestone (it is large).
- Resolution control (SDXL up to ~2048) OFFERED, not approved.
- Video generation: user said NOT yet. Custom workflow import / LoRA training:
  future work.

## 4. Verified facts to keep (do not re-diagnose)

- RunPod deploy MUST use REST (`https://rest.runpod.io/v1/pods`); GraphQL
  mutation broken (bogus SUPPLY_CONSTRAINT). Details in AGENTS.md 18.
- Presigned Civitai/R2 URLs: NO Authorization header (see AGENTS.md 18).
- Port 8189/http MUST stay in BOTH template ports AND pod deploy body.
- aria2c needs `--file-allocation=none` (progress = file growth) and
  `--summary-interval=2`; its console output is block-buffered when redirected.
- ComfyUI /object_info lags freshly-written files — probes must retry.
- GPU ladder verified live walking DOWN on rejection ($0.19 → $0.13).
- Every fresh pod restarts ComfyUI output numbering at _00001_.
- HuggingFace search needs `full=true`.
- Pod race lesson: any guard must be set BEFORE the first await.
- RunPod exposes NO console logs via API — the port-8189 reporter is the only
  window into pod setup.
- The `.safetensors` seen in R2 URLs (e.g. `excursionXLBolt.Ltlf.safetensors`)
  is the R2 object's internal name; the bootstrap `-o` flag overrides it to the
  clean filename, so dest and watcher always agree — NOT a bug.

## 5. Transfer sentence (for the user)

Read HANDOFF.md and AGENTS.md in the project root, then continue with the
pending modifications in HANDOFF.md section 3.

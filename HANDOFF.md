# HANDOFF — Comfy RunPod Dashboard

Written 2026-08-25 (tenth handoff). Next chat: read `AGENTS.md` (auto-loaded)
plus this file, then continue with the pending work in Section 3.

## 1. Project summary

Native Windows desktop app (pywebview + FastAPI backend on port 8777) that
rents ephemeral RunPod GPU pods, runs ComfyUI on them, generates images, and
saves outputs locally. Core guarantee: $0.00 idle cost. Full rules in
`AGENTS.md` — do not duplicate them here.

## 2. Current state

- Latest commit: pushed (see git log). Exe in `dist/` REBUILT from it.
- This session implemented (all code changes verified to compile; PNG metadata
  round-trip tested):
  - **Generation "Submitting workflow" freeze FIXED.** The backend was waiting
    up to 60s for ComfyUI's `/object_info` scan even though the queued
    checkpoint was already on the pod (bootstrap guarantees it — aborts on
    download failure). Now uses the queued filename IMMEDIATELY and skips the
    scan. The 60s scan is only used when NO checkpoint was queued (pod launched
    with 0 models, or model added post-launch). Also guards against a bare
    Civitai version id (e.g. `1041855`) being mistaken for a filename.
  - **Live submission status in frontend.** The "Submitting workflow..." label
    now cycles through "Checking models on the pod...", "Sending to ComfyUI...",
    "Still working — pod is preparing the image..." so it never looks frozen.
  - **Duplicate-model-row dedup FIXED.** `addModelRow()` now compares by BOTH
    URL and resolved filename, so a row added by URL and another by the same
    resolved filename are caught. The log showed `realiaPhotorealistic_v30NewWay.safetensors`
    downloaded twice at 1945 MB then 8585 MB — now the second is skipped with
    "Skipped duplicate model row" log.
  - **Knowledge file updated.** `backend/assistant_knowledge.md` documents the
    new checkpoint-resolution behavior.
  - **Log rotation rule strengthened.** `AGENTS.md` now says: **MUST clear/rotate
    the log after a confirmed fix or at a clearly labeled milestone** (was
    "conservatively clear/rotate").
  - Exe rebuilt and pushed.

## 3. Pending work — the next chat does THIS FIRST

### A. Verify the new fixes with a REAL run (user's priority)
1. **Clipboard:** select text in a field and press Ctrl+C, then Ctrl+V into
   another field → it copies/pastes. Also test the assistant "⧉ Copy" button.
2. **AI status:** send a message to the assistant → the "Thinking..." label
   shows live progress (e.g. "attempt 2/3") instead of a frozen wait; if the
   AI service is slow/errors, a clear error appears instead of a silent hang.
3. **Feedback re-open:** rate an image, close the form, then click "★ Rate"
   again on the same image → the form pre-fills your previous ratings and note.
4. **collect_feedback image:** have the AI open the rating form for a generated
   image → the image now displays (dated URL resolved correctly).
5. **Correlation visibility:** after rating, ask the assistant "what do you
   know about what I like?" → it should reference the recipe→feedback
   correlations (model/GPU/workflow/LoRA + ratings).

### B. Still-unverified features from the previous handoff (need a live run)
- **Post-launch downloads** (`POST /api/models/download` → `download_models_live`
  → pod helper `/download`): NEVER exercised against a real pod.
- **Prereq gates** (frontend `directPrereqs()`): approve a plan without GPU →
  stops at launch listing missing items; generate without prompt → blocked.
- **Auto-recovery**: force a generation error → assistant panel auto-posts a
  diagnosis + fix plan.
- **Duplicate-model-row skip** (log: "Skipped duplicate model row").

### C. Carried-over watch items
- Assistant model (paid deepseek/deepseek-v4-flash-0731) STILL emitted
  invalid-JSON plans this session. If it recurs, revisit a paid fallback or
  stronger JSON repair.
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
- The `.safetensors` seen in R2 URLs is the R2 object's internal name; the
  bootstrap `-o` flag overrides it to the clean filename — NOT a bug.
- **WebView2 blocks `navigator.clipboard`** — the app must use the pywebview
  `ClipboardApi` bridge (or `execCommand` fallback) for copy/paste.
- **Feedback is stored in BOTH `model_tracking.json` AND the PNG's `feedback`
  tEXt chunk** so image+recipe+feedback stay together.

## 5. Transfer sentence (for the user)

Read HANDOFF.md and AGENTS.md in the project root, then continue with the
pending modifications in HANDOFF.md section 3.

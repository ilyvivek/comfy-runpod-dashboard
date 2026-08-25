# HANDOFF — Comfy RunPod Dashboard

Written 2026-08-25 at the end of a long session. The next chat should read
`AGENTS.md` (auto-loaded) plus this file, then continue with Section 3.

## 1. Project summary

Native Windows desktop app (pywebview + FastAPI backend on port 8777) that
rents ephemeral RunPod GPU pods, runs ComfyUI on them, generates images, and
saves outputs locally. Core guarantee: $0.00 idle cost. Full rules and
conventions live in `AGENTS.md` — do not duplicate them here.

## 2. Current state

- **Pod launch is FIXED and user-verified** (REST deploy; see AGENTS.md
  Section 18 — do not re-diagnose).
- Two successful end-to-end image generations via the AI assistant.
- Session of 2026-08-25 implemented HANDOFF items A–E plus two watch-item
  fixes (details below). All unit-verified locally; awaiting USER VERIFICATION
  in the running app. Latest commit contains all of it.

## 3. Work status

### DONE 2026-08-25 (implemented + verified by tests; pending user verification)
- **A. Boot staged progress** — `boot_stage` websocket events (1 template
  created → 2 pod RUNNING → 3 ComfyUI online → 4 models confirmed via
  `/api/object_info/checkpoints`) emitted from `runpod_manager.create_pod` /
  `wait_until_comfy_ready` via an `on_boot` callback wired in `main.py`;
  four-step glassmorphic checklist added to the Live Progress card
  (`index.html` / `style.css` / `app.js`). `PodState.comfy_ready` added.
- **B. UI fixes** — resize lag root cause was `.layout { transition:
  margin-right .35s }`; now frozen while dragging (`body.resizing`). Handle
  double-click resets `--ai-width` to 510 px.
- **C. Assistant real-time awareness** — root logger ring buffer (last ~80
  lines) attached at server startup; snapshot now includes last 50 log lines,
  outputs count + latest file, ComfyUI readiness. New secret-free
  `GET /api/debug/state`. ALSO FIXED: the old GPU-catalog call used
  `run_until_complete` inside the running loop (could never work) — snapshot
  is now async and awaits it properly.
- **D. Assistant JSON robustness** — `_repair_actions_json` strips fences and
  uses `raw_decode` (fixes "Extra data" errors); on unrepairable blocks the
  model is asked ONCE to resend valid JSON before giving up.
- **E. Generation logging** — one INFO line per generate request with
  workflow, prompt/negative (≤200 chars), seed, steps, cfg, sampler,
  scheduler.
- **Watch item fixed:** sampler "step 0 of 0" — ComfyUI progress frames carry
  `value`/`max`, not `step`/`max_step` (fixed in comfy_client AND frontend).

### DONE later 2026-08-25 (gallery overwrite + assistant image history)
- **Diagnosed live:** every fresh pod restarts ComfyUI's file counter at
  _00001_, so same-day sessions COLLIDED on filenames and silently overwrote
  older images; the gallery then showed stale cached bytes for the re-used
  URL. Evidence in dist/dashboard.log (22:14 save overwrote the 21:59 file).
- **Fixed:** unique local names `HHMMSS_<prompt-id-prefix>_<original>.png`
  (comfy_client.download_outputs); gallery URLs cache-busted with mtime.
- **New:** backend/image_metadata.py reads the generation recipe ComfyUI
  embeds INSIDE every PNG (verified against real outputs: prompt, negative,
  model, seed, steps, cfg, sampler all recovered). Exposed at
  GET /api/outputs/metadata, and the last ~5 generations' full recipes are in
  the assistant's live snapshot — it can now answer "what prompt made that?".
- **Exe REBUILT** from this code (dist\ComfyRunPodDashboard.exe) — earlier
  user reports of missing resize fix / boot stages were the STALE exe.
  NOTE: the overwritten 21:59 image is unrecoverable.

### F. AI video generation feature (user-approved direction) — NEXT
- Goal: generate videos (image-to-video and/or text-to-video) alongside
  images. "All levels": workflows, settings UI, model selection, assistant,
  reference manual.
- Plan (verify model/workflow specifics live before hardcoding — AGENTS.md
  Section 13):
  1. Probe ComfyUI's `/api/object_info` on a LIVE pod to confirm which video
     nodes/model files exist before writing any template.
  2. Add a video workflow template in `workflows/` (API format), e.g. a
     WAN-style image-to-video graph.
  3. Extend the model picker with video model types (`diffusion_models`,
     `text_encoders`, `vae` folders already exist in ComfyUI).
  4. Outputs: extend `backend/comfy_client.py` output download + gallery +
     preview to handle `.mp4`/`.webp` (gallery already renders `<video>`).
  5. Settings: add video params (frames/length, fps, motion strength) to the
     settings panel and `GenerateRequest`.
  6. Update `backend/assistant_knowledge.md` (AGENTS.md Section 11 mandate)
     and give the assistant actions for video generation.
  7. VRAM note: video models need more VRAM — the ladder's VRAM filter must
     account for the video model's requirement.

## 4. Watch items / open questions

- Free OpenRouter model sometimes emits malformed action JSON — now repaired/
  retried (item D). If it keeps misbehaving otherwise, discuss a paid
  fallback model with the user (OpenRouter key is the user's).
- The user's $10 balance: pod sessions cost ~$0.05 — no urgency, but the
  dashboard has no balance display (API limitation, by design links to billing).
- `dist/dashboard.log` is long; safe to rotate once items A–E are
  user-verified (nothing unresolved in it as of this handoff).

## 5. Transfer sentence (for the user)

Read HANDOFF.md and AGENTS.md in the project root, then continue with the
pending modifications in HANDOFF.md section 3.

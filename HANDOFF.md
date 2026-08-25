# HANDOFF — Comfy RunPod Dashboard

Written 2026-08-25 at the end of a long session. The next chat should read
`AGENTS.md` (auto-loaded) plus this file, then continue with Section 3.

## 1. Project summary

Native Windows desktop app (pywebview + FastAPI backend on port 8777) that
rents ephemeral RunPod GPU pods, runs ComfyUI on them, generates images, and
saves outputs locally. Core guarantee: $0.00 idle cost. Full rules and
conventions live in `AGENTS.md` — do not duplicate them here.

## 2. Current state (all verified working)

- Latest commit: `997eb2a` (pushed to `main`). Exe in `dist/` is built from it.
- **Pod launch is FIXED and user-verified.** Root cause was RunPod's GraphQL
  `podFindAndDeployOnDemand` mutation being broken server-side (bogus
  `SUPPLY_CONSTRAINT` on every request). The app now deploys via REST
  `POST https://rest.runpod.io/v1/pods`. Details recorded in `AGENTS.md`
  Section 18 — do not re-diagnose.
- Bootstrap now clones ComfyUI itself (base image does not ship it) —
  verified: ComfyUI came up in 72 s on an A5000.
- Global cheapest-first deploy ladder across Community+Secure is live
  (user's picked GPU first). Verified in logs: picked $0.27 A5000 when
  available, correctly walked to $0.44 A40 when the cheaper tiers sold out.
- Two successful end-to-end image generations via the AI assistant
  (pod `5lidf3abhudkn8`, outputs `ComfyRunPod_00001_.png` / `_00002_.png`).
- AI reference manual (`backend/assistant_knowledge.md`) was synced to all of
  the above in the same session (new standing rule in AGENTS.md Section 11).

## 3. Pending work — the next chat implements THIS

### A. Pod initialization progress in the Live progress panel
- User wants visible progress while the pod boots (template → pod running →
  ComfyUI installing → model downloading → ready).
- RunPod's REST API does NOT stream pod console logs (verify before building —
  probe for any logs endpoint; do not invent one). Feasible fallback: staged
  progress broadcast over the existing `/api/ws/progress` websocket:
  stage 1 template created, stage 2 pod RUNNING, stage 3 health check
  responding (ComfyUI up), stage 4 model file present (can be probed via
  ComfyUI's `/api/object_info` model list once up). Show as a staged progress
  bar in the Live progress panel (match glassmorphic style, `frontend/style.css`).

### B. UI fixes (frontend/app.js + style.css)
- Dragging the AI-panel width handle updates the top panel instantly but the
  two lower panels lag — find the layout path (likely CSS grid/flex with a
  transition or JS-driven width on the wrong element) and make all panels
  resize in the same frame.
- Double-clicking the resize handle must reset the AI panel to its default
  width.

### C. Assistant real-time awareness
- Give the assistant live app state in every chat: recent log lines (tail,
  e.g. last 50), pod state (`runpod_manager.state.to_dict()`), ComfyUI
  readiness, current settings, outputs count. Build a richer state snapshot in
  `backend/assistant.py` (it already builds a 20-line snapshot — extend it)
  and/or add a `GET /api/debug/state` endpoint it reads. Keep secrets out
  (AGENTS.md Section 15).

### D. Assistant JSON robustness (bug found in logs)
- Log line: `Proposed actions block was invalid JSON (Extra data: line 1
  column 1092) — ignoring it` — the model emitted malformed/truncated JSON and
  the app dropped the actions (this is what broke the explicit-prompt request,
  NOT content moderation). Fix in `backend/assistant.py`: attempt JSON repair
  (truncate to last `]`/`}`, strip markdown fences) and retry the model once
  with a "your JSON was invalid" nudge before giving up.

### E. Generation logging detail
- Logs currently omit the actual prompt/settings used per generation. Add one
  INFO line per generation in `backend/main.py` (generate endpoint) with
  prompt (truncate ~200 chars), negative, seed, steps, cfg, sampler, workflow
  name — enough to debug quality issues from logs alone.

### F. AI video generation feature (user-approved direction)
- Goal: generate videos (image-to-video and/or text-to-video) alongside
  images. "All levels": workflows, settings UI, model selection, assistant,
  reference manual.
- Plan (verify model/workflow specifics live before hardcoding — AGENTS.md
  Section 13):
  1. Add a video workflow template in `workflows/` (API format), e.g. a
     WAN-style image-to-video graph. Probe ComfyUI's `/api/object_info` on a
     live pod to confirm which video nodes/model files exist before writing
     the template.
  2. Extend the model picker with video model types (e.g. `diffusion_models`,
     `text_encoders`, `vae` folders already exist in ComfyUI).
  3. Outputs: ComfyUI video nodes save `.mp4`/`.webp` — extend
     `backend/comfy_client.py` output download + `outputs/` gallery + UI
     preview to handle video files.
  4. Settings: add video params (frames/length, fps, motion strength) to the
     settings panel and `GenerateRequest`.
  5. Update `backend/assistant_knowledge.md` (AGENTS.md Section 11 mandate)
     and give the assistant actions for video generation.
  6. VRAM note: video models need more VRAM — the ladder's VRAM filter must
     account for the video model's requirement.

## 4. Watch items / open questions

- `Progress: step 0 of 0 (0%)` in logs — the SDXL sampler progress parsing is
  broken (max_step 0). Fix alongside feature A (same progress plumbing).
- Free OpenRouter model (`nvidia/nemotron-3-ultra-550b-a55b:free`) sometimes
  emits malformed action JSON (see D) and once returned an empty reply with
  actions. If it keeps misbehaving, discuss a paid fallback model with the
  user (money is read-only for RunPod, but OpenRouter key is the user's).
- The user's $10 balance: pod sessions cost ~$0.05 — no urgency, but the
  dashboard has no balance display (API limitation, by design links to billing).
- `dist/dashboard.log` is long; safe to rotate at the next confirmed-good
  milestone (nothing unresolved in it as of this handoff).

## 5. Transfer sentence (for the user)

Read HANDOFF.md and AGENTS.md in the project root, then continue with the
pending modifications in HANDOFF.md section 3.

# HANDOFF — Comfy RunPod Dashboard

Written 2026-08-25 (eleventh handoff). Next chat: read `AGENTS.md` (auto-loaded)
plus this file, then continue with the pending work in Section 3.

## 1. Project summary

Native Windows desktop app (pywebview + FastAPI backend on port 8777) that
rents ephemeral RunPod GPU pods, runs ComfyUI on them, generates images, and
saves outputs locally. Core guarantee: $0.00 idle cost. Full rules in
`AGENTS.md` — do not duplicate them here.

## 2. Current state

- Latest commit: pushed (see git log). Exe in `dist/` REBUILT from it.
- **AI-panel fixes (2026-08-25, second round):** `.assistant-messages` was
  missing `min-height: 0`, so once a conversation outgrew the panel the box
  expanded past it and scrolling died entirely (messages appeared fused).
  Fixed; auto-scroll now only follows the stream while the user is already
  near the bottom. Malformed edit_knowledge/edit_guidelines proposals
  (missing find/replace — seen live from a model JSON-retry) now render a
  clear "skipped" card instead of "undefined" diffs. The AI panel now opens
  at MAXIMUM width (900 px) by default, double-click reset updated to match,
  and the closed-panel offset scales with width (`calc(var(--ai-width) * -1 - 40px)`)
  so no sliver stays on-screen.
- This session implemented the **preference guidelines system** (replaces the
  old calibration memory; all Python compiles, episode lifecycle smoke-tested,
  app.js passes `node --check`):
  - **`backend/assistant_guidelines.md`** (NEW): seed template headed by
    binding META-GUIDELINES + 10 sections (Model selection … Experimentation
    strategy), each with Guidelines + `Open questions:` blocks. Bundled via
    `--add-data`; live copy seeded next to the exe on first run.
  - **AI blindfolded to raw data:** `_build_state_snapshot()` no longer feeds
    ratings/notes/averages/correlations/past-generation recipes. The ONLY raw
    material is UNPROCESSED EPISODES (`get_unprocessed_episodes()` in
    `model_tracking.py`, capped at 8, newest-first selection).
  - **Episode lifecycle (CONSENT MODEL, tightened after user review):** NO
    automatic episode feed exists anymore. Submitting feedback is the ONLY
    trigger: the frontend fetches `GET /api/tracking/episode/{filename}`
    (`get_episode()` in model_tracking.py) once and attaches that ONE episode
    to the next chat message. Re-rating preserves `previous_feedback` so the
    AI sees the direction of change; approving an `edit_guidelines` action
    that names episodes marks them consumed (`mark_episodes_distilled`).
    Default chats = guidelines file + pod/UI/log state ONLY.
  - **`edit_guidelines` action** replaces `edit_calibration`
    (`POST /api/assistant/guidelines/apply`, optional `episodes` list).
    Calibration code removed from assistant.py; endpoint replaced in main.py.
  - **Experimentation:** 🧪 Experiment button in the assistant panel (manual
    batch plan via app-plan) + semi-auto single-test suggestions written into
    the system prompt.
  - **`request_raw_access` action:** AI asks permission; approval attaches a
    bounded one-off raw digest (last 20 tracked generations) as the next chat
    message. Refinement ideas in `plans/future_ideas.md`.
  - Docs synced: `assistant_knowledge.md`, `AGENTS.md` §18.
- Old `backend/assistant_calibration.md` is RETIRED (file still exists but is
  no longer read by any code).

## 3. Pending work — the next chat does THIS FIRST

### A. Verify the guidelines system with a REAL run (user's priority)
1. **First launch seeds the file:** run the exe → `assistant_guidelines.md`
   appears next to it with META-GUIDELINES + empty sections.
2. **Episode feed:** generate an image, rate it → ask the assistant anything →
   its snapshot should show "UNPROCESSED EPISODES (1)" and it should propose
   an `edit_guidelines` diff (red/green) in that same reply.
3. **Consumption:** approve the diff → next chat says "Unprocessed episodes:
   none" and the episode no longer appears.
4. **Re-rating direction:** change feedback on a rated image → the episode
   shown to the AI includes "PREVIOUS feedback … user CHANGED their mind".
5. **Chat feedback detection:** say "that one's too dark" in chat about a
   recent image → the AI proposes a guideline edit from those words alone.
6. **🧪 Experiment button** → AI proposes a short test plan targeting Open
   questions; each generate step is followed by collect_feedback.
7. **request_raw_access** → when the AI proposes it, approving sends one raw
   digest message; nothing raw appears otherwise.
8. **Old-image feedback:** rate an OLD image from the gallery → episode is
   rebuilt (recipe from PNG metadata) and fed to the AI.

### B. Still-unverified features from earlier handoffs (need a live run)
- Post-launch downloads (`POST /api/models/download` → pod helper `/download`).
- Prereq gates (frontend `directPrereqs()`): plan without GPU stops at launch;
  generate without prompt blocked.
- Auto-recovery after a generation error.
- Clipboard copy/paste + assistant ⧉ Copy button (WebView2 bridge).

### C. Carried-over watch items
- Paid deepseek model still emitted invalid-JSON plans previously; if it
  recurs with guideline-heavy prompts, revisit JSON repair/fallback.
- `dist/dashboard.log` rotation at next confirmed-good milestone (it is large).
- Resolution control (SDXL up to ~2048) OFFERED, not approved.
- Video generation: NOT yet. Custom workflow import / LoRA training: future.

## 4. Verified facts to keep (do not re-diagnose)

- RunPod deploy MUST use REST (`https://rest.runpod.io/v1/pods`); GraphQL
  mutation broken (bogus SUPPLY_CONSTRAINT). Details in AGENTS.md 18.
- Presigned Civitai/R2 URLs: NO Authorization header (see AGENTS.md 18).
- Port 8189/http MUST stay in BOTH template ports AND pod deploy body.
- aria2c needs `--file-allocation=none` and `--summary-interval=2`.
- ComfyUI /object_info lags freshly-written files — probes must retry.
- GPU ladder verified live walking DOWN on rejection ($0.19 → $0.13).
- Every fresh pod restarts ComfyUI output numbering at _00001_.
- HuggingFace search needs `full=true`.
- Pod race lesson: any guard must be set BEFORE the first await.
- RunPod exposes NO console logs via API — port-8189 reporter only.
- The `.safetensors` in R2 URLs is R2's internal name; bootstrap `-o` overrides.
- **WebView2 blocks `navigator.clipboard`** — use the pywebview ClipboardApi.
- **Feedback lives in BOTH `model_tracking.json` AND the PNG's `feedback`
  tEXt chunk** so image+recipe+feedback stay together.
- **`model_tracking._basename` must stay module-level** — the episode
  functions and record_feedback share it (a nested-only def caused a real
  NameError, caught by the episode smoke test).

## 5. Transfer sentence (for the user)

Read HANDOFF.md and AGENTS.md in the project root, then continue with the
pending modifications in HANDOFF.md section 3.

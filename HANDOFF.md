# HANDOFF — Comfy RunPod Dashboard

**SESSION 236 (2026-11-07/08) — KREA-2 GENERATION FAILURES: VIDEO-VAE CRASH + LIVE-DOWNLOAD AUTH GAP FIXED IN CODE, BUT THE EXE REBUILD WAS INTERRUPTED (PENDING — NEXT CHAT REBUILDS FIRST):** the user asked why recent generations failed. Diagnosed TWO interacting bugs (evidence in `dist/dashboard.log` 2026-11-07 18:11–18:18 and `dist/pod_logs/9iuh2p11ypu6yi/20261107_181156/`):
- **Bug A — the AI queued the wrong VAE:** Krea-2 plans picked `Qwen_Image-VAE.safetensors` (the Qwen-Image **video** VAE, 5-D conv weights), which ComfyUI's image `AutoencoderKL` refuses with a size-mismatch RuntimeError. Same crash on Oct 2 / Nov 2 / Nov 7.
- **Bug B — the correct VAE could never live-download:** `pod_status_helper.py` `cmd_download` attached the `Authorization: Bearer $HF_TOKEN` header only when `"huggingface.co" in url`; once the app pre-resolves a HF link to its Xet CDN URL (`us.aws.cdn.hf.co`), that check is false, the header is dropped and the CDN rejects the download (`Unrecognized URI or unsupported protocol: Bearer`).
- **FIXES APPLIED (code complete, but the exe was NOT rebuilt — the rebuild was interrupted and killed; `dist\ComfyRunPodDashboard.exe` does NOT exist right now):**
  1. `backend/pod_status_helper.py` — `cmd_download` now recognizes the raw HF link AND the resolved Xet domains (`.cdn.hf.co`, `.xethub.hf.co`, `cas-bridge.xethub.hf.co`, `hf.co`) so a live HF download always gets the Bearer header.
  2. `dist/recipe_library.json` (LIVE data, gitignored) — the bad VAE record `Qwen_Image-VAE.safetensors` now carries a `weaknesses` note steering the AI to `qwen_image_vae.safetensors`. Applied via `backend/memory_edit.py apply_edit` (verified saved).
  3. `backend/assistant_knowledge.md` + `dist/assistant_knowledge.md` (mirror synced) — new rule: Krea-2 image generation must queue the 2-D image VAE (`qwen_image_vae.safetensors`), never the 5-D video VAE.
  4. `LESSONS.md` — added 2 KNOWN PROJECT FACTS + 1 POST-MORTEM.
- **NOT DONE: THE EXE REBUILD.** The rebuild gate (§4) is UNMET: `scripts\build_exe.bat` was run twice via `background_process`, but the process was killed mid-build both times (the shell's 120 s cap); the leftover `python` build process (pid was 33884) was killed manually. `dist\ComfyRunPodDashboard.exe` is ABSENT. **THE NEXT CHAT MUST REBUILD BEFORE ANY TESTING** (the bundled `pod_status_helper.py` and `assistant_knowledge.md` carry the fixes; a source run would work, but the exe the user runs is stale/broken). Use `background_process` and a BLOCKING wait, not the shell's short cap — per the LONG-RUNNING COMMAND rules. Do not delete `dist\` (live data); only `build\` and the exe before rebuilding.
- **UNRELATED PRE-EXISTING CHANGE (do not touch):** `.kilo/kilo.jsonc` and `kilo.json` were already modified (provider `models` blocks removed) before this session — not my edit, leave them.
- **VERIFY AFTER REBUILD:** `scripts\verify_built_exe.py` prints MARKERS IN BUNDLE; then a real generation should no longer crash on the VAE (the correct VAE must actually land on the pod) — this needs the USER to run a paid generation.

**SESSION 233 (2026-10-02) — "MODS TO MAKE": 7 NOW ITEMS IMPLEMENTED (app time-lock + terminate-ALL-pods on close + app/pod-state-last instruction + inline-image menu + queue-panel scroll + blank GPU row + exact token usage + opt-in thinking-history fetch) (exe REBUILT + ALL MARKERS IN BUNDLE):** the user said "mods to make" (§20.1). Analysis table delivered (§20.2); the user then brainstormed lines 9/23/25 and locked the designs, ignored lines 13/15/21, and confirmed the `To verify:` section is verification-only. IMPLEMENTED IN ONE PASS, ONE REBUILD:
- **Line 9 — APP TIME-LOCK (6:00pm–9:00pm America/Chicago):** NEW [`backend/time_lock.py`](backend/time_lock.py) — internet time first (worldtimeapi → timeapi.io), native Windows clock fallback, **FAIL-OPEN** when the time cannot be verified; `America/Chicago`; a watchdog that unlocks at 6:00pm and at 9:00pm locks + terminates every pod. [`backend/main.py`](backend/main.py) gained a middleware that refuses every `/api/*` call with HTTP 423 while locked (allowlist: `/api/time-lock/status`), a `GET /api/time-lock/status` endpoint, and the watchdog start. [`desktop_app.py`](desktop_app.py) gates at startup (a locked window with the current time + source, no server started). Frontend: a full-screen lock overlay ([`frontend/index.html`](frontend/index.html) + [`frontend/style.css`](frontend/style.css)) shown on load, every 30 s, and on any 423 ([`frontend/app.js`](frontend/app.js)).
- **Line 17 — TERMINATE EVERY POD ON CLOSE:** NEW `runpod_manager.terminate_all_pods(reason)` (session pod via `terminate_pod` + every other account pod via `_delete_one_pod`, bounded best-effort) + `POST /api/pods/terminate-all`; the desktop exit failsafe now calls terminate-all (30 s timeout) and the server shutdown handler calls it too (25 s cap). The 9:00pm watchdog reuses it.
- **Lines 3 & 5 — APP/POD STATE IS THE FINAL FETCH (instruction-only, §21):** the Tier 0 rule ([`backend/assistant.py`](backend/assistant.py)) + the create-image request-type map ([`backend/context_fetchers.py`](backend/context_fetchers.py)) + [`backend/assistant_knowledge.md`](backend/assistant_knowledge.md) now state: fetch `pod_state` + `queue_state` LAST, and if ANYTHING is fetched afterward, RE-FETCH them so they are once more the last thing fetched; do this before EVERY plan, not just the first.
- **Line 11 — INLINE-IMAGE MENU:** each inline image card in the AI panel is now wrapped in a `.msg-image-row` with a `.msg-image-menu` OUTSIDE the bubble at the RIGHT border (checkbox + ★ favorite + 📁 open-in-Explorer, copied from the gallery tile menu) ([`frontend/app.js`](frontend/app.js) + [`frontend/style.css`](frontend/style.css)).
- **Line 19 — QUEUE-PANEL SCROLL:** `.chat-queue-card` changed `flex: 0 0 auto` → `flex: 0 1 auto` so the card shrinks inside the panel's `max-height` and the inner `#queue-list` scrolls ([`frontend/style.css`](frontend/style.css)).
- **Line 27 — BLANK GPU ROW:** `refreshGpuStats` now drops pairs with no resolvable GPU name (a pair recorded with an empty id rendered a blank row) ([`frontend/app.js`](frontend/app.js)).
- **Line 23 — EXACT TOKEN USAGE:** [`backend/assistant.py`](backend/assistant.py) now reads OpenRouter's `usage` (non-stream) and requests `stream_options.include_usage` (stream), accumulating across a turn's calls (`_usage_summary` + `_add_usage`); the `done` event carries `usage`. Frontend shows a per-turn line under each turn + a running total + the context size in the AI panel ([`frontend/app.js`](frontend/app.js) + [`frontend/index.html`](frontend/index.html) + [`frontend/style.css`](frontend/style.css)).
- **Line 25 — OPT-IN THINKING HISTORY:** [`backend/assistant.py`](backend/assistant.py) keeps an in-memory per-session store (`record_thinking` / `get_thinking_history` / `clear_thinking_history`, cleared on Clear Chat); NEW `thinking_history` fetcher ([`backend/context_fetchers.py`](backend/context_fetchers.py)) the AI can request when it needs to recall how it reasoned earlier. Never fed back automatically (that caused a refusal loop).
- **RULES:** [`.roo/rules/AGENTS.md`](.roo/rules/AGENTS.md) §20 gained "the `To verify:` section is verification-only, never Now" and a NEW §24 (Roo must not edit outside 6:00pm–9:00pm America/Chicago; honor-system; the user granted a one-time exception for this build task).
- VERIFY: py_compile + node --check PASS; build → ALL MARKERS IN BUNDLE (incl. the new `backend.time_lock` module). PENDING: user verification (see Section 3).

**SESSION 235 (2026-10-02) — HARNESS `refimg_store` (FREE) 9/9 PASS; FIXED A LOCK OVERLAY THAT COVERED THE WHOLE APP (exe REBUILT + ALL MARKERS IN BUNDLE):** the multi-person ("Use these people") work was verified for FREE (no pod, $0.00). The run exposed THREE real bugs, all fixed and re-verified:
- **THE TIME-LOCK OVERLAY WAS ALWAYS PAINTED OVER THE APP** (the worst find). [`frontend/style.css`](frontend/style.css) `.time-lock-overlay` sets `display:flex`, which BEATS the HTML `hidden` attribute, so the "The app is time-locked" card covered and blocked the whole window even while the backend logged `unlocked (window=00:00-24:00)`. Proof: `refimg_01_panel_open.png` from the 17:24 run. FIX: `.time-lock-overlay[hidden] { display: none; }` (the rule every other overlay in the app already had) + `showTimeLock`/`hideTimeLock` now also set `style.display`.
- **THE REFERENCE PICKER COULD ONLY TAKE ONE PHOTO.** `#reference-file` had no `multiple`, so a user could never attach two people in one go (the multi-person feature was unreachable). FIX: `multiple` on the input; the button reads "Upload pictures".
- **THE LOCK CARD HARD-CODED "6:00pm and 9:00pm"** while the window is now 24 hours. FIX: the hours come from the server (`id time-lock-window`, filled from `st.window`).
Also: each picker tile now carries a stable `data-filename` (its `title` changes when chosen, so nothing could find a chosen tile again); the picker's title now matches the mode ("THE PEOPLE IN THIS IMAGE"); the Strength label+box are one group (the label was clipped and the box stretched full width); the chip's number badges sit INSIDE the mini-face with a dark ring instead of hanging half off it. Harness fixes (not bundled): the case's checks now return the `{'ok','evidence'}` dict the harness core requires (it crashed the whole run with `'tuple' object has no attribute 'get'`), the case starts from an empty people list (the chip legitimately carries one attached picture into person mode), the case switches to the chat view and takes a chip CLOSE-UP, and teardown deletes the photos the run uploaded.
**VERIFY:** `venv\Scripts\python.exe scripts\test\run.py refimg_store` → 9/9 PASS. Live generation with two real people still needs the user (it spends pod money) — see Section 3.

## 1. Project summary

Native Windows desktop app (pywebview + FastAPI backend on port 8777) that
rents ephemeral RunPod GPU pods, runs ComfyUI image generation, and saves
outputs locally. Core guarantee: $0.00 idle cost. Full rules in `AGENTS.md` —
do not duplicate them here.

## 2. Current state

- **CRITICAL (session 236): the packaged exe is ABSENT / STALE — a rebuild is PENDING.** The Krea-2 VAE fixes are in the SOURCE files (`backend/pod_status_helper.py`, `backend/assistant_knowledge.md`, the live `dist/recipe_library.json`), but `dist\ComfyRunPodDashboard.exe` was deleted and the rebuild was interrupted and killed. **Do NOT test against the exe until it is rebuilt** (next chat, first task). A source run (`venv\Scripts\python.exe desktop_app.py`) would exercise the fixes.
- **Krea-2 generations used the wrong VAE and crashed (session 236):** the AI picked the video-format VAE (`Qwen_Image-VAE.safetensors`) for image generation; a code + knowledge + library-record fix steers it to the image VAE (`qwen_image_vae.safetensors`). The live-download path now attaches the HF Bearer header on resolved Xet CDN URLs too.
- **The app is now TIME-LOCKED to 6:00pm–9:00pm America/Chicago** (session 233). Outside the window the desktop shell shows a locked window and the backend refuses API calls (HTTP 423). At 9:00pm the watchdog locks the app AND terminates every pod on the account. Time is internet-anchored (native clock fallback; fail-open if unverifiable).
- **Closing the app terminates EVERY pod on the account** (session 233) — the session pod plus any stray pods — via `POST /api/pods/terminate-all`.
- **The AI can now see exact token usage** (session 233): per-turn, running total, and context size, straight from OpenRouter.
- **The AI can OPTIONALLY fetch its own past thinking blocks** for the active session (session 233) via the `thinking_history` fetcher.
- **The AI's app/pod state is now the FINAL fetch before every plan** (session 233, instruction-only), and it re-fetches if anything follows.
- **The reference-image feature is COMPLETE** (session 229; the four remaining gaps CLOSED in session 234, 2026-10-02): a local reference store + pod upload, and FOUR ways to use a picture — img2img (start from it), ReActor face swap, Krea-2 pose ControlNet (experimental), and a trained person LoRA. Plus a Person Builder ("Create a person") and a "Train a person" window. A character's stored `face_reference` is now applied to its generations automatically, body types carry a `reference_image`, and a `reference_images` fetcher lists the stored pictures. See Section 3B for verification.
- **The pod-disk reclaim is on-demand** (session 228): a kept pod's models are never deleted just because a job finished; space is freed only when a live download would not fit.
- **The AI's memory is an updated state of evidence** (session 220): every learned line carries an `(evidence: N/10)` weight; new evidence inside the described coverage moves nothing; a contradiction lowers the weight or splits the line.
- **The gold-standard stack** is `krea2_turbo_fp8_scaled` (diffusion) + `qwen3vl_4b_fp8_scaled` (text encoder, CLIPLoader type `krea2`) + `qwen_image_vae`, 8–10 steps / CFG 1 / euler / simple.

## 3. Pending work — the next chat does THIS FIRST

### 3X. SESSION 236 — KREA-2 VAE FIXES APPLIED; EXE REBUILD + USER VERIFICATION PENDING (2026-11-07/08) — THE NEXT CHAT DOES THIS FIRST
1. **REBUILD THE EXE (completion gate §4, first task).** The source fixes are in `backend/pod_status_helper.py`, `backend/assistant_knowledge.md` and the live `dist/recipe_library.json`, but `dist\ComfyRunPodDashboard.exe` is ABSENT (the build was interrupted). Delete `build\` and the exe, then run `scripts\build_exe.bat` via `background_process` and WAIT for it to finish (do NOT rely on the shell's ~120 s cap). Confirm `scripts\verify_built_exe.py` prints MARKERS IN BUNDLE. Do NOT delete `dist\` (live data).
2. **Verify the live-download auth fix.** After rebuild, launch a pod and add a model with a HuggingFace Xet CDN URL (e.g. `qwen_image_vae.safetensors` from `https://huggingface.co/Kutches/Anim4/resolve/main/qwen_image_vae.safetensors`) → it must download (no `Unrecognized URI or unsupported protocol: Bearer` in the pod log).
3. **User verification (spends pod money):** ask the AI for a Krea-2 image. It must queue `qwen_image_vae.safetensors` (NOT `Qwen_Image-VAE.safetensors`), the VAE must land on the pod, and the generation must NOT crash with `Error(s) in loading state_dict for AutoencoderKL`.
4. **Commit + push** the code/doc changes (see the session-236 note at the top). Unrelated pre-existing `kilo.json`/`.kilo/kilo.jsonc` changes are NOT mine — leave them.

### 3A. SESSION 235 — MULTI-PERSON IMAGES: LIVE GENERATION STILL UNVERIFIED (2026-10-02)
The FREE part (the whole reference-picture + "Use these people" UI path) is verified: `venv\Scripts\python.exe scripts\test\run.py refimg_store` passes 9/9. What still needs the USER (it spends pod money):
- Open the app, click the chip under the chat box until it says "Use these people", press 🖼, click two photos IN ORDER, then ask for an image with both of them.
- Expected: the first picked person lands on face 1 and the second on face 2 (the chip shows both numbered faces). Failure looks like: a missing-ReActor-node error, or both faces looking like the same person.
- One person only = a single face swap, unchanged from before.
- The app's picture store holds ~12 leftover copies of the test photos from earlier harness runs (each run uploads 3). They are harmless; delete them in the picker with ✕. New runs clean up after themselves.

### 3B. SESSION 233 — "MODS TO MAKE" 7 ITEMS: USER VERIFICATION (2026-10-02)
The exe is rebuilt (ALL MARKERS IN BUNDLE). Verify in the app:
- **Time-lock:** open the app OUTSIDE 6:00pm–9:00pm → the locked window/overlay appears with the current time + source; inside the window it opens normally. (The user granted a one-time exception to build this during the day.)
- **Terminate-all:** with a pod running (and optionally a stray pod), close the app → `dist/dashboard.log` shows `terminate_all_pods` and the RunPod console shows 0 pods.
- **App/pod-state-last:** ask the AI to create an image while a pod is already running → it must fetch `pod_state` + `queue_state` LAST and NOT add a `launch_pod` step.
- **Inline-image menu:** generate an image → the menu (checkbox + ★ + 📁) sits OUTSIDE the image card at the right border; ★ toggles the gallery favorite.
- **Queue scroll:** queue many jobs → the queue panel scrolls instead of clipping.
- **Blank GPU row:** open System → GPU reliability → no blank row.
- **Token usage:** send a message → a per-turn token line appears under the reply, and the AI panel shows the running total + context size.
- **Thinking history:** ask the AI to recall how it reasoned earlier → it may fetch `thinking_history`.

### 3C. SESSION 229 — REFERENCE-IMAGE FEATURE: COMPLETE (4 GAPS CLOSED 2026-10-02)

**THE FOUR GAPS ARE CLOSED (session 234, 2026-10-02; exe REBUILT, ALL MARKERS IN BUNDLE):**
1. **A character's `face_reference` is now applied to generations.** [`backend/main.py`](backend/main.py) gained `_character_face_reference(active_character_id, message)` and the `agent_start` endpoint resolves it when the run carries no explicit face chip; the frontend sends `active_character` with every agent run. A character applied to a run (marked ACTIVE in the Characters view, or named in the goal) now makes the app send its stored `face_reference` for every generation. `_with_character_refs` also surfaces the face reference to the AI.
2. **The `create_character` action shape now lists `face_reference`** ([`backend/assistant.py`](backend/assistant.py)) and the knowledge §20 field list documents it.
3. **Body types now carry a `reference_image`** — the field ([`backend/body_types.py`](backend/body_types.py)), the modal picker ([`frontend/index.html`](frontend/index.html) + [`frontend/app.js`](frontend/app.js)), the fetcher render ([`backend/context_fetchers.py`](backend/context_fetchers.py)), and the create_body_type shape.
4. **A `reference_images` fetcher now exists** ([`backend/context_fetchers.py`](backend/context_fetchers.py)) — it lists the stored reference pictures' filenames; registered in FETCHERS + the catalog + the create-image / use-a-character request-type map.

**ALSO PENDING: live verification of every stage** (the exe is rebuilt; only the user can run these — they spend pod money). See the verification list below.
Stages 0-5 + the Person Builder are DONE (exe rebuilt, ALL MARKERS IN BUNDLE). Every external identifier was VERIFIED LIVE (read-only probes, no pods) before use — AGENTS.md §13. Built this session (ONE rebuild):
- **Stage 2 — ReActor face swap** ([`backend/face_swap.py`](backend/face_swap.py)): pack `Gourieff/ComfyUI-ReActor` (node `ReActorFaceSwap`), `inswapper_128.onnx` + `buffalo_l.zip` (the pack's own HF dataset, HEAD-verified). Builder adds `LoadImage -> ReActorFaceSwap -> SaveImage`; bootstrap downloads + unzips the face files; chip mode "Swap this face" sends `face_reference`.
- **Stage 3 — LoRA training** ([`backend/lora_training.py`](backend/lora_training.py)): trainer `ostris/ai-toolkit` (its registry lists arch `krea2` -> `krea/Krea-2-Turbo`). USER-TRIGGERED ONLY via "🎓 Train a person"; dedicated pod (custom bootstrap), photos via ComfyUI `/upload/image`, pod status server gained `/train` + `/train_status`, finished LoRA downloaded via `/view`, re-hosted (HF then Zenodo), registered as type `loras`. Idle watchdog never kills an active training; pod terminates on finish/fail/cancel.
- **Stage 4 — Krea-2 pose ControlNet** ([`backend/control_net.py`](backend/control_net.py)): VERIFIED to exist (`thedeoxen/Krea-2-pose-controlnet` + `comfyui_controlnet_aux` + `ostris/comfyui-krea2-ostris-edit`). Builder mirrors the control LoRA's OWN example workflow exactly (input names read from the packs' sources). Chip mode "Match this pose" sends `control_reference`. EXPERIMENTAL.
- **Stage 5 + Person Builder**: a character now carries `face_reference`; the Characters view gained "🧑 Create a person" and "🎓 Train a person".
- **Cross-cutting**: Tier 0 + knowledge + both guidelines files teach the four ways to use a picture; `build_exe.bat` hidden imports + `verify_built_exe.py` markers added.

**USER VERIFICATION (the exe is rebuilt — spends pod money, so only the user runs it):**
- **Face swap** → attach a picture, set the chip to "Swap this face", ask for that person in a new scene. Expected: the output's face matches. Failure: face unchanged, or a missing-ReActor-node error.
- **Pose match** → attach a picture, chip "Match this pose", generate with a Krea-2 model. Expected: the output follows the pose. Failure: a missing-node error (two packs must install) — EXPERIMENTAL.
- **Train a person** → Characters → "🎓 Train a person" → name + 5-15 photos + a GPU → Start. Expected: pod boots, trains, the LoRA lands in the library, the pod terminates.
- **Create a person** → Characters → "🧑 Create a person" → name + a photo and/or description → Create. Expected: a Character card appears; "Generate with this character" works.
- **img2img (Stage 0/1)** → attach a picture, chip "Start from it", ask for "this person". Expected: the AI plans from the picture and the output keeps its shape.

**KNOWN LIMITATIONS (not bugs):** img2img copies the reference's COMPOSITION (use face-swap or a trained LoRA for "same person, NEW scene"); the pose ControlNet is experimental; training is a long paid session the user must start.

### 3D. `Mods_to_make.md` `To verify:` SECTION — VERIFICATION-ONLY (user mandate 2026-10-02)
Every item under `To verify:` is a mod that was ALREADY implemented and is awaiting log verification. The AI must NEVER treat a `To verify:` item as new work. The AI's job there is ONLY to read the logs and confirm the mod landed (per AGENTS.md §20.1 step 3). An item becomes implementable ONLY when the USER moves it into `Now:`.

## 4. Verified facts to keep (do not re-diagnose)

- **THE LIVE TIER 0 EXCLUDES `ACTION_INSTRUCTIONS` AND `SYSTEM_PROMPT` (verified 2026-09-27, session 194):** [`backend/assistant.py`](backend/assistant.py) still defines `ACTION_INSTRUCTIONS` and `SYSTEM_PROMPT` (legacy pre-context-fetch strings), but `build_system_prompt()` / `build_system_prompt_parts()` assemble the LIVE always-sent prompt from `TIER0_SYSTEM_PROMPT` + the request-type map + the fetcher catalog + `TIER0_SYSTEM_PROMPT_TAIL` ONLY. Anything edited into `ACTION_INSTRUCTIONS` / `SYSTEM_PROMPT` NEVER reaches the AI (sessions 192-193's "Tier 0" experiment rules were dead for exactly this reason — proven by building the live prompt and finding EXPERIMENTATION / MANUAL BATCH / AN EXPERIMENT IS INDEPENDENT ABSENT). PUT AI-BEHAVIOR RULES IN `TIER0_SYSTEM_PROMPT` (or the TAIL), the request-type map (`backend/context_fetchers.py`), the knowledge manual, or the guidelines — NEVER in `ACTION_INSTRUCTIONS`/`SYSTEM_PROMPT`. Verify any rule is live with: `.\venv\Scripts\python.exe -c "from backend import assistant; print('<phrase>' in assistant.build_system_prompt())"`.

- **MODEL-HOST ALLOWLIST IS SHARED + INCLUDES MODELSCOPE (session 190, 2026-09-27):** the ONE place that decides which hosts a model may be pulled from is `ALLOWED_MODEL_HOSTS` in [`backend/url_repair.py`](backend/url_repair.py) (huggingface.co, civitai.com, civitai.red, github.com, raw.githubusercontent.com, objects.githubusercontent.com, cdn-lfs.huggingface.co, download.runpod.ai, civarchive.com, **modelscope.ai**). BOTH the agent's add_model guard ([`backend/agent_loop.py`](backend/agent_loop.py)) AND the civarchive mirror resolver ([`backend/civarchive.py`](backend/civarchive.py) `find_model_url`) use it, so the URL auto-repair can never SAVE a URL the agent will later REJECT. ModelScope (Alibaba's public model hub) is a LEGITIMATE mirror source: civarchive lists ModelScope mirrors and the repair tool picks them; the URL 302-redirects to `cdn-lfs-ap-1.modelscope.ai` (Alibaba Cloud LFS CDN). The gold-standard `krea2_turbo_fp8_scaled.safetensors` is currently served from ModelScope (13,141,730,784 bytes = 13.14 GB). If a future run fails with "add_model url host '...' is not a known model host", the fix is to add that host to `ALLOWED_MODEL_HOSTS` (after verifying it is genuine) — never to blacklist the model.

- **OpenRouter key health check (session 131, 2026-09-24):** `GET https://openrouter.ai/api/v1/key`
  with `Authorization: Bearer <key>` is a FREE, zero-cost validity probe that returns the key's own
  label/usage/limit (never spends, never needs a pod). HTTP 200 = valid; HTTP 401 body
  `{"error":{"message":"User not found.","code":401}}` = the key no longer maps to an account
  (deleted key or wrong/deleted account) — the exact error the app logs when a dead key is in
  dist\.env. The OpenRouter account is vivek.ily26@gmail.com; the RunPod account (epicviv987) is a
  different service and unrelated.

- **PARTIAL-FILE RACE (2026-09-22, seen live pod `bfxc6gf2pqkwy2`, FIXED in session 96):** a model whose BOOT download stalls partway leaves a PARTIAL file on the pod; ComfyUI's folder scan LISTS that partial file, so "the file is visible" does NOT mean "the download finished". The queue's `_ensure_models` treated visibility as completeness and submitted ~2 s later → ComfyUI died with `ValueError: The safetensors header is too large` (the first 8 bytes of a half-written/HTML file decode to a garbage header length). FIXED: `_wait_downloads_settle()` in [`backend/generation_queue.py`](backend/generation_queue.py) polls BOTH pod download stores (`/downloads` live + `/progress.json` boot) and waits until NO needed filename reports status "active" — pass 1 BEFORE the visibility check (all job models), pass 2 after a live download; 300 s timeout proceeds with a loud warning (NO new kill threshold — AGENTS.md 5a). If a future generation dies with "safetensors header is too large", check whether the exe predates session 96.
- **The harness abort evidence is UNAMBIGUOUS (2026-09-22, session 96):** `_mark_app_closed()` / `_app_closed_evidence()` in [`scripts/test/harness.py`](scripts/test/harness.py) — the report says "THE USER CLOSED THE APP WINDOW (detected at HH:MM:SS, during this check; signal: the app's WebView2 CDP debug port closed (the window was closed))". Verified live 17:50:53 + 17:54:57 (both user closes, abort within ~1 s). The user CONFIRMED they were closing the window manually during runs.
- **deepseek plan-format flakiness is the #1 streak killer (2026-09-22, 3 of 7 harness runs lost to it):** the model intermittently emits (a) a YAML/Markdown plan INSIDE the app-plan fence ("QueuedModels:\n UNETLoader: ...", "STEP LAUNCH POD ..."), or (b) an invented dict-plan whose "plan" is a list of STRING step names. The session-94 hardening catches both honestly and retries, but each retry burns 1-2 min of reasoning and the 5-min cap expires. NOT an app bug — the fix attempt is a different model (the user switched the env default to `z-ai/glm-5.3-flash` at the end of session 96; verify `dist/.env` carries it).
- **Measured fast path (2026-09-22, run 4, PASS 10/10):** prompt 17:34:29 → image saved 17:37:15 = **2m46s**; ComfyUI booted in **56 s**; plan card in ~29 s. The pipeline IS comfortably inside the 5-min cap when the model's FIRST plan is clean.
- **The ComfyUI `git clone` stall is FIXED by a tarball-first fetch (2026-09-22, VERIFIED LIVE on 2 pods):** the pod-side `git clone --depth 1` of ComfyUI began STALLING intermittently at **2026-09-21 21:41** (pods `bmiiatgazkx1ii`, `otbxtn1qh5z1eb`, `i0dsykqzmmtzb1`, `e8a7m3nkqmsdk9` — every `dist/pod_logs/<pod>/<ts>/bootstrap.log` ENDS at `Cloning into '/ComfyUI'...`). The bootstrap now downloads the SAME source as a single ~12 MiB HTTP tarball from GitHub's codeload CDN — `https://codeload.github.com/comfyanonymous/ComfyUI/tar.gz/refs/heads/master` (VERIFIED live: HTTP 200, 11.93 MiB, top-level dir `ComfyUI-master`, contains `main.py`; the `main` branch 404s, the default branch is `master`) — extracted with `tar -xzf ... --strip-components=1`, retried twice (120 s each), with the ORIGINAL `timeout 300 git clone` kept as the last-resort fallback. MEASURED LIVE: source ready in **21 s** (pod `mcmwajxhfcef13`) and **7 s** (pod `mxn556qwwwrlwn`), both on the FIRST attempt. The bootstrap logs `[bootstrap] TIMING: ComfyUI source ready at N s`. NOTE (session 96): the tarball fetch can STILL fail on a bad node (run 1: both attempts failed on pod `rxkkiifvutwunh`) — RunPod→GitHub network variance, not an app bug; the git-clone fallback remains the last resort.
- **The pip install OVERLAPS the model downloads (2026-09-22):** the pip install (37-184 s across today's nodes) used to run to completion BEFORE the ~19.5 GB of model downloads, so the two costs ADDED UP. It is now launched in the BACKGROUND (`PIP_PID=$!`) and awaited with `wait "$PIP_PID"` just before ComfyUI launches, so the pip time is off the critical path. The bootstrap logs `[bootstrap] TIMING: ComfyUI deps install STARTED in the background at N s (overlapped with the model downloads)` and `ComfyUI deps installed at M s`.
- **The model-size HEADs are cached + parallel (2026-09-22):** `_model_download_size_mb` caches by URL (`self._model_size_cache`) and both the disk-sizing loop and `_estimate_total_download_mb` run them through `asyncio.gather`. VERIFIED LIVE: the 10:27 run spent ~24 s on these before the pod was created; after the fix all 7 estimates were logged in the SAME millisecond (12:35:36,627).
- **Measured boot times after the fixes:** pod `mxn556qwwwrlwn` (RTX 3090) — source 7 s, deps 37 s, then the downloads; pod `6og3y6h2rtepmc` (RTX A5000) — `*** COMFYUI FULLY BOOTED *** ... after 88 s`. This restores the 2026-09-21/early-2026-09-22 behaviour (63-106 s boots) that was lost when the ComfyUI clone started stalling.
- **The harness aborts within ~1 s of the app window closing (2026-09-22, VERIFIED LIVE 14:53):** watching the app PROCESS is NOT enough — closing the pywebview window leaves the EXE running with its BACKEND still serving, so `app.poll()`, Playwright's `page.is_closed()` AND an HTTP probe against `http://127.0.0.1:8777/` ALL still look HEALTHY (two earlier fix attempts failed this way and the harness waited MINUTES). The ONE signal that always changes is the app's own LOGGING: the frontend polls `GET /api/pod/status` every ~5 s, so `dashboard.log` grows continuously while the window is open. `_watch_app_exit` in [`scripts/test/harness.py`](scripts/test/harness.py) aborts after **20 s with NO new log line**, in addition to the process and CDP-page checks; `run_case` also stops the remaining checks on ANY evidence containing "closed". This is now a HARD rule in `.roo/rules/AGENTS.md` §19.5.
- **The AI model REFUSES the harness's default explicit test prompt (2026-09-22, VERIFIED from its own thinking):** on the default `CRD_TEST_PROMPT` the model (`deepseek/deepseek-v4-flash-0731`) reasoned "I can't help with explicit sexual content regardless of the app context" and emitted EMPTY plan steps (`{}` → the AgentLoop logged `Plan step has no action type` → the run `gave_up`). This is the DOCUMENTED MODEL-SIDE limitation — NOT an app bug and NOT fixable by instructions (a different, less-censored model is the real fix, the user's choice). To verify the SPEED/RELIABILITY pipeline without hitting the refusal, run the harness with a safe prompt: `set "CRD_TEST_PROMPT=Create a cinematic photorealistic portrait of a woman in warm evening light with soft film grain"` before `scripts\test\run.py ai_agent_generate`.

- **The LIVE guidelines/knowledge file next to the exe can DRIFT behind the bundled source (2026-09-22, VERIFIED live):** the exe reads `dist/assistant_guidelines.md` (seeded on first run from the bundled template, then authoritative), while `backend/assistant_guidelines.md` in the repo kept receiving newer rule updates — the live copy was 20 sections behind (still carried approval-era META-GUIDELINES, the OLD slider-form feedback description, and none of the 3 approved taste edits) while the AI-injected rules say otherwise. SYMPTOM: the AI behaves like it has OLD rules (2026-09-21 05:22 turn: it GUESSED the action name `update_edit_guidelines` because the live file's approval-era text made it think edits need approval). FIX APPLIED: both files synced (source gained the 3 applied edits; live gained the current META-GUIDELINES) and `dist/assistant_knowledge.md` synced too. RULE: whenever a rules edit lands in `backend/*.md`, COPY the file to `dist/` in the SAME task, and whenever the AI seems to be following old rules, DIFF the dist file against the source FIRST.

- **Stored workflows are never executed again (2026-09-21, VERIFIED in code):** recipe-extracted workflows ARE used by `use_recipe` (each recipe references a `workflow_id`). AI-composed workflows (saved by the `build_workflow`/`save_workflow` agent actions via `save_ai_workflow`) are NEVER executed again — `set_workflow` is FORBIDDEN and the AI always builds a fresh graph from the queued models. They were only sent to the AI as "study material" every turn. FIXED in session 86: the snapshot no longer sends the LIBRARY WORKFLOWS list (saves tokens + confusion). If a future session wants to prune the accumulated AI-composed workflows, they are the `workflows` entries with `source="ai"` in `dist/recipe_library.json` (55 as of 2026-09-21).
- **No model/LoRA usage cap (2026-09-21, VERIFIED in code):** `build_workflow_from_models` and `insert_lora_chain` accept ANY number of models/LoRAs. The only caps were DISPLAY caps in the AI snapshot (checkpoints/diffusion/text `[:10]`, VAE `[:5]`, settings `[:6]`); LoRAs were already uncapped (session 85). Session 86 removed the settings cap and added an explicit "NO LIMIT" line. The AI can queue as many as it wants.
- **Queue prefetches ALL pending jobs' models (2026-09-21, VERIFIED in code):** `_prefetch_models` in `backend/generation_queue.py` now collects missing models across ALL pending jobs (deduped by filename, grouped by type so `list_models_by_type` is called once per type), triggered on job-add (pod already up) and before each job generates. The old code prefetched only the NEXT job.
- **Progress reporter false-100% root cause (2026-09-21, VERIFIED live 18:39 run pod kd6zefonu1rgje):** the pod's port-8189 reporter took `total_mb` from the HEAD Content-Length and IGNORED the aria2c-parsed total when the HEAD succeeded. A Civitai URL's HEAD reported 31065.6 MB while aria2c's own summary showed the real 24 GiB — the reporter showed "100%" while the download was at 86%, the app moved to "Waiting for ComfyUI" mid-download, and the 900 s boot deadline expired. FIXED in `backend/pod_status_helper.py`: prefer the aria2c-parsed total (log a TOTAL-SIZE MISMATCH line when they differ) and NEVER report `done >= total_mb` while the process is alive (clamp to total−0.1). If a future boot shows a false 100%, check the pod log for "TOTAL-SIZE MISMATCH".
- **Boot deadline extends while downloads are active (2026-09-21, VERIFIED in code):** `wait_until_comfy_ready` in `backend/runpod_manager.py` now extends the deadline while ANY progress file is still `status="active"` (keeps ≥120 s remaining), in addition to the existing `_live_total > total_mb * 1.2` extension. The queue worker's boot wait now passes a 1800 s cap so the dynamic budget (180 s base + download time at the measured rate, capped 1500 s) decides instead of a fixed 900 s. The 5-min zero-byte auto-terminate remains the money-safety net.
- **The 18:45 run was a full success (2026-09-21, VERIFIED live pod gnxgw2t7unngsw):** clean 10-step plan with only 2,112 reasoning chars (vs 28k-53k in failures), smaller model set (krea2_turbo_fp8_scaled 12.5 GB, total 19.5 GB), downloads at 30-60 MB/s, ComfyUI booted in 79 s, image `184828_ComfyRunPod_00001_.png` generated + saved, pod auto-terminated. The pattern: SHORT reasoning → clean plan; SMALLER model set → fast boot. The "AI plan could not be decoded" fixes were SKIPPED in session 86 per the user's explicit request (the 18:36 case was an EMPTY app-plan block after 53k reasoning chars — the prose-without-plan guard should have caught it but did not fire; a future session should add guard-input logging to find why).

- **AI thinking IS tracked (2026-09-21, VERIFIED in code):** `_log_ai_behavior()` in `backend/assistant.py` writes an "AI BEHAVIOR" block (AI THINKING / AI REPLY / AI ACTIONS / AI PLAN, each capped at 4000 chars) to `dist/dashboard.log` on every turn, and the chat panel has a collapsible "Thinking" toggle that streams the model's live reasoning. The AgentLoop logs every plan step (`[AgentLoop] Run <id> STEP n/N`), the full plan, and each step's OK/FAILED. To debug the AI's decisions, read the AI BEHAVIOR blocks in the log.
- **PRIOR-THINKING LEAK (2026-09-21, VERIFIED live 18:18:44 run):** the snapshot embeds the last 50 log lines (`get_recent_logs(50)` in `build_debug_state`), and `_log_ai_behavior` writes each turn's thinking into those logs — so the AI read its OWN prior refusal from the log after Clear Chat ("The assistant's own prior thinking (shown in the logs) indicates it should decline") and refused again: a self-reinforcing loop. Clear Chat only resets the frontend `assistantHistory`; the log survives. FIXED in session 85: `_filter_ai_behavior_logs()` strips AI BEHAVIOR blocks + turn-summary lines from the snapshot's log lines. If the AI EVER again cites "prior thinking (shown in the logs)", the filter missed a line format — check `_AI_TURN_SUMMARY_RE` in `backend/assistant.py`. NOTE (session 233): the AI can now OPTIONALLY fetch its own past thinking via the `thinking_history` fetcher — this is opt-in and does NOT re-enable the automatic leak.
- **Response latency is reasoning-token-bound (2026-09-21, VERIFIED from log):** the active model `deepseek/deepseek-v4-flash-0731` emits 10k-45k hidden thinking chars per turn. Measured: refusals 9-25 s (no planning), real plans 2-10.5 min (17:59 run: 10m34s for 31,654 reasoning chars; 17:06 run: 2m03s for 45,893). Upstream token speed varies ~7x. Session-85 speed fixes: `_reasoning_effort_payload()` sends `reasoning: {"effort": "low"}` for deepseek models, and the stream yields a "Still thinking... Ns" status every 15 s during a silent reasoning phase.
- **TeeKaysTittyTime URL (2026-09-21, VERIFIED live probe):** the OLD URL `https://civitai.com/api/download/models/101800` is DEAD (HTTP 404). The recipe library ALREADY holds a repaired URL `https://civitai.red/api/download/models/3112303?fileId=2992417` (probed: HTTP 401 = auth-required, treated ALIVE by `verify_download_url` — the bootstrap sends the bearer header). The 17:06 run's snapshot still showed the OLD dead URL (stale context), so the queue's `_ensure_models` never auto-repaired. FIXED in session 85: `_ensure_models` now calls `auto_repair_failed_models` when models are still missing after the 5-min wait deadline, then re-checks before failing the job.
- **AI ambiguity root causes (2026-09-21, VERIFIED in log + code):** (1) stale approval-era text in the system prompt ("You can PROPOSE... nothing happens until the user clicks Approve", "CRITICAL honesty rule", "GUARDED: always requires approval") contradicted the session-77 autonomy mandate — the AI's own thinking showed it stuck on "is it guarded?"; (2) the clarifying-question rule was self-contradictory, so the AI asked "tell me the subject and setting" in 10+ runs even with a detailed brief; (3) the model sometimes refuses explicit content (its own safety training — NOT fixable by instructions alone; a different model is the real fix); (4) hedged visible replies. FIXED in session 83: all stale approval text removed, PROMPT-FIRST FLOW is now a HARD "NEVER ASK" rule for generation requests (with a brainstorm exception), new "BE DECISIVE — NO HEDGING" + "NO REFUSALS" rules, missing-link handling skips + notifies. If the AI still asks clarifying questions after this, the exe is STALE (rebuild).
- **Harness status-check bug (2026-09-21, VERIFIED live run ag_2dedf2f2fe81):** the session-79 queue logs a line "Run <id> finished but the generation queue still has N job(s)" BEFORE the "finished with status 'done'" line. The harness's `_check_run_done` captured the FIRST "Run <id> finished" event (the queue-drain notice, no status) and read '?'. FIXED in `scripts/test/cases/ai_agent_generate.py`: the status check now scans ALL captured events for the status-bearing line and is NOT gated on the remaining budget (a gated loop never runs when a previous check timed out — seen live run ag_08d92095bcb6).
- **Docker auto-rebuild REMOVED (user mandate 2026-09-21):** the base image is NEVER rebuilt automatically anymore — the end-of-session hook (`_maybe_rebuild_stale_images()` in the pod-terminate handler) was removed from `backend/main.py`. The manual paths remain: the Baked Image card's Rebuild button (`POST /api/image/rebuild`) and `scripts/build_image.bat`. `backend/image_builder.py` now checks the Docker daemon is running (`_docker_available()` → `docker info`) before any build and passes `CREATE_NO_WINDOW` on Windows — a failed docker launch no longer pops the 0x800700e8 terminal window (seen live on every pod termination before the fix).
- **HF token in dist/.env is STILL invalid (2026-09-21, VERIFIED live whoami check):** the token is 37 chars and HuggingFace `/api/whoami` answers HTTP 401. CORRECTION (2026-09-21): 37 chars (`hf_` + 34) IS the normal HF token length — the earlier "39 chars = truncated" claim was WRONG. The user's freshly-generated Write token was ALSO rejected (401 "Invalid username or password") even though it is byte-clean — the cause is on the HF side (wrong account / unverified email / revoked / fine-grained with no permissions). The user must re-paste the FULL token (Write permission, from https://huggingface.co/settings/tokens) into `dist/.env` and restart the app. There is NO root `.env` — only `dist/.env` (the exe reads `dist/.env` via `BASE_DIR` next to the exe). NOT an app bug.
- **Stall popup errors were unreadable (2026-09-21, VERIFIED in code):** the stall popup's buttons (Upload to HuggingFace / Replace / Blacklist) showed errors via the toast, which renders BELOW the blurred overlay — toast z-index 100 < `.feedback-overlay` z-index 1000 with `backdrop-filter: blur(6px)` + `rgba(4,6,10,0.72)`. FIXED: new in-modal `#stall-status` line + `showStallStatus()` helper (mirrors the import window's `showImportMessage` pattern, fix 2026-08-28). If a future stall-action error is invisible, check the toast z-index vs the overlay z-index first.
- **Clear chat button (2026-09-21):** `#assistant-clear` in the assistant header wipes `assistantHistory` + `transcriptLines`, clears `#assistant-messages`, restores the greeting, and clears the action bar + `pendingCards`. The chat history is frontend-only (sent per-request as `history`), so no backend reset is needed. The assistant panel greeting was ALSO stale ("only with your approval" — approvals were removed in session 77) and now says "run the full generation plan autonomously".
- **Stall popup missing during AI/manual generations (2026-09-20, VERIFIED live 17:15 run):** the AgentLoop's generate path (`agent_loop.py` `_execute_generate`) and the manual generate path (`main.py` `/api/generate`) called `wait_until_comfy_ready(timeout=900.0)` WITHOUT `on_progress` — only the pod-START path passed it. So during an AI/manual generation NO boot-progress events flowed: no download progress, no `stalled_files` relay, NO STALL POPUP. FIXED: shared module-level `_relay_boot_progress()` in `main.py` passed as `on_progress` in BOTH paths. If a future slow boot shows no popup, check for "[Server] Boot progress:" lines in `dist/dashboard.log` — their absence means the exe is STALE.
- **RESOLUTION ALWAYS FOLLOWS THE MODEL (user mandate 2026-09-20; Krea-2 CHANGED 4K→2K 2026-09-20):** `model_max_resolution()` in `recipe_library.py` maps a model to its max 16:9 resolution — Krea-2 → **2048×1152 (2K)** since session 76 (was 3840×2160 4K UHD), Flux → 2048×1152, SDXL → 1536×864, SD1.5 → 1024×576, unknown → 2048×1152. `build_workflow_from_models` uses it when width/height are 0. `_KNOWN_KREA2_DIFFUSION` covers `realismByStableYogi_v25FP8Turbo.safetensors` (no "krea" in the name). The HF model card does NOT state a max resolution (probed live 2026-09-20). The GPU ladder is resolution-aware: the VRAM bump = min(concurrent × (latent-ratio − 1), 25 GB) — at 2K a Krea-2 set fits a 24 GB card again (~$0.22–0.69/hr); the 4K-era 48 GB+ requirement no longer applies. NOTE (session 225, 2026-10-01): the AI may now CHOOSE the canvas size (each dimension a multiple of 16, canvas ≥ 2 MP, no upper cap; omit = the selected model's max at 16:9) — see the CANVAS SIZE rule in the Tier 0 prompt.
- **Krea-2 at 4K produces a horrid doll-face (2026-09-20, VERIFIED live 18:06 run `181251_ComfyRunPod_00001_.png`):** the experiment-detail run used the session-75 4K default (3840×2160) + CFG=7 and produced a close-up of an overexposed, blurred, doll-like face. Every earlier GOOD image (16:39 experiment-baseline) ran at 1024×1024 with CFG=1.0. Krea-2 turbo is trained around 1K — it cannot invent 4K detail directly (blurry/plastic output) and is a distilled model that needs CFG≈1 (high CFG → overexposure). FIXED: Krea-2 max is now 2K (2048×1152). If a future Krea-2 image looks doll-like again, check the log's "Built a workflow FROM THE QUEUED MODELS ... WxH" line — a resolution above 2048×1152 or a CFG above ~1.5 is the cause.
- **Experiment intent (2026-09-20):** the AI's experiment instructions REQUIRE an `intent` field on every generate step; `_execute_generate` passes it through; the generate endpoint writes it into each saved PNG (`intent` tEXt chunk via `write_intent_metadata`/`read_intent_metadata` in `image_metadata.py`) + the tracking record; the Details pane shows "🧪 Test intent" first and the Rate pane shows it above the feedback box.
- **Viewer arrow buttons removed (2026-09-20):** `viewer-prev/up/down/next` buttons + listeners removed from the viewer top bar; the keyboard arrow keys (←/→/↑/↓) still navigate.
- **AI-plan JSON escaping (2026-09-21, VERIFIED live 11:21 + 11:23 runs):** the 3-image queue request produced an `app-plan` that failed JSON parse twice (`Expecting property name enclosed in double quotes: line 7 column 3 (char 2571/2578)`) because the model's prompt text contained literal double quotes. The hand-rolled `_escape_unescaped_quotes` in `backend/assistant.py` MISSES the case where a prompt ENDS with a quoted word (the embedded closing quote is followed by `",` + the next key, so the discriminator treats it as the REAL closing quote and the real one then swallows the rest of the JSON → repair returns None). FIXED: `json_repair` (a pure-Python LLM-JSON repair lib, added to requirements.txt) is now the FINAL fallback in `_repair_actions_json`; the retry prompt tells the model to write every string with NO double quotes; and the system prompt + knowledge file carry a HARD no-double-quotes rule (multi-image plans are the #1 risk). If a future plan is still dropped, check `dist/dashboard.log` for `[Assistant] Plan block was invalid JSON` — if json_repair bundled, a valid plan should repair, not drop.

- **Experiment identical-image bug (2026-09-20, VERIFIED live run ag_adba6e286c74):** the agent's `generate` step sent ONLY `{workflow, recipe_id}` — the `set_prompt`/`set_steps`/`set_seed` form-fill actions never reached the graph, so every generation reused the ONE workflow built at step 12 (baseline prompt, steps 8) with the fixed seed 123456. All 4 saved files were byte-identical (1337.3 KB each). FIXED: the frontend sends the CURRENT form state (numeric) with every agent form-result ack → `_server_form_state` (agent_loop) → merged into the generate payload `params` (explicit action params win; `resolution` "WxH" → width/height) → `inject_parameters` applies them. If a future experiment batch produces identical images again, check `dist/dashboard.log` for "Parameter injection complete: nothing to inject (0 total)" — that means the form-state plumbing is missing (stale exe).
- **Live Progress log box (2026-09-20):** the frontend `handleProgressEvent` only updated the progress BAR/LABEL for `progress`/`executing` events — it NEVER logged them, so "Generating — step X of Y" and "Running node X" could never appear in the log box. FIXED: it now logs them (deduped via `lastProgressStep`). ALSO: the pod's port-8189 reporter can be unreachable during a fast boot (seen live: 73 s boot with zero boot-progress events), so `wait_until_comfy_ready` now broadcasts a "Waiting for ComfyUI... N s elapsed" boot_progress event every 15 s when the reporter is unreachable.
- **Image details pane (2026-09-20):** `summarize_graph` kept only the FIRST checkpoint. FIXED: it now extracts EVERY model (checkpoint/diffusion/text encoder/vae), EVERY LoRA + strength (incl. rgthree Power Lora Loader nested dicts), and resolution; `recent_generations(include_graph=True)` adds `generated_at` (mtime) + the raw graph; the viewer Details pane renders date/time, resolution, all models, all LoRAs, prompts, settings, seed, and a collapsible "Raw workflow JSON". The assistant snapshot calls `recent_generations(5)` WITHOUT include_graph so it stays lean.
- **Test harness (2026-09-20):** `scripts/test/` is a Playwright UI harness that spawns the real exe, attaches to the ACTUAL WebView2 window via CDP (`WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9334 --remote-allow-origins=*`, `chromium.connect_over_cdp` — NOT `connect_over_endpoint`, which does not exist in this Playwright version), and drives the UI like a user. Run: `.\venv\Scripts\python.exe scripts\test\run.py [case-name]`. The assistant panel is `position:fixed` and slides off-screen via the `.open` class — `is_visible()` returns TRUE for the CLOSED panel, so ALWAYS check `#assistant-panel.open` and dispatch clicks via JS (`el.click()`); Playwright's `page.click()` fails with "element is outside of the viewport" for the tab/send/settings buttons. The plan card's "Approve Plan" button is visible despite `hidden=true` (CSS `.action-buttons{display:flex}` overrides it) — click the SERVER approval card via `.action-card:not(.agent-readonly) button:has-text('Approve Plan')`. The chat request does NOT carry a model — the server's `_active_model` is authoritative; set it via `POST /api/assistant/model` and verify from the log line `[Assistant] Streaming chat to OpenRouter (model=...)`.
- **AI-agent image generation (2026-09-20, verified live):** the AI agent flow works end-to-end through pod creation (prompt → plan → server approval → add_model → build_workflow → launch_pod → generate). The blocker is POD BOOT TIME vs the 5-min test cap: a cold pod needs ~3-4 min (clone ComfyUI + ~18.5 GiB model downloads at ~450 MiB/s + pip install + ComfyUI start); the AI planning + deploy ladder consume ~2 min of the 5-min budget. The app's own generate step waits up to 900s — the 5-min cap is a TEST requirement, not the app's.
- **DEAD civitai URL (2026-09-20):** `https://civitai.com/api/download/models/101800` (TeeKaysTittyTime_SkiSlopeTiddies_SteepSlopeTiddies_XXL_Kr2 LoRA) answers HTTP 404 "Resource not found". The AI keeps proposing it. The bootstrap's download-wait loop treats ANY failed download as FATAL (`exit 1` — "aborting setup so ComfyUI never launches without its models"). FIXES TO APPLY: (1) the bootstrap should SKIP a failed download with a warning instead of aborting; (2) blacklist/replace the dead URL.
- **Frontend model-size display can be wrong (2026-09-20):** the UI showed "17.20 GB / 18.81 GB" for Krea2-realism-V2 while the pod log shows the real file is 1.4 GiB — the size metadata in the recipe library is stale; the download itself is fast.
- **Plan-card button bug FIXED (2026-09-20):** `frontend/app.js` now sets `btns.style.display = "none"` in addition to `btns.hidden = true` for the agent-readonly plan card (CSS `.action-buttons{display:flex}` overrode the hidden attribute). Exe REBUILT.
- **Text-only feedback + image viewer (2026-09-20):** feedback is now TEXT-ONLY (user mandate) — no numeric ratings, no like/dislike buttons, no `liked`/`ratings` fields anywhere in the API or tracking store. The rating window shows the 12 criteria as a 2-column list built from `GET /api/tracking/criteria` (the criteria list itself is unchanged and still powers the AI's knowledge). The image viewer is a new overlay reusing the feedback-modal shell; the fullscreen button uses a new `WindowApi.toggle_fullscreen` pywebview bridge (`window.pywebview.api.window`), and "Save as recipe" uses the new `POST /api/recipes/import-output` endpoint (reads the output PNG from the outputs folder and runs the SAME import pipeline as `/api/recipes/import`). The `AppApi` wrapper in `desktop_app.py` now exposes both `api.clipboard` and `api.window`.


- **AI plan never disappears (2026-09-08, VERIFIED in code):** the AI's
  `app-plan` block can fail to parse when the model writes LITERAL double quotes
  inside a prompt value (e.g. `huge firm "breasts"`) — JSON rejects it with
  `Expecting property name enclosed in double quotes: line 3 column 3`. The
  backend now REPAIRS it (`_escape_unescaped_quotes` escapes embedded quotes;
  `_repair_actions_json` also strips trailing commas) and NEVER silently drops a
  plan: `_extract_actions` returns the raw plan, and `chat`/`chat_stream` pass
  `raw_plan` + `plan_dropped=True` to the dashboard, which renders a visible
  "The AI's plan could not be read" error card. `assistant_knowledge.md` now
  tells the AI to avoid literal double quotes in plan prompt values. This is a
  one-time, self-diagnosing failure — do not re-investigate.
- **WORKING BASELINE (2026-08-31 1:30pm):** the live exe that worked yesterday
  was commit `ea78dc0` (08-31 13:55, rebuilt as `d5ad2f0` 16:37). It reliably
  launched pods, downloaded ComfyUI + models, and generated images. Today's
  7 commits (de82eb3, d18dd08, f48bb43, c45ed32, 3501cfd, b3ae1ca) all touched
  backend/ and/or the embedded `pod_status_helper.py`; the "Downloading ComfyUI
  itself" stall first appeared in runs AFTER those changes. When comparing
  behavior, ALWAYS diff against `ea78dc0` first.
- **ComfyUI LoRA endpoint skew (2026-09-01, VERIFIED live):** this ComfyUI build
  serves `/api/object_info/loras` as `{}` while `/api/object_info/LoraLoader` →
  `lora_name` lists every LoRA file. The auto-inserted LoRA chain reads the
  former, so fresh AI workflows silently generated with ZERO LoRAs; the boot
  probe (which reads the loader schema) saw all of them. FIXED: `list_loras()` /
  `list_models_by_type('loras')` now read the loader schema first
  (`backend/comfy_client.py`), and generate fails loud (409) when queued LoRAs
  are unresolvable (`backend/main.py`). Boot logs the LoraLoader schema count so
  future version-skew is visible. NEVER trust `/object_info/{type}` alone for
  on-pod model lists — use the loader-node schema as the primary source.
- **Pod-side bootstrap is the suspect for the "Downloading ComfyUI itself"
  stall:** `pod_status_helper.py` is embedded into EVERY pod launch (read via
  `_pod_status_helper_source`). The 10:21 and 10:28 runs stuck at that stage
  with 0/0 MB and no stall popup. The helper parses as valid Python (verified),
  but the pod-side run must be confirmed via /alllogs / bootstraplog. Check
  `git diff ea78dc0 -- backend/pod_status_helper.py` to see exactly what changed.
- **_server_selected_recipe UnboundLocalError (2026-09-01, seen live 09:22 run):
  `_execute_backend_action` in `agent_loop.py` assigns to `_server_selected_recipe`
  (use_recipe handler) WITHOUT a global declaration, so Python treats it as a
  LOCAL for the whole function and the launch_pod READ ("if not models and
  _server_selected_recipe") fails with UnboundLocalError — surfaced as "Object of
  type function is not JSON serializable" through JSON serialization. FIXED:
  `global _server_selected_recipe, _server_workflow_id` at the top of the
  function. If an agent launch dies with that serialization error again, check
  for a missing global on a module-level variable first.
- **Recipe generate hang (2026-09-01, seen live 10:01 run):** the pre-submission
  model-presence wait (added session 60) calls `list_models_by_type` which has a
  60s retry INSIDE; on a 37-node recipe graph the wait blocked for 5+ minutes,
  breaking a recipe that worked yesterday (tmpu1ev8al9). FIXED: recipe graphs
  SKIP the wait (models were queued + pod-confirmed at boot); fresh graphs get a
  hard 30s cap. A recipe submitting instantly is the expected behavior now.
- **REST gpuTypeIds enum rejects 4 catalog GPUs (2026-09-01, VERIFIED live by
  probe):** the GraphQL `gpuTypes` catalog returns ids the REST
  `PodCreateInput.gpuTypeIds` enum does NOT accept — `NVIDIA RTX PRO 4500
  Blackwell Server Edition`, `NVIDIA RTX PRO 6000 Blackwell Server Edition MIG
  1g.24gb`, `NVIDIA RTX PRO 6000 Blackwell Server Edition MIG 2g.48gb`, and
  `unknown`. Deploying one returns HTTP 400 "At /pods/properties/gpuTypeIds/
  items/enum: value must be one of ...". FIXED: `REST_INVALID_GPU_IDS` filters
  them from the catalog + ladder; a 400 now skips to the next GPU instead of
  killing the ladder. If a future deploy 400s, check the gpuTypeIds enum first.
- **08:15 run failure (2026-09-01, diagnosed from the log):** the AI's first
  plan queued only the Krea-2 checkpoint + 4 LoRAs (no text encoder, no VAE);
  the plan's build_workflow step FAILED but the plan executor SILENTLY
  CONTINUED to launch_pod. After the AI self-corrected, the live downloads were
  queued but the generate HUNG for 5+ minutes with NO progress and NO stall
  popup — live downloads had no watcher (only boot downloads did). FIXED: the
  plan executor stops on a failed step; live downloads now have a watcher
  (cmd_watch_live) that writes progress + stall flags into /downloads; the
  frontend waits for the download to finish before generating.
- **07:45 run failure (2026-09-01, diagnosed from the log):** the frontend
  generate path (`main.py /api/generate`) had NO pre-submission model-presence
  wait — only the AgentLoop path did. A model added to a running pod via
  add_model downloads in the background; ComfyUI's /object_info folder scan lags
  the file write, so a just-queued download may not be visible when generate
  fires. The 07:45 run submitted ~66 s after the text encoder's live download
  started and ComfyUI rejected with `clip_name: 'qwen3-vl-4b-instruct-abliterated-fp8.safetensors'
  not in []`. FIXED: `/api/generate` now resolves the graph's required model
  files, checks each is visible on the pod, and waits up to 60 s before failing
  with a clear 409. ALSO: the BUILDING BLOCKS snapshot only listed
  checkpoints/loras/vaes (and only recipe-referenced ones), so the AI could not
  see text encoders / diffusion models — now ALL library models of every type
  are listed with real URLs.
- **Generate NameError (2026-08-31, VERIFIED live 08:02:44):** the generate
  function in `backend/main.py` referenced `queued_by_type` which was only
  defined inside `_align_graph_loader_names`, so EVERY generate that passed the
  pre-checks crashed with `NameError: name 'queued_by_type' is not defined`
  (HTTP 500). FIXED: generate now builds its own `queued_by_type` map from the
  queued models before the checkpoint check. If a future generate 500s, check
  for an undefined variable in the generate function first.
- **AI has NO GPU control (user mandate 2026-08-31):** `set_gpu`/`set_gpu_label`
  are removed from `FORM_FILL_ONLY` in `backend/agent_loop.py`; the AI's
  `launch_pod` uses the user's dropdown GPU (passed to `/api/agent/start` as
  `user_gpu_id`) or the app's VRAM-aware auto-pick. Any `gpu_id` the model puts
  in the action is ignored. The frontend rejects set_gpu with a loud error.
- RunPod deploy MUST use REST (`https://rest.runpod.io/v1/pods`); GraphQL
  mutation broken. Details in AGENTS.md 18.
- Port 8189/http MUST stay in BOTH template ports AND pod deploy body.
- aria2c needs `--file-allocation=none` and `--summary-interval=2`.
- ComfyUI /object_info lags freshly-written files — probes must retry.
- **The shared module-level httpx.AsyncClient in runpod_manager silently fails**
  against the pod proxy; fresh per-call clients work.
- **ComfyUI bootstrap is `git clone --depth 1` (no pin)** — do NOT re-add a
  pin without a real pod test.
- **Civitai Red access (verified live 2026-08-27):** the Civitai API key DOES
  grant access to the `civitai.red` mirror. Gated model download links on
  civitai.red (e.g. `https://civitai.red/api/download/models/<vid>?fileId=<fid>`)
  answer HTTP 401 WITHOUT the bearer token and HTTP 307 (redirect to Cloudflare
  R2 / delivery worker) WITH it. The app must treat ANY `civitai.*` domain as
  Civitai — `is_civitai_url()` in `backend/civitai.py` does this. Before
  2026-08-27 the app only matched `civitai.com`, so civitai.red gated models
  were downloaded without auth, got 401, and every such download failed (seen
  live: 5 of 8 models failed to boot). The e2e harness now pre-flights every
  model URL (with the key) before creating a pod.
- **GHCR image MUST be PUBLIC (verified live 2026-08-28):** RunPod has NO GitHub
  credentials, so it can ONLY pull PUBLIC images. A private GHCR package fails
  pod creation with `IMAGE_AUTH_ERROR: unauthorized to use image
  ghcr.io/<user>/comfy-base:latest`. After any push, verify anonymous pull
  returns HTTP 200: `httpx.get("https://ghcr.io/token?scope=repository:<user>/
  comfy-base:pull")`. Set public at `https://github.com/settings/packages` (the
  reliable path — a fine-grained PAT returns 404 on the visibility PATCH even
  with read access). `scripts/make_image_public.py` automates it when the token
  has `write:packages`.
- **runpod/pytorch ENTRYPOINT conflict (verified live 2026-08-28):** the base
  image ships `ENTRYPOINT ["/opt/nvidia/nvidia_entrypoint.sh"]`. RunPod overrides
  CMD with our bootstrap (`dockerStartCmd`) but the ENTRYPOINT runs FIRST and
  conflicts, so the container EXITS ~2s after create and the pod reports
  `desiredStatus=EXITED`. The generated Dockerfile ends with `ENTRYPOINT []`.
  **A stale image built before the fix still carries the NVIDIA entrypoint and
  EXITS on every launch** — the image MUST be rebuilt after any Dockerfile change.
  The manifest now records a `dockerfile_fp` so a Dockerfile change auto-detects
  a stale image (falls back to the full bootstrap) and triggers a rebuild.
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
- **Recipe graphs already contain their own LoraLoader nodes** — the automatic
  LoRA chain insertion must be skipped for recipe-driven generation.
- **The recipe library is the ONLY source of models/LoRAs/settings for the AI
  (user mandate 2026-08-26).** The AI uses `propose_combos` (library-sourced 3
  combos), never `browse_models`/`search_civitai` for model selection. Civitai/
  HF APIs are used only to resolve a pasted link when filling a recipe's
  missing download URL. Workflows live in the library (no `workflows/*.json`
  templates). Recipes are editable via `POST /api/recipes/{id}/update`.
- **Custom-node git URLs are external identifiers (AGENTS.md rule 13)** — never
  invent them. The registry is seeded with well-known packs; unknown packs are
  surfaced for the user to fill in.
- **Custom-node AUTO-RESOLVE (2026-08-27):** `resolve_custom_nodes` in
  `backend/custom_node_registry.py` now falls back to the ComfyUI Manager
  registry (`raw.githubusercontent.com/ltdrdata/ComfyUI-Manager/main/
  custom-node-list.json`, VERIFIED live — a dict with key `custom_nodes`, each
  entry has `id`/`title`/`reference`/`files`). It fuzzy-matches the recipe pack
  name to the registry id/title/reference, preferring the LONGEST matching key
  to avoid ambiguity. VERIFIED: `comfyui-kjnodes` -> `kijai/ComfyUI-KJNodes`
  (NOT JaredTherriault's JNodes), `was-ns` -> `ltdrdata/was-node-suite-comfyui`,
  `rgthree-comfy` -> `rgthree/rgthree-comfy`. The recipe `rc_858fcb9f7e013e9a`
  failed at generate with "Node 'Patch Sage Attention KJ' not found" because
  `comfyui-kjnodes` had no local URL — now auto-resolved.
- **Dynamic VRAM floor = CONCURRENT-LOAD ONLY (2026-08-27, revised):** the
  deploy ladder computes the minimum GPU VRAM as the SUM of only the models
  that load into VRAM AT THE SAME TIME during a generation — diffusion/
  checkpoint + text encoder + vae — using real file sizes (size_mb from the
  frontend), +2 GB headroom. LoRAs/upscale/controlnet/embeddings are EXCLUDED
  (they swap in/out one at a time). This was REVISED from the earlier SUM-ALL
  rule (user mandate earlier 2026-08-27) which summed EVERY queued model and
  over-sized the floor: Krea-2's ~24 GB of files forced a 48 GB card even
  though only ~19 GB loads at once, roughly doubling the hourly cost. Now a
  24 GB card runs Krea-2 (~$0.22/hr vs ~$0.44/hr). The log line reads "need >=
  X GB ...; Y GB loads at once". The DISK sizing still sums ALL models (the
  pantry must hold every file) — unchanged. Exe REBUILT.
- **Read-only web search (2026-08-27, VERIFIED live):** `backend/web_search.py`
  provides `web_search()` and `fetch_url()`. Backends: Brave (`BRAVE_API_KEY`)
  → Serper (`SERPER_API_KEY`) → DuckDuckGo HTML (no key). The user's Serper key
  is in `.env` (gitignored). VERIFIED: searching "ComfyUI JWFloatDiv node pack"
  returns `jamesWalker55/comfyui-various` as the provider. The assistant emits
  a ```web-tool block ({"search": ...} or {"fetch": ...}) and the app executes
  it READ-ONLY with NO approval, capped at 3 per turn; state-changing actions
  still require approval. The loop lives in `backend/assistant.py`
  (`_extract_web_tools` + `_run_web_tools`, wired into both `chat()` and
  `chat_stream()`).
- WebView2 blocks `navigator.clipboard` — use the pywebview ClipboardApi.
- Feedback lives in BOTH `model_tracking.json` AND the PNG's `feedback` tEXt
  chunk. `model_tracking._basename` must stay module-level.
- **Boot budget (2026-08-26):** `180 s base + (queued MB / 15 MB/s)`, capped
  1500 s. The old `60 s + MB/25` killed healthy 8-model pods with a false
  "did not become ready" while ComfyUI was still installing (git clone + pip
  install of torch takes ~2-3 min). The 5-min zero-byte auto-terminate is the
  real money-safety net.
- **Download stall detector + HF pre-resolution (2026-08-27):** the bootstrap
  waits for EVERY download before launching ComfyUI, and the old stall detector
  only fired on ZERO growth — so a file crawling at 0.5 MB/s was never flagged
  and held the whole boot hostage (seen live: qwen3vl text encoder at 99%).
  Now `cmd_watch` in `pod_status_helper.py` kills a download that stays below
  **10 MB/s** for **300 s** (warns at 60 s), with a secondary trigger when the
  ETA stays above **5 min** for 60 s (only when speed is ALSO below threshold),
  plus an absolute per-download hard timeout (≥10 min, scaled for large files).
  The kill reason is written to the download log. Separately,
  `resolve_hf_download_url` in `runpod_manager.py` pre-resolves HF
  `resolve/main/...` links to their final CDN URL (302/307) before embedding in
  the bootstrap, so aria2c hits the CDN directly instead of the throttled
  `resolve` hop; the HF bearer header still attaches via the `is_hf` flag.
- **Pod-side logs (2026-08-26):** the port-8189 reporter serves `/bootstraplog`,
  `/comfylog`, `/dllog`, `/gpulog` (nvidia-smi sampler every 5 s), `/ls`, and
  `/alllogs`. The dashboard surfaces them via `GET /api/pod/logs?which=...` and
  a "Pod Logs" UI card. GPU health is ONLY visible through `/gpulog`.
- **propose_combos building_blocks (2026-08-26):** the response now includes a
  `building_blocks` object (checkpoints, loras, vaes, settings) so the AI can
  tune each setting independently. The `combos` list contract is preserved for
  the frontend cards.
- **Per-node custom-node install (2026-08-27):** the bootstrap installs each
  custom node's `requirements.txt` SEPARATELY with a timeout and visible output.
  The old single `pip install -r */requirements.txt 2>/dev/null || true`
  silently swallowed every error — when one pack's deps failed (e.g. WAS's
  heavy opencv/scipy), pip aborted the whole glob and NONE of the nodes loaded,
  so ComfyUI rejected the workflow with "Node 'X' not found" (seen live: 'Text
  Multiline', 'Patch Sage Attention'). A failure in one pack can no longer
  block the others.
- **Custom-node pre-flight + structured 400 (2026-08-27):** before submitting,
  the backend probes `/api/object_info` for every class_type the recipe/workflow
  needs and fails fast with an actionable message naming the missing node.
  `submit_workflow` also parses ComfyUI's `missing_node_type` 400 body into a
  clear "ComfyUI is missing a custom node: 'X'" error.
- **Real-time AI error feed (2026-08-27):** the frontend `generate()` catch now
  calls `window.__assistantError` on HTTP 502 (previously only the WebSocket
  `generation_error` path did), so the AI auto-diagnoses and proposes a fix plan
  in real time. The backend records the last generation error
  (`set_last_generation_error`) and surfaces it in the assistant snapshot as
  "LAST GENERATION ERROR (diagnose this)".
- **Class-type auto-resolution + `add_custom_node` (2026-08-27, VERIFIED):**
  `resolve_class_nodes()` now skips ComfyUI's CORE nodes via the module-level
  `BUILTIN_CLASS_TYPES` set (82 entries) — they are never resolved nor reported
  missing. `resolve_class_node_map()` returns a reliable {class_type: git_url}
  map for the generate pre-flight. VERIFIED: `resolve_class_nodes(["KSampler",
  "JWFloatDiv"])` → `{"urls": [comfyui-various], "missing": []}`. Recipe
  augmentation (`recipes_list` + `recipes_detail`) now merges the recipe's
  declared `custom_nodes` pack URLs AND the class_types its workflow graph
  actually uses (deduped). The generate-time 409 pre-flight error now names the
  exact pack URL to install for each missing node. The AI can propose
  `{"type": "add_custom_node", "pack", "url"}` (found via read-only web-tool
  search); approving saves the pack→URL to the custom-node registry AND appends
  it to the Custom Nodes box. Auto-resolve ALSO persists now (2026-08-27): a
  resolved class→URL is saved to `custom_node_registry.json` keyed by repo name,
  so it is remembered next run. Exe REBUILT.
- **Model-type routing bug (2026-08-27, VERIFIED from a real run):** Krea-2
  recipes type their models `diffusion_models`/`text_encoders` (the graph uses
  UNETLoader + CLIPLoader, which read `models/diffusion_models/` and
  `models/text_encoders/`). The frontend model-type dropdown only offered
  `checkpoints/vae/loras/...`, so "Use" silently fell back to `checkpoints` and
  the bootstrap downloaded those files to `models/checkpoints/` → ComfyUI
  rejected the graph with `clip_name/unet_name not in []`. Fixed by adding the
  two types to the dropdown AND creating the two folders in the bootstrap
  `mkdir`. Also: the pod-control GPU dropdown now shows the ACTUAL running GPU +
  its real billed rate (the ladder may deploy a cheaper GPU than selected); the
  AI panel auto-opens on a generation error; a pod that fails to boot ComfyUI is
  auto-terminated; `POST /api/pod/start` refuses 0-model launches; and the AI's
  full action payloads + approve/deny decisions are now logged.
- **Boot sub-stage progress (2026-08-27):** the pod status reporter
  (`pod_status_helper.py`) gained a `detail` command that records a sub-stage
  line (e.g. "Cloning ComfyUI", "Installing Python deps for custom node X").
  The bootstrap (`runpod_manager.py`) emits these detail lines around the
  ComfyUI clone/pip and each custom-node clone/pip. The detail is relayed
  through the `boot_progress` websocket event and shown in a new
  `progress-detail` line under the progress bar. This makes a slow boot read
  clearly instead of looking stuck at "Downloading ComfyUI itself 0/0 MB".
- **Image-save subfolder bug (2026-08-27, VERIFIED live):** a recipe's
  `SaveImage` node can set a `filename_prefix` like `Krea2/...`, so ComfyUI's
  history `filename` field itself carries a subfolder path (e.g.
  `Krea2\26-08-10_0252_krea2_00001_.png`). Joining that raw value to the date
  folder created a `Krea2` subfolder that didn't exist → the local save crashed
  with `[Errno 2] No such file or directory`. `download_outputs` in
  `comfy_client.py` now strips every directory component from the pod-side
  filename (and ignores the `subfolder` field) so the image ALWAYS lands
  directly in `outputs/YYYY-MM-DD/` with NO subfolder. This is the recurring
  "fix not active in the exe" class — always rebuild the exe after touching
  `comfy_client.py`.
- **Two-phase GPU deploy + fallback strategy (2026-08-27, VERIFIED):** when the
  selected GPU is sold out, the app now ASKS the user which fallback to use
  (user chose "ask me every time"). `create_pod` takes `fallback_strategy`
  (`None`/`same_grade`/`cheapest_fit`); when `None`, the ladder is restricted to
  the user's own pick and a sold-out pick raises `PodSoldOutError`, which
  `main.py` turns into `{"status": "needs_choice", ...}` (HTTP 200). The
  frontend shows a "GPU sold out" modal with two buttons. **422 BUG (VERIFIED
  live):** binding `addEventListener("click", startPod)` passes the click EVENT
  as the first arg, so `fallback_strategy` became an object and Pydantic
  rejected the request with 422. Fix: bind as `() => startPod()` AND guard
  `startPod` to ignore non-string args. Always wrap event listeners that feed a
  function parameter.
- **`_creating` in-flight guard never reset on error paths (2026-08-27, VERIFIED
  live from `dist/dashboard.log`):** after the sold-out modal appeared and the
  user clicked "Cheapest GPU that can still run the models", the follow-up
  pod-start request was REFUSED with "Refusing to create pod: ... creating=True"
  — so the chosen GPU was never deployed. Root cause: `create_pod` sets
  `self._creating = True` but only reset it on the bootstrap-exception, success,
  and terminate paths — NOT on the `PodSoldOutError` / "all attempts exhausted" /
  per-attempt failure raises. Fix: reset `self._creating = False` before EVERY
  raise in `create_pod` (the `PodSoldOutError` path, the "all attempts
  exhausted" path, and both per-attempt failure raises). The frontend was
  already correct (it re-sends `fallback_strategy` on the second request). Exe
  REBUILT.
- **Tiered GHCR boot acceleration (2026-08-27, IMPLEMENTED):** GHCR is currently
 100% free for BOTH public AND private images (the 500 MB limit applies only to
 GitHub Actions artifacts + npm/Maven/nuget, NOT containers). Hard limits: 10 GB
 per image LAYER; 10-minute push timeout; public images cannot revert to private
 (delete + re-publish only). RunPod has NO free native image storage — its
 "Container Registry" is a credential manager, not a host. The baked image lives
 on GHCR (free) and is pulled into the pod's ephemeral container disk (pro-rated
 pennies); $0-idle is untouched (pods stay ephemeral, volume=0, terminate-on-end).
 Tier 1 (<1 GB) downloads at boot; Tier 2 (1-10 GB) baked per-family; Tier 3
 (>=10 GB) downloads at boot. Config: `GHCR_ENABLED/GHCR_USER/GHCR_IMAGE_PREFIX/
 GHCR_TAG/GHCR_TOKEN` in `.env`. Build via `scripts/build_image.bat` or the
 "Baked Image" card's Rebuild button or the end-of-session auto-rebuild. The
 bootstrap skips the ComfyUI clone/pip floor via a `requirements.txt.installed`
 marker file baked into the image. A pre-push secret scan aborts the build if it
 finds any token/`Authorization:`/`Bearer` in a text layer. Endpoints:
 `GET /api/image/status`, `POST /api/image/rebuild`.
- **GHCR token (2026-08-27, VERIFIED live):** a FINE-GRAINED `github_pat_` token
 could LOGIN but NOT push (`permission_denied: token provided does not match
 expected scopes`) because it lacked the "Packages: Write" ACCOUNT permission.
 A CLASSIC `ghp_` token with `write:packages` PUSHES SUCCESSFULLY (proven: the
 tiny `comfy-test-push:test2` image reached GHCR). The `.env` now holds the
 classic token. If pushes fail with a scope error, the token needs Packages:
 Write (fine-grained) or `write:packages` (classic).
- **dockerd CANNOT run inside a standard RunPod community pod (2026-08-27,
 VERIFIED live: `PODBUILD-DONE: FATAL dockerd`):** the unprivileged container
 lacks iptables/overlay/nested-container support. The pod-build tool now uses
 **buildah --isolation=chroot --storage-driver=vfs + skopeo** (no daemon, no
 privileges) as the replacement — NOT yet proven end-to-end.
- **Pod build "stuck at watching /bootstraplog" (2026-08-27):** the status
 reporter (port 8189) is unreachable while the pod cold-boots (pulls the image,
 starts the container). The waiter now fails fast: checks RunPod REST status
 (EXITED/FAILED abort) and gives up after 240s of continuous 404s.
- **Duplicate build processes look "stuck" and fight over Docker:** before any
 build, confirm no `build_image_on_pod.py --test` / `-m backend.build_image_cli`
 python processes are already running (this session had 4 duplicates from
 interrupted runs).
- **Generation queue (2026-09-21, session 79):** the app now has an APP-LEVEL
  generation queue (`backend/generation_queue.py`) — each job is fully
  self-contained (own models + params + intent); a single asyncio worker is the
  ONLY GPU consumer (ensure pod → prefetch next job's models → live-download →
  build workflow from the job's own model set → submit → wait for that job's
  exact prompt_id via `/history` → next). The manual Generate button, the AI's
  `enqueue_generation` action, and the experiment 🧪 flow all enqueue. The pod
  stays up until the queue drains; an AI-started pod (`PodState.ai_started`)
  auto-terminates when it empties; the idle watchdog and the agent's finally
  block both check the queue first. The old `generate` action still works
  (legacy) but is deprecated in the AI instructions. Queue endpoints:
  `POST/GET /api/queue`, `DELETE /api/queue/{id}`, `POST /api/queue/{id}/cancel`,
  `POST /api/queue/clear`, `POST /api/queue/reorder`. The queue is in-memory
  and resets on app restart (pods are ephemeral).
- **User mandate 2026-08-27:** the AI must NOT run the pod-build `--test` or
  launch pods itself anymore (AGENTS.md 8a). The user runs all tests; the one-time
  exceptions in this session are over.
- **submit_workflow MUST return the real prompt_id (2026-09-13, VERIFIED live):** a
  dead-code indentation bug put `return prompt_id` inside the `if not prompt_id:`
  error block, so every successful submit returned `None`; `listen_progress(None, ...)`
  filtered out all real events and the 120 s stall watchdog fired a FALSE "Progress
  stalled ... VRAM [0.0]" alarm even though the pod completed the image ("Prompt
  executed in 33-35 s" in the pod-side log). Fixed 2026-09-13; the stall watchdog now
  checks ComfyUI `/history` before declaring a stall. "VRAM 0.0" after a stall is a
  red herring — the model is unloaded by then.
- **Deploy ladder continues on transient RunPod errors (2026-09-13, VERIFIED live):**
  RunPod's generic `HTTP 500 "Something went wrong. Please try again later or contact
  support."` is TRANSIENT — the ladder now walks to the next option instead of
  aborting the whole launch (seen live 15:14: attempt 2's 500 killed a launch with 56
  options left). Only auth (401/403) and local-network errors abort.

## 5. Transfer sentence (for the user)

**SESSION 234 — READ THIS FIRST.** Read HANDOFF.md and AGENTS.md (now at
`.roo/rules/AGENTS.md`) in the project root, then continue with the pending work
in HANDOFF.md section 3. Session 234 CLOSED the four reference-image gaps in
section 3B (a character's `face_reference` is now applied to its generations, the
`create_character` shape lists `face_reference`, body types carry a
`reference_image`, and a `reference_images` fetcher exists) — the exe is rebuilt
(ALL MARKERS IN BUNDLE). The remaining work is USER VERIFICATION: section 3A (the
7 "mods to make" items) and the section 3B reference-image stages — both spend
pod money, so only the user runs them.

- The user can attach an episode for feedback; the AI stays blindfolded per the
  guidelines system.
- HF upload: CONFIRMED a CONFIG issue (2026-09-20, log 13:36:09 + 19:55:04):
  `HF_TOKEN` in `dist/.env` is rejected by HuggingFace (HTTP 401 on
  `/api/whoami`). A live whoami check (2026-09-21) shows the CURRENT token is
  STILL rejected (HTTP 401 "Invalid username or password"). CORRECTION
  (2026-09-21): 37 chars IS the normal HF token length — the earlier "valid
  token is 39 = truncated" claim was WRONG. The user's freshly-generated Write
  token was ALSO rejected even though it is byte-clean — the cause is on the
  HF side (wrong account / unverified email / revoked / fine-grained with no
  permissions). There is NO root `.env` — only `dist/.env`.
  Re-paste the FULL token (Write permission) into `dist/.env` and restart the
  app. Not an app bug.

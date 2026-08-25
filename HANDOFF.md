# HANDOFF — Continue in a fresh chat

**Read this file first, then [`AGENTS.md`](AGENTS.md) (behavior rules), then continue with the pending modifications in section 3.**

---

## 1. Project summary (what exists)

A native Windows desktop app (pywebview + FastAPI) that rents **ephemeral RunPod GPU pods**, runs **ComfyUI** on them, generates images, and saves outputs locally. Core guarantee: **$0.00 idle cost** — pods are destroyed on Terminate, on app close, or after 15 min idle (watchdog).

- **Repo:** https://github.com/VivekIly/comfy-runpod-dashboard.git (branch `main`)
- **Run:** double-click the Desktop shortcut, or `dist\ComfyRunPodDashboard.exe`. Source mode: `run_dashboard.bat`.
- **Logs:** `dist\dashboard.log` (ALWAYS read this first when diagnosing — per AGENTS.md §10a).
- **Config:** `dist\.env` (RUNPOD_API_KEY, CIVITAI_API_KEY, HF_TOKEN, OPENROUTER_API_KEY, OPENROUTER_MODEL, IDLE_TERMINATE_MINUTES, APP_PORT).
- **Build exe:** `scripts\build_exe.bat` (auto-kills a running app instance first). Shortcuts: `scripts\create_shortcuts.ps1`.
- **Python venv:** `venv\` (Python 3.14). All pip via `.\venv\Scripts\python.exe -m pip ...`.

## 2. Verified live-API facts (do NOT re-diagnose)

- **RunPod GraphQL** (`https://api.runpod.io/graphql`): authenticate with `Authorization: Bearer <key>` header ONLY. Adding the `apiKey` URL param makes `myself` queries return null.
- **RunPod account balance is NOT exposed via API** (GraphQL or REST). The dashboard's Balance slot shows "runpod.io ↗" linking to the billing page.
- **Pod deploy mutation** (`podFindAndDeployOnDemand`) — field names verified live 2026-08:
  `gpuTypeId` (singular string, e.g. "NVIDIA RTX A5000"), `ports` (single string "8188/http"), `volumeInGb` (0 — never use network volumes), `minMemoryInGb`, `templateId`, `dockerArgs` (the bootstrap bash script), `env` ([{key, value}]).
- **Private template** already created on the user's RunPod account: name `Comfy RunPod Ephemeral`, id `geedfscsmw`, image `runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404` (verified — the previously guessed tag `runpod/pytorch:2.4.0-py3.11-cuda12.4.1-devel` does NOT exist in the registry). `_ensure_template()` in `backend/runpod_manager.py` reuses it by name.
- **GPU supply constraints** are normal: deploy fails with `SUPPLY_CONSTRAINT` / "no longer any instances". `create_pod` accepts `gpu_candidates` (cheapest ≥24GB VRAM first, up to 4) and auto-falls-back through them.
- **OpenRouter**: free models return HTTP 200 with an `error` BODY when overloaded (retried 3× automatically). The user's current model is `nvidia/nemotron-3-ultra-550b-a55b:free` — weak instruction-following; consider suggesting a paid model.
- **ComfyUI** on the pod: `POST /prompt`, WS `/ws?clientId=...`, `/history/{id}`, `/view`. Proxy URL: `https://{pod_id}-8188.proxy.runpod.net`.
- **Secrets hygiene**: tokens travel as pod env vars (HF_TOKEN, CIVITAI_API_KEY) and are auto-redacted from logs (`_redact()` in runpod_manager). The old log containing an embedded HF token was cleared; user was advised to rotate that token.

## 3. COMPLETED MODIFICATIONS (implemented 2026-08-25, pending user verification)

1. **Balance link change**: `frontend/app.js` `cost-balance` click handler now opens **`https://console.runpod.io/`** (was `https://www.runpod.io/console/billing`). Also logs the click to the browser console.
2. **"rest.runpod.io" log confusion fixed**: those raw lines came from the httpx library's own logging (the "mozilla" mention is its default User-Agent — harmless). Changes:
   - `desktop_app.py` and `backend/main.py`: httpx/httpcore loggers set to WARNING so raw library lines no longer appear.
   - `backend/runpod_manager.py`: every RunPod call now logs a clear `[PodManager] Calling RunPod API (machine-to-machine): ...` line at INFO; the 10-second status poll logs at DEBUG only so it doesn't spam.
   - Explanation for the user: these are the app talking to RunPod's programming interface over the network — NOT web pages; nothing is meant to open in Chrome.
3. Exe rebuilt via `scripts\build_exe.bat`; committed and pushed per AGENTS.md §1.

## 4. Key file map

- `desktop_app.py` — pywebview window; boots uvicorn in a thread; terminates pod on close. Opens **maximized**.
- `backend/main.py` — FastAPI: `/api/pod/start|status|terminate`, `/api/gpus`, `/api/generate`, `/api/workflows`, `/api/outputs`, `/api/account`, `/api/assistant/chat`, `/api/assistant/knowledge/apply`, `/api/models/verify`, WS `/api/ws/progress`. Serves `frontend/` and `outputs/`.
- `backend/runpod_manager.py` — pod lifecycle, bootstrap script generation (aria2c), idle watchdog, `_ensure_template()`, `_redact()`.
- `backend/comfy_client.py` — workflow injection (graph-traced positive/negative), progress WS, output downloads to `outputs/YYYY-MM-DD/`.
- `backend/assistant.py` — OpenRouter chat; loads `backend/assistant_knowledge.md` fully into every system prompt; parses ```app-actions proposal blocks (greedy regex tolerates inner backticks and a missing closing fence).
- `backend/assistant_knowledge.md` — the assistant's reference manual (architecture, verified API facts, quality-first + NSFW directives, startup defaults, action protocol). User-approved edits applied via find/replace with strict matching.
- `frontend/` — glassmorphic dark UI. `app.js`: status polling (5s), balance (30s), progress WS, gallery, assistant panel (right-edge notch, draggable 400–900px width via `--ai-width` CSS var, default 510px), per-edit Approve/Deny + Approve All/Deny All bar, markdown renderer (headers/lists/tables/hr), copy-transcript button, URL verification badges on model proposals.
- `workflows/` — `sd15_text2img.json`, `sdxl_text2img.json` (default on startup).
- `scripts/build_exe.bat`, `scripts/create_shortcuts.ps1`, `scripts/generate_icon.py` (green diamond brand icon).

## 5. Assistant action protocol (how proposals work)

The assistant proposes via ```app-actions fenced JSON; the frontend renders red (current, read-only) / green (editable) pairs, each with its own Approve/Deny, plus an Approve All / Deny All bar. No-change proposals are skipped. `add_model` URLs are auto-verified via `/api/models/verify` (✓/⚠ badge). The transcript Copy button includes proposals as `[Proposed: ...]` lines. The assistant is instructed to never claim it applied anything and never invent URLs.

## 6. Open watch items

- First successful pod launch end-to-end (template + deploy fields are now verified, but a full launch hasn't completed yet).
- If the bootstrap fails inside the pod (ComfyUI install), the pod runs but ComfyUI won't become ready — need the pod's console logs from runpod.io.
- Free OpenRouter model reliability; user may switch `OPENROUTER_MODEL`.

# Stall Popup + Blacklist + HF Upload — Corrected Implementation Plan

Status: APPROVED by user (2026-09-01). Decisions incorporated:
- Baked-image toggle: default OFF every app start, NEVER persisted (remove the localStorage block).
- AI pod launches also default to OFF (baked image).
- Stall thresholds are POPUP-ONLY — they never kill the download or terminate the pod. The backend's existing 5-minute auto-terminate stays as the only kill mechanism.
- The 30 s no-progress clock starts from the moment the download starts (no warm-up grace).
- The 60 s hard timeout is flat (NOT scaled to file size).
- The stall popup persists even if the pod is later auto-terminated — it is about the model + URL, not the pod session.
- "Search for new URL with AI" reuses the recipe-import search logic (`/api/recipes/autocomplete` pattern), NOT the assistant chat.
- "Replace URL" only updates the queued model's URL — it has NOTHING to do with the active pod (no live download).
- Blacklist = HIDE from the AI + WARN the user. It is NOT a usage restriction. No server-side rejection.
- HF upload = download the model from its URL to the local computer, then upload to HF. Temp file cleaned up after.

---

## 1. Baked-image toggle — default OFF, never persisted

| File | Line | Change |
|------|------|--------|
| `frontend/index.html` | 53 | Remove `checked` from `<input type="checkbox" id="use-baked-image" checked>` |
| `frontend/app.js` | 941 | Change fallback `: true` → `: false` in the `use_baked_image` payload line |
| `frontend/app.js` | 4461–4472 | **REMOVE the entire localStorage persistence block** (the "remember my choice" feature). This is the 5th spot the original plan missed — it restores the toggle ON across sessions, defeating the goal. |
| `backend/main.py` | 244 | `use_baked_image: bool = True` → `False` |
| `backend/runpod_manager.py` | 730 | `use_baked_image: bool = True` → `False` |
| `backend/agent_loop.py` | 579 | `use_baked_image=True` → `False` (AI launches also default OFF) |

Result: every app start shows the toggle OFF. Toggling ON during a session works, but closing and reopening resets to OFF. Nothing is saved.

---

## 2. Stall detection — popup-only thresholds in `pod_status_helper.py`

File: `backend/pod_status_helper.py`, function `cmd_watch()` (lines 245–349).

| Parameter | Old | New | Meaning |
|-----------|-----|-----|---------|
| `SLOW_MBS` | 10.0 | 100.0 | Speed below 100 MB/s counts as slow |
| `SLOW_KILL_S` | 300 | 60 | Flag stalled after 60 s below 100 MB/s |
| `NO_PROGRESS_S` | — | 30 | NEW: flag stalled if file size hasn't grown for 30 s (clock starts at download start) |
| `HARD_TIMEOUT_S` | `max(600, size/10)` | 60 | NEW: flat 60 s absolute backstop |

**CRITICAL CHANGE vs. the original plan:** these conditions do NOT call `_kill_download()`. They only write `"stalled": true` to the file's entry in `boot_status.json`. The download process is left alone; the pod keeps booting. The backend's existing 5-minute auto-terminate (in `runpod_manager._assess_boot_progress` / `wait_until_comfy_ready`) remains the ONLY kill mechanism.

Implementation:
- `cmd_file(name, status, *vals)` (line 103) gains a 5th value slot: `("downloaded_mb", "total_mb", "speed_mbs", "eta_seconds", "stalled")`. The stalled value is a bool (0/1).
- In `cmd_watch`, when a stall condition is first met, call `cmd_file(name, "active", done, total, speed, eta, 1)` once (guard with a `stalled_flag` bool so it only fires once per file). Do NOT break the loop and do NOT kill.
- The existing `_kill_download` calls at lines 330 and 342 are REMOVED (replaced by the stalled-flag write). The `_kill_download` helper itself can stay (unused) or be removed.

---

## 3. Backend relay of stall metadata

### 3a. `backend/runpod_manager.py` — `_assess_boot_progress()` (lines 1448–1518)

The event it builds (lines 1494–1507) has NO `files` key today — only `failed_files` (names). Add a `stalled_files` list to the event:

```python
"stalled_files": [f.get("name") for f in files if f.get("stalled")],
```

Include it in the dedup signature (line 1508) so a new stall always broadcasts.

### 3b. `backend/main.py` — `_on_boot_progress()` (lines 356–376)

After the existing logging, add:

```python
stalled_names = data.get("stalled_files") or []
if stalled_names:
    queued = runpod_manager.state.queued_models or []
    for name in stalled_names:
        match = next((m for m in queued if (m.get("filename") or "") == name), None)
        if match:
            data["stalled_model"] = {
                "filename": name,
                "url": match.get("url", ""),
                "type": match.get("type", ""),
                "size_mb": match.get("size_mb", 0),
            }
            logger.warning(
                "[Server] Stall detected for model '%s' (url=%.120s, type=%s) — relaying to frontend popup.",
                name, match.get("url", ""), match.get("type", ""),
            )
            break  # one popup per event
```

The broadcast at line 376 then carries `stalled_model` to the frontend.

---

## 4. Frontend stall popup

### 4a. `frontend/index.html` — new modal

Add after the CONFIRM MODAL (line 402+), before `</body>`:

```html
<!-- ===================== STALL POPUP (model download stalled) ===================== -->
<div class="feedback-overlay" id="stall-overlay" hidden>
    <div class="feedback-modal glass stall-modal">
        <div class="feedback-header">
            <h2 class="card-title" style="margin:0"><span class="title-accent"></span>Model download stalled</h2>
            <button class="btn btn-ghost btn-small" id="stall-close" title="Close">✕</button>
        </div>
        <div class="feedback-main">
            <div class="stall-body">
                <p class="hint" id="stall-message">The download for this model was flagged as stalled during pod setup. The pod may still be auto-terminated after 5 minutes of no progress — this popup is about the model, not the pod.</p>
                <div class="stall-info-row">
                    <label class="field-label">Stalled model</label>
                    <div class="stall-selectable" id="stall-model-name">—</div>
                </div>
                <div class="stall-info-row">
                    <label class="field-label">Current URL</label>
                    <div class="stall-selectable" id="stall-model-url">—</div>
                </div>
                <div class="stall-info-row">
                    <label class="field-label">Type</label>
                    <span class="chip" id="stall-model-type">—</span>
                </div>
                <div class="stall-actions">
                    <button class="btn btn-danger" id="stall-terminate">Terminate pod</button>
                    <button class="btn btn-primary" id="stall-search-url">Search for new URL with AI</button>
                    <div class="stall-replace-row">
                        <label class="field-label" for="stall-replace-url">Replace URL:</label>
                        <input class="input" id="stall-replace-url" placeholder="Paste alternative download URL">
                        <button class="btn btn-ghost btn-small" id="stall-replace">Replace</button>
                    </div>
                    <button class="btn btn-ghost" id="stall-blacklist">Blacklist this model</button>
                    <button class="btn btn-ghost" id="stall-override">Override — queue anyway</button>
                    <button class="btn btn-ghost" id="stall-upload-hf">Upload to HuggingFace</button>
                </div>
                <div id="stall-search-results" hidden></div>
            </div>
        </div>
    </div>
</div>
```

### 4b. `frontend/style.css` — new styles

- `.stall-modal` — width fit-content, max-width 96vw, max-height 88vh.
- `.stall-body` — padding, overflow-y auto.
- `.stall-info-row` — margin between rows.
- `.stall-selectable` — monospace, selectable text, dark background, border, hover/active states (mirror the recipe import selectable style).
- `.stall-actions` — column layout, gap between buttons.
- `.stall-replace-row` — grid layout (input + button).
- `.stall-search-result` — card per search result with a "Use this URL" button.

### 4c. `frontend/app.js` — logic

1. **`handleBootProgress()` (line 431):** after the existing banner logic, add:
   ```js
   if (data.stalled_model) showStallPopup(data.stalled_model);
   ```
   Dedup: `showStallPopup` tracks `shownStallModels` (a Set of filenames) so each model pops up once per session.

2. **`showStallPopup(model)`** — fill `stall-model-name`, `stall-model-url`, `stall-model-type`; clear `stall-replace-url` and `stall-search-results`; show `stall-overlay`.

3. **`hideStallPopup()`** — hide the overlay.

4. **Button handlers:**
   - `onStallTerminate()` — hide popup, call `terminatePod()`.
   - `onStallSearchUrl()` — hide popup; POST `/api/pod/models/search-url` with `{filename, type}`; render results as "Use this URL" cards in `stall-search-results`; clicking a card fills `stall-replace-url` with that URL. (Reuses the recipe-import search pattern — see §6.)
   - `onStallReplace()` — read `stall-replace-url`; POST `/api/pod/models/replace` with `{filename, new_url}`; on success show toast "URL replaced — the next pod launch will use it." (No live download — queue-only.)
   - `onStallBlacklist()` — POST `/api/pod/models/blacklist` with `{filename, reason: "Download stalled/failed repeatedly"}`; show toast.
   - `onStallOverride()` — `addModelRow(type, url, filename)`; `syncServerQueue()`; show warning toast "Model queued anyway — the blacklist entry stays."
   - `onStallUploadHF()` — disable button, show "Downloading…"; POST `/api/pod/models/upload-to-hf` with `{filename, original_url}`; on success POST `/api/pod/models/replace` with the returned HF URL; show toast "Model uploaded to HuggingFace. URL replaced."; re-enable button.

5. **Event listeners** in the init section (near line 2520):
   - `stall-terminate` → `onStallTerminate`
   - `stall-search-url` → `onStallSearchUrl`
   - `stall-close` → `hideStallPopup`
   - `stall-replace` → `onStallReplace`
   - `stall-replace-url` keydown Enter → `onStallReplace`
   - `stall-blacklist` → `onStallBlacklist`
   - `stall-override` → `onStallOverride`
   - `stall-upload-hf` → `onStallUploadHF`

---

## 5. Blacklist system — HIDE from AI + WARN user (NOT a restriction)

### 5a. New file `backend/model_blacklist.py`

Storage: `model_blacklist.json` next to the exe. Path resolution mirrors `recipe_library.py:133-137`:

```python
def _blacklist_path() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "model_blacklist.json"
    return Path(__file__).resolve().parent.parent / "model_blacklist.json"
```

Structure:
```json
{
  "blacklisted": {
    "nipples checkup v2.safetensors": {
      "reason": "Download stalled/failed repeatedly",
      "added_ts": 1725112926.0,
      "added_by": "user"
    }
  }
}
```

Functions:
- `load()` — read JSON, return empty dict if missing/corrupt.
- `save(data)` — atomic write (temp file + `os.replace`).
- `is_blacklisted(filename)` — bool.
- `add(filename, reason, added_by)` — add entry, save.
- `remove(filename)` — remove entry, save.
- `list_blacklisted()` — full dict.
- `blacklisted_filenames()` — set of names (for the AI snapshot filter).

### 5b. `backend/main.py` — endpoints

1. `POST /api/pod/models/blacklist` — body `{filename, reason}`. Calls `add()`. Returns the entry.
2. `GET /api/pod/models/blacklist` — returns `list_blacklisted()`.
3. `POST /api/pod/models/replace` — body `{filename, new_url}`. Replaces the URL in `runpod_manager.state.queued_models` (and returns the updated entry). **Queue-only — NO live download, NO pod interaction.**
4. `POST /api/pod/models/search-url` — body `{filename, type}`. Wraps the recipe-import search logic (see §6). Returns `{results: [{url, name, source}]}`.

### 5c. `backend/agent_loop.py` — `add_model` (line 587)

- Before queuing, check `is_blacklisted(filename)`. If blacklisted, log a WARNING (not a RuntimeError): `"[AgentLoop] add_model: '%s' is blacklisted — queuing anyway (blacklist is advisory, not a restriction)."` The model is still queued.

### 5d. `backend/assistant.py` — hide from the AI

- In `_build_state_snapshot` (and the BUILDING BLOCKS section), filter out models whose filename is in `blacklisted_filenames()`. The AI never sees blacklisted models in its snapshot.
- Add one paragraph to `backend/assistant_knowledge.md`: "Some models may be blacklisted by the user (hidden from your view). If a model you expect is missing from the snapshot, it is blacklisted — choose a different model."

### 5e. `frontend/app.js` — `addModelRow()` (line 763)

- When a user manually adds a model row, check the blacklist (async fetch `GET /api/pod/models/blacklist` once at startup, cache in a `blacklistCache` Set). If the filename is blacklisted, show a warning toast: "This model is blacklisted (hidden from the AI). You can still use it — this is just a warning." Do NOT block.

### 5f. `POST /api/pod/models` (queue sync, line 1291)

- NO change. The sync endpoint accepts blacklisted models (blacklist is advisory only).

---

## 6. "Search for new URL with AI" — reuse the recipe-import search

The recipe import search (`/api/recipes/autocomplete`, main.py:2342) uses `recipe_autocomplete._resolve_model_url(filename, model_type)` (recipe_autocomplete.py:100) which resolves via: (1) bare Civitai id, (2) the user's own recipe library, (3) HF exact-basename match, then falls back to the OpenRouter AI web search (`assistant.autocomplete_recipe`).

New endpoint `POST /api/pod/models/search-url` in main.py:

```python
@app.post("/api/pod/models/search-url")
async def pod_models_search_url(req: ModelSearchUrlRequest) -> dict[str, Any]:
    from backend.recipe_autocomplete import _resolve_model_url
    resolved = await _resolve_model_url(req.filename, req.type or "checkpoints")
    if resolved and resolved.get("url"):
        return {"ok": True, "results": [{"url": resolved["url"], "name": resolved.get("filename") or req.filename, "source": "resolver"}]}
    # Fall back to the OpenRouter AI web search (same as recipe autocomplete step 2).
    from backend.assistant import autocomplete_recipe
    draft = {"models": [{"filename": req.filename, "type": req.type or "checkpoints", "url": ""}]}
    auto = await autocomplete_recipe(draft)
    results = []
    for m in (auto.get("models") or []):
        if m.get("url"):
            results.append({"url": m["url"], "name": m.get("filename") or req.filename, "source": "ai"})
    return {"ok": True, "results": results}
```

The frontend renders each result as a card with a "Use this URL" button that fills `stall-replace-url`.

---

## 7. HuggingFace upload — download to local, then upload

### 7a. New file `backend/hf_upload.py`

- `_hf_headers()` — `{"Authorization": "Bearer <HF_TOKEN>"}` from env, or `{}`.
- `_hf_username()` — `GET https://huggingface.co/api/whoami` → username.
- `_ensure_repo(username, repo)` — create `comfy-runpod-models` (public, MIT) if missing. Repo name from `HF_UPLOAD_REPO` env.
- `upload_model_to_hf(original_url, filename)` — **download the model from `original_url` to a temp file on the local computer**, then upload to HF, then DELETE the temp file. Returns `{"ok": True, "hf_url": "https://huggingface.co/<user>/comfy-runpod-models/resolve/main/<filename>"}`.
- `upload_model_file(local_path, filename=None)` — upload an existing local file (no download step).

HF API flow (verified pattern):
1. `PUT /api/models/<user>/<repo>/blobs/main/<filename>` with file bytes.
2. `POST /api/models/<user>/<repo>/commits/main` with the blob reference.
3. Return the resolve URL.

### 7b. `backend/main.py` — endpoints

1. `POST /api/pod/models/upload-to-hf` — body `{filename, original_url}`. Calls `upload_model_to_hf()`. Returns `{ok, hf_url}`.
2. `POST /api/pod/models/upload-file-to-hf` — body `{local_path, filename}`. Calls `upload_model_file()`. Returns `{ok, hf_url}`.

### 7c. Frontend

The stall popup's "Upload to HuggingFace" button calls `onStallUploadHF()`:
1. Read model name + URL from the popup fields.
2. Button shows "Downloading…" → POST `/api/pod/models/upload-to-hf` with `{filename, original_url}`.
3. On success, POST `/api/pod/models/replace` with `{filename, new_url: hf_url}`.
4. Toast: "Model uploaded to HuggingFace. URL replaced — the next pod launch will use the HF link."

---

## 8. Build + knowledge sync (mandatory per AGENTS.md)

1. Update `backend/assistant_knowledge.md` — blacklist hides models from the AI (one paragraph, §5d).
2. Run `scripts\build_exe.bat` ONCE at the end (after ALL code + knowledge edits).
3. Verify `dist\ComfyRunPodDashboard.exe` built with the new modules (`model_blacklist.py`, `hf_upload.py` bundled via `--add-data` — check `scripts/build_exe.bat` includes them).
4. Commit + push to GitHub.

---

## Files touched (summary)

| File | Action |
|------|--------|
| `frontend/index.html` | Remove `checked`; add stall popup modal |
| `frontend/app.js` | Baked default false; remove localStorage block; stall popup JS + handlers; blacklist warning in addModelRow; HF upload handler |
| `frontend/style.css` | Stall popup styles |
| `backend/main.py` | Baked default False; stalled_model enrichment; new endpoints (blacklist, replace, search-url, upload-to-hf, upload-file-to-hf) |
| `backend/runpod_manager.py` | Baked default False; `stalled_files` in boot event |
| `backend/pod_status_helper.py` | Popup-only stall thresholds; stalled flag (no kill) |
| `backend/agent_loop.py` | Baked default False; blacklist warning in add_model |
| `backend/assistant.py` | Hide blacklisted models from the AI snapshot |
| `backend/assistant_knowledge.md` | Blacklist paragraph |
| `backend/model_blacklist.py` | **Created** — blacklist storage |
| `backend/hf_upload.py` | **Created** — HF upload |
| `scripts/build_exe.bat` | Verify new modules bundled |
| `HANDOFF.md` | Update with this session's work |
# Model Hosting: Zenodo + Cloudflare R2 (stall popup) + stall-search same-URL fix

Status: IMPLEMENTED + exe REBUILT (2026-09-23). Live stall-popup test DEFERRED by the
user ("take note of what we did and what we need to confirm is working and how. Let's
test this later") — see Section 9 for the exact deferred test checklist.
User decisions: build BOTH Zenodo and R2; selector in the stall popup; design so models
can be MOVED between providers in the future; run the test harness to prove
upload → pod-download works (user explicitly authorized the pod spend for this test).

---

## 0. Background

- The stall popup's "Upload to HuggingFace" flow ([`backend/hf_upload.py`](../backend/hf_upload.py))
  works correctly as a FLOW (download original → temp file → upload → return direct link →
  replace URL in recipe library), but the HF token has been rejected (HTTP 401) repeatedly —
  an HF-side account problem the user cannot resolve.
- The user wants FREE alternatives. Decision: **Zenodo** (50 GB/file, steady speeds, permanent
  once published) and **Cloudflare R2** (fast, 10 GB free total — best for LoRAs).
- CONFIRMED BUG (same task): "Search for new URL with AI" in the stall popup returns the SAME
  stalled URL — the frontend never sends the current URL ([`frontend/app.js`](../frontend/app.js) `onStallSearchUrl`
  sends only filename+type), and resolver step 2 ([`backend/recipe_autocomplete.py`](../backend/recipe_autocomplete.py)
  `_resolve_model_url`) returns the recipe-library URL, which IS the stalled URL.

## 1. Prerequisites the USER must set up (accounts + keys, both free)

### Zenodo
1. Sign up at https://zenodo.org (free).
2. Account → Settings → Applications → Personal access tokens → New token.
3. Scope: `deposit:write` (and `deposit:actions` if offered).
4. Put in `dist/.env` (and `.env` for source runs): `ZENODO_TOKEN=...`

### Cloudflare R2
1. Free account at dash.cloudflare.com → R2 → create a bucket (e.g. `comfy-models`).
2. Bucket → Settings → Public access: enable the `r2.dev` subdomain (note the URL).
3. R2 → Manage API tokens → create token with **Object Read & Write** scoped to the bucket.
4. Note: Account ID, Access Key ID, Secret Access Key, bucket name, public base URL.
5. `.env` keys:
   - `R2_ACCOUNT_ID=...`
   - `R2_ACCESS_KEY_ID=...`
   - `R2_SECRET_ACCESS_KEY=...`
   - `R2_BUCKET=comfy-models`
   - `R2_PUBLIC_BASE=https://pub-<id>.r2.dev` (or a custom domain)

## 2. Backend — provider abstraction

### 2a. New module `backend/model_hosting.py`
- Provider registry: `zenodo`, `r2`, `hf` (hf wraps the EXISTING `backend/hf_upload.py` — kept untouched).
- Common interface:
  - `async upload_model(provider, original_url, filename) -> {"ok", "url", "size_mb", "provider"}`
  - `async upload_local_file(provider, local_path, filename)`
  - `providers_status() -> {"zenodo": bool, "r2": bool, "hf": bool}` (configured or not)
- Shared download-to-temp + cleanup logic (same pattern as hf_upload: temp file ALWAYS deleted).
- **Zenodo flow** (VERIFY LIVE FIRST — rule 13):
  1. `POST https://zenodo.org/api/deposit/depositions` (Bearer ZENODO_TOKEN) → deposition id
  2. Upload file to the deposition bucket URL (large-file upload API)
  3. Verify uploaded size matches the source size BEFORE publishing
  4. `POST .../depositions/{id}/actions/publish`
  5. Direct link: `https://zenodo.org/records/{id}/files/{name}?download=1` (verify exact format live)
- **R2 flow** (S3-compatible API):
  - boto3 client, endpoint `https://{R2_ACCOUNT_ID}.r2.cloudflarestorage.com`
  - multipart upload for large files (`upload_fileobj`)
  - public URL: `{R2_PUBLIC_BASE}/{filename}` — verify a large-file download works live
- **R2 size guard:** if the model is larger than ~9 GB, log + surface a warning that the R2
  free tier holds 10 GB TOTAL (the upload still proceeds — user decides).
- **Move-between-providers (FUTURE, design-only now):** `POST /api/hosting/move`
  {filename, from_provider, to_provider} — download from A's stored URL → upload to B →
  update the recipe-library URL. The abstraction makes this a small endpoint later.

### 2b. Config keys — `backend/config.py`
- `ZENODO_TOKEN`, `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET`, `R2_PUBLIC_BASE`
- Update `.env.example` with commented placeholders (never real keys).

### 2c. Endpoints — `backend/main.py`
- `GET /api/hosting/status` → which providers are configured + plain-English setup hints for
  the missing ones. NEVER returns the keys (rule 15).
- `POST /api/pod/models/upload-to-host` `{filename, original_url, provider}` → routes to the
  provider; returns `{"ok", "url", "provider", "size_mb"}`.
- Keep `POST /api/pod/models/upload-to-hf` working (backward compatible; the frontend HF path
  becomes provider="hf" through the new endpoint or keeps the old endpoint — decide in code,
  no behavior removal).

## 3. Frontend — stall popup selector

- New dropdown in the stall popup (glassmorphic style per [`frontend/style.css`](../frontend/style.css) tokens):
  **Upload to: [ Zenodo | Cloudflare R2 | HuggingFace ]**.
- On popup open, fetch `/api/hosting/status`; disable options whose keys are missing, with a
  short hint (e.g. "add ZENODO_TOKEN to .env").
- Upload button label follows the selection ("Upload to Zenodo" / "Upload to R2" / "Upload to HuggingFace").
- On success: fill the Replace URL box with the returned direct link (existing flow) + in-modal
  status line (`showStallStatus` pattern).
- R2 + big file: show the 10 GB free-tier warning in the modal before uploading.

## 4. Stall-search same-URL fix (CONFIRMED bug)

- `ModelSearchUrlRequest` gains `current_url: str = ""`.
- Frontend `onStallSearchUrl` sends `current_url: currentStallModel.url`.
- Backend `pod_models_search_url`:
  - Normalize URLs (lowercase host, strip query + trailing slash) for comparison.
  - EXCLUDE any candidate equal to `current_url` — log both sides
    ("expected a DIFFERENT URL; resolver returned the same stalled URL — skipped").
  - Skip the recipe-library shortcut when it returns the excluded URL so the search actually
    reaches Civitai/HF/AI web search.
  - HEAD-verify every candidate with `url_repair.verify_download_url` before presenting —
    a dead link is never shown as a "working" option.

## 5. Verification BEFORE coding the real flow (rule 13)

Temp probe scripts in `scripts/` (created, run, DELETED in the same task — rule 16):
1. Zenodo: create deposition → upload a ~1 MB test file → verify size → publish → GET the
   direct link → confirm it downloads with a plain HTTP GET (no auth) and supports range
   requests (resumable).
2. R2: boto3 upload a ~1 MB test file → GET the public URL → same checks.
3. Record verified facts in Section 8 of this plan + `backend/assistant_knowledge.md`.

## 6. Harness test (user-authorized pod spend)

New case `scripts/test/cases/model_hosting_upload.py`:
1. Spawn the app (harness standard: kill running instance first).
2. For EACH configured provider: upload a SMALL test file (a few MB) via
   `POST /api/pod/models/upload-to-host`.
3. Launch a pod (real — user authorized), then `POST /api/models/download` with the hosted
   direct URL and a test filename.
4. Verify the file appears on the pod (pod status helper / progress feed).
5. Teardown ALWAYS terminates the pod ($0-idle guarantee) + bounded per-step timeouts +
   app-close abort (inherited from `_run_check_with_app_watch`).
6. Plain-English PASS/FAIL report incl. measured pod-side download speed for each provider
   (this answers the Zenodo-vs-R2 speed question with REAL numbers).

## 7. Ship checklist (build ONCE at the end)

- [ ] `requirements.txt`: add `boto3`
- [ ] `scripts/build_exe.bat`: `--hidden-import boto3` (+ botocore if needed)
- [ ] `scripts/verify_built_exe.py`: new markers (model_hosting constants)
- [ ] `backend/assistant_knowledge.md`: new hosting facts (providers, endpoints, limits)
- [ ] `.env.example`: new keys with placeholders
- [ ] `py_compile` + `node --check` + `verify_frontend_ids.js`
- [ ] Rebuild exe ONCE after ALL edits; verify ALL MARKERS IN BUNDLE
- [ ] Commit + push
- [ ] HANDOFF.md update
- [ ] User test instructions (Section 8 format: Step → Expected → Failure looks like)

## 8. VERIFIED FACTS (live, 2026-09-23 — rule 13 complete)

### Zenodo (legacy depositions API — the shim on the new InvenioRDM platform)
- `POST /api/deposit/depositions` with metadata where `upload_type` AND `resource_type`
  are plain STRINGS (`"dataset"`) → HTTP 201. VERIFIED: an OBJECT shape
  (`{"id": "dataset"}`) is silently dropped → publish fails HTTP 400
  "metadata.resource_type Missing data for required field". Empty metadata → HTTP 500.
- `PUT {bucket_url}/{filename}` → HTTP 201 (upload into the deposition bucket).
- `GET /deposit/depositions/{id}` → verify `files[].filesize == expected` BEFORE publish.
- `POST .../actions/publish` → HTTP 202. PUBLISHED = PERMANENT (cannot be deleted).
- Direct link: `https://zenodo.org/records/{id}/files/{name}?download=1` —
  anonymous GET 200 + `Range: bytes=0-1023` → 206 (RESUMABLE). VERIFIED.
- Zenodo intermittently answers HTTP 500 ("server overloaded") — `_zenodo_call`
  retries 4× with 20 s backoff in `backend/model_hosting.py`.
- Unpublished depositions CAN be deleted (`DELETE /deposit/depositions/{id}` → 204) —
  the module does this on any failure so no orphan drafts accumulate.
- httpx quirk fixed in code: a SYNC file object cannot stream through AsyncClient —
  bytes are read via `asyncio.to_thread(local_path.read_bytes)` first.
- Two small PERMANENT test records exist on the user's account (harmless, deletable
  only via Zenodo's web UI "restrict" if desired):
  `zenodo.org/records/22908872` (1 MB probe) and `zenodo.org/records/22908941`
  (2 MB module smoke test). Later harness run also published
  `zenodo.org/records/22909080` (2 MB harness upload test, 8.3 s).

### Cloudflare R2 (user's bucket `comfy-runpod`)
- boto3 s3v4 against `https://{account}.r2.cloudflarestorage.com` works (head_bucket
  200, upload, delete). Multipart config: 64 MB parts, 4 workers.
- Public URL `https://pub-895b3f5d873649c19456519457ce5b8e.r2.dev/{filename}` —
  anonymous GET 200 + Range 206 (RESUMABLE). VERIFIED.
- r2.dev is rate-limited by Cloudflare; a custom domain removes the limit — swap by
  editing `R2_PUBLIC_BASE` in `.env` (no code change).
- R2 harness upload took 1.5 s for 2 MB.

### End-to-end (the app's real code path)
- `backend/model_hosting.py` `upload_local_file` smoke test PASSED for BOTH providers
  (upload → anonymous download → sha256 match → R2 object deleted).
- Harness run `model_hosting_upload` (2026-09-22 23:12): uploads PASSED through the
  app's `POST /api/pod/models/upload-to-host` (Zenodo 8.3 s, R2 1.5 s, both URLs
  anonymously downloadable with matching bytes). The pod-launch check failed due to a
  TEST BUG (the case called `/api/pod/start` directly with 0 models — the backend's
  0-MODEL GUARD correctly refused, the app sat idle, the user closed the window).
  The case was DELETED; the AI-agent path is the correct way to test pod downloads
  (user directive). Pod-side download speed per provider: NOT YET MEASURED.

## 9. DEFERRED TEST (user directive 2026-09-23: "test this later")

**Goal:** prove in the REAL app that (a) a stalled model can be re-hosted via the
stall popup, (b) the hosted link replaces the recipe-library URL, (c) a future pod
downloads the model from the hosted link, (d) stall-search never returns the same URL.

**Preparation (one-time, before the test):**
1. Pick a historically-stalling model. Best candidate:
   `moodyKrea2Mix_v40.safetensors` (diffusion_models, ~24 GiB,
   `civitai.com/api/download/models/3223042` — stalled partway in session 96).
   Alternative: `realismByStableYogi_v25FP8Turbo.safetensors`.
2. To make the download stall on demand (optional): launch the pod, watch Live
   Progress; the popup fires when speed < 100 MB/s for 60 s or no growth for 30 s.
   If it does NOT stall naturally, the popup can still be reached via the
   "⚠ Stall actions" button in the Live Progress panel, or the AI panel's
   dead-URL resolve button.

**Test A — stall popup upload (Zenodo + R2):**
- Step → open the stall popup (or Stall actions), pick "Zenodo" in the new
  "Upload to:" dropdown, click Upload.
- Expected → status line "Downloading… then uploading to Zenodo…"; after minutes
  (24 GB takes a while): "Model uploaded to Zenodo. URL replaced — future pods use
  the new link." Recipe Library shows the zenodo.org/records/... URL.
- Failure looks like → an in-popup red error line naming the provider + reason.

**Test B — R2 selection:** same with "Cloudflare R2" selected; for models > ~9 GB
expect the in-popup 10 GB free-tier warning BEFORE/AFTER upload.

**Test C — future pod pulls the hosted link:**
- Step → terminate the pod, start a new generation that uses that model.
- Expected → the bootstrap downloads from the zenodo.org/pub-… link; Live Progress
  shows the download progressing (speed may be slower than Civitai — that is
  expected and is exactly what the speed comparison will tell us).
- Failure looks like → download stalls again from the new link (then we know the
  hosted link itself is slow/blocked and compare providers).

**Test D — stall-search excludes the current URL:**
- Step → in the stall popup click "Search for new URL with AI" for the stalled model.
- Expected → candidates DIFFER from the shown "Current URL"; dead candidates are
  filtered. Log lines: "candidate equals the CURRENT stalled URL — excluded" /
  "… is DEAD and excluded".
- Failure looks like → a candidate identical to the Current URL (regression).

**Harness speed measurement (optional, when resuming):** re-run the AI-agent case
with `CRD_TEST_PROMPT` naming the model; after the run compare pod-side download
speeds Zenodo vs R2 vs Civitai from `dist/dashboard.log` boot-progress lines.
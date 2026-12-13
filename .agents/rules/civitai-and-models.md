---
trigger: glob
globs: "backend/civitai*.py, backend/civarchive.py, backend/url_repair.py, backend/model_catalog.py, backend/model_hosting.py, backend/model_tracking.py, backend/hf_upload.py, backend/recipe_autocomplete.py, frontend/civitai_red_bridge.js, scripts/civitai_red_bridge*"
description: "Civitai REST API facts, download URL repair, and no-blacklist rules."
---

# Civitai, model links, model library

## Verified facts
- Civitai REST: base `https://civitai.com/api/v1`, header
  `Authorization: Bearer <CIVITAI_API_KEY>`. `GET /models?query=&types=&sort=&limit=` →
  `{items, metadata}`; items have `id, name, type, nsfw, nsfwLevel, creator{username},
  tags, baseModels, modelVersions`; versions have `id, name, baseModel, downloadUrl,
  files, trainedWords, nsfwLevel`; files have `name, sizeKB, downloadUrl, primary, hashes`.
- Download links (`civitai.com/api/download/models/<vid>`) answer 307 to Cloudflare R2,
  even without auth for public models.
- Search intermittently returns 503 "temporarily overloaded" — always retry with backoff.
- `nsfw` / `hidden` / `sfwOnly` query params are REJECTED (400) — filter locally.
  `nsfwLevel` is a bitmask (1 SFW, 2 Mild, 4 Mature, 8 X, 16 extreme, 32 blocked).
- Uploading: legacy `POST /api/v1/images` is dead; use the MCP upload_image + create_post
  (strict: single modelVersionId, no meta/nsfw). Models attach only via the real web
  form's parser; an A1111 parameters chunk is dumped into the prompt field.

## Rules
- Never blacklist or hide a model without the user's explicit permission. A dead URL is
  auto-repaired (`url_repair.py`: find a working replacement, verify, save, restore the
  original if none is found); warn loudly and continue.
- Repair only a URL proven dead (404/410).
- A hallucinated model filename that 404s can be auto-recorded "never again" and hide a
  whole model family — name the real file in the knowledge file and clear the bogus entry.
- Never invent model URLs or filenames; verify with a HEAD request first.

# Import Functionality Refinement Plan

## Root-Cause Findings (from full code ingestion)

1. **Edit modal shows no URLs** — [`get_recipe_full()`](backend/recipe_library.py:912) returns recipe `models` as bare refs `{filename, type, strength}`. The download URL lives in the shared `models` collection keyed by filename. The edit modal renders `m.url` → always empty. **Fix: resolve URLs server-side.**

2. **Edit modal settings are read-only chips** — [`openRecipeEdit()`](frontend/app.js:1954) renders settings as chips and `saveRecipeEdit()` never sends `settings` back. **Fix: render editable fields + include in save payload.**

3. **Import/Edit modals stack the image on top** — the Rate window uses `.feedback-main` (image left, form right) with JS pixel-exact ratio sizing ([`openFeedbackModal()`](frontend/app.js:1066)). The import preview and edit modal use `.recipe-import-image-wrap` / `.recipe-source-image-wrap` above the form. **Fix: reuse the `.feedback-main` split structure + shared `sizeImageToFit()` helper.**

4. **Browser-sent draft cards persist** — [`importDraftFromUrl()`](frontend/app.js:1449) never removes the consumed draft from the backend's in-memory `_url_import_drafts` dict, so the card reappears on every modal open. **Fix: add a backend remove endpoint + re-render the list.**

5. **Delete is immediate** — [`refreshRecipes()`](frontend/app.js:1348) calls DELETE directly. **Fix: styled confirmation modal.**

6. **Model names not copyable** — `.model-name` spans have no copy affordance. **Fix: click-to-copy via the existing `copyToClipboard()` bridge + `user-select: text`.**

7. **"…or paste a civitai.red image link" section** — [`index.html`](frontend/index.html:286) + [`importRecipeFromUrl()`](frontend/app.js:1507) + listeners in [`wireRecipeImport()`](frontend/app.js:2054). **Fix: remove all of it (the browser bridge handles this).**

## Changes

### Backend (`backend/recipe_library.py`, `backend/main.py`)

- **`get_recipe_full()`**: join each model ref with the shared `models` collection → attach `url` and `size_mb` to each ref so the edit modal shows real stored URLs.
- **New endpoint** `POST /api/recipes/import-from-url/remove` (`{url}`) → pop the draft from `_url_import_drafts` (exact + suffix match), return `{ok: true}`.

### Frontend HTML (`frontend/index.html`)

- **Import modal**: delete the `.recipe-url-fallback` block. Move the source `<img>` into a `.feedback-main.recipe-split` layout inside `#recipe-preview` (image pane left, form pane right). Give the image pane `id="recipe-import-image-pane"`.
- **Edit modal**: wrap the form in `.feedback-main.recipe-split` with the source image in the left pane (`id="edit-recipe-source-pane"`).
- **New generic confirm modal** (`#confirm-overlay`) with message + Cancel / Delete buttons.

### FOLLOW-UP FIX (2026-08-31, user report): file selector in the second window

The user's import workflow is: (1) send metadata from the browser, (2) click
Import on the browser card, (3) select the downloaded image file in the SECOND
window so its embedded ComfyUI graph merges with the browser's metadata. The
first pass removed the browser draft from the backend on Import, which broke
the merge (the file-import path's `mergeWithScriptDraft()` could no longer find
the browser draft). FIXED:
- Added a "Add the downloaded image file" selector (`#recipe-file-merge`) to the
  second window's form pane, shown ONLY after a browser import.
- New `mergeRecipeWithFile(file)` parses the file, merges it with the current
  browser draft via `/api/recipes/merge` (file = graph source, browser = URL
  source), re-renders, and runs the AI autocomplete.
- Wired the selector in `wireRecipeImport()` (native dialog when available,
  hidden input fallback). Hidden on modal open/close.

### FOLLOW-UP 2 (2026-08-31, user request): Personal Notes + AI guidance + 10-line textareas + search UX

- **Personal Notes field** (`personal_notes`): added to the recipe storage
  (`confirm_import`), the edit path (`update_recipe` + `RecipeUpdateRequest` +
  the update endpoint), the import draft (save/load), and the edit modal
  (open/save). Visible in both the import preview window and the edit window.
- **AI access + instructions:** `personal_notes` exposed to the AI via
  `catalog_for_assistant`, `propose_combos`, and the assistant state snapshot
  (rendered as "PERSONAL NOTES (user's own words — treat as authoritative)").
  The system prompt in `assistant.py`, the knowledge file, and the guidelines
  file all now instruct the AI to READ each recipe's personal notes and use
  them to weigh strengths/weaknesses when composing combinations.
- **10-line textareas:** prompt, negative prompt, and personal notes are all
  `rows="10"` by default in both windows.
- **Search UX:** the full-width "AI is searching..." message is removed; the
  "Search for Missing Resources with AI" button now changes to "Searching..."
  immediately and back when done (all three autocomplete call sites).

### FOLLOW-UP 3 (2026-08-31, user request): expanded image format support

The import previously rejected any file that was not a PNG/MP4 with embedded
ComfyUI metadata. Now (user mandate 2026-08-31):
- **Backend `POST /api/recipes/import`** accepts ANY common image format by
  magic bytes: PNG, JPEG, WebP, GIF, BMP, plus MP4/MOV/M4V. When the file has
  NO embedded metadata, it no longer fails — it builds an image-only draft via
  the new `import_image_only()` helper (image stored, no models/workflow).
- **`confirm_import()`** allows an image-only draft (no models) when it has a
  `source_image` — saved as a REFERENCE recipe (thumbnail + edit view show the
  image). Empty workflows are skipped (no `wf_` entry for an empty graph).
- **Frontend:** the file inputs accept the new formats; the drop box text
  mentions them; `showImportImageFromBase64()` takes a MIME type (from the
  filename) so JPG/WebP/GIF display in the split pane.
- The user can still merge an image-only draft with a browser-sent draft via
  the file selector in the second window.

### FOLLOW-UP 4 (2026-08-31, user report): metadata-less file must NOT wipe browser data

When the user selects a metadata-less image file in the second window (after a
browser import), the merge endpoint started from the EMPTY file draft and
replaced the browser's data. FIXED in `mergeRecipeWithFile()`: if the file has
no models and no workflow graph, the merge is SKIPPED — the browser draft is
kept untouched and only the file's stored `source_image` is attached (so the
thumbnail/edit view shows the image). A clear message tells the user the image
had no embedded recipe and the browser data was kept.

### Frontend JS (`frontend/app.js`) — DONE

- **Shared helper** `sizeImageToFit(img, panelWidth)` — the exact ratio logic from the Rate window (maxH = 80% viewport, maxW = 96% viewport − panel width, fit largest rectangle). Used in `openFeedbackModal`, `showImportImage`, `showImportImageFromBase64`, and `openRecipeEdit`.
- **`refreshRecipes()`**: 56px thumbnail (`<img>` for images, `<video muted preload="metadata">` for videos) using `recipe.source_image_url`.
- **`importDraftFromUrl()`**: after a successful import, calls the new remove endpoint, then `loadReceivedDrafts()` so the card disappears.
- **`openRecipeEdit()`**: renders settings as editable inputs with `data-setting-key`; sizes the source image with the split helper; hides the image pane when no source image exists.
- **`saveRecipeEdit()`**: collects the editable settings (numeric-coerced) and includes `settings` in the payload.
- **Delete handler**: opens `#confirm-overlay` via `confirmAction()`; only DELETE on confirm.
- **Model names** (import preview + edit): click-to-copy the filename via `copyToClipboard()` with a toast; `title="Click to copy"`.
- **Removed** `importRecipeFromUrl()` and its two listeners in `wireRecipeImport()`.
- **`openRecipeModal()`**: resets the split-screen image pane so a stale source image never lingers.

### CSS (`frontend/style.css`)

- **Dynamic modal width** (user feedback 2026-08-31): mimic the Rate window exactly — `.recipe-modal` uses `width: fit-content` (not a fixed px), the image pane is `flex: 0 0 auto` hugging the image, and the form panel keeps a guaranteed width. The modal therefore grows/shrinks to fit images of any aspect ratio, just like the Rate window.
- `.recipe-split .feedback-body` → wider form column (`flex: 1 1 560px; min-width: 500px; max-width: 680px`).
- `.recipe-body` → `overflow: hidden` (inner `.feedback-body` scrolls); cap `.recipe-drafts-list` height with its own scroll.
- `.recipe-item-head` + `.recipe-thumb` (56px, `object-fit: cover`).
- `.model-name` → `user-select: text; cursor: pointer;` + hover accent.
- Remove `.recipe-url-fallback` / `.recipe-url-row` rules and the now-unused `.recipe-import-image-wrap` / `.recipe-source-image-wrap` rules.
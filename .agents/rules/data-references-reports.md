---
trigger: glob
globs: "backend/main.py, backend/gallery_favorites.py, backend/reference_images.py, backend/saved_references.py, backend/image_metadata.py, backend/reports_store.py, backend/data_backup.py, scripts/delete_non_favorites.ps1, scripts/copy_faves_once.*"
description: "Live user data, FastAPI worker threads, gallery favorites mirror, reference pictures, and reports store rules."
---

# Live data, favorites, reference pictures, reports

- `backend/main.py` is the FastAPI server (~155 endpoints). Any CPU or disk-heavy work in
  an `async def` handler must run off the event loop (worker thread) or it freezes every
  request. Heavy scans run only when their view is visible.
- **Favorites:** `gallery_favorites.py` keeps the star list and mirrors starred images to
  `C:\Users\Public\Downloads\ComfyUI Faves`. Deleting a favorited image (`outputs_delete`
  in `main.py`) must also unstar it and remove the mirror copy. `dist\gallery_favorites.json`
  is user data — never overwrite it.
- Any script that deletes user data defaults to PREVIEW, deletes via the Recycle Bin,
  protects favorites from both the JSON and the mirror folder, and re-checks every
  favorite afterwards.
- **Reference pictures:** the AI decides how each attached picture is used. The path runs
  through `main.py` (`_with_reference_image_note`, `_with_attachment_numbers_note`),
  `agent_loop.py` (`_execute_action` reference fields), `generation_queue.py`,
  `recipe_library.py` (control / img2img), `control_net.py`, the picker in `frontend/`,
  and the REFERENCE PICTURES text in `assistant.py` + `assistant_knowledge.md` §21.
  Send the image BYTES to a vision model, not just the filename; carry earlier
  attachments forward to later turns; batch a large image set; an app-generated PNG's
  prompt and settings are passed via `recipe_for_path`.
- **Reports:** `reports_store.py` writes `dist\Reports_to_make.md` (+ screenshots in
  `dist\reports\`). It is user data — never commit or reformat it. A block's generated
  heading must stay identical on every rewrite and the stamp must be unique (seconds plus
  a numeric suffix on a tie). The procedure for working reports is `.agents/skills/reports-panel/SKILL.md`.
- A persisted selection (model, endpoint, settings) must be stored server-side and loaded
  at startup, never only in memory.

---
trigger: glob
globs: "scripts/build_exe.bat, scripts/verify_built_exe.py, *.spec, desktop_app.py, requirements.txt, backend/config.py, backend/data_paths.py"
description: "Build, PyInstaller packaging, stage-then-swap flatten, and bundle-verify marker rules."
---

# Build and packaging

The full rebuild procedure is `.agents/skills/build-exe/SKILL.md`. Facts behind it:

- `scripts\build_exe.bat` builds `--onedir` into `dist_onedir\` and flattens into `dist\`
  stage-then-swap (new `_internal` → `dist\_internal.new` → remove old → rename). Never
  delete the working `dist\_internal` first ("Failed to load Python DLL"). A STEP-3 rename
  failure also skips STEP 4 (moving the new exe) — after repairing the rename, also move
  `dist_onedir\ComfyRunPodDashboard\ComfyRunPodDashboard.exe` into `dist\`. A flatten error
  means: close the app fully and re-run the script; the previous app still works.
- The script deletes only the stale-pyc vault `build\ComfyRunPodDashboard\localpycs\`
  itself. The rest of `build\` is reusable cache; delete all of `build\` only when the
  verify gate fails on a fresh bundle or the user asks for a clean rebuild.
- The script kills the running app before building — if a pod may be up, wait for the
  user to close the app.
- `scripts\verify_built_exe.py` proves the bundle is not stale by finding marker strings
  among each bundled module's compiled constants. Markers must be real string literals
  (never comments), one contiguous substring on ONE source line, checked against their
  OWN module only. The walker must recurse into nested tuples/lists. "N MARKERS MISSING"
  is usually a stale marker after a reword: search the source for each failing string,
  re-anchor it, and re-run the verify against the existing exe before any second build.
- The exe bundles `frontend/` and `workflows/` and the assistant files via `--add-data`.
  A new static folder needs `build_exe.bat` AND the backend path logic updated
  (`sys._MEIPASS` when frozen).
- Python venv is `venv\` (Python 3.14); backend port 8777 (`http://127.0.0.1:8777/`).
- A Pylance warning that contradicts a clean `py_compile`/run is a false positive.
- A fix that changes startup behaviour (caches, warm-ups, first-launch work) is proven only
  by a harness run that RESTARTS the app; the build's own launch is the cold first start.
- Optional `CRD_BUILD_THEN_TEST="case1 case2"` runs those harness cases right after a
  successful bundle check (see `.agents/skills/build-exe/SKILL.md` step 5a).

---
description: Rebuild the packaged exe and verify the bundle is fresh (required after any app change)
---

# /build — rebuild and verify the exe

Run this ONCE, after the LAST edit of the task. Never edit a bundled file while a build runs.

1. **Pre-flight (one batched check):**
   - Is the app running? If `dist\dashboard.log` shows a pod still up, STOP and ask the user
     to close the app first — `build_exe.bat` kills the app, and that terminates a paid pod.
   - Is another build already running (another session)? Never start a second one.
   - `py_compile` every changed `.py`, `node --check` every changed `.js`.
   - For every line you reworded, grep `scripts/verify_built_exe.py` for a marker quoting it
     and update the marker now.
2. **Delete only `dist\ComfyRunPodDashboard.exe`** — never the `dist\` folder (live data).
3. **Start the build in the background** (`run_in_background: true`), from the project root:
   `cmd /c scripts\build_exe.bat > build_report.log 2>&1` (clear/overwrite the log first so an
   old RESULT line cannot be read). Wait for the completion notification; do not poll or sleep.
4. **Read the end of `build_report.log`.** Success = `[OK]` build lines and
   `RESULT: ALL MARKERS IN BUNDLE`. The script then launches the app **for the user — leave
   it running. Never close or kill it** to commit, verify or clean up; committing does not
   need the app closed. (Builds are fast now: the custom hook in `scripts/pyinstaller_hooks/`
   bundles only the S3 part of botocore, and Windows Defender skips the build folders.)
5. **If it failed:**
   - `N MARKER(S) MISSING` → usually a stale marker, not a stale build: grep the current
     source for each failing string, fix the marker, re-run
     `.\venv\Scripts\python.exe scripts\verify_built_exe.py` against the existing exe. Only if a
     marker is truly in the source and still missing, delete `build\` and rebuild once.
   - A flatten / "Access is denied" error → the previous app still works; make sure the app
     is fully closed and re-run the script (see the build rule file for the STEP-3/STEP-4 repair).
6. Report the result in plain words ("exe rebuilt OK: dist\ComfyRunPodDashboard.exe, all
   markers present").

---
name: build-exe
description: >-
  Rebuild the packaged Windows exe (dist\ComfyRunPodDashboard.exe) and verify all bundle
  markers are fresh. Use when the user asks to rebuild the exe (or types /build), or as
  the final rebuild gate after any change to backend/, frontend/, workflows/, or other
  bundled files.
---

# Build and verify the packaged exe

Run this ONCE, after the LAST edit of the task. Never edit a bundled file while a build runs.

1. **Pre-flight (one batched check):**
   - Check if the app is running and whether `dist\dashboard.log` shows a pod still up. If
     a pod is up, STOP and ask the user to close the app first — `build_exe.bat` kills the
     app, and that terminates a paid pod.
   - Check `manage_task` (`Action: "list"`) and running processes so you never start a second
     concurrent build.
   - Run `.\venv\Scripts\python.exe -m py_compile` on every changed `.py` file and
     `node --check` on every changed `.js` file.
   - For every string you reworded in Python/assistant files, search
     `scripts/verify_built_exe.py` for a marker quoting it and update the marker now.
   - Run `git diff --stat` to confirm every planned edit has landed before building.
2. **Delete only `dist\ComfyRunPodDashboard.exe`** — NEVER delete the `dist\` folder (it
   holds live user data).
3. **Start the build in the background** from the project root using `run_command` with
   `WaitMsBeforeAsync: 500` and `NotificationTimeoutSeconds: 600`:
   ```powershell
   Set-Location 'f:\Stash\comfy-runpod-dashboard'; Remove-Item -Force -ErrorAction SilentlyContinue 'dist\ComfyRunPodDashboard.exe'; cmd /c "scripts\build_exe.bat > build_report.log 2>&1"
   ```
   Wait for the system completion notification — NEVER sleep or poll in a loop. While it
   runs, do any non-dependent work (preparing the closing summary, etc.) or stop calling
   tools until notified.
4. **Read the end of `build_report.log`** once the build finishes. Success = `[OK]` build
   lines and `RESULT: ALL MARKERS IN BUNDLE`.
   - Builds are fast now (custom hook in `scripts/pyinstaller_hooks/` bundles only the S3
     part of botocore, and Windows Defender skips build folders).
   - The script launches the app at the end **for the user — leave it running (user mandate
     2026-12-21). Never close or kill it** to commit, verify, or clean up; committing does
     not require the app to be closed. If for any reason the app is not running when the
     build finishes, launch `dist\ComfyRunPodDashboard.exe` so the user always has it open.
5. **If it failed:**
   - `N MARKER(S) MISSING` → usually a stale marker, not a stale build: search the current
     source for each failing string, fix the marker in `scripts/verify_built_exe.py`, and
     re-run `.\venv\Scripts\python.exe scripts\verify_built_exe.py` against the existing exe.
     Only if a marker is truly in the source and still missing, delete `build\` and rebuild
     once.
   - A flatten / "Access is denied" error → the previous app still works; make sure the app
     is fully closed and re-run the script (see `.agents/rules/build.md` for the STEP-3/STEP-4
     repair).
5a. **Build-then-test (optional, user decision 2026-12-22):** to run harness cases right
    after a successful build in the SAME command, set `$env:CRD_BUILD_THEN_TEST`:
    ```powershell
    Set-Location 'f:\Stash\comfy-runpod-dashboard'; Remove-Item -Force -ErrorAction SilentlyContinue 'dist\ComfyRunPodDashboard.exe'; $env:CRD_BUILD_THEN_TEST="case1 case2"; cmd /c "scripts\build_exe.bat > build_report.log 2>&1"
    ```
    Only after `ALL MARKERS IN BUNDLE` does the script run `scripts\test\run.py` with
    those cases; console output goes to `scripts\test\results\build-then-test-console.txt`
    (point `.agents/tools/stall_watch.js --file` there). In this mode the build does NOT
    open the app itself (the harness opens its own copy). Paid cases still follow the
    harness rules (the user's request is the approval).
6. Report the result in plain words ("exe rebuilt OK: `dist\ComfyRunPodDashboard.exe`, all
   markers present").

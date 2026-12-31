@echo off
REM ============================================================
REM  Comfy RunPod Dashboard - standalone .exe build script
REM  Produces: dist\ComfyRunPodDashboard.exe
REM ============================================================
setlocal
cd /d "%~dp0.."

if not exist "venv\Scripts\python.exe" (
    echo [ERROR] venv not found. Create it first:
    echo     python -m venv venv
    echo     .\venv\Scripts\python.exe -m pip install -r requirements.txt
    exit /b 1
)

echo [INFO] Running pre-build safety check ...
.\venv\Scripts\python.exe scripts\pre_build_check.py %*
if errorlevel 1 (
    echo [BLOCKED] Pre-build safety check failed. Build aborted without closing the app.
    exit /b 1
)

REM Close a running instance - Windows cannot overwrite a running exe.
taskkill /F /IM ComfyRunPodDashboard.exe >nul 2>&1

REM Refresh the exe file icon EVERY build: generate_icon.py copies the icon chosen in the
REM app (dist\appearance.json, default silk) to assets\icon.ico; the old green diamond is
REM only a last-resort fallback inside the script.
echo [INFO] Preparing assets\icon.ico from the chosen app icon ...
.\venv\Scripts\python.exe scripts\generate_icon.py || (
    echo [WARN] Icon generation failed - building with the previous icon if any.
)

set ICON_ARG=
if exist "assets\icon.ico" set ICON_ARG=--icon assets\icon.ico

REM CLEAR THE STALE-PYC VAULT ONLY (user decision 2026-12-01): --clean does
REM not always evict the per-module .pyc cache under
REM build\ComfyRunPodDashboard\localpycs\, so a patched module could be bundled
REM as OLD bytecode. Deleting JUST that vault every build removes the only
REM cache that can go stale while PyInstaller keeps reusing the rest of build\
REM (base_library.zip, PYZ archives) for faster rebuilds. A full build\ delete
REM is a FALLBACK only - when the verify gate fails on a fresh bundle, or on an
REM explicit clean-rebuild request.
if exist "build\ComfyRunPodDashboard\localpycs" rmdir /S /Q "build\ComfyRunPodDashboard\localpycs"

echo [INFO] Building standalone executable with PyInstaller ...
REM FOLDER BUILD (--onedir) for FAST STARTUP (user mandate 2026-09-27): a
REM --onefile exe unpacks the WHOLE program to a temp folder on EVERY launch
REM (slow, and antivirus scans the freshly-unpacked files). --onedir has no
REM per-launch unpack. The output is then FLATTENED into dist\ (see below) so
REM the exe path (dist\ComfyRunPodDashboard.exe) and the data store (dist\)
REM stay EXACTLY where they are — the user's library, .env, outputs and logs
REM are untouched.
REM --clean is omitted so normal rebuilds reuse PyInstaller's analysis cache (localpycs is still cleared above); add --clean only for a manual clean-rebuild fallback.
.\venv\Scripts\python.exe -m PyInstaller --noconfirm --onedir --windowed ^
    --name ComfyRunPodDashboard ^
    --distpath dist_onedir ^
    %ICON_ARG% ^
    --add-data "%CD%\frontend;frontend" ^
    --add-data "%CD%\assets\app_icons;assets\app_icons" ^
    --add-data "%CD%\backend\assistant_knowledge.md;backend" ^
    --add-data "%CD%\backend\assistant_guidelines.md;backend" ^
    --add-data "%CD%\backend\nano_banana_guidelines.md;backend" ^
    --add-data "%CD%\backend\prompt_template.md;backend" ^
    --add-data "%CD%\backend\tier0_rules.md;backend" ^
    --add-data "%CD%\backend\tier0_creative_process.md;backend" ^
    --add-data "%CD%\backend\open_questions.json;backend" ^
    --add-data "%CD%\backend\custom_node_registry.json;backend" ^
    --add-data "%CD%\backend\pod_status_helper.py;backend" ^
    --add-data "%CD%\backend\face_detection_yunet_2023mar.onnx;backend" ^
    --add-data "%CD%\scripts\civitai_upload_driver.js;scripts" ^
    --additional-hooks-dir "%CD%\scripts\pyinstaller_hooks" ^
    --hidden-import uvicorn.logging ^
    --hidden-import uvicorn.loops.auto ^
    --hidden-import uvicorn.protocols.http.auto ^
    --hidden-import uvicorn.protocols.http.h11_impl ^
    --hidden-import uvicorn.protocols.websockets.auto ^
    --hidden-import uvicorn.protocols.websockets.wsproto_impl ^
    --hidden-import uvicorn.lifespan.on ^
    --hidden-import backend.agent_loop ^
    --hidden-import backend.app_icon ^
    --hidden-import backend.ah_gallery_api ^
    --hidden-import pystray ^
    --hidden-import pystray._win32 ^
    --hidden-import pystray._base ^
    --hidden-import PIL.Image ^
    --hidden-import backend.agent_listeners ^
    --hidden-import backend.hf_upload ^
    --hidden-import backend.model_hosting ^
    --hidden-import backend.pod_logs_archive ^
    --hidden-import backend.url_repair ^
    --hidden-import backend.civarchive ^
    --hidden-import backend.generation_queue ^
    --hidden-import backend.graph_validate ^
    --hidden-import backend.experiments ^
    --hidden-import backend.characters ^
    --hidden-import backend.body_types ^
    --hidden-import backend.memory_edit ^
    --hidden-import backend.prompt_template ^
    --hidden-import backend.tier0_rules ^
    --hidden-import backend.data_paths ^
    --hidden-import backend.appearance ^
    --hidden-import backend.sessions_api ^
    --hidden-import backend.gpu_live_api ^
    --hidden-import backend.spending_api ^
    --hidden-import backend.model_catalog ^
    --hidden-import backend.assistant_usage ^
    --hidden-import backend.context_fetchers ^
    --hidden-import backend.face_crop ^
    --hidden-import cv2 ^
    --hidden-import backend.open_questions ^
    --hidden-import backend.gpu_preferences ^
    --hidden-import backend.gpu_stats ^
    --hidden-import backend.gpu_cooldowns ^
    --hidden-import backend.gallery_favorites ^
    --hidden-import backend.time_lock ^
    --hidden-import backend.reference_images ^
    --hidden-import backend.face_swap ^
    --hidden-import backend.face_identity ^
    --hidden-import backend.control_net ^
    --hidden-import backend.lora_training ^
    --hidden-import backend.ai_config_api ^
    --hidden-import backend.ai_engines ^
    --hidden-import backend.ai_engines.base ^
    --hidden-import backend.ai_engines.discovery ^
    --hidden-import backend.ai_engines.limits ^
    --hidden-import backend.ai_engines.claude_cli ^
    --hidden-import backend.ai_engines.antigravity_cli ^
    --hidden-import backend.ai_engines.openrouter ^
    --hidden-import backend.ai_engines.store ^
    --hidden-import backend.ai_engines.router ^
    --hidden-import json_repair ^
    --hidden-import boto3 ^
    --hidden-import botocore ^
    --hidden-import boto3.s3.transfer ^
    desktop_app.py

if errorlevel 1 (
    echo [ERROR] Build failed.
    exit /b 1
)

REM FLATTEN the onedir output into dist\ so the exe path and the data store
REM stay exactly where they are: dist\ComfyRunPodDashboard.exe + dist\_internal.
REM The build goes to a SEPARATE distpath (dist_onedir) so PyInstaller never
REM collides with the live dist\ folder (which holds the user's data + the
REM previous exe). A locked file in dist\ can otherwise break the build.
if not exist "dist_onedir\ComfyRunPodDashboard\_internal" (
    echo [ERROR] Expected the folder build at dist_onedir\ComfyRunPodDashboard\_internal but it is missing.
    exit /b 1
)
echo [INFO] Flattening the folder build into dist\ ...
REM HARDENED 2026-09-27 (twice): the flatten must NEVER leave the app broken.
REM The old version DELETED the working dist\_internal BEFORE moving the new one,
REM so a single locked file (antivirus/indexer scanning the fresh build) left the
REM exe with NO dist\_internal -> "Failed to load Python DLL ... python314.dll".
REM The new order is STAGE-THEN-SWAP: the new _internal is moved to a staging
REM name FIRST (the old one keeps working), and only then is the old one removed
REM and the staged one renamed into place. If anything fails, the PREVIOUS
REM working app is left untouched and the script fails loudly.
REM NOTE: no parentheses in the echo text below - a ")" inside an if-block would
REM close the block early and break the batch parser.
echo [INFO] Running pre-build safety check ...
.\venv\Scripts\python.exe scripts\pre_build_check.py %*
if errorlevel 1 (
    echo [BLOCKED] Pre-build safety check failed. Build aborted without closing the app.
    exit /b 1
)
taskkill /F /IM ComfyRunPodDashboard.exe >nul 2>&1
REM ping, not timeout, so the wait works even in a non-interactive shell.
ping -n 3 127.0.0.1 >nul

REM A stale dist\ComfyRunPodDashboard folder from an older build is harmless
REM because the app uses dist\_internal, so its removal is best-effort.
if exist "dist\ComfyRunPodDashboard" rmdir /S /Q "dist\ComfyRunPodDashboard" >nul 2>&1

REM STEP 1 - stage the new _internal beside the old one. The old app keeps working.
if exist "dist\_internal.new" rmdir /S /Q "dist\_internal.new" >nul 2>&1
move /Y "dist_onedir\ComfyRunPodDashboard\_internal" "dist\_internal.new" >nul
if errorlevel 1 (
    echo [WARN] Staging the new _internal failed - retrying after a short wait ...
    ping -n 4 127.0.0.1 >nul
    move /Y "dist_onedir\ComfyRunPodDashboard\_internal" "dist\_internal.new" >nul
)
if errorlevel 1 (
    echo [WARN] Staging the new _internal failed again - retrying once more ...
    ping -n 6 127.0.0.1 >nul
    move /Y "dist_onedir\ComfyRunPodDashboard\_internal" "dist\_internal.new" >nul
)
if errorlevel 1 (
    echo [ERROR] Could not stage the new _internal - a file is locked.
    echo         NOTHING was changed: the existing dist\_internal and exe still work.
    echo         Fix: close the app completely, then re-run this script.
    exit /b 1
)

REM STEP 2 - remove the OLD _internal now that the new one is safely staged.
if exist "dist\_internal" rmdir /S /Q "dist\_internal" >nul 2>&1
if exist "dist\_internal" (
    echo [WARN] Could not remove the old dist\_internal - retrying after a short wait ...
    ping -n 4 127.0.0.1 >nul
    rmdir /S /Q "dist\_internal" >nul 2>&1
)
if exist "dist\_internal" (
    echo [ERROR] Could not remove the old dist\_internal - a file is locked.
    echo         The new build is staged at dist\_internal.new; the old app still works.
    echo         Fix: close the app completely, then re-run this script.
    exit /b 1
)

REM STEP 3 - swap the staged _internal into place. HARDENED 2026-10-01: this
REM final rename is the step that failed repeatedly ("Access is denied" while
REM antivirus/indexer scanned the freshly-moved files) because it had NO retry
REM (unlike STEPs 1, 2 and 4). It now retries with waits, then falls back to
REM robocopy /MOVE, before failing loudly.
set SWAP_TRIES=0
:swap_retry
move /Y "dist\_internal.new" "dist\_internal" >nul 2>&1
if not errorlevel 1 goto swap_done
set /a SWAP_TRIES+=1
if %SWAP_TRIES% GEQ 8 goto swap_robocopy
echo [WARN] Renaming dist\_internal.new failed - retry %SWAP_TRIES% of 8 after a wait ...
ping -n 6 127.0.0.1 >nul
goto swap_retry
:swap_robocopy
echo [WARN] Rename still failing - trying robocopy /MOVE as a last resort ...
robocopy "dist\_internal.new" "dist\_internal" /MOVE /E /R:3 /W:2 /NFL /NDL /NJH /NJS >nul 2>&1
if exist "dist\_internal\python314.dll" goto swap_done
echo [ERROR] Could not move dist\_internal.new into place after 8 rename attempts and a robocopy fallback.
echo         The new build is staged at dist\_internal.new; the old app still works.
echo         Fix: close the app completely, then re-run this script.
exit /b 1
:swap_done

REM STEP 4 - move the exe (retry, then fail loudly).
move /Y "dist_onedir\ComfyRunPodDashboard\ComfyRunPodDashboard.exe" "dist\ComfyRunPodDashboard.exe" >nul
if errorlevel 1 (
    echo [WARN] Moving the exe failed - retrying after a short wait ...
    ping -n 4 127.0.0.1 >nul
    move /Y "dist_onedir\ComfyRunPodDashboard\ComfyRunPodDashboard.exe" "dist\ComfyRunPodDashboard.exe" >nul
)
if errorlevel 1 (
    echo [ERROR] Could not move the exe into dist\ - a file is locked.
    echo         dist\_internal is already updated; only the exe is stale.
    echo         Fix: close the app completely, then re-run this script.
    exit /b 1
)

if not exist "dist\_internal\python314.dll" (
    echo [ERROR] dist\_internal\python314.dll is missing after the flatten.
    exit /b 1
)
rmdir /S /Q "dist_onedir" >nul 2>&1

echo.
echo [INFO] Verifying the bundled exe contains the session-66 httpx-payload _sanitize patch...
.\venv\Scripts\python.exe scripts\verify_built_exe.py
if errorlevel 1 (
    echo.
    echo [ERROR] The freshly-built exe is MISSING the session-66 patch.
    echo         This usually means PyInstaller's build cache served a stale .pyc.
    echo         Fix: delete build\ComfyRunPodDashboard\localpycs, or the whole build\ tree, and re-run.
    exit /b 1
)
echo.
echo [OK] Build complete: dist\ComfyRunPodDashboard.exe (session-66 patch VERIFIED in the bundle)
echo      Run scripts\create_shortcuts.ps1 to create Desktop / Start Menu shortcuts.
if defined CRD_BUILD_THEN_TEST (
    echo [INFO] Not opening the app: the harness will open it.
) else (
    echo [INFO] Launching the dashboard ...
    start "" "dist\ComfyRunPodDashboard.exe"
)
REM BUILD-THEN-TEST (user decision 2026-12-22): when CRD_BUILD_THEN_TEST names harness cases (space-separated), run them
REM now - only reached after the bundle check passed. The harness restarts the app by design. Output goes to
REM scripts\test\results\build-then-test-console.txt. Not set = nothing happens.
if defined CRD_BUILD_THEN_TEST (
    echo [INFO] CRD_BUILD_THEN_TEST is set: running harness case^(s^): %CRD_BUILD_THEN_TEST%
    .\venv\Scripts\python.exe -u scripts\test\run.py %CRD_BUILD_THEN_TEST% > scripts\test\results\build-then-test-console.txt 2>&1
    if errorlevel 1 ( echo [WARN] Harness run ended with a failure exit code. ) else ( echo [INFO] Harness run finished OK. )
    echo [INFO] Harness output: scripts\test\results\build-then-test-console.txt
) else (
    echo [INFO] CRD_BUILD_THEN_TEST not set: no harness run after the build.
)
endlocal

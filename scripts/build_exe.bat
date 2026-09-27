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

REM Close a running instance - Windows cannot overwrite a running exe.
taskkill /F /IM ComfyRunPodDashboard.exe >nul 2>&1

REM Generate the app icon if it does not exist yet.
if not exist "assets\icon.ico" (
    echo [INFO] Generating assets\icon.ico ...
    .\venv\Scripts\python.exe scripts\generate_icon.py || (
        echo [WARN] Icon generation failed - building without custom icon.
    )
)

set ICON_ARG=
if exist "assets\icon.ico" set ICON_ARG=--icon assets\icon.ico

echo [INFO] Building standalone executable with PyInstaller ...
REM FOLDER BUILD (--onedir) for FAST STARTUP (user mandate 2026-09-27): a
REM --onefile exe unpacks the WHOLE program to a temp folder on EVERY launch
REM (slow, and antivirus scans the freshly-unpacked files). --onedir has no
REM per-launch unpack. The output is then FLATTENED into dist\ (see below) so
REM the exe path (dist\ComfyRunPodDashboard.exe) and the data store (dist\)
REM stay EXACTLY where they are — the user's library, .env, outputs and logs
REM are untouched.
.\venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onedir --windowed ^
    --name ComfyRunPodDashboard ^
    --distpath dist_onedir ^
    %ICON_ARG% ^
    --add-data "%CD%\frontend;frontend" ^
    --add-data "%CD%\backend\assistant_knowledge.md;backend" ^
    --add-data "%CD%\backend\assistant_guidelines.md;backend" ^
    --add-data "%CD%\backend\custom_node_registry.json;backend" ^
    --add-data "%CD%\backend\pod_status_helper.py;backend" ^
    --hidden-import uvicorn.logging ^
    --hidden-import uvicorn.loops.auto ^
    --hidden-import uvicorn.protocols.http.auto ^
    --hidden-import uvicorn.protocols.http.h11_impl ^
    --hidden-import uvicorn.protocols.websockets.auto ^
    --hidden-import uvicorn.protocols.websockets.wsproto_impl ^
    --hidden-import uvicorn.lifespan.on ^
    --hidden-import backend.agent_loop ^
    --hidden-import backend.agent_listeners ^
    --hidden-import backend.model_blacklist ^
    --hidden-import backend.hf_upload ^
    --hidden-import backend.model_hosting ^
    --hidden-import backend.pod_logs_archive ^
    --hidden-import backend.url_repair ^
    --hidden-import backend.civarchive ^
    --hidden-import backend.generation_queue ^
    --hidden-import backend.experiments ^
    --hidden-import backend.characters ^
    --hidden-import backend.body_types ^
    --hidden-import backend.memory_edit ^
    --hidden-import backend.data_paths ^
    --hidden-import backend.context_fetchers ^
    --hidden-import backend.gpu_preferences ^
    --hidden-import backend.gpu_stats ^
    --hidden-import backend.gpu_cooldowns ^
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
REM HARDENED 2026-09-27: the old flatten used a bare `move` with NO error check.
REM If a previous dist\_internal was still locked by a lingering WebView2/app
REM process, the rmdir failed with "Access is denied", the move then failed
REM with "The directory is not empty", and the script STILL reported success —
REM leaving dist\ComfyRunPodDashboard.exe with NO dist\_internal, which shows
REM as "Failed to load Python DLL ... python314.dll". Now: kill any instance,
REM wait, remove the old _internal, and FAIL LOUDLY if any step fails.
REM NOTE: no parentheses in the echo text below — a ")" inside an if-block
REM would close the block early and break the batch parser.
taskkill /F /IM ComfyRunPodDashboard.exe >nul 2>&1
REM ping, not timeout, so the wait works even in a non-interactive shell.
ping -n 3 127.0.0.1 >nul
if exist "dist\_internal" rmdir /S /Q "dist\_internal"
if exist "dist\_internal" (
    echo [ERROR] Could not remove the old dist\_internal - a file is locked.
    echo         Close the app completely, then re-run this script.
    exit /b 1
)
REM A stale dist\ComfyRunPodDashboard folder from an older build is harmless
REM because the new _internal goes to dist\_internal, so removal is best-effort.
if exist "dist\ComfyRunPodDashboard" rmdir /S /Q "dist\ComfyRunPodDashboard"
move /Y "dist_onedir\ComfyRunPodDashboard\ComfyRunPodDashboard.exe" "dist\ComfyRunPodDashboard.exe" >nul
if errorlevel 1 (
    echo [ERROR] Could not move the exe into dist\ - a file is locked.
    exit /b 1
)
REM RETRY (hardened 2026-09-27, seen live): the freshly-built _internal can be
REM briefly locked by antivirus/indexer scanning, so a single move can fail and
REM leave the exe with NO dist\_internal (the app then cannot start). Retry a
REM few times with a short wait before giving up.
move /Y "dist_onedir\ComfyRunPodDashboard\_internal" "dist\_internal" >nul
if errorlevel 1 (
    echo [WARN] First move of _internal failed - retrying after a short wait ...
    ping -n 4 127.0.0.1 >nul
    move /Y "dist_onedir\ComfyRunPodDashboard\_internal" "dist\_internal" >nul
)
if errorlevel 1 (
    echo [WARN] Second move of _internal failed - retrying once more ...
    ping -n 6 127.0.0.1 >nul
    move /Y "dist_onedir\ComfyRunPodDashboard\_internal" "dist\_internal" >nul
)
if errorlevel 1 (
    echo [ERROR] Could not move _internal into dist\ - a file is locked.
    echo         The exe is in place but dist\_internal is MISSING, so the app will NOT start.
    echo         Fix: re-run this script, or move
    echo              dist_onedir\ComfyRunPodDashboard\_internal   to   dist\_internal   by hand.
    exit /b 1
)
if not exist "dist\_internal\python314.dll" (
    echo [ERROR] dist\_internal\python314.dll is missing after the flatten.
    exit /b 1
)
rmdir /S /Q "dist_onedir"

echo.
echo [INFO] Verifying the bundled exe contains the session-66 httpx-payload _sanitize patch...
.\venv\Scripts\python.exe scripts\verify_built_exe.py
if errorlevel 1 (
    echo.
    echo [ERROR] The freshly-built exe is MISSING the session-66 patch.
    echo         This usually means PyInstaller's build cache served a stale .pyc.
    echo         Fix: delete the build\ and dist\ directories, then re-run this script.
    exit /b 1
)
echo.
echo [OK] Build complete: dist\ComfyRunPodDashboard.exe (session-66 patch VERIFIED in the bundle)
echo      Run scripts\create_shortcuts.ps1 to create Desktop / Start Menu shortcuts.
endlocal

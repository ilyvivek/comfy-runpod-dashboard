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
.\venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed ^
    --name ComfyRunPodDashboard ^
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

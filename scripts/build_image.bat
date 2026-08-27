@echo off
REM ============================================================
REM  Comfy RunPod Dashboard - build + push the tiered GHCR images
REM  Builds every STALE per-family image (or a specific family).
REM  Usage:
REM    scripts\build_image.bat            -> build all stale families
REM    scripts\build_image.bat <family>   -> build one family
REM  Requires: Docker CLI on PATH, GHCR_ENABLED=1 + GHCR_USER +
REM  GHCR_TOKEN in .env (a GitHub PAT with "packages: write").
REM ============================================================
setlocal
cd /d "%~dp0.."

if not exist "venv\Scripts\python.exe" (
    echo [ERROR] venv not found. Create it first:
    echo     python -m venv venv
    echo     .\venv\Scripts\python.exe -m pip install -r requirements.txt
    exit /b 1
)

set FAMILY=%~1

echo [INFO] Building GHCR image(s)...
if "%FAMILY%"=="" (
    .\venv\Scripts\python.exe -m backend.build_image_cli
) else (
    .\venv\Scripts\python.exe -m backend.build_image_cli "%FAMILY%"
)

if errorlevel 1 (
    echo [ERROR] Image build failed. See the output above.
    exit /b 1
)

echo.
echo [OK] Image build complete.
endlocal
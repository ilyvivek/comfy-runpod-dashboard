@echo off
REM ONE-TIME: copy every current favorite into C:\Users\Public\Downloads\ComfyUI Faves.
REM Double-click this file. It uses the project's venv Python when present.
setlocal
cd /d "%~dp0.."
if exist ".\venv\Scripts\python.exe" (
    ".\venv\Scripts\python.exe" "scripts\copy_faves_once.py"
) else (
    python "scripts\copy_faves_once.py"
)
echo.
pause

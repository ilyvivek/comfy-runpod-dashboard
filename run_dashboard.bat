@echo off
REM Runs the dashboard from source (no exe build required).
cd /d "%~dp0"
if not exist "venv\Scripts\python.exe" (
    echo [ERROR] venv not found. Run: python -m venv venv ^&^& .\venv\Scripts\python.exe -m pip install -r requirements.txt
    pause
    exit /b 1
)
.\venv\Scripts\python.exe desktop_app.py

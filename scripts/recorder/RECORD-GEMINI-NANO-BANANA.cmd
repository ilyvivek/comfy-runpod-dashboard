@echo off
cd /d "%~dp0..\.."
echo Starting Comfy Dashboard Recorder for gemini-nano-banana...
node scripts\recorder\record.js --session gemini-nano-banana
pause

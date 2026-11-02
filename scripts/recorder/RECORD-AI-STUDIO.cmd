@echo off
REM ============================================================
REM  MST - record the AI Studio setup flow by hand
REM
REM  Double-click this file to record how the AI Studio page is
REM  prepared: choose the model, set the system instructions, turn
REM  grounding off, CLOSE THE PANEL, attach the files, paste the
REM  prompt, press Send, then pull the notes back out.
REM
REM  This is the recording we need because the app currently fails to
REM  close the System instructions panel, and the script logs nothing
REM  about it. Watching you do it by hand captures the real control.
REM
REM  Or pass a session name to record something else, e.g.
REM      RECORD-AI-STUDIO.cmd aistudio-model-select
REM
REM  It closes the app, prepares everything, and starts the recording.
REM  (Behavior rule 18: the AI does everything it can; you only walk
REM  the checklist and press Done.)
REM ============================================================
title MST recording - AI Studio
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0record-aistudio.ps1" %*
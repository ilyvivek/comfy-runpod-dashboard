@echo off
REM ============================================================
REM  MST - record the NotebookLM slide Review step by hand
REM
REM  Double-click this file to record the new "Review" then
REM  "Proceed" steps NotebookLM added before slide generation.
REM
REM  It closes the app, prepares everything, and starts the recording.
REM  (Behavior rule 18: the AI does everything it can; you only walk
REM  the checklist and press Done.)
REM ============================================================
title MST recording - NotebookLM slide Review
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0record-gnb-slides.ps1" %*
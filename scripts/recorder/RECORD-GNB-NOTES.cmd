@echo off
REM ============================================================
REM  MST - record a NotebookLM flow by hand
REM
REM  Double-click this file to record the notes-generation journey
REM  (paste the notes, then /create_lecture).
REM
REM  Or pass a session name to record a different flow, e.g.
REM      RECORD-GNB-NOTES.cmd gnb-artifact-browse
REM
REM  It closes the app, prepares everything, and starts the recording.
REM  (Behavior rule 18: the AI does everything it can; you only walk
REM  the checklist and press Done.)
REM ============================================================
title MST recording - NotebookLM
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0record-gnb-notes.ps1" %*

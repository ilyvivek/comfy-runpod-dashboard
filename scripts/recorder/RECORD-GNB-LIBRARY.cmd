@echo off
REM ============================================================
REM  MST - record the NotebookLM artifact library
REM
REM  Double-click this file to record the Studio panel's artifact
REM  library twice: once with its artifacts, and once after every
REM  artifact has been deleted (the empty state).
REM
REM  It closes the app, prepares everything, and starts the recording.
REM  (Behavior rule 18: the AI does everything it can; you only walk
REM  the checklist and press Done.)
REM
REM  Or pass a session name to record a different flow, e.g.
REM      RECORD-GNB-LIBRARY.cmd gnb-artifact-browse
REM ============================================================
title MST recording - the NotebookLM artifact library
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0record-gnb-library.ps1" %*

@echo off
REM ============================================================
REM  MST - check my edits, rebuild the app, then start the AI Studio
REM  recording.
REM
REM  Double-click this file. It does everything in the right order and
REM  stops dead if anything is broken:
REM
REM    1. Syntax-checks the two files I edited (I have no terminal, so I
REM       could not check them myself).
REM    2. Rebuilds the packaged app, because you test the .exe and a stale
REM       build would silently run the OLD code - the whole point of the
REM       logging fix would be invisible.
REM    3. Starts the AI Studio recording, which is how we finally see how
REM       the System instructions panel is really closed.
REM
REM  Then, and only then, you do the three human things:
REM    - press "Start Recording" on the panel in the browser
REM    - walk the checklist it prints (the important one is step 4:
REM      close the panel exactly the way you normally would)
REM    - press "Done"
REM ============================================================
title MST - check, build, then record AI Studio
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0do-everything.ps1"
pause
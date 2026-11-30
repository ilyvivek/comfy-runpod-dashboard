@echo off
setlocal
title Delete non-favorite gallery media
echo ==========================================================
echo  Delete gallery images/videos that are NOT favorites
echo  Favorites are never touched. Deleted files go to the
echo  Recycle Bin, so this is recoverable.
echo ==========================================================
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0delete_non_favorites.ps1"
echo.
choice /C YN /M "Delete the files listed above"
if errorlevel 2 goto :cancel
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0delete_non_favorites.ps1" -Apply
goto :done
:cancel
echo Nothing was deleted.
:done
echo.
pause
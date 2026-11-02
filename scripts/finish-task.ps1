<#
  finish-task.ps1 - ONE-COMMAND end-of-task for Medical School Tutor.

  Combines the entire end-of-task sequence into a single command:
    1. Kill any running app / dev processes (single-instance lock)
    2. Syntax-check every JS file (node --check)
    3. Build the exe (npm run dist)
    4. Verify the packaged app.asar is fresh
    5. Refresh the INSTALLED copy (silent installer /S) so the Start Menu /
       desktop / taskbar shortcuts point at the current build
    6. Verify the installed copy is fresh
    7. Launch the app (shell-execute via explorer.exe)
    8. Verify the boot (process count + startup-error.log)
    9. git add -A + commit + push

  Usage (from the project root):
    powershell -ExecutionPolicy Bypass -File scripts\finish-task.ps1 "commit message"
    npm run finish -- "commit message"

  NOTE: this file must stay PURE ASCII (no em-dashes, no smart quotes).
  Windows PowerShell reads .ps1 files as ANSI; any non-ASCII byte can break
  the parser (the em-dash "---" mojibake issue from the rules file).

  Switches:
    -NoLaunch   skip launching the app after the build
    -NoPush     commit locally but skip git push (e.g. offline)
#>
param(
  [string]$CommitMessage = "",
  [switch]$NoLaunch,
  [switch]$NoPush
)

$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

# npm splits the commit message on spaces, so join every positional arg back.
if ($args.Count -gt 0) {
  $parts = @($CommitMessage) + @($args)
  $CommitMessage = ($parts | Where-Object { $_ -ne '' }) -join ' '
}

function Step($title) { Write-Host "`n===== $title =====" -ForegroundColor Cyan }

# ---------------------------------------------------------------------------
# 1. Kill running instances (a hidden tray instance or stale dev process holds
#    the single-instance lock and makes the new exe quit instantly).
# ---------------------------------------------------------------------------
Step "1/9 Kill running instances"
taskkill /F /IM "Medical School Tutor.exe" 2>$null | Out-Null
taskkill /F /IM electron.exe 2>$null | Out-Null
Start-Sleep -Seconds 1
Write-Host "Killed any running app / dev processes."

# ---------------------------------------------------------------------------
# 2. Syntax check every JS file (node --check) - catches typos before the build.
# ---------------------------------------------------------------------------
Step "2/9 Syntax check (node --check)"
$jsFiles = Get-ChildItem -Path electron, renderer\js -Recurse -Filter *.js -ErrorAction SilentlyContinue
$failed = $false
foreach ($f in $jsFiles) {
  node --check $f.FullName 2>&1 | Out-Null
  if ($LASTEXITCODE -ne 0) {
    Write-Host "SYNTAX ERROR in $($f.FullName)" -ForegroundColor Red
    $failed = $true
  }
}
if ($failed) { Write-Host "ABORT: syntax errors found - fix them before building." -ForegroundColor Red; exit 1 }
Write-Host "All $($jsFiles.Count) JS files pass node --check."

# ---------------------------------------------------------------------------
# 3. Build the exe (electron-builder). Must end with the NSIS installer lines.
# ---------------------------------------------------------------------------
Step "3/9 Build the exe (npm run dist)"
& npm.cmd run dist
if ($LASTEXITCODE -ne 0) { Write-Host "ABORT: the build failed - read the error above." -ForegroundColor Red; exit 1 }
Write-Host "Build succeeded."

# ---------------------------------------------------------------------------
# 4. Verify the packaged app.asar is fresh (newer than the newest source file).
# ---------------------------------------------------------------------------
Step "4/9 Verify the packaged app.asar is fresh"
$asar = Join-Path $root "dist\win-unpacked\resources\app.asar"
if (-not (Test-Path $asar)) { Write-Host "ABORT: app.asar is missing after the build." -ForegroundColor Red; exit 1 }
$newestSource = (Get-ChildItem -Path electron, renderer, assets, AI_Instructions -Recurse -File -ErrorAction SilentlyContinue |
  Sort-Object LastWriteTime -Descending | Select-Object -First 1).LastWriteTime
$asarTime = (Get-Item $asar).LastWriteTime
if ($asarTime -lt $newestSource) {
  Write-Host "WARNING: app.asar ($asarTime) is OLDER than the newest source ($newestSource)." -ForegroundColor Yellow
} else {
  Write-Host "app.asar is fresh ($asarTime)."
}

# ---------------------------------------------------------------------------
# 5. Refresh the INSTALLED copy (silent installer /S). The Start Menu / desktop
#    / taskbar shortcuts point at %LOCALAPPDATA%\Programs\Medical School Tutor,
#    which is a SEPARATE snapshot - rebuilding dist/win-unpacked does NOT update
#    it. Without this, the user sees OLD behavior via the shortcuts.
# ---------------------------------------------------------------------------
Step "5/9 Refresh the installed copy (silent installer)"
$installer = Get-ChildItem -Path (Join-Path $root "dist") -Filter "Medical School Tutor Setup *.exe" |
  Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not $installer) { Write-Host "ABORT: the installer was not found in dist\." -ForegroundColor Red; exit 1 }
Write-Host "Running: $($installer.Name) /S"
Start-Process -FilePath $installer.FullName -ArgumentList "/S" -Wait
Write-Host "Installer finished (settings preserved)."

# ---------------------------------------------------------------------------
# 6. Verify the installed copy is fresh.
# ---------------------------------------------------------------------------
Step "6/9 Verify the installed copy is fresh"
$installedAsar = Join-Path $env:LOCALAPPDATA "Programs\Medical School Tutor\resources\app.asar"
if (Test-Path $installedAsar) {
  $instTime = (Get-Item $installedAsar).LastWriteTime
  Write-Host "Installed app.asar timestamp: $instTime"
  if ($instTime -lt $asarTime) { Write-Host "WARNING: the installed copy may be stale." -ForegroundColor Yellow }
  else { Write-Host "Installed copy is fresh." }
} else {
  Write-Host "WARNING: installed copy not found at $installedAsar" -ForegroundColor Yellow
}

# ---------------------------------------------------------------------------
# 7. Launch the app (shell-execute - NEVER from a terminal with redirected
#    pipes; the exe exits with code 0 in that case).
# ---------------------------------------------------------------------------
Step "7/9 Launch the app"
if ($NoLaunch) {
  Write-Host "Skipping launch (-NoLaunch)."
} else {
  explorer.exe (Join-Path $root "dist\win-unpacked\Medical School Tutor.exe")
  Write-Host "Launched via explorer.exe (shell-execute)."
}

# ---------------------------------------------------------------------------
# 8. Verify the boot (4 processes + a fresh 'app is ready' line).
# ---------------------------------------------------------------------------
Step "8/9 Verify the boot"
Start-Sleep -Seconds 6
$procs = (tasklist | Select-String "Medical School Tutor").Count
Write-Host "Running processes: $procs (expect 4: main + renderer + GPU + utility)."
$startupLog = Join-Path $root "startup-error.log"
if (Test-Path $startupLog) {
  $lastReady = Get-Content $startupLog | Select-String "app is ready" | Select-Object -Last 1
  Write-Host "Last boot-ready line: $lastReady"
} else {
  Write-Host "WARNING: startup-error.log not found." -ForegroundColor Yellow
}

# ---------------------------------------------------------------------------
# 9. Commit + push (mandatory per the behavior rules section 10).
# ---------------------------------------------------------------------------
Step "9/9 Commit + push"
if (-not $CommitMessage) { $CommitMessage = "MST update $(Get-Date -Format 'yyyy-MM-dd HH:mm')" }
git add -A
git commit -m $CommitMessage
if ($LASTEXITCODE -ne 0) { Write-Host "Commit reported a problem (possibly nothing to commit)." -ForegroundColor Yellow }
if ($NoPush) {
  Write-Host "Skipping push (-NoPush) - the local commit is preserved."
} else {
  git push
  if ($LASTEXITCODE -ne 0) { Write-Host "Push failed (offline/auth?) - the local commit is preserved; retry later." -ForegroundColor Yellow }
}

Write-Host "`n===== DONE - all end-of-task steps completed =====" -ForegroundColor Green
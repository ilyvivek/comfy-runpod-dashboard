# MST - check the AI's edits, rebuild, then record (one click)
#
# === Why this exists ===
# 2026-10-04: the AI has no terminal in the mode it was working in, so it
# could not run a syntax check, could not run the build, and could not start
# the recorder itself. Handing the user three separate command lines would
# violate behavior rule 18 (the user is not a technician). This script does all
# three in order and stops dead on the first failure, so the user's entire
# effort is one double-click followed by the three human-only recording steps.

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)   # scripts\recorder -> repo root

function Say($msg) { Write-Host $msg }

Say ''
Say '=== MST: check -> build -> record ======================================='
Say ''

# ------------------------------------------------- 1. syntax check the edits
Say '[1/4] Checking the edited files for syntax errors...'
Push-Location $repo
$files = @('mst-automation.user.js', 'scripts\recorder\record.js')
$bad = $false
foreach ($f in $files) {
  & node '--check' $f
  if ($LASTEXITCODE -ne 0) {
    Say "      FAILED: $f has a syntax error."
    $bad = $true
  } else {
    Say "      ok: $f"
  }
}
Pop-Location
if ($bad) {
  Say ''
  Say '!!! A file I edited has a syntax error, so nothing was built and no'
  Say '!!! recording was started. Tell Roo - it will fix the file first.'
  Say ''
  exit 1
}

# ------------------------------------------------------------- 2. build it
Say ''
Say '[2/4] Building the packaged app (this takes a few minutes)...'
Say '      You test the .exe, so a stale build would run the OLD code.'
Push-Location $repo
& npm run dist
$buildExit = $LASTEXITCODE
Pop-Location
if ($buildExit -ne 0) {
  Say ''
  Say "!!! The build FAILED (exit code $buildExit). Nothing further was started."
  Say '!!! Tell Roo what the window said.'
  Say ''
  exit 1
}
Say '      build finished.'

# ------------------------------------------------ 3. prepare + start the recorder
Say ''
Say '[3/4] Preparing the AI Studio recording...'
& (Join-Path $PSScriptRoot 'record-aistudio.ps1')

Say ''
Say '[4/4] All done.'
Say 'When the recording window closes, tell Roo it is finished and the'
Say 'analysis starts from the report it wrote.'
Say ''
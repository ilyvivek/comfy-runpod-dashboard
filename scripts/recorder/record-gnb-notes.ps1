# MST — record the GNB notes-generation sequence (one click)
#
# === Why this exists ===
# Behavior rule 18: every step the AI can do itself, the AI does. The user is
# not a technician. So this script does ALL the preparation and hands over at
# the exact moment a human action is required.
#
# It does, in order:
#   1. Closes the Medical School Tutor app (a running app would move the page
#      out from under the recording - its boot sweep and its GNB queue share
#      the very tab being recorded).
#   2. Closes any leftover debug-profile Chrome (ONLY the one carrying
#      mst-chrome-profile - never the user's real Chrome).
#   3. Deletes the test marker file left behind by an interrupted test run.
#   4. Runs the recorder tool's own self-check and STOPS if it fails.
#   5. Finds a real lecture transcript in Course_Files and puts it on the
#      CLIPBOARD, so the user has something real to paste and never has to
#      invent text.
#   6. Prints the exact command to type, so nothing has to be remembered.
#   7. Starts the recording.
#
# WHAT THE USER DOES (and only this): press "Start Recording" on the panel in
# the browser, walk the checklist once, press Done.

$ErrorActionPreference = 'Stop'
$repo    = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)   # scripts\recorder -> repo root
$course  = Join-Path $repo 'Course_Files'
$marker  = Join-Path $env:USERPROFILE 'Documents\MST\.mst-test-cdp-port'

# WHICH SESSION? Pass a name to record something other than the notes
# journey, e.g.  RECORD-GNB-NOTES.cmd gnb-artifact-browse . A session that
# pastes notes needs the clipboard primed; one that only browses artifacts does
# not, so the transcript step is skipped for it rather than failing on a flow
# where there is nothing to paste.
$session = if ($args.Count -ge 1 -and $args[0]) { $args[0] } else { 'gnb-notes-generation' }
$needsClipboard = ($session -eq 'gnb-notes-generation')

function Say($msg) { Write-Host $msg }

Say ''
Say '=== MST recording launcher ==========================================='
Say ''

# ---------------------------------------------------------------- 1. the app
Say '[1/6] Closing the Medical School Tutor app...'
foreach ($img in @('Medical School Tutor.exe', 'electron.exe')) {
  Get-Process -Name ([IO.Path]::GetFileNameWithoutExtension($img)) -ErrorAction SilentlyContinue |
    ForEach-Object { try { Stop-Process -Id $_.Id -Force -ErrorAction Stop; Say "      stopped $($_.ProcessName)" } catch {} }
}
Start-Sleep -Milliseconds 800

# ------------------------------------------- 2. leftover debug-profile Chrome
Say '[2/6] Closing any leftover debug Chrome (only the app''s own profile)...'
try {
  Get-CimInstance Win32_Process -Filter "Name='chrome.exe'" -ErrorAction Stop |
    Where-Object { $_.CommandLine -like '*mst-chrome-profile*' } |
    ForEach-Object { try { Stop-Process -Id $_.ProcessId -Force -ErrorAction Stop; Say '      stopped a leftover Chrome' } catch {} }
} catch { Say '      (skipped - could not inspect the process list; a leftover Chrome is harmless, the recorder reuses it)' }
Start-Sleep -Milliseconds 500

# ------------------------------------------------------- 3. the test marker
Say '[3/6] Clearing the test marker file...'
if (Test-Path $marker) { Remove-Item $marker -Force; Say '      removed' } else { Say '      nothing to remove' }

# --------------------------------------------------------- 4. self-check
Say '[4/6] Running the recorder tool''s self-check...'
Push-Location $repo
& node 'scripts\recorder\selftest.js'
$selfTestExit = $LASTEXITCODE
Pop-Location
if ($selfTestExit -ne 0) {
  Say ''
  Say '!!! The recorder tool FAILED its self-check. Recording now would waste your'
  Say '!!! time. Nothing has been started. Tell Roo and this launcher stops here.'
  Say ''
  Read-Host 'Press Enter to close this window'
  exit 1
}
Say '      self-check passed.'

# ------------------------------------- 5. real notes on the clipboard
if (-not $needsClipboard) {
  Say "[5/6] This session does not paste anything, so no clipboard is needed."
  $command = '/create_lecture Test2 with 1 lecture'
} else {
Say '[5/6] Finding a real lecture transcript to paste...'
$sample = $null
if (Test-Path $course) {
  $sample = Get-ChildItem -Path $course -Recurse -Filter '*.txt' -File -ErrorAction SilentlyContinue |
    Where-Object {
      $_.FullName -notlike '*\_archive\*' -and
      $_.FullName -notlike '*\AI Lecture\*' -and
      $_.Length -gt 500
    } |
    Sort-Object Length -Descending |
    Select-Object -First 1
}
if ($null -eq $sample) {
  Say '      No usable transcript was found under Course_Files.'
  Say '      Recording a paste of made-up text is not useful, so this launcher stops.'
  Say '      Tell Roo and the launcher can be pointed at a file you choose.'
  Say ''
  Read-Host 'Press Enter to close this window'
  exit 1
}
$text = Get-Content -LiteralPath $sample.FullName -Raw
Set-Clipboard -Value $text
$topic = [IO.Path]::GetFileNameWithoutExtension($sample.Name) -replace '\s*Recording\s*$',''
$command = "/create_lecture $topic with 1 lecture"
Say "      using: $($sample.Name)  ($($text.Length) characters)"
Say '      it is now on your clipboard - press Ctrl+V when the checklist says to paste.'
}

# ------------------------------------------------- 6. the command to type
Say ''
Say '----------------------------------------------------------------------'
Say '  TYPE THIS EXACTLY into the NotebookLM chat box:'
Say ''
Say "      $command"
Say ''
Say '----------------------------------------------------------------------'
Say ''

# -------------------------------------------------------- 7. record
Say '[6/6] Starting the recording. The browser window will open in a moment.'
Say ''
Say '  >>> In the browser: press "Start Recording" on the little panel,'
Say '  >>> walk the checklist once, then press "Done".'
Say ''

Push-Location $repo
& node 'scripts\recorder\record.js' '--session' $session
$recExit = $LASTEXITCODE
Pop-Location

Say ''
if ($recExit -eq 0) {
  Say '=== Recording finished. The report is in scripts\recorder\out\ ==='
  Say '=== Tell Roo it is done and the analysis starts there.            ==='
} else {
  Say "=== The recording ended with exit code $recExit. Tell Roo what the"
  Say '=== window said and it will be diagnosed from there.            ==='
}
Say ''
Read-Host 'Press Enter to close this window'

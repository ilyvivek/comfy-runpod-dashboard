# MST — record the NotebookLM slide Review step (Review then Proceed) (one click)
#
# === Why this exists ===
# Behavior rule 18: every step the AI can do itself, the AI does. The user is
# not a technician. So this script does ALL the preparation and hands over at
# the exact moment a human action is required.
#
# It does, in order:
#   1. Closes the Medical School Tutor app. This one is NOT optional: the
#      recorder drives the app's OWN Chrome (the same debugging port and the
#      same profile), and a running app would run its artifact sweep against
#      the very notebook we are recording - it would download the artifacts
#      and clear the very unseen dots this session exists to capture.
#   2. Closes any leftover debug-profile Chrome (ONLY the one carrying
#      mst-chrome-profile - never the user's real Chrome).
#   3. Deletes the test marker file left behind by an interrupted test run.
#   4. Runs the recorder tool's own self-check and STOPS if it fails.
#   5. Prints the checklist, so nothing has to be remembered.
#   6. Starts the recording.
#
# WHAT THE USER DOES (and only this): open the notebook, press "Start
# Recording" on the panel, walk the checklist once, press Done.
#
# The recording is DIAGNOSTIC: it writes a report for the AI to read. It is
# NOT saved into the app's script store (--no-store), because these clicks are
# the user observing the page, not steps the app should ever replay.

$ErrorActionPreference = 'Stop'
$repo    = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)   # scripts\recorder -> repo root
$marker  = Join-Path $env:USERPROFILE 'Documents\MST\.mst-test-cdp-port'

# WHICH SESSION? Pass a name to record something else.
$session = if ($args.Count -ge 1 -and $args[0]) { $args[0] } else { 'gnb-slides-review' }

function Say($msg) { Write-Host $msg }

Say ''
Say '=== MST recording launcher - the NotebookLM slide Review step ============'
Say ''

# ---------------------------------------------------------------- 1. the app
Say '[1/5] Closing the Medical School Tutor app...'
foreach ($img in @('Medical School Tutor.exe', 'electron.exe')) {
  Get-Process -Name ([IO.Path]::GetFileNameWithoutExtension($img)) -ErrorAction SilentlyContinue |
    ForEach-Object { try { Stop-Process -Id $_.Id -Force -ErrorAction Stop; Say "      stopped $($_.ProcessName)" } catch {} }
}
Start-Sleep -Milliseconds 900
Say '      (the app will need to be reopened after the recording - its own sweep'
Say '       would otherwise download the artifacts and clear their unseen dots)'

# ------------------------------------------- 2. leftover debug-profile Chrome
Say '[2/5] Closing any leftover debug Chrome (only the app''s own profile)...'
try {
  Get-CimInstance Win32_Process -Filter "Name='chrome.exe'" -ErrorAction Stop |
    Where-Object { $_.CommandLine -like '*mst-chrome-profile*' } |
    ForEach-Object { try { Stop-Process -Id $_.ProcessId -Force -ErrorAction Stop; Say '      stopped a leftover Chrome' } catch {} }
} catch { Say '      (skipped - could not inspect the process list; a leftover Chrome is harmless, the recorder reuses it)' }
Start-Sleep -Milliseconds 600

# ------------------------------------------------------- 3. the test marker
Say '[3/5] Clearing the test marker file...'
if (Test-Path $marker) { Remove-Item $marker -Force; Say '      removed' } else { Say '      nothing to remove' }

# --------------------------------------------------------- 4. self-check
Say '[4/5] Running the recorder tool''s self-check...'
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

# ------------------------------------------------- 5. the checklist + record
Say '[5/5] Starting the recording. The browser window will open in a moment.'
Say ''
Say '  >>> IN THE BROWSER, DO ONLY THIS:'
Say '    1. Open the "Medical School Tutor" notebook.'
Say '    2. Make sure the source for a topic whose slides still need generating'
Say '       is in the sources list (e.g. "Breast Disorders").'
Say '    3. Press "Start Recording" on the little panel.'
Say '    4. Follow the checklist: click into the chat box, type the /create_lecture'
Say '       command shown on the panel, press Send, WAIT for the new Review step,'
Say '       click "Review", then click "Proceed", then wait for the shimmer.'
Say '    5. Press "Done".'
Say ''

Push-Location $repo
& node 'scripts\recorder\record.js' '--session' $session '--no-store'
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
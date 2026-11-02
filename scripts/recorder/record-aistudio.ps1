# MST - record the AI Studio setup sequence (one click)
#
# === Why this exists ===
# 2026-10-04: the app opened the System instructions card, failed to close it
# on every run (Test7, Test8, Test9, Test10 all left it open), and logged
# NOTHING about the close - so the failure had to be guessed at from indirect
# evidence, and three guesses in a row were wrong. The only trustworthy source
# is the user performing the flow by hand while the recorder captures the real
# elements. This launcher gets that down to one double-click.
#
# Behavior rule 18: every step the AI can do itself, the AI does. The user is
# not a technician. So this script does ALL the preparation and hands over at
# the exact moment a human action is required.
#
# It does, in order:
#   1. Closes the Medical School Tutor app (a running app would move the page
#      out from under the recording - it polls every 5 seconds and drives the
#      very tab being recorded).
#   2. Closes any leftover debug-profile Chrome (ONLY the one carrying
#      mst-chrome-profile - never the user's real Chrome).
#   3. Deletes the test marker file left behind by an interrupted test run.
#   4. Runs the recorder tool's own self-check and STOPS if it fails.
#   5. Puts the REAL AI Studio instructions on the CLIPBOARD, so the user has
#      the genuine text to paste and never has to invent or hunt for it.
#   6. Prints the exact checklist to walk.
#   7. Starts the recording.
#
# WHAT THE USER DOES (and only this): press "Start Recording" on the panel in
# the browser, walk the checklist once, press Done.

$ErrorActionPreference = 'Stop'
$repo   = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)   # scripts\recorder -> repo root
$marker = Join-Path $env:USERPROFILE 'Documents\MST\.mst-test-cdp-port'

# WHICH SESSION? Pass a name to record something else, e.g.
# RECORD-AI-STUDIO.cmd aistudio-model-select
$session = if ($args.Count -ge 1 -and $args[0]) { $args[0] } else { 'aistudio-notes-generation' }

function Say($msg) { Write-Host $msg }

Say ''
Say '=== MST recording launcher - AI Studio =================================='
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

# ------------------------------- 5. the real instructions on the clipboard
Say '[5/6] Loading the real AI Studio instructions onto your clipboard...'
$instrPath = Join-Path $repo 'AI_Instructions\AI_Studio_Notes_Algorithm.md'
if (-not (Test-Path $instrPath)) {
  Say "      Could not find $instrPath - this launcher stops."
  Say '      Tell Roo; the file must exist before the page can be recorded.'
  Say ''
  Read-Host 'Press Enter to close this window'
  exit 1
}
$instr = Get-Content -LiteralPath $instrPath -Raw
Set-Clipboard -Value $instr
Say "      using: AI_Studio_Notes_Algorithm.md  ($($instr.Length) characters)"
Say '      it is now on your clipboard - press Ctrl+V in the instructions box.'

# ------------------------------------------------- 6. the checklist to walk
Say ''
Say '----------------------------------------------------------------------'
Say '  THE CHECKLIST (the browser window will open in a moment):'
Say ''
Say '   1. Choose the model. IMPORTANT: if a search box appears, TYPE the'
Say '      model name into it first - do not click a generic category card.'
Say ''
Say '   2. Open Run settings > System instructions, and PASTE (Ctrl+V) the'
Say '      text that is on your clipboard into that box.'
Say '      >>> THIS IS THE STEP WE NEED TO SEE. <<<'
Say ''
Say '   3. In the same panel, turn Grounding OFF if it is on.'
Say ''
Say '   4. *** CLOSE THE PANEL THE WAY YOU NORMALLY WOULD. ***'
Say '      >>> THIS IS THE STEP THAT IS BROKEN IN THE APP. <<<'
Say '      >>> Do it exactly as you do it by hand - that is the whole point. <<<'
Say ''
Say '   5. Attach a lecture file with the paperclip.'
Say ''
Say '   6. Click the prompt box and paste any short note (it does not matter'
Say '      what it says).'
Say ''
Say '   7. Press Send, wait for the answer, then send the doublecheck'
Say '      command the app normally sends.'
Say ''
Say '   8. Hover the FINAL answer, click Edit, and copy the notes out.'
Say ''
Say '   When you reach the end, press "Done" on the panel.'
Say ''
Say '----------------------------------------------------------------------'
Say ''

# -------------------------------------------------------- 7. record
Say '[6/6] Starting the recording. The browser window will open in a moment.'
Say ''
Say '  >>> In the browser: press "Start Recording" on the little panel,'
Say '  >>> walk the checklist above once, then press "Done".'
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
  Say "=== The recording ended with exit code $recExit. ==="
  Say '=== Do NOT worry: the session folder now always contains a        ==='
  Say '=== WHAT-HAPPENED.txt and a recorder.log explaining what went    ==='
  Say '=== wrong. Tell Roo it is done and it will be read from there.    ==='
}
Say ''
Read-Host 'Press Enter to close this window'
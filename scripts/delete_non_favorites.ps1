<#
Delete gallery outputs that are NOT favorites.

STANDALONE: this script does not import or touch any app code. It reads the
app's favorites data files and deletes media files from dist\outputs.

SAFETY RULES
  * A file is protected when its NAME is in dist\gallery_favorites.json, when a
    same-named file exists in the "ComfyUI Faves" mirror folder, or (only with
    -ProtectExperiments) when it is referenced by dist\experiment_history.json.
  * Protected files are never deleted; a final check re-verifies every favorite
    that existed before still exists after.
  * It REFUSES to run if it finds zero favorites (that would delete everything).
  * Deletion uses the Windows Recycle Bin, so a mistake is recoverable.
  * Preview is the default. Nothing is deleted unless -Apply is passed.

USAGE
  powershell -ExecutionPolicy Bypass -File scripts\delete_non_favorites.ps1
      -> preview only (counts and a sample)
  powershell -ExecutionPolicy Bypass -File scripts\delete_non_favorites.ps1 -Apply
      -> actually deletes (to Recycle Bin)
  ... -ProtectExperiments   also keep images referenced by experiment history
  ... -Report out.txt       write the full deleted list to a file
#>
[CmdletBinding()]
param(
    [string]$OutputsDir = "",
    [string]$FavoritesFile = "",
    [string]$FavesDir = "C:\Users\Public\Downloads\ComfyUI Faves",
    [string]$ExperimentHistory = "",
    [switch]$ProtectExperiments,
    [switch]$Apply,
    [string]$Report = ""
)

$ErrorActionPreference = "Stop"
$MediaExtensions = @(".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4", ".webm")

$Root = Split-Path -Parent $PSScriptRoot
if (-not $OutputsDir)         { $OutputsDir = Join-Path $Root "dist\outputs" }
if (-not $FavoritesFile)      { $FavoritesFile = Join-Path $Root "dist\gallery_favorites.json" }
if (-not $ExperimentHistory)  { $ExperimentHistory = Join-Path $Root "dist\experiment_history.json" }

Write-Output "=========================================================="
Write-Output " Delete NON-favorite gallery media"
Write-Output " Mode      : $(if ($Apply) { 'APPLY (deletes to Recycle Bin)' } else { 'PREVIEW (deletes nothing)' })"
Write-Output " Started   : $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
Write-Output " Machine   : $env:COMPUTERNAME   User: $env:USERNAME"
Write-Output " Outputs   : $OutputsDir"
Write-Output " Favorites : $FavoritesFile"
Write-Output " Mirror    : $FavesDir"
Write-Output " Experiments protected: $($ProtectExperiments.IsPresent)"
Write-Output "=========================================================="

if (-not (Test-Path -LiteralPath $OutputsDir)) {
    Write-Output "ABORT: the outputs folder does not exist: $OutputsDir"
    exit 3
}
if (-not (Test-Path -LiteralPath $FavoritesFile)) {
    Write-Output "ABORT: the favorites file does not exist: $FavoritesFile"
    Write-Output "Without it every media file would look non-favorite, so nothing is touched."
    exit 3
}

# ---- Build the protected-name set -------------------------------------------
$Fav = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)

$raw = Get-Content -LiteralPath $FavoritesFile -Raw | ConvertFrom-Json
if ($raw -is [System.Array]) { $favList = $raw } else { $favList = $raw.favorites }
if ($null -eq $favList) { $favList = @() }
foreach ($n in $favList) {
    $name = ([string]$n).Trim()
    if ($name) { [void]$Fav.Add($name) }
}
$favFromJson = $Fav.Count

# Mirror folder: a same-named file there is treated as a favorite too.
$mirrorCount = 0
if (Test-Path -LiteralPath $FavesDir) {
    foreach ($f in (Get-ChildItem -LiteralPath $FavesDir -File -ErrorAction SilentlyContinue)) {
        if ($Fav.Add($f.Name)) { $mirrorCount++ }
    }
}

# Optional: protect images referenced by experiment history.
$expCount = 0
if ($ProtectExperiments -and (Test-Path -LiteralPath $ExperimentHistory)) {
    try {
        $hist = Get-Content -LiteralPath $ExperimentHistory -Raw | ConvertFrom-Json
        foreach ($g in @($hist.groups)) {
            if ($null -eq $g) { continue }
            foreach ($img in @($g.images)) {
                if ($null -eq $img) { continue }
                $fn = ([string]$img.filename).Trim()
                if ($fn -and $Fav.Add($fn)) { $expCount++ }
            }
        }
    } catch {
        Write-Output "WARNING: could not read the experiment history ($($_.Exception.Message)); continuing without it."
    }
}

Write-Output "Protected names: $($Fav.Count) total ($favFromJson from favorites, $mirrorCount extra from the Faves folder, $expCount extra from experiments)."

if ($Fav.Count -eq 0) {
    Write-Output "ABORT: zero favorites found. Refusing to run because every file would be deleted."
    exit 3
}

# ---- Scan the outputs --------------------------------------------------------
$all = Get-ChildItem -LiteralPath $OutputsDir -Recurse -File -ErrorAction SilentlyContinue |
       Where-Object { $MediaExtensions -contains $_.Extension.ToLowerInvariant() }

$keep = New-Object System.Collections.Generic.List[object]
$drop = New-Object System.Collections.Generic.List[object]
foreach ($f in $all) {
    if ($Fav.Contains($f.Name)) { $keep.Add($f) } else { $drop.Add($f) }
}

$dropBytes = ($drop | Measure-Object -Property Length -Sum).Sum
if ($null -eq $dropBytes) { $dropBytes = 0 }

Write-Output ""
Write-Output "SCAN RESULT"
Write-Output "  media files found : $($all.Count)"
Write-Output "  protected (keep)  : $($keep.Count)"
Write-Output "  to delete         : $($drop.Count)  ($([math]::Round($dropBytes / 1GB, 2)) GB)"
Write-Output ""

if ($drop.Count -gt 0) {
    Write-Output "First 10 files to delete:"
    $drop | Select-Object -First 10 | ForEach-Object { Write-Output ("  " + $_.FullName) }
    Write-Output ""
}

# Remember which favorites actually exist on disk right now (for the final check).
$favPresentBefore = New-Object System.Collections.Generic.List[string]
foreach ($f in $keep) { $favPresentBefore.Add($f.FullName) }

if (-not $Apply) {
    Write-Output "PREVIEW ONLY - nothing was deleted."
    Write-Output "Re-run the same command with -Apply (or use the .cmd launcher and confirm) to delete."
    exit 0
}

# ---- Delete ------------------------------------------------------------------
Add-Type -AssemblyName Microsoft.VisualBasic

$deleted = New-Object System.Collections.Generic.List[string]
$failed  = New-Object System.Collections.Generic.List[string]
$reportLines = New-Object System.Collections.Generic.List[string]
$reportLines.Add("Delete non-favorites run: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')")

foreach ($f in $drop) {
    # Defensive re-check immediately before the delete.
    if ($Fav.Contains($f.Name)) { continue }
    try {
        [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile(
            $f.FullName,
            [Microsoft.VisualBasic.FileIO.UIOption]::OnlyErrorDialogs,
            [Microsoft.VisualBasic.FileIO.RecycleOption]::SendToRecycleBin)
        $deleted.Add($f.FullName)
        $reportLines.Add("DELETED $($f.FullName)")
    } catch {
        $failed.Add($f.FullName)
        $reportLines.Add("FAILED  $($f.FullName)  -- $($_.Exception.Message)")
        Write-Output "FAILED to delete: $($f.FullName) -- $($_.Exception.Message)"
    }

    # Delete the recipe sidecar that belongs to a removed video/non-PNG output.
    $side = "$($f.FullName).recipe.json"
    if (Test-Path -LiteralPath $side) {
        try {
            [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile(
                $side,
                [Microsoft.VisualBasic.FileIO.UIOption]::OnlyErrorDialogs,
                [Microsoft.VisualBasic.FileIO.RecycleOption]::SendToRecycleBin)
            $reportLines.Add("DELETED $side")
        } catch {
            $reportLines.Add("FAILED  $side  -- $($_.Exception.Message)")
        }
    }
}

# Remove date folders that are now empty (best effort, only direct children).
$removedFolders = 0
foreach ($d in (Get-ChildItem -LiteralPath $OutputsDir -Directory -ErrorAction SilentlyContinue)) {
    $left = @(Get-ChildItem -LiteralPath $d.FullName -Force -ErrorAction SilentlyContinue)
    if ($left.Count -eq 0) {
        try { Remove-Item -LiteralPath $d.FullName -Force; $removedFolders++ } catch { }
    }
}

# ---- Final safety verification ----------------------------------------------
$missing = New-Object System.Collections.Generic.List[string]
foreach ($p in $favPresentBefore) {
    if (-not (Test-Path -LiteralPath $p)) { $missing.Add($p) }
}

Write-Output ""
Write-Output "RESULT"
Write-Output "  deleted to Recycle Bin : $($deleted.Count)"
Write-Output "  failed                 : $($failed.Count)"
Write-Output "  empty folders removed  : $removedFolders"
Write-Output "  favorites checked      : $($favPresentBefore.Count)"
Write-Output "  favorites missing      : $($missing.Count)"

if ($Report) {
    $reportLines.Add("SUMMARY deleted=$($deleted.Count) failed=$($failed.Count) favorites_checked=$($favPresentBefore.Count) missing=$($missing.Count)")
    try {
        Set-Content -LiteralPath $Report -Value $reportLines -Encoding UTF8
        Write-Output "  full list written to   : $Report"
    } catch {
        Write-Output "  WARNING: could not write the report file: $($_.Exception.Message)"
    }
}

if ($missing.Count -gt 0) {
    Write-Output ""
    Write-Output "SAFETY FAILURE: these favorite files are missing after the run:"
    foreach ($m in $missing) { Write-Output "  $m" }
    Write-Output "Restore them from the Recycle Bin immediately."
    exit 2
}

Write-Output ""
Write-Output "Done. Every favorite that existed before the run still exists."
exit 0
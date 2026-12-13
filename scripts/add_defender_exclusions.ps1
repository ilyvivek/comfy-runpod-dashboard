# Adds Windows Defender scan exclusions for this project's BUILD folders only, so the
# exe build is not slowed by antivirus scanning ~2,000 freshly copied files.
# Only build output is excluded - never outputs, downloads or the whole dist folder.
# Needs administrator rights (Windows asks "allow changes?" - click Yes).
$root = Split-Path -Parent $PSScriptRoot
$paths = @(
    (Join-Path $root 'build'),
    (Join-Path $root 'dist_onedir'),
    (Join-Path $root 'dist\_internal'),
    (Join-Path $root 'dist\_internal.new')
)
Write-Host "[Defender] $(Get-Date -Format o) - adding scan exclusions for:"
$paths | ForEach-Object { Write-Host "   $_" }
try {
    Add-MpPreference -ExclusionPath $paths -ErrorAction Stop
    $now = (Get-MpPreference).ExclusionPath
    $missing = $paths | Where-Object { $now -notcontains $_ }
    if ($missing) { Write-Host "[Defender] WARNING - not found after adding: $($missing -join ', ')" }
    else { Write-Host "[Defender] OK - all 4 build folders are now excluded." }
} catch {
    Write-Host "[Defender] FAILED: $($_.Exception.Message)"
}
Start-Sleep -Seconds 4

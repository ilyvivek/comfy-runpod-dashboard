# Creates Windows shortcuts for Comfy RunPod Dashboard on the Desktop and in
# the Start Menu so the app behaves like an installed program (taskbar-pinnable).
#
# Usage:  powershell -ExecutionPolicy Bypass -File scripts\create_shortcuts.ps1
param(
    # Path to the launcher. Defaults to the built exe if present, else run_dashboard.bat.
    [string]$TargetPath = ""
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot

if (-not $TargetPath) {
    $vbs = Join-Path $projectRoot "scripts\launch_dashboard.vbs"
    $exe = Join-Path $projectRoot "dist\ComfyRunPodDashboard.exe"
    if (Test-Path $vbs) {
        $TargetPath = "wscript.exe"
        $Arguments   = "`"$vbs`""
    } elseif (Test-Path $exe) {
        $TargetPath = $exe
        $Arguments   = ""
    } else {
        $TargetPath = Join-Path $projectRoot "run_dashboard.bat"
        $Arguments   = ""
    }
}

$IconPath = Join-Path $projectRoot "assets\icon.ico"
$WorkingDir = $projectRoot

$shell = New-Object -ComObject WScript.Shell

function New-Shortcut($destination) {
    $dir = Split-Path -Parent $destination
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir | Out-Null }
    $lnk = $shell.CreateShortcut($destination)
    $lnk.TargetPath       = $TargetPath
    $lnk.Arguments        = $Arguments
    $lnk.WorkingDirectory = $WorkingDir
    $lnk.Description       = "Ephemeral RunPod & ComfyUI Orchestration Dashboard"
    if (Test-Path $IconPath) { $lnk.IconLocation = "$IconPath,0" }
    $lnk.Save()
    Write-Host "[OK] Shortcut created: $destination"
}

# Desktop shortcut
$desktop = [Environment]::GetFolderPath("Desktop")
New-Shortcut (Join-Path $desktop "Comfy RunPod Dashboard.lnk")

# Start Menu shortcut (makes the app searchable and pinnable to the taskbar)
$startMenuPrograms = [Environment]::GetFolderPath("Programs")
New-Shortcut (Join-Path $startMenuPrograms "Comfy RunPod Dashboard.lnk")

Write-Host ""
Write-Host "Done. You can now pin 'Comfy RunPod Dashboard' to the taskbar from the Start Menu."

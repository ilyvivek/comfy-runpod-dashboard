param(
    [string]$LogoJpg = "Background_Images\MST Logo.jpg",
    [string]$OutIco  = "build\icon.ico"
)
# ============================================================================
# make-exe-icon.ps1 -- regenerate build/icon.ico from the user's MST Logo.jpg
#
# WHY THIS EXISTS (2026-10-27, OPEN report 07:21 "New MST Logo"):
#   The app's window + tray icons already use Background_Images\MST Logo.jpg at
#   runtime (mstLogoIcon in main.js). But the EXE file icon that File Explorer
#   and the Windows taskbar show comes from build/icon.ico, which electron-
#   builder embeds at build time (package.json -> build.win.icon). That file
#   carried the OLD logo, so Explorer + the pinned taskbar icon never updated.
#   This script regenerates a proper multi-size .ico from the user's logo so a
#   rebuild carries it everywhere Windows shows an exe icon.
#
# FORMAT: the ICO container is written by hand (ICONDIR + one ICONDIRENTRY per
#   size + the PNG bytes). PNG-compressed icon entries are valid since Windows
#   Vista and are what modern icon tools and electron-builder accept.
# ============================================================================

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing

$root = Split-Path -Parent $PSScriptRoot
$logoPath = Join-Path $root $LogoJpg
$outPath  = Join-Path $root $OutIco

if (-not (Test-Path -LiteralPath $logoPath)) {
    Write-Error "Logo not found: $logoPath"
    exit 1
}

$src = [System.Drawing.Image]::FromFile($logoPath)
try {
    # The standard Windows icon size ladder; 256 is the Explorer/taskbar
    # maximum (stored as 0 in the entry byte).
    $sizes = @(16, 20, 24, 32, 40, 48, 64, 128, 256)

    # --- Render each size to a PNG in memory --------------------------------
    $pngs = @()
    foreach ($s in $sizes) {
        $bmp = New-Object System.Drawing.Bitmap($s, $s, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
        $g = [System.Drawing.Graphics]::FromImage($bmp)
        $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
        $g.SmoothingMode     = [System.Drawing.Drawing2D.SmoothingMode]::HighQuality
        $g.PixelOffsetMode   = [System.Drawing.Drawing2D.PixelOffsetMode]::HighQuality
        $g.Clear([System.Drawing.Color]::Transparent)
        $g.DrawImage($src, (New-Object System.Drawing.Rectangle(0, 0, $s, $s)))
        $g.Dispose()
        $ms = New-Object System.IO.MemoryStream
        $bmp.Save($ms, [System.Drawing.Imaging.ImageFormat]::Png)
        $pngs += , $ms.ToArray()
        $bmp.Dispose()
        $ms.Dispose()
    }

    # --- Assemble the ICO container -----------------------------------------
    $ico = New-Object System.IO.MemoryStream
    $w   = New-Object System.IO.BinaryWriter($ico)
    $w.Write([uint16]0)          # reserved
    $w.Write([uint16]1)          # type: icon
    $w.Write([uint16]$pngs.Count) # image count

    $offset = 6 + (16 * $pngs.Count)
    for ($i = 0; $i -lt $pngs.Count; $i++) {
        $size = $sizes[$i]
        $w.Write([byte]($(if ($size -ge 256) { 0 } else { $size })))  # width (0 = 256)
        $w.Write([byte]($(if ($size -ge 256) { 0 } else { $size })))  # height
        $w.Write([byte]0)          # palette count
        $w.Write([byte]0)          # reserved
        $w.Write([uint16]1)        # color planes
        $w.Write([uint16]32)       # bits per pixel
        $w.Write([uint32]$pngs[$i].Length)
        $w.Write([uint32]$offset)
        $offset += $pngs[$i].Length
    }
    for ($i = 0; $i -lt $pngs.Count; $i++) {
        $w.Write($pngs[$i])
    }
    $w.Flush()

    $dir = Split-Path -Parent $outPath
    if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir | Out-Null }
    [System.IO.File]::WriteAllBytes($outPath, $ico.ToArray())
    Write-Output ("Wrote {0} ({1} bytes, {2} sizes: {3})" -f $outPath, $ico.Length, $pngs.Count, ($sizes -join ', '))
    $w.Dispose()
    $ico.Dispose()
}
finally {
    $src.Dispose()
}
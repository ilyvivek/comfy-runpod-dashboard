# Read-before-touch helper for the Tier 1.5 gate (01-mst-behavior.md §1).
#
# Prints the read-before-touching material for the given feature keywords:
#   1. matching rows from the two trigger tables (02-mst-architecture.md §0.9
#      and 03-mst-contracts.md §0.9), and
#   2. matching note/lesson headings (file:line) from the three off-file notes
#      files (02-mst-architecture-lessons.md, 03-mst-contracts-notes.md,
#      01-mst-behavior-lessons.md).
#
# The AI MUST read every matched entry FULLY before touching the feature, and
# MUST name the reads in the tier transparency. If this helper returns "no
# matches", that itself is a finding to state in the chat — the trigger table
# may be stale (fix it in the same commit).
#
# Usage (from the project root):
#   powershell -ExecutionPolicy Bypass -File scripts/read-before-touch.ps1 <keyword> [<keyword>...]

$ErrorActionPreference = 'Stop'
$root = (Get-Location).Path

if ($args.Count -eq 0) {
  Write-Output 'Usage: powershell -ExecutionPolicy Bypass -File scripts/read-before-touch.ps1 <keyword> [<keyword>...]'
  exit 1
}

$triggerTables = @(
  @{ file = '.roo/rules/02-mst-architecture.md'; label = 'architecture trigger table' },
  @{ file = '.roo/rules/03-mst-contracts.md'; label = 'contracts trigger table' }
)
$notesFiles = @(
  '.roo/rules/02-mst-architecture-lessons.md',
  '.roo/rules/03-mst-contracts-notes.md',
  '.roo/rules/01-mst-behavior-lessons.md'
)

function Get-LinesWithNumbers($path) {
  $out = @()
  $n = 0
  if (-not (Test-Path -LiteralPath $path)) { return $out }
  foreach ($line in (Get-Content -LiteralPath $path)) {
    $n++
    $out += @{ num = $n; text = $line }
  }
  return $out
}

foreach ($kw in $args) {
  Write-Output ('==== keyword: ' + $kw + ' ====')

  # 1) trigger tables: any row containing the keyword
  $anyTrigger = $false
  foreach ($t in $triggerTables) {
    $path = Join-Path $root $t.file
    if (-not (Test-Path -LiteralPath $path)) { continue }
    $inTable = $false
    foreach ($row in (Get-LinesWithNumbers $path)) {
      $line = $row.text
      if ($line -match '^\s*\|.*\|\s*$') {
        if ($line -match '\| You are about to change') { $inTable = $true; continue }
        if ($inTable -and ($line.ToLower().Contains($kw.ToLower()))) {
          Write-Output ('  TRIGGER (' + $t.label + ') ' + $t.file + ':' + $row.num + ': ' + $line.Trim().Substring(0, [Math]::Min(180, $line.Trim().Length)))
          $anyTrigger = $true
        }
      }
    }
  }
  if (-not $anyTrigger) {
    Write-Output '  (no trigger-table row matched)'
  }

  # 2) notes files: headings (### / #### / > **) containing the keyword
  $anyNote = $false
  foreach ($f in $notesFiles) {
    $path = Join-Path $root $f
    if (-not (Test-Path -LiteralPath $path)) { continue }
    foreach ($row in (Get-LinesWithNumbers $path)) {
      $line = $row.text
      if ($line -match '^\s*(#{2,4}|> \*\*)' -and $line.ToLower().Contains($kw.ToLower())) {
        Write-Output ('  NOTE ' + $f + ':' + $row.num + ': ' + $line.Trim().Substring(0, [Math]::Min(180, $line.Trim().Length)))
        $anyNote = $true
      }
    }
  }
  if (-not $anyNote) {
    Write-Output '  (no note heading matched — grep the notes files for the keyword)'
  }
  Write-Output ''
}
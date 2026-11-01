# Cheapest-model lookup for the ON-REQUEST cost check (section 3 of
# .kilo/rules/01-model-routing.md — run ONLY when the user explicitly asks).
#
# WHAT IT DOES (2026-10-24 — "crunch the actual numbers, per model")
# It prices ONE SIMULATED CONVERSATION for every OpenRouter endpoint of every
# model in the user's list (§1, paid tiers A–C; the free Kilo Gateway Tier D is
# a deliberate $0 choice and is NOT a comparison candidate) and ranks them.
#
# THE PRICE FOR EACH MODEL USES THAT MODEL'S OWN DATA (2026-10-24, user request):
# a model with real conversations in the ledger is priced with its OWN average
# tokens/conversation, NOT the global average — so between-model differences do
# not contaminate the estimate, and a model that burns fewer tokens/steps wins
# even at a higher $/1M (the user's whole point).
#
# OPTIONAL SHRINKAGE (off by default, `--prior K`): a model's own average is only
# robust with enough conversations, so --prior K blends it toward the global mix
# by weight n/(n+K): effective = (n * observed + K * global) / (n + K). Default
# K = 0 = the model's raw mean. A model with no history uses its VENDOR
# SIBLINGS' mix, then the global mix (or the seed when the ledger is empty) —
# and the output SAYS which mix was used for every model. SAME-SIZE pricing
# needs no history, so a never-used model is still ranked fairly on the rate
# basis; its SAME-WORK number is only a PLACEHOLDER. The per-model coverage is
# printed so you can see which models actually have data.
#
# THE BLIND SPOT SHRINKAGE DOES NOT FIX: the TASK-MIX confound. If a model has
# only been used for one kind of work, its average reflects the TASKS, not the
# model's efficiency. Compare like-for-like (the ledger carries taskType).
#
# COST MODEL (VALIDATED 2026-10-24 against a real conversation):
#   cost = input*$prompt + cacheRead*$cache_read + cacheWrite*$cache_write
#          + (output + reasoning)*$completion
# REASONING IS BILLED AT THE COMPLETION RATE. This reproduced the user's actual
# $0.101408 to 6 decimals (DeepSeek V4.1 Flash, Baidu/fp8, 38021 out + 73789
# reason). Never price a conversation without adding `reasoning` to `output`.
#
# Usage (from the project root):
#   powershell -ExecutionPolicy Bypass -File .kilo/tools/cheapest-model.ps1
#   powershell -ExecutionPolicy Bypass -File .kilo/tools/cheapest-model.ps1 --models "a/b,a/c"
#
# Requires OPENROUTER_API_KEY in the environment.
#
# NOTE: OpenRouter returns pricing as STRINGS, so every number is cast with
# [double] BEFORE any arithmetic (otherwise PowerShell does STRING REPETITION).

$ErrorActionPreference = 'Stop'
$key = $env:OPENROUTER_API_KEY
if (-not $key) {
  Write-Output 'ERROR: OPENROUTER_API_KEY is not set in the environment.'
  exit 1
}

# --- the ledger: real per-conversation cost data ---
$ledger = Join-Path (Get-Location) 'scripts\token-usage.jsonl'
$seedIn = 898000
$seedCache = 10800000
$seedCw = 0
$seedCompletion = 19700
$rows = @()
if (Test-Path $ledger) {
  foreach ($line in Get-Content -Path $ledger) {
    if ($line.Trim() -eq '') { continue }
    try { $rows += ($line | ConvertFrom-Json) } catch { Write-Output ('  WARNING: unreadable ledger line, skipping: ' + $line) }
  }
}
# REAL-WORK rows only for the model/global averages. BENCHMARK rows (written by
# scripts/model-probe.js) are kept SEPARATE and used only as a per-model
# cold-start proxy when a model has no real work yet (2026-10-24).
$realRows = @($rows | Where-Object { $_.taskType -ne 'benchmark' })
$probeRows = @($rows | Where-Object { $_.taskType -eq 'benchmark' })

# Global mix (all conversations), seed fallback.
$avgIn = $seedIn; $avgCache = $seedCache; $avgCw = $seedCw; $avgCompletion = $seedCompletion
$globalSource = 'SEED (no ledger yet)'
if ($realRows.Count -gt 0) {
  $inS = 0.0; $cacheS = 0.0; $cwS = 0.0; $compS = 0.0
  foreach ($r in $realRows) {
    $inS += [double]$r.input
    $cacheS += [double]$r.cache
    if ($r.cacheWrite) { $cwS += [double]$r.cacheWrite }
    $compS += [double]$r.output
    if ($r.reasoning) { $compS += [double]$r.reasoning }
  }
  $avgIn = $inS / $realRows.Count; $avgCache = $cacheS / $realRows.Count; $avgCw = $cwS / $realRows.Count; $avgCompletion = $compS / $realRows.Count
  $globalSource = ('LEDGER (' + $realRows.Count + ' real conversation(s))')
}

# Per-model observed stats, keyed by BOTH the model id and the display name.
# Each row is added ONCE per UNIQUE key (a row whose modelId equals its model
# name must not be double-counted).
$modelStats = @{}
foreach ($r in $realRows) {
  $comp = [double]$r.output
  if ($r.reasoning) { $comp += [double]$r.reasoning }
  $cw = 0.0
  if ($r.cacheWrite) { $cw = [double]$r.cacheWrite }
  $keys = @()
  foreach ($k in @($r.modelId, $r.model)) {
    if (-not $k) { continue }
    $kl = ([string]$k).ToLower()
    if ($keys -notcontains $kl) { $keys += $kl }
  }
  foreach ($key2 in $keys) {
    if (-not $modelStats.ContainsKey($key2)) { $modelStats[$key2] = @{ n = 0; in = 0.0; cache = 0.0; cw = 0.0; comp = 0.0; cost = 0.0; steps = 0.0; priced = 0 } }
    $s = $modelStats[$key2]
    $s.n = $s.n + 1
    $s.in = $s.in + [double]$r.input
    $s.cache = $s.cache + [double]$r.cache
    $s.cw = $s.cw + $cw
    $s.comp = $s.comp + $comp
    if ($r.costUsd) { $s.cost = $s.cost + [double]$r.costUsd; $s.priced = $s.priced + 1 }
    if ($r.steps) { $s.steps = $s.steps + [double]$r.steps }
  }
}

# 2026-10-24: shrinkage is OPTIONAL and OFF by default. Pricing is linear in
# tokens, so a model's OWN average is the right currency (the user's point) —
# but a MEAN is not robust to outliers, so `--prior K` blends a model toward the
# global mix at n/(n+K) weight. Default K=0 = the model's raw average.
# VENDOR (family) stats: the COLD-START fallback for a model with NO history —
# a never-used model is assumed to consume tokens like its SIBLINGS (same
# vendor prefix) before falling back to the all-models global mix. SAME-SIZE
# pricing needs no history at all, so a never-used model is still ranked fairly
# on the rate basis (2026-10-24).
$vendorStats = @{}
foreach ($r in $realRows) {
  $vid = [string]$r.modelId
  if (-not $vid) { continue }
  $vendor = ($vid -split '/')[0].ToLower()
  if (-not $vendor) { continue }
  if (-not $vendorStats.ContainsKey($vendor)) { $vendorStats[$vendor] = @{ n = 0; in = 0.0; cache = 0.0; cw = 0.0; comp = 0.0 } }
  $v = $vendorStats[$vendor]
  $vcomp = [double]$r.output
  if ($r.reasoning) { $vcomp += [double]$r.reasoning }
  $v.n = $v.n + 1
  $v.in = $v.in + [double]$r.input
  $v.cache = $v.cache + [double]$r.cache
  if ($r.cacheWrite) { $v.cw = $v.cw + [double]$r.cacheWrite }
  $v.comp = $v.comp + $vcomp
}

# PROBE stats: model-probe.js benchmark measurements, kept separate from real
# work. Used as a per-model cold-start proxy (better than vendor/global).
$probeStats = @{}
foreach ($r in $probeRows) {
  $pcomp = [double]$r.output
  if ($r.reasoning) { $pcomp += [double]$r.reasoning }
  $pkeys = @()
  foreach ($k in @($r.modelId, $r.model)) {
    if (-not $k) { continue }
    $kl = ([string]$k).ToLower()
    if ($pkeys -notcontains $kl) { $pkeys += $kl }
  }
  foreach ($key2 in $pkeys) {
    if (-not $probeStats.ContainsKey($key2)) { $probeStats[$key2] = @{ n = 0; in = 0.0; cache = 0.0; cw = 0.0; comp = 0.0 } }
    $p = $probeStats[$key2]
    $p.n = $p.n + 1
    $p.in = $p.in + [double]$r.input
    $p.cache = $p.cache + [double]$r.cache
    if ($r.cacheWrite) { $p.cw = $p.cw + [double]$r.cacheWrite }
    $p.comp = $p.comp + $pcomp
  }
}

$PRIOR_K = 0
for ($i = 0; $i -lt $args.Count; $i++) { if ($args[$i] -eq '--prior' -and ($i + 1) -lt $args.Count) { $PRIOR_K = [double]$args[$i + 1] } }
function Get-ModelObserved($modelId) {
  $cands = @($modelId.ToLower(), (($modelId -split '/')[-1]).ToLower())
  foreach ($id in $cands) { if ($modelStats.ContainsKey($id) -and $modelStats[$id].n -gt 0) { return $modelStats[$id] } }
  return $null
}
function Get-EffectiveMix($modelId) {
  $obs = Get-ModelObserved $modelId
  if (-not $obs) {
    # COLD START: no real history for this model -> its VENDOR siblings, then
    # the all-models global mix. These are PLACEHOLDERS, not estimates; only the
    # SAME-SIZE basis is meaningful for such a model. The PROBE's measured
    # numbers are a SEPARATE small-task comparison and are NOT used here: a
    # ~5k-token probe mix cannot stand in for a full conversation's appetite
    # (seen 2026-10-24: it produced a $0.0002 "conversation", off by ~400x).
    $vendor = ($modelId -split '/')[0].ToLower()
    if ($vendor -and $vendorStats.ContainsKey($vendor) -and $vendorStats[$vendor].n -gt 0) {
      $v = $vendorStats[$vendor]
      return @{ in = $v.in / $v.n; cache = $v.cache / $v.n; cw = $v.cw / $v.n; comp = $v.comp / $v.n; source = 'FAMILY ' + $vendor + ' (n=' + $v.n + ', NO history for this model)'; n = 0; weight = 0.0; obsAvgCost = $null; hasObs = $false }
    }
    return @{ in = $avgIn; cache = $avgCache; cw = $avgCw; comp = $avgCompletion; source = 'GLOBAL ' + $globalSource; n = 0; weight = 0.0; obsAvgCost = $null; hasObs = $false }
  }
  $w = $obs.n / ($obs.n + $PRIOR_K)
  $mixIn = ($w * ($obs.in / $obs.n)) + ((1 - $w) * $avgIn)
  $mixCache = ($w * ($obs.cache / $obs.n)) + ((1 - $w) * $avgCache)
  $mixCw = ($w * ($obs.cw / $obs.n)) + ((1 - $w) * $avgCw)
  $mixComp = ($w * ($obs.comp / $obs.n)) + ((1 - $w) * $avgCompletion)
  $src = 'OBSERVED n=' + $obs.n + ' (own ' + [math]::Round($w * 100) + '%)'
  $obsAvgCost = if ($obs.priced -gt 0) { $obs.cost / $obs.priced } else { $null }
  return @{ in = $mixIn; cache = $mixCache; cw = $mixCw; comp = $mixComp; source = $src; n = $obs.n; weight = $w; obsAvgCost = $obsAvgCost; hasObs = $true }
}

Write-Output ('Global token mix [' + $globalSource + ']: in=' + [math]::Round($avgIn, 0) + ' cache=' + [math]::Round($avgCache, 0) + ' cacheW=' + [math]::Round($avgCw, 0) + ' completion=' + [math]::Round($avgCompletion, 0) + ' (incl. reasoning)')
if ($PRIOR_K -gt 0) {
  Write-Output ('Shrinkage prior K=' + $PRIOR_K + ': each model is blended toward the global mix at n/(n+K) weight (insurance against a single outlier; --prior 0 disables it).')
} else {
  Write-Output 'Per-model averaging: each model is priced with its OWN observed average tokens (raw mean; add --prior K>0 to shrink toward the global mix).'
}
Write-Output ''

# --- optional outside-list search: --models "a/b,a/c" -----------------------
$searchModels = @()
for ($i = 0; $i -lt $args.Count; $i++) {
  if ($args[$i] -eq '--models' -and ($i + 1) -lt $args.Count) {
    $searchModels = ($args[$i + 1] -split ',') | ForEach-Object { $_.Trim() } | Where-Object { $_ -ne '' }
  }
}
$usingList = $searchModels.Count -eq 0
if ($usingList) {
  $models = @(
    'deepseek/deepseek-v4-flash-0731',
    'deepseek/deepseek-v4.1-flash',
    'z-ai/glm-5.3-flash'
  )
  Write-Output 'Search universe: the section-1 list (tiers A-C)'
} else {
  $models = $searchModels
  Write-Output ('Search universe: OUTSIDE-LIST (user-requested): ' + ($models -join ', '))
}
Write-Output ''

# --- price every endpoint with the model's OWN (shrunk) mix, else global ---
$allEndpoints = @()
$modelLines = @()
foreach ($m in $models) {
  $mix = Get-EffectiveMix $m
  $mixIn = $mix.in; $mixCache = $mix.cache; $mixCw = $mix.cw; $mixComp = $mix.comp; $mixSource = $mix.source; $obsAvgCost = $mix.obsAvgCost
  try {
    $r = Invoke-RestMethod -Uri ('https://openrouter.ai/api/v1/models/' + $m + '/endpoints') -Headers @{ Authorization = 'Bearer ' + $key } -TimeoutSec 60
  } catch {
    Write-Output ('  ERROR fetching ' + $m + ': ' + $_.Exception.Message)
    continue
  }
  foreach ($e in $r.data.endpoints) {
    $cwPrice = 0.0
    if ($e.pricing.input_cache_write) { $cwPrice = [double]$e.pricing.input_cache_write }
    $pi = [double]$e.pricing.prompt; $pc = [double]$e.pricing.input_cache_read; $po = [double]$e.pricing.completion
    # WORK basis: the model's OWN observed mix (what it has ACTUALLY cost you).
    $costPerConv = ($mixIn * $pi) + ($mixCache * $pc) + ($mixCw * $cwPrice) + ($mixComp * $po)
    # RATE basis: ONE shared (global) token profile for EVERY model — the
    # same-size, apples-to-apples comparison for an identical amount of text.
    $costRate = ($avgIn * $pi) + ($avgCache * $pc) + ($avgCw * $cwPrice) + ($avgCompletion * $po)
    $allEndpoints += @{ model = $m; name = $e.name; quant = $e.quantization; inPrice = $pi; cachePrice = $pc; outPrice = $po; cost = $costPerConv; costRate = $costRate; mixSource = $mixSource; obsAvgCost = $obsAvgCost; hasObs = $mix.hasObs }
  }
  $modelLines += ('  ' + $m + '  mix=' + $mixSource + '  in=' + [math]::Round($mixIn, 0) + ' cache=' + [math]::Round($mixCache, 0) + ' completion=' + [math]::Round($mixComp, 0) + $(if ($obsAvgCost -ne $null) { '  OBSERVED avg cost/conv=$' + [math]::Round($obsAvgCost, 6) } else { '' }))
}

if ($allEndpoints.Count -eq 0) {
  Write-Output 'ERROR: no endpoints could be fetched.'
  exit 1
}
Write-Output 'Mixes used per model:'
$modelLines | ForEach-Object { Write-Output $_ }
Write-Output ''
Write-Output 'Coverage of the searched models (does the ledger have history for each?):'
foreach ($m in $models) {
  $o = Get-ModelObserved $m
  if ($o) { Write-Output ('  ' + $m + '  HAS HISTORY (n=' + $o.n + ')') }
  else { Write-Output ('  ' + $m + '  NO HISTORY -> family/global placeholder; only the SAME-SIZE basis is meaningful for it') }
}
Write-Output ''

$ranked = $allEndpoints | Sort-Object { [double]$_.cost }
$rankedRate = $allEndpoints | Sort-Object { [double]$_.costRate }

Write-Output '== BASIS 1: SAME-SIZE (one shared token profile for every model) =='
Write-Output '   The apples-to-apples RATE comparison: what each model costs for an IDENTICAL amount of text.'
$wr = $rankedRate[0]
Write-Output ('   winner: ' + $wr.model + ' -> ' + $wr.name + ' [' + $wr.quant + ']  ~$' + [math]::Round($wr.costRate, 6) + '/conv at the shared size')
Write-Output ''

Write-Output '== BASIS 2: SAME-WORK (each model priced at ITS OWN observed size) =='
Write-Output '   What each model has ACTUALLY cost per conversation — fair only when the models did comparable tasks.'
Write-Output '   A model with NO ledger history cannot have a same-work number: its mix is BORROWED (family/global), so only a model WITH history can win here.'
$observed = @($ranked | Where-Object { $_.hasObs })
if ($observed.Count -gt 0) {
  $w = $observed[0]
  Write-Output ('   winner (models WITH real history only): ' + $w.model + ' -> ' + $w.name + ' [' + $w.quant + ']  ~$' + [math]::Round($w.cost, 6) + '/conversation')
} else {
  Write-Output '   NO winner: no searched model has real ledger history yet. SAME-WORK is meaningless until a model has been used — use the SAME-SIZE (rate) basis.'
}
Write-Output ''

# The PROBE's OWN measured comparison (scripts/model-probe.js) — a separate,
# small fixed task. Reported on its own; never mixed into the SAME-WORK mix.
if ($probeRows.Count -gt 0) {
  $bestProbe = $probeRows | Where-Object { $_.costUsd } | Sort-Object { [double]$_.costUsd } | Select-Object -First 1
  if ($bestProbe) {
    Write-Output ('== BASIS 3: MEASURED (probe) — cheapest for the fixed benchmark task: ' + $bestProbe.model + ' [' + $bestProbe.provider + ']  ~$' + [math]::Round([double]$bestProbe.costUsd, 6) + ' ==')
    Write-Output '   A small identical task measured through OpenRouter; not a forecast of a full conversation.'
    Write-Output ''
  }
}
if ($observed.Count -gt 0) {
  Write-Output '== SAME-WORK — models WITH real history (the ONLY comparable rows on this basis) =='
  $show = [Math]::Min(8, $observed.Count)
  for ($i = 0; $i -lt $show; $i++) {
    $s = $observed[$i]
    $in1m = [math]::Round($s.inPrice * 1e6, 5); $cc1m = [math]::Round($s.cachePrice * 1e6, 5); $out1m = [math]::Round($s.outPrice * 1e6, 5)
    Write-Output ('  ' + ($i + 1) + '. ' + $s.model + ' -> ' + $s.name + ' [' + $s.quant + '] in=$' + $in1m + '/1M cache=$' + $cc1m + '/1M out=$' + $out1m + '/1M  ~$' + [math]::Round($s.cost, 6) + '/conv  [' + $s.mixSource + ']')
  }
} else {
  Write-Output '== SAME-WORK — no searched model has real history, so NOTHING is comparable on this basis =='
}
$projected = @($ranked | Where-Object { -not $_.hasObs })
if ($projected.Count -gt 0) {
  Write-Output ''
  Write-Output '== PROJECTIONS — NOT COMPARABLE (never-used models) =='
  Write-Output '   These use tokens BORROWED from sibling/other models. Because a model has its OWN reasoning and step count,'
  Write-Output '   borrowed tokens CANNOT estimate it — only its RATE card is real. Run the probe to measure a real number.'
  $showP = [Math]::Min(6, $projected.Count)
  for ($i = 0; $i -lt $showP; $i++) {
    $s = $projected[$i]
    $in1m = [math]::Round($s.inPrice * 1e6, 5); $cc1m = [math]::Round($s.cachePrice * 1e6, 5); $out1m = [math]::Round($s.outPrice * 1e6, 5)
    Write-Output ('  ' + ($i + 1) + '. ' + $s.model + ' -> ' + $s.name + ' [' + $s.quant + '] in=$' + $in1m + '/1M cache=$' + $cc1m + '/1M out=$' + $out1m + '/1M  (rate only)  [' + $s.mixSource + ']')
  }
}
Write-Output ''
Write-Output '== SAME-SIZE basis (a FIXED shared token profile applied to every model — a pure RATE comparison) =='
$showR = [Math]::Min(8, $rankedRate.Count)
for ($i = 0; $i -lt $showR; $i++) {
  $s = $rankedRate[$i]
  $in1m = [math]::Round($s.inPrice * 1e6, 5); $cc1m = [math]::Round($s.cachePrice * 1e6, 5); $out1m = [math]::Round($s.outPrice * 1e6, 5)
  Write-Output ('  ' + ($i + 1) + '. ' + $s.model + ' -> ' + $s.name + ' [' + $s.quant + '] in=$' + $in1m + '/1M cache=$' + $cc1m + '/1M out=$' + $out1m + '/1M  ~$' + [math]::Round($s.costRate, 6) + '/conv at the shared size')
}
Write-Output ''
# === THE RECOMMENDATION (the decision hierarchy, so every session answers the same) ===
Write-Output '== RECOMMENDATION (the decision hierarchy) =='
$rateWinner = $rankedRate[0]
$probeBest = $null
if ($probeRows.Count -gt 0) {
  $probeBest = $probeRows | Where-Object { $_.costUsd } | Sort-Object { [double]$_.costUsd } | Select-Object -First 1
}
if ($probeBest) {
  Write-Output ('  MEASURED winner (real, live, covers UNUSED models): ' + $probeBest.model + ' [' + $probeBest.provider + ']  $' + [math]::Round([double]$probeBest.costUsd, 6))
} else {
  Write-Output '  MEASURED winner: none — the probe did not run (or found nothing). Run `node scripts/model-probe.js` FIRST.'
}
Write-Output ('  RATE winner (your token profile x LIVE prices): ' + $rateWinner.model + ' -> ' + $rateWinner.name + ' [' + $rateWinner.quant + ']  ~$' + [math]::Round($rateWinner.costRate, 6) + '/conv at the shared size')
if ($observed.Count -gt 0) { Write-Output ('  REAL-HISTORY winner (only models actually used): ' + $observed[0].model + ' -> ' + $observed[0].name + '  ~$' + [math]::Round($observed[0].cost, 6) + '/conv') }

# DECISION HIERARCHY:
# 1. RATE + REAL-HISTORY CONSENSUS
# 2. RATE + REAL-HISTORY SPLIT, MEASURED AGREES WITH ONE
# 3. ALL THREE AGREE
# 4. ALL THREE SPLIT -> ask user
# 5. MEASURED-ONLY (never-used model with no RATE/REAL-HISTORY data)
# 6. PROBE FAILED -> RATE winner

$recModel = $null; $recProvider = $null; $recReason = ''

if ($observed.Count -gt 0 -and $rateWinner.model -eq $observed[0].model -and $rateWinner.name -eq $observed[0].name) {
  # Rule 1: RATE + REAL-HISTORY consensus
  $recModel = $rateWinner.model
  $recProvider = $rateWinner.name + '/' + $rateWinner.quant
  $recReason = 'RATE + REAL-HISTORY consensus (models with real history agree on model+endpoint)'
}
elseif ($observed.Count -gt 0 -and $rateWinner.model -ne $observed[0].model -and $probeBest -and ($probeBest.model -eq $rateWinner.model -or $probeBest.model -eq $observed[0].model)) {
  # Rule 2: RATE + REAL-HISTORY split, MEASURED agrees with one
  if ($probeBest.model -eq $rateWinner.model) {
    $recModel = $rateWinner.model; $recProvider = $rateWinner.name + '/' + $rateWinner.quant
    $recReason = 'RATE + MEASURED consensus (REAL-HISTORY differs; measured agrees with RATE)'
  } else {
    $recModel = $observed[0].model; $recProvider = $observed[0].name + '/' + $observed[0].quant
    $recReason = 'REAL-HISTORY + MEASURED consensus (RATE differs; measured agrees with REAL-HISTORY)'
  }
}
elseif ($probeBest -and $probeBest.model -eq $rateWinner.model -and $observed.Count -gt 0 -and $probeBest.model -eq $observed[0].model) {
  # Rule 3: All three agree
  $recModel = $probeBest.model; $recProvider = $probeBest.provider
  $recReason = 'ALL THREE AGREE (MEASURED, RATE, REAL-HISTORY)'
}
elseif ($observed.Count -gt 0 -and $rateWinner.model -ne $observed[0].model -and ($null -eq $probeBest -or ($probeBest.model -ne $rateWinner.model -and $probeBest.model -ne $observed[0].model))) {
  # Rule 4: All three split
  $recModel = $null; $recProvider = $null
  $recReason = 'ALL THREE SPLIT — report all winners and ask user'
}
elseif ($null -ne $probeBest -and $observed.Count -eq 0) {
  # Rule 5: MEASURED-only for never-used model (no REAL-HISTORY data for any model)
  # Check if the MEASURED winner has no history
  $measuredHasHistory = $false
  foreach ($o in $observed) { if ($o.model -eq $probeBest.model) { $measuredHasHistory = $true; break } }
  if (-not $measuredHasHistory) {
    $recModel = $probeBest.model; $recProvider = $probeBest.provider
    $recReason = 'MEASURED-only (never-used model; real measurement beats modelled rate) — confirm with one real conversation'
  }
}
if ($null -eq $recModel) {
  # Rule 6: Fallback to RATE winner
  $recModel = $rateWinner.model
  $recProvider = $rateWinner.name + '/' + $rateWinner.quant
  if ($recReason -eq '') { $recReason = 'PROBE FAILED or no consensus — fallback to RATE winner' }
}

if ($recModel) {
  Write-Output ('  => PICK: ' + $recModel + ' [' + $recProvider + ']  (' + $recReason + ')')
} else {
  Write-Output '  => SPLIT: ALL THREE DIFFER — MEASURED=' + $probeBest.model + ' [' + $probeBest.provider + '], RATE=' + $rateWinner.model + ' [' + $rateWinner.quant + '], REAL-HISTORY=' + $observed[0].model + ' [' + $observed[0].quant + ']. Ask user.'
}
Write-Output ''

if ($usingList) {
  Write-Output 'The free Kilo Gateway (tier D) is a deliberate $0 choice and is not part of this comparison.'
  Write-Output 'If the two bases disagree: the SAME-WORK winner needs fewer tokens/steps for your tasks; the SAME-SIZE winner is simply cheaper per unit of text.'
  Write-Output 'A model with little history is low-sample — treat its SAME-WORK number with caution.'
}
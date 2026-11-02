#!/usr/bin/env node
// MODEL PROBE — a REAL, MEASURED apples-to-apples comparison (2026-10-24).
//
// WHY THIS EXISTS
// A price comparison can be ranked from the rate card alone (the SAME-SIZE
// basis in .kilo/tools/cheapest-model.ps1), but a rate card does not say how
// many tokens a model actually WRITES for a task. This probe removes the guess:
// it sends ONE FIXED, IDENTICAL request to every candidate model/endpoint and
// reads the REAL cost out of OpenRouter's own `usage` object, then writes a
// ledger entry (taskType "benchmark") and prints the measured ranking.
//
// AUTONOMY: no manual step. The AI runs it; the user only asks "find me the
// cheapest model". It is bounded (one call per model by default) and cheap.
//
// WHAT IT MEASURES (and what it does not)
//  * It measures the cost of ONE standard task (a fixed instruction over a
//    fixed block of text), so every model faces the SAME input — apples to
//    apples by construction.
//  * It does NOT replay a full multi-turn agent conversation, so treat it as a
//    fixed-task benchmark, not a forecast of a whole session. The SAME-SIZE
//    basis plus the ledger's real conversations cover the long-run view.
//
// USAGE (from the project root; needs OPENROUTER_API_KEY)
//   node scripts/model-probe.js                 # the section-1 list
//   node scripts/model-probe.js --dry           # plan + rough cost, no calls
//   node scripts/model-probe.js --models "a/b,a/c"
//   node scripts/model-probe.js --size 6000     # words of fixed filler (~tokens)
//   node scripts/model-probe.js --cache         # 2 calls: warm cache, measure it
//   node scripts/model-probe.js --no-record     # print only, do NOT touch the ledger
'use strict';

const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');

const ROOT = path.resolve(__dirname, '..');
const KEY = process.env.OPENROUTER_API_KEY;
const LIST = ['deepseek/deepseek-v4-flash-0731', 'deepseek/deepseek-v4.1-flash', 'z-ai/glm-5.3-flash'];

const args = process.argv.slice(2);
const has = (n) => args.includes(n);
const flag = (n) => { const i = args.indexOf(n); return i >= 0 && args.length > i + 1 ? args[i + 1] : null; };
const numFlag = (n, d) => { const v = flag(n); return v == null ? d : Number(v); };

const DRY = has('--dry');
const RECORD = !has('--no-record');
// CACHE-AWARE BY DEFAULT (2026-10-24): this app's cost is DOMINATED by cache
// reads (a real conversation was 13.4M cache-read vs 1.2M input), but a single
// cold call measures cache=0 and misses it. The probe therefore sends a WARM
// call with the SAME context first, then a MEASURED call whose cached tokens
// are real. `--single` reverts to one cold call.
const SINGLE = has('--single');
const CACHE_TEST = !SINGLE;
const SIZE = numFlag('--size', 4000);
// HARD COST CAP (2026-10-24): the probe must never be expensive, or it defeats
// its own purpose. Before each model call the PROJECTED cost is checked against
// this cap (default $0.05); the run stops rather than exceed it. The actual
// spend is printed at the end.
const MAX_COST = numFlag('--max-cost', 0.05);
const modelsArg = flag('--models');
const MODELS = modelsArg ? modelsArg.split(',').map((s) => s.trim()).filter(Boolean) : LIST;

if (!KEY) { console.log('ERROR: OPENROUTER_API_KEY is not set in the environment.'); process.exit(1); }

function money(v) { return '$' + (Math.round(v * 1e6) / 1e6).toFixed(6); }
function fmt(n) { return Math.round(n).toLocaleString('en-US'); }
function num(v) { return typeof v === 'number' && isFinite(v) ? v : 0; }

// The FIXED probe input — identical for every model. A realistic instruction
// over a fixed block of text exercises the input rate; the requested output
// exercises the completion rate and the model's verbosity.
const BASE = 'The Medical School Tutor project keeps a contract registry, a behaviour rulebook, and a set of source-level guard tests. ';
function buildMessages(sizeWords) {
  let filler = '';
  while (filler.split(/\s+/).length < sizeWords) filler += BASE;
  const system = 'You are a concise study assistant. Answer in at most 60 words.';
  const user = 'Summarise the following text in 3 short bullet points, then state one risk it describes.\n\n' + filler;
  return [{ role: 'system', content: system }, { role: 'user', content: user }];
}

async function fetchCheapestEndpoint(model) {
  // Query the price check script for this model's cheapest endpoint
  // It prints the winner line; parse it for the endpoint slug.
  const { execFileSync } = require('child_process');
  const path = require('path');
  const ROOT = path.resolve(__dirname, '..');
  const out = execFileSync('powershell', ['-ExecutionPolicy', 'Bypass', '-File', '.kilo/tools/cheapest-model.ps1', '--models', model], {
    cwd: ROOT,
    encoding: 'utf8',
  });
  // The winner line is:
  //   winner: <model> -> <Provider Display Name> [<quant>]  ~$<cost>/conv ...
  // The price check prints a DISPLAY name (e.g. "OpenInference"), which is NOT
  // always the OpenRouter `tag` slug (it must be "open-inference"). Resolve the
  // authoritative slug from the endpoints API by matching provider name +
  // quantization, and only fall back to a normalized name if the API has no tag.
  const lines = out.toString().split('\n');
  for (const line of lines) {
    const win = line.match(/winner:\s*\S+\s*->\s*(.*?)\s*\[([^\]]+)\]/);
    if (win) {
      const providerName = win[1].trim();
      const quant = win[2].trim();
      try {
        const eps = await fetchEndpoints(model);
        const norm = (s) => String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, '');
        const wantName = norm(providerName);
        const wantQuant = String(quant).toLowerCase();
        const byName = eps.filter((e) => norm(e.provider_name || e.name) === wantName);
        const exact = byName.find((e) => String(e.quantization || '').toLowerCase() === wantQuant);
        const chosen = exact || byName[0];
        if (chosen && chosen.tag) return chosen.tag;
      } catch (_) { /* fall through to the name-based slug */ }
      const base = providerName.toLowerCase().replace(/[^a-z0-9]+/g, '');
      const slug = base === 'openinference' ? 'open-inference' : base;
      return slug + '/' + quant;
    }
  }
  return null;
}

async function fetchEndpoints(model) {
  // Encode the model id PER SEGMENT (a raw slash is the path separator, but
  // encoding the WHOLE id 404s — .kilo/rules/01-model-routing.md §2).
  const encoded = String(model).split('/').map(encodeURIComponent).join('/');
  const r = await fetch('https://openrouter.ai/api/v1/models/' + encoded + '/endpoints', { headers: { Authorization: 'Bearer ' + KEY } });
  if (!r.ok) throw new Error('endpoints HTTP ' + r.status);
  return ((await r.json()).data || {}).endpoints || [];
}

async function call(model, endpoint, messages, maxTokens) {
  const body = { model, messages, max_tokens: maxTokens, usage: { include: true } };
  if (endpoint) body.provider = { only: [endpoint], allow_fallbacks: false };
  const r = await fetch('https://openrouter.ai/api/v1/chat/completions', {
    method: 'POST',
    headers: { Authorization: 'Bearer ' + KEY, 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!r.ok) { const t = await r.text(); throw new Error('completions HTTP ' + r.status + ' — ' + t.slice(0, 200)); }
  return r.json();
}

function usageOf(resp) {
  const u = resp.usage || {};
  const cached = num(u.prompt_tokens_details && u.prompt_tokens_details.cached_tokens);
  const reasoning = num(u.completion_tokens_details && u.completion_tokens_details.reasoning_tokens);
  const prompt = num(u.prompt_tokens);
  return {
    input: Math.max(0, prompt - cached),
    cache: cached,
    output: Math.max(0, num(u.completion_tokens) - reasoning),
    reasoning,
    total: num(u.total_tokens),
    cost: num(u.cost),
  };
}

(async () => {
  const messages = buildMessages(SIZE);
  console.log('Probe input: ~' + SIZE + ' words of fixed filler (identical for every model).');
  console.log('Models: ' + MODELS.join(', '));
  if (DRY) console.log('DRY RUN — no requests will be sent.');
  console.log('');

  const results = [];
  let projected = 0;
  for (const m of MODELS) {
    let slug = null;
    // Use the cheapest endpoint from the price check (exhaustive rate comparison)
    try { slug = await fetchCheapestEndpoint(m); } catch (e) { console.log('  SKIP ' + m + ': ' + e.message); continue; }
    if (!slug) { console.log('  SKIP ' + m + ': could not determine cheapest endpoint from price check.'); continue; }
    // Cost cap: rough conservative estimate per model family (price check does exact pricing)
    const estCost = m.includes('deepseek-v4.1') ? 0.0005 : 0.001; // $0.0005 for v4.1, $0.001 for others
    if (projected + estCost > MAX_COST) {
      console.log('  STOP: probing the remaining model(s) would exceed the $' + MAX_COST + ' cap (projected $' + estCost.toFixed(6) + ' for ' + m + '). Probed ' + results.length + ' model(s) so far. Raise with --max-cost N.');
      break;
    }
    projected += estCost;
    if (DRY) {
      console.log('  ' + m + ' -> would probe ' + slug);
      continue;
    }
    try {
      let warmCost = 0;
      if (CACHE_TEST) { const warm = await call(m, slug, messages, 32); warmCost = num((warm.usage || {}).cost); }
      const t0 = Date.now();
      const resp = await call(m, slug, messages, 256);
      const ms = Date.now() - t0;
      const u = usageOf(resp);
      results.push({ model: m, slug, ms, warmCost, ...u });
      console.log('  ' + m + ' [' + slug + ']  in=' + fmt(u.input) + ' cache=' + fmt(u.cache) + ' out=' + fmt(u.output) + ' reason=' + fmt(u.reasoning) + '  cost=' + money(u.cost) + (warmCost ? ' (+warm ' + money(warmCost) + ')' : '') + '  (' + ms + 'ms)');
    } catch (e) {
      console.log('  FAIL ' + m + ' [' + slug + ']: ' + e.message);
    }
  }

  if (DRY) { console.log('\nDry run complete — no cost incurred.'); return; }
  if (!results.length) { console.log('\nNo probe results.'); return; }

  results.sort((a, b) => a.cost - b.cost);
  console.log('\n== MEASURED COST for the IDENTICAL task (cheapest first) ==');
  for (let i = 0; i < results.length; i++) {
    const r = results[i];
    const blended = (r.total > 0 && r.cost > 0) ? (r.cost / r.total) * 1e6 : 0;
    console.log('  ' + (i + 1) + '. ' + r.model + ' [' + r.slug + ']  ' + money(r.cost) + '   tokens=' + fmt(r.total) + '   blended=' + money(blended) + '/1M');
  }
  console.log('  WINNER (measured, identical task): ' + results[0].model + ' [' + results[0].slug + '] at ' + money(results[0].cost));
  const spent = results.reduce((a, r) => a + r.cost + (r.warmCost || 0), 0);
  console.log('  TOTAL SPENT: ' + money(spent) + ' across ' + results.length + ' model(s) (cap was $' + MAX_COST + ').');

  if (RECORD) {
    console.log('\nRecording ' + results.length + ' benchmark ledger entr(y/ies)…');
    for (const r of results) {
      try {
        const a = ['scripts/token-tracker.js', '--add', '--in', String(r.input), '--cache', String(r.cache), '--out', String(r.output), '--reasoning', String(r.reasoning), '--cost', String(r.cost), '--model', r.model, '--provider', r.slug, '--task', 'benchmark', '--outcome', 'measured', '--note', 'model probe: fixed identical task (' + SIZE + ' words), ' + r.ms + 'ms'];
        execFileSync('node', a, { cwd: ROOT, stdio: 'ignore' });
      } catch (e) { console.log('  could not record ' + r.model + ': ' + e.message); }
    }
    console.log('Done. They are stored with taskType "benchmark" — use `node scripts/token-tracker.js --report --by-task`.');
  }
})().catch((e) => { console.log('PROBE FAILED: ' + e.message); process.exit(1); });
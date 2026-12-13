#!/usr/bin/env node
// THE COST & CONVERSATION LEDGER (scripts/token-usage.jsonl)
//
// WHAT IT IS
// A long-term log of EVERY conversation's REAL cost data, not just tokens:
// which model/provider was used, how many steps/requests, the token breakdown,
// the actual price in dollars, and the task/outcome. The goal is to see which
// COMBINATION of model + settings produced the cheapest conversations.
//
// THE VALIDATED COST MODEL (2026-10-24, proven against a real conversation):
//   cost = input*$prompt + cacheRead*$cache_read + cacheWrite*$cache_write
//          + (output + reasoning)*$completion
// REASONING IS BILLED AT THE COMPLETION RATE. Confirmed to 6 decimals against
// the user's own $0.101408 (DeepSeek V4.1 Flash, Baidu/fp8, 38021 out + 73789
// reason). Never price without adding `reasoning` to `output`.
//
// PRICES CHANGE — WHY THE PREDICTION IS STILL SAFE (2026-10-25):
// The ledger stores the ACTUAL dollars paid per conversation, so its DOLLAR
// AVERAGES are a SPEND log — they blend price eras (a discounted day and a
// full-price day average together). That is correct for "what I spent" and
// WRONG as a rate. Predictions never use historic dollars: the cheapest-model
// check re-prices each model's historic TOKENS with LIVE endpoint prices, so a
// past discount cannot skew an estimate. This report shows the effective $/1M
// paid per PROVIDER so a price era is visible instead of hidden in a mean.
//
// FIELDS (all optional except date + the three token counts; the tracker keeps
// the first three keys as `input`/`cache`/`output` so the price script works)
//   date, model, modelId, provider, effort, taskType, outcome, steps, requests,
//   input, cache, cacheWrite, output, reasoning, contextTokens, cacheHitRate,
//   costUsd, rework (bool), reworkOf (date/note), note
//
// USAGE (from the project root)
//   node scripts/token-tracker.js --stats
//   node scripts/token-tracker.js --report [--by-task] [--top] [--csv]
//   node scripts/token-tracker.js --verify
//   node scripts/token-tracker.js --predict --model "DeepSeek V4.1 Flash" [--inprice 0.0537 --cacheprice 0.001074 --outprice 0.2148]
//   node scripts/token-tracker.js --add --in N --cache N --out N [--reasoning N
//        --cachewrite N --steps N --requests N --context N --cost D --model "…"
//        --modelid … --provider … --effort … --task … --outcome … --rework
//        --reworkof "…" --note "…"]
//   node scripts/token-tracker.js --add 1173780,13369600,38021 --note "…"   (legacy)
//   node scripts/token-tracker.js --clear --confirm
//
// `--add` AUTO-DETECTS the model from `.kilo/kilo.jsonc` when --model is
// omitted, and BACKS UP the ledger to scripts/ledger-backups/ on every write.
//
// --clear wipes the ledger and REFUSES without --confirm. The behaviour rules
// forbid clearing it unless the user explicitly asks.

const fs = require('fs');
const path = require('path');

const LEDGER = path.join(__dirname, 'token-usage.jsonl');
const BACKUPS = path.join(__dirname, 'ledger-backups');
const CONFIG = path.join(__dirname, '..', '.kilo', 'kilo.jsonc');
const BACKUP_KEEP = 50;

function readEntries() {
  if (!fs.existsSync(LEDGER)) return [];
  return fs
    .readFileSync(LEDGER, 'utf8')
    .split(/\r?\n/)
    .filter((l) => l.trim())
    .map((l) => { try { return JSON.parse(l); } catch { return null; } })
    .filter((e) => e && typeof e.input === 'number' && typeof e.cache === 'number' && typeof e.output === 'number');
}

function writeBackup() {
  try {
    const prev = fs.existsSync(LEDGER) ? fs.readFileSync(LEDGER, 'utf8') : '';
    fs.mkdirSync(BACKUPS, { recursive: true });
    fs.writeFileSync(path.join(BACKUPS, 'token-usage.previous.jsonl'), prev, 'utf8');
    const stamp = new Date().toISOString().replace(/[:.]/g, '-');
    fs.writeFileSync(path.join(BACKUPS, 'token-usage.' + stamp + '.jsonl'), prev, 'utf8');
    const files = fs.readdirSync(BACKUPS).filter((f) => /^token-usage\..*\.jsonl$/.test(f) && f !== 'token-usage.previous.jsonl')
      .map((f) => ({ f, t: fs.statSync(path.join(BACKUPS, f)).mtimeMs })).sort((a, b) => b.t - a.t);
    for (let i = BACKUP_KEEP; i < files.length; i++) { try { fs.unlinkSync(path.join(BACKUPS, files[i].f)); } catch (_) {} }
  } catch (e) { console.log('  WARNING: could not back up the ledger (' + e.message + ').'); }
}

function detectModel() {
  try {
    if (!fs.existsSync(CONFIG)) return null;
    let raw = fs.readFileSync(CONFIG, 'utf8');
    // .jsonc may carry // comments — strip them (no URLs contain "//" here).
    raw = raw.replace(/^\s*\/\/.*$/gm, '');
    const j = JSON.parse(raw);
    const m = j && j.model ? String(j.model) : null;
    if (!m) return null;
    const idMatch = m.match(/openrouter\/(.+)$/);
    return { model: m, modelId: idMatch ? idMatch[1] : m };
  } catch (_) { return null; }
}

function avg(arr) { return arr.length ? arr.reduce((a, b) => a + b, 0) / arr.length : 0; }
function sum(arr) { return arr.reduce((a, b) => a + b, 0); }
function fmt(n) { return Math.round(n).toLocaleString('en-US'); }
function num(v) { return typeof v === 'number' && isFinite(v) ? v : 0; }
function money(v) { return '$' + (Math.round(v * 1e6) / 1e6).toFixed(6); }
function med(arr) { if (!arr.length) return 0; const s = arr.slice().sort((a, b) => a - b); const m = Math.floor(s.length / 2); return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; }

function completionOf(e) { return num(e.output) + num(e.reasoning); }
function totalTokens(e) { return num(e.input) + num(e.cache) + num(e.cacheWrite) + num(e.output) + num(e.reasoning); }
function blendedPer1M(e) { const t = totalTokens(e); return t > 0 && typeof e.costUsd === 'number' ? (e.costUsd / t) * 1e6 : 0; }
function perStep(e) { return num(e.steps) > 0 && typeof e.costUsd === 'number' ? e.costUsd / num(e.steps) : 0; }

function printStats() {
  const entries = readEntries();
  if (!entries.length) {
    console.log('Cost ledger is empty (' + LEDGER + ').');
    console.log('The cheapest-model check will fall back to the seed mix: 898,000 input / 10,800,000 cache / 19,700 completion.');
    return;
  }
  const aIn = avg(entries.map((e) => num(e.input)));
  const aCache = avg(entries.map((e) => num(e.cache)));
  const aComp = avg(entries.map(completionOf));
  const aSteps = avg(entries.map((e) => num(e.steps)));
  const priced = entries.filter((e) => typeof e.costUsd === 'number');
  const totalCost = sum(priced.map((e) => e.costUsd));
  console.log('Cost ledger: ' + entries.length + ' conversation(s) in ' + LEDGER);
  console.log('  avg input   : ' + fmt(aIn));
  console.log('  avg cache R : ' + fmt(aCache));
  console.log('  avg completion: ' + fmt(aComp) + '  (output + reasoning; reasoning is billed as completion)');
  console.log('  avg steps   : ' + fmt(aSteps));
  if (priced.length) {
    console.log('  total cost  : ' + money(totalCost) + ' over ' + priced.length + ' priced conversation(s)');
    console.log('  avg cost/conv: ' + money(totalCost / priced.length));
    console.log('  avg blended : ' + money(avg(priced.map(blendedPer1M))) + ' per 1M total tokens');
    const withSteps = priced.filter((e) => num(e.steps) > 0);
    if (withSteps.length) console.log('  avg cost/step: ' + money(avg(withSteps.map(perStep))));
  }
  const last = entries[entries.length - 1];
  console.log('  newest: ' + last.date + ' — ' + (last.model || '(model not recorded)') + (last.note ? ' — ' + last.note : ''));
}

function groupReport(entries) {
  const byModel = new Map();
  for (const e of entries) {
    const key = e.modelId || e.model || '(model not recorded)';
    if (!byModel.has(key)) byModel.set(key, []);
    byModel.get(key).push(e);
  }
  const rows = [];
  for (const [model, list] of byModel) {
    const priced = list.filter((e) => typeof e.costUsd === 'number');
    const totalCost = sum(priced.map((e) => e.costUsd));
    const stepsList = list.map((e) => num(e.steps)).filter((n) => n > 0);
    rows.push({
      model, name: list[0].model || model, list,
      conversations: list.length, priced: priced.length,
      avgSteps: avg(stepsList),
      avgInput: avg(list.map((e) => num(e.input))),
      avgCache: avg(list.map((e) => num(e.cache))),
      avgCompletion: avg(list.map(completionOf)),
      totalCost, avgCost: priced.length ? totalCost / priced.length : 0,
      avgBlended: priced.length ? avg(priced.map(blendedPer1M)) : 0,
      avgPerStep: priced.filter((e) => num(e.steps) > 0).length ? avg(priced.filter((e) => num(e.steps) > 0).map(perStep)) : 0,
      rework: list.filter((e) => e.rework === true).length,
      providers: Array.from(new Set(list.map((e) => e.provider).filter(Boolean))),
      outcomes: Array.from(new Set(list.map((e) => e.outcome).filter(Boolean))),
      tasks: Array.from(new Set(list.map((e) => e.taskType).filter(Boolean))),
    });
  }
  return rows;
}

function printReport(opts) {
  const entries = readEntries();
  if (!entries.length) { console.log('Cost ledger is empty — nothing to report yet.'); return; }
  if (opts.csv) {
    const cols = ['date', 'model', 'modelId', 'provider', 'effort', 'taskType', 'outcome', 'steps', 'requests', 'input', 'cache', 'cacheWrite', 'output', 'reasoning', 'contextTokens', 'cacheHitRate', 'costUsd', 'rework', 'note'];
    const esc = (v) => { const s = v == null ? '' : String(v); return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s; };
    console.log(cols.join(','));
    for (const e of entries) console.log(cols.map((c) => esc(e[c])).join(','));
    return;
  }
  // The model table covers REAL work; benchmark rows (the probe) are a separate
  // small-task measurement and only appear under --by-task.
  const tableEntries = opts.byTask ? entries : entries.filter((e) => e.taskType !== 'benchmark');
  const hidden = entries.length - tableEntries.length;
  if (!opts.byTask && hidden > 0) console.log('(' + hidden + ' benchmark row(s) hidden from the table — use --by-task to see every task type.)');
  let rows = groupReport(tableEntries);
  rows.sort((a, b) => (opts.top ? (b.totalCost - a.totalCost) : ((a.avgCost || Infinity) - (b.avgCost || Infinity))));
  console.log(opts.top ? '== COST BY MODEL (highest TOTAL spend first) ==' : '== COST BY MODEL (cheapest observed avg cost/conversation first) ==');
  for (const r of rows) {
    console.log('  ' + r.name + (r.model !== r.name ? ' (' + r.model + ')' : '') + (r.conversations < 3 ? '  [LOW SAMPLE n=' + r.conversations + ']' : ''));
    console.log('    conversations: ' + r.conversations + ' (' + r.priced + ' priced)   avg steps: ' + fmt(r.avgSteps) +
      '   avg tokens: in ' + fmt(r.avgInput) + ' / cache ' + fmt(r.avgCache) + ' / completion ' + fmt(r.avgCompletion));
    if (r.priced) {
      console.log('    total cost: ' + money(r.totalCost) + '   avg cost/conv: ' + money(r.avgCost) + '   blended: ' + money(r.avgBlended) + '/1M' + (r.avgPerStep ? '   cost/step: ' + money(r.avgPerStep) : ''));
    }
    if (r.providers.length) {
      // The effective $/1M ACTUALLY PAID per provider — reveals a price era
      // (a discount day, a provider switch) instead of hiding it in a mean.
      const perProv = new Map();
      for (const e of r.list) {
        if (typeof e.costUsd !== 'number') continue;
        const p = e.provider || '(provider not recorded)';
        const t = num(e.input) + num(e.cache) + num(e.cacheWrite) + num(e.output) + num(e.reasoning);
        if (!perProv.has(p)) perProv.set(p, { n: 0, cost: 0, tokens: 0, rates: [] });
        const s = perProv.get(p); s.n++; s.cost += e.costUsd; s.tokens += t;
        if (t > 0) s.rates.push((e.costUsd / t) * 1e6);
      }
      const parts = [];
      for (const [p, s] of perProv) {
        let extra = '';
        // A WIDE range on the SAME provider = a price era (e.g. a discount day),
        // so it is called out rather than averaged away.
        if (s.rates.length > 1) {
          const mn = Math.min.apply(null, s.rates); const mx = Math.max.apply(null, s.rates);
          if (mx > mn * 1.05) extra = ', rate VARIED ' + money(mn) + '..' + money(mx) + '/1M';
        }
        parts.push(p + ': n=' + s.n + (s.tokens > 0 ? ', ' + money((s.cost / s.tokens) * 1e6) + '/1M effective' : '') + extra);
      }
      console.log('    provider(s) — rate actually paid: ' + parts.join('  |  '));
    }
    if (r.tasks.length) console.log('    task type(s): ' + r.tasks.join(', '));
    if (r.outcomes.length) console.log('    outcome(s): ' + r.outcomes.join(', '));
    if (r.rework) console.log('    rework entries: ' + r.rework + ' (fixes of an earlier conversation)');
  }
  if (opts.byTask) {
    console.log('');
    console.log('== COST BY MODEL x TASK TYPE (like-for-like; the fair comparison unit) ==');
    const cells = new Map();
    for (const e of entries) {
      if (typeof e.costUsd !== 'number') continue;
      const k = (e.model || e.modelId || '?') + ' | ' + (e.taskType || '(no task label)');
      if (!cells.has(k)) cells.set(k, []);
      cells.get(k).push(e);
    }
    const out = [...cells.entries()].map(([k, list]) => ({ k, n: list.length, avgCost: avg(list.map((e) => e.costUsd)), avgSteps: avg(list.map((e) => num(e.steps))) }));
    out.sort((a, b) => a.avgCost - b.avgCost);
    for (const c of out) console.log('  ' + c.k + '  n=' + c.n + '  avg cost/conv: ' + money(c.avgCost) + '  avg steps: ' + fmt(c.avgSteps));
    console.log('  A model with only ONE task type has an average that reflects THAT task, not the model — compare within a task type.');
  }
  console.log('');
  console.log('  NOTE: each model\'s average is at ITS OWN observed conversation size. For a same-size comparison, the price script\'s rate basis holds one shared token profile for every model.');
}

function printVerify() {
  const entries = readEntries();
  if (!entries.length) { console.log('Cost ledger is empty — nothing to verify.'); return; }
  let problems = 0;
  const byModel = new Map();
  for (const e of entries) {
    const k = (e.modelId || e.model || '(model not recorded)') + ' @ ' + (e.provider || '(no provider)');
    if (!byModel.has(k)) byModel.set(k, []);
    byModel.get(k).push(e);
  }
  // Statistical anomaly check: a priced entry whose blended rate is far outside
  // its model's own distribution is likely a typo or a wrong provider.
  for (const [model, list] of byModel) {
    const rates = list.filter((e) => typeof e.costUsd === 'number').map(blendedPer1M).filter((r) => r > 0);
    const m = med(rates);
    for (const e of list) {
      const issues = [];
      if (typeof e.costUsd !== 'number') issues.push('no price recorded');
      if (!e.model) issues.push('no model name');
      if (e.steps == null && e.taskType !== 'benchmark') issues.push('no step count');
      if (typeof e.costUsd === 'number' && totalTokens(e) <= 0) issues.push('a price with zero tokens');
      if (typeof e.costUsd === 'number' && m > 0) {
        const r = blendedPer1M(e);
        if (r > m * 3) issues.push('blended rate ' + money(r) + '/1M is >3x this model+provider\'s median ' + money(m) + '/1M (wrong provider, or a mistyped total?)');
        if (r > 0 && r < m / 3) issues.push('blended rate ' + money(r) + '/1M is <1/3 of this model+provider\'s median ' + money(m) + '/1M');
      }
      if (issues.length) {
        problems++;
        console.log('  ' + e.date + '  ' + (e.model || '?') + '  ' + money(num(e.costUsd)) + '  — ' + issues.join('; '));
      }
    }
  }
  console.log(problems ? '\n' + problems + ' entr(y/ies) flagged. Investigate before trusting the averages.' : 'Ledger OK: ' + entries.length + ' entr(y/ies) look internally consistent.');
}

function printPredict(modelArg) {
  const entries = readEntries();
  const target = (modelArg || '').toLowerCase();
  const list = entries.filter((e) => ((e.model || '').toLowerCase() === target) || ((e.modelId || '').toLowerCase() === target) || ((e.modelId || '').toLowerCase().endsWith('/' + target)));
  if (!list.length) { console.log('No ledger entries for "' + modelArg + '". The price script would use the global mix.'); return; }
  const inp = avg(list.map((e) => num(e.input))), cache = avg(list.map((e) => num(e.cache))), cw = avg(list.map((e) => num(e.cacheWrite)));
  const comp = avg(list.map(completionOf)), steps = avg(list.map((e) => num(e.steps)).filter((n) => n > 0));
  console.log('Expected next conversation for "' + (list[0].model || modelArg) + '" (n=' + list.length + '):');
  console.log('  input ' + fmt(inp) + '  cacheRead ' + fmt(cache) + '  cacheWrite ' + fmt(cw) + '  completion ' + fmt(comp) + '  steps ' + fmt(steps));
  const pi = flagNum('--inprice'), pc = flagNum('--cacheprice'), po = flagNum('--outprice'), pw = flagNum('--cwprice');
  if (pi != null || pc != null || po != null) {
    const cost = (inp * (pi || 0)) + (cache * (pc || 0)) + (cw * (pw || 0)) + (comp * (po || 0));
    console.log('  predicted cost at the given rates: ' + money(cost) + (steps ? '   (' + money(cost / steps) + '/step)' : ''));
  } else {
    console.log('  add --inprice/--cacheprice/--outprice (per-token, e.g. 0.0537e-6) to get the predicted price.');
  }
}

const args = process.argv.slice(1);
const has = (name) => args.includes(name);
const flag = (name) => { const i = args.indexOf(name); return i >= 0 && args.length > i + 1 ? args[i + 1] : null; };
const flagNum = (name) => { const v = flag(name); return v == null ? undefined : Number(v); };

if (has('--clear')) {
  if (!has('--confirm')) {
    console.log('REFUSED: --clear wipes the whole cost ledger. Re-run with --clear --confirm. The ledger is cleared ONLY when the user explicitly asks.');
    process.exit(1);
  }
  fs.writeFileSync(LEDGER, '', 'utf8');
  console.log('Cost ledger cleared (' + LEDGER + '). The next --add starts fresh.');
} else if (has('--add')) {
  const raw = flag('--add');
  let input = flagNum('--in'), cache = flagNum('--cache'), output = flagNum('--out');
  if (raw && raw.indexOf(',') >= 0) {
    const parts = raw.split(',').map((s) => parseInt(s.trim(), 10));
    if (parts.length !== 3 || parts.some((p) => isNaN(p) || p < 0)) { console.log('Usage: --add <in>,<cache>,<out> OR --add --in N --cache N --out N [named flags]'); process.exit(1); }
    input = parts[0]; cache = parts[1]; output = parts[2];
  }
  if (typeof input !== 'number' || typeof cache !== 'number' || typeof output !== 'number' || [input, cache, output].some((p) => isNaN(p) || p < 0)) {
    console.log('Usage: node scripts/token-tracker.js --add --in N --cache N --out N [--reasoning N --cachewrite N --steps N --requests N --context N --cost D --model "…" --modelid … --provider … --effort … --task … --outcome … --rework --reworkof "…" --note "…"]');
    process.exit(1);
  }
  const entry = { date: new Date().toISOString().slice(0, 10), input, cache, output };
  const r = flagNum('--reasoning'); if (r != null) entry.reasoning = r;
  const cw = flagNum('--cachewrite'); if (cw != null) entry.cacheWrite = cw;
  const st = flagNum('--steps'); if (st != null) entry.steps = st;
  const rq = flagNum('--requests'); if (rq != null) entry.requests = rq;
  const cx = flagNum('--context'); if (cx != null) entry.contextTokens = cx;
  const cost = flagNum('--cost'); if (cost != null) entry.costUsd = cost;
  const hit = flagNum('--hit');
  entry.cacheHitRate = hit != null ? hit : (input + cache > 0 ? Math.round((cache / (input + cache)) * 1000) / 1000 : 0);
  for (const [k, f] of [['model', '--model'], ['modelId', '--modelid'], ['provider', '--provider'], ['effort', '--effort'], ['taskType', '--task'], ['outcome', '--outcome']]) {
    const v = flag(f); if (v) entry[k] = v;
  }
  if (has('--rework')) entry.rework = true;
  const ro = flag('--reworkof'); if (ro) entry.reworkOf = ro;
  const note = flag('--note'); if (note) entry.note = note;
  // Auto-detect the model from the config when not supplied.
  if (!entry.model && !entry.modelId && process.env.CLAUDECODE) {
    // Inside Claude Code the Kilo config names the WRONG model (DeepSeek), so never guess.
    console.log('REFUSED: running inside Claude Code - pass --model "Claude <name>" --modelid <id> --provider anthropic explicitly (CLAUDE.md, cost ledger).');
    process.exit(1);
  }
  if (!entry.model && !entry.modelId) {
    const d = detectModel();
    if (d) { entry.model = d.model; entry.modelId = d.modelId; console.log('  (auto-detected the model from .kilo/kilo.jsonc: ' + d.model + ')'); }
  }
  writeBackup();
  const entries = readEntries();
  entries.push(entry);
  fs.writeFileSync(LEDGER, entries.map((e) => JSON.stringify(e)).join('\n') + '\n', 'utf8');
  console.log('Added: ' + JSON.stringify(entry));
  printStats();
} else if (has('--report')) {
  printReport({ byTask: has('--by-task'), top: has('--top'), csv: has('--csv') });
} else if (has('--verify')) {
  printVerify();
} else if (has('--predict')) {
  printPredict(flag('--model'));
} else if (has('--models')) {
  const entries = readEntries();
  const models = Array.from(new Set(entries.map((e) => (e.model || '') + ' | ' + (e.modelId || '') + (e.provider ? ' | ' + e.provider : ''))));
  console.log(models.length ? models.join('\n') : 'No models recorded yet.');
} else {
  printStats();
}
#!/usr/bin/env node
/**
 * finish-retrospective.js - the ONE-COMMAND §0c close-out (2026-11-01).
 *
 * WHY THIS EXISTS (the cost lesson it enforces): every assistant step re-sends
 * the WHOLE context, so a close-out spread over ~8 turns costs ~$0.05 in an
 * 80-step conversation (measured 2026-11-01: 26.2M tokens / 82 steps = ~319k
 * tokens re-sent per step at $0.018372/1M = ~$0.006/step). This script does the
 * entire close-out in ONE run: the ledger entry, the dated lessons entry, the
 * lessons-index line, the TOP TRAPS lines, one or more new §0b procedural rules,
 * then git add/commit/push. Nothing here re-reads a rule file to find an anchor.
 *
 * USAGE
 *   node scripts/finish-retrospective.js \
 *     --in N --cache N --out N [--reasoning N --cachewrite N --steps N --cost D
 *      --model "…" --modelid … --provider … --task … --outcome … ] \
 *     [--title "THE ROUND NAME"] [--summary "one or two lines"] \
 *     [--traps "TRAP ONE. detail|TRAP TWO. detail"] \
 *     [--rules "RULE 18 text|RULE 19 text"] \
 *     [--files "path/one.js path/two.js"] [--commit "imperative message"] \
 *     [--no-commit] [--dry] [--selftest]
 *
 * Every flag is optional: run only the parts you need. --dry prints the plan and
 * writes nothing. --selftest runs the whole pipeline against TEMP copies of the
 * rule files and asserts the result (no ledger, no git), so the anchors are
 * proven before the script is ever used for real.
 */
'use strict';
const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawnSync } = require('child_process');

const ROOT = path.join(__dirname, '..');
const LESSONS = '.roo/rules/01-mst-behavior-lessons.md';
const BEHAVIOR = '.roo/rules/01-mst-behavior.md';
const INDEX_ANCHOR = '### THE LESSONS INDEX (every dated entry, one line each';
const TRAPS_ANCHOR = '### TOP TRAPS (the compact form of the lessons log';
const NUM_RULE_RE = /^\d+\. \*\*/m;
const NUM_RULE_GLOBAL = /^\d+\. \*\*/gm;

const argv = process.argv.slice(2);
const has = (f) => argv.includes(f);
function flag(f) { const i = argv.indexOf(f); return i >= 0 ? argv[i + 1] : null; }
function flagNum(f) { const v = flag(f); if (v == null) return null; const n = Number(String(v).replace(/,/g, '')); return Number.isFinite(n) ? n : null; }

function readFile(rel) { return fs.readFileSync(path.join(ROOT, rel), 'utf8'); }
function eolOf(txt) { const i = txt.indexOf('\n'); return (i > 0 && txt[i - 1] === '\r') ? '\r\n' : '\n'; }
function toLf(txt) { return txt.replace(/\r\n/g, '\n'); }
function restore(txt, eol) { return eol === '\r\n' ? txt.replace(/\n/g, '\r\n') : txt; }

function insertAfterAnchor(lf, anchor, insertion, where) {
  const n = lf.split(anchor).length - 1;
  if (n !== 1) throw new Error('anchor x' + n + ' (expected 1) in ' + where + ': ' + JSON.stringify(anchor));
  return lf.replace(anchor, anchor + '\n' + insertion);
}

function lastNumberedRuleEnd(lf) {
  // The §0b section ONLY: later sections also carry numbered lists, so a
  // whole-file "last numbered rule" would land the new rule in the wrong place.
  const start = lf.indexOf('## 0b.');
  if (start < 0) throw new Error('section 0b heading not found');
  let end = lf.indexOf('\n## ', start + 6);
  if (end < 0) end = lf.length;
  const region = lf.slice(start, end);
  NUM_RULE_GLOBAL.lastIndex = 0;
  let m; let last = null; let lastNum = 0;
  while ((m = NUM_RULE_GLOBAL.exec(region)) !== null) {
    last = m.index;
    lastNum = parseInt(m[0], 10);
  }
  if (last == null) throw new Error('no numbered rule found in section 0b');
  const absLast = start + last;
  const blank = lf.indexOf('\n\n', absLast);
  return { insertAt: blank >= 0 ? blank : end, nextNum: lastNum + 1 };
}

function insertRule(lf, text) {
  const { insertAt, nextNum } = lastNumberedRuleEnd(lf);
  return lf.slice(0, insertAt) + '\n' + nextNum + '. **' + text + '**' + lf.slice(insertAt);
}

// ------------------------------------------------------------------ pipeline
function run(opts) {
  const dry = !!opts.dry;
  const out = [];
  const behaviorPath = path.join(opts.root || ROOT, BEHAVIOR);
  const lessonsPath = path.join(opts.root || ROOT, LESSONS);

  let behavior = toLf(fs.readFileSync(behaviorPath, 'utf8'));
  let lessons = toLf(fs.readFileSync(lessonsPath, 'utf8'));
  const beEol = eolOf(fs.readFileSync(behaviorPath, 'utf8'));
  const leEol = eolOf(fs.readFileSync(lessonsPath, 'utf8'));

  // 1. the rules
  if (opts.rules && opts.rules.length) {
    for (const r of opts.rules) behavior = insertRule(behavior, r);
    out.push('rules added: ' + opts.rules.length);
  }
  // 2. the TOP TRAPS lines
  if (opts.traps && opts.traps.length) {
    const block = opts.traps.map((t) => '- **' + t + '**').join('\n');
    behavior = insertAfterAnchor(behavior, TRAPS_ANCHOR, block, BEHAVIOR);
    out.push('top-traps lines: ' + opts.traps.length);
  }
  // 3. the lessons-index line
  if (opts.title) {
    const line = '- **' + datedToday() + '** - ' + opts.title + (opts.summary ? ' (' + opts.summary + (opts.measured ? '; real cost ' + opts.measured : '') + ')' : '') + ' - the full text is in `' + LESSONS + '`';
    behavior = insertAfterAnchor(behavior, INDEX_ANCHOR, line, BEHAVIOR);
    out.push('index line added');
  }
  // 4. the dated lessons entry
  if (opts.title) {
    let entry = '\n## ' + datedToday() + ' - ' + opts.title + '\n\n';
    if (opts.entry) entry += opts.entry.trim() + '\n';
    if (opts.measured) entry += '\nREAL COST: ' + opts.measured + ' (user-supplied).\n';
    lessons = lessons.replace(/\n+$/, '\n') + '\n' + entry;
    out.push('lessons entry appended (' + entry.trim().split('\n').length + ' lines)');
  }
  // 5. the ledger (skipped in a self-test)
  if (opts.ledger && opts.ledger.in != null && !opts.selftest && !dry) {
    const args = ['scripts/token-tracker.js', '--add'];
    const map = [['--in', 'in'], ['--cache', 'cache'], ['--out', 'out'], ['--reasoning', 'reasoning'], ['--cachewrite', 'cachewrite'], ['--steps', 'steps'], ['--cost', 'cost'], ['--model', 'model'], ['--modelid', 'modelid'], ['--provider', 'provider'], ['--task', 'task'], ['--outcome', 'outcome']];
    for (const [f, key] of map) if (opts.ledger[key] != null) args.push(f, String(opts.ledger[key]));
    const r = spawnSync('node', args, { cwd: ROOT, encoding: 'utf8' });
    if (r.status !== 0) throw new Error('token-tracker failed: ' + (r.stderr || r.stdout || '').slice(0, 300));
    out.push('ledger entry added');
    out.push((r.stdout || '').split('\n')[0]);
  }
  // 6. write + commit
  if (!dry && !opts.selftest) {
    fs.writeFileSync(behaviorPath, restore(behavior, beEol), 'utf8');
    if (opts.title) fs.writeFileSync(lessonsPath, restore(lessons, leEol), 'utf8');
    out.push('files written');
    if (opts.commit) commit(opts, out);
  } else if (opts.selftest) {
    fs.writeFileSync(behaviorPath, restore(behavior, beEol), 'utf8');
    if (opts.title) fs.writeFileSync(lessonsPath, restore(lessons, leEol), 'utf8');
  }
  return out;
}

function datedToday() {
  const d = new Date();
  return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
}

function commit(opts, out) {
  const files = [BEHAVIOR, LESSONS].concat(opts.files || []);
  const add = spawnSync('git', ['add'].concat(files), { cwd: ROOT, encoding: 'utf8' });
  if (add.status !== 0) throw new Error('git add failed: ' + (add.stderr || '').slice(0, 300));
  const c = spawnSync('git', ['commit', '-m', opts.commit], { cwd: ROOT, encoding: 'utf8' });
  if (c.status !== 0) throw new Error('git commit failed: ' + ((c.stderr || '') + (c.stdout || '')).slice(0, 300));
  out.push('committed: ' + opts.commit);
  if (!has('--no-push')) {
    const p = spawnSync('git', ['push'], { cwd: ROOT, encoding: 'utf8' });
    out.push(p.status === 0 ? 'pushed' : 'push failed (commit is local): ' + (p.stderr || '').slice(0, 200));
  }
}

// ------------------------------------------------------------------- selftest
function selftest() {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'mst-closeout-'));
  fs.mkdirSync(path.join(tmp, '.roo', 'rules'), { recursive: true });
  fs.copyFileSync(path.join(ROOT, BEHAVIOR), path.join(tmp, BEHAVIOR));
  fs.copyFileSync(path.join(ROOT, LESSONS), path.join(tmp, LESSONS));
  const res = run({
    root: tmp, dry: false, selftest: true,
    rules: ['SELFTEST RULE A. it must land after the newest numbered rule.'],
    traps: ['SELFTEST TRAP ONE. it must land under the traps heading.'],
    title: 'THE SELFTEST ROUND',
    summary: 'proves the anchors, the rule numbering, the index line and the appended entry',
    measured: '$0.000000 / 0 steps / 0% cache hit',
    entry: 'WHAT WENT WELL\n- COST: nothing.\nWHAT COULD HAVE BEEN OPTIMIZED\n- COST: nothing.\nTHE MEASURE: none.',
  });
  const b = fs.readFileSync(path.join(tmp, BEHAVIOR), 'utf8');
  const l = fs.readFileSync(path.join(tmp, LESSONS), 'utf8');
  const problems = [];
  const m = b.match(/^(\d+)\. \*\*SELFTEST RULE A\./m);
  if (!m) problems.push('the rule did not land.');
  else if (Number(m[1]) <= 17) problems.push('the rule number did not increment (got ' + m[1] + ').');
  if (b.indexOf('- **SELFTEST TRAP ONE.') < 0) problems.push('the trap did not land.');
  if (b.indexOf('THE SELFTEST ROUND') < 0) problems.push('the index line did not land.');
  if (l.indexOf('## ' + datedToday() + ' - THE SELFTEST ROUND') < 0) problems.push('the lessons entry did not land.');
  if (l.indexOf('REAL COST: $0.000000') < 0) problems.push('the measured cost line did not land.');
  try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (_) { /* best effort */ }
  console.log('SELFTEST ' + (problems.length ? 'FAIL: ' + problems.join(' || ') : 'PASS: rule numbering, traps, index line and lessons entry all land.'));
  process.exit(problems.length ? 1 : 0);
}

// ----------------------------------------------------------------------- main
if (has('--selftest')) { selftest(); }
const split = (v) => (v ? String(v).split('||').map((s) => s.trim()).filter(Boolean) : []);
const opts = {
  dry: has('--dry'),
  title: flag('--title'),
  summary: flag('--summary'),
  measured: flag('--measured'),
  entry: flag('--entry'),
  traps: split(flag('--traps')),
  rules: split(flag('--rules')),
  files: (flag('--files') || '').split(/\s+/).filter(Boolean),
  commit: flag('--commit'),
  ledger: {
    in: flagNum('--in'), cache: flagNum('--cache'), out: flagNum('--out'),
    reasoning: flagNum('--reasoning'), cachewrite: flagNum('--cachewrite'), steps: flagNum('--steps'), cost: flagNum('--cost'),
    model: flag('--model'), modelid: flag('--modelid'), provider: flag('--provider'), task: flag('--task'), outcome: flag('--outcome'),
  },
};
if (opts.ledger.in == null && !opts.title && !opts.rules.length && !opts.traps.length && !opts.commit) {
  console.log('Nothing to do. See the header of scripts/finish-retrospective.js for usage.');
  process.exit(0);
}
try {
  const out = run(opts);
  console.log((opts.dry ? '[DRY] ' : '') + out.join('\n' + (opts.dry ? '[DRY] ' : '')));
} catch (e) {
  console.error('CLOSE-OUT ABORTED (nothing committed): ' + e.message);
  process.exit(1);
}
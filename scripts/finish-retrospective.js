#!/usr/bin/env node
/**
 * finish-retrospective.js - the ONE-COMMAND close-out for THIS dashboard (retargeted 2026-11-02).
 *
 * WHY THIS EXISTS (the cost lesson it enforces): every assistant step re-sends
 * the WHOLE context, so a close-out spread over ~8 turns costs ~$0.05 in an
 * 80-step conversation. This script does the entire close-out in ONE run: the
 * ledger entry, the dated lessons entry, the lessons-index line, the TOP TRAPS
 * lines, one or more new rules under section 12.1 of the app's rules file, then
 * git add/commit/push. Nothing here re-reads a rule file to find an anchor.
 *
 * THIS APP'S FILES:
 *   - rules:    AGENTS.md              (auto-discovered at the project root)
 *   - lessons:  LESSONS.md             (dated entries, lessons index, TOP TRAPS)
 *   - ledger:   scripts/token-usage.jsonl via scripts/token-tracker.js
 *
 * USAGE
 *   node scripts/finish-retrospective.js \
 *     --in N --cache N --out N [--reasoning N --cachewrite N --steps N --cost D
 *      --model "..." --modelid ... --provider ... --task ... --outcome ... ] \
 *     [--title "THE ROUND NAME"] [--summary "one or two lines"] \
 *     [--traps "TRAP ONE. detail|TRAP TWO. detail"] \
 *     [--rules "RULE text|RULE text"] \
 *     [--files "path/one.js path/two.js"] [--commit "imperative message"] \
 *     [--no-push] [--dry] [--selftest]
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
const BEHAVIOR = 'AGENTS.md';
const LESSONS = 'LESSONS.md';
const RULE_ANCHOR = '### 12.1 Rules added by retrospectives (newest last)';
const INDEX_ANCHOR = '### THE LESSONS INDEX (every dated entry, one line each';
const TRAPS_ANCHOR = '### TOP TRAPS (the compact form of the lessons log';
const NUM_RULE_GLOBAL = /^(\d+)\. \*\*/gm;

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

// Append one numbered rule as the LAST line of section 12.1 (before the next "## " heading).
function insertRule(lf, text) {
  const start = lf.indexOf(RULE_ANCHOR);
  if (start < 0) throw new Error('section 12.1 anchor not found in ' + BEHAVIOR + ': ' + JSON.stringify(RULE_ANCHOR));
  const sectionStart = lf.indexOf('\n', start) + 1;
  let end = lf.indexOf('\n## ', sectionStart);
  if (end < 0) end = lf.length;
  const region = lf.slice(sectionStart, end);
  NUM_RULE_GLOBAL.lastIndex = 0;
  let m; let lastNum = 0;
  while ((m = NUM_RULE_GLOBAL.exec(region)) !== null) lastNum = parseInt(m[1], 10);
  const nextNum = lastNum + 1;
  const line = nextNum + '. **' + text + '**';
  const trimmed = region.replace(/\n+$/, '');
  const insertAt = sectionStart + trimmed.length;
  return lf.slice(0, insertAt) + '\n' + line + lf.slice(insertAt);
}

// ------------------------------------------------------------------ pipeline
function run(opts) {
  const dry = !!opts.dry;
  const out = [];
  const root = opts.root || ROOT;
  const behaviorPath = path.join(root, BEHAVIOR);
  const lessonsPath = path.join(root, LESSONS);

  // 0. the always-loaded context guard (MST port, 2026-11-08): the close-out must
  //    not bless a conversation whose always-loaded rules set has silently regrown or
  //    leaked dated history back into AGENTS.md. This is the enforcement loop that
  //    keeps the per-request cost down; a breach aborts the whole close-out (nothing
  //    written, nothing committed) so the AI is forced to trim before declaring done.
  if (!dry && !opts.selftest) {
    const guard = spawnSync('node', ['scripts/_verify_rules_size.js'], { cwd: root, encoding: 'utf8' });
    out.push('context guard: ' + (guard.stdout || '').split('\n')[0]);
    if (guard.status !== 0) {
      throw new Error('ALWAYS-LOADED CONTEXT GUARD FAILED - trim AGENTS.md / the tool map before closing out. ' + (guard.stdout || guard.stderr || '').trim().split('\n').slice(0, 3).join(' | '));
    }
  }

  const behaviorRaw = fs.readFileSync(behaviorPath, 'utf8');
  const lessonsRaw = fs.readFileSync(lessonsPath, 'utf8');
  let behavior = toLf(behaviorRaw);
  let lessons = toLf(lessonsRaw);
  const beEol = eolOf(behaviorRaw);
  const leEol = eolOf(lessonsRaw);
  let behaviorChanged = false;
  let lessonsChanged = false;

  // 1. the rules (append under section 12.1 of the app's rules file)
  if (opts.rules && opts.rules.length) {
    for (const r of opts.rules) behavior = insertRule(behavior, r);
    behaviorChanged = true;
    out.push('rules added to section 12.1: ' + opts.rules.length);
  }
  // 2. the TOP TRAPS lines (lessons file)
  if (opts.traps && opts.traps.length) {
    const block = opts.traps.map((t) => '- **' + t + '**').join('\n');
    lessons = insertAfterAnchor(lessons, TRAPS_ANCHOR, block, LESSONS);
    lessonsChanged = true;
    out.push('top-traps lines: ' + opts.traps.length);
  }
  // 3. the lessons-index line (lessons file)
  if (opts.title) {
    const line = '- **' + datedToday() + '** - ' + opts.title + (opts.summary ? ' (' + opts.summary + (opts.measured ? '; real cost ' + opts.measured : '') + ')' : '');
    lessons = insertAfterAnchor(lessons, INDEX_ANCHOR, line, LESSONS);
    lessonsChanged = true;
    out.push('index line added');
  }
  // 4. the dated lessons entry (appended at the end of the lessons file)
  if (opts.title) {
    let entry = '\n## ' + datedToday() + ' - ' + opts.title + '\n\n';
    if (opts.entry) entry += opts.entry.trim() + '\n';
    if (opts.measured) entry += '\nREAL COST: ' + opts.measured + ' (user-supplied).\n';
    lessons = lessons.replace(/\n+$/, '\n') + '\n' + entry;
    lessonsChanged = true;
    out.push('lessons entry appended (' + entry.trim().split('\n').length + ' lines)');
  }
  // 5. the ledger (skipped in a self-test or a dry run)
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
    if (behaviorChanged) fs.writeFileSync(behaviorPath, restore(behavior, beEol), 'utf8');
    if (lessonsChanged) fs.writeFileSync(lessonsPath, restore(lessons, leEol), 'utf8');
    if (behaviorChanged || lessonsChanged) out.push('files written');
    if (opts.commit) commit(opts, out, behaviorChanged, lessonsChanged);
  } else if (opts.selftest) {
    if (behaviorChanged) fs.writeFileSync(behaviorPath, restore(behavior, beEol), 'utf8');
    if (lessonsChanged) fs.writeFileSync(lessonsPath, restore(lessons, leEol), 'utf8');
  }
  return out;
}

function datedToday() {
  const d = new Date();
  return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
}

function commit(opts, out, behaviorChanged, lessonsChanged) {
  const files = [];
  if (behaviorChanged) files.push(BEHAVIOR);
  if (lessonsChanged) files.push(LESSONS);
  const all = files.concat(opts.files || []);
  if (!all.length) { out.push('nothing to commit'); return; }
  const add = spawnSync('git', ['add'].concat(all), { cwd: ROOT, encoding: 'utf8' });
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
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'dashboard-closeout-'));
  fs.copyFileSync(path.join(ROOT, BEHAVIOR), path.join(tmp, BEHAVIOR));
  fs.copyFileSync(path.join(ROOT, LESSONS), path.join(tmp, LESSONS));
  const res = run({
    root: tmp, dry: false, selftest: true,
    rules: ['SELFTEST RULE A. it must land as the last numbered line under section 12.1.'],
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
  if (!m) problems.push('the rule did not land in section 12.1.');
  if (l.indexOf('- **SELFTEST TRAP ONE.') < 0) problems.push('the trap did not land in LESSONS.md.');
  if (l.indexOf('THE SELFTEST ROUND') < 0) problems.push('the index line did not land in LESSONS.md.');
  if (l.indexOf('## ' + datedToday() + ' - THE SELFTEST ROUND') < 0) problems.push('the lessons entry did not land.');
  if (l.indexOf('REAL COST: $0.000000') < 0) problems.push('the measured cost line did not land.');
  try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (_) { /* best effort */ }
  console.log('SELFTEST ' + (problems.length ? 'FAIL: ' + problems.join(' || ') : 'PASS: rule numbering, traps, index line and lessons entry all land (' + res.length + ' steps).'));
  process.exit(problems.length ? 1 : 0);
}

// ----------------------------------------------------------------------- main
if (has('--selftest')) { selftest(); }
const split = (v) => (v ? String(v).split('|').map((s) => s.trim()).filter(Boolean) : []);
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

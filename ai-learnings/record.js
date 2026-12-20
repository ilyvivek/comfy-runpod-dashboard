#!/usr/bin/env node
/**
 * record.js - one-command learnings recorder for Claude Code and Antigravity.
 * Appends a dated retrospective to ai-learnings/LOG.md and (optionally) new rules to
 * section 8 of ai-learnings/LEARNINGS.md. Does NOT run git.
 *
 * Usage:
 *   node ai-learnings/record.js --tool <claude|antigravity> --title "<task name>" --entry <md file>
 *        [--rules <text file, one rule per line>] [--dry] [--selftest]
 * Paths resolve relative to the repo root; absolute paths are fine.
 */
'use strict';
const fs = require('fs');
const os = require('os');
const path = require('path');

const ROOT = path.join(__dirname, '..');
const HEADING = '## 8. Rules learned from retrospectives (newest last)';
const CAP = 120;

function localDate() {
  const d = new Date();
  const p = n => String(n).padStart(2, '0');
  return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate());
}
function toolName(t) {
  if (t === 'claude') return 'Claude Code';
  if (t === 'antigravity') return 'Antigravity';
  return null;
}
function resolveP(p, root) { return path.isAbsolute(p) ? p : path.join(root, p); }
function eolOf(txt) { return txt.indexOf('\r\n') >= 0 ? '\r\n' : '\n'; }
function stripSuffix(s) { return s.replace(/\s*\([^()]*,\s*\d{4}-\d{2}-\d{2}\)\s*$/, '').trim().toLowerCase(); }

// Pure planner: returns {error} or {logText, learnText, notes, lineCount}
function plan(opts) {
  const { root, tool, title, entryPath, rulesPath } = opts;
  const name = toolName(tool);
  if (!name) return { error: '--tool must be claude or antigravity' };
  if (!title) return { error: '--title is required' };
  if (!entryPath) return { error: '--entry is required' };
  const logFile = path.join(root, 'ai-learnings', 'LOG.md');
  const learnFile = path.join(root, 'ai-learnings', 'LEARNINGS.md');
  let entry, rulesTxt = null, log, learn;
  try { entry = fs.readFileSync(resolveP(entryPath, root), 'utf8'); } catch (e) { return { error: 'cannot read entry file: ' + e.message }; }
  if (rulesPath) { try { rulesTxt = fs.readFileSync(resolveP(rulesPath, root), 'utf8'); } catch (e) { return { error: 'cannot read rules file: ' + e.message }; } }
  try { log = fs.readFileSync(logFile, 'utf8'); } catch (e) { return { error: 'cannot read LOG.md: ' + e.message }; }
  try { learn = fs.readFileSync(learnFile, 'utf8'); } catch (e) { return { error: 'cannot read LEARNINGS.md: ' + e.message }; }
  if (!entry.trim()) return { error: 'entry file is empty' };

  const date = localDate();
  const notes = [];
  const logEol = eolOf(log);
  const entryBody = entry.trim().replace(/\r?\n/g, logEol);
  let logText = log.replace(/(\r?\n)*$/, '') + logEol + logEol + '## ' + date + ' \u2014 ' + name + ' \u2014 ' + title + logEol + logEol + entryBody + logEol;
  notes.push('LOG.md: add entry "' + date + ' - ' + name + ' - ' + title + '"');

  let learnText = learn;
  if (rulesTxt !== null) {
    const rules = rulesTxt.split(/\r?\n/).map(s => s.trim()).filter(Boolean);
    const eol = eolOf(learn);
    const lines = learn.split(/\r?\n/);
    const hIdx = [];
    lines.forEach((l, i) => { if (l.trim() === HEADING) hIdx.push(i); });
    if (hIdx.length !== 1) return { error: 'heading "' + HEADING + '" found ' + hIdx.length + ' time(s) in LEARNINGS.md (need exactly 1); nothing written' };
    let end = lines.length;
    for (let i = hIdx[0] + 1; i < lines.length; i++) if (/^## /.test(lines[i])) { end = i; break; }
    let last = hIdx[0];
    let n = 0;
    const existing = new Set();
    for (let i = hIdx[0] + 1; i < end; i++) {
      if (lines[i].trim()) last = i;
      const m = lines[i].match(/^(\d+)\.\s+(.*)$/);
      if (m) { n = Math.max(n, parseInt(m[1], 10)); existing.add(stripSuffix(m[2])); }
    }
    const add = [];
    for (const r of rules) {
      const key = stripSuffix(r);
      if (existing.has(key)) { notes.push('duplicate skipped: ' + r); continue; }
      existing.add(key);
      n++;
      add.push(n + '. ' + r + ' (' + name + ', ' + date + ')');
      notes.push('LEARNINGS.md: add rule ' + n);
    }
    if (add.length) lines.splice(last + 1, 0, ...add);
    learnText = lines.join(eol);
  }
  const lineCount = learnText.replace(/(\r?\n)$/, '').split(/\r?\n/).length;
  return { logText, learnText, notes, lineCount, logFile, learnFile, changedLearn: learnText !== learn };
}

function run(opts, dry) {
  const p = plan(opts);
  if (p.error) { console.error('ERROR: ' + p.error); return { code: 1 }; }
  p.notes.forEach(n => console.log((dry ? '[dry] ' : '') + n));
  if (dry) { console.log('[dry] LEARNINGS.md would be ' + p.lineCount + '/' + CAP + ' lines. Nothing written.'); return { code: 0, p }; }
  fs.writeFileSync(p.logFile, p.logText);
  if (p.changedLearn) fs.writeFileSync(p.learnFile, p.learnText);
  console.log('LEARNINGS.md: ' + p.lineCount + '/' + CAP + ' lines');
  if (p.lineCount > CAP) {
    console.log('OVER CAP \u2014 merge or remove the weakest rules in ai-learnings/LEARNINGS.md now (keep it at or under 120 lines)');
    return { code: 2, p };
  }
  return { code: 0, p };
}

function selftest() {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'record-selftest-'));
  const fail = m => { console.log('SELFTEST FAIL: ' + m); cleanup(); process.exit(1); };
  const cleanup = () => { try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (e) { /* ignore */ } };
  try {
    fs.mkdirSync(path.join(tmp, 'ai-learnings'));
    const learn = ['# Learnings', '', '## 1. Basics', '1. keep this', '', HEADING, '1. Existing rule one (Claude Code, 2026-01-01)', '2. Existing rule two (Antigravity, 2026-01-02)', '', '## 9. After', 'tail'].join('\r\n') + '\r\n';
    fs.writeFileSync(path.join(tmp, 'ai-learnings', 'LEARNINGS.md'), learn);
    fs.writeFileSync(path.join(tmp, 'ai-learnings', 'LOG.md'), '# Log\n');
    fs.writeFileSync(path.join(tmp, 'entry.md'), '\n  Went fine.\n- point\n\n');
    fs.writeFileSync(path.join(tmp, 'rules.txt'), 'New rule A\n\nexisting RULE one\nNew rule B\n');
    const code = (() => {
      const o = console.log; console.log = () => {};
      try { return run({ root: tmp, tool: 'claude', title: 'Test task', entryPath: 'entry.md', rulesPath: 'rules.txt' }, false).code; } finally { console.log = o; }
    })();
    if (code !== 0) fail('exit code ' + code);
    const L = fs.readFileSync(path.join(tmp, 'ai-learnings', 'LEARNINGS.md'), 'utf8');
    const G = fs.readFileSync(path.join(tmp, 'ai-learnings', 'LOG.md'), 'utf8');
    if (!/3\. New rule A \(Claude Code, \d{4}-\d{2}-\d{2}\)/.test(L)) fail('rule 3 missing');
    if (!/4\. New rule B \(Claude Code,/.test(L)) fail('rule 4 missing');
    if (/existing RULE one \(Claude/.test(L)) fail('duplicate was added');
    if (L.indexOf('3. New rule A') > L.indexOf('## 9. After')) fail('rule inserted after next section');
    if (/[^\r]\n/.test(L)) fail('line endings not preserved (CRLF)');
    if (!/\n## \d{4}-\d{2}-\d{2} \u2014 Claude Code \u2014 Test task\n\nWent fine\.\n- point\n$/.test(G)) fail('log entry wrong: ' + JSON.stringify(G));
    // missing heading -> nothing written
    fs.writeFileSync(path.join(tmp, 'ai-learnings', 'LEARNINGS.md'), '# none\n');
    const before = fs.readFileSync(path.join(tmp, 'ai-learnings', 'LOG.md'), 'utf8');
    const o2 = console.error; console.error = () => {};
    let c2; try { c2 = run({ root: tmp, tool: 'claude', title: 'x', entryPath: 'entry.md', rulesPath: 'rules.txt' }, false).code; } finally { console.error = o2; }
    if (c2 !== 1) fail('missing heading should fail');
    if (fs.readFileSync(path.join(tmp, 'ai-learnings', 'LOG.md'), 'utf8') !== before) fail('LOG written despite error');
  } catch (e) { fail('exception ' + e.message); }
  cleanup();
  console.log('SELFTEST PASS');
  process.exit(0);
}

const argv = process.argv.slice(2);
const o = { root: ROOT };
let dry = false, self = false;
for (let i = 0; i < argv.length; i++) {
  if (argv[i] === '--tool') o.tool = argv[++i];
  else if (argv[i] === '--title') o.title = argv[++i];
  else if (argv[i] === '--entry') o.entryPath = argv[++i];
  else if (argv[i] === '--rules') o.rulesPath = argv[++i];
  else if (argv[i] === '--dry') dry = true;
  else if (argv[i] === '--selftest') self = true;
}
if (self) selftest();
else process.exit(run(o, dry).code);

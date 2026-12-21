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
const CAP = 300;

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
    console.log('OVER CAP \u2014 merge or remove the weakest rules in ai-learnings/LEARNINGS.md now (keep it at or under ' + CAP + ' lines)');
    return { code: 2, p };
  }
  if (opts.root === ROOT) printBudgetSummary(opts.root);
  return { code: 0, p };
}

function fmtM(n) { return (n / 1e6).toFixed(2) + 'M'; }
function fmtK(n) { return Math.round(n / 1e3) + 'k'; }

function scanLog7d(root, now) {
  const logFile = path.join(root, 'ai-learnings', 'LOG.md');
  let txt = '';
  try { txt = fs.readFileSync(logFile, 'utf8'); } catch { return { ag: 0, claude: 0, repeats: [] }; }
  const cutoff = now - 7 * 86400e3;
  const sections = txt.split(/^## /m).slice(1);
  let ag = 0, claude = 0;
  const themes = [
    { name: 'long chat / high context', re: /long chat|too long|context|150k|200k|100k|fresh chat/i, count: 0 },
    { name: 'bloated / reused helper', re: /helper|bloated|reused/i, count: 0 },
    { name: 'unbatched / sequential', re: /batch|unbatched|sequential/i, count: 0 },
    { name: 'build in main / extra build', re: /\bbuild\b/i, count: 0 },
    { name: 'timer / polling / sleep', re: /sleep|poll|schedule|timer/i, count: 0 },
    { name: 'log reading in main', re: /\blog\b|dashboard\.log/i, count: 0 }
  ];
  for (const sec of sections) {
    const firstLine = sec.split(/\r?\n/)[0] || '';
    const dm = firstLine.match(/^(\d{4}-\d{2}-\d{2})/);
    if (!dm) continue;
    const ts = Date.parse(dm[1] + 'T23:59:59Z');
    if (isNaN(ts) || ts < cutoff) continue;
    if (/antigravity/i.test(firstLine)) ag++;
    else if (/claude/i.test(firstLine)) claude++;
    // Scan ONLY Misses / Real misses lines so "What went well" never triggers false repeat alarms
    const missLines = sec.split(/\r?\n/).filter(l => /^\s*[-*]?\s*\*?\*?(Real\s+)?Misses\b/i.test(l)).join('\n');
    if (missLines && !/misses\*?\*?:?\s*none\.?\s*$/i.test(missLines)) {
      for (const t of themes) { if (t.re.test(missLines)) t.count++; }
    }
  }
  const repeats = themes.filter(t => t.count >= 2).sort((a, b) => b.count - a.count);
  return { ag, claude, repeats };
}

function scanAntigravityTranscripts(now) {
  const brainDir = path.join(os.homedir(), '.gemini', 'antigravity', 'brain');
  if (!fs.existsSync(brainDir)) return null;
  const c24 = now - 86400e3, c7d = now - 7 * 86400e3;
  const empty = () => ({ main: { steps: 0, inTok: 0, outTok: 0 }, helper: { steps: 0, inTok: 0, outTok: 0 } });
  const w24 = empty(), w7d = empty();
  for (const d of fs.readdirSync(brainDir)) {
    const tf = path.join(brainDir, d, '.system_generated', 'logs', 'transcript.jsonl');
    if (!fs.existsSync(tf)) continue;
    try { if (fs.statSync(tf).mtimeMs < c7d) continue; } catch { continue; }
    let txt = '';
    try { txt = fs.readFileSync(tf, 'utf8'); } catch { continue; }
    for (const line of txt.split('\n')) {
      if (!line.trim()) continue;
      let e; try { e = JSON.parse(line); } catch { continue; }
      if (e.type !== 'PLANNER_RESPONSE') continue;
      const ts = Date.parse(e.created_at);
      if (isNaN(ts) || ts < c7d) continue;
      const isHelper = /hydrogen|helium|flash/i.test(String(e.model || ''));
      const bucket = isHelper ? 'helper' : 'main';
      const inT = Number(e.input_tokens || 0) + Number(e.cache_read_tokens || 0);
      const outT = Number(e.output_tokens || 0);
      w7d[bucket].steps++; w7d[bucket].inTok += inT; w7d[bucket].outTok += outT;
      if (ts >= c24) { w24[bucket].steps++; w24[bucket].inTok += inT; w24[bucket].outTok += outT; }
    }
  }
  return { w24, w7d };
}

function scanClaudeTranscripts(now) {
  const claudeDir = path.join(os.homedir(), '.claude', 'projects', 'f--Stash-comfy-runpod-dashboard');
  if (!fs.existsSync(claudeDir)) return null;
  const c24 = now - 86400e3, c7d = now - 7 * 86400e3;
  const empty = () => ({ main: { steps: 0, inTok: 0, outTok: 0 }, helper: { steps: 0, inTok: 0, outTok: 0 } });
  const w24 = empty(), w7d = empty();
  const scanFile = (fp, forceHelper) => {
    try { if (fs.statSync(fp).mtimeMs < c7d) return; } catch { return; }
    let txt = '';
    try { txt = fs.readFileSync(fp, 'utf8'); } catch { return; }
    const byId = new Map();
    for (const line of txt.split('\n')) {
      if (!line.trim()) continue;
      let e; try { e = JSON.parse(line); } catch { continue; }
      const u = e.message && e.message.usage;
      const mid = e.message && e.message.id;
      const mdl = e.message && e.message.model;
      if (!u || !mid || !mdl || mdl === '<synthetic>') continue;
      const ts = Date.parse(e.timestamp);
      if (isNaN(ts) || ts < c7d) continue;
      const isHelper = forceHelper || !!e.isSidechain || /sonnet|haiku/i.test(String(mdl));
      const inT = Number(u.input_tokens || 0) + Number(u.cache_read_input_tokens || 0) + Number(u.cache_creation_input_tokens || 0);
      const outT = Number(u.output_tokens || 0);
      byId.set(mid, { bucket: isHelper ? 'helper' : 'main', inT, outT, ts });
    }
    for (const v of byId.values()) {
      w7d[v.bucket].steps++; w7d[v.bucket].inTok += v.inT; w7d[v.bucket].outTok += v.outT;
      if (v.ts >= c24) { w24[v.bucket].steps++; w24[v.bucket].inTok += v.inT; w24[v.bucket].outTok += v.outT; }
    }
  };
  for (const f of fs.readdirSync(claudeDir)) {
    if (!f.endsWith('.jsonl')) continue;
    scanFile(path.join(claudeDir, f), false);
    const subDir = path.join(claudeDir, f.replace(/\.jsonl$/, ''), 'subagents');
    if (fs.existsSync(subDir)) {
      for (const sf of fs.readdirSync(subDir)) {
        if (/^agent-.*\.jsonl$/.test(sf)) scanFile(path.join(subDir, sf), true);
      }
    }
  }
  return { w24, w7d };
}

function fmtBucket(label, b) {
  return label + ': Main ' + b.main.steps + ' steps (' + fmtM(b.main.inTok) + ' in, ' + fmtK(b.main.outTok) + ' out) | Helpers ' + b.helper.steps + ' steps (' + fmtM(b.helper.inTok) + ' in, ' + fmtK(b.helper.outTok) + ' out)';
}

function printBudgetSummary(root) {
  const now = Date.now();
  const log7d = scanLog7d(root, now);
  console.log('--- Rolling 7d Budget & Repeat-Miss Summary ---');
  console.log('LOG.md (7d): ' + log7d.ag + ' Antigravity, ' + log7d.claude + ' Claude Code');
  if (log7d.repeats.length) {
    for (const r of log7d.repeats.slice(0, 3)) {
      console.log('REPEAT MISS (' + r.count + 'x): ' + r.name + ' -> promote to LEARNINGS.md §8');
    }
  } else {
    console.log('Repeat misses (2+ in 7d): none');
  }
  const ag = scanAntigravityTranscripts(now);
  if (ag) {
    console.log(fmtBucket('Antigravity 24h', ag.w24));
    console.log(fmtBucket('Antigravity 7d ', ag.w7d));
  }
  const cl = scanClaudeTranscripts(now);
  if (cl) {
    console.log(fmtBucket('Claude Code 24h', cl.w24));
    console.log(fmtBucket('Claude Code 7d ', cl.w7d));
  }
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
let dry = false, self = false, budget = false;
for (let i = 0; i < argv.length; i++) {
  if (argv[i] === '--tool') o.tool = argv[++i];
  else if (argv[i] === '--title') o.title = argv[++i];
  else if (argv[i] === '--entry') o.entryPath = argv[++i];
  else if (argv[i] === '--rules') o.rulesPath = argv[++i];
  else if (argv[i] === '--dry') dry = true;
  else if (argv[i] === '--selftest') self = true;
  else if (argv[i] === '--budget') budget = true;
}
if (self) selftest();
else if (budget) { printBudgetSummary(ROOT); process.exit(0); }
else process.exit(run(o, dry).code);

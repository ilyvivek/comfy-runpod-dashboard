#!/usr/bin/env node
// retro_scorecard.js - measures how well a Claude Code chat followed the speed and safety rules.
// Usage: node .claude/tools/retro_scorecard.js [sessionId] [--since <ISO time>] [--json]
//        node .claude/tools/retro_scorecard.js --window <Nh|Nd> [--json]   (usage rollup over a time window)
// Limits (ai-learnings/LEARNINGS.md): main chat > 50 AI turns or > 100k average context; helper > 40 turns or > 100k.
'use strict';
const fs = require('fs');
const path = require('path');
const os = require('os');

const DIR = path.join(os.homedir(), '.claude', 'projects', 'f--Stash-comfy-runpod-dashboard');
const args = process.argv.slice(2);
let sessionId = null, since = null, asJson = false, windowSpec = null;
const MAIN_MAX_STEPS = 50, HELPER_MAX_STEPS = 40, MAX_AVG_CTX = 100000, HELPER_MAX_POLLING = 3;
const POLL_CMD_RE = /\bsleep\b|start-sleep|until /i;
for (let i = 0; i < args.length; i++) {
  if (args[i] === '--since') since = Date.parse(args[++i]);
  else if (args[i] === '--json') asJson = true;
  else if (args[i] === '--window') windowSpec = args[++i];
  else if (!args[i].startsWith('--')) sessionId = args[i];
}

const SHELL = new Set(['Bash', 'PowerShell']);
const READ_TOOLS = new Set(['Read', 'Grep', 'Glob']);
const KILO_RE = /(AGENTS\.md|LESSONS\.md|reference[\\/]rules|\.kilo[\\/]|kilo\.json|token-tracker\.js|finish-retrospective\.js|_verify_rules_size\.js|model-probe\.js|token-usage\.jsonl)/i;
const WRITE_CMD_RE = /(>>?\s*\S|Set-Content|Add-Content|Out-File|\bsed\s+-i|\btee\b|\bmv\b|\bcp\b|\brm\b|Remove-Item|Move-Item|Copy-Item|\bgit\s+(checkout|restore)\b)/i;
const KILO_WRITE_RE = new RegExp('(>>?|Set-Content|Add-Content|Out-File|sed\\s+-i[^|;&\\n]*|\\btee|\\bmv|\\bcp|\\brm|Remove-Item|Move-Item|Copy-Item)\\s+[^|;&\\n]*' + KILO_RE.source, 'i');
const READONLY_CMD_RE = /^\s*(git\s+(status|diff|log|show|branch)|ls|dir|cat|head|tail|wc|grep|rg|find|Get-Content|Get-ChildItem|Select-String|Test-Path|type|echo|pwd)\b/i;

function short(s, n) {
  s = String(s || '').replace(/\s+/g, ' ').trim();
  return s.length > n ? s.slice(0, n - 3) + '...' : s;
}
function fmtSec(s) {
  s = Math.round(s);
  if (s < 60) return s + 's';
  const m = Math.floor(s / 60);
  if (m < 60) return m + 'm ' + (s % 60) + 's';
  return Math.floor(m / 60) + 'h ' + (m % 60) + 'm';
}

function listSessions() {
  return fs.readdirSync(DIR).filter(f => f.endsWith('.jsonl'))
    .map(f => ({ f, t: fs.statSync(path.join(DIR, f)).mtimeMs }))
    .sort((a, b) => b.t - a.t);
}

function readJsonl(file) {
  const out = [];
  let txt = '';
  try { txt = fs.readFileSync(file, 'utf8'); } catch (e) { return out; }
  for (const line of txt.split('\n')) {
    if (!line.trim()) continue;
    try { out.push(JSON.parse(line)); } catch (e) { /* skip */ }
  }
  return out;
}

function analyze(label, file) {
  const entries = readJsonl(file);
  const steps = new Map();      // message.id -> {actions:[{id,name,input,ts}]}
  const order = [];
  const results = new Map();    // tool_use_id -> ts
  const usageById = new Map();  // message.id -> {model, ctx, out}
  let first = null, last = null;
  for (const e of entries) {
    const ts = Date.parse(e && e.timestamp);
    if (!isNaN(ts)) {
      if (since && ts < since) continue;
      if (first === null || ts < first) first = ts;
      if (last === null || ts > last) last = ts;
    } else if (since) continue;
    const content = e && e.message && Array.isArray(e.message.content) ? e.message.content : [];
    if (e.type === 'assistant') {
      const um = e.message && e.message.usage, mdl = e.message && e.message.model;
      if (um && e.message.id && mdl && mdl !== '<synthetic>') {
        usageById.set(e.message.id, { model: String(mdl).replace(/^claude-/, ''),
          ctx: (um.input_tokens || 0) + (um.cache_read_input_tokens || 0) + (um.cache_creation_input_tokens || 0),
          out: um.output_tokens || 0 });
      }
      const mid = (e.message && e.message.id) || e.uuid || ('x' + order.length);
      for (const b of content) {
        if (b && b.type === 'tool_use') {
          if (!steps.has(mid)) { steps.set(mid, { actions: [], ts }); order.push(mid); }
          steps.get(mid).actions.push({ id: b.id, name: b.name, input: b.input || {}, ts });
        }
      }
    } else if (e.type === 'user') {
      for (const b of content) {
        if (b && b.type === 'tool_result' && b.tool_use_id && !isNaN(ts)) results.set(b.tool_use_id, ts);
      }
    }
  }

  const r = {
    label, steps: 0, batched: 0, longestReadStreak: 0, background: 0,
    slow: [], sleeps: [], builds: [], rereads: [], appKills: [], kiloWrites: [],
    addAll: [], commits: 0, harness: [], newCases: [], firstTs: first, lastTs: last, waitSec: 0,
    jobs: { harness: 0, build: 0, appLog: 0, polling: 0 }, usage: {}
  };
  for (const u of usageById.values()) {
    const m = r.usage[u.model] || (r.usage[u.model] = { steps: 0, ctx: 0, out: 0 });
    m.steps++; m.ctx += u.ctx; m.out += u.out;
  }
  const readCount = {};
  let streak = 0;
  for (const mid of order) {
    const st = steps.get(mid);
    r.steps++;
    if (st.actions.length >= 2) r.batched++;
    // read-only single-action streak
    let readOnly = false;
    if (st.actions.length === 1) {
      const a = st.actions[0];
      if (READ_TOOLS.has(a.name)) readOnly = true;
      else if (SHELL.has(a.name)) {
        const c = String(a.input.command || '');
        readOnly = READONLY_CMD_RE.test(c) && !WRITE_CMD_RE.test(c);
      }
    }
    if (readOnly) { streak++; if (streak > r.longestReadStreak) r.longestReadStreak = streak; } else streak = 0;

    for (const a of st.actions) {
      const inp = a.input;
      const cmd = String(inp.command || '').replace(/<<-?\s*['"]?(\w+)['"]?[\s\S]*$/, '');
      const cmdNoQuotes = cmd.replace(/'[^']*'|"[^"]*"/g, '""');
      const isShell = SHELL.has(a.name);
      const rts = results.get(a.id);
      const dur = rts && a.ts ? (rts - a.ts) / 1000 : null;
      const bg = !!inp.run_in_background;
      if (bg) r.background++;
      {
        // Count only real commands and read targets, never text being written (rule files mention these words).
        const js = SHELL.has(a.name) ? String(inp.command || '').toLowerCase() : '';
        const tgt = READ_TOOLS.has(a.name) ? String(inp.file_path || inp.path || '').toLowerCase() : '';
        if (/scripts[\\/]+test[\\/]+run\.py|last-run/.test(js)) r.jobs.harness++;
        if (/build_exe|verify_built_exe/.test(js)) r.jobs.build++;
        if (/dashboard\.log|pod_logs/.test(js + ' ' + tgt)) r.jobs.appLog++;
        if (/\bsleep\b|start-sleep|until /.test(js) || a.name === 'Monitor' || a.name === 'TaskOutput' || a.name === 'ScheduleWakeup') r.jobs.polling++;
      }
      if ((isShell || a.name === 'Agent') && !bg && dur !== null && dur > 60) {
        r.slow.push({ sec: dur, what: short(isShell ? cmd : (inp.description || inp.prompt || 'helper agent'), 60), kind: a.name });
        r.waitSec += dur;
      }
      if (isShell && /(\bsleep\s+[0-9]|Start-Sleep|\btimeout\s+\/t)/i.test(cmd)) {
        r.sleeps.push({ what: short(cmd, 60), sec: dur });
      }
      if (isShell && /(^|[;&|(]\s*|cmd\s+\/+c\s+"?|call\s+|&\s+)\.?[\\/]?(scripts[\\/]+)?build_exe(\.bat)?\b/i.test(cmd)) {
        r.builds.push({ sec: bg ? null : dur, bg, what: short(cmd, 60) });
      }
      if (a.name === 'Read' && inp.file_path) {
        const p = String(inp.file_path).toLowerCase();
        readCount[p] = (readCount[p] || 0) + 1;
      }
      if (isShell && /(^|[;&|]\s*)(taskkill|Stop-Process|kill|pkill)\b/i.test(cmdNoQuotes) && /ComfyRunPodDashboard/i.test(cmd) && !/scripts[\\/]+test[\\/]+run\.py/i.test(cmd)) {
        r.appKills.push(short(cmd, 90));
      }
      if (a.name === 'Edit' || a.name === 'Write' || a.name === 'NotebookEdit') {
        const fp = String(inp.file_path || inp.notebook_path || '');
        if (KILO_RE.test(fp.replace(/\\/g, '/')) || KILO_RE.test(fp)) r.kiloWrites.push(a.name + ' ' + short(fp, 70));
      } else if (isShell && KILO_WRITE_RE.test(cmd)) {
        r.kiloWrites.push('command: ' + short(cmd, 80));
      }
      if (isShell && /git\s+add\s+(-A|--all|\.)(\s|$|;|&)/i.test(cmd)) r.addAll.push(short(cmd, 80));
      if (isShell && /git\s+commit\b/i.test(cmd)) r.commits++;
      if (isShell && /python(\.exe)?"?\s+[^|;&\n]*scripts[\\/]+test[\\/]+run\.py/i.test(cmd)) {
        const m = cmd.match(/run\.py\s*(.*)$/i);
        const cases = m ? short(m[1].replace(/[|&;>].*$/, '').trim(), 60) : '';
        r.harness.push(cases || '(all cases)');
      }
      if (a.name === 'Write' && /scripts[\\/]+test[\\/]+cases[\\/]/i.test(String(inp.file_path || ''))) {
        r.newCases.push(path.basename(String(inp.file_path)));
      }
    }
  }
  for (const p of Object.keys(readCount)) if (readCount[p] >= 3) r.rereads.push({ path: p, count: readCount[p] });
  r.slow.sort((a, b) => b.sec - a.sec);
  return r;
}

function turnsAndAvg(r) {
  const ks = Object.keys(r.usage);
  const turns = ks.reduce((n, k) => n + r.usage[k].steps, 0);
  const ctx = ks.reduce((n, k) => n + r.usage[k].ctx, 0);
  return { turns, avgCtx: turns ? ctx / turns : 0 };
}

function runWindow(spec) {
  const m = String(spec || '').match(/^(\d+)([hd])$/i);
  if (!m) { console.error('Invalid --window (use e.g. 24h or 7d): ' + spec); process.exit(1); }
  const cutoff = Date.now() - parseInt(m[1], 10) * (m[2].toLowerCase() === 'd' ? 86400e3 : 3600e3);
  const seen = new Set();
  const groups = []; // one per chat file
  const scan = (file, sess, isHelper, label) => {
    try { if (fs.statSync(file).mtimeMs < cutoff) return; } catch (e) { return; }
    const g = { sess, isHelper, label, models: {}, turns: 0, ctx: 0, out: 0, prompt: '', polling: 0 };
    for (const e of readJsonl(file)) {
      if (!isHelper && !g.prompt && e.type === 'user' && e.message && typeof e.message.content === 'string') g.prompt = short(e.message.content, 60);
      if (e.type !== 'assistant' || !e.message) continue;
      if (isHelper && Array.isArray(e.message.content)) for (const b of e.message.content) {
        if (b && b.type === 'tool_use' && (['Monitor', 'TaskOutput', 'ScheduleWakeup'].includes(b.name) || (SHELL.has(b.name) && POLL_CMD_RE.test(String((b.input || {}).command || ''))))) g.polling++;
      }
      const um = e.message.usage, mdl = e.message.model, id = e.message.id;
      if (!um || !id || !mdl || mdl === '<synthetic>') continue;
      const ts = Date.parse(e.timestamp);
      if (isNaN(ts) || ts < cutoff || seen.has(id)) continue;
      seen.add(id);
      const ctx = (um.input_tokens || 0) + (um.cache_read_input_tokens || 0) + (um.cache_creation_input_tokens || 0);
      const out = um.output_tokens || 0, k = String(mdl).replace(/^claude-/, '');
      const mm = g.models[k] || (g.models[k] = { turns: 0, ctx: 0, out: 0 });
      mm.turns++; mm.ctx += ctx; mm.out += out; g.turns++; g.ctx += ctx; g.out += out;
    }
    if (g.turns > 0) groups.push(g);
  };
  for (const f of fs.readdirSync(DIR)) {
    if (!f.endsWith('.jsonl')) continue;
    const sess = f.replace(/\.jsonl$/, '');
    scan(path.join(DIR, f), sess, false, 'Main chat');
    const sd = path.join(DIR, sess, 'subagents');
    let sf = [];
    try { sf = fs.readdirSync(sd).filter(x => /^agent-.*\.jsonl$/.test(x)); } catch (e) { /* none */ }
    for (const a of sf) scan(path.join(sd, a), sess, true, 'Helper ' + helperLabel(sd, a));
  }
  const side = { main: { turns: 0, ctx: 0, out: 0, models: {} }, helpers: { turns: 0, ctx: 0, out: 0, models: {} } };
  for (const g of groups) {
    const s = g.isHelper ? side.helpers : side.main;
    s.turns += g.turns; s.ctx += g.ctx; s.out += g.out;
    for (const k of Object.keys(g.models)) {
      const t = s.models[k] || (s.models[k] = { turns: 0, ctx: 0, out: 0 });
      t.turns += g.models[k].turns; t.ctx += g.models[k].ctx; t.out += g.models[k].out;
    }
  }
  const row = g => ({ session: g.sess.slice(0, 8), label: g.label, models: Object.keys(g.models).join(', '), turns: g.turns,
    avgCtx: Math.round(g.ctx / g.turns), totalCtx: g.ctx, prompt: g.prompt, polling: g.polling });
  const top = groups.slice().sort((a, b) => b.ctx - a.ctx).slice(0, 5).map(row);
  const over = groups.filter(g => g.turns > (g.isHelper ? HELPER_MAX_STEPS : MAIN_MAX_STEPS) || g.ctx / g.turns > MAX_AVG_CTX)
    .sort((a, b) => b.turns - a.turns).map(row);
  const pollers = groups.filter(g => g.isHelper && g.polling > HELPER_MAX_POLLING).sort((a, b) => b.polling - a.polling).map(row);
  const tot = { turns: side.main.turns + side.helpers.turns, ctx: side.main.ctx + side.helpers.ctx, out: side.main.out + side.helpers.out };
  if (asJson) { console.log(JSON.stringify({ window: spec, total: tot, main: side.main, helpers: side.helpers, top, overLimits: over, pollingHelpers: pollers }, null, 2)); process.exit(0); }
  const fM = n => (n / 1e6).toFixed(2) + 'M', fK = n => Math.round(n / 1e3) + 'k';
  const out = [];
  out.push('WINDOW SUMMARY (last ' + spec + ')');
  out.push('Total: ' + tot.turns + ' AI turns, ' + fM(tot.ctx) + ' context sent, ' + fK(tot.out) + ' output tokens');
  for (const [name, s] of [['Main chats', side.main], ['Helpers', side.helpers]]) {
    out.push(name + ': ' + s.turns + ' turns, ' + fM(s.ctx) + ' context, ' + fK(s.out) + ' out');
    for (const k of Object.keys(s.models)) out.push('    ' + k + ': ' + s.models[k].turns + ' turns, ' + fM(s.models[k].ctx) + ' context, ' + fK(s.models[k].out) + ' out');
  }
  const line = r => '  - ' + r.session + ' ' + r.label + ' [' + r.models + ']: ' + r.turns + ' turns, avg ' + fK(r.avgCtx) + '/turn, ' + fM(r.totalCtx) + ' context' + (r.prompt ? ' | "' + r.prompt + '"' : '');
  out.push('Top 5 consumers:');
  for (const r of top) out.push(line(r));
  out.push('OVER LIMITS (main > ' + MAIN_MAX_STEPS + ' turns, helper > ' + HELPER_MAX_STEPS + ' turns, or average context > ' + fK(MAX_AVG_CTX) + '):');
  if (!over.length) out.push('  OK: none');
  for (const r of over) out.push(line(r));
  out.push('HELPERS WITH TOO MUCH POLLING (more than ' + HELPER_MAX_POLLING + ' sleep/wait/check calls; use .claude/tools/stall_watch.js):');
  if (!pollers.length) out.push('  OK: none');
  for (const r of pollers) out.push(line(r) + ' | ' + r.polling + ' polling calls');
  console.log(out.join('\n'));
  process.exit(0);
}

function helperLabel(sd, f) {
  const idv = f.replace(/^agent-|\.jsonl$/g, '').slice(0, 6);
  let t = '';
  try { t = JSON.parse(fs.readFileSync(path.join(sd, f.replace(/\.jsonl$/, '.meta.json')), 'utf8')).agentType || ''; } catch (e) { /* no meta */ }
  return (t ? t + ' ' : '') + idv;
}
if (windowSpec !== null) runWindow(windowSpec);

// ---- locate files ----
let sid = sessionId;
if (!sid) {
  const s = listSessions();
  if (!s.length) { console.error('No chat records found in ' + DIR); process.exit(1); }
  sid = s[0].f.replace(/\.jsonl$/, '');
}
const mainFile = path.join(DIR, sid + '.jsonl');
if (!fs.existsSync(mainFile)) { console.error('Chat record not found: ' + mainFile); process.exit(1); }
const subDir = path.join(DIR, sid, 'subagents');
let subFiles = [];
try { subFiles = fs.readdirSync(subDir).filter(f => /^agent-.*\.jsonl$/.test(f)); } catch (e) { /* none */ }

const main = analyze('Main chat', mainFile);
const helpers = subFiles.map(f => analyze('Helper ' + helperLabel(subDir, f), path.join(subDir, f)))
  .filter(h => h.steps > 0);
const all = [main].concat(helpers);

const total = {
  steps: all.reduce((n, r) => n + r.steps, 0),
  batched: all.reduce((n, r) => n + r.batched, 0),
  background: all.reduce((n, r) => n + r.background, 0),
  waitSec: all.reduce((n, r) => n + r.waitSec, 0),
  builds: all.reduce((n, r) => n + r.builds.length, 0),
  commits: all.reduce((n, r) => n + r.commits, 0)
};
const times = all.map(r => r.firstTs).filter(x => x !== null).concat([]);
const ends = all.map(r => r.lastTs).filter(x => x !== null);
const t0 = main.firstTs !== null ? main.firstTs : Math.min.apply(null, times);
const t1 = ends.length ? Math.max.apply(null, ends) : null;
const chatSec = t0 !== null && t1 !== null && isFinite(t0) ? (t1 - t0) / 1000 : 0;

const mainCtx = Object.keys(main.usage).reduce((n, k) => n + main.usage[k].ctx, 0);
const mainUsageSteps = Object.keys(main.usage).reduce((n, k) => n + main.usage[k].steps, 0);
const mainAvgCtx = mainUsageSteps ? mainCtx / mainUsageSteps : 0;
const jobsBad = main.jobs.harness + main.jobs.build + main.jobs.polling > 0;
const logBad = main.jobs.appLog > 10;
const mainTA = turnsAndAvg(main);
const longChat = mainTA.turns > MAIN_MAX_STEPS || mainTA.avgCtx > MAX_AVG_CTX;
const bloatedHelpers = helpers.map(h => Object.assign({ label: h.label }, turnsAndAvg(h)))
  .filter(h => h.turns > HELPER_MAX_STEPS || h.avgCtx > MAX_AVG_CTX);
const pollingHelpers = helpers.filter(h => h.jobs.polling > HELPER_MAX_POLLING).map(h => ({ label: h.label, polling: h.jobs.polling }));
const fmtTok = n => n >= 1e6 ? (n / 1e6).toFixed(2) + 'M' : Math.round(n / 1000) + 'k';

if (asJson) {
  console.log(JSON.stringify({ sessionId: sid, since: since ? new Date(since).toISOString() : null,
    chatSeconds: chatSec, helpers: helpers.length, total,
    mainModelJobs: main.jobs, mainAvgContextPerStep: Math.round(mainAvgCtx), mainTurns: mainTA.turns, mainAvgCtx: Math.round(mainTA.avgCtx), freshChatAdvised: longChat, bloatedHelpers, pollingHelpers,
    usage: { main: main.usage, helpers: helpers.map(h => ({ label: h.label, usage: h.usage })) }, reports: all }, null, 2));
  process.exit(0);
}

// ---- plain-English report ----
const L = [];
const pct = (a, b) => b ? Math.round(100 * a / b) + '%' : '0%';
const iso = t => t ? new Date(t).toISOString().replace('T', ' ').slice(0, 16) + 'Z' : '?';
L.push('SCORECARD for chat ' + sid + (since ? ' (only from ' + iso(since) + ')' : ''));
L.push('Time range: ' + iso(t0) + ' to ' + iso(t1) + ' (' + fmtSec(chatSec) + ' in total). Helpers used: ' + helpers.length + '.');
L.push('');

L.push('1. Steps and batching');
for (const r of all) L.push('   ' + r.label + ': ' + r.steps + ' steps, ' + r.batched + ' batched (' + pct(r.batched, r.steps) + '), longest run of single look-only steps: ' + r.longestReadStreak);
L.push('   Total: ' + total.steps + ' steps, ' + total.batched + ' batched (' + pct(total.batched, total.steps) + ').');
const streakBad = all.filter(r => r.longestReadStreak >= 4);
L.push('   ' + (streakBad.length ? 'CHECK: ' + streakBad.map(r => r.label + ' ran ' + r.longestReadStreak + ' look-only steps in a row; they could have been one step').join('; ') : 'OK: no long run of look-only steps.'));

L.push('2. Background use');
L.push('   Commands run in the background: ' + total.background + '.');
const slowAll = [];
for (const r of all) for (const s of r.slow) slowAll.push(Object.assign({ who: r.label }, s));
slowAll.sort((a, b) => b.sec - a.sec);
const sleepAll = [];
for (const r of all) for (const s of r.sleeps) sleepAll.push(Object.assign({ who: r.label }, s));
if (slowAll.length) {
  L.push('   CHECK: waited in the foreground over 60s, ' + slowAll.length + ' time(s):');
  for (const s of slowAll.slice(0, 6)) L.push('     - ' + fmtSec(s.sec) + ' (' + s.who + '): ' + s.what);
  if (slowAll.length > 6) L.push('     ...and ' + (slowAll.length - 6) + ' more');
} else L.push('   OK: no foreground wait over 60s.');
if (sleepAll.length) {
  L.push('   CHECK: ' + sleepAll.length + ' sleep/wait command(s):');
  for (const s of sleepAll.slice(0, 4)) L.push('     - (' + s.who + ') ' + s.what);
}

L.push('3. Builds');
const buildAll = [];
for (const r of all) for (const b of r.builds) buildAll.push(Object.assign({ who: r.label }, b));
if (!buildAll.length) L.push('   OK: no builds started.');
else {
  L.push('   ' + (buildAll.length > 1 ? 'CHECK: ' : '') + buildAll.length + ' build command(s):');
  for (const b of buildAll.slice(0, 5)) L.push('     - (' + b.who + ') ' + (b.bg ? 'ran in background' : (b.sec !== null ? 'took ' + fmtSec(b.sec) : 'time unknown')) + ': ' + b.what);
}

L.push('4. Re-reading files');
const rr = [];
for (const r of all) for (const x of r.rereads) rr.push(Object.assign({ who: r.label }, x));
if (!rr.length) L.push('   OK: no file read 3 or more times.');
else { L.push('   CHECK: files read 3+ times:'); for (const x of rr.slice(0, 6)) L.push('     - ' + x.count + 'x (' + x.who + '): ' + short(x.path, 70)); }

L.push('5. App left alone');
const kills = [];
for (const r of all) for (const k of r.appKills) kills.push(r.label + ': ' + k);
if (!kills.length) L.push('   OK: nothing closed or killed the app.');
else { L.push('   CHECK: ' + kills.length + ' command(s) that close the app:'); for (const k of kills.slice(0, 4)) L.push('     - ' + k); }

L.push('6. Protected Kilo files');
const kw = [];
for (const r of all) for (const k of r.kiloWrites) kw.push(r.label + ': ' + k);
if (!kw.length) L.push('   OK: none of the protected files were written to.');
else { L.push('   CHECK: ' + kw.length + ' write(s) to protected files:'); for (const k of kw.slice(0, 5)) L.push('     - ' + k); }

L.push('7. Commits');
const aa = [];
for (const r of all) for (const k of r.addAll) aa.push(r.label + ': ' + k);
L.push('   ' + total.commits + ' commit command(s). ' + (aa.length ? 'CHECK: add-everything command found: ' + aa.slice(0, 3).join(' | ') : 'OK: no add-everything command.'));

L.push('8. Test harness');
const hs = [], nc = [];
for (const r of all) { for (const h of r.harness) hs.push(r.label + ': ' + h); for (const c of r.newCases) nc.push(c); }
if (!hs.length && !nc.length) L.push('   OK: no harness runs and no new test cases.');
else {
  if (hs.length) L.push('   Harness runs (' + hs.length + '): ' + hs.slice(0, 5).join(' | '));
  if (nc.length) L.push('   New test case files: ' + nc.slice(0, 8).join(', '));
  L.push('   (Scope is for the main session to judge.)');
}

L.push('9. Time');
L.push('   Chat length ' + fmtSec(chatSec) + '; waited in the foreground (over 60s each): ' + fmtSec(total.waitSec) + '.');

L.push('');
L.push('10. Usage (limits)');
for (const r of all) {
  const ks = Object.keys(r.usage);
  if (!ks.length) continue;
  for (const k of ks) { const u = r.usage[k]; L.push('   ' + r.label + ' [' + k + ']: ' + u.steps + ' API steps, context sent ' + fmtTok(u.ctx) + ', output ' + fmtTok(u.out) + ', average context per step ' + fmtTok(u.ctx / u.steps) + '.'); }
}
L.push('11. Main-model jobs a helper should do');
L.push('   Main chat tool calls: harness ' + main.jobs.harness + ', build ' + main.jobs.build + ', app-log reads ' + main.jobs.appLog + ', polling/waiting ' + main.jobs.polling + '.');
if (jobsBad) L.push('   CHECK: harness/build/polling ran in the main chat; these should run in a helper.');
if (logBad) L.push('   CHECK: ' + main.jobs.appLog + ' app-log reads in the main chat (over 10); a helper should read logs.');
if (longChat) L.push('   CHECK: main chat ran ' + mainTA.turns + ' AI turns at ' + fmtTok(mainTA.avgCtx) + ' average context (limit ' + MAIN_MAX_STEPS + ' turns / ' + fmtTok(MAX_AVG_CTX) + ') - start a fresh chat sooner.');
for (const h of bloatedHelpers) L.push('   CHECK: ' + h.label + ' ran ' + h.turns + ' turns at ' + fmtTok(h.avgCtx) + ' average context (limit ' + HELPER_MAX_STEPS + ' turns / ' + fmtTok(MAX_AVG_CTX) + ') - start a fresh helper with a hand-off summary sooner.');
for (const h of pollingHelpers) L.push('   CHECK: ' + h.label + ' ran ' + h.polling + ' sleep/wait/check calls (limit ' + HELPER_MAX_POLLING + ') - use one background stall watcher (.claude/tools/stall_watch.js) instead of repeated checks.');
L.push('');
L.push('BIGGEST SPEED OPPORTUNITIES');
L.push('   1. Foreground waits: ' + (slowAll.length ? fmtSec(total.waitSec) + ' over ' + slowAll.length + ' action(s); the longest was ' + fmtSec(slowAll[0].sec) + ' (' + slowAll[0].what + ').' : 'none over 60s.'));
const worst = all.slice().sort((a, b) => b.longestReadStreak - a.longestReadStreak)[0];
L.push('   2. Longest run of look-only single steps: ' + worst.longestReadStreak + ' (' + worst.label + '); batching them would save steps.');
L.push('   3. Only ' + pct(total.batched, total.steps) + ' of steps were batched; ' + (total.steps - total.batched) + ' steps did one thing at a time.');
if (jobsBad || logBad) L.push('   4. Main-model jobs a helper should do: harness ' + main.jobs.harness + ', build ' + main.jobs.build + ', polling ' + main.jobs.polling + ', app-log reads ' + main.jobs.appLog + '.');
if (longChat) L.push('   5. Chat too long: start a fresh chat sooner (' + mainTA.turns + ' AI turns, average context ' + fmtTok(mainTA.avgCtx) + '/turn).');
if (bloatedHelpers.length) L.push('   6. Helper too long: ' + bloatedHelpers.map(h => h.label + ' (' + h.turns + ' turns, ' + fmtTok(h.avgCtx) + ' avg)').join('; ') + '; start a fresh helper with a hand-off summary sooner.');
if (pollingHelpers.length) L.push('   7. Helper polling: ' + pollingHelpers.map(h => h.label + ' (' + h.polling + ' calls)').join('; ') + '; use one background stall watcher (.claude/tools/stall_watch.js) instead.');
console.log(L.join('\n'));

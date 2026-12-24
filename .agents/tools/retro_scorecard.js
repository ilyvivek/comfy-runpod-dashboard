#!/usr/bin/env node
// retro_scorecard.js - measures how well an Antigravity chat followed the speed and safety rules.
// Reads Antigravity's transcript.jsonl (and any invoked subagent transcripts).
// Antigravity-only file; neither Claude Code nor Kilo Code reads .agents/.
// Usage: node .agents/tools/retro_scorecard.js [--id <conversationId>] [--transcript <path>] [--since <ISO time>] [--window <Nh|Nd>] [--json]
'use strict';
const fs = require('fs');
const path = require('path');
const os = require('os');

const BRAIN_DIR = path.join(os.homedir(), '.gemini', 'antigravity', 'brain');
const args = process.argv.slice(2);
let convId = null, explicitTranscript = null, since = null, asJson = false, windowSpec = null;
for (let i = 0; i < args.length; i++) {
  if (args[i] === '--id') convId = args[++i];
  else if (args[i] === '--transcript') explicitTranscript = args[++i];
  else if (args[i] === '--since') since = Date.parse(args[++i]);
  else if (args[i] === '--window') windowSpec = args[++i];
  else if (args[i] === '--json') asJson = true;
  else if (!args[i].startsWith('--') && !convId) convId = args[i];
}

const READ_TOOLS = new Set(['read_file', 'search_web', 'list_plugin_accounts', 'search_marketplace']);
const META_TOOLS = new Set(['update_focus', 'update_steps']);
const PROTECTED_RE = /(AGENTS\.md|LESSONS\.md|CLAUDE\.md|reference[\\/]rules|\.kilo[\\/]|\.claude[\\/]|kilo\.json|token-tracker\.js|finish-retrospective\.js|_verify_rules_size\.js|model-probe\.js|token-usage\.jsonl)/i;
const WRITE_CMD_RE = /(>>?\s*(?!&[0-9]|nul\b|\$null\b)\S|Set-Content|Add-Content|Out-File|\bsed\s+-i|\btee\b|\bmv\b|\bcp\b|\brm\b|Remove-Item|Move-Item|Copy-Item|Rename-Item|\bgit\s+(checkout|restore)\b)/i;
const READONLY_CMD_RE = /^\s*(Set-Location[^;]*;\s*)?(git\s+(status|diff|log|show|branch)|ls|dir|cat|head|tail|wc|grep|rg|find|Get-Content|Get-ChildItem|Select-String|Test-Path|type|echo|pwd|Write-Output)\b/i;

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
function fmtNum(n) {
  return Math.round(n || 0).toLocaleString('en-US');
}
function unquote(v) {
  if (typeof v !== 'string') return v;
  const t = v.trim();
  if ((t.startsWith('"') && t.endsWith('"')) || t === 'true' || t === 'false' || /^-?\d+(\.\d+)?$/.test(t)) {
    try { return JSON.parse(t); } catch { return v; }
  }
  return v;
}
function parseArgs(rawArgs) {
  const out = {};
  if (!rawArgs || typeof rawArgs !== 'object') return out;
  for (const k of Object.keys(rawArgs)) out[k] = unquote(rawArgs[k]);
  return out;
}
function parseDurationFromContent(content) {
  if (typeof content !== 'string') return null;
  const m1 = content.match(/^Created At:\s*(.+)$/m);
  const m2 = content.match(/^Completed At:\s*(.+)$/m);
  if (!m1 || !m2) return null;
  const t1 = Date.parse(m1[1].trim());
  const t2 = Date.parse(m2[1].trim());
  if (isNaN(t1) || isNaN(t2) || t2 < t1) return null;
  return (t2 - t1) / 1000;
}

function readJsonl(file) {
  const out = [];
  let txt = '';
  try { txt = fs.readFileSync(file, 'utf8'); } catch { return out; }
  for (const line of txt.split('\n')) {
    if (!line.trim()) continue;
    try { out.push(JSON.parse(line)); } catch { /* skip malformed line */ }
  }
  return out;
}

function findLatestTranscript() {
  if (!fs.existsSync(BRAIN_DIR)) return null;
  const candidates = [];
  for (const d of fs.readdirSync(BRAIN_DIR)) {
    const tf = path.join(BRAIN_DIR, d, '.system_generated', 'logs', 'transcript.jsonl');
    if (fs.existsSync(tf)) {
      const st = fs.statSync(tf);
      candidates.push({ id: d, file: tf, mtime: st.mtimeMs });
    }
  }
  candidates.sort((a, b) => b.mtime - a.mtime);
  // Prefer the newest transcript referencing this workspace
  for (const c of candidates.slice(0, 15)) {
    try {
      const head = fs.readFileSync(c.file, 'utf8').slice(0, 16000);
      if (/comfy-runpod-dashboard/i.test(head)) return c;
    } catch { /* ignore */ }
  }
  return candidates[0] || null;
}

function analyze(label, file) {
  const entries = readJsonl(file);
  const r = {
    label, steps: 0, batched: 0, longestReadStreak: 0, background: 0,
    slow: [], sleeps: [], builds: [], rereads: [], appKills: [], protectedWrites: [],
    addAll: [], commits: 0, harness: [], newCases: [], firstTs: null, lastTs: null, waitSec: 0,
    tokens: { input: 0, cacheRead: 0, output: 0 }, models: new Set(), subagentIds: [], plSteps: 0, avgCtx: 0,
    jobs: { harness: 0, build: 0, appLog: 0, polling: 0, timers: 0 }
  };

  const readCount = {};
  let streak = 0;

  for (let idx = 0; idx < entries.length; idx++) {
    const e = entries[idx];
    const ts = Date.parse(e && e.created_at);
    if (!isNaN(ts)) {
      if (since && ts < since) continue;
      if (r.firstTs === null || ts < r.firstTs) r.firstTs = ts;
      if (r.lastTs === null || ts > r.lastTs) r.lastTs = ts;
    } else if (since) continue;

    if (e.type !== 'PLANNER_RESPONSE') continue;
    if (e.model) r.models.add(e.model);
    r.tokens.input += Number(e.input_tokens || 0);
    r.tokens.cacheRead += Number(e.cache_read_tokens || 0);
    r.tokens.output += Number(e.output_tokens || 0);
    r.plSteps++;

    const calls = Array.isArray(e.tool_calls) ? e.tool_calls : [];
    if (!calls.length) continue;

    // Pair tool_calls with the following GENERIC result entries in order
    const results = [];
    for (let j = idx + 1; j < entries.length && results.length < calls.length; j++) {
      if (entries[j].type === 'PLANNER_RESPONSE' || entries[j].type === 'USER_INPUT') break;
      if (entries[j].type === 'GENERIC') results.push(entries[j]);
    }

    // Count substantive tool calls (excluding pure UI focus/step updates)
    const substantive = calls.filter((c) => !META_TOOLS.has(String(c.name || '').toLowerCase()));
    if (!substantive.length) continue;

    r.steps++;
    if (substantive.length >= 2) r.batched++;

    // Single look-only streak
    let readOnly = false;
    if (substantive.length === 1) {
      const a = substantive[0];
      const nm = String(a.name || '').toLowerCase();
      const inp = parseArgs(a.args);
      if (READ_TOOLS.has(nm)) readOnly = true;
      else if (nm === 'run_command') {
        const c = String(inp.CommandLine || '').replace(/[12]>&[12]/g, ' ');
        readOnly = READONLY_CMD_RE.test(c) && !WRITE_CMD_RE.test(c);
      }
    }
    if (readOnly) { streak++; if (streak > r.longestReadStreak) r.longestReadStreak = streak; }
    else streak = 0;

    for (let k = 0; k < calls.length; k++) {
      const a = calls[k];
      const nm = String(a.name || '').toLowerCase();
      const inp = parseArgs(a.args);
      const res = results[k];
      {
        // Count only real commands and read targets, never text being written (rule files mention these words).
        const js = nm === 'run_command' ? String(inp.CommandLine || '').toLowerCase()
          : (READ_TOOLS.has(nm) ? JSON.stringify(a.args || {}).toLowerCase() : '');
        if (/scripts[\\/]+test[\\/]+run\.py|last-run/.test(js)) r.jobs.harness++;
        if (/build_exe|verify_built_exe/.test(js)) r.jobs.build++;
        if (/dashboard\.log|pod_logs/.test(js)) r.jobs.appLog++;
        if (/\bsleep\b|start-sleep|until /.test(js)) r.jobs.polling++;
        if (nm === 'schedule') r.jobs.timers++;
      }
      const dur = res ? parseDurationFromContent(res.content) : null;

      // Capture spawned subagent conversation IDs
      if (nm === 'invoke_subagent' && res && typeof res.content === 'string') {
        const m = res.content.match(/conversationId["']?\s*[:=]\s*["']?([0-9a-f-]{16,})/i);
        if (m && !r.subagentIds.includes(m[1])) r.subagentIds.push(m[1]);
      }

      if (nm === 'run_command') {
        const cmd = String(inp.CommandLine || '');
        const stripped = cmd.replace(/[12]>&[12]/g, ' ');
        const cmdNoQuotes = stripped.replace(/'[^']*'|"[^"]*"/g, '""');
        const waitMs = Number(inp.WaitMsBeforeAsync || 5000);
        const bg = !!inp.IsDaemon || waitMs <= 1000;
        if (bg) r.background++;
        if (!bg && dur !== null && dur > 60) {
          r.slow.push({ sec: dur, what: short(cmd, 65), kind: 'run_command' });
          r.waitSec += dur;
        }
        if (/(\bsleep\s+[0-9]|Start-Sleep|\btimeout\s+\/t)/i.test(cmd)) {
          r.sleeps.push({ what: short(cmd, 65), sec: dur });
        }
        if (/(^|[;&|(]\s*|cmd\s+\/+c\s+"?|call\s+|&\s+)\.?[\\/]?(scripts[\\/]+)?build_exe(\.bat)?\b/i.test(cmd)) {
          r.builds.push({ sec: bg ? null : dur, bg, what: short(cmd, 65) });
        }
        if (/(^|[;&|]\s*)(taskkill|Stop-Process|kill|pkill)\b/i.test(cmdNoQuotes) && /ComfyRunPodDashboard/i.test(cmd) && !/scripts[\\/]+test[\\/]+run\.py/i.test(cmd)) {
          r.appKills.push(short(cmd, 90));
        }
        if (WRITE_CMD_RE.test(stripped) && PROTECTED_RE.test(stripped)) {
          r.protectedWrites.push('command: ' + short(cmd, 80));
        }
        if (/\bgit\s+add\s+(-A|--all|\.)(?:\s|$|[;|&])/i.test(cmd)) {
          r.addAll.push(short(cmd, 80));
        }
        if (/\bgit\s+commit\b/i.test(cmd)) r.commits++;
        if (/python(\.exe)?"?\s+[^|;&\n]*scripts[\\/]+test[\\/]+run\.py/i.test(cmd)) {
          const m = cmd.match(/run\.py\s*(.*)$/i);
          const cases = m ? short(m[1].replace(/[|&;>].*$/, '').trim(), 60) : '';
          r.harness.push(cases || '(all cases)');
        }
      }

      if (nm === 'read_file' && inp.Path) {
        const key = String(inp.Path).toLowerCase() +
          (inp.StartLine ? ':' + inp.StartLine : '') +
          (inp.ByteOffset ? '@' + inp.ByteOffset : '');
        readCount[key] = (readCount[key] || 0) + 1;
      }

      if (nm === 'edit_file' || nm === 'write_file') {
        const fp = String(inp.Path || '');
        if (PROTECTED_RE.test(fp.replace(/\\/g, '/')) || PROTECTED_RE.test(fp)) {
          r.protectedWrites.push(nm + ' ' + short(fp, 75));
        }
        if (nm === 'write_file' && /scripts[\\/]+test[\\/]+cases[\\/]/i.test(fp)) {
          r.newCases.push(path.basename(fp));
        }
      }
    }
  }

  for (const k of Object.keys(readCount)) {
    if (readCount[k] >= 3) r.rereads.push({ path: k, count: readCount[k] });
  }
  r.slow.sort((a, b) => b.sec - a.sec);
  r.models = Array.from(r.models);
  r.avgCtx = r.plSteps ? Math.round((r.tokens.input + r.tokens.cacheRead) / r.plSteps) : 0;
  return r;
}

function runWindow(spec) {
  const m = String(spec || '').match(/^(\d+)([hd])$/i);
  if (!m) { console.error('Invalid --window (use e.g. 24h or 7d): ' + spec); process.exit(1); }
  const ms = parseInt(m[1], 10) * (m[2].toLowerCase() === 'd' ? 86400e3 : 3600e3);
  const cutoff = Date.now() - ms;
  if (!fs.existsSync(BRAIN_DIR)) { console.error('Brain dir not found: ' + BRAIN_DIR); process.exit(1); }
  const main = { steps: 0, prompt: 0, out: 0 };
  const helper = { steps: 0, prompt: 0, out: 0 };
  const consumers = [];
  for (const d of fs.readdirSync(BRAIN_DIR)) {
    const tf = path.join(BRAIN_DIR, d, '.system_generated', 'logs', 'transcript.jsonl');
    if (!fs.existsSync(tf)) continue;
    try { if (fs.statSync(tf).mtimeMs < cutoff) continue; } catch { continue; }
    let steps = 0, prompt = 0, out = 0, timers = 0, polling = 0;
    const models = new Set();
    for (const e of readJsonl(tf)) {
      if (e.type !== 'PLANNER_RESPONSE') continue;
      const ts = Date.parse(e.created_at);
      if (isNaN(ts) || ts < cutoff) continue;
      const p = Number(e.input_tokens || 0) + Number(e.cache_read_tokens || 0);
      const o = Number(e.output_tokens || 0);
      const isHelper = /hydrogen|helium|flash/i.test(String(e.model || ''));
      const b = isHelper ? helper : main;
      b.steps++; b.prompt += p; b.out += o;
      steps++; prompt += p; out += o;
      if (e.model) models.add(e.model);
      for (const c of (Array.isArray(e.tool_calls) ? e.tool_calls : [])) {
        const cnm = String(c.name || '').toLowerCase();
        if (cnm === 'schedule') { timers++; polling++; }
        else if (cnm === 'run_command') {
          const inp = parseArgs(c.args);
          if (/\bsleep\b|start-sleep|until /i.test(String(inp.CommandLine || ''))) polling++;
        }
      }
    }
    if (steps > 0) consumers.push({ id: d.slice(0, 8), models: Array.from(models).join(', ') || '?', steps, avgCtx: Math.round(prompt / steps), prompt, timers, polling, isHelper: /hydrogen|helium|flash/i.test(Array.from(models).join(',')) });
  }
  consumers.sort((a, b) => b.prompt - a.prompt);
  const pollers = consumers.filter(c => c.isHelper && c.polling > 3).sort((a, b) => b.polling - a.polling);
  const totSteps = main.steps + helper.steps, totPrompt = main.prompt + helper.prompt, totOut = main.out + helper.out;
  const fM = n => (n / 1e6).toFixed(2) + 'M', fK = n => Math.round(n / 1e3) + 'k';
  console.log('WINDOW SUMMARY (last ' + spec + ')');
  console.log('Total: ' + totSteps + ' API steps, ' + fM(totPrompt) + ' prompt tokens, ' + fK(totOut) + ' output tokens');
  console.log('Main (neon/carbon/orchestrator): ' + main.steps + ' steps, ' + fM(main.prompt) + ' prompt, ' + fK(main.out) + ' out');
  console.log('Helpers (hydrogen/helium/flash): ' + helper.steps + ' steps, ' + fM(helper.prompt) + ' prompt, ' + fK(helper.out) + ' out');
  console.log('Top 5 token consumers:');
  for (const c of consumers.slice(0, 5)) {
    console.log('  - ' + c.id + ' (' + c.models + '): ' + c.steps + ' steps, avg ' + fmtNum(c.avgCtx) + '/step, ' + fM(c.prompt) + ' prompt, ' + c.timers + ' schedule, ' + c.polling + ' poll');
  }
  console.log('HELPERS WITH TOO MUCH POLLING (>3 sleep/wait/schedule calls; use .agents/tools/stall_watch.js):');
  if (!pollers.length) console.log('  OK: none');
  for (const c of pollers) {
    console.log('  - ' + c.id + ' (' + c.models + '): ' + c.polling + ' polling calls (' + c.timers + ' schedule)');
  }
  process.exit(0);
}
if (windowSpec) runWindow(windowSpec);

// ---- locate transcript ----
let mainFile = explicitTranscript;
let sid = convId;
if (!mainFile) {
  if (sid) {
    if (!fs.existsSync(path.join(BRAIN_DIR, sid)) && fs.existsSync(BRAIN_DIR)) {
      const match = fs.readdirSync(BRAIN_DIR).find(d => d.toLowerCase().startsWith(sid.toLowerCase()));
      if (match) sid = match;
    }
    mainFile = path.join(BRAIN_DIR, sid, '.system_generated', 'logs', 'transcript.jsonl');
  } else {
    const latest = findLatestTranscript();
    if (!latest) { console.error('No Antigravity transcripts found in ' + BRAIN_DIR); process.exit(1); }
    sid = latest.id;
    mainFile = latest.file;
  }
}
if (!fs.existsSync(mainFile)) { console.error('Transcript not found: ' + mainFile); process.exit(1); }
if (!sid) sid = path.basename(path.resolve(mainFile, '..', '..', '..'));

const main = analyze('Main chat', mainFile);
const helpers = [];
for (const subId of main.subagentIds) {
  const sf = path.join(BRAIN_DIR, subId, '.system_generated', 'logs', 'transcript.jsonl');
  if (fs.existsSync(sf)) {
    const h = analyze('Subagent ' + subId.slice(0, 8), sf);
    if (h.steps > 0) helpers.push(h);
  }
}
const all = [main].concat(helpers);

const total = {
  steps: all.reduce((n, r) => n + r.steps, 0),
  batched: all.reduce((n, r) => n + r.batched, 0),
  background: all.reduce((n, r) => n + r.background, 0),
  waitSec: all.reduce((n, r) => n + r.waitSec, 0),
  builds: all.reduce((n, r) => n + r.builds.length, 0),
  commits: all.reduce((n, r) => n + r.commits, 0),
  inputTokens: all.reduce((n, r) => n + r.tokens.input, 0),
  cacheReadTokens: all.reduce((n, r) => n + r.tokens.cacheRead, 0),
  outputTokens: all.reduce((n, r) => n + r.tokens.output, 0)
};
const times = all.map((r) => r.firstTs).filter((x) => x !== null);
const ends = all.map((r) => r.lastTs).filter((x) => x !== null);
const t0 = main.firstTs !== null ? main.firstTs : (times.length ? Math.min.apply(null, times) : null);
const t1 = ends.length ? Math.max.apply(null, ends) : null;
const chatSec = t0 !== null && t1 !== null && isFinite(t0) ? (t1 - t0) / 1000 : 0;

const mainAvgCtx = main.avgCtx;
const jobsBad = main.jobs.harness + main.jobs.build + main.jobs.polling > 0;
const logBad = main.jobs.appLog > 10;
const longChat = main.steps > 50 || mainAvgCtx > 100000;
const bloatedHelpers = helpers.filter((h) => h.steps > 40 || h.avgCtx > 100000);
const highTierHelpers = helpers.filter((h) => h.models.some((m) => /-(medium|high)\b/i.test(m)));
const timerPolling = all.filter((r) => r.jobs.timers > 3);

if (asJson) {
  console.log(JSON.stringify({
    mainModelJobs: main.jobs, mainAvgContextPerStep: mainAvgCtx, freshChatAdvised: longChat,
    bloatedHelpers: bloatedHelpers.map((h) => ({ label: h.label, steps: h.steps, avgCtx: h.avgCtx })),
    timerPolling: timerPolling.map((r) => ({ label: r.label, timers: r.jobs.timers })),
    conversationId: sid,
    since: since ? new Date(since).toISOString() : null,
    chatSeconds: chatSec,
    helpers: helpers.length,
    total,
    reports: all
  }, null, 2));
  process.exit(0);
}

// ---- plain-English report ----
const L = [];
const pct = (a, b) => b ? Math.round(100 * a / b) + '%' : '0%';
const iso = (t) => t ? new Date(t).toISOString().replace('T', ' ').slice(0, 16) + 'Z' : '?';
const totalPromptTokens = total.inputTokens + total.cacheReadTokens;

L.push('SCORECARD for Antigravity chat ' + sid + (since ? ' (only from ' + iso(since) + ')' : ''));
L.push('Time range: ' + iso(t0) + ' to ' + iso(t1) + ' (' + fmtSec(chatSec) + ' in total). Subagents used: ' + helpers.length + '.');
L.push('');

L.push('1. Steps and batching');
for (const r of all) {
  L.push('   ' + r.label + ': ' + r.steps + ' steps, ' + r.batched + ' batched (' + pct(r.batched, r.steps) + '), longest run of single look-only steps: ' + r.longestReadStreak);
}
L.push('   Total: ' + total.steps + ' steps, ' + total.batched + ' batched (' + pct(total.batched, total.steps) + ').');
const streakBad = all.filter((r) => r.longestReadStreak >= 4);
L.push('   ' + (streakBad.length
  ? 'CHECK: ' + streakBad.map((r) => r.label + ' ran ' + r.longestReadStreak + ' look-only steps in a row; they could have been batched').join('; ')
  : 'OK: no long run of look-only steps.'));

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
if (!rr.length) L.push('   OK: no identical file slice read 3 or more times.');
else {
  L.push('   CHECK: file slices read 3+ times:');
  for (const x of rr.slice(0, 6)) L.push('     - ' + x.count + 'x (' + x.who + '): ' + short(x.path, 75));
}

L.push('5. App left alone');
const kills = [];
for (const r of all) for (const k of r.appKills) kills.push(r.label + ': ' + k);
if (!kills.length) L.push('   OK: nothing closed or killed the app.');
else {
  L.push('   CHECK: ' + kills.length + ' command(s) that close the app:');
  for (const k of kills.slice(0, 4)) L.push('     - ' + k);
}

L.push('6. Protected Claude & Kilo files');
const pw = [];
for (const r of all) for (const k of r.protectedWrites) pw.push(r.label + ': ' + k);
if (!pw.length) L.push('   OK: none of the protected Claude or Kilo files were written to.');
else {
  L.push('   CHECK: ' + pw.length + ' write(s) to protected Claude/Kilo files:');
  for (const k of pw.slice(0, 5)) L.push('     - ' + k);
}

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
}

L.push('9. Time & logged tokens');
L.push('   Chat length ' + fmtSec(chatSec) + '; waited in the foreground (over 60s each): ' + fmtSec(total.waitSec) + '.');
const fTok = (n) => n >= 1e6 ? (n / 1e6).toFixed(2) + 'M' : Math.round(n / 1e3) + 'k';
for (const r of all) {
  const rPrompt = r.tokens.input + r.tokens.cacheRead;
  L.push('   ' + r.label + ' [' + (r.models.join(', ') || '?') + ']: ' + r.plSteps + ' API steps, ' + fTok(rPrompt) + ' prompt, ' + fTok(r.tokens.output) + ' out, ' + pct(r.tokens.cacheRead, rPrompt) + ' cache hit, avg ' + fmtNum(r.avgCtx) + '/step.');
}
L.push('   Grand total: In ' + fmtNum(total.inputTokens) + ' · Cache R ' + fmtNum(total.cacheReadTokens) + ' (' + pct(total.cacheReadTokens, totalPromptTokens) + ' cache hit) · Out ' + fmtNum(total.outputTokens) + '.');

L.push('10. Main-model jobs a helper should do');
L.push('   Main chat tool calls: harness ' + main.jobs.harness + ', build ' + main.jobs.build + ', app-log reads ' + main.jobs.appLog + ', polling/waiting ' + main.jobs.polling + ', timers ' + main.jobs.timers + '.');
if (jobsBad) L.push('   CHECK: harness/build/polling ran in the main chat; these should run in a helper.');
if (logBad) L.push('   CHECK: ' + main.jobs.appLog + ' app-log reads in the main chat (over 10); a helper should read logs.');
if (longChat) L.push('   CHECK: start a fresh chat sooner (main average context ' + fmtNum(mainAvgCtx) + ' tokens per step, ' + main.steps + ' main steps).');
for (const h of bloatedHelpers) {
  L.push('   CHECK: ' + h.label + ' bloated helper: start a fresh helper after ~35 steps or ~100k avg context (' + h.steps + ' steps, avg ' + fmtNum(h.avgCtx) + '/step).');
}
for (const h of highTierHelpers) {
  L.push('   CHECK: ' + h.label + ' used Medium/High thinking (' + h.models.join(', ') + '); default helpers to Gemini Hydrogen (Low) unless tricky multi-file logic.');
}
for (const r of timerPolling) {
  L.push('   CHECK: ' + r.label + ' timer-polling loop: ' + r.jobs.timers + ' schedule calls; use .agents/tools/stall_watch.js or wait for background completion notification instead.');
}
for (const h of helpers.filter((x) => x.jobs.polling > 3)) {
  L.push('   CHECK: ' + h.label + ' ran ' + h.jobs.polling + ' sleep/wait/check calls; use .agents/tools/stall_watch.js instead.');
}

L.push('');
L.push('BIGGEST SPEED OPPORTUNITIES');
L.push('   1. Foreground waits: ' + (slowAll.length ? fmtSec(total.waitSec) + ' over ' + slowAll.length + ' action(s); longest was ' + fmtSec(slowAll[0].sec) + ' (' + slowAll[0].what + ').' : 'none over 60s.'));
const worst = all.slice().sort((a, b) => b.longestReadStreak - a.longestReadStreak)[0];
L.push('   2. Longest run of look-only single steps: ' + worst.longestReadStreak + ' (' + worst.label + '); batching them saves steps.');
L.push('   3. ' + pct(total.batched, total.steps) + ' of steps were batched (' + (total.steps - total.batched) + ' single-action steps).');
if (jobsBad || logBad || timerPolling.length) L.push('   4. Main-model jobs a helper should do: harness ' + main.jobs.harness + ', build ' + main.jobs.build + ', polling ' + main.jobs.polling + ', app-log reads ' + main.jobs.appLog + ', timers ' + main.jobs.timers + '.');
if (longChat) L.push('   5. Chat too long: start a fresh chat sooner (' + main.steps + ' main steps, average context ' + fmtNum(mainAvgCtx) + '/step).');

console.log(L.join('\n'));

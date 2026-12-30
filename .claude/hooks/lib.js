// lib.js - shared helpers for the Claude Code hooks in this folder.
// Ported from the Antigravity hooks in .agents/hooks/ (Claude-only copy; edit that side separately).
'use strict';
const fs = require('fs');
const path = require('path');

const REPO_ROOT = path.resolve(__dirname, '..', '..');
const STATE_DIR = process.env.CRD_HOOK_STATE_DIR || path.join(REPO_ROOT, '.claude', 'state');

function readInput() {
  try { return JSON.parse(fs.readFileSync(0, 'utf8')) || {}; } catch (e) { return {}; }
}
function emit(obj) { process.stdout.write(JSON.stringify(obj) + '\n'); }
function safeName(s) { return String(s || 'default').replace(/[^\w.-]/g, '_').slice(0, 120); }
function loadState(name) {
  try { return JSON.parse(fs.readFileSync(path.join(STATE_DIR, safeName(name) + '.json'), 'utf8')) || {}; } catch (e) { return {}; }
}
function saveState(name, data) {
  try {
    fs.mkdirSync(STATE_DIR, { recursive: true });
    fs.writeFileSync(path.join(STATE_DIR, safeName(name) + '.json'), JSON.stringify(data), 'utf8');
  } catch (e) { /* state is best effort */ }
}

// ---- transcripts ----
function transcriptLines(tp) {
  if (!tp || !fs.existsSync(tp)) return [];
  return fs.readFileSync(tp, 'utf8').split('\n');
}

// One AI step = one unique assistant message id. context = everything re-sent on that step.
function transcriptStats(tp, includeSidechain) {
  const byId = new Map();
  let lastTs = 0;
  let lastModel = '';
  for (const line of transcriptLines(tp)) {
    if (!line || line.indexOf('"type":"assistant"') < 0) continue;
    let e; try { e = JSON.parse(line); } catch (x) { continue; }
    const m = e && e.type === 'assistant' && e.message;
    if (!m || !m.usage || !m.id || m.model === '<synthetic>') continue;
    if (e.isSidechain && !includeSidechain) continue;
    const u = m.usage;
    byId.set(m.id, (u.input_tokens || 0) + (u.cache_read_input_tokens || 0) + (u.cache_creation_input_tokens || 0));
    lastTs = Date.parse(e.timestamp) || lastTs;
    lastModel = m.model || lastModel;
  }
  const vals = Array.from(byId.values());
  const turns = vals.length;
  return {
    turns,
    latest: turns ? vals[turns - 1] : 0,
    avg: turns ? vals.reduce((a, b) => a + b, 0) / turns : 0,
    lastTs,
    lastModel
  };
}

// ---- shell command parsing (bash and PowerShell, good enough for guard decisions) ----
// Heredoc / here-string bodies are lifted out so that text inside a commit message is not
// mistaken for a command.
function stripBodies(cmd) {
  const bodies = [];
  let s = String(cmd || '').replace(/\r\n/g, '\n');
  s = s.replace(/@(['"])\n[\s\S]*?\n\1@/g, "''");
  const out = [];
  const lines = s.split('\n');
  for (let i = 0; i < lines.length; i++) {
    out.push(lines[i]);
    const marks = [...lines[i].matchAll(/(?<!<)<<-?\s*\\?(['"]?)([A-Za-z_]\w*)\1/g)];
    for (const mk of marks) {
      const body = [];
      while (i + 1 < lines.length && lines[i + 1].trim() !== mk[2]) body.push(lines[++i]);
      i++;
      bodies.push({ header: lines[i - body.length - 1] || '', body: body.join('\n') });
    }
  }
  return { text: out.join('\n'), bodies };
}

// Returns [{ words: [...], redirects: [...] }] - one entry per simple command.
function segments(text, isPowerShell) {
  const segs = [];
  let words = [], redirects = [], word = '', has = false, next = null;
  const endWord = () => {
    if (has) {
      if (next === 'out') redirects.push(word);
      else if (next !== 'in') words.push(word);
      next = null;
    }
    word = ''; has = false;
  };
  const endSeg = () => {
    endWord();
    if (words.length || redirects.length) segs.push({ words, redirects });
    words = []; redirects = []; next = null;
  };
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    const n = text[i + 1] || '';
    if (c === "'" || c === '"') {
      let j = i + 1;
      for (; j < text.length && text[j] !== c; j++) {
        if (!isPowerShell && c === '"' && text[j] === '\\' && (text[j + 1] === '"' || text[j + 1] === '\\')) j++;
        word += text[j];
      }
      has = true; i = j;
    } else if (!isPowerShell && c === '\\' && (n === '"' || n === "'" || n === ' ' || n === '\n')) {
      if (n !== '\n') { word += n; has = true; }
      i++;
    } else if (c === ' ' || c === '\t' || c === '\r') {
      endWord();
    } else if (c === '#' && !has) {
      while (i + 1 < text.length && text[i + 1] !== '\n') i++;
    } else if (c === '>') {
      if (/^[\d*]$/.test(word)) { word = ''; has = false; }
      endWord();
      if (n === '>' || n === '|') i++;
      if (text[i + 1] === '&' && /[\d-]/.test(text[i + 2] || '')) i += 2;
      else next = 'out';
    } else if (c === '<') {
      endWord();
      if (n === '<') { while (text[i + 1] === '<') i++; }
      next = 'in';
    } else if (c === '&' && n === '>') {
      endWord();
    } else if (c === '$' && n === '(') {
      endSeg(); i++;
    } else if (c === '\n' || c === ';' || c === '|' || c === '&' || c === '(' || c === ')' || c === '`' && !isPowerShell) {
      endSeg();
    } else if ((c === '{' || c === '}') && !has && (!n || /[\s;]/.test(n))) {
      endSeg();
    } else {
      word += c; has = true;
    }
  }
  endSeg();
  return segs;
}

function baseName(w) {
  return String(w || '').replace(/\\/g, '/').split('/').filter(Boolean).pop() || '';
}

// Flattens a command (including cmd /c, bash -c, powershell -Command) into
// [{ name, args, redirects, viaXargs }].
function parseCommand(cmd, isPowerShell, depth) {
  const { text, bodies } = stripBodies(cmd);
  const list = [];
  for (const seg of segments(text, isPowerShell)) {
    const w = seg.words.slice();
    let viaXargs = false;
    for (;;) {
      if (!w.length) break;
      const low = w[0].toLowerCase();
      if (/^[a-z_]\w*=/i.test(w[0]) || /^\$[\w:]+=/.test(w[0])) w.shift();
      else if (['do', 'then', 'else', 'elif', 'while', 'until', 'if', '!', 'time', 'nohup', 'call', 'exec', 'command', 'sudo', 'env', '.', 'start', 'winpty'].includes(low)) w.shift();
      else if (low === 'timeout' && /^(-|\d)/.test(w[1] || '')) { w.shift(); while (w.length && /^(-|\d)/.test(w[0])) w.shift(); }
      else if (low === 'xargs') { viaXargs = true; w.shift(); while (w.length && w[0].startsWith('-')) w.shift(); }
      else break;
    }
    const name = baseName(w[0]).toLowerCase().replace(/\.exe$/, '');
    const args = w.slice(1);
    let inner = null, innerPs = false;
    if (name === 'cmd') {
      const k = args.findIndex((a) => /^\/{1,2}[ck]$/i.test(a));
      if (k >= 0) inner = args.slice(k + 1).join(' ');
    } else if (name === 'bash' || name === 'sh') {
      const k = args.findIndex((a) => /^-\w*c$/.test(a));
      if (k >= 0) inner = args[k + 1] || '';
    } else if (name === 'powershell' || name === 'pwsh') {
      const k = args.findIndex((a) => /^-c(ommand)?$/i.test(a));
      if (k >= 0) { inner = args.slice(k + 1).join(' '); innerPs = true; }
    }
    if (inner !== null && (depth || 0) < 3) {
      list.push(...parseCommand(inner, innerPs, (depth || 0) + 1).list);
      list.push({ name: '', args: [], redirects: seg.redirects });
      continue;
    }
    list.push({ name, raw: w[0] || '', args, redirects: seg.redirects, viaXargs });
  }
  return { list, bodies };
}

const isBuildName = (w) => /(^|\/)build_exe(\.bat)?$/i.test(String(w || '').replace(/\\+/g, '/'));
const isHarnessPath = (w) => /scripts\/+test\/+run\.py$/i.test(String(w || '').replace(/\\+/g, '/'));

// True only when the command actually RUNS the exe build (or, with harness=true, the test harness).
function runsBuildOrHarness(cmd, isPowerShell, harness) {
  let inTestDir = false;
  for (const s of parseCommand(cmd, isPowerShell).list) {
    if (s.name === 'cd' || s.name === 'set-location') {
      inTestDir = /scripts[\\/]+test[\\/]*$/i.test(s.args[s.args.length - 1] || '');
      continue;
    }
    if (isBuildName(s.raw)) return true;
    if (s.name === 'start-process' && s.args.some(isBuildName)) return true;
    if (!harness) continue;
    if (isHarnessPath(s.raw)) return true;
    if (/^(python[\d.]*w?|py)$/.test(s.name)) {
      const k = s.args.findIndex((a) => !a.startsWith('-'));
      const first = k >= 0 ? s.args[k] : '';
      if (isHarnessPath(first) || (inTestDir && /^(\.[\\/])?run\.py$/i.test(first))) return true;
      if (s.args.includes('scripts.test.run')) return true;
    }
  }
  return false;
}

module.exports = {
  REPO_ROOT, STATE_DIR, readInput, emit, safeName, loadState, saveState,
  transcriptLines, transcriptStats, parseCommand, baseName, runsBuildOrHarness
};

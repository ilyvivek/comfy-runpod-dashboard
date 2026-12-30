#!/usr/bin/env node
// usage_burn_watchdog.js - Stop hook (port of .agents/hooks/usage_burn_watchdog.js).
// Hooks cannot see subscription percentages. This measures tokens recorded in this machine's
// local Claude Code transcripts and tells the user when the last 5 hours are far above their own
// recent 5-hour norm (at most once per 5 hours). Reads only new bytes, with a byte and time cap,
// so the first history scan is spread over several turns.
'use strict';
const fs = require('fs');
const os = require('os');
const path = require('path');
const lib = require('./lib');

const PROJECTS = process.env.CRD_HOOK_PROJECTS_DIR || path.join(os.homedir(), '.claude', 'projects');
const HOUR = 3600000;
const HISTORY_MS = 8 * 24 * HOUR;
const MAX_BYTES = 40 * 1024 * 1024;
const CHUNK = 4 * 1024 * 1024;
const MAX_MS = 3000;

function listFiles(dir, since, out, depth) {
  let entries; try { entries = fs.readdirSync(dir, { withFileTypes: true }); } catch (e) { return; }
  for (const d of entries) {
    const p = path.join(dir, d.name);
    if (d.isDirectory()) { if (depth < 4 && d.name !== 'tool-results' && d.name !== 'memory') listFiles(p, since, out, depth + 1); }
    else if (d.name.endsWith('.jsonl')) {
      try { const st = fs.statSync(p); if (st.mtimeMs >= since) out.push({ p, size: st.size, mtime: st.mtimeMs }); } catch (e) { /* skip */ }
    }
  }
}

// Weighted tokens: fresh input, cache writes and output in full, re-read context at one tenth.
function addChunk(text, rec, hours, since) {
  const byId = new Map();
  for (const line of text.split('\n')) {
    if (line.indexOf('"type":"assistant"') < 0 || line.indexOf('"usage"') < 0) continue;
    let e; try { e = JSON.parse(line); } catch (x) { continue; }
    const m = e.type === 'assistant' && e.message;
    const ts = Date.parse(e.timestamp);
    if (!m || !m.usage || !m.id || !ts || ts < since || m.id === rec.lastId) continue;
    const u = m.usage;
    byId.set(m.id, { ts, n: (u.input_tokens || 0) + (u.cache_creation_input_tokens || 0) + (u.output_tokens || 0) + 0.1 * (u.cache_read_input_tokens || 0) });
  }
  for (const [id, v] of byId) {
    const h = Math.floor(v.ts / HOUR);
    hours[h] = Math.round((hours[h] || 0) + v.n);
    rec.lastId = id;
  }
}

function main() {
  const input = lib.readInput();
  if (input.agent_id || input.stop_hook_active) return;
  const started = Date.now();
  const now = started;
  const since = now - HISTORY_MS;
  const state = lib.loadState('burn');
  state.files = state.files || {};
  state.hours = state.hours || {};

  const files = [];
  listFiles(PROJECTS, since, files, 0);
  files.sort((a, b) => b.mtime - a.mtime);
  let budget = MAX_BYTES;
  let complete = true;
  for (const f of files) {
    const rec = state.files[f.p] || { off: 0 };
    if (rec.off > f.size) rec.off = 0;
    if (rec.off >= f.size) continue;
    let fd;
    try {
      fd = fs.openSync(f.p, 'r');
      while (rec.off < f.size) {
        if (budget <= 0 || Date.now() - started > MAX_MS) { complete = false; break; }
        const buf = Buffer.alloc(Math.min(CHUNK, f.size - rec.off));
        const got = fs.readSync(fd, buf, 0, buf.length, rec.off);
        if (!got) break;
        budget -= got;
        let end = buf.lastIndexOf(10, got - 1) + 1;
        if (!end) {
          if (rec.off + got >= f.size) break; // unfinished last line: read it next time
          end = got; // one enormous line: skip over it
        }
        addChunk(buf.toString('utf8', 0, end), rec, state.hours, since);
        rec.off += end;
      }
    } catch (e) { /* skip this file */ }
    if (fd !== undefined) fs.closeSync(fd);
    state.files[f.p] = rec;
  }

  const known = new Set(files.map((f) => f.p));
  for (const p of Object.keys(state.files)) if (!known.has(p)) delete state.files[p];
  const nowH = Math.floor(now / HOUR);
  for (const h of Object.keys(state.hours)) if (Number(h) < Math.floor(since / HOUR)) delete state.hours[h];

  let message = '';
  if (complete) {
    // Block 0 = the last 5 hours; blocks 1.. = earlier 5-hour stretches that had any use.
    const blocks = {};
    for (const [h, n] of Object.entries(state.hours)) {
      const b = Math.floor((nowH - Number(h)) / 5);
      blocks[b] = (blocks[b] || 0) + n;
    }
    const current = blocks[0] || 0;
    const past = Object.keys(blocks).filter((b) => b !== '0').map((b) => blocks[b]).sort((a, b) => a - b);
    if (past.length >= 6) {
      const median = past[Math.floor(past.length / 2)];
      const high = past[Math.floor(past.length * 0.8)];
      if (current > 2 * median && current > high && current > 1000000 && now - (state.alertedAt || 0) >= 5 * HOUR) {
        state.alertedAt = now;
        const m = (n) => (n / 1000000).toFixed(1) + 'M';
        message = 'Usage pace: chat tokens measured on this PC in the last 5 hours are ' + m(current) + ', about ' +
          (current / median).toFixed(1) + 'x your usual ' + m(median) + ' per 5 hours. This is measured chat use, not your plan\'s quota. Ask for a usage review if you want to slow it down.';
      }
    }
  }
  lib.saveState('burn', state);
  if (message) lib.emit({ systemMessage: message });
}

try { main(); } catch (e) { /* never fail the turn */ }

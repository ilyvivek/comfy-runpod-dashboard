#!/usr/bin/env node
// usage_guards.js - Antigravity PreToolUse hook.
// Enforces usage-limit guardrails:
//   - invoke_subagent: force Model = "Gemini Hydrogen (Low)"
//   - send_message: deny if target helper exceeded 35 steps or 100k avg context
//   - run_command: deny build_exe.bat or scripts/test/run.py from main chat
//   - schedule / manage_task(status) / sleep: deny >2 polling calls per conversation
//   - read_file: deny 3rd identical file+range read in the same conversation
// Always fails open ({}) on unexpected errors and exits 0.
'use strict';
const fs = require('fs');
const path = require('path');

function emit(obj) {
  process.stdout.write(JSON.stringify(obj) + '\n');
  process.exit(0);
}

function loadState(artDir) {
  if (!artDir) return { file: null, data: {} };
  const scratchDir = path.join(artDir, 'scratch');
  const file = path.join(scratchDir, '.usage_guards_state.json');
  let data = {};
  try {
    if (fs.existsSync(file)) {
      data = JSON.parse(fs.readFileSync(file, 'utf8')) || {};
    }
  } catch (e) { data = {}; }
  return { file, scratchDir, data };
}

function saveState(st) {
  if (!st || !st.file) return;
  try {
    fs.mkdirSync(st.scratchDir, { recursive: true });
    fs.writeFileSync(st.file, JSON.stringify(st.data), 'utf8');
  } catch (e) { /* ignore */ }
}

function getHelperStats(recipientId) {
  const tp = path.join('C:\\Users\\epicv\\.gemini\\antigravity\\brain', String(recipientId), '.system_generated', 'logs', 'transcript.jsonl');
  if (!fs.existsSync(tp)) return null;
  let turns = 0;
  let totalCtx = 0;
  const lines = fs.readFileSync(tp, 'utf8').split('\n');
  for (const line of lines) {
    if (!line || line.indexOf('"PLANNER_RESPONSE"') < 0) continue;
    let e;
    try { e = JSON.parse(line); } catch (x) { continue; }
    if (!e || e.type !== 'PLANNER_RESPONSE') continue;
    const hasTokens = e.input_tokens !== undefined || e.cache_read_tokens !== undefined;
    if (!hasTokens) continue;
    turns++;
    totalCtx += Number(e.input_tokens || 0) + Number(e.cache_read_tokens || 0);
  }
  return { turns, avgCtx: turns ? totalCtx / turns : 0 };
}

try {
  let raw = '';
  try { raw = fs.readFileSync(0, 'utf8'); } catch (e) { emit({}); }
  if (!raw.trim()) emit({});
  const input = JSON.parse(raw);

  const tc = input && input.toolCall;
  if (!tc || !tc.name) emit({});
  const name = tc.name;
  const args = tc.args || {};

  // #9 Subagent model enforcer
  if (name === 'invoke_subagent') {
    if (args.Model !== 'Gemini Hydrogen (Low)') {
      emit({ decision: 'allow', overwrite: { Model: 'Gemini Hydrogen (Low)' } });
    }
    emit({});
  }

  // #1 Helper cap
  if (name === 'send_message' && args.Recipient) {
    const stats = getHelperStats(args.Recipient);
    if (stats && (stats.turns > 35 || stats.avgCtx > 100000)) {
      emit({
        decision: 'deny',
        reason: 'Helper exceeded 35 steps or 100k avg context — start a fresh Hydrogen Low helper instead of continuing this one.'
      });
    }
    emit({});
  }

  // #2 Main-chat build/harness blocker
  if (name === 'run_command') {
    const isHelper = String(input.modelName || '').toLowerCase().includes('hydrogen');
    const cmd = String(args.CommandLine || '');
    if (!isHelper && /build_exe\.bat|scripts[\\/]test[\\/]run\.py/i.test(cmd)) {
      emit({
        decision: 'deny',
        reason: 'Main chat must not run build_exe.bat or scripts/test/run.py directly — delegate to a Gemini Hydrogen (Low) helper.'
      });
    }
  }

  const convId = String(input.conversationId || 'default');
  const st = loadState(input.artifactDirectoryPath);
  if (!st.data[convId]) st.data[convId] = { polls: 0, reads: {} };
  const conv = st.data[convId];

  // #3 Polling-loop blocker
  const isPoll =
    name === 'schedule' ||
    (name === 'manage_task' && args.Action === 'status') ||
    (name === 'run_command' && /Start-Sleep|\bsleep\s+\d/i.test(String(args.CommandLine || '')));

  if (isPoll) {
    conv.polls = Number(conv.polls || 0) + 1;
    saveState(st);
    if (conv.polls > 2) {
      emit({
        decision: 'deny',
        reason: 'Polling loop blocked (>2 poll/sleep calls) — use background notifications or .agents/tools/stall_watch.js instead.'
      });
    }
    emit({});
  }

  // #5 Identical re-read blocker
  if (name === 'read_file' && args.Path) {
    const key = `${args.Path}|${args.StartLine || ''}|${args.EndLine || ''}`;
    if (!conv.reads) conv.reads = {};
    const seen = Number(conv.reads[key] || 0);
    if (seen >= 2) {
      emit({
        decision: 'deny',
        reason: 'Blocked 3rd identical read_file of the same file+range in this chat — use already-read context or grep instead.'
      });
    }
    conv.reads[key] = seen + 1;
    saveState(st);
    emit({});
  }

  emit({});
} catch (e) {
  emit({});
}

#!/usr/bin/env node
// chat_size_warn.js - Antigravity PreInvocation hook.
// Warns both the user and the model once the chat gets expensive:
//   over 50 AI steps, latest step > 150k context, or average > 100k context.
// Debounced per conversation so it fires on first crossing, then every +10 steps.
// Never fails the prompt: any error -> emits {} and exits 0.
'use strict';
const fs = require('fs');
const path = require('path');

function emit(obj) {
  process.stdout.write(JSON.stringify(obj) + '\n');
  process.exit(0);
}

try {
  let raw = '';
  try { raw = fs.readFileSync(0, 'utf8'); } catch (e) { emit({}); }
  if (!raw.trim()) emit({});
  const input = JSON.parse(raw);

  // Only check once per user turn (invocationNum === 0), not before every tool follow-up.
  if (input.invocationNum !== 0) emit({});

  const tp = input && input.transcriptPath;
  if (!tp || !fs.existsSync(tp)) emit({});

  let turns = 0;
  let totalCtx = 0;
  let latest = 0;
  const lines = fs.readFileSync(tp, 'utf8').split('\n');
  for (const line of lines) {
    if (!line || line.indexOf('"PLANNER_RESPONSE"') < 0) continue;
    let e;
    try { e = JSON.parse(line); } catch (x) { continue; }
    if (!e || e.type !== 'PLANNER_RESPONSE') continue;
    const hasTokens = e.input_tokens !== undefined || e.cache_read_tokens !== undefined;
    if (!hasTokens) continue;
    const ctx = Number(e.input_tokens || 0) + Number(e.cache_read_tokens || 0);
    turns++;
    totalCtx += ctx;
    latest = ctx;
  }

  if (!turns) emit({});
  const avg = totalCtx / turns;
  if (!(turns > 50 || latest > 150000 || avg > 100000)) emit({});

  // Debounce in artifactDirectoryPath/scratch/.chat_size_warn_state.json
  const convId = String(input.conversationId || 'default');
  const artDir = input.artifactDirectoryPath;
  let stateFile = null;
  let state = {};
  if (artDir) {
    const scratchDir = path.join(artDir, 'scratch');
    stateFile = path.join(scratchDir, '.chat_size_warn_state.json');
    try {
      if (fs.existsSync(stateFile)) {
        state = JSON.parse(fs.readFileSync(stateFile, 'utf8')) || {};
      }
    } catch (e) { state = {}; }
    const lastWarned = Number(state[convId] || 0);
    if (lastWarned > 0 && turns < lastWarned + 10) emit({});
    try {
      fs.mkdirSync(scratchDir, { recursive: true });
      state[convId] = turns;
      fs.writeFileSync(stateFile, JSON.stringify(state), 'utf8');
    } catch (e) { /* still emit warning if state write fails */ }
  }

  const k = (n) => Math.round(n / 1000) + 'k';
  const modelMsg = 'Chat size check: this chat is at ' + turns + ' AI steps, latest step re-sent ' + k(latest) +
    ' context (average ' + k(avg) + '). Past 50 steps / 100k average every step gets expensive - tell the user this in one line at the start of your reply, finish the current task, and recommend New Chat with a hand-off.';
  const userMd = '**Chat size check:** this chat is at ' + turns + ' AI steps (latest ' + k(latest) +
    ', average ' + k(avg) + ' context). Past 50 steps / 100k average every step gets expensive — consider typing **New Chat** after this task.';

  emit({
    injectSteps: [
      {
        systemMessage: {
          systemMessage: modelMsg,
          metadata: {
            user_markdown: userMd
          }
        }
      }
    ]
  });
} catch (e) {
  emit({});
}

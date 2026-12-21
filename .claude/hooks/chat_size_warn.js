#!/usr/bin/env node
// chat_size_warn.js - UserPromptSubmit hook. Warns (user + model) when the chat is getting expensive.
// Limits (ai-learnings/LEARNINGS.md): over 50 AI turns, latest step over 150k context, or average over 100k.
// Never fails the prompt: any problem -> silent, exit 0.
'use strict';
try {
  const fs = require('fs');
  let raw = '';
  try { raw = fs.readFileSync(0, 'utf8'); } catch (e) { process.exit(0); }
  const input = JSON.parse(raw);
  const tp = input && input.transcript_path;
  if (!tp || !fs.existsSync(tp)) process.exit(0);
  const byId = new Map();
  for (const line of fs.readFileSync(tp, 'utf8').split('\n')) {
    if (!line || line.indexOf('"assistant"') < 0) continue;
    let e; try { e = JSON.parse(line); } catch (x) { continue; }
    const m = e && e.type === 'assistant' && e.message;
    if (!m || !m.usage || !m.id || m.model === '<synthetic>') continue;
    const u = m.usage;
    byId.set(m.id, (u.input_tokens || 0) + (u.cache_read_input_tokens || 0) + (u.cache_creation_input_tokens || 0));
  }
  const vals = Array.from(byId.values());
  const turns = vals.length;
  if (!turns) process.exit(0);
  const latest = vals[vals.length - 1];
  const avg = vals.reduce((a, b) => a + b, 0) / turns;
  if (!(turns > 50 || latest > 150000 || avg > 100000)) process.exit(0);
  const k = n => Math.round(n / 1000) + 'k';
  const msg = 'Chat size check: this chat is at ' + turns + ' AI steps, latest step re-sent ' + k(latest) +
    ' context (average ' + k(avg) + '). Past 50 steps / 100k average every step gets expensive - type New Chat to start fresh with a hand-off.';
  console.log(JSON.stringify({
    systemMessage: msg,
    hookSpecificOutput: { hookEventName: 'UserPromptSubmit',
      additionalContext: msg + ' Tell the user this in one line at the start of your reply and recommend /newchat when the current task is done.' }
  }));
} catch (e) { /* never fail the prompt */ }
process.exit(0);

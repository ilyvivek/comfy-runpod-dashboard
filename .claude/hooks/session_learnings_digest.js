#!/usr/bin/env node
// session_learnings_digest.js - SessionStart hook (port of .agents/hooks/session_learnings_digest.js).
// Adds a compact reminder of the usage-limit rules and remembers the model for the model guard.
'use strict';
const lib = require('./lib');

try {
  const input = lib.readInput();
  if (input.model && input.session_id) {
    const name = 'chat_' + input.session_id;
    const state = lib.loadState(name);
    state.model = String(input.model);
    lib.saveState(name, state);
  }
  lib.emit({ hookSpecificOutput: { hookEventName: 'SessionStart', additionalContext: [
    'Usage-limit rules digest (ai-learnings/LEARNINGS.md):',
    '1. Delegate legwork, builds and harness runs to Sonnet helpers (implementer, harness-runner, investigator).',
    '2. Cap helpers at ~35 steps / ~100k average context; start a fresh helper past that.',
    '3. Batch independent reads, searches and edits into one turn; no single-read streaks.',
    '4. No polling loops (no sleep or repeated status checks); wait for background notifications.',
    '5. Start a fresh chat at ~40 main steps, ~100k average context, or after >1h idle (Fresh Chat or New Chat).',
    '6. Keep replies short and plain English; never dump large logs or JSON into chat.'
  ].join('\n') } });
} catch (e) { /* silent */ }

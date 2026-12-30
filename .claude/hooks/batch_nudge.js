#!/usr/bin/env node
// batch_nudge.js - PostToolBatch hook: after 2 tool turns in a row that were each exactly
// one Read, remind the model to batch. Fails open.
'use strict';
const lib = require('./lib');

try {
  const input = lib.readInput();
  const calls = input.tool_calls;
  if (Array.isArray(calls) && calls.length) {
    const name = 'batch_' + (input.session_id || 'default') + (input.agent_id ? '_' + input.agent_id : '');
    const single = calls.length === 1 && calls[0].tool_name === 'Read';
    const state = lib.loadState(name);
    lib.saveState(name, { single });
    if (single && state.single) {
      lib.emit({ hookSpecificOutput: { hookEventName: 'PostToolBatch',
        additionalContext: 'Batching reminder: your last 2 turns were single Read calls. Batch independent reads into one turn to save usage.' } });
    }
  }
} catch (e) { /* fail open */ }

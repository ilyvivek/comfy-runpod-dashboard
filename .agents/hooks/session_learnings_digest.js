#!/usr/bin/env node
// session_learnings_digest.js - Antigravity SessionStart hook.
// Injects a compact digest of ai-learnings/LEARNINGS.md core usage-limit rules.
'use strict';
const fs = require('fs');
const path = require('path');

function emit(obj) {
  process.stdout.write(JSON.stringify(obj) + '\n');
  process.exit(0);
}

try {
  const learningsPath = path.resolve(__dirname, '..', '..', 'ai-learnings', 'LEARNINGS.md');
  if (!fs.existsSync(learningsPath)) emit({});
  // Read to confirm presence; inject compact ~10-line digest
  fs.readFileSync(learningsPath, 'utf8');

  const digest = [
    'Usage-limit rules digest (ai-learnings/LEARNINGS.md):',
    '1. Delegate legwork, builds, and harness runs to Gemini Hydrogen (Low) helpers.',
    '2. Cap helpers at ~35 steps / ~100k avg context; start a fresh helper past that.',
    '3. Batch independent read_file/grep/edit calls into one turn; never single-read in a streak.',
    '4. No polling loops (no sleep or repeated schedule/status checks); wait for background notifications.',
    '5. Start a fresh chat at ~50 main steps, ~100k avg context, or after >1h idle (use Fresh Chat or New Chat).',
    '6. Keep replies short and plain English; never dump large logs or JSON into chat.'
  ].join('\n');

  emit({
    injectSteps: [
      {
        systemMessage: {
          systemMessage: digest
        }
      }
    ]
  });
} catch (e) {
  emit({});
}

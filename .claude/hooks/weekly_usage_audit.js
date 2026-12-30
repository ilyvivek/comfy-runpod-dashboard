#!/usr/bin/env node
// weekly_usage_audit.js - SessionStart hook (port of .agents/hooks/weekly_usage_audit.js).
// Hooks cannot see the subscription's limit or reset time, so this simply goes by the calendar:
// 7 days after the last offer, tell Claude to offer an audit as a Suggested task.
'use strict';
const lib = require('./lib');
const WEEK_MS = 7 * 24 * 60 * 60 * 1000;

try {
  const input = lib.readInput();
  if (!input.agent_id && (!input.source || input.source === 'startup')) {
    const state = lib.loadState('weekly_audit');
    const now = Date.now();
    if (!state.lastOfferedAt || now - state.lastOfferedAt >= WEEK_MS) {
      const from = new Date(now - WEEK_MS).toISOString().slice(0, 10);
      const to = new Date(now).toISOString().slice(0, 10);
      lib.saveState('weekly_audit', { lastOfferedAt: now });
      lib.emit({ hookSpecificOutput: { hookEventName: 'SessionStart', additionalContext:
        'WEEKLY USAGE AUDIT DUE: offer it to the user as a Suggested task (one line in your reply; do not run it in this chat). Task title: "Weekly usage audit (' + from + ' to ' + to + ')". ' +
        'Task prompt: "Weekly usage audit for ' + from + ' to ' + to + '. Follow CLAUDE.md and ai-learnings/LEARNINGS.md (plain English, user is not a coder). ' +
        'Have ONE read-only Sonnet investigator scan this project\'s Claude Code transcripts under ~/.claude/projects for that period and ai-learnings/LOG.md: ' +
        'daily token/step use and peak days; chats over 40 steps or 100k average context and helpers over 35 steps; polling loops, repeated reads and costly models; ' +
        'leaks the .claude/hooks do not catch; whether the 30/40-step and 100k limits fit what finished chats needed; where the user was frustrated and how well hand-offs worked. ' +
        'Present findings and proposed changes, then STOP and wait for approval before editing anything."' } });
    }
  }
} catch (e) { /* silent */ }

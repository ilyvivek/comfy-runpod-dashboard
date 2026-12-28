#!/usr/bin/env node
// weekly_usage_audit.js - Antigravity SessionStart hook.
// Fires once per weekly limit reset (anchored Sunday 2026-12-27 14:00 local time,
// every 7 days) and automatically creates a "Weekly Usage Audit" conversation in
// the sidebar on gemini-4-neon-low to analyze the past week's burn rate and propose
// rule/hook optimizations for user approval.
// Never fails the session: any error -> emits {} and exits 0.
'use strict';
const fs = require('fs');
const path = require('path');
const http = require('http');

const WEEK_MS = 7 * 24 * 60 * 60 * 1000;
// First reset boundary: Sunday, Dec 27, 2026 at 14:00 local time (3d 3h from Thu Dec 24 10:45).
const ANCHOR_MS = new Date(2026, 11, 27, 14, 0, 0, 0).getTime();

function emit(obj) {
  process.stdout.write(JSON.stringify(obj) + '\n');
  process.exit(0);
}

try {
  let raw = '';
  try { raw = fs.readFileSync(0, 'utf8'); } catch (e) { emit({}); }
  const input = raw.trim() ? JSON.parse(raw) : {};

  // Only run for main interactive sessions (skip subagents / hydrogen helpers).
  if (String(input.modelName || '').toLowerCase().includes('hydrogen')) emit({});

  const now = Date.now();
  const currentSlot = Math.floor((now - ANCHOR_MS) / WEEK_MS);
  if (currentSlot < 0) emit({});

  const repoRoot = path.resolve(__dirname, '..', '..');
  const stateDir = path.join(repoRoot, 'ai-learnings');
  const stateFile = path.join(stateDir, '.weekly_audit_state.json');

  let state = { lastAuditedSlot: -1, lastAuditedAt: null, lastBannerAt: 0 };
  try {
    if (fs.existsSync(stateFile)) {
      state = Object.assign(state, JSON.parse(fs.readFileSync(stateFile, 'utf8')) || {});
    }
  } catch (e) { /* use default */ }

  if (Number(state.lastAuditedSlot) >= currentSlot) emit({});

  const dateStr = new Date(now).toISOString().slice(0, 10);
  const title = 'Weekly Usage Audit (' + dateStr + ')';
  const promptText =
    'Weekly usage-limit reset audit (' + dateStr + '). Follow GEMINI.md and ai-learnings/LEARNINGS.md (plain English, user is not a coder). ' +
    'Launch ONE Gemini Hydrogen (Low) read-only investigator with shell access to scan the past 7 days of Antigravity transcripts ' +
    '(C:\\Users\\epicv\\.gemini\\antigravity\\brain\\*\\.system_generated\\logs\\transcript.jsonl) and ai-learnings/LOG.md. ' +
    'Pay special attention to: (1) whether the weekly limit was burned quickly (daily token/step burn rate and peak days); ' +
    '(2) any chats or helpers whose consumption rate would exceed a weekly limit if that pace continued (chats >50 steps or >100k avg context, ' +
    'helpers >35 steps, models above Neon Low, polling loops, or repeated reads); ' +
    '(3) any new usage-limit leaks not yet caught by .agents/hooks/; ' +
    '(4) re-evaluate the chat-size and step-count reminder thresholds (currently 50 main steps, 35 helper steps, 100k avg context): ' +
    'compare them against the actual step counts and context sizes that completed chats needed to finish their goals effectively — ' +
    'if most chats finish well below the current cap (e.g. 10+ steps lower), recommend lowering the threshold to save usage limit; ' +
    'if chats routinely need more room to finish cleanly, recommend raising it; ' +
    '(5) perform a general weekly analysis of how everything went in terms of efficiency and how effective the chats were, ' +
    'scan for chats where the agent was frustrating the user, and evaluate how effective the hand-offs to new chats were ' +
    '(whether they carried over all relevant info and context so the next chat could perform the task effectively without forgetting anything). ' +
    'Present the findings and concrete proposed adjustments to GEMINI.md, .agents/hooks/, or ai-learnings/LEARNINGS.md, then STOP and wait for the user\'s approval before making any edits.';

  const logFile = path.join(stateDir, '.weekly_audit_hook.log');
  const BANNER_COOLDOWN_MS = 6 * 60 * 60 * 1000;

  function logFailure(reason) {
    try {
      fs.mkdirSync(stateDir, { recursive: true });
      fs.appendFileSync(logFile, new Date(now).toISOString() + ' slot=' + currentSlot + ' ' + reason + '\n', 'utf8');
    } catch (e) { /* ignore */ }
  }

  function emitFallback(reason) {
    logFailure(reason);
    if (now - Number(state.lastBannerAt || 0) < BANNER_COOLDOWN_MS) {
      emit({});
    }
    try {
      fs.mkdirSync(stateDir, { recursive: true });
      state.lastBannerAt = now;
      fs.writeFileSync(stateFile, JSON.stringify(state, null, 2), 'utf8');
    } catch (e) { /* ignore */ }
    const agentMsg =
      'WEEKLY USAGE AUDIT DUE (' + dateStr + ', slot ' + currentSlot + '): ' +
      'The hook could not create the sidebar chat directly (' + reason + '). ' +
      'Immediately create it yourself via run_command using the Antigravity Conversations API ' +
      '($env:ANTIGRAVITY_LS_ADDRESS, $env:ANTIGRAVITY_CSRF_TOKEN, $env:ANTIGRAVITY_PROJECT_ID) ' +
      'with POST /product.v1.ConversationService/CreateConversation, title "Weekly Usage Audit (' + dateStr + ')", ' +
      'model "gemini-4-neon-low", and this prompt: ' + JSON.stringify(promptText) + '. ' +
      'Then print the one-click link [Open Weekly Usage Audit (' + dateStr + ')](conversation://<new-id>) for the user ' +
      'and write {"lastAuditedSlot": ' + currentSlot + ', "lastAuditedAt": "<iso>"} to ai-learnings/.weekly_audit_state.json.';
    const userMsg = '**Weekly limit reset detected (' + dateStr + '):** creating the Weekly Usage Audit chat in the sidebar…';
    emit({
      injectSteps: [{
        systemMessage: {
          systemMessage: agentMsg,
          metadata: { user_markdown: userMsg }
        }
      }]
    });
  }

  const addr = process.env.ANTIGRAVITY_LS_ADDRESS;
  const csrf = process.env.ANTIGRAVITY_CSRF_TOKEN;
  const proj = process.env.ANTIGRAVITY_PROJECT_ID;
  if (!addr || !csrf || !proj) {
    const missing = [!addr && 'ANTIGRAVITY_LS_ADDRESS', !csrf && 'ANTIGRAVITY_CSRF_TOKEN', !proj && 'ANTIGRAVITY_PROJECT_ID'].filter(Boolean).join(', ');
    emitFallback('missing env: ' + missing);
  }

  const [host, portStr] = addr.split(':');
  const body = JSON.stringify({
    projectId: proj,
    title,
    model: 'gemini-4-neon-low',
    prompt: [{ text: promptText }]
  });

  const req = http.request({
    hostname: host || '127.0.0.1',
    port: Number(portStr) || 80,
    path: '/product.v1.ConversationService/CreateConversation',
    method: 'POST',
    timeout: 4000,
    headers: {
      'Content-Type': 'application/json',
      'Content-Length': Buffer.byteLength(body),
      'Connect-Protocol-Version': '1',
      'x-antigravity-csrf-token': csrf
    }
  }, (res) => {
    let data = '';
    res.on('data', (chunk) => { data += chunk; });
    res.on('end', () => {
      try {
        const parsed = JSON.parse(data);
        const newId = (parsed.conversation && parsed.conversation.id) || parsed.id;
        if (res.statusCode >= 200 && res.statusCode < 300 && newId) {
          try {
            fs.mkdirSync(stateDir, { recursive: true });
            state.lastAuditedSlot = currentSlot;
            state.lastAuditedAt = new Date(now).toISOString();
            fs.writeFileSync(stateFile, JSON.stringify(state, null, 2), 'utf8');
          } catch (e) { /* ignore */ }
          emit({
            injectSteps: [{
              systemMessage: {
                systemMessage: 'Weekly Usage Audit chat created in sidebar.',
                metadata: {
                  user_markdown: '**Weekly limit reset detected:** started [' + title + '](conversation://' + newId + ') in the sidebar to review last week\'s burn rate and propose optimizations (requires your approval before any changes).'
                }
              }
            }]
          });
          return;
        }
        emitFallback('HTTP ' + res.statusCode + (newId ? '' : ' (no conversation id)'));
      } catch (e) {
        emitFallback('invalid JSON response (HTTP ' + res.statusCode + ')');
      }
    });
  });

  req.on('error', (err) => emitFallback('request error: ' + (err && err.message ? err.message : 'unknown')));
  req.on('timeout', () => { req.destroy(); emitFallback('request timeout'); });
  req.write(body);
  req.end();
} catch (e) {
  emit({});
}

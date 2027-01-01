#!/usr/bin/env node
// weekly_usage_audit.js - Antigravity SessionStart / PreInvocation hook.
// Auto-detects the REAL weekly limit reset via `agy usage --json` (0 tokens).
// Saves lastKnownResetTime and lastAuditedResetTime in ai-learnings/.weekly_audit_state.json.
// When the weekly reset timestamp advances (even if the user logs in days after the reset),
// it automatically creates a "Weekly Usage Audit" conversation on gemini-4-neon-low that
// scans the EXACT previous quota week (previousReset - 7 days through previousReset).
// Falls back to the 7-day anchor only if `agy usage --json` is temporarily unavailable.
// Never fails the session: any error -> emits {} and exits 0.
'use strict';
const fs = require('fs');
const path = require('path');
const http = require('http');
const { execFileSync } = require('child_process');

const WEEK_MS = 7 * 24 * 60 * 60 * 1000;
const ANCHOR_MS = new Date(2026, 11, 27, 14, 0, 0, 0).getTime();

function emit(obj) {
  process.stdout.write(JSON.stringify(obj) + '\n');
  process.exit(0);
}

function findAgyExe() {
  const localAppData = process.env.LOCALAPPDATA || path.join(process.env.USERPROFILE || '', 'AppData', 'Local');
  const candidate = path.join(localAppData, 'agy', 'bin', 'agy.exe');
  if (fs.existsSync(candidate)) return candidate;
  return 'agy';
}

function getLiveWeeklyResetTime() {
  try {
    const exe = findAgyExe();
    const out = execFileSync(exe, ['usage', '--json'], {
      encoding: 'utf8',
      timeout: 5000,
      windowsHide: true
    });
    const parsed = JSON.parse(out);
    const groups = (parsed && parsed.command && parsed.command.data && parsed.command.data.groups) || [];
    const gemini = groups.find((g) => /gemini/i.test(String(g.name || '')));
    if (!gemini || !Array.isArray(gemini.buckets)) return null;
    const weekly = gemini.buckets.find((b) => b.window === 'weekly' || b.id === 'gemini-weekly');
    return (weekly && weekly.reset_time) ? String(weekly.reset_time) : null;
  } catch (e) {
    return null;
  }
}

try {
  let raw = '';
  try { raw = fs.readFileSync(0, 'utf8'); } catch (e) { emit({}); }
  const input = raw.trim() ? JSON.parse(raw) : {};

  // Only run for main interactive sessions (skip subagents / hydrogen helpers).
  if (String(input.modelName || '').toLowerCase().includes('hydrogen')) emit({});

  const now = Date.now();
  const repoRoot = path.resolve(__dirname, '..', '..');
  const stateDir = path.join(repoRoot, 'ai-learnings');
  const stateFile = path.join(stateDir, '.weekly_audit_state.json');

  let state = {
    lastAuditedSlot: -1,
    lastAuditedAt: null,
    lastBannerAt: 0,
    lastKnownResetTime: null,
    lastAuditedResetTime: null
  };
  try {
    if (fs.existsSync(stateFile)) {
      state = Object.assign(state, JSON.parse(fs.readFileSync(stateFile, 'utf8')) || {});
    }
  } catch (e) { /* use default */ }

  const liveResetTime = getLiveWeeklyResetTime();
  const currentSlot = Math.floor((now - ANCHOR_MS) / WEEK_MS);

  let auditDue = false;
  let windowEndMs = now;
  let windowStartMs = now - WEEK_MS;
  let nextAuditedResetTime = state.lastAuditedResetTime;

  if (liveResetTime) {
    const liveResetMs = Date.parse(liveResetTime);
    if (!state.lastKnownResetTime) {
      // First run with live reset tracking: record current reset boundary without firing a duplicate audit
      // if this week's slot was already audited.
      state.lastKnownResetTime = liveResetTime;
      if (Number(state.lastAuditedSlot) >= currentSlot) {
        state.lastAuditedResetTime = liveResetTime;
        try {
          fs.mkdirSync(stateDir, { recursive: true });
          fs.writeFileSync(stateFile, JSON.stringify(state, null, 2), 'utf8');
        } catch (e) { /* ignore */ }
        emit({});
      }
      // Otherwise an audit is due for the just-finished week ending at (liveResetMs - WEEK_MS).
      auditDue = true;
      windowEndMs = !Number.isNaN(liveResetMs) ? (liveResetMs - WEEK_MS) : now;
      windowStartMs = windowEndMs - WEEK_MS;
      nextAuditedResetTime = liveResetTime;
    } else if (state.lastKnownResetTime !== liveResetTime && state.lastAuditedResetTime !== liveResetTime) {
      // The real weekly reset timestamp advanced! Even if the user logged in days later,
      // audit the EXACT finished quota week ending at state.lastKnownResetTime.
      auditDue = true;
      const prevResetMs = Date.parse(state.lastKnownResetTime);
      windowEndMs = !Number.isNaN(prevResetMs) ? prevResetMs : (!Number.isNaN(liveResetMs) ? (liveResetMs - WEEK_MS) : now);
      windowStartMs = windowEndMs - WEEK_MS;
      nextAuditedResetTime = liveResetTime;
    }
  } else {
    // Fallback if agy CLI is temporarily unavailable: use the 7-day anchor slot.
    if (currentSlot >= 0 && Number(state.lastAuditedSlot) < currentSlot) {
      auditDue = true;
      windowEndMs = ANCHOR_MS + currentSlot * WEEK_MS;
      windowStartMs = windowEndMs - WEEK_MS;
    }
  }

  if (!auditDue) emit({});

  const startIso = new Date(windowStartMs).toISOString();
  const endIso = new Date(windowEndMs).toISOString();
  const rangeLabel = startIso.slice(0, 10) + ' to ' + endIso.slice(0, 10);
  const dateStr = new Date(now).toISOString().slice(0, 10);
  const title = 'Weekly Usage Audit (' + rangeLabel + ')';
  const promptText =
    'Weekly usage-limit reset audit for the exact finished quota week ' + startIso + ' through ' + endIso + ' (' + rangeLabel + '). ' +
    'Follow GEMINI.md and ai-learnings/LEARNINGS.md (plain English, user is not a coder). ' +
    'Launch ONE Gemini Hydrogen (Low) read-only investigator with shell access to scan Antigravity transcripts ' +
    '(C:\\Users\\epicv\\.gemini\\antigravity\\brain\\*\\.system_generated\\logs\\transcript.jsonl) strictly within ' +
    startIso + ' to ' + endIso + ' and ai-learnings/LOG.md. ' +
    'Pay special attention to: (1) whether the weekly limit was burned quickly (daily token/step burn rate and peak days); ' +
    '(2) any chats or helpers whose consumption rate would exceed a weekly limit if that pace continued (chats >40 steps or >100k avg context, ' +
    'helpers >35 steps, models above Neon Low, polling loops, or repeated reads); ' +
    '(3) any new usage-limit leaks not yet caught by .agents/hooks/; ' +
    '(4) re-evaluate the chat-size and step-count reminder thresholds (currently 30-step heads-up, 40-step hard auto-handoff, 35 helper steps, 100k avg context): ' +
    'compare them against the actual step counts and context sizes that completed chats needed to finish their goals effectively; ' +
    '(5) perform a general weekly analysis of how everything went in terms of efficiency and effectiveness, ' +
    'scan for chats where the agent was frustrating the user, and evaluate how effective the hand-offs to new chats were; ' +
    '(6) analyze the past week\'s pod boot logs (dist\\pod_logs\\* and dist\\dashboard.log) to find bottlenecks, failures, or slow steps, and identify concrete ways to make pod boots faster and more reliable; ' +
    '(7) evaluate whether the GPU scoring system (backend\\gpu_stats.py / backend\\dc_stats.py / gpu_preferences.py and recent pod logs) is actually achieving its goals — optimizing for reliability, generation speed, and lowest cost — and propose concrete improvements to the scoring and formula if it is not; ' +
    '(8) check all the features and fixes that were implemented that week and see if there is anything that was not completed, still needs to be implemented or finished, or anything that was implemented but not verified as working and needs follow-up. ' +
    'Present the findings and concrete proposed adjustments to GEMINI.md, .agents/hooks/, ai-learnings/LEARNINGS.md, or the app (boot/GPU scoring), then STOP and wait for the user\'s approval before making any edits.';

  const logFile = path.join(stateDir, '.weekly_audit_hook.log');
  const BANNER_COOLDOWN_MS = 6 * 60 * 60 * 1000;

  function logFailure(reason) {
    try {
      fs.mkdirSync(stateDir, { recursive: true });
      fs.appendFileSync(logFile, new Date(now).toISOString() + ' range=' + rangeLabel + ' ' + reason + '\n', 'utf8');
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
      'WEEKLY USAGE AUDIT DUE (' + rangeLabel + '): ' +
      'The hook could not create the sidebar chat directly (' + reason + '). ' +
      'Immediately create it yourself via run_command using the Antigravity Conversations API ' +
      '($env:ANTIGRAVITY_LS_ADDRESS, $env:ANTIGRAVITY_CSRF_TOKEN, $env:ANTIGRAVITY_PROJECT_ID) ' +
      'with POST http://$env:ANTIGRAVITY_LS_ADDRESS/product.v1.ConversationService/CreateConversation, ' +
      'headers {"Content-Type":"application/json","Connect-Protocol-Version":"1","x-antigravity-csrf-token":$env:ANTIGRAVITY_CSRF_TOKEN}, ' +
      'and JSON body {"projectId":$env:ANTIGRAVITY_PROJECT_ID,"title":"' + title + '","model":"gemini-4-neon-low","prompt":[{"text":' + JSON.stringify(promptText) + '}]} ' +
      '(MUST use prompt: [{ text: ... }], NEVER initialPrompt, and confirm runState is RUN_STATE_RUNNING). ' +
      'Then print the one-click link [Open ' + title + '](conversation://<new-id>) for the user.';
    const userMsg = '**Weekly limit reset detected (' + rangeLabel + '):** creating the Weekly Usage Audit chat in the sidebar…';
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
            if (liveResetTime) {
              state.lastKnownResetTime = liveResetTime;
              state.lastAuditedResetTime = nextAuditedResetTime;
            }
            fs.writeFileSync(stateFile, JSON.stringify(state, null, 2), 'utf8');
          } catch (e) { /* ignore */ }
          emit({
            injectSteps: [{
              systemMessage: {
                systemMessage: 'Weekly Usage Audit chat created in sidebar.',
                metadata: {
                  user_markdown: '**Weekly limit reset detected:** started [' + title + '](conversation://' + newId + ') in the sidebar to review last week\'s exact quota window (' + rangeLabel + ') and propose optimizations (requires your approval before any changes).'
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

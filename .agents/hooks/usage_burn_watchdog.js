#!/usr/bin/env node
// usage_burn_watchdog.js - Antigravity Stop hook.
// Reads live 5-hour and weekly Gemini quota via `agy usage --json` (0 tokens).
// If the user is NOT burning fast enough to hit a limit before reset, exits silently (0 tokens).
// If burning fast enough to exhaust either the 5-hour or weekly quota early, automatically
// creates a new "Usage Pace Alert" conversation on gemini-4-neon-low (at most once per window)
// to analyze what burned the quota and teach strategies to lower usage without sacrificing
// code quality or coding volume.
// Never fails the turn: any error -> emits {} and exits 0.
'use strict';
const fs = require('fs');
const path = require('path');
const http = require('http');
const { execFileSync } = require('child_process');

const FIVE_H_MS = 5 * 60 * 60 * 1000;
const WEEK_MS = 7 * 24 * 60 * 60 * 1000;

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

function fetchLiveQuota() {
  const exe = findAgyExe();
  const out = execFileSync(exe, ['usage', '--json'], {
    encoding: 'utf8',
    timeout: 6000,
    windowsHide: true
  });
  const parsed = JSON.parse(out);
  const groups = (parsed && parsed.command && parsed.command.data && parsed.command.data.groups) || [];
  const gemini = groups.find((g) => /gemini/i.test(String(g.name || '')));
  if (!gemini || !Array.isArray(gemini.buckets)) return null;
  const weekly = gemini.buckets.find((b) => b.window === 'weekly' || b.id === 'gemini-weekly') || null;
  const fiveH = gemini.buckets.find((b) => b.window === '5h' || b.id === 'gemini-5h') || null;
  return { weekly, fiveH };
}

function evaluateBucket(bucket, windowMs, now, minUsed, lowRemainMs) {
  if (!bucket || typeof bucket.remaining_fraction !== 'number' || !bucket.reset_time) return null;
  const resetMs = Date.parse(bucket.reset_time);
  if (Number.isNaN(resetMs) || resetMs <= now) return null;
  const remainingMs = resetMs - now;
  const elapsedMs = Math.max(0, windowMs - remainingMs);
  const elapsedFrac = Math.min(1, elapsedMs / windowMs);
  const usedFrac = Math.max(0, Math.min(1, 1 - bucket.remaining_fraction));
  const projectedFrac = elapsedFrac > 0.05 ? (usedFrac / elapsedFrac) : 0;

  // Trigger only if genuinely burning fast enough to exhaust before reset:
  // 1) Meaningful usage already occurred (usedFrac >= minUsed) AND pace projects >= 115% before reset, OR
  // 2) Remaining quota <= 15% with substantial time still left before reset.
  const paceTooFast = usedFrac >= minUsed && elapsedFrac > 0.05 && projectedFrac >= 1.15;
  const criticallyLow = bucket.remaining_fraction <= 0.15 && remainingMs > lowRemainMs;
  if (!paceTooFast && !criticallyLow) return null;

  return {
    resetTime: bucket.reset_time,
    usedPct: Math.round(usedFrac * 100),
    remainingPct: Math.round(bucket.remaining_fraction * 100),
    elapsedPct: Math.round(elapsedFrac * 100),
    projectedPct: Math.round(projectedFrac * 100),
    hoursLeft: (remainingMs / 3600000).toFixed(1)
  };
}

try {
  let raw = '';
  try { raw = fs.readFileSync(0, 'utf8'); } catch (e) { emit({}); }
  if (!raw.trim()) emit({});
  const input = JSON.parse(raw);

  // Only run on main interactive chat turns that finished normally.
  if (input.terminationReason !== 'NO_TOOL_CALL') emit({});
  if (String(input.modelName || '').toLowerCase().includes('hydrogen')) emit({});

  // Avoid infinite loops if this chat itself is already a usage analysis chat.
  const firstPrompt = String(input.lastUserInput || '');
  if (/Usage Pace Alert|Weekly usage-limit reset audit/i.test(firstPrompt)) emit({});

  const quota = fetchLiveQuota();
  if (!quota) emit({});

  const now = Date.now();
  const repoRoot = path.resolve(__dirname, '..', '..');
  const stateDir = path.join(repoRoot, 'ai-learnings');
  const stateFile = path.join(stateDir, '.burn_watchdog_state.json');

  let state = { lastAlerted5hReset: null, lastAlertedWeeklyReset: null };
  try {
    if (fs.existsSync(stateFile)) {
      state = Object.assign(state, JSON.parse(fs.readFileSync(stateFile, 'utf8')) || {});
    }
  } catch (e) { /* use default */ }

  const alert5h = evaluateBucket(quota.fiveH, FIVE_H_MS, now, 0.35, 30 * 60 * 1000);
  const alertWeekly = evaluateBucket(quota.weekly, WEEK_MS, now, 0.25, 6 * 60 * 60 * 1000);

  const trigger5h = alert5h && state.lastAlerted5hReset !== alert5h.resetTime;
  const triggerWeekly = alertWeekly && state.lastAlertedWeeklyReset !== alertWeekly.resetTime;

  if (!trigger5h && !triggerWeekly) {
    emit({});
  }

  const addr = process.env.ANTIGRAVITY_LS_ADDRESS;
  const csrf = process.env.ANTIGRAVITY_CSRF_TOKEN;
  const proj = process.env.ANTIGRAVITY_PROJECT_ID;
  if (!addr || !csrf || !proj) emit({});

  const summaryParts = [];
  const labelParts = [];
  if (trigger5h) {
    labelParts.push('5-hour');
    summaryParts.push(
      '5-hour limit: ' + alert5h.usedPct + '% used (' + alert5h.remainingPct + '% left) with ' +
      alert5h.hoursLeft + 'h left until reset (' + alert5h.resetTime + '), window ' +
      alert5h.elapsedPct + '% elapsed (projected ' + alert5h.projectedPct + '%).'
    );
  }
  if (triggerWeekly) {
    labelParts.push('Weekly');
    summaryParts.push(
      'Weekly limit: ' + alertWeekly.usedPct + '% used (' + alertWeekly.remainingPct + '% left) with ' +
      alertWeekly.hoursLeft + 'h left until reset (' + alertWeekly.resetTime + '), window ' +
      alertWeekly.elapsedPct + '% elapsed (projected ' + alertWeekly.projectedPct + '%).'
    );
  }

  const dateStr = new Date(now).toISOString().slice(0, 10);
  const title = 'Usage Pace Alert (' + labelParts.join(' & ') + ' — ' + dateStr + ')';
  const promptText =
    'Usage Pace Alert (' + labelParts.join(' & ') + ', ' + dateStr + '). ' +
    'Live quota status: ' + summaryParts.join(' ') + ' ' +
    'Follow GEMINI.md and ai-learnings/LEARNINGS.md (plain English, user is not a coder). ' +
    'Launch ONE Gemini Hydrogen (Low) read-only investigator to scan the most recent Antigravity transcripts ' +
    '(C:\\Users\\epicv\\.gemini\\antigravity\\brain\\*\\.system_generated\\logs\\transcript.jsonl) for the active window ' +
    'and identify: (1) exactly which chats, helpers, or habits caused this fast burn; ' +
    '(2) concrete adjustments to make it to reset without hitting the limit early; ' +
    '(3) practical, plain-English strategies to minimize quota usage WITHOUT lowering code quality or reducing how much coding gets done. ' +
    'Present the findings and proposed rule/hook tweaks, then STOP and wait for the user\'s approval before making any edits.';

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
            if (trigger5h) state.lastAlerted5hReset = alert5h.resetTime;
            if (triggerWeekly) state.lastAlertedWeeklyReset = alertWeekly.resetTime;
            fs.writeFileSync(stateFile, JSON.stringify(state, null, 2), 'utf8');
          } catch (e) { /* ignore */ }
          emit({
            injectSteps: [{
              systemMessage: {
                systemMessage: 'Usage Pace Alert conversation created in sidebar.',
                metadata: {
                  user_markdown: '**Usage Pace Alert (' + labelParts.join(' & ') + '):** You are on pace to hit your quota before reset. Started [' + title + '](conversation://' + newId + ') in the sidebar to analyze what is burning quota and how to slow it down without hurting code quality.'
                }
              }
            }]
          });
          return;
        }
      } catch (e) { /* ignore */ }
      emit({});
    });
  });

  req.on('error', () => emit({}));
  req.on('timeout', () => { req.destroy(); emit({}); });
  req.write(body);
  req.end();
} catch (e) {
  emit({});
}

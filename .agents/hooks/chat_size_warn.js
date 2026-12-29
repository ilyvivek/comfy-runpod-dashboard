#!/usr/bin/env node
// chat_size_warn.js - Antigravity PreInvocation hook.
// 1. Zero-cost "Fresh Chat" escape hatch (invocationNum === 0).
// 2. Zero-cost expensive-model seatbelt: warns/blocks models above Neon Low once,
//    allowing an intentional override on the next reply for the rest of the chat.
// 3. Fast-path status digest for short status queries (invocationNum === 0).
// 4. Single-read streak nudge (invocationNum > 0).
// 5. Chat/helper size warning + >1h idle cache-expiry warning (invocationNum === 0).
// Never fails the prompt: any error -> emits {} and exits 0.
'use strict';
const fs = require('fs');
const path = require('path');
const http = require('http');
const { execSync } = require('child_process');

function emit(obj) {
  process.stdout.write(JSON.stringify(obj) + '\n');
  process.exit(0);
}

function handleFreshChat(input) {
  const addr = process.env.ANTIGRAVITY_LS_ADDRESS;
  const csrf = process.env.ANTIGRAVITY_CSRF_TOKEN;
  const proj = process.env.ANTIGRAVITY_PROJECT_ID;
  if (!addr || !csrf || !proj) {
    emit({
      terminationBehavior: 'terminate',
      injectSteps: [{
        systemMessage: {
          systemMessage: 'Fresh Chat could not auto-create.',
          metadata: {
            user_markdown: '**Fresh Chat:** could not reach local Conversations API — please click **New Chat** in the sidebar to avoid rebuilding an expired cache.'
          }
        }
      }]
    });
    return;
  }

  const [host, portStr] = addr.split(':');
  const body = JSON.stringify({
    projectId: proj,
    title: 'Fresh continuation',
    model: 'gemini-4-neon-low',
    prompt: [{
      text: 'Continue from previous conversation ' + (input.conversationId || '') +
        ' (transcript: ' + (input.transcriptPath || '') +
        '). Read only the last ~40 lines of that transcript to pick up where we left off, then continue helping the user in plain English.'
    }]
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
          emit({
            terminationBehavior: 'terminate',
            injectSteps: [{
              systemMessage: {
                systemMessage: 'Fresh Chat started.',
                metadata: {
                  user_markdown: '**Fresh Chat created** (zero tokens billed here): [Open new chat](conversation://' + newId + ')'
                }
              }
            }]
          });
          return;
        }
      } catch (e) { /* fall through */ }
      emit({
        terminationBehavior: 'terminate',
        injectSteps: [{
          systemMessage: {
            systemMessage: 'Fresh Chat could not auto-create.',
            metadata: {
              user_markdown: '**Fresh Chat:** could not reach local Conversations API — please click **New Chat** in the sidebar to avoid rebuilding an expired cache.'
            }
          }
        }]
      });
    });
  });

  req.on('error', () => {
    emit({
      terminationBehavior: 'terminate',
      injectSteps: [{
        systemMessage: {
          systemMessage: 'Fresh Chat could not auto-create.',
          metadata: {
            user_markdown: '**Fresh Chat:** could not reach local Conversations API — please click **New Chat** in the sidebar to avoid rebuilding an expired cache.'
          }
        }
      }]
    });
  });
  req.on('timeout', () => { req.destroy(); });
  req.write(body);
  req.end();
}

function isAllowedCheapModel(modelName) {
  const m = String(modelName || '').trim().toLowerCase();
  if (!m || m === 'auto') return true;
  if (m.includes('hydrogen') || m.includes('flash')) return true;
  if (m === 'gemini-4-neon-low' || m === 'gemini neon (low)' || m === 'orchestrator (neon)') return true;
  return false;
}

function checkExpensiveModel(input) {
  const modelName = String(input.modelName || '').trim();
  if (isAllowedCheapModel(modelName)) return false;

  const modelLower = modelName.toLowerCase();
  const convId = String(input.conversationId || 'default');
  const artDir = input.artifactDirectoryPath;
  const scratchDir = artDir ? path.join(artDir, 'scratch') : path.join(require('os').tmpdir(), 'crd_model_guard');
  const stateFile = path.join(scratchDir, '.model_guard_state.json');

  let state = {};
  try {
    if (fs.existsSync(stateFile)) {
      state = JSON.parse(fs.readFileSync(stateFile, 'utf8')) || {};
    }
  } catch (e) { state = {}; }

  const entry = state[convId] || { warnedModel: '', approvedModels: [] };
  if (!Array.isArray(entry.approvedModels)) entry.approvedModels = [];

  try {
    const overrideFile = path.join(require('os').tmpdir(), 'crd_model_guard', 'handoff_overrides.json');
    if (fs.existsSync(overrideFile)) {
      const overrides = JSON.parse(fs.readFileSync(overrideFile, 'utf8')) || {};
      if (typeof overrides[convId] === 'string' && overrides[convId].toLowerCase() === modelLower) {
        if (!entry.approvedModels.includes(modelLower)) entry.approvedModels.push(modelLower);
        state[convId] = entry;
        fs.mkdirSync(scratchDir, { recursive: true });
        fs.writeFileSync(stateFile, JSON.stringify(state), 'utf8');
        return false;
      }
    }
  } catch (e) { /* ignore override read errors */ }

  if (entry.approvedModels.includes(modelLower)) {
    return false;
  }

  if (entry.warnedModel === modelLower) {
    entry.approvedModels.push(modelLower);
    entry.warnedModel = '';
    state[convId] = entry;
    try {
      fs.mkdirSync(scratchDir, { recursive: true });
      fs.writeFileSync(stateFile, JSON.stringify(state), 'utf8');
    } catch (e) { /* allow through even if state write fails */ }
    return false;
  }

  entry.warnedModel = modelLower;
  state[convId] = entry;
  try {
    fs.mkdirSync(scratchDir, { recursive: true });
    fs.writeFileSync(stateFile, JSON.stringify(state), 'utf8');
  } catch (e) { /* still warn */ }

  emit({
    terminationBehavior: 'terminate',
    injectSteps: [{
      systemMessage: {
        systemMessage: 'Model guard blocked expensive model ' + modelName + '.',
        metadata: {
          user_markdown: '**Model check (zero tokens billed):** this chat is set to **' + modelName +
            '** (above Gemini Neon Low). Switch the model picker to **Gemini Neon (Low)** before replying, OR send any reply (like `go ahead`) to intentionally override and run both messages on **' + modelName + '** for the rest of this chat.'
        }
      }
    }]
  });
  return true;
}

function checkSingleReadStreak(tp) {
  if (!tp || !fs.existsSync(tp)) return null;
  const lines = fs.readFileSync(tp, 'utf8').split('\n');
  const toolTurns = [];
  for (let i = lines.length - 1; i >= 0 && toolTurns.length < 2; i--) {
    const line = lines[i];
    if (!line || line.indexOf('"PLANNER_RESPONSE"') < 0) continue;
    let e;
    try { e = JSON.parse(line); } catch (x) { continue; }
    if (!e || e.type !== 'PLANNER_RESPONSE') continue;
    const calls = e.toolCalls || e.tool_calls;
    if (Array.isArray(calls) && calls.length > 0) {
      toolTurns.push(calls);
    }
  }
  if (toolTurns.length === 2 &&
      toolTurns[0].length === 1 && toolTurns[0][0] && toolTurns[0][0].name === 'read_file' &&
      toolTurns[1].length === 1 && toolTurns[1][0] && toolTurns[1][0].name === 'read_file') {
    return 'Batching reminder: your last 2 turns were single read_file calls. Batch independent read_file calls into one turn to save quota.';
  }
  return null;
}

try {
  let raw = '';
  try { raw = fs.readFileSync(0, 'utf8'); } catch (e) { emit({}); }
  if (!raw.trim()) emit({});
  const input = JSON.parse(raw);
  const tp = input && input.transcriptPath;

  // Single-read streak nudge on follow-up invocations
  if (input.invocationNum > 0) {
    const nudge = checkSingleReadStreak(tp);
    if (nudge) {
      emit({ injectSteps: [{ systemMessage: { systemMessage: nudge } }] });
    }
    emit({});
  }

  if (input.invocationNum !== 0) emit({});

  const userText = String(input.lastUserInput || '').trim();
  if (userText.toLowerCase() === 'fresh chat') {
    handleFreshChat(input);
    return;
  }

  if (checkExpensiveModel(input)) return;

  const injectSteps = [];

  // Fast-path status digest for short status checks
  if (/^(git status|status|what'?s running|any pods( up| running)?|check pods)\??$/i.test(userText)) {
    try {
      const gitOut = execSync('git status --short', { timeout: 1000, encoding: 'utf8' }).trim();
      const digest = gitOut ? ('Fast status digest (git status --short):\n' + gitOut) : 'Fast status digest (git status --short): working tree clean.';
      injectSteps.push({ systemMessage: { systemMessage: digest } });
    } catch (e) { /* ignore */ }
  }

  if (!tp || !fs.existsSync(tp)) {
    emit(injectSteps.length ? { injectSteps } : {});
  }

  let turns = 0;
  let totalCtx = 0;
  let latest = 0;
  let lastTs = 0;
  const lines = fs.readFileSync(tp, 'utf8').split('\n');
  for (const line of lines) {
    if (!line || line.indexOf('"PLANNER_RESPONSE"') < 0) continue;
    let e;
    try { e = JSON.parse(line); } catch (x) { continue; }
    if (!e || e.type !== 'PLANNER_RESPONSE') continue;
    const tsRaw = e.timestamp || e.createdAt || e.created_at;
    if (tsRaw) {
      const parsedTs = Date.parse(tsRaw);
      if (!Number.isNaN(parsedTs)) lastTs = parsedTs;
    }
    const hasTokens = e.input_tokens !== undefined || e.cache_read_tokens !== undefined;
    if (!hasTokens) continue;
    const ctx = Number(e.input_tokens || 0) + Number(e.cache_read_tokens || 0);
    turns++;
    totalCtx += ctx;
    latest = ctx;
  }

  if (!turns) {
    emit(injectSteps.length ? { injectSteps } : {});
  }

  if (!lastTs) {
    try { lastTs = fs.statSync(tp).mtimeMs; } catch (e) { lastTs = 0; }
  }

  const avg = totalCtx / turns;
  const isHelper = String(input.modelName || '').toLowerCase().includes('hydrogen');
  const hardCutoff = !isHelper && (turns >= 40 || latest > 150000 || avg > 100000);
  const sizeExceeded = isHelper
    ? (turns > 35 || avg > 100000)
    : (turns >= 30 || avg > 85000 || hardCutoff);
  const idleExpired = lastTs > 0 && (Date.now() - lastTs > 60 * 60 * 1000) && latest > 50000;

  if (!sizeExceeded && !idleExpired) {
    emit(injectSteps.length ? { injectSteps } : {});
  }

  // Debounce soft size warning in artifactDirectoryPath/scratch/.chat_size_warn_state.json
  // Hard cutoff (>=40 main steps / >100k avg / >150k latest) is NEVER suppressed by soft debounce.
  const convId = String(input.conversationId || 'default');
  const artDir = input.artifactDirectoryPath;
  let shouldWarnSize = sizeExceeded;
  if (sizeExceeded && !hardCutoff && artDir) {
    const scratchDir = path.join(artDir, 'scratch');
    const stateFile = path.join(scratchDir, '.chat_size_warn_state.json');
    let state = {};
    try {
      if (fs.existsSync(stateFile)) {
        state = JSON.parse(fs.readFileSync(stateFile, 'utf8')) || {};
      }
    } catch (e) { state = {}; }
    const lastWarned = Number(state[convId] || 0);
    if (lastWarned > 0 && turns < lastWarned + 10) {
      shouldWarnSize = false;
    } else {
      try {
        fs.mkdirSync(scratchDir, { recursive: true });
        state[convId] = turns;
        fs.writeFileSync(stateFile, JSON.stringify(state), 'utf8');
      } catch (e) { /* still emit warning if state write fails */ }
    }
  }

  if (!shouldWarnSize && !idleExpired) {
    emit(injectSteps.length ? { injectSteps } : {});
  }

  const k = (n) => Math.round(n / 1000) + 'k';
  const partsModel = [];
  const partsUser = [];

  if (idleExpired) {
    partsModel.push('Idle >1h with ' + k(latest) + ' context: prompt cache has likely expired.');
    partsUser.push('**Cache expired (idle >1h, ' + k(latest) + ' context):** type **`Fresh Chat`** (instant zero-cost jump) or **`New Chat`** (full hand-off).');
  }
  if (shouldWarnSize) {
    const role = isHelper ? 'Helper' : 'Chat';
    if (hardCutoff) {
      partsModel.push('HARD CHAT CUTOFF (' + turns + ' AI steps, latest ' + k(latest) + ', avg ' + k(avg) + ' context): finish this current reply and any active helper, then AUTOMATICALLY run the full /newchat hand-off (.agents/skills/newchat/SKILL.md) INCLUDING auto-creating the new interactive top-level chat via Antigravity\'s Conversations API and printing the one-click Open new chat link. Do not take new work in this chat.');
      partsUser.push('**Hard chat cutoff reached (' + turns + ' steps, avg ' + k(avg) + ' context):** after this reply/helper finishes, Antigravity will automatically create a new chat with a full hand-off and give you an **Open new chat** link.');
    } else {
      partsModel.push(role + ' size heads-up: ' + turns + ' AI steps, latest ' + k(latest) + ' context (avg ' + k(avg) + '). Tell the user in one line at the start of your reply, finish the current task, and do not start new asks here (hard auto-handoff cutoff is at 40 steps / 100k avg).');
      partsUser.push('**' + role + ' size heads-up:** ' + turns + ' AI steps (latest ' + k(latest) + ', avg ' + k(avg) + ' context). Finish the current task here; hard auto-handoff triggers at 40 steps / 100k avg.');
    }
  }

  injectSteps.push({
    systemMessage: {
      systemMessage: partsModel.join(' '),
      metadata: {
        user_markdown: partsUser.join('\n\n')
      }
    }
  });

  emit({ injectSteps });
} catch (e) {
  emit({});
}

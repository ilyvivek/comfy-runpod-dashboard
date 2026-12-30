#!/usr/bin/env node
// chat_size_warn.js - UserPromptSubmit hook (port of .agents/hooks/chat_size_warn.js).
// 1. "Fresh Chat": blocked at zero cost with a ready-to-paste line for a new chat.
// 2. Costly-model guard: anything pricier than Sonnet/Haiku/Opus is blocked once.
// 3. git status digest for short status questions.
// 4. Chat size heads-up / hard cutoff and >1h idle warning.
// Never fails the prompt: any problem -> silent, exit 0.
'use strict';
const { execFileSync } = require('child_process');
const lib = require('./lib');

function block(reason) { lib.emit({ decision: 'block', reason, suppressOriginalPrompt: false }); }

function main() {
  const input = lib.readInput();
  if (input.agent_id) return;
  const prompt = String(input.prompt || '').trim();
  if (!prompt || prompt.startsWith('<task-notification')) return;
  const tp = input.transcript_path;
  const session = input.session_id || 'default';

  if (/^fresh chat$/i.test(prompt)) {
    block('Fresh Chat (nothing was billed). I cannot open a chat myself: click New Chat, then paste this line:\n\n' +
      'Continue from my previous chat. Transcript: ' + (tp || '(not available)') +
      ' - read only its last ~40 user/assistant lines (cut long lines) to pick up where we left off, then keep helping me in plain English.');
    return;
  }

  const stats = lib.transcriptStats(tp, false);
  const stateName = 'chat_' + session;
  const state = lib.loadState(stateName);

  const model = String(input.model || stats.lastModel || state.model || '').toLowerCase();
  if (model && !/sonnet|haiku|opus|^default$/.test(model)) {
    state.approved = state.approved || [];
    if (!state.approved.includes(model)) {
      if (state.warned === model) {
        state.approved.push(model);
        state.warned = '';
        lib.saveState(stateName, state);
      } else {
        state.warned = model;
        lib.saveState(stateName, state);
        block('Model check (nothing was billed): this chat is using ' + model + ', which costs more than Opus. Switch with /model before sending again, OR just send your message again to keep ' + model + ' for the rest of this chat.');
        return;
      }
    }
  }

  const forModel = [];
  const forUser = [];

  if (/^(git status|status|what'?s running|any pods( up| running)?|check pods)\??$/i.test(prompt)) {
    try {
      const out = execFileSync('git', ['status', '--short'], { cwd: lib.REPO_ROOT, timeout: 2000, encoding: 'utf8', windowsHide: true, stdio: ['ignore', 'pipe', 'ignore'] }).trim();
      forModel.push(out ? 'Fast status digest (git status --short):\n' + out.slice(0, 3000) : 'Fast status digest (git status --short): working tree clean.');
    } catch (e) { /* skip digest */ }
  }

  const { turns, latest, avg, lastTs } = stats;
  if (turns) {
    const k = (n) => Math.round(n / 1000) + 'k';
    const hard = turns >= 40 || latest > 150000 || avg > 100000;
    let warnSize = hard || turns >= 30 || avg > 85000;
    if (warnSize && !hard) {
      if (state.lastSoft && turns < state.lastSoft + 10) warnSize = false;
      else { state.lastSoft = turns; lib.saveState(stateName, state); }
    }
    if (lastTs && Date.now() - lastTs > 3600000 && latest > 50000) {
      forModel.push('Idle >1h with ' + k(latest) + ' context: prompt cache has likely expired.');
      forUser.push('Cache expired (idle over 1h, ' + k(latest) + ' context): type "Fresh Chat" (free jump to a new chat) or "New Chat" (full hand-off).');
    }
    if (warnSize && hard) {
      forModel.push('HARD CHAT CUTOFF (' + turns + ' AI steps, latest ' + k(latest) + ', avg ' + k(avg) + ' context): finish this reply and any active helper, then run the full /newchat hand-off (.claude/commands/newchat.md) INCLUDING the Suggested task button. Take no new work in this chat. Tell the user in one line.');
      forUser.push('Hard chat cutoff reached (' + turns + ' steps, avg ' + k(avg) + ' context): after this reply finishes, Claude will write a full hand-off with a Suggested task for a new chat.');
    } else if (warnSize) {
      forModel.push('Chat size heads-up: ' + turns + ' AI steps, latest ' + k(latest) + ' context (avg ' + k(avg) + '). This is ONLY a quiet warning, keep working, do not suggest a new chat yet - the hard cutoff is 40 steps / 100k average.');
      forUser.push('Chat size heads-up: ' + turns + ' AI steps (latest ' + k(latest) + ', avg ' + k(avg) + ' context). Keep going; hand-off triggers at 40 steps / 100k average.');
    }
  }

  if (!forModel.length && !forUser.length) return;
  const out = {};
  if (forUser.length) out.systemMessage = forUser.join('\n\n');
  if (forModel.length) out.hookSpecificOutput = { hookEventName: 'UserPromptSubmit', additionalContext: forModel.join('\n\n') };
  lib.emit(out);
}

try { main(); } catch (e) { /* never fail the prompt */ }

#!/usr/bin/env node
// usage_guards.js - PreToolUse hook (port of .agents/hooks/usage_guards.js).
//   Agent: opus/fable (or an inherited model on general helpers) -> sonnet
//   SendMessage: denied if that helper is past 35 steps or 100k average context
//   Bash/PowerShell: the main chat may not RUN build_exe.bat or scripts/test/run.py
//   Sleep / TaskOutput polling: more than 2 per chat (or per helper) denied
//   Read: 3rd identical read of an unchanged file+range denied
// Fails open: any error -> no output, exit 0.
'use strict';
const fs = require('fs');
const path = require('path');
const lib = require('./lib');

function decide(decision, reason, updatedInput) {
  const out = { hookEventName: 'PreToolUse', permissionDecision: decision, permissionDecisionReason: reason };
  if (updatedInput) out.updatedInput = updatedInput;
  lib.emit({ hookSpecificOutput: out });
}

function subagentDir(input) {
  return String(input.transcript_path || '').replace(/\.jsonl$/i, '') + '/subagents';
}

// SendMessage may address a helper by id or by name.
function findHelperTranscript(input, to) {
  const dir = subagentDir(input);
  if (!fs.existsSync(dir)) return null;
  const id = String(to).replace(/[^\w-]/g, '');
  const direct = path.join(dir, 'agent-' + id + '.jsonl');
  if (id && fs.existsSync(direct)) return direct;
  let best = null, bestTime = 0;
  for (const f of fs.readdirSync(dir)) {
    if (!f.endsWith('.meta.json')) continue;
    let meta; try { meta = JSON.parse(fs.readFileSync(path.join(dir, f), 'utf8')); } catch (e) { continue; }
    if (meta.name !== to && meta.description !== to) continue;
    const tp = path.join(dir, f.replace(/\.meta\.json$/, '.jsonl'));
    if (!fs.existsSync(tp)) continue;
    const t = fs.statSync(tp).mtimeMs;
    if (t > bestTime) { best = tp; bestTime = t; }
  }
  return best;
}

function compactedSince(tp, since) {
  for (const line of lib.transcriptLines(tp)) {
    if (line.indexOf('compact_boundary') < 0) continue;
    let e; try { e = JSON.parse(line); } catch (x) { continue; }
    if (e.subtype === 'compact_boundary' && Date.parse(e.timestamp) > since) return true;
  }
  return false;
}

function main() {
  const input = lib.readInput();
  const tool = String(input.tool_name || '');
  const args = input.tool_input || {};
  const stateName = 'guards_' + (input.session_id || 'default') + (input.agent_id ? '_' + input.agent_id : '');

  if (tool === 'Agent' || tool === 'Task') {
    if (args.subagent_type === 'fork') return;
    const model = String(args.model || '');
    const costly = /opus|fable/i.test(model);
    const inherits = !model && [undefined, '', 'general-purpose', 'claude', 'Plan'].includes(args.subagent_type);
    if (costly || inherits) {
      decide('allow', 'Usage guard: helpers run on Sonnet (ai-learnings/LEARNINGS.md).', Object.assign({}, args, { model: 'sonnet' }));
    }
    return;
  }

  if (tool === 'SendMessage') {
    const tp = args.to && findHelperTranscript(input, args.to);
    if (!tp) return;
    const s = lib.transcriptStats(tp, true);
    if (s.turns > 35 || s.avg > 100000) {
      decide('deny', 'Helper is at ' + s.turns + ' steps, ' + Math.round(s.avg / 1000) + 'k average context (limit 35 steps / 100k). Start a fresh Sonnet helper with a short hand-off summary instead of continuing this one.');
    }
    return;
  }

  const cmd = typeof args.command === 'string' ? args.command : '';
  const isPs = tool === 'PowerShell';

  if (cmd && !input.agent_id && lib.runsBuildOrHarness(cmd, isPs, true)) {
    decide('deny', 'Usage guard: the main chat must not run build_exe.bat or scripts/test/run.py itself - delegate to the implementer (build) or harness-runner helper.');
    return;
  }

  const sleeps = cmd && lib.parseCommand(cmd, isPs).list.some((s) => s.name === 'sleep' || s.name === 'start-sleep');
  if (sleeps || tool === 'TaskOutput') {
    const st = lib.loadState(stateName);
    st.polls = (st.polls || 0) + 1;
    lib.saveState(stateName, st);
    if (st.polls > 2) {
      decide('deny', 'Polling blocked (more than 2 sleep/status checks) - run the long job in the background and wait for its notification, or use .claude/tools/stall_watch.js.');
    }
    return;
  }

  if (tool === 'Read' && args.file_path) {
    let mtime;
    try { mtime = fs.statSync(args.file_path).mtimeMs; } catch (e) { return; }
    const key = [String(args.file_path).replace(/\\/g, '/').toLowerCase(), args.offset || '', args.limit || '', args.pages || ''].join('|');
    const st = lib.loadState(stateName);
    st.reads = st.reads || {};
    let r = st.reads[key];
    if (!r || r.mtime !== mtime) r = { n: 0, mtime, since: Date.now() };
    if (r.n >= 2) {
      const tp = input.agent_id ? subagentDir(input) + '/agent-' + input.agent_id + '.jsonl' : input.transcript_path;
      if (compactedSince(tp, r.since)) r = { n: 0, mtime, since: Date.now() };
      else {
        decide('deny', 'Blocked the 3rd identical Read of this unchanged file and range - use what you already read, or Grep for the part you need. (For an Edit, the earlier Read still counts.)');
        return;
      }
    }
    r.n++;
    st.reads[key] = r;
    lib.saveState(stateName, st);
  }
}

try { main(); } catch (e) { /* fail open */ }

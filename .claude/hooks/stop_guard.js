#!/usr/bin/env node
// stop_guard.js - Stop hook (port of .agents/hooks/stop_guard.js).
// 1. Keeps dist\ComfyRunPodDashboard.exe open when a turn finishes idle. Set CRD_HOOK_NO_LAUNCH=1 to skip.
// 2. Forgot-to-rebuild / forgot-to-commit guard for files edited in THIS chat (at most once per turn).
// Silent while background tasks are running. Fails open.
'use strict';
const fs = require('fs');
const path = require('path');
const { execFileSync, spawn } = require('child_process');
const lib = require('./lib');

const REPO_ROOT = lib.REPO_ROOT;
const REPO_NORM = REPO_ROOT.replace(/\\/g, '/').toLowerCase();
const EXE = path.join(REPO_ROOT, 'dist', 'ComfyRunPodDashboard.exe');

function toRepoRel(fp) {
  if (!fp) return '';
  let n = String(fp).replace(/\\/g, '/').replace(/\/+/g, '/');
  n = n.replace(/^\/([a-z])\//i, '$1:/');
  if (n.toLowerCase().startsWith(REPO_NORM + '/')) return n.slice(REPO_NORM.length + 1);
  if (!/^[a-z]:\//i.test(n) && !n.startsWith('/')) return n.replace(/^\.\//, '');
  return '';
}

function inspectTranscript(tp) {
  const edited = new Set();
  const bundled = new Set();
  let lastBundledIdx = -1, lastBuildIdx = -1, lastBundledTs = 0, idx = 0, lastPrompt = '';
  for (const line of lib.transcriptLines(tp)) {
    const isA = line.indexOf('"type":"assistant"') >= 0;
    if (!isA && line.indexOf('"type":"user"') < 0) continue;
    let e; try { e = JSON.parse(line); } catch (x) { continue; }
    if (!e || e.isSidechain || !e.message) continue;
    const content = e.message.content;
    if (e.type === 'user') {
      if (e.isMeta || e.isCompactSummary) continue;
      let text = typeof content === 'string' ? content
        : (Array.isArray(content) ? content.filter((b) => b.type === 'text').map((b) => b.text).join('\n') : '');
      text = text.trim();
      if (text && !/^<(task-notification|system-reminder|local-command)/.test(text)) lastPrompt = text;
      continue;
    }
    if (e.type !== 'assistant' || !Array.isArray(content)) continue;
    for (const c of content) {
      if (c.type !== 'tool_use') continue;
      idx++;
      const args = c.input || {};
      if (/^(Edit|Write|MultiEdit|NotebookEdit)$/.test(c.name)) {
        const rel = toRepoRel(args.file_path || args.notebook_path);
        const low = rel.toLowerCase();
        // Skip live data, temp and ai-learnings (retro logs are committed together with code).
        if (!rel || low.startsWith('dist/') || low.startsWith('ai-learnings/') || low.startsWith('.claude/state/') || low.includes('/scratch')) continue;
        edited.add(rel);
        if (/^(backend|frontend|workflows)\//i.test(rel)) {
          bundled.add(rel);
          lastBundledIdx = idx;
          lastBundledTs = Date.parse(e.timestamp) || lastBundledTs;
        }
      } else if (typeof args.command === 'string' && /build_exe/i.test(args.command)) {
        if (lib.runsBuildOrHarness(args.command, c.name === 'PowerShell', false)) lastBuildIdx = idx;
      }
    }
  }
  let needsBuild = bundled.size > 0 && lastBundledIdx > lastBuildIdx;
  // A helper may have built: an exe newer than the last bundled edit counts as rebuilt.
  if (needsBuild && lastBundledTs) {
    try { if (fs.statSync(EXE).mtimeMs > lastBundledTs) needsBuild = false; } catch (e) { /* no exe */ }
  }
  return { edited: Array.from(edited), bundled: Array.from(bundled), needsBuild, lastPrompt };
}

function gitStatus(paths) {
  try {
    return execFileSync('git', ['status', '--porcelain', '--'].concat(paths), {
      cwd: REPO_ROOT, encoding: 'utf8', timeout: 4000, windowsHide: true, stdio: ['ignore', 'pipe', 'ignore']
    }).split(/\r?\n/).filter((l) => l.trim()).map((l) => l.slice(3).trim());
  } catch (e) { return []; }
}

function isAppOrBuildOrHarnessRunning() {
  try {
    const tl = execFileSync('tasklist', ['/FI', 'IMAGENAME eq ComfyRunPodDashboard.exe', '/NH'], { encoding: 'utf8', timeout: 3000, windowsHide: true });
    if (/ComfyRunPodDashboard\.exe/i.test(tl)) return true;
    const ps = execFileSync('powershell', ['-NoProfile', '-Command',
      "Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.ProcessId -ne $PID -and ($_.Name -match 'pyinstaller' -or ($_.CommandLine -and $_.CommandLine -match 'build_exe\\.bat|scripts[\\\\/]test[\\\\/]run\\.py|pyinstaller')) } | Select-Object -First 1 -ExpandProperty ProcessId"
    ], { encoding: 'utf8', timeout: 4000, windowsHide: true });
    return String(ps || '').trim().length > 0;
  } catch (e) {
    return true; // cannot tell: do not launch
  }
}

function maybeLaunchApp() {
  if (process.env.CRD_HOOK_NO_LAUNCH === '1') return;
  if (!fs.existsSync(EXE)) return;
  if (isAppOrBuildOrHarnessRunning()) return;
  try {
    spawn(EXE, [], { cwd: path.dirname(EXE), detached: true, stdio: 'ignore', windowsHide: false }).unref();
  } catch (e) { /* silent */ }
}

function main() {
  const input = lib.readInput();
  if (input.agent_id || !input.transcript_path) return;
  if (Array.isArray(input.background_tasks) && input.background_tasks.length) return;

  const info = inspectTranscript(input.transcript_path);
  if (!info.needsBuild && !gitStatus(['backend', 'frontend', 'workflows']).length) maybeLaunchApp();

  if (input.stop_hook_active === true) return;
  if (/(^|[\s>])(\/newchat|new\s+chat|\/switchcoders|switch\s+coders)\b/i.test(info.lastPrompt.slice(0, 400))) return;
  if (!info.edited.length) return;

  const uncommitted = gitStatus(info.edited);
  const files = info.bundled.slice(0, 5).join(', ');
  let reason = '';
  if (info.needsBuild) {
    reason = 'Stop guard: you changed bundled app file(s) (' + files + ') without rebuilding the exe afterwards' +
      (uncommitted.length ? ', and file(s) are still uncommitted (' + uncommitted.slice(0, 5).join(', ') + ')' : '') +
      '. Rebuild via the implementer helper (/build, verify the RESULT line)' + (uncommitted.length ? ', then commit and push' : '') + ' before finishing.';
  } else if (uncommitted.length) {
    reason = 'Stop guard: you edited repo file(s) in this chat that are still uncommitted (' + uncommitted.slice(0, 6).join(', ') +
      '). Stage those explicit paths, commit, and push to origin main before finishing.';
  }
  if (reason) {
    lib.emit({ decision: 'block', reason: reason + ' If you are deliberately waiting for the user (a question or a plan approval), say so and finish.' });
  }
}

try { main(); } catch (e) { /* never fail the turn */ }

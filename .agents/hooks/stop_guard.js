#!/usr/bin/env node
// stop_guard.js - Antigravity Stop hook.
// 1. Keeps the dashboard open via scripts\launch_dashboard.vbs (pythonw.exe, hidden) when a turn finishes idle (zero AI tokens).
//    Skips launching if the app (desktop_app.py or exe), a build, or the test harness is already running.
// 2. Forgot-to-commit guard (fires at most once per turn via continuationActive):
//    checks only files edited/written in THIS chat's transcript.
// Never fails the turn: any error -> emits {} and exits 0.
'use strict';
const fs = require('fs');
const path = require('path');
const { execFileSync, spawn } = require('child_process');

const REPO_ROOT = path.resolve(__dirname, '..', '..');
const REPO_NORM = REPO_ROOT.replace(/\\/g, '/').toLowerCase();

function emit(obj) {
  process.stdout.write(JSON.stringify(obj) + '\n');
  process.exit(0);
}

function unquote(v) {
  if (typeof v !== 'string') return v;
  const t = v.trim();
  if ((t.startsWith('"') && t.endsWith('"')) || t === 'true' || t === 'false') {
    try { return JSON.parse(t); } catch (e) { return v; }
  }
  return v;
}

function toRepoRel(fp) {
  if (!fp) return '';
  let n = String(fp).trim().replace(/^["']|["']$/g, '').replace(/\\/g, '/').replace(/\/+/g, '/');
  if (n.toLowerCase().startsWith(REPO_NORM + '/')) return n.slice(REPO_NORM.length + 1);
  if (!/^[a-z]:\//i.test(n) && !n.startsWith('/')) return n.replace(/^\.\//, '');
  return '';
}

function isAppOrBuildOrHarnessRunning() {
  try {
    const tl = execFileSync('tasklist', ['/FI', 'IMAGENAME eq ComfyRunPodDashboard.exe', '/NH'], {
      encoding: 'utf8',
      timeout: 3000,
      windowsHide: true
    });
    if (/ComfyRunPodDashboard\.exe/i.test(tl)) return true;
  } catch (e) { /* continue to process check */ }
  try {
    const ps = execFileSync(
      'powershell',
      [
        '-NoProfile',
        '-Command',
        "Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.ProcessId -ne $PID -and ($_.Name -match 'pyinstaller' -or ($_.CommandLine -and $_.CommandLine -match 'desktop_app\\.py|build_exe\\.bat|scripts[\\\\/]test[\\\\/]run\\.py|pyinstaller')) } | Select-Object -First 1 -ExpandProperty ProcessId"
      ],
      { encoding: 'utf8', timeout: 4000, windowsHide: true }
    );
    if (String(ps || '').trim().length > 0) return true;
  } catch (e) { /* assume not running */ }
  return false;
}

function maybeLaunchApp(fullyIdle) {
  if (fullyIdle === false) return;
  if (process.env.CRD_HOOK_NO_LAUNCH === '1') return;
  const vbsPath = path.join(REPO_ROOT, 'scripts', 'launch_dashboard.vbs');
  if (!fs.existsSync(vbsPath)) return;
  if (isAppOrBuildOrHarnessRunning()) return;
  try {
    const child = spawn('wscript.exe', [vbsPath], {
      cwd: REPO_ROOT,
      detached: true,
      stdio: 'ignore',
      windowsHide: true
    });
    child.unref();
  } catch (e) { /* fail silently */ }
}

function inspectTranscript(tp) {
  const edited = new Set();
  const bundledEdited = new Set();
  let lastBundledEditIdx = -1;
  let lastBuildIdx = -1;
  if (!tp || !fs.existsSync(tp)) {
    return { edited: [], bundledEdited: [], needsBuild: false };
  }
  const lines = fs.readFileSync(tp, 'utf8').split('\n');
  let stepIdx = 0;
  for (const line of lines) {
    if (!line || line.indexOf('"PLANNER_RESPONSE"') < 0) continue;
    let e;
    try { e = JSON.parse(line); } catch (x) { continue; }
    if (!e || e.type !== 'PLANNER_RESPONSE') continue;
    stepIdx++;
    const calls = Array.isArray(e.tool_calls) ? e.tool_calls : [];
    for (const c of calls) {
      const nm = String(c.name || '').toLowerCase();
      const args = c.args || {};
      if (nm === 'edit_file' || nm === 'write_file') {
        const rel = toRepoRel(unquote(args.Path || args.path || ''));
        if (!rel) continue;
        const low = rel.toLowerCase();
        // Skip live data, temp, and ai-learnings (retro logs are committed together with code)
        if (low.startsWith('dist/') || low.startsWith('ai-learnings/') || low.includes('/scratch/')) continue;
        edited.add(rel);
        if (/^(backend|frontend|workflows)\//i.test(rel)) {
          bundledEdited.add(rel);
          lastBundledEditIdx = stepIdx;
        }
      } else if (nm === 'run_command') {
        const cmd = String(unquote(args.CommandLine || args.command || ''));
        if (/build_exe(\.bat)?\b/i.test(cmd)) {
          lastBuildIdx = stepIdx;
        }
      }
    }
  }
  return {
    edited: Array.from(edited),
    bundledEdited: Array.from(bundledEdited),
    needsBuild: lastBundledEditIdx > lastBuildIdx && bundledEdited.size > 0
  };
}

function getUncommitted(files) {
  if (!files.length) return [];
  try {
    const out = execFileSync('git', ['status', '--porcelain', '--'].concat(files), {
      cwd: REPO_ROOT,
      encoding: 'utf8',
      timeout: 4000,
      windowsHide: true
    });
    return out
      .split(/\r?\n/)
      .map((l) => l.trim())
      .filter(Boolean)
      .map((l) => l.slice(2).trim());
  } catch (e) {
    return [];
  }
}

function hasPendingBundledChanges() {
  try {
    const out = execFileSync('git', ['status', '--porcelain', '--', 'backend', 'frontend', 'workflows'], {
      cwd: REPO_ROOT,
      encoding: 'utf8',
      timeout: 4000,
      windowsHide: true
    });
    return out.trim().length > 0;
  } catch (e) {
    return false;
  }
}

try {
  let raw = '';
  try { raw = fs.readFileSync(0, 'utf8'); } catch (e) { emit({}); }
  if (!raw.trim()) emit({});
  const input = JSON.parse(raw);

  if (input.terminationReason !== 'NO_TOOL_CALL') emit({});

  const info = inspectTranscript(input.transcriptPath);

  // Part A: keep the dashboard open via scripts\launch_dashboard.vbs when idle (never costs AI tokens).
  if (!hasPendingBundledChanges()) {
    maybeLaunchApp(input.fullyIdle);
  }

  // Part B: forgot-to-commit guard (at most once per turn).
  // (No PyInstaller rebuild guard — the app launches directly via scripts\launch_dashboard.vbs.)
  if (input.continuationActive === true) emit({});
  const lastUser = String(input.lastUserInput || '').toLowerCase();
  if (/(^|\s)(\/newchat|new\s+chat|\/switchcoders|switch\s+coders)\b/.test(lastUser)) emit({});

  if (!info.edited.length) emit({});

  const uncommitted = getUncommitted(info.edited);
  if (uncommitted.length) {
    emit({
      decision: 'continue',
      reason: 'Stop guard: you edited repo file(s) in this chat that are still uncommitted (' +
        uncommitted.slice(0, 6).join(', ') + '). Stage those explicit paths, commit, and push to origin main before finishing.'
    });
  }

  emit({});
} catch (e) {
  emit({});
}

#!/usr/bin/env node
// Antigravity PreToolUse hook: protects Kilo rules, Claude rules, Mods_to_make.md,
// .env files, live user data in dist/, and C:\Users\epicv\Documents\MST.
// Antigravity-only file; neither Claude Code nor Kilo Code reads .agents/.
'use strict';
const path = require('path');

const REPO_ROOT = path.resolve(__dirname, '..', '..').replace(/\\/g, '/').toLowerCase();

function emit(obj) {
  process.stdout.write(JSON.stringify(obj) + '\n');
  process.exit(0);
}

function normPath(p) {
  if (!p) return '';
  let s = String(p).trim().replace(/^["']|["']$/g, '').replace(/\\/g, '/');
  s = s.replace(/\/+/g, '/');
  return s.toLowerCase();
}

function toRepoRel(p) {
  const n = normPath(p);
  if (!n) return '';
  if (n === REPO_ROOT) return '';
  if (n.startsWith(REPO_ROOT + '/')) return n.slice(REPO_ROOT.length + 1);
  // If already relative (no drive letter and not starting with /)
  if (!/^[a-z]:\//.test(n) && !n.startsWith('/')) return n.replace(/^\.\//, '');
  return n;
}

function isMstPath(p) {
  const n = normPath(p);
  return /(^|\/)users\/epicv\/documents\/mst(\/|$)/.test(n);
}

function isAutoMigPath(p) {
  const n = normPath(p);
  return /(^|\/)users\/public\/downloads\/gemini\/automig_code(\/|$)/.test(n);
}

const DENY_EXACT = new Set([
  'mods_to_make.md',
  '.env',
  'dist/.env',
  // Kilo files (off-limits)
  'agents.md',
  'lessons.md',
  'kilo.json',
  'scripts/token-tracker.js',
  'scripts/finish-retrospective.js',
  'scripts/_verify_rules_size.js',
  'scripts/model-probe.js',
  'scripts/token-usage.jsonl',
  // Claude files (off-limits)
  'claude.md'
]);

const DENY_PREFIXES = [
  'reference/rules/',
  '.kilo/',
  '.claude/'
];

const ASK_EXACT = new Set([
  'dist/assistant_guidelines.md',
  'dist/recipe_library.json',
  'dist/gallery_favorites.json'
]);

function checkWritePath(rawPath) {
  if (isMstPath(rawPath)) {
    return { decision: 'deny', reason: 'C:\\Users\\epicv\\Documents\\MST is read-only (GEMINI.md §3). Never edit, write, move, or delete anything there.' };
  }
  if (isAutoMigPath(rawPath)) {
    return { decision: 'deny', reason: 'C:\\Users\\Public\\Downloads\\Gemini\\AutoMIG_Code is read-only (GEMINI.md §3). Never edit, write, move, or delete anything there.' };
  }
  const rel = toRepoRel(rawPath);
  if (!rel) return null;
  if (DENY_EXACT.has(rel) || DENY_PREFIXES.some((pre) => rel === pre.slice(0, -1) || rel.startsWith(pre))) {
    return {
      decision: 'deny',
      reason: 'Protected file (' + rel + '): Antigravity never edits Claude rules, Kilo rules, Mods_to_make.md, or .env files. Put rule changes only in GEMINI.md or .agents/.'
    };
  }
  if (ASK_EXACT.has(rel)) {
    return {
      decision: 'ask',
      reason: 'Live user data file (' + rel + ') — confirm before editing.'
    };
  }
  return null;
}

const PROTECTED_CMD_RE = /(?:^|[\s"'\/\\])(AGENTS\.md|LESSONS\.md|CLAUDE\.md|Mods_to_make\.md|kilo\.json|\.kilo[\/\\]|\.claude[\/\\]|reference[\/\\]rules[\/\\]|scripts[\/\\](?:token-tracker\.js|finish-retrospective\.js|_verify_rules_size\.js|model-probe\.js|token-usage\.jsonl)|dist[\/\\]\.env|\.env)(?:$|[\s"'\/\\;)|&])/i;
const SHELL_WRITE_KW_RE = /(?:^|[\s;|&(])(Set-Content|Add-Content|Out-File|Remove-Item|Move-Item|Copy-Item|Rename-Item|Clear-Content|del|erase|rd|rmdir|rm|mv|cp|tee|sed\s+-i|git\s+(?:checkout|restore)\b)/i;
const REDIRECT_RE = /(?:^|[^0-9&])>>?\s*(?!&[0-9]|nul\b|\$null\b)/i;

function hasShellWrite(stripped) {
  if (SHELL_WRITE_KW_RE.test(stripped)) return true;
  // Strip single- and double-quoted strings before checking > redirects so
  // comparisons inside inline scripts (e.g. python -c "print(10 > 5)") do not false-positive.
  const unquoted = stripped.replace(/'[^']*'|"(?:\\.|[^"\\])*"/g, '""');
  return REDIRECT_RE.test(unquoted);
}

function checkCommand(rawCmd) {
  const cmd = String(rawCmd || '');
  if (!cmd.trim()) return null;

  // Strip benign stream merges (2>&1, 1>&2) before checking write redirects
  const stripped = cmd.replace(/[12]>&[12]/g, ' ');

  // MST and AutoMIG_Code are read-only: allow reads, block any shell write/delete targeting them
  if (/documents[\/\\]mst(?:[\/\\"'`\s;)|&]|$)/i.test(cmd) && hasShellWrite(stripped)) {
    return { decision: 'deny', reason: 'C:\\Users\\epicv\\Documents\\MST is read-only (GEMINI.md §3). Never edit, write, move, or delete anything there.' };
  }
  if (/downloads[\/\\]gemini[\/\\]automig_code(?:[\/\\"'`\s;)|&]|$)/i.test(cmd) && hasShellWrite(stripped)) {
    return { decision: 'deny', reason: 'C:\\Users\\Public\\Downloads\\Gemini\\AutoMIG_Code is read-only (GEMINI.md §3). Never edit, write, move, or delete anything there.' };
  }

  // Block shell writes/deletes targeting protected Kilo/Claude/Mods/.env files
  if (hasShellWrite(stripped) && PROTECTED_CMD_RE.test(stripped)) {
    return {
      decision: 'deny',
      reason: 'Blocked shell write targeting a protected Claude, Kilo, Mods_to_make.md, or .env file (GEMINI.md).'
    };
  }

  // Ask before staging everything
  if (/\bgit\s+add\s+(-A|--all|\.)(?:\s|$|[;|&])/i.test(cmd)) {
    return { decision: 'ask', reason: 'Stage explicit file paths instead of git add -A / git add . (GEMINI.md §3).' };
  }

  // Ask before force-push
  if (/\bgit\s+push\b[^;|&]*\s(--force|-f)(?:\s|$|[;|&])/i.test(cmd)) {
    return { decision: 'ask', reason: 'Force-pushing requires explicit confirmation.' };
  }

  // Ask before deleting the dist\ folder (deleting ONLY dist\ComfyRunPodDashboard.exe is allowed for /build)
  const withoutExeDel = cmd.replace(/dist[\/\\]ComfyRunPodDashboard\.exe/gi, '');
  if (/\b(rm\s+-[a-z]*r[a-z]*|Remove-Item|rmdir|rd)\b[^;|&]*\bdist(?![\/\\]ComfyRunPodDashboard\.exe)(?:[\/\\"'`\s;)|&]|$)/i.test(withoutExeDel)) {
    return { decision: 'ask', reason: 'dist\\ holds live user data — never delete the dist\\ folder (GEMINI.md §3).' };
  }

  return null;
}

let raw = '';
process.stdin.on('data', (c) => { raw += c; });
process.stdin.on('end', () => {
  let payload = null;
  try { payload = JSON.parse(raw); } catch { emit({}); }
  const tc = (payload && payload.toolCall) || {};
  const name = String(tc.name || '').toLowerCase();
  const args = tc.args || {};

  if (name === 'read_file') {
    // MST is read-only (user decision 2026-12-24): reading is allowed.
    emit({});
  }

  if (name === 'edit_file' || name === 'write_file') {
    const fp = args.Path || args.file_path || args.path || '';
    const verdict = checkWritePath(fp);
    emit(verdict || {});
  }

  if (name === 'run_command') {
    const cmd = args.CommandLine || args.command || '';
    const verdict = checkCommand(cmd);
    emit(verdict || {});
  }

  emit({});
});

#!/usr/bin/env node
// protect_files.js - PreToolUse hook (Edit/Write/MultiEdit/NotebookEdit/Bash/PowerShell).
// Mirror of .agents/hooks/protect_files.js: protects Antigravity's rules, Kilo files,
// Mods_to_make.md, .env files, live dist\ data and the read-only MST / AutoMIG folders.
// Shell commands are judged by what they WRITE TO, so reading or mentioning a name is allowed.
// Fails open: any error -> no output, exit 0.
'use strict';
const path = require('path');
const lib = require('./lib');

const REPO = lib.REPO_ROOT.replace(/\\/g, '/').toLowerCase();

const DENY_EXACT = new Set([
  'mods_to_make.md', '.env', 'dist/.env',
  'agents.md', 'lessons.md', 'kilo.json',
  'scripts/token-tracker.js', 'scripts/finish-retrospective.js', 'scripts/_verify_rules_size.js',
  'scripts/model-probe.js', 'scripts/token-usage.jsonl',
  'gemini.md'
]);
const DENY_DIRS = ['reference/rules', '.kilo', '.agents'];
const ASK_EXACT = new Set(['dist/assistant_guidelines.md', 'dist/recipe_library.json', 'dist/gallery_favorites.json']);

const MST_RE = /(^|\/)users\/epicv\/documents\/mst(\/|$)/;
const AMG_RE = /(^|\/)users\/public\/downloads\/gemini\/automig_code(\/|$)/;

function deny(reason) { return { decision: 'deny', reason }; }
function ask(reason) { return { decision: 'ask', reason }; }

function resolvePath(raw, cwd) {
  let s = String(raw || '').trim().replace(/\\/g, '/').replace(/\/+/g, '/').toLowerCase();
  s = s.replace(/^\/(?:cygdrive\/)?([a-z])(?=\/|$)/, '$1:');
  if (!s) return '';
  // Unresolved variable at the front ($root/GEMINI.md): judge the rest as a repo path.
  const v = s.match(/^(\$\{?[\w:]+\}?|%\w+%)\/(.*)$/);
  if (v) s = REPO + '/' + v[2];
  if (!/^[a-z]:/.test(s) && !s.startsWith('/')) s = cwd.replace(/\/$/, '') + '/' + s;
  return path.posix.normalize(s).replace(/\/$/, '');
}
function repoRel(abs) {
  return abs.startsWith(REPO + '/') ? abs.slice(REPO.length + 1) : '';
}

function checkTarget(raw, cwd) {
  const abs = resolvePath(raw, cwd);
  if (!abs) return null;
  if (MST_RE.test(abs)) return deny('C:\\Users\\epicv\\Documents\\MST is read-only (CLAUDE.md section 3). Never edit, write, move or delete anything there.');
  if (AMG_RE.test(abs)) return deny('C:\\Users\\Public\\Downloads\\Gemini\\AutoMIG_Code is read-only. Never edit, write, move or delete anything there.');
  const rel = repoRel(abs);
  if (!rel) return null;
  if (DENY_EXACT.has(rel) || DENY_DIRS.some((d) => rel === d || rel.startsWith(d + '/'))) {
    return deny('Protected file (' + rel + '): Claude Code never edits Antigravity rules (GEMINI.md, .agents/), Kilo files, Mods_to_make.md or .env files. Put Claude rule changes in CLAUDE.md or .claude/.');
  }
  if (ASK_EXACT.has(rel)) return ask('Live user data file (' + rel + ') - confirm before editing.');
  return null;
}

// Which arguments of one simple command does it change or delete?
function writeTargets(s) {
  const name = s.name;
  const args = s.args;
  const pos = args.filter((a) => !a.startsWith('-') && !/^\/[a-z]$/i.test(a));
  const named = (re) => {
    const k = args.findIndex((a) => re.test(a));
    return k >= 0 ? args[k + 1] : undefined;
  };
  if (['rm', 'del', 'erase', 'rd', 'rmdir', 'unlink', 'remove-item', 'ri', 'clear-content', 'truncate', 'tee', 'tee-object'].includes(name)) return pos;
  if (['mv', 'move', 'move-item', 'mi', 'rename-item', 'rni', 'ren'].includes(name)) return pos;
  if (['set-content', 'add-content', 'out-file', 'sc', 'ac'].includes(name)) {
    const p = named(/^-(path|filepath|literalpath)$/i) || pos[0];
    return p ? [p] : [];
  }
  if ((name === 'new-item' || name === 'ni') && args.some((a) => /^-force$/i.test(a))) {
    const p = named(/^-path$/i) || pos[0];
    return p ? [p] : [];
  }
  if (['cp', 'copy', 'copy-item', 'cpi', 'xcopy', 'robocopy', 'install', 'ln'].includes(name)) {
    const dest = named(/^-destination$/i) || (pos.length > 1 ? pos[pos.length - 1] : undefined);
    if (!dest) return [];
    return [dest].concat(pos.filter((p) => p !== dest).map((p) => dest.replace(/[\\/]$/, '') + '/' + lib.baseName(p)));
  }
  if ((name === 'sed' || name === 'perl') && args.some((a) => /^(-\w*i|--in-place)/.test(a))) {
    return args.some((a) => a === '-e' || a === '-f') ? pos : pos.slice(1);
  }
  if (name === 'find' && (args.includes('-delete') || args.some((a, i) => a === '-exec' && /^(rm|mv)$/.test(args[i + 1] || '')))) {
    const k = args.findIndex((a) => a.startsWith('-'));
    return args.slice(0, k);
  }
  return [];
}

function gitParts(s) {
  const a = s.args.slice();
  let dir = '';
  while (a.length && a[0].startsWith('-')) {
    const f = a.shift();
    if (f === '-C') dir = a.shift() || '';
    else if (f === '-c') a.shift();
  }
  return { sub: (a.shift() || '').toLowerCase(), rest: a, dir };
}

const CODE_WRITE_RE = /write_text|write_bytes|writeFile|appendFile|createWriteStream|WriteAll|\.write\(|open\([^)\n]*,\s*(mode\s*=\s*)?['"][wax]|unlink|os\.remove|os\.rename|os\.replace|rmtree|rmSync|renameSync|shutil\.(move|copy)/;
const CODE_PROTECTED_RE = /(GEMINI\.md|AGENTS\.md|LESSONS\.md|Mods_to_make\.md|kilo\.json|\.agents[\\/'"]|\.kilo[\\/'"]|reference[\\/]+rules|['"\\/]\.env['"]|documents[\\/]+mst\b|automig_code)/i;

function checkCommand(cmd, isPowerShell, startCwd) {
  if (!String(cmd || '').trim()) return null;
  const { list, bodies } = lib.parseCommand(cmd, isPowerShell);
  let cwd = startCwd;
  let asking = null;
  const consider = (v) => {
    if (v && v.decision === 'deny') return v;
    if (v) asking = asking || v;
    return null;
  };
  for (const s of list) {
    for (const t of s.redirects) {
      if (/^(\/dev\/null|nul|\$null)$/i.test(t)) continue;
      const v = consider(checkTarget(t, cwd)); if (v) return v;
    }
    if (s.name === 'cd' || s.name === 'set-location' || s.name === 'pushd') {
      const to = s.args.filter((a) => !a.startsWith('-') && !/^\/d$/i.test(a)).pop();
      if (to) cwd = resolvePath(to, cwd);
      continue;
    }
    let targets = writeTargets(s);
    let base = cwd;
    if (s.name === 'git') {
      const g = gitParts(s);
      if (g.dir) base = resolvePath(g.dir, cwd);
      if (g.sub === 'checkout' || g.sub === 'restore' || g.sub === 'rm' || g.sub === 'mv') targets = g.rest.filter((a) => !a.startsWith('-'));
      if (g.sub === 'add' && g.rest.some((a) => a === '-A' || a === '--all' || a === '.')) {
        asking = asking || ask('Stage explicit file paths instead of git add -A / git add . (CLAUDE.md section 3).');
      }
      if (g.sub === 'push' && g.rest.some((a) => a === '--force' || a === '-f' || a.startsWith('--force-with-lease'))) {
        asking = asking || ask('Force-pushing requires explicit confirmation.');
      }
    }
    for (const t of targets) {
      const v = consider(checkTarget(t, base)); if (v) return v;
    }
    const recursiveRm = (s.name === 'rm' && s.args.some((a) => /^(-[a-z]*r[a-z]*|--recursive)$/i.test(a))) ||
      ['remove-item', 'ri', 'rmdir', 'rd'].includes(s.name);
    if (recursiveRm && targets.some((t) => {
      const rel = repoRel(resolvePath(t, cwd));
      return (rel === 'dist' || rel.startsWith('dist/')) && rel !== 'dist/comfyrunpoddashboard.exe';
    })) {
      asking = asking || ask('dist\\ holds live user data - never delete the dist\\ folder (CLAUDE.md section 3).');
    }
    // xargs gets its targets from the pipe: judge the whole command text.
    if (s.viaXargs && writeTargets({ name: s.name, args: ['x', 'y'] }).length && CODE_PROTECTED_RE.test(cmd)) {
      return deny('Blocked: this pipes file names into a write/delete command and mentions a protected file. Name the files to change explicitly.');
    }
  }
  // Inline scripts that write and name a protected file.
  const inline = [];
  for (const s of list) {
    if (/^(python[\d.]*|py|node|perl|ruby)$/.test(s.name)) {
      s.args.forEach((a, i) => { if (/^(-c|-e|-p)$/.test(a)) inline.push(s.args[i + 1] || ''); });
    }
  }
  for (const b of bodies) {
    if (/(^|[\s|;&/\\])(python[\d.]*|py|node|bash|sh|perl|ruby)(\.exe)?(\s|$)/i.test(b.header)) inline.push(b.body);
  }
  if (/\[(System\.)?IO\.File\]::(Write|Append|Delete|Move|Copy)/i.test(cmd)) inline.push(cmd);
  // A script run from another project may touch that project's own files; only MST / AutoMIG count there.
  const inRepo = cwd === REPO || cwd.startsWith(REPO + '/');
  const named = (c) => (inRepo || c.replace(/\\/g, '/').toLowerCase().includes(REPO) ? CODE_PROTECTED_RE : /(documents[\\/]+mst\b|automig_code)/i).test(c);
  if (inline.some((c) => CODE_WRITE_RE.test(c) && named(c))) {
    return deny('Blocked: this script writes files and names a protected Antigravity, Kilo, Mods_to_make.md, .env, MST or AutoMIG path.');
  }
  return asking;
}

function main() {
  const input = lib.readInput();
  const tool = String(input.tool_name || '');
  const args = input.tool_input || {};
  const cwd = String(input.cwd || lib.REPO_ROOT).replace(/\\/g, '/').toLowerCase();
  let verdict = null;
  if (/^(Edit|Write|MultiEdit|NotebookEdit)$/.test(tool)) {
    verdict = checkTarget(args.file_path || args.notebook_path, cwd);
  } else if (typeof args.command === 'string') {
    verdict = checkCommand(args.command, tool === 'PowerShell', cwd);
  }
  if (verdict) {
    lib.emit({ hookSpecificOutput: { hookEventName: 'PreToolUse', permissionDecision: verdict.decision, permissionDecisionReason: verdict.reason } });
  }
}

try { main(); } catch (e) { /* fail open */ }

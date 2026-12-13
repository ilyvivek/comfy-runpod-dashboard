#!/usr/bin/env node
// Claude Code PostToolUse hook: after every Edit/Write of a .py or .js file, run a quick
// syntax check and report any error back to Claude (exit code 2 = shown to Claude).
// Claude-only file; Kilo does not read .claude/.
'use strict';
const { spawnSync } = require('child_process');
const fs = require('fs');
const path = require('path');

let raw = '';
process.stdin.on('data', (c) => { raw += c; });
process.stdin.on('end', () => {
  let file = '';
  try { file = (JSON.parse(raw).tool_input || {}).file_path || ''; } catch { process.exit(0); }
  if (!file || !fs.existsSync(file)) process.exit(0);
  const root = path.join(__dirname, '..', '..');
  let r = null;
  if (/\.py$/i.test(file)) {
    const venvPy = path.join(root, 'venv', 'Scripts', 'python.exe');
    const py = fs.existsSync(venvPy) ? venvPy : 'python';
    r = spawnSync(py, ['-m', 'py_compile', file], { encoding: 'utf8' });
  } else if (/\.(js|cjs|mjs)$/i.test(file)) {
    r = spawnSync(process.execPath, ['--check', file], { encoding: 'utf8' });
  } else {
    process.exit(0);
  }
  if (r.error) process.exit(0); // checker not available: stay silent rather than block work
  if (r.status !== 0) {
    process.stderr.write('SYNTAX CHECK FAILED for ' + file + ':\n' + (r.stderr || r.stdout || '').slice(0, 2000));
    process.exit(2);
  }
  process.exit(0);
});

#!/usr/bin/env node
// Antigravity PostToolUse hook: after every edit_file/write_file of a .py or .js file,
// run a quick syntax check and feed any error back to the agent via overwriteResult.
// Antigravity-only file; neither Claude Code nor Kilo Code reads .agents/.
'use strict';
const { spawnSync } = require('child_process');
const fs = require('fs');
const path = require('path');

function emit(obj) {
  process.stdout.write(JSON.stringify(obj) + '\n');
  process.exit(0);
}

let raw = '';
process.stdin.on('data', (c) => { raw += c; });
process.stdin.on('end', () => {
  let payload = null;
  try { payload = JSON.parse(raw); } catch { emit({}); }
  if (payload && payload.error) emit({});

  const args = (payload && payload.toolCall && payload.toolCall.args) || {};
  const file = args.Path || args.file_path || args.path || '';
  if (!file || !fs.existsSync(file)) emit({});

  const root = path.resolve(__dirname, '..', '..');
  let r = null;
  if (/\.py$/i.test(file)) {
    const venvPy = path.join(root, 'venv', 'Scripts', 'python.exe');
    const py = fs.existsSync(venvPy) ? venvPy : 'python';
    r = spawnSync(py, ['-m', 'py_compile', file], { encoding: 'utf8' });
  } else if (/\.(js|cjs|mjs)$/i.test(file)) {
    r = spawnSync(process.execPath, ['--check', file], { encoding: 'utf8' });
  } else {
    emit({});
  }

  if (!r || r.error || r.status === 0) emit({});
  const detail = (r.stderr || r.stdout || 'unknown syntax error').trim().slice(0, 2000);
  emit({
    overwriteResult: 'Edit landed, BUT SYNTAX CHECK FAILED for ' + file + ' — fix this before continuing:\n' + detail
  });
});

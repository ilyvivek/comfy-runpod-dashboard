#!/usr/bin/env node
/**
 * COMFY DASHBOARD RECORDER — replay helper stub
 *
 * Placeholder adapted from MST's replay.js. Once a flow is recorded and
 * compiled, replay integration for ComfyRunPodDashboard can be wired here.
 */

'use strict';

function loadPlaywright() {
  for (const pkg of ['playwright-core', 'playwright']) {
    try {
      return require(pkg);
    } catch (_) { }
  }
  throw new Error('Neither "playwright-core" nor "playwright" is installed.');
}

function log(msg) {
  const t = new Date().toTimeString().slice(0, 8);
  process.stdout.write(`[Comfy Dashboard Replay ${t}] ${msg}\n`);
}

if (require.main === module) {
  log('Replay is not wired yet — record a flow first with: node scripts/recorder/record.js --list');
}

module.exports = { loadPlaywright };

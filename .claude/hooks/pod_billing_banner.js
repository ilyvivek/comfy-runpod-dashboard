#!/usr/bin/env node
// pod_billing_banner.js - SessionStart hook (port of .agents/hooks/pod_billing_banner.js).
// Read-only: lists RunPod pods and shows a banner if any is running or parked. NEVER stops or
// terminates a pod. Never prints or logs RUNPOD_API_KEY. Silent if offline or unconfigured.
'use strict';
const fs = require('fs');
const path = require('path');
const lib = require('./lib');

function readRunpodKey() {
  for (const rel of ['dist/.env', '.env']) {
    try {
      for (const line of fs.readFileSync(path.join(lib.REPO_ROOT, rel), 'utf8').split(/\r?\n/)) {
        const m = line.match(/^\s*RUNPOD_API_KEY\s*=\s*(.+?)\s*$/);
        const val = m && m[1].replace(/^["']|["']$/g, '').trim();
        if (val) return val;
      }
    } catch (e) { /* try next */ }
  }
  return '';
}

async function main() {
  lib.readInput();
  const apiKey = readRunpodKey();
  if (!apiKey) return;
  const resp = await fetch('https://api.runpod.io/v2/pods', {
    headers: { Authorization: 'Bearer ' + apiKey },
    signal: AbortSignal.timeout(4000)
  });
  if (!resp.ok) return;
  const data = await resp.json();
  const pods = Array.isArray(data) ? data : (Array.isArray(data && data.pods) ? data.pods : []);
  const active = pods.filter((p) => {
    const st = String((p && (p.status || p.desiredStatus)) || '').toUpperCase();
    return st && st !== 'TERMINATED';
  });
  if (!active.length) return;
  const summary = active.slice(0, 5).map((p) => {
    const gpu = (p.gpu && (p.gpu.id || p.gpu.displayName)) || p.gpuType || '';
    return String(p.name || p.id || 'pod') + ' (' + String(p.id || '?') + (gpu ? ', ' + gpu : '') + ', ' + String(p.status || p.desiredStatus || '?') + ')';
  }).join('; ') + (active.length > 5 ? ' (+' + (active.length - 5) + ' more)' : '');
  lib.emit({
    systemMessage: 'Active RunPod pods (' + active.length + '): ' + summary + ' (info only - may be your session or a running test; nothing will be stopped automatically).',
    hookSpecificOutput: { hookEventName: 'SessionStart',
      additionalContext: 'Active RunPod pod check: ' + active.length + ' pod(s) active/parked: ' + summary +
        '. Informational only - do NOT automatically stop or terminate them; they may belong to the user\'s own session or a running harness test.' }
  });
}

main().catch(() => { /* silent */ });

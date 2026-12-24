#!/usr/bin/env node
// pod_billing_banner.js - Antigravity SessionStart hook.
// Checks RunPod REST v2 API once when a new chat opens and displays an informational banner
// if any pod is running or parked. NEVER stops or terminates any pod.
// Never logs or prints RUNPOD_API_KEY. Fails silently ({}) if offline or unconfigured.
'use strict';
const fs = require('fs');
const path = require('path');

const REPO_ROOT = path.resolve(__dirname, '..', '..');

function emit(obj) {
  process.stdout.write(JSON.stringify(obj) + '\n');
  process.exitCode = 0;
}

function readRunpodKey() {
  for (const rel of ['dist/.env', '.env']) {
    const p = path.join(REPO_ROOT, rel);
    if (!fs.existsSync(p)) continue;
    try {
      const txt = fs.readFileSync(p, 'utf8');
      for (const line of txt.split(/\r?\n/)) {
        const m = line.match(/^\s*RUNPOD_API_KEY\s*=\s*(.+?)\s*$/);
        if (m) {
          const val = m[1].replace(/^["']|["']$/g, '').trim();
          if (val) return val;
        }
      }
    } catch (e) { /* try next */ }
  }
  return '';
}

async function main() {
  try {
    // Drain stdin without failing if empty
    try { fs.readFileSync(0, 'utf8'); } catch (e) {}

    const apiKey = readRunpodKey();
    if (!apiKey) return emit({});

    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 4000);
    let resp;
    try {
      resp = await fetch('https://api.runpod.io/v2/pods', {
        method: 'GET',
        headers: { Authorization: 'Bearer ' + apiKey },
        signal: controller.signal
      });
    } finally {
      clearTimeout(timer);
    }

    if (!resp || !resp.ok) return emit({});
    const data = await resp.json();
    const rawPods = Array.isArray(data) ? data : (Array.isArray(data && data.pods) ? data.pods : []);
    const active = rawPods.filter((p) => {
      const st = String((p && (p.status || p.desiredStatus)) || '').toUpperCase();
      return st && st !== 'TERMINATED';
    });

    if (!active.length) return emit({});

    const summary = active.slice(0, 5).map((p) => {
      const name = String(p.name || p.id || 'pod');
      const id = String(p.id || '?');
      const st = String(p.status || p.desiredStatus || '?');
      const gpu = (p.gpu && (p.gpu.id || p.gpu.displayName)) || p.gpuType || '';
      return name + ' (' + id + (gpu ? ', ' + gpu : '') + ', ' + st + ')';
    }).join('; ');
    const extra = active.length > 5 ? ' (+' + (active.length - 5) + ' more)' : '';

    const modelMsg = 'Active RunPod pod check (SessionStart): ' + active.length + ' pod(s) active/parked: ' +
      summary + extra + '. Informational only — do NOT automatically stop or terminate these pods; they may be from the user\'s active session or a running harness test.';
    const userMd = '**Active RunPod pods (' + active.length + '):** ' + summary + extra +
      ' *(info only — may be your session or a running harness test; nothing will be stopped automatically).*';

    return emit({
      injectSteps: [
        {
          systemMessage: {
            systemMessage: modelMsg,
            metadata: {
              user_markdown: userMd
            }
          }
        }
      ]
    });
  } catch (e) {
    return emit({});
  }
}

main();

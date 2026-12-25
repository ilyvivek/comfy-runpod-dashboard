#!/usr/bin/env node
// stall_watch.js - silent background watcher for a running harness. Stays quiet and EXITS (waking the
// helper that started it in the background) only when something needs a look.
// Usage: node .agents/tools/stall_watch.js --file <harness output file> [--log dist/dashboard.log]
//                                          [--stall 90] [--max 3600] [--pid <harness pid>]
// Exits (always code 0, except bad arguments = 2) with ONE summary line + the last ~15 lines of the output file:
//   FINISHED   - the harness printed its final "Overall: N/M passed" line (scripts/test/harness.py write_report) or --pid is gone
//   STALLED    - neither the output file nor the --log file grew for --stall seconds
//   ALERT      - a red-flag line appeared in new output
//   MAX TIME   - --max seconds elapsed
'use strict';
const fs = require('fs');

const a = process.argv.slice(2);
const opt = { file: null, log: null, stall: 180, max: 3600, pid: null };
for (let i = 0; i < a.length; i++) {
  const k = a[i];
  if (k === '--file') opt.file = a[++i];
  else if (k === '--log') opt.log = a[++i];
  else if (k === '--stall') opt.stall = Number(a[++i]);
  else if (k === '--max') opt.max = Number(a[++i]);
  else if (k === '--pid') opt.pid = Number(a[++i]);
  else { console.error('Unknown argument: ' + k); process.exit(2); }
}
if (!opt.file || !(opt.stall > 0) || !(opt.max > 0) || (opt.pid !== null && !(opt.pid > 0))) {
  console.error('Usage: node .agents/tools/stall_watch.js --file <output file> [--log <log>] [--stall 90] [--max 3600] [--pid <pid>]');
  process.exit(2);
}

// Wording taken from scripts/test/harness.py.
const FINISH_RE = /^Overall: \d+\/\d+ passed/m;
const ALERT_RE = /^ATTENTION:|Traceback|FATAL|ABORT|boot.?fail|BOOT FAILURE THRESHOLD|STRICT TIMEOUT|5-MINUTE CAP EXCEEDED|app was closed|pod.*(vanish|gone|terminated unexpectedly)|GPU capacity/i;

const iso = t => t ? new Date(t).toISOString().replace(/\.\d+Z$/, 'Z') : 'never';
const sizeOf = f => { try { return fs.statSync(f).size; } catch (e) { return -1; } };
const tail = () => { try { return fs.readFileSync(opt.file, 'utf8').split(/\r?\n/).filter(Boolean).slice(-15).join('\n'); } catch (e) { return '(output file unreadable)'; } };
const alive = pid => { try { process.kill(pid, 0); return true; } catch (e) { return e.code === 'EPERM'; } };
function done(line) { console.log(line + '\n--- last lines of ' + opt.file + ' ---\n' + tail()); process.exit(0); }

const start = Date.now();
let outSize = sizeOf(opt.file), logSize = opt.log ? sizeOf(opt.log) : -1;
let outGrew = Date.now(), logGrew = opt.log ? Date.now() : null;
let readPos = outSize > 0 ? outSize : 0;   // only NEW output is checked for red flags
let sawFile = outSize >= 0;
let pidSeen = false;

function tick() {
  const now = Date.now();
  if (now - start > opt.max * 1000) return done('MAX TIME reached (' + opt.max + 's) at ' + iso(now));
  const s = sizeOf(opt.file);
  if (s < 0) {
    if (!sawFile && now - start > 60000) return done('ALERT: output file never appeared within 60s: ' + opt.file);
    if (sawFile) return; // vanished; the stall timer will report it
    return;
  }
  sawFile = true;
  if (s !== outSize) {
    if (s < outSize) readPos = 0; // truncated/restarted
    let chunk = '';
    try {
      const fd = fs.openSync(opt.file, 'r');
      const buf = Buffer.alloc(s - readPos);
      fs.readSync(fd, buf, 0, buf.length, readPos);
      fs.closeSync(fd);
      chunk = buf.toString('utf8');
    } catch (e) { /* retry next tick */ }
    readPos = s; outSize = s; outGrew = now;
    if (FINISH_RE.test(chunk)) return done('FINISHED: ' + chunk.split(/\r?\n/).find(l => FINISH_RE.test(l)));
    const bad = chunk.split(/\r?\n/).find(l => ALERT_RE.test(l));
    if (bad) return done('ALERT: ' + bad.trim().slice(0, 300));
  }
  if (opt.log) {
    const ls = sizeOf(opt.log);
    if (ls !== logSize) { logSize = ls; logGrew = now; }
  }
  if (opt.pid) {
    if (alive(opt.pid)) pidSeen = true;
    else if (pidSeen || now - start > 10000) return done('FINISHED: harness process ' + opt.pid + ' is no longer running');
  }
  // Track harness-console silence directly: background dashboard.log polling (e.g. pod GPU logs every 6s)
  // must not reset the stall timer forever while the harness itself makes no progress.
  if (now - outGrew > opt.stall * 1000) {
    return done('STALLED: no new harness console output for ' + Math.round((now - outGrew) / 1000) + 's (console last grew at ' + iso(outGrew) +
      ', log last grew at ' + (opt.log ? iso(logGrew) : 'n/a') + ')');
  }
}
setInterval(tick, 5000);
tick();

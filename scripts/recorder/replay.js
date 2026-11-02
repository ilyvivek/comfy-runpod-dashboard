#!/usr/bin/env node
/**
 * MST REPLAY — play the app's REAL script back in the browser (2026-10-03)
 *
 * === Why this exists ===
 * Recording proves the PAGE. Replay proves the APP. The user wants to watch the
 * notes pipeline do its whole job by itself and confirm it works with nobody
 * touching the mouse.
 *
 * THE ONE RULE: this runs the SHIPPED code, not a copy of it. It calls
 * `agentFlows.aiStudioPrepare` — the same function the app calls, with the same
 * SCRIPT -> AGENT -> HARDCODED ladder (contract #120). A replay built from the
 * recorder's draft script would only prove the replay works.
 *
 * WHAT THE CALLER SUPPLIES — only the run-to-run items, exactly like the Add
 * Topic modal:
 *   - lectureTitle
 *   - modelPref
 *   - uploadFiles (file PATHS; the app reads the bytes itself)
 *
 * WHAT THE CALLER NEVER SUPPLIES — it does not vary run to run, so the app reads
 * it itself from `AI_Instructions/AI_Studio_Notes_Algorithm.md`:
 *   - systemInstructions
 *
 * IT STOPS AT THE MANUAL-SEND GATE (contract #87): the page is fully prepared,
 * then the browser waits for the USER to press Send. This tool never sends.
 *
 * USAGE:
 *   node scripts/recorder/replay.js
 *   node scripts/recorder/replay.js --transcript "Course_Files\...\file.txt"
 *   node scripts/recorder/replay.js --title "Decision Making" --model "Gemini Flash Latest"
 */

'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawn } = require('child_process');

const REPO_ROOT = path.resolve(__dirname, '..', '..');
const COURSE_FILES = path.join(REPO_ROOT, 'Course_Files');
const MARKER = path.join(os.homedir(), 'Documents', 'MST', '.mst-test-cdp-port');
const APP_PORT = 9334;          // the APP's renderer debug port (separate from Chrome's 9333)
const EXE = path.join(REPO_ROOT, 'dist', 'win-unpacked', 'Medical School Tutor.exe');

function log(msg) {
  const t = new Date().toTimeString().slice(0, 8);
  process.stdout.write(`[MST Replay ${t}] ${msg}\n`);
}

function parseArgs(argv) {
  const f = {};
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--transcript') f.transcript = argv[++i];
    else if (a === '--title') f.title = argv[++i];
    else if (a === '--model') f.model = argv[++i];
    else if (a === '--no-launch') f.noLaunch = true;
    else if (a === '--help' || a === '-h') f.help = true;
  }
  return f;
}

/** Find a real transcript already on disk, so the run feeds it something real. */
function findSampleTranscript() {
  if (!fs.existsSync(COURSE_FILES)) return null;
  const found = [];
  const walk = (dir, depth) => {
    if (depth > 4 || found.length >= 5) return;
    let entries = [];
    try { entries = fs.readdirSync(dir, { withFileTypes: true }); } catch (_) { return; }
    for (const e of entries) {
      const full = path.join(dir, e.name);
      if (e.isDirectory()) {
        if (['_archive', 'AI Lecture', '.Archive', 'node_modules'].includes(e.name)) continue;
        walk(full, depth + 1);
      } else if (/\.txt$/i.test(e.name)) {
        try { found.push({ file: full, size: fs.statSync(full).size }); } catch (_) { }
      }
      if (found.length >= 5) return;
    }
  };
  walk(COURSE_FILES, 0);
  if (!found.length) return null;
  // The shortest real transcript is the fastest to generate notes from.
  found.sort((a, b) => a.size - b.size);
  return found[0];
}

async function appAlive() {
  try {
    const res = await fetch(`http://127.0.0.1:${APP_PORT}/json/version`);
    return res.ok;
  } catch (_) {
    return false;
  }
}

async function launchApp() {
  if (!fs.existsSync(EXE)) {
    throw new Error(`The packaged app was not found at "${EXE}". Run "npm run dist" first.`);
  }
  fs.writeFileSync(MARKER, String(APP_PORT), 'utf8');
  log(`Starting the app (its renderer will listen for us on port ${APP_PORT}).`);
  // explorer.exe so the single-instance lock + tray behave exactly as a normal
  // launch does (a spawned exe exits 0 with inherited pipes - rules §3b).
  const proc = spawn('explorer.exe', [EXE], { detached: true, stdio: 'ignore' });
  proc.unref();
  for (let i = 0; i < 60; i++) {
    if (await appAlive()) {
      log('The app is up.');
      return true;
    }
    await new Promise((r) => setTimeout(r, 1000));
  }
  return false;
}

async function main() {
  const flags = parseArgs(process.argv.slice(2));
  if (flags.help) {
    log('Usage: node scripts/recorder/replay.js [--transcript <path>] [--title <name>] [--model <name>] [--no-launch]');
    return;
  }

  const transcript = flags.transcript
    ? path.resolve(REPO_ROOT, flags.transcript)
    : (findSampleTranscript() || {}).file;

  if (!transcript || !fs.existsSync(transcript)) {
    log('No sample transcript found under Course_Files. Pass one with --transcript <path>.');
    return;
  }
  const title = flags.title || path.basename(transcript, path.extname(transcript));
  const model = flags.model || 'Gemini Flash Latest';

  log('=== WHAT THIS RUN WILL FEED THE APP (only the run-to-run items) ===');
  log(`  Lecture title : "${title}"`);
  log(`  Model         : "${model}"`);
  log(`  Transcript    : ${path.relative(REPO_ROOT, transcript)} (${fs.statSync(transcript).size} bytes)`);
  log('');
  log('  System instructions : NOT supplied — the app reads its own local file.');
  log('  File bytes          : NOT supplied — the app reads them from disk itself.');
  log('');

  if (!flags.noLaunch && !(await appAlive())) {
    if (!(await launchApp())) {
      log('The app did not come up. Open it yourself and re-run with --no-launch.');
      return;
    }
  } else if (!flags.noLaunch) {
    log('The app is already running — using it.');
  }

  let pw;
  try {
    pw = require('playwright-core');
  } catch (e) {
    log('playwright-core is not installed. Run "npm install" first.');
    return;
  }

  const browser = await pw.chromium.connectOverCDP(`http://127.0.0.1:${APP_PORT}`);
  const context = browser.contexts()[0];
  const page = context.pages()[0] || await context.newPage();
  await page.bringToFront();

  log('');
  log('=== RUNNING THE APP\'S REAL PREPARE SCRIPT — WATCH THE BROWSER ===');
  log('');

  const result = await page.evaluate(async (params) => {
    if (!window.mst || !window.mst.test || !window.mst.test.replayAiStudioPrepare) {
      return { ok: false, reason: 'NO_HOOK', note: 'the test replay hook is not available in this build (it needs the test marker file, which was just written — restart the app)' };
    }
    return window.mst.test.replayAiStudioPrepare(params);
  }, { lectureTitle: title, modelPref: model, uploadFiles: [transcript] });

  log('');
  if (result && result.ok) {
    log('PASS — the app prepared the AI Studio page on its own.');
    log(`  Steps used    : ${result.steps}`);
    log(`  Tokens        : ${result.tokensUsed}`);
    log(`  Files attached: ${result.fileCount}`);
    log(`  Instructions  : ${result.instructionsChars} characters, read from the app's own local file`);
    log('');
    log('>>> The page is ready. PRESS SEND in the browser — the app is never allowed to');
    log('>>> press Send for you, so that part is always yours (contract #87).');
  } else {
    log('FAIL — the script did not finish.');
    log(`  Reason: ${(result && result.reason) || 'unknown'}`);
    if (result && result.note) log(`  Note : ${result.note}`);
    if (result && result.error) log(`  Error: ${result.error}`);
    log('');
    log('  The full step-by-step evidence is in the app log (Documents\\MST\\mst-app.log).');
  }

  try { await browser.close(); } catch (_) { }
}

main().then(() => process.exit(0)).catch((e) => {
  log('The replay failed: ' + e.message);
  if (e.stack) log(e.stack);
  process.exit(1);
});
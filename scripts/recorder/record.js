#!/usr/bin/env node
/**
 * COMFY DASHBOARD RECORDER — webpage interaction recording tool
 *
 * Adapted from MST's recording tool: you perform a sequence once by hand in a
 * real browser, and the recording tool captures every click, the exact element
 * (with its full HTML), what appeared afterwards, and how long the page took,
 * then compiles that into a draft script.
 *
 * USAGE:
 *   node scripts/recorder/record.js --list
 *   node scripts/recorder/record.js --session gemini-nano-banana
 *   node scripts/recorder/record.js --session gemini-nano-banana --no-store
 */

'use strict';

const fs = require('fs');
const path = require('path');

const { createSession } = require('./lib/session');
const { createEvidence } = require('./lib/evidence');
const { compileRecording } = require('./lib/compile');
const { writeRecording } = require('./lib/report');
const { saveDraft } = require('./lib/store-writer');
const { loadRecording, compareRecordings } = require('./lib/diff');

const FLOWS_DIR = path.join(__dirname, 'flows');
const OUT_DIR = path.join(__dirname, 'out');

const POLL_MS = 900;
const MAX_SESSION_MS = 60 * 60 * 1000;

let LOG_FILE = null;

function log(msg) {
  const t = new Date().toTimeString().slice(0, 8);
  const line = `[Comfy Dashboard Recorder ${t}] ${msg}`;
  process.stdout.write(line + '\n');
  if (LOG_FILE) {
    try { fs.appendFileSync(LOG_FILE, line + '\n', 'utf8'); } catch (_) { }
  }
}

function writeSessionNote(outDir, lines) {
  try {
    fs.writeFileSync(path.join(outDir, 'WHAT-HAPPENED.txt'), lines.join('\n') + '\n', 'utf8');
  } catch (_) { }
}

function parseArgs(argv) {
  const flags = {};
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--session' || a === '--flow') flags.session = argv[++i];
    else if (a === '--compare-to') flags.compareTo = argv[++i];
    else if (a === '--no-store') flags.noStore = true;
    else if (a === '--no-video') flags.noVideo = true;
    else if (a === '--list') flags.list = true;
    else if (a === '--help' || a === '-h') flags.help = true;
  }
  return flags;
}

function listSessions() {
  log('Sessions you can record:');
  let any = false;
  if (fs.existsSync(FLOWS_DIR)) {
    for (const f of fs.readdirSync(FLOWS_DIR)) {
      if (!f.endsWith('.json')) continue;
      try {
        const j = JSON.parse(fs.readFileSync(path.join(FLOWS_DIR, f), 'utf8'));
        const tabs = (j.tabs || []).map((t) => t.id).join('+') || '-';
        log(`  ${(j.key || f).padEnd(24)} ${(j.label || '')}`);
        log(`  ${''.padEnd(24)}   tabs: ${tabs} · setup: ${(j.setup || []).length} · record: ${(j.steps || []).length}`);
        any = true;
      } catch (e) {
        log(`  ${f} — could not be read (${e.message})`);
      }
    }
  }
  if (!any) log('  (none found — is scripts/recorder/flows/ present?)');
}

function timestamp() {
  return new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19);
}

async function main() {
  const flags = parseArgs(process.argv.slice(2));

  if (flags.help) {
    log('Usage: node scripts/recorder/record.js --session <name> [--compare-to <dir>] [--no-store] [--no-video]');
    log('       node scripts/recorder/record.js --list');
    return;
  }
  if (flags.list || !flags.session) {
    listSessions();
    if (!flags.session) log('Tell me which one with --session <name>.');
    return;
  }

  const flowPath = path.join(FLOWS_DIR, `${flags.session}.json`);
  if (!fs.existsSync(flowPath)) {
    log(`There is no session called "${flags.session}". Here are the ones that exist:`);
    listSessions();
    return;
  }
  const session = JSON.parse(fs.readFileSync(flowPath, 'utf8'));

  const outDir = path.join(OUT_DIR, `${session.key}-${timestamp()}`);
  fs.mkdirSync(outDir, { recursive: true });
  LOG_FILE = path.join(outDir, 'recorder.log');
  try { fs.writeFileSync(LOG_FILE, '', 'utf8'); } catch (_) { }

  log(`Session: ${session.label}`);
  log(`Saved to: ${outDir}`);
  log('');
  writeSessionNote(outDir, [
    'THIS SESSION IS STILL RUNNING.',
    '',
    `Session: ${session.label}`,
    `Started: ${new Date().toString()}`,
    '',
    'If you are reading this after the recording window has closed, the run did',
    'not finish. The full log of what it was doing is in recorder.log next to',
    'this file, and nothing else was written.',
  ]);

  const ctrl = createSession({ session, log });
  let evidence = null;

  try {
    log('Opening the tabs this session needs...');
    const tabIds = await ctrl.begin();
    log(`Tabs ready: ${tabIds.join(', ')}`);
    log('');

    evidence = createEvidence({ getPage: (id) => ctrl.tabFor(id), outDir, log });
    if (!flags.noVideo) evidence.startVideo();

    log('=== WHAT YOU ARE GOING TO DO (the plan is fixed before we start) ===');
    log('');
    if ((session.setup || []).length) {
      log('SETUP - get the environment ready. These actions are recorded for context');
      log('        but will NOT become part of any script.');
      (session.setup || []).forEach((b, i) => {
        log(`  S${i + 1}. [${b.tab || tabIds[0]}] ${b.instruction}`);
        log(`        (you should see: ${b.expectedOutcome})`);
      });
      log('');
      log('When the environment is ready, press "Start Recording" in the panel.');
      log('');
    }
    log('RECORD - the actual sequence. These become the script.');
    (session.steps || []).forEach((b, i) => {
      log(`  ${i + 1}. [${b.tab || tabIds[0]}] ${b.instruction}`);
      log(`     (you should see: ${b.expectedOutcome})`);
    });
    log('');
    log('>>> The checklist is shown in each page. It picks an empty corner for itself,');
    log('>>> shrinks out of the way, and can be dragged. Press DONE when finished.');
    log('');

    await ctrl.focusAll();

    const beginAt = Date.now();
    let capturedGlobal = new Set();
    let finished = false;

    for (;;) {
      if (Date.now() - beginAt > MAX_SESSION_MS) {
        log('The session ran past its one-hour limit and was closed automatically.');
        break;
      }

      const merged = await ctrl.readAll();

      for (const a of merged) {
        if (a.phase !== 'record') continue;
        if (capturedGlobal.has(a.globalN)) continue;
        if (!a.pageAfter) continue;
        a.evidence = a.evidence || {};
        await evidence.captureAction(a, ctrl.specFor(a.tabId));
        capturedGlobal.add(a.globalN);
      }

      for (const id of ctrl.tabIds()) {
        const page = ctrl.tabFor(id);
        if (!page) continue;
        let done = null;
        let reseeded = false;
        try {
          const out = await page.evaluate((cfg) => {
            const r = window.__mstRecorder;
            if (!r) return null;
            const s = r.pushActions();
            if (s.running) return null;
            if (s.hasSession) return { done: r.stop() };
            r.reseed(cfg);
            return { reseeded: true };
          }, {
            tab: { id },
            session: { key: session.key, label: session.label, steps: ctrl.allSteps() },
            actions: ctrl.actionsFor(id),
          });
          if (out && out.done) done = out.done;
          if (out && out.reseeded) reseeded = true;
        } catch (_) {
          continue;
        }
        if (reseeded) log(`The tab "${id}" came back without its stored session - the recording was restored from the recorder's own copy.`);
        if (done && !done.cancelled) {
          finished = true;
          break;
        }
      }
      if (finished) break;

      await new Promise((r) => setTimeout(r, POLL_MS));
    }

    const actions = await ctrl.finish();
    if (evidence) {
      await evidence.fullShot(ctrl.tabIds()[0], 'final-state');
      actions.videoFile = await evidence.stopVideo();
    }

    if (!actions.length) {
      log('No actions were captured. Nothing was written.');
      writeSessionNote(outDir, [
        'NOTHING WAS RECORDED.',
        '',
        `Session: ${session.label}`,
        `Finished: ${new Date().toString()}`,
        '',
        'The recorder ran and opened the page, but it captured no actions at all.',
        '',
        'The usual cause is that "Start Recording" was never pressed in the panel',
        'before the actions were performed.',
        '',
        'Read recorder.log in this folder for the full run.',
      ]);
      await ctrl.abort();
      return;
    }
    const setupCount = actions.filter((a) => a.phase !== 'record').length;
    log(`Captured ${actions.length} action(s) (${setupCount} setup, ${actions.length - setupCount} recorded).`);

    const { draft, groups, barriers, gaps, warnings, setupActions } = compileRecording({ recording: { actions }, session, log });

    let storeResult = null;
    const storeResults = [];
    const recordedCount = actions.length - setupCount;
    if (!flags.noStore && recordedCount > 0 && groups.length > 0) {
      for (const g of groups) {
        const isSingle = groups.length === 1 && g.key === draft.key;
        const groupDraft = isSingle
          ? draft
          : Object.assign({}, draft, { key: g.key, steps: g.steps, groups: undefined });
        const r = saveDraft(groupDraft, { log });
        storeResults.push(Object.assign({ key: g.key, steps: g.steps.length }, r));
      }
      storeResult = storeResults.length === 1
        ? storeResults[0]
        : {
          saved: storeResults.every((r) => r.saved),
          perGroup: storeResults,
          versions: storeResults.filter((r) => r.saved).map((r) => `${r.key} v${r.version}`).join(', '),
        };
    } else if (flags.noStore) {
      log('Skipping the script store (--no-store). The draft stays in this folder only.');
    } else {
      log('Nothing was recorded (setup actions only), so no draft was saved to the app.');
    }

    const written = writeRecording({
      outDir,
      session,
      actions,
      setupActions,
      barriers,
      gaps,
      warnings,
      draft,
      groups,
      videoFile: actions.videoFile,
      storeResult,
      log,
    });

    log('');
    log('=== DONE. Read this file ===');
    log(written.mdPath);
    log('');
    log(`Steps that still need a human-written check: ${gaps.length}`);
    gaps.forEach((g, i) => log(`  ${i + 1}. ${g.intent} — ${g.why}`));
    if (groups.length > 1) {
      log('');
      log('This session spans several pages, so it produced several scripts:');
      groups.forEach((g) => log(`  ${g.key} — ${g.steps.length} step(s)`));
    }
    if (barriers.length) log(`Send buttons deliberately kept out of the script: ${barriers.length}`);
    if (storeResult && storeResult.saved) {
      log(`Draft script(s) saved, NOT promoted: ${storeResult.versions || `version ${storeResult.version}`}.`);
    } else if (!flags.noStore) {
      log('The draft was NOT saved to the app — see the gaps above.');
      (storeResults || []).forEach((r) => {
        if (!r.saved && r.problems) r.problems.forEach((p) => log(`   - [${r.key}] ${p}`));
      });
    }

    if (flags.compareTo) {
      const oldRec = loadRecording(flags.compareTo);
      const cmp = compareRecordings(oldRec, {
        actions,
        recordedAt: { startedAt: actions[0].at },
      });
      const cmpPath = path.join(outDir, 'page-change-report.md');
      fs.writeFileSync(cmpPath, cmp.lines.join('\n'), 'utf8');
      log('');
      log('=== DID THE PAGE CHANGE? ===');
      cmp.lines.forEach((l) => log(l));
      log('');
      log(`(also saved to ${cmpPath})`);
    }
  } finally {
    try { await evidence && evidence.stopVideo(); } catch (_) { }
    await ctrl.closeAll().catch(() => {});

    const reportPath = path.join(outDir, 'recording.md');
    if (!fs.existsSync(reportPath)) {
      const note = [
        'THIS RECORDING DID NOT PRODUCE A REPORT.',
        '',
        `Session: ${session.label}`,
        `Finished: ${new Date().toString()}`,
        '',
        'Something stopped the recorder before it could write recording.json /',
        'recording.md. The full log of the run is in recorder.log next to this',
        'file — the last few lines there say what happened.',
      ];
      writeSessionNote(outDir, note);
      log('');
      log('*** The recording did NOT finish. Nothing was written. ***');
      log(`*** What happened: ${outDir}\\WHAT-HAPPENED.txt ***`);
      log(`*** The full run log: ${outDir}\\recorder.log ***`);
    } else {
      try { fs.unlinkSync(path.join(outDir, 'WHAT-HAPPENED.txt')); } catch (_) { }
    }
  }
}

main().then(() => process.exit(0)).catch((e) => {
  log('The recording failed: ' + e.message);
  if (e.stack) log(e.stack);
  process.exit(1);
});

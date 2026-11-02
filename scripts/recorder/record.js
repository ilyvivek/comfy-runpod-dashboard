#!/usr/bin/env node
/**
 * MST WEBPAGE INTERACTION RECORDING TOOL (2026-10-03, v2)
 *
 * === Why this exists ===
 * Google redesigns NotebookLM and AI Studio, and the notes-generation automation
 * breaks. Guessing the new layout from screenshots is slow and wrong. This tool
 * makes the USER the source of truth: you perform the sequence once by hand in a
 * real browser, and the recording tool captures every click, the exact element (with
 * its full HTML), what appeared afterwards, and how long the page took — then
 * compiles that into a draft script the app's replay runner can execute.
 *
 * It is a DEV TOOL. It lives in scripts/recorder/, which the installer does not
 * package, so it never ships inside the app.
 *
 * WHAT IS DECIDED UP FRONT (v2): the whole session is chosen before launch -
 * which tabs, which steps, in what order, on which page. Nothing is discovered
 * live. A session file may declare SETUP steps (get the environment ready: get
 * an artifact to exist so you can record a download) and RECORD steps (the
 * sequence that compiles into a script). Everything in SETUP is still captured
 * and kept in the report as context; only RECORD becomes a script.
 *
 * MULTI-TAB: a session may span several pages (copy the notes out of AI Studio,
 * paste them into NotebookLM). Every action is stamped with its tab, URL and
 * phase, and tabs the user opens mid-session are adopted automatically.
 *
 * ANY WEBPAGE: nothing here is site-specific. The session file names the URLs.
 *
 * THE PANEL NEVER COVERS A CONTROL: it picks the corner with the fewest
 * interactive elements under it, shrinks itself out of the way when the user
 * touches something near it, and can be dragged.
 *
 * THE TWO RULES IT ENFORCES:
 *  - Every step needs a proof that it worked. A step with no detectable change
 *    is flagged for a human instead of being written into the script.
 *  - On a tab marked `manualSendGate`, a Send/Run click is recorded as a
 *    BARRIER, never a step. The app must never press Send on your behalf there.
 *
 * USAGE:
 *   node scripts/recorder/record.js --list
 *   node scripts/recorder/record.js --session gnb-artifact-download
 *   node scripts/recorder/record.js --session aistudio-notes --compare-to out/aistudio-notes-XXXX
 *   node scripts/recorder/record.js --session gnb-paste-notes --no-store
 */

'use strict';

const fs = require('fs');
const path = require('path');

const { createSession } = require('./lib/session');
const { createEvidence } = require('./lib/evidence');
const { compileRecording } = require('./lib/compile');
const { writeRecording } = require('./lib/report');
const { saveDraft, listStored } = require('./lib/store-writer');
const { loadRecording, compareRecordings } = require('./lib/diff');

const FLOWS_DIR = path.join(__dirname, 'flows');
const OUT_DIR = path.join(__dirname, 'out');

const POLL_MS = 900;
const MAX_SESSION_MS = 60 * 60 * 1000;

// === Why this exists (2026-10-04) ===
// EVERY LINE IS ALSO WRITTEN INTO THE SESSION FOLDER. All eleven recording
// folders on disk were empty apart from an empty "screenshots" folder, with no
// report, no draft, no images and no video — and because the only record of the
// run was a console window that had long since closed, there was NO WAY to find
// out what went wrong. An empty folder is not evidence of anything; a folder
// that explains itself always is.
let LOG_FILE = null;

function log(msg) {
  const t = new Date().toTimeString().slice(0, 8);
  const line = `[MST Recording Tool ${t}] ${msg}`;
  process.stdout.write(line + '\n');
  if (LOG_FILE) {
    try { fs.appendFileSync(LOG_FILE, line + '\n', 'utf8'); } catch (_) { }
  }
}

// Write a plain-English file explaining what this session did or failed to do.
// Called from the finally block, so it runs on success, on "nothing captured",
// and on a crash — the session folder can never again be silent.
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

      // Ask every tab for its actions (new tabs included).
      const merged = await ctrl.readAll();

      // Capture evidence once per action, on the tab it happened in.
      for (const a of merged) {
        if (capturedGlobal.has(a.globalN)) continue;
        if (!a.pageAfter) continue;    // not settled yet
        a.evidence = a.evidence || {};
        await evidence.captureAction(a, ctrl.specFor(a.tabId));
        capturedGlobal.add(a.globalN);
      }

      // Did the user press Done on any tab?
      for (const id of ctrl.tabIds()) {
        const page = ctrl.tabFor(id);
        if (!page) continue;
        let done = null;
        try {
          done = await page.evaluate(() => {
            const r = window.__mstRecorder;
            if (!r) return null;
            const s = r.pushActions();
            // 2026-10-21: a tab whose session has not been restored yet (the
            // page is mid-reload) is NOT the user pressing Done. Treating it
            // as "done" killed the recording and wiped the panel on every
            // reload - the reason two GNB recordings produced no report.
            if (s.running || !s.hasSession) return null;
            return r.stop();
          });
        } catch (_) {
          continue;
        }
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
        'before the actions were performed — everything done before that is',
        'recorded as setup context only, and if nothing happened after it, there',
        'is nothing to write.',
        '',
        'Read recorder.log in this folder for the full run.',
      ]);
      await ctrl.abort();
      return;
    }
    const setupCount = actions.filter((a) => a.phase !== 'record').length;
    log(`Captured ${actions.length} action(s) (${setupCount} setup, ${actions.length - setupCount} recorded).`);

    const { draft, groups, barriers, gaps, warnings, setupActions } = compileRecording({ recording: { actions }, session, log });

    // === Why this exists (2026-10-03) — ONE draft PER GROUP ===
    // The app asks the script store for a script BY FLOW KEY: agent-flows.js
    // calls tryScript('gnb-paste-notes') and then tryScript('gnb-create-lecture').
    // Saving one combined blob under the SESSION key ('gnb-notes-generation')
    // therefore produced a draft the app would never load — the work would have
    // been thrown away. Each group is now saved under its own key, which is the
    // key the app actually asks for. The combined draft is still written to the
    // report folder (writeRecording does that) so the human-readable order is
    // preserved exactly as it was recorded.
    let storeResult = null;
    const storeResults = [];
    if (!flags.noStore) {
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
    } else {
      log('Skipping the script store (--no-store). The draft stays in this folder only.');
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

    // === Why this exists (2026-10-04) ===
    // If the run ended WITHOUT a report, say so here rather than leaving a bare
    // folder. Eleven such folders had accumulated with nothing to explain them.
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
        '',
        'This file exists so an empty folder is never left unexplained again.',
      ];
      writeSessionNote(outDir, note);
      log('');
      log('*** The recording did NOT finish. Nothing was written. ***');
      log(`*** What happened: ${outDir}\\WHAT-HAPPENED.txt ***`);
      log(`*** The full run log: ${outDir}\\recorder.log ***`);
      log('*** Read recorder.log — its last lines say why. ***');
    } else {
      // The session DID produce a report: clear the "still running" note so a
      // finished folder never claims to still be running.
      try { fs.unlinkSync(path.join(outDir, 'WHAT-HAPPENED.txt')); } catch (_) { }
    }
  }
}

main().then(() => process.exit(0)).catch((e) => {
  log('The recording failed: ' + e.message);
  if (e.stack) log(e.stack);
  process.exit(1);
});

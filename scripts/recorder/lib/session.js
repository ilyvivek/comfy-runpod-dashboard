/**
 * MST WEBPAGE INTERACTION RECORDING TOOL — multi-tab session controller (2026-10-03, v2)
 *
 * === Why this exists (v2) ===
 * v1 opened ONE page. The user was explicit that a real sequence can span tabs —
 * copying the finished notes out of AI Studio and pasting them into NotebookLM
 * is a single sequence across two pages. It must also work on ANY site, not just
 * the two Google ones we happen to automate.
 *
 * So this module manages a SESSION:
 *  - a set of tabs, each with an id, a URL and an optional manual-send gate,
 *  - which may be opened by the recording tool or already be open,
 *  - NEW tabs the user opens mid-session are adopted and injected too,
 *  - each tab runs its own recorder shim, and every action is stamped with the
 *    tab id + URL + phase so a cross-tab sequence stays coherent,
 *  - SETUP vs RECORD. Actions before the Record button are kept as CONTEXT (they
 *    explain how the environment was reached); only actions after it compile
 *    into a script. That answers "how do I record a download when there is
 *    nothing to download" — you do the steps that create the artifact, press
 *    Record, then do the download.
 *
 * The manual-send gate (contract #87) is now PER TAB and set by the session
 * file, not hardcoded to "AI Studio". Any site can declare `manualSendGate`.
 *
 * NOTHING here clicks. It opens/injects/reads.
 */

'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawn } = require('child_process');

const CDP_PORT = Number(process.env.MST_RECORDER_CDP_PORT || 9333);
const PROFILE_DIR = path.join(os.tmpdir(), 'mst-chrome-profile');

const REPO_ROOT = path.resolve(__dirname, '..', '..', '..');
const AUTOMATION_SCRIPT = path.join(REPO_ROOT, 'mst-automation.user.js');
const RECORDER_SHIM = path.join(__dirname, '..', 'recorder-inject.js');

function findChromePath() {
  const candidates = [
    process.env.PROGRAMFILES + '\\Google\\Chrome\\Application\\chrome.exe',
    process.env['PROGRAMFILES(X86)'] + '\\Google\\Chrome\\Application\\chrome.exe',
    process.env.LOCALAPPDATA + '\\Google\\Chrome\\Application\\chrome.exe',
    process.env.PROGRAMFILES + '\\Microsoft\\Edge\\Application\\msedge.exe',
    process.env['PROGRAMFILES(X86)'] + '\\Microsoft\\Edge\\Application\\msedge.exe',
    process.env.LOCALAPPDATA + '\\Microsoft\\Edge\\Application\\msedge.exe',
  ];
  for (const c of candidates) if (c && fs.existsSync(c)) return c;
  return null;
}

async function endpointAlive() {
  try {
    const res = await fetch(`http://127.0.0.1:${CDP_PORT}/json/version`);
    return res.ok;
  } catch (_) {
    return false;
  }
}

async function launchChrome(log) {
  const chromePath = findChromePath();
  if (!chromePath) {
    log('Could not find Chrome or Edge. Open one yourself and try again.');
    return false;
  }
  fs.mkdirSync(PROFILE_DIR, { recursive: true });
  log(`Starting "${chromePath}" on the debugging port ${CDP_PORT} with the app's own profile folder.`);
  const proc = spawn(chromePath, [
    `--remote-debugging-port=${CDP_PORT}`,
    `--user-data-dir=${PROFILE_DIR}`,
    '--no-first-run',
    '--no-default-browser-check',
    '--disable-background-timer-throttling',
    '--disable-renderer-backgrounding',
    '--disable-backgrounding-occluded-windows',
    '--disable-popup-blocking',
    '--window-size=1500,1000',
    'about:blank',
  ], { stdio: 'ignore', detached: true });
  proc.unref();
  for (let i = 0; i < 60; i++) {
    if (await endpointAlive()) return true;
    await new Promise((r) => setTimeout(r, 500));
  }
  return false;
}

/**
 * Create a session controller for a session definition.
 *
 * The session definition (a JSON file in flows/) looks like:
 * {
 *   key, label, summary,
 *   tabs: [ { id, label, url, match?, manualSendGate?, open?: true|false } ],
 *   setup: [ { id, tab, instruction, expectedOutcome, optional } ],
 *   steps: [ { id, tab, instruction, expectedOutcome, optional, script?: 'aistudio-prepare' } ],
 *   scriptKeys: { '<step group id>': '<script-store key>' }
 * }
 */
function createSession({ session, log }) {
  const tabs = new Map();   // tabId -> { id, page, spec, actions }
  let browser = null;
  let context = null;
  let phase = 'setup';
  let running = false;
  let stopped = false;
  let cancelled = false;
  let globalSeq = 0;

  async function ensureChrome() {
    if (await endpointAlive()) return true;
    log('No browser was listening on the debugging port — starting one.');
    return launchChrome(log);
  }

  async function attach() {
    let pw;
    try {
      pw = require('playwright-core');
    } catch (e) {
      throw new Error('playwright-core is not installed. Run "npm install" first. (' + e.message + ')');
    }
    browser = await pw.chromium.connectOverCDP(`http://127.0.0.1:${CDP_PORT}`);
    context = browser.contexts()[0];
    if (!context) throw new Error('The browser attached but exposed no page context.');
    log(`Attached to the running browser on port ${CDP_PORT}.`);

    // A tab the user opens mid-session is adopted and injected automatically.
    context.on('page', (page) => {
      adoptNewTab(page).catch((e) => log(`A new tab appeared but could not be adopted ("${e.message}") — you can still use it, it will simply not be recorded.`));
    });
  }

  /** Inject both scripts into a page and start its recorder. */
  async function injectPage(page, tabId) {
    const automationSource = fs.readFileSync(AUTOMATION_SCRIPT, 'utf8');
    const shimSource = fs.readFileSync(RECORDER_SHIM, 'utf8');
    await page.addInitScript({ content: automationSource }).catch(() => {});
    await page.addInitScript({ content: shimSource }).catch(() => {});
    await page.evaluate(automationSource).catch(() => {});
    await page.evaluate(shimSource);
    const ready = await page.evaluate(() => !!window.__mstRecorder);
    if (!ready) throw new Error('the recording tool shim did not load in this tab');
    const res = await page.evaluate((cfg) => window.__mstRecorder.start(cfg), {
      tab: { id: tabId },
      session: { key: session.key, label: session.label, steps: allSteps() },
    });
    log(`Tab "${tabId}" is ready (${(page.url() || '').slice(0, 70)}).`);
    return res;
  }

  /** A tab the user opened by hand. Give it an id and start recording on it. */
  async function adoptNewTab(page) {
    if (!running || !page || page.isClosed()) return;
    if (Array.from(tabs.values()).some((t) => t.page === page)) return;
    let url = '';
    try { url = page.url() || ''; } catch (_) { return; }
    if (!url || url === 'about:blank') return;
    const id = 'extra-' + (tabs.size + 1);
    log(`A new tab was opened (${url.slice(0, 70)}) — recording it as "${id}".`);
    tabs.set(id, { id, page, spec: { id, manualSendGate: false, adopted: true }, actions: [] });
    try {
      await injectPage(page, id);
    } catch (_) { /* logged inside */ }
  }

  function allSteps() {
    // Setup steps are shown but never compiled; both are in the panel so the
    // user can see the whole plan at once.
    const setup = (session.setup || []).map((s) => Object.assign({}, s));
    const steps = (session.steps || []).map((s) => Object.assign({}, s));
    return setup.concat(steps);
  }

  /** Open (or reuse) every tab the session declares, then start all recorders. */
  async function begin() {
    await ensureChrome();
    await attach();
    const specs = session.tabs || [{ id: 'page', url: session.url, label: session.label }];
    if (specs.length === 0) throw new Error('The session declares no tabs.');

    for (const spec of specs) {
      let page = null;
      // Reuse an already-open tab when the session says to, or when the URL matches.
      if (spec.reuseExisting !== false) {
        const existing = context.pages().find((p) => {
          if (p.isClosed()) return false;
          let u = '';
          try { u = p.url() || ''; } catch (_) { return false; }
          if (!u || u === 'about:blank') return false;
          if (spec.match) return new RegExp(spec.match, 'i').test(u);
          return spec.url ? u.startsWith(String(spec.url).split('?')[0]) : false;
        });
        if (existing) {
          page = existing;
          log(`Reusing the tab that is already open for "${spec.id}" (${page.url().slice(0, 70)}).`);
        }
      }
      if (!page) {
        if (spec.open === false) {
          log(`Tab "${spec.id}" is marked "do not open" — open it yourself in this browser window and it will be picked up.`);
          continue;
        }
        log(`Opening a tab for "${spec.id}" (${spec.url}).`);
        page = await context.newPage();
        await page.goto(spec.url, { waitUntil: 'domcontentloaded', timeout: 60000 }).catch((e) => {
          log(`The page "${spec.id}" did not finish loading in time ("${e.message}") — continuing anyway.`);
        });
        await page.waitForTimeout(2500);
      }
      tabs.set(spec.id, { id: spec.id, page, spec, actions: [] });
      await injectPage(page, spec.id);
    }
    if (tabs.size === 0) throw new Error('No tab could be prepared for recording.');
    running = true;
    return Array.from(tabs.keys());
  }

  /** Bring every declared tab forward, newest last, so the user can work through them. */
  async function focusAll() {
    for (const t of tabs.values()) {
      await t.page.bringToFront().catch(() => {});
      await t.page.waitForTimeout(200);
    }
  }

  /** The planned checklist entry a captured action belongs to. */
  function plannedStepFor(behaviorId) {
    if (!behaviorId) return null;
    const all = (session.steps || []).concat(session.setup || []);
    for (const s of all) {
      if (s.id === behaviorId) return s;
    }
    return null;
  }

  /** The planned step's `script` field is the group a captured action belongs to. */
  function groupKeyFor(behaviorId) {
    if (!behaviorId) return null;
    const all = (session.steps || []).concat(session.setup || []);
    for (const s of all) {
      if (s.id === behaviorId) return s.script || null;
    }
    return null;
  }

  /**
   * The planned step's `clipboardParam` field names the SLOT PARAMETER the app
   * will supply on replay (e.g. "notesSlot").
   *
   * WHY THIS EXISTS (2026-10-03): a long paste used to compile to a hardcoded
   * `slot: "notes"`. The app pre-loads the clipboard into the slot it named
   * itself (agent-flows.js calls setClipboard with no slot, so it is "default",
   * and passes that name in as the `notesSlot` parameter). A hardcoded slot
   * therefore pastes from an EMPTY slot on replay - a script that looks right
   * and silently does nothing. The session file now says which parameter to
   * bind, and the compiler emits a {{placeholder}} the runner fills at run time.
   */
  function clipboardParamFor(behaviorId) {
    if (!behaviorId) return null;
    const all = (session.steps || []).concat(session.setup || []);
    for (const s of all) {
      if (s.id === behaviorId) return s.clipboardParam || null;
    }
    return null;
  }

  /** Cross over from SETUP into RECORD on every tab at once. */
  async function beginRecord() {
    phase = 'record';
    for (const t of tabs.values()) {
      await t.page.evaluate(() => window.__mstRecorder.beginRecord()).catch(() => {});
    }
    log('--- The session is now RECORDING. Only what happens from here compiles into a script. ---');
    return phase;
  }

  /** Read every tab's actions and merge them into one time-ordered list. */
  async function readAll() {
    const merged = [];
    for (const t of tabs.values()) {
      let state = null;
      try {
        state = await t.page.evaluate(() => (window.__mstRecorder ? window.__mstRecorder.pushActions() : null));
      } catch (_) {
        continue;   // the tab is mid-navigation
      }
      if (!state) continue;
      t.actions = state.actions || [];
      t.phase = state.phase;
      t.url = state.url;
      // Stamp a session-wide sequence number so cross-tab order is unambiguous.
      for (const a of t.actions) {
        a.tabId = t.id;
        a.tabLabel = t.spec && t.spec.label ? t.spec.label : t.id;
        a.manualSendGate = !!(t.spec && t.spec.manualSendGate);
        a.tabUrl = t.url || (t.page.url ? t.page.url() : '');
        a.groupKey = groupKeyFor(a.behaviorId);
        a.clipboardParam = clipboardParamFor(a.behaviorId);
        // A step the PLAN marked as a wait ("wait until the spinner stops") is a
        // real wait; an ordinary pause between two clicks is not. Carrying this
        // flag is what lets the compiler tell them apart instead of inventing a
        // wait for every pause, which flooded the 2026-10-03 draft with 18 of
        // them and blocked it at the store gate.
        const planned = plannedStepFor(a.behaviorId);
        a.isWait = !!(planned && planned.isWait);
        a.behaviorText = (planned && (planned.short || planned.instruction)) || '';
      }
      merged.push.apply(merged, t.actions);
    }
    merged.sort((a, b) => (a.atMs || 0) - (b.atMs || 0));
    globalSeq = 0;
    merged.forEach((a) => { a.globalN = ++globalSeq; });
    return merged;
  }

  /** The set of tabs that have a settled action the caller has not yet captured. */
  function tabIds() {
    return Array.from(tabs.keys());
  }

  function tabFor(id) {
    const t = tabs.get(id);
    return t ? t.page : null;
  }

  function specFor(id) {
    const t = tabs.get(id);
    return t ? t.spec : null;
  }

  async function finish() {
    const actions = await readAll();
    for (const t of tabs.values()) {
      await t.page.evaluate(() => window.__mstRecorder.stop()).catch(() => {});
    }
    running = false;
    stopped = true;
    return actions;
  }

  async function abort() {
    for (const t of tabs.values()) {
      await t.page.evaluate(() => window.__mstRecorder.cancel()).catch(() => {});
    }
    running = false;
    cancelled = true;
  }

  async function closeAll() {
    for (const t of tabs.values()) {
      try { await t.page.close(); } catch (_) { }
    }
    tabs.clear();
    try { await browser.close(); } catch (_) { }
  }

  return {
    begin,
    focusAll,
    beginRecord,
    readAll,
    finish,
    abort,
    closeAll,
    tabIds,
    tabFor,
    specFor,
    tabs,
    get phase() { return phase; },
    get running() { return running; },
    get stopped() { return stopped; },
    get cancelled() { return cancelled; },
  };
}

module.exports = { createSession, findChromePath, endpointAlive, launchChrome, CDP_PORT };
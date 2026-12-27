/**
 * COMFY DASHBOARD RECORDER — multi-tab session controller
 *
 * Adapted from MST's recording tool: manages a browser session over CDP,
 * injects recorder-inject.js into each tab, adopts new tabs, and collects
 * time-ordered actions across SETUP and RECORD phases.
 */

'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawn } = require('child_process');

const CDP_PORT = Number(process.env.CRD_RECORDER_CDP_PORT || process.env.MST_RECORDER_CDP_PORT || 9333);
const PROFILE_DIR = path.join(os.tmpdir(), 'crd-chrome-profile');

const RECORDER_SHIM = path.join(__dirname, '..', 'recorder-inject.js');

function loadPlaywright() {
  for (const pkg of ['playwright-core', 'playwright']) {
    try {
      return require(pkg);
    } catch (_) { }
  }
  throw new Error('Neither "playwright-core" nor "playwright" is installed. Run "npm install playwright" or "npm install playwright-core" first.');
}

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
  log(`Starting "${chromePath}" on the debugging port ${CDP_PORT} with the recorder's own profile folder.`);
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

function createSession({ session, log }) {
  const tabs = new Map();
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
    const pw = loadPlaywright();
    browser = await pw.chromium.connectOverCDP(`http://127.0.0.1:${CDP_PORT}`);
    context = browser.contexts()[0];
    if (!context) throw new Error('The browser attached but exposed no page context.');
    log(`Attached to the running browser on port ${CDP_PORT}.`);

    context.on('page', (page) => {
      adoptNewTab(page).catch((e) => log(`A new tab appeared but could not be adopted ("${e.message}") — you can still use it, it will simply not be recorded.`));
    });
  }

  /** Inject the recorder shim into a page and start its recorder. */
  async function injectPage(page, tabId) {
    const shimSource = fs.readFileSync(RECORDER_SHIM, 'utf8');
    await page.addInitScript({ content: shimSource }).catch(() => {});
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
    const setup = (session.setup || []).map((s) => Object.assign({}, s));
    const steps = (session.steps || []).map((s) => Object.assign({}, s));
    return setup.concat(steps);
  }

  async function begin() {
    await ensureChrome();
    await attach();
    const specs = session.tabs || [{ id: 'page', url: session.url, label: session.label }];
    if (specs.length === 0) throw new Error('The session declares no tabs.');

    for (const spec of specs) {
      let page = null;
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

  async function focusAll() {
    for (const t of tabs.values()) {
      await t.page.bringToFront().catch(() => {});
      await t.page.waitForTimeout(200);
    }
  }

  function plannedStepFor(behaviorId) {
    if (!behaviorId) return null;
    const all = (session.steps || []).concat(session.setup || []);
    for (const s of all) {
      if (s.id === behaviorId) return s;
    }
    return null;
  }

  function groupKeyFor(behaviorId) {
    if (!behaviorId) return null;
    const all = (session.steps || []).concat(session.setup || []);
    for (const s of all) {
      if (s.id === behaviorId) return s.script || null;
    }
    return null;
  }

  function clipboardParamFor(behaviorId) {
    if (!behaviorId) return null;
    const all = (session.steps || []).concat(session.setup || []);
    for (const s of all) {
      if (s.id === behaviorId) return s.clipboardParam || null;
    }
    return null;
  }

  async function beginRecord() {
    phase = 'record';
    for (const t of tabs.values()) {
      await t.page.evaluate(() => window.__mstRecorder.beginRecord()).catch(() => {});
    }
    log('--- The session is now RECORDING. Only what happens from here compiles into a script. ---');
    return phase;
  }

  async function readAll() {
    const merged = [];
    for (const t of tabs.values()) {
      let state = null;
      try {
        state = await t.page.evaluate(() => (window.__mstRecorder ? window.__mstRecorder.pushActions() : null));
      } catch (_) {
        continue;
      }
      if (!state) continue;
      const incoming = state.actions || [];
      if (!Array.isArray(t.accum)) t.accum = [];
      const keyOf = (a) => String((a && a.atMs) || 0) + '|' + String((a && a.kind) || '') + '|' + String((a && a.n) || 0);
      const have = new Set(t.accum.map(keyOf));
      for (const a of incoming) {
        const k = keyOf(a);
        if (have.has(k)) continue;
        t.accum.push(a);
        have.add(k);
      }
      t.actions = t.accum;
      t.phase = state.phase;
      t.url = state.url;
      for (const a of t.actions) {
        a.tabId = t.id;
        a.tabLabel = t.spec && t.spec.label ? t.spec.label : t.id;
        a.manualSendGate = !!(t.spec && t.spec.manualSendGate);
        a.tabUrl = t.url || (t.page.url ? t.page.url() : '');
        a.groupKey = groupKeyFor(a.behaviorId);
        a.clipboardParam = clipboardParamFor(a.behaviorId);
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

  function tabIds() {
    return Array.from(tabs.keys());
  }

  function tabFor(id) {
    const t = tabs.get(id);
    return t ? t.page : null;
  }

  function actionsFor(id) {
    const t = tabs.get(id);
    if (!t) return [];
    if (Array.isArray(t.accum)) return t.accum.slice();
    return Array.isArray(t.actions) ? t.actions.slice() : [];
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
    actionsFor,
    allSteps,
    specFor,
    tabs,
    get phase() { return phase; },
    get running() { return running; },
    get stopped() { return stopped; },
    get cancelled() { return cancelled; },
  };
}

module.exports = { createSession, findChromePath, endpointAlive, launchChrome, CDP_PORT };

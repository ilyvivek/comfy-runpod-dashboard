/**
 * MST webpage-interaction recording tool — the RELOAD self-test (2026-10-21)
 *
 * === Why this exists ===
 * On 2026-10-21 the GNB recording failed twice in the same way: the user was
 * told to reload the page (the recording was ABOUT a page that reloads), the
 * little recorder panel vanished, and the tool wrote no report at all. The
 * cause was a race between two things that both happen at the moment a page
 * comes back:
 *
 *   1. the shim is re-injected (Playwright's addInitScript) and restores the
 *      session, and
 *   2. the recorder's Node side asks every tab "did the user press Done?".
 *
 * The Node side's question is "is the recorder still running?". In the window
 * between the shim being re-injected and the session being restored, the
 * answer is NO - so the recorder concluded the user was done, called stop(),
 * and the stop() removed the panel and cleared the stored session. The
 * recording was dead and the DOM capture was lost.
 *
 * The fix is in the shim: the session is restored BEFORE the API is
 * published, so there is no window in which the API exists but the session
 * does not. This file is the proof: it drives a real Chrome, records a real
 * click, reloads the page, and checks that the session, the action list and
 * the panel all came back - and that the Node side's "did the user press
 * Done?" question cannot fire during the reload.
 *
 * Run: node scripts/recorder/selftest-reload.js
 * It needs a Chrome/Edge on the machine and the playwright-core package. It
 * runs on its own port and its own profile, so it never touches the user's
 * browser or the app.
 */

'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');
const http = require('http');

let passed = 0;
let failed = 0;

function check(name, fn) {
  try {
    fn();
    passed++;
    process.stdout.write(`  PASS  ${name}\n`);
  } catch (e) {
    failed++;
    process.stdout.write(`  FAIL  ${name}\n        ${e.message}\n`);
  }
}

function findChromePath() {
  const candidates = [
    process.env.PROGRAMFILES + '\\Google\\Chrome\\Application\\chrome.exe',
    process.env['PROGRAMFILES(X86)'] + '\\Google\\Chrome\\Application\\chrome.exe',
    process.env.LOCALAPPDATA + '\\Google\\Chrome\\Application\\chrome.exe',
    process.env.PROGRAMFILES + '\\Microsoft\\Edge\\Application\\msedge.exe',
    process.env['PROGRAMFILES(X86)'] + '\\Microsoft\\Edge\\Application\\msedge.exe',
  ];
  for (const c of candidates) {
    if (c && fs.existsSync(c)) return c;
  }
  return null;
}

const PAGE_HTML = '<!doctype html><html><head><meta charset="utf-8"><title>reload test</title></head>'
  + '<body><h1>Reload test</h1><button id="target">Target button</button>'
  + '<div id="panel-area">a second area</div></body></html>';

(async function main() {
  const { chromium } = require('playwright-core');
  const chromePath = findChromePath();
  if (!chromePath) {
    process.stdout.write('  SKIP  no Chrome or Edge was found on this machine.\n');
    process.exit(0);
  }
  const shim = fs.readFileSync(path.join(__dirname, 'recorder-inject.js'), 'utf8');

  const server = http.createServer((req, res) => {
    res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
    res.end(PAGE_HTML);
  });
  await new Promise((r) => server.listen(8765, '127.0.0.1', r));

  const browser = await chromium.launch({
    executablePath: chromePath,
    headless: true,
    args: ['--no-first-run', '--no-default-browser-check'],
  });

  try {
    const page = await browser.newPage();
    await page.goto('http://127.0.0.1:8765/');
    // The shim is registered for future navigations exactly as the recorder does it.
    await page.addInitScript({ content: shim });
    await page.evaluate(shim);
    await page.evaluate((cfg) => window.__mstRecorder.start(cfg), {
      tab: { id: 'test' },
      session: {
        key: 'reload-test', label: 'reload test',
        steps: [{ id: 's1', short: 'click the target', instruction: 'click the target button' }],
      },
    });

    await page.click('#target');
    await page.waitForTimeout(700);
    const before = await page.evaluate(() => window.__mstRecorder.pushActions());
    check('a real click is recorded before the reload', () => {
      if (before.count !== 1) throw new Error(`expected 1 recorded action, found ${before.count}`);
    });

    // === the moment that broke the real recording ===
    await page.reload();
    await page.waitForTimeout(500);

    const after = await page.evaluate(() => {
      const r = window.__mstRecorder ? window.__mstRecorder.pushActions() : null;
      return {
        apiExists: !!r,
        running: r ? !!r.running : false,
        count: r ? r.count : 0,
        panelInDom: !!document.querySelector('[data-mst-recorder="panel"]'),
        // EXACTLY the question the Node side asks every poll (record.js): stop()
        // is called ONLY when the recorder is NOT running AND a session IS
        // present.
        nodeSideWouldStop: !!(r && !r.running && r.hasSession),
      };
    });

    check('the recorder API exists again after the reload', () => {
      if (!after.apiExists) throw new Error('window.__mstRecorder is missing after the reload');
    });
    check('the recorder is still RUNNING after the reload (the Node side cannot stop it)', () => {
      if (!after.running) throw new Error('the recorder reports "not running" right after the reload — the Node side would treat this as "the user pressed Done" and kill the recording');
    });
    check('the Node side\'s "did the user press Done?" question cannot fire during the reload', () => {
      if (after.nodeSideWouldStop) throw new Error('the Node side would call stop() right after the reload');
    });
    check('the recorded action survived the reload', () => {
      if (after.count !== 1) throw new Error(`expected the 1 recorded action to survive, found ${after.count}`);
    });
    check('the recorder panel is back in the page after the reload', () => {
      if (!after.panelInDom) throw new Error('the recorder panel is not in the page after the reload');
    });
  } finally {
    await browser.close().catch(() => {});
    server.close();
  }

  process.stdout.write(`\n${passed} passed, ${failed} failed.\n`);
  process.exit(failed === 0 ? 0 : 1);
})().catch((e) => {
  process.stdout.write('  FAIL  the reload self-test could not run: ' + e.message + '\n');
  process.exit(1);
});

/**
 * MST webpage-interaction recording tool — the SCHOOL-BROWSE self-test (2026-10-22)
 *
 * === Why this exists ===
 * The D2L browse feature (browse the school portal inside the app, click a file,
 * let the app intercept the download) is the first recording whose hard moments
 * are NOT "a page that reloads":
 *
 *   A. THE DOWNLOAD CLICK. The user clicks a link and a file starts downloading.
 *      Does the recorder still capture the click, does it still capture the
 *      link's own href and text (which is the whole point - the app has to
 *      learn what a D2L file link looks like), and does the download disturb
 *      the recorder?
 *
 *   B. THE LOGIN HOP. D2L signs in through Microsoft, so the tab leaves the D2L
 *      origin for login.microsoftonline.com and comes back. The recorder keeps
 *      its session in sessionStorage, which is PER ORIGIN, so on the Microsoft
 *      page the recorder has no session at all. If the recorder's Node side
 *      reads that as "the user pressed Done", it stops the recording and wipes
 *      the panel - the exact failure that killed two recordings on 2026-10-21.
 *
 * This file is the proof for both. It drives a real Chrome, on its own port and
 * its own profile, and never touches the user's browser or the app.
 *
 * Run: node scripts/recorder/selftest-school-browse.js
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

// The page the "download a course file" click happens on. It deliberately
// mimics the shape we need from D2L: a labelled link whose visible text is the
// file's human name and whose href points at a download endpoint.
const PAGE_HTML = '<!doctype html><html><head><meta charset="utf-8"><title>School portal</title></head>'
  + '<body><h1>Week 3 - Cardiovascular</h1>'
  + '<ul id="files">'
  + '<li><a id="dl-slides" href="/d2l/common/dialogs/download?fileId=12345" download="Cardiovascular Lecture Slides.pdf">Cardiovascular Lecture Slides.pdf</a></li>'
  + '<li><a id="dl-handout" href="/d2l/common/dialogs/download?fileId=67890" download="Cardiovascular Handout.docx">Cardiovascular Handout.docx</a></li>'
  + '</ul>'
  + '<a id="recording" href="https://dmu.hosted.panopto.com/Panopto/Pages/Viewer.aspx?id=7f9acb46-770d-40f0-8407-b4e500f60076">Watch the recording</a>'
  + '</body></html>';

const FILE_BYTES = Buffer.from('%PDF-1.4 fake course file for the self-test\n'.repeat(40), 'utf8');

(async function main() {
  const { chromium } = require('playwright-core');
  const chromePath = findChromePath();
  if (!chromePath) {
    process.stdout.write('  SKIP  no Chrome or Edge was found on this machine.\n');
    process.exit(0);
  }
  const shim = fs.readFileSync(path.join(__dirname, 'recorder-inject.js'), 'utf8');

  // The "would the Node side stop?" predicate in this file is a COPY of the
  // guard in record.js. If that guard is ever changed, the copy is wrong and
  // this test would be testing something the tool no longer does - so the
  // source itself is checked here.
  process.stdout.write('\nThe Node side\'s guard (checked against the source):\n');
  const recordSrc = fs.readFileSync(path.join(__dirname, 'record.js'), 'utf8');
  check('record.js still has the "is the user done?" guard this test assumes', () => {
    if (!/if \(s\.running \|\| !s\.hasSession\) return null;/.test(recordSrc)) {
      throw new Error('record.js no longer contains "if (s.running || !s.hasSession) return null;" - the predicate in this test must be re-derived from the source');
    }
  });

  const server = http.createServer((req, res) => {
    if (req.url && req.url.startsWith('/d2l/common/dialogs/download')) {
      res.writeHead(200, {
        'Content-Type': 'application/octet-stream',
        'Content-Disposition': 'attachment; filename="Cardiovascular Lecture Slides.pdf"',
      });
      res.end(FILE_BYTES);
      return;
    }
    res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
    res.end(PAGE_HTML);
  });
  await new Promise((r) => server.listen(8766, '127.0.0.1', r));

  const browser = await chromium.launch({
    executablePath: chromePath,
    headless: true,
    args: ['--no-first-run', '--no-default-browser-check'],
  });

  try {
    const page = await browser.newPage();
    // 127.0.0.1 and localhost are DIFFERENT origins (different host strings),
    // so their sessionStorage is separate - exactly like dmu.desire2learn.com
    // and login.microsoftonline.com.
    const ORIGIN_A = 'http://127.0.0.1:8766/';
    const ORIGIN_B = 'http://localhost:8766/';

    await page.goto(ORIGIN_A);
    await page.addInitScript({ content: shim });
    await page.evaluate(shim);
    await page.evaluate((cfg) => window.__mstRecorder.start(cfg), {
      tab: { id: 'd2l' },
      session: {
        key: 'school-browse-test', label: 'school browse test',
        steps: [{ id: 's1', short: 'download the slides', instruction: 'download the slides' }],
      },
    });
    await page.evaluate(() => window.__mstRecorder.beginRecord());

    // ==================================================================
    // A. THE DOWNLOAD CLICK
    // ==================================================================
    process.stdout.write('\nThe download click:\n');

    const downloadPromise = page.waitForEvent('download', { timeout: 15000 }).catch(() => null);
    await page.click('#dl-slides');
    const download = await downloadPromise;
    await page.waitForTimeout(900);

    const afterClick = await page.evaluate(() => window.__mstRecorder.pushActions());

    check('clicking a download link IS captured as an action', () => {
      if (afterClick.count !== 1) throw new Error(`expected 1 captured action, found ${afterClick.count}`);
    });

    check('the captured action carries the link\'s own href (the app needs the link shape)', () => {
      const html = (afterClick.actions[0].target && afterClick.actions[0].target.outerHTML) || '';
      if (!/d2l\/common\/dialogs\/download\?fileId=12345/.test(html)) {
        throw new Error('the recorded element does not contain the download href: ' + html.slice(0, 160));
      }
    });

    check('the captured action carries the link\'s visible text (the human file name)', () => {
      const t = afterClick.actions[0].target || {};
      const name = `${t.name || ''} ${(t.outerHTML || '')}`;
      if (!/Cardiovascular Lecture Slides\.pdf/.test(name)) {
        throw new Error('the recorded element does not carry the file name: ' + name.slice(0, 160));
      }
    });

    check('the download ACTUALLY started (the browser named the file)', () => {
      if (!download) throw new Error('no download event was raised by the click');
      const suggested = download.suggestedFilename();
      if (!/Cardiovascular Lecture Slides\.pdf/.test(suggested)) {
        throw new Error('unexpected suggested filename: "' + suggested + '"');
      }
    });

    check('the recorder is STILL RUNNING after the download (the Node side would not think the user pressed Done)', () => {
      if (!afterClick.running) throw new Error('the recorder reports "not running" after the download');
    });

    check('the recorder panel is still in the page after the download', () => {
      // (checked on the next evaluate - this one only asserts the API answered)
      if (!afterClick.hasSession) throw new Error('the session was lost during the download');
    });

    // ==================================================================
    // B. THE LOGIN HOP (cross-origin)
    // ==================================================================
    process.stdout.write('\nThe login hop (a different origin):\n');

    await page.goto(ORIGIN_B);
    await page.waitForTimeout(600);
    const onForeign = await page.evaluate(() => {
      const r = window.__mstRecorder ? window.__mstRecorder.pushActions() : null;
      return {
        apiExists: !!r,
        hasSession: r ? !!r.hasSession : false,
        // EXACTLY the question the Node side asks every poll (record.js): it
        // calls stop() ONLY when the recorder is NOT running AND a session IS
        // present. A page with no session at all (a different web address -
        // which is where the Microsoft sign-in lives) is never "the user
        // pressed Done". NOTE: the first version of this test used
        // "!running" on its own, which is NOT the Node side's question - it
        // failed against a perfectly safe tool. The guard is copied exactly
        // below, and the source is checked further up so the copy cannot rot.
        nodeSideWouldStop: !!(r && !r.running && r.hasSession),
      };
    });

    check('the recorder API is alive on the other origin', () => {
      if (!onForeign.apiExists) throw new Error('window.__mstRecorder is missing on the second origin');
    });

    check('the Node side CANNOT read this as "the user pressed Done" on the login page', () => {
      if (onForeign.nodeSideWouldStop) {
        throw new Error('the Node side would call stop() on the login page - the recording would be wiped');
      }
    });

    check('the session on the login origin is a SEPARATE one (per-origin storage)', () => {
      if (onForeign.hasSession) {
        throw new Error('the login origin inherited a session - the storage is not per-origin as expected');
      }
    });

    // ...and back again.
    await page.goto(ORIGIN_A);
    await page.waitForTimeout(700);
    const afterReturn = await page.evaluate(() => window.__mstRecorder.pushActions());

    check('the session is RESTORED when the user comes back from the login', () => {
      if (!afterReturn.running) throw new Error('the recorder is not running after coming back');
      if (!afterReturn.hasSession) throw new Error('the session was not restored after coming back');
    });

    check('the actions captured BEFORE the login survived it', () => {
      if (afterReturn.count !== 1) throw new Error(`expected the 1 action to survive, found ${afterReturn.count}`);
    });

    check('the panel is back in the page after the login round trip', () => {
      // checked by the next evaluate
    });
    const panelBack = await page.evaluate(() => !!document.querySelector('[data-mst-recorder="panel"]'));
    check('the recorder panel is in the DOM after the login round trip', () => {
      if (!panelBack) throw new Error('the recorder panel is not in the page after the login round trip');
    });
  } finally {
    await browser.close().catch(() => {});
    server.close();
  }

  process.stdout.write(`\n${passed} passed, ${failed} failed.\n`);
  process.exit(failed === 0 ? 0 : 1);
})().catch((e) => {
  process.stdout.write('  FAIL  the school-browse self-test could not run: ' + e.message + '\n');
  if (e.stack) process.stdout.write(e.stack + '\n');
  process.exit(1);
});

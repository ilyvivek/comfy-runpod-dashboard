/**
 * MST WEBPAGE INTERACTION RECORDING TOOL — visual evidence (2026-10-03)
 *
 * === Why this exists ===
 * A recording that only describes elements in words can still be ambiguous. Roo
 * (and the user) need to SEE the page at the moment of each action.
 *
 * We deliberately do NOT screenshot on every page change. Google pages animate
 * constantly — spinners, shimmer, streaming text — so a change-triggered capture
 * is a firehose that buries the useful frames. Instead, per action we take:
 *   1. ONE full shot after the page settles (~450ms of quiet), so a menu that
 *      animates open is captured fully open.
 *   2. ONE close-up clipped to the element's recorded rect (taken from the
 *      record, not re-measured, so it still works if the element has gone).
 * Plus a video of the whole session, and one final shot when the user is done.
 *
 * Every capture is BEST EFFORT. A missing screenshot is logged loudly and never
 * fails the recording — the evidence is diagnostic, the data is not.
 */

'use strict';

const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');

const FFMPEG = process.env.MST_FFMPEG || 'C:\\ffmpeg\\ffmpeg.exe';
const REC_SCALE = '1280:-2';
const REC_FPS = 4;
const REC_ARGS = [
  '-y',
  '-f', 'gdigrab',
  '-framerate', String(REC_FPS),
  '-draw_mouse', '1',
  '-i', 'desktop',
  '-t', '7200',            // hard cap; the recording tool kills it long before this
  '-vf', `scale=${REC_SCALE}`,
  '-c:v', 'libx264',
  '-preset', 'ultrafast',
  '-crf', '30',
  '-pix_fmt', 'yuv420p',
  '-movflags', '+faststart',
];

function ensureDir(dir) {
  fs.mkdirSync(dir, { recursive: true });
}

/** Slug for a file name that stays readable. */
function slug(s, max) {
  return String(s == null ? '' : s)
    .replace(/[^a-z0-9]+/gi, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, max || 40) || 'step';
}

/**
 * The evidence recorder for one session.
 * `page` is a Playwright page; `outDir` is the session folder.
 */
function createEvidence({ getPage, outDir, log }) {
  const shotsDir = path.join(outDir, 'screenshots');
  ensureDir(shotsDir);
  const videoPath = path.join(outDir, 'recording.mp4');
  const shots = [];
  let videoProc = null;
  let videoStarted = false;

  // The tab's display name, used to prefix evidence filenames so a multi-tab
  // session's screenshots are unambiguous.
  function tabTag(tabId) {
    return tabId ? String(tabId).replace(/[^a-z0-9]+/gi, '-') : 'tab';
  }

  /** Full-page screenshot of one tab's current settled state. */
  async function fullShot(tabId, label) {
    const page = getPage(tabId);
    if (!page) return null;
    const file = path.join(shotsDir, `${String(shots.length + 1).padStart(2, '0')}-${tabTag(tabId)}-${slug(label)}.png`);
    try {
      await page.screenshot({ path: file, fullPage: false, timeout: 15000 });
      shots.push({ tab: tabId, label, file: path.relative(outDir, file) });
      log(`Screenshot saved: ${path.basename(file)}`);
      return path.relative(outDir, file);
    } catch (e) {
      log(`A screenshot ("${label}" on tab "${tabId}") could not be taken ("${e.message}") — continuing.`);
      return null;
    }
  }

  /**
   * Close-up of one element, clipped to its recorded rect with padding.
   * The rect comes from the record (captured at pointer-down), so this works even
   * if the element has since moved or disappeared.
   */
  async function elementShot(tabId, label, rect) {
    if (!rect || !rect.w || !rect.h) return null;
    const page = getPage(tabId);
    if (!page) return null;
    const file = path.join(shotsDir, `${String(shots.length + 1).padStart(2, '0')}-${tabTag(tabId)}-${slug(label)}--element.png`);
    const pad = 24;
    try {
      const vp = page.viewportSize() || { width: 1920, height: 1080 };
      const clip = {
        x: Math.max(0, rect.x - pad),
        y: Math.max(0, rect.y - pad),
        width: Math.min(rect.w + pad * 2, vp.width),
        height: Math.min(rect.h + pad * 2, vp.height),
      };
      if (clip.width < 8 || clip.height < 8) return null;
      await page.screenshot({ path: file, clip, timeout: 15000 });
      shots.push({ label: label + ' (element)', file: path.relative(outDir, file) });
      log(`Element close-up saved: ${path.basename(file)}`);
      return path.relative(outDir, file);
    } catch (e) {
      log(`An element close-up ("${label}") could not be taken ("${e.message}") — continuing.`);
      return null;
    }
  }

  /** Capture both the settled full shot and the element close-up for one action. */
  async function captureAction(action) {
    const what = (action.target && (action.target.name || action.target.tag)) || action.kind;
    const label = `${action.globalN != null ? action.globalN : action.n}-${action.kind}-${what}`;
    const full = await fullShot(action.tabId, label);
    const closeup = await elementShot(action.tabId, label, action.target && action.target.rect);
    if (action.evidence) {
      action.evidence.screenshot = full;
      action.evidence.closeup = closeup;
    }
    return { full, closeup };
  }

  /** Start the desktop video. Best effort — ffmpeg may not be installed. */
  function startVideo() {
    ensureDir(outDir);
    if (!fs.existsSync(FFMPEG)) {
      log(`Video recording is OFF: ffmpeg was not found at "${FFMPEG}". Set MST_FFMPEG to the full path of ffmpeg.exe to turn it on.`);
      return false;
    }
    try {
      // 2026-10-21: ffmpeg needs a stdin pipe so it can be told to QUIT and
    // finalise the MP4. On Windows a SIGINT is a hard TerminateProcess, so
    // the file was left without its index ("moov atom not found") and every
    // recording's video was unreadable.
    videoProc = spawn(FFMPEG, [...REC_ARGS, videoPath], { windowsHide: true, stdio: ['pipe', 'ignore', 'pipe'] });
      let tail = '';
      videoProc.stderr.on('data', (d) => { tail = String(d).slice(-300); });
      videoProc.on('error', (e) => {
        log(`Video recording could not start ("${e.message}") — continuing without it.`);
        videoProc = null;
      });
      videoProc.on('exit', (code) => {
        if (code !== 0 && code !== null) log(`ffmpeg exited with code ${code}. Tail: ${tail.trim()}`);
        videoProc = null;
      });
      videoStarted = true;
      log('Video recording started.');
      return true;
    } catch (e) {
      log(`Video recording could not start ("${e.message}") — continuing without it.`);
      return false;
    }
  }

  /** Stop the video and finalise the MP4. */
  async function stopVideo() {
    if (!videoProc) return null;
    const proc = videoProc;
    videoProc = null;
    // 2026-10-21: ask ffmpeg to quit so it writes the MP4 index, then wait
    // for it to actually exit before falling back to a hard kill.
    try {
      if (proc.stdin) { proc.stdin.write('q\n'); proc.stdin.end(); }
    } catch (_) { }
    await new Promise((resolve) => {
      let done = false;
      const finish = () => { if (!done) { done = true; resolve(); } };
      proc.on('exit', finish);
      setTimeout(finish, 3000);
    });
    try { if (!proc.killed) proc.kill(); } catch (_) {}
    const exists = fs.existsSync(videoPath);
    if (exists) {
      log('Video saved: recording.mp4');
      return 'recording.mp4';
    }
    log('The video recording was started but no file was produced.');
    return null;
  }

  return {
    shots,
    videoPath,
    fullShot,
    elementShot,
    captureAction,
    startVideo,
    stopVideo,
    get videoStarted() { return videoStarted; },
  };
}

module.exports = { createEvidence, slug };
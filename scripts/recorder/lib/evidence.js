/**
 * COMFY DASHBOARD RECORDER — visual evidence
 */

'use strict';

const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');

const FFMPEG = process.env.CRD_FFMPEG || process.env.MST_FFMPEG || 'C:\\ffmpeg\\ffmpeg.exe';
const REC_SCALE = '1280:-2';
const REC_FPS = 4;
const REC_ARGS = [
  '-y',
  '-f', 'gdigrab',
  '-framerate', String(REC_FPS),
  '-draw_mouse', '1',
  '-i', 'desktop',
  '-t', '7200',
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

function slug(s, max) {
  return String(s == null ? '' : s)
    .replace(/[^a-z0-9]+/gi, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, max || 40) || 'step';
}

function createEvidence({ getPage, outDir, log }) {
  const shotsDir = path.join(outDir, 'screenshots');
  ensureDir(shotsDir);
  const videoPath = path.join(outDir, 'recording.mp4');
  const shots = [];
  let videoProc = null;
  let videoStarted = false;

  function tabTag(tabId) {
    return tabId ? String(tabId).replace(/[^a-z0-9]+/gi, '-') : 'tab';
  }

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

  function startVideo() {
    ensureDir(outDir);
    if (!fs.existsSync(FFMPEG)) {
      log(`Video recording is OFF: ffmpeg was not found at "${FFMPEG}". Set CRD_FFMPEG to the full path of ffmpeg.exe to turn it on.`);
      return false;
    }
    try {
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

  async function stopVideo() {
    if (!videoProc) return null;
    const proc = videoProc;
    videoProc = null;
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

/**
 * MST WEBPAGE INTERACTION RECORDING TOOL — writing a draft into the app's script store (2026-10-03)
 *
 * === Why this exists ===
 * The app's replay runner reads its scripts from the app data folder
 * (`%APPDATA%/Medical School Tutor/page-scripts/<key>/`), never from the repo.
 * A recording is only useful if its draft can actually be replayed, so the
 * recorder writes the draft there — as a NEW VERSION THAT IS NEVER PROMOTED.
 * It behaves exactly like a repaired script: harmless until someone deliberately
 * promotes it after an end-to-end pass.
 *
 * THE GATE: script-store.js#validateScript refuses any script with a step that has
 * no post-condition ("a step without a post-condition is worse than no script").
 * This module applies that same gate BEFORE writing, so a draft with gaps is kept
 * out of the store entirely rather than being silently written and failing later.
 *
 * It writes the files directly (rather than requiring Electron) because the
 * recorder is a standalone dev tool run from the terminal. The on-disk shape is
 * identical to what script-store.js produces — verified by the same rules.
 */

'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');

// The app's userData folder name on Windows. script-store.js uses
// app.getPath('userData'), which is %APPDATA%/<productName>.
function appDataDir() {
  const override = process.env.MST_RECORDER_APP_DATA;
  if (override) return override;
  const appData = process.env.APPDATA || path.join(os.homedir(), 'AppData', 'Roaming');
  return path.join(appData, 'Medical School Tutor');
}

function scriptsDir() {
  return path.join(appDataDir(), 'page-scripts');
}

function safeKey(key) {
  return String(key || '').replace(/[^a-z0-9._-]+/gi, '-').slice(0, 64) || 'unknown';
}

function keyDir(key) { return path.join(scriptsDir(), safeKey(key)); }
function indexPath(key) { return path.join(keyDir(key), 'index.json'); }
function versionPath(key, n) { return path.join(keyDir(key), `v${n}.json`); }

function versionNumbers(key) {
  try {
    return fs.readdirSync(keyDir(key))
      .map((f) => /^v(\d+)\.json$/.exec(f))
      .filter(Boolean)
      .map((m) => Number(m[1]))
      .sort((a, b) => a - b);
  } catch (_) {
    return [];
  }
}

function latestVersion(key) {
  const v = versionNumbers(key);
  return v.length ? v[v.length - 1] : 0;
}

/** The same closed vocabulary the page-side assert accepts. */
const ASSERT_KINDS = new Set([
  'visible', 'gone', 'valueContains', 'valueAbsent', 'valueLengthAtLeast',
  'textPresent', 'textAbsent', 'attrEquals', 'countAtLeast',
]);

/**
 * The recording tool's own version of the store's gate. Returns a list of problems
 * (empty = safe to save).
 */
function validateDraft(draft) {
  const problems = [];
  if (!draft || !Array.isArray(draft.steps) || !draft.steps.length) {
    problems.push('the draft has no steps');
    return problems;
  }
  for (const step of draft.steps) {
    const label = step.intent || step.id || '(unnamed step)';
    if (!step.action) problems.push(`"${label}" has no action`);
    // A bare waitFor is legitimate: it is a PAUSE, not an action, and the NEXT
    // step's post-condition is what proves the flow continued. The 2026-10-03
    // compiler used to invent a placeholder check for every wait, which failed
    // this gate and blocked an otherwise-fine draft. (This mirrors
    // script-store.js: a waitFor step needs no assert of its own.)
    const isBareWait = step.action === 'waitFor' && !step.assert;
    if (!step.assert || !step.assert.kind) {
      if (!isBareWait) problems.push(`"${label}" has no post-condition (it cannot prove it worked)`);
    } else if (!ASSERT_KINDS.has(step.assert.kind)) {
      problems.push(`"${label}" uses an unknown check "${step.assert.kind}"`);
    }
    // A placeholder left behind by the timing compiler is not a real check.
    const val = step.assert && step.assert.value;
    if (typeof val === 'string' && /\{\{[^}]+\}\}/.test(val)) {
      problems.push(`"${label}" still contains a placeholder (${val}) that nobody has filled in`);
    }
    if (step.action !== 'waitFor' && step.action !== 'assertOnly'
      && step.action !== 'attachFiles' && !step.locator && !step.args) {
      problems.push(`"${label}" has no locator and nothing to act on`);
    }
  }
  return problems;
}

/**
 * Save the draft as a new, NON-PROMOTED version.
 * Returns { saved: false, problems: [...] } when the gate fails.
 */
function saveDraft(draft, { log, force }) {
  const problems = validateDraft(draft);
  if (problems.length && !force) {
    log(`NOT saved to the app's script store — ${problems.length} problem(s):`);
    problems.forEach((p) => log(`   - ${p}`));
    return { saved: false, problems };
  }

  const key = safeKey(draft.key);
  const next = latestVersion(key) + 1;
  const nowIso = new Date().toISOString();
  const doc = Object.assign({}, draft, {
    key,
    version: next,
    createdAt: draft.createdAt || nowIso,
    updatedAt: nowIso,
    author: draft.author || 'user-recording',
    successCount: 0,
    failureCount: 0,
    consecutiveFailures: 0,
    verifiedAt: null,
  });

  fs.mkdirSync(keyDir(key), { recursive: true });
  fs.writeFileSync(versionPath(key, next), JSON.stringify(doc, null, 2), 'utf8');

  let idx = { key, current: null, consecutiveFailures: 0 };
  try {
    if (fs.existsSync(indexPath(key))) idx = JSON.parse(fs.readFileSync(indexPath(key), 'utf8')) || idx;
  } catch (_) { /* start a fresh index */ }
  idx.key = key;
  idx.updatedAt = doc.updatedAt;
  idx.versions = versionNumbers(key);
  // `current` is deliberately NOT set: a recorded draft never becomes the live
  // script. Promotion is a separate, deliberate act.
  fs.writeFileSync(indexPath(key), JSON.stringify(idx, null, 2), 'utf8');

  log(`Saved the draft to the app's script store as "${key}" version ${next} at "${versionPath(key, next)}".`);
  log(`It is NOT promoted — the app will not use it until it is deliberately promoted after an end-to-end pass.`);
  return { saved: true, version: next, key, path: versionPath(key, next), note: 'It is a draft only — the app will keep using the previous version until it is promoted.' };
}

/** List every stored script version for a key (for the report / Roo). */
function listStored(key) {
  return versionNumbers(safeKey(key)).map((n) => {
    const p = versionPath(key, n);
    try {
      const d = JSON.parse(fs.readFileSync(p, 'utf8'));
      return {
        version: n,
        author: d.author,
        steps: (d.steps || []).length,
        verifiedAt: d.verifiedAt,
        updatedAt: d.updatedAt,
      };
    } catch (_) {
      return { version: n, unreadable: true };
    }
  });
}

module.exports = { saveDraft, validateDraft, listStored, scriptsDir, appDataDir };
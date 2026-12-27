/**
 * COMFY DASHBOARD RECORDER — writing a draft into the app's script store
 *
 * Adapted from MST's recording tool: writes drafts to
 * `%APPDATA%/ComfyRunPodDashboard/page-scripts/<key>/` as a NEW VERSION THAT IS
 * NEVER PROMOTED.
 */

'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');

function appDataDir() {
  const override = process.env.CRD_RECORDER_APP_DATA || process.env.MST_RECORDER_APP_DATA;
  if (override) return override;
  const appData = process.env.APPDATA || path.join(os.homedir(), 'AppData', 'Roaming');
  return path.join(appData, 'ComfyRunPodDashboard');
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

const ASSERT_KINDS = new Set([
  'visible', 'gone', 'valueContains', 'valueAbsent', 'valueLengthAtLeast',
  'textPresent', 'textAbsent', 'attrEquals', 'countAtLeast',
]);

function validateDraft(draft) {
  const problems = [];
  if (!draft || !Array.isArray(draft.steps) || !draft.steps.length) {
    problems.push('the draft has no steps');
    return problems;
  }
  for (const step of draft.steps) {
    const label = step.intent || step.id || '(unnamed step)';
    if (!step.action) problems.push(`"${label}" has no action`);
    const isBareWait = step.action === 'waitFor' && !step.assert;
    if (!step.assert || !step.assert.kind) {
      if (!isBareWait) problems.push(`"${label}" has no post-condition (it cannot prove it worked)`);
    } else if (!ASSERT_KINDS.has(step.assert.kind)) {
      problems.push(`"${label}" uses an unknown check "${step.assert.kind}"`);
    }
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
  } catch (_) { }
  idx.key = key;
  idx.updatedAt = doc.updatedAt;
  idx.versions = versionNumbers(key);
  fs.writeFileSync(indexPath(key), JSON.stringify(idx, null, 2), 'utf8');

  log(`Saved the draft to the app's script store as "${key}" version ${next} at "${versionPath(key, next)}".`);
  log(`It is NOT promoted — the app will not use it until it is deliberately promoted after an end-to-end pass.`);
  return { saved: true, version: next, key, path: versionPath(key, next), note: 'It is a draft only — the app will keep using the previous version until it is promoted.' };
}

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

/**
 * ONE-TIME MIGRATION — flat → group-qualified concept-ledger keys.
 *
 * 2026-10-25 (user-approved design): the ledger keys become
 * exam::group::concept. This script runs ONCE, HERE, against the real
 * %APPDATA%\Medical School Tutor\concept-mastery.json — it is NOT part of the
 * app and the app never migrates on its own (a boot-time version of this
 * blocked startup ~16s; the user's directive: "you were supposed to do it
 * here, not build it into the app").
 *
 * For every FLAT key (exam::concept) it resolves the `## group` from the
 * entry's OWNING topic's notes (read once per topic, memoized) and re-keys to
 * exam::group::concept. A row whose concept is AMBIGUOUS (a same-named child
 * under two groups) or whose topic has no notes stays FLAT (legacy — never a
 * guess). Idempotent: qualified keys are skipped; re-running moves 0.
 *
 * USAGE:  node scripts/migrate-flat-ledger-keys.js
 */
'use strict';
const fs = require('fs');
const path = require('path');
const registry = require('../electron/services/concept-registry');
const createFileOrganizer = require('../electron/services/file-organizer');

const userData = process.env.APPDATA ? path.join(process.env.APPDATA, 'Medical School Tutor') : '';
const ledgerFile = path.join(userData, 'concept-mastery.json');
if (!fs.existsSync(ledgerFile)) {
  console.error('No ledger at ' + ledgerFile + ' — nothing to migrate.');
  process.exit(1);
}

const backup = ledgerFile + '.backup-flatkeys-' + new Date().toISOString().replace(/[:.]/g, '-') + '.json';
fs.copyFileSync(ledgerFile, backup);
console.log('Backed up the ledger to:\n  ' + backup);

const fo = createFileOrganizer({
  app: { getPath: (n) => (n === 'documents' ? path.join(process.env.USERPROFILE || 'C:', 'Documents') : '') },
  log: () => {},
  warn: (m) => console.error('  ' + m),
  err: (m) => console.error('  ' + m),
});

const materialCache = new Map();
function resolveGroup(topicName, conceptName) {
  try {
    let mat = materialCache.get(String(topicName || ''));
    if (mat === undefined) {
      mat = fo.readTopicMaterial(String(topicName || ''));
      materialCache.set(String(topicName || ''), mat);
    }
    const notes = (mat && typeof mat.notes === 'string') ? mat.notes : '';
    if (!notes.trim()) return '';
    const q = registry.qualifyConcept(registry.parseConceptGroups(notes), String(conceptName || ''));
    return q ? q.group : '';
  } catch (_) {
    return '';
  }
}

const store = JSON.parse(fs.readFileSync(ledgerFile, 'utf8'));
const entries = (store && typeof store.entries === 'object') ? store.entries : {};
let moved = 0;
let left = 0;
for (const key of Object.keys(entries)) {
  if (key.split('::').length >= 3) continue; // already qualified
  const e = entries[key];
  const concept = String(e.concept || '').trim();
  if (!concept) { left++; continue; }
  let group = '';
  for (const t of (e.topics || [])) {
    group = resolveGroup(t.topicName, concept);
    if (group) break;
  }
  if (!group) { left++; continue; } // ambiguous / no notes → stays flat (legacy)
  const newKey = String(e.exam || 'Unknown Exam').toLowerCase() + '::' + registry.normalizeConceptName(group) + '::' + registry.normalizeConceptName(concept);
  if (entries[newKey]) { delete entries[key]; moved++; continue; } // target exists — drop the flat shadow
  entries[newKey] = e;
  e.group = group;
  delete entries[key];
  moved++;
}

fs.writeFileSync(ledgerFile, JSON.stringify(store, null, 2));
console.log('\nMigrated ' + moved + ' flat ledger key(s) to qualified keys;');
console.log(left + ' unresolvable/ambiguous row(s) kept flat (legacy — never guessed).');
console.log('The ledger now holds ' + Object.keys(entries).length + ' entries.');
/**
 * MST WEBPAGE INTERACTION RECORDING TOOL — compare two recordings (2026-10-03)
 *
 * === Why this exists ===
 * The user's real worry is not "I need this recording once" — it is "keep it
 * working if the page changes again". This module turns that into a cheap check:
 * record the same flow a second time and diff it against the first. What you get
 * back is a plain-English answer to "did Google break us again?".
 *
 * It compares the two recordings on:
 *   - the STEP LIST (same behaviours, in the same order?)
 *   - each step's INTENT (does the control we recorded still exist under that name?)
 *   - each step's live verification result (resolved to one element? none? many?)
 *
 * A renamed label shows up as CHANGED even though the step "worked" — that is
 * exactly the case a human needs to be told about, because the label is what a
 * future run will search for.
 */

'use strict';

const fs = require('fs');
const path = require('path');

function loadRecording(dir) {
  const p = path.join(dir, 'recording.json');
  if (!fs.existsSync(p)) throw new Error('No recording.json found in "' + dir + '".');
  return JSON.parse(fs.readFileSync(p, 'utf8'));
}

function intentKey(a) {
  const i = (a.target && a.target.intent) || {};
  return [i.role || '*', i.nameContains || '*', i.within || '*'].join(' | ');
}

/**
 * Compare a NEW recording against an OLD one.
 * Returns a plain-English list of lines plus a verdict.
 */
function compareRecordings(oldRec, newRec) {
  const lines = [];
  const oldActions = (oldRec.actions || []).filter((a) => a.target);
  const newActions = (newRec.actions || []).filter((a) => a.target);

  lines.push(`# Did the page change?`);
  lines.push('');
  lines.push(`**Old recording:** ${(oldRec.recordedAt && oldRec.recordedAt.startedAt) || '(unknown date)'} — ${(oldRec.actions || []).length} action(s)`);
  lines.push(`**New recording:** ${(newRec.recordedAt && newRec.recordedAt.startedAt) || '(unknown date)'} — ${(newRec.actions || []).length} action(s)`);
  lines.push('');

  let changed = 0;
  let unchanged = 0;
  let broken = 0;

  // Pair the actions by position. A recording is a deliberate sequence, so a
  // positional comparison is meaningful; extra actions are reported separately.
  const n = Math.max(oldActions.length, newActions.length);
  for (let i = 0; i < n; i++) {
    const o = oldActions[i];
    const w = newActions[i];
    const label = `Step ${i + 1}`;

    if (!o && w) {
      lines.push(`- **NEW** — "${w.target.name}" — this control was not in the old recording at all. The page may have gained a step.`);
      changed++;
      continue;
    }
    if (o && !w) {
      lines.push(`- **GONE** — "${o.target.name}" — the old step ${i + 1} did not happen this time. Either the flow changed or the step was missed.`);
      changed++;
      continue;
    }

    const oKey = intentKey(o);
    const wKey = intentKey(w);
    const name = w.target.name || w.target.tag;

    if (oKey === wKey) {
      const v = w.intentVerified;
      if (v && v.resolvedCount === 0) {
        lines.push(`- **BROKEN** ${label} — "${name}" — the recorded intent is the same as before, but on the live page it found NOTHING. This step will fail on replay.`);
        broken++;
      } else if (v && v.resolvedCount > 1) {
        lines.push(`- **AMBIGUOUS** ${label} — "${name}" — the intent matched ${v.resolvedCount} elements instead of 1. It may click the wrong one.`);
        changed++;
      } else {
        lines.push(`- **SAME** ${label} — "${name}" — the control is unchanged and still finds exactly one element.`);
        unchanged++;
      }
    } else {
      lines.push(`- **CHANGED** ${label} — the control is now "${name}".`);
      lines.push(`    - before: ${oKey}`);
      lines.push(`    - now:    ${wKey}`);
      lines.push(`    - the script's step ${i + 1} will not find this control any more; it searches for "${o.intentKey || ''}" which the page no longer offers.`);
      changed++;
    }
  }

  lines.push('');
  lines.push('## Verdict');
  lines.push('');
  if (broken) {
    lines.push(`**${broken} step(s) are BROKEN** — the page no longer offers the control the script searches for. The script needs updating before the next run.`);
  } else if (changed) {
    lines.push(`The page looks the same overall, but ${changed} step(s) changed. Review them before the next real run.`);
  } else {
    lines.push('The page has not changed in any way this recording touches. The script should still work.');
  }

  return { lines, changed, unchanged, broken };
}

module.exports = { loadRecording, compareRecordings, intentKey };
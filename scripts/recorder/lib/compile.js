/**
 * COMFY DASHBOARD RECORDER — recording -> draft script compiler
 */

'use strict';

const WAIT_SETTLE_MS = 4000;
const WAIT_HEADROOM = 1.5;
const MIN_WAIT_MS = 1000;
const MAX_WAIT_MS = 180000;

const SEND_LABELS = ['send', 'run', 'submit prompt', 'generate'];

function isSendIntent(intent, action) {
  if (!action || !action.manualSendGate) return false;
  const name = String((intent && intent.nameContains) || '').toLowerCase().trim();
  const full = String((action && action.target && action.target.name) || '').toLowerCase().trim();
  if (/^send\b/.test(name) || /^run\b/.test(name)) return true;
  return SEND_LABELS.some((s) => name === s || full === s);
}

const LOCATOR_KEYS = ['role', 'nameContains', 'nameEquals', 'nameAny', 'within', 'match'];

function cleanLocator(intent) {
  const out = {};
  if (!intent) return out;
  for (const k of LOCATOR_KEYS) {
    if (intent[k] !== undefined && intent[k] !== null && intent[k] !== '') out[k] = intent[k];
  }
  return out;
}

function diffSnapshots(before, after) {
  const b = new Set(((before && before.entries) || []).map(String));
  const a = new Set(((after && after.entries) || []).map(String));
  const appeared = [];
  const disappeared = [];
  for (const x of a) if (!b.has(x)) appeared.push(x);
  for (const x of b) if (!a.has(x)) disappeared.push(x);
  return {
    changed: !!before && !!after && before.signature !== after.signature,
    appeared: appeared.slice(0, 20),
    disappeared: disappeared.slice(0, 20),
  };
}

function parseEntry(entry) {
  const s = String(entry || '');
  const i = s.indexOf(':');
  if (i === -1) return { role: '', nameContains: s };
  return { role: s.slice(0, i).trim(), nameContains: s.slice(i + 1).trim() };
}

function intentFromEntry(entry) {
  const p = parseEntry(entry);
  const loc = {};
  if (p.role && p.role !== 'generic') loc.role = p.role;
  if (p.nameContains) {
    const words = p.nameContains.split(/\s+/);
    loc.nameContains = words.slice(0, Math.min(3, words.length)).join(' ');
  }
  return loc;
}

function inferAssertion(action) {
  const d = diffSnapshots(action.pageBefore, action.pageAfter);
  action.pageDiff = d;

  if (!action.target) return null;

  if (action.kind === 'type' && action.typed) {
    if (action.typed.length > 200) {
      return {
        kind: 'valueLengthAtLeast',
        count: 50,
        locator: intentFromEntry(roleAndName(action)),
        timeoutMs: 8000,
        inferredFrom: 'the field received the pasted content (recorded as a fingerprint, never stored)',
      };
    }
    return {
      kind: 'valueContains',
      value: String(action.typed.text || '').slice(0, 60),
      locator: intentFromEntry(roleAndName(action)),
      timeoutMs: 8000,
      inferredFrom: 'the field now holds the text that was typed into it',
    };
  }

  if (action.kind === 'click' && d.appeared.length) {
    const best = d.appeared[0];
    return {
      kind: 'visible',
      locator: intentFromEntry(best),
      timeoutMs: 10000,
      inferredFrom: `after the click the page showed "${best}", which it had not shown before`,
    };
  }

  if (action.kind === 'click' && d.disappeared.length && !d.appeared.length) {
    return {
      kind: 'gone',
      locator: intentFromEntry(d.disappeared[0]),
      timeoutMs: 10000,
      inferredFrom: `after the click "${d.disappeared[0]}" was no longer on the page`,
    };
  }

  return null;
}

function roleAndName(action) {
  const t = action.target || {};
  return `${t.role || 'generic'}:${t.name || t.tag || ''}`;
}

function compileRecording({ recording, session, log }) {
  const all = (recording && recording.actions) || [];
  const actions = all.filter((a) => a.phase === 'record');
  const setupActions = all.filter((a) => a.phase !== 'record');
  const steps = [];
  const barriers = [];
  const gaps = [];
  const warnings = [];

  let id = 0;
  const nextId = () => `s${++id}`;

  for (const action of actions) {
    if (action.target && action.target.intent && isSendIntent(action.target.intent, action)) {
      barriers.push({
        afterStep: steps.length,
        action: action.globalN != null ? action.globalN : action.n,
        tabId: action.tabId,
        element: action.target.name,
        why: 'This control sends the prompt. On a tab where manualSendGate is true, it was recorded as a barrier and NOT turned into a script step.',
      });
      continue;
    }

    if (action.kind === 'type' && action.target) {
      const loc = cleanLocator(action.target.intent);
      const typed = action.typed || {};
      const isLong = typed.length > 200;
      const slotParam = action.clipboardParam || null;
      const slot = slotParam ? `{{${slotParam}}}` : 'notes';
      const step = {
        id: nextId(),
        groupKey: action.groupKey || null,
        intent: action.behaviorLabel || `type into ${action.target.name || 'the field'}`,
        locator: loc,
        action: isLong ? 'pasteClipboard' : 'type',
        args: isLong ? { slot } : { text: typed.text || '' },
        optional: false,
        recorded: {
          at: action.at,
          behaviorId: action.behaviorId,
          elementName: action.target.name,
          elementOuterHTML: action.target.outerHTML,
          observedDelayMs: action.delaySincePreviousMs,
        },
      };
      const typedAssertion = inferAssertion(action);
      if (typedAssertion) {
        step.assert = typedAssertion;
      } else {
        gaps.push({
          stepId: step.id,
          intent: step.intent,
          element: action.target.name,
          why: 'The recording tool could not tell which field received the text, so it cannot write the check that proves it landed.',
          outerHTML: action.target.outerHTML,
        });
      }
      steps.push(step);
      continue;
    }

    if (action.kind === 'scroll') {
      warnings.push(`Action ${action.n} was a scroll of ${action.scroll && action.scroll.dy}. The page moved; the script does not need to scroll the same way unless the control depends on it.`);
      continue;
    }

    if (action.kind === 'click' && action.target) {
      const loc = cleanLocator(action.target.intent);
      const assertion = inferAssertion(action);
      const step = {
        id: nextId(),
        groupKey: action.groupKey || null,
        intent: action.behaviorLabel || `click ${action.target.name || action.target.tag}`,
        locator: loc,
        action: 'click',
        args: {},
        optional: false,
        recorded: {
          at: action.at,
          behaviorId: action.behaviorId,
          behaviorText: action.behaviorText || '',
          isWait: !!action.isWait,
          elementName: action.target.name,
          elementOuterHTML: action.target.outerHTML,
          elementAncestors: (action.target.ancestors || []).map((a) => a.outerHTML),
          observedDelayMs: action.delaySincePreviousMs,
        },
      };
      if (assertion) {
        step.assert = assertion;
      } else {
        step.assert = null;
        gaps.push({
          stepId: step.id,
          intent: step.intent,
          element: action.target.name,
          why: 'Nothing on the page visibly changed after this click, so the recording tool cannot prove the click worked.',
          screenshot: action.evidence && action.evidence.screenshot,
          outerHTML: action.target.outerHTML,
        });
      }
      if (action.intentVerified && action.intentVerified.resolvedCount > 1) {
        warnings.push(`Action ${action.n} ("${action.target.name}") — ${action.intentVerified.note}`);
      }
      if (action.intentVerified && action.intentVerified.resolvedCount === 0) {
        warnings.push(`Action ${action.n} ("${action.target.name}") — the recorded intent ${action.intentVerified.note}.`);
      }
      steps.push(step);
      continue;
    }

    if (action.kind === 'pressKey') {
      const step = {
        id: nextId(),
        groupKey: action.groupKey || null,
        intent: action.behaviorLabel || `press ${action.key && action.key.key}`,
        action: 'pressKey',
        args: { key: (action.key && action.key.key) || 'Enter' },
        optional: false,
        assert: null,
        recorded: { at: action.at, behaviorId: action.behaviorId },
      };
      gaps.push({
        stepId: step.id,
        intent: step.intent,
        why: 'A key press has no element to check. Someone must decide what proves it worked.',
      });
      steps.push(step);
    }
  }

  const withWaits = [];
  for (let i = 0; i < steps.length; i++) {
    withWaits.push(steps[i]);
    const isLast = i === steps.length - 1;
    if (isLast) continue;
    const nextRec = steps[i + 1].recorded || {};
    const delay = Number(nextRec.observedDelayMs) || 0;
    const plannedWait = !!nextRec.isWait;
    const genuineSettle = delay >= WAIT_SETTLE_MS;
    if (!plannedWait && !genuineSettle) continue;

    const ms = Math.min(MAX_WAIT_MS, Math.max(MIN_WAIT_MS, Math.round(delay * WAIT_HEADROOM)));
    const step = {
      id: nextId(),
      groupKey: steps[i].groupKey || null,
      intent: plannedWait
        ? `wait: ${shortOf(nextRec.behaviorText || steps[i].intent)}`
        : `page settle after "${steps[i].intent}" (the user paused ${Math.round(delay / 100) / 10}s)`,
      action: 'waitFor',
      args: { timeoutMs: ms },
      optional: false,
      derivedFromTiming: { observedPauseMs: delay, appliedHeadroom: WAIT_HEADROOM, timeoutMs: ms },
    };
    if (plannedWait) {
      step.assert = { kind: 'textAbsent', value: '{{progressIndicator}}', timeoutMs: ms };
      warnings.push(`The planned wait "${step.intent}" became a ${Math.round(ms / 100) / 10}s wait.`);
    } else {
      warnings.push(`A ${Math.round(delay / 100) / 10}s pause after "${steps[i].intent}" became a bare ${Math.round(ms / 100) / 10}s wait.`);
    }
    withWaits.push(step);
  }

  const groups = groupSteps(withWaits, session);
  const draft = {
    key: (session && session.scriptKey) || (session && session.key) || 'recorded-session',
    version: 0,
    createdAt: new Date().toISOString(),
    author: 'user-recording',
    status: 'DRAFT-NOT-PROMOTED',
    sessionKey: session && session.key,
    sessionLabel: session && session.label,
    tabs: (session && session.tabs || []).map((t) => ({ id: t.id, label: t.label, url: t.url })),
    steps: withWaits,
    groups: groups.map((g) => ({ scriptKey: g.key, label: g.label, stepIds: g.steps.map((s) => s.id) })),
  };

  log(`Compiled ${actions.length} RECORD-phase action(s) into ${withWaits.length} step(s): `
    + `${gaps.length} step(s) need a post-condition written by hand, `
    + `${barriers.length} manual-Send barrier(s) kept out of the script, `
    + `${warnings.length} note(s). Setup actions kept as context: ${setupActions.length}.`);

  return { draft, groups, barriers, gaps, warnings, setupActions };
}

function shortOf(text) {
  return String(text || '').split(/[.:;]/)[0].trim().slice(0, 60);
}

function groupSteps(steps, session) {
  const byKey = new Map();
  for (const step of steps) {
    const key = step.groupKey || (session && session.scriptKey) || (session && session.key) || 'recorded-session';
    if (!byKey.has(key)) byKey.set(key, { key, label: key, steps: [] });
    byKey.get(key).steps.push(step);
  }
  const out = [];
  for (const g of byKey.values()) {
    out.push({
      key: g.key,
      label: g.label,
      steps: g.steps.map((s) => {
        const copy = Object.assign({}, s);
        delete copy.groupKey;
        return copy;
      }),
    });
  }
  return out;
}

module.exports = {
  compileRecording,
  groupSteps,
  diffSnapshots,
  inferAssertion,
  isSendIntent,
  shortOf,
  WAIT_SETTLE_MS,
};

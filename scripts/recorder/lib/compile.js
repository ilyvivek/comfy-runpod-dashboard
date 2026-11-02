/**
 * MST WEBPAGE INTERACTION RECORDING TOOL — recording → draft script compiler (2026-10-03)
 *
 * === Why this exists ===
 * A recording is evidence. A script is executable. This module converts one to
 * the other, and it is deliberately CONSERVATIVE: anything it cannot prove gets
 * flagged rather than guessed.
 *
 * THE RULE THAT MATTERS MOST: every step needs a post-condition. The "Code and
 * Chat" incident (2026-10-02) clicked a wrong control and nothing errored — it
 * silently navigated away. A script that does that is worse than no script. So
 * when the page-before/page-after diff yields no detectable change, the step is
 * marked NEEDS-ASSERTION and the whole draft is NOT written to the script store.
 * Roo (a human-equivalent reviewer) fills the gap instead.
 *
 * TIMING BECOMES WAITS. The user's real pause between actions is the honest
 * settle time; a gap over 800ms becomes a waitFor step with that duration (plus
 * headroom, because one recording is one sample).
 *
 * THE MANUAL-SEND GATE STAYS APP-OWNED (contract #87). A recorded click on an
 * AI Studio Send/Run control becomes a BARRIER MARKER, never a step, so it can
 * never end up inside a stored script.
 *
 * This module has ZERO knowledge of which page it is. It is pure data in, data out.
 */

'use strict';

// A gap larger than this between two actions is a genuine page settle (not just
// the human pausing between clicks) and becomes a waitFor step.
const WAIT_SETTLE_MS = 4000;
// Headroom on every inferred wait: one recording is one sample.
const WAIT_HEADROOM = 1.5;
const MIN_WAIT_MS = 1000;
const MAX_WAIT_MS = 180000;

// Labels that mean "this control sends the prompt" — the app-owned gate.
const SEND_LABELS = ['send', 'run', 'submit prompt', 'generate', 'ask notebooklm'];

// THE SCOPE IS DECLARED PER TAB, NOT GLOBAL. This guard is derived from a real
// incident - the app must never press Send in AI Studio (contract #87) - but it
// is NOT a universal rule: GNB's Send button is exactly what /create_lecture
// needs, and forbidding it would break the GNB flows. The first version of this
// guard matched /^send\b/ unconditionally and silently blocked every GNB
// script; the self-test caught it. Now the session file decides, per tab, via
// `manualSendGate: true`. Lesson: when a guard comes from an incident, check
// whether the incident's scope is the whole feature or only ONE SURFACE before
// making it global.
function isSendIntent(intent, action) {
  if (!action || !action.manualSendGate) return false;
  const name = String((intent && intent.nameContains) || '').toLowerCase().trim();
  const full = String((action && action.target && action.target.name) || '').toLowerCase().trim();
  if (/^send\b/.test(name) || /^run\b/.test(name)) return true;
  return SEND_LABELS.some((s) => name === s || full === s);
}

// Only these keys may appear in a stored locator. Anything else the page shim
// attached (a CSS selector, a debug field) is DROPPED, because a selector in a
// script dies at the next redesign - the exact problem this tool exists to avoid.
const LOCATOR_KEYS = ['role', 'nameContains', 'nameEquals', 'nameAny', 'within', 'match'];

function cleanLocator(intent) {
  const out = {};
  if (!intent) return out;
  for (const k of LOCATOR_KEYS) {
    if (intent[k] !== undefined && intent[k] !== null && intent[k] !== '') out[k] = intent[k];
  }
  return out;
}

/** Compare the before/after page snapshots. */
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

// "button: Insert" -> { role: 'button', nameContains: 'Insert' }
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

/**
 * Work out the post-condition for one action from what changed on the page.
 * Returns null when nothing detectable changed — that step needs a human.
 */
function inferAssertion(action) {
  const d = diffSnapshots(action.pageBefore, action.pageAfter);
  action.pageDiff = d;

  if (!action.target) return null;

  // A text field that now holds what was typed.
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

  // A click: prefer "something appeared" (the menu opened, the panel showed).
  if (action.kind === 'click' && d.appeared.length) {
    const best = d.appeared[0];
    return {
      kind: 'visible',
      locator: intentFromEntry(best),
      timeoutMs: 10000,
      inferredFrom: `after the click the page showed "${best}", which it had not shown before`,
    };
  }

  // Nothing appeared: maybe the thing that was there is gone (a dialog closed).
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

/**
 * Compile a recording into a draft script.
 *
 * Returns { draft, barriers, gaps, warnings } — the caller decides whether the
 * draft is safe enough to write to the script store (it is NOT when gaps exist).
 */
function compileRecording({ recording, session, log }) {
  // Only the RECORD phase compiles into a script. Everything the user did in
  // SETUP is kept in the report as CONTEXT (it is how the environment was
  // reached) but never becomes a step — that is what makes "record a download
  // when there is nothing to download" possible: do the setup, press Record,
  // then do the download.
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
    // --- the manual-Send barrier (contract #87) ---
    // `manualSendGate` is stamped onto every action by session.js from the tab's
    // declaration, so the gate follows the TAB, not the site name.
    if (action.target && action.target.intent && isSendIntent(action.target.intent, action)) {
      barriers.push({
        afterStep: steps.length,
        action: action.globalN != null ? action.globalN : action.n,
        tabId: action.tabId,
        element: action.target.name,
        why: 'This control sends the prompt. On a tab where the app is not allowed to press Send on your behalf, it was recorded as a barrier and NOT turned into a script step.',
      });
      continue;
    }

    // --- typing ---
    if (action.kind === 'type' && action.target) {
      const loc = cleanLocator(action.target.intent);
      const typed = action.typed || {};
      const isLong = typed.length > 200;
      // WHICH SLOT? A long paste must come out as a {{placeholder}} the app
      // fills at run time, NOT a hardcoded slot name. The app pre-loads the
      // notes into the slot it named itself and passes that name in as a
      // parameter (agent-flows.js: setClipboard with no slot -> "default",
      // passed on as `notesSlot`). A hardcoded "notes" pastes from an EMPTY
      // slot on replay: the script looks correct and does nothing. The session
      // file declares the parameter name on the step (`clipboardParam`).
      const slotParam = action.clipboardParam || null;
      const slot = slotParam ? `{{${slotParam}}}` : 'notes';
      const step = {
        id: nextId(),
        // Which stored script this step belongs to, so a multi-tab session
        // produces one runnable script per app flow instead of one blob.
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
      // A typed step DOES have a provable post-condition: the field now holds
      // what was typed. This is the proven post-typing defence the app already
      // uses against a stale pre-filled input.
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

    // --- scrolling ---
    if (action.kind === 'scroll') {
      warnings.push(`Action ${action.n} was a scroll of ${action.scroll && action.scroll.dy}. The page moved; the script does not need to scroll the same way unless the control depends on it.`);
      continue;
    }

    // --- a click ---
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
        // No provable post-condition. Mark the step and record the gap.
        step.assert = null;
        gaps.push({
          stepId: step.id,
          intent: step.intent,
          element: action.target.name,
          why: 'Nothing on the page visibly changed after this click, so the recording tool cannot prove the click worked. A human (or Roo) must write the check that proves it.',
          screenshot: action.evidence && action.evidence.screenshot,
          outerHTML: action.target.outerHTML,
        });
      }
      // An ambiguous intent is a warning, not a blocker.
      if (action.intentVerified && action.intentVerified.resolvedCount > 1) {
        warnings.push(`Action ${action.n} ("${action.target.name}") — ${action.intentVerified.note}`);
      }
      if (action.intentVerified && action.intentVerified.resolvedCount === 0) {
        warnings.push(`Action ${action.n} ("${action.target.name}") — the recorded intent ${action.intentVerified.note}. This is usually fine (the element may have been a one-off), but it will fail on replay if it was meant to be repeatable.`);
      }
      steps.push(step);
      continue;
    }

    // --- anything else (pressKey etc.) ---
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

  // --- turns REAL waits into explicit wait steps ---
  //
  // A pause between two clicks is NOT a wait - it is usually just the human
  // reading the screen. The 2026-10-03 capture turned EVERY pause over 800ms
  // into a wait step (18 of them, each with an unfillable placeholder), which
  // blocked the whole draft at the store gate. A wait is only emitted when the
  // PLAN says this step is a wait (the session marks it `isWait`), or when the
  // pause is long enough to be a genuine page settle (> WAIT_SETTLE_MS).
  const withWaits = [];
  for (let i = 0; i < steps.length; i++) {
    withWaits.push(steps[i]);
    const isLast = i === steps.length - 1;
    if (isLast) continue;
    // The pause BETWEEN step i and step i+1 is recorded on step i+1 (its
    // delaySincePreviousMs), not on step i - reading it off the wrong step is a
    // classic off-by-one that silently loses every wait (caught by selftest).
    const nextRec = steps[i + 1].recorded || {};
    const delay = Number(nextRec.observedDelayMs) || 0;
    const plannedWait = !!nextRec.isWait;
    const genuineSettle = delay >= WAIT_SETTLE_MS;
    if (!plannedWait && !genuineSettle) continue;

    const ms = Math.min(MAX_WAIT_MS, Math.max(MIN_WAIT_MS, Math.round(delay * WAIT_HEADROOM)));
    // A PLANNED wait knows what it is waiting FOR (the session said so); a
    // timing-derived settle does not, so it stays a bare wait with no invented
    // post-condition rather than a placeholder that fails the store gate.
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
      // The plan states the outcome, so the check can be the real one.
      step.assert = { kind: 'textAbsent', value: '{{progressIndicator}}', timeoutMs: ms };
      warnings.push(`The planned wait "${step.intent}" became a ${Math.round(ms / 100) / 10}s wait. Replace the placeholder check with whatever actually shows it is done.`);
    } else {
      // No invented assertion: the runner already tolerates a bare waitFor, and
      // the NEXT step's own post-condition proves the flow continued.
      warnings.push(`A ${Math.round(delay / 100) / 10}s pause after "${steps[i].intent}" became a bare ${Math.round(ms / 100) / 10}s wait. It carries no check of its own - the following step's check is what proves it.`);
    }
    withWaits.push(step);
  }

  // Group the steps by the script each one belongs to, so a multi-tab session
  // produces several usable scripts instead of one unrunnable blob.
  const groups = groupSteps(withWaits, session);
  const draft = {
    key: (session && session.scriptKey) || (session && session.key) || 'recorded-session',
    version: 0,                       // the store assigns the real next version
    createdAt: new Date().toISOString(),
    author: 'user-recording',
    status: 'DRAFT-NOT-PROMOTED',     // never takes over on its own
    sessionKey: session && session.key,
    sessionLabel: session && session.label,
    tabs: (session && session.tabs || []).map((t) => ({ id: t.id, label: t.label, url: t.url })),
    steps: withWaits,
    // Cross-tab sessions produce one script per declared group; a single-tab
    // session produces exactly one.
    groups: groups.map((g) => ({ scriptKey: g.key, label: g.label, stepIds: g.steps.map((s) => s.id) })),
  };

  log(`Compiled ${actions.length} RECORD-phase action(s) into ${withWaits.length} step(s): `
    + `${gaps.length} step(s) need a post-condition written by hand, `
    + `${barriers.length} manual-Send barrier(s) kept out of the script, `
    + `${warnings.length} note(s). Setup actions kept as context: ${setupActions.length}.`);

  return { draft, groups, barriers, gaps, warnings, setupActions };
}

/**
 * Split the steps by the script they belong to. A step inherits its group from
 * its checklist step's `script` field, falling back to the tab's `script`.
 */
/** A short label for a wait step's name. */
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
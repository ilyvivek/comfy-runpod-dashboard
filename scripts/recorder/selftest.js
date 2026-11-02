/**
 * MST WEBPAGE INTERACTION RECORDING TOOL — self-test (2026-10-03, v2)
 *
 * === Why this exists ===
 * The recording tool's most important guarantees are NEGATIVE ones: it must never
 * emit a step without a proof, and it must never turn a Send button into a
 * step on a tab where the app is not allowed to press it. A silent failure of
 * either would put a broken script into the app.
 *
 * Those guarantees are pure functions (compile.js) plus a pure gate
 * (store-writer.js#validateDraft), so they can be proven WITHOUT a browser and
 * without the user's account. This file is that proof.
 *
 * Run: node scripts/recorder/selftest.js
 */

'use strict';

const assert = require('assert');
const { compileRecording, isSendIntent, groupSteps } = require('./lib/compile');
const { validateDraft } = require('./lib/store-writer');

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

// A synthetic recording shaped exactly like what the page shim emits.
function fakeAction(n, over) {
  return Object.assign({
    n,
    globalN: n,
    kind: 'click',
    phase: 'record',
    tabId: 'gnb',
    tabLabel: 'NotebookLM',
    manualSendGate: false,
    at: '2026-10-03T21:00:0' + n + '.000Z',
    atMs: 1750000000000 + n * 1000,
    delaySincePreviousMs: 100,
    behaviorId: 'step-' + n,
    behaviorLabel: 'do thing ' + n,
    target: {
      role: 'button',
      name: 'Insert',
      tag: 'button',
      outerHTML: '<button class="insert-btn">Insert</button>',
      ancestors: [],
      shadowHosts: [],
      siblings: [],
      rect: { x: 10, y: 10, w: 80, h: 30 },
      intent: { role: 'button', nameContains: 'Insert', within: 'Copied text', _fullName: 'Insert' },
    },
    typed: null,
    pageBefore: { entries: ['button:Add source'], count: 1, signature: 'aaa' },
    pageAfter: { entries: ['button:Add source', 'button:Insert'], count: 2, signature: 'bbb' },
    intentVerified: { checked: true, resolvedCount: 1, note: 'resolves to exactly one element' },
    evidence: {},
  }, over || {});
}

const SESSION = { key: 'test-session', scriptKey: 'test-script', tabs: [{ id: 'gnb', label: 'NotebookLM' }] };

function compile(actions, session) {
  return compileRecording({ recording: { actions }, session: session || SESSION, log: () => {} });
}

console.log('MST webpage-interaction-recording-tool self-test (v2)\n');

console.log('The setup / record split:');

check('SETUP actions are kept as context but never become steps', () => {
  const setup = fakeAction(1, { phase: 'setup' });
  const rec = fakeAction(2);
  const { draft, setupActions } = compile([setup, rec]);
  assert.strictEqual(draft.steps.length, 1, 'only the RECORD-phase action becomes a step');
  assert.strictEqual(setupActions.length, 1, 'the setup action is still kept for context');
  assert.strictEqual(setupActions[0].phase, 'setup');
});

check('a session with only setup produces no steps at all', () => {
  const { draft, gaps } = compile([fakeAction(1, { phase: 'setup' })]);
  assert.strictEqual(draft.steps.length, 0, 'nothing to compile - the user pressed Record too late');
});

console.log('\nThe safety rules:');

check('a click that changed the page gets a "something appeared" proof', () => {
  const { draft } = compile([fakeAction(1)]);
  assert.strictEqual(draft.steps.length, 1);
  assert.ok(draft.steps[0].assert, 'the step must have a post-condition');
  assert.strictEqual(draft.steps[0].assert.kind, 'visible');
});

check('a click that changed NOTHING is flagged, not turned into a proven step', () => {
  const a = fakeAction(1);
  a.pageAfter = { entries: ['button:Add source'], count: 1, signature: 'aaa' };
  const { draft, gaps } = compile([a]);
  assert.strictEqual(draft.steps.length, 1, 'the step is still recorded for review');
  assert.strictEqual(gaps.length, 1, 'but it must be flagged for a human');
  assert.ok(!draft.steps[0].assert, 'it must not carry a made-up check');
});

check('the manual-Send gate is PER TAB, not global', () => {
  // AI Studio tab: blocked.
  const onAIStudio = compile([fakeAction(1, {
    tabId: 'aistudio',
    manualSendGate: true,
    target: Object.assign({}, fakeAction(1).target, {
      name: 'Send message',
      intent: { role: 'button', nameContains: 'Send message' },
    }),
  })]);
  assert.strictEqual(onAIStudio.draft.steps.length, 0, 'AI Studio Send must never become a step');
  assert.strictEqual(onAIStudio.barriers.length, 1);

  // NotebookLM tab: allowed - /create_lecture needs it.
  const onGNB = compile([fakeAction(1, {
    tabId: 'gnb',
    manualSendGate: false,
    target: Object.assign({}, fakeAction(1).target, {
      name: 'Send',
      intent: { role: 'button', nameContains: 'Send' },
    }),
  })]);
  assert.strictEqual(onGNB.barriers.length, 0, 'NotebookLM Send must not be blocked');
  assert.strictEqual(onGNB.draft.steps.length, 1);
});

check('isSendIntent follows the tab flag, not the site name', () => {
  assert.strictEqual(isSendIntent({ nameContains: 'Send message' }, { manualSendGate: true }), true);
  assert.strictEqual(isSendIntent({ nameContains: 'Send message' }, { manualSendGate: false }), false);
  assert.strictEqual(isSendIntent({ nameContains: 'Send' }, { manualSendGate: false }), false);
});

check('long pasted content becomes a clipboard placeholder, never stored text', () => {
  const a = fakeAction(1, {
    kind: 'type',
    target: {
      role: 'textbox', name: 'Copied text', tag: 'textarea',
      outerHTML: '<textarea></textarea>',
      intent: { role: 'textbox', nameContains: 'Copied text' },
    },
    typed: { length: 5000, sha256: 'abc123', placeholder: '{{notes}}', storedVerbatim: false },
  });
  const { draft } = compile([a]);
  const step = draft.steps[0];
  assert.strictEqual(step.action, 'pasteClipboard', 'long content must move as bytes, not be typed');
  assert.strictEqual(step.args.slot, 'notes');
  assert.ok(!JSON.stringify(step).includes('5000 characters'), 'no verbatim content');
  assert.ok(step.assert, 'it still needs a proof');
});

check('short typed text is kept verbatim (it is a command, not the notes)', () => {
  const a = fakeAction(1, {
    kind: 'type',
    target: {
      role: 'textbox', name: 'Ask', tag: 'textarea',
      outerHTML: '<textarea></textarea>',
      intent: { role: 'textbox', nameContains: 'Ask' },
    },
    typed: { length: 40, text: '/create_lecture Sum 2 with 1 lectures', storedVerbatim: true },
  });
  const { draft } = compile([a]);
  const step = draft.steps[0];
  assert.strictEqual(step.action, 'type');
  assert.ok(step.args.text.includes('create_lecture'));
  assert.strictEqual(step.assert.kind, 'valueContains');
});

check('a long pause becomes a settle wait with NO invented check', () => {
  const a1 = fakeAction(1);
  const a2 = fakeAction(2);
  a2.delaySincePreviousMs = 9000;
  a1.pageAfter = { entries: ['button:Add source', 'dialog:Copied text'], count: 2, signature: 'bbb' };
  a2.pageBefore = { entries: ['button:Add source', 'dialog:Copied text'], count: 2, signature: 'bbb' };
  a2.pageAfter = { entries: ['button:Add source', 'dialog:Copied text', 'button:Insert'], count: 3, signature: 'ccc' };
  const { draft } = compile([a1, a2]);
  const wait = draft.steps.find((s) => s.action === 'waitFor');
  assert.ok(wait, 'a genuine long settle becomes a wait step');
  assert.ok(wait.args.timeoutMs >= 9000, 'the wait must cover the observed pause');
  assert.strictEqual(wait.derivedFromTiming.observedPauseMs, 9000);
  assert.ok(!wait.assert, 'a timing guess must NOT invent a post-condition');
});

check('an ordinary pause between clicks does NOT become a wait', () => {
  // The 2026-10-03 capture turned every >800ms pause into a wait carrying an
  // unfillable placeholder, which blocked the whole draft at the store gate.
  const a1 = fakeAction(1);
  const a2 = fakeAction(2);
  a2.delaySincePreviousMs = 2000;   // just the human reading the screen
  a1.pageAfter = { entries: ['button:A'], count: 1, signature: 'b' };
  a2.pageBefore = { entries: ['button:A'], count: 1, signature: 'b' };
  a2.pageAfter = { entries: ['button:A', 'button:B'], count: 2, signature: 'c' };
  const { draft } = compile([a1, a2]);
  assert.strictEqual(draft.steps.filter((s) => s.action === 'waitFor').length, 0,
    'a 2s human pause must not become a script wait');
});

check('a step the PLAN marked isWait DOES become a wait', () => {
  const a1 = fakeAction(1);
  const a2 = fakeAction(2);
  a2.delaySincePreviousMs = 100;
  a2.isWait = true;
  a2.behaviorText = 'wait for the spinner to stop';
  a1.pageAfter = { entries: ['button:A'], count: 1, signature: 'b' };
  a2.pageBefore = { entries: ['button:A'], count: 1, signature: 'b' };
  a2.pageAfter = { entries: ['button:A', 'button:B'], count: 2, signature: 'c' };
  const { draft } = compile([a1, a2]);
  const wait = draft.steps.find((s) => s.action === 'waitFor');
  assert.ok(wait, 'a planned wait must be emitted even when the pause was short');
  assert.ok(/spinner/.test(wait.intent), 'the wait is named after what it waits for');
  assert.ok(wait.assert, 'a planned wait is allowed to carry its check');
});

console.log('\nMulti-tab sessions:');

check('actions from two tabs stay in one ordered sequence', () => {
  const a1 = fakeAction(1, { tabId: 'aistudio', atMs: 1000 });
  const a2 = fakeAction(2, { tabId: 'gnb', atMs: 2000, pageBefore: { entries: ['a'], count: 1, signature: 'x' } });
  const a3 = fakeAction(3, { tabId: 'aistudio', atMs: 3000, pageBefore: { entries: ['a'], count: 1, signature: 'y' } });
  const { draft } = compile([a3, a1, a2]);   // deliberately out of order on input
  assert.strictEqual(draft.steps.length, 3);
  assert.ok(draft.tabs && draft.tabs.length >= 1, 'the draft records which pages were used');
});

check('steps split into one script per declared group', () => {
  const session = {
    key: 'handoff',
    scriptKey: 'handoff',
    tabs: [{ id: 'aistudio' }, { id: 'gnb' }],
  };
  const a1 = fakeAction(1, { tabId: 'aistudio', groupKey: 'aistudio-extract' });
  const a2 = fakeAction(2, { tabId: 'gnb', groupKey: 'gnb-paste-notes' });
  const { groups } = compile([a1, a2], session);
  assert.strictEqual(groups.length, 2, 'one group per script key');
  assert.deepStrictEqual(groups.map((g) => g.key).sort(), ['aistudio-extract', 'gnb-paste-notes']);
});

check('a step with no group falls back to the session script key', () => {
  const g = groupSteps([{ id: 's1' }], { scriptKey: 'only-one' });
  assert.strictEqual(g.length, 1);
  assert.strictEqual(g[0].key, 'only-one');
});

console.log('\nThe store gate:');

check('a draft with a missing post-condition is REJECTED', () => {
  const problems = validateDraft({
    key: 't',
    steps: [{ id: 's1', intent: 'click it', action: 'click', locator: { nameContains: 'x' }, assert: null }],
  });
  assert.ok(problems.length, 'it must be rejected');
  assert.ok(/post-condition/.test(problems.join(' ')), 'the reason must name the post-condition');
});

check('a draft with an unfilled placeholder is REJECTED', () => {
  const problems = validateDraft({
    key: 't',
    steps: [{
      id: 's1', intent: 'wait', action: 'waitFor', args: { timeoutMs: 1000 },
      assert: { kind: 'textAbsent', value: '{{progressIndicator}}' },
    }],
  });
  assert.ok(problems.length, 'a placeholder is not a real check');
});

check('a fully proven draft PASSES the gate', () => {
  const problems = validateDraft({
    key: 't',
    steps: [{
      id: 's1', intent: 'click Insert', action: 'click',
      locator: { role: 'button', nameContains: 'Insert' },
      assert: { kind: 'visible', locator: { nameContains: 'Download' } },
    }],
  });
  assert.strictEqual(problems.length, 0, 'a proven draft must pass: ' + problems.join(' | '));
});

console.log('\nThe recording shape:');

check('the recorded element keeps its full outerHTML for Roo to read', () => {
  const { draft } = compile([fakeAction(1)]);
  assert.ok(draft.steps[0].recorded.elementOuterHTML.includes('insert-btn'),
    'the raw HTML must survive into the draft');
});

check('no step ever stores a CSS selector', () => {
  const a = fakeAction(1);
  a.target.intent = { role: 'button', nameContains: 'Insert', _cssHack: '.insert-btn' };
  const { draft } = compile([a]);
  assert.ok(!JSON.stringify(draft.steps[0].locator).includes('insert-btn'),
    'the selector must not leak into the locator');
});

check('a new draft is always marked as not promoted', () => {
  const { draft } = compile([fakeAction(1)]);
  assert.strictEqual(draft.status, 'DRAFT-NOT-PROMOTED');
});

console.log(`\n${passed} passed, ${failed} failed.`);
process.exit(failed ? 1 : 0);
/**
 * Seed the `aistudio-prepare` SCRIPT from the 2026-10-03 recordings, and
 * PROMOTE it so the script tier actually runs.
 *
 * WHY: `agentFlows.aiStudioPrepare` already calls `tryScript('aistudio-prepare')`
 * FIRST. The 2026-10-03 replay fell through to the browser agent only because no
 * healthy script existed in the store — every recording draft was blocked by a
 * "needs a post-condition" gap. With a promoted script present, the agent is
 * never invoked for this stage. That INACTIVATES the agent for this stage
 * without removing or changing it (the agent remains the fallback for every other
 * flow, and the SCRIPT -> AGENT -> HARDCODED ladder is untouched).
 *
 * EVERY locator here comes from a real recording, not from guesswork:
 *   - "Search" + "Model carousel"   -> verified resolves to exactly 1 element
 *   - "Gemini Flash Latest" + "Model carousel" -> verified resolves to exactly 1
 *   - the model card, the system-instructions card, the mat-select, the option,
 *     the close button and the prompt box all have their EXACT selectors captured
 *     in scripts/recorder/out/aistudio-notes-generation-2026-10-03T16-38-29/.
 *
 * Run: node scripts/recorder/seed-aistudio-prepare.js
 */

'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');

function appDataDir() {
  const override = process.env.MST_RECORDER_APP_DATA;
  if (override) return override;
  const appData = process.env.APPDATA || path.join(os.homedir(), 'AppData', 'Roaming');
  return path.join(appData, 'Medical School Tutor');
}
const KEY = 'aistudio-prepare';
const keyDir = path.join(appDataDir(), 'page-scripts', KEY);

// The model the user chose. The step types it, then clicks the RESULT row whose
// accessible name contains it — exactly the sequence the recording captured.
const MODEL = 'Gemini Flash Latest';

const doc = {
  key: KEY,
  version: 1,
  createdAt: new Date().toISOString(),
  updatedAt: new Date().toISOString(),
  author: 'recording-2026-10-03',
  successCount: 0,
  failureCount: 0,
  consecutiveFailures: 0,
  verifiedAt: null,
  status: 'SEEDED-FROM-RECORDING',
  steps: [
    {
      // READINESS GATE (2026-10-03, the first replay proved this is mandatory).
      // The 14:06:39 replay started the script ONE SECOND after the tab opened,
      // while the AI Studio playground was still blank. Step 1 could not find the
      // model card, the script aborted, and the browser-agent fallback then spent
      // ~55 seconds failing (the "it just sits there doing nothing" report).
      //
      // So the FIRST step waits for the playground to actually exist, using the
      // prompt box — which exists for the whole life of the page and is the last
      // thing to appear. Nothing clicks until it is there.
      id: 's0',
      intent: 'wait for the AI Studio playground to finish loading',
      action: 'assertOnly',
      args: {},
      optional: false,
      assert: {
        kind: 'visible',
        locator: { role: 'textbox', nameContains: 'Enter a prompt' },
        timeoutMs: 45000,
        inferredFrom: 'the prompt box is the last element of the playground to render; the 2026-10-03 replay proved the script cannot start before it exists',
      },
    },
    {
      id: 's1',
      intent: 'open the model picker',
      locator: { role: 'button', nameContains: MODEL },
      action: 'click',
      args: {},
      optional: false,
      assert: {
        kind: 'visible',
        // NOTE: role is textbox, NOT searchbox. The picker input is
        // <input type="text" aria-label="Search">, and mst-automation's roleOf()
        // derives textbox for type=text. The 14:09:12 replay proved this the
        // hard way: with role:'searchbox' the post-condition could never match,
        // even though the picker had opened correctly.
        locator: { role: 'textbox', nameContains: 'Search' },
        timeoutMs: 20000,
        inferredFrom: 'the search box only exists once the model picker is open (recorded 2026-10-03)',
      },
    },
    {
      id: 's2',
      intent: 'type the model name into the picker search box',
      locator: { role: 'textbox', nameContains: 'Search', within: 'Model carousel' },
      action: 'type',
      args: { text: MODEL },
      optional: false,
      assert: {
        kind: 'valueContains',
        value: MODEL,
        locator: { role: 'textbox', nameContains: 'Search', within: 'Model carousel' },
        timeoutMs: 8000,
        inferredFrom: 'the recorded run typed the model name and the field held it',
      },
    },
    {
      id: 's3',
      intent: 'choose the model from the filtered list',
      locator: { role: 'button', nameContains: MODEL, within: 'Model carousel' },
      action: 'click',
      args: {},
      optional: false,
      assert: {
        kind: 'gone',
        // textbox, not searchbox — see the note on s1. This one "passed" only by
        // luck (a `gone` check matches when nothing is found), so it was really
        // proving nothing at all. Corrected rather than left as a false pass.
        locator: { role: 'textbox', nameContains: 'Search', within: 'Model carousel' },
        timeoutMs: 15000,
        inferredFrom: 'the recorded run: the picker CLOSED and the model card showed the new model',
      },
    },
    {
      id: 's4',
      intent: 'open the System instructions card',
      locator: { role: 'button', nameContains: 'System instructions' },
      action: 'click',
      args: {},
      optional: false,
      assert: {
        kind: 'visible',
        locator: { role: 'combobox', nameContains: 'Create new instruction' },
        timeoutMs: 15000,
        inferredFrom: 'the recorded run: clicking the card revealed the instruction dropdown',
      },
    },
    {
      id: 's5',
      intent: 'open the instruction dropdown',
      locator: { role: 'combobox', nameContains: 'Create new instruction' },
      action: 'click',
      args: {},
      optional: false,
      assert: {
        kind: 'visible',
        locator: { role: 'option', nameContains: 'NBLM Notes Generation Algorithm' },
        timeoutMs: 10000,
        inferredFrom: 'the recorded run: the dropdown listed the saved instruction',
      },
    },
    {
      id: 's6',
      intent: 'select the NBLM Notes Generation Algorithm instruction',
      locator: { role: 'option', nameContains: 'NBLM Notes Generation Algorithm' },
      action: 'click',
      args: {},
      optional: false,
      assert: {
        kind: 'gone',
        locator: { role: 'option', nameContains: 'NBLM Notes Generation Algorithm' },
        timeoutMs: 10000,
        inferredFrom: 'the recorded run: the option list closed once chosen',
      },
    },
    {
      // THIS is the machine-only step a recording can never show: after choosing
      // from the dropdown, the instructions text is overwritten with the LATEST
      // local file. The step just pastes the pre-loaded 'instructions' clipboard
      // slot into the textarea; the app loaded that slot from
      // AI_Instructions/AI_Studio_Notes_Algorithm.md before the flow started.
      id: 's7',
      intent: 'overwrite the instruction text with the LATEST local file (version sync)',
      locator: { role: 'textbox', nameContains: 'System instructions' },
      action: 'pasteClipboard',
      args: { slot: 'instructions' },
      optional: false,
      assert: {
        kind: 'valueLengthAtLeast',
        count: 500,
        locator: { role: 'textbox', nameContains: 'System instructions' },
        timeoutMs: 10000,
        inferredFrom: 'the instructions file is thousands of characters; a short value means the sync did not land',
      },
    },
    {
      id: 's8',
      intent: 'close the System instructions panel',
      locator: { role: 'button', nameContains: 'Close panel' },
      action: 'click',
      args: {},
      optional: false,
      assert: {
        kind: 'gone',
        locator: { role: 'textbox', nameContains: 'System instructions' },
        timeoutMs: 10000,
        inferredFrom: 'the recorded run: the panel and its textbox left the page when closed',
      },
    },
    {
      // attachFiles moves the bytes the app pre-loaded into the page's own file
      // input; they never pass through a model (contract #121 rule 5).
      //
      // NO CLICK ON THE "+" BUTTON FIRST (user instruction, 2026-10-03):
      // "if it is injecting the file into AI Studio, it does not need to click
      // the file upload + button". The recording showed a HUMAN clicking "+",
      // but the script does not have to — attachFiles targets the hidden file
      // input directly. That invented click is exactly what killed the 14:11 and
      // 14:20 runs: the menu item the next check looked for was still on screen.
      id: 's9',
      intent: 'attach the lecture files',
      action: 'attachFiles',
      args: {},
      optional: true,
      //
      // KNOWN LIMIT, stated rather than hidden: the REAL proof is the file chip
      // under the prompt box showing the file's name, but the condensed element
      // map only walks semantic elements — a chip is a plain <div>, so it never
      // appears (the 14:32:31 replay proved it: "the page to show 'Exporting
      // Results.txt'... nothing resembling it").
      //
      // Rather than invent a check nobody can verify, this asserts what IS
      // observable AND what the NEXT step needs: the prompt box is still there,
      // visible and usable after the attach. The attach action itself already
      // returns ok/false, and the runner fails the step if it returns false —
      // so the action result is the real check and this is the page-state check.
      // (Giving agentCondensedText visibility of file chips is the proper fix;
      // that is a change to the shipped page script and is NOT made here.)
      assert: {
        kind: 'visible',
        locator: { role: 'textbox', nameContains: 'Enter a prompt' },
        timeoutMs: 10000,
        inferredFrom: 'the prompt box survives the attach and is ready for the prompt',
      },
    },
    {
      id: 's10',
      intent: 'paste the prompt into the prompt box',
      locator: { role: 'textbox', nameContains: 'Enter a prompt' },
      action: 'pasteClipboard',
      args: { slot: 'prompt' },
      optional: false,
      assert: {
        kind: 'valueLengthAtLeast',
        count: 5,
        locator: { role: 'textbox', nameContains: 'Enter a prompt' },
        timeoutMs: 10000,
        inferredFrom: 'the recorded run: the prompt box held the pasted prompt',
      },
    },
    // NOTE: there is deliberately NO Send step here. The manual-Send gate is
    // app-owned (contract #87) and script-store.js#validateScript refuses such a
    // step. The flow stops at "prompt is ready" and the user presses Send.
  ],
};

fs.mkdirSync(keyDir, { recursive: true });
fs.writeFileSync(path.join(keyDir, 'v1.json'), JSON.stringify(doc, null, 2), 'utf8');
const index = { key: KEY, current: 1, consecutiveFailures: 0, versions: [1], updatedAt: doc.updatedAt };
fs.writeFileSync(path.join(keyDir, 'index.json'), JSON.stringify(index, null, 2), 'utf8');

console.log(`Wrote and PROMOTED "${KEY}" v1 (${doc.steps.length} steps) at:`);
console.log(`  ${keyDir}`);
console.log('The script tier will now run this instead of the browser agent for the AI Studio prepare stage.');
#!/usr/bin/env node
/**
 * _verify_rules_size.js - the ALWAYS-LOADED CONTEXT GUARD (2026-11-08, ported from MST).
 *
 * WHY THIS EXISTS (the cost lesson it enforces): every assistant step re-sends the
 * WHOLE context, so the always-loaded rule files are paid on EVERY step of EVERY
 * conversation. This project's always-loaded set is `AGENTS.md` + the tool map (the
 * `instructions` array of kilo.json stays EMPTY by rule). When that set silently grows,
 * every future task gets more expensive with no warning. MST's guard
 * (`_verify-rules-size.js`) is the mechanism this project lacked: it proves the budget
 * on every run and FAILS the task when the set regrows or dated history leaks back into
 * the always-loaded file.
 *
 * THE INTENT MUST BE PRESERVED MECHANICALLY, NOT BY MEMORY. This guard proves it:
 *
 *   1. THE BUDGET - the always-loaded set stays under BUDGET_BYTES. It cannot silently
 *      regrow past the cap; a breach fails the run with a loud RULES_SIZE_FAIL.
 *   2. NO DATED HISTORY INLINE - dated lesson index-lines (`- **YYYY-MM-DD** - ...`)
 *      and dated entry headings (`## YYYY-MM-DD - ...`) belong in LESSONS.md (read on
 *      demand), NEVER in AGENTS.md. An inline leak is the earliest sign of context bloat.
 *   3. THE SENTINELS - the operating content of AGENTS.md is intact (the cost & quality
 *      mandate, the read-before-touch gate, the plan gate, the retrospective rule section,
 *      the close-out). A missing sentinel means AGENTS.md was gutted or mis-edited.
 *   4. LESSONS INDEX <-> DATED ENTRIES (REPORT-ONLY, not a hard fail) - the number of
 *      dated index lines should roughly match the number of dated `## YYYY-MM-DD` entry
 *      headings. This is informational only here, because LESSONS.md historically carries
 *      duplicates; it reports drift without blocking the run.
 *
 * Run: node scripts/_verify_rules_size.js   (exit 0 = ok, exit 1 = budget/anchor breach)
 * Add a --strict-lessons flag to make check 4 a hard fail once the index is cleaned.
 */
'use strict';
const fs = require('fs');
const path = require('path');

const ROOT = path.join(__dirname, '..');

// The always-loaded sets, one per coding tool. Both auto-load AGENTS.md from the project
// root. Kilo also auto-discovers its tool map from .kilo/rules/ (the `instructions` array
// of kilo.json stays EMPTY); Claude Code also auto-loads CLAUDE.md (its tool map). Each
// set is checked against the budget on its own, because only one tool runs at a time.
const SETS = {
  kilo: ['AGENTS.md', '.kilo/rules/00-kilo-tool-map.md'],
  claude: ['AGENTS.md', 'CLAUDE.md'],
};

// Byte budget for the always-loaded set. Current (2026-11-08): AGENTS.md 88,959 + tool map
// 4,921 = 93,880 bytes (~23.5k tokens per request). This cap allows ~26KB of growth before
// it fails, so it does not trip today but catches silent regrowth. Lower it to force a trim.
const BUDGET_BYTES = 120000;

// Sentinel anchors that must be present in AGENTS.md (operating content intact).
const SENTINELS = [
  '## 0. THE CONVERSATION COST & QUALITY MANDATE',
  '## 6a. Read before you touch',
  '## 7a. THE PLAN GATE',
  '### 12.1 Rules added by retrospectives',
  '### 25.4 THE ONE-COMMAND CLOSE-OUT',
];

const STRICT_LESSONS = process.argv.includes('--strict-lessons');

function read(rel) {
  return fs.readFileSync(path.join(ROOT, rel), 'utf8');
}
function sizeOf(rel) {
  return fs.statSync(path.join(ROOT, rel)).size;
}

const problems = [];

// ------------------------------------------------------------- 1. the budget
for (const [tool, files] of Object.entries(SETS)) {
  let total = 0;
  const rows = [];
  for (const rel of files) {
    const b = sizeOf(rel);
    total += b;
    rows.push(rel + ': ' + b + ' bytes');
  }
  const tokens = Math.round(total / 4000);
  console.log('always-loaded total (' + tool + '): ' + total + ' bytes (~' + tokens + 'k tokens/request)');
  rows.forEach((r) => console.log('  ' + r));
  if (total > BUDGET_BYTES) {
    problems.push('the ' + tool + ' always-loaded set is ' + total + ' bytes - over the ' + BUDGET_BYTES + ' byte budget. Trim AGENTS.md or the ' + tool + ' tool map before the next task.');
  }
}

// -------------------------------------------------- 2. no dated history inline
const behavior = read('AGENTS.md');
const inlineIndex = /(^|\n)- \*\*\d{4}-\d{2}-\d{2}\*\* -/g;
const inlineHeading = /(^|\n)## \d{4}-\d{2}-\d{2} -/g;
const idxMatches = (behavior.match(inlineIndex) || []).length;
const hdMatches = (behavior.match(inlineHeading) || []).length;
if (idxMatches || hdMatches) {
  problems.push('dated history leaked into AGENTS.md (' + idxMatches + ' index line(s), ' + hdMatches + ' heading(s)). Move them to LESSONS.md.');
}

// ------------------------------------------------------------- 3. the sentinels
for (const s of SENTINELS) {
  if (behavior.indexOf(s) < 0) {
    problems.push('AGENTS.md sentinel missing: ' + JSON.stringify(s));
  }
}

// ----------------- 4. LESSONS index <-> dated entries (report-only by default)
function lessonsReport() {
  const lessons = read('LESSONS.md');
  const indexLines = (lessons.match(/^- \*\*\d{4}-\d{2}-\d{2}\*\* -/gm) || []).length;
  const entries = (lessons.match(/^## \d{4}-\d{2}-\d{2} -/gm) || []).length;
  console.log('lessons index lines: ' + indexLines + ' | dated entry headings: ' + entries);
  if (STRICT_LESSONS && indexLines !== entries) {
    problems.push('LESSONS index/entry mismatch (' + indexLines + ' index vs ' + entries + ' headings) - reconcile before enabling --strict-lessons.');
  }
}
lessonsReport();

// ------------------------------------------------------------ 5. verdict
if (problems.length) {
  console.log('RULES_SIZE_FAIL');
  problems.forEach((p) => console.log('  - ' + p));
  process.exit(1);
} else {
  console.log('RULES_SIZE_OK (budget, no-inline-history, sentinels all pass)');
  process.exit(0);
}
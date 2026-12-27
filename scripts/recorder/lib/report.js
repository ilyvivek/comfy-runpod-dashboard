/**
 * COMFY DASHBOARD RECORDER — the plain-English report
 */

'use strict';

const fs = require('fs');
const path = require('path');

function writeRecording({
  outDir, session, actions, setupActions, barriers, gaps, warnings,
  draft, groups, videoFile, storeResult, log,
}) {
  const startedAt = actions.length ? actions[0].at : new Date().toISOString();
  const finishedAt = new Date().toISOString();
  const setup = (setupActions && setupActions.length)
    ? setupActions
    : actions.filter((a) => a.phase !== 'record');
  const recorded = actions.filter((a) => a.phase === 'record');

  const json = {
    tool: 'comfy-dashboard-recorder',
    version: 2,
    recordedAt: { startedAt, finishedAt },
    session: session ? { key: session.key, label: session.label, tabs: session.tabs } : null,
    actionCount: actions.length,
    setupActionCount: setup.length,
    recordActionCount: recorded.length,
    actions,
    barriers,
    gaps,
    warnings,
    draftScript: draft,
    scriptGroups: groups,
    video: videoFile,
    storeWrite: storeResult,
  };

  fs.writeFileSync(path.join(outDir, 'recording.json'), JSON.stringify(json, null, 2), 'utf8');
  if (draft && recorded.length) {
    fs.writeFileSync(path.join(outDir, 'draft-script.json'), JSON.stringify(draft, null, 2), 'utf8');
  }

  const md = [];
  md.push(`# Page recording — ${session ? session.label : 'unknown session'}`);
  md.push('');
  md.push(`**When:** ${startedAt}  `);
  md.push(`**Pages used:** ${(session && session.tabs ? session.tabs.map((t) => t.id).join(', ') : '-')}  `);
  md.push(`**Actions:** ${setup.length} setup + ${recorded.length} recorded = ${actions.length}`);
  md.push('');
  if (session && session.summary) {
    md.push(`> ${session.summary}`);
    md.push('');
  }

  if (groups && groups.length > 1) {
    md.push('**This session spans several pages, so it produced several separate scripts:**');
    md.push('');
    groups.forEach((g) => md.push(`- \`${g.key}\` — ${g.steps.length} step(s)`));
    md.push('');
  }

  md.push('## What to do next');
  md.push('');
  if (!recorded.length) {
    md.push('**Nothing was recorded.** Only setup actions were captured, and they are context only.');
    md.push('Press "Start Recording" BEFORE the steps you want turned into a script.');
    md.push('');
  } else if (gaps.length) {
    md.push(`**${gaps.length} step(s) still need a check written by hand** before this can be used as a script.`);
    md.push('');
    gaps.forEach((g, i) => {
      md.push(`${i + 1}. **${g.intent}**`);
      md.push(`   - ${g.why}`);
      if (g.element) md.push(`   - The control was: "${g.element}"`);
      if (g.screenshot) md.push(`   - Screenshot: [${g.screenshot}](${g.screenshot})`);
      md.push('');
    });
  } else {
    md.push('Every recorded step got a check that proves it worked. Nothing needs a human decision.');
    md.push('');
  }

  if (storeResult && storeResult.saved) {
    md.push(`**Saved to the app's script store as a new draft version (${storeResult.version}), which will NOT take over on its own.** ${storeResult.note}`);
    md.push('');
  } else {
    md.push('**Not saved to the app\'s script store**, because at least one step has no proof that it worked. It stays as a draft here until those are written.');
    md.push('');
  }

  if (barriers.length) {
    md.push('## Send buttons that were deliberately left out');
    md.push('');
    barriers.forEach((b) => {
      md.push(`- "${b.element}"${b.tabId ? ` (on ${b.tabId})` : ''} — ${b.why}`);
    });
    md.push('');
  }

  const renderAction = (a) => {
    const what = a.target ? (a.target.name || a.target.tag) : '(no element)';
    md.push(`### ${a.globalN != null ? a.globalN : a.n}. ${a.kind} — "${what}"`);
    md.push('');
    md.push(`**On page:** ${a.tabLabel || a.tabId || '-'} (${(a.tabUrl || '').slice(0, 70)})`);
    md.push('');
    if (a.phase !== 'record') md.push('**Phase:** SETUP — kept as context, NOT part of any script.');
    if (a.behaviorLabel) md.push(`**You were doing:** ${a.behaviorLabel}`);
    if (a.delaySincePreviousMs) md.push(`**Time since your previous action:** ${(Math.round(a.delaySincePreviousMs / 100) / 10).toFixed(1)}s`);
    if (a.typed) {
      if (a.typed.storedVerbatim) md.push(`**Text typed in:** \`${a.typed.text}\``);
      else md.push(`**Text typed in:** ${a.typed.length} characters (not stored — only its fingerprint ${a.typed.sha256})`);
    }
    if (a.key) md.push(`**Key pressed:** ${a.key.label || a.key.key}${a.key.inField ? ' (inside a text box)' : ''}`);
    if (a.click) {
      md.push(`**Click:** ${a.click.kind}${a.click.clickCount > 1 ? ` (${a.click.clickCount} clicks)` : ''} at screen position ${a.click.clientX}, ${a.click.clientY}`);
      const mods = [];
      if (a.click.ctrlKey) mods.push('Ctrl');
      if (a.click.shiftKey) mods.push('Shift');
      if (a.click.altKey) mods.push('Alt');
      if (a.click.metaKey) mods.push('Cmd');
      if (mods.length) md.push(`**Held down:** ${mods.join(' + ')}`);
    }
    if (a.scroll) md.push(`**Scrolled:** ${a.scroll.dy}`);
    if (a.intentVerified && a.intentVerified.note) md.push(`**Can the script find this control again?** ${a.intentVerified.note}`);
    if (a.evidence && a.evidence.screenshot) md.push(`**Screenshot after this action:** [${a.evidence.screenshot}](${a.evidence.screenshot})`);
    if (a.evidence && a.evidence.closeup) md.push(`**Close-up of the control:** [${a.evidence.closeup}](${a.evidence.closeup})`);
    md.push('');
    if (a.target) {
      md.push('<details><summary>The control\'s actual HTML</summary>');
      md.push('');
      md.push('```html');
      md.push(a.target.outerHTML || '(unavailable)');
      md.push('```');
      md.push('');
      if (a.target.ancestors && a.target.ancestors.length) {
        md.push('**Where it sits on the page** (nearest first):');
        md.push('');
        for (const an of a.target.ancestors.slice(0, 8)) {
          const bits = [`\`<${an.tag}>\``];
          if (an.id) bits.push(`id="${an.id}"`);
          if (an.role) bits.push(`role="${an.role}"`);
          if (an.classes) bits.push(`class="${an.classes}"`);
          if (an.label) bits.push(`label="${an.label}"`);
          md.push(`${an.depth}. ${bits.join(' · ')}${an.viaShadowHost ? '  ← crossed out of a component\'s shadow area' : ''}`);
        }
        md.push('');
      }
      md.push('</details>');
      md.push('');
    }
    if (a.pageDiff) {
      if (a.pageDiff.appeared && a.pageDiff.appeared.length) {
        md.push(`**Showed up after the click:** ${a.pageDiff.appeared.slice(0, 8).map((x) => `"${x}"`).join(', ')}`);
        md.push('');
      }
      if (a.pageDiff.disappeared && a.pageDiff.disappeared.length) {
        md.push(`**Went away after the click:** ${a.pageDiff.disappeared.slice(0, 8).map((x) => `"${x}"`).join(', ')}`);
        md.push('');
      }
    }
  };

  if (setup.length) {
    md.push('## Setup — how the environment was reached (NOT part of any script)');
    md.push('');
    setup.forEach(renderAction);
  }

  md.push('## The recorded sequence (this is what becomes the script)');
  md.push('');
  if (!recorded.length) {
    md.push('_No actions were recorded after the Record button was pressed._');
    md.push('');
  }
  recorded.forEach(renderAction);

  if (warnings.length) {
    md.push('## Things worth knowing');
    md.push('');
    warnings.forEach((w) => md.push(`- ${w}`));
    md.push('');
  }

  if (videoFile) {
    md.push('## The whole session on video');
    md.push('');
    md.push(`[${videoFile}](${videoFile})`);
    md.push('');
  }

  fs.writeFileSync(path.join(outDir, 'recording.md'), md.join('\n'), 'utf8');
  log('Wrote recording.md and recording.json.');
  return { json, mdPath: path.join(outDir, 'recording.md') };
}

module.exports = { writeRecording };

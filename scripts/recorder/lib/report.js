/**
 * MST WEBPAGE INTERACTION RECORDING TOOL — the plain-English report (2026-10-03, v2)
 *
 * === Why this exists ===
 * The user is not a coder. This file is what they (and Roo) actually read: a
 * step-by-step account of what was clicked, on what, on which page, and what
 * happened next — with the element's real HTML right there, plus the
 * screenshots.
 *
 * v2 splits the report the way the session works:
 *   - SETUP actions: how the environment was reached. Kept for context, clearly
 *     marked as NOT part of any script. This is what answers "how do I record a
 *     download when there is nothing to download".
 *   - RECORDED actions: the sequence that becomes the script.
 *
 * Writes recording.json (machine-readable, complete) + recording.md (this).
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
    tool: 'mst-page-sequence-recorder',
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
  if (draft) {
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
  if (gaps.length) {
    md.push(`**${gaps.length} step(s) still need a check written by hand** before this can be used as a script.`);
    md.push('A step with no check cannot prove it worked, and a script that cannot prove it worked is worse than no script.');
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

  // -------------------------------------------------------------- one action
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
    if (a.selection) {
      md.push(`**Text selected at this moment:** ${a.selection.selectedLength} character(s), starting inside \`<${a.selection.anchorTag}>\``);
      if (a.selection.insideAutosizeTextarea) {
        md.push(`  - this selection is INSIDE \`ms-autosize-textarea\`, which holds ${a.selection.autosizeValueLength} character(s) — this is where the app reads the notes from.`);
      }
      if (a.selection.focusedInsideAutosizeTextarea) {
        md.push(`  - the focused box is also inside \`ms-autosize-textarea\` (${a.selection.focusedValueLength} character(s)).`);
      }
    }
    if (a.target && a.target.valueHosts && a.target.valueHosts.length) {
      md.push('**Where the data lives (ancestors holding content):**');
      md.push('');
      for (const h of a.target.valueHosts) {
        md.push(`- \`<${h.tag}>\` (${h.depth} level${h.depth > 1 ? 's' : ''} up): ${h.holders.map((x) => `\`${x.kind}\` = ${x.length} chars — "${x.preview}"`).join('; ')}`);
      }
      md.push('');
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
      // NEW (2026-10-03, the user's request): the STRUCTURE of the list the
      // click happened in — how many items, what each is called, which one was
      // clicked. Without this a recording cannot answer "how many artifacts are
      // there?", which is exactly what a script needs to localise its target.
      if (a.target.listContext && a.target.listContext.items) {
        const lc = a.target.listContext;
        md.push(`**The list this click was in:** ${lc.itemCount} item(s) of \`<${lc.itemTag}>\` inside \`<${lc.containerTag}>\`${lc.containerClasses ? ` class="${lc.containerClasses}"` : ''} (${lc.depth} level${lc.depth > 1 ? 's' : ''} up). You clicked item #${lc.clickedIndex}.`);
        md.push('');
        for (const it of lc.items) {
          const mark = it.marked ? '  ← carries a "new"/unseen marker' : '';
          md.push(`- #${it.index} \`<${it.tag}>\`${it.classes ? ` class="${it.classes}"` : ''}${it.label ? ` — "${it.label}"` : ' — (no readable label)'}${mark}`);
        }
        md.push('');
      }
      if (a.target.svgHint) {
        md.push(`It is a drawing, described by: \`${a.target.svgHint}\``);
        md.push('');
      }
      if (a.target.shadowHosts && a.target.shadowHosts.length) {
        md.push(`Nested inside: ${a.target.shadowHosts.join(' → ')}`);
        md.push('');
      }
      // NEW (2026-10-03): the ancestor chain was ALWAYS captured but never
      // printed, so a click on an unnamed element (an SVG spinner, a bare
      // <circle>) came back as one HTML line and nothing else - impossible to
      // diagnose. Now every action shows where the element sits in the page.
      if (a.target.clickableAncestor) {
        const ca = a.target.clickableAncestor;
        md.push(`**The control this click really belongs to** (${ca.depth} level${ca.depth > 1 ? 's' : ''} up): \`<${ca.tag}>\` ${ca.role || ''} ${ca.name ? `named "${ca.name}"` : 'with no readable name'}${ca.classes ? ` — classes: \`${ca.classes}\`` : ''}`);
        md.push('');
        md.push('<details><summary>That control\'s HTML</summary>');
        md.push('');
        md.push('```html');
        md.push(ca.outerHTML || '(unavailable)');
        md.push('```');
        md.push('');
        md.push('</details>');
        md.push('');
      }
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
      } else {
        md.push('**Where it sits on the page:** (no ancestors were reachable from it)');
        md.push('');
      }
      if (a.target.siblings && a.target.siblings.length > 1) {
        md.push(`Its neighbours were: ${a.target.siblings.map((s) => `"${s}"`).join(', ')}`);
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
    md.push('These actions were captured because the sequence needed them to exist first. They are kept here so Roo knows exactly what had to be true before the recorded steps began.');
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
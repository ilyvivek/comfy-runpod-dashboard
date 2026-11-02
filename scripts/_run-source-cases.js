/**
 * DEV ONE-OFF: run the pure source-level cases (no app needed) and report
 * PASS/FAIL per check. Used to verify a change did not regress the source-level
 * guards. NOT part of the harness.
 */
'use strict';
(async () => {
  const names = process.argv.slice(2);
  const list = names.length ? names : ['regenerate-ai-lecture', 'speed-waits', 'script-runner', 'gnb-handoff', 'artifact-sweep-job-guard', 'artifact-studio-delete', 'sweep-review-pre-pass', 'reports-2026-10-21', 'now-batch'];
  let allOk = true;
  for (const name of list) {
    try {
      const c = require('./test/cases/' + name + '.js');
      console.log('=== ' + name + ' (' + c.checks.length + ' checks) ===');
      let ok = true;
      for (const ch of c.checks) {
        try {
          const r = await ch.fn({});
          if (!r || !r.ok) {
            console.log('  FAIL | ' + ch.name + (r && r.evidence ? ' | ' + r.evidence : ''));
            ok = false;
          }
        } catch (e) {
          console.log('  ERROR | ' + ch.name + ' | ' + e.message);
          ok = false;
        }
      }
      console.log(ok ? '  ALL_PASS' : '  SOME_FAIL');
      if (!ok) allOk = false;
    } catch (e) {
      console.log('LOAD ERROR ' + name + ': ' + e.message);
      allOk = false;
    }
  }
  process.exit(allOk ? 0 : 1);
})();

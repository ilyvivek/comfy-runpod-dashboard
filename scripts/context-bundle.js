#!/usr/bin/env node
/**
 * MST Context Bundle Generator
 *
 * WHY THIS EXISTS (user-approved 2026-09-08):
 *   The full MST source is ~24,600 lines / ~300k tokens — too large for any
 *   context window to hold AND reason over. This script generates a CONDENSED,
 *   READ-ONLY snapshot of the live source so a future AI can load the whole
 *   app in a few volumes instead of reading every file.
 *
 *   It strips comments and blank lines (keeping every line of real logic,
 *   every log string, every selector, every regex), splits the result into
 *   five loadable volumes, and writes a README with sizes + token estimates.
 *
 *   THE BUNDLE IS A LENS, NOT A SOURCE OF TRUTH:
 *     - It is GENERATED from the live files on every run — never hand-edited.
 *     - The real source files are the source of truth. If the bundle and the
 *       code disagree, THE CODE WINS (same staleness policy as the contract
 *       registry).
 *     - The AI MUST re-read the REAL file before editing it (the bundle
 *       strips the `// === Why this exists ===` blocks, which the AI must
 *       still read in the file it plans to modify).
 *     - The output directory (context-bundle/) is gitignored — never commit
 *       a generated snapshot.
 *
 * USAGE:
 *   node scripts/context-bundle.js                 # build all volumes
 *   node scripts/context-bundle.js --volume core   # build one volume
 *   node scripts/context-bundle.js --out /tmp/b    # custom output dir
 *   node scripts/context-bundle.js --check         # warn if stale vs source
 *   node scripts/context-bundle.js --stats         # print sizes only, no write
 *
 * VOLUMES:
 *   volume-01-core.md          electron/main.js + services + preloads + whisper-worker.py
 *   volume-02-renderer.md      renderer/ (index.html + js/renderer.js + styles/main.css)
 *   volume-03-automation.md    mst-automation.user.js
 *   volume-04-tests.md         scripts/test/** + scripts/finish-task.ps1
 *   volume-05-instructions.md  AI_Instructions/*.md (as-is, no stripping)
 *
 * EXCLUDED: package-lock.json (auto-generated, ~50k tokens of noise),
 * Course_Files/ (user content), context-bundle/ itself, .git, node_modules.
 */
'use strict';

const fs = require('fs');
const path = require('path');

const REPO_ROOT = path.resolve(__dirname, '..');
const DEFAULT_OUT = path.join(REPO_ROOT, 'context-bundle');

// ---------------------------------------------------------------------------
// Volume definitions: name -> list of source files (relative to REPO_ROOT)
// ---------------------------------------------------------------------------
const VOLUMES = {
  core: {
    label: 'Core (main process + services + preloads)',
    files: [
      'electron/main.js',
      'electron/preload.js',
      'electron/ai-studio-preload.js',
      'electron/gnb-preload.js',
      'electron/panopto-preload.js',
      'electron/services/chrome-ai-studio.js',
      'electron/services/chrome-controller.js',
      'electron/services/denial-state.js',
      'electron/services/per-job-tab-registry.js',
      'electron/services/tm-command.js',
      'electron/services/gnb-tab.js',
      'electron/services/notes-generator.js',
      'electron/services/transcript-watcher.js',
      'electron/services/file-organizer.js',
      'electron/services/openrouter.js',
      'electron/services/sqlite.js',
      'electron/services/notification-poller.js',
      'electron/services/doc-converter.js',
      'electron/services/whisper-worker.py',
    ],
  },
  renderer: {
    label: 'Renderer (home screen UI)',
    files: [
      'renderer/index.html',
      'renderer/js/renderer.js',
      'renderer/styles/main.css',
    ],
  },
  automation: {
    label: 'Page-injected automation script',
    files: [
      'mst-automation.user.js',
    ],
  },
  tests: {
    label: 'Test harness + cases + fixtures',
    files: [
      'scripts/finish-task.ps1',
      'scripts/test/run.js',
      'scripts/test/harness.js',
      'scripts/test/helpers/app-driver.js',
      'scripts/test/cases/boot.js',
      'scripts/test/cases/add-topic.js',
      'scripts/test/cases/chrome-split.js',
      'scripts/test/cases/multi-generation.js',
      'scripts/test/cases/real-run.js',
      'scripts/test/fixtures/Split Test Tracker.md',
    ],
  },
  instructions: {
    label: 'AI instructions (as-is, no stripping)',
    files: [
      'AI_Instructions/AI_Studio_Notes_Algorithm.md',
      'AI_Instructions/GNB_Instructions.md',
      'AI_Instructions/OpenRouter_Instructions.md',
    ],
  },
};

// ---------------------------------------------------------------------------
// String-safe comment stripper (a small lexer, NOT a regex)
// ---------------------------------------------------------------------------
// Walks the source char-by-char tracking string literals so that:
//   - `//` inside a URL ("https://...") is NOT treated as a comment
//   - `/*` inside a string is NOT treated as a block comment
//   - backtick template literals with ${...} interpolation are handled
//   - escaped quotes (\' \" \` \\) inside strings are handled
// Returns the source with comments removed and blank lines collapsed.
function stripCommentsJS(src) {
  const out = [];
  let i = 0;
  const n = src.length;
  let lineStart = 0; // index of the start of the current output line
  // The last significant (non-whitespace) char seen — used to distinguish a
  // regex literal `/.../` from a division operator `/`. A `/` preceded by a
  // value (identifier, digit, `)`, `]`, `}`) is division; otherwise it is a
  // regex literal (the standard JS lexer heuristic).
  let prevSig = '\n';

  const flushLine = (end) => {
    // Emit the current line (lineStart..end) if it has non-space content.
    const line = src.slice(lineStart, end);
    if (line.trim().length > 0) out.push(line);
    lineStart = end; // the emitted region is consumed
  };

  while (i < n) {
    const c = src[i];
    const next = i + 1 < n ? src[i + 1] : '';

    // --- Line comment: // ... (not inside a string) ---
    if (c === '/' && next === '/') {
      // Emit the code BEFORE the comment, then skip the comment to EOL.
      flushLine(i);
      while (i < n && src[i] !== '\n') i++;
      if (i < n) i++; // consume the newline too
      lineStart = i;
      prevSig = '\n';
      continue;
    }

    // --- Block comment: /* ... */ (not inside a string) ---
    if (c === '/' && next === '*') {
      // Emit the code BEFORE the comment, then skip the whole block.
      flushLine(i);
      i += 2;
      while (i < n && !(src[i] === '*' && i + 1 < n && src[i + 1] === '/')) i++;
      i += 2; // consume the closing */
      lineStart = i; // the comment is gone; the next flush starts here
      continue;
    }

    // --- Regex literal: /.../ (NOT a comment, NOT division) ---
    // A `/` that is not `//` or `/*` and is NOT preceded by a value is a
    // regex literal. Scan to the closing unescaped `/`, honoring `\` escapes
    // (so `\/` and `\\` do not terminate) and `[...]` character classes
    // (where an unescaped `/` is allowed). This preserves regexes like
    // `/\\/notebook\\//` that contain `//`-looking sequences.
    if (c === '/' && next !== '/' && next !== '*') {
      const isDivision = prevSig && /[A-Za-z0-9_\)\]\}]/.test(prevSig);
      if (!isDivision) {
        i++; // consume the opening /
        let inClass = false;
        while (i < n) {
          const rc = src[i];
          if (rc === '\\') { i += 2; continue; } // escaped char (\/ \\ \d ...)
          if (rc === '[') inClass = true;
          else if (rc === ']') inClass = false;
          else if (rc === '/' && !inClass) { i++; break; } // closing /
          else if (rc === '\n') break; // unterminated — treat as division
          i++;
        }
        continue;
      }
      // Division — fall through to the normal advance below.
    }

    // --- String literals ---
    if (c === '"' || c === "'") {
      const quote = c;
      i++;
      while (i < n) {
        if (src[i] === '\\') { i += 2; continue; } // escaped char
        if (src[i] === quote) { i++; break; }      // closing quote
        if (src[i] === '\n') break;                // unterminated (rare) — stop
        i++;
      }
      continue;
    }

    // --- Template literal: ` ... ` with ${...} interpolation ---
    // NOTE: template literals are MULTI-LINE in JS — a newline inside the
    // backticks is content, NOT a terminator. Only the closing backtick (or
    // EOF) ends the literal. (This was a real bug: the gnb-tab.js eval
    // scripts are multi-line backtick strings; breaking on \n made the rest
    // of the template body get misparsed as code, truncating regexes like
    // /\\/notebook\\// that contain //-looking sequences.)
    if (c === '`') {
      i++;
      while (i < n) {
        if (src[i] === '\\') { i += 2; continue; }
        if (src[i] === '`') { i++; break; }
        if (src[i] === '$' && i + 1 < n && src[i + 1] === '{') {
          // Interpolation: consume ${ ... } — the braces may contain strings
          // and nested braces, so recurse with a brace counter.
          i += 2;
          let depth = 1;
          while (i < n && depth > 0) {
            if (src[i] === '{') depth++;
            else if (src[i] === '}') depth--;
            else if (src[i] === '"' || src[i] === "'") {
              const q = src[i];
              i++;
              while (i < n && src[i] !== q) {
                if (src[i] === '\\') i++;
                i++;
              }
            } else if (src[i] === '`') {
              // Nested template literal inside interpolation — skip to its end.
              i++;
              while (i < n && src[i] !== '`') {
                if (src[i] === '\\') i++;
                i++;
              }
            }
            i++;
          }
          continue;
        }
        i++;
      }
      continue;
    }

    // --- Newline: flush the current line ---
    if (c === '\n') {
      flushLine(i);
      lineStart = i + 1;
      i++;
      prevSig = '\n';
      continue;
    }

    // Track the last significant char for the division-vs-regex heuristic.
    if (!/\s/.test(c)) prevSig = c;
    i++;
  }
  // Flush the final line (if any).
  if (lineStart < n) flushLine(n);

  return out.join('\n');
}

// Python: strip # comments (but not inside strings) + blank lines.
function stripCommentsPy(src) {
  const out = [];
  for (const raw of src.split(/\r?\n/)) {
    const line = raw;
    // Find a # that is not inside a string (simple scan — Python strings
    // rarely contain # in this codebase; a full lexer is overkill here).
    let inStr = null;
    let cut = -1;
    for (let i = 0; i < line.length; i++) {
      const c = line[i];
      if (inStr) {
        if (c === '\\') { i++; continue; }
        if (c === inStr) inStr = null;
        continue;
      }
      if (c === '"' || c === "'") { inStr = c; continue; }
      if (c === '#') { cut = i; break; }
    }
    const kept = cut >= 0 ? line.slice(0, cut) : line;
    if (kept.trim().length > 0) out.push(kept);
  }
  return out.join('\n');
}

// CSS: strip /* */ comments + blank lines (CSS has no line comments).
function stripCommentsCSS(src) {
  const out = [];
  let i = 0;
  const n = src.length;
  let lineStart = 0;
  const flushLine = (end) => {
    const line = src.slice(lineStart, end);
    if (line.trim().length > 0) out.push(line);
    lineStart = end;
  };
  while (i < n) {
    const c = src[i];
    const next = i + 1 < n ? src[i + 1] : '';
    if (c === '/' && next === '*') {
      flushLine(i);
      i += 2;
      while (i < n && !(src[i] === '*' && i + 1 < n && src[i + 1] === '/')) i++;
      i += 2;
      lineStart = i;
      continue;
    }
    if (c === '\n') {
      flushLine(i);
      lineStart = i + 1;
      i++;
      continue;
    }
    i++;
  }
  if (lineStart < n) flushLine(n);
  return out.join('\n');
}

// HTML: strip <!-- --> comments + blank lines.
function stripCommentsHTML(src) {
  const out = [];
  for (const raw of src.split(/\r?\n/)) {
    const line = raw.replace(/<!--[\s\S]*?-->/g, '').trim();
    if (line.length > 0) out.push(line);
  }
  return out.join('\n');
}

// Markdown: no stripping (content, not comments). Just trim trailing spaces.
function stripCommentsMD(src) {
  return src.split(/\r?\n/).map((l) => l.replace(/\s+$/, '')).join('\n');
}

function stripForExt(ext, src) {
  switch (ext) {
    case '.js': return stripCommentsJS(src);
    case '.py': return stripCommentsPy(src);
    case '.css': return stripCommentsCSS(src);
    case '.html': return stripCommentsHTML(src);
    case '.md': return stripCommentsMD(src);
    default: return src;
  }
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------
function countLines(s) { return s.split('\n').length; }
function estimateTokens(s) { return Math.max(1, Math.round(s.length / 4)); }

function readSource(rel) {
  const full = path.join(REPO_ROOT, rel);
  try {
    return fs.readFileSync(full, 'utf8');
  } catch (e) {
    return null; // missing file — caller decides
  }
}

function buildVolume(name, def) {
  const parts = [];
  parts.push(`# Context Bundle — ${name}`);
  parts.push('');
  parts.push(`> ${def.label}`);
  parts.push(`> Generated: ${new Date().toISOString()}`);
  parts.push(`> Source files: ${def.files.length}`);
  parts.push('');
  parts.push('<!-- GENERATED FILE — DO NOT EDIT. Run: node scripts/context-bundle.js -->');
  parts.push('');

  let totalOrig = 0;
  let totalCond = 0;
  const missing = [];

  for (const rel of def.files) {
    const src = readSource(rel);
    if (src === null) { missing.push(rel); continue; }
    const ext = path.extname(rel).toLowerCase();
    const condensed = stripForExt(ext, src);
    totalOrig += countLines(src);
    totalCond += countLines(condensed);
    parts.push(`---`);
    parts.push(`## ${rel}`);
    parts.push(`(original ${countLines(src)} lines -> condensed ${countLines(condensed)} lines)`);
    parts.push('');
    parts.push('```' + (ext === '.js' ? 'js' : ext === '.py' ? 'python' : ext === '.css' ? 'css' : ext === '.html' ? 'html' : 'text') + '');
    parts.push(condensed);
    parts.push('```');
    parts.push('');
  }

  const body = parts.join('\n');
  return { name, body, totalOrig, totalCond, missing };
}

function buildReadme(volumes) {
  const lines = [];
  lines.push('# MST Context Bundle');
  lines.push('');
  lines.push(`> Generated: ${new Date().toISOString()}`);
  lines.push('> Command: `node scripts/context-bundle.js`');
  lines.push('');
  lines.push('## What this is');
  lines.push('');
  lines.push('A condensed, READ-ONLY snapshot of the live MST source. Comments and blank');
  lines.push('lines are stripped (string-safely — URLs, regexes, and template literals are');
  lines.push('preserved); every line of real logic remains. The goal: load the whole app');
  lines.push('into a context window in a few volumes.');
  lines.push('');
  lines.push('## RULES (read before using)');
  lines.push('');
  lines.push('1. **This is a LENS, not a source of truth.** The real files in `electron/`,');
  lines.push('   `renderer/`, `scripts/` are the source of truth. If this bundle and the');
  lines.push('   code disagree, THE CODE WINS.');
  lines.push('2. **Never edit this folder.** It is generated and gitignored. Regenerate with');
  lines.push('   `node scripts/context-bundle.js` after any source change.');
  lines.push('3. **Re-read the REAL file before editing it.** This bundle strips the');
  lines.push('   `// === Why this exists ===` blocks and history comments — read those in');
  lines.push('   the real file you plan to modify.');
  lines.push('4. `package-lock.json` is deliberately excluded (auto-generated noise).');
  lines.push('');
  lines.push('## Volumes');
  lines.push('');
  for (const v of volumes) {
    lines.push(`- **${v.name}** — ${v.totalOrig} -> ${v.totalCond} lines (~${Math.round(estimateTokens(v.body) / 1000)}k tokens)`);
  }
  lines.push('');
  lines.push('## Regenerate');
  lines.push('');
  lines.push('```');
  lines.push('node scripts/context-bundle.js            # all volumes');
  lines.push('node scripts/context-bundle.js --volume core');
  lines.push('node scripts/context-bundle.js --check   # warn if stale');
  lines.push('node scripts/context-bundle.js --stats   # sizes only');
  lines.push('```');
  return lines.join('\n') + '\n';
}

// ---------------------------------------------------------------------------
// Main
// ---------------------------------------------------------------------------
function parseArgs(argv) {
  const opts = { volume: null, out: DEFAULT_OUT, check: false, stats: false };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--volume') opts.volume = argv[++i];
    else if (a === '--out') opts.out = argv[++i];
    else if (a === '--check') opts.check = true;
    else if (a === '--stats') opts.stats = true;
    else if (a === '--help') opts.help = true;
  }
  return opts;
}

function main() {
  const opts = parseArgs(process.argv.slice(2));
  if (opts.help) {
    console.log(`MST Context Bundle Generator

USAGE:
  node scripts/context-bundle.js                 # build all volumes
  node scripts/context-bundle.js --volume core   # build one volume
  node scripts/context-bundle.js --out /tmp/b    # custom output dir
  node scripts/context-bundle.js --check         # warn if stale vs source
  node scripts/context-bundle.js --stats         # print sizes only, no write

VOLUMES: ${Object.keys(VOLUMES).join(', ')}`);
    return 0;
  }

  const names = opts.volume ? [opts.volume] : Object.keys(VOLUMES);
  const unknown = names.filter((n) => !VOLUMES[n]);
  if (unknown.length > 0) {
    console.error(`Unknown volume(s): ${unknown.join(', ')}. Valid: ${Object.keys(VOLUMES).join(', ')}`);
    return 1;
  }

  const built = [];
  for (const name of names) {
    const v = buildVolume(name, VOLUMES[name]);
    built.push(v);
    if (v.missing.length > 0) {
      console.warn(`[context-bundle] ${name}: MISSING source file(s): ${v.missing.join(', ')}`);
    }
  }

  if (opts.stats) {
    for (const v of built) {
      console.log(`${v.name}: ${v.totalOrig} -> ${v.totalCond} lines (~${Math.round(estimateTokens(v.body) / 1000)}k tokens)`);
    }
    return 0;
  }

  // --check: compare source mtimes against the generated volume mtimes.
  if (opts.check) {
    let stale = false;
    for (const v of built) {
      const volPath = path.join(opts.out, `${v.name}.md`);
      let volMtime = 0;
      try { volMtime = fs.statSync(volPath).mtimeMs; } catch (_) { stale = true; console.warn(`[context-bundle] ${v.name}: volume missing — run without --check to generate.`); continue; }
      for (const rel of VOLUMES[v.name].files) {
        const full = path.join(REPO_ROOT, rel);
        try {
          if (fs.statSync(full).mtimeMs > volMtime) {
            stale = true;
            console.warn(`[context-bundle] ${v.name}: STALE — "${rel}" is newer than the volume. Regenerate.`);
          }
        } catch (_) { /* missing source — ignore */ }
      }
    }
    if (!stale) console.log('[context-bundle] All volumes are up to date.');
    return stale ? 1 : 0;
  }

  // Write the volumes + README.
  fs.mkdirSync(opts.out, { recursive: true });
  for (const v of built) {
    const volPath = path.join(opts.out, `${v.name}.md`);
    fs.writeFileSync(volPath, v.body + '\n', 'utf8');
    console.log(`[context-bundle] wrote ${volPath} (${v.totalOrig} -> ${v.totalCond} lines, ~${Math.round(estimateTokens(v.body) / 1000)}k tokens)`);
  }
  const readme = buildReadme(built);
  fs.writeFileSync(path.join(opts.out, 'README.md'), readme, 'utf8');
  console.log(`[context-bundle] wrote ${path.join(opts.out, 'README.md')}`);
  console.log('[context-bundle] done.');
  return 0;
}

if (require.main === module) {
  process.exit(main());
}

module.exports = { VOLUMES, stripCommentsJS, stripCommentsPy, stripCommentsCSS, stripCommentsHTML, stripCommentsMD, buildVolume, estimateTokens };
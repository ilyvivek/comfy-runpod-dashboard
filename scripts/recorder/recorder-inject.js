// ==UserScript==
// MST WEBPAGE INTERACTION RECORDING TOOL - injected shim v2 (2026-10-03)
//
// === Why this exists (v2) ===
// v1 recorded one page with one pre-decided checklist and a fixed panel in the
// top-right corner. The user's corrections, all of them real:
//  1. It must work on ANY webpage, not just NotebookLM and AI Studio.
//  2. It must handle MULTIPLE TABS - copying notes out of AI Studio and pasting
//     them into NotebookLM is one sequence that spans two pages.
//  3. The sequence is decided BEFORE the session starts, not discovered live.
//  4. The checklist must NEVER sit on top of a button the user needs to click.
//     (v1's fixed top-right panel could easily cover the very control being
//      recorded - the worst possible failure for a recording tool.)
//  5. Some flows need an ENVIRONMENT first (an artifact must exist before you
//     can download it). So there are two phases: SETUP (get the environment
//     ready, still recorded, but not part of the script) and RECORD (the actual
//     sequence). The user presses a Record button to cross over, so the script
//     boundary is explicit AND the setup stays in the report as context.
//
// WHAT IT NEVER DOES: click anything in the page. It only watches.

(function () {
  'use strict';

  if (window.__mstRecorder) return;

  var HOST_ATTR = 'data-mst-recorder';
  var MAX_OUTER_HTML = 4000;
  var MAX_ANCESTOR_HTML = 1200;
  var MAX_ANCESTORS = 6;
  var LONG_TEXT_THRESHOLD = 200;
  var PAGE_SNAPSHOT_CAP = 120;
  // 2026-10-21: a page reload used to DESTROY the recording (the page's
  // JS context is wiped, so the action list, the session and the panel all
  // went with it). The session is now kept in sessionStorage and restored
  // when the page comes back, so a recording survives the reloads the
  // flows are actually about.
  var PERSIST_KEY = 'mstRecorderSession';
  var listenersInstalled = false;

  var actions = [];
  var running = false;
  var session = null;
  var tabId = '(unknown tab)';
  var phase = 'setup';        // 'setup' -> 'record' -> 'done'
  var lastActionAt = 0;
  var seq = 0;
  var panelPos = null;        // {x,y} in viewport px, null = auto-pick

  function say(msg) {
    try { console.log('[MST Recording Tool] ' + msg); } catch (_) { }
  }

  // =========================================================================
  // Element description (mirrors agentAccessibleName / agentRole /
  // agentIsVisible in mst-automation.user.js so a recorded intent is in exactly
  // the shape script-runner.js#resolveLocator consumes).
  // =========================================================================

  // Material icon ligature words. Google's controls render the icon glyph as the
  // element's text content, so a naive textContent read produces things like
  // "Run Ctrl keyboard_return" or "spark Points to gemini-3.8-flash". Those words
  // are NOT part of the label a human reads, and they wreck the intent fragment.
  var LIGATURES = new Set([
    'menu', 'close', 'edit', 'delete', 'more_vert', 'upload', 'search',
    'keyboard_return', 'arrow_drop_down', 'add', 'check', 'spark', 'info',
    'attach_money', 'rocket_launch', 'network_intelligence_history', 'expand_more',
    'keyboard_arrow_down', 'arrow_forward', 'content_copy', 'refresh',
  ]);

  function stripLigatures(text) {
    var words = String(text || '').replace(/\s+/g, ' ').trim().split(' ');
    var kept = [];
    for (var i = 0; i < words.length; i++) {
      var w = words[i];
      if (!w) continue;
      var bare = w.replace(/[^a-z0-9_]/gi, '').toLowerCase();
      if (LIGATURES.has(bare)) continue;
      kept.push(w);
    }
    return kept.join(' ').trim();
  }

  function accessibleName(el) {
    try {
      var aria = el.getAttribute && el.getAttribute('aria-label');
      if (aria && aria.trim()) return stripLigatures(aria).slice(0, 80) || aria.trim().slice(0, 80);
      var labelledby = el.getAttribute && el.getAttribute('aria-labelledby');
      if (labelledby) {
        var parts = labelledby.split(/\s+/).map(function (id) {
          var t = document.getElementById(id);
          return t ? (t.textContent || '').replace(/\s+/g, ' ').trim() : '';
        }).filter(Boolean);
        if (parts.length) return parts.join(' ').slice(0, 80);
      }
      var ph = el.getAttribute && el.getAttribute('placeholder');
      if (ph && ph.trim()) return ph.trim().slice(0, 80);
      var title = el.getAttribute && el.getAttribute('title');
      if (title && title.trim()) return title.trim().slice(0, 80);
      var alt = el.getAttribute && el.getAttribute('alt');
      if (alt && alt.trim()) return alt.trim().slice(0, 80);
      // A card's own title is the label a human reads; its subtitles are noise.
      var titleEl = el.querySelector ? el.querySelector('.title, [data-test-id="model-name"]') : null;
      if (titleEl && titleEl.textContent) {
        var t = stripLigatures(titleEl.textContent);
        if (t) return t.slice(0, 80);
      }
      var txt = stripLigatures(el.textContent || '');
      if (txt) return txt.slice(0, 80);
      // Everything was a ligature - fall back to the raw text so the element is
      // still describable rather than coming back nameless.
      return (el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 80);
    } catch (_) { return ''; }
  }

  function roleOf(el) {
    try {
      var explicit = el.getAttribute && el.getAttribute('role');
      if (explicit) return explicit;
      var tag = el.tagName ? el.tagName.toLowerCase() : '';
      if (tag === 'button') return 'button';
      if (tag === 'a') return 'link';
      if (tag === 'select') return 'combobox';
      if (tag === 'textarea') return 'textbox';
      if (tag === 'input') {
        var t = (el.getAttribute('type') || 'text').toLowerCase();
        if (t === 'checkbox') return 'checkbox';
        if (t === 'radio') return 'radio';
        if (t === 'submit' || t === 'button') return 'button';
        if (t === 'search') return 'searchbox';
        return 'textbox';
      }
      if (/^h[1-6]$/.test(tag)) return 'heading';
      if (tag === 'option') return 'option';
      if (tag === 'summary') return 'button';
      return tag || 'generic';
    } catch (_) { return 'generic'; }
  }

  function isVisible(el) {
    try {
      var st = window.getComputedStyle(el);
      if (st) {
        if (st.display === 'none' || st.visibility === 'hidden' || st.visibility === 'collapse') return false;
        if (parseFloat(st.opacity || '1') === 0) return false;
      }
      var r = el.getBoundingClientRect();
      if (r.width <= 0 && r.height <= 0) return false;
      return true;
    } catch (_) { return true; }
  }

  function isInteractive(el) {
    try {
      var tag = el.tagName ? el.tagName.toLowerCase() : '';
      if (['button', 'a', 'input', 'textarea', 'select', 'summary'].indexOf(tag) !== -1) return true;
      var r = el.getAttribute && el.getAttribute('role');
      return !!r && r !== 'presentation' && r !== 'none';
    } catch (_) { return false; }
  }

  function clean(str, cap) {
    return String(str == null ? '' : str).replace(/\s+/g, ' ').trim().slice(0, cap || 200);
  }

  function safeHtml(el, cap) {
    try {
      var h = el.outerHTML || '';
      var c = cap || MAX_OUTER_HTML;
      return h.length > c ? h.slice(0, c) + '…[truncated, full length ' + h.length + ']' : h;
    } catch (e) { return '(could not read outerHTML: ' + e.message + ')'; }
  }

  function insideRecorder(node) {
    try {
      var n = node;
      while (n && n.nodeType === 1) {
        if (n.hasAttribute && n.hasAttribute(HOST_ATTR)) return true;
        n = n.parentElement || (n.getRootNode && n.getRootNode().host) || null;
      }
      return false;
    } catch (_) { return false; }
  }

  function shadowHostChain(el) {
    var chain = [];
    try {
      var root = el.getRootNode ? el.getRootNode() : null;
      while (root && root.host) {
        var cls = (root.host.className && typeof root.host.className === 'string')
          ? '.' + root.host.className.trim().split(/\s+/).slice(0, 3).join('.') : '';
        chain.push(root.host.tagName.toLowerCase() + cls);
        root = root.host.getRootNode ? root.host.getRootNode() : null;
      }
    } catch (_) { }
    return chain;
  }

  // The nearest meaningful ancestor: the `within` region that disambiguates two
  // controls carrying the same label.
  function nearestRegionName(el) {
    try {
      var n = el.parentElement;
      var hops = 0;
      while (n && hops < 8) {
        hops++;
        var tag = n.tagName.toLowerCase();
        var role = n.getAttribute && n.getAttribute('role');
        if (role === 'dialog' || role === 'region' || role === 'tabpanel' || role === 'menu') {
          var nm = accessibleName(n);
          if (nm) return clean(nm, 40);
        }
        if (/^h[1-6]$/.test(tag)) return clean((n.textContent || ''), 40);
        var aria = n.getAttribute && n.getAttribute('aria-label');
        if (aria && aria.trim() && clean(aria, 40).length > 2 && n.getBoundingClientRect().width > 60) {
          return clean(aria, 40);
        }
        n = n.parentElement;
      }
    } catch (_) { }
    return '';
  }

  /** Walk up (piercing shadow roots) looking for an element with this tag. */
  function closestTag(el, tagName) {
    try {
      var n = el;
      var hops = 0;
      while (n && hops < 40) {
        hops++;
        if (n.tagName && n.tagName.toLowerCase() === tagName) return n;
        if (n.assignedSlot !== undefined) { n = n.assignedSlot; continue; }
        n = n.parentElement || (n.getRootNode && n.getRootNode().host) || null;
      }
    } catch (_) { }
    return null;
  }

  /**
   * WHERE DOES THE DATA LIVE? (added 2026-10-03)
   * The user's question: "how exactly will the tool know where I am copying the
   * text from?" A click target's own text is often empty - the payload lives on
   * an ANCESTOR. This walks the ancestor chain and reports, for each level, any
   * attribute or property that actually holds content (data-value, value,
   * data-test-id), with its LENGTH. That is what turns "you clicked a box" into
   * "the notes are 8,412 characters long and they live here".
   */
  function describeValueHosts(el) {
    var out = [];
    try {
      var n = el;
      var hops = 0;
      while (n && hops < 8) {
        hops++;
        var rec = { depth: hops, tag: n.tagName ? n.tagName.toLowerCase() : '?', holders: [] };
        ['data-value', 'data-test-id', 'data-value-length'].forEach(function (a) {
          var v = n.getAttribute ? n.getAttribute(a) : null;
          if (v != null) rec.holders.push({ kind: a, length: String(v).length, preview: String(v).slice(0, 60) });
        });
        if ('value' in n && n.value != null && String(n.value).length) {
          rec.holders.push({ kind: 'value', length: String(n.value).length, preview: String(n.value).slice(0, 60) });
        }
        if (rec.holders.length) out.push(rec);
        n = n.parentElement || (n.getRootNode && n.getRootNode().host) || null;
      }
    } catch (_) { }
    return out;
  }

  /**
   * What is selected right now? (added 2026-10-03)
   * Ctrl+A / Ctrl+C are how the user copies text, and the earlier run recorded
   * ZERO key presses - the whole "where do the notes come from" question was
   * invisible. This reports the selection's size and, critically, WHICH element
   * it is anchored in (and whether that is inside ms-autosize-textarea, which is
   * what the app's extraction reads).
   */
  function captureSelection() {
    try {
      var sel = window.getSelection ? window.getSelection() : null;
      var text = sel ? String(sel.toString() || '') : '';
      var node = sel && sel.anchorNode;
      var hostEl = null;
      if (node) hostEl = node.nodeType === 1 ? node : node.parentElement;
      var auto = hostEl ? closestTag(hostEl, 'ms-autosize-textarea') : null;
      var active = document.activeElement;
      var activeIsAuto = active ? !!closestTag(active, 'ms-autosize-textarea') : false;
      // Ctrl+A INSIDE A TEXT BOX is invisible to window.getSelection() - the
      // selection lives inside the element (selectionStart/selectionEnd). Without
      // this, the 2026-10-03 extraction re-record showed 0 selected characters
      // even though the whole 4,377-character notes were highlighted.
      var fieldSelStart = null;
      var fieldSelEnd = null;
      var fieldSelected = '';
      try {
        if (active && typeof active.selectionStart === 'number') {
          fieldSelStart = active.selectionStart;
          fieldSelEnd = active.selectionEnd;
          if (fieldSelEnd > fieldSelStart && typeof active.value === 'string') {
            fieldSelected = active.value.slice(fieldSelStart, fieldSelEnd);
          }
        }
      } catch (_) { }
      var effectiveLen = text.length || (fieldSelEnd != null ? Math.max(0, fieldSelEnd - fieldSelStart) : 0);
      var autoSel = (auto && typeof auto.selectionStart === 'number')
        ? { start: auto.selectionStart, end: auto.selectionEnd }
        : null;
      return {
        selectedLength: effectiveLen,
        source: text.length ? 'page-selection' : (effectiveLen ? 'field-selection' : 'none'),
        preview: (text || fieldSelected).slice(0, 80),
        anchorTag: hostEl ? hostEl.tagName.toLowerCase() : (active ? active.tagName.toLowerCase() : '(none)'),
        anchorClasses: hostEl ? clean(hostEl.className && typeof hostEl.className === 'string' ? hostEl.className : '', 80) : '',
        fieldSelectionStart: fieldSelStart,
        fieldSelectionEnd: fieldSelEnd,
        focusedTag: active ? active.tagName.toLowerCase() : '(none)',
        focusedInsideAutosizeTextarea: activeIsAuto,
        focusedValueLength: (active && 'value' in active && active.value != null) ? String(active.value).length : 0,
        insideAutosizeTextarea: !!auto,
        autosizeValueLength: auto ? String(auto.getAttribute('data-value') || '').length : 0,
        autosizeSelection: autoSel,
      };
    } catch (_) {
      return null;
    }
  }

  // Walk up ONE level, PIERCING a shadow boundary when there is one.
  // Why this matters (2026-10-03): `parentElement` is NULL the moment the walk
  // leaves a shadow root, so the old ancestor walk STOPPED dead there. Every
  // element inside an Angular Material component (which NotebookLM is built
  // from) lives under a shadow root, so the recorded "ancestor chain" was
  // EMPTY for exactly the elements that most needed the context — the click on
  // the source card's progress spinner recorded a bare `<circle>` and nothing
  // else, so nobody could tell which spinner it was. `closestTag` already
  // walked correctly; this now matches it.
  function upOne(node) {
    if (!node) return null;
    if (node.parentElement) return node.parentElement;
    try {
      var root = node.getRootNode ? node.getRootNode() : null;
      if (root && root.host) return root.host;
    } catch (_) { }
    return null;
  }

  function shadowBoundaryAt(node) {
    // True when this node sits directly inside a shadow root (i.e. its visible
    // parent is the host), so the report can say where the tree was pierced.
    try {
      if (node.parentElement) return false;
      var root = node.getRootNode ? node.getRootNode() : null;
      return !!(root && root.host);
    } catch (_) { return false; }
  }

  function ancestorChain(el) {
    var out = [];
    try {
      var n = upOne(el);
      var hops = 0;
      while (n && hops < MAX_ANCESTORS) {
        var pierced = shadowBoundaryAt(n);
        hops++;
        out.push({
          depth: hops,
          tag: n.tagName.toLowerCase(),
          id: n.id || '',
          classes: clean(n.className && typeof n.className === 'string' ? n.className : '', 160),
          role: n.getAttribute ? (n.getAttribute('role') || '') : '',
          ariaLabel: clean(n.getAttribute ? n.getAttribute('aria-label') : '', 100),
          // The ancestor's OWN readable label. Without this, an unnamed SVG
          // shape sitting in a labelled card tells you nothing.
          label: clean(accessibleName(n), 60),
          // Did the walk cross a shadow boundary to reach this ancestor?
          viaShadowHost: pierced,
          outerHTML: safeHtml(n, MAX_ANCESTOR_HTML),
        });
        n = upOne(n);
      }
    } catch (_) { }
    return out;
  }

  /**
   * THE LIST YOU CLICKED IN — the structural view of a container.
   *
   * WHY (2026-10-03, the user): a recording that only captures the element the
   * user clicked cannot answer "how many of these are there?" or "what do they
   * look like?". The user clicked the artifact library and the Studio panel
   * specifically so the structure could be seen, and the tool had no way to
   * show it. So for EVERY click we now record the nearest ancestor that looks
   * like a list or a grid — and every item in it, with its tag, its classes,
   * its readable label, and whether it carries an unseen/"new" marker.
   *
   * This is the view that lets a script LOCALISE its target: "the third row",
   * "the row whose label contains X", "the row with the dot" — none of which is
   * expressible from a single element's outerHTML.
   */
  function listContext(el) {
    try {
      var n = upOne(el);
      var hops = 0;
      while (n && hops < 10) {
        var kids = Array.prototype.slice.call(n.children || []);
        // A list: between 2 and 60 children that look like items (same-ish tag).
        if (kids.length >= 2 && kids.length <= 60) {
          var tagCounts = {};
          kids.forEach(function (k) {
            var t = (k.tagName || '').toLowerCase();
            tagCounts[t] = (tagCounts[t] || 0) + 1;
          });
          var dominant = '';
          var best = 0;
          for (var t2 in tagCounts) {
            if (tagCounts[t2] > best) { best = tagCounts[t2]; dominant = t2; }
          }
          if (best >= 2) {
            return {
              depth: hops + 1,
              containerTag: n.tagName.toLowerCase(),
              containerClasses: clean(n.className && typeof n.className === 'string' ? n.className : '', 160),
              itemTag: dominant,
              itemCount: kids.length,
              // Which of these items is the one that was clicked?
              clickedIndex: Array.prototype.indexOf.call(n.children, el) >= 0
                ? Array.prototype.indexOf.call(n.children, el)
                : (function () {
                  // The click may be on a descendant; find the child that holds it.
                  for (var i = 0; i < kids.length; i++) {
                    if (kids[i] === el || (kids[i].contains && kids[i].contains(el))) return i;
                  }
                  return -1;
                })(),
              items: kids.slice(0, 20).map(function (k, i) {
                var cls = clean(k.className && typeof k.className === 'string' ? k.className : '', 120);
                return {
                  index: i,
                  tag: (k.tagName || '').toLowerCase(),
                  classes: cls,
                  label: clean(accessibleName(k), 70),
                  // The "new"/unseen marker, however Google spells it today.
                  marked: /unseen|is-new|new-dot|unread/i.test(cls),
                };
              }),
            };
          }
        }
        n = upOne(n);
        hops++;
      }
    } catch (_) { }
    return null;
  }

  /**
   * THE LIST YOU CLICKED IN — the structural view of a container.
   *
   * WHY (2026-10-03, the user): a recording that only captures the element the
   * user clicked cannot answer "how many of these are there?" or "what do they
   * look like?". The user clicked the artifact library and the Studio panel
   * specifically so the structure could be seen, and the tool had no way to
   * show it. So for EVERY click we now record the nearest ancestor that looks
   * like a list or a grid — and every item in it, with its tag, its classes,
   * its readable label, and whether it carries an unseen/"new" marker.
   *
   * This is the view that lets a script LOCALISE its target: "the third row",
   * "the row whose label contains X", "the row with the dot" — none of which is
   * expressible from a single element's outerHTML.
   */
  function listContext(el) {
    try {
      var n = upOne(el);
      var hops = 0;
      while (n && hops < 10) {
        var kids = Array.prototype.slice.call(n.children || []);
        if (kids.length >= 2 && kids.length <= 60) {
          var tagCounts = {};
          kids.forEach(function (k) {
            var t = (k.tagName || '').toLowerCase();
            tagCounts[t] = (tagCounts[t] || 0) + 1;
          });
          var dominant = '';
          var best = 0;
          for (var t2 in tagCounts) {
            if (tagCounts[t2] > best) { best = tagCounts[t2]; dominant = t2; }
          }
          if (best >= 2) {
            var clicked = -1;
            for (var i = 0; i < kids.length; i++) {
              if (kids[i] === el || (kids[i].contains && kids[i].contains(el))) { clicked = i; break; }
            }
            return {
              depth: hops + 1,
              containerTag: n.tagName.toLowerCase(),
              containerClasses: clean(n.className && typeof n.className === 'string' ? n.className : '', 160),
              itemTag: dominant,
              itemCount: kids.length,
              clickedIndex: clicked,
              items: kids.slice(0, 20).map(function (k, i) {
                var cls = clean(k.className && typeof k.className === 'string' ? k.className : '', 120);
                return {
                  index: i,
                  tag: (k.tagName || '').toLowerCase(),
                  classes: cls,
                  label: clean(accessibleName(k), 70),
                  marked: /unseen|is-new|new-dot|unread/i.test(cls),
                };
              }),
            };
          }
        }
        n = upOne(n);
        hops++;
      }
    } catch (_) { }
    return null;
  }

  /**
   * THE REAL CONTROL the user hit: the closest interactive element ABOVE the
   * clicked node. Clicking a spinner inside a card, or an icon inside a button,
   * is really a click on the card/button — and that is the element a script
   * would need to address. Recorded for EVERY click so an unnamed inner element
   * is never a dead end.
   */
  function nearestInteractiveAncestor(el) {
    try {
      var n = upOne(el);
      var hops = 0;
      while (n && hops < 12) {
        if (isInteractive(n)) {
          return {
            depth: hops + 1,
            tag: n.tagName.toLowerCase(),
            id: n.id || '',
            classes: clean(n.className && typeof n.className === 'string' ? n.className : '', 160),
            role: roleOf(n),
            name: clean(accessibleName(n), 60),
            ariaLabel: clean(n.getAttribute ? n.getAttribute('aria-label') : '', 60),
            outerHTML: safeHtml(n, MAX_ANCESTOR_HTML),
          };
        }
        hops++;
        n = upOne(n);
      }
    } catch (_) { }
    return null;
  }

  function siblingLabels(el) {
    try {
      var parent = upOne(el);   // pierces a shadow boundary (was el.parentElement)
      if (!parent) return [];
      var kids = Array.prototype.slice.call(parent.children || []);
      if (kids.length < 2 || kids.length > 60) return [];
      return kids.slice(0, 12).map(function (k) {
        return clean(accessibleName(k) || k.textContent || '', 40);
      });
    } catch (_) { return []; }
  }

  function indexAmongSiblings(el) {
    try {
      var p = upOne(el);
      if (!p) return -1;
      return Array.prototype.indexOf.call(p.children, el);
    } catch (_) { return -1; }
  }

  // INTENT ONLY. A CSS selector is never produced - a selector dies at the
  // next redesign, which is the entire reason this tool exists.
  function deriveIntent(el) {
    var name = accessibleName(el);
    var role = roleOf(el);
    var intent = {};
    if (role && role !== 'generic') intent.role = role;
    var frag = name.trim();
    if (frag) {
      var words = frag.split(/\s+/);
      intent.nameContains = words.slice(0, Math.min(3, words.length)).join(' ');
    }
    var region = nearestRegionName(el);
    if (region) intent.within = region;
    intent._fullName = name;
    return intent;
  }

  // =========================================================================
  // Page snapshot + hashing
  // =========================================================================

  function djb2(str) {
    var h = 5381;
    var s = String(str || '');
    for (var i = 0; i < s.length; i++) h = ((h << 5) + h + s.charCodeAt(i)) | 0;
    return (h >>> 0).toString(16);
  }

  function pageSnapshot() {
    var entries = [];
    try {
      var all = document.querySelectorAll(
        'button, a, input, textarea, select, [role], [contenteditable="true"], [aria-label]'
      );
      var n = Math.min(all.length, PAGE_SNAPSHOT_CAP * 3);
      for (var i = 0; i < n; i++) {
        var el = all[i];
        if (insideRecorder(el)) continue;
        if (!isVisible(el)) continue;
        var nm = accessibleName(el);
        if (!nm) continue;
        entries.push(roleOf(el) + ':' + nm.slice(0, 40));
      }
    } catch (_) { }
    var uniq = [];
    var seen = {};
    for (var j = 0; j < entries.length; j++) {
      if (!seen[entries[j]]) { seen[entries[j]] = 1; uniq.push(entries[j]); }
    }
    uniq.sort();
    return { entries: uniq.slice(0, PAGE_SNAPSHOT_CAP), count: uniq.length, signature: djb2(uniq.join('|')) };
  }

  function sha256(str) {
    try {
      if (window.crypto && window.crypto.subtle && window.TextEncoder) {
        var bytes = new TextEncoder().encode(String(str));
        return window.crypto.subtle.digest('SHA-256', bytes).then(function (buf) {
          var arr = Array.prototype.slice.call(new Uint8Array(buf));
          var hex = '';
          for (var i = 0; i < arr.length; i++) hex += ('0' + arr[i].toString(16)).slice(-2);
          return hex;
        });
      }
    } catch (_) { }
    return Promise.resolve('(no crypto available - not hashed)');
  }

  // =========================================================================
  // Capture
  // =========================================================================

  function describeTarget(el) {
    var rect = null;
    try {
      var r = el.getBoundingClientRect();
      rect = { x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height) };
    } catch (_) { }
    return {
      role: roleOf(el),
      name: accessibleName(el),
      tag: el.tagName.toLowerCase(),
      id: el.id || '',
      classes: clean(el.className && typeof el.className === 'string' ? el.className : '', 200),
      type: (el.getAttribute && el.getAttribute('type')) || '',
      ariaExpanded: (el.getAttribute && el.getAttribute('aria-expanded')) || '',
      ariaSelected: (el.getAttribute && el.getAttribute('aria-selected')) || '',
      disabled: !!(el.disabled),
      isContentEditable: !!el.isContentEditable,
      rect: rect,
      outerHTML: safeHtml(el, MAX_OUTER_HTML),
      fullOuterHTMLLength: (el.outerHTML || '').length,
      // The element's own geometry + paint hints. An SVG shape carries no name
      // and no class, so its SIZE and FILL/STROKE are often the only clue about
      // what it is (a thin ring = a progress spinner).
      svgHint: (function () {
        try {
          var tag = el.tagName ? el.tagName.toLowerCase() : '';
          if (['svg', 'circle', 'path', 'rect', 'line', 'g', 'polyline', 'polygon'].indexOf(tag) === -1) return null;
          return clean((el.getAttribute && (el.getAttribute('stroke') || el.getAttribute('fill') || el.getAttribute('class') || el.getAttribute('d') || el.getAttribute('viewBox'))) || '', 120);
        } catch (_) { return null; }
      })(),
      ancestors: ancestorChain(el),
      // NEW (2026-10-03): the closest control ABOVE this element — what the
      // user really clicked when they clicked an icon, a spinner or a shape.
      clickableAncestor: nearestInteractiveAncestor(el),
      // NEW (2026-10-03): the LIST this click happened in — how many items
      // there are, what each one is called, and which one was clicked. This is
      // the structural view the user asked for.
      listContext: listContext(el),
      shadowHosts: shadowHostChain(el),
      siblings: siblingLabels(el),
      indexAmongSiblings: indexAmongSiblings(el),
      valueHosts: describeValueHosts(el),
      intent: deriveIntent(el),
    };
  }

  // Cross-check the derived intent through the REAL agent.observe the app uses.
  // 1 = safe to replay, 0 = will fail, >1 = ambiguous.
  function verifyIntent(intent) {
    try {
      if (!window.mstTM || typeof window.mstTM.runCommand !== 'function') {
        return Promise.resolve({ checked: false, note: 'the app page-automation script was not loaded, so the intent could not be cross-checked' });
      }
      return Promise.resolve(window.mstTM.runCommand('agent.observe', {
        full: true,
        match: intent.nameContains || null,
        within: intent.within || null,
        maxElements: 60,
      })).then(function (res) {
        if (!res || res.ok === false) {
          return { checked: true, resolvedCount: 0, note: 'the intent did not resolve (' + ((res && res.reason) || 'no result') + ')' };
        }
        var entries = res.entries || [];
        var count = 0;
        for (var i = 0; i < entries.length; i++) {
          var line = String(entries[i].line || '');
          if (intent.role && line.indexOf(' ' + intent.role + ' ') === -1 && line.indexOf(intent.role + ' ') !== 0) continue;
          count++;
        }
        var verdict = count === 1 ? 'resolves to exactly one element - safe to replay'
          : count === 0 ? 'resolved to NOTHING - this step would fail on replay'
            : 'resolved to ' + count + ' elements - ambiguous, this step needs a tighter region';
        return { checked: true, resolvedCount: count, note: verdict };
      }).catch(function (e) {
        return { checked: false, note: 'the intent cross-check failed (' + e.message + ')' };
      });
    } catch (e) {
      return Promise.resolve({ checked: false, note: 'the intent cross-check could not run (' + e.message + ')' });
    }
  }

  function currentBehaviorId() {
    if (!session || !session.steps) return '';
    var pending = session.steps.filter(function (s) { return !s._done; });
    var cur = pending.length ? pending[0] : (session.steps[session.steps.length - 1] || {});
    return cur.id || '';
  }

  function recordAction(kind, el, extra) {
    seq += 1;
    var now = new Date();
    var delay = lastActionAt ? (Date.now() - lastActionAt) : 0;
    lastActionAt = Date.now();

    var rec = {
      n: seq,
      globalN: (extra && extra.globalN) || null,
      kind: kind,
      phase: phase,
      tabId: tabId,
      pageUrl: location.href,
      at: now.toISOString(),
      atMs: now.getTime(),
      delaySincePreviousMs: delay,
      behaviorId: (extra && extra.behaviorId) || currentBehaviorId(),
      target: el ? describeTarget(el) : null,
      typed: (extra && extra.typed) || null,
      key: (extra && extra.key) || null,
      scroll: (extra && extra.scroll) || null,
      pageBefore: (extra && extra.pageBefore) || null,
      pageAfter: null,
      intentVerified: null,
      note: (extra && extra.note) || '',
    };
    actions.push(rec);
    persistState();

    // Keep the panel out of the way of whatever was just touched.
    if (rec.target && rec.target.rect) avoidRect(rec.target.rect);
    refreshPanel();

    return settleThenObserve(rec);
  }

  function settleThenObserve(rec) {
    return waitForQuiet(450, 6000).then(function () {
      var after = pageSnapshot();
      rec.pageAfter = after;
      rec.pageChanged = !!(rec.pageBefore && after.signature !== rec.pageBefore.signature);
      var intent = rec.target ? stripPrivate(rec.target.intent) : null;
      if (!intent) {
        rec.intentVerified = { checked: false, note: 'this action had no single target element' };
        return rec;
      }
      return verifyIntent(intent).then(function (v) {
        rec.intentVerified = v;
        return rec;
      });
    });
  }

  function stripPrivate(intent) {
    var out = {};
    Object.keys(intent).forEach(function (k) { if (k.charAt(0) !== '_') out[k] = intent[k]; });
    return out;
  }

  function waitForQuiet(quietMs, maxMs) {
    var started = Date.now();
    var lastSig = null;
    var stableSince = Date.now();
    return new Promise(function (resolve) {
      function tick() {
        var snap = pageSnapshot();
        if (lastSig !== null && snap.signature !== lastSig) stableSince = Date.now();
        lastSig = snap.signature;
        if (Date.now() - stableSince >= quietMs || Date.now() - started >= maxMs) return resolve();
        setTimeout(tick, 150);
      }
      setTimeout(tick, 150);
    });
  }

  // =========================================================================
  // Event wiring
  // =========================================================================

  function deepestMeaningful(target) {
    var el = target;
    var hops = 0;
    while (el && hops < 12) {
      hops++;
      var t = el.tagName ? el.tagName.toLowerCase() : '';
      if (['button', 'a', 'input', 'textarea', 'select', 'summary'].indexOf(t) !== -1) return el;
      if (el.getAttribute && el.getAttribute('role') && el.getAttribute('role') !== 'presentation') return el;
      if (el.isContentEditable) return el;
      if (t === 'mat-icon' || t === 'span' || t === 'div' || t === 'p') { el = el.parentElement; continue; }
      return el;
    }
    return el;
  }

  function readValue(el) {
    try {
      if ('value' in el && el.value != null) return String(el.value).slice(-400);
      if (el.isContentEditable) return String(el.textContent || '').slice(-400);
    } catch (_) { }
    return '';
  }

  function installListeners() {
    if (listenersInstalled) return;
    listenersInstalled = true;
    document.addEventListener('pointerdown', function (e) {
      if (!running || insideRecorder(e.target)) return;
      var el = deepestMeaningful(e.target);
      lastActionAt = lastActionAt || Date.now();
      markBehaviorProgress();
      // e.detail is the click count: 1 = single, 2 = double, 3 = triple. Without
      // it a double-click and two single-clicks look identical in the recording.
      var count = Number(e.detail) || 1;
      recordAction('click', el, {
        pageBefore: pageSnapshot(),
        note: count >= 2 ? 'DOUBLE/TRIPLE CLICK (' + count + ')' : 'recorded on pointer down',
        click: {
          clickCount: count,
          kind: count === 1 ? 'single' : count === 2 ? 'double' : 'triple',
          clientX: Math.round(e.clientX),
          clientY: Math.round(e.clientY),
          button: e.button,
          shiftKey: !!e.shiftKey,
          altKey: !!e.altKey,
          metaKey: !!e.metaKey,
          ctrlKey: !!e.ctrlKey,
        },
      });
    }, true);

    var typedBuffers = {};
    document.addEventListener('input', function (e) {
      if (!running || insideRecorder(e.target)) return;
      var el = e.target;
      if (!el || (!('value' in el) && !el.isContentEditable)) return;
      var key = el.tagName + '#' + (el.id || '') + ':' + ((el.getAttribute && el.getAttribute('aria-label')) || '');
      if (!typedBuffers[key]) typedBuffers[key] = { el: el, startSnapshot: pageSnapshot() };
      // Do NOT accumulate readValue() on every keystroke - the field already
      // holds the whole value each time, so appending produced the garbage
      // "GGeGemGemiGeminGemini..." seen in the 2026-10-03 capture. The final
      // value is read ONCE at flush time below.
      clearTimeout(typedBuffers[key].timer);
      // Coalesce a typing burst into ONE recorded action.
      typedBuffers[key].timer = setTimeout(function () {
        var buf = typedBuffers[key];
        if (!buf) return;
        // Read the settled value once. That is the real text the user typed.
        var value = String(readValue(buf.el) || '');
        var payload;
        if (value.length > LONG_TEXT_THRESHOLD) {
          // The notes / instructions are NEVER stored verbatim.
          payload = sha256(value).then(function (hash) {
            return {
              length: value.length,
              sha256: hash,
              placeholder: '{{notes}}',
              preview: '(content not recorded - ' + value.length + ' characters, fingerprint ' + hash + ')',
              storedVerbatim: false,
            };
          });
        } else {
          payload = Promise.resolve({ length: value.length, text: value, storedVerbatim: true });
        }
        return payload.then(function (typed) {
          markBehaviorProgress();
          recordAction('type', buf.el, { pageBefore: buf.startSnapshot, typed: typed });
          typedBuffers[key] = null;
        });
      }, 700);
    }, true);

    // === EVERY KEY, NOT JUST ENTER (fixed 2026-10-03) ===
    // The previous version recorded ONLY a bare Enter, so Ctrl+A and Ctrl+C were
    // invisible - and those are exactly how the user copies text. The whole
    // "where do the notes come from" question was unanswerable from the
    // recording as a result. Every keydown is now recorded WITH its modifiers,
    // plus the selection state at that moment (which is what proves where the
    // text was selected from).
    document.addEventListener('keydown', function (e) {
      if (!running || insideRecorder(e.target)) return;
      var inField = e.target && (('value' in e.target) || e.target.isContentEditable);
      // Pure modifier presses (Shift alone, Ctrl alone) are noise.
      if (e.key === 'Shift' || e.key === 'Control' || e.key === 'Alt' || e.key === 'Meta') return;
      var keyInfo = {
        key: e.key,
        code: e.code,
        ctrlKey: !!e.ctrlKey,
        shiftKey: !!e.shiftKey,
        altKey: !!e.altKey,
        metaKey: !!e.metaKey,
        inField: !!inField,
        label: (e.ctrlKey ? 'Ctrl+' : '') + (e.altKey ? 'Alt+' : '') + (e.shiftKey ? 'Shift+' : '') + (e.key === ' ' ? 'Space' : e.key),
      };
      var sel = captureSelection();
      // A bare Enter inside a field is just the user pressing Enter to send the
      // prompt - still recorded, because it IS an action they took.
      markBehaviorProgress();
      recordAction('pressKey', e.target && e.target.nodeType === 1 ? e.target : null, {
        pageBefore: pageSnapshot(),
        key: keyInfo,
        selection: sel,
        note: sel && sel.selectedLength ? ('selection at this moment: ' + sel.selectedLength + ' character(s), anchor <' + sel.anchorTag + '>' + (sel.insideAutosizeTextarea ? ' INSIDE ms-autosize-textarea (' + sel.autosizeValueLength + ' chars)' : '')) : '',
      });
    }, true);

    var lastScroll = 0;
    document.addEventListener('wheel', function (e) {
      if (!running || insideRecorder(e.target)) return;
      var now = Date.now();
      if (now - lastScroll < 400) return;
      lastScroll = now;
      recordAction('scroll', null, { pageBefore: pageSnapshot(), scroll: { dy: Math.round(e.deltaY) } });
    }, { passive: true });
  }

  function markBehaviorProgress() {
    if (!session || !session.steps) return;
    var id = currentBehaviorId();
    for (var i = 0; i < session.steps.length; i++) {
      if (session.steps[i].id === id) { session.steps[i]._done = true; break; }
    }
    refreshPanel();
  }

  // =========================================================================
  // The panel - position-aware so it never covers a control
  // =========================================================================

  var host = null;
  var root = null;
  var ui = {};
  var expanded = true;

  /** Count interactive elements inside a rectangle. */
  function countInteractiveIn(rect) {
    var count = 0;
    try {
      var all = document.querySelectorAll('button, a, input, textarea, select, [role="button"], [role="menuitem"], [role="tab"]');
      for (var i = 0; i < all.length; i++) {
        var el = all[i];
        if (insideRecorder(el) || !isVisible(el)) continue;
        var r = el.getBoundingClientRect();
        if (r.left >= rect.left && r.right <= rect.right && r.top >= rect.top && r.bottom <= rect.bottom) count++;
      }
    } catch (_) { }
    return count;
  }

  /**
   * Choose the corner with the FEWEST interactive controls under it, so the
   * panel lands where it covers the least. v1 used a fixed top-right position,
   * which could easily sit on top of the button being recorded.
   */
  function pickPosition(w, h) {
    var vw = window.innerWidth || 1920;
    var vh = window.innerHeight || 1080;
    var m = 12;
    var candidates = [
      { name: 'top-right', x: vw - w - m, y: m },
      { name: 'bottom-right', x: vw - w - m, y: vh - h - m },
      { name: 'top-left', x: m, y: m },
      { name: 'bottom-left', x: m, y: vh - h - m },
    ];
    var best = candidates[0];
    var bestScore = Infinity;
    for (var i = 0; i < candidates.length; i++) {
      var c = candidates[i];
      var rect = { left: c.x, right: c.x + w, top: c.y, bottom: c.y + h };
      var score = countInteractiveIn(rect);
      if (score < bestScore) { bestScore = score; best = c; }
    }
    return { x: best.x, y: best.y, covered: bestScore, corner: best.name };
  }

  /** If a control the user just touched is under the panel, move away. */
  function avoidRect(rect) {
    if (!expanded || !host) return;
    try {
      var hr = host.getBoundingClientRect();
      if (hr.width === 0) return;
      var overlaps = !(rect.x + rect.w < hr.left || rect.x > hr.right || rect.y + rect.h < hr.top || rect.y > hr.bottom);
      if (!overlaps) return;
      // Collapse rather than sit on the control the user needs.
      setExpanded(false);
    } catch (_) { }
  }

  /**
   * Reduce a paragraph of instruction to a panel-sized label: the first clause,
   * stripped of lead-ins, capped at ~54 characters. The FULL text always lives in
   * the report and in the step's tooltip - the panel is a glance, not a read.
   */
  function shorten(text) {
    var t = String(text || '').trim();
    if (!t) return '';
    t = t.replace(/^(IMPORTANT|NOTE|CAUTION)\s*:\s*/i, '');
    // The first sentence/clause is almost always the action itself.
    var cut = t.split(/(?<=\.)\s|(?<=\.)\n|;\s|\n/)[0] || t;
    // Drop a trailing lead-in like "the panel" / "wait" explanations.
    cut = cut.replace(/\s+(so|which|because|and then)\b.*$/i, '');
    cut = cut.replace(/[.,;:]\s*$/, '').trim();
    if (cut.length > 54) cut = cut.slice(0, 54).replace(/\s+\S*$/, '') + '…';
    return cut.charAt(0).toUpperCase() + cut.slice(1);
  }

  function applyPosition() {
    if (!host || panelPos) return;
    var r = root.querySelector ? root.querySelector('.wrap') : null;
    var w = (r && r.offsetWidth) || 340;
    var h = (r && r.offsetHeight) || 300;
    var p = pickPosition(w, h);
    host.style.left = Math.max(0, p.x) + 'px';
    host.style.top = Math.max(0, p.y) + 'px';
  }

  function setExpanded(on) {
    expanded = on;
    if (!host) return;
    host.setAttribute('data-collapsed', on ? 'no' : 'yes');
    if (on) applyPosition();
  }

  function buildPanel() {
    if (host) return;
    host = document.createElement('div');
    host.setAttribute(HOST_ATTR, 'panel');
    // aria-hidden is what makes the app's agent.observe skip this element.
    host.setAttribute('aria-hidden', 'true');
    host.style.cssText = 'position:fixed;left:12px;top:12px;z-index:2147483647;pointer-events:none;';
    root = host.attachShadow ? host.attachShadow({ mode: 'open' }) : host;

    var style = document.createElement('style');
    style.textContent = [
      '.wrap{font:13px/1.45 "Segoe UI",system-ui,sans-serif;color:#e9e9ee;',
      'background:rgba(24,24,27,.90);border:1px solid rgba(255,255,255,.12);border-radius:14px;',
      'padding:12px 14px;width:330px;box-shadow:0 10px 30px rgba(0,0,0,.45);pointer-events:auto;',
      'max-height:70vh;overflow:auto;}',
      ':host([data-collapsed="yes"]) .wrap{display:none;}',
      ':host([data-collapsed="yes"]) .mini{display:flex;}',
      '.mini{display:none;align-items:center;gap:8px;pointer-events:auto;cursor:pointer;',
      'font:12px/1 "Segoe UI",system-ui,sans-serif;color:#e9e9ee;background:rgba(24,24,27,.90);',
      'border:1px solid rgba(255,255,255,.12);border-radius:20px;padding:8px 12px;',
      'box-shadow:0 6px 18px rgba(0,0,0,.4);white-space:nowrap;}',
      '.dot{width:9px;height:9px;border-radius:50%;background:#8a8a94;}',
      '.dot.rec{background:#ff4757;animation:blink 1.1s infinite;}',
      '@keyframes blink{0%,100%{opacity:1}50%{opacity:.25}}',
      'h4{margin:0 0 2px;font-size:13px;font-weight:600;cursor:grab;}',
      '.sub{margin:0 0 8px;font-size:11px;opacity:.7;}',
      '.phase{display:inline-block;font-size:10px;letter-spacing:.6px;text-transform:uppercase;',
      'padding:2px 7px;border-radius:8px;margin:0 6px 8px 0;border:1px solid rgba(255,255,255,.2);}',
      '.phase.setup{color:#c9c9d2;border-color:rgba(255,255,255,.2);}',
      '.phase.record{color:#0b0;background:rgba(0,200,120,.18);border-color:rgba(0,200,120,.5);}',
      'ol{margin:0;padding-left:18px;max-height:240px;overflow:auto;}',
      'li{margin:0 0 5px;font-size:12px;}',
      'li.done{opacity:.45;text-decoration:line-through;}',
      'li.cur{font-weight:600;}',
      'li.othertab{opacity:.55;font-style:italic;}',
      '.tabtag{font-size:10px;opacity:.7;margin-left:4px;}',
      '.out{margin:8px 0 0;font-size:11px;opacity:.75;}',
      '.row{display:flex;gap:8px;align-items:center;margin-top:10px;flex-wrap:wrap;}',
      'button{font:inherit;padding:6px 12px;border-radius:9px;border:1px solid rgba(255,255,255,.18);',
      'background:rgba(255,255,255,.06);color:#e9e9ee;cursor:pointer;}',
      'button.rec{background:#7a2b32;border-color:#a03a44;}',
      'button.done{background:#2f6f4f;border-color:#3f8f63;}',
      'button.stop{background:rgba(255,255,255,.05);}',
      '.note{font-size:10px;opacity:.6;margin-top:8px;}',
        'h4{cursor:grab;touch-action:none;user-select:none;-webkit-user-select:none;}',
        'h4:active{cursor:grabbing;}',
    ].join('');

    var wrap = document.createElement('div');
    wrap.className = 'wrap';

    var title = document.createElement('h4');
    title.textContent = 'MST Recording Tool  ·  drag me';
    title.title = 'Drag this panel anywhere. It remembers where you put it.';
    wrap.appendChild(title);

    // === DRAGGING (the user asked for this explicitly) ===
    // The panel must never trap a control the user needs, so it can be moved
    // anywhere and REMEMBERS where it was put across reloads.
    var drag = null;
    title.addEventListener('pointerdown', function (e) {
      if (e.button !== 0) return;
      var r = host.getBoundingClientRect();
      drag = { dx: e.clientX - r.left, dy: e.clientY - r.top, moved: false };
      try { title.setPointerCapture(e.pointerId); } catch (_) { }
      e.preventDefault();
      e.stopPropagation();
    });
    title.addEventListener('pointermove', function (e) {
      if (!drag) return;
      var vw = window.innerWidth, vh = window.innerHeight;
      var r = host.getBoundingClientRect();
      var x = Math.max(0, Math.min(vw - Math.min(r.width, vw), e.clientX - drag.dx));
      var y = Math.max(0, Math.min(vh - Math.min(r.height, vh), e.clientY - drag.dy));
      host.style.left = x + 'px';
      host.style.top = y + 'px';
      panelPos = { x: x, y: y };   // stop auto-pick from fighting the user
      drag.moved = true;
      e.preventDefault();
      e.stopPropagation();
    });
    function endDrag(e) {
      if (!drag) return;
      var moved = drag.moved;
      drag = null;
      try { title.releasePointerCapture(e.pointerId); } catch (_) { }
      if (moved && panelPos) {
        try { sessionStorage.setItem('mstRecorderPanel', JSON.stringify(panelPos)); } catch (_) { }
      }
      e.stopPropagation();
    }
    title.addEventListener('pointerup', endDrag);
    title.addEventListener('pointercancel', endDrag);

    var sub = document.createElement('p');
    sub.className = 'sub';
    wrap.appendChild(sub);

    var phases = document.createElement('div');
    wrap.appendChild(phases);

    var list = document.createElement('ol');
    wrap.appendChild(list);

    var out = document.createElement('p');
    out.className = 'out';
    wrap.appendChild(out);

    var note = document.createElement('p');
    note.className = 'note';
    wrap.appendChild(note);

    var row = document.createElement('div');
    row.className = 'row';
    var recBtn = document.createElement('button');
    recBtn.className = 'rec';
    recBtn.textContent = 'Start Recording';
    recBtn.addEventListener('click', function () { api.beginRecord(); });
    var doneBtn = document.createElement('button');
    doneBtn.className = 'done';
    doneBtn.textContent = 'Done';
    doneBtn.addEventListener('click', function () { api.stop(); });
    var stopBtn = document.createElement('button');
    stopBtn.className = 'stop';
    stopBtn.textContent = 'Cancel';
    stopBtn.addEventListener('click', function () { api.cancel(); });
    var collapseBtn = document.createElement('button');
    collapseBtn.className = 'stop';
    collapseBtn.textContent = 'Shrink';
    collapseBtn.addEventListener('click', function () { setExpanded(false); });
    var count = document.createElement('span');
    count.className = 'out';
    row.appendChild(recBtn);
    row.appendChild(doneBtn);
    row.appendChild(stopBtn);
    row.appendChild(collapseBtn);
    row.appendChild(count);
    wrap.appendChild(row);

    var mini = document.createElement('div');
    mini.className = 'mini';
    var dot = document.createElement('span');
    dot.className = 'dot';
    var miniText = document.createElement('span');
    miniText.textContent = 'recorder';
    mini.appendChild(dot);
    mini.appendChild(miniText);
    mini.addEventListener('click', function () { setExpanded(true); });

    root.appendChild(style);
    root.appendChild(wrap);
    root.appendChild(mini);

    ui = { title: title, sub: sub, phases: phases, list: list, out: out, note: note, row: row, recBtn: recBtn, doneBtn: doneBtn, count: count, miniText: miniText, dot: dot, wrap: wrap };
    (document.documentElement || document.body).appendChild(host);

    // Restore where the user dragged it to, so it always starts out of their way.
    try {
      var saved = JSON.parse(sessionStorage.getItem('mstRecorderPanel') || 'null');
      if (saved && typeof saved.x === 'number' && typeof saved.y === 'number') {
        panelPos = saved;
        host.style.left = Math.max(0, saved.x) + 'px';
        host.style.top = Math.max(0, saved.y) + 'px';
      }
    } catch (_) { }
    refreshPanel();
    // Auto-shrink shortly after load so the panel gets out of the way.
    setTimeout(function () { setExpanded(false); }, 6000);
  }

  function refreshPanel() {
    if (!ui.list) return;
    if (session) {
      ui.sub.textContent = 'Tab: ' + tabId + (session.steps && session.steps.length ? ' · ' + session.steps.length + ' step(s)' : '');
    }

    while (ui.phases.firstChild) ui.phases.removeChild(ui.phases.firstChild);
    var ps = document.createElement('span');
    ps.className = 'phase setup';
    ps.textContent = 'Setup';
    var pr = document.createElement('span');
    pr.className = 'phase ' + (phase === 'record' ? 'record' : '');
    pr.textContent = 'Recording';
    ui.phases.appendChild(ps);
    ui.phases.appendChild(pr);

    while (ui.list.firstChild) ui.list.removeChild(ui.list.firstChild);
    var cur = currentBehaviorId();
    if (session && session.steps) {
      session.steps.forEach(function (s) {
        var li = document.createElement('li');
        // SHORT by default. The full instruction is a paragraph of prose the user
        // explicitly does not want to read while clicking through a flow - it
        // belongs in the REPORT, not on the panel. `s.short` is the panel label;
        // the full text is available on hover.
        li.textContent = s.short || shorten(s.instruction);
        if (s.instruction) li.title = s.instruction;
        if (s.tab && s.tab !== tabId) {
          li.className = 'othertab';
          var t = document.createElement('span');
          t.className = 'tabtag';
          t.textContent = '  [' + s.tab + ']';
          li.appendChild(t);
        } else if (s._done) li.className = 'done';
        else if (s.id === cur) li.className = 'cur';
        ui.list.appendChild(li);
      });
    }

    ui.out.textContent = 'Captured ' + actions.length + ' action(s) on this tab.';
    ui.note.textContent = 'Drag the title to move it · it shrinks out of the way';
    ui.count.textContent = '';
    ui.miniText.textContent = (phase === 'record' ? 'REC ' : 'setup ') + tabId + ' · ' + actions.length;
    ui.dot.className = 'dot' + (phase === 'record' ? ' rec' : '');
  }

  function removePanel() {
    if (host && host.parentNode) host.parentNode.removeChild(host);
    host = null; root = null; ui = {};
  }

  // =========================================================================
  // The API the Node side drives
  // =========================================================================

  // =========================================================================
  // SURVIVING A PAGE LOAD (2026-10-21)
  // =========================================================================
  // WHY: a page reload destroys the page's JS context. The action list, the
  // session and the panel all lived in that context, so a reload silently
  // ended the recording - the tool reported "no actions were captured" and
  // wrote no report, even though the user had done everything. The 2026-10-21
  // GNB recording lost its whole DOM capture that way, and the DOM is the
  // only place the page's structure is recorded.
  //
  // HOW: the session and the action list are mirrored into sessionStorage
  // (same origin, so a reload of the same tab keeps them). On injection the
  // shim restores them, re-draws the panel and re-installs the listeners, so
  // the user carries on exactly where they were - same phase, same
  // checklist, same captured actions.
  function persistState() {
    try {
      sessionStorage.setItem(PERSIST_KEY, JSON.stringify({
        session: session, actions: actions, phase: phase, tabId: tabId,
        seq: seq, lastActionAt: lastActionAt, running: running,
      }));
    } catch (_) { }
  }

  function clearPersistedState() {
    try { sessionStorage.removeItem(PERSIST_KEY); } catch (_) { }
  }

  var api = {
    version: 2,

    start: function (cfg) {
      session = cfg.session || null;
      tabId = (cfg.tab && cfg.tab.id) || '(unknown tab)';
      if (session && session.steps) {
        session.steps.forEach(function (s) { s._done = false; });
      }
      actions = [];
      seq = 0;
      phase = 'setup';
      lastActionAt = Date.now();
      running = true;
      persistState();
      buildPanel();
      installListeners();
      say('tab "' + tabId + '" is recording (session "' + (session && session.label) + '", phase=setup).');
      return { ok: true, tabId: tabId, phase: phase };
    },

    beginRecord: function () {
      phase = 'record';
      lastActionAt = Date.now();
      persistState();
      refreshPanel();
      say('tab "' + tabId + '" crossed into the RECORD phase.');
      return { ok: true, phase: phase };
    },

    pushActions: function () {
      return {
        ok: true,
        tabId: tabId,
        phase: phase,
        running: running,
        // 2026-10-21: the Node side asks "is this tab done?". A page whose
        // session has not been restored yet (the page is mid-reload) is NOT
        // the user pressing Done.
        hasSession: !!session,
        url: location.href,
        count: actions.length,
        actions: actions,
      };
    },

    stop: function () {
      running = false;
      phase = 'done';
      clearPersistedState();
      removePanel();
      return { ok: true, cancelled: false, tabId: tabId, count: actions.length, actions: actions };
    },

    cancel: function () {
      running = false;
      clearPersistedState();
      removePanel();
      return { ok: true, cancelled: true, tabId: tabId };
    },

    markWaitDone: function () {
      markBehaviorProgress();
      return { ok: true };
    },
  };

  // A page came back and there is a session waiting for it: take it over
  // instead of starting from scratch. The user keeps their checklist, their
  // phase and every action they had already recorded.
  //
  // 2026-10-21 (the two GNB recordings that died on the reload): the session
  // is restored BEFORE the API is published, so the Node side can never catch
  // a moment where "the recorder exists but it is not running" and conclude
  // that the user pressed Done - which killed the recording and wiped the
  // panel. The PANEL is drawn a moment later: at document-start the page has
  // no body to hang it on and the append threw, which is exactly why the
  // panel vanished on every reload.
  try {
    var saved = JSON.parse(sessionStorage.getItem(PERSIST_KEY) || 'null');
    if (saved && saved.session) {
      session = saved.session;
      actions = saved.actions || [];
      phase = saved.phase || 'setup';
      tabId = saved.tabId || tabId;
      seq = saved.seq || 0;
      lastActionAt = saved.lastActionAt || Date.now();
      running = true;
      installListeners();
      var drawRestoredPanel = function () { try { buildPanel(); } catch (_) { } };
      if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', drawRestoredPanel);
      } else {
        drawRestoredPanel();
      }
      say('restored the recording after a page load - ' + actions.length + ' action(s) kept, phase=' + phase + '.');
    }
  } catch (_) { }

  window.__mstRecorder = api;

  say('loaded (version ' + api.version + '). Waiting for start().');
})();
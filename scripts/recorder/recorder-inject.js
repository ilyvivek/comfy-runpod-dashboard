// ==UserScript==
// COMFY DASHBOARD RECORDER - injected shim v2
//
// Watches clicks, typing, key presses, and scrolling on any webpage without
// clicking anything itself.
// ==/UserScript==

(function () {
  'use strict';

  if (window.__mstRecorder) return;

  var HOST_ATTR = 'data-mst-recorder';
  var MAX_OUTER_HTML = 4000;
  var MAX_ANCESTOR_HTML = 1200;
  var MAX_ANCESTORS = 6;
  var LONG_TEXT_THRESHOLD = 200;
  var PAGE_SNAPSHOT_CAP = 120;
  var PERSIST_KEY = 'crdRecorderSession';
  var listenersInstalled = false;

  var actions = [];
  var running = false;
  var session = null;
  var tabId = '(unknown tab)';
  var phase = 'setup';
  var lastActionAt = 0;
  var seq = 0;
  var panelPos = null;

  function say(msg) {
    try { console.log('[Comfy Dashboard Recorder] ' + msg); } catch (_) { }
  }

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
      var titleEl = el.querySelector ? el.querySelector('.title, [data-test-id="model-name"]') : null;
      if (titleEl && titleEl.textContent) {
        var t = stripLigatures(titleEl.textContent);
        if (t) return t.slice(0, 80);
      }
      var txt = stripLigatures(el.textContent || '');
      if (txt) return txt.slice(0, 80);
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
          label: clean(accessibleName(n), 60),
          viaShadowHost: pierced,
          outerHTML: safeHtml(n, MAX_ANCESTOR_HTML),
        });
        n = upOne(n);
      }
    } catch (_) { }
    return out;
  }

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
      var parent = upOne(el);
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
      svgHint: (function () {
        try {
          var tag = el.tagName ? el.tagName.toLowerCase() : '';
          if (['svg', 'circle', 'path', 'rect', 'line', 'g', 'polyline', 'polygon'].indexOf(tag) === -1) return null;
          return clean((el.getAttribute && (el.getAttribute('stroke') || el.getAttribute('fill') || el.getAttribute('class') || el.getAttribute('d') || el.getAttribute('viewBox'))) || '', 120);
        } catch (_) { return null; }
      })(),
      ancestors: ancestorChain(el),
      clickableAncestor: nearestInteractiveAncestor(el),
      listContext: listContext(el),
      shadowHosts: shadowHostChain(el),
      siblings: siblingLabels(el),
      indexAmongSiblings: indexAmongSiblings(el),
      intent: deriveIntent(el),
    };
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
      click: (extra && extra.click) || null,
      pageBefore: (extra && extra.pageBefore) || null,
      pageAfter: null,
      intentVerified: null,
      note: (extra && extra.note) || '',
    };
    actions.push(rec);
    persistState();

    if (rec.target && rec.target.rect) avoidRect(rec.target.rect);
    refreshPanel();

    return settleThenObserve(rec);
  }

  function settleThenObserve(rec) {
    return waitForQuiet(450, 6000).then(function () {
      var after = pageSnapshot();
      rec.pageAfter = after;
      rec.pageChanged = !!(rec.pageBefore && after.signature !== rec.pageBefore.signature);
      rec.intentVerified = { checked: false, note: 'standalone recorder mode' };
      return rec;
    });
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
      clearTimeout(typedBuffers[key].timer);
      typedBuffers[key].timer = setTimeout(function () {
        var buf = typedBuffers[key];
        if (!buf) return;
        var value = String(readValue(buf.el) || '');
        var payload;
        if (value.length > LONG_TEXT_THRESHOLD) {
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

    document.addEventListener('keydown', function (e) {
      if (!running || insideRecorder(e.target)) return;
      var inField = e.target && (('value' in e.target) || e.target.isContentEditable);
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
      markBehaviorProgress();
      recordAction('pressKey', e.target && e.target.nodeType === 1 ? e.target : null, {
        pageBefore: pageSnapshot(),
        key: keyInfo,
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

  var host = null;
  var root = null;
  var ui = {};
  var expanded = true;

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

  function avoidRect(rect) {
    if (!expanded || !host) return;
    try {
      var hr = host.getBoundingClientRect();
      if (hr.width === 0) return;
      var overlaps = !(rect.x + rect.w < hr.left || rect.x > hr.right || rect.y + rect.h < hr.top || rect.y > hr.bottom);
      if (!overlaps) return;
      setExpanded(false);
    } catch (_) { }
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
      'h4{margin:0 0 2px;font-size:13px;font-weight:600;cursor:grab;touch-action:none;user-select:none;-webkit-user-select:none;}',
      'h4:active{cursor:grabbing;}',
      '.sub{margin:0 0 8px;font-size:11px;opacity:.7;}',
      '.phase{display:inline-block;font-size:10px;letter-spacing:.6px;text-transform:uppercase;',
      'padding:2px 7px;border-radius:8px;margin:0 6px 8px 0;border:1px solid rgba(255,255,255,.2);}',
      '.phase.setup{color:#c9c9d2;border-color:rgba(255,255,255,.2);}',
      '.phase.record{color:#0b0;background:rgba(0,200,120,.18);border-color:rgba(0,200,120,.5);}',
      'ol{margin:0;padding-left:18px;max-height:240px;overflow:auto;}',
      'li{margin:0 0 6px;font-size:12px;white-space:normal;overflow-wrap:anywhere;word-break:break-word;}',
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
    ].join('');

    var wrap = document.createElement('div');
    wrap.className = 'wrap';

    var title = document.createElement('h4');
    title.textContent = 'Comfy Dashboard Recorder  ·  drag me';
    title.title = 'Drag this panel anywhere. It remembers where you put it.';
    wrap.appendChild(title);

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
      panelPos = { x: x, y: y };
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
        try { sessionStorage.setItem('crdRecorderPanel', JSON.stringify(panelPos)); } catch (_) { }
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

    try {
      var saved = JSON.parse(sessionStorage.getItem('crdRecorderPanel') || 'null');
      if (saved && typeof saved.x === 'number' && typeof saved.y === 'number') {
        panelPos = saved;
        host.style.left = Math.max(0, saved.x) + 'px';
        host.style.top = Math.max(0, saved.y) + 'px';
      }
    } catch (_) { }
    refreshPanel();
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
    if (session && session.steps) {
      session.steps.forEach(function (s) {
        var li = document.createElement('li');
        li.textContent = s.instruction || s.short || '';
        if (s.instruction) li.title = s.instruction;
        if (s.tab && s.tab !== tabId) {
          li.className = 'othertab';
          var t = document.createElement('span');
          t.className = 'tabtag';
          t.textContent = '  [' + s.tab + ']';
          li.appendChild(t);
        }
        ui.list.appendChild(li);
      });
    }

    ui.out.textContent = 'Captured ' + actions.length + ' action(s) on this tab.';
    ui.recBtn.style.display = phase === 'setup' ? '' : 'none';
    ui.note.textContent = 'Drag the title to move it · it shrinks out of the way';
    ui.count.textContent = '';
    ui.miniText.textContent = (phase === 'record' ? 'REC ' : 'setup ') + tabId + ' · ' + actions.length;
    ui.dot.className = 'dot' + (phase === 'record' ? ' rec' : '');
  }

  function removePanel() {
    if (host && host.parentNode) host.parentNode.removeChild(host);
    host = null; root = null; ui = {};
  }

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
      phase = (cfg && cfg.startInSetup) ? 'setup' : 'record';
      lastActionAt = Date.now();
      running = true;
      persistState();
      buildPanel();
      installListeners();
      refreshPanel();
      say('tab "' + tabId + '" is recording (session "' + (session && session.label) + '", phase=' + phase + ').');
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
        hasSession: !!session,
        url: location.href,
        count: actions.length,
        actions: actions,
      };
    },

    reseed: function (cfg) {
      var c = cfg || {};
      if (c.session) session = c.session;
      if (c.tab && c.tab.id) tabId = c.tab.id;
      if (Array.isArray(c.actions)) actions = c.actions;
      if (c.phase) phase = c.phase;
      if (typeof c.seq === 'number') seq = c.seq;
      lastActionAt = c.lastActionAt || lastActionAt || Date.now();
      running = true;
      installListeners();
      buildPanel();
      refreshPanel();
      persistState();
      say('re-seeded the recording after a page load - ' + actions.length + ' action(s) kept, phase=' + phase + '.');
      return { ok: true, count: actions.length, phase: phase };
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

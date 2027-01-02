/* UI INTERACTION TRACKING (2026-12-17, "log everything" mandate).
 *
 * A self-contained module: it records every click, shortcut, change, popup
 * open/close, view switch, window resize/focus and viewer wheel-zoom as a
 * plain-English line, batches them, and POSTs them to /api/log/ui-events so
 * they land in dashboard.log tagged [UI]. It NEVER records typed text: text
 * boxes log only their name and length, and secret-looking boxes log nothing
 * but "(hidden)". Every handler is wrapped in try/catch — a tracking failure
 * must never break a click.
 */
(function () {
    "use strict";
    try {
        if (window.__uiTracking) return;

        const queue = [];
        let dropped = 0;
        const QUEUE_MAX = 1000;

        function note(msg) {
            try {
                if (!msg) return;
                queue.push({ t: new Date().toISOString(), msg: String(msg).slice(0, 1900) });
                if (queue.length > QUEUE_MAX) { queue.shift(); dropped++; }
            } catch (e) { /* never break the app */ }
        }

        function flush(useBeacon) {
            try {
                if (dropped > 0) {
                    queue.unshift({ t: new Date().toISOString(), msg: `(${dropped} interaction note(s) were dropped because the queue was full.)` });
                    dropped = 0;
                }
                if (!queue.length) return;
                const batch = queue.splice(0, 200);
                const body = JSON.stringify({ events: batch, source: "app" });
                if (useBeacon && navigator.sendBeacon) {
                    navigator.sendBeacon("/api/log/ui-events", new Blob([body], { type: "application/json" }));
                    if (queue.length) flush(true);
                    return;
                }
                fetch("/api/log/ui-events", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body,
                    keepalive: true,
                }).catch(() => {
                    if (queue.length < 500) queue.unshift(...batch);
                });
            } catch (e) { /* ignore */ }
        }

        setInterval(() => { if (!document.hidden && queue.length) flush(false); }, 5000);
        window.addEventListener("pagehide", () => flush(true));
        window.addEventListener("beforeunload", () => flush(true));

        window.addEventListener("error", (ev) => {
            try {
                const msg = clean(ev && ev.message ? ev.message : "Unknown error", 240);
                const rawFile = (ev && ev.filename) ? String(ev.filename) : "";
                const file = rawFile ? rawFile.split(/[\\/]/).pop() : "unknown";
                const line = (ev && ev.lineno) || 0;
                const col = (ev && ev.colno) || 0;
                note(`[UI-ERROR] ${msg} (${file}:${line}:${col}, view=${currentView()})`);
                flush(false);
            } catch (e) { /* never break the app */ }
        });

        window.addEventListener("unhandledrejection", (ev) => {
            try {
                const r = ev ? ev.reason : null;
                const raw = (r && typeof r === "object" && r.message) ? r.message : String(r ?? "Unknown rejection");
                const msg = clean(raw, 240);
                note(`[UI-ERROR] Unhandled promise rejection: ${msg} (view=${currentView()})`);
                flush(false);
            } catch (e) { /* never break the app */ }
        });

        // ------------------------------------------------------------ helpers
        function currentView() {
            try {
                const v = document.querySelector(".views .view.active");
                return (v && v.dataset.view) || "unknown";
            } catch (e) { return "unknown"; }
        }
        function clean(s, n) {
            return String(s == null ? "" : s).replace(/\s+/g, " ").trim().slice(0, n || 60);
        }
        const SECRET_RE = /key|token|secret|password|api/i;
        function isSecret(el) {
            return (el.type === "password") || SECRET_RE.test(el.id || "") || SECRET_RE.test(el.name || "");
        }
        function isTextField(el) {
            if (!el || el.nodeType !== 1) return false;
            const tag = el.tagName;
            if (tag === "TEXTAREA" || tag === "SELECT") return true;
            if (el.isContentEditable) return true;
            if (tag === "INPUT") {
                const t = (el.type || "text").toLowerCase();
                return !["checkbox", "radio", "range", "button", "submit", "reset", "file", "image", "color"].includes(t);
            }
            return false;
        }
        function labelOf(el) {
            try {
                if (!el) return "";
                if (el.labels && el.labels.length) { const t = clean(el.labels[0].textContent); if (t) return t; }
                const direct = el.getAttribute && (el.getAttribute("aria-label") || el.getAttribute("title") || el.getAttribute("alt") || el.getAttribute("placeholder"));
                if (direct) return clean(direct);
                if (el.tagName === "INPUT" && /^(button|submit|reset)$/i.test(el.type)) return clean(el.value);
                const txt = clean(el.textContent);
                if (txt) return txt;
                const img = el.querySelector && el.querySelector("img[alt],[title]");
                if (img) return clean(img.getAttribute("alt") || img.getAttribute("title"));
            } catch (e) { /* ignore */ }
            return "";
        }
        function viewerFile() {
            try {
                const ov = document.getElementById("viewer-overlay");
                if (ov && !ov.hidden) {
                    const f = document.getElementById("viewer-filename");
                    return clean(f && f.textContent, 120);
                }
            } catch (e) { /* ignore */ }
            return "";
        }
        function tileFile(el) {
            try {
                const tile = el.closest && el.closest(".gallery-item");
                if (!tile) return "";
                const m = tile.querySelector("img[alt],video[title]");
                return clean(m && (m.getAttribute("alt") || m.getAttribute("title")), 120);
            } catch (e) { return ""; }
        }
        function describe(target) {
            const el = target && target.closest
                ? target.closest("button,a,[role=button],label,.gallery-item,.gallery-tab,input,select,textarea,[data-view],[id]")
                : null;
            if (!el) return null;
            const label = labelOf(el);
            const id = el.id || "";
            let s = label ? `"${label}"` : (id ? `the ${id} area` : `a <${el.tagName.toLowerCase()}>`);
            if (id && label) s += ` (id ${id})`;
            const tile = tileFile(el);
            const vf = viewerFile();
            if (tile) s += ` on gallery picture ${tile}`;
            else if (vf) s += ` while viewing ${vf}`;
            return s;
        }
        function keyName(e) {
            let k = e.key === " " ? "Space" : e.key;
            if (k && k.length === 1) k = k.toUpperCase();
            const parts = [];
            if (e.ctrlKey) parts.push("Ctrl");
            if (e.altKey) parts.push("Alt");
            if (e.metaKey) parts.push("Meta");
            if (e.shiftKey && (parts.length || k.length > 1)) parts.push("Shift");
            parts.push(k);
            return parts.join("+");
        }

        // ------------------------------------------------------- click family
        const CLICK_VERB = { click: "Clicked", contextmenu: "Right-clicked", dblclick: "Double-clicked", auxclick: "Middle-clicked" };
        function onClickish(e) {
            try {
                if (e.isTrusted === false) return;   // programmatic / label-forwarded clicks are not the user
                const t = e.target;
                if (t && t.closest) {
                    const inp = t.closest("input,select");
                    // Their own "change" lines describe the new state; skip the click.
                    if (inp && /^(checkbox|radio|range|file)$/i.test(inp.type || inp.tagName) && e.type === "click") return;
                    if (inp && inp.tagName === "SELECT" && e.type === "click") return;
                }
                const d = describe(t);
                if (!d) return;
                note(`${CLICK_VERB[e.type] || e.type} ${d} in the ${currentView()} view.`);
            } catch (err) { /* ignore */ }
        }
        for (const ev of ["click", "contextmenu", "dblclick", "auxclick"]) document.addEventListener(ev, onClickish, true);

        // ----------------------------------------------------------- changes
        document.addEventListener("change", (e) => {
            try {
                const el = e.target;
                if (!el || !el.tagName) return;
                const name = labelOf(el) || el.id || el.name || el.tagName.toLowerCase();
                const where = `in the ${currentView()} view`;
                const tag = el.tagName;
                const type = (el.type || "").toLowerCase();
                if (tag === "INPUT" && type === "checkbox") {
                    note(`Turned "${name}" ${el.checked ? "on" : "off"} (id ${el.id || "-"}) ${where}.`);
                } else if (tag === "INPUT" && type === "radio") {
                    note(`Chose option "${name}" (id ${el.id || "-"}, group ${el.name || "-"}) ${where}.`);
                } else if (tag === "SELECT") {
                    const opt = el.options && el.options[el.selectedIndex];
                    note(`Picked "${clean(opt ? opt.text : el.value)}" in the "${name}" dropdown (id ${el.id || "-"}) ${where}.`);
                } else if (tag === "INPUT" && type === "range") {
                    note(`Moved the "${name}" slider (id ${el.id || "-"}) to ${el.value} ${where}.`);
                } else if (tag === "INPUT" && type === "file") {
                    const names = Array.from(el.files || []).map((f) => clean(f.name, 80)).join(", ");
                    note(`Chose ${(el.files || []).length} file(s) in "${name}" (id ${el.id || "-"}): ${names} ${where}.`);
                } else if (isTextField(el)) {
                    if (isSecret(el)) note(`Typed in the ${el.id || el.name || "secret"} box (hidden) ${where}.`);
                    else note(`Edited the "${name}" box (id ${el.id || "-"}, ${String(el.value || "").length} characters) ${where}.`);
                }
            } catch (err) { /* ignore */ }
        }, true);

        // --------------------------------------------------------- shortcuts
        document.addEventListener("keydown", (e) => {
            try {
                if (e.repeat) return;
                const k = e.key;
                if (["Control", "Alt", "Shift", "Meta", "AltGraph", "CapsLock"].includes(k)) return;
                const inText = isTextField(document.activeElement);
                const mod = e.ctrlKey || e.altKey || e.metaKey;
                let log = false;
                if (mod) log = true;
                else if (k === "Escape") log = true;
                else if (k === "Enter") log = !(document.activeElement && document.activeElement.tagName === "TEXTAREA");
                else if (!inText && (/^Arrow/.test(k) || k === "Delete" || k === "Backspace" || /^F\d{1,2}$/.test(k) || k === "Home" || k === "End" || k === "PageUp" || k === "PageDown" || k === "Tab")) log = true;
                if (!log) return;
                const vf = viewerFile();
                note(`Pressed ${keyName(e)} in the ${currentView()} view${vf ? " while viewing " + vf : ""}${inText ? " (typing in a box)" : ""}.`);
            } catch (err) { /* ignore */ }
        }, true);

        // ------------------------------------------- window resize/focus/wheel
        let resizeTimer = null;
        window.addEventListener("resize", () => {
            try {
                clearTimeout(resizeTimer);
                resizeTimer = setTimeout(() => {
                    note(`Window resized to ${window.innerWidth} x ${window.innerHeight} pixels (screen scale ${window.devicePixelRatio || 1}).`);
                }, 1000);
            } catch (e) { /* ignore */ }
        });
        window.addEventListener("focus", () => note("The app window gained focus."));
        window.addEventListener("blur", () => note("The app window lost focus."));

        let wheelTimer = null, wheelCount = 0, wheelSum = 0;
        document.addEventListener("wheel", (e) => {
            try {
                const ov = document.getElementById("viewer-overlay");
                if (!ov || ov.hidden || !ov.contains(e.target)) return;
                wheelCount++; wheelSum += e.deltaY;
                clearTimeout(wheelTimer);
                wheelTimer = setTimeout(() => {
                    note(`Scrolled the mouse wheel over the viewer ${wheelCount} time(s) (${wheelSum < 0 ? "zoom in" : "zoom out"}, total ${Math.round(wheelSum)}) while viewing ${viewerFile()}.`);
                    wheelCount = 0; wheelSum = 0;
                }, 500);
            } catch (err) { /* ignore */ }
        }, { capture: true, passive: true });

        // ------------------------------------ popups, drawers and view changes
        const CAND_RE = /modal|overlay|drawer|popup|viewer|panel/i;
        const ID_RE = /-(modal|overlay|drawer|panel)$/i;
        const lastState = new WeakMap();
        function isCandidate(el) {
            if (!el || el.nodeType !== 1) return false;
            const cls = (el.getAttribute && el.getAttribute("class")) || "";
            if (/(^|\s)(view|views)(\s|$)/.test(cls)) return false;
            return CAND_RE.test(cls) || ID_RE.test(el.id || "");
        }
        function popupName(el) {
            if (el.id) return el.id;
            const m = ((el.getAttribute("class") || "").split(/\s+/)).find((c) => CAND_RE.test(c));
            return m || el.tagName.toLowerCase();
        }
        function isOpen(el) {
            try {
                if (el.hidden) return false;
                if (el.classList.contains("open")) { el._utOpenSeen = true; return true; }
                if (el._utOpenSeen) return false;
                if (!el.isConnected || el.getClientRects().length === 0) return false;
                return getComputedStyle(el).visibility !== "hidden";
            } catch (e) { return false; }
        }
        const pending = new Set();
        let pendTimer = null;
        function processPending() {
            pendTimer = null;
            const els = Array.from(pending);
            pending.clear();
            for (const el of els) {
                try {
                    if (!isCandidate(el)) continue;
                    const now = isOpen(el);
                    const was = lastState.get(el);
                    lastState.set(el, now);
                    if (was === undefined) { if (now) note(`Opened the ${popupName(el)} popup (${currentView()} view).`); continue; }
                    if (was !== now) note(`${now ? "Opened" : "Closed"} the ${popupName(el)} popup (${currentView()} view).`);
                } catch (e) { /* ignore */ }
            }
        }
        function startObserver() {
            try {
                for (const el of document.querySelectorAll("[class],[id]")) {
                    if (isCandidate(el)) lastState.set(el, isOpen(el));
                }
                const mo = new MutationObserver((muts) => {
                    try {
                        for (const m of muts) {
                            const t = m.target;
                            if (m.type === "attributes") {
                                if (t.classList && t.classList.contains("view") && m.attributeName === "class") {
                                    if (t.classList.contains("active") && t.dataset) note(`The ${t.dataset.view || t.id} view became active.`);
                                    continue;
                                }
                                if (isCandidate(t)) pending.add(t);
                            } else if (m.type === "childList") {
                                for (const n of m.addedNodes) if (n.nodeType === 1 && isCandidate(n)) pending.add(n);
                                for (const n of m.removedNodes) {
                                    if (n.nodeType === 1 && isCandidate(n) && lastState.get(n)) {
                                        lastState.set(n, false);
                                        note(`Closed the ${popupName(n)} popup (removed, ${currentView()} view).`);
                                    }
                                }
                            }
                        }
                        if (pending.size && !pendTimer) pendTimer = setTimeout(processPending, 60);
                    } catch (e) { /* ignore */ }
                });
                mo.observe(document.documentElement, { subtree: true, attributes: true, attributeFilter: ["hidden", "class"], childList: true });
            } catch (e) { /* ignore */ }
        }
        if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", startObserver);
        else startObserver();

        window.__uiTracking = { note, flush };
        note(`Interaction tracking started (window ${window.innerWidth} x ${window.innerHeight}, scale ${window.devicePixelRatio || 1}).`);
    } catch (e) { /* tracking must never break the app */ }
})();

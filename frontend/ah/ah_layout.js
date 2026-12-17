/* AFTER HOURS resizable panels (2026-12-17). Generic: it works on any ordered list of
 * panels inside one container. Every panel has its own left and right edge, each one
 * draggable on its own (so empty space can be left between panels). Hovering an edge
 * shows a thin accent line; double-click closes the gap to the neighbour. Panels never
 * overlap and keep a minimum width. The layout is saved per screen size
 * (screen.width x screen.height) in localStorage as fractions of the container width.
 * The panels read their position from the CSS variables --ah-l / --ah-w, and ah.css reads
 * those only under html.ah, so the Classic look is unaffected.
 * Logs: "[Shell] [Layout] ..." (one line per finished drag).
 */
(function () {
    "use strict";
    const AH = window.AH;
    if (!AH || window.__ahLayout) return;
    window.__ahLayout = true;
    const html = document.documentElement;
    const $ = (id) => document.getElementById(id);
    const llog = (m, l) => AH.log("[Layout] " + m, l);

    const GAP_DEFAULT = 14;     // gap a double-click closes down to
    const GAP_MIN = 8;          // panels never come closer than this
    const CONFIG = {
        container: "view-chat",
        panels: [
            { id: "chat-gen-panel", name: "Current generations", min: 240 },
            { id: "assistant-panel", name: "AI agent chat", min: 360 },
            { id: "chat-queue-panel", name: "Queue", min: 240 },
        ],
        defaults: [0.29, 0.45, 0.26],   // share of the usable width
    };

    let box = null, panels = [], handles = [], frac = null, dragging = -1, raf = 0;
    const key = () => `ahLayout:${window.screen.width}x${window.screen.height}`;
    const cw = () => (box ? box.clientWidth : 0);

    function defaultEdges(W) {
        const usable = W - 2 * GAP_DEFAULT;
        const w = CONFIG.defaults.map((f) => Math.round(usable * f));
        const e = [0, w[0]];
        e.push(e[1] + GAP_DEFAULT, e[1] + GAP_DEFAULT + w[1]);
        e.push(e[3] + GAP_DEFAULT, W);
        return e;
    }
    function minOf(k) { return CONFIG.panels[k >> 1].min; }
    function lo(E, k, W) { if (k === 0) return 0; return k % 2 ? E[k - 1] + minOf(k) : E[k - 1] + GAP_MIN; }
    function hi(E, k, W) { if (k === 5) return W; return k % 2 ? E[k + 1] - GAP_MIN : E[k + 1] - minOf(k); }
    function clampEdge(E, k, v, W) { return Math.round(Math.max(lo(E, k, W), Math.min(hi(E, k, W), v))); }
    // make a whole edge list valid (used after a window resize or a stale save)
    function normalise(E, W) {
        const out = E.slice();
        // if the window is too narrow for the minimum widths, fall back to the default shape
        const need = CONFIG.panels.reduce((a, p) => a + p.min, 0) + 2 * GAP_MIN;
        if (W < need) return defaultEdges(W);
        for (let k = 0; k < 6; k++) out[k] = Math.max(out[k], lo(out, k, W));
        for (let k = 5; k >= 0; k--) out[k] = Math.min(out[k], hi(out, k, W));
        for (let k = 0; k < 6; k++) out[k] = Math.max(out[k], lo(out, k, W));
        return out;
    }
    function edges() {
        const W = cw();
        if (!W) return null;
        const E = frac ? frac.map((f) => Math.round(f * W)) : defaultEdges(W);
        return normalise(E, W);
    }

    function apply() {
        raf = 0;
        if (!box) return;
        const W = cw();
        if (!W) return;
        const E = edges();
        panels.forEach((p, i) => {
            if (!p) return;
            p.style.setProperty("--ah-l", E[2 * i] + "px");
            p.style.setProperty("--ah-w", (E[2 * i + 1] - E[2 * i]) + "px");
        });
        const stray = $("chat-stray-panel");
        if (stray) { stray.style.setProperty("--ah-l3", E[4] + "px"); stray.style.setProperty("--ah-w3", (E[5] - E[4]) + "px"); }
        handles.forEach((h, k) => { h.style.left = Math.max(7, Math.min(W - 7, E[k])) + "px"; });
    }
    function schedule() { if (!raf) raf = requestAnimationFrame(apply); }
    function save(E) {
        const W = cw();
        frac = E.map((v) => v / W);
        try { localStorage.setItem(key(), JSON.stringify(frac)); } catch (e) { /* ignore */ }
    }
    function describe(E) {
        return CONFIG.panels.map((p, i) => `${p.name} ${E[2 * i + 1] - E[2 * i]} px`).join(", ") +
            `; gaps ${E[2] - E[1]} px and ${E[4] - E[3]} px; left margin ${E[0]} px, right margin ${cw() - E[5]} px`;
    }
    function animateOnce() {
        html.classList.add("ah-animate-layout");
        clearTimeout(animateOnce.t);
        animateOnce.t = setTimeout(() => html.classList.remove("ah-animate-layout"), 380);
    }

    function onDown(k, ev) {
        if (ev.button !== 0) return;
        ev.preventDefault();
        const h = handles[k];
        const W = cw();
        const E0 = edges();
        const x0 = ev.clientX;
        dragging = k;
        html.classList.add("ah-dragging");
        html.classList.remove("ah-animate-layout");
        h.classList.add("on");
        try { h.setPointerCapture(ev.pointerId); } catch (e) { /* ignore */ }
        let last = E0;
        const move = (e) => {
            const E = E0.slice();
            E[k] = clampEdge(E0, k, E0[k] + (e.clientX - x0), W);
            last = E;
            save(E);
            apply();
        };
        const up = () => {
            h.removeEventListener("pointermove", move);
            h.removeEventListener("pointerup", up);
            h.removeEventListener("pointercancel", up);
            h.classList.remove("on");
            html.classList.remove("ah-dragging");
            dragging = -1;
            if (last !== E0) llog(`Panel edge ${k + 1} of 6 dragged. Final layout: ${describe(last)}.`);
        };
        h.addEventListener("pointermove", move);
        h.addEventListener("pointerup", up);
        h.addEventListener("pointercancel", up);
    }
    function onDbl(k) {
        const W = cw();
        const E = edges();
        const want = k === 0 ? 0 : k === 5 ? W : k % 2 ? E[k + 1] - GAP_DEFAULT : E[k - 1] + GAP_DEFAULT;
        E[k] = clampEdge(E, k, want, W);
        animateOnce();
        save(E);
        apply();
        llog(`Panel edge ${k + 1} of 6 snapped to close the gap. Final layout: ${describe(E)}.`);
    }
    function reset(by) {
        try { localStorage.removeItem(key()); } catch (e) { /* ignore */ }
        frac = null;
        animateOnce();
        apply();
        llog(`Panel layout reset to the default${by ? " via " + by : ""} (screen ${window.screen.width}x${window.screen.height}). Layout: ${describe(edges() || defaultEdges(cw()))}.`);
    }
    AH.resetLayout = reset;

    function init() {
        box = $(CONFIG.container);
        if (!box) return;
        panels = CONFIG.panels.map((p) => $(p.id));
        try { const s = JSON.parse(localStorage.getItem(key()) || "null"); if (Array.isArray(s) && s.length === 6 && s.every((v) => typeof v === "number" && isFinite(v))) frac = s; } catch (e) { /* ignore */ }
        for (let k = 0; k < 6; k++) {
            const h = document.createElement("div");
            const p = CONFIG.panels[k >> 1];
            h.className = "ah-hdl";
            h.id = `ah-hdl-${k}`;
            h.setAttribute("role", "separator");
            h.setAttribute("aria-orientation", "vertical");
            h.setAttribute("aria-label", `Resize the ${k % 2 ? "right" : "left"} edge of ${p.name}`);
            h.setAttribute("data-tip", "Drag to resize \u00b7 double-click to close the gap");
            h.innerHTML = "<span></span>";
            h.addEventListener("pointerdown", (ev) => onDown(k, ev));
            h.addEventListener("dblclick", () => onDbl(k));
            box.appendChild(h);
            handles.push(h);
        }
        apply();
        if (window.ResizeObserver) new ResizeObserver(schedule).observe(box);
        window.addEventListener("resize", schedule);
        window.addEventListener("ah-look", schedule);
        AH.addSource(() => [{ group: "Look and layout", label: "Reset panel layout", hint: "layout", kw: "reset panels resize layout columns default", run: () => reset("the command bar") }]);
        llog(`Panel layout ready for screen ${window.screen.width}x${window.screen.height} (${frac ? "saved layout restored" : "default layout"}): ${describe(edges() || defaultEdges(cw() || 1))}.`);
    }
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();

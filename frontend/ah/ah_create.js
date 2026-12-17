/* ============================================================
   AFTER HOURS Phase 2 — Create view (2026-12-17)
   Builds the 3-panel Create workspace under `html.ah`:
     1. Sessions rail (#ah-sessions-panel) — date-grouped, search, autoname, collapsible slim rail
     2. Chat panel (#assistant-panel) — session title header, character "@" picker, polished bubbles
     3. Outputs panel (#ah-outputs-panel) — provider-tailored pod card, 7-stage timeline,
        Experiment grid + bottom feedback bar, Compare A/B modal, Drag-and-drop modal,
        desktop notifications & taskbar progress.
   100% non-destructive: Classic mode is completely unaffected when `html.ah` is removed.
   Logs through window.AH.log("[Create] ...").
   ============================================================ */
(function () {
    "use strict";
    const AH = window.AH;
    if (!AH || window.__ahCreate) return;
    window.__ahCreate = true;

    const html = document.documentElement;
    const $ = (id) => document.getElementById(id);
    const clog = (msg, lvl) => AH.log("[Create] " + msg, lvl);

    // ------------------------------------------------------------------ Icons
    const ICONS = {
        sidebar: '<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="3"/><line x1="9" y1="4" x2="9" y2="20"/></svg>',
        plus: '<svg viewBox="0 0 24 24"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>',
        search: '<svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/></svg>',
        flask: '<svg viewBox="0 0 24 24"><path d="M9 3h6M10 3v5.5L5.2 17.6A2 2 0 007 20.5h10a2 2 0 001.8-2.9L14 8.5V3"/><path d="M7.5 14.5h9"/></svg>',
        people: '<svg viewBox="0 0 24 24"><circle cx="12" cy="8" r="3.5"/><path d="M5.5 20a6.5 6.5 0 0113 0"/></svg>',
        send: '<svg viewBox="0 0 24 24"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>',
        close: '<svg viewBox="0 0 24 24"><line x1="6" y1="6" x2="18" y2="18"/><line x1="18" y1="6" x2="6" y2="18"/></svg>',
        down: '<svg viewBox="0 0 24 24"><polyline points="6 9 12 15 18 9"/></svg>',
    };

    // ------------------------------------------------------------------ State
    const S = {
        sessions: [],
        groups: [],
        activeId: "",
        railOpen: localStorage.getItem("ahRailOpen") !== "0",
        searchQuery: "",
        expOverride: null, // null = follow session/queue; boolean = manual override
        podStatus: null,
        liveDownloads: { active: [], done: [], failed: [] },
        queueJobs: [],
        autoTerminate: true,
        experiments: [],
        characters: [],
        expandedCards: {},
        expRatings: {}, // id -> 1..5
        expNotes: {},   // id -> string
        expPinned: [],  // up to 2 ids
        expGeneralNote: "",
        compareOpen: false,
        compareMode: "side", // side | swipe | flicker
        compareSyncZoom: true,
        compareZoom: 1,
        comparePan: { x: 0, y: 0 },
        compareSwipePct: 50,
        compareFlickerIdx: 0,
        dropFile: null,
        dropUrl: "",
        dropDims: "",
        dropHasRecipe: false,
        dropMore: false,
        dropCharPick: false,
        notifEnabled: localStorage.getItem("ahNotif") !== "off",
        lastActiveJobsCount: 0,
        lastPodState: "",
        lastPodError: "",
        autonamedIds: new Set(),
        layoutFrac: null,
        draggingEdge: -1,
    };

    function esc(s) {
        return String(s == null ? "" : s)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    async function apiJson(url, opts) {
        const res = await fetch(url, opts);
        let data = null;
        try { data = await res.json(); } catch (e) { data = null; }
        if (!res.ok) {
            const detail = (data && (data.detail || data.error)) || `HTTP ${res.status}`;
            throw new Error(detail);
        }
        return data || {};
    }

    function fileToBase64(file) {
        return new Promise((resolve, reject) => {
            const r = new FileReader();
            r.onload = () => {
                const s = String(r.result || "");
                const i = s.indexOf(",");
                resolve(i >= 0 ? s.slice(i + 1) : s);
            };
            r.onerror = () => reject(new Error("Could not read file"));
            r.readAsDataURL(file);
        });
    }

    function isExpMode() {
        if (S.expOverride !== null) return !!S.expOverride;
        const cur = S.sessions.find((s) => s.id === S.activeId);
        if (cur && cur.is_experiment) return true;
        if (S.queueJobs.some((j) => j.source === "experiment" && (j.status === "pending" || j.status === "preparing" || j.status === "generating"))) {
            return true;
        }
        return false;
    }

    // ------------------------------------------------------------------ 6-Edge Resizable Layout
    const LAYOUT_MIN = [200, 360, 340];
    const LAYOUT_GAP = 14;
    const LAYOUT_GAP_MIN = 8;
    let createHandles = [];
    let layoutRaf = 0;

    function layoutKey() {
        return `ahCreateLayout:${window.screen.width}x${window.screen.height}`;
    }

    function defaultLayoutEdges(W) {
        const railW = Math.min(280, Math.max(240, Math.round(W * 0.165)));
        const chatW = Math.min(520, Math.max(380, Math.round(W * 0.275)));
        const e0 = 0;
        const e1 = railW;
        const e2 = e1 + LAYOUT_GAP;
        const e3 = e2 + chatW;
        const e4 = e3 + LAYOUT_GAP;
        const e5 = W;
        return [e0, e1, e2, e3, e4, e5];
    }

    function layoutLo(E, k) {
        if (k === 0) return 0;
        return k % 2 ? E[k - 1] + LAYOUT_MIN[k >> 1] : E[k - 1] + LAYOUT_GAP_MIN;
    }

    function layoutHi(E, k, W) {
        if (k === 5) return W;
        return k % 2 ? E[k + 1] - LAYOUT_GAP_MIN : E[k + 1] - LAYOUT_MIN[k >> 1];
    }

    function clampEdge(E, k, v, W) {
        return Math.round(Math.max(layoutLo(E, k), Math.min(layoutHi(E, k, W), v)));
    }

    function normaliseEdges(E, W) {
        const need = LAYOUT_MIN[0] + LAYOUT_MIN[1] + LAYOUT_MIN[2] + 2 * LAYOUT_GAP_MIN;
        if (W < need) return defaultLayoutEdges(W);
        const out = E.slice();
        for (let k = 0; k < 6; k++) out[k] = Math.max(out[k], layoutLo(out, k));
        for (let k = 5; k >= 0; k--) out[k] = Math.min(out[k], layoutHi(out, k, W));
        for (let k = 0; k < 6; k++) out[k] = Math.max(out[k], layoutLo(out, k));
        return out;
    }

    function getEdges() {
        const box = $("view-chat");
        const W = box ? box.clientWidth : 0;
        if (!W) return null;
        const base = S.layoutFrac ? S.layoutFrac.map((f) => Math.round(f * W)) : defaultLayoutEdges(W);
        return normaliseEdges(base, W);
    }

    function applyLayout() {
        layoutRaf = 0;
        if (!AH.isOn()) return;
        const box = $("view-chat");
        const W = box ? box.clientWidth : 0;
        if (!W) return;
        const E = getEdges();
        if (!E) return;

        const wide = W >= 900;
        const railShown = S.railOpen && wide && !isExpMode();
        const slimW = 68;
        const shift = railShown ? 0 : (E[0] + slimW) - E[1];
        const eff = [
            E[0],
            railShown ? E[1] : E[0] + slimW,
            E[2] + shift,
            E[3] + shift,
            E[4] + shift,
            E[5],
        ];

        const ses = $("ah-sessions-panel");
        const chat = $("assistant-panel");
        const out = $("ah-outputs-panel");
        if (ses) {
            ses.classList.toggle("collapsed", !railShown);
            ses.style.setProperty("--ah-create-l", eff[0] + "px");
            ses.style.setProperty("--ah-create-w", Math.max(slimW, eff[1] - eff[0]) + "px");
        }
        if (chat) {
            chat.style.setProperty("--ah-create-l", eff[2] + "px");
            chat.style.setProperty("--ah-create-w", Math.max(300, eff[3] - eff[2]) + "px");
        }
        const outW = Math.max(300, eff[5] - eff[4]);
        if (out) {
            out.style.setProperty("--ah-create-l", eff[4] + "px");
            out.style.setProperty("--ah-create-w", outW + "px");
            out.setAttribute("data-cols", wide && outW > 860 ? "2" : "1");
            out.setAttribute("data-tiny", wide && outW < 430 ? "1" : "0");
        }

        createHandles.forEach((h, k) => {
            const visible = railShown || k >= 2;
            h.style.display = visible && wide ? "flex" : "none";
            h.style.left = Math.max(7, Math.min(W - 7, eff[k])) + "px";
        });
    }

    function scheduleLayout() {
        if (!layoutRaf) layoutRaf = requestAnimationFrame(applyLayout);
    }

    function saveLayoutEdges(E) {
        const box = $("view-chat");
        const W = box ? box.clientWidth : 0;
        if (!W) return;
        S.layoutFrac = E.map((v) => v / W);
        try { localStorage.setItem(layoutKey(), JSON.stringify(S.layoutFrac)); } catch (e) { /* ignore */ }
    }

    function animateCreateLayout() {
        html.classList.add("ah-create-anim");
        clearTimeout(animateCreateLayout._t);
        animateCreateLayout._t = setTimeout(() => html.classList.remove("ah-create-anim"), 520);
    }

    function initCreateHandles() {
        const box = $("view-chat");
        if (!box || createHandles.length) return;
        try {
            const raw = JSON.parse(localStorage.getItem(layoutKey()) || "null");
            if (Array.isArray(raw) && raw.length === 6 && raw.every((v) => typeof v === "number" && isFinite(v))) {
                S.layoutFrac = raw;
            }
        } catch (e) { /* ignore */ }

        const names = ["Sessions", "AI agent chat", "Outputs"];
        for (let k = 0; k < 6; k++) {
            const h = document.createElement("div");
            h.className = "ah-create-hdl";
            h.id = `ah-create-hdl-${k}`;
            h.setAttribute("role", "separator");
            h.setAttribute("aria-orientation", "vertical");
            h.setAttribute("aria-label", `Resize ${k % 2 ? "right" : "left"} edge of ${names[k >> 1]}`);
            h.setAttribute("data-tip", "Drag to resize \u00b7 double-click to close the gap");
            h.innerHTML = "<span></span>";
            h.addEventListener("pointerdown", (ev) => {
                if (ev.button !== 0) return;
                ev.preventDefault();
                const W = box.clientWidth;
                const E0 = getEdges();
                if (!W || !E0) return;
                const x0 = ev.clientX;
                S.draggingEdge = k;
                html.classList.add("ah-dragging");
                h.classList.add("on");
                try { h.setPointerCapture(ev.pointerId); } catch (e) { /* ignore */ }
                let last = E0;
                const mv = (e) => {
                    const E = E0.slice();
                    E[k] = clampEdge(E0, k, E0[k] + (e.clientX - x0), W);
                    last = E;
                    saveLayoutEdges(E);
                    applyLayout();
                };
                const up = () => {
                    h.removeEventListener("pointermove", mv);
                    h.removeEventListener("pointerup", up);
                    h.removeEventListener("pointercancel", up);
                    h.classList.remove("on");
                    html.classList.remove("ah-dragging");
                    S.draggingEdge = -1;
                    if (last !== E0) clog(`Resized panel edge ${k + 1} of 6.`);
                };
                h.addEventListener("pointermove", mv);
                h.addEventListener("pointerup", up);
                h.addEventListener("pointercancel", up);
            });
            h.addEventListener("dblclick", () => {
                const W = box.clientWidth;
                const E = getEdges();
                if (!W || !E) return;
                const want = k === 0 ? 0 : k === 5 ? W : k % 2 ? E[k + 1] - LAYOUT_GAP : E[k - 1] + LAYOUT_GAP;
                E[k] = clampEdge(E, k, want, W);
                animateCreateLayout();
                saveLayoutEdges(E);
                applyLayout();
                clog(`Snapped panel edge ${k + 1} of 6.`);
            });
            box.appendChild(h);
            createHandles.push(h);
        }

        const prevReset = AH.resetLayout;
        AH.resetLayout = function (by) {
            try { localStorage.removeItem(layoutKey()); } catch (e) { /* ignore */ }
            S.layoutFrac = null;
            animateCreateLayout();
            applyLayout();
            if (typeof prevReset === "function") prevReset(by);
        };
    }

    // ------------------------------------------------------------------ Sessions API & Rail
    function currentSessionObj() {
        return S.sessions.find((s) => s.id === S.activeId) || S.sessions[0] || null;
    }

    function updateChatSessionHeader() {
        const cur = currentSessionObj();
        const titleEl = $("ah-session-title");
        const subEl = $("ah-session-sub");
        if (titleEl) titleEl.textContent = cur ? cur.title : "New session";
        if (subEl) {
            if (!cur) subEl.textContent = "Ready";
            else if (cur.named_by_ai) subEl.textContent = cur.is_experiment ? "Named by the AI · experiment · saved" : "Named by the AI · saved";
            else subEl.textContent = cur.is_experiment ? "Experiment session · click title to rename" : "Click title to rename · auto-names on first prompt";
        }
    }

    function renderSessionsRail() {
        const list = $("ah-ses-list");
        const slim = $("ah-ses-slim-dots");
        if (!list || !slim) return;

        const q = S.searchQuery.trim().toLowerCase();
        const groups = S.groups.length ? S.groups : [{ label: "Tonight", sessions: S.sessions }];
        const rowsHtml = [];
        for (const g of groups) {
            const matches = (g.sessions || []).filter((s) => !q || String(s.title || "").toLowerCase().includes(q));
            if (!matches.length) continue;
            rowsHtml.push(`<div class="ah-ses-group">${esc(g.label)}</div>`);
            for (const s of matches) {
                const isAct = s.id === S.activeId;
                const thumbs = (s.thumbs || []).slice(0, 3).map((u) =>
                    `<span class="ah-ses-thumb"><img class="ah-hid-img" src="${esc(u)}" alt="" loading="lazy"></span>`
                ).join("");
                const metaParts = [];
                if (s.image_count > 0) metaParts.push(String(s.image_count));
                if (s.cost_usd > 0) metaParts.push(`$${Number(s.cost_usd).toFixed(2)}`);
                const meta = metaParts.join(" · ") || (s.messages_count > 0 ? `${s.messages_count} msg` : "");
                rowsHtml.push(
                    `<button type="button" class="ah-ses-row${isAct ? " active" : ""}" data-ses-id="${esc(s.id)}">` +
                    `<span class="ah-ses-row-top">` +
                    (s.is_experiment ? `<span class="ah-ses-flask" title="Experiment">${ICONS.flask}</span>` : "") +
                    `<span class="ah-ses-name">${esc(s.title)}</span>` +
                    `<span class="ah-ses-del" data-ses-del="${esc(s.id)}" title="Delete session" role="button" tabindex="-1">✕</span>` +
                    `</span>` +
                    `<span class="ah-ses-row-bot">${thumbs}<span class="ah-ses-meta">${esc(meta)}</span></span>` +
                    `</button>`
                );
            }
        }
        if (!rowsHtml.length) {
            rowsHtml.push(`<div style="padding:18px 12px;font-size:12.5px;color:var(--dim);text-align:center">No matching sessions</div>`);
        }
        list.innerHTML = rowsHtml.join("");

        // Collapsed slim rail thumbnails (up to 7)
        slim.innerHTML = S.sessions.slice(0, 7).map((s) => {
            const isAct = s.id === S.activeId;
            const thumb = (s.thumbs && s.thumbs[0]) || "";
            return `<button type="button" class="ah-tile ah-ses-dot-tile${isAct ? " active" : ""}" data-ses-id="${esc(s.id)}" aria-label="${esc(s.title)}" data-tip="${esc(s.title)}">` +
                (thumb
                    ? `<img class="ah-hid-img" src="${esc(thumb)}" alt="" loading="lazy">`
                    : `<span class="ah-ses-dot-tile-empty">${esc((s.title || "S").slice(0, 2).toUpperCase())}</span>`) +
                `</button>`;
        }).join("");

        updateChatSessionHeader();
        applyLayout();
    }

    async function loadSessions() {
        try {
            const data = await apiJson("/api/sessions");
            S.sessions = Array.isArray(data.sessions) ? data.sessions : [];
            S.groups = Array.isArray(data.groups) ? data.groups : [];
            S.activeId = data.active_id || (S.sessions[0] && S.sessions[0].id) || "";
            renderSessionsRail();
        } catch (err) {
            clog("Could not load sessions: " + (err && err.message || err), "warn");
        }
    }

    function snapshotCurrentMessages() {
        const box = $("assistant-messages");
        if (!box) return [];
        const out = [];
        box.querySelectorAll(":scope > .msg-user, :scope > .msg-ai").forEach((el) => {
            const role = el.classList.contains("msg-user") ? "user" : "assistant";
            const text = (el.textContent || "").trim();
            if (text) out.push({ role, text: text.slice(0, 2000) });
        });
        return out.slice(-40);
    }

    function collectSessionThumbs() {
        const urls = [];
        const seen = new Set();
        document.querySelectorAll("#chat-gen-list .msg-image img, #assistant-messages .msg-image img").forEach((img) => {
            const src = img.getAttribute("src") || "";
            if (src && !seen.has(src) && urls.length < 4) {
                seen.add(src);
                urls.push(src);
            }
        });
        return urls;
    }

    async function syncActiveSessionSnapshot() {
        if (!S.activeId) return;
        const msgs = snapshotCurrentMessages();
        const thumbs = collectSessionThumbs();
        const pod = S.podStatus || window.__lastPodStatus || {};
        const payload = {
            messages: msgs,
            messages_count: msgs.length,
        };
        if (thumbs.length) {
            payload.thumbs = thumbs;
            payload.image_count = Math.max(thumbs.length, (currentSessionObj() && currentSessionObj().image_count) || 0);
        }
        if (pod && typeof pod.estimated_cost === "number" && pod.estimated_cost > 0) {
            payload.cost_usd = pod.estimated_cost;
        }
        try {
            await apiJson(`/api/sessions/${encodeURIComponent(S.activeId)}`, {
                method: "PATCH",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload),
            });
        } catch (e) { /* best-effort */ }
    }

    function restoreSessionMessages(msgs) {
        const box = $("assistant-messages");
        if (!box) return;
        box.innerHTML = "";
        if (!Array.isArray(msgs) || !msgs.length) {
            const empty = document.createElement("div");
            empty.className = "chat-empty";
            empty.id = "chat-empty";
            empty.innerHTML = '<span class="chat-empty-icon">✦</span><h3>Your AI agent is ready</h3><p>Ask about GPUs, models, prompts, settings, or costs — or just say what image you want and the agent will plan it, launch a pod, and generate it for you.</p>';
            box.appendChild(empty);
            return;
        }
        for (const m of msgs) {
            const div = document.createElement("div");
            div.className = m.role === "user" ? "msg msg-user" : "msg msg-ai";
            div.textContent = m.text || "";
            box.appendChild(div);
        }
        box.scrollTop = box.scrollHeight;
    }

    async function createNewSession(isExperiment = false) {
        try {
            await syncActiveSessionSnapshot();
            const res = await apiJson("/api/sessions", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ title: isExperiment ? "New experiment" : "New session", is_experiment: !!isExperiment }),
            });
            if (res && res.session) {
                S.activeId = res.session.id;
                S.expOverride = null;
                // Clear current chat via the real clear button so app.js history & backend context reset cleanly
                const clr = $("assistant-clear");
                if (clr) clr.click();
                await loadSessions();
                const inp = $("assistant-input");
                if (inp) inp.focus();
                clog(`Started new session "${res.session.title}".`);
            }
        } catch (err) {
            AH.toast("Could not create session: " + (err && err.message || err), "error");
        }
    }

    async function switchSession(id) {
        if (!id || id === S.activeId) return;
        try {
            await syncActiveSessionSnapshot();
            const res = await apiJson(`/api/sessions/${encodeURIComponent(id)}/activate`, { method: "POST" });
            S.activeId = id;
            S.expOverride = null;
            const ses = res.session || {};
            // Reset app.js in-memory conversation safely without wiping our newly loaded messages
            const clr = $("assistant-clear");
            if (clr) clr.click();
            if (Array.isArray(ses.messages) && ses.messages.length) {
                restoreSessionMessages(ses.messages);
            }
            await loadSessions();
            renderOutputsPanel();
            clog(`Switched to session "${ses.title || id}".`);
        } catch (err) {
            AH.toast("Could not switch session: " + (err && err.message || err), "error");
        }
    }

    async function deleteSession(id) {
        try {
            const wasActive = id === S.activeId;
            const res = await apiJson(`/api/sessions/${encodeURIComponent(id)}`, { method: "DELETE" });
            await loadSessions();
            if (wasActive && res.active_id) {
                const got = await apiJson(`/api/sessions/${encodeURIComponent(res.active_id)}`);
                const clr = $("assistant-clear");
                if (clr) clr.click();
                if (got && got.session && Array.isArray(got.session.messages) && got.session.messages.length) {
                    restoreSessionMessages(got.session.messages);
                }
            }
            clog(`Deleted session ${id}.`);
        } catch (err) {
            AH.toast("Could not delete session: " + (err && err.message || err), "error");
        }
    }

    async function maybeAutonameFromPrompt(prompt) {
        const cur = currentSessionObj();
        const text = String(prompt || "").trim();
        if (!cur || !text) return;
        if (S.autonamedIds.has(cur.id)) return;
        if (cur.named_by_ai || (cur.title && cur.title !== "New session" && cur.title !== "New experiment")) return;
        S.autonamedIds.add(cur.id);
        try {
            const res = await apiJson(`/api/sessions/${encodeURIComponent(cur.id)}/autoname`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ prompt: text }),
            });
            if (res && res.title) {
                clog(`Auto-named session -> "${res.title}".`);
                await loadSessions();
            }
        } catch (e) { /* keep working silently */ }
    }

    function toggleRail(force) {
        S.railOpen = typeof force === "boolean" ? force : !S.railOpen;
        try { localStorage.setItem("ahRailOpen", S.railOpen ? "1" : "0"); } catch (e) { /* ignore */ }
        animateCreateLayout();
        applyLayout();
        clog(`Sessions rail ${S.railOpen ? "expanded" : "collapsed"}.`);
    }

    // ------------------------------------------------------------------ Character "@" Picker
    async function openCharPopover() {
        const pop = $("ah-char-popover");
        const list = $("ah-char-pop-list");
        if (!pop || !list) return;
        if (!pop.hidden) {
            pop.hidden = true;
            return;
        }
        pop.hidden = false;
        list.innerHTML = `<div style="padding:10px 12px;font-size:12.5px;color:var(--dim)">Loading characters…</div>`;
        try {
            const [cRes, bRes] = await Promise.all([
                apiJson("/api/characters").catch(() => ({ characters: [] })),
                apiJson("/api/body-types").catch(() => ({ body_types: [] })),
            ]);
            const chars = Array.isArray(cRes.characters) ? cRes.characters : [];
            const bodies = Array.isArray(bRes.body_types) ? bRes.body_types : [];
            S.characters = chars;
            const rows = [];
            for (const c of chars) {
                const sub = [c.gender, c.trigger_word ? `trigger: ${c.trigger_word}` : "", c.base_family || ""].filter(Boolean).join(" · ");
                rows.push(
                    `<button type="button" class="ah-char-pop-item" data-char-insert="${esc(c.name || "")}">` +
                    `<span class="ah-char-pop-name">${esc(c.name || "Unnamed")}</span>` +
                    (sub ? `<span class="ah-char-pop-sub">${esc(sub)}</span>` : "") +
                    `</button>`
                );
            }
            for (const b of bodies) {
                rows.push(
                    `<button type="button" class="ah-char-pop-item" data-char-insert="${esc(b.name || "")}">` +
                    `<span class="ah-char-pop-name">${esc(b.name || "Body type")} <span style="font-size:11px;color:var(--dim)">(body type)</span></span>` +
                    `<span class="ah-char-pop-sub">${esc(b.base_family || "locked physique")}</span>` +
                    `</button>`
                );
            }
            if (!rows.length) {
                list.innerHTML = `<div style="padding:12px;font-size:12.5px;color:var(--dim)">No saved characters yet. Create one in the Characters tab.</div>`;
            } else {
                list.innerHTML = rows.join("");
            }
        } catch (err) {
            list.innerHTML = `<div style="padding:12px;font-size:12.5px;color:var(--danger)">Could not load characters.</div>`;
        }
    }

    function insertTextIntoComposer(txt) {
        const inp = $("assistant-input");
        if (!inp || !txt) return;
        const start = typeof inp.selectionStart === "number" ? inp.selectionStart : inp.value.length;
        const end = typeof inp.selectionEnd === "number" ? inp.selectionEnd : inp.value.length;
        const before = inp.value.slice(0, start);
        const after = inp.value.slice(end);
        const spacer = before && !/\s$/.test(before) ? " " : "";
        const insert = spacer + txt + " ";
        inp.value = before + insert + after;
        const pos = (before + insert).length;
        inp.setSelectionRange(pos, pos);
        inp.dispatchEvent(new Event("input", { bubbles: true }));
        inp.focus();
    }

    // ------------------------------------------------------------------ Pod Card (per provider)
    const PROVIDER_META = {
        runpod_pod: {
            label: "RunPod pod",
            steps: ["Choosing a GPU", "Pod running", "Downloading models", "Installing custom nodes", "Starting ComfyUI", "ComfyUI online"],
            preview: true,
        },
        runpod_serverless: {
            label: "Serverless",
            steps: ["Waking a worker", "Worker ready", "Running job"],
            preview: false,
        },
        vast: {
            label: "Vast.ai",
            steps: ["Searching offers", "Renting host", "Container booting", "Downloading models", "Starting ComfyUI", "ComfyUI online"],
            preview: true,
        },
        modal: {
            label: "Modal",
            steps: ["Starting Modal session", "Container ready", "Checking models", "ComfyUI online"],
            preview: true,
        },
    };

    function providerProfile(key) {
        const k = String(key || "runpod_pod").toLowerCase();
        if (k.includes("serverless")) return PROVIDER_META.runpod_serverless;
        if (k.includes("vast")) return PROVIDER_META.vast;
        if (k.includes("modal")) return PROVIDER_META.modal;
        return PROVIDER_META.runpod_pod;
    }

    function fmtDuration(sec) {
        const s = Math.max(0, Math.round(Number(sec || 0)));
        const m = Math.floor(s / 60);
        const r = s % 60;
        return `${m}:${String(r).padStart(2, "0")}`;
    }

    function readLegacySetupStep() {
        const card = document.querySelector("#chat-gen-list .gen-progress-card, #assistant-messages .gen-progress-card");
        if (!card) return { stepIdx: 0, dlPct: 0, dlCount: "", dlName: "", dlMeta: "" };
        const lights = [1, 2, 3, 4].map((n) => card.querySelector(`.gen-col-setup .setup-light[data-light="${n}"]`));
        let stepIdx = 0;
        if (lights[0] && lights[0].classList.contains("done")) stepIdx = 1;
        if (lights[1] && lights[1].classList.contains("active")) stepIdx = 2;
        if (lights[1] && lights[1].classList.contains("done")) stepIdx = 3;
        if (lights[2] && lights[2].classList.contains("active")) stepIdx = 3;
        if (lights[2] && lights[2].classList.contains("done")) stepIdx = 4;
        if (lights[3] && lights[3].classList.contains("active")) stepIdx = 4;
        if (lights[3] && lights[3].classList.contains("done")) stepIdx = 5;
        const fill = card.querySelector(".setup-dl-fill");
        const dlPct = fill ? parseFloat(fill.style.width || "0") || 0 : 0;
        const dlCount = (card.querySelector(".setup-dl-count") || {}).textContent || "";
        const dlName = (card.querySelector(".setup-dl-name") || {}).textContent || "";
        const dlMeta = (card.querySelector(".setup-dl-meta") || {}).textContent || "";
        return { stepIdx, dlPct, dlCount, dlName, dlMeta };
    }

    function renderPodCard() {
        const host = $("ah-pod-card");
        if (!host) return;
        const st = S.podStatus || window.__lastPodStatus || { status: "offline" };
        const status = String(st.status || "offline").toLowerCase();
        const provKey = st.provider || "runpod_pod";
        const P = providerProfile(provKey);
        const provBadge = st.provider_label || P.label;
        const activeJobs = S.queueJobs.filter((j) => j.status === "preparing" || j.status === "generating");
        const pendingJobs = S.queueJobs.filter((j) => j.status === "pending");

        const isOffline = status === "offline" || status === "terminated";
        const isError = status === "error";
        const isReady = status === "running" && !!st.comfy_ready;
        const isBooting = !isOffline && !isError && !isReady;

        let dotCls = "ah-pod-dot";
        let title = "No pod running";
        let sub = "Nothing is billing · send a plan or press Launch";
        if (isError) {
            dotCls += " err";
            title = "Pod problem";
            sub = st.error || "Check logs for details";
        } else if (isOffline) {
            dotCls = "ah-pod-dot";
        } else if (isBooting) {
            dotCls += " boot";
            const legacy = readLegacySetupStep();
            const stepNo = Math.min(P.steps.length, Math.max(1, legacy.stepIdx + 1));
            title = status === "creating" ? "Choosing a GPU & creating pod…" : (P.steps[stepNo - 1] || "Starting pod…");
            sub = status === "creating" ? "Billing has not started yet" : "Pod starting · billing is running";
        } else if (isReady) {
            dotCls += " live";
            const gpu = st.gpu_label || provBadge;
            title = activeJobs.length ? `${gpu} · generating` : `${gpu} · ready`;
            sub = st.cost_per_hr ? `$${Number(st.estimated_cost || 0).toFixed(2)} so far` : "Ready for generation";
        }

        let bodyHtml = "";
        if (isBooting) {
            const legacy = readLegacySetupStep();
            const n = P.steps.length;
            const curIdx = Math.min(n - 1, Math.max(0, legacy.stepIdx));
            const pct = Math.min(98, Math.max(8, Math.round(((curIdx + (legacy.dlPct / 100 || 0.35)) / n) * 100)));
            const elapsed = fmtDuration(st.runtime_seconds || 0);
            bodyHtml += `<div style="display:flex;flex-direction:column;gap:6px">` +
                `<div style="display:flex;font-size:12px;color:var(--dim)"><span style="flex:1">Startup · step ${curIdx + 1} of ${n}</span><span>${esc(elapsed)}</span></div>` +
                `<div class="ah-bar live"><i style="width:${pct}%"></i></div>` +
                `</div>`;
            bodyHtml += `<ol class="ah-pod-steps">` + P.steps.map((lbl, idx) => {
                const cls = idx < curIdx ? "done" : idx === curIdx ? "cur" : "pend";
                const mark = idx < curIdx ? "✓" : idx === curIdx ? "›" : "";
                return `<li class="${cls}"><span class="ah-pod-step-mark">${mark}</span><span class="ah-pod-step-lbl">${esc(lbl)}</span></li>`;
            }).join("") + `</ol>`;

            const dls = Array.isArray(S.liveDownloads && S.liveDownloads.active) ? S.liveDownloads.active : [];
            if (dls.length || legacy.dlName) {
                const rows = dls.length
                    ? dls.map((d) => {
                        const dp = d.total_mb ? Math.min(100, Math.round((Number(d.downloaded_mb || 0) / Number(d.total_mb)) * 100)) : 0;
                        const info = `${dp}%${d.speed_mbs ? ` · ${Math.round(d.speed_mbs)} MB/s` : ""}`;
                        return `<div class="ah-pod-dl-row"><div class="ah-pod-dl-head"><span class="ah-pod-dl-name">${esc(d.name || "Model")}</span><span class="ah-pod-dl-info">${esc(info)}</span></div><div class="ah-bar live"><i style="width:${dp}%"></i></div></div>`;
                    }).join("")
                    : `<div class="ah-pod-dl-row"><div class="ah-pod-dl-head"><span class="ah-pod-dl-name">${esc(legacy.dlName)}</span><span class="ah-pod-dl-info">${esc(legacy.dlCount || legacy.dlMeta)}</span></div><div class="ah-bar live"><i style="width:${Math.round(legacy.dlPct)}%"></i></div></div>`;
                bodyHtml += `<div class="ah-pod-dls">${rows}</div>`;
            }
        } else if (isReady) {
            if (!provKey.includes("serverless")) {
                const busyPct = activeJobs.length ? "100%" : "0%";
                const busyLbl = activeJobs.length ? "100%" : "Idle";
                const diskTotal = Number(st.disk_total_gb || 0);
                const diskUsed = Number(st.disk_used_gb || 0);
                const memLbl = diskTotal > 0 ? `${diskUsed.toFixed(1)} / ${diskTotal.toFixed(0)} GB` : "Ready";
                const memPct = diskTotal > 0 ? `${Math.min(100, Math.round((diskUsed / diskTotal) * 100))}%` : "40%";
                const tempLbl = st.gpu_temp != null ? `${st.gpu_temp} °C` : "—";
                const tempPct = st.gpu_temp != null ? `${Math.min(100, Math.round(Number(st.gpu_temp)))}%` : "0%";
                bodyHtml += `<div class="ah-pod-meters">` +
                    `<div class="ah-pod-meter"><div class="ah-pod-meter-top"><span>GPU busy</span><span>${esc(busyLbl)}</span></div><div class="ah-bar"><i style="width:${busyPct}"></i></div></div>` +
                    `<div class="ah-pod-meter"><div class="ah-pod-meter-top"><span>Disk</span><span>${esc(memLbl)}</span></div><div class="ah-bar"><i style="width:${memPct}"></i></div></div>` +
                    `<div class="ah-pod-meter"><div class="ah-pod-meter-top"><span>Temperature</span><span>${esc(tempLbl)}</span></div><div class="ah-bar"><i style="width:${tempPct}"></i></div></div>` +
                    `</div>`;
            }
            const chips = [];
            if (st.cost_per_hr) chips.push(`$${Number(st.cost_per_hr).toFixed(2)} / hr`);
            if (st.estimated_cost != null) chips.push(`$${Number(st.estimated_cost).toFixed(2)} so far`);
            if (st.runtime_minutes != null) chips.push(`up ${st.runtime_minutes} min`);
            if (st.cloud_type) chips.push(String(st.cloud_type).toLowerCase());
            if (!P.preview) chips.push("no live preview on Serverless");
            // Display-only idle countdown / status chip (purely informational; never triggers any kill)
            const idleMin = Number(st.idle_minutes || 0);
            if (S.autoTerminate) {
                chips.push(activeJobs.length || pendingJobs.length ? "stops when queue finishes" : (idleMin > 0 ? `idle ${idleMin} min · auto-stop on` : "auto-stop when queue finishes"));
            } else {
                chips.push(idleMin > 0 ? `idle ${idleMin} min · stays running` : "stays running after queue");
            }
            bodyHtml += `<div class="ah-pod-chips">${chips.map((c) => `<span class="ah-pod-chip">${esc(c)}</span>`).join("")}</div>`;
            bodyHtml += `<div class="ah-pod-autostop"><span>Stop the pod when the queue finishes</span>` +
                `<button type="button" id="ah-autostop-switch" class="ah-switch${S.autoTerminate ? " on" : ""}" role="switch" aria-checked="${S.autoTerminate ? "true" : "false"}" aria-label="Stop the pod when the queue finishes"><span></span></button></div>`;
        }

        // Surface stray pod alert if the legacy scanner detected any
        const strayCard = $("stray-pods-card");
        const strayRows = $("stray-pod-rows");
        let strayHtml = "";
        if (strayCard && !strayCard.hidden && strayRows && strayRows.children.length > 0) {
            strayHtml = `<div class="ah-stray-banner"><span>⚠ Other running pods detected on your account.</span><button type="button" class="ah-b ah-outline" id="ah-stray-stop-btn" style="min-height:30px;padding:0 12px;font-size:12px">Stop all stray</button></div>`;
        }

        const nextHtml =
            `<div class="ah-pod-top">` +
            `<span class="${dotCls}"></span>` +
            `<div class="ah-pod-titles"><span class="ah-pod-title">${esc(title)}</span><span class="ah-pod-sub">${esc(sub)}</span></div>` +
            `<span class="ah-pod-prov">${esc(provBadge)}</span>` +
            `</div>` +
            bodyHtml +
            strayHtml;
        if (host._lastHtml !== nextHtml) {
            host._lastHtml = nextHtml;
            host.innerHTML = nextHtml;
        }
    }

    async function toggleAutoTerminate() {
        const next = !S.autoTerminate;
        try {
            const res = await apiJson("/api/queue/auto-terminate", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ enabled: next }),
            });
            if (res && res.ok !== false) {
                S.autoTerminate = next;
                const legacyBox = $("queue-auto-terminate");
                if (legacyBox) legacyBox.checked = next;
                renderPodCard();
                clog(`Auto-terminate when queue finishes set to ${next ? "ON" : "OFF"}.`);
            }
        } catch (err) {
            AH.toast("Could not update auto-stop: " + (err && err.message || err), "error");
        }
    }

    // ------------------------------------------------------------------ Unified Outputs Timeline + Experiment Grid
    const STAGE_PIPS = ["Model", "LoRAs", "Prompt", "Sampling", "Decode", "Save", "Download"];

    function jobStageIndex(job) {
        const st = String(job.status || "pending").toLowerCase();
        if (st === "pending") return -1;
        if (st === "preparing") return 0;
        if (st === "generating") {
            const card = document.querySelector("#chat-gen-list .gen-progress-card, #assistant-messages .gen-progress-card");
            if (card) {
                const l2 = card.querySelector('.gen-col-job .job-light[data-light="2"]');
                const l3 = card.querySelector('.gen-col-job .job-light[data-light="3"]');
                const l4 = card.querySelector('.gen-col-job .job-light[data-light="4"]');
                const lbl2 = (l2 && l2.textContent) || "";
                if (l4 && l4.classList.contains("active")) return 6;
                if (l3 && l3.classList.contains("active")) return 5;
                if (/vae|decode/i.test(lbl2)) return 4;
                if (/step/i.test(lbl2)) return 3;
                if (/lora/i.test(lbl2)) return 1;
            }
            return 3;
        }
        return 7;
    }

    function jobLiveDetail() {
        const card = document.querySelector("#chat-gen-list .gen-progress-card, #assistant-messages .gen-progress-card");
        if (!card) return { pct: 18, text: "Preparing generation…" };
        const fill = card.querySelector(".job-step-fill");
        const pct = fill ? (parseFloat(fill.style.width || "0") || 0) : 0;
        const l2 = card.querySelector('.gen-col-job .job-light[data-light="2"] .light-label');
        const txt = (l2 && l2.textContent) ? l2.textContent.trim() : "Generating…";
        return { pct: Math.max(5, Math.min(100, Math.round(pct))), text: txt };
    }

    function jobAspect(job) {
        const p = job.params || {};
        const w = Number(p.width || 0);
        const h = Number(p.height || 0);
        if (w > 0 && h > 0) return w > h;
        const res = String(job.resolution || "");
        const m = res.match(/(\d+)\s*[x×]\s*(\d+)/i);
        if (m) return Number(m[1]) > Number(m[2]);
        return false;
    }

    function buildStagePipsHtml(activeIdx, extra) {
        return `<div class="ah-stage-pips">` + STAGE_PIPS.map((lbl, idx) => {
            const cls = idx < activeIdx ? "ah-pip done" : idx === activeIdx ? "ah-pip cur" : "ah-pip";
            const text = (idx === 3 && activeIdx === 3 && extra) ? `${lbl} ${extra}` : lbl;
            return `<span class="${cls}">${esc(text)}</span>`;
        }).join("") + `</div>`;
    }

    function localDateStr(tsSec) {
        const d = tsSec ? new Date(Number(tsSec) * 1000) : new Date();
        const yyyy = d.getFullYear();
        const mm = String(d.getMonth() + 1).padStart(2, "0");
        const dd = String(d.getDate()).padStart(2, "0");
        return `${yyyy}-${mm}-${dd}`;
    }

    function parseOutputDateName(raw, fallbackDate, fallbackTs) {
        const s = String(raw || "").replace(/\\/g, "/").trim();
        if (!s) return { date: "", name: "" };
        const parts = s.split("/").filter(Boolean);
        const name = parts[parts.length - 1] || "";
        let date = "";
        for (let i = parts.length - 2; i >= 0; i--) {
            if (/^\d{4}-\d{2}-\d{2}$/.test(parts[i])) {
                date = parts[i];
                break;
            }
        }
        if (!date) {
            const fb = String(fallbackDate || "").trim();
            date = /^\d{4}-\d{2}-\d{2}$/.test(fb) ? fb : localDateStr(fallbackTs);
        }
        return { date, name };
    }

    function buildOutputUrls(raw, fallbackDate, fallbackTs) {
        const { date, name } = parseOutputDateName(raw, fallbackDate, fallbackTs);
        if (!name) return { date: "", name: "", thumbUrl: "", fullUrl: "" };
        const encD = encodeURIComponent(date);
        const encN = encodeURIComponent(name);
        return {
            date,
            name,
            thumbUrl: `/api/outputs/thumb?date=${encD}&name=${encN}`,
            fullUrl: `/outputs/${encD}/${encN}`,
        };
    }

    function isHiddenInline(el) {
        if (!el) return true;
        if (el.hidden) return true;
        return !!(el.style && el.style.display === "none");
    }

    function getPendingApprovalCards() {
        const candidates = Array.from(document.querySelectorAll("#chat-gen-list .action-card, #assistant-messages .action-card"));
        const pending = [];
        candidates.forEach((pc) => {
            if (pc.classList.contains("agent-readonly")) return;
            if (pc.classList.contains("approved") || pc.classList.contains("plan-dropped-card")) return;
            if (pc.querySelector(".action-status.ok, .action-status.no, .action-status.fail")) return;
            if (pc.querySelector(".plan-status.sending, .plan-status.started, .plan-status.finished, .plan-status.failed")) return;
            const btnsWrap = pc.querySelector(".action-buttons");
            if (btnsWrap && isHiddenInline(btnsWrap)) return;
            const approveBtn = Array.from(pc.querySelectorAll("button")).find((b) =>
                /approve/i.test(b.textContent || "") && !b.disabled && !isHiddenInline(b)
            );
            if (!approveBtn) return;
            if (pc.closest("#assistant-messages") && approveBtn.offsetParent === null) return;
            const denyBtn = Array.from(pc.querySelectorAll("button")).find((b) =>
                /deny|cancel/i.test(b.textContent || "") && !b.disabled && !isHiddenInline(b)
            );
            pending.push({ pc, approveBtn, denyBtn });
        });
        return pending;
    }

    function collectTimelineGroups() {
        const jobs = (S.queueJobs || []).map((j) => Object.assign({}, j));
        const domImages = [];
        const queueFiles = new Set();
        for (const j of jobs) {
            for (const f of (j.output_files || [])) {
                queueFiles.add(String(f).replace(/\\/g, "/").split("/").pop());
            }
        }
        document.querySelectorAll("#chat-gen-list .msg-image, #assistant-messages .msg-image").forEach((card) => {
            const img = card.querySelector("img, video");
            const src = img ? img.getAttribute("src") : "";
            const name = img ? (img.getAttribute("alt") || img.getAttribute("title") || "") : "";
            const base = name.replace(/\\/g, "/").split("/").pop();
            if (!base || queueFiles.has(base)) return;
            const parsed = buildOutputUrls(src || base);
            const titleText = (card.querySelector(".msg-image-caption span") || {}).textContent || base;
            // Attach to an existing queue job that finished/is generating without output_files yet
            // so the finished image never flashes as a duplicate card below the real job card.
            const target = jobs.find((j) => {
                const st = String(j.status || "").toLowerCase();
                return (st === "generating" || st === "done") && !(j.output_files && j.output_files.length) && !j._thumbUrl;
            });
            if (target) {
                target.status = "done";
                target.output_files = [base];
                target._thumbUrl = src || parsed.thumbUrl;
                target._fullUrl = parsed.fullUrl || src;
                queueFiles.add(base);
            } else {
                domImages.push({
                    job_id: "dom_" + base,
                    status: "done",
                    params: { post_title: titleText },
                    output_files: [base],
                    _thumbUrl: src || parsed.thumbUrl,
                    _fullUrl: parsed.fullUrl || src,
                    models: [],
                });
                queueFiles.add(base);
            }
        });

        const allJobs = jobs.concat(domImages);
        const groups = [];
        const byRun = new Map();
        for (const j of allJobs) {
            const rk = j.run_id || "current";
            if (!byRun.has(rk)) {
                const g = { key: rk, jobs: [] };
                byRun.set(rk, g);
                groups.push(g);
            }
            byRun.get(rk).jobs.push(j);
        }
        return { allJobs, groups };
    }

    function patchStandardTimelineInPlace(container, groups, activeDls) {
        const dlRows = container.querySelectorAll(".ah-out-line[data-dl-key]");
        activeDls.forEach((dl, di) => {
            const row = dlRows[di];
            if (!row) return;
            const pct = dl.total_mb ? Math.min(100, Math.round((Number(dl.downloaded_mb || 0) / Number(dl.total_mb)) * 100)) : 0;
            const pctEl = row.querySelector(".ah-out-line-pct");
            if (pctEl) {
                const txt = `${pct}%`;
                if (pctEl.textContent !== txt) pctEl.textContent = txt;
            }
            const barFill = row.querySelector(".ah-bar > i");
            if (barFill) barFill.style.width = `${pct}%`;
        });

        let ok = true;
        groups.forEach((g, gi) => {
            g.jobs.forEach((j, ji) => {
                const key = j.job_id || `${gi}_${ji}`;
                const card = Array.from(container.querySelectorAll(".ah-out-card[data-job-key]")).find(
                    (el) => el.getAttribute("data-job-key") === String(key)
                );
                if (!card) { ok = false; return; }
                const st = String(j.status || "pending").toLowerCase();
                const isRunning = st === "generating";
                const isLoading = st === "preparing";
                const isFailed = st === "failed" || st === "error";
                const isDone = st === "done";
                const p = j.params || {};
                const live = isRunning ? jobLiveDetail() : { pct: isLoading ? 20 : 0, text: isLoading ? "Loading models…" : "" };
                const dur = (j.finished_at && j.started_at) ? `${Math.max(1, Math.round(j.finished_at - j.started_at))} s` : "";
                const badge = isDone ? (dur || "done") : isRunning ? `${live.pct}%` : isLoading ? "loading" : isFailed ? "failed" : "queued";
                const stateText = isDone
                    ? `Saved${p.width && p.height ? ` · ${p.width} × ${p.height}` : ""}`
                    : isRunning ? live.text
                    : isLoading ? "Loading model & LoRAs…"
                    : isFailed ? (j.error || "Generation failed")
                    : "Waiting in queue";

                const badgeEl = card.querySelector(".ah-out-badge");
                if (badgeEl && badgeEl.textContent !== badge) badgeEl.textContent = badge;
                const stateEl = card.querySelector(".ah-out-state");
                if (stateEl && stateEl.textContent !== stateText) stateEl.textContent = stateText;
                const barFill = card.querySelector(".ah-bar > i");
                if (barFill) {
                    const w = `${live.pct}%`;
                    if (barFill.style.width !== w) barFill.style.width = w;
                }
                const detailEl = card.querySelector(".ah-out-detail-txt");
                if (detailEl && detailEl.textContent !== live.text) detailEl.textContent = live.text;

                if (isRunning || isLoading) {
                    const stageIdx = jobStageIndex(j);
                    const stepExtra = (live.text.match(/(\d+\s*\/\s*\d+|\d+\s+of\s+\d+)/i) || [""])[0].replace(/\s+of\s+/i, "/");
                    const pipsEl = card.querySelector(".ah-stage-pips");
                    if (pipsEl) {
                        const innerPips = STAGE_PIPS.map((lbl, idx) => {
                            const cls = idx < stageIdx ? "ah-pip done" : idx === stageIdx ? "ah-pip cur" : "ah-pip";
                            const text = (idx === 3 && stageIdx === 3 && stepExtra) ? `${lbl} ${stepExtra}` : lbl;
                            return `<span class="${cls}">${esc(text)}</span>`;
                        }).join("");
                        if (pipsEl.innerHTML !== innerPips) pipsEl.innerHTML = innerPips;
                    }
                }

                const liveUrl = (isRunning && j.prompt_id && providerProfile((S.podStatus || {}).provider).preview)
                    ? `/api/preview/latest?prompt_id=${encodeURIComponent(j.prompt_id)}&t=${Math.floor(Date.now() / 2000)}`
                    : "";
                if (liveUrl) {
                    const imgEl = card.querySelector(".ah-out-thumb img");
                    if (imgEl && imgEl.dataset.ahPendingSrc !== liveUrl && imgEl.dataset.ahSrc !== liveUrl) {
                        imgEl.dataset.ahPendingSrc = liveUrl;
                        const probe = new Image();
                        probe.onload = () => {
                            if (!imgEl.isConnected) return;
                            imgEl.dataset.ahSrc = liveUrl;
                            imgEl.dataset.loaded = "1";
                            imgEl.src = liveUrl;
                            imgEl.classList.add("loaded");
                        };
                        probe.src = liveUrl;
                    }
                }
            });
        });
        return ok;
    }

    function renderOutputsTimeline() {
        const container = $("ah-outputs-timeline");
        const expBar = $("ah-exp-bar");
        if (!container) return;

        const expOn = isExpMode();
        const expBtn = $("ah-exp-toggle-btn");
        if (expBtn) {
            expBtn.classList.toggle("on", expOn);
            expBtn.setAttribute("aria-pressed", expOn ? "true" : "false");
        }

        const pendingPlans = getPendingApprovalCards();
        const approvalSig = pendingPlans.map(({ pc }, idx) => {
            const aid = pc.dataset.approvalId || pc.dataset.runId || "";
            const titleText = (pc.querySelector(".action-title") || {}).textContent || "Proposed plan";
            return `${idx}:${aid}:${titleText}`;
        }).join("|");

        if (expOn) {
            if (expBar) {
                expBar.hidden = false;
                updateExpBottomBar();
            }
            const cells = collectExperimentModel();
            const latestGrp = S.experiments[0];
            const expSig = "EXP::" + approvalSig + "::" + cells.map((c) =>
                `${c.id}:${c.running ? 1 : 0}:${c.outputName}:${S.expPinned.indexOf(c.id)}:${S.expRatings[c.id] || 0}`
            ).join("|") + "::" + ((latestGrp && latestGrp.summary) || "");
            const focusedInExp = document.activeElement && container.contains(document.activeElement) && document.activeElement.matches(".ah-exp-note");
            if (focusedInExp || container.dataset.structSig === expSig) {
                return;
            }
            const parts = [];
            parts.push(`<div class="ah-exp-banner">${ICONS.flask}<span style="flex:1">Experiment mode — images are laid out by variant and seed so you can rate, note, and compare them side by side.</span></div>`);
            pendingPlans.forEach(({ pc, approveBtn, denyBtn }, idx) => {
                const titleText = (pc.querySelector(".action-title") || {}).textContent || "Proposed plan";
                const stepItems = Array.from(pc.querySelectorAll(".plan-list li")).slice(0, 6).map((li) => `<div>• ${esc((li.textContent || "").trim().slice(0, 140))}</div>`).join("");
                pc.dataset.ahPlanIdx = String(idx);
                parts.push(
                    `<div class="ah-gs ah-plan-approval">` +
                    `<div class="ah-plan-approval-head">${esc(titleText)}</div>` +
                    (stepItems ? `<div class="ah-plan-approval-steps">${stepItems}</div>` : "") +
                    `<div class="ah-plan-approval-btns">` +
                    (approveBtn ? `<button type="button" class="ah-b ah-accent" data-ah-plan-approve="${idx}">Approve Plan</button>` : "") +
                    (denyBtn ? `<button type="button" class="ah-b ah-outline" data-ah-plan-deny="${idx}">Deny</button>` : "") +
                    `</div></div>`
                );
            });
            parts.push(renderExperimentSectionHtml(cells));
            container.dataset.structSig = expSig;
            container.innerHTML = parts.join("");
            return;
        }

        if (expBar) expBar.hidden = true;
        const { allJobs, groups } = collectTimelineGroups();
        const activeDls = Array.isArray(S.liveDownloads && S.liveDownloads.active) ? S.liveDownloads.active : [];
        const hasPreviewCap = providerProfile((S.podStatus || {}).provider).preview;
        const stdSig = "STD::" + approvalSig + "::DLS:" + activeDls.map((d) => String(d.name || "model")).join("|") + "::" + (
            !allJobs.length ? "EMPTY" : groups.map((g, gi) => g.jobs.map((j, ji) => {
                const key = j.job_id || `${gi}_${ji}`;
                const st = String(j.status || "pending").toLowerCase();
                const rawOut = (j.output_files && j.output_files[0]) ? String(j.output_files[0]) : "";
                const outName = buildOutputUrls(rawOut, j.date, j.finished_at || j.created_at).name;
                const hasLive = (st === "generating" && j.prompt_id && hasPreviewCap) ? 1 : 0;
                const exp = S.expandedCards[key] ? 1 : 0;
                const land = jobAspect(j) ? 1 : 0;
                return `${key}:${st}:${exp}:${outName}:${hasLive}:${land}`;
            }).join(",")).join(";")
        );

        if (container.dataset.structSig === stdSig) {
            if (!allJobs.length || patchStandardTimelineInPlace(container, groups, activeDls)) {
                return;
            }
        }

        const parts = [];
        pendingPlans.forEach(({ pc, approveBtn, denyBtn }, idx) => {
            const titleText = (pc.querySelector(".action-title") || {}).textContent || "Proposed plan";
            const stepItems = Array.from(pc.querySelectorAll(".plan-list li")).slice(0, 6).map((li) => `<div>• ${esc((li.textContent || "").trim().slice(0, 140))}</div>`).join("");
            pc.dataset.ahPlanIdx = String(idx);
            parts.push(
                `<div class="ah-gs ah-plan-approval">` +
                `<div class="ah-plan-approval-head">${esc(titleText)}</div>` +
                (stepItems ? `<div class="ah-plan-approval-steps">${stepItems}</div>` : "") +
                `<div class="ah-plan-approval-btns">` +
                (approveBtn ? `<button type="button" class="ah-b ah-accent" data-ah-plan-approve="${idx}">Approve Plan</button>` : "") +
                (denyBtn ? `<button type="button" class="ah-b ah-outline" data-ah-plan-deny="${idx}">Deny</button>` : "") +
                `</div></div>`
            );
        });
        parts.push(renderStandardTimelineHtml(allJobs, groups, activeDls));
        container.dataset.structSig = stdSig;
        container.innerHTML = parts.join("");
    }

    function renderStandardTimelineHtml(allJobs, groups, activeDls) {
        if (!allJobs) {
            const collected = collectTimelineGroups();
            allJobs = collected.allJobs;
            groups = collected.groups;
        }
        if (!activeDls) {
            activeDls = Array.isArray(S.liveDownloads && S.liveDownloads.active) ? S.liveDownloads.active : [];
        }
        if (!allJobs.length) {
            return `<div class="ah-out-empty">No outputs in this session yet. Describe an image in the chat or approve a plan to start generating.</div>`;
        }

        const html = [];
        groups.forEach((g, gi) => {
            const planTitle = (g.jobs[0] && g.jobs[0].params && g.jobs[0].params.plan_title) || (g.key === "current" ? "Current plan" : `Plan ${gi + 1}`);
            const doneN = g.jobs.filter((x) => x.status === "done").length;
            const meta = `${g.jobs.length} image${g.jobs.length === 1 ? "" : "s"}${doneN ? ` · ${doneN} saved` : ""}`;
            html.push(`<div class="ah-out-plan-head"><span class="ah-serif ah-out-plan-title">${esc(planTitle)}</span><span class="ah-out-plan-meta">${esc(meta)}</span></div>`);
            html.push(`<div class="ah-out-grid">`);

            // Live downloads line if active
            for (const dl of activeDls) {
                const pct = dl.total_mb ? Math.min(100, Math.round((Number(dl.downloaded_mb || 0) / Number(dl.total_mb)) * 100)) : 0;
                html.push(
                    `<div class="ah-out-line active" data-dl-key="${esc(dl.name || "model")}"><div class="ah-out-line-row"><span class="ah-out-line-mark">›</span><span class="ah-out-line-text">Downloading ${esc(dl.name || "model")}</span><span class="ah-out-line-pct">${pct}%</span></div>` +
                    `<div class="ah-bar live" style="margin-left:24px"><i style="width:${pct}%"></i></div></div>`
                );
            }

            g.jobs.forEach((j, ji) => {
                const key = j.job_id || `${gi}_${ji}`;
                const st = String(j.status || "pending").toLowerCase();
                const isRunning = st === "generating";
                const isLoading = st === "preparing";
                const isWaiting = st === "pending";
                const isFailed = st === "failed" || st === "error";
                const isDone = st === "done";
                const land = jobAspect(j);
                const p = j.params || {};
                const title = p.post_title || (p.prompt ? String(p.prompt).slice(0, 42) : `Image ${ji + 1}`);
                const rawOut = (j.output_files && j.output_files[0]) ? String(j.output_files[0]) : "";
                const outUrls = buildOutputUrls(rawOut, j.date, j.finished_at || j.created_at);
                const firstOut = outUrls.name;
                const thumbUrl = j._thumbUrl || outUrls.thumbUrl;
                const fallbackUrl = j._fullUrl || outUrls.fullUrl;
                const liveUrl = (isRunning && j.prompt_id && providerProfile((S.podStatus || {}).provider).preview)
                    ? `/api/preview/latest?prompt_id=${encodeURIComponent(j.prompt_id)}&t=${Math.floor(Date.now() / 2000)}`
                    : "";
                const imgSrc = thumbUrl || liveUrl;

                const live = isRunning ? jobLiveDetail() : { pct: isLoading ? 20 : 0, text: isLoading ? "Loading models…" : "" };
                const dur = (j.finished_at && j.started_at) ? `${Math.max(1, Math.round(j.finished_at - j.started_at))} s` : "";
                const badge = isDone ? (dur || "done") : isRunning ? `${live.pct}%` : isLoading ? "loading" : isFailed ? "failed" : "queued";
                const stateText = isDone
                    ? `Saved${p.width && p.height ? ` · ${p.width} × ${p.height}` : ""}`
                    : isRunning ? live.text
                    : isLoading ? "Loading model & LoRAs…"
                    : isFailed ? (j.error || "Generation failed")
                    : "Waiting in queue";
                const stateCls = isFailed ? " fail" : (isRunning || isLoading) ? " active" : "";

                const loras = (j.models || []).filter((m) => String(m.type || "").toLowerCase().includes("lora"));
                const ckpt = (j.models || []).find((m) => /checkpoint|diffusion/i.test(String(m.type || "")));
                const chips = [];
                if (p.seed != null && p.seed !== "") chips.push(`seed ${p.seed}`);
                if (loras.length) chips.push(`${loras.length} LoRA${loras.length > 1 ? "s" : ""}`);
                const exp = !!S.expandedCards[key];

                let actHtml = `<button type="button" class="ah-b" data-ah-toggle-details="${esc(key)}" style="color:var(--dim)">${exp ? "Hide details" : "Details"}</button>`;
                if (isDone) {
                    actHtml += `<button type="button" class="ah-b" data-ah-more-like="${esc(key)}">More like this</button>`;
                } else if (isFailed) {
                    actHtml += `<button type="button" class="ah-b ah-outline" data-ah-retry-job="${esc(j.job_id)}">Retry</button>`;
                } else if (isWaiting || isRunning || isLoading) {
                    actHtml += `<button type="button" class="ah-b" data-ah-cancel-job="${esc(j.job_id)}" style="color:var(--dim)">Cancel</button>`;
                }

                const stageIdx = jobStageIndex(j);
                const stepExtra = (live.text.match(/(\d+\s*\/\s*\d+|\d+\s+of\s+\d+)/i) || [""])[0].replace(/\s+of\s+/i, "/");
                const pipsHtml = (isRunning || isLoading) ? buildStagePipsHtml(stageIdx, stepExtra) : "";

                const placeholder = `<div class="ah-out-thumb-placeholder">${isWaiting ? "Queued" : isFailed ? "Failed" : "Rendering"}</div>`;
                const thumbInner = imgSrc
                    ? placeholder + `<img class="ah-hid-img" style="position:relative;z-index:1" src="${esc(imgSrc)}" data-ah-src="${esc(imgSrc)}"${fallbackUrl ? ` data-fallback-src="${esc(fallbackUrl)}"` : ""} alt="${esc(title)}" onload="this.dataset.loaded='1';this.classList.add('loaded')" onerror="if(this.dataset.fbTried!=='1'&&this.dataset.fallbackSrc){this.dataset.fbTried='1';this.src=this.dataset.fallbackSrc;}else{this.classList.remove('loaded');}">`
                    : placeholder;

                const detailsHtml = exp ? (
                    `<div class="ah-out-details">` +
                    (p.prompt ? `<div><span class="ah-out-details-k">Prompt · </span>${esc(p.prompt)}</div>` : "") +
                    (p.negative_prompt ? `<div><span class="ah-out-details-k">Avoid · </span>${esc(p.negative_prompt)}</div>` : "") +
                    `<div class="ah-out-details-grid">` +
                    `<span class="ah-out-details-k">Model</span><span>${esc((ckpt && ckpt.filename) || "—")}</span>` +
                    `<span class="ah-out-details-k">LoRAs</span><span>${esc(loras.map((l) => l.filename + (l.strength != null ? ` ${l.strength}` : "")).join(" · ") || "None")}</span>` +
                    `<span class="ah-out-details-k">Settings</span><span>${esc([p.steps ? `${p.steps} steps` : "", p.cfg != null ? `CFG ${p.cfg}` : "", p.sampler || "", p.width && p.height ? `${p.width} × ${p.height}` : ""].filter(Boolean).join(" · ") || "Default")}</span>` +
                    `<span class="ah-out-details-k">Seed</span><span>${esc(p.seed != null ? p.seed : "random")}</span>` +
                    `<span class="ah-out-details-k">Render</span><span>${esc(dur || "—")}</span>` +
                    `</div></div>`
                ) : "";

                html.push(
                    `<article class="ah-gs ah-out-card${land ? " land" : ""}" data-job-key="${esc(key)}">` +
                    `<div class="ah-out-card-main">` +
                    `<button type="button" class="ah-tile ah-out-thumb" data-ah-open-output="${esc(firstOut)}" aria-label="${esc(title)}">` +
                    thumbInner +
                    (isWaiting ? `<div class="ah-out-thumb-overlay"></div>` : "") +
                    (isFailed ? `<div class="ah-out-thumb-overlay fail"></div>` : "") +
                    (liveUrl ? `<span class="ah-out-live-badge" style="z-index:2">Live preview</span>` : "") +
                    `</button>` +
                    `<div class="ah-out-body">` +
                    `<div class="ah-out-title-row"><span class="ah-out-title">${esc(title)}</span><span class="ah-out-badge${stateCls}">${esc(badge)}</span></div>` +
                    `<span class="ah-out-state${stateCls}">${esc(stateText)}</span>` +
                    ((isRunning || isLoading) ? `<div class="ah-bar live"><i style="width:${live.pct}%"></i></div><span class="ah-out-detail-txt">${esc(live.text)}</span>` : "") +
                    pipsHtml +
                    `<div class="ah-out-chips">${chips.map((c) => `<span class="ah-out-chip">${esc(c)}</span>`).join("")}</div>` +
                    `<div class="ah-out-actions">${actHtml}</div>` +
                    `</div></div>` +
                    detailsHtml +
                    `</article>`
                );
            });
            html.push(`</div>`);
        });
        return html.join("");
    }

    function collectExperimentModel() {
        // Combine live experiment queue jobs + latest server experiment group
        const liveExp = S.queueJobs.filter((j) => j.source === "experiment");
        const cells = [];
        if (liveExp.length) {
            liveExp.forEach((j, idx) => {
                const p = j.params || {};
                const id = String(p.experiment_id || j.job_id || `E${idx + 1}`).slice(0, 6).toUpperCase();
                const rawOut = (j.output_files && j.output_files[0]) ? String(j.output_files[0]) : "";
                const outUrls = buildOutputUrls(rawOut, j.date, j.finished_at || j.created_at);
                const firstOut = outUrls.name;
                cells.push({
                    id,
                    variant: p.variant_label || p.variable_value || "Variant",
                    diff: p.diff_label || p.variable_value || `variant ${idx + 1}`,
                    seed: String(p.seed || "random"),
                    src: outUrls.thumbUrl || (j.prompt_id ? `/api/preview/latest?prompt_id=${encodeURIComponent(j.prompt_id)}` : ""),
                    fullSrc: outUrls.fullUrl,
                    outputName: firstOut,
                    running: j.status === "generating" || j.status === "preparing",
                    land: jobAspect(j),
                });
            });
        } else if (S.experiments.length) {
            const grp = S.experiments[0];
            const runs = Array.isArray(grp.runs) ? grp.runs : [];
            const items = runs.length ? runs : (Array.isArray(grp.images) ? grp.images : []);
            items.forEach((it, idx) => {
                const rawName = String(it.path || it.filename || it.name || "");
                const outUrls = buildOutputUrls(rawName, it.date || grp.date || "", it.mtime || grp.created_at);
                const name = outUrls.name;
                const id = String(it.short_id || it.id || `X${idx + 1}`).toUpperCase();
                const gid = grp.group_id || grp.id || "";
                const src = it.url || it.thumb || (gid && name ? `/api/experiments/batch/${encodeURIComponent(gid)}/${encodeURIComponent(name)}` : outUrls.thumbUrl);
                cells.push({
                    id,
                    variant: it.role || (idx === 0 ? "Baseline" : "Variant"),
                    diff: it.value || it.label || it.variable_value || `variant ${idx + 1}`,
                    seed: String(it.seed || "—"),
                    src,
                    fullSrc: it.url || outUrls.fullUrl || src,
                    outputName: name,
                    running: false,
                    land: false,
                });
            });
        }
        return cells;
    }

    function renderExperimentSectionHtml(cells) {
        if (!cells) cells = collectExperimentModel();
        if (!cells.length) {
            return `<div class="ah-out-empty">No experiment images yet. Ask the agent to run an experiment (or click 🧪 Experiment in the chat menu) and images will line up here by variant and seed.</div>`;
        }
        const seeds = [];
        const rowsMap = new Map();
        for (const c of cells) {
            if (!seeds.includes(c.seed)) seeds.push(c.seed);
            const rKey = `${c.variant}::${c.diff}`;
            if (!rowsMap.has(rKey)) rowsMap.set(rKey, { label: c.variant, diff: c.diff, map: new Map() });
            rowsMap.get(rKey).map.set(c.seed, c);
        }
        const colsCss = `104px repeat(${Math.max(1, seeds.length)}, minmax(0, 1fr))`;
        const rowsHtml = [];
        rowsHtml.push(`<span></span>` + seeds.map((sd) => `<span class="ah-exp-seed-head">seed ${esc(sd)}</span>`).join(""));

        for (const row of rowsMap.values()) {
            rowsHtml.push(`<div class="ah-exp-row-head"><span class="ah-exp-row-lbl">${esc(row.label)}</span><span class="ah-exp-row-diff">${esc(row.diff)}</span></div>`);
            for (const sd of seeds) {
                const c = row.map.get(sd);
                if (!c) {
                    rowsHtml.push(`<div class="ah-gs ah-exp-cell" style="opacity:.4;min-height:110px;justify-content:center;align-items:center;font-size:12px;color:var(--dim)">—</div>`);
                    continue;
                }
                const pinIdx = S.expPinned.indexOf(c.id);
                const rating = S.expRatings[c.id] || 0;
                const note = S.expNotes[c.id] || "";
                const starsHtml = [1, 2, 3, 4, 5].map((n) =>
                    `<button type="button" class="ah-star-btn${n <= rating ? " on" : ""}" data-ah-star="${esc(c.id)}" data-val="${n}" aria-label="Rate ${esc(c.id)} ${n} stars">${n <= rating ? "★" : "☆"}</button>`
                ).join("");
                rowsHtml.push(
                    `<div class="ah-gs ah-exp-cell${pinIdx >= 0 ? " pinned" : ""}" data-exp-id="${esc(c.id)}">` +
                    `<div class="ah-exp-cell-media">` +
                    `<button type="button" class="ah-tile ah-exp-cell-tile${c.land ? " land" : ""}" data-ah-open-output="${esc(c.outputName)}" aria-label="Image ${esc(c.id)}">` +
                    (c.src ? `<img class="ah-hid-img" src="${esc(c.src)}" alt="${esc(c.id)}" loading="lazy">` : `<div class="ah-out-thumb-placeholder">Pending</div>`) +
                    `<span class="ah-exp-id-pill">${esc(c.id)}</span>` +
                    (c.running ? `<div class="ah-exp-live-bar">Live preview<div class="ah-bar live"><i style="width:45%"></i></div></div>` : "") +
                    `</button>` +
                    `<button type="button" class="ah-pin${pinIdx >= 0 ? " on" : ""}" data-ah-pin="${esc(c.id)}" aria-pressed="${pinIdx >= 0 ? "true" : "false"}" title="Pick to compare side by side">${pinIdx >= 0 ? String(pinIdx + 1) : "+"}</button>` +
                    `</div>` +
                    `<div class="ah-stars">${starsHtml}</div>` +
                    `<input class="ah-exp-note" data-ah-note="${esc(c.id)}" aria-label="Your note on ${esc(c.id)}" placeholder="${c.running ? "Rendering…" : "Your note…"}" value="${esc(note)}">` +
                    `</div>`
                );
            }
        }

        const latestGrp = S.experiments[0];
        const findings = (latestGrp && latestGrp.summary) || "";
        return (
            `<div class="ah-out-plan-head"><span class="ah-serif ah-out-plan-title">${esc((latestGrp && latestGrp.variable) || "Experiment round")}</span><span class="ah-out-plan-meta">${cells.length} images · ${seeds.length} seed${seeds.length === 1 ? "" : "s"}</span></div>` +
            `<div class="ah-exp-wrap">` +
            `<div class="ah-exp-grid" style="grid-template-columns:${colsCss}">${rowsHtml.join("")}</div>` +
            (findings ? `<div class="ah-gs ah-exp-findings"><h3 class="ah-serif">Findings so far</h3><p>${esc(findings)}</p></div>` : "") +
            `</div>`
        );
    }

    function updateExpBottomBar() {
        const sumEl = $("ah-exp-summary");
        const cmpBtn = $("ah-exp-compare-btn");
        const cells = collectExperimentModel();
        const ratedN = cells.filter((c) => (S.expRatings[c.id] || 0) > 0 || (S.expNotes[c.id] || "").trim()).length;
        const pinN = S.expPinned.length;
        if (sumEl) {
            sumEl.textContent = `${ratedN} of ${cells.length} rated/noted · ${pinN} of 2 pinned to compare`;
        }
        if (cmpBtn) {
            cmpBtn.disabled = pinN !== 2;
            cmpBtn.textContent = pinN === 2 ? `Compare ${S.expPinned[0]} and ${S.expPinned[1]}` : "Compare A and B (pin 2)";
        }
    }

    function sendExperimentFeedbackToAgent() {
        const cells = collectExperimentModel();
        const lines = ["Experiment round feedback:"];
        for (const c of cells) {
            const r = S.expRatings[c.id] || 0;
            const n = (S.expNotes[c.id] || "").trim();
            if (r > 0 || n) {
                lines.push(`- ${c.id} (${c.diff}, seed ${c.seed}): ${r > 0 ? `${r}/5 stars` : "unrated"}${n ? ` — "${n}"` : ""}`);
            }
        }
        const gen = (S.expGeneralNote || "").trim();
        if (gen) lines.push(`General comments: ${gen}`);
        if (lines.length === 1) {
            AH.toast("Rate or add a note on at least one image first.", "error");
            return;
        }
        const inp = $("assistant-input");
        const send = $("assistant-send");
        if (inp && send) {
            inp.value = lines.join("\n");
            inp.dispatchEvent(new Event("input", { bubbles: true }));
            send.click();
            S.expGeneralNote = "";
            const gEl = $("ah-exp-general-note");
            if (gEl) gEl.value = "";
            clog("Sent experiment ratings & notes to the agent.");
        }
    }

    // ------------------------------------------------------------------ Compare Two Images Modal
    function openCompareModal() {
        if (S.expPinned.length !== 2) return;
        S.compareOpen = true;
        S.compareZoom = 1;
        S.comparePan = { x: 0, y: 0 };
        S.compareSwipePct = 50;
        S.compareFlickerIdx = 0;
        renderCompareModal();
        clog(`Opened Compare modal for ${S.expPinned[0]} and ${S.expPinned[1]}.`);
    }

    function closeCompareModal() {
        const modal = $("ah-compare-modal");
        if (!modal || modal.hidden) return;
        S.compareOpen = false;
        modal.hidden = true;
    }

    function renderCompareModal() {
        const modal = $("ah-compare-modal");
        if (!modal) return;
        if (!S.compareOpen || S.expPinned.length !== 2) {
            modal.hidden = true;
            return;
        }
        modal.hidden = false;
        const cells = collectExperimentModel();
        const pair = S.expPinned.map((id) => cells.find((c) => c.id === id) || { id, diff: "—", seed: "—", src: "", fullSrc: "" });
        const [A, B] = pair;
        const tEl = $("ah-cmp-title");
        if (tEl) tEl.textContent = `Compare ${A.id} and ${B.id}`;
        const zBtn = $("ah-cmp-zoom-btn");
        if (zBtn) zBtn.textContent = `Sync zoom: ${S.compareSyncZoom ? "on" : "off"}`;

        modal.querySelectorAll("[data-cmp-mode]").forEach((b) => {
            const on = b.dataset.cmpMode === S.compareMode;
            b.classList.toggle("on", on);
            b.setAttribute("aria-pressed", on ? "true" : "false");
        });

        const stage = $("ah-cmp-stage");
        const hint = $("ah-cmp-hint");
        if (!stage) return;
        const tr = `transform:translate(${S.comparePan.x}px, ${S.comparePan.y}px) scale(${S.compareZoom})`;

        if (S.compareMode === "side") {
            stage.className = "ah-cmp-stage";
            stage.innerHTML = pair.map((c) => {
                const r = S.expRatings[c.id] || 0;
                const stars = [1, 2, 3, 4, 5].map((n) =>
                    `<button type="button" class="ah-star-btn${n <= r ? " on" : ""}" data-ah-star="${esc(c.id)}" data-val="${n}">${n <= r ? "★" : "☆"}</button>`
                ).join("");
                return (
                    `<figure class="ah-cmp-fig">` +
                    `<div class="ah-cmp-viewport" data-cmp-pan="1">` +
                    `<img src="${esc(c.fullSrc || c.src)}" alt="Image ${esc(c.id)}" style="${tr}">` +
                    `</div>` +
                    `<figcaption class="ah-cmp-cap">` +
                    `<span style="font:600 13px Jost,sans-serif;letter-spacing:.06em">${esc(c.id)} · ${esc(c.diff)} · seed ${esc(c.seed)}</span>` +
                    `<div class="ah-stars" style="justify-content:flex-start">${stars}</div>` +
                    `<input data-ah-note="${esc(c.id)}" value="${esc(S.expNotes[c.id] || "")}" placeholder="Your note…">` +
                    `</figcaption></figure>`
                );
            }).join("");
            if (hint) hint.textContent = "Scroll to zoom · drag to pan · double-click to reset zoom";
        } else if (S.compareMode === "swipe") {
            stage.className = "ah-cmp-stage";
            stage.innerHTML =
                `<div class="ah-cmp-swipe-box" id="ah-cmp-swipe-box">` +
                `<div class="ah-cmp-swipe-layer"><img src="${esc(B.fullSrc || B.src)}" alt="${esc(B.id)}" style="${tr}"></div>` +
                `<div class="ah-cmp-swipe-layer" style="clip-path:inset(0 ${100 - S.compareSwipePct}% 0 0)"><img src="${esc(A.fullSrc || A.src)}" alt="${esc(A.id)}" style="${tr}"></div>` +
                `<span class="ah-cmp-tag" style="left:14px">${esc(A.id)} · ${esc(A.diff)}</span>` +
                `<span class="ah-cmp-tag" style="right:14px">${esc(B.id)} · ${esc(B.diff)}</span>` +
                `<div class="ah-cmp-swipe-div" style="left:${S.compareSwipePct}%"><div class="ah-cmp-swipe-knob">↔</div></div>` +
                `</div>`;
            if (hint) hint.textContent = "Drag across the image to swipe between A and B · scroll to zoom";
        } else {
            const cur = pair[S.compareFlickerIdx % 2];
            stage.className = "ah-cmp-stage";
            stage.innerHTML =
                `<div class="ah-cmp-viewport" id="ah-cmp-flicker-box" data-cmp-pan="1" style="cursor:pointer">` +
                `<img src="${esc(cur.fullSrc || cur.src)}" alt="${esc(cur.id)}" style="${tr}">` +
                `<span class="ah-cmp-tag" style="left:14px">${esc(cur.id)} · ${esc(cur.diff)} (click or press Space to flip)</span>` +
                `</div>`;
            if (hint) hint.textContent = "Press Space or click the image to flicker between A and B";
        }
    }

    // ------------------------------------------------------------------ Drag and Drop Modal
    async function detectPngRecipe(file) {
        if (!file || !/\.png$/i.test(file.name)) return false;
        try {
            const slice = await file.slice(0, 262144).arrayBuffer();
            const text = new TextDecoder("latin1").decode(new Uint8Array(slice));
            return /tEXt(prompt|workflow)|iTXt(prompt|workflow)/i.test(text);
        } catch (e) {
            return false;
        }
    }

    function readImageDimensions(url) {
        return new Promise((resolve) => {
            const im = new Image();
            im.onload = () => resolve(`${im.naturalWidth} × ${im.naturalHeight}`);
            im.onerror = () => resolve("");
            im.src = url;
        });
    }

    async function openDropModalForFile(file) {
        if (!file) return;
        if (S.dropUrl) {
            try { URL.revokeObjectURL(S.dropUrl); } catch (e) { /* ignore */ }
        }
        S.dropFile = file;
        S.dropUrl = URL.createObjectURL(file);
        S.dropMore = false;
        S.dropCharPick = false;
        const [hasRecipe, dims] = await Promise.all([detectPngRecipe(file), readImageDimensions(S.dropUrl)]);
        S.dropHasRecipe = hasRecipe;
        S.dropDims = dims;
        renderDropModal();
        clog(`Opened drop dialog for ${file.name} (${dims || "image"}, recipe=${hasRecipe}).`);
    }

    function closeDropModal() {
        const modal = $("ah-drop-modal");
        if (modal) modal.hidden = true;
        if (S.dropUrl) {
            try { URL.revokeObjectURL(S.dropUrl); } catch (e) { /* ignore */ }
        }
        S.dropFile = null;
        S.dropUrl = "";
        S.dropCharPick = false;
    }

    function renderDropModal() {
        const modal = $("ah-drop-modal");
        if (!modal || !S.dropFile) return;
        modal.hidden = false;
        const thumb = $("ah-drop-thumb");
        if (thumb) thumb.src = S.dropUrl;
        const meta = $("ah-drop-meta");
        if (meta) {
            const bits = [S.dropFile.name];
            if (S.dropDims) bits.push(S.dropDims);
            bits.push(S.dropHasRecipe ? "has a ComfyUI recipe inside" : "image file");
            meta.textContent = bits.join(" · ");
        }
        const moreBtn = $("ah-drop-more-btn");
        const moreBox = $("ah-drop-more-grid");
        if (moreBtn) {
            moreBtn.setAttribute("aria-expanded", S.dropMore ? "true" : "false");
            moreBtn.innerHTML = `${ICONS.down} ${S.dropMore ? "Fewer options" : "More options"}`;
        }
        if (moreBox) moreBox.hidden = !S.dropMore;

        const charBox = $("ah-drop-char-box");
        if (charBox) charBox.hidden = !S.dropCharPick;
    }

    async function uploadDroppedAsReference(file) {
        const b64 = await fileToBase64(file);
        const res = await apiJson("/api/reference-images", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ filename: file.name, data_base64: b64 }),
        });
        if (!res || !res.filename) throw new Error((res && res.error) || "Upload failed");
        return res.filename;
    }

    async function handleDropAction(act) {
        const file = S.dropFile;
        if (!file) return;
        try {
            if (act === "attach") {
                const stored = await uploadDroppedAsReference(file);
                if (typeof window.addAttachment === "function") window.addAttachment([stored], "reference", file.name, "image");
                closeDropModal();
                AH.toast("Attached to the chat as a reference");
            } else if (act === "recipe") {
                closeDropModal();
                if (typeof window.importRecipeFile === "function") {
                    await window.importRecipeFile(file);
                } else {
                    const b64 = await fileToBase64(file);
                    await apiJson("/api/recipes/import", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ filename: file.name, data_base64: b64 }),
                    });
                    AH.goView("library");
                    AH.toast("Recipe imported");
                }
            } else if (act === "animate") {
                const stored = await uploadDroppedAsReference(file);
                if (typeof window.addAttachment === "function") window.addAttachment([stored], "reference", file.name, "image");
                closeDropModal();
                const inp = $("assistant-input");
                if (inp) {
                    inp.value = "Animate this image into a short smooth video";
                    inp.dispatchEvent(new Event("input", { bubbles: true }));
                    inp.focus();
                }
            } else if (act === "background") {
                closeDropModal();
                if (typeof AH.setBackgroundFromBlob === "function") {
                    await AH.setBackgroundFromBlob(file, file.name);
                }
            } else if (act === "starting") {
                const stored = await uploadDroppedAsReference(file);
                if (typeof window.addAttachment === "function") window.addAttachment([stored], "reference", file.name, "image");
                closeDropModal();
                const inp = $("assistant-input");
                if (inp) {
                    inp.value = "Use this attached image as the starting image (img2img) and ";
                    inp.dispatchEvent(new Event("input", { bubbles: true }));
                    inp.focus();
                }
            } else if (act === "character") {
                const cRes = await apiJson("/api/characters").catch(() => ({ characters: [] }));
                const chars = Array.isArray(cRes.characters) ? cRes.characters : [];
                S.dropCharPick = true;
                renderDropModal();
                const sel = $("ah-drop-char-select");
                if (sel) {
                    sel.innerHTML = chars.length
                        ? chars.map((c) => `<option value="${esc(c.id)}">${esc(c.name || c.id)}</option>`).join("")
                        : `<option value="">(No characters yet)</option>`;
                }
            } else if (act === "character-confirm") {
                const sel = $("ah-drop-char-select");
                const cid = sel ? sel.value : "";
                if (!cid) { AH.toast("Create a character in the Characters tab first.", "error"); return; }
                const stored = await uploadDroppedAsReference(file);
                const cRes = await apiJson("/api/characters").catch(() => ({ characters: [] }));
                const cur = (cRes.characters || []).find((c) => c.id === cid);
                const refs = Array.isArray(cur && cur.reference_images) ? cur.reference_images.slice() : [];
                if (!refs.includes(stored)) refs.push(stored);
                await apiJson(`/api/characters/${encodeURIComponent(cid)}`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ reference_images: refs }),
                });
                closeDropModal();
                AH.toast(`Added image to character ${cur ? cur.name : ""}`);
            } else if (act === "training") {
                const stored = await uploadDroppedAsReference(file);
                if (typeof window.addAttachment === "function") window.addAttachment([stored], "reference", file.name, "image");
                closeDropModal();
                AH.goView("characters");
                AH.toast("Image saved to references — open Train a person to include it.");
            } else if (act === "gallery") {
                const b64 = await fileToBase64(file);
                await apiJson("/api/saved-references", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        name: file.name.replace(/\.[^.]+$/, ""),
                        category: "Reference",
                        sources: [{ kind: "upload", filename: file.name, data_base64: b64 }],
                    }),
                });
                closeDropModal();
                AH.toast("Saved image to Saved References");
            }
        } catch (err) {
            AH.toast("Action failed: " + (err && err.message || err), "error");
        }
    }

    // ------------------------------------------------------------------ Notifications & Taskbar Progress
    function setTaskbarProgress(fraction) {
        try {
            const api = window.pywebview && window.pywebview.api;
            if (!api) return;
            if (typeof api.set_taskbar_progress === "function") {
                api.set_taskbar_progress(fraction);
            } else if (api.window && typeof api.window.set_taskbar_progress === "function") {
                api.window.set_taskbar_progress(fraction);
            }
        } catch (e) { /* never fail UI */ }
    }

    function sendDesktopNotification(title, body) {
        if (!S.notifEnabled || typeof Notification === "undefined") return;
        try {
            if (Notification.permission === "granted") {
                new Notification(title, { body });
            } else if (Notification.permission === "default") {
                Notification.requestPermission().then((p) => {
                    if (p === "granted") new Notification(title, { body });
                }).catch(() => {});
            }
        } catch (e) { /* ignore */ }
    }

    function updateProgressAndNotifications() {
        const jobs = S.queueJobs || [];
        const active = jobs.filter((j) => j.status === "pending" || j.status === "preparing" || j.status === "generating");
        const st = S.podStatus || window.__lastPodStatus || {};
        const podStatus = String(st.status || "offline").toLowerCase();

        // Taskbar progress
        if (active.length) {
            const running = active.find((j) => j.status === "generating" || j.status === "preparing");
            const live = running ? jobLiveDetail() : { pct: 10 };
            const doneN = jobs.filter((j) => j.status === "done").length;
            const totalN = jobs.length || 1;
            const frac = Math.min(0.99, Math.max(0.05, (doneN + (live.pct / 100)) / totalN));
            setTaskbarProgress(frac);
        } else {
            setTaskbarProgress(-1);
        }

        // Batch finished notification
        if (S.lastActiveJobsCount > 0 && active.length === 0) {
            const doneCount = jobs.filter((j) => j.status === "done").length;
            const failedCount = jobs.filter((j) => j.status === "failed").length;
            if (doneCount > 0) {
                sendDesktopNotification(
                    "Generation finished",
                    `${doneCount} image${doneCount === 1 ? "" : "s"} saved${failedCount ? ` (${failedCount} failed)` : ""}.`
                );
            }
        }
        S.lastActiveJobsCount = active.length;

        // Pod failure notification
        if (podStatus === "error" && (S.lastPodState !== "error" || S.lastPodError !== st.error)) {
            sendDesktopNotification("Pod failed", String(st.error || "Check the dashboard logs for details."));
        }
        S.lastPodState = podStatus;
        S.lastPodError = st.error || "";
    }

    // ------------------------------------------------------------------ Polling & Refresh
    async function refreshOutputsData() {
        if (!AH.isOn()) return;
        try {
            const [podRes, qRes] = await Promise.all([
                apiJson("/api/pod/status").catch(() => window.__lastPodStatus || null),
                apiJson("/api/queue").catch(() => null),
            ]);
            if (podRes) S.podStatus = podRes;
            if (qRes && Array.isArray(qRes.jobs)) S.queueJobs = qRes.jobs;

            const legacyAuto = $("queue-auto-terminate");
            if (legacyAuto) S.autoTerminate = !!legacyAuto.checked;

            const pst = String((S.podStatus && S.podStatus.status) || "offline").toLowerCase();
            if (pst === "starting" || (pst === "running" && !S.podStatus.comfy_ready)) {
                S.liveDownloads = await apiJson("/api/pod/live-downloads").catch(() => ({ active: [], done: [], failed: [] }));
            } else {
                S.liveDownloads = { active: [], done: [], failed: [] };
            }

            if (isExpMode()) {
                const expRes = await apiJson("/api/experiments").catch(() => null);
                if (expRes && Array.isArray(expRes.groups)) S.experiments = expRes.groups;
            }
        } catch (e) { /* keep last snapshot */ }

        renderOutputsPanel();
        updateProgressAndNotifications();
    }

    function renderOutputsPanel() {
        renderPodCard();
        renderOutputsTimeline();
    }

    // ------------------------------------------------------------------ DOM Injection & Event Wiring
    function buildCreateDom() {
        const view = $("view-chat");
        const chatPanel = $("assistant-panel");
        if (!view || !chatPanel) return;

        // 1. Sessions Rail
        if (!$("ah-sessions-panel")) {
            const ses = document.createElement("nav");
            ses.id = "ah-sessions-panel";
            ses.className = "ah-g";
            ses.setAttribute("aria-label", "Sessions");
            ses.innerHTML =
                `<div class="ah-ses-full">` +
                `<div class="ah-ses-head"><h2 class="ah-serif">Sessions</h2><button type="button" class="ah-b" id="ah-ses-collapse-btn" aria-label="Collapse sessions" data-tip="Collapse · Ctrl B" style="padding:0 12px">${ICONS.sidebar}</button></div>` +
                `<div class="ah-ses-controls">` +
                `<button type="button" class="ah-b ah-accent" id="ah-ses-new-btn" data-tip="New session · Ctrl N">${ICONS.plus}New session</button>` +
                `<label class="ah-ses-search">${ICONS.search}<input id="ah-ses-search-input" aria-label="Search sessions" placeholder="Search sessions"></label>` +
                `</div>` +
                `<div class="ah-scroll ah-ses-list" id="ah-ses-list"></div>` +
                `</div>` +
                `<div class="ah-ses-slim">` +
                `<button type="button" class="ah-b" id="ah-ses-expand-btn" aria-label="Expand sessions" data-tip="Sessions · Ctrl B" style="width:44px;padding:0">${ICONS.sidebar}</button>` +
                `<button type="button" class="ah-b ah-accent" id="ah-ses-slim-new-btn" aria-label="New session" data-tip="New session · Ctrl N" style="width:44px;padding:0">${ICONS.plus}</button>` +
                `<div class="ah-ses-divider"></div>` +
                `<div id="ah-ses-slim-dots" style="display:flex;flex-direction:column;align-items:center;gap:10px"></div>` +
                `</div>`;
            view.insertBefore(ses, chatPanel);
        }

        // 2. Chat Header Session Title & Composer "@" Picker
        const hdr = chatPanel.querySelector(".assistant-header");
        if (hdr && !$("ah-chat-title-wrap")) {
            const wrap = document.createElement("div");
            wrap.className = "ah-chat-title-wrap";
            wrap.id = "ah-chat-title-wrap";
            wrap.innerHTML =
                `<div class="ah-chat-title-row">` +
                `<h1 class="ah-serif" id="ah-session-title" title="Click to rename">New session</h1>` +
                `<input id="ah-session-title-input" hidden aria-label="Rename session">` +
                `</div>` +
                `<div id="ah-session-sub">Click title to rename · auto-names on first prompt</div>`;
            hdr.insertBefore(wrap, hdr.firstChild);

            const narrowOut = document.createElement("button");
            narrowOut.type = "button";
            narrowOut.id = "ah-narrow-outputs-btn";
            narrowOut.className = "ah-b ah-outline";
            narrowOut.textContent = "Outputs";
            narrowOut.addEventListener("click", () => html.classList.add("ah-narrow-outputs"));
            const hdrBtns = hdr.querySelector(".assistant-header-buttons");
            if (hdrBtns) hdrBtns.insertBefore(narrowOut, hdrBtns.firstChild);
        }

        const inputRow = chatPanel.querySelector(".assistant-input-row");
        const attachWrap = $("attach-wrap");
        if (inputRow && !$("ah-char-picker-btn")) {
            const charBtn = document.createElement("button");
            charBtn.type = "button";
            charBtn.id = "ah-char-picker-btn";
            charBtn.className = "ah-b";
            charBtn.setAttribute("aria-label", "Pick a character");
            charBtn.setAttribute("data-tip", "Pick a character · @");
            charBtn.innerHTML = ICONS.people;
            if (attachWrap && attachWrap.nextSibling) {
                inputRow.insertBefore(charBtn, attachWrap.nextSibling);
            } else {
                inputRow.insertBefore(charBtn, inputRow.firstChild);
            }

            const pop = document.createElement("div");
            pop.id = "ah-char-popover";
            pop.className = "ah-gs";
            pop.hidden = true;
            pop.innerHTML =
                `<div class="ah-char-pop-head"><span>Characters & body types</span><button type="button" id="ah-char-pop-close" class="ah-b" style="min-height:24px;padding:0 6px;font-size:12px">✕</button></div>` +
                `<div class="ah-char-pop-list" id="ah-char-pop-list"></div>`;
            inputRow.appendChild(pop);
        }

        // 3. Outputs Panel
        if (!$("ah-outputs-panel")) {
            const out = document.createElement("aside");
            out.id = "ah-outputs-panel";
            out.className = "ah-g";
            out.setAttribute("aria-label", "Outputs");
            out.innerHTML =
                `<div class="ah-out-head">` +
                `<h2 class="ah-serif">Outputs</h2>` +
                `<button type="button" class="ah-b ah-out-head-btn" id="ah-exp-toggle-btn" aria-pressed="false" data-tip="Switch to Experiment comparison grid">${ICONS.flask}Experiment</button>` +
                `<button type="button" class="ah-b ah-out-head-btn" id="ah-review-btn" data-tip="Quick review · R">Review</button>` +
                `<button type="button" class="ah-b" id="ah-out-close-btn" aria-label="Close outputs">${ICONS.close}</button>` +
                `</div>` +
                `<div class="ah-scroll" id="ah-outputs-scroll">` +
                `<section class="ah-gs" id="ah-pod-card"></section>` +
                `<div id="ah-outputs-timeline" style="display:flex;flex-direction:column;gap:12px"></div>` +
                `</div>` +
                `<div class="ah-gs" id="ah-exp-bar" hidden>` +
                `<div class="ah-exp-bar-top">` +
                `<span id="ah-exp-summary">0 rated · 0 pinned</span>` +
                `<button type="button" class="ah-b ah-outline" id="ah-exp-compare-btn" disabled style="min-height:32px;padding:0 12px;font-size:12.5px">Compare A and B</button>` +
                `</div>` +
                `<div class="ah-exp-bar-row">` +
                `<textarea id="ah-exp-general-note" rows="2" aria-label="General comments on this round" placeholder="General comments on this round — anything that isn't about one image"></textarea>` +
                `<button type="button" class="ah-b ah-accent" id="ah-exp-send-btn">${ICONS.send}Send to the agent</button>` +
                `</div></div>`;
            view.appendChild(out);
        }

        // 4. Compare Two Images Modal
        if (!$("ah-compare-modal")) {
            const cmp = document.createElement("div");
            cmp.id = "ah-compare-modal";
            cmp.setAttribute("role", "dialog");
            cmp.setAttribute("aria-label", "Compare two images");
            cmp.hidden = true;
            cmp.innerHTML =
                `<div class="ah-cmp-head">` +
                `<span class="ah-serif ah-cmp-title" id="ah-cmp-title">Compare A and B</span>` +
                `<div class="ah-cmp-seg" role="group" aria-label="Compare mode">` +
                `<button type="button" class="ah-b on" data-cmp-mode="side" aria-pressed="true">Side by side</button>` +
                `<button type="button" class="ah-b" data-cmp-mode="swipe" aria-pressed="false">Swipe</button>` +
                `<button type="button" class="ah-b" data-cmp-mode="flicker" aria-pressed="false">Flicker</button>` +
                `</div>` +
                `<button type="button" class="ah-b ah-cmp-head-btn" id="ah-cmp-zoom-btn">Sync zoom: on</button>` +
                `<button type="button" class="ah-b ah-cmp-head-btn" id="ah-cmp-close-btn">Done <span class="ah-kbd" style="color:rgba(251,239,234,.75)">Esc</span></button>` +
                `</div>` +
                `<div class="ah-cmp-stage" id="ah-cmp-stage"></div>` +
                `<span class="ah-cmp-hint" id="ah-cmp-hint"></span>`;
            document.body.appendChild(cmp);
        }

        // 5. Drag & Drop Halo + Modal
        if (!$("ah-drop-halo")) {
            const halo = document.createElement("div");
            halo.id = "ah-drop-halo";
            halo.hidden = true;
            halo.innerHTML = `<span class="ah-serif">Drop image to use it…</span>`;
            document.body.appendChild(halo);
        }
        if (!$("ah-drop-modal")) {
            const dm = document.createElement("div");
            dm.id = "ah-drop-modal";
            dm.setAttribute("role", "dialog");
            dm.setAttribute("aria-label", "What should I do with this image?");
            dm.hidden = true;
            dm.innerHTML =
                `<button type="button" class="ah-drop-backdrop" id="ah-drop-backdrop" aria-label="Cancel"></button>` +
                `<div class="ah-gs ah-drop-dialog">` +
                `<div class="ah-drop-head"><img id="ah-drop-thumb" class="ah-drop-thumb ah-hid-img" alt="">` +
                `<div style="flex:1;min-width:0"><h2 class="ah-serif ah-drop-title">What should I do with this image?</h2><p class="ah-drop-meta" id="ah-drop-meta"></p></div></div>` +
                `<div class="ah-drop-grid">` +
                `<button type="button" class="ah-drop-opt primary" data-drop-act="attach"><span class="ah-drop-opt-lbl">Attach to the chat as a reference</span><span class="ah-drop-opt-hint">The agent sees it and uses it in your next reply</span></button>` +
                `<button type="button" class="ah-drop-opt" data-drop-act="recipe"><span class="ah-drop-opt-lbl">Import its recipe</span><span class="ah-drop-opt-hint">Save its prompt, model, and LoRAs into your Library</span></button>` +
                `<button type="button" class="ah-drop-opt" data-drop-act="animate"><span class="ah-drop-opt-lbl">Animate it</span><span class="ah-drop-opt-hint">Turn this picture into a short video clip</span></button>` +
                `<button type="button" class="ah-drop-opt" data-drop-act="background"><span class="ah-drop-opt-lbl">Set as background</span><span class="ah-drop-opt-hint">Use this image as the After Hours backdrop</span></button>` +
                `</div>` +
                `<button type="button" class="ah-b" id="ah-drop-more-btn" aria-expanded="false" style="align-self:flex-start;color:var(--dim)">${ICONS.down} More options</button>` +
                `<div class="ah-drop-grid" id="ah-drop-more-grid" hidden>` +
                `<button type="button" class="ah-drop-opt more" data-drop-act="starting"><span class="ah-drop-opt-lbl">Use as the starting image</span><span class="ah-drop-opt-hint">Start img2img variations from this frame</span></button>` +
                `<button type="button" class="ah-drop-opt more" data-drop-act="character"><span class="ah-drop-opt-lbl">Add to a character</span><span class="ah-drop-opt-hint">Save as a reference photo for an existing character</span></button>` +
                `<button type="button" class="ah-drop-opt more" data-drop-act="training"><span class="ah-drop-opt-lbl">Add to a training set</span><span class="ah-drop-opt-hint">Stage this photo for LoRA character training</span></button>` +
                `<button type="button" class="ah-drop-opt more" data-drop-act="gallery"><span class="ah-drop-opt-lbl">Just add it to the gallery</span><span class="ah-drop-opt-hint">Store in Saved References without starting a run</span></button>` +
                `</div>` +
                `<div class="ah-drop-char-pick" id="ah-drop-char-box" hidden>` +
                `<label style="font-size:12.5px;color:var(--dim)" for="ah-drop-char-select">Pick a character:</label>` +
                `<div style="display:flex;gap:8px"><select class="input" id="ah-drop-char-select" style="flex:1"></select>` +
                `<button type="button" class="ah-b ah-accent" data-drop-act="character-confirm">Add photo</button></div>` +
                `</div></div>`;
            document.body.appendChild(dm);
        }

        initCreateHandles();
    }

    function wireEvents() {
        // Sessions rail events
        $("ah-ses-collapse-btn")?.addEventListener("click", () => toggleRail(false));
        $("ah-ses-expand-btn")?.addEventListener("click", () => toggleRail(true));
        $("ah-ses-new-btn")?.addEventListener("click", () => createNewSession(false));
        $("ah-ses-slim-new-btn")?.addEventListener("click", () => createNewSession(false));
        $("ah-ses-search-input")?.addEventListener("input", (e) => {
            S.searchQuery = e.target.value || "";
            renderSessionsRail();
        });
        $("ah-sessions-panel")?.addEventListener("click", (e) => {
            const del = e.target.closest("[data-ses-del]");
            if (del) {
                e.stopPropagation();
                deleteSession(del.dataset.sesDel);
                return;
            }
            const row = e.target.closest("[data-ses-id]");
            if (row) switchSession(row.dataset.sesId);
        });

        // Inline session rename
        const titleEl = $("ah-session-title");
        const titleInp = $("ah-session-title-input");
        if (titleEl && titleInp) {
            titleEl.addEventListener("click", () => {
                const cur = currentSessionObj();
                titleInp.value = (cur && cur.title) || titleEl.textContent || "";
                titleEl.hidden = true;
                titleInp.hidden = false;
                titleInp.focus();
                titleInp.select();
            });
            const commitRename = async () => {
                if (titleInp.hidden) return;
                const val = (titleInp.value || "").trim();
                titleInp.hidden = true;
                titleEl.hidden = false;
                if (val && S.activeId) {
                    try {
                        await apiJson(`/api/sessions/${encodeURIComponent(S.activeId)}`, {
                            method: "PATCH",
                            headers: { "Content-Type": "application/json" },
                            body: JSON.stringify({ title: val, named_by_ai: false }),
                        });
                        await loadSessions();
                    } catch (e) { /* ignore */ }
                }
            };
            titleInp.addEventListener("blur", commitRename);
            titleInp.addEventListener("keydown", (e) => {
                if (e.key === "Enter") { e.preventDefault(); commitRename(); }
                else if (e.key === "Escape") { titleInp.hidden = true; titleEl.hidden = false; }
            });
        }

        // Auto-name on first prompt send
        const sendBtn = $("assistant-send");
        const chatInput = $("assistant-input");
        if (sendBtn && chatInput) {
            sendBtn.addEventListener("click", () => {
                const text = (chatInput.value || "").trim();
                if (text) maybeAutonameFromPrompt(text);
            }, true);
            chatInput.addEventListener("keydown", (e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                    const text = (chatInput.value || "").trim();
                    if (text) maybeAutonameFromPrompt(text);
                }
            }, true);
        }

        // Character "@" picker
        $("ah-char-picker-btn")?.addEventListener("click", (e) => {
            e.stopPropagation();
            openCharPopover();
        });
        $("ah-char-pop-close")?.addEventListener("click", () => {
            const p = $("ah-char-popover");
            if (p) p.hidden = true;
        });
        $("ah-char-popover")?.addEventListener("click", (e) => {
            const item = e.target.closest("[data-char-insert]");
            if (!item) return;
            insertTextIntoComposer(item.dataset.charInsert);
            $("ah-char-popover").hidden = true;
        });
        document.addEventListener("click", (e) => {
            const pop = $("ah-char-popover");
            if (pop && !pop.hidden && !pop.contains(e.target) && e.target.id !== "ah-char-picker-btn" && !e.target.closest("#ah-char-picker-btn")) {
                pop.hidden = true;
            }
        });

        // Outputs panel actions
        $("ah-out-close-btn")?.addEventListener("click", () => html.classList.remove("ah-narrow-outputs"));
        $("ah-review-btn")?.addEventListener("click", () => {
            clog("Opened Quick Review from Outputs header.");
            window.dispatchEvent(new CustomEvent("ah-open-review"));
        });
        $("ah-exp-toggle-btn")?.addEventListener("click", () => {
            S.expOverride = !isExpMode();
            animateCreateLayout();
            applyLayout();
            renderOutputsPanel();
            clog(`Experiment mode ${S.expOverride ? "ON" : "OFF"}.`);
        });
        $("ah-exp-compare-btn")?.addEventListener("click", openCompareModal);
        $("ah-exp-send-btn")?.addEventListener("click", sendExperimentFeedbackToAgent);
        $("ah-exp-general-note")?.addEventListener("input", (e) => { S.expGeneralNote = e.target.value; });

        // Pod card clicks (auto-stop switch, stray stop)
        $("ah-pod-card")?.addEventListener("click", (e) => {
            if (e.target.closest("#ah-autostop-switch")) {
                toggleAutoTerminate();
                return;
            }
            if (e.target.closest("#ah-stray-stop-btn")) {
                const btns = Array.from(document.querySelectorAll("#stray-pod-rows button"));
                btns.forEach((b) => b.click());
            }
        });

        // Timeline & Experiment grid delegation
        $("ah-outputs-timeline")?.addEventListener("click", async (e) => {
            const approveBtn = e.target.closest("[data-ah-plan-approve]");
            if (approveBtn) {
                const pc = document.querySelector(`[data-ah-plan-idx="${approveBtn.dataset.ahPlanApprove}"]`);
                const real = pc && Array.from(pc.querySelectorAll("button")).find((b) => /approve/i.test(b.textContent || "") && !b.disabled && !isHiddenInline(b));
                if (real) real.click();
                renderOutputsTimeline();
                return;
            }
            const denyBtn = e.target.closest("[data-ah-plan-deny]");
            if (denyBtn) {
                const pc = document.querySelector(`[data-ah-plan-idx="${denyBtn.dataset.ahPlanDeny}"]`);
                const real = pc && Array.from(pc.querySelectorAll("button")).find((b) => /deny|cancel/i.test(b.textContent || "") && !b.disabled && !isHiddenInline(b));
                if (real) real.click();
                renderOutputsTimeline();
                return;
            }
            const detBtn = e.target.closest("[data-ah-toggle-details]");
            if (detBtn) {
                const k = detBtn.dataset.ahToggleDetails;
                S.expandedCards[k] = !S.expandedCards[k];
                renderOutputsTimeline();
                return;
            }
            const cancelBtn = e.target.closest("[data-ah-cancel-job]");
            if (cancelBtn) {
                try {
                    await apiJson(`/api/queue/${encodeURIComponent(cancelBtn.dataset.ahCancelJob)}/cancel`, { method: "POST" });
                    await refreshOutputsData();
                } catch (err) { AH.toast("Cancel failed: " + (err && err.message || err), "error"); }
                return;
            }
            const retryBtn = e.target.closest("[data-ah-retry-job]");
            if (retryBtn) {
                const jid = retryBtn.dataset.ahRetryJob;
                const job = S.queueJobs.find((x) => x.job_id === jid);
                if (job) {
                    try {
                        await apiJson("/api/queue", {
                            method: "POST",
                            headers: { "Content-Type": "application/json" },
                            body: JSON.stringify({
                                source: job.source || "user",
                                models: job.models || [],
                                params: job.params || {},
                                recipe_id: job.recipe_id || "",
                                workflow: job.workflow || null,
                            }),
                        });
                        AH.toast("Re-queued image");
                        await refreshOutputsData();
                    } catch (err) { AH.toast("Retry failed: " + (err && err.message || err), "error"); }
                }
                return;
            }
            const moreBtn = e.target.closest("[data-ah-more-like]");
            if (moreBtn) {
                const job = S.queueJobs.find((x) => x.job_id === moreBtn.dataset.ahMoreLike);
                const inp = $("assistant-input");
                if (inp) {
                    const p = (job && job.params) || {};
                    const label = p.post_title || (p.prompt ? String(p.prompt).slice(0, 60) : "that image");
                    const seedNote = p.seed != null ? ` (keeping light & vibe near seed ${p.seed})` : "";
                    inp.value = `2 more images like "${label}"${seedNote}: `;
                    inp.dispatchEvent(new Event("input", { bubbles: true }));
                    inp.focus();
                }
                return;
            }
            const openThumb = e.target.closest("[data-ah-open-output]");
            if (openThumb) {
                const name = openThumb.dataset.ahOpenOutput;
                if (name && typeof window.openViewerByFilename === "function") {
                    window.openViewerByFilename(name).catch(() => {});
                }
                return;
            }
            const pinBtn = e.target.closest("[data-ah-pin]");
            if (pinBtn) {
                const id = pinBtn.dataset.ahPin;
                S.expPinned = S.expPinned.includes(id)
                    ? S.expPinned.filter((x) => x !== id)
                    : S.expPinned.concat(id).slice(-2);
                renderOutputsTimeline();
                return;
            }
            const starBtn = e.target.closest("[data-ah-star]");
            if (starBtn) {
                const id = starBtn.dataset.ahStar;
                const val = Number(starBtn.dataset.val || 0);
                S.expRatings[id] = S.expRatings[id] === val ? 0 : val;
                renderOutputsTimeline();
            }
        });
        $("ah-outputs-timeline")?.addEventListener("input", (e) => {
            const noteInp = e.target.closest("[data-ah-note]");
            if (noteInp) {
                S.expNotes[noteInp.dataset.ahNote] = noteInp.value;
                updateExpBottomBar();
            }
        });

        // Compare modal events
        const cmpModal = $("ah-compare-modal");
        if (cmpModal) {
            cmpModal.addEventListener("click", (e) => {
                if (e.target.closest("#ah-cmp-close-btn")) { closeCompareModal(); return; }
                const modeBtn = e.target.closest("[data-cmp-mode]");
                if (modeBtn) {
                    S.compareMode = modeBtn.dataset.cmpMode;
                    renderCompareModal();
                    return;
                }
                if (e.target.closest("#ah-cmp-zoom-btn")) {
                    S.compareSyncZoom = !S.compareSyncZoom;
                    renderCompareModal();
                    return;
                }
                const starBtn = e.target.closest("[data-ah-star]");
                if (starBtn) {
                    const id = starBtn.dataset.ahStar;
                    const val = Number(starBtn.dataset.val || 0);
                    S.expRatings[id] = S.expRatings[id] === val ? 0 : val;
                    renderCompareModal();
                    renderOutputsTimeline();
                    return;
                }
                if (S.compareMode === "flicker" && e.target.closest("#ah-cmp-flicker-box")) {
                    S.compareFlickerIdx = (S.compareFlickerIdx + 1) % 2;
                    renderCompareModal();
                }
            });
            cmpModal.addEventListener("input", (e) => {
                const noteInp = e.target.closest("[data-ah-note]");
                if (noteInp) {
                    S.expNotes[noteInp.dataset.ahNote] = noteInp.value;
                    updateExpBottomBar();
                }
            });
            cmpModal.addEventListener("wheel", (e) => {
                if (!e.target.closest(".ah-cmp-viewport, .ah-cmp-swipe-box")) return;
                e.preventDefault();
                const delta = e.deltaY < 0 ? 0.2 : -0.2;
                S.compareZoom = Math.max(1, Math.min(5, Math.round((S.compareZoom + delta) * 10) / 10));
                if (S.compareZoom === 1) S.comparePan = { x: 0, y: 0 };
                cmpModal.querySelectorAll(".ah-cmp-viewport img, .ah-cmp-swipe-layer img").forEach((im) => {
                    im.style.transform = `translate(${S.comparePan.x}px, ${S.comparePan.y}px) scale(${S.compareZoom})`;
                });
            }, { passive: false });
            cmpModal.addEventListener("dblclick", (e) => {
                if (!e.target.closest(".ah-cmp-viewport, .ah-cmp-swipe-box")) return;
                S.compareZoom = 1;
                S.comparePan = { x: 0, y: 0 };
                renderCompareModal();
            });
            cmpModal.addEventListener("pointerdown", (e) => {
                const swipeBox = e.target.closest("#ah-cmp-swipe-box");
                if (swipeBox) {
                    const upd = (ev) => {
                        const r = swipeBox.getBoundingClientRect();
                        S.compareSwipePct = Math.max(5, Math.min(95, ((ev.clientX - r.left) / Math.max(1, r.width)) * 100));
                        const div = swipeBox.querySelector(".ah-cmp-swipe-div");
                        const topLayer = swipeBox.querySelectorAll(".ah-cmp-swipe-layer")[1];
                        if (div) div.style.left = `${S.compareSwipePct}%`;
                        if (topLayer) topLayer.style.clipPath = `inset(0 ${100 - S.compareSwipePct}% 0 0)`;
                    };
                    upd(e);
                    const up = () => { window.removeEventListener("pointermove", upd); window.removeEventListener("pointerup", up); };
                    window.addEventListener("pointermove", upd);
                    window.addEventListener("pointerup", up);
                    return;
                }
                const vp = e.target.closest("[data-cmp-pan]");
                if (vp && S.compareZoom > 1) {
                    const x0 = e.clientX - S.comparePan.x;
                    const y0 = e.clientY - S.comparePan.y;
                    const mv = (ev) => {
                        S.comparePan = { x: ev.clientX - x0, y: ev.clientY - y0 };
                        cmpModal.querySelectorAll(".ah-cmp-viewport img").forEach((im) => {
                            im.style.transform = `translate(${S.comparePan.x}px, ${S.comparePan.y}px) scale(${S.compareZoom})`;
                        });
                    };
                    const up = () => { window.removeEventListener("pointermove", mv); window.removeEventListener("pointerup", up); };
                    window.addEventListener("pointermove", mv);
                    window.addEventListener("pointerup", up);
                }
            });
        }

        // Drag and Drop modal & window file drag
        $("ah-drop-backdrop")?.addEventListener("click", closeDropModal);
        $("ah-drop-more-btn")?.addEventListener("click", () => {
            S.dropMore = !S.dropMore;
            renderDropModal();
        });
        $("ah-drop-modal")?.addEventListener("click", (e) => {
            const btn = e.target.closest("[data-drop-act]");
            if (btn) handleDropAction(btn.dataset.dropAct);
        });

        let dragDepth = 0;
        const hasImageFiles = (dt) => dt && Array.from(dt.types || []).includes("Files");
        window.addEventListener("dragenter", (e) => {
            if (!AH.isOn() || !hasImageFiles(e.dataTransfer)) return;
            e.preventDefault();
            dragDepth += 1;
            const halo = $("ah-drop-halo");
            if (halo) halo.hidden = false;
        });
        window.addEventListener("dragover", (e) => {
            if (!AH.isOn() || !hasImageFiles(e.dataTransfer)) return;
            e.preventDefault();
        });
        window.addEventListener("dragleave", () => {
            if (dragDepth > 0) dragDepth -= 1;
            if (dragDepth === 0) {
                const halo = $("ah-drop-halo");
                if (halo) halo.hidden = true;
            }
        });
        window.addEventListener("drop", (e) => {
            const halo = $("ah-drop-halo");
            if (halo) halo.hidden = true;
            dragDepth = 0;
            if (!AH.isOn()) return;
            const files = e.dataTransfer && e.dataTransfer.files;
            if (!files || !files.length) return;
            const img = Array.from(files).find((f) => /\.(png|jpe?g|webp|gif|bmp)$/i.test(f.name) || (f.type || "").startsWith("image/"));
            if (!img) return;
            e.preventDefault();
            openDropModalForFile(img);
        });

        // Keyboard shortcuts
        window.addEventListener("keydown", (e) => {
            if (!AH.isOn()) return;
            if (e.key === "Escape") {
                if (S.compareOpen) { e.preventDefault(); closeCompareModal(); return; }
                const dm = $("ah-drop-modal");
                if (dm && !dm.hidden) { e.preventDefault(); closeDropModal(); return; }
                const pop = $("ah-char-popover");
                if (pop && !pop.hidden) { e.preventDefault(); pop.hidden = true; return; }
            }
            if (S.compareOpen && S.compareMode === "flicker" && e.code === "Space") {
                const tag = (e.target && e.target.tagName) || "";
                if (tag !== "INPUT" && tag !== "TEXTAREA") {
                    e.preventDefault();
                    S.compareFlickerIdx = (S.compareFlickerIdx + 1) % 2;
                    renderCompareModal();
                    return;
                }
            }
            if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey) {
                const k = String(e.key || "").toLowerCase();
                if (k === "b") { e.preventDefault(); toggleRail(); }
                else if (k === "n") { e.preventDefault(); createNewSession(false); }
            }
        }, true);

        // Observe legacy DOM containers so Outputs updates immediately as plans/progress/images arrive
        const watch = (el, fn) => { if (el) new MutationObserver(fn).observe(el, { childList: true, subtree: true, attributes: true, attributeFilter: ["class", "style", "hidden"] }); };
        watch($("chat-gen-list"), () => { renderOutputsPanel(); syncActiveSessionSnapshot(); });
        watch($("queue-list"), () => { refreshOutputsData(); });
        watch($("status-text"), () => { refreshOutputsData(); });
        watch($("assistant-messages"), () => {
            clearTimeout(wireEvents._snapT);
            wireEvents._snapT = setTimeout(syncActiveSessionSnapshot, 800);
        });

        // Layout resize & look listeners
        const vc = $("view-chat");
        if (vc && window.ResizeObserver) new ResizeObserver(scheduleLayout).observe(vc);
        window.addEventListener("resize", scheduleLayout);
        window.addEventListener("ah-look", () => {
            scheduleLayout();
            if (AH.isOn()) refreshOutputsData();
        });

        // Command bar integration
        AH.addSource(() => [
            { group: "Sessions", label: "New chat session", hint: "Ctrl N", kw: "new session chat fresh", run: () => createNewSession(false) },
            { group: "Sessions", label: "New experiment session", hint: "experiment", kw: "new experiment session test", run: () => createNewSession(true) },
            { group: "Sessions", label: S.railOpen ? "Collapse sessions rail" : "Expand sessions rail", hint: "Ctrl B", kw: "collapse expand sessions sidebar rail", run: () => toggleRail() },
            {
                group: "Look and layout",
                label: S.notifEnabled ? "Turn desktop notifications off" : "Turn desktop notifications on",
                hint: "alerts",
                kw: "notifications desktop alerts batch done",
                run: () => {
                    S.notifEnabled = !S.notifEnabled;
                    try { localStorage.setItem("ahNotif", S.notifEnabled ? "on" : "off"); } catch (e) { /* ignore */ }
                    if (S.notifEnabled && typeof Notification !== "undefined" && Notification.permission === "default") {
                        Notification.requestPermission().catch(() => {});
                    }
                    AH.toast(`Desktop notifications ${S.notifEnabled ? "on" : "off"}`);
                },
            },
        ]);
    }

    // ------------------------------------------------------------------ Init
    function init() {
        buildCreateDom();
        wireEvents();
        loadSessions();
        refreshOutputsData();
        applyLayout();
        setInterval(() => {
            if (AH.isOn()) refreshOutputsData();
        }, 2500);
        clog("Create view ready (3-panel layout, sessions, outputs timeline, experiment compare, drag-and-drop).");
    }

    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
    else init();
})();

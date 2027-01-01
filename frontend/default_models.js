/* Default model sets: (1) approval cards in the assistant chat when the AI proposes a change to a
   default set, (2) a read-only "Default model sets" list in Settings.
   Backend: /api/default-models/* (backend/default_models). Events arrive through the
   "ah-progress-event" re-broadcast of app.js. Every field is optional; nothing here may throw. */
(function () {
    "use strict";
    const cards = {}; // proposal id -> card element

    const apiCall = (path, opts) => (typeof api === "function" ? api(path, opts) : Promise.reject(new Error("api not ready")));
    const el = (tag, cls, text) => {
        const e = document.createElement(tag);
        if (cls) e.className = cls;
        if (text !== undefined && text !== null) e.textContent = text;
        return e;
    };
    // "wan2.2_i2v_high_noise_14B_fp8.safetensors" -> "wan2.2 i2v high noise 14B fp8"
    function friendly(name) {
        const base = String(name || "?").replace(/\.(safetensors|ckpt|pt|pth|bin|gguf|onnx)$/i, "");
        return base.replace(/[_]+/g, " ");
    }
    function fmtStrength(s) {
        const n = Number(s);
        return (s === null || s === undefined || !Number.isFinite(n)) ? "" : String(Math.round(n * 100) / 100);
    }
    function modelRow(m, mark, cls) {
        const row = el("div", "dm-row " + (cls || ""));
        row.appendChild(el("span", "dm-mark", mark));
        const name = el("span", "dm-name", friendly(m && m.filename));
        name.title = String((m && m.filename) || "");
        row.appendChild(name);
        const meta = [];
        if (m && m.type) meta.push(String(m.type));
        const st = fmtStrength(m && m.strength);
        if (st) meta.push("strength " + st);
        if (meta.length) row.appendChild(el("span", "dm-meta", meta.join(" · ")));
        return row;
    }
    function asList(v) { return Array.isArray(v) ? v.filter((x) => x && typeof x === "object") : []; }

    function buildDiff(p) {
        const box = el("div", "dm-diff");
        const added = asList(p.added), removed = asList(p.removed), changed = asList(p.changed);
        added.forEach((m) => box.appendChild(modelRow(m, "+", "dm-add")));
        removed.forEach((m) => box.appendChild(modelRow(m, "\u2212", "dm-del")));
        changed.forEach((c) => {
            const row = el("div", "dm-row dm-chg");
            row.appendChild(el("span", "dm-mark", "~"));
            const name = el("span", "dm-name", friendly(c.filename));
            name.title = String(c.filename || "");
            row.appendChild(name);
            row.appendChild(el("span", "dm-meta", `strength ${fmtStrength(c.old_strength) || "?"} \u2192 ${fmtStrength(c.new_strength) || "?"}`));
            box.appendChild(row);
        });
        if (!added.length && !removed.length && !changed.length) box.appendChild(el("div", "action-note", "No visible difference in the list."));
        return box;
    }

    function collapse(card, text, ok) {
        card.classList.add("dm-resolved");
        if (ok) card.classList.add("approved");
        card.replaceChildren(el("div", "dm-oneline " + (ok ? "ok" : "no"), text));
    }

    function uiLog(message) {
        try {
            fetch("/api/log/frontend", { method: "POST", headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ message: String(message).slice(0, 2000), level: "info" }) }).catch(() => {});
        } catch (e) { /* logging must never break the UI */ }
    }

    function renderProposal(p, sid) {
        if (!p || typeof p !== "object" || !p.id || cards[p.id]) return;
        if (p.status && p.status !== "pending") return;
        // An approval card belongs in the chat beside the AI's "approve the card below" reply, like every
        // other action card (fix 2026-12-22: it went to the generation side panel and was not on screen).
        const owner = sid || p.session_id || "";
        const dest = owner && window.__chatBoxFor ? window.__chatBoxFor(owner) : document.getElementById("assistant-messages");
        if (!dest) return;
        const card = el("div", "action-card dm-card");
        card.dataset.proposalId = p.id;
        card.appendChild(el("div", "action-title", p.label ? String(p.label) : (p.kind === "image" ? "Change the image default set?" : "Change a video default set?")));
        if (p.reason) card.appendChild(el("div", "dm-reason", String(p.reason)));
        card.appendChild(buildDiff(p));

        const full = asList(p.proposed);
        if (full.length) {
            const det = el("details", "dm-full");
            det.appendChild(el("summary", "", `Full set after change (${full.length})`));
            full.forEach((m) => det.appendChild(modelRow(m, "\u2022", "")));
            card.appendChild(det);
        }

        const buttons = el("div", "action-buttons");
        const approve = el("button", "btn btn-primary btn-small", "Approve");
        const keep = el("button", "btn btn-ghost btn-small", "Keep current");
        approve.type = keep.type = "button";
        buttons.append(approve, keep);
        card.appendChild(buttons);
        const status = el("div", "action-status");
        card.appendChild(status);

        const act = async (which) => {
            uiLog(`[DefaultModels] The user clicked ${which === "approve" ? "Approve" : "Keep current"} on the default-set card ${p.id} (${p.label || p.kind}).`);
            approve.disabled = keep.disabled = true;
            try {
                const res = await apiCall(`/api/default-models/proposals/${encodeURIComponent(p.id)}/${which}`, { method: "POST" });
                if (res && res.ok === false) throw new Error(res.error || "Request failed");
                if (which === "approve") { collapse(card, "Approved \u2014 new default set saved.", true); loadSets(); }
                else collapse(card, "Kept the current default set.", false);
            } catch (err) {
                approve.disabled = keep.disabled = false;
                status.className = "action-status fail";
                status.textContent = `\u26A0 ${(err && err.message) || err}`;
            }
        };
        approve.addEventListener("click", () => act("approve"));
        keep.addEventListener("click", () => act("reject"));

        cards[p.id] = card;
        dest.appendChild(card);
        uiLog(`[DefaultModels] Default-set approval card shown on screen: ${p.label || p.kind} (${full.length} model(s) in the proposed set, proposal ${p.id}).`);
        try {
            dest.scrollTop = dest.scrollHeight;
        } catch (e) { /* cosmetic */ }
    }

    function onEvent(ev) {
        if (!ev || typeof ev !== "object") return;
        try {
            if (ev.type === "default_models_proposal") {
                renderProposal(ev.proposal || (ev.data && ev.data.proposal), ev.session_id || (ev.data && ev.data.session_id));
            } else if (ev.type === "default_models_proposal_resolved") {
                const d = (ev.data && typeof ev.data === "object") ? ev.data : ev;
                const card = cards[d.id];
                if (card && !card.classList.contains("dm-resolved")) {
                    if (d.status === "approved") { collapse(card, "Approved \u2014 new default set saved.", true); loadSets(); }
                    else collapse(card, "Kept the current default set.", false);
                }
            }
        } catch (e) { /* never block progress */ }
    }

    async function loadPending() {
        try {
            const r = await apiCall("/api/default-models/proposals");
            asList(r && r.proposals).forEach((p) => renderProposal(p));
        } catch (e) { /* endpoint missing: nothing pending */ }
    }

    // ---------------------------------------------------------------- Settings: read-only list
    function setGroup(title, models) {
        const det = el("details", "dm-group");
        const list = asList(models);
        det.appendChild(el("summary", "", `${title} (${list.length})`));
        if (!list.length) det.appendChild(el("div", "action-note", "Empty."));
        list.forEach((m) => det.appendChild(modelRow(m, "\u2022", "")));
        return det;
    }
    async function loadSets() {
        const host = document.getElementById("default-sets-section");
        if (!host) return;
        try {
            const [img, vid] = await Promise.all([
                apiCall("/api/default-models/image").catch(() => null),
                apiCall("/api/default-models/video").catch(() => null),
            ]);
            if (!img && !vid) { host.hidden = true; return; }
            host.replaceChildren();
            host.appendChild(el("div", "field-label", "Default model sets"));
            if (img) host.appendChild(setGroup("Image set", img.models));
            const sets = (vid && vid.sets && typeof vid.sets === "object") ? vid.sets : {};
            Object.keys(sets).forEach((k) => {
                const s = sets[k] || {};
                host.appendChild(setGroup(String(s.label || k), s.models));
            });
            host.appendChild(el("p", "hint", "The assistant proposes changes; you approve them in chat."));
            host.hidden = false;
        } catch (e) { host.hidden = true; }
    }

    window.addEventListener("ah-progress-event", (e) => onEvent(e.detail));
    setTimeout(() => { loadPending(); loadSets(); }, 2000);
    window.AHDefaultModels = { loadSets, loadPending };
})();

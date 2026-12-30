/* ============================================================
   AI Engines & Configurations UI (Phase 3)
   Injects the AI configuration shortlist pill, Context & Usage
   pill + popovers, and the Model Browser & Configuration Builder
   modal matching the approved mockup.
   ============================================================ */
(() => {
    "use strict";

    const SHOW_GEMINI_WEB_AI_CONFIG = false;

    const ENGINE_SHORT = {
        openrouter: "OpenRouter",
        claude_cli: "Claude sub",
        antigravity_cli: "Google plan",
        gemini_web: "Gemini Web",
    };

    const ENGINE_LABELS = {
        openrouter: "OpenRouter",
        claude_cli: "Claude subscription",
        antigravity_cli: "Google plan",
        gemini_web: "Gemini Web",
    };

    const ENGINE_FILTERS = [
        { id: "all", label: "All" },
        { id: "openrouter", label: "OpenRouter" },
        { id: "claude_cli", label: "Claude subscription" },
        { id: "antigravity_gemini", label: "Gemini (Google plan)" },
        { id: "antigravity_claude", label: "Claude (Google plan)" },
        ...(SHOW_GEMINI_WEB_AI_CONFIG ? [{ id: "gemini_web", label: "Gemini Web" }] : []),
    ];

    const CAP_FILTERS = [
        { id: "vision", label: "Reads images" },
        { id: "reasoning", label: "Thinks before answering" },
        { id: "tools", label: "Can use app tools" },
        { id: "long_context", label: "Very long memory (200k+)" },
    ];

    const EFFORTS = [
        { id: "", label: "Off" },
        { id: "low", label: "Low" },
        { id: "medium", label: "Medium" },
        { id: "high", label: "High" },
    ];

    const state = {
        configs: [],
        activeId: "",
        engines: {},
        live: null,
        catalog: [],
        catalogNote: "",
        catalogLoaded: false,
        catalogLoading: false,
        catalogError: "",
        panel: "config",     // right column: "config" (model configurations) or "subagents"
        sub: {               // the ONE Plan Writer setting, shared by every configuration
            loaded: false, loading: false, error: "", dirty: false, enabled: false,
            role: { engine: "openrouter", model: "", effort: "low", temperature: null, max_tokens: 0, cheapest_provider: true, _efforts: [], _effort_in_id: false },
        },
        cfgOpen: false,
        usageOpen: false,
        browserOpen: false,
        engFilter: "all",
        caps: { vision: false, reasoning: false, tools: false, long_context: false },
        searchQuery: "",
        activeRole: "thinking",
        testing: false,
        saving: false,
        editingId: "",       // id of the configuration being edited ("" = a new one)
        same: false,         // one editor drives both Thinking and Looking
        session: null,       // the user's real average session {sessions,input,cached,output}
        priced: {},          // model id -> cheapest-provider prices (filled lazily)
        pricing: new Set(),  // ids requested already
        draft: {
            name: "My configuration",
            thinking: { engine: "claude_cli", model: "sonnet", effort: "medium", temperature: null, max_tokens: 0, cheapest_provider: true, _efforts: ["low", "medium", "high"], _effort_in_id: false },
            looking: { engine: "claude_cli", model: "sonnet", effort: "low", temperature: null, max_tokens: 0, cheapest_provider: true, _efforts: ["low", "medium", "high"], _effort_in_id: false },
            fallback: { mode: "config", config_id: "everyday" },
        },
    };

    const els = {};

    function esc(s) {
        return String(s ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    async function apiJson(url, opts) {
        const resp = await fetch(url, opts);
        let data = null;
        try { data = await resp.json(); } catch { data = null; }
        if (!resp.ok) {
            const msg = (data && (data.detail || data.error)) || `HTTP ${resp.status}`;
            throw new Error(msg);
        }
        return data || {};
    }

    function fmtK(n) {
        const v = Number(n || 0);
        if (!v) return "0";
        if (v >= 1_000_000) return `${(v / 1_000_000).toFixed(v % 1_000_000 === 0 ? 0 : 1)}M`;
        if (v >= 1000) return `${Math.round(v / 1000)}k`;
        return String(v);
    }

    function fmtLocalReset(iso) {
        if (!iso) return "";
        try {
            const d = new Date(iso);
            if (Number.isNaN(d.getTime())) return String(iso);
            const now = new Date();
            const hm = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
            if (d.toDateString() === now.toDateString()) return hm;
            return `${d.toLocaleDateString([], { weekday: "short" })} ${hm}`;
        } catch {
            return String(iso);
        }
    }

    function fmtPrice(pIn, pOut) {
        if (pIn === 0 && pOut === 0) return "$0 · plan";
        if (pIn == null && pOut == null) return "—";
        const f = (x) => {
            if (x == null) return "—";
            const n = Number(x);
            if (n === 0) return "$0";
            if (n < 0.1) return `$${n.toFixed(3)}`;
            return n < 1 ? `$${n.toFixed(2)}` : `$${n.toFixed(n % 1 === 0 ? 0 : 2)}`;
        };
        return `${f(pIn)} / ${f(pOut)}`;
    }

    function fmtUsd(x) {
        if (x == null) return "\u2014";
        const n = Number(x);
        if (n === 0) return "$0";
        return n < 0.01 ? `$${n.toFixed(4)}` : n < 1 ? `$${n.toFixed(3)}` : `$${n.toFixed(2)}`;
    }

    // price numbers for one catalog row: the cheapest provider when known, else the list price
    function rowPrices(m) {
        if (m.subscription) return { in: 0, out: 0, cr: null, cw: null, session: 0, via: "your plan", sub: true };
        const c = state.priced[m.id];
        if (c) return { in: c.price_in, out: c.price_out, cr: c.price_cache_read, cw: c.price_cache_write, session: c.per_session, via: c.provider, sub: false };
        return { in: m.price_in, out: m.price_out, cr: m.price_cache_read, cw: m.price_cache_write, session: m.per_session, via: "", sub: false };
    }

    function engineDotColor(engine) {
        const st = state.engines[engine];
        if (engine !== "openrouter" && st && (!st.installed || !st.signed_in)) return "var(--ai-dim)";
        if (engine === "openrouter") return "var(--ah-ok, #5ee0a0)";
        if (engine === "claude_cli") return "var(--warn, #F2C28C)";
        if (engine === "antigravity_cli") return "var(--accent2, #9B8CFF)";
        if (engine === "gemini_web") return "var(--ah-ok, #5ee0a0)";
        return "var(--ai-accent)";
    }

    function shortEngineLabel(cfg) {
        const eng = (cfg && cfg.thinking && cfg.thinking.engine) || "openrouter";
        const st = state.engines[eng];
        if (eng !== "openrouter" && st && (!st.installed || !st.signed_in)) return "not set up";
        if (eng === "openrouter") {
            const m = (cfg.thinking && cfg.thinking.model) || "";
            const tail = m.includes("/") ? m.split("/").pop() : m;
            return tail ? `OpenRouter` : "OpenRouter";
        }
        return ENGINE_SHORT[eng] || eng;
    }

    function configDescription(c) {
        if (c.note) return c.note;
        const t = c.thinking || {};
        const l = c.looking || {};
        const tm = t.model || "default";
        const lm = l.model || tm;
        if (lm === tm && (l.engine || t.engine) === t.engine) {
            return `${tm} · ${ENGINE_LABELS[t.engine] || t.engine}`;
        }
        return `${tm} thinks · ${lm} looks`;
    }

    function remainingPct(win) {
        if (!win || win.used_pct == null) return null;
        return Math.max(0, Math.min(100, Math.round(100 - Number(win.used_pct))));
    }

    function activeConfigObj() {
        return state.configs.find((c) => c.id === state.activeId) || state.configs[0] || null;
    }

    function buildUsageMeter(live, activeCfg) {
        const eng = (live && live.active && live.active.engine) || (activeCfg && activeCfg.thinking && activeCfg.thinking.engine) || "openrouter";
        const st = state.engines[eng];
        if (eng !== "openrouter" && st && (!st.installed || !st.signed_in)) {
            return "Not set up yet";
        }
        if (eng === "openrouter") {
            const cost = Number((live && live.chat_cost_usd) || 0);
            return cost > 0 ? `This chat $${cost.toFixed(cost < 0.01 ? 3 : 2)}` : "This chat $0.00";
        }
        const lim = (live && live.limits) || {};
        const fh = remainingPct(lim.five_hour);
        const wk = remainingPct(lim.seven_day || lim.weekly);
        if (eng === "claude_cli") {
            const parts = [];
            if (fh != null) parts.push(`5h ${fh}% left`);
            if (wk != null) parts.push(`7d ${wk}% left`);
            return parts.length ? parts.join(" · ") : "Claude sub ready";
        }
        if (eng === "antigravity_cli") {
            const fam = String((live && live.active && live.active.model) || "").toLowerCase().startsWith("claude") ? "Claude" : "Gemini";
            const parts = [];
            if (fh != null) parts.push(`${fam} ${fh}% left`);
            if (wk != null) parts.push(`wk ${wk}% left`);
            return parts.length ? parts.join(" · ") : `${fam} plan ready`;
        }
        return "Ready";
    }

    function renderBar() {
        if (!els.bar) return;
        const live = state.live || {};
        // The server's live answer names the active configuration; when it changed elsewhere (another window, a
        // script) the local copy was stale and the pill showed the new name with the old engine (2026-12-18).
        const liveId = live.active && live.active.id;
        if (liveId && liveId !== state.activeId && state.configs.some((c) => c.id === liveId)) state.activeId = liveId;
        const activeCfg = activeConfigObj();
        const name = (live.active && live.active.name) || (activeCfg && activeCfg.name) || "Everyday";
        const eng = (live.active && live.active.engine) || (activeCfg && activeCfg.thinking && activeCfg.thinking.engine) || "openrouter";
        const shortEng = shortEngineLabel(activeCfg || { thinking: { engine: eng } });

        els.cfgDot.style.background = engineDotColor(eng);
        els.cfgName.textContent = name;
        els.cfgEng.textContent = shortEng;

        const ctx = live.context || {};
        // The server's number comes from the ledger of the active engine; the tokens the last reply reported in this
        // window (state.localCtx, fed from app.js updateTokenLine) fill the gap right after a Claude / Google plan reply.
        const used = Number(ctx.used || 0) || Number(state.localCtx || 0);
        const win = Number(ctx.window || 0);
        const pct = win > 0 ? Math.min(100, Math.round((used / win) * 100)) : 0;
        els.ctxFill.style.width = `${pct}%`;
        els.ctxText.textContent = win > 0 ? `${fmtK(used)} / ${fmtK(win)}` : (used > 0 ? `${fmtK(used)}` : "—");
        els.usageMeter.textContent = buildUsageMeter(live, activeCfg);
    }

    function renderShortlistPopover() {
        if (!els.cfgList) return;
        const canDelete = state.configs.length > 1;
        els.cfgList.innerHTML = "";
        for (const c of state.configs) {
            const isOn = c.id === state.activeId;
            const eng = (c.thinking && c.thinking.engine) || "openrouter";
            const row = document.createElement("button");
            row.type = "button";
            row.className = "ai-cfg-item" + (isOn ? " active" : "");
            row.setAttribute("role", "menuitemradio");
            row.setAttribute("aria-checked", isOn ? "true" : "false");
            row.dataset.configId = c.id;
            row.innerHTML =
                `<span class="ai-cfg-item-top">` +
                `<span class="ai-cfg-dot" style="background:${engineDotColor(eng)}"></span>` +
                `<span class="ai-cfg-item-name">${esc(c.name)}</span>` +
                `<span class="ai-cfg-item-eng">${esc(shortEngineLabel(c))}</span>` +
                (canDelete ? `<span class="ai-cfg-item-del" title="Remove configuration" data-tip="Remove this configuration" data-del-id="${esc(c.id)}">✕</span>` : "") +
                `</span>` +
                `<span class="ai-cfg-item-desc">${esc(configDescription(c))}</span>`;
            row.addEventListener("click", async (e) => {
                const delBtn = e.target && e.target.closest && e.target.closest("[data-del-id]");
                if (delBtn) {
                    e.stopPropagation();
                    await deleteConfig(delBtn.dataset.delId);
                    return;
                }
                await activateConfig(c.id);
                setPopovers(false, false);
            });
            els.cfgList.appendChild(row);
        }
    }

    function renderUsagePopover() {
        if (!els.usagePop) return;
        const live = state.live || {};
        const activeCfg = activeConfigObj();
        const a = live.active || {};
        const eng = a.engine || (activeCfg && activeCfg.thinking && activeCfg.thinking.engine) || "openrouter";
        const engLabel = a.engine_label || ENGINE_LABELS[eng] || eng;

        els.usageTitle.textContent = a.name || (activeCfg && activeCfg.name) || "Configuration";
        els.usageEng.textContent = engLabel;

        // Progress bars
        const bars = [];
        const ctx = live.context || {};
        const used = Number(ctx.used || 0);
        const win = Number(ctx.window || 0);
        if (win > 0) {
            const pct = Math.min(100, Math.round((used / win) * 100));
            bars.push({
                label: "Chat memory used",
                value: `${used.toLocaleString()} of ${win.toLocaleString()} tokens`,
                pct,
            });
        }
        const lim = live.limits || {};
        if (lim.five_hour && lim.five_hour.used_pct != null) {
            const rem = remainingPct(lim.five_hour);
            const reset = fmtLocalReset(lim.five_hour.resets_at);
            bars.push({
                label: "5-hour limit",
                value: `${rem}% left${reset ? ` · resets ${reset}` : ""}`,
                pct: Math.min(100, Math.round(Number(lim.five_hour.used_pct))),
            });
        }
        const wkWin = lim.seven_day || lim.weekly;
        if (wkWin && wkWin.used_pct != null) {
            const rem = remainingPct(wkWin);
            const reset = fmtLocalReset(wkWin.resets_at);
            bars.push({
                label: "Weekly limit",
                value: `${rem}% left${reset ? ` · resets ${reset}` : ""}`,
                pct: Math.min(100, Math.round(Number(wkWin.used_pct))),
            });
        }
        els.usageBars.innerHTML = bars.map((b) =>
            `<div class="ai-usage-bar-row">` +
            `<div class="ai-usage-bar-labels"><span>${esc(b.label)}</span><span class="ai-usage-bar-val">${esc(b.value)}</span></div>` +
            `<div class="ai-usage-track"><i style="width:${b.pct}%"></i></div>` +
            `</div>`
        ).join("");

        // Clean key/value facts
        const facts = [];
        const tModel = a.model || (activeCfg && activeCfg.thinking && activeCfg.thinking.model) || "—";
        const lModel = a.looking_model || (activeCfg && activeCfg.looking && activeCfg.looking.model) || "";
        const effortStr = a.effort ? ` · ${a.effort} effort` : "";
        facts.push(["Model", `${tModel}${effortStr}`]);
        if (lModel && lModel !== tModel) facts.push(["Image reading", lModel]);

        const st = state.engines[eng];
        if (eng !== "openrouter" && st) {
            if (!st.installed) facts.push(["Status", "Program not found"]);
            else if (!st.signed_in) facts.push(["Status", "Not signed in yet"]);
            else if (st.account) facts.push(["Account", st.account]);
        }

        const last = live.last;
        if (last) {
            facts.push(["Tokens sent / received", `${Number(last.input_tokens || 0).toLocaleString()} / ${Number(last.output_tokens || 0).toLocaleString()}`]);
            if (last.thinking_tokens || last.cached_tokens) {
                facts.push(["Thinking / reused tokens", `${Number(last.thinking_tokens || 0).toLocaleString()} / ${Number(last.cached_tokens || 0).toLocaleString()}`]);
            }
            if (last.served_by) facts.push(["Served by", last.served_by]);
            if (last.seconds != null) facts.push(["Last reply", `${last.seconds} s`]);
        }

        if (eng === "openrouter") {
            const chatCost = Number(live.chat_cost_usd || 0);
            facts.push(["This chat", `$${chatCost.toFixed(6)}`]);
            if (last && last.cost_usd != null) facts.push(["Last reply cost", `$${Number(last.cost_usd).toFixed(6)}`]);
        } else {
            facts.push(["Cost", "$0 · subscription"]);
        }

        els.usageFacts.innerHTML = facts.map(([k, v]) =>
            `<span>${esc(k)}</span><span class="ai-usage-fact-v" title="${esc(v)}">${esc(v)}</span>`
        ).join("");

        if (live.last_error && live.last_error.message) {
            els.usageErr.hidden = false;
            els.usageErr.textContent = live.last_error.message;
        } else {
            els.usageErr.hidden = true;
            els.usageErr.textContent = "";
        }
    }

    function setPopovers(cfgOpen, usageOpen) {
        state.cfgOpen = !!cfgOpen;
        state.usageOpen = !!usageOpen;
        if (els.cfgPop) els.cfgPop.hidden = !state.cfgOpen;
        if (els.usagePop) els.usagePop.hidden = !state.usageOpen;
        if (els.cfgPill) els.cfgPill.setAttribute("aria-expanded", state.cfgOpen ? "true" : "false");
        if (els.usagePill) els.usagePill.setAttribute("aria-expanded", state.usageOpen ? "true" : "false");
        if (state.cfgOpen) renderShortlistPopover();
        if (state.usageOpen) {
            renderUsagePopover();
            refreshLive().then(() => { if (state.usageOpen) renderUsagePopover(); });
        }
    }

    async function refreshAll() {
        try {
            const [cfgRes, engRes, liveRes] = await Promise.all([
                apiJson("/api/ai/configs"),
                apiJson("/api/ai/engines").catch(() => ({ engines: [] })),
                apiJson("/api/ai/live").catch(() => null),
            ]);
            state.configs = Array.isArray(cfgRes.configs) ? cfgRes.configs : [];
            state.activeId = cfgRes.active || (state.configs[0] && state.configs[0].id) || "";
            const engMap = {};
            for (const e of (engRes.engines || [])) engMap[e.engine] = e;
            state.engines = engMap;
            if (liveRes) state.live = liveRes;
            renderBar();
            if (state.cfgOpen) renderShortlistPopover();
            if (state.usageOpen) renderUsagePopover();
        } catch (err) {
            console.warn("[AIEngine] Could not load AI config bar:", err);
        }
    }

    async function refreshLive() {
        try {
            const liveRes = await apiJson("/api/ai/live");
            state.live = liveRes;
            renderBar();
            if (state.usageOpen) renderUsagePopover();
        } catch {
            // keep existing display
        }
    }

    async function activateConfig(cid) {
        try {
            const res = await apiJson(`/api/ai/configs/${encodeURIComponent(cid)}/activate`, { method: "POST" });
            state.activeId = res.active || cid;
            await refreshLive();
            if (state.cfgOpen) renderShortlistPopover();
            if (typeof window.toast === "function") {
                const c = activeConfigObj();
                window.toast(`AI configuration: ${c ? c.name : cid}`, "success");
            }
        } catch (err) {
            if (typeof window.toast === "function") window.toast(err.message || String(err), "error");
        }
    }

    async function deleteConfig(cid) {
        try {
            await apiJson(`/api/ai/configs/${encodeURIComponent(cid)}`, { method: "DELETE" });
            await refreshAll();
            if (state.browserOpen) renderBrowser();
        } catch (err) {
            if (typeof window.toast === "function") window.toast(err.message || String(err), "error");
        }
    }

    // ---------------- Model Browser & Configuration Builder ----------------

    function modelMatchesFilter(m, engFilter) {
        if (engFilter === "all") return true;
        if (engFilter === "openrouter") return m.engine === "openrouter";
        if (engFilter === "claude_cli") return m.engine === "claude_cli";
        if (engFilter === "antigravity_gemini") return m.engine === "antigravity_cli" && m.group !== "Claude via Google plan";
        if (engFilter === "antigravity_claude") return m.engine === "antigravity_cli" && m.group === "Claude via Google plan";
        if (engFilter === "gemini_web") return m.engine === "gemini_web";
        return true;
    }

    function modelHasReasoning(m) {
        if (m.thinking === true) return true;
        const txt = `${m.id} ${m.name} ${m.blurb || ""}`.toLowerCase();
        return /\b(r1|o1|o3|o4|reason|think|opus|sonnet|claude|gemini|deepseek-r|qwq)\b/.test(txt);
    }

    function modelMatchesCaps(m) {
        if (state.caps.vision && !m.vision) return false;
        if (state.caps.reasoning && !modelHasReasoning(m)) return false;
        // Every chat model in the catalog runs the app's text-tagged tools
        if (state.caps.tools && m.tools === false) return false;
        if (state.caps.long_context && Number(m.context || 0) < 200000) return false;
        return true;
    }

    function modelMatchesSearch(m, q) {
        if (!q) return true;
        const hay = `${m.name || ""} ${m.id || ""} ${m.group || ""} ${m.blurb || ""}`.toLowerCase();
        return q.split(/\s+/).every((tok) => hay.includes(tok));
    }

    function catalogModelBaseId(modelId, engine) {
        if (engine !== "antigravity_cli") return modelId;
        return String(modelId || "").replace(/-(xhigh|high|medium|low)$/, "");
    }

    function resolveModelIdForRole(m, desiredEffort) {
        if (!m.effort_in_id) return { model: m.id, effort: desiredEffort };
        const effs = Array.isArray(m.efforts) && m.efforts.length ? m.efforts : ["medium"];
        let eff = desiredEffort && effs.includes(desiredEffort) ? desiredEffort : (effs.includes("medium") ? "medium" : effs[0]);
        return { model: `${m.id}-${eff}`, effort: eff };
    }

    function inferSpeedLabel(m) {
        if (m.engine === "claude_cli") {
            if (m.id === "haiku") return "fast";
            if (m.id === "sonnet") return "medium";
            return "deep";
        }
        if (m.engine === "antigravity_cli") return "plan";
        const p = Number(m.price_out);
        if (!Number.isNaN(p) && p > 0) {
            if (p <= 1.0) return "fast";
            if (p <= 8.0) return "medium";
            return "deep";
        }
        return "—";
    }

    function modelSubline(m, noId) {
        const parts = [m.group || ENGINE_LABELS[m.engine] || m.engine];
        if (!noId && m.id && m.id !== m.name) parts.push(m.id);
        if (m.blurb) parts.push(m.blurb);
        if (m.vision) parts.push("reads images");
        if (m.thinking === true) parts.push("thinking");
        return parts.join(" · ");
    }

    function priceCellsHtml(m) {
        const p = rowPrices(m);
        const inOut = p.sub ? "$0 \u00b7 plan" : fmtPrice(p.in, p.out);
        const cache = p.sub ? "\u2014" : (p.cr == null && p.cw == null ? "\u2014" : `${p.cr == null ? "\u2014" : fmtUsd(p.cr)} / ${p.cw == null ? "\u2014" : fmtUsd(p.cw)}`);
        const sess = p.sub ? "$0 \u00b7 uses your plan" : (p.session == null ? "\u2014" : `\u2248 ${fmtUsd(p.session)}`);
        const via = p.via && !p.sub ? `<small>${esc(p.via)}</small>` : (!p.sub && !state.priced[m.id] && m.engine === "openrouter" ? `<small>list price</small>` : "");
        return `<span class="ai-model-price">${esc(inOut)}${via}</span>` +
            `<span class="ai-model-cache">${esc(cache)}</span>` +
            `<span class="ai-model-sess">${esc(sess)}</span>`;
    }

    // Fetch the cheapest-provider prices for the rows on screen (batched, cached on the server).
    let priceTimer = 0;
    function schedulePricing() {
        clearTimeout(priceTimer);
        priceTimer = setTimeout(async () => {
            try {
                const box = els.modelRows; if (!box || !state.browserOpen) return;
                const top = box.getBoundingClientRect();
                const ids = [];
                box.querySelectorAll(".ai-model-row").forEach((row) => {
                    const r = row.getBoundingClientRect();
                    if (r.bottom < top.top - 160 || r.top > top.bottom + 160) return;
                    const m = state.catalog.find((x) => x.key === row.dataset.modelKey);
                    if (m && m.engine === "openrouter" && !state.pricing.has(m.id)) ids.push(m.id);
                });
                const batch = ids.slice(0, 40);
                if (!batch.length) return;
                batch.forEach((i) => state.pricing.add(i));
                const res = await apiJson("/api/ai/model-prices", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ids: batch }) });
                if (res.session) state.session = res.session;
                Object.assign(state.priced, res.prices || {});
                box.querySelectorAll(".ai-model-row").forEach((row) => {
                    const m = state.catalog.find((x) => x.key === row.dataset.modelKey);
                    if (!m || !state.priced[m.id]) return;
                    ["ai-model-price", "ai-model-cache", "ai-model-sess"].forEach((c) => { const e = row.querySelector("." + c); if (e) e.parentNode.removeChild(e); });
                    row.insertAdjacentHTML("beforeend", priceCellsHtml(m));
                });
                renderSessionNote();
                schedulePricing();
            } catch (err) { console.warn("[AIConfig] Could not load provider prices:", err); }
        }, 250);
    }
    function renderSessionNote() {
        const el = document.getElementById("ai-session-note"); if (!el) return;
        const a = state.session;
        el.textContent = a && a.sessions
            ? `\u2248 per chat uses your real average: ${fmtK(a.input)} tokens sent (${fmtK(a.cached)} of them repeats), ${fmtK(a.output)} received, over ${a.sessions} chat${a.sessions === 1 ? "" : "s"}. A token is about three quarters of a word. Prices are from each model's cheapest provider.`
            : "\u2248 per chat appears after you have had a few chats (it uses your real average use).";
    }

    function renderEngFilters() {
        els.engFilters.innerHTML = "";
        for (const f of ENGINE_FILTERS) {
            const count = state.catalog.filter((m) => modelMatchesFilter(m, f.id)).length;
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "ai-eng-btn" + (state.engFilter === f.id ? " active" : "");
            btn.dataset.engFilter = f.id;
            btn.innerHTML = `<span class="ai-eng-btn-label">${esc(f.label)}</span><span class="ai-eng-btn-count">${state.catalogLoaded ? count : "…"}</span>`;
            btn.addEventListener("click", () => {
                state.engFilter = f.id;
                renderBrowser();
            });
            els.engFilters.appendChild(btn);
        }
    }

    function renderModelsTable() {
        const q = state.searchQuery.trim().toLowerCase();
        const roleObj = roleRef();
        const selectedBase = catalogModelBaseId(roleObj.model, roleObj.engine);

        const filtered = state.catalog.filter((m) =>
            modelMatchesFilter(m, state.engFilter) &&
            modelMatchesCaps(m) &&
            modelMatchesSearch(m, q)
        );

        // Status note for missing CLI or OpenRouter key
        let note = state.catalogNote || "";
        if (state.engFilter === "claude_cli" && state.engines.claude_cli && !state.engines.claude_cli.signed_in) {
            note = state.engines.claude_cli.installed
                ? "Claude Code is installed but not signed in yet. Sign in inside VS Code, then refresh."
                : "Claude Code CLI was not found. Install the Claude Code extension in VS Code and sign in.";
        } else if ((state.engFilter === "antigravity_gemini" || state.engFilter === "antigravity_claude") && state.engines.antigravity_cli && !state.engines.antigravity_cli.signed_in) {
            note = state.engines.antigravity_cli.installed
                ? "Antigravity (agy) is installed but not signed in yet. Run `agy login`, then refresh."
                : "Antigravity CLI (agy) was not found on this machine.";
        }
        if (note) {
            els.browserNote.hidden = false;
            els.browserNote.textContent = note;
        } else {
            els.browserNote.hidden = true;
            els.browserNote.textContent = "";
        }

        if (!state.catalogLoaded) {
            if (state.catalogError && !state.catalogLoading) {
                els.modelRows.innerHTML = `<div class="ai-model-empty"><div>${esc(state.catalogError)}</div><button type="button" class="ai-btn ai-btn-ghost ai-btn-mini ai-model-retry">Try again</button></div>`;
                els.modelRows.querySelector(".ai-model-retry").addEventListener("click", () => loadCatalog(false));
            } else {
                els.modelRows.innerHTML = `<div class="ai-model-empty">Loading models…</div>`;
            }
            return;
        }

        if (!filtered.length) {
            els.modelRows.innerHTML = `<div class="ai-model-empty">No models match this filter. Try clearing a checkbox or search word.</div>`;
            return;
        }

        els.modelRows.innerHTML = "";
        const frag = document.createDocumentFragment();
        for (const m of filtered.slice(0, 250)) {
            const isSel = m.engine === roleObj.engine && m.id === selectedBase;
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "ai-model-row" + (isSel ? " selected" : "");
            btn.dataset.modelKey = m.key;
            const star = m.subscription ? `<span class="ai-model-star">★</span>` : "";
            btn.innerHTML =
                `<span class="ai-model-main">` +
                `<span class="ai-model-name">${star}${esc(m.name)}</span>` +
                (m.id && m.id !== m.name ? `<span class="ai-model-id">${esc(m.id)}</span>` : "") +
                `<span class="ai-model-sub">${esc(modelSubline(m, true))}</span>` +
                `</span>` +
                `<span class="ai-model-ctx">${m.context ? esc(fmtK(m.context)) : "—"}</span>` +
                priceCellsHtml(m);
            btn.title = `${m.name} \u2014 ${modelSubline(m)}`;
            btn.addEventListener("click", () => pickModelForActiveRole(m));
            frag.appendChild(btn);
        }
        els.modelRows.appendChild(frag);
        schedulePricing();
    }

    function renderNanoBanana() {
        if (!els.nanoBox) return;
        const nbEng = state.engines.gemini_web || {};
        const nbSt = nbEng.status || {};
        const nbModel = nbEng.detected_model || nbSt.detected_model || nbSt.model || "Not detected yet";
        const nbReady = !!(nbEng.signed_in || nbSt.ok || nbSt.ready || nbSt.signed_in);
        const availModels = Array.isArray(nbEng.available_models) ? nbEng.available_models
            : (Array.isArray(nbSt.available_models) ? nbSt.available_models : []);
        const currentNbModel = (state.draft.thinking && state.draft.thinking.engine === "gemini_web" && state.draft.thinking.model) || "";
        const panel = document.createElement("div");
        panel.className = "ai-ex-row";
        panel.innerHTML =
            `<span class="ai-ex-main">` +
            `<span class="ai-ex-name">Gemini Web (Nano Banana) · ${nbReady ? "Ready" : "Not ready"}</span>` +
            `<span class="ai-ex-sub">Gemini model found: ${esc(nbModel)} · Makes images through the Gemini website. Open the browser to sign in or watch it.</span>` +
            (SHOW_GEMINI_WEB_AI_CONFIG && availModels.length
                ? `<span class="ai-ex-btns" style="margin-top:6px;flex-wrap:wrap;gap:4px;">` +
                  availModels.map((opt) => {
                      const active = currentNbModel === opt;
                      return `<button type="button" class="ai-btn ${active ? "ai-btn-primary" : "ai-btn-ghost"} ai-btn-mini" data-nb-model="${esc(opt)}">${esc(opt)}</button>`;
                  }).join("") +
                  `</span>`
                : "") +
            `</span>` +
            `<span class="ai-ex-btns">` +
            `<button type="button" class="ai-btn ai-btn-ghost ai-btn-mini" data-nb-act="open">Open Gemini Browser</button>` +
            `<button type="button" class="ai-btn ai-btn-ghost ai-btn-mini" data-nb-act="refresh">Check again</button>` +
            `</span>`;
        panel.querySelectorAll("[data-nb-model]").forEach((mBtn) => {
            mBtn.addEventListener("click", () => {
                const chosen = mBtn.dataset.nbModel;
                if (!state.draft.thinking) state.draft.thinking = {};
                if (!state.draft.looking) state.draft.looking = {};
                state.draft.thinking.engine = "gemini_web";
                state.draft.thinking.model = chosen;
                state.draft.looking.engine = "gemini_web";
                state.draft.looking.model = chosen;
                els.testResult.hidden = true;
                state.panel = "config";
                state.activeRole = "thinking";
                renderBrowser();
            });
        });
        const openBtn = panel.querySelector('[data-nb-act="open"]');
        const refBtn = panel.querySelector('[data-nb-act="refresh"]');
        openBtn.addEventListener("click", async () => {
            openBtn.disabled = true;
            openBtn.textContent = "Opening Chrome…";
            try {
                const res = await apiJson("/api/nano-banana/open", { method: "POST" });
                if (res && res.ok === false) {
                    if (typeof window.toast === "function") window.toast(res.error || "Could not open Gemini browser", "error");
                } else {
                    if (typeof window.toast === "function") window.toast("Opened Gemini Web browser", "success");
                }
            } catch (err) {
                if (typeof window.toast === "function") window.toast(err.message || "Could not open Gemini browser", "error");
            } finally {
                openBtn.disabled = false;
                openBtn.textContent = "Open Gemini Browser";
            }
        });
        refBtn.addEventListener("click", async () => {
            refBtn.disabled = true;
            refBtn.textContent = "Checking…";
            try {
                const st = await apiJson("/api/nano-banana/status?force=1");
                state.engines.gemini_web = {
                    ...(state.engines.gemini_web || {}),
                    engine: "gemini_web",
                    signed_in: !!(st.ok || st.ready || st.signed_in || st.logged_in),
                    detected_model: st.detected_model || st.model || "",
                    status: st,
                };
                if (st && st.ok === false && st.error) {
                    if (typeof window.toast === "function") window.toast(st.error, "error");
                }
                renderNanoBanana();
            } catch (err) {
                if (typeof window.toast === "function") window.toast(err.message || "Could not check Gemini Web status", "error");
            } finally {
                refBtn.disabled = false;
                refBtn.textContent = "Check again";
            }
        });
        els.nanoBox.innerHTML = "";
        els.nanoBox.appendChild(panel);
    }

    function pickModelForActiveRole(m) {
        if (state.activeRole === "plan_writer" && !state.sub.loaded) return;
        const r = roleRef();
        const prevEng = r.engine;
        const resolved = resolveModelIdForRole(m, r.effort);
        r.engine = m.engine;
        r.model = resolved.model;
        r.effort = resolved.effort;
        r._efforts = Array.isArray(m.efforts) ? m.efforts : ["low", "medium", "high"];
        r._effort_in_id = !!m.effort_in_id;
        r._base_id = m.id;
        if (state.activeRole === "plan_writer") {
            state.sub.enabled = true;
            state.sub.dirty = true;
            els.subResult.hidden = true;
            renderBrowserRight();
            renderModelsTable();
            return;
        }
        // If user hasn't edited Looking yet or both were same engine/model before, keep Looking synced if Thinking changed and Looking was empty
        if (state.activeRole === "thinking" && !state.draft.looking.model) {
            state.draft.looking = { ...r };
        }
        if (prevEng !== r.engine && state.activeRole === "thinking") {
            state.draft.fallback = r.engine === "openrouter"
                ? { mode: "stop", config_id: "" }
                : { mode: "config", config_id: "everyday" };
        }
        els.testResult.hidden = true;
        renderBrowserRight();
        renderModelsTable();
    }

    // The model settings the right column is editing now.
    function roleRef() {
        if (state.activeRole === "plan_writer") return state.sub.role;
        return state.draft[state.activeRole] || state.draft.thinking;
    }

    function showPanel(panel) {
        state.panel = panel;
        state.activeRole = panel === "subagents" ? "plan_writer" : "thinking";
        renderBrowser();
    }

    async function loadSubagents() {
        if (state.sub.loading) return;
        state.sub.loading = true;
        state.sub.error = "";
        if (state.browserOpen) renderBrowserRight();
        try {
            const res = await apiJson("/api/ai/subagents/plan-writer");
            const pw = res.plan_writer || {};
            if (!state.sub.dirty) {
                state.sub.enabled = !!pw.enabled;
                state.sub.role = enrichRole({ engine: pw.engine || "openrouter", model: pw.model || "", effort: pw.effort || "", temperature: pw.temperature ?? null, max_tokens: pw.max_tokens || 0, cheapest_provider: pw.cheapest_provider !== false });
            }
            state.sub.loaded = true;
        } catch (err) {
            state.sub.error = `Could not load the Plan Writer setting: ${err.message || err}`;
        } finally {
            state.sub.loading = false;
            if (state.browserOpen) renderBrowser();
        }
    }

    async function savePlanWriter() {
        if (!state.sub.loaded || state.saving) return;
        const show = (ok, text) => {
            els.subResult.hidden = false;
            els.subResult.className = "ai-test-result " + (ok ? "ok" : "fail");
            els.subResult.textContent = text;
        };
        if (state.sub.enabled && !state.sub.role.model) { show(false, "Pick a model for the Plan Writer first."); return; }
        state.saving = true;
        els.subSave.disabled = true;
        try {
            await apiJson("/api/ai/subagents/plan-writer", {
                method: "PUT",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ enabled: state.sub.enabled, ...cleanRole(state.sub.role) }),
            });
            state.sub.dirty = false;
            show(true, state.sub.enabled ? "Saved. The Plan Writer is on for every configuration." : "Saved. The Plan Writer is off.");
            console.log(`[AIConfig] Plan Writer saved: enabled=${state.sub.enabled}, ${state.sub.role.engine}/${state.sub.role.model}.`);
        } catch (err) {
            show(false, err.message || String(err));
        } finally {
            state.saving = false;
            els.subSave.disabled = !state.sub.loaded;
        }
    }

    function syncSame() {
        if (state.same) {
            if (state.activeRole === "looking") state.activeRole = "thinking";
            state.draft.looking = { ...state.draft.thinking };
        }
    }

    function rolesEqual(a, b) {
        a = a || {}; b = b || {};
        return (a.engine || "") === (b.engine || "") && (a.model || "") === (b.model || "") && (a.effort || "") === (b.effort || "") &&
            (a.temperature ?? null) === (b.temperature ?? null) && Number(a.max_tokens || 0) === Number(b.max_tokens || 0);
    }

    function enrichRole(r) {
        const base = catalogModelBaseId(r.model, r.engine);
        const found = state.catalog.find((m) => m.engine === r.engine && m.id === base);
        if (found) { r._efforts = found.efforts || []; r._effort_in_id = !!found.effort_in_id; r._base_id = found.id; }
        return r;
    }

    function loadDraftFrom(c, asCopy) {
        state.draft = {
            name: asCopy ? `${c.name} copy` : c.name,
            thinking: enrichRole({ ...c.thinking }),
            looking: enrichRole({ ...(c.looking || c.thinking) }),
            fallback: { ...(c.fallback || { mode: "stop", config_id: "" }) },
        };
        state.editingId = asCopy ? "" : c.id;
        state.same = rolesEqual(c.thinking, c.looking);
        state.activeRole = "thinking";
        els.testResult.hidden = true;
        renderBrowser();
    }

    function renderExisting() {
        if (!els.existingList) return;
        const canDelete = state.configs.length > 1;
        els.existingList.innerHTML = "";
        for (const c of state.configs) {
            const isEdit = c.id === state.editingId;
            const row = document.createElement("div");
            row.className = "ai-ex-row" + (isEdit ? " editing" : "");
            const t = c.thinking || {};
            row.innerHTML =
                `<span class="ai-ex-main"><span class="ai-ex-name">${esc(c.name)}${c.id === state.activeId ? ' <em>in use</em>' : ""}</span>` +
                `<span class="ai-ex-sub">${esc(shortEngineLabel(c))} · ${esc(t.model || "default")}</span></span>` +
                `<span class="ai-ex-btns"><button type="button" class="ai-btn ai-btn-ghost ai-btn-mini" data-act="edit" data-tip="Load this configuration into the editor below">Edit</button>` +
                `<button type="button" class="ai-btn ai-btn-ghost ai-btn-mini" data-act="dup" data-tip="Make a copy to change">Duplicate</button>` +
                `<button type="button" class="ai-btn ai-btn-ghost ai-btn-mini ai-ex-del" data-act="del" ${canDelete ? "" : "disabled"} data-tip="${canDelete ? "Delete this configuration" : "Keep at least one configuration"}">Delete</button></span>`;
            row.querySelector('[data-act="edit"]').addEventListener("click", () => loadDraftFrom(c, false));
            row.querySelector('[data-act="dup"]').addEventListener("click", () => duplicateConfig(c));
            const del = row.querySelector('[data-act="del"]');
            del.addEventListener("click", async () => {
                if (del.dataset.sure !== "1") { del.dataset.sure = "1"; del.textContent = "Sure?"; setTimeout(() => { if (del.isConnected) { del.dataset.sure = ""; del.textContent = "Delete"; } }, 3500); return; }
                await deleteConfig(c.id);
                if (state.editingId === c.id) newConfigDraft();
            });
            els.existingList.appendChild(row);
        }
    }

    async function duplicateConfig(c) {
        try {
            const payload = { name: `${c.name} copy`, thinking: { ...c.thinking }, looking: { ...(c.looking || c.thinking) }, fallback: { ...(c.fallback || { mode: "stop", config_id: "" }) } };
            for (const k of ["thinking", "looking"]) { if (payload[k]) for (const f of Object.keys(payload[k])) if (f.startsWith("_")) delete payload[k][f]; }
            const res = await apiJson("/api/ai/configs", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
            await refreshAll();
            console.log(`[AIConfig] Duplicated '${c.name}' as '${res.config && res.config.name}'.`);
            if (res.config) loadDraftFrom(res.config, false);
        } catch (err) {
            if (typeof window.toast === "function") window.toast(err.message || String(err), "error");
        }
    }

    function newConfigDraft() {
        const cur = activeConfigObj();
        state.editingId = "";
        if (cur) {
            state.draft = { name: `${cur.name} 2`, thinking: enrichRole({ ...cur.thinking }), looking: enrichRole({ ...cur.looking }), fallback: { ...(cur.fallback || { mode: "stop", config_id: "" }) } };
            state.same = rolesEqual(cur.thinking, cur.looking);
        }
        state.activeRole = "thinking";
        els.testResult.hidden = true;
        renderBrowser();
    }

    function renderBrowserRight() {
        syncSame();
        const d = state.draft;
        if (document.activeElement !== els.draftName) els.draftName.value = d.name;
        els.draftTitle.textContent = state.editingId ? `Edit: ${(state.configs.find((c) => c.id === state.editingId) || {}).name || "configuration"}` : "New configuration";
        els.draftSave.textContent = state.editingId ? "Save changes" : "Save configuration";
        els.sameToggle.checked = !!state.same;
        els.roleLooking.hidden = !!state.same;
        renderExisting();

        const isSub = state.panel === "subagents";
        els.right.classList.toggle("show-sub", isSub);
        els.tabConfig.classList.toggle("active", !isSub);
        els.tabSub.classList.toggle("active", isSub);
        els.tabConfig.setAttribute("aria-selected", isSub ? "false" : "true");
        els.tabSub.setAttribute("aria-selected", isSub ? "true" : "false");
        if (isSub) els.draftTitle.textContent = "Subagents";
        els.pwToggle.checked = !!(state.sub.loaded && state.sub.enabled);
        els.pwToggle.disabled = !state.sub.loaded;
        els.rolePlanWriter.hidden = !state.sub.loaded || !state.sub.enabled;
        els.subSave.disabled = !state.sub.loaded || state.saving;
        els.subStatus.hidden = state.sub.loaded && !state.sub.error;
        els.subStatusText.textContent = state.sub.error || "Loading the Plan Writer setting…";
        els.subRetry.hidden = !state.sub.error;
        els.effortField.hidden = isSub && (!state.sub.loaded || !state.sub.enabled);
        els.moreSettings.hidden = els.effortField.hidden;
        if (isSub) renderNanoBanana();

        const renderCard = (cardEl, roleKey, label, hint) => {
            const r = (roleKey === "plan_writer" ? state.sub.role : d[roleKey]) || { engine: "openrouter", model: "", effort: "" };
            const isAct = state.activeRole === roleKey;
            cardEl.classList.toggle("active", isAct);   // keep the panel classes (ai-cfg-only / ai-sub-only)
            const engLabel = ENGINE_LABELS[r.engine] || r.engine;
            const effLabel = r.effort ? `thinking ${r.effort}` : "thinking off";
            cardEl.innerHTML =
                `<span class="ai-role-top"><span>${esc(label)}</span><span>${esc(hint)}</span></span>` +
                `<span class="ai-role-model">${esc(r.model || "Pick a model on the left")}</span>` +
                `<span class="ai-role-opts">${esc(engLabel)} · ${esc(effLabel)}</span>`;
        };
        renderCard(els.roleThinking, "thinking", state.same ? "Thinking and Looking" : "Thinking", state.same ? "chat, plans and reading images" : "chat, plans, prompts");
        renderCard(els.roleLooking, "looking", "Looking", "reading images");
        renderCard(els.rolePlanWriter, "plan_writer", "Plan Writer", "writes the final plan");

        const actRole = roleRef();
        const roleName = isSub ? "Plan Writer" : (state.same ? "both" : (state.activeRole === "thinking" ? "Thinking" : "Looking"));
        els.effortHeading.textContent = `How hard it thinks (${roleName})`;
        const extraEffs = (actRole._efforts || []).includes("xhigh") ? [...EFFORTS, { id: "xhigh", label: "XHigh" }] : EFFORTS;
        els.effortGroup.innerHTML = "";
        for (const ef of extraEffs) {
            const b = document.createElement("button");
            b.type = "button";
            b.className = "ai-effort-btn" + ((actRole.effort || "") === ef.id ? " active" : "");
            b.textContent = ef.label;
            b.addEventListener("click", () => {
                if (actRole._effort_in_id && actRole._base_id) {
                    const effs = actRole._efforts || [];
                    const chosen = ef.id && effs.includes(ef.id) ? ef.id : (effs[0] || "low");
                    actRole.effort = chosen;
                    actRole.model = `${actRole._base_id}-${chosen}`;
                } else {
                    actRole.effort = ef.id;
                }
                if (isSub) { state.sub.dirty = true; els.subResult.hidden = true; }
                renderBrowserRight();
            });
            els.effortGroup.appendChild(b);
        }

        // More settings sync
        els.draftTemp.value = actRole.temperature == null ? "" : String(actRole.temperature);
        els.draftMaxTok.value = actRole.max_tokens ? String(actRole.max_tokens) : "";
        els.draftCheapest.checked = actRole.cheapest_provider !== false;

        // Backup options
        const curFb = (d.fallback && d.fallback.mode === "config" && d.fallback.config_id)
            ? `config:${d.fallback.config_id}`
            : ((d.fallback && d.fallback.mode) || "stop");
        const opts = [
            { v: "stop", label: "Stop and report" },
            { v: "ask", label: "Ask me to switch" },
        ];
        for (const c of state.configs) {
            opts.push({ v: `config:${c.id}`, label: `Switch to ${c.name}` });
        }
        els.draftFallback.innerHTML = opts.map((o) =>
            `<option value="${esc(o.v)}"${o.v === curFb ? " selected" : ""}>${esc(o.label)}</option>`
        ).join("");

        // Note
        if (d.thinking.engine === "openrouter") {
            els.draftNote.textContent = "Pay per message through OpenRouter. Memory use and chat cost show under the chat title.";
        } else if (d.thinking.engine === "claude_cli") {
            els.draftNote.textContent = "Uses your Claude subscription: $0 per message, counted against your 5-hour and weekly Claude limits.";
        } else {
            els.draftNote.textContent = "Uses your Google plan (Antigravity): $0 per message, counted against your Google plan limits.";
        }
    }

    function renderBrowser() {
        renderEngFilters();
        renderModelsTable();
        renderBrowserRight();
    }

    async function loadCatalog(force = false) {
        if (state.catalogLoading) return;
        state.catalogLoading = true;
        state.catalogError = "";
        if (state.browserOpen) renderBrowser();
        try {
            const res = await apiJson(`/api/ai/catalog${force ? "?force=1" : ""}`);
            state.catalog = Array.isArray(res.models) ? res.models : [];
            state.catalogNote = res.note || "";
            if (res.session) state.session = res.session;
            state.catalogLoaded = true;
            state.catalogLoading = false;
            // Enrich draft metadata if model is already in catalog
            for (const r of [state.draft.thinking, state.draft.looking, state.sub.role]) {
                const base = catalogModelBaseId(r.model, r.engine);
                const found = state.catalog.find((m) => m.engine === r.engine && m.id === base);
                if (found) {
                    r._efforts = found.efforts || [];
                    r._effort_in_id = !!found.effort_in_id;
                    r._base_id = found.id;
                }
            }
            if (state.browserOpen) renderBrowser();
        } catch (err) {
            state.catalogError = `Could not load the model list: ${err.message || err}`;
            if (state.catalogLoaded) state.catalogNote = state.catalogError;
            state.catalogLoading = false;
            if (state.browserOpen) renderBrowser();
        }
    }

    function openBrowser(panel) {   // panel "subagents" opens straight on that tab
        setPopovers(false, false);
        const cur = activeConfigObj();
        state.editingId = "";
        if (cur) {
            state.draft = {
                name: `${cur.name} 2`,
                thinking: enrichRole({ ...cur.thinking }),
                looking: enrichRole({ ...cur.looking }),
                fallback: { ...(cur.fallback || { mode: "stop", config_id: "" }) },
            };
            state.same = rolesEqual(cur.thinking, cur.looking);
        }
        state.panel = panel === "subagents" ? "subagents" : "config";
        state.activeRole = state.panel === "subagents" ? "plan_writer" : "thinking";
        state.sub.dirty = false;
        // Never show or save the values from an earlier opening: locked until the fresh ones arrive.
        state.sub.loaded = false;
        state.sub.error = "";
        state.browserOpen = true;
        els.testResult.hidden = true;
        els.browserOverlay.hidden = false;
        applySavedSize();
        renderBrowser();
        renderSessionNote();
        els.subResult.hidden = true;
        loadSubagents();
        refreshAll().then(() => { if (state.browserOpen && state.panel === "subagents") renderNanoBanana(); });
        if (!state.catalogLoaded) loadCatalog(false);
        setTimeout(() => els.browserSearch && els.browserSearch.focus(), 40);
    }

    function closeBrowser() {
        state.browserOpen = false;
        els.browserOverlay.hidden = true;
    }

    function cleanRole(r) {
        return {
            engine: r.engine || "openrouter",
            model: r.model || "",
            effort: r.effort || "",
            temperature: r.temperature === "" ? null : r.temperature,
            max_tokens: Number(r.max_tokens || 0),
            cheapest_provider: r.cheapest_provider !== false,
        };
    }

    function cleanDraftPayload() {
        syncSame();
        const out = {
            name: (els.draftName.value || state.draft.name || "My configuration").trim(),
            thinking: cleanRole(state.draft.thinking),
            looking: cleanRole(state.draft.looking),
            fallback: { ...state.draft.fallback },
        };
        if (state.editingId) out.id = state.editingId;
        return out;
    }

    async function testDraft() {
        if (state.testing) return;
        state.testing = true;
        els.draftTest.disabled = true;
        els.draftTest.textContent = "Testing…";
        els.testResult.hidden = false;
        els.testResult.className = "ai-test-result";
        els.testResult.textContent = "Sending a short test message…";
        try {
            const payload = cleanDraftPayload();
            const res = await apiJson("/api/ai/test", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ config: payload }),
            });
            const lines = (res.results || []).map((r) =>
                r.ok
                    ? `${r.role}: OK (${r.seconds}s · reply "${r.reply || "OK"}")`
                    : `${r.role}: Failed — ${r.error || "error"}`
            );
            els.testResult.className = "ai-test-result " + (res.ok ? "ok" : "fail");
            els.testResult.textContent = lines.join(" | ") || (res.ok ? "Connection OK" : "Test failed");
            await refreshLive();
        } catch (err) {
            els.testResult.className = "ai-test-result fail";
            els.testResult.textContent = err.message || String(err);
        } finally {
            state.testing = false;
            els.draftTest.disabled = false;
            els.draftTest.textContent = "Test it";
        }
    }

    async function saveDraft() {
        if (state.saving) return;
        const payload = cleanDraftPayload();
        if (!payload.thinking.model) {
            els.testResult.hidden = false;
            els.testResult.className = "ai-test-result fail";
            els.testResult.textContent = "Pick a model for the Thinking role first.";
            return;
        }
        state.saving = true;
        els.draftSave.disabled = true;
        try {
            const saved = await apiJson("/api/ai/configs", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload),
            });
            const wasActive = !!state.editingId && state.editingId === state.activeId;
            const wasEdit = !!state.editingId;
            await refreshAll();
            if (saved && saved.config && saved.config.id && (!wasEdit || wasActive)) {
                await activateConfig(saved.config.id);
            }
            console.log(`[AIConfig] ${wasEdit ? "Updated" : "Saved new"} configuration '${payload.name}' (${saved && saved.config && saved.config.id}).`);
            if (typeof window.toast === "function") window.toast(wasEdit ? `Saved changes to ${payload.name}` : `Added ${payload.name}`, "success");
            closeBrowser();
        } catch (err) {
            els.testResult.hidden = false;
            els.testResult.className = "ai-test-result fail";
            els.testResult.textContent = err.message || String(err);
        } finally {
            state.saving = false;
            els.draftSave.disabled = false;
        }
    }

    // ---------------- resizable window (size is remembered) ----------------
    const SIZE_KEY = "aiBrowserSize";
    function applySavedSize() {
        try {
            const v = JSON.parse(localStorage.getItem(SIZE_KEY) || "null");
            if (v && v.w && v.h && els.dialog) {
                els.dialog.style.width = Math.min(v.w, window.innerWidth - 20) + "px";
                els.dialog.style.height = Math.min(v.h, window.innerHeight - 20) + "px";
            }
        } catch { /* ignore */ }
    }
    function wireResize() {
        document.querySelectorAll("#ai-browser-dialog .ai-rs").forEach((h) => {
            h.addEventListener("pointerdown", (e) => {
                e.preventDefault();
                const dlg = els.dialog; const r0 = dlg.getBoundingClientRect();
                const sx = e.clientX, sy = e.clientY, mode = h.dataset.rs;
                h.setPointerCapture(e.pointerId);
                const move = (ev) => {
                    // the window is centred, so each edge moves half of the total growth
                    if (mode === "r" || mode === "c") dlg.style.width = Math.max(Math.min(900, window.innerWidth - 20), Math.min(window.innerWidth - 20, r0.width + (ev.clientX - sx) * 2)) + "px";
                    if (mode === "b" || mode === "c") dlg.style.height = Math.max(480, Math.min(window.innerHeight - 20, r0.height + (ev.clientY - sy) * 2)) + "px";
                };
                const up = () => {
                    h.removeEventListener("pointermove", move); h.removeEventListener("pointerup", up); h.removeEventListener("pointercancel", up);
                    const r = dlg.getBoundingClientRect();
                    try { localStorage.setItem(SIZE_KEY, JSON.stringify({ w: Math.round(r.width), h: Math.round(r.height) })); } catch { /* ignore */ }
                    console.log(`[AIConfig] Window resized to ${Math.round(r.width)}x${Math.round(r.height)} and remembered.`);
                    schedulePricing();
                };
                h.addEventListener("pointermove", move); h.addEventListener("pointerup", up); h.addEventListener("pointercancel", up);
            });
        });
    }

    // A new chat starts clean: drop numbers that belonged to the previous chat, then ask the server.
    function onSessionChanged() {
        const live = state.live;
        if (live) {
            state.localCtx = 0;
            state.live = { ...live, last: null, chat_cost_usd: 0, last_error: null, context: { used: 0, window: (live.context && live.context.window) || 0 } };
            renderBar();
            if (state.usageOpen) renderUsagePopover();
        }
        console.log("[AIConfig] New session: cleared the usage numbers of the previous chat.");
        refreshLive();
    }
    window.addEventListener("ah-session-changed", onSessionChanged);
    window.__getActiveAiConfigId = () => state.activeId || "";
    window.__activateAiConfigId = (cid) => {
        if (!cid || cid === state.activeId) return;
        if (!state.configs.some((c) => c.id === cid)) return;
        return activateConfig(cid);
    };
    document.addEventListener("click", (e) => {
        const b = e.target && e.target.closest && e.target.closest("#assistant-clear");
        if (b) setTimeout(onSessionChanged, 400);
    });

    // ---------------- DOM construction ----------------

    function mountUI() {
        const panel = document.getElementById("assistant-panel");
        const header = panel && panel.querySelector(".assistant-header");
        if (!panel || !header || document.getElementById("ai-cfg-bar")) return;

        const bar = document.createElement("div");
        bar.className = "ai-cfg-bar";
        bar.id = "ai-cfg-bar";
        bar.innerHTML = `
            <button type="button" class="ai-cfg-pill" id="ai-cfg-pill" aria-haspopup="menu" aria-expanded="false" title="AI configuration · Ctrl+M">
                <span class="ai-cfg-dot" id="ai-cfg-dot"></span>
                <span class="ai-cfg-pill-name" id="ai-cfg-pill-name">Everyday</span>
                <span class="ai-cfg-pill-eng" id="ai-cfg-pill-eng">OpenRouter</span>
                <svg class="ai-cfg-chev" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="6 9 12 15 18 9"/></svg>
            </button>
            <button type="button" class="ai-cfg-pill ai-usage-pill" id="ai-usage-pill" aria-expanded="false" title="Usage details">
                <span class="ai-ctx-wrap" title="How much of the chat model's memory this chat is using">Memory <span class="ai-ctx-track"><span class="ai-ctx-fill" id="ai-ctx-fill"></span></span> <span id="ai-ctx-text">—</span></span>
                <span id="ai-usage-meter"></span>
            </button>
            <div class="ai-cfg-pop ai-cfg-menu" id="ai-cfg-popover" role="menu" aria-label="AI configurations" hidden>
                <div class="ai-pop-kicker">Your Configurations</div>
                <div class="ai-cfg-list" id="ai-cfg-list"></div>
                <div class="ai-cfg-sep"></div>
                <button type="button" class="ai-cfg-item ai-cfg-browse-btn" id="ai-cfg-open-browser" role="menuitem">
                    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="7"/><line x1="16.5" y1="16.5" x2="21" y2="21"/></svg>
                    <span>Browse all models and make a configuration…</span>
                </button>
            </div>
            <div class="ai-cfg-pop ai-usage-pop" id="ai-usage-popover" role="dialog" aria-label="Usage details" hidden>
                <div class="ai-usage-head">
                    <span class="ai-usage-title" id="ai-usage-title">Everyday</span>
                    <span class="ai-usage-eng" id="ai-usage-eng">OpenRouter</span>
                </div>
                <div class="ai-usage-bars" id="ai-usage-bars"></div>
                <div class="ai-usage-facts" id="ai-usage-facts"></div>
                <div class="ai-usage-err" id="ai-usage-err" hidden></div>
            </div>
        `;
        header.insertAdjacentElement("afterend", bar);

        const overlay = document.createElement("div");
        overlay.className = "ai-browser-overlay";
        overlay.id = "ai-browser-overlay";
        overlay.hidden = true;
        overlay.innerHTML = `
            <button type="button" class="ai-browser-backdrop" id="ai-browser-backdrop" aria-label="Close the model browser"></button>
            <div class="ai-browser-dialog" id="ai-browser-dialog" role="dialog" aria-label="Models and configurations">
                <div class="ai-browser-left">
                    <h3 class="ai-browser-title">Models</h3>
                    <div id="ai-eng-filters"></div>
                    <div class="ai-cfg-sep"></div>
                    <div class="ai-cap-head">Must have</div>
                    <div id="ai-cap-filters"></div>
                </div>
                <div class="ai-browser-center">
                    <label class="ai-search-wrap">
                        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="7"/><line x1="16.5" y1="16.5" x2="21" y2="21"/></svg>
                        <input id="ai-browser-search" aria-label="Search models" placeholder="Search by name, maker or ability">
                    </label>
                    <div class="ai-browser-note" id="ai-browser-note" hidden></div>
                    <div class="ai-model-thead"><span>Model</span><span data-tip="How much text the model can keep in mind at once">Memory</span><span data-tip="Price per million tokens for what you send and what it replies (a token is about three quarters of a word), from the cheapest provider">Price send / reply</span><span data-tip="Price per million tokens for text sent again: the price to reuse it / the price to save it for reuse">Repeat reuse / save</span><span data-tip="What one of your average chats would cost">\u2248 per chat</span></div>
                    <div class="ai-model-rows" id="ai-model-rows"></div>
                    <div class="ai-session-note" id="ai-session-note"></div>
                </div>
                <div class="ai-browser-right">
                    <div class="ai-right-head">
                        <h3 class="ai-browser-title" id="ai-draft-title" style="padding:0">New configuration</h3>
                        <button type="button" class="ai-browser-close" id="ai-browser-close" title="Close" data-tip="Close this window">✕</button>
                    </div>
                    <div class="ai-effort-bar ai-panel-tabs" role="tablist">
                        <button type="button" class="ai-effort-btn active" id="ai-tab-config" role="tab">Configurations</button>
                        <button type="button" class="ai-effort-btn" id="ai-tab-sub" role="tab">Subagents</button>
                    </div>
                    <div class="ai-draft-note ai-sub-only">Subagents are helper models. These settings apply whichever model configuration is in use.</div>
                    <div class="ai-existing ai-cfg-only" id="ai-existing">
                        <div class="ai-existing-head"><span class="ai-field-lbl">Your Configurations</span><button type="button" class="ai-btn ai-btn-ghost ai-btn-mini" id="ai-new-config" data-tip="Start a blank new configuration">+ New</button></div>
                        <div class="ai-existing-list" id="ai-existing-list"></div>
                    </div>
                    <label class="ai-field ai-cfg-only">
                        <span class="ai-field-lbl">Name</span>
                        <input class="ai-field-input" id="ai-draft-name" value="My configuration">
                    </label>
                    <label class="ai-same-row ai-cfg-only" for="ai-same-toggle" data-tip="One model and one set of settings reads text and looks at pictures"><input type="checkbox" id="ai-same-toggle"><span>Use the same model and settings for both Thinking and Looking</span></label>
                    <button type="button" class="ai-role-card active ai-cfg-only" id="ai-role-thinking"></button>
                    <button type="button" class="ai-role-card ai-cfg-only" id="ai-role-looking"></button>
                    <div class="ai-test-result ai-sub-only" id="ai-sub-status"><span id="ai-sub-status-text"></span> <button type="button" class="ai-btn ai-btn-ghost ai-btn-mini" id="ai-sub-retry" hidden>Try again</button></div>
                    <label class="ai-same-row ai-sub-only" for="ai-pw-toggle"><input type="checkbox" id="ai-pw-toggle"><span>Plan Writer: let a second model write the final plan and prompts when the chat model hands over</span></label>
                    <button type="button" class="ai-role-card ai-sub-only" id="ai-role-plan-writer" hidden></button>
                    <div class="ai-field" id="ai-effort-field">
                        <span class="ai-field-lbl" id="ai-effort-heading">Thinking effort (Thinking)</span>
                        <div class="ai-effort-bar" id="ai-effort-group"></div>
                    </div>
                    <details class="ai-more-settings" id="ai-more-settings">
                        <summary>More settings</summary>
                        <div class="ai-more-grid">
                            <span data-tip="Temperature: higher gives more varied replies">Creativity</span>
                            <input class="ai-mini-input" id="ai-draft-temp" type="number" step="0.1" min="0" max="2" placeholder="model default">
                            <span data-tip="Most tokens one reply may use">Longest reply</span>
                            <input class="ai-mini-input" id="ai-draft-max-tokens" type="number" step="256" min="0" placeholder="model default">
                            <span>Use the cheapest provider</span>
                            <label style="text-align:right;cursor:pointer"><input type="checkbox" id="ai-draft-cheapest" checked></label>
                            <span class="ai-cfg-only">If unavailable or out of limit</span>
                            <select class="ai-mini-select ai-cfg-only" id="ai-draft-fallback"></select>
                        </div>
                    </details>
                    <div class="ai-draft-note ai-cfg-only" id="ai-draft-note"></div>
                    <div class="ai-test-result ai-cfg-only" id="ai-test-result" hidden></div>
                    <div class="ai-right-actions ai-cfg-only">
                        <button type="button" class="ai-btn ai-btn-ghost" id="ai-draft-test">Test it</button>
                        <button type="button" class="ai-btn ai-btn-primary" id="ai-draft-save">Save configuration</button>
                    </div>
                    <div class="ai-test-result ai-sub-only" id="ai-sub-result" hidden></div>
                    <div class="ai-right-actions ai-sub-only ai-sub-actions">
                        <button type="button" class="ai-btn ai-btn-primary" id="ai-sub-save">Save Plan Writer</button>
                    </div>
                    <div class="ai-sub-only ai-nano-section">
                        <div class="ai-field-lbl">Nano Banana (image maker)</div>
                        <div id="ai-nano-box"></div>
                    </div>
                </div>
                <span class="ai-rs ai-rs-r" data-rs="r" data-tip="Drag to make the window wider"></span>
                <span class="ai-rs ai-rs-b" data-rs="b" data-tip="Drag to make the window taller"></span>
                <span class="ai-rs ai-rs-c" data-rs="c" data-tip="Drag to resize the window"></span>
            </div>
        `;
        document.body.appendChild(overlay);

        // Cache element refs
        els.bar = bar;
        els.cfgPill = document.getElementById("ai-cfg-pill");
        els.cfgDot = document.getElementById("ai-cfg-dot");
        els.cfgName = document.getElementById("ai-cfg-pill-name");
        els.cfgEng = document.getElementById("ai-cfg-pill-eng");
        els.usagePill = document.getElementById("ai-usage-pill");
        els.ctxFill = document.getElementById("ai-ctx-fill");
        els.ctxText = document.getElementById("ai-ctx-text");
        els.usageMeter = document.getElementById("ai-usage-meter");
        els.cfgPop = document.getElementById("ai-cfg-popover");
        els.cfgList = document.getElementById("ai-cfg-list");
        els.openBrowserBtn = document.getElementById("ai-cfg-open-browser");
        els.usagePop = document.getElementById("ai-usage-popover");
        els.usageTitle = document.getElementById("ai-usage-title");
        els.usageEng = document.getElementById("ai-usage-eng");
        els.usageBars = document.getElementById("ai-usage-bars");
        els.usageFacts = document.getElementById("ai-usage-facts");
        els.usageErr = document.getElementById("ai-usage-err");

        els.browserOverlay = overlay;
        els.browserBackdrop = document.getElementById("ai-browser-backdrop");
        els.browserClose = document.getElementById("ai-browser-close");
        els.engFilters = document.getElementById("ai-eng-filters");
        els.capFilters = document.getElementById("ai-cap-filters");
        els.browserSearch = document.getElementById("ai-browser-search");
        els.browserNote = document.getElementById("ai-browser-note");
        els.modelRows = document.getElementById("ai-model-rows");
        els.draftName = document.getElementById("ai-draft-name");
        els.roleThinking = document.getElementById("ai-role-thinking");
        els.roleLooking = document.getElementById("ai-role-looking");
        els.pwToggle = document.getElementById("ai-pw-toggle");
        els.rolePlanWriter = document.getElementById("ai-role-plan-writer");
        els.right = overlay.querySelector(".ai-browser-right");
        els.tabConfig = document.getElementById("ai-tab-config");
        els.tabSub = document.getElementById("ai-tab-sub");
        els.subStatus = document.getElementById("ai-sub-status");
        els.subStatusText = document.getElementById("ai-sub-status-text");
        els.subRetry = document.getElementById("ai-sub-retry");
        els.subResult = document.getElementById("ai-sub-result");
        els.subSave = document.getElementById("ai-sub-save");
        els.nanoBox = document.getElementById("ai-nano-box");
        els.effortField = document.getElementById("ai-effort-field");
        els.moreSettings = document.getElementById("ai-more-settings");
        els.effortHeading = document.getElementById("ai-effort-heading");
        els.effortGroup = document.getElementById("ai-effort-group");
        els.draftTemp = document.getElementById("ai-draft-temp");
        els.draftMaxTok = document.getElementById("ai-draft-max-tokens");
        els.draftCheapest = document.getElementById("ai-draft-cheapest");
        els.draftFallback = document.getElementById("ai-draft-fallback");
        els.draftNote = document.getElementById("ai-draft-note");
        els.testResult = document.getElementById("ai-test-result");
        els.draftTest = document.getElementById("ai-draft-test");
        els.draftSave = document.getElementById("ai-draft-save");
        els.draftTitle = document.getElementById("ai-draft-title");
        els.existingList = document.getElementById("ai-existing-list");
        els.newConfig = document.getElementById("ai-new-config");
        els.sameToggle = document.getElementById("ai-same-toggle");
        els.dialog = document.getElementById("ai-browser-dialog");

        // Capability checkboxes
        els.capFilters.innerHTML = "";
        for (const cap of CAP_FILTERS) {
            const lbl = document.createElement("label");
            lbl.className = "ai-cap-row";
            lbl.innerHTML = `<input type="checkbox" data-cap="${esc(cap.id)}"><span>${esc(cap.label)}</span>`;
            const cb = lbl.querySelector("input");
            cb.checked = !!state.caps[cap.id];
            cb.addEventListener("change", () => {
                state.caps[cap.id] = cb.checked;
                renderModelsTable();
            });
            els.capFilters.appendChild(lbl);
        }

        // Event bindings
        els.cfgPill.addEventListener("click", (e) => {
            e.stopPropagation();
            setPopovers(!state.cfgOpen, false);
        });
        els.usagePill.addEventListener("click", (e) => {
            e.stopPropagation();
            setPopovers(false, !state.usageOpen);
        });
        els.openBrowserBtn.addEventListener("click", openBrowser);
        els.browserBackdrop.addEventListener("click", closeBrowser);
        els.browserClose.addEventListener("click", closeBrowser);
        els.browserSearch.addEventListener("input", () => {
            state.searchQuery = els.browserSearch.value || "";
            renderModelsTable();
        });
        els.draftName.addEventListener("input", () => {
            state.draft.name = els.draftName.value;
        });
        els.roleThinking.addEventListener("click", () => {
            state.activeRole = "thinking";
            renderBrowser();
        });
        els.roleLooking.addEventListener("click", () => {
            state.activeRole = "looking";
            renderBrowser();
        });
        els.pwToggle.addEventListener("change", () => {
            state.sub.enabled = !!els.pwToggle.checked;
            state.sub.dirty = true;
            els.subResult.hidden = true;
            renderBrowser();
        });
        els.rolePlanWriter.addEventListener("click", () => {
            state.activeRole = "plan_writer";
            renderBrowser();
        });
        els.tabConfig.addEventListener("click", () => showPanel("config"));
        els.tabSub.addEventListener("click", () => showPanel("subagents"));
        els.subRetry.addEventListener("click", loadSubagents);
        els.subSave.addEventListener("click", savePlanWriter);
        els.draftTemp.addEventListener("change", () => {
            const v = els.draftTemp.value.trim();
            roleRef().temperature = v === "" ? null : Number(v);
            if (state.panel === "subagents") state.sub.dirty = true;
        });
        els.draftMaxTok.addEventListener("change", () => {
            const v = parseInt(els.draftMaxTok.value || "0", 10);
            roleRef().max_tokens = Number.isNaN(v) ? 0 : Math.max(0, v);
            if (state.panel === "subagents") state.sub.dirty = true;
        });
        els.draftCheapest.addEventListener("change", () => {
            roleRef().cheapest_provider = !!els.draftCheapest.checked;
            if (state.panel === "subagents") state.sub.dirty = true;
        });
        els.draftFallback.addEventListener("change", () => {
            const val = els.draftFallback.value;
            if (val.startsWith("config:")) {
                state.draft.fallback = { mode: "config", config_id: val.slice(7) };
            } else {
                state.draft.fallback = { mode: val, config_id: "" };
            }
        });
        els.newConfig.addEventListener("click", newConfigDraft);
        els.sameToggle.addEventListener("change", () => {
            state.same = !!els.sameToggle.checked;
            if (state.same) state.draft.looking = { ...state.draft.thinking };
            renderBrowser();
        });
        els.modelRows.addEventListener("scroll", schedulePricing);
        wireResize();
        els.draftTest.addEventListener("click", testDraft);
        els.draftSave.addEventListener("click", saveDraft);

        // Close popovers on outside click
        document.addEventListener("click", (e) => {
            if ((state.cfgOpen || state.usageOpen) && !bar.contains(e.target)) {
                setPopovers(false, false);
            }
        });

        // Keyboard shortcuts: Ctrl+M toggles shortlist popover; Esc closes popovers/browser
        document.addEventListener("keydown", (e) => {
            if (e.ctrlKey && !e.altKey && !e.metaKey && (e.key === "m" || e.key === "M")) {
                e.preventDefault();
                if (state.browserOpen) closeBrowser();
                setPopovers(!state.cfgOpen, false);
            } else if (e.key === "Escape") {
                if (state.browserOpen) closeBrowser();
                else if (state.cfgOpen || state.usageOpen) setPopovers(false, false);
            }
        });

        // Hook global app.js handlers safely so usage & config changes stay live
        if (typeof window.updateTokenLine === "function" && !window.__aiCfgTokenWrapped) {
            const origUpdateTokenLine = window.updateTokenLine;
            window.__aiCfgTokenWrapped = true;
            window.updateTokenLine = function (usage) {
                try { origUpdateTokenLine.apply(this, arguments); } finally {
                    const c = usage && typeof usage === "object" ? (Number(usage.context_tokens) || Number(usage.prompt_tokens) || 0) : 0;
                    if (c > 0) { state.localCtx = c; renderBar(); console.log(`[AIConfig] Context meter fed from the reply's input tokens: ${c}.`); }
                    refreshLive();
                }
            };
        }
        if (typeof window.handleProgressEvent === "function" && !window.__aiCfgWsWrapped) {
            const origHandleWs = window.handleProgressEvent;
            window.__aiCfgWsWrapped = true;
            window.handleProgressEvent = function (event) {
                if (event && event.type === "ai_config_changed") {
                    refreshAll();
                }
                return origHandleWs.apply(this, arguments);
            };
        }

        window.aiConfigUI = { refreshAll, refreshLive, openBrowser, closeBrowser, setPopovers };
        refreshAll();
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", mountUI);
    } else {
        mountUI();
    }
})();

/* AFTER HOURS Phase 5 pages (2026-12-17):
 * Experiments, Spending (read-only), Library hub, and Settings ("Mood & appearance").
 * Mounts inside #views only when html.ah is active; safe if Classic look is active
 * (returns hosted Settings cards to #view-system when switching back to Classic).
 * Logs via window.AH.log("[Pages] ...").
 */
(function () {
    "use strict";
    const AH = window.AH;
    if (!AH || window.__ahPages) return;
    window.__ahPages = true;

    const html = document.documentElement;
    const $ = (id) => document.getElementById(id);
    const plog = (m, l) => AH.log("[Pages] " + m, l);

    const ICON = {
        book: '<svg viewBox="0 0 24 24"><path d="M4 19.5A2.5 2.5 0 016.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 014 19.5v-15A2.5 2.5 0 016.5 2z"/></svg>',
        layers: '<svg viewBox="0 0 24 24"><polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/></svg>',
        people: '<svg viewBox="0 0 24 24"><path d="M17 21v-2a4 4 0 00-4-4H5a4 4 0 00-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 00-3-3.87"/><path d="M16 3.13a4 4 0 010 7.75"/></svg>',
        brain: '<svg viewBox="0 0 24 24"><path d="M12 4.5a2.5 2.5 0 00-4.96-.46 2.5 2.5 0 00-1.98 3 2.5 2.5 0 00-1.32 4.24 3 3 0 00.34 5.58 2.5 2.5 0 002.96 3.08A2.5 2.5 0 0012 19.5a2.5 2.5 0 004.96.44 2.5 2.5 0 002.96-3.08 3 3 0 00.34-5.58 2.5 2.5 0 00-1.32-4.24 2.5 2.5 0 00-1.98-3A2.5 2.5 0 0012 4.5"/><path d="M12 4.5v15"/></svg>',
        monitor: '<svg viewBox="0 0 24 24"><rect x="2" y="3" width="20" height="14" rx="2"/><line x1="8" y1="21" x2="16" y2="21"/><line x1="12" y1="17" x2="12" y2="21"/></svg>',
        flag: '<svg viewBox="0 0 24 24"><path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z"/><line x1="4" y1="22" x2="4" y2="15"/></svg>',
    };

    const SUB_VIEWS = ["library", "characters", "system", "reports"];
    const AH_ONLY_VIEWS = ["experiments", "spending", "ah-library", "settings"];

    const expState = {
        groups: [],
        selectedId: "",
        selectedRun: "",
        syncZoom: false,
        winners: {}, // { group_id: image_id } stored locally
        flickerPair: [],
        flickerIdx: 0,
    };
    try {
        expState.winners = JSON.parse(localStorage.getItem("ahExpWinners") || "{}") || {};
    } catch (e) { expState.winners = {}; }

    function esc(s) {
        return String(s == null ? "" : s)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    function fmtUsd(v) {
        const n = Math.max(0, Number(v || 0));
        return "$" + n.toFixed(2);
    }

    async function fetchJson(url, opts) {
        const r = await fetch(url, opts);
        let j = null;
        try { j = await r.json(); } catch (e) { j = null; }
        if (!r.ok) throw new Error((j && (j.detail || j.error)) || ("HTTP " + r.status));
        return j || {};
    }

    function thumbUrlFor(filename) {
        const item = (typeof galleryItems !== "undefined" && Array.isArray(galleryItems))
            ? galleryItems.find((g) => g.name === filename)
            : null;
        if (item && item.thumb) return item.thumb + "&size=360&v=" + (item.mtime || 0);
        if (item && item.url) return item.url + "?v=" + (item.mtime || 0);
        return "/api/outputs/thumb?name=" + encodeURIComponent(filename) + "&size=360";
    }

    function fullUrlFor(filename) {
        const item = (typeof galleryItems !== "undefined" && Array.isArray(galleryItems))
            ? galleryItems.find((g) => g.name === filename)
            : null;
        if (item && item.url) return item.url + "?v=" + (item.mtime || 0);
        return "/outputs/" + encodeURIComponent(filename);
    }

    // ------------------------------------------------------------------ Mount
    function ensureViews() {
        const views = $("views");
        if (!views) return false;

        if (!$("ah-view-experiments")) {
            const sec = document.createElement("section");
            sec.className = "view ah-page-view";
            sec.id = "ah-view-experiments";
            sec.dataset.view = "experiments";
            sec.innerHTML =
                '<nav class="ah-g-card ah-exp-nav" aria-label="Experiments">' +
                '  <div class="ah-exp-nav-head">' +
                '    <h2 class="ah-serif">Experiments</h2>' +
                '    <button type="button" class="ah-pill-btn" id="ah-exp-refresh" style="min-height:32px;padding:0 12px;font-size:12.5px">Refresh</button>' +
                '  </div>' +
                '  <div class="ah-exp-nav-list" id="ah-exp-list"></div>' +
                '</nav>' +
                '<section class="ah-g-card ah-exp-detail" id="ah-exp-detail" aria-live="polite"></section>';
            views.appendChild(sec);
            $("ah-exp-refresh").addEventListener("click", () => loadExperiments(true));
        }

        if (!$("ah-view-spending")) {
            const sec = document.createElement("section");
            sec.className = "view ah-page-view";
            sec.id = "ah-view-spending";
            sec.dataset.view = "spending";
            sec.innerHTML =
                '<div class="ah-spend-wrap">' +
                '  <div class="ah-spend-tiles" id="ah-spend-tiles"></div>' +
                '  <section class="ah-g-card ah-spend-table-card">' +
                '    <div class="ah-spend-head">' +
                '      <h2 class="ah-serif">By session</h2>' +
                '      <div class="ah-spend-links" id="ah-spend-links"></div>' +
                '    </div>' +
                '    <div class="ah-spend-grid" id="ah-spend-rows"></div>' +
                '    <div class="ah-spend-note" id="ah-spend-note"></div>' +
                '  </section>' +
                '</div>';
            views.appendChild(sec);
        }

        if (!$("ah-view-library")) {
            const sec = document.createElement("section");
            sec.className = "view ah-page-view";
            sec.id = "ah-view-library";
            sec.dataset.view = "ah-library";
            sec.innerHTML = '<div class="ah-lib-grid" id="ah-lib-grid"></div>';
            views.appendChild(sec);
            renderLibraryHub();
        }

        if (!$("ah-view-settings")) {
            const sec = document.createElement("section");
            sec.className = "view ah-page-view";
            sec.id = "ah-view-settings";
            sec.dataset.view = "settings";
            sec.innerHTML =
                '<main class="ah-g-card ah-settings-card">' +
                '  <h1 class="ah-serif ah-settings-title">Mood &amp; appearance</h1>' +
                '  <div id="ah-settings-appearance-host"></div>' +
                '  <div class="ah-settings-row">' +
                '    <div>' +
                '      <div class="ah-settings-row-title">Notifications</div>' +
                '      <div class="ah-settings-row-sub">Windows alerts when a batch finishes, a pod fails, or a pod sits idle.</div>' +
                '    </div>' +
                '    <button type="button" class="ah-switch" id="ah-notif-toggle" aria-pressed="true" aria-label="Notifications"><span></span></button>' +
                '  </div>' +
                '  <div id="ah-settings-icon-host"></div>' +
                '  <div class="ah-engines-box">' +
                '    <div class="ah-engines-head">' +
                '      <div>' +
                '        <div class="ah-settings-row-title">AI engines &amp; configurations</div>' +
                '        <div class="ah-settings-row-sub" id="ah-engines-active">Loading active configuration\u2026</div>' +
                '      </div>' +
                '      <button type="button" class="ah-pill-btn" id="ah-open-model-browser">Browse models &amp; configurations\u2026</button>' +
                '    </div>' +
                '    <div class="ah-engines-chips" id="ah-engines-chips"></div>' +
                '  </div>' +
                '  <details class="ah-settings-advanced" id="ah-settings-advanced">' +
                '    <summary><span>Advanced &amp; system</span><span class="ah-settings-advanced-sub">GPU reliability, launch settings, agent mode, active listeners</span></summary>' +
                '    <div class="ah-settings-advanced-body" id="ah-settings-advanced-host"></div>' +
                '  </details>' +
                '</main>';
            views.appendChild(sec);
            wireSettingsControls();
        }

        ensureBackBars();
        return true;
    }

    function ensureBackBars() {
        SUB_VIEWS.forEach((vName) => {
            const view = $("view-" + vName);
            if (!view || view.querySelector(".ah-back-bar")) return;
            const bar = document.createElement("div");
            bar.className = "ah-back-bar";
            bar.innerHTML =
                '<button type="button" class="ah-back-pill" aria-label="Back to Library">\u2190 Back to Library</button>' +
                (vName === "reports"
                    ? '<button type="button" class="ah-back-pill" id="ah-reports-open-logs">Open App &amp; Pod Logs</button>'
                    : "");
            bar.querySelector(".ah-back-pill").addEventListener("click", () => AH.openPage("library"));
            const logsBtn = bar.querySelector("#ah-reports-open-logs");
            if (logsBtn) {
                logsBtn.addEventListener("click", () => {
                    if (typeof openDiagnostics === "function") openDiagnostics("app");
                    else if ($("btn-open-logs")) $("btn-open-logs").click();
                });
            }
            view.insertBefore(bar, view.firstChild);
        });
    }

    // --------------------------------------------------------- Library Hub
    const LIB_CARDS = [
        {
            id: "recipes",
            icon: "book",
            title: "Recipes",
            text: "Saved looks: model, LoRAs and settings. Import from an image or link.",
            open() {
                callSwitchView("library");
                if (typeof refreshRecipes === "function") refreshRecipes();
                setTimeout(() => { const v = $("view-library"); if (v) v.scrollTo({ top: 0, behavior: "smooth" }); }, 60);
            },
        },
        {
            id: "models",
            icon: "layers",
            title: "Models & LoRAs",
            text: "Everything pods download, with repair tools for broken links.",
            open() {
                callSwitchView("library");
                setTimeout(() => {
                    const target = $("custom-nodes-list") || $("baked-image-list");
                    if (target && target.closest(".card")) target.closest(".card").scrollIntoView({ behavior: "smooth" });
                }, 80);
            },
        },
        {
            id: "characters",
            icon: "people",
            title: "Characters",
            text: "Reusable women and body types for consistent images.",
            open() {
                callSwitchView("characters");
            },
        },
        {
            id: "training",
            icon: "brain",
            title: "Train a person",
            text: "Create or train a LoRA from photos.",
            open() {
                callSwitchView("characters");
                setTimeout(() => {
                    if (typeof openTraining === "function") openTraining();
                    else if ($("btn-train-person")) $("btn-train-person").click();
                }, 80);
            },
        },
        {
            id: "gpus",
            icon: "monitor",
            title: "GPUs & providers",
            text: "Reliability, speed, price limits; RunPod, Serverless, Vast, Modal.",
            open() {
                restoreAdvancedToSystem();
                callSwitchView("system");
                setTimeout(() => {
                    const card = $("gpu-stats-card") || $("launch-settings-card");
                    if (card) card.scrollIntoView({ behavior: "smooth" });
                }, 80);
            },
        },
        {
            id: "reports",
            icon: "flag",
            title: "Reports & logs",
            text: "Report a problem with a screenshot, or read the logs.",
            open() {
                callSwitchView("reports");
            },
        },
    ];

    function renderLibraryHub() {
        const grid = $("ah-lib-grid");
        if (!grid) return;
        grid.innerHTML = "";
        LIB_CARDS.forEach((c) => {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "ah-g-card ah-lib-card";
            btn.id = "ah-lib-card-" + c.id;
            btn.innerHTML =
                `<div class="ah-lib-card-head"><span class="ah-lib-icon">${ICON[c.icon] || ""}</span><h2 class="ah-serif">${esc(c.title)}</h2></div>` +
                `<p>${esc(c.text)}</p>`;
            btn.addEventListener("click", () => {
                plog("Library card opened: " + c.title + ".");
                c.open();
            });
            grid.appendChild(btn);
        });
    }

    // --------------------------------------------------------- Experiments Page
    function prettyVarTitle(raw, gid) {
        const s = String(raw || "").trim();
        if (!s) return gid || "Experiment";
        return s.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
    }

    function saveWinners() {
        try { localStorage.setItem("ahExpWinners", JSON.stringify(expState.winners)); } catch (e) { /* ignore */ }
    }

    async function loadExperiments(forceToast) {
        const listEl = $("ah-exp-list");
        const detailEl = $("ah-exp-detail");
        if (!listEl || !detailEl) return;
        try {
            const data = await fetchJson("/api/experiments");
            expState.groups = Array.isArray(data.groups) ? data.groups : [];
            if (!expState.selectedId && expState.groups.length) {
                expState.selectedId = String(expState.groups[0].group_id || "");
                expState.selectedRun = "";
            } else if (expState.selectedId && !expState.groups.some((g) => String(g.group_id || "") === expState.selectedId)) {
                expState.selectedId = expState.groups.length ? String(expState.groups[0].group_id || "") : "";
                expState.selectedRun = "";
            }
            renderExperimentsList();
            renderExperimentDetail();
            if (forceToast) AH.toast("Experiments refreshed");
            plog(`Loaded ${expState.groups.length} experiment group(s).`);
        } catch (err) {
            detailEl.innerHTML = `<div class="ah-exp-empty"><h2 class="ah-serif">Could not load experiments</h2><p>${esc(err && err.message || err)}</p></div>`;
            plog("Could not load experiments: " + (err && err.message || err), "warn");
        }
    }

    function renderExperimentsList() {
        const listEl = $("ah-exp-list");
        if (!listEl) return;
        listEl.innerHTML = "";
        if (!expState.groups.length) {
            listEl.innerHTML = '<div style="padding:12px 14px;font-size:13px;color:var(--dim)">No comparison runs recorded yet.</div>';
            return;
        }
        expState.groups.forEach((g) => {
            const gid = String(g.group_id || "");
            const imgs = Array.isArray(g.images) ? g.images : [];
            const runs = new Set(imgs.map((i) => String((i && i.run_id) || "legacy")));
            const winnerId = expState.winners[gid];
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "ah-exp-item" + (gid === expState.selectedId ? " active" : "");
            btn.innerHTML =
                `<span class="ah-exp-item-title">${esc(prettyVarTitle(g.variable, gid))}</span>` +
                `<span class="ah-exp-item-meta">${imgs.length} image${imgs.length === 1 ? "" : "s"} \u00b7 ${runs.size} run${runs.size === 1 ? "" : "s"}${winnerId ? " \u00b7 " + esc(winnerId) + " picked" : ""}</span>`;
            btn.addEventListener("click", () => {
                expState.selectedId = gid;
                expState.selectedRun = "";
                renderExperimentsList();
                renderExperimentDetail();
            });
            listEl.appendChild(btn);
        });
    }

    function describeAppliedDiff(img, baseline) {
        const parts = [];
        const ap = (img && img.applied) || {};
        const bap = (baseline && baseline.applied) || {};
        if (ap.loras && typeof ap.loras === "object") {
            for (const [k, v] of Object.entries(ap.loras)) {
                if (!baseline || (bap.loras && bap.loras[k] !== v)) {
                    const short = k.replace(/\.[^.]+$/, "").slice(0, 22);
                    parts.push(`${short} ${v}`);
                }
            }
        }
        if (ap.cfg != null && (!baseline || bap.cfg !== ap.cfg)) parts.push(`CFG ${ap.cfg}`);
        if (ap.steps != null && (!baseline || bap.steps !== ap.steps)) parts.push(`${ap.steps} steps`);
        if (parts.length) return parts.join(" \u00b7 ");
        if (img && img.intent) return String(img.intent).slice(0, 48);
        return (img && img.role) || "variant";
    }

    function openImageInAppViewer(filename) {
        if (typeof galleryItems !== "undefined" && Array.isArray(galleryItems)) {
            const idx = galleryItems.findIndex((g) => g.name === filename);
            if (idx >= 0 && typeof openViewer === "function") {
                openViewer(idx);
                return;
            }
        }
        if (typeof refreshGallery === "function") {
            refreshGallery().then(() => {
                if (typeof galleryItems !== "undefined" && Array.isArray(galleryItems)) {
                    const idx = galleryItems.findIndex((g) => g.name === filename);
                    if (idx >= 0 && typeof openViewer === "function") openViewer(idx);
                }
            }).catch(() => {});
        }
    }

    async function applyWinnerToRecipe(group, shown) {
        const gid = String(group.group_id || "");
        const winnerId = expState.winners[gid];
        const chosen = (winnerId && shown.find((i) => i.image_id === winnerId)) || shown[0];
        if (!chosen || !chosen.filename) {
            AH.toast("Pick an image first", "error");
            return;
        }
        if (typeof galleryItems !== "undefined" && Array.isArray(galleryItems) && typeof viewerSaveAsRecipe === "function") {
            let idx = galleryItems.findIndex((g) => g.name === chosen.filename);
            if (idx < 0 && typeof refreshGallery === "function") {
                await refreshGallery();
                idx = galleryItems.findIndex((g) => g.name === chosen.filename);
            }
            if (idx >= 0 && typeof openViewer === "function") {
                openViewer(idx);
                await viewerSaveAsRecipe();
                plog(`Applied winner ${chosen.image_id || chosen.filename} from experiment '${gid}' into recipe import.`);
                return;
            }
        }
        try {
            const res = await fetchJson("/api/recipes/import-output", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ filename: chosen.filename }),
            });
            AH.toast(`Imported settings from ${chosen.image_id || chosen.filename}`);
            plog(`Imported recipe draft from ${chosen.filename} (${res && res.draft ? "ready" : "ok"}).`);
        } catch (err) {
            AH.toast("Could not apply winner: " + (err && err.message || err), "error");
        }
    }

    function openFlickerCompare(items) {
        if (!items || items.length < 2) {
            AH.toast("Need at least 2 images in this batch to flicker-compare", "error");
            return;
        }
        let ov = $("ah-flicker-overlay");
        if (!ov) {
            ov = document.createElement("div");
            ov.id = "ah-flicker-overlay";
            ov.className = "ah-flicker-overlay";
            ov.hidden = true;
            ov.innerHTML =
                '<div class="ah-flicker-bar">' +
                '  <button type="button" class="ah-pill-btn" id="ah-flicker-close">\u2190 Back</button>' +
                '  <button type="button" class="ah-pill-btn primary" id="ah-flicker-flip">Flip (Space)</button>' +
                '  <span style="color:var(--dim);font-size:13px" id="ah-flicker-hint">Press Space or click the image to flip between A and B</span>' +
                '</div>' +
                '<div class="ah-flicker-stage">' +
                '  <img class="ah-flicker-img" id="ah-flicker-img" alt="Comparison">' +
                '  <div class="ah-flicker-badge" id="ah-flicker-badge"></div>' +
                '</div>';
            document.body.appendChild(ov);
            const flip = () => {
                if (!expState.flickerPair.length) return;
                expState.flickerIdx = (expState.flickerIdx + 1) % expState.flickerPair.length;
                renderFlickerFrame();
            };
            $("ah-flicker-close").addEventListener("click", () => { ov.hidden = true; });
            $("ah-flicker-flip").addEventListener("click", flip);
            $("ah-flicker-img").addEventListener("click", flip);
            document.addEventListener("keydown", (e) => {
                if (ov.hidden) return;
                if (e.key === "Escape") { ov.hidden = true; }
                else if (e.code === "Space") { e.preventDefault(); flip(); }
            });
        }
        expState.flickerPair = items.slice(0, 2);
        expState.flickerIdx = 0;
        ov.hidden = false;
        renderFlickerFrame();
    }

    function renderFlickerFrame() {
        const cur = expState.flickerPair[expState.flickerIdx];
        if (!cur) return;
        const img = $("ah-flicker-img");
        const badge = $("ah-flicker-badge");
        if (img) img.src = fullUrlFor(cur.filename);
        if (badge) badge.textContent = `${cur.image_id || "?"} \u00b7 ${cur.role || "image"}${cur.intent ? " \u2014 " + cur.intent.slice(0, 70) : ""}`;
    }

    function renderExperimentDetail() {
        const detailEl = $("ah-exp-detail");
        if (!detailEl) return;
        const group = expState.groups.find((g) => String(g.group_id || "") === expState.selectedId);
        if (!group) {
            detailEl.innerHTML =
                '<div class="ah-exp-empty">' +
                '  <h2 class="ah-serif">No experiments yet</h2>' +
                '  <p>Run an A/B comparison in Create to test one change across fixed seeds side by side. Your comparison groups and results will appear here.</p>' +
                '  <button type="button" class="ah-pill-btn primary" id="ah-exp-start-create">Start an experiment in Create</button>' +
                '</div>';
            const startBtn = $("ah-exp-start-create");
            if (startBtn) {
                startBtn.addEventListener("click", () => {
                    AH.openPage("create");
                    const expBtn = $("assistant-experiment");
                    if (expBtn) setTimeout(() => expBtn.click(), 120);
                });
            }
            return;
        }

        const gid = String(group.group_id || "");
        const allImages = (group.images || []).filter((i) => i && typeof i === "object");
        const batches = new Map();
        for (const im of allImages) {
            const rk = String(im.run_id || "").trim() || "legacy";
            if (!batches.has(rk)) batches.set(rk, []);
            batches.get(rk).push(im);
        }
        const batchKeys = Array.from(batches.keys()).sort((a, b) => {
            if (a === "legacy") return 1;
            if (b === "legacy") return -1;
            const ra = Math.max(...batches.get(a).map((i) => Number(i.recorded_at) || 0));
            const rb = Math.max(...batches.get(b).map((i) => Number(i.recorded_at) || 0));
            return rb - ra;
        });
        const curRun = (expState.selectedRun && batches.has(expState.selectedRun)) ? expState.selectedRun : (batchKeys[0] || "");
        const shown = curRun ? (batches.get(curRun) || []) : allImages;

        const baseline = shown.find((i) => i.role === "baseline") || shown[0];
        const roles = Array.from(new Set(shown.map((i) => i.role || "variant")));
        const seeds = [];
        const seedSeen = new Set();
        shown.forEach((i) => {
            const sd = i.applied && i.applied.seed != null ? String(i.applied.seed) : "";
            if (sd && !seedSeen.has(sd)) { seedSeen.add(sd); seeds.push(sd); }
        });

        const winnerId = expState.winners[gid] || "";
        const summaryLine = shown.length
            ? `${shown.length} image${shown.length === 1 ? "" : "s"} in this batch across ${roles.join(", ")}. Click any tile to open the full viewer, or mark a favorite with Pick.`
            : "No images recorded in this batch yet.";

        const colsCount = seeds.length ? Math.min(4, seeds.length) : Math.min(3, Math.max(1, shown.length));
        const gridColsCls = "cols-" + colsCount;

        let htmlOut =
            '<div class="ah-exp-head">' +
            '  <div class="ah-exp-title-wrap">' +
            `    <h1 class="ah-serif ah-exp-title">${esc(prettyVarTitle(group.variable, gid))}</h1>` +
            `    <p class="ah-exp-sub">Group <b>${esc(gid)}</b> \u00b7 ${allImages.length} total image${allImages.length === 1 ? "" : "s"} \u00b7 ${batchKeys.length} run${batchKeys.length === 1 ? "" : "s"}</p>` +
            '  </div>' +
            '  <div class="ah-exp-actions">' +
            `    <button type="button" class="ah-pill-btn${expState.syncZoom ? " active" : ""}" id="ah-exp-synczoom">Sync zoom</button>` +
            '    <button type="button" class="ah-pill-btn" id="ah-exp-flicker">Flicker compare</button>' +
            '    <button type="button" class="ah-pill-btn primary" id="ah-exp-apply">Apply winner to recipe</button>' +
            '  </div>' +
            '</div>' +
            '<div class="ah-gs-card ah-exp-verdict">' +
            `  <span class="ah-exp-verdict-icon">${ICON.brain}</span>` +
            `  <div class="ah-exp-verdict-text"><b>Summary:</b> ${esc(summaryLine)}</div>` +
            `  <span class="ah-exp-verdict-meta">${winnerId ? "Picked: " + esc(winnerId) : "Open viewer for full inspect"}</span>` +
            '</div>';

        if (batchKeys.length > 1) {
            htmlOut += '<div class="ah-exp-batch-bar"><span style="font-size:12px;color:var(--dim)">Run batch:</span>';
            batchKeys.forEach((rk, idx) => {
                const label = rk === "legacy" ? "Earlier session" : (idx === 0 ? `Latest (${rk.slice(0, 8)})` : rk.slice(0, 8));
                htmlOut += `<button type="button" class="ah-exp-batch-chip${rk === curRun ? " active" : ""}" data-run="${esc(rk)}">${esc(label)}</button>`;
            });
            htmlOut += '</div>';
        }

        htmlOut += `<div class="ah-exp-grid ${gridColsCls}" id="ah-exp-grid">`;
        if (seeds.length) {
            htmlOut += '<span></span>' + seeds.slice(0, 4).map((sd) => `<span class="ah-exp-seed-head">seed ${esc(sd)}</span>`).join("");
            // Group into rows by role + diff label
            const rowMap = new Map();
            shown.forEach((im) => {
                const diff = describeAppliedDiff(im, im === baseline ? null : baseline);
                const rKey = `${im.role || "variant"}||${diff}`;
                if (!rowMap.has(rKey)) rowMap.set(rKey, { role: im.role || "variant", diff, cells: [] });
                rowMap.get(rKey).cells.push(im);
            });
            for (const row of rowMap.values()) {
                htmlOut +=
                    `<div class="ah-exp-row-label">` +
                    `  <span class="ah-exp-row-name">${esc(row.role.charAt(0).toUpperCase() + row.role.slice(1))}</span>` +
                    `  <span class="ah-exp-row-diff">${esc(row.diff)}</span>` +
                    `</div>`;
                const rowCells = seeds.slice(0, 4).map((sd) => row.cells.find((c) => String((c.applied && c.applied.seed) || "") === sd) || null);
                const renderCells = rowCells.some(Boolean) ? rowCells : row.cells.slice(0, 4);
                renderCells.forEach((im) => {
                    if (!im) {
                        htmlOut += '<div style="aspect-ratio:4/5;border-radius:14px;background:var(--field);opacity:.35"></div>';
                        return;
                    }
                    htmlOut += buildTileHtml(im, winnerId);
                });
            }
        } else {
            htmlOut += '<span></span>' + shown.slice(0, colsCount).map((_, idx) => `<span class="ah-exp-seed-head">sample ${idx + 1}</span>`).join("");
            const rowMap = new Map();
            shown.forEach((im) => {
                const role = im.role || "variant";
                if (!rowMap.has(role)) rowMap.set(role, []);
                rowMap.get(role).push(im);
            });
            for (const [role, list] of rowMap.entries()) {
                htmlOut +=
                    `<div class="ah-exp-row-label">` +
                    `  <span class="ah-exp-row-name">${esc(role.charAt(0).toUpperCase() + role.slice(1))}</span>` +
                    `  <span class="ah-exp-row-diff">${esc(describeAppliedDiff(list[0], list[0] === baseline ? null : baseline))}</span>` +
                    `</div>`;
                list.forEach((im) => { htmlOut += buildTileHtml(im, winnerId); });
            }
        }
        htmlOut += '</div>';
        detailEl.innerHTML = htmlOut;

        // Bind events
        detailEl.querySelectorAll("[data-run]").forEach((b) => b.addEventListener("click", () => {
            expState.selectedRun = b.dataset.run;
            renderExperimentDetail();
        }));
        const syncBtn = $("ah-exp-synczoom");
        if (syncBtn) syncBtn.addEventListener("click", () => {
            expState.syncZoom = !expState.syncZoom;
            syncBtn.classList.toggle("active", expState.syncZoom);
            if (!expState.syncZoom) {
                detailEl.querySelectorAll(".ah-exp-tile img").forEach((img) => { img.style.transform = ""; img.style.transformOrigin = ""; });
            }
            AH.toast(expState.syncZoom ? "Sync zoom ON — move cursor over any tile" : "Sync zoom OFF");
        });
        const flkBtn = $("ah-exp-flicker");
        if (flkBtn) flkBtn.addEventListener("click", () => {
            const winImg = winnerId ? shown.find((i) => i.image_id === winnerId) : null;
            const pair = winImg ? [baseline, winImg].filter(Boolean) : shown;
            openFlickerCompare(pair.length >= 2 ? pair : shown);
        });
        const appBtn = $("ah-exp-apply");
        if (appBtn) appBtn.addEventListener("click", () => applyWinnerToRecipe(group, shown));

        detailEl.querySelectorAll(".ah-exp-tile").forEach((btn) => {
            const img = btn.querySelector("img");
            if (img) {
                img.addEventListener("load", () => {
                    if (img.naturalWidth > img.naturalHeight * 1.15) btn.classList.add("land");
                });
                img.addEventListener("error", () => {
                    if (!img.dataset.fb) {
                        img.dataset.fb = "1";
                        img.src = fullUrlFor(btn.dataset.filename);
                    }
                });
            }
            btn.addEventListener("click", () => openImageInAppViewer(btn.dataset.filename));
            btn.addEventListener("mousemove", (e) => {
                if (!expState.syncZoom) return;
                const r = btn.getBoundingClientRect();
                const ox = Math.max(0, Math.min(100, ((e.clientX - r.left) / r.width) * 100)).toFixed(1) + "%";
                const oy = Math.max(0, Math.min(100, ((e.clientY - r.top) / r.height) * 100)).toFixed(1) + "%";
                detailEl.querySelectorAll(".ah-exp-tile img").forEach((im) => {
                    im.style.transformOrigin = `${ox} ${oy}`;
                    im.style.transform = "scale(2.1)";
                });
            });
            btn.addEventListener("mouseleave", () => {
                if (!expState.syncZoom) return;
                detailEl.querySelectorAll(".ah-exp-tile img").forEach((im) => { im.style.transform = ""; });
            });
        });

        detailEl.querySelectorAll(".ah-exp-tile-star").forEach((star) => {
            star.addEventListener("click", (e) => {
                e.stopPropagation();
                const id = star.dataset.id;
                if (expState.winners[gid] === id) delete expState.winners[gid];
                else expState.winners[gid] = id;
                saveWinners();
                renderExperimentsList();
                renderExperimentDetail();
            });
        });
    }

    function buildTileHtml(im, winnerId) {
        const id = String(im.image_id || "?");
        const fn = String(im.filename || "");
        const won = winnerId && winnerId === id;
        const src = thumbUrlFor(fn);
        return (
            '<div class="ah-exp-tile-wrap">' +
            `  <button type="button" class="ah-exp-tile${won ? " winner" : ""}" data-filename="${esc(fn)}" aria-label="Open experiment image ${esc(id)}">` +
            `    <img loading="lazy" src="${esc(src)}" alt="${esc(fn)}">` +
            `    <span class="ah-exp-tile-id">${esc(id)}</span>` +
            '  </button>' +
            `  <button type="button" class="ah-exp-tile-star${won ? " won" : ""}" data-id="${esc(id)}" aria-pressed="${won}" aria-label="Pick ${esc(id)} as winner">${won ? "\u2605 Winner" : "\u2606 Pick"}</button>` +
            '</div>'
        );
    }

    // --------------------------------------------------------- Spending Page
    async function loadSpending() {
        const tilesEl = $("ah-spend-tiles");
        const linksEl = $("ah-spend-links");
        const rowsEl = $("ah-spend-rows");
        const noteEl = $("ah-spend-note");
        if (!tilesEl || !rowsEl) return;

        try {
            const data = await fetchJson("/api/spending/summary");
            const t = data.tiles || {};
            const order = ["today", "week", "month"];
            tilesEl.innerHTML = order.map((k) => {
                const tile = t[k] || { label: k, total_usd: 0, split_text: "GPU $0.00 \u00b7 AI $0.00" };
                return (
                    '<section class="ah-g-card ah-spend-tile">' +
                    `  <span class="ah-spend-tile-label">${esc(tile.label)}</span>` +
                    `  <span class="ah-serif ah-spend-tile-total">${esc(tile.total_text || fmtUsd(tile.total_usd))}</span>` +
                    `  <span class="ah-spend-tile-split">${esc(tile.split_text || "")}</span>` +
                    '</section>'
                );
            }).join("");

            if (linksEl) {
                const links = Array.isArray(data.billing_links) ? data.billing_links : [];
                linksEl.innerHTML = '<span>Open billing:</span>' + links.map((l) =>
                    `<a class="ah-spend-link" href="${esc(l.url)}" target="_blank" rel="noopener noreferrer">${esc(l.name)}</a>`
                ).join("");
            }

            const sessions = Array.isArray(data.sessions) ? data.sessions : [];
            let gridHtml =
                '<span class="ah-spend-col-h">Session</span>' +
                '<span class="ah-spend-col-h ah-spend-num">GPU</span>' +
                '<span class="ah-spend-col-h ah-spend-num">AI</span>' +
                '<span class="ah-spend-col-h ah-spend-num">Total</span>';
            if (!sessions.length) {
                gridHtml += '<span style="grid-column:1/-1;color:var(--dim);padding:12px 0">No spending recorded yet \u2014 GPU and AI costs appear here automatically as you chat and run pods.</span>';
            } else {
                gridHtml += sessions.map((r) => {
                    const sub = [r.via, r.date].filter(Boolean).join(" \u00b7 ");
                    return (
                        `<span>${esc(r.name)}<span class="ah-spend-via">${esc(sub)}</span></span>` +
                        `<span class="ah-spend-num">${esc(fmtUsd(r.gpu_usd))}</span>` +
                        `<span class="ah-spend-num">${esc(fmtUsd(r.ai_usd))}</span>` +
                        `<span class="ah-spend-num tot">${esc(fmtUsd(r.total_usd))}</span>`
                    );
                }).join("");
            }
            rowsEl.innerHTML = gridHtml;
            if (noteEl) noteEl.textContent = data.note || "";
            plog(`Spending summary loaded (${sessions.length} session row(s)).`);
        } catch (err) {
            rowsEl.innerHTML = `<span style="grid-column:1/-1;color:var(--dim)">Could not load spending summary (${esc(err && err.message || err)}).</span>`;
            plog("Spending load failed: " + (err && err.message || err), "warn");
        }
    }

    // --------------------------------------------------------- Settings Page
    function hostSettingsCards(toSettings) {
        const apHost = $("ah-settings-appearance-host");
        const icHost = $("ah-settings-icon-host");
        const sysView = $("view-system");
        if (!sysView) return;

        const apCard = $("ah-appearance-card");
        const icCard = $("ah-icon-card");
        const winCard = $("ah-window-card");

        if (toSettings && apHost && icHost) {
            if (apCard && apCard.parentElement !== apHost) apHost.appendChild(apCard);
            if (icCard && icCard.parentElement !== icHost) icHost.appendChild(icCard);
            if (winCard && winCard.parentElement !== icHost) icHost.appendChild(winCard);
        } else {
            restoreAdvancedToSystem();
            if (apCard && apCard.parentElement !== sysView) sysView.insertBefore(apCard, sysView.firstChild);
            if (icCard && icCard.parentElement !== sysView) sysView.appendChild(icCard);
            if (winCard && winCard.parentElement !== sysView) sysView.appendChild(winCard);
        }
    }

    function restoreAdvancedToSystem() {
        const sysView = $("view-system");
        const advRow = sysView && sysView.querySelector(".system-gpu-row") || document.querySelector(".system-gpu-row");
        if (sysView && advRow && advRow.parentElement !== sysView) {
            const icCard = $("ah-icon-card");
            if (icCard && icCard.parentElement === sysView) sysView.insertBefore(advRow, icCard);
            else sysView.appendChild(advRow);
        }
        const det = $("ah-settings-advanced");
        if (det) det.open = false;
    }

    function wireSettingsControls() {
        const notifBtn = $("ah-notif-toggle");
        if (notifBtn) {
            let enabled = true;
            try { enabled = localStorage.getItem("ahNotifications") !== "false"; } catch (e) { enabled = true; }
            notifBtn.setAttribute("aria-pressed", enabled ? "true" : "false");
            notifBtn.addEventListener("click", () => {
                const next = notifBtn.getAttribute("aria-pressed") !== "true";
                notifBtn.setAttribute("aria-pressed", next ? "true" : "false");
                try { localStorage.setItem("ahNotifications", next ? "true" : "false"); } catch (e) { /* ignore */ }
                plog("Windows notifications " + (next ? "enabled" : "muted") + ".");
                AH.toast(next ? "Notifications on" : "Notifications muted");
            });
        }

        const browserBtn = $("ah-open-model-browser");
        if (browserBtn) {
            browserBtn.addEventListener("click", () => {
                if (window.aiConfigUI && typeof window.aiConfigUI.openBrowser === "function") {
                    window.aiConfigUI.openBrowser();
                } else {
                    const fallbackBtn = $("ai-open-browser-btn");
                    if (fallbackBtn) fallbackBtn.click();
                }
            });
        }

        const advDet = $("ah-settings-advanced");
        const advHost = $("ah-settings-advanced-host");
        if (advDet && advHost) {
            advDet.addEventListener("toggle", () => {
                if (!AH.isOn()) return;
                const advRow = document.querySelector(".system-gpu-row");
                if (advDet.open && advRow) {
                    advHost.appendChild(advRow);
                    plog("Expanded Advanced & system controls inside Settings.");
                } else if (!advDet.open) {
                    restoreAdvancedToSystem();
                }
            });
        }

        // Observe #view-system so async-mounted #ah-icon-card / #ah-window-card move into Settings once ready
        const sysView = $("view-system");
        if (sysView) {
            new MutationObserver(() => {
                if (AH.isOn()) hostSettingsCards(true);
            }).observe(sysView, { childList: true });
        }
    }

    async function refreshSettingsEngines() {
        const activeEl = $("ah-engines-active");
        const chipsEl = $("ah-engines-chips");
        if (!activeEl || !chipsEl) return;
        try {
            const [engRes, cfgRes] = await Promise.all([
                fetchJson("/api/ai/engines").catch(() => ({ engines: [] })),
                fetchJson("/api/ai/configs").catch(() => ({ configs: [] })),
            ]);
            const cfgs = Array.isArray(cfgRes.configs) ? cfgRes.configs : [];
            const activeCfg = cfgs.find((c) => c.id === cfgRes.active) || cfgs[0];
            if (activeCfg) {
                const t = activeCfg.thinking || {};
                activeEl.textContent = `Active configuration: ${activeCfg.name || activeCfg.id} (${t.model || t.engine || "default"})`;
            } else {
                activeEl.textContent = "Manage OpenRouter, Claude subscription, and Google plan models.";
            }
            const names = { openrouter: "OpenRouter", claude_cli: "Claude subscription", antigravity_cli: "Google plan" };
            const engines = Array.isArray(engRes.engines) ? engRes.engines : [];
            chipsEl.innerHTML = engines.map((e) => {
                const ok = !!(e.installed && e.signed_in);
                const label = names[e.engine] || e.engine;
                return `<span class="ah-engine-chip"><span class="ah-engine-dot${ok ? " ok" : ""}"></span>${esc(label)} \u00b7 ${ok ? "ready" : "not set up"}</span>`;
            }).join("");
        } catch (err) {
            activeEl.textContent = "Could not load AI engine status.";
        }
    }

    AH.notificationsEnabled = function () {
        try { return localStorage.getItem("ahNotifications") !== "false"; } catch (e) { return true; }
    };

    // --------------------------------------------------------- Navigation & Sync
    function callSwitchView(dataView) {
        if (typeof switchView === "function") {
            switchView(dataView);
        } else {
            document.querySelectorAll(".views .view").forEach((v) => v.classList.toggle("active", v.dataset.view === dataView));
        }
    }

    function syncTopBarActive(viewKey) {
        const navMap = {
            chat: "chat",
            create: "chat",
            gallery: "gallery",
            experiments: "experiments",
            spending: "spending",
            "ah-library": "library",
            library: "library",
            characters: "library",
            reports: "library",
            system: "library",
        };
        const target = navMap[viewKey] || viewKey;
        document.querySelectorAll("#ah-header [data-ah-view]").forEach((b) => {
            const dv = b.dataset.ahView;
            b.classList.toggle("on", dv === target || (dv === "chat" && target === "chat"));
        });
        const gear = $("ah-btn-settings");
        if (gear) gear.classList.toggle("on", viewKey === "settings");
    }

    AH.openPage = function (name) {
        const key = String(name || "").toLowerCase().trim();
        ensureViews();
        if (!AH.isOn()) {
            const classicMap = { create: "chat", gallery: "gallery", experiments: "gallery", spending: "system", library: "library", settings: "system" };
            callSwitchView(classicMap[key] || key);
            return;
        }
        if (key === "create" || key === "chat") {
            callSwitchView("chat");
        } else if (key === "gallery") {
            callSwitchView("gallery");
        } else if (key === "experiments") {
            callSwitchView("experiments");
            loadExperiments(false);
        } else if (key === "spending") {
            callSwitchView("spending");
            loadSpending();
        } else if (key === "library") {
            callSwitchView("ah-library");
        } else if (key === "settings") {
            hostSettingsCards(true);
            callSwitchView("settings");
            refreshSettingsEngines();
        } else if (SUB_VIEWS.includes(key)) {
            if (key === "system") restoreAdvancedToSystem();
            callSwitchView(key);
        } else {
            callSwitchView(key);
        }
        const active = document.querySelector(".views .view.active");
        syncTopBarActive(active ? active.dataset.view : key);
        plog("Opened page: " + key + ".");
    };

    // Keep ah_shell.js callers (Ctrl+,, gear button, Library pill) working seamlessly
    AH.openAppearance = function () {
        if (AH.isOn()) { AH.openPage("settings"); }
        else { callSwitchView("system"); }
    };
    const origGoView = AH.goView;
    AH.goView = function (v) {
        if (AH.isOn()) {
            if (v === "chat") return AH.openPage("create");
            if (v === "library") return AH.openPage("library");
            if (v === "system") return AH.openPage("settings");
            if (["gallery", "experiments", "spending", "settings"].includes(v)) return AH.openPage(v);
        }
        if (typeof origGoView === "function") return origGoView(v);
        return callSwitchView(v);
    };

    // Command bar shortcuts for Phase 5 pages
    AH.addSource(() => [
        { group: "Go to", label: "Experiments (compare A/B runs)", hint: "Ctrl 3", kw: "experiments compare ab winner", run: () => AH.openPage("experiments") },
        { group: "Go to", label: "Spending (read-only GPU & AI totals)", hint: "Ctrl 4", kw: "spending cost budget gpu ai billing", run: () => AH.openPage("spending") },
        { group: "Go to", label: "Library (recipes, models, characters, GPUs, reports)", hint: "Ctrl 5", kw: "library recipes models characters training gpus reports", run: () => AH.openPage("library") },
        { group: "Go to", label: "Settings (mood, background, app icon, AI engines)", hint: "Ctrl ,", kw: "settings mood appearance background icon notifications engines", run: () => AH.openPage("settings") },
        { group: "Library", label: "Recipes", hint: "Library", kw: "recipes import saved looks", run: () => LIB_CARDS[0].open() },
        { group: "Library", label: "Characters & Body Types", hint: "Library", kw: "characters people body types", run: () => LIB_CARDS[2].open() },
        { group: "Library", label: "Train a person (LoRA training)", hint: "Library", kw: "train lora person", run: () => LIB_CARDS[3].open() },
        { group: "Library", label: "GPUs & providers", hint: "Library", kw: "gpus providers reliability launch settings", run: () => LIB_CARDS[4].open() },
        { group: "Library", label: "Reports & logs", hint: "Library", kw: "reports bugs logs diagnostics", run: () => LIB_CARDS[5].open() },
    ]);

    function onLookChange(on) {
        if (on) {
            ensureViews();
            hostSettingsCards(true);
            const active = document.querySelector(".views .view.active");
            const cur = active ? active.dataset.view : "";
            if (cur === "system") AH.openPage("settings");
            else if (cur === "library") AH.openPage("library");
        } else {
            hostSettingsCards(false);
            const active = document.querySelector(".views .view.active");
            const cur = active ? active.dataset.view : "";
            if (AH_ONLY_VIEWS.includes(cur)) {
                const map = { experiments: "gallery", spending: "system", "ah-library": "library", settings: "system" };
                callSwitchView(map[cur] || "chat");
            }
        }
    }

    function init() {
        ensureViews();
        if (AH.isOn()) hostSettingsCards(true);

        const views = $("views");
        if (views) {
            new MutationObserver(() => {
                if (!AH.isOn()) return;
                const active = document.querySelector(".views .view.active");
                if (active) syncTopBarActive(active.dataset.view);
            }).observe(views, { subtree: true, attributes: true, attributeFilter: ["class"] });
        }

        // Ctrl+1..5 shortcuts matching Main.dc.html
        window.addEventListener("keydown", (e) => {
            if (!AH.isOn() || !(e.ctrlKey || e.metaKey) || e.altKey) return;
            const k = e.key;
            if (k === "1") { e.preventDefault(); AH.openPage("create"); }
            else if (k === "2") { e.preventDefault(); AH.openPage("gallery"); }
            else if (k === "3") { e.preventDefault(); AH.openPage("experiments"); }
            else if (k === "4") { e.preventDefault(); AH.openPage("spending"); }
            else if (k === "5") { e.preventDefault(); AH.openPage("library"); }
        });

        window.addEventListener("ah-look", (ev) => onLookChange(!!(ev && ev.detail && ev.detail.on)));
        plog("After Hours pages module initialized.");
    }

    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
    else init();
})();

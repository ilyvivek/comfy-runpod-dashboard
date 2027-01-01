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
    const plog = (m, l) => { try { if (typeof log === "function") log("[AH Pages] " + m, l || "info"); else console.log("[AH Pages] " + m); } catch (e) { /* ignore */ } };

    const ICON = {
        book: '<svg viewBox="0 0 24 24"><path d="M4 19.5A2.5 2.5 0 016.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 014 19.5v-15A2.5 2.5 0 016.5 2z"/></svg>',
        layers: '<svg viewBox="0 0 24 24"><polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/></svg>',
        people: '<svg viewBox="0 0 24 24"><path d="M17 21v-2a4 4 0 00-4-4H5a4 4 0 00-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 00-3-3.87"/><path d="M16 3.13a4 4 0 010 7.75"/></svg>',
        brain: '<svg viewBox="0 0 24 24"><path d="M12 4.5a2.5 2.5 0 00-4.96-.46 2.5 2.5 0 00-1.98 3 2.5 2.5 0 00-1.32 4.24 3 3 0 00.34 5.58 2.5 2.5 0 002.96 3.08A2.5 2.5 0 0012 19.5a2.5 2.5 0 004.96.44 2.5 2.5 0 002.96-3.08 3 3 0 00.34-5.58 2.5 2.5 0 00-1.32-4.24 2.5 2.5 0 00-1.98-3A2.5 2.5 0 0012 4.5"/><path d="M12 4.5v15"/></svg>',
        monitor: '<svg viewBox="0 0 24 24"><rect x="2" y="3" width="20" height="14" rx="2"/><line x1="8" y1="21" x2="16" y2="21"/><line x1="12" y1="17" x2="12" y2="21"/></svg>',
        flag: '<svg viewBox="0 0 24 24"><path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z"/><line x1="4" y1="22" x2="4" y2="15"/></svg>',
    };

    const SUB_VIEWS = ["library", "characters", "system"]; // sub-pages of Library (they get a Back bar); Reports is its own page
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

    function isVideoFile(name) { return /\.(mp4|webm)$/i.test(String(name || "")); }

    function thumbUrlFor(filename, date) {
        const item = (typeof galleryItems !== "undefined" && Array.isArray(galleryItems))
            ? galleryItems.find((g) => g.name === filename && (!date || (g.date || "") === date))
            : null;
        if (item && item.thumb) return item.thumb + "&size=480&v=" + (item.mtime || 0);
        if (item && item.url && !isVideoFile(filename)) return item.url + "?v=" + (item.mtime || 0);
        return "/api/outputs/thumb?date=" + encodeURIComponent(date || "") + "&name=" + encodeURIComponent(filename) + "&size=480";
    }

    function fullUrlFor(filename, date) {
        const item = (typeof galleryItems !== "undefined" && Array.isArray(galleryItems))
            ? galleryItems.find((g) => g.name === filename && (!date || (g.date || "") === date))
            : null;
        if (item && item.url) return item.url + "?v=" + (item.mtime || 0);
        return "/outputs/" + encodeURIComponent(date || "") + "/" + encodeURIComponent(filename);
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
                '    <div class="ah-engines-head ah-engines-sub">' +
                '      <div>' +
                '        <div class="ah-settings-row-title">Subagents</div>' +
                '        <div class="ah-settings-row-sub">Helper models that take over part of the work, such as writing the final plan and prompts.</div>' +
                '      </div>' +
                '      <button type="button" class="ah-pill-btn" id="ah-open-subagents">Subagent settings\u2026</button>' +
                '    </div>' +
                '  </div>' +
                '  <div id="ah-settings-nb-host"></div>' +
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
                '<button type="button" class="ah-back-pill" aria-label="Back to Library">\u2190 Back to Library</button>';
            bar.querySelector(".ah-back-pill").addEventListener("click", () => AH.openPage("library"));
            view.insertBefore(bar, view.firstChild);
        });
        ensureReportsHead();
    }

    // REPORTS is a first-class page: every old element id and handler in #view-reports is untouched,
    // this only adds a title row (with the logs button) and the glass styling (ah_pages.css).
    function ensureReportsHead() {
        const view = $("view-reports");
        if (!view || view.querySelector(".ah-reports-head")) return;
        const head = document.createElement("div");
        head.className = "ah-reports-head";
        head.innerHTML =
            '<h1 class="ah-serif ah-reports-title">Reports</h1>' +
            '<span class="ah-reports-sub">File a problem or idea with screenshots. The AI coding agent reads them in a later chat.</span>' +
            '<button type="button" class="ah-pill-btn" id="ah-reports-open-logs" data-tip="Open the app and pod logs">Open App &amp; Pod Logs</button>';
        head.querySelector("#ah-reports-open-logs").addEventListener("click", () => {
            if (typeof openDiagnostics === "function") openDiagnostics("app");
            else if ($("btn-open-logs")) $("btn-open-logs").click();
        });
        view.insertBefore(head, view.firstChild);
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
            title: "Add-ons & pod image",
            text: "The ComfyUI add-on packs pods install, and the pre-built pod image.",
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
                AH.openPage("reports");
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

    // "3 images", "1 video", or "4 results" when the list holds both.
    function countResults(names, n) {
        const vids = names.filter((x) => isVideoFile(String(x || ""))).length;
        const word = !vids ? "image" : vids === names.length ? "video" : "result";
        return `${n} ${word}${n === 1 ? "" : "s"}`;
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
            renderExperimentDetail(forceToast);   // forceToast = the user pressed Refresh
            if (forceToast) AH.toast("Experiments refreshed");
            // Saved notes and thumbnails come from the outputs list; load it once if no other page has yet.
            if (typeof galleryItems !== "undefined" && !galleryItems.length && typeof refreshGallery === "function") {
                refreshGallery().then(() => renderExperimentDetail()).catch(() => {});
            }
            plog(`Loaded ${expState.groups.length} experiment group(s).`);
        } catch (err) {
            detailEl.dataset.xkey = "";
            detailEl.innerHTML = `<div class="ah-exp-empty"><h2 class="ah-serif">Could not load experiments</h2><p>${esc(err && err.message || err)}</p></div>`;
            plog("Could not load experiments: " + (err && err.message || err), "warn");
        }
    }

    function renderExperimentsList() {
        const listEl = $("ah-exp-list");
        if (!listEl) return;
        const listTop = listEl.scrollTop;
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
                `<span class="ah-exp-item-meta">${countResults(imgs.map((i) => i && i.filename), imgs.length)} \u00b7 ${runs.size} run${runs.size === 1 ? "" : "s"}${winnerId ? " \u00b7 " + esc(winnerId) + " picked" : ""}</span>`;
            btn.addEventListener("click", () => {
                expState.selectedId = gid;
                expState.selectedRun = "";
                renderExperimentsList();
                renderExperimentDetail();
            });
            listEl.appendChild(btn);
        });
        listEl.scrollTop = listTop;
    }

    // Match gallery images by DATE + NAME (the same file name can exist on two days).
    function galleryItemFor(filename, date) {
        if (typeof galleryItems === "undefined" || !Array.isArray(galleryItems)) return null;
        return galleryItems.find((g) => g.name === filename && (!date || (g.date || "") === date)) || null;
    }

    function openImageInAppViewer(filename, date) {
        const find = () => (typeof galleryItems !== "undefined" && Array.isArray(galleryItems))
            ? galleryItems.findIndex((g) => g.name === filename && (!date || (g.date || "") === date)) : -1;
        const idx = find();
        if (idx >= 0 && typeof openViewer === "function") { openViewer(idx); return; }
        if (typeof refreshGallery === "function") {
            refreshGallery().then(() => {
                const i2 = find();
                if (i2 >= 0 && typeof openViewer === "function") openViewer(i2);
            }).catch(() => {});
        }
    }

    // The viewer opened from this page: previous / next stays within the shown experiment run and it offers the
    // same rating panel as from Create. It reads and saves through the same stores as the cards here.
    function openCellInViewer(cell, gid) {
        const cells = [];
        if (expStore.grid) expStore.grid.rows.forEach((row) => row.cells.forEach((c) => { if (c && c.filename) cells.push({ c, row }); }));
        const at = cells.findIndex((x) => x.c.image_id === cell.image_id);
        if (at >= 0 && window.AHG && typeof window.AHG.openViewerWithList === "function") {
            const byName = new Map(cells.map((x) => [x.c.filename, x.c]));
            const opts = {
                experiment: cells.map((x) => {
                    const role = String(x.c.role || "");
                    const intent = String(x.c.intent || "").trim();
                    const rowName = String(x.row.label || "");
                    return {
                        name: x.c.filename, date: x.c.date, eid: x.c.image_id,
                        label: [rowName, x.c.seed ? `seed ${x.c.seed}` : ""].filter(Boolean).join(" \u00b7 "),
                        role: role.charAt(0).toUpperCase() + role.slice(1), intent,
                        variable: String(expStore.grid.variable || ""), value: "",   // the row name is only a shortened intent
                        settings: [["Seed", x.c.seed]], fill: () => savedFacts(x.c),
                    };
                }),
                feedback: viewerFeedback(byName, gid),
            };
            if (window.AHG.openViewerWithList(cells.map((x) => ({ name: x.c.filename, date: x.c.date })), at, opts)) {
                plog(`Opened ${cell.image_id} in the viewer with this experiment run's ${cells.length} result(s).`);
                return;
            }
        }
        plog(`Could not open ${cell.image_id} with the experiment's own list; using the gallery viewer.`, "warn");
        openImageInAppViewer(cell.filename, cell.date);
    }

    // Models and settings of one saved result, as rows for the viewer's experiment panel.
    async function savedFacts(c) {
        const row = await fetchJson(`/api/outputs/details?name=${encodeURIComponent(c.filename)}&date=${encodeURIComponent(c.date || "")}`);
        const d = (row && row.details) || {};
        const s = d.settings || {}, f = d.file || {};
        const nice = (n) => String(n || "").replace(/\.(safetensors|ckpt|pt|pth|gguf|bin)$/i, "");
        return {
            models: (d.models || []).map((m) => [m.role || "Model", nice(m.name)])
                .concat((d.loras || []).map((l) => ["LoRA", nice(l.name) + (l.strength != null ? ` \u00b7 strength ${l.strength}` : "")])),
            settings: [["Resolution", f.width && f.height ? `${f.width} \u00d7 ${f.height}` : ""], ["Steps", s.steps], ["CFG", s.cfg],
                ["Sampler", s.sampler], ["Scheduler", s.scheduler], ["Seed", s.seed != null ? s.seed : c.seed]],
        };
    }

    function viewerFeedback(byName, gid) {
        const cellFor = (name) => byName.get(name) || { filename: name, date: "" };
        return {
            getScore: (name, date) => readRating({ filename: name, date }),
            getNote: (name) => readNote(cellFor(name)),
            setScore(name, date, n) {
                const cr = createFeedback();
                if (cr) cr.setScore(name, date, n); else writeRating({ filename: name, date }, n);
                updateExpBar(gid);
            },
            setNote(name, text) {
                const c = cellFor(name);
                const cr = createFeedback();
                if (cr) cr.setNote(name, text);
                document.querySelectorAll("#ah-exp-grid .ah-xc[data-id]").forEach((card) => {
                    const hit = cellById(card.dataset.id);
                    if (hit && hit.cell.filename === name) syncNoteBox(card.querySelector(".ah-xc-note"), text);
                });
                updateExpBar(gid);
            },
        };
    }

    async function applyWinnerToRecipe(group, shown) {
        const gid = String(group.group_id || "");
        const winnerId = expState.winners[gid];
        const chosen = (winnerId && shown.find((i) => i.image_id === winnerId)) || shown[0];
        if (!chosen || !chosen.filename) {
            AH.toast("Pick an image first", "error");
            return;
        }
        if (typeof viewerSaveAsRecipe === "function") {
            let it = galleryItemFor(chosen.filename, chosen.date);
            if (!it && typeof refreshGallery === "function") {
                await refreshGallery();
                it = galleryItemFor(chosen.filename, chosen.date);
            }
            if (it && typeof openViewer === "function") {
                openViewer(galleryItems.indexOf(it));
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

    // ---- per-image stars, notes and the experiment's general comment (saved)
    const expStore = {
        comments: (() => { try { return JSON.parse(localStorage.getItem("ahExpComments") || "{}") || {}; } catch (e) { return {}; } })(),
        pinned: [],
        grid: null,
    };
    function saveComments() { try { localStorage.setItem("ahExpComments", JSON.stringify(expStore.comments)); } catch (e) { /* ignore */ } }
    // One shared 10-star score (kept by ah_gallery.js).
    function readRating(c) {
        return AH.getImageRating ? AH.getImageRating({ name: c.filename, date: c.date }) : 0;
    }
    function writeRating(c, n) {
        if (AH.setImageRating) AH.setImageRating({ name: c.filename, date: c.date }, n);
    }
    window.addEventListener("ah-ratings-changed", () => {
        const g = expStore.grid;
        if (!g || !AH.paintRatingStars) return;
        document.querySelectorAll("#ah-exp-grid .ah-xc[data-id]").forEach((card) => {
            const hit = cellById(card.dataset.id);
            if (hit) AH.paintRatingStars(card.querySelector(".ah-stars10"), readRating(hit.cell));
        });
    });
    // One saved note per image, shared with the Create page's experiment cards and viewer
    // (AHCreate.experimentFeedback). An empty saved note means "cleared".
    function createFeedback() { return (window.AHCreate && window.AHCreate.experimentFeedback) || null; }
    function readNote(c) {
        const cr = createFeedback();
        if (cr && cr.hasNote(c.filename)) return cr.getNote(c.filename);
        const g = galleryItemFor(c.filename, c.date);
        return (g && g.feedback && g.feedback.note) ? String(g.feedback.note) : "";
    }
    // A note box takes a newly stored note unless the user is typing in it.
    function syncNoteBox(ta, stored) {
        if (!ta || ta === document.activeElement) return;
        if (ta._stored === undefined) ta._stored = ta.defaultValue;
        if (ta._stored === stored) return;
        ta.value = stored;
        ta._stored = stored;
    }
    function saveNote(c, note) {
        const cr = createFeedback();
        if (cr) return cr.saveNote(c.filename, note);
        AH.toast("Could not save the note: the Create page is not ready", "error");
        return Promise.resolve();
    }

    function cellById(id) {
        const g = expStore.grid;
        if (!g) return null;
        for (const r of g.rows) for (const c of r.cells) if (c && c.image_id === id) return { cell: c, row: r };
        return null;
    }

    function cellHtml(c, row, seed, winnerId) {
        if (!c) return `<div class="ah-xc ah-xc-empty" aria-hidden="true"><span>No result for this combination</span></div>`;
        const r = readRating(c);
        const pinned = expStore.pinned.includes(c.image_id);
        const won = winnerId && winnerId === c.image_id;
        const stars = AH.ratingStarsHtml ? AH.ratingStarsHtml(r) : "";
        return (
            `<div class="ah-xc${pinned ? " pinned" : ""}${won ? " winner" : ""}" data-id="${esc(c.image_id)}">` +
            `<div class="ah-xc-media">` +
            `<button type="button" class="ah-xc-open" aria-label="Open ${esc(c.image_id)} in the viewer" data-tip="Open in the viewer">` +
            `<img loading="lazy" src="${esc(thumbUrlFor(c.filename, c.date))}" alt="${esc(c.filename)}"></button>` +
            `<span class="ah-xc-id" data-tip="${esc(c.intent || "")}">${esc(c.image_id)}</span>` +
            `<button type="button" class="ah-xc-pin${pinned ? " on" : ""}" data-pin="1" aria-pressed="${pinned}" data-tip="Pin two, then press Compare">${pinned ? "Pinned" : "Pin"}</button>` +
            `</div>` +
            `<div class="ah-xc-stars" role="group" aria-label="Rating">${stars}<button type="button" class="ah-xc-win${won ? " on" : ""}" data-win="1" aria-pressed="${!!won}" data-tip="Mark as the winner of this experiment">${won ? "\u2605 Winner" : "Winner"}</button></div>` +
            `<textarea class="ah-xc-note" rows="2" maxlength="1200" placeholder="Note on ${esc(c.image_id)}\u2026" aria-label="Note for ${esc(c.image_id)}">${esc(readNote(c))}</textarea>` +
            `</div>`
        );
    }

    async function loadGrid(gid, run) {
        const cr = createFeedback();
        const [res] = await Promise.all([
            fetchJson(`/api/ah/experiment-grid?group_id=${encodeURIComponent(gid)}&run=${encodeURIComponent(run || "")}`),
            cr ? cr.loadNotes() : null,
        ]);
        return res.grid;
    }

    let _gridSeq = 0;
    // Pressing Refresh with unchanged data keeps the cards, so only the broken thumbnails are asked for again.
    function retryBrokenThumbs(detailEl) {
        detailEl.querySelectorAll(".ah-xc[data-id]").forEach((card) => {
            const hit = cellById(card.dataset.id);
            const open = card.querySelector(".ah-xc-open");
            if (!hit || !open) return;
            const still = open.querySelector("img");
            const vid = open.querySelector("video");   // the last-resort stand-in for a missing still
            if (still ? (!still.complete || still.naturalWidth) : !vid) return;
            const url = thumbUrlFor(hit.cell.filename, hit.cell.date);
            const img = still || new Image();
            img.addEventListener("load", () => {
                const media = open.closest(".ah-xc-media");
                if (media && img.naturalWidth) media.style.setProperty("--ar", `${img.naturalWidth} / ${img.naturalHeight}`);
                if (!still && vid.isConnected) vid.replaceWith(img);   // swapped only once the still really loads
            }, { once: true });
            if (still) still.dataset.fb = "";
            else img.alt = hit.cell.filename;
            img.src = url + (url.indexOf("?") < 0 ? "?" : "&") + "r=" + Date.now();
        });
    }

    async function renderExperimentDetail(userRefresh) {
        const detailEl = $("ah-exp-detail");
        if (!detailEl) return;
        const group = expState.groups.find((g) => String(g.group_id || "") === expState.selectedId);
        if (!group) {
            ++_gridSeq;
            detailEl.dataset.xkey = "";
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
        const seq = ++_gridSeq;
        let grid;
        try {
            grid = await loadGrid(gid, expState.selectedRun);
        } catch (err) {
            if (seq !== _gridSeq) return;
            detailEl.dataset.xkey = "";
            detailEl.innerHTML = `<div class="ah-exp-empty"><h2 class="ah-serif">Could not load this experiment</h2><p>${esc(err && err.message || err)}</p></div>`;
            plog("Could not load the experiment grid: " + (err && err.message || err), "warn");
            return;
        }
        if (seq !== _gridSeq) return; // a newer selection won
        expStore.grid = grid;
        expState.selectedRun = grid.run;
        expStore.pinned = expStore.pinned.filter((id) => cellById(id));

        const winnerId = expState.winners[gid] || "";
        const allCells = [];
        grid.rows.forEach((r) => r.cells.forEach((c) => { if (c) allCells.push(c); }));
        const runs = grid.runs || [];
        const nSeeds = grid.seeds.length;
        // Same cards as on screen: update only what changes, so scroll, typed notes and cards stay put.
        const key = JSON.stringify([gid, grid.run, group.variable, (group.images || []).length, runs.map((r) => [r.run_id, r.count]), grid.seeds, grid.total,
            grid.rows.map((r) => [r.label, r.role, r.cells.map((c) => (c ? [c.image_id, c.filename, c.date, c.intent, c.seed] : null))])]);
        if (detailEl.dataset.xkey === key && $("ah-exp-grid")) {
            patchExperimentDetail(detailEl, gid, winnerId);
            if (userRefresh) retryBrokenThumbs(detailEl);
            return;
        }
        const keepTop = detailEl.dataset.xgid === gid ? detailEl.scrollTop : 0;
        const act = document.activeElement;
        const typing = act && detailEl.dataset.xgid === gid && detailEl.contains(act) && act.matches("textarea")
            ? { id: act.id, card: act.closest(".ah-xc") ? act.closest(".ah-xc").dataset.id : "", value: act.value, a: act.selectionStart, b: act.selectionEnd } : null;
        const summary = `${countResults(allCells.map((c) => c.filename), grid.total)} in this run: ${grid.rows.length} tested value${grid.rows.length === 1 ? "" : "s"} \u00d7 ${nSeeds} seed${nSeeds === 1 ? "" : "s"}.`;

        let h =
            '<div class="ah-exp-head">' +
            '  <div class="ah-exp-title-wrap">' +
            `    <h1 class="ah-serif ah-exp-title">${esc(prettyVarTitle(group.variable, gid))}</h1>` +
            `    <p class="ah-exp-sub">Group <b>${esc(gid)}</b> \u00b7 ${countResults((group.images || []).map((i) => i && i.filename), (group.images || []).length)} \u00b7 ${runs.length} run${runs.length === 1 ? "" : "s"}</p>` +
            '  </div>' +
            '  <div class="ah-exp-actions">' +
            '    <button type="button" class="ah-pill-btn primary" id="ah-exp-apply" data-tip="Open the winner (or the first image) as a recipe to save">Apply winner to recipe</button>' +
            '  </div>' +
            '</div>' +
            '<div class="ah-gs-card ah-exp-verdict">' +
            `  <span class="ah-exp-verdict-icon">${ICON.brain}</span>` +
            `  <div class="ah-exp-verdict-text">${esc(summary)} Rows are the value being tested, columns are seeds.</div>` +
            `  <span class="ah-exp-verdict-meta">${winnerId ? "Winner: " + esc(winnerId) : "No winner picked yet"}</span>` +
            '</div>';
        if (runs.length > 1) {
            h += '<div class="ah-exp-batch-bar"><span style="font-size:12px;color:var(--dim)">Run batch:</span>';
            runs.forEach((r, idx) => {
                const label = r.run_id === "legacy" ? "Earlier session" : (idx === 0 ? `Latest (${r.run_id.slice(0, 8)})` : r.run_id.slice(0, 8));
                h += `<button type="button" class="ah-exp-batch-chip${r.run_id === grid.run ? " active" : ""}" data-run="${esc(r.run_id)}">${esc(label)} \u00b7 ${r.count}</button>`;
            });
            h += '</div>';
        }
        h += `<div class="ah-xgrid" id="ah-exp-grid" style="--cols:${Math.max(1, nSeeds)}">`;
        if (nSeeds > 0 && !(nSeeds === 1 && grid.seeds[0] === "")) {
            h += `<div class="ah-xrow ah-xhead"><div class="ah-xlabel"></div><div class="ah-xcells">${grid.seeds.map((sd) => `<span class="ah-xseed">${sd ? "seed " + esc(sd) : "seed unknown"}</span>`).join("")}</div></div>`;
        }
        grid.rows.forEach((row) => {
            h += `<div class="ah-xrow"><div class="ah-xlabel"><span class="ah-xlabel-name" data-tip="${esc(row.label)}">${esc(row.label)}</span><span class="ah-xlabel-role ${esc(row.role)}">${esc(row.role)}</span></div><div class="ah-xcells">`;
            row.cells.forEach((c, i) => { h += cellHtml(c, row, grid.seeds[i], winnerId); });
            h += `</div></div>`;
        });
        h += '</div>';

        const comment = expStore.comments[gid] || "";
        h +=
            '<div class="ah-xbar" id="ah-xbar">' +
            '  <div class="ah-xbar-top"><span class="ah-xbar-sum" id="ah-xbar-sum"></span>' +
            '  <span class="ah-xbar-btns">' +
            '    <button type="button" class="ah-pill-btn" id="ah-exp-compare" data-tip="Compare the two pinned results side by side, with a swipe divider, or flicker">Compare A and B (pin 2)</button>' +
            '    <button type="button" class="ah-pill-btn primary" id="ah-exp-send" data-tip="Send your stars, notes and comments to the agent in Create">Send to the agent</button>' +
            '  </span></div>' +
            `  <textarea class="ah-xbar-text" id="ah-exp-general" rows="2" placeholder="General comments on this experiment\u2026 (saved)" aria-label="General comments">${esc(comment)}</textarea>` +
            '</div>';
        detailEl.innerHTML = h;
        detailEl.dataset.xkey = key;
        detailEl.dataset.xgid = gid;

        updateExpBar(gid);
        bindExperimentDetail(detailEl, group, grid, gid);
        detailEl.scrollTop = keepTop;
        if (typing) {
            const card = Array.from(detailEl.querySelectorAll(".ah-xc[data-id]")).find((el) => el.dataset.id === typing.card);
            const again = typing.card ? card && card.querySelector(".ah-xc-note") : (typing.id ? $(typing.id) : null);
            if (again) { again.value = typing.value; again.focus({ preventScroll: true }); again.setSelectionRange(typing.a, typing.b); }
        }
        plog(`Showing '${gid}' run ${grid.run}: ${grid.rows.length} row(s) x ${nSeeds} seed(s), ${allCells.length} image(s), ${grid.missing_cells} empty cell(s).`);
    }

    function patchExperimentDetail(detailEl, gid, winnerId) {
        const meta = detailEl.querySelector(".ah-exp-verdict-meta");
        const metaText = winnerId ? "Winner: " + winnerId : "No winner picked yet";
        if (meta && meta.textContent !== metaText) meta.textContent = metaText;
        detailEl.querySelectorAll(".ah-xc[data-id]").forEach((card) => {
            const hit = cellById(card.dataset.id);
            if (!hit) return;
            const won = !!winnerId && winnerId === card.dataset.id;
            const pinned = expStore.pinned.includes(card.dataset.id);
            card.classList.toggle("winner", won);
            card.classList.toggle("pinned", pinned);
            const wb = card.querySelector("[data-win]");
            if (wb) { wb.classList.toggle("on", won); wb.textContent = won ? "\u2605 Winner" : "Winner"; wb.setAttribute("aria-pressed", won ? "true" : "false"); }
            const pb = card.querySelector("[data-pin]");
            if (pb) { pb.classList.toggle("on", pinned); pb.textContent = pinned ? "Pinned" : "Pin"; pb.setAttribute("aria-pressed", pinned ? "true" : "false"); }
            if (AH.paintRatingStars) AH.paintRatingStars(card.querySelector(".ah-stars10"), readRating(hit.cell));
            syncNoteBox(card.querySelector(".ah-xc-note"), readNote(hit.cell));
        });
        updateExpBar(gid);
    }

    function updateExpBar(gid) {
        const g = expStore.grid;
        const sum = $("ah-xbar-sum");
        const cmp = $("ah-exp-compare");
        if (!g) return;
        let rated = 0, total = 0;
        g.rows.forEach((r) => r.cells.forEach((c) => {
            if (!c) return;
            total += 1;
            if (readRating(c) > 0 || readNote(c).trim()) rated += 1;
        }));
        if (sum) sum.textContent = `${rated} of ${total} rated or noted \u00b7 ${expStore.pinned.length} of 2 pinned`;
        if (cmp) {
            cmp.disabled = expStore.pinned.length !== 2;
            cmp.textContent = expStore.pinned.length === 2 ? `Compare ${expStore.pinned[0]} and ${expStore.pinned[1]}` : "Compare A and B (pin 2)";
        }
    }

    function bindExperimentDetail(detailEl, group, grid, gid) {
        detailEl.querySelectorAll("[data-run]").forEach((b) => b.addEventListener("click", () => {
            expState.selectedRun = b.dataset.run;
            expStore.pinned = [];
            renderExperimentDetail();
        }));
        const appBtn = $("ah-exp-apply");
        const shown = [];
        grid.rows.forEach((r) => r.cells.forEach((c) => { if (c) shown.push(c); }));
        if (appBtn) appBtn.addEventListener("click", () => applyWinnerToRecipe(group, shown));

        const gridEl = $("ah-exp-grid");
        if (gridEl) {
            gridEl.addEventListener("click", (e) => {
                const card = e.target.closest(".ah-xc[data-id]");
                if (!card) return;
                const hit = cellById(card.dataset.id);
                if (!hit) return;
                const c = hit.cell;
                const star = e.target.closest("[data-star]");
                if (star) {
                    const n = Number(star.dataset.star);
                    const next = readRating(c) === n ? 0 : n;
                    writeRating(c, next);
                    plog(`Rated ${c.image_id} (${c.date}|${c.filename}): ${next}/10.`);
                    updateExpBar(gid);
                    return;
                }
                if (e.target.closest("[data-win]")) {
                    if (expState.winners[gid] === c.image_id) delete expState.winners[gid]; else expState.winners[gid] = c.image_id;
                    saveWinners();
                    renderExperimentsList();
                    renderExperimentDetail();
                    return;
                }
                if (e.target.closest("[data-pin]")) {
                    const at = expStore.pinned.indexOf(c.image_id);
                    if (at >= 0) expStore.pinned.splice(at, 1);
                    else { expStore.pinned.push(c.image_id); if (expStore.pinned.length > 2) expStore.pinned.shift(); }
                    gridEl.querySelectorAll(".ah-xc[data-id]").forEach((el) => {
                        const on = expStore.pinned.includes(el.dataset.id);
                        el.classList.toggle("pinned", on);
                        const pb = el.querySelector("[data-pin]");
                        if (pb) { pb.classList.toggle("on", on); pb.textContent = on ? "Pinned" : "Pin"; pb.setAttribute("aria-pressed", on ? "true" : "false"); }
                    });
                    updateExpBar(gid);
                    return;
                }
                if (e.target.closest(".ah-xc-open")) openCellInViewer(c, gid);
            });
            gridEl.addEventListener("focusout", (e) => {
                const ta = e.target.closest && e.target.closest(".ah-xc-note");
                if (!ta) return;
                const card = ta.closest(".ah-xc[data-id]");
                const hit = card && cellById(card.dataset.id);
                if (!hit) return;
                const note = ta.value.trim();
                ta._stored = note;
                if (note !== readNote(hit.cell).trim()) saveNote(hit.cell, note).then(() => updateExpBar(gid));
            });
            gridEl.querySelectorAll(".ah-xc-open img").forEach((img) => {
                const apply = () => {
                    if (img.naturalWidth && img.naturalHeight) img.closest(".ah-xc-media").style.setProperty("--ar", `${img.naturalWidth} / ${img.naturalHeight}`);
                };
                if (img.complete) apply(); else img.addEventListener("load", apply, { once: true });
                img.addEventListener("error", () => {
                    if (!img.dataset.fb) {
                        const card = img.closest(".ah-xc[data-id]");
                        const hit = card && cellById(card.dataset.id);
                        if (!hit) return;
                        img.dataset.fb = "1";
                        const full = fullUrlFor(hit.cell.filename, hit.cell.date);
                        if (!isVideoFile(hit.cell.filename)) { img.src = full; return; }
                        // No still frame available: show the video's first frame instead of a broken <img>.
                        const vid = document.createElement("video");
                        vid.muted = true; vid.playsInline = true; vid.preload = "metadata";
                        vid.style.cssText = "width:100%;height:100%;object-fit:cover;display:block";
                        vid.addEventListener("loadedmetadata", () => {
                            const media = vid.closest(".ah-xc-media");
                            if (media && vid.videoWidth) media.style.setProperty("--ar", `${vid.videoWidth} / ${vid.videoHeight}`);
                        });
                        img.replaceWith(vid);
                        if (AH.lazyStill) AH.lazyStill(vid, full + "#t=0.1"); else vid.src = full + "#t=0.1";
                    }
                });
            });
        }
        const gen = $("ah-exp-general");
        if (gen) gen.addEventListener("input", () => { expStore.comments[gid] = gen.value; saveComments(); });
        const cmp = $("ah-exp-compare");
        if (cmp) cmp.addEventListener("click", () => {
            if (expStore.pinned.length !== 2) return;
            const sides = expStore.pinned.map((id) => {
                const hit = cellById(id);
                const c = hit.cell;
                const vid = isVideoFile(c.filename);
                return {
                    src: fullUrlFor(c.filename, c.date), label: `${c.image_id} \u00b7 ${hit.row.label}`, sub: c.seed ? `seed ${c.seed}` : "",
                    name: c.filename, date: c.date, isVideo: vid, poster: vid ? thumbUrlFor(c.filename, c.date) : "",
                    note: readNote(c), id: c.image_id,
                };
            });
            const onNote = (side, text) => {
                const hit = cellById(side.id);
                if (!hit) return;
                const card = Array.from(document.querySelectorAll("#ah-exp-grid .ah-xc[data-id]")).find((el) => el.dataset.id === side.id);
                const ta = card && card.querySelector(".ah-xc-note");
                if (ta) ta.value = text;
                saveNote(hit.cell, text).then(() => updateExpBar(gid));
            };
            if (AH.openCompare) AH.openCompare(sides, { onNote });
            else AH.toast("Compare is not available yet.", "error");
        });
        const send = $("ah-exp-send");
        if (send) send.addEventListener("click", () => sendExperimentToAgent(group, grid, gid));
    }

    function sendExperimentToAgent(group, grid, gid) {
        const lines = [`Experiment round feedback for "${prettyVarTitle(group.variable, gid)}" (group ${gid}, run ${grid.run}):`];
        grid.rows.forEach((row) => row.cells.forEach((c) => {
            if (!c) return;
            const r = readRating(c);
            const n = readNote(c).trim();
            if (r > 0 || n) lines.push(`- ${c.image_id} (${row.label}, seed ${c.seed || "?"}): ${r > 0 ? `${r}/10 stars` : "unrated"}${n ? ` \u2014 "${n}"` : ""}`);
        }));
        const gen = (expStore.comments[gid] || "").trim();
        if (gen) lines.push(`General comments: ${gen}`);
        const win = expState.winners[gid];
        if (win) lines.push(`Winner picked: ${win}`);
        if (lines.length === 1) {
            AH.toast("Rate or add a note on at least one image first.", "error");
            return;
        }
        AH.openPage("create");
        const inp = $("assistant-input");
        const sendBtn = $("assistant-send");
        if (!inp || !sendBtn) { AH.toast("The chat is not ready yet.", "error"); return; }
        inp.value = lines.join("\n");
        inp.dispatchEvent(new Event("input", { bubbles: true }));
        sendBtn.click();
        expStore.comments[gid] = "";
        saveComments();
        const g = $("ah-exp-general");
        if (g) g.value = "";
        plog(`Sent the ratings and notes of '${gid}' to the agent (${lines.length - 1} line(s)).`);
    }

    // Open one experiment (and the run holding a given image) from elsewhere, e.g. the viewer's More menu.
    AH.openExperiment = function (groupId, filename) {
        AH.openPage("experiments");
        if (!groupId) return;
        expState.selectedId = String(groupId);
        expState.selectedRun = "";
        expStore.pinned = [];
        const g = expState.groups.find((x) => String(x.group_id || "") === String(groupId));
        const im = g && (g.images || []).find((i) => i.filename === filename);
        if (im && im.run_id) expState.selectedRun = String(im.run_id);
        renderExperimentsList();
        renderExperimentDetail();
    };

    // --------------------------------------------------------- Spending Page
    async function loadSpending() {
        const tilesEl = $("ah-spend-tiles");
        const linksEl = $("ah-spend-links");
        const rowsEl = $("ah-spend-rows");
        const noteEl = $("ah-spend-note");
        if (!tilesEl || !rowsEl) return;

        // Figures already on screen stay there while they refresh.
        if (!rowsEl.dataset.loaded) rowsEl.innerHTML = '<span class="ah-spend-state" role="status">Loading spending\u2026</span>';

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
            rowsEl.dataset.loaded = "1";
            if (noteEl) noteEl.textContent = data.note || "";
            plog(`Spending summary loaded (${sessions.length} session row(s)).`);
        } catch (err) {
            delete rowsEl.dataset.loaded;
            tilesEl.innerHTML = "";
            if (noteEl) noteEl.textContent = "";
            rowsEl.innerHTML = `<span class="ah-spend-state" role="alert">Could not load your spending (${esc(err && err.message || err)}). <button type="button" class="ah-pill-btn" id="ah-spend-retry">Try again</button></span>`;
            const retry = $("ah-spend-retry");
            if (retry) retry.addEventListener("click", loadSpending);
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
        const nbBlock = $("nb-settings-block");
        const nbHost = $("ah-settings-nb-host");
        const launchCard = $("launch-settings-card");

        if (toSettings && apHost && icHost) {
            if (apCard && apCard.parentElement !== apHost) apHost.appendChild(apCard);
            if (icCard && icCard.parentElement !== icHost) icHost.appendChild(icCard);
            if (winCard && winCard.parentElement !== icHost) icHost.appendChild(winCard);
            if (nbBlock && nbHost && nbBlock.parentElement !== nbHost) {
                nbBlock.classList.add("ah-engines-box");
                nbHost.appendChild(nbBlock);
            }
        } else {
            restoreAdvancedToSystem();
            if (apCard && apCard.parentElement !== sysView) sysView.insertBefore(apCard, sysView.firstChild);
            if (icCard && icCard.parentElement !== sysView) sysView.appendChild(icCard);
            if (winCard && winCard.parentElement !== sysView) sysView.appendChild(winCard);
            if (nbBlock && launchCard && nbBlock.parentElement !== launchCard) {
                nbBlock.classList.remove("ah-engines-box");
                launchCard.appendChild(nbBlock);
            }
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

        const subBtn = $("ah-open-subagents");
        if (subBtn) {
            subBtn.addEventListener("click", () => {
                if (window.aiConfigUI && typeof window.aiConfigUI.openBrowser === "function") window.aiConfigUI.openBrowser("subagents");
                else AH.toast("The model window is still loading. Try again in a moment.", "error");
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
            reports: "reports",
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
            if (typeof window._initNanoBananaSettings === "function") window._initNanoBananaSettings();
        } else if (key === "reports") {
            ensureReportsHead();
            callSwitchView("reports");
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
            if (["gallery", "experiments", "spending", "settings", "reports"].includes(v)) return AH.openPage(v);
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
        { group: "Go to", label: "Reports (file a problem or idea, with screenshots)", hint: "Reports", kw: "reports report bug problem screenshot idea feedback logs diagnostics", run: () => AH.openPage("reports") },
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

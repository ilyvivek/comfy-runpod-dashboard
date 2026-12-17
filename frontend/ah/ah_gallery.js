/* ============================================================
   AFTER HOURS Gallery, Full-screen Viewer & Quick Review (Phase 4)
   Renders inside #view-gallery when html.ah is active while keeping
   Classic mode 100% untouched. Wired to real backend endpoints:
   - /api/outputs, /api/gallery/favorites, /api/gallery/favorites/toggle
   - /api/outputs (DELETE), /api/outputs/details, /api/outputs/open-folder
   - /api/outputs/download, /api/experiments, /api/tracking, /api/tracking/episode
   - /api/tracking/feedback, /api/civitai/publish, /api/recipes/import-output
   - /api/reference-images/from-output, /api/saved-references, AH.setBackgroundFromBlob
   Logs via window.AH.log("[Gallery] ...").
   ============================================================ */
(function () {
    "use strict";
    if (window.__ahGalleryInit) return;
    window.__ahGalleryInit = true;

    const html = document.documentElement;
    const $ = (id) => document.getElementById(id);

    function AH() { return window.AH || null; }
    function isAhOn() { return html.classList.contains("ah"); }
    function glog(msg, level) {
        try {
            if (AH() && typeof AH().log === "function") AH().log("[Gallery] " + msg, level || "info");
            else if (typeof log === "function") log("[Gallery] " + msg, level || "info");
        } catch (e) { /* ignore */ }
    }
    function gtoast(msg, kind) {
        try {
            if (AH() && typeof AH().toast === "function") AH().toast(msg, kind || "success");
            else if (typeof toast === "function") toast(msg, kind || "success");
        } catch (e) { /* ignore */ }
    }
    function esc(s) {
        return String(s == null ? "" : s)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }
    function isVideo(name) { return /\.(mp4|webm)$/i.test(String(name || "")); }
    function isTypingTarget(t) {
        try {
            if (!t || t.nodeType !== 1) return false;
            if (t.isContentEditable) return true;
            const tag = t.tagName;
            if (tag === "TEXTAREA" || tag === "SELECT") return true;
            if (tag === "INPUT") return !/^(checkbox|radio|range|button|submit|reset|file|image|color)$/i.test(t.type || "text");
        } catch (e) { /* ignore */ }
        return false;
    }

    async function apiJson(url, opts) {
        const resp = await fetch(url, {
            headers: { "Content-Type": "application/json", ...(opts && opts.headers ? opts.headers : {}) },
            ...opts,
        });
        let data = null;
        try { data = await resp.json(); } catch { data = null; }
        if (!resp.ok) {
            const msg = (data && (data.detail || data.error)) || `HTTP ${resp.status}`;
            throw new Error(msg);
        }
        return data || {};
    }

    const SVG = {
        search: '<svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/></svg>',
        heart: '<svg viewBox="0 0 24 24"><path d="M12 20.4s-7-4.5-9.2-8.7C1 8.3 3 4.8 6.5 4.5c2-.2 3.8.9 5.5 2.8 1.7-1.9 3.5-3 5.5-2.8C21 4.8 23 8.3 21.2 11.7 19 15.9 12 20.4 12 20.4z"/></svg>',
        left: '<svg viewBox="0 0 24 24"><path d="M15 6l-6 6 6 6"/></svg>',
        right: '<svg viewBox="0 0 24 24"><path d="M9 6l6 6-6 6"/></svg>',
        copy: '<svg viewBox="0 0 24 24"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15H4a2 2 0 01-2-2V4a2 2 0 012-2h9a2 2 0 012 2v1"/></svg>',
        upload: '<svg viewBox="0 0 24 24"><path d="M12 16V4M7 9l5-5 5 5M4 20h16"/></svg>',
        trash: '<svg viewBox="0 0 24 24"><path d="M3 6h18M8 6V4h8v2M6 6l1 14a2 2 0 002 2h6a2 2 0 002-2l1-14"/></svg>',
        more: '<svg viewBox="0 0 24 24"><circle cx="6" cy="12" r="1.5"/><circle cx="12" cy="12" r="1.5"/><circle cx="18" cy="12" r="1.5"/></svg>',
        bookmark: '<svg viewBox="0 0 24 24"><path d="M6 4h12v17l-6-4-6 4V4z"/></svg>',
        folder: '<svg viewBox="0 0 24 24"><path d="M3 7a2 2 0 012-2h4l2 2h8a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2V7z"/></svg>',
        rotate: '<svg viewBox="0 0 24 24"><path d="M21 12a9 9 0 11-3-6.7L21 8"/><path d="M21 3v5h-5"/></svg>',
        video: '<svg viewBox="0 0 24 24"><rect x="3" y="6" width="13" height="12" rx="2"/><path d="M16 10l5-3v10l-5-3v-4z"/></svg>',
        chat: '<svg viewBox="0 0 24 24"><path d="M21 12a8 8 0 01-8 8H5l-2 2V12a8 8 0 018-8h2a8 8 0 018 8z"/></svg>',
        eye: '<svg viewBox="0 0 24 24"><path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="3"/></svg>',
        shuffle: '<svg viewBox="0 0 24 24"><path d="M16 3h5v5M4 20L21 3M21 16v5h-5M15 15l6 6M4 4l5 5"/></svg>',
        image: '<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8.5" cy="9.5" r="1.5"/><path d="M21 15l-5-5-8 8"/></svg>',
        star: '<svg viewBox="0 0 24 24"><path d="M12 3l2.9 5.9 6.5.9-4.7 4.6 1.1 6.5L12 17.8l-5.8 3.1 1.1-6.5L2.6 9.8l6.5-.9L12 3z"/></svg>',
        layers: '<svg viewBox="0 0 24 24"><path d="M12 2L2 7l10 5 10-5-10-5zM2 12l10 5 10-5M2 17l10 5 10-5"/></svg>',
        book: '<svg viewBox="0 0 24 24"><path d="M4 5a2 2 0 012-2h13v18H6a2 2 0 01-2-2V5z"/><path d="M8 7h7"/></svg>',
        download: '<svg viewBox="0 0 24 24"><path d="M12 3v13M7 11l5 5 5-5M4 20h16"/></svg>',
        check: '<svg viewBox="0 0 24 24"><path d="M5 13l4 4L19 7"/></svg>',
    };

    const TABS = [
        { id: "all", label: "All" },
        { id: "favorites", label: "Favorites" },
        { id: "experiments", label: "Experiments" },
        { id: "training", label: "LoRA Training" },
        { id: "gallery", label: "Gallery" },
    ];

    const GROUP_MODES = [
        { id: "session", label: "By session" },
        { id: "day", label: "By day" },
        { id: "character", label: "By character" },
        { id: "recipe", label: "By recipe" },
        { id: "model", label: "By model" },
        { id: "rating", label: "By rating" },
    ];

    const PAGE_SIZE = 72;
    const VIEWER_PREVIEW_SIZE = 1280;
    const STORAGE_RATINGS = "ahImageRatings";
    const STORAGE_MORE_USAGE = "ahMoreUsage";

    const state = {
        items: [],
        favorites: new Set(),
        expFiles: new Set(),
        expGroupByFile: new Map(),
        trackingByFile: new Map(),
        recipeNames: new Map(),
        characterNames: [],
        detailsByFile: new Map(),
        ratings: loadJsonMap(STORAGE_RATINGS),
        moreUsage: loadJsonMap(STORAGE_MORE_USAGE),
        tab: "all",
        query: "",
        groupBy: "session",
        renderLimit: PAGE_SIZE,
        selecting: false,
        selected: new Set(),
        loading: false,
        loadedOnce: false,
        pendingDeletes: new Map(), // name -> { item, timer, index }
        undoLastName: "",
        // viewer
        vOpen: false,
        vList: [],
        vIndex: 0,
        vMoreOpen: false,
        vSubpanel: "", // "", "rate", "ask", "vision", "publish"
        vCompareOpen: false,
        vZoom: 1,
        vPanX: 0,
        vPanY: 0,
        vRotation: 0,
        vVisionBusy: false,
        vVisionHistory: [],
        vVisionImage: null,
        vVisionOutput: "",
        // quick review
        qrOpen: false,
        qrList: [],
        qrIndex: 0,
        qrLabel: "All",
        qrKept: 0,
        qrLoved: 0,
        qrDeleted: 0,
        qrHistory: [], // stack of { type: 'keep'|'fav'|'del', index, name, prevFav }
        // batch publish
        bpOpen: false,
        bpItems: [],
        bpRunning: false,
    };

    function loadJsonMap(key) {
        try {
            const raw = JSON.parse(localStorage.getItem(key) || "{}");
            return raw && typeof raw === "object" ? raw : {};
        } catch {
            return {};
        }
    }
    function saveJsonMap(key, obj) {
        try { localStorage.setItem(key, JSON.stringify(obj)); } catch { /* ignore */ }
    }

    function getRating(name) {
        const v = Number(state.ratings[name] || 0);
        return v >= 1 && v <= 5 ? v : 0;
    }
    function setRating(name, stars) {
        if (!name) return;
        const n = Math.max(0, Math.min(5, Number(stars) || 0));
        if (n === 0) delete state.ratings[name];
        else state.ratings[name] = n;
        saveJsonMap(STORAGE_RATINGS, state.ratings);
        glog(`Rated ${name}: ${n} star(s).`);
    }

    // --------------------------------------------------------- metadata helpers
    function metaFor(item) {
        if (!item) return {};
        const name = item.name;
        const det = state.detailsByFile.get(name);
        const tr = state.trackingByFile.get(name) || {};
        const sum = (det && det.summary) || {};
        const prompt = sum.positive || tr.prompt || item.post_title || "";
        const model = sum.checkpoint || tr.checkpoint || "";
        const recipeId = tr.recipe_id || "";
        const recipe = state.recipeNames.get(recipeId) || tr.workflow || "";
        const seed = sum.seed != null ? String(sum.seed) : (tr.seed != null ? String(tr.seed) : "");
        const expGroup = (sum.experiment && sum.experiment.group) || tr.experiment_group || state.expGroupByFile.get(name) || "";
        let charName = tr.character || tr.character_name || "";
        if (!charName && prompt && state.characterNames.length) {
            const low = prompt.toLowerCase();
            for (const cn of state.characterNames) {
                if (cn && low.includes(cn.toLowerCase())) { charName = cn; break; }
            }
        }
        return { prompt, model, recipe, seed, expGroup, charName, details: det, tracking: tr };
    }

    function sessionLabelFor(item) {
        const m = metaFor(item);
        if (m.expGroup) return `Experiment · ${m.expGroup}`;
        if (item.training_group) return `Training · ${item.training_group}`;
        if (item.date) return `Session · ${item.date}`;
        return "Unsorted session";
    }

    function filteredItems() {
        const q = state.query.trim().toLowerCase();
        const toks = q ? q.split(/\s+/).filter(Boolean) : [];
        return state.items.filter((it) => {
            if (state.pendingDeletes.has(it.name)) return false;
            const isFav = state.favorites.has(it.name);
            const isExp = state.expFiles.has(it.name);
            const isTrain = !!it.training;
            if (state.tab === "favorites" && !isFav) return false;
            if (state.tab === "experiments" && !isExp) return false;
            if (state.tab === "training" && !isTrain) return false;
            if (state.tab === "gallery" && (isExp || isTrain)) return false;
            if (!toks.length) return true;
            const m = metaFor(it);
            const hay = [
                it.name,
                it.date,
                it.post_title,
                it.training_group,
                it.feedback && it.feedback.note,
                m.prompt,
                m.model,
                m.recipe,
                m.seed,
                m.expGroup,
                m.charName,
                sessionLabelFor(it),
            ].filter(Boolean).join(" ").toLowerCase();
            return toks.every((t) => hay.includes(t));
        });
    }

    function groupItems(items) {
        const map = new Map();
        const add = (label, item) => {
            if (!map.has(label)) map.set(label, []);
            map.get(label).push(item);
        };
        const mode = state.groupBy;
        for (const it of items) {
            const m = metaFor(it);
            if (mode === "day") {
                add(it.date || "Unknown day", it);
            } else if (mode === "character") {
                add(m.charName || "No character tag", it);
            } else if (mode === "recipe") {
                add(m.recipe || "No recipe recorded", it);
            } else if (mode === "model") {
                add(m.model || "Unknown model", it);
            } else if (mode === "rating") {
                const r = getRating(it.name);
                add(r ? `${"★".repeat(r)}${"☆".repeat(5 - r)} (${r}/5)` : "Unrated", it);
            } else {
                add(sessionLabelFor(it), it);
            }
        }
        const groups = Array.from(map.entries()).map(([label, list]) => ({ label, items: list }));
        if (mode === "rating") {
            groups.sort((a, b) => {
                const ra = a.label.startsWith("Unrated") ? 0 : (a.label.match(/★/g) || []).length;
                const rb = b.label.startsWith("Unrated") ? 0 : (b.label.match(/★/g) || []).length;
                return rb - ra;
            });
        } else if (mode === "day") {
            groups.sort((a, b) => String(b.label).localeCompare(String(a.label)));
        }
        return groups;
    }

    // ------------------------------------------------------------- data loading
    let _refreshPromise = null;
    async function refreshData(force) {
        if (_refreshPromise && !force) return _refreshPromise;
        _refreshPromise = (async () => {
            state.loading = true;
            const t0 = performance.now();
            try {
                const outputsPromise = (typeof fetchOutputsList === "function")
                    ? fetchOutputsList(!!force, "ah-gallery")
                    : apiJson("/api/outputs?caller=ah-gallery");

                const [outputs, favRes, expRes, trRes, recRes, chRes] = await Promise.allSettled([
                    outputsPromise,
                    apiJson("/api/gallery/favorites"),
                    apiJson("/api/experiments"),
                    apiJson("/api/tracking"),
                    apiJson("/api/recipes"),
                    apiJson("/api/characters"),
                ]);

                if (outputs.status === "fulfilled" && Array.isArray(outputs.value)) {
                    state.items = outputs.value;
                }
                if (favRes.status === "fulfilled" && Array.isArray(favRes.value.favorites)) {
                    state.favorites = new Set(favRes.value.favorites);
                    if (typeof galleryFavorites !== "undefined" && galleryFavorites instanceof Set) {
                        galleryFavorites.clear();
                        favRes.value.favorites.forEach((f) => galleryFavorites.add(f));
                    }
                }
                if (expRes.status === "fulfilled" && Array.isArray(expRes.value.groups)) {
                    const files = new Set();
                    const gmap = new Map();
                    for (const g of expRes.value.groups) {
                        for (const im of (Array.isArray(g.images) ? g.images : [])) {
                            if (im && im.filename) {
                                const fn = String(im.filename);
                                files.add(fn);
                                if (g.group_id) gmap.set(fn, String(g.group_id));
                            }
                        }
                    }
                    state.expFiles = files;
                    state.expGroupByFile = gmap;
                }
                if (trRes.status === "fulfilled" && Array.isArray(trRes.value.generations)) {
                    const tmap = new Map();
                    for (const g of trRes.value.generations) {
                        const fn = String(g.output || "").replace(/\\/g, "/").split("/").pop();
                        if (fn) tmap.set(fn, g);
                    }
                    state.trackingByFile = tmap;
                }
                if (recRes.status === "fulfilled" && Array.isArray(recRes.value.recipes)) {
                    const rmap = new Map();
                    for (const r of recRes.value.recipes) {
                        if (r && r.id) rmap.set(r.id, r.name || r.id);
                    }
                    state.recipeNames = rmap;
                }
                if (chRes.status === "fulfilled" && Array.isArray(chRes.value.characters)) {
                    state.characterNames = chRes.value.characters.map((c) => c && c.name).filter(Boolean);
                }
                state.loadedOnce = true;
                glog(`Loaded ${state.items.length} output(s), ${state.favorites.size} favorite(s) in ${Math.round(performance.now() - t0)} ms.`);
            } catch (err) {
                glog(`Gallery load failed: ${err && err.message || err}`, "error");
            } finally {
                state.loading = false;
                _refreshPromise = null;
                renderGallery();
            }
        })();
        return _refreshPromise;
    }

    async function fetchDetailsFor(item) {
        if (!item || !item.name) return null;
        if (state.detailsByFile.has(item.name)) return state.detailsByFile.get(item.name);
        try {
            const row = await apiJson(`/api/outputs/details?name=${encodeURIComponent(item.name)}&date=${encodeURIComponent(item.date || "")}`);
            if (row && typeof row === "object") {
                state.detailsByFile.set(item.name, row);
                return row;
            }
        } catch (err) {
            glog(`Details load failed for ${item.name}: ${err && err.message || err}`, "warn");
        }
        return null;
    }

    // --------------------------------------------------------- DOM scaffolding
    function buildGalleryShell() {
        const view = $("view-gallery");
        if (!view || $("ah-gallery-shell")) return;
        const shell = document.createElement("div");
        shell.id = "ah-gallery-shell";
        shell.innerHTML =
            '<div class="ah-gal-head">' +
            '<h1 class="ah-gal-title">Gallery</h1>' +
            '<div class="ah-gal-tabs" id="ah-gal-tabs" role="tablist" aria-label="Collections">' +
            TABS.map((t) => `<button type="button" class="ah-gal-tab${t.id === state.tab ? " on" : ""}" role="tab" aria-selected="${t.id === state.tab}" data-ah-tab="${t.id}">${t.label}</button>`).join("") +
            "</div>" +
            `<label class="ah-gal-search">${SVG.search}<input id="ah-gal-search-input" type="text" aria-label="Search everything" placeholder="Search prompts, sessions, characters, seeds" autocomplete="off" spellcheck="false"><button type="button" class="ah-gal-search-clear" id="ah-gal-search-clear" aria-label="Clear search" hidden>✕</button></label>` +
            '<span class="ah-gal-spacer"></span>' +
            '<select class="ah-gal-groupby" id="ah-gal-groupby" aria-label="Group by">' +
            GROUP_MODES.map((g) => `<option value="${g.id}"${g.id === state.groupBy ? " selected" : ""}>${g.label}</option>`).join("") +
            "</select>" +
            '<button type="button" class="ah-gal-btn" id="ah-gal-review-btn" data-tip="Start quick review · R">Quick review</button>' +
            '<button type="button" class="ah-gal-btn" id="ah-gal-select-btn" data-tip="Select images to batch publish">Select</button>' +
            "</div>" +
            '<div class="ah-gal-batch-bar" id="ah-gal-batch-bar" hidden>' +
            '<span class="ah-gal-batch-count" id="ah-gal-batch-count">0 selected</span>' +
            '<button type="button" class="ah-gal-btn" id="ah-gal-select-all">Select all visible</button>' +
            '<button type="button" class="ah-gal-btn" id="ah-gal-select-clear">Clear</button>' +
            '<button type="button" class="ah-gal-btn accent" id="ah-gal-batch-pub" disabled>Publish selected</button>' +
            "</div>" +
            '<div class="ah-gal-body" id="ah-gal-body"></div>';
        view.appendChild(shell);

        $("ah-gal-tabs").addEventListener("click", (e) => {
            const b = e.target.closest("[data-ah-tab]");
            if (!b) return;
            state.tab = b.dataset.ahTab;
            state.renderLimit = PAGE_SIZE;
            shell.querySelectorAll("[data-ah-tab]").forEach((el) => {
                const on = el.dataset.ahTab === state.tab;
                el.classList.toggle("on", on);
                el.setAttribute("aria-selected", on ? "true" : "false");
            });
            renderGallery();
        });

        const searchInput = $("ah-gal-search-input");
        const clearBtn = $("ah-gal-search-clear");
        let searchTimer = 0;
        searchInput.addEventListener("input", () => {
            clearBtn.hidden = !searchInput.value;
            clearTimeout(searchTimer);
            searchTimer = setTimeout(() => {
                state.query = searchInput.value;
                state.renderLimit = PAGE_SIZE;
                renderGallery();
            }, 90);
        });
        clearBtn.addEventListener("click", () => {
            searchInput.value = "";
            clearBtn.hidden = true;
            state.query = "";
            state.renderLimit = PAGE_SIZE;
            renderGallery();
            searchInput.focus();
        });

        $("ah-gal-groupby").addEventListener("change", (e) => {
            state.groupBy = e.target.value || "session";
            state.renderLimit = PAGE_SIZE;
            renderGallery();
        });

        $("ah-gal-review-btn").addEventListener("click", () => openQuickReview());
        $("ah-gal-select-btn").addEventListener("click", toggleSelectMode);
        $("ah-gal-select-all").addEventListener("click", selectAllVisible);
        $("ah-gal-select-clear").addEventListener("click", () => {
            state.selected.clear();
            updateBatchBar();
            renderGallery();
        });
        $("ah-gal-batch-pub").addEventListener("click", openBatchPublishModal);
    }

    function toggleSelectMode() {
        state.selecting = !state.selecting;
        if (!state.selecting) state.selected.clear();
        const shell = $("ah-gallery-shell");
        if (shell) shell.classList.toggle("selecting", state.selecting);
        const btn = $("ah-gal-select-btn");
        if (btn) {
            btn.classList.toggle("on", state.selecting);
            btn.textContent = state.selecting ? "Done selecting" : "Select";
        }
        updateBatchBar();
        renderGallery();
    }

    function selectAllVisible() {
        const list = filteredItems().slice(0, state.renderLimit);
        list.forEach((it) => state.selected.add(it.name));
        updateBatchBar();
        renderGallery();
    }

    function updateBatchBar() {
        const bar = $("ah-gal-batch-bar");
        const countEl = $("ah-gal-batch-count");
        const pubBtn = $("ah-gal-batch-pub");
        if (!bar) return;
        bar.hidden = !state.selecting;
        const n = state.selected.size;
        if (countEl) countEl.textContent = `${n} image${n === 1 ? "" : "s"} selected`;
        if (pubBtn) {
            pubBtn.disabled = n === 0;
            pubBtn.textContent = n > 0 ? `Publish selected (${n})` : "Publish selected";
        }
    }

    function renderGallery() {
        if (!isAhOn()) return;
        const view = $("view-gallery");
        if (!view || !view.classList.contains("active")) return;
        buildGalleryShell();
        const body = $("ah-gal-body");
        if (!body) return;
        updateBatchBar();

        const items = filteredItems();
        if (!items.length) {
            body.innerHTML = `<div class="ah-gal-empty">${state.loading ? "Loading gallery…" : (state.query ? "No images match your search." : "No outputs yet — generated images and videos will appear here.")}</div>`;
            return;
        }

        const groups = groupItems(items);
        body.replaceChildren();
        let remaining = state.renderLimit;
        let drawn = 0;

        for (const grp of groups) {
            if (remaining <= 0) break;
            const slice = grp.items.slice(0, remaining);
            remaining -= slice.length;
            drawn += slice.length;

            const h = document.createElement("h3");
            h.className = "ah-gal-grp-title";
            h.innerHTML = `${esc(grp.label)} <span class="ah-gal-grp-count">${grp.items.length}</span>`;
            body.appendChild(h);

            const grid = document.createElement("div");
            grid.className = "ah-gal-grid";

            for (const it of slice) {
                const tile = document.createElement("button");
                tile.type = "button";
                tile.className = "ah-tile" + (state.selected.has(it.name) ? " selected" : "");
                tile.setAttribute("aria-label", it.post_title || it.name);

                const bustUrl = `${it.url}?v=${it.mtime || 0}`;
                const thumbUrl = it.thumb ? `${it.thumb}&v=${it.mtime || 0}` : bustUrl;

                if (isVideo(it.name)) {
                    const vid = document.createElement("video");
                    vid.className = "ah-tile-media";
                    vid.preload = "metadata";
                    vid.muted = true;
                    vid.src = bustUrl;
                    tile.appendChild(vid);
                } else {
                    const img = document.createElement("img");
                    img.className = "ah-tile-media";
                    img.loading = "lazy"; // MUST precede src per frontend.md
                    img.alt = it.name;
                    img.src = thumbUrl;
                    tile.appendChild(img);
                }

                if (state.favorites.has(it.name)) {
                    const fav = document.createElement("span");
                    fav.className = "ah-tile-fav";
                    fav.innerHTML = SVG.heart;
                    tile.appendChild(fav);
                }

                const rating = getRating(it.name);
                if (isVideo(it.name) || rating > 0) {
                    const badge = document.createElement("span");
                    badge.className = "ah-tile-badge";
                    badge.textContent = isVideo(it.name) ? (rating > 0 ? `Video · ★ ${rating}` : "Video") : `★ ${rating}`;
                    tile.appendChild(badge);
                }

                const chk = document.createElement("span");
                chk.className = "ah-tile-chk";
                chk.textContent = state.selected.has(it.name) ? "✓" : "";
                tile.appendChild(chk);

                tile.addEventListener("click", () => {
                    if (state.selecting) {
                        if (state.selected.has(it.name)) state.selected.delete(it.name);
                        else state.selected.add(it.name);
                        tile.classList.toggle("selected", state.selected.has(it.name));
                        chk.textContent = state.selected.has(it.name) ? "✓" : "";
                        updateBatchBar();
                        return;
                    }
                    const list = filteredItems();
                    const idx = Math.max(0, list.indexOf(it));
                    openAhViewer(list, idx);
                });

                grid.appendChild(tile);
            }
            body.appendChild(grid);
        }

        if (items.length > drawn) {
            const wrap = document.createElement("div");
            wrap.className = "ah-gal-more-wrap";
            const moreBtn = document.createElement("button");
            moreBtn.type = "button";
            moreBtn.className = "ah-gal-btn";
            moreBtn.textContent = `Show more (${items.length - drawn} remaining)`;
            moreBtn.addEventListener("click", () => {
                state.renderLimit += PAGE_SIZE;
                renderGallery();
            });
            wrap.appendChild(moreBtn);
            body.appendChild(wrap);
        }
    }

    // --------------------------------------------------- favorites & soft-delete
    async function toggleFavorite(name) {
        if (!name) return false;
        try {
            const res = await apiJson("/api/gallery/favorites/toggle", {
                method: "POST",
                body: JSON.stringify({ name }),
            });
            if (res && res.ok) {
                state.favorites = new Set(Array.isArray(res.favorites) ? res.favorites : []);
                if (typeof galleryFavorites !== "undefined" && galleryFavorites instanceof Set) {
                    galleryFavorites.clear();
                    state.favorites.forEach((f) => galleryFavorites.add(f));
                }
                glog(`${res.favorited ? "Favorited" : "Unfavorited"} ${name}.`);
                if (isAhOn()) renderGallery();
                return !!res.favorited;
            }
            throw new Error((res && res.error) || "unknown error");
        } catch (err) {
            gtoast(`Could not update favorites: ${err && err.message || err}`, "error");
            return state.favorites.has(name);
        }
    }

    async function ensureFavorite(name, wantFav) {
        const has = state.favorites.has(name);
        if (has === !!wantFav) return has;
        return await toggleFavorite(name);
    }

    function scheduleDelete(item, opts = {}) {
        if (!item || !item.name) return;
        const name = item.name;
        if (state.pendingDeletes.has(name)) return;
        const timer = setTimeout(() => commitDelete(name), 8000);
        state.pendingDeletes.set(name, { item, timer, onUndo: opts.onUndo || null });
        state.undoLastName = name;
        state.selected.delete(name);
        showUndoToast(name);
        glog(`Scheduled delete for ${name} (8s undo window).`);
        renderGallery();
    }

    async function commitDelete(name) {
        const entry = state.pendingDeletes.get(name);
        if (!entry) return;
        clearTimeout(entry.timer);
        state.pendingDeletes.delete(name);
        hideUndoToastIfFor(name);
        try {
            await apiJson("/api/outputs", { method: "DELETE", body: JSON.stringify({ name }) });
            state.items = state.items.filter((it) => it.name !== name);
            state.favorites.delete(name);
            if (typeof galleryItems !== "undefined" && Array.isArray(galleryItems)) {
                const idx = galleryItems.findIndex((it) => it.name === name);
                if (idx >= 0) galleryItems.splice(idx, 1);
            }
            glog(`Deleted ${name} from disk.`);
            renderGallery();
        } catch (err) {
            gtoast(`Delete failed for ${name}: ${err && err.message || err}`, "error");
            renderGallery();
        }
    }

    function undoDelete(name) {
        const target = name || state.undoLastName;
        if (!target || !state.pendingDeletes.has(target)) return false;
        const entry = state.pendingDeletes.get(target);
        clearTimeout(entry.timer);
        state.pendingDeletes.delete(target);
        if (state.undoLastName === target) state.undoLastName = "";
        hideUndoToastIfFor(target);
        glog(`Undid delete for ${target}.`);
        gtoast(`Restored ${target}`);
        if (typeof entry.onUndo === "function") entry.onUndo(entry.item);
        renderGallery();
        return true;
    }

    let undoCountdownTimer = 0;
    function ensureUndoToast() {
        let el = $("ah-undo-toast");
        if (el) return el;
        el = document.createElement("div");
        el.id = "ah-undo-toast";
        el.hidden = true;
        el.innerHTML = '<span id="ah-undo-msg">Deleted</span><button type="button" id="ah-undo-btn">Undo</button>';
        document.body.appendChild(el);
        $("ah-undo-btn").addEventListener("click", () => {
            const target = el.dataset.name || "";
            undoDelete(target);
        });
        return el;
    }
    function showUndoToast(name) {
        const el = ensureUndoToast();
        el.dataset.name = name;
        let secs = 8;
        const update = () => {
            const msg = $("ah-undo-msg");
            if (msg) msg.textContent = `Deleted ${name} · ${secs}s`;
        };
        update();
        el.hidden = false;
        clearInterval(undoCountdownTimer);
        undoCountdownTimer = setInterval(() => {
            secs -= 1;
            if (secs <= 0 || !state.pendingDeletes.has(name)) {
                clearInterval(undoCountdownTimer);
                if (el.dataset.name === name) el.hidden = true;
                return;
            }
            update();
        }, 1000);
    }
    function hideUndoToastIfFor(name) {
        const el = $("ah-undo-toast");
        if (el && el.dataset.name === name) {
            clearInterval(undoCountdownTimer);
            el.hidden = true;
        }
    }

    // Flush pending deletes cleanly if user closes window within 8s
    window.addEventListener("pagehide", () => {
        for (const [name, entry] of state.pendingDeletes.entries()) {
            clearTimeout(entry.timer);
            try {
                fetch("/api/outputs", {
                    method: "DELETE",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ name }),
                    keepalive: true,
                });
            } catch { /* ignore */ }
        }
        state.pendingDeletes.clear();
    });

    // --------------------------------------------------- FULL-SCREEN VIEWER
    const MORE_BASE_ACTIONS = [
        { id: "save_ref", icon: "bookmark", label: "Save as reference", key: "S" },
        { id: "show_folder", icon: "folder", label: "Show in folder", key: "E" },
        { id: "rotate", icon: "rotate", label: "Rotate", key: "R" },
        { id: "animate", icon: "video", label: "Animate into a video", key: "V" },
        { id: "more_like_this", icon: "shuffle", label: "More like this", key: "X" },
        { id: "set_bg", icon: "image", label: "Set as background", key: "B" },
        { id: "rate", icon: "star", label: "Rate", key: "1 – 5" },
        { id: "compare_next", icon: "layers", label: "Compare with next", key: "K" },
        { id: "save_recipe", icon: "book", label: "Save as a recipe", key: "Shift S" },
        { id: "save_copy", icon: "download", label: "Save a copy…", key: "Ctrl S" },
    ];
    const ASK_AI_ACTIONS = [
        { id: "ask_ai", icon: "chat", label: "Ask about this image", key: "A" },
        { id: "vision", icon: "eye", label: "Analyze with vision", key: "Shift A" },
    ];

    function bumpMoreUsage(actionId) {
        state.moreUsage[actionId] = (Number(state.moreUsage[actionId]) || 0) + 1;
        saveJsonMap(STORAGE_MORE_USAGE, state.moreUsage);
    }

    function orderedMoreGroups() {
        const sorted = MORE_BASE_ACTIONS.map((a, idx) => ({
            ...a,
            count: Number(state.moreUsage[a.id]) || 0,
            defIdx: idx,
        })).sort((a, b) => (b.count - a.count) || (a.defIdx - b.defIdx));
        const mostUsed = sorted.slice(0, 4);
        const mostIds = new Set(mostUsed.map((x) => x.id));
        const rest = MORE_BASE_ACTIONS.filter((a) => !mostIds.has(a.id));
        return [
            { head: "Most used", items: mostUsed },
            { head: "Ask the AI", items: ASK_AI_ACTIONS },
            { head: "More", items: rest },
        ];
    }

    function buildViewerDom() {
        if ($("ah-viewer")) return;
        const v = document.createElement("div");
        v.id = "ah-viewer";
        v.setAttribute("role", "dialog");
        v.setAttribute("aria-label", "Image viewer");
        v.hidden = true;
        v.innerHTML =
            '<div class="ah-v-top">' +
            `<button type="button" class="ah-v-btn" id="ah-v-back">${SVG.left}Back</button>` +
            '<span class="ah-v-title" id="ah-v-title">—</span>' +
            '<span class="ah-v-chip" id="ah-v-rate-chip" hidden></span>' +
            '<span class="ah-v-chip" id="ah-v-zoom-chip" hidden>100%</span>' +
            '<span class="ah-v-pos" id="ah-v-pos">0 of 0</span>' +
            "</div>" +
            '<div class="ah-v-stage" id="ah-v-stage">' +
            '<img class="ah-v-media" id="ah-v-img" alt="Generated image">' +
            '<video class="ah-v-media" id="ah-v-video" muted loop controls hidden></video>' +
            "</div>" +
            '<div id="ah-v-compare" hidden></div>' +
            '<div id="ah-v-subpanel" hidden></div>' +
            '<div class="ah-v-dock-wrap">' +
            '<div id="ah-v-more-menu" role="menu" aria-label="More actions" hidden></div>' +
            '<div class="ah-v-dock" role="toolbar" aria-label="Image actions">' +
            `<button type="button" class="ah-v-btn" id="ah-v-prev" aria-label="Previous" data-tip="Previous · ←" style="padding:0 14px">${SVG.left}</button>` +
            `<button type="button" class="ah-v-btn" id="ah-v-fav" data-tip="Favorite · F">${SVG.heart}Favorite</button>` +
            `<button type="button" class="ah-v-btn" id="ah-v-copy" data-tip="Copy prompt · C">${SVG.copy}Copy prompt</button>` +
            `<button type="button" class="ah-v-btn" id="ah-v-pub" data-tip="Publish to Civitai · P">${SVG.upload}Publish</button>` +
            `<button type="button" class="ah-v-btn del" id="ah-v-del" data-tip="Delete · Del · undo for 8 s">${SVG.trash}Delete</button>` +
            `<button type="button" class="ah-v-btn" id="ah-v-more" aria-haspopup="menu" aria-expanded="false" data-tip="More actions · M">${SVG.more}More</button>` +
            `<button type="button" class="ah-v-btn" id="ah-v-next" aria-label="Next" data-tip="Next · →" style="padding:0 14px">${SVG.right}</button>` +
            "</div>" +
            "</div>";
        document.body.appendChild(v);

        $("ah-v-back").addEventListener("click", closeAhViewer);
        $("ah-v-prev").addEventListener("click", () => stepAhViewer(-1));
        $("ah-v-next").addEventListener("click", () => stepAhViewer(1));
        $("ah-v-fav").addEventListener("click", async () => {
            const it = currentViewerItem();
            if (!it) return;
            await toggleFavorite(it.name);
            syncViewerChrome();
        });
        $("ah-v-copy").addEventListener("click", copyViewerPrompt);
        $("ah-v-pub").addEventListener("click", () => openSubpanel("publish"));
        $("ah-v-del").addEventListener("click", deleteCurrentViewerItem);
        $("ah-v-more").addEventListener("click", (e) => {
            e.stopPropagation();
            toggleMoreMenu();
        });

        // Stage wheel zoom + drag pan + backdrop click-to-close when zoom === 1
        const stage = $("ah-v-stage");
        stage.addEventListener("wheel", (e) => {
            if (!state.vOpen || state.vSubpanel || state.vCompareOpen) return;
            e.preventDefault();
            const factor = e.deltaY < 0 ? 1.15 : 1 / 1.15;
            state.vZoom = Math.max(0.5, Math.min(8, state.vZoom * factor));
            if (state.vZoom <= 1.01) { state.vZoom = 1; state.vPanX = 0; state.vPanY = 0; }
            applyViewerTransform();
        }, { passive: false });

        let dragging = false, startX = 0, startY = 0, baseX = 0, baseY = 0;
        stage.addEventListener("mousedown", (e) => {
            if (e.target === stage) {
                if (state.vMoreOpen) { toggleMoreMenu(false); return; }
            }
            if (state.vZoom <= 1 || e.button !== 0) return;
            const media = currentViewerMediaEl();
            if (!media || e.target !== media) return;
            dragging = true;
            startX = e.clientX; startY = e.clientY;
            baseX = state.vPanX; baseY = state.vPanY;
            media.classList.add("dragging");
            e.preventDefault();
        });
        window.addEventListener("mousemove", (e) => {
            if (!dragging) return;
            state.vPanX = baseX + (e.clientX - startX);
            state.vPanY = baseY + (e.clientY - startY);
            applyViewerTransform();
        });
        window.addEventListener("mouseup", () => {
            if (!dragging) return;
            dragging = false;
            const media = currentViewerMediaEl();
            if (media) media.classList.remove("dragging");
        });
        v.addEventListener("click", (e) => {
            if (state.vMoreOpen && !e.target.closest("#ah-v-more-menu") && !e.target.closest("#ah-v-more")) {
                toggleMoreMenu(false);
            }
        });
    }

    function currentViewerItem() {
        return state.vList[state.vIndex] || null;
    }
    function currentViewerMediaEl() {
        const it = currentViewerItem();
        return (it && isVideo(it.name)) ? $("ah-v-video") : $("ah-v-img");
    }

    function applyViewerTransform() {
        const media = currentViewerMediaEl();
        if (media) {
            media.style.transform = `translate(${state.vPanX}px, ${state.vPanY}px) scale(${state.vZoom}) rotate(${state.vRotation}deg)`;
        }
        const zc = $("ah-v-zoom-chip");
        if (zc) {
            const pct = Math.round(state.vZoom * 100);
            zc.hidden = pct === 100 && state.vRotation === 0;
            const parts = [];
            if (pct !== 100) parts.push(`${pct}%`);
            if (state.vRotation !== 0) parts.push(`${state.vRotation}°`);
            zc.textContent = parts.join(" · ");
        }
    }

    function openAhViewer(list, index, opts = {}) {
        buildViewerDom();
        const rawList = Array.isArray(list) ? list : [];
        const target = rawList[index || 0] || null;
        const activeList = rawList.filter((it) => it && !state.pendingDeletes.has(it.name));
        if (!activeList.length) return;
        const mapped = target ? activeList.indexOf(target) : 0;
        state.vList = activeList;
        state.vIndex = mapped >= 0 ? mapped : Math.max(0, Math.min(index || 0, activeList.length - 1));
        state.vOpen = true;
        state.vMoreOpen = false;
        state.vSubpanel = "";
        state.vCompareOpen = false;
        state.vZoom = 1; state.vPanX = 0; state.vPanY = 0; state.vRotation = 0;
        $("ah-viewer").hidden = false;
        $("ah-v-more-menu").hidden = true;
        $("ah-v-subpanel").hidden = true;
        $("ah-v-compare").hidden = true;
        loadCurrentViewerMedia();
        if (opts.openRate) openSubpanel("rate");
        glog(`Opened viewer on ${currentViewerItem().name} (${state.vIndex + 1}/${state.vList.length}).`);
    }

    function closeAhViewer() {
        if (!state.vOpen) return;
        state.vOpen = false;
        state.vMoreOpen = false;
        state.vSubpanel = "";
        state.vCompareOpen = false;
        const v = $("ah-viewer");
        if (v) v.hidden = true;
        const vid = $("ah-v-video");
        if (vid && !vid.paused) vid.pause();
        glog("Viewer closed.");
    }

    function stepAhViewer(delta) {
        if (!state.vList.length) return;
        state.vIndex = (state.vIndex + delta + state.vList.length) % state.vList.length;
        state.vMoreOpen = false;
        state.vSubpanel = "";
        state.vCompareOpen = false;
        state.vZoom = 1; state.vPanX = 0; state.vPanY = 0; state.vRotation = 0;
        $("ah-v-more-menu").hidden = true;
        $("ah-v-subpanel").hidden = true;
        $("ah-v-compare").hidden = true;
        loadCurrentViewerMedia();
    }

    function loadCurrentViewerMedia() {
        const it = currentViewerItem();
        if (!it) return;
        const img = $("ah-v-img");
        const vid = $("ah-v-video");
        const bustUrl = `${it.url}?v=${it.mtime || 0}`;
        const vidMode = isVideo(it.name);
        img.hidden = vidMode;
        vid.hidden = !vidMode;

        if (vidMode) {
            img.removeAttribute("src");
            vid.src = bustUrl;
        } else {
            if (!vid.paused) vid.pause();
            vid.removeAttribute("src");
            img.removeAttribute("src");
            img.alt = it.name;
            const previewUrl = it.thumb ? `${it.thumb}&size=${VIEWER_PREVIEW_SIZE}&v=${it.mtime || 0}` : bustUrl;
            let triedFull = false;
            img.onerror = () => {
                if (triedFull) return;
                triedFull = true;
                img.src = bustUrl;
            };
            img.src = previewUrl;
            const full = new Image();
            full.decoding = "async";
            full.onload = () => {
                if (currentViewerItem() !== it) return;
                img.onerror = null;
                img.src = full.src;
            };
            full.src = bustUrl;
        }

        applyViewerTransform();
        syncViewerChrome();
        fetchDetailsFor(it).then(() => {
            if (currentViewerItem() === it && state.vOpen) syncViewerChrome();
        });
    }

    function syncViewerChrome() {
        const it = currentViewerItem();
        if (!it) return;
        const m = metaFor(it);
        const title = it.post_title || (m.prompt ? m.prompt.slice(0, 96) + (m.prompt.length > 96 ? "…" : "") : it.name);
        const titleEl = $("ah-v-title");
        if (titleEl) titleEl.textContent = title;
        const posEl = $("ah-v-pos");
        if (posEl) posEl.textContent = `${state.vIndex + 1} of ${state.vList.length}`;
        const favBtn = $("ah-v-fav");
        if (favBtn) favBtn.classList.toggle("fav-on", state.favorites.has(it.name));
        const r = getRating(it.name);
        const rc = $("ah-v-rate-chip");
        if (rc) {
            rc.hidden = r === 0;
            if (r > 0) rc.textContent = "★".repeat(r) + "☆".repeat(5 - r);
        }
    }

    function toggleMoreMenu(force) {
        const menu = $("ah-v-more-menu");
        const btn = $("ah-v-more");
        if (!menu || !btn) return;
        state.vMoreOpen = typeof force === "boolean" ? force : !state.vMoreOpen;
        if (state.vMoreOpen) renderMoreMenu();
        menu.hidden = !state.vMoreOpen;
        btn.setAttribute("aria-expanded", state.vMoreOpen ? "true" : "false");
    }

    function renderMoreMenu() {
        const menu = $("ah-v-more-menu");
        if (!menu) return;
        const groups = orderedMoreGroups();
        menu.replaceChildren();
        for (const g of groups) {
            const head = document.createElement("div");
            head.className = "ah-v-more-head";
            head.textContent = g.head;
            menu.appendChild(head);
            for (const row of g.items) {
                const b = document.createElement("button");
                b.type = "button";
                b.className = "ah-v-btn ah-v-more-row";
                b.setAttribute("role", "menuitem");
                b.innerHTML = `${SVG[row.icon] || ""}<span class="ah-v-more-row-label">${esc(row.label)}</span><span class="ah-v-kbd">${esc(row.key)}</span>`;
                b.addEventListener("click", () => runMoreAction(row.id));
                menu.appendChild(b);
            }
        }
    }

    async function copyViewerPrompt() {
        const it = currentViewerItem();
        if (!it) return;
        let m = metaFor(it);
        if (!m.prompt) {
            await fetchDetailsFor(it);
            m = metaFor(it);
        }
        const prompt = m.prompt || "";
        if (!prompt) {
            gtoast("No prompt found for this image.", "error");
            return;
        }
        if (typeof copyToClipboard === "function") await copyToClipboard(prompt);
        else if (navigator.clipboard) await navigator.clipboard.writeText(prompt);
        gtoast("Prompt copied to the clipboard.");
        glog(`Copied prompt for ${it.name}.`);
    }

    function deleteCurrentViewerItem() {
        const it = currentViewerItem();
        if (!it) return;
        const oldIdx = state.vIndex;
        scheduleDelete(it, {
            onUndo: (restored) => {
                if (state.vOpen) {
                    state.vList.splice(Math.min(oldIdx, state.vList.length), 0, restored);
                    state.vIndex = state.vList.indexOf(restored);
                    loadCurrentViewerMedia();
                }
            },
        });
        state.vList = state.vList.filter((x) => x.name !== it.name);
        if (!state.vList.length) {
            closeAhViewer();
            return;
        }
        if (state.vIndex >= state.vList.length) state.vIndex = state.vList.length - 1;
        loadCurrentViewerMedia();
    }

    async function runMoreAction(id) {
        const it = currentViewerItem();
        if (!it) return;
        toggleMoreMenu(false);
        bumpMoreUsage(id);
        glog(`More action '${id}' on ${it.name}.`);

        if (id === "save_ref") {
            const thumb = it.thumb ? `${it.thumb}&v=${it.mtime || 0}` : `${it.url}?v=${it.mtime || 0}`;
            if (typeof openSavedRefModalWith === "function") {
                openSavedRefModalWith({ kind: "output", name: it.name, thumb });
            } else {
                await apiJson("/api/reference-images/from-output", { method: "POST", body: JSON.stringify({ name: it.name }) });
                gtoast(`Saved ${it.name} to references.`);
            }
        } else if (id === "show_folder") {
            try {
                await apiJson("/api/outputs/open-folder", { method: "POST", body: JSON.stringify({ name: it.name }) });
            } catch (err) {
                gtoast(`Could not open folder: ${err && err.message || err}`, "error");
            }
        } else if (id === "rotate") {
            state.vRotation = (state.vRotation + 90) % 360;
            applyViewerTransform();
        } else if (id === "animate") {
            if (isVideo(it.name)) { gtoast("Already a video.", "error"); return; }
            closeAhViewer();
            if (typeof animateImageToVideo === "function") await animateImageToVideo(it.name);
        } else if (id === "ask_ai") {
            openSubpanel("ask");
        } else if (id === "vision") {
            if (isVideo(it.name)) { gtoast("Vision analysis works on images only.", "error"); return; }
            openSubpanel("vision");
        } else if (id === "more_like_this") {
            const det = await fetchDetailsFor(it);
            const sum = (det && det.summary) || {};
            closeAhViewer();
            if (typeof switchView === "function") switchView("chat");
            if (typeof assistantPanelBridge === "function") assistantPanelBridge(true);
            const input = $("assistant-input");
            if (input) {
                input.value = `Generate more variations like "${it.name}". Keep the mood and quality, and vary the pose/framing.${sum.positive ? `\nOriginal prompt: ${sum.positive}` : ""}`;
                input.focus();
            }
            gtoast("Prepared 'More like this' in Create.");
        } else if (id === "set_bg") {
            if (isVideo(it.name)) { gtoast("Videos cannot be backgrounds.", "error"); return; }
            try {
                const resp = await fetch(`${it.url}?v=${it.mtime || 0}`);
                if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
                const blob = await resp.blob();
                if (AH() && typeof AH().setBackgroundFromBlob === "function") {
                    await AH().setBackgroundFromBlob(blob, it.name);
                } else {
                    const up = await fetch("/api/appearance/background?name=" + encodeURIComponent(it.name), {
                        method: "POST",
                        headers: { "Content-Type": "application/octet-stream" },
                        body: blob,
                    });
                    if (!up.ok) throw new Error(`HTTP ${up.status}`);
                    gtoast("Background set");
                }
            } catch (err) {
                gtoast(`Could not set background: ${err && err.message || err}`, "error");
            }
        } else if (id === "rate") {
            openSubpanel("rate");
        } else if (id === "compare_next") {
            openCompareWithNext();
        } else if (id === "save_recipe") {
            if (isVideo(it.name)) { gtoast("Save as recipe works on PNG images.", "error"); return; }
            await importViewerAsRecipe(it);
        } else if (id === "save_copy") {
            if (typeof saveOutputCopy === "function") await saveOutputCopy(it.name);
            else {
                const resp = await fetch("/api/outputs/download", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ name: it.name }),
                });
                const blob = await resp.blob();
                const u = URL.createObjectURL(blob);
                const a = document.createElement("a");
                a.href = u; a.download = it.name; document.body.appendChild(a); a.click(); a.remove();
                URL.revokeObjectURL(u);
            }
        }
    }

    async function importViewerAsRecipe(it) {
        closeAhViewer();
        if ($("recipe-drop")) $("recipe-drop").hidden = true;
        if ($("recipe-preview")) $("recipe-preview").hidden = true;
        if ($("recipe-overlay")) $("recipe-overlay").hidden = false;
        if (typeof showImportMessage === "function") showImportMessage("Reading the image's embedded recipe...", "info");
        try {
            const data = await apiJson("/api/recipes/import-output", {
                method: "POST",
                body: JSON.stringify({ filename: it.name }),
            });
            if (typeof recipeDraft !== "undefined") recipeDraft = data.draft;
            if (typeof showImportImageFromUrl === "function") showImportImageFromUrl(`${it.url}?v=${it.mtime || 0}`);
            if (typeof renderRecipePreview === "function") renderRecipePreview(data.problems || [], []);
            const auto = await apiJson("/api/recipes/autocomplete", {
                method: "POST",
                body: JSON.stringify({ draft: data.draft }),
            });
            if (typeof recipeDraft !== "undefined") recipeDraft = auto.draft || data.draft;
            if (typeof renderRecipePreview === "function") renderRecipePreview(auto.problems || [], auto.auto_notes || []);
        } catch (err) {
            if (typeof showImportMessage === "function") showImportMessage(`Import failed: ${err && err.message || err}`, "error");
            else gtoast(`Recipe import failed: ${err && err.message || err}`, "error");
        }
    }

    function openCompareWithNext() {
        const cmp = $("ah-v-compare");
        const cur = currentViewerItem();
        if (!cmp || !cur || state.vList.length < 2) {
            gtoast("Need at least two images to compare.", "error");
            return;
        }
        const next = state.vList[(state.vIndex + 1) % state.vList.length];
        state.vCompareOpen = true;
        cmp.hidden = false;
        cmp.innerHTML =
            '<div class="ah-v-sub-head"><h3 class="ah-v-sub-title">Compare with next</h3>' +
            '<button type="button" class="ah-v-btn" id="ah-v-cmp-close">Close</button></div>' +
            '<div class="ah-v-cmp-grid">' +
            `<div class="ah-v-cmp-slot"><img src="${cur.url}?v=${cur.mtime || 0}" alt="${esc(cur.name)}"><span class="ah-v-pos">${esc(cur.name)}</span></div>` +
            `<div class="ah-v-cmp-slot"><img src="${next.url}?v=${next.mtime || 0}" alt="${esc(next.name)}"><span class="ah-v-pos">${esc(next.name)}</span></div>` +
            "</div>";
        $("ah-v-cmp-close").addEventListener("click", () => {
            state.vCompareOpen = false;
            cmp.hidden = true;
        });
    }

    function openSubpanel(kind) {
        const box = $("ah-v-subpanel");
        const it = currentViewerItem();
        if (!box || !it) return;
        if (state.vSubpanel === kind) {
            closeSubpanel();
            return;
        }
        state.vSubpanel = kind;
        box.hidden = false;

        if (kind === "rate") {
            const curRating = getRating(it.name);
            const curNote = (it.feedback && it.feedback.note) || "";
            box.innerHTML =
                '<div class="ah-v-sub-head"><h3 class="ah-v-sub-title">Rate &amp; feedback</h3>' +
                '<button type="button" class="ah-v-btn" id="ah-v-sub-x">Close</button></div>' +
                '<div class="ah-v-stars">' +
                [1, 2, 3, 4, 5].map((n) => `<button type="button" class="ah-v-star${curRating === n ? " on" : ""}" data-star="${n}">★ ${n}</button>`).join("") +
                "</div>" +
                `<textarea class="ah-v-textarea" id="ah-v-rate-note" rows="3" placeholder="Optional note for the AI (what worked or what to change)…">${esc(curNote)}</textarea>` +
                '<div class="ah-v-sub-actions">' +
                '<button type="button" class="ah-gal-btn" id="ah-v-rate-clear">Clear rating</button>' +
                '<button type="button" class="ah-gal-btn accent" id="ah-v-rate-save">Save note to AI</button>' +
                "</div>";
            $("ah-v-sub-x").addEventListener("click", closeSubpanel);
            box.querySelectorAll("[data-star]").forEach((b) => b.addEventListener("click", () => {
                const n = Number(b.dataset.star);
                setRating(it.name, n);
                box.querySelectorAll("[data-star]").forEach((x) => x.classList.toggle("on", Number(x.dataset.star) === n));
                syncViewerChrome();
                renderGallery();
            }));
            $("ah-v-rate-clear").addEventListener("click", () => {
                setRating(it.name, 0);
                box.querySelectorAll("[data-star]").forEach((x) => x.classList.remove("on"));
                syncViewerChrome();
                renderGallery();
            });
            $("ah-v-rate-save").addEventListener("click", async () => {
                const note = ($("ah-v-rate-note").value || "").trim();
                try {
                    await apiJson("/api/tracking/feedback", { method: "POST", body: JSON.stringify({ output: it.name, note }) });
                    it.feedback = { note, ts: Math.floor(Date.now() / 1000) };
                    gtoast("Feedback saved for the AI.");
                    closeSubpanel();
                } catch (err) {
                    gtoast(`Could not save feedback: ${err && err.message || err}`, "error");
                }
            });
        } else if (kind === "publish") {
            if (isVideo(it.name)) {
                box.innerHTML =
                    '<div class="ah-v-sub-head"><h3 class="ah-v-sub-title">Publish to Civitai</h3>' +
                    '<button type="button" class="ah-v-btn" id="ah-v-sub-x">Close</button></div>' +
                    '<p style="margin:0;opacity:.82;font-size:14px">Only still PNG images can be published to Civitai right now.</p>';
                $("ah-v-sub-x").addEventListener("click", closeSubpanel);
                return;
            }
            box.innerHTML =
                '<div class="ah-v-sub-head"><h3 class="ah-v-sub-title">Publish to Civitai?</h3>' +
                '<button type="button" class="ah-v-btn" id="ah-v-sub-x">Close</button></div>' +
                `<p style="margin:0;opacity:.84;font-size:13.5px;line-height:1.5">This uploads <strong>${esc(it.name)}</strong> as a public Civitai post with its embedded models and settings.</p>` +
                '<div class="ah-v-sub-actions">' +
                '<button type="button" class="ah-gal-btn" id="ah-v-pub-cancel">Cancel</button>' +
                '<button type="button" class="ah-gal-btn accent" id="ah-v-pub-go">Confirm &amp; publish</button>' +
                "</div>";
            $("ah-v-sub-x").addEventListener("click", closeSubpanel);
            $("ah-v-pub-cancel").addEventListener("click", closeSubpanel);
            $("ah-v-pub-go").addEventListener("click", async () => {
                closeSubpanel();
                if (typeof publishToCivitai === "function") await publishToCivitai(it.name);
                else {
                    gtoast(`Publishing ${it.name} to Civitai…`);
                    try {
                        const res = await apiJson("/api/civitai/publish", { method: "POST", body: JSON.stringify({ name: it.name }) });
                        gtoast(res && res.ok ? `Published on Civitai: ${res.post_url || "done"}` : "Civitai upload failed", res && res.ok ? "success" : "error");
                    } catch (err) {
                        gtoast(`Civitai upload failed: ${err && err.message || err}`, "error");
                    }
                }
            });
        } else if (kind === "ask") {
            box.innerHTML =
                '<div class="ah-v-sub-head"><h3 class="ah-v-sub-title">Ask about this image</h3>' +
                '<button type="button" class="ah-v-btn" id="ah-v-sub-x">Close</button></div>' +
                '<textarea class="ah-v-textarea" id="ah-v-ask-q" rows="3" placeholder="Ask about model choices, lighting, prompt, or what to refine…"></textarea>' +
                `<label class="ah-v-check"><input type="checkbox" id="ah-v-ask-img" ${isVideo(it.name) ? "disabled" : ""}>Include the picture so the AI can look at it</label>` +
                '<div class="ah-v-sub-actions">' +
                '<button type="button" class="ah-gal-btn" id="ah-v-ask-cancel">Cancel</button>' +
                '<button type="button" class="ah-gal-btn accent" id="ah-v-ask-send">Send to AI</button>' +
                "</div>";
            $("ah-v-sub-x").addEventListener("click", closeSubpanel);
            $("ah-v-ask-cancel").addEventListener("click", closeSubpanel);
            $("ah-v-ask-q").focus();
            $("ah-v-ask-send").addEventListener("click", () => sendAhAskAi(it));
        } else if (kind === "vision") {
            if (state.vVisionOutput !== it.name) {
                state.vVisionOutput = it.name;
                state.vVisionHistory = [];
                state.vVisionImage = null;
            }
            box.innerHTML =
                '<div class="ah-v-sub-head"><h3 class="ah-v-sub-title">AI Vision analysis</h3>' +
                '<button type="button" class="ah-v-btn" id="ah-v-sub-x">Close</button></div>' +
                '<div class="ah-v-vision-log" id="ah-v-vision-log"></div>' +
                '<textarea class="ah-v-textarea" id="ah-v-vision-note" rows="2" placeholder="Refine the analysis or ask follow-up…"></textarea>' +
                '<div class="ah-v-sub-actions">' +
                '<button type="button" class="ah-gal-btn accent" id="ah-v-vision-send">Send</button>' +
                "</div>";
            $("ah-v-sub-x").addEventListener("click", closeSubpanel);
            $("ah-v-vision-send").addEventListener("click", () => {
                const t = ($("ah-v-vision-note").value || "").trim();
                if (!t) return;
                $("ah-v-vision-note").value = "";
                runAhVisionTurn(it, t);
            });
            if (!state.vVisionHistory.length) {
                startAhVisionAnalysis(it);
            } else {
                const logEl = $("ah-v-vision-log");
                state.vVisionHistory.forEach((m) => appendVisionMsg(logEl, m.role === "user" ? "You" : "AI", m.content, m.role === "user"));
            }
        }
    }

    function closeSubpanel() {
        state.vSubpanel = "";
        const box = $("ah-v-subpanel");
        if (box) box.hidden = true;
    }

    async function buildRecipeParts(name) {
        try {
            const ep = await apiJson(`/api/tracking/episode/${encodeURIComponent(name)}`);
            return [
                `image: ${ep.output}`,
                `prompt: ${ep.prompt || "(unknown)"}`,
                `model: ${ep.checkpoint || "?"}`,
                `loras: ${(Array.isArray(ep.loras) && ep.loras.length) ? ep.loras.join(", ") : "none"}`,
                `steps: ${ep.steps ?? "?"} | cfg: ${ep.cfg ?? "?"} | sampler: ${ep.sampler || "?"}/${ep.scheduler || "?"} | seed: ${ep.seed ?? "?"}`,
            ];
        } catch {
            return [`image: ${name}`, "(recipe details unavailable)"];
        }
    }

    async function sendAhAskAi(it) {
        const q = ($("ah-v-ask-q").value || "").trim();
        if (!q) { gtoast("Type a question first.", "error"); return; }
        const inc = $("ah-v-ask-img") && !$("ah-v-ask-img").disabled && $("ah-v-ask-img").checked;
        let imageData = null;
        if (inc && typeof downscaleImageToDataUrl === "function") {
            imageData = await downscaleImageToDataUrl(it.url);
        }
        const parts = await buildRecipeParts(it.name);
        const header = "[ASK AI — the user is asking about THIS generated image from the image viewer. Answer the question directly using the recipe details below"
            + (imageData ? " and the ATTACHED PICTURE (you can see it)" : "")
            + ". This is a conversation, NOT a generation request — do not propose a plan unless the user explicitly asks to generate something.]";
        closeAhViewer();
        if (typeof switchView === "function") switchView("chat");
        if (typeof assistantPanelBridge === "function") assistantPanelBridge(true);
        const input = $("assistant-input");
        if (input) input.value = `${header}\n\nUser question: ${q}\n\nImage recipe details:\n${parts.join("\n")}`;
        if (typeof sendAssistantMessageBridge === "function") {
            if (typeof pendingAssistantImageData !== "undefined") pendingAssistantImageData = imageData;
            sendAssistantMessageBridge();
            if (typeof pendingAssistantImageData !== "undefined") pendingAssistantImageData = null;
        }
    }

    function appendVisionMsg(container, who, text, isUser) {
        if (!container) return null;
        const d = document.createElement("div");
        d.className = "ah-v-vision-msg" + (isUser ? " user" : "");
        d.textContent = text;
        container.appendChild(d);
        container.scrollTop = container.scrollHeight;
        return d;
    }

    async function startAhVisionAnalysis(it) {
        const logEl = $("ah-v-vision-log");
        if (logEl) appendVisionMsg(logEl, "AI", "Preparing image for AI Vision…", false);
        const imageData = typeof downscaleImageToDataUrl === "function" ? await downscaleImageToDataUrl(it.url) : "";
        if (!imageData) {
            if (logEl) logEl.lastElementChild.textContent = "Could not prepare the image for Vision analysis.";
            return;
        }
        state.vVisionImage = imageData;
        const parts = await buildRecipeParts(it.name);
        if (logEl) logEl.replaceChildren();
        const prompt = `[ANALYZE WITH AI VISION — perform the visual analysis on the attached picture. Image recipe details:\n${parts.join("\n")}]\n\nAnalyze this image against my visual taste profile.`;
        await runAhVisionTurn(it, prompt, "Analyzing image…");
    }

    async function runAhVisionTurn(it, text, displayUser) {
        if (state.vVisionBusy) return;
        const logEl = $("ah-v-vision-log");
        if (!logEl) return;
        state.vVisionBusy = true;
        appendVisionMsg(logEl, "You", displayUser || text, true);
        const aiEl = appendVisionMsg(logEl, "AI", "Analyzing…", false);
        try {
            const resp = await fetch("/api/assistant/chat/stream", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    message: text,
                    history: state.vVisionHistory.slice(),
                    conversation_id: (typeof state !== "undefined" && window.state && window.state.conversationId) || undefined,
                    ...(state.vVisionImage ? { image_data: state.vVisionImage } : {}),
                }),
            });
            if (!resp.ok || !resp.body) throw new Error(`HTTP ${resp.status}`);
            const reader = resp.body.getReader();
            const decoder = new TextDecoder();
            let buf = "", reply = "";
            while (true) {
                const { value, done } = await reader.read();
                if (done) break;
                buf += decoder.decode(value, { stream: true });
                let idx;
                while ((idx = buf.indexOf("\n\n")) !== -1) {
                    const chunk = buf.slice(0, idx);
                    buf = buf.slice(idx + 2);
                    const line = chunk.split("\n").find((l) => l.startsWith("data:"));
                    if (!line) continue;
                    let evt;
                    try { evt = JSON.parse(line.slice(5).trim()); } catch { continue; }
                    if (evt.type === "content") {
                        reply += evt.delta || "";
                        aiEl.textContent = typeof stripFencedBlocks === "function" ? stripFencedBlocks(reply) : reply;
                        logEl.scrollTop = logEl.scrollHeight;
                    } else if (evt.type === "done") {
                        reply = typeof evt.reply === "string" ? evt.reply : reply;
                    } else if (evt.type === "error") {
                        throw new Error(evt.message || "Assistant error");
                    }
                }
            }
            const clean = typeof stripFencedBlocks === "function" ? stripFencedBlocks(reply) : reply;
            aiEl.textContent = clean || "(no analysis returned)";
            state.vVisionHistory.push({ role: "user", content: text });
            state.vVisionHistory.push({ role: "assistant", content: reply });
        } catch (err) {
            aiEl.textContent = `Vision analysis failed: ${err && err.message || err}`;
        } finally {
            state.vVisionBusy = false;
        }
    }

    // --------------------------------------------------- FULL-SCREEN QUICK REVIEW
    function buildQuickReviewDom() {
        if ($("ah-quick-review")) return;
        const qr = document.createElement("div");
        qr.id = "ah-quick-review";
        qr.setAttribute("role", "dialog");
        qr.setAttribute("aria-label", "Quick review");
        qr.hidden = true;
        qr.innerHTML =
            '<div class="ah-qr-top">' +
            '<span class="ah-qr-title" id="ah-qr-title">Quick review</span>' +
            '<span class="ah-qr-stats" id="ah-qr-stats">0 of 0</span>' +
            '<button type="button" class="ah-v-btn" id="ah-qr-done" style="border:1px solid rgba(255,214,200,.25)">Done <span class="ah-v-kbd">Esc</span></button>' +
            "</div>" +
            '<div class="ah-qr-stage">' +
            '<img class="ah-qr-media" id="ah-qr-img" alt="Image under review">' +
            '<video class="ah-qr-media" id="ah-qr-video" muted loop controls hidden></video>' +
            "</div>" +
            '<div class="ah-qr-actions">' +
            '<button type="button" class="ah-qr-pill del" id="ah-qr-del">Delete <span class="ah-v-kbd" style="color:inherit">D</span></button>' +
            '<button type="button" class="ah-qr-pill keep" id="ah-qr-keep">Keep <span class="ah-v-kbd" style="color:inherit">→</span></button>' +
            '<button type="button" class="ah-qr-pill fav" id="ah-qr-fav">Favorite <span class="ah-v-kbd" style="color:inherit;border-color:currentColor">F</span></button>' +
            "</div>" +
            '<span class="ah-qr-hint">← back · 1–5 rate · P publish · Z undo last</span>';
        document.body.appendChild(qr);

        $("ah-qr-done").addEventListener("click", closeQuickReview);
        $("ah-qr-del").addEventListener("click", () => qrAct("del"));
        $("ah-qr-keep").addEventListener("click", () => qrAct("keep"));
        $("ah-qr-fav").addEventListener("click", () => qrAct("fav"));
    }

    async function openQuickReview(label) {
        if (!isAhOn()) return;
        buildQuickReviewDom();
        if (!state.loadedOnce) await refreshData(false);
        const list = filteredItems();
        if (!list.length) {
            gtoast("No images to review here.", "error");
            return;
        }
        const tabObj = TABS.find((t) => t.id === state.tab);
        state.qrList = list.slice();
        state.qrIndex = 0;
        state.qrLabel = label || (state.query ? `Search: ${state.query}` : (tabObj ? tabObj.label : "All"));
        state.qrKept = 0;
        state.qrLoved = 0;
        state.qrDeleted = 0;
        state.qrHistory = [];
        state.qrOpen = true;
        $("ah-quick-review").hidden = false;
        renderQuickReview();
        glog(`Started Quick Review (${state.qrList.length} item(s), "${state.qrLabel}").`);
    }

    function closeQuickReview() {
        if (!state.qrOpen) return;
        state.qrOpen = false;
        const qr = $("ah-quick-review");
        if (qr) qr.hidden = true;
        const vid = $("ah-qr-video");
        if (vid && !vid.paused) vid.pause();
        glog(`Closed Quick Review (${state.qrKept} kept, ${state.qrLoved} loved, ${state.qrDeleted} deleted).`);
    }

    function renderQuickReview() {
        if (!state.qrOpen) return;
        const title = $("ah-qr-title");
        const stats = $("ah-qr-stats");
        if (title) title.textContent = `Quick review · ${state.qrLabel}`;
        if (!state.qrList.length || state.qrIndex >= state.qrList.length) {
            if (stats) stats.textContent = `Done · ${state.qrKept} kept · ${state.qrLoved} loved · ${state.qrDeleted} deleted`;
            gtoast(`Quick review finished (${state.qrKept} kept, ${state.qrLoved} loved, ${state.qrDeleted} deleted).`);
            closeQuickReview();
            return;
        }
        const it = state.qrList[state.qrIndex];
        const r = getRating(it.name);
        if (stats) {
            const rateTxt = r > 0 ? ` · ★ ${r}` : "";
            stats.textContent = `${state.qrIndex + 1} of ${state.qrList.length}${rateTxt} · ${state.qrKept} kept · ${state.qrLoved} loved · ${state.qrDeleted} deleted`;
        }
        const img = $("ah-qr-img");
        const vid = $("ah-qr-video");
        const bustUrl = `${it.url}?v=${it.mtime || 0}`;
        const vidMode = isVideo(it.name);
        img.hidden = vidMode;
        vid.hidden = !vidMode;
        if (vidMode) {
            img.removeAttribute("src");
            vid.src = bustUrl;
        } else {
            if (!vid.paused) vid.pause();
            vid.removeAttribute("src");
            img.removeAttribute("src");
            img.alt = it.name;
            const prev = it.thumb ? `${it.thumb}&size=${VIEWER_PREVIEW_SIZE}&v=${it.mtime || 0}` : bustUrl;
            let tried = false;
            img.onerror = () => { if (!tried) { tried = true; img.src = bustUrl; } };
            img.src = prev;
            const full = new Image();
            full.decoding = "async";
            full.onload = () => {
                if (state.qrOpen && state.qrList[state.qrIndex] === it) {
                    img.onerror = null;
                    img.src = full.src;
                }
            };
            full.src = bustUrl;
        }
    }

    async function qrAct(type) {
        if (!state.qrOpen || state.qrIndex >= state.qrList.length) return;
        const it = state.qrList[state.qrIndex];
        if (type === "keep") {
            state.qrKept += 1;
            state.qrHistory.push({ type: "keep", index: state.qrIndex, item: it });
            state.qrIndex += 1;
        } else if (type === "fav") {
            const prevFav = state.favorites.has(it.name);
            state.qrLoved += 1;
            state.qrHistory.push({ type: "fav", index: state.qrIndex, item: it, prevFav });
            state.qrIndex += 1;
            await ensureFavorite(it.name, true);
        } else if (type === "del") {
            state.qrDeleted += 1;
            state.qrHistory.push({ type: "del", index: state.qrIndex, item: it });
            scheduleDelete(it);
            state.qrIndex += 1;
        }
        renderQuickReview();
    }

    async function qrUndoLast() {
        if (!state.qrOpen || !state.qrHistory.length) return;
        const last = state.qrHistory.pop();
        if (last.type === "keep") state.qrKept = Math.max(0, state.qrKept - 1);
        else if (last.type === "fav") {
            state.qrLoved = Math.max(0, state.qrLoved - 1);
            await ensureFavorite(last.item.name, last.prevFav);
        } else if (last.type === "del") {
            state.qrDeleted = Math.max(0, state.qrDeleted - 1);
            undoDelete(last.item.name);
        }
        state.qrIndex = last.index;
        renderQuickReview();
    }

    // ------------------------------------------- BATCH CIVITAI PUBLISH MODAL
    function buildBatchPublishDom() {
        if ($("ah-batch-pub-modal")) return;
        const m = document.createElement("div");
        m.id = "ah-batch-pub-modal";
        m.setAttribute("role", "dialog");
        m.setAttribute("aria-label", "Batch publish to Civitai");
        m.hidden = true;
        m.innerHTML =
            '<div class="ah-bp-dialog">' +
            '<h2 class="ah-bp-title" id="ah-bp-title">Publish to Civitai</h2>' +
            '<div id="ah-bp-desc" style="font-size:13.5px;color:var(--dim);line-height:1.5"></div>' +
            '<div class="ah-bp-thumbs" id="ah-bp-thumbs"></div>' +
            '<div class="ah-bp-progress" id="ah-bp-progress" hidden></div>' +
            '<div class="ah-bp-actions">' +
            '<button type="button" class="ah-gal-btn" id="ah-bp-cancel">Cancel</button>' +
            '<button type="button" class="ah-gal-btn accent" id="ah-bp-confirm">Confirm &amp; publish</button>' +
            "</div>" +
            "</div>";
        document.body.appendChild(m);
        m.addEventListener("click", (e) => { if (e.target === m && !state.bpRunning) closeBatchPublishModal(); });
        $("ah-bp-cancel").addEventListener("click", closeBatchPublishModal);
        $("ah-bp-confirm").addEventListener("click", runBatchPublish);
    }

    function openBatchPublishModal() {
        buildBatchPublishDom();
        const chosen = state.items.filter((it) => state.selected.has(it.name) && !state.pendingDeletes.has(it.name));
        if (!chosen.length) { gtoast("Select at least one image first.", "error"); return; }
        state.bpItems = chosen;
        state.bpOpen = true;
        state.bpRunning = false;
        const pngs = chosen.filter((it) => /\.png$/i.test(it.name));
        const skipped = chosen.length - pngs.length;
        $("ah-bp-title").textContent = `Publish ${pngs.length} image${pngs.length === 1 ? "" : "s"} to Civitai?`;
        $("ah-bp-desc").textContent =
            `Each PNG will be uploaded as a public Civitai post with its embedded models and settings.` +
            (skipped > 0 ? ` (${skipped} non-PNG file${skipped === 1 ? "" : "s"} will be skipped.)` : "");
        const thumbs = $("ah-bp-thumbs");
        thumbs.hidden = false;
        thumbs.innerHTML = pngs.map((it) => {
            const u = it.thumb ? `${it.thumb}&v=${it.mtime || 0}` : `${it.url}?v=${it.mtime || 0}`;
            return `<div class="ah-bp-thumb"><img src="${u}" alt="${esc(it.name)}"></div>`;
        }).join("");
        const prog = $("ah-bp-progress");
        prog.hidden = true;
        prog.innerHTML = "";
        const confirmBtn = $("ah-bp-confirm");
        confirmBtn.hidden = false;
        confirmBtn.disabled = pngs.length === 0;
        $("ah-bp-cancel").disabled = false;
        $("ah-bp-cancel").textContent = "Cancel";
        $("ah-batch-pub-modal").hidden = false;
    }

    function closeBatchPublishModal() {
        if (state.bpRunning) return;
        state.bpOpen = false;
        const m = $("ah-batch-pub-modal");
        if (m) m.hidden = true;
    }

    async function runBatchPublish() {
        const pngs = state.bpItems.filter((it) => /\.png$/i.test(it.name));
        if (!pngs.length || state.bpRunning) return;
        state.bpRunning = true;
        const confirmBtn = $("ah-bp-confirm");
        const cancelBtn = $("ah-bp-cancel");
        confirmBtn.disabled = true;
        cancelBtn.disabled = true;
        const prog = $("ah-bp-progress");
        prog.hidden = false;
        prog.innerHTML = pngs.map((it, idx) =>
            `<div class="ah-bp-row" id="ah-bp-row-${idx}"><span class="ah-bp-row-name">${esc(it.name)}</span><span class="ah-bp-row-status">Queued</span></div>`
        ).join("");

        let okCount = 0;
        for (let i = 0; i < pngs.length; i += 1) {
            const it = pngs[i];
            const stEl = document.querySelector(`#ah-bp-row-${i} .ah-bp-row-status`);
            if (stEl) stEl.textContent = "Publishing…";
            try {
                const res = await apiJson("/api/civitai/publish", {
                    method: "POST",
                    body: JSON.stringify({ name: it.name }),
                });
                if (res && res.ok) {
                    okCount += 1;
                    if (stEl) { stEl.textContent = "Published ✓"; stEl.classList.add("ok"); }
                } else {
                    if (stEl) { stEl.textContent = (res && res.error) || "Failed"; stEl.classList.add("err"); }
                }
            } catch (err) {
                if (stEl) { stEl.textContent = err && err.message || "Error"; stEl.classList.add("err"); }
            }
        }
        state.bpRunning = false;
        cancelBtn.disabled = false;
        cancelBtn.textContent = "Done";
        confirmBtn.hidden = true;
        glog(`Batch Civitai publish finished: ${okCount}/${pngs.length} published.`);
        gtoast(`Batch publish finished: ${okCount} of ${pngs.length} published.`, okCount === pngs.length ? "success" : "error");
    }

    // --------------------------------------------------- KEYBOARD SHORTCUTS
    function onKeyDown(e) {
        if (!isAhOn()) return;
        const cmdEl = $("ah-cmd");
        if (cmdEl && !cmdEl.hidden) return;
        const k = e.key;
        const typing = isTypingTarget(e.target);

        if (state.bpOpen) {
            if (k === "Escape" && !state.bpRunning) { e.preventDefault(); closeBatchPublishModal(); }
            return;
        }

        if (state.qrOpen) {
            if (k === "Escape") { e.preventDefault(); e.stopImmediatePropagation(); closeQuickReview(); return; }
            if (typing) return;
            const kl = String(k).toLowerCase();
            if (k === "ArrowRight" || kl === "k") { e.preventDefault(); qrAct("keep"); }
            else if (k === "ArrowLeft") { e.preventDefault(); if (state.qrIndex > 0) { state.qrIndex -= 1; renderQuickReview(); } }
            else if (kl === "f") { e.preventDefault(); qrAct("fav"); }
            else if (kl === "d") { e.preventDefault(); qrAct("del"); }
            else if (kl === "z") { e.preventDefault(); qrUndoLast(); }
            else if (kl === "p") {
                e.preventDefault();
                const it = state.qrList[state.qrIndex];
                if (it) {
                    closeQuickReview();
                    openAhViewer(state.qrList, state.qrIndex);
                    openSubpanel("publish");
                }
            } else if (/^[1-5]$/.test(k)) {
                e.preventDefault();
                const it = state.qrList[state.qrIndex];
                if (it) { setRating(it.name, Number(k)); renderQuickReview(); }
            }
            return;
        }

        if (state.vOpen) {
            if (k === "Escape") {
                e.preventDefault(); e.stopImmediatePropagation();
                if (state.vCompareOpen) { state.vCompareOpen = false; $("ah-v-compare").hidden = true; return; }
                if (state.vSubpanel) { closeSubpanel(); return; }
                if (state.vMoreOpen) { toggleMoreMenu(false); return; }
                closeAhViewer();
                return;
            }
            if (typing) return;
            if ((e.ctrlKey || e.metaKey) && String(k).toLowerCase() === "s") {
                e.preventDefault(); runMoreAction("save_copy"); return;
            }
            if (e.ctrlKey || e.metaKey || e.altKey) return;
            const kl = String(k).toLowerCase();
            if (k === "ArrowLeft") { e.preventDefault(); stepAhViewer(-1); }
            else if (k === "ArrowRight") { e.preventDefault(); stepAhViewer(1); }
            else if (kl === "f") { e.preventDefault(); $("ah-v-fav").click(); }
            else if (kl === "c") { e.preventDefault(); copyViewerPrompt(); }
            else if (kl === "p") { e.preventDefault(); openSubpanel("publish"); }
            else if (k === "Delete") { e.preventDefault(); deleteCurrentViewerItem(); }
            else if (kl === "m") { e.preventDefault(); toggleMoreMenu(); }
            else if (kl === "b") { e.preventDefault(); runMoreAction("set_bg"); }
            else if (kl === "s" && e.shiftKey) { e.preventDefault(); runMoreAction("save_recipe"); }
            else if (kl === "s") { e.preventDefault(); runMoreAction("save_ref"); }
            else if (kl === "e") { e.preventDefault(); runMoreAction("show_folder"); }
            else if (kl === "r") { e.preventDefault(); runMoreAction("rotate"); }
            else if (kl === "v") { e.preventDefault(); runMoreAction("animate"); }
            else if (kl === "a" && e.shiftKey) { e.preventDefault(); runMoreAction("vision"); }
            else if (kl === "a") { e.preventDefault(); runMoreAction("ask_ai"); }
            else if (kl === "x") { e.preventDefault(); runMoreAction("more_like_this"); }
            else if (kl === "k") { e.preventDefault(); runMoreAction("compare_next"); }
            else if (/^[1-5]$/.test(k)) {
                e.preventDefault();
                const it = currentViewerItem();
                if (it) { setRating(it.name, Number(k)); syncViewerChrome(); renderGallery(); }
            }
            return;
        }

        // Global shortcut R for Quick Review when in Gallery or Create and not typing
        if (!typing && !e.ctrlKey && !e.metaKey && !e.altKey && String(k).toLowerCase() === "r") {
            const cmd = $("ah-cmd");
            if (cmd && !cmd.hidden) return;
            const active = document.querySelector(".views .view.active");
            const vname = active ? active.dataset.view : "";
            if (vname === "gallery" || vname === "chat") {
                const anyOpenModal = document.querySelector(".feedback-overlay:not([hidden]), .experiment-overlay:not([hidden]), #recipe-overlay:not([hidden])");
                if (!anyOpenModal) {
                    e.preventDefault();
                    openQuickReview();
                }
            }
        }
    }

    // --------------------------------------------------------- app integration
    function hookExistingApp() {
        // Intercept openViewer in After Hours mode so clicking any image in Chat/Experiments opens #ah-viewer
        if (typeof window.openViewer === "function" && !window.__ahOrigOpenViewer) {
            const orig = window.openViewer;
            window.__ahOrigOpenViewer = orig;
            window.openViewer = function (index, opts) {
                if (!isAhOn()) return orig.apply(this, arguments);
                const list = (typeof galleryItems !== "undefined" && Array.isArray(galleryItems) && galleryItems.length)
                    ? galleryItems
                    : state.items;
                if (!list.length) return orig.apply(this, arguments);
                openAhViewer(list, index, opts || {});
            };
        }

        if (typeof window.refreshGallery === "function" && !window.__ahOrigRefreshGallery) {
            const origRef = window.refreshGallery;
            window.__ahOrigRefreshGallery = origRef;
            window.refreshGallery = async function () {
                const res = await origRef.apply(this, arguments);
                if (isAhOn()) refreshData(false);
                return res;
            };
        }

        // Sync when view switches to gallery or look toggles
        const views = $("views");
        if (views) {
            new MutationObserver(() => {
                if (!isAhOn()) return;
                const gv = $("view-gallery");
                if (gv && gv.classList.contains("active")) {
                    buildGalleryShell();
                    refreshData(!state.loadedOnce);
                }
            }).observe(views, { subtree: true, attributes: true, attributeFilter: ["class"] });
        }

        window.addEventListener("ah-look", (ev) => {
            const on = !!(ev && ev.detail && ev.detail.on);
            if (!on) {
                closeAhViewer();
                closeQuickReview();
                closeBatchPublishModal();
            } else {
                const gv = $("view-gallery");
                if (gv && gv.classList.contains("active")) {
                    buildGalleryShell();
                    refreshData(false);
                }
            }
        });

        window.addEventListener("ah-open-review", (ev) => {
            openQuickReview(ev && ev.detail && ev.detail.label);
        });

        // Register Quick Review in the AH command bar
        if (AH() && typeof AH().addSource === "function") {
            AH().addSource(() => [{
                group: "Go to",
                label: "Quick review (Gallery)",
                hint: "R",
                kw: "quick review triage gallery favorite keep delete",
                run: () => openQuickReview(),
            }]);
        }
    }

    function init() {
        buildGalleryShell();
        hookExistingApp();
        window.addEventListener("keydown", onKeyDown, true);
        const gv = $("view-gallery");
        if (isAhOn() && gv && gv.classList.contains("active")) {
            refreshData(false);
        }
        glog("After Hours Gallery, Viewer & Quick Review ready.");
    }

    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
    else init();
})();

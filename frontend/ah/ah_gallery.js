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
            if (typeof log === "function") log("[AH Gallery] " + msg, level || "info");
            else console.log("[AH Gallery] " + msg);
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
        x: '<svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg>',
        full: '<svg viewBox="0 0 24 24"><path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/></svg>',
        fullExit: '<svg viewBox="0 0 24 24"><path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5"/></svg>',
        info: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/></svg>',
        edit: '<svg viewBox="0 0 24 24"><path d="M4 20h4L19 9l-4-4L4 16v4z"/><path d="M13.5 6.5l4 4"/></svg>',
        tag: '<svg viewBox="0 0 24 24"><path d="M3 12V4h8l10 10-8 8L3 12z"/><circle cx="7.5" cy="8.5" r="1.2"/></svg>',
        attach: '<svg viewBox="0 0 24 24"><path d="M21 11l-8.5 8.5a5 5 0 01-7-7L14 4a3.3 3.3 0 014.7 4.7L10.2 17.2a1.7 1.7 0 01-2.4-2.4L15 7.6"/></svg>',
        user: '<svg viewBox="0 0 24 24"><circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0116 0"/></svg>',
        brain: '<svg viewBox="0 0 24 24"><path d="M12 4.5a2.5 2.5 0 00-5 .3 3 3 0 00-1.5 5.3A3 3 0 007 15.6a2.5 2.5 0 005 2.4V4.5zM12 4.5a2.5 2.5 0 015 .3 3 3 0 011.5 5.3 3 3 0 01-1.5 5.5 2.5 2.5 0 01-5 2.4"/></svg>',
        compare: '<svg viewBox="0 0 24 24"><rect x="3" y="5" width="8" height="14" rx="1.5"/><rect x="13" y="5" width="8" height="14" rx="1.5"/></svg>',
        rows: '<svg viewBox="0 0 24 24"><path d="M4 6h16M4 12h16M4 18h16"/></svg>',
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
    const LOAD_STEP = 48;   // infinite scroll: each automatic load adds this many pictures
    const VIEWER_PREVIEW_SIZE = 1280;
    const STORAGE_RATINGS = "ahImageRatings";
    const STORAGE_RATINGS_BACKUP = "ahImageRatings_backup5";
    const STORAGE_RATINGS_SCALE = "ahRatingsScale";
    const STORAGE_MORE_USAGE = "ahMoreUsage";

    // ONE 10-STAR SCORE (2026-12-29): older saves are 1-5. Keep the raw old value as a backup, then double
    // every score once. Always computed from the backup, so an interrupted run can never double twice.
    function migrateRatings() {
        try {
            if (localStorage.getItem(STORAGE_RATINGS_SCALE) === "10") return true;
            let old = localStorage.getItem(STORAGE_RATINGS_BACKUP);
            if (old === null) {
                old = localStorage.getItem(STORAGE_RATINGS);
                if (old !== null) localStorage.setItem(STORAGE_RATINGS_BACKUP, old);
            }
            if (old !== null) {
                let map = null;
                try { map = JSON.parse(old); } catch (e) { map = null; }
                const out = {};
                if (map && typeof map === "object" && !Array.isArray(map)) {
                    Object.keys(map).forEach((k) => {
                        const v = Math.round(Number(map[k]));
                        if (v >= 1) out[k] = Math.min(5, v) * 2;
                    });
                } else {
                    glog(`Ratings migration: the saved value was unreadable; it is kept in ${STORAGE_RATINGS_BACKUP}.`, "warn");
                }
                localStorage.setItem(STORAGE_RATINGS, JSON.stringify(out));
                glog(`Ratings migration: ${Object.keys(out).length} score(s) doubled to the 10-star scale.`);
            }
            localStorage.setItem(STORAGE_RATINGS_SCALE, "10");
            return true;
        } catch (e) {
            glog(`Ratings migration failed (${e && e.message || e}); ratings stay hidden and unsaved until it succeeds.`, "error");
            return false;
        }
    }
    let ratingsReady = migrateRatings();

    const state = {
        items: [],
        favorites: new Set(),
        expKeys: new Map(),        // "date|name" -> { group_id, image_id, role } (date+name, never name alone)
        trackingByFile: new Map(), // "date|name" -> tracking record
        trackingByName: new Map(), // name -> record, used only when the name is unique in the library
        nameCounts: new Map(),     // name -> how many day folders hold that name
        collections: [],           // [{ id, name, items: ["date|name"] }]
        tags: loadJsonMap("ahImageTags"),
        recipeNames: new Map(),
        characterNames: [],
        detailsByFile: new Map(),
        ratings: ratingsReady ? loadJsonMap(STORAGE_RATINGS) : {},
        moreUsage: loadJsonMap(STORAGE_MORE_USAGE),
        tab: "all",
        session: null,             // set only by crdGalleryShowSession; dropped on leaving the Gallery
        query: "",
        groupBy: "session",
        renderLimit: PAGE_SIZE,
        selecting: false,
        selected: new Set(),
        loading: false,
        loadedOnce: false,
        pendingDeletes: new Map(), // "date|name" -> { item, timer, group }
        undoLastName: "",
        lastClickedKey: "",        // for shift-click range select
        colSets: new Map(),        // collection id -> Set of "date|name"
        renderOrder: [],           // items in the order they are drawn (range select)
        visList: [],               // the filtered list the viewer pages through
        hoverBar: null,
        hoverTile: null,
        hoverItem: null,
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
        vDetailsOpen: false,
        vFull: false,
        vFullDetails: false, // Details panel asked for while in full screen
        vFullOwn: false, // full screen was turned on by the viewer itself
        vStripHidden: false,
        vExp: null,      // name -> experiment result, only when opened from an experiment
        vExpApi: null,   // score / note store brought by the opening page
        usageServer: {},
        usageLoaded: false,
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

    // An output is identified by "date|name": the same file name can exist in two day folders.
    function K(it) { return `${(it && it.date) || ""}|${(it && it.name) || ""}`; }
    function itemByKey(key) {
        const i = key.indexOf("|");
        const date = key.slice(0, i), name = key.slice(i + 1);
        return state.items.find((x) => x.name === name && (x.date || "") === date) || null;
    }
    function refOf(it) { return { date: it.date || "", name: it.name }; }

    // Ratings are saved under "date|name" (0-10); older saves under the bare name are still read.
    function sameNameItems(name) {
        const list = state.items.length ? state.items
            : ((typeof galleryItems !== "undefined" && Array.isArray(galleryItems)) ? galleryItems : []);
        return list.filter((x) => x && x.name === name);
    }
    function nameCount(name) { return state.nameCounts.get(name) || sameNameItems(name).length; }
    function ratingKey(it) {
        if (it.date) return K(it);
        const same = sameNameItems(it.name);
        if (same.length === 1) return K(same[0]);
        const saved = Object.keys(state.ratings).filter((k) => k.endsWith(`|${it.name}`));
        return saved.length === 1 ? saved[0] : K(it);
    }
    function getRating(x) {
        const it = typeof x === "string" ? { name: x, date: "" } : x;
        if (!it || !it.name) return 0;
        const single = !(nameCount(it.name) > 1);
        const v = Number(state.ratings[ratingKey(it)] || (single ? state.ratings[`|${it.name}`] || state.ratings[it.name] : 0) || 0);
        return v >= 1 && v <= 10 ? v : 0;
    }
    function setRating(x, stars) {
        const it = typeof x === "string" ? { name: x, date: "" } : x;
        if (!it || !it.name) return;
        if (!ratingsReady) {
            ratingsReady = migrateRatings();
            if (!ratingsReady) { gtoast("Could not save the rating (browser storage problem).", "error"); return; }
            state.ratings = loadJsonMap(STORAGE_RATINGS);
        }
        const n = Math.max(0, Math.min(10, Math.round(Number(stars) || 0)));
        const key = ratingKey(it);
        if (n === 0) {
            delete state.ratings[key];
            if (!(nameCount(it.name) > 1)) { delete state.ratings[it.name]; delete state.ratings[`|${it.name}`]; }
        } else state.ratings[key] = n;
        saveJsonMap(STORAGE_RATINGS, state.ratings);
        glog(`Rated ${key}: ${n}/10.`);
        window.dispatchEvent(new CustomEvent("ah-ratings-changed", { detail: { name: it.name, date: it.date || "", rating: n } }));
    }
    // Pressing the score an item already has clears it.
    function toggleRating(it, n) { setRating(it, getRating(it) === n ? 0 : n); }
    function starsHtml(r) {
        let h = '<div class="ah-stars10" role="group" aria-label="Rating out of 10">';
        for (let n = 1; n <= 10; n += 1) {
            h += `<button type="button" class="ah-s10${n <= r ? " on" : ""}" data-star="${n}" aria-label="${n} of 10" aria-pressed="${n === r}">\u2605</button>`;
        }
        return h + `<span class="ah-s10-val">${r ? `${r}/10` : "\u2013/10"}</span></div>`;
    }
    function paintStars(box, r) {
        if (!box) return;
        box.querySelectorAll(".ah-s10").forEach((b) => {
            b.classList.toggle("on", Number(b.dataset.star) <= r);
            b.setAttribute("aria-pressed", Number(b.dataset.star) === r ? "true" : "false");
        });
        const val = box.querySelector(".ah-s10-val");
        if (val) val.textContent = r ? `${r}/10` : "\u2013/10";
    }
    function tagsOf(it) { return Array.isArray(state.tags[K(it)]) ? state.tags[K(it)] : []; }

    // --------------------------------------------------------- metadata helpers
    function metaFor(item) {
        if (!item) return {};
        const name = item.name;
        const key = K(item);
        const det = detailsRowFor(key);
        const tr = state.trackingByFile.get(key) || (state.nameCounts.get(name) > 1 ? null : state.trackingByName.get(name)) || {};
        const sum = (det && det.summary) || {};
        const prompt = sum.positive || (det && det.details && det.details.prompts && det.details.prompts.positive) || tr.prompt || item.post_title || "";
        const model = sum.checkpoint || tr.checkpoint || "";
        const recipeId = tr.recipe_id || "";
        const recipe = state.recipeNames.get(recipeId) || tr.workflow || "";
        const seed = sum.seed != null ? String(sum.seed) : (tr.seed != null ? String(tr.seed) : "");
        const expInfo = state.expKeys.get(key);
        const expGroup = (expInfo && expInfo.group_id) || (sum.experiment && sum.experiment.group && sum.experiment.group) || "";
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

    // ------------------------------------------------------------- one session's files (three-dots menu)
    const DAY_RE = /^\d{4}-\d{2}-\d{2}$/;

    function addSessionFile(f, date, name) {
        if (!name) return;
        if (date) { f.dated.add(`${date}|${name}`); f.datedNames.add(name); }
        else f.bare.add(name);
    }

    function addSessionUrl(f, url) {
        try {
            const u = new URL(String(url || ""), location.origin);
            if (!/^https?:$/.test(u.protocol)) return;
            const name = u.searchParams.get("name");
            if (name) { addSessionFile(f, u.searchParams.get("date") || "", name); return; }
            const p = u.pathname.split("/").filter(Boolean).map(decodeURIComponent);
            if (p.length >= 2) addSessionFile(f, DAY_RE.test(p[p.length - 2]) ? p[p.length - 2] : "", p[p.length - 1]);
        } catch { /* not a picture address */ }
    }

    // A name known with its day matches that day only; a name known without one matches any day.
    function inSession(f, it) {
        return (it.pieces || [it]).some((p) => f.dated.has(K(p)) || (f.bare.has(p.name) && !f.datedNames.has(p.name)));
    }

    // "job:" keys carry no file name, and the thumbs cover only a few files: the saved session
    // (and, for a job that saved several files, the queue) says which files the keys mean.
    async function resolveSessionFiles(f, keys) {
        const sid = encodeURIComponent(f.id);
        const hasJobs = keys.some((k) => k.startsWith("job:"));
        const [ses, queue] = await Promise.allSettled([
            apiJson(`/api/sessions/${sid}`),
            hasJobs ? apiJson(`/api/queue?session_id=${sid}`) : Promise.resolve(null),
        ]);
        const s = ses.status === "fulfilled" && ses.value && ses.value.session;
        if (s) {
            for (const r of (s.outputs || [])) if (r && r.kind !== "pod") addSessionFile(f, r.date || "", r.name || "");
            for (const u of [...(s.thumbs || []), ...(s.added_thumbs || [])]) addSessionUrl(f, u);
        } else {
            glog(`Could not read session ${f.id}; showing only the files its keys and thumbnails name.`, "warn");
        }
        const mine = new Set(keys);
        const jobs = queue.status === "fulfilled" && queue.value && queue.value.jobs;
        for (const j of (jobs || [])) {
            if (!mine.has("job:" + j.job_id)) continue;
            for (const raw of (j.output_files || [])) {
                const p = String(raw).replace(/\\/g, "/").split("/");
                const name = p.pop();
                addSessionFile(f, DAY_RE.test(p[p.length - 1] || "") ? p[p.length - 1] : "", name);
            }
        }
        f.pending = false;
        if (state.session !== f) return;
        renderGallery();
        // Count only against the list loaded after the filter was set: wait for a load still in flight (it never rejects).
        for (let i = 0; i < 3 && _refreshPromise; i++) await _refreshPromise.catch(() => {});
        const n = state.items.filter((it) => inSession(f, it)).length;
        const failed = state.loadError ? ` The gallery list failed to load (${state.loadError}), so the count uses what was already loaded.` : "";
        glog(`Session filter "${f.title}": ${keys.length} saved key(s), ${n} of ${state.items.length} gallery item(s) match.${failed}`);
    }

    function showSession(o) {
        if (!o || !o.id || !isAhOn()) return;
        const keys = (o.keys || []).map(String);
        const f = { id: String(o.id), title: String(o.title || "New session"), dated: new Set(), datedNames: new Set(), bare: new Set(), pending: true };
        for (const k of keys) if (k.startsWith("img:")) addSessionFile(f, "", k.slice(4));
        for (const u of (o.thumbs || [])) addSessionUrl(f, u);
        state.session = f;
        state.tab = "all";
        state.query = "";
        state.renderLimit = PAGE_SIZE;
        state.selected.clear();
        setSelecting(false);
        const input = $("ah-gal-search-input");
        if (input) { input.value = ""; $("ah-gal-search-clear").hidden = true; }
        renderTabs();
        const view = $("view-gallery");
        const wasOpen = !!(view && view.classList.contains("active"));
        if (AH() && typeof AH().goView === "function") AH().goView("gallery");
        renderGallery();
        if (wasOpen) refreshData(false);   // otherwise entering the view refreshes by itself
        resolveSessionFiles(f, keys);
    }
    window.crdGalleryShowSession = showSession;

    function clearSessionFilter() {
        if (!state.session) return;
        state.session = null;
        state.renderLimit = PAGE_SIZE;
    }

    function updateSessionBar() {
        const bar = $("ah-gal-sesbar");
        if (!bar) return;
        bar.hidden = !state.session;
        if (state.session) $("ah-gal-ses-name").textContent = `Session: ${state.session.title}`;
    }

    function filteredItems() {
        const q = state.query.trim().toLowerCase();
        const toks = q ? q.split(/\s+/).filter(Boolean) : [];
        return state.items.filter((it) => {
            if (state.pendingDeletes.has(K(it))) return false;
            if (state.session && !inSession(state.session, it)) return false;
            const isFav = state.favorites.has(it.name);
            const isExp = state.expKeys.has(K(it));
            const isTrain = !!it.training;
            if (state.tab.startsWith("col:") && !colSetFor(state.tab.slice(4)).has(K(it))) return false;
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
                tagsOf(it).join(" "),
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
                const r = getRating(it);
                add(r ? `★ ${r}/10` : "Unrated", it);
            } else {
                add(sessionLabelFor(it), it);
            }
        }
        const groups = Array.from(map.entries()).map(([label, list]) => ({ label, items: list }));
        if (mode === "rating") {
            groups.sort((a, b) => {
                const ra = Number((a.label.match(/(\d+)\/10/) || [0, 0])[1]);
                const rb = Number((b.label.match(/(\d+)\/10/) || [0, 0])[1]);
                return rb - ra;
            });
        } else if (mode === "day") {
            groups.sort((a, b) => String(b.label).localeCompare(String(a.label)));
        }
        return groups;
    }

    // ------------------------------------------------------------- long-video pieces
    // A long video is rendered in pieces ("..._seg01_00001-audio.mp4") that the app joins when the last one is done.
    // Until then the gallery shows ONE entry per job: the first piece stands in for the finished video and carries the
    // list of every piece in `pieces` (the viewer shows them as its filmstrip). Defensive: any odd item is left as is.
    const SEG_RE = /_seg(\d+)_(\d+)(-audio)?\.(mp4|webm)$/i;
    function collapseSegmentPieces(list) {
        try {
            const groups = new Map();
            const out = [];
            for (const it of list) {
                const m = it && typeof it.name === "string" ? SEG_RE.exec(it.name) : null;
                if (!m) { out.push(it); continue; }
                const gk = `${it.date || ""}|${m[2]}`;
                let g = groups.get(gk);
                if (!g) { g = { slot: out.length, byIdx: new Map() }; groups.set(gk, g); out.push(null); }
                const idx = parseInt(m[1], 10);
                const cur = g.byIdx.get(idx);
                if (!cur || (m[3] && !cur.audio)) g.byIdx.set(idx, { it, audio: !!m[3] });
            }
            let made = 0;
            for (const g of groups.values()) {
                const pieces = Array.from(g.byIdx.entries()).sort((a, b) => a[0] - b[0]).map((e) => e[1].it);
                const first = Object.assign({}, pieces[0]);
                first.mtime = Math.max(...pieces.map((p) => p.mtime || 0));
                first.pieces = pieces;
                const fresh = (Date.now() / 1000 - first.mtime) < 3 * 3600;
                first.piece_label = fresh ? `Rendering — ${pieces.length} piece${pieces.length === 1 ? "" : "s"} ready` : `Long video pieces — ${pieces.length} saved, not joined`;
                out[g.slot] = first;
                made += 1;
            }
            if (made) glog(`Long-video pieces folded into ${made} gallery entr${made === 1 ? "y" : "ies"} (${list.length} files -> ${out.filter(Boolean).length} entries).`);
            return out.filter(Boolean);
        } catch (e) {
            glog(`Could not group long-video pieces (${e && e.message || e}) — showing the files as they are.`, "warn");
            return list;
        }
    }

    // ------------------------------------------------------------- data loading
    let _refreshPromise = null;
    function _galleryRenderSig() {
        return state.items.map((it) => {
            const k = K(it);
            const fav = state.favorites.has(k) ? 1 : 0;
            const tr = state.trackingByFile.get(k) || state.trackingByName.get(it.name);
            const rating = tr && tr.rating != null ? tr.rating : "";
            const pieces = Array.isArray(it._pieces) ? it._pieces.length : 0;
            return `${k}|${it.mtime || 0}|${fav}|${rating}|${pieces}`;
        }).join(";");
    }

    async function refreshData(force) {
        if (_refreshPromise && !force) return _refreshPromise;
        _refreshPromise = (async () => {
            const prevSig = state.loadedOnce ? _galleryRenderSig() : null;
            state.loading = true;
            state.loadError = "";
            if (!state.items.length) renderGallery();   // show the loading placeholder
            const t0 = performance.now();
            try {
                const outputsPromise = (typeof fetchOutputsList === "function")
                    ? fetchOutputsList(!!force, "ah-gallery")
                    : apiJson("/api/outputs?caller=ah-gallery");

                const [outputs, favRes, expRes, trRes, recRes, chRes, colRes] = await Promise.allSettled([
                    outputsPromise,
                    apiJson("/api/gallery/favorites"),
                    apiJson("/api/ah/experiment-index"),
                    apiJson("/api/tracking"),
                    apiJson("/api/recipes"),
                    apiJson("/api/characters"),
                    apiJson("/api/ah/collections"),
                ]);

                if (outputs.status === "rejected") {
                    state.loadError = String(outputs.reason && outputs.reason.message || outputs.reason);
                    glog(`Gallery outputs list failed: ${state.loadError}`, "error");
                }
                if (outputs.status === "fulfilled" && Array.isArray(outputs.value)) {
                    // Long-form 12: shot clips and stills live under films/ and never show in the gallery; only the final film does.
                    const noFilmParts = outputs.value.filter((it) => !(it && (/(^|\/)films\//i.test(String(it.url || "")) || /^films(\/|$)/i.test(String(it.date || "")) || it.film_part === true)));
                    if (noFilmParts.length !== outputs.value.length) glog(`[Timeline] ${outputs.value.length - noFilmParts.length} shot clip/still file(s) hidden from the gallery.`);
                    state.items = collapseSegmentPieces(noFilmParts);
                    try { if (window.AHTimeline) window.AHTimeline.refresh(); } catch (e) { /* ignore */ }
                    const counts = new Map();
                    for (const it of state.items) counts.set(it.name, (counts.get(it.name) || 0) + 1);
                    state.nameCounts = counts;
                    const dup = Array.from(counts.entries()).filter(([, n]) => n > 1).length;
                    if (dup) glog(`${dup} file name(s) exist in more than one day folder; they are matched by date + name.`);
                }
                if (favRes.status === "fulfilled" && Array.isArray(favRes.value.favorites)) {
                    state.favorites = new Set(favRes.value.favorites);
                    if (typeof galleryFavorites !== "undefined" && galleryFavorites instanceof Set) {
                        galleryFavorites.clear();
                        favRes.value.favorites.forEach((f) => galleryFavorites.add(f));
                    }
                }
                if (expRes.status === "fulfilled" && expRes.value && expRes.value.keys) {
                    state.expKeys = new Map(Object.entries(expRes.value.keys));
                } else if (expRes.status === "rejected") {
                    glog(`Experiment index unavailable (${expRes.reason && expRes.reason.message || expRes.reason}); no image will be marked as an experiment.`, "warn");
                }
                if (colRes.status === "fulfilled" && Array.isArray(colRes.value.collections)) {
                    state.collections = colRes.value.collections;
                    if (state.tab.startsWith("col:") && !state.collections.some((c) => c.id === state.tab.slice(4))) state.tab = "all";
                    renderTabs();
                }
                if (trRes.status === "fulfilled" && Array.isArray(trRes.value.generations)) {
                    const tmap = new Map();
                    const byName = new Map();
                    for (const g of trRes.value.generations) {
                        const parts = String(g.output || "").replace(/\\/g, "/").split("/");
                        const fn = parts.pop();
                        const day = parts.pop() || "";
                        if (!fn) continue;
                        if (/^\d{4}-\d{2}-\d{2}$/.test(day)) tmap.set(`${day}|${fn}`, g);
                        else byName.set(fn, g);
                    }
                    state.trackingByFile = tmap;
                    state.trackingByName = byName;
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
                state.loadError = String(err && err.message || err);
                glog(`Gallery load failed: ${err && err.message || err}`, "error");
            } finally {
                state.loading = false;
                _refreshPromise = null;
                const activePreview = document.querySelector("#ah-gal-body video.ah-tile-vid-preview");
                if (activePreview && prevSig !== null && prevSig === _galleryRenderSig()) {
                    glog("Skipped gallery re-render while video hover preview is active (no data changes).");
                } else {
                    renderGallery();
                }
            }
        })();
        return _refreshPromise;
    }

    // Only a reply with something in it is cached. An empty one is kept just for drawing
    // (and asked for again next time); a failed one shows Retry.
    const detailsEmpty = new Map(), detailsFailed = new Set(), detailsPending = new Map();
    function detailsRowFor(key) { return state.detailsByFile.get(key) || detailsEmpty.get(key); }
    async function fetchDetailsFor(item) {
        if (!item || !item.name) return null;
        const dkey = K(item);
        if (state.detailsByFile.has(dkey)) return state.detailsByFile.get(dkey);
        if (detailsPending.has(dkey)) return detailsPending.get(dkey);
        detailsFailed.delete(dkey);
        const ask = (async () => {
            try {
                const row = await apiJson(`/api/outputs/details?name=${encodeURIComponent(item.name)}&date=${encodeURIComponent(item.date || "")}`);
                if (row && typeof row === "object") {
                    if (window.AHDetails && window.AHDetails.isEmpty(row)) detailsEmpty.set(dkey, row);
                    else { state.detailsByFile.set(dkey, row); detailsEmpty.delete(dkey); }
                    return row;
                }
                detailsFailed.add(dkey);
                glog(`Details load for ${item.name} returned no data.`, "warn");
            } catch (err) {
                detailsFailed.add(dkey);
                glog(`Details load failed for ${item.name}: ${err && err.message || err}`, "warn");
            } finally {
                detailsPending.delete(dkey);
            }
            return null;
        })();
        detailsPending.set(dkey, ask);
        return ask;
    }

    // --------------------------------------------------------- DOM scaffolding
    function colSetFor(id) { return state.colSets.get(id) || EMPTY_SET; }
    const EMPTY_SET = new Set();
    function rebuildColSets() {
        const m = new Map();
        for (const c of state.collections) m.set(c.id, new Set(Array.isArray(c.items) ? c.items : []));
        state.colSets = m;
    }

    function renderTabs() {
        const box = $("ah-gal-tabs");
        if (!box) return;
        rebuildColSets();
        box.innerHTML =
            TABS.map((t) => `<button type="button" class="ah-gal-tab${t.id === state.tab ? " on" : ""}" role="tab" aria-selected="${t.id === state.tab}" data-ah-tab="${t.id}">${t.label}</button>`).join("") +
            state.collections.map((c) => {
                const id = "col:" + c.id;
                return `<button type="button" class="ah-gal-tab col${id === state.tab ? " on" : ""}" role="tab" aria-selected="${id === state.tab}" data-ah-tab="${esc(id)}" data-tip="Your collection">${esc(c.name)}<span class="ah-gal-tab-n">${(c.items || []).length}</span></button>`;
            }).join("") +
            `<button type="button" class="ah-gal-tab add" id="ah-gal-newcol" aria-label="New collection" data-tip="New collection">+</button>`;
        updateColCtl();
    }

    function updateColCtl() {
        const bar = $("ah-gal-colctl");
        if (!bar) return;
        const isCol = state.tab.startsWith("col:");
        bar.hidden = !isCol;
        if (!isCol) return;
        const c = state.collections.find((x) => x.id === state.tab.slice(4));
        if (!c) { bar.hidden = true; return; }
        $("ah-gal-colctl-name").textContent = `Collection · ${c.name} · ${(c.items || []).length} image${(c.items || []).length === 1 ? "" : "s"}`;
    }

    function buildGalleryShell() {
        const view = $("view-gallery");
        if (!view || $("ah-gallery-shell")) return;
        const shell = document.createElement("div");
        shell.id = "ah-gallery-shell";
        shell.innerHTML =
            '<div class="ah-gal-head">' +
            '<h1 class="ah-gal-title">Gallery</h1>' +
            '<div class="ah-gal-tabs" id="ah-gal-tabs" role="tablist" aria-label="Collections"></div>' +
            `<label class="ah-gal-search">${SVG.search}<input id="ah-gal-search-input" type="text" aria-label="Search everything" placeholder="Search prompts, sessions, characters, seeds, tags" autocomplete="off" spellcheck="false"><button type="button" class="ah-gal-search-clear" id="ah-gal-search-clear" aria-label="Clear search" hidden>✕</button></label>` +
            '<span class="ah-gal-spacer"></span>' +
            '<select class="ah-gal-groupby" id="ah-gal-groupby" aria-label="Group by">' +
            GROUP_MODES.map((g) => `<option value="${g.id}"${g.id === state.groupBy ? " selected" : ""}>${g.label}</option>`).join("") +
            "</select>" +
            '<button type="button" class="ah-gal-btn" id="ah-gal-review-btn" data-tip="Swipe through the images shown here and keep, favourite or delete · R">Quick review</button>' +
            '<button type="button" class="ah-gal-btn" id="ah-gal-select-btn" data-tip="Pick several images, then act on them together · Ctrl+A selects all shown">Select</button>' +
            "</div>" +
            '<div class="ah-gal-colctl" id="ah-gal-sesbar" hidden>' +
            '<span class="ah-gal-ses-chip"><span class="ah-gal-ses-name" id="ah-gal-ses-name"></span>' +
            '<button type="button" class="ah-gal-search-clear" id="ah-gal-ses-x" aria-label="Show all pictures" data-tip="Show all pictures again">✕</button></span>' +
            "</div>" +
            '<div class="ah-gal-colctl" id="ah-gal-colctl" hidden>' +
            '<span class="ah-gal-colctl-name" id="ah-gal-colctl-name"></span>' +
            '<button type="button" class="ah-gal-btn" id="ah-gal-col-rename" data-tip="Rename this collection">Rename</button>' +
            '<button type="button" class="ah-gal-btn danger" id="ah-gal-col-delete" data-tip="Delete this collection (the images stay in the gallery)">Delete collection</button>' +
            "</div>" +
            '<div class="ah-gal-batch-bar" id="ah-gal-batch-bar" hidden>' +
            '<span class="ah-gal-batch-count" id="ah-gal-batch-count">0 selected</span>' +
            '<button type="button" class="ah-gal-btn" id="ah-gal-select-all" data-tip="Select every image shown · Ctrl+A">Select all shown</button>' +
            '<button type="button" class="ah-gal-btn" id="ah-gal-select-clear" data-tip="Unselect everything">Clear</button>' +
            "</div>" +
            '<div class="ah-gal-body" id="ah-gal-body"></div>';
        view.appendChild(shell);
        // The selection bar is a SIBLING of the blurred shell (never a blurred layer inside another blurred layer).
        if (!$("ah-sel-bar")) {
            const sb = document.createElement("div");
            sb.className = "ah-sel-bar";
            sb.id = "ah-sel-bar";
            sb.setAttribute("role", "toolbar");
            sb.setAttribute("aria-label", "Actions for the selected images");
            sb.hidden = true;
            view.appendChild(sb);
        }
        renderTabs();
        buildSelectionBar();

        $("ah-gal-tabs").addEventListener("click", (e) => {
            if (e.target.closest("#ah-gal-newcol")) { openNewCollectionPopup(e.target.closest("#ah-gal-newcol"), null); return; }
            const b = e.target.closest("[data-ah-tab]");
            if (!b) return;
            state.tab = b.dataset.ahTab;
            state.renderLimit = PAGE_SIZE;
            renderTabs();
            renderGallery();
        });
        $("ah-gal-col-rename").addEventListener("click", (e) => {
            const c = state.collections.find((x) => x.id === state.tab.slice(4));
            if (c) openTextPopup(e.currentTarget, { title: "Rename collection", value: c.name, cta: "Rename", onSubmit: (v) => renameCollection(c.id, v) });
        });
        $("ah-gal-col-delete").addEventListener("click", () => {
            const c = state.collections.find((x) => x.id === state.tab.slice(4));
            if (c) confirmDialog({
                title: `Delete the collection "${c.name}"?`,
                body: "Only the collection is deleted. Its images stay in the gallery.",
                cta: "Delete collection", danger: true,
                onOk: () => deleteCollection(c.id),
            });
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

        $("ah-gal-ses-x").addEventListener("click", () => {
            clearSessionFilter();
            renderGallery();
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
            state.lastClickedKey = "";
            syncSelectionUi();
        });
        wireGridEvents($("ah-gal-body"));
    }

    function setSelecting(on) {
        state.selecting = !!on;
        const shell = $("ah-gallery-shell");
        if (shell) shell.classList.toggle("selecting", state.selecting);
        const btn = $("ah-gal-select-btn");
        if (btn) {
            btn.classList.toggle("on", state.selecting);
            btn.textContent = state.selecting ? "Done selecting" : "Select";
        }
    }

    function toggleSelectMode() {
        setSelecting(!state.selecting);
        if (!state.selecting) state.selected.clear();
        syncSelectionUi();
    }

    function selectAllVisible() {
        const list = state.renderOrder.length ? state.renderOrder : filteredItems().slice(0, state.renderLimit);
        setSelecting(true);
        list.forEach((it) => state.selected.add(K(it)));
        glog(`Selected all ${list.length} image(s) shown.`);
        syncSelectionUi();
    }

    // Repaint only the tiles' selected look + the bars (no full re-render).
    function syncSelectionUi() {
        const body = $("ah-gal-body");
        if (body) {
            body.querySelectorAll(".ah-tile").forEach((t) => {
                const on = state.selected.has(t.dataset.k);
                t.classList.toggle("selected", on);
                const c = t.querySelector(".ah-tile-chk");
                if (c) c.textContent = on ? "✓" : "";
                t.setAttribute("aria-pressed", on ? "true" : "false");
            });
        }
        updateBatchBar();
    }

    function updateBatchBar() {
        const bar = $("ah-gal-batch-bar");
        const countEl = $("ah-gal-batch-count");
        if (!bar) return;
        bar.hidden = !state.selecting;
        const n = state.selected.size;
        if (countEl) countEl.textContent = `${n} image${n === 1 ? "" : "s"} selected`;
        updateSelectionBar();
    }

    function selectedItems() {
        const out = [];
        for (const k of state.selected) {
            const it = itemByKey(k);
            if (it && !state.pendingDeletes.has(k)) out.push(it);
        }
        return out;
    }

    function toggleSelectKey(key, on) {
        const want = typeof on === "boolean" ? on : !state.selected.has(key);
        if (want) state.selected.add(key); else state.selected.delete(key);
    }

    function rangeSelect(fromKey, toKey) {
        const order = state.renderOrder.map(K);
        const a = order.indexOf(fromKey), b = order.indexOf(toKey);
        if (a < 0 || b < 0) { toggleSelectKey(toKey, true); return; }
        const [lo, hi] = a < b ? [a, b] : [b, a];
        for (let i = lo; i <= hi; i += 1) state.selected.add(order[i]);
        glog(`Shift-click selected ${hi - lo + 1} image(s) from ${order[lo]} to ${order[hi]}.`);
    }

    // ------------------------------------------------ grid events (one listener for every tile)
    function wireGridEvents(body) {
        // Touch: press and hold a tile (about half a second) starts selection; then taps toggle tiles.
        let lp = null;
        const lpCancel = () => { if (lp) { clearTimeout(lp.t); lp = null; } };
        body.addEventListener("pointerdown", (e) => {
            if (e.pointerType === "mouse") return;
            const tile = e.target.closest && e.target.closest(".ah-tile");
            if (!tile || e.target.closest("[data-act], .ah-tile-chk")) return;
            if (tile !== state.hoverTile) attachHoverBar(tile);
            const x0 = e.clientX, y0 = e.clientY;
            lp = { x: x0, y: y0, t: setTimeout(() => {
                lp = null;
                const it = itemByKey(tile.dataset.k || "");
                if (!it) return;
                state.suppressClick = true;
                setTimeout(() => { state.suppressClick = false; }, 900);
                setSelecting(true);
                if (!state.selected.has(K(it))) toggleSelectKey(K(it));
                state.lastClickedKey = K(it);
                syncSelectionUi();
                try { navigator.vibrate && navigator.vibrate(18); } catch { /* ignore */ }
                glog(`Touch: long-press started selection on ${it.name}.`);
            }, 520) };
        });
        body.addEventListener("pointermove", (e) => { if (lp && Math.hypot(e.clientX - lp.x, e.clientY - lp.y) > 10) lpCancel(); });
        body.addEventListener("pointerup", lpCancel);
        body.addEventListener("pointercancel", lpCancel);
        body.addEventListener("contextmenu", (e) => { if (e.target.closest && e.target.closest(".ah-tile") && matchMedia("(pointer: coarse)").matches) e.preventDefault(); });
        body.addEventListener("mouseover", (e) => {
            const tile = e.target.closest && e.target.closest(".ah-tile");
            if (tile && tile !== state.hoverTile) attachHoverBar(tile);
        });
        body.addEventListener("mouseleave", () => detachHoverBar());
        body.addEventListener("click", (e) => {
            const tile = e.target.closest(".ah-tile");
            if (!tile) return;
            if (state.suppressClick) { state.suppressClick = false; return; }
            const it = itemByKey(tile.dataset.k || "");
            if (!it) return;
            const actEl = e.target.closest("[data-act]");
            const act = actEl ? actEl.dataset.act : "";
            if (act) { e.stopPropagation(); runTileAction(act, it, actEl, tile); return; }
            const key = K(it);
            if (e.target.closest(".ah-tile-chk")) {
                setSelecting(true);
                if (e.shiftKey && state.lastClickedKey) rangeSelect(state.lastClickedKey, key); else toggleSelectKey(key);
                state.lastClickedKey = key;
                syncSelectionUi();
                return;
            }
            if (state.selecting || e.ctrlKey || e.metaKey || (e.shiftKey && state.lastClickedKey)) {
                setSelecting(true);
                if (e.shiftKey && state.lastClickedKey) rangeSelect(state.lastClickedKey, key); else toggleSelectKey(key);
                state.lastClickedKey = key;
                syncSelectionUi();
                return;
            }
            if (state.suppressClick) { state.suppressClick = false; return; }
            state.lastClickedKey = key;
            const list = state.visList.length ? state.visList : filteredItems();
            state.vOrigin = { el: tile.querySelector("img") || tile, key };
            openAhViewer(list, Math.max(0, list.indexOf(it)));
        });
        body.addEventListener("keydown", (e) => {
            if ((e.key === "Enter" || e.key === " ") && e.target.classList && e.target.classList.contains("ah-tile")) {
                e.preventDefault();
                e.target.click();
            }
        });
    }

    // The hover bar is built ONCE and moved to whichever tile the pointer is over.
    function ensureHoverBar() {
        if (state.hoverBar) return state.hoverBar;
        const d = document.createElement("div");
        d.className = "ah-tile-hover";
        d.innerHTML =
            `<button type="button" class="ah-th-heart" data-act="fav" aria-label="Favourite" data-tip="Favourite">${SVG.heart}</button>` +
            '<div class="ah-th-bar" role="toolbar" aria-label="Quick actions">' +
            `<button type="button" class="ah-th-btn" data-act="details" aria-label="Details" data-tip="Open with the details panel">${SVG.info}<span>Details</span></button>` +
            `<button type="button" class="ah-th-btn" data-act="chat" aria-label="Add to chat" data-tip="Attach to the chat as a reference">${SVG.chat}</button>` +
            `<button type="button" class="ah-th-btn" data-act="similar" aria-label="More like this" data-tip="Ask the agent for more like this">${SVG.shuffle}</button>` +
            `<button type="button" class="ah-th-btn" data-act="more" aria-label="More actions" aria-haspopup="menu" data-tip="More actions">${SVG.more}</button>` +
            "</div>";
        state.hoverBar = d;
        return d;
    }

    function attachHoverBar(tile) {
        const bar = ensureHoverBar();
        state.hoverTile = tile;
        tile.appendChild(bar);
        const it = itemByKey(tile.dataset.k || "");
        state.hoverItem = it;
        const fav = it && state.favorites.has(it.name);
        bar.querySelector(".ah-th-heart").classList.toggle("on", !!fav);
        bar.querySelector(".ah-th-heart").dataset.tip = fav ? "Remove from favourites" : "Add to favourites";
    }

    function detachHoverBar() {
        if (state.hoverBar && state.hoverBar.parentNode && !$("ah-pop")) state.hoverBar.remove();
        if (!$("ah-pop")) state.hoverTile = null;
    }

    async function runTileAction(act, it, anchor, tile) {
        if (act === "fav") {
            await toggleFavorite(it.name);
            attachHoverBar(tile);
        } else if (act === "details") {
            const list = state.visList.length ? state.visList : filteredItems();
            state.vOrigin = { el: tile.querySelector("img") || tile, key: K(it) };
            openAhViewer(list, Math.max(0, list.indexOf(it)), { openDetails: true });
        } else if (act === "chat") {
            await attachToChat([it]);
        } else if (act === "similar") {
            await moreLikeThese([it]);
        } else if (act === "more") {
            openTileMenu(anchor, it);
        }
    }

    // ---------------------------------------------------------------- render
    // A <video> standing in for a missing thumbnail loads only near the screen and lets go again when far off.
    let _stillObserver = null;
    function lazyStill(video, src) {
        video.preload = "metadata";
        if (typeof IntersectionObserver !== "function") { video.src = src; return; }
        if (!_stillObserver) {
            _stillObserver = new IntersectionObserver((entries) => {
                for (const e of entries) {
                    const v = e.target;
                    if (e.isIntersecting) {
                        if (!v.getAttribute("src")) v.src = v.dataset.still;
                    } else if (v.getAttribute("src")) {
                        v.removeAttribute("src");
                        v.load();
                    }
                }
            }, { rootMargin: "300px" });
        }
        video.dataset.still = src;
        _stillObserver.observe(video);
    }

    function renderGallery() {
        if (!isAhOn()) return;
        const view = $("view-gallery");
        if (!view || !view.classList.contains("active")) return;
        buildGalleryShell();
        const body = $("ah-gal-body");
        if (!body) return;
        updateBatchBar();
        updateColCtl();
        updateSessionBar();

        const items = filteredItems();
        state.visList = items;
        state.renderOrder = [];
        if (!items.length) {
            if (state.hoverBar) state.hoverBar.remove();
            state.hoverTile = null;
            const inCol = state.tab.startsWith("col:");
            const ses = state.session;
            const sesWaiting = ses && (ses.pending || (!state.loadedOnce && !state.loadError));
            if ((state.loading && !state.items.length) || sesWaiting) {
                body.innerHTML = `<div class="ah-gal-empty ah-gal-loading" role="status">Loading gallery…<div class="ah-gal-grid" aria-hidden="true">${'<span class="ah-gal-ghost"></span>'.repeat(8)}</div></div>`;
            } else if (state.loadError && !state.items.length) {
                body.innerHTML = `<div class="ah-gal-empty" role="alert">Could not load the gallery (${esc(state.loadError)}). <button type="button" class="ah-gal-btn" id="ah-gal-retry">Try again</button></div>`;
                $("ah-gal-retry").addEventListener("click", () => refreshData(true));
            } else if (ses) {
                const has = state.items.some((it) => inSession(ses, it));
                body.innerHTML = `<div class="ah-gal-empty">${has ? "Nothing from this session matches the search or tab." : "This session has no pictures or videos in the Gallery."}</div>`;
            } else {
                body.innerHTML = `<div class="ah-gal-empty">${state.query ? "No images match your search." : (inCol ? "This collection is empty. Select images and use “Collection” to add them." : "No outputs yet — generated images and videos will appear here.")}</div>`;
            }
            return;
        }

        const groups = groupItems(items);
        if (state.hoverBar) state.hoverBar.remove();
        state.hoverTile = null;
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
                state.renderOrder.push(it);
                const key = K(it);
                const tile = document.createElement("div");
                tile.setAttribute("role", "button");
                tile.tabIndex = 0;
                tile.dataset.k = key;
                tile.className = "ah-tile" + (state.selected.has(key) ? " selected" : "");
                tile.setAttribute("aria-label", it.post_title || it.name);

                const bustUrl = `${it.url}?v=${it.mtime || 0}`;
                const thumbUrl = it.thumb ? `${it.thumb}&v=${it.mtime || 0}` : bustUrl;

                if (isVideo(it.name)) {
                    const img = document.createElement("img");
                    img.className = "ah-tile-media";
                    img.loading = "lazy"; // MUST precede src per frontend.md
                    img.alt = it.name;
                    img.src = thumbUrl;
                    img.addEventListener("error", () => {
                        if (!img.isConnected) return;
                        const fb = document.createElement("video");
                        fb.className = "ah-tile-media";
                        fb.preload = "metadata";
                        fb.muted = true;
                        fb.playsInline = true;
                        img.replaceWith(fb);
                        lazyStill(fb, bustUrl);
                    }, { once: true });
                    tile.appendChild(img);
                    // Muted hover preview (2026-12-21): create <video> lazily on hover and destroy on leave
                    // so zero hardware video overlays sit in the grid at rest.
                    let previewVid = null;
                    tile.addEventListener("mouseenter", () => {
                        if (previewVid) return;
                        const v = document.createElement("video");
                        v.className = "ah-tile-media ah-tile-vid-preview";
                        v.muted = true;
                        v.playsInline = true;
                        v.loop = true;
                        const showReady = () => v.classList.add("ready");
                        v.addEventListener("playing", showReady, { once: true });
                        v.addEventListener("loadeddata", showReady, { once: true });
                        v.src = bustUrl;
                        tile.appendChild(v);
                        previewVid = v;
                        const pr = v.play();
                        if (pr && pr.catch) pr.catch(() => {});
                    });
                    tile.addEventListener("mouseleave", () => {
                        if (!previewVid) return;
                        const v = previewVid;
                        previewVid = null;
                        try { v.pause(); v.removeAttribute("src"); v.load(); } catch (_) { /* ignore */ }
                        v.remove();
                    });
                } else {
                    const img = document.createElement("img");
                    img.className = "ah-tile-media";
                    img.loading = "lazy"; // MUST precede src per frontend.md
                    img.alt = it.name;
                    img.src = thumbUrl;
                    tile.appendChild(img);
                }

                if (it.pieces && it.pieces.length) {
                    const pb = document.createElement("span");
                    pb.className = "ah-tile-pieces";
                    pb.textContent = it.piece_label || "Long video pieces";
                    tile.appendChild(pb);
                }
                if (state.favorites.has(it.name)) {
                    const fav = document.createElement("span");
                    fav.className = "ah-tile-fav";
                    fav.innerHTML = SVG.heart;
                    tile.appendChild(fav);
                }

                const rating = getRating(it);
                if (isVideo(it.name) || rating > 0) {
                    const badge = document.createElement("span");
                    badge.className = "ah-tile-badge";
                    badge.textContent = isVideo(it.name) ? (rating > 0 ? `Video · ★ ${rating}/10` : "Video") : `★ ${rating}/10`;
                    tile.appendChild(badge);
                }

                const chk = document.createElement("span");
                chk.className = "ah-tile-chk";
                chk.setAttribute("data-tip", "Select · Shift-click selects a range");
                chk.textContent = state.selected.has(key) ? "✓" : "";
                tile.appendChild(chk);

                grid.appendChild(tile);
            }
            body.appendChild(grid);
        }

        if (state.moreObserver) { state.moreObserver.disconnect(); state.moreObserver = null; }
        if (items.length > drawn) {
            // INFINITE SCROLL (user request 2026-12-18): an invisible sentinel near the bottom loads the next small batch
            // while the pictures are still ~800 px away, so the user never presses a button.
            const sentinel = document.createElement("div");
            sentinel.className = "ah-gal-more-wrap ah-gal-sentinel";
            sentinel.setAttribute("aria-hidden", "true");
            body.appendChild(sentinel);
            if ("IntersectionObserver" in window) {
                const scroller = scrollParentOf(sentinel);
                const keepTop = scroller ? scroller.scrollTop : 0;
                state.moreObserver = new IntersectionObserver((entries) => {
                    if (!entries.some((en) => en.isIntersecting) || state.moreBusy) return;
                    state.moreBusy = true;
                    const scr = scrollParentOf(sentinel);
                    const top = scr ? scr.scrollTop : 0;
                    state.renderLimit += LOAD_STEP;
                    glog(`Infinite scroll: showing ${Math.min(items.length, state.renderLimit)} of ${items.length} pictures.`);
                    renderGallery();
                    if (scr) scr.scrollTop = top;
                    setTimeout(() => { state.moreBusy = false; }, 120);
                }, { root: scroller, rootMargin: "800px 0px" });
                state.moreObserver.observe(sentinel);
                if (scroller && keepTop) scroller.scrollTop = keepTop;
            } else {
                state.renderLimit = items.length;   // very old engine: just show everything
                renderGallery();
            }
        }
    }

    function scrollParentOf(el) {
        for (let n = el && el.parentElement; n && n !== document.body; n = n.parentElement) {
            const o = getComputedStyle(n).overflowY;
            if ((o === "auto" || o === "scroll") && n.scrollHeight > n.clientHeight + 1) return n;
        }
        for (let n = el && el.parentElement; n && n !== document.body; n = n.parentElement) {
            const o = getComputedStyle(n).overflowY;
            if (o === "auto" || o === "scroll") return n;
        }
        return null;
    }

    // --------------------------------------------------- shared popups and dialogs
    function closePopup() {
        const p = $("ah-pop");
        if (p) {
            // Leave with a short transform-only animation (the glass never fades), then drop out of the page.
            p.id = "ah-pop-x";
            p.classList.add("leaving");
            setTimeout(() => p.remove(), 130);
        }
        document.removeEventListener("mousedown", onPopOutside, true);
        document.removeEventListener("keydown", onPopKey, true);
        if (state.hoverBar && state.hoverTile && !state.hoverTile.matches(":hover")) { state.hoverBar.remove(); state.hoverTile = null; }
    }
    function onPopOutside(e) {
        const p = $("ah-pop");
        if (p && !p.contains(e.target) && !(e.target.closest && e.target.closest("[data-pop-anchor]"))) closePopup();
    }
    function onPopKey(e) {
        if (e.key === "Escape") { e.stopImmediatePropagation(); e.preventDefault(); closePopup(); }
    }
    // One glass popup at a time, placed beside an anchor element (never off-screen).
    function openPopup(anchor, html, cls) {
        closePopup();
        const p = document.createElement("div");
        p.id = "ah-pop";
        p.className = "ah-pop" + (cls ? " " + cls : "");
        p.setAttribute("role", "menu");
        p.innerHTML = html;
        document.body.appendChild(p);
        const r = anchor ? anchor.getBoundingClientRect() : { left: innerWidth / 2, right: innerWidth / 2, top: innerHeight / 2, bottom: innerHeight / 2, width: 0 };
        const pw = p.offsetWidth, ph = p.offsetHeight;
        let left = Math.min(Math.max(8, r.left + r.width / 2 - pw / 2), innerWidth - pw - 8);
        let top = r.top - ph - 10;
        if (top < 8) top = Math.min(r.bottom + 10, innerHeight - ph - 8);
        p.style.left = `${left}px`;
        p.style.top = `${Math.max(8, top)}px`;
        setTimeout(() => {
            document.addEventListener("mousedown", onPopOutside, true);
            document.addEventListener("keydown", onPopKey, true);
        }, 0);
        return p;
    }

    function openTextPopup(anchor, o) {
        const p = openPopup(anchor,
            `<div class="ah-pop-title">${esc(o.title)}</div>` +
            `<input type="text" class="ah-pop-input" id="ah-pop-input" maxlength="60" value="${esc(o.value || "")}" placeholder="${esc(o.placeholder || "")}" autocomplete="off" spellcheck="false">` +
            `<div class="ah-pop-row"><button type="button" class="ah-gal-btn" data-pop="cancel">Cancel</button><button type="button" class="ah-gal-btn accent" data-pop="ok">${esc(o.cta || "Save")}</button></div>`);
        const inp = p.querySelector("#ah-pop-input");
        inp.focus(); inp.select();
        const go = async () => {
            const v = inp.value.trim();
            if (!v) { inp.focus(); return; }
            closePopup();
            await o.onSubmit(v);
        };
        p.querySelector('[data-pop="ok"]').addEventListener("click", go);
        p.querySelector('[data-pop="cancel"]').addEventListener("click", closePopup);
        inp.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); go(); } });
        return p;
    }

    // The app's shared confirm box (ah_shell.js). onOk runs only after an explicit yes.
    async function confirmDialog(o) {
        if (typeof window.AHConfirm !== "function") {
            gtoast("The confirm window is not available, so nothing was changed.", "error");
            glog(`Confirm box unavailable for "${o.title}"; nothing was done.`, "error");
            return;
        }
        const answer = window.AHConfirm({ title: o.title, text: o.body || "", confirmLabel: o.cta || "OK", danger: !!o.danger });
        const thumbs = (o.items || []).slice(0, 8).map((it) => `<div class="ah-bp-thumb"><img src="${it.thumb ? `${it.thumb}&v=${it.mtime || 0}` : `${it.url}?v=${it.mtime || 0}`}" alt="${esc(it.name)}"></div>`).join("");
        const boxes = document.querySelectorAll(".ah-ask .ah-ask-actions");
        if (thumbs && boxes.length) boxes[boxes.length - 1].insertAdjacentHTML("beforebegin", `<div class="ah-bp-thumbs">${thumbs}</div>`);
        if (await answer) o.onOk();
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
        const key = K(item);
        if (state.pendingDeletes.has(key)) return;
        // A pending long-video tile stands for several piece files: delete every piece together (one undo).
        if (Array.isArray(item.pieces) && item.pieces.length > 1) {
            const gid = opts.group || ("g" + Date.now().toString(36) + "p");
            glog(`Deleting a long-video tile: ${item.pieces.length} piece file(s) scheduled together.`);
            const first = Object.assign({}, item, { pieces: null });
            scheduleDelete(first, { silent: true, group: gid, onUndo: opts.onUndo || null });
            item.pieces.forEach((p) => { if (p && p.name && K(p) !== key) scheduleDelete(p, { silent: true, group: gid }); });
            if (!opts.silent && !opts.group) {
                showUndoToast("group:" + gid, `Deleted ${item.pieces.length} video pieces`);
                renderGallery();
            }
            return;
        }
        const timer = setTimeout(() => commitDelete(key), 8000);
        state.pendingDeletes.set(key, { item, timer, onUndo: opts.onUndo || null, group: opts.group || "" });
        state.undoLastName = key;
        state.selected.delete(key);
        if (!opts.silent) {
            showUndoToast(key, `Deleted ${item.name}`);
            renderGallery();
        }
        glog(`Scheduled delete for ${key} (8s undo window).`);
    }

    function scheduleDeleteBatch(items) {
        const gid = "g" + Date.now().toString(36);
        items.forEach((it) => scheduleDelete(it, { silent: true, group: gid }));
        showUndoToast("group:" + gid, `Deleted ${items.length} image${items.length === 1 ? "" : "s"}`);
        syncSelectionUi();
        renderGallery();
    }

    async function commitDelete(key) {
        const entry = state.pendingDeletes.get(key);
        if (!entry) return;
        clearTimeout(entry.timer);
        state.pendingDeletes.delete(key);
        const it = entry.item;
        try {
            await apiJson("/api/ah/outputs/delete", { method: "POST", body: JSON.stringify(refOf(it)) });
            state.items = state.items.filter((x) => K(x) !== key);
            state.nameCounts.set(it.name, Math.max(0, (state.nameCounts.get(it.name) || 1) - 1));
            if (!state.items.some((x) => x.name === it.name)) state.favorites.delete(it.name);
            if (typeof galleryItems !== "undefined" && Array.isArray(galleryItems)) {
                const idx = galleryItems.findIndex((x) => x.name === it.name && (x.date || "") === (it.date || ""));
                if (idx >= 0) galleryItems.splice(idx, 1);
            }
            state.collections.forEach((c) => { c.items = (c.items || []).filter((k) => k !== key); });
            rebuildColSets();
            glog(`Deleted ${key} from disk.`);
            // lets the Create page's Outputs panel drop the same image (it belongs to the open session)
            try { window.dispatchEvent(new CustomEvent("ah:output-deleted", { detail: { name: it.name, date: it.date || "" } })); } catch (e) { /* ignore */ }
        } catch (err) {
            gtoast(`Delete failed for ${it.name}: ${err && err.message || err}`, "error");
        }
        if (!pendingInGroup(entry.group)) hideUndoToastIfFor(entry.group ? "group:" + entry.group : key);
        renderGallery();
    }

    function pendingInGroup(gid) {
        if (!gid) return false;
        for (const e of state.pendingDeletes.values()) if (e.group === gid) return true;
        return false;
    }
    function tokenPending(token) {
        if (!token) return false;
        if (token.startsWith("group:")) return pendingInGroup(token.slice(6));
        return state.pendingDeletes.has(token);
    }

    function undoDelete(token) {
        const target = token || state.undoLastName;
        if (!target || !tokenPending(target)) return false;
        const keys = target.startsWith("group:")
            ? Array.from(state.pendingDeletes.entries()).filter(([, e]) => e.group === target.slice(6)).map(([k]) => k)
            : [target];
        for (const k of keys) {
            const entry = state.pendingDeletes.get(k);
            if (!entry) continue;
            clearTimeout(entry.timer);
            state.pendingDeletes.delete(k);
            if (typeof entry.onUndo === "function") entry.onUndo(entry.item);
        }
        if (keys.includes(state.undoLastName)) state.undoLastName = "";
        hideUndoToastIfFor(target);
        glog(`Undid delete for ${keys.length} image(s).`);
        gtoast(keys.length === 1 ? "Restored the image" : `Restored ${keys.length} images`);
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
    function showUndoToast(token, label) {
        const el = ensureUndoToast();
        el.dataset.name = token;
        let secs = 8;
        const update = () => {
            const msg = $("ah-undo-msg");
            if (msg) msg.textContent = `${label} · ${secs}s`;
        };
        update();
        el.hidden = false;
        clearInterval(undoCountdownTimer);
        undoCountdownTimer = setInterval(() => {
            secs -= 1;
            if (secs <= 0 || !tokenPending(token)) {
                clearInterval(undoCountdownTimer);
                if (el.dataset.name === token) el.hidden = true;
                return;
            }
            update();
        }, 1000);
    }
    function hideUndoToastIfFor(token) {
        const el = $("ah-undo-toast");
        if (el && el.dataset.name === token) {
            clearInterval(undoCountdownTimer);
            el.hidden = true;
        }
    }

    // Flush pending deletes cleanly if user closes window within 8s
    window.addEventListener("pagehide", () => {
        for (const [, entry] of state.pendingDeletes.entries()) {
            clearTimeout(entry.timer);
            try {
                fetch("/api/ah/outputs/delete", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(refOf(entry.item)),
                    keepalive: true,
                });
            } catch { /* ignore */ }
        }
        state.pendingDeletes.clear();
    });

    // ------------------------------------------------------- COLLECTIONS
    async function createCollection(name) {
        try {
            const res = await apiJson("/api/ah/collections", { method: "POST", body: JSON.stringify({ name }) });
            state.collections.push(res.collection);
            glog(`[Collections] Created '${name}'.`);
            renderTabs();
            return res.collection;
        } catch (err) {
            gtoast(`Could not create the collection: ${err && err.message || err}`, "error");
            return null;
        }
    }
    async function renameCollection(id, name) {
        try {
            const res = await apiJson(`/api/ah/collections/${encodeURIComponent(id)}/rename`, { method: "POST", body: JSON.stringify({ name }) });
            const c = state.collections.find((x) => x.id === id);
            if (c) c.name = res.collection.name;
            renderTabs();
        } catch (err) {
            gtoast(`Could not rename: ${err && err.message || err}`, "error");
        }
    }
    async function deleteCollection(id) {
        try {
            await apiJson(`/api/ah/collections/${encodeURIComponent(id)}`, { method: "DELETE" });
            state.collections = state.collections.filter((x) => x.id !== id);
            if (state.tab === "col:" + id) state.tab = "all";
            renderTabs();
            renderGallery();
            glog(`[Collections] Deleted collection ${id}.`);
        } catch (err) {
            gtoast(`Could not delete the collection: ${err && err.message || err}`, "error");
        }
    }
    async function changeCollectionItems(id, add, remove) {
        try {
            const res = await apiJson(`/api/ah/collections/${encodeURIComponent(id)}/items`, { method: "POST", body: JSON.stringify({ add, remove }) });
            const c = state.collections.find((x) => x.id === id);
            if (c) c.items = res.collection.items;
            renderTabs();
            if (state.tab === "col:" + id) renderGallery();
            return true;
        } catch (err) {
            gtoast(`Could not update the collection: ${err && err.message || err}`, "error");
            return false;
        }
    }

    function openNewCollectionPopup(anchor, thenAdd) {
        openTextPopup(anchor, {
            title: "New collection", placeholder: "e.g. Best of December", cta: "Create",
            onSubmit: async (name) => {
                const c = await createCollection(name);
                if (c && thenAdd && thenAdd.length) {
                    if (await changeCollectionItems(c.id, thenAdd.map(K), [])) gtoast(`Added ${thenAdd.length} image${thenAdd.length === 1 ? "" : "s"} to “${c.name}”.`);
                } else if (c) gtoast(`Created the collection “${c.name}”.`);
            },
        });
    }

    // Collection picker for one or many images: tick = all of them are in it, dash = some.
    function openCollectionPopup(anchor, items) {
        const keys = items.map(K);
        const rows = state.collections.map((c) => {
            const have = new Set(c.items || []);
            const n = keys.filter((k) => have.has(k)).length;
            const st = n === 0 ? "" : (n === keys.length ? "all" : "some");
            return `<button type="button" class="ah-pop-row-btn" role="menuitem" data-col="${esc(c.id)}" data-st="${st}"><span class="ah-pop-check">${st === "all" ? "✓" : (st === "some" ? "–" : "")}</span><span class="ah-pop-lbl">${esc(c.name)}</span><span class="ah-pop-n">${(c.items || []).length}</span></button>`;
        }).join("");
        const p = openPopup(anchor,
            `<div class="ah-pop-title">Add to a collection</div>` +
            (rows || '<div class="ah-pop-empty">No collections yet.</div>') +
            `<button type="button" class="ah-pop-row-btn new" data-newcol="1" role="menuitem"><span class="ah-pop-check">+</span><span class="ah-pop-lbl">New collection…</span></button>`);
        p.addEventListener("click", async (e) => {
            const nb = e.target.closest("[data-newcol]");
            if (nb) { openNewCollectionPopup(anchor, items); return; }
            const b = e.target.closest("[data-col]");
            if (!b) return;
            const id = b.dataset.col;
            const c = state.collections.find((x) => x.id === id);
            const all = b.dataset.st === "all";
            closePopup();
            const ok = all ? await changeCollectionItems(id, [], keys) : await changeCollectionItems(id, keys, []);
            if (ok) gtoast(all ? `Removed ${keys.length} from “${c.name}”.` : `Added ${keys.length} to “${c.name}”.`);
        });
    }

    // ------------------------------------------------------- GO-TO-CREATE HELPERS
    function goCreate() {
        if (typeof switchView === "function") switchView("chat");
        if (typeof assistantPanelBridge === "function" && assistantPanelBridge) assistantPanelBridge(true);
    }
    function setChatText(text) {
        const input = $("assistant-input");
        if (!input) return;
        input.value = text;
        input.dispatchEvent(new Event("input", { bubbles: true }));
        input.focus();
    }
    async function toReference(it) {
        const res = await apiJson("/api/ah/outputs/to-reference", { method: "POST", body: JSON.stringify(refOf(it)) });
        if (!res || !res.filename) throw new Error((res && res.error) || "the copy could not be made");
        return res.filename;
    }
    async function attachToChat(items, quiet) {
        const imgs = items.filter((it) => !isVideo(it.name)).slice(0, 8);
        if (!imgs.length) { gtoast("Videos cannot be attached as references.", "error"); return 0; }
        let n = 0;
        for (const it of imgs) {
            try {
                const stored = await toReference(it);
                if (typeof addAttachment === "function") addAttachment([stored], "reference", it.name, "image");
                n += 1;
            } catch (err) {
                gtoast(`Could not attach ${it.name}: ${err && err.message || err}`, "error");
            }
        }
        glog(`Attached ${n} image(s) to the chat as references.`);
        if (n && !quiet) { goCreate(); gtoast(`Attached ${n} image${n === 1 ? "" : "s"} to the chat.`); }
        return n;
    }
    async function promptsOf(items, limit) {
        const out = [];
        for (const it of items.slice(0, limit || items.length)) {
            await fetchDetailsFor(it);
            const m = metaFor(it);
            out.push({ it, m });
        }
        return out;
    }
    async function moreLikeThese(items) {
        const n = await attachToChat(items, true);
        const rows = await promptsOf(items, 3);
        const lines = rows.map((r) => `- ${r.it.name}${r.m.prompt ? `: ${r.m.prompt.slice(0, 600)}` : ""}`);
        goCreate();
        setChatText(`Generate more images like ${items.length === 1 ? "this one" : `these ${items.length}`}. Keep the mood, character and quality, and vary the pose and framing.${n ? " The pictures are attached as references." : ""}\n${lines.join("\n")}`);
        gtoast("Prepared “More like this” in Create. Press send when ready.");
    }
    async function rerunWithNewSeeds(items) {
        const rows = await promptsOf(items, 6);
        const lines = rows.map((r) => `- ${r.it.name} | model ${r.m.model || "?"} | seed ${r.m.seed || "?"}${r.m.prompt ? ` | prompt: ${r.m.prompt.slice(0, 500)}` : ""}`);
        goCreate();
        setChatText(`Re-run ${items.length === 1 ? "this image" : `these ${items.length} images`} with NEW random seeds. Keep each prompt, model, LoRA stack and settings identical, change only the seed.\n${lines.join("\n")}`);
        gtoast("Prepared the re-run in Create. Press send when ready.");
    }
    async function animateItems(items) {
        const imgs = items.filter((it) => !isVideo(it.name));
        if (!imgs.length) { gtoast("These are already videos.", "error"); return; }
        if (imgs.length === 1 && typeof animateImageToVideo === "function") {
            await animateImageToVideo(imgs[0].name);
            return;
        }
        const n = await attachToChat(imgs, true);
        goCreate();
        setChatText(`Animate each of the ${n} attached images into a short, smooth video that starts from that image.`);
        gtoast("Prepared the animation request in Create. Press send when ready.");
    }

    // ------------------------------------------------------- SELECTION BAR
    const SEL_ACTIONS = [
        { id: "fav", icon: "heart", label: "Favourite", tip: "Favourite or unfavourite all selected" },
        { id: "collection", icon: "layers", label: "Collection", tip: "Add to a collection of your own" },
        { id: "album", icon: "image", label: "Background album", tip: "Save these as an album that rotates as your background" },
        { id: "session", icon: "chat", label: "To a session", tip: "Show these in a Create session's previews" },
        { id: "rate", icon: "star", label: "Rate", tip: "Give all selected the same star rating" },
        { id: "tag", icon: "tag", label: "Tag", tip: "Add words you can search for later" },
        { id: "attach", icon: "attach", label: "Attach to chat", tip: "Attach as references for the agent (up to 8)" },
        { id: "like", icon: "shuffle", label: "More like these", tip: "Ask the agent for more in the same style" },
        { id: "rerun", icon: "rotate", label: "Re-run, new seeds", tip: "Ask the agent to repeat these with new seeds" },
        { id: "animate", icon: "video", label: "Animate", tip: "Turn the selection into video(s)" },
        { id: "character", icon: "user", label: "To a character", tip: "Use as reference photos for a saved character" },
        { id: "training", icon: "brain", label: "To training set", tip: "Add to the photos used to train a person's LoRA" },
        { id: "compare", icon: "compare", label: "Compare", tip: "Compare two selected items side by side" },
        { id: "review", icon: "eye", label: "Quick review", tip: "Review just the selected images" },
        { id: "copyprompts", icon: "copy", label: "Copy prompts", tip: "Copy every selected prompt to the clipboard" },
        { id: "download", icon: "download", label: "Download", tip: "Copy to a folder or save as a .zip" },
        { id: "folder", icon: "folder", label: "Show in folder", tip: "Open the folder in Explorer" },
        { id: "publish", icon: "upload", label: "Publish", tip: "Publish to Civitai (asks to confirm)" },
        { id: "delete", icon: "trash", label: "Delete", tip: "Delete the selected images (confirms, then 8 s to undo)", danger: true },
    ];

    function buildSelectionBar() {
        const bar = $("ah-sel-bar");
        if (!bar || bar.dataset.built) return;
        bar.dataset.built = "1";
        bar.innerHTML =
            '<span class="ah-sel-count" id="ah-sel-count">0 selected</span>' +
            '<div class="ah-sel-actions">' +
            SEL_ACTIONS.map((a) => `<button type="button" class="ah-sel-btn${a.danger ? " danger" : ""}" data-sel="${a.id}"${a.id === "publish" ? ' id="ah-gal-batch-pub"' : ""} aria-label="${esc(a.label)}" data-tip="${esc(a.tip)}">${SVG[a.icon] || ""}<span>${esc(a.label)}</span></button>`).join("") +
            "</div>" +
            `<button type="button" class="ah-sel-x" id="ah-sel-x" aria-label="Clear selection" data-tip="Clear selection">${SVG.x}</button>`;
        bar.addEventListener("click", (e) => {
            const x = e.target.closest("#ah-sel-x");
            if (x) { state.selected.clear(); syncSelectionUi(); return; }
            const b = e.target.closest("[data-sel]");
            if (!b || b.disabled) return;
            runSelectionAction(b.dataset.sel, b);
        });
    }

    function updateSelectionBar() {
        const bar = $("ah-sel-bar");
        if (!bar) return;
        const items = selectedItems();
        const n = items.length;
        bar.hidden = !(state.selecting && n > 0);
        const c = $("ah-sel-count");
        if (c) c.textContent = `${n} selected`;
        const allFav = n > 0 && items.every((it) => state.favorites.has(it.name));
        bar.querySelectorAll("[data-sel]").forEach((b) => {
            const id = b.dataset.sel;
            if (id === "compare") b.disabled = n !== 2;
            else if (id === "fav") b.querySelector("span").textContent = allFav ? "Unfavourite" : "Favourite";
            if (id === "compare") b.dataset.tip = n === 2 ? "Compare the two selected items" : "Select exactly 2 items to compare";
        });
        bar.classList.toggle("on-heart", allFav);
    }

    async function runSelectionAction(id, btn) {
        const items = selectedItems();
        if (!items.length) { gtoast("Select at least one image first.", "error"); return; }
        glog(`Selection action '${id}' on ${items.length} image(s).`);
        try {
            if (id === "fav") {
                const allFav = items.every((it) => state.favorites.has(it.name));
                for (const it of items) await ensureFavorite(it.name, !allFav);
                gtoast(allFav ? `Removed ${items.length} from favourites.` : `Added ${items.length} to favourites.`);
            } else if (id === "collection") {
                openCollectionPopup(btn, items);
            } else if (id === "album") {
                openTextPopup(btn, {
                    title: "Save as background album", value: `Album ${new Date().toISOString().slice(0, 10)}`, cta: "Save album",
                    onSubmit: (name) => saveAsAlbum(items, name),
                });
            } else if (id === "session") {
                await openSessionPopup(btn, items);
            } else if (id === "rate") {
                openRatePopup(btn, items);
            } else if (id === "tag") {
                openTagPopup(btn, items);
            } else if (id === "attach") {
                await attachToChat(items);
            } else if (id === "like") {
                await moreLikeThese(items);
            } else if (id === "rerun") {
                await rerunWithNewSeeds(items);
            } else if (id === "animate") {
                await animateItems(items);
            } else if (id === "character") {
                await openCharacterPopup(btn, items);
            } else if (id === "training") {
                await addToTraining(items);
            } else if (id === "compare") {
                if (items.length !== 2) { gtoast("Select exactly 2 items to compare.", "error"); return; }
                openCompare([cmpSide(items[0]), cmpSide(items[1])]);
            } else if (id === "review") {
                await openQuickReview(`Selection (${items.length})`, items);
            } else if (id === "copyprompts") {
                await copyPrompts(items);
            } else if (id === "download") {
                openPopup(btn,
                    `<div class="ah-pop-title">Download ${items.length} image${items.length === 1 ? "" : "s"}</div>` +
                    `<button type="button" class="ah-pop-row-btn" data-dl="folder" role="menuitem"><span class="ah-pop-check">${SVG.folder}</span><span class="ah-pop-lbl">Copy to a new folder</span></button>` +
                    `<button type="button" class="ah-pop-row-btn" data-dl="zip" role="menuitem"><span class="ah-pop-check">${SVG.download}</span><span class="ah-pop-lbl">Save as one .zip</span></button>`
                ).addEventListener("click", (e) => {
                    const b = e.target.closest("[data-dl]");
                    if (!b) return;
                    closePopup();
                    exportItems(items, b.dataset.dl);
                });
            } else if (id === "folder") {
                await apiJson("/api/ah/outputs/open-folder", { method: "POST", body: JSON.stringify(refOf(items[0])) });
                if (items.length > 1) gtoast(`Opened the folder of the first image (${items.length} are selected).`);
            } else if (id === "publish") {
                openBatchPublishModal();
            } else if (id === "delete") {
                confirmDialog({
                    title: `Delete ${items.length} image${items.length === 1 ? "" : "s"}?`,
                    body: "They disappear now and are removed from disk after 8 seconds. Press Undo in the notice to bring them back before then.",
                    cta: `Delete ${items.length}`, danger: true, items,
                    onOk: () => scheduleDeleteBatch(items),
                });
            }
        } catch (err) {
            gtoast(`That did not work: ${err && err.message || err}`, "error");
            glog(`Selection action '${id}' failed: ${err && err.message || err}`, "error");
        }
    }

    async function exportItems(items, mode) {
        try {
            const res = await apiJson("/api/ah/outputs/export", { method: "POST", body: JSON.stringify({ items: items.map(refOf), mode }) });
            gtoast(mode === "zip" ? `Saved a zip of ${res.count} image(s): ${res.path}` : `Copied ${res.count} image(s) to ${res.path}`);
        } catch (err) {
            gtoast(`Download failed: ${err && err.message || err}`, "error");
        }
    }

    async function saveAsAlbum(items, name) {
        const imgs = items.filter((it) => !isVideo(it.name));
        if (!imgs.length) { gtoast("Videos cannot be background images.", "error"); return; }
        try {
            const resp = await fetch("/api/appearance/albums", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ name, images: imgs.map(refOf) }),
            });
            if (resp.status === 404 || resp.status === 405) {
                gtoast("Background albums are not available in this version of the app yet.", "error");
                glog("POST /api/appearance/albums returned " + resp.status + " (the album feature is not installed).", "warn");
                return;
            }
            const data = await resp.json().catch(() => ({}));
            if (!resp.ok || !data.ok) throw new Error(data.detail || data.error || `HTTP ${resp.status}`);
            const a = data.album || {};
            gtoast(`Saved the album “${a.name || name}” with ${a.count != null ? a.count : imgs.length} image(s). Pick it in Settings → background.`);
            glog(`Saved background album '${a.name || name}' (${a.count != null ? a.count : imgs.length} images).`);
        } catch (err) {
            gtoast(`Could not save the album: ${err && err.message || err}`, "error");
        }
    }

    async function openSessionPopup(anchor, items) {
        let list = [];
        try { list = (await apiJson("/api/sessions")).sessions || []; } catch (err) { gtoast("Could not load sessions.", "error"); return; }
        // sessions nothing has happened in are not listed (same rule as the Create page's list)
        list = list.filter((s) => s.empty !== true || !!(window.__ahSessionRevealed && window.__ahSessionRevealed(s.id)));
        const rows = list.slice(0, 14).map((s) => `<button type="button" class="ah-pop-row-btn" data-ses="${esc(s.id)}" role="menuitem"><span class="ah-pop-lbl">${esc(s.title)}</span><span class="ah-pop-n">${s.image_count || 0}</span></button>`).join("");
        const p = openPopup(anchor, `<div class="ah-pop-title">Show in a session</div>${rows || '<div class="ah-pop-empty">No sessions yet.</div>'}<div class="ah-pop-note">Adds the pictures to that session's preview strip.</div>`);
        p.addEventListener("click", async (e) => {
            const b = e.target.closest("[data-ses]");
            if (!b) return;
            const s = list.find((x) => x.id === b.dataset.ses);
            closePopup();
            if (!s) return;
            const urls = items.filter((it) => !isVideo(it.name)).map((it) => it.thumb ? `${it.thumb}&v=${it.mtime || 0}` : `${it.url}?v=${it.mtime || 0}`);
            if (!urls.length) { gtoast("Only pictures can be added to a session's preview strip, not videos.", "error"); return; }
            try {
                const reply = await apiJson(`/api/sessions/${encodeURIComponent(s.id)}`, { method: "PATCH", body: JSON.stringify({ add_thumbs: urls }) });
                const added = Number(reply && reply.added_new) || 0;
                gtoast(added ? `Added ${added} image(s) to “${s.title}”.` : `Nothing new to add: “${s.title}” already has those pictures.`);
                window.dispatchEvent(new CustomEvent("ah-sessions-changed"));
                glog(`Sent ${urls.length} image(s) to session '${s.title}' (${s.id}); ${added} were new.`);
            } catch (err) {
                gtoast(`Could not update the session: ${err && err.message || err}`, "error");
            }
        });
    }

    function openRatePopup(anchor, items) {
        const p = openPopup(anchor,
            `<div class="ah-pop-title">Rate ${items.length} item${items.length === 1 ? "" : "s"}</div>` +
            starsHtml(0) +
            '<div class="ah-pop-row"><button type="button" class="ah-gal-btn" data-star="0">Clear rating</button></div>');
        p.addEventListener("click", (e) => {
            const b = e.target.closest("[data-star]");
            if (!b) return;
            const n = Number(b.dataset.star);
            items.forEach((it) => setRating(it, n));
            closePopup();
            gtoast(n ? `Rated ${items.length} item(s) ${n}/10.` : "Cleared the ratings.");
            renderGallery();
        });
    }

    function openTagPopup(anchor, items) {
        const existing = Array.from(new Set(items.flatMap((it) => tagsOf(it)))).sort();
        const chips = existing.map((t) => `<button type="button" class="ah-pop-chip" data-rmtag="${esc(t)}" data-tip="Remove this tag from the selection">${esc(t)} ✕</button>`).join("");
        const p = openPopup(anchor,
            `<div class="ah-pop-title">Tag ${items.length} image${items.length === 1 ? "" : "s"}</div>` +
            (chips ? `<div class="ah-pop-chips">${chips}</div>` : "") +
            '<input type="text" class="ah-pop-input" id="ah-pop-input" maxlength="60" placeholder="Add tags, separated by commas" autocomplete="off" spellcheck="false">' +
            '<div class="ah-pop-row"><button type="button" class="ah-gal-btn" data-pop="cancel">Close</button><button type="button" class="ah-gal-btn accent" data-pop="ok">Add tags</button></div>');
        const inp = p.querySelector("#ah-pop-input");
        inp.focus();
        const save = () => saveJsonMap("ahImageTags", state.tags);
        const add = () => {
            const tags = inp.value.split(",").map((t) => t.trim().toLowerCase()).filter(Boolean);
            if (!tags.length) return;
            items.forEach((it) => { state.tags[K(it)] = Array.from(new Set(tagsOf(it).concat(tags))); });
            save();
            closePopup();
            gtoast(`Tagged ${items.length} image(s): ${tags.join(", ")}. Search for them in the gallery.`);
            glog(`Tagged ${items.length} image(s) with ${tags.join(", ")}.`);
        };
        p.querySelector('[data-pop="ok"]').addEventListener("click", add);
        p.querySelector('[data-pop="cancel"]').addEventListener("click", closePopup);
        inp.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); add(); } });
        p.addEventListener("click", (e) => {
            const b = e.target.closest("[data-rmtag]");
            if (!b) return;
            const t = b.dataset.rmtag;
            items.forEach((it) => { state.tags[K(it)] = tagsOf(it).filter((x) => x !== t); if (!state.tags[K(it)].length) delete state.tags[K(it)]; });
            save();
            b.remove();
        });
    }

    async function openCharacterPopup(anchor, items) {
        let chars = [];
        try { chars = (await apiJson("/api/characters")).characters || []; } catch (err) { gtoast("Could not load characters.", "error"); return; }
        const rows = chars.slice(0, 16).map((c) => `<button type="button" class="ah-pop-row-btn" data-char="${esc(c.id)}" role="menuitem"><span class="ah-pop-lbl">${esc(c.name || c.id)}</span><span class="ah-pop-n">${(c.reference_images || []).length}</span></button>`).join("");
        const p = openPopup(anchor, `<div class="ah-pop-title">Add as reference photos to…</div>${rows || '<div class="ah-pop-empty">No saved characters yet. Create one in Library.</div>'}`);
        p.addEventListener("click", async (e) => {
            const b = e.target.closest("[data-char]");
            if (!b) return;
            const c = chars.find((x) => String(x.id) === b.dataset.char);
            closePopup();
            if (!c) return;
            const refs = (c.reference_images || []).slice();
            let added = 0;
            for (const it of items.filter((x) => !isVideo(x.name))) if (!refs.includes(it.name)) { refs.push(it.name); added += 1; }
            try {
                const res = await apiJson(`/api/characters/${encodeURIComponent(c.id)}`, { method: "POST", body: JSON.stringify({ reference_images: refs }) });
                if (res && res.ok === false) throw new Error(res.error || "refused");
                gtoast(`Added ${added} reference photo(s) to ${c.name || "the character"}.`);
                glog(`Added ${added} reference image(s) to character '${c.name}'.`);
            } catch (err) {
                gtoast(`Could not update the character: ${err && err.message || err}`, "error");
            }
        });
    }

    async function addToTraining(items) {
        const imgs = items.filter((it) => !isVideo(it.name));
        let n = 0;
        for (const it of imgs) {
            try {
                const stored = await toReference(it);
                if (typeof trainingSelected !== "undefined" && trainingSelected && typeof trainingSelected.add === "function") trainingSelected.add(stored);
                n += 1;
            } catch (err) {
                glog(`Could not add ${it.name} to the training photos: ${err && err.message || err}`, "warn");
            }
        }
        try { if (typeof loadReferenceImages === "function") await loadReferenceImages(); if (typeof renderTrainingGrid === "function") renderTrainingGrid(); } catch { /* ignore */ }
        gtoast(`Added ${n} image(s) to the LoRA training photos. Open Library → Train a person to use them.`);
    }

    async function copyPrompts(items) {
        const rows = await promptsOf(items);
        const text = rows.map((r) => r.m.prompt).filter(Boolean).join("\n\n");
        if (!text) { gtoast("No prompts were found for these images.", "error"); return; }
        if (typeof copyToClipboard === "function") await copyToClipboard(text);
        else if (navigator.clipboard) await navigator.clipboard.writeText(text);
        gtoast(`Copied ${rows.filter((r) => r.m.prompt).length} prompt(s) to the clipboard.`);
    }

    // ------------------------------------------------------- TILE "..." MENU
    function openTileMenu(anchor, it) {
        const fav = state.favorites.has(it.name);
        const inSel = state.selected.has(K(it));
        const p = openPopup(anchor,
            `<button type="button" class="ah-pop-row-btn" data-m="fav" role="menuitem"><span class="ah-pop-check">${SVG.heart}</span><span class="ah-pop-lbl">${fav ? "Remove from favourites" : "Add to favourites"}</span></button>` +
            `<button type="button" class="ah-pop-row-btn" data-m="select" role="menuitem"><span class="ah-pop-check">${SVG.check}</span><span class="ah-pop-lbl">${inSel ? "Unselect" : "Select"}</span></button>` +
            `<button type="button" class="ah-pop-row-btn" data-m="collection" role="menuitem"><span class="ah-pop-check">${SVG.layers}</span><span class="ah-pop-lbl">Add to collection…</span></button>` +
            `<button type="button" class="ah-pop-row-btn" data-m="rate" role="menuitem"><span class="ah-pop-check">${SVG.star}</span><span class="ah-pop-lbl">Rate…</span></button>` +
            `<button type="button" class="ah-pop-row-btn" data-m="animate" role="menuitem"><span class="ah-pop-check">${SVG.video}</span><span class="ah-pop-lbl">Animate into a video</span></button>` +
            `<button type="button" class="ah-pop-row-btn" data-m="copy" role="menuitem"><span class="ah-pop-check">${SVG.copy}</span><span class="ah-pop-lbl">Copy prompt</span></button>` +
            (window.AHTimeline && window.AHTimeline.isFilm(it)
                ? `<button type="button" class="ah-pop-row-btn" data-m="timeline" role="menuitem"><span class="ah-pop-check">${SVG.layers}</span><span class="ah-pop-lbl">Open timeline</span></button>` +
                  `<button type="button" class="ah-pop-row-btn" data-m="shotclips" role="menuitem"><span class="ah-pop-check">${SVG.video}</span><span class="ah-pop-lbl">Shot clips</span></button>`
                : "") +
            `<button type="button" class="ah-pop-row-btn" data-m="save" role="menuitem"><span class="ah-pop-check">${SVG.download}</span><span class="ah-pop-lbl">Save a copy…</span></button>` +
            `<button type="button" class="ah-pop-row-btn" data-m="folder" role="menuitem"><span class="ah-pop-check">${SVG.folder}</span><span class="ah-pop-lbl">Show in folder</span></button>` +
            `<button type="button" class="ah-pop-row-btn danger" data-m="delete" role="menuitem"><span class="ah-pop-check">${SVG.trash}</span><span class="ah-pop-lbl">Delete</span></button>`,
            "ah-pop-menu");
        anchor.setAttribute("data-pop-anchor", "1");
        p.addEventListener("click", async (e) => {
            const b = e.target.closest("[data-m]");
            if (!b) return;
            const m = b.dataset.m;
            if (m === "collection") { openCollectionPopup(anchor, [it]); return; }
            if (m === "rate") { openRatePopup(anchor, [it]); return; }
            closePopup();
            try {
                if (m === "fav") await toggleFavorite(it.name);
                else if (m === "select") { setSelecting(true); toggleSelectKey(K(it)); state.lastClickedKey = K(it); syncSelectionUi(); }
                else if (m === "timeline" && window.AHTimeline) await window.AHTimeline.openForItem(it);
                else if (m === "shotclips" && window.AHTimeline) {
                    const r = await apiJson(`/api/films/by-file?path=${encodeURIComponent(String(it.url || "").replace(/^\/outputs\//, ""))}`);
                    if (r && r.group) await window.AHTimeline.showClips(r.group);
                }
                else if (m === "animate") await animateItems([it]);
                else if (m === "copy") await copyPrompts([it]);
                else if (m === "save") {
                    if (typeof saveOutputCopy === "function") await saveOutputCopy(it.name);
                    else await exportItems([it], "folder");
                } else if (m === "folder") await apiJson("/api/ah/outputs/open-folder", { method: "POST", body: JSON.stringify(refOf(it)) });
                else if (m === "delete") confirmDialog({
                    title: `Delete ${it.name}?`, body: "It disappears now and is removed from disk after 8 seconds. Press Undo in the notice to bring it back.",
                    cta: "Delete", danger: true, items: [it], onOk: () => scheduleDelete(it),
                });
            } catch (err) {
                gtoast(`That did not work: ${err && err.message || err}`, "error");
            }
        });
    }

    // ------------------------------------------------------- COMPARE (shared with the Experiments page)
    // sides: [{src, poster, isVideo, label, sub, name, date, note}], opts.onNote(side, text).
    // Images and videos; synced zoom + pan, side-by-side / swipe / flicker. The two media elements are built
    // once per opening, so switching style or flipping keeps the playback position.
    const CMP = {
        open: false, sides: [], opts: {}, mode: "side", zoom: 1, px: 0, py: 0, swipe: 50, flick: 0, timer: 0,
        videos: [], pending: 0, playing: false, scrubbing: false, sound: "off", token: 0, resume: [], dragged: false,
    };
    const VIDEO_SRC = /\.(mp4|webm)(\?|#|$)/i;
    function cmpSide(it) {
        return {
            src: `${it.url}?v=${it.mtime || 0}`, label: it.name, sub: it.date || "", name: it.name, date: it.date || "",
            isVideo: isVideo(it.name), poster: it.thumb ? `${it.thumb}&size=${VIEWER_PREVIEW_SIZE}&v=${it.mtime || 0}` : "",
        };
    }
    function cmpFileName(s) {
        if (s.name) return s.name;
        try { return decodeURIComponent(String(s.src || "").split(/[?#]/)[0].split("/").pop()) || String(s.label || "the file"); } catch { return String(s.label || "the file"); }
    }
    function cmpResetView() { CMP.zoom = 1; CMP.px = 0; CMP.py = 0; applyCompareTransform(); }
    function buildCompareDom() {
        if ($("ah-cmp")) return;
        const c = document.createElement("div");
        c.id = "ah-cmp";
        c.setAttribute("role", "dialog");
        c.setAttribute("aria-label", "Compare");
        c.tabIndex = -1;
        c.hidden = true;
        c.innerHTML =
            '<div class="ah-cmp-bar">' +
            '<button type="button" class="ah-v-btn" id="ah-cmp-close">' + SVG.left + 'Back</button>' +
            '<div class="ah-cmp-modes" role="tablist" aria-label="Compare style">' +
            '<button type="button" class="ah-cmp-mode on" data-cmode="side" data-tip="Both next to each other (stacked if the window is narrow)">Side by side</button>' +
            '<button type="button" class="ah-cmp-mode" data-cmode="swipe" data-tip="Drag the divider to reveal one over the other">Swipe</button>' +
            '<button type="button" class="ah-cmp-mode" data-cmode="flicker" data-tip="Flip between the two in the same spot · Space">Flicker</button>' +
            "</div>" +
            '<span class="ah-cmp-hint" id="ah-gcmp-hint">Scroll to zoom · drag to move · double-click to reset (both move together)</span>' +
            '<button type="button" class="ah-v-btn" id="ah-cmp-reset" data-tip="Reset zoom and position">Reset</button>' +
            "</div>" +
            '<div class="ah-cmp-stage side" id="ah-gcmp-stage">' +
            '<div class="ah-cmp-cell under" id="ah-cmp-a"></div><div class="ah-cmp-cell over" id="ah-cmp-b"></div>' +
            '<div class="ah-cmp-handle" id="ah-cmp-handle" role="slider" aria-label="Divider" tabindex="0" hidden></div>' +
            "</div>" +
            '<div class="ah-cmp-ctl" id="ah-cmp-ctl" hidden>' +
            '<button type="button" class="ah-cmp-btn" id="ah-cmp-play">Play</button>' +
            '<input type="range" id="ah-cmp-time" min="0" max="1000" step="1" value="0" aria-label="Timeline for both">' +
            '<span class="ah-cmp-clock" id="ah-cmp-clock"></span>' +
            '<span class="ah-cmp-sound" role="group" aria-label="Sound"><span>Sound</span>' +
            '<button type="button" class="ah-cmp-btn" data-sound="off">Off</button>' +
            '<button type="button" class="ah-cmp-btn" data-sound="0">A</button>' +
            '<button type="button" class="ah-cmp-btn" data-sound="1">B</button></span>' +
            "</div>" +
            '<div class="ah-cmp-sides" id="ah-cmp-sides"></div>';
        document.body.appendChild(c);
        $("ah-cmp-close").addEventListener("click", closeCompare);
        $("ah-cmp-reset").addEventListener("click", cmpResetView);
        c.querySelectorAll("[data-cmode]").forEach((b) => b.addEventListener("click", () => { CMP.mode = b.dataset.cmode; renderCompare(); }));
        $("ah-cmp-play").addEventListener("click", () => cmpPlay(!CMP.playing));
        const time = $("ah-cmp-time");
        time.addEventListener("input", () => { CMP.scrubbing = true; cmpSeek((Number(time.value) / 1000) * cmpDuration()); });
        time.addEventListener("change", () => { CMP.scrubbing = false; });
        c.querySelectorAll("[data-sound]").forEach((b) => b.addEventListener("click", () => {
            CMP.sound = b.dataset.sound === "off" ? "off" : Number(b.dataset.sound);
            cmpApplySound();
        }));
        const sides = $("ah-cmp-sides");
        sides.addEventListener("click", (e) => {
            const star = e.target.closest("[data-star]");
            const col = star && star.closest("[data-side]");
            if (!col) return;
            const s = CMP.sides[Number(col.dataset.side)];
            const it = { name: s.name, date: s.date || "" };
            const n = Number(star.dataset.star);
            setRating(it, getRating(it) === n ? 0 : n);
            paintStars(col.querySelector(".ah-stars10"), getRating(it));
            if (isAhOn() && state.loadedOnce) renderGallery();
        });
        sides.addEventListener("change", (e) => { if (e.target.closest(".ah-cmp-note")) cmpFlushNotes(); });
        window.addEventListener("ah-ratings-changed", () => {
            if (!CMP.open) return;
            sides.querySelectorAll("[data-side]").forEach((col) => {
                const s = CMP.sides[Number(col.dataset.side)];
                if (s && s.name) paintStars(col.querySelector(".ah-stars10"), getRating({ name: s.name, date: s.date || "" }));
            });
        });

        const stage = $("ah-gcmp-stage");
        const h = $("ah-cmp-handle");
        h.addEventListener("pointerdown", (e) => {
            e.preventDefault(); e.stopPropagation();
            try { h.setPointerCapture(e.pointerId); } catch { /* ignore */ }
            const mv = (ev) => { const r = stage.getBoundingClientRect(); cmpSetSwipe(((ev.clientX - r.left) / r.width) * 100); };
            const up = () => { h.removeEventListener("pointermove", mv); h.removeEventListener("pointerup", up); h.removeEventListener("pointercancel", up); };
            h.addEventListener("pointermove", mv); h.addEventListener("pointerup", up); h.addEventListener("pointercancel", up);
        });
        let drag = null;
        stage.addEventListener("wheel", (e) => {
            e.preventDefault();
            CMP.zoom = Math.max(0.5, Math.min(10, CMP.zoom * (e.deltaY < 0 ? 1.15 : 1 / 1.15)));
            if (CMP.zoom <= 1.01) { CMP.zoom = 1; CMP.px = 0; CMP.py = 0; }
            applyCompareTransform();
        }, { passive: false });
        // Touch: one finger pans, two fingers pinch (both move together).
        {
            const tp = new Map(); let base = null;
            const d2 = () => { const a = [...tp.values()]; return Math.hypot(a[0].x - a[1].x, a[0].y - a[1].y) || 1; };
            stage.addEventListener("pointerdown", (e) => {
                if (e.pointerType === "mouse" || e.target.closest(".ah-cmp-handle")) return;
                tp.set(e.pointerId, { x: e.clientX, y: e.clientY });
                try { stage.setPointerCapture(e.pointerId); } catch { /* ignore */ }
                base = { x: e.clientX, y: e.clientY, px: CMP.px, py: CMP.py, d: tp.size === 2 ? d2() : 0, z: CMP.zoom };
            });
            stage.addEventListener("pointermove", (e) => {
                if (!tp.has(e.pointerId) || !base) return;
                tp.set(e.pointerId, { x: e.clientX, y: e.clientY });
                if (tp.size >= 2) {
                    if (!base.d) base.d = d2(), base.z = CMP.zoom;
                    CMP.zoom = Math.max(1, Math.min(10, base.z * d2() / base.d));
                } else { CMP.px = base.px + (e.clientX - base.x); CMP.py = base.py + (e.clientY - base.y); }
                applyCompareTransform();
            });
            const up = (e) => { tp.delete(e.pointerId); base = tp.size ? base : null; if (tp.size === 1) { const a = [...tp.values()][0]; base = { x: a.x, y: a.y, px: CMP.px, py: CMP.py, d: 0, z: CMP.zoom }; } };
            stage.addEventListener("pointerup", up);
            stage.addEventListener("pointercancel", up);
        }
        stage.addEventListener("mousedown", (e) => {
            if (e.button !== 0 || e.target.closest(".ah-cmp-handle")) return;
            drag = { x: e.clientX, y: e.clientY, px: CMP.px, py: CMP.py };
            CMP.dragged = false;
            e.preventDefault();
        });
        window.addEventListener("mousemove", (e) => {
            if (!drag) return;
            if (Math.hypot(e.clientX - drag.x, e.clientY - drag.y) > 4) CMP.dragged = true;
            CMP.px = drag.px + (e.clientX - drag.x);
            CMP.py = drag.py + (e.clientY - drag.y);
            applyCompareTransform();
        });
        window.addEventListener("mouseup", () => { drag = null; });
        stage.addEventListener("dblclick", cmpResetView);
        stage.addEventListener("click", (e) => { if (CMP.mode === "flicker" && !CMP.dragged && !e.target.closest(".ah-cmp-handle")) { CMP.flick = 1 - CMP.flick; renderCompare(); } });
    }
    function applyCompareTransform() {
        const t = `translate(${CMP.px}px, ${CMP.py}px) scale(${CMP.zoom})`;
        document.querySelectorAll("#ah-cmp .ah-cmp-img").forEach((i) => { i.style.transform = t; });
    }
    function cmpSetSwipe(pct) {
        CMP.swipe = Math.max(2, Math.min(98, pct));
        const over = $("ah-cmp-b"), h = $("ah-cmp-handle");
        if (over) over.style.clipPath = CMP.mode === "swipe" ? `inset(0 0 0 ${CMP.swipe}%)` : "";
        if (h) h.style.left = `${CMP.swipe}%`;
    }
    // Applies the style only; never rebuilds the media.
    function renderCompare() {
        const stage = $("ah-gcmp-stage");
        if (!stage) return;
        document.querySelectorAll("#ah-cmp [data-cmode]").forEach((b) => b.classList.toggle("on", b.dataset.cmode === CMP.mode));
        stage.className = `ah-cmp-stage ${CMP.mode}`;
        [$("ah-cmp-a"), $("ah-cmp-b")].forEach((cell, i) => {
            const s = CMP.sides[i];
            cell.style.visibility = CMP.mode === "flicker" && i !== CMP.flick ? "hidden" : "";
            const cap = cell.querySelector(".ah-cmp-cap");
            if (cap && s) cap.textContent = `${i ? "B" : "A"} · ${s.label}${s.sub ? ` · ${s.sub}` : ""}`;
        });
        $("ah-cmp-handle").hidden = CMP.mode !== "swipe";
        cmpSetSwipe(CMP.swipe);
        applyCompareTransform();
    }
    function cmpFillCell(cell, s, token) {
        const vid = s.isVideo != null ? !!s.isVideo : (VIDEO_SRC.test(s.src || "") || VIDEO_SRC.test(s.name || ""));
        const media = document.createElement(vid ? "video" : "img");
        media.className = "ah-cmp-img";
        media.draggable = false;
        const cap = document.createElement("span");
        cap.className = "ah-cmp-cap";
        cell.replaceChildren(media, cap);
        let settled = false;
        const settle = () => {
            if (settled || token !== CMP.token) return;
            settled = true;
            CMP.pending -= 1;
            if (CMP.pending <= 0 && CMP.videos.length) cmpPlay(true);
        };
        media.addEventListener("error", () => {
            if (token !== CMP.token) return;
            const msg = document.createElement("div");
            msg.className = "ah-cmp-fail";
            msg.textContent = `Could not load ${cmpFileName(s)}. The file may be missing or damaged.`;
            media.replaceWith(msg);
            CMP.videos = CMP.videos.filter((v) => v !== media);
            glog(`Compare could not load ${cmpFileName(s)}.`, "warn");
            settle();
            cmpSyncControls();
        });
        if (vid) {
            media.muted = true;
            media.playsInline = true;
            media.preload = "auto";
            media.dataset.side = cell.id === "ah-cmp-a" ? "0" : "1";
            media.setAttribute("aria-label", s.label || cmpFileName(s));
            if (s.poster) media.poster = s.poster;
            CMP.videos.push(media);
            CMP.pending += 1;
            media.addEventListener("loadeddata", settle, { once: true });
            media.addEventListener("loadedmetadata", cmpSyncControls);
            media.addEventListener("ended", () => { if (token === CMP.token && CMP.playing && media === cmpMaster()) cmpRestart(); });
        } else {
            media.alt = s.label || "";
        }
        media.src = s.src || "";
    }
    function cmpLength(v) { return Number.isFinite(v.duration) ? v.duration : 0; }
    function cmpMaster() { return CMP.videos.reduce((m, v) => (!m || cmpLength(v) > cmpLength(m) ? v : m), null); }
    function cmpDuration() { const m = cmpMaster(); return m ? cmpLength(m) : 0; }
    function cmpStart(v) {
        const p = v.play();
        if (p && p.catch) p.catch((err) => {
            if (!CMP.open || !err || err.name === "AbortError") return;
            glog(`Compare could not play: ${err.message || err}`, "warn");
            CMP.playing = false;
            cmpSyncControls();
        });
    }
    function cmpPlay(on) {
        const m = cmpMaster();
        CMP.playing = !!on && !!m;
        if (CMP.playing) {
            if (m.ended) { cmpRestart(); return; }
            CMP.videos.forEach((v) => { if (v === m || m.currentTime < cmpLength(v) - 0.1) cmpStart(v); });
        } else {
            CMP.videos.forEach((v) => v.pause());
            if (m) CMP.videos.forEach((v) => { if (v !== m) v.currentTime = Math.min(m.currentTime, cmpLength(v)); });   // same frame when paused
        }
        cmpSyncControls();
    }
    function cmpRestart() {
        CMP.videos.forEach((v) => { v.currentTime = 0; v.playbackRate = 1; });
        if (CMP.playing) CMP.videos.forEach(cmpStart);
        cmpSyncControls();
    }
    function cmpSeek(t) {
        CMP.videos.forEach((v) => { v.currentTime = Math.max(0, Math.min(t, cmpLength(v) - 0.03)); });
        cmpSyncControls();
    }
    // Every 100 ms: the longest video leads; the other follows with small speed changes, a seek only if far off.
    function cmpTick() {
        const m = cmpMaster();
        if (!CMP.open || !m) return;
        cmpSyncControls();
        if (!CMP.playing || CMP.scrubbing || m.seeking) return;
        if (m.ended) { cmpRestart(); return; }
        CMP.videos.forEach((v) => {
            if (v === m || v.seeking) return;
            const len = cmpLength(v);
            if (!len || m.currentTime >= len - 0.05) return;   // the shorter one holds its last frame
            const diff = v.currentTime - m.currentTime;
            if (v.paused) {
                if (Math.abs(diff) > 0.05) v.currentTime = m.currentTime;
                cmpStart(v);
            } else if (Math.abs(diff) > 0.25) v.currentTime = m.currentTime;
            else v.playbackRate = Math.abs(diff) > 0.04 ? (diff > 0 ? 0.92 : 1.08) : 1;
        });
    }
    function cmpApplySound() {
        CMP.videos.forEach((v) => { v.muted = CMP.sound !== Number(v.dataset.side); });
        cmpSyncControls();
    }
    function cmpSyncControls() {
        const bar = $("ah-cmp-ctl");
        if (!bar) return;
        const m = cmpMaster();
        bar.hidden = !m;
        if (!m) return;
        $("ah-cmp-play").textContent = CMP.playing ? "Pause" : "Play";
        const len = cmpLength(m);
        if (!CMP.scrubbing) $("ah-cmp-time").value = String(len ? Math.round((m.currentTime / len) * 1000) : 0);
        $("ah-cmp-clock").textContent = `${m.currentTime.toFixed(1)} / ${len.toFixed(1)} s`;
        bar.querySelectorAll("[data-sound]").forEach((b) => {
            const key = b.dataset.sound === "off" ? "off" : Number(b.dataset.sound);
            b.classList.toggle("on", key === CMP.sound);
            b.disabled = key !== "off" && !CMP.videos.some((v) => Number(v.dataset.side) === key);
        });
    }
    function cmpBuildSides() {
        const box = $("ah-cmp-sides");
        const onNote = typeof CMP.opts.onNote === "function";
        box.hidden = !onNote && !CMP.sides.some((s) => s.name);
        box.innerHTML = box.hidden ? "" : CMP.sides.map((s, i) =>
            `<div class="ah-cmp-side" data-side="${i}"><div class="ah-cmp-side-head">${i ? "B" : "A"} · ${esc(s.label)}</div>` +
            (s.name ? starsHtml(getRating({ name: s.name, date: s.date || "" })) : "") +
            (onNote ? `<textarea class="ah-cmp-note" rows="2" maxlength="1200" placeholder="Note on ${i ? "B" : "A"}…" aria-label="Note for ${i ? "B" : "A"}">${esc(s.note || "")}</textarea>` : "") +
            "</div>").join("");
    }
    function cmpFlushNotes() {
        if (typeof CMP.opts.onNote !== "function") return;
        document.querySelectorAll("#ah-cmp .ah-cmp-side").forEach((col) => {
            const ta = col.querySelector(".ah-cmp-note");
            const s = CMP.sides[Number(col.dataset.side)];
            if (!ta || !s) return;
            const text = ta.value.trim();
            if (text === String(s.note || "").trim()) return;
            s.note = text;
            try { CMP.opts.onNote(s, text); } catch (e) { glog(`Compare note was not saved: ${e && e.message || e}`, "error"); }
        });
    }
    // Stops playback and releases the video files.
    function cmpRelease() {
        CMP.token += 1;
        clearInterval(CMP.timer);
        CMP.videos.forEach((v) => { v.pause(); v.removeAttribute("src"); v.removeAttribute("poster"); v.load(); });
        CMP.videos = []; CMP.pending = 0; CMP.playing = false; CMP.scrubbing = false;
        [$("ah-cmp-a"), $("ah-cmp-b")].forEach((cell) => { if (cell) cell.replaceChildren(); });
    }
    function openCompare(sides, opts) {
        if (!sides || sides.length < 2) { gtoast("Need two items to compare.", "error"); return; }
        buildCompareDom();
        if (CMP.open) cmpFlushNotes(); else {
            // Anything playing underneath is paused while comparing and resumed on close.
            CMP.resume = Array.from(document.querySelectorAll("video")).filter((v) => !v.paused && !v.closest("#ah-cmp"));
            CMP.resume.forEach((v) => v.pause());
        }
        cmpRelease();
        CMP.sides = sides.slice(0, 2).map((s) => ({ ...s }));
        CMP.opts = opts || {};
        CMP.open = true; CMP.zoom = 1; CMP.px = 0; CMP.py = 0; CMP.flick = 0; CMP.sound = "off";
        $("ah-cmp").hidden = false;
        const token = CMP.token;
        cmpFillCell($("ah-cmp-a"), CMP.sides[0], token);
        cmpFillCell($("ah-cmp-b"), CMP.sides[1], token);
        cmpBuildSides();
        renderCompare();
        cmpSyncControls();
        CMP.timer = setInterval(cmpTick, 100);
        $("ah-cmp").focus({ preventScroll: true });
        glog(`Compare opened: ${CMP.sides[0].label} vs ${CMP.sides[1].label} (${CMP.videos.length} video(s)).`);
    }
    function closeCompare() {
        if (!CMP.open) return;
        cmpFlushNotes();
        CMP.open = false;
        cmpRelease();
        const c = $("ah-cmp");
        if (c) c.hidden = true;
        CMP.resume.forEach((v) => { if (v.isConnected) v.play().catch(() => {}); });
        CMP.resume = [];
    }
    // While open, keys belong to the comparison only (nothing underneath reacts).
    function compareKey(e, typing) {
        if (e.key === "Tab" || e.ctrlKey || e.metaKey || e.altKey) return;
        e.stopImmediatePropagation();
        if (e.key === "Escape") { e.preventDefault(); closeCompare(); return; }
        if (typing || e.key !== " ") return;
        e.preventDefault();
        if (e.repeat) return;
        if (CMP.mode === "flicker") { CMP.flick = 1 - CMP.flick; renderCompare(); }
        else cmpPlay(!CMP.playing);
    }

    // --------------------------------------------------- FULL-SCREEN VIEWER
    // The More menu lists these ordered by how often YOU use them: clicks counted in the
    // [UI] lines of dashboard.log (server, /api/ah/viewer-usage) plus this window's own taps.
    // Details, Favorite, Publish and Delete live in the main bar, so they are not here.
    const MORE_ITEMS = [
        { id: "copy_prompt", icon: "copy", label: "Copy prompt", key: "C" },
        { id: "ask_ai", icon: "chat", label: "Ask the AI about this image", key: "A" },
        { id: "animate", icon: "video", label: "Animate into a video", key: "V" },
        { id: "save_ref", icon: "bookmark", label: "Save as reference", key: "S" },
        { id: "show_folder", icon: "folder", label: "Show in folder", key: "E" },
        { id: "more_like_this", icon: "shuffle", label: "More like this", key: "X" },
        { id: "vision", icon: "eye", label: "Analyze with AI Vision", key: "Shift A" },
        { id: "set_bg", icon: "image", label: "Set as background", key: "B" },
        { id: "rate", icon: "star", label: "Rate and give feedback", key: "1–9, 0" },
        { id: "save_recipe", icon: "book", label: "Save as a recipe", key: "Shift S" },
        { id: "save_copy", icon: "download", label: "Save a copy…", key: "Ctrl S" },
        { id: "compare_next", icon: "compare", label: "Compare with next", key: "K" },
        { id: "open_exp", icon: "layers", label: "Open this image's experiment", key: "", when: (it) => state.expKeys.has(K(it)) },
        { id: "copy_all", icon: "copy", label: "Copy the whole recipe", key: "" },
        { id: "rotate", icon: "rotate", label: "Rotate 90°", key: "R" },
        { id: "strip", icon: "rows", label: "Show / hide the filmstrip", key: "" },
        { id: "fullscreen", icon: "layers", label: "Full screen window", key: "F11", when: (it) => !isVideo(it.name) }, // videos have it on the player
        { id: "timeline", icon: "layers", label: "Open timeline", key: "", when: (it) => !!(window.AHTimeline && window.AHTimeline.isFilm(it)) },
        { id: "shot_clips", icon: "video", label: "Shot clips", key: "", when: (it) => !!(window.AHTimeline && window.AHTimeline.isFilm(it)) },
    ];
    const MORE_DEFAULT_ORDER = MORE_ITEMS.map((a) => a.id);

    function bumpMoreUsage(actionId) {
        state.moreUsage[actionId] = (Number(state.moreUsage[actionId]) || 0) + 1;
        saveJsonMap(STORAGE_MORE_USAGE, state.moreUsage);
    }

    async function loadViewerUsage() {
        if (state.usageLoaded) return;
        state.usageLoaded = true;
        try {
            const res = await apiJson("/api/ah/viewer-usage");
            state.usageServer = (res && res.counts) || {};
            glog(`Viewer usage for the More menu: ${JSON.stringify(state.usageServer)} (from ${((res && res.files) || []).length} log file(s)).`);
        } catch (err) {
            glog(`Could not read the viewer usage (${err && err.message || err}); the More menu keeps its default order.`, "warn");
        }
    }

    // Most used first; ties and never-used items keep the default order. Mirrors backend rank_viewer_items().
    function orderedMoreItems(it) {
        const total = (id) => (Number(state.usageServer[id]) || 0) + (Number(state.moreUsage[id]) || 0);
        return MORE_ITEMS.filter((a) => !a.when || (it && a.when(it)))
            .map((a) => ({ ...a, count: total(a.id), defIdx: MORE_DEFAULT_ORDER.indexOf(a.id) }))
            .sort((a, b) => (b.count - a.count) || (a.defIdx - b.defIdx));
    }

    // ---- custom video player (ah_player.js): replaces the native controls in the viewer and Quick Review
    function fpsForItem(it) {
        try {
            const m = it ? metaFor(it) : null;
            const f = Number(m && m.details && m.details.summary && m.details.summary.fps);
            return f > 0 ? f : 24;
        } catch { return 24; }
    }
    function attachViewerPlayer() {
        if (state.vPlayer || !window.AHPlayer) return;
        const vid = $("ah-v-video");
        if (!vid) return;
        state.vPlayer = window.AHPlayer.attach(vid, {
            host: $("ah-v-stage"),
            bottomClass: "ahp-host-v",
            barSlot: $("ah-v-pslot"),   // the controls share ONE bar with the bottom menu (#ah-v-shell)
            popAbove: $("ah-v-shell"),
            onBusyChange: () => { if (state.vOpen) applyZones(); },
            wordLabels: true,       // unusual buttons are named in words
            hideInfo: true,         // the clip facts live in Details
            idleMode: () => (state.vFull ? "always" : "never"), // full screen: the mouse cursor fades
            getFps: () => fpsForItem(currentViewerItem()),
            getName: () => (currentViewerItem() || {}).name || "video",
            onFullscreen: toggleViewerFullscreen,
            isFullscreen: () => !!state.vFull,
            onExtendFrame: async (timeS, setStatus) => {
                const it = currentViewerItem();
                const rel = it ? (it.date ? `${it.date}/${it.name}` : it.name) : "";
                if (!rel) return;
                if (setStatus) setStatus("Extracting frame...");
                try {
                    const res = await apiJson("/api/video/extend-frame", {
                        method: "POST",
                        body: JSON.stringify({ path: rel, time_s: Number(timeS || 0) }),
                    });
                    if (!res || !res.ok || !res.reference_image) throw new Error((res && res.detail) || "Could not extract frame");
                    if (setStatus) setStatus("");
                    if (typeof addAttachment === "function") addAttachment([res.reference_image], "reference", res.reference_image, "image");
                    closeAhViewer();
                    goCreate();
                    setChatText("Continue this video smoothly from this exact frame: ");
                    gtoast("Frame attached to Create — ready to extend.", "success");
                } catch (err) {
                    if (setStatus) { setStatus("Frame extract failed"); setTimeout(() => setStatus(""), 1800); }
                    gtoast(`Could not extend from frame: ${err?.message || String(err)}`, "error");
                }
            },
            onApplyGrade: async (presetId, presetLabel, setStatus) => {
                const it = currentViewerItem();
                const rel = it ? (it.date ? `${it.date}/${it.name}` : it.name) : "";
                if (!rel) return;
                if (setStatus) setStatus(`Grading with ${presetLabel}...`);
                try {
                    const res = await apiJson("/api/video/grade", {
                        method: "POST",
                        body: JSON.stringify({ path: rel, preset: presetId }),
                    });
                    if (!res || !res.ok) throw new Error((res && res.detail) || "Color grading failed");
                    if (setStatus) { setStatus("Saved graded clip"); setTimeout(() => setStatus(""), 1800); }
                    gtoast(`Saved graded clip: ${res.filename || ""}`, "success");
                    if (typeof refreshGallery === "function") refreshGallery();
                } catch (err) {
                    if (setStatus) { setStatus("Grade failed"); setTimeout(() => setStatus(""), 1800); }
                    gtoast(`Color grade failed: ${err?.message || String(err)}`, "error");
                }
            },
            // the first decoded frame feeds the blurred ambient glow, so a video glows like a picture
            onAmbient: (url) => {
                const it = currentViewerItem();
                const amb = $("ah-v-amb-img");
                if (amb && it && isVideo(it.name)) { amb.src = url; amb.style.visibility = ""; }
            },
        });
    }
    function attachQuickReviewPlayer() {
        if (state.qrPlayer || !window.AHPlayer) return;
        const vid = $("ah-qr-video");
        const host = vid && vid.parentNode;
        if (!vid || !host) return;
        state.qrPlayer = window.AHPlayer.attach(vid, {
            host,
            bottomClass: "ahp-host-qr",
            fitToMedia: true,
            reserved: ["k"], // K = Keep in Quick Review; Space still plays / pauses
            getFps: () => fpsForItem(state.qrList[state.qrIndex]),
            getName: () => (state.qrList[state.qrIndex] || {}).name || "video",
            onFullscreen: toggleViewerFullscreen,
            isFullscreen: () => !!state.vFull,
        });
    }

    function buildViewerDom() {
        if ($("ah-viewer")) return;
        const v = document.createElement("div");
        v.id = "ah-viewer";
        v.setAttribute("role", "dialog");
        v.setAttribute("aria-label", "Image viewer");
        v.hidden = true;
        v.innerHTML =
            // Ambient fill: the same picture, cover-scaled, blurred and darkened, behind everything,
            // so a picture that does not fill the window never shows the app behind it.
            '<div class="ah-v-ambient" id="ah-v-ambient" aria-hidden="true"><img id="ah-v-amb-img" alt=""></div>' +
            // The picture fills the window; the pills and the bottom menu lie over it and hide.
            '<div class="ah-v-main" id="ah-v-main">' +
            '<div class="ah-v-strip" id="ah-v-strip" aria-label="Filmstrip"></div>' +
            '<div class="ah-v-stage" id="ah-v-stage"><div class="ah-v-view" id="ah-v-view">' +
            '<img class="ah-v-media" id="ah-v-img" alt="Generated image">' +
            '<video class="ah-v-media" id="ah-v-video" muted loop playsinline hidden></video>' +
            "</div></div>" +
            '<div class="ah-v-resizer" id="ah-v-resizer" hidden data-tip="Drag to resize the panel"></div>' +
            '<aside class="ah-v-details" id="ah-v-details" aria-label="Generation recipe" hidden>' +
            '<div class="ah-v-details-head">Generation recipe</div>' +
            '<div class="ah-v-details-body" id="ah-v-details-body"></div>' +
            '<div class="ah-v-details-actions">' +
            '<button type="button" class="ah-gal-btn" id="ah-v-dcopy" data-tip="Copy the prompt to the clipboard">Copy prompt</button>' +
            '<button type="button" class="ah-gal-btn" id="ah-v-dcopyall" data-tip="Copy the whole recipe to the clipboard">Copy all</button>' +
            "</div></aside>" +
            // Only shown when the viewer was opened from an experiment.
            '<aside class="ah-v-exp" id="ah-v-exp" aria-label="Your rating for this experiment result" hidden>' +
            '<div class="ah-v-details-head">Your rating</div>' +
            '<div id="ah-v-exp-info"></div>' +
            '<div id="ah-v-exp-stars"></div>' +
            '<div class="ah-v-dkey ah-v-exp-fbkey">Feedback</div>' +
            '<textarea class="ah-v-textarea" id="ah-v-exp-note" rows="3" placeholder="Your note…" aria-label="Your note on this result"></textarea>' +
            '<p class="ah-v-hint">Saved as you type, on the experiment card too. Nothing is sent until you press Send on the experiment.</p>' +
            "</aside>" +
            "</div>" +
            // Overlay chrome: hidden at rest, revealed by pointer zones (see applyZones).
            '<div class="ah-v-pill ah-v-pill-l" id="ah-v-pill-l">' +
            `<button type="button" class="ah-v-btn" id="ah-v-back" data-tip="Close the viewer · Esc">${SVG.left}Back</button>` +
            '<span class="ah-v-title" id="ah-v-title">—</span>' +
            '<span class="ah-v-chip" id="ah-v-rate-chip" hidden></span>' +
            '<span class="ah-v-pos" id="ah-v-pos">0 of 0</span>' +
            "</div>" +
            '<div class="ah-v-pill ah-v-pill-r" id="ah-v-pill-r">' +
            '<span class="ah-v-zoom" role="group" aria-label="Zoom">' +
            '<button type="button" class="ah-v-btn ah-v-zbtn" id="ah-v-zout" aria-label="Zoom out" data-tip="Zoom out · scroll down">−</button>' +
            '<button type="button" class="ah-v-btn ah-v-zbtn" id="ah-v-zfit" data-tip="Fit to window · double-click the image">Fit</button>' +
            '<span class="ah-v-zpct" id="ah-v-zoom-chip">100%</span>' +
            '<button type="button" class="ah-v-btn ah-v-zbtn" id="ah-v-zin" aria-label="Zoom in" data-tip="Zoom in · scroll up">+</button>' +
            "</span></div>" +
            '<div id="ah-v-compare" hidden></div>' +
            '<div id="ah-v-subpanel" hidden></div>' +
            '<div id="ah-v-edit-pop" role="dialog" aria-label="Edit image" hidden>' +
            '<div class="ah-v-edit-in"><div class="ah-v-edit-title">Edit image</div>' +
            '<textarea class="ah-v-textarea" id="ah-v-edit-text" rows="3" placeholder="Describe what to change — leave empty and the agent will find and fix flaws"></textarea>' +
            '<div class="ah-v-edit-hint">Enter to submit · Shift+Enter for a new line · Esc to close</div>' +
            '<div class="ah-v-sub-actions"><button type="button" class="ah-gal-btn" id="ah-v-edit-cancel">Cancel</button>' +
            '<button type="button" class="ah-gal-btn accent" id="ah-v-edit-go">Submit</button></div></div></div>' +
            '<div class="ah-v-dock-wrap" id="ah-v-dock-wrap">' +
            '<div id="ah-v-more-menu" role="menu" aria-label="More actions" hidden></div>' +
            // images: the shell is not there at all (display:contents); videos: player controls + clips + menu, one bar
            '<div class="ah-v-shell" id="ah-v-shell"><div id="ah-v-pslot" hidden></div>' +
            '<div class="ah-v-dock" id="ah-v-dock" role="toolbar" aria-label="Image actions">' +
            `<button type="button" class="ah-v-btn" id="ah-v-prev" aria-label="Previous" data-tip="Previous · ←" style="padding:0 14px">${SVG.left}Previous</button>` +
            `<button type="button" class="ah-v-btn" id="ah-v-fav" data-tip="Favorite · F">${SVG.heart}Favorite</button>` +
            `<button type="button" class="ah-v-btn" id="ah-v-details-btn" aria-pressed="false" data-tip="Show the full generation recipe · I">${SVG.info}Details</button>` +
            '<button type="button" class="ah-v-btn" id="ah-v-clips-btn" aria-controls="ah-v-clips" aria-expanded="false" data-tip="Show or hide the clips of this video" hidden>Clips</button>' +
            `<button type="button" class="ah-v-btn" id="ah-v-edit" aria-expanded="false" data-tip="Ask the agent to change or fix this picture">${SVG.edit || SVG.info}Edit image</button>` +
            `<button type="button" class="ah-v-btn" id="ah-v-pub" data-tip="Publish to Civitai · P">${SVG.upload}Publish</button>` +
            `<button type="button" class="ah-v-btn del" id="ah-v-del" data-tip="Delete · Del · undo for 8 s">${SVG.trash}Delete</button>` +
            `<button type="button" class="ah-v-btn" id="ah-v-more" aria-haspopup="menu" aria-expanded="false" data-tip="More actions · M">${SVG.more}More</button>` +
            `<button type="button" class="ah-v-btn" id="ah-v-full" aria-pressed="false" aria-label="Full screen" data-tip="Full screen · F11">${SVG.full}</button>` +
            `<button type="button" class="ah-v-btn" id="ah-v-next" aria-label="Next" data-tip="Next · →" style="padding:0 14px">Next${SVG.right}</button>` +
            "</div></div>" +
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
        $("ah-v-details-btn").addEventListener("click", () => toggleViewerDetails());
        $("ah-v-clips-btn").addEventListener("click", () => { if (window.AHFilmClips) { window.AHFilmClips.toggle(); applyZones(); } });
        $("ah-v-dcopy").addEventListener("click", copyViewerPrompt);
        $("ah-v-dcopyall").addEventListener("click", copyViewerRecipe);
        $("ah-v-pub").addEventListener("click", () => openSubpanel("publish"));
        $("ah-v-edit").addEventListener("click", (e) => { e.stopPropagation(); toggleEditPopover(); });
        $("ah-v-edit-cancel").addEventListener("click", () => toggleEditPopover(false));
        $("ah-v-edit-go").addEventListener("click", submitEditImage);
        $("ah-v-edit-text").addEventListener("keydown", (e) => {
            if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submitEditImage(); }
            else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); toggleEditPopover(false); }
        });
        $("ah-v-del").addEventListener("click", deleteCurrentViewerItem);
        $("ah-v-more").addEventListener("click", (e) => {
            e.stopPropagation();
            toggleMoreMenu();
        });
        $("ah-v-full").addEventListener("click", toggleViewerFullscreen);
        wireExpPanel();
        wireViewerZones(v);
        wireMediaFit();
        $("ah-v-video").addEventListener("loadedmetadata", () => { if (state.vDetailsOpen) renderViewerDetails(); });
        $("ah-v-zin").addEventListener("click", () => viewerZoomBy(1.2));
        $("ah-v-zout").addEventListener("click", () => viewerZoomBy(1 / 1.2));
        $("ah-v-zfit").addEventListener("click", viewerResetView);
        attachViewerPlayer();

        // Stage: wheel zoom to the cursor, drag to move, double-click resets zoom AND position.
        const stage = $("ah-v-stage");
        stage.addEventListener("wheel", (e) => {
            if (!state.vOpen || state.vCompareOpen) return;
            e.preventDefault();
            viewerZoomBy(e.deltaY < 0 ? 1.15 : 1 / 1.15, e.clientX, e.clientY);
        }, { passive: false });
        stage.addEventListener("dblclick", (e) => {
            if (!state.vOpen) return;
            e.preventDefault();
            viewerResetView();
            glog("Viewer: double-click reset the zoom and position.");
        });

        // Touch: pinch to zoom, drag to pan when zoomed, swipe left/right = next/previous, swipe down = close,
        // double-tap = reset, a single tap reveals the bars for a few seconds.
        {
            const ptrs = new Map();
            let g = null, lastTap = { t: 0, x: 0, y: 0 };
            const dist = () => { const a = [...ptrs.values()]; return Math.hypot(a[0].x - a[1].x, a[0].y - a[1].y) || 1; };
            const mid = () => { const a = [...ptrs.values()]; return { x: (a[0].x + a[1].x) / 2, y: (a[0].y + a[1].y) / 2 }; };
            stage.addEventListener("pointerdown", (e) => {
                if (e.pointerType === "mouse" || !state.vOpen || state.vCompareOpen) return;
                if (e.target.tagName === "VIDEO") return;
                ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY });
                try { stage.setPointerCapture(e.pointerId); } catch { /* ignore */ }
                if (ptrs.size === 1) g = { x0: e.clientX, y0: e.clientY, t0: Date.now(), px: state.vPanX, py: state.vPanY, moved: false, pinch: false };
                else if (ptrs.size === 2 && g) { g.pinch = true; g.moved = true; g.d = dist(); g.m = mid(); }
            });
            stage.addEventListener("pointermove", (e) => {
                if (!ptrs.has(e.pointerId) || !g) return;
                ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY });
                if (ptrs.size >= 2 && g.pinch) {
                    const d = dist(), m = mid();
                    viewerZoomBy(d / g.d, m.x, m.y);
                    state.vPanX += m.x - g.m.x; state.vPanY += m.y - g.m.y;
                    g.d = d; g.m = m;
                    applyViewerTransform();
                    return;
                }
                const dx = e.clientX - g.x0, dy = e.clientY - g.y0;
                if (Math.hypot(dx, dy) > 10) g.moved = true;
                if (state.vZoom > 1.02) {
                    state.vPanX = g.px + dx; state.vPanY = g.py + dy;
                    applyViewerTransform();
                }
            });
            const endPtr = (e) => {
                if (!ptrs.has(e.pointerId)) return;
                const gg = g;
                ptrs.delete(e.pointerId);
                try { stage.releasePointerCapture(e.pointerId); } catch { /* ignore */ }
                if (ptrs.size) { if (gg && ptrs.size === 1) { const a = [...ptrs.values()][0]; gg.x0 = a.x; gg.y0 = a.y; gg.px = state.vPanX; gg.py = state.vPanY; } return; }
                g = null;
                if (!gg || e.type === "pointercancel") return;
                const dx = e.clientX - gg.x0, dy = e.clientY - gg.y0, dt = Date.now() - gg.t0;
                if (gg.pinch) { glog(`Viewer touch: pinch zoom now ${Math.round(state.vZoom * 100)}%.`); return; }
                if (state.vZoom <= 1.02 && gg.moved) {
                    if (Math.abs(dx) > 60 && Math.abs(dx) > Math.abs(dy) * 1.5) { glog(`Viewer touch: swipe ${dx < 0 ? "left, next" : "right, previous"} image.`); stepAhViewer(dx < 0 ? 1 : -1); }
                    else if (dy > 90 && dy > Math.abs(dx) * 1.5) { glog("Viewer touch: swipe down closed the viewer."); closeAhViewer(); }
                    return;
                }
                if (!gg.moved && dt < 350) {
                    const now = Date.now();
                    if (now - lastTap.t < 340 && Math.hypot(e.clientX - lastTap.x, e.clientY - lastTap.y) < 36) {
                        lastTap.t = 0; viewerResetView(); glog("Viewer touch: double-tap reset the zoom and position.");
                    } else { lastTap = { t: now, x: e.clientX, y: e.clientY }; revealViewerBars(3500); }
                }
            };
            stage.addEventListener("pointerup", endPtr);
            stage.addEventListener("pointercancel", endPtr);
        }

        let dragging = false, startX = 0, startY = 0, baseX = 0, baseY = 0, moved = false;
        stage.addEventListener("mousedown", (e) => {
            moved = false;
            if ((e.target === stage || e.target === $("ah-v-view")) && state.vMoreOpen) { toggleMoreMenu(false); return; }
            if (state.vZoom <= 1 || e.button !== 0) return;
            const media = currentViewerMediaEl();
            if (!media || (e.target !== media && e.target !== $("ah-v-view"))) return;
            dragging = true;
            startX = e.clientX; startY = e.clientY;
            baseX = state.vPanX; baseY = state.vPanY;
            media.classList.add("dragging");
            e.preventDefault();
        });
        window.addEventListener("mousemove", (e) => {
            if (!dragging) return;
            moved = true;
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
        // A click on the empty area around the picture (not zoomed in) closes the viewer, like the old one.
        stage.addEventListener("click", (e) => {
            if (e.target !== $("ah-v-view") || moved || state.vMoreOpen || state.vSubpanel) return;
            // shrunk below the window: a click beside the picture closes. At full size a click beside a video plays / pauses it.
            if (state.vZoom < 1) closeAhViewer();
            else if (state.vZoom === 1 && isVideo((currentViewerItem() || {}).name || "") && state.vPlayer && state.vPlayer.togglePlay) state.vPlayer.togglePlay();
        });
        v.addEventListener("click", (e) => {
            if (state.vMoreOpen && !e.target.closest("#ah-v-more-menu") && !e.target.closest("#ah-v-more")) {
                toggleMoreMenu(false);
            }
        });

        // Drag the edge of the recipe panel to resize it (width is remembered, same key as the old viewer).
        const rz = $("ah-v-resizer");
        let rdrag = null;
        const savedW = parseInt(localStorage.getItem("viewerPaneWidth") || "", 10);
        if (savedW >= 260 && savedW <= 640) v.style.setProperty("--ah-pane-w", savedW + "px");
        rz.addEventListener("pointerdown", (e) => {
            const pane = $("ah-v-details");
            rdrag = { x: e.clientX, w: pane.getBoundingClientRect().width };
            try { rz.setPointerCapture(e.pointerId); } catch { /* ignore */ }
            e.preventDefault();
        });
        rz.addEventListener("pointermove", (e) => {
            if (!rdrag) return;
            const w = Math.min(640, Math.max(260, Math.round(rdrag.w + (rdrag.x - e.clientX))));
            v.style.setProperty("--ah-pane-w", w + "px");
        });
        const endDrag = () => {
            if (!rdrag) return;
            rdrag = null;
            const w = parseInt(v.style.getPropertyValue("--ah-pane-w"), 10) || 360;
            try { localStorage.setItem("viewerPaneWidth", String(w)); } catch { /* ignore */ }
            applyViewerTransform();
        };
        rz.addEventListener("pointerup", endDrag);
        rz.addEventListener("pointercancel", endDrag);

        state.vStripHidden = (() => { try { return localStorage.getItem("viewerStripHidden") === "1"; } catch { return false; } })();
    }

    // ---- hover zones: the pills and the bottom menu are hidden at rest and shown only while the pointer is near them.
    const ZONE_PAD = 140;          // px of invisible margin around the bottom menu
    let zoneHideTimer = 0, zoneHold = 0, lastPtr = { x: -1, y: -1 }, kbFocus = false;
    function pointInRectPad(x, y, el, pad) {
        if (!el) return false;
        const r = el.getBoundingClientRect();
        if (!r.width) return false;
        return x >= r.left - pad && x <= r.right + pad && y >= r.top - pad && y <= r.bottom + pad;
    }
    function viewerWants(x, y) {
        if (x < 0 || y < 0) return { left: false, right: false, bottom: false, any: false }; // pointer is outside the window
        const w = innerWidth, h = innerHeight;
        const left = pointInRectPad(x, y, $("ah-v-pill-l"), 60) || (y < 120 && x < Math.max(520, ($("ah-v-pill-l") ? $("ah-v-pill-l").getBoundingClientRect().right : 0) + 80));
        const right = pointInRectPad(x, y, $("ah-v-pill-r"), 60) || (y < 120 && x > w - 360);
        const shell = $("ah-v-shell"); // the combined video bar; images have only the dock
        const dock = shell && shell.classList.contains("video") ? shell : $("ah-v-dock");
        const dr = dock ? dock.getBoundingClientRect() : null;
        const bottom = !!dr && dr.width > 0 && y > Math.min(h - 150, dr.top - 40) && x >= dr.left - ZONE_PAD && x <= dr.right + ZONE_PAD;
        return { left, right, bottom, any: left || right || bottom };
    }
    function viewerHoldOpen() {
        // Keyboard focus keeps the bars up; a button that was only clicked with the mouse does not.
        const a = document.activeElement;
        const inBars = !!(kbFocus && a && a.closest && a.closest("#ah-viewer .ah-v-pill, #ah-viewer .ah-v-dock-wrap"));
        // a player popover, a timeline drag or the open clips strip holds the bar like an open menu
        const playerBusy = !!(state.vPlayer && state.vPlayer.isBusy && state.vPlayer.isBusy());
        const clipsOpen = !state.vFull && !!(window.AHFilmClips && window.AHFilmClips.isOpen && window.AHFilmClips.isOpen());
        return state.vMoreOpen || !!state.vSubpanel || state.vEditOpen || inBars || playerBusy || clipsOpen || Date.now() < zoneHold;
    }
    function setBars(l, r, b) {
        const v = $("ah-viewer");
        if (!v) return;
        v.classList.toggle("show-l", !!l);
        v.classList.toggle("show-r", !!r);
        v.classList.toggle("show-b", !!b);
    }
    function applyZones() {
        const v = $("ah-viewer");
        if (!v) return;
        const want = viewerWants(lastPtr.x, lastPtr.y);
        const hold = viewerHoldOpen();
        clearTimeout(zoneHideTimer);
        const cur = { l: v.classList.contains("show-l"), r: v.classList.contains("show-r"), b: v.classList.contains("show-b") };
        // Show at once; hide after a short delay so the bar never flickers at the zone edge.
        if (want.any || hold) setBars(cur.l || want.left || hold, cur.r || want.right || hold, cur.b || want.bottom || hold);
        if (!hold) {
            zoneHideTimer = setTimeout(() => {
                const w2 = viewerWants(lastPtr.x, lastPtr.y);
                if (viewerHoldOpen()) return;
                setBars(w2.left, w2.right, w2.bottom);
            }, 320);
        } else if (Date.now() < zoneHold) {
            // A timed reveal (viewer just opened, a key press, a tap): the clearTimeout above cancelled its
            // re-check, so schedule a new one for when the reveal ends, or the bars stayed up at rest (2026-12-18).
            zoneHideTimer = setTimeout(applyZones, zoneHold - Date.now() + 20);
        }
    }
    function revealViewerBars(ms) {
        if (state.vPlayer && state.vPlayer.wake) state.vPlayer.wake();
        zoneHold = Date.now() + (ms || 2200);
        setBars(true, true, true);
        clearTimeout(zoneHideTimer);
        zoneHideTimer = setTimeout(applyZones, (ms || 2200) + 20);
    }
    function wireViewerZones(v) {
        v.addEventListener("mousemove", (e) => { lastPtr = { x: e.clientX, y: e.clientY }; applyZones(); });
        v.addEventListener("mouseleave", () => { lastPtr = { x: -1, y: -1 }; applyZones(); });
        v.addEventListener("touchstart", () => revealViewerBars(3200), { passive: true });
        v.addEventListener("mousedown", () => { kbFocus = false; }, true);
        document.addEventListener("keydown", (e) => { if (e.key === "Tab" && state.vOpen) { kbFocus = true; revealViewerBars(); } }, true); // shown first, so Tab can land on them
        v.addEventListener("focusin", (e) => { if (e.target.matches && e.target.matches(":focus-visible")) revealViewerBars(2600); });
        v.addEventListener("focusout", () => setTimeout(() => { if (state.vOpen) applyZones(); }, 0));
    }
    function applyFullscreenLayout() {
        const v = $("ah-viewer");
        if (!state.vFull) state.vFullDetails = false;
        if (v) {
            v.classList.toggle("is-full", !!state.vFull);
            v.classList.toggle("full-details", !!state.vFullDetails);
        }
        if (state.vPlayer && state.vPlayer.layout) { state.vPlayer.layout(); state.vPlayer.wake(); }
    }

    // ---- experiment results: score and note, using the experiment card's own storage and functions
    function expEntry(it) { return (state.vExp && it && state.vExp.get(it.name)) || null; }
    // The page that opened the viewer may bring its own store (Experiments page); otherwise the Create page's.
    function expApi() { const c = window.AHCreate; return state.vExpApi || (c && c.experimentFeedback) || null; }
    function renderExpPanel() {
        const pane = $("ah-v-exp");
        if (!pane) return;
        const x = expEntry(currentViewerItem()), api = expApi(), on = !!(x && api);
        if (on && pane.hidden) pane.classList.add("enter");
        pane.hidden = !on;
        const v = $("ah-viewer");
        if (v) v.classList.toggle("has-exp", on);
        if (!on) return;
        // A page that does not hold the models and settings itself gives a way to fetch them, once per picture.
        if (typeof x.fill === "function") {
            const fill = x.fill;
            x.fill = null;
            fill().then((more) => { Object.assign(x, more); if (expEntry(currentViewerItem()) === x) renderExpPanel(); })
                .catch((err) => {
                    glog(`Could not load the models and settings of ${x.name}: ${err && err.message || err}`);
                    if (expEntry(currentViewerItem()) === x) gtoast("Could not load this result's models and settings.", "error");
                });
        }
        const info = $("ah-v-exp-info"), html = expInfoHtml(x);
        if (info.__html !== html) { info.innerHTML = html; info.__html = html; }   // untouched when nothing changed, so a text selection stays
        const box = $("ah-v-exp-stars"), score = api.getScore(x.name, x.date);
        if (!box.firstChild) box.innerHTML = starsHtml(score);
        else paintStars(box.firstChild, score);
        const note = $("ah-v-exp-note");
        const moved = note.dataset.xpFor !== x.name;
        if (moved || note !== document.activeElement) {
            const text = api.getNote(x.name);
            if (note.value !== text) note.value = text;
            note.dataset.xpFor = x.name;
        }
        if (moved) pane.scrollTop = 0;
        growExpNote();
    }
    // The opening page's separate fields; a page that only has a one-line label shows it under "What is being tested".
    function expInfoHtml(x) {
        const sec = (title, body) => body ? `<section class="ah-v-exp-sec"><div class="ah-v-dkey">${esc(title)}</div>${body}</section>` : "";
        const text = (t) => `<div class="ah-v-dval">${esc(t)}</div>`;
        const rows = (list) => {
            const kept = (list || []).filter((r) => r[1] !== "" && r[1] != null);
            return kept.length ? `<div class="ah-v-exp-grid">` + kept.map((r) => `<span class="ah-v-exp-k">${esc(r[0])}</span><span class="ah-v-exp-v">${esc(r[1])}</span>`).join("") + `</div>` : "";
        };
        const tags = (x.role ? `<span class="ah-v-exp-tag">${esc(x.role)}</span>` : "") + (x.eid ? `<span class="ah-v-exp-tag">ID ${esc(x.eid)}</span>` : "");
        const full = x.intent !== undefined;
        return `<div class="ah-v-exp-tags">${tags || `<span class="ah-v-exp-tag">${esc(x.name)}</span>`}</div>` +
            (full ? sec("Intent", x.intent ? text(x.intent) : `<div class="ah-v-dval ah-v-exp-none">The agent gave no intent</div>`) : "") +
            sec("What is being tested", full ? rows([["Testing", x.variable], ["This result", x.value]]) : (x.label ? text(x.label) : "")) +
            sec("Models", rows(x.models)) + sec("Settings", rows(x.settings));
    }
    // CSS grows the note box by itself where it can (field-sizing); elsewhere its height follows the text here.
    function growExpNote() {
        const note = $("ah-v-exp-note"), pane = $("ah-v-exp");
        if (!note || !pane || (window.CSS && CSS.supports && CSS.supports("field-sizing", "content"))) return;
        const top = pane.scrollTop;
        note.style.height = "auto";
        if (note.scrollHeight) note.style.height = `${note.scrollHeight + 2}px`;
        pane.scrollTop = top;
    }
    function wireExpPanel() {
        $("ah-v-exp-stars").addEventListener("click", (e) => {
            const b = e.target.closest("[data-star]"), api = expApi();
            const x = expEntry(currentViewerItem());
            if (!b || !x || !api) return;
            const val = Number(b.dataset.star);
            api.setScore(x.name, x.date, api.getScore(x.name, x.date) === val ? 0 : val); // same star again clears it
            renderExpPanel();
            syncViewerChrome();
        });
        const note = $("ah-v-exp-note");
        note.addEventListener("input", () => { growExpNote(); const api = expApi(); if (api && note.dataset.xpFor) api.setNote(note.dataset.xpFor, note.value); });
        // a note typed on the experiment card shows here at once
        document.addEventListener("input", (e) => {
            const el = e.target;
            if (el && el.matches && el.matches("[data-xp-note]") && el.dataset.xpNote === note.dataset.xpFor) { note.value = el.value; growExpNote(); }
        });
    }

    // ---- full screen: the app window via the desktop bridge; a plain browser uses the Fullscreen API
    async function toggleViewerFullscreen() {
        const api = window.pywebview && window.pywebview.api;
        const fn = api && ((api.window && typeof api.window.toggle_fullscreen === "function" && api.window.toggle_fullscreen.bind(api.window))
            || (typeof api.toggle_fullscreen === "function" && api.toggle_fullscreen.bind(api)));
        try {
            if (fn) {
                const ok = await fn();
                state.vFull = !state.vFull;
                glog(`Viewer fullscreen toggled through the desktop window bridge (toggle_fullscreen returned ${ok}); now ${state.vFull ? "full screen" : "windowed"}.`);
            } else if (document.fullscreenElement) {
                await document.exitFullscreen();
                state.vFull = false;
                glog("Viewer fullscreen: left browser full screen.");
            } else {
                await document.documentElement.requestFullscreen();
                state.vFull = true;
                glog("Viewer fullscreen: entered browser full screen (no desktop bridge found).");
            }
        } catch (err) {
            glog(`Viewer fullscreen toggle failed: ${err && err.message || err}`, "warn");
            gtoast("Could not switch full screen.", "error");
            return;
        }
        state.vFullOwn = state.vFull;
        syncFullscreenBtn();
        applyFullscreenLayout();
        if (state.vFull && state.vOpen) gtoast("Full screen. Press Esc or F11 to leave.");
        setTimeout(applyViewerTransform, 150);
    }
    function syncFullscreenBtn() {
        const b = $("ah-v-full");
        if (!b) return;
        b.setAttribute("aria-pressed", state.vFull ? "true" : "false");
        b.setAttribute("data-tip", state.vFull ? "Leave full screen · F11" : "Full screen · F11");
        b.setAttribute("aria-label", state.vFull ? "Leave full screen" : "Full screen");
        b.innerHTML = state.vFull ? SVG.fullExit : SVG.full;
    }
    document.addEventListener("fullscreenchange", () => { state.vFull = !!document.fullscreenElement; if (!state.vFull) state.vFullOwn = false; syncFullscreenBtn(); applyFullscreenLayout(); });

    function viewerResetView() {
        state.vZoom = 1; state.vPanX = 0; state.vPanY = 0;
        applyViewerTransform();
    }

    // Zoom by a factor; with a cursor position the point under the cursor stays put (like the old viewer).
    function viewerZoomBy(factor, ax, ay) {
        const old = state.vZoom;
        const nz = Math.max(0.5, Math.min(8, old * factor));
        if (ax != null && ay != null) {
            const r = $("ah-v-view").getBoundingClientRect();
            const px = ax - (r.left + r.width / 2), py = ay - (r.top + r.height / 2);
            const ratio = nz / old;
            state.vPanX = px - (px - state.vPanX) * ratio;
            state.vPanY = py - (py - state.vPanY) * ratio;
        }
        state.vZoom = nz;
        if (nz <= 1.01 && Math.abs(nz - 1) < 0.02) { state.vZoom = 1; state.vPanX = 0; state.vPanY = 0; }
        applyViewerTransform();
    }

    function currentViewerItem() {
        return state.vList[state.vIndex] || null;
    }
    function currentViewerMediaEl() {
        const it = currentViewerItem();
        return (it && isVideo(it.name)) ? $("ah-v-video") : $("ah-v-img");
    }

    // The element is sized to the picture itself (not the letterbox), so rounded corners and the edge shadow
    // sit on the real edges. Zoom, pan and rotate stay a transform around the same centre.
    function fitViewerMedia() {
        const view = $("ah-v-view"), m = currentViewerMediaEl();
        if (!view || !m) return;
        const nw = m.videoWidth || m.naturalWidth, nh = m.videoHeight || m.naturalHeight;
        const W = view.clientWidth, H = view.clientHeight;
        const ok = !!(nw && nh && W && H);
        const k = ok ? Math.min(W / nw, H / nh) : 0;
        m.classList.toggle("fit", ok);
        m.style.width = ok ? `${nw * k}px` : "";
        m.style.height = ok ? `${nh * k}px` : "";
        m.style.left = ok ? `${(W - nw * k) / 2}px` : "";
        m.style.top = ok ? `${(H - nh * k) / 2}px` : "";
    }
    function wireMediaFit() {
        $("ah-v-img").addEventListener("load", fitViewerMedia);
        $("ah-v-video").addEventListener("loadedmetadata", fitViewerMedia);
        $("ah-v-video").addEventListener("emptied", fitViewerMedia);
        if (window.ResizeObserver) new ResizeObserver(fitViewerMedia).observe($("ah-v-view"));
    }

    function applyViewerTransform() {
        const media = currentViewerMediaEl();
        if (media) {
            fitViewerMedia();
            media.style.setProperty("--ahv-z", String(state.vZoom));
            media.style.transform = `translate(${state.vPanX}px, ${state.vPanY}px) scale(${state.vZoom}) rotate(${state.vRotation}deg)`;
        }
        const zc = $("ah-v-zoom-chip");
        if (zc) zc.textContent = `${Math.round(state.vZoom * 100)}%${state.vRotation ? " · " + state.vRotation + "°" : ""}`;
        if (state.vPlayer && state.vPlayer.layout) state.vPlayer.layout();
    }

    // ---- open/close animation: the picture grows out of its tile (and returns to it on close).
    // Only transform / clip-path / the plain backdrop colour animate; glass bars stay hidden meanwhile.
    function reducedMotion() { try { return matchMedia("(prefers-reduced-motion: reduce)").matches; } catch { return false; } }
    function fittedRect(aspect) {
        const st = $("ah-v-view");
        const r = st ? st.getBoundingClientRect() : { left: 0, top: 0, width: innerWidth, height: innerHeight };
        let w = r.width, h = r.width / aspect;
        if (h > r.height) { h = r.height; w = r.height * aspect; }
        return { left: r.left + (r.width - w) / 2, top: r.top + (r.height - h) / 2, width: w, height: h };
    }
    function rectInView(r) { return r && r.width > 4 && r.height > 4 && r.bottom > 0 && r.right > 0 && r.top < innerHeight && r.left < innerWidth; }
    function flipGhost(src, from, aspect, reverse, done) {
        const F = fittedRect(aspect);
        const g = document.createElement("img");
        g.src = src; g.alt = ""; g.className = "ah-v-ghost"; g.setAttribute("aria-hidden", "true");
        g.style.cssText = `position:fixed;left:${F.left}px;top:${F.top}px;width:${F.width}px;height:${F.height}px;object-fit:cover;z-index:2400;pointer-events:none;transform-origin:0 0;border-radius:0;will-change:transform,clip-path`;
        document.body.appendChild(g);
        const sc = Math.max(from.width / F.width, from.height / F.height);
        // transform-origin is the ghost's top-left, so shift by the centre difference
        const cx = from.left + from.width / 2, cy = from.top + from.height / 2;
        const fx = F.left + (F.width * sc) / 2, fy = F.top + (F.height * sc) / 2;
        const t0 = `translate(${cx - fx}px, ${cy - fy}px) scale(${sc})`;
        const vx = Math.max(0, (F.width - from.width / sc) / 2), vy = Math.max(0, (F.height - from.height / sc) / 2);
        const c0 = `inset(${vy}px ${vx}px ${vy}px ${vx}px round ${Math.round(14 / sc)}px)`;
        const c1 = "inset(0px 0px 0px 0px round 0px)";
        const frames = reverse ? [{ transform: "none", clipPath: c1 }, { transform: t0, clipPath: c0 }] : [{ transform: t0, clipPath: c0 }, { transform: "none", clipPath: c1 }];
        const a = g.animate(frames, { duration: reverse ? 200 : 260, easing: "cubic-bezier(0.25, 1, 0.5, 1)", fill: "both" });
        const fin = () => { g.remove(); if (done) done(); };
        a.onfinish = fin; a.oncancel = fin;
        return g;
    }
    function tileRectFor(it) {
        if (!it) return null;
        const sel = `.ah-tile[data-k="${(typeof CSS !== "undefined" && CSS.escape) ? CSS.escape(K(it)) : K(it)}"]`;
        const t = document.querySelector(sel);
        if (t && t.offsetParent !== null) { const r = t.getBoundingClientRect(); if (rectInView(r)) return r; }
        const o = state.vOrigin;
        if (o && o.el && o.el.isConnected && o.key === K(it)) { const r = o.el.getBoundingClientRect(); if (rectInView(r)) return r; }
        return null;
    }
    function animateViewerOpen(it, srcRect, srcImg) {
        if (reducedMotion() || !srcRect) return;
        const v = $("ah-viewer"), media = $("ah-v-img");
        if (!v || !media || isVideo(it.name)) return;
        let aspect = srcImg && srcImg.naturalWidth ? srcImg.naturalWidth / srcImg.naturalHeight : srcRect.width / srcRect.height;
        const src = srcImg && (srcImg.currentSrc || srcImg.src);
        if (!src) return;
        media.style.visibility = "hidden";
        flipGhost(src, srcRect, aspect, false, () => { media.style.visibility = ""; });
        setTimeout(() => { media.style.visibility = ""; }, 600); // safety: never leave the picture hidden
    }
    function animateViewerClose(it, v, finish) {
        const media = currentViewerMediaEl();
        const rect = tileRectFor(it);
        if (reducedMotion() || !media || isVideo(it.name) || !media.naturalWidth) { finish(); return; }
        const aspect = media.naturalWidth / media.naturalHeight;
        v.classList.remove("show-l", "show-r", "show-b");
        let ended = false;
        const end = () => { if (ended) return; ended = true; media.style.visibility = ""; finish(); };
        media.style.visibility = "hidden";
        if (rect) {
            flipGhost(media.currentSrc || media.src, rect, aspect, true, end);
        } else {
            const g = flipGhost(media.currentSrc || media.src, { left: fittedRect(aspect).left, top: fittedRect(aspect).top, width: fittedRect(aspect).width, height: fittedRect(aspect).height }, aspect, true, end);
            try { g.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 200, fill: "both" }); } catch { /* ignore */ }
        }
        setTimeout(end, 500);
    }
    function crossfadeMedia(dir) {
        if (reducedMotion()) return;
        const m = currentViewerMediaEl();
        if (!m || !m.animate) return;
        try { m.animate([{ opacity: 0, translate: `${dir * 28}px 0` }, { opacity: 1, translate: "0 0" }], { duration: 200, easing: "cubic-bezier(0.25, 1, 0.5, 1)" }); } catch { /* ignore */ }
        const amb = $("ah-v-amb-img");
        if (amb && amb.animate) { try { amb.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 260, easing: "ease-out" }); } catch { /* ignore */ } }
    }

    // {name, date} from another page -> the gallery's own item (same shape the viewer expects), or a minimal one
    function resolveGalleryItem(x) {
        if (!x || !x.name) return null;
        const date = x.date || "";
        const hit = state.items.find((it) => it.name === x.name && (!date || it.date === date)) || state.items.find((it) => it.name === x.name);
        if (hit) return (!hit.post_title && x.post_title) ? { ...hit, post_title: x.post_title } : hit;
        const d = encodeURIComponent(date), n = encodeURIComponent(x.name);
        return { name: x.name, date, url: x.url || `/outputs/${d}/${n}`, thumb: x.thumb || `/api/outputs/thumb?date=${d}&name=${n}`, size_kb: 0, mtime: x.mtime || 0, post_title: x.post_title || "" };
    }

    // Keys did nothing while focus sat in the chat box: leave any text field outside the overlay (2026-12-20).
    function blurTextFocus(overlayId) {
        try {
            const a = document.activeElement;
            if (!a || a === document.body) return;
            const overlay = $(overlayId);
            if (overlay && overlay.contains(a)) return;
            if (isTypingTarget(a)) { a.blur(); glog(`Blurred the text field "${a.id || a.tagName}" so the viewer's keys work.`); }
        } catch { /* focus handling is best effort */ }
    }

    function openAhViewer(list, index, opts = {}) {
        buildViewerDom();
        blurTextFocus("ah-viewer");
        loadViewerUsage();
        const rawList = Array.isArray(list) ? list : [];
        const target = rawList[index || 0] || null;
        const activeList = rawList.filter((it) => it && !state.pendingDeletes.has(K(it)));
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
        // ATTACHED PICTURES (report "Opening attached image", 2026-12-19): view-only — they are reference files,
        // not outputs, so Favorite / Delete / Publish / Edit / rating / More are hidden and their keys ignored.
        state.vAttach = !!opts.attachments;
        $("ah-viewer").classList.toggle("ah-v-attach", state.vAttach);
        $("ah-v-more-menu").hidden = true;
        $("ah-v-subpanel").hidden = true;
        $("ah-v-compare").hidden = true;
        state.vOpenFeedback = opts.existingFeedback || null;
        state.vExp = Array.isArray(opts.experiment) ? new Map(opts.experiment.map((x) => [x.name, x])) : null;
        state.vExpApi = (state.vExp && opts.feedback) || null;
        applyFullscreenLayout();
        setViewerDetails(!!opts.openDetails, true);
        loadCurrentViewerMedia();
        revealViewerBars(2600);
        if (opts.openRate) openSubpanel("rate");
        glog(`Opened viewer on ${currentViewerItem().name} (${state.vIndex + 1}/${state.vList.length}).`);
        try {
            const cur = currentViewerItem();
            const o = state.vOrigin;
            if (o && o.el && o.el.isConnected && o.key === K(cur)) {
                const im = o.el.matches && o.el.matches("img") ? o.el : o.el.querySelector && o.el.querySelector("img");
                animateViewerOpen(cur, o.el.getBoundingClientRect(), im);
            }
        } catch (err) { glog(`Viewer open animation skipped: ${err && err.message || err}`, "warn"); }
        state.vOrigin = null;
    }

    // ---- Edit image: a small glass popover; Submit closes the viewer and hands the picture to the chat on the Create page
    function toggleEditPopover(force) {
        const pop = $("ah-v-edit-pop");
        if (!pop) return;
        const open = force === undefined ? !state.vEditOpen : !!force;
        if (open === !!state.vEditOpen) return;
        state.vEditOpen = open;
        $("ah-v-edit").setAttribute("aria-expanded", open ? "true" : "false");
        clearTimeout(pop._t);
        if (open) {
            pop.hidden = false;
            void pop.offsetWidth;
            pop.classList.add("open");
            setTimeout(() => { const t = $("ah-v-edit-text"); if (t) t.focus(); }, 60);
        } else {
            pop.classList.remove("open");
            pop._t = setTimeout(() => { if (!state.vEditOpen) pop.hidden = true; }, 200);
        }
    }

    function submitEditImage() {
        const it = currentViewerItem();
        if (!it) return;
        const typed = ($("ah-v-edit-text").value || "").trim();
        const msg = typed
            ? `Edit this image: ${typed}. Keep everything else the same.`
            : "Edit this image: inspect it for flaws (hands, anatomy, skin, artifacts, anything that looks wrong), name the flaws you find, and fix only those — keep everything else the same.";
        glog(`Edit image requested for ${it.name}${typed ? " with the user's description" : " (no description: the agent inspects it for flaws)"}.`);
        $("ah-v-edit-text").value = "";
        toggleEditPopover(false);
        closeAhViewer();
        if (AH() && AH().openPage) AH().openPage("create");
        const create = window.AHCreate;
        if (create && typeof create.editImageInChat === "function") {
            setTimeout(() => create.editImageInChat(it.name, it.date || "", msg), 250);
        } else gtoast("The Create page is not ready to take this edit.", "error");
    }

    function closeAhViewer() {
        if (!state.vOpen) return;
        if (state.vEditOpen) toggleEditPopover(false);
        const closing = currentViewerItem();
        state.vOpen = false;
        // no key leaves full screen once the viewer is gone
        if (state.vFull && state.vFullOwn) toggleViewerFullscreen();
        state.vMoreOpen = false;
        state.vSubpanel = "";
        state.vCompareOpen = false;
        const v = $("ah-viewer");
        const vid = $("ah-v-video");
        if (state.vPlayer) state.vPlayer.close();
        else if (vid && !vid.paused) vid.pause();
        if (window.AHFilmClips && window.AHFilmClips.reset) window.AHFilmClips.reset();
        const finish = () => { if (v && !state.vOpen) v.hidden = true; };
        if (v && closing) {
            try { animateViewerClose(closing, v, finish); } catch (err) { glog(`Viewer close animation skipped: ${err && err.message || err}`, "warn"); finish(); }
        } else finish();
        glog("Viewer closed.");
    }

    function gotoViewerIndex(i, dir) {
        if (!state.vList.length) return;
        const before = state.vIndex;
        state.vPieceIdx = 0;
        state.vIndex = (i + state.vList.length) % state.vList.length;
        state.vMoreOpen = false;
        state.vSubpanel = "";
        state.vCompareOpen = false;
        state.vOpenFeedback = null;
        state.vZoom = 1; state.vPanX = 0; state.vPanY = 0; state.vRotation = 0;
        $("ah-v-more-menu").hidden = true;
        $("ah-v-subpanel").hidden = true;
        $("ah-v-compare").hidden = true;
        loadCurrentViewerMedia(); // the recipe panel, if open, stays open and shows this image
        crossfadeMedia(dir || (state.vIndex >= before ? 1 : -1));
    }
    function stepAhViewer(delta) { gotoViewerIndex(state.vIndex + delta, delta); }

    // ---- recipe (Details) panel: same rows as the old viewer's "Generation recipe" pane
    function setViewerDetails(on, quiet) {
        state.vDetailsOpen = !!on;
        const pane = $("ah-v-details"), rz = $("ah-v-resizer"), btn = $("ah-v-details-btn");
        const vv = $("ah-viewer");
        // The pane's place in the row opens / closes smoothly, so the picture glides with it (its size follows the stage).
        // "away" = parked past the right edge; transitions run only while "details-moving" is set, so dragging the divider stays direct.
        const settle = () => {
            if (vv) vv.classList.remove("details-moving");
            if (pane) { pane.hidden = !state.vDetailsOpen; pane.classList.remove("away"); }
            if (rz) rz.hidden = !state.vDetailsOpen;
        };
        if (pane) clearTimeout(pane._t);
        if (quiet || !pane || !vv || reducedMotion() || (!on && pane.hidden)) settle();
        else {
            if (on && pane.hidden) { pane.classList.add("away"); pane.hidden = false; if (rz) rz.hidden = false; void pane.offsetWidth; }
            vv.classList.add("details-moving");
            pane.classList.toggle("away", !on);
            pane._t = setTimeout(settle, 340);
        }
        if (vv) vv.classList.toggle("has-details", !!on);
        if (btn) {
            btn.classList.toggle("on", !!on);
            btn.setAttribute("aria-pressed", on ? "true" : "false");
            const lab = btn.lastChild;
            if (lab && lab.nodeType === 3) lab.textContent = on ? "Hide details" : "Details";
        }
        if (on) { renderViewerDetails(); const it = currentViewerItem(); if (it) fetchDetailsFor(it).then(() => { if (state.vDetailsOpen && currentViewerItem() === it) renderViewerDetails(); }); }
        if (!quiet) { applyViewerTransform(); glog(`Details panel ${on ? "opened" : "closed"}.`); }
    }
    function toggleViewerDetails() { setViewerDetails(!state.vDetailsOpen); }

    function renderViewerDetails() {
        const body = $("ah-v-details-body");
        if (!body) return;
        const it = currentViewerItem();
        if (!it) { body.innerHTML = ""; return; }
        if (!window.AHDetails) return;
        const key = K(it);
        const row = detailsRowFor(key) || null;
        // what the video player itself can see, for files with nothing recorded
        const measured = {};
        const vid = $("ah-v-video");
        if (isVideo(it.name) && vid && vid.videoWidth) {
            measured.width = vid.videoWidth;
            measured.height = vid.videoHeight;
            if (isFinite(vid.duration) && vid.duration > 0) measured.seconds = vid.duration;
            const info = state.vPlayer && state.vPlayer.videoInfo ? state.vPlayer.videoInfo() : [];
            const audio = (info.find((r) => r[0] === "Audio") || [])[1];
            if (audio === "Yes") measured.has_audio = true;
            else if (audio === "No sound track") measured.has_audio = false;
        }
        window.AHDetails.paint(body, {
            key, item: it, row, measured,
            status: row ? "ok" : (detailsFailed.has(key) ? "error" : "loading"),
            rating: getRating(it),
            published: (window.__civitaiPublished && window.__civitaiPublished.get(it.name)) || isCivitaiPublished(it.name),
            onRetry: () => {
                detailsFailed.delete(key);
                fetchDetailsFor(it).then(() => { if (state.vDetailsOpen && currentViewerItem() === it) renderViewerDetails(); });
                renderViewerDetails();
            },
        });
    }

    // ---- filmstrip (windowed: only a handful of previews either side of the current image)
    const STRIP_WINDOW = 40;
    function renderViewerStrip() {
        const strip = $("ah-v-strip");
        if (!strip) return;
        strip.hidden = state.vStripHidden;
        strip.replaceChildren();
        if (state.vStripHidden) return;
        const cur = currentViewerItem();
        if (cur && Array.isArray(cur.pieces) && cur.pieces.length > 1) {
            // a long video that is still being joined: the strip shows its pieces, each one playable
            const pi = Math.min(state.vPieceIdx || 0, cur.pieces.length - 1);
            cur.pieces.forEach((pc, n) => {
                const th = document.createElement("img");
                th.loading = "lazy";
                th.src = pc.thumb ? `${pc.thumb}&v=${pc.mtime || 0}` : `${pc.url}?v=${pc.mtime || 0}`;
                th.alt = pc.name;
                th.title = `Piece ${n + 1} of ${cur.pieces.length} so far`;
                th.className = "ah-v-thumb" + (n === pi ? " active" : "");
                th.addEventListener("click", () => { state.vPieceIdx = n; loadCurrentViewerMedia(); });
                strip.appendChild(th);
            });
            return;
        }
        const total = state.vList.length;
        const start = Math.max(0, state.vIndex - STRIP_WINDOW);
        const end = Math.min(total, state.vIndex + STRIP_WINDOW + 1);
        for (let i = start; i < end; i += 1) {
            const it = state.vList[i];
            const th = document.createElement("img");
            th.loading = "lazy"; // before src, per frontend.md
            th.src = it.thumb ? `${it.thumb}&v=${it.mtime || 0}` : `${it.url}?v=${it.mtime || 0}`;
            th.alt = it.name;
            th.title = it.name;
            th.className = "ah-v-thumb" + (i === state.vIndex ? " active" : "");
            th.addEventListener("click", () => gotoViewerIndex(i));
            strip.appendChild(th);
        }
        const active = strip.children[state.vIndex - start];
        if (active) strip.scrollTo({ top: Math.max(0, active.offsetTop - strip.clientHeight / 2 + active.clientHeight / 2) });
    }
    function toggleViewerStrip() {
        state.vStripHidden = !state.vStripHidden;
        try { localStorage.setItem("viewerStripHidden", state.vStripHidden ? "1" : "0"); } catch { /* ignore */ }
        renderViewerStrip();
        applyViewerTransform();
    }

    function loadCurrentViewerMedia() {
        let it = currentViewerItem();
        if (!it) return;
        // a not-yet-joined long video plays the piece picked in the filmstrip
        if (Array.isArray(it.pieces) && it.pieces.length) it = it.pieces[Math.min(state.vPieceIdx || 0, it.pieces.length - 1)] || it;
        const img = $("ah-v-img");
        const vid = $("ah-v-video");
        const bustUrl = `${it.url}?v=${it.mtime || 0}`;
        const vidMode = isVideo(it.name);
        img.hidden = vidMode;
        vid.hidden = !vidMode;
        // "Edit image" hands a picture to the chat; a video is refused there, so the button is for pictures only.
        const editBtn = $("ah-v-edit");
        if (editBtn) editBtn.style.display = vidMode ? "none" : "";
        if (vidMode && state.vEditOpen) toggleEditPopover(false);
        const shell = $("ah-v-shell"); // set before the player opens, so it can measure its bar
        if (shell) shell.classList.toggle("video", vidMode && !!state.vPlayer);
        // Ambient layer source: the picture itself, or a video's poster frame; none = the solid floor only.
        const amb = $("ah-v-amb-img");
        if (amb) {
            const ambUrl = it.thumb ? `${it.thumb}&size=${VIEWER_PREVIEW_SIZE}&v=${it.mtime || 0}` : (vidMode ? "" : bustUrl);
            if (ambUrl) { if (amb.getAttribute("src") !== ambUrl) amb.src = ambUrl; amb.style.visibility = ""; }
            else { amb.removeAttribute("src"); amb.style.visibility = "hidden"; }
        }

        if (vidMode) {
            img.removeAttribute("src");
            if (state.vPlayer) state.vPlayer.open(bustUrl, { name: it.name });
            else { vid.controls = true; vid.src = bustUrl; }
        } else {
            if (state.vPlayer) state.vPlayer.close();
            else if (!vid.paused) vid.pause();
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
        renderViewerStrip();
        syncViewerChrome();
        renderExpPanel();
        try {
            if (window.AHFilmClips) window.AHFilmClips.onMedia(vidMode ? it : null, {
                play: (url, name) => { if (state.vPlayer) state.vPlayer.open(url, { name }); else { vid.controls = true; vid.src = url; } },
                reload: () => loadCurrentViewerMedia(),
            });
        } catch (e) { /* the clips strip must never break the viewer */ }
        fetchDetailsFor(it).then(() => {
            if (currentViewerItem() === it && state.vOpen) { syncViewerChrome(); if (state.vPlayer) state.vPlayer.refreshInfo(); }
        });
    }

    function isCivitaiPublished(name) {
        return !!(window.__civitaiPublished && window.__civitaiPublished.has(name));
    }

    async function loadCivitaiPublished() {
        if (window.__civitaiPublishedLoaded) return;
        try {
            const r = await apiJson("/api/civitai/published");
            const pub = (r && r.published) || {};
            window.__civitaiPublished = window.__civitaiPublished || new Map();
            for (const [k, v] of Object.entries(pub)) window.__civitaiPublished.set(k, v);
            window.__civitaiPublishedLoaded = true;
        } catch (_) { /* ignore */ }
    }

    function isCivitaiPublishing(name) {
        return !!(window.isCivitaiPublishing && window.isCivitaiPublishing(name));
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
        const pubBtn = $("ah-v-pub");
        if (pubBtn) {
            const pub = isCivitaiPublished(it.name);
            const busy = isCivitaiPublishing(it.name);
            pubBtn.disabled = busy; // recomputed for every item shown
            pubBtn.classList.toggle("published", pub);
            pubBtn.innerHTML = `${SVG.upload}${busy ? "Publishing…" : pub ? "Published ✓" : "Publish"}`;
            pubBtn.setAttribute("data-tip", pub ? "Already published to Civitai — click or press P to publish again" : "Publish to Civitai · P");
        }
        if (state.vDetailsOpen) renderViewerDetails();
        const r = getRating(it);
        const rc = $("ah-v-rate-chip");
        if (rc) {
            rc.hidden = r === 0;
            if (r > 0) rc.textContent = `★ ${r}/10`;
        }
        renderExpPanel();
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
        menu.replaceChildren();
        const head = document.createElement("div");
        head.className = "ah-v-more-head";
        head.textContent = "More · most used first";
        menu.appendChild(head);
        for (const row of orderedMoreItems(currentViewerItem())) {
            const b = document.createElement("button");
            b.type = "button";
            b.className = "ah-v-btn ah-v-more-row";
            b.setAttribute("role", "menuitem");
            b.dataset.more = row.id;
            const label = row.id === "strip" ? (state.vStripHidden ? "Show the filmstrip" : "Hide the filmstrip") : row.label;
            b.innerHTML = `${SVG[row.icon] || ""}<span class="ah-v-more-row-label">${esc(label)}</span>${row.key ? `<span class="ah-v-kbd">${esc(row.key)}</span>` : ""}`;
            b.addEventListener("click", () => runMoreAction(row.id));
            menu.appendChild(b);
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

    async function copyViewerRecipe() {
        const it = currentViewerItem();
        if (!it) return;
        await fetchDetailsFor(it);
        const text = window.AHDetails.recipeText(it.name, detailsRowFor(K(it)));
        if (typeof copyToClipboard === "function") await copyToClipboard(text);
        else if (navigator.clipboard) await navigator.clipboard.writeText(text);
        gtoast("Recipe copied to the clipboard.");
    }

    async function runMoreAction(id) {
        const it = currentViewerItem();
        if (!it) return;
        toggleMoreMenu(false);
        bumpMoreUsage(id);
        glog(`More action '${id}' on ${it.name}.`);

        if (id === "copy_prompt") {
            await copyViewerPrompt();
        } else if (id === "copy_all") {
            await copyViewerRecipe();
        } else if (id === "open_exp") {
            const info = state.expKeys.get(K(it));
            closeAhViewer();
            if (AH() && typeof AH().openExperiment === "function") AH().openExperiment(info && info.group_id, it.name);
            else if (AH() && AH().openPage) AH().openPage("experiments");
        } else if (id === "timeline" || id === "shot_clips") {
            if (window.AHTimeline) {
                if (id === "timeline") await window.AHTimeline.openForItem(it);
                else {
                    const tg = (await (async () => { try { const r = await apiJson(`/api/films/by-file?path=${encodeURIComponent(String(it.url || "").replace(/^\/outputs\//, ""))}`); return r && r.group; } catch (e) { return ""; } })());
                    if (tg) await window.AHTimeline.showClips(tg); else gtoast("This file is not part of a long film.", "error");
                }
            }
        } else if (id === "strip") {
            toggleViewerStrip();
        } else if (id === "fullscreen") {
            await toggleViewerFullscreen();
        } else if (id === "save_ref") {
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
        const cur = currentViewerItem();
        if (!cur || state.vList.length < 2) {
            gtoast("Need at least two items to compare.", "error");
            return;
        }
        const next = state.vList[(state.vIndex + 1) % state.vList.length];
        openCompare([cmpSide(cur), cmpSide(next)]);
    }

    function openSubpanel(kind) {
        const box = $("ah-v-subpanel");
        const it = currentViewerItem();
        if (!box || !it) return;
        if (kind === "publish" && isCivitaiPublishing(it.name)) {
            gtoast(`${it.name} is already being published to Civitai.`);
            return;
        }
        if (state.vSubpanel === kind) {
            if (kind === "publish") {
                const goBtn = $("ah-v-pub-go");
                if (goBtn) { goBtn.click(); return; }
            }
            closeSubpanel();
            return;
        }
        state.vSubpanel = kind;
        box.hidden = false;
        if (kind !== "publish") {
            box.classList.remove("ah-v-subpanel-pub");
            box.style.left = "";
            box.style.bottom = "";
        }

        if (kind === "rate") {
            const curRating = getRating(it);
            const prev = state.vOpenFeedback || it.feedback || null;
            const curNote = (prev && prev.note) || "";
            const isVid = isVideo(it.name);
            const meta0 = detailsRowFor(K(it));
            const sum0 = (meta0 && meta0.summary) || {};
            const expI = sum0.experiment || null;
            const intent = sum0.intent ? `🧪 ${expI && expI.image_id ? `[ID ${expI.image_id}] ` : ""}${sum0.intent}` : "";
            const crit = (typeof feedbackCriteria !== "undefined" && Array.isArray(feedbackCriteria) ? feedbackCriteria : [])
                .filter((c) => c && (isVid || c.media !== "video"));
            box.innerHTML =
                '<div class="ah-v-sub-head"><h3 class="ah-v-sub-title">Rate &amp; feedback</h3>' +
                '<button type="button" class="ah-v-btn" id="ah-v-sub-x">Close</button></div>' +
                `<div class="ah-v-sub-target">${esc(it.name)}</div>` +
                (intent ? `<div class="ah-v-sub-intent">${esc(intent)}</div>` : "") +
                starsHtml(curRating) +
                (crit.length ? `<div class="ah-v-sub-guide">Ideas for your feedback: ${crit.map((c) => esc(c.label || c.key || "?")).join(" · ")}</div>` : "") +
                `<textarea class="ah-v-textarea" id="ah-v-rate-note" rows="4" placeholder="What did you like or want changed? e.g. I love the lighting but the pose feels stiff.">${esc(curNote)}</textarea>` +
                `<label class="ah-v-check"><input type="checkbox" id="ah-v-rate-img" ${isVid ? "disabled" : ""}>Include the picture so the AI can look at it</label>` +
                '<div class="ah-v-sub-actions">' +
                '<button type="button" class="ah-gal-btn" id="ah-v-rate-clear">Clear rating</button>' +
                '<button type="button" class="ah-gal-btn accent" id="ah-v-rate-save" data-tip="Saves your note and sends it to the AI agent in the chat">Save feedback</button>' +
                "</div>";
            $("ah-v-sub-x").addEventListener("click", closeSubpanel);
            box.querySelectorAll("[data-star]").forEach((b) => b.addEventListener("click", () => {
                toggleRating(it, Number(b.dataset.star));
                paintStars(box.querySelector(".ah-stars10"), getRating(it));
                syncViewerChrome();
                renderGallery();
            }));
            $("ah-v-rate-clear").addEventListener("click", () => {
                setRating(it, 0);
                paintStars(box.querySelector(".ah-stars10"), 0);
                syncViewerChrome();
                renderGallery();
            });
            if (!prev) {
                apiJson(`/api/tracking/episode/${encodeURIComponent(it.name)}`).then((ep) => {
                    const t = $("ah-v-rate-note");
                    if (ep && ep.note && t && !t.value.trim() && currentViewerItem() === it) t.value = String(ep.note);
                }).catch(() => { /* no saved episode */ });
            }
            $("ah-v-rate-save").addEventListener("click", async () => {
                const note = ($("ah-v-rate-note").value || "").trim();
                const includeImg = !!($("ah-v-rate-img") && !$("ah-v-rate-img").disabled && $("ah-v-rate-img").checked);
                try {
                    await apiJson("/api/tracking/feedback", { method: "POST", body: JSON.stringify({ output: it.name, note }) });
                    it.feedback = { note, ts: Math.floor(Date.now() / 1000) };
                    glog(`Feedback saved for ${it.name}${note ? `: "${note}"` : " (empty note)"}.`);
                    closeSubpanel();
                    await sendFeedbackEpisode(it, includeImg);
                } catch (err) {
                    gtoast(`Could not save feedback: ${err && err.message || err}`, "error");
                }
            });
        } else if (kind === "publish") {
            box.classList.add("ah-v-subpanel-pub");
            box.innerHTML =
                '<div class="ah-v-sub-head"><h3 class="ah-v-sub-title">Publish to Civitai?</h3>' +
                '<button type="button" class="ah-v-btn" id="ah-v-sub-x">Close</button></div>' +
                `<p style="margin:0;opacity:.84;font-size:13.5px;line-height:1.5">Uploads <strong>${esc(it.name)}</strong> as a public Civitai post. Press <strong>P</strong> or click <strong>Publish</strong> again to confirm.</p>` +
                '<div class="ah-v-sub-actions">' +
                '<button type="button" class="ah-gal-btn" id="ah-v-pub-cancel">Cancel</button>' +
                '<button type="button" class="ah-gal-btn accent" id="ah-v-pub-go">Confirm &amp; publish</button>' +
                "</div>";
            $("ah-v-sub-x").addEventListener("click", closeSubpanel);
            $("ah-v-pub-cancel").addEventListener("click", closeSubpanel);
            $("ah-v-pub-go").addEventListener("click", () => {
                closeSubpanel();
                publishToCivitai(it.name);
            });
            const pubBtn = $("ah-v-pub");
            if (pubBtn) {
                const r = pubBtn.getBoundingClientRect();
                const w = box.offsetWidth || 360;
                const left = Math.max(16, Math.min(window.innerWidth - w - 16, r.left + r.width / 2 - w / 2));
                const bottom = Math.max(82, Math.round(window.innerHeight - r.top + 12));
                box.style.left = Math.round(left) + "px";
                box.style.bottom = bottom + "px";
            }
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
                '<div class="ah-v-vision-log chat-skin" id="ah-v-vision-log"></div>' +
                '<textarea class="pw-input chat-note" id="ah-v-vision-note" rows="2" placeholder="Refine the analysis or ask follow-up…"></textarea>' +
                '<div class="ah-v-sub-actions">' +
                '<button type="button" class="pw-send" id="ah-v-vision-send">Send</button>' +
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
                state.vVisionHistory.forEach((m) => {
                    const el = appendVisionMsg(logEl, m.role === "user" ? "You" : "AI", m.shown || m.content, m.role === "user");
                    if (m.role !== "user") setVisionReply(el, m.content);
                });
            }
        }
    }

    function closeSubpanel() {
        state.vSubpanel = "";
        const box = $("ah-v-subpanel");
        if (box) {
            box.hidden = true;
            box.classList.remove("ah-v-subpanel-pub");
            box.style.left = "";
            box.style.bottom = "";
        }
    }

    // Same hand-over as the old viewer's "Save feedback": the episode goes to the AI as ONE message (the user's consent).
    async function sendFeedbackEpisode(it, includeImage) {
        try {
            const ep = await apiJson(`/api/tracking/episode/${encodeURIComponent(it.name)}`);
            const parts = [
                `image: ${ep.output}`,
                `prompt: ${ep.prompt || "(unknown)"}`,
                `negative prompt: ${ep.negative_prompt || "(none)"}`,
                `model: ${ep.checkpoint || "?"}`,
                `loras: ${(Array.isArray(ep.loras) && ep.loras.length) ? ep.loras.join(", ") : "none"}`,
                `workflow: ${ep.workflow || "?"} | gpu: ${ep.gpu || "?"}`,
                `steps: ${ep.steps ?? "?"} | cfg: ${ep.cfg ?? "?"} | sampler: ${ep.sampler || "?"}/${ep.scheduler || "?"} | seed: ${ep.seed ?? "?"}`,
            ];
            if (ep.note) parts.push(`user feedback: "${ep.note}"`);
            if (ep.previous_feedback) {
                const p = ep.previous_feedback;
                parts.push(`PREVIOUS feedback (the user CHANGED their mind — weigh the direction of the change in their words): ${p.note ? `"${p.note}"` : "(no previous note)"}`);
            }
            let imageData = null;
            if (includeImage && !isVideo(it.name) && typeof downscaleImageToDataUrl === "function") {
                imageData = await downscaleImageToDataUrl(it.url);
                if (imageData) parts.push("the PICTURE itself is ATTACHED below — look at it while reading this feedback");
            }
            closeAhViewer();
            goCreate();
            const input = $("assistant-input");
            if (input) input.value = "[FEEDBACK EPISODE — attached because you just submitted feedback on this image; that submission is the user's consent to share THIS ONE episode. Process it per the META-GUIDELINES and propose edit action(s) (target: guidelines) in your reply, naming this file in the episodes field.]\n\n" + parts.join("\n");
            if (typeof sendAssistantMessageBridge === "function" && sendAssistantMessageBridge) {
                if (typeof pendingAssistantImageData !== "undefined") pendingAssistantImageData = imageData;
                sendAssistantMessageBridge();
                if (typeof pendingAssistantImageData !== "undefined") pendingAssistantImageData = null;
                glog(`Feedback episode for ${it.name} sent to the assistant${imageData ? " with the picture" : ""}.`);
                gtoast("Thanks! Your feedback teaches the AI what you like.");
            }
        } catch (epErr) {
            glog(`Could not send the feedback episode for ${it.name}: ${epErr && epErr.message || epErr}`, "error");
            gtoast("Feedback was saved, but it could not be sent to the AI.", "error");
        }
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
        d.className = "ah-v-vision-msg" + (isUser ? " user pw-msg-user" : "");
        d.textContent = text;
        container.appendChild(d);
        container.scrollTop = container.scrollHeight;
        return d;
    }

    // A reply drawn like the other chats (bold, lists); code blocks for the app are left out.
    function setVisionReply(el, text) {
        if (!el) return;
        const clean = typeof stripFencedBlocks === "function" ? stripFencedBlocks(text) : text;
        if (typeof renderMarkdown === "function") {
            el.classList.add("md");
            el.innerHTML = renderMarkdown(clean || "(no analysis returned)");
        } else {
            el.textContent = clean || "(no analysis returned)";
        }
    }

    async function startAhVisionAnalysis(it) {
        const logEl = $("ah-v-vision-log");
        if (logEl) appendVisionMsg(logEl, "AI", "Preparing image for AI Vision…", false);
        const imageData = typeof downscaleImageToDataUrl === "function" ? await downscaleImageToDataUrl(it.url) : "";
        if (!imageData) {
            if (logEl) {
                logEl.lastElementChild.textContent = "Could not prepare the image for Vision analysis.";
                logEl.lastElementChild.classList.add("pw-msg-err");
            }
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
                    history: state.vVisionHistory.map((m) => ({ role: m.role, content: m.content })),
                    // this session's own AI configuration and memory
                    session_id: typeof ownSessionId === "function" ? await ownSessionId() : "",
                    conversation_id: (typeof window.currentConversationId === "function" && window.currentConversationId()) || undefined,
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
                        setVisionReply(aiEl, reply);
                        logEl.scrollTop = logEl.scrollHeight;
                    } else if (evt.type === "done") {
                        reply = typeof evt.reply === "string" ? evt.reply : reply;
                    } else if (evt.type === "error") {
                        throw new Error(evt.message || "Assistant error");
                    }
                }
            }
            setVisionReply(aiEl, reply);
            state.vVisionHistory.push({ role: "user", content: text, shown: displayUser || text });
            state.vVisionHistory.push({ role: "assistant", content: reply });
        } catch (err) {
            aiEl.textContent = `Vision analysis failed: ${err && err.message || err}`;
            aiEl.classList.remove("md");
            aiEl.classList.add("pw-msg-err");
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
            '<button type="button" class="ah-v-btn" id="ah-qr-done" style="border:1px solid var(--border-bright)">Done <span class="ah-v-kbd">Esc</span></button>' +
            "</div>" +
            '<div class="ah-qr-stage">' +
            '<img class="ah-qr-media" id="ah-qr-img" alt="Image under review">' +
            '<video class="ah-qr-media" id="ah-qr-video" muted loop playsinline hidden></video>' +
            "</div>" +
            '<div class="ah-qr-actions">' +
            '<button type="button" class="ah-qr-pill del" id="ah-qr-del">Delete <span class="ah-v-kbd" style="color:inherit">D</span></button>' +
            '<button type="button" class="ah-qr-pill keep" id="ah-qr-keep">Keep <span class="ah-v-kbd" style="color:inherit">→</span></button>' +
            '<button type="button" class="ah-qr-pill fav" id="ah-qr-fav">Favorite <span class="ah-v-kbd" style="color:inherit;border-color:currentColor">F</span></button>' +
            "</div>" +
            '<span class="ah-qr-hint">← back · 1–9 rate, 0 = 10 · P publish · Z undo last</span>';
        document.body.appendChild(qr);

        $("ah-qr-done").addEventListener("click", closeQuickReview);
        $("ah-qr-del").addEventListener("click", () => qrAct("del"));
        $("ah-qr-keep").addEventListener("click", () => qrAct("keep"));
        $("ah-qr-fav").addEventListener("click", () => qrAct("fav"));
        attachQuickReviewPlayer();
    }

    // items (optional): [{name,date}] to review exactly those images (selection bar, Create page's Review button).
    async function openQuickReview(label, items) {
        if (!isAhOn()) return;
        buildQuickReviewDom();
        if (!state.loadedOnce) await refreshData(false);
        let list;
        if (Array.isArray(items) && items.length) {
            list = items.map((r) => (r && r.url ? r : itemByKey(`${(r && r.date) || ""}|${(r && r.name) || ""}`)
                || state.items.find((x) => x.name === (r && r.name)) || null)).filter(Boolean)
                .filter((it) => !state.pendingDeletes.has(K(it)));
            glog(`Quick review asked to review ${items.length} specific image(s); ${list.length} found in the gallery.`);
        } else {
            list = filteredItems();
        }
        if (!list.length) {
            gtoast("No images to review here.", "error");
            return;
        }
        const tabObj = TABS.find((t) => t.id === state.tab);
        state.qrList = list.slice();
        state.qrIndex = 0;
        state.qrLabel = (typeof label === "string" && label) || (state.query ? `Search: ${state.query}` : (tabObj ? tabObj.label : "All"));
        state.qrKept = 0;
        state.qrLoved = 0;
        state.qrDeleted = 0;
        state.qrHistory = [];
        state.qrOpen = true;
        $("ah-quick-review").hidden = false;
        blurTextFocus("ah-quick-review");
        renderQuickReview();
        glog(`Started Quick Review (${state.qrList.length} item(s), "${state.qrLabel}").`);
    }

    function closeQuickReview() {
        if (!state.qrOpen) return;
        state.qrOpen = false;
        const qr = $("ah-quick-review");
        if (qr) qr.hidden = true;
        const vid = $("ah-qr-video");
        if (state.qrPlayer) state.qrPlayer.close();
        else if (vid && !vid.paused) vid.pause();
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
        const r = getRating(it);
        if (stats) {
            const rateTxt = r > 0 ? ` · ★ ${r}/10` : "";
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
            if (state.qrPlayer) state.qrPlayer.open(bustUrl, { name: it.name });
            else { vid.controls = true; vid.src = bustUrl; }
        } else {
            if (state.qrPlayer) state.qrPlayer.close();
            else if (!vid.paused) vid.pause();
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
            undoDelete(K(last.item));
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

    function isPublishable(it) { return /\.(png|mp4|webm|mov)$/i.test(it.name); }

    function openBatchPublishModal() {
        buildBatchPublishDom();
        const chosen = state.items.filter((it) => state.selected.has(K(it)) && !state.pendingDeletes.has(K(it)));
        if (!chosen.length) { gtoast("Select at least one image first.", "error"); return; }
        state.bpItems = chosen;
        state.bpOpen = true;
        state.bpRunning = false;
        const files = chosen.filter(isPublishable);
        const skipped = chosen.filter((it) => !isPublishable(it));
        const vids = files.filter((it) => /\.(mp4|webm|mov)$/i.test(it.name)).length;
        const imgs = files.length - vids;
        const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
        const parts = [];
        if (imgs || !vids) parts.push(plural(imgs, "image"));
        if (vids) parts.push(plural(vids, "video"));
        $("ah-bp-title").textContent = `Publish ${parts.join(" and ")} to Civitai?`;
        $("ah-bp-desc").textContent =
            `Each file will be uploaded as a public Civitai post with its models and settings, one at a time.` +
            (skipped.length ? ` Skipped (only PNG images and videos can be published): ${skipped.map((it) => it.name).join(", ")}.` : "");
        const thumbs = $("ah-bp-thumbs");
        thumbs.hidden = false;
        thumbs.innerHTML = files.map((it) => {
            const u = it.thumb ? `${it.thumb}&v=${it.mtime || 0}` : (/\.png$/i.test(it.name) ? `${it.url}?v=${it.mtime || 0}` : "");
            return `<div class="ah-bp-thumb">${u ? `<img src="${u}" alt="${esc(it.name)}">` : "<span>Video</span>"}</div>`;
        }).join("");
        thumbs.querySelectorAll("img").forEach((img) => img.addEventListener("error", () => { img.replaceWith("Video"); }));
        const prog = $("ah-bp-progress");
        prog.hidden = true;
        prog.innerHTML = "";
        const confirmBtn = $("ah-bp-confirm");
        confirmBtn.hidden = false;
        confirmBtn.disabled = files.length === 0;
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
        const files = state.bpItems.filter(isPublishable);
        if (!files.length || state.bpRunning) return;
        state.bpRunning = true;
        const confirmBtn = $("ah-bp-confirm");
        const cancelBtn = $("ah-bp-cancel");
        confirmBtn.disabled = true;
        cancelBtn.disabled = true;
        const prog = $("ah-bp-progress");
        prog.hidden = false;
        prog.innerHTML = files.map((it, idx) =>
            `<div class="ah-bp-row" id="ah-bp-row-${idx}"><span class="ah-bp-row-name">${esc(it.name)}</span><span class="ah-bp-row-status" style="white-space:normal;min-width:0;max-width:65%;text-align:right;overflow-wrap:anywhere">Queued</span></div>`
        ).join("");
        const setRow = (idx, text, cls) => {
            const el = document.querySelector(`#ah-bp-row-${idx} .ah-bp-row-status`);
            if (!el) return;
            el.textContent = text;
            if (cls) el.classList.add(cls);
        };

        let okCount = 0;
        let signIn = false;
        for (let i = 0; i < files.length; i += 1) {
            if (signIn) { setRow(i, "Not sent: sign in to Civitai first", "err"); continue; }
            setRow(i, "Publishing…");
            const res = await publishToCivitai(files[i].name, { quiet: true });
            const draft = res.draft_url ? ` Draft left on Civitai: ${res.draft_url}` : "";
            if (res.ok) {
                okCount += 1;
                setRow(i, res.warnings.length ? `Published ✓ Note: ${res.warnings.join(" ")}` : "Published ✓", "ok");
            } else if (res.needsLogin) {
                signIn = true;
                setRow(i, "Sign in needed", "err");
            } else if (res.unknown) {
                setRow(i, `Unknown: Civitai may have published it. Check your Civitai profile before trying again.${draft}`, "err");
            } else if (res.alreadyRunning) {
                setRow(i, "Already being published", "err");
            } else if (res.busy) {
                setRow(i, `Another upload is running: ${res.error}`, "err");
            } else {
                setRow(i, `${res.error || "Failed"}${draft}`, "err");
            }
        }
        state.bpRunning = false;
        cancelBtn.disabled = false;
        cancelBtn.textContent = "Done";
        confirmBtn.hidden = true;
        if (signIn) $("ah-bp-desc").textContent = "Stopped: please sign in to Civitai Red in the Chrome window, then publish the remaining files again.";
        glog(`Batch Civitai publish finished: ${okCount}/${files.length} published${signIn ? " (stopped, sign-in needed)" : ""}.`);
        gtoast(`Batch publish finished: ${okCount} of ${files.length} published.`, okCount === files.length ? "success" : "error");
    }

    // --------------------------------------------------- KEYBOARD SHORTCUTS
    function onKeyDown(e) {
        if (!isAhOn()) return;
        const cmdEl = $("ah-cmd");
        if (cmdEl && !cmdEl.hidden) return;
        const k = e.key;
        const typing = isTypingTarget(e.target);

        if (document.querySelector(".ah-ask")) return; // the confirmation dialog handles its own keys
        if (state.bpOpen) {
            if (k === "Escape" && !state.bpRunning) { e.preventDefault(); closeBatchPublishModal(); }
            return;
        }

        if (CMP.open) {
            compareKey(e, typing);
            return;
        }

        if (state.qrOpen) {
            if (k === "Escape") { e.preventDefault(); e.stopImmediatePropagation(); closeQuickReview(); return; }
            if (typing) return;
            const qrIt = state.qrList[state.qrIndex];
            if (qrIt && isVideo(qrIt.name) && state.qrPlayer && state.qrPlayer.handleKey(e)) return;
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
            } else if (/^[0-9]$/.test(k)) {
                e.preventDefault();
                const it = state.qrList[state.qrIndex];
                if (it) { toggleRating(it, k === "0" ? 10 : Number(k)); renderQuickReview(); }
            }
            return;
        }

        if (state.vOpen) {
            if (k === "Escape" && e.target && e.target.id === "ah-v-exp-note") { e.preventDefault(); e.stopImmediatePropagation(); e.target.blur(); return; }
            if (k === "Escape") {
                e.preventDefault(); e.stopImmediatePropagation();
                if (state.vCompareOpen) { state.vCompareOpen = false; $("ah-v-compare").hidden = true; return; }
                if (state.vEditOpen) { toggleEditPopover(false); return; }
                if (state.vSubpanel) { closeSubpanel(); return; }
                if (state.vMoreOpen) { toggleMoreMenu(false); return; }
                if (state.vFull) { toggleViewerFullscreen(); return; }
                closeAhViewer();
                return;
            }
            if (typing) return;
            if (k === "F11") { e.preventDefault(); toggleViewerFullscreen(); return; }
            revealViewerBars(2200);
            if ((e.ctrlKey || e.metaKey) && String(k).toLowerCase() === "s") {
                e.preventDefault(); runMoreAction("save_copy"); return;
            }
            if (e.ctrlKey || e.metaKey || e.altKey) return;
            const kl = String(k).toLowerCase();
            if (state.vAttach && !/^Arrow/.test(k) && kl !== "i") return;
            // VIDEO PLAYER KEYS (2026-12-20): Space/K play, , . frame step, J/L seek, [ ] speed, Shift+[ ] loop A/B,
            // Home/End, Shift+M mute, ? cheat-sheet. K therefore no longer means "compare next" on a video.
            const curVid = currentViewerItem();
            if (curVid && isVideo(curVid.name) && state.vPlayer && state.vPlayer.handleKey(e)) return;
            if (k === "ArrowLeft") { e.preventDefault(); stepAhViewer(-1); }
            else if (k === "ArrowRight") { e.preventDefault(); stepAhViewer(1); }
            else if (k === "ArrowUp") { e.preventDefault(); stepAhViewer(-1); }
            else if (k === "ArrowDown") { e.preventDefault(); stepAhViewer(1); }
            else if (kl === "i") {
                e.preventDefault();
                if (state.vFull) { state.vFullDetails = !state.vFullDetails; setViewerDetails(state.vFullDetails); applyFullscreenLayout(); }
                else toggleViewerDetails();
            }
            else if (kl === "f") { e.preventDefault(); $("ah-v-fav").click(); }
            else if (kl === "c") { e.preventDefault(); runMoreAction("copy_prompt"); }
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
            else if (/^[0-9]$/.test(k)) {
                e.preventDefault();
                const it = currentViewerItem();
                if (it) {
                    toggleRating(it, k === "0" ? 10 : Number(k));
                    const panel = $("ah-v-subpanel");
                    if (panel && state.vSubpanel === "rate") paintStars(panel.querySelector(".ah-stars10"), getRating(it));
                    syncViewerChrome(); renderGallery();
                }
            }
            return;
        }

        // Ctrl+A in the Gallery selects every image shown.
        if (!typing && (e.ctrlKey || e.metaKey) && !e.altKey && String(k).toLowerCase() === "a") {
            const gv = $("view-gallery");
            if (gv && gv.classList.contains("active")) { e.preventDefault(); selectAllVisible(); return; }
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
                try {
                    const ev = window.event;
                    const img = ev && ev.target && ev.target.closest ? (ev.target.matches("img") ? ev.target : ev.target.querySelector && ev.target.querySelector("img") || ev.target.closest("img")) : null;
                    const target = list[index || 0];
                    state.vOrigin = (img && target) ? { el: img, key: K(target) } : null;
                } catch { state.vOrigin = null; }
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
        const gv = $("view-gallery");
        if (gv) {
            let wasActive = gv.classList.contains("active");
            new MutationObserver(() => {
                const isActive = gv.classList.contains("active");
                const entered = isActive && !wasActive;
                wasActive = isActive;
                if (!isActive) clearSessionFilter();
                if (!isAhOn() || !entered) return;
                buildGalleryShell();
                refreshData(!state.loadedOnce);
            }).observe(gv, { attributes: true, attributeFilter: ["class"] });
        }

        window.addEventListener("ah-look", (ev) => {
            const on = !!(ev && ev.detail && ev.detail.on);
            if (!on) {
                closeAhViewer();
                closeQuickReview();
                closeBatchPublishModal();
                closeCompare();
            } else {
                const gv = $("view-gallery");
                if (gv && gv.classList.contains("active")) {
                    buildGalleryShell();
                    refreshData(false);
                }
            }
        });

        window.addEventListener("ah-open-review", (ev) => {
            const d = (ev && ev.detail) || {};
            openQuickReview(d.label, Array.isArray(d.items) ? d.items : null);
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

    // Shared with the Experiments page and the Outputs panel; usable before the Gallery was ever opened.
    function registerShared() {
        const a = AH();
        if (!a) return;
        a.openCompare = (sides, opts) => openCompare(sides, opts);   // side by side / swipe / flicker, images and videos
        a.getImageRating = (it) => getRating(it);
        a.setImageRating = (it, n) => { setRating(it, n); if (isAhOn() && $("view-gallery") && state.loadedOnce) renderGallery(); };
        a.ratingStarsHtml = starsHtml;
        a.paintRatingStars = paintStars;
    }
    registerShared();

    function init() {
        registerShared();
        if (window.AH) window.AH.lazyStill = lazyStill;   // the Experiments page uses it too
        window.addEventListener("ah-ratings-changed", () => { if (state.vOpen) syncViewerChrome(); });
        // The Create page's Outputs panel opens the viewer with ONLY the pictures it shows (not the whole gallery).
        window.AHG = {
            // Attached pictures (reference files) in the new viewer, view-only.
            openAttachments(list, index) {
                const items = (Array.isArray(list) ? list : []).filter((x) => x && x.url).map((x) => ({
                    name: x.label || x.filename || x.name, date: "", url: x.url, thumb: x.url + "?thumb=1", size_kb: 0, mtime: 0, attach: true,
                }));
                if (!items.length) return false;
                openAhViewer(items, Math.max(0, Math.min(Number(index) || 0, items.length - 1)), { attachments: true });
                return true;
            },
            openViewerWithList(list, index, opts) {
                const items = (Array.isArray(list) ? list : []).map(resolveGalleryItem).filter(Boolean);
                if (!items.length) return false;
                openAhViewer(items, Math.max(0, Math.min(Number(index) || 0, items.length - 1)), opts || {});
                return true;
            },
        };
        buildGalleryShell();
        hookExistingApp();
        loadCivitaiPublished().then(() => { if (state.vOpen) syncViewerChrome(); });
        window.addEventListener("civitai-published-changed", () => { if (state.vOpen) syncViewerChrome(); });
        window.addEventListener("civitai-publishing-changed", () => { if (state.vOpen) syncViewerChrome(); });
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

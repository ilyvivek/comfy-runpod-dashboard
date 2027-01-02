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
        chat: '<svg viewBox="0 0 24 24"><path d="M4 5h16v11H10l-5 4v-4H4z"/></svg>',
        flask: '<svg viewBox="0 0 24 24"><path d="M9 3h6M10 3v5.5L5.2 17.6A2 2 0 007 20.5h10a2 2 0 001.8-2.9L14 8.5V3"/><path d="M7.5 14.5h9"/></svg>',
        people: '<svg viewBox="0 0 24 24"><circle cx="12" cy="8" r="3.5"/><path d="M5.5 20a6.5 6.5 0 0113 0"/></svg>',
        send: '<svg viewBox="0 0 24 24"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>',
        dots: '<svg viewBox="0 0 24 24"><circle cx="5" cy="12" r="1.7"/><circle cx="12" cy="12" r="1.7"/><circle cx="19" cy="12" r="1.7"/></svg>',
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
        archOpen: false,    // the "Archived (n)" line at the bottom of the list
        renaming: null,     // { id, start } while a title is edited in its list row
        naming: new Set(),  // sessions waiting for a suggested name
        expOverride: null, // null = follow session/queue; boolean = manual override
        podStatus: null,
        liveDownloads: { active: [], done: [], failed: [] },
        queueJobs: [],
        autoTerminate: true,
        experiments: [],
        characters: [],
        expandedCards: {},
        expRatings: {}, // old saved scores by image id not yet moved to the shared rating store
        expRatingsScale: 5,
        expRatingsMigrated: false,
        expNotes: {},   // output file name -> string
        xpOpen: new Set(),   // job keys whose experiment intent is opened with "Show more"
        expNoteTs: {},  // output file name -> when that note was last written (seconds)
        expPinned: [],  // up to 2 output file names picked to compare
        expSent: {},    // output file name -> the score|note already sent to the agent
        expGeneralNote: "",
        expGeneralSent: {},  // round key (run id) -> [{ text, ts, restored? }]: general feedback already sent, append only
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
        revealed: new Set(), // sessions the server still calls empty, but something has happened in them here
        layoutFrac: null,
        draggingEdge: -1,
        // --- per-session ownership (2026-12-18): every job / image / plan card belongs to the
        // session that started it. owner maps key -> session id; "-" = older than any session.
        owner: {},
        outputs: [],          // saved output records of the ACTIVE session (persisted in sessions.json)
        sessionBusy: false,   // a switch / new session is in progress
        clearing: "",         // session whose chat is being cleared: it is not saved meanwhile
        deleting: false,      // a delete (or its question) is in progress
        saveTimer: 0,
        searchOpen: false,
        gpu: null,            // newest real GPU sample from /api/pod/gpu-live
        gpuNote: "",
        gpuAt: 0,
        lastQueueSig: "",
        podDoneAt: 0,
        pendingDelete: {},    // output name -> true while a delete can still be undone
        restored: false,      // the active session has been loaded back into the page (saving is blocked until then)
        dirty: false,
        expIds: {},           // output file name -> experiment image id
        pods: [],             // pod cards of the ACTIVE session (live card -> summary card), saved with the outputs
        deleted: new Set(),   // image names the user deleted from this session (never shown again, saved)
        runAlias: {},         // a retried plan's NEW run id -> the ORIGINAL run id (so both attempts show as ONE plan entry)
        jobPod: {},           // job id -> pod card key the job ran on
        lastLaunchSid: "",    // the session that was active when the last pod launch started
        parked: {
            parked_pods: [],
            background_boots: [],
            count: 0,
            hourly_storage_usd: 0,
            keep_warm_remaining_s: 0,
            keep_warm_at: 0,
            settings: {
                park_enabled: true,
                park_race_losers: true,
                race_swap_enabled: true,
                keep_warm_enabled: true,
                keep_warm_minutes: 5,
                parked_idle_terminate_minutes: 60,
            },
        },
    };

    // ---- LIVE GENERATION FEED (2026-12-18): the same status / progress / download events
    // app.js receives, re-broadcast as "ah-progress-event". The pod card and the image cards
    // read THIS instead of scraping the hidden classic card. ----
    const G = {
        setup: { 1: null, 2: null, 3: null, 4: null },   // {state, label} per startup light
        boot: null,           // latest boot_progress payload
        bootAt: 0,
        liveDl: { active: [], done: [], failed: [] },
        stall: null,          // {text, kind}
        feeds: {},            // prompt id -> what ComfyUI reported for THAT job (never shared between jobs)
        lastPid: "", resubPid: "", alias: {},   // events without an id; a graph ComfyUI was sent a second time
        lastDone: null,
        queueDrained: false,
        stepMsg: {},          // setup timeline: step key -> the pod's last detail text (times come only from the backend's step_times)
        skew: null,           // backend clock minus this browser's clock (seconds), from server_now
        setupOpen: false, queueOpen: false,
    };
    // Long-video pieces saved on this PC while the video is still rendering, by prompt id (from "segment_ready" events).
    const PIECES = {};
    function piecesFor(promptId) { return (promptId && PIECES[promptId]) || null; }

    // phase: "" (nothing ran yet) -> "load" -> "render" -> "decode" -> "save" -> "gallery"
    function newJobFeed() {
        return { accepted: false, phase: "", node: "", nodeClass: "", step: 0, max: 0, stepSecs: [], lastStepTs: 0 };
    }
    function feedFor(job) { return (job && job.prompt_id && G.feeds[job.prompt_id]) || null; }
    // The feed an event belongs to, by the event's own prompt id.
    function eventFeed(d) {
        let pid = String(d.prompt_id || G.lastPid || "");
        if (!pid) return null;
        pid = G.alias[pid] || pid;
        if (!G.feeds[pid] && G.resubPid && !(S.queueJobs || []).some((j) => j.prompt_id === pid)) {
            G.alias[pid] = G.resubPid;
            pid = G.resubPid;
        }
        if (d.prompt_id) G.lastPid = pid;
        if (!G.feeds[pid]) {
            G.feeds[pid] = newJobFeed();
            const keys = Object.keys(G.feeds);
            if (keys.length > 50) delete G.feeds[keys[0]];
        }
        return G.feeds[pid];
    }
    // The session a job belongs to (its own id, else the recorded owner). "" when unknown.
    function jobSid(j) {
        const sid = String((j && j.session_id) || "");
        if (sid) return sid;
        const o = jobOwner(j);
        return o === "-" ? "" : o;
    }
    // The open session's jobs (jobs nobody can be named for stay visible, as before).
    function openJobs() {
        return (S.queueJobs || []).filter((j) => { const sid = jobSid(j); return !sid || !S.activeId || sid === S.activeId; });
    }
    function podIsReady(sid) {
        const st = !sid || sid === S.activeId ? (S.podStatus || window.__lastPodStatus || {}) : ((TAGS.ses.get(sid) || {}).pod || {});
        return String(st.status || "").toLowerCase() === "running" && !!st.comfy_ready;
    }
    // Queued for the user: not started, or waiting for a pod that is not ready yet (Nano Banana has no pod).
    function isWaitingJob(j) {
        const st = String((j && j.status) || "pending").toLowerCase();
        return st === "pending" || (st === "preparing" && j.source !== "nano_banana" && !podIsReady(jobSid(j)));
    }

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
            const err = new Error(detail);
            err.status = res.status;
            err.detail = detail;
            throw err;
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
        return hasExpItems();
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
        closeSavedOutputsGap(W);
        const base = S.layoutFrac ? S.layoutFrac.map((f) => Math.round(f * W)) : defaultLayoutEdges(W);
        return normaliseEdges(base, W);
    }

    // Older versions could save an empty gap between the chat and the Outputs panel. It is closed once
    // per screen size; a gap dragged open after that is the user's own and stays.
    function closeSavedOutputsGap(W) {
        if (W < 900 || !createHandles.length) return;
        const done = layoutKey() + ":outputs-gap-closed";
        try {
            if (localStorage.getItem(done)) return;
            localStorage.setItem(done, "1");
        } catch (e) { return; }
        if (!S.layoutFrac) return;
        const E = normaliseEdges(S.layoutFrac.map((v) => Math.round(v * W)), W);
        if (E[4] - E[3] <= LAYOUT_GAP) return;
        clog(`Closed a saved ${E[4] - E[3]} px gap left of the Outputs panel.`);
        E[4] = E[3] + LAYOUT_GAP;
        saveLayoutEdges(E);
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
        const railShown = S.railOpen && wide;   // experiment sessions behave exactly like normal ones: the user opens / closes the rail
        const slimW = 68;
        const shift = railShown ? 0 : (E[0] + slimW) - E[1];
        const eff = [
            E[0],
            railShown ? E[1] : E[0] + slimW,
            E[2] + shift,
            E[3],
            E[4],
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
            // One drag routine for mouse/pen (pointer events, with pointer capture) and for touch (touch events).
            // A finger is handled ONLY by the touch path (2026-12-18): it used to depend on pointer capture alone
            // and the panel edge did not move under touch. touch-action:none (CSS) keeps the page from scrolling.
            const startEdgeDrag = (x0, subscribe) => {
                const W = box.clientWidth;
                const E0 = getEdges();
                if (!W || !E0) return;
                S.draggingEdge = k;
                html.classList.add("ah-dragging");
                h.classList.add("on");
                let last = E0;
                let unsub = () => {};
                const mv = (x) => {
                    const E = E0.slice();
                    if (k === 3) {
                        // The chat's right edge carries Outputs with it, so a narrower chat gives Outputs the freed space.
                        E[3] = Math.round(Math.max(layoutLo(E0, 3), Math.min(E0[5] - LAYOUT_MIN[2] - LAYOUT_GAP, E0[3] + (x - x0))));
                        E[4] = E[3] + LAYOUT_GAP;
                    } else E[k] = clampEdge(E0, k, E0[k] + (x - x0), W);
                    last = E;
                    saveLayoutEdges(E);
                    applyLayout();
                };
                const up = () => {
                    unsub();
                    h.classList.remove("on");
                    html.classList.remove("ah-dragging");
                    S.draggingEdge = -1;
                    if (last !== E0) clog(`Resized panel edge ${k + 1} of 6.`);
                };
                unsub = subscribe(mv, up);
            };
            h.addEventListener("pointerdown", (ev) => {
                if (ev.button !== 0 || ev.pointerType === "touch") return;
                ev.preventDefault();
                try { h.setPointerCapture(ev.pointerId); } catch (e) { /* ignore */ }
                startEdgeDrag(ev.clientX, (mv, up) => {
                    const m = (e) => mv(e.clientX);
                    h.addEventListener("pointermove", m);
                    h.addEventListener("pointerup", up);
                    h.addEventListener("pointercancel", up);
                    return () => { h.removeEventListener("pointermove", m); h.removeEventListener("pointerup", up); h.removeEventListener("pointercancel", up); };
                });
            });
            h.addEventListener("touchstart", (ev) => {
                if (ev.touches.length !== 1) return;
                ev.preventDefault();
                const id = ev.touches[0].identifier;
                const find = (list) => Array.from(list).find((t) => t.identifier === id);
                startEdgeDrag(ev.touches[0].clientX, (mv, up) => {
                    const m = (e) => { const t = find(e.touches); if (t) { e.preventDefault(); mv(t.clientX); } };
                    h.addEventListener("touchmove", m, { passive: false });
                    h.addEventListener("touchend", up);
                    h.addEventListener("touchcancel", up);
                    return () => { h.removeEventListener("touchmove", m); h.removeEventListener("touchend", up); h.removeEventListener("touchcancel", up); };
                });
            }, { passive: false });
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
        return S.sessions.find((s) => s.id === S.activeId) || S.sessions.find((s) => !s.archived) || null;
    }

    function updateChatSessionHeader() {
        const cur = currentSessionObj();
        const titleEl = $("ah-session-title");
        if (titleEl) titleEl.textContent = cur ? cur.title : "New session";
        const subEl = $("ah-session-sub");
        if (subEl) {
            const bits = [];
            const n = cur ? Number(cur.image_count || 0) : 0;
            const c = cur ? Number(cur.cost_usd || 0) : 0;
            if (n > 0) {
                // the active session knows its outputs, so split the count into images and videos
                const nVid = (cur && cur.id === S.activeId && Array.isArray(S.outputs)) ? doneImages().filter((r) => isVideoName(r.name)).length : Math.min(n, Number(cur && cur.video_count) || 0);
                bits.push(mediaCountText(Math.max(0, n - nVid), nVid));
            }
            if (c > 0) bits.push(`$${c.toFixed(2)}`);
            subEl.textContent = bits.join(" · ");
            subEl.hidden = !bits.length;
        }
    }

    const isUnnamed = (s) => s.title === "New session" || s.title === "New experiment";
    // An unnamed row shows what was first asked in it; the saved name is untouched.
    function sessionRowName(s) { return (isUnnamed(s) && s.first_message) || s.title; }
    // Same rule as the server's first_message field.
    function firstUserText(msgs) {
        const m = (msgs || []).find((x) => x.role === "user" && x.text && !x.text.startsWith("[FEEDBACK EPISODE"));
        return m ? m.text.replace(/\s+/g, " ").trim().slice(0, 80) : "";
    }

    // A session nothing has happened in yet is not listed. It stays in S.sessions (currentSessionObj needs it).
    const isHiddenSession = (s) => !!s && s.empty === true && !S.revealed.has(s.id);

    function revealSession(id, why) {
        const s = S.sessions.find((x) => x.id === id);
        if (!isHiddenSession(s)) return;
        S.revealed.add(id);
        clog(`Session ${id} is now listed (${why}).`);
        renderSessionsRail();
    }

    // Has anything happened in the open session? Text still being typed in the chat box does not count.
    function activeHasContent() {
        return S.outputs.some((r) => !r.carried) || S.pods.length > 0 || (S.nbCards || []).length > 0
            || Object.values(S.expNotes || {}).some((n) => String(n || "").trim())
            || Object.keys(S.expSent || {}).length > 0 || Object.keys(S.expGeneralSent || {}).length > 0
            || (S.expPinned || []).length > 0 || !!String(S.expGeneralNote || "").trim()
            || snapshotCurrentMessages().some((m) => m.role === "user");
    }

    function revealActiveIfUsed(why) {
        if (isHiddenSession(S.sessions.find((x) => x.id === S.activeId)) && activeHasContent()) revealSession(S.activeId, why);
    }

    // Made once: building a formatter for every row is slow.
    const TIME_FMT = new Intl.DateTimeFormat([], { hour: "numeric", minute: "2-digit" });
    const DAY_FMT = new Intl.DateTimeFormat([], { month: "short", day: "numeric" });
    // Start time of a session. Without `always`, only for sessions still carrying the default name (slim tooltips).
    function sessionWhen(s, groupLabel, always) {
        if (!always && !isUnnamed(s)) return "";
        const ts = Number(s.created_at || 0);
        if (!ts) return "";
        const d = new Date(ts * 1000);
        const time = TIME_FMT.format(d);
        // "Tonight", "Yesterday" and dated groups already name the day
        return groupLabel && groupLabel !== "Earlier" ? time : `${DAY_FMT.format(d)}, ${time}`;
    }

    // Archived sessions leave the list and the slim rail, but not while a pod, job or reply of theirs is still going.
    function isFiled(s) {
        if (!s || !s.archived) return false;
        const a = sessionActivity(s.id);
        return !(isBusyChat(s.id) || a.jobs || a.pod);
    }
    const filedSig = () => S.sessions.filter(isFiled).map((s) => s.id).join(",");
    let shownFiled = "";

    const newestFirst = (a, b) => Number(b.created_at || 0) - Number(a.created_at || 0);

    function sessionRowHtml(s, groupLabel) {
        const isAct = s.id === S.activeId;
        const pics = (s.thumbs || []).slice(0, 3);
        const cover = pics.length
            ? `<span class="ah-ses-cover">${railThumbHtml(pics[0], "ah-hid-img")}</span>`
            : `<span class="ah-ses-cover ah-ses-cover-empty">${s.is_experiment ? ICONS.flask : ICONS.chat}</span>`;
        const thumbs = pics.slice(1).map((u) =>
            `<span class="ah-ses-thumb">${railThumbHtml(u, "ah-hid-img")}</span>`
        ).join("");
        const total = Number(s.image_count || 0);   // includes videos
        const nVid = Math.min(total, Number(s.video_count) || 0);
        const metaParts = [sessionWhen(s, groupLabel, true)];
        if (total > 0) {
            const nImg = total - nVid;
            if (nImg > 0) metaParts.push(mediaCountText(nImg, 0));
            if (nVid > 0) metaParts.push(mediaCountText(0, nVid));
        } else if (s.messages_count > 0) metaParts.push(`${s.messages_count} msg`);
        if (s.cost_usd > 0) metaParts.push(`$${Number(s.cost_usd).toFixed(2)}`);
        const meta = metaParts.filter(Boolean).map((p) => `<span>${esc(p)}</span>`).join("");
        const name = sessionRowName(s);
        const editing = !!(S.renaming && S.renaming.id === s.id);
        const shown = S.naming.has(s.id) ? "Suggesting a name\u2026" : name;
        // an input may not sit inside a button, so a row being renamed is a plain box
        const tag = editing ? "div" : "button";
        return `<div class="ah-ses-wrap">` +
            `<${tag}${editing ? "" : ` type="button"`} class="ah-ses-row${isAct ? " active" : ""}${editing ? " renaming" : ""}" data-ses-id="${esc(s.id)}"${isAct ? ` aria-current="true"` : ""}>` +
            cover +
            `<span class="ah-ses-body">` +
            `<span class="ah-ses-row-top">` +
            (s.is_experiment ? `<span class="ah-ses-flask" title="Experiment session">${ICONS.flask}</span>` : "") +
            (editing
                ? `<input type="text" class="ah-ses-rename-input" maxlength="120" aria-label="Rename session" value="${esc(S.renaming.start)}">`
                : `<span class="ah-ses-name${S.naming.has(s.id) ? " naming" : ""}" title="${esc(name)}">${esc(shown)}</span>`) +
            `</span>` +
            `<span class="ah-ses-meta">${meta}</span>` +
            // the status tag is filled after drawing, so a changing percent never rebuilds the thumbnails
            `<span class="ah-ses-row-bot"${thumbs ? ` data-thumbs="1"` : " hidden"}>${thumbs}<span class="ah-ses-inds" data-ses-tag="${esc(s.id)}" hidden></span></span>` +
            `</span>` +
            `</${tag}>` +
            (editing ? "" : `<button type="button" class="ah-ses-more" data-ses-more="${esc(s.id)}" aria-label="${esc("Options for " + name)}" aria-haspopup="menu">${ICONS.dots}</button>`) +
            `</div>`;
    }

    function renderSessionsRail() {
        const list = $("ah-ses-list");
        const slim = $("ah-ses-slim-dots");
        if (!list || !slim) return;

        const q = S.searchQuery.trim().toLowerCase();
        const groups = S.groups.length ? S.groups : [{ label: "Tonight", sessions: S.sessions }];
        // the group lists are separate copies: draw from S.sessions, which follows what happens between reloads
        const byId = new Map(S.sessions.map((s) => [s.id, s]));
        observeSessionTags();
        for (const s of S.sessions) {
            if (isHiddenSession(s) && sessionTag(s.id)) S.revealed.add(s.id);
        }
        const rowsHtml = [];
        const wanted = (s) => !q || `${s.title || ""} ${s.first_message || ""}`.toLowerCase().includes(q);
        const listed = (s) => !isHiddenSession(s) && wanted(s);
        const section = (label, rows) => {
            if (!rows.length) return;
            rowsHtml.push(`<div class="ah-ses-group">${esc(label)}</div>`);
            for (const s of rows) rowsHtml.push(sessionRowHtml(s, label === "Pinned" ? "" : label));
        };
        section("Pinned", S.sessions.filter((s) => s.pinned && !s.archived && listed(s)).sort(newestFirst));
        for (const g of groups) {
            section(g.label, (g.sessions || []).map((s) => byId.get(s.id) || s)
                .filter((s) => !s.pinned && !isFiled(s) && listed(s)));
        }
        const filed = S.sessions.filter((s) => isFiled(s) && wanted(s)).sort(newestFirst);
        if (!rowsHtml.length && !filed.length) {
            rowsHtml.push(`<div class="ah-ses-none">${q ? "No matching sessions" : "Your sessions will appear here"}</div>`);
        }
        if (filed.length) {
            const open = !!q || S.archOpen;   // a search also looks inside the archive
            rowsHtml.push(`<button type="button" class="ah-ses-arch" data-ses-arch aria-expanded="${open}">Archived (${filed.length})<span aria-hidden="true">${open ? "\u25be" : "\u25b8"}</span></button>`);
            if (open) for (const s of filed) rowsHtml.push(sessionRowHtml(s, ""));
        }
        shownFiled = filedSig();
        // An unchanged list is left alone so its thumbnails do not blink; one with a title being typed is never rebuilt.
        const listHtml = rowsHtml.join("");
        const typing = !!(S.renaming && list.querySelector(".ah-ses-rename-input"));
        if (!typing && (list.__ahHtml !== listHtml || list.querySelector(".leaving"))) {
            const had = list.contains(document.activeElement) ? document.activeElement : null;
            const keep = had && (had.dataset.sesMore ? `[data-ses-more="${CSS.escape(had.dataset.sesMore)}"]`
                : had.dataset.sesId ? `.ah-ses-row[data-ses-id="${CSS.escape(had.dataset.sesId)}"]`
                    : had.hasAttribute("data-ses-arch") ? "[data-ses-arch]" : "");
            list.__ahHtml = listHtml;
            list.innerHTML = listHtml;
            const back = keep && list.querySelector(keep);
            if (back) back.focus({ preventScroll: true });
        }
        // Newly appeared sessions glide in (transform-only); the first render just records the rows.
        if (!S.seenSes) S.seenSes = new Set();
        const firstPaint = !S.sesPrimed;
        list.querySelectorAll(".ah-ses-row").forEach((r) => {
            const id = r.dataset.sesId;
            if (!S.seenSes.has(id)) {
                S.seenSes.add(id);
                if (!firstPaint) { r.classList.add("enter"); setTimeout(() => r.classList.remove("enter"), 400); }
            }
        });
        S.sesPrimed = true;

        // Collapsed slim rail thumbnails (up to 7)
        const slimHtml = S.sessions.filter((s) => !isHiddenSession(s) && !isFiled(s)).slice(0, 7).map((s) => {
            const isAct = s.id === S.activeId;
            const thumb = (s.thumbs && s.thumbs[0]) || "";
            const tip = [sessionRowName(s), sessionWhen(s, "")].filter(Boolean).join(" · ");
            return `<button type="button" class="ah-tile ah-ses-dot-tile${isAct ? " active" : ""}" data-ses-id="${esc(s.id)}" aria-label="${esc(sessionRowName(s))}" data-tip="${esc(tip)}" data-tip-base="${esc(tip)}">` +
                (thumb
                    ? railThumbHtml(thumb, "ah-hid-img")
                    : `<span class="ah-ses-dot-tile-empty">${esc((s.title || "S").slice(0, 2).toUpperCase())}</span>`) +
                `<span class="ah-ses-dot" hidden></span></button>`;
        }).join("");
        if (slim.__ahHtml !== slimHtml) { slim.__ahHtml = slimHtml; slim.innerHTML = slimHtml; }
        paintSessionTags();

        updateChatSessionHeader();
        scheduleLayout();   // once per frame, however often the list is redrawn
    }

    // ---- one status tag per session -------------------------------------------
    // Everything here is read from data the page already has (no requests of its own). First match wins.
    const NEW_RESULTS_KEY = "ah_new_results";
    const TAGS = {
        runSid: {},               // agent run id -> session that started it
        approvals: new Map(),     // approval id -> run id still waiting for an answer
        question: new Set(),      // sessions whose latest reply asks a question
        problem: {},              // session id -> { why, pod }
        earlyFail: {},            // run id -> why, when the run failed before its session was known
        jobSeen: new Map(),       // job id -> last status looked at
        podSid: {},               // pod id -> session that launched or woke it
        ses: new Map(),           // session id -> { pod, lastPs, waking, wakeSeen, launched } (one pod per session)
        fresh: new Set(),         // sessions with results not looked at yet
    };
    try { TAGS.fresh = new Set(JSON.parse(localStorage.getItem(NEW_RESULTS_KEY) || "[]").map(String)); } catch (e) { /* storage unavailable */ }

    function saveFreshResults() {
        try { localStorage.setItem(NEW_RESULTS_KEY, JSON.stringify(Array.from(TAGS.fresh))); } catch (e) { /* storage unavailable */ }
    }

    // The session a job is tagged to: the one whose agent run made it, else its recorded owner. "" when unknown.
    function tagOwner(j) {
        const sid = String((j && j.session_id) || "") || (j && j.run_id && (TAGS.runSid[j.run_id] || TAGS.runSid[aliasRun(j.run_id)])) || jobOwner(j);
        return sid === "-" ? "" : sid;
    }

    const isBusyChat = (sid) => !!(window.__chatState && typeof window.__chatState.isSessionBusy === "function" && window.__chatState.isSessionBusy(sid));
    const liveJob = (j) => JOB_LIVE.includes(String(j.status || "").toLowerCase()) && !runEndedEarly(aliasRun(j.run_id));

    function tagSes(sid) {
        let e = TAGS.ses.get(sid);
        if (!e) { e = { pod: null, lastPs: "", waking: false, wakeSeen: false, launched: false }; TAGS.ses.set(sid, e); }
        return e;
    }
    const podUp = (pod) => /^(creating|starting|running)$/i.test(String((pod || {}).status || ""));

    // Sessions a pod event without a session id can belong to: those with a launch or a pod, and those with unfinished jobs.
    function podSessions() {
        const out = new Set();
        for (const [sid, e] of TAGS.ses) if (e.launched || podUp(e.pod)) out.add(sid);
        if (!out.size && S.lastLaunchSid) out.add(S.lastLaunchSid);
        for (const j of (S.queueJobs || [])) if (liveJob(j) && tagOwner(j)) out.add(tagOwner(j));
        return out;
    }

    function setProblem(sid, why, pod) {
        if (sid) TAGS.problem[sid] = { why: String(why || "").replace(/\s+/g, " ").slice(0, 160), pod: !!pod };
    }

    function observeSessionTags() {
        // jobs: oldest finished first, unfinished last, so the latest thing that happened wins
        const at = (j) => (JOB_LIVE.includes(String(j.status || "").toLowerCase()) ? Infinity : Number(j.finished_at || 0));
        let freshChanged = false;
        for (const j of (S.queueJobs || []).slice().sort((a, b) => at(a) - at(b) || 0)) {
            const id = String(j.job_id || "");
            const st = String(j.status || "").toLowerCase();
            const prev = TAGS.jobSeen.get(id);
            if (!id || prev === st) continue;
            const sid = tagOwner(j);
            if (!sid) continue;   // not claimed yet: look again next time
            TAGS.jobSeen.set(id, st);
            const recent = !Number(j.finished_at || 0) || Number(j.finished_at) >= PAGE_T0;
            if (JOB_LIVE.includes(st)) {
                if (!JOB_LIVE.includes(prev)) delete TAGS.problem[sid];   // new work
            } else if (st === "done") {
                delete TAGS.problem[sid];
                if (recent && sid !== S.activeId && !TAGS.fresh.has(sid)) { TAGS.fresh.add(sid); freshChanged = true; }
            } else if ((st === "failed" || st === "error") && recent) {
                setProblem(sid, j.error || "a job failed");
            }
        }
        if (S.activeId && TAGS.fresh.delete(S.activeId)) freshChanged = true;
        if (S.sessions.length) {
            const known = new Set(S.sessions.map((s) => s.id));
            for (const sid of Array.from(TAGS.fresh)) if (!known.has(sid)) { TAGS.fresh.delete(sid); freshChanged = true; }
        }
        if (freshChanged) saveFreshResults();

        const live = S.podStatus || window.__lastPodStatus;
        if (live && live.status && S.activeId && (!live.session_id || live.session_id === S.activeId)) tagSes(S.activeId).pod = live;
        for (const [sid, e] of TAGS.ses) {
            const pod = e.pod || {};
            const ps = String(pod.status || "offline").toLowerCase();
            if (pod.pod_id && podUp(pod)) TAGS.podSid[pod.pod_id] = sid;
            if (ps === "error" && e.lastPs !== "error") setProblem(sid, pod.error || "the pod reported an error", true);
            e.lastPs = ps;
            const ready = ps === "running" && !!pod.comfy_ready;
            if (ready && TAGS.problem[sid] && TAGS.problem[sid].pod) delete TAGS.problem[sid];
            if (e.waking) {
                if (ready || ps === "error" || ps === "terminating" || (e.wakeSeen && (ps === "offline" || ps === "idle"))) e.waking = false;
                else if (ps === "starting" || ps === "running") e.wakeSeen = true;
            }
        }
    }

    // "Generating 2 of 5 · 43%": count and percent only when they are known.
    function generatingTag(sid) {
        const pod = (TAGS.ses.get(sid) || {}).pod || {};
        const booting = /^(creating|starting)$/i.test(String(pod.status || "")) || (String(pod.status || "").toLowerCase() === "running" && !pod.comfy_ready);
        const jobs = (S.queueJobs || []).filter((j) => tagOwner(j) === sid);
        const now = jobs.filter((j) => liveJob(j) && (String(j.status).toLowerCase() === "generating" || (String(j.status).toLowerCase() === "preparing" && !booting && !isWaitingJob(j))));
        if (!now.length) return null;
        const job = now.find((j) => String(j.status).toLowerCase() === "generating") || now[0];
        const runs = new Set(jobs.filter(liveJob).map((j) => aliasRun(j.run_id)).filter(Boolean));
        const batch = runs.has(aliasRun(job.run_id)) ? jobs.filter((j) => runs.has(aliasRun(j.run_id)) && String(j.status || "").toLowerCase() !== "cancelled") : [];
        const finished = batch.filter((j) => !JOB_LIVE.includes(String(j.status || "").toLowerCase())).length;
        const v = progView(job);
        const pct = v && v.pct != null && !v.idle ? Math.floor(v.pct) : null;
        const count = batch.length > 1 ? ` ${Math.min(batch.length, finished + 1)} of ${batch.length}` : "";
        const title = "Generating in this session" +
            (batch.length > 1 ? `: ${finished} of ${batch.length} finished` : "") +
            (pct != null ? `${batch.length > 1 ? "," : ":"} the current one is ${pct}% done` : "") + ".";
        return { kind: "gen", text: `Generating${count}${pct != null ? ` · ${pct}%` : ""}`, title };
    }

    function sessionTag(sid) {
        const tag = (kind, text, title) => ({ kind, text, title });
        if (Array.from(TAGS.approvals.values()).some((run) => TAGS.runSid[run] === sid)) return tag("ask", "Needs your answer", "The agent is waiting for your approval in this session.");
        if (TAGS.question.has(sid)) return tag("ask", "Needs your answer", "The agent asked you a question and is waiting for your answer.");
        const bad = TAGS.problem[sid];
        if (bad) return tag("bad", "Problem", (bad.pod ? "The pod did not start properly" : "The last run here failed") + (bad.why ? `: ${bad.why}` : "."));
        if (isBusyChat(sid)) return tag("reply", "Replying", "The agent is writing its reply.");
        const gen = generatingTag(sid);
        if (gen) return gen;
        const e = TAGS.ses.get(sid) || {};
        const pod = e.pod || {};
        const ps = String(pod.status || "offline").toLowerCase();
        const ready = ps === "running" && !!pod.comfy_ready;
        if (!e.waking && (ps === "creating" || ps === "starting" || (ps === "running" && !pod.comfy_ready))) return tag("setup", "Pod setting up", "The pod for this session is starting up.");
        if (e.waking) return tag("wake", "Waking", "A parked pod is being woken for this session.");
        // before "Pod active" and "Parked": the pod stays up or gets parked right after a result, which would hide it
        if (TAGS.fresh.has(sid)) return tag("new", "New results", "A result finished here since you last opened this session.");
        if (ready) return tag("on", "Pod active", "The pod used by this session is running.");
        const parked = ((S.parked && S.parked.parked_pods) || []).some((p) => {
            if (!p || !p.pod_id) return false;
            // the backend names the session that used the pod last; the answer never depends on which session is open
            return (p.waking ? TAGS.podSid[p.pod_id] || p.session_id : p.session_id || TAGS.podSid[p.pod_id]) === sid;
        });
        if (parked) return tag("park", "Parked", "This session's pod is parked and can be woken.");
        return null;
    }

    // Writes the tags into the rows and slim tiles already on screen; the DOM is only touched when something changed.
    function paintSessionTags() {
        const list = $("ah-ses-list"), slim = $("ah-ses-slim-dots");
        if (!list || !slim) return;
        const tags = new Map();
        const tagFor = (sid) => { if (!tags.has(sid)) tags.set(sid, sessionTag(sid)); return tags.get(sid); };
        list.querySelectorAll("[data-ses-tag]").forEach((box) => {
            const t = tagFor(box.dataset.sesTag);
            const key = t ? `${t.kind}|${t.text}|${t.title}` : "";
            if ((box.__tag || "") === key) return;
            box.__tag = key;
            box.hidden = !t;
            box.parentElement.hidden = !t && !box.parentElement.dataset.thumbs;
            if (!t) { box.innerHTML = ""; return; }
            let badge = box.firstElementChild;
            if (!badge || badge.dataset.kind !== t.kind) {
                box.innerHTML = `<span class="ah-ses-badge"><span class="ah-ses-ind ah-ses-ind-${t.kind}"></span><span class="ah-ses-tag-text"></span></span>`;
                badge = box.firstElementChild;
                badge.dataset.kind = t.kind;
            }
            const text = badge.lastElementChild;
            if (text.textContent !== t.text) text.textContent = t.text;
            // the app's tooltip moves "title" aside while the pointer is on it
            badge.setAttribute(badge.hasAttribute("data-ah-title") ? "data-ah-title" : "title", t.title);
        });
        slim.querySelectorAll(".ah-ses-dot-tile").forEach((tile) => {
            const t = tagFor(tile.dataset.sesId);
            const dot = tile.querySelector(".ah-ses-dot");
            if (!dot) return;
            const cls = t ? `ah-ses-dot ah-ses-ind ah-ses-ind-${t.kind}` : "ah-ses-dot";
            if (dot.className !== cls) dot.className = cls;
            if (dot.hidden !== !t) dot.hidden = !t;
            const tip = [tile.dataset.tipBase, t ? t.text : ""].filter(Boolean).join(" · ");
            if (tile.getAttribute("data-tip") !== tip) tile.setAttribute("data-tip", tip);
        });
    }

    // Called when something changed: redraw the list only if a hidden session now has a status to show.
    function syncSessionTags() {
        if (!$("ah-ses-list")) return;
        observeSessionTags();
        if (filedSig() !== shownFiled || S.sessions.some((s) => isHiddenSession(s) && sessionTag(s.id))) { renderSessionsRail(); return; }
        paintSessionTags();
    }

    // Live events that change a session's status. sid = the event's own session ("" = the event names none).
    function tagFromEvent(type, d, sid, foreign) {
        const targets = () => (sid ? [sid] : Array.from(podSessions()));
        const clearPodProblem = (id) => { if (TAGS.problem[id] && TAGS.problem[id].pod) delete TAGS.problem[id]; };
        if (type === "agent_approval_needed") {
            if (d.approval_id && d.run_id) TAGS.approvals.set(d.approval_id, d.run_id);
        } else if (type === "agent_approval_resolved") {
            TAGS.approvals.delete(d.approval_id);
        } else if (type === "agent_run_done") {
            for (const [id, run] of Array.from(TAGS.approvals)) if (run === d.run_id) TAGS.approvals.delete(id);
            const oc = String(d.outcome || "done");
            if (!["done", "cancelled", "stopped"].includes(oc)) {
                const why = String(d.error || d.last_error || oc.replace(/_/g, " "));
                if (TAGS.runSid[d.run_id]) setProblem(TAGS.runSid[d.run_id], why);
                else if (d.run_id) TAGS.earlyFail[d.run_id] = why;
            }
        } else if (type === "pod_launch_started") {
            // without an id: an AI launch while exactly one other session is replying belongs to that session (tag only)
            const busy = S.sessions.filter((s) => isBusyChat(s.id)).map((s) => s.id);
            const to = sid || (/^ai/.test(String(d.source || "")) && busy.length === 1 ? busy[0] : S.activeId);
            if (!to) return;
            const e = tagSes(to);
            e.pod = foreign ? { status: "creating" } : null;
            e.lastPs = ""; e.waking = false; e.launched = true;
            delete TAGS.problem[to];
        } else if (type === "boot_stage") {
            const label = String(d.label || "");
            const stage = Number(d.stage || 0);
            for (const id of targets()) {
                const e = tagSes(id);
                // the launch is moving again after a failed attempt
                if (d.status !== "failed") clearPodProblem(id);
                if (d.status === "failed") {
                    e.waking = false;
                    if (stage !== 2) setProblem(id, label || "the pod did not start", true);
                } else if (/^Resuming parked pod/i.test(label)) {
                    e.waking = true; e.wakeSeen = false;
                } else if (stage <= 1 && !/^Resum/i.test(label)) {
                    e.waking = false;
                }
                if (foreign && d.status !== "failed" && !(e.pod && e.pod.pod_id)) e.pod = { status: stage >= 2 ? "starting" : "creating" };
            }
        } else if (type === "pod_ready") {
            for (const id of targets()) {
                const e = tagSes(id);
                e.waking = false;
                if (!d.ready) setProblem(id, "ComfyUI did not respond in time", true);
                else if (foreign) e.pod = Object.assign({}, e.pod, { status: "running", comfy_ready: true });
            }
        }
    }

    // What every pod of every session cost: sid -> Map("pod id|billing start" -> figures last seen).
    const LEDGER = new Map();
    const podKey = (podId, billingAt) => podId + "|" + Math.round(Number(billingAt) || 0);
    function noteCost(sid, podId, billingAt, cost) {
        if (!sid || !podId) return null;
        let m = LEDGER.get(sid);
        if (!m) LEDGER.set(sid, (m = new Map()));
        const start = Math.round(Number(billingAt) || 0);
        // the start can be unknown at first or corrected by some seconds: still the same run, counted once
        let e = Array.from(m.values()).filter((x) => x.pod_id === podId && (!start || !x.start || Math.abs(x.start - start) <= 120)).pop();
        if (e && start && !e.start) e.start = start;
        if (!e) m.set(podKey(podId, start), (e = { start, pod_id: podId, cost: 0, last: null, first_at: 0, at: 0, ready_at: 0, gone: false }));
        e.cost = Math.max(e.cost, Number(cost) || 0);
        return e;
    }
    function ledgerCost(sid) {
        let sum = 0;
        for (const e of (LEDGER.get(sid) || new Map()).values()) sum += e.cost;
        return Math.round(sum * 10000) / 10000;
    }
    // The open session's own pod status, never another session's.
    function ownPodStatus(sid) {
        const by = window.crdPodBySession;
        const st = by ? (by[sid] || LIVE_PODS.get(sid)) : (S.podStatus || window.__lastPodStatus);
        return st && st.session_id && st.session_id !== sid ? null : st;
    }
    function noteLivePods(pods) {
        const now = Date.now() / 1000;
        const listed = new Set();
        for (const p of pods) {
            if (!p || !p.session_id || !p.pod_id) continue;
            const e = noteCost(p.session_id, p.pod_id, p.billing_started_at, p.estimated_cost);
            listed.add(e);
            Object.assign(e, { last: p, at: now, gone: false });
            if (!e.first_at) e.first_at = now;
            if (p.comfy_ready && !e.ready_at) { e.ready_at = Number(p.ready_at) > 0 ? Number(p.ready_at) : now; e.ready_seen = now; }
            const kept = p.session_id !== S.activeId && POD_STASH.get(p.session_id);
            if (kept && Number(p.estimated_cost) > 0) kept.G.lastCost = Number(p.estimated_cost);
        }
        for (const [sid, m] of LEDGER) {
            for (const e of m.values()) {
                if (!e.last || e.gone || listed.has(e)) continue;
                e.gone = true;
                if (sid !== S.activeId) saveBackgroundCost(sid);
            }
        }
    }
    // A background session's pod has ended: save only its cost, without loading the session.
    async function saveBackgroundCost(sid) {
        const row = S.sessions.find((s) => s.id === sid);
        const total = ledgerCost(sid);
        if (!S.restored || sid === S.activeId || !row || !(total > (Number(row.cost_usd) || 0) + 0.00005)) return;
        try {
            await apiJson(`/api/sessions/${encodeURIComponent(sid)}`, {
                method: "PATCH",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ cost_usd: total }),
            });
            for (const s of [row].concat(...S.groups.map((g) => g.sessions || []))) if (s.id === sid) s.cost_usd = total;
            renderSessionsRail();
            clog(`Saved the pod cost of background session ${sid}: $${total.toFixed(4)}.`);
        } catch (e) {
            clog(`Could not save the pod cost of session ${sid}: ` + (e && e.message || e), "warn");
        }
    }
    // Where this card's launch began: the backend's launch time when the page only made the card later.
    function podStartBase(rec) {
        const launched = Number(rec.launch_at) || 0;
        return launched && launched < rec.t_launch ? launched : rec.t_launch;
    }
    // The backend's own ready time, unless it is from before this launch (an earlier run of the pod).
    function podReadyTime(rec, readyAt, fallback) {
        const at = Number(readyAt) || 0;
        return at > 0 && at >= podStartBase(rec) ? at : fallback;
    }
    // The open session's pod cards catch up with what the live list showed while it was in the background.
    function applySeenPods(sid, relaunchAt) {
        for (const e of (LEDGER.get(sid) || new Map()).values()) {
            const p = e.last;
            if (!p) continue;
            const billed = Number(p.billing_started_at) || 0;
            let rec = S.pods.filter((r) => r.pod_id === e.pod_id).pop();
            // launched while this session was open, got its pod id after it was left
            if (!rec) rec = S.pods.find((r) => r.open && !r.pod_id && e.at >= r.ts && (!relaunchAt || e.first_at < relaunchAt));
            if (!rec || !rec.open) continue;
            const had = rec.bill_at || rec.billing_at || 0;
            if (had && billed && Math.round(had) !== Math.round(billed)) continue;   // an earlier run of the same pod
            Object.assign(rec, { pod_id: e.pod_id, seen_live: true });
            if (p.gpu_label) rec.gpu = p.gpu_label;
            if (p.cloud_type) rec.cloud = p.cloud_type;
            if (p.provider) rec.provider = p.provider;
            if (p.provider_label) rec.provider_label = p.provider_label;
            if (Number(p.cost_per_hr) > 0) rec.rate = Number(p.cost_per_hr);
            if (e.cost > (rec.cost || 0)) rec.cost = e.cost;
            if (Number(p.runtime_seconds) > (rec.run_s || 0)) rec.run_s = Number(p.runtime_seconds);
            if (billed) { rec.bill_at = billed; if (!rec.billing_at) rec.billing_at = billed; }
            if (Number(p.launch_started_at) > 0 && !rec.launch_at) rec.launch_at = Number(p.launch_started_at);
            if (e.ready_at && !rec.t_ready) rec.t_ready = podReadyTime(rec, e.ready_at, e.ready_seen);
            if (e.gone) closePodRecord(rec, "its pod ended while another session was open", e.at);
            else scheduleSave("its pod card caught up");
        }
    }

    // The app's list of every session's live pod: the tags of sessions in the background come from this.
    const LIVE_PODS = new Map();
    function onLivePods(d) {
        if (!Array.isArray(d.pods)) return;
        noteLivePods(d.pods);
        LIVE_PODS.clear();
        for (const p of d.pods) {
            if (!p || !p.session_id) continue;
            LIVE_PODS.set(p.session_id, p);
            tagSes(p.session_id).pod = p;
            const kept = POD_STASH.get(p.session_id);
            if (kept && p.pod_id) kept.lastPod = p;   // for its pod card, if the pod is gone before the session is opened
        }
        for (const [sid, e] of TAGS.ses) if (sid !== S.activeId && !LIVE_PODS.has(sid) && e.pod && e.pod.status !== "offline") e.pod = { status: "offline" };
        syncSessionTags();
    }

    function onAgentRunMapped(d) {
        if (!d.runId || !d.sid) return;
        TAGS.runSid[d.runId] = d.sid;
        delete TAGS.problem[d.sid];   // new work
        if (TAGS.earlyFail[d.runId]) { setProblem(d.sid, TAGS.earlyFail[d.runId]); delete TAGS.earlyFail[d.runId]; }
        syncSessionTags();
    }

    function onSessionChat(d) {
        if (!d.sid) return;
        if (d.what === "sent") { TAGS.question.delete(d.sid); delete TAGS.problem[d.sid]; }
        else if (d.what === "reply") { if (/```card(?:(?!```)[\s\S])*?"type"\s*:\s*"question"/.test(String(d.text || ""))) TAGS.question.add(d.sid); }
        else if (d.what === "error") setProblem(d.sid, d.text);
        syncSessionTags();
    }

    // Which job / image / plan card belongs to which session (built from every saved session).
    function rebuildOwnerMap() {
        const next = {};
        // a duplicate holds the same keys as its original: the open session wins
        const open = S.sessions.filter((s) => s.id === S.activeId);
        for (const s of S.sessions.concat(open)) {
            for (const k of (s.owned_keys || [])) next[k] = s.id;
        }
        // keep in-memory claims made since the last save (they are not on disk yet)
        for (const k of Object.keys(S.owner)) if (!next[k]) next[k] = S.owner[k];
        S.owner = next;
    }

    // Replies to list requests sent before a switch, create or delete, or overtaken by a newer reply, are ignored.
    let listAsked = 0, listFloor = 0;
    function dropOlderLists() { listFloor = listAsked; }

    // Only start-up takes the open session from the server: a reload never changes which session is on screen.
    async function loadSessions() {
        const asked = ++listAsked;
        try {
            const data = await apiJson("/api/sessions");
            if (asked <= listFloor) { clog("An out-of-date session list was ignored."); return; }
            listFloor = asked;
            S.sessions = Array.isArray(data.sessions) ? data.sessions : [];
            S.groups = Array.isArray(data.groups) ? data.groups : [];
            if (!S.restored && !S.activeId) S.activeId = data.active_id || (S.sessions.find((s) => !s.archived) || {}).id || "";
            for (const id of OUTBOX.keys()) noteRow(id, unsent(id));   // newer than what the server has
            sessionChanged();
            rebuildOwnerMap();
            renderSessionsRail();
        } catch (err) {
            clog("Could not load sessions: " + (err && err.message || err), "warn");
        }
    }

    // A session that was just created is listed at once, before the list is read again.
    function addRow(row) {
        const had = S.sessions.findIndex((s) => s.id === row.id);
        if (had >= 0) S.sessions.splice(had, 1);
        S.sessions.unshift(row);
        if (!S.groups.length) return;
        for (const g of S.groups) g.sessions = (g.sessions || []).filter((s) => s.id !== row.id);
        if (S.groups[0].label !== "Tonight") S.groups.unshift({ label: "Tonight", sessions: [] });
        S.groups[0].sessions.unshift(row);
    }

    function snapshotCurrentMessages(ofBox) {
        const box = ofBox || $("assistant-messages");
        if (!box) return [];
        const out = [];
        box.querySelectorAll(":scope > .msg-user, :scope > .msg-ai").forEach((el) => {
            const role = el.classList.contains("msg-user") ? "user" : "assistant";
            const text = (el.textContent || "").trim();
            if (text) out.push({ role, text: text.slice(0, 4000) });
        });
        return out.slice(-300);
    }

    // ---- per-session outputs -------------------------------------------------
    const baseName = (f) => String(f || "").replace(/\\/g, "/").split("/").pop();
    const JOB_LIVE = ["pending", "preparing", "generating"];

    function jobOwner(j) {
        if (!j) return "";
        const byJob = S.owner["job:" + j.job_id];
        if (byJob) return byJob;
        for (const f of (j.output_files || [])) {
            const o = S.owner["img:" + baseName(f)];
            if (o) return o;
        }
        return "";
    }

    // A retried plan's new run id maps back to the ORIGINAL run id so both attempts are ONE plan entry.
    function aliasRun(id) { id = String(id || ""); return Object.prototype.hasOwnProperty.call(S.runAlias, id) ? S.runAlias[id] : id; }
    try { Object.assign(S.runAlias, JSON.parse(localStorage.getItem("ahRunAlias") || "{}")); } catch (e) { /* none saved */ }

    // ------------------------------------------------------------------ Job times (2026-12-30): a card's time is GENERATION only.
    // exec_* are ComfyUI's own times (unix s, 0 = unknown). Unknown shows nothing rather than a wrong number.
    function genSecs(j) {
        if (!j) return 0;
        let s = Number(j.exec_secs) || 0;
        if (!s && Number(j.exec_started_at) > 0 && Number(j.exec_finished_at) > 0) s = j.exec_finished_at - j.exec_started_at;
        // Nano Banana runs in the browser: there is no queue or pod, so its own start to finish IS the generation.
        if (!s && j.source === "nano_banana" && j.started_at && j.finished_at) s = j.finished_at - j.started_at;
        return s > 0 ? Math.max(1, Math.round(s)) : 0;
    }
    // Waited in queue / getting ready / generating / saving, each null when unknown.
    function jobTimes(j) {
        if (j._stored) return j._tm || {};
        const gap = (a, b) => (Number(a) > 0 && Number(b) >= Number(a)) ? Math.round(b - a) : null;
        const nb = j.source === "nano_banana";
        return { q: nb ? null : gap(j.created_at, j.started_at), r: gap(j.started_at, j.exec_started_at), g: genSecs(j) || null, s: gap(j.exec_finished_at, j.finished_at) };
    }

    function recordFromJob(j) {
        const p = j.params || {};
        const rawOut = (j.output_files && j.output_files[0]) ? String(j.output_files[0]) : "";
        const u = buildOutputUrls(rawOut, j.date, j.finished_at || j.created_at);
        const st = String(j.status || "").toLowerCase();
        return {
            k: "job:" + j.job_id,
            job_id: j.job_id,
            name: u.name,
            date: u.date,
            status: st === "done" ? "done" : (st === "failed" || st === "error" || st === "cancelled") ? "failed" : "open",
            error: st === "failed" || st === "error" ? String(j.error || "").slice(0, 200) : "",
            source: j.source || "",
            run_id: aliasRun(j.run_id) || "",
            ts: Number(j.created_at || 0),
            fin: Number(j.finished_at || 0),
            pod_k: S.jobPod[j.job_id] || "",
            dur: genSecs(j), gen: genSecs(j) ? 1 : 0, tm: jobTimes(j),   // generation only (2026-12-30)
            exp_id: expIdFor(j, u.name, 0),
            step_s: stepSecs(j),
            is_video: isVideoJob(j),
            p: {
                post_title: p.post_title || "", job_name: p.job_name || "", plan_title: p.plan_title || "", seed: p.seed, width: p.width, height: p.height,
                steps: p.steps, cfg: p.cfg, sampler: p.sampler, scheduler: p.scheduler,
                prompt: String(p.prompt || "").slice(0, 600), negative_prompt: String(p.negative_prompt || "").slice(0, 300),
                ...Object.fromEntries(["experiment_group", "experiment_role", "experiment_variable", "intent"].filter((k) => p[k]).map((k) => [k, String(p[k]).slice(0, k === "intent" ? 2000 : 300)])),
                ...Object.fromEntries(["experiment_image_ids", "planned_width", "planned_height"].filter((k) => p[k]).map((k) => [k, p[k]])),
            },
            models: (j.models || []).slice(0, 12).map((m) => ({ type: m.type, filename: m.filename, strength: m.strength })),
        };
    }

    function recordFromImage(name, title, date) {
        const u = buildOutputUrls(name, date || "", 0);
        return { k: "img:" + u.name, job_id: "", name: u.name, date: u.date, status: "done", source: "", run_id: "", ts: Date.now() / 1000,
            exp_id: S.expIds[u.name] || "", p: { post_title: title || "" }, models: [] };
    }

    // Claim jobs / images / plan cards that no session owns yet for the ACTIVE session, then mirror the
    // active session's items into S.outputs (the list that is saved with the session).
    // ONE record per image name: a job record (it knows the job, run and pod) always beats an "img:" record that
    // the classic-card scan made before the job had its file name (seen in dist/sessions.json 2026-12-18).
    function dedupeOutputs(list) {
        const byName = new Map();
        const keep = [];
        for (const r of list) {
            if (!r || r.kind === "pod") continue;
            if (r.name && S.deleted.has(r.name)) continue;
            if (!r.name) { keep.push(r); continue; }
            const old = byName.get(r.name);
            if (!old) { byName.set(r.name, r); continue; }
            const winner = (r.job_id && !old.job_id) ? r : (!r.job_id && old.job_id) ? old : ((r.ts || 0) >= (old.ts || 0) ? old : r);
            byName.set(r.name, winner);
        }
        return keep.concat(Array.from(byName.values())).sort((a, b) => (a.ts || 0) - (b.ts || 0));
    }

    function openPod() { return S.pods.find((p) => p.open) || null; }

    // Which pod card a job belongs to: the pod that was open when it was queued / ran (pods never overwrite each other).
    function assignPods() {
        const op = openPod();
        if (!op) return;
        for (const j of (S.queueJobs || [])) {
            if (S.jobPod[j.job_id] || jobOwner(j) !== S.activeId || (j.session_id && j.session_id !== S.activeId)) continue;
            const st = String(j.status || "").toLowerCase();
            if (!JOB_LIVE.includes(st) && Number(j.finished_at || 0) && Number(j.finished_at) < op.ts) continue; // finished before this pod existed
            S.jobPod[j.job_id] = op.k;
        }
    }

    const PAGE_T0 = Date.now() / 1000;   // when this app window opened

    function syncOutputsRecords() {
        const ses = currentSessionObj();
        if (!ses || !S.restored) return;
        assignPods();
        let claimed = 0;
        for (const j of (S.queueJobs || [])) {
            const key = "job:" + j.job_id;
            if (jobOwner(j)) continue;
            if (j.session_id && j.session_id !== S.activeId) continue;   // another session's job: never claimed or marked here
            const live = JOB_LIVE.includes(String(j.status || "").toLowerCase());
            const fresh = Number(j.created_at || 0) >= Number(ses.created_at || 0) - 2;
            // Only this session's own work is claimed: the job is already in this session's saved list, its plan run
            // already has an owned record here, or it was started from this open session in this app window.
            const ownedKeys = new Set(ses.owned_keys || []);
            const rid = aliasRun(j.run_id);
            const runOwned = !!rid && S.outputs.some((r) => r.run_id && aliasRun(r.run_id) === rid);
            let why = "";
            if (ownedKeys.has(key)) why = "it is in this session's saved list";
            else if (live && j.session_id === S.activeId) why = "the server says it is this session's job";
            else if (runOwned) why = "its plan run already belongs to this session";
            else if ((live || fresh) && Number(j.created_at || 0) >= PAGE_T0 - 2) why = "it was started from this session in this app window";
            S.owner[key] = why ? S.activeId : "-";
            if (why) { claimed++; clog(`Job ${j.job_id} (${j.status}) now belongs to session "${ses.title}" because ${why}.`); }
            else clog(`Job ${j.job_id} (${j.status}) is NOT shown in session "${ses.title}" (${S.activeId}): it is not in this session's own list and was not started from it.`);
        }
        const byKey = new Map(S.outputs.map((r) => [r.k, r]));
        let changed = false;
        for (const j of (S.queueJobs || [])) {
            if (jobOwner(j) !== S.activeId) continue;
            if (S.dropJobs && S.dropJobs.has(j.job_id)) continue;   // a retried attempt's dead job: never shown again
            const rec = recordFromJob(j);
            if (rec.name && S.deleted.has(rec.name)) continue;
            const old = byKey.get(rec.k);
            if (!old || JSON.stringify(old) !== JSON.stringify(rec)) {
                byKey.set(rec.k, rec);
                changed = true;
            }
        }
        // A running job of this session has no output file name yet, so an unmatched picture may still be its result.
        const unfinished = (S.queueJobs || []).some((j) => JOB_LIVE.includes(String(j.status || "").toLowerCase()) && jobOwner(j) === S.activeId);
        // finished images shown by the classic panel that no job record covers
        document.querySelectorAll("#chat-gen-list .msg-image, #assistant-messages .msg-image").forEach((card) => {
            const img = card.querySelector("img, video");
            const name = baseName(img ? (img.getAttribute("alt") || img.getAttribute("title") || img.getAttribute("src") || "") : "");
            if (!name || /^[?]/.test(name) || S.deleted.has(name)) return;
            const key = "img:" + name;
            const covered = Array.from(byKey.values()).some((r) => r.name === name);
            if (!S.owner[key]) {
                if (covered || new Set(ses.owned_keys || []).has(key)) { S.owner[key] = S.activeId; claimed++; }
                else if (!unfinished) {   // left undecided while a job runs; a later pass decides
                    S.owner[key] = "-";
                    clog(`Image ${name} is NOT counted in session "${ses.title}" (${S.activeId}): it is not in this session's own list and none of this session's jobs made it.`);
                }
            }
            if (S.owner[key] !== S.activeId) return;
            if (!covered) {
                const t = ((card.querySelector(".msg-image-caption span") || {}).textContent || "").trim();
                const rec = recordFromImage(name, t, "");
                // An image shown in this chat that no job of this session made was carried in from elsewhere
                // (for example "animate this image" from another session). It is kept, but marked, not passed off as new work.
                rec.carried = true;
                byKey.set(key, rec);
                changed = true;
                clog(`Image ${name} appears in this session's chat but was not made by this session's jobs — kept as a carried-in image (own outputs are counted without it).`);
            }
        });
        const merged = dedupeOutputs(Array.from(byKey.values()));
        if (merged.length !== byKey.size) changed = true;   // an "img:" twin was dropped
        if (changed || claimed) {
            S.outputs = merged.slice(-400);
            for (const r of S.outputs) S.owner[r.k] = S.activeId;
            scheduleSave("outputs changed");
        }
    }

    // finished images, one per name, never a deleted one
    // Videos are counted as videos, not images (2026-12-20): a job is a video when params.frames > 0 or its output is .mp4/.webm.
    function isVideoName(n) { return /\.(mp4|webm)$/i.test(String(n || "")); }
    function isVideoJob(j) {
        if (!j) return false;
        if (Boolean(j.is_video)) return true;
        const f = Number(j.params && j.params.frames);
        return (f > 0) || isVideoName(j.output_files && j.output_files[0]);
    }
    function mediaCountText(nImg, nVid) {
        const parts = [];
        if (nImg > 0) parts.push(`${nImg} image${nImg === 1 ? "" : "s"}`);
        if (nVid > 0) parts.push(`${nVid} video${nVid === 1 ? "" : "s"}`);
        return parts.join(" · ");
    }

    function doneImages() {
        const seen = new Set();
        return S.outputs.filter((r) => r.status === "done" && r.name && !r.carried && !S.deleted.has(r.name) && !seen.has(r.name) && seen.add(r.name));
    }

    function sessionThumbs() {
        return doneImages().slice(-4).reverse()
            .map((r) => `/api/outputs/thumb?date=${encodeURIComponent(r.date)}&name=${encodeURIComponent(r.name)}`);
    }

    // a session's card = its own pictures plus the ones added from the Gallery (same merge as the server)
    function setRailMedia(cur, own, count, videos) {
        const key = (u) => {
            const url = new URL(u, location.origin);
            const name = url.searchParams.get("name");
            if (name) return `${url.searchParams.get("date") || ""}/${name}`;
            return url.pathname.split("/").slice(-2).map(decodeURIComponent).join("/");
        };
        const mine = new Set((cur.id === S.activeId ? doneImages().map((r) => `${r.date || ""}/${r.name}`) : []).concat(own.map(key)));
        const extra = (cur.added_thumbs || []).filter((u) => !mine.has(key(u)));
        cur.thumbs = own.slice(0, 1).concat(extra, own.slice(1)).slice(0, 4);
        cur.image_count = count + extra.length;
        cur.video_count = videos;
    }

    // the sessions rail follows what is in the panel right now (no waiting for a reload)
    function refreshRailRow() {
        const cur = S.sessions.find((x) => x.id === S.activeId);
        if (!cur) return;
        if (hasOwnOutputRecords()) {
            setRailMedia(cur, sessionThumbs(), doneImages().length, doneImages().filter((r) => isVideoName(r.name)).length);
        }
        revealActiveIfUsed("new output");
        renderSessionsRail();
    }

    // ---- saving ---------------------------------------------------------------
    const hasOwnOutputRecords = () => S.outputs.length > 0 || S.deleted.size > 0;

    function buildSavePayload() {
        const cs = window.__chatState ? window.__chatState.get() : null;
        const msgs = snapshotCurrentMessages();
        const pod = ownPodStatus(S.activeId) || {};
        const thumbs = sessionThumbs();
        const payload = {
            messages: msgs,
            messages_count: msgs.length,
            outputs: S.outputs.concat(S.pods),
            outputs_deleted: Array.from(S.deleted).slice(-2000),
            thumbs,
            image_count: doneImages().length,
            video_count: doneImages().filter((r) => isVideoName(r.name)).length,
            nb_cards: Array.isArray(S.nbCards) ? S.nbCards : [],
            experiment_state: { ratings: S.expRatings, ratings_scale: S.expRatingsScale, ratings_migrated: S.expRatingsMigrated, notes: S.expNotes, notes_ts: S.expNoteTs, pinned: S.expPinned, sent: S.expSent, general: S.expGeneralNote, general_sent: S.expGeneralSent, exp_ids: S.expIds },
        };
        // Pictures added from the Gallery live only in the saved thumbs: a session without output records must not blank them.
        if (!hasOwnOutputRecords()) { delete payload.thumbs; delete payload.image_count; delete payload.video_count; }
        if (cs) {
            payload.history = cs.history;
            payload.transcript = cs.transcript;
            payload.chat_html = cs.html;
            payload.inline_images = cs.inline;
            const meta = Object.assign({}, cs.meta || {});
            const cid = typeof window.__getActiveAiConfigId === "function" ? window.__getActiveAiConfigId() : "";
            if (cid) meta.ai_config_id = cid;
            payload.chat_meta = meta;
        }
        // Only this session's own pods: the sum over every pod it used (one pod run counts once), never below what is saved.
        for (const r of S.pods) noteCost(S.activeId, r.pod_id, r.bill_at || r.billing_at, r.cost);
        let current = 0;
        if (Number(pod.estimated_cost) > 0 && (S.pods.length > 0 || S.lastLaunchSid === S.activeId)) {
            current = Number(pod.estimated_cost);
            const op = openPod();
            noteCost(S.activeId, pod.pod_id, (op && op.pod_id === pod.pod_id && (op.bill_at || op.billing_at)) || pod.billing_started_at, current);
        }
        const total = Math.max(current, ledgerCost(S.activeId));
        if (total > 0) {
            const cur = currentSessionObj();
            payload.cost_usd = Math.max(total, (cur && cur.cost_usd) || 0);
        }
        return payload;
    }

    function scheduleSave(why) {
        if (!S.restored || S.sessionBusy || !S.activeId) return;
        revealActiveIfUsed(why || "change");
        S.dirty = true;
        clearTimeout(S.saveTimer);
        S.saveTimer = setTimeout(() => { saveSessionNow(why || "change"); }, 1500);
    }

    async function saveSessionNow(why) {
        clearTimeout(S.saveTimer);
        S.saveTimer = 0;
        if (!S.restored || !S.activeId || S.clearing === S.activeId) return;
        const id = S.activeId;
        const payload = buildSavePayload();
        revealActiveIfUsed(why || "save");
        const sig = saveSig(id, payload);
        S.dirty = false;
        // unchanged: nothing new to send, but an earlier save that has not landed yet is still waited for
        if (sig === SIGS.get(id) && why !== "force") return OUTBOX.has(id) ? flushSave(id) : undefined;
        SIGS.set(id, sig);
        noteRow(id, payload);   // the list is right at once, without a reload
        return queueSave(id, payload, why || "change");
    }

    // What each session last held when it was sent (or read from disk). Compared by content; only running clocks
    // in the chat markup are ignored.
    const SIGS = new Map();
    const CLOCKS = /\b\d+(?::\d\d)+\b|\b\d+(?:\.\d+)?\s?(?:s|sec|min|m|h)\b/g;
    function saveSig(id, payload) {
        return id + "|" + JSON.stringify(payload, (k, v) => (k === "chat_html" ? String(v || "").replace(CLOCKS, "#") : v));
    }

    // Saves go out one at a time per session, in order. What has not landed stays here until it does.
    const OUTBOX = new Map();   // session id -> { body: waiting, flying: being sent, run, timer, tries, why }
    const RETRY_MS = [2000, 5000, 15000, 30000];
    function unsent(id) {
        const e = OUTBOX.get(id);
        return e && (e.flying || e.body) ? Object.assign({}, e.flying, e.body) : null;
    }
    // A newer save is laid over an older one that is still waiting, so stale content never follows newer content.
    function queueSave(id, body, why) {
        let e = OUTBOX.get(id);
        if (!e) { e = { body: null, flying: null, run: null, timer: 0, tries: 0, why: "" }; OUTBOX.set(id, e); }
        e.body = Object.assign({}, e.body, body);
        e.why = why;
        return flushSave(id);
    }
    // Resolves true once everything waiting for the session is saved, false when a save failed (it is tried again).
    function flushSave(id) {
        const e = OUTBOX.get(id);
        if (!e) return Promise.resolve(true);
        clearTimeout(e.timer);
        if (!e.run) e.run = sendSaves(id, e).finally(() => { e.run = null; });
        return e.run;
    }
    async function sendSaves(id, e) {
        while (e.body && OUTBOX.get(id) === e) {
            const body = e.body;
            e.body = null;
            e.flying = body;
            try {
                const saved = await apiJson(`/api/sessions/${encodeURIComponent(id)}`, {
                    method: "PATCH",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(body),
                });
                e.flying = null;
                e.tries = 0;
                saveLanded(id, body, saved, e.why);
            } catch (err) {
                e.flying = null;
                if (err && err.status === 404) break;   // the session no longer exists
                e.body = Object.assign({}, body, e.body);
                clog(`Could not save session ${id}, it will be tried again: ` + (err && err.message || err), "warn");
                if (!e.tries) AH.toast("Could not save a session yet - it will be tried again.", "error");
                e.timer = setTimeout(() => { if (OUTBOX.get(id) === e) flushSave(id); }, RETRY_MS[Math.min(e.tries, RETRY_MS.length - 1)]);
                e.tries += 1;
                return false;
            }
        }
        if (OUTBOX.get(id) === e) OUTBOX.delete(id);
        return true;
    }
    function dropSaves(id) {
        const e = OUTBOX.get(id);
        if (e) clearTimeout(e.timer);
        OUTBOX.delete(id);
        SIGS.delete(id);
    }

    // The list row follows what is being saved (thumbs, counts, first message), without a full reload.
    function noteRow(id, payload) {
        const cur = S.sessions.find((s) => s.id === id);
        if (!cur || !payload) return;
        if (payload.thumbs) setRailMedia(cur, payload.thumbs, payload.image_count, payload.video_count);
        if (payload.messages_count !== undefined) cur.messages_count = payload.messages_count;
        if (payload.outputs) cur.owned_keys = payload.outputs.map((r) => r.k);
        if (payload.cost_usd) cur.cost_usd = payload.cost_usd;
        if (payload.messages) {
            const first = firstUserText(payload.messages);
            if (first !== (cur.first_message || "")) {
                for (const s of [cur].concat(...S.groups.map((g) => g.sessions || []))) if (s.id === id) s.first_message = first;
                renderSessionsRail();
            }
        }
    }

    function saveLanded(id, body, saved, why) {
        if (body.chat_meta && body.chat_meta.ai_config_id) savedAiCfg.set(id, body.chat_meta.ai_config_id);
        clog(`Saved session ${id} (${why}): ${(body.history || []).length} AI-memory entries, ${(body.messages || []).length} chat lines, ${body.outputs ? body.outputs.length : "unchanged"} output records.`);
        const cur = S.sessions.find((s) => s.id === id);
        const row = saved && saved.session;
        if (!cur || !row) return;
        if (row.added_thumbs) cur.added_thumbs = row.added_thumbs;
        if (cur.empty === true && row.empty === false) { cur.empty = false; renderSessionsRail(); }
    }

    // Before a chat request: the open session's AI configuration must already be saved on the backend.
    const savedAiCfg = new Map();
    window.__ahEnsureAiConfigSaved = async () => {
        const cid = typeof window.__getActiveAiConfigId === "function" ? window.__getActiveAiConfigId() : "";
        if (cid && S.activeId && savedAiCfg.get(S.activeId) !== cid) await saveSessionNow("AI configuration before a message");
    };

    // Only the chat of a hidden session: its outputs, ratings and cost were saved when it was left.
    function hiddenSavePayload(sid) {
        const cs = window.__chatState;
        const chat = cs && cs.getHidden ? cs.getHidden(sid) : null;
        if (!chat) return null;
        const msgs = snapshotCurrentMessages(chat.box);
        return {
            messages: msgs,
            messages_count: msgs.length,
            history: chat.history,
            transcript: chat.transcript,
            chat_html: chat.html,
            inline_images: chat.inline,
            chat_meta: chat.meta,
        };
    }

    async function saveHiddenSession(sid, why) {
        if (!S.restored || sid === S.activeId || S.clearing === sid) return;
        const payload = hiddenSavePayload(sid);
        if (!payload) return;
        window.__chatState.markSaved(sid);   // the queued copy is kept until it is saved
        SIGS.delete(sid);
        return queueSave(sid, payload, why);
    }

    // A hidden chat changed (agent step, approval card): save it within a few seconds.
    const hiddenSaveTimers = new Map();
    function hiddenChatChanged(box) {
        const cs = window.__chatState;
        const sid = cs && cs.markUnsaved ? cs.markUnsaved(box) : "";
        if (!sid || hiddenSaveTimers.has(sid)) return;
        hiddenSaveTimers.set(sid, setTimeout(() => {
            hiddenSaveTimers.delete(sid);
            // while its reply is still streaming, the end of the reply saves it
            if (!cs.isSessionBusy(sid)) saveHiddenSession(sid, "the hidden chat changed");
        }, 4000));
    }

    // Last chance when the window closes or the page reloads: a beacon when small, a blocking request when large.
    function saveOnUnload() {
        if (!S.restored) return;
        const cs = window.__chatState;
        const out = new Map();   // one save per session, oldest content first
        const add = (sid, payload) => { if (payload) out.set(sid, Object.assign(out.get(sid) || {}, payload)); };
        for (const sid of OUTBOX.keys()) add(sid, unsent(sid));   // saves still on their way or waiting to be tried again
        for (const sid of (cs && cs.unsavedHidden ? cs.unsavedHidden() : [])) {
            if (sid !== S.activeId) add(sid, hiddenSavePayload(sid));
        }
        if (S.activeId && !S.sessionBusy && S.dirty) add(S.activeId, buildSavePayload());
        for (const [sid, payload] of out) {
            if (!sendOnUnload(sid, payload)) continue;
            if (sid === S.activeId) S.dirty = false;
            else if (cs && cs.markSaved) cs.markSaved(sid);
        }
    }

    function sendOnUnload(sid, payload) {
        try {
            const body = JSON.stringify(payload);
            const url = `/api/sessions/${encodeURIComponent(sid)}/save`;
            let sent = false;
            if (body.length < 60000 && navigator.sendBeacon) {
                sent = navigator.sendBeacon(url, new Blob([body], { type: "application/json" }));
            }
            if (!sent) {
                const x = new XMLHttpRequest();
                x.open("POST", url, false);
                x.setRequestHeader("Content-Type", "application/json");
                x.send(body);
            }
            return true;
        } catch (e) { return false; /* the window is closing anyway */ }
    }

    // ---- restoring --------------------------------------------------------------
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
            const text = m.text || "";
            // a saved reply may hold ```card blocks: draw those as cards, keep the rest as plain text
            const parts = m.role !== "user" && typeof window.buildAgentCardEl === "function" ? text.split(/```card[^\n]*\n([\s\S]*?)```/) : [text];
            parts.forEach((part, i) => {
                if (i % 2) { box.appendChild(window.buildAgentCardEl(part)); return; }
                if (parts.length > 1 && !part.trim()) return;
                const div = document.createElement("div");
                div.className = m.role === "user" ? "msg msg-user" : "msg msg-ai";
                div.textContent = parts.length > 1 ? part.trim() : part;
                box.appendChild(div);
            });
        }
        box.scrollTop = box.scrollHeight;
    }

    // A new launch or another session must never inherit the last pod's numbers (harness 2026-12-22: a refused launch showed the old pod's cost).
    function resetPodGlobals(why) {
        G.boot = null; G.stepMsg = {}; G.skew = null; G.setupOpen = false; G.lastCost = 0; G.liveDl = { active: [], done: [], failed: [] };
        S.podStatus = null; S.liveDownloads = { active: [], done: [], failed: [] };
        try { window.__lastPodStatus = null; } catch (e) { /* ignore */ }
        clog(`Pod card data cleared (${why}): the next pod card only shows numbers from the pod of its own launch.`);
    }

    // ---- each session keeps its own pod card data; the open one's lives in G / S ------------------------
    const POD_G = ["setup", "boot", "bootAt", "liveDl", "stall", "race", "raceOpen", "lastCost", "lastDone", "podDoneAt", "queueDrained", "filesOpen", "stepMsg", "setupOpen", "skew", "slowBoot", "lastRunErr"];
    const POD_S = ["podStatus", "gpu", "gpuNote", "gpuAt", "liveDownloads", "lastLaunchSid", "lastPodState", "lastPodError"];
    const pick = (obj, keys) => { const out = {}; for (const k of keys) out[k] = obj[k]; return out; };
    const freshPodG = () => ({
        setup: { 1: null, 2: null, 3: null, 4: null }, boot: null, bootAt: 0, liveDl: { active: [], done: [], failed: [] }, stall: null,
        race: null, raceOpen: false, lastCost: 0, lastDone: null, podDoneAt: 0, queueDrained: false, filesOpen: false,
        stepMsg: {}, setupOpen: false, skew: null, slowBoot: false, lastRunErr: "",
    });
    const freshPodS = () => ({ podStatus: null, gpu: null, gpuNote: "", gpuAt: 0, liveDownloads: { active: [], done: [], failed: [] }, lastLaunchSid: "", lastPodState: "", lastPodError: "" });
    const POD_STASH = new Map();   // session id -> { G, S, relaunchAt } of a session that is not open
    const DEFERRED = new Map();    // session id -> events that can only be applied once its outputs are loaded
    let shownSid = "";             // whose pod data G / S currently hold
    function podStash(sid) {
        let kept = POD_STASH.get(sid);
        if (!kept) { kept = { G: freshPodG(), S: freshPodS(), relaunchAt: 0 }; POD_STASH.set(sid, kept); }
        return kept;
    }
    // Runs fn with another session's pod data in G, so its events are kept without touching the open card.
    function withPodData(sid, fn) {
        const open = pick(G, POD_G), kept = podStash(sid);
        Object.assign(G, kept.G);
        try { fn(); } finally { kept.G = pick(G, POD_G); Object.assign(G, open); }
    }
    // Called whenever S.activeId may have changed.
    function sessionChanged() {
        const sid = S.activeId || "";
        if (sid === shownSid) return;
        if (shownSid) Object.assign(podStash(shownSid), { G: pick(G, POD_G), S: pick(S, POD_S) });
        const kept = POD_STASH.get(sid) || (shownSid ? { G: freshPodG(), S: freshPodS() } : null);
        if (kept) {
            Object.assign(G, kept.G);
            Object.assign(S, kept.S);
            // with the app's per-session store, its value (window.__lastPodStatus) is used until the next refresh here
            if (window.crdPodBySession) S.podStatus = null;
            S.gpuAt = 0;
            window.__lastPodStatus = null;   // app.js puts the open session's status back on the event below
        }
        shownSid = sid;
        clog(`Pod card now shows session ${sid || "(none)"}.`);
        window.dispatchEvent(new CustomEvent("crd-session-changed", { detail: { sid } }));
        // a pod the app has only seen in its list of live pods: show it until its own poll answers
        if (!window.__lastPodStatus && LIVE_PODS.has(sid)) window.__lastPodStatus = LIVE_PODS.get(sid);
        renderPodCard();
    }
    // After a session's saved outputs are loaded: what happened to it while it was in the background.
    function replayBackground() {
        const sid = S.activeId;
        const kept = POD_STASH.get(sid);
        const relaunch = (kept && kept.relaunchAt) || 0;
        if (relaunch) applySeenPods(sid, relaunch);   // the older card is brought up to date before it is closed
        if (kept && kept.relaunchAt) {
            const at = kept.relaunchAt;
            kept.relaunchAt = 0;
            const prev = openPod();
            if (prev && prev.ts < at) {
                const boot = G.boot;
                G.boot = null;   // those download figures are the new launch's
                closePodRecord(prev, "a new launch started");
                G.boot = boot;
            }
            openPodRecord("pod launch started while another session was open");
            const op = openPod();
            if (op && op.ts >= at) {
                op.ts = at; op.t_launch = at;
                const seen = kept.lastPod;   // what the live list showed of it: a pod that ran is never a refused launch
                if (seen) Object.assign(op, { pod_id: seen.pod_id, seen_live: true, gpu: seen.gpu_label || null, cloud: seen.cloud_type || null,
                    provider: seen.provider || "", provider_label: seen.provider_label || "", rate: Number(seen.cost_per_hr) || null,
                    cost: Number(seen.estimated_cost) || null, run_s: Number(seen.runtime_seconds) || 0 });
            }
            kept.lastPod = null;
        }
        applySeenPods(sid, 0);
        const waiting = DEFERRED.get(sid);
        if (waiting) {
            DEFERRED.delete(sid);
            for (const ev of waiting) onProgressEvent({ type: ev.type, data: ev.data, replay: true });
        }
    }

    function applySessionLocal(ses) {
        ses = ses || {};
        try { sessionChanged(); } catch (e) { clog("Could not swap the pod card data: " + (e && e.message || e), "warn"); }
        S.sessErr = String(ses.last_error || "");
        const cs = window.__chatState;
        const sesHas = !!(ses.chat_html || (ses.history && ses.history.length));
        // a chat already live in this page (maybe still replying) is shown as it is, not the stored copy
        const live = !!(cs && cs.show(ses.id));
        if (!live) {
            if (cs && sesHas) {
                cs.set({ history: ses.history, transcript: ses.transcript, html: ses.chat_html, inline: ses.inline_images, meta: ses.chat_meta });
            } else {
                if (cs) cs.set({});
                if (Array.isArray(ses.messages) && ses.messages.length) restoreSessionMessages(ses.messages);
            }
            try { sealRestoredChat(); } catch (e) { /* chat skin not ready yet */ }
        }
        const savedCid = ses.chat_meta && ses.chat_meta.ai_config_id;
        if (savedCid && typeof window.__activateAiConfigId === "function") {
            window.__activateAiConfigId(savedCid);
        }
        S.deleted = new Set(Array.isArray(ses.outputs_deleted) ? ses.outputs_deleted : []);
        const rawOut = Array.isArray(ses.outputs) ? ses.outputs.slice() : [];
        S.pods = rawOut.filter((r) => r && r.kind === "pod");
        // Clean up older saved sessions: one record per image name, none deleted, thumbnails and count recomputed.
        const before = rawOut.length - S.pods.length;
        S.outputs = dedupeOutputs(rawOut.filter((r) => !(r && r.kind === "pod")));
        S.nbCards = Array.isArray(ses.nb_cards) ? ses.nb_cards.map((c) => Object.assign({}, c)) : [];
        S.jobPod = {};
        for (const r of S.outputs) { if (r.job_id && r.pod_k) S.jobPod[r.job_id] = r.pod_k; }
        if (S.outputs.length !== before) clog(`Cleaned the saved outputs of "${ses.title}": ${before} records -> ${S.outputs.length} (duplicates and deleted images removed).`);
        for (const r of S.outputs) { if (r.k) S.owner[r.k] = ses.id || S.activeId; if (r.name && r.exp_id) S.expIds[r.name] = r.exp_id; }
        for (const r of S.pods) S.owner[r.k] = ses.id || S.activeId;
        if (S.outputs.length !== before) { const cur = S.sessions.find((x) => x.id === ses.id); if (cur) setRailMedia(cur, sessionThumbs(), doneImages().length, doneImages().filter((r) => isVideoName(r.name)).length); scheduleSave("duplicate image records cleaned"); }
        const ex = ses.experiment_state || {};
        S.expRatings = Object.assign({}, ex.ratings || {});
        S.expNotes = Object.assign({}, ex.notes || {});
        S.expNoteTs = Object.assign({}, ex.notes_ts || {});
        S.expPinned = Array.isArray(ex.pinned) ? ex.pinned.slice(0, 2) : [];
        S.expGeneralNote = ex.general || "";
        S.expGeneralSent = Object.assign({}, ex.general_sent || {});
        if (ex.exp_ids) Object.assign(S.expIds, ex.exp_ids);
        S.expSent = Object.assign({}, ex.sent || {});
        S.expRatingsMigrated = !!ex.ratings_migrated;
        // Scores saved during the reverted 2026-12-29 redesign are already out of 10 (it saved "sent_rounds").
        S.expRatingsScale = Number(ex.ratings_scale) || (("sent_rounds" in ex) || Object.values(S.expRatings).some((v) => Number(v) > 5) ? 10 : 5);
        migrateExpState();
        const gEl = $("ah-exp-general-note");
        if (gEl) gEl.value = S.expGeneralNote;
        S.expOverride = null;
        S.expandedCards = {};
        const tl = $("ah-outputs-timeline");
        if (tl) tl.dataset.structSig = "";
        loadTrackedNotes().then(refreshExpCards);
        // Chat and outputs cross-fade on a switch (inner, non-glass elements only).
        for (const el of [$("assistant-messages"), tl]) {
            if (!el) continue;
            el.classList.remove("ah-xfade"); void el.offsetWidth; el.classList.add("ah-xfade");
            clearTimeout(el._xfT); el._xfT = setTimeout(() => el.classList.remove("ah-xfade"), 320);
        }
        // What was just read from disk does not need saving back (unless reading it tidied something up).
        const fromDisk = !live && sesHas && !OUTBOX.has(ses.id) && S.outputs.length === before;
        if (fromDisk) setTimeout(() => {
            const cid = typeof window.__getActiveAiConfigId === "function" ? window.__getActiveAiConfigId() : "";
            if (S.activeId !== ses.id || S.dirty || (cid || "") !== (savedCid || "")) return;
            if (cid) savedAiCfg.set(ses.id, cid);
            runChatSkin();   // its labels are part of the saved markup: add them now, not after this is noted
            SIGS.set(ses.id, saveSig(ses.id, buildSavePayload()));
        }, 0);
        // once the session is fully in place: what happened to it while it was in the background
        setTimeout(() => { try { replayBackground(); } catch (e) { clog("Could not apply background events: " + (e && e.message || e), "warn"); } }, 0);
    }

    function waitForChatState(timeoutMs = 10000) {
        if (window.__chatState) return Promise.resolve(true);
        return new Promise((resolve) => {
            const deadline = Date.now() + timeoutMs;
            const onReady = () => {
                window.removeEventListener("ah-chat-state-ready", onReady);
                clearInterval(iv);
                resolve(true);
            };
            window.addEventListener("ah-chat-state-ready", onReady);
            const iv = setInterval(() => {
                if (window.__chatState || Date.now() >= deadline) {
                    window.removeEventListener("ah-chat-state-ready", onReady);
                    clearInterval(iv);
                    resolve(!!window.__chatState);
                }
            }, 50);
        });
    }

    async function restoreActiveSession() {
        if (!S.activeId) { S.restored = true; return; }
        await waitForChatState();
        try {
            const got = await apiJson(`/api/sessions/${encodeURIComponent(S.activeId)}`);
            applySessionLocal(got.session || {});
            clog(`Restored session "${(got.session || {}).title}": ${((got.session || {}).history || []).length} AI-memory entries, ${S.outputs.length} output records.`);
        } catch (e) {
            clog("Could not restore the active session: " + (e && e.message || e), "warn");
        }
        S.restored = true;
        renderOutputsPanel();
    }

    function agentReplying() {
        return !!(window.__chatState && window.__chatState.busy && window.__chatState.busy());
    }

    async function createNewSession(isExperiment = false, like = "") {
        if (S.sessionBusy) return;
        S.sessionBusy = true;
        try {
            // Right after start-up the chat may not be ready: a session made then would get its cards in an unseen chat.
            if (!window.__chatState && !(await waitForChatState(60000))) {
                clog("New session not created: the chat was still not ready after 60 seconds.", "warn");
                AH.toast("The chat is still loading - try New again in a moment.", "error");
                return;
            }
            await settleSwitch();
            const leaving = S.activeId;
            // The server may hand a session it still takes for unused back as the new one: what is in it must reach it first.
            const looksUnused = (id) => (S.sessions.find((x) => x.id === id) || {}).empty !== false;
            for (const id of new Set([leaving, ...OUTBOX.keys()])) {
                if (!id || !looksUnused(id)) continue;
                if ((await (id === leaving ? saveSessionNow("before new session") : flushSave(id))) === false) throw new Error("the open session could not be saved first");
            }
            if (like) await saveBeforeCopy(like);
            const res = await apiJson("/api/sessions", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(Object.assign({ title: isExperiment ? "New experiment" : "New session", is_experiment: !!isExperiment }, like ? { like } : {})),
            });
            if (res && res.session) {
                // The server hands back the unused session already open: leave the screen (and half-typed text) as it is.
                const stayed = !!res.reused && res.session.id === S.activeId && S.restored;
                if (res.reused && !stayed) { S.revealed.delete(res.session.id); SIGS.delete(res.session.id); }
                dropOlderLists();
                // the session being left is copied now and saved in the background
                if (!stayed && res.session.id !== S.activeId) saveSessionNow("before new session");
                addRow(res.session);
                S.activeId = res.session.id;
                S.restored = true;
                // A new session starts completely empty: chat, AI memory and outputs.
                if (!stayed) {
                    if (window.__chatState && window.__chatState.dropForm) window.__chatState.dropForm(res.session.id);
                    applySessionLocal({ id: res.session.id, outputs: [], experiment_state: {}, chat_meta: res.session.chat_meta });
                } else if (like && res.session.chat_meta && res.session.chat_meta.ai_config_id && typeof window.__activateAiConfigId === "function") {
                    window.__activateAiConfigId(res.session.chat_meta.ai_config_id);
                }
                if (window.__chatState && typeof window.__chatState.syncSendButton === "function") window.__chatState.syncSendButton();
                renderSessionsRail();
                const inp = $("assistant-input");
                if (inp) inp.focus();
                renderOutputsPanel();
                loadSessions();   // quietly, behind the new chat
                clog(stayed ? `Kept the unused session ${res.session.id} open instead of making another.` : `Started new ${isExperiment ? "experiment " : ""}session "${res.session.title}" (${res.session.id}) — empty chat, empty AI memory, empty outputs.`);
                if (isExperiment) {
                    // the same experiment flow the old menu item opened: the focus box above the composer
                    const box = $("assistant-experiment-box");
                    if (box && (box.style.display === "none" || !box.style.display)) {
                        const b = $("assistant-experiment");
                        if (b) b.click();
                    }
                }
            }
        } catch (err) {
            AH.toast("Could not create session: " + (err && err.message || err), "error");
        } finally {
            S.sessionBusy = false;
        }
    }

    // Switching: one "open this session" request at a time, and the last click wins.
    let wantId = "", switching = null;
    function switchSession(id) {
        if (!id || S.sessionBusy || (id === S.activeId && !switching)) return Promise.resolve();
        wantId = id;
        if (!switching) switching = runSwitches();
        return switching;
    }
    // Before creating, deleting or clearing: a switch still on its way is cancelled and the server put back.
    async function settleSwitch() {
        wantId = "";
        if (switching) await switching;
    }
    async function runSwitches() {
        let server = S.activeId;   // the session the server has as open
        for (;;) {
            const id = wantId || S.activeId;   // nothing wanted: the server goes back to the session on screen
            if (!id || (id === server && id === S.activeId)) break;
            const held = unsent(id);   // not yet on disk when the request was made
            try {
                const res = await apiJson(`/api/sessions/${encodeURIComponent(id)}/activate`, { method: "POST" });
                server = id;
                if (id !== wantId) continue;   // a later click or another session action wins
                wantId = "";
                if (id !== S.activeId) showSession(id, res.session || {}, held);
            } catch (err) {
                clog(`Could not open session ${id}: ` + (err && err.message || err), "warn");
                if (id === wantId) { wantId = ""; AH.toast("Could not switch session: " + (err && err.message || err), "error"); }
                else if (!wantId) break;
            }
        }
        wantId = "";
        switching = null;
    }

    function showSession(id, saved, held) {
        try {
            // the chat being left is copied now, before anything on screen changes, and saved in the background
            if (S.activeId) saveSessionNow("before switching");
            S.activeId = id;
            S.dirty = false;
            dropOlderLists();
            const ses = Object.assign({}, saved, held, unsent(id));   // a save still on its way is newer than the server's copy
            applySessionLocal(ses);
            if (window.__chatState && typeof window.__chatState.syncSendButton === "function") window.__chatState.syncSendButton();
            renderSessionsRail();
            renderOutputsPanel();
            // app.js polls on "crd-session-changed"; without that store, fetch the pod numbers here
            if (!window.crdPodBySession && typeof pollStatus === "function") {
                try { pollStatus(); } catch (e) { /* ignore */ }
            }
            clog(`Switched to session "${ses.title || id}" — ${(ses.history || []).length} AI-memory entries and ${S.outputs.length} outputs restored (${(ses.outputs || []).length} records saved, ${S.outputs.filter((r) => r.carried).length} carried-in).`);
            loadSessions();   // quietly, behind the new chat
            scheduleUiStateLog();
        } catch (err) {
            AH.toast("Could not switch session: " + (err && err.message || err), "error");
            clog(`Switch to session ${id} failed: ${err && err.message || err}`, "warn");
        }
    }

    // Says what is running in the session (if anything) and asks. True = delete it.
    async function askDeleteBusy(id, busy, replying) {
        if (typeof askUser !== "function") return false;
        const pod = busy.pod, n = Number(busy.jobs) || 0;
        const ses = S.sessions.find((x) => x.id === id);
        const lines = [];
        if (pod) {
            const rate = Number(pod.cost_per_hr) || 0;
            lines.push(`A pod is running for this session${pod.gpu ? ` on ${pod.gpu}` : ""}${rate > 0 ? `, costing $${rate.toFixed(2)} an hour` : ""}.`);
        }
        if (n) lines.push(n === 1 ? "1 job is not finished." : `${n} jobs are not finished.`);
        if (replying) lines.push("A reply is still being written.");
        const will = [];
        if (replying) will.push("stops the reply");
        if (n) will.push(n === 1 ? "cancels the job" : "cancels the jobs");
        if (pod) will.push("parks the pod (or stops it if parking is off)");
        const last = will.pop();
        lines.push(last ? `Deleting the session ${will.length ? `${will.join(", ")} and ` : ""}${last}.`
            : "This removes the session and its chat. Pictures and videos stay on disk.");
        const before = new Set(document.querySelectorAll(".ah-ask"));
        const answer = askUser({ title: `Delete "${(ses && sessionRowName(ses)) || "this session"}"?`, text: lines.join("\n\n"), confirmLabel: "Delete session", danger: true });
        for (const box of document.querySelectorAll(".ah-ask")) {
            const keep = !before.has(box) && box.querySelector(".ah-ask-cancel");
            if (keep) keep.textContent = "Keep it";
        }
        return answer;
    }

    async function deleteSession(id) {
        if (S.sessionBusy || S.deleting) return;   // one delete (and one question) at a time
        S.deleting = true;
        S.sessionBusy = true;
        let locked = true;   // whether sessionBusy is ours to release
        try {
            const url = `/api/sessions/${encodeURIComponent(id)}`;
            await settleSwitch();
            await flushSave(id);   // so "nothing ever happened in it" is judged on what is saved
            const ses = S.sessions.find((x) => x.id === id);
            const act = sessionActivity(id), replying = isBusyChat(id);
            const ask = async (busy) => {
                S.sessionBusy = locked = false;   // the other sessions stay usable while the question is open
                if (!(await askDeleteBusy(id, busy, replying))) { clog(`Kept session ${id}.`); return false; }
                if (S.sessionBusy) { AH.toast("Another session change is still running - try Delete again.", "error"); return false; }
                S.sessionBusy = locked = true;
                return true;
            };
            // only a session nothing ever happened in goes without a question
            const empty = !!ses && ses.empty === true && !OUTBOX.has(id) && !replying && !act.jobs && !act.pod && !(id === S.activeId && activeHasContent());
            let shown = null, res;
            if (!empty) {
                const by = window.crdPodBySession;
                const st = act.pod ? ((by && by[id]) || LIVE_PODS.get(id)) : null;
                shown = { pod: st ? { gpu: st.gpu_label, cost_per_hr: st.cost_per_hr } : null, jobs: act.jobs };
                if (!(await ask(shown))) return;
            }
            await settleSwitch();   // a switch may have been started while the question was open
            try {
                res = await apiJson(url, { method: "DELETE" });
            } catch (err) {
                if (!(err.status === 409 && err.detail && err.detail.code === "session_busy")) throw err;
                // ask again only when the server knows of something the question did not mention
                const said = shown && (!err.detail.pod || shown.pod) && (Number(err.detail.jobs) || 0) <= shown.jobs;
                if (!said && !(await ask(err.detail))) return;
                res = await apiJson(`${url}?confirm=1`, { method: "DELETE" });
            }
            const wasActive = id === S.activeId;   // the open session may have changed while the question was open
            dropSaves(id);
            dropOlderLists();
            const rowEl = document.querySelector(`#ah-ses-list .ah-ses-row[data-ses-id="${CSS.escape(id)}"]`);
            if (rowEl) { rowEl.classList.add("leaving"); await new Promise((r) => setTimeout(r, 170)); }
            if (wasActive && res.active_id) {
                const got = await apiJson(`/api/sessions/${encodeURIComponent(res.active_id)}/activate`, { method: "POST" });
                clearTimeout(S.saveTimer);
                S.activeId = res.active_id;
                S.dirty = false;
                applySessionLocal(Object.assign({}, got.session, unsent(res.active_id)));
            }
            if (window.__chatState && typeof window.__chatState.drop === "function") window.__chatState.drop(id);
            await loadSessions();
            renderOutputsPanel();
            clog(`Deleted session ${id}.`);
        } catch (err) {
            AH.toast("Could not delete session: " + (err && err.message || err), "error");
            clog(`Delete of session ${id} failed: ${err && err.message || err}`, "warn");
        } finally {
            if (locked) S.sessionBusy = false;
            S.deleting = false;
        }
    }

    // ---- organising sessions (rename, suggest a name, pin, archive) -----------
    function patchSession(id, body) {
        return apiJson(`/api/sessions/${encodeURIComponent(id)}`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
        });
    }

    // Changes the row at once; a refused change is put back and explained.
    async function changeSession(id, body, failText) {
        const s = S.sessions.find((x) => x.id === id);
        if (!s) return false;
        const was = {};
        for (const k of Object.keys(body)) was[k] = s[k];
        const flags = { pinned: s.pinned, archived: s.archived };
        Object.assign(s, body);
        if (body.pinned) s.archived = false;
        if (body.archived) s.pinned = false;
        renderSessionsRail();
        try {
            await patchSession(id, body);
        } catch (err) {
            Object.assign(S.sessions.find((x) => x.id === id) || {}, was, flags);
            renderSessionsRail();
            AH.toast(`${failText}: ${err && err.message || err}`, "error");
            clog(`${failText} (${id}): ${err && err.message || err}`, "warn");
            return false;
        }
        await loadSessions();
        return true;
    }

    function startRowRename(id) {
        const s = S.sessions.find((x) => x.id === id);
        const list = $("ah-ses-list");
        if (!s || !list) return;
        if (S.renaming) finishRowRename(true);
        S.renaming = { id, start: sessionRowName(s) || "" };
        renderSessionsRail();
        const inp = list.querySelector(".ah-ses-rename-input");
        if (inp) { inp.focus(); inp.select(); } else S.renaming = null;
    }

    function finishRowRename(save, refocus) {
        const edit = S.renaming;
        if (!edit) return;
        const inp = document.querySelector("#ah-ses-list .ah-ses-rename-input");
        const val = ((inp && inp.value) || "").trim();
        S.renaming = null;
        renderSessionsRail();
        if (refocus) document.querySelector(`#ah-ses-list [data-ses-more="${CSS.escape(edit.id)}"]`)?.focus();
        if (!save || !val || val === edit.start) return;
        changeSession(edit.id, { title: val, named_by_ai: false }, "Could not rename the session")
            .then((ok) => { if (ok) revealSession(edit.id, "renamed"); });
    }

    async function suggestSessionName(id) {
        const s = S.sessions.find((x) => x.id === id);
        if (!s || S.naming.has(id)) return;
        const url = `/api/sessions/${encodeURIComponent(id)}`;
        const userNamed = !s.named_by_ai && !isUnnamed(s);
        let allowed = false;
        S.naming.add(id);
        renderSessionsRail();
        try {
            let prompt = s.first_message || "";
            if (!prompt) prompt = firstUserText((((await apiJson(url)) || {}).session || {}).messages);
            if (!prompt) { AH.toast("There is nothing to name this session from yet - send a message in it first.", "error"); return; }
            // the server only replaces a default or AI-given name, so hand a typed one back to it first
            if (userNamed) { await patchSession(id, { named_by_ai: true }); allowed = true; }
            const res = await apiJson(`${url}/autoname`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ prompt: String(prompt).slice(0, 4000) }),
            });
            allowed = false;
            clog(`Suggested name for ${id}: "${res && res.title}" (${res && res.source}).`);
            AH.toast(res && res.source === "ai" ? `Renamed to "${res.title}".` : `The AI was not available, so a quick name was used: "${res && res.title}".`, "success");
        } catch (err) {
            if (allowed) { try { await patchSession(id, { named_by_ai: false }); } catch (e) { clog(`Could not restore the name setting of ${id}: ${e && e.message || e}`, "warn"); } }
            AH.toast("Could not suggest a new name: " + (err && err.message || err), "error");
            clog(`Suggest a name for ${id} failed: ${err && err.message || err}`, "warn");
        } finally {
            S.naming.delete(id);
            await loadSessions();
            renderSessionsRail();
        }
    }

    // The session to open when the open one leaves the list.
    function otherSession(id) {
        return S.sessions.filter((x) => x.id !== id && !x.archived && !isHiddenSession(x)).sort(newestFirst)[0] || null;
    }

    async function archiveSession(id) {
        const leaving = id === S.activeId;
        if (leaving && S.sessionBusy) { AH.toast("Another session change is still running - try Archive again.", "error"); return; }
        if (!(await changeSession(id, { archived: true }, "Could not archive the session")) || !leaving || id !== S.activeId) return;
        const next = otherSession(id);
        if (next) await switchSession(next.id);
        else await createNewSession(false);
    }

    // ---- copying, details and clearing ---------------------------------------
    // What is only in this page is saved first, so the server works from the whole session.
    async function saveBeforeCopy(id) {
        const cs = window.__chatState;
        let ok = true;
        if (id === S.activeId) ok = await saveSessionNow("before copying it");
        else if (cs && cs.getHidden && ((cs.unsavedHidden && cs.unsavedHidden().includes(id)) || isBusyChat(id))) ok = await saveHiddenSession(id, "before copying it");
        if (ok !== false && id !== S.activeId) ok = await flushSave(id);
        if (ok === false) throw new Error("the session could not be saved first");
    }

    async function duplicateSession(id) {
        try {
            await saveBeforeCopy(id);
            const res = await apiJson(`/api/sessions/${encodeURIComponent(id)}/duplicate`, { method: "POST" });
            await loadSessions();
            AH.toast(`"${(res.session || {}).title || "The copy"}" was added to the list.`, "success");
        } catch (err) {
            AH.toast("Could not duplicate the session: " + (err && err.message || err), "error");
            clog(`Duplicate of ${id} failed: ${err && err.message || err}`, "warn");
        }
    }

    function showSessionPictures(s) {
        if (typeof window.crdGalleryShowSession !== "function") { AH.toast("The Gallery is not ready yet - try again in a moment.", "error"); return; }
        window.crdGalleryShowSession({ id: s.id, title: sessionRowName(s), keys: s.owned_keys || [], thumbs: (s.thumbs || []).concat(s.added_thumbs || []) });
    }

    const CHAT_SEL = ":scope > .msg-user, :scope > .msg-ai:not(.assistant-status), :scope > .pw-card";
    function chatHasContent(s) {
        if (s.id === S.activeId) { const box = $("assistant-messages"); return !!(box && box.querySelector(CHAT_SEL)); }
        return s.messages_count > 0 || isBusyChat(s.id);
    }

    // The words of one message, without its buttons and with its line breaks.
    function plainText(el) {
        const skip = "button, input, textarea, select, script, style, template, .msg-user-tools, .attach-tray, .ah-msg-lock-pills";
        const walk = (n) => {
            if (n.nodeType === 3) return n.nodeValue;
            if (n.nodeType !== 1 || n.matches(skip)) return "";
            if (n.tagName === "BR") return "\n";
            const inner = Array.from(n.childNodes).map(walk).join("");
            return /^(P|DIV|LI|UL|OL|H[1-6]|PRE|TR|TABLE|BLOCKQUOTE)$/.test(n.tagName) ? `\n${inner}\n` : inner;
        };
        return Array.from(el.childNodes).map(walk).join("");
    }
    // The app's own blocks are never part of the conversation the user reads.
    const withoutHidden = (text) => String(text || "")
        .replace(/```(?:context-fetch|app-plan|app-actions|web-tool|concepts|design|card|plan-notes|handoff-plan-writer|handoff-nano-banana)\b[\s\S]*?(?:```|$)/g, "")
        .replace(/\[\[DECLINED\]\]/g, "")
        .replace(/[ \t]+\n/g, "\n").replace(/\n{3,}/g, "\n\n").trim();

    // [{who, text}] of one session: the live chat when this page has it, else the saved one.
    async function chatLines(id) {
        const cs = window.__chatState;
        const live = id === S.activeId ? { box: $("assistant-messages") } : (cs && cs.getHidden ? cs.getHidden(id) : null);
        let box = live && live.box, messages = [];
        if (!box) {
            const ses = ((await apiJson(`/api/sessions/${encodeURIComponent(id)}`)) || {}).session || {};
            messages = ses.messages || [];
            // an inert page: nothing in the saved markup loads or runs
            if (ses.chat_html) box = new DOMParser().parseFromString(ses.chat_html, "text/html").body;
        }
        const out = [];
        const add = (who, text) => { const t = withoutHidden(text); if (t && !t.startsWith("[FEEDBACK EPISODE")) out.push({ who, text: t }); };
        if (!box) for (const m of messages) add(m.role === "user" ? "You" : "Assistant", m.text);
        for (const node of Array.from(box ? box.children : [])) {
            const el = node._card || node;   // a card open in the large window leaves a placeholder
            const c = el.classList;
            if (c.contains("msg-user")) add("You", plainText(el.querySelector(":scope > .msg-user-text") || el));
            else if (c.contains("pw-card")) el.querySelectorAll(".msg-ai").forEach((m) => add("Plan writer", plainText(m)));
            else if (c.contains("msg-ai") && !c.contains("assistant-status") && !c.contains("assistant-thinking")) add("Assistant", plainText(el));
        }
        return out;
    }

    async function copyChatText(id) {
        try {
            const lines = await chatLines(id);
            if (!lines.length) { AH.toast("This chat has no text to copy.", "error"); return; }
            const ok = await copyToClipboard(lines.map((l) => `${l.who}: ${l.text}`).join("\n\n") + "\n");
            AH.toast(ok ? "Chat text copied." : "Copy failed - the clipboard is not available.", ok ? "success" : "error");
        } catch (err) {
            AH.toast("Could not copy the chat: " + (err && err.message || err), "error");
        }
    }

    function chatFileName(title) {
        let name = String(title || "").replace(/[\\/:*?"<>|\u0000-\u001f]+/g, " ").replace(/\s+/g, " ").trim().slice(0, 80).replace(/[. ]+$/, "").replace(/^\.+/, "");
        if (/^(con|prn|aux|nul|com\d|lpt\d)(\.|$)/i.test(name)) name = "chat " + name;
        return (name || "chat") + ".md";
    }

    async function saveChatFile(id) {
        const s = S.sessions.find((x) => x.id === id);
        if (!s) return;
        const title = sessionRowName(s), name = chatFileName(title);
        try {
            const lines = await chatLines(id);
            if (!lines.length) { AH.toast("This chat has no text to save.", "error"); return; }
            const saved = await window.crdSaveTextFile(name, `# ${title}\n\n` + lines.map((l) => `**${l.who}:**\n\n${l.text}`).join("\n\n") + "\n");
            if (!saved) return;   // the Save As window was closed
            AH.toast(`Chat saved as ${saved}.`, "success");
            clog(`Saved the chat of ${id} to a file (${lines.length} messages).`);
        } catch (err) {
            AH.toast("Could not save the chat: " + (err && err.message || err), "error");
            clog(`Save chat of ${id} failed: ${err && err.message || err}`, "warn");
        }
    }

    async function showSessionDetails(id) {
        const s = S.sessions.find((x) => x.id === id);
        if (!s || typeof askUser !== "function") return;
        const num = (v) => (v == null || v === "" || !Number.isFinite(Number(v)) ? "Unknown" : String(Number(v)));
        const when = (v) => (Number(v) > 0 ? new Date(Number(v) * 1000).toLocaleString() : "Unknown");
        const pics = s.image_count == null || s.video_count == null ? null : Math.max(0, Number(s.image_count) - Number(s.video_count));
        const text = [
            `Created: ${when(s.created_at)}`,
            `Last used: ${when(s.updated_at)}`,
            `Messages: ${num(s.messages_count)}`,
            `Pictures: ${num(pics)}`,
            `Videos: ${num(s.video_count)}`,
            `Cost: ${s.cost_usd > 0 ? `$${Number(s.cost_usd).toFixed(2)}` : "Unknown"}`,
        ].join("\n");
        const closed = askUser({ title: sessionRowName(s), text, confirmLabel: "Close" });
        const box = [...document.querySelectorAll(".ah-ask:not(.ah-fade-out)")].pop();
        if (box) {
            box.querySelector(".ah-ask-cancel").hidden = true;
            box.querySelector(".ah-ask-cancel").style.display = "none";
            box.querySelector(".ah-ask-ok").focus();
        }
        await closed;
    }

    async function clearSessionChat(id) {
        const s = S.sessions.find((x) => x.id === id);
        if (!s || S.clearing || typeof askUser !== "function") return;
        const text = [`The messages and the AI's memory of this chat are removed. Pictures and videos are kept.`];
        if (isBusyChat(id)) text.push("The reply being written is stopped first.");
        if (!(await askUser({ title: `Clear the chat of "${sessionRowName(s)}"?`, text: text.join("\n\n"), confirmLabel: "Clear chat", danger: true }))) return;
        if (S.sessionBusy || !S.restored) { AH.toast("Another session change is still running - try Clear chat again.", "error"); return; }
        S.sessionBusy = true;
        S.clearing = id;   // nothing writes this chat back while it is being cleared
        let cleared = false;
        try {
            await settleSwitch();
            const cs = window.__chatState;
            if (cs && isBusyChat(id)) {
                if (!cs.stopReply) throw new Error("its reply could not be stopped");
                cs.stopReply(id);
                await new Promise((r) => setTimeout(r, 300));   // let the stopped reply finish up
            }
            if (id === S.activeId) { clearTimeout(S.saveTimer); S.saveTimer = 0; }
            clearTimeout(hiddenSaveTimers.get(id)); hiddenSaveTimers.delete(id);
            if (!(await flushSave(id))) throw new Error("its last changes could not be saved yet");
            await apiJson(`/api/sessions/${encodeURIComponent(id)}/clear-chat`, { method: "POST" });
            cleared = true;
            dropSaves(id);
            S.revealed.add(id);   // it stays listed although its chat is now empty
            if (id === S.activeId) {
                $("assistant-clear").click();   // the panel's own Clear: screen, memory and the AI's background notes
            } else {
                if (cs && cs.drop) cs.drop(id);
                await apiJson("/api/assistant/clear-context", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ session_id: id }),
                });
                AH.toast("Chat cleared. Pictures and videos are kept.", "success");
            }
            clog(`Cleared the chat of ${id}${id === S.activeId ? " (open)" : " (background)"}.`);
        } catch (err) {
            AH.toast(`${cleared ? "The chat was cleared, but the AI's background notes were not reset" : "Could not clear the chat"}: ${err && err.message || err}`, "error");
            clog(`Clear chat of ${id} failed: ${err && err.message || err}`, "warn");
        } finally {
            S.clearing = "";
            S.sessionBusy = false;
            await loadSessions();
            if (id === S.activeId) scheduleSave("chat cleared");
            else if (!cleared) saveHiddenSession(id, "the chat was not cleared");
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
                clog(`Auto-named session -> "${res.title}" (${res.source === "ai" ? "named by the AI" : "quick title, the AI was not available"}).`);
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

    function setSessionSearch(open) {
        S.searchOpen = !!open;
        const head = document.querySelector("#ah-sessions-panel .ah-ses-head");
        const inp = $("ah-ses-search-input");
        if (head) head.classList.toggle("searching", S.searchOpen);
        if (S.searchOpen) {
            if (inp) setTimeout(() => inp.focus(), 60);
        } else {
            if (inp) { inp.value = ""; inp.blur(); }
            if (S.searchQuery) { S.searchQuery = ""; renderSessionsRail(); }
        }
        clog(`Session search ${S.searchOpen ? "opened" : "closed"}.`);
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

    // ------------------------------------------------------------------ Live generation feed
    const SETUP_DEFAULTS = {
        1: "Creating launch template...",
        2: "Waiting to download models",
        3: "Waiting to install custom nodes...",
        4: "Waiting to launch ComfyUI...",
    };

    function setLight(n, state, label) {
        G.setup[n] = { state, label: label || (G.setup[n] && G.setup[n].label) || SETUP_DEFAULTS[n] };
    }

    function resetFeedForLaunch() {
        G.setup = { 1: null, 2: null, 3: null, 4: null };
        G.boot = null;
        G.liveDl = { active: [], done: [], failed: [] };
        G.stall = null;
        G.queueDrained = false;
        G.podDoneAt = 0;
        G.slowBoot = false;
        G.stepMsg = {};
        G.setupOpen = false;
        setLight(1, "active", SETUP_DEFAULTS[1]);
        for (const n of [2, 3, 4]) setLight(n, "off", SETUP_DEFAULTS[n]);
    }

    // ---- the setup timeline: race -> pod -> tools -> ComfyUI source -> models -> packages -> custom nodes -> launch -> ready ----
    const SETUP_ORDER = ["race", "pod", "tools", "source", "models", "pip", "nodes", "launch", "ready"];
    const SETUP_LABEL = {
        race: "Finding a GPU", pod: "Pod starting (billing is active)", tools: "Download tools", source: "ComfyUI source",
        models: "Model downloads", pip: "Python packages", nodes: "Custom nodes", launch: "Launching ComfyUI", ready: "Ready",
    };
    // Step TIMES come only from the backend (step_times, unix seconds); this app never derives or guesses them.
    function noteBootSteps(d) {
        const stage = String(d.stage || "").toLowerCase();
        const detail = String(d.detail || "").trim();
        if (!detail) return;
        const key = /preparing pod/.test(stage) ? "tools" : /downloading comfyui/.test(stage) ? "source" : /downloading models/.test(stage) ? "models"
            : /installing custom nodes/.test(stage) ? "nodes" : /launching comfyui/.test(stage) ? "launch" : "";
        if (/pip|requirement|python package|dependenc/i.test(detail)) G.stepMsg.pip = detail;
        else if (key) G.stepMsg[key] = detail;
    }

    // Each step's own {start, end}; a missing value stays null. The status poll wins unless a newer boot event carries its own.
    function stepTimes(st) {
        const a = (st && st.step_times) || {}, b = (G.boot && G.boot.step_times) || {};
        const out = {};
        SETUP_ORDER.forEach((k) => {
            const x = a[k] || {}, y = b[k] || {};
            const num = (v) => (Number(v) > 0 ? Number(v) : null);
            out[k] = { start: num(x.start) || num(y.start), end: num(x.end) || num(y.end) };
        });
        return out;
    }

    // Seconds "now" on the backend's clock (server_now corrects for a browser clock that differs).
    function serverNow(st) {
        const local = Date.now() / 1000;
        const sn = Number(st && st.server_now) || 0;
        // a status seen late gives a smaller difference, so the largest one seen is the accurate one
        if (sn > 0 && (G.skew == null || sn - local > G.skew)) G.skew = sn - local;
        return local + (G.skew || 0);
    }

    function onBootProgress(d) {
        G.boot = d;
        G.bootAt = Date.now();
        noteBootSteps(d);
        const stage = String(d.stage || "");
        if (/downloading models/i.test(stage)) {
            setLight(2, "active", "Downloading models...");
        } else if (/models downloaded/i.test(stage)) {
            setLight(2, "done", "All models downloaded");
        } else if (/installing custom nodes/i.test(stage)) {
            setLight(3, "active", "Installing custom nodes...");
        } else if (/custom nodes installed/i.test(stage)) {
            setLight(3, "done", "Custom nodes installed");
        } else if (/preparing pod|downloading comfyui/i.test(stage)) {
            setLight(2, "active", /downloading comfyui/i.test(stage) ? "Downloading ComfyUI..." : "Preparing pod...");
        }
        if (/launching comfyui/i.test(stage)) {
            setLight(2, "done", "All models downloaded");
            setLight(4, "active", "Launching ComfyUI...");
        }
        if (Array.isArray(d.failed_files) && d.failed_files.length) {
            setLight(2, "failed", `All models downloaded (${d.failed_files.length} failed)`);
        }
        // Same wording and same trigger rules as the classic boot-failure banner (no threshold is changed here).
        if (d.slow_boot) G.slowBoot = true;
        if (G.slowBoot) {
            const mins = Math.round((d.threshold_s || 180) / 60);
            G.stall = { kind: "slow", text: `Boot failure counted — ComfyUI was not ready within ${mins} min. The pod is still starting; this failure is saved for the current GPU + cloud pair no matter what happens next.` };
        } else if (d.stalled || d.terminating) {
            G.stall = {
                kind: d.terminating ? "ended" : "stalled",
                text: d.terminating
                    ? "The download made no progress for 5 minutes — the pod was auto-terminated to stop billing."
                    : `${(d.current_file || "The download")} has not grown for ${Math.max(1, Math.round(d.stall_minutes || 0))} min (${d.stall_file_percent != null ? d.stall_file_percent : (d.overall_percent || 0)}%)${d.stall_other_steps ? " while the pod installs other parts. This often recovers on its own; the app stops the pod automatically if nothing changes for " : ". The app stops the pod automatically if nothing changes for "}${d.stall_terminate_min || 5} minutes${d.stall_other_steps ? "." : "; you can also terminate it now."}`,
            };
        } else {
            G.stall = null;
        }
    }

    function onLiveDownload(d) {
        const active = Array.isArray(d.active) ? d.active : [];
        const done = Array.isArray(d.done) ? d.done : [];
        const failed = Array.isArray(d.failed) ? d.failed : [];
        G.liveDl = { active, done, failed };
        if (active.length) setLight(2, "active", "Downloading models...");
        else if (active.length + done.length + failed.length) {
            setLight(2, failed.length ? "failed" : "done", failed.length ? `All models downloaded (${failed.length} failed)` : "All models downloaded");
        }
    }

    // Startup events, applied to whatever session's pod data is in G. sid = the session they belong to.
    function applyBootEvent(type, d, sid) {
        if (type === "boot_stage") {
            const st = d.stage || 0;
            if (Array.isArray(d.race_results) && d.race_results.length) {
                // a launch can race several batches: keep adding until one batch has a winner
                const before = G.race && !G.race.won && G.race.sid === sid ? G.race.rows : [];
                G.race = { sid, rows: before.concat(d.race_results), won: d.race_results.some((x) => /^SELECTED/.test(String(x && x.outcome))) };
            }
            if (st <= 1) setLight(1, d.status === "failed" ? "failed" : "active", String(d.label || "Launching pod...").replace(/\s*—\s*kept .*$/, ""));
            else if (st === 2) setLight(1, d.status === "failed" ? "failed" : "done", "Pod is running");
            else if (st === 3) { if (d.status === "failed") setLight(4, "failed", d.label || "ComfyUI did not come online"); }
            else if (st === 4) setLight(2, d.status === "failed" ? "failed" : "done", d.status === "failed" ? (d.label || "Models missing") : "All models downloaded");
        } else if (type === "boot_progress") {
            onBootProgress(d);
        } else if (type === "live_download") {
            onLiveDownload(d);
        } else if (type === "pod_ready") {
            if (d.ready) {
                [[1, "Pod is running"], [2, "All models downloaded"], [3, "Custom nodes installed"], [4, "ComfyUI is ready"]].forEach(([n, l]) => {
                    setLight(n, G.setup[n] && G.setup[n].state === "failed" ? "failed" : "done", G.setup[n] && G.setup[n].state === "failed" ? G.setup[n].label : l);
                });
                G.boot = Object.assign({}, G.boot || {}, { stage: "ComfyUI is ready", detail: "ComfyUI is ready", ready: true });
                if (S.podStatus) {
                    S.podStatus.comfy_ready = true;
                    if (String(S.podStatus.status || "").toLowerCase() !== "running") S.podStatus.status = "running";
                }
                G.stall = null;
            } else {
                setLight(4, "failed", "ComfyUI did not respond in time");
            }
        }
    }

    const FEED_EVENTS = ["workflow_accepted", "executing", "progress", "gallery_download_started", "execution_success"];
    // An event of a session that is NOT open. true = dealt with; false = safe to handle as usual (kept by job id).
    function onForeignEvent(type, d, sid) {
        if (type === "job_progress" || type === "parked_pods_updated" || type === "segment_ready" || type === "queue_updated") return false;
        if (FEED_EVENTS.includes(type)) {
            if (!d.prompt_id) return true;
            const keep = [G.lastPid, G.resubPid];
            const f = eventFeed(d);
            [G.lastPid, G.resubPid] = keep;
            return !f;
        }
        if (type === "pod_launch_started") {
            const kept = podStash(sid);
            kept.G = freshPodG();
            kept.S = Object.assign(freshPodS(), { lastLaunchSid: sid });
            kept.relaunchAt = Date.now() / 1000;
            withPodData(sid, resetFeedForLaunch);
        } else if (["boot_stage", "boot_progress", "live_download", "pod_ready"].includes(type)) {
            withPodData(sid, () => applyBootEvent(type, d, sid));
        } else if (type === "queue_drained") {
            mergeSessionJobs(sid, d.jobs);
            Object.assign(podStash(sid).G, { queueDrained: true, podDoneAt: Date.now() });
        } else if (type === "agent_run_done") {
            if (d.error && String(d.outcome || "done") !== "done") {
                podStash(sid).G.lastRunErr = String(d.error);
                if (d.run_id) { (S.runErr || (S.runErr = {}))[d.run_id] = String(d.error); }
            }
        } else if (/^nano_banana_/.test(type) || (type === "generation_done" && String(d.source || d.job_id || d.prompt_id || "").startsWith("nano_banana"))) {
            // these write into the session's own saved cards: wait until it is open
            const list = DEFERRED.get(sid) || [];
            list.push({ type, data: d });
            if (list.length > 300) list.shift();
            DEFERRED.set(sid, list);
        } else if (type === "generation_done") {
            const files = Array.isArray(d.files) ? d.files : [];
            const ids = Array.isArray(d.experiment_image_ids) ? d.experiment_image_ids : [];
            files.forEach((f, i) => { if (ids[i]) S.expIds[baseName(f)] = String(ids[i]).toUpperCase(); });
        }
        return true;
    }

    // "queue_drained" lists only its own session's jobs: replace those, keep everyone else's.
    function mergeSessionJobs(sid, jobs) {
        if (!Array.isArray(jobs)) return false;
        const next = sid ? (S.queueJobs || []).filter((j) => j.session_id !== sid).concat(jobs) : jobs;
        S.queueJobs = next;
        return true;
    }

    function onProgressEvent(ev) {
        try {
            const type = ev && ev.type;
            const d = (ev && ev.data) || {};
            let render = true;
            if (type === "run_estimate") { acceptRunEstimate(d); return; }
            const sid = String((typeof window.crdEventSession === "function" ? window.crdEventSession(ev) : d.session_id) || "");
            const foreign = !(ev && ev.replay) && !!sid && (typeof window.crdIsForeign === "function" ? window.crdIsForeign(ev) : sid !== S.activeId);
            if (!(ev && ev.replay)) tagFromEvent(type, d, sid, foreign);
            // an approval or a step changes the plan's time without always sending a new estimate: ask again
            if (/^agent_/.test(String(type || "")) && d.run_id) fetchRunEstimate(aliasRun(d.run_id));
            if (foreign && onForeignEvent(type, d, sid)) { syncSessionTags(); return; }
            if (type === "job_progress") {
                render = false;   // only texts and widths change: no card is redrawn
                const id = String(d.job_id || "");
                acceptProgress(id, d.progress);
                if (id) paintProg(id);
            } else if (type === "agent_run_done") {
                const oc = String(d.outcome || "done");
                if (d.error && oc !== "done") {
                    G.lastRunErr = String(d.error);
                    if (d.run_id) { (S.runErr || (S.runErr = {}))[d.run_id] = String(d.error); }
                }
                const op0 = openPod();
                if (op0 && !op0.pod_id && oc !== "done") closePodRecord(op0, "the run ended (" + oc + ") before any pod started");
            } else if (type === "pod_launch_started") {
                resetFeedForLaunch();
                resetPodGlobals("a new launch started");
                G.lastRunErr = "";
                // other sessions' running jobs keep their progress
                const others = new Set((S.queueJobs || []).filter((j) => jobSid(j) && jobSid(j) !== S.activeId).map((j) => j.prompt_id));
                G.feeds = Object.fromEntries(Object.entries(G.feeds).filter(([pid]) => others.has(pid)));
                G.alias = {}; G.lastPid = ""; G.resubPid = "";
                G.lastDone = null;
                G.race = null; G.raceOpen = false; G.filesOpen = false;
                S.lastLaunchSid = sid || S.activeId;
                const prevPod = openPod();
                if (prevPod) closePodRecord(prevPod, "a new launch started");
                openPodRecord("pod launch started");
            } else if (["boot_stage", "boot_progress", "live_download", "pod_ready"].includes(type)) {
                applyBootEvent(type, d, sid || S.lastLaunchSid || S.activeId);
            } else if (type === "queue_updated" || type === "queue_drained") {
                const jobs = Array.isArray(d.jobs) ? d.jobs : null;
                if (jobs) {
                    mergeSessionJobs(type === "queue_drained" ? sid : "", jobs);
                    renderSessionsRail();
                    // a job that went back to waiting starts over
                    for (const j of jobs) if ((j.status === "pending" || j.status === "preparing") && j.prompt_id) delete G.feeds[j.prompt_id];
                    for (const j of jobs) {
                        if (!JOB_LIVE.includes(String(j.status || "").toLowerCase())) continue;
                        const own = jobSid(j);
                        if (!own || own === S.activeId) G.queueDrained = false;
                        else if (POD_STASH.has(own)) POD_STASH.get(own).G.queueDrained = false;
                    }
                    syncOutputsRecords();
                }
                if (type === "queue_drained") {
                    G.queueDrained = true;
                    G.podDoneAt = Date.now();
                    clog("The queue finished — the pod card now says Done.");
                }
            } else if (type === "workflow_accepted") {
                const f = eventFeed(d);
                if (f) {
                    // accepted a second time for one job = ComfyUI was sent the graph again
                    if (f.accepted) { G.resubPid = G.alias[d.prompt_id] || d.prompt_id || ""; Object.assign(f, newJobFeed()); }
                    f.accepted = true;
                }
            } else if (type === "executing") {
                const f = d.node ? eventFeed(d) : null;
                if (f) {
                    f.node = String(d.node);
                    f.nodeClass = String(d.node_class || "");
                    if (/Decode/i.test(f.nodeClass)) f.phase = "decode";
                    else if (/Save|Preview|VideoCombine/i.test(f.nodeClass)) f.phase = "save";
                    else if (!f.phase) f.phase = "load";   // never back from rendering or later
                }
            } else if (type === "progress") {
                const j = eventFeed(d);
                if (j) {
                    const step = Number(d.step ?? d.value ?? 0);
                    const max = Number(d.max_step ?? d.max ?? 0);
                    const now = Date.now();
                    if (step !== j.step) {
                        if (j.lastStepTs && step > j.step && j.step > 0) {
                            const secs = ((now - j.lastStepTs) / 1000) / Math.max(1, step - j.step);
                            if (secs > 0 && secs < 600) { j.stepSecs.push(secs); if (j.stepSecs.length > 8) j.stepSecs.shift(); }
                        }
                        j.lastStepTs = now;
                        j.step = step;
                    }
                    j.max = max;
                    j.accepted = true;
                    // a tiled decode reports progress too; a different node means sampling again (or a missed event)
                    const inDecode = j.phase === "decode" && (!d.node || String(d.node) === j.node);
                    if (!inDecode && j.phase !== "gallery") j.phase = "render";
                }
            } else if (type === "gallery_download_started") {
                const f = eventFeed(d);
                if (f) f.phase = "gallery";
                G.resubPid = "";   // that run is over
            } else if (type === "execution_success") {
                const f = eventFeed(d);
                if (f && f.phase !== "gallery") f.phase = "save";
            } else if (type === "generation_done") {
                G.lastDone = d;
                const files = Array.isArray(d.files) ? d.files : [];
                const ids = Array.isArray(d.experiment_image_ids) ? d.experiment_image_ids : [];
                files.forEach((f, i) => { if (ids[i]) S.expIds[baseName(f)] = String(ids[i]).toUpperCase(); });
                const isNanoBanana = d.source === "nano_banana" ||
                    String(d.job_id || "").startsWith("nano_banana_") ||
                    String(d.prompt_id || "").startsWith("nano_banana_");
                if (isNanoBanana && S.activeId) {
                    const ses = currentSessionObj();
                    const claimKey = (k) => {
                        if (!k) return;
                        S.owner[k] = S.activeId;
                        if (ses) {
                            if (!Array.isArray(ses.owned_keys)) ses.owned_keys = [];
                            if (!ses.owned_keys.includes(k)) ses.owned_keys.push(k);
                        }
                    };
                    if (d.job_id) claimKey("job:" + d.job_id);
                    files.forEach((f) => {
                        const nm = baseName(f);
                        if (nm) claimKey("img:" + nm);
                    });
                }
                // the finished image belongs to the session that owns the running job
                if (isNanoBanana) {
                    nbCardHandleDone(d);
                }
                setTimeout(() => { refreshOutputsData(); loadExperimentsIfNeeded(true); scheduleSave("an image finished"); }, 400);
            } else if (type === "nano_banana_batch_planned") {
                nbCardHandleBatchPlanned(d);
            } else if (type === "nano_banana_job_started") {
                nbCardHandleStarted(d);
            } else if (type === "nano_banana_job_status") {
                nbCardHandleStatus(d);
                render = false;
            } else if (type === "generation_error") {
                G.resubPid = "";
                scheduleSave("a generation failed");
            } else if (type === "nano_banana_job_failed") {
                nbCardHandleFailed(d);
                const ses = currentSessionObj();
                if (ses) {
                    if (!Array.isArray(ses.nb_failures)) ses.nb_failures = [];
                    const hasIdx = d && d.nb_plan_index !== undefined && d.nb_plan_index !== null;
                    const idx = hasIdx ? Number(d.nb_plan_index) : null;
                    const batchId = String((d && d.nb_batch_id) || "");
                    const errText = String((d && d.error) || "Nano Banana generation failed.");
                    const promptText = String((d && d.prompt) || "");
                    const dup = ses.nb_failures.some((x) =>
                        x.nb_batch_id === batchId && x.nb_plan_index === idx && x.error === errText
                    );
                    if (!dup) {
                        ses.nb_failures.push({
                            nb_batch_id: batchId,
                            nb_plan_index: idx,
                            prompt: promptText,
                            error: errText,
                            ts: Date.now(),
                        });
                    }
                }
                scheduleSave("a Nano Banana generation failed");
                if (AH.isOn() && createVisible()) renderOutputsPanel();
            } else if (type === "parked_pods_updated") {
                applyParkedState(d);
                render = false;
            } else if (type === "segment_ready") {
                const pid = String(d.prompt_id || "");
                const nm = String(d.name || "");
                if (pid && nm) {
                    const rec = PIECES[pid] || (PIECES[pid] = { total: 0, items: [] });
                    if (Number(d.total) > 0) rec.total = Number(d.total);
                    if (!rec.items.some((x) => x.name === nm)) {
                        rec.items.push({ name: nm, index: Number(d.index) || rec.items.length + 1, date: String(d.date || "") });
                        rec.items.sort((a, b) => a.index - b.index);
                        clog(`Long video: piece ${Number(d.index) || "?"} of ${rec.total || "?"} is saved (${nm}).`);
                    }
                }
            }
            syncSessionTags();
            if (render) scheduleLiveRender();
        } catch (e) {
            clog("A progress event could not be shown: " + (e && e.message || e), "warn");
        }
    }

    let liveRenderTimer = 0;
    function scheduleLiveRender() {
        if (liveRenderTimer) return;
        liveRenderTimer = setTimeout(() => {
            liveRenderTimer = 0;
            if (AH.isOn() && createVisible()) renderOutputsPanel();
        }, 250);
    }

    function createVisible() {
        const v = $("view-chat");
        return !!(v && v.offsetParent !== null && !document.hidden);
    }

    const sidQuery = (sid) => (sid ? `?session_id=${encodeURIComponent(sid)}` : "");

    // ------------------------------------------------------------------ Real GPU numbers
    async function pollGpuIfDue(force) {
        const st = S.podStatus || window.__lastPodStatus || {};
        const running = String(st.status || "").toLowerCase() === "running";
        if (!running || !AH.isOn() || !createVisible()) {
            if (S.gpu && !running) { S.gpu = null; S.gpuNote = ""; }
            return;
        }
        const now = Date.now();
        if (!force && now - S.gpuAt < 5000) return;
        S.gpuAt = now;
        const sid = S.activeId;
        try {
            const res = await apiJson("/api/pod/gpu-live" + sidQuery(sid));
            if (sid !== S.activeId) return;   // the reply is for the session that was open before
            if (res && res.available) { S.gpu = res; S.gpuNote = ""; }
            else { S.gpu = null; S.gpuNote = (res && res.reason) || "No GPU numbers from this machine."; }
        } catch (e) {
            if (sid !== S.activeId) return;
            S.gpu = null;
            S.gpuNote = "The GPU numbers could not be read right now.";
        }
        scheduleLiveRender();
    }

    // ------------------------------------------------------------------ Pod Card (per provider)
    // `map` says which startup signal drives each step of the provider's checklist:
    //   gpu/gpu2 = choosing + renting the machine, pod = machine running, L1..L4 = the four live startup lights,
    //   ready = ComfyUI answering, job = a job running.
    const PROVIDER_META = {
        runpod_pod: {
            label: "RunPod pod",
            steps: ["Choosing a GPU", "Pod running", "Downloading models", "Installing custom nodes", "Starting ComfyUI", "ComfyUI online"],
            map: ["gpu", "L1", "L2", "L3", "L4", "ready"],
            preview: true,
        },
        runpod_serverless: {
            label: "Serverless",
            steps: ["Waking a worker", "Worker ready", "Running job"],
            map: ["gpu", "pod", "job"],
            preview: false,
        },
        vast: {
            label: "Vast.ai",
            steps: ["Searching offers", "Renting host", "Container booting", "Downloading models", "Starting ComfyUI", "ComfyUI online"],
            map: ["gpu", "gpu2", "L1", "L2", "L4", "ready"],
            preview: true,
        },
        modal: {
            label: "Modal",
            steps: ["Starting Modal session", "Container ready", "Checking models", "ComfyUI online"],
            map: ["L1", "pod", "L2", "ready"],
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

    function fmtMb(mb) {
        const n = Number(mb || 0);
        return n >= 1024 ? `${(n / 1024).toFixed(2)} GB` : `${Math.round(n)} MB`;
    }

    function fmtSecsShort(s) {
        s = Math.max(0, Math.round(Number(s || 0)));
        return s >= 60 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${s} s`;
    }

    // One startup light, from the live feed when present, else worked out from the pod status.
    function lightFor(n, st) {
        const g = G.setup[n];
        if (g) return g;
        const status = String(st.status || "").toLowerCase();
        const isRunning = status === "running" || status === "ready";
        if (isRunning && st.comfy_ready) {
            return { state: "done", label: { 1: "Pod is running", 2: "All models downloaded", 3: "Custom nodes installed", 4: "ComfyUI is ready" }[n] };
        }
        if (n === 1 && isRunning) return { state: "done", label: "Pod is running" };
        if (n === 1 && status === "starting") return { state: "active", label: "Pod is starting..." };
        return { state: "off", label: SETUP_DEFAULTS[n] };
    }

    function startupRows(P, st) {
        const status = String(st.status || "").toLowerCase();
        const isRunning = status === "running" || status === "ready";
        const hasPod = !!st.pod_id || status === "starting" || isRunning;
        const jobsRunning = openJobs().some((j) => j.status === "generating");
        return P.steps.map((label, i) => {
            const tok = P.map[i];
            let state = "off";
            let msg = "";
            if (tok === "gpu") {
                state = status === "creating" ? "active" : hasPod ? "done" : "off";
                const l1 = G.setup[1];
                msg = status === "creating" ? ((l1 && l1.label) || "Finding a free GPU and creating the machine") : (st.gpu_label ? `Got ${String(st.gpu_label).split(" · ")[0]}` : "");
            } else if (tok === "gpu2") {
                state = status === "creating" ? "off" : hasPod ? "done" : "off";
            } else if (tok === "pod") {
                state = isRunning ? "done" : status === "starting" ? "active" : "off";
                const pullingImage = state === "done" && !st.comfy_ready && lightFor(1, st).state === "off" && lightFor(2, st).state === "off";
                msg = state === "done"
                    ? (pullingImage ? "Machine is running · pulling container image on RunPod…" : "Machine is running")
                    : state === "active" ? "Machine is starting" : "";
            } else if (/^L[1-4]$/.test(tok)) {
                const l = lightFor(Number(tok.slice(1)), st);
                state = l.state;
                msg = l.label;
            } else if (tok === "ready") {
                state = st.comfy_ready ? "done" : (lightFor(4, st).state === "done" ? "active" : "off");
                msg = st.comfy_ready ? "ComfyUI is ready" : state === "active" ? "Waiting for ComfyUI to answer" : "";
            } else if (tok === "job") {
                state = jobsRunning ? "active" : "off";
                msg = jobsRunning ? "Running your job" : "";
            }
            return { label, state, msg };
        }).map((r, i, all) => (i && r.msg && all[i - 1].msg === r.msg ? Object.assign({}, r, { msg: "" }) : r));
        // ^ two steps can be fed by the same setup light (seen 2026-12-18: "Choosing a GPU" and "Pod running" both
        //   showed "RTX 4090 ... accepted - booting"); the line is shown once, on the first step.
    }

    function downloadsHtml() {
        const stage = G.boot ? String(G.boot.stage || "") : "";
        const live = (G.liveDl.active.length || G.liveDl.done.length || G.liveDl.failed.length) ? G.liveDl
            : (S.liveDownloads || { active: [], done: [], failed: [] });
        const active = Array.isArray(live.active) ? live.active : [];
        const b = G.boot;
        const bootDownloading = !!(b && /downloading models/i.test(stage) && (Date.now() - G.bootAt < 120000));
        const failedList = ((live.failed || []).map((x) => (x && x.name) || x)).concat((b && b.failed_files) || []);
        if (!active.length && !bootDownloading && !failedList.length) return "";
        const out = [];
        if (bootDownloading) {
            const pct = Math.max(0, Math.min(100, Math.round(b.overall_percent || 0)));
            const n = Number(b.files_total) || 0;
            out.push(`<div class="ah-pod-dl-sum"><span>${n ? `${Number(b.files_done) || 0} of ${n} models` : "Models"}</span><span>${pct}%</span></div><div class="ah-bar live"><i style="width:${pct}%"></i></div>`);
            if (b.current_file) {
                const bits = [];
                if (b.total_mb) bits.push(`${fmtMb(b.downloaded_mb || 0)} / ${fmtMb(b.total_mb)}`);
                if (b.speed_mbs) bits.push(`${Math.round(b.speed_mbs)} MB/s`);
                if (b.eta_seconds) bits.push(`${fmtSecsShort(b.eta_seconds)} left`);
                out.push(`<div class="ah-pod-dl-row"><div class="ah-pod-dl-head"><span class="ah-pod-dl-name">${esc(b.current_file)}</span><span class="ah-pod-dl-info">${esc(bits.join(" · "))}</span></div></div>`);
            }
        }
        for (const d of active) {
            const dp = d.total_mb ? Math.min(100, Math.round((Number(d.downloaded_mb || 0) / Number(d.total_mb)) * 100)) : 0;
            const bits = [];
            if (d.total_mb) bits.push(`${fmtMb(d.downloaded_mb || 0)} / ${fmtMb(d.total_mb)}`);
            bits.push(`${dp}%`);
            if (d.speed_mbs) bits.push(`${Math.round(d.speed_mbs)} MB/s`);
            if (d.stalled) bits.push("stalled");
            out.push(`<div class="ah-pod-dl-row"><div class="ah-pod-dl-head"><span class="ah-pod-dl-name">${esc(d.name || "Model")}</span><span class="ah-pod-dl-info">${esc(bits.join(" · "))}</span></div><div class="ah-bar live"><i style="width:${dp}%"></i></div></div>`);
        }
        const totalLive = active.length + (live.done || []).length;
        if (totalLive && !bootDownloading) out.push(`<div class="ah-pod-dl-sum"><span>${(live.done || []).length} of ${totalLive} models</span></div>`);
        if (failedList.length) out.push(`<div class="ah-pod-dl-fail">⚠ ${failedList.length} failed: ${esc(failedList.slice(0, 4).join(", "))}${failedList.length > 4 ? "…" : ""}</div>`);
        return `<div class="ah-pod-dls">${out.join("")}</div>`;
    }

    // The ONE place a pod card states its GPU facts: name, VRAM, Secure/Community, price and provider.
    // Every card type (booting, live, parked, finished, never ready) puts it right under the card's header.
    // An unknown fact is left out. `live` adds the card's two buttons (GPU launch order, logs);
    // `searching` = no GPU has been found yet, so only the buttons show.
    function gpuBlockHtml(g, opts) {
        const o = opts || {};
        const label = String(g.label || "");
        if (!label) return "";
        const name = label.split(" · ")[0].trim() || label;
        const vram = Number(g.vram) > 0 ? Number(g.vram) : Number((label.match(/(\d+(?:\.\d+)?)\s*GB/i) || [])[1]) || 0;
        const cloud = String(g.cloud || "").toLowerCase();
        const runpod = !g.provider || g.provider === "runpod_pod";
        const tag = runpod && (cloud === "secure" || cloud === "community") ? cloud : "";
        const specs = [];
        if (vram) specs.push(`${vram} GB VRAM`);
        if (Number(g.rate) > 0) specs.push(`$${Number(g.rate).toFixed(2)}/hr${o.rateNote ? " " + o.rateNote : ""}`);
        if (g.providerLabel) specs.push(String(g.providerLabel));
        const btn = (text) => `<button type="button" class="ah-pod-gpu-btn" data-ah-pod-act="gpu-order" data-tip="Open the GPU launch order">${esc(text)}</button>`;
        const facts = o.searching ? btn("GPU order")
            : (o.live ? btn(name) : `<span class="ah-pod-gpu-name">${esc(name)}</span>`) +
              (tag ? `<span class="ah-pod-tag">${esc(tag)}</span>` : "") +
              (specs.length ? `<span class="ah-pod-gpu-specs">${esc(specs.join(" · "))}</span>` : "");
        return `<div class="ah-pod-gpuline">` + facts +
            (o.live ? `<button type="button" class="ah-pod-logs-btn" data-ah-pod-act="logs" data-tip="Open the live logs">Logs</button>` : "") +
            `</div>`;
    }

    // ------------------------------------------------------------------ Pod cards in the session timeline
    // Each pod gets ONE card in the Outputs timeline: live while the pod runs, then it turns into a summary card that stays.
    // A later pod adds a new card at the END, after the last image of the previous pod. Nothing is ever overwritten.
    function chatCostNow() {
        try { const cs = window.__chatState && window.__chatState.get(); return cs && cs.meta ? (Number(cs.meta.cost_total) || 0) : null; } catch (e) { return null; }
    }

    function openPodRecord(why) {
        const ses = currentSessionObj();
        if (!ses || !S.restored || openPod()) return;
        const now = Date.now() / 1000;
        const rec = { k: "pod:" + Math.floor(now * 1000), kind: "pod", open: true, ts: now, t_launch: now, t_ready: 0, t_end: 0, pod_id: "", seen_live: false, chat0: chatCostNow(), setup: {}, stats: {} };
        S.pods.push(rec);
        S.owner[rec.k] = S.activeId;
        // everything still unfinished in this session (queued jobs of the plan) runs on this pod
        let claimed = 0;
        for (const j of (S.queueJobs || [])) {
            if (jobOwner(j) !== S.activeId || S.jobPod[j.job_id] || (j.session_id && j.session_id !== S.activeId)) continue;
            const st = String(j.status || "").toLowerCase();
            if (st === "done" || st === "failed" || st === "cancelled" || st === "error") continue;
            S.jobPod[j.job_id] = rec.k; claimed++;
        }
        for (const r of S.outputs) { if (!r.pod_k && r.status !== "done") { r.pod_k = rec.k; claimed++; } }
        clog(`New pod card in this session's timeline (${why}); ${claimed} unfinished image(s) now run on it.`);
        scheduleSave("a pod card was added");
    }

    function closePodRecord(rec, why, endedAt) {
        if (!rec || !rec.open) return;
        syncOutputsRecords();
        const now = Date.now() / 1000;
        rec.open = false;
        rec.t_end = endedAt || now;
        const mine = S.outputs.filter((r) => r.pod_k === rec.k);
        const done = mine.filter((r) => r.status === "done" && r.name).concat(rec.gone || []);   // results deleted meanwhile were still made by this pod
        const failed = mine.filter((r) => r.status === "failed");
        // Time to first result and average generation time: only from this pod's own results (Nano Banana runs
        // in the browser, not on the pod). Videos stand in only when the pod made no image.
        const podDone = done.filter((r) => r.source !== "nano_banana");
        const timed = podDone.some((r) => !r.is_video) ? podDone.filter((r) => !r.is_video) : podDone;
        const fins = timed.map((r) => Number(r.fin) || 0).filter(Boolean);
        const durs = timed.map((r) => (r.gen ? Number(r.dur) || 0 : 0)).filter(Boolean);
        // A card opened long after the pod started billing (a pod that was already running) cannot say this.
        const basis = rec.billing_at || rec.launch_at || 0;
        const basisOk = basis > 0 && basis >= (podStartBase(rec) || 0) - 30 && fins.length && Math.min(...fins) >= basis;
        const c1 = chatCostNow();
        const aiCost = (rec.chat0 != null && c1 != null) ? Math.max(0, c1 - rec.chat0) : null;
        // no pod id was ever reported for this launch: nothing was created, so nothing is billed and no old pod numbers may appear
        const refused = !rec.pod_id;
        if (refused) { rec.gpu = null; rec.cloud = null; rec.rate = null; rec.cost = null; rec.run_s = 0; rec.t_ready = 0; rec.provider = ""; rec.provider_label = ""; }
        const gb = refused ? null : G.boot;
        const st = {
            gpu: rec.gpu || null, cloud: rec.cloud || null, provider: rec.provider || "", provider_label: rec.provider_label || "", rate: rec.rate != null ? rec.rate : null,
            start_s: rec.t_ready ? Math.max(0, Math.round(rec.t_ready - podStartBase(rec))) : null,
            run_s: rec.run_s ? Math.round(rec.run_s) : null,
            cost: rec.cost != null ? rec.cost : null,
            done_n: done.length, fail_n: failed.length,
            img_done: done.filter((r) => !r.is_video).length, vid_done: done.filter((r) => r.is_video).length,
            img_fail: failed.filter((r) => !r.is_video).length, vid_fail: failed.filter((r) => r.is_video).length,
            first_result_s: basisOk ? Math.round(Math.min(...fins) - basis) : null,
            first_basis: basisOk ? (rec.billing_at ? "billing" : "launch") : "",
            avg_gen_s: durs.length ? Math.round(durs.reduce((a, b) => a + b, 0) / durs.length) : null,
            timed_video: timed.length > 0 && !!timed[0].is_video,
            ai_cost: aiCost && aiCost > 0 ? aiCost : null,
            // model downloads, measured on the pod's own clock (2026-12-19)
            dl_mbs: (gb && gb.download_avg_mbs != null) ? Number(gb.download_avg_mbs) : null,
            dl_s: (gb && gb.download_secs != null) ? Number(gb.download_secs) : null,
            dl_mb: (gb && gb.total_mb) ? Number(gb.total_mb) : null,
        };
        rec.refused = refused;
        if (refused) { rec.reason = G.lastRunErr || S.sessErr || rec.reason || ""; clog(`Pod card closed as a refused launch (${why}); no pod id was reported. Reason: ${rec.reason || "none given"}.`); }
        rec.failed_boot = !refused && !rec.t_ready;
        rec.stats = st;
        S.flipPod = rec.k;
        const missing = Object.keys(st).filter((k) => st[k] == null);
        clog(`Pod card turned into a summary (${why}): ${done.length} image(s) finished, ${failed.length} failed.${missing.length ? " Not available, so left out: " + missing.join(", ") + "." : ""}`);
        scheduleSave("a pod card finished");
    }

    function trackPod() {
        if (!S.restored) return;
        const st = S.podStatus || window.__lastPodStatus;
        if (!st || (st.session_id && st.session_id !== S.activeId)) return;
        const status = String(st.status || "offline").toLowerCase();
        const live = ["creating", "starting", "running", "ready", "terminating"].includes(status);
        const now = Date.now() / 1000;
        let op = openPod();
        const isSwap = /^Swapped to /i.test(String(st.message || ""));
        if (op && live && st.pod_id && op.pod_id && op.pod_id !== st.pod_id) {
            if (isSwap || !op.t_ready) {
                clog(`Pod card swapped in-place (${op.pod_id} -> ${st.pod_id}: ${st.gpu_label || "new GPU"}).`);
                // the card keeps the higher of the two figures, so the replaced pod is not added a second time
                const seen = LEDGER.get(S.activeId) || new Map();
                for (const [k, e] of seen) if (e.pod_id === op.pod_id) seen.delete(k);
                op.pod_id = st.pod_id;
                renderPodCard();
            } else {
                closePodRecord(op, "a different pod took over");
                op = null;
            }
        }
        if (!op && live) {
            const mine = S.lastLaunchSid === S.activeId || (S.queueJobs || []).some((j) => jobOwner(j) === S.activeId && JOB_LIVE.includes(String(j.status || "").toLowerCase()));
            if (mine) { openPodRecord("the pod is " + status); op = openPod(); }
        }
        if (!op) return;
        if (live) {
            // only a pod id the backend reported counts as THIS launch's pod; without one, copy nothing
            if (st.pod_id) {
                op.seen_live = true;
                op.pod_id = st.pod_id;
                if (st.gpu_label) op.gpu = st.gpu_label;
                if (st.cloud_type) op.cloud = st.cloud_type;
                if (st.provider) op.provider = st.provider;
                if (st.provider_label) op.provider_label = st.provider_label;
                if (Number(st.cost_per_hr) > 0) op.rate = Number(st.cost_per_hr);
                const c = Number(st.estimated_cost || 0); if (c > (op.cost || 0)) op.cost = c;
                const rs = Number(st.runtime_seconds || 0); if (rs > (op.run_s || 0)) op.run_s = rs;
                if (Number(st.billing_started_at) > 0) op.bill_at = Number(st.billing_started_at);   // which run of the pod the cost is from
            }
            if (Number(st.launch_started_at) > 0 && !op.launch_at) op.launch_at = Number(st.launch_started_at);
            if (Number(st.billing_started_at) > 0 && !op.billing_at) {
                op.billing_at = Number(st.billing_started_at);
                clog(`Pod billing started at ${new Date(op.billing_at * 1000).toLocaleTimeString()} (launch started ${Number(st.launch_started_at) > 0 ? new Date(st.launch_started_at * 1000).toLocaleTimeString() : "not reported"}).`);
                scheduleSave("billing started");
            }
            if (st.pod_id && (status === "ready" || (status === "running" && st.comfy_ready)) && !op.t_ready) { op.t_ready = podReadyTime(op, st.ready_at, now); clog(`Pod ready ${Math.round(op.t_ready - podStartBase(op))} s after the GPU race started.`); scheduleSave("the pod became ready"); }
        } else if (op.seen_live || now - op.t_launch > 90) {
            closePodRecord(op, "the pod is " + status);
        }
    }

    // A retry re-runs the SAME plan: the old attempt's dead jobs leave the panel, the new jobs land in the same plan entry.
    function onPlanRetry(d) {
        if (d.phase === "start") {
            const dead = S.outputs.filter((r) => r.job_id && !r.name && r.status !== "done");
            if (!S.dropJobs) S.dropJobs = new Set();
            const ids = new Set(dead.map((r) => r.job_id));
            for (const j of (S.queueJobs || [])) { if (jobOwner(j) === S.activeId && !outName(j)) ids.add(j.job_id); }
            ids.forEach((id) => { S.dropJobs.add(id); S.owner["job:" + id] = "-"; delete S.jobPod[id]; });
            const lastRun = (dead.slice().reverse().find((r) => r.run_id !== undefined) || {}).run_id;
            S.retryOrigRun = lastRun !== undefined ? lastRun : (S.outputs.length ? S.outputs[S.outputs.length - 1].run_id : "");
            S.outputs = S.outputs.filter((r) => !(r.job_id && ids.has(r.job_id)));
            // a pod that never became ready leaves nothing to show for this attempt, its card stays as a calm summary
            clog(`Retry: removed ${ids.size} unfinished image entr${ids.size === 1 ? "y" : "ies"} of the failed attempt; the new attempt will join plan entry "${S.retryOrigRun || "current"}".`);
            renderOutputsPanel();
            scheduleSave("a failed attempt was cleared for a retry");
        } else if (d.phase === "started" && d.runId && S.retryOrigRun !== undefined) {
            S.runAlias[d.runId] = S.retryOrigRun;
            try { const keys = Object.keys(S.runAlias).slice(-50); const o = {}; keys.forEach((k) => { o[k] = S.runAlias[k]; }); localStorage.setItem("ahRunAlias", JSON.stringify(o)); } catch (e) { /* ignore */ }
            clog(`Retry: the new run ${d.runId} is shown inside the original plan entry.`);
        }
    }

    function podStepFiles() {
        const b = G.boot || {};
        const norm = (f) => {
            const st = String(f.status || "").toLowerCase();
            const state = /fail|error/.test(st) ? "failed" : /skip|present|exist|already/.test(st) ? "skipped" : /done|complete|finish/.test(st) ? "done" : /active|download|running/.test(st) ? "active" : "waiting";
            const total = Number(f.total_mb) || 0, got = Number(f.downloaded_mb) || 0;
            return { name: String(f.name || "model"), state, got, total, speed: Number(f.speed_mbs) || 0, eta: Number(f.eta_seconds) || 0, stalled: !!f.stalled };
        };
        if (Array.isArray(b.files) && b.files.length) return b.files.map(norm);
        // The boot event only carries totals (no per-file list): build rows from what is known — the file being fetched now,
        // the live-download lists, and the failed names.
        const rows = [];
        const seen = new Set();
        const push = (r) => { if (r.name && !seen.has(r.name)) { seen.add(r.name); rows.push(r); } };
        if (b.current_file) push(norm({ name: b.current_file, status: "active", downloaded_mb: b.downloaded_mb, total_mb: b.total_mb, speed_mbs: b.speed_mbs, eta_seconds: b.eta_seconds, stalled: b.stalled }));
        const live = (G.liveDl.active.length || G.liveDl.done.length || G.liveDl.failed.length) ? G.liveDl : (S.liveDownloads || {});
        (live.active || []).forEach((f) => push(norm(Object.assign({ status: "active" }, f))));
        (live.done || []).forEach((f) => push(norm(Object.assign({ status: "done" }, f))));
        (live.failed || []).forEach((f) => push(norm(Object.assign({ status: "failed" }, typeof f === "string" ? { name: f } : f))));
        (b.failed_files || []).forEach((n) => push(norm({ name: n, status: "failed" })));
        return rows;
    }

    function setupFileRowsHtml() {
        const b = G.boot || {};
        const rows = podStepFiles();
        const out = [];
        const n = Number(b.files_total) || rows.length;
        const allIn = Number(b.files_total) > 0 && Number(b.files_done) === Number(b.files_total);
        if (allIn) rows.forEach((r) => { if (r.state === "active" || r.state === "waiting") r.state = "done"; });
        if (n || rows.length) {
            const pct = allIn ? 100 : Math.max(0, Math.min(100, Math.round(b.overall_percent || 0)));
            out.push(`<div class="ah-st-filesum"><span>${n ? `${Number(b.files_done) || rows.filter((r) => r.state === "done").length} of ${n} models` : "Models"}</span><span>${pct}%</span></div>` +
                `<div class="ah-bar${pct < 100 ? " live" : ""}"><i style="width:${pct}%"></i></div>`);
        }
        const stateText = { waiting: "waiting", active: "downloading", done: "done", failed: "failed", skipped: "already on the pod" };
        for (const r of rows) {
            const pct = r.state === "done" || r.state === "skipped" ? 100 : (r.total ? Math.min(100, Math.round((r.got / r.total) * 100)) : 0);
            const bits = [];
            if (r.state === "active" || r.state === "done") { if (r.total) bits.push(`${fmtMb(r.got)} / ${fmtMb(r.total)}`); else if (r.got) bits.push(fmtMb(r.got)); }
            if (r.state === "active" && r.speed) bits.push(`${r.speed >= 10 ? Math.round(r.speed) : r.speed.toFixed(1)} MB/s`);
            if (r.state === "active" && r.eta) bits.push(`${fmtSecsShort(r.eta)} left`);
            if (r.stalled) bits.push("stalled");
            out.push(`<div class="ah-st-file ${r.state}"><div class="ah-st-file-head"><span class="ah-st-file-name" title="${esc(r.name)}">${esc(r.name)}</span><span class="ah-st-file-state">${esc(stateText[r.state])}</span></div>` +
                `<div class="ah-bar${r.state === "active" ? " live" : ""}"><i style="width:${pct}%"></i></div>` +
                `<span class="ah-st-file-info">${esc(bits.join(" · ") || (r.state === "waiting" ? "queued to download" : ""))}</span></div>`);
        }
        return `<div class="ah-st-files">${out.join("")}</div>`;
    }

    // Finished downloads: the per-model list folds away. The open state lives in G, so a refresh keeps it.
    function filesFoldHtml(total) {
        const n = total || podStepFiles().length;
        const label = `Model list (${total || n})`;
        return `<button type="button" class="ah-st-more" data-ah-pod-act="toggle-files" aria-expanded="${!!G.filesOpen}"><span>${esc(label)}</span><span class="ah-sec-chev">${G.filesOpen ? "▾" : "▸"}</span></button>` +
            (G.filesOpen ? setupFileRowsHtml() : "");
    }

    function raceOutcomeText(o) {
        const s = String(o || "");
        if (/^SELECTED/.test(s)) return "Chosen: the best score of those that accepted";
        if (/a higher-scoring pod accepted/.test(s)) return "Not used: a GPU with a better score also accepted";
        return s ? "Not used: " + s.replace(/^not selected\s*—\s*/i, "") : "—";
    }

    // Who took part in the GPU race, only for the session whose launch it was. Nothing known = no dropdown.
    function raceResultsHtml() {
        const r = G.race;
        if (!r || r.sid !== S.activeId || !r.rows.length) return "";
        const rows = !G.raceOpen ? "" : `<div class="ah-st-files">` + r.rows.map((x) => {
            const cloud = /community/i.test(x.cloud) ? "Community" : /secure/i.test(x.cloud) ? "Secure" : String(x.cloud || "—");
            const bits = [Number(x.vram_gb) > 0 ? `${Number(x.vram_gb)} GB` : "—", cloud, Number(x.price) > 0 ? `$${Number(x.price).toFixed(2)}/h` : "—",
                x.corrected != null ? `score ${Number(x.corrected).toFixed(3)}` : "score —"];
            return `<div class="ah-st-file${/^SELECTED/.test(String(x.outcome || "")) ? " done" : ""}"><div class="ah-st-file-head"><span class="ah-st-file-name">${esc(x.name || "—")}</span></div>` +
                `<span class="ah-st-file-info">${esc(bits.join(" · "))}</span><span class="ah-st-file-state ah-race-out">${esc(raceOutcomeText(x.outcome))}</span></div>`;
        }).join("") + `</div>`;
        return `<button type="button" class="ah-st-more" data-ah-pod-act="toggle-race" aria-expanded="${!!G.raceOpen}"><span>Race results</span><span class="ah-sec-chev">${G.raceOpen ? "▾" : "▸"}</span></button>` + rows;
    }

    // ---- speedometer gauges (display only: no warnings or actions hang off them) ----
    const GAUGE_C = 2 * Math.PI * 38;      // circle length, radius 38
    const GAUGE_ARC = GAUGE_C * 0.75;      // 270 degrees of it
    const GAUGE_TICKS = (() => {
        let out = "";
        for (let i = 0; i <= 30; i++) {
            const a = (135 + 9 * i) * Math.PI / 180, major = i % 5 === 0;
            const r1 = 44.5, r2 = major ? 49 : 47;
            out += `<line class="${major ? "maj" : "min"}" x1="${(50 + r1 * Math.cos(a)).toFixed(2)}" y1="${(50 + r1 * Math.sin(a)).toFixed(2)}" x2="${(50 + r2 * Math.cos(a)).toFixed(2)}" y2="${(50 + r2 * Math.sin(a)).toFixed(2)}"/>`;
        }
        return out;
    })();
    // o = {key, label, value (0-100 along the dial, null = no sample yet), num, unit, sub, hotAt, waiting}
    function gaugeHtml(o) {
        const has = o.value != null && isFinite(o.value);
        const p = has ? Math.max(0, Math.min(100, Number(o.value))) / 100 : 0;
        const hot = has && o.hotAt != null && Number(o.value) >= o.hotAt;
        const text = has ? `${o.num} ${o.unit}${o.sub ? ", " + o.sub : ""}` : (o.waiting || "waiting for the first reading");
        return `<div class="ah-gauge${has ? "" : " wait"}${hot ? " hot" : ""}" data-g="${esc(o.key)}" role="meter" aria-label="${esc(o.label)}" aria-valuemin="0" aria-valuemax="100"${has ? ` aria-valuenow="${Math.round(p * 100)}"` : ""} aria-valuetext="${esc(text)}">` +
            `<svg viewBox="0 0 100 88" aria-hidden="true" focusable="false"><g class="ticks">${GAUGE_TICKS}</g>` +
            `<circle class="track" cx="50" cy="50" r="38" transform="rotate(135 50 50)" stroke-dasharray="${GAUGE_ARC.toFixed(2)} ${GAUGE_C.toFixed(2)}"/>` +
            `<circle class="val" cx="50" cy="50" r="38" transform="rotate(135 50 50)" style="stroke-dasharray:${(GAUGE_ARC * p).toFixed(2)}px ${GAUGE_C.toFixed(2)}px;opacity:${has && p > 0 ? 1 : 0}"/>` +
            `<g class="needle" style="transform:rotate(${(135 + 270 * p).toFixed(1)}deg)"><line x1="77" y1="50" x2="91" y2="50"/></g>` +
            `<text class="num" x="50" y="54">${esc(has ? o.num : "–")}</text>` +
            `<text class="unit" x="50" y="67">${esc(has ? o.unit : o.waiting ? "n/a" : "waiting")}</text></svg>` +
            `<span class="ah-gauge-lbl">${esc(o.label)}</span><span class="ah-gauge-sub">${esc(has ? (o.sub || "") : (o.waiting || "")).replace(" · ", "<br>")}</span></div>`;
    }

    function gaugesHtml(st, P) {
        const g = S.gpu;
        const none = P.preview === false && !g ? "not reported" : "";
        const total = Number(st.disk_total_gb || 0), used = Number(st.disk_used_gb || 0), free = Number(st.disk_free_gb || 0);
        const vUsed = g ? g.vram_used_mb / 1024 : 0, vTot = g ? g.vram_total_mb / 1024 : 0;
        return `<div class="ah-gauges-wrap"><div class="ah-gauges">` +
            gaugeHtml({ key: "util", label: "GPU use", value: g ? g.util_pct : null, num: g ? String(Math.round(g.util_pct)) : "", unit: "%", sub: "", waiting: none }) +
            gaugeHtml({ key: "temp", label: "Temperature", value: g ? g.temp_c : null, num: g ? String(Math.round(g.temp_c)) : "", unit: "°C", sub: "", hotAt: 80, waiting: none }) +
            gaugeHtml({ key: "vram", label: "GPU memory", value: g ? g.vram_pct : null, num: g ? vUsed.toFixed(1) : "", unit: "GB", sub: g ? `of ${vTot.toFixed(0)} GB · ${Math.round(g.vram_pct)}%` : "", hotAt: 92, waiting: none }) +
            gaugeHtml({ key: "disk", label: "Disk", value: total > 0 ? (used / total) * 100 : null, num: total > 0 ? used.toFixed(1) : "", unit: "GB", sub: total > 0 ? `of ${total.toFixed(0)} GB · ${free.toFixed(1)} GB free` : "", hotAt: 92 }) +
            `</div></div>`;
    }

    // Before billing: the GPU search clock. From billing start: the clock restarts and sits beside cost and price.
    function clockStripHtml(st) {
        const now = serverNow(st);
        const billAt = Number(st.billing_started_at) || 0, launchAt = Number(st.launch_started_at) || 0;
        const status = String(st.status || "").toLowerCase();
        const cell = (k, v, label, cls) => `<div class="ah-clock${cls ? " " + cls : ""}" data-clock="${k}"><span class="ah-clock-v">${esc(v)}</span><span class="ah-clock-k">${esc(label)}</span></div>`;
        if (!billAt && status === "creating") {
            return `<div class="ah-clocks search">` + (launchAt ? cell("search", fmtDuration(now - launchAt), "Finding a GPU", "big") : "") +
                `<span class="ah-clocks-note">Billing has not started yet</span></div>`;
        }
        if (!billAt && st.estimated_cost == null) return "";
        return `<div class="ah-clocks">` +
            (billAt ? cell("billed", fmtDuration(now - billAt), "Billed time", "big") : "") +
            cell("cost", st.estimated_cost != null ? `$${Number(st.estimated_cost).toFixed(2)}` : "—", "Cost so far", "accent") +
            `</div>`;
    }

    // ---- the setup timeline ----
    function setupTimelineHtml(st) {
        const now = serverNow(st);
        const status = String(st.status || "").toLowerCase();
        const T = stepTimes(st);
        const readyNow = (status === "running" || status === "ready") && !!st.comfy_ready;
        const stage = String((G.boot && G.boot.stage) || "").toLowerCase();
        const stageKey = /preparing pod/.test(stage) ? "tools" : /downloading comfyui/.test(stage) ? "source" : /models/.test(stage) ? "models"
            : /custom nodes/.test(stage) ? "nodes" : /launching comfyui/.test(stage) ? "launch" : "";
        // how far the boot has got, for steps whose times were not reported
        let reached = status === "creating" ? 0 : status === "starting" ? 1 : SETUP_ORDER.indexOf(stageKey || "pod");
        SETUP_ORDER.forEach((k, i) => { if (k !== "ready" && (T[k].start || T[k].end)) reached = Math.max(reached, i); });
        const lightIdx = { race: 1, models: 2, nodes: 3, launch: 4 };
        // every file is on the pod, even though the pod's "Models downloaded" stamp waits for the installs too (display only)
        const nDone = Number(G.boot && G.boot.files_done) || 0, nTotal = Number(G.boot && G.boot.files_total) || 0;
        const filesIn = nTotal > 0 && nDone === nTotal;
        // the "ready" step has no row of its own: the list turns into "Pod setup · Complete" instead
        const li = SETUP_ORDER.filter((k) => k !== "ready").map((k, i) => {
            const t = T[k];
            const light = lightIdx[k] ? G.setup[lightIdx[k]] : null;
            let state;
            if (t.end || (k === "models" && filesIn)) state = "done";
            else if (t.start) state = readyNow ? "done" : "active";
            else if (readyNow || i < reached) state = "done";
            else if (i === reached || (light && light.state === "active")) state = "active";
            else state = "pending";
            if (light && light.state === "failed" && k !== "race") state = "failed";
            if (k === "models" && G.boot && Array.isArray(G.boot.failed_files) && G.boot.failed_files.length) state = "failed";
            // a later step was timed but this one never was: the pod already had it (a woken pod)
            const skipped = !t.start && !t.end && SETUP_ORDER.slice(i + 1).some((n) => n !== "ready" && n !== "pip" && (T[n].start || T[n].end)) && i > 1;
            let msg = G.stepMsg[k] || "";
            if (light && light.label && light.label !== SETUP_DEFAULTS[lightIdx[k]] && (!msg || light.state === "failed")) msg = light.label;
            if (k === "race") msg = state === "done" ? "GPU found" : ((G.setup[1] && G.setup[1].label) || "Trying GPUs from your launch order");
            if (k === "pod") {
                const toolsStarted = !!(T.tools.start || T.tools.end || T.source.start || T.models.start || T.nodes.start || T.launch.start || readyNow);
                msg = state === "done"
                    ? (!toolsStarted ? "Machine is running · pulling container image on RunPod…" : "Machine is running")
                    : "Machine is starting · billing has started";
            }
            if (skipped) msg = "already done";
            if (k === "models" && filesIn && state === "done" && !skipped) msg = `All ${nTotal} models downloaded`;
            let timeTxt = "";
            if (state !== "pending") {
                if (t.start && t.end) timeTxt = fmtDuration(t.end - t.start);
                else if (t.start && state === "active") timeTxt = fmtDuration(now - t.start);
                else timeTxt = k === "models" && filesIn ? "" : "—";
            }
            if (k === "race" && status === "creating") timeTxt = "";   // the big search clock above already shows it
            const showFiles = k === "models" && !skipped && state !== "pending" && G.boot && (Number(G.boot.files_total) || podStepFiles().length);
            return `<li class="ah-st ${state}" data-step="${k}"><span class="ah-st-dot">${state === "done" ? "✓" : state === "failed" ? "✕" : ""}</span>` +
                `<div class="ah-st-body"><div class="ah-st-head"><span class="ah-st-lbl">${esc(SETUP_LABEL[k])}</span><span class="ah-st-time">${esc(timeTxt)}</span></div>` +
                (msg && state !== "pending" ? `<div class="ah-st-msg">${esc(msg)}</div>` : "") +
                (showFiles ? (state === "done" ? filesFoldHtml(nTotal) : setupFileRowsHtml()) : "") +
                (k === "race" ? raceResultsHtml() : "") + `</div></li>`;
        }).join("");
        const list = `<ol class="ah-setup-steps">${li}</ol>`;
        if (readyNow) {
            const at = T.ready.end || T.ready.start || T.launch.end;
            const took = at && Number(st.billing_started_at) > 0 && at > st.billing_started_at ? ` · ready ${fmtDuration(at - st.billing_started_at)} after billing started` : "";
            const nFail = G.boot && Array.isArray(G.boot.failed_files) ? G.boot.failed_files.length : 0;
            return `<div class="ah-setup done"><button type="button" class="ah-sec-head" data-ah-pod-act="toggle-setup" aria-expanded="${G.setupOpen}">` +
                `<span class="ah-sec-title">Pod setup</span><span class="ah-sec-sum">${esc("Complete" + took + (nFail ? ` · ${nFail} model${nFail === 1 ? "" : "s"} failed` : ""))}</span><span class="ah-sec-chev">${G.setupOpen ? "▾" : "▸"}</span></button>` +
                (G.setupOpen ? list : "") + `</div>`;
        }
        const b = G.boot;
        const caption = (b && (b.detail || b.stage)) ? String(b.detail || b.stage) : ((G.setup[1] && G.setup[1].label) || "Starting");
        return `<div class="ah-setup"><div class="ah-sec-head static"><span class="ah-sec-title">Pod setup</span></div>` + list +
            `<div class="ah-setup-caption"><i></i><span>${esc(caption)}</span></div></div>`;
    }

    function stallHtml() {
        if (!G.stall) return "";
        return `<div class="ah-pod-stall" role="alert"><span>${esc(G.stall.text)}</span><div class="ah-pod-stall-btns">` +
            `<button type="button" class="ah-b ah-outline" data-ah-pod-act="retry">Retry the launch</button>` +
            `<button type="button" class="ah-b ah-outline" data-ah-pod-act="stop">Stop the pod</button></div></div>`;
    }

    // What the pod is working on right now (the old card's "Current job" column).
    function currentJobHtml(st, P, active, pending, jobs, ready, finished) {
        let stage = "", text = "", rate = "", node = "", bar = null, prev = "";
        // a Nano Banana job runs without the pod, so while the pod boots it still shows its own status
        const job = ready ? active[0] : active.find((j) => j.source === "nano_banana");
        if (!ready && !job) { stage = "Waiting for ComfyUI"; text = pending.length ? `${pending.length} in the queue` : "Starts when the pod is set up"; }
        else if (job) {
            const d = liveDetail(job);
            stage = d.stage || "Submitting"; text = d.text || "Submitting the workflow"; rate = d.rate;
            const f = feedFor(job);
            if (f && f.node) node = `Running node ${f.node}${f.nodeClass ? ` (${f.nodeClass})` : ""}`;
            if (f && f.max > 0 && f.step > 0) bar = Math.min(100, Math.round((f.step / f.max) * 100));
            else bar = d.pct;
            if (text === stage) text = "";   // the heading already says it
            if (P.preview && job.prompt_id) prev = `/api/preview/latest?prompt_id=${encodeURIComponent(job.prompt_id)}&t=${Math.floor(Date.now() / 2000)}`;
        } else if (pending.length) { stage = "Searching the queue"; text = `Next of ${pending.length} waiting job${pending.length === 1 ? "" : "s"} starting`; }
        else if (finished) {
            const last = jobs[jobs.length - 1];
            const bad = last && /fail|error/i.test(String(last.status || ""));
            stage = bad ? "Generation failed" : "Queue finished"; text = bad ? String(last.error || "See the logs") : "All generations are complete";
        } else { stage = "Waiting to generate"; text = "Ready for a job"; }
        const lines = (text ? `<span>${esc(text)}</span>` : "") + (rate ? `<span class="ah-job-dim">${esc(rate)}</span>` : "") + (node ? `<span class="ah-job-dim">${esc(node)}</span>` : "");
        return `<div class="ah-job${job && ready ? " live" : ""}"><div class="ah-sec-head static"><span class="ah-sec-title">Current job</span><span class="ah-sec-sum">${esc(stage)}</span></div>` +
            (!prev && !lines ? "" : `<div class="ah-job-row">` + (prev ? `<img class="ah-job-prev ah-hid-img" src="${esc(prev)}" alt="Live preview" onload="this.style.display='block'" onerror="this.style.display='none'">` : "") +
            `<div class="ah-job-txt">${lines}</div></div>`) +
            (bar != null ? `<div class="ah-bar live"><i style="width:${bar}%"></i></div>` : "") + `</div>`;
    }

    // The whole queue with the old queue panel's details; its buttons press that (hidden) panel's own buttons.
    function queueSectionHtml(jobs) {
        if (!jobs.length) return "";
        const n = (re) => jobs.filter((j) => re.test(String(j.status || "pending"))).length;
        const waiting = jobs.filter(isWaitingJob).length;
        const sum = [[n(/^(pending|preparing|generating)$/) - waiting, "running"], [waiting, "waiting"], [n(/^done$/), "done"], [n(/^(failed|error)$/), "failed"], [n(/^cancelled$/), "cancelled"]]
            .filter((x) => x[0]).map((x) => `${x[0]} ${x[1]}`).join(" · ");
        let body = "";
        if (G.queueOpen) {
            const btn = (act, j, label, tip) => `<button type="button" class="ah-b" data-ah-pod-act="job" data-job-act="${act}" data-job-id="${esc(j.job_id)}" title="${esc(tip)}">${esc(label)}</button>`;
            body = jobs.map((j, idx) => {
                const status = String(j.status || "pending");
                const running = status === "preparing" || status === "generating";
                const source = j.source === "experiment" ? "Experiment" : j.source === "ai" ? "AI" : j.source === "nano_banana" ? "Nano Banana" : "You";
                const p = j.params || {};
                const size = j.resolution || (p.width || p.height ? `${p.width || "?"}×${p.height || "?"}` : "");
                const vram = typeof window.jobVramEstimate === "function" ? window.jobVramEstimate(j) : 0;
                const count = Array.isArray(j.models) ? j.models.length : 0;
                const meta = [`${count} model${count === 1 ? "" : "s"}`, vram > 0 ? `~${vram} GB VRAM` : "", size, j.recipe_id ? `recipe: ${j.recipe_id}` : ""].filter(Boolean).join(" · ");
                const outs = Array.isArray(j.output_files) ? j.output_files.map((f) => baseName(f)).join(", ") : "";
                const acts = status === "pending" ? btn("cancel", j, "Cancel", "Cancel this job") + btn("remove", j, "Remove", "Remove from the queue") + (idx > 0 ? btn("up", j, "▲ Move up", "Move up") : "")
                    : running ? btn("cancel", j, "Cancel", "Cancel this job") : btn("remove", j, "Remove", "Remove from the list");
                return `<div class="ah-q-job ${esc(status)}"><div class="ah-q-head"><span>#${idx + 1} · ${esc(source)}</span><span class="ah-q-status">${esc(running && isWaitingJob(j) ? "pending" : status)}</span></div>` +
                    `<div class="ah-q-prompt">${esc(String(p.prompt || "").slice(0, 120) || "(no prompt)")}</div><div class="ah-q-meta">${esc(meta)}</div>` +
                    (j.error ? `<div class="ah-q-err">⚠ ${esc(j.error)}</div>` : "") + (outs ? `<div class="ah-q-meta">✓ ${esc(outs)}</div>` : "") +
                    (running && !isWaitingJob(j) ? `<div class="ah-bar live"><i style="width:${Number(j.progress_pct) || 0}%"></i></div>` : "") +
                    `<div class="ah-q-acts">${acts}</div></div>`;
            }).join("");
            const note = ($("queue-gpu-note") && $("queue-gpu-note").textContent) || "";
            const rc = $("queue-reclaim");
            body = `<div class="ah-q-list">${body}</div>` + (note ? `<div class="ah-q-meta">${esc(note)}</div>` : "") +
                `<label class="ah-q-reclaim"><input type="checkbox" data-ah-reclaim${!rc || rc.checked ? " checked" : ""}> Free pod disk space when a download needs room</label>` +
                `<div class="ah-q-acts"><button type="button" class="ah-b ah-outline" data-ah-pod-act="queue-cancel-all">Cancel all</button><button type="button" class="ah-b ah-outline" data-ah-pod-act="queue-clear">Clear finished</button></div>`;
        }
        return `<div class="ah-queue"><button type="button" class="ah-sec-head" data-ah-pod-act="toggle-queue" aria-expanded="${G.queueOpen}"><span class="ah-sec-title">Queue</span><span class="ah-sec-sum">${esc(sum)}</span><span class="ah-sec-chev">${G.queueOpen ? "▾" : "▸"}</span></button>${body}</div>`;
    }

    // Update the card in place (matching elements are kept and only their text / classes / widths change), so bars glide.
    function morphCardNodes(a, b) {
        const an = Array.from(a.childNodes);
        const bn = Array.from(b.childNodes);
        const n = Math.max(an.length, bn.length);
        for (let i = 0; i < n; i++) {
            const x = an[i], y = bn[i];
            if (!y) { a.removeChild(x); continue; }
            if (!x) { a.appendChild(y.cloneNode(true)); continue; }
            if (x.nodeType !== y.nodeType || x.nodeName !== y.nodeName) { a.replaceChild(y.cloneNode(true), x); continue; }
            if (x.nodeType !== 1) { if (x.nodeValue !== y.nodeValue) x.nodeValue = y.nodeValue; continue; }
            // the live preview's own load / error handlers set its display: a redraw must not undo that
            const keepStyle = x.classList.contains("ah-job-prev");
            for (const at of Array.from(x.attributes)) if (!y.hasAttribute(at.name) && !(keepStyle && at.name === "style")) x.removeAttribute(at.name);
            for (const at of Array.from(y.attributes)) if (x.getAttribute(at.name) !== at.value) x.setAttribute(at.name, at.value);
            morphCardNodes(x, y);
        }
    }
    function morphHtml(host, html) {
        const tpl = document.createElement("template");
        tpl.innerHTML = html;
        morphCardNodes(host, tpl.content);
    }

    function renderPodCard() {
        const host = $("ah-pod-card");
        if (!host) return;
        let st = S.podStatus || window.__lastPodStatus || { status: "offline" };
        if (st.session_id && st.session_id !== S.activeId) st = { status: "offline" };
        let status = String(st.status || "offline").toLowerCase();
        // "Starting the pod" is only for a session that has a running launch (harness 2026-12-22: it showed in a fresh session before Approve)
        const launchHere = S.lastLaunchSid === S.activeId || (S.queueJobs || []).some((j) => jobOwner(j) === S.activeId && JOB_LIVE.includes(String(j.status || "").toLowerCase()));
        if (!launchHere && (status === "creating" || status === "starting" || (status === "running" && !st.comfy_ready))) { st = { status: "offline" }; status = "offline"; }
        const provKey = st.provider || "runpod_pod";
        const P = providerProfile(provKey);
        const jobsAll = openJobs();
        // a job whose agent run already ended with an error is not "generating" any more (stale job record)
        const runDead = (j) => runEndedEarly(aliasRun(j.run_id));
        const activeJobs = jobsAll.filter((j) => (j.status === "preparing" || j.status === "generating") && !runDead(j));
        const pendingJobs = jobsAll.filter((j) => j.status === "pending" && !runDead(j));
        const queueBusy = activeJobs.length + pendingJobs.length > 0;
        if (st.estimated_cost != null && Number(st.estimated_cost) > 0) G.lastCost = Number(st.estimated_cost);

        const isOffline = status === "offline" || status === "terminated" || status === "idle";
        const isError = status === "error";
        const isStopping = status === "terminating";
        // A "preparing" job can still be waiting for the pod, and a Nano Banana job never uses it: only a pod job that is
        // really generating proves the pod is ready.
        const podWorking = activeJobs.some((j) => j.status === "generating" && j.source !== "nano_banana");
        const isReady = !isOffline && !isError && !isStopping && (status === "ready" || !!st.comfy_ready || podWorking || !!(openPod()?.t_ready));
        const isBooting = !isOffline && !isError && !isStopping && !isReady;
        const finished = G.queueDrained && !queueBusy;

        let dotCls = "ah-pod-dot";
        let title = "No pod running";
        let sub = "Nothing is billing · The agent starts one when you send a plan";
        if (isError) {
            dotCls += " err";
            title = "Pod problem";
            sub = st.error || "Check logs for details";
        } else if (isStopping) {
            dotCls += " boot";
            title = finished ? "Done · stopping the pod…" : "Stopping the pod…";
            sub = "The pod is being shut down · billing ends when it is gone";
        } else if (isOffline) {
            if (finished) {
                // A PARKED pod still bills a little storage (harness 2026-12-19: the card said
                // "Nothing is billing now" beside the "1 parked (<1¢/hr)" badge).
                const nParked = Number((S.parked && S.parked.count) || 0);
                title = nParked > 0 ? "Parked" : "Stopped";
                const billing = nParked > 0
                    ? `${nParked} pod${nParked === 1 ? "" : "s"} parked · storage only, ${fmtParkedRate(S.parked.hourly_storage_usd)}`
                    : "Nothing is billing now";
                sub = G.lastCost ? `${billing} · $${G.lastCost.toFixed(2)} spent on the last pod` : billing;
            }
        } else if (isBooting) {
            dotCls += " boot";
            const rows = startupRows(P, st);
            const cur = rows.find((r) => r.state !== "done");
            title = "Starting the pod";   // the checklist below shows which step it is on (no repeat in the title)
            sub = status === "creating" ? "Looking for a machine" : "The pod is setting up";
        } else if (isReady) {
            dotCls += " live";
            // the title is the state only; time, money and price are in the clock strip below
            if (finished && S.autoTerminate) {
                title = "Done · stopping the pod…";
                sub = "The pod stops by itself";
            } else if (finished) {
                title = "Done";
                sub = "The pod stays running";
            } else {
                title = activeJobs.length ? "Generating" : "Ready";
                sub = "Ready for generation";
            }
        }

        let bodyHtml = "";
        const runpod = provKey === "runpod_pod";
        const useTimeline = isBooting && runpod;
        const hasPod = isBooting || isReady || isStopping;
        if (hasPod || (isError && Number(st.billing_started_at) > 0)) bodyHtml += clockStripHtml(st);
        // While the pod shuts down its gauges only showed dashes, so they are left out (2026-12-18).
        if (isReady || (isBooting && status !== "creating")) {
            bodyHtml += gaugesHtml(st, P);
            scheduleUiStateLog();
            if (!S.gpu && S.gpuNote) bodyHtml += `<div class="ah-pod-hint">${esc(S.gpuNote)}</div>`;
        }
        if (isBooting || isStopping || isError) bodyHtml += stallHtml();
        const reopen = $("btn-stall-reopen");
        if (reopen && !reopen.hidden) bodyHtml += `<button type="button" class="ah-b ah-outline ah-stall-reopen" data-ah-pod-act="stall-actions">⚠ Stall actions</button>`;
        if (useTimeline) {
            bodyHtml += setupTimelineHtml(st);
        } else if (isBooting) {
            const rows = startupRows(P, st);
            const n = rows.length;
            const doneN = rows.filter((r) => r.state === "done").length;
            let curIdx = rows.findIndex((r) => r.state !== "done");
            if (curIdx < 0) curIdx = n - 1;
            const dlPct = G.boot && /downloading models/i.test(String(G.boot.stage || "")) ? (Number(G.boot.overall_percent) || 0) / 100 : 0;
            const pct = Math.min(98, Math.max(6, Math.round(((doneN + (rows[curIdx] && rows[curIdx].state === "active" ? (dlPct || 0.35) : 0)) / n) * 100)));
            bodyHtml += `<div class="ah-pod-prog">` +
                `<div class="ah-pod-prog-top"><span>Startup · step ${curIdx + 1} of ${n}</span></div>` +
                `<div class="ah-bar live"><i style="width:${pct}%"></i></div></div>`;
            bodyHtml += `<ol class="ah-pod-steps">` + rows.map((r, idx) => {
                const cls = r.state === "done" ? "done" : r.state === "failed" ? "fail" : (idx === curIdx || r.state === "active") ? "cur" : "pend";
                const mark = r.state === "done" ? "✓" : r.state === "failed" ? "✕" : cls === "cur" ? "›" : "";
                const msg = (r.state !== "off" && r.msg) ? `<span class="ah-pod-step-msg">${esc(r.msg)}</span>` : "";
                return `<li class="${cls}"><span class="ah-pod-step-mark">${mark}</span><span class="ah-pod-step-lbl">${esc(r.label)}</span>${msg}</li>`;
            }).join("") + `</ol>`;
            bodyHtml += downloadsHtml();
        } else if (isReady && runpod) {
            bodyHtml += setupTimelineHtml(st);
        }
        if (isReady) bodyHtml += downloadsHtml();   // models added for a later job
        if (hasPod && !isStopping) bodyHtml += currentJobHtml(st, P, activeJobs, pendingJobs, jobsAll, isReady, finished);
        bodyHtml += queueSectionHtml(jobsAll);
        if (isReady || isStopping) {
            // the billed clock above replaces "up N min" whenever billing start is known
            const chips = [];
            if (st.runtime_minutes != null && !(Number(st.billing_started_at) > 0)) chips.push(`up ${st.runtime_minutes} min`);
            const idleMin = Number(st.idle_minutes || 0);
            if (idleMin > 0) chips.push(`idle ${idleMin} min`);
            if (!P.preview) chips.push("no live preview on Serverless");
            if (chips.length) bodyHtml += `<div class="ah-pod-chips">${chips.map((c) => `<span class="ah-pod-chip">${esc(c)}</span>`).join("")}</div>`;
            bodyHtml += `<div class="ah-pod-autostop"><span>Stop the pod when the queue finishes</span>` +
                `<button type="button" id="ah-autostop-switch" class="ah-switch${S.autoTerminate ? " on" : ""}" role="switch" aria-checked="${S.autoTerminate ? "true" : "false"}" aria-label="Stop the pod when the queue finishes"><span></span></button></div>`;
        } else if (isOffline && finished) {
            bodyHtml += `<div class="ah-pod-hint">All images are saved. Start a new plan whenever you like — the agent starts a pod for it.</div>`;
        }

        // Surface stray pod alert if the legacy scanner detected any
        const strayCard = $("stray-pods-card");
        const strayRows = $("stray-pod-rows");
        let strayHtml = "";
        if (strayCard && !strayCard.hidden && strayRows && strayRows.children.length > 0) {
            strayHtml = `<div class="ah-stray-banner"><span>⚠ Other running pods detected on your account.</span><button type="button" class="ah-b ah-outline" id="ah-stray-stop-btn" style="min-height:30px;padding:0 12px;font-size:12px">Stop all stray</button></div>`;
        }

        // While the pod is still being searched for, the label is only the card being tried, so it is not shown.
        const searching = status === "creating" && !(Number(st.billing_started_at) > 0);
        const gpuHtml = (hasPod || (isError && Number(st.billing_started_at) > 0))
            ? gpuBlockHtml({ label: st.gpu_label, cloud: st.cloud_type, rate: st.cost_per_hr, provider: provKey, providerLabel: st.provider_label }, { live: true, searching })
            : "";

        const nextHtml =
            `<div class="ah-pod-top">` +
            `<span class="${dotCls}"></span>` +
            `<div class="ah-pod-titles"><span class="ah-pod-title">${esc(title)}</span><span class="ah-pod-sub">${esc(sub)}</span></div>` +
            `</div>` +
            gpuHtml +
            bodyHtml +
            strayHtml;
        if (host._lastHtml !== nextHtml) {
            const titleChanged = host._lastTitle !== undefined && host._lastTitle !== title;
            host._lastHtml = nextHtml;
            host._lastTitle = title;
            morphHtml(host, nextHtml);
            if (titleChanged) {
                host.classList.add("ah-pod-swap");
                clearTimeout(host._swapT);
                host._swapT = setTimeout(() => host.classList.remove("ah-pod-swap"), 300);
            }
        }
        const reclaim = host.querySelector("[data-ah-reclaim]"), reclaimSrc = $("queue-reclaim");
        if (reclaim && reclaimSrc) reclaim.checked = reclaimSrc.checked;
        // The empty Outputs panel says it better than an idle pod card. Anything live, an error or a warning keeps the card.
        host.classList.toggle("ah-idle-hide", isOffline && !queueBusy && !strayHtml && !(reopen && !reopen.hidden) && !!document.querySelector("#ah-outputs-timeline .ah-idle"));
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
    // What one image is doing RIGHT NOW, from the live feed G (the same events app.js receives).
    // (Pod card, result sheet, taskbar. The job cards use job.progress.) stage is a short name; text is the one detail line;
    // rate is "0.9 s/step · about 8 s left".
    function liveDetail(job) {
        const st = String((job && job.status) || "").toLowerCase();
        const say = (pct, stage, text, rate) => ({ pct, stage, text: text || stage, rate: rate || "" });
        if (st !== "preparing" && st !== "generating") return { pct: 0, stage: "", text: "", rate: "" };
        if (job.source === "nano_banana") {   // runs in the browser: no pod, no ComfyUI stages
            const msg = job.nb_message || (job.nb_stage ? _nbStageLabel(job.nb_stage) : "");
            return say(8, "Working", msg || (st === "preparing" ? "Getting ready" : "Generating with Nano Banana"));
        }
        if (st === "preparing") {
            if (!podIsReady()) return Object.assign(say(0, "Queued", "Waiting for the pod"), { waiting: true });
            return say(14, "Getting ready");
        }
        const f = feedFor(job);
        const phase = (Number(job.exec_finished_at) > 0 || (f && f.phase === "gallery")) ? "gallery" : (f ? f.phase : "");
        if (phase === "gallery") return say(99, "Saving to your gallery");
        if (phase === "save") return say(98, "Saving");
        if (phase === "decode") return say(96, "Decoding");
        if (phase === "render") {
            let rate = "";
            if (f.stepSecs.length && f.max > 0) {
                const avg = f.stepSecs.reduce((a, b) => a + b, 0) / f.stepSecs.length;
                const left = Math.max(0, f.max - f.step) * avg;
                rate = `${avg.toFixed(avg < 10 ? 2 : 1)} s/step${f.step < f.max ? ` · about ${fmtSecsShort(left)} left` : ""}`;
            }
            const pct = f.max > 0 ? Math.max(5, Math.min(95, Math.round((f.step / f.max) * 100))) : 12;
            return Object.assign(say(pct, "Rendering", f.max > 0 ? `Rendering, step ${f.step} of ${f.max}` : "", rate), { step: f.max > 0 ? `${f.step}/${f.max}` : "" });
        }
        if (phase === "load") return say(12, "Loading the model");
        // the page was reloaded mid-render: the pod has started, its next message says where it is
        if (Number(job.exec_started_at) > 0) return say(10, "Running on the pod");
        return say(8, "Sent, waiting to start");
    }

    function jobLiveDetail(job) {
        const d = liveDetail(job || { status: "generating" });
        return { pct: d.pct, text: d.text };
    }

    // [width, height] the job renders at (the planned canvas first), or null when nothing says.
    function jobRatio(job) {
        const p = job.params || {};
        const pairs = [[p.planned_width, p.planned_height], [p.width, p.height]];
        const m = String(job.resolution || "").match(/(\d+)\s*[x×]\s*(\d+)/i);
        if (m) pairs.push([m[1], m[2]]);
        const hit = pairs.find((x) => Number(x[0]) > 0 && Number(x[1]) > 0);
        return hit ? [Number(hit[0]), Number(hit[1])] : null;
    }

    // true = landscape.
    function jobAspect(job) {
        const r = jobRatio(job);
        if (r) return r[0] > r[1];
        // A video with no size of its own renders on the family's landscape render canvas (never portrait).
        return typeof isVideoJob === "function" && isVideoJob(job);
    }

    // Measured seconds per sampling step; 0 = unknown (then nothing is shown).
    function stepSecs(j) {
        const id = String(j.job_id || "");
        const p = PROG[id] || j.progress;
        const v = Number(j.step_s) || Number(p && p.state === "done" && p.step_s) || 0;
        return v > 0 ? v : 0;
    }
    function fmtStepSecs(v) {
        return `${Number(v.toFixed(v < 10 ? 2 : 1))} s per step`;
    }

    // The experiment ID of a job's file number i: the saved file's own, else the one reserved when the job was queued.
    function expIdFor(j, name, i) {
        const ids = (j.params && j.params.experiment_image_ids) || [];
        return String((name && S.expIds[name]) || (i === 0 && j._expId) || (Array.isArray(ids) && ids[i]) || "").toUpperCase();
    }

    // ------------------------------------------------------------------ job progress on the cards
    // The app computes it (job.progress and the "job_progress" event); the card only shows it and counts the seconds down.
    const PROG = {};         // job id -> newest progress snapshot seen
    const PROG_SHOWN = {};   // job id -> {attempt, pct}: the bar never goes back within one attempt
    const PROG_JOBS = {};    // job id -> the job object its card was drawn from
    const PROG_OPEN = {};    // job id -> true while its "All nodes" list is open (survives ticks and redraws)
    let progTimer = null;

    // A lower rev of the same attempt is old news (for example a queue refresh that was asked for before the last event).
    function acceptProgress(id, p) {
        if (!id || !p) return;
        const cur = PROG[id];
        if (cur && (p.attempt < cur.attempt || (p.attempt === cur.attempt && p.rev < cur.rev))) return;
        if (cur && p.attempt > cur.attempt) clog(`Job ${id} started again (attempt ${cur.attempt} -> ${p.attempt}); its progress bar starts over.`);
        PROG[id] = p;
    }

    // "About 45 s" / "About 2 min" / "About 1 h 5 min"; "" when unknown.
    function fmtAbout(secs) {
        if (secs == null || !isFinite(secs)) return "";
        const s = Math.round(secs);
        if (s < 60) return `About ${Math.max(1, s)} s`;
        const m = Math.round(s / 60);
        if (m < 60) return `About ${m} min`;
        return `About ${Math.floor(m / 60)} h` + (m % 60 ? ` ${m % 60} min` : "");
    }

    // Seconds left now: the snapshot's figure minus its age on the backend's clock (only while it is counting).
    function liveLeft(etaS, asOf, ticking) {
        if (etaS == null) return null;
        const age = ticking ? Math.max(0, serverNow(S.podStatus) - Number(asOf || 0)) : 0;
        return Math.max(0, Number(etaS) - age);
    }

    function fmtLeft(secs) {
        return secs == null ? "Estimating..." : secs < 1 ? "Almost done" : `${fmtAbout(secs)} left`;
    }

    // Everything one card's progress block shows right now (null = nothing to show).
    function progView(job) {
        const id = String(job.job_id || "");
        if (id) { PROG_JOBS[id] = job; acceptProgress(id, job.progress); }
        const p = PROG[id];
        const st = String(job.status || "").toLowerCase();
        const busy = st === "generating" || (st === "preparing" && !isWaitingJob(job));
        const note = job.source === "nano_banana" && busy ? String(job.nb_message || (job.nb_stage ? _nbStageLabel(job.nb_stage) : "")) : "";
        if (!p || p.state === "failed" || p.state === "cancelled") {
            // nothing known: the plain old text with a moving bar, and no invented numbers
            return busy ? { id, what: note || liveDetail(job).text, right: "", pct: null, idle: false, stages: [], now: "", node: null, nodes: [], note: "" } : null;
        }
        const running = p.state === "running";
        if (running) runProgTicker();
        const stages = (Array.isArray(p.stages) ? p.stages : []).map((s) => ({
            key: String(s.key), label: String(s.label || s.key), state: s.state === "done" || s.state === "active" || s.state === "part" ? s.state : "todo",
            done: s.done, total: s.total, unit: String(s.unit || ""), secs: s.secs, est: s.est_s,
        }));
        const active = stages[p.stage] || null;
        const left = liveLeft(p.eta_s, p.as_of, running);
        const what = p.state === "waiting" ? (left == null ? "Estimating..." : `${fmtAbout(left)} once it starts`)
            : running ? fmtLeft(left) : "Almost done";
        // the bar glides between snapshots at the pace the time left implies, never past the end of the active stage
        let pct = Number(p.pct) || 0;
        if (running && Number(p.eta_s) > 0) {
            const age = Number(p.eta_s) - left;
            pct = Math.min(pct + (100 - pct) * (age / Number(p.eta_s)), Math.max(pct, Number(p.pct_cap) || 0));
        }
        if (p.state === "done") pct = 100;
        const was = PROG_SHOWN[id];
        if (was && was.attempt === p.attempt) pct = Math.max(pct, was.pct);
        PROG_SHOWN[id] = { attempt: p.attempt, pct };
        // not started: words only, no empty bars
        const idle = p.state === "waiting" && !(pct > 0);
        pct = Math.min(100, pct);
        // the numbers of the stage that is running now; no counter = no numbers
        const sampling = running && !!active && active.key === "sample";
        let count = active && active.done != null && Number(active.total) > 0 ? [Number(active.done), Number(active.total)] : null;
        if (!count && sampling && p.step != null && Number(p.steps) > 0) count = [Number(p.step), Number(p.steps)];
        if (active) active.fill = count ? Math.max(0, Math.min(100, (100 * count[0]) / count[1])) : null;
        let nums = "";
        if (running && active) {
            if (sampling) {
                nums = [p.passes > 1 ? `pass ${p.pass} of ${p.passes}` : "", count ? `step ${count[0]} of ${count[1]}` : ""].filter(Boolean).join(", ");
                if (nums) nums = nums.charAt(0).toUpperCase() + nums.slice(1);
            } else if (count) nums = `${count[0]} of ${count[1]}` + (active.unit === "frames" ? " frames written" : "");
        }
        const rate = sampling && Number(p.step_s) > 0 ? fmtStepSecs(Number(p.step_s)) : "";
        const now = [active ? active.label : running ? "Working" : "", nums, rate].filter(Boolean).join(" · ");
        const nodes = (Array.isArray(p.nodes) ? p.nodes : []).filter(Boolean);
        const node = running && p.node ? p.node : null;
        // no empty lines near the end: say what is true instead of leaving a blank gap (the card keeps its height)
        const shownStages = idle ? [] : stages;
        const allNodesDone = nodes.length > 0 && nodes.every((n) => n.state === "done" || n.state === "cached");
        let nodeText = nodeLine(node, p);
        if (nodeText === "" && allNodesDone) nodeText = "All nodes finished";
        else if (nodeText === "" && !running) nodeText = null;
        const nowText = now || (shownStages.length ? (p.state === "waiting" ? "Waiting" : "Finishing up") : "");
        const nodeTotal = Math.max(nodes.length, Number(p.node_n) || 0);
        return { id, what, right: idle ? "" : `${Math.floor(pct)}%`, pct, idle, stages: shownStages, now: nowText, node: nodeText, nodes: idle ? [] : nodes, nodeTotal, note };
    }

    // "node title (class)"; the class alone when it has no title of its own.
    function nodeName(n) {
        const cls = String(n.cls || ""), title = String(n.title || "");
        return title && title !== cls ? (cls ? `${title} (${cls})` : title) : cls || `Node ${n.id}`;
    }

    // "KSampler · node 7 of 12"; null = this job reports no running node (no line at all).
    function nodeLine(node, p) {
        if (!node) return Array.isArray(p.nodes) && p.nodes.length ? "" : null;
        const all = Number(p.node_n) || 0;
        const at = all && p.node_i != null ? `node ${Math.min(all, Number(p.node_i) + 1)} of ${all}` : "";
        return [nodeName(node), at].filter(Boolean).join(" · ");
    }

    function fmtNodeSecs(v) {
        if (v == null || !isFinite(v)) return "";
        const s = Number(v);
        if (s < 59.5) return `${s.toFixed(s < 10 ? 1 : 0)} s`;
        const r = Math.round(s);
        return `${Math.floor(r / 60)} min ${r % 60} s`;
    }

    const NODE_WORD = { todo: "Waiting", active: "Running", done: "Done", cached: "Reused" };
    const nodeState = (n) => (NODE_WORD[n.state] ? n.state : "todo");
    const nodeStateText = (n) => [NODE_WORD[nodeState(n)], nodeState(n) === "done" ? fmtNodeSecs(n.secs) : ""].filter(Boolean).join(" · ");
    const nodesKey = (v) => v.nodes.map((n) => `${n.id}:${n.stage}:${n.cls}:${n.title}`).join("|");

    // Every node in run order, grouped under its stage.
    function nodeListHtml(v) {
        const groups = new Map();
        v.nodes.forEach((n, i) => {
            const k = String(n.stage || "");
            if (!groups.has(k)) groups.set(k, []);
            groups.get(k).push([n, i]);
        });
        return Array.from(groups, ([key, list]) => {
            const st = v.stages.find((s) => s.key === key);
            return `<li class="ah-prog-group">${esc(st ? st.label : "Other")}</li>` + list.map(([n, i]) =>
                `<li class="ah-prog-n ${nodeState(n)}" data-n="${i}"><span class="ah-prog-n-name" title="${esc(nodeName(n))}">${esc(nodeName(n))}</span><span class="ah-prog-n-st">${esc(nodeStateText(n))}</span></li>`).join("");
        }).join("");
    }

    const SEG_WORD = { todo: "not started", active: "now", done: "done", part: "partly done" };
    const segWord = (s) => (s.state === "part" && s.key === "load" ? "partly loaded" : SEG_WORD[s.state]);
    // The stage name is not in the line itself: it is on hover (and read aloud), with the state and the time.
    function segTip(s) {
        const time = s.state === "done" && s.secs != null ? `took ${fmtNodeSecs(s.secs)}`
            : s.state !== "done" && Number(s.est) > 0 ? `estimated ${fmtAbout(Number(s.est)).replace(/^About/, "about")}` : "";
        return [`${s.label}: ${segWord(s)}`, time].filter(Boolean).join(", ");
    }
    const segClass = (s) => `ah-seg ${s.state}${s.state === "active" && s.fill == null ? " unknown" : ""}`;
    const segFill = (s) => (s.state === "active" && s.fill != null ? `${s.fill.toFixed(1)}%` : "0%");

    // The parts a block is made of; texts and widths change in place while this stays the same.
    function progShape(v) {
        return v ? `${v.idle ? "w" : v.pct == null ? "u" : "k"}|${v.stages.map((s) => s.key).join(",")}|${v.note ? 1 : 0}|${v.node == null ? 0 : 1}|${v.nodes.length ? 1 : 0}` : "";
    }

    function progInnerHtml(v) {
        if (!v) return "";
        const bar = v.idle ? "" : v.pct == null
            ? `<div class="ah-bar live ah-prog-unknown" role="progressbar" aria-label="Overall progress"><i></i></div>`
            : `<div class="ah-bar live" role="progressbar" aria-label="Overall progress" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(v.pct)}"><i style="width:${v.pct.toFixed(1)}%"></i></div>`;
        const segs = v.stages.map((s) =>
            `<span class="${segClass(s)}" role="listitem" title="${esc(segTip(s))}" aria-label="${esc(segTip(s))}"><i style="width:${segFill(s)}"></i></span>`).join("");
        const open = !!PROG_OPEN[v.id], lid = `ah-nodes-${v.id}`;
        const all = v.nodes.length
            ? `<button type="button" class="ah-prog-nodes-btn" data-ah-nodes="${esc(v.id)}" aria-expanded="${open}" aria-controls="${esc(lid)}"><span>All nodes (${v.nodeTotal})</span>${PS_CHEV}</button>` +
              `<div class="ah-prog-nodes-wrap${open ? " open" : ""}" id="${esc(lid)}"><div class="ah-prog-nodes-clip"><ul class="ah-prog-nodes" data-key="${esc(nodesKey(v))}">${nodeListHtml(v)}</ul></div></div>`
            : "";
        return `<div class="ah-prog-line"><span class="ah-prog-what" title="${esc(v.what)}">${esc(v.what)}</span><span class="ah-prog-pct">${esc(v.right)}</span></div>` +
            bar +
            (segs ? `<div class="ah-prog-stages" role="list" style="--n:${v.stages.length}">${segs}</div><div class="ah-prog-now">${esc(v.now)}</div>` : "") +
            (v.node == null ? "" : `<div class="ah-prog-node" title="${esc(v.node)}">${esc(v.node)}</div>`) +
            all +
            (v.note ? `<div class="ah-prog-note">${esc(v.note)}</div>` : "");
    }

    // The one builder both redraw paths use: the full redraw takes the HTML, the in-place patch and the ticker call syncProg.
    function progBlockHtml(job) {
        const v = progView(job);
        return `<div class="ah-out-progress" data-ah-prog="${esc(job.job_id || "")}" data-ah-shape="${esc(progShape(v))}">${progInnerHtml(v)}</div>`;
    }

    function syncProg(el, job) {
        const v = progView(job);
        const shape = progShape(v);
        if (el.dataset.ahShape !== shape) { el.dataset.ahShape = shape; el.innerHTML = progInnerHtml(v); return; }
        if (!v) return;
        const put = (sel, text, title) => {
            const n = el.querySelector(sel);
            if (!n) return;
            if (n.textContent !== text) n.textContent = text;
            if (title != null && n.title !== title) n.title = title;
        };
        put(".ah-prog-what", v.what, v.what);
        put(".ah-prog-pct", v.right);
        put(".ah-prog-now", v.now);
        put(".ah-prog-note", v.note);
        put(".ah-prog-nodes-btn > span", `All nodes (${v.nodeTotal})`);
        if (v.pct != null) {
            const bar = el.querySelector(".ah-bar");
            const fill = bar && bar.firstElementChild;
            const w = `${v.pct.toFixed(1)}%`;
            if (fill && fill.style.width !== w) { fill.style.width = w; bar.setAttribute("aria-valuenow", String(Math.round(v.pct))); }
        }
        put(".ah-prog-node", v.node || "", v.node || "");
        el.querySelectorAll(".ah-seg").forEach((n, i) => {
            const s = v.stages[i];
            const cls = segClass(s), tip = segTip(s), w = segFill(s);
            if (n.className !== cls) n.className = cls;
            if (n.title !== tip) { n.title = tip; n.setAttribute("aria-label", tip); }
            const fill = n.firstElementChild;
            if (fill && fill.style.width !== w) fill.style.width = w;
        });
        const list = el.querySelector(".ah-prog-nodes");
        if (!list) return;
        const key = nodesKey(v);
        if (list.dataset.key !== key) { list.dataset.key = key; list.innerHTML = nodeListHtml(v); return; }
        list.querySelectorAll(".ah-prog-n").forEach((li) => {
            const n = v.nodes[Number(li.dataset.n)];
            const cls = `ah-prog-n ${nodeState(n)}`, text = nodeStateText(n);
            if (li.className !== cls) li.className = cls;
            if (li.lastElementChild.textContent !== text) li.lastElementChild.textContent = text;
        });
    }

    // Repaint the cards on screen (text and widths only). `onlyId` = one job; otherwise every job that is running.
    function paintProg(onlyId) {
        let running = false;
        document.querySelectorAll("#ah-outputs-timeline .ah-out-progress[data-ah-prog]").forEach((el) => {
            const id = el.dataset.ahProg;
            const job = PROG_JOBS[id];
            const p = PROG[id];
            const live = !!p && p.state === "running";
            if (live) running = true;
            if (job && (onlyId ? id === onlyId : live)) syncProg(el, job);
        });
        return running;
    }

    // ---- whole-plan time left: one line on the plan card in the chat (display only, 2026-12-31) ------------------
    const RUNEST = {};      // run id -> the newest answer from /api/estimates/run or a run_estimate event (null = asked, none yet)
    const RUNEST_REQ = {};  // run id -> { busy, again }

    function acceptRunEstimate(d) {
        const id = String((d && d.run_id) || "");
        if (!id || !d.state) return;
        const old = RUNEST[id];
        if (old && d.as_of != null && Number(d.as_of) < Number(old.as_of || 0)) return;   // an older answer never replaces a newer one
        RUNEST[id] = d;
        if (!old || old.state !== d.state) clog(`Plan time for run ${id}: state is now "${d.state}", seconds left ${d.eta_s == null ? "unknown" : d.eta_s}.`);
        if (paintRunEst()) runProgTicker();
    }

    async function fetchRunEstimate(id) {
        const req = RUNEST_REQ[id] || (RUNEST_REQ[id] = { busy: false, again: false });
        if (req.busy) { req.again = true; return; }
        req.busy = true;
        if (!(id in RUNEST)) RUNEST[id] = null;
        try {
            acceptRunEstimate(await apiJson(`/api/estimates/run/${encodeURIComponent(id)}`));
        } catch (e) {
            if (!req.failed) clog(`Could not get the plan time for run ${id}, so no time line is shown: ${e && e.message || e}`, "warn");
            req.failed = true;
        }
        req.busy = false;
        if (req.again) { req.again = false; fetchRunEstimate(id); }
    }

    // "" = no line at all.
    function runEstText(d) {
        if (d.state === "needs_approval") return d.eta_s == null ? "Waiting for you" : `Waiting for you, ${fmtAbout(d.eta_s).replace(/^About/, "about")} once approved`;
        if (d.state === "running") return fmtLeft(liveLeft(d.eta_s, d.as_of, !!d.ticking));
        return "";
    }

    // A "waiting" or standing-still figure is out of date once a job of that run is generating: ask again (at most every 5 s).
    function runEstStale(id, d) {
        if (!d || !(d.state === "needs_approval" || (d.state === "running" && !d.ticking))) return false;
        if (!S.queueJobs.some((j) => aliasRun(j.run_id) === id && String(j.status || "").toLowerCase() === "generating")) return false;
        const req = RUNEST_REQ[id] || (RUNEST_REQ[id] = { busy: false, again: false });
        if (!req.busy && Date.now() - (req.staleAt || 0) > 5000) { req.staleAt = Date.now(); fetchRunEstimate(id); }
        return true;
    }

    // Writes the line on every plan card (After Hours plan sheet, or the classic plan card). true = a time is counting down.
    function paintRunEst() {
        let counting = false;
        document.querySelectorAll("#assistant-messages .ah-plan-sheet, #assistant-messages .plan-card, #chat-gen-list .plan-card").forEach((el) => {
            const sheet = el.classList.contains("ah-plan-sheet");
            const id = aliasRun((sheet ? el.dataset.run : el._runId || el.dataset.runId) || "");
            // not needed: a sheet that already shows how the plan ended, or the hidden classic card behind the sheet
            const skip = sheet ? /^(finished|failed|denied)$/.test(el.dataset.state || "") : AH.isOn();
            if (id && !skip && !(id in RUNEST)) fetchRunEstimate(id);
            const d = id && !skip ? RUNEST[id] : null;
            // stale: never keep the old "waiting" or frozen figure on screen while the run is generating
            const text = d && !runEstStale(id, d) ? runEstText(d) : "";
            let line = el.querySelector(".ah-run-eta");
            if (!text) { if (line) line.remove(); return; }
            if (d.state === "running" && d.ticking && liveLeft(d.eta_s, d.as_of, true) >= 1) counting = true;
            if (!line) {
                const head = el.querySelector(sheet ? ".ah-ps-head" : ".action-title");
                if (!head) return;
                line = document.createElement("div");
                line.className = "ah-run-eta";
                line.textContent = text;
                head.after(line);
            }
            line.classList.toggle("wait", d.state === "needs_approval");
            // change the text in place: replacing the node every second would wake the chat watchers and re-save the session
            if (line.firstChild && line.firstChild.data !== text) line.firstChild.data = text;
        });
        return counting;
    }

    // Everything that ticks each second; false = nothing left to count.
    function tickTimes() {
        const cards = paintProg("");
        const plans = paintRunEst();
        return cards || plans;
    }

    // One shared 1-second timer; it stops itself when nothing is running or the page is hidden.
    function runProgTicker() {
        if (progTimer || document.hidden) return;
        progTimer = setInterval(() => {
            if (!document.hidden && tickTimes()) return;
            clearInterval(progTimer);
            progTimer = null;
        }, 1000);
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

    // Video or picture, a thumbnail is always a still <img>: /api/outputs/thumb returns a JPEG first frame for
    // .mp4/.webm, so no video file is loaded just to show one. draggable="false" on a video's still keeps it
    // undraggable, and a still that cannot be made hides itself instead of showing a broken-image icon.
    function isVideoThumb(u) {
        const m = /[?&]date=[^&]*&name=([^&]*)/.exec(String(u || ""));
        if (!m) return false;
        let nm = m[1];
        try { nm = decodeURIComponent(m[1]); } catch (_) { /* keep raw */ }
        return /\.(mp4|webm)$/i.test(nm);
    }

    // Session-rail thumbnails.
    function railThumbHtml(u, cls) {
        const vid = isVideoThumb(u) ? ` draggable="false" onerror="this.style.visibility='hidden'"` : "";
        return `<img class="${cls}" src="${esc(u)}" alt="" loading="lazy"${vid}>`;
    }

    // Plan-card thumbnails.
    function planThumbHtml(u) {
        const vid = isVideoThumb(u) ? ` draggable="false"` : "";
        return `<img src="${esc(u)}" alt="" loading="lazy"${vid} onerror="this.style.visibility='hidden'">`;
    }

    // A finished card whose picture failed tries again after 10, 30, 60 and 120 seconds, then stops (the file may
    // simply not have arrived yet). One timer per picture; a removed card gets no new one; a rebuilt card starts afresh.
    const PIC_RETRY_MS = [10000, 30000, 60000, 120000];
    function retryPicture(img) {
        const n = img.__tries || 0;
        if (img.__retryT || n >= PIC_RETRY_MS.length || !img.isConnected || img.dataset.live === "1") return;
        if (!img.__src) {
            img.__src = img.dataset.ahSrc || img.getAttribute("src");
            img.addEventListener("load", () => {
                clearTimeout(img.__retryT);
                img.__retryT = 0;
                img.classList.add("loaded");
                const ph = img.previousElementSibling;
                if (ph) { ph.classList.remove("missing"); ph.textContent = "Loading\u2026"; }
            });
        }
        img.__retryT = setTimeout(() => {
            img.__retryT = 0;
            if (!img.isConnected) return;
            img.__tries = n + 1;
            img.dataset.fbTried = "";   // a picture tries its full file again too
            img.style.display = "";     // film tiles hide a failed picture
            img.src = img.__src + (img.__src.indexOf("?") < 0 ? "?" : "&") + "r=" + Date.now();
        }, PIC_RETRY_MS[n]);
    }
    AH.retryPicture = retryPicture;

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
            // notes-file edit cards and other non-plan proposals are not plans: no plan sheet for them
            if (pc.classList.contains("edit-card")) return;
            if (!pc.dataset.runId && !pc.dataset.approvalId && !pc.querySelector(".plan-list")) return;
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
            // a plan waiting for approval belongs to the session that was open when it appeared
            const akey = "card:" + (pc.dataset.approvalId || pc.dataset.runId || (pc.querySelector(".action-title") || {}).textContent || "plan");
            if (!S.owner[akey]) S.owner[akey] = S.activeId;
            if (S.owner[akey] !== S.activeId) return;
            pending.push({ pc, approveBtn, denyBtn });
        });
        return pending;
    }

    // Everything THIS session owns: live queue jobs, saved output records, and finished images shown by the classic panel.
    function pseudoJobFromRecord(r) {
        const u = buildOutputUrls(r.name || "", r.date, r.ts);
        const done = !!r.name && r.status !== "failed";
        return {
            job_id: r.job_id || r.k,
            status: done ? "done" : "failed",
            error: r.error || "This image did not finish — the app was closed before it was done.",
            params: Object.assign({}, r.p || {}),
            models: r.models || [],
            output_files: r.name ? [r.name] : [],
            date: r.date,
            run_id: aliasRun(r.run_id),
            _podK: r.pod_k || "",
            source: r.source,
            created_at: r.ts,
            started_at: r.ts,
            finished_at: Number(r.fin) || 0,   // dur is generation time only; no stored finish time = none shown
            exec_secs: r.gen ? r.dur : 0,   // records saved before 2026-12-30 held queue + setup time: show none
            _tm: r.tm || null,
            step_s: Number(r.step_s) || 0,
            _thumbUrl: r.name ? u.thumbUrl : "",
            _fullUrl: r.name ? u.fullUrl : "",
            _stored: true,
            _expId: r.exp_id || "",
            _carried: !!r.carried,
        };
    }

    function collectTimelineGroups() {
        const sid = S.activeId;
        const jobs = (S.queueJobs || []).filter((j) => jobOwner(j) === sid && !S.pendingDelete[outName(j)] && !S.deleted.has(outName(j)) && !(S.dropJobs && S.dropJobs.has(j.job_id)))
            .map((j) => Object.assign({}, j, { _podK: S.jobPod[j.job_id] || "", run_id: aliasRun(j.run_id) }));
        const liveIds = new Set(jobs.map((j) => j.job_id));
        const names = new Set();
        for (const j of jobs) for (const f of (j.output_files || [])) names.add(baseName(f));
        // Images already listed from this session's saved records must not be listed again from the chat
        // (seen live 2026-12-18: every image showed twice, under "Plan 1" and again under "Current plan").
        const storedNames = new Set();
        for (const r of S.outputs) if (r.name && !(r.job_id && liveIds.has(r.job_id))) storedNames.add(r.name);

        const domImages = [];
        document.querySelectorAll("#chat-gen-list .msg-image, #assistant-messages .msg-image").forEach((card) => {
            const img = card.querySelector("img, video");
            const src = img ? img.getAttribute("src") : "";
            const base = baseName(img ? (img.getAttribute("alt") || img.getAttribute("title") || "") : "");
            if (!base || names.has(base) || storedNames.has(base) || S.owner["img:" + base] !== sid || S.pendingDelete[base] || S.deleted.has(base)) return;
            const parsed = buildOutputUrls(src || base);
            const titleText = (card.querySelector(".msg-image-caption span") || {}).textContent || base;
            const target = jobs.find((j) => {
                const st = String(j.status || "").toLowerCase();
                return (st === "generating" || st === "done") && !(j.output_files && j.output_files.length) && !j._thumbUrl;
            });
            if (target) {
                target.status = "done";
                target.output_files = [base];
                target._thumbUrl = src || parsed.thumbUrl;
                target._fullUrl = parsed.fullUrl || src;
            } else {
                const lastPod = openPod() || S.pods[S.pods.length - 1] || null;
                domImages.push({
                    _podK: lastPod ? lastPod.k : "",
                    job_id: "dom_" + base, status: "done", params: { post_title: titleText }, output_files: [base],
                    _thumbUrl: src || parsed.thumbUrl, _fullUrl: parsed.fullUrl || src, models: [],
                });
            }
            names.add(base);
        });

        const stored = [];
        for (const r of S.outputs) {
            if (r.job_id && liveIds.has(r.job_id)) continue;
            if (S.dropJobs && r.job_id && S.dropJobs.has(r.job_id)) continue;
            if (r.name && (names.has(r.name) || S.pendingDelete[r.name] || S.deleted.has(r.name))) continue;
            stored.push(pseudoJobFromRecord(r));
        }
        stored.sort((a, b) => (a.created_at || 0) - (b.created_at || 0));

        // One entry per finished output file: the same still / clip must never be listed twice (seen on a re-render).
        const claimedFiles = new Map();
        const dedupedJobs = [];
        for (const j of jobs) {
            const files = (j.output_files || []).map((f) => baseName(f)).filter(Boolean);
            const st = String(j.status || "").toLowerCase();
            if (st === "done" && files.length && files.every((f) => claimedFiles.has(f))) {
                const dupKey = j.job_id + "|" + files.join(",");
                S._dupLogged = S._dupLogged || new Set();
                if (!S._dupLogged.has(dupKey)) { S._dupLogged.add(dupKey); clog(`Output ${files.join(", ")} was already listed by job ${claimedFiles.get(files[0])}; job ${j.job_id} is not listed a second time.`); }
                continue;
            }
            if (st === "done") for (const f of files) if (!claimedFiles.has(f)) claimedFiles.set(f, j.job_id);
            dedupedJobs.push(j);
        }
        const allJobs = stored.concat(dedupedJobs, domImages);
        // TIMELINE: images without a pod first (older work), then each pod card (oldest first) with ITS images beneath it.
        const podOrder = S.pods.slice().sort((a, b) => (a.ts || 0) - (b.ts || 0));
        const known = new Set(podOrder.map((p) => p.k));
        const sections = [{ pod: null, jobs: [] }].concat(podOrder.map((p) => ({ pod: p, jobs: [] })));
        for (const j of allJobs) {
            const idx = j._podK && known.has(j._podK) ? 1 + podOrder.findIndex((p) => p.k === j._podK) : 0;
            sections[idx].jobs.push(j);
        }
        const groups = [];
        for (const sec of sections) {
            sec.groups = [];
            const byRun = new Map();
            for (const j of sec.jobs) {
                const rk = j.run_id || "current";
                if (!byRun.has(rk)) {
                    const g = { key: rk, jobs: [] };
                    byRun.set(rk, g);
                    sec.groups.push(g);
                    groups.push(g);
                }
                byRun.get(rk).jobs.push(j);
            }
        }
        return { allJobs, groups, sections };
    }

    function outName(j) {
        const f = j && j.output_files && j.output_files[0];
        return f ? baseName(f) : "";
    }

    // A long video that is still rendering: "Piece N of M rendering" plus one playable chip per piece already saved.
    // Defensive: no piece info (a short clip, an image, an old event) shows nothing at all.
    function piecesHtml(j, live) {
        try {
            const rec = piecesFor(j && j.prompt_id);
            if (!rec || !Array.isArray(rec.items) || !rec.items.length) return "";
            const done = rec.items.length;
            const total = Number(rec.total) || 0;
            const status = live
                ? (total && done >= total ? `All ${total} pieces rendered - joining` : `Piece ${done + 1} of ${total || "?"} rendering`)
                : `${done} piece${done === 1 ? "" : "s"} saved`;
            const chips = rec.items.map((it) => {
                const nm = String(it.name || "");
                const u = buildOutputUrls(nm, it.date, Date.now()).fullUrl;
                if (!u) return "";
                return `<button type="button" class="ah-b" data-ah-play-piece="${esc(u)}" data-piece-name="${esc(nm)}" title="Play piece ${esc(it.index)} (${esc(nm)})">&#9654; Piece ${esc(it.index)}</button>`;
            }).join("");
            return `<span class="ah-out-detail-txt">${esc(status)}</span><div class="ah-out-actions" style="flex-wrap:wrap">${chips}</div>`;
        } catch (e) {
            return "";
        }
    }

    // Plays one saved long-video piece straight from its file in a simple overlay (the gallery folds pieces into one entry,
    // so the gallery viewer cannot be asked for a single piece).
    function playPieceOverlay(url, name) {
        try {
            if (!url) return;
            const old = document.getElementById("ah-piece-overlay");
            if (old) old.remove();
            const ov = document.createElement("div");
            ov.id = "ah-piece-overlay";
            ov.style.cssText = "position:fixed;inset:0;z-index:9999;background:rgba(0,0,0,.82);display:flex;align-items:center;justify-content:center;flex-direction:column;gap:10px";
            const v = document.createElement("video");
            v.src = url; v.controls = true; v.autoplay = true; v.playsInline = true;
            v.style.cssText = "max-width:90vw;max-height:82vh;border-radius:12px";
            const cap = document.createElement("div");
            cap.textContent = name + "  (click outside the video or press Esc to close)";
            cap.style.cssText = "color:#ddd;font-size:12px";
            ov.appendChild(v); ov.appendChild(cap);
            const close = () => { try { v.pause(); } catch (e) { /* ignore */ } ov.remove(); document.removeEventListener("keydown", onKey, true); };
            const onKey = (ev) => { if (ev.key === "Escape") close(); };
            ov.addEventListener("click", (ev) => { if (ev.target !== v) close(); });
            document.addEventListener("keydown", onKey, true);
            document.body.appendChild(ov);
            clog(`Playing long-video piece ${name} from ${url}.`);
        } catch (e) {
            clog("Could not play the piece: " + (e && e.message || e), "warn");
        }
    }

    function jobTexts(j) {
        const st = String(j.status || "pending").toLowerCase();
        const isWaiting = isWaitingJob(j);
        const isRunning = st === "generating";
        const isLoading = st === "preparing" && !isWaiting;
        const isFailed = st === "failed" || st === "error";
        const isDone = st === "done";
        const p = j.params || {};
        const live = liveDetail(j);
        const secs = genSecs(j);
        const dur = secs ? fmtStatDur(secs) : "";
        // NO REPETITION: every card says its status once, as the pill beside the title (2026-12-31).
        // The line below the title is only for a reason: why it failed, or what it is waiting for.
        const badge = isWaiting ? "Queued" : isLoading ? "Getting ready" : isRunning ? "Generating" : isDone ? "✓ Saved"
            : isFailed ? "Failed" : st === "cancelled" ? "Cancelled" : "";
        const stateText = isFailed ? (j.error || "Generation failed")
            : (isWaiting && st === "preparing") ? live.text
            : "";
        return { st, isWaiting, isRunning, isLoading, isFailed, isDone, live, dur, badge, stateText, p };
    }

    function patchStandardTimelineInPlace(container, groups) {
        let ok = true;
        groups.forEach((g, gi) => {
            g.jobs.forEach((j, ji) => {
                const key = j.job_id || `${gi}_${ji}`;
                const card = Array.from(container.querySelectorAll(".ah-out-card[data-job-key]")).find((el) => el.getAttribute("data-job-key") === String(key));
                if (!card) { ok = false; return; }
                const t = jobTexts(j);
                if (j.source === "nano_banana" && (t.isRunning || t.isLoading) && j.nb_job_id && String(j.nb_backend || "").toLowerCase() === "webview2" && !card.querySelector("[data-ah-nb-view]")) {
                    ok = false;
                    return;
                }
                const badgeEl = card.querySelector(".ah-out-badge");
                if (badgeEl && badgeEl.textContent !== t.badge) badgeEl.textContent = t.badge;
                const factsEl = card.querySelector(".ah-out-facts");
                if (factsEl) { const f = cardFactsHtml(j, t); if (factsEl.innerHTML !== f) factsEl.innerHTML = f; }
                const stateEl = card.querySelector(".ah-out-state");
                if (stateEl && stateEl.textContent !== t.stateText) stateEl.textContent = t.stateText;
                const durEl = card.querySelector(".ah-out-vid-dur");
                const clip = clipLength(j);
                if (durEl && clip && durEl.textContent !== clip) durEl.textContent = clip;
                const progEl = card.querySelector(".ah-out-progress");
                if (progEl && (t.isRunning || t.isLoading || t.isWaiting)) syncProg(progEl, j);
                const liveUrl = (t.isRunning && j.prompt_id && providerProfile((S.podStatus || {}).provider).preview)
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

    function planApprovalHtml(pendingPlans) {
        return pendingPlans.map(({ pc, approveBtn, denyBtn }, idx) => {
            const titleText = (pc.querySelector(".action-title") || {}).textContent || "Proposed plan";
            const stepItems = Array.from(pc.querySelectorAll(".plan-list li")).slice(0, 6).map((li) => `<div>• ${esc((li.textContent || "").trim().slice(0, 140))}</div>`).join("");
            pc.dataset.ahPlanIdx = String(idx);
            return `<div class="ah-gs ah-plan-approval">` +
                `<div class="ah-plan-approval-head">${esc(titleText)}</div>` +
                (stepItems ? `<div class="ah-plan-approval-steps">${stepItems}</div>` : "") +
                `<div class="ah-plan-approval-btns">` +
                (approveBtn ? `<button type="button" class="ah-b ah-accent" data-ah-plan-approve="${idx}">Approve Plan</button>` : "") +
                (denyBtn ? `<button type="button" class="ah-b ah-outline" data-ah-plan-deny="${idx}">Deny</button>` : "") +
                `</div></div>`;
        }).join("");
    }

    function _nbList() {
        if (!Array.isArray(S.nbCards)) S.nbCards = [];
        return S.nbCards;
    }

    function _nbSyncSession() {
        const ses = currentSessionObj();
        if (ses) ses.nb_cards = _nbList();
    }

    function _nbFind(d) {
        const list = _nbList();
        const jid = d && d.job_id ? String(d.job_id) : "";
        if (jid) {
            const byId = list.find((c) => c.job_id === jid);
            if (byId) return byId;
        }
        const bid = d && (d.batch_id || d.nb_batch_id) ? String(d.batch_id || d.nb_batch_id) : "";
        const rawIdx = d && (d.plan_index !== undefined && d.plan_index !== null ? d.plan_index : d.nb_plan_index);
        if (bid && rawIdx !== undefined && rawIdx !== null) {
            const idx = Number(rawIdx);
            const bySlot = list.find((c) => c.batch_id === bid && Number(c.plan_index) === idx);
            if (bySlot) return bySlot;
        }
        return null;
    }

    function nbCardHandleBatchPlanned(d) {
        const items = Array.isArray(d && d.items) ? d.items : [];
        if (!items.length) return;
        const list = _nbList();
        const batchId = String((d && d.batch_id) || "");
        items.forEach((it) => {
            const idx = it.plan_index !== undefined && it.plan_index !== null ? Number(it.plan_index) : list.length;
            let card = _nbFind({ job_id: it.job_id, batch_id: batchId, plan_index: idx });
            if (!card) {
                card = {
                    job_id: String(it.job_id || ""),
                    batch_id: batchId,
                    run_id: String((d && d.run_id) || it.run_id || S.activeRunId || ""),
                    plan_index: idx,
                    prompt: String(it.prompt || ""),
                    user_request: String(it.user_request || ""),
                    aspect_ratio: String(it.aspect_ratio || ""),
                    resolution: String(it.resolution || ""),
                    backend: String(it.backend || ""),
                    model: String(it.model || "Nano Banana"),
                    stage: String(it.stage || "queued"),
                    message: String(it.message || "Queued"),
                    status: "queued",
                    error: "",
                    refused: false,
                    conversation_id: "",
                    retry_count: 0,
                    relative_path: "",
                    files: [],
                    started_at: Date.now(),
                    finished_at: null,
                    signed_in: true,
                };
                list.push(card);
            } else {
                card.job_id = String(it.job_id || card.job_id || "");
                if (d && d.run_id) card.run_id = String(d.run_id);
                else if (it.run_id) card.run_id = String(it.run_id);
                else if (!card.run_id && S.activeRunId) card.run_id = String(S.activeRunId);
                card.prompt = String(it.prompt || card.prompt || "");
                card.user_request = String(it.user_request || card.user_request || "");
                card.aspect_ratio = String(it.aspect_ratio || card.aspect_ratio || "");
                card.resolution = String(it.resolution || card.resolution || "");
                card.backend = String(it.backend || card.backend || "");
                card.model = String(it.model || card.model || "Nano Banana");
                card.stage = String(it.stage || "queued");
                card.message = String(it.message || "Queued");
                card.status = "queued";
            }
        });
        _nbSyncSession();
        scheduleSave("nano banana batch planned");
        if (AH.isOn() && createVisible()) renderOutputsPanel();
        scheduleChatSkin();
    }

    function nbCardHandleStarted(d) {
        const list = _nbList();
        const batchId = String((d && (d.batch_id || d.nb_batch_id)) || "");
        const rawIdx = d && (d.plan_index !== undefined && d.plan_index !== null ? d.plan_index : d.nb_plan_index);
        const idx = rawIdx !== undefined && rawIdx !== null ? Number(rawIdx) : list.length;
        let card = _nbFind(d);
        if (!card) {
            card = {
                job_id: String((d && d.job_id) || ""),
                batch_id: batchId,
                run_id: String((d && d.run_id) || S.activeRunId || ""),
                plan_index: idx,
                prompt: String((d && d.prompt) || ""),
                user_request: String((d && d.user_request) || ""),
                aspect_ratio: String((d && d.aspect_ratio) || ""),
                resolution: String((d && d.resolution) || ""),
                backend: String((d && d.backend) || ""),
                model: String((d && d.model) || "Nano Banana"),
                stage: "starting",
                message: "Starting...",
                status: "running",
                error: "",
                refused: false,
                conversation_id: String((d && d.conversation_id) || ""),
                retry_count: Number((d && d.retry_count) || 0),
                relative_path: "",
                files: [],
                started_at: Date.now(),
                finished_at: null,
                signed_in: true,
            };
            list.push(card);
        } else {
            if (d && d.job_id) card.job_id = String(d.job_id);
            if (d && d.run_id) card.run_id = String(d.run_id);
            else if (!card.run_id && S.activeRunId) card.run_id = String(S.activeRunId);
            if (d && d.prompt) card.prompt = String(d.prompt);
            if (d && d.user_request) card.user_request = String(d.user_request);
            if (d && d.aspect_ratio) card.aspect_ratio = String(d.aspect_ratio);
            if (d && d.resolution) card.resolution = String(d.resolution);
            if (d && d.backend) card.backend = String(d.backend);
            if (d && d.model) card.model = String(d.model);
            if (d && d.conversation_id) card.conversation_id = String(d.conversation_id);
            if (d && d.retry_count !== undefined) card.retry_count = Number(d.retry_count);
            card.stage = "starting";
            card.message = "Starting...";
            card.status = "running";
            card.error = "";
            card.refused = false;
            if (!card.started_at) card.started_at = Date.now();
            card.finished_at = null;
        }
        _nbSyncSession();
        if (AH.isOn() && createVisible()) renderOutputsPanel();
    }

    function _nbPatchCardStatusInPlace(card) {
        const key = String(card.job_id || `${card.batch_id}:${Number(card.plan_index || 0)}`);
        const el = document.querySelector(`.ah-nb-card[data-nb-card="${CSS.escape(key)}"]`);
        if (!el) return false;
        const st = String(card.status || "queued").toLowerCase();
        const isDone = st === "done";
        const isFailed = st === "failed";
        const isRefused = !!card.refused || String(card.stage || "").toLowerCase() === "refused";
        const isRunning = !isDone && !isFailed;
        const stageLabel = _nbStageLabel(card.stage);
        const badgeCls = isDone ? "ah-nb-badge-done" : (isRefused ? "ah-nb-badge-refused" : (isFailed ? "ah-nb-badge-failed" : "ah-nb-stage-pill"));
        const pill = el.querySelector(".ah-nb-head-right > span:first-child");
        if (pill) {
            pill.className = badgeCls;
            pill.textContent = stageLabel;
        }
        el.dataset.nbRunning = isRunning ? "1" : "0";
        const backendKey = String(card.backend || "").toLowerCase();
        const backendName = backendKey === "antigravity" ? "Antigravity" : (backendKey === "webview2" ? "WebView2" : "");
        const bEl = el.querySelector(".ah-nb-backend-badge");
        if (backendName) {
            if (!bEl) return false;
            bEl.textContent = isRunning ? "Trying: " + backendName : backendName;
            bEl.classList.toggle("ah-nb-backend-trying", isRunning);
        }
        return true;
    }

    function nbCardHandleStatus(d) {
        const card = _nbFind(d);
        if (!card) return;
        const prevStatus = card.status;
        const prevSignedIn = card.signed_in;
        if (d && d.stage) card.stage = String(d.stage);
        if (d && d.message) card.message = String(d.message);
        if (d && d.backend) card.backend = String(d.backend);
        if (d && d.resolution) card.resolution = String(d.resolution);
        if (d && d.conversation_id) card.conversation_id = String(d.conversation_id);
        if (d && d.signed_in === false) card.signed_in = false;
        const st = String(card.stage || "").toLowerCase();
        if (st === "done") { card.status = "done"; card.finished_at = card.finished_at || Date.now(); }
        else if (st === "refused" || st === "error" || st === "failed") { card.status = "failed"; card.finished_at = card.finished_at || Date.now(); }
        else { card.status = "running"; card.error = ""; card.finished_at = null; }
        _nbSyncSession();
        if (AH.isOn() && createVisible()) {
            const structureChanged = card.status !== prevStatus;
            const signInChanged = card.signed_in !== prevSignedIn;
            if (structureChanged || signInChanged || !_nbPatchCardStatusInPlace(card)) {
                renderOutputsPanel();
            }
        }
    }

    function nbCardHandleFailed(d) {
        const list = _nbList();
        const batchId = String((d && (d.batch_id || d.nb_batch_id)) || "");
        const rawIdx = d && (d.plan_index !== undefined && d.plan_index !== null ? d.plan_index : d.nb_plan_index);
        const idx = rawIdx !== undefined && rawIdx !== null ? Number(rawIdx) : list.length;
        let card = _nbFind(d);
        if (!card) {
            card = {
                job_id: String((d && d.job_id) || ""),
                batch_id: batchId,
                run_id: String((d && d.run_id) || S.activeRunId || ""),
                plan_index: idx,
                prompt: String((d && d.prompt) || ""),
                user_request: String((d && d.user_request) || ""),
                aspect_ratio: String((d && d.aspect_ratio) || ""),
                resolution: String((d && d.resolution) || ""),
                backend: String((d && d.backend) || ""),
                model: String((d && d.model) || "Nano Banana"),
                stage: (d && d.refused) ? "refused" : "error",
                message: (d && d.refused) ? "Refused" : "Failed",
                status: "failed",
                error: String((d && d.error) || "Nano Banana generation failed."),
                refused: !!(d && d.refused),
                conversation_id: String((d && d.conversation_id) || ""),
                retry_count: Number((d && d.retry_count) || 0),
                relative_path: "",
                files: [],
                started_at: Date.now(),
                finished_at: Date.now(),
                signed_in: true,
            };
            list.push(card);
        } else {
            if (d && d.job_id) card.job_id = String(d.job_id);
            if (d && d.run_id) card.run_id = String(d.run_id);
            else if (!card.run_id && S.activeRunId) card.run_id = String(S.activeRunId);
            if (d && d.backend) card.backend = String(d.backend);
            if (d && d.resolution) card.resolution = String(d.resolution);
            if (d && d.conversation_id) card.conversation_id = String(d.conversation_id);
            if (d && d.retry_count !== undefined) card.retry_count = Number(d.retry_count);
            card.refused = !!(d && d.refused);
            card.error = String((d && d.error) || "Nano Banana generation failed.");
            card.stage = card.refused ? "refused" : "error";
            card.message = card.refused ? "Refused" : "Failed";
            card.status = "failed";
            if (d && d.run_id) card.run_id = String(d.run_id);
        else if (!card.run_id && S.activeRunId) card.run_id = String(S.activeRunId);
        card.finished_at = Date.now();
        }
        _nbSyncSession();
    }

    function nbCardHandleDone(d) {
        const card = _nbFind(d);
        if (!card) return;
        const files = Array.isArray(d && d.files) ? d.files : [];
        card.status = "done";
        card.stage = "done";
        card.message = "Done";
        card.error = "";
        card.refused = false;
        card.files = files;
        card.relative_path = String((d && d.relative_path) || (files[0] || ""));
        if (d && d.backend) card.backend = String(d.backend);
        if (d && d.resolution) card.resolution = String(d.resolution);
        if (d && d.conversation_id) card.conversation_id = String(d.conversation_id);
        if (d && d.run_id) card.run_id = String(d.run_id);
        else if (!card.run_id && S.activeRunId) card.run_id = String(S.activeRunId);
        card.finished_at = Date.now();
        _nbSyncSession();
        if (AH.isOn() && createVisible()) renderOutputsPanel();
    }

    function _nbStageLabel(stage) {
        const s = String(stage || "queued").toLowerCase();
        if (s === "queued") return "Queued";
        if (s === "starting") return "Starting";
        if (s === "generating") return "Generating image";
        if (s === "saving") return "Saving";
        if (s === "done") return "Done";
        if (s === "refused") return "Refused";
        if (s === "error" || s === "failed") return "Failed";
        return stage ? String(stage) : "Queued";
    }

    function nanoBananaCardsHtml(ses) {
        const list = _nbList().slice().sort((a, b) => {
            if (a.batch_id !== b.batch_id) return String(a.batch_id || "").localeCompare(String(b.batch_id || ""));
            return Number(a.plan_index || 0) - Number(b.plan_index || 0);
        });
        if (!list.length) return nanoBananaFailuresHtml(ses);
        return list.map((c, i) => {
            const num = (c.plan_index !== null && c.plan_index !== undefined) ? Number(c.plan_index) + 1 : i + 1;
            const st = String(c.status || "queued").toLowerCase();
            const isDone = st === "done";
            const isFailed = st === "failed";
            const isRefused = !!c.refused || String(c.stage || "").toLowerCase() === "refused";
            const isRunning = !isDone && !isFailed;
            const elapsed = c.started_at ? Math.max(0, Math.floor(((c.finished_at || Date.now()) - c.started_at) / 1000)) : 0;
            const stageLabel = _nbStageLabel(c.stage);
            const badgeCls = isDone ? "ah-nb-badge-done" : (isRefused ? "ah-nb-badge-refused" : (isFailed ? "ah-nb-badge-failed" : "ah-nb-stage-pill"));
            const cardCls = isFailed ? "ah-out-card ah-nb-card ah-nb-card-is-failed" : "ah-out-card ah-nb-card";
            const promptText = String(c.prompt || "").slice(0, 180);
            const modelText = String(c.model || "Nano Banana");
            const backendKey = String(c.backend || "").toLowerCase();
            const backendName = backendKey === "antigravity" ? "Antigravity" : (backendKey === "webview2" ? "WebView2" : "");
            const backendBadge = backendName
                ? `<span class="ah-nb-backend-badge${isRunning ? " ah-nb-backend-trying" : ""}">${esc(isRunning ? "Trying: " + backendName : backendName)}</span>`
                : "";

            let thumbHtml = "";
            const f0 = (Array.isArray(c.files) && c.files[0]) ? String(c.files[0]) : String(c.relative_path || "");
            if (isDone && f0) {
                const parts = f0.replace(/\\/g, "/").split("/");
                const name = parts.pop();
                const date = parts.pop();
                if (name && date) {
                    thumbHtml = `<img class="ah-nb-thumb" src="/outputs/${encodeURIComponent(date)}/${encodeURIComponent(name)}" alt="Nano Banana #${num}">`;
                }
            }
            const errHtml = isFailed ? `<div class="ah-nb-card-err">${esc(String(c.error || "Nano Banana generation failed."))}</div>` : "";
            const needsSignIn = c.signed_in === false || /sign\s*in/i.test(String(c.error || ""));
            const viewBtn = (isRunning && c.job_id && backendKey === "webview2") ? `<button type="button" class="ah-nb-btn ah-nb-view-btn" data-nb-job="${esc(c.job_id)}">View live</button>` : "";
            const signBtn = needsSignIn ? `<button type="button" class="ah-nb-btn ah-nb-signin-btn">Sign in to Gemini</button>` : "";
            const retryBtn = (isDone || isFailed) ? `<button type="button" class="ah-nb-btn ah-nb-retry-btn" data-nb-job="${esc(c.job_id || "")}" data-nb-batch="${esc(c.batch_id || "")}" data-nb-idx="${num - 1}">Retry</button>` : "";

            return `<article class="${cardCls}" data-nb-card="${esc(c.job_id || `${c.batch_id}:${num - 1}`)}" data-nb-started="${c.started_at || 0}" data-nb-running="${isRunning ? 1 : 0}">` +
                thumbHtml +
                `<div class="ah-nb-card-head">` +
                    `<span class="ah-nb-card-title">Nano Banana #${num} <span class="ah-nb-model-badge">${esc(modelText)}</span>${backendBadge}</span>` +
                    `<span class="ah-nb-head-right"><span class="${badgeCls}">${esc(stageLabel)}</span><span class="ah-nb-timer">${elapsed}s</span></span>` +
                `</div>` +
                `<div class="ah-nb-card-prompt" title="${esc(promptText)}">${esc(promptText || "Generating...")}</div>` +
                errHtml +
                ((viewBtn || signBtn || retryBtn) ? `<div class="ah-nb-card-actions">${viewBtn}${signBtn}${retryBtn}</div>` : "") +
                `</article>`;
        }).join("");
    }

    function nanoBananaFailuresHtml(ses) {
        const list = (ses && Array.isArray(ses.nb_failures)) ? ses.nb_failures : [];
        if (!list.length) return "";
        return list.map((f) => {
            const title = (f.nb_plan_index !== null && f.nb_plan_index !== undefined)
                ? `Nano Banana — Failed (#${Number(f.nb_plan_index) + 1})`
                : "Nano Banana — Failed";
            const reason = esc(String(f.error || "Generation failed."));
            const promptLine = f.prompt ? `<div class="ah-out-sub" style="margin-top:4px;opacity:0.8;font-size:12px">${esc(String(f.prompt).slice(0, 160))}</div>` : "";
            return `<article class="ah-out-card" style="border-color:rgba(255,90,90,0.45);background:rgba(60,18,22,0.55);padding:12px 14px">` +
                `<div style="font-weight:600;font-size:13px;color:#ff8a8a;margin-bottom:4px">${esc(title)}</div>` +
                `<div style="font-size:12.5px;color:#ffd0d0">${reason}</div>` +
                promptLine +
                `</article>`;
        }).join("");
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

        const { allJobs, groups, sections } = collectTimelineGroups();

        if (Object.keys(S.expRatings).length) migrateExpState();
        // Experiments use the normal cards; xp says which jobs get the experiment additions (null = an ordinary view).
        const xp = expOn ? collectExperimentModel(allJobs) : null;
        if (expBar) {
            expBar.hidden = !xp;
            if (xp) updateExpBottomBar(xp);
        }
        const xpSig = xp ? "::XP::" + JSON.stringify(xp.rounds.map((r) => [r.n, r.variable, r.findings, r.done, r.total, r.items.map((it) => [it.j.job_id, it.eid, it.label, it.variable, it.finished])])) + JSON.stringify(S.expGeneralSent) : "";
        const hasPreviewCap = providerProfile((S.podStatus || {}).provider).preview;
        const sesNow = currentSessionObj();
        const nbFailList = (sesNow && Array.isArray(sesNow.nb_failures)) ? sesNow.nb_failures : [];
        const nbFailSig = nbFailList.map((f) => `${f.nb_batch_id}:${f.nb_plan_index}:${f.ts}`).join("|");
        const nbCardsSig = _nbList().map((c) => `${c.job_id}:${c.batch_id}:${c.plan_index}:${c.stage}:${c.status}:${c.backend || ""}:${(c.files || []).length}:${c.error ? 1 : 0}`).join("|");
        const stdSig = "STD::" + S.activeId + "::" + approvalSig + "::NBFAIL::" + nbFailSig + "::NBCARDS::" + nbCardsSig + "::" + (
            !allJobs.length ? "EMPTY" + idleSig() : groups.map((g, gi) => g.jobs.map((j, ji) => {
                const key = j.job_id || `${gi}_${ji}`;
                const st = String(j.status || "pending").toLowerCase();
                const outName0 = buildOutputUrls(j.output_files && j.output_files[0] ? String(j.output_files[0]) : "", j.date, j.finished_at || j.created_at).name;
                const hasLive = (st === "generating" && j.prompt_id && hasPreviewCap) ? 1 : 0;
                const land = jobAspect(j) ? 1 : 0;
                return `${key}:${st}:${isWaitingJob(j) ? 1 : 0}:${outName0}:${(j.output_files || []).length}:${hasLive}:${land}`;   // (Details open/closed is animated in place, not rebuilt)
            }).join(",")).join(";")
        ) + "::FILMS::" + filmIndex().sig + "::PODS::" + S.pods.map((pp) => `${pp.k}:${pp.open ? 1 : 0}:${pp.t_end || 0}`).join("|") + "::" + (sections || []).map((sec) => (sec.pod ? sec.pod.k : "-") + ">" + sec.jobs.length).join(",") + xpSig;

        if (container.dataset.structSig === stdSig) {
            if (!allJobs.length || patchStandardTimelineInPlace(container, groups)) { if (xp) hydrateExpCards(container); return; }
        }
        container.dataset.structSig = stdSig;
        const markup = planApprovalHtml(pendingPlans) + renderStandardTimelineHtml(allJobs, groups, sections, xp);
        morphTimeline(container, markup);   // unchanged cards and pictures stay put, so nothing blinks
        const slot = container.querySelector("#ah-pod-slot");
        const host = $("ah-pod-card");
        const hasNbOnly = allJobs.length > 0 && allJobs.every((j) => j.source === "nano_banana");
        if (host) {
            // A refresh keeps the card in place, so there is no empty slot to fill then.
            const inPlace = !slot && container.contains(host);
            if ((slot || inPlace) && !(hasNbOnly && !openPod())) { host.style.display = ""; if (slot) slot.replaceWith(host); }
            else host.style.display = "none";
        }
        if (S.flipPod) { const k = S.flipPod; setTimeout(() => { if (S.flipPod === k) S.flipPod = ""; }, 900); }
        if (xp) hydrateExpCards(container);
        renderPodCard();   // the empty state hides the idle pod card
        markNewCards(container);
    }

    // Move the persistent live pod card out of the timeline before the timeline is rebuilt (so it is not destroyed).
    function parkPodHost(container) {
        const host = $("ah-pod-card");
        if (host && container.contains(host)) container.parentNode.insertBefore(host, container);
    }

    // New output cards glide in once (transform-only rise). The first render of a session only records what is there.
    function markNewCards(container) {
        const sid = S.activeId || "";
        if (S.seenSid !== sid) { S.seenSid = sid; S.seenCards = new Set(); S.seenPrimed = false; }
        const cards = container.querySelectorAll(".ah-out-card");
        cards.forEach((c) => {
            const img = c.querySelector(".ah-out-thumb img");
            if (img && img.complete && img.naturalWidth > 0 && img.naturalHeight > 0) {
                const w = img.naturalWidth, h = img.naturalHeight;
                c.classList.toggle("land", w > h);
                const t = img.closest(".ah-out-thumb");
                if (t) t.style.aspectRatio = `${w} / ${h}`;
            }
            const k = c.dataset.jobKey || c.dataset.outName || "";
            if (!k) return;
            if (!S.seenCards.has(k)) {
                S.seenCards.add(k);
                if (S.seenPrimed) { c.classList.add("enter"); setTimeout(() => c.classList.remove("enter"), 400); }
            }
        });
        S.seenPrimed = true;
    }

    const MODEL_TYPE_LABEL = [[/lora/i, "LoRA"], [/vae/i, "VAE"], [/text.?encoder|clip/i, "Text encoder"], [/control/i, "ControlNet"], [/upscal/i, "Upscaler"], [/checkpoint|diffusion|unet/i, "Checkpoint"]];
    function modelTypeLabel(t) {
        const f = MODEL_TYPE_LABEL.find(([re]) => re.test(String(t || "")));
        return f ? f[1] : (String(t || "Model").replace(/_/g, " ") || "Model");
    }
    function modelsDetailHtml(models) {
        const list = (models || []).filter((m) => m && m.filename);
        if (!list.length) return `<div class="ah-out-models"><div class="ah-out-model none"><span class="ah-out-model-name">No models recorded</span></div></div>`;
        return `<div class="ah-out-models">` + list.map((m) => {
            const full = String(m.filename);
            const nice = full.replace(/\.(safetensors|ckpt|pt|pth|gguf|bin)$/i, "");
            const str = (m.strength != null && m.strength !== "") ? String(m.strength) : "";
            return `<div class="ah-out-model"><span class="ah-out-model-type">${esc(modelTypeLabel(m.type))}</span>` +
                `<span class="ah-out-model-name" title="${esc(full)}">${esc(nice)}</span>` +
                (str ? `<span class="ah-out-model-str">${esc(str)}</span>` : "") + `</div>`;
        }).join("") + `</div>`;
    }

    function fmtStatDur(sec) {
        sec = Math.max(0, Math.round(Number(sec || 0)));
        if (sec >= 3600) return `${Math.floor(sec / 3600)} h ${Math.floor((sec % 3600) / 60)} min`;
        if (sec >= 60) return `${Math.floor(sec / 60)} min ${sec % 60} s`;
        return `${sec} s`;
    }

    // The summary card a finished pod keeps forever. A stat whose source did not exist is simply left out.
    function podSummaryHtml(rec) {
        const st = rec.stats || {};
        const cells = [];
        const cell = (label, value, cls) => { cells.push(`<div class="ah-pod-stat${cls ? " " + cls : ""}"><span class="ah-pod-stat-k">${esc(label)}</span><span class="ah-pod-stat-v">${esc(value)}</span></div>`); };
        if (st.start_s != null) cell("Start-up", fmtStatDur(st.start_s));
        // "20.8 GB · 880 MB/s" was cut to "20.8 GB · 880 M…" in a narrow cell (harness 2026-12-19): this value may wrap
        if (st.dl_mbs != null) cell("Model downloads", `${st.dl_mb ? (st.dl_mb / 1024).toFixed(1) + " GB · " : ""}${Math.round(st.dl_mbs)} MB/s`, "wrap");   // the time is part of Start-up
        if (st.run_s != null) cell("Billed run time", fmtStatDur(st.run_s));
        if (st.cost != null) cell("Pod cost", `$${Number(st.cost).toFixed(2)}`, "accent");
        if (st.img_done != null) {
            // images and videos are counted apart, each with its own label (a failed video is not a failed image)
            const kindCell = (label, ok, bad) => { if (ok || bad) cell(label, `${ok} finished${bad ? ` · ${bad} failed` : ""}`, "wrap"); };
            kindCell("Images", st.img_done, st.img_fail || 0);
            kindCell("Videos", st.vid_done || 0, st.vid_fail || 0);
            if (!st.img_done && !st.img_fail && !st.vid_done && !st.vid_fail) cell("Images", "0 finished", "wrap");
        } else if (st.done_n != null) cell("Images", `${st.done_n} finished${st.fail_n ? ` · ${st.fail_n} failed` : ""}`, "wrap");
        const word = st.timed_video ? "video" : "image";
        if (st.first_result_s != null) {
            const from = st.first_basis === "billing" ? "when the pod started billing" : "when the launch started";
            cells.push(`<div class="ah-pod-stat" title="${esc(`From ${from} to the first saved ${word}`)}"><span class="ah-pod-stat-k">Time to first ${word}</span><span class="ah-pod-stat-v">${esc(fmtStatDur(st.first_result_s))}</span></div>`);
        }
        if (st.avg_gen_s > 0) cell(`Average per ${word}`, fmtStatDur(st.avg_gen_s));
        if (st.ai_cost != null) cell("AI chat cost", `$${Number(st.ai_cost).toFixed(4)}`);
        const ended = rec.t_end ? new Date(rec.t_end * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "";
        const flip = S.flipPod === rec.k ? " flip" : "";
        if (rec.refused) {
            const why = rec.reason || G.lastRunErr || S.sessErr || "";
            return `<section class="ah-gs ah-pod-sum${flip}" data-pod-key="${esc(rec.k)}">` +
                `<div class="ah-pod-top"><span class="ah-pod-dot err"></span>` +
                `<div class="ah-pod-titles"><span class="ah-pod-title">${esc(why ? "Launch refused" : "Launch stopped before a pod started")}</span>` +
                `<span class="ah-pod-sub">${esc(why || "No reason was reported")}</span></div></div>` +
                `<div class="ah-pod-stats"><div class="ah-pod-stat accent"><span class="ah-pod-stat-k">Pod cost</span><span class="ah-pod-stat-v">$0.00 · no pod was created</span></div></div></section>`;
        }
        // A parked pod is not "finished" (harness 2026-12-19): say so while it sits in the parked pool.
        const parkedNow = !!rec.pod_id && ((S.parked && S.parked.parked_pods) || []).some((p) => p && p.pod_id === rec.pod_id);
        const title = rec.failed_boot ? "The pod never became ready" : (parkedNow ? "Pod parked" : "Pod finished");
        const sub = [!rec.failed_boot && parkedNow ? "Wakes for your next request" : "", ended].filter(Boolean).join(" · ");
        return `<section class="ah-gs ah-pod-sum${flip}" data-pod-key="${esc(rec.k)}">` +
            `<div class="ah-pod-top"><span class="ah-pod-dot done"></span>` +
            `<div class="ah-pod-titles"><span class="ah-pod-title">${esc(title)}</span>` +
            (sub ? `<span class="ah-pod-sub">${esc(sub)}</span>` : "") + `</div></div>` +
            gpuBlockHtml({ label: st.gpu, cloud: st.cloud, rate: st.rate, provider: st.provider, providerLabel: st.provider_label }) +
            (cells.length ? `<div class="ah-pod-stats">${cells.join("")}</div>` : "") + `</section>`;
    }

    // ------------------------------------------------------------------ Card: key facts, actions, details (2026-12-30)
    // "m:ss" for the length badge of a video; "" when unknown.
    function fmtClip(sec) {
        const s = Math.round(Number(sec));
        return Number(sec) > 0 && isFinite(s) ? `${Math.floor(s / 60)}:${("0" + (s % 60)).slice(-2)}` : "";
    }

    // Real length of a job's first file, as the server measured it (job.output_seconds).
    function clipLength(j) {
        const f = j.output_files && j.output_files[0];
        return f ? fmtClip((j.output_seconds || {})[String(f)]) : "";
    }

    function cardFactsHtml(j, t) {
        const p = j.params || {};
        const parts = [];
        if (t.isDone && t.dur) parts.push(`<span class="ah-out-time">Generated in ${esc(t.dur)}</span>`);
        else if (t.isRunning && Number(j.exec_started_at) > 0 && !(Number(j.exec_finished_at) > 0)) {
            parts.push(`<span class="ah-out-time">Running for <span data-exec-start="${Number(j.exec_started_at)}">${esc(fmtDuration(serverNow(S.podStatus) - j.exec_started_at))}</span></span>`);
        }
        const size = (p.width && p.height) ? `${p.width} × ${p.height}` : String(j.resolution || "");
        if (size) parts.push(`<span>${esc(size)}</span>`);
        return parts.join("");
    }

    // The viewers and the Gallery send no "favourites changed" event, so the hearts are read again
    // when a viewer closes or the Create view comes back.
    function watchFavChanges() {
        let timer = 0;
        const refresh = () => {
            clearTimeout(timer);
            timer = setTimeout(() => { if (createVisible()) loadFavs(true).catch(() => {}); }, 150);
        };
        new MutationObserver((list) => {
            if (list.some((m) => (m.target.id === "ah-viewer" || m.target.id === "viewer-overlay") && m.target.hidden)) refresh();
        }).observe(document.body, { subtree: true, attributes: true, attributeFilter: ["hidden"] });
        const root = document.documentElement;
        let onCreate = root.classList.contains("ah-on-create");
        new MutationObserver(() => {
            const now = root.classList.contains("ah-on-create");
            if (now && !onCreate) refresh();
            onCreate = now;
        }).observe(root, { attributes: true, attributeFilter: ["class"] });
    }

    function jobSettingRows(p, j, seed) {
        const size = (p.width && p.height) ? `${p.width} × ${p.height}` : String(j.resolution || "");
        return [["Resolution", size || "Default"], ["Steps", p.steps || "Default"], ["CFG", p.cfg != null ? p.cfg : "Default"],
            ["Sampler", p.sampler || "Default"], ["Scheduler", p.scheduler || "Default"], ["Seed", seed != null && seed !== "" ? seed : "random"]];
    }

    function jobModelRows(models) {
        return (models || []).filter((m) => m && m.filename).map((m) => {
            const nice = String(m.filename).replace(/\.(safetensors|ckpt|pt|pth|gguf|bin)$/i, "");
            const str = (m.strength != null && m.strength !== "") ? ` · strength ${m.strength}` : "";
            return [modelTypeLabel(m.type), nice + str];
        });
    }

    function cardDetailsHtml(j, xpIt, name) {
        const p = j.params || {};
        const eid = String((xpIt && xpIt.eid) || expIdFor(j, name, 0));
        const made = Number(j._stored ? j.finished_at : (j.finished_at || j.created_at)) || 0;
        const note = String(S.expNotes[name] || p.feedback || "").trim();
        const tm = jobTimes(j);
        const took = (v) => (v == null ? "—" : fmtStatDur(v));
        const grid = (rows) => `<div class="ah-out-details-grid">` + rows.filter((r) => r[1] !== "" && r[1] != null)
            .map((r) => `<span class="ah-out-details-k">${esc(r[0])}</span><span>${esc(r[1])}</span>`).join("") + `</div>`;
        return grid([["File", name], ["ID", eid], ["Intent", p.intent || ""], ["Variable", p.experiment_variable || ""], ["Role", p.experiment_role || ""],
                ["Feedback", note], ["Made", made && j.status === "done" ? new Date(made * 1000).toLocaleString() : ""]]) +
            (p.prompt ? `<div><span class="ah-out-details-k">Prompt · </span>${esc(p.prompt)}</div>` : "") +
            (p.negative_prompt ? `<div><span class="ah-out-details-k">Avoid · </span>${esc(p.negative_prompt)}</div>` : "") +
            `<div class="ah-out-details-sec">Models</div>` + modelsDetailHtml(j.models) +
            `<div class="ah-out-details-sec">Settings</div>` +
            grid(jobSettingRows(p, j, p.seed)) +
            `<div class="ah-out-details-sec">Time</div>` +
            grid([["Waited in queue", took(tm.q)], ["Getting ready", took(tm.r)], ["Generating", took(tm.g)], ["Saving to gallery", took(tm.s)]]);
    }

    // ------------------------------------------------------------------ Empty Outputs panel (2026-12-30): this session only
    function idleSig() {
        return ((S.parked && S.parked.parked_pods) || []).filter(Boolean).map((x) =>
            [x.pod_id, Math.round(Number(x.idle_delete_at) || 0), x.hourly_storage_usd, x.compute_per_hr, (x.models || []).length,
                PP.armed[x.pod_id] > Date.now() ? 1 : 0, PP.busy[x.pod_id] ? 1 : 0].join(":")).join(",");
    }

    function idleCardHtml(p) {
        const id = String(p.pod_id || "");
        const armed = PP.armed[id] && PP.armed[id] > Date.now();
        const busy = !!PP.busy[id];
        const models = (p.models || []).map((m) => String((m && m.filename) || m || "").replace(/^.*[\\/]/, "").replace(/\.(safetensors|ckpt|pt|pth|gguf|bin)$/i, "")).filter(Boolean);
        const del = Number(p.idle_delete_at) || 0;
        const cell = (k, v) => `<div class="ah-pod-stat"><span class="ah-pod-stat-k">${k}</span><span class="ah-pod-stat-v">${v}</span></div>`;
        const cells = [];
        if (Number(p.disk_gb) > 0) cells.push(cell("Disk", `${Number(p.disk_gb)} GB`));
        cells.push(cell("Storage cost now", esc(fmtParkedRate(p.hourly_storage_usd))));
        if (del > 0) cells.push(cell("Auto-delete in", `<span data-delete-at="${del}">${esc(fmtMin(del - Date.now() / 1000))}</span>`));
        return `<section class="ah-gs ah-idle-pod"><div class="ah-pod-top"><span class="ah-pod-dot done"></span>` +
            `<div class="ah-pod-titles"><span class="ah-pod-title">Parked pod</span><span class="ah-pod-sub">Wakes for your next request</span></div>` +
            `${purposePill(p.purpose)}</div>` +
            gpuBlockHtml({ label: p.gpu || "GPU pod", vram: p.vram_gb, cloud: p.cloud_type, rate: p.compute_per_hr }, { rateNote: "if woken" }) +
            `<div class="ah-pod-stats">${cells.join("")}</div>` +
            `<div class="ah-idle-models"><span class="ah-pod-stat-k">Models ready${models.length ? ` · ${models.length}` : ""}</span>` +
            (models.length ? `<div class="ah-out-chips">${models.map((m) => `<span class="ah-out-chip">${esc(m)}</span>`).join("")}</div>` : `<span class="ah-out-detail-txt">None listed</span>`) + `</div>` +
            `<button type="button" class="ah-pp-del${armed ? " armed" : ""}" data-pp-del="${esc(id)}"${busy ? " disabled" : ""}>${busy ? "Deleting…" : (armed ? "Sure? Delete" : "Delete")}</button></section>`;
    }

    function idleHtml() {
        const pods = ((S.parked && S.parked.parked_pods) || []).filter((x) => x && typeof x === "object");
        const art = `<div class="ah-idle-art" aria-hidden="true"><i></i><i></i><i></i></div>`;
        return `<div class="ah-idle${pods.length ? " has-pods" : ""}">` + (pods.length ? "" : art) +
            `<h3 class="ah-serif">Nothing running right now</h3><p>New pictures and videos will appear here.</p></div>` +
            pods.map(idleCardHtml).join("");
    }

    // ------------------------------------------------------------------ Outputs panel sections (2026-12-23)
    // Each pod's work is shown in the order it happens on the pod: pod summary, then Stills (plan order), then the individual
    // clips (before joining), then the Final output. Films come from /api/films (film.json), so moved files still resolve.
    function filmIndex() {
        const idx = { byJob: {}, films: [], sig: "" };
        try {
            const snap = (window.AHTimeline && typeof window.AHTimeline.filmsSnapshot === "function") ? window.AHTimeline.filmsSnapshot() : [];
            const sigs = [];
            snap.forEach((f) => {
                idx.films.push(f);
                const shots = (f.rec && Array.isArray(f.rec.shots)) ? f.rec.shots : [];
                shots.forEach((s) => { if (s && s.job_id) idx.byJob[s.job_id] = { group: f.group, shot: Number(s.shot) || 0 }; });
                sigs.push(`${f.group}:${baseName(f.final_file || "")}:${f.rec ? shots.map((s) => `${s.shot}${s.status || ""}${s.clip_file ? "c" : ""}${s.still_file ? "s" : ""}`).join("") : "?"}`);
            });
            idx.sig = sigs.join("|");
        } catch (_) { /* films are optional */ }
        return idx;
    }

    function extraFilesHtml(j) {
        try {
            const files = (j.output_files || []).slice(1);
            if (!files.length) return "";
            const minis = files.map((f, i) => {
                const u = buildOutputUrls(String(f), j.date, j.finished_at || j.created_at);
                if (!u.name) return "";
                const eid = expIdFor(j, u.name, i + 1);
                const label = eid ? `${eid} · ${u.name}` : u.name;
                return `<button type="button" class="ah-tile ah-out-mini" data-ah-open-output="${esc(u.name)}" title="${esc(label)}" aria-label="${esc(label)}">` +
                    (eid ? `<span class="ah-out-mini-id">${esc(eid)}</span>` : "") +
                    `<img src="${esc(u.thumbUrl)}" alt="" loading="lazy" onerror="this.style.visibility='hidden'">${isVideoName(u.name) ? '<span class="ah-out-mini-play">&#9654;</span>' : ""}</button>`;
            }).join("");
            return minis ? `<span class="ah-out-detail-txt">${files.length} more file${files.length === 1 ? "" : "s"} from this job</span><div class="ah-out-minis">${minis}</div>` : "";
        } catch (_) { return ""; }
    }

    // A small tile for something that only film.json knows about (job gone from the queue, or the file was moved).
    function filmTileHtml(label, title, imgUrl, attrs, statusText) {
        return `<article class="ah-gs ah-out-card ah-out-film-tile"><div class="ah-out-card-main">` +
            `<button type="button" class="ah-tile ah-out-thumb" ${attrs} aria-label="${esc(title)}"><div class="ah-out-thumb-placeholder">&hellip;</div>` +
            `<img class="ah-hid-img" style="position:relative;z-index:1" src="${esc(imgUrl)}" alt="${esc(title)}" onload="this.classList.add('loaded')" onerror="var p=this.previousElementSibling;if(p){p.textContent='File missing';p.classList.add('missing');}this.style.display='none';window.AH.retryPicture(this)"></button>` +
            `<div class="ah-out-body"><div class="ah-out-title-row"><span class="ah-out-title" title="${esc(title)}">${esc(title)}</span><span class="ah-out-badge">${esc(label)}</span></div>` +
            (statusText ? `<span class="ah-out-state">${esc(statusText)}</span>` : "") + `</div></div></article>`;
    }

    // Splits one plan's jobs into the three chronological buckets. Items are {order, j} (a queue job) or {order, html, name, date, kind} (film.json only).
    function bucketGroupJobs(jobs, fidx, shown) {
        const bk = { stills: [], clips: [], finals: [], filmNote: "" };
        const origHave = new Set();
        jobs.forEach((j) => (j.output_files || []).forEach((f) => origHave.add(baseName(f))));
        const have = new Set(origHave);
        const finalNames = new Set(fidx.films.map((f) => baseName(f.final_file || "")).filter(Boolean));
        jobs.forEach((j, ji) => {
            const info = j.job_id ? fidx.byJob[j.job_id] : null;
            const first = (j.output_files && j.output_files[0]) ? baseName(j.output_files[0]) : "";
            if (info) bk.clips.push({ order: info.shot, j });
            else if (isVideoJob(j) && first && finalNames.has(first)) bk.finals.push({ order: 1e6 + ji, j });
            else if (isVideoJob(j)) {
                let shot = 0;
                fidx.films.forEach((f) => ((f.rec && f.rec.shots) || []).forEach((s) => { if (s && first && ((s.clip_file && baseName(s.clip_file) === first) || (s.orig_clip && baseName(s.orig_clip) === first))) shot = Number(s.shot) || 0; }));
                if (shot) bk.clips.push({ order: shot, j }); else bk.finals.push({ order: 1e6 + ji, j });
            } else {
                let shot = 0;
                fidx.films.forEach((f) => ((f.rec && f.rec.shots) || []).forEach((s) => { if (s && first && ((s.still_file && baseName(s.still_file) === first) || (s.orig_still && baseName(s.orig_still) === first))) shot = Number(s.shot) || 0; }));
                bk.stills.push({ order: shot || (1e6 + ji), j });
            }
        });
        // films linked to this plan (one of its jobs is a shot of the film, or one of its raw output files is in the film)
        fidx.films.forEach((f) => {
            const shots = (f.rec && Array.isArray(f.rec.shots)) ? f.rec.shots : [];
            const linked = jobs.some((j) => j.job_id && fidx.byJob[j.job_id] && fidx.byJob[j.job_id].group === f.group) ||
                shots.some((s) => (s.orig_still && origHave.has(baseName(s.orig_still))) || (s.orig_clip && origHave.has(baseName(s.orig_clip))));
            if (!linked || shown.has(f.group)) return;
            shown.add(f.group);
            shots.forEach((s) => {
                if (!s) return;
                if (s.orig_still && s.still_file && origHave.has(baseName(s.orig_still))) have.add(baseName(s.still_file));
                if (s.orig_clip && s.clip_file && origHave.has(baseName(s.orig_clip))) have.add(baseName(s.clip_file));
            });
            shots.forEach((s) => {
                const n = Number(s.shot) || 0;
                if (!n) return;
                if (s.still_file && !have.has(baseName(s.still_file))) {
                    const u = buildOutputUrls(String(s.still_file), "", Date.now());
                    bk.stills.push({ order: n, kind: "still", name: u.name, date: u.date,
                        html: filmTileHtml(`Shot ${n}`, `Still for shot ${n}`, `/api/films/${encodeURIComponent(f.group)}/shots/${n}/still`, `data-ah-open-output="${esc(u.name)}"`, "Saved") });
                }
                if (s.clip_file && !have.has(baseName(s.clip_file)) && !(s.job_id && jobs.some((j) => j.job_id === s.job_id))) {
                    bk.clips.push({ order: n, kind: "clip",
                        html: filmTileHtml(`Shot ${n}`, `Clip for shot ${n}`, `/api/films/${encodeURIComponent(f.group)}/shots/${n}/still`, `data-tl-clip="${n}" data-tl-group="${esc(f.group)}"`, "Clip saved - click to play") });
                }
            });
            const fin = baseName(f.final_file || "");
            if (fin && !have.has(fin)) {
                const u = buildOutputUrls(String(f.final_file), "", Date.now());
                bk.finals.push({ order: 2e6, kind: "final", name: u.name, date: u.date,
                    html: filmTileHtml("Final film", f.title || "Final film", u.thumbUrl, `data-ah-open-output="${esc(u.name)}"`, "Joined film") });
            } else if (!fin) {
                const pr = f.progress;
                bk.filmNote = pr && pr.total ? `Film "${f.title}": ${pr.done} of ${pr.total} shots done - the joined film appears here when all shots are finished.`
                    : `Film "${f.title}": the joined film appears here when all shots are finished.`;
            }
        });
        ["stills", "clips", "finals"].forEach((k) => bk[k].sort((a, b) => a.order - b.order));
        return bk;
    }

    function renderStandardTimelineHtml(allJobs, groups, sections, xp) {
        if (!allJobs) {
            const collected = collectTimelineGroups();
            allJobs = collected.allJobs;
            groups = collected.groups;
            sections = collected.sections;
        }
        const noPods = !S.pods.length;
        if (!allJobs.length && !S.pods.length) {
            if (_nbList().length > 0) {
                return `<div id="ah-pod-slot"></div>${nanoBananaCardsHtml(currentSessionObj())}`;
            }
            return `<div id="ah-pod-slot"></div>${idleHtml()}`;
        }

        const out = [];
        if (noPods) out.push(`<div id="ah-pod-slot"></div>`);
        const fidx = filmIndex();
        const shownFilms = new Set();
        let gi = -1;
        const shownFindings = new Set();
        // A round can span several pods' sections: count its groups so the sent feedback goes after the last one, once.
        const roundGroupsLeft = new Map();
        if (xp) (sections || [{ pod: null, groups }]).forEach((sec) => sec.groups.forEach((g) => {
            const first = g.jobs.map((j) => xp.items.get(j)).find(Boolean);
            if (first) roundGroupsLeft.set(first.round.key, (roundGroupsLeft.get(first.round.key) || 0) + 1);
        }));
        (sections || [{ pod: null, groups }]).forEach((sec) => {
            if (sec.pod) out.push(sec.pod.open ? `<div id="ah-pod-slot"></div>` : podSummaryHtml(sec.pod));
            sec.groups.forEach((g) => {
            gi++;
            const planTitle = (g.jobs[0] && g.jobs[0].params && g.jobs[0].params.plan_title) || (g.key === "current" ? "Current plan" : `Plan ${gi + 1}`);
            const doneN = g.jobs.filter((x) => x.status === "done").length;
            const nVidG = g.jobs.filter(isVideoJob).length;
            const meta = `${mediaCountText(g.jobs.length - nVidG, nVidG)}${doneN ? ` · ${doneN} saved` : ""}`;
            const xpItem = xp && g.jobs.map((j) => xp.items.get(j)).find(Boolean);
            const round = xpItem ? xpItem.round : null;
            const headTitle = round ? `Round ${round.n}${round.variable ? ` · Testing: ${round.variable}` : ""}` : planTitle;
            const headMeta = round ? `${round.done} of ${round.total} finished` : meta;
            out.push(`<div class="ah-out-plan-head${round ? " ah-xp-head" : ""}"><span class="ah-serif ah-out-plan-title">${esc(headTitle)}</span><span class="ah-out-plan-meta">${esc(headMeta)}</span></div>`);
            const renderCard = (j, ji) => {
                const key = j.job_id || `${gi}_${ji}`;
                const t = jobTexts(j);
                const xpIt = xp ? xp.items.get(j) : null;
                const { isWaiting, isRunning, isLoading, isFailed, isDone, p } = t;
                const land = jobAspect(j);
                const ratio = jobRatio(j);
                const rawOut = (j.output_files && j.output_files[0]) ? String(j.output_files[0]) : "";
                const outUrls = buildOutputUrls(rawOut, j.date, j.finished_at || j.created_at);
                const firstOut = outUrls.name;
                // same priority as the chat card: the title the job carries, else the file name, else the prompt
                const title = p.job_name || p.post_title || (isDone && firstOut) || (p.prompt ? String(p.prompt).slice(0, 42) : `Image ${ji + 1}`);
                const thumbUrl = j._thumbUrl || outUrls.thumbUrl;
                const fallbackUrl = j._fullUrl || outUrls.fullUrl;
                const liveUrl = (isRunning && j.prompt_id && providerProfile((S.podStatus || {}).provider).preview)
                    ? `/api/preview/latest?prompt_id=${encodeURIComponent(j.prompt_id)}&t=${Math.floor(Date.now() / 2000)}`
                    : "";
                // A finished video has no still of its own: ask the backend for its first-frame JPEG (/api/outputs/thumb) instead of
                // trusting _thumbUrl (which may be the mp4 itself, so an <img> could never decode it and showed "File missing").
                const vidFileOut = !!firstOut && /\.(mp4|webm)$/i.test(firstOut) && !isRunning && !isLoading;
                const imgSrc = (vidFileOut ? outUrls.thumbUrl : thumbUrl) || liveUrl;
                const isLiveImg = !thumbUrl && !!liveUrl;
                const stateCls = isFailed ? " fail" : (isRunning || isLoading) ? " active" : "";
                const exp = !!S.expandedCards[key];

                const isNb = j.source === "nano_banana";
                const nbBackendKey = isNb ? String(j.nb_backend || "").toLowerCase() : "";
                const nbBackendName = nbBackendKey === "antigravity" ? "Antigravity" : (nbBackendKey === "webview2" ? "WebView2" : "");
                const nbBackendBadge = nbBackendName
                    ? `<span class="ah-nb-backend-badge${(isRunning || isLoading) ? " ah-nb-backend-trying" : ""}">${esc((isRunning || isLoading) ? "Trying: " + nbBackendName : nbBackendName)}</span>`
                    : "";
                const nbRefusedBadge = (isNb && isFailed && j.nb_refused)
                    ? `<span class="ah-nb-badge-refused">Refused</span>`
                    : "";

                // MAIN VIEW STAYS SIMPLE (user request 2026-12-18): image, title, status / progress, actions.
                // Models, LoRAs, settings and prompts live ONLY in Details.
                let actHtml = `<button type="button" class="ah-b" data-ah-toggle-details="${esc(key)}" style="color:var(--dim)">${exp ? "Hide details" : "Details"}</button>`;
                if (isNb && (isRunning || isLoading) && j.nb_job_id && nbBackendKey === "webview2") {
                    actHtml += `<button type="button" class="ah-b ah-outline" data-ah-nb-view="${esc(j.nb_job_id)}">View live</button>`;
                }
                if (isNb && /sign\s*in/i.test(String(j.error || ""))) {
                    actHtml += `<button type="button" class="ah-b ah-outline" data-ah-nb-signin="1">Sign in to Gemini</button>`;
                }
                if (isFailed && !j._stored) {
                    actHtml += `<button type="button" class="ah-b ah-outline" data-ah-retry-job="${esc(j.job_id)}">Retry</button>`;
                } else if (isWaiting || isRunning || isLoading) {
                    actHtml += `<button type="button" class="ah-b" data-ah-cancel-job="${esc(j.job_id)}" style="color:var(--dim)">Cancel</button>`;
                }

                // Everything about progress lives in this one block; both redraw paths build it with the same functions.
                const progHtml = (isWaiting || isRunning || isLoading) ? progBlockHtml(j) : "";
                const phCls = (isRunning || isLoading) ? " shimmer" : "";
                const placeholder = `<div class="ah-out-thumb-placeholder${phCls}">${isWaiting ? "···" : isFailed ? "!" : t.st === "cancelled" ? "✕" : isDone ? "Loading…" : "Working…"}</div>`;
                // A live preview has no picture until the first preview frame exists: that is NOT an error, it keeps the
                // soft "Rendering…" placeholder and the next tick tries again. Only a finished image whose file AND fallback
                // both fail shows the calm "File missing" state.
                const onErr = "(function(i){var ph=i.previousElementSibling;if(i.dataset.live==='1'){i.classList.remove('loaded');if(ph){ph.textContent='Working\\u2026';ph.classList.add('shimmer');}return;}" +
                    "if(i.dataset.fbTried!=='1'&&i.dataset.fallbackSrc){i.dataset.fbTried='1';i.src=i.dataset.fallbackSrc;return;}" +
                    "i.classList.remove('loaded');if(ph){ph.textContent='File missing';ph.classList.remove('shimmer');ph.classList.add('missing');}window.AH.retryPicture(i);})(this)";
                // VIDEO OUTPUTS: the card shows a still picture with a play badge + duration; hovering the tile plays a
                // muted preview.
                const isVidOut = vidFileOut && !!fallbackUrl;
                // Finished video cards ALWAYS show the first-frame JPEG (/api/outputs/thumb). The <video> is only created while the
                // mouse is over the card and removed again on leave; a video error just falls back to the picture.
                // The graded file replaces the original ~53 s after the render finishes, so a failed thumb is retried once after 3 s.
                const vidImgErr = "(function(i){var ph=i.previousElementSibling;if(i.dataset.retried!=='1'){i.dataset.retried='1';var u=i.dataset.ahSrc;setTimeout(function(){i.src=u+(u.indexOf('?')<0?'?':'&')+'r='+Date.now();},3000);return;}" +
                    "i.classList.remove('loaded');if(ph){ph.textContent='File missing';ph.classList.remove('shimmer');ph.classList.add('missing');}window.AH.retryPicture(i);})(this)";
                const vidHoverOn = "(function(b){if(b.querySelector('video'))return;var u=b.dataset.vidSrc;if(!u)return;var v=document.createElement('video');v.className='ah-out-vid loaded';v.muted=true;v.loop=true;v.playsInline=true;v.setAttribute('playsinline','');" +
                    "v.style.cssText='position:absolute;left:0;top:0;z-index:2;';v.onerror=function(){if(v.parentNode)v.parentNode.removeChild(v);};" +
                    "v.onloadedmetadata=function(){var d=b.querySelector('.ah-out-vid-dur');if(d&&!d.textContent&&isFinite(v.duration)){var s=Math.round(v.duration),m=Math.floor(s/60);d.textContent=m+':'+('0'+(s%60)).slice(-2);}if(v.videoWidth>0&&v.videoHeight>0){var c=b.closest('.ah-out-card');if(c)c.classList.toggle('land',v.videoWidth>v.videoHeight);b.style.aspectRatio=v.videoWidth+' / '+v.videoHeight;}};v.src=u;b.insertBefore(v,b.firstChild);var pr=v.play();if(pr&&pr.catch)pr.catch(function(){});})(this)";
                const vidHoverOff = "(function(b){var v=b.querySelector('video');if(v){v.pause();if(v.parentNode)v.parentNode.removeChild(v);}})(this)";
                const imgOnLoad = "this.dataset.loaded='1';this.classList.add('loaded');if(this.naturalWidth>0&&this.naturalHeight>0){var c=this.closest('.ah-out-card'),t=this.closest('.ah-out-thumb');if(c)c.classList.toggle('land',this.naturalWidth>this.naturalHeight);if(t)t.style.aspectRatio=this.naturalWidth+' / '+this.naturalHeight;}";
                const vidInner = isVidOut
                    ? placeholder + `<img class="ah-hid-img" style="position:relative;z-index:1" src="${esc(outUrls.thumbUrl)}" data-ah-src="${esc(outUrls.thumbUrl)}" alt="${esc(title)}" onload="${imgOnLoad}" onerror="${esc(vidImgErr)}">` +
                      `<span class="ah-out-vid-badge" aria-hidden="true"><svg viewBox="0 0 24 24" width="12" height="12" fill="currentColor" stroke="none"><path d="M8 5.5v13l11-6.5z"/></svg><span class="ah-out-vid-dur">${clipLength(j)}</span></span>`
                    : "";
                const thumbInner = isVidOut ? vidInner : imgSrc
                    ? placeholder + `<img class="ah-hid-img" style="position:relative;z-index:1" src="${esc(imgSrc)}" data-ah-src="${esc(imgSrc)}"${isLiveImg ? ` data-live="1"` : ""}${fallbackUrl && !vidFileOut ? ` data-fallback-src="${esc(fallbackUrl)}"` : ""} alt="${esc(title)}" onload="${imgOnLoad}" onerror="${esc(onErr)}">`
                    : placeholder;

                const detailsHtml =
                    `<div class="ah-out-details-wrap${exp ? " open" : ""}"${exp ? "" : " inert"}><div class="ah-out-details-clip"><div class="ah-out-details">` +
                    cardDetailsHtml(j, xpIt, firstOut) +
                    `</div></div></div>`;

                const xpBox = xpBoxHtml(xpIt, key);
                const footHtml = `<div class="ah-out-actions ah-out-foot">${actHtml}</div>`;
                out.push(
                    `<article class="ah-gs ah-out-card${land ? " land" : ""}${(!imgSrc && !isVidOut && !isRunning && !isLoading && !(isWaiting && ratio)) ? " nopic" : ""}" data-job-key="${esc(key)}" data-out-name="${esc(firstOut)}" data-out-date="${esc(outUrls.date)}">` +
                    `<div class="ah-out-card-main">` +
                    `<button type="button" class="ah-tile ah-out-thumb" data-ah-open-output="${esc(firstOut)}" aria-label="${esc(title)}"${ratio ? ` style="aspect-ratio: ${ratio[0]} / ${ratio[1]}"` : ""}${isVidOut ? ` data-vid-src="${esc(fallbackUrl)}" onmouseenter="${esc(vidHoverOn)}" onmouseleave="${esc(vidHoverOff)}"` : ""}>` +
                    thumbInner +
                    (isWaiting ? `<div class="ah-out-thumb-overlay"></div>` : "") +
                    (isFailed ? `<div class="ah-out-thumb-overlay fail"></div>` : "") +
                    (liveUrl ? `<span class="ah-out-live-badge" style="z-index:2">Live preview</span>` : "") +
                    `</button>` +
                    `<div class="ah-out-body">` +
                    `<div class="ah-out-title-row"><span class="ah-out-title" title="${esc(title)}">${esc(title)}</span>${nbBackendBadge}${nbRefusedBadge}<span class="ah-out-badge${stateCls}">${esc(t.badge)}</span></div>` +
                    `<span class="ah-out-state${stateCls}">${esc(t.stateText)}</span>` +
                    `<div class="ah-out-facts">${cardFactsHtml(j, t)}</div>` +
                    (j._carried ? `<span class="ah-out-detail-txt">Carried in from another chat — not made in this session</span>` : "") +
                    progHtml +
                    piecesHtml(j, isRunning || isLoading) +
                    extraFilesHtml(j) +
                    (window.AHTimeline ? window.AHTimeline.cardHtml(j, firstOut) : "") +
                    // Buttons come last: beside the picture on a normal card, under the intent box on an experiment card.
                    (xpBox ? `</div></div>${xpBox}${footHtml}` : `${footHtml}</div></div>`) +
                    detailsHtml +
                    `</article>`
                );
            };
            // Chronological sections of what the pod does: stills, then the separate clips, then the final output.
            const bk = bucketGroupJobs(g.jobs, fidx, shownFilms);
            const emit = (title, note, items, extra) => {
                if (!items.length && !extra) return;
                out.push(`<div class="ah-out-sec-head"><span class="ah-out-sec-title">${esc(title)}</span><span class="ah-out-sec-note">${esc(note)}</span></div>`);
                const gridKey = esc(`${sec.pod ? sec.pod.k : "-"}:${g.key}:${title}`);
                out.push(`<div class="ah-out-grid" data-grid="${gridKey}"${xp ? " data-xp-grid" : ""}>`);
                items.forEach((it) => { if (it.j) renderCard(it.j, g.jobs.indexOf(it.j)); else out.push(it.html); });
                out.push(`</div>`);
                if (extra) out.push(`<div class="ah-out-sec-empty">${esc(extra)}</div>`);
            };
            emit("Stills", `${bk.stills.length} in plan order`, bk.stills);
            emit("Individual clips (before joining)", `${bk.clips.length} in shot order`, bk.clips);
            emit("Final output", bk.finals.length ? `${bk.finals.length}` : "waiting", bk.finals, bk.finals.length ? "" : bk.filmNote);
            if (round && round.findings && !shownFindings.has(round.key)) {
                shownFindings.add(round.key);
                out.push(`<div class="ah-gs ah-exp-findings"><h3 class="ah-serif">Findings so far</h3><p>${esc(round.findings)}</p></div>`);
            }
            if (round) {
                roundGroupsLeft.set(round.key, roundGroupsLeft.get(round.key) - 1);
                if (!roundGroupsLeft.get(round.key)) out.push(sentFeedbackHtml(round.key));
            }
            });
        });
        return out.join("");
    }

    // ------------------------------------------------------------------ Experiments (this session only)
    // An experiment is shown on the NORMAL output cards. These helpers only add to them: a round heading, a label line and,
    // once a file is finished, a score out of 10 (AH's shared rating store), a note and a compare pick.
    function findExpImage(id) {
        const want = String(id || "").toUpperCase();
        if (!want) return null;
        for (const grp of S.experiments) {
            for (const img of (grp.images || [])) {
                if (String(img.image_id || "").toUpperCase() === want) return { grp, img };
            }
        }
        return null;
    }

    function findExpByFile(name, date) {
        if (!name) return null;
        for (const grp of S.experiments) {
            for (const img of (grp.images || [])) {
                if (baseName(img.filename || "") === name && (!date || !img.date || String(img.date) === date)) return { grp, img };
            }
        }
        return null;
    }

    // Does this session hold any experiment work? Read from the saved records too, so it stays true after it finishes and after a restart.
    function hasExpItems() {
        if (S.queueJobs.some((j) => jobOwner(j) === S.activeId && (j.source === "experiment" || (j.params && j.params.experiment_group) || S.expIds[outName(j)]))) return true;
        return S.outputs.some((r) => r.source === "experiment" || r.exp_id || (r.p && r.p.experiment_group) || (r.name && S.expIds[r.name]));
    }

    let expFetchAt = 0;
    async function loadExperimentsIfNeeded(force) {
        if (!AH.isOn()) return;
        const now = Date.now();
        if (!force && now - expFetchAt < 15000) return;
        if (!force && !isExpMode()) return;
        expFetchAt = now;
        try {
            const expRes = await apiJson("/api/experiments");
            if (expRes && Array.isArray(expRes.groups)) { S.experiments = expRes.groups; if (isExpMode()) renderOutputsTimeline(); }
        } catch (e) { /* keep the last list */ }
    }

    // Which of the listed jobs are experiment items, grouped into rounds (one plan run = one round).
    function collectExperimentModel(allJobs) {
        mergeTrackedNotes();   // results that arrived since the notes were loaded
        if (!allJobs) allJobs = collectTimelineGroups().allJobs;
        const found = [];
        for (const j of allJobs) {
            const p = j.params || {};
            const rawOut = (j.output_files && j.output_files[0]) ? String(j.output_files[0]) : "";
            const urls = buildOutputUrls(rawOut, j.date, j.finished_at || j.created_at);
            const eid = expIdFor(j, urls.name, 0);
            const hit = findExpImage(eid) || findExpByFile(urls.name, urls.date);
            if (!(j.source === "experiment" || p.experiment_group || eid || hit)) continue;
            const st = String(j.status || "pending").toLowerCase();
            found.push({
                j, p, hit, eid: eid || String((hit && hit.img.image_id) || "").toUpperCase(),
                name: urls.name, date: urls.date, src: urls.fullUrl || j._fullUrl || "", poster: urls.thumbUrl || j._thumbUrl || "",
                isVideo: !!(isVideoJob(j) || (j._stored && S.outputs.some((r) => r.is_video && r.job_id === j.job_id))), finished: st === "done" && !!urls.name,
                generating: st === "pending" || st === "preparing" || st === "generating",
                roundKey: j.run_id || "current",
            });
        }
        // Opening stills made for a video experiment are not test results: they stay ordinary cards.
        const videoRounds = new Set(found.filter((x) => x.isVideo).map((x) => x.roundKey));
        const list = found.filter((x) => x.isVideo || !videoRounds.has(x.roundKey))
            .sort((a, b) => (a.j.created_at || 0) - (b.j.created_at || 0));
        const items = new Map();
        const byKey = new Map();
        for (const it of list) {
            const p = it.p;
            const img = (it.hit && it.hit.img) || {};
            const grp = (it.hit && it.hit.grp) || S.experiments.find((g) => p.experiment_group && g.group_id === p.experiment_group) || {};
            const role = String(img.role || p.experiment_role || p.variant_label || "").toLowerCase();
            const diff = [img.intent, p.intent].find((v) => typeof v === "string" && v.trim()) || "";
            const applied = img.applied || {};
            const seed = applied.seed != null ? applied.seed : p.seed;
            it.roleTag = ["baseline", "variant", "confirm"].includes(role) ? role.charAt(0).toUpperCase() + role.slice(1) : "";
            it.intent = diff.trim();
            it.variable = String(p.experiment_variable || grp.variable || "").trim();
            // a tested value is not an intent: it has its own line
            it.value = String([p.variable_value, p.diff_label].find((v) => v != null && String(v).trim() !== "") ?? "").trim();
            const about = [it.roleTag, it.intent || it.value];   // the seed stays in Details
            it.label = about.concat(seed != null && seed !== "" ? `seed ${seed}` : "").filter(Boolean).join(" · ");
            it.seed = seed;
            if (!byKey.has(it.roundKey)) byKey.set(it.roundKey, { key: it.roundKey, n: byKey.size + 1, variable: "", findings: "", total: 0, done: 0, generating: 0, items: [] });
            const r = byKey.get(it.roundKey);
            r.items.push(it);
            r.total++;
            if (it.finished) r.done++;
            if (it.generating) r.generating++;
            if (!r.variable) r.variable = String(p.experiment_variable || grp.variable || "");
            if (!r.findings) r.findings = String(grp.summary || "");
            it.round = r;
            items.set(it.j, it);
        }
        return { items, list, rounds: Array.from(byKey.values()) };
    }

    // General feedback already sent for a round. A restored entry's time is only a guess, so none is shown for it.
    function sentFeedbackHtml(key) {
        const list = (S.expGeneralSent && Array.isArray(S.expGeneralSent[key])) ? S.expGeneralSent[key] : [];
        if (!list.length) return "";
        const when = (e) => e.restored || !Number(e.ts) ? "Sent earlier"
            : `Sent ${new Date(Number(e.ts) * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}`;
        return `<div class="ah-gs ah-exp-findings ah-exp-sent"><h3 class="ah-serif">Your general feedback</h3>` +
            list.map((e) => `<div class="ah-exp-sent-item"><p class="ah-exp-sent-text">${esc(e.text)}</p><span class="ah-exp-sent-when">${esc(when(e))}</span></div>`).join("") +
            `</div>`;
    }

    // The "Experiment intent" box: role and four-character ID as small tags, then the intent, then the score and note.
    function xpBoxHtml(it, key) {
        if (!it) return "";
        const tags = (it.roleTag ? `<span class="ah-xp-role">${esc(it.roleTag)}</span>` : "") +
            (it.eid ? `<span class="ah-xp-id">${esc(it.eid)}</span>` : "");
        return `<section class="ah-xp-box" aria-label="Experiment intent">` +
            `<div class="ah-xp-box-head"><span class="ah-xp-title">Experiment intent</span>${tags ? `<span class="ah-xp-tags">${tags}</span>` : ""}</div>` +
            (it.variable ? `<p class="ah-xp-var">Testing: ${esc(it.variable)}</p>` : "") +
            (it.value && it.value !== it.intent ? `<p class="ah-xp-var">This result: ${esc(it.value)}</p>` : "") +
            (it.intent ? `<div class="ah-xp-intent"><p class="ah-xp-text">${esc(it.intent)}</p>` +
                `<button type="button" class="ah-xp-more" data-xp-more="${esc(key)}" aria-expanded="false" hidden>Show more</button></div>` : `<p class="ah-xp-none">The agent gave no intent</p>`) +
            xpRateHtml(it) +
            `</section>`;
    }

    // "Show more" appears only when the three lines really cut the text off. The opened state is kept in S.xpOpen,
    // so it survives a card being redrawn. The size watcher re-checks when a card becomes visible or changes width.
    function fitIntent(wrap, cut) {
        const text = wrap && wrap.querySelector(".ah-xp-text");
        const btn = wrap && wrap.querySelector(".ah-xp-more");
        if (!text || !btn) return;
        const open = S.xpOpen.has(btn.dataset.xpMore);
        wrap.classList.toggle("open", open);
        btn.hidden = !open && !(cut === undefined ? text.scrollHeight > text.clientHeight + 1 : cut);
        btn.textContent = open ? "Show less" : "Show more";
        btn.setAttribute("aria-expanded", open ? "true" : "false");
    }

    const intentSizes = window.ResizeObserver ? new ResizeObserver((entries) => {
        // measure every card first, then write, so the page is laid out once and not once per card
        const cuts = entries.map((en) => en.target.scrollHeight > en.target.clientHeight + 1);
        entries.forEach((en, i) => fitIntent(en.target.parentElement, cuts[i]));
    }) : null;

    // Deliberately holds no score, note or pick: hydrateExpCards fills those in, so a card's markup only changes when the card does.
    function xpRateHtml(it) {
        if (!it || !it.finished) return "";
        const stars = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((n) =>
            `<button type="button" class="ah-xp-star" data-xp-star="${n}" aria-label="Score ${n} out of 10">☆</button>`).join("");
        return `<div class="ah-xp-rate" data-xp-name="${esc(it.name)}" data-xp-date="${esc(it.date)}">` +
            `<div class="ah-xp-row"><div class="ah-xp-stars" role="group" aria-label="Score out of 10">${stars}</div><span class="ah-xp-score"></span>` +
            `<button type="button" class="ah-b ah-xp-pin" data-xp-pin="${esc(it.name)}">Compare</button></div>` +
            `<textarea class="ah-xp-note" rows="1" data-xp-note="${esc(it.name)}" aria-label="Your note on ${esc(it.name)}" placeholder="Your note…"></textarea>` +
            `</div>`;
    }

    function xpScore(name, date) {
        try { return typeof AH.getImageRating === "function" ? Number(AH.getImageRating({ name, date })) || 0 : 0; }
        catch (e) { return 0; }
    }

    function xpSetScore(name, date, n) {
        if (typeof AH.setImageRating !== "function") { AH.toast("Scores are not available right now.", "error"); return; }
        AH.setImageRating({ name, date }, n);
    }

    function hydrateExpCards(container) {
        container.querySelectorAll(".ah-xp-intent").forEach((wrap) => {
            fitIntent(wrap);
            if (intentSizes) intentSizes.observe(wrap.querySelector(".ah-xp-text"));
        });
        container.querySelectorAll(".ah-xp-rate").forEach((box) => {
            const name = box.dataset.xpName;
            const score = xpScore(name, box.dataset.xpDate);
            box.querySelectorAll("[data-xp-star]").forEach((b) => {
                const on = Number(b.dataset.xpStar) <= score;
                b.classList.toggle("on", on);
                b.textContent = on ? "★" : "☆";
            });
            const sc = box.querySelector(".ah-xp-score");
            if (sc) sc.textContent = score ? `${score}/10` : "–/10";
            const note = box.querySelector(".ah-xp-note");
            if (note && note !== document.activeElement && note.value !== (S.expNotes[name] || "")) note.value = S.expNotes[name] || "";
            const pin = box.querySelector(".ah-xp-pin");
            const at = S.expPinned.indexOf(name);
            if (pin) {
                pin.classList.toggle("on", at >= 0);
                pin.setAttribute("aria-pressed", at >= 0 ? "true" : "false");
                pin.textContent = at >= 0 ? `Compare ${at + 1}` : "Compare";
            }
        });
    }

    function xpFeedbackSig(it) { return `${xpScore(it.name, it.date)}|${(S.expNotes[it.name] || "").trim()}`; }
    function xpUnsent(it) { const sig = xpFeedbackSig(it); return it.finished && sig !== "0|" && S.expSent[it.name] !== sig; }

    // The round "Send to agent" covers: the newest one with feedback not sent yet, else the newest one.
    function targetExperimentRound(rounds) {
        for (let i = rounds.length - 1; i >= 0; i--) if (rounds[i].items.some(xpUnsent)) return rounds[i];
        return rounds[rounds.length - 1] || null;
    }

    function updateExpBottomBar(model) {
        const sumEl = $("ah-exp-summary");
        const cmpBtn = $("ah-exp-compare-btn");
        const sendBtn = $("ah-exp-send-btn");
        const xp = model || collectExperimentModel();
        const round = targetExperimentRound(xp.rounds);
        if (sumEl) {
            const rated = round ? round.items.filter((it) => xpScore(it.name, it.date) || (S.expNotes[it.name] || "").trim()).length : 0;
            sumEl.textContent = round ? `Round ${round.n}: ${round.done} of ${round.total} finished · ${rated} rated or noted` : "No experiment results yet";
        }
        if (sendBtn) {
            const lbl = round ? `Send Round ${round.n} to agent` : "Send to agent";
            if (sendBtn.dataset.lbl !== lbl) { sendBtn.dataset.lbl = lbl; sendBtn.innerHTML = ICONS.send + esc(lbl); }
        }
        const clearBtn = $("ah-exp-clear-btn");
        if (clearBtn) clearBtn.hidden = !S.expPinned.length;   // also for a pick that is no longer in the list
        if (cmpBtn) {
            const n = S.expPinned.filter((name) => xp.list.some((it) => it.name === name)).length;
            cmpBtn.disabled = n !== 2;
            cmpBtn.textContent = n === 2 ? "Compare the 2 picked" : `Tick 2 results to compare${n ? ` · ${n} ticked` : ""}`;
        }
    }

    function sendExperimentFeedbackToAgent() {
        const xp = collectExperimentModel();
        const round = targetExperimentRound(xp.rounds);
        const gen = (S.expGeneralNote || "").trim();
        const picked = round ? round.items.filter(xpUnsent) : [];
        if (!picked.length && !gen) {
            AH.toast(round && round.items.some((it) => S.expSent[it.name]) ? `Nothing new to send for Round ${round.n}.` : "Score or note a result, or write a general comment first.", "error");
            return;
        }
        const lines = [round ? `Experiment feedback — Round ${round.n}${round.variable ? ` (testing: ${round.variable})` : ""}:` : "Experiment feedback:"];
        for (const it of picked) {
            const r = xpScore(it.name, it.date);
            const n = (S.expNotes[it.name] || "").trim().replace(/\s*\n+\s*/g, " / ");
            lines.push(`- ${it.name}${it.eid ? ` (ID ${it.eid})` : ""}${it.label ? ` — ${it.label}` : ""}: ${r ? `${r}/10` : "not scored"}${n ? ` — "${n}"` : ""}`);
        }
        if (gen) lines.push(`General comments: ${gen}`);
        if (round && round.generating) lines.push(`${round.generating} of ${round.total} results in this round are still generating.`);
        const inp = $("assistant-input");
        const send = $("assistant-send");
        if (!inp || !send) return;
        if (send.classList.contains("is-stop")) {   // pressing Send now would stop the agent
            AH.toast("The agent is still replying. Send this once it has finished.", "error");
            return;
        }
        const draft = inp.value;
        inp.value = lines.join("\n");
        inp.dispatchEvent(new Event("input", { bubbles: true }));
        send.click();
        if (draft.trim() && !inp.value) {   // keep what was half-typed in the chat box
            inp.value = draft;
            inp.dispatchEvent(new Event("input", { bubbles: true }));
        }
        for (const it of picked) S.expSent[it.name] = xpFeedbackSig(it);
        if (gen && round) S.expGeneralSent[round.key] = (S.expGeneralSent[round.key] || []).concat({ text: gen, ts: Date.now() / 1000 });
        S.expGeneralNote = "";
        const gEl = $("ah-exp-general-note");
        if (gEl) gEl.value = "";
        scheduleSave("experiment feedback sent");
        updateExpBottomBar(xp);
        if (gen && round) renderOutputsTimeline();
        clog(`Sent experiment feedback to the agent: ${round ? `round ${round.n}, ${picked.length} result(s)` : "general comment only"}.`);
    }

    function openExperimentCompare() {
        const xp = collectExperimentModel();
        const sides = S.expPinned.map((name) => xp.list.find((it) => it.name === name)).filter(Boolean).map((it) => ({
            src: it.src, poster: it.poster, isVideo: it.isVideo, label: it.eid ? `${it.eid} · ${it.name}` : it.name, sub: it.label, name: it.name, date: it.date, note: S.expNotes[it.name] || "",
        }));
        if (sides.length !== 2) return;
        if (typeof AH.openCompare !== "function") { AH.toast("The compare window is not available right now.", "error"); return; }
        AH.openCompare(sides, {
            onNote: (side, text) => {
                writeNote(side.name, text, true);
                const tl = $("ah-outputs-timeline");
                if (tl) hydrateExpCards(tl);
                updateExpBottomBar();
            },
        });
        clog(`Opened compare for ${sides[0].name} and ${sides[1].name}.`);
    }

    // Sessions saved before this version keyed notes, pins and scores by image id (scores out of 5). Move them to file names;
    // scores go to the shared rating store where it has none. Anything that cannot be matched to a file stays in the session.
    function migrateExpState() {
        const idToName = {};
        for (const [name, id] of Object.entries(S.expIds)) idToName[String(id).toUpperCase()] = name;
        for (const r of S.outputs) if (r.exp_id && r.name) idToName[String(r.exp_id).toUpperCase()] = r.name;
        let moved = 0;
        for (const key of Object.keys(S.expNotes)) {
            const name = idToName[key];
            if (!name || name === key) continue;
            if (!S.expNotes[name]) S.expNotes[name] = S.expNotes[key];
            delete S.expNotes[key];
            moved++;
        }
        S.expPinned = S.expPinned.map((p) => idToName[p] || p);
        if (typeof AH.getImageRating === "function" && typeof AH.setImageRating === "function") {
            for (const key of Object.keys(S.expRatings)) {
                const name = idToName[key];
                const rec = name && S.outputs.find((r) => r.name === name);
                const date = rec ? buildOutputUrls(rec.name, rec.date, rec.ts).date : "";
                if (!date) continue;
                const val = Number(S.expRatings[key]) || 0;
                delete S.expRatings[key];   // first, so a re-render triggered by the store does not move it twice
                if (val > 0 && !xpScore(name, date)) xpSetScore(name, date, Math.min(10, val * (S.expRatingsScale === 10 ? 1 : 2)));
                moved++;
            }
            S.expRatingsMigrated = true;
        }
        if (moved) { clog(`Moved ${moved} saved experiment score(s) / note(s) from image ids to file names.`); scheduleSave("experiment feedback migrated"); }
    }

    // Rebuild the timeline by keeping every node that did not change, so a note being typed, the scroll position and a
    // playing video survive live updates.
    function morphTimeline(container, markup) {
        const tpl = document.createElement("template");
        tpl.innerHTML = markup;
        const act = document.activeElement;
        const typing = act && container.contains(act) && act.matches(".ah-xp-note") ? { name: act.dataset.xpNote, a: act.selectionStart, b: act.selectionEnd } : null;
        const scroller = $("ah-outputs-scroll");
        const top = scroller ? scroller.scrollTop : 0;
        if (!tpl.content.querySelector("#ah-pod-slot")) parkPodHost(container);
        morphChildren(container, tpl.content);
        if (typing && document.activeElement !== act) {
            const again = Array.from(container.querySelectorAll(".ah-xp-note")).find((el) => el.dataset.xpNote === typing.name);
            if (again) { again.value = S.expNotes[typing.name] || ""; again.focus({ preventScroll: true }); again.setSelectionRange(typing.a, typing.b); }
        }
        if (scroller && scroller.scrollTop !== top) scroller.scrollTop = top;
    }

    function morphChildren(parent, fresh) {
        const keyOf = (el) => {
            if (el.id === "ah-pod-card" || el.id === "ah-pod-slot") return "pod";
            if (el.dataset.jobKey) return "card:" + el.dataset.jobKey;
            if (el.dataset.grid) return "grid:" + el.dataset.grid;
            return el.tagName + "|" + el.className;
        };
        const olds = Array.from(parent.children);
        const used = new Set();
        const plan = Array.from(fresh.children).map((n) => {
            const key = keyOf(n);
            const sig = n.outerHTML;
            const keyed = key === "pod" || !!(n.dataset.jobKey || n.dataset.grid);
            const old = olds.find((o) => !used.has(o) && keyOf(o) === key && (keyed || o.__xpSig === sig));
            if (old) used.add(old);
            return { n, old, sig };
        });
        olds.forEach((o) => { if (!used.has(o)) o.remove(); });
        let ref = parent.firstElementChild;
        for (const { n, old, sig } of plan) {
            let node = n;
            if (old && old.id === "ah-pod-card") node = old;
            else if (old && old.dataset.grid) { old.toggleAttribute("data-xp-grid", n.hasAttribute("data-xp-grid")); morphChildren(old, n); node = old; }
            else if (old && old.__xpSig === sig) node = old;   // a changed card is always replaced (morphTimeline puts a half-typed note's cursor back)
            if (node === n) {
                n.__xpSig = sig;
                n.querySelectorAll("[data-grid] > *").forEach((c) => { c.__xpSig = c.outerHTML; });
                // Remember each picture's markup before it loads; a replaced card takes over the old picture if that is unchanged.
                n.querySelectorAll(".ah-out-thumb").forEach((t) => { t.__ahThumb = t.outerHTML; });
                const had = old && old.querySelector(".ah-out-thumb");
                const now = had && n.querySelector(".ah-out-thumb");
                if (now && had.__ahThumb === now.outerHTML) now.replaceWith(had);
                if (old) { if (old === ref) ref = ref.nextElementSibling; old.remove(); }
            }
            if (node === ref) ref = ref.nextElementSibling;
            else parent.insertBefore(node, ref);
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
            const live = running ? jobLiveDetail(running) : { pct: 10 };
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
                    `${mediaCountText(jobs.filter((j) => j.status === "done" && !isVideoJob(j)).length, jobs.filter((j) => j.status === "done" && isVideoJob(j)).length)} saved${failedCount ? ` (${failedCount} failed)` : ""}.`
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
            const sid = S.activeId;
            const [podRes, qRes] = await Promise.all([
                apiJson("/api/pod/status" + sidQuery(sid)).catch(() => (sid === S.activeId ? window.__lastPodStatus || null : null)),
                apiJson("/api/queue").catch(() => null),   // every session's jobs: the session tags need them all
            ]);
            if (podRes) {
                if (sid === S.activeId) S.podStatus = podRes;
                else podStash(sid).S.podStatus = podRes;
            }
            if (qRes && Array.isArray(qRes.jobs)) {
                S.queueJobs = qRes.jobs;
                renderSessionsRail();
                if (qRes.jobs.some((j) => JOB_LIVE.includes(String(j.status || "").toLowerCase()))) G.queueDrained = false;
                syncOutputsRecords();
            }

            const legacyAuto = $("queue-auto-terminate");
            if (legacyAuto) S.autoTerminate = !!legacyAuto.checked;

            const pst = String((S.podStatus && S.podStatus.status) || "offline").toLowerCase();
            if (pst === "starting" || (pst === "running" && !S.podStatus.comfy_ready)) {
                const asked = S.activeId;
                const dl = await apiJson("/api/pod/live-downloads" + sidQuery(asked)).catch(() => ({ active: [], done: [], failed: [] }));
                if (asked === S.activeId) S.liveDownloads = dl;
                else podStash(asked).S.liveDownloads = dl;
            } else {
                S.liveDownloads = { active: [], done: [], failed: [] };
            }
            if (isExpMode()) loadExperimentsIfNeeded(false);
        } catch (e) { /* keep last snapshot */ }

        pollGpuIfDue(false);
        renderOutputsPanel();
        updateProgressAndNotifications();
    }

    let _outputsRenderRaf = 0;
    function renderOutputsPanel() {
        if (_outputsRenderRaf) return;
        _outputsRenderRaf = requestAnimationFrame(() => {
            _outputsRenderRaf = 0;
            _renderOutputsPanelNow();
        });
    }

    function _renderOutputsPanelNow() {
        trackPod();
        syncSessionTags();
        renderOutputsTimeline();   // puts the live pod card in its slot first
        renderPodCard();
        scheduleChatSkin();        // the plan sheet in the chat follows the same live data
    }

    // ------------------------------------------------------------------ Direction A: composer capsule
    // One capsule: attachments row on top, the text box, then ONE tool row:
    //   [+] [AI model] [where to generate] ........ [context ring + 78k] [Send]
    // The row never wraps; CSS container queries (ah_create.css) shrink it step by step as the panel narrows.
    const SVG_SEND = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" aria-hidden="true"><path d="M12 19V5M6 11l6-6 6 6"/></svg>';
    const SVG_SPARK = '<svg width="12" height="12" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2l2.2 7.8L22 12l-7.8 2.2L12 22l-2.2-7.8L2 12l7.8-2.2z"/></svg>';
    const SVG_CHECK = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>';

    const SVG_SLIDERS = '<svg viewBox="0 0 24 24" aria-hidden="true"><line x1="4" y1="7" x2="20" y2="7"/><line x1="4" y1="17" x2="20" y2="17"/><circle cx="9" cy="7" r="2.2"/><circle cx="15" cy="17" r="2.2"/></svg>';

    // ------------------------------------------------------------------ Generator Controls (Options A + C: "Guide the Agent")
    const CTRL_DEFAULTS = {
        mode: "auto",        // "auto" | "image" | "video"
        model_family: "",    // "" (Auto) | e.g. "Wan 2.2", "Krea 2"
        aspect: "auto",      // "auto" | "16:9" | "9:16" | "1:1" | "4:3"
        duration_s: 0,       // 0 (Auto) | 3 | 5 | 8
        quality: "auto",     // "auto" | "draft" | "cinema"
        opening_still: null, // null (Auto) | true | false
        multi_scene: false,
        rife_2x: false,
        cinema_grade: "auto",
    };
    const CTRL = Object.assign({}, CTRL_DEFAULTS);
    const ctrlLib = { loaded: false, loading: false, families: [] };

    const ASPECT_LABELS = {
        "auto": "Auto",
        "16:9": "Wide (16:9)",
        "9:16": "Tall (9:16)",
        "1:1": "Square (1:1)",
        "4:3": "Classic (4:3)",
    };

    function ctrlMapFamily(rawFn, rawBase, rawPurpose) {
        const fn = String(rawFn || "").trim();
        const base = String(rawBase || "").trim();
        const hay = `${fn} ${base} ${rawPurpose || ""}`.toLowerCase();
        // Ignore VAE / encoder files
        if (/^ae\./i.test(fn) || /_vae_|vae\./i.test(fn)) return null;
        // The hybrid is NOT a file family: it is added in ctrlLoadLibrary when both Wan 2.2 and H3 exist.
        // Guard so a file or pack name containing "WanH3" never turns into the plain H3 or Wan chip.
        if (/wanh3|pseudo.?hybrid/i.test(hay)) return null;
        if (/minimax|\bh3\b/i.test(hay)) return { family: "MiniMax H3", kind: "video" };
        if (/wan.*2\.?2|wan2\.?2/i.test(hay)) return { family: "Wan 2.2", kind: "video" };
        if (/ltx|cogvideo|\bsvd\b|i2v|t2v|v2v|video/i.test(hay)) {
            return { family: base || fn.replace(/\.(safetensors|ckpt|pt|gguf)$/i, ""), kind: "video" };
        }
        if (/krea/i.test(hay)) return { family: "Krea 2", kind: "image" };
        if (/flux/i.test(hay)) return { family: "Flux.1", kind: "image" };
        if (/sdxl/i.test(hay)) return { family: "SDXL", kind: "image" };
        if (/pony/i.test(hay)) return { family: "Pony", kind: "image" };
        if (/zimage|z-image/i.test(hay)) return { family: "ZImageTurbo", kind: "image" };
        if (/sd\s*1\.?5|sd15/i.test(hay)) return { family: "SD 1.5", kind: "image" };
        if (base) return { family: base, kind: "image" };
        return null;
    }

    function ctrlFamilyKind(familyName) {
        if (!familyName) return "";
        const hit = ctrlLib.families.find((f) => f.family === familyName);
        if (hit) return hit.kind;
        if (/wanh3|pseudo.?hybrid/i.test(familyName)) return "video";
        if (/minimax|h3|wan|video/i.test(familyName)) return "video";
        return "image";
    }

    function ctrlShowVideoOptions() {
        if (CTRL.mode === "image") return false;
        if (CTRL.mode === "video") return true;
        return ctrlFamilyKind(CTRL.model_family) === "video";
    }

    function ctrlClearVideoOptions() {
        CTRL.duration_s = 0;
        CTRL.quality = "auto";
        CTRL.opening_still = null;
        CTRL.multi_scene = false;
        CTRL.rife_2x = false;
        CTRL.cinema_grade = "auto";
    }

    function ctrlSetMode(nextMode) {
        CTRL.mode = nextMode;
        if (nextMode === "image") {
            if (CTRL.model_family && ctrlFamilyKind(CTRL.model_family) === "video") CTRL.model_family = "";
            ctrlClearVideoOptions();
        } else if (nextMode === "video") {
            if (CTRL.model_family && ctrlFamilyKind(CTRL.model_family) === "image") CTRL.model_family = "";
        }
        ctrlSyncUI();
    }

    function ctrlActiveCount() {
        let n = 0;
        if (CTRL.mode !== "auto") n++;
        if (CTRL.model_family) n++;
        if (CTRL.aspect !== "auto") n++;
        if (ctrlShowVideoOptions()) {
            if (CTRL.duration_s > 0) n++;
            if (CTRL.quality !== "auto") n++;
            if (CTRL.opening_still !== null) n++;
            if (CTRL.multi_scene) n++;
            if (CTRL.rife_2x) n++;
            if (CTRL.cinema_grade !== "auto") n++;
        }
        return n;
    }

    function ctrlBuildPayload() {
        const out = {};
        if (CTRL.mode !== "auto") out.mode = CTRL.mode;
        if (CTRL.model_family) out.model_family = CTRL.model_family;
        if (CTRL.aspect !== "auto") out.aspect = CTRL.aspect;
        if (ctrlShowVideoOptions()) {
            if (CTRL.duration_s > 0) out.duration_s = CTRL.duration_s;
            if (CTRL.quality !== "auto") out.quality = CTRL.quality;
            if (CTRL.opening_still !== null) out.opening_still = !!CTRL.opening_still;
            if (CTRL.multi_scene) out.multi_scene = true;
            if (CTRL.rife_2x) out.rife_2x = true;
            if (CTRL.cinema_grade !== "auto") out.cinema_grade = CTRL.cinema_grade;
        }
        return out;
    }

    function ctrlSummaryPills() {
        const pills = [];
        if (CTRL.mode !== "auto") pills.push(CTRL.mode === "video" ? "Video" : "Image");
        if (CTRL.model_family) pills.push(CTRL.model_family);
        if (CTRL.aspect !== "auto") pills.push(ASPECT_LABELS[CTRL.aspect] || CTRL.aspect);
        if (ctrlShowVideoOptions()) {
            if (CTRL.duration_s > 0) pills.push(`~${CTRL.duration_s}s`);
            if (CTRL.quality !== "auto") pills.push(CTRL.quality === "draft" ? "Fast Draft" : "Cinema");
            if (CTRL.opening_still === true) pills.push("Opening still");
            else if (CTRL.opening_still === false) pills.push("No opening still");
            if (CTRL.multi_scene) pills.push("Multi-scene");
            if (CTRL.rife_2x) pills.push("Smooth 2×");
            if (CTRL.cinema_grade !== "auto") pills.push(CTRL.cinema_grade);
        }
        return pills;
    }

    function ctrlReset() {
        Object.assign(CTRL, CTRL_DEFAULTS);
        ctrlSyncUI();
    }

    async function ctrlLoadLibrary() {
        if (ctrlLib.loaded || ctrlLib.loading) return;
        ctrlLib.loading = true;
        try {
            const data = await apiJson("/api/models/library?limit=300");
            const models = Array.isArray(data.models) ? data.models : [];
            const byName = new Map();
            for (const m of models) {
                const t = String(m.type || "").toLowerCase();
                if (t !== "checkpoint" && t !== "diffusion model") continue;
                const mapped = ctrlMapFamily(m.filename, m.base_family, m.purpose);
                if (!mapped || !mapped.family) continue;
                if (!byName.has(mapped.family)) byName.set(mapped.family, mapped);
            }
            // "WanH3 Hybrid" (Long-form 8): a third video type, shown when the library has BOTH Wan 2.2 and MiniMax H3.
            // Its family name is sent to the AI exactly as written ("Base model family: WanH3 Hybrid").
            if (byName.has("Wan 2.2") && byName.has("MiniMax H3") && !byName.has("WanH3 Hybrid")) {
                byName.set("WanH3 Hybrid", { family: "WanH3 Hybrid", kind: "video" });
            }
            // "Pseudo-hybrid" (Long-form 15): Wan 2.2 image-to-video animates the opening still, MiniMax H3 refines it. Same condition as the
            // hybrid chip. Its name is sent to the AI exactly as written ("Base model family: Pseudo-hybrid").
            if (byName.has("Wan 2.2") && byName.has("MiniMax H3") && !byName.has("Pseudo-hybrid")) {
                byName.set("Pseudo-hybrid", { family: "Pseudo-hybrid", kind: "video" });
            }
            const list = Array.from(byName.values());
            list.sort((a, b) => (a.kind === b.kind ? a.family.localeCompare(b.family) : (a.kind === "image" ? -1 : 1)));
            ctrlLib.families = list;
            ctrlLib.loaded = true;
            ctrlRenderModelChips();
        } catch (err) {
            clog("Could not load model families for Controls: " + (err && err.message || err), "warn");
        } finally {
            ctrlLib.loading = false;
        }
    }

    function ctrlRenderModelChips() {
        const box = $("ah-ctrl-model-chips");
        if (!box) return;
        const fams = ctrlLib.families;
        const imgFams = fams.filter((f) => f.kind === "image");
        const vidFams = fams.filter((f) => f.kind === "video");
        let htmlStr = `<button type="button" class="ah-ctrl-chip${!CTRL.model_family ? " active" : ""}" data-ctrl-family="">Auto</button>`;
        if (CTRL.mode === "image") {
            htmlStr += imgFams.map((f) => `<button type="button" class="ah-ctrl-chip${CTRL.model_family === f.family ? " active" : ""}" data-ctrl-family="${esc(f.family)}">${esc(f.family)}</button>`).join("");
        } else if (CTRL.mode === "video") {
            htmlStr += vidFams.map((f) => `<button type="button" class="ah-ctrl-chip${CTRL.model_family === f.family ? " active" : ""}" data-ctrl-family="${esc(f.family)}">${esc(f.family)}</button>`).join("");
        } else {
            if (imgFams.length) {
                htmlStr += `<span class="ah-ctrl-chip-grp">Image:</span>` +
                    imgFams.map((f) => `<button type="button" class="ah-ctrl-chip${CTRL.model_family === f.family ? " active" : ""}" data-ctrl-family="${esc(f.family)}">${esc(f.family)}</button>`).join("");
            }
            if (vidFams.length) {
                htmlStr += `<span class="ah-ctrl-chip-grp">Video:</span>` +
                    vidFams.map((f) => `<button type="button" class="ah-ctrl-chip${CTRL.model_family === f.family ? " active" : ""}" data-ctrl-family="${esc(f.family)}">${esc(f.family)}</button>`).join("");
            }
        }
        box.innerHTML = htmlStr;
    }

    function positionCtrlPopover() {
        const pop = $("ah-ctrl-popover");
        const inputRow = document.querySelector("#assistant-panel .assistant-input-row");
        if (!pop || pop.hidden || !inputRow) return;
        const rect = inputRow.getBoundingClientRect();
        const w = Math.min(480, Math.max(280, rect.width || 440), window.innerWidth - 24);
        const left = Math.max(12, Math.min(window.innerWidth - w - 12, rect.left));
        const bottom = Math.max(12, window.innerHeight - rect.top + 10);
        const maxH = Math.min(540, Math.max(220, rect.top - 24));
        pop.style.left = left + "px";
        pop.style.width = w + "px";
        pop.style.bottom = bottom + "px";
        pop.style.maxHeight = maxH + "px";
    }

    function ctrlSyncUI() {
        const strip = $("ah-gen-controls-strip");
        if (!strip) return;
        const nActive = ctrlActiveCount();

        const modeBtn = $("ah-ctrl-mode");
        if (modeBtn) {
            const lbl = CTRL.mode === "auto" ? "Mode: Auto" : (CTRL.mode === "video" ? "Mode: Video" : "Mode: Image");
            modeBtn.querySelector(".ah-ctrl-pill-lbl").textContent = lbl;
            modeBtn.classList.toggle("active", CTRL.mode !== "auto");
        }
        const modelBtn = $("ah-ctrl-model");
        if (modelBtn) {
            modelBtn.querySelector(".ah-ctrl-pill-lbl").textContent = CTRL.model_family ? `Model: ${CTRL.model_family}` : "Model: Auto";
            modelBtn.classList.toggle("active", !!CTRL.model_family);
        }
        const shapeBtn = $("ah-ctrl-shape");
        if (shapeBtn) {
            shapeBtn.querySelector(".ah-ctrl-pill-lbl").textContent = CTRL.aspect === "auto" ? "Shape: Auto" : `Shape: ${ASPECT_LABELS[CTRL.aspect] || CTRL.aspect}`;
            shapeBtn.classList.toggle("active", CTRL.aspect !== "auto");
        }
        const openBtn = $("ah-ctrl-open-btn");
        if (openBtn) {
            openBtn.querySelector(".ah-ctrl-pill-lbl").textContent = nActive > 0 ? `Options · ${nActive}` : "Options";
            openBtn.classList.toggle("active", nActive > 0);
        }
        const qReset = $("ah-ctrl-quick-reset");
        if (qReset) qReset.hidden = nActive === 0;

        const pop = $("ah-ctrl-popover");
        if (!pop) return;
        pop.querySelectorAll("[data-ctrl-mode]").forEach((b) => b.classList.toggle("active", b.dataset.ctrlMode === CTRL.mode));
        ctrlRenderModelChips();
        pop.querySelectorAll("[data-ctrl-aspect]").forEach((b) => b.classList.toggle("active", b.dataset.ctrlAspect === CTRL.aspect));

        const vidSec = $("ah-ctrl-video-sec");
        if (vidSec) vidSec.hidden = !ctrlShowVideoOptions();

        pop.querySelectorAll("[data-ctrl-dur]").forEach((b) => b.classList.toggle("active", Number(b.dataset.ctrlDur) === Number(CTRL.duration_s)));
        pop.querySelectorAll("[data-ctrl-quality]").forEach((b) => b.classList.toggle("active", b.dataset.ctrlQuality === CTRL.quality));

        const openStillBtn = $("ah-ctrl-vid-opening");
        if (openStillBtn) {
            openStillBtn.classList.toggle("active", CTRL.opening_still !== null);
            const lbl = openStillBtn.querySelector(".ah-ctrl-extra-title");
            if (lbl) lbl.textContent = CTRL.opening_still === true ? "Opening still first: On" : (CTRL.opening_still === false ? "Opening still first: Off" : "Opening still first");
        }
        const msBtn = $("ah-ctrl-vid-multi");
        if (msBtn) msBtn.classList.toggle("active", !!CTRL.multi_scene);
        const rfBtn = $("ah-ctrl-vid-rife");
        if (rfBtn) rfBtn.classList.toggle("active", !!CTRL.rife_2x);
        const cgSel = $("ah-ctrl-cinema-grade");
        if (cgSel) cgSel.value = CTRL.cinema_grade || "auto";
    }

    function toggleCtrlPopover(forceOpen) {
        const pop = $("ah-ctrl-popover");
        if (!pop) return;
        const willOpen = typeof forceOpen === "boolean" ? forceOpen : pop.hidden;
        pop.hidden = !willOpen;
        if (willOpen) {
            ctrlLoadLibrary();
            ctrlSyncUI();
            positionCtrlPopover();
        }
    }

    function mountGenControls(inputRow, inp) {
        if (!inputRow) return;
        if (!$("ah-gen-controls-strip")) {
            const strip = document.createElement("div");
            strip.id = "ah-gen-controls-strip";
            strip.innerHTML =
                `<button type="button" id="ah-ctrl-mode" class="ah-ctrl-pill" title="Cycle what to make"><span class="ah-ctrl-pill-lbl">Mode: Auto</span></button>` +
                `<button type="button" id="ah-ctrl-model" class="ah-ctrl-pill" title="Pick base model family"><span class="ah-ctrl-pill-lbl">Model: Auto</span></button>` +
                `<button type="button" id="ah-ctrl-shape" class="ah-ctrl-pill" title="Cycle image or video shape"><span class="ah-ctrl-pill-lbl">Shape: Auto</span></button>` +
                `<button type="button" id="ah-ctrl-open-btn" class="ah-ctrl-pill" title="Open Guide the Agent options">${SVG_SLIDERS}<span class="ah-ctrl-pill-lbl">Options</span></button>` +
                `<button type="button" id="ah-ctrl-quick-reset" title="Reset all options to Auto" aria-label="Reset all options to Auto" hidden>✕</button>`;
            if (inp && inp.parentNode === inputRow) inputRow.insertBefore(strip, inp);
            else inputRow.appendChild(strip);

            strip.addEventListener("click", (e) => {
                const t = e.target.closest("button");
                if (!t) return;
                if (t.id === "ah-ctrl-mode") {
                    const order = ["auto", "image", "video"];
                    ctrlSetMode(order[(order.indexOf(CTRL.mode) + 1) % order.length]);
                } else if (t.id === "ah-ctrl-model") {
                    toggleCtrlPopover(true);
                } else if (t.id === "ah-ctrl-shape") {
                    const order = ["auto", "16:9", "9:16", "1:1", "4:3"];
                    CTRL.aspect = order[(order.indexOf(CTRL.aspect) + 1) % order.length];
                    ctrlSyncUI();
                } else if (t.id === "ah-ctrl-open-btn") {
                    toggleCtrlPopover();
                } else if (t.id === "ah-ctrl-quick-reset") {
                    ctrlReset();
                }
            });
        }

        if (!$("ah-ctrl-popover")) {
            const pop = document.createElement("div");
            pop.id = "ah-ctrl-popover";
            pop.className = "ah-gs";
            pop.hidden = true;
            pop.innerHTML =
                `<div class="ah-ctrl-pop-head">` +
                    `<span class="ah-ctrl-pop-title">Guide the Agent</span>` +
                    `<button type="button" id="ah-ctrl-reset-btn" class="ah-ctrl-pop-btn">Reset to Auto</button>` +
                    `<button type="button" id="ah-ctrl-close-btn" class="ah-ctrl-pop-btn" aria-label="Close">✕</button>` +
                `</div>` +
                `<div class="ah-ctrl-sec">` +
                    `<div class="ah-ctrl-sec-lbl">What to make</div>` +
                    `<div class="ah-ctrl-chips">` +
                        `<button type="button" class="ah-ctrl-chip" data-ctrl-mode="auto">Auto</button>` +
                        `<button type="button" class="ah-ctrl-chip" data-ctrl-mode="image">Image</button>` +
                        `<button type="button" class="ah-ctrl-chip" data-ctrl-mode="video">Video</button>` +
                    `</div>` +
                `</div>` +
                `<div class="ah-ctrl-sec">` +
                    `<div class="ah-ctrl-sec-lbl">Base model</div>` +
                    `<div class="ah-ctrl-sec-sub">Agent picks the best specific files &amp; LoRAs inside this family</div>` +
                    `<div id="ah-ctrl-model-chips" class="ah-ctrl-chips">` +
                        `<button type="button" class="ah-ctrl-chip active" data-ctrl-family="">Auto</button>` +
                    `</div>` +
                `</div>` +
                `<div class="ah-ctrl-sec">` +
                    `<div class="ah-ctrl-sec-lbl">Shape</div>` +
                    `<div class="ah-ctrl-chips">` +
                        `<button type="button" class="ah-ctrl-chip" data-ctrl-aspect="auto">Auto</button>` +
                        `<button type="button" class="ah-ctrl-chip" data-ctrl-aspect="16:9">Wide (16:9)</button>` +
                        `<button type="button" class="ah-ctrl-chip" data-ctrl-aspect="9:16">Tall (9:16)</button>` +
                        `<button type="button" class="ah-ctrl-chip" data-ctrl-aspect="1:1">Square (1:1)</button>` +
                        `<button type="button" class="ah-ctrl-chip" data-ctrl-aspect="4:3">Classic (4:3)</button>` +
                    `</div>` +
                `</div>` +
                `<div id="ah-ctrl-video-sec" class="ah-ctrl-sec" hidden>` +
                    `<div class="ah-ctrl-sec-lbl">Video options</div>` +
                    `<div class="ah-ctrl-row">` +
                        `<span class="ah-ctrl-field-lbl">Length</span>` +
                        `<div class="ah-ctrl-chips">` +
                            `<button type="button" class="ah-ctrl-chip" data-ctrl-dur="0">Auto</button>` +
                            `<button type="button" class="ah-ctrl-chip" data-ctrl-dur="3">Short (~3s)</button>` +
                            `<button type="button" class="ah-ctrl-chip" data-ctrl-dur="5">Medium (~5s)</button>` +
                            `<button type="button" class="ah-ctrl-chip" data-ctrl-dur="8">Long (~8s)</button>` +
                        `</div>` +
                    `</div>` +
                    `<div class="ah-ctrl-row">` +
                        `<span class="ah-ctrl-field-lbl">Quality</span>` +
                        `<div class="ah-ctrl-chips">` +
                            `<button type="button" class="ah-ctrl-chip" data-ctrl-quality="auto">Auto</button>` +
                            `<button type="button" class="ah-ctrl-chip" data-ctrl-quality="draft">Fast Draft</button>` +
                            `<button type="button" class="ah-ctrl-chip" data-ctrl-quality="cinema">Cinema</button>` +
                        `</div>` +
                    `</div>` +
                    `<div class="ah-ctrl-extras">` +
                        `<button type="button" id="ah-ctrl-vid-opening" class="ah-ctrl-extra-row">` +
                            `<span class="ah-ctrl-extra-title">Opening still first</span>` +
                            `<span class="ah-ctrl-extra-sub">Makes a crisp photo first, then animates it</span>` +
                        `</button>` +
                        `<button type="button" id="ah-ctrl-vid-multi" class="ah-ctrl-extra-row">` +
                            `<span class="ah-ctrl-extra-title">Multi-scene film</span>` +
                            `<span class="ah-ctrl-extra-sub">Splits the idea into connected scenes</span>` +
                        `</button>` +
                        `<button type="button" id="ah-ctrl-vid-rife" class="ah-ctrl-extra-row">` +
                            `<span class="ah-ctrl-extra-title">Smooth motion (2×)</span>` +
                            `<span class="ah-ctrl-extra-sub">Doubles smoothness with RIFE</span>` +
                        `</button>` +
                    `</div>` +
                    `<div class="ah-ctrl-row">` +
                        `<span class="ah-ctrl-field-lbl">Film color look</span>` +
                        `<select id="ah-ctrl-cinema-grade" class="ah-ctrl-select">` +
                            `<option value="auto">Auto</option>` +
                            `<option value="Kodak 2383">Kodak 2383</option>` +
                            `<option value="Fuji Eterna">Fuji Eterna</option>` +
                            `<option value="Bleach Bypass">Bleach Bypass</option>` +
                            `<option value="Teal & Orange">Teal &amp; Orange</option>` +
                            `<option value="Warm Sunset">Warm Sunset</option>` +
                            `<option value="Noir B&W">Noir B&amp;W</option>` +
                        `</select>` +
                    `</div>` +
                `</div>`;
            document.body.appendChild(pop);

            pop.addEventListener("click", (e) => {
                const btn = e.target.closest("button");
                if (!btn) return;
                if (btn.id === "ah-ctrl-close-btn") { toggleCtrlPopover(false); return; }
                if (btn.id === "ah-ctrl-reset-btn") { ctrlReset(); return; }
                if (btn.dataset.ctrlMode) { ctrlSetMode(btn.dataset.ctrlMode); return; }
                if (Object.prototype.hasOwnProperty.call(btn.dataset, "ctrlFamily")) {
                    CTRL.model_family = btn.dataset.ctrlFamily || "";
                    if (CTRL.mode === "auto" && ctrlFamilyKind(CTRL.model_family) === "image") {
                        ctrlClearVideoOptions();
                    }
                    ctrlSyncUI();
                    return;
                }
                if (btn.dataset.ctrlAspect) { CTRL.aspect = btn.dataset.ctrlAspect; ctrlSyncUI(); return; }
                if (Object.prototype.hasOwnProperty.call(btn.dataset, "ctrlDur")) {
                    CTRL.duration_s = Number(btn.dataset.ctrlDur) || 0;
                    ctrlSyncUI();
                    return;
                }
                if (btn.dataset.ctrlQuality) { CTRL.quality = btn.dataset.ctrlQuality; ctrlSyncUI(); return; }
                if (btn.id === "ah-ctrl-vid-opening") {
                    CTRL.opening_still = CTRL.opening_still === null ? true : (CTRL.opening_still === true ? false : null);
                    ctrlSyncUI();
                    return;
                }
                if (btn.id === "ah-ctrl-vid-multi") { CTRL.multi_scene = !CTRL.multi_scene; ctrlSyncUI(); return; }
                if (btn.id === "ah-ctrl-vid-rife") { CTRL.rife_2x = !CTRL.rife_2x; ctrlSyncUI(); return; }
            });

            pop.addEventListener("change", (e) => {
                const t = e.target;
                if (t.id === "ah-ctrl-cinema-grade") {
                    CTRL.cinema_grade = t.value || "auto";
                    ctrlSyncUI();
                }
            });
        }

        if (!window.__ahCtrlListeners) {
            window.__ahCtrlListeners = true;
            document.addEventListener("click", (e) => {
                const pop = $("ah-ctrl-popover");
                if (pop && !pop.hidden && !pop.contains(e.target) && !e.target.closest("#ah-gen-controls-strip")) {
                    pop.hidden = true;
                }
            });
            document.addEventListener("keydown", (e) => {
                if (e.key === "Escape") {
                    const pop = $("ah-ctrl-popover");
                    if (pop && !pop.hidden) pop.hidden = true;
                }
            });
            window.addEventListener("resize", positionCtrlPopover);
        }

        window.__ahControls = {
            getPayload: ctrlBuildPayload,
            getSummaryPills: ctrlSummaryPills,
            reset: ctrlReset,
            get: () => Object.assign({}, CTRL),
            set: (v) => { Object.assign(CTRL, CTRL_DEFAULTS, v); ctrlSyncUI(); },
        };
        ctrlSyncUI();
    }

    function mountComposerCapsule() {
        const chatPanel = $("assistant-panel");
        const inputRow = chatPanel && chatPanel.querySelector(".assistant-input-row");
        if (!chatPanel || !inputRow) return false;
        let bar = $("ah-composer-bar");
        if (!bar) {
            bar = document.createElement("div");
            bar.id = "ah-composer-bar";
            bar.className = "ah-composer-bar";
        }
        // attachments (and the vision warning) sit on top INSIDE the capsule
        const tray = $("attach-tray");
        if (tray && tray.parentNode !== inputRow) inputRow.insertBefore(tray, inputRow.firstChild);
        const banner = $("attach-banner");
        if (banner && banner.parentNode !== inputRow) inputRow.insertBefore(banner, tray ? tray.nextSibling : inputRow.firstChild);
        const inp = $("assistant-input");
        mountGenControls(inputRow, inp);
        if (inp) {
            if (!inp.dataset.ahPh) { inp.placeholder = "Message the agent…"; inp.dataset.ahPh = "1"; }
            if (inp.getAttribute("rows") !== "2") inp.setAttribute("rows", "2");
        }
        if (bar.parentNode !== inputRow) inputRow.appendChild(bar);
        const wrap = $("attach-wrap");
        if (wrap && wrap.parentNode !== bar) bar.insertBefore(wrap, bar.firstChild);
        const send = $("assistant-send");
        if (send && send.parentNode !== bar) bar.appendChild(send);
        if (send && !send.dataset.ahIcon) {
            send.dataset.ahIcon = "1";
            send.innerHTML = SVG_SEND;
            send.setAttribute("aria-label", "Send");
        }
        const cfgBar = $("ai-cfg-bar");
        if (cfgBar && cfgBar.parentNode !== bar) {
            if (send && send.parentNode === bar) bar.insertBefore(cfgBar, send);
            else bar.appendChild(cfgBar);
        }
        // the old "Enter to send" hint is gone for good (user request 2026-12-19)
        const oldHint = $("ah-composer-hint");
        if (oldHint) oldHint.remove();
        mountContextRing();
        syncWhereChip();
        return !!cfgBar;
    }

    // The context meter becomes a small ring + short label; the long text lives in the tooltip and the usage popover.
    function mountContextRing() {
        const pill = $("ai-usage-pill");
        if (!pill || pill.querySelector(".ah-ctx-ring")) return;
        const ring = document.createElement("span");
        ring.className = "ah-ctx-ring";
        ring.setAttribute("aria-hidden", "true");
        ring.innerHTML = '<svg viewBox="0 0 36 36"><circle class="bg" cx="18" cy="18" r="14" fill="none" stroke-width="4"/><circle class="fg" cx="18" cy="18" r="14" fill="none" stroke-width="4" stroke-linecap="round" stroke-dasharray="0 88" transform="rotate(-90 18 18)"/></svg>';
        const lbl = document.createElement("span");
        lbl.className = "ah-ctx-lbl";
        lbl.textContent = "0k";
        pill.insertBefore(lbl, pill.firstChild);
        pill.insertBefore(ring, pill.firstChild);
        const update = () => {
            const fill = $("ai-ctx-fill");
            const txt = $("ai-ctx-text");
            const meter = $("ai-usage-meter");
            const pct = fill ? Math.max(0, Math.min(100, parseFloat(fill.style.width) || 0)) : 0;
            const full = txt ? String(txt.textContent || "").trim() : "";
            const used = full.split("/")[0].trim();
            // nothing used yet (empty, a dash, or a bare 0): the label stays hidden and the ring stays empty
            const isEmpty = !used || used === "—" || !(parseFloat(String(used).replace(/,/g, "")) > 0);
            const short = isEmpty ? "0k" : used;
            if (lbl.hidden !== isEmpty) lbl.hidden = isEmpty;
            const fg = ring.querySelector(".fg");
            const dash = `${(pct * 0.8796).toFixed(1)} 88`;
            if (fg && fg.getAttribute("stroke-dasharray") !== dash) fg.setAttribute("stroke-dasharray", dash);
            if (lbl.textContent !== short) lbl.textContent = short;
            let cost = "";
            try { const c = window.__chatState && window.__chatState.get().meta.cost_total; if (c > 0) cost = ` · this chat $${Number(c).toFixed(2)}`; } catch (e) { /* ignore */ }
            const tip = `Context used: ${full || "nothing yet"}${meter && meter.textContent ? " · " + String(meter.textContent).trim() : ""}${cost}`;
            if (pill.title !== tip) { pill.title = tip; pill.setAttribute("aria-label", tip); }
        };
        update();
        if ("MutationObserver" in window) {
            const mo = new MutationObserver(update);
            ["ai-ctx-fill", "ai-ctx-text", "ai-usage-meter"].forEach((id) => {
                const el = $(id);
                if (el) mo.observe(el, { attributes: true, childList: true, characterData: true, subtree: true });
            });
        }
        clog("The context meter is now a small ring with the full details in its tooltip and popover.");
    }

    // "Where to generate" is a chip; when the panel is narrow only its icon shows, so its full name goes in the tooltip.
    function syncWhereChip() {
        const sel = $("compute-provider-select");
        if (!sel) return;
        const opt = sel.options && sel.options[sel.selectedIndex];
        const name = opt ? String(opt.textContent || "").trim() : "";
        if (name && sel.title !== name) { sel.title = name; sel.setAttribute("aria-label", "Where to generate: " + name); }
        if (!sel._ahChip) {
            sel._ahChip = true;
            sel.addEventListener("change", syncWhereChip);
            if ("MutationObserver" in window) new MutationObserver(syncWhereChip).observe(sel, { childList: true });
        }
    }

    function polishEmptyState() {
        const box = document.querySelector("#assistant-messages .chat-empty");
        if (!box || box.dataset.ahPolished === "1") return;
        box.dataset.ahPolished = "1";
        // Same artwork family as the empty Outputs panel (.ah-idle-art): three fanned chat bubbles, the star in the front one.
        const icon = box.querySelector(".chat-empty-icon");
        if (icon) {
            icon.setAttribute("aria-hidden", "true");
            icon.innerHTML = '<i></i><i></i><i><svg width="24" height="24" viewBox="0 0 24 24" fill="currentColor"><path d="M12 2l2.2 7.8L22 12l-7.8 2.2L12 22l-2.2-7.8L2 12l7.8-2.2z"/></svg></i>';
        }
        const h3 = box.querySelector("h3");
        if (h3) { h3.textContent = "What shall we make tonight?"; h3.classList.add("ah-serif"); }
        const p = box.querySelector("p");
        if (p) p.textContent = "Describe a picture or video and the agent will make it.";
        if (!box.querySelector(".ah-empty-drop")) {
            const hint = document.createElement("p");
            hint.className = "ah-empty-drop";
            hint.textContent = "Drop pictures anywhere to attach them";
            box.appendChild(hint);
        }
    }

    // ------------------------------------------------------------------ Parked pods & Keep-Warm
    function currentKeepWarmSecs() {
        const base = Number(S.parked.keep_warm_remaining_s || 0);
        if (base <= 0) return 0;
        const elapsed = (Date.now() - (S.parked.keep_warm_at || Date.now())) / 1000;
        return Math.max(0, Math.ceil(base - elapsed));
    }

    function fmtWarmRemaining(sec) {
        const s = Math.max(0, Math.round(sec));
        const m = Math.floor(s / 60);
        const r = s % 60;
        return m > 0 ? `Warm: ${m}m ${r}s` : `Warm: ${r}s`;
    }

    function fmtParkedRate(usd) {
        const cents = Number(usd || 0) * 100;
        if (cents > 0 && cents < 1) return "<1\u00a2/hr";
        if (cents <= 0) return "0\u00a2/hr";
        return `~${cents.toFixed(1)}\u00a2/hr`;
    }

    function applyParkedState(data) {
        if (!data || typeof data !== "object") return;
        const p = S.parked;
        const idsKey = (arr) => (arr || []).map((x) => x && x.pod_id).filter(Boolean).sort().join(",");
        const idsBefore = idsKey(p.parked_pods);
        if (Array.isArray(data.parked_pods)) p.parked_pods = data.parked_pods;
        if (Array.isArray(data.background_boots)) p.background_boots = data.background_boots;
        if (data.count != null) p.count = Math.max(0, Number(data.count) || 0);
        if (data.hourly_storage_usd != null) p.hourly_storage_usd = Math.max(0, Number(data.hourly_storage_usd) || 0);
        if (data.keep_warm_remaining_s != null) {
            p.keep_warm_remaining_s = Math.max(0, Number(data.keep_warm_remaining_s) || 0);
            p.keep_warm_at = Date.now();
        }
        if (data.settings && typeof data.settings === "object") {
            p.settings = Object.assign({}, p.settings, data.settings);
        }
        renderParkedPill();
        syncParkedSettingsUi();
        syncSessionTags();
        if (parkedPanelOpen()) renderParkedPanel();
        // the Outputs pod card says "Pod parked" only while its pod is in the pool: redraw when the pool changes
        if (idsKey(p.parked_pods) !== idsBefore) { try { renderOutputsPanel(); } catch (_) { /* panel not built yet */ } }
    }

    async function refreshParkedPods() {
        try {
            const res = await apiJson("/api/pods/parked");
            applyParkedState(res);
        } catch (e) { /* keep last state if endpoint unavailable */ }
    }

    async function terminateAllParkedPods() {
        const btn = $("ah-parked-term-btn");
        if (btn) btn.disabled = true;
        try {
            const res = await apiJson("/api/pods/parked/terminate-all", { method: "POST" });
            const n = Array.isArray(res.terminated) ? res.terminated.length : (S.parked.count || 0);
            clog(`Terminated ${n} parked pod(s).`);
            AH.toast(n > 0 ? `Terminated ${n} parked pod${n === 1 ? "" : "s"}` : "No parked pods left to terminate");
            await refreshParkedPods();
        } catch (err) {
            AH.toast("Could not terminate parked pods: " + (err && err.message || err), "error");
            clog("Terminate all parked pods failed: " + (err && err.message || err), "warn");
        } finally {
            if (btn) btn.disabled = false;
        }
    }

    async function saveParkedSettings(patch) {
        try {
            const res = await apiJson("/api/pods/parked/settings", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(patch),
            });
            applyParkedState(res);
            clog("Saved faster-pod settings: " + JSON.stringify(patch));
            AH.toast("Saved faster-pod settings");
        } catch (err) {
            syncParkedSettingsUi();
            AH.toast("Could not save faster-pod settings: " + (err && err.message || err), "error");
            clog("Saving faster-pod settings failed: " + (err && err.message || err), "warn");
        }
    }

    function mountParkedPill() {
        const head = document.querySelector("#ah-outputs-panel > .ah-out-head");
        if (!head || $("ah-parked-pill")) return;
        const pill = document.createElement("div");
        pill.id = "ah-parked-pill";
        pill.hidden = true;
        pill.style.display = "none";
        pill.innerHTML =
            `<span class="ah-parked-dot" aria-hidden="true"></span>` +
            `<span class="ah-parked-text" id="ah-parked-text"></span>` +
            `<button type="button" class="ah-parked-term-btn" id="ah-parked-term-btn" hidden>Terminate all parked</button>`;
        head.after(pill);   // its own row at the top of the Outputs panel
        $("ah-parked-term-btn")?.addEventListener("click", (e) => {
            e.stopPropagation();
            terminateAllParkedPods();
        });
        pill.setAttribute("role", "button");
        pill.tabIndex = 0;
        pill.title = "Click to see parked pods and background boots";
        pill.addEventListener("click", (e) => { if (e.target.closest("#ah-parked-term-btn")) return; toggleParkedPanel(); });
        pill.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggleParkedPanel(); } });
    }

    /* ---------- Parked pods panel (popover under the pill) ---------- */
    // ONE place for the per-pod delete endpoint (backend: DELETE /api/parked_pods/{pod_id}).
    const PARKED_POD_DELETE_URL = (id) => `/api/pods/parked/${encodeURIComponent(id)}`;
    const PP = { open: false, el: null, timer: null, armed: {}, busy: {}, tick: 0 };

    // EARLY-BOOT-IN-OUTPUTS (2026-12-23): an "early" boot that is still the CURRENT pod is the pod the next
    // generation uses - the Outputs panel pod status (+ Stop/Park) shows it, so the chat panel must not list it.
    // Only background boots (race runner-ups, pool/parked fills, or an early pod that stopped being the current pod) show here.
    function isCurrentEarlyBoot(b) {
        if (!b || b.kind !== "early") return false;
        const st = S.podStatus || window.__lastPodStatus || {};
        const cur = String(st.pod_id || "");
        // A new session resets the pod status (no pod id), so an empty id no longer means "current": only the
        // exact pod id (or a pod that is still being created) counts. Anything else is a background pod.
        const isCur = cur ? cur === String(b.pod_id || "") : String(st.status || "") === "creating";
        if (!isCur) {
            const id = String(b.pod_id || "");
            if (id && !_relabeledEarly[id]) {
                _relabeledEarly[id] = true;
                clog(`Early pod ${id} now shown as a background pod (session changed)`);
            }
        }
        return isCur;
    }
    const _relabeledEarly = {};
    function activeBootsList() {
        return (S.parked.background_boots || []).filter((b) => b && !b.ended_at && b.stage !== "parked" && b.stage !== "deleted" && !isCurrentEarlyBoot(b));
    }
    function parkedPanelOpen() { return !!PP.open; }
    function fmtMin(sec) {
        sec = Math.max(0, Math.round(Number(sec) || 0));
        if (sec < 60) return `${sec}s`;
        const m = Math.floor(sec / 60);
        if (m < 60) return `${m} min`;
        return `${Math.floor(m / 60)} h ${m % 60} min`;
    }
    function fmtSecsLeft(sec) {
        sec = Math.max(0, Math.round(Number(sec) || 0));
        return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, "0")}`;
    }
    function purposePill(purpose) {
        const p = String(purpose || "").toLowerCase();
        if (p !== "image" && p !== "video") return "";
        return `<span class="ah-pp-pill ${p}">${p === "image" ? "Image" : "Video"}</span>`;
    }
    function bootRowHtml(b) {
        const now = Date.now() / 1000;
        const stage = String(b.stage || "booting");
        const kind = b.kind === "early" ? "Background pod - booting to be parked" : (b.kind === "runner_up" ? "Race runner-up" : "");
        const steps = [["booting", "Booting"], ["downloading", "Downloading models"], ["parking", "Parking"]];
        const done = stage === "parked";
        const dead = stage === "deleted";
        const curIdx = Math.max(0, steps.findIndex((x) => x[0] === stage));
        const stepper = steps.map((x, i) => {
            const cls = done || i < curIdx ? "done" : (i === curIdx && !dead ? "now" : (dead && i === curIdx ? "bad" : ""));
            return `<span class="ah-pp-step ${cls}">${esc(x[1])}</span>`;
        }).join('<span class="ah-pp-arrow">\u203a</span>');
        let tail = "";
        const lim = Number(b.limit_s) || 0, st = Number(b.started_at) || 0;
        if (done) tail = `<span class="ah-pp-result ok">Parked \u2713</span>`;
        else if (dead) tail = `<span class="ah-pp-result bad">${esc(b.result_text || "Deleted \u2014 not ready in time")}</span>`;
        else if (lim > 0 && st > 0) tail = `<span class="ah-pp-count">${esc(fmtSecsLeft(lim - (now - st)))} left of ${esc(fmtSecsLeft(lim))}</span>`;
        const resText = (done || dead) && b.result_text && !dead ? `<div class="ah-pp-sub">${esc(b.result_text)}</div>` : "";
        return `<div class="ah-pp-row ${done ? "ok" : (dead ? "bad" : "")}">` +
            `<div class="ah-pp-main"><span class="ah-pp-gpu">${esc(b.gpu || "GPU pod")}</span>${purposePill(b.purpose)}` +
            (kind ? `<span class="ah-pp-kind">${esc(kind)}</span>` : "") + `</div>` +
            `<div class="ah-pp-steps">${stepper}</div>${tail ? `<div class="ah-pp-tail">${tail}</div>` : ""}${resText}</div>`;
    }
    function parkedRowHtml(p) {
        const now = Date.now() / 1000;
        const bits = [];
        if (p.vram_gb != null && Number(p.vram_gb) > 0) bits.push(`${Number(p.vram_gb)} GB`);
        const since = Number(p.parked_since) || 0;
        const sub = [];
        if (since > 0) sub.push(`parked for ${fmtMin(now - since)}`);
        const del = Number(p.idle_delete_at) || 0;
        if (del > 0) sub.push(`auto-delete in ${fmtMin(del - now)}`);
        const id = String(p.pod_id || "");
        const armed = PP.armed[id] && PP.armed[id] > Date.now();
        const busy = !!PP.busy[id];
        return `<div class="ah-pp-row"><div class="ah-pp-main"><span class="ah-pp-gpu">${esc(p.gpu || "GPU pod")}${bits.length ? " \u00b7 " + esc(bits.join(" \u00b7 ")) : ""}</span>${purposePill(p.purpose)}` +
            `<button type="button" class="ah-pp-del${armed ? " armed" : ""}" data-pp-del="${esc(id)}"${busy ? " disabled" : ""}>${busy ? "Deleting\u2026" : (armed ? "Sure? Delete" : "Delete")}</button></div>` +
            (sub.length ? `<div class="ah-pp-sub">${esc(sub.join(" \u00b7 "))}</div>` : "") + `</div>`;
    }
    function renderParkedPanel() {
        const el = PP.el;
        if (!el) return;
        const boots = (S.parked.background_boots || []).filter((b) => b && typeof b === "object" && !isCurrentEarlyBoot(b));
        const pods = (S.parked.parked_pods || []).filter((x) => x && typeof x === "object");
        let h = `<div class="ah-pp-title">Parked pods</div>`;
        if (boots.length) {
            h += `<div class="ah-pp-sec">Background boots</div>` + boots.map(bootRowHtml).join("");
        }
        h += `<div class="ah-pp-sec">Parked pods${pods.length ? ` (${pods.length})` : ""}</div>`;
        h += pods.length ? pods.map(parkedRowHtml).join("") : `<div class="ah-pp-empty">No pods are parked right now.</div>`;
        if (pods.length) h += `<div class="ah-pp-foot"><button type="button" class="ah-pp-delall${PP.allArmed && PP.allArmed > Date.now() ? " armed" : ""}" data-pp-delall="1">${PP.allArmed && PP.allArmed > Date.now() ? "Sure? Delete all" : "Delete all"}</button></div>`;
        if (el._sig === h) return;
        el._sig = h;
        el.innerHTML = h;
    }
    function positionParkedPanel() {
        const pill = $("ah-parked-pill"), el = PP.el;
        if (!pill || !el) return;
        const r = pill.getBoundingClientRect();
        const w = Math.min(420, window.innerWidth - 24);
        el.style.width = w + "px";
        el.style.top = Math.round(r.bottom + 8) + "px";
        el.style.left = Math.max(12, Math.min(window.innerWidth - w - 12, Math.round(r.right - w))) + "px";
    }
    async function deleteParkedPod(id) {
        PP.busy[id] = true; delete PP.armed[id];
        renderParkedPanel();
        try {
            await apiJson(PARKED_POD_DELETE_URL(id), { method: "DELETE" });
            AH.toast("Parked pod deleted");
        } catch (err) {
            AH.toast("Could not delete the pod: " + (err && err.message || err), "error");
        } finally {
            delete PP.busy[id];
            await refreshParkedPods();
            renderParkedPanel();
        }
    }
    function onParkedPanelClick(e) {
        const d = e.target.closest("[data-pp-del]");
        if (d) {
            const id = d.getAttribute("data-pp-del");
            if (PP.armed[id] && PP.armed[id] > Date.now()) deleteParkedPod(id);
            else { PP.armed[id] = Date.now() + 3500; renderParkedPanel(); setTimeout(renderParkedPanel, 3600); }
            return;
        }
        const all = e.target.closest("[data-pp-delall]");
        if (all) {
            if (PP.allArmed && PP.allArmed > Date.now()) { PP.allArmed = 0; terminateAllParkedPods().then(renderParkedPanel); return; }
            PP.allArmed = Date.now() + 3500;
            renderParkedPanel();
            setTimeout(renderParkedPanel, 3600);
        }
    }
    function onParkedOutside(e) {
        if (!PP.open) return;
        if (PP.el && PP.el.contains(e.target)) return;
        if (e.target.closest && e.target.closest("#ah-parked-pill")) return;
        closeParkedPanel();
    }
    function onParkedKey(e) { if (e.key === "Escape" && PP.open) closeParkedPanel(); }
    function openParkedPanel() {
        if (PP.open) return;
        const el = document.createElement("div");
        el.id = "ah-parked-panel";
        el.setAttribute("role", "dialog");
        el.setAttribute("aria-label", "Parked pods and background boots");
        el.addEventListener("click", onParkedPanelClick);
        document.body.appendChild(el);
        PP.el = el; PP.open = true;
        positionParkedPanel();
        renderParkedPanel();
        document.addEventListener("mousedown", onParkedOutside, true);
        document.addEventListener("keydown", onParkedKey, true);
        window.addEventListener("resize", positionParkedPanel);
        refreshParkedPods();
        PP.timer = setInterval(() => {
            if (!PP.open) return;
            PP.tick++;
            if (PP.tick % 3 === 0) refreshParkedPods();
            renderParkedPanel();
        }, 1000);
    }
    function closeParkedPanel() {
        if (!PP.open) return;
        PP.open = false;
        clearInterval(PP.timer); PP.timer = null;
        document.removeEventListener("mousedown", onParkedOutside, true);
        document.removeEventListener("keydown", onParkedKey, true);
        window.removeEventListener("resize", positionParkedPanel);
        if (PP.el) PP.el.remove();
        PP.el = null;
    }
    function toggleParkedPanel() { if (PP.open) closeParkedPanel(); else openParkedPanel(); }

    function renderParkedPill() {
        const pill = $("ah-parked-pill");
        if (!pill) return;
        const warmSecs = currentKeepWarmSecs();
        const count = Number(S.parked.count || 0);
        const booting = activeBootsList().length;
        const show = count > 0 || warmSecs > 0 || booting > 0;
        const parts = [];
        if (warmSecs > 0) parts.push(fmtWarmRemaining(warmSecs));
        if (count > 0) parts.push(`${count} parked (${fmtParkedRate(S.parked.hourly_storage_usd)})`);
        if (booting > 0) parts.push(`${booting} booting`);
        const text = parts.join(" · ");
        const sig = `${show ? 1 : 0}|${warmSecs > 0 ? 1 : 0}|${count}|${booting}|${text}`;
        if (pill._lastSig === sig) return;
        pill._lastSig = sig;
        pill.hidden = !show;
        pill.style.display = show ? "inline-flex" : "none";
        if (!show) closeParkedPanel();
        pill.classList.toggle("warm", warmSecs > 0);
        const txtEl = $("ah-parked-text");
        if (txtEl) txtEl.textContent = text;
        const termBtn = $("ah-parked-term-btn");
        if (termBtn) {
            termBtn.hidden = !(count > 0);
            termBtn.style.display = count > 0 ? "" : "none";
        }
    }

    function syncParkedSettingsUi() {
        const sec = $("ah-parked-settings");
        if (!sec) return;
        const st = S.parked.settings || {};
        const parkBtn = $("ah-park-enabled");
        const warmBtn = $("ah-keep-warm-enabled");
        const warmMins = $("ah-keep-warm-mins");
        const idleMins = $("ah-parked-idle-mins");
        if (parkBtn) parkBtn.setAttribute("aria-pressed", st.park_enabled ? "true" : "false");
        const raceBtn = $("ah-park-race-losers");
        if (raceBtn) raceBtn.setAttribute("aria-pressed", st.park_race_losers !== false ? "true" : "false");
        const swapBtn = $("ah-race-swap-enabled");
        if (swapBtn) swapBtn.setAttribute("aria-pressed", st.race_swap_enabled !== false ? "true" : "false");
        if (warmBtn) warmBtn.setAttribute("aria-pressed", st.keep_warm_enabled ? "true" : "false");
        if (warmMins) {
            const v = st.keep_warm_minutes != null ? Number(st.keep_warm_minutes) : 5;
            if (document.activeElement !== warmMins) warmMins.value = String(v);
            const wrap = warmMins.closest(".ah-parked-num-wrap");
            if (wrap) wrap.classList.toggle("dim", !st.keep_warm_enabled);
        }
        if (idleMins) {
            const v = st.parked_idle_terminate_minutes != null ? Number(st.parked_idle_terminate_minutes) : 60;
            if (document.activeElement !== idleMins) idleMins.value = String(v);
        }
    }

    function ensureParkedSettings() {
        const card = document.querySelector("#ah-view-settings .ah-settings-card");
        if (!card) return;
        if (!$("ah-parked-settings")) {
            const sec = document.createElement("section");
            sec.id = "ah-parked-settings";
            sec.setAttribute("aria-label", "Faster pods (park and keep warm)");
            sec.innerHTML =
                `<div class="ah-parked-settings-head">` +
                `<div class="ah-settings-row-title">Faster pods (park and keep warm)</div>` +
                `<div class="ah-settings-row-sub">Keep a pod warm briefly or park it between runs so the next batch starts faster.</div>` +
                `</div>` +
                `<div class="ah-parked-rows">` +
                `<div class="ah-parked-row">` +
                `<span class="ah-parked-row-lbl">Park pods instead of terminating</span>` +
                `<button type="button" class="ah-switch" id="ah-park-enabled" aria-pressed="true" aria-label="Park pods instead of terminating"><span></span></button>` +
                `</div>` +
                `<div class="ah-parked-row">` +
                `<span class="ah-parked-row-lbl" title="Off: keep only the winning GPU and delete the other race finalists (old behaviour).">Boot and park race losers<br><small>Off: keep only the winning GPU and delete the other race finalists (old behaviour).</small></span>` +
                `<button type="button" class="ah-switch" id="ah-park-race-losers" aria-pressed="true" aria-label="Boot and park race losers"><span></span></button>` +
                `</div>` +
                `<div class="ah-parked-row">` +
                `<span class="ah-parked-row-lbl" title="When on, if a background race runner-up finishes booting before the winning GPU, the app switches to it immediately. Turn off to always keep the highest-scoring GPU.">Swap to faster-booting race runner-up<br><small>When on, if a background race runner-up finishes booting before the winning GPU, the app switches to it immediately. Turn off to always keep the highest-scoring GPU.</small></span>` +
                `<button type="button" class="ah-switch" id="ah-race-swap-enabled" aria-pressed="true" aria-label="Swap to faster-booting race runner-up"><span></span></button>` +
                `</div>` +
                `<div class="ah-parked-row">` +
                `<span class="ah-parked-row-lbl">Keep pod warm before parking</span>` +
                `<span class="ah-parked-row-ctl">` +
                `<label class="ah-parked-num-wrap" for="ah-keep-warm-mins"><input type="number" class="ah-parked-num" id="ah-keep-warm-mins" min="0" max="120" step="1" value="5" aria-label="Keep pod warm minutes">min</label>` +
                `<button type="button" class="ah-switch" id="ah-keep-warm-enabled" aria-pressed="true" aria-label="Keep pod warm before parking"><span></span></button>` +
                `</span>` +
                `</div>` +
                `<div class="ah-parked-row">` +
                `<label class="ah-parked-row-lbl" for="ah-parked-idle-mins">Auto-terminate parked pods after idle</label>` +
                `<label class="ah-parked-num-wrap" for="ah-parked-idle-mins"><input type="number" class="ah-parked-num" id="ah-parked-idle-mins" min="5" max="1440" step="5" value="60" aria-label="Auto-terminate parked pods after idle minutes">min</label>` +
                `</div>` +
                `</div>` +
                `<p class="ah-parked-note">All parked pods are always terminated when you close the app.</p>`;
            const adv = $("ah-settings-advanced");
            if (adv && adv.parentElement === card) card.insertBefore(sec, adv);
            else card.appendChild(sec);

            $("ah-park-enabled")?.addEventListener("click", () => {
                const next = !(S.parked.settings && S.parked.settings.park_enabled);
                saveParkedSettings({ park_enabled: next });
            });
            $("ah-park-race-losers")?.addEventListener("click", () => {
                const next = !(S.parked.settings && S.parked.settings.park_race_losers !== false);
                saveParkedSettings({ park_race_losers: next });
            });
            $("ah-race-swap-enabled")?.addEventListener("click", () => {
                const next = !(S.parked.settings && S.parked.settings.race_swap_enabled !== false);
                saveParkedSettings({ race_swap_enabled: next });
            });
            $("ah-keep-warm-enabled")?.addEventListener("click", () => {
                const next = !(S.parked.settings && S.parked.settings.keep_warm_enabled);
                saveParkedSettings({ keep_warm_enabled: next });
            });
            $("ah-keep-warm-mins")?.addEventListener("change", (e) => {
                const raw = parseInt(e.target.value, 10);
                const val = Number.isFinite(raw) ? Math.max(0, Math.min(120, raw)) : 5;
                e.target.value = String(val);
                saveParkedSettings({ keep_warm_minutes: val });
            });
            $("ah-parked-idle-mins")?.addEventListener("change", (e) => {
                const raw = parseInt(e.target.value, 10);
                const val = Number.isFinite(raw) ? Math.max(5, Math.min(1440, raw)) : 60;
                e.target.value = String(val);
                saveParkedSettings({ parked_idle_terminate_minutes: val });
            });
            mountSpeedSwitches(sec);
        }
        syncParkedSettingsUi();
    }

    // COMFYUI SPEED SWITCHES (2026-12-23): four on/off switches for video pods, all on by default (GET/POST /api/speed-switches).
    function mountSpeedSwitches(afterEl) {
        if ($("ah-speed-switches") || !afterEl || !afterEl.parentElement) return;
        const rows = [
            ["fp8_fast", "FP8 fast maths", "Lets the graphics card do video maths in a smaller, faster number format."],
            ["diffusion_graphs", "Diffusion graphs", "Records the repeated sampling work once so every step runs with less overhead."],
            ["autotune", "Autotune", "Lets the card test and pick its fastest maths routines (a little slower the first time only)."],
            ["fast_disk", "Fast disk", "Loads model files from disk the quicker way."],
            ["int8_vae", "Smaller H3 video decoder", "H3 uses a smaller, faster video decoder file (int8)."],
            ["fp16_accumulation", "FP16 accumulation", "Faster half-precision maths; the smaller H3 decoder needs it."],
            ["sparse_attention", "Sparse attention", "H3 skips the parts of each frame that matter least, so steps run faster."],
            ["easycache", "EasyCache", "H3 reuses earlier step results when little changes, skipping some work."],
            ["cuda_graphs", "CUDA graphs", "Turns off autotune so graph recording really works on the card."],
        ];
        const sec = document.createElement("section");
        sec.id = "ah-speed-switches";
        sec.setAttribute("aria-label", "ComfyUI speed switches");
        sec.innerHTML =
            `<div class="ah-parked-settings-head">` +
            `<div class="ah-settings-row-title">ComfyUI speed switches</div>` +
            `<div class="ah-settings-row-sub">Make video pods faster. Applies the next time a video pod starts. A switch the pod's ComfyUI does not know is skipped safely.</div>` +
            `</div><div class="ah-parked-rows">` +
            rows.map(([k, t, d]) =>
                `<div class="ah-parked-row"><span class="ah-parked-row-lbl">${t}<br><small>${d}</small></span>` +
                `<button type="button" class="ah-switch" id="ah-speed-${k}" aria-pressed="true" aria-label="${t}"><span></span></button></div>`
            ).join("") + `</div>`;
        afterEl.parentElement.insertBefore(sec, afterEl.nextSibling);
        const apply = (st) => rows.forEach(([k]) => {
            const b = $("ah-speed-" + k);
            if (b) b.setAttribute("aria-pressed", st && st[k] === false ? "false" : "true");
        });
        apiJson("/api/speed-switches").then(apply).catch(() => { /* keep the all-on look until the app answers */ });
        rows.forEach(([k]) => $("ah-speed-" + k)?.addEventListener("click", async () => {
            const b = $("ah-speed-" + k);
            const next = b.getAttribute("aria-pressed") !== "true";
            try {
                const res = await apiJson("/api/speed-switches", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ [k]: next }),
                });
                apply(res);
                clog("Saved speed switch " + k + " = " + next);
                AH.toast("Saved speed switch");
            } catch (err) {
                AH.toast("Could not save speed switch: " + (err && err.message || err), "error");
            }
        }));
    }

    // ------------------------------------------------------------------ Direction A: the conversation skin
    // Agent header rows, time dividers, "Thought for N s", the plan sheet and the boot-failure notice are all built here
    // from the chat that app.js already renders. Nothing here changes what is sent to the AI.
    const CHAT = { obs: null, timer: 0, busy: false };
    const AI_SEL = ".msg-ai, .agent-activity, .assistant-thinking, .design-cards, .ah-plan-sheet, .msg-image, .action-group, .fetch-receipt, .ah-boot-note, .action-card, .agent-req-line, .edit-card-home, .pw-handoff, .pw-card";
    const OBS_OPTS = { childList: true, subtree: true, attributes: true, attributeFilter: ["class", "hidden", "open"] };

    function fmtClock(ts) {
        try { return new Date(ts).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }); } catch (e) { return ""; }
    }
    function fmtStamp(ts, prev) {
        const d = new Date(ts);
        const same = prev && new Date(prev).toDateString() === d.toDateString();
        const today = d.toDateString() === new Date().toDateString();
        if (same || today) return fmtClock(ts);
        try { return d.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" }) + " · " + fmtClock(ts); } catch (e) { return fmtClock(ts); }
    }
    function fmtTotal(sec) {
        sec = Math.max(0, Math.round(sec));
        if (sec < 60) return `${sec} s`;
        return `${Math.floor(sec / 60)} min ${sec % 60} s`;
    }
    function stampOf(el) { return Number(el && el.dataset && el.dataset.ahT) || 0; }

    // Anything already in the chat when a session is opened has an unknown time and can never be "running".
    function sealRestoredChat() {
        const box = $("assistant-messages");
        if (!box) return;
        let n = 0;
        Array.from(box.children).forEach((el) => { if (!el.dataset.ahT) { el.dataset.ahT = "0"; n++; } });
        box.querySelectorAll(".streaming").forEach((el) => el.classList.remove("streaming"));
        box.querySelectorAll(".agent-activity-spinner, .ah-boot-note").forEach((el) => el.remove());
        // a request line saved mid-wait can never still be waiting: settle it
        box.querySelectorAll(".agent-req-line").forEach((el) => {
            if (el.dataset.state === "waiting" || el.dataset.state === "thinking") {
                el.dataset.state = "stopped";
                const t = el.querySelector(".agent-req-text");
                if (t) t.textContent = `Request ${el.dataset.n || ""} · stopped`.replace("  ", " ");
            }
        });
        box.querySelectorAll(".plan-status.sending").forEach((el) => { el.classList.remove("sending"); el.classList.add("finished"); });
        // a saved plan sheet is only a snapshot: the next pass re-derives its state from live data
        box.querySelectorAll(".ah-plan-sheet").forEach((el) => { el.dataset.restored = "1"; });
        box.querySelectorAll(".ah-run-eta").forEach((el) => el.remove());   // a saved time is stale: it is asked for again
        const nConf = box.querySelectorAll(".edit-confirm").length;
        if (nConf) clog(`Restored chat holds ${nConf} edit confirmation note(s) (${box.querySelectorAll(".edit-confirm.no").length} rejected).`);
        if (n) clog(`Restored chat sealed: ${n} saved block(s), spinners cleared; plan sheets will take their state from live data.`);
        scheduleChatSkin();
    }

    function scheduleChatSkin() {
        if (CHAT.timer) return;
        CHAT.timer = setTimeout(() => { CHAT.timer = 0; runChatSkin(); }, 90);
    }

    function runChatSkin() {
        const box = $("assistant-messages");
        if (!box || CHAT.busy) return;
        CHAT.busy = true;
        if (CHAT.obs) CHAT.obs.disconnect();
        try {
            stampNewChildren(box);
            decorateThinking(box);
            hideLegacyPlanLines(box);
            syncPlanSheets(box);
            if (paintRunEst()) runProgTicker();
            syncBootNotice(box);
            stampNewChildren(box);
            decorateTurns(box);
            syncApprovalPlaceholder(box);
        } catch (e) {
            clog("Chat skin pass failed: " + (e && e.message ? e.message : e), "warn");
        } finally {
            CHAT.busy = false;
            if (CHAT.obs) CHAT.obs.observe(box, OBS_OPTS);
            scheduleUiStateLog();
        }
    }

    let uiStateTimer = 0;
    let lastUiStateSig = "";
    function scheduleUiStateLog() {
        if (uiStateTimer) clearTimeout(uiStateTimer);
        uiStateTimer = setTimeout(() => {
            uiStateTimer = 0;
            try {
                const sid = S.activeId || "";
                const ses = (S.sessions || []).find((s) => s.id === sid);
                const title = String((ses && ses.title) || "").replace(/\s+/g, " ").trim().slice(0, 40);

                const podHost = $("ah-pod-card");
                const podShown = !!(podHost && !podHost.hidden && podHost.innerHTML.trim());
                const podTitle = podShown ? String((podHost.querySelector(".ah-pod-title, h3, strong") || {}).textContent || "").replace(/\s+/g, " ").trim() : "";
                const podSub = podShown ? String((podHost.querySelector(".ah-pod-sub") || {}).textContent || "").replace(/\s+/g, " ").trim().slice(0, 50) : "";
                const st = S.podStatus || {};
                const podGpu = String(st.gpu_label || "").split(" · ")[0].trim();
                const podReady = !!(st.comfy_ready || /\b(ready|started|generating|done)\b/i.test(podTitle));

                const box = $("assistant-messages");
                const note = box ? box.querySelector(":scope > .ah-boot-note") : null;
                const noteVis = !!(note && !note.hidden);
                const noteTxt = noteVis ? String((note.querySelector(".ah-bn-txt") || note).textContent || "").replace(/\s+/g, " ").trim().slice(0, 60) : "";
                const noteRetry = !!(noteVis && note.querySelector(".ah-bn-retry"));

                const sheets = box ? Array.from(box.querySelectorAll(".ah-plan-sheet")) : [];
                const sheetStates = sheets.map((sh) => sh.dataset.state || "unknown");
                const jobs = (S.queueJobs || []).filter((j) => jobOwner(j) === sid);
                const jobStates = jobs.map((j) => j.status || "unknown");

                const modalEls = Array.from(document.querySelectorAll("#ah-drop-modal:not([hidden]), #ah-cv-dlg.on, #ah-qr-modal.on, .ah-modal.on, [role=\"dialog\"]:not([hidden])"));
                const modals = [...new Set(modalEls.map((el) => el.id || el.className.split(/\s+/)[0] || "dialog"))];

                const sig = `ses=${sid}("${title}") | pod=${podShown ? `${podTitle}${podGpu ? `@${podGpu}` : ""}${podReady ? "[ready]" : ""}:${podSub}` : "hidden"} | bootNote=${noteVis ? `yes(retry=${noteRetry}):${noteTxt}` : "no"} | sheets=${sheets.length}[${sheetStates.join(",")}] | jobs=${jobs.length}[${jobStates.join(",")}] | modals=[${modals.join(",")}]`;
                if (sig !== lastUiStateSig) {
                    lastUiStateSig = sig;
                    AH.log("[UIState] " + sig);
                }
            } catch (e) { /* ignore UIState logger errors */ }
        }, 250);
    }

    function stampNewChildren(box) {
        const now = Date.now();
        Array.from(box.children).forEach((el) => {
            if (el.dataset.ahT === undefined && !el.matches(".ah-ag-head, .ah-day-div")) el.dataset.ahT = String(now);
        });
    }

    function decorateThinking(box) {
        box.querySelectorAll(".assistant-thinking").forEach((el) => {
            const live = el.classList.contains("streaming");
            if (live && !el.dataset.ahT0) el.dataset.ahT0 = String(Date.now());
            if (!live && el.dataset.ahT0 && !el.dataset.ahSecs) {
                el.dataset.ahSecs = String(Math.max(1, Math.round((Date.now() - Number(el.dataset.ahT0)) / 1000)));
            }
            const lab = el.querySelector(".thinking-label");
            if (!lab) return;
            const secs = Number(el.dataset.ahSecs) || 0;
            const txt = live ? "Thinking" : (secs ? `Thought for ${secs} s` : "Thought");
            if (lab.textContent !== txt) lab.textContent = txt;
        });
    }

    // The old "Plan running..." / "Plan completed" lines are replaced by the plan sheet (which reads live data).
    function hideLegacyPlanLines(box) {
        box.querySelectorAll(".plan-status").forEach((el) => { if (el.parentElement === box) el.classList.add("ah-legacy-hide"); });
        box.querySelectorAll(".agent-activity-transient, .agent-activity-transient-done").forEach((el) => {
            const t = String((el.querySelector(".agent-activity-label") || {}).textContent || "").trim();
            if (/^(Plan |Retrying the plan)/i.test(t)) el.classList.add("ah-legacy-hide");
        });
    }

    function decorateTurns(box) {
        const kids = Array.from(box.children);
        let inTurn = false;
        let lastUserT = 0;
        kids.forEach((el) => {
            if (el.classList.contains("ah-ag-head") || el.classList.contains("ah-day-div")) return;
            if (el.classList.contains("msg-user")) {
                inTurn = false;
                const t = stampOf(el);
                const prev = el.previousElementSibling;
                const hasDiv = prev && prev.classList.contains("ah-day-div");
                const need = t > 0 && (!lastUserT || t - lastUserT > 30 * 60 * 1000);
                if (need && !hasDiv) {
                    const d = document.createElement("div");
                    d.className = "ah-day-div";
                    d.dataset.ahFor = String(t);
                    d.innerHTML = `<span></span>${esc(fmtStamp(t, lastUserT))}<span></span>`;
                    box.insertBefore(d, el);
                } else if (!need && hasDiv) {
                    prev.remove();
                }
                if (t > 0) lastUserT = t;
                return;
            }
            if (el.matches(AI_SEL) && !el.classList.contains("ah-legacy-hide") && !el.hidden) {
                if (!inTurn) {
                    inTurn = true;
                    const prev = el.previousElementSibling;
                    if (!(prev && prev.classList.contains("ah-ag-head"))) {
                        const h = document.createElement("div");
                        h.className = "ah-ag-head";
                        const t = stampOf(el);
                        h.innerHTML =
                            `<span class="ah-ag-av">${SVG_SPARK}</span><span class="ah-ag-name">Agent</span>` +
                            `<span class="ah-ag-time">${t > 0 ? "· " + esc(fmtClock(t)) : ""}</span><span class="ah-ag-live" hidden><span class="ah-ps-pulse" aria-hidden="true"></span>Writing</span>` +
                            `<span class="ah-ag-acts">` +
                            `<button type="button" data-ah-act="copy" aria-label="Copy this reply" title="Copy this reply"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><rect x="8" y="8" width="12" height="12" rx="3"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/></svg></button>` +
                            `<button type="button" data-ah-act="prompt" aria-label="See the exact prompt sent" title="See the exact prompt sent"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M8 7l-5 5 5 5M16 7l5 5-5 5"/></svg></button>` +
                            `</span>`;
                        box.insertBefore(h, el);
                    }
                }
            }
        });
        // the "Writing" pulse sits on the newest agent header while a reply is streaming
        const all = Array.from(box.querySelectorAll(":scope > .ah-ag-head"));
        const busy = !!(window.__chatState && window.__chatState.isSessionBusy && window.__chatState.isSessionBusy(S.activeId || "default"));
        all.forEach((h, i) => {
            const live = h.querySelector(".ah-ag-live");
            if (live) live.hidden = !(busy && i === all.length - 1);
        });
    }

    function wireChatActions(box) {
        box.addEventListener("click", (e) => {
            const btn = e.target.closest("[data-ah-act]");
            if (btn) {
                const head = btn.closest(".ah-ag-head");
                if (!head) return;
                const act = btn.dataset.ahAct;
                const turn = [];
                for (let n = head.nextElementSibling; n && !n.matches(".msg-user, .ah-ag-head, .ah-day-div"); n = n.nextElementSibling) turn.push(n);
                if (act === "copy") {
                    const text = turn.flatMap((n) => n.classList.contains("msg-ai") ? [n] : n.classList.contains("pw-card") ? Array.from(n.querySelectorAll(".msg-ai")) : []).map((n) => (n.innerText || n.textContent || "").trim()).filter(Boolean).join("\n\n");
                    if (!text) { AH.toast("There is no reply text to copy in this turn.", "error"); return; }
                    const done = () => { AH.toast("Reply copied.", "success"); clog(`Copied the agent reply (${text.length} characters).`); };
                    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(done, () => AH.toast("Could not copy the reply.", "error"));
                    else AH.toast("Copy is not available here.", "error");
                } else if (act === "prompt") {
                    let u = head.previousElementSibling;
                    while (u && !u.classList.contains("msg-user")) u = u.previousElementSibling;
                    if (u) { u.click(); clog("Opened the exact prompt for this turn."); }
                    else AH.toast("There is no prompt for this reply.", "error");
                }
                return;
            }
            const open = e.target.closest("[data-ah-open]");
            if (open) { openOutputInViewer(open.dataset.ahOpen, {}); return; }
            const nm = e.target.closest("[data-ah-ps-row]");
            if (nm) { togglePlanRow(nm); return; }
            const tg = e.target.closest("[data-ah-ps-toggle]");
            if (tg) {
                const sh = tg.closest(".ah-plan-sheet");
                if (!sh) return;
                const on = sh.dataset.det !== "1";
                sh.dataset.det = on ? "1" : "0";
                tg.setAttribute("aria-expanded", on ? "true" : "false");
                clog(`Plan sheet "About this plan" ${on ? "opened" : "closed"}.`);
                return;
            }
            const ps = e.target.closest("[data-ah-ps]");
            if (ps) {
                const sh = ps.closest(".ah-plan-sheet");
                const card = sh && sh._approvalCard;
                const kind = ps.dataset.ahPs;
                if (kind === "change") {
                    const inp = $("assistant-input");
                    if (inp) { inp.focus(); clog("Change requested on the plan sheet: the composer is ready for the changes."); }
                    return;
                }
                if (!card || !card.isConnected) { AH.toast("This plan is no longer waiting for approval.", "error"); return; }
                const re = kind === "approve" ? /approve/i : /deny|cancel/i;
                const real = Array.from(card.querySelectorAll("button")).find((b) => re.test(b.textContent || "") && !b.disabled);
                if (real) { clog(`Plan sheet ${kind}: clicking the real "${(real.textContent || "").trim()}" button.`); real.click(); }
                else AH.toast("The plan's own button is not available right now.", "error");
                scheduleChatSkin();
            }
        });
    }

    function syncApprovalPlaceholder(box) {
        const inp = $("assistant-input");
        if (!inp) return;
        const waiting = !!box.querySelector('.ah-plan-sheet[data-state="approval"]');
        const want = waiting ? "Ask for changes before approving…" : "Message the agent…";
        if (inp.placeholder !== want) inp.placeholder = want;
    }

    // ---- boot-failure notice (the old yellow banner, restyled, with the existing Retry)
    function syncBootNotice(box) {
        const st = S.podStatus || {};
        const stStatus = String(st.status || "").toLowerCase();
        let note = box.querySelector(":scope > .ah-boot-note");
        if (st.comfy_ready === true) {
            if (note) note.remove();
            return;
        }
        const banner = Array.from(document.querySelectorAll(".boot-stall-banner")).find((b) => !b.hidden);
        if (!banner) {
            // Keep an existing boot-failure notice visible after the pod terminates (offline/idle/terminating)
            // so the Retry button stays clickable; only clear when a new pod starts booting cleanly.
            if (note && !["offline", "idle", "terminating"].includes(stStatus)) note.remove();
            return;
        }
        const raw = String((banner.querySelector(".boot-stall-text") || {}).textContent || "").replace(/^[^A-Za-z0-9]+/, "").trim();
        if (!raw) { if (note) note.remove(); return; }
        const gpu = String(st.gpu_label || "").split(" · ")[0];
        const cloud = st.cloud_type ? String(st.cloud_type) : "";
        const m = raw.match(/^(.*?[.!?])(\s+[\s\S]*)?$/);
        const first = m ? m[1] : raw;
        const rest = ((m && m[2]) || "").trim();
        const where = gpu && cloud ? `${gpu} · ${cloud.charAt(0).toUpperCase()}${cloud.slice(1).toLowerCase()}.` : (gpu ? gpu + "." : "");
        const sub = [where, rest].filter(Boolean).join(" ");
        const sig = first + "|" + sub;
        if (note && note.dataset.sig === sig) return;
        if (!note) {
            note = document.createElement("div");
            note.className = "ah-boot-note";
            note.setAttribute("role", "alert");
            box.appendChild(note);
            clog(`Boot-failure notice shown in the chat: ${first}`, "warn");
        }
        note.dataset.sig = sig;
        note.innerHTML =
            `<svg class="ah-bn-ico" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 7.5v5.5M12 16.5v.01"/></svg>` +
            `<div class="ah-bn-txt"><strong>${esc(first)}</strong> <span>${esc(sub)}</span></div>` +
            `<button type="button" class="ah-bn-retry" data-ah-bn="retry">Retry</button>`;
    }

    // ---- plan sheet ---------------------------------------------------------------------------------------------
    const MODEL_EXT = /\.(safetensors|ckpt|pt|pth|gguf|bin)$/i;
    function modelLabel(t) {
        t = String(t || "").toLowerCase();
        if (/lora/.test(t)) return "LoRA";
        if (/clip[ _-]?vision/.test(t)) return "Image encoder";
        if (/text[ _-]?encoder|clip/.test(t)) return "Text encoder";
        if (/vae/.test(t)) return "VAE";
        if (/upscale/.test(t)) return "Upscaler";
        if (/control[ _-]?net/.test(t)) return "ControlNet";
        if (!t || /checkpoint|diffusion|unet|gguf|^(base( model)?|models?)$/.test(t)) return "Base";
        return "Other file";
    }
    function parseModelLines(txt) {
        const out = [];
        String(txt || "").split("\n").forEach((line) => {
            line = line.trim();
            if (!line || line === "(none)") return;
            const m = line.match(/^(.*?)(?:\s*\[([^\]]*)\])?(?:\s*@\s*(-?[\d.]+))?$/);
            if (!m) return;
            out.push({ file: m[1].trim(), type: (m[2] || "").trim(), strength: m[3] || "" });
        });
        return out;
    }
    function modelsBoxHtml(models) {
        if (!models.length) return "";
        return `<div class="ah-ps-models"><p class="ah-ps-k">Models</p>` + models.map((m) =>
            `<div class="ah-ps-ml"><span class="ah-ps-ml-t">${esc(modelLabel(m.type))}</span>` +
            `<span class="ah-ps-ml-n" title="${esc(m.file)}">${esc(m.file.replace(MODEL_EXT, ""))}</span>` +
            (m.strength && isFinite(Number(m.strength)) ? `<span class="ah-ps-ml-s">${esc(Number(m.strength).toFixed(2))}</span>` : "") + `</div>`).join("") + `</div>`;
    }

    // "16:9" -> [16, 9]
    function aspectPair(text) {
        const m = String(text || "").match(/^\s*(\d+(?:\.\d+)?)\s*:\s*(\d+(?:\.\d+)?)/);
        return m && Number(m[1]) > 0 && Number(m[2]) > 0 ? [Number(m[1]), Number(m[2])] : null;
    }

    function planCardItems(pc) {
        const details = Array.from(pc.querySelectorAll(":scope > details.plan-image"));
        let nbCount = 0;
        return (pc._imageJobs || []).map((s, i) => {
            const act = (s && s.action) || {};
            const p = act.params || {};
            const det = details[i];
            const rows = {};
            if (det) det.querySelectorAll(".plan-image-row").forEach((r) => {
                const k = (r.querySelector(".plan-image-key") || {}).textContent || "";
                rows[k] = (r.querySelector(".plan-image-val") || {}).textContent || "";
            });
            const label = det ? String((det.querySelector(".plan-image-label") || {}).textContent || "").trim() : "";
            const w = Number(p.width || act.width) || 0, h = Number(p.height || act.height) || 0;
            const shape = w && h ? [w, h] : (aspectPair(act.aspect_ratio || p.aspect_ratio) || [0, 0]);
            return {
                // Nano Banana jobs are numbered among themselves by the server (plan_index)
                nbIndex: act.type === "generate_nano_banana" ? nbCount++ : -1,
                w: shape[0], h: shape[1], video: Number(p.frames || act.frames) > 0,
                name: (act.job_name && String(act.job_name).trim()) || (act.post_title && String(act.post_title).trim()) || label || `Image ${i + 1}`,
                size: w && h ? `${w} × ${h}` : (p.resolution ? String(p.resolution).replace(/x/i, " × ") : ""),
                landscape: shape[0] > shape[1],
                prompt: rows["Prompt"] || "", avoid: rows["Negative prompt"] || "", settings: rows["Settings"] || "",
                models: parseModelLines(rows["Models"] || ""),
            };
        });
    }

    function approvalItems(card) {
        return Array.from(card.querySelectorAll(".plan-list li")).map((li, i) => {
            const t = li.firstChild ? String(li.firstChild.textContent || "").trim() : String(li.textContent || "").trim();
            return { name: t.replace(/^\d+\.\s*/, "") || `Step ${i + 1}`, nbIndex: -1, w: 0, h: 0, video: false, size: "", landscape: false, prompt: "", avoid: "", settings: "", models: [] };
        });
    }

    // Which job belongs to which plan row. Reliable keys first (the job id seen before, name + prompt, the Nano
    // Banana number, name, prompt). Creation order is used only when the rows and jobs left over are equally many;
    // otherwise a row stays waiting rather than showing another picture. `sure[i]` marks a reliable match.
    function assignJobs(items, jobs, prior) {
        const used = new Set();
        const res = items.map(() => null);
        const norm = (t) => String(t || "").replace(/\s+/g, " ").trim();
        const named = (x, it) => !!(x.params && ((x.params.job_name && String(x.params.job_name).trim() === it.name) || (x.params.post_title && String(x.params.post_title).trim() === it.name)));
        const prompted = (x, it) => { const p = norm(it.prompt); return !!p && p !== "(not set)" && norm(x.params && x.params.prompt) === p; };
        const pass = (ok) => items.forEach((it, i) => {
            if (res[i]) return;
            const j = jobs.find((x) => !used.has(x) && ok(x, it, i));
            if (j) { used.add(j); res[i] = j; }
        });
        pass((x, it, i) => !!(prior && prior[i] && prior[i].jid && prior[i].name === it.name && x.job_id === prior[i].jid));
        pass((x, it) => named(x, it) && prompted(x, it));
        pass((x, it) => it.nbIndex >= 0 && x.source === "nano_banana" && x.plan_index === it.nbIndex);
        pass(named);
        pass(prompted);
        res.sure = res.map((r) => !!r);
        const rest = jobs.filter((j) => !used.has(j)).sort((a, b) => (a.created_at || 0) - (b.created_at || 0));
        if (rest.length === res.filter((r) => !r).length) res.forEach((r, i) => { if (!r) res[i] = rest.shift(); });
        return res;
    }

    function runEndedEarly(runId) { return !!(runId && S.runErr && S.runErr[runId]); }

    function rowModel(it, job, alive) {
        const r = { name: it.name, size: it.size, landscape: it.landscape, st: "none", text: "", pct: 0, thumb: "", file: "", date: "", dur: 0, error: "",
            ratio: (job && jobRatio(job)) || (it.w > 0 && it.h > 0 ? [it.w, it.h] : null),
            video: !!(it.video || (job && isVideoJob(job))), nb: !!(job && job.source === "nano_banana") || it.nbIndex >= 0, prev: "", jid: "" };
        if (!job) { r.st = alive ? "queued" : "none"; r.text = alive ? "Queued" : "Not run"; return r; }
        const st = String(job.status || "").toLowerCase();
        const dur = genSecs(job);
        if (st === "done") {
            r.st = "done"; r.dur = dur; r.text = dur ? `Done · ${dur} s` : "Done";
            const f = job.output_files && job.output_files[0] ? String(job.output_files[0]) : "";
            const u = buildOutputUrls(f, job.date, job.finished_at || job.created_at);
            r.thumb = job._thumbUrl || u.thumbUrl; r.file = u.name; r.date = u.date;
        } else if (st === "generating" || (st === "preparing" && !isWaitingJob(job))) {
            const d = liveDetail(job);
            r.st = "live"; r.pct = d.pct;
            r.text = d.step ? `Step ${d.step}` : (d.stage || "Working");
            // the same live preview picture the Current job box and the Outputs cards use
            if (!r.nb && job.prompt_id && providerProfile((S.podStatus || {}).provider).preview) {
                r.prev = `/api/preview/latest?prompt_id=${encodeURIComponent(job.prompt_id)}&t=${Math.floor(Date.now() / 2000)}`;
            }
        }
        else if (st === "failed" || st === "error" || st === "cancelled") {
            // stopped on purpose (the pod was shut down) is neutral, not a red failure
            const calm = st === "cancelled" || /^cancelled\b/i.test(String(job.error || ""));
            r.st = calm ? "none" : "failed"; r.text = calm ? "Cancelled" : "Failed"; r.error = String(job.error || "");
        }
        else { r.st = "queued"; r.text = "Queued"; }
        return r;
    }

    const PS_ICO = (d) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
    const PS_ICO_IMAGE = PS_ICO(`<rect x="3" y="4" width="18" height="16" rx="3"/><circle cx="9" cy="10" r="1.6"/><path d="M4 18l5-5 4 4 3-3 4 4"/>`);
    const PS_ICO_VIDEO = PS_ICO(`<rect x="3" y="6" width="13" height="12" rx="3"/><path d="M16 10l5-3v10l-5-3z"/>`);
    const PS_ICO_WARN = PS_ICO(`<path d="M12 4l9 16H3z"/><path d="M12 10v4M12 17v.5"/>`);
    const PS_CHEV = `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>`;

    // The picture box of one row or finished tile, always in the picture's own shape (bounded): the finished picture,
    // or a placeholder that says what is happening. A broken picture is hidden and the placeholder under it shows.
    function picHtml(r, i, grid) {
        const wh = r.ratio || (r.video ? [16, 9] : r.landscape ? [3, 2] : [1, 1]);
        const q = Math.max(0.5625, Math.min(16 / 9, wh[0] / wh[1]));
        const size = grid ? `aspect-ratio:${q.toFixed(4)}` : `width:${q >= 1 ? 48 : Math.round(48 * q)}px;height:${q >= 1 ? Math.round(48 / q) : 48}px`;
        const done = r.st === "done" && !!r.thumb;
        const kind = done ? "done" : r.st === "live" ? (r.nb ? "nb" : "live") : r.st === "failed" ? "failed" : "wait";
        const pct = Math.max(0, Math.min(100, Math.round(r.pct || 0)));
        const under = kind === "failed" ? PS_ICO_WARN
            : kind === "live" ? `<span class="ah-ps-ring" style="--p:${pct}"><b>${pct}%</b></span>`
            : `${r.video ? PS_ICO_VIDEO : PS_ICO_IMAGE}<b>${i + 1}</b>`;
        const src = done ? r.thumb : (kind === "live" ? r.prev : "");
        const vid = done && isVideoThumb(src) ? ` draggable="false"` : "";
        const inner = `<span class="ah-ps-ph">${under}</span>` +
            (src ? `<img src="${esc(src)}" alt=""${done ? ` loading="lazy"` : ""}${vid} onload="this.classList.remove('broken')" onerror="this.classList.add('broken')">` : "");
        const cls = `ah-ps-pic ${kind}${grid ? " tile" : ""}`;
        if (done) return `<button type="button" class="${cls}" style="${size}" data-ah-open="${esc(r.file)}" aria-label="Open ${esc(r.name)} in the viewer">${inner}</button>`;
        const what = kind === "failed" ? "failed" : kind === "wait" ? "not made yet" : kind === "nb" ? "generating" : `generating, ${pct}%`;
        return `<span class="${cls}" style="${size}" role="img" aria-label="${esc(r.video ? "Video" : "Picture")} ${i + 1}: ${what}">${inner}</span>`;
    }

    // mode: "approval", "run", or "names" (the finished card, whose pictures are in the grid above).
    // `ui` = { id, open: Set of row numbers, info: the per-image details html for each row }.
    function sheetRowsHtml(rows, mode, ui) {
        return rows.map((r, i) => {
            let th = "";
            if (mode === "approval") th = `<span class="ah-ps-num">${i + 1}</span>`;
            else if (mode !== "names") th = `<span class="ah-ps-slot">${picHtml(r, i, false)}</span>`;
            let st;
            if (mode === "approval") st = r.size ? `<span class="ah-ps-st dim">${esc(r.size)}</span>` : "";
            else if (r.st === "live") st = `<span class="ah-ps-st live"><span class="ah-ps-mini"><i style="width:${Math.max(4, Math.min(100, r.pct))}%"></i></span>${esc(r.text)}</span>`;
            else st = `<span class="ah-ps-st ${esc(r.st)}"${r.error ? ` title="${esc(r.error)}"` : ""}>${esc(r.text)}</span>`;
            const info = ui.info[i] || "", open = !!info && ui.open.has(i), pid = `${ui.id}-${i}`;
            const name = info
                ? `<button type="button" class="ah-ps-name" data-ah-ps-row="${i}" aria-expanded="${open}" aria-controls="${pid}"><span>${esc(r.name)}</span>${PS_CHEV}</button>`
                : `<span class="ah-ps-name">${esc(r.name)}</span>`;
            return `<li class="ah-ps-row" data-st="${esc(r.st)}">${th}${name}${st}${info ? `<div class="ah-ps-info${open ? " open" : ""}" id="${pid}"><div class="ah-ps-info-clip"><div class="ah-ps-info-in">${info}</div></div></div>` : ""}</li>`;
        }).join("");
    }

    function openRows(sh) { return new Set(String(sh.dataset.open || "").split(",").filter(Boolean).map(Number)); }

    function togglePlanRow(btn) {
        const sh = btn.closest(".ah-plan-sheet");
        if (!sh) return;
        const i = Number(btn.dataset.ahPsRow), set = openRows(sh);
        const on = !set.has(i);
        if (on) set.add(i); else set.delete(i);
        sh.dataset.open = Array.from(set).join(",");
        btn.setAttribute("aria-expanded", String(on));
        const panel = btn.parentElement.querySelector(".ah-ps-info");
        if (panel) panel.classList.toggle("open", on);
        sh._top = "";
        clog(`Plan sheet: details of image ${i + 1} ${on ? "opened" : "closed"}.`);
    }

    // Brings `old`'s children to match `fresh`'s, keeping the nodes that did not change, so an open prompt, a text
    // selection, focus and pictures survive the progress ticks. The run-time line is added from outside: left alone.
    function morphKids(old, fresh) {
        const have = Array.from(old.childNodes).filter((n) => !(n.classList && n.classList.contains("ah-run-eta")));
        const want = Array.from(fresh.childNodes);
        want.forEach((n, i) => {
            const o = have[i];
            if (!o) old.appendChild(n);
            else if (o.nodeName !== n.nodeName) old.replaceChild(n, o);
            else if (o.nodeType !== 1) { if (o.nodeValue !== n.nodeValue) o.nodeValue = n.nodeValue; }
            else {
                // a picture that failed stays hidden as long as it is the same picture
                if (o.nodeName === "IMG" && o.classList.contains("broken") && o.getAttribute("src") === n.getAttribute("src")) n.setAttribute("class", o.getAttribute("class"));
                Array.from(o.attributes).forEach((a) => { if (!n.hasAttribute(a.name)) o.removeAttribute(a.name); });
                Array.from(n.attributes).forEach((a) => { if (o.getAttribute(a.name) !== a.value) o.setAttribute(a.name, a.value); });
                morphKids(o, n);
            }
        });
        have.slice(want.length).forEach((n) => n.remove());
    }

    function sheetDetailsHtml(items) {
        return items.map((it) => {
            const kv = (k, v) => (v ? `<div class="ah-ps-kv"><span class="ah-ps-k">${k}</span><span class="ah-ps-v">${esc(v)}</span></div>` : "");
            return `<div class="ah-ps-item"><div class="ah-ps-item-h">${esc(it.name)}</div>` +
                kv("Prompt", it.prompt) + kv("Avoid", it.avoid) + modelsBoxHtml(it.models) + kv("Settings", it.settings) + `</div>`;
        }).join("");
    }

    // The main model for the plan header: a diffusion model / unet / checkpoint first, then any other "Base" entry.
    // Never a LoRA, and never a line that still carries "[type]" or "@strength" text (a mis-read line).
    function sheetModelName(items) {
        const ok = (m) => m && m.file && !/[\[\]@]/.test(m.file) && !/lora/i.test(String(m.type || "")) && /^base$/i.test(modelLabel(m.type));
        const pick = (re) => {
            for (const it of items) for (const m of it.models) if (ok(m) && re.test(String(m.type || ""))) return m.file.replace(MODEL_EXT, "");
            return "";
        };
        return pick(/diffusion|unet/i) || pick(/checkpoint|base/i) || pick(/./) || pick(/^$/);
    }

    function ensureSheet(box, host) {
        let sh = host._ahSheet;
        if (sh && sh.isConnected) return sh;
        const rid = aliasRun((host && (host._runId || (host.dataset && host.dataset.runId))) || "");
        const sheets = Array.from(box.querySelectorAll(".ah-plan-sheet"));
        const existing = rid
            ? sheets.find((el) => aliasRun(el.dataset.run || "") === rid)
            : sheets.find((el) => el.dataset.restored === "1" && !el._ahHostBound);
        if (existing) {
            delete existing.dataset.restored;
            existing._ahHostBound = true;
            host._ahSheet = existing;
            return existing;
        }
        sh = document.createElement("section");
        sh.className = "ah-plan-sheet ah-ps-enter";
        sh.dataset.state = "running";
        sh.dataset.det = "0";
        sh.dataset.ahT = String(Date.now());
        sh.setAttribute("aria-label", "Plan");
        sh.innerHTML =
            `<div class="ah-ps-top"></div>` +
            `<button type="button" class="ah-ps-toggle" data-ah-ps-toggle aria-expanded="false" hidden>About this plan<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg></button>` +
            `<div class="ah-ps-det-wrap"><div class="ah-ps-det"></div></div>`;
        // the design cards the AI just wrote for this plan live under the sheet's "About this plan" (collapsed by default)
        const designs = [];
        let n = box.lastElementChild;
        while (n && !n.classList.contains("msg-user")) {
            if (n.classList.contains("design-cards")) designs.unshift(n);
            else if (n.classList.contains("pw-card")) designs.unshift(...n.querySelectorAll(".design-cards"));
            n = n.previousElementSibling;
        }
        box.appendChild(sh);
        host._ahSheet = sh;
        sh._designs = designs;
        setTimeout(() => sh.classList.remove("ah-ps-enter"), 700);
        clog("Plan sheet added to the chat.");
        return sh;
    }

    function syncPlanSheets(box) {
        const planCards = Array.from(document.querySelectorAll("#chat-gen-list .plan-card, #assistant-messages .plan-card"));
        const pending = getPendingApprovalCards();
        const claimed = new Set();
        const bindings = [];
        const sid = S.activeId;
        planCards.forEach((pc) => {
            if (!pc._ahOwner) pc._ahOwner = sid;
            if (pc._ahOwner !== sid) return;
            bindings.push({ host: pc, pc, approval: null });
        });
        pending.forEach((it) => {
            let b = null;
            if (it.pc.classList.contains("plan-card")) b = bindings.find((x) => x.pc === it.pc);
            if (!b) {
                const rid = it.pc.dataset.runId || "";
                // a binding made for an approval card alone has pc = null (the 2026-12-21 "reading '_runId'" crash)
                b = bindings.find((x) => !claimed.has(x) && x.pc && x.pc._runId && rid && x.pc._runId === rid)
                    || bindings.slice().reverse().find((x) => !claimed.has(x) && x.pc && !x.pc._runId && !x.approval);
            }
            if (b) { b.approval = it; claimed.add(b); }
            else {
                if (!it.pc._ahOwner) it.pc._ahOwner = sid;
                if (it.pc._ahOwner === sid) bindings.push({ host: it.pc, pc: null, approval: it });
            }
        });
        const jobsAll = collectTimelineGroups().allJobs;
        const live = new Set();
        bindings.forEach((b) => {
            try { const sh = ensureSheet(box, b.host); live.add(sh); updateSheet(sh, b, jobsAll); }
            catch (e) { clog("Plan sheet update failed: " + (e && e.message ? e.message : e), "warn"); }
        });
        // saved sheets (restored from the session): refresh from live data, never trust the saved state
        box.querySelectorAll(":scope > .ah-plan-sheet").forEach((sh) => {
            if (live.has(sh)) return;
            let snap = null;
            try { snap = JSON.parse(sh.dataset.snap || "null"); } catch (e) { snap = null; }
            try { updateSheet(sh, { host: null, pc: null, approval: null, snap }, jobsAll); }
            catch (e) { clog("Saved plan sheet update failed: " + (e && e.message ? e.message : e), "warn"); }
        });
    }

    function updateSheet(sh, b, jobsAll) {
        const pc = b.pc;
        let saved = null;   // what this sheet last showed (travels with the saved chat)
        try { saved = JSON.parse(sh.dataset.snap || "null"); } catch (e) { saved = null; }
        // a restored plan card has lost its plan data: fall back to what the sheet saved
        const snap = b.snap || (!b.approval && !(pc && pc._imageJobs && pc._imageJobs.length) ? saved : null);
        let items = [];
        if (pc && pc._imageJobs && pc._imageJobs.length) items = planCardItems(pc);
        else if (b.approval) items = approvalItems(b.approval.pc);
        else if (snap && Array.isArray(snap.rows)) items = snap.rows.map((r) => ({ name: r.name, size: r.size || "", landscape: !!r.landscape, nbIndex: -1, w: r.ratio ? r.ratio[0] : 0, h: r.ratio ? r.ratio[1] : 0, video: !!r.video, prompt: "", avoid: "", settings: "", models: [] }));
        const rawRun = (pc && pc._runId) || (b.approval && b.approval.pc.dataset.runId) || (snap && snap.runId) || sh.dataset.run || "";
        const runId = aliasRun(rawRun);
        if (runId && sh.dataset.run !== runId) sh.dataset.run = runId;
        let jobs = runId ? jobsAll.filter((j) => String(aliasRun(j.run_id)) === String(runId)) : [];
        if (!jobs.length && runId) {
            const nbJobs = _nbList().filter((c) => c && c.run_id && String(aliasRun(c.run_id)) === String(runId));
            if (nbJobs.length) {
                jobs = nbJobs.map((c) => {
                    const st = String(c.status || "").toLowerCase();
                    const mappedStatus = st === "running" ? (String(c.stage || "").toLowerCase() === "starting" ? "preparing" : "generating") : st;
                    const files = Array.isArray(c.files) && c.files.length ? c.files : (c.relative_path ? [c.relative_path] : []);
                    return {
                        job_id: c.job_id || ("nb_" + c.plan_index),
                        plan_index: Number(c.plan_index),
                        run_id: c.run_id,
                        source: "nano_banana",
                        status: mappedStatus,
                        output_files: files,
                        started_at: c.started_at ? c.started_at / 1000 : 0,
                        finished_at: c.finished_at ? c.finished_at / 1000 : 0,
                        created_at: c.started_at ? c.started_at / 1000 : 0,
                        error: c.error || "",
                        params: { job_name: c.user_request || "", post_title: "" },
                    };
                });
            }
        }
        // Film re-renders (quick previews, finals, single-shot re-renders) are new jobs of the SAME film: count them
        // with this plan even if their run id was lost, and say in plain words what the film is doing.
        const filmGroups = Array.from(new Set(jobs.map((j) => String((j.params && j.params.scene_group) || "")).filter(Boolean)));
        if (filmGroups.length) {
            const have = new Set(jobs);
            jobsAll.forEach((j) => { if (!have.has(j) && filmGroups.includes(String((j.params && j.params.scene_group) || ""))) jobs.push(j); });
        }
        let filmTxt = "";
        try { filmTxt = (!runEndedEarly(runId) && filmGroups.length && window.AHTimeline && window.AHTimeline.activityText) ? window.AHTimeline.activityText(filmGroups) : ""; } catch (e) { filmTxt = ""; }
        // The agent run itself ended with an error (agent_run_done): nothing of this plan is still going to run, whatever a
        // stale job or the film timeline still says. Unfinished rows say Failed / Not run instead of "Rendering…".
        // If auto-retry recovered the run and created live or completed jobs, clear the stale runErr so the sheet updates.
        if (runId && S.runErr && S.runErr[runId] && jobs.some((j) => {
            const st = String(j.status || "").toLowerCase();
            return JOB_LIVE.includes(st) || st === "done";
        })) {
            delete S.runErr[runId];
        }
        const runEnded = !!(runId && S.runErr && S.runErr[runId]);
        const liveJobs = !runEnded && jobs.some((j) => JOB_LIVE.includes(String(j.status || "").toLowerCase()));
        const runActive = !runEnded && !!(pc && window.__agentPlanCards && window.__agentPlanCards.has(pc));
        const approving = !!b.approval;
        sh._approvalCard = b.approval ? b.approval.pc : null;
        const denied = !approving && !!(pc && pc._runId && Array.from(document.querySelectorAll(".action-card[data-run-id]")).some((c) => c.dataset.runId === pc._runId && c.querySelector(".action-status.no")));
        const alive = liveJobs || runActive || !!filmTxt;
        const assigned = assignJobs(items, jobs, saved && saved.rows);
        let rows = items.map((it, i) => {
            const r = rowModel(it, assigned[i], alive);
            r.jid = assigned.sure[i] ? assigned[i].job_id || "" : "";
            return r;
        });
        if (runEnded) {
            const why = String(S.runErr[runId] || "");
            rows = rows.map((r) => (r.st === "live" ? Object.assign({}, r, { st: "failed", text: "Stopped", pct: 0, error: why })
                : r.st === "queued" || r.st === "none" ? Object.assign({}, r, { st: "none", text: "Not run", pct: 0, error: why }) : r));
        }
        if (!(pc && pc._imageJobs && pc._imageJobs.length) && !approving && snap && Array.isArray(snap.rows) && !jobs.length) {
            // nothing live is known about this run: keep what was finished, call the rest "Not finished"
            rows = snap.rows.map((r) => (r.st === "done" ? Object.assign({}, r) : Object.assign({}, r, { st: r.st === "failed" ? "failed" : "none", text: r.st === "failed" ? "Failed" : "Not finished", pct: 0 })));
        }
        const total = rows.length;
        const nDone = rows.filter((r) => r.st === "done").length;
        const nFail = rows.filter((r) => r.st === "failed").length;
        const nLive = rows.filter((r) => r.st === "live").length;
        const planFailed = !!(pc && pc.querySelector(".plan-status.failed"));
        let state;
        if (approving) state = "approval";
        else if (denied) state = "denied";
        else if (alive) state = "running";
        else if (total && nDone === total) state = "finished";
        else if ((nFail && !nDone) || planFailed) state = "failed";
        else if (nDone) state = "mixed";
        else state = "ended";
        // times
        const dones = jobs.filter((j) => String(j.status || "").toLowerCase() === "done");
        let totalSecs = 0;
        if (dones.length) {
            // generation time only, and only when every finished result has one (a partial sum would be wrong)
            const each = dones.map(genSecs);
            if (each.every(Boolean)) totalSecs = each.reduce((a, b) => a + b, 0);
        } else if (snap && snap.total) totalSecs = snap.total;
        const _snapModel = snap && snap.model && !/[\[\]@]/.test(String(snap.model)) ? String(snap.model) : "";
        const model = sheetModelName(items) || _snapModel;
        const nVidSheet = (assigned || []).filter((j) => j && isVideoJob(j)).length;
        const meta = [mediaCountText(total - nVidSheet, nVidSheet) || `${total} image${total === 1 ? "" : "s"}`, model].filter(Boolean).join(" · ");
        let chip;
        if (state === "approval") chip = `<span class="ah-ps-chip warn">Needs approval</span>`;
        else if (state === "running") chip = `<span class="ah-ps-chip run"><span class="ah-ps-pulse" aria-hidden="true"></span>Running${total ? ` · ${nDone} of ${total}` : ""}</span>`;
        else if (state === "finished") chip = `<span class="ah-ps-chip ok">${SVG_CHECK}Finished</span>`;
        else if (state === "failed") chip = `<span class="ah-ps-chip bad">Failed</span>`;
        else if (state === "denied") chip = `<span class="ah-ps-chip dim">Denied</span>`;
        else if (state === "mixed") chip = `<span class="ah-ps-chip dim">Finished · ${nDone} of ${total}${nFail ? `, ${nFail} failed` : ""}</span>`;
        else chip = `<span class="ah-ps-chip dim">Plan ended</span>`;
        const pctAll = total ? Math.round(((nDone + (nLive ? 0.5 : 0)) / total) * 100) : 0;
        // Per-image details: built from the plan card and kept (hidden) in .ah-ps-det, so a saved sheet keeps them.
        // The same blocks are what older saved cards hold. Design cards are the "About this plan" part.
        const toggle = sh.querySelector(".ah-ps-toggle");
        const det = sh.querySelector(".ah-ps-det");
        if (!sh._dw) sh._dw = det.querySelector(":scope > .ah-ps-designs");
        if (pc && pc._imageJobs && pc._imageJobs.length) {
            const dhtml = sheetDetailsHtml(items);
            if (sh._designs && sh._designs.length && !sh._dw) {
                sh._dw = document.createElement("div");
                sh._dw.className = "ah-ps-designs";
                sh._designs.forEach((n) => sh._dw.appendChild(n));
            }
            if (sh._dets !== dhtml) {
                sh._dets = dhtml;
                det.innerHTML = dhtml;
                if (sh._dw) det.insertBefore(sh._dw, det.firstChild);
            }
        }
        const hasAbout = !!det.querySelector(":scope > .ah-ps-designs");
        if (toggle.firstChild && toggle.firstChild.nodeValue !== "About this plan") toggle.firstChild.nodeValue = "About this plan";
        if (toggle.hidden === hasAbout) toggle.hidden = !hasAbout;
        const wrap = sh.querySelector(".ah-ps-det-wrap");
        if (wrap.hidden === hasAbout) wrap.hidden = !hasAbout;
        const ui = {
            id: `ahps-${sh.dataset.ahT || "0"}`,
            open: openRows(sh),
            info: Array.from(det.querySelectorAll(":scope > .ah-ps-item")).map((el) => {
                const copy = el.cloneNode(true);
                copy.querySelectorAll(".ah-ps-item-h").forEach((h) => h.remove());
                return copy.innerHTML;
            }),
        };
        let top = "";
        if (state === "finished") {
            top += `<div class="ah-ps-head"><span class="ah-ps-okico">${SVG_CHECK}</span><span class="ah-ps-title">Plan finished</span><span class="ah-ps-meta right">${nDone} of ${total}${totalSecs ? " · " + esc(fmtTotal(totalSecs)) : ""}</span></div>`;
            top += `<div class="ah-ps-thumbs">` + rows.map((r, i) => picHtml(r, i, true)).join("") + `</div>`;
            top += `<ul class="ah-ps-rows">${sheetRowsHtml(rows, "names", ui)}</ul>`;
            top += `<p class="ah-ps-note">Pictures open in the viewer; full stats are on the pod card in Outputs.</p>`;
        } else {
            top += `<div class="ah-ps-head"><span class="ah-ps-title">Plan</span><span class="ah-ps-meta">${esc(meta)}</span>${chip}</div>`;
            if (state === "running") top += `<div class="ah-ps-bar" role="progressbar" aria-valuenow="${pctAll}" aria-valuemin="0" aria-valuemax="100"><i style="width:${pctAll}%"></i></div>`;
            if (state === "running" && filmTxt) top += `<p class="ah-ps-note">${esc(filmTxt)}…</p>`;
            if (total) top += `<ul class="ah-ps-rows">${sheetRowsHtml(rows, approving ? "approval" : "run", ui)}</ul>`;
            if (!approving && (state === "failed" || state === "ended" || state === "mixed")) {
                const why = (runId && S.runErr && S.runErr[runId]) || (!runId ? G.lastRunErr : "") || (state !== "mixed" ? S.sessErr : "") || "";
                if (why) top += `<p class="ah-ps-note">Why it stopped: ${esc(why)}</p>`;
            }
            if (approving) {
                const seen = new Set(), union = [];
                items.forEach((it) => it.models.forEach((m) => { const k = m.file + "|" + m.strength; if (!seen.has(k)) { seen.add(k); union.push(m); } }));
                top += modelsBoxHtml(union);
                top += `<div class="ah-ps-actions"><button type="button" class="ah-ps-go" data-ah-ps="approve">Approve and run</button>` +
                    `<button type="button" class="ah-ps-alt" data-ah-ps="change">Change…</button>` +
                    `<button type="button" class="ah-ps-no" data-ah-ps="deny">Deny</button></div>`;
            }
        }
        const topEl = sh.querySelector(".ah-ps-top");
        if (sh._top !== top) {
            sh._top = top;
            const t = document.createElement("template");
            t.innerHTML = top;
            morphKids(topEl, t.content);
        }
        if (sh.dataset.state !== state) { sh.dataset.state = state; clog(`Plan sheet state is now "${state}" (${nDone} of ${total} done, ${nLive} running, ${nFail} failed${runId ? ", run " + runId : ""}).`); }
        // snapshot for saving (the state is re-derived on restore; this only keeps names, sizes and finished pictures)
        const snapNew = JSON.stringify({ runId, model, total: totalSecs, rows: rows.map((r) => ({ name: r.name, size: r.size, landscape: r.landscape, st: r.st, text: r.text, thumb: r.thumb, file: r.file, date: r.date, ratio: r.ratio, video: r.video, nb: r.nb, jid: r.jid })) });
        if (sh.dataset.snap !== snapNew) sh.dataset.snap = snapNew;
        if (sh.dataset.restored) sh.dataset.restored = "";
    }

    // Each chat session has its own message box; run a setup step on all of them.
    function onEveryChatBox(fn) {
        if (typeof window.__onChatBox === "function") window.__onChatBox(fn);
        else if ($("assistant-messages")) fn($("assistant-messages"));
    }

    function initChatSkin() {
        const box = $("assistant-messages");
        if (!box || box._ahSkin) return;
        box._ahSkin = true;
        onEveryChatBox((chatBox) => {
            wireChatActions(chatBox);
            chatBox.addEventListener("click", (e) => {
                const r = e.target.closest("[data-ah-bn='retry']");
                if (!r) return;
                const real = $("btn-stall-retry");
                if (real) { clog("Boot-failure notice: Retry clicked; using the existing Retry."); real.click(); }
                else if (typeof window.retryFailedLaunch === "function") window.retryFailedLaunch();
            });
            // note when a block arrived even while its session is hidden (the time labels use it)
            if ("MutationObserver" in window) {
                new MutationObserver(() => { if (chatBox.id !== "assistant-messages") stampNewChildren(chatBox); }).observe(chatBox, { childList: true });
            }
        });
        window.addEventListener("ah-chat-box", () => { scheduleChatSkin(); polishEmptyState(); });
        if ("MutationObserver" in window) {
            CHAT.obs = new MutationObserver(() => scheduleChatSkin());
            CHAT.obs.observe(box, OBS_OPTS);
        }
        // live data (queue, progress) changes without touching the chat, so the sheet also refreshes on a slow beat
        let _lastSkinSig = "";
        setInterval(() => {
            const box = $("assistant-messages");
            if (!box || document.hidden || !createVisible() || !box.querySelector(".ah-plan-sheet, .ah-boot-note")) return;
            const st = S.podStatus || window.__lastPodStatus || {};
            const stN = String(st.status || "offline").toLowerCase();
            const liveJobs = openJobs().filter((j) => JOB_LIVE.includes(String(j.status || "").toLowerCase())).length;
            const active = !["offline", "idle"].includes(stN) || liveJobs > 0;
            const sig = `${stN}|${liveJobs}|${(S.outputs || []).length}`;
            if (active || sig !== _lastSkinSig) {
                _lastSkinSig = sig;
                scheduleChatSkin();
            }
        }, 1500);
        sealRestoredChat();
        clog("Chat skin (Direction A) is active.");
    }

    // ------------------------------------------------------------------ Where to generate (next to the AI configuration pill)
    function placeWhereToGenerate() {
        const row = $("compute-provider-row");
        const info = $("compute-provider-info");
        if (!row) return;
        let wrap = $("ah-where-wrap");
        const tryPlace = () => {
            const pill = $("ai-cfg-pill");
            if (!pill) return false;
            if (!wrap) {
                wrap = document.createElement("div");
                wrap.id = "ah-where-wrap";
                wrap.className = "ah-where";
                wrap.appendChild(row);
                if (info) wrap.appendChild(info);
            }
            if (pill.nextElementSibling !== wrap) pill.insertAdjacentElement("afterend", wrap);
            mountComposerCapsule();
            return true;
        };
        if (tryPlace()) { clog("Where to generate and AI configuration now sit inside the composer capsule."); return; }
        let tries = 0;
        const t = setInterval(() => {
            tries += 1;
            if (tryPlace() || tries > 50) {
                clearInterval(t);
                if (tries <= 50) clog("Where to generate and AI configuration now sit inside the composer capsule.");
                else clog("The AI configuration pill never appeared; Where to generate stays hidden in the old menu.", "warn");
            }
        }, 300);
    }

    // ------------------------------------------------------------------ Hover actions on finished output cards
    // ONE bar is built once and moved onto whichever finished card the pointer (or keyboard focus) is on.
    const HV = { bar: null, more: null, card: null, favs: null, favAt: 0 };
    const HV_ICONS = {
        heart: '<svg viewBox="0 0 24 24"><path d="M12 20s-7-4.4-7-10a4 4 0 017-2.6A4 4 0 0119 10c0 5.6-7 10-7 10z"/></svg>',
        attach: '<svg viewBox="0 0 24 24"><path d="M20 12.5l-7.5 7.5a5 5 0 01-7-7l8-8a3.3 3.3 0 014.7 4.7l-8 8a1.7 1.7 0 01-2.4-2.4l7.3-7.3"/></svg>',
        similar: '<svg viewBox="0 0 24 24"><path d="M16 3h5v5M21 3l-7 7M8 21H3v-5M3 21l7-7M16 21h5v-5M21 21l-7-7M8 3H3v5M3 3l7 7"/></svg>',
        trash: '<svg viewBox="0 0 24 24"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/></svg>',
        publish: '<svg viewBox="0 0 24 24"><path d="M12 16V4M7 9l5-5 5 5M4 20h16"/></svg>',
        save: '<svg viewBox="0 0 24 24"><path d="M12 4v11M7 11l5 5 5-5M4 20h16"/></svg>',
        animate: '<svg viewBox="0 0 24 24"><path d="M4 6h11v12H4zM15 10l5-3v10l-5-3"/></svg>',
        more: '<svg viewBox="0 0 24 24"><circle cx="5" cy="12" r="1.4"/><circle cx="12" cy="12" r="1.4"/><circle cx="19" cy="12" r="1.4"/></svg>',
    };

    function recordForCard(card) {
        const name = card.dataset.outName || "";
        const date = card.dataset.outDate || "";
        const key = card.dataset.jobKey || "";
        const job = S.queueJobs.find((j) => j.job_id === key);
        const rec = S.outputs.find((r) => r.name === name);
        return { name, date, job, rec, p: (job && job.params) || (rec && rec.p) || {} };
    }

    // Publishing makes a PUBLIC Civitai post, so it always asks first. The upload itself is the app's existing
    // publishToCivitai() (the same one the viewer / chat-image menu uses).
    function confirmCivitaiPublish(name, anchorEl) {
        if (!/\.(png|jpe?g|webp|mp4|webm|mov)$/i.test(name)) { AH.toast("Only PNG, JPG and WEBP pictures or MP4, WEBM and MOV videos can be published to Civitai."); return; }
        let dlg = $("ah-civitai-confirm");
        if (dlg && dlg.classList.contains("on") && dlg.dataset.name === name) {
            dlg.classList.remove("on");
            hideHoverBar();
            clog(`Civitai publish confirmed (second click) for ${name}.`);
            if (typeof window.publishToCivitai === "function") window.publishToCivitai(name);
            else if (typeof publishToCivitai === "function") publishToCivitai(name);
            return;
        }
        if (!dlg) {
            dlg = document.createElement("div");
            dlg.id = "ah-civitai-confirm";
            dlg.setAttribute("role", "dialog");
            dlg.setAttribute("aria-label", "Confirm publish to Civitai");
            dlg.innerHTML = `<div class="ah-cv-card"><h3 class="ah-serif">Publish to Civitai?</h3>` +
                `<p class="ah-cv-name"></p><p>Click Publish again or press Confirm to upload as a public post.</p>` +
                `<div class="ah-cv-row"><button type="button" class="ah-b" id="ah-cv-cancel">Cancel</button>` +
                `<button type="button" class="ah-b ah-accent" id="ah-cv-ok">Publish</button></div></div>`;
            document.body.appendChild(dlg);
            document.addEventListener("pointerdown", (e) => {
                if (!dlg.classList.contains("on")) return;
                if (dlg.contains(e.target) || (e.target && e.target.closest && e.target.closest('[data-hv="publish"]'))) return;
                dlg.classList.remove("on");
            });
            document.addEventListener("keydown", (e) => { if (e.key === "Escape" && dlg.classList.contains("on")) dlg.classList.remove("on"); });
            $("ah-cv-cancel").addEventListener("click", () => { dlg.classList.remove("on"); clog("Civitai publish cancelled."); });
            $("ah-cv-ok").addEventListener("click", () => {
                const n = dlg.dataset.name;
                dlg.classList.remove("on");
                hideHoverBar();
                clog(`Civitai publish confirmed for ${n}.`);
                if (typeof window.publishToCivitai === "function") window.publishToCivitai(n);
                else if (typeof publishToCivitai === "function") publishToCivitai(n);
            });
        }
        dlg.dataset.name = name;
        dlg.querySelector(".ah-cv-name").textContent = name;
        dlg.classList.add("on");
        if (anchorEl && anchorEl.getBoundingClientRect) {
            const r = anchorEl.getBoundingClientRect();
            const w = dlg.offsetWidth || 320;
            const h = dlg.offsetHeight || 150;
            const left = Math.max(12, Math.min(window.innerWidth - w - 12, r.left + r.width / 2 - w / 2));
            const top = r.top - h - 10 >= 12 ? r.top - h - 10 : Math.min(window.innerHeight - h - 12, r.bottom + 10);
            dlg.style.left = Math.round(left) + "px";
            dlg.style.top = Math.round(top) + "px";
        }
        clog(`Civitai publish asked for ${name}; waiting for confirmation.`);
    }
    window.confirmCivitaiPublish = confirmCivitaiPublish; // the chat-image menu in app.js uses the same window

    function ensureHoverBar() {
        if (HV.bar) return HV.bar;
        const bar = document.createElement("div");
        bar.id = "ah-hover-bar";
        bar.setAttribute("role", "toolbar");
        bar.setAttribute("aria-label", "Actions for this image");
        const mk = (act, icon, tip) => `<button type="button" class="ah-hv-btn" data-hv="${act}" aria-label="${tip}" data-tip="${tip}">${icon}</button>`;
        bar.innerHTML =
            mk("fav", HV_ICONS.heart, "Favourite") +
            mk("attach", HV_ICONS.attach, "Attach to chat") +
            mk("publish", HV_ICONS.publish, "Publish to Civitai") +
            mk("delete", HV_ICONS.trash, "Delete") +
            mk("more", HV_ICONS.more, "More actions");
        bar.addEventListener("click", onHoverBarClick);
        HV.bar = bar;

        const more = document.createElement("div");
        more.id = "ah-hover-more";
        more.hidden = true;
        more.setAttribute("role", "menu");
        const mi = (act, label) => `<button type="button" role="menuitem" class="ah-hv-item" data-hv="${act}">${label}</button>`;
        more.innerHTML =
            mi("save", "Save a copy") + mi("similar", "More like this") + mi("rerun", "Re-run with a new seed") + mi("animate", "Animate") + mi("background", "Set as background") +
            mi("copy", "Copy prompt") + mi("details", "Details") + mi("folder", "Show in folder");
        more.addEventListener("click", onHoverBarClick);
        more.addEventListener("keydown", (e) => {
            if (e.key !== "Escape") return;
            more.hidden = true;
            const b = bar.querySelector('[data-hv="more"]');
            if (b) b.focus();
        });
        document.body.appendChild(more);
        HV.more = more;
        return bar;
    }

    async function loadFavs(force) {
        if (!force && HV.favs && Date.now() - HV.favAt < 20000) return HV.favs;
        try {
            const r = await apiJson("/api/gallery/favorites");
            HV.favs = new Set(Array.isArray(r.favorites) ? r.favorites : []);
            HV.favAt = Date.now();
        } catch (e) { HV.favs = HV.favs || new Set(); }
        return HV.favs;
    }

    async function showHoverBar(card) {
        if (!card || !card.dataset.outName) return;
        if (!card.querySelector(".ah-out-badge:not(.active)") || card.querySelector(".ah-out-thumb-overlay")) return;
        const done = !card.querySelector(".ah-bar.live") && !card.querySelector(".ah-out-state.fail");
        if (!done) return;
        const bar = ensureHoverBar();
        HV.card = card;
        const main = card.querySelector(".ah-out-card-main");
        if (!main) return;
        if (bar.parentNode !== main) main.appendChild(bar);
        bar.classList.add("on");
        placeHoverBar(card, bar);
        const favs = await loadFavs(false);
        const fav = bar.querySelector('[data-hv="fav"]');
        if (fav && HV.card === card) {
            const on = favs.has(card.dataset.outName);
            fav.classList.toggle("on", on);
            fav.setAttribute("data-tip", on ? "Remove from favourites" : "Add to favourites");
            fav.setAttribute("aria-label", on ? "Remove from favourites" : "Add to favourites");
        }
        const pub = bar.querySelector('[data-hv="publish"]');
        if (pub && HV.card === card) {
            const isPub = !!(window.__civitaiPublished && window.__civitaiPublished.has(card.dataset.outName));
            pub.classList.toggle("published", isPub);
            pub.innerHTML = isPub ? `${HV_ICONS.publish}<span class="ah-hv-pub-chk" aria-hidden="true">✓</span>` : HV_ICONS.publish;
            const pubTip = isPub ? "Already published to Civitai — click to publish again" : "Publish to Civitai";
            pub.setAttribute("data-tip", pubTip);
            pub.setAttribute("aria-label", pubTip);
        }
    }

    // The row sits ON the picture's bottom edge (it used to sit at the bottom of the whole card, over the
    // "Saved" text, with buttons squeezed to ~16 px); its buttons are sized to fit the picture's width.
    function placeHoverBar(card, bar) {
        const thumb = card.querySelector(".ah-out-thumb");
        if (!thumb || !thumb.offsetWidth) return;
        const n = bar.querySelectorAll(".ah-hv-btn").length || 5;
        const coarse = window.matchMedia && matchMedia("(pointer: coarse)").matches;
        const room = thumb.offsetWidth - 12 - 10 - (n - 1) * 3;
        const sz = Math.max(22, Math.min(coarse ? 40 : 32, Math.floor(room / n)));
        bar.style.setProperty("--hv", sz + "px");
        bar.style.left = (thumb.offsetLeft + 6) + "px";
        bar.style.bottom = "auto";
        bar.style.top = Math.max(thumb.offsetTop + 6, thumb.offsetTop + thumb.offsetHeight - sz - 10 - 6) + "px";
    }

    function hideHoverBar() {
        if (HV.more && !HV.more.hidden) return;
        if (HV.bar) HV.bar.classList.remove("on");
        HV.card = null;
    }

    async function attachOutputAsReference(name, date) {
        const r = await fetch(`/outputs/${encodeURIComponent(date)}/${encodeURIComponent(name)}`);
        if (!r.ok) throw new Error("HTTP " + r.status);
        const blob = await r.blob();
        const file = new File([blob], name, { type: blob.type || "image/png" });
        const stored = await uploadDroppedAsReference(file);
        if (typeof window.addAttachment === "function") window.addAttachment([stored], "reference", name, "image");
        return stored;
    }

    // The viewer opens with ONLY the finished images this Outputs panel shows right now, in panel order.
    function outputsPanelItems() {
        const { sections } = collectTimelineGroups();
        const list = [];
        const seen = new Set();
        const fidx = filmIndex();
        const shown = new Set();
        const addName = (u, j) => {
            if (!u.name || seen.has(u.name) || S.pendingDelete[u.name]) return;
            seen.add(u.name);
            const pt = String((j && j.params && j.params.post_title) || "").trim();
            list.push(pt ? { name: u.name, date: u.date, post_title: pt } : { name: u.name, date: u.date });
        };
        // same order as the panel: stills, then clips, then final output; every finished file of a job, not only the first
        for (const sec of sections) for (const g of sec.groups) {
            const bk = bucketGroupJobs(g.jobs, fidx, shown);
            for (const it of bk.stills.concat(bk.clips, bk.finals)) {
                if (it.j) {
                    const j = it.j;
                    const st = String(j.status || "").toLowerCase();
                    if (st !== "done" || !j.output_files || !j.output_files.length) continue;
                    j.output_files.forEach((f) => addName(buildOutputUrls(String(f), j.date, j.finished_at || j.created_at), j));
                } else if (it.kind !== "clip" && it.name) addName({ name: it.name, date: it.date }, null);
            }
        }
        return list;
    }

    // ---- one saved note per image, shared with the Experiments page ----------
    // The image's tracking record holds it for every page; the session that made the image keeps a copy.
    // An empty saved note means "cleared", which is not the same as never written.
    const trackedNotes = new Map();   // file name -> { note, ts, shared }
    const pendingNotes = new Map();   // file name -> { note, timer } not sent yet
    const hasOwn = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
    const sessionOwnsResult = (name) => S.outputs.some((r) => r.name === name && !r.carried);

    // Is the tracked note newer than this session's copy? A copy from an older version has no time:
    // it is kept unless the tracked note was written by this version ("shared").
    function trackedWins(name) {
        const t = trackedNotes.get(name);
        if (!t) return false;
        if (!hasOwn(S.expNotes, name)) return true;
        const ts = Number(S.expNoteTs[name]) || 0;
        return ts ? t.ts > ts : t.shared;
    }

    function mergeTrackedNotes() {
        for (const r of S.outputs) {
            if (!r.name || r.carried || !trackedWins(r.name)) continue;
            const t = trackedNotes.get(r.name);
            if (!t.note && !hasOwn(S.expNotes, r.name)) continue;
            S.expNotes[r.name] = t.note;
            S.expNoteTs[r.name] = t.ts;
        }
    }

    async function loadTrackedNotes() {
        try {
            const data = await apiJson("/api/tracking/notes");
            for (const [name, t] of Object.entries(data.notes || {})) {
                const had = trackedNotes.get(name);
                const ts = Number(t.ts) || 0;
                if (!had || ts >= had.ts) trackedNotes.set(name, { note: String(t.note || ""), ts, shared: !!t.shared });
            }
            mergeTrackedNotes();
        } catch (e) {
            clog("Could not load the saved image notes: " + (e && e.message || e), "warn");
        }
    }

    async function postTrackedNote(name, note) {
        pendingNotes.delete(name);
        try {
            await apiJson("/api/tracking/feedback", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ output: name, note }) });
            const g = (typeof galleryItems !== "undefined" && Array.isArray(galleryItems)) ? galleryItems.find((x) => x.name === name) : null;
            if (g) g.feedback = { note, ts: Math.floor(Date.now() / 1000) };
            clog(`Saved the note for ${name} (${note.length} characters).`);
        } catch (e) {
            AH.toast("Could not save the note: " + (e && e.message || e), "error");
        }
    }

    // ownSession: also keep it in the open session (only when that session made the image).
    // now: send at once instead of waiting for the typing to pause.
    function writeNote(name, text, ownSession, now) {
        const ts = Date.now() / 1000;
        if (ownSession) {
            S.expNotes[name] = text;
            S.expNoteTs[name] = ts;
            scheduleSave("experiment note");
        }
        const note = String(text || "").trim();
        trackedNotes.set(name, { note, ts, shared: true });
        clearTimeout((pendingNotes.get(name) || {}).timer);
        if (now) return postTrackedNote(name, note);
        pendingNotes.set(name, { note, timer: setTimeout(() => postTrackedNote(name, note), 1500) });
        return Promise.resolve();
    }

    window.addEventListener("pagehide", () => {
        for (const [name, p] of pendingNotes) {
            clearTimeout(p.timer);
            if (navigator.sendBeacon) navigator.sendBeacon("/api/tracking/feedback", new Blob([JSON.stringify({ output: name, note: p.note })], { type: "application/json" }));
        }
        pendingNotes.clear();
    });

    // Score and note for one experiment result: the card, the viewer and the Experiments page share these.
    const experimentFeedback = {
        getScore: (name, date) => xpScore(name, date),
        hasNote: (name) => hasOwn(S.expNotes, name) || trackedNotes.has(name),
        getNote: (name) => (trackedWins(name) ? trackedNotes.get(name).note : (S.expNotes[name] || "")),
        setScore(name, date, n) { xpSetScore(name, date, n); refreshExpCards(); },
        setNote(name, text) { writeNote(name, text, sessionOwnsResult(name)); refreshExpCards(); },
        saveNote(name, text) { const sent = writeNote(name, text, sessionOwnsResult(name), true); refreshExpCards(); return sent; },
        loadNotes: loadTrackedNotes,
    };
    function refreshExpCards() {
        const tl = $("ah-outputs-timeline");
        if (!tl || !isExpMode()) return;
        hydrateExpCards(tl);
        updateExpBottomBar();
    }

    async function openOutputInViewer(name, opts) {
        // From an experiment: the viewer stays within its finished results and offers the rating panel.
        const results = isExpMode() ? collectExperimentModel().list.filter((x) => x.finished && !S.pendingDelete[x.name]) : [];
        const at = results.findIndex((x) => x.name === name);
        if (at >= 0 && window.AHG && typeof window.AHG.openViewerWithList === "function") {
            const items = results.map((x) => ({ name: x.name, date: x.date, url: x.src, thumb: x.poster }));
            const experiment = results.map((x) => ({
                name: x.name, date: x.date, label: x.label, eid: x.eid, role: x.roleTag, intent: x.intent, variable: x.variable, value: x.value,
                models: jobModelRows(x.j.models), settings: jobSettingRows(x.p, x.j, x.seed),
            }));
            if (window.AHG.openViewerWithList(items, at, { ...(opts || {}), experiment })) {
                clog(`Opened ${name} in the viewer with this experiment's ${results.length} finished result(s).`);
                return;
            }
        }
        const list = outputsPanelItems();
        const idx = list.findIndex((x) => x.name === name);
        if (idx >= 0 && window.AHG && typeof window.AHG.openViewerWithList === "function" && window.AHG.openViewerWithList(list, idx, opts || {})) {
            clog(`Opened ${name} in the viewer with only this panel's ${list.length} image(s).`);
            return;
        }
        clog(`Could not open ${name} with the panel's own list (${idx < 0 ? "not among the finished images shown" : "new viewer not ready"}); using the gallery viewer.`, "warn");
        if (typeof window.openViewerByFilename === "function") {
            await window.openViewerByFilename(name);
            if (opts && opts.openDetails) setTimeout(() => { const d = $("viewer-details"); if (d) d.click(); }, 350);
        }
    }

    // "Edit image" from the viewer: attach the picture as a reference and send the request through the normal composer.
    async function editImageInChat(name, date, message) {
        try {
            if (!date) { const one = await apiJson(`/api/outputs/one?name=${encodeURIComponent(name)}`).catch(() => null); date = (one && one.date) || ""; }
            await attachOutputAsReference(name, date);
            prefillChat(message);
            const send = $("assistant-send");
            if (send) send.click();
            clog(`Edit image: attached ${name} and sent the request to the agent.`);
        } catch (err) {
            AH.toast(`Could not start the edit: ${err && err.message || err}`, "error");
            clog(`Edit image failed for ${name}: ${err && err.message || err}`, "warn");
        }
    }
    window.AHCreate = { editImageInChat, openOutputInViewer, attachOutputAsReference, experimentFeedback };

    function prefillChat(text) {
        const inp = $("assistant-input");
        if (!inp) return;
        inp.value = text;
        inp.dispatchEvent(new Event("input", { bubbles: true }));
        inp.focus();
    }

    function showUndoDelete(name, onUndo) {
        let el = $("ah-create-undo");
        if (!el) {
            el = document.createElement("div");
            el.id = "ah-create-undo";
            el.innerHTML = '<span id="ah-create-undo-msg"></span><button type="button" id="ah-create-undo-btn">Undo</button>';
            document.body.appendChild(el);
        }
        el.hidden = false;
        $("ah-create-undo-msg").textContent = `Deleted ${name} · undo within 8 s`;
        $("ah-create-undo-btn").onclick = () => { onUndo(); el.hidden = true; };
        clearTimeout(showUndoDelete._t);
        showUndoDelete._t = setTimeout(() => { el.hidden = true; }, 8000);
    }

    // An image the user deleted never comes back: not from the queue job, a chat card, the rail thumbnails or the count.
    function forgetOutput(name) {
        S.deleted.add(name);
        // the pod card still counts what the pod made: keep the deleted result's timing on its open pod record
        // (seen 2026-12-30: deleting the first image made "Time to first image" use the second one)
        const goneRec = S.outputs.find((r) => r.name === name && r.status === "done");
        const gonePod = goneRec && goneRec.pod_k ? S.pods.find((p) => p.open && p.k === goneRec.pod_k) : null;
        if (gonePod) {
            gonePod.gone = (gonePod.gone || []).concat([{ name, status: "done", is_video: !!goneRec.is_video, source: goneRec.source || "", fin: goneRec.fin || 0, gen: !!goneRec.gen, dur: goneRec.dur || 0 }]);
            clog(`Kept the timing of deleted ${name} for its pod card (finished at ${goneRec.fin || "unknown"}, took ${goneRec.dur || "unknown"} s).`);
        }
        S.outputs = S.outputs.filter((r) => r.name !== name);
        refreshRailRow();
        scheduleSave("an image was deleted");
    }

    function deleteOutputWithUndo(name, date) {
        if (!name || S.pendingDelete[name]) return;
        if (!date) { const rr = S.outputs.find((r) => r.name === name); date = (rr && rr.date) || ""; }
        S.pendingDelete[name] = setTimeout(async () => {
            delete S.pendingDelete[name];
            try {
                await apiJson("/api/ah/outputs/delete", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ date, name }) });
                forgetOutput(name);
                clog(`Deleted ${name} from disk after the 8 s undo window.`);
            } catch (e) {
                AH.toast(`Delete failed for ${name}: ${e && e.message || e}`, "error");
            }
            renderOutputsPanel();
        }, 8000);
        clog(`Delete of ${name} scheduled — it can be undone for 8 s.`);
        showUndoDelete(name, () => {
            clearTimeout(S.pendingDelete[name]);
            delete S.pendingDelete[name];
            clog(`Undid the delete of ${name}.`);
            AH.toast(`Restored ${name}`);
            renderOutputsPanel();
        });
        renderOutputsPanel();
    }

    async function onHoverBarClick(e) {
        const btn = e.target.closest("[data-hv]");
        if (!btn || !HV.card) return;
        e.stopPropagation();
        const act = btn.dataset.hv;
        const card = HV.card;
        const { name, date, job, p } = recordForCard(card);
        const title = p.job_name || p.post_title || (p.prompt ? String(p.prompt).slice(0, 40) : name);
        const closeMore = () => { if (HV.more) HV.more.hidden = true; };
        try {
            if (act === "more") {
                const more = HV.more;
                if (!more.hidden) { closeMore(); return; }
                const r = btn.getBoundingClientRect();
                more.hidden = false;
                more.style.left = Math.max(8, Math.min(window.innerWidth - more.offsetWidth - 8, r.left)) + "px";
                // open below the button, or above it when the window has no room below (it ran off the bottom)
                const mh = more.offsetHeight;
                more.style.top = (r.bottom + 6 + mh <= window.innerHeight - 8 ? r.bottom + 6 : Math.max(8, r.top - mh - 6)) + "px";
                // opened from the keyboard: move into the menu (it sits at the end of the page, out of tab reach)
                if (e.detail === 0) more.querySelector(".ah-hv-item").focus();
                return;
            }
            closeMore();
            clog(`Hover action "${act}" on ${name}.`);
            if (act === "fav") {
                const res = await apiJson("/api/gallery/favorites/toggle", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) });
                await loadFavs(true);
                AH.toast(res && res.favorited ? `Added ${name} to favourites` : `Removed ${name} from favourites`);
                showHoverBar(card);
            } else if (act === "save") {
                if (typeof window.saveOutputCopy === "function") await window.saveOutputCopy(name);
                else AH.toast("Saving a copy is not available right now", "error");
            } else if (act === "attach") {
                if (/\.(mp4|webm|mov|mkv|gif)$/i.test(String(name || ""))) {
                    // A video cannot be a reference picture: skip quietly (no failed upload, no red toast).
                    clog(`Attach skipped: ${name} is a video, only pictures can be attached as references.`);
                    AH.toast("Only pictures can be attached to the chat - this one is a video");
                } else {
                    await attachOutputAsReference(name, date);
                    AH.toast("Attached to the chat as a reference");
                }
            } else if (act === "similar") {
                const seedNote = p.seed != null ? ` (keeping light & vibe near seed ${p.seed})` : "";
                prefillChat(`2 more ${isVideoName(name) ? "videos" : "images"} like "${title}"${seedNote}: `);
            } else if (act === "publish") {
                confirmCivitaiPublish(name, btn);
            } else if (act === "delete") {
                hideHoverBar();
                deleteOutputWithUndo(name, date);
            } else if (act === "rerun") {
                if (job && job.params) {
                    await apiJson("/api/queue", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ session_id: S.activeId || "", source: job.source || "user", models: job.models || [], params: Object.assign({}, job.params, { seed: Math.floor(Math.random() * 4294967295) }), recipe_id: job.recipe_id || "", workflow: job.workflow || null }),
                    });
                    AH.toast("Queued again with a new seed");
                    refreshOutputsData();
                } else {
                    prefillChat(`Re-run "${title}" with a new seed, everything else the same.`);
                    AH.toast("Ask the agent: this image's exact settings are no longer in memory.");
                }
            } else if (act === "animate") {
                await attachOutputAsReference(name, date);
                prefillChat("Animate this image into a short smooth video");
            } else if (act === "background") {
                const r = await fetch(`/outputs/${encodeURIComponent(date)}/${encodeURIComponent(name)}`);
                if (!r.ok) throw new Error("HTTP " + r.status);
                if (typeof AH.setBackgroundFromBlob === "function") await AH.setBackgroundFromBlob(await r.blob(), name);
                else AH.toast("Setting a background is not available right now", "error");
            } else if (act === "copy") {
                let text = p.prompt || "";
                if (!text) {
                    const row = await apiJson(`/api/outputs/details?name=${encodeURIComponent(name)}&date=${encodeURIComponent(date)}`).catch(() => null);
                    const d = row && row.details && row.details.prompts;
                    text = (d && d.positive) || (row && row.summary && row.summary.positive) || "";
                }
                if (!text) { AH.toast("This image has no saved prompt", "error"); return; }
                await navigator.clipboard.writeText(text);
                AH.toast("Prompt copied");
            } else if (act === "details") {
                await openOutputInViewer(name, { openDetails: true });
            } else if (act === "folder") {
                await apiJson("/api/outputs/open-folder", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) });
            }
        } catch (err) {
            AH.toast(`Could not do that: ${err && err.message || err}`, "error");
        }
    }

    function wireHoverBar() {
        const tl = $("ah-outputs-timeline");
        if (!tl) return;
        // Only the preview opens the menu. The preview, the menu bar on it and the open "More" menu count as one zone.
        const zoneCard = (el) => { const z = el.closest(".ah-out-thumb, #ah-hover-bar"); return z ? z.closest(".ah-out-card") : null; };
        tl.addEventListener("pointerover", (e) => {
            const card = zoneCard(e.target);
            // While "More" is open the bar stays put, so its actions cannot move to another card.
            if (card && card !== HV.card && !(HV.more && !HV.more.hidden)) showHoverBar(card);
        });
        tl.addEventListener("pointerleave", () => setTimeout(() => { if (HV.sticky) return; if (!(HV.bar && HV.bar.matches(":hover")) && !(HV.more && HV.more.matches(":hover"))) hideHoverBar(); }, 120));
        tl.addEventListener("focusin", (e) => { const card = zoneCard(e.target); if (card) showHoverBar(card); });
        document.addEventListener("pointerdown", (e) => {
            if (HV.more && !HV.more.hidden && !e.target.closest("#ah-hover-more") && !e.target.closest('[data-hv="more"]')) HV.more.hidden = true;
            // Touch: tapping a finished card's preview shows its action bar and keeps it until a tap elsewhere.
            // The first tap on a preview only shows its bar (its click must not also open the viewer, or the bar
            // was never reachable by touch); a second tap on the same card opens the viewer (2026-12-18).
            HV.swallowOpen = false;
            if (e.pointerType === "touch" || e.pointerType === "pen") {
                const thumb = e.target.closest("#ah-outputs-timeline .ah-out-thumb");
                const card = thumb && thumb.closest(".ah-out-card");
                if (card) { HV.swallowOpen = !(HV.sticky && card === HV.card); HV.sticky = true; if (card !== HV.card) showHoverBar(card); }
                else if (!e.target.closest("#ah-hover-bar") && !e.target.closest("#ah-hover-more")) { HV.sticky = false; hideHoverBar(); }
            }
        }, true);
        tl.addEventListener("pointermove", (e) => {
            if (!zoneCard(e.target) && HV.card && !HV.sticky && !(HV.bar && HV.bar.matches(":hover"))) hideHoverBar();
        });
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
                `<div class="ah-ses-head"><h2 class="ah-serif">Sessions</h2><div class="ah-ses-head-btns">` +
                `<button type="button" class="ah-b ah-ses-ibtn ah-accent" id="ah-ses-new-btn" aria-label="New session" data-tip="New session · Ctrl N">${ICONS.plus}</button>` +
                `<button type="button" class="ah-b ah-ses-ibtn" id="ah-ses-exp-btn" aria-label="New experiment" data-tip="New experiment session">${ICONS.flask}</button>` +
                `<button type="button" class="ah-b ah-ses-ibtn" id="ah-ses-search-btn" aria-label="Search sessions" data-tip="Search sessions">${ICONS.search}</button>` +
                `<button type="button" class="ah-b ah-ses-ibtn" id="ah-ses-collapse-btn" aria-label="Collapse sessions" data-tip="Collapse the sessions list · Ctrl B">${ICONS.sidebar}</button>` +
                `</div>` +
                `<div class="ah-ses-searchbar" id="ah-ses-searchbar">${ICONS.search}<input id="ah-ses-search-input" aria-label="Search sessions" placeholder="Search sessions" autocomplete="off"><button type="button" class="ah-ses-search-x" id="ah-ses-search-x" aria-label="Close search" data-tip="Close search · Esc">${ICONS.close}</button></div>` +
                `</div>` +
                `<div class="ah-scroll ah-ses-list" id="ah-ses-list"></div>` +
                `</div>` +
                `<div class="ah-ses-slim">` +
                `<button type="button" class="ah-b" id="ah-ses-expand-btn" aria-label="Expand sessions" data-tip="Show the sessions list · Ctrl B" style="width:44px;padding:0">${ICONS.sidebar}</button>` +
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
                `<div id="ah-session-sub" hidden></div>`;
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
        if (inputRow && !$("ah-char-popover")) {
            const pop = document.createElement("div");
            pop.id = "ah-char-popover";
            pop.className = "ah-gs";
            pop.hidden = true;
            pop.innerHTML =
                `<div class="ah-char-pop-head"><span>Characters & body types</span><button type="button" id="ah-char-pop-close" class="ah-b" aria-label="Close" style="min-height:24px;padding:0 6px;font-size:12px">✕</button></div>` +
                `<div class="ah-char-pop-list" id="ah-char-pop-list"></div>`;
            inputRow.appendChild(pop);
        }
        // "Pick a character" lives inside the "+" menu now; the "+" button itself has no tooltip.
        const attachMenu = $("attach-menu");
        if (attachMenu && !$("ah-attach-char")) {
            const item = document.createElement("button");
            item.type = "button";
            item.className = "attach-item";
            item.id = "ah-attach-char";
            item.innerHTML = `<span>Pick a character</span><span class="attach-arrow">@</span>`;
            attachMenu.insertBefore(item, attachMenu.firstChild);
        }
        const plus = $("attach-btn");
        if (plus) {
            ["title", "data-tip", "data-ah-title"].forEach((a) => plus.removeAttribute(a));
            plus.setAttribute("aria-label", "Add to this message");
        }

        // Where to generate sits beside the AI configuration pill inside the Direction A composer capsule.
        mountComposerCapsule();
        polishEmptyState();
        initChatSkin();
        onEveryChatBox((msgBox) => {
            if (msgBox._ahEmptyObs || !("MutationObserver" in window)) return;
            msgBox._ahEmptyObs = new MutationObserver(() => polishEmptyState());
            msgBox._ahEmptyObs.observe(msgBox, { childList: true });
        });
        placeWhereToGenerate();
        // The old menu button is hidden by CSS; its nodes stay in the page because app.js still uses their ids.

        // 3. Outputs Panel
        if (!$("ah-outputs-panel")) {
            const out = document.createElement("aside");
            out.id = "ah-outputs-panel";
            out.className = "ah-g";
            out.setAttribute("aria-label", "Outputs");
            out.innerHTML =
                `<div class="ah-out-head">` +
                `<h2 class="ah-serif">Outputs</h2>` +
                `<button type="button" class="ah-b ah-out-head-btn" id="ah-exp-toggle-btn" aria-pressed="false" data-tip="Show experiment labels, scores and notes">${ICONS.flask}Experiment</button>` +
                `<button type="button" class="ah-b ah-out-head-btn" id="ah-review-btn" data-tip="Quick review of this session's results · R">Review</button>` +
                `<button type="button" class="ah-b" id="ah-out-close-btn" aria-label="Close outputs" data-tip="Close the outputs panel">${ICONS.close}</button>` +
                `</div>` +
                `<div class="ah-scroll" id="ah-outputs-scroll">` +
                `<section class="ah-gs" id="ah-pod-card"></section>` +
                `<div id="ah-outputs-timeline" style="display:flex;flex-direction:column;gap:12px"></div>` +
                `</div>` +
                `<div class="ah-gs" id="ah-exp-bar" hidden>` +
                `<div class="ah-exp-bar-top">` +
                `<span id="ah-exp-summary">No experiment results yet</span>` +
                `<button type="button" class="ah-b ah-outline" id="ah-exp-compare-btn" disabled style="min-height:32px;padding:0 12px;font-size:12.5px">Tick 2 results to compare</button>` +
                `<button type="button" class="ah-b ah-outline" id="ah-exp-clear-btn" aria-label="Clear the selected jobs" title="Clear the selected jobs" hidden>✕</button>` +
                `<button type="button" class="ah-b" id="ah-exp-fold-btn" aria-expanded="true" style="min-height:32px;padding:0 10px;font-size:12.5px;color:var(--dim)">Hide feedback</button>` +
                `</div>` +
                `<div class="ah-exp-bar-row">` +
                `<textarea id="ah-exp-general-note" rows="2" aria-label="General feedback on this round" placeholder="General feedback on this round — anything that isn't about one result"></textarea>` +
                `<button type="button" class="ah-b ah-accent" id="ah-exp-send-btn">${ICONS.send}Send to agent</button>` +
                `</div></div>`;
            view.appendChild(out);
        }
        mountParkedPill();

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

    // What is going on in ONE session right now (open or in the background).
    function sessionActivity(sid) {
        const cs = window.__chatState;
        const open = typeof window.crdSessionId === "function" && window.crdSessionId() === sid;
        const by = window.crdPodBySession;
        const st = (by && by[sid]) || LIVE_PODS.get(sid);
        return {
            open,
            // a background reply can only be stopped if app.js offers stopReply
            reply: !!(cs && cs.isSessionBusy && cs.isSessionBusy(sid) && (open || typeof cs.stopReply === "function")),
            jobs: (window.crdAllJobs || []).filter((j) => j && j.session_id === sid && ["pending", "preparing", "generating"].includes(j.status)).length,
            pod: !!(st && ["creating", "starting", "running"].includes(st.status)),
        };
    }

    // A stop action from the session menu. It never opens the session and never sends an empty id
    // (an empty id on terminate stops EVERY session's pod).
    async function sessionAction(sid, what) {
        if (!sid) { AH.toast("No session was picked - nothing was done.", "error"); return; }
        const now = sessionActivity(sid);
        const ses = S.sessions.find((x) => x.id === sid);
        const name = `"${(ses && ses.title) || sid}"`;
        const post = async (path) => {
            const res = await apiJson(`${path}?session_id=${encodeURIComponent(sid)}`, { method: "POST" });
            if (res && res.ok === false) throw new Error(res.error || "the server refused");
            return res;
        };
        clog(`Session menu: ${what} for ${sid}${now.open ? " (open)" : " (background)"}.`);
        try {
            if (what === "stop-reply") {
                if (!now.reply) { AH.toast(`No reply is running in ${name}.`, "success"); return; }
                if (now.open) $("assistant-send").click();   // the Send button is Stop while a reply runs
                else window.__chatState.stopReply(sid);
                AH.toast(`Reply stopped in ${name}.`, "success");
            } else if (what === "cancel-jobs") {
                if (now.open && typeof cancelAllQueue === "function") { await cancelAllQueue(); return; }
                const res = await post("/api/queue/cancel-all");
                AH.toast(`Cancelled ${res.cancelled || 0} job(s) in ${name}.`, "success");
            } else if (what === "park-pod") {
                if (now.open && typeof window.crdParkPod === "function") await window.crdParkPod();
                else await post("/api/pod/park");
                AH.toast(`Pod of ${name} parked (or deleted if it could not be parked) - billing stopped.`, "success");
            } else if (what === "stop-pod") {
                // app.js's own Stop: toasts the result, and marks the manual stop for that session only
                if (typeof terminatePod === "function") await terminatePod(sid);
                else { await post("/api/pod/terminate"); AH.toast(`Pod of ${name} stopped - billing stopped.`, "success"); }
            }
        } catch (err) {
            const warn = what === "park-pod" || what === "stop-pod" ? " - CHECK THE RUNPOD CONSOLE to make sure the pod is stopped!" : "";
            AH.toast(`That did not work for ${name}: ${err && err.message || err}${warn}`, "error");
            clog(`Session menu ${what} for ${sid} failed: ${err && err.message || err}${warn}`, "error");
        }
        if (typeof window.crdPollNow === "function") window.crdPollNow();
    }

    // The session menu: one list, shown by the dots, a right-click or a long press. Groups are drawn in this order.
    const SESSION_MENU_GROUPS = ["organise", "copy", "running", "remove"];
    const SESSION_MENU = [
        { key: "rename", label: "Rename", group: "organise", run: (s) => startRowRename(s.id) },
        { key: "suggest", label: "Suggest a new name", group: "organise", show: (s) => !S.naming.has(s.id) && !!(s.first_message || s.messages_count > 0), run: (s) => suggestSessionName(s.id) },
        { key: "pin", label: "Pin", group: "organise", show: (s) => !s.pinned, run: (s) => changeSession(s.id, { pinned: true }, "Could not pin the session") },
        { key: "unpin", label: "Unpin", group: "organise", show: (s) => !!s.pinned, run: (s) => changeSession(s.id, { pinned: false }, "Could not unpin the session") },
        { key: "archive", label: "Archive", group: "organise", show: (s) => !s.archived, run: (s) => archiveSession(s.id) },
        { key: "unarchive", label: "Unarchive", group: "organise", show: (s) => !!s.archived, run: (s) => changeSession(s.id, { archived: false }, "Could not unarchive the session") },
        { key: "duplicate", label: "Duplicate", group: "copy", run: (s) => duplicateSession(s.id) },
        { key: "same-setup", label: "Start new with the same AI setup", group: "copy", run: (s) => createNewSession(false, s.id) },
        { key: "pictures", label: "Show pictures in Gallery", group: "copy", show: (s) => s.image_count > 0 || (s.added_thumbs || []).length > 0, run: (s) => showSessionPictures(s) },
        { key: "copy-text", label: "Copy chat text", group: "copy", show: (s) => chatHasContent(s), run: (s) => copyChatText(s.id) },
        { key: "save-file", label: "Save chat to a file", group: "copy", show: (s) => chatHasContent(s), run: (s) => saveChatFile(s.id) },
        { key: "details", label: "Session details", group: "copy", run: (s) => showSessionDetails(s.id) },
        { key: "stop-reply", label: "Stop the reply", group: "running", show: (s) => sessionActivity(s.id).reply, run: (s) => sessionAction(s.id, "stop-reply") },
        { key: "cancel-jobs", label: "Cancel its jobs", group: "running", show: (s) => !!sessionActivity(s.id).jobs, run: (s) => sessionAction(s.id, "cancel-jobs") },
        { key: "park-pod", label: "Park its pod", group: "running", show: (s) => sessionActivity(s.id).pod, run: (s) => sessionAction(s.id, "park-pod") },
        { key: "stop-pod", label: "Stop its pod", group: "running", show: (s) => sessionActivity(s.id).pod, run: (s) => sessionAction(s.id, "stop-pod") },
        { key: "clear-chat", label: "Clear chat", group: "remove", show: (s) => chatHasContent(s), run: (s) => clearSessionChat(s.id) },
        { key: "delete", label: "Delete session", group: "remove", danger: true, run: (s) => deleteSession(s.id) },
    ];

    // Dots, right-click or long-press on a session row open the menu.
    function wireSessionContextMenu() {
        const list = $("ah-ses-list");
        if (!list || list._ctxWired) return;
        list._ctxWired = true;
        let menu = $("ah-ses-ctx");
        if (!menu) {
            menu = document.createElement("div");
            menu.id = "ah-ses-ctx"; menu.hidden = true; menu.setAttribute("role", "menu");
            document.body.appendChild(menu);
        }
        let timer = null, startX = 0, startY = 0, targetId = "";
        const dotsOf = (id) => list.querySelector(`[data-ses-more="${CSS.escape(id)}"]`);
        const items = () => Array.from(menu.querySelectorAll("[data-ctx]"));
        const close = (refocus) => {
            if (menu.hidden) return;
            menu.hidden = true;
            const dots = dotsOf(targetId);
            if (dots) dots.setAttribute("aria-expanded", "false");
            if (refocus && dots) dots.focus({ preventScroll: true });
        };
        const openAt = (id, x, y) => {
            const s = S.sessions.find((v) => v.id === id);
            if (!s) return;
            close(false);
            targetId = id;
            menu.innerHTML = SESSION_MENU_GROUPS.map((g) => SESSION_MENU
                .filter((e) => e.group === g && (!e.show || e.show(s)))
                .map((e) => `<button type="button" class="ah-hv-item${e.danger ? " danger" : ""}" data-ctx="${e.key}" role="menuitem" tabindex="-1">${e.icon || ""}${e.label}</button>`)
                .join("")).filter(Boolean).join(`<div class="ah-ses-ctx-sep" role="separator"></div>`);
            menu.hidden = false;
            const w = menu.offsetWidth || 180, h = menu.offsetHeight || 96;
            menu.style.left = Math.max(8, Math.min(x, window.innerWidth - w - 8)) + "px";
            menu.style.top = Math.max(8, Math.min(y, window.innerHeight - h - 8)) + "px";
            const dots = dotsOf(id);
            if (dots) dots.setAttribute("aria-expanded", "true");
            items()[0]?.focus({ preventScroll: true });
            clog(`Session menu opened for ${id}.`);
        };
        const rowId = (target) => target.closest(".ah-ses-wrap")?.querySelector(".ah-ses-row:not(.renaming)")?.dataset.sesId || "";
        list.addEventListener("pointerdown", (e) => {
            if (e.pointerType !== "touch") return;
            const row = e.target.closest(".ah-ses-row:not(.renaming)");
            if (!row) return;
            startX = e.clientX; startY = e.clientY;
            clearTimeout(timer);
            timer = setTimeout(() => { list._suppressClick = true; openAt(row.dataset.sesId, startX, startY); }, 550);
        });
        const cancel = () => clearTimeout(timer);
        list.addEventListener("pointermove", (e) => { if (Math.abs(e.clientX - startX) + Math.abs(e.clientY - startY) > 10) cancel(); });
        list.addEventListener("pointerup", cancel);
        list.addEventListener("pointercancel", cancel);
        list.addEventListener("contextmenu", (e) => {
            const id = rowId(e.target);
            if (!id) return;
            e.preventDefault();
            const r = e.target.getBoundingClientRect();   // the keyboard's menu key sends no position
            openAt(id, e.clientX || r.left + 12, e.clientY || r.bottom);
        });
        list.addEventListener("click", (e) => {
            if (list._suppressClick) { list._suppressClick = false; e.stopPropagation(); e.preventDefault(); return; }
            const dots = e.target.closest("[data-ses-more]");
            if (dots) {
                e.stopPropagation();
                const id = dots.dataset.sesMore;
                if (!menu.hidden && targetId === id) { close(true); return; }
                const r = dots.getBoundingClientRect();
                openAt(id, r.left, r.bottom + 4);   // opens to the right, left edges lined up
                return;
            }
            if (e.target.closest(".ah-ses-row.renaming")) { e.stopPropagation(); return; }
            if (e.target.closest("[data-ses-arch]")) { S.archOpen = !S.archOpen; renderSessionsRail(); }
        }, true);
        list.addEventListener("keydown", (e) => {
            if (!e.target.classList.contains("ah-ses-rename-input")) return;
            e.stopPropagation();
            if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); finishRowRename(true, true); }
            else if (e.key === "Escape") { e.preventDefault(); finishRowRename(false, true); }
        });
        // Saving redraws the list: when the focus left because of a click, wait for that click to land first.
        let pressing = false;
        document.addEventListener("pointerdown", () => { pressing = true; }, true);
        for (const t of ["pointerup", "pointercancel"]) document.addEventListener(t, () => { pressing = false; }, true);
        list.addEventListener("focusout", (e) => {
            if (!e.target.classList.contains("ah-ses-rename-input")) return;
            if (!pressing) { finishRowRename(true); return; }
            const done = () => { document.removeEventListener("pointerup", done, true); document.removeEventListener("pointercancel", done, true); setTimeout(() => finishRowRename(true), 0); };
            document.addEventListener("pointerup", done, true);
            document.addEventListener("pointercancel", done, true);
        });
        menu.addEventListener("click", (e) => {
            const b = e.target.closest("[data-ctx]");
            if (!b) return;
            const entry = SESSION_MENU.find((x) => x.key === b.dataset.ctx);
            const s = S.sessions.find((x) => x.id === targetId);
            close(true);
            if (entry && s) entry.run(s);
        });
        menu.addEventListener("keydown", (e) => {
            const all = items(), at = all.indexOf(document.activeElement);
            const to = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: all.length - 1 }[e.key];
            if (to !== undefined) { e.preventDefault(); all[(to + all.length) % all.length]?.focus(); }
            else if (e.key === "Tab") { e.preventDefault(); close(true); }
        });
        document.addEventListener("pointerdown", (e) => {
            if (menu.hidden || e.target.closest("#ah-ses-ctx") || e.target.closest("[data-ses-more]")) return;
            close(false);
        }, true);
        document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !menu.hidden) { e.preventDefault(); e.stopPropagation(); close(true); } }, true);
        // scrolling the list (or the page) moves the row away from its menu; the chat scrolling does not
        document.addEventListener("scroll", (e) => { const t = e.target; if (t === document || (t !== menu && (t.contains(list) || list.contains(t)))) close(false); }, true);
        window.addEventListener("resize", () => close(false));
    }

    function wireEvents() {
        wireSessionContextMenu();
        // Sessions rail events
        $("ah-ses-collapse-btn")?.addEventListener("click", () => toggleRail(false));
        $("ah-ses-expand-btn")?.addEventListener("click", () => toggleRail(true));
        $("ah-ses-new-btn")?.addEventListener("click", () => createNewSession(false));
        $("ah-ses-slim-new-btn")?.addEventListener("click", () => createNewSession(false));
        $("ah-ses-exp-btn")?.addEventListener("click", () => createNewSession(true));
        $("ah-ses-search-btn")?.addEventListener("click", () => setSessionSearch(!S.searchOpen));
        $("ah-ses-search-x")?.addEventListener("click", () => setSessionSearch(false));
        const searchInp = $("ah-ses-search-input");
        if (searchInp) {
            searchInp.addEventListener("input", (e) => {
                S.searchQuery = e.target.value || "";
                renderSessionsRail();
            });
            searchInp.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); setSessionSearch(false); } });
            searchInp.addEventListener("blur", () => { setTimeout(() => { if (S.searchOpen && !searchInp.value.trim() && document.activeElement !== searchInp) setSessionSearch(false); }, 160); });
        }
        $("ah-sessions-panel")?.addEventListener("click", (e) => {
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
                        const cur = currentSessionObj();
                        if (cur && cur.title !== val) revealSession(S.activeId, "renamed");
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
                if (text) { revealSession(S.activeId, "message sent"); maybeAutonameFromPrompt(text); }
            }, true);
            chatInput.addEventListener("keydown", (e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                    const text = (chatInput.value || "").trim();
                    if (text) { revealSession(S.activeId, "message sent"); maybeAutonameFromPrompt(text); }
                }
            }, true);
        }

        // Character "@" picker
        $("ah-attach-char")?.addEventListener("click", (e) => {
            e.stopPropagation();
            const m = $("attach-menu");
            if (m) m.hidden = true;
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
            if (pop && !pop.hidden && !pop.contains(e.target) && !e.target.closest("#ah-attach-char")) {
                pop.hidden = true;
            }
        });

        // Outputs panel actions
        $("ah-out-close-btn")?.addEventListener("click", () => html.classList.remove("ah-narrow-outputs"));
        $("ah-review-btn")?.addEventListener("click", () => {
            const cur = currentSessionObj();
            const items = S.outputs.filter((r) => r.status === "done" && r.name && !S.pendingDelete[r.name]).map((r) => ({ name: r.name, date: r.date }));
            clog(`Opened Quick Review over this session's ${items.length} result(s).`);
            if (!items.length) { AH.toast("This session has no results to review yet.", "error"); return; }
            window.dispatchEvent(new CustomEvent("ah-open-review", { detail: { items, label: (cur && cur.title) || "This session" } }));
        });
        $("ah-exp-toggle-btn")?.addEventListener("click", () => {
            S.expOverride = !isExpMode();
            if (S.expOverride) loadExperimentsIfNeeded(true);
            animateCreateLayout();
            applyLayout();
            renderOutputsPanel();
            clog(`Experiment mode ${S.expOverride ? "ON" : "OFF"}.`);
        });
        $("ah-exp-compare-btn")?.addEventListener("click", openExperimentCompare);
        $("ah-exp-clear-btn")?.addEventListener("click", () => {
            S.expPinned = [];
            scheduleSave("experiment pins");
            const tl = $("ah-outputs-timeline");
            if (tl) hydrateExpCards(tl);
            updateExpBottomBar();
        });
        // Folding only hides the comment box and Send button, so anything typed stays in place. Not saved.
        $("ah-exp-fold-btn")?.addEventListener("click", (e) => {
            const bar = $("ah-exp-bar");
            const closed = bar.classList.toggle("closed");
            const draft = !!($("ah-exp-general-note")?.value || "").trim();
            e.currentTarget.textContent = closed ? (draft ? "Show feedback (draft kept)" : "Show feedback") : "Hide feedback";
            e.currentTarget.setAttribute("aria-expanded", closed ? "false" : "true");
        });
        $("ah-exp-send-btn")?.addEventListener("click", sendExperimentFeedbackToAgent);
        $("ah-exp-general-note")?.addEventListener("input", (e) => { S.expGeneralNote = e.target.value; scheduleSave("experiment comments"); });
        window.addEventListener("ah-ratings-changed", () => {
            const tl = $("ah-outputs-timeline");
            if (!tl || !isExpMode()) return;
            hydrateExpCards(tl);
            updateExpBottomBar();
        });

        // Pod card clicks (auto-stop switch, stray stop)
        $("ah-pod-card")?.addEventListener("click", (e) => {
            if (e.target.closest("#ah-autostop-switch")) {
                toggleAutoTerminate();
                return;
            }
            const podAct = e.target.closest("[data-ah-pod-act]");
            if (podAct) {
                const act = podAct.dataset.ahPodAct;
                clog(`Pod card button "${act}" pressed by ${window.__crdActor === "harness" ? "harness" : (window.__crdRecentInput && window.__crdRecentInput() ? "user" : "app (automatic)")}.`);
                if (act === "gpu-order" && typeof window.openGpuOrderWindow === "function") window.openGpuOrderWindow();
                else if (act === "logs" && typeof window.openDiagnostics === "function") window.openDiagnostics("app");
                else if (act === "toggle-setup") { G.setupOpen = !G.setupOpen; renderPodCard(); }
                else if (act === "toggle-files") { G.filesOpen = !G.filesOpen; renderPodCard(); }
                else if (act === "toggle-race") { G.raceOpen = !G.raceOpen; renderPodCard(); }
                else if (act === "toggle-queue") { G.queueOpen = !G.queueOpen; renderPodCard(); }
                else if (act === "stall-actions") $("btn-stall-reopen")?.click();
                else if (act === "queue-cancel-all") $("btn-queue-cancel-all")?.click();
                else if (act === "queue-clear") $("btn-queue-clear")?.click();
                else if (act === "job") {
                    const b = Array.from(document.querySelectorAll("#queue-list button[data-act]")).find((x) => x.dataset.act === podAct.dataset.jobAct && x.dataset.id === podAct.dataset.jobId);
                    if (b) b.click();
                    else { clog(`Queue action "${podAct.dataset.jobAct}" for job ${podAct.dataset.jobId}: no matching button in the queue list.`); AH.toast("The queue changed. Try again in a moment.", "error"); }
                }
                else if (act === "retry") { const b = $("btn-stall-retry"); if (b) b.click(); else if (typeof window.retryFailedLaunch === "function") window.retryFailedLaunch(); }
                else if (act === "stop") { const b = $("btn-stall-terminate"); if (b) b.click(); else if (typeof window.terminatePod === "function") window.terminatePod(); }
                return;
            }
            if (e.target.closest("#ah-stray-stop-btn")) {
                const btns = Array.from(document.querySelectorAll("#stray-pod-rows button"));
                btns.forEach((b) => b.click());
            }
        });

        // Timeline & Experiment grid delegation
        $("ah-outputs-timeline")?.addEventListener("click", async (e) => {
            const nbView = e.target.closest(".ah-nb-view-btn");
            if (nbView) {
                const jid = nbView.dataset.nbJob || "";
                if (jid) fetch(`/api/nano-banana/window/${encodeURIComponent(jid)}/show`, { method: "POST" }).catch(() => {});
                return;
            }
            if (e.target.closest(".ah-nb-signin-btn")) {
                fetch("/api/nano-banana/open", { method: "POST" }).catch(() => {});
                return;
            }
            const nbRetry = e.target.closest(".ah-nb-retry-btn");
            if (nbRetry) {
                const jid = nbRetry.dataset.nbJob || "";
                const bid = nbRetry.dataset.nbBatch || "";
                const idx = Number(nbRetry.dataset.nbIdx || 0);
                const card = _nbFind({ job_id: jid, batch_id: bid, plan_index: idx });
                if (!card) return;
                nbRetry.disabled = true;
                card.stage = "starting";
                card.message = "Retrying...";
                card.status = "running";
                card.error = "";
                card.refused = false;
                card.started_at = Date.now();
                card.finished_at = null;
                _nbSyncSession();
                renderOutputsPanel();
                try {
                    const res = await apiJson("/api/nano-banana/retry", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({
                            job_id: card.job_id,
                            prompt: card.prompt,
                            user_request: card.user_request,
                            aspect_ratio: card.aspect_ratio,
                            resolution: card.resolution || "",
                            model: card.model,
                            plan_index: card.plan_index,
                            batch_id: card.batch_id,
                            previous_conversation_id: card.conversation_id,
                            retry_count: Number(card.retry_count || 0),
                        }),
                    });
                    if (res && res.ok && res.job_id) {
                        card.job_id = String(res.job_id);
                        card.retry_count = Number(card.retry_count || 0) + 1;
                    } else if (res && res.ok === false) {
                        card.status = "failed";
                        card.stage = "error";
                        card.error = String(res.error || "Retry failed.");
                        if (d && d.run_id) card.run_id = String(d.run_id);
        else if (!card.run_id && S.activeRunId) card.run_id = String(S.activeRunId);
        card.finished_at = Date.now();
                    }
                } catch (err) {
                    card.status = "failed";
                    card.stage = "error";
                    card.error = String((err && err.message) || "Retry failed.");
                    if (d && d.run_id) card.run_id = String(d.run_id);
        else if (!card.run_id && S.activeRunId) card.run_id = String(S.activeRunId);
        card.finished_at = Date.now();
                }
                _nbSyncSession();
                scheduleSave("nano banana retry");
                renderOutputsPanel();
                return;
            }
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
            if (e.target.closest(".ah-idle-pod [data-pp-del]")) {   // the same two-step delete as the parked panel
                onParkedPanelClick(e);
                renderOutputsPanel();
                setTimeout(renderOutputsPanel, 3600);
                return;
            }
            const nodesBtn = e.target.closest("[data-ah-nodes]");
            if (nodesBtn) {
                const id = nodesBtn.dataset.ahNodes;
                PROG_OPEN[id] = !PROG_OPEN[id];
                const wrap = nodesBtn.nextElementSibling;   // no rebuild: the list slides open / closed
                if (wrap) wrap.classList.toggle("open", !!PROG_OPEN[id]);
                nodesBtn.setAttribute("aria-expanded", String(!!PROG_OPEN[id]));
                return;
            }
            const detBtn = e.target.closest("[data-ah-toggle-details]");
            if (detBtn) {
                const k = detBtn.dataset.ahToggleDetails;
                S.expandedCards[k] = !S.expandedCards[k];
                const cardEl = detBtn.closest(".ah-out-card");
                const wrap = cardEl && cardEl.querySelector(".ah-out-details-wrap");
                if (wrap) {   // no rebuild: the panel slides open / closed
                    wrap.classList.toggle("open", !!S.expandedCards[k]);
                    if (S.expandedCards[k]) wrap.removeAttribute("inert"); else wrap.setAttribute("inert", "");
                    detBtn.textContent = S.expandedCards[k] ? "Hide details" : "Details";
                } else renderOutputsTimeline();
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
            const nbViewBtn = e.target.closest("[data-ah-nb-view]");
            if (nbViewBtn) {
                try {
                    await apiJson(`/api/nano-banana/window/${encodeURIComponent(nbViewBtn.dataset.ahNbView)}/show`, { method: "POST" });
                } catch (err) { AH.toast("Could not open live window: " + (err && err.message || err), "error"); }
                return;
            }
            const nbSignInBtn = e.target.closest("[data-ah-nb-signin]");
            if (nbSignInBtn) {
                try {
                    await apiJson("/api/nano-banana/open", { method: "POST" });
                } catch (err) { AH.toast("Could not open Gemini sign-in: " + (err && err.message || err), "error"); }
                return;
            }
            const retryBtn = e.target.closest("[data-ah-retry-job]");
            if (retryBtn) {
                const jid = retryBtn.dataset.ahRetryJob;
                const job = S.queueJobs.find((x) => x.job_id === jid);
                if (job) {
                    try {
                        if (job.source === "nano_banana") {
                            const res = await apiJson("/api/nano-banana/retry", {
                                method: "POST",
                                headers: { "Content-Type": "application/json" },
                                body: JSON.stringify({
                                    queue_job_id: job.job_id,
                                    job_id: job.nb_job_id || "",
                                    prompt: (job.params && job.params.prompt) || job.prompt || "",
                                    aspect_ratio: job.nb_aspect_ratio || "",
                                    resolution: job.nb_resolution || "",
                                    previous_conversation_id: job.nb_conversation_id || "",
                                    retry_count: job.nb_retry_count || 0,
                                }),
                            });
                            if (res && res.ok === false) {
                                AH.toast("Retry failed: " + (res.error || "Unknown error"), "error");
                            } else {
                                AH.toast("Retrying Nano Banana image");
                            }
                            await refreshOutputsData();
                        } else {
                            await apiJson("/api/queue", {
                                method: "POST",
                                headers: { "Content-Type": "application/json" },
                                body: JSON.stringify({
                                    session_id: S.activeId || "",
                                    source: job.source || "user",
                                    models: job.models || [],
                                    params: job.params || {},
                                    recipe_id: job.recipe_id || "",
                                    workflow: job.workflow || null,
                                }),
                            });
                            AH.toast("Re-queued image");
                            await refreshOutputsData();
                        }
                    } catch (err) { AH.toast("Retry failed: " + (err && err.message || err), "error"); }
                }
                return;
            }
            const playPiece = e.target.closest("[data-ah-play-piece]");
            if (playPiece) { playPieceOverlay(playPiece.dataset.ahPlayPiece, playPiece.dataset.pieceName || ""); return; }
            const openThumb = e.target.closest("[data-ah-open-output]");
            if (openThumb) {
                if (HV.swallowOpen) { HV.swallowOpen = false; clog("Touch: first tap on an output shows its action bar; tap again to open the viewer."); return; }
                const name = openThumb.dataset.ahOpenOutput;
                if (name) openOutputInViewer(name).catch(() => {});
                return;
            }
            const moreBtn = e.target.closest("[data-xp-more]");
            if (moreBtn) {
                const k = moreBtn.dataset.xpMore;
                if (S.xpOpen.has(k)) S.xpOpen.delete(k); else S.xpOpen.add(k);
                fitIntent(moreBtn.parentElement);
                return;
            }
            const pinBtn = e.target.closest("[data-xp-pin]");
            if (pinBtn) {
                const name = pinBtn.dataset.xpPin;
                S.expPinned = S.expPinned.includes(name)
                    ? S.expPinned.filter((x) => x !== name)
                    : S.expPinned.concat(name).slice(-2);
                scheduleSave("experiment pins");
                hydrateExpCards(e.currentTarget);
                updateExpBottomBar();
                return;
            }
            const starBtn = e.target.closest("[data-xp-star]");
            if (starBtn) {
                const box = starBtn.closest(".ah-xp-rate");
                const tl = e.currentTarget;
                const val = Number(starBtn.dataset.xpStar);
                const name = box.dataset.xpName, date = box.dataset.xpDate;
                xpSetScore(name, date, xpScore(name, date) === val ? 0 : val);   // same star again clears it
                hydrateExpCards(tl);
                updateExpBottomBar();
            }
        });
        $("ah-outputs-timeline")?.addEventListener("input", (e) => {
            const noteInp = e.target.closest("[data-xp-note]");
            if (noteInp) {
                writeNote(noteInp.dataset.xpNote, noteInp.value, true);
                updateExpBottomBar();
            }
        });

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
                const dm = $("ah-drop-modal");
                if (dm && !dm.hidden) { e.preventDefault(); closeDropModal(); return; }
                const pop = $("ah-char-popover");
                if (pop && !pop.hidden) { e.preventDefault(); pop.hidden = true; return; }
            }
            if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey) {
                const k = String(e.key || "").toLowerCase();
                if (k === "b") { e.preventDefault(); toggleRail(); }
                else if (k === "n") { e.preventDefault(); createNewSession(false); }
            }
        }, true);

        // Observe the classic containers so Outputs and the saved session follow plans / images as they arrive.
        const watch = (el, fn) => { if (el) new MutationObserver(fn).observe(el, { childList: true, subtree: true, attributes: true, attributeFilter: ["class", "style", "hidden"] }); };
        watch($("chat-gen-list"), () => {
            clearTimeout(wireEvents._genT);
            wireEvents._genT = setTimeout(() => { syncOutputsRecords(); if (createVisible()) renderOutputsPanel(); if (paintRunEst()) runProgTicker(); }, 150);
        });
        onEveryChatBox((chatBox) => watch(chatBox, () => {
            if (chatBox.id !== "assistant-messages") { hiddenChatChanged(chatBox); return; }
            if (CHAT && CHAT.busy) return;
            clearTimeout(wireEvents._snapT);
            wireEvents._snapT = setTimeout(() => scheduleSave("the chat changed"), 400);
        }));
        // The same live events app.js receives (status, progress, downloads, queue) feed the pod card directly.
        window.addEventListener("ah-progress-event", (e) => onProgressEvent(e.detail));
        // Long-form 12: a film's shot progress changed -> redraw the Outputs cards (they show "Shot N of M rendering").
        window.addEventListener("ah-films-changed", () => scheduleLiveRender());
        window.addEventListener("ah-chat-turn", (e) => {
            const sid = e && e.detail && e.detail.sid;
            setTimeout(() => {
                // a reply that ended in a hidden session is saved to that session, never to the open one
                if (sid && sid !== "default" && sid !== S.activeId) saveHiddenSession(sid, "a reply finished");
                else saveSessionNow("a reply finished");
            }, 900);
        });
        window.addEventListener("pagehide", saveOnUnload);
        window.addEventListener("beforeunload", saveOnUnload);
        document.addEventListener("visibilitychange", () => { if (document.hidden) saveOnUnload(); });
        // coming back to the page: catch the time left up at once and start counting again
        document.addEventListener("visibilitychange", () => { if (!document.hidden && tickTimes()) runProgTicker(); });
        wireHoverBar();
        watchFavChanges();
        window.addEventListener("ah-plan-retry", (e) => onPlanRetry((e && e.detail) || {}));
        // The gallery viewer deleted an image that is in this session: it leaves the Outputs panel too.
        window.addEventListener("ah:output-deleted", (e) => {
            const name = e && e.detail && e.detail.name;
            if (!name) return;
            const inSession = S.outputs.some((r) => r.name === name) || (S.queueJobs || []).some((j) => outName(j) === name && jobOwner(j) === S.activeId) || S.owner["img:" + name] === S.activeId;
            if (!inSession) return;
            clog(`The gallery deleted ${name}; removing it from this session's Outputs.`);
            forgetOutput(name);
            renderOutputsPanel();
        });

        // Layout resize & look listeners
        const vc = $("view-chat");
        if (vc && window.ResizeObserver) new ResizeObserver(scheduleLayout).observe(vc);
        window.addEventListener("resize", scheduleLayout);
        window.addEventListener("ah-look", () => {
            scheduleLayout();
            if (AH.isOn()) {
                refreshOutputsData();
                refreshParkedPods();
                ensureParkedSettings();
            }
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

    // While the Outputs panel is being scrolled, the endless pulses and sheens hold still (ah_create.css, .ah-scrolling).
    // Each one forces a new picture 60 times a second, and every picture re-blurs the glass panels: that made scrolling stutter.
    function pauseLoopsWhileScrolling() {
        const sc = $("ah-outputs-scroll");
        if (!sc) return;
        const html = document.documentElement;
        let timer = 0;
        sc.addEventListener("scroll", () => {
            if (!timer) html.classList.add("ah-scrolling");
            clearTimeout(timer);
            timer = setTimeout(() => { timer = 0; html.classList.remove("ah-scrolling"); }, 180);
        }, { passive: true });
    }

    // ------------------------------------------------------------------ Init
    function init() {
        window.__ahGetActiveSessionId = () => S.activeId || "";
        window.addEventListener("ah-agent-busy-changed", () => renderSessionsRail());
        window.addEventListener("ah-agent-run", (e) => onAgentRunMapped(e.detail || {}));
        window.addEventListener("ah-session-chat", (e) => onSessionChat(e.detail || {}));
        window.addEventListener("crd-live-pods", (e) => onLivePods(e.detail || {}));
        window.addEventListener("ah-approval-done", (e) => { TAGS.approvals.delete((e.detail || {}).approvalId); syncSessionTags(); });
        // Gallery: which empty sessions have come to life here, and "pictures were added to a session".
        window.__ahSessionRevealed = (id) => S.revealed.has(id);
        window.addEventListener("ah-sessions-changed", () => loadSessions());
        buildCreateDom();
        wireEvents();
        pauseLoopsWhileScrolling();
        loadSessions().then(() => createNewSession(false));
        refreshOutputsData();
        if (!window.__civitaiPublishedLoaded) {
            apiJson("/api/civitai/published").then((r) => {
                const pub = (r && r.published) || {};
                window.__civitaiPublished = window.__civitaiPublished || new Map();
                for (const [k, v] of Object.entries(pub)) window.__civitaiPublished.set(k, v);
                window.__civitaiPublishedLoaded = true;
                if (HV.card && HV.bar && HV.bar.classList.contains("on")) showHoverBar(HV.card);
            }).catch(() => {});
        }
        window.addEventListener("civitai-published-changed", () => {
            if (HV.card && HV.bar && HV.bar.classList.contains("on")) showHoverBar(HV.card);
        });
        refreshParkedPods();
        ensureParkedSettings();
        const viewsEl = $("views");
        if (viewsEl && "MutationObserver" in window && !viewsEl._ahParkedObs) {
            viewsEl._ahParkedObs = true;
            new MutationObserver(() => {
                if (AH.isOn() && document.querySelector("#ah-view-settings .ah-settings-card") && !$("ah-parked-settings")) {
                    ensureParkedSettings();
                }
            }).observe(viewsEl, { childList: true });
        }
        applyLayout();
        document.addEventListener("change", (e) => {
            const box = e.target && e.target.matches && e.target.matches("[data-ah-reclaim]") ? e.target : null;
            const src = $("queue-reclaim");
            if (!box || !src) return;
            src.checked = box.checked;
            src.dispatchEvent(new Event("change", { bubbles: true }));
        });
        // One light timer: fast while something is happening, slow when idle, silent when the Create page is not on screen.
        let lastPoll = Date.now();
        setInterval(() => {
            if (document.hidden || !AH.isOn()) return;
            if (currentKeepWarmSecs() > 0 || S.parked.count > 0 || activeBootsList().length > 0) renderParkedPill();
            // background boots change without a push: re-read the pool every ~6 s while any are running
            if (activeBootsList().length > 0 && !PP.open && (Date.now() - (PP.lastPoll || 0)) > 6000) { PP.lastPoll = Date.now(); refreshParkedPods(); }
            if (!createVisible()) return;
            const st = S.podStatus || window.__lastPodStatus || {};
            const busy = (!["offline", "idle"].includes(String(st.status || "offline").toLowerCase())) || openJobs().some((j) => JOB_LIVE.includes(String(j.status || "").toLowerCase()));
            const tl = $("ah-outputs-timeline");
            if (tl && busy) {
                tl.querySelectorAll("[data-exec-start]").forEach((el) => { el.textContent = fmtDuration(serverNow(S.podStatus) - Number(el.dataset.execStart)); });
            }
            if (tl) {
                // a parked pod's countdown ticks while idle too (its time lives on the pod, not on an output record)
                tl.querySelectorAll("[data-delete-at]").forEach((el) => {
                    const text = fmtMin(Number(el.dataset.deleteAt) - Date.now() / 1000);
                    if (el.textContent !== text) el.textContent = text;
                });
            }
            const stN = String(st.status || "offline").toLowerCase();
            if (stN === "creating" || stN === "starting" || stN === "running" || stN === "terminating") renderPodCard();   // search / billed clocks tick every second
            if (Date.now() - lastPoll >= (busy ? 2500 : 8000)) {
                lastPoll = Date.now();
                refreshOutputsData();
            }
        }, 1000);
        clog("Create view ready (3-panel layout, sessions that save fully, per-session outputs, live generation detail, experiment compare, drag-and-drop).");
    }

    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
    else init();
})();


// Live 1s timer tick for running Nano Banana cards in the Outputs panel
(function () {
    setInterval(() => {
        if (document.hidden) return;
        const tl = document.getElementById("ah-outputs-timeline");
        if (!tl || tl.offsetParent === null) return;
        const cards = tl.querySelectorAll('.ah-nb-card[data-nb-running="1"]');
        if (!cards.length) return;
        cards.forEach((el) => {
            const started = Number(el.dataset.nbStarted || 0);
            const t = el.querySelector(".ah-nb-timer");
            if (t && started > 0) {
                t.textContent = `${Math.max(0, Math.floor((Date.now() - started) / 1000))}s`;
            }
        });
    }, 1000);
})();

/* Comfy RunPod Dashboard — frontend logic.
   Talks to the FastAPI backend over REST + WebSocket.
   All console logs use the [Dashboard] prefix with actual values, per AGENTS.md. */

"use strict";

const $ = (id) => document.getElementById(id);

// ACTOR TAGGING (2026-12-24): every request this page makes says who caused it.
// The harness sets window.__crdActor = "harness" on the page it drives; a real
// person's window never has it, so it is "user". Also reports whether a real
// mouse/keyboard input happened in the last 3 s (X-CRD-Trusted).
(function installActorFetch() {
    if (window.__crdFetchWrapped) return;
    window.__crdFetchWrapped = true;
    let lastTrusted = 0;
    ["pointerdown", "click", "keydown"].forEach((ev) => window.addEventListener(ev, (e) => {
        if (e.isTrusted) lastTrusted = Date.now();
    }, true));
    window.__crdRecentInput = () => (Date.now() - lastTrusted) < 3000;
    const orig = window.fetch.bind(window);
    window.fetch = function (input, init) {
        try {
            const trusted = (Date.now() - lastTrusted) < 3000 ? "1" : "0";
            // harness flag set -> harness; real input in last 3 s -> user; else the app itself (timers).
            const actor = window.__crdActor === "harness" ? "harness" : (trusted === "1" ? "user" : "app");
            const h = new Headers((init && init.headers) || (input instanceof Request ? input.headers : undefined));
            if (!h.has("X-CRD-Actor")) h.set("X-CRD-Actor", actor);
            h.set("X-CRD-Trusted", trusted);
            init = Object.assign({}, init || {}, { headers: h });
        } catch (e) { /* never block a request over tagging */ }
        return orig(input, init);
    };
})();

// Parse an AI-provided resolution string like "1024x1024" or "1152x896" into
// a width/height number. Returns the Nth dimension (0=width, 1=height), or 0
// when the string is not a valid "WxH" pair. Used by generate() when the AI
// sets a resolution via set_resolution (fix 2026-08-31).
function parseResolution(res, index) {
    const m = /^\s*(\d+)\s*[xX]\s*(\d+)\s*$/.exec(String(res || ""));
    if (!m) return 0;
    return index === 0 ? parseInt(m[1], 10) : parseInt(m[2], 10);
}

const state = {
    gpus: [],
    computeProvider: "runpod_pod",
    // AUTO-SELECT TRACKING (user request 2026-09-27): true when the GPU in the
    // dropdown was chosen by the app's auto-selection (not by the user). It is
    // cleared — and the dropdown reset — when the pod terminates, so the next
    // launch auto-selects again. A GPU the user picked by hand is never cleared.
    gpuAutoSelected: false,
    podStatus: { status: "offline" },
    generating: false,
    ws: null,
    selectedRecipe: null,   // the recipe id currently driving generation (null = use the workflow template)
    recipeLibrary: null,    // the full library (models + workflows + recipes) for URL lookups
    queue: [],              // generation queue jobs (user mandate 2026-09-21)
    // AI-set generation settings that have no dedicated input field (the
    // sampler/scheduler/resolution live inside the workflow graph). The AI
    // sets them via set_sampler / set_scheduler / set_resolution; they are
    // passed through to build_workflow / generate so a fresh workflow is
    // built with the AI's chosen values (fix 2026-08-31, seen live 12:00 run:
    // these actions failed with "Unknown action type" because the frontend
    // had no handlers for them).
    sampler: "",
    scheduler: "",
    resolution: "",
    // REFERENCE IMAGE (user request 2026-10-02): the stored filename of the
    // picture highlighted in the reference picker ("" = none). How an attached
    // picture is USED is decided by the AI, never by the app.
    referenceImage: "",
    // ATTACHMENTS (user mandate 2026-11-25): the pictures/clips attached to the
    // NEXT message, each with its chat-unique number. They show in the tray above
    // the input, move INTO the sent message, and are sent with the turn so the AI
    // can line up "image 1" with the right file. Numbers are unique for the whole
    // chat and restart at 1 in a new chat.
    attachments: [],
    // PRIOR-TURN ATTACHMENTS (user decision 2026-11-26): every attachment sent
    // this chat, keyed by its chat-unique number, so a later turn can still name
    // an earlier file (the AI must never guess a filename).
    chatAttachments: [],
    attachCounter: 0,
    // TOKEN USAGE (Mods_to_make.md line 23, 2026-10-02): exact from OpenRouter.
    chatTokensTotal: 0,
    lastContextTokens: 0,
    // ENDPOINT SELECTION (user request 2026-11-01): running real spend for
    // this chat, accumulated from OpenRouter's exact usage.cost.
    chatCostTotal: 0,
    // CONVERSATION ID (user report 2026-11-28, "Cost tracking"): one id per chat
    // (a fresh one on Clear Chat / app start). Every turn sends it so the app can
    // sum and average WHOLE-conversation costs for the endpoint picker's
    // new-chat estimate.
    conversationId: (crypto.randomUUID ? crypto.randomUUID() : `conv-${Date.now()}-${Math.random().toString(16).slice(2)}`),
};

/* ---------------- Token usage (Mods_to_make.md line 23, 2026-10-02) ----------------
   Exact token counts from OpenRouter. `formatUsage` renders ONE turn's usage;
   `updateTokenLine` keeps the AI-panel running total + context size current. */
function formatUsage(usage) {
    if (!usage || typeof usage !== "object") return "";
    const p = Number(usage.prompt_tokens) || 0;
    const c = Number(usage.completion_tokens) || 0;
    const t = Number(usage.total_tokens) || (p + c);
    const r = Number(usage.reasoning_tokens) || 0;
    const cached = Number(usage.cached_tokens) || 0;
    const cacheWrite = Number(usage.cache_write_tokens) || 0;
    if (!t) return "";
    let s = `${t.toLocaleString()} tokens (${p.toLocaleString()} in + ${c.toLocaleString()} out`;
    if (r) s += `, ${r.toLocaleString()} reasoning`;
    if (cached) s += `, ${cached.toLocaleString()} cached`;
    if (cacheWrite) s += `, ${cacheWrite.toLocaleString()} cache write`;
    s += ")";
    // ENDPOINT SELECTION (user request 2026-11-01): show the endpoint that
    // actually served the turn and OpenRouter's exact charge.
    const provider = usage.provider || usage.provider_slug || "";
    // A subscription engine has no OpenRouter endpoint, so a leftover "quantization" (it showed
    // "Claude subscription us") is never appended to it.
    const isSub = /subscription|google plan|antigravity/i.test(String(provider));
    // An unknown quantization showed as "Relace unknown" (harness 2026-12-19): leave it out instead.
    const quant = isSub || /^unknown$/i.test(String(usage.quantization || "")) ? "" : (usage.quantization || "");
    const cost = Number(usage.cost ?? usage.total_cost) || 0;
    if (provider) s += ` · ${provider}${quant ? " " + quant : ""}`;
    if (cost) s += ` · $${cost.toFixed(6)}`;
    return s;
}

function updateTokenLine(usage, cc) {
    if (!usage || typeof usage !== "object") return;
    const t = Number(usage.total_tokens) || 0;
    const ctx = Number(usage.context_tokens) || Number(usage.prompt_tokens) || 0;
    const cost = Number(usage.cost ?? usage.total_cost) || 0;
    // a reply in a hidden session counts towards that session, not the one on screen
    const hidden = !!(cc && cc !== visibleChat);
    const into = hidden ? (cc.saved || (cc.saved = {})) : state;
    if (t) into.chatTokensTotal = (into.chatTokensTotal || 0) + t;
    if (ctx) into.lastContextTokens = ctx;
    if (cost) into.chatCostTotal = (into.chatCostTotal || 0) + cost;
    if (hidden) return;
    const el = $("assistant-token-line");
    if (!el) return;
    const parts = [];
    if (state.lastContextTokens) parts.push(`Context: ${state.lastContextTokens.toLocaleString()} tokens`);
    if (state.chatTokensTotal) parts.push(`This chat: ${state.chatTokensTotal.toLocaleString()} tokens`);
    if (state.chatCostTotal) parts.push(`cost $${state.chatCostTotal.toFixed(6)}`);
    if (parts.length) { el.textContent = parts.join("  ·  "); el.hidden = false; }
}

/* ---------------- Reference image (user request 2026-10-02) ----------------
   The user attaches a picture the generator should start from (img2img). The
   picture is stored locally (the backend reference_images store) and its
   filename rides with every agent run; the backend uploads it to the pod and
   the workflow builder starts from it. */
let referenceImagesCache = [];

async function loadReferenceImages() {
    try {
        const res = await api("/api/reference-images");
        referenceImagesCache = Array.isArray(res && res.images) ? res.images : [];
    } catch (err) {
        referenceImagesCache = [];
        log(`Could not load reference images: ${err?.message || err}`, "warn");
    }
    return referenceImagesCache;
}

function renderReferenceGrid() {
    const grid = $("reference-grid");
    if (!grid) return;
    grid.innerHTML = "";
    const empty = $("reference-empty");
    if (empty) empty.hidden = referenceImagesCache.length > 0;
    const sheetMode = referenceSheetMode;
    for (const item of referenceImagesCache) {
        const slot = sheetMode ? referenceSheetPick.indexOf(item.filename) : -1;
        const selected = sheetMode ? slot >= 0 : item.filename === state.referenceImage;
        const tile = document.createElement("div");
        tile.className = "reference-tile" + (selected ? " selected" : "");
        // STABLE IDENTITY (2026-10-02, harness refimg_store): the tooltip below
        // changes when a photo is chosen, so anything that needs to find THIS
        // picture later (the harness, a future keyboard handler) must not match
        // on the tooltip. data-filename always holds the stored filename.
        tile.dataset.filename = item.filename;
        tile.title = sheetMode
            ? (selected ? `Panel ${slot + 1} of the reference sheet — click to remove it.` : item.filename)
            : item.filename;
        const img = document.createElement("img");
        img.src = `/api/reference-images/${encodeURIComponent(item.filename)}`;
        img.alt = item.filename;
        tile.appendChild(img);
        // The panel number, so the sheet order is never a guess.
        if (selected) {
            const badge = document.createElement("span");
            badge.className = "reference-slot";
            badge.textContent = String(slot + 1);
            tile.appendChild(badge);
        }
        const del = document.createElement("button");
        del.className = "reference-del";
        del.textContent = "✕";
        del.title = "Delete this reference picture";
        del.addEventListener("click", async (ev) => {
            ev.stopPropagation();
            await deleteReferenceImage(item.filename);
        });
        tile.appendChild(del);
        tile.addEventListener("click", () => {
            if (sheetMode) {
                toggleSheetPick(item.filename);
            } else {
                selectReference(item.filename);
                closeReferencePicker();
            }
        });
        grid.appendChild(tile);
    }
}

async function referenceShowGallery() {
    const grid = $("reference-grid");
    if (!grid) return;
    grid.innerHTML = '<div class="muted">Loading the gallery…</div>';
    let items = [];
    try { items = await fetchOutputsList(); } catch { /* keep empty */ }
    const imgs = (Array.isArray(items) ? items : []).filter((it) => /\.(png|jpe?g|webp)$/i.test(it.name || it.filename || ""));
    grid.innerHTML = "";
    if (!imgs.length) { grid.innerHTML = '<div class="muted">No generated images yet.</div>'; return; }
    for (const it of imgs) {
        const name = it.name || it.filename;
        const url = `/api/outputs/thumb?date=${encodeURIComponent(it.date || "")}&name=${encodeURIComponent(name)}`;
        const tile = document.createElement("div");
        tile.className = "reference-tile gallery-tile";
        const img = document.createElement("img");
        img.src = url;
        img.title = name;
        tile.appendChild(img);
        tile.addEventListener("click", async () => {
            try {
                const res = await api("/api/reference-images/from-output", { method: "POST", body: JSON.stringify({ name }) });
                if (!res || !res.filename) throw new Error((res && res.error) || "copy failed");
                addAttachment([res.filename], "reference", name, "image");
                closeReferencePicker();
            } catch (err) { toast(`Could not use that image: ${err?.message || err}`, "error"); }
        });
        grid.appendChild(tile);
    }
}

async function openReferencePicker() {
    referenceSheetMode = false;
    referenceSheetPick = [];
    updateSheetButtons();
    await loadReferenceImages();
    renderReferenceGrid();
    // Say out loud what this window is asking for in the current mode — in the
    // TITLE as well as the hint, so "Reference picture" never contradicts a
    // window that is actually asking for four people.
    const title = $("reference-modal-title-text");
    if (title) title.textContent = "Reference picture";
    const hint = $("reference-mode-hint");
    if (hint) hint.textContent = "Pick ONE picture to attach. How it is used is decided by the AI from your words — it never copies the picture unless you ask it to.";
    const ov = $("reference-overlay");
    if (ov) ov.hidden = false;
}

function closeReferencePicker() {
    const ov = $("reference-overlay");
    if (ov) ov.hidden = true;
}

/* REFERENCE SHEET (user request 2026-11-24): pick 2-6 photos of the same
   person; the app combines them into ONE numbered grid so the generator sees
   the face and body from several angles instead of a single view. */
let referenceSheetMode = false;
let referenceSheetPick = [];
const REFERENCE_SHEET_MAX = 6;

function updateSheetButtons() {
    const modeBtn = $("reference-sheet-mode");
    const useBtn = $("reference-sheet-use");
    if (modeBtn) {
        modeBtn.classList.toggle("btn-primary", referenceSheetMode);
        modeBtn.textContent = referenceSheetMode ? "Cancel sheet" : "Reference sheet";
    }
    if (useBtn) {
        useBtn.hidden = !referenceSheetMode;
        useBtn.disabled = referenceSheetPick.length < 2;
        useBtn.textContent = referenceSheetPick.length >= 2
            ? `Use selected (${referenceSheetPick.length})`
            : "Use selected (2+)";
    }
}

function toggleSheetMode() {
    referenceSheetMode = !referenceSheetMode;
    referenceSheetPick = [];
    const hint = $("reference-mode-hint");
    if (hint) {
        hint.textContent = referenceSheetMode
            ? "Pick TWO OR MORE photos of the same person. They are combined into one numbered grid (a reference sheet) showing the face and body from several angles. Click a picked photo again to remove it."
            : "Pick ONE picture to attach. How it is used is decided by the AI from your words — it never copies the picture unless you ask it to.";
    }
    updateSheetButtons();
    renderReferenceGrid();
}

function toggleSheetPick(filename) {
    if (!filename) return;
    const at = referenceSheetPick.indexOf(filename);
    if (at >= 0) referenceSheetPick.splice(at, 1);
    else if (referenceSheetPick.length >= REFERENCE_SHEET_MAX) {
        toast(`A reference sheet holds up to ${REFERENCE_SHEET_MAX} photos. Remove one first.`, "error");
        return;
    } else {
        referenceSheetPick.push(filename);
    }
    updateSheetButtons();
    renderReferenceGrid();
}

async function buildReferenceSheet() {
    if (referenceSheetPick.length < 2) {
        toast("Pick at least two photos for the reference sheet.", "error");
        return;
    }
    try {
        const res = await api("/api/reference-images/sheet", {
            method: "POST",
            body: JSON.stringify({ filenames: referenceSheetPick }),
        });
        if (!res || !res.ok || !res.filename) {
            toast(`Could not build the reference sheet: ${(res && res.error) || "unknown error"}`, "error");
            return;
        }
        log(`Reference sheet built from ${referenceSheetPick.length} photos: ${res.filename}.`, "ok");
        state.referenceImage = res.filename;
        referenceSheetMode = false;
        referenceSheetPick = [];
        await loadReferenceImages();
        updateSheetButtons();
        closeReferencePicker();
        toast(`Reference sheet ready (${res.count} photos) — it is attached as the reference picture.`, "success");
    } catch (err) {
        toast(`Could not build the reference sheet: ${err?.message || String(err)}`, "error");
    }
}

function selectReference(filename) {
    if (!filename) return;
    addAttachment([filename], "reference", filename, "image");
    closeReferencePicker();
}

function clearReference() {
    state.referenceImage = "";
    log("Reference image cleared.", "ok");
}

/* ANIMATE (user mandate 2026-11-24): make a video that STARTS FROM a generated
   image. The image is copied into the reference store, the reference chip is set
   to it in "start" mode (so the backend feeds it to the video node as the FIRST
   FRAME — MiniMax H3 image-to-video), and the chat is pre-filled with the request
   so the user only has to send it. */
async function animateImageToVideo(name) {
    const base = String(name || "").replace(/\\/g, "/").split("/").pop();
    if (!base) return;
    try {
        const res = await api("/api/reference-images/from-output", {
            method: "POST",
            body: JSON.stringify({ name: base }),
        });
        if (!res || !res.ok || !res.filename) {
            toast(`Could not set this image as the video's start: ${(res && res.error) || "unknown error"}`, "error");
            return;
        }
        addAttachment([res.filename], "reference", base, "image");
        switchView("chat");
        if (assistantPanelBridge) assistantPanelBridge(true);
        const input = $("assistant-input");
        if (input) {
            input.value = "Make a video from this image";
            input.focus();
        }
        log(`Set '${base}' as the video's first frame — the chat is ready to send.`, "ok");
    } catch (err) {
        toast(`Could not set this image as the video's start: ${err?.message || String(err)}`, "error");
    }
}

async function uploadReferenceFile(file) {
    if (!file) return;
    try {
        const dataUrl = await new Promise((resolve, reject) => {
            const fr = new FileReader();
            fr.onload = () => resolve(String(fr.result || ""));
            fr.onerror = () => reject(new Error("could not read the file"));
            fr.readAsDataURL(file);
        });
        const b64 = dataUrl.includes(",") ? dataUrl.split(",", 2)[1] : dataUrl;
        const res = await api("/api/reference-images", {
            method: "POST",
            body: JSON.stringify({ filename: file.name, data_base64: b64 }),
        });
        if (res && res.ok && res.filename) {
            toast("Reference picture uploaded.", "ok");
            log(`Reference picture uploaded: ${res.filename}.`, "ok");
            await loadReferenceImages();
            renderReferenceGrid();
            selectReference(res.filename);
            closeReferencePicker();
        } else {
            toast(`Upload failed: ${(res && res.error) || "unknown"}`, "error");
        }
    } catch (err) {
        toast(`Upload failed: ${err?.message || err}`, "error");
    }
}

async function deleteReferenceImage(filename) {
    try {
        const res = await api("/api/reference-images", { method: "DELETE", body: JSON.stringify({ filename }) });
        if (res && res.ok) {
            if (state.referenceImage === filename) clearReference();
            await loadReferenceImages();
            renderReferenceGrid();
            log(`Reference picture deleted: ${filename}.`, "ok");
        } else {
            toast(`Delete failed: ${(res && res.error) || "unknown"}`, "error");
        }
    } catch (err) {
        toast(`Delete failed: ${err?.message || err}`, "error");
    }
}

function initReferenceImage() {
    // The old toolbar reference button was replaced by the + menu (attach-add-image, wired in initAttachMenu).
    const close = $("reference-close");
    if (close) close.addEventListener("click", closeReferencePicker);
    const ov = $("reference-overlay");
    if (ov) ov.addEventListener("click", (ev) => { if (ev.target === ov) closeReferencePicker(); });
    const up = $("reference-upload-btn");
    const file = $("reference-file");
    if (up && file) up.addEventListener("click", () => file.click());
    // FROM GALLERY (user report 2026-11-25): pick a generated image as a reference.
    const galBtn = $("reference-gallery-btn");
    if (galBtn) galBtn.addEventListener("click", referenceShowGallery);
    // UPLOAD EVERY CHOSEN FILE (user request 2026-10-02, "use these people"):
    // the picker used to upload only files[0], so attaching several people in
    // one go was impossible. Upload them IN ORDER — the order the user picked
    // them is the face-slot order.
    if (file) file.addEventListener("change", async () => {
        const chosen = Array.from(file.files || []);
        file.value = "";
        for (const f of chosen) {
            await uploadReferenceFile(f);
        }
    });
    // REFERENCE SHEET (user request 2026-11-24).
    const sheetBtn = $("reference-sheet-mode");
    if (sheetBtn) sheetBtn.addEventListener("click", toggleSheetMode);
    const sheetUse = $("reference-sheet-use");
    if (sheetUse) sheetUse.addEventListener("click", buildReferenceSheet);
    initAttachMenu();
    renderAttachTray();
}

/* ===================== ATTACHMENTS: "+" menu, tray, numbering (user mandate 2026-11-25) =====================
   The "+" button opens a nested menu (Add reference image / Save an image as a
   reference / Edit saved references / Saved references > category > reference).
   Attached pictures and clips sit in the tray above the input with their
   chat-unique number and a ✕; on send they move INTO the message. The AI decides
   how each attachment is used and says so in its reply. */
let _attachModelsCache = null;
let _savedRefSources = [];
let _savedRefCats = [];

function _attEsc(s) {
    return String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
}

function attachSrc(a) {
    const base = a && a.source === "saved" ? "/api/saved-references/" : "/api/reference-images/";
    return base + encodeURIComponent(a ? a.filename : "");
}

/* ATTACHMENT VIEWER HELPERS (user report 2026-11-27): flatten a message's
   attachments into ONE viewer list where each attached FILE is its own page. */
function attachmentItemFor(a, filename) {
    const base = a.source === "saved" ? "/api/saved-references/" : "/api/reference-images/";
    return {
        name: filename,
        url: base + encodeURIComponent(filename),
        thumb: "",
        mtime: 0,
        source: a.source || "reference",
        filename,
        label: a.label || filename,
        attach: true,
    };
}

function flattenAttachments(list) {
    const out = [];
    for (const a of (list || [])) {
        for (const fn of (a.filenames || [a.filename]).filter(Boolean)) out.push(attachmentItemFor(a, fn));
    }
    return out;
}

async function modelSupportsVision() {
    try {
        if (!_attachModelsCache) _attachModelsCache = await api("/api/assistant/models");
        const active = _attachModelsCache && _attachModelsCache.active;
        const m = ((_attachModelsCache && _attachModelsCache.models) || []).find((x) => x.id === active);
        return m ? !!m.vision : true;
    } catch { return true; }
}

async function updateVisionBanner() {
    const b = $("attach-banner");
    if (!b) return;
    if (!state.attachments.length) { b.hidden = true; return; }
    const vision = await modelSupportsVision();
    b.hidden = vision;
    if (!vision) {
        b.textContent = "Your selected AI model cannot see images, so this message is sent as TEXT ONLY. "
            + "The attached picture is still used to make the image or video — the AI just cannot see it.";
    }
}

function renderAttachTray() {
    const tray = $("attach-tray");
    if (!tray) return;
    tray.innerHTML = "";
    tray.hidden = state.attachments.length === 0;
    const flat = flattenAttachments(state.attachments);
    for (const a of state.attachments) {
        const wrap = document.createElement("div");
        wrap.className = "attach-thumb";
        wrap.title = `${a.number}. ${a.label || a.filename}`;
        const count = (a.filenames || []).length;
        wrap.innerHTML = (a.kind === "video"
            ? `<video src="${attachSrc(a)}" muted></video>`
            : `<img src="${attachSrc(a)}" alt="" />`)
            + `<span class="attach-num">${a.number}</span>`
            + (count > 1 ? `<span class="attach-count">${count}</span>` : "")
            + `<button class="attach-x" title="Remove">✕</button>`;
        wrap.querySelector(".attach-x").addEventListener("click", (ev) => { ev.stopPropagation(); removeAttachment(a.number); });
        // CLICK TO VIEW (user report 2026-11-27): open the full viewer on THIS
        // attachment; paging walks every attached file in this message.
        const _media = wrap.querySelector("img, video");
        if (_media) _media.addEventListener("click", () => {
            const idx = flat.findIndex((it) => it.filename === a.filename && it.source === (a.source || "reference"));
            openAttachmentViewer(flat, idx < 0 ? 0 : idx);
        });
        tray.appendChild(wrap);
    }
    updateVisionBanner();
}

function syncReferenceFromAttachments() {
    const first = state.attachments.find((a) => a.kind !== "video");
    state.referenceImage = first ? first.filename : "";
}

function addAttachment(filenames, source, label, kind) {
    const names = (Array.isArray(filenames) ? filenames : [filenames]).filter(Boolean);
    if (!names.length) return;
    const key = names.join("|");
    if (state.attachments.some((a) => a.filenames.join("|") === key && a.source === (source || "reference"))) {
        toast("That reference is already attached to this message.", "error");
        return;
    }
    state.attachCounter += 1;
    state.attachments.push({
        number: state.attachCounter,
        filenames: names,
        filename: names[0],
        source: source || "reference",
        label: label || names[0],
        kind: kind || "image",
    });
    syncReferenceFromAttachments();
    renderAttachTray();
    log(`Attached reference ${state.attachCounter} (${label || names[0]}).`, "ok");
}

function removeAttachment(number) {
    state.attachments = state.attachments.filter((a) => a.number !== number);
    syncReferenceFromAttachments();
    renderAttachTray();
}

function clearAttachments() {
    state.attachments = [];
    syncReferenceFromAttachments();
    renderAttachTray();
}

function renderSentAttachments(userMsg, attachments) {
    if (!attachments || !attachments.length) return;
    const row = document.createElement("div");
    row.className = "attach-tray";
    const flat = flattenAttachments(attachments);
    for (const a of attachments) {
        const wrap = document.createElement("div");
        wrap.className = "attach-thumb";
        wrap.title = `${a.number}. ${a.label || a.filename}`;
        wrap.innerHTML = (a.kind === "video"
            ? `<video src="${attachSrc(a)}" muted></video>`
            : `<img src="${attachSrc(a)}" alt="" />`)
            + `<span class="attach-num">${a.number}</span>`;
        // CLICK TO VIEW (user report 2026-11-27): open the full viewer on THIS
        // attachment; paging walks every attached file in this message.
        const _media = wrap.querySelector("img, video");
        if (_media) _media.addEventListener("click", () => {
            const idx = flat.findIndex((it) => it.filename === a.filename && it.source === (a.source || "reference"));
            openAttachmentViewer(flat, idx < 0 ? 0 : idx);
        });
        row.appendChild(wrap);
    }
    userMsg.appendChild(row);
}

function openAttachMenu() {
    const m = $("attach-menu");
    if (m) m.hidden = false;
    buildSavedRefMenu();
}

function closeAttachMenu() {
    const m = $("attach-menu");
    if (m) m.hidden = true;
    const s = $("attach-saved-menu");
    if (s) s.hidden = true;
}

async function buildSavedRefMenu() {
    const menu = $("attach-saved-menu");
    if (!menu) return;
    menu.innerHTML = '<div class="attach-empty">Loading…</div>';
    let data = { references: [], used_categories: [] };
    try { data = await api("/api/saved-references"); } catch { /* keep empty */ }
    const refs = data.references || [];
    const used = data.used_categories || [];
    _savedRefCats = data.categories || [];
    menu.innerHTML = "";
    if (!refs.length) {
        menu.innerHTML = '<div class="attach-empty">No saved references yet. Use “Save an image as a reference”.</div>';
        return;
    }
    for (const cat of used) {
        const items = refs.filter((r) => r.category === cat);
        if (!items.length) continue;
        const row = document.createElement("div");
        row.className = "attach-hassub";
        const btn = document.createElement("button");
        btn.className = "attach-subitem attach-cat";
        btn.innerHTML = `${_attEsc(cat)} <span class="attach-arrow">›</span>`;
        const sub = document.createElement("div");
        sub.className = "attach-submenu";
        sub.hidden = true;
        for (const r of items) {
            const it = document.createElement("button");
            it.className = "attach-subitem";
            it.innerHTML = `<span class="attach-mini"><img src="/api/saved-references/${encodeURIComponent(r.filename)}" alt="" /><span>${_attEsc(r.title)}</span></span>`;
            it.title = r.description || r.title;
            it.addEventListener("click", () => {
                const names = (Array.isArray(r.filenames) && r.filenames.length) ? r.filenames : [r.filename];
                addAttachment(names, "saved", r.title, r.kind);
                closeAttachMenu();
            });
            sub.appendChild(it);
        }
        row.addEventListener("mouseenter", () => { sub.hidden = false; });
        row.addEventListener("mouseleave", () => { sub.hidden = true; });
        row.appendChild(btn);
        row.appendChild(sub);
        menu.appendChild(row);
    }
}

function initAttachMenu() {
    const btn = $("attach-btn");
    const wrap = $("attach-wrap");
    const menu = $("attach-menu");
    if (btn && menu) {
        // TOUCH (2026-12-18): a tap fires pointerdown, then an emulated mouseenter, then click. The hover
        // handler used to open the menu and the click then toggled it shut again, so "+" never opened by
        // tap. Remember the pointer type and let hover open the menu only for a real mouse.
        let lastPointerType = "mouse";
        (wrap || btn).addEventListener("pointerdown", (ev) => { lastPointerType = ev.pointerType || "mouse"; }, true);
        menu._lastPointerType = () => lastPointerType;
        btn.addEventListener("click", (ev) => {
            ev.stopPropagation();
            if (menu.hidden) openAttachMenu(); else closeAttachMenu();
        });
        btn.addEventListener("mouseenter", () => { if (lastPointerType === "mouse") openAttachMenu(); });
    }
    // Hover-out closes the menu only for a real mouse: after a finger lifts, the browser can report the
    // pointer "leaving", which shut the menu straight after a tap opened it (harness 2026-12-18).
    if (wrap) wrap.addEventListener("mouseleave", () => {
        if (menu && menu._lastPointerType && menu._lastPointerType() !== "mouse") return;
        closeAttachMenu();
    });
    document.addEventListener("click", (ev) => {
        if (menu && !menu.hidden && wrap && !wrap.contains(ev.target)) closeAttachMenu();
    });
    document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") closeAttachMenu(); });
    const add = $("attach-add-image");
    if (add) add.addEventListener("click", () => { closeAttachMenu(); openReferencePicker(); });
    const save = $("attach-save-ref");
    if (save) save.addEventListener("click", () => { closeAttachMenu(); openSavedRefModal(); });
    const edit = $("attach-edit-refs");
    if (edit) edit.addEventListener("click", () => { closeAttachMenu(); toast("Editing saved references is coming in a later step.", "ok"); });
    const toggle = $("attach-saved-toggle");
    const savedMenu = $("attach-saved-menu");
    if (toggle && savedMenu) {
        const row = toggle.closest(".attach-hassub");
        const openSub = () => { savedMenu.hidden = false; buildSavedRefMenu(); };
        toggle.addEventListener("mouseenter", openSub);
        toggle.addEventListener("click", (ev) => { ev.stopPropagation(); if (savedMenu.hidden) openSub(); else savedMenu.hidden = true; });
        if (row) row.addEventListener("mouseleave", () => { savedMenu.hidden = true; });
    }
    initSavedRefModal();
}

/* ---------- Save an image as a reference ---------- */

async function ensureSavedRefCategories() {
    const sel = $("savedref-category");
    if (!sel || sel.options.length) return;
    try {
        const data = await api("/api/saved-references");
        _savedRefCats = data.categories || _savedRefCats;
    } catch { /* keep any cached list */ }
    sel.innerHTML = "";
    for (const c of _savedRefCats) {
        const o = document.createElement("option");
        o.value = c;
        o.textContent = c;
        sel.appendChild(o);
    }
}

function closeSavedRefModal() {
    const ov = $("savedref-overlay");
    if (ov) ov.hidden = true;
    _savedRefSources = [];
    const src = $("savedref-source");
    if (src) src.innerHTML = "";
    renderSavedRefPreview();
    const st = $("savedref-status");
    if (st) st.textContent = "";
}

function addSavedRefSource(source, thumbHtml) {
    const same = (s) => s.kind === source.kind && s.filename === source.filename && s.name === source.name;
    if (source.kind !== "upload" && _savedRefSources.some(same)) {
        _savedRefSources = _savedRefSources.filter((s) => !same(s));
    } else {
        _savedRefSources.push({ ...source, thumbHtml: thumbHtml || "" });
    }
    renderSavedRefPreview();
}

function renderSavedRefPreview() {
    const prev = $("savedref-preview");
    if (!prev) return;
    if (!_savedRefSources.length) { prev.innerHTML = '<span class="muted">Choose one or more sources above.</span>'; return; }
    prev.innerHTML = `<span class="muted">${_savedRefSources.length} file(s): </span>`
        + _savedRefSources.map((s) => `<span class="savedref-mini">${s.thumbHtml || ""}</span>`).join("");
}

async function openSavedRefModal() {
    const ov = $("savedref-overlay");
    if (!ov) return;
    _savedRefSources = [];
    const t = $("savedref-title"); if (t) t.value = "";
    const d = $("savedref-desc"); if (d) d.value = "";
    await ensureSavedRefCategories();
    renderSavedRefPreview();
    const src = $("savedref-source"); if (src) src.innerHTML = "";
    ov.hidden = false;
}

async function openSavedRefModalWith(source) {
    await openSavedRefModal();
    if (source) addSavedRefSource(source, source.thumb ? `<img src="${source.thumb}" alt="" />` : "");
}

function viewerSaveReference() {
    const item = (typeof galleryItems !== "undefined" && galleryItems) ? galleryItems[viewerIndex] : null;
    if (!item) { toast("No image is open to save.", "error"); return; }
    const name = item.name || item.filename || "";
    if (!name) { toast("This item has no filename to save.", "error"); return; }
    const vimg = $("viewer-image");
    const thumb = (vimg && vimg.src) ? vimg.src : "";
    openSavedRefModalWith({ kind: "output", name, thumb });
}

async function savedRefShowGallery() {
    const src = $("savedref-source");
    if (!src) return;
    src.innerHTML = '<div class="attach-empty">Loading the gallery…</div>';
    let items = [];
    try { items = await fetchOutputsList(); } catch { /* keep empty */ }
    const imgs = (Array.isArray(items) ? items : []).filter((it) => /\.(png|jpe?g|webp)$/i.test(it.name || it.filename || ""));
    src.innerHTML = "";
    if (!imgs.length) { src.innerHTML = '<div class="attach-empty">No generated images yet.</div>'; return; }
    for (const it of imgs) {
        const name = it.name || it.filename;
        const url = `/api/outputs/thumb?date=${encodeURIComponent(it.date || "")}&name=${encodeURIComponent(name)}`;
        const img = document.createElement("img");
        img.src = url;
        img.title = name;
        img.addEventListener("click", () => {
            img.classList.toggle("selected");
            addSavedRefSource({ kind: "output", name }, `<img src="${url}" alt="" />`);
        });
        src.appendChild(img);
    }
}

function savedRefShowAttached() {
    const src = $("savedref-source");
    if (!src) return;
    src.innerHTML = "";
    if (!state.attachments.length) { src.innerHTML = '<div class="attach-empty">Nothing is attached to this message yet.</div>'; return; }
    for (const a of state.attachments) {
        const img = document.createElement("img");
        img.src = attachSrc(a);
        img.title = a.label;
        img.addEventListener("click", () => {
            img.classList.toggle("selected");
            addSavedRefSource({ kind: "reference", filename: a.filename }, `<img src="${img.src}" alt="" />`);
        });
        src.appendChild(img);
    }
}

async function saveSavedRef() {
    const title = ($("savedref-title") || {}).value || "";
    const description = ($("savedref-desc") || {}).value || "";
    const category = ($("savedref-category") || {}).value || "";
    if (!_savedRefSources.length) { toast("Choose at least one source for the reference.", "error"); return; }
    if (!category) { toast("Pick a category.", "error"); return; }
    const sources = _savedRefSources.map((s) => {
        if (s.kind === "upload") return { kind: "upload", filename: s.filename, data_base64: s.data_base64 };
        if (s.kind === "output") return { kind: "output", name: s.name };
        return { kind: "reference", filename: s.filename };
    });
    const body = { title: title.trim(), description: description.trim(), category, sources };
    const st = $("savedref-status");
    if (st) st.textContent = "Saving…";
    try {
        const res = await api("/api/saved-references", { method: "POST", body: JSON.stringify(body) });
        if (!res || !res.ok) throw new Error((res && res.error) || "save failed");
        toast(`Saved reference “${title.trim() || category}”.`, "success");
        closeSavedRefModal();
    } catch (err) {
        if (st) st.textContent = "";
        toast(`Could not save the reference: ${err?.message || err}`, "error");
    }
}

function initSavedRefModal() {
    const ov = $("savedref-overlay");
    if (!ov) return;
    const close = $("savedref-close");
    if (close) close.addEventListener("click", closeSavedRefModal);
    ov.addEventListener("click", (ev) => { if (ev.target === ov) closeSavedRefModal(); });
    const up = $("savedref-upload-btn");
    const file = $("savedref-file");
    if (up && file) up.addEventListener("click", () => file.click());
    if (file) file.addEventListener("change", async () => {
        const chosen = Array.from(file.files || []);
        file.value = "";
        for (const f of chosen) {
            const buf = await f.arrayBuffer();
            const bytes = new Uint8Array(buf);
            let bin = "";
            for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
            const isVid = /\.(mp4|webm|mov|mkv)$/i.test(f.name);
            const url = URL.createObjectURL(f);
            addSavedRefSource(
                { kind: "upload", data_base64: btoa(bin), filename: f.name },
                isVid ? `<video src="${url}" muted></video>` : `<img src="${url}" alt="" />`,
            );
        }
    });
    const gal = $("savedref-gallery-btn");
    if (gal) gal.addEventListener("click", savedRefShowGallery);
    const att = $("savedref-attached-btn");
    if (att) att.addEventListener("click", savedRefShowAttached);
    const save = $("savedref-save");
    if (save) save.addEventListener("click", saveSavedRef);
}

/* ===================== TRAIN A PERSON (Stage 3, 2026-10-02) =====================
   Train a LoRA of a person from their photos on a dedicated pod. USER-TRIGGERED
   ONLY — nothing starts until the user clicks Start training. The finished LoRA
   is saved into the model library automatically. */
let trainingSelected = new Set();
let trainingPollTimer = null;

function initTraining() {
    const open = $("btn-train-person");
    if (open) open.addEventListener("click", openTraining);
    const close = $("training-close");
    if (close) close.addEventListener("click", closeTraining);
    const ov = $("training-overlay");
    if (ov) ov.addEventListener("click", (ev) => { if (ev.target === ov) closeTraining(); });
    const up = $("training-upload-btn");
    const file = $("training-file");
    if (up && file) up.addEventListener("click", () => file.click());
    if (file) file.addEventListener("change", () => { uploadTrainingFiles(file.files); file.value = ""; });
    const start = $("training-start");
    if (start) start.addEventListener("click", startTraining);
    const cancel = $("training-cancel");
    if (cancel) cancel.addEventListener("click", cancelTraining);
    const steps = $("training-steps");
    if (steps) steps.addEventListener("input", updateTrainingEstimate);
    const name = $("training-name");
    if (name) name.addEventListener("input", () => {
        const trig = $("training-trigger");
        if (trig && !trig.dataset.touched) trig.value = name.value.trim().toLowerCase();
    });
    const trig = $("training-trigger");
    if (trig) trig.addEventListener("input", () => { trig.dataset.touched = "1"; });
    const browse = $("training-browse-gallery");
    if (browse) browse.addEventListener("click", browseGalleryForTraining);
    // TRAINING PODS panel (Characters page) controls.
    const pClear = $("training-pods-clear");
    if (pClear) pClear.addEventListener("click", async () => {
        try { await api("/api/training/forget-finished", { method: "POST", body: "{}" }); } catch (err) { /* ignore */ }
        _lastPodsJson = "";
        pollTrainingPods();
    });
    const pAll = $("training-pods-terminate-all");
    if (pAll) pAll.addEventListener("click", () => cancelTraining(""));
    // Show the Training pods panel if a training is already running (e.g. after
    // an app reload mid-training).
    pollTrainingPods();
}

function openTraining() {
    const ov = $("training-overlay");
    if (!ov) return;
    ov.hidden = false;
    loadReferenceImages().then(() => renderTrainingGrid());
    pollTrainingStatus();
}

function closeTraining() {
    const ov = $("training-overlay");
    if (ov) ov.hidden = true;
    if (trainingPollTimer) { clearTimeout(trainingPollTimer); trainingPollTimer = null; }
}

function renderTrainingGrid() {
    const grid = $("training-grid");
    if (!grid) return;
    grid.innerHTML = "";
    for (const item of referenceImagesCache) {
        const tile = document.createElement("div");
        tile.className = "reference-tile" + (trainingSelected.has(item.filename) ? " selected" : "");
        tile.title = item.filename;
        const img = document.createElement("img");
        img.src = `/api/reference-images/${encodeURIComponent(item.filename)}`;
        img.alt = item.filename;
        tile.appendChild(img);
        tile.addEventListener("click", () => {
            if (trainingSelected.has(item.filename)) trainingSelected.delete(item.filename);
            else trainingSelected.add(item.filename);
            renderTrainingGrid();
        });
        grid.appendChild(tile);
    }
    const count = $("training-photo-count");
    if (count) count.textContent = `${trainingSelected.size} selected`;
    updateTrainingEstimate();
}

async function uploadTrainingFiles(files) {
    if (!files || !files.length) return;
    for (const f of files) {
        try {
            const dataUrl = await new Promise((resolve, reject) => {
                const r = new FileReader();
                r.onload = () => resolve(String(r.result || ""));
                r.onerror = reject;
                r.readAsDataURL(f);
            });
            const b64 = dataUrl.includes(",") ? dataUrl.split(",", 2)[1] : dataUrl;
            const res = await api("/api/reference-images", { method: "POST", body: JSON.stringify({ filename: f.name, data_base64: b64 }) });
            if (res && res.ok && res.filename) trainingSelected.add(res.filename);
        } catch (err) {
            log(`Could not upload ${f.name}: ${err?.message || err}`, "warn");
        }
    }
    await loadReferenceImages();
    renderTrainingGrid();
}

function updateTrainingEstimate() {
    const el = $("training-estimate");
    if (!el) return;
    const steps = parseInt(($("training-steps") || {}).value || "2000", 10) || 2000;
    // ~4 s per step on a 24 GB card is a conservative estimate. The GPU is
    // auto-picked, so no dollar figure is shown here — the live cost appears in
    // the homepage Pod panel once the pod is running.
    const hours = (steps * 4) / 3600;
    el.textContent = `About ${hours.toFixed(1)} hour(s) of GPU time (a rough estimate — the pod stops the moment training finishes).`;
}

async function startTraining() {
    const name = (($("training-name") || {}).value || "").trim();
    const trigger = (($("training-trigger") || {}).value || "").trim();
    const caption = (($("training-caption") || {}).value || "").trim();
    const steps = parseInt(($("training-steps") || {}).value || "2000", 10) || 2000;
    if (!name) { toast("Give the person a name first.", "error"); return; }
    if (trainingSelected.size < 3) { toast("Pick at least 3 photos (5-15 is best).", "error"); return; }
    const body = {
        name,
        photo_filenames: Array.from(trainingSelected),
        trigger_word: trigger,
        caption,
        steps,
    };
    const res = await api("/api/training/start", { method: "POST", body: JSON.stringify(body) });
    if (!res || !res.ok) { toast(`Could not start training: ${(res && res.error) || "unknown error"}`, "error"); return; }
    toast("Training started — the GPU is auto-picked and the pod is launching. Track it on the Characters page.", "ok");
    log(`Training started for '${name}' (${trainingSelected.size} photos, ${steps} steps).`, "ok");
    // USER REQUEST 2026-11-26: the window CLOSES on Start and the progress lives
    // on the Characters page (the Training pods panel).
    closeTraining();
    switchView("characters");
    _lastPodsJson = "";
    pollTrainingPods();
}

async function cancelTraining(runId) {
    // Also used as a click handler (no run id) — treat a non-string as "all".
    const rid = (typeof runId === "string") ? runId : "";
    const url = rid ? `/api/training/cancel?run_id=${encodeURIComponent(rid)}` : "/api/training/cancel";
    const res = await api(url, { method: "POST", body: "{}" });
    if (res && res.ok) {
        toast(rid ? "Training cancelled — its pod is being terminated." : "All trainings cancelled — their pods are being terminated.", "ok");
    } else {
        toast(`Could not cancel: ${(res && res.error) || "unknown error"}`, "error");
    }
    pollTrainingStatus();
    _lastPodsJson = "";
    pollTrainingPods();
}

async function pollTrainingStatus() {
    if (trainingPollTimer) { clearTimeout(trainingPollTimer); trainingPollTimer = null; }
    const ov = $("training-overlay");
    if (!ov || ov.hidden) return;
    let st = null;
    try { st = await api("/api/training/status"); } catch (err) { st = null; }
    if (st) {
        const prog = $("training-progress");
        const line = $("training-status-line");
        const logEl = $("training-log");
        const cancel = $("training-cancel");
        const start = $("training-start");
        const active = ["launching", "uploading", "training", "downloading"].includes(st.status);
        if (prog) prog.hidden = st.status === "idle";
        if (line) {
            const map = {
                launching: "Launching the training pod…",
                uploading: "Uploading the photos…",
                training: "Training the LoRA…",
                downloading: "Downloading + saving the finished LoRA…",
                done: `Done — '${st.lora_filename || st.name}' is in your model library.`,
                failed: `Failed: ${st.error || "unknown error"}`,
                cancelled: "Cancelled.",
                idle: "",
            };
            line.textContent = map[st.status] || st.status;
        }
        if (logEl) logEl.textContent = st.log_tail || st.last_progress_line || "";
        if (cancel) cancel.hidden = !active;
        if (start) start.disabled = active;
        if (st.status === "done") { toast(`Training finished — '${st.lora_filename}' was added to your library.`, "ok"); }
        if (st.status === "failed") { toast(`Training failed: ${st.error || "unknown error"}`, "error"); }
        if (active) trainingPollTimer = setTimeout(pollTrainingStatus, 5000);
    } else {
        trainingPollTimer = setTimeout(pollTrainingStatus, 8000);
    }
}

/* ============ TRAINING PODS PANEL (Characters page, user request 2026-11-26) ============
   EVERY running (and recently finished) LoRA training pod, each with its OWN
   indicators — kept SEPARATE from the top-bar boot lights. Any number of
   training pods can run alongside the single generation pod. */
let trainingPodsTimer = null;
let _lastPodsJson = "";
const _trainingNotified = new Set();
const _TRAIN_PHASES = [
    ["launching", "Launching"],
    ["uploading", "Uploading photos"],
    ["training", "Training"],
    ["downloading", "Saving LoRA"],
];
const _TRAIN_ACTIVE = ["launching", "uploading", "training", "downloading"];

function _trainingPodRow(r) {
    const row = document.createElement("div");
    row.className = "training-pod-row";
    const active = _TRAIN_ACTIVE.includes(r.status);

    const head = document.createElement("div");
    head.className = "training-pod-head";
    const title = document.createElement("span");
    title.className = "training-pod-name";
    title.textContent = r.name || r.run_id || "training";
    const state = document.createElement("span");
    state.className = "training-pod-state " + (active ? "active" : (r.status === "failed" ? "failed" : "done"));
    state.textContent = r.status || "";
    head.appendChild(title);
    head.appendChild(state);
    if (active) {
        const cancel = document.createElement("button");
        cancel.className = "btn btn-ghost btn-small";
        cancel.textContent = "Cancel";
        cancel.addEventListener("click", () => cancelTraining(r.run_id));
        head.appendChild(cancel);
    }
    row.appendChild(head);

    // The run's OWN phase indicators (never the top-bar boot lights).
    const lights = document.createElement("div");
    lights.className = "training-pod-lights";
    const order = { launching: 0, uploading: 1, training: 2, downloading: 3 };
    const cur = order[r.status];
    for (const [key, label] of _TRAIN_PHASES) {
        const l = document.createElement("span");
        l.className = "training-pod-light";
        l.title = label;
        if (cur === undefined) {
            if (r.status === "done") l.classList.add("done");
            else if (r.status === "failed") l.classList.add("failed");
        } else if (order[key] < cur) l.classList.add("done");
        else if (order[key] === cur) l.classList.add("active");
        lights.appendChild(l);
    }
    row.appendChild(lights);

    const meta = document.createElement("div");
    meta.className = "training-pod-meta";
    const bits = [];
    if (r.gpu_label) bits.push(r.gpu_label);
    const price = Number(r.cost_per_hr || 0);
    if (price > 0) bits.push(`$${price.toFixed(2)}/hr`);
    if (r.started_ts) {
        const end = r.finished_ts || (Date.now() / 1000);
        const mins = Math.max(0, Math.floor((end - r.started_ts) / 60));
        bits.push(`running ${mins >= 60 ? `${Math.floor(mins / 60)}h ${mins % 60}m` : `${mins}m`}`);
        if (price > 0) bits.push(`≈ $${((mins / 60) * price).toFixed(2)}`);
    }
    if (r.progress) bits.push(r.progress);
    if (r.steps) bits.push(`${r.steps} steps`);
    meta.textContent = bits.join(" · ");
    row.appendChild(meta);

    const stage = document.createElement("p");
    stage.className = "hint training-pod-stage";
    stage.textContent = r.boot_stage || "";
    row.appendChild(stage);

    if (r.status === "failed" && r.error) {
        const err = document.createElement("p");
        err.className = "hint training-pod-error";
        err.textContent = `Failed: ${r.error}`;
        row.appendChild(err);
    }
    if (r.status === "done" && r.lora_filename) {
        const ok = document.createElement("p");
        ok.className = "hint training-pod-done";
        ok.textContent = `✓ ${r.lora_filename} is in your model library.`;
        row.appendChild(ok);
    }

    const logWrap = document.createElement("div");
    logWrap.className = "training-pod-log-wrap";
    const pre = document.createElement("pre");
    pre.className = "training-log";
    pre.textContent = r.log_tail || r.last_progress_line || "";
    logWrap.appendChild(pre);
    row.appendChild(logWrap);
    return row;
}

function renderTrainingPods(runs) {
    const card = $("training-pods-card");
    const list = $("training-pods-list");
    const total = $("training-pods-total");
    if (!card || !list) return;
    if (!runs.length) { card.hidden = true; list.innerHTML = ""; return; }
    card.hidden = false;
    let totalCost = 0;
    for (const r of runs) {
        if (!r.started_ts) continue;
        const end = r.finished_ts || (Date.now() / 1000);
        totalCost += Math.max(0, (end - r.started_ts) / 3600) * Number(r.cost_per_hr || 0);
    }
    if (total) total.textContent = `Total spent so far ≈ $${totalCost.toFixed(2)}`;
    list.innerHTML = "";
    for (const r of runs) list.appendChild(_trainingPodRow(r));
    _renderChatTrainingCard(runs);
}

/* IN-CHAT TRAINING PROGRESS CARD (user request 2026-11-27): a LoRA training runs on
   its OWN pod, so its progress lived ONLY on the Characters page. The user wants the
   SAME progress shown in the current conversation, next to the plan that started it.
   This reuses the character-page row renderer (_trainingPodRow) so both show identical
   state/GPU/cost/progress/log, and updates in place every poll (no flicker). */
function _renderChatTrainingCard(runs) {
    const active = runs.filter((r) => _TRAIN_ACTIVE.includes(r.status));
    const show = active.length ? active : runs.slice(0, 2);
    // the card stays in the chat of the session the training was started from
    if (show.length && !window.__trainSid) window.__trainSid = show[0].session_id || currentChatSessionId();
    const box = (chatContexts.get(window.__trainSid) || firstChat()).box;
    if (!box) return;
    let card = box.querySelector("#chat-training-card");
    if (!show.length) { if (card) card.hidden = true; return; }
    if (!card) {
        card = document.createElement("div");
        card.id = "chat-training-card";
        card.className = "glass card chat-training-card";
        const h = document.createElement("div");
        h.className = "chat-training-head";
        h.textContent = "LoRA training";
        card.appendChild(h);
        const list = document.createElement("div");
        list.id = "chat-training-list";
        card.appendChild(list);
        box.appendChild(card);
    }
    card.hidden = false;
    const list = card.querySelector("#chat-training-list");
    const json = JSON.stringify(show);
    if (list.dataset.json === json) return;
    list.dataset.json = json;
    list.innerHTML = "";
    for (const r of show) list.appendChild(_trainingPodRow(r));
    box.scrollTop = box.scrollHeight;
}

async function pollTrainingPods() {
    if (trainingPodsTimer) { clearTimeout(trainingPodsTimer); trainingPodsTimer = null; }
    let data = null;
    try { data = await api("/api/training/runs"); } catch (err) { data = null; }
    const runs = (data && Array.isArray(data.runs)) ? data.runs : [];
    // Re-render only when something changed (avoids flicker + log scroll jumps).
    const json = JSON.stringify(runs);
    if (json !== _lastPodsJson) { _lastPodsJson = json; renderTrainingPods(runs); }
    // Finish notifications — once per run, wherever the user is.
    for (const r of runs) {
        const rid = r.run_id;
        if (!rid || _trainingNotified.has(rid)) continue;
        if (r.status === "done") {
            _trainingNotified.add(rid);
            toast(`Training '${r.name}' finished — '${r.lora_filename || r.name}' was added to your library.`, "ok");
        } else if (r.status === "failed") {
            _trainingNotified.add(rid);
            toast(`Training '${r.name}' failed: ${r.error || "unknown error"}`, "error");
        }
    }
    const active = runs.some((r) => _TRAIN_ACTIVE.includes(r.status));
    trainingPodsTimer = setTimeout(pollTrainingPods, active ? 5000 : 15000);
}

/* Browse gallery: pick generated images and copy them into the training photos. */
async function browseGalleryForTraining() {
    let items = [];
    try { items = await fetchOutputsList(); } catch (err) { items = []; }
    if (!Array.isArray(items) || !items.length) { toast("Your gallery is empty — generate some images first.", "warn"); return; }
    const picked = new Set();
    const ov = document.createElement("div");
    ov.className = "feedback-overlay";
    const closePicker = () => {
        if (window.AHMotion) window.AHMotion.closeWithMotion(ov, () => ov.remove(), "ah-fade-out");
        else ov.remove();
    };
    const modal = document.createElement("div");
    modal.className = "feedback-modal glass training-modal";
    const head = document.createElement("div");
    head.className = "feedback-header";
    const h = document.createElement("h2");
    h.className = "card-title";
    h.style.margin = "0";
    h.innerHTML = '<span class="title-accent"></span>Browse gallery';
    const closeBtn = document.createElement("button");
    closeBtn.className = "btn btn-ghost btn-small";
    closeBtn.textContent = "✕";
    head.appendChild(h);
    head.appendChild(closeBtn);
    modal.appendChild(head);
    const main = document.createElement("div");
    main.className = "feedback-main training-main";
    const hint = document.createElement("p");
    hint.className = "hint";
    hint.textContent = "Pick images to copy into this training's photos. They are copied into your reference pictures.";
    main.appendChild(hint);
    const grid = document.createElement("div");
    grid.className = "reference-grid";
    for (const it of items) {
        const tile = document.createElement("div");
        tile.className = "reference-tile";
        tile.title = it.name || "";
        const img = document.createElement("img");
        img.loading = "lazy";
        img.src = it.thumb || it.url;
        img.alt = it.name || "";
        tile.appendChild(img);
        tile.addEventListener("click", () => {
            if (picked.has(it.name)) { picked.delete(it.name); tile.classList.remove("selected"); }
            else { picked.add(it.name); tile.classList.add("selected"); }
        });
        grid.appendChild(tile);
    }
    main.appendChild(grid);
    const actions = document.createElement("div");
    actions.className = "training-actions";
    const addBtn = document.createElement("button");
    addBtn.className = "btn btn-primary";
    addBtn.textContent = "Add selected";
    addBtn.addEventListener("click", async () => {
        if (!picked.size) { toast("Pick at least one image.", "warn"); return; }
        addBtn.disabled = true;
        let added = 0;
        for (const nm of picked) {
            try {
                const res = await api("/api/training/gallery-photo", { method: "POST", body: JSON.stringify({ name: nm }) });
                if (res && res.ok && res.filename) { trainingSelected.add(res.filename); added += 1; }
            } catch (err) {
                log(`Could not add gallery image ${nm}: ${err?.message || err}`, "warn");
            }
        }
        await loadReferenceImages();
        renderTrainingGrid();
        toast(`Added ${added} gallery image(s) to the training photos.`, "ok");
        closePicker();
    });
    const cancelBtn = document.createElement("button");
    cancelBtn.className = "btn btn-ghost";
    cancelBtn.textContent = "Close";
    cancelBtn.addEventListener("click", () => closePicker());
    actions.appendChild(addBtn);
    actions.appendChild(cancelBtn);
    main.appendChild(actions);
    modal.appendChild(main);
    ov.appendChild(modal);
    closeBtn.addEventListener("click", () => closePicker());
    ov.addEventListener("click", (ev) => { if (ev.target === ov) closePicker(); });
    document.body.appendChild(ov);
}

/* ===================== PERSON BUILDER (Stage 5, 2026-10-02) =====================
   One simple screen: create a whole person from a photo, a description, or both.
   Saves a Character (the existing locked-person record) so it is reusable. */
let personSelected = new Set();

function initPersonBuilder() {
    const open = $("btn-person-builder");
    if (open) open.addEventListener("click", openPersonBuilder);
    const close = $("person-close");
    if (close) close.addEventListener("click", closePersonBuilder);
    const ov = $("person-overlay");
    if (ov) ov.addEventListener("click", (ev) => { if (ev.target === ov) closePersonBuilder(); });
    const up = $("person-upload-btn");
    const file = $("person-file");
    if (up && file) up.addEventListener("click", () => file.click());
    if (file) file.addEventListener("change", () => { uploadPersonFiles(file.files); file.value = ""; });
    const create = $("person-create");
    if (create) create.addEventListener("click", createPerson);
}

function openPersonBuilder() {
    const ov = $("person-overlay");
    if (!ov) return;
    ov.hidden = false;
    loadReferenceImages().then(() => renderPersonGrid());
}

function closePersonBuilder() {
    const ov = $("person-overlay");
    if (ov) ov.hidden = true;
}

function renderPersonGrid() {
    const grid = $("person-grid");
    if (!grid) return;
    grid.innerHTML = "";
    for (const item of referenceImagesCache) {
        const tile = document.createElement("div");
        tile.className = "reference-tile" + (personSelected.has(item.filename) ? " selected" : "");
        tile.title = item.filename;
        const img = document.createElement("img");
        img.src = `/api/reference-images/${encodeURIComponent(item.filename)}`;
        img.alt = item.filename;
        tile.appendChild(img);
        tile.addEventListener("click", () => {
            if (personSelected.has(item.filename)) personSelected.delete(item.filename);
            else personSelected.add(item.filename);
            renderPersonGrid();
        });
        grid.appendChild(tile);
    }
    const count = $("person-photo-count");
    if (count) count.textContent = `${personSelected.size} selected`;
}

async function uploadPersonFiles(files) {
    if (!files || !files.length) return;
    for (const f of files) {
        try {
            const dataUrl = await new Promise((resolve, reject) => {
                const r = new FileReader();
                r.onload = () => resolve(String(r.result || ""));
                r.onerror = reject;
                r.readAsDataURL(f);
            });
            const b64 = dataUrl.includes(",") ? dataUrl.split(",", 2)[1] : dataUrl;
            const res = await api("/api/reference-images", { method: "POST", body: JSON.stringify({ filename: f.name, data_base64: b64 }) });
            if (res && res.ok && res.filename) personSelected.add(res.filename);
        } catch (err) {
            log(`Could not upload ${f.name}: ${err?.message || err}`, "warn");
        }
    }
    await loadReferenceImages();
    renderPersonGrid();
}

async function createPerson() {
    const name = (($("person-name") || {}).value || "").trim();
    const desc = (($("person-desc") || {}).value || "").trim();
    if (!name) { toast("Give the person a name first.", "error"); return; }
    const refs = Array.from(personSelected);
    if (!refs.length && !desc) { toast("Add a photo or a description (or both).", "error"); return; }
    const body = {
        name,
        appearance: desc,
        reference_images: refs,
        // The first photo becomes the face reference (ReActor face swap).
        face_reference: refs.length ? refs[0] : "",
    };
    const res = await api("/api/characters", { method: "POST", body: JSON.stringify(body) });
    if (!res || !res.id) { toast(`Could not create the person: ${(res && res.error) || "unknown error"}`, "error"); return; }
    toast(`Person '${name}' created — use "Generate with this character" on its card.`, "ok");
    log(`Person Builder created character '${name}' (id=${res.id}, ${refs.length} photo(s)).`, "ok");
    closePersonBuilder();
    if (typeof refreshCharacters === "function") refreshCharacters();
}

// BRIDGES to init()-scoped functions (fix 2026-09-22, seen live): submitFeedback
// lives at the TOP level but sendAssistantMessage / setPanelOpen are nested
// inside init(), so a direct call threw "sendAssistantMessage is not defined"
// and the feedback episode was never handed to the AI. init() registers the
// real functions here; top-level code calls through the bridges.
let assistantPanelBridge = null;        // () => setPanelOpen(true)
let sendAssistantMessageBridge = null;  // () => sendAssistantMessage()
// ASK-AI IMAGE ATTACHMENT (user mandate 2026-09-23): a one-shot data-URL the
// viewer's ask-AI pane sets right before calling the send bridge; the sender
// merges it into the chat request body and clears it.
let pendingAssistantImageData = null;
// INCLUDE IMAGES IN MESSAGES (user request 2026-09-27): when ON, every message
// attaches the inline images generated in THIS conversation (so the user can
// continue into experiment analysis / AI Vision just by typing). Only allowed
// with a vision-capable model — the menu option is greyed out otherwise.
let includeImagesInMessages = false;
let assistantModelVision = true;   // assume vision until the model list loads
// The filenames of images generated in THIS conversation (inline cards), in
// order. Cleared on Clear chat. Used by the include-images feature.
let conversationInlineImages = [];
// Clear and Stop end the in-flight AI connection of their own session only.
// Each context counts its own Clears (gen); a reply only stops for a Clear of its own session.
const activeChatRuns = new Map(); // sessionId -> AbortController

/* PARALLEL SESSIONS: every chat session has its own context and its own message box. Only the
   visible box is in the page and carries id="assistant-messages"; hidden ones are kept detached,
   so their replies, cards and timers go on. */
const chatContexts = new Map();  // sessionId -> context
const runChats = new Map();      // agent run id -> sessionId
const chatBoxHooks = [];         // run once for every message box, present and future
let visibleChat = null;

function makeChatContext(sid, box) {
    box.classList.add("chat-box");
    return {
        sid, box, assistantHistory: [], transcriptLines: [], inlineImages: [], pendingCards: new Set(),
        parked: document.createElement("div"),   // this session's generation-panel cards while it is hidden
        genBlock: null, actionsBody: null,        // its current plan block while it is hidden
        pendingFeedback: null,                    // a rating form asked for while it was hidden
        saved: null,      // this session's chat fields of `state` while it is hidden
        gen: 0, loaded: false, unsaved: false, lastShown: Date.now(), scrollTop: 0, atBottom: true, aiConfigId: "",
    };
}
function firstChat() {
    if (!visibleChat) {
        visibleChat = makeChatContext("default", $("assistant-messages"));
        visibleChat.inlineImages = conversationInlineImages;
        chatContexts.set("default", visibleChat);
    }
    return visibleChat;
}
function newChatContext(sid) {
    const box = firstChat().box.cloneNode(false);
    box.removeAttribute("id");
    box.className = "assistant-messages";
    box.appendChild(chatEmptyEl());
    const cc = makeChatContext(sid, box);
    chatContexts.set(sid, cc);
    for (const fn of chatBoxHooks) {
        try { fn(box); } catch (e) { console.warn("[Chat] A message box hook failed:", e); }
    }
    return cc;
}
window.__onChatBox = (fn) => {
    firstChat();
    chatBoxHooks.push(fn);
    for (const cc of chatContexts.values()) fn(cc.box);
};
/* The chat an agent event belongs to: its session_id, else the run id this page started. */
function chatForEvent(data, what) {
    const sid = (data && data.session_id) || (data && data.run_id && runChats.get(data.run_id)) || "";
    const cur = firstChat();
    if (!sid) {
        console.warn(`[Sessions] Agent event "${what}" carries no session_id and no known run id - using the chat on screen.`);
        return cur;
    }
    if (cur.sid === sid) return cur;
    return chatContexts.get(sid) || newChatContext(sid);
}

/* The container generation-panel cards of one session go into: the panel for the session on screen,
   its parked holder for a hidden one; the chat itself in a narrow window. */
function genHome(cc) {
    if (!genPanelActive()) return cc.box;
    return cc === visibleChat ? $("chat-gen-list") : cc.parked;
}
/* Which session's chat or panel holds this element (null when it was removed). */
function chatOfElement(el) {
    if (!el) return null;
    for (const cc of chatContexts.values()) {
        const panel = cc === visibleChat ? $("chat-gen-list") : cc.parked;
        if (cc.box.contains(el) || (panel && panel.contains(el))) return cc;
    }
    return null;
}
/* The chat a pod / queue event belongs to: its session_id, else its queue job's, else the generation card's. */
function chatForJob(data) {
    let sid = (data && data.session_id) || "";
    if (!sid && data) {
        const file = String(data.file || "").replace(/\\/g, "/").split("/").pop();
        const job = (window.crdAllJobs || []).find((j) =>
            (data.prompt_id && j.prompt_id === data.prompt_id) || (data.job_id && j.job_id === data.job_id)
            || (file && (j.output_files || []).some((f) => String(f).replace(/\\/g, "/").split("/").pop() === file)));
        sid = (job && job.session_id) || "";
    }
    if (sid) return chatForEvent({ session_id: sid }, "result");
    return chatOfElement(activeProgressCard && activeProgressCard.root) || firstChat();
}
/* Where a finished result of one session goes: its current plan block, else its container. */
function genBoxOf(cc) {
    const block = cc === visibleChat ? activeGenBlock : cc.genBlock;
    return block && chatOfElement(block) === cc ? block : genHome(cc);
}
/* A hidden session's chat or cards changed: have it saved. */
function noteHiddenChange(cc) {
    if (cc === visibleChat) return;
    cc.unsaved = true;
    tellSessionTag("ah-chat-turn", { sid: cc.sid });
}
window.__chatBoxFor = (sid) => (sid ? chatForEvent({ session_id: sid }, "card").box : firstChat().box);

/* RUN SETTINGS PER SESSION. The visible session's form is the page itself; hidden sessions keep
   theirs as plain data here (a key that is missing was never set). */
const sessionForms = new Map();  // sessionId -> form data
const FORM_INPUTS = {
    prompt: "prompt-input", negative: "negative-input", seed: "seed-input", steps: "steps-input",
    cfg: "cfg-input", trigger: "trigger-input", loraStrength: "lora-strength-input", nodes: "nodes-input", workflow: "workflow-select",
};
const FORM_NUMBERS = ["seed", "steps", "cfg", "loraStrength"];
const FORM_STATE_KEYS = ["sampler", "scheduler", "resolution"];
function sessionForm(sid) {
    if (!sessionForms.has(sid)) sessionForms.set(sid, {});
    return sessionForms.get(sid);
}
function readVisibleForm() {
    const f = { selectedRecipe: state.selectedRecipe || null };
    for (const [key, id] of Object.entries(FORM_INPUTS)) f[key] = $(id) ? $(id).value : "";
    for (const key of FORM_STATE_KEYS) f[key] = state[key] || "";
    const rows = $("model-rows");
    f.models = rows ? Array.from(rows.children).map((r) => ({ type: r.children[0].value, url: r.children[1].value, filename: r.dataset.filename || "", sizeMb: parseFloat(r.dataset.sizeMb) || 0 })) : [];
    const hint = $("recipe-source-hint");
    if (hint) { f.hint = hint.textContent; f.hintHidden = hint.hidden; }
    if (window.__ahControls && window.__ahControls.get) f.controls = window.__ahControls.get();
    return f;
}
function writeModelRows(models) {
    const rows = $("model-rows");
    if (!rows) return;
    rows.innerHTML = "";
    for (const m of models) addModelRow(m.type, m.url, m.filename, m.sizeMb);
}
function writeVisibleField(key, value) {
    if (FORM_INPUTS[key]) $(FORM_INPUTS[key]).value = value;
    else state[key] = value;
}
function writeVisibleForm(f) {
    for (const key of Object.keys(FORM_INPUTS)) if (f[key] !== undefined && $(FORM_INPUTS[key])) $(FORM_INPUTS[key]).value = f[key];
    for (const key of [...FORM_STATE_KEYS, "selectedRecipe"]) if (f[key] !== undefined) state[key] = f[key];
    if (f.models !== undefined) writeModelRows(f.models);
    const hint = $("recipe-source-hint");
    if (hint && f.hint !== undefined) { hint.textContent = f.hint; hint.hidden = f.hintHidden; }
}
/* Store a value the way the matching form field would hold it. */
function writeStoredField(form, key, value) {
    let v = value === null ? "" : String(value);
    if (FORM_NUMBERS.includes(key)) v = /^-?(\d+|\d*\.\d+)([eE][-+]?\d+)?$/.test(v) ? v : "";
    else if (key === "trigger") v = v.replace(/[\r\n]/g, "");
    else if (FORM_INPUTS[key]) v = v.replace(/\r\n?/g, "\n");
    form[key] = v;
}
/* The plain form-fill actions, for either form (put writes one field). null = not one of them. */
function applyFormAction(action, put) {
    switch (action.type) {
        // UNDEFINED GUARD (fix 2026-09-22, seen live 16:16 run): a plan step
        // with a missing value used to set the prompt box to the literal
        // string "undefined". Never write undefined/null into a form field.
        case "set_prompt":
            put("prompt", String(action.value ?? ""));
            return action.value ? "Prompt updated." : "Prompt cleared (the step carried NO text — the AI must resend the prompt).";
        case "set_negative_prompt":
            put("negative", String(action.value ?? ""));
            return "Negative prompt updated.";
        case "set_seed": put("seed", action.value); return "Seed updated.";
        case "set_steps": put("steps", action.value); return "Steps updated.";
        case "set_cfg": put("cfg", action.value); return "CFG updated.";
        case "set_lora_trigger": put("trigger", String(action.value ?? "")); return "LoRA trigger updated.";
        case "set_lora_strength": put("loraStrength", action.value); return "LoRA strength updated.";
        case "set_sampler": put("sampler", String(action.value || "")); return "Sampler set (used when building a fresh workflow).";
        case "set_scheduler": put("scheduler", String(action.value || "")); return "Scheduler set (used when building a fresh workflow).";
        case "set_resolution": put("resolution", String(action.value || "")); return "Resolution set (used when building a fresh workflow).";
        case "set_workflow": {
            const opt = [...$("workflow-select").options].find((o) => o.value === action.value);
            if (!opt) throw new Error(`Workflow '${action.value}' not found`);
            put("workflow", action.value);
            return "Workflow switched.";
        }
        default: return null;
    }
}
/* The values sent back with a form-fill ack. Numbers go as numbers; unset ones are left out. */
function formStateOf(sid) {
    const f = sid === firstChat().sid ? readVisibleForm() : sessionForm(sid);
    const num = (v) => { const n = parseFloat(v); return Number.isNaN(n) ? undefined : n; };
    const int = (v) => { const n = parseInt(v, 10); return Number.isNaN(n) ? undefined : n; };
    return {
        prompt: f.prompt || "", negative_prompt: f.negative || "", steps: int(f.steps), cfg: num(f.cfg),
        seed: int(f.seed), lora_strength: num(f.loraStrength),
        sampler: f.sampler || "", scheduler: f.scheduler || "", resolution: f.resolution || "",
    };
}

function currentChatSessionId() {
    try {
        return (window.__ahGetActiveSessionId ? window.__ahGetActiveSessionId() : "") || "default";
    } catch (e) {
        return "default";
    }
}

/* Shared names for parallel sessions (each session has its own pod and queue). */
window.crdPodBySession = {};   // { sid: latest pod status of that session }
window.crdAllJobs = [];        // every session's jobs
window.crdSessionId = () => { const s = currentChatSessionId(); return s === "default" ? "" : s; };
window.crdJobSession = (id) => {
    if (!id) return "";
    const job = (window.crdAllJobs || []).find((j) => j && (j.job_id === id || j.prompt_id === id));
    return (job && job.session_id) || "";
};
window.crdEventSession = (event) => {
    const d = (event && event.data) || {};
    return d.session_id || window.crdJobSession(d.job_id) || window.crdJobSession(d.prompt_id) || "";
};
window.crdIsForeign = (event) => { const s = window.crdEventSession(event); return !!s && s !== window.crdSessionId(); };

/* The url with ?session_id= added (left alone when no session exists yet). */
function withSid(url, sid) {
    if (!sid || sid === "default") return url;
    return url + (url.includes("?") ? "&" : "?") + "session_id=" + encodeURIComponent(sid);
}

/* Tell the sessions list what happened in one session's chat or agent run (its status tag). */
function tellSessionTag(name, detail) {
    try { window.dispatchEvent(new CustomEvent(name, { detail })); } catch (e) { /* ignore */ }
}

function syncAssistantSendButton() {
    syncUserMessageTools();
    const btn = $("assistant-send");
    if (btn) {
        if (btn.dataset.origHtml === undefined) {
            btn.dataset.origHtml = btn.innerHTML;
            btn.dataset.origTitle = btn.title || "";
        }
        const busy = activeChatRuns.has(currentChatSessionId());
        btn.classList.toggle("is-stop", busy);
        if (busy) {
            btn.title = "Stop agent";
            btn.innerHTML = `<svg width="14" height="14" viewBox="0 0 14 14" fill="currentColor" aria-hidden="true"><rect x="2" y="2" width="10" height="10" rx="2"/></svg>`;
        } else {
            btn.title = btn.dataset.origTitle;
            btn.innerHTML = btn.dataset.origHtml;
        }
    }
    try { window.dispatchEvent(new CustomEvent("ah-agent-busy-changed")); } catch (e) { /* ignore */ }
}
// Max images attached per message (matches the Experiment Viewer's cap) so a
// long conversation never sends an unaffordable payload.
const INCLUDE_IMAGES_MAX = 8;

let _logScroll = 0;
function log(message, level = "info") {
    // TIMEZONE-EXPLICIT TIMESTAMP (user mandate 2026-08-31): the in-app log
    // box now shows the fixed zone label "CST" (Central Standard Time) so it
    // matches the backend dashboard.log format and a pasted log is
    // self-describing. The label is hardcoded to CST per user mandate — never
    // CDT, even during daylight-saving months.
    const now = new Date();
    const ts = now.toLocaleTimeString() + " CST";
    console.log(`[Dashboard ${ts}] ${message}`);
    const box = $("log");
    const line = document.createElement("div");
    line.className = `log-${level}`;
    line.textContent = `[${ts}] ${message}`;
    box.appendChild(line);
    // one scroll per frame: measuring on every line made the whole page lay itself out again and again
    if (!_logScroll) _logScroll = requestAnimationFrame(() => { _logScroll = 0; box.scrollTop = box.scrollHeight; });
    // Keep the log from growing without bound.
    while (box.children.length > 300) box.removeChild(box.firstChild);
    // FRONTEND→BACKEND LOG BRIDGE (user mandate 2026-08-31): every in-app log
    // line is POSTed to the backend so user interactions (button clicks) and
    // frontend errors land in the SAME dashboard.log as everything else. Fire
    // and forget — a failed bridge must never break the UI.
    try {
        fetch("/api/log/frontend", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ message: String(message).slice(0, 2000), level }),
        }).catch(() => {});
    } catch { /* never break the UI on a logging failure */ }
}

function _logFlashDiag(event, detail) {
    try {
        const msg = `[FlashDiag] ${event} (t=${performance.now().toFixed(1)}ms)${detail ? " " + detail : ""}`;
        fetch("/api/log/frontend", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ message: msg.slice(0, 2000), level: "info" }),
        }).catch(() => {});
    } catch { /* never break the UI */ }
}

if (!window.__flashDiagListenersAttached) {
    window.__flashDiagListenersAttached = true;
    window.addEventListener("focus", () => _logFlashDiag("window.focus", ""));
    window.addEventListener("blur", () => _logFlashDiag("window.blur", ""));
    window.addEventListener("resize", () => _logFlashDiag("window.resize", `${window.innerWidth}x${window.innerHeight}`));
    document.addEventListener("visibilitychange", () => _logFlashDiag("document.visibilitychange", document.visibilityState));
}

/* Render a compact table INSIDE the in-app log box (report "GPU Race Logging",
   2026-11-27). Used for the launch race's requested pods so GPU / VRAM / cloud /
   price are readable at a glance. Styles are inline so no CSS file is touched. */
function logRaceTable(rows) {
    const box = $("log");
    if (!box || !Array.isArray(rows) || !rows.length) return;
    const wrap = document.createElement("div");
    wrap.className = "log-ok";
    const title = document.createElement("div");
    title.textContent = `GPU race — requested ${rows.length} pod(s):`;
    wrap.appendChild(title);
    const table = document.createElement("table");
    table.style.cssText = "border-collapse:collapse;margin:2px 0 6px 0;font-size:11px;";
    const head = document.createElement("tr");
    for (const h of ["GPU", "VRAM", "Cloud", "$/hr"]) {
        const th = document.createElement("th");
        th.textContent = h;
        th.style.cssText = "text-align:left;padding:1px 12px 2px 0;border-bottom:1px solid currentColor;opacity:0.75;font-weight:600;";
        head.appendChild(th);
    }
    table.appendChild(head);
    for (const r of rows) {
        const tr = document.createElement("tr");
        const cells = [
            r.name || "—",
            r.vram_gb ? `${r.vram_gb} GB` : "—",
            r.cloud || "—",
            `$${Number(r.price || 0).toFixed(2)}`,
        ];
        for (const v of cells) {
            const td = document.createElement("td");
            td.textContent = v;
            td.style.cssText = "padding:1px 12px 1px 0;vertical-align:top;";
            tr.appendChild(td);
        }
        table.appendChild(tr);
    }
    wrap.appendChild(table);
    box.appendChild(wrap);
    box.scrollTop = box.scrollHeight;
    while (box.children.length > 300) box.removeChild(box.firstChild);
}

/* GPU RACE RESULTS (user report 2026-11-27, "GPU race table"): after the race
   finishes, show WHICH pod won and WHY each loser lost (rejected by RunPod, or
   accepted but not the cheapest). Same inline-table style as logRaceTable. */
function logRaceResultsTable(rows) {
    const box = $("log");
    if (!box || !Array.isArray(rows) || !rows.length) return;
    const wrap = document.createElement("div");
    wrap.className = "log-ok";
    const title = document.createElement("div");
    title.textContent = "GPU race — result:";
    wrap.appendChild(title);
    const table = document.createElement("table");
    table.style.cssText = "border-collapse:collapse;margin:2px 0 6px 0;font-size:11px;";
    const head = document.createElement("tr");
    for (const h of ["GPU", "VRAM", "Cloud", "$/hr", "Corrected", "Outcome"]) {
        const th = document.createElement("th");
        th.textContent = h;
        th.style.cssText = "text-align:left;padding:1px 12px 2px 0;border-bottom:1px solid currentColor;opacity:0.75;font-weight:600;";
        head.appendChild(th);
    }
    table.appendChild(head);
    for (const r of rows) {
        const tr = document.createElement("tr");
        const cells = [
            r.name || "—",
            r.vram_gb ? `${r.vram_gb} GB` : "—",
            r.cloud || "—",
            `$${Number(r.price || 0).toFixed(2)}`,
            r.corrected != null ? Number(r.corrected).toFixed(3) : "—",
            r.outcome || "—",
        ];
        for (const v of cells) {
            const td = document.createElement("td");
            td.textContent = v;
            td.style.cssText = "padding:1px 12px 1px 0;vertical-align:top;";
            tr.appendChild(td);
        }
        table.appendChild(tr);
    }
    wrap.appendChild(table);
    box.appendChild(wrap);
    box.scrollTop = box.scrollHeight;
    while (box.children.length > 300) box.removeChild(box.firstChild);
}

function toast(message, kind = "", opts) {
    // AFTER HOURS look: stacked glass notifications under the search pill (ah_shell.js).
    // The old single #toast measured the hidden old top bar (a 0-size box at the left
    // edge), which is why toasts appeared cut off at the left in the new look.
    try {
        if (window.AH && AH.isOn && AH.isOn() && typeof AH.pushToast === "function") {
            AH.pushToast(message, kind, opts);
            try { recordNotification(message, kind); } catch (e) { /* never break a toast */ }
            return;
        }
    } catch (e) { /* fall back to the classic toast */ }
    const t = $("toast");
    // ALIGN WITH THE TOP BAR (user report 2026-12-01): the topbar is a
    // centered fit-content pill, so a viewport-centered toast (left:50%) sat
    // off-center from it. Anchor the toast to the bar's ACTUAL center, just
    // below its bottom, on every show; fall back to the CSS values when the
    // bar is hidden.
    const bar = document.getElementById("topbar");
    if (bar) {
        const r = bar.getBoundingClientRect();
        t.style.left = (r.left + r.width / 2) + "px";
        t.style.top = (r.bottom + 10) + "px";
    } else {
        t.style.left = "";
        t.style.top = "";
    }
    t.textContent = message;
    t.className = `toast show ${kind}`;
    setTimeout(() => { t.className = "toast"; }, 4000);
    // NOTIFICATION CENTER (UI overhaul 2026-09-26): every toast is also kept
    // in the bell's list so nothing important scrolls away. Never let a
    // notification failure break a toast.
    try { recordNotification(message, kind); } catch (e) { /* never break a toast */ }
}

/* Minimal markdown renderer for assistant replies (headers, bold, italics,
   inline code, bullet/numbered lists). Input is HTML-escaped first, so the
   output is safe to insert. */
function escapeHtml(s) {
    return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

function renderMarkdown(text) {
    const lines = escapeHtml(text).split("\n");
    const out = [];
    let list = null;   // "ul" | "ol" | null
    let tableRows = null;  // collects rows while inside a markdown table
    const closeList = () => { if (list) { out.push(`</${list}>`); list = null; } };
    const flushTable = () => {
        if (!tableRows) return;
        if (tableRows.length >= 2) {
            const cells = (row) => row.split("|").slice(1, -1).map((c) => c.trim());
            out.push("<table><thead><tr>");
            for (const c of cells(tableRows[0])) out.push(`<th>${inline(c)}</th>`);
            out.push("</tr></thead><tbody>");
            for (const row of tableRows.slice(1)) {
                if (row.split("|").slice(1, -1).every((c) => /^:?-+:?$/.test(c.trim()))) continue;  // separator row
                out.push("<tr>");
                for (const c of cells(row)) out.push(`<td>${inline(c)}</td>`);
                out.push("</tr>");
            }
            out.push("</tbody></table>");
        } else {
            for (const row of tableRows) out.push(`<p>${inline(row)}</p>`);
        }
        tableRows = null;
    };
    const inline = (s) => s
        .replace(/`([^`]+)`/g, "<code>$1</code>")
        .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
        .replace(/\*([^*]+)\*/g, "<em>$1</em>");
    for (const raw of lines) {
        const line = raw.trimEnd();
        if (/^\s*\|.*\|\s*$/.test(line)) {
            closeList();
            if (!tableRows) tableRows = [];
            tableRows.push(line.trim());
            continue;
        }
        flushTable();
        if (/^(-{3,}|\*{3,})$/.test(line.trim())) { closeList(); out.push("<hr>"); }
        else if (/^###\s+/.test(line)) { closeList(); out.push(`<h4>${inline(line.replace(/^###\s+/, ""))}</h4>`); }
        else if (/^##\s+/.test(line)) { closeList(); out.push(`<h3>${inline(line.replace(/^##\s+/, ""))}</h3>`); }
        else if (/^#\s+/.test(line)) { closeList(); out.push(`<h3>${inline(line.replace(/^#\s+/, ""))}</h3>`); }
        else if (/^[-*]\s+/.test(line)) {
            if (list !== "ul") { closeList(); out.push("<ul>"); list = "ul"; }
            out.push(`<li>${inline(line.replace(/^[-*]\s+/, ""))}</li>`);
        } else if (/^\d+\.\s+/.test(line)) {
            if (list !== "ol") { closeList(); out.push("<ol>"); list = "ol"; }
            out.push(`<li>${inline(line.replace(/^\d+\.\s+/, ""))}</li>`);
        } else if (line.trim() === "") {
            closeList();
        } else {
            closeList();
            out.push(`<p>${inline(line)}</p>`);
        }
    }
    flushTable();
    closeList();
    return out.join("");
}

/* ==========================================================================
   FENCE-AWARE STREAM RENDERING + ROO-STYLE AGENT ACTIVITY (user request
   2026-09-28): the model streams its raw reply — including ```context-fetch /
   ```app-plan / ```app-actions / ```web-tool fenced blocks — character by
   character. That raw JSON must NEVER be shown. splitByFences() breaks the raw
   text into ordered segments (prose runs + fenced blocks); the stream renderer
   turns prose into message bubbles and fenced blocks into clean, collapsible
   "agent activity" cards (Roo-Code style). The plan / action cards still render
   from the parsed `done` event exactly as before.
   ========================================================================== */
const _FENCE_OPEN_RE = /```(context-fetch|app-plan|app-actions|web-tool|concepts|design|card|plan-notes|handoff-plan-writer|handoff-nano-banana)\b/g;

/* Split raw streamed text into ordered segments. A segment is either
   {type:"prose", text} or {type:"fence", fenceType, content, closed}. An
   unterminated trailing fence (mid-stream) is returned with closed:false so the
   renderer can show a live "working…" card. */
function splitByFences(text) {
    const segs = [];
    let last = 0;
    let m;
    _FENCE_OPEN_RE.lastIndex = 0;
    while ((m = _FENCE_OPEN_RE.exec(text)) !== null) {
        if (m.index > last) {
            const p = text.slice(last, m.index);
            if (p.trim()) segs.push({ type: "prose", text: p });
        }
        const fenceType = m[1];
        const contentStart = m.index + m[0].length;
        const closeIdx = text.indexOf("```", contentStart);
        if (closeIdx === -1) {
            segs.push({ type: "fence", fenceType, content: text.slice(contentStart), closed: false });
            last = text.length;
            break;
        }
        segs.push({ type: "fence", fenceType, content: text.slice(contentStart, closeIdx), closed: true });
        last = closeIdx + 3;
        _FENCE_OPEN_RE.lastIndex = last;
    }
    if (last < text.length) {
        const p = text.slice(last);
        if (p.trim()) segs.push({ type: "prose", text: p });
    }
    return segs;
}

/* Strip every fenced block (and an unterminated trailing one) from text — used
   by the Vision / Experiment panes which render a single reply bubble. A finished
   ```card block holds reply content, so it stays as plain text. */
function stripFencedBlocks(text) {
    return splitByFences(text)
        .map((s) => s.type === "prose" ? s.text
            : s.fenceType === "card" && s.closed ? `\n\n${window.cardToText(s.content)}\n\n` : "")
        .join("")
        .replace(/\n{3,}/g, "\n\n")
        .trim();
}

/* Extract the 'Selected concept: "<name>"' name(s) from the AI's reply, in the
   order they appear (user request 2026-09-28). The AI prints this block in the
   reply BEFORE the model search; the plan card titles each image's dropdown
   with the matching concept name. The name is only READ here — it is never
   stripped from the visible reply, so the user still sees it. */
function extractConceptNames(text) {
    const names = [];
    if (!text) return names;
    // Accept the shapes the AI actually writes: "Selected concept:" OR
    // "Selected concepts", with a colon OR an em/en dash OR a hyphen, any case,
    // optionally bold. Take the quoted or bold NAME when present, else the words
    // before the first dash/period/comma — a short name, never a whole sentence.
    const re = /selected concepts?\s*(?::|—|–|-)\s*([^\n]+)/gi;
    let m;
    while ((m = re.exec(text)) !== null) {
        let raw = (m[1] || "").replace(/^[*\-•\s]+/, "").replace(/\*+$/, "").trim();
        let nm = "";
        const q = raw.match(/["\u201C]([^"\u201D]+)["\u201D]/);
        if (q) nm = q[1].trim();
        if (!nm) {
            const b = raw.match(/^\*\*([^*]+)\*\*/);
            if (b) nm = b[1].trim();
        }
        if (!nm) nm = raw.split(/\s*[—–:.,]\s+/)[0].trim();
        nm = nm.replace(/^["\u201C'']+|["\u201D'']+$/g, "").replace(/[\s.,;:]+$/, "").trim();
        if (nm) names.push(nm.slice(0, 60));
    }
    // DESIGN-CARD NAMES (user decision 2026-11-29): the concept name now lives in
    // each ```design block's "selected" field, so plan-card titles keep the names
    // even when the old prose "Selected concept:" line is gone.
    try {
        for (const seg of splitByFences(text)) {
            if (seg.type !== "fence" || seg.fenceType !== "design") continue;
            const obj = JSON.parse(seg.content);
            const imgs = obj && Array.isArray(obj.images) ? obj.images : [];
            for (const im of imgs) {
                if (im && typeof im.selected === "string" && im.selected.trim()) {
                    names.push(im.selected.slice(0, 60));
                }
            }
        }
    } catch { /* malformed design block — names come from prose only */ }
    return names;
}

/* Minimal, modern stroke icons (match the app's accent palette). */
const AGENT_ICON_SEARCH = '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="7"></circle><line x1="21" y1="21" x2="16.65" y2="16.65"></line></svg>';
const AGENT_ICON_PLAN = '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 6h11M9 12h11M9 18h11"></path><circle cx="4.5" cy="6" r="1.2"></circle><circle cx="4.5" cy="12" r="1.2"></circle><circle cx="4.5" cy="18" r="1.2"></circle></svg>';
const AGENT_ICON_EDIT = '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 20h9"></path><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"></path></svg>';
const AGENT_ICON_WEB = '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"></circle><path d="M3 12h18M12 3a15 15 0 0 1 0 18M12 3a15 15 0 0 0 0 18"></path></svg>';
const AGENT_ICON_CARDS = '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3" width="7" height="9" rx="1"></rect><rect x="14" y="3" width="7" height="5" rx="1"></rect><rect x="14" y="12" width="7" height="9" rx="1"></rect><rect x="3" y="16" width="7" height="5" rx="1"></rect></svg>';

/* Minimal, modern brain icon (replaces the 🧠 emoji) for the Thinking toggle. */
const BRAIN_ICON_SVG = '<svg class="thinking-icon" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 5a3 3 0 1 0-5.997.125 4 4 0 0 0-2.526 5.77 4 4 0 0 0 .556 6.588A4 4 0 1 0 12 18Z"></path><path d="M12 5a3 3 0 1 1 5.997.125 4 4 0 0 1 2.526 5.77 4 4 0 0 1-.556 6.588A4 4 0 1 1 12 18Z"></path><path d="M15 13a4.5 4.5 0 0 1-3-4 4.5 4.5 0 0 1-3 4"></path></svg>';

/* A persistent, collapsible "Fetched app data" card (Roo-Code style). Created
   the moment a ```context-fetch fence opens (shows a live spinner), then
   populated with the fetcher list + result counts when the fetch event lands. */
function createFetchActivityCard() {
    const details = document.createElement("details");
    details.className = "agent-activity agent-activity-fetch streaming";
    // COLLAPSED ON APPEARANCE (user request 2026-09-28): the card used to be
    // created OPEN and then collapsed by the app when the fetch finished, which
    // flashed a stray empty-body line. It now starts collapsed and stays so.
    details.open = false;
    const summary = document.createElement("summary");
    summary.innerHTML = `<span class="agent-activity-icon">${AGENT_ICON_SEARCH}</span>`
        + `<span class="agent-activity-label">Fetching app data…</span>`
        + `<span class="agent-activity-spinner"></span>`;
    details.appendChild(summary);
    const body = document.createElement("div");
    body.className = "agent-activity-body";
    details.appendChild(body);
    details._body = body;
    details._summary = summary;
    return details;
}

/* Populate a fetch card with the receipts from a `fetch` event. */
function populateFetchCard(card, receipts) {
    if (!card || !card._body) return;
    const list = Array.isArray(receipts) ? receipts : [];
    card._body.innerHTML = "";
    for (const r of list) {
        const row = document.createElement("div");
        row.className = "agent-activity-item";
        const name = document.createElement("span");
        name.className = "agent-activity-fetcher";
        name.textContent = (r && r.fetcher) || "fetch";
        row.appendChild(name);
        if (r && r.query) {
            const q = document.createElement("span");
            q.className = "agent-activity-query";
            q.textContent = `"${r.query}"`;
            row.appendChild(q);
        }
        const c = document.createElement("span");
        c.className = "agent-activity-count";
        c.textContent = String((r && r.count) != null ? r.count : 0);
        row.appendChild(c);
        card._body.appendChild(row);
    }
    const n = list.length;
    card._summary.innerHTML = `<span class="agent-activity-icon">${AGENT_ICON_SEARCH}</span>`
        + `<span class="agent-activity-label">Fetched app data</span>`
        + `<span class="agent-activity-count">${n} fetch${n === 1 ? "" : "es"}</span>`;
    card.classList.remove("streaming");
    card.open = false;  // collapse once complete (Roo-Code style)
}

/* A transient "working…" line for plan / edit / web-tool fences. It is removed
   when the turn finishes (the real plan / action cards render from `done`). */
function createTransientActivity(fenceType) {
    const el = document.createElement("div");
    el.className = "agent-activity agent-activity-transient streaming";
    const icon = fenceType === "app-plan" ? AGENT_ICON_PLAN
        : fenceType === "app-actions" ? AGENT_ICON_EDIT
        : fenceType === "concepts" || fenceType === "design" || fenceType === "card" ? AGENT_ICON_CARDS
        : AGENT_ICON_WEB;
    const label = fenceType === "app-plan" ? "Preparing a plan…"
        : fenceType === "app-actions" ? "Preparing edits…"
        : fenceType === "concepts" ? "Writing the concept pass…"
        : fenceType === "design" ? "Finalizing the image designs…"
        : fenceType === "card" ? "Writing the reply…"
        : "Looking something up…";
    el.innerHTML = `<span class="agent-activity-icon">${icon}</span>`
        + `<span class="agent-activity-label">${label}</span>`
        + `<span class="agent-activity-spinner"></span>`;
    return el;
}

/* PERSISTENCE RULE (user decision 2026-11-29): nothing that ever renders in the
   chat box is removed. A stray working-card (plan / actions / re-read) becomes a
   static, non-spinning note instead of being deleted — the real card renders
   alongside it. */
function finalizeTransientNote(el) {
    if (!el || el._finalized) return;
    el._finalized = true;
    el.classList.remove("streaming");
    el.classList.add("agent-activity-transient-done");
    const sp = el.querySelector(".agent-activity-spinner");
    if (sp) sp.remove();
    const lb = el.querySelector(".agent-activity-label");
    if (lb) lb.textContent = (lb.textContent || "").replace(/…$/, "");
}

/* ===== DESIGN OUTPUT BLOCKS (user decision 2026-11-29) =====
   Two render-only fenced blocks:
   - ```concepts — the six-per-image concept pass plus the winner's ONE 'why'
     line, emitted right after the creative-input round (before the taste). It
     renders as a COLLAPSED design-process accordion; five or fewer concepts for
     an image draws an app warning (a sixth or more is fine).
   - ```design — the finalized per-image cards (number, subjects, selected,
     seasonings, description), emitted after the image is fully finalized.
   Both are view-only: the ```app-plan block remains the machine-authoritative
   artifact. A malformed block degrades to a raw-text details card — never a
   hidden block. */
function _designJson(content) {
    try { return JSON.parse(content); } catch { return null; }
}

function renderConceptsBlock(content) {
    const details = document.createElement("details");
    details.className = "agent-activity agent-activity-concepts";
    details.open = false;  // COLLAPSED on appearance — process detail, opened on request
    const obj = _designJson(content);
    const imgs = obj && Array.isArray(obj.images) ? obj.images : null;
    const summary = document.createElement("summary");
    if (!imgs) {
        summary.innerHTML = `<span class="agent-activity-icon">${AGENT_ICON_CARDS}</span>`
            + `<span class="agent-activity-label">Concept pass (unreadable — raw below)</span>`;
        details.appendChild(summary);
        const raw = document.createElement("pre");
        raw.className = "agent-activity-raw";
        raw.textContent = content;
        details.appendChild(raw);
        return details;
    }
    const total = imgs.length;
    const short = imgs.filter((im) => {
        let c = im.concepts;
        if (typeof c === "string") c = c.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
        return Array.isArray(c) && c.length > 0 && c.length <= 5;
    }).length;
    summary.innerHTML = `<span class="agent-activity-icon">${AGENT_ICON_CARDS}</span>`
        + `<span class="agent-activity-label">Concept pass · ${total} image${total === 1 ? "" : "s"}</span>`
        + (short ? `<span class="agent-activity-warn">${short} ${short === 1 ? "image has" : "images have"} ≤5 concepts</span>` : "");
    details.appendChild(summary);
    const body = document.createElement("div");
    body.className = "agent-activity-body";
    for (const im of imgs) {
        const entry = document.createElement("div");
        entry.className = "concept-entry";
        const head = document.createElement("div");
        head.className = "concept-entry-head";
        head.textContent = `Image ${im.number != null ? im.number : "?"}`;
        entry.appendChild(head);
        // ACCEPT BOTH SHAPES (seen live 2026-11-29): the model may send the six
        // concepts as a LIST of strings OR as ONE newline-joined string. Either
        // way, normalize to a list of lines.
        let concepts = im.concepts;
        if (typeof concepts === "string") {
            concepts = concepts.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
        }
        if (!Array.isArray(concepts)) concepts = [];
        if (concepts.length === 0) {
            const li = document.createElement("div");
            li.className = "concept-entry-missing";
            li.textContent = "(no concepts recorded)";
            entry.appendChild(li);
        } else {
            const list = document.createElement("ol");
            list.className = "concept-entry-list";
            for (const c of concepts) {
                const li = document.createElement("li");
                li.textContent = String(c);
                list.appendChild(li);
            }
            entry.appendChild(list);
        }
        if (concepts.length > 0 && concepts.length <= 5) {
            const w = document.createElement("div");
            w.className = "agent-activity-warn";
            w.textContent = `6 concepts required — found ${concepts.length}`;
            entry.appendChild(w);
        }
        if (im.why && String(im.why).trim()) {
            const why = document.createElement("div");
            why.className = "concept-entry-why";
            why.textContent = `Why: ${im.why}`;
            entry.appendChild(why);
        }
        body.appendChild(entry);
    }
    details.appendChild(body);
    return details;
}

/* The one renderer for the finished blocks that are part of a reply (main reply and plan writer). */
function buildReplyFence(fenceType, content) {
    if (fenceType === "concepts") return renderConceptsBlock(content || "");
    if (fenceType === "design") return renderDesignCards(content || "");
    if (fenceType === "card") return window.buildAgentCardEl(content || "");
    return null;
}

/* A whole, already finished reply as chat elements: prose, cards and designs. Machine blocks are left out. */
function appendFinishedReply(host, text) {
    for (const seg of splitByFences(text || "")) {
        if (seg.type === "prose") {
            const el = document.createElement("div");
            el.className = "msg msg-ai";
            el.innerHTML = renderMarkdown(seg.text);
            host.appendChild(el);
            continue;
        }
        if (!seg.closed) continue;
        const el = buildReplyFence(seg.fenceType, seg.content);
        if (!el) continue;
        host.appendChild(el);
        if (seg.fenceType === "card") window.agentCardEnter(el);
    }
}

function renderDesignCards(content) {
    const outer = document.createElement("div");
    outer.className = "design-cards";
    const obj = _designJson(content);
    const imgs = obj && Array.isArray(obj.images) ? obj.images : null;
    if (!imgs) {
        const details = document.createElement("details");
        details.className = "agent-activity agent-activity-design";
        const summary = document.createElement("summary");
        summary.innerHTML = `<span class="agent-activity-icon">${AGENT_ICON_CARDS}</span>`
            + `<span class="agent-activity-label">Image designs (unreadable — raw below)</span>`;
        details.appendChild(summary);
        const raw = document.createElement("pre");
        raw.className = "agent-activity-raw";
        raw.textContent = content;
        details.appendChild(raw);
        outer.appendChild(details);
        return outer;
    }
    for (const im of imgs) {
        const card = document.createElement("div");
        card.className = "design-card";
        const title = document.createElement("div");
        title.className = "design-card-title";
        title.textContent = `Image ${im.number != null ? im.number : "?"}`;
        if (im.selected && String(im.selected).trim()) {
            const nm = document.createElement("span");
            nm.className = "design-card-name";
            nm.textContent = im.selected;
            title.appendChild(nm);
        }
        card.appendChild(title);
        const grid = document.createElement("div");
        grid.className = "design-card-grid";
        const field = (label, value) => {
            if (value == null || String(value).trim() === "") return;
            const row = document.createElement("div");
            row.className = "design-card-row";
            const lab = document.createElement("span");
            lab.className = "design-card-label";
            lab.textContent = label;
            row.appendChild(lab);
            const val = document.createElement("span");
            val.className = "design-card-value";
            val.textContent = String(value);
            row.appendChild(val);
            grid.appendChild(row);
        };
        field("Subjects", im.subjects);
        field("Role", im.role);
        field("Variable", im.variable);
        field("Seasonings", im.seasonings);
        field("Description", im.description);
        card.appendChild(grid);
        outer.appendChild(card);
    }
    return outer;
}

async function api(path, options = {}) {
    const resp = await fetch(path, {
        headers: { "Content-Type": "application/json" },
        ...options,
    });
    if (!resp.ok) {
        let detail = `HTTP ${resp.status}`;
        let parsed = null;
        try {
            parsed = await resp.json();
            const raw = parsed.detail ?? parsed;
            detail = typeof raw === "string" ? raw : JSON.stringify(raw);
        } catch { /* keep status */ }
        // TIME-LOCK (Mods_to_make.md line 9, 2026-10-02): the backend refuses
        // API calls with HTTP 423 while locked — show the overlay.
        if (resp.status === 423 && parsed && parsed.locked) {
            showTimeLock(parsed.time_lock || {});
        }
        const error = new Error(detail);
        error.status = resp.status;
        throw error;
    }
    return resp.json();
}

/* ---------------- Time-lock overlay (Mods_to_make.md line 9, 2026-10-02) ----------------
   The app is usable only inside its daily America/Chicago window. The backend
   refuses API calls (HTTP 423) while locked; this overlay covers the whole
   window and shows the current time + source + the real window hours (the
   window can be 24 hours, so the hours are NEVER hardcoded here). */
function showTimeLock(st) {
    const ov = $("time-lock-overlay");
    if (!ov) return;
    const nowEl = $("time-lock-now");
    if (nowEl) {
        const now = (st && st.now) ? st.now : "unknown";
        const src = (st && st.source) ? st.source : "unknown";
        nowEl.textContent = `Current time: ${now}  ·  time source: ${src}`;
    }
    const winEl = $("time-lock-window");
    if (winEl) {
        const w = (st && st.window) ? String(st.window) : "";
        // The server sends e.g. "00:00-24:00 America/Chicago"; show only the hours.
        const hours = w.split(" ")[0];
        winEl.textContent = hours || "the daily window";
    }
    ov.hidden = false;
    ov.style.display = "flex";
}

function hideTimeLock() {
    const ov = $("time-lock-overlay");
    if (ov) { ov.hidden = true; ov.style.display = "none"; }
}

async function checkTimeLock() {
    try {
        const st = await api("/api/time-lock/status");
        if (st && st.locked) showTimeLock(st);
        else hideTimeLock();
    } catch (err) {
        // Never let a status check break the app; leave the overlay as-is.
    }
}

/* ---------------- Clipboard & keyboard shortcuts ----------------
   WebView2 blocks navigator.clipboard for embedded pages, so copy/paste
   silently fails. We route through the pywebview bridge (window.pywebview.api)
   when available, and fall back to the legacy execCommand method otherwise. */

function hasClipboardBridge() {
    return !!(window.pywebview && window.pywebview.api && window.pywebview.api.clipboard);
}

async function copyToClipboard(text) {
    // 1) pywebview native bridge (most reliable in the desktop app).
    if (hasClipboardBridge()) {
        try {
            const ok = await window.pywebview.api.clipboard.copy(text);
            if (ok) return true;
            log("[Dashboard] Native clipboard copy returned false — trying fallback.", "warn");
        } catch (err) {
            log(`[Dashboard] Native clipboard copy threw: ${err?.message || err} — trying fallback.`, "warn");
        }
    }
    // 2) navigator.clipboard (works in a normal browser / dev).
    try {
        await navigator.clipboard.writeText(text);
        return true;
    } catch (err) {
        log(`[Dashboard] navigator.clipboard failed: ${err?.message || err} — trying execCommand.`, "warn");
    }
    // 3) Legacy execCommand fallback (last resort).
    try {
        const ta = document.createElement("textarea");
        ta.value = text;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.focus();
        ta.select();
        const ok = document.execCommand("copy");
        document.body.removeChild(ta);
        if (ok) return true;
        log("[Dashboard] execCommand copy returned false.", "warn");
    } catch (err) {
        log(`[Dashboard] execCommand copy threw: ${err?.message || err}`, "warn");
    }
    return false;
}

async function pasteFromClipboard() {
    // 1) pywebview native bridge.
    if (hasClipboardBridge()) {
        try {
            const text = await window.pywebview.api.clipboard.paste();
            if (typeof text === "string" && text.length > 0) return text;
        } catch (err) {
            log(`[Dashboard] Native clipboard paste threw: ${err?.message || err}`, "warn");
        }
    }
    // 2) navigator.clipboard.
    try {
        return await navigator.clipboard.readText();
    } catch (err) {
        log(`[Dashboard] navigator.clipboard read failed: ${err?.message || err}`, "warn");
    }
    return "";
}

/* Global keyboard handler: route Ctrl+C/V/X/A/Z/Y through the clipboard
   bridge so copy/paste/cut/undo/redo/select-all work in the desktop app.
   We only intercept when the focus is on an editable field or the body, and
   we let the browser handle it first when possible. */
function installKeyboardShortcuts() {
    document.addEventListener("keydown", (e) => {
        const mod = e.ctrlKey || e.metaKey;
        if (!mod) return;
        const key = e.key.toLowerCase();
        const target = e.target;
        const isEditable = target &&
            (target.tagName === "TEXTAREA" || target.tagName === "INPUT" ||
             target.isContentEditable);

        // Copy / cut / paste / select-all / undo / redo.
        if (key === "c" || key === "x" || key === "v" || key === "a" ||
            key === "z" || key === "y") {
            // If we have no native bridge, let the browser do its normal thing.
            if (!hasClipboardBridge()) return;

            if (key === "c" || key === "x") {
                // Copy/cut the current selection. If nothing is selected in an
                // editable field, fall back to the browser default.
                const sel = window.getSelection();
                const text = sel ? sel.toString() : "";
                if (text) {
                    e.preventDefault();
                    copyToClipboard(text);
                    if (key === "x" && isEditable) {
                        // Cut: remove the selected text from the field.
                        document.execCommand("cut");
                    }
                }
                // No selection -> let the browser handle it (it may copy the
                // focused control's value).
            } else if (key === "v") {
                // Paste into the focused editable field.
                if (isEditable) {
                    e.preventDefault();
                    pasteFromClipboard().then((text) => {
                        if (!text) return;
                        const start = target.selectionStart;
                        const end = target.selectionEnd;
                        const val = target.value;
                        target.value = val.slice(0, start) + text + val.slice(end);
                        target.selectionStart = target.selectionEnd = start + text.length;
                        target.dispatchEvent(new Event("input", { bubbles: true }));
                    });
                }
            } else if (key === "a") {
                // Select all — let the browser do it natively (works fine).
                return;
            } else if (key === "z" || key === "y") {
                // Undo/redo — let the browser do it natively.
                return;
            }
        }
    });
}

/* ---------------- Pod status polling ---------------- */

const STATUS_LABELS = {
    offline: "OFFLINE", idle: "OFFLINE", creating: "CREATING", starting: "STARTING",
    running: "RUNNING", terminating: "TERMINATING", error: "ERROR",
};

/* The open session's status: draw it, then note whether its pod ended. */
function updatePodUi(status) {
    syncOpenSession();
    renderPodUi(status, true);
    notePodStatus(window.crdSessionId(), status);
}

/* Draw the open session's pod status. known=false: nothing heard for this session yet. */
function renderPodUi(status, known) {
    state.podStatus = status;
    const pill = $("status-pill");
    const dot = $("status-dot");
    const text = $("status-text");

    text.textContent = STATUS_LABELS[status.status] || status.status.toUpperCase();
    pill.className = "status-pill";
    if (status.status === "running") pill.classList.add("running");
    else if (["creating", "starting", "terminating"].includes(status.status)) pill.classList.add("busy");
    else if (status.status === "error") pill.classList.add("error");

    const active = ["creating", "starting", "running"].includes(status.status);
    $("btn-terminate").disabled = !active;
    $("btn-start").disabled = active;
    $("btn-generate").disabled = status.status !== "running" || state.generating;
    updatePodLogVisibility(status.status);

    // UI refinement (2026-09-26): FREEZE the active generation card in place as
    // a record when the pod stops (the two-column tracker keeps its final state).
    // "idle" = the pod is parked (stopped, no active pod) — same as offline here.
    const noActivePod = (status.status === "offline" || status.status === "idle");
    if (noActivePod && known) {
        if (activeProgressCard) freezeProgressCard("ended");
    }

    // GPU DROPDOWN — NEVER AUTO-WRITE (user mandate 2026-09-28): the app must
    // NOT write an auto-selected (or merely RUNNING) GPU into the dropdown.
    // Writing it made the NEXT run read it back as a MANUAL pick and force that
    // GPU to the front of the ladder — so once an expensive GPU landed there
    // (e.g. because the cheap ones were sold out), every later run reused it
    // ("it keeps selecting super expensive GPUs"). The dropdown now holds ONLY
    // a GPU the user picked by hand; the RUNNING GPU is shown on the generation
    // card's GPU line and in the launch-order window instead. The dropdown is
    // still locked while a pod is active so a hand-pick cannot drift.
    if (["running", "creating", "starting"].includes(status.status)) {
        $("gpu-select").disabled = true;
    } else {
        $("gpu-select").disabled = false;
    }

    // Mods_to_make.md line 13 (2026-09-27): the four top-bar metrics were
    // REMOVED, so these elements no longer exist — guard every write.
    const rateEl = $("cost-rate");
    if (rateEl) rateEl.textContent = `$${(status.cost_per_hr || 0).toFixed(2)}/hr`;
    const session = $("cost-session");
    if (session) {
        session.textContent = `$${(status.estimated_cost || 0).toFixed(4)}`;
        session.classList.toggle("billing", status.status === "running");
    }
    // ACTIVE TIME (user request 2026-09-20): show how long the pod has been
    // ACTIVE TIME in mm:ss (Mods_to_make.md "Now", 2026-09-23): the backend now
    // sends second-precision runtime_seconds; fall back to whole minutes when
    // an older backend does not. Minutes run past 59 for long sessions (e.g.
    // 75:05) — mm:ss literally, as requested.
    const rtSec = Number(status.runtime_seconds);
    const idleEl = $("cost-idle");
    if (idleEl) idleEl.textContent = (Number.isFinite(rtSec) && rtSec > 0)
        ? `${String(Math.floor(rtSec / 60)).padStart(2, "0")}:${String(Math.floor(rtSec) % 60).padStart(2, "0")}`
        : `${String(status.runtime_minutes || 0).padStart(2, "0")}:00`;
    // Mods_to_make.md line 15 (2026-09-27): keep the active generation card's
    // GPU line in sync with the pod status.
    window.__lastPodStatus = known ? status : null;
    _updateProgressGpuLine(status);

    // log a pod error ONCE per distinct message — this runs on every 5 s status poll (seen 2026-12-19: the same
    // "sold out" line repeated every 5 s for minutes)
    if (status.error && status.error !== window.__lastPodErrLogged) log(`Pod error: ${status.error}`, "err");
    window.__lastPodErrLogged = status.error || "";

}

/* ---------------- Per-session pod state ---------------- */

let _bagSid = "";        // the session the live card / flags below belong to
const _bags = {};        // what the other sessions left behind
const _podNotedAt = {};  // order of status notes, so an older live list cannot end a newer pod
let _podSeq = 0;
const _noPod = (st) => !st || !st.status || st.status === "offline" || st.status === "idle";
const _SID_FLAGS = ["__earlyPodActive", "__podLaunchSid", "__lastPlanCard", "__manualPodStopAt", "__slowBootCounted", "__lastPodErrLogged"];

/* The ONLY place a pod counts as ended: its own session's status went from a pod to none. */
function notePodStatus(sid, status) {
    if (!status) return;
    const prev = window.crdPodBySession[sid];
    window.crdPodBySession[sid] = status;
    _podNotedAt[sid] = ++_podSeq;
    if (_noPod(status) && !_noPod(prev)) podEnded(sid);
}

// POD-TERMINATION RESET (fix 2026-09-22, seen live): when a pod stops, the
// server queue is cleared but the form rows were NOT — the AI's snapshot
// then showed stale "models queued" and the next generation skipped
// add_model, then build_workflow failed with "No models are queued". On
// the offline transition, reset the form + model rows to a fresh-app state
// so the next AI run behaves exactly like a fresh app start (the user's
// requested behavior: settings reset on pod termination).
function podEnded(sid) {
    const isOpen = sid === window.crdSessionId();
    const bag = isOpen ? null : _bags[sid];
    // AUTO-SELECT RESET (user request 2026-09-27): if the dropdown GPU was
    // chosen by the app's auto-selection, clear it when the pod ends so the
    // NEXT launch auto-selects again. A GPU the user picked by hand stays.
    if (isOpen && state.gpuAutoSelected) {
        const gsel = $("gpu-select");
        if (gsel) gsel.value = "";
        state.gpuAutoSelected = false;
        log("Pod ended — cleared the auto-selected GPU so the next launch picks fresh (a GPU you picked yourself would have been kept).", "ok");
    }
    if (bag) {
        bag.gpuAuto = false;
        if (bag.card) { _freezeCard(bag.card, "ended"); bag.card = null; }
    }
    if (isOpen) {
        const rows = $("model-rows");
        if (rows) rows.innerHTML = "";
        for (const id of ["prompt-input", "negative-input", "seed-input", "steps-input", "cfg-input", "trigger-input"]) {
            const el = $(id);
            if (el) el.value = "";
        }
    } else {
        Object.assign(sessionForm(sid), { models: [], prompt: "", negative: "", seed: "", steps: "", cfg: "", trigger: "" });
    }
    log("[Dashboard] Pod parked or ended — form + model rows reset to a fresh state.", "ok");
    // Also reset the server-side agent context (form state, workflow,
    // recipe) so nothing stale leaks into the next run.
    const body = JSON.stringify({ reason: "pod_ended", session_id: sid });
    api("/api/assistant/clear-context", { method: "POST", body }).catch(() => { /* best-effort */ });
}

/* The open session changed: put the old one's card and flags away, bring back the new one's. */
function syncOpenSession() {
    const sid = window.crdSessionId();
    if (!sid || sid === _bagSid) return false;
    if (!_bagSid) { _bagSid = sid; return false; }   // the first session keeps what is on screen
    if (activeProgressCard && activeProgressCard.timer) clearInterval(activeProgressCard.timer);
    const reopen = $("btn-stall-reopen");
    const old = { card: activeProgressCard, gpuAuto: state.gpuAutoSelected, lastProgressStep, lastBootLogSig, lastJobProgress, currentStallModel,
        reopenHidden: reopen ? reopen.hidden : true, flags: {} };
    for (const k of _SID_FLAGS) old.flags[k] = window[k];
    _bags[_bagSid] = old;
    const bag = _bags[sid] || { flags: {}, reopenHidden: true };
    delete _bags[sid];
    _bagSid = sid;
    activeProgressCard = bag.card || null;
    state.gpuAutoSelected = !!bag.gpuAuto;
    lastProgressStep = bag.lastProgressStep || "";
    lastBootLogSig = bag.lastBootLogSig || "";
    lastJobProgress = bag.lastJobProgress || null;
    currentStallModel = bag.currentStallModel || null;
    for (const k of _SID_FLAGS) window[k] = bag.flags[k];
    hideStallPopup();
    if (reopen) reopen.hidden = bag.reopenHidden;
    const pre = $("pod-log");
    if (pre) { pre.textContent = ""; pre.hidden = true; }
    const known = window.crdPodBySession[sid];
    renderPodUi(known || { status: "offline" }, !!known);
    if (activeProgressCard) {
        _startProgressTimer();
        if (known && known.status === "running" && known.comfy_ready) _snapSetupGreen();
    }
    state.queue = (window.crdAllJobs || []).filter((j) => j && j.session_id === sid);
    renderQueuePanel();
    refreshQueue();
    return true;
}

window.addEventListener("crd-session-changed", () => { syncOpenSession(); pollStatus(); setTimeout(_flushAutoFix, 0); });

/* The queue jobs of the open session (all of them before any session exists). */
function openJobs() {
    const sid = window.crdSessionId();
    const all = window.crdAllJobs || [];
    return sid ? all.filter((j) => j && j.session_id === sid) : all;
}

let _asSid = "";   // set while a background session's event is being applied
/* Apply a background session's event to ITS card, flags, jobs and pod status; the open session's are put back after. */
function asSession(sid, fn) {
    syncOpenSession();
    const bag = _bags[sid] || (_bags[sid] = { flags: {}, reopenHidden: true });
    const keep = { card: activeProgressCard, lastProgressStep, lastBootLogSig, lastJobProgress, queue: state.queue,
        pod: state.podStatus, lastPod: window.__lastPodStatus, flags: {} };
    for (const k of _SID_FLAGS) { keep.flags[k] = window[k]; window[k] = bag.flags[k]; }
    _asSid = sid;
    activeProgressCard = bag.card || null;
    lastProgressStep = bag.lastProgressStep || "";
    lastBootLogSig = bag.lastBootLogSig || "";
    lastJobProgress = bag.lastJobProgress || null;
    state.queue = (window.crdAllJobs || []).filter((j) => j && j.session_id === sid);
    state.podStatus = window.crdPodBySession[sid] || null;
    window.__lastPodStatus = state.podStatus;
    try {
        fn();
    } finally {
        // its timer must not tick while another card is the active one; syncOpenSession restarts it
        if (activeProgressCard && activeProgressCard.timer) clearInterval(activeProgressCard.timer);
        Object.assign(bag, { card: activeProgressCard, lastProgressStep, lastBootLogSig, lastJobProgress });
        for (const k of _SID_FLAGS) { bag.flags[k] = window[k]; window[k] = keep.flags[k]; }
        _asSid = "";
        activeProgressCard = keep.card;
        lastProgressStep = keep.lastProgressStep;
        lastBootLogSig = keep.lastBootLogSig;
        lastJobProgress = keep.lastJobProgress;
        state.queue = keep.queue;
        state.podStatus = keep.pod;
        window.__lastPodStatus = keep.lastPod;
    }
}

/* The open session's id for a chat request, once its AI configuration is saved on the backend. */
// For the Gallery script, whose own "state" hides this one.
window.currentConversationId = () => state.conversationId;

async function ownSessionId() {
    const sid = currentChatSessionId();
    if (window.__ahEnsureAiConfigSaved) await window.__ahEnsureAiConfigSaved();
    return sid === "default" ? "" : sid;
}

/* One session's pod status. An id the server does not know means no pod. */
async function fetchPodStatus(sid) {
    try {
        return await api(withSid("/api/pod/status", sid));
    } catch (err) {
        if (err.status === 404) return { status: "offline" };
        throw err;
    }
}

async function pollStatus() {
    syncOpenSession();
    const sid = window.crdSessionId();
    try {
        const st = await fetchPodStatus(sid);
        // a reply for a session that is no longer open is filed under that session only
        if (sid === window.crdSessionId()) updatePodUi(st);
        else if (sid) notePodStatus(sid, st);
    } catch (err) {
        console.warn(`[Dashboard] Status poll failed: ${err.message}`);
    }
    await pollLivePods();
}
window.crdPollNow = () => pollStatus();

/* Every session's live pod: keeps the background sessions' statuses and tags current. */
async function pollLivePods() {
    const sentAt = ++_podSeq;
    let pods;
    try {
        const res = await api("/api/pod/live");
        pods = res && res.pods;
    } catch (err) {
        console.warn(`[Dashboard] Live pods poll failed: ${err.message}`);
        return;
    }
    if (!Array.isArray(pods)) return;
    const open = window.crdSessionId();
    const newer = (sid) => (_podNotedAt[sid] || 0) > sentAt;
    const listed = new Set();
    for (const p of pods) {
        const sid = (p && p.session_id) || "";
        if (!sid) continue;
        listed.add(sid);
        if (sid !== open && !newer(sid)) notePodStatus(sid, p);
    }
    for (const sid of Object.keys(window.crdPodBySession)) {
        if (!sid || sid === open || listed.has(sid) || newer(sid)) continue;
        if (!_noPod(window.crdPodBySession[sid])) notePodStatus(sid, { status: "offline" });
    }
    window.dispatchEvent(new CustomEvent("crd-live-pods", { detail: { pods } }));
}

/* RIGHT-COLUMN POD CARD (user request 2026-11-24): a compact, always-visible
   summary of the current pod. The full per-generation tracker keeps living in
   the chat as the record of each generation; this card is the at-a-glance view.
   It is filled from the same /api/pod/status poll as the top bar. */
/* ---------------- Account balance ---------------- */

async function refreshBalance() {
    try {
        const acct = await api("/api/account");
        const el = $("cost-balance");
        // Mods_to_make.md line 13 (2026-09-27): the balance metric was removed
        // from the top bar — skip the DOM writes when it is absent.
        if (!el) return;
        if (acct.balance !== null && acct.balance !== undefined) {
            el.textContent = `$${acct.balance.toFixed(2)}`;
            el.classList.toggle("billing", acct.balance < 1);
            console.log(`[Dashboard] RunPod balance: $${acct.balance.toFixed(2)}`);
        } else if (acct.email) {
            // RunPod does not expose the balance to API keys — offer the billing page.
            el.textContent = "runpod.io ↗";
            el.style.cursor = "pointer";
            el.title = "RunPod does not show your balance to API keys — click to open their billing page";
            console.log(`[Dashboard] Account linked (${acct.email}); balance viewable only on the RunPod website.`);
        } else {
            el.textContent = "—";
            console.warn(`[Dashboard] Account unavailable: ${acct.error || "no data"}`);
        }
    } catch (err) {
        console.warn(`[Dashboard] Balance fetch failed: ${err.message}`);
    }
}

/* ---------------- Stray-pod scanner (user mandate 2026-09-24, Mods_to_make.md line 19)
   Lists RUNNING pods on the RunPod account that this session does NOT own and
   gives each one a Terminate button, so stray billing can be stopped without
   opening the RunPod console. READ-ONLY scan; termination is explicit. ------- */

async function refreshStrayPods() {
    const card = $("stray-pods-card");
    const clearCard = $("stray-pods-clear-card");
    const rows = $("stray-pod-rows");
    if (!card || !rows || !clearCard) return;
    let pods = [];
    try {
        const res = await api("/api/runpod/pods");
        if (!res.ok) {
            // Scan unavailable (no key, network error) — hide both cards quietly.
            card.hidden = true;
            clearCard.hidden = true;
            log(`[Dashboard] Pod scan unavailable: ${res.error || "unknown error"}`, "warn");
            updateStrayPanelVisibility();
            return;
        }
        pods = Array.isArray(res.pods) ? res.pods : [];
    } catch (err) {
        card.hidden = true;
        clearCard.hidden = true;
        log(`[Dashboard] Pod scan failed: ${err?.message || err}`, "warn");
        updateStrayPanelVisibility();
        return;
    }
    const strays = pods.filter((p) => p.desired_status === "RUNNING" && !p.is_mine);
    const runningCount = pods.filter((p) => p.desired_status === "RUNNING").length;
    log(`[Dashboard] Pod scan: ${pods.length} pod(s) on the account, ${runningCount} running, ${strays.length} stray (not started by this session).`);
    rows.replaceChildren();
    if (!strays.length) {
        card.hidden = true;
        clearCard.hidden = false;
        $("stray-pods-clear-hint").textContent =
            runningCount > 0
                ? "✓ The only running pod is this session's own pod. No stray pods on your account."
                : "✓ No pods are running on your account — no billing anywhere.";
        updateStrayPanelVisibility();
        return;
    }
    card.hidden = false;
    clearCard.hidden = true;
    for (const p of strays) {
        const row = document.createElement("div");
        row.className = "stray-pod-row";
        const info = document.createElement("div");
        info.className = "stray-pod-info";
        const nameSpan = document.createElement("span");
        nameSpan.className = "stray-pod-name";
        nameSpan.textContent = p.name || p.id;
        const metaSpan = document.createElement("span");
        metaSpan.className = "stray-pod-meta";
        const rate = (p.cost_per_hr !== null && p.cost_per_hr !== undefined) ? ` · $${Number(p.cost_per_hr).toFixed(2)}/hr` : "";
        metaSpan.textContent = `${p.id} · ${p.gpu}${rate}`;
        info.appendChild(nameSpan);
        info.appendChild(metaSpan);
        const btn = document.createElement("button");
        btn.className = "btn btn-danger btn-small";
        btn.textContent = "Terminate";
        btn.title = `Stop pod ${p.id} — ends its billing`;
        btn.addEventListener("click", async () => {
            btn.disabled = true;
            btn.textContent = "Stopping...";
            try {
                await api("/api/runpod/pods/terminate", { method: "POST", body: JSON.stringify({ pod_id: p.id }) });
                log(`[Dashboard] Stray pod ${p.id} terminated — billing stopped.`, "ok");
                toast(`Pod ${p.name || p.id} terminated.`, "success");
                refreshStrayPods();
            } catch (err) {
                log(`[Dashboard] Could not terminate stray pod ${p.id}: ${err?.message || err}`, "err");
                toast(`Could not terminate ${p.id}: ${err?.message || err}`, "error");
                btn.disabled = false;
                btn.textContent = "Terminate";
            }
        });
        row.appendChild(info);
        row.appendChild(btn);
        rows.appendChild(row);
    }
    log(`[Dashboard] ${strays.length} STRAY running pod(s) found on the account: ${strays.map((p) => p.id).join(", ")}.`, "warn");
    updateStrayPanelVisibility();
}

/* Show/hide the homescreen stray-pod panel (Mods_to_make.md line 3, 2026-09-27).
   The panel appears ONLY when the stray-pods card is populated (i.e. at least one
   stray pod exists) and reuses the queue panel's entrance animation via .open.
   Driven from refreshStrayPods() so it mirrors the 30 s account scan. */
function updateStrayPanelVisibility() {
    const panel = $("chat-stray-panel");
    const card = $("stray-pods-card");
    if (!panel) return;
    const hasStrays = !!(card && !card.hidden);
    panel.classList.toggle("open", hasStrays);
    panel.setAttribute("aria-hidden", hasStrays ? "false" : "true");
}

/* ---------------- WebSocket progress ---------------- */

function connectProgressWs() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    state.ws = new WebSocket(`${proto}://${location.host}/api/ws/progress`);
    state.ws.onopen = () => log("Connected to live progress stream.", "ok");
    state.ws.onclose = () => {
        log("Progress stream closed — reconnecting in 3 s...", "warn");
        setTimeout(connectProgressWs, 3000);
    };
    state.ws.onmessage = (msg) => {
        let event;
        try { event = JSON.parse(msg.data); } catch { return; }
        handleProgressEvent(event);
    };
}

/* ---------- Per-generation progress card (UI refinement 2026-09-26) ----------
   The old always-visible status card is now a HIDDEN TEMPLATE (#status-card).
   Each generation gets its OWN card, cloned from the template and inserted
   INLINE below that generation's plan card. The clone's IDs are STRIPPED so
   getElementById can never resolve to the hidden template (which would make
   every update silently go nowhere). All progress functions below target the
   ACTIVE card through getProgressEl().

   TWO-COLUMN TRACKER (user request 2026-09-26):
     LEFT  = one-time pod setup (3 lights + a model-download bar)
     RIGHT = the current job (4 lights + 2 node indicators + a step bar),
             which RESETS for each queued job. */
let activeProgressCard = null;   // { root, startedAt, timer, runId, jobId }
let activeGenBlock = null;       // the .gen-block wrapper for the current generation
// AGENT ACTIONS DROPDOWN (user request 2026-09-26): the body of the plan
// card's collapsed "Agent actions" <details>. Agent step lines append here.
let activeAgentActionsBody = null;

function _stripIds(root) {
    if (root.removeAttribute) root.removeAttribute("id");
    root.querySelectorAll("[id]").forEach((el) => el.removeAttribute("id"));
}

/* Return an element inside the ACTIVE progress card (by class selector), or the
   hidden template as a safe fallback so a stray event never throws. */
function getProgressEl(sel) {
    if (activeProgressCard && activeProgressCard.root) {
        const el = activeProgressCard.root.querySelector(sel);
        if (el) return el;
    }
    const tmpl = document.getElementById("status-card");
    return tmpl ? tmpl.querySelector(sel) : null;
}

/* ---------- Light helpers (two-column tracker) ---------- */
function _setupLight(root, n) {
    return root ? root.querySelector(`.gen-col-setup .setup-light[data-light="${n}"]`) : null;
}
function _jobLight(root, n) {
    return root ? root.querySelector(`.gen-col-job .job-light[data-light="${n}"]`) : null;
}
/* Set a light's state (off|active|done|failed) and optionally its label. */
function _setLight(el, state, label) {
    if (!el) return;
    el.classList.remove("off", "active", "done", "failed");
    el.classList.add(state);
    if (label != null) {
        const lbl = el.querySelector(".light-label");
        if (lbl) lbl.textContent = label;
    }
}
function _setSetupLight(n, state, label) {
    _setLight(_setupLight(activeProgressCard && activeProgressCard.root, n), state, label);
}
function _setJobLight(n, state, label) {
    _setLight(_jobLight(activeProgressCard && activeProgressCard.root, n), state, label);
}
/* Show/hide a node indicator line (e.g. "Running node 3 (KSampler)"). */
function _setNodeIndicator(which, text) {
    const root = activeProgressCard && activeProgressCard.root;
    if (!root) return;
    const el = root.querySelector(`.job-node-${which}`);
    if (!el) return;
    if (text) { el.textContent = text; el.hidden = false; }
    else { el.textContent = ""; el.hidden = true; }
}

/* Reset the LEFT (setup) column to its initial grey state. */
function _resetSetupColumn() {
    _setSetupLight(1, "off", "Creating launch template...");
    _setSetupLight(2, "off", "Waiting to download models");
    // CUSTOM-NODES LIGHT (user decision 2026-12-01): light 3 now tracks the
    // custom-node installs; ComfyUI moved to light 4.
    _setSetupLight(3, "off", "Waiting to install custom nodes...");
    _setSetupLight(4, "off", "Waiting to launch ComfyUI...");
    const root = activeProgressCard && activeProgressCard.root;
    if (root) {
        const fill = root.querySelector(".setup-dl-fill");
        if (fill) fill.style.width = "0%";
        const count = root.querySelector(".setup-dl-count");
        if (count) count.textContent = "";
        const detail = root.querySelector(".setup-dl-detail");
        if (detail) detail.textContent = "";
    }
}
/* Snap the LEFT column to all-green (pod already running / setup done). */
function _snapSetupGreen() {
    window.__slowBootCounted = false;
    // a background session only clears its own card's banner
    const scope = _asSid ? (activeProgressCard && activeProgressCard.root) : document;
    for (const b of (scope ? scope.querySelectorAll(".boot-stall-banner") : [])) b.hidden = true;
    _setSetupLight(1, "done", "Pod is running");
    _setSetupLight(2, "done", "All models downloaded");
    // CUSTOM-NODES LIGHT (user decision 2026-12-01): a ready/reused pod's
    // custom-node installs are already done — snap the dedicated light green.
    _setSetupLight(3, "done", "Custom nodes installed");
    // USER REQUEST (2026-09-28): the green state means ComfyUI is READY (the
    // pod_ready event), not merely online. The "ComfyUI is online" boot stage
    // no longer turns this light green — only this ready state does.
    _setSetupLight(4, "done", "ComfyUI is ready");
    const root = activeProgressCard && activeProgressCard.root;
    if (root) {
        const fill = root.querySelector(".setup-dl-fill");
        if (fill) fill.style.width = "100%";
        // Mods_to_make.md line 13 (2026-09-27): the download detail is outdated
        // once the models are done — clear it (the N-of-M count stays).
        const detail = root.querySelector(".setup-dl-detail");
        if (detail) detail.textContent = "";
    }
}
/* Reset the RIGHT (job) column to its initial grey state. */
/* LIVE PREVIEW (2026-12-17): while ComfyUI renders, the backend pushes a light
   {type:"preview", prompt_id, n} event (no picture inside). The card then loads
   /api/preview/latest into a hidden Image() and swaps it in only once loaded, so
   it never flashes blank. The final image fades in as the preview fades out. */
function _ensurePreviewBox(root) {
    if (!root) return null;
    let box = root.querySelector(".gen-live-preview");
    if (box) return box;
    box = document.createElement("div");
    box.className = "gen-live-preview";
    box.hidden = true;
    box.innerHTML = '<img class="gen-live-preview-img" alt="Live preview of the image being generated">'
        + '<span class="gen-live-preview-label">Live preview</span>'
        + '<span class="gen-live-preview-flip-pill" hidden></span>'
        + '<div class="gen-live-preview-note" hidden></div>';
    box._flipFrames = [];
    box._flipTimer = null;
    box._flipIdx = 0;
    box.addEventListener("mouseenter", () => {
        const frames = box._flipFrames;
        if (!frames || frames.length < 2 || box._flipTimer) return;
        const img = box.querySelector(".gen-live-preview-img");
        const pill = box.querySelector(".gen-live-preview-flip-pill");
        if (!img) return;
        box._flipIdx = 0;
        if (pill) {
            pill.textContent = `Step 1 / ${frames.length}`;
            pill.hidden = false;
        }
        box._flipTimer = setInterval(() => {
            if (!box._flipFrames || box._flipFrames.length < 2) return;
            box._flipIdx = (box._flipIdx + 1) % box._flipFrames.length;
            img.src = box._flipFrames[box._flipIdx];
            if (pill) pill.textContent = `Step ${box._flipIdx + 1} / ${box._flipFrames.length}`;
        }, 350);
    });
    box.addEventListener("mouseleave", () => {
        if (box._flipTimer) {
            clearInterval(box._flipTimer);
            box._flipTimer = null;
        }
        const pill = box.querySelector(".gen-live-preview-flip-pill");
        const img = box.querySelector(".gen-live-preview-img");
        const frames = box._flipFrames;
        if (pill) {
            if (frames && frames.length >= 2) {
                pill.textContent = `Step preview · ${frames.length} steps`;
                pill.hidden = false;
            } else {
                pill.hidden = true;
            }
        }
        if (img && frames && frames.length) {
            img.src = frames[frames.length - 1];
        }
    });
    const cols = root.querySelector(".gen-columns");
    if (cols && cols.parentNode) cols.parentNode.insertBefore(box, cols.nextSibling);
    else root.appendChild(box);
    return box;
}
function _resetLivePreview() {
    const card = activeProgressCard;
    const root = card && card.root;
    if (!root) return;
    const box = root.querySelector(".gen-live-preview");
    if (box) {
        if (box._flipTimer) {
            clearInterval(box._flipTimer);
            box._flipTimer = null;
        }
        if (box._flipFrames && box._flipFrames.length) {
            for (const u of box._flipFrames) {
                if (typeof u === "string" && u.startsWith("blob:")) URL.revokeObjectURL(u);
            }
        }
        box._flipFrames = [];
        box._flipIdx = 0;
        box.hidden = true;
        box.classList.remove("fading");
        const img = box.querySelector(".gen-live-preview-img");
        if (img) { img.removeAttribute("src"); img.hidden = false; }
        const pill = box.querySelector(".gen-live-preview-flip-pill");
        if (pill) { pill.hidden = true; pill.textContent = ""; }
        const note = box.querySelector(".gen-live-preview-note");
        if (note) { note.hidden = true; note.textContent = ""; }
        const lab = box.querySelector(".gen-live-preview-label");
        if (lab) lab.hidden = false;
    }
    card.previewLogged = false;
    card.previewBusy = false;
    // Serverless sends results only at the end of a job — say so instead of a blank.
    if (state.computeProvider === "runpod_serverless") {
        const b = _ensurePreviewBox(root);
        if (b) {
            const note = b.querySelector(".gen-live-preview-note");
            const img = b.querySelector(".gen-live-preview-img");
            const lab = b.querySelector(".gen-live-preview-label");
            if (img) img.hidden = true;
            if (lab) lab.hidden = true;
            if (note) { note.textContent = "Live preview isn't available on Serverless"; note.hidden = false; }
            b.hidden = false;
        }
    }
}
function _onLivePreviewEvent(data) {
    const card = activeProgressCard;
    if (!card || !card.root) return;
    const promptId = (data && data.prompt_id) || card.jobPromptId || "";
    if (!promptId || card.previewBusy) return;
    const box = _ensurePreviewBox(card.root);
    if (!box) return;
    const url = `/api/preview/latest?prompt_id=${encodeURIComponent(promptId)}&n=${encodeURIComponent((data && data.n) || Date.now())}`;
    card.previewBusy = true;
    fetch(url)
        .then((resp) => {
            if (!resp.ok) throw new Error("Preview fetch failed");
            return resp.blob();
        })
        .then((blob) => {
            card.previewBusy = false;
            if (activeProgressCard !== card) return;
            const img = box.querySelector(".gen-live-preview-img");
            if (!img) return;
            const objUrl = URL.createObjectURL(blob);
            if (!box._flipFrames) box._flipFrames = [];
            box._flipFrames.push(objUrl);
            if (box._flipFrames.length > 8) {
                // Keep 8 evenly-spaced frames (preserving first and latest)
                const removed = box._flipFrames.splice(1, 1);
                if (removed[0] && removed[0].startsWith("blob:")) URL.revokeObjectURL(removed[0]);
            }
            if (!box._flipTimer) {
                img.src = objUrl;
                const pill = box.querySelector(".gen-live-preview-flip-pill");
                if (pill && box._flipFrames.length >= 2) {
                    pill.textContent = `Step preview · ${box._flipFrames.length} steps`;
                    pill.hidden = false;
                }
            }
            img.hidden = false;
            box.classList.remove("fading");
            box.hidden = false;
            if (!card.previewLogged) {
                card.previewLogged = true;
                log("Live preview is showing for the image being generated.", "ok");
            }
        })
        .catch(() => { card.previewBusy = false; });
}
/* The final image landed: fade the preview out while the result card fades in. */
function _retireLivePreview() {
    const root = activeProgressCard && activeProgressCard.root;
    const box = root && root.querySelector(".gen-live-preview");
    if (!box || box.hidden) return;
    box.classList.add("fading");
    setTimeout(() => { if (box.classList.contains("fading")) box.hidden = true; }, 450);
}

function _resetJobColumn() {
    _resetLivePreview();
    _setJobLight(1, "off", "Waiting for ComfyUI");
    _setJobLight(2, "off", "Waiting to generate...");
    _setJobLight(3, "off", "Waiting to download...");
    _setJobLight(4, "off", "Waiting for download...");
    _setNodeIndicator(1, "");
    _setNodeIndicator(2, "");
    const root = activeProgressCard && activeProgressCard.root;
    if (root) {
        const fill = root.querySelector(".job-step-fill");
        if (fill) fill.style.width = "0%";
    }
}

/* Which queue jobs belong to the ACTIVE card's run (user request 2026-09-26:
   the card must only track ITS OWN run's jobs, so a second plan's card can
   never show the first plan's jobs). */
function _jobsForActiveCard() {
    const jobs = Array.isArray(state.queue) ? state.queue : [];
    const runId = activeProgressCard && activeProgressCard.runId;
    if (!runId) return jobs;
    return jobs.filter((j) => !j.run_id || j.run_id === runId);
}
/* True when the active card's run still has queued work (optionally excluding
   one prompt — the job that just finished). */
function _hasPendingJobsForActiveCard(excludePromptId) {
    return _jobsForActiveCard().some((j) =>
        ["pending", "preparing", "generating"].includes(j.status) &&
        (!excludePromptId || j.prompt_id !== excludePromptId));
}
/* Track the queue for the active card: when a NEW job starts generating, reset
   the RIGHT column and light the "Submitting workflow..." step. */
function _trackQueueForActiveCard() {
    if (!activeProgressCard) {
        // A job is running but no card exists (a REUSED pod with no launch) —
        // create one and snap the setup column green (user request 2026-09-26).
        const anyRunning = (Array.isArray(state.queue) ? state.queue : []).find((j) => j.status === "generating");
        if (!anyRunning) return;
        const owner = chatForJob(anyRunning);
        const anchor = chatOfElement(window.__lastPlanCard) === owner ? window.__lastPlanCard : null;
        createProgressCard(anchor, owner);
        if (activeProgressCard) {
            activeProgressCard.runId = (anchor && anchor._runId) || "";
        }
        _snapSetupGreen();
    }
    const running = _jobsForActiveCard().find((j) => j.status === "generating");
    if (!running) return;
    if (activeProgressCard.jobId !== running.job_id) {
        activeProgressCard.jobId = running.job_id;
        activeProgressCard.jobPromptId = running.prompt_id || "";
        _resetJobColumn();
        _setJobLight(1, "active", "Submitting workflow...");
    }
}
/* PLAN IMAGE STATUS (user report 2026-11-28, "Proposed plan indicator"): the
   per-image ⏳/✅/❌ marks on the plan card follow the ACTIVE card's jobs (the
   queue runs ONE job at a time, so completion order == plan order). */
function _planCardForRun(sid = "") {
    const mine = (c) => !sid || !c._sid || c._sid === sid;
    const runId = activeProgressCard && activeProgressCard.runId;
    if (runId && window.__agentPlanCards) {
        for (const [card] of window.__agentPlanCards) if (card._runId === runId && mine(card)) return card;
    }
    if (window.__agentPlanCards) {
        for (const [card] of window.__agentPlanCards) {
            const total = card._imageJobs ? card._imageJobs.length : 0;
            if (total > 0 && (card._imageResolved || 0) < total && mine(card)) return card;
        }
    }
    const last = window.__lastPlanCard;
    return (last && last._imageJobs && mine(last)) ? last : null;
}

const _nbHandledDoneKeys = new Set();
function _nbDoneKey(data) {
    if (!data) return "";
    if (data.nb_job_id) return `id:${data.nb_job_id}`;
    if (data.nb_batch_id != null && data.nb_plan_index != null) return `batch:${data.nb_batch_id}:${data.nb_plan_index}`;
    if (Array.isArray(data.files) && data.files.length) return `file:${data.files[0]}`;
    return "";
}

function _handleNanoBananaDone(data) {
    const key = _nbDoneKey(data);
    if (key) {
        if (_nbHandledDoneKeys.has(key)) return;
        _nbHandledDoneKeys.add(key);
        if (_nbHandledDoneKeys.size > 200) _nbHandledDoneKeys.clear();
    }
    const cc = chatForJob(data);
    _markNextPlanImage(true, data && data.nb_plan_index, cc.sid);
    if (Array.isArray(data && data.files) && data.files.length) {
        appendInlineImageCards(data.files, data.experiment_image_ids, data.post_title, data.nb_batch_id, data.nb_plan_index, cc);
    }
}

function _markNextPlanImage(ok, planIndex, sid = "") {
    const card = _planCardForRun(sid);
    if (!card) return;
    const slots = Array.from(card.querySelectorAll(".plan-image"));
    let pending = null;
    if (planIndex != null && slots[planIndex] && !slots[planIndex]._statusFinal) {
        pending = slots[planIndex];
    } else {
        for (const el of slots) {
            if (!el._statusFinal) { pending = el; break; }
        }
    }
    if (!pending) return;
    pending._statusFinal = true;
    if (pending._statusEl) {
        // Same green ✓ / red ✕ as the run lines (user request 2026-12-01).
        pending._statusEl.textContent = ok ? "✓" : "✕";
        pending._statusEl.classList.add(ok ? "plan-image-status-ok" : "plan-image-status-fail");
    }
    card._imageResolved = (card._imageResolved || 0) + 1;
    if (!ok) card._imageFailCount = (card._imageFailCount || 0) + 1;
    const total = card._imageJobs ? card._imageJobs.length : 0;
    if (card._runLine && card._imageResolved >= total) {
        setPlanStatusLine(card._runLine, card._imageFailCount ? "failed" : "finished",
            card._imageFailCount ? `Plan failed — ${card._imageFailCount} of ${total} image(s) failed`
                                 : "Plan completed successfully");
    }
}

/* Mark the current job's active light as failed (red). */
function _markActiveJobFailed() {
    const root = activeProgressCard && activeProgressCard.root;
    if (!root) return;
    for (const n of [1, 2, 3, 4]) {
        const el = _jobLight(root, n);
        if (el && el.classList.contains("active")) {
            const lbl = el.querySelector(".light-label");
            _setLight(el, "failed", lbl ? lbl.textContent : "Failed");
            return;
        }
    }
}

/* Wire the buttons inside a progress card (used for each clone). */
function wireProgressCard(root) {
    const logsBtn = root.querySelector(".open-logs-btn");
    if (logsBtn) logsBtn.addEventListener("click", () => openDiagnostics("app"));
    // Mods_to_make.md line 5 (2026-09-28): the GPU name opens the launch-order window.
    const gpuBtn = root.querySelector(".gen-gpu-btn");
    if (gpuBtn) gpuBtn.addEventListener("click", openGpuOrderWindow);
    const stallTerm = root.querySelector(".stall-terminate");
    if (stallTerm) stallTerm.addEventListener("click", terminatePod);
    const stallRetry = root.querySelector(".stall-retry");
    if (stallRetry) stallRetry.addEventListener("click", retryFailedLaunch);
    const reopen = root.querySelector(".stall-reopen-btn");
    if (reopen) reopen.addEventListener("click", reopenStallPopup);
}

/* Create a fresh progress card for a new generation, inserted below the plan
   card (anchorEl) or appended to the conversation when there is no anchor. */
function createProgressCard(anchorEl, cc = null) {
    _logFlashDiag("createProgressCard", anchorEl ? "with-anchor" : "no-anchor");
    const template = document.getElementById("status-card");
    if (!template) return null;
    const card = template.cloneNode(true);
    _stripIds(card);
    card.hidden = false;
    card.classList.remove("status-card-template");
    card.classList.add("gen-progress-card");
    // Reset the visual state for a fresh generation.
    const banner = card.querySelector(".boot-stall-banner");
    if (banner) banner.hidden = true;
    const reopen = card.querySelector(".stall-reopen-btn");
    if (reopen) reopen.hidden = true;
    const meta = card.querySelector(".gen-progress-meta");
    if (meta) meta.textContent = "";
    wireProgressCard(card);
    // Insert below the anchor (the plan card) or at the end of the chat.
    if (anchorEl && anchorEl.parentNode) {
        anchorEl.parentNode.insertBefore(card, anchorEl.nextSibling);
    } else {
        const dest = genHome(cc || (_asSid ? chatForEvent({ session_id: _asSid }, "generation card") : firstChat()));
        if (dest) dest.appendChild(card);
        if (dest && dest.id === "chat-gen-list") openGenPanel();
    }
    activeProgressCard = { root: card, startedAt: Date.now(), timer: null, runId: "", jobId: "" };
    _resetSetupColumn();
    _resetJobColumn();
    _startProgressTimer();
    // Mods_to_make.md line 5 (2026-09-27): populate the GPU line (card top-right)
    // from the last known pod status immediately (updatePodUi refreshes it every poll).
    _updateProgressGpuLine(window.__lastPodStatus || {});
    return card;
}

/* ---------- Current Generations panel (user request 2026-11-24) ----------
   The Proposed Plan card, the live Generation card and each finished result
   belong in the side panel, NOT the chat transcript. This returns where they
   should be appended. On a window narrower than the panel's breakpoint (the
   same 1800px the CSS hides it at) everything falls back to the chat so no card
   can ever be lost. */
const GEN_PANEL_MIN_WIDTH = 1800;
function genPanelActive() {
    // AFTER HOURS look (2026-12-17): its three resizable columns always include this
    // panel, so it needs far less width than the Classic look's 1800px breakpoint.
    const minW = document.documentElement.classList.contains("ah") ? 900 : GEN_PANEL_MIN_WIDTH;
    return window.innerWidth >= minW && !!$("chat-gen-list");
}
function genDestination() {
    if (genPanelActive()) return $("chat-gen-list");
    return $("assistant-messages");
}
function openGenPanel() {
    const panel = $("chat-gen-panel");
    if (!panel) return;
    panel.classList.add("open");
    panel.setAttribute("aria-hidden", "false");
    _syncChatWidthForGenPanel();
}
function closeGenPanel() {
    const panel = $("chat-gen-panel");
    if (panel) {
        panel.classList.remove("open");
        panel.setAttribute("aria-hidden", "true");
    }
    _syncChatWidthForGenPanel();
}
/* CLEAR THE CURRENT GENERATIONS PANEL (shared by the Clear button and the failed-
   launch Retry). Removes every card — the plan block, live/frozen generation
   cards, result images — and resets the live pointers so a removed card is never
   updated after it is gone. A RUNNING job is left alone: the pod keeps working
   and its card re-appears on the next progress update. */
function _getVisibleOutputsPanelFilenames() {
    const genList = $("chat-gen-list");
    if (!genList) return [];
    const names = [];
    genList.querySelectorAll(".msg.msg-image video[title], .msg.msg-image img[alt]").forEach((media) => {
        const nm = media.getAttribute("title") || media.getAttribute("alt") || "";
        if (nm) names.push(nm);
    });
    return names;
}

function _logOutputsPanel(action, filenames, context) {
    const list = Array.isArray(filenames) ? filenames.filter(Boolean) : [];
    const visible = _getVisibleOutputsPanelFilenames();
    const namesText = list.length ? list.join(", ") : "(none)";
    const visibleText = visible.length ? visible.join(", ") : "(empty)";
    const msg = `[OutputsPanel] ${action}: ${namesText} (trigger: ${context || "unknown"}) | visible now (${visible.length}): [${visibleText}]`;
    log(msg);
    fetch("/api/client-log", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: msg }),
    }).catch(() => {});
}

function clearGenerationPanel() {
    const clearedNames = _getVisibleOutputsPanelFilenames();
    const genList = $("chat-gen-list");
    if (genList) genList.innerHTML = "";
    // CARDS IN THE CHAT (user report 2026-12-01, "the old Generation Ended card
    // survived Retry"): gen cards live in assistant-messages instead of the
    // panel when the window is at/near the 1800px breakpoint (syncGenPanelHome
    // moves them there), and Retry/Clear ONLY wiped the panel list — the old
    // frozen "Generation Ended" card then sat in the chat beside the NEW run's
    // card. Remove the same card types from BOTH containers (direct children
    // only, exactly how syncGenPanelHome decides membership).
    const msgBox = $("assistant-messages");
    if (msgBox) {
        for (const el of Array.from(msgBox.querySelectorAll(".gen-block, .gen-progress-card, .action-card, .msg-image"))) {
            if (el.parentElement === msgBox) el.remove();
        }
    }
    closeGenPanel();
    // cards a hidden session owns stay tracked
    const elsewhere = (el) => { const c = chatOfElement(el); return !!c && c !== visibleChat; };
    if (!elsewhere(activeProgressCard && activeProgressCard.root)) {
        if (activeProgressCard && activeProgressCard.timer) clearInterval(activeProgressCard.timer);
        activeProgressCard = null;
    }
    activeGenBlock = null;
    activeAgentActionsBody = null;
    if (!elsewhere(window.__lastPlanCard)) window.__lastPlanCard = null;
    if (clearedNames.length) _logOutputsPanel("CLEAR", clearedNames, "clear_panel");
}
/* The chatbox narrows from the LEFT only while the Current Generations panel is
   actually open (report 2026-11-24): its right edge stays put and its left edge
   moves right to make equal room for the panel. A hidden or empty panel leaves
   the chatbox at its original centred 980px width. */
function _syncChatWidthForGenPanel() {
    const chat = $("assistant-panel");
    if (!chat) return;
    const panel = $("chat-gen-panel");
    const open = !!panel && panel.classList.contains("open") && genPanelActive();
    chat.classList.toggle("gen-open", open);
}
/* Keep the moved cards reachable when the window crosses the breakpoint: move
   them into the panel when it is shown, back into the chat when it is hidden. */
function syncGenPanelHome() {
    const list = $("chat-gen-list");
    const box = $("assistant-messages");
    if (!list || !box) return;
    if (genPanelActive()) {
        for (const el of Array.from(box.querySelectorAll(".gen-block, .gen-progress-card, .action-card, .msg-image"))) {
            if (el.parentElement !== box) continue;
            if (el.classList.contains("action-card") && !el.dataset.ses) el.dataset.ses = firstChat().sid;
            list.appendChild(el);
        }
        const has = list.querySelector(".gen-block, .gen-progress-card, .action-card, .msg-image") !== null;
        if (has) openGenPanel(); else closeGenPanel();
    } else {
        for (const el of Array.from(list.children)) box.appendChild(el);
        closeGenPanel();
    }
}

/* Mods_to_make.md line 7 (2026-09-27): the GPU info is THREE lines at the
   card's top-right — GPU name (a little bigger), then VRAM · price, then the
   time · cost meta — all in the same font/style as the time/cost line. */
function _updateProgressGpuLine(status) {
    const root = activeProgressCard && activeProgressCard.root;
    if (!root) return;
    const nameEl = root.querySelector(".gen-gpu-name");
    const specsEl = root.querySelector(".gen-gpu-specs");
    const cloudEl = root.querySelector(".gen-gpu-cloud");
    if (!nameEl || !specsEl) return;
    const label = (status && status.gpu_label) || "";
    if (!label) {
        nameEl.hidden = true; nameEl.textContent = "";
        specsEl.hidden = true; specsEl.textContent = "";
        if (cloudEl) { cloudEl.hidden = true; cloudEl.textContent = ""; }
        const diskEl0 = root.querySelector(".gen-gpu-disk");
        if (diskEl0) { diskEl0.hidden = true; diskEl0.textContent = ""; }
        return;
    }
    // Mods_to_make.md line 15 (2026-09-28): the Secure/Community cloud tag under
    // the GPU name (the same circled pill the reliability panel uses).
    if (cloudEl) {
        const cloud = String((status && status.cloud_type) || "").toLowerCase();
        const provKey = String((status && status.provider) || "runpod_pod");
        if (provKey !== "runpod_pod" && status && status.provider_label) {
            // WHERE TO GENERATE (2026-12-15): other providers have no Secure/Community cloud — show the provider name instead.
            cloudEl.textContent = String(status.provider_label);
            cloudEl.hidden = false;
        } else if (cloud === "secure" || cloud === "community") {
            cloudEl.textContent = cloud;
            cloudEl.hidden = false;
        } else {
            cloudEl.hidden = true;
            cloudEl.textContent = "";
        }
    }
    // Line 1: the GPU name only (strip any " · N GB VRAM" suffix the label may carry).
    const name = label.split(" · ")[0].trim() || label;
    nameEl.textContent = name;
    nameEl.hidden = false;
    // Line 2: VRAM · price.
    const specs = [];
    const vramMatch = label.match(/(\d+(?:\.\d+)?)\s*GB/i);
    if (vramMatch) {
        specs.push(`${vramMatch[1]} GB VRAM`);
    } else {
        const g = (Array.isArray(state.gpus) ? state.gpus : []).find((x) => x.id === (status.gpu_id || ""));
        if (g && g.vram_gb) specs.push(`${g.vram_gb} GB VRAM`);
    }
    const cost = Number(status.cost_per_hr) || 0;
    if (cost > 0) specs.push(`$${cost.toFixed(2)}/hr`);
    specsEl.textContent = specs.join(" · ");
    specsEl.hidden = specs.length === 0;
    // POD DISK LINE (2026-10-01): the pod's REAL container-disk usage, polled
    // from the pod reporter every ~30 s. Hidden until the first poll lands.
    const diskEl = root.querySelector(".gen-gpu-disk");
    if (diskEl) {
        const total = Number(status && status.disk_total_gb) || 0;
        const used = Number(status && status.disk_used_gb) || 0;
        const free = Number(status && status.disk_free_gb) || 0;
        if (total > 0) {
            diskEl.textContent = `Disk ${used.toFixed(1)} / ${total.toFixed(1)} GB · ${free.toFixed(1)} GB free`;
            diskEl.hidden = false;
        } else {
            diskEl.hidden = true;
            diskEl.textContent = "";
        }
    }
}

/* Live elapsed-time + cost line on the active card. */
function _startProgressTimer() {
    if (!activeProgressCard) return;
    const tick = () => {
        if (!activeProgressCard) return;
        const meta = activeProgressCard.root.querySelector(".gen-progress-meta");
        if (!meta) return;
        const secs = Math.floor((Date.now() - activeProgressCard.startedAt) / 1000);
        const mm = String(Math.floor(secs / 60)).padStart(2, "0");
        const ss = String(secs % 60).padStart(2, "0");
        const cost = (state.podStatus && state.podStatus.estimated_cost) || 0;
        meta.textContent = `${mm}:${ss} · $${cost.toFixed(4)}`;
    };
    tick();
    activeProgressCard.timer = setInterval(tick, 1000);
}

/* Freeze the active card in place as a record and stop tracking it. */
function freezeProgressCard(outcome = "done") {
    if (!activeProgressCard) return;
    _freezeCard(activeProgressCard, outcome);
    activeProgressCard = null;
}

function _freezeCard(entry, outcome) {
    const card = entry.root;
    if (entry.timer) clearInterval(entry.timer);
    card.classList.add("frozen", `frozen-${outcome}`);
    const title = card.querySelector(".gen-progress-title");
    if (title) {
        const label = outcome === "done" ? "Generation complete"
            : outcome === "failed" ? "Generation failed"
            : "Generation ended";
        title.textContent = label;
    }
}

/* Boot-stage events (stage 1-4) drive the LEFT setup column. */
function setBootStage(stage, status, label) {
    if (stage <= 1) {
        _setSetupLight(1, status === "failed" ? "failed" : "active", label || "Launching pod...");
    } else if (stage === 2) {
        _setSetupLight(1, status === "failed" ? "failed" : "done", "Pod is running");
    } else if (stage === 3) {
        // USER REQUEST (2026-09-28): "ComfyUI is online" (the health check
        // answering HTTP) is NOT the same as "ComfyUI is ready". The light must
        // NOT turn green on the online line — it only turns green on the
        // pod_ready event, whose label is "ComfyUI is ready". A failure still
        // marks the light red.
        if (status === "failed") {
            // ComfyUI is light 4 now (light 3 = custom nodes).
            _setSetupLight(4, "failed", label || "ComfyUI did not come online");
        }
    } else if (stage === 4) {
        _setSetupLight(2, status === "failed" ? "failed" : "done",
            status === "failed" ? (label || "Models missing") : "All models downloaded");
    }
}

function resetBootStages() {
    _resetSetupColumn();
    // SLOW-BOOT flag (user request 2026-09-24): each new launch starts with a
    // clean failure banner state.
    window.__slowBootCounted = false;
    // Light 1 starts working the moment the launch begins.
    _setSetupLight(1, "active", "Creating launch template...");
    log("Pod launch started — tracking boot progress (template → pod running → ComfyUI online → models downloaded).");
}

/* Live pod SETUP progress (model downloads etc.) streamed from the backend.
   Fills the SAME progress bar used for generation, plus a stall warning. */
let lastBootLogSig = "";
let lastProgressStep = "";   // dedupe "Generating — step X of Y" log lines (fix 2026-09-20)

/* ENSURE A VISIBLE PROGRESS CARD (fix 2026-09-27, Mods_to_make.md line 5;
   shared 2026-10-01): a queued job on a REUSED pod (or a generation whose
   pod_launch_started was missed, or a transient offline froze the previous
   card) has NO active progress card during the model-download phase — so the
   download UI writes to a null root and the bar stays at 0% even though real
   progress keeps streaming in. Prefer RE-ADOPTING the most recent un-frozen
   card (its reference was lost) over creating a duplicate; only create when
   none exists. Used by BOTH the boot-progress path and the live-download path. */
function ensureActiveProgressCardForSetup() {
    if (activeProgressCard) return;
    const held = new Set(Object.values(_bags).map((b) => b.card && b.card.root));   // other sessions' cards
    // a background session never adopts a card off the screen: it may be the open session's
    const existing = !_asSid && Array.from(document.querySelectorAll(".gen-progress-card:not(.frozen)")).find((c) => !held.has(c));
    if (existing) {
        activeProgressCard = { root: existing, startedAt: Date.now(), timer: null, runId: "", jobId: "" };
        log("[Dashboard] Re-adopted the existing generation card so download progress is visible again.", "warn");
    } else {
        createProgressCard(window.__lastPlanCard || null);
        if (activeProgressCard) {
            activeProgressCard.runId = (window.__lastPlanCard && window.__lastPlanCard._runId) || "";
        }
        log("[Dashboard] No active generation card during pod setup — created one so download progress is visible (reused pod or missed launch).", "warn");
    }
}

function handleBootProgress(data) {
    const pct = Math.max(0, Math.min(100, Math.round(data.overall_percent || 0)));
    const stage = String(data.stage || "");
    // ENSURE A VISIBLE CARD (fix 2026-09-27, Mods_to_make.md line 5): a queued
    // job on a REUSED pod (or a generation whose pod_launch_started was missed,
    // or a transient offline froze the previous card) has NO active progress
    // card during the model-download phase — so the download branch below writes
    // to a null root and the bar stays at 0% even though real progress keeps
    // streaming in (the log line still prints, which is exactly the report). Make
    // sure a visible card is being tracked before touching the bar. Only do this
    // for genuine SETUP stages so a stray event never spawns a card out of nowhere.
    if (!activeProgressCard &&
        /downloading models|preparing pod|downloading comfyui|installing custom nodes|launching comfyui/i.test(stage)) {
        ensureActiveProgressCardForSetup();
    }
    const root = activeProgressCard && activeProgressCard.root;
    // HUMAN-READABLE STAGE LABEL (restored 2026-09-26): the "Pod setup: ..."
    // log line uses this. It was accidentally dropped when the two-column
    // tracker replaced the old progress bar, leaving `label` undefined (a
    // ReferenceError on every boot-progress tick).
    let label = `Setting up pod — ${data.stage || "working"}`;
    if (data.current_file) {
        const bits = [];
        if (data.total_mb) {
            const fmt = (mb) => (mb >= 1024 ? `${(mb / 1024).toFixed(2)} GB` : `${Math.round(mb)} MB`);
            bits.push(`${fmt(data.downloaded_mb || 0)} / ${fmt(data.total_mb)}`);
        }
        if (data.speed_mbs) bits.push(`${Math.round(data.speed_mbs)} MB/s`);
        if (data.eta_seconds) {
            const s = Math.round(data.eta_seconds);
            bits.push(`ETA ${s >= 60 ? `${Math.floor(s / 60)}m ${s % 60}s` : `${s}s`}`);
        }
        label = `Downloading ${data.current_file}` + (bits.length ? ` — ${bits.join(" · ")}` : "");
    }
    // MODEL DOWNLOAD LIGHT + BAR (user request 2026-09-26): the LEFT setup
    // column's second light + its download bar. The model count is right-aligned
    // ABOVE the bar; the file name / size / speed sit BELOW it.
    if (/downloading models/i.test(stage)) {
        _setSetupLight(2, "active", "Downloading models...");
        const fill = root ? root.querySelector(".setup-dl-fill") : null;
        if (fill) fill.style.width = `${pct}%`;
        const count = root ? root.querySelector(".setup-dl-count") : null;
        if (count) {
            const total = Number(data.files_total) || 0;
            const doneN = Number(data.files_done) || 0;
            count.textContent = total ? `${doneN} of ${total} models` : "";
        }
        const dlDetail = root ? root.querySelector(".setup-dl-detail") : null;
        if (dlDetail) {
            // Mods_to_make.md line 7 (2026-09-27): the narrower card cannot fit
            // the model name + size + speed on one line, so split into TWO lines:
            // line 1 = the model being downloaded, line 2 = GB + speed.
            // Mods_to_make.md line 21 (2026-09-28): line 1 is its own element so a
            // too-long model name ellipsizes instead of wrapping.
            const line1 = data.current_file ? `Downloading ${data.current_file}` : "";
            const bits2 = [];
            if (data.total_mb) {
                const fmt = (mb) => (mb >= 1024 ? `${(mb / 1024).toFixed(2)} GB` : `${Math.round(mb)} MB`);
                bits2.push(`${fmt(data.downloaded_mb || 0)} / ${fmt(data.total_mb)}`);
            }
            if (data.speed_mbs) bits2.push(`${Math.round(data.speed_mbs)} MB/s`);
            dlDetail.replaceChildren();
            if (line1) {
                const n = document.createElement("div");
                n.className = "setup-dl-name";
                n.textContent = line1;
                dlDetail.appendChild(n);
            }
            if (bits2.length) {
                const m = document.createElement("div");
                m.className = "setup-dl-meta";
                m.textContent = bits2.join(" · ");
                dlDetail.appendChild(m);
            }
        }
    } else if (/models downloaded/i.test(stage)) {
        // MODELS-DONE STAGE (user report 2026-11-30, false "All models
        // downloaded"): ONLY the bootstrap's explicit "Models downloaded"
        // stage may turn light 2 green. The old "installing custom nodes"
        // trigger LIED — node installs now START while the downloads still
        // run (they are spliced in beside them).
        _setSetupLight(2, "done", "All models downloaded");
        const fill = root ? root.querySelector(".setup-dl-fill") : null;
        if (fill) fill.style.width = "100%";
        // Mods_to_make.md line 13 (2026-09-27): the two-line download detail
        // (model name / GB + speed) is outdated once the models are done —
        // clear it. The N-of-M models count stays.
        const doneDetail = root ? root.querySelector(".setup-dl-detail") : null;
        if (doneDetail) doneDetail.textContent = "";
    } else if (/installing custom nodes/i.test(stage)) {
        // CUSTOM-NODES LIGHT (user decision 2026-12-01): the dedicated light 3
        // tracks the installs; light 2 stays untouched while nodes install
        // beside the still-running downloads.
        _setSetupLight(3, "active", "Installing custom nodes...");
    } else if (/custom nodes installed/i.test(stage)) {
        _setSetupLight(3, "done", "Custom nodes installed");
    } else if (/preparing pod|downloading comfyui/i.test(stage)) {
        // PRE-DOWNLOAD STAGES (user report 2026-09-26: the UI looked stuck
        // before the model download). The pod is installing download tools or
        // fetching ComfyUI itself — show that on the model light so it never
        // reads as frozen while the models have not started yet.
        _setSetupLight(2, "active", /downloading comfyui/i.test(stage) ? "Downloading ComfyUI..." : "Preparing pod...");
    }
    if (/launching comfyui/i.test(stage)) {
        // By this stage the parallel download wait has finished, so the models
        // ARE on disk — this also repairs a missed "Models downloaded" event.
        _setSetupLight(2, "done", "All models downloaded");
        _setSetupLight(4, "active", "Launching ComfyUI...");
    }
    // FAILED MODELS (user request 2026-09-26): the bootstrap SKIPS a failed
    // download and continues, so a plain green would be a lie — surface it.
    if (Array.isArray(data.failed_files) && data.failed_files.length) {
        _setSetupLight(2, "failed", `All models downloaded (${data.failed_files.length} failed)`);
    }

    // SUB-STAGE DETAIL BAR REMOVED (user request 2026-09-26): the bar under the
    // Logs button showed the current sub-step (e.g. "Starting ComfyUI (loading
    // models, up to ~1 min)"). The user found it unnecessary — the two-column
    // tracker's lights now carry the stage information instead.

    // Stall warning banner (user mandate 2026-08-25): warn at ~1 min of zero
    // growth; the backend auto-terminates at 5 minutes to stop billing.
    // SLOW-BOOT (user request 2026-09-24): once the failure threshold has been
    // crossed (window.__slowBootCounted), the SAME yellow banner shows the
    // boot-failure note persistently — even while downloads keep moving — so
    // the counted failure is visible the whole time the pod is starting.
    // BANNER IMMEDIACY (user report 2026-11-28): set the counted flag BEFORE the
    // banner block so the failure banner appears in the SAME tick as the toast.
    // Previously the flag was set AFTER this block, so the banner lagged one
    // boot-progress event behind the bottom-of-screen notification.
    if (window.__slowBootCounted === undefined) window.__slowBootCounted = false;
    if (data.auto_retry) {
        window.__slowBootCounted = false;
        for (const b of document.querySelectorAll(".boot-stall-banner")) b.hidden = true;
        for (const n of document.querySelectorAll(".ah-boot-note")) n.remove();
    }
    if (data.slow_boot) window.__slowBootCounted = true;
    const banner = getProgressEl(".boot-stall-banner");
    const bannerText = getProgressEl(".boot-stall-text");
    if (banner) {
        if (window.__slowBootCounted) {
            const mins = Math.round((data.threshold_s || 180) / 60);
            if (bannerText) bannerText.textContent =
                `⏱ Boot failure counted — ComfyUI was not ready within ${mins} min. The pod is still starting; this failure is saved for the current GPU + cloud pair no matter what happens next.`;
            banner.hidden = false;
        } else if (data.stalled || data.terminating) {
            if (bannerText) bannerText.textContent = data.terminating
                ? "The download made no progress for 5 minutes — the pod was auto-terminated to stop billing."
                : `${(data.current_file || "The download")} has not grown for ${Math.max(1, Math.round(data.stall_minutes || 0))} min (${data.stall_file_percent != null ? data.stall_file_percent : (data.overall_percent || 0)}%)${data.stall_other_steps ? " while the pod installs other parts. This often recovers on its own; the app stops the pod automatically if nothing changes for " : ". The app stops the pod automatically if nothing changes for "}${data.stall_terminate_min || 5} minutes${data.stall_other_steps ? "." : "; you can also terminate it now."}`;
            banner.hidden = false;
        } else {
            banner.hidden = true;
        }
    }

    // STALL POPUP (2026-09-01): when the backend relays a stalled model (with
    // its metadata), show the popup so the user can act on THAT model — replace
    // its URL in the local recipe database, blacklist it, or upload to HF.
    // Popup-only: the download is NOT killed; the pod may still auto-terminate
    // after 5 minutes, but the popup persists because it is about the model.
    // STALL POPUP AUTO-FIRE REMOVED (user request 2026-11-27, report "Model
    // blacklisting"): the slow-download window that flagged a model as stalled
    // is gone, so the popup no longer opens automatically on a slow download.
    // The popup stays reachable for a genuinely broken URL via the dead-URL
    // "Resolve URL" button and the "⚠ Stall actions" reopen button.

    // SLOW-BOOT FAILURE BANNER (user request 2026-09-24): when startup crosses
    // the failure threshold the backend records ONE failure for this GPU+cloud
    // pair (counted no matter what happens next) and relays this event. Show a
    // persistent yellow banner so the user SEES the failure was counted — the
    // pod keeps booting and may still generate.
    if (data.slow_boot) {
        const mins = Math.round((data.threshold_s || 180) / 60);
        log(`BOOT FAILURE counted: ComfyUI was not ready within ${mins} min on ${data.gpu || "the current GPU"} (${data.cloud || ""}). This failure is saved for that GPU + cloud pair no matter what happens next.`, "err");
        toast(`Boot failure counted for ${data.gpu || "GPU"} — not ready within ${mins} min.`, "error");
    }
    // (The counted flag is set ABOVE, before the banner block, so the banner
    // appears immediately — user report 2026-11-28.)

    // Log only on meaningful change so the log stays readable.
    const sig = `${data.stage}|${data.current_file}|${pct}|${(data.failed_files || []).join(",")}`;
    if (sig !== lastBootLogSig) {
        lastBootLogSig = sig;
        log(`Pod setup: ${label}`, data.stalled ? "warn" : "ok");
        if ((data.failed_files || []).length) {
            log(`Download FAILED on the pod: ${(data.failed_files).join(", ")}. The model will be missing — check the assistant panel.`, "err");
        }
    }
}

/* ---------------- Stall popup (model download stalled, 2026-09-01) ----------------
   Shown when the backend relays a stalled model. The popup is about the MODEL
   and its URL in the local recipe database — NOT the pod session. It persists
   even if the pod is later auto-terminated. Each model pops up once per session. */
let shownStallModels = new Set();
let currentStallModel = null;

function showStallPopup(model) {
    if (!model || !model.filename) return;
    if (shownStallModels.has(model.filename)) return;  // once per model per session
    shownStallModels.add(model.filename);
    currentStallModel = model;
    $("stall-model-name").textContent = model.filename;
    $("stall-model-url").textContent = model.url || "—";
    $("stall-model-type").textContent = model.type || "—";
    $("stall-model-size").textContent =
        typeof model.size_mb === "number" && model.size_mb > 0 ? fmtHostMb(model.size_mb) : "unknown";
    $("stall-replace-url").value = "";
    const results = $("stall-search-results");
    results.hidden = true;
    results.innerHTML = "";
    // Reset the in-modal status line (fix 2026-09-21).
    const status = $("stall-status");
    if (status) { status.hidden = true; status.textContent = ""; }
    // Reset the re-host upload progress bar (2026-09-23).
    const prog = $("stall-progress");
    if (prog) { prog.hidden = true; prog.classList.remove("indeterminate"); }
    const fill = $("stall-progress-fill");
    if (fill) fill.style.width = "0%";
    $("stall-overlay").hidden = false;
    // STALL ACTIONS BUTTON (user mandate 2026-09-22): the "⚠ Stall actions"
    // button in the Live Progress panel is hidden by default and is revealed
    // the FIRST time the stall threshold actually triggers. It stays visible
    // afterwards so the user can reopen the popup any time.
    const reopenBtn = $("btn-stall-reopen");
    if (reopenBtn) reopenBtn.hidden = false;
    log(`Stall popup shown for model '${model.filename}' (url=${String(model.url || "").slice(0, 120)}).`, "warn");
    refreshHostingOptions();  // keep the upload-provider dropdown's disabled state current
}

function hideStallPopup() {
    $("stall-overlay").hidden = true;
}

function openStallPopupForModel(model) {
    // DEAD-URL RESOLVE BUTTON (user mandate 2026-09-23): the AI panel's
    // dead-URL warning gets a button that opens the EXISTING stall popup for
    // that model (same resolve flow as a download stall: repair / replace URL /
    // upload to HF / blacklist). Bypasses the once-per-session guard — the
    // user clicked it deliberately.
    if (!model || !model.filename) {
        toast("No model to resolve right now.", "info");
        return;
    }
    currentStallModel = model;
    $("stall-model-name").textContent = model.filename;
    $("stall-model-url").textContent = model.url || "—";
    $("stall-model-type").textContent = model.type || "—";
    $("stall-model-size").textContent =
        typeof model.size_mb === "number" && model.size_mb > 0 ? fmtHostMb(model.size_mb) : "unknown";
    $("stall-replace-url").value = "";
    const results = $("stall-search-results");
    results.hidden = true;
    results.innerHTML = "";
    const status = $("stall-status");
    if (status) { status.hidden = true; status.textContent = ""; }
    resetHostingProgress();  // clear any previous re-host upload bar (2026-09-23)
    $("stall-overlay").hidden = false;
    const reopenBtn = $("btn-stall-reopen");
    if (reopenBtn) reopenBtn.hidden = false;
    log(`Stall popup opened for dead-URL resolve of model '${model.filename}'.`, "warn");
    refreshHostingOptions();
}

function reopenStallPopup() {
    // USER MANDATE (2026-09-21): once the stall popup has been shown and the
    // user acted (or closed it), they can reopen it from the Live Progress
    // panel to do something else (search a new URL, blacklist, upload to HF).
    if (!currentStallModel) {
        toast("No stalled model to act on right now.", "info");
        return;
    }
    $("stall-overlay").hidden = false;
    log(`Stall popup reopened for model '${currentStallModel.filename}'.`, "ok");
    refreshHostingOptions();
}

/* Show a message INSIDE the stall popup (fix 2026-09-21): errors/results from
   the popup's buttons (e.g. Upload to HuggingFace) must be visible in the modal
   itself — the toast renders BELOW the blurred overlay (toast z-index 100 <
   overlay z-index 1000) and was unreadable. Mirrors showImportMessage(). */
function showStallStatus(message, kind = "info") {
    const box = $("stall-status");
    if (!box) return;
    box.hidden = false;
    box.className = `stall-status ${kind}`;
    box.textContent = message;
}

async function onStallTerminate() {
    hideStallPopup();
    await terminatePod();
}

/* RETRY A FAILED POD LAUNCH (report "Retrying failed GPU", 2026-11-27).
   The boot-failure banner's Retry button reuses the EXACT last agent plan and
   settings: it clears the failed-launch state, terminates the failed pod, then
   re-runs the same plan (the failure happens at the launch step, BEFORE any
   generation, so re-running the plan cannot double-generate). Already-queued
   models are de-duplicated by add_model, so queueing is not repeated. */
async function retryFailedLaunch() {
    // Retry acts on the session open NOW, even if another one is opened while it works.
    const sid = window.crdSessionId() || await ownSessionId();
    if (!sid) { toast("No session is open — there is nothing to retry.", "info"); return; }
    // EARLY POD (user request 2026-12-13): the pod the AI started while it was still
    // designing has no plan yet. Retry re-runs that early start instead of a plan.
    if (window.__earlyPodActive) {
        // another session may be open by the time the start is refused: clear the flag of the one that asked
        const clearEarly = () => {
            if (sid === window.crdSessionId()) window.__earlyPodActive = false;
            else if (_bags[sid]) _bags[sid].flags.__earlyPodActive = false;
        };
        window.__slowBootCounted = false;
        for (const b of document.querySelectorAll(".boot-stall-banner")) b.hidden = true;
        log("[Dashboard] Retry requested for the AI's early-started pod — terminating the failed pod and starting the race again.", "warn");
        const prefs = {
            user_gpu_id: $("gpu-select") ? $("gpu-select").value || "" : "",
            use_baked_image: $("use-baked-image") ? $("use-baked-image").checked : false,
            strict_gpu: $("strict-gpu") ? $("strict-gpu").checked : false };
        try { await terminatePod(sid); } catch (err) { log(`[Dashboard] Retry: terminate failed (continuing): ${err?.message || err}`, "warn"); }
        try {
            const res = await api("/api/pod/early-start", { method: "POST", body: JSON.stringify({ session_id: sid, launch_prefs: prefs }) });
            if (res && res.ok) {
                toast("Starting the GPU race again…", "info");
                log(`[Dashboard] Retry: early pod start re-run — ${res.result}`, "ok");
            } else {
                clearEarly();
                toast(`Could not restart the pod: ${(res && res.result) || "unknown reason"}`, "error");
                log(`[Dashboard] Retry: early pod start did not start a pod — ${(res && res.result) || "unknown reason"}`, "err");
            }
        } catch (err) {
            clearEarly();
            toast(`Retry failed: ${err?.message || err}`, "error");
            log(`[Dashboard] Retry FAILED: ${err?.message || err}`, "err");
        }
        return;
    }
    const last = (window.__lastAgentRunBySession || {})[sid];
    if (!last || !Array.isArray(last.plan) || !last.plan.length) {
        toast("There is no agent plan to retry.", "info");
        return;
    }
    window.__slowBootCounted = false;
    for (const b of document.querySelectorAll(".boot-stall-banner")) b.hidden = true;
    // CLEAN UP THE FAILED ATTEMPT (user report 2026-11-28, "Retry failed GPU"):
    // the previous attempt's jobs stayed queued, so the re-run double-enqueued
    // them and the stale ones failed. Clear the old queue AND clear the panel's
    // stale generation cards so the fresh launch starts with a clean panel
    // (user re-test 2026-11-28: freezing the old card left it sitting beside the
    // new one, so the old "Generation Ended" cards were never removed).
    // The redesigned Outputs panel drops the dead attempt's entries and keeps ONE plan entry (see ah_create.js onPlanRetry).
    try { window.dispatchEvent(new CustomEvent("ah-plan-retry", { detail: { phase: "start" } })); } catch (e) { /* panel not loaded */ }
    try {
        await api(withSid("/api/queue/cancel-all", sid), { method: "POST" });
        await api(withSid("/api/queue/clear", sid), { method: "POST" });
        log("[Dashboard] Retry: cleared the failed attempt's queued jobs before re-running.", "warn");
    } catch (err) {
        log(`[Dashboard] Retry: could not clear the old queue (continuing): ${err?.message || err}`, "warn");
    }
    // PRESERVE THE PLAN CARD (user report 2026-11-30, "Retry button plan"):
    // the re-run executes the STORED plan without re-streaming it, so a wiped
    // panel left the run with NO Proposed Plan card — the run's per-step
    // action cards then had no "Agent actions" section to live in and fell
    // back into the chat box. Lift the SAME card out before the clear and
    // re-home it after, reset to a fresh-looking state.
    // Switched sessions meanwhile: the screen is another session's now, so stop the failed pod and leave it at that.
    if (window.crdSessionId() !== sid) {
        await terminatePod(sid);
        log("[Dashboard] Retry stopped: another session was opened. The failed pod was terminated.", "warn");
        toast("Retry stopped because you switched sessions. The failed pod was stopped — open that session and send the request again.", "error");
        return;
    }
    const preservedCard = window.__lastPlanCard || null;
    const planChat = chatOfElement(preservedCard) || firstChat();
    if (preservedCard && chatOfElement(preservedCard)) preservedCard.remove();
    clearGenerationPanel();
    log("[Dashboard] Retry requested — clearing the failed launch and re-running the same plan.", "warn");
    try { await terminatePod(sid); } catch (err) { log(`[Dashboard] Retry: terminate failed (continuing): ${err?.message || err}`, "warn"); }
    if (preservedCard) {
        // FRESH STATE for the re-run: every per-image mark back to ⏳, the old
        // run's status lines dropped, the old action lines emptied, and the
        // card re-homed in the clean panel inside a fresh gen-block.
        for (const el of preservedCard.querySelectorAll(".plan-image")) {
            el._statusFinal = false;
            if (el._statusEl) {
                el._statusEl.textContent = "⏳";
                el._statusEl.classList.remove("plan-image-status-ok", "plan-image-status-fail");
            }
        }
        preservedCard._imageResolved = 0;
        preservedCard._imageFailCount = 0;
        for (const line of preservedCard.querySelectorAll(".plan-status")) line.remove();
        preservedCard._runLine = null;
        preservedCard._planStatus = makePlanStatusLine("sending", "Retrying the plan");
        preservedCard.appendChild(preservedCard._planStatus);
        const body = preservedCard._agentActionsBody;
        if (body) body.replaceChildren();
        const retryBlock = document.createElement("div");
        retryBlock.className = "gen-block";
        retryBlock.appendChild(preservedCard);
        genHome(planChat).appendChild(retryBlock);
        if (planChat === visibleChat) openGenPanel();
        if (planChat === visibleChat) activeGenBlock = retryBlock; else planChat.genBlock = retryBlock;
        if (window.crdSessionId() === sid) window.__lastPlanCard = preservedCard;
        else if (_bags[sid]) _bags[sid].flags.__lastPlanCard = preservedCard;
        if (planChat === visibleChat) activeAgentActionsBody = preservedCard._agentActionsBody || null;
        window.__agentPlanCards = window.__agentPlanCards || new Map();
        window.__agentPlanCards.delete(preservedCard);
        window.__agentPlanCards.set(preservedCard, { plan: (last && last.plan) || [], card: preservedCard });
        log("[Dashboard] Retry: re-homed the run's Proposed Plan card so the re-run keeps its plan and Agent actions section.", "ok");
    }
    try {
        const res = await api("/api/agent/start", { method: "POST", body: JSON.stringify(last) });
        if (res && res.run_id) {
            tellSessionTag("ah-agent-run", { runId: res.run_id, sid });
            try { window.dispatchEvent(new CustomEvent("ah-plan-retry", { detail: { phase: "started", runId: res.run_id } })); } catch (e) { /* panel not loaded */ }
            if (preservedCard) {
                preservedCard._runId = res.run_id;
                setPlanStatusLine(preservedCard._planStatus, "started", "Agent run started");
                const runLine = makePlanStatusLine("sending", "Plan running...");
                preservedCard._runLine = runLine;
                genHome(planChat).appendChild(runLine);
            }
            toast("Retrying the same plan on a fresh launch…", "info");
            log(`[Dashboard] Retry: re-running the agent plan (run ${res.run_id}).`, "ok");
        } else {
            toast("Retry could not start the plan.", "error");
            log("[Dashboard] Retry: /api/agent/start returned no run id.", "err");
        }
    } catch (err) {
        toast(`Retry failed: ${err?.message || err}`, "error");
        log(`[Dashboard] Retry FAILED: ${err?.message || err}`, "err");
    }
}

async function onStallSearchUrl() {
    if (!currentStallModel) return;
    const btn = $("stall-search-url");
    btn.disabled = true;
    btn.textContent = "Searching…";
    const results = $("stall-search-results");
    results.hidden = false;
    results.innerHTML = '<p class="hint">Searching for a DIFFERENT working download URL…</p>';
    try {
        // FIX (2026-09-23): send the CURRENT stalled URL so the backend can
        // EXCLUDE it — the old search could hand back the same broken link.
        const res = await api("/api/pod/models/search-url", {
            method: "POST",
            body: JSON.stringify({
                filename: currentStallModel.filename,
                type: currentStallModel.type,
                current_url: currentStallModel.url || "",
            }),
        });
        const list = Array.isArray(res.results) ? res.results : [];
        if (!list.length) {
            results.innerHTML = '<p class="hint">No working URL found automatically. Paste one in the Replace URL box above.</p>';
            log(`Stall search found no URL for '${currentStallModel.filename}'.`, "warn");
            return;
        }
        results.innerHTML = "";
        for (const r of list) {
            const card = document.createElement("div");
            card.className = "stall-search-result";
            const url = document.createElement("div");
            url.className = "stall-result-url";
            url.textContent = r.url;
            // Where the candidate came from (civarchive mirror / resolver / AI)
            // and its verified size, so the user can tell mirrors apart.
            const meta = document.createElement("div");
            meta.className = "hint";
            const sizeTxt = r.size_mb ? ` · ${fmtHostMb(r.size_mb)}` : "";
            meta.textContent = `Source: ${r.source || "search"}${sizeTxt}`;
            const use = document.createElement("button");
            use.className = "btn btn-ghost btn-small";
            use.textContent = "Use this URL";
            use.addEventListener("click", () => {
                $("stall-replace-url").value = r.url;
                toast("URL filled — click Replace to save it to the local database.", "info");
            });
            card.appendChild(url);
            card.appendChild(meta);
            card.appendChild(use);
            results.appendChild(card);
        }
        log(`Stall search found ${list.length} candidate URL(s) for '${currentStallModel.filename}'.`, "ok");
    } catch (err) {
        const msg = err?.message || String(err);
        results.innerHTML = `<p class="hint">Search failed: ${msg}</p>`;
        log(`Stall search FAILED for '${currentStallModel.filename}': ${msg}`, "err");
    } finally {
        btn.disabled = false;
        btn.textContent = "Search for new URL with AI";
    }
}

async function onStallReplace() {
    if (!currentStallModel) return;
    const newUrl = $("stall-replace-url").value.trim();
    if (!/^https?:\/\//i.test(newUrl)) {
        showStallStatus("Paste a real http(s) download URL first.", "error");
        return;
    }
    try {
        const res = await api("/api/pod/models/replace", {
            method: "POST",
            body: JSON.stringify({ filename: currentStallModel.filename, new_url: newUrl }),
        });
        if (res && res.ok) {
            showStallStatus("URL replaced in the local database — future pod sessions will use the new link.", "success");
            toast(`URL replaced in the local database — future pod sessions will use the new link.`, "success");
            log(`Stall replace: '${currentStallModel.filename}' URL updated to ${newUrl.slice(0, 120)}.`, "ok");
            hideStallPopup();
        } else {
            showStallStatus(`Replace failed: ${res?.error || "unknown"}`, "error");
        }
    } catch (err) {
        const msg = err?.message || String(err);
        showStallStatus(`Replace failed: ${msg}`, "error");
        log(`Stall replace FAILED for '${currentStallModel.filename}': ${msg}`, "err");
    }
}

/* MODEL BLACKLIST ACTIONS REMOVED (user request 2026-11-27, report "Model
   blacklisting"): the blacklist feature is gone, so the stall popup no longer
   offers "Blacklist this model" / "Override — queue anyway". The URL repair
   actions (search / replace / upload) remain. */

const PROVIDER_LABELS = { zenodo: "Zenodo", r2: "Cloudflare R2", hf: "HuggingFace" };

/* RE-HOST UPLOAD PROGRESS (2026-09-23, user request): the "Upload to" action
   downloads the model to this PC then uploads it to the provider — a multi-GB
   transfer that previously showed NOTHING, so a moving download was
   indistinguishable from a stuck one. The backend broadcasts hosting_progress
   websocket events; this updates the in-popup bar + status line and logs on
   percent change so the Live Progress box shows movement too. */
let lastHostingSig = "";
function fmtHostMb(mb) {
    return mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${Math.round(mb)} MB`;
}
function fmtEta(seconds) {
    if (typeof seconds !== "number" || seconds <= 0 || !isFinite(seconds)) return null;
    if (seconds < 60) return `${Math.round(seconds)}s`;
    if (seconds < 3600) {
        const m = Math.floor(seconds / 60), s = Math.round(seconds % 60);
        return `${m}m ${String(s).padStart(2, "0")}s`;
    }
    const h = Math.floor(seconds / 3600), m = Math.round((seconds % 3600) / 60);
    return `${h}h ${String(m).padStart(2, "0")}m`;
}
function handleHostingProgress(d) {
    const bar = $("stall-progress");
    const fill = $("stall-progress-fill");
    if (!bar || !fill) return;
    bar.hidden = false;
    const pct = typeof d.percent === "number" ? d.percent : null;
    if (pct === null) {
        bar.classList.add("indeterminate");
        fill.style.width = "40%";
    } else {
        bar.classList.remove("indeterminate");
        fill.style.width = `${Math.max(0, Math.min(100, pct))}%`;
    }
    const mb = typeof d.downloaded_mb === "number" ? d.downloaded_mb : null;
    const total = typeof d.total_mb === "number" ? d.total_mb : null;
    const speed = typeof d.speed_mbs === "number" ? d.speed_mbs : null;
    const phase = d.phase || "download";
    const providerLabel = d.provider === "r2" ? "Cloudflare R2" : d.provider === "hf" ? "HuggingFace" : "Zenodo";
    let msg = null;
    if (phase === "download") {
        const eta = fmtEta(d.eta_s);
        msg = `Downloading ${d.filename || "model"}… ` +
            (total ? `${fmtHostMb(mb || 0)} / ${fmtHostMb(total)} (${Math.round(pct || 0)}%)` : `${fmtHostMb(mb || 0)} downloaded`) +
            (speed ? ` at ${speed} MB/s` : "") +
            (eta ? ` — ETA ${eta}` : "");
    } else if (phase === "download_done") {
        msg = `Download complete (${fmtHostMb(mb || 0)}) — uploading to ${providerLabel}…`;
    } else if (phase === "upload") {
        msg = `Uploading to ${providerLabel}… ` +
            (total ? `${fmtHostMb(mb || 0)} / ${fmtHostMb(total)}${pct !== null ? ` (${Math.round(pct)}%)` : ""}` : `${fmtHostMb(mb || 0)} sent`);
    } else if (phase === "verifying") {
        msg = "Verifying the uploaded size before publishing…";
    } else if (phase === "publishing") {
        msg = "Publishing — this makes the record permanent…";
    }
    if (msg) showStallStatus(msg, "info");
    const sig = `${phase}:${pct === null ? "x" : Math.round(pct)}`;
    if (sig !== lastHostingSig) {
        lastHostingSig = sig;
        if (msg) log(msg);
    }
}
function resetHostingProgress() {
    lastHostingSig = "";
    const bar = $("stall-progress");
    if (bar) { bar.hidden = true; bar.classList.remove("indeterminate"); }
    const fill = $("stall-progress-fill");
    if (fill) fill.style.width = "0%";
}

async function onStallUploadProvider() {
    if (!currentStallModel) return;
    const provider = ($("stall-upload-provider")?.value || "zenodo").trim();
    const label = PROVIDER_LABELS[provider] || provider;
    const btn = $("stall-upload-hf");
    btn.disabled = true;
    resetHostingProgress();
    showStallStatus(`Downloading the model to a temp file, then uploading to ${label}… (large models take a while)`, "info");
    log(`Stall upload started: '${currentStallModel.filename}' -> ${label}`, "info");
    try {
        const res = await api("/api/pod/models/upload-to-host", {
            method: "POST",
            body: JSON.stringify({
                filename: currentStallModel.filename,
                original_url: currentStallModel.url,
                provider,
            }),
        });
        if (!res || !res.ok) {
            throw new Error(res?.error || "upload failed");
        }
        const hostedUrl = res.url;
        if (res.warning) {
            showStallStatus(`Uploaded, but: ${res.warning}`, "error");
        }
        // Replace the local database URL with the hosted mirror so future pods
        // download from a stable source.
        const rep = await api("/api/pod/models/replace", {
            method: "POST",
            body: JSON.stringify({ filename: currentStallModel.filename, new_url: hostedUrl }),
        });
        if (rep && rep.ok) {
            showStallStatus(`Model uploaded to ${label}. URL replaced — future pods use the new link.`, "success");
            toast(`Model uploaded to ${label}. URL replaced — future pods use the new link.`, "success");
            log(`Stall upload: '${currentStallModel.filename}' -> ${label}: ${hostedUrl}`, "ok");
            hideStallPopup();
        } else {
            showStallStatus(`Uploaded, but replacing the URL failed: ${rep?.error || "unknown"}`, "error");
        }
    } catch (err) {
        const msg = err?.message || String(err);
        // The error must be readable INSIDE the popup (2026-09-21 fix).
        showStallStatus(`${label} upload failed: ${msg}`, "error");
        log(`Stall upload FAILED for '${currentStallModel.filename}' -> ${label}: ${msg}`, "err");
    } finally {
        btn.disabled = false;
        btn.textContent = "Upload";
    }
}

// Refresh the provider dropdown's disabled options from /api/hosting/status —
// a provider whose keys are missing is disabled with a short hint.
async function refreshHostingOptions() {
    const sel = $("stall-upload-provider");
    if (!sel) return;
    try {
        const res = await api("/api/hosting/status");
        const providers = res?.providers || {};
        for (const opt of sel.options) {
            const info = providers[opt.value];
            if (!info) continue;
            opt.disabled = !info.configured;
            if (!info.configured && info.hint) {
                opt.textContent = `${PROVIDER_LABELS[opt.value] || opt.value} — ${info.hint}`;
            } else {
                opt.textContent = `${PROVIDER_LABELS[opt.value] || opt.value}`
                    + (opt.value === "zenodo" ? " (50 GB per file, permanent)" : opt.value === "r2" ? " (fast, 10 GB free total)" : "");
            }
        }
        // Prefer the first CONFIGURED provider; default to zenodo otherwise.
        const firstOk = Array.from(sel.options).find((o) => !o.disabled);
        if (firstOk) sel.value = firstOk.value;
    } catch (err) {
        log(`Hosting status check failed: ${err?.message || String(err)}`, "warn");
    }
}

function applyVscodeAgentMode(enabled) {
    const on = !!enabled;
    document.body.classList.toggle("vscode-agent-mode", on);
    const banner = $("vscode-agent-banner");
    if (banner) {
        banner.hidden = !on;
        banner.style.display = on ? "flex" : "none";
    }
    const chk = $("toggle-use-vscode-agent");
    if (chk) chk.checked = on;
    if (typeof renderQueuePanel === "function") renderQueuePanel();
}

// Newest running "job_progress" snapshot, by ComfyUI prompt id (and the latest one, for events without an id).
const jobProgressByPrompt = {};
let lastJobProgress = null;
function _jobProgressLight(p) {
    if (p.step != null && p.steps) {
        const pass = p.passes > 1 ? `pass ${p.pass} of ${p.passes}, ` : "";
        return { text: `Generating — ${pass}${p.step} of ${p.steps} steps done`, pct: Math.round(100 * p.step / p.steps) };
    }
    const stage = p.stages && p.stages[p.stage];
    return stage ? { text: `Generating — ${stage.label.toLowerCase()}`, pct: Math.round(p.pct || 0) } : null;
}

function handleProgressEvent(event) {
    // AFTER HOURS Create page (2026-12-18): re-broadcast every live status / progress / download
    // payload so the Outputs pod card shows the SAME real data this card does, without scraping DOM.
    try { window.dispatchEvent(new CustomEvent("ah-progress-event", { detail: event })); } catch (e) { /* never block progress */ }
    if (event.type !== "queue_updated" && window.crdIsForeign(event)) {
        // the stall window and the live picture belong to the open session only
        if (event.type === "hosting_progress" || event.type === "preview") return;
        asSession(window.crdEventSession(event), () => applyProgressEvent(event));
        return;
    }
    applyProgressEvent(event);
}

const _pendingAutoFix = new Map();  // sessionId -> error still to be sent to ITS assistant

/* Send a kept auto-fix once its session's chat is on screen and idle; __assistantError applies the usual conditions. */
function _flushAutoFix() {
    const sid = window.crdSessionId();
    if (!sid || !_pendingAutoFix.has(sid) || !window.__assistantError) return;
    if (!visibleChat || visibleChat.sid !== sid || !visibleChat.loaded || activeChatRuns.has(sid)) return;
    const msg = _pendingAutoFix.get(sid);
    _pendingAutoFix.delete(sid);
    const input = $("assistant-input");
    const draft = input ? input.value : "";
    window.__assistantError(msg);
    if (draft) input.value = draft;   // what the user had typed stays
}

/* A background session's job failed: its red line goes to its own chat; the auto-message waits until it is opened. */
function _noteBackgroundFailure(data) {
    const msg = String(data.error || "unknown error");
    if (/pod was terminated|terminated by user|cancelled|rejected the result request/i.test(msg)) return;
    if (window.__manualPodStopAt && (Date.now() - window.__manualPodStopAt) < 30000) return;
    const cc = chatForJob(data);
    const line = document.createElement("div");
    line.className = "msg msg-err";
    line.textContent = `⚠ Generation failed: ${msg}. Ask the assistant to fix it (e.g. add a model) and retry.`;
    cc.box.appendChild(line);
    noteHiddenChange(cc);
    _pendingAutoFix.set(cc.sid, msg);
}

function applyProgressEvent(event) {
    const { type, data } = event;
    if (type === "progress") {
        // ComfyUI sends "value"/"max"; older field names kept as fallback.
        const step = data.step ?? data.value ?? 0;
        const max = data.max_step ?? data.max ?? 0;
        let pct = max ? Math.round(100 * step / max) : 0;
        // The app's own job progress knows which counts are sampler steps (a video save also counts 1..124);
        // the raw numbers are only the fallback.
        const snap = data.prompt_id ? jobProgressByPrompt[data.prompt_id] : lastJobProgress;
        const known = snap ? _jobProgressLight(snap) : null;
        if (known) pct = known.pct;
        const words = known ? known.text : `Generating — step ${step} of ${max}`;
        // RIGHT column: the "Generating — step X of Y" light + its step bar
        // (user request 2026-09-26 — these are the SAMPLER steps).
        _setJobLight(2, "active", words);
        const root = activeProgressCard && activeProgressCard.root;
        const fillEl = root ? root.querySelector(".job-step-fill") : null;
        if (fillEl) fillEl.style.width = `${pct}%`;
        // LOG ON CHANGE (fix 2026-09-20): the Live Progress log box must show
        // the generation steps, not just the bar — the user had no way to tell
        // if the pod was actually working. Log only when the step number
        // changes so the log stays readable.
        if (words !== lastProgressStep) {
            lastProgressStep = words;
            log(`${words}${max ? ` (${pct}%)` : ""}`);
        }
    } else if (type === "job_progress") {
        const snap = data.progress;
        if (!snap || snap.state !== "running") {
            delete jobProgressByPrompt[data.prompt_id];
            lastJobProgress = null;
            return;
        }
        lastJobProgress = jobProgressByPrompt[data.prompt_id] = snap;
        // sampling only: the other stages are named when ComfyUI reports, so a finished light is never reopened
        if (snap.step != null && snap.steps) {
            const known = _jobProgressLight(snap);
            _setJobLight(2, "active", known.text);
            const fillEl = activeProgressCard && activeProgressCard.root && activeProgressCard.root.querySelector(".job-step-fill");
            if (fillEl) fillEl.style.width = `${known.pct}%`;
        }
    } else if (type === "preview") {
        _onLivePreviewEvent(data || {});
    } else if (type === "still_gate") {
        // SCENE STILL GATE (user decision 2026-11-24): after a multi-scene
        // film's stills render, the app pauses up to 30 s for approval before
        // the first scene's video spend. Non-blocking glassmorphic banner.
        const _sgroup = (data && data.group) || "";
        const _ensureStillBanner = () => {
            let b = $("still-gate-banner");
            if (!b) {
                b = document.createElement("div");
                b.id = "still-gate-banner";
                b.className = "still-gate-banner";
                b.hidden = true;
                b.style.display = "none";
                b.innerHTML =
                    '<span class="still-gate-text">Scene stills ready</span>' +
                    '<button type="button" class="still-gate-approve">Approve &amp; Render Video</button>' +
                    '<button type="button" class="still-gate-dismiss">Dismiss</button>';
                document.body.appendChild(b);
            }
            return b;
        };
        const _hideStillBanner = () => {
            if (window._stillGateTimer) { clearInterval(window._stillGateTimer); window._stillGateTimer = null; }
            const b = $("still-gate-banner");
            if (b) { b.hidden = true; b.style.display = "none"; }
        };
        if (_sgroup && data.state === "waiting") {
            let _rem = Math.max(1, Number((data && data.auto_in_s) || 30));
            log(`Scene stills ready (group '${_sgroup}') - approving automatically in ${_rem} s. Approve now to start the video immediately.`);
            const b = _ensureStillBanner();
            const txt = b.querySelector(".still-gate-text");
            const appBtn = b.querySelector(".still-gate-approve");
            const disBtn = b.querySelector(".still-gate-dismiss");
            if (txt) txt.textContent = `Scene stills ready — auto-approving in ${_rem}s`;
            if (window._stillGateTimer) clearInterval(window._stillGateTimer);
            window._stillGateTimer = setInterval(() => {
                _rem -= 1;
                if (_rem <= 0) { _hideStillBanner(); return; }
                if (txt) txt.textContent = `Scene stills ready — auto-approving in ${_rem}s`;
            }, 1000);
            if (appBtn) {
                appBtn.onclick = () => {
                    _hideStillBanner();
                    fetch("/api/video/still-approve", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ group: _sgroup }),
                    }).catch((err) => log(`Could not approve the scene stills: ${err?.message || String(err)}`, "err"));
                };
            }
            if (disBtn) disBtn.onclick = _hideStillBanner;
            b.hidden = false;
            b.style.display = "flex";
        } else if (_sgroup && data.state === "approved") {
            _hideStillBanner();
            log(`Scene stills ${data.reason === "user" ? "approved" : "auto-approved"} (group '${_sgroup}') - rendering the scene video(s) now.`, "ok");
        }
    } else if (type === "scene_film") {
        // SCENE FILM (user decision 2026-11-24): all scenes are done and joined
        // into ONE film with hard cuts.
        // UPDATE THE PANEL ON THE SPOT (user mandate 2026-12-25): clear ALL
        // other stills, intermediate clips, and prior outputs from #chat-gen-list
        // (and #assistant-messages if narrow window) so ONLY the final video
        // (data.file) remains shown in the Outputs / Current Generations panel.
        // Leave the main Gallery tab untouched.
        const _sfile = (data && data.file) || "";
        const _sbase = _sfile ? String(_sfile).replace(/\\/g, "/").split("/").pop() : "";
        keepOnlyInlineImageCard(_sbase, chatForJob(data));
        if (viewActive("gallery")) refreshGallery();
        if (_sfile) {
            log(`Scene film ready: ${_sfile}`, "ok");
            toast("Scene film ready — the individual clips were joined into one video.", "success");
        }
    } else if (type === "boot_stage") {
        setBootStage(data.stage || 0, data.status || "done", data.label);
        log(`Boot progress — stage ${data.stage}: ${data.label}`, data.status === "failed" ? "err" : "ok");
        // BILLING-START TIMER RESET (user report 2026-11-28, "Time in Generation
        // card"): stage 2 is "Pod is running (billing active)" — the exact moment
        // billing starts. Reset the active card's timer so it then counts the
        // REAL billed uptime instead of including the boot wait.
        if (data.stage === 2 && data.status !== "failed" && activeProgressCard) {
            activeProgressCard.startedAt = Date.now();
            log("[Dashboard] Billing started — the generation card timer reset to track the actual billed time.", "ok");
        }
        // GPU RACE RESULT (user report 2026-11-27, "GPU race table"): the race
        // outcome (winner + why each loser lost) is relayed right after the race.
        // The requested-list table was REMOVED (user report 2026-11-28, "Duplicate
        // GPU Race tables"): the results table already carries GPU/VRAM/cloud/$.
        if (Array.isArray(data.race_results) && data.race_results.length) {
            logRaceResultsTable(data.race_results);
        }
    } else if (type === "pod_launch_started") {
        // UI MERGE (user mandate 2026-09-24, Mods_to_make.md "Now" line 3): an
        // AI-agent pod launch has no button press, so the backend tells us to
        // run the SAME reset the Launch Pod button does.
        // UI refinement (2026-09-26): a NEW generation gets its OWN progress
        // card, inserted INLINE below that generation's plan card. Freeze any
        // still-active card first (a re-launch) so it stays as a record.
        if (activeProgressCard) freezeProgressCard("ended");
        // STALE GPU CLEAR (user report 2026-11-28, "GPU in Generation card"):
        // the fresh card was seeded from window.__lastPodStatus, which still
        // held the PREVIOUS pod's gpu_label — at race start the card showed a
        // GPU name/stats that were NOT selected for this run. Clear it; the
        // card shows only the static time/cost line until THIS pod is chosen.
        window.__lastPodStatus = { status: "creating" };
        // EARLY POD START (user request 2026-12-13): the AI started the pod before
        // any plan exists, so the card is not anchored under a (stale) plan card
        // and is not tied to a run.
        const _earlyStart = data && data.source === "ai-early";
        window.__earlyPodActive = _earlyStart;
        // which session launched it: its own id, else the one replying (early start), the plan's run, or the one on screen
        const src0 = String((data && data.source) || "");
        window.__podLaunchSid = (data && data.session_id)
            || (_earlyStart && activeChatRuns.size === 1 ? activeChatRuns.keys().next().value : "")
            || (src0.startsWith("ai") ? window.__lastAgentRunSid : "") || currentChatSessionId();
        const launchChat = chatForEvent({ session_id: window.__podLaunchSid }, "pod launch");
        const anchor = !_earlyStart && chatOfElement(window.__lastPlanCard) === launchChat ? window.__lastPlanCard : null;
        createProgressCard(anchor, launchChat);
        // Scope the card to its run so it only tracks ITS OWN jobs.
        if (activeProgressCard) {
            activeProgressCard.runId = _earlyStart ? "" : ((window.__lastPlanCard && window.__lastPlanCard._runId) || "");
        }
        resetBootStages();
        // POD ALREADY RUNNING (user request 2026-09-26): if the card first
        // appears with a pod already up, snap the LEFT column to all green.
        const st = state.podStatus || {};
        if (st.status === "running" && st.comfy_ready) _snapSetupGreen();
        const src = (data && data.source) || "app";
        log(`Pod launch started (${src === "ai-agent" ? "AI agent" : src}) — the setup column now tracks it (template → pod running → ComfyUI online → models downloaded).`, "ok");
    } else if (type === "boot_progress") {
        handleBootProgress(data || {});
    } else if (type === "hosting_progress") {
        // RE-HOST UPLOAD PROGRESS (2026-09-23): live download/upload percent
        // for the stall popup's "Upload to" action — see handleHostingProgress.
        handleHostingProgress(data || {});
    } else if (type === "live_download") {
        // LIVE-DOWNLOAD PROGRESS (fix 2026-09-01, seen live 08:20 run): a model
        // added to a RUNNING pod downloads in the background. Show its progress
        // in the log and fire the stall popup when a live download stalls —
        // previously a stalled live download was INVISIBLE (the generate hung
        // silently for 5+ minutes with no popup).
        // LEFT-COLUMN BAR (user decision 2026-10-01): the SAME download bar the
        // pod-boot path uses now also shows a RE-download on a reused pod, so a
        // job waiting on models is never a silent multi-minute stare.
        const d = data || {};
        const active = Array.isArray(d.active) ? d.active : [];
        const done = Array.isArray(d.done) ? d.done : [];
        const failed = Array.isArray(d.failed) ? d.failed : [];
        if (active.length) {
            for (const a of active) {
                const pct = a.total_mb ? Math.round(100 * (a.downloaded_mb || 0) / a.total_mb) : 0;
                log(`Live download: ${a.name} — ${a.downloaded_mb || 0}/${a.total_mb || "?"} MB (${pct}%) at ${a.speed_mbs || 0} MB/s${a.stalled ? " — STALLED" : ""}`, a.stalled ? "warn" : "ok");
            }
        }
        if (done.length) log(`Live download complete: ${done.map((x) => x.name).join(", ")}`, "ok");
        if (failed.length) log(`Live download FAILED: ${failed.map((x) => x.name).join(", ")}`, "err");
        // STALL POPUP AUTO-FIRE REMOVED (user request 2026-11-27): the
        // slow-download window is gone; no per-model stall popup fires here.
        // Drive the LEFT setup column's model light + bar from the live data.
        if (active.length || done.length || failed.length) {
            ensureActiveProgressCardForSetup();
            const root = activeProgressCard && activeProgressCard.root;
            if (root) {
                const totalN = active.length + done.length;
                const doneN = done.length;
                if (active.length) {
                    _setSetupLight(2, "active", "Downloading models...");
                    // Overall percent across the active files (weighted by size
                    // when known, else a plain average).
                    let dlSum = 0, totSum = 0;
                    for (const a of active) {
                        dlSum += Number(a.downloaded_mb) || 0;
                        totSum += Number(a.total_mb) || 0;
                    }
                    const pct = totSum > 0 ? Math.round(100 * dlSum / totSum) : 0;
                    const fill = root.querySelector(".setup-dl-fill");
                    if (fill) fill.style.width = `${pct}%`;
                    const count = root.querySelector(".setup-dl-count");
                    if (count) count.textContent = totalN ? `${doneN} of ${totalN} models` : "";
                    const detail = root.querySelector(".setup-dl-detail");
                    if (detail) {
                        const a = active[0];
                        const fmt = (mb) => (mb >= 1024 ? `${(mb / 1024).toFixed(2)} GB` : `${Math.round(mb)} MB`);
                        const bits = [];
                        if (a.total_mb) bits.push(`${fmt(a.downloaded_mb || 0)} / ${fmt(a.total_mb)}`);
                        if (a.speed_mbs) bits.push(`${Math.round(a.speed_mbs)} MB/s`);
                        detail.replaceChildren();
                        const n = document.createElement("div");
                        n.className = "setup-dl-name";
                        n.textContent = `Downloading ${a.name}`;
                        detail.appendChild(n);
                        if (bits.length) {
                            const m = document.createElement("div");
                            m.className = "setup-dl-meta";
                            m.textContent = bits.join(" · ");
                            detail.appendChild(m);
                        }
                    }
                } else {
                    // Nothing active — the re-download finished (or failed).
                    _setSetupLight(2, failed.length ? "failed" : "done",
                        failed.length ? `All models downloaded (${failed.length} failed)` : "All models downloaded");
                    const fill = root.querySelector(".setup-dl-fill");
                    if (fill) fill.style.width = "100%";
                    const count = root.querySelector(".setup-dl-count");
                    if (count) count.textContent = totalN ? `${doneN} of ${totalN} models` : "";
                    const detail = root.querySelector(".setup-dl-detail");
                    if (detail) detail.textContent = "";
                }
            }
        }
    } else if (type === "vram_warning") {
        // VRAM PRE-FLIGHT WARNING (user decision 2026-10-01): a queued job on a
        // reused pod needs more VRAM than the running GPU has. Warn loudly; the
        // app NEVER kills anything for this (the stall-threshold rule owns every
        // early kill).
        const d = data || {};
        const msg = `This job needs ~${d.needed_gb || "?"} GB of VRAM but the running GPU (${d.gpu_label || "?"}) has only ${d.gpu_vram_gb || "?"} GB — it may run out of memory or slow down. Nothing was stopped; trim the model set or relaunch on a bigger GPU.`;
        log(`VRAM warning: ${msg}`, "warn");
        toast(msg, "warn");
    } else if (type === "executing" && data.node) {
        // RIGHT column: the node indicator under the workflow-accepted light.
        // Show BOTH the id and the class name (user request 2026-09-26).
        const cls = data.node_class ? ` (${data.node_class})` : "";
        _setNodeIndicator(1, `Running node ${data.node}${cls}`);
        log(`Running node ${data.node}${cls}...`);
    } else if (type === "executing" && data.node === null) {
        // All nodes finished — the generation light goes green.
        _setJobLight(2, "done", "Generated — all steps complete");
        _setNodeIndicator(1, "");
        _setNodeIndicator(2, "");
    } else if (type === "pod_ready") {
        if (data.ready) {
            _snapSetupGreen();
            log("ComfyUI is ready on the pod.", "ok");
            // POD-READY TOAST REMOVED (user request 2026-09-26): the green
            // "Pod is ready — you can generate now." notification at the bottom
            // is gone; the setup column's green lights already show readiness.
            // Wake any plan executor waiting for the pod (user report 2026-08-25:
            // it caused a long pause after "ready" because of the 10s poll gap).
            if (window.__resolvePodReady) window.__resolvePodReady(true, window.crdEventSession(event));
        } else {
            _setSetupLight(4, "failed", "ComfyUI did not respond in time");
            log("Pod started but ComfyUI did not become ready in time.", "err");
            toast("Pod started, but ComfyUI did not respond in time.", "error");
        }
    } else if (type === "generation_done") {
        if (data && data.source === "nano_banana") {
            _handleNanoBananaDone(data);
            log(`Nano Banana finished: ${(data.files || []).length} file(s) saved.`, "ok");
            if (viewActive("gallery")) refreshGallery();
            pollStatus();
            return;
        }
        if (!_asSid) state.generating = false;
        // SAFETY NET (user report 2026-09-26): the "Generated — all steps
        // complete" light could stay yellow if the final executing event was
        // missed — mark it done here too.
        _setJobLight(2, "done", "Generated — all steps complete");
        // RIGHT column: download complete, then search the queue (user request).
        _setJobLight(3, "done", "Download complete");
        _setJobLight(4, "active", "Searching queue for remaining jobs...");
        // FREEZE only when no more jobs remain for this card's run (the right
        // column RESETS per job, so the card stays live while work remains).
        if (!_hasPendingJobsForActiveCard(data.prompt_id)) {
            _setJobLight(4, "done", "Queue exhausted. All generations complete.");
            freezeProgressCard("done");
        }
        const resultChat = chatForJob(data);
        _markNextPlanImage(true, data && data.nb_plan_index, resultChat.sid);
        log(`Generation finished: ${data.files.length} file(s) downloaded.`, "ok");
        // INLINE IMAGE RESULTS (UI overhaul 2026-09-26; SPEED 2026-11-24): the
        // finished image is appended to the conversation card FIRST, then the
        // gallery is refreshed. The old order ran refreshGallery() (a full
        // rescan of ~1300 outputs + favorites + experiments) before the card,
        // so the image sat downloaded-but-invisible for several seconds. The
        // card uses the already-saved file URL and needs no gallery data.
        // IMAGE NAME (user report 2026-11-30): the job's post_title rides the
        // done event so the result card names the image like the plan does.
        appendInlineImageCards(data.files, data.experiment_image_ids, data.post_title, data.nb_batch_id, data.nb_plan_index, resultChat);
        // REFRESH THE GALLERY ONLY WHEN IT IS ON SCREEN (user decision 2026-11-25,
        // report "Image display issues pt 2"): a background refresh made the app
        // scan ~1500 files for nothing while the user was on the homepage, and
        // that scan froze every other request. The gallery reloads itself when
        // the user opens it (see switchView). The viewer's Details cache is
        // cleared so the NEW image's recipe is fetched on demand.
        // (The viewer's per-picture details cache is NOT cleared: each picture's
        // details are fetched on demand by name, and a new picture simply has no
        // entry yet.)
        if (viewActive("gallery")) refreshGallery();
        pollStatus();
        // VIEWER FOCUS GUARD (user mandate 2026-09-24, Mods_to_make.md line 5):
        // when an image generates while the viewer is ALREADY open (e.g. the
        // user is typing feedback for the previous image), the new image must
        // NOT steal the view or reset the in-progress feedback — it lands
        // silently in the gallery for the user to open when ready.
        const viewerBusy = !$("viewer-overlay").hidden;
        if (viewerBusy) {
            log("Another image finished generating while the viewer is open — added to the gallery quietly (viewer not disturbed).", "ok");
            toast("Another image finished — it is in the gallery. The viewer was left untouched.", "success");
        } else {
            toast(`Done — ${data.files.length} file(s) saved to your outputs folder.`, "success");
            // AUTO-OPEN REMOVED (user request 2026-09-26): the finished image now
            // shows INLINE in the conversation only — it no longer pops the
            // viewer/feedback form open on its own.
        }
    } else if (type === "generation_error") {
        if (!_asSid) state.generating = false;
        // Mark the current job's active light failed (red) — user request.
        _markActiveJobFailed();
        _markNextPlanImage(false, undefined, chatForJob(data).sid);
        freezeProgressCard("failed");
        log(`Generation failed: ${data.error}`, "err");
        toast(`Generation failed: ${data.error}`, "error");
        pollStatus();
        // Surface the error to the assistant panel so the agent can propose a
        // fix (e.g. add a model) instead of the plan silently stopping.
        if (_asSid) _noteBackgroundFailure(data);
        else if (window.__assistantError) window.__assistantError(String(data.error || "unknown error"));
    } else if (type === "nano_banana_job_done") {
        _logFlashDiag("ws.nano_banana_job_done", `job_id=${(data && data.job_id) || "?"}`);
        _handleNanoBananaDone(data || {});
        log(`Nano Banana finished: ${((data && data.files) || []).length} file(s) saved.`, "ok");
        if (viewActive("gallery")) refreshGallery();
        pollStatus();
    } else if (type === "nano_banana_job_failed") {
        _logFlashDiag("ws.nano_banana_job_failed", `job_id=${(data && data.job_id) || "?"}`);
        const failChat = chatForJob(data);
        _markNextPlanImage(false, data && data.nb_plan_index, failChat.sid);
        const panelList = $("chat-gen-list");
        const box = genBoxOf(failChat);
        if (box) {
            if (panelList && (box === panelList || panelList.contains(box))) openGenPanel();
            const row = document.createElement("div");
            row.className = "msg-image-row";
            const card = document.createElement("div");
            card.className = "msg msg-image msg-image-fadein";
            card.style.padding = "12px 14px";
            card.style.borderColor = "rgba(255, 90, 90, 0.45)";
            card.style.background = "rgba(60, 18, 22, 0.65)";

            const titleEl = document.createElement("div");
            titleEl.style.fontWeight = "600";
            titleEl.style.fontSize = "13px";
            titleEl.style.color = "#ff8a8a";
            titleEl.style.marginBottom = "4px";
            const hasIdx = data && data.nb_plan_index !== undefined && data.nb_plan_index !== null;
            titleEl.textContent = hasIdx
                ? `Nano Banana — Failed (#${Number(data.nb_plan_index) + 1})`
                : "Nano Banana — Failed";

            const errEl = document.createElement("div");
            errEl.style.fontSize = "12px";
            errEl.style.color = "var(--text, #eaeaea)";
            errEl.style.marginBottom = "6px";
            errEl.textContent = String((data && data.error) || "Nano Banana job failed");

            card.appendChild(titleEl);
            card.appendChild(errEl);

            const promptText = String((data && data.prompt) || "").trim();
            if (promptText) {
                const promptEl = document.createElement("div");
                promptEl.style.fontSize = "11px";
                promptEl.style.color = "var(--muted, #9aa0a6)";
                promptEl.textContent = promptText.length > 140 ? `${promptText.slice(0, 137)}...` : promptText;
                card.appendChild(promptEl);
            }

            row.appendChild(card);
            if (data && data.nb_batch_id && hasIdx) {
                const batchKey = String(data.nb_batch_id);
                const orderNum = Number(data.nb_plan_index);
                row.dataset.nbBatch = batchKey;
                row.dataset.nbOrder = String(data.nb_plan_index);
                let insertBeforeEl = null;
                for (const sibling of box.children) {
                    if (sibling.dataset && sibling.dataset.nbBatch === batchKey) {
                        if (Number(sibling.dataset.nbOrder) > orderNum) {
                            insertBeforeEl = sibling;
                            break;
                        }
                    }
                }
                if (insertBeforeEl) {
                    box.insertBefore(row, insertBeforeEl);
                } else {
                    box.appendChild(row);
                }
            } else {
                box.appendChild(row);
            }
            noteHiddenChange(failChat);
            scrollGenPanelToBottom(box, panelList);
        }
        log(`Nano Banana job failed: ${(data && data.error) || "unknown error"}`, "err");
        toast(`Nano Banana failed: ${(data && data.error) || "unknown error"}`, "error");
    } else if (type === "queue_updated") {
        // GENERATION QUEUE (user mandate 2026-09-21): the worker broadcasts the
        // full job list on every change — re-render the panel.
        window.crdAllJobs = Array.isArray(data && data.jobs) ? data.jobs : [];
        state.queue = openJobs();
        renderQueuePanel();
        // RIGHT column: reset + light "Submitting workflow..." for a new job.
        _trackQueueForActiveCard();
        // and on the cards of the sessions in the background
        const open = window.crdSessionId();
        if (open) {
            const busy = window.crdAllJobs.filter((j) => j.status === "generating" && j.session_id && j.session_id !== open);
            for (const sid of new Set(busy.map((j) => j.session_id))) asSession(sid, _trackQueueForActiveCard);
        }
    } else if (type === "queue_drained") {
        // The queue is empty — the pod may auto-stop (AI-started pods).
        // The list sent with it is that ONE session's jobs.
        const drained = (data && data.session_id) || "";
        const jobs = Array.isArray(data && data.jobs) ? data.jobs : [];
        window.crdAllJobs = drained
            ? (window.crdAllJobs || []).filter((j) => j && j.session_id !== drained).concat(jobs) : jobs;
        if (!_asSid) state.queue = openJobs();
        renderQueuePanel();
        // RIGHT column: the last light goes green and the card freezes.
        _setJobLight(4, "done", "Queue exhausted. All generations complete.");
        freezeProgressCard("done");
        log("Generation queue drained — all queued images are done.", "ok");
        if (!_asSid) toast("Queue drained — all queued images are done.", "success");
        pollStatus();
    } else if (type === "workflow_accepted") {
        // RIGHT column: ComfyUI accepted the graph (user request 2026-09-26).
        _setJobLight(1, "done", "Workflow accepted");
    } else if (type === "gallery_download_started") {
        // RIGHT column: the image is being fetched to the local gallery.
        _setJobLight(2, "done", "Generated — all steps complete");
        _setJobLight(3, "active", "Downloading to gallery...");
    } else if (type === "execution_success") {
        // ComfyUI finished the graph — the generation light goes green.
        _setJobLight(2, "done", "Generated — all steps complete");
        _setNodeIndicator(1, "");
        _setNodeIndicator(2, "");
    } else if (type === "generation_warning") {
        // IDENTICAL-GRAPH WATCHDOG (user mandate 2026-09-25): the backend warns
        // when an experiment generation's submitted graph is identical to the
        // previous one in the same group (the tested variable did not change).
        // Diagnostics only — nothing is blocked or changed.
        const msg = (data && data.message) || "Generation warning.";
        log(`⚠ ${msg}`, "warn");
        toast(msg, "warn");
    } else if (type === "generation_self_correct") {
        // AI SELF-CORRECT ON GENERATION FAILURE (user mandate 2026-09-22): the
        // queue worker hands a failed generation to the AI, applies its fix, and
        // retries the job. Surface each phase so the user can SEE the AI working
        // instead of the failure just sitting there.
        const phase = (data && data.phase) || "";
        const jobId = (data && data.job_id) || "?";
        if (phase === "asking") {
            log(`[Queue] Job ${jobId} failed — asking the AI to diagnose and fix it...`, "warn");
            toast("Generation failed — the AI is diagnosing and fixing it...", "info");
        } else if (phase === "retrying") {
            const acts = Array.isArray(data && data.actions) ? data.actions.join(", ") : "";
            log(`[Queue] AI applied a fix (${acts || "no actions"}) — retrying job ${jobId}.`, "ok");
            toast("AI applied a fix — retrying the generation.", "success");
        } else if (phase === "gave_up") {
            log(`[Queue] AI could not fix job ${jobId}: ${(data && (data.error || data.reply)) || "no fix"}`, "err");
            toast("The AI could not fix the failed generation — see the log.", "error");
        }
    } else if (type === "agent_run_started") {
        _logFlashDiag("ws.agent_run_started", `run_id=${(data && data.run_id) || "?"}`);
        // Bind the run id to the matching plan card so status updates reach it.
        const runId = data && data.run_id;
        if (runId && window.__agentPlanCards) {
            for (const [card] of window.__agentPlanCards) {
                if (card._runId === runId || (card._runId === undefined && (!data.session_id || card._sid === data.session_id))) {
                    card._runId = runId;
                }
            }
        }
        log(`[Agent] Run ${runId || "?"} started (goal: ${(data && data.goal) || ""}).`, "ok");
    } else if (type === "agent_step_start") {
        const stepIdx = (data && data.step_index) ?? 0;
        const note = (data && data.note) || JSON.stringify((data && data.step && data.step.action) || {});
        if (data && data.step && data.step.action && data.step.action.type === "train_lora") window.__trainSid = chatForEvent(data, type).sid;
        appendAgentLine(`▶ Step ${stepIdx + 1}: ${note}`, "", data);
    } else if (type === "agent_step_done") {
        if (data && data.fix) {
            // SELF-CORRECT VISIBILITY (user request 2026-09-22): a fix step's
            // result is rendered with a wrench marker so the user can SEE the
            // AI diagnosing and fixing a failed step in real time.
            appendAgentLine(`  🔧 AI self-correct fix: ${(data && data.result) || "done"}`, "ok", data);
        } else {
            appendAgentLine(`  ✓ ${(data && data.result) || "done"}`, "", data);
        }
    } else if (type === "agent_step_failed") {
        appendAgentLine(`  ✕ ${(data && data.error) || "failed"}`, "err", data);
        // DEAD-URL RESOLVE BUTTON (user mandate 2026-09-23): when an add_model
        // step fails because its URL is DEAD, offer a button that opens the
        // stall popup for that model (repair / replace URL / upload to HF /
        // blacklist) — the same resolve flow as a download stall.
        const failedAction = (data && data.action) || {};
        const errText = String((data && data.error) || "");
        if (failedAction.type === "add_model" && /DEAD/i.test(errText)) {
            const btn = document.createElement("button");
            btn.className = "btn btn-ghost btn-small";
            btn.style.margin = "4px 0 4px 18px";
            btn.textContent = "🔧 Resolve URL for this model";
            btn.addEventListener("click", () => openStallPopupForModel({
                filename: failedAction.filename || "(unknown model)",
                url: failedAction.url || "",
                type: failedAction.model_type || "",
            }));
            appendAgentLine(`  → The link for '${failedAction.filename || "?"}' is dead. Click to repair/replace it.`, "warn", data);
            const msgBox = chatForEvent(data, type).box;
            if (msgBox) {
                msgBox.appendChild(btn);
                msgBox.scrollTop = msgBox.scrollHeight;
            }
        }
    } else if (type === "agent_self_correct") {
        // SELF-CORRECT VISIBILITY (user request 2026-09-22): show BOTH the
        // "sent to the AI" moment AND the "AI is still processing" state so the
        // user never thinks the app is stuck and closes it mid-fix.
        const phase = (data && data.phase) || "";
        if (phase === "asking") {
            appendAgentLine(`  🔧 Step ${(data && data.step_num) || "?"} failed — asking the AI to fix it (this can take up to a minute)...`, "warn", data);
        } else if (phase === "reply") {
            appendAgentLine(`  🔧 AI diagnosis received — applying the fix...`, "ok", data);
        }
    } else if (type === "url_repair_done") {
        // Background URL repair result (dead model link fixed for FUTURE runs).
        if (data && data.ok) {
            appendAgentLine(`  🔧 Broken URL repaired for '${(data && data.filename) || "?"}' — a working link was found, verified, and saved to the recipe library.`, "ok", data);
            log(`[URLRepair] '${(data && data.filename) || "?"}' repaired — future runs will use the working URL.`, "ok");
        } else {
            appendAgentLine(`  ⚠ Could not find a working URL for '${(data && data.filename) || "?"}' (${(data && data.error) || "unknown reason"}). The model may need a manual link in the Recipe Library.`, "err");
        }
    } else if (type === "agent_approval_needed") {
        handleAgentApproval(data || {});
    } else if (type === "agent_approval_resolved") {
        const fin = window.__agentApprovalFinish && window.__agentApprovalFinish[(data || {}).approval_id];
        if (fin) fin("ok", (data || {}).auto ? "✓ Auto-approved after 30 s — continuing." : "✓ Approved — continuing.");
    } else if (type === "agent_model_queue") {
        // Mirror the agent's SERVER-SIDE model queue into the Pod Control panel.
        // The agent runs add_model / use_recipe / clear_models backend-side, so
        // its queue never touched the DOM rows before (seen live 2026-08-29:
        // the agent queued 5+ models that never appeared in the panel). When
        // the backend broadcasts the current queue, rebuild the rows from it.
        const models = Array.isArray(data && data.models) ? data.models : [];
        log(`[Agent] Model queue updated by the agent (${models.length} queued). Syncing the Pod Control panel.`, "ok");
        const rows = models.map((m) => ({
            type: m.type === "models" ? "checkpoints" : (m.type || "checkpoints"),
            url: m.url || "", filename: m.filename || "", sizeMb: parseFloat(m.size_mb) || 0,
        }));
        const cc = chatForEvent(data, "model queue");
        if (cc === visibleChat) {
            writeModelRows(rows);
        } else {
            // same duplicate rule as addModelRow
            const kept = [];
            for (const m of rows) {
                if (!kept.some((k) => (m.url && m.url.trim() === k.url.trim()) || (m.filename && m.filename.trim() === k.filename.trim()))) kept.push(m);
            }
            sessionForm(cc.sid).models = kept;
        }
    } else if (type === "agent_form_update") {
        // Form-fill bridge: apply the action via the existing applyAction path
        // and report the result back to the loop.
        const action = data && data.action;
        const runId = data && data.run_id;
        if (!action || !runId) return;
        // CURRENT FORM STATE (fix 2026-09-20, seen live 16:37 experiment run):
        // the agent's set_prompt/set_steps/set_seed actions only fill the form —
        // the server's generate step had NO way to know the new values, so every
        // generation reused the workflow's baked-in baseline (4 identical images).
        // Send the full form state with the ack so the server can inject it into
        // the next generate. Read AFTER the action so the new value is captured.
        // The form is the run's OWN session's: the page when it is on screen, else its stored data.
        const sid = chatForEvent(data, "form fill").sid;
        (async () => {
            const ack = (body) => api(`/api/agent/${encodeURIComponent(runId)}/form-result`, {
                method: "POST",
                body: JSON.stringify({ ...body, form_state: formStateOf(sid) }),
            });
            try {
                const applyFn = window.__applyAgentAction || (() => { throw new Error("Assistant panel not ready."); });
                let result = null;
                if (sid !== firstChat().sid) {
                    result = applyFormAction(action, (k, v) => writeStoredField(sessionForm(sid), k, v));
                }
                if (result === null) result = await applyFn({ ...action, _sid: sid });
                await ack({ result: result || "done" });
            } catch (err) {
                await ack({ result: "", error: err?.message || String(err) });
            }
        })();
    } else if (type === "agent_run_done") {
        const runId = data && data.run_id;
        const outcome = (data && data.outcome) || "done";
        let msg = `[Agent] Run ${runId || "?"} finished: ${outcome}.`;
        if (outcome === "done" && data.done_count !== undefined) msg += ` (${data.done_count} step(s) succeeded)`;
        if (data && data.error) msg += ` Error: ${data.error}`;
        appendAgentLine(msg, outcome === "done" ? "ok" : "err", data);
        if (window.__agentPlanCards && runId) {
            for (const [card, meta] of window.__agentPlanCards) {
                if (card._runId === runId) {
                    // PLAN STATUS LINE (user request 2026-09-28): the finished
                    // line renders like the sending/started line (grey, check
                    // mark), separate and AFTER the Agent actions dropdown.
                    if (outcome === "done") {
                        card.appendChild(makePlanStatusLine("finished", "Agent run finished"));
                    } else {
                        card.appendChild(makePlanStatusLine("failed", `Agent run ${outcome}`));
                    }
                    if (card._runLine) {
                        // FINALIZE ONLY WHEN EVERY IMAGE IS DOWNLOADED (user
                        // request 2026-11-29): the agent run can finish before the
                        // last local download lands. "Plan completed successfully"
                        // must wait for ALL plan images to be generated AND
                        // downloaded (each ✅ arrives on its generation_done);
                        // only a FAILED run (or a plan with no images) finalizes
                        // immediately.
                        const _totImgs = card._imageJobs ? card._imageJobs.length : 0;
                        const _resImgs = card._imageResolved || 0;
                        if (outcome !== "done" || _totImgs === 0 || _resImgs >= _totImgs) {
                            setPlanStatusLine(card._runLine, outcome === "done" ? "finished" : "failed",
                                outcome === "done" ? "Plan completed successfully" : "Plan failed");
                        }
                    }
                    window.__agentPlanCards.delete(card);
                }
            }
        }
    } else if (type === "agent_mode_changed") {
        applyVscodeAgentMode(!!(data && data.use_vscode_agent));
    }
}

/* PLAN STATUS LINE (user request 2026-09-28): replaces the green status cards
   with a Thinking-style status line on the plan card background. A "sending"
   line shows green text + a spinner; it is transformed in place into the grey
   "Agent run started" line (check mark) when the run starts; a separate grey
   "Agent run finished" line is appended when the run ends. */
function makePlanStatusLine(kind, text) {
    const el = document.createElement("div");
    el.className = "plan-status " + kind;
    const icon = document.createElement("span");
    icon.className = "plan-status-icon";
    icon.textContent = kind === "sending" ? "" : (kind === "failed" ? "✕" : "✓");
    const label = document.createElement("span");
    label.className = "plan-status-text";
    label.textContent = text;
    el.appendChild(icon);
    el.appendChild(label);
    return el;
}

function setPlanStatusLine(el, kind, text) {
    if (!el) return;
    // MERGED BLOCK (user decision 2026-11-29): the app-plan agent-activity block
    // doubles as the run line — update its label + spinner in place so one block
    // reads "Preparing a plan…" → "Plan running..." → completed/failed.
    const actLabel = el.querySelector(".agent-activity-label");
    if (actLabel) {
        actLabel.textContent = text;
        el.classList.toggle("streaming", kind === "sending");
        el.classList.remove("agent-activity-transient-done");
        let sp = el.querySelector(".agent-activity-spinner");
        if (kind === "sending") {
            if (!sp) {
                sp = document.createElement("span");
                sp.className = "agent-activity-spinner";
                el.appendChild(sp);
            }
        } else if (sp) {
            sp.remove();
        }
        return;
    }
    el.className = "plan-status " + kind;
    const icon = el.querySelector(".plan-status-icon");
    if (icon) icon.textContent = kind === "sending" ? "" : (kind === "failed" ? "✕" : "✓");
    const label = el.querySelector(".plan-status-text");
    if (label) label.textContent = text;
}

/* Agent live-run line appended into the assistant messages pane. */
function appendAgentLine(text, kind = "", data = null) {
    try {
        const cc = data ? chatForEvent(data, "step line") : firstChat();
        const box = cc.box;
        let runBody = null;
        if (data && data.run_id && window.__agentPlanCards) {
            for (const [pc] of window.__agentPlanCards) if (pc._runId === data.run_id) runBody = pc._agentActionsBody || null;
        }
        const line = document.createElement("div");
        line.className = "msg msg-agent" + (kind === "err" ? " msg-err" : "");
        // TIMELINE DOT (UI refinement 2026-09-26): a small status dot so the
        // agent's steps read as a timeline instead of plain monospace lines.
        const dot = document.createElement("span");
        dot.className = "agent-dot" + (kind === "err" ? " err" : kind === "ok" ? " ok" : "");
        line.appendChild(dot);
        const txt = document.createElement("span");
        txt.className = "agent-text";
        txt.textContent = text;
        line.appendChild(txt);
        // AGENT ACTIONS DROPDOWN (user request 2026-09-26): the agent's live
        // step lines live inside the plan card's collapsed "Agent actions"
        // <details>; fall back to the generation block / chat box when no
        // plan card is active.
        const target = runBody || (cc === visibleChat ? (activeAgentActionsBody || activeGenBlock || box) : (cc.actionsBody || cc.genBlock || box));
        // AUTO-SCROLL ONLY WHEN ALREADY AT THE BOTTOM (user request 2026-09-26):
        // forcing the panel to the bottom on every agent line prevented the
        // user from scrolling up to read earlier output.
        const nearBottom = target.scrollHeight - target.scrollTop - target.clientHeight < 60;
        target.appendChild(line);
        if (nearBottom) target.scrollTop = target.scrollHeight;
    } catch (err) { /* panel may not be mounted */ }
}

/* Fresh-chat empty state (UI refinement 2026-09-26): a styled intro card shown
   when the conversation is empty. Removed as soon as the first message is sent. */
function chatEmptyEl() {
    const wrap = document.createElement("div");
    wrap.className = "chat-empty";
    wrap.id = "chat-empty";
    const icon = document.createElement("span");
    icon.className = "chat-empty-icon";
    icon.textContent = "✦";
    const h = document.createElement("h3");
    h.textContent = "Your AI agent is ready";
    const p = document.createElement("p");
    p.textContent = "Ask about GPUs, models, prompts, settings, or costs — or just say what image you want and the agent will plan it, launch a pod, and generate it for you.";
    wrap.appendChild(icon);
    wrap.appendChild(h);
    wrap.appendChild(p);
    return wrap;
}

/* Render one approval card (plan approval or a guarded step approval) that
   round-trips to the backend AgentLoop. */
function handleAgentApproval(data) {
    const runId = data.run_id || "";
    const approvalId = data.approval_id || "";
    const kind = data.kind || "action";
    const action = data.action || {};
    if (!runId || !approvalId) return;

    const card = document.createElement("div");
    card.className = "action-card";
    card.dataset.runId = runId;
    card.dataset.approvalId = approvalId;
    const chatOf = chatForEvent(data, "approval");
    card.dataset.ses = chatOf.sid;

    const title = document.createElement("div");
    title.className = "action-title";
    title.textContent = kind === "plan" ? "Agent plan — approval needed"
        : kind === "longform" ? (((state.podStatus && state.podStatus.status) === "running") ? "Long-form plan — review before rendering starts" : "Long-form plan — review before any GPU is rented")
        : `Approval needed: ${action.type || "action"}`;
    card.appendChild(title);

    let lfCountdownEl = null;
    if (kind === "longform") {
        // Long-form 10: script + shot table + rough estimate. Every field is optional.
        const lf = (data.longform && typeof data.longform === "object") ? data.longform : {};
        if (typeof lf.script === "string" && lf.script.trim()) {
            const sc = document.createElement("div");
            sc.className = "action-note";
            sc.style.whiteSpace = "pre-wrap";
            sc.style.maxHeight = "160px";
            sc.style.overflowY = "auto";
            sc.textContent = "Script:\n" + lf.script;
            card.appendChild(sc);
        }
        // Long-form 11: the cast sheet (name + short description; a saved character is marked). Defensive: optional.
        const castList = Array.isArray(lf.cast) ? lf.cast.filter((c) => c && typeof c === "object") : [];
        if (castList.length) {
            const cb = document.createElement("div");
            cb.className = "action-note";
            cb.style.whiteSpace = "pre-wrap";
            cb.style.maxHeight = "140px";
            cb.style.overflowY = "auto";
            const lines = castList.map((c) => {
                const nm = String(c.name || "?");
                const saved = c.character ? ` [saved character: ${c.character}]` : "";
                let d = String(c.description || "").trim();
                if (d.length > 140) d = d.slice(0, 140) + "...";
                return `- ${nm}${saved}${d ? ": " + d : ""}`;
            });
            cb.textContent = "Cast:\n" + lines.join("\n");
            card.appendChild(cb);
        }
        const shots = Array.isArray(lf.shots) ? lf.shots : [];
        if (shots.length) {
            const wrap = document.createElement("div");
            wrap.style.maxHeight = "240px";
            wrap.style.overflow = "auto";
            const tbl = document.createElement("table");
            tbl.className = "action-note";
            tbl.style.borderCollapse = "collapse";
            tbl.style.width = "100%";
            const cols = [["shot", "Shot"], ["scene", "Scene"], ["seconds", "Sec"], ["model", "Model"],
                          ["framing", "Framing"], ["lens", "Lens"], ["camera_move", "Camera move"],
                          ["purpose", "Purpose"], ["grade", "Grade"], ["cast", "Cast"]];
            const head = document.createElement("tr");
            cols.forEach(([, label]) => {
                const th = document.createElement("th");
                th.textContent = label;
                th.style.textAlign = "left";
                th.style.padding = "2px 6px";
                head.appendChild(th);
            });
            tbl.appendChild(head);
            shots.forEach((s) => {
                const tr = document.createElement("tr");
                cols.forEach(([key]) => {
                    const td = document.createElement("td");
                    const v = s && s[key];
                    td.textContent = (v === undefined || v === null) ? "" : (Array.isArray(v) ? v.join(", ") : String(v));
                    td.style.padding = "2px 6px";
                    td.style.verticalAlign = "top";
                    tr.appendChild(td);
                });
                tbl.appendChild(tr);
            });
            wrap.appendChild(tbl);
            card.appendChild(wrap);
        }
        const est = (lf.estimate && typeof lf.estimate === "object") ? lf.estimate : null;
        if (est) {
            const e = document.createElement("div");
            e.className = "action-note";
            const mins = Number(est.est_minutes);
            const cost = Number(est.est_cost_usd);
            e.textContent = `Estimate (rough): ~${Number.isFinite(mins) ? mins : "?"} min, ~$${Number.isFinite(cost) ? cost.toFixed(2) : "?"} on ${est.gpu || "GPU"}`
                + (Number(est.total_seconds_video) ? ` for ${est.total_seconds_video} s of video` : "");
            card.appendChild(e);
        }
        lfCountdownEl = document.createElement("div");
        lfCountdownEl.className = "action-note";
        card.appendChild(lfCountdownEl);
    } else if (kind === "plan" && Array.isArray(data.plan)) {
        const list = document.createElement("ol");
        list.className = "plan-list";
        data.plan.forEach((step, i) => {
            const li = document.createElement("li");
            const a = step.action || {};
            const descFn = window.__describeAgentAction || describeAction;
            li.textContent = step.note || (i + 1) + ". " + (descFn(a) || a.type || "step");
            const sub = document.createElement("div");
            sub.className = "action-note";
            sub.textContent = `→ ${a.type || "?"}${a.value ? `: "${a.value}"` : ""}${a.url ? ` — ${a.url.slice(0, 60)}` : ""}`;
            li.appendChild(sub);
            list.appendChild(li);
        });
        card.appendChild(list);
    } else if (kind === "action") {
        const sub = document.createElement("div");
        sub.className = "action-note";
        sub.textContent = (data.reason || "") + (action.url ? ` — ${action.url.slice(0, 80)}` : "");
        card.appendChild(sub);
    }

    const buttons = document.createElement("div");
    buttons.className = "action-buttons";
    const approve = document.createElement("button");
    approve.className = "btn btn-primary btn-small";
    approve.textContent = kind === "plan" ? "Approve Plan" : (kind === "longform" ? "Approve" : "Approve Step");
    const deny = document.createElement("button");
    deny.className = "btn btn-ghost btn-small";
    deny.textContent = kind === "longform" ? "Cancel" : "Deny";
    buttons.appendChild(approve);
    buttons.appendChild(deny);
    card.appendChild(buttons);

    const status = document.createElement("div");
    status.className = "action-status";
    card.appendChild(status);

    let lfTimer = null;
    const finish = (kind2, text) => {
        status.className = `action-status ${kind2}`;
        status.textContent = text;
        approve.disabled = true;
        deny.disabled = true;
        if (lfTimer) { clearInterval(lfTimer); lfTimer = null; }
        if (lfCountdownEl) lfCountdownEl.textContent = "";
    };
    if (kind === "longform") {
        // Visible countdown; the SERVER auto-approves at 0 and sends agent_approval_resolved.
        let left = Number(data.auto_approve_s) > 0 ? Math.round(Number(data.auto_approve_s)) : 30;
        const tick = () => {
            if (lfCountdownEl) lfCountdownEl.textContent = left > 0
                ? `Auto-approves in ${left} s unless you press Approve or Cancel.`
                : "Auto-approving…";
        };
        tick();
        lfTimer = setInterval(() => { if (left > 0) left -= 1; tick(); }, 1000);
        window.__agentApprovalFinish = window.__agentApprovalFinish || {};
        window.__agentApprovalFinish[approvalId] = finish;
    }

    approve.addEventListener("click", async () => {
        approve.disabled = true;
        try {
            const res = await api(`/api/agent/${encodeURIComponent(runId)}/approval`, {
                method: "POST",
                body: JSON.stringify({ approval_id: approvalId, approved: true }),
            });
            if (!res.ok) throw new Error(res.error || "Approval failed");
            finish("ok", "✓ Approved — continuing.");
            tellSessionTag("ah-approval-done", { approvalId });
            // Long-form 12: once the film's group exists this button opens its shot timeline.
            if (kind === "longform" && window.AHTimeline) window.AHTimeline.attachOpenButton(buttons, data);
            // Bind the runId to the plan card (if not already) so its status
            // stays in sync.
            if (window.__agentPlanCards) {
                for (const [pc] of window.__agentPlanCards) {
                    if (!pc._runId && (!pc._sid || pc._sid === card.dataset.ses)) { pc._runId = runId; pc._pendingApprovalId = approvalId; }
                }
            }
        } catch (err) {
            approve.disabled = false;
            status.textContent = `⚠ ${err?.message || err}`;
        }
    });

    deny.addEventListener("click", async () => {
        deny.disabled = true;
        try {
            const res = await api(`/api/agent/${encodeURIComponent(runId)}/approval`, {
                method: "POST",
                body: JSON.stringify({ approval_id: approvalId, approved: false }),
            });
            if (!res.ok) throw new Error(res.error || "Deny failed");
            finish("no", "✕ Denied.");
            tellSessionTag("ah-approval-done", { approvalId });
        } catch (err) {
            deny.disabled = false;
            status.textContent = `⚠ ${err?.message || err}`;
        }
    });

    // the card belongs to its own session: shown now when that session is on screen, else kept for it
    if (chatOf !== visibleChat) {
        chatOf.unsaved = true;
        genHome(chatOf).appendChild(card);
        log(`[Sessions] Approval card for session ${chatOf.sid} is waiting there (not the session on screen).`);
        return;
    }
    const dest = genDestination();
    dest.appendChild(card);
    if (dest && dest.id === "chat-gen-list") openGenPanel();
    else dest.scrollTop = dest.scrollHeight;
}

/* ---------------- Pod control ---------------- */

/* Trigger a LIVE download of a model onto a pod that is already running.
   Queues the download through the backend (which talks to the pod's port-8189
   reporter) so a model can be added AFTER launch (user mandate 2026-08-25:
   model selection is not a launch prerequisite). Returns a friendly string. */
function triggerLiveDownload(action, sid = window.crdSessionId()) {
    const type = action.model_type || action.type || "checkpoints";
    const url = action.url || "";
    const filename = action.filename || "";
    // BUG FIX (2026-09-01, seen live 00:14 run): state.podStatus is an OBJECT
    // { status: "running" }, not a string. The old `.includes(state.podStatus)`
    // compared the object against strings and ALWAYS returned false, so the
    // live download NEVER fired when a model was added to a running pod — the
    // model was queued but never downloaded, and ComfyUI rejected the workflow
    // with "clip_name not in []" (seen live: qwen3vl text encoder).
    const pod = sid === window.crdSessionId() ? state.podStatus : window.crdPodBySession[sid];
    const podStatus = (pod && pod.status) || "";
    const isPodActive = ["running", "starting", "creating"].includes(podStatus);
    if (!isPodActive || !url) return "";
    // Fire-and-forget: queue the download; the pod downloads in the background.
    api("/api/models/download", {
        method: "POST",
        body: JSON.stringify({ models: [{ type, url, filename }], session_id: sid }),
    }).then((res) => {
        if (res && res.ok) {
            log(`Live download started on the pod: ${res.started?.join(", ") || filename}`, "ok");
            toast(`Downloading ${filename} on the pod...`, "success");
        } else {
            log(`Live download failed to start: ${res?.error || "unknown"}`, "err");
        }
    }).catch((err) => {
        log(`Live download request error: ${err?.message || err}`, "err");
    });
    return ` (downloading on the running pod)`;
}

function addModelRow(type = "checkpoints", url = "", filename = "", sizeMb = 0) {
    const row = document.createElement("div");
    row.className = "model-row";

    const typeSel = document.createElement("select");
    typeSel.className = "input";
    // NOTE: must include diffusion_models + text_encoders (fix 2026-08-27, seen
    // live): recipe models are typed 'diffusion_models'/'text_encoders' (Krea-2
    // uses UNETLoader + CLIPLoader). Without these options the dropdown silently
    // fell back to 'checkpoints', so the bootstrap downloaded them to
    // models/checkpoints/ and ComfyUI rejected the graph with "not in []".
    for (const t of ["checkpoints", "diffusion_models", "text_encoders", "vae", "loras", "upscale_models", "controlnet", "embeddings"]) {
        const opt = document.createElement("option");
        opt.value = t; opt.textContent = t;
        if (t === type) opt.selected = true;
        typeSel.appendChild(opt);
    }
    // Prevent duplicate model rows (fix 2026-08-25): the live log showed the
    // same filename queued twice (1945 MB then 8585 MB) because the model list
    // had duplicate entries — the pod then re-downloaded and wasted time.
    // Compare by BOTH the download URL and the resolved filename, so a row
    // added with a URL and another added with the same resolved filename (or
    // vice versa) are still caught as duplicates.
    const newUrl = String(url || "").trim();
    const newName = String(filename || "").trim();
    const dupeCheck = [...$("model-rows").children].some((r) => {
        const existingUrl = String(r.children[1].value || "").trim();
        const existingName = String(r.dataset.filename || "").trim();
        if (newUrl && existingUrl && newUrl === existingUrl) return true;
        if (newName && existingName && newName === existingName) return true;
        return false;
    });
    if (dupeCheck) {
        log(`Skipped duplicate model row: ${filename || url}`, "warn");
        return;
    }
    const urlInput = document.createElement("input");
    urlInput.className = "input";
    urlInput.placeholder = "https://... (HuggingFace or Civitai URL)";
    urlInput.value = url;
    // Resolved rows carry the REAL filename from Civitai so the pod saves the
    // file under its proper name (a bare download link would name it by
    // version number). Kept on the row's dataset and shown as its tooltip.
    row.dataset.filename = filename || "";
    // Real file size in MB (from Civitai / recipe library) — powers the
    // backend's dynamic VRAM floor and disk sizing so a small model picks the
    // cheapest GPU and a large model gets enough storage (user request
    // 2026-08-27). Stored on the row so it survives edits.
    row.dataset.sizeMb = sizeMb || 0;
    if (filename) urlInput.title = `Saved as: ${filename}`;

    row.appendChild(typeSel);
    row.appendChild(urlInput);
    $("model-rows").appendChild(row);
}

function collectModels() {
    return [...$("model-rows").children]
        .map((row) => ({
            type: row.children[0].value,
            url: row.children[1].value.trim(),
            filename: row.dataset.filename || "",
            size_mb: parseFloat(row.dataset.sizeMb) || 0,
        }))
        .filter((m) => m.url);
}

/* Paste-a-Civitai-link resolver: asks the backend to look the link up on
   Civitai's API and adds a fully-filled model row. The URL/filename/type all
   come from Civitai itself — nothing is guessed. */
async function resolveCivitaiLink() {
    const input = $("civitai-url-input");
    const hint = $("civitai-hint");
    const url = input.value.trim();
    hint.hidden = false;
    if (!url) {
        hint.textContent = "Paste a Civitai link first (e.g. civitai.com/models/123456).";
        hint.style.color = "var(--warn)";
        return;
    }
    log(`Resolving Civitai link: ${url}`);
    hint.textContent = "Looking that up on Civitai...";
    hint.style.color = "var(--text-1)";
    try {
        const res = await api("/api/civitai/resolve", { method: "POST", body: JSON.stringify({ url }) });
        if (!res.ok) {
            hint.textContent = res.error || "Civitai could not resolve that link.";
            hint.style.color = "var(--warn)";
            log(`Civitai resolve refused: ${res.error}`, "err");
            return;
        }
        addModelRow(res.comfy_folder, res.download_url, res.filename, res.size_mb || 0);
        const words = Array.isArray(res.trained_words) && res.trained_words.length ? ` · trigger words: ${res.trained_words.join(", ")}` : "";
        hint.textContent = `✓ Added ${res.name} (${res.civitai_type}, base ${res.base_model || "?"}, ${res.size_mb ?? "?"} MB, ${res.nsfw_label})${words}`;
        hint.style.color = "var(--accent)";
        input.value = "";
        log(`Civitai resolved: ${res.name} -> ${res.comfy_folder}/${res.filename} from ${res.download_url}`, "ok");
        toast(`Added ${res.name} from Civitai.`, "success");
    } catch (err) {
        const msg = err?.message || String(err);
        hint.textContent = `Lookup failed: ${msg}`;
        hint.style.color = "var(--warn)";
        log(`Civitai resolve FAILED: ${msg}`, "err");
    }
}

async function startPod(fallbackStrategy = null) {
    // Defensive: only accept a real strategy string. If a caller passes an
    // event object (e.g. a stray addEventListener), ignore it so the payload
    // never sends a non-string fallback_strategy (fix 2026-08-27, 422 bug).
    if (typeof fallbackStrategy !== "string") fallbackStrategy = null;
    const gpuSel = $("gpu-select");
    // selectedIndex now points past the placeholder option (index 0), so look
    // up by the selected option VALUE instead (user report 2026-08-25).
    let gpuId = gpuSel.value || "";
    let chosen = state.gpus.find((g) => g.id === gpuId) || {};
    // AUTO-SELECT (user mandate 2026-08-27): when no GPU is chosen, pick the
    // best GPU that can run the queued models. PERFORMANCE ORDER (2026-09-27):
    // proven GPUs first (highest measured boot reliability), then untested
    // cheapest-first, then poor last; price breaks ties. Blacklisted pairs are
    // excluded. The backend's own ladder applies the VRAM floor.
    const priceOf = (g) => Math.min(g.community_price || g.cost_per_hr, g.secure_price || g.cost_per_hr);
    const usableGpus = () => state.gpus
        .filter((g) => g.cost_per_hr > 0 && !gpuFullyBlacklisted(g))
        .sort(gpuPerfCompare);
    const autoSelected = !gpuId || !chosen.id;
    // AUTO-SELECT TRACKING (fix 2026-09-27): record whether THIS launch used an
    // app auto-pick (true) or a GPU the user chose by hand (false). The flag is
    // read on pod termination to decide whether to clear the dropdown so the
    // next launch auto-selects again. Set it on BOTH branches so a stale "true"
    // left by an earlier failed launch can never clear a later manual pick.
    state.gpuAutoSelected = autoSelected;
    if (autoSelected) {
        const pool = usableGpus();
        const pick = pool[0];
        if (pick) {
            gpuId = pick.id;
            chosen = pick;
            // NEVER WRITE THE AUTO-PICK INTO THE DROPDOWN (user mandate
            // 2026-09-28): the pick is sent to the backend as this launch's
            // gpu_id, but the dropdown itself stays EMPTY so the next run can
            // never mistake an auto-selected GPU for a manual pick.
            const why = pick.score_label === "proven" ? "proven reliable"
                : pick.score_label === "poor" ? "poor record — last resort"
                : "untested — cheapest first";
            log(`Auto-selected GPU: ${pick.label} (${why}, score ${Number(pick.success_ratio || 0.5).toFixed(2)}); the backend enforces the VRAM floor and skips blacklisted clouds.`, "ok");
        }
    }
    if (!gpuId || !chosen.id) {
        log("Pod launch refused: no GPU was selected and none could be auto-selected.", "err");
        toast("Select a GPU before launching the pod.", "error");
        return;
    }
    // STRICT MODE (user report 2026-09-24): when the toggle is ON and the user
    // picked a GPU, a sold-out pick FAILS (no substitution). This matches the
    // existing fallback_strategy=null behavior; the toggle is what makes the
    // choice explicit and persisted.
    const strictGpu = $("strict-gpu") ? $("strict-gpu").checked : false;
    if (strictGpu && !autoSelected) fallbackStrategy = null;
    // AUTO-FALLBACK (user mandate 2026-08-27): ONLY in the autonomous flow
    // (no GPU was manually picked) should the app walk the ladder to the
    // cheapest available GPU that fits, never stopping to ask. When the user
    // explicitly picked a GPU, keep fallback_strategy = null so a sold-out
    // pick still shows the confirmation popup (never silently downgrade).
    if (autoSelected && fallbackStrategy === null) fallbackStrategy = "cheapest_fit";
    // Fallback candidates: every USABLE GPU (both-clouds-blacklisted removed),
    // in the SAME performance order (proven first, untested cheapest-first,
    // poor last). Per-cloud prices are passed through so the backend ranks
    // every GPU+cloud pair on ONE ladder; the backend drops individual
    // blacklisted pairs with loud logs.
    const pool = usableGpus();
    const candidates = pool
        .map((g) => ({
            id: g.id,
            label: g.label,
            cost_per_hr: g.cost_per_hr,
            community_price: g.community_price || 0,
            secure_price: g.secure_price || 0,
            // VRAM (GB) powers the backend's deploy-ladder VRAM floor so a
            // large model is never deployed to a GPU too small to run it
            // (fix 2026-08-26: a 12.8 GB model was deployed to an 8 GB GPU).
            vram_gb: g.vram_gb || 0,
        }));
    const payload = {
        gpu_id: chosen.id || gpuSel.value,
        gpu_label: chosen.label || gpuSel.value,
        cost_per_hr: chosen.cost_per_hr || 0,
        models: collectModels(),
        custom_nodes: $("nodes-input").value.split("\n").map((s) => s.trim()).filter(Boolean),
        container_disk_gb: parseInt($("disk-input").value, 10) || 30,
        gpu_candidates: candidates,
        // When the user has chosen a fallback strategy (via the sold-out modal),
        // pass it through so the backend builds the ladder accordingly.
        fallback_strategy: fallbackStrategy,
        // Use the pre-built ComfyUI image toggle (2026-08-28). When OFF, the
        // pod uses the default base image and downloads everything at boot.
        use_baked_image: $("use-baked-image") ? $("use-baked-image").checked : false,
        // STRICT GPU MODE (2026-09-24): never substitute another GPU when the
        // user's pick is sold out (backend restricts the ladder to the pick).
        strict_gpu: strictGpu,
    };
    log(`Launching pod: gpu=${payload.gpu_label}, disk=${payload.container_disk_gb} GB, ${payload.models.length} model(s), ${payload.custom_nodes.length} custom node(s).`);
    $("btn-start").disabled = true;
    resetBootStages();
    try {
        payload.session_id = await ownSessionId();
        const res = await api("/api/pod/start", { method: "POST", body: JSON.stringify(payload) });
        // The selected GPU is sold out and the user hasn't chosen a fallback
        // strategy yet — show the modal so they can decide (fix 2026-08-27).
        if (res && res.status === "needs_choice") {
            if (payload.session_id !== window.crdSessionId()) {
                log("The GPU for the session you left is sold out — no pod was started. Open that session and launch again.", "warn");
                pollStatus();
                return;
            }
            $("gpu-fallback-message").textContent =
                `The GPU you selected (${res.sold_gpu || payload.gpu_label}) is sold out right now. How should I find an alternative?`;
            $("gpu-fallback-overlay").hidden = false;
            $("btn-start").disabled = false;
            return;
        }
        log("Pod creation accepted — waiting for it to boot and install models (this can take several minutes)...", "ok");
        toast("Pod launching — watch the status pill.", "success");
    } catch (err) {
        log(`Pod launch failed: ${err.message}`, "err");
        toast(`Pod launch failed: ${err.message}`, "error");
    }
    pollStatus();
}

/* Stop the OPEN session's pod. An empty id would stop EVERY session's pod, so it is never sent. */
async function terminatePod(forSid) {
    const named = typeof forSid === "string" ? forSid : "";   // buttons pass their click event here
    if (!named || named === window.crdSessionId()) window.__manualPodStopAt = Date.now();
    else if (_bags[named]) _bags[named].flags.__manualPodStopAt = Date.now();
    const sid = named || window.crdSessionId() || await ownSessionId();
    if (!sid) {
        log("Terminate: no session is open, so nothing was terminated.", "warn");
        toast("No session is open — nothing was terminated. Use Terminate all to stop every pod.", "error");
        return;
    }
    log("Terminate button pressed — killing the pod to stop billing.");
    try {
        await api(withSid("/api/pod/terminate", sid), { method: "POST" });
        log("Pod terminated. Idle cost is now $0.00.", "ok");
        toast("Pod terminated — billing stopped.", "success");
    } catch (err) {
        if (err.status === 404) {
            log("Terminate: this session has no pod.", "warn");
        } else {
            log(`Terminate failed: ${err.message} — CHECK THE RUNPOD CONSOLE to make sure the pod is gone!`, "err");
            toast(`Terminate failed: ${err.message}`, "error");
        }
    }
    pollStatus();
}

/* "Terminate all": the only call without a session id — every session's pod. */
window.crdTerminateAll = async function () {
    window.__manualPodStopAt = Date.now();
    log("Terminate all pressed — killing every session's pod to stop billing.");
    try {
        await api("/api/pod/terminate", { method: "POST" });
        log("All pods terminated.", "ok");
        toast("All pods terminated — billing stopped.", "success");
    } catch (err) {
        log(`Terminate all failed: ${err.message} — CHECK THE RUNPOD CONSOLE to make sure every pod is gone!`, "err");
        toast(`Terminate all failed: ${err.message}`, "error");
    }
    pollStatus();
};

/* Park the OPEN session's pod. Throws so the caller can show the failure. */
window.crdParkPod = async function () {
    const sid = window.crdSessionId() || await ownSessionId();
    if (!sid) throw new Error("No session is open — nothing was parked.");
    const res = await api(withSid("/api/pod/park", sid), { method: "POST" });
    pollStatus();
    return res;
};

/* ---------------- Pod Logs ---------------- */

async function refreshPodLog() {
    // Always fetch the merged "all" log (bootstrap + ComfyUI + downloads).
    const pre = $("pod-log");
    const hint = $("pod-log-hint");
    const sid = window.crdSessionId();
    try {
        const res = await api(withSid("/api/pod/logs?which=all", sid));
        if (sid !== window.crdSessionId()) return;   // the open session changed meanwhile
        if (res && res.ok) {
            pre.textContent = res.logs || "(empty log)";
            pre.hidden = false;
            hint.hidden = true;
            pre.scrollTop = pre.scrollHeight;
        } else {
            const msg = (res && res.error) || "Pod log unavailable";
            pre.textContent = msg;
            pre.hidden = false;
            hint.hidden = true;
        }
    } catch (err) {
        if (sid !== window.crdSessionId()) return;
        pre.textContent = err?.status === 404 ? "Pod log unavailable" : `Could not fetch pod log: ${err?.message || String(err)}`;
        pre.hidden = false;
        hint.hidden = true;
    }
}

function updatePodLogVisibility(status) {
    const active = ["creating", "starting", "running"].includes(status);
    $("pod-log-hint").hidden = active;
    $("pod-log").hidden = !active;
    // Throttle auto-refresh to ~once every 5 s so the status poll (every few
    // seconds) does not hammer the log endpoint.
    const now = Date.now();
    if (active && (!state._lastPodLogFetch || now - state._lastPodLogFetch > 5000)) {
        state._lastPodLogFetch = now;
        refreshPodLog();
    }
}

/* ---------------- Generation ---------------- */

/* The queue payload from one session's form (the page for the open one, its stored form for another). null = refused. */
function buildGeneratePayload(f) {
    const models = (f.models || [])
        .map((m) => ({ type: m.type, url: String(m.url || "").trim(), filename: m.filename || "", size_mb: m.sizeMb || 0 }))
        .filter((m) => m.url);
    const payload = {
        workflow: f.workflow ?? $("workflow-select").value,
        recipe_id: f.selectedRecipe || "",
        models,
        params: {
            prompt: String(f.prompt || "").trim(),
            negative_prompt: String(f.negative || "").trim(),
            seed: parseInt(f.seed, 10) || 0,
            steps: parseInt(f.steps, 10) || 12,
            cfg: parseFloat(f.cfg) || 1,
            lora_trigger: String(f.trigger || "").trim() || undefined,
            lora_strength: parseFloat(f.loraStrength ?? $("lora-strength-input").value) || 0.8,
            // AI-set settings carried through to the fresh-workflow builder
            // (fix 2026-08-31): the AI may set sampler/scheduler/resolution via
            // set_sampler/set_scheduler/set_resolution — pass them so a fresh
            // workflow is built with the AI's chosen values.
            sampler: f.sampler || undefined,
            scheduler: f.scheduler || undefined,
            ...(f.resolution ? {
                width: parseResolution(f.resolution, 0),
                height: parseResolution(f.resolution, 1),
            } : {}),
        },
    };
    if (!payload.params.prompt) { toast("Enter a prompt first.", "error"); return null; }
    if (!models.length && !payload.recipe_id) { toast("Add at least one model (or select a recipe) before queuing.", "error"); return null; }

    log(`Enqueuing generation: source=${payload.recipe_id ? `recipe:${payload.recipe_id}` : `workflow:${payload.workflow}`}, ${models.length} model(s), steps=${payload.params.steps}, cfg=${payload.params.cfg}, seed=${payload.params.seed}.`);
    return payload;
}

/* A queue failure goes to its own session's assistant, never to the open one. */
function reportQueueFailure(sid, msg) {
    if (sid && sid !== window.crdSessionId()) asSession(sid, () => _noteBackgroundFailure({ session_id: sid, error: msg }));
    else if (window.__assistantError) window.__assistantError(msg);
}

async function generate() {
    // GENERATION QUEUE (user mandate 2026-09-21): the Generate button now
    // ENQUEUES the image instead of submitting directly. The queue worker runs
    // jobs one after another on the SAME pod; each job carries its OWN model
    // set (the current model rows) + params, so later form changes never
    // affect already-queued jobs.
    const payload = buildGeneratePayload(readVisibleForm());
    if (payload) await submitGeneratePayload(payload, ownSessionId());
}

async function submitGeneratePayload(payload, sessionId) {
    let sid = "";
    try {
        sid = payload.session_id = await sessionId;
        const res = await api("/api/queue", { method: "POST", body: JSON.stringify(payload) });
        if (res && res.ok) {
            toast(`Image queued (job ${res.job_id}) — the pod will generate it when its turn comes.`, "ok");
log(`Image queued: job ${res.job_id} at position ${res.position}.`, "ok");
            refreshQueue();
        } else {
            const msg = (res && res.error) || "unknown error";
            toast(`Could not queue the image: ${msg}`, "error");
            log(`Queue add failed: ${msg}`, "err");
            reportQueueFailure(sid, String(msg));
        }
    } catch (err) {
        const msg = err?.message || String(err || "unknown error");
        toast(`Could not queue the image: ${msg}`, "error");
        log(`Queue add request error: ${msg}`, "err");
        // REAL-TIME AI DIAGNOSIS (fix 2026-08-27): surface queue failures to
        // the assistant so it can propose a fix plan in real time.
        reportQueueFailure(sid, msg);
    }
}

/* Queue one image per line in the batch box (same models + settings). */
async function queueBatchPrompts() {
    const text = $("batch-prompts-input").value.trim();
    if (!text) { toast("Enter at least one prompt in the batch box.", "error"); return; }
    const lines = text.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
    if (!lines.length) { toast("No prompts found in the batch box.", "error"); return; }
    const models = collectModels();
    if (!models.length && !state.selectedRecipe) { toast("Add at least one model (or select a recipe) before queuing.", "error"); return; }
    // every payload is read from the form before any wait, so a session switch cannot mix forms
    const payloads = lines.map((prompt) => ({
            workflow: $("workflow-select").value,
            recipe_id: state.selectedRecipe || "",
            models,
            params: {
                prompt,
                negative_prompt: $("negative-input").value.trim(),
                seed: parseInt($("seed-input").value, 10) || 0,
                steps: parseInt($("steps-input").value, 10) || 12,
                cfg: parseFloat($("cfg-input").value) || 1,
                lora_strength: parseFloat($("lora-strength-input").value) || 0.8,
                sampler: state.sampler || undefined,
                scheduler: state.scheduler || undefined,
                ...(state.resolution ? {
                    width: parseResolution(state.resolution, 0),
                    height: parseResolution(state.resolution, 1),
                } : {}),
            },
        }));
    const sid = await ownSessionId();
    let ok = 0;
    for (const payload of payloads) {
        payload.session_id = sid;
        const prompt = payload.params.prompt;
        try {
            const res = await api("/api/queue", { method: "POST", body: JSON.stringify(payload) });
            if (res && res.ok) { ok += 1; }
            else { log(`Batch queue failed for "${prompt.slice(0, 40)}": ${(res && res.error) || "unknown"}`, "err"); }
        } catch (err) {
            log(`Batch queue request error for "${prompt.slice(0, 40)}": ${err?.message || err}`, "err");
        }
    }
    toast(`Queued ${ok} of ${lines.length} image(s).`, ok === lines.length ? "ok" : "error");
    log(`Batch queue: ${ok}/${lines.length} image(s) queued.`, ok === lines.length ? "ok" : "err");
    $("batch-prompts-input").value = "";
    refreshQueue();
}

/* ---------------- Generation Queue panel (user mandate 2026-09-21) ---------------- */

const QUEUE_STATUS_LABEL = {
    pending: "Waiting",
    preparing: "Preparing",
    generating: "Generating",
    done: "Done",
    failed: "Failed",
    cancelled: "Cancelled",
};

async function refreshQueue() {
    const sid = window.crdSessionId();
    try {
        const res = await api(withSid("/api/queue", sid));
        const jobs = Array.isArray(res && res.jobs) ? res.jobs : [];
        window.crdAllJobs = sid ? (window.crdAllJobs || []).filter((j) => j && j.session_id !== sid).concat(jobs) : jobs;
        if (sid !== window.crdSessionId()) return;   // filed above; the open session changed meanwhile
        state.queue = jobs;
    } catch (err) {
        log(`Queue refresh failed: ${err?.message || err}`, "err");
        return;
    }
    renderQueuePanel();
}

/* Show the chat queue panel ONLY when the queue is non-empty (Mods_to_make.md
   line 3, 2026-09-27). The panel is absolutely positioned in the right gap, so
   toggling .open never moves the AI panel. */
function updateQueuePanelVisibility() {
    const panel = $("chat-queue-panel");
    if (!panel) return;
    const hasJobs = Array.isArray(state.queue) && state.queue.length > 0;
    panel.classList.toggle("open", hasJobs);
    panel.setAttribute("aria-hidden", hasJobs ? "false" : "true");
}

let _queueRenderRaf = 0;
function renderQueuePanel() {
    if (_queueRenderRaf) return;
    _queueRenderRaf = requestAnimationFrame(() => {
        _queueRenderRaf = 0;
        _renderQueuePanelNow();
    });
}

function _renderQueuePanelNow() {
    updateQueuePanelVisibility();
    const list = $("queue-list");
    const empty = $("queue-empty");
    if (!list) return;
    if (!state.queue.length) {
        list.innerHTML = "";
        if (empty) empty.hidden = false;
        return;
    }
    if (empty) empty.hidden = true;

    const existing = Array.from(list.children);
    const sameStructure = existing.length === state.queue.length && state.queue.every((job, idx) => {
        const el = existing[idx];
        return el && el.dataset && el.dataset.jobId === String(job.job_id || "");
    });

    if (sameStructure) {
        let allPatched = true;
        for (let idx = 0; idx < state.queue.length; idx++) {
            const job = state.queue[idx];
            const card = existing[idx];
            const status = job.status || "pending";
            if (card.dataset.status !== status || job.error || (Array.isArray(job.output_files) && job.output_files.length)) {
                allPatched = false;
                break;
            }
            const fill = card.querySelector(".queue-progress-fill");
            if (fill) fill.style.width = `${job.progress_pct || 0}%`;
        }
        if (allPatched) {
            updateQueueGpuNote();
            return;
        }
    }

    list.innerHTML = "";
    state.queue.forEach((job, idx) => {
        const card = document.createElement("div");
        const status = job.status || "pending";
        card.className = `queue-job ${status}`;
        card.dataset.jobId = String(job.job_id || "");
        card.dataset.status = status;
        const source = job.source === "experiment" ? "🧪 Experiment" : (job.source === "ai" ? "AI" : "You");
        const prompt = String((job.params && job.params.prompt) || "").slice(0, 120);
        const modelCount = Array.isArray(job.models) ? job.models.length : 0;
        const res = job.resolution ? job.resolution : (job.params && (job.params.width || job.params.height) ? `${job.params.width || "?"}×${job.params.height || "?"}` : "");
        const vram = jobVramEstimate(job);
        const metaBits = [`${modelCount} model(s)`, vram > 0 ? `~${vram} GB VRAM` : "", res, job.recipe_id ? `recipe:${job.recipe_id}` : ""].filter(Boolean).join(" · ");

        let actions = "";
        if (status === "pending") {
            actions += `<button class="btn btn-ghost btn-small" data-act="cancel" data-id="${job.job_id}" title="Cancel this job">Cancel</button>`;
            actions += `<button class="btn btn-ghost btn-small" data-act="remove" data-id="${job.job_id}" title="Remove from the queue">Remove</button>`;
            if (idx > 0) actions += `<button class="btn btn-ghost btn-small" data-act="up" data-id="${job.job_id}" title="Move up">▲</button>`;
        } else if (status === "preparing" || status === "generating") {
            actions += `<button class="btn btn-ghost btn-small" data-act="cancel" data-id="${job.job_id}" title="Cancel this job">Cancel</button>`;
        } else {
            actions += `<button class="btn btn-ghost btn-small" data-act="remove" data-id="${job.job_id}" title="Remove from the list">Remove</button>`;
        }

        const output = (Array.isArray(job.output_files) && job.output_files.length)
            ? `<div class="queue-job-output">✓ ${job.output_files.map((f) => f.split(/[\\/]/).pop()).join(", ")}</div>` : "";
        const error = job.error ? `<div class="queue-job-error">⚠ ${job.error}</div>` : "";
        const progress = (status === "generating" || status === "preparing")
            ? `<div class="queue-progress"><div class="queue-progress-fill" style="width:${job.progress_pct || 0}%"></div></div>` : "";

        card.innerHTML = `
            <div class="queue-job-head">
                <span class="queue-job-num">#${idx + 1}</span>
                <span class="queue-job-source ${job.source === "experiment" ? "experiment" : ""}">${source}</span>
                <span class="queue-status ${status}">${QUEUE_STATUS_LABEL[status] || status}</span>
            </div>
            <div class="queue-job-prompt">${escapeHtml(prompt) || "(no prompt)"}</div>
            <div class="queue-job-meta">${metaBits}</div>
            ${error}
            ${output}
            ${progress}
            <div class="queue-job-actions">${actions}</div>
        `;
        list.appendChild(card);
    });
    updateQueueGpuNote();
}

/* RIGHT-COLUMN LATEST GENERATIONS (user request 2026-11-24): the newest saved
   images and videos, so the column shows what was just produced. Clicking a
   tile opens the full viewer; the Gallery view stays the complete library. */
function jobVramEstimate(job) {
    // PER-JOB VRAM ESTIMATE (user mandate 2026-09-21): mirrors the backend's
    // concurrent-load floor — only diffusion/checkpoint + text encoder + vae
    // load into VRAM at once (+2 GB headroom). LoRAs swap in/out one at a time.
    const models = Array.isArray(job && job.models) ? job.models : [];
    const concurrentTypes = new Set(["diffusion_models", "checkpoints", "text_encoders", "vae"]);
    let gb = 0;
    for (const m of models) {
        const t = String((m && m.type) || "").toLowerCase();
        if (!concurrentTypes.has(t)) continue;
        const sizeMb = Number((m && m.size_mb) || 0);
        if (sizeMb > 0) gb += sizeMb / 1024;
        else if (t === "diffusion_models" || t === "checkpoints") gb += 13;
        else if (t === "text_encoders") gb += 5;
        else if (t === "vae") gb += 1;
    }
    if (gb <= 0) return 0;
    return Math.round((gb + 2) * 10) / 10;
}

function updateQueueGpuNote() {
    const note = $("queue-gpu-note");
    if (!note) return;
    const jobs = Array.isArray(state.queue) ? state.queue : [];
    const pending = jobs.filter((j) => j.status === "pending" || j.status === "preparing" || j.status === "generating");
    if (!pending.length) { note.textContent = ""; return; }
    const maxVram = Math.max(...pending.map(jobVramEstimate).filter((v) => v > 0), 0);
    note.textContent = maxVram > 0
        ? `GPU sized for the largest single image (~${maxVram} GB)`
        : "GPU sized for the largest single image";
}

async function toggleQueueReclaim() {
    const box = $("queue-reclaim");
    if (!box) return;
    try {
        const res = await api("/api/queue/reclaim", { method: "POST", body: JSON.stringify({ enabled: box.checked }) });
        if (res && res.ok) {
            log(`Pod disk reclaim ${box.checked ? "enabled" : "disabled"}.`, "ok");
        } else {
            toast(`Reclaim toggle failed: ${(res && res.error) || "unknown"}`, "error");
        }
    } catch (err) {
        toast(`Reclaim toggle failed: ${err?.message || err}`, "error");
    }
}

// Mods_to_make.md line 9 (2026-09-27): auto-terminate the pod when the queue
// drains (default ON). Turning it OFF leaves the pod running after the queue.
async function toggleQueueAutoTerminate() {
    const box = $("queue-auto-terminate");
    if (!box) return;
    try {
        const res = await api("/api/queue/auto-terminate", { method: "POST", body: JSON.stringify({ enabled: box.checked }) });
        if (res && res.ok) {
            log(`Auto-terminate on queue drain ${box.checked ? "enabled" : "disabled"}.`, "ok");
        } else {
            toast(`Auto-terminate toggle failed: ${(res && res.error) || "unknown"}`, "error");
        }
    } catch (err) {
        toast(`Auto-terminate toggle failed: ${err?.message || err}`, "error");
    }
}

/* ---------- Characters & Body Types (2026-09-27, Mods_to_make.md line 11) ----------
   A character is a LOCKED person (same face + body every image). A body type is
   a LOCKED physique with a FREE person (a different person each image). Both are
   stored locally; the pod only ever receives a prompt + a model set. */
const CHARACTER_ATTRS = [
    ["nationality", "Nationality"],
    ["race", "Race / ethnicity"],
    ["skin_tone", "Skin tone"],
    ["hair_color", "Hair color"],
    ["eye_color", "Eye color"],
    ["age", "Age"],
    ["height", "Height"],
];

let characterEditingId = null;
let bodyTypeEditingId = null;

function renderCharacterAttrGrid() {
    const grid = $("character-attr-grid");
    if (!grid) return;
    grid.innerHTML = "";
    CHARACTER_ATTRS.forEach(([key, label]) => {
        const wrap = document.createElement("div");
        wrap.className = "character-field";
        const lab = document.createElement("label");
        lab.textContent = label;
        const inp = document.createElement("input");
        inp.className = "input";
        inp.id = `character-attr-${key}`;
        wrap.appendChild(lab);
        wrap.appendChild(inp);
        grid.appendChild(wrap);
    });
}

function collectCharacterAttributes() {
    const attrs = {};
    CHARACTER_ATTRS.forEach(([key]) => {
        const el = $(`character-attr-${key}`);
        if (el && el.value.trim()) attrs[key] = el.value.trim();
    });
    return attrs;
}

function fillCharacterAttributes(attrs) {
    attrs = attrs || {};
    CHARACTER_ATTRS.forEach(([key]) => {
        const el = $(`character-attr-${key}`);
        if (el) el.value = attrs[key] || "";
    });
}

/* ---------- Physique LoRAs editor (2026-09-27) ----------
   A physique LoRA is a LOCKED add-on model that controls a body feature. Each
   row is a filename + a strength; a "range" row samples its strength per image
   for natural variation. The picker searches the recipe library. */
function addPhysiqueLoraRow(containerId, entry) {
    const box = $(containerId);
    if (!box) return;
    entry = entry || {};
    const row = document.createElement("div");
    row.className = "physique-lora-row";
    const fn = document.createElement("input");
    fn.className = "input pl-filename";
    fn.placeholder = "lora filename.safetensors";
    fn.value = entry.filename || "";
    const strength = document.createElement("input");
    strength.className = "input pl-strength";
    strength.type = "number";
    strength.step = "0.1";
    strength.placeholder = "strength";
    const rng = entry.strength_range;
    if (Array.isArray(rng) && rng.length === 2) strength.value = rng[0];
    else if (entry.strength != null) strength.value = entry.strength;
    const rangeWrap = document.createElement("label");
    rangeWrap.className = "pl-range-toggle";
    const rangeBox = document.createElement("input");
    rangeBox.type = "checkbox";
    rangeBox.className = "pl-range";
    rangeBox.checked = Array.isArray(rng) && rng.length === 2;
    rangeWrap.appendChild(rangeBox);
    rangeWrap.appendChild(document.createTextNode(" range"));
    const maxInp = document.createElement("input");
    maxInp.className = "input pl-strength-max";
    maxInp.type = "number";
    maxInp.step = "0.1";
    maxInp.placeholder = "max";
    if (Array.isArray(rng) && rng.length === 2) maxInp.value = rng[1];
    maxInp.hidden = !rangeBox.checked;
    rangeBox.addEventListener("change", () => { maxInp.hidden = !rangeBox.checked; });
    const rm = document.createElement("button");
    rm.className = "btn btn-ghost btn-small pl-remove";
    rm.textContent = "✕";
    rm.title = "Remove this LoRA";
    rm.addEventListener("click", () => row.remove());
    row.appendChild(fn);
    row.appendChild(strength);
    row.appendChild(rangeWrap);
    row.appendChild(maxInp);
    row.appendChild(rm);
    box.appendChild(row);
}

function renderPhysiqueLoraRows(containerId, loras) {
    const box = $(containerId);
    if (!box) return;
    box.innerHTML = "";
    (loras || []).forEach((l) => addPhysiqueLoraRow(containerId, l));
}

function collectPhysiqueLoras(containerId) {
    const box = $(containerId);
    if (!box) return [];
    const out = [];
    box.querySelectorAll(".physique-lora-row").forEach((row) => {
        const fn = row.querySelector(".pl-filename").value.trim();
        if (!fn) return;
        const isRange = row.querySelector(".pl-range").checked;
        const s = row.querySelector(".pl-strength").value;
        if (isRange) {
            const mx = row.querySelector(".pl-strength-max").value;
            out.push({ filename: fn, strength_range: [s === "" ? 0 : Number(s), mx === "" ? 0 : Number(mx)] });
        } else {
            out.push({ filename: fn, strength: s === "" ? 1.0 : Number(s) });
        }
    });
    return out;
}

async function searchPhysiqueLoras(inputId, resultsId, containerId) {
    const q = ($(inputId) || {}).value || "";
    const box = $(resultsId);
    if (!box) return;
    try {
        const res = await api(`/api/models/library?type=loras&q=${encodeURIComponent(q.trim())}`);
        const models = (res && res.models) || [];
        box.innerHTML = "";
        if (!models.length) {
            box.hidden = false;
            box.textContent = "No LoRAs matched.";
            return;
        }
        models.slice(0, 40).forEach((m) => {
            const b = document.createElement("button");
            b.className = "btn btn-ghost btn-small physique-lora-result";
            b.textContent = m.filename + (m.base_family ? `  (${m.base_family})` : "");
            b.title = m.purpose || "";
            b.addEventListener("click", () => {
                addPhysiqueLoraRow(containerId, { filename: m.filename, strength: 1.0 });
                box.hidden = true;
            });
            box.appendChild(b);
        });
        box.hidden = false;
    } catch (err) {
        box.hidden = false;
        box.textContent = `Search failed: ${err?.message || err}`;
    }
}

function openCharacterModal(rec) {
    characterEditingId = rec ? rec.id : null;
    $("character-modal-title").textContent = rec ? `Edit character — ${rec.name}` : "New character";
    $("character-name").value = rec ? (rec.name || "") : "";
    $("character-gender").value = rec ? (rec.gender || "") : "";
    fillCharacterAttributes(rec ? rec.attributes : {});
    $("character-base-family").value = rec ? (rec.base_family || "") : "";
    $("character-base-model").value = rec ? (rec.base_model || "") : "";
    $("character-trigger-word").value = rec ? (rec.trigger_word || "") : "";
    $("character-notes").value = rec ? (rec.notes || "") : "";
    $("character-overlay").hidden = false;
}

function closeCharacterModal() {
    $("character-overlay").hidden = true;
    characterEditingId = null;
}

async function saveCharacter() {
    const payload = {
        name: $("character-name").value.trim(),
        gender: $("character-gender").value,
        attributes: collectCharacterAttributes(),
        base_family: $("character-base-family").value.trim(),
        base_model: $("character-base-model").value.trim(),
        trigger_word: $("character-trigger-word").value.trim(),
        notes: $("character-notes").value.trim(),
    };
    if (!payload.name) { toast("Give the character a name.", "error"); return; }
    try {
        const res = characterEditingId
            ? await api(`/api/characters/${characterEditingId}`, { method: "POST", body: JSON.stringify(payload) })
            : await api("/api/characters", { method: "POST", body: JSON.stringify(payload) });
        if (res && res.ok) {
            log(`Character ${characterEditingId ? "updated" : "created"}: ${payload.name}`, "ok");
            closeCharacterModal();
            await refreshCharacters();
        } else {
            toast(`Save failed: ${(res && res.error) || "unknown"}`, "error");
        }
    } catch (err) {
        toast(`Save failed: ${err?.message || err}`, "error");
    }
}

async function randomizeCharacterName() {
    const attrs = collectCharacterAttributes();
    const gender = $("character-gender").value;
    if (gender) attrs.gender = gender;
    try {
        const res = await api("/api/characters/suggest-name", { method: "POST", body: JSON.stringify({ attributes: attrs }) });
        if (res && res.ok && res.name) {
            $("character-name").value = res.name;
            log(`AI suggested name: ${res.name}`, "ok");
        } else {
            toast(`Name suggestion failed: ${(res && res.error) || "unknown"}`, "error");
        }
    } catch (err) {
        toast(`Name suggestion failed: ${err?.message || err}`, "error");
    }
}

async function refreshCharacters() {
    try {
        const res = await api("/api/characters");
        const list = (res && res.characters) || [];
        charactersCache = list;
        const box = $("characters-list");
        const empty = $("characters-empty");
        if (!box) return;
        closeRowMenu();
        box.innerHTML = "";
        if (!list.length) { if (empty) empty.hidden = false; return; }
        if (empty) empty.hidden = true;
        list.forEach((c) => box.appendChild(renderCharacterCard(c)));
    } catch (err) {
        log(`Could not load characters: ${err?.message || err}`, "error");
    }
}

/* ---------- "More" menu for list rows (characters, body types) ----------
   The menu hangs on <body> with position:fixed, so no scrolling or clipped card can cut
   it off. It closes on an outside click, Escape, Tab, scroll, resize or a list redraw. */
let rowMenuClose = null;

function closeRowMenu(refocus) {
    if (rowMenuClose) rowMenuClose(refocus);
}

// items: [{ label, title, run, danger }]; a danger item is set apart from the rest.
function openRowMenu(anchor, items) {
    closeRowMenu();
    const menu = document.createElement("div");
    menu.className = "ah-pop row-menu";
    menu.setAttribute("role", "menu");
    for (const it of items) {
        if (it.danger) {
            const sep = document.createElement("div");
            sep.className = "row-menu-sep";
            sep.setAttribute("role", "separator");
            menu.appendChild(sep);
        }
        const b = document.createElement("button");
        b.type = "button";
        b.className = "ah-pop-row-btn" + (it.danger ? " danger" : "");
        b.setAttribute("role", "menuitem");
        b.textContent = it.label;
        if (it.title) b.title = it.title;
        b.addEventListener("click", () => { closeRowMenu(true); it.run(); });
        menu.appendChild(b);
    }
    document.body.appendChild(menu);
    anchor.setAttribute("aria-expanded", "true");

    const a = anchor.getBoundingClientRect();
    const w = menu.offsetWidth, h = menu.offsetHeight;
    const below = a.bottom + 6;
    const top = below + h <= window.innerHeight - 8 ? below : Math.max(8, a.top - h - 6);
    menu.style.left = `${Math.max(8, Math.min(a.right - w, window.innerWidth - w - 8))}px`;
    menu.style.top = `${top}px`;

    const rows = [...menu.querySelectorAll('[role="menuitem"]')];
    const onDown = (e) => { if (!menu.contains(e.target) && !anchor.contains(e.target)) closeRowMenu(); };
    const onScroll = (e) => { if (!menu.contains(e.target)) closeRowMenu(); };
    const onResize = () => closeRowMenu();
    const onKey = (e) => {
        if (e.key === "Escape") { e.preventDefault(); e.stopImmediatePropagation(); closeRowMenu(true); return; }
        if (e.key === "Tab") { closeRowMenu(true); return; }
        const at = rows.indexOf(document.activeElement);
        let next = null;
        if (e.key === "ArrowDown") next = (at + 1) % rows.length;
        else if (e.key === "ArrowUp") next = (at <= 0 ? rows.length : at) - 1;
        else if (e.key === "Home") next = 0;
        else if (e.key === "End") next = rows.length - 1;
        if (next === null) return;
        e.preventDefault();
        e.stopImmediatePropagation();
        rows[next].focus();
    };
    document.addEventListener("pointerdown", onDown, true);
    document.addEventListener("scroll", onScroll, true);
    window.addEventListener("resize", onResize);
    window.addEventListener("keydown", onKey, true);
    rowMenuClose = (refocus) => {
        rowMenuClose = null;
        document.removeEventListener("pointerdown", onDown, true);
        document.removeEventListener("scroll", onScroll, true);
        window.removeEventListener("resize", onResize);
        window.removeEventListener("keydown", onKey, true);
        menu.remove();
        anchor.setAttribute("aria-expanded", "false");
        if (refocus && anchor.isConnected) anchor.focus({ preventScroll: true });
    };
    rowMenuClose.anchor = anchor;
    if (rows.length) rows[0].focus({ preventScroll: true });
}

function rowMoreButton(name, items) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "btn btn-ghost btn-small row-more-btn";
    b.textContent = "More ▾";
    b.title = "More actions";
    b.setAttribute("aria-label", `More actions for ${name}`);
    b.setAttribute("aria-haspopup", "menu");
    b.setAttribute("aria-expanded", "false");
    b.addEventListener("click", () => {
        if (rowMenuClose && rowMenuClose.anchor === b) closeRowMenu(true);
        else openRowMenu(b, items);
    });
    return b;
}

function renderCharacterCard(c) {
    const card = document.createElement("div");
    card.className = "character-card";
    const thumb = document.createElement("div");
    thumb.className = "character-thumb";
    const _thumbSrc = c.thumbnail || (c.reference_images && c.reference_images.length ? c.reference_images[0] : "");
    if (_thumbSrc) {
        resolveOutputUrl(_thumbSrc).then((r) => {
            if (r && r.url) {
                const img = document.createElement("img");
                img.className = "character-thumb";
                img.src = r.url;
                img.alt = c.name;
                thumb.replaceWith(img);
            }
        }).catch(() => {});
    }
    const info = document.createElement("div");
    info.className = "character-info";
    const nm = document.createElement("div");
    nm.className = "character-name";
    nm.textContent = c.name || "(unnamed)";
    const sub = document.createElement("div");
    sub.className = "character-sub";
    const bits = [];
    if (c.gender) bits.push(c.gender);
    if (c.attributes && c.attributes.nationality) bits.push(c.attributes.nationality);
    if (c.base_family) bits.push(c.base_family);
    if (c.character_lora) bits.push("LoRA trained");
    sub.textContent = bits.join(" · ") || "no attributes yet";
    info.appendChild(nm);
    info.appendChild(sub);
    const actions = document.createElement("div");
    actions.className = "character-actions-row";
    const mkBtn = (label, fn, title) => {
        const b = document.createElement("button");
        b.className = "btn btn-ghost btn-small";
        b.textContent = label;
        if (title) b.title = title;
        b.addEventListener("click", fn);
        return b;
    };
    const isActive = c.id === activeCharacterId;
    actions.appendChild(mkBtn(isActive ? "★ Active" : "Set active", () => setActiveCharacter(isActive ? null : c.id), "Apply this character by default"));
    actions.appendChild(mkBtn("Generate", () => generateWithCharacter(c), "Pre-fill the chat to generate with this character"));
    actions.appendChild(mkBtn("Edit", () => openCharacterModal(c)));
    actions.appendChild(rowMoreButton(c.name || "(unnamed)", [
        { label: "Refine", title: "Design a refinement experiment", run: () => refineCharacter(c) },
        { label: "Check", title: "Compare a new image to the reference (vision)", run: () => checkCharacterConsistency(c) },
        { label: "Add ref", title: "Add a gallery image as a reference", run: () => addCharacterReference(c) },
        { label: "Revert", title: "Revert to the previous version", run: () => revertCharacter(c) },
        { label: "Export", title: "Download this character as JSON", run: () => exportCharacter(c) },
        { label: "Duplicate", run: async () => {
            await api(`/api/characters/${c.id}/duplicate`, { method: "POST" });
            await refreshCharacters();
        } },
        { label: "Delete", danger: true, run: async () => {
            if (!(await askUser({ title: `Delete character "${c.name}"?`, confirmLabel: "Delete", danger: true }))) return;
            await api(`/api/characters/${c.id}`, { method: "DELETE" });
            await refreshCharacters();
        } },
    ]));
    card.appendChild(thumb);
    card.appendChild(info);
    card.appendChild(actions);
    return card;
}

/* ---------- Body types ---------- */
// The EIGHT physique attributes a body type describes (user decision 2026-09-27):
// a body type is the BODY only — a descriptive label/name + gender + these eight
// free-text body-part descriptions. No person attributes (race, skin tone, hair,
// eyes, age, height) belong to a body type.
const BODY_TYPE_ATTRS = ["arms", "breasts", "waist", "back", "glutes", "thighs", "hamstrings", "calves"];

function collectBodyTypeAttrs() {
    const out = {};
    for (const k of BODY_TYPE_ATTRS) {
        const el = $(`body-type-attr-${k}`);
        if (el) out[k] = el.value.trim();
    }
    return out;
}

function populateBodyTypeReferenceSelect(selected) {
    // REFERENCE IMAGE (Stage 5 gap fix, 2026-10-02): fill the body-type modal's
    // reference-image picker from the stored reference pictures.
    const sel = $("body-type-reference-image");
    if (!sel) return;
    const cur = selected != null ? selected : sel.value;
    sel.innerHTML = "";
    const none = document.createElement("option");
    none.value = "";
    none.textContent = "— none —";
    sel.appendChild(none);
    for (const item of referenceImagesCache) {
        const opt = document.createElement("option");
        opt.value = item.filename;
        opt.textContent = item.filename;
        sel.appendChild(opt);
    }
    sel.value = cur || "";
}

function openBodyTypeModal(rec) {
    bodyTypeEditingId = rec ? rec.id : null;
    $("body-type-modal-title").textContent = rec ? `Edit body type — ${rec.name}` : "New body type";
    $("body-type-name").value = rec ? (rec.name || "") : "";
    $("body-type-gender").value = rec ? (rec.gender || "") : "";
    const attrs = (rec && rec.attributes) || {};
    for (const k of BODY_TYPE_ATTRS) {
        const el = $(`body-type-attr-${k}`);
        if (el) el.value = attrs[k] || "";
    }
    $("body-type-base-family").value = rec ? (rec.base_family || "") : "";
    renderPhysiqueLoraRows("body-type-physique-loras", rec ? rec.physique_loras : []);
    $("body-type-ranges").value = rec && rec.ranges ? Object.entries(rec.ranges).map(([k, v]) => `${k}: ${v}`).join("\n") : "";
    $("body-type-free").value = rec && rec.free_attributes ? rec.free_attributes.join(", ") : "face, hair, eye_color, skin_tone, seed";
    // REFERENCE IMAGE (Stage 5 gap fix, 2026-10-02): populate the picker from the
    // stored reference pictures (refresh the cache first so a just-added picture
    // appears), then select the record's stored value.
    const _refSel = rec ? (rec.reference_image || "") : "";
    populateBodyTypeReferenceSelect(_refSel);
    loadReferenceImages().then(() => populateBodyTypeReferenceSelect(_refSel));
    $("body-type-notes").value = rec ? (rec.notes || "") : "";
    $("body-type-overlay").hidden = false;
}

function closeBodyTypeModal() {
    $("body-type-overlay").hidden = true;
    bodyTypeEditingId = null;
}

function parseRanges(text) {
    const out = {};
    (text || "").split("\n").forEach((line) => {
        const m = line.split(":");
        if (m.length >= 2 && m[0].trim()) out[m[0].trim()] = m.slice(1).join(":").trim();
    });
    return out;
}

async function saveBodyType() {
    const payload = {
        name: $("body-type-name").value.trim(),
        gender: $("body-type-gender").value,
        attributes: collectBodyTypeAttrs(),
        base_family: $("body-type-base-family").value.trim(),
        physique_loras: collectPhysiqueLoras("body-type-physique-loras"),
        ranges: parseRanges($("body-type-ranges").value),
        free_attributes: $("body-type-free").value.split(",").map((s) => s.trim()).filter(Boolean),
        // REFERENCE IMAGE (Stage 5 gap fix, 2026-10-02): the stored picture of
        // this physique, if the user picked one.
        reference_image: $("body-type-reference-image") ? $("body-type-reference-image").value : "",
        notes: $("body-type-notes").value.trim(),
    };
    if (!payload.name) { toast("Give the body type a name.", "error"); return; }
    try {
        const res = bodyTypeEditingId
            ? await api(`/api/body-types/${bodyTypeEditingId}`, { method: "POST", body: JSON.stringify(payload) })
            : await api("/api/body-types", { method: "POST", body: JSON.stringify(payload) });
        if (res && res.ok) {
            log(`Body type ${bodyTypeEditingId ? "updated" : "created"}: ${payload.name}`, "ok");
            closeBodyTypeModal();
            await refreshBodyTypes();
        } else {
            toast(`Save failed: ${(res && res.error) || "unknown"}`, "error");
        }
    } catch (err) {
        toast(`Save failed: ${err?.message || err}`, "error");
    }
}

async function randomizeBodyTypeName() {
    const attrs = Object.assign({ gender: $("body-type-gender").value }, collectBodyTypeAttrs());
    try {
        const res = await api("/api/characters/suggest-name", { method: "POST", body: JSON.stringify({ attributes: attrs, kind: "body_type" }) });
        if (res && res.ok && res.name) {
            $("body-type-name").value = res.name;
            log(`AI suggested name: ${res.name}`, "ok");
        } else {
            toast(`Name suggestion failed: ${(res && res.error) || "unknown"}`, "error");
        }
    } catch (err) {
        toast(`Name suggestion failed: ${err?.message || err}`, "error");
    }
}

async function refreshBodyTypes() {
    try {
        const res = await api("/api/body-types");
        const list = (res && res.body_types) || [];
        bodyTypesCache = list;
        const box = $("body-types-list");
        const empty = $("body-types-empty");
        if (!box) return;
        closeRowMenu();
        box.innerHTML = "";
        if (!list.length) { if (empty) empty.hidden = false; return; }
        if (empty) empty.hidden = true;
        list.forEach((b) => box.appendChild(renderBodyTypeCard(b)));
    } catch (err) {
        log(`Could not load body types: ${err?.message || err}`, "error");
    }
}

function renderBodyTypeCard(b) {
    const card = document.createElement("div");
    card.className = "character-card";
    const thumb = document.createElement("div");
    thumb.className = "character-thumb";
    const _thumbSrc = b.thumbnail || b.reference_image || "";
    if (_thumbSrc) {
        resolveOutputUrl(_thumbSrc).then((r) => {
            if (r && r.url) {
                const img = document.createElement("img");
                img.className = "character-thumb";
                img.src = r.url;
                img.alt = b.name;
                thumb.replaceWith(img);
            }
        }).catch(() => {});
    }
    const info = document.createElement("div");
    info.className = "character-info";
    const nm = document.createElement("div");
    nm.className = "character-name";
    nm.textContent = b.name || "(unnamed)";
    const sub = document.createElement("div");
    sub.className = "character-sub";
    const bits = [];
    if (b.gender) bits.push(b.gender);
    if (b.base_family) bits.push(b.base_family);
    if (b.physique_loras && b.physique_loras.length) bits.push(`${b.physique_loras.length} physique LoRA(s)`);
    const _attrs = b.attributes || {};
    const _attrKeys = Object.keys(_attrs).filter((k) => _attrs[k]);
    if (_attrKeys.length) bits.push(_attrKeys.join(", "));
    else if (b.physique) bits.push(b.physique.slice(0, 80));
    sub.textContent = bits.join(" · ") || "no physique yet";
    info.appendChild(nm);
    info.appendChild(sub);
    const actions = document.createElement("div");
    actions.className = "character-actions-row";
    const mkBtn = (label, fn) => {
        const btn = document.createElement("button");
        btn.className = "btn btn-ghost btn-small";
        btn.textContent = label;
        btn.addEventListener("click", fn);
        return btn;
    };
    const isActive = b.id === activeBodyTypeId;
    actions.appendChild(mkBtn(isActive ? "★ Active" : "Set active", () => setActiveBodyType(isActive ? null : b.id), "Apply this body type by default"));
    actions.appendChild(mkBtn("Generate", () => generateWithBodyType(b), "Pre-fill the chat to generate with this body type"));
    actions.appendChild(mkBtn("Edit", () => openBodyTypeModal(b)));
    actions.appendChild(rowMoreButton(b.name || "(unnamed)", [
        { label: "Refine", title: "Design a refinement experiment", run: () => refineBodyType(b) },
        { label: "Revert", title: "Revert to the previous version", run: () => revertBodyType(b) },
        { label: "Export", title: "Download this body type as JSON", run: () => exportBodyType(b) },
        { label: "Duplicate", run: async () => {
            await api(`/api/body-types/${b.id}/duplicate`, { method: "POST" });
            await refreshBodyTypes();
        } },
        { label: "Delete", danger: true, run: async () => {
            if (!(await askUser({ title: `Delete body type "${b.name}"?`, confirmLabel: "Delete", danger: true }))) return;
            await api(`/api/body-types/${b.id}`, { method: "DELETE" });
            await refreshBodyTypes();
        } },
    ]));
    card.appendChild(thumb);
    card.appendChild(info);
    card.appendChild(actions);
    return card;
}

/* ---------- Characters: active selection, apply, refine, drift, revert, export ---------- */
let charactersCache = [];
let bodyTypesCache = [];
let activeCharacterId = null;
let activeBodyTypeId = null;

function setActiveCharacter(id) {
    activeCharacterId = id || null;
    try { localStorage.setItem("activeCharacterId", activeCharacterId || ""); } catch (e) { /* ignore */ }
    refreshCharacters();
}

function setActiveBodyType(id) {
    activeBodyTypeId = id || null;
    try { localStorage.setItem("activeBodyTypeId", activeBodyTypeId || ""); } catch (e) { /* ignore */ }
    refreshBodyTypes();
}

function generateWithCharacter(c) {
    switchView("chat");
    if (assistantPanelBridge) assistantPanelBridge(true);
    $("assistant-input").value = `Generate an image using my character "${c.name}". Keep the character's appearance, model stack, settings, and seed exactly as saved — vary only the scene.`;
    $("assistant-input").focus();
}

function refineCharacter(c) {
    switchView("chat");
    if (assistantPanelBridge) assistantPanelBridge(true);
    $("assistant-input").value = `Refine my character "${c.name}". Lead with LoRAs: first re-tune the LoRAs already attached to her, then search the recipe library for additional same-family LoRAs to attach, and only then adjust the prose. Propose the changes as an edit to the character.`;
    $("assistant-input").focus();
}

async function checkCharacterConsistency(c) {
    if (!c.reference_images || !c.reference_images.length) {
        toast("This character has no reference image yet — add one first.", "error");
        return;
    }
    const refRes = await resolveOutputUrl(c.reference_images[0]);
    const refUrl = refRes && refRes.url;
    const items = await fetchOutputsList(true);
    const latest = Array.isArray(items) && items.length ? items[0] : null;
    if (!refUrl || !latest) { toast("Need a reference image and a recent generation.", "error"); return; }
    const [refData, newData] = await Promise.all([
        downscaleImageToDataUrl(refUrl),
        downscaleImageToDataUrl(latest.url),
    ]);
    switchView("chat");
    if (assistantPanelBridge) assistantPanelBridge(true);
    $("assistant-input").value = `Compare these two images. Image 1 is the reference for my character "${c.name}"; image 2 is a new generation. Do they show the same person and the same physique? Rate the consistency and name any drift.`;
    if (sendAssistantMessageBridge) {
        pendingAssistantImageData = [refData, newData].filter(Boolean);
        if (!pendingAssistantImageData.length) pendingAssistantImageData = null;
        sendAssistantMessageBridge();
        pendingAssistantImageData = null;
    }
}

async function revertCharacter(c) {
    const hist = c.history || [];
    if (!hist.length) { toast("No previous versions to revert to.", "error"); return; }
    const last = hist[hist.length - 1];
    if (!(await askUser({ title: `Revert "${c.name}" to version ${last.version}?`, confirmLabel: "Revert" }))) return;
    // The list may have redrawn while the box was open: never revert to a version that was not shown.
    const now = charactersCache.find((x) => x.id === c.id);
    const nowLast = now && (now.history || []).slice(-1)[0];
    if (!nowLast || nowLast.version !== last.version) { toast("This character changed while the box was open. Nothing was reverted.", "error"); return; }
    const res = await api(`/api/characters/${c.id}/revert`, { method: "POST", body: JSON.stringify({}) });
    if (res && res.ok) { log(`Reverted ${c.name} to v${last.version}.`, "ok"); refreshCharacters(); }
    else toast(`Revert failed: ${(res && res.error) || "unknown"}`, "error");
}

/* Save text as a file. The desktop window has no ordinary downloads, so the app's own Save As window is used there.
   Resolves to the saved file's name, or "" when the user closed the window. */
window.crdSaveTextFile = async function (name, text) {
    const files = window.pywebview && window.pywebview.api && window.pywebview.api.files;
    if (files && files.save_text) {
        const res = await files.save_text(name, text);
        if (res && res.ok) return String(res.path || name).split(/[\\/]/).pop();
        if (res && res.cancelled) return "";
        throw new Error((res && res.error) || "the file could not be written");
    }
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
    return name;
};

async function exportTextFile(name, text, label) {
    try {
        const saved = await window.crdSaveTextFile(name, text);
        if (saved) toast(`Saved "${label || name}" as ${saved}.`, "success");
    } catch (err) {
        toast(`Export failed: ${err?.message || err}`, "error");
    }
}

function exportCharacter(c) {
    exportTextFile(`${c.id || "character"}.json`, JSON.stringify(c, null, 2), c.name);
}

async function addCharacterReference(c) {
    const items = await fetchOutputsList();
    if (!Array.isArray(items) || !items.length) { toast("No gallery images to pick from.", "error"); return; }
    const name = prompt(`Add which image as a reference for "${c.name}"? Type the filename:`, items[0].name);
    if (!name) return;
    const refs = (c.reference_images || []).slice();
    if (!refs.includes(name)) refs.push(name);
    const res = await api(`/api/characters/${c.id}`, { method: "POST", body: JSON.stringify({ reference_images: refs }) });
    if (res && res.ok) { log(`Added reference ${name} to ${c.name}.`, "ok"); refreshCharacters(); }
    else toast(`Add reference failed: ${(res && res.error) || "unknown"}`, "error");
}

function generateWithBodyType(b) {
    switchView("chat");
    if (assistantPanelBridge) assistantPanelBridge(true);
    $("assistant-input").value = `Generate an image using my body type "${b.name}". Keep the physique exactly as saved, sample within its ranges, let the free attributes vary, and use a fresh seed so it is a different person with the same body.`;
    $("assistant-input").focus();
}

function refineBodyType(b) {
    switchView("chat");
    if (assistantPanelBridge) assistantPanelBridge(true);
    $("assistant-input").value = `Refine my body type "${b.name}". Lead with LoRAs: first re-tune the LoRAs already attached to it, then search the recipe library for additional same-family LoRAs to attach, and only then adjust the prose. Propose the changes as an edit to the body type.`;
    $("assistant-input").focus();
}

async function revertBodyType(b) {
    const hist = b.history || [];
    if (!hist.length) { toast("No previous versions to revert to.", "error"); return; }
    const last = hist[hist.length - 1];
    if (!(await askUser({ title: `Revert "${b.name}" to version ${last.version}?`, confirmLabel: "Revert" }))) return;
    // The list may have redrawn while the box was open: never revert to a version that was not shown.
    const now = bodyTypesCache.find((x) => x.id === b.id);
    const nowLast = now && (now.history || []).slice(-1)[0];
    if (!nowLast || nowLast.version !== last.version) { toast("This body type changed while the box was open. Nothing was reverted.", "error"); return; }
    const res = await api(`/api/body-types/${b.id}/revert`, { method: "POST", body: JSON.stringify({}) });
    if (res && res.ok) { log(`Reverted ${b.name} to v${last.version}.`, "ok"); refreshBodyTypes(); }
    else toast(`Revert failed: ${(res && res.error) || "unknown"}`, "error");
}

function exportBodyType(b) {
    exportTextFile(`${b.id || "body_type"}.json`, JSON.stringify(b, null, 2), b.name);
}

function initCharacters() {
    renderCharacterAttrGrid();
    const wire = (id, fn) => { const el = $(id); if (el) el.addEventListener("click", fn); };
    wire("btn-character-new", () => openCharacterModal(null));
    wire("character-close", closeCharacterModal);
    wire("character-cancel", closeCharacterModal);
    wire("character-save", saveCharacter);
    wire("character-randomize-name", randomizeCharacterName);
    wire("btn-body-type-new", () => openBodyTypeModal(null));
    wire("body-type-close", closeBodyTypeModal);
    wire("body-type-cancel", closeBodyTypeModal);
    wire("body-type-save", saveBodyType);
    wire("body-type-randomize-name", randomizeBodyTypeName);
    wire("body-type-lora-add", () => addPhysiqueLoraRow("body-type-physique-loras", {}));
    wire("body-type-lora-search-btn", () => searchPhysiqueLoras("body-type-lora-search", "body-type-lora-results", "body-type-physique-loras"));
    try {
        activeCharacterId = localStorage.getItem("activeCharacterId") || null;
        activeBodyTypeId = localStorage.getItem("activeBodyTypeId") || null;
    } catch (e) { /* ignore */ }
    refreshCharacters();
    refreshBodyTypes();
}

async function queueJobAction(act, jobId) {
    try {
        if (act === "cancel") {
            const res = await api(`/api/queue/${jobId}/cancel`, { method: "POST" });
            if (res && res.ok) { toast("Job cancelled.", "ok"); log(`Queue job ${jobId} cancelled.`, "ok"); }
            else { toast(`Cancel failed: ${(res && res.error) || "unknown"}`, "error"); }
        } else if (act === "remove") {
            const res = await api(`/api/queue/${jobId}`, { method: "DELETE" });
            if (res && res.ok) { toast("Job removed.", "ok"); log(`Queue job ${jobId} removed.`, "ok"); }
            else { toast(`Remove failed: ${(res && res.error) || "unknown"}`, "error"); }
        } else if (act === "up") {
            const pending = state.queue.filter((j) => j.status === "pending").map((j) => j.job_id);
            const i = pending.indexOf(jobId);
            if (i > 0) {
                [pending[i - 1], pending[i]] = [pending[i], pending[i - 1]];
                const res = await api("/api/queue/reorder", { method: "POST", body: JSON.stringify({ job_ids: pending }) });
                if (!(res && res.ok)) { toast(`Reorder failed: ${(res && res.error) || "unknown"}`, "error"); }
            }
        }
    } catch (err) {
        toast(`Queue action failed: ${err?.message || err}`, "error");
    }
    refreshQueue();
}

async function clearFinishedQueue() {
    const sid = window.crdSessionId() || await ownSessionId();
    if (!sid) { toast("No session is open — nothing was cleared.", "error"); return; }
    try {
        const res = await api(withSid("/api/queue/clear", sid), { method: "POST" });
        if (res && res.ok) { toast(`Cleared ${res.removed || 0} finished job(s).`, "ok"); }
        else { toast(`Clear failed: ${(res && res.error) || "unknown"}`, "error"); }
    } catch (err) {
        toast(`Clear failed: ${err?.message || err}`, "error");
    }
    refreshQueue();
}

/* Mods_to_make.md line 11 (2026-09-27): cancel EVERY queued/running job in one
   click. The pod is left running (the user can terminate it, or the queue-drain
   auto-terminate fires once nothing is left). */
async function cancelAllQueue() {
    const sid = window.crdSessionId() || await ownSessionId();
    if (!sid) { toast("No session is open — nothing was cancelled.", "error"); return; }
    try {
        const res = await api(withSid("/api/queue/cancel-all", sid), { method: "POST" });
        if (res && res.ok) { toast(`Cancelled ${res.cancelled || 0} queued job(s).`, "ok"); }
        else { toast(`Cancel all failed: ${(res && res.error) || "unknown"}`, "error"); }
    } catch (err) {
        toast(`Cancel all failed: ${err?.message || err}`, "error");
    }
    refreshQueue();
}

/* ---------------- Gallery ---------------- */

/* ---------------- Structured feedback modal ---------------- */

let feedbackCriteria = [];  // loaded from /api/tracking/criteria

async function loadFeedbackCriteria() {
    try {
        const res = await api("/api/tracking/criteria");
        feedbackCriteria = Array.isArray(res.criteria) ? res.criteria : [];
    } catch (err) {
        log(`[Dashboard] Could not load feedback criteria: ${err?.message || err}`, "err");
        feedbackCriteria = [];
    }
}

/* Size an image to fit the largest possible rectangle inside the viewport
   while leaving room for a fixed-width form panel beside it (the Rate window's
   dynamic aspect-ratio logic, shared by the feedback, import, and edit modals).
   The pane then hugs the image with zero empty space and zero cropping.
   `panelWidth` is the width reserved for the form column beside the image. */
function sizeImageToFit(img, panelWidth = 420) {
    const maxH = window.innerHeight * 0.80;  // leave room for header/overlay
    const maxW = Math.max(320, window.innerWidth * 0.96 - panelWidth);
    const ratio = img.naturalWidth / img.naturalHeight;
    let h = maxH;
    let w = h * ratio;
    if (w > maxW) { w = maxW; h = w / ratio; }
    img.style.width = `${Math.round(w)}px`;
    img.style.height = `${Math.round(h)}px`;
    return { w: Math.round(w), h: Math.round(h), ratio };
}

/* Open the rating pane for a given output image (user request 2026-09-20:
   the rating UI lives INSIDE the image viewer as a right-side panel — there
   is no separate rating window anymore). `existing` (optional) is a
   previously saved feedback object used to pre-fill the text box. */
async function openFeedbackModal(output, url, existing) {
    const base = String(output).replace(/\\/g, "/").split("/").pop();
    let idx = galleryItems.findIndex((it) => it.name === base);
    if (idx < 0) {
        // The gallery may be stale (e.g. right after a generation) — refresh
        // once and look again before giving up.
        await refreshGallery();
        idx = galleryItems.findIndex((it) => it.name === base);
    }
    if (idx < 0 && url) {
        // The gallery does not know this image yet — add a temporary entry so
        // the viewer can display it (it disappears on the next gallery
        // refresh, which always rebuilds the list from the API).
        galleryItems.push({ name: base, url: String(url).split("?")[0], mtime: 0, feedback: existing });
        idx = galleryItems.length - 1;
        log(`[Dashboard] Rating an image the gallery does not list yet — added a temporary viewer entry for ${base}.`);
    }
    if (idx < 0) {
        log(`[Dashboard] Could not open the rating pane for ${output}: image not found and no URL given.`, "warn");
        return;
    }
    openViewer(idx, { openRate: true, existingFeedback: existing });
}

/* Render the feedback criteria as a scannable 2-column list in the feedback
   window (user mandate 2026-09-20: text-only feedback — the list gives the
   user ideas for what to write about; nothing is rated).
   VIDEO CRITERIA (user mandate 2026-11-28): the motion criteria carry media
   "video" and are shown ONLY when the open item is a clip; every other
   criterion applies to both, so a still image never shows the motion list. */
function renderFeedbackCriteria(isVideo) {
    const box = $("feedback-criteria");
    if (!box) return;
    box.replaceChildren();
    const all = Array.isArray(feedbackCriteria) ? feedbackCriteria : [];
    const list = all.filter((c) => (isVideo ? true : (c && c.media !== "video")));
    if (!list.length) return;
    const half = Math.ceil(list.length / 2);
    const cols = [document.createElement("div"), document.createElement("div")];
    cols[0].className = "feedback-criteria-col";
    cols[1].className = "feedback-criteria-col";
    list.forEach((c, i) => {
        const item = document.createElement("div");
        item.className = "feedback-criteria-item";
        item.textContent = c.label || c.key || "?";
        cols[i < half ? 0 : 1].appendChild(item);
    });
    for (const col of cols) box.appendChild(col);
}

async function submitFeedback() {
    const output = viewerRateOutput || "";
    const note = $("feedback-note").value.trim();
    if (!output) {
        toast("No image is selected for rating.", "error");
        return;
    }
    try {
        await api("/api/tracking/feedback", {
            method: "POST",
            body: JSON.stringify({ output, note }),
        });
        log(`[Dashboard] Feedback saved for ${output}${note ? `: "${note}"` : " (empty note)"}`, "ok");
        toast("Thanks! Your feedback teaches the AI what you like.", "success");
        // Update the in-memory item so the Details pane shows the new note
        // immediately (the next gallery refresh makes it authoritative).
        const base = String(output).replace(/\\/g, "/").split("/").pop();
        const item = galleryItems.find((it) => it.name === base);
        if (item) item.feedback = { note, ts: Math.floor(Date.now() / 1000) };
        viewerCloseRate();
        if (viewerDetailsOpen) renderViewerDetails();

        // CONSENT MODEL (user mandate 2026-08-25): submitting feedback IS the
        // explicit trigger to share that ONE episode with the AI. Nothing is
        // ever attached automatically — default chats see guidelines + app
        // state only. Fetch the episode and hand it over as a single message.
        try {
            const ep = await api(`/api/tracking/episode/${encodeURIComponent(output)}`);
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
            // FEEDBACK → AI FLOW (user mandate 2026-09-22): submitting feedback
            // must close the image viewer, open the AI agent panel, and send
            // the episode as the next message. The panel opener + sender are
            // init()-scoped, so they are reached through the bridges (a direct
            // call threw "sendAssistantMessage is not defined" — seen live
            // 2026-09-21 05:17 + 19:50).
            // INCLUDE-IMAGE (user request 2026-09-24): the rate pane's checkbox
            // lets the user attach the PICTURE itself (downscaled data-URL, the
            // same mechanism as the Ask-AI pane) so the AI can see the image
            // while reading the feedback. OFF by default; disabled for videos.
            const chk = $("feedback-include-image");
            const includeImage = !!(chk && !chk.disabled && chk.checked) && item && !/\.(mp4|webm)$/i.test(item.name);
            let imageData = null;
            if (includeImage) {
                imageData = await downscaleImageToDataUrl(item.url);
                if (imageData) parts.push("the PICTURE itself is ATTACHED below — look at it while reading this feedback");
            }
            closeViewer();
            if (assistantPanelBridge) assistantPanelBridge(true);
            $("assistant-input").value =
                "[FEEDBACK EPISODE — attached because you just submitted feedback on this image; that submission is the user's consent to share THIS ONE episode. Process it per the META-GUIDELINES and propose edit action(s) (target: guidelines) in your reply, naming this file in the episodes field.]\n\n" +
                parts.join("\n");
            if (sendAssistantMessageBridge) {
                pendingAssistantImageData = imageData;
                sendAssistantMessageBridge();
                pendingAssistantImageData = null;
                log(`[Dashboard] Feedback episode for ${output} sent to the assistant (user-triggered${imageData ? ", image attached" : ""}).`, "ok");
            } else {
                log(`[Dashboard] Feedback episode for ${output} prepared but the assistant sender is not ready yet (init not finished) — the text is in the AI input box.`, "warn");
            }
        } catch (epErr) {
            log(`[Dashboard] Could not attach feedback episode for ${output}: ${epErr?.message || epErr}`, "err");
        }
    } catch (err) {
        log(`[Dashboard] Feedback save failed: ${err?.message || err}`, "err");
        toast(`Could not save feedback: ${err?.message || err}`, "error");
    }
}

/* Convert a local output path (as sent by the backend) into a web URL the
   gallery can display. The backend sends absolute paths like
   ".../outputs/2026-08-25/015025_....png"; we map that to /outputs/... */
function outputUrlFromPath(path) {
    const m = String(path).match(/outputs[\\/](.+)$/);
    if (!m) return "";
    return "/outputs/" + m[1].replace(/\\/g, "/");
}

/* SMALL PREVIEW URL for an output path (fix 2026-11-25): the gallery, the
   Current Generations panel and the viewer strip load this cached JPEG instead
   of the full-resolution file, so a tile never pulls a multi-MB image. */
function thumbUrlFromPath(path) {
    const m = String(path).match(/outputs[\\/]([^\\/]+)[\\/]([^\\/]+)$/);
    if (!m) return "";
    return `/api/outputs/thumb?date=${encodeURIComponent(m[1])}&name=${encodeURIComponent(m[2])}`;
}

/* Resolve a bare output filename (e.g. "140500_....png") to its full dated
   URL by querying the gallery, and return any embedded feedback too. The AI
   only knows the filename, but the file lives in /outputs/YYYY-MM-DD/. */
async function resolveOutputUrl(name) {
    const base = String(name).replace(/\\/g, "/").split("/").pop();
    try {
        // Use the list already in memory first; only a miss (a brand-new picture)
        // asks the server, and then for a guaranteed-fresh list.
        let hit = (galleryItems || []).find((it) => it.name === base);
        if (!hit) {
            const items = await fetchOutputsList(true);
            hit = items.find((it) => it.name === base);
        }
        if (hit) return { url: `${hit.url}?v=${hit.mtime || 0}`, feedback: hit.feedback };
    } catch (err) {
        log(`[Dashboard] Could not resolve output URL for ${name}: ${err?.message || err}`, "warn");
    }
    return { url: "", feedback: undefined };
}

let galleryItems = [];  // last-loaded /api/outputs list — powers the viewer
// ONE LIST REQUEST AT A TIME (user request 2026-12-13): several parts of the app
// asked for the whole outputs list at the same instant (the log showed two
// requests per refresh). Callers that do not need a brand-new list now share the
// request that is already in flight; `fresh` forces a new one.
let _outputsListInflight = null;
function fetchOutputsList(fresh = false, caller = "app") {
    if (_outputsListInflight && !fresh) return _outputsListInflight;
    const p = api(`/api/outputs?caller=${encodeURIComponent(caller)}`).finally(() => {
        if (_outputsListInflight === p) _outputsListInflight = null;
    });
    _outputsListInflight = p;
    return p;
}
// GALLERY TABS + FAVORITES (Mods_to_make.md lines 25/27, 2026-09-28).
let galleryTab = "gallery";              // gallery | favorites | experiments | training | all
let galleryFavorites = new Set();        // starred filenames
let galleryExperimentFiles = new Set();  // filenames that belong to an experiment
// PAGED GALLERY RENDER (fix 2026-11-25, report "CPU usage"): building a tile
// (with ~6 action buttons) for every output is ~10k DOM nodes on a large
// library, rebuilt on every refresh. Only GALLERY_PAGE tiles render at once,
// with a "Show more" button; thumbnails keep each tile cheap.
const GALLERY_PAGE = 60;
let galleryVisible = [];       // the filtered items for the current tab
let galleryRenderLimit = GALLERY_PAGE;

async function refreshGallery() {
    // METADATA CACHE INVALIDATION (fix 2026-09-21, seen live in the 18:46
    // experiment): viewerMetaCache was fetched ONCE and never reset, so images
    // generated AFTER the first fetch showed "No recipe metadata found" in the
    // Details pane (the cache had no entry for them). The gallery refreshes
    // after every generation, so resetting the cache here makes the next
    // ensureViewerMeta() re-fetch fresh metadata that includes the new image.
    const _tR0 = performance.now();
    let _tList = 0, _tFav = 0, _tExp = 0;
    try {
        const items = await fetchOutputsList(false, "app-gallery");
        _tList = performance.now() - _tR0;
        galleryItems = Array.isArray(items) ? items : [];
        // Load favorites + experiment membership for the tabs (lines 25/27).
        const _tF0 = performance.now();
        try {
            const favRes = await api("/api/gallery/favorites");
            galleryFavorites = new Set(Array.isArray(favRes?.favorites) ? favRes.favorites : []);
        } catch (e) { /* keep the previous set */ }
        _tFav = performance.now() - _tF0;
        const _tE0 = performance.now();
        try {
            const expRes = await api("/api/experiments");
            const groups = Array.isArray(expRes?.groups) ? expRes.groups : [];
            const files = new Set();
            for (const g of groups) {
                for (const im of (Array.isArray(g.images) ? g.images : [])) {
                    if (im && im.filename) files.add(String(im.filename));
                }
            }
            galleryExperimentFiles = files;
        } catch (e) { /* keep the previous set */ }
        _tExp = performance.now() - _tE0;
        galleryVisible = galleryItems.filter((it) => {
            const isFav = galleryFavorites.has(it.name);
            const isExp = galleryExperimentFiles.has(it.name);
            const isTrain = !!it.training;
            if (galleryTab === "favorites") return isFav;
            if (galleryTab === "experiments") return isExp;
            if (galleryTab === "training") return isTrain;
            if (galleryTab === "gallery") return !isExp && !isTrain;
            return true;  // "all"
        });
        const _tD0 = performance.now();
        renderGalleryList();
        const _tDraw = performance.now() - _tD0;
        log(`[Dashboard] Gallery refresh timing: list ${Math.round(_tList)} ms, favorites ${Math.round(_tFav)} ms, experiments ${Math.round(_tExp)} ms, drawing ${Math.round(_tDraw)} ms, total ${Math.round(performance.now() - _tR0)} ms; ${galleryItems.length} file(s), ${galleryVisible.length} in the "${galleryTab}" tab, ${Math.min(galleryVisible.length, galleryRenderLimit)} tile(s) drawn.`);
    } catch (err) {
        log(`Gallery refresh failed: ${err.message}`, "err");
    }
}

/* RENDER the gallery grid in bounded pages (fix 2026-11-25, reports "Image
   display issues" + "CPU usage"): only galleryRenderLimit tiles are built, each
   loading a small cached thumbnail, plus a "Show more" button for the rest. */
function renderGalleryList() {
    const gallery = $("gallery");
    if (!gallery) return;
    gallery.replaceChildren();
    const visible = galleryVisible;
    $("gallery-empty").classList.toggle("visible", visible.length === 0);
    visible.slice(0, galleryRenderLimit).forEach((item) => {
            const idx = galleryItems.indexOf(item);
            // Each tile loads a small cached thumbnail; the full-resolution file
            // is opened only in the viewer.
            const bustUrl = `${item.url}?v=${item.mtime || 0}`;
            const thumbUrl = item.thumb ? `${item.thumb}&v=${item.mtime || 0}` : bustUrl;
            const wrap = document.createElement("div");
            wrap.className = "gallery-item";
            if (/\.(mp4|webm)$/i.test(item.name)) {
                const vid = document.createElement("video");
                vid.src = bustUrl; vid.muted = true;
                vid.controls = true;
                vid.preload = "metadata";
                vid.title = item.name;
                vid.addEventListener("click", () => openViewer(idx));
                wrap.appendChild(vid);
            } else {
                const img = document.createElement("img");
                // loading MUST precede src, or the browser ignores it and fetches
                // every tile at once (same ordering bug as the viewer strip).
                img.loading = "lazy";
                img.src = thumbUrl;
                img.alt = item.name;
                img.addEventListener("click", () => openViewer(idx));
                wrap.appendChild(img);
            }
            // Gallery action buttons (2026-09-22): open in Explorer, save a
            // copy, delete from local storage. stopPropagation keeps them from
            // opening the viewer.
            const actions = document.createElement("div");
            actions.className = "gallery-actions";
            const mkBtn = (icon, title, fn) => {
                const b = document.createElement("button");
                b.type = "button";
                b.className = "gallery-action-btn";
                b.title = title;
                b.textContent = icon;
                b.addEventListener("click", (ev) => { ev.stopPropagation(); fn(); });
                return b;
            };
            // CHECKBOX (Mods_to_make.md line 27, 2026-09-28): a placeholder at the
            // TOP of the menu — selection actions will be implemented later.
            const chk = document.createElement("label");
            chk.className = "gallery-menu-check";
            chk.title = "Select (actions coming soon)";
            const chkInput = document.createElement("input");
            chkInput.type = "checkbox";
            chkInput.addEventListener("click", (ev) => ev.stopPropagation());
            chk.appendChild(chkInput);
            actions.appendChild(chk);
            // STAR (Mods_to_make.md line 27): toggle this image in favorites.
            const isFav = galleryFavorites.has(item.name);
            const starBtn = mkBtn(isFav ? "★" : "☆", isFav ? "Remove from favorites" : "Add to favorites", () => toggleGalleryFavorite(item.name));
            if (isFav) starBtn.classList.add("starred");
            actions.appendChild(starBtn);
            actions.appendChild(mkBtn("📁", "Open in File Explorer", () => openOutputFolder(item.name)));
            actions.appendChild(mkBtn("⬇", "Save a copy…", () => saveOutputCopy(item.name)));
            actions.appendChild(mkBtn("🗑", "Delete from local storage", () => deleteOutput(item.name)));
            if (!/\.(mp4|webm)$/i.test(item.name)) {
                actions.appendChild(mkBtn("🎬", "Make a video from this image", () => animateImageToVideo(item.name)));
                const isPub = !!(window.__civitaiPublished && window.__civitaiPublished.has(item.name));
                const pubBtn = mkBtn(
                    isPub ? "⬆ ✓" : "⬆",
                    isPub ? "Already published to Civitai — click to publish again" : "Upload to Civitai (creates a public post)",
                    () => publishToCivitai(item.name)
                );
                pubBtn.classList.add("civitai-pub-btn");
                pubBtn.dataset.pubName = item.name;
                if (isPub) pubBtn.classList.add("published");
                actions.appendChild(pubBtn);
            }
            wrap.appendChild(actions);
            gallery.appendChild(wrap);
        });
    if (visible.length > galleryRenderLimit) {
        const more = document.createElement("button");
        more.type = "button";
        more.className = "gallery-show-more";
        more.textContent = `Show more (${visible.length - galleryRenderLimit} remaining)`;
        more.addEventListener("click", () => { galleryRenderLimit += GALLERY_PAGE; renderGalleryList(); });
        gallery.appendChild(more);
    }
    log(`Gallery showing ${Math.min(galleryRenderLimit, visible.length)} of ${visible.length} item(s) (tab: ${galleryTab}).`);
}

/* GALLERY TAB SWITCH (Mods_to_make.md line 25, 2026-09-28). */
function setGalleryTab(tab) {
    galleryTab = tab || "gallery";
    galleryRenderLimit = GALLERY_PAGE;  // a new tab starts from the first page
    document.querySelectorAll(".gallery-tab").forEach((b) => {
        b.classList.toggle("active", b.dataset.tab === galleryTab);
    });
    refreshGallery();
}

/* STAR / UNSTAR one gallery image (Mods_to_make.md line 27, 2026-09-28). */
async function toggleGalleryFavorite(name) {
    try {
        const res = await api("/api/gallery/favorites/toggle", {
            method: "POST",
            body: JSON.stringify({ name }),
        });
        if (res && res.ok) {
            galleryFavorites = new Set(Array.isArray(res.favorites) ? res.favorites : []);
            log(`[Dashboard] ${res.favorited ? "Starred" : "Unstarred"} ${name}.`, "ok");
            refreshGallery();
        } else {
            toast(`Could not update favorites: ${(res && res.error) || "unknown error"}`, "error");
        }
    } catch (err) {
        toast(`Could not update favorites: ${err?.message || String(err)}`, "error");
    }
}

/* Gallery file actions (2026-09-22): open in Explorer, save a copy, delete. */
async function openOutputFolder(name) {
    try {
        await api("/api/outputs/open-folder", { method: "POST", body: JSON.stringify({ name }) });
        log(`[Dashboard] Opened Explorer for ${name}.`);
    } catch (err) {
        toast(`Could not open the folder: ${err?.message || err}`, "err");
    }
}

/* ATTACH A GENERATED OUTPUT TO THE CHAT (report "Menu for images in current
   generations", 2026-11-25): the "+" button on a finished result copies the
   output into the reference store and adds it to the chat's attachment tray, so
   the AI can use it (refine, animate, or reference) on the next message. The
   reference store is image-only, so this is never offered for a video. */
async function attachOutputToChat(name) {
    try {
        const res = await api("/api/reference-images/from-output", { method: "POST", body: JSON.stringify({ name }) });
        if (!res || !res.filename) throw new Error((res && res.error) || "the copy could not be made");
        addAttachment([res.filename], "reference", name, "image");
        log(`[Dashboard] Attached output ${name} to the chat as reference ${res.filename}.`, "ok");
        toast("Attached to the chat — it is now in the message tray.");
    } catch (err) {
        toast(`Could not attach that image to the chat: ${err?.message || err}`, "error");
    }
}

/* UPLOAD TO CIVITAI (user decision 2026-11-24): publish one image or video as a
   public Civitai post. An image file already carries its models/settings metadata,
   so Civitai's own parser fills the post. For a video the server reads the saved
   recipe and fills the prompt, settings and models through a browser upload, which
   can take minutes (no time limit here). */
const civitaiPublishing = new Set();
window.__civitaiPublished = window.__civitaiPublished || new Map();
window.markCivitaiPublished = function (name, info) {
    if (!name) return;
    window.__civitaiPublished.set(name, info || { published_at: Date.now() / 1000 });
    window.dispatchEvent(new CustomEvent("civitai-published-changed", { detail: { name, info } }));
};
(function loadCivitaiPublishedInit() {
    if (window.__civitaiPublishedLoaded) return;
    api("/api/civitai/published").then((r) => {
        const pub = (r && r.published) || {};
        for (const [k, v] of Object.entries(pub)) window.__civitaiPublished.set(k, v);
        window.__civitaiPublishedLoaded = true;
        window.dispatchEvent(new CustomEvent("civitai-published-changed", { detail: { loaded: true } }));
    }).catch(() => {});
})();
window.addEventListener("civitai-published-changed", () => {
    document.querySelectorAll(".civitai-pub-btn[data-pub-name]").forEach((btn) => {
        const n = btn.dataset.pubName;
        if (!n) return;
        const isPub = window.__civitaiPublished.has(n);
        btn.classList.toggle("published", isPub);
        btn.textContent = isPub ? "⬆ ✓" : "⬆";
        btn.title = isPub ? "Already published to Civitai — click to publish again" : "Upload to Civitai (creates a public post)";
    });
});
window.isCivitaiPublishing = (name) => civitaiPublishing.has(name);
/* The one publish path for every button. Never throws; returns
   {ok, post_url, error, needsLogin, busy, unknown, draft_url, warnings, alreadyRunning}.
   opts.quiet: no toasts (the batch window shows the result itself). */
async function publishToCivitai(name, opts) {
    const quiet = !!(opts && opts.quiet);
    const say = (message, kind) => { if (!quiet) toast(message, kind); };
    const out = {
        ok: false, post_url: "", error: "", needsLogin: false, busy: false,
        unknown: false, draft_url: "", warnings: [], alreadyRunning: false,
    };
    if (civitaiPublishing.has(name)) {
        log(`[Dashboard] ${name} is already being published to Civitai — waiting for that upload.`);
        say(`${name} is already being published to Civitai.`);
        out.alreadyRunning = true;
        out.error = "This file is already being published.";
        return out;
    }
    const isVideo = /\.(mp4|webm|mov)$/i.test(name);
    const changed = () => window.dispatchEvent(new CustomEvent("civitai-publishing-changed", { detail: { name } }));
    civitaiPublishing.add(name);
    changed();
    say(`Uploading ${name} to Civitai…`);
    log(`[Dashboard] Publishing ${name} to Civitai as a public post (${isVideo ? "video upload, this can take minutes" : "its metadata supplies the models and settings"}).`);
    try {
        const res = await api(isVideo ? "/api/civitai/publish-video" : "/api/civitai/publish", {
            method: "POST",
            body: JSON.stringify(isVideo ? { filename: name } : { name }),
        });
        out.ok = !!(res && res.ok);
        out.post_url = (res && res.post_url) || "";
        out.warnings = (isVideo && res && res.warnings) || [];
        if (out.ok) {
            window.markCivitaiPublished(name, { post_url: out.post_url, post_id: res.post_id || "" });
            say(`Published on Civitai: ${out.post_url || "(no link returned)"}`);
            log(`[Dashboard] Civitai post for ${name} published: ${out.post_url || "(no link)"} — ${(res.resources || []).length} model resource(s) attached.`, "ok");
            if (out.warnings.length) {
                say(`Published, but note: ${out.warnings.join(" ")}`, "error");
                log(`[Dashboard] Civitai publish warnings for ${name}: ${out.warnings.join(" | ")}`, "err");
            }
        } else {
            out.needsLogin = !!(res && res.needsLogin);
            out.busy = !!(res && res.busy);
            out.unknown = !!(res && res.unknown);
            out.draft_url = (res && res.draft_url) || "";
            out.error = (res && res.error) || "unknown error";
        }
    } catch (err) {
        out.error = err?.message || String(err);
        // A dropped connection during a video upload leaves the outcome unknown.
        out.unknown = isVideo && err instanceof TypeError;
    } finally {
        civitaiPublishing.delete(name);
        changed();
    }
    if (!out.ok) {
        const draft = out.draft_url ? ` A draft was left on Civitai: ${out.draft_url}` : "";
        let message = `Civitai upload failed: ${out.error}${draft}`;
        if (out.needsLogin) message = "Please sign in to Civitai Red in the Chrome window, then publish again.";
        else if (out.unknown) message = `Civitai may have published it: check your Civitai profile before trying again.${draft}`;
        else if (out.busy) message = `Another upload is running: ${out.error}`;
        say(message, "error");
        log(`[Dashboard] Civitai publish for ${name} did not complete (${out.unknown ? "result unknown" : "not published"}): ${out.error}${draft}`, "err");
    }
    return out;
}

async function saveOutputCopy(name) {
    // Desktop app: native Save As dialog via the pywebview bridge.
    if (window.pywebview && window.pywebview.api && window.pywebview.api.files && window.pywebview.api.files.save_output) {
        try {
            const res = await window.pywebview.api.files.save_output(name);
            if (res && res.ok) {
                toast(`Saved a copy to ${res.path}`);
                log(`[Dashboard] Saved a copy of ${name} to ${res.path}.`);
            } else if (res && res.cancelled) {
                log(`[Dashboard] Save-as cancelled for ${name}.`);
            } else {
                toast(`Save failed: ${(res && res.error) || "unknown error"}`, "err");
            }
            return;
        } catch (err) {
            toast(`Save failed: ${err?.message || err}`, "err");
            return;
        }
    }
    // Browser fallback: download the file via the backend endpoint.
    try {
        const resp = await fetch("/api/outputs/download", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ name }),
        });
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const blob = await resp.blob();
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = name;
        document.body.appendChild(link);
        link.click();
        link.remove();
        URL.revokeObjectURL(url);
        toast(`Downloading ${name}…`);
    } catch (err) {
        toast(`Download failed: ${err?.message || err}`, "err");
    }
}

async function deleteOutput(name, rowEl) {
    if (!(await askUser({ title: `Delete "${name}" from local storage?`, text: "This cannot be undone.", confirmLabel: "Delete", danger: true }))) return;
    try {
        await api("/api/outputs", { method: "DELETE", body: JSON.stringify({ name }) });
        toast(`Deleted ${name}`);
        log(`[Dashboard] Deleted output ${name}.`);
        // Remove the inline card from the current-generations panel at once
        // (report "Image deletion", 2026-11-27): refreshGallery() only rebuilds
        // the gallery view, so the chat panel's card stayed until a reload.
        if (rowEl && rowEl.parentNode) rowEl.parentNode.removeChild(rowEl);
        await refreshGallery();
    } catch (err) {
        toast(`Delete failed: ${err?.message || err}`, "err");
    }
}

/* ---------------- Image viewer (2026-09-20) ----------------
   A full-screen lightbox that reuses the feedback modal's shell. Clicking a
   gallery image opens it here instead of a new browser tab. All controls are
   mouse-only (no keyboard shortcuts — typing in the rate pane must never
   trigger a viewer action). */

let viewerIndex = -1;            // current position in galleryItems
// VIEWER SOURCE (user report 2026-11-27): the viewer can browse the GALLERY or
// a MESSAGE'S ATTACHED PICTURES. "gallery" uses galleryItems; "attachment" uses
// viewerAttachItems (each attached file is its own page).
let viewerSource = "gallery";
let viewerAttachItems = [];
function viewerList() { return viewerSource === "attachment" ? viewerAttachItems : galleryItems; }
let viewerZoom = 1.0;            // 1 = fit-to-window
let viewerPanX = 0, viewerPanY = 0;
let viewerRotation = 0;          // degrees, 0/90/180/270 (Mods_to_make.md line 5)
let viewerIsVideo = false;
let viewerDetailsOpen = false;
// EXPERIMENT VIEWER (user decision 2026-09-25): a full-screen window that
// shows the WHOLE experiment (every run's images) + its info + the AI Vision
// analysis conversation. It REPLACES the old compare pane + split view.
let expViewerOpen = false;       // the Experiment Viewer overlay is open
let expViewerGroup = null;       // the FULL group object (all runs) currently shown
let expAnalyzeGroupId = "";      // which group the analysis conversation belongs to
let expAnalyzeHistory = [];      // the Experiment Viewer's AI Vision conversation
let expAnalyzeBusy = false;      // a streaming turn is in flight
let expAnalyzeImages = [];       // data URLs re-attached on every analysis turn
let viewerStripHidden = false;   // persisted in localStorage
let viewerMetaCache = [];        // per-picture details rows (fetched one picture at a time from /api/outputs/details)
const viewerMetaInflight = new Map();  // picture name -> the details request in flight (no duplicate requests)
const viewerMetaFailed = new Set(); // names whose details could not be read (shows Retry)
let viewerMetaRefreshedFor = ""; // image name we last force-refreshed metadata for (loop guard)
let viewerRateOutput = "";       // which image the rate pane saves against
let viewerDragging = false;
let viewerDragStartX = 0, viewerDragStartY = 0;
let viewerDragPanX = 0, viewerDragPanY = 0;

function viewerMedia() {
    return viewerIsVideo ? $("viewer-video") : $("viewer-image");
}

/* ANIMATE from the viewer (user mandate 2026-11-24): make a video that starts
   from the image currently open in the viewer. */
function viewerAnimate() {
    const item = viewerList()[viewerIndex];
    if (!item || viewerIsVideo) return;
    animateImageToVideo(item.name);
}

/* The viewer's INSTANT preview size (user decision 2026-11-25, report "Image
   display issues pt 2"): a 360 px tile thumbnail looked soft stretched on the
   big viewer stage, so the viewer asks the server for a larger preview while
   the full-size file downloads. Tiles keep the small 360 px thumbnail. */
const VIEWER_PREVIEW_SIZE = 1280;

/* GALLERY ENTRY POINT (existing callers): opens the viewer over the gallery. */
function openViewer(index, opts = {}) {
    viewerSource = "gallery";
    viewerAttachItems = [];
    return _openViewer(index, opts);
}

/* ATTACHMENT ENTRY POINT (user report 2026-11-27): open the FULL viewer over a
   message's attached pictures; each attached file is its own page. */
function openAttachmentViewer(items, index) {
    if (!Array.isArray(items) || !items.length) return;
    // New look: attached pictures open in the After Hours viewer (view-only), like every other picture.
    if (window.AH && window.AH.isOn && window.AH.isOn() && window.AHG && typeof window.AHG.openAttachments === "function") {
        try { if (window.AHG.openAttachments(items, index)) return; } catch (e) { console.warn("[Viewer] New viewer could not open the attachment, using the classic one:", e); }
    }
    viewerSource = "attachment";
    viewerAttachItems = items;
    return _openViewer(index);
}

function _openViewer(index, opts = {}) {
    const _items = viewerList();
    if (!_items.length) return;
    const _tOpen0 = performance.now();
    const rateWasOpen = !$("viewer-rate-pane").hidden;
    // DETAILS PANE PERSISTS ACROSS NAVIGATION (Mods_to_make.md line 7, 2026-09-27):
    // switching images must NOT close the Details pane — it should stay open and
    // update with the NEW image's info so metadata can be compared quickly. The
    // reset block below always closes it, so remember the state and re-open it at
    // the end (mirrors how the Rate pane survives navigation via rateWasOpen).
    const detailsWasOpen = viewerDetailsOpen;
    viewerIndex = Math.max(0, Math.min(index, _items.length - 1));
    const item = _items[viewerIndex];
    const bustUrl = `${item.url}?v=${item.mtime || 0}`;
    viewerIsVideo = /\.(mp4|webm)$/i.test(item.name);
    const img = $("viewer-image");
    const vid = $("viewer-video");
    img.hidden = viewerIsVideo;
    vid.hidden = !viewerIsVideo;
    const animateBtn = $("viewer-animate");
    if (animateBtn) animateBtn.hidden = viewerIsVideo;
    if (viewerIsVideo) {
        vid.src = bustUrl;
        vid.title = item.name;
        // Re-fit once the media dimensions are known (fix 2026-09-21: the
        // first fit ran before the media loaded, so naturalWidth was 0 and
        // the image/video was stretched to fill the stage).
        vid.onloadedmetadata = () => applyViewerTransform();
    } else {
        img.alt = item.name;
        // Clear the PREVIOUS image's bitmap FIRST (Mods_to_make.md line 3,
        // 2026-11-24): assigning img.src directly kept the OLD image painted
        // while the new full-resolution PNG downloaded and decoded, so the
        // viewer showed the stale image and only swapped after a long delay
        // (and a re-open re-downloaded / re-decoded it). removeAttribute clears
        // it without firing a load event.
        img.removeAttribute("src");
        // Re-fit once the image dimensions are known (fix 2026-09-21: the
        // first fit ran before the image loaded, so naturalWidth was 0 and
        // the image was stretched to fill the stage).
        img.onload = () => applyViewerTransform();
        // SHOW A PREVIEW FIRST (fix 2026-11-25, report "Image display issues"):
        // the full-resolution PNG could take seconds to download and decode, so
        // the viewer looked blank or broken meanwhile. A cached preview paints
        // instantly, then the full-res image swaps in when ready; if the
        // full-res load fails, the preview stays (never a broken-image icon).
        // The preview is the VIEWER size (1280 px, not the 360 px tile) so it
        // does not look soft (user decision 2026-11-25, report "pt 2").
        const thumbUrl = item.thumb
            ? `${item.thumb}&size=${VIEWER_PREVIEW_SIZE}&v=${item.mtime || 0}`
            : bustUrl;
        let thumbTried = false;
        img.onerror = () => {
            if (thumbTried) return;   // full-res also failed — keep what we have
            thumbTried = true;
            img.src = bustUrl;
        };
        img.src = thumbUrl;
        // TIMING (2026-12-17): ms from open to the preview painting and to the
        // full-resolution picture being decoded.
        const _prevShown = () => {
            if (_prevShown.done) return;
            _prevShown.done = true;
            log(`[Dashboard] Viewer timing: preview of ${item.name} shown ${Math.round(performance.now() - _tOpen0)} ms after opening.`);
        };
        if (img.complete && img.naturalWidth) _prevShown();
        else img.addEventListener("load", _prevShown, { once: true });
        const pre = new Image();
        pre.decoding = "async";
        pre.onload = () => {
            log(`[Dashboard] Viewer timing: full-resolution ${item.name} loaded ${Math.round(performance.now() - _tOpen0)} ms after opening.`);
            if (viewerList()[viewerIndex] !== item) return;  // a fast nav moved on
            img.onerror = null;
            img.src = pre.src;
            viewerPreloadNeighbours();
        };
        pre.onerror = () => { /* keep the thumbnail already shown */ };
        pre.src = bustUrl;
    }
    $("viewer-filename").textContent = item.name;
    viewerZoom = 1.0;
    viewerPanX = 0; viewerPanY = 0;
    viewerRotation = 0;  // Mods_to_make.md line 5: reset rotation per image
    viewerDetailsOpen = false;
    $("viewer-details-pane").hidden = true;
    $("viewer-details").textContent = "Details";
    $("viewer-rate-pane").hidden = true;
    $("viewer-rate").textContent = "★ Rate";
    // ASK-AI pane resets on every open/navigation (it re-targets the NEW image).
    viewerAskImageOpen = false;
    $("viewer-ask-pane").hidden = true;
    $("viewer-ask-ai").textContent = "💬 Ask AI";
    // AI VISION analyze pane resets too — a stale conversation must never
    // bleed onto the NEW image (user request 2026-09-25).
    viewerResetAnalyze();
    // The 🧪 Open Experiment button only appears when the new image belongs
    // to a comparison experiment (checked once metadata arrives). The
    // Experiment Viewer is its own overlay — it never bleeds into the viewer.
    const expBtn = $("viewer-open-experiment");
    if (expBtn) expBtn.hidden = true;
    // ATTACHMENT MODE (user report 2026-11-27): hide the actions that only make
    // sense for a gallery OUTPUT (rate / experiment / animate / save-ref /
    // ask-ai / analyze). Details, zoom, rotate, paging and the strip still work.
    for (const _id of ["viewer-rate", "viewer-save-ref", "viewer-ask-ai", "viewer-analyze"]) {
        const _b = $(_id);
        if (_b) _b.hidden = (viewerSource === "attachment");
    }
    const _anBtn = $("viewer-animate");
    if (_anBtn) _anBtn.hidden = viewerIsVideo || viewerSource === "attachment";
    $("viewer-overlay").hidden = false;
    renderViewerStrip();
    renderViewerDetails();
    applyViewerTransform();
    ensureViewerMeta().then(() => updateExperimentButton());
    log(`[Dashboard] Viewer opened: ${item.name} (${viewerIndex + 1}/${_items.length}).`);
    // Re-open the rate pane for the NEW image when navigating with it open,
    // or when the caller asked for it (openFeedbackModal).
    if (opts.openRate || rateWasOpen) viewerOpenRate(opts.existingFeedback);
    // DETAILS PANE PERSISTS (Mods_to_make.md line 7): if it was open before this
    // navigation, re-open it now so it shows the NEW image's details instead of
    // closing. (Rate and Details are mutually exclusive, so only restore Details
    // when we are not re-opening the Rate pane.)
    else if (detailsWasOpen) viewerToggleDetails();
}

/* Warm the browser cache for the previous and next pictures (preview first, then the
   full file) once the current one has loaded, so paging through the viewer is instant. */
let _viewerPreloaded = new Set();
function viewerPreloadNeighbours() {
    if (viewerSource === "attachment") return;
    const list = viewerList();
    for (const at of [viewerIndex + 1, viewerIndex - 1]) {
        const it = list[at];
        if (!it || /\.(mp4|webm)$/i.test(it.name) || _viewerPreloaded.has(it.name)) continue;
        _viewerPreloaded.add(it.name);
        if (_viewerPreloaded.size > 200) _viewerPreloaded = new Set([it.name]);
        const full = `${it.url}?v=${it.mtime || 0}`;
        if (it.thumb) {
            const small = new Image();
            small.decoding = "async";
            small.src = `${it.thumb}&size=${VIEWER_PREVIEW_SIZE}&v=${it.mtime || 0}`;
        }
        const big = new Image();
        big.decoding = "async";
        big.src = full;
    }
}

/* ---- Rate pane (user request 2026-09-20: the rating UI lives INSIDE the
   viewer as a right-side panel; there is no separate rating window) ---- */

function viewerOpenRate(existing) {
    const item = viewerList()[viewerIndex];
    viewerRateOutput = item ? item.name : "";
    // Show WHICH image this feedback will be saved against (user request
    // 2026-09-20): the filename under the "Rate this image" header updates
    // every time the viewer navigates, so it always matches the image on
    // screen — feedback is recorded for the CURRENT image, never a stale one.
    const target = $("viewer-rate-target");
    if (target) target.textContent = item ? item.name : "—";
    const prev = (existing && typeof existing === "object") ? existing
        : (item && item.feedback && typeof item.feedback === "object") ? item.feedback : null;
    $("feedback-note").value = (prev && prev.note) ? String(prev.note) : "";
    // SAVED-FEEDBACK PREFETCH (user mandate 2026-09-24, Mods_to_make.md line 11):
    // the user must SEE their previous feedback when they reopen the window so
    // they can edit it, and a re-rate must hand the AI BOTH versions. If the
    // gallery had no stored note, ask the tracking store for this image's saved
    // feedback and pre-fill it (only fills an EMPTY box — never overwrites
    // something the user already typed).
    if (!prev && item && item.name) {
        const imgName = item.name;
        api(`/api/tracking/episode/${encodeURIComponent(imgName)}`)
            .then((ep) => {
                const savedNote = ep && ep.note ? String(ep.note) : "";
                const stillSameImage = viewerRateOutput === imgName;
                if (savedNote && !$("feedback-note").value.trim() && stillSameImage) {
                    $("feedback-note").value = savedNote;
                    log(`[Dashboard] Pre-filled the rate pane with the saved feedback for ${imgName} so you can edit it (re-rating sends BOTH versions to the AI).`);
                }
            })
            .catch(() => { /* no saved episode for this image — nothing to pre-fill */ });
    }
    // INCLUDE-IMAGE CHECKBOX (user request 2026-09-24): reset to OFF on every
    // pane open; disabled for videos (no <img> pixels to downscale).
    const incChk = $("feedback-include-image");
    if (incChk) {
        incChk.checked = false;
        incChk.disabled = viewerIsVideo;
        if (viewerIsVideo) incChk.parentElement.title = "Videos cannot be attached — text details only.";
        else incChk.parentElement.title = "";
    }
    renderViewerRateIntent();
    // METADATA REFRESH (fix 2026-09-21): the metadata cache may be stale or
    // empty (it is invalidated on every gallery refresh). Re-fetch it and
    // re-render the intent so the rate pane shows the intent even on the
    // first open of a freshly-generated image.
    ensureViewerMeta().then(() => renderViewerRateIntent());
    renderFeedbackCriteria(viewerIsVideo);
    // Mutually exclusive with the Details, Ask-AI and Compare panes.
    viewerDetailsOpen = false;
    $("viewer-details-pane").hidden = true;
    $("viewer-details").textContent = "Details";
    viewerAskImageOpen = false;
    $("viewer-ask-pane").hidden = true;
    $("viewer-ask-ai").textContent = "💬 Ask AI";
    // Mutually exclusive with the AI Vision analyze pane (thread is KEPT —
    // re-clicking Analyze for the same image resumes it).
    viewerAnalyzeOpen = false;
    $("viewer-analyze-pane").hidden = true;
    $("viewer-rate-pane").hidden = false;
    $("viewer-rate").textContent = "Hide rate";
    viewerZoomFit();
    log(`[Dashboard] Rating pane opened for ${viewerRateOutput}.`);
}

function viewerCloseRate() {
    $("viewer-rate-pane").hidden = true;
    $("viewer-rate").textContent = "★ Rate";
    viewerRateOutput = "";
    viewerZoomFit();
}

function viewerToggleRate() {
    if ($("viewer-rate-pane").hidden) viewerOpenRate();
    else viewerCloseRate();
}

/* ---- Ask AI pane (user mandate 2026-09-23, Mods_to_make.md "Now") ----
   A right-side pane like the Rate pane: the user types a question about the
   CURRENT image and can optionally attach the image itself so the AI can
   look at it directly. Sending closes the viewer, opens the AI panel, and
   sends the question + the image's full recipe details (the same fields the
   feedback flow sends) through the existing panel-opener/sender bridges. */

let viewerAskOutput = "";   // which image the ask-AI pane targets
let viewerAskImageOpen = false;

function viewerOpenAsk() {
    // Mutually exclusive with the AI Vision analyze pane (thread is KEPT).
    viewerAnalyzeOpen = false;
    $("viewer-analyze-pane").hidden = true;
    const item = galleryItems[viewerIndex];
    viewerAskOutput = item ? item.name : "";
    const target = $("viewer-ask-target");
    if (target) target.textContent = item ? item.name : "—";
    // Videos cannot be visually attached (no <img> to read pixels from) —
    // disable the checkbox but keep the text details flowing.
    const chk = $("ask-ai-include-image");
    if (chk) {
        chk.disabled = !!viewerIsVideo;
        chk.checked = false;  // OFF by default (user mandate)
        if (viewerIsVideo) chk.parentElement.title = "Videos cannot be attached — text details only.";
        else chk.parentElement.title = "";
    }
    // Mutually exclusive with the Details and Rate panes.
    viewerDetailsOpen = false;
    $("viewer-details-pane").hidden = true;
    $("viewer-details").textContent = "Details";
    $("viewer-rate-pane").hidden = true;
    $("viewer-rate").textContent = "★ Rate";
    viewerRateOutput = "";
    viewerAskImageOpen = true;
    $("viewer-ask-pane").hidden = false;
    $("viewer-ask-ai").textContent = "Hide Ask AI";
    viewerZoomFit();
    const q = $("ask-ai-question");
    if (q) q.focus();
    log(`[Dashboard] Ask-AI pane opened for ${viewerAskOutput}.`);
}

function viewerCloseAsk() {
    viewerAskImageOpen = false;
    $("viewer-ask-pane").hidden = true;
    $("viewer-ask-ai").textContent = "💬 Ask AI";
    viewerAskOutput = "";
    viewerZoomFit();
}

function viewerToggleAsk() {
    if ($("viewer-ask-pane").hidden) viewerOpenAsk();
    else viewerCloseAsk();
}

/* ---- EXPERIMENT VIEWER (user decision 2026-09-25, Mods_to_make.md "Now") ----
   A full-screen window that replaces the old compare pane + split view. It
   ALWAYS shows the ENTIRE experiment: every image from EVERY agent run,
   grouped and labeled by run, in an auto-fit grid that reorients to maximize
   image size (no checkboxes — nothing can be removed from the view). The
   right panel shows the experiment info (variable, per-image ID / role /
   intent / run) with a feedback textbox per image, a combined "Send feedback
   to AI" button, and "Send Experiment to AI Vision" — the SAME analysis →
   refinement → approval-card flow as the single-image Analyze with AI Vision
   (thinking toggle, pane-local approval cards, copyable text, and the
   no-generation-plans rule all carry over). BLINDING REMOVED: roles and
   intents are ALWAYS visible. */

function currentViewerExperiment() {
    // The current image's experiment link (from its PNG metadata), or null.
    const item = viewerList()[viewerIndex];
    if (!item) return null;
    const meta = (viewerMetaCache || []).find((m) => m.name === item.name);
    const exp = meta && meta.summary && meta.summary.experiment;
    return (exp && typeof exp === "object" && exp.group) ? exp : null;
}

function updateExperimentButton() {
    // Show 🧪 Open Experiment ONLY when the CURRENT image belongs to an
    // experiment (user decision 2026-09-25 — replaces the old ⚖ Compare).
    const btn = $("viewer-open-experiment");
    if (!btn) return;
    btn.hidden = !currentViewerExperiment();
}

function closeExperimentViewer() {
    expViewerOpen = false;
    const ov = $("experiment-overlay");
    if (ov) ov.hidden = true;
}

/* RUN-BATCH SELECTION (user decision 2026-09-25, reverting the "all runs"
   experiment-wide view): the Experiment Viewer shows ONLY the images of the
   SAME agent run as the source image — the EXACT logic the old compare pane
   used (RUN BATCHING, wrong-image fix 2026-09-24). A group id the AI reused
   across two runs can never mix the experiments. */
function _expBatchKey(img) {
    return String((img || {}).run_id || "").trim() || "legacy";
}

function _imagesInSameBatch(group, filename) {
    const images = ((group || {}).images || []).filter((i) => i && typeof i === "object");
    const target = images.find((i) => String(i.filename || "") === String(filename || ""));
    if (!target) return images;   // no source image — show everything (defensive)
    const wanted = _expBatchKey(target);
    const same = images.filter((i) => _expBatchKey(i) === wanted);
    // The source image is FIRST (the same order the compare pane used).
    same.sort((a, b) => (a === target ? -1 : b === target ? 1 : (Number(a.recorded_at) || 0) - (Number(b.recorded_at) || 0)));
    return same;
}

async function openExperimentViewer(groupId, sourceFilename) {
    // groupId: an explicit group id, or empty to use the image currently open
    // in the image viewer (the 🧪 Open Experiment button path).
    // sourceFilename: the image whose RUN BATCH to show (the button passes the
    // image open in the viewer; a history-card open without one shows the
    // NEWEST run batch).
    let gid = String(groupId || "").trim();
    let src = String(sourceFilename || "").trim();
    if (!gid) {
        const exp = currentViewerExperiment();
        gid = exp ? String(exp.group) : "";
        if (!src) {
            const item = galleryItems[viewerIndex];
            src = item ? String(item.name || "") : "";
        }
    }
    if (!gid) {
        toast("This image is not part of an experiment.", "error");
        return;
    }
    let group = null;
    try {
        const res = await api(`/api/experiments/group/${encodeURIComponent(gid)}`);
        group = (res && res.group) ? res.group : null;
    } catch (err) {
        log(`[Dashboard] Could not load experiment group '${gid}': ${err?.message || err}`, "warn");
    }
    if (!group) {
        toast(`No experiment group '${gid}' exists.`, "error");
        return;
    }
    // RUN-BATCH FILTER (user decision 2026-09-25 — same as the old compare
    // pane): show ONLY the source image's run batch. Without a source image
    // (history-card open), show the NEWEST run batch.
    const totalImages = ((group.images || [])).filter((i) => i && typeof i === "object").length;
    let shown = null;
    if (src) {
        shown = _imagesInSameBatch(group, src);
        if (!shown.length) shown = null;
    }
    if (!shown) {
        // Newest batch: order all images by recorded_at desc and take the
        // first image's batch.
        const all = (group.images || []).filter((i) => i && typeof i === "object");
        const newest = all.slice().sort((a, b) => (Number(b.recorded_at) || 0) - (Number(a.recorded_at) || 0))[0];
        shown = newest ? _imagesInSameBatch(group, newest.filename) : all;
        src = "";
    }
    expViewerGroup = { ...group, images: shown, _source_filename: src, _total_images: totalImages };
    expViewerOpen = true;
    $("experiment-overlay").hidden = false;
    // A DIFFERENT group starts a FRESH analysis conversation — a stale thread
    // must never bleed onto another experiment.
    if (expAnalyzeGroupId !== String(group.group_id || "")) {
        expAnalyzeGroupId = String(group.group_id || "");
        expAnalyzeHistory = [];
        expAnalyzeImages = [];
        const convo = $("exp-analyze-convo");
        if (convo) convo.innerHTML = "";
        const note = $("exp-analyze-note");
        if (note) note.value = "";
    }
    // SELF-DESCRIBING LOG (fix 2026-09-25): list the EXACT images loaded so a
    // "wrong experiment" report is diagnosable from the log alone.
    log(`[Dashboard] Experiment Viewer opened for group '${group.group_id}' (variable: ${group.variable || "(none)"}) — showing the ${src ? `run batch of ${src}` : "newest run batch"}: ${shown.length} of ${totalImages} image(s): ${shown.map((im) => `${im.image_id || "?"}=${im.filename || "?"}`).join(", ")}.`);
    await renderExperimentViewer();
}

/* Render the WHOLE Experiment Viewer: the left auto-fit grid of the CURRENT
   RUN BATCH (the source image's agent run — the old compare-pane logic) +
   the right info panel (variable, single feedback box). No checkboxes. */
async function renderExperimentViewer() {
    const group = expViewerGroup;
    const grid = $("exp-grid");
    const metaEl = $("exp-viewer-meta");
    const varEl = $("exp-variable");
    if (!group || !grid) return;
    const images = (Array.isArray(group.images) ? group.images : []).filter((i) => i && typeof i === "object");
    if (metaEl) {
        const runKey = images.length ? _expBatchKey(images[0]) : "legacy";
        const runLabel = runKey === "legacy" ? "earlier session" : `run ${runKey.slice(0, 12)}`;
        const total = Number(group._total_images) || images.length;
        metaEl.textContent = `${group.group_id} · ${images.length} of ${total} image(s) · ${runLabel}`;
    }
    if (varEl) {
        varEl.hidden = !group.variable;
        varEl.textContent = group.variable ? `Variable tested: ${group.variable}` : "";
    }
    grid.innerHTML = "";
    // RUN BATCH LABEL: the viewer shows ONE run batch (the source image's) —
    // label it so the user always knows which agent run these images came
    // from (user decision 2026-09-25, reverting the all-runs view).
    const batchOrder = [];
    const batches = new Map();
    for (const img of images) {
        const key = String(img.run_id || "").trim() || "legacy";
        if (!batches.has(key)) { batches.set(key, []); batchOrder.push(key); }
        batches.get(key).push(img);
    }
    batchOrder.sort((a, b) => {
        if (a === "legacy") return 1;
        if (b === "legacy") return -1;
        const ra = Math.max(...batches.get(a).map((i) => Number(i.recorded_at) || 0));
        const rb = Math.max(...batches.get(b).map((i) => Number(i.recorded_at) || 0));
        return rb - ra;
    });
    const picTiles = [];
    for (const key of batchOrder) {
        {
            const runLabel = document.createElement("div");
            runLabel.className = "exp-run-label";
            runLabel.textContent = key === "legacy"
                ? "Earlier session (before run batching)"
                : `Agent run ${key.slice(0, 12)}`;
            grid.appendChild(runLabel);
        }
        for (const img of batches.get(key)) {
            const gItem = galleryItems.find((g) => g.name === img.filename);
            const tile = document.createElement("div");
            tile.className = "exp-tile glass";
            if (gItem) {
                const pic = document.createElement("img");
                pic.className = "exp-tile-img";
                pic.alt = img.filename || "";
                pic.src = `${gItem.url}?v=${gItem.mtime || 0}`;
                pic.addEventListener("click", () => {
                    const idx = galleryItems.findIndex((g) => g.name === img.filename);
                    if (idx >= 0) { closeExperimentViewer(); openViewer(idx); }
                });
                tile.appendChild(pic);
                picTiles.push(pic);
            } else {
                const missing = document.createElement("div");
                missing.className = "hint";
                missing.textContent = "Not generated yet — it appears here when the queue completes it.";
                tile.appendChild(missing);
            }
            const label = document.createElement("div");
            label.className = "exp-tile-label";
            label.textContent = `ID ${img.image_id || "?"}${img.role ? ` · ${img.role}` : ""}`;
            tile.appendChild(label);
            if (img.intent) {
                const intent = document.createElement("div");
                intent.className = "exp-tile-intent";
                intent.textContent = img.intent;
                tile.appendChild(intent);
            }
            grid.appendChild(tile);
        }
    }
    if (!images.length) {
        const empty = document.createElement("p");
        empty.className = "hint";
        empty.textContent = "No images recorded in this experiment yet.";
        grid.appendChild(empty);
    }
    // AUTO-FIT LAYOUT (user decision 2026-09-25 — maximize image size): the
    // app measures the REAL aspect ratios and picks the grid — all-landscape
    // sets stack in ONE column (each image full width); any portrait image
    // switches to a multi-column grid so tall images keep their height.
    const measurements = await Promise.all(picTiles.map((t) => _measureImage(t.src)));
    let landscapeCount = 0;
    measurements.forEach((m) => { if (m && m.w >= m.h) landscapeCount += 1; });
    const allLandscape = picTiles.length > 0 && landscapeCount === picTiles.length;
    grid.classList.toggle("exp-grid-stacked", allLandscape);
    grid.classList.toggle("exp-grid-multi", !allLandscape);
    log(`[Dashboard] Experiment grid layout: ${allLandscape ? "ONE COLUMN (all images landscape — each gets the full width)" : "MULTI-COLUMN (portrait/mixed set — tall images keep their height)"} (${picTiles.length} image(s) measured).`);
    // (The single experiment feedback box is static HTML — nothing to render.)
}

/* Measure an image's real aspect ratio (loaded via Image()). Resolves to
   width/height in pixels, or null on failure. (Kept by the Experiment
   Viewer's auto-fit grid — the split view it once served is REMOVED,
   user decision 2026-09-25.) */
function _measureImage(url) {
    return new Promise((resolve) => {
        const probe = new Image();
        probe.onload = () => resolve({ w: probe.naturalWidth || 1, h: probe.naturalHeight || 1 });
        probe.onerror = () => resolve(null);
        probe.src = url;
    });
}


/* ---- EXPERIMENT FEEDBACK (user decision 2026-09-25): ONE textbox for the
   WHOLE run batch — the per-image boxes are gone because all images are
   analyzed together. "Send feedback to AI" saves the note against EVERY
   image in the batch (so each image's episode carries it as previous
   feedback), fetches every episode, and builds ONE chat message with all
   images' details + the shared feedback — WITHOUT running the AI Vision
   analysis. An optional checkbox attaches the pictures (downscaled). */

async function sendExperimentFeedback() {
    const group = expViewerGroup;
    if (!group) { toast("No experiment group is loaded.", "error"); return; }
    const images = (Array.isArray(group.images) ? group.images : []).filter((i) => i && typeof i === "object");
    if (!images.length) { toast("This experiment has no images yet.", "error"); return; }
    const noteEl = $("exp-feedback-note");
    const note = noteEl ? (noteEl.value || "").trim() : "";
    if (!note) { toast("Type your feedback on this experiment first.", "error"); return; }
    const includeChk = $("exp-include-images");
    const includeImages = !!(includeChk && !includeChk.disabled && includeChk.checked);
    // Collect the per-image gallery items first.
    const entries = images.map((exp) => ({
        exp,
        gItem: galleryItems.find((g) => g.name === exp.filename),
        dataUrl: "",
    }));
    if (includeImages) {
        const withPics = entries.filter((e) => e.gItem && !/\.(mp4|webm)$/i.test(e.gItem.name));
        const down = await Promise.all(withPics.map((e) => downscaleImageToDataUrl(e.gItem.url)));
        down.forEach((d, i) => { if (d) withPics[i].dataUrl = d; });
    }
    // 1) Save the shared note against EVERY image in the batch (the same
    //    role the old per-image boxes played — each image's episode carries
    //    it as previous feedback).
    let savedCount = 0;
    for (const e of entries) {
        if (!e.gItem) continue;
        try {
            await api("/api/tracking/feedback", {
                method: "POST",
                body: JSON.stringify({ output: e.gItem.name, note }),
            });
            e.gItem.feedback = { note, ts: Math.floor(Date.now() / 1000) };
            savedCount += 1;
        } catch (err) {
            log(`[Dashboard] Could not save the feedback for ${e.gItem.name}: ${err?.message || err}`, "err");
        }
    }
    // 2) Fetch EVERY episode (the recipes behind the images).
    const parts = [
        `[EXPERIMENT FEEDBACK — the user just reviewed this experiment's run batch in the Experiment Viewer and is giving ONE shared feedback on ${entries.length} image(s) at once. This is a conversation about the experiment, NOT a generation request — weigh the listed recipes and per-image details against the tested variable, then answer and propose the guideline/model edits the results call for.]`,
    ];
    parts.push(`experiment group: ${group.group_id}${group.variable ? ` | variable tested: ${group.variable}` : ""}`);
    parts.push(`user feedback on this experiment (applies to ALL ${entries.length} listed images): "${note}"`);
    if (entries.some((e) => e.dataUrl)) {
        parts.push("the pictures are ATTACHED below, in the same order as listed here - judge the pixels too");
    } else {
        parts.push("the pictures are NOT attached (the user did not tick \"Include the pictures\") - reason from the listed recipes and details ONLY and do not claim to have seen the images");
    }
    let idx = 1;
    for (const e of entries) {
        parts.push(`--- IMAGE ${idx} of ${entries.length} (ID ${e.exp.image_id || "?"}${e.exp.role ? `, role: ${e.exp.role}` : ""}) ---`);
        try {
            const ep = await api(`/api/tracking/episode/${encodeURIComponent(e.gItem ? e.gItem.name : e.exp.filename)}`);
            parts.push(`image file: ${ep.output || (e.gItem && e.gItem.name) || e.exp.filename}`);
            parts.push(`prompt: ${ep.prompt || "(unknown)"}`);
            parts.push(`negative prompt: ${ep.negative_prompt || "(none)"}`);
            parts.push(`model: ${ep.checkpoint || "?"}`);
            parts.push(`loras: ${(Array.isArray(ep.loras) && ep.loras.length) ? ep.loras.join(", ") : "none"}`);
            parts.push(`workflow: ${ep.workflow || "?"} | gpu: ${ep.gpu || "?"}`);
            parts.push(`steps: ${ep.steps ?? "?"} | cfg: ${ep.cfg ?? "?"} | sampler: ${ep.sampler || "?"}/${ep.scheduler || "?"} | seed: ${ep.seed ?? "?"}`);
            if (ep.previous_feedback) {
                const p = ep.previous_feedback;
                parts.push(`PREVIOUS feedback (the user CHANGED their mind — weigh the direction of the change): ${p.note ? `"${p.note}"` : "(no previous note)"}`);
            }
        } catch (epErr) {
            log(`[Dashboard] Could not load the episode for ${e.exp.filename}: ${epErr?.message || epErr}`, "warn");
            parts.push(`image file: ${e.gItem ? e.gItem.name : e.exp.filename} (recipe details unavailable)`);
        }
        if (e.exp.intent) parts.push(`experiment intent for this image: ${e.exp.intent}`);
        idx += 1;
    }
    // 3) Close the Experiment Viewer, open the AI panel, and send ONE
    //    combined message through the existing bridges.
    closeExperimentViewer();
    closeViewer();
    if (assistantPanelBridge) assistantPanelBridge(true);
    $("assistant-input").value = parts.join("\n");
    if (sendAssistantMessageBridge) {
        pendingAssistantImageData = entries.map((e) => e.dataUrl).filter(Boolean);
        if (!pendingAssistantImageData.length) pendingAssistantImageData = null;
        sendAssistantMessageBridge();
        pendingAssistantImageData = null;
        log(`[Dashboard] Experiment feedback sent for group '${group.group_id}' (saved on ${savedCount} image(s); ${entries.length} image(s)' details${entries.some((e) => e.dataUrl) ? " + pictures" : ""} delivered to the AI).`, "ok");
    } else {
        log("[Dashboard] Experiment feedback prepared but the assistant sender is not ready yet — the text is in the AI input box.", "warn");
    }
}

/* ---- SEND EXPERIMENT TO AI VISION (user decision 2026-09-25): attaches ALL
   the experiment's pictures (downscaled) + the experiment details and runs
   the SAME analysis → refinement → approval-card flow as the single-image
   Analyze with AI Vision — same streaming endpoint, same Thinking toggle,
   same pane-local approval cards, same no-generation-plans rule. The
   conversation lives in the Experiment Viewer's right panel. */

async function sendExperimentVision() {
    const group = expViewerGroup;
    if (!group) { toast("No experiment group is loaded.", "error"); return; }
    const images = (Array.isArray(group.images) ? group.images : []).filter((i) => i && typeof i === "object");
    const picEntries = images.filter((im) => {
        const gItem = galleryItems.find((g) => g.name === im.filename);
        return gItem && !/\.(mp4|webm)$/i.test(gItem.name || "");
    });
    if (!picEntries.length) {
        toast("AI Vision analysis works on images only — nothing to attach yet.", "error");
        return;
    }
    if (picEntries.length > 8) {
        toast(`This experiment has ${picEntries.length} images — attaching the first 8 to keep the request affordable.`, "warn");
    }
    const attach = picEntries.slice(0, 8);
    const down = await Promise.all(attach.map((im) => {
        const gItem = galleryItems.find((g) => g.name === im.filename);
        return downscaleImageToDataUrl(gItem.url);
    }));
    const dataUrls = down.filter(Boolean);
    if (!dataUrls.length) {
        toast("Could not prepare the images for the AI — analysis cancelled.", "error");
        return;
    }
    expAnalyzeImages = dataUrls;
    // Build the request: experiment details + per-image recipe details.
    const parts = [
        "[ANALYZE EXPERIMENT WITH AI VISION — the user clicked Send Experiment to AI Vision in the Experiment Viewer. ALL the experiment's pictures are ATTACHED, in the same order as the per-image details listed below. Analyze the experiment RESULTS: compare the images against each other and against the tested variable, hunt mismatches, and predict how the user would rate each. The experiment details below (variable, role, intent, prompt, model, settings, seed) are CONTEXT ONLY — they must NOT influence your analysis or verdict; judge the PIXELS ALONE and never phrase a finding as confirming the hypothesis. This is NOT a generation request — never propose a plan or offer to generate; only approval-card proposals (edit with target taste_profile / guidelines / model:<filename>) are allowed. The user refines your analysis in the viewer, so keep replies compact.]",
    ];
    parts.push(`experiment group: ${group.group_id}${group.variable ? ` | variable tested: ${group.variable}` : ""}`);
    let idx = 1;
    for (const im of attach) {
        parts.push(`--- PICTURE ${idx} of ${attach.length} (ID ${im.image_id || "?"}${im.role ? `, role: ${im.role}` : ""}) ---`);
        if (im.intent) parts.push(`experiment intent: ${im.intent}`);
        try {
            const ep = await api(`/api/tracking/episode/${encodeURIComponent(im.filename)}`);
            parts.push(`image file: ${ep.output || im.filename}`);
            parts.push(`prompt: ${ep.prompt || "(unknown)"}`);
            parts.push(`model: ${ep.checkpoint || "?"}`);
            parts.push(`loras: ${(Array.isArray(ep.loras) && ep.loras.length) ? ep.loras.join(", ") : "none"}`);
            parts.push(`steps: ${ep.steps ?? "?"} | cfg: ${ep.cfg ?? "?"} | sampler: ${ep.sampler || "?"}/${ep.scheduler || "?"} | seed: ${ep.seed ?? "?"}`);
        } catch (epErr) {
            parts.push("(recipe details unavailable — analyze from the picture itself)");
        }
        idx += 1;
    }
    await expAnalyzeTurn(`${parts.join("\n")}\n\nAnalyze this experiment against my visual taste profile: what did the tested variable actually change, which image serves my taste best, and what should I test next?`);
}

/* One turn of the Experiment Viewer's analysis conversation — the SAME
   streaming machinery as the single-image viewer pane (thinking toggle,
   scroll-lock, approval cards in-pane, plan warning). */
async function expAnalyzeTurn(text) {
    const convo = $("exp-analyze-convo");
    if (!convo || expAnalyzeBusy) return;
    const clean = String(text || "").trim();
    if (!clean) return;
    expAnalyzeBusy = true;
    const sendBtn = $("exp-analyze-send");
    if (sendBtn) sendBtn.disabled = true;

    const userMsg = document.createElement("div");
    userMsg.className = "msg msg-user";
    const userText = document.createElement("div");
    userText.className = "viewer-analyze-msgtext";
    userMsg.appendChild(userText);
    if (clean.length > 400) {
        userText.textContent = clean.slice(0, 400) + "…";
        const expandBtn = document.createElement("button");
        expandBtn.type = "button";
        expandBtn.className = "btn btn-ghost btn-small viewer-analyze-expand";
        expandBtn.textContent = "Show more";
        let expanded = false;
        expandBtn.addEventListener("click", () => {
            expanded = !expanded;
            userText.textContent = expanded ? clean : (clean.slice(0, 400) + "…");
            expandBtn.textContent = expanded ? "Show less" : "Show more";
        });
        userMsg.appendChild(expandBtn);
    } else {
        userText.textContent = clean;
    }
    convo.appendChild(userMsg);
    // PROMPT VIEWER (user request 2026-09-26): the user's message is a button.
    makeUserMessageClickable(userMsg);

    const statusEl = document.createElement("div");
    statusEl.className = "msg viewer-analyze-status";
    statusEl.textContent = "Analyzing…";
    convo.appendChild(statusEl);
    convo.scrollTop = convo.scrollHeight;

    // MODEL THINKING — identical collapsible toggle + scroll lock as the AI
    // panel and the single-image Vision pane (user mandate: the Experiment
    // Viewer must look, feel, and behave the same way). The per-block copy
    // button was REMOVED (Mods_to_make.md line 3, 2026-09-28).
    const thinkingToggle = document.createElement("details");
    thinkingToggle.className = "assistant-thinking";
    thinkingToggle.hidden = true;
    const thinkingSummary = document.createElement("summary");
    thinkingSummary.innerHTML = BRAIN_ICON_SVG + '<span class="thinking-label">Thinking</span><span class="thinking-dots">…</span>';
    const thinkingBody = document.createElement("div");
    thinkingBody.className = "assistant-thinking-body";
    thinkingToggle.appendChild(thinkingSummary);
    thinkingToggle.appendChild(thinkingBody);
    convo.appendChild(thinkingToggle);
    let thinkingLocked = true;
    thinkingBody.addEventListener("scroll", () => {
        const distFromBottom = thinkingBody.scrollHeight - thinkingBody.scrollTop - thinkingBody.clientHeight;
        thinkingLocked = distFromBottom < 24;
    });

    const replyEl = document.createElement("div");
    replyEl.className = "msg msg-ai";
    convo.appendChild(replyEl);

    try {
        const safeHistory = expAnalyzeHistory.map((h) => ({
            role: String(h.role),
            content: typeof h.content === "string" ? h.content : JSON.stringify(h.content),
        }));
        const resp = await fetch("/api/assistant/chat/stream", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                message: clean,
                history: safeHistory,
                conversation_id: state.conversationId,
                session_id: await ownSessionId(),
                ...(expAnalyzeImages.length ? { image_data: expAnalyzeImages.slice() } : {}),
            }),
        });
        if (!resp.ok || !resp.body) {
            let detail = `HTTP ${resp.status}`;
            try { const p = await resp.json(); detail = p.detail ?? detail; } catch { /* keep */ }
            throw new Error(detail);
        }
        const reader = resp.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        let replyText = "";
        let reasoningText = "";
        let actions = [];
        let plan = [];
        let done = false;
        while (true) {
            const { value, done: streamDone } = await reader.read();
            if (streamDone) break;
            buffer += decoder.decode(value, { stream: true });
            let idx;
            while ((idx = buffer.indexOf("\n\n")) !== -1) {
                const rawEvent = buffer.slice(0, idx);
                buffer = buffer.slice(idx + 2);
                const dataLine = rawEvent.split("\n").find((l) => l.startsWith("data:"));
                if (!dataLine) continue;
                const data = dataLine.slice(5).trim();
                if (!data) continue;
                let evt;
                try { evt = JSON.parse(data); } catch { continue; }
                if (evt.type === "status") {
                    statusEl.textContent = evt.message || "Analyzing…";
                } else if (evt.type === "reasoning") {
                    thinkingToggle.hidden = false;
                    thinkingToggle.classList.add("streaming");
                    reasoningText += evt.delta || "";
                    thinkingBody.textContent = reasoningText;
                    if (thinkingLocked) thinkingBody.scrollTop = thinkingBody.scrollHeight;
                } else if (evt.type === "content") {
                    replyText += evt.delta || "";
                    // FENCE-AWARE (user request 2026-09-28): never show raw JSON.
                    replyEl.innerHTML = renderMarkdown(stripFencedBlocks(replyText));
                    convo.scrollTop = convo.scrollHeight;
                } else if (evt.type === "fetch") {
                    // CONTEXT-FETCH RECEIPT (context-fetch redesign): the AI
                    // fetched local app data this round.
                    statusEl.textContent = "Fetched app data — continuing…";
                } else if (evt.type === "done") {
                    replyText = typeof evt.reply === "string" ? evt.reply : (replyText || "");
                    reasoningText = typeof evt.reasoning === "string" ? evt.reasoning : reasoningText;
                    actions = Array.isArray(evt.actions) ? evt.actions : [];
                    plan = Array.isArray(evt.plan) ? evt.plan : [];
                    // PROMPT VIEWER (user request 2026-09-26): stash the exact
                    // prompt parts on this user message's button.
                    if (Array.isArray(evt.prompt_parts)) userMsg._promptParts = evt.prompt_parts;
                    if (typeof evt.model === "string") userMsg._promptModel = evt.model;
                    done = true;
                    break;
                } else if (evt.type === "error") {
                    throw new Error(evt.message || "Assistant error");
                }
            }
            if (done) break;
        }
        statusEl.remove();
        thinkingToggle.classList.remove("streaming");
        if (!reasoningText) thinkingToggle.remove();
        replyEl.innerHTML = renderMarkdown(stripFencedBlocks(replyText) || "(no analysis returned)");
        expAnalyzeHistory.push({ role: "user", content: clean });
        expAnalyzeHistory.push({ role: "assistant", content: replyText });
        // Approval cards render INSIDE the Experiment Viewer (same bridge the
        // Vision pane uses — the cards must never open behind the overlay).
        if (Array.isArray(actions) && actions.length) {
            if (typeof window.__assistantActionCardsBridge === "function") {
                window.__assistantActionCardsBridge(actions, convo);
            } else {
                const note = document.createElement("div");
                note.className = "msg viewer-analyze-status";
                note.textContent = `The AI proposed ${actions.length} approval card(s) — open the AI panel to review them.`;
                convo.appendChild(note);
            }
        }
        if (Array.isArray(plan) && plan.length) {
            const note = document.createElement("div");
            note.className = "msg viewer-analyze-status";
            note.textContent = "⚠ The AI proposed a generation plan from the analysis — it was NOT run. Ask it in the AI panel if you want anything generated.";
            convo.appendChild(note);
            log("[Dashboard] Experiment AI Vision analysis reply carried a plan — NOT executed from the Experiment Viewer.", "warn");
        }
        log(`[Dashboard] Experiment AI Vision reply for group '${expAnalyzeGroupId}' (${replyText.length} chars, ${actions.length} action(s)).`, "ok");
    } catch (err) {
        statusEl.remove();
        // a fold left over from a failed turn must not keep "streaming" (or sit empty)
        thinkingToggle.classList.remove("streaming");
        if (thinkingToggle.hidden) thinkingToggle.remove();
        const errMsg = document.createElement("div");
        errMsg.className = "msg msg-err";
        errMsg.textContent = `Analysis failed: ${err?.message || err}`;
        convo.appendChild(errMsg);
        log(`[Dashboard] Experiment AI Vision analysis failed: ${err?.message || err}`, "err");
    } finally {
        expAnalyzeBusy = false;
        const btn = $("exp-analyze-send");
        if (btn) btn.disabled = false;
        convo.scrollTop = convo.scrollHeight;
    }
}

async function sendExperimentAnalyzeRefinement() {
    const note = $("exp-analyze-note");
    const text = note ? (note.value || "").trim() : "";
    if (!text) { toast("Type a refinement first.", "error"); return; }
    if (note) note.value = "";
    await expAnalyzeTurn(text);
}

/* ---- EXPERIMENT HISTORY (user request 2026-09-24, Mods_to_make.md "Now";
   reworked 2026-09-24) ----
   The homepage card listing every comparison experiment: the tested variable
   and the images with their short IDs, grouped into RUN BATCHES (each agent
   run's images form one row — a reused group id can no longer mix two runs).
   The "verdict" feature was REMOVED (user decision) — the status line shows
   blinding/feedback state only. */

async function refreshExperiments() {
    const list = $("experiments-list");
    const empty = $("experiments-empty");
    if (!list) return;
    try {
        const res = await api("/api/experiments");
        const groups = Array.isArray(res.groups) ? res.groups : [];
        list.innerHTML = "";
        if (empty) empty.hidden = groups.length > 0;
        for (const group of groups) {
            const card = document.createElement("div");
            card.className = "experiment-group glass";
            const head = document.createElement("div");
            head.className = "experiment-group-head";
            const headId = document.createElement("span");
            headId.className = "experiment-group-id";
            headId.textContent = `🧪 ${String(group.group_id || "")}`;
            const headMeta = document.createElement("span");
            headMeta.className = "experiment-group-meta";
            // BLINDING REMOVED (user decision 2026-09-25): the status line
            // shows the image count instead of the old blinding state.
            const imgCount = (Array.isArray(group.images) ? group.images : []).length;
            headMeta.textContent = `${imgCount} image(s)`;
            head.appendChild(headId);
            head.appendChild(headMeta);
            // OPEN THE EXPERIMENT VIEWER (user decision 2026-09-25): clicking
            // the card (outside a thumbnail) opens the whole experiment.
            card.addEventListener("click", (e) => {
                if (e.target.closest(".experiment-thumb")) return;
                openExperimentViewer(String(group.group_id || "")).catch((err) => log(`[Dashboard] Could not open the Experiment Viewer: ${err?.message || err}`, "err"));
            });
            if (group.variable) {
                const v = document.createElement("div");
                v.className = "experiment-group-variable";
                v.textContent = group.variable;
                card.appendChild(v);
            }
            // RUN BATCHES (fix 2026-09-24, wrong-image bug): one thumbnail row
            // per agent run, newest batch first. Legacy images (recorded before
            // run batching) share the "legacy" batch and show as one row.
            const allImages = (group.images || []).filter((i) => i && typeof i === "object");
            const batchOrder = [];
            const batches = new Map();
            for (const img of allImages) {
                const key = String(img.run_id || "").trim() || "legacy";
                if (!batches.has(key)) {
                    batches.set(key, []);
                    batchOrder.push(key);
                }
                batches.get(key).push(img);
            }
            batchOrder.sort((a, b) => {
                if (a === "legacy") return 1;
                if (b === "legacy") return -1;
                const ra = Math.max(...batches.get(a).map((i) => Number(i.recorded_at) || 0));
                const rb = Math.max(...batches.get(b).map((i) => Number(i.recorded_at) || 0));
                return rb - ra;
            });
            for (const key of batchOrder) {
                const row = document.createElement("div");
                row.className = "experiment-group-images";
                if (batchOrder.length > 1) {
                    row.title = key === "legacy"
                        ? "Images recorded before run batching — one earlier session"
                        : `Batch from agent run ${key}`;
                }
                for (const img of batches.get(key)) {
                    const gItem = galleryItems.find((g) => g.name === img.filename);
                    const thumb = document.createElement("div");
                    thumb.className = "experiment-thumb";
                    if (gItem) {
                        const im = document.createElement("img");
                        im.src = `${gItem.url}?v=${gItem.mtime || 0}`;
                        im.alt = img.filename || "";
                        im.title = `${img.image_id || ""} — ${img.filename || ""}`;
                        im.addEventListener("click", () => {
                            const idx = galleryItems.findIndex((g) => g.name === img.filename);
                            if (idx >= 0) openViewer(idx);
                        });
                        thumb.appendChild(im);
                    }
                    const id = document.createElement("span");
                    id.className = "experiment-thumb-id";
                    id.textContent = img.image_id || "?";
                    thumb.appendChild(id);
                    row.appendChild(thumb);
                }
                card.appendChild(row);
            }
            list.appendChild(card);
        }
    } catch (err) {
        log(`[Dashboard] Could not load the experiment history: ${err?.message || err}`, "warn");
    }
}

/* Downscale an image URL to a JPEG data URL (max side 1024px) via a canvas,
   so attaching it to the AI stays cheap. Returns "" on any failure. */
async function downscaleImageToDataUrl(url) {
    try {
        const img = await new Promise((resolve, reject) => {
            const im = new Image();
            im.onload = () => resolve(im);
            im.onerror = () => reject(new Error("image failed to load"));
            im.src = url;
        });
        const maxSide = 1024;
        const scale = Math.min(1, maxSide / Math.max(img.naturalWidth || 1, img.naturalHeight || 1));
        const w = Math.max(1, Math.round((img.naturalWidth || 1) * scale));
        const h = Math.max(1, Math.round((img.naturalHeight || 1) * scale));
        const canvas = document.createElement("canvas");
        canvas.width = w;
        canvas.height = h;
        canvas.getContext("2d").drawImage(img, 0, 0, w, h);
        return canvas.toDataURL("image/jpeg", 0.85);
    } catch (err) {
        log(`[Dashboard] Could not downscale the image for the AI attachment: ${err?.message || err}`, "warn");
        return "";
    }
}

async function sendAskAi() {
    const item = galleryItems[viewerIndex] || galleryItems.find((it) => it.name === viewerAskOutput);
    const question = ($("ask-ai-question").value || "").trim();
    if (!question) {
        toast("Type a question first.", "error");
        return;
    }
    const includeImage = !$("ask-ai-include-image").disabled && $("ask-ai-include-image").checked;
    let imageData = null;
    if (includeImage && item && item.url && !viewerIsVideo) {
        imageData = await downscaleImageToDataUrl(item.url);
    }
    // Build the same recipe-details parts the feedback flow sends, so the AI
    // sees exactly what made this image even without the picture attached.
    let parts = [];
    try {
        const ep = await api(`/api/tracking/episode/${encodeURIComponent(viewerAskOutput || (item && item.name) || "")}`);
        parts = [
            `image: ${ep.output}`,
            `prompt: ${ep.prompt || "(unknown)"}`,
            `negative prompt: ${ep.negative_prompt || "(none)"}`,
            `model: ${ep.checkpoint || "?"}`,
            `loras: ${(Array.isArray(ep.loras) && ep.loras.length) ? ep.loras.join(", ") : "none"}`,
            `workflow: ${ep.workflow || "?"} | gpu: ${ep.gpu || "?"}`,
            `steps: ${ep.steps ?? "?"} | cfg: ${ep.cfg ?? "?"} | sampler: ${ep.sampler || "?"}/${ep.scheduler || "?"} | seed: ${ep.seed ?? "?"}`,
        ];
    } catch (epErr) {
        log(`[Dashboard] Ask AI: could not load the episode for ${viewerAskOutput}: ${epErr?.message || epErr}`, "warn");
        parts = [`image: ${viewerAskOutput || "(unknown)"}`, "(recipe details unavailable — answer from the image itself and the live app state)"];
    }
    const header = "[ASK AI — the user is asking about THIS generated image from the image viewer. Answer the question directly using the recipe details below"
        + (imageData ? " and the ATTACHED PICTURE (you can see it)" : "")
        + ". This is a conversation, NOT a generation request — do not propose a plan unless the user explicitly asks to generate something.]";
    closeViewer();
    if (assistantPanelBridge) assistantPanelBridge(true);
    $("assistant-input").value = `${header}\n\nUser question: ${question}\n\nImage recipe details:\n${parts.join("\n")}`;
    if (sendAssistantMessageBridge) {
        // The sender reads ONLY the text box — attach the image through the
        // module-level pending-variable the fetch body merges in.
        pendingAssistantImageData = imageData;
        sendAssistantMessageBridge();
        pendingAssistantImageData = null;
        log(`[Dashboard] Ask AI sent for ${viewerAskOutput || (item && item.name)}${imageData ? " (image attached)" : " (text only)"}: "${question.slice(0, 80)}"`, "ok");
    } else {
        log("[Dashboard] Ask AI prepared but the assistant sender is not ready yet — the text is in the AI input box.", "warn");
    }
}

/* ANALYZE WITH AI VISION (user-approved plan 2026-09-25; REWORKED same day per
   user request): the analysis CONVERSATION lives INSIDE the image viewer so
   the user can see the image while refining the AI's analysis. The button
   opens the viewer's analyze pane and streams the per-criterion analysis into
   it; the textbox sends refinements (the picture re-attaches EVERY turn so
   the AI can always re-look at the pixels). Approval cards (visual-taste
   updates, guideline edits) still render in the AI panel via the shared card
   bridge — the pane keeps only the conversation. One image at a time. */
let viewerAnalyzeOutput = "";     // which image the analyze pane targets
let viewerAnalyzeOpen = false;
let viewerAnalyzeHistory = [];    // this pane's OWN conversation (string contents)
let viewerAnalyzeImage = null;    // data URL re-attached on every turn
let viewerAnalyzeBusy = false;

function viewerOpenAnalyze() {
    const item = galleryItems[viewerIndex];
    viewerAnalyzeOutput = item ? item.name : "";
    const target = $("viewer-analyze-target");
    if (target) target.textContent = item ? item.name : "—";
    // Mutually exclusive with the other right-side panes.
    viewerDetailsOpen = false;
    $("viewer-details-pane").hidden = true;
    $("viewer-details").textContent = "Details";
    $("viewer-rate-pane").hidden = true;
    $("viewer-rate").textContent = "★ Rate";
    viewerRateOutput = "";
    viewerAskImageOpen = false;
    $("viewer-ask-pane").hidden = true;
    $("viewer-ask-ai").textContent = "💬 Ask AI";
    viewerAnalyzeOpen = true;
    $("viewer-analyze-pane").hidden = false;
    viewerZoomFit();
    log(`[Dashboard] AI Vision analyze pane opened for ${viewerAnalyzeOutput}.`);
}

function viewerCloseAnalyze() {
    // Hide ONLY — the refinement thread is kept so re-clicking Analyze for
    // the same image resumes the conversation instead of restarting it.
    viewerAnalyzeOpen = false;
    $("viewer-analyze-pane").hidden = true;
    viewerZoomFit();
}

/* Full reset — used when the viewer opens/navigates to a DIFFERENT image, so
   a stale conversation can never bleed onto the new image. */
function viewerResetAnalyze() {
    viewerAnalyzeOpen = false;
    $("viewer-analyze-pane").hidden = true;
    viewerAnalyzeOutput = "";
    viewerAnalyzeHistory = [];
    viewerAnalyzeImage = null;
    const convo = $("viewer-analyze-convo");
    if (convo) convo.innerHTML = "";
    const note = $("viewer-analyze-note");
    if (note) note.value = "";
}

async function sendAnalyzeVision() {
    const item = galleryItems[viewerIndex];
    if (!item) {
        toast("No image is selected for analysis.", "error");
        return;
    }
    if (viewerIsVideo || /\.(mp4|webm)$/i.test(item.name || "")) {
        toast("AI Vision analysis works on images only — videos cannot be analyzed.", "error");
        return;
    }
    // If the pane is already open for THIS image with a live conversation,
    // just reveal it — never wipe the user's refinement thread.
    if (viewerAnalyzeOutput === item.name && viewerAnalyzeHistory.length) {
        $("viewer-analyze-pane").hidden = false;
        $("viewer-analyze-note").focus();
        return;
    }
    viewerOpenAnalyze();
    const imageData = await downscaleImageToDataUrl(item.url);
    if (!imageData) {
        toast("Could not prepare the image for the AI — analysis cancelled.", "error");
        return;
    }
    viewerAnalyzeImage = imageData;
    viewerAnalyzeHistory = [];
    // Recipe details ride along (the same parts the Ask-AI pane sends) so the
    // AI can connect what it SEES to what made the image.
    let parts = [];
    try {
        const ep = await api(`/api/tracking/episode/${encodeURIComponent(item.name)}`);
        parts = [
            `image: ${ep.output}`,
            `prompt: ${ep.prompt || "(unknown)"}`,
            `model: ${ep.checkpoint || "?"}`,
            `loras: ${(Array.isArray(ep.loras) && ep.loras.length) ? ep.loras.join(", ") : "none"}`,
            `steps: ${ep.steps ?? "?"} | cfg: ${ep.cfg ?? "?"} | sampler: ${ep.sampler || "?"}/${ep.scheduler || "?"} | seed: ${ep.seed ?? "?"}`,
        ];
    } catch (epErr) {
        parts = [`image: ${item.name}`, "(recipe details unavailable — analyze from the image itself)"];
    }
    const header = "[ANALYZE WITH AI VISION — the user clicked the Analyze button in the image viewer. Perform the VISUAL ANALYSIS PROTOCOL on the ATTACHED PICTURE: observe every criterion, hunt mismatches first, predict the user's reaction per criterion, then ask for the user's verdict. This is NOT a generation request — do not propose a plan. The user refines your analysis in the viewer pane beside the image, so keep replies compact.]";
    await sendViewerAnalyze(`${header}\n\nImage recipe details:\n${parts.join("\n")}\n\nAnalyze this image against my visual taste profile and predict how I would feel about it.`);
}

/* One turn of the in-viewer analysis conversation. Runs on the SAME streaming
   endpoint as the assistant panel but keeps its OWN history and renders into
   the viewer pane, so the user keeps the image in view while refining. */
async function sendViewerAnalyze(text) {
    const convo = $("viewer-analyze-convo");
    if (!convo || viewerAnalyzeBusy) return;
    const clean = String(text || "").trim();
    if (!clean) return;
    viewerAnalyzeBusy = true;
    const sendBtn = $("viewer-analyze-send");
    if (sendBtn) sendBtn.disabled = true;

    // CONDENSED BUT RECOVERABLE (user request 2026-09-25): long refinement
    // messages render as a preview with a Show more/less toggle — the full
    // text is always one click away, never truncated beyond recovery.
    const userMsg = document.createElement("div");
    userMsg.className = "msg msg-user";
    const userText = document.createElement("div");
    userText.className = "viewer-analyze-msgtext";
    userMsg.appendChild(userText);
    if (clean.length > 400) {
        userText.textContent = clean.slice(0, 400) + "…";
        const expandBtn = document.createElement("button");
        expandBtn.type = "button";
        expandBtn.className = "btn btn-ghost btn-small viewer-analyze-expand";
        expandBtn.textContent = "Show more";
        let expanded = false;
        expandBtn.addEventListener("click", () => {
            expanded = !expanded;
            userText.textContent = expanded ? clean : (clean.slice(0, 400) + "…");
            expandBtn.textContent = expanded ? "Show less" : "Show more";
        });
        userMsg.appendChild(expandBtn);
    } else {
        userText.textContent = clean;
    }
    convo.appendChild(userMsg);
    // PROMPT VIEWER (user request 2026-09-26): the user's message is a button.
    makeUserMessageClickable(userMsg);

    const statusEl = document.createElement("div");
    statusEl.className = "msg viewer-analyze-status";
    statusEl.textContent = "Analyzing…";
    convo.appendChild(statusEl);
    convo.scrollTop = convo.scrollHeight;

    // MODEL THINKING IN THE VISION PANE (user request 2026-09-25, Mods line 19):
    // the pane must look, feel, and behave EXACTLY like the AI panel — same
    // collapsible "Thinking" toggle, same live streaming, same scroll-lock
    // algorithm. Hidden until reasoning starts. The per-block copy button was
    // REMOVED (Mods_to_make.md line 3, 2026-09-28).
    const thinkingToggle = document.createElement("details");
    thinkingToggle.className = "assistant-thinking";
    thinkingToggle.hidden = true;
    const thinkingSummary = document.createElement("summary");
    thinkingSummary.innerHTML = BRAIN_ICON_SVG + '<span class="thinking-label">Thinking</span><span class="thinking-dots">…</span>';
    const thinkingBody = document.createElement("div");
    thinkingBody.className = "assistant-thinking-body";
    thinkingToggle.appendChild(thinkingSummary);
    thinkingToggle.appendChild(thinkingBody);
    convo.appendChild(thinkingToggle);
    // Same LOCK ALGORITHM as the AI panel: the thinking pane follows new
    // thoughts by DEFAULT; scrolling up inside it unlocks, scrolling back to
    // the bottom re-locks.
    let thinkingLocked = true;
    thinkingBody.addEventListener("scroll", () => {
        const distFromBottom = thinkingBody.scrollHeight - thinkingBody.scrollTop - thinkingBody.clientHeight;
        thinkingLocked = distFromBottom < 24;
    });

    const replyEl = document.createElement("div");
    replyEl.className = "msg msg-ai";
    convo.appendChild(replyEl);

    try {
        const safeHistory = viewerAnalyzeHistory.map((h) => ({
            role: String(h.role),
            content: typeof h.content === "string" ? h.content : JSON.stringify(h.content),
        }));
        const resp = await fetch("/api/assistant/chat/stream", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                message: clean,
                history: safeHistory,
                conversation_id: state.conversationId,
                session_id: await ownSessionId(),
                ...(viewerAnalyzeImage ? { image_data: viewerAnalyzeImage } : {}),
            }),
        });
        if (!resp.ok || !resp.body) {
            let detail = `HTTP ${resp.status}`;
            try { const p = await resp.json(); detail = p.detail ?? detail; } catch { /* keep */ }
            throw new Error(detail);
        }
        const reader = resp.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        let replyText = "";
        let reasoningText = "";
        let actions = [];
        let plan = [];
        let done = false;
        while (true) {
            const { value, done: streamDone } = await reader.read();
            if (streamDone) break;
            buffer += decoder.decode(value, { stream: true });
            let idx;
            while ((idx = buffer.indexOf("\n\n")) !== -1) {
                const rawEvent = buffer.slice(0, idx);
                buffer = buffer.slice(idx + 2);
                const dataLine = rawEvent.split("\n").find((l) => l.startsWith("data:"));
                if (!dataLine) continue;
                const data = dataLine.slice(5).trim();
                if (!data) continue;
                let evt;
                try { evt = JSON.parse(data); } catch { continue; }
                if (evt.type === "status") {
                    statusEl.textContent = evt.message || "Analyzing…";
                } else if (evt.type === "reasoning") {
                    // MODEL THINKING (user request 2026-09-25): stream the
                    // reasoning live into the same collapsible toggle the AI
                    // panel uses — identical behavior, pane-local scroll.
                    thinkingToggle.hidden = false;
                    thinkingToggle.classList.add("streaming");
                    reasoningText += evt.delta || "";
                    thinkingBody.textContent = reasoningText;
                    if (thinkingLocked) thinkingBody.scrollTop = thinkingBody.scrollHeight;
                } else if (evt.type === "content") {
                    replyText += evt.delta || "";
                    // FENCE-AWARE (user request 2026-09-28): never show raw JSON.
                    replyEl.innerHTML = renderMarkdown(stripFencedBlocks(replyText));
                    convo.scrollTop = convo.scrollHeight;
                } else if (evt.type === "fetch") {
                    // CONTEXT-FETCH RECEIPT (context-fetch redesign): the AI
                    // fetched local app data this round.
                    statusEl.textContent = "Fetched app data — continuing…";
                } else if (evt.type === "done") {
                    replyText = typeof evt.reply === "string" ? evt.reply : (replyText || "");
                    reasoningText = typeof evt.reasoning === "string" ? evt.reasoning : reasoningText;
                    actions = Array.isArray(evt.actions) ? evt.actions : [];
                    plan = Array.isArray(evt.plan) ? evt.plan : [];
                    // PROMPT VIEWER (user request 2026-09-26): stash the exact
                    // prompt parts on this user message's button.
                    if (Array.isArray(evt.prompt_parts)) userMsg._promptParts = evt.prompt_parts;
                    if (typeof evt.model === "string") userMsg._promptModel = evt.model;
                    done = true;
                    break;
                } else if (evt.type === "error") {
                    throw new Error(evt.message || "Assistant error");
                }
            }
            if (done) break;
        }
        statusEl.remove();
        // If no reasoning was streamed, remove the empty toggle (same as the
        // AI panel); otherwise it stays populated and collapsible.
        thinkingToggle.classList.remove("streaming");
        if (!reasoningText) thinkingToggle.remove();
        replyEl.innerHTML = renderMarkdown(stripFencedBlocks(replyText) || "(no analysis returned)");
        viewerAnalyzeHistory.push({ role: "user", content: clean });
        viewerAnalyzeHistory.push({ role: "assistant", content: replyText });
        // Approval cards render INSIDE the Vision pane (user request
        // 2026-09-25, after the live failure where the panel cards opened
        // BEHIND the viewer overlay and were never seen).
        if (Array.isArray(actions) && actions.length) {
            if (typeof window.__assistantActionCardsBridge === "function") {
                window.__assistantActionCardsBridge(actions, convo);
            } else {
                const note = document.createElement("div");
                note.className = "msg viewer-analyze-status";
                note.textContent = `The AI proposed ${actions.length} approval card(s) — open the AI panel to review them.`;
                convo.appendChild(note);
            }
        }
        if (Array.isArray(plan) && plan.length) {
            const note = document.createElement("div");
            note.className = "msg viewer-analyze-status";
            note.textContent = "⚠ The AI proposed a generation plan from the analysis — it was NOT run. Ask it in the AI panel if you want anything generated.";
            convo.appendChild(note);
            log("[Dashboard] AI Vision analysis reply carried a plan — NOT executed from the viewer pane.", "warn");
        }
        log(`[Dashboard] AI Vision analysis reply for ${viewerAnalyzeOutput} (${replyText.length} chars, ${actions.length} action(s)).`, "ok");
    } catch (err) {
        statusEl.remove();
        // a fold left over from a failed turn must not keep "streaming" (or sit empty)
        thinkingToggle.classList.remove("streaming");
        if (thinkingToggle.hidden) thinkingToggle.remove();
        const errMsg = document.createElement("div");
        errMsg.className = "msg msg-err";
        errMsg.textContent = `Analysis failed: ${err?.message || err}`;
        convo.appendChild(errMsg);
        log(`[Dashboard] AI Vision analysis failed: ${err?.message || err}`, "err");
    } finally {
        viewerAnalyzeBusy = false;
        const sendBtn = $("viewer-analyze-send");
        if (sendBtn) sendBtn.disabled = false;
        convo.scrollTop = convo.scrollHeight;
    }
}

function sendViewerAnalyzeRefinement() {
    const noteBox = $("viewer-analyze-note");
    const text = (noteBox.value || "").trim();
    if (!text) {
        toast("Type your refinement first.", "error");
        return;
    }
    noteBox.value = "";
    sendViewerAnalyze(text);
}

function closeViewer() {
    $("viewer-overlay").hidden = true;
    // Stop any playing video so audio never lingers after close.
    const vid = $("viewer-video");
    if (vid && !vid.paused) vid.pause();
    viewerResetAnalyze();
    log("[Dashboard] Viewer closed.");
}

/* Compute the largest size that fits the stage while keeping the media's
   true aspect ratio (mirrors the feedback window's sizeImageToFit logic). */
function viewerFitSize() {
    const stage = $("viewer-stage");
    const availW = Math.max(80, stage.clientWidth - 24);
    const availH = Math.max(80, stage.clientHeight - 24);
    const media = viewerMedia();
    const nw = media.naturalWidth || media.videoWidth || 0;
    const nh = media.naturalHeight || media.videoHeight || 0;
    if (!nw || !nh) return { w: availW, h: availH };
    const ratio = nw / nh;
    let w = availW, h = w / ratio;
    if (h > availH) { h = availH; w = h * ratio; }
    return { w: Math.max(1, Math.round(w)), h: Math.max(1, Math.round(h)) };
}

function applyViewerTransform() {
    const media = viewerMedia();
    const { w, h } = viewerFitSize();
    media.style.width = `${w}px`;
    media.style.height = `${h}px`;
    // ROTATION (Mods_to_make.md line 5, 2026-09-28): rotate() is applied AFTER
    // scale so the pan/zoom math is unchanged; the rotation is reset per image.
    media.style.transform = `translate(${viewerPanX}px, ${viewerPanY}px) scale(${viewerZoom}) rotate(${viewerRotation}deg)`;
    $("viewer-zoom-pct").textContent = `${Math.round(viewerZoom * 100)}%`;
}

/* ROTATE 90° CLOCKWISE (Mods_to_make.md line 5, 2026-09-28): each click adds
   90°; the rotation is reset to 0 when a new image is opened. */
function viewerRotate() {
    viewerRotation = (viewerRotation + 90) % 360;
    applyViewerTransform();
    log(`[Dashboard] Viewer rotated to ${viewerRotation}°.`);
}

/* Zoom the viewer by `factor` (e.g. 1.15 = zoom in). When `anchorX`/`anchorY`
   (the cursor's client coordinates) are given, the image-local point under the
   cursor stays FIXED on screen — the classic zoom-to-cursor behavior. Without
   an anchor (the +/− buttons) it zooms around the stage center as before.
   The transform is `translate(pan) scale(zoom)` with transform-origin at the
   element center, so the pan is derived from the image's on-screen bounding
   box: pan = rect.topLeft - stageCenter + (w*zoom/2, h*zoom/2). */
function viewerZoomBy(factor, anchorX = null, anchorY = null) {
    const oldZoom = viewerZoom;
    const newZoom = Math.max(0.1, Math.min(8, oldZoom * factor));
    if (anchorX !== null && anchorY !== null) {
        const media = viewerMedia();
        const rect = media.getBoundingClientRect();
        const stage = $("viewer-stage");
        const srect = stage.getBoundingClientRect();
        const cx = srect.left + srect.width / 2;
        const cy = srect.top + srect.height / 2;
        const { w, h } = viewerFitSize();
        const ratio = newZoom / oldZoom;
        // New image top-left that keeps the cursor's image-local point fixed:
        //   T' = anchor - (anchor - T) * ratio
        // then pan' = T' - stageCenter + (w*newZoom/2, h*newZoom/2).
        viewerPanX = (anchorX - (anchorX - rect.left) * ratio) - cx + (w * newZoom) / 2;
        viewerPanY = (anchorY - (anchorY - rect.top) * ratio) - cy + (h * newZoom) / 2;
    }
    viewerZoom = newZoom;
    applyViewerTransform();
}

function viewerZoomFit() {
    viewerZoom = 1.0;
    viewerPanX = 0; viewerPanY = 0;
    applyViewerTransform();
}

function viewerNav(delta) {
    if (!viewerList().length) return;
    _openViewer(viewerIndex + delta);
}

// The strip renders only this many previews either side of the current image.
const VIEWER_STRIP_WINDOW = 40;

function renderViewerStrip() {
    const strip = $("viewer-strip");
    if (!strip) return;
    // STRIP IS OPTIONAL (report "Not showing images still", 2026-11-26): when the
    // user has the strip hidden the viewer must load ONLY the image on screen.
    // The old code built the strip on every open regardless of visibility, so the
    // browser fetched a preview for EVERY library item (1485 of them) and the
    // just-generated image sat queued behind that flood for minutes. Clear it and
    // do nothing while the strip is hidden.
    if (viewerStripHidden) {
        strip.replaceChildren();
        return;
    }
    strip.replaceChildren();
    // WINDOWED STRIP (same report): one <img> per library item meant 1485 image
    // requests at once. Only a window around the current image is built;
    // openViewer() re-renders it as the user navigates.
    const _items = viewerList();
    const total = _items.length;
    const start = Math.max(0, viewerIndex - VIEWER_STRIP_WINDOW);
    const end = Math.min(total, viewerIndex + VIEWER_STRIP_WINDOW + 1);
    for (let i = start; i < end; i += 1) {
        const item = _items[i];
        const thumb = document.createElement("img");
        // loading MUST be set BEFORE src, or the browser ignores it and fetches
        // every preview immediately (the ordering bug behind the flood).
        thumb.loading = "lazy";
        thumb.src = item.thumb ? `${item.thumb}&v=${item.mtime || 0}` : `${item.url}?v=${item.mtime || 0}`;
        thumb.alt = item.name;
        thumb.title = item.name;
        thumb.className = i === viewerIndex ? "viewer-strip-thumb active" : "viewer-strip-thumb";
        thumb.addEventListener("click", () => _openViewer(i));
        strip.appendChild(thumb);
    }
    // Scroll the active thumbnail into the middle of the (vertical) strip.
    const active = strip.children[viewerIndex - start];
    if (active) {
        const top = active.offsetTop - strip.clientHeight / 2 + active.clientHeight / 2;
        strip.scrollTo({ top: Math.max(0, top), behavior: "smooth" });
    }
}

/* Fetch the embedded recipe summaries and cache them; the Details panel
   matches the current image by filename. `force` (fix 2026-09-21) bypasses
   the cache so a stale entry can be re-fetched when the current image is
   missing from it. */
async function ensureViewerMeta(force = false) {
    // ATTACHMENTS: gallery metadata never covers a reference/saved file, so the
    // attachment path reads the recipe from the file itself (see
    // ensureAttachmentRecipe). Return the cache untouched so nothing mismatches.
    if (viewerSource === "attachment") return viewerMetaCache;
    // ONE PICTURE AT A TIME (user request 2026-12-13): fetch the details of the
    // picture on screen only, by name. Every picture has details (the old list
    // covered only the newest 25), and a second ask for the same picture shares
    // the request already in flight.
    const item = viewerList()[viewerIndex];
    if (!item || !item.name) return viewerMetaCache;
    const name = item.name;
    if (!force && viewerMetaCache.some((m) => m.name === name && !m.empty)) return viewerMetaCache;
    viewerMetaFailed.delete(name);
    let pending = viewerMetaInflight.get(name);
    if (!pending) {
        pending = (async () => {
            try {
                const row = await api(`/api/outputs/details?name=${encodeURIComponent(name)}&date=${encodeURIComponent(item.date || "")}`);
                if (row && typeof row === "object") {
                    const entry = { ...row, name, summary: row.summary || {}, graph: row.graph || null, empty: !!(window.AHDetails && window.AHDetails.isEmpty(row)) };
                    const at = viewerMetaCache.findIndex((m) => m.name === name);
                    if (at >= 0) viewerMetaCache[at] = entry; else viewerMetaCache.push(entry);
                } else {
                    viewerMetaFailed.add(name);
                    log(`[Dashboard] The details of ${name} came back empty.`, "warn");
                }
            } catch (err) {
                viewerMetaFailed.add(name);
                log(`[Dashboard] Could not load the details of ${name}: ${err?.message || err}`, "warn");
            } finally {
                viewerMetaInflight.delete(name);
            }
        })();
        viewerMetaInflight.set(name, pending);
    }
    await pending;
    return viewerMetaCache;
}

/* EXPERIMENT TEST INTENT (user mandate 2026-09-20): show the AI's intent for
   the CURRENT image above the feedback box. The intent is read from the
   image's own metadata (summary.intent). Re-rendered whenever the metadata
   cache refreshes (fix 2026-09-21: the cache was fetched once and never
   invalidated, so images generated AFTER the first fetch showed no intent). */
function renderViewerRateIntent() {
    const intentEl = $("viewer-rate-intent");
    if (!intentEl) return;
    const meta = (viewerMetaCache || []).find((m) => m.name === viewerRateOutput);
    const intent = (meta && meta.summary && meta.summary.intent) ? String(meta.summary.intent) : "";
    if (intent) {
        // IMAGE ID (user request 2026-09-24): prefix the intent with the
        // image's short ID so the user can reference it in feedback.
        const exp = (meta && meta.summary && meta.summary.experiment) || null;
        const idPrefix = (exp && exp.image_id) ? `[ID ${exp.image_id}] ` : "";
        intentEl.textContent = `🧪 ${idPrefix}${intent}`;
        intentEl.hidden = false;
    } else {
        intentEl.hidden = true;
    }
}

async function ensureAttachmentRecipe(name) {
    // Load one attached file's recipe (read from the file itself) into the same
    // cache the gallery path uses, so Details + Copy Prompt work unchanged.
    if (viewerMetaCache.some((m) => m.name === name)) return;
    try {
        const res = await api(`/api/attachment-recipe?name=${encodeURIComponent(name)}`);
        if (res && res.found && res.summary) {
            viewerMetaCache.push({ name, summary: res.summary, graph: res.graph || null });
        } else {
            viewerMetaCache.push({ name, summary: {}, graph: null, empty: true });
        }
    } catch (err) {
        viewerMetaFailed.add(name); // not cached: Retry asks again
        log(`[Dashboard] Could not read the attached image's recipe: ${err?.message || err}`, "warn");
    }
}

function renderViewerDetails() {
    const body = $("viewer-details-body");
    if (!body) return;
    const item = viewerList()[viewerIndex];
    if (!item) { body.innerHTML = ""; return; }
    const meta = (viewerMetaCache || []).find((m) => m.name === item.name);
    const failed = !meta && viewerMetaFailed.has(item.name);
    // ATTACHMENTS (user report 2026-11-27): the recipe is read from the attached
    // file itself; show the loading state until it arrives, then re-render.
    if (viewerSource === "attachment") {
        if (!meta && !failed) ensureAttachmentRecipe(item.name).then(() => renderViewerDetails());
    } else if (meta && !meta.empty) {
        viewerMetaRefreshedFor = "";
    } else if (!failed && viewerMetaRefreshedFor !== item.name) {
        // METADATA REFRESH (fix 2026-09-21): a missing or empty entry is fetched again,
        // ONCE per visit (viewerMetaRefreshedFor guards against a loop).
        viewerMetaRefreshedFor = item.name;
        ensureViewerMeta(true).then(() => renderViewerDetails());
    }
    if (!window.AHDetails) return;
    window.AHDetails.paint(body, {
        key: `${viewerSource}:${item.name}`, item, row: meta || null,
        status: meta ? "ok" : (failed ? "error" : "loading"),
        published: !!(window.__civitaiPublished && window.__civitaiPublished.has(item.name)),
        onRetry: () => {
            viewerMetaFailed.delete(item.name);
            viewerMetaRefreshedFor = "";
            renderViewerDetails();
        },
    });
}

function viewerToggleDetails() {
    viewerDetailsOpen = !viewerDetailsOpen;
    $("viewer-details-pane").hidden = !viewerDetailsOpen;
    $("viewer-details").textContent = viewerDetailsOpen ? "Hide details" : "Details";
    // Mutually exclusive with the rate, Ask-AI and Compare panes.
    if (viewerDetailsOpen && !$("viewer-rate-pane").hidden) {
        $("viewer-rate-pane").hidden = true;
        $("viewer-rate").textContent = "★ Rate";
        viewerRateOutput = "";
    }
    if (viewerDetailsOpen && viewerAskImageOpen) {
        $("viewer-ask-pane").hidden = true;
        // Mutually exclusive with the AI Vision analyze pane (thread KEPT).
        viewerAnalyzeOpen = false;
        $("viewer-analyze-pane").hidden = true;
        $("viewer-ask-ai").textContent = "💬 Ask AI";
        viewerAskImageOpen = false;
    }
    // Re-fit the image to the new stage size.
    viewerZoomFit();
    if (viewerDetailsOpen) ensureViewerMeta().then(() => renderViewerDetails());
}

function viewerToggleStrip() {
    viewerStripHidden = !viewerStripHidden;
    $("viewer-strip").hidden = viewerStripHidden;
    $("viewer-strip-toggle").textContent = viewerStripHidden ? "Show strip" : "Hide strip";
    try { localStorage.setItem("viewerStripHidden", viewerStripHidden ? "1" : "0"); } catch (e) { /* ignore */ }
    // RENDER ON SHOW (report "Not showing images still", 2026-11-26): the strip is
    // never built while it is hidden, so build it the moment the user shows it.
    renderViewerStrip();
    viewerZoomFit();
}

function viewerToggleFullscreen() {
    // Prefer the native pywebview window bridge (desktop app); fall back to
    // the browser Fullscreen API for the browser-served UI.
    if (window.pywebview && window.pywebview.api && window.pywebview.api.window) {
        window.pywebview.api.window.toggle_fullscreen().then((ok) => {
            log(`[Dashboard] Fullscreen toggled via native bridge (${ok ? "ok" : "no-op"}).`);
        }).catch((err) => {
            log(`[Dashboard] Native fullscreen toggle failed: ${err?.message || err}`, "warn");
        });
        return;
    }
    try {
        if (document.fullscreenElement) document.exitFullscreen();
        else document.documentElement.requestFullscreen();
    } catch (err) {
        log(`[Dashboard] Fullscreen toggle failed: ${err?.message || err}`, "warn");
    }
}

function viewerCopyPrompt() {
    const meta = (viewerMetaCache || []).find((m) => m.name === (viewerList()[viewerIndex] || {}).name);
    const prompt = (meta && window.AHDetails.normalise(meta, meta.name).prompts.positive) || "";
    if (!prompt) { toast("No prompt found for this image.", "error"); return; }
    copyToClipboard(prompt);
    toast("Prompt copied to the clipboard.", "success");
}

function viewerCopyAll() {
    const item = viewerList()[viewerIndex];
    const meta = (viewerMetaCache || []).find((m) => m.name === (item || {}).name);
    copyToClipboard(window.AHDetails.recipeText(item ? item.name : "?", meta));
    toast("Recipe copied to the clipboard.", "success");
}

/* "Save as recipe" — import the current output image through the SAME
   pipeline as the recipe import modal (draft -> AI autocomplete -> confirm). */
async function viewerSaveAsRecipe() {
    const item = galleryItems[viewerIndex];
    if (!item) return;
    closeViewer();
    $("recipe-drop").hidden = true;
    $("recipe-preview").hidden = true;
    $("recipe-overlay").hidden = false;
    showImportMessage("Reading the image's embedded recipe...", "info");
    try {
        const data = await api("/api/recipes/import-output", {
            method: "POST",
            body: JSON.stringify({ filename: item.name }),
        });
        recipeDraft = data.draft;
        // Show the source image in the import window (dynamic aspect ratio).
        showImportImageFromUrl(`${item.url}?v=${item.mtime || 0}`);
        renderRecipePreview(data.problems || [], []);
        // AI auto-completion for missing download links.
        const searchBtn = $("recipe-search-missing");
        if (searchBtn) { searchBtn.disabled = true; searchBtn.textContent = "Searching..."; }
        try {
            const auto = await api("/api/recipes/autocomplete", {
                method: "POST",
                body: JSON.stringify({ draft: recipeDraft }),
            });
            recipeDraft = auto.draft || recipeDraft;
            renderRecipePreview(auto.problems || [], auto.auto_notes || []);
            log(`[Dashboard] Recipe import from viewer: ${item.name} (${(auto.auto_notes || []).length} note(s), ${(auto.problems || []).length} item(s) need input).`);
        } catch (err) {
            log(`[Dashboard] AI auto-completion failed for ${item.name}: ${err?.message || err}`, "warn");
            if (searchBtn) { searchBtn.disabled = false; searchBtn.textContent = "🔍 Search for Missing Resources with AI"; }
        }
    } catch (err) {
        showImportMessage(`Import failed: ${err?.message || err}`, "error");
        log(`[Dashboard] Recipe import from viewer failed for ${item.name}: ${err?.message || err}`, "err");
    }
}

/* Show a URL-served image in the recipe import window (mirrors
   showImportImageFromBase64 but for a web URL — used by the viewer's
   "Save as recipe"). */
function showImportImageFromUrl(url) {
    const wrap = $("recipe-import-image-wrap");
    const img = $("recipe-import-image");
    if (!wrap || !img) return;
    img.onload = () => {
        wrap.hidden = false;
        const { w, h } = sizeImageToFit(img, 560);
        log(`[Dashboard] Import image sized: ${img.naturalWidth}x${img.naturalHeight} -> ${w}x${h}.`);
    };
    img.onerror = () => { wrap.hidden = true; };
    img.src = url;
}

/* ---------------- Init ---------------- */

/* ==================== Recipe Library ====================
   The user's manual database of proven generation recipes, imported from
   civitai-red PNG/MP4 files. The AI reads this library (read-only); the user
   creates and edits it through this UI. */

let recipeDraft = null;   // the current import draft being reviewed
let recipeFileKind = "image";

function recipeKindOf(filename) {
    return /\.(mp4|mov|m4v)$/i.test(filename || "") ? "video" : "image";
}

/* Every yes/no question goes through the app's own box (window.AHConfirm, ah_shell.js).
   Only an explicit click on the confirm button returns true: a cancelled, dismissed,
   unavailable or failed box means NO. One box at a time, so a double click cannot ask
   twice, and the second click of a double click is ignored inside the box. */
let askOpen = false;
async function askUser(opts) {
    if (askOpen) return false;
    if (typeof window.AHConfirm !== "function") {
        log(`[Dashboard] The confirm box is not available, so nothing was done for "${opts.title}".`, "err");
        return false;
    }
    askOpen = true;
    try {
        const answer = window.AHConfirm(opts);
        const box = [...document.querySelectorAll(".ah-ask:not(.ah-fade-out)")].pop();
        if (box) {
            box.addEventListener("click", (e) => { if (e.detail > 1) { e.preventDefault(); e.stopImmediatePropagation(); } }, true);
            const cancel = box.querySelector(".ah-ask-cancel");
            if (cancel) cancel.focus(); // a held or repeated Enter cancels instead of confirming
        }
        return (await answer) === true;
    } catch (err) {
        log(`[Dashboard] The confirm box failed, so nothing was done for "${opts.title}": ${err?.message || err}`, "err");
        return false;
    } finally {
        askOpen = false;
    }
}

/* Recipe deletion is never run without an explicit confirmation (user mandate 2026-08-31):
   `onConfirm` runs only when the user clicks the confirm button. */
async function confirmAction(message, onConfirm, okLabel = "Confirm") {
    const [title, ...rest] = String(message).split("\n\n");
    if (!(await askUser({ title, text: rest.join("\n\n"), confirmLabel: okLabel, danger: true }))) return;
    try { await onConfirm(); } catch (err) { /* caller handles */ }
}

async function refreshRecipes() {
    try {
        const lib = await api("/api/recipes");
        state.recipeLibrary = lib;
        const recipes = Object.values(lib.recipes || {}).sort((a, b) => (b.added_ts || 0) - (a.added_ts || 0));
        const box = $("recipe-list");
        box.innerHTML = "";
        $("recipe-empty").hidden = recipes.length > 0;
        for (const recipe of recipes) {
            const isVideo = (recipe.custom_nodes || []).some((p) => /video/i.test(p)) || recipeKindOf(recipe.source_png) === "video" || recipeKindOf(recipe.source_image) === "video";
            const missing = (recipe.missing_links || []).length;
            const item = document.createElement("div");
            item.className = "recipe-item";
            const settingsBits = Object.entries(recipe.settings || {})
                .filter(([k]) => ["steps", "cfg", "sampler", "scheduler"].includes(k))
                .map(([k, v]) => `${k}=${v}`).join(" · ");
            // THUMBNAIL PREVIEW (user mandate 2026-08-31): a small image/video at
            // the top of each card so the user can quickly see which image that
            // recipe came from. Uses the stored source image when available.
            const thumbSrc = recipe.source_image_url || "";
            const thumb = thumbSrc
                ? (isVideo
                    ? `<video class="recipe-thumb" src="${escapeHtml(thumbSrc)}" muted preload="metadata" title="${escapeHtml(recipe.name || recipe.id)}"></video>`
                    : `<img class="recipe-thumb" src="${escapeHtml(thumbSrc)}" alt="" loading="lazy" title="${escapeHtml(recipe.name || recipe.id)}">`)
                : "";
            item.innerHTML = `
                <div class="recipe-item-head">
                    ${thumb}
                    <div style="min-width:0; flex:1;">
                        <div class="recipe-item-title">
                            <span class="recipe-kind ${isVideo ? "video" : ""}">${isVideo ? "VIDEO" : "IMAGE"}</span>
                            <span>${escapeHtml(recipe.name || recipe.id)}</span>
                        </div>
                        <div class="recipe-item-meta">
                            ${(recipe.models || []).length} resource(s) · ${settingsBits || "settings in file"}
                            ${missing ? `<span class="missing">· ${missing} link(s) missing</span>` : "· all links set"}
                        </div>
                    </div>
                </div>
                <div class="recipe-item-actions">
                    <button class="btn btn-ghost btn-small recipe-use">Use</button>
                    <button class="btn btn-ghost btn-small recipe-edit" title="View and edit this recipe (fill in missing links, adjust settings)">Edit</button>
                    <button class="btn btn-ghost btn-small recipe-delete" title="Remove this recipe (models stay)">Delete</button>
                </div>`;
            item.querySelector(".recipe-use").addEventListener("click", () => {
                // Fill the generation form with the recipe's known values so a
                // pod launch can queue exactly these resources, and mark this
                // recipe as the generation source (its OWN graph is submitted).
                $("prompt-input").value = recipe.prompt || "";
                $("negative-input").value = recipe.negative_prompt || "";
                if (recipe.settings?.steps) $("steps-input").value = recipe.settings.steps;
                if (recipe.settings?.cfg) $("cfg-input").value = recipe.settings.cfg;
                // Model rows: ONLY the models the recipe's GRAPH actually loads
                // (fix 2026-08-29, seen live: an unused 8 GB checkpoint was
                // queued and downloaded on every boot because the whole model
                // list was queued). Falls back to the full list on older
                // backends that don't send graph_model_filenames.
                queueGraphModels(recipe);
                // Custom-node git URLs into the nodes box (resolved by the
                // backend from the registry). Any pack without a URL is flagged.
                const nodeUrls = recipe.custom_node_urls || [];
                const missingPacks = recipe.custom_node_missing || [];
                if (nodeUrls.length) {
                    $("nodes-input").value = nodeUrls.join("\n");
                }
                // Mark this recipe as the generation source.
                state.selectedRecipe = recipe.id;
                const missingLinks = (recipe.missing_links || []).length;
                const warnBits = [];
                if (missingLinks) warnBits.push(`${missingLinks} model link(s) missing`);
                if (missingPacks.length) warnBits.push(`${missingPacks.length} custom-node pack(s) need a URL (${missingPacks.join(", ")})`);
                const warn = warnBits.length ? ` — ${warnBits.join("; ")}` : "";
                const hint = $("recipe-source-hint");
                hint.hidden = false;
                hint.textContent = `Using recipe "${recipe.name}" — its own graph will be submitted.${warnBits.length ? ` ⚠ ${warnBits.join("; ")}` : ""}`;
                toast(`Recipe "${recipe.name}" selected. Generation will use its own graph.${warn}`, warnBits.length ? "warn" : "success");
                log(`Recipe "${recipe.name}" selected (id=${recipe.id}): ${(recipe.models || []).length} resource(s) queued, ${nodeUrls.length} custom-node URL(s), prompt/settings filled.${warn}`);
            });
            item.querySelector(".recipe-delete").addEventListener("click", () => {
                // CONFIRMATION (user mandate 2026-08-31): never delete a recipe
                // immediately — ask first with a styled modal.
                confirmAction(
                    `Delete recipe "${recipe.name}"?\n\nThis removes the recipe card and any models/workflows no longer used by other recipes. This cannot be undone.`,
                    async () => {
                        try {
                            await api(`/api/recipes/${encodeURIComponent(recipe.id)}`, { method: "DELETE" });
                            log(`Recipe "${recipe.name}" deleted.`);
                            toast(`Recipe "${recipe.name}" deleted.`, "success");
                            refreshRecipes();
                        } catch (err) {
                            toast(`Delete failed: ${err?.message || err}`, "error");
                        }
                    },
                    "Delete",
                );
            });
            item.querySelector(".recipe-edit").addEventListener("click", () => openRecipeEdit(recipe.id));
            box.appendChild(item);
        }
        console.log(`[Dashboard] Recipe library: ${recipes.length} recipe(s) shown.`);
    } catch (err) {
        log(`[Dashboard] Could not load the recipe library: ${err?.message || err}`, "err");
    }
}

// Queue model rows for a recipe — ONLY the models its graph actually loads
// (fix 2026-08-29, seen live: an unused 8 GB checkpoint was queued and
// downloaded on every boot because the recipe's WHOLE model list was queued).
// Falls back to the full list when the backend didn't send
// SYNC THE SERVER-SIDE MODEL QUEUE (fix 2026-08-31, seen live 13:06 run):
// the frontend's "Use" recipe button and add_model only touch the DOM model
// rows — they never updated runpod_manager.state.queued_models. So after the
// user clicked "Use" on a recipe while a pod was running, the server's queue
// still held the PREVIOUS recipe's models and the next generate was rejected
// with "recipe references model file(s) that are not queued". This POSTs the
// full current model-row list to /api/pod/models, which REPLACES the server
// queue with it. Called after every queue mutation (Use / add_model /
// clear_models). Fire-and-forget — a failed sync must never break the UI.
/* A model row added to a hidden session's stored form (same duplicate rule as addModelRow). */
function addStoredModel(sid, type, url, filename) {
    const form = sessionForm(sid);
    const list = form.models || (form.models = []);
    const u = String(url || "").trim(), n = String(filename || "").trim();
    if (!list.some((k) => (u && u === String(k.url || "").trim()) || (n && n === String(k.filename || "").trim()))) {
        list.push({ type, url: url || "", filename: filename || "", sizeMb: 0 });
    }
}

function syncServerQueue(forSid) {
    const sid = typeof forSid === "string" ? forSid : window.crdSessionId();
    const rows = (sid === window.crdSessionId()
        ? [...$("model-rows").children].map((r) => ({
            type: r.children[0]?.value || "checkpoints",
            url: r.children[1]?.value || "",
            filename: r.dataset.filename || "",
            size_mb: parseFloat(r.dataset.sizeMb) || 0,
        }))
        : (sessionForm(sid).models || []).map((m) => ({ type: m.type || "checkpoints", url: m.url || "", filename: m.filename || "", size_mb: m.sizeMb || 0 }))
    ).filter((m) => m.url);
    api("/api/pod/models", {
        method: "POST",
        body: JSON.stringify({ models: rows, session_id: sid }),
    }).then((res) => {
        if (res && res.ok) {
            log(`Server model queue synced: ${res.count} model(s).`, "ok");
        } else {
            log(`Server queue sync failed: ${res?.error || "unknown"}`, "err");
        }
    }).catch((err) => {
        log(`Server queue sync request error: ${err?.message || err}`, "err");
    });
}

// graph_model_filenames (older exe / version skew).
function queueGraphModels(recipe, sid = window.crdSessionId()) {
    // ACCUMULATION BY DESIGN (user mandate 2026-08-29): rows remain from
    // previously "Use"d recipes so a single pod session can generate from
    // multiple recipes with different model sets. Name collisions are deduped
    // by addModelRow. generate() now MATCHES the queued model the active
    // graph references, so extra rows are only disk — never injected into
    // the wrong loader (seen live 2026-08-28 run 2: the previous recipe's
    // diffusion model was injected into the wrong UNETLoader).
    const models = (state.recipeLibrary?.models || {});
    const graphFiles = Array.isArray(recipe.graph_model_filenames) ? recipe.graph_model_filenames : null;
    const wanted = (recipe.models || []).filter((m) => {
        if (!graphFiles) return true; // defensive fallback: queue everything
        return graphFiles.includes(m.filename);
    });
    const skipped = (recipe.models || []).length - wanted.length;
    for (const m of wanted) {
        const libModel = models[m.filename] || {};
        const type = m.type === "models" ? "checkpoints" : (m.type || "checkpoints");
        if (sid === window.crdSessionId()) addModelRow(type, libModel.url || "", m.filename);
        else addStoredModel(sid, type, libModel.url || "", m.filename);
    }
    if (skipped > 0) {
        log(`Recipe "${recipe.name}": queued ${wanted.length} graph-referenced model(s), skipped ${skipped} the graph never loads (faster + cheaper boots).`);
    }
    // SERVER QUEUE SYNC (fix 2026-08-31): the server's queued_models must
    // mirror the DOM rows or a generate right after "Use" validates against a
    // stale queue (seen live 13:06 run).
    syncServerQueue(sid);
}

function openRecipeModal() {
    recipeDraft = null;
    recipeConflicts = [];
    // FIRST SCREEN: the drop box to select a file (user mandate 2026-08-28).
    $("recipe-drop").hidden = false;
    $("recipe-preview").hidden = true;
    const msgBox = $("recipe-import-message");
    if (msgBox) msgBox.hidden = true;
    renderConflicts([]);
    renderAutoNotes([]);
    // Reset the split-screen image pane so a stale source image from a previous
    // import never lingers (user mandate 2026-08-31).
    const imgWrap = $("recipe-import-image-wrap");
    if (imgWrap) imgWrap.hidden = true;
    // Hide the file-merge selector — it only shows after a browser import
    // (user mandate 2026-08-31).
    const mergeBox = $("recipe-file-merge");
    if (mergeBox) mergeBox.hidden = true;
    $("recipe-overlay").hidden = false;
    // Load any drafts the TamperMonkey bridge sent (user mandate 2026-08-28).
    loadReceivedDrafts();
}

/* Load the list of recipe drafts received from the TamperMonkey bridge and
   render them on the import window's first screen, each with an Import button. */
async function loadReceivedDrafts() {
    const box = $("recipe-drafts");
    const list = $("recipe-drafts-list");
    if (!box || !list) return;
    try {
        const data = await api("/api/recipes/import-from-url/list");
        const drafts = Array.isArray(data.drafts) ? data.drafts : [];
        if (!drafts.length) {
            box.hidden = true;
            list.innerHTML = "";
            return;
        }
        box.hidden = false;
        list.innerHTML = "";
        for (const d of drafts) {
            const item = document.createElement("div");
            item.className = "recipe-draft-item";
            const name = d.name || d.image_url || "Image";
            const meta = `${d.model_count || 0} model(s)` + (d.prompt ? ` · ${String(d.prompt).slice(0, 60)}…` : "");
            item.innerHTML = `
                <div class="draft-info">
                    <div class="draft-name" title="${escapeHtml(d.image_url || "")}">${escapeHtml(name)}</div>
                    <div class="draft-meta">${escapeHtml(meta)}</div>
                </div>
                <button class="btn btn-ghost btn-small" data-url="${escapeHtml(d.image_url || "")}">Import</button>`;
            item.querySelector("button").addEventListener("click", () => importDraftFromUrl(d.image_url));
            list.appendChild(item);
        }
        log(`[Dashboard] Loaded ${drafts.length} received draft(s) from the bridge.`);
    } catch (err) {
        box.hidden = true;
        log(`[Dashboard] Could not load received drafts: ${err?.message || err}`, "warn");
    }
}

/* Import a specific received draft (from the bridge) by its image URL. */
async function importDraftFromUrl(imageUrl) {
    if (!imageUrl) return;
    showImportMessage("Pulling model metadata from the image page...", "info");
    log(`[Dashboard] Importing received draft for: ${imageUrl}`);
    try {
        const data = await api(`/api/recipes/import-from-url/latest?url=${encodeURIComponent(imageUrl)}`);
        recipeDraft = data.draft;
        $("recipe-drop").hidden = true;
        $("recipe-preview").hidden = true;
        $("recipe-overlay").hidden = false;
        renderRecipePreview(data.problems || [], []);
        showImportMessage("Metadata pulled from the image page. Review the resources below, then run the AI search for any missing links.", "info");
        log(`[Dashboard] Draft import done: ${(data.draft.models || []).length} model(s), ${(data.problems || []).length} problem(s).`);
        // CONSUME THE DRAFT (user mandate 2026-08-31): the card was imported —
        // remove it from the backend store so it does not clutter the import
        // window's first screen on the next open.
        try {
            await api("/api/recipes/import-from-url/remove", {
                method: "POST",
                body: JSON.stringify({ url: imageUrl }),
            });
            loadReceivedDrafts();
        } catch (err) {
            log(`[Dashboard] Could not remove the consumed draft: ${err?.message || err}`, "warn");
        }
        // FILE MERGE (user mandate 2026-08-31): the user's workflow is to send
        // the browser metadata AND the downloaded image, then merge both. Show
        // the "Add the downloaded image file" selector in the second window so
        // the file's embedded ComfyUI graph merges with the browser's data.
        const mergeBox = $("recipe-file-merge");
        if (mergeBox) {
            mergeBox.hidden = false;
            $("recipe-merge-file-name").textContent = "";
        }
    } catch (err) {
        const msg = err?.message || String(err);
        showImportMessage(`Import failed: ${msg}`, "error");
        log(`[Dashboard] Draft import FAILED: ${msg}`, "err");
    }
}

/* MERGE THE DOWNLOADED IMAGE FILE with the current browser draft (user mandate
   2026-08-31). The user's import workflow is: (1) send the metadata from the
   browser, (2) click Import on the browser card, (3) select the downloaded
   image file in the second window so its embedded ComfyUI graph merges with
   the browser's metadata (URLs, prompt). The file is the source of truth for
   the graph; the browser draft is the source of truth for download URLs.

   NO-METADATA FILE (fix 2026-08-31, user report): when the selected file has
   NO embedded ComfyUI metadata (an image-only draft), the merge must NOT run —
   the empty file draft would replace the browser's data. Instead we keep the
   browser draft untouched and only attach the file's stored source image. */
async function mergeRecipeWithFile(file) {
    if (!file || !recipeDraft) return;
    showImportMessage("Reading the image file's embedded recipe...", "info");
    log(`[Dashboard] Merging downloaded file ${file.name} with the browser draft.`);
    try {
        const buf = new Uint8Array(await file.arrayBuffer());
        let bin = "";
        const CHUNK = 0x8000;
        for (let i = 0; i < buf.length; i += CHUNK) {
            bin += String.fromCharCode.apply(null, buf.subarray(i, i + CHUNK));
        }
        const data = await api("/api/recipes/import", {
            method: "POST",
            body: JSON.stringify({ filename: file.name, data_base64: btoa(bin) }),
        });
        const fileDraft = data.draft;
        // Show the file's image in the split-screen pane.
        showImportImage(file);
        // NO-METADATA FILE: keep the browser draft as-is, only attach the
        // file's stored source image (fix 2026-08-31, user report).
        const fileHasMetadata = (fileDraft.models || []).length > 0 || Object.keys(fileDraft.workflow || {}).length > 0;
        if (!fileHasMetadata) {
            if (fileDraft.source_image) recipeDraft.source_image = fileDraft.source_image;
            $("recipe-merge-file-name").textContent = file.name;
            renderRecipePreview(data.problems || [], []);
            showImportMessage("The image has no embedded recipe — the browser data was kept unchanged and the image was attached.", "info");
            log(`[Dashboard] Image-only file attached to the browser draft (no metadata to merge).`);
            return;
        }
        // Merge: file = graph source, browser draft = URL source.
        const merged = await api("/api/recipes/merge", {
            method: "POST",
            body: JSON.stringify({ file_draft: fileDraft, script_draft: recipeDraft }),
        });
        recipeDraft = merged.draft || recipeDraft;
        const conflicts = Array.isArray(merged.conflicts) ? merged.conflicts : [];
        if (conflicts.length) {
            showImportMessage(`⚠ ${conflicts.length} conflicting value(s) between the file and the image page. Review the resource rows below — the file's value is used by default; use the buttons to take the image page's value instead.`, "warn");
            renderConflicts(conflicts);
        } else {
            renderConflicts([]);
        }
        // Re-render with the merged data, then run the AI missing-data search.
        renderRecipePreview(data.problems || [], []);
        $("recipe-merge-file-name").textContent = file.name;
        // UX (user mandate 2026-08-31): no full-width status message — the
        // "Search for Missing Resources" button shows "Searching..." instead.
        const searchBtn = $("recipe-search-missing");
        if (searchBtn) { searchBtn.disabled = true; searchBtn.textContent = "Searching..."; }
        try {
            const auto = await api("/api/recipes/autocomplete", {
                method: "POST",
                body: JSON.stringify({ draft: recipeDraft }),
            });
            recipeDraft = auto.draft || recipeDraft;
            renderRecipePreview(auto.problems || [], auto.auto_notes || []);
            log(`[Dashboard] Merge + autocomplete done: ${(auto.auto_notes || []).length} note(s), ${(auto.problems || []).length} item(s) still need input.`);
        } catch (err) {
            const msg = err?.message || String(err);
            showImportMessage(`AI search failed: ${msg}`, "error");
            log(`[Dashboard] AI auto-completion failed after merge: ${msg}`, "err");
        } finally {
            if (searchBtn) { searchBtn.disabled = false; searchBtn.textContent = "🔍 Search for Missing Resources with AI"; }
        }
    } catch (err) {
        const msg = err?.message || String(err);
        showImportMessage(`File merge failed: ${msg}`, "error");
        log(`[Dashboard] File merge FAILED for ${file.name}: ${msg}`, "err");
    }
}

function closeRecipeModal() {
    $("recipe-overlay").hidden = true;
    recipeDraft = null;
    recipeConflicts = [];
    renderConflicts([]);
    renderAutoNotes([]);
    // Hide the file-merge selector on close (it only shows after a browser import).
    const mergeBox = $("recipe-file-merge");
    if (mergeBox) mergeBox.hidden = true;
}

/* Show a message INSIDE the import window (fix 2026-08-28): errors and status
   must be visible in the modal itself, not behind the blurred background. */
function showImportMessage(message, kind = "info") {
    const box = $("recipe-import-message");
    if (!box) return;
    box.hidden = false;
    box.className = `recipe-import-message ${kind}`;
    box.textContent = message;
}

/* Import a recipe from a File object (drop box / standard file input). */
async function importRecipeFile(file) {
    if (!file) return;
    const buf = new Uint8Array(await file.arrayBuffer());
    let bin = "";
    const CHUNK = 0x8000;
    for (let i = 0; i < buf.length; i += CHUNK) {
        bin += String.fromCharCode.apply(null, buf.subarray(i, i + CHUNK));
    }
    await importRecipeFromBase64(file.name, btoa(bin), file);
}

/* Import a recipe from base64 content (native dialog returns this directly).
   `file` is optional — when present it is used to show the source image. */

async function importRecipeFromBase64(filename, dataBase64, file) {
    recipeFileKind = recipeKindOf(filename);
    log(`[Dashboard] Importing recipe from ${filename}...`);
    // Hide the drop box (first screen) and show the details window.
    $("recipe-drop").hidden = true;
    $("recipe-preview").hidden = true;
    $("recipe-overlay").hidden = false;
    showImportMessage("Reading the file's embedded recipe...", "info");
    let data;
    try {
        data = await api("/api/recipes/import", {
            method: "POST",
            body: JSON.stringify({ filename, data_base64: dataBase64 }),
        });
    } catch (err) {
        const msg = err?.message || String(err);
        showImportMessage(`Import failed: ${msg}`, "error");
        log(`[Dashboard] Recipe import failed for ${filename}: ${msg}`, "err");
        return;
    }
    recipeDraft = data.draft;
    // Show the imported image in the window (dynamic aspect ratio, like the
    // feedback window) so the user sees what the recipe came from.
    if (file) {
        showImportImage(file);
    } else {
        // MIME from the filename so JPG/WebP/GIF imports display correctly
        // (user mandate 2026-08-31: expanded format support).
        showImportImageFromBase64(dataBase64, mimeFromFilename(filename));
    }
    // MERGE (user mandate 2026-08-28): if the TamperMonkey bridge sent a draft
    // for this image, combine the file data (source of truth for the graph)
    // with the script data (source of truth for download URLs). Conflicts are
    // reported for the user to resolve.
    await mergeWithScriptDraft();
    // STEP 1 (fix 2026-08-28): render the EXTRACTED data IMMEDIATELY so the
    // user always sees what was in the file, even before the AI search runs.
    renderRecipePreview(data.problems || [], []);
    // STEP 2: then run the AI missing-data search (via OpenRouter web search)
    // and AUTOFILL the missing fields. The user sees the extracted data first,
    // then the AI fills in the gaps. UX (user mandate 2026-08-31): no full-width
    // status message — the "Search for Missing Resources" button shows
    // "Searching..." while it runs.
    const searchBtn = $("recipe-search-missing");
    if (searchBtn) { searchBtn.disabled = true; searchBtn.textContent = "Searching..."; }
    try {
        const auto = await api("/api/recipes/autocomplete", {
            method: "POST",
            body: JSON.stringify({ draft: recipeDraft }),
        });
        recipeDraft = auto.draft || recipeDraft;
        renderRecipePreview(auto.problems || [], auto.auto_notes || []);
        log(`[Dashboard] AI auto-completion done: ${(auto.auto_notes || []).length} note(s), ${(auto.problems || []).length} item(s) still need input.`);
    } catch (err) {
        const msg = err?.message || String(err);
        showImportMessage(`AI search failed: ${msg}`, "error");
        log(`[Dashboard] AI auto-completion failed: ${msg}`, "err");
    } finally {
        if (searchBtn) { searchBtn.disabled = false; searchBtn.textContent = "🔍 Search for Missing Resources with AI"; }
    }
}

/* Merge the file-imported draft with a matching script-scraped draft (user
   mandate 2026-08-28). The file is the source of truth for the graph; the
   script is the source of truth for download URLs. Conflicts are surfaced for
   the user to resolve.

   FIX 2026-08-28 (live test): the old code only chose the "most recent" script
   draft when the file's source_url was EMPTY. But a file import always sets
   `source_png` (the PNG's filename — e.g. "92cc395e....png" — which never
   matches a civitai.red image URL), so the URL-match failed and the merge
   silently never ran. The file's 7 URL-less models then replaced the script's
   8 URL-bearing ones. Now we ALWAYS fall back to the most recent script draft
   when no URL matches, so the merge runs and the script's data is preserved. */
async function mergeWithScriptDraft() {
    if (!recipeDraft) return;
    // Find a script draft whose image URL matches this file's source (if any).
    let scriptDraft = null;
    try {
        const list = await api("/api/recipes/import-from-url/list");
        const drafts = Array.isArray(list.drafts) ? list.drafts : [];
        if (drafts.length) {
            // Best match: a script draft whose image_url matches the file's
            // source url (if the file carries one).
            const fileUrl = recipeDraft.source_image_url || recipeDraft.source_png || "";
            const match = fileUrl
                ? drafts.find((d) => d.image_url && (d.image_url === fileUrl || d.image_url.endsWith(fileUrl) || fileUrl.endsWith(d.image_url)))
                : null;
            // ALWAYS fall back to the most recent script draft when no URL
            // match exists (fix 2026-08-28). The user clicks "Import" right
            // after the bridge sent the metadata, so the most recent IS the
            // image they imported.
            const chosen = match || drafts[drafts.length - 1];
            if (chosen) {
                const got = await api(`/api/recipes/import-from-url/latest?url=${encodeURIComponent(chosen.image_url)}`);
                scriptDraft = got.draft;
            }
        }
    } catch (err) {
        log(`[Dashboard] Could not find a matching script draft to merge: ${err?.message || err}`, "warn");
    }
    if (!scriptDraft) return;

    log(`[Dashboard] Merging file draft with script draft (${(scriptDraft.models || []).length} script model(s)).`);
    try {
        const merged = await api("/api/recipes/merge", {
            method: "POST",
            body: JSON.stringify({ file_draft: recipeDraft, script_draft: scriptDraft }),
        });
        recipeDraft = merged.draft || recipeDraft;
        const conflicts = Array.isArray(merged.conflicts) ? merged.conflicts : [];
        if (conflicts.length) {
            // Surface conflicts for the user to resolve, with a "File wins"
            // and "Image page wins" choice for every conflicted value. The
            // draft ALREADY carries the file's value, so choosing "File wins"
            // is a no-op; choosing "Image page wins" overwrites it.
            const lines = conflicts.map((c) => {
                if (c.type === "model_url") return `'${c.filename}': the file and the image page have different download links.`;
                if (c.type === "prompt") return "The prompt in the file differs from the one on the image page.";
                if (c.type === "negative_prompt") return "The negative prompt in the file differs from the one on the image page.";
                if (c.type === "metadata") return `Metadata '${c.key}' differs between the file and the image page.`;
                return "A data conflict was found.";
            });
            showImportMessage(`⚠ ${lines.length} conflicting value(s) between the file and the image page. Review the resource rows below — the file's value is used by default; use the buttons to take the image page's value instead.`, "warn");
            renderConflicts(conflicts);
            log(`[Dashboard] Merge conflicts: ${JSON.stringify(conflicts)}`, "warn");
        } else {
            renderConflicts([]);
            log(`[Dashboard] Merge complete: ${(recipeDraft.models || []).length} model(s) after merge.`);
        }
    } catch (err) {
        log(`[Dashboard] Merge failed: ${err?.message || err}`, "warn");
    }
}

/* The conflict items currently being shown in the import window (module-level
   so applyConflictChoice can re-render after applying a choice). */
let recipeConflicts = [];

/* Render a "conflicts" strip in the import window with a File / Image-page
   choice for every conflicted value (model URL, prompt, negative prompt,
   metadata). Choosing a side applies that side's value to recipeDraft
   immediately. */
function renderConflicts(conflicts) {
    recipeConflicts = Array.isArray(conflicts) ? conflicts : [];
    const box = $("recipe-conflicts");
    if (!box) return;
    if (!recipeConflicts.length) {
        box.hidden = true;
        box.innerHTML = "";
        return;
    }
    box.hidden = false;
    const wrap = document.createElement("div");
    wrap.className = "conflict-list";
    for (const c of recipeConflicts) {
        const item = document.createElement("div");
        item.className = "conflict-item";
        const title = (c.type === "model_url")
            ? `Download link for '${escapeHtml(c.filename || c.filename || "")}'`
            : (c.type === "prompt" ? "Prompt"
                : (c.type === "negative_prompt" ? "Negative prompt"
                    : (c.type === "metadata" ? `Metadata '${escapeHtml(c.key || "")}'` : "Value")));
        const fileLabel = truncateValue((c.type === "model_url") ? (c.file_url || "— (none)") : (c.file_value || "— (empty)"));
        const scriptLabel = truncateValue((c.type === "model_url") ? (c.script_url || "— (none)") : (c.script_value || "— (empty)"));
        item.innerHTML = `
            <div class="conflict-title">${title} — file and image page disagree</div>
            <div class="conflict-row">
                <button class="btn btn-ghost btn-small conflict-file" title="Use the value from the file">File</button>
                <span class="conflict-val">${escapeHtml(fileLabel)}</span>
                <span class="conflict-vs">vs</span>
                <span class="conflict-val">${escapeHtml(scriptLabel)}</span>
                <button class="btn btn-ghost btn-small conflict-script" title="Use the value from the image page">Image page</button>
            </div>`;
        item.querySelector(".conflict-file").addEventListener("click", () => applyConflictChoice(c, "file"));
        item.querySelector(".conflict-script").addEventListener("click", () => applyConflictChoice(c, "script"));
        wrap.appendChild(item);
    }
    box.replaceChildren(wrap);
    log(`[Dashboard] Shown ${recipeConflicts.length} conflict(s) in the import window.`);
}

function truncateValue(v) {
    const s = String(v ?? "");
    return s.length > 70 ? s.slice(0, 70) + "…" : s;
}

/* Apply a conflict choice: "file" keeps recipeDraft as-is; "script" overwrites
   the conflicted value with the image page's value. Then re-renders. */
function applyConflictChoice(c, side) {
    if (!recipeDraft) return;
    if (c.type === "model_url") {
        const m = (recipeDraft.models || []).find((mm) => String(mm.filename || "") === String(c.filename || ""));
        if (m && side === "script") m.url = c.script_url || m.url;
    } else if (c.type === "prompt") {
        recipeDraft.settings = recipeDraft.settings || {};
        if (side === "script") recipeDraft.settings.prompt = c.script_value || recipeDraft.settings.prompt;
    } else if (c.type === "negative_prompt") {
        recipeDraft.settings = recipeDraft.settings || {};
        if (side === "script") recipeDraft.settings.negative_prompt = c.script_value || recipeDraft.settings.negative_prompt;
    } else if (c.type === "metadata") {
        recipeDraft.metadata = recipeDraft.metadata || {};
        if (side === "script") recipeDraft.metadata[c.key] = c.script_value;
    }
    showImportMessage(side === "script" ? "✓ Took the image page's value for this item." : "Kept the file's value for this item.", side === "script" ? "ok" : "info");
}

/* Show the imported image from a base64 data URL (native dialog path). The
   image lives in the split-screen image pane and is sized to its true aspect
   ratio by the shared helper (user mandate 2026-08-31). `mime` defaults to
   image/png but is set from the filename so JPG/WebP/GIF imports display too
   (user mandate 2026-08-31: expanded format support). */
function showImportImageFromBase64(dataBase64, mime = "image/png") {
    const wrap = $("recipe-import-image-wrap");
    const img = $("recipe-import-image");
    const vid = $("recipe-import-video");
    if (!wrap) return;
    const isVideo = String(mime || "").startsWith("video/");
    if (isVideo) {
        // VIDEO SOURCE (2026-11-23): a video import previews in the <video>
        // element, never an <img> (an <img> with an MP4 src silently fails).
        if (vid) {
            img.hidden = true;
            vid.onloadedmetadata = () => { wrap.hidden = false; };
            vid.src = `data:${mime || "video/mp4"};base64,${dataBase64}`;
            vid.hidden = false;
        }
        return;
    }
    if (!img) return;
    img.hidden = false;
    if (vid) vid.hidden = true;
    img.onload = () => {
        wrap.hidden = false;
        const { w, h } = sizeImageToFit(img, 560);
        log(`[Dashboard] Import image sized: ${img.naturalWidth}x${img.naturalHeight} -> ${w}x${h}.`);
    };
    img.onerror = () => { wrap.hidden = true; };
    img.src = `data:${mime};base64,${dataBase64}`;
}

/* Map a filename to a display MIME type for the base64 data URL (user mandate
   2026-08-31: expanded image format support). */
function mimeFromFilename(filename) {
    const ext = String(filename || "").toLowerCase().split(".").pop();
    switch (ext) {
        case "jpg": case "jpeg": return "image/jpeg";
        case "webp": return "image/webp";
        case "gif": return "image/gif";
        case "bmp": return "image/bmp";
        case "mp4": case "mov": case "m4v": return "video/mp4";
        default: return "image/png";
    }
}

/* Show the imported image in the import window with a dynamic aspect ratio
   (same approach as the feedback window) so the user sees the source image. */
function showImportImage(file) {
    const wrap = $("recipe-import-image-wrap");
    const img = $("recipe-import-image");
    const vid = $("recipe-import-video");
    if (!wrap) return;
    const url = URL.createObjectURL(file);
    const isVideo = /\.(mp4|webm|mov|m4v)$/i.test(file.name || "");
    if (isVideo) {
        // VIDEO SOURCE (2026-11-23): a video import previews in the <video>
        // element, never an <img> (an <img> with an MP4 src silently fails).
        if (vid) {
            img.hidden = true;
            vid.onloadedmetadata = () => { wrap.hidden = false; };
            vid.src = url;
            vid.hidden = false;
        }
        return;
    }
    if (!img) return;
    img.hidden = false;
    if (vid) vid.hidden = true;
    img.onload = () => {
        wrap.hidden = false;
        const { w, h } = sizeImageToFit(img, 560);
        log(`[Dashboard] Import image sized: ${img.naturalWidth}x${img.naturalHeight} -> ${w}x${h}.`);
    };
    img.onerror = () => { wrap.hidden = true; };
    img.src = url;
}

/* Render the AI auto-completion notes (user mandate 2026-08-28): what the AI
   resolved automatically and what it could not, so the user only reviews the
   AI's work instead of searching manually. */
function renderAutoNotes(notes) {
    const box = $("recipe-auto-notes");
    if (!box) return;
    if (!Array.isArray(notes) || notes.length === 0) {
        box.hidden = true;
        box.innerHTML = "";
        return;
    }
    box.hidden = false;
    const title = document.createElement("div");
    title.className = "auto-note-title";
    title.textContent = "AI auto-completion";
    const list = document.createElement("ul");
    for (const n of notes) {
        const li = document.createElement("li");
        li.textContent = (n && n.note) ? n.note : String(n);
        list.appendChild(li);
    }
    box.replaceChildren(title, list);
}

function renderRecipePreview(problems, notes) {
    $("recipe-preview").hidden = false;
    // The AI finished searching — hide the status message (the preview + notes
    // now show the result in the window).
    const msgBox = $("recipe-import-message");
    if (msgBox) msgBox.hidden = true;
    // Show the AI auto-completion notes (what it resolved and what it could
    // not). Kept separate from the problems banner so the user can see the
    // AI's work at a glance. (fix 2026-08-28: the notes arg was previously
    // accepted but never rendered.)
    renderAutoNotes(notes);
    // Name the recipe the source filename WITHOUT the extension (user mandate
    // 2026-08-28) so it's clear which image each recipe came from. The backend
    // already sets draft.name = path.stem; keep it verbatim (no underscore/
    // dash mangling).
    $("recipe-name").value = (recipeDraft.name || "").slice(0, 60);
    $("recipe-prompt").value = recipeDraft.settings?.prompt || "";
    $("recipe-negative").value = recipeDraft.settings?.negative_prompt || "";
    // PERSONAL NOTES (user mandate 2026-08-31): pre-fill from the draft (the
    // user's own thoughts on this image/recipe).
    $("recipe-personal-notes").value = recipeDraft.personal_notes || "";

    // Settings chips.
    const chips = Object.entries(recipeDraft.settings || {})
        .filter(([k, v]) => v !== null && v !== "" && !["prompt", "negative_prompt", "extra_prompts"].includes(k))
        .map(([k, v]) => `<span class="chip">${escapeHtml(k)}: <b>${escapeHtml(String(v))}</b></span>`)
        .join("");
    $("recipe-settings-summary").innerHTML = chips || `<span class="chip">no sampler settings found — they stay "workflow default"</span>`;

    // Resource rows. A model is LINKED if it has a URL (embedded OR resolved by
    // the AI) — only a genuinely empty URL is MISSING (fix 2026-08-28).
    const rows = $("recipe-model-rows");
    rows.innerHTML = "";
    for (const m of recipeDraft.models || []) {
        const row = document.createElement("div");
        row.className = "recipe-model-row";
        const hasUrl = Boolean(String(m.url || "").trim());
        const status = hasUrl ? "ok" : "warn";
        const statusText = hasUrl ? "LINKED" : "MISSING";
        row.innerHTML = `
            <span class="model-name" title="Click to copy: ${escapeHtml(m.filename)}">${escapeHtml(m.filename)}</span>
            <span class="model-type ${status}" title="${statusText}">${escapeHtml(m.type)}</span>
            <input class="input model-url" placeholder="Paste download link" value="${escapeHtml(m.url || "")}">
            <button class="btn btn-ghost btn-small btn-resolve" title="Look this link up and fill the type + filename">Resolve</button>
            <span title="${statusText}">${hasUrl ? "✓" : "⚠"}</span>`;
        // CLICK-TO-COPY MODEL NAME (user mandate 2026-08-31): the user copies
        // the real model name to search for it in their browser.
        row.querySelector(".model-name").addEventListener("click", async () => {
            const ok = await copyToClipboard(m.filename || "");
            toast(ok ? `Copied "${m.filename}" to the clipboard.` : "Copy failed — the clipboard is unavailable.", ok ? "success" : "error");
        });
        const urlInput = row.querySelector(".model-url");
        urlInput.addEventListener("input", (e) => { m.url = e.target.value.trim(); });
        // Resolve button (user mandate 2026-08-28): paste an archive/Civitai/HF
        // link and click Resolve to fill the type + filename from the live source.
        row.querySelector(".btn-resolve").addEventListener("click", async () => {
            const link = urlInput.value.trim();
            if (!link) { showImportMessage("Paste a download link first, then click Resolve.", "warn"); return; }
            const btn = row.querySelector(".btn-resolve");
            btn.disabled = true; btn.textContent = "...";
            try {
                const res = await api("/api/civitai/resolve", { method: "POST", body: JSON.stringify({ url: link }) });
                if (!res.ok) {
                    showImportMessage(res.error || "Could not resolve that link.", "warn");
                    log(`[Dashboard] Import resolve refused: ${res.error}`, "warn");
                    return;
                }
                m.url = res.download_url || link;
                m.type = res.comfy_folder || m.type;
                m.filename = res.filename || m.filename;
                m.size_mb = res.size_mb || 0;
                renderRecipePreview(problems);
                showImportMessage(`✓ Resolved ${res.name || m.filename} (${res.civitai_type || m.type}).`, "ok");
                log(`[Dashboard] Import row resolved: ${res.name} -> ${res.comfy_folder}/${res.filename}`, "ok");
            } catch (err) {
                const msg = err?.message || String(err);
                showImportMessage(`Resolve failed: ${msg}`, "error");
                log(`[Dashboard] Import row resolve FAILED: ${msg}`, "err");
            } finally {
                btn.disabled = false; btn.textContent = "Resolve";
            }
        });
        rows.appendChild(row);
    }

    // Custom node packs.
    const packs = recipeDraft.custom_nodes || [];
    $("recipe-customnodes-section").hidden = packs.length === 0;
    $("recipe-customnodes").innerHTML = packs.map((p) => `<span class="chip">${escapeHtml(p)}</span>`).join("");

    // Problems banner.
    const box = $("recipe-problems");
    if (problems.length) {
        box.hidden = false;
        box.innerHTML = `<strong>Needs your attention:</strong><ul>${problems.map((p) => `<li>${escapeHtml(p)}</li>`).join("")}</ul>`;
    } else {
        box.hidden = true;
        box.innerHTML = "";
    }
}

/* Re-run the AI missing-data search for ONLY the resources still missing a
   download URL (user mandate 2026-08-28). The user clicks the "Search for
   Missing Resources with AI" button to repeat the search — useful when there
   were many URLs to find and some were missed on the first pass. It only
   touches models with an empty url; anything already filled is left alone. */
async function searchMissingResources() {
    if (!recipeDraft) return;
    const missing = (recipeDraft.models || []).filter((m) => m && !String(m.url || "").trim());
    if (missing.length === 0) {
        showImportMessage("All resources already have a download link — nothing to search for.", "info");
        return;
    }
    const btn = $("recipe-search-missing");
    // UX (user mandate 2026-08-31): no full-width status message — the button
    // itself changes to "Searching..." immediately and back when done.
    if (btn) { btn.disabled = true; btn.textContent = "Searching..."; }
    log(`[Dashboard] Re-running AI search for ${missing.length} missing resource(s).`);
    try {
        const auto = await api("/api/recipes/autocomplete", {
            method: "POST",
            body: JSON.stringify({ draft: recipeDraft }),
        });
        recipeDraft = auto.draft || recipeDraft;
        renderRecipePreview(auto.problems || [], auto.auto_notes || []);
        log(`[Dashboard] Re-search done: ${(auto.auto_notes || []).length} note(s), ${(auto.problems || []).length} item(s) still need input.`);
    } catch (err) {
        const msg = err?.message || String(err);
        showImportMessage(`AI search failed: ${msg}`, "error");
        log(`[Dashboard] Re-search failed: ${msg}`, "err");
    } finally {
        if (btn) { btn.disabled = false; btn.textContent = "🔍 Search for Missing Resources with AI"; }
    }
}

async function saveRecipeDraft() {
    if (!recipeDraft) return;
    recipeDraft.name = $("recipe-name").value.trim() || recipeDraft.name;
    recipeDraft.settings = recipeDraft.settings || {};
    recipeDraft.settings.prompt = $("recipe-prompt").value;
    recipeDraft.settings.negative_prompt = $("recipe-negative").value;
    // PERSONAL NOTES (user mandate 2026-08-31): save the user's own thoughts
    // with the recipe so the AI can read them.
    recipeDraft.personal_notes = $("recipe-personal-notes").value;
    try {
        const result = await api("/api/recipes/confirm", {
            method: "POST",
            body: JSON.stringify({ draft: recipeDraft }),
        });
        const missing = (result.missing_links || []).length;
        toast(missing
            ? `Recipe saved — ${missing} link(s) still missing. Edit the recipe later before using it.`
            : "Recipe saved to your library.", "success");
        log(`[Dashboard] Recipe saved as ${result.recipe_id} (${missing} link(s) missing).`);
        closeRecipeModal();
        refreshRecipes();
    } catch (err) {
        toast(`Could not save: ${err?.message || err}`, "error");
    }
}

/* ---- Recipe detail/edit panel ---- */
let recipeEditId = null;   // the recipe id currently being edited
// Editable settings collected from the edit modal (user mandate 2026-08-31):
// key -> value, populated as the user types in the setting inputs. Sent with
// the save payload so edited settings actually persist.
let recipeEditSettings = {};

async function openRecipeEdit(recipeId) {
    log(`[Dashboard] openRecipeEdit called for ${recipeId}.`);
    try {
        const recipe = await api(`/api/recipes/${encodeURIComponent(recipeId)}`);
        log(`[Dashboard] Recipe ${recipeId} fetched OK (${(recipe.models || []).length} resource(s)).`);
        recipeEditId = recipeId;
        const overlay = $("edit-recipe-overlay");
        if (!overlay) {
            log("[Dashboard] ERROR: edit-recipe-overlay element NOT FOUND in the DOM.", "err");
            toast("Edit modal element is missing — please relaunch the app.", "error");
            return;
        }
        $("edit-recipe-name").value = recipe.name || "";
        $("edit-recipe-prompt").value = recipe.prompt || "";
        $("edit-recipe-negative").value = recipe.negative_prompt || "";
        // PERSONAL NOTES (user mandate 2026-08-31): show the stored notes in the
        // edit window so the user can see and change them.
        $("edit-recipe-personal-notes").value = recipe.personal_notes || "";
        // SOURCE IMAGE (user mandate 2026-08-28): show the image/video this
        // recipe came from so the user knows what the recipe produced. Sized to
        // its true aspect ratio by the shared helper (split-screen, 2026-08-31).
        const srcWrap = $("edit-recipe-source-wrap");
        const srcImg = $("edit-recipe-source-image");
        if (recipe.source_image_url) {
            srcImg.onload = () => {
                srcWrap.hidden = false;
                const { w, h } = sizeImageToFit(srcImg, 560);
                log(`[Dashboard] Edit source image sized: ${srcImg.naturalWidth}x${srcImg.naturalHeight} -> ${w}x${h}.`);
            };
            srcImg.onerror = () => { srcWrap.hidden = true; };
            srcImg.src = recipe.source_image_url;
        } else {
            srcWrap.hidden = true;
        }
        // SETTINGS (user mandate 2026-08-31): render the ACTUAL stored values as
        // editable inputs so the user can see and change them — the old code
        // showed read-only chips and never saved them back.
        recipeEditSettings = {};
        const settingsBox = $("edit-recipe-settings");
        settingsBox.innerHTML = "";
        const settingEntries = Object.entries(recipe.settings || {})
            .filter(([k, v]) => v !== null && v !== "" && !["prompt", "negative_prompt", "extra_prompts"].includes(k));
        if (settingEntries.length === 0) {
            settingsBox.innerHTML = `<span class="chip">no sampler settings stored — they stay "workflow default"</span>`;
        } else {
            const grid = document.createElement("div");
            grid.className = "edit-settings-grid";
            for (const [key, value] of settingEntries) {
                const cell = document.createElement("div");
                cell.className = "edit-setting-cell";
                const label = document.createElement("label");
                label.className = "field-label";
                label.textContent = key;
                const input = document.createElement("input");
                input.className = "input";
                input.value = String(value);
                input.dataset.settingKey = key;
                input.addEventListener("input", () => { recipeEditSettings[key] = input.value; });
                cell.appendChild(label);
                cell.appendChild(input);
                grid.appendChild(cell);
            }
            settingsBox.appendChild(grid);
        }
        // Model rows: name, type, editable download link. The name is
        // click-to-copy (user mandate 2026-08-31).
        const rows = $("edit-recipe-model-rows");
        rows.innerHTML = "";
        for (const m of recipe.models || []) {
            const row = document.createElement("div");
            row.className = "recipe-model-row";
            const hasLink = m.url ? "ok" : "warn";
            row.innerHTML = `
                <span class="model-name" title="Click to copy: ${escapeHtml(m.filename)}">${escapeHtml(m.filename)}</span>
                <span class="model-type ${hasLink}" title="${m.url ? "LINKED" : "MISSING"}">${escapeHtml(m.type)}</span>
                <input class="input model-url" placeholder="Paste download link" value="${escapeHtml(m.url || "")}">
                <span title="${m.url ? "LINKED" : "MISSING"}">${m.url ? "✓" : "⚠"}</span>`;
            row.querySelector(".model-name").addEventListener("click", async () => {
                const ok = await copyToClipboard(m.filename || "");
                toast(ok ? `Copied "${m.filename}" to the clipboard.` : "Copy failed — the clipboard is unavailable.", ok ? "success" : "error");
            });
            row.querySelector(".model-url").addEventListener("input", (e) => { m.url = e.target.value.trim(); });
            rows.appendChild(row);
        }
        // Custom node packs.
        const packs = recipe.custom_nodes || [];
        $("edit-recipe-customnodes-section").hidden = packs.length === 0;
        $("edit-recipe-customnodes").innerHTML = packs.map((p) => `<span class="chip">${escapeHtml(p)}</span>`).join("");
        // Workflow info.
        $("edit-recipe-workflow").textContent = recipe.workflow_id || "(none)";
        overlay.hidden = false;
        log(`[Dashboard] Opened recipe edit for ${recipeId} (${(recipe.models || []).length} resource(s), ${settingEntries.length} setting(s)).`);
    } catch (err) {
        log(`[Dashboard] openRecipeEdit FAILED for ${recipeId}: ${err?.message || err}`, "err");
        toast(`Could not open recipe: ${err?.message || err}`, "error");
    }
}

function closeRecipeEdit() {
    $("edit-recipe-overlay").hidden = true;
    recipeEditId = null;
}

async function saveRecipeEdit() {
    if (!recipeEditId) return;
    // Collect the edited model rows (filename/type/url) from the DOM.
    const models = [];
    const rows = $("edit-recipe-model-rows").querySelectorAll(".recipe-model-row");
    rows.forEach((row) => {
        const name = row.querySelector(".model-name").textContent.trim();
        const type = row.querySelector(".model-type").textContent.trim();
        const url = row.querySelector(".model-url").value.trim();
        models.push({ filename: name, type, url });
    });
    // SETTINGS (user mandate 2026-08-31): merge the edited setting inputs into
    // the stored settings so changes actually persist. Numeric-looking values
    // are coerced back to numbers so the stored types match the originals
    // (e.g. steps: 30 stays a number, not "30").
    const settings = { ...recipeEditSettings };
    for (const input of $("edit-recipe-settings").querySelectorAll("input[data-setting-key]")) {
        const raw = input.value;
        settings[input.dataset.settingKey] = (raw.trim() !== "" && !isNaN(Number(raw))) ? Number(raw) : raw;
    }
    const payload = {
        name: $("edit-recipe-name").value.trim(),
        prompt: $("edit-recipe-prompt").value,
        negative_prompt: $("edit-recipe-negative").value,
        settings,
        // PERSONAL NOTES (user mandate 2026-08-31): persist the user's own
        // thoughts on this recipe.
        personal_notes: $("edit-recipe-personal-notes").value,
        models,
    };
    try {
        const result = await api(`/api/recipes/${encodeURIComponent(recipeEditId)}/update`, {
            method: "POST",
            body: JSON.stringify(payload),
        });
        const missing = (result.missing_links || []).length;
        toast(missing
            ? `Recipe updated — ${missing} link(s) still missing.`
            : "Recipe updated.", "success");
        log(`[Dashboard] Recipe ${recipeEditId} updated (${missing} link(s) still missing).`);
        closeRecipeEdit();
        refreshRecipes();
    } catch (err) {
        toast(`Could not save: ${err?.message || err}`, "error");
    }
}

function wireRecipeImport() {
    $("btn-recipe-import").addEventListener("click", openRecipeModal);
    $("recipe-close").addEventListener("click", closeRecipeModal);
    $("recipe-save").addEventListener("click", saveRecipeDraft);
    $("edit-recipe-close").addEventListener("click", closeRecipeEdit);
    $("edit-recipe-save").addEventListener("click", saveRecipeEdit);
    // "Search for Missing Resources with AI" (user mandate 2026-08-28): re-run
    // the AI search for ONLY the resources still missing a download URL.
    $("recipe-search-missing").addEventListener("click", searchMissingResources);
    // NOTE (2026-08-31): the "…or paste a civitai.red image link" fallback was
    // REMOVED — the TamperMonkey bridge handles that inside the browser, and
    // the received drafts appear in the "Images sent from the browser" list.
    // FILE MERGE (user mandate 2026-08-31): after importing from a browser
    // card, the user selects the downloaded image file so its embedded graph
    // merges with the browser's metadata. Uses the same native dialog (which
    // opens in the civitai-red-downloads folder) when available.
    const mergeBtn = $("recipe-merge-file");
    const mergeInput = $("recipe-merge-file-input");
    if (mergeBtn && mergeInput) {
        mergeBtn.addEventListener("click", async () => {
            if (window.pywebview && window.pywebview.api && window.pywebview.api.open_import_dialog) {
                try {
                    const picked = await window.pywebview.api.open_import_dialog();
                    if (picked && picked.data_base64) {
                        // Reconstruct a File-like object from the base64 for the
                        // merge path (it needs file.arrayBuffer()).
                        const bin = atob(picked.data_base64);
                        const bytes = new Uint8Array(bin.length);
                        for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
                        const file = new File([bytes], picked.name || "import.png", { type: "image/png" });
                        mergeRecipeWithFile(file);
                        return;
                    }
                } catch (err) {
                    log(`[Dashboard] Native merge dialog failed: ${err?.message || err} — falling back.`, "warn");
                }
            }
            mergeInput.click();
        });
        mergeInput.addEventListener("change", () => {
            mergeRecipeWithFile(mergeInput.files[0]);
            mergeInput.value = "";
        });
    }
    const drop = $("recipe-drop");
    const fileInput = $("recipe-file");
    // FIRST SCREEN: the drop box. Clicking it opens the file picker in the
    // user's civitai-red-downloads folder (user mandate 2026-08-28). Uses the
    // pywebview native dialog when available (it can set a starting directory
    // and returns the file as base64); otherwise falls back to the standard
    // input. The drop box is hidden once the details window shows.
    // RE-ENTRY GUARD (fix 2026-08-28, seen live): the file input's programmatic
    // click() used to bubble up to this drop handler and reopen the dialog in a
    // loop. The input now lives OUTSIDE the drop box, and we also guard here so
    // a stray event can never re-trigger the dialog.
    let _openingDialog = false;
    drop.addEventListener("click", async (e) => {
        e.stopPropagation();
        if (_openingDialog) return;
        _openingDialog = true;
        try {
            if (window.pywebview && window.pywebview.api && window.pywebview.api.open_import_dialog) {
                try {
                    const picked = await window.pywebview.api.open_import_dialog();
                    if (picked && picked.data_base64) {
                        importRecipeFromBase64(picked.name || "import.png", picked.data_base64);
                        return;
                    }
                } catch (err) {
                    log(`[Dashboard] Native import dialog failed: ${err?.message || err} — falling back.`, "warn");
                }
            }
            fileInput.click();
        } finally {
            _openingDialog = false;
        }
    });
    fileInput.addEventListener("change", () => { importRecipeFile(fileInput.files[0]); fileInput.value = ""; });
    drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("dragover"); });
    drop.addEventListener("dragleave", () => drop.classList.remove("dragover"));
    drop.addEventListener("drop", (e) => {
        e.preventDefault();
        drop.classList.remove("dragover");
        importRecipeFile(e.dataTransfer.files[0]);
    });
}


// ---------- GPU performance order / blacklist / reliability (2026-09-27) ----------
// The USER owns the blacklist. The AI can never see or change it; the app's
// auto-pick ranks GPUs by their measured boot reliability (backend/gpu_stats.py)
// and NEVER attempts blacklisted pairs.

// GPU PERFORMANCE ORDER (unified across all providers):
// Rank by server-computed corrected_score = reliability (+ 0.25 if untried) - 6.0 * expected_cost_usd,
// tie-breaking by faster expected run seconds, then lower $/hr.
const GPU_DOLLAR_WEIGHT = 6.0;
const GPU_CLOUD_LABELS = {
    COMMUNITY: "Community",
    SECURE: "Secure",
    MODAL: "Modal",
    RUNPOD_SERVERLESS: "RunPod Serverless",
    VAST: "Vast.ai",
};
function providerClouds(prov) {
    const k = String(prov || state.computeProvider || "runpod_pod").toLowerCase();
    if (k === "modal") return ["MODAL"];
    if (k === "runpod_serverless") return ["RUNPOD_SERVERLESS"];
    if (k === "vast") return ["VAST"];
    return ["COMMUNITY", "SECURE"];
}
function syncGpuCloudOptions(clouds) {
    const sel = $("gpu-blacklist-cloud");
    if (!sel) return;
    const list = Array.isArray(clouds) && clouds.length ? clouds : providerClouds(state.computeProvider);
    const prev = sel.value;
    sel.replaceChildren();
    for (const c of list) {
        const opt = document.createElement("option");
        opt.value = c;
        opt.textContent = GPU_CLOUD_LABELS[c] || c;
        sel.appendChild(opt);
    }
    if (list.includes(prev)) sel.value = prev;
    else if (list.length) sel.value = list[0];
}
function gpuPerfKey(g) {
    const price = (g.provider === "modal")
        ? (g.cost_per_hr || 0)
        : Math.min(g.community_price || g.cost_per_hr || 0, g.secure_price || g.cost_per_hr || 0);
    const corr = Number.isFinite(g.corrected_score)
        ? Number(g.corrected_score)
        : ((Number.isFinite(g.success_ratio) ? Number(g.success_ratio) : 0.5) - GPU_DOLLAR_WEIGHT * (price / 3600) * 160);
    const expS = (Number(g.avg_boot_s || 0) + Number(g.avg_first_image_s || 0)) || 9999;
    return [-corr, expS, price];
}
function gpuPerfCompare(a, b) {
    const ka = gpuPerfKey(a), kb = gpuPerfKey(b);
    for (let i = 0; i < ka.length; i++) { if (ka[i] !== kb[i]) return ka[i] - kb[i]; }
    return 0;
}

function gpuCloudsOf(g) {
    return (Array.isArray(g?.clouds) && g.clouds.length) ? g.clouds : providerClouds(g?.provider || state.computeProvider);
}

function gpuFullyBlacklisted(g) {
    const blocked = Array.isArray(g.blacklisted_clouds) ? g.blacklisted_clouds : [];
    const allowed = gpuCloudsOf(g);
    return allowed.every((c) => blocked.includes(c));
}

function gpuCloudBlocked(g, cloud) {
    const clouds = Array.isArray(g.blacklisted_clouds) ? g.blacklisted_clouds : [];
    return clouds.includes(cloud);
}

function gpuAllowedClouds(g) {
    return gpuCloudsOf(g).filter((c) => !gpuCloudBlocked(g, c));
}

function renderGpuSelect() {
    const sel = $("gpu-select");
    sel.replaceChildren();
    // Placeholder so nothing is auto-selected at startup (user mandate 2026-08-25).
    const ph = document.createElement("option");
    ph.value = "";
    ph.textContent = "Auto — let the app pick (no GPU pinned)";
    ph.selected = true;
    sel.appendChild(ph);
    const usable = state.gpus.filter((g) => g.cost_per_hr > 0 && !gpuFullyBlacklisted(g));
    const ordered = [...usable].sort(gpuPerfCompare);
    const addOpt = (gpu) => {
        const opt = document.createElement("option");
        opt.value = gpu.id;
        const gClouds = gpuCloudsOf(gpu);
        const allowed = gpuAllowedClouds(gpu);
        const blocked = (gClouds.length > 1 && allowed.length === 1) ? ` (only ${allowed[0].toLowerCase()} allowed)` : "";
        const cooling = (gpu.cooldowns && Object.keys(gpu.cooldowns).length) ? " (cooling)" : "";
        const estTxt = gpu.est_cost_1_img != null ? ` (~$${Number(gpu.est_cost_1_img).toFixed(2)}/img)` : "";
        // Show BOTH cloud prices when both exist and differ ("$0.34 Community · $0.89 Secure"); one price otherwise.
        const _comm = Number(gpu.community_price) || 0;
        const _sec = Number(gpu.secure_price) || 0;
        const priceTxt = (_comm > 0 && _sec > 0 && _comm.toFixed(2) !== _sec.toFixed(2))
            ? `$${_comm.toFixed(2)} Community · $${_sec.toFixed(2)} Secure${estTxt}`
            : (gpu.cost_per_hr ? `$${gpu.cost_per_hr.toFixed(2)}/hr${estTxt}` : "");
        opt.textContent = `${priceTxt ? `${gpu.label} — ${priceTxt}` : gpu.label}${blocked}${cooling}`;
        const tips = [];
        if (gpu.score_label === "proven") tips.push("Proven reliable");
        else if (gpu.score_label === "poor") tips.push("Poor record — used last");
        else tips.push("Untested — estimated by provider average");
        if (gpu.avg_boot_s != null) tips.push(`boot ~${gpu.avg_boot_s}s`);
        if (gpu.avg_first_image_s != null) tips.push(`1st img ~${gpu.avg_first_image_s}s`);
        opt.title = tips.join(" · ");
        sel.appendChild(opt);
    };
    for (const gpu of ordered) addOpt(gpu);
    renderGpuPrefChips();
}

async function gpuPrefAction(action, gpuId, cloud, label) {
    if (!gpuId) {
        toast("Select a GPU first, then use 🚫 Blacklist.", "error");
        return;
    }
    try {
        const res = await api("/api/gpu/preferences", {
            method: "POST",
            body: JSON.stringify({ action, gpu_id: gpuId, cloud: cloud || "", label: label || "" }),
        });
        if (!res || res.ok === false) {
            toast(`GPU preference failed: ${res?.error || "unknown error"}`, "error");
            return;
        }
        // Re-fetch the annotated catalog so favorite/blacklist flags update.
        state.gpus = await api("/api/gpus");
        renderGpuSelect();
        log(`GPU preference saved: ${action} ${label || gpuId}${cloud ? " on " + cloud : ""}.`, "ok");
        toast(`GPU preference saved: ${action}.`, "success");
        refreshGpuStats();
    } catch (err) {
        toast(`GPU preference failed: ${err?.message || String(err)}`, "error");
        log(`GPU preference FAILED: ${err?.message || String(err)}`, "err");
    }
}

function renderGpuPrefChips() {
    const box = $("gpu-pref-chips");
    if (!box) return;
    box.replaceChildren();
    for (const g of state.gpus) {
        for (const cloud of (g.blacklisted_clouds || [])) {
            const chip = document.createElement("span");
            chip.className = "gpu-chip chip-blacklist";
            chip.textContent = `🚫 ${g.label} @ ${cloud}`;
            const x = document.createElement("button");
            x.className = "chip-x";
            x.textContent = "✕";
            x.title = "Remove this blacklist entry";
            x.addEventListener("click", () => gpuPrefAction("unblacklist", g.id, cloud, g.label));
            chip.appendChild(x);
            box.appendChild(chip);
        }
    }
}

// SORT STATE (user request 2026-09-24): criteria + direction for the GPU
// reliability rows, kept in module state so a refresh keeps the user's pick.
// DEFAULT SORT = corrected score (Mods_to_make.md line 19, 2026-09-28): the
// corrected score is what the app auto-picks by, so it is the default sort.
let gpuStatsSortKey = localStorage.getItem("gpuStatsSortKey") || "corrected";
let gpuStatsSortAsc = localStorage.getItem("gpuStatsSortDir") === "asc";
// SHOW ALL (user report 2026-11-27, "List of GPUs"): when on, the reliability
// panel also lists every catalog GPU (both allowed clouds), not only the pairs
// that already have stats. Persisted so the choice survives a reload.
let gpuStatsShowAll = localStorage.getItem("gpuStatsShowAll") === "1";
let gpuStatsMedia = localStorage.getItem("gpuStatsMedia") === "video" ? "video" : "image";

function gpuStatsSortPairs(pairs) {
    const key = gpuStatsSortKey;
    const dir = gpuStatsSortAsc ? 1 : -1;
    const priceOf = (p) => {
        const g = (Array.isArray(state.gpus) ? state.gpus : []).find((x) => x.id === p.gpu_id);
        if (g) {
            return (p.cloud || "").toUpperCase() === "SECURE"
                ? (g.secure_price || g.cost_per_hr || 0)
                : (g.community_price || g.cost_per_hr || 0);
        }
        return Number(p.price_per_hr) || 0;
    };
    const vramOf = (p) => ((Array.isArray(state.gpus) ? state.gpus : []).find((x) => x.id === p.gpu_id)?.vram_gb) || 0;
    const ratioOf = (p) => (p.score == null ? 0 : Number(p.score));
    const correctedOf = (p) => {
        if (p.corrected_score != null && Number.isFinite(Number(p.corrected_score))) {
            return Number(p.corrected_score);
        }
        const pr = priceOf(p);
        const estS = (Number(p.expected_s_1) || (Number(p.avg_boot_s || 120) + Number(p.avg_first_image_s || 60)));
        return ratioOf(p) - GPU_DOLLAR_WEIGHT * (pr / 3600) * estS;
    };
    const val = (p) => {
        switch (key) {
            case "avg_boot": return (p.avg_boot_s == null ? Infinity : Number(p.avg_boot_s));
            case "name": return String(p.label || p.gpu_id || "").toLowerCase();
            case "price": return priceOf(p);
            case "vram": return vramOf(p);
            case "corrected": return correctedOf(p);
            case "ratio":
            default: return ratioOf(p);
        }
    };
    return [...pairs].sort((a, b) => {
        const va = val(a), vb = val(b);
        if (typeof va === "string" || typeof vb === "string") {
            return String(va).localeCompare(String(vb)) * dir;
        }
        if (va !== vb) return (va - vb) * dir;
        // TIE-BREAK (2026-09-28, user request): when sorting by the raw score,
        // break ties on the cost-aware corrected score so equal raw scores are
        // ordered exactly as the app auto-picks them (cheaper + faster boot wins).
        // Seen live: A40 and RTX A5000 both score 75%, so A40 (used more recently)
        // topped the list even though the A5000 is cheaper and boots faster.
        if (key === "ratio") {
            const ca = correctedOf(a), cb = correctedOf(b);
            if (ca !== cb) return (ca - cb) * dir;
        }
        return 0;
    });
}

async function refreshGpuStats() {
    const card = $("gpu-stats-card");
    const rowsBox = $("gpu-stats-rows");
    if (!card || !rowsBox) return;
    const res = await api(`/api/gpu/stats?media=${encodeURIComponent(gpuStatsMedia)}`);
    let pairs = Array.isArray(res?.pairs) ? res.pairs : [];
    // SHOW ALL (user report 2026-11-27, "List of GPUs"): also list EVERY catalog
    // GPU (both allowed clouds) ranked in the app's order, so GPUs never used are
    // visible with their score. Real pairs win; unused ones are synthesized from
    // the catalog's own score data (0.5 = never booted).
    if (gpuStatsShowAll) {
        const have = new Set(pairs.map((p) => `${p.gpu_id}|${String(p.cloud || "").toUpperCase()}`));
        const catalog = Array.isArray(state.gpus) ? state.gpus : [];
        for (const g of catalog) {
            if (!(g.cost_per_hr > 0) || gpuFullyBlacklisted(g)) continue;
            for (const cloud of gpuAllowedClouds(g)) {
                const key = `${g.id}|${cloud}`;
                if (have.has(key)) continue;
                have.add(key);
                pairs.push({
                    gpu_id: g.id,
                    label: g.label,
                    cloud,
                    provider: g.provider || state.computeProvider,
                    price_per_hr: (cloud === "SECURE" ? (g.secure_price || g.cost_per_hr) : (g.community_price || g.cost_per_hr)) || 0,
                    score: (Number.isFinite(g.success_ratio) ? g.success_ratio : 0.5),
                    avg_boot_s: (g.avg_boot_s != null ? g.avg_boot_s : null),
                    avg_first_image_s: (g.avg_first_image_s != null ? g.avg_first_image_s : null),
                    avg_extra_image_s: (g.avg_extra_image_s != null ? g.avg_extra_image_s : null),
                    est_cost_1_img: (g.est_cost_1_img != null ? g.est_cost_1_img : null),
                    est_cost_5_img: (g.est_cost_5_img != null ? g.est_cost_5_img : null),
                    corrected_score: (g.corrected_score != null ? g.corrected_score : null),
                    launches: 0, boots_ok: 0, boot_failures: 0,
                    stalls: 0, generations_ok: 0, errors: 0,
                    cooldown_remaining_s: 0,
                    _unused: true,
                });
            }
        }
    }
    rowsBox.replaceChildren();
    if (!pairs.length) {
        card.hidden = true;
        return;
    }
    card.hidden = false;
    pairs = gpuStatsSortPairs(pairs);
    // Mods_to_make.md line 27 (2026-10-02): a pair recorded with no GPU id
    // (e.g. a failed launch with missing metadata) renders a BLANK row — drop
    // those so the panel never shows an empty line.
    pairs = pairs.filter((p) => String(p.label || p.gpu_id || "").trim() !== "");
    if (!pairs.length) { card.hidden = true; return; }
    for (const p of pairs) {
        const row = document.createElement("div");
        row.className = "gpu-stat-row";
        const name = document.createElement("div");
        const cl = document.createElement("span");
        cl.className = "gpu-stat-cloud";
        cl.textContent = (p.cloud || "").toLowerCase();
        // PRICE + VRAM (user request 2026-09-24): look the GPU up in the
        // catalog the dropdown already loaded, so every reliability row shows
        // its VRAM and the hourly price FOR THAT ROW'S CLOUD (community rows
        // show the community price, secure rows the secure price). Falls back
        // gracefully when the catalog is not loaded yet (name only).
        const catalogGpu = (Array.isArray(state.gpus) ? state.gpus : []).find((g) => g.id === p.gpu_id);
        const vram = catalogGpu?.vram_gb || 0;
        const cloudUpper = (p.cloud || "").toUpperCase();
        const price = (cloudUpper === "SECURE"
            ? (catalogGpu?.secure_price || catalogGpu?.cost_per_hr || 0)
            : (catalogGpu?.community_price || catalogGpu?.cost_per_hr || 0)) || Number(p.price_per_hr || 0);
        const nm = document.createElement("span");
        nm.className = "gpu-stat-name";
        let displayName = p.label || p.gpu_id;
        if (vram > 0 && !displayName.includes("GB")) {
            displayName = `${displayName} · ${vram} GB VRAM`;
        }
        nm.textContent = displayName;
        if (price > 0) {
            const pr = document.createElement("span");
            pr.className = "gpu-stat-price";
            pr.textContent = `$${price.toFixed(2)}/hr`;
            pr.title = `${GPU_CLOUD_LABELS[cloudUpper] || cloudUpper} all-in hourly rate`;
            name.append(nm, pr, cl);
        } else {
            name.append(nm, cl);
        }
        const nums = document.createElement("div");
        nums.className = "gpu-stat-nums";
        const isVid = gpuStatsMedia === "video";
        const firstS = isVid ? p.avg_first_video_s : p.avg_first_image_s;
        const extraS = isVid ? p.avg_extra_video_s : p.avg_extra_image_s;
        const unit = isVid ? "vid" : "img";
        const boot = p.avg_boot_s != null ? `${p.avg_boot_s}s boot` : "no boot time yet";
        const img1Txt = firstS != null ? `${firstS}s 1st ${unit}` : `no 1st-${unit} time yet`;
        const imgExTxt = extraS != null ? `${extraS}s extra ${unit}` : `no extra-${unit} time yet`;
        const estCostTxt = (p.est_cost_1_img != null)
            ? `est $${Number(p.est_cost_1_img).toFixed(3)} / 1-${unit} · $${Number(p.est_cost_5_img ?? p.est_cost_1_img).toFixed(3)} / 5-${unit}`
            : "";
        const scoreTxt = p.score != null ? `${(Number(p.score) * 100).toFixed(0)} score` : "no data";
        const corrVal = (p.corrected_score != null && Number.isFinite(Number(p.corrected_score)))
            ? Number(p.corrected_score)
            : (p.score != null ? Number(p.score) - GPU_DOLLAR_WEIGHT * (price / 3600) * (Number(p.avg_boot_s || 120) + Number(p.avg_first_image_s || 60)) : null);
        const correctedTxt = corrVal != null ? `${(corrVal * 100).toFixed(1)} corrected` : "no data";
        nums.innerHTML =
            `<span class="ok corrected" title="Unified ranking score: reliability (+25 pt exploration boost if untried) minus 6.0x expected dollar cost per run (accounts for boot + 1st image + extra images).">${correctedTxt}</span>` +
            `<span class="ok">${scoreTxt}</span>` +
            (estCostTxt ? `<span>${estCostTxt}</span>` : "") +
            `<span>${p.launches} launch(es)</span>` +
            `<span class="ok">${p.boots_ok || 0} boot(s)</span>` +
            `<span class="bad">${p.boot_failures || 0} fail(s)</span>` +
            `<span>${boot}</span>` +
            (p.avg_download_mbs != null ? `<span title="Average model download speed measured on this GPU + cloud. Secure data-center pods measured ~350-520 MB/s; Community machines (home/ISP internet lines) ~60-120 MB/s.">${Math.round(Number(p.avg_download_mbs))} MB/s download</span>` : "") +
            `<span>${img1Txt}</span>` +
            `<span>${imgExTxt}</span>` +
            `<span>${p.stalls} stall(s)</span>` +
            `<span>${p.generations_ok} gen(s)</span>` +
            `<span class="bad">${p.errors || 0} error(s)</span>`;
        const actions = document.createElement("div");
        actions.className = "gpu-stat-actions";
        // COOLDOWN CHIP (user request 2026-09-24): show the remaining
        // automatic cooldown and let the user clear it early.
        const cdLeft = Number(p.cooldown_remaining_s || 0);
        if (cdLeft > 0) {
            const cdChip = document.createElement("span");
            cdChip.className = "gpu-chip chip-cooldown";
            const mins = cdLeft >= 3600 ? `${(cdLeft / 3600).toFixed(1)} h` : `${Math.ceil(cdLeft / 60)} min`;
            cdChip.textContent = `⏳ ~${mins}`;
            cdChip.title = "Automatic boot-failure cooldown — auto-select skips this pair until it expires (manual picks bypass it).";
            const cdX = document.createElement("button");
            cdX.className = "chip-x";
            cdX.textContent = "✕";
            cdX.title = "Clear this cooldown now";
            cdX.addEventListener("click", async () => {
                try {
                    await api("/api/gpu/cooldowns/clear", {
                        method: "POST",
                        body: JSON.stringify({ gpu_id: p.gpu_id, cloud: p.cloud || "" }),
                    });
                    log(`GPU cooldown cleared: ${p.label || p.gpu_id} on ${p.cloud}.`, "ok");
                    toast("GPU cooldown cleared.", "success");
                    refreshGpuStats();
                } catch (err) {
                    toast(`Could not clear the cooldown: ${err?.message || String(err)}`, "error");
                }
            });
            cdChip.appendChild(cdX);
            actions.appendChild(cdChip);
        }
        // MANUAL COOLDOWN MENU (Mods_to_make.md line 13, 2026-09-28): hover the
        // ⏱ button to reveal time options; picking one sets a manual cooldown on
        // THIS pair (auto-select skips it; a manual pick still bypasses it).
        const cdMenu = document.createElement("div");
        cdMenu.className = "gpu-cd-menu";
        const cdBtn = document.createElement("button");
        cdBtn.className = "btn btn-ghost";
        cdBtn.textContent = "⏱";
        cdBtn.title = "Set a manual cooldown for this GPU + cloud pair";
        const cdDrop = document.createElement("div");
        cdDrop.className = "gpu-cd-dropdown";
        const setCd = async (hours, label) => {
            try {
                await api("/api/gpu/cooldowns/set", {
                    method: "POST",
                    body: JSON.stringify({ gpu_id: p.gpu_id, cloud: p.cloud || "", hours }),
                });
                log(`Manual cooldown set: ${p.label || p.gpu_id} on ${p.cloud} for ${label}.`, "ok");
                toast(`Manual cooldown set for ${label}.`, "success");
                refreshGpuStats();
            } catch (err) {
                toast(`Could not set the cooldown: ${err?.message || String(err)}`, "error");
            }
        };
        for (const [hours, label] of [[0.5, "30 min"], [1, "1 hr"], [5, "5 hr"], [24, "24 hr"]]) {
            const opt = document.createElement("button");
            opt.className = "gpu-cd-opt";
            opt.textContent = label;
            opt.addEventListener("click", () => setCd(hours, label));
            cdDrop.appendChild(opt);
        }
        const customOpt = document.createElement("button");
        customOpt.className = "gpu-cd-opt";
        customOpt.textContent = "Custom…";
        customOpt.addEventListener("click", () => {
            const v = prompt("Cooldown length in HOURS (e.g. 2.5):", "2");
            if (v === null) return;
            const h = Number(v);
            if (!(h > 0)) { toast("Enter a positive number of hours.", "error"); return; }
            setCd(h, `${h} hr`);
        });
        cdDrop.appendChild(customOpt);
        cdMenu.append(cdBtn, cdDrop);
        actions.appendChild(cdMenu);
        // PER-PAIR RESET (Mods_to_make.md line 11, 2026-09-28): wipe ONLY this
        // pair's reliability stats so it becomes untested again.
        const resetBtn = document.createElement("button");
        resetBtn.className = "btn btn-ghost";
        resetBtn.textContent = "↺";
        resetBtn.title = `Reset reliability stats for ${p.label || p.gpu_id} on ${(p.cloud || "").toUpperCase() || "this cloud"} only`;
        resetBtn.addEventListener("click", async () => {
            try {
                await api("/api/gpu/stats/reset-pair", {
                    method: "POST",
                    body: JSON.stringify({ gpu_id: p.gpu_id, cloud: p.cloud || "" }),
                });
                log(`Reliability stats reset for ${p.label || p.gpu_id} on ${p.cloud}.`, "ok");
                toast("This GPU's reliability stats were reset.", "success");
                refreshGpuStats();
            } catch (err) {
                toast(`Could not reset: ${err?.message || String(err)}`, "error");
            }
        });
        actions.appendChild(resetBtn);
        // BLACKLIST (2026-09-28, user request): the redundant per-row Community/
        // Secure dropdown was REMOVED — each reliability row IS one GPU+cloud
        // pair (its own cloud chip shows which), so the button blacklists exactly
        // this row's cloud. Blacklisting the OTHER cloud of a GPU is still done
        // from the Launch settings card (which acts on the selected GPU).
        const banBtn = document.createElement("button");
        banBtn.className = "btn btn-ghost";
        banBtn.textContent = "🚫";
        banBtn.title = `Blacklist ${p.label || p.gpu_id} on ${(p.cloud || "").toUpperCase() || "this cloud"}`;
        banBtn.addEventListener("click", () => gpuPrefAction("blacklist", p.gpu_id, p.cloud || "", p.label));
        actions.append(banBtn);
        row.append(name, nums, actions);
        rowsBox.appendChild(row);
    }
}

/* ============================================================
   UI OVERHAUL (2026-09-26) — "AI-first cockpit" shell logic.
   View switching, drawers, the diagnostics window, the notification
   center, quick-action chips, and the Ctrl+K command palette.
   ============================================================ */

/* ---------- Notification center ---------- */
const notifications = [];
let unreadNotifications = 0;

function recordNotification(message, kind = "") {
    notifications.unshift({ message: String(message), kind: String(kind || ""), ts: new Date() });
    if (notifications.length > 50) notifications.length = 50;
    unreadNotifications += 1;
    renderNotifications();
}

function renderNotifications() {
    const list = $("notification-list");
    const badge = $("notification-count");
    if (list) {
        list.replaceChildren();
        if (!notifications.length) {
            const empty = document.createElement("div");
            empty.className = "notification-empty";
            empty.textContent = "No notifications yet.";
            list.appendChild(empty);
        } else {
            for (const n of notifications) {
                const item = document.createElement("div");
                item.className = `notification-item ${n.kind}`;
                const time = document.createElement("span");
                time.className = "notif-time";
                time.textContent = n.ts.toLocaleTimeString();
                item.appendChild(time);
                item.appendChild(document.createTextNode(n.message));
                list.appendChild(item);
            }
        }
    }
    if (badge) {
        badge.hidden = unreadNotifications === 0;
        badge.textContent = String(unreadNotifications);
    }
}

function openNotifications() {
    const panel = $("notification-panel");
    if (!panel) return;
    panel.hidden = false;
    unreadNotifications = 0;
    renderNotifications();
}

function closeNotifications() {
    const panel = $("notification-panel");
    if (panel) panel.hidden = true;
}

/* ---------- View switching (icon rail) ---------- */
function switchView(name) {
    const views = document.querySelectorAll(".views .view");
    let found = false;
    views.forEach((v) => {
        const on = v.dataset.view === name;
        v.classList.toggle("active", on);
        if (on) found = true;
    });
    if (!found) return;
    closeRowMenu();
    document.querySelectorAll(".rail-btn[data-view]").forEach((b) => {
        b.classList.toggle("active", b.dataset.view === name);
    });
    if (name === "chat") {
        const railChat = $("rail-chat");
        if (railChat) railChat.classList.remove("has-dot");
    }
    if (name === "characters") {
        refreshCharacters();
        refreshBodyTypes();
    }
    if (name === "reports") {
        // REPORTS (2026-11-24, user request): re-read the reports file every
        // time the view opens, so a report the AI flipped shows its new status.
        if (typeof refreshReports === "function") refreshReports();
    }
    if (name === "gallery") {
        // RELOAD THE GALLERY WHEN IT OPENS (user decision 2026-11-25, report
        // "Image display issues pt 2"): the gallery is no longer refreshed in
        // the background after every generation, so opening it is the one place
        // it must pick up newly generated images.
        refreshGallery();
    }
    try { localStorage.setItem("lastView", name); } catch (e) { /* ignore */ }
    log(`[Dashboard] Switched to the ${name} view.`);
}

/* True when the named top-level view (e.g. "gallery", "chat") is on screen. */
function viewActive(name) {
    const v = document.querySelector(`.views .view[data-view="${name}"]`);
    return !!v && v.classList.contains("active");
}

/* ---------- Drawers (Launch settings left, Manual mode right) ---------- */
let drawerBackdrop = null;

function ensureDrawerBackdrop() {
    if (drawerBackdrop) return drawerBackdrop;
    drawerBackdrop = document.createElement("div");
    drawerBackdrop.className = "drawer-backdrop";
    drawerBackdrop.addEventListener("click", () => {
        closeDrawer("launch-drawer");
        closeDrawer("manual-drawer");
    });
    document.body.appendChild(drawerBackdrop);
    return drawerBackdrop;
}

function openDrawer(id) {
    const d = $(id);
    if (!d) return;
    d.hidden = false;
    ensureDrawerBackdrop().classList.add("show");
    // Next frame so the slide-in transition actually runs.
    requestAnimationFrame(() => d.classList.add("open"));
    log(`[Dashboard] Opened the ${id === "launch-drawer" ? "Launch settings" : "Manual mode"} drawer.`);
}

function closeDrawer(id) {
    const d = $(id);
    if (!d) return;
    d.classList.remove("open");
    const anyOpen = ["launch-drawer", "manual-drawer"].some((x) => {
        const el = $(x);
        return el && el.classList.contains("open");
    });
    if (!anyOpen && drawerBackdrop) drawerBackdrop.classList.remove("show");
    // Hide after the slide-out finishes so the exit animation is visible.
    setTimeout(() => { if (!d.classList.contains("open")) d.hidden = true; }, 340);
}

/* ---------- Diagnostics window (app log + pod log tabs) ---------- */
function setDiagTab(tab) {
    const app = $("diag-pane-app");
    const pod = $("diag-pane-pod");
    const appBtn = $("diag-tab-app");
    const podBtn = $("diag-tab-pod");
    if (!app || !pod) return;
    const isPod = tab === "pod";
    app.hidden = isPod;
    pod.hidden = !isPod;
    if (appBtn) appBtn.classList.toggle("active", !isPod);
    if (podBtn) podBtn.classList.toggle("active", isPod);
    if (isPod) { try { refreshPodLog(); } catch (e) { /* ignore */ } }
}

function openDiagnostics(tab = "app") {
    const ov = $("diagnostics-overlay");
    if (!ov) return;
    ov.hidden = false;
    setDiagTab(tab);
    log(`[Dashboard] Diagnostics window opened (${tab === "pod" ? "pod log" : "app log"} tab).`);
}

function closeDiagnostics() {
    const ov = $("diagnostics-overlay");
    if (ov) ov.hidden = true;
}

/* ---------- Inline image result cards in the chat ---------- */
async function openViewerByFilename(name) {
    const base = String(name).replace(/\\/g, "/").split("/").pop();
    let idx = galleryItems.findIndex((it) => it.name === base);
    if (idx < 0) {
        // RESOLVE ONLY THIS IMAGE (user decision 2026-11-25, report "Image
        // display issues pt 2"): the old path called refreshGallery() — a full
        // ~1500-file rescan — just to open one picture from the homepage.
        try {
            const item = await api(`/api/outputs/one?name=${encodeURIComponent(base)}`);
            if (item && item.name) {
                galleryItems.unshift(item);
                idx = 0;
            }
        } catch (e) { /* ignore */ }
    }
    if (idx >= 0) openViewer(idx);
    else toast("That image is not in the gallery yet — try Refresh.", "warn");
}

/* ---------- Prompt viewer (2026-09-26) ----------
   Every user message is a button. Clicking it opens the EXACT prompt sent to
   the AI for that turn, as collapsible, named pieces. The parts arrive on the
   SSE "done" event (prompt_parts) and are stashed on the message element. */
let promptViewerParts = [];

/* ---------- Copy / Revert on user messages ----------
   The buttons live inside the message but carry only SVG icons (no text), and
   clicks are delegated from #assistant-messages, so they keep working after a
   session is restored from saved HTML. */
const MSG_ICON_COPY = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>';
const MSG_ICON_REVERT = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 7v6h6"/><path d="M3.5 13a9 9 0 1 0 2.2-8.4L3 7"/></svg>';

function newMessageId() {
    return (window.crypto && crypto.randomUUID) ? crypto.randomUUID() : `m-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

/* The exact text the user typed: never the pill, attachment or button labels. */
function userMessageText(el) {
    const span = el.querySelector(":scope > .msg-user-text");
    if (span) return span.textContent;
    const copy = el.cloneNode(true);
    copy.querySelectorAll(".ah-msg-lock-pills, .attach-tray, .msg-user-tools").forEach((n) => n.remove());
    return copy.textContent;
}

function decorateUserMessage(el) {
    if (!el.querySelector(":scope > .msg-user-text")) {
        const first = el.firstChild;
        if (first && first.nodeType === 3) {
            const span = document.createElement("span");
            span.className = "msg-user-text";
            el.replaceChild(span, first);
            span.appendChild(first);
        }
    }
    if (el.querySelector(":scope > .msg-user-tools")) return;
    const tools = document.createElement("span");
    tools.className = "msg-user-tools";
    tools.innerHTML = `<button type="button" data-msg-act="copy" aria-label="Copy this message" title="Copy this message">${MSG_ICON_COPY}</button>`
        + `<button type="button" data-msg-act="revert" aria-label="Edit from here" title="Edit from here (replaces the conversation after this message)">${MSG_ICON_REVERT}</button>`;
    el.appendChild(tools);
}

/* Which history entry does a message on screen belong to?
   history: [{role, content, mid?}]. users: every user message on screen in order,
   [{mid, text, recorded}] (recorded=false: the turn errored or never got a reply,
   so it is not in the AI's memory). Returns {cut} = the number of history entries
   to KEEP, or null when no safe match can be made. */
function findRevertCut(history, users, target) {
    if (!history.length) return { cut: 0 };
    const userIdx = [];
    history.forEach((h, i) => { if (h.role === "user") userIdx.push(i); });
    const match = users.map(() => -1);
    let p = userIdx.length - 1;
    for (let i = users.length - 1; i >= 0 && p >= 0; i--) {
        const u = users[i];
        let k = -1;
        if (u.mid) {
            for (let x = p; x >= 0; x--) if (history[userIdx[x]].mid === u.mid) { k = x; break; }
        }
        if (k < 0 && u.recorded) {
            for (let x = p; x >= 0; x--) {
                const h = history[userIdx[x]];
                if (h.mid && u.mid) continue;
                if (h.content === u.text || h.content === u.text.slice(0, 60000)) { k = x; break; }
            }
        }
        if (k >= 0) { match[i] = userIdx[k]; p = k - 1; }
    }
    let first = -1;
    for (let i = target; i < users.length; i++) {
        if (match[i] >= 0) { if (first < 0) first = match[i]; }
        else if (users[i].recorded) return null;
    }
    const cut = first >= 0 ? first : history.length;
    const removed = userIdx.filter((i) => i >= cut).length;
    const matched = match.slice(target).filter((m) => m >= 0).length;
    return removed === matched ? { cut } : null;
}

function syncUserMessageTools() {
    const box = $("assistant-messages");
    if (!box) return;
    const busy = activeChatRuns.has(currentChatSessionId());
    box.querySelectorAll('[data-msg-act="revert"]').forEach((b) => {
        b.setAttribute("aria-disabled", busy ? "true" : "false");
        b.title = busy ? "Stop the agent or wait for its reply before editing an earlier message"
            : "Edit from here (replaces the conversation after this message)";
    });
}

function makeUserMessageClickable(el) {
    if (!el) return;
    el.classList.add("msg-user-clickable");
    el.setAttribute("role", "button");
    el.setAttribute("tabindex", "0");
    el.title = "Click to see the exact prompt sent to the AI for this message";
    const open = () => {
        const parts = el._promptParts;
        if (!Array.isArray(parts) || !parts.length) {
            toast("The prompt is available once the AI finishes replying.", "warn");
            return;
        }
        openPromptViewer(parts, el._promptModel || "");
    };
    el.addEventListener("click", (e) => {
        if (e.target.closest(".msg-user-tools")) return;  // Copy / Revert are not "show the prompt"
        open();
    });
    el.addEventListener("keydown", (e) => {
        if (e.target !== el) return;
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); }
    });
}

function openPromptViewer(parts, model) {
    const ov = $("prompt-overlay");
    if (!ov) return;
    promptViewerParts = Array.isArray(parts) ? parts : [];
    const sub = $("prompt-subtitle");
    if (sub) {
        const total = promptViewerParts.reduce((n, p) => n + String(p.content || "").length, 0);
        sub.textContent =
            `${promptViewerParts.length} part(s) · ${total.toLocaleString()} characters` +
            (model ? ` · model: ${model}` : "") +
            " — the full conversation sent to the model on the final call of this turn " +
            "(system prompt + history + your message + every fetch round).";
    }
    renderPromptParts();
    ov.hidden = false;
    log(`[Dashboard] Prompt viewer opened (${promptViewerParts.length} part(s), model=${model || "unknown"}).`);
}

function closePromptViewer() {
    const ov = $("prompt-overlay");
    if (ov) ov.hidden = true;
}

function renderPromptParts() {
    const box = $("prompt-parts");
    if (!box) return;
    box.innerHTML = "";
    promptViewerParts.forEach((p, i) => {
        const det = document.createElement("details");
        det.className = "prompt-part";
        // Open the first (system base) and the user's own message by default so
        // the most relevant pieces are visible immediately.
        if (i === 0 || p.label === "Your message") det.open = true;
        const sum = document.createElement("summary");
        const role = document.createElement("span");
        role.className = "prompt-part-role " + String(p.role || "").toLowerCase();
        role.textContent = p.role || "?";
        const label = document.createElement("span");
        label.textContent = p.label || `Part ${i + 1}`;
        const count = document.createElement("span");
        count.className = "prompt-part-count";
        count.textContent = `${String(p.content || "").length.toLocaleString()} chars`;
        sum.appendChild(role);
        sum.appendChild(label);
        sum.appendChild(count);
        const pre = document.createElement("pre");
        pre.className = "prompt-part-pre";
        pre.textContent = String(p.content || "");
        det.appendChild(sum);
        det.appendChild(pre);
        box.appendChild(det);
    });
}

function setAllPromptParts(open) {
    const box = $("prompt-parts");
    if (!box) return;
    box.querySelectorAll("details.prompt-part").forEach((d) => { d.open = open; });
}

async function copyFullPrompt() {
    if (!promptViewerParts.length) return;
    const text = promptViewerParts
        .map((p) => `===== ${p.label || "part"} [${p.role || "?"}] =====\n${p.content || ""}`)
        .join("\n\n");
    const ok = await copyToClipboard(text);
    toast(ok ? "Full prompt copied to the clipboard." : "Copy failed — the clipboard is unavailable.", ok ? "success" : "error");
}

function initPromptViewer() {
    $("prompt-close")?.addEventListener("click", closePromptViewer);
    $("prompt-expand-all")?.addEventListener("click", () => setAllPromptParts(true));
    $("prompt-collapse-all")?.addEventListener("click", () => setAllPromptParts(false));
    $("prompt-copy")?.addEventListener("click", () => { copyFullPrompt().catch(() => {}); });
    // Click the dimmed backdrop to close (but not clicks inside the modal).
    const ov = $("prompt-overlay");
    if (ov) ov.addEventListener("click", (e) => { if (e.target === ov) closePromptViewer(); });
}

/* Mods_to_make.md line 5 (2026-09-28): the generation card's GPU name opens a
   window showing (a) the exact order the app tried to launch GPUs and (b) every
   GPU the app sees ranked by the corrected score. */
function gpuOrderRow(rank, name, meta) {
    const row = document.createElement("div");
    row.className = "gpu-order-row";
    const r = document.createElement("span");
    r.className = "gpu-order-rank";
    r.textContent = `${rank}.`;
    const n = document.createElement("span");
    n.className = "gpu-order-name";
    n.textContent = name || "—";
    const m = document.createElement("span");
    m.className = "gpu-order-meta";
    m.textContent = meta;
    row.append(r, n, m);
    return row;
}

async function openGpuOrderWindow() {
    const overlay = $("gpu-order-overlay");
    if (!overlay) return;
    overlay.hidden = false;
    const attemptsBox = $("gpu-order-attempts");
    const rankedBox = $("gpu-order-ranked");
    if (attemptsBox) attemptsBox.innerHTML = '<div class="gpu-order-empty">Loading…</div>';
    if (rankedBox) rankedBox.innerHTML = '<div class="gpu-order-empty">Loading…</div>';
    try {
        const res = await api("/api/gpu/launch-order");
        const attempts = Array.isArray(res?.attempt_order) ? res.attempt_order : [];
        const ranked = Array.isArray(res?.ranked) ? res.ranked : [];
        if (attemptsBox) {
            attemptsBox.replaceChildren();
            if (!attempts.length) {
                attemptsBox.innerHTML = '<div class="gpu-order-empty">No launch recorded yet this session.</div>';
            } else {
                attempts.forEach((a, i) => attemptsBox.appendChild(gpuOrderRow(
                    i + 1, a.label,
                    `${String(a.cloud || "").toLowerCase()} · $${Number(a.price || 0).toFixed(2)}/hr${a.vram_gb ? " · " + a.vram_gb + " GB" : ""}`,
                )));
            }
        }
        if (rankedBox) {
            rankedBox.replaceChildren();
            if (!ranked.length) {
                rankedBox.innerHTML = '<div class="gpu-order-empty">No GPUs available.</div>';
            } else {
                ranked.forEach((g, i) => rankedBox.appendChild(gpuOrderRow(
                    i + 1, g.label,
                    `corrected ${Number(g.corrected || 0).toFixed(3)} · score ${Number(g.score || 0).toFixed(2)} · $${Number(g.price || 0).toFixed(2)}/hr${g.avg_boot_s ? " · boot " + g.avg_boot_s + "s" : ""}`,
                )));
            }
        }
    } catch (err) {
        const msg = err?.message || String(err);
        if (attemptsBox) attemptsBox.innerHTML = `<div class="gpu-order-empty">Could not load: ${msg}</div>`;
        if (rankedBox) rankedBox.replaceChildren();
    }
}

function initGpuOrderWindow() {
    $("gpu-order-close")?.addEventListener("click", () => { const o = $("gpu-order-overlay"); if (o) o.hidden = true; });
    const ov = $("gpu-order-overlay");
    if (ov) ov.addEventListener("click", (e) => { if (e.target === ov) ov.hidden = true; });
}

/* Default model stack: SET BY THE AGENT, never edited from the UI (user decision 2026-11-30). */

/* Scroll the ACTUAL scroll container to its newest card (report "Image display
   issues pt 2"): the destination is often a gen-block, which is not scrollable,
   so the newest result could sit below the fold. Shared so the panel can also be
   re-scrolled once a result image finishes loading and grows its card. */
function scrollGenPanelToBottom(box, panelList) {
    const scroller = (panelList && (box === panelList || panelList.contains(box))) ? panelList : box;
    if (scroller) scroller.scrollTop = scroller.scrollHeight;
}

/* KEEP ONLY the final film card in the Outputs / Current Generations panel
   (user mandate 2026-12-25): when scene_film fires, remove all other stills,
   intermediate clips, and prior outputs from #chat-gen-list (and
   #assistant-messages if narrow window) so only the final video remains. */
function keepOnlyInlineImageCard(keepFilename, cc = visibleChat) {
    const keep = String(keepFilename || "");
    const roots = [cc === visibleChat ? $("chat-gen-list") : cc.parked, cc.box].filter(Boolean);
    const removedNames = [];
    roots.forEach((root) => {
        root.querySelectorAll(".msg.msg-image").forEach((card) => {
            const media = card.querySelector("video[title], img[alt]");
            const nm = media ? (media.getAttribute("title") || media.getAttribute("alt") || "") : "";
            if (keep && nm === keep) return;
            card.remove();
            if (nm) removedNames.push(nm);
        });
    });
    if (removedNames.length) _logOutputsPanel("KEEP_ONLY", removedNames, "scene_film");
}

/* REMOVE inline result cards by filename (user mandate 2026-11-28): when the app
   joins scene clips into one film, the clip cards are dropped from the Current
   Generations panel so only the film remains. Matches a video's title or an
   image's alt (both hold the filename). */
function removeInlineImageCards(names) {
    const wanted = new Set((Array.isArray(names) ? names : []).map((n) => String(n || "")));
    if (!wanted.size) return;
    const roots = [$("chat-gen-list"), ...Array.from(chatContexts.values()).flatMap((c) => [c.box, c.parked])].filter(Boolean);
    const removedNames = [];
    roots.forEach((root) => {
        root.querySelectorAll(".msg.msg-image").forEach((card) => {
            const media = card.querySelector("video[title], img[alt]");
            const nm = media ? (media.getAttribute("title") || media.getAttribute("alt") || "") : "";
            if (nm && wanted.has(nm)) { card.remove(); removedNames.push(nm); }
        });
    });
    if (removedNames.length) _logOutputsPanel("REMOVE", removedNames, "remove_inline_cards");
}

function appendInlineImageCards(files, imageIds, postTitle, nbBatchId, nbPlanIndex, cc = firstChat()) {
    // CURRENT GENERATIONS PANEL (user request 2026-11-24): a finished result
    // belongs with its generation in the panel, not in the chat transcript.
    // Fall back to the chat when the panel is unavailable (narrow window).
    const panelList = $("chat-gen-list");
    const box = genBoxOf(cc);
    if (!box || !Array.isArray(files) || !files.length) return;
    // The panel owns these cards: open it whenever the destination is the panel
    // or lives inside it, so a finished result can never be appended into a
    // hidden panel (report "Not showing images still", 2026-11-25).
    if (panelList && (box === panelList || panelList.contains(box))) openGenPanel();
    _retireLivePreview();
    // SHORT IMAGE ID IN THE CAPTION (user request 2026-11-02): when the
    // generation carried experiment tags the backend assigns a 4-character
    // image ID and broadcasts it alongside the file list, in the SAME order
    // (backend/main.py generation_done -> experiment_image_ids). Show THAT in
    // the bottom-left of the card instead of the long filename. The filename
    // stays in the img alt/title and remains the gallery + viewer key, so
    // nothing downstream changes. Ordinary generations send no IDs and keep
    // showing the filename.
    const ids = (Array.isArray(imageIds) && imageIds.length === files.length) ? imageIds : null;
    const addedNames = [];
    let added = 0;
    for (let fi = 0; fi < files.length; fi += 1) {
        const f = files[fi];
        const path = String(f || "");
        const name = path.replace(/\\/g, "/").split("/").pop() || "";
        const url = outputUrlFromPath(path);
        if (!name || !url) continue;
        // Deduplicate by filename so live generation_done + nano_banana_done
        // fallback never create duplicate cards in the Outputs panel.
        const alreadyInBox = Array.from(box.querySelectorAll(".msg-image-row")).some(
            (el) => (el.dataset && el.dataset.nbFilename === name)
                || Boolean(el.querySelector(`img[alt="${CSS.escape(name)}"], video[title="${CSS.escape(name)}"]`))
        );
        if (alreadyInBox) continue;
        const card = document.createElement("div");
        card.className = "msg msg-image msg-image-fadein";
        // VIDEO OUTPUTS (2026-11-23): an .mp4/.webm inline card is a <video>
        // player, not an <img> — the click still opens the full viewer.
        const isVideo = /\.(mp4|webm)$/i.test(name);
        if (isVideo) {
            const vid = document.createElement("video");
            vid.src = url;
            vid.title = name;
            vid.muted = true;
            vid.controls = true;
            vid.preload = "metadata";
            vid.addEventListener("click", () => { openViewerByFilename(name).catch(() => {}); });
            card.appendChild(vid);
        } else {
            const img = document.createElement("img");
            img.alt = name;
            // LOAD THE RESULT IMMEDIATELY (report "Image display issues pt 2"):
            // the small cached thumbnail paints at once; lazy-loading could leave
            // the just-finished image as an empty card until it happened to
            // scroll into view. Then fall back to the full file, then retry once
            // with a fresh URL, so a failed or stale first fetch can never leave
            // the card permanently blank (report "Not showing images still").
            const thumbSrc = thumbUrlFromPath(path);
            let triedFull = false;
            let triedRetry = false;
            img.onerror = () => {
                if (!triedFull) {
                    triedFull = true;
                    img.src = url;                       // full-resolution fallback
                    return;
                }
                if (!triedRetry) {
                    triedRetry = true;
                    const base = thumbSrc || url;
                    img.src = base + (base.indexOf("?") >= 0 ? "&" : "?") + "r=" + Date.now();
                    return;
                }
                img.onerror = null;                      // give up; the caption still shows
            };
            // RE-SCROLL WHEN THE IMAGE ARRIVES (report "Not showing images
            // still"): the card grows when the image loads, so the panel must be
            // scrolled again or the newest result sits below the fold.
            img.addEventListener("load", () => { scrollGenPanelToBottom(box, panelList); });
            img.addEventListener("click", () => { openViewerByFilename(name).catch(() => {}); });
            img.src = thumbSrc || url;
            card.appendChild(img);
        }
        const cap = document.createElement("div");
        cap.className = "msg-image-caption";
        const left = document.createElement("span");
        const shortId = ids ? String(ids[fi] || "") : "";
        // RESULT NAME PRIORITY (user report 2026-11-30, "Image display name"):
        // an experiment image keeps its 4-character experiment ID; everything
        // else shows the agent's own post_title when the job carries one,
        // falling back to the filename.
        const _caption = shortId || String(postTitle || "").trim() || name;
        left.textContent = _caption;
        left.title = _caption === name ? name : `${_caption} - ${name}`;
        const right = document.createElement("span");
        right.className = "saved-note";
        right.textContent = "✓ saved to gallery";
        cap.appendChild(left);
        cap.appendChild(right);
        card.appendChild(cap);
        // MENU (Mods_to_make.md line 11, 2026-10-02): the gallery tile menu,
        // placed OUTSIDE the image card, at the RIGHT border of the message.
        const menu = document.createElement("div");
        menu.className = "msg-image-menu";
        // ATTACH TO CHAT (report "Menu for images in current generations",
        // 2026-11-25): the old placeholder checkbox is replaced by a "+" that
        // drops this result into the chat's attachment tray. Images only — the
        // reference store (the attach path) is image-only.
        if (!isVideo) {
            const attachBtn = document.createElement("button");
            attachBtn.type = "button";
            attachBtn.className = "msg-image-menu-btn";
            attachBtn.textContent = "+";
            attachBtn.title = "Attach to chat";
            attachBtn.addEventListener("click", () => attachOutputToChat(name));
            menu.appendChild(attachBtn);
        }
        const isFav = galleryFavorites.has(name);
        const starBtn = document.createElement("button");
        starBtn.type = "button";
        starBtn.className = "msg-image-menu-btn" + (isFav ? " starred" : "");
        starBtn.textContent = isFav ? "★" : "☆";
        starBtn.title = isFav ? "Remove from favorites" : "Add to favorites";
        starBtn.addEventListener("click", async () => {
            await toggleGalleryFavorite(name);
            const nowFav = galleryFavorites.has(name);
            starBtn.textContent = nowFav ? "★" : "☆";
            starBtn.classList.toggle("starred", nowFav);
        });
        menu.appendChild(starBtn);
        // UPLOAD TO CIVITAI (report "Menu for images in current generations",
        // 2026-11-25): replaces the File Explorer button. Images and videos
        // behave the same: it asks first, then publishToCivitai.
        const isPub = !!(window.__civitaiPublished && window.__civitaiPublished.has(name));
        const civitaiBtn = document.createElement("button");
        civitaiBtn.type = "button";
        civitaiBtn.className = "msg-image-menu-btn civitai-pub-btn" + (isPub ? " published" : "");
        civitaiBtn.dataset.pubName = name;
        // Lets the cards' confirm window treat a second click here as its confirm.
        civitaiBtn.dataset.hv = "publish";
        civitaiBtn.textContent = isPub ? "⬆ ✓" : "⬆";
        civitaiBtn.title = isPub
            ? "Already published to Civitai — click to publish again"
            : "Upload to Civitai (creates a public post)";
        civitaiBtn.addEventListener("click", async () => {
            // Same confirm window as the image and video cards.
            if (window.AH && AH.isOn && AH.isOn() && typeof window.confirmCivitaiPublish === "function") {
                window.confirmCivitaiPublish(name, civitaiBtn);
                return;
            }
            if (!(await askUser({ title: "Publish to Civitai?", text: `${name} will be uploaded as a public post.`, confirmLabel: "Publish" }))) return;
            publishToCivitai(name);
        });
        menu.appendChild(civitaiBtn);
        // GALLERY MENU ACTIONS (Mods_to_make.md line 13, 2026-11-24): the inline
        // AI-panel image menu matches the gallery tile menu — Save a copy and
        // Delete from local storage.
        const saveBtn = document.createElement("button");
        saveBtn.type = "button";
        saveBtn.className = "msg-image-menu-btn";
        saveBtn.textContent = "⬇";
        saveBtn.title = "Save a copy…";
        saveBtn.addEventListener("click", () => saveOutputCopy(name));
        menu.appendChild(saveBtn);
        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "msg-image-menu-btn";
        delBtn.textContent = "🗑";
        delBtn.title = "Delete from local storage";
        delBtn.addEventListener("click", () => deleteOutput(name, row));
        menu.appendChild(delBtn);
        if (!isVideo) {
            const animBtn = document.createElement("button");
            animBtn.type = "button";
            animBtn.className = "msg-image-menu-btn";
            animBtn.textContent = "🎬";
            animBtn.title = "Make a video from this image";
            animBtn.addEventListener("click", () => animateImageToVideo(name));
            menu.appendChild(animBtn);
        }
        const row = document.createElement("div");
        row.className = "msg-image-row";
        row.dataset.nbFilename = name;
        row.appendChild(card);
        row.appendChild(menu);
        // Group the result image into the current generation block when one is
        // active (UI refinement 2026-09-26) so plan → progress → image read as
        // ONE discrete generation. Append to `box` — the container that was
        // checked for being connected — so a card can NEVER be placed into a
        // detached generation block and left invisible (report "Not showing
        // images still", 2026-11-25).
        if (nbBatchId && nbPlanIndex !== undefined && nbPlanIndex !== null) {
            const batchKey = String(nbBatchId);
            const orderNum = Number(nbPlanIndex);
            row.dataset.nbBatch = batchKey;
            row.dataset.nbOrder = String(nbPlanIndex);
            let insertBeforeEl = null;
            for (const sibling of box.children) {
                if (sibling.dataset && sibling.dataset.nbBatch === batchKey) {
                    if (Number(sibling.dataset.nbOrder) > orderNum) {
                        insertBeforeEl = sibling;
                        break;
                    }
                }
            }
            if (insertBeforeEl) {
                box.insertBefore(row, insertBeforeEl);
            } else {
                box.appendChild(row);
            }
        } else {
            box.appendChild(row);
        }
        // INCLUDE IMAGES IN MESSAGES (user request 2026-09-27): remember this
        // conversation's generated images (name + URL) so the option can attach
        // them without a gallery lookup.
        if (!cc.inlineImages.some((x) => x.name === name)) {
            cc.inlineImages.push({ name, url });
        }
        addedNames.push(name);
        added += 1;
    }
    if (addedNames.length) _logOutputsPanel("INSERT", addedNames, "generation_done");
    if (!added) return;
    noteHiddenChange(cc);
    scrollGenPanelToBottom(box, panelList);
    // If the user is looking at another view, flag the chat rail button.
    const chatView = $("view-chat");
    if (chatView && !chatView.classList.contains("active")) {
        const railChat = $("rail-chat");
        if (railChat) railChat.classList.add("has-dot");
    }
    log(`[Dashboard] ${added} inline image card(s) added to the conversation (already saved to the gallery).`, "ok");
}

/* ---------- Quick-action chips REMOVED (user request 2026-09-26) ----------
   The "Create image" / "What's in my queue?" / etc. one-tap chips were removed
   from the UI, so the QUICK_ACTIONS list and initQuickChips() are gone. */

/* ---------- Command palette (Ctrl+K) ---------- */
const PALETTE_ACTIONS = [
    { icon: "✦", label: "Go to AI Agent", run: () => switchView("chat") },
    { icon: "▦", label: "Go to Gallery", run: () => switchView("gallery") },
    { icon: "▤", label: "Go to Library", run: () => switchView("library") },
    { icon: "☺", label: "Go to Characters", run: () => switchView("characters") },
    { icon: "⚙", label: "Go to System", run: () => switchView("system") },
    { icon: "⚙", label: "Go to Launch settings", run: () => switchView("system") },
    { icon: "⚙", label: "Open Manual mode", run: () => openDrawer("manual-drawer") },
    { icon: "🧾", label: "Open Diagnostics — app log", run: () => openDiagnostics("app") },
    { icon: "🧾", label: "Open Diagnostics — pod log", run: () => openDiagnostics("pod") },
    { icon: "🔄", label: "Refresh gallery", run: () => refreshGallery() },
    { icon: "🧪", label: "Run an experiment", run: () => { switchView("chat"); const b = $("assistant-experiment"); if (b) b.click(); } },
];
let paletteSel = 0;

function renderPalette(filter = "") {
    const list = $("palette-list");
    if (!list) return;
    const f = String(filter || "").toLowerCase();
    const items = PALETTE_ACTIONS.filter((a) => a.label.toLowerCase().includes(f));
    list.replaceChildren();
    paletteSel = 0;
    items.forEach((a, i) => {
        const b = document.createElement("button");
        b.className = `palette-item${i === 0 ? " sel" : ""}`;
        b.type = "button";
        const ic = document.createElement("span");
        ic.className = "palette-icon";
        ic.textContent = a.icon;
        b.appendChild(ic);
        b.appendChild(document.createTextNode(a.label));
        b.addEventListener("click", () => { closePalette(); a.run(); });
        list.appendChild(b);
    });
    if (!items.length) {
        const empty = document.createElement("div");
        empty.className = "notification-empty";
        empty.textContent = "No matching command.";
        list.appendChild(empty);
    }
}

function openPalette() {
    const ov = $("palette-overlay");
    if (!ov) return;
    ov.hidden = false;
    const input = $("palette-input");
    if (input) { input.value = ""; input.focus(); }
    renderPalette("");
}

function closePalette() {
    const ov = $("palette-overlay");
    if (ov) ov.hidden = true;
}

/* ---------- Shell wiring (called once from init) ---------- */
function initShell() {
    // Rail view switching.
    document.querySelectorAll(".rail-btn[data-view]").forEach((b) => {
        b.addEventListener("click", () => switchView(b.dataset.view));
    });
    // Characters & body types (2026-09-27, Mods_to_make.md line 11).
    initCharacters();
    // Reports panel (2026-11-24, user request).
    initReports();
    const railLaunch = $("rail-launch");
    if (railLaunch) railLaunch.addEventListener("click", () => openDrawer("launch-drawer"));
    // Drawers.
    const launchClose = $("launch-drawer-close");
    if (launchClose) launchClose.addEventListener("click", () => closeDrawer("launch-drawer"));
    const manualClose = $("manual-drawer-close");
    if (manualClose) manualClose.addEventListener("click", () => closeDrawer("manual-drawer"));
    const manualBtn = $("btn-manual-drawer");
    if (manualBtn) manualBtn.addEventListener("click", () => openDrawer("manual-drawer"));
    // Diagnostics.
    const logsBtn = $("btn-open-logs");
    if (logsBtn) logsBtn.addEventListener("click", () => openDiagnostics("app"));
    const diagClose = $("diagnostics-close");
    if (diagClose) diagClose.addEventListener("click", closeDiagnostics);
    const diagOv = $("diagnostics-overlay");
    if (diagOv) diagOv.addEventListener("click", (e) => { if (e.target === diagOv) closeDiagnostics(); });
    const tabApp = $("diag-tab-app");
    if (tabApp) tabApp.addEventListener("click", () => setDiagTab("app"));
    const tabPod = $("diag-tab-pod");
    if (tabPod) tabPod.addEventListener("click", () => setDiagTab("pod"));
    // Notifications.
    const bell = $("btn-notifications");
    if (bell) bell.addEventListener("click", (e) => {
        e.stopPropagation();
        const panel = $("notification-panel");
        if (!panel) return;
        if (panel.hidden) openNotifications(); else closeNotifications();
    });
    const notifClear = $("notifications-clear");
    if (notifClear) notifClear.addEventListener("click", () => {
        notifications.length = 0;
        unreadNotifications = 0;
        renderNotifications();
    });
    document.addEventListener("click", (e) => {
        const panel = $("notification-panel");
        if (!panel || panel.hidden) return;
        if (panel.contains(e.target) || (bell && bell.contains(e.target))) return;
        closeNotifications();
    });
    // Command palette.
    const palOv = $("palette-overlay");
    if (palOv) palOv.addEventListener("click", (e) => { if (e.target === palOv) closePalette(); });
    const palInput = $("palette-input");
    if (palInput) {
        palInput.addEventListener("input", () => renderPalette(palInput.value));
        palInput.addEventListener("keydown", (e) => {
            const items = [...document.querySelectorAll("#palette-list .palette-item")];
            if (e.key === "Escape") { closePalette(); e.preventDefault(); return; }
            if (e.key === "Enter") { if (items[paletteSel]) items[paletteSel].click(); e.preventDefault(); return; }
            if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                if (!items.length) return;
                paletteSel = (paletteSel + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
                items.forEach((it, i) => it.classList.toggle("sel", i === paletteSel));
                items[paletteSel].scrollIntoView({ block: "nearest" });
                e.preventDefault();
            }
        });
    }
    document.addEventListener("keydown", (e) => {
        if ((e.ctrlKey || e.metaKey) && String(e.key).toLowerCase() === "k") {
            e.preventDefault();
            const ov = $("palette-overlay");
            if (ov && !ov.hidden) closePalette(); else openPalette();
        }
    });
    // Notification list (the quick-action chips were removed 2026-09-26).
    renderNotifications();
    // Remembered state: restore the last view.
    try {
        const last = localStorage.getItem("lastView");
        if (last && document.querySelector(`.view[data-view="${last}"]`)) switchView(last);
    } catch (e) { /* ignore */ }
    log("[Dashboard] UI shell ready — rail, views, drawers, diagnostics, notifications, and the command palette (Ctrl+K) are wired.");
}

async function _initNanoBananaSettings() {
    const hideToggle = $("nb-hide-window-toggle");
    const dropdown = $("nb-model-dropdown");
    const modelBtn = $("nb-model-mode-btn");
    const modelLabel = $("nb-model-mode-label");
    const modelMenu = $("nb-model-mode-menu");
    const modelHint = $("nb-model-mode-hint");
    const refreshModelsBtn = $("nb-refresh-models-btn");
    const thinkingDropdown = $("nb-thinking-dropdown");
    const thinkingBtn = $("nb-thinking-level-btn");
    const thinkingLabel = $("nb-thinking-level-label");
    const thinkingMenu = $("nb-thinking-level-menu");
    const thinkingHint = $("nb-thinking-level-hint");
    if (!hideToggle && !dropdown && !thinkingDropdown) return;

    let selectedValue = "";
    let selectedThinking = "";

    const saveSetting = async (payload, label) => {
        try {
            const r = await fetch("/api/nano-banana/settings", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload),
            });
            if (r.ok) toast(`Nano Banana ${label} saved.`, "success");
        } catch (_) {}
    };

    const closeMenu = () => {
        if (modelMenu && modelBtn) {
            modelMenu.hidden = true;
            modelBtn.setAttribute("aria-expanded", "false");
        }
        if (thinkingMenu && thinkingBtn) {
            thinkingMenu.hidden = true;
            thinkingBtn.setAttribute("aria-expanded", "false");
        }
    };

    const updateSelectionUI = (val) => {
        selectedValue = val || "";
        if (modelLabel) {
            modelLabel.textContent = selectedValue || "Select model";
        }
        if (modelMenu) {
            modelMenu.querySelectorAll(".nb-model-item[data-value]").forEach((el) => {
                el.classList.toggle("selected", el.dataset.value === selectedValue);
            });
        }
    };

    const updateThinkingUI = (val) => {
        selectedThinking = val || "";
        if (thinkingLabel) {
            thinkingLabel.textContent = selectedThinking || "Select thinking level";
        }
        if (thinkingMenu) {
            thinkingMenu.querySelectorAll(".nb-model-item[data-value]").forEach((el) => {
                el.classList.toggle("selected", el.dataset.value === selectedThinking);
            });
        }
    };

    const buildMenu = (rawModels) => {
        if (!modelMenu) return;
        modelMenu.innerHTML = "";

        const fallbackDefaults = [
            "Auto (Adapts to your needs)",
            "Everyday help (Helium)",
            "Deeper analysis (Neon)",
            "Code & complex work (Carbon)",
        ];
        const source = Array.isArray(rawModels) && rawModels.length > 0 ? rawModels : fallbackDefaults;
        const flatModels = [];
        let thinkingChildren = [];
        for (const item of source) {
            if (typeof item === "string") {
                flatModels.push({ label: item, sublabel: "" });
            } else if (item && typeof item === "object" && item.label) {
                if (Array.isArray(item.children) && item.children.length > 0 && /thinking/i.test(item.label || "")) {
                    thinkingChildren = item.children.slice();
                } else {
                    flatModels.push({ label: item.label, sublabel: item.sublabel || "" });
                }
            }
        }
        if (flatModels.length === 0) {
            for (const d of fallbackDefaults) flatModels.push({ label: d, sublabel: "" });
        }

        const makeLeaf = (value, text, subtext, isThinking) => {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "nb-model-item";
            btn.setAttribute("role", "menuitem");
            btn.dataset.value = value;
            if (value === (isThinking ? selectedThinking : selectedValue)) btn.classList.add("selected");
            const lbl = document.createElement("span");
            lbl.className = "nb-model-item-label";
            lbl.textContent = text;
            btn.appendChild(lbl);
            if (subtext) {
                const sub = document.createElement("span");
                sub.className = "nb-model-item-sub";
                sub.textContent = subtext;
                btn.appendChild(sub);
            }
            btn.addEventListener("click", (e) => {
                e.stopPropagation();
                if (isThinking) {
                    updateThinkingUI(value);
                    closeMenu();
                    saveSetting({ thinking_level: value }, "thinking level");
                } else {
                    updateSelectionUI(value);
                    closeMenu();
                    saveSetting({ model_mode: value }, "default model");
                }
            });
            return btn;
        };

        for (const m of flatModels) {
            modelMenu.appendChild(makeLeaf(m.label, m.label, m.sublabel, false));
        }

        if (thinkingMenu) {
            thinkingMenu.innerHTML = "";
            const tOptions = thinkingChildren.length > 0 ? thinkingChildren : [
                "Low (Fast and efficient)",
                "Medium (Balanced depth)",
                "High (Extra thorough)",
            ];
            for (const ch of tOptions) {
                const chLabel = typeof ch === "string" ? ch : (ch && ch.label) || "";
                const chSub = typeof ch === "object" && ch && ch.sublabel ? ch.sublabel : "";
                if (!chLabel) continue;
                thinkingMenu.appendChild(makeLeaf(chLabel, chLabel, chSub, true));
            }
            if (thinkingHint) {
                thinkingHint.textContent = thinkingChildren.length > 0
                    ? `${thinkingChildren.length} thinking level option(s) loaded from Gemini.`
                    : "Gemini Web thinking level (separate from model).";
            }
        }
    };

    try {
        const [settingsResp, status] = await Promise.all([
            fetch("/api/nano-banana/settings").then((r) => (r.ok ? r.json() : {})).catch(() => ({})),
            fetch("/api/nano-banana/status?force=true").then((r) => (r.ok ? r.json() : {})).catch(() => ({})),
        ]);
        const nbSettings = (settingsResp && settingsResp.settings) || settingsResp || {};
        if (hideToggle) {
            hideToggle.checked = Boolean(nbSettings.hide_gemini_window);
        }
        if (dropdown || thinkingDropdown) {
            const models = Array.isArray(status.available_models) ? status.available_models : [];
            selectedValue = nbSettings.model_mode || "";
            selectedThinking = nbSettings.thinking_level || "";
            buildMenu(models);
            updateSelectionUI(selectedValue);
            updateThinkingUI(selectedThinking);
            if (modelHint && models.length > 0) {
                modelHint.textContent = `${models.length} Gemini model option(s) loaded.`;
            }
        }
    } catch (_) {}

    if (refreshModelsBtn && !refreshModelsBtn.dataset.nbWired) {
        refreshModelsBtn.dataset.nbWired = "1";
        refreshModelsBtn.addEventListener("click", async () => {
            refreshModelsBtn.disabled = true;
            const prevText = refreshModelsBtn.textContent;
            refreshModelsBtn.textContent = "Refreshing…";
            try {
                const r = await fetch("/api/nano-banana/scrape-models", { method: "POST" });
                const data = await r.json().catch(() => ({}));
                if (!r.ok || !data || !data.ok) {
                    toast((data && data.error) || "Failed to refresh Gemini models.", "error");
                    return;
                }
                const models = Array.isArray(data.models) ? data.models : [];
                buildMenu(models);
                updateSelectionUI(selectedValue);
                updateThinkingUI(selectedThinking);
                if (modelHint && models.length > 0) {
                    modelHint.textContent = `${models.length} Gemini model option(s) loaded.`;
                }
                toast(`Refreshed ${models.length} Gemini model option(s).`, "success");
            } catch (_) {
                toast("Failed to refresh Gemini models.", "error");
            } finally {
                refreshModelsBtn.disabled = false;
                refreshModelsBtn.textContent = prevText || "Refresh models";
            }
        });
    }
    if (hideToggle && !hideToggle.dataset.nbWired) {
        hideToggle.dataset.nbWired = "1";
        hideToggle.addEventListener("change", () => {
            saveSetting({ hide_gemini_window: !!hideToggle.checked }, "window setting");
        });
    }
    if (modelBtn && !modelBtn.dataset.nbWired) {
        modelBtn.dataset.nbWired = "1";
        modelBtn.addEventListener("click", (e) => {
            e.stopPropagation();
            if (!modelMenu) return;
            const willOpen = modelMenu.hidden;
            closeMenu();
            modelMenu.hidden = !willOpen;
            modelBtn.setAttribute("aria-expanded", willOpen ? "true" : "false");
        });
        if (thinkingBtn && !thinkingBtn.dataset.nbWired) {
            thinkingBtn.dataset.nbWired = "1";
            thinkingBtn.addEventListener("click", (e) => {
                e.stopPropagation();
                if (!thinkingMenu) return;
                const willOpen = thinkingMenu.hidden;
                closeMenu();
                thinkingMenu.hidden = !willOpen;
                thinkingBtn.setAttribute("aria-expanded", willOpen ? "true" : "false");
            });
        }
        document.addEventListener("click", (e) => {
            if ((dropdown && dropdown.contains(e.target)) || (thinkingDropdown && thinkingDropdown.contains(e.target))) return;
            closeMenu();
        });
        document.addEventListener("keydown", (e) => {
            if (e.key === "Escape") closeMenu();
        });
    }
}
window._initNanoBananaSettings = _initNanoBananaSettings;

async function init() {
    log("Dashboard starting — loading GPU catalog, workflows, and gallery...");
    // TIME-LOCK (Mods_to_make.md line 9, 2026-10-02): check the window now and
    // every 30 s so a window left open past 9:00pm shows the lock overlay.
    checkTimeLock();
    setInterval(checkTimeLock, 30000);
    installKeyboardShortcuts();
    await loadFeedbackCriteria();

    try {
        const provRes = await api("/api/settings/compute-provider").catch(() => null);
        if (provRes?.selected) state.computeProvider = provRes.selected;
        state.gpus = await api("/api/gpus");
        syncGpuCloudOptions(providerClouds(state.computeProvider));
        renderGpuSelect();
        log(`Loaded ${state.gpus.length} GPU option(s) (${state.computeProvider}) — unified cost+speed ranking, none pre-selected.`);
    } catch (err) {
        log(`Could not load GPU catalog: ${err.message}`, "err");
    }
    try {
        await refreshGpuStats();
    } catch (err) {
        log(`Could not load GPU reliability stats: ${err.message}`, "err");
    }

    try {
        const workflows = await api("/api/workflows");
        const sel = $("workflow-select");
        sel.replaceChildren();
        // NO PRESELECTED WORKFLOW (user mandate 2026-08-31): the AI agent must
        // ALWAYS build a fresh workflow from the models it selects for the
        // prompt. Stored workflows are READ-ONLY reference material — they are
        // never selected directly (only use_recipe runs a stored graph). The
        // dropdown's default is a placeholder that means "the AI will build a
        // fresh workflow"; a stored workflow is only shown for the user's
        // reference and is never auto-selected.
        // AI-COMPOSED WORKFLOWS ARE HIDDEN (user mandate 2026-09-22): they are
        // ONE-SHOT — the AI always builds a fresh graph, so a saved AI workflow
        // is never executed again and only clutters the dropdown. Only recipe
        // workflows (the ones use_recipe runs) are listed.
        const recipeWorkflows = (Array.isArray(workflows) ? workflows : []).filter((wf) => wf.source !== "ai");
        const placeholder = document.createElement("option");
        placeholder.value = "";
        placeholder.textContent = "— AI builds a fresh workflow from the queued models —";
        sel.appendChild(placeholder);
        for (const wf of recipeWorkflows) {
            const opt = document.createElement("option");
            // The dropdown value is the library workflow id; the label shows
            // the name plus a short context hint so the user knows what each
            // workflow was built for.
            opt.value = wf.id || wf.name || "";
            const ctx = (wf.context || "").replace(/\s+/g, " ").trim();
            opt.textContent = (wf.name || wf.id || "workflow") + (ctx ? ` — ${ctx.slice(0, 60)}` : "");
            sel.appendChild(opt);
        }
        sel.value = ""; // ensure the placeholder is selected, never a stored workflow
        log(`Loaded ${recipeWorkflows.length} recipe workflow(s) — AI-composed workflows are pruned/hidden (the AI builds a fresh workflow per generation).`);
    } catch (err) {
        log(`Could not load workflows: ${err.message}`, "err");
    }
    // Manually switching the workflow clears any selected recipe — the two are
    // mutually exclusive generation sources.
    $("workflow-select").addEventListener("change", () => {
        if (state.selectedRecipe) {
            state.selectedRecipe = null;
            $("recipe-source-hint").hidden = true;
            log("Workflow changed manually — cleared the selected recipe; generation will use the selected library workflow.");
        }
    });

    // No default model is autofilled (user mandate 2026-08-25): the AI agent
    // browses the live APIs and proposes curated model combinations instead.
    // The user (or the agent) adds a model before launching a pod.

    // Wrap so the click event is NOT passed as the fallbackStrategy argument
    // (fix 2026-08-27): addEventListener passes the event object as the first
    // arg, which would set fallback_strategy to an object and fail validation.
    $("btn-start").addEventListener("click", () => startPod());
    $("btn-terminate").addEventListener("click", terminatePod);
    $("btn-stall-terminate").addEventListener("click", terminatePod);
    $("btn-stall-retry")?.addEventListener("click", retryFailedLaunch);
    $("btn-generate").addEventListener("click", generate);
    // GENERATION QUEUE (user mandate 2026-09-21): batch box + panel controls.
    $("btn-queue-batch").addEventListener("click", queueBatchPrompts);
    $("btn-queue-clear").addEventListener("click", clearFinishedQueue);
    $("btn-queue-cancel-all")?.addEventListener("click", cancelAllQueue);
    const reclaimBox = $("queue-reclaim");
    if (reclaimBox) reclaimBox.addEventListener("change", toggleQueueReclaim);
    const autoTermBox = $("queue-auto-terminate");
    if (autoTermBox) autoTermBox.addEventListener("change", toggleQueueAutoTerminate);
    $("queue-list").addEventListener("click", (e) => {
        const btn = e.target.closest("button[data-act]");
        if (btn) queueJobAction(btn.dataset.act, btn.dataset.id);
    });
    refreshQueue();
    // CURRENT GENERATIONS PANEL (user request 2026-11-24): place the moved
    // cards correctly for the current window width and keep them reachable
    // when the window crosses the panel's breakpoint.
    syncGenPanelHome();
    _initNanoBananaSettings();
    window.addEventListener("resize", () => {
        clearTimeout(window.__genPanelResizeT);
        window.__genPanelResizeT = setTimeout(syncGenPanelHome, 200);
    });
    // EXPERIMENT HISTORY (user request 2026-09-24, Mods_to_make.md "Now"):
    // load the comparison-experiment list for the homepage card.
    refreshExperiments();
    // STALL POPUP listeners (2026-09-01).
    $("stall-close").addEventListener("click", hideStallPopup);
    $("stall-terminate").addEventListener("click", onStallTerminate);
    $("stall-search-url").addEventListener("click", onStallSearchUrl);
    $("stall-replace").addEventListener("click", onStallReplace);
    $("stall-replace-url").addEventListener("keydown", (e) => {
        if (e.key === "Enter") { e.preventDefault(); onStallReplace(); }
    });
    $("stall-upload-hf").addEventListener("click", onStallUploadProvider);
    $("btn-stall-reopen").addEventListener("click", reopenStallPopup);
    $("btn-refresh-pod-log").addEventListener("click", refreshPodLog);
    $("btn-add-model").addEventListener("click", () => addModelRow());
    $("btn-resolve-civitai").addEventListener("click", resolveCivitaiLink);
    $("civitai-url-input").addEventListener("keydown", (e) => {
        if (e.key === "Enter") { e.preventDefault(); resolveCivitaiLink(); }
    });
    $("btn-refresh-gallery").addEventListener("click", refreshGallery);
    // GALLERY TABS (Mods_to_make.md line 25, 2026-09-28).
    document.querySelectorAll(".gallery-tab").forEach((b) => {
        b.addEventListener("click", () => setGalleryTab(b.dataset.tab));
    });
    $("btn-refresh-custom-nodes").addEventListener("click", refreshCustomNodes);
    $("btn-add-custom-node").addEventListener("click", addCustomNode);
    $("btn-rebuild-image").addEventListener("click", () => rebuildImage());
    $("custom-node-pack-input").addEventListener("keydown", (e) => {
        if (e.key === "Enter") { e.preventDefault(); addCustomNode(); }
    });
    $("custom-node-url-input").addEventListener("keydown", (e) => {
        if (e.key === "Enter") { e.preventDefault(); addCustomNode(); }
    });
    // Rating pane (lives INSIDE the viewer — no separate modal, user request
    // 2026-09-20). Text-only feedback.
    $("feedback-submit").addEventListener("click", submitFeedback);

    // ---- Image viewer controls (2026-09-20) ----
    $("viewer-close").addEventListener("click", closeViewer);
    // Arrow buttons REMOVED (user mandate 2026-09-20): the keyboard arrow keys
    // (←/→/↑/↓) still navigate via the viewer keydown handler below.
    $("viewer-zoom-in").addEventListener("click", () => viewerZoomBy(1.2));
    $("viewer-zoom-out").addEventListener("click", () => viewerZoomBy(1 / 1.2));
    $("viewer-zoom-fit").addEventListener("click", viewerZoomFit);
    // ROTATE (Mods_to_make.md line 5, 2026-09-28): 90° clockwise per click.
    $("viewer-rotate").addEventListener("click", viewerRotate);
    $("viewer-details").addEventListener("click", viewerToggleDetails);
    $("viewer-strip-toggle").addEventListener("click", viewerToggleStrip);
    $("viewer-fullscreen").addEventListener("click", viewerToggleFullscreen);
    $("viewer-rate").addEventListener("click", viewerToggleRate);
    // ANIMATE (user mandate 2026-11-24): make a video that STARTS FROM this image.
    $("viewer-animate").addEventListener("click", viewerAnimate);
    // SAVE AS REFERENCE (user mandate 2026-11-25): save the open image/clip as a
    // reusable reference straight from the viewer.
    const _vsr = $("viewer-save-ref");
    if (_vsr) _vsr.addEventListener("click", viewerSaveReference);
    // ASK-AI PANE listeners (user mandate 2026-09-23, Mods_to_make.md "Now").
    $("viewer-ask-ai").addEventListener("click", viewerToggleAsk);
    $("ask-ai-send").addEventListener("click", sendAskAi);
    // ANALYZE WITH AI VISION (user-approved plan 2026-09-25; in-viewer convo).
    $("viewer-analyze").addEventListener("click", sendAnalyzeVision);
    $("viewer-analyze-send").addEventListener("click", sendViewerAnalyzeRefinement);
    $("viewer-analyze-note").addEventListener("keydown", (e) => {
        if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            sendViewerAnalyzeRefinement();
        }
    });
    // ADJUSTABLE VIEWER PANE WIDTH (user request 2026-09-25): drag the handle
    // between the stage and the open pane. The width applies to ALL right-side
    // viewer panes via the --viewer-pane-w CSS variable and persists in
    // localStorage. A MutationObserver shows the handle only while a pane is
    // open — no pane-toggle call site needs to remember it.
    const PANE_IDS = ["viewer-details-pane", "viewer-rate-pane", "viewer-ask-pane", "viewer-analyze-pane"];
    const resizer = $("viewer-pane-resizer");
    const savedW = parseInt(localStorage.getItem("viewerPaneWidth") || "", 10);
    if (savedW >= 260 && savedW <= 640) {
        $("viewer-overlay").style.setProperty("--viewer-pane-w", savedW + "px");
    }
    const paneObserver = new MutationObserver(() => {
        const open = PANE_IDS.some((id) => { const el = $(id); return el && !el.hidden; });
        resizer.hidden = !open;
    });
    PANE_IDS.forEach((id) => { const el = $(id); if (el) paneObserver.observe(el, { attributes: true, attributeFilter: ["hidden"] }); });
    let paneDrag = null;
    resizer.addEventListener("pointerdown", (e) => {
        const pane = document.querySelector(".viewer-details-pane:not([hidden]), .viewer-rate-pane:not([hidden])");
        if (!pane) return;
        paneDrag = { pane, startX: e.clientX, startW: pane.getBoundingClientRect().width };
        resizer.classList.add("dragging");
        try { resizer.setPointerCapture(e.pointerId); } catch { /* non-fatal */ }
        e.preventDefault();
    });
    resizer.addEventListener("pointermove", (e) => {
        if (!paneDrag) return;
        const newW = Math.min(640, Math.max(260, Math.round(paneDrag.startW + (paneDrag.startX - e.clientX))));
        $("viewer-overlay").style.setProperty("--viewer-pane-w", newW + "px");
    });
    const endPaneDrag = (e) => {
        if (!paneDrag) return;
        paneDrag = null;
        resizer.classList.remove("dragging");
        try { resizer.releasePointerCapture(e.pointerId); } catch { /* already released */ }
        const w = parseInt($("viewer-overlay").style.getPropertyValue("--viewer-pane-w"), 10) || 340;
        localStorage.setItem("viewerPaneWidth", String(w));
        log(`[Dashboard] Viewer pane width set to ${w}px (persisted).`);
    };
    resizer.addEventListener("pointerup", endPaneDrag);
    resizer.addEventListener("pointercancel", endPaneDrag);
    // ADJUSTABLE EXPERIMENT PANE WIDTH (user request 2026-09-25, Mods line 3):
    // the SAME drag handle as the image viewer, for the Experiment Viewer's
    // right info panel. Sets --exp-pane-w on #experiment-overlay; persists in
    // localStorage as expPaneWidth.
    const expResizer = $("exp-pane-resizer");
    const expOverlay = $("experiment-overlay");
    const savedExpW = parseInt(localStorage.getItem("expPaneWidth") || "", 10);
    if (savedExpW >= 260 && savedExpW <= 720) {
        expOverlay.style.setProperty("--exp-pane-w", `${savedExpW}px`);
    }
    let expPaneDrag = null;
    expResizer.addEventListener("pointerdown", (e) => {
        const pane = $("exp-info");
        if (!pane) return;
        expPaneDrag = { pane, startX: e.clientX, startW: pane.getBoundingClientRect().width };
        expResizer.classList.add("dragging");
        try { expResizer.setPointerCapture(e.pointerId); } catch { /* non-fatal */ }
        e.preventDefault();
    });
    expResizer.addEventListener("pointermove", (e) => {
        if (!expPaneDrag) return;
        // The panel is anchored to the right edge, so dragging LEFT widens it.
        const newW = Math.min(720, Math.max(260, Math.round(expPaneDrag.startW + (expPaneDrag.startX - e.clientX))));
        expOverlay.style.setProperty("--exp-pane-w", newW + "px");
    });
    const endExpPaneDrag = (e) => {
        if (!expPaneDrag) return;
        expPaneDrag = null;
        expResizer.classList.remove("dragging");
        try { expResizer.releasePointerCapture(e.pointerId); } catch { /* already released */ }
        const w = parseInt(expOverlay.style.getPropertyValue("--exp-pane-w"), 10) || 380;
        localStorage.setItem("expPaneWidth", String(w));
        log(`[Dashboard] Experiment pane width set to ${w}px (persisted).`);
    };
    expResizer.addEventListener("pointerup", endExpPaneDrag);
    expResizer.addEventListener("pointercancel", endExpPaneDrag);
    // COMPARE PANE + EXPERIMENT HISTORY listeners (user request 2026-09-24,
    // Mods_to_make.md "Now"; REWIRED 2026-09-25 — the Experiment Viewer
    // replaces the old compare pane).
    $("viewer-open-experiment").addEventListener("click", () => {
        // Pass the image open in the viewer — the viewer shows ONLY that
        // image's run batch (the old compare-pane logic, user decision).
        const item = galleryItems[viewerIndex];
        openExperimentViewer(null, item ? item.name : "").catch((err) => log(`[Dashboard] Could not open the Experiment Viewer: ${err?.message || err}`, "err"));
    });
    $("experiment-close").addEventListener("click", closeExperimentViewer);
    $("experiment-overlay").addEventListener("click", (e) => {
        if (e.target === $("experiment-overlay")) closeExperimentViewer();
    });
    // EXPERIMENT FEEDBACK (adapted from the compare pane — every image, no
    // ticking; blinding removed).
    $("exp-feedback-send").addEventListener("click", () => {
        sendExperimentFeedback().catch((err) => log(`[Dashboard] Experiment feedback send failed: ${err?.message || err}`, "err"));
    });
    // SEND EXPERIMENT TO AI VISION (user decision 2026-09-25).
    $("exp-analyze-vision").addEventListener("click", () => {
        sendExperimentVision().catch((err) => log(`[Dashboard] Experiment AI Vision send failed: ${err?.message || err}`, "err"));
    });
    $("exp-analyze-send").addEventListener("click", () => {
        sendExperimentAnalyzeRefinement().catch((err) => log(`[Dashboard] Experiment refinement send failed: ${err?.message || err}`, "err"));
    });
    $("exp-analyze-note").addEventListener("keydown", (e) => {
        if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            sendExperimentAnalyzeRefinement().catch((err) => log(`[Dashboard] Experiment refinement send failed: ${err?.message || err}`, "err"));
        }
    });
    $("experiments-refresh").addEventListener("click", refreshExperiments);
    $("ask-ai-question").addEventListener("keydown", (e) => {
        // Ctrl+Enter sends; plain Enter keeps the newline (multi-line questions).
        if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
            e.preventDefault();
            sendAskAi();
        }
    });
    $("viewer-copy-prompt").addEventListener("click", viewerCopyPrompt);
    $("viewer-copy-all").addEventListener("click", viewerCopyAll);
    $("viewer-overlay").addEventListener("click", (e) => {
        if (e.target === $("viewer-overlay")) closeViewer();
    });
    // Wheel zoom on the stage (scroll up = zoom OUT, scroll down = zoom IN).
    // ZOOM-TO-CURSOR (user request 2026-09-20): pass the cursor position so the
    // point under the mouse stays fixed instead of zooming into the center.
    $("viewer-stage").addEventListener("wheel", (e) => {
        e.preventDefault();
        viewerZoomBy(e.deltaY > 0 ? 1 / 1.15 : 1.15, e.clientX, e.clientY);
    }, { passive: false });
    // Drag to pan when zoomed in.
    $("viewer-stage").addEventListener("mousedown", (e) => {
        if (viewerZoom <= 1) return;
        viewerDragging = true;
        viewerDragStartX = e.clientX; viewerDragStartY = e.clientY;
        viewerDragPanX = viewerPanX; viewerDragPanY = viewerPanY;
        e.preventDefault();
    });
    // Double-click the image to restore fit-to-window.
    $("viewer-stage").addEventListener("dblclick", (e) => {
        viewerZoomFit();
    });
    window.addEventListener("mousemove", (e) => {
        if (!viewerDragging) return;
        viewerPanX = viewerDragPanX + (e.clientX - viewerDragStartX);
        viewerPanY = viewerDragPanY + (e.clientY - viewerDragStartY);
        applyViewerTransform();
    });
    window.addEventListener("mouseup", () => { viewerDragging = false; });
    // Keyboard navigation while the viewer is open (user mandate 2026-09-20):
    // ONLY the arrow keys and Escape are bound. The letter shortcuts (R/D/F)
    // were removed because they hijacked typing in the rate pane. Arrow keys
    // are ignored while the user is typing in a text field, so the homescreen
    // behind the viewer can no longer scroll when the viewer is open.
    window.addEventListener("keydown", (e) => {
        if ($("viewer-overlay").hidden) return;
        if (document.querySelector(".ah-ask:not(.ah-fade-out)")) return; // the confirm box owns the keys
        const t = e.target;
        const tag = (t && t.tagName) ? String(t.tagName).toUpperCase() : "";
        const typing = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (t && t.isContentEditable);
        if (typing) return;
        const k = e.key;
        if (k === "Escape") { closeViewer(); e.preventDefault(); }
        else if (k === "ArrowLeft" || k === "ArrowUp") { viewerNav(-1); e.preventDefault(); }
        else if (k === "ArrowRight" || k === "ArrowDown") { viewerNav(1); e.preventDefault(); }
    });
    // Restore the filmstrip preference from a previous session.
    try {
        if (localStorage.getItem("viewerStripHidden") === "1") viewerToggleStrip();
    } catch (e) { /* ignore */ }

    // PERSISTED TOGGLE (2026-09-22, user request): the "Use pre-built ComfyUI
    // image" toggle must remember its state across app restarts. Restore the
    // saved value at startup and save on every change.
    const bakedToggle = $("use-baked-image");
    if (bakedToggle) {
        try {
            const saved = localStorage.getItem("useBakedImage");
            if (saved !== null) bakedToggle.checked = (saved === "1");
        } catch (e) { /* ignore */ }
        bakedToggle.addEventListener("change", () => {
            try { localStorage.setItem("useBakedImage", bakedToggle.checked ? "1" : "0"); } catch (e2) { /* ignore */ }
            log(`[Dashboard] Pre-built ComfyUI image toggle: ${bakedToggle.checked ? "ON" : "OFF"} (saved for future sessions).`);
        });
    }

    // STRICT GPU MODE (user report 2026-09-24): persist the "Use ONLY my picked
    // GPU" toggle across app restarts, like the baked-image toggle.
    const strictToggle = $("strict-gpu");
    if (strictToggle) {
        try {
            const saved = localStorage.getItem("strictGpu");
            if (saved !== null) strictToggle.checked = (saved === "1");
        } catch (e) { /* ignore */ }
        strictToggle.addEventListener("change", () => {
            try { localStorage.setItem("strictGpu", strictToggle.checked ? "1" : "0"); } catch (e2) { /* ignore */ }
            log(`[Dashboard] Strict GPU mode: ${strictToggle.checked ? "ON — a sold-out pick FAILS instead of substituting another GPU" : "OFF — sold-out picks may walk the ladder"} (saved for future sessions).`);
        });
    }

    // GPU BLACKLIST button (user request 2026-09-24): acts on the currently
    // selected GPU in the dropdown. USER-ONLY — the AI can never reach it.
    const banBtn = $("btn-gpu-blacklist");
    if (banBtn) {
        banBtn.addEventListener("click", () => {
            const id = $("gpu-select").value;
            const cloud = $("gpu-blacklist-cloud")?.value || "COMMUNITY";
            const g = state.gpus.find((x) => x.id === id);
            gpuPrefAction("blacklist", id, cloud, g?.label || id);
        });
    }

    // GPU PREFERENCES (provider-aware): load blacklist cloud options, threshold, and price caps.
    const thrInput = $("gpu-failure-threshold");
    const thrSave = $("btn-gpu-threshold-save");
    window.loadGpuPreferences = async () => {
        try {
            const prov = state.computeProvider || "runpod_pod";
            const prefs = await api(`/api/gpu/preferences?provider=${encodeURIComponent(prov)}`);
            if (prefs?.provider) state.computeProvider = prefs.provider;
            syncGpuCloudOptions(prefs?.clouds);
            if (thrInput) {
                const mins = (Number(prefs?.boot_failure_threshold_s) || 180) / 60;
                thrInput.value = Math.round(mins * 10) / 10;
            }
            const thrVidInput = $("gpu-failure-threshold-video");
            if (thrVidInput) {
                const vmins = (Number(prefs?.boot_failure_threshold_video_s) || 180) / 60;
                thrVidInput.value = Math.round(vmins * 10) / 10;
            }
            const imgCap = Number(prefs?.max_price_hr_image) || 0;
            const vidCap = Number(prefs?.max_price_hr_video) || 0;
            const imgInput = $("gpu-max-price-image");
            const vidInput = $("gpu-max-price-video");
            if (imgInput) imgInput.value = imgCap;
            if (vidInput) vidInput.value = vidCap;
            const exploreEl = $("explore-new-gpus");
            if (exploreEl) exploreEl.checked = Boolean(prefs?.explore_new_gpus);
            const autoRetryEl = $("auto-retry-failed-boots");
            if (autoRetryEl) autoRetryEl.checked = Boolean(prefs?.auto_retry_failed_boots);
            log(`GPU preferences loaded (${prov}): threshold ${thrInput ? thrInput.value : 3} min; caps img ${imgCap > 0 ? "$" + imgCap.toFixed(2) + "/hr" : "none"}, vid ${vidCap > 0 ? "$" + vidCap.toFixed(2) + "/hr" : "none"}.`);
        } catch (err) {
            log(`Could not load GPU preferences (${err?.message || String(err)}).`, "err");
        }
    };
    await window.loadGpuPreferences();
    const exploreToggle = $("explore-new-gpus");
    if (exploreToggle) {
        exploreToggle.addEventListener("change", async () => {
            try {
                const res = await api("/api/gpu/preferences", {
                    method: "POST",
                    body: JSON.stringify({ action: "set_explore_new_gpus", enabled: exploreToggle.checked }),
                });
                if (!res || res.ok === false) {
                    toast(`Could not save explore setting: ${res?.error || "unknown error"}`, "error");
                    exploreToggle.checked = !exploreToggle.checked;
                    return;
                }
                log(`Explore new / least-used GPUs ${res.explore_new_gpus ? "ON" : "OFF"}.`, "ok");
                toast(`Explore new / least-used GPUs ${res.explore_new_gpus ? "enabled" : "disabled"}.`, "success");
            } catch (err) {
                toast(`Could not save explore setting: ${err?.message || String(err)}`, "error");
                exploreToggle.checked = !exploreToggle.checked;
            }
        });
    }
    const autoRetryToggle = $("auto-retry-failed-boots");
    if (autoRetryToggle) {
        autoRetryToggle.addEventListener("change", async () => {
            try {
                const res = await api("/api/gpu/preferences", {
                    method: "POST",
                    body: JSON.stringify({ action: "set_auto_retry_failed_boots", enabled: autoRetryToggle.checked }),
                });
                if (!res || res.ok === false) {
                    toast(`Could not save auto-retry setting: ${res?.error || "unknown error"}`, "error");
                    autoRetryToggle.checked = !autoRetryToggle.checked;
                    return;
                }
                log(`Automatically retry failed boots ${res.auto_retry_failed_boots ? "ON" : "OFF"}.`, "ok");
                toast(`Automatically retry failed boots ${res.auto_retry_failed_boots ? "enabled" : "disabled"}.`, "success");
            } catch (err) {
                toast(`Could not save auto-retry setting: ${err?.message || String(err)}`, "error");
                autoRetryToggle.checked = !autoRetryToggle.checked;
            }
        });
    }
    if (thrInput && thrSave) {
        thrSave.addEventListener("click", async () => {
            const mins = Number(thrInput.value);
            if (!(mins > 0)) {
                toast("Enter a threshold in minutes (e.g. 3).", "error");
                return;
            }
            try {
                const res = await api("/api/gpu/preferences", {
                    method: "POST",
                    body: JSON.stringify({ action: "set_threshold", value: mins * 60 }),
                });
                if (!res || res.ok === false) {
                    toast(`Threshold not saved: ${res?.error || "unknown error"}`, "error");
                    return;
                }
                log(`Boot-failure threshold saved: ${res.boot_failure_threshold_s / 60} min per pod startup (feeds the automatic cooldown).`, "ok");
                toast("Failure threshold saved.", "success");
            } catch (err) {
                toast(`Threshold not saved: ${err?.message || String(err)}`, "error");
            }
        });
    }

    const thrVidInputEl = $("gpu-failure-threshold-video");
    const thrVidSave = $("btn-gpu-threshold-video-save");
    if (thrVidInputEl && thrVidSave) {
        thrVidSave.addEventListener("click", async () => {
            const mins = Number(thrVidInputEl.value);
            if (!(mins > 0)) {
                toast("Enter a video boot limit in minutes (e.g. 5).", "error");
                return;
            }
            try {
                const res = await api("/api/gpu/preferences", {
                    method: "POST",
                    body: JSON.stringify({ action: "set_threshold_video", value: mins * 60 }),
                });
                if (!res || res.ok === false) {
                    toast(`Video boot limit not saved: ${res?.error || "unknown error"}`, "error");
                    return;
                }
                log(`Video boot limit saved: ${res.boot_failure_threshold_video_s / 60} min per video pod startup (feeds the automatic cooldown).`, "ok");
                toast("Video boot limit saved.", "success");
            } catch (err) {
                toast(`Video boot limit not saved: ${err?.message || String(err)}`, "error");
            }
        });
    }

    const priceCapFields = [
        { input: "gpu-max-price-image", button: "btn-gpu-max-price-image-save", media: "image", label: "Images", key: "max_price_hr_image" },
        { input: "gpu-max-price-video", button: "btn-gpu-max-price-video-save", media: "video", label: "Videos", key: "max_price_hr_video" },
    ];
    for (const spec of priceCapFields) {
        const input = $(spec.input);
        const button = $(spec.button);
        if (!input || !button) continue;
        button.addEventListener("click", async () => {
            const cap = Number(input.value);
            if (!(cap >= 0)) {
                toast(`Enter a price cap in dollars per hour for ${spec.label.toLowerCase()} (0 = no cap).`, "error");
                return;
            }
            try {
                const res = await api("/api/gpu/preferences", {
                    method: "POST",
                    body: JSON.stringify({ action: "set_max_price", media: spec.media, value: cap, provider: state.computeProvider || "runpod_pod" }),
                });
                if (!res || res.ok === false) {
                    toast(`${spec.label} price cap not saved: ${res?.error || "unknown error"}`, "error");
                    return;
                }
                const saved = Number(res[spec.key]) || 0;
                log(`${spec.label} price guard saved (${state.computeProvider}): ${saved > 0 ? "$" + saved.toFixed(2) + "/hr - no GPU above it will be attempted" : "no cap"}.`, "ok");
                toast(`${spec.label} price cap saved.`, "success");
            } catch (err) {
                toast(`${spec.label} price cap not saved: ${err?.message || String(err)}`, "error");
            }
        });
    }

    // GPU PERFORMANCE RESET (user request 2026-09-27): wipe the reliability
    // stats + cooldowns so the app starts fresh. USER-ONLY; both files are
    // backed up first. Every GPU then becomes untested (cheapest-first).
    const resetBtn = $("btn-gpu-reset");
    if (resetBtn) {
        resetBtn.addEventListener("click", async () => {
            if (!(await askUser({
                title: "Reset ALL GPU performance data?",
                text: "This clears every GPU's reliability stats and cooldowns (both are backed up first). Auto-selection will start fresh, exploring cheapest-first.",
                confirmLabel: "Reset",
                danger: true,
            }))) return;
            try {
                const res = await api("/api/gpu/stats/reset", { method: "POST" });
                if (!res || res.ok === false) {
                    toast(`GPU reset failed: ${res?.error || "unknown error"}`, "error");
                    return;
                }
                log(`GPU performance data reset (stats backup: ${res.stats_backup || "none"}; cooldowns backup: ${res.cooldowns_backup || "none"}).`, "ok");
                toast("GPU performance data reset — starting fresh.", "success");
                state.gpus = await api("/api/gpus");
                renderGpuSelect();
                refreshGpuStats();
            } catch (err) {
                toast(`GPU reset failed: ${err?.message || String(err)}`, "error");
            }
        });
    }

    // SORT CONTROLS (user request 2026-09-24): criteria dropdown + asc/desc
    // toggle for the GPU reliability rows. Persisted in localStorage; changing
    // either re-renders the rows immediately.
    const tabImg = $("gpu-stats-tab-image");
    const tabVid = $("gpu-stats-tab-video");
    const paintMediaTabs = () => {
        if (tabImg) {
            tabImg.classList.toggle("btn-primary", gpuStatsMedia === "image");
            tabImg.classList.toggle("btn-ghost", gpuStatsMedia !== "image");
            tabImg.setAttribute("aria-selected", gpuStatsMedia === "image" ? "true" : "false");
        }
        if (tabVid) {
            tabVid.classList.toggle("btn-primary", gpuStatsMedia === "video");
            tabVid.classList.toggle("btn-ghost", gpuStatsMedia !== "video");
            tabVid.setAttribute("aria-selected", gpuStatsMedia === "video" ? "true" : "false");
        }
    };
    paintMediaTabs();
    [tabImg, tabVid].forEach((tab) => {
        if (!tab) return;
        tab.addEventListener("click", () => {
            const m = tab.dataset.media === "video" ? "video" : "image";
            if (m === gpuStatsMedia) return;
            gpuStatsMedia = m;
            localStorage.setItem("gpuStatsMedia", gpuStatsMedia);
            paintMediaTabs();
            refreshGpuStats();
        });
    });

    const sortSel = $("gpu-stats-sort");
    const sortDirBtn = $("gpu-stats-sort-dir");
    if (sortSel) {
        sortSel.value = gpuStatsSortKey;
        sortSel.addEventListener("change", () => {
            gpuStatsSortKey = sortSel.value;
            localStorage.setItem("gpuStatsSortKey", gpuStatsSortKey);
            refreshGpuStats();
        });
    }
    if (sortDirBtn) {
        const paintSortDir = () => { sortDirBtn.textContent = gpuStatsSortAsc ? "↑ Asc" : "↓ Desc"; };
        paintSortDir();
        sortDirBtn.addEventListener("click", () => {
            gpuStatsSortAsc = !gpuStatsSortAsc;
            localStorage.setItem("gpuStatsSortDir", gpuStatsSortAsc ? "asc" : "desc");
            paintSortDir();
            refreshGpuStats();
        });
    }
    // REFRESH BUTTON (2026-09-28, user request): re-fetch the reliability
    // numbers on demand (sits next to the asc/desc toggle).
    const gpuRefreshBtn = $("btn-gpu-refresh");
    if (gpuRefreshBtn) {
        gpuRefreshBtn.addEventListener("click", () => {
            refreshGpuStats();
            log("GPU reliability numbers refreshed.", "ok");
        });
    }
    // SHOW ALL / HIDE UNUSED (user report 2026-11-27, "List of GPUs"): toggle
    // between the pairs-with-stats view and the full catalog ranked by score.
    const gpuShowAllBtn = $("btn-gpu-showall");
    if (gpuShowAllBtn) {
        const paintShowAll = () => { gpuShowAllBtn.textContent = gpuStatsShowAll ? "Hide Unused" : "Show All"; };
        paintShowAll();
        gpuShowAllBtn.addEventListener("click", () => {
            gpuStatsShowAll = !gpuStatsShowAll;
            localStorage.setItem("gpuStatsShowAll", gpuStatsShowAll ? "1" : "0");
            paintShowAll();
            refreshGpuStats();
        });
    }

    // ---- GPU fallback modal (sold-out GPU) ----
    const closeGpuFallback = () => { $("gpu-fallback-overlay").hidden = true; };
    $("gpu-fallback-close").addEventListener("click", closeGpuFallback);
    $("gpu-fallback-overlay").addEventListener("click", (e) => {
        if (e.target === $("gpu-fallback-overlay")) closeGpuFallback();
    });
    $("gpu-fallback-same").addEventListener("click", () => {
        closeGpuFallback();
        startPod("same_grade");
    });
    $("gpu-fallback-cheapest").addEventListener("click", () => {
        closeGpuFallback();
        startPod("cheapest_fit");
    });

    // Mods_to_make.md line 13 (2026-09-27): the balance metric was removed from
    // the top bar — only wire the click handler when the element exists.
    const balanceEl = $("cost-balance");
    if (balanceEl) balanceEl.addEventListener("click", () => {
        if (balanceEl.textContent.includes("runpod.io")) {
            console.log("[Dashboard] Balance slot clicked — opening RunPod console (https://console.runpod.io/) in a new tab.");
            window.open("https://console.runpod.io/", "_blank");
        }
    });

    // ---- AI assistant panel (right-edge notch, full height) ----
    const panel = $("assistant-panel");
    // these four always point at the chat on screen (bindChat); a running reply keeps its own context
    let assistantHistory = firstChat().assistantHistory;
    let transcriptLines = firstChat().transcriptLines;  // full transcript incl. proposals, for the Copy button

    /* CHARACTERS & BODY TYPES (2026-09-27): the AI emits a create definition in
       several shapes — nested under "character"/"body_type", under "changes"
       (the edit shape, wrongly used on a create), or as top-level fields.
       Normalize all of them to ONE definition object so the approval card shows
       exactly what will be saved and a create never posts a blank record. */
    function extractCreateDef(action) {
        const isChar = action.type === "create_character";
        const nested = isChar ? action.character : action.body_type;
        if (nested && typeof nested === "object") return nested;
        if (action.changes && typeof action.changes === "object") return action.changes;
        const def = {};
        for (const [k, v] of Object.entries(action)) {
            if (k === "type" || k === "id" || k === "character" || k === "body_type" || k === "changes") continue;
            def[k] = v;
        }
        return def;
    }

    /* One-line human-readable summary of a proposed action (for transcripts). */
    function describeAction(action) {
        switch (action.type) {
            case "set_prompt": return `set prompt to "${action.value}"`;
            case "set_negative_prompt": return `set negative prompt to "${action.value}"`;
            case "set_seed": return `set seed to ${action.value}`;
            case "set_steps": return `set steps to ${action.value}`;
            case "set_cfg": return `set CFG to ${action.value}`;
            case "set_lora_trigger": return `set LoRA trigger to "${action.value}"`;
            case "set_lora_strength": return `set LoRA strength to ${action.value}`;
            case "set_sampler": return `set sampler to ${action.value}`;
            case "set_scheduler": return `set scheduler to ${action.value}`;
            case "set_resolution": return `set resolution to ${action.value}`;
            case "set_workflow": return `switch workflow to ${action.value}`;
            case "set_gpu": return `select GPU: ${action.value} (FORBIDDEN — the AI has no GPU control)`;
            case "add_model": return `add ${action.model_type} model from ${action.url}`;
            case "set_default_models": return "set the default model stack";
            case "use_default_models": {
                const adds = Array.isArray(action.add_models) ? action.add_models.length : 0;
                const removes = Array.isArray(action.remove_models) ? action.remove_models.length : 0;
                return `apply the default model stack${adds ? ` + ${adds} added` : ""}${removes ? ` - ${removes} removed` : ""}`;
            }
            case "add_custom_node": return `add custom node pack "${action.pack}" from ${action.url}`;
            case "propose_combos": return `build 3 combinations from the recipe library for "${action.prompt || ""}"`;
            case "use_recipe": return `use recipe ${action.value}`;
            case "save_workflow": return `save AI workflow "${action.name || ""}" to the library`;
            case "build_workflow": return `build a fresh workflow from the queued models (${action.name || "AI-composed"})`;
            case "search_civitai": return `search Civitai for "${action.query}"`;
            case "clear_models": return "clear the model list";
            case "launch_pod": return "launch the pod (starts billing)";
            case "terminate_pod": return "terminate the pod";
            case "generate": return "start a generation";
            case "enqueue_generation": return action.use_default_models
                ? "queue an image generation (default model stack)"
                : `queue an image generation (${Array.isArray(action.models) ? action.models.length : 0} model(s))`;
            case "generate_nano_banana": return "generate an image with Nano Banana";
            case "edit": {
                const eOp = String(action.op || "add").toLowerCase();
                if (action.target === "open_questions") {
                    if (eOp === "remove") return `remove an open question from '${action.section || "?"}': "${String(action.text || "").slice(0, 400)}"`;
                    if (eOp === "replace") return `update an open question in '${action.section || "?"}': "${String(action.text || "").slice(0, 200)}" -> "${String(action.new_text || "").slice(0, 200)}"`;
                    return `add an open question to '${action.section || "?"}': "${String(action.text || "").slice(0, 400)}"`;
                }
                if (eOp === "supersede") return `supersede text in ${action.target || "?"} field '${action.field || "comparisons"}': retire "${String(action.find || "").slice(0, 200)}" -> "${String(action.replace || "").slice(0, 200)}"`;
                if (action.append) return `append to ${action.target || "?"} field '${action.field || "comparisons"}': "${String(action.append).slice(0, 400)}"`;
                return `edit ${action.target || "?"}: replace "${String(action.find || "").slice(0, 400)}" with "${String(action.replace || "").slice(0, 400)}"`;
            }
            case "request_raw_access": return `request permission to view raw data (${action.scope || "recent tracking history"})`;
            case "request_visual_log": return `request permission to view the visual calibration log${action.criterion ? ` (criterion: ${action.criterion})` : ""}`;
            case "record_feedback": return `record feedback on ${action.output}`;
            case "collect_feedback": return `ask for feedback on ${action.output}`;
            case "add_listener": return `register a reactive listener: when ${(action.condition || {}).event || "?"} fires, ${action.response || "act"}`;
            case "remove_listener": return `remove listener ${action.listener_id || ""}`;
            case "create_character": return `create character "${extractCreateDef(action).name || ""}"`;
            case "edit_character": return `edit character ${action.id || ""}`;
            case "create_body_type": return `create body type "${extractCreateDef(action).name || ""}"`;
            case "edit_body_type": return `edit body type ${action.id || ""}`;
            default: return JSON.stringify(action);
        }
    }
    function setPanelOpen(open) {
        panel.classList.toggle("open", open);
        document.body.classList.toggle("panel-open", open);
        console.log(`[Dashboard] Assistant panel ${open ? "opened" : "closed"}.`);
    }
    // UI refinement (2026-09-26): the header buttons were removed from the DOM,
    // so these listeners use optional chaining — a missing element never throws.
    $("assistant-tab")?.addEventListener("click", () => setPanelOpen(true));
    $("assistant-close")?.addEventListener("click", () => setPanelOpen(false));

    // BRIDGE REGISTRATION (fix 2026-09-22): expose the init()-scoped panel
    // opener + message sender to TOP-LEVEL code (submitFeedback) so the
    // feedback-episode flow can close the viewer, open the panel, and send.
    // sendAssistantMessage is a hoisted function declaration, so referencing
    // it here (before its definition later in init) is safe.
    assistantPanelBridge = setPanelOpen;
    sendAssistantMessageBridge = sendAssistantMessage;
    // AI VISION ANALYZE PANE BRIDGE (user request 2026-09-25; REWORKED after
    // the live failure: the cards rendered in the AI panel BEHIND the viewer
    // overlay (panel z-index 100 < viewer 1000) so the user never saw them).
    // The bridge now takes an optional CONTAINER: when the Vision pane calls
    // it with its conversation element, the SAME approval-card machinery
    // (red/green diffs, approve/deny, status lines) renders INSIDE the pane —
    // no card logic duplicated, nothing hidden behind another surface.
    window.__assistantActionCardsBridge = (actions, container) => {
        const list = Array.isArray(actions) ? actions : [];
        if (!list.length) return;
        const box = container || $("assistant-messages");
        const paneCards = [];
        for (const action of list) {
            const card = renderActionCard(action);
            if (!card) continue;  // no-change proposal — skipped
            box.appendChild(card);
            if (!card.classList.contains("edit-blocked")) paneCards.push(card);
            transcriptLines.push(`   [Proposed: ${card._summary || describeAction(action)}]`);
            log(`[Frontend] Action card shown in chat: ${action.type} - ${card._summary || describeAction(action)}`);
        }
        // APPROVE ALL IN THE VISION PANE (user request 2026-09-25, Mods line 17):
        // the pane must have the SAME interface as the AI panel — a local
        // Approve All / Deny All bar for the cards it shows, with the same
        // stop-on-failure rule. Cards approved/denied individually keep their
        // own status lines; the bar only touches cards still pending.
        if (container && paneCards.length) {
            const bar = document.createElement("div");
            bar.className = "viewer-analyze-approvebar";
            const label = document.createElement("span");
            label.className = "action-note";
            label.textContent = `${paneCards.length} proposal(s) pending:`;
            const approveAll = document.createElement("button");
            approveAll.className = "btn btn-primary btn-small";
            approveAll.textContent = "Approve All";
            const denyAll = document.createElement("button");
            denyAll.className = "btn btn-ghost btn-small";
            denyAll.textContent = "Deny All";
            approveAll.addEventListener("click", async () => {
                approveAll.disabled = true;
                // CONTINUE-ON-FAILURE (session 223, 2026-09-30): one bad card must
                // never lose the rest of the batch — apply EVERY card, then
                // summarize. Failed cards stay pending for individual retry.
                let applied = 0;
                const failures = [];
                let skipped = 0;
                for (const card of paneCards) {
                    if (!pendingCards.has(card)) continue;
                    if (!card._applyAll) {
                        skipped += 1;
                        log(`Approve All SKIPPED a pending card with nothing to apply: ${card._summary || "malformed card"} — it needs an individual fix or a Deny.`, "warn");
                        continue;
                    }
                    try {
                        await card._applyAll();
                        applied += 1;
                    } catch (err) {
                        failures.push(err?.message || String(err));
                        log(`Approve All item FAILED (continuing): ${err?.message || err}`, "err");
                    }
                }
                if (failures.length || skipped) {
                    approveAll.disabled = false;
                    toast(`Approve All: ${applied} applied, ${failures.length} failed, ${skipped} skipped (nothing to apply — fix or deny those cards individually).${failures.length ? ` First error: ${failures[0]}` : ""}`, "error");
                } else {
                    toast("All proposals applied.", "success");
                }
            });
            denyAll.addEventListener("click", () => {
                for (const card of paneCards) {
                    if (!pendingCards.has(card)) continue;
                    pendingCards.delete(card);
                    card.remove();
                }
                updateActionBar();
                log("All Vision-pane proposals denied by user.");
            });
            bar.appendChild(label);
            bar.appendChild(approveAll);
            bar.appendChild(denyAll);
            container.appendChild(bar);
        }
        if (!container) setPanelOpen(true);
        box.scrollTop = box.scrollHeight;
        log(`[Dashboard] ${list.length} approval card(s) rendered ${container ? "in the AI Vision pane" : "in the AI panel"}.`, "ok");
    };

    // ---- Draggable resize (400–900 px) via the handle on the panel's left edge ----
    const resizeHandle = $("assistant-resize");
    resizeHandle.addEventListener("mousedown", (e) => {
        e.preventDefault();
        document.body.classList.add("resizing");
        const startX = e.clientX;
        const startWidth = panel.getBoundingClientRect().width;
        const onMove = (ev) => {
            // Panel is anchored to the right edge, so dragging left widens it.
            const width = Math.min(900, Math.max(400, startWidth + (startX - ev.clientX)));
            document.documentElement.style.setProperty("--ai-width", `${width}px`);
        };
        const onUp = () => {
            document.body.classList.remove("resizing");
            window.removeEventListener("mousemove", onMove);
            window.removeEventListener("mouseup", onUp);
            console.log(`[Dashboard] Assistant panel width set to ${document.documentElement.style.getPropertyValue("--ai-width")}.`);
        };
        window.addEventListener("mousemove", onMove);
        window.addEventListener("mouseup", onUp);
    });

    // Double-click the handle to snap back to the default panel width
    // (the default is now MAXIMUM — 900 px, user request 2026-08-25).
    resizeHandle.addEventListener("dblclick", () => {
        document.documentElement.style.setProperty("--ai-width", "900px");
        console.log("[Dashboard] Assistant panel width reset to the default 900 px (double-click).");
        log("Assistant panel width reset to maximum (default).");
    });

    // ---- Copy transcript button ----
    // LIVE SNAPSHOT COPY (Mods_to_make.md "Now", 2026-09-23): the transcript is
    // built from the chat DOM AT COPY TIME, so it always includes ALL messages
    // and thinking blocks — including replies and thoughts that are STILL BEING
    // STREAMED right now (their live text is captured mid-stream). Action cards
    // are included with their current status (approved/denied) text.
    function buildLiveTranscript() {
        const parts = [];
        const box = $("assistant-messages");
        for (const node of Array.from(box.children || [])) {
            const el = node._card || node;   // a card open in the large window leaves a placeholder
            if (el.classList.contains("msg-user")) {
                const t = (el.textContent || "").trim();
                if (t) parts.push(`You: ${t}`);
            } else if (el.classList.contains("assistant-thinking")) {
                const body = el.querySelector(".assistant-thinking-body");
                const t = ((body && body.textContent) || "").trim();
                if (t) parts.push(`   [Thinking]\n${t}`);
            } else if (el.classList.contains("msg-ai") && !el.classList.contains("assistant-status")) {
                const t = (el.dataset.acText || el.innerText || el.textContent || "").trim();
                if (t) parts.push(`Assistant: ${t}`);
            } else if (el.classList.contains("pw-handoff")) {
                const t = ((el.querySelector(".pw-handoff-line") || {}).textContent || "").trim();
                if (t) parts.push(`   [${t}]`);
            } else if (el.classList.contains("pw-card")) {
                el.querySelectorAll(".msg-ai").forEach((m) => {
                    const t = (m.dataset.acText || m.innerText || m.textContent || "").trim();
                    if (t) parts.push(`Plan writer: ${t}`);
                });
            } else if (el.classList.contains("action-card")) {
                const t = (el.innerText || "").trim();
                if (t) parts.push(`   [Action card]\n${t}`);
            } else if (el.classList.contains("action-status")) {
                const t = (el.textContent || "").trim();
                if (t) parts.push(`   [${t}]`);
            }
        }
        return `Comfy RunPod Dashboard — AI assistant transcript (${new Date().toLocaleString()})\n\n${parts.join("\n\n")}\n`;
    }
    $("assistant-copy")?.addEventListener("click", async () => {
        const transcript = buildLiveTranscript();
        const ok = await copyToClipboard(transcript);
        if (ok) {
            toast("Chat transcript copied to the clipboard.", "success");
            log(`Transcript copied (${transcript.length} characters, ${assistantHistory.length} entries).`);
        } else {
            toast("Copy failed — the clipboard is unavailable.", "error");
            log("Transcript copy FAILED: all clipboard methods were unavailable.", "err");
        }
    });

    // The chat fields of `state` that belong to one session.
    function chatFields(from) {
        const f = from || {};
        return {
            conversationId: f.conversationId || (crypto.randomUUID ? crypto.randomUUID() : `conv-${Date.now()}-${Math.random().toString(16).slice(2)}`),
            chatTokensTotal: f.chatTokensTotal || 0,
            lastContextTokens: f.lastContextTokens || 0,
            chatCostTotal: f.chatCostTotal || 0,
            attachCounter: f.attachCounter || 0,
            attachments: f.attachments || [],
            lastSentAttachments: f.lastSentAttachments || [],
            chatAttachments: f.chatAttachments || [],
            referenceImage: f.referenceImage || "",
            lastUserRequest: f.lastUserRequest || "",
        };
    }

    function refreshTokenLine() {
        const el = $("assistant-token-line");
        if (el) { el.textContent = ""; el.hidden = true; }
        updateTokenLine({});
    }

    // Empty the chat on screen. Never stops a reply and never talks to the backend.
    function wipeVisibleChat() {
        assistantHistory.length = 0;   // API history (sent with the next request)
        transcriptLines.length = 0;    // Copy-transcript buffer
        // INCLUDE IMAGES IN MESSAGES (user request 2026-09-27): a fresh chat has
        // no generated images, so the include-images list resets too.
        conversationInlineImages.length = 0;
        const box = $("assistant-messages");
        box.innerHTML = "";
        // Restore the fresh-chat empty state (kept in sync with index.html).
        box.appendChild(chatEmptyEl());
        // Clear any pending action cards so the panel starts truly fresh.
        const actionbar = $("assistant-actionbar");
        if (actionbar) actionbar.innerHTML = "";
        pendingCards.clear();
        // A fresh chat: new conversation id (cost tracked apart), zero totals, no attachments.
        Object.assign(state, chatFields(null));
        renderAttachTray();
        refreshTokenLine();
    }

    // ---- Clear chat button (2026-09-21): wipe the conversation and start fresh ----
    $("assistant-clear")?.addEventListener("click", () => {
        cancelRevert("chat cleared");
        if (closeEditModal) closeEditModal("chat cleared");
        // STOP this session's in-flight reply only; bump its generation so any late
        // event from the aborted request is ignored. Other sessions go on.
        const cc = visibleChat;
        cc.gen += 1;
        const _curSid = currentChatSessionId();
        const _curCtrl = activeChatRuns.get(_curSid);
        if (_curCtrl) {
            try { _curCtrl.abort(); } catch (e) { /* ignore */ }
            activeChatRuns.delete(_curSid);
        }
        syncAssistantSendButton();
        wipeVisibleChat();
        if (window.__ahControls && typeof window.__ahControls.reset === "function") window.__ahControls.reset();
        cc.loaded = true;
        // The backend's log buffer, thinking history and agent launch state for THIS session go too.
        try {
            api("/api/assistant/clear-context", { method: "POST", body: JSON.stringify({ session_id: _curSid === "default" ? "" : _curSid }) });
        } catch (e) { /* best-effort */ }
        log("Chat cleared — history, transcript, pending cards, and backend context reset.", "ok");
        toast("Chat cleared — starting fresh.", "success");
    });

    function bindChat(cc) {
        visibleChat = cc;
        assistantHistory = cc.assistantHistory;
        transcriptLines = cc.transcriptLines;
        pendingCards = cc.pendingCards;
        conversationInlineImages = cc.inlineImages;
    }

    /* Put one session's chat on screen. Returns true when it was already live in this page
       (nothing to restore), false when the caller must fill it from the saved copy (set). */
    function showChat(sid) {
        const old = firstChat();
        if (!sid) return false;
        if (old.sid === sid) return old.loaded;
        if (old.sid === "default" && !chatContexts.has(sid)) {
            chatContexts.delete("default");
            old.sid = sid;
            chatContexts.set(sid, old);
            return old.loaded;
        }
        cancelRevert("session changed");
        if (closeEditModal) closeEditModal("session switched");
        old.saved = chatFields(state);
        old.aiConfigId = typeof window.__getActiveAiConfigId === "function" ? window.__getActiveAiConfigId() : "";
        old.scrollTop = old.box.scrollTop;
        old.atBottom = old.box.scrollHeight - old.box.scrollTop - old.box.clientHeight < 90;
        sessionForms.set(old.sid, readVisibleForm());
        old.genBlock = activeGenBlock;
        old.actionsBody = activeAgentActionsBody;
        const panelList = $("chat-gen-list");
        if (panelList) old.parked.append(...panelList.children);
        const cc = chatContexts.get(sid) || newChatContext(sid);
        old.box.removeAttribute("id");
        cc.box.id = "assistant-messages";
        old.box.replaceWith(cc.box);
        bindChat(cc);
        cc.lastShown = Date.now();
        Object.assign(state, chatFields(cc.saved));
        cc.saved = null;
        const actionbar = $("assistant-actionbar");
        if (actionbar) actionbar.innerHTML = "";
        renderAttachTray();
        // its own run settings; a session with none stored keeps the form as it is, with the locked controls reset
        const form = sessionForms.get(sid) || {};
        sessionForms.delete(sid);
        writeVisibleForm(form);
        if (window.__ahControls) {
            if (form.controls) window.__ahControls.set(form.controls);
            else window.__ahControls.reset();
        }
        refreshTokenLine();
        activeGenBlock = cc.genBlock;
        activeAgentActionsBody = cc.actionsBody;
        const home = genHome(cc);
        home.append(...cc.parked.children);
        if (genPanelActive() && home.querySelector(".gen-block, .gen-progress-card, .action-card, .msg-image")) openGenPanel();
        else closeGenPanel();
        if (cc.pendingFeedback) {
            openFeedbackModal(...cc.pendingFeedback);
            cc.pendingFeedback = null;
        }
        cc.box.scrollTop = cc.atBottom ? cc.box.scrollHeight : cc.scrollTop;
        syncAssistantSendButton();
        window.dispatchEvent(new CustomEvent("ah-chat-box"));
        window.dispatchEvent(new CustomEvent("ah-session-changed"));
        freeOldChats();
        return cc.loaded;
    }

    // Keep the 8 most recent chats live; older ones that are idle and saved are read back from disk later.
    function freeOldChats() {
        const spare = Array.from(chatContexts.values())
            .filter((c) => c !== visibleChat)
            .sort((a, b) => b.lastShown - a.lastShown)
            .slice(7)
            .filter((c) => !activeChatRuns.has(c.sid) && !c.unsaved && !c.pendingCards.size && !c.parked.childElementCount && !c.pendingFeedback && !c.box.querySelector(".plan-status.sending"));
        for (const c of spare) chatContexts.delete(c.sid);
    }

    function chatSnapshot(cc) {
        const onScreen = cc === visibleChat;
        const f = onScreen ? state : (cc.saved || {});
        return {
            history: cc.assistantHistory.map((h) => ({ role: h.role, content: typeof h.content === "string" ? h.content : JSON.stringify(h.content), ...(h.mid ? { mid: h.mid } : {}) })),
            transcript: cc.transcriptLines.slice(),
            html: cc.box ? chatHtmlForSave(cc.box) : "",
            inline: cc.inlineImages.map((x) => ({ name: x.name, url: x.url })),
            meta: {
                conversation_id: f.conversationId || "",
                tokens_total: f.chatTokensTotal || 0,
                context_tokens: f.lastContextTokens || 0,
                cost_total: f.chatCostTotal || 0,
                ...(!onScreen && cc.aiConfigId ? { ai_config_id: cc.aiConfigId } : {}),
            },
        };
    }

    /* SESSIONS HOOK (After Hours Create page, 2026-12-18): lets the Sessions rail save and restore
       a WHOLE conversation — the AI's own memory (assistantHistory), the transcript, the rendered
       chat (plan cards, images) and the include-images list — so a resumed session continues
       exactly where it stopped. get() reads, set() restores, reset() starts empty, busy() says
       whether the agent is still streaming a reply (a switch must wait for it). */
    // collapse / expand of the plan writer and Nano Banana panels, delegated so it survives a restore
    window.__onChatBox((chatBox) => chatBox.addEventListener("click", (e) => {
        const head = e.target.closest(".pw-header");
        if (!head || (e.target.closest("button") && !e.target.closest(".pw-toggle"))) return;
        const card = head.closest(".pw-card");
        const collapsed = card.classList.toggle("is-collapsed");
        const btn = head.querySelector(".pw-toggle");
        if (btn) btn.textContent = collapsed ? "▸" : "▾";
    }));

    window.__chatState = {
        busy() { return activeChatRuns.size > 0; },
        busySessions() { return Array.from(activeChatRuns.keys()); },
        isSessionBusy(id) { return !!id && activeChatRuns.has(id); },
        // Stop one session's reply, also in the background; false when none is running there.
        stopReply(sid) {
            const ctrl = activeChatRuns.get(sid);
            if (!ctrl) return false;
            try { ctrl.abort(); } catch (e) { /* ignore */ }
            activeChatRuns.delete(sid);
            syncAssistantSendButton();
            return true;
        },
        syncSendButton: syncAssistantSendButton,
        get() { return chatSnapshot(firstChat()); },
        show: showChat,
        // a hidden session's live chat, for saving it; null when there is nothing safe to save
        getHidden(sid) {
            const cc = chatContexts.get(sid);
            return cc && cc !== visibleChat && cc.loaded ? Object.assign(chatSnapshot(cc), { box: cc.box }) : null;
        },
        unsavedHidden() { return Array.from(chatContexts.values()).filter((c) => c !== visibleChat && c.loaded && c.unsaved).map((c) => c.sid); },
        markUnsaved(box) { for (const c of chatContexts.values()) if (c.box === box) { c.unsaved = true; return c === visibleChat || !c.loaded ? "" : c.sid; } return ""; },
        // a session that is new: it starts from the form on screen
        dropForm(sid) { sessionForms.delete(sid); },
        markSaved(sid) { const c = chatContexts.get(sid); if (c) c.unsaved = false; },
        // the session was deleted: stop its reply and forget its chat
        drop(sid) {
            const ctrl = activeChatRuns.get(sid);
            if (ctrl) { try { ctrl.abort(); } catch (e) { /* ignore */ } activeChatRuns.delete(sid); }
            const cc = chatContexts.get(sid);
            if (cc && cc !== visibleChat) { cc.gen += 1; chatContexts.delete(sid); }
            sessionForms.delete(sid);
            syncAssistantSendButton();
        },
        set(s) {
            cancelRevert("chat restored");
            if (closeEditModal) closeEditModal("chat restored");
            const cc = firstChat();
            // cards that arrived before this chat was read from disk stay below the restored text
            const late = cc.loaded ? [] : Array.from(cc.box.children).filter((el) => !el.classList.contains("chat-empty"));
            wipeVisibleChat();
            s = s || {};
            for (const h of (Array.isArray(s.history) ? s.history : [])) {
                if (h && (h.role === "user" || h.role === "assistant")) assistantHistory.push({ role: h.role, content: String(h.content || ""), ...(h.mid ? { mid: String(h.mid) } : {}) });
            }
            for (const t of (Array.isArray(s.transcript) ? s.transcript : [])) transcriptLines.push(String(t));
            for (const x of (Array.isArray(s.inline) ? s.inline : [])) {
                if (x && x.name) conversationInlineImages.push({ name: x.name, url: x.url });
            }
            const box = $("assistant-messages");
            if (box && s.html) {
                box.innerHTML = s.html;
                // saved while editing an earlier message: nothing was deleted, so drop the dimming
                box.querySelectorAll(".msg-revert-dim").forEach((el) => el.classList.remove("msg-revert-dim"));
                // A restored card is a faithful READ-ONLY copy: its old buttons belonged to a
                // page that no longer exists, so they must never fire.
                box.querySelectorAll(".action-card").forEach((c) => c.classList.add("agent-readonly"));
                box.querySelectorAll(".action-buttons button, .action-card button").forEach((b) => { b.disabled = true; });
                restoreEditCards(box);   // view-only buttons stay usable
                // the plan writer's reply box and Run button need the page that made them
                box.querySelectorAll(".pw-input-row, .pw-run-btn").forEach((el) => { el.hidden = true; });
                if (!box.children.length) box.appendChild(chatEmptyEl());
                box.scrollTop = box.scrollHeight;
            }
            const m = s.meta || {};
            if (m.conversation_id) state.conversationId = m.conversation_id;
            state.chatTokensTotal = Number(m.tokens_total) || 0;
            state.lastContextTokens = Number(m.context_tokens) || 0;
            state.chatCostTotal = Number(m.cost_total) || 0;
            cc.aiConfigId = m.ai_config_id || "";
            cc.loaded = true;
            if (late.length) { const empty = cc.box.querySelector(":scope > .chat-empty"); if (empty) empty.remove(); cc.box.append(...late); }
            log(`[Sessions] Restored a conversation: ${assistantHistory.length} AI-memory entries, ${transcriptLines.length} transcript lines, ${conversationInlineImages.length} images.`, "ok");
        },
    };
    /* ---- Copy / Revert: nothing is deleted until the edited message is SENT ---- */
    let revertEdit = null;   // { msg, draft, attachments }

    const boxUserMessages = () => Array.from($("assistant-messages").querySelectorAll(":scope > .msg-user"));

    function setChatInput(value) {
        const inp = $("assistant-input");
        inp.value = value;
        inp.dispatchEvent(new Event("input", { bubbles: true }));
    }

    function cancelRevert(why, opts) {
        if (!revertEdit) return;
        const { draft, attachments } = revertEdit;
        revertEdit = null;
        $("assistant-messages").querySelectorAll(".msg-revert-dim").forEach((el) => el.classList.remove("msg-revert-dim"));
        document.querySelector(".msg-edit-bar")?.remove();
        if (!(opts && opts.keepInput)) setChatInput(draft);
        state.attachments = attachments;
        renderAttachTray();
        log(`[Chat] Editing an earlier message cancelled (${why}) - nothing was deleted.`);
    }

    function startRevert(msg) {
        if (activeChatRuns.has(currentChatSessionId())) {
            toast("Stop the agent or wait for its reply before editing an earlier message.", "warn");
            return;
        }
        const draft = revertEdit ? revertEdit.draft : $("assistant-input").value;
        const attachments = revertEdit ? revertEdit.attachments : state.attachments.slice();
        if (revertEdit) cancelRevert("another message picked");
        revertEdit = { msg, draft, attachments };
        for (let n = msg; n; n = n.nextElementSibling) n.classList.add("msg-revert-dim");

        // re-attach that message's own files when this app session still has them
        const numbers = Array.from(msg.querySelectorAll(":scope > .attach-tray .attach-num")).map((n) => Number(n.textContent));
        const found = (state.chatAttachments || []).filter((a) => numbers.includes(a.number));
        // the unsent draft's own files wait in revertEdit and come back on Cancel
        state.attachments = found.slice();
        renderAttachTray();
        if (numbers.length) {
            if (found.length < numbers.length) toast("Some attached pictures of that message are no longer available. Add them again if needed.", "warn");
        }

        const bar = document.createElement("div");
        bar.id = "msg-edit-bar";
        bar.className = "msg-edit-bar";
        bar.setAttribute("role", "status");
        const label = document.createElement("span");
        label.textContent = "Editing an earlier message. Sending replaces everything from that point.";
        const cancel = document.createElement("button");
        cancel.type = "button";
        cancel.className = "btn btn-ghost btn-small";
        cancel.textContent = "Cancel";
        cancel.addEventListener("click", () => cancelRevert("Cancel button"));
        bar.append(label, cancel);
        const row = document.querySelector("#assistant-panel .assistant-input-row");
        if (row) row.parentElement.insertBefore(bar, row);
        setChatInput(userMessageText(msg));
        $("assistant-input").focus();
        log(`[Chat] Editing an earlier message (message ${boxUserMessages().indexOf(msg) + 1} of ${boxUserMessages().length}); nothing is deleted until Send.`);
    }

    /* Remove the edited message and everything after it. False = nothing changed. */
    function commitRevert() {
        const msg = revertEdit.msg;
        if (!msg.isConnected) { cancelRevert("the message is no longer on screen", { keepInput: true }); return false; }
        const all = boxUserMessages();
        const users = all.map((el) => {
            let answered = false;
            let errored = false;
            for (let n = el.nextElementSibling; n && !n.classList.contains("msg-user"); n = n.nextElementSibling) {
                if (n.classList.contains("msg-err")) errored = true;
                else if (n.matches(".msg-ai, .msg-stopped, .agent-activity-fetch, .action-card, .action-group, .gen-block")) answered = true;
            }
            return { mid: el.dataset.mid || "", text: userMessageText(el), recorded: answered && !errored };
        });
        const target = all.indexOf(msg);
        const found = findRevertCut(assistantHistory, users, target);
        if (!found) {
            toast("Could not safely match that message to the AI's memory, so nothing was changed.", "error");
            log(`[Chat] Revert refused: no safe match for message ${target + 1} of ${users.length} (${assistantHistory.length} AI-memory entries).`, "warn");
            return false;
        }

        const nodes = [];
        for (let n = msg; n; n = n.nextElementSibling) nodes.push(n);
        const prev = msg.previousElementSibling;
        if (prev && prev.classList.contains("ah-day-div")) nodes.push(prev);
        const goneMids = new Set(all.slice(target).map((el) => el.dataset.mid).filter(Boolean));

        // Plan / approval cards from the removed messages must not stay approvable,
        // including the ones shown in the side panel.
        const cards = [];
        for (const n of nodes) {
            if (n.matches(".action-card")) cards.push(n);
            cards.push(...n.querySelectorAll(".action-card"));
        }
        for (const n of Array.from($("chat-gen-list")?.children || [])) {
            if (!goneMids.has(n.dataset.turnMid)) continue;
            if (n.matches(".action-card")) cards.push(n);
            cards.push(...n.querySelectorAll(".action-card"));
        }
        let denied = 0;
        for (const card of cards) {
            pendingCards.delete(card);
            if (card.dataset.approvalId && !card.classList.contains("agent-readonly")) {
                const deny = Array.from(card.querySelectorAll("button")).find((b) => /deny|cancel/i.test(b.textContent || "") && !b.disabled);
                if (deny) { deny.click(); denied += 1; }
                card.remove();
            }
        }
        // a job that is still running keeps its live progress card
        const live = activeProgressCard && activeProgressCard.root;
        for (const n of nodes) {
            if (live && n !== msg && n.contains(live)) n.classList.remove("msg-revert-dim");
            else n.remove();
        }
        updateActionBar();

        const dropped = assistantHistory.length - found.cut;
        assistantHistory.length = found.cut;
        let left = all.length - target;
        for (let i = transcriptLines.length - 1; i >= 0 && left > 0; i--) {
            if (!transcriptLines[i].startsWith("You: ")) continue;
            left -= 1;
            if (left === 0) {
                if (transcriptLines[i] === `You: ${users[target].text}`) transcriptLines.length = i;
                else log("[Chat] Revert: the transcript copy did not line up with the message; it was left as it was.", "warn");
            }
        }
        // files sent only in the removed messages are no longer part of this chat
        const goneNumbers = new Set(nodes.flatMap((n) => Array.from(n.querySelectorAll(".attach-num")).map((x) => Number(x.textContent))));
        state.chatAttachments = (state.chatAttachments || []).filter((a) => !goneNumbers.has(a.number));
        state.lastSentAttachments = [];

        revertEdit = null;
        document.querySelector(".msg-edit-bar")?.remove();
        log(`[Chat] Reverted: removed ${all.length - target} message turn(s) and ${dropped} AI-memory entries (${found.cut} kept), ${denied} waiting approval(s) denied.`, "ok");
        try { window.dispatchEvent(new CustomEvent("ah-chat-turn")); } catch (e) { /* Sessions autosave hook */ }
        return true;
    }

    (function wireUserMessageTools() {
        const box = $("assistant-messages");
        if (!box) return;
        const decorateAll = () => {
            box.querySelectorAll(":scope > .msg-user").forEach(decorateUserMessage);
            syncUserMessageTools();
        };
        // every path that adds a message (send, session restore) goes through here
        new MutationObserver(decorateAll).observe(box, { childList: true });
        decorateAll();
        box.addEventListener("click", async (e) => {
            const btn = e.target.closest("[data-msg-act]");
            const msg = btn && btn.closest(".msg-user");
            if (!msg) return;
            if (btn.dataset.msgAct === "copy") {
                const text = userMessageText(msg);
                const ok = await copyToClipboard(text);
                toast(ok ? "Message copied." : "Copy failed - the clipboard is unavailable.", ok ? "success" : "error");
                log(`[Chat] Copy message: ${ok ? "copied" : "FAILED"} (${text.length} characters).`, ok ? undefined : "err");
            } else {
                startRevert(msg);
            }
        });
        // remember which message each side-panel card was created under
        const genList = $("chat-gen-list");
        if (genList) {
            new MutationObserver((records) => {
                const users = boxUserMessages();
                const mid = users.length ? users[users.length - 1].dataset.mid : "";
                if (!mid) return;
                for (const r of records) for (const n of r.addedNodes) {
                    if (n.nodeType === 1 && !n.dataset.turnMid) n.dataset.turnMid = mid;
                }
            }).observe(genList, { childList: true });
        }
    })();

    window.dispatchEvent(new CustomEvent("ah-chat-state-ready"));

    // ---- Clear Current Generations button (report 2026-11-24) ----
    // A DEDICATED clear for the side panel (the chat's own Clear no longer
    // touches it). It empties the panel and closes it, but leaves a RUNNING job
    // ALONE — the pod keeps working and its live progress card re-appears on the
    // next progress update. The live-generation pointers are reset so a removed
    // card is never updated after it is gone.
    $("btn-gen-clear")?.addEventListener("click", () => {
        clearGenerationPanel();
        log("Current Generations panel cleared — the running job is left alone.", "ok");
        toast("Generations panel cleared.", "success");
    });

    // ---- Multi-line input: grows to 5 lines then scrolls; Enter sends ----
    const chatInput = $("assistant-input");
    const INPUT_MAX_HEIGHT = 200;  // ~10 lines
    function autoGrowInput() {
        chatInput.style.height = "auto";
        chatInput.style.height = `${Math.min(chatInput.scrollHeight, INPUT_MAX_HEIGHT)}px`;
        // Scrollbar only when the text actually exceeds the 10-line cap.
        chatInput.style.overflowY = chatInput.scrollHeight > INPUT_MAX_HEIGHT ? "auto" : "hidden";
    }
    chatInput.addEventListener("input", autoGrowInput);

    /* Build one red/green diff pair. The RED side is read-only (it reports what
       already exists); the GREEN side is editable — Approve applies it.
       `edits` collects getter functions so Approve applies the EDITED values. */
    const DIFF_MAX_HEIGHT = 360;  // ~20 lines; beyond this the box scrolls
    let pendingCards = firstChat().pendingCards;  // cards awaiting Approve/Deny

    /* SIDE-BY-SIDE TEXT EDITS (2026-12-30): old text left, new editable text right, changed words
       marked. A textarea cannot colour words, so a hidden-text copy ("mirror") sits behind it and
       carries the marks; the mirror also gives the box its height, so no script sizing is needed. */
    function diffWordParts(oldText, newText) {
        const a = String(oldText).split(/(\s+)/).filter(Boolean);
        const b = String(newText).split(/(\s+)/).filter(Boolean);
        const keepA = new Array(a.length).fill(false);
        const keepB = new Array(b.length).fill(false);
        let start = 0;
        while (start < a.length && start < b.length && a[start] === b[start]) { keepA[start] = keepB[start] = true; start++; }
        let endA = a.length;
        let endB = b.length;
        while (endA > start && endB > start && a[endA - 1] === b[endB - 1]) { endA--; endB--; keepA[endA] = keepB[endB] = true; }
        const n = endA - start;
        const m = endB - start;
        // Very large rewrites are left fully marked rather than compared word by word.
        if (n > 0 && m > 0 && n * m <= 4000000) {
            const w = m + 1;
            const L = new Uint16Array((n + 1) * w);
            for (let i = n - 1; i >= 0; i--) {
                for (let j = m - 1; j >= 0; j--) {
                    L[i * w + j] = a[start + i] === b[start + j] ? L[(i + 1) * w + j + 1] + 1 : Math.max(L[(i + 1) * w + j], L[i * w + j + 1]);
                }
            }
            for (let i = 0, j = 0; i < n && j < m;) {
                if (a[start + i] === b[start + j]) { keepA[start + i] = keepB[start + j] = true; i++; j++; }
                else if (L[(i + 1) * w + j] >= L[i * w + j + 1]) i++;
                else j++;
            }
        }
        const parts = (tokens, keep) => {
            const out = [];
            tokens.forEach((t, i) => {
                // a space between two changed words is marked too, so neighbours read as ONE run
                const word = (k) => k >= 0 && k < tokens.length && !keep[k] && tokens[k].trim() !== "";
                const changed = t.trim() !== "" ? !keep[i] : word(i - 1) && word(i + 1);
                const last = out[out.length - 1];
                if (last && last.changed === changed) last.text += t;
                else out.push({ text: t, changed });
            });
            return out;
        };
        return { a: parts(a, keepA), b: parts(b, keepB) };
    }

    function paintDiff(delEl, mirrorEl, oldText, newText) {
        const both = !!delEl && oldText.trim() !== "" && newText.trim() !== "";
        const d = both ? diffWordParts(oldText, newText) : null;
        const fill = (el, parts, plain) => {
            if (!el) return;
            el.textContent = "";
            for (const p of (parts || [{ text: plain, changed: false }])) {
                if (!p.changed) { el.appendChild(document.createTextNode(p.text)); continue; }
                const mark = document.createElement("mark");
                mark.className = "diff-mark";
                mark.textContent = p.text;
                el.appendChild(mark);
            }
        };
        fill(delEl, d && d.a, oldText);
        fill(mirrorEl, d && d.b, newText);
        // a trailing line break needs a character after it, or the mirror is one line short
        if (mirrorEl) mirrorEl.appendChild(document.createTextNode("\u200b"));
    }

    /* Buttons that only LOOK (Show details / Show all / Expand) carry data-edit-view and are served
       by one delegated listener, so they also work on a reopened (saved as HTML) chat. */
    const reducedMotion = () => !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);

    function toggleEditDetails(sec, btn) {
        const body = sec.querySelector(".edit-sec-body");
        const opening = !sec.classList.contains("open");
        btn.textContent = opening ? "Hide details" : "Show details";
        btn.setAttribute("aria-expanded", String(opening));
        if (body && body._anim) body._anim.cancel();
        if (!body || reducedMotion() || !body.animate) { sec.classList.toggle("open", opening); return; }
        if (opening) sec.classList.add("open");
        const full = body.scrollHeight;
        const shut = { height: "0px", opacity: 0, paddingTop: "0px", paddingBottom: "0px" };
        const open = { height: `${full}px`, opacity: 1 };
        body.style.overflow = "hidden";
        const anim = body.animate(opening ? [shut, open] : [open, shut], { duration: 220, easing: "ease" });
        body._anim = anim;
        anim.onfinish = () => { body.style.overflow = ""; body._anim = null; if (!opening) sec.classList.remove("open"); };
        anim.oncancel = () => { body.style.overflow = ""; };
    }

    /* THE LARGE WINDOW (2026-12-31). The card itself moves into the window (same node, same
       buttons, same live state); a same-height placeholder holds its place in the chat and the card
       goes back there on close. Nothing is copied or redrawn. */
    let closeEditModal = null;
    /* Moving a node loses its scroll positions and keyboard focus: remember them, then put back. */
    function keepCardView(card) {
        const scrolls = Array.from(card.querySelectorAll("*")).filter((el) => el.scrollTop || el.scrollLeft || (el.clientHeight && el.scrollHeight > el.clientHeight + 1))
            .map((el) => [el, el.scrollTop, el.scrollLeft]);
        const active = card.contains(document.activeElement) ? document.activeElement : null;
        return () => {
            scrolls.forEach(([el, top, left]) => { el.scrollTop = top; el.scrollLeft = left; });
            if (active) active.focus({ preventScroll: true });
        };
    }

    function openEditModal(sec, opener) {
        if (closeEditModal) return;
        const card = sec.closest(".action-card");
        if (!card || !card.parentNode) return;
        const mk = (tag, cls, text) => {
            const el = document.createElement(tag);
            if (cls) el.className = cls;
            if (text !== undefined) el.textContent = text;
            return el;
        };
        const cardTitle = card.querySelector(":scope > .action-title > span:last-child");
        const name = cardTitle ? cardTitle.textContent : "Proposed change";
        const overlay = mk("div", "edit-modal-overlay");
        const modal = mk("div", "edit-modal");
        modal.setAttribute("role", "dialog");
        modal.setAttribute("aria-modal", "true");
        modal.setAttribute("aria-label", name);
        const head = mk("div", "edit-modal-head");
        const closeBtn = mk("button", "edit-modal-close", "\u2715");
        closeBtn.type = "button";
        closeBtn.title = "Close (Esc)";
        closeBtn.setAttribute("aria-label", "Close");
        head.append(mk("span", "edit-modal-title", "Expanded view"), closeBtn);
        const body = mk("div", "edit-modal-body");
        // a chat card keeps its chat look (ah_create.css); a card from the side panel keeps its own
        if (card.closest("#assistant-messages")) body.id = "edit-modal-body";
        modal.append(head, body);
        overlay.appendChild(modal);

        const home = mk("div", "edit-card-home");
        home._card = card;   // chatHtmlForSave and the transcript read the card through this
        home.style.height = `${card.offsetHeight}px`;
        home.style.margin = getComputedStyle(card).margin;
        if (card.dataset.ahT !== undefined) home.dataset.ahT = card.dataset.ahT;
        const restoreView = keepCardView(card);
        document.body.appendChild(overlay);
        card.before(home);
        body.appendChild(card);
        document.documentElement.classList.add("edit-modal-open");
        restoreView();

        const secs = Array.from(card.querySelectorAll(".edit-sec"));
        const decidedAtOpen = new Set(secs.filter((s) => s.classList.contains("resolved")));
        let shownFail = null;
        // Closes by itself only when a decision really lands; a failed apply keeps the window open.
        const cardWatch = new MutationObserver(() => {
            const fresh = secs.filter((s) => s.classList.contains("resolved") && !decidedAtOpen.has(s));
            if (fresh.length && (fresh.includes(sec) || secs.every((s) => s.classList.contains("resolved")))) {
                close(`decided: ${fresh.map((s) => s.dataset.decision).join(", ")}`);
                return;
            }
            const fail = card.querySelector(".edit-confirm.fail");
            const why = fail ? fail.textContent : null;
            if (fail && why !== shownFail) {
                fail.scrollIntoView({ block: "nearest" });
                log(`[EditCard] The change failed; the window stays open with Retry: "${name}".`);
            }
            shownFail = why;
        });
        // The chat was switched, cleared or redrawn under the window: its place is gone.
        const homeWatch = new MutationObserver(() => { if (!home.isConnected) close("the chat was replaced"); });

        const onKey = (e) => {
            if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close("Esc"); return; }
            if (e.key !== "Tab") return;
            const stops = Array.from(modal.querySelectorAll("button, textarea, input, select, summary, a[href]"))
                .filter((el) => !el.disabled && el.getClientRects().length);
            if (!stops.length) return;
            const first = stops[0];
            const last = stops[stops.length - 1];
            if (!modal.contains(document.activeElement) || (e.shiftKey && document.activeElement === first)) { e.preventDefault(); (e.shiftKey ? last : first).focus(); }
            else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
        };
        const close = (why) => {
            if (!closeEditModal) return;
            closeEditModal = null;
            cardWatch.disconnect();
            homeWatch.disconnect();
            document.removeEventListener("keydown", onKey, true);
            document.documentElement.classList.remove("edit-modal-open");
            if (home.isConnected) {
                const restore = keepCardView(card);
                home.replaceWith(card);
                restoreView();   // boxes too tall to scroll in the window get their old position back
                restore();       // anything scrolled in the window keeps that position
                // back to Expand; after a decision that button is folded away, so use the note's button
                const back = opener.getClientRects().length ? opener : card.querySelector(".edit-confirm button");
                if (back && back.offsetParent) back.focus({ preventScroll: true });
            } else {
                card.remove();   // the chat it belonged to is gone
            }
            overlay.remove();
            log(`[EditCard] Large window closed (${why || "asked"}): "${name}".`);
        };
        closeEditModal = close;
        closeBtn.addEventListener("click", () => close("close button"));
        overlay.addEventListener("mousedown", (e) => { if (e.target === overlay) close("backdrop"); });
        document.addEventListener("keydown", onKey, true);
        cardWatch.observe(card, { subtree: true, childList: true, attributes: true, attributeFilter: ["class"] });
        homeWatch.observe(document.body, { childList: true, subtree: true });
        overlay.offsetHeight;   // lets the fade-in run
        overlay.classList.add("show");
        const area = sec.querySelector("textarea.diff-edit-area.add");
        (area && !area.readOnly && !area.disabled && area.getClientRects().length ? area : closeBtn).focus({ preventScroll: true });
        log(`[EditCard] Large window opened with the real card: "${name}".`);
    }

    document.addEventListener("click", (e) => {
        const btn = e.target.closest && e.target.closest("[data-edit-view]");
        if (!btn) return;
        const sec = btn.closest(".edit-sec");
        if (!sec) return;
        const what = btn.dataset.editView;
        if (what === "details") toggleEditDetails(sec, btn);
        else if (what === "expand") openEditModal(sec, btn);
        else if (what === "fold") {
            // older saved chats fold the red box itself
            const old = !sec.querySelector(".edit-compare") && btn.parentElement.querySelector(".edit-text");
            const open = old ? !old.classList.toggle("folded") : sec.querySelector(".edit-compare").classList.toggle("expanded");
            if (open) btn.dataset.fold = btn.textContent;
            btn.textContent = open ? "Show less" : (btn.dataset.fold || "Show all");
        }
    });
    // the two sides of a comparison scroll together
    document.addEventListener("scroll", (e) => {
        const from = e.target;
        if (!from || !from.classList || !from.classList.contains("edit-scroll")) return;
        if (from._synced) { from._synced = false; return; }
        const range = from.scrollHeight - from.clientHeight;
        if (range <= 0) return;
        for (const to of from.closest(".edit-compare").querySelectorAll(".edit-scroll")) {
            if (to === from) continue;
            const top = Math.round((from.scrollTop / range) * (to.scrollHeight - to.clientHeight));
            if (Math.abs(to.scrollTop - top) > 1) { to._synced = true; to.scrollTop = top; }
        }
    }, true);

    /* SAVING A CHAT (2026-12-30): innerHTML drops whatever was typed into text boxes, so a saved
       card came back with an empty new-text box. Write the live values into an inert copy first;
       serialising that copy also keeps the text escaped. */
    function chatHtmlForSave(box) {
        const inert = document.implementation.createHTMLDocument("");
        const copy = inert.importNode(box, true);
        writeFieldValues(box, copy);
        copy.querySelectorAll(".ac-skel").forEach((el) => el.remove());   // a half-written card is not saved
        // a card shown in the large window is saved in its own place in the chat, not the placeholder
        const spots = copy.querySelectorAll(".edit-card-home");
        box.querySelectorAll(".edit-card-home").forEach((home, i) => {
            if (!home._card) return;
            const card = inert.importNode(home._card, true);
            writeFieldValues(home._card, card);
            spots[i].replaceWith(card);
        });
        return copy.innerHTML;
    }

    function writeFieldValues(box, copy) {
        const live = box.querySelectorAll(".action-card textarea, .action-card input, .action-card select");
        const dup = copy.querySelectorAll(".action-card textarea, .action-card input, .action-card select");
        live.forEach((el, i) => {
            const out = dup[i];
            if (!out) return;
            if (el.tagName === "TEXTAREA") {
                // the HTML parser swallows one leading line break, so give it a spare
                out.textContent = (el.value.startsWith("\n") ? "\n" : "") + el.value;
                out.dataset.saved = "1";
            } else if (el.tagName === "SELECT") {
                Array.from(out.options).forEach((o, k) => o.toggleAttribute("selected", k === el.selectedIndex));
            } else if (el.type === "checkbox" || el.type === "radio") {
                out.toggleAttribute("checked", el.checked);
            } else if (el.type !== "file" && el.type !== "password") {
                out.setAttribute("value", el.value);
            }
        });
    }

    function restoreEditCards(box) {
        // chats saved before 2026-12-30: mark their view buttons so the delegated listener finds them
        box.querySelectorAll(".edit-confirm-acts .edit-fold-toggle:not([data-edit-view])").forEach((b) => { b.dataset.editView = "details"; });
        box.querySelectorAll(".edit-block > .edit-fold-toggle:not([data-edit-view])").forEach((b) => { b.dataset.editView = "fold"; });
        box.querySelectorAll("[data-edit-view]").forEach((b) => { b.disabled = false; });
        box.querySelectorAll(".edit-sec textarea.diff-edit-area.add").forEach((area) => {
            area.readOnly = true;
            const block = area.closest(".edit-block");
            if (area.dataset.saved || area.value || !block || block.hidden || block.querySelector(".edit-lost-note")) return;
            const note = document.createElement("div");
            note.className = "edit-lost-note";
            note.textContent = "The new text was not saved with this older chat.";
            block.appendChild(note);
        });
        box.querySelectorAll(".action-card:not(.plan-card):not(.plan-dropped-card)").forEach((card) => {
            const secs = Array.from(card.querySelectorAll(".edit-sec"));
            const row = card.querySelector(".action-buttons");
            const undecided = secs.length
                ? secs.some((sc) => !sc.classList.contains("resolved"))
                : (!!row && row.style.display !== "none" && !card.querySelector(".action-status.ok, .action-status.no"));
            if (!undecided || card.querySelector(".edit-stale-note")) return;
            const note = document.createElement("div");
            note.className = "edit-stale-note";
            note.textContent = "This is from an earlier visit, so its buttons are switched off. Ask the AI to propose it again.";
            card.appendChild(note);
        });
    }

    /* GROUP BAR STATE (user request 2026-09-27): when every card in a reply's
       action-group has been resolved (approved or denied individually), the
       group's Approve All / Deny All buttons DISABLE so the user can see the
       batch is complete. */
    function updateGroupBar(group) {
        if (!group || !group._bar) return;
        const pending = group._cards.filter((c) => (group._chat || visibleChat).pendingCards.has(c));
        if (pending.length === 0) {
            group._bar.approveAll.disabled = true;
            group._bar.denyAll.disabled = true;
            // Mods_to_make.md line 9 (2026-09-27): once EVERY proposal in this
            // reply is resolved, the batch bar DISAPPEARS entirely. It used to
            // only grey out, which the user read as "nothing happened".
            if (group._bar.bar) group._bar.bar.style.display = "none";
        } else {
            group._bar.label.textContent = `${pending.length} proposal(s) pending in this reply:`;
        }
    }

    /* EDIT-CARD SECTION (redesign 2026-12-21). One proposed text change, drawn as a plain-English
       block: a heading that says what happens (Add / Change / Remove), the removed text in red
       (folded when long), the new text in green (editable in place), and Approve / Edit / Reject.
       After a decision the block becomes a compact confirmation card (Show details reveals the diff).
       `opts` (all optional): { mode, title, keepGetter }. mode is worked out from the values when
       not given: no current text = add, empty new text = remove, otherwise change. */
    function addEditableDiff(card, edits, key, currentLabel, currentValue, newLabel, newValue, applyPair, multiline = true, opts = {}) {
        card._remaining = (card._remaining || 0) + 1;
        // the proposal behind this card (the click handlers below name it in their log lines)
        const action = card._action || { type: "edit" };
        const curText = String(currentValue ?? "");
        const newText = String(newValue ?? "");
        const hasCur = curText.trim() !== "";
        const startMode = opts.fixedMode || opts.mode || (!hasCur ? "add" : (newText.trim() === "" ? "remove" : "change"));
        const VERB = { add: "Add", change: "Change", remove: "Remove" };
        const sec = document.createElement("div");
        sec.className = "edit-sec";
        sec.dataset.mode = startMode;

        const head = document.createElement("div");
        head.className = "edit-sec-head";
        const badge = document.createElement("span");
        badge.className = "edit-badge";
        const headTitle = document.createElement("span");
        headTitle.className = "edit-sec-title";
        const headState = document.createElement("span");
        headState.className = "edit-sec-state";
        head.appendChild(badge);
        head.appendChild(headTitle);
        head.appendChild(headState);
        sec.appendChild(head);
        const setHead = (mode) => {
            sec.dataset.mode = mode;
            badge.textContent = VERB[mode] || "Change";
            headTitle.textContent = opts.title || (hasCur ? currentLabel : newLabel);
        };
        setHead(startMode);

        const body = document.createElement("div");
        body.className = "edit-sec-body";
        sec.appendChild(body);

        // --- comparison: old text left on red, new editable text right on green ---
        const tools = document.createElement("div");
        tools.className = "edit-tools";
        const expand = document.createElement("button");
        expand.type = "button";
        expand.className = "edit-fold-toggle edit-expand";
        expand.dataset.editView = "expand";
        expand.textContent = "\u2922 Expand";
        expand.title = "Open this card in a large window";
        tools.appendChild(expand);
        body.appendChild(tools);
        const compare = document.createElement("div");
        compare.className = "edit-compare";
        body.appendChild(compare);
        const scroller = (el) => {
            const sc = document.createElement("div");
            sc.className = "edit-scroll";
            sc.appendChild(el);
            return sc;
        };

        let delBox = null;
        if (hasCur) {
            const wrapDel = document.createElement("div");
            wrapDel.className = "edit-block del";
            const labelDel = document.createElement("div");
            labelDel.className = "diff-edit-label del";
            labelDel.textContent = startMode === "remove" ? "Will be removed" : "Currently says";
            delBox = document.createElement("div");
            delBox.className = "diff-edit-area del edit-text";
            delBox.textContent = curText;
            wrapDel.appendChild(labelDel);
            wrapDel.appendChild(scroller(delBox));
            compare.appendChild(wrapDel);
        }

        const wrapAdd = document.createElement("div");
        wrapAdd.className = "edit-block add";
        const labelAdd = document.createElement("div");
        labelAdd.className = "diff-edit-label add";
        const stack = document.createElement("div");
        stack.className = "edit-stack";
        const mirror = document.createElement("div");
        mirror.className = "diff-edit-area add edit-mirror";
        mirror.setAttribute("aria-hidden", "true");
        const addArea = document.createElement("textarea");
        addArea.className = "diff-edit-area add";
        addArea.value = newText;
        addArea.rows = 1;
        addArea.setAttribute("aria-label", newLabel || "New text");
        stack.appendChild(mirror);
        stack.appendChild(addArea);
        wrapAdd.appendChild(labelAdd);
        wrapAdd.appendChild(scroller(stack));
        compare.appendChild(wrapAdd);
        const nLines = Math.max(curText.split("\n").length, newText.split("\n").length);
        const nChars = Math.max(curText.length, newText.length);
        if (nLines > 6 || nChars > 480) {
            const more = document.createElement("button");
            more.type = "button";
            more.className = "edit-fold-toggle";
            more.dataset.editView = "fold";
            more.textContent = `Show all (${nLines > 6 ? nLines + " lines" : nChars + " characters"})`;
            body.appendChild(more);
        }
        const removeNote = document.createElement("div");
        removeNote.className = "edit-remove-note";
        removeNote.textContent = opts.fixedMode === "remove"
            ? "Approving removes this entry. Press Edit only if the text above needs correcting so it matches exactly."
            : "Nothing replaces it: approving deletes this text. Press Edit to type replacement text instead.";
        body.appendChild(removeNote);
        const syncAddVisibility = () => {
            const emptyNew = addArea.value.trim() === "";
            const removing = hasCur && (emptyNew || opts.fixedMode === "remove") && !sec._editing;
            wrapAdd.hidden = removing;
            removeNote.hidden = !removing;
            // one column for a pure add, a pure removal and short one-line values
            const short = !multiline && curText.length <= 60 && addArea.value.length <= 60;
            compare.classList.toggle("single", !hasCur || removing || short);
            labelAdd.textContent = opts.fixedMode === "remove" ? "Exact text to remove (you can edit it)" : ((hasCur ? "Will say instead" : "New text") + " (you can edit it)");
            if (!opts.fixedMode) setHead(!hasCur ? "add" : (emptyNew ? "remove" : "change"));
            // a removal shows nothing to compare against, so no word marks there
            paintDiff(delBox, mirror, curText, (removing || opts.fixedMode === "remove") ? "" : addArea.value);
            if (opts.fixedMode === "remove") paintDiff(null, mirror, "", addArea.value);
        };
        syncAddVisibility();
        addArea.addEventListener("input", syncAddVisibility);
        edits[key] = () => addArea.value;

        // --- buttons: Approve / Edit / Reject ---
        const btns = document.createElement("div");
        btns.className = "action-buttons edit-buttons";
        const approve = document.createElement("button");
        approve.className = "btn btn-primary btn-small";
        approve.textContent = "Approve";
        const editBtn = document.createElement("button");
        editBtn.className = "btn btn-small edit-edit-btn";
        editBtn.textContent = "Edit";
        const deny = document.createElement("button");
        deny.className = "btn btn-ghost btn-small";
        deny.textContent = "Reject";
        btns.appendChild(approve);
        btns.appendChild(editBtn);
        btns.appendChild(deny);
        body.appendChild(btns);
        card.appendChild(sec);
        editBtn.addEventListener("click", () => {
            sec._editing = true;
            syncAddVisibility();
            addArea.focus();
        });

        /* The decision stays visible as a permanent status chip (it also feeds the copied
           transcript and the plan sheet's "denied" check, which looks for .action-status). */
        let statusEl = null;
        const setStatus = (kind, text) => {
            if (!statusEl) {
                statusEl = document.createElement("span");
                headState.appendChild(statusEl);
            }
            statusEl.className = `action-status ${kind}`;
            statusEl.textContent = text;
        };
        /* CONFIRMATION CARD (2026-12-21): after a decision the block turns into a compact card that
           stays in the chat: what happened, the first line of the text, and a "Show details" toggle
           that reveals the full diff. A failed apply gets a red card with the reason and Retry. */
        let conf = null;
        const firstLine = (t) => {
            const l = String(t || "").split("\n").map((x) => x.trim()).find(Boolean) || "";
            return l.length > 150 ? l.slice(0, 147) + "…" : l;
        };
        const fileLbl = (card._editMeta && card._editMeta.fileLabel) || opts.title || newLabel || currentLabel || "your notes";
        const confHeadline = (kind) => {
            const mode = sec.dataset.mode;
            if (kind === "no") return `Nothing changed in ${fileLbl}`;
            if (kind === "fail") return "Could not apply this change";
            if (!card._editMeta) return `Applied: ${fileLbl}`;
            return mode === "remove" ? `Removed from ${fileLbl}` : (mode === "add" ? `Added to ${fileLbl}` : `Changed in ${fileLbl}`);
        };
        const drawConfirm = (kind, reason) => {
            if (!conf) {
                conf = document.createElement("div");
                sec.insertBefore(conf, body);
            }
            conf.className = `edit-confirm ${kind}`;
            conf.textContent = "";
            const ico = document.createElement("span");
            ico.className = "edit-confirm-ico";
            ico.setAttribute("aria-hidden", "true");
            ico.textContent = kind === "ok" ? "\u2713" : (kind === "fail" ? "!" : "\u2715");
            const col = document.createElement("div");
            col.className = "edit-confirm-col";
            const word = document.createElement("div");
            word.className = "edit-confirm-word";
            word.textContent = kind === "ok" ? "Approved" : (kind === "fail" ? "Failed" : "Rejected");
            const hl = document.createElement("div");
            hl.className = "edit-confirm-head";
            hl.textContent = confHeadline(kind);
            col.appendChild(word);
            col.appendChild(hl);
            const sub = kind === "fail" ? (reason || "") : firstLine(sec.dataset.mode === "remove" ? curText : (addArea.value || curText));
            if (sub) {
                const pv = document.createElement("div");
                pv.className = "edit-confirm-sub";
                pv.textContent = sub;
                col.appendChild(pv);
            }
            const acts = document.createElement("div");
            acts.className = "edit-confirm-acts";
            if (kind === "fail") {
                const retry = document.createElement("button");
                retry.type = "button";
                retry.className = "btn btn-primary btn-small";
                retry.textContent = "Retry";
                retry.addEventListener("click", () => approve.click());
                acts.appendChild(retry);
            }
            const tog = document.createElement("button");
            tog.type = "button";
            tog.className = "edit-fold-toggle";
            tog.dataset.editView = "details";
            const isOpen = sec.classList.contains("open");
            tog.textContent = sec.classList.contains("open") ? "Hide details" : "Show details";
            tog.setAttribute("aria-expanded", String(isOpen));
            // a failed card keeps its comparison on screen, so it needs no toggle
            if (kind !== "fail") acts.appendChild(tog);
            col.appendChild(acts);
            conf.appendChild(ico);
            conf.appendChild(col);
            if (!reducedMotion() && conf.animate) conf.animate([{ opacity: 0, transform: "translateY(-6px)" }, { opacity: 1, transform: "none" }], { duration: 240, easing: "ease-out" });
            log(`[EditCard] Confirmation note drawn (${kind}): "${confHeadline(kind)}" for ${fileLbl}.`);
        };
        const collapseTo = (kind, text) => {
            sec.classList.remove("failed");
            sec.classList.add("resolved");
            sec.dataset.decision = kind;
            setStatus(kind, text);
            addArea.disabled = true;
            btns.style.display = "none";
            drawConfirm(kind);
        };
        // Used by the card's Approve All: draw the approved state without re-applying anything.
        sec._markDecided = (kind) => {
            if (sec.classList.contains("resolved")) return;
            collapseTo(kind, kind === "ok" ? "✓ Approved and applied" : "✕ Rejected");
        };
        sec._markFail = (m) => {
            sec.classList.add("failed");
            sec.dataset.decision = "fail";
            drawConfirm("fail", m);
        };

        const resolve = (approved) => {
            approve.disabled = true;
            deny.disabled = true;
            collapseTo(approved ? "ok" : "no", approved ? "✓ Approved and applied" : "✕ Rejected");
            if (approved) { toast("✓ Edit approved and saved.", "success"); } else { toast("Edit rejected."); }
            if (approved) card.classList.add("approved");
            transcriptLines.push(`   [${approved ? "APPROVED" : "DENIED"}: ${card._summary || describeAction(action)}]`);
            log(`[Frontend] Action card ${approved ? "APPROVED" : "DENIED"} by the user: ${action.type} - ${card._summary || describeAction(action)}`);
            card._remaining -= 1;
            if (card._remaining <= 0) {
                pendingCards.delete(card);
                updateActionBar();
                if (card.classList.contains("edit-card")) card.classList.add("edit-done");
            }
            // Hide the reply's Approve All / Deny All once every card is resolved.
            updateGroupBar(card._group);
        };

        approve.addEventListener("click", async () => {
            approve.disabled = true;
            deny.disabled = true;
            editBtn.disabled = true;
            try {
                const msg = await applyPair(addArea.value);
                log(`Assistant edit approved: ${action.type}/${key} — ${msg || "done"}`, "ok");
            } catch (err) {
                const m = err?.message || String(err);
                log(`Assistant edit FAILED: ${action.type}/${key} — ${m}`, "err");
                sec.classList.add("failed");
                sec.dataset.decision = "fail";
                drawConfirm("fail", m);
                toast(`Apply failed: ${m}`, "error");
                approve.disabled = false;
                deny.disabled = false;
                editBtn.disabled = false;
                return;
            }
            resolve(true);
        });
        deny.addEventListener("click", () => resolve(false));
    }

    /* Render one proposed action as an approval card. EVERY value is shown as
       an editable red/green pair — Approve applies the edited values. */
    /* Per-action-type icon for proposal cards (UI refinement 2026-09-26). */
    function _actionIcon(type) {
        switch (type) {
            case "edit": return "✎";
            case "save_reference": return "⭐";
            case "add_model": return "📦";
            case "set_default_models": return "📚";
            case "use_default_models": return "📚";
            case "add_custom_node": return "🧩";
            case "search_civitai": return "🔍";
            case "set_prompt": return "✎";
            case "set_negative_prompt": return "🚫";
            case "set_workflow": return "🧩";
            case "request_visual_log": return "👁";
            default: return "•";
        }
    }

    /* Plain-English description of an `edit` proposal: what it does (Add / Change / Remove),
       which file it touches, and why. Used for the card heading and the file label. */
    function editCardMeta(action) {
        const target = String(action.target || "");
        const op = String(action.op || "").toLowerCase();
        const fileLabel = target === "guidelines" ? "Your preferences"
            : target === "knowledge" ? "Knowledge"
            : target === "taste_profile" ? "Visual taste profile"
            : target === "open_questions" ? "Experiment ideas"
            : target === "prompt_template" ? "Prompt template"
            : target === "system_rules" ? "System rules"
            : target.startsWith("model:") ? `Model notes: ${target.slice(6)}`
            : target || "Unknown file";
        let verb;
        if (target === "open_questions") verb = op === "remove" ? "Remove" : (op === "replace" ? "Change" : "Add");
        else if (op === "supersede") verb = String(action.replace || "").trim() ? "Change" : "Remove";
        else if (String(action.append || "").trim()) verb = "Add";
        else if (!String(action.find || "").trim()) verb = "Add";
        else if (!String(action.replace || "").trim()) verb = "Remove";
        else verb = "Change";
        const thing = target === "open_questions" ? "an experiment idea" : "a note";
        const prep = verb === "Add" ? "to" : (verb === "Remove" ? "from" : "in");
        return {
            verb,
            fileLabel,
            heading: `${verb} ${thing} ${prep} ${fileLabel}`,
            icon: verb === "Add" ? "＋" : (verb === "Remove" ? "−" : "✎"),
            why: String(action.reason || action.why || action.rationale || "").trim(),
        };
    }

    const _proposedDefaultSets = new Set();
    function _proposeDefaultSet(action) {
        const key = JSON.stringify(action);
        if (_proposedDefaultSets.has(key)) return;  // the same reply re-rendered: do not propose twice
        _proposedDefaultSets.add(key);
        const isVideo = action.type === "set_video_default_models";
        const n = Array.isArray(action.models) ? action.models.length : 0;
        log(`[DefaultModels] The AI proposed a ${isVideo ? "video" : "image"} default set change (${n} model(s)${isVideo ? ", " + (action.model_choice || "no model choice") : ""}); sending it to the approval card instead of a normal action card.`);
        api("/api/default-models/propose", {
            method: "POST",
            body: JSON.stringify({
                kind: isVideo ? "video" : "image",
                models: Array.isArray(action.models) ? action.models : [],
                model_choice: action.model_choice || null,
                reason: action.reason || "",
            }),
        }).then((res) => {
            if (!res || !res.ok) throw new Error((res && (res.error || res.detail)) || "the proposal was refused");
            log(`[DefaultModels] Approval card requested: ${res.proposal && res.proposal.label || "default set"} (proposal ${res.proposal && res.proposal.id}).`);
        }).catch((err) => {
            log(`[DefaultModels] Could not create the default-set approval card: ${err?.message || err}`, "warn");
            toast(`Could not create the default-set approval card: ${err?.message || err}`, "error");
        });
    }

    function renderActionCard(action, cc = visibleChat) {
        // the chat this card belongs to (a reply may finish while another session is on screen)
        const transcriptLines = cc.transcriptLines, pendingCards = cc.pendingCards, assistantHistory = cc.assistantHistory;
        const applyHere = (a) => applyAction({ ...a, _sid: cc.sid });
        // the "current" value of a field is the card's own session's, not whatever is on screen
        const fieldValue = (id) => {
            const key = cc === visibleChat ? "" : Object.keys(FORM_INPUTS).find((k) => FORM_INPUTS[k] === id);
            const stored = key ? sessionForm(cc.sid)[key] : undefined;
            return stored !== undefined ? stored : $(id).value;
        };
        // TYPELESS-ACTION GUARD (fix 2026-09-25, seen live 11:51): the AI split
        // one update_visual_taste into {updates} + a typeless {reason, round};
        // the typeless object rendered an approvable card and Approve All died
        // with "Unknown action type: undefined". A card with no `type` can never
        // be applied — render a clear skipped card with NO buttons.
        if (!action || typeof action !== "object" || !String(action.type || "").trim()) {
            const bad = document.createElement("div");
            bad.className = "action-card";
            const info = document.createElement("div");
            info.className = "diff-box";
            info.style.borderColor = "rgba(248, 113, 113, 0.55)";
            info.textContent = "⚠ Malformed proposal (no action type) — skipped. Every action must carry a \"type\".";
            bad.appendChild(info);
            bad._summary = "malformed proposal — skipped (no action type)";
            return bad;
        }
        // DEFAULT-SET APPROVAL (user decision 2026-12-22): a chat-level set_default_models / set_video_default_models
        // never gets the generic card (whose Approve used to save directly). It is sent to the backend as a PROPOSAL and
        // the real default-set approval card (default_models.js) appears through the websocket event. Nothing is saved
        // until the user presses Approve on that card.
        if (action.type === "set_default_models" || action.type === "set_video_default_models") {
            _proposeDefaultSet(action);
            return null;
        }
        // DUPLICATE-CARD GUARD (fix 2026-09-25, seen live 06:45): the SAME
        // action arrived twice and rendered TWO identical cards — the user
        // approved both, the same edit was applied twice, a guideline line
        // ended up in the file twice, and the NEXT edit rejected with
        // "search text found 2 times", stopping an Approve All batch. If an
        // identical action already has a PENDING card, skip the duplicate.
        const actionKey = JSON.stringify(action);
        for (const existing of pendingCards) {
            if (existing._actionKey === actionKey) {
                log(`Duplicate proposal skipped — an identical card is already pending: ${describeAction(action)}`, "warn");
                return null;
            }
        }
        const card = document.createElement("div");
        card.className = "action-card";
        card._actionKey = actionKey;
        card._action = action;
        // BUTTON BUG FIX (seen live 2026-09-25): _remaining was only set by
        // addEditableDiff, so non-editable card types (update_visual_taste,
        // request_visual_log) never reached the `card._remaining === 0` check
        // below and rendered with NO Approve/Deny buttons — unapprovable.
        card._remaining = 0;
        const title = document.createElement("div");
        title.className = "action-title";
        const titleIcon = document.createElement("span");
        titleIcon.className = "action-icon";
        titleIcon.textContent = _actionIcon(action.type);
        title.appendChild(titleIcon);
        const titleText = document.createElement("span");
        titleText.textContent = `Proposed: ${action.type}`;
        title.appendChild(titleText);
        // EDIT CARDS (redesign 2026-12-21): the heading says in plain words what the edit does and
        // where; the file label sits beside it as a pill.
        const _editMeta = action.type === "edit" ? editCardMeta(action) : null;
        if (_editMeta) {
            card.classList.add("edit-card");
            card.dataset.editVerb = _editMeta.verb.toLowerCase();
            titleIcon.textContent = _editMeta.icon;
            titleText.textContent = _editMeta.heading;
            titleText.className = "edit-heading";
        }
        card.appendChild(title);
        card._editMeta = _editMeta;
        // TARGET LABEL (UI refinement 2026-09-26): for an `edit` action, show
        // which file/section it targets so the card is self-describing.
        if (action.type === "edit" && action.target) {
            const tgt = document.createElement("div");
            tgt.className = "edit-target edit-file-pill";
            tgt.textContent = `File: ${_editMeta ? _editMeta.fileLabel : action.target}`;
            tgt.title = `Edit target: ${action.target}`;
            card.appendChild(tgt);
        }

        const edits = {};  // key -> getter for the edited "new" value

        // BATCH-APPLY HELPER (fix 2026-11-24): the "Approve All" batch only
        // touches cards that HAVE a card._applyAll function. The open_questions
        // and model-append cards used to `return card` EARLY — before the
        // generic _applyAll was assigned at the end of this function — so the
        // batch SILENTLY skipped them (seen live: a 4-card reply applied only 1
        // and still toasted "all applied"). This registers the card as pending
        // and gives it a batch-apply that merges EVERY editable field —
        // including the open_questions `text`/`op`/`section`/`kind` and the
        // model `append` — so the batch reaches every editable card.
        const attachBatchApply = () => {
            pendingCards.add(card);
            card._applyAll = async () => {
                const actionToApply = { ...action };
                for (const key of ["value", "url", "model_type", "find", "replace", "text", "new_text", "append", "op", "section", "kind", "title", "description", "category", "name", "source"]) {
                    if (edits[key]) actionToApply[key] = edits[key]();
                }
                let result;
                try {
                    result = await applyHere(actionToApply);
                } catch (err) {
                    const msg = err?.message || String(err);
                    const _secs = Array.from(card.querySelectorAll(".edit-sec"));
                    if (_secs.length) {
                        _secs.forEach((sc) => { if (sc._markFail) sc._markFail(msg); });
                    } else {
                        let status = card.querySelector(".action-status");
                        if (!status) {
                            status = document.createElement("div");
                            card.appendChild(status);
                        }
                        status.className = "action-status fail";
                        status.textContent = `⚠ Apply failed: ${msg} — you can retry or deny.`;
                        status.offsetHeight;
                    }
                    throw err;
                }
                pendingCards.delete(card);
                const _secs = Array.from(card.querySelectorAll(".edit-sec"));
                if (_secs.length) {
                    // redesigned edit cards: collapse each block to its "Approved" line
                    _secs.forEach((sc) => { if (sc._markDecided) sc._markDecided("ok"); });
                    card.classList.add("approved", "edit-done");
                } else {
                    const status = document.createElement("div");
                    status.className = "action-status ok";
                    status.textContent = "✓ Approved and applied";
                    card.appendChild(status);
                    status.offsetHeight;
                }
                for (const b of card.querySelectorAll("button:not([data-edit-view])")) b.disabled = true;
                for (const row of card.querySelectorAll(".action-buttons")) row.style.display = "none";
                transcriptLines.push(`   [APPROVED: ${card._summary || describeAction(action)}]`);
                log(`[Frontend] Action card APPROVED by the user: ${action.type} - ${card._summary || describeAction(action)}`);
                updateActionBar();
                return result;
            };
        };

        const whyText = _editMeta ? _editMeta.why : action.reason;
        if (whyText) {
            const reason = document.createElement("div");
            reason.className = _editMeta ? "action-note edit-why" : "action-note";
            reason.textContent = _editMeta ? `Why: ${whyText}` : `Reason: ${whyText}`;
            card.appendChild(reason);
        }

        const fieldMap = {
            set_prompt: ["Prompt", "prompt-input"],
            set_negative_prompt: ["Negative prompt", "negative-input"],
            set_seed: ["Seed", "seed-input"],
            set_steps: ["Steps", "steps-input"],
            set_cfg: ["CFG", "cfg-input"],
            set_lora_trigger: ["LoRA trigger", "trigger-input"],
        };

        if (fieldMap[action.type]) {
            const [label, inputId] = fieldMap[action.type];
            // No-change proposals are pointless — skip them entirely.
            if (String(action.value) === String(fieldValue(inputId))) {
                log(`Skipping no-change proposal: ${action.type} (value already "${action.value}").`);
                return null;
            }
            const current = fieldValue(inputId);
            card._summary = `set ${label} from "${current}" to "${action.value}"`;
            addEditableDiff(card, edits, "value", label, current, label, action.value,
                (v) => applyHere({ ...action, value: v }), false);
        } else if (action.type === "set_workflow") {
            if (String(action.value) === String(fieldValue("workflow-select"))) {
                log(`Skipping no-change proposal: set_workflow (already "${action.value}").`);
                return null;
            }
            const current = fieldValue("workflow-select");
            card._summary = `switch workflow from "${current}" to "${action.value}"`;
            addEditableDiff(card, edits, "value", "Workflow", current, "Workflow", action.value,
                (v) => applyHere({ ...action, value: v }), false);
        } else if (action.type === "add_model") {
            // Type dropdown + editable URL.
            const typeLabel = document.createElement("div");
            typeLabel.className = "diff-edit-label add";
            typeLabel.textContent = "Model type (editable)";
            const typeSel = document.createElement("select");
            typeSel.className = "input";
            for (const t of ["checkpoints", "diffusion_models", "text_encoders", "vae", "loras", "upscale_models", "controlnet", "embeddings"]) {
                const opt = document.createElement("option");
                opt.value = t; opt.textContent = t;
                if (t === (action.model_type || "checkpoints")) opt.selected = true;
                typeSel.appendChild(opt);
            }
            card.appendChild(typeLabel);
            card.appendChild(typeSel);
            edits.model_type = () => typeSel.value;
            card._summary = `add ${action.model_type || "checkpoints"} model from ${action.url}`;
            addEditableDiff(card, edits, "url", "Model URL", "", "Model URL", action.url,
                (v) => applyHere({ ...action, url: v, model_type: typeSel.value }), false);
        } else if (action.type === "add_custom_node") {
            // Editable pack name + git URL. Approving saves the pack→URL to the
            // custom-node registry AND appends it to the Custom Nodes box.
            const packLabel = document.createElement("div");
            packLabel.className = "diff-edit-label add";
            packLabel.textContent = "Custom node pack (editable)";
            const packInput = document.createElement("input");
            packInput.className = "input";
            packInput.value = action.pack || "";
            card.appendChild(packLabel);
            card.appendChild(packInput);
            const edits = { pack: () => packInput.value };
            card._summary = `add custom node pack "${action.pack || ""}" from ${action.url}`;
            addEditableDiff(card, edits, "url", "Git URL", "", "Git URL", action.url,
                (v) => applyHere({ ...action, url: v, pack: packInput.value }), false);
        } else if (action.type === "search_civitai") {
            const info = document.createElement("div");
            info.className = "diff-box";
            info.textContent = `+ Search Civitai for "${action.query}" and show the top results as pickable cards`;
            card.appendChild(info);
        } else if (action.type === "browse_models") {
            const info = document.createElement("div");
            info.className = "diff-box";
            const sources = (action.sources || ["civitai", "huggingface"]).join(" + ");
            info.textContent = `+ Browse ${sources} for "${action.query || "best models"}" and show the top results as pickable cards`;
            card.appendChild(info);
        } else if (action.type === "propose_combos") {
            const info = document.createElement("div");
            info.className = "diff-box";
            info.textContent = `+ Build 3 combinations from the recipe library for "${action.prompt || "your request"}" — you pick one`;
            card.appendChild(info);
        } else if (action.type === "use_recipe") {
            const info = document.createElement("div");
            info.className = "diff-box";
            info.textContent = `+ Use recipe ${action.value} as the generation source (its own graph is submitted)`;
            card.appendChild(info);
        } else if (action.type === "save_workflow") {
            const info = document.createElement("div");
            info.className = "diff-box";
            info.textContent = `+ Save AI workflow "${action.name || ""}" to the library with a context description`;
            card.appendChild(info);
        } else if (action.type === "clear_models") {
            const info = document.createElement("div");
            info.className = "diff-box";
            info.textContent = `- Remove all ${$("model-rows").children.length} model row(s)`;
            card.appendChild(info);
        } else if (action.type === "launch_pod") {
            const info = document.createElement("div");
            info.className = "diff-box";
            info.textContent = "+ Launch a new pod (STARTS BILLING)";
            card.appendChild(info);
        } else if (action.type === "set_gpu") {
            const info = document.createElement("div");
            info.className = "diff-box";
            info.textContent = `⛔ Select GPU: ${action.value} — FORBIDDEN (user mandate 2026-08-31: the AI has no GPU control)`;
            card.appendChild(info);
        } else if (action.type === "terminate_pod") {
            const info = document.createElement("div");
            info.className = "diff-box";
            info.textContent = "- Terminate the pod (stops billing)";
            card.appendChild(info);
        } else if (action.type === "generate") {
            const info = document.createElement("div");
            info.className = "diff-box";
            info.textContent = "+ Start a generation now";
            card.appendChild(info);
        } else if (action.type === "edit") {
            // UNIFIED MEMORY EDIT (user mandate 2026-09-25): ONE action replaces
            // the six legacy edit types. `target` names a visible block; `find`
            // must be copied VERBATIM from it. The card is the SAME red/green
            // diff for every target.
            const target = String(action.target || "");
            const targetLabel = target === "guidelines" ? "preference guidelines"
                : target === "knowledge" ? "reference manual"
                : target === "taste_profile" ? "visual taste profile"
                : target === "open_questions" ? "open questions (experiment queue)"
                : target === "prompt_template" ? "image prompt template"
                : target === "system_rules" ? "the AI's own rules (system prompt)"
                : target.startsWith("model:") ? `model knowledge (${target.slice(6)})`
                : `unknown target '${target}'`;
            const knownTarget = target === "guidelines" || target === "knowledge" || target === "taste_profile" || target === "open_questions" || target === "prompt_template" || target === "system_rules" || target.startsWith("model:");
            if (!knownTarget) {
                const info = document.createElement("div");
                info.className = "diff-box";
                info.style.borderColor = "rgba(248, 113, 113, 0.55)";
                info.textContent = `⚠ Malformed edit proposal — unknown target '${target}'. Skipped. Valid targets: guidelines, knowledge, taste_profile, prompt_template, system_rules, model:<filename>, open_questions.`;
                card.appendChild(info);
                card._summary = `malformed edit proposal — skipped (unknown target '${target}')`;
                return card;
            }
            if (target === "open_questions") {
                // OPEN-QUESTION EDIT (user decision 2026-10-01): a structured
                // add/remove of one open question — no find/replace anchoring.
                const op = String(action.op || "add").toLowerCase();
                const section = String(action.section || "");
                const kind = String(action.kind || "");
                const text = String(action.text || "");
                // LOUD MALFORMED-CARD GUARD (fix 2026-11-08, seen live: the AI
                // emitted find/replace or a `question` field, so the card came
                // back with empty text and every future-experiment idea was
                // silently dropped). If the idea text is missing, render a
                // visible red warning instead of a blank unapprovable card.
                if (!text.trim()) {
                    const info = document.createElement("div");
                    info.className = "diff-box";
                    info.style.borderColor = "rgba(248, 113, 113, 0.55)";
                    info.textContent = `⚠ Malformed open-question edit — no question text. The AI put the idea in the wrong field (find/replace or 'question' instead of 'text'). Nothing was saved.`;
                    card.appendChild(info);
                    card._summary = "malformed open-question edit — skipped (empty text)";
                    log(`[Dashboard] Edit card rendered (MALFORMED open question): op=${op}, section=${section}, kind=${kind}, text=${text.length} chars.`);
                    return card;
                }
                if (op === "remove") {
                    card._summary = `remove an open question from '${section}'`;
                    addEditableDiff(card, edits, "text",
                        `Remove from '${section}'`, text,
                        "Question text (must match exactly)", text,
                        (v) => applyHere({ ...action, text: v }), true,
                        { fixedMode: "remove", title: `Experiment idea to remove from '${section}'` });
                } else if (op === "replace") {
                    // UPDATE IN PLACE (user mandate 2026-11-28): one card that
                    // swaps a queued question's text — `text` is the question
                    // exactly as shown (the one being replaced) and `new_text`
                    // is its replacement.
                    const newText = String(action.new_text || "");
                    // INCOMPLETE REPLACE (2026-12-30): with no new_text (or the same text again)
                    // there is nothing to apply, so no Approve button and no place in a batch.
                    if (!newText.trim() || newText.trim() === text.trim()) {
                        const same = !!newText.trim();
                        const info = document.createElement("div");
                        info.className = "diff-box edit-blocked-note";
                        info.textContent = `\u26a0 The AI did not include the new text${same ? " (it repeated the old text)" : ""}, so nothing was saved. Ask the AI to propose this change again.`;
                        const got = document.createElement("details");
                        got.className = "edit-received";
                        const sum = document.createElement("summary");
                        sum.textContent = "Show the text that was received";
                        const txt = document.createElement("div");
                        txt.textContent = text;
                        got.append(sum, txt);
                        card.append(info, got);
                        card.classList.add("edit-blocked");
                        const why = same ? "the 'new_text' field repeated 'text' unchanged" : "the required 'new_text' field was missing or blank";
                        card._summary = `open-question replace in '${section}' NOT saved: ${why} ('text' holds only the old question, 'new_text' the replacement)`;
                        // tell the AI on its next turn, not only the user
                        const lastReply = assistantHistory[assistantHistory.length - 1];
                        if (lastReply && lastReply.role === "assistant") lastReply.content += `\n\n[APP NOTE: your ${card._summary}. Nothing was changed.]`;
                        log(`[Dashboard] Edit card BLOCKED (open question replace): section=${section}, expected a non-blank new_text different from text, found new_text=${newText.length} chars, text=${text.length} chars (${why}).`, "warn");
                        return card;
                    }
                    card._summary = `update an open question in '${section}'`;
                    addEditableDiff(card, edits, "new_text",
                        `Experiment idea to change in '${section}'`, text,
                        "New question text", newText,
                        (v) => applyHere({ ...action, new_text: v }), true,
                        { fixedMode: "change", title: `Experiment idea to change in '${section}'` });
                    edits.text = () => text;   // the old question must match exactly; only the new text is editable
                } else {
                    card._summary = `add an open question to '${section}'${kind ? ` [${kind}]` : ""}`;
                    addEditableDiff(card, edits, "text",
                        `Add to '${section}'${kind ? ` [${kind}]` : ""}`, "",
                        "Question text", text,
                        (v) => applyHere({ ...action, text: v }), true,
                        { title: `New experiment idea for '${section}'${kind ? ` (${kind})` : ""}` });
                }
                log(`[Dashboard] Edit card rendered (open question): op=${op}, section=${section}, kind=${kind}, text=${text.length} chars.`);
                attachBatchApply();
                return card;
            }
            if (String(action.op || "").toLowerCase() === "supersede" && target.startsWith("model:")) {
                // SUPERSEDE (user mandate 2026-11-28): retire ONE exact segment
                // already in a model field and put new text in its place (empty
                // removes it) — so the field never stacks two contradictions.
                const fieldName = String(action.field || "").trim() || "comparisons";
                card._summary = `supersede text in the ${targetLabel} field '${fieldName}'`;
                addEditableDiff(card, edits, "replace",
                    `Text to retire in the '${fieldName}' field`, action.find || "",
                    "Replacement text", action.replace || "",
                    (v) => applyHere({ ...action, replace: v }), true,
                    { title: `Retire or replace text in the '${fieldName}' notes` });
                edits.find = () => String(action.find || "");   // the retired segment must match exactly
                log(`[Dashboard] Edit card rendered (supersede): target=${target}, field=${fieldName}, find=${String(action.find || "").length} chars, replace=${String(action.replace || "").length} chars.`);
                if (Array.isArray(action.episodes) && action.episodes.length) {
                    const ep = document.createElement("div");
                    ep.className = "action-note";
                    ep.textContent = `Distills ${action.episodes.length} episode(s) — marked consumed on approval.`;
                    card.appendChild(ep);
                }
                attachBatchApply();
                return card;
            }
            if (String(action.append || "").trim() && target.startsWith("model:")) {
                // STRUCTURED MODEL-KNOWLEDGE APPEND (session 223, 2026-09-30):
                // no find/replace at all — the text is appended to a writable
                // knowledge field (default comparisons). Green-only card; this
                // form can never fail on anchoring or invented labels.
                const fieldName = String(action.field || "").trim() || "comparisons";
                card._summary = `append to the ${targetLabel} field '${fieldName}'`;
                addEditableDiff(card, edits, "append",
                    `Append to the '${fieldName}' field of the ${targetLabel}`, "",
                    "Text to append", action.append,
                    (v) => applyHere({ ...action, append: v }), true,
                    { title: `Add to the '${fieldName}' notes` });
                log(`[Dashboard] Edit card rendered (structured append): target=${target}, field=${fieldName}, append=${String(action.append || "").length} chars, diff areas=${card.querySelectorAll(".diff-edit-area").length}, buttons=${card.querySelectorAll("button").length}.`);
                if (Array.isArray(action.episodes) && action.episodes.length) {
                    const ep = document.createElement("div");
                    ep.className = "action-note";
                    ep.textContent = `Distills ${action.episodes.length} episode(s) — marked consumed on approval.`;
                    card.appendChild(ep);
                }
                attachBatchApply();
                return card;
            }
            // EMPTY REPLACEMENT = DELETE (2026-12-21): the old guard rejected it as "malformed". An empty
            // replacement with text to find is a valid removal; only a proposal with NOTHING to find or
            // add (and no calibration round) is malformed.
            if (!String(action.replace || "").trim() && !String(action.find || "").trim() && !action.round) {
                const info = document.createElement("div");
                info.className = "diff-box";
                info.style.borderColor = "rgba(248, 113, 113, 0.55)";
                info.textContent = "⚠ Malformed edit proposal — it names no text to change and gives no new text. Skipped.";
                card.appendChild(info);
                card._summary = "malformed edit proposal — skipped (nothing to find and nothing to add)";
                return card;
            }
            const _isDelete = !String(action.replace || "").trim() && !!String(action.find || "").trim();
            card._summary = _isDelete
                ? `edit ${targetLabel}: remove "${String(action.find || "").slice(0, 400)}"`
                : `edit ${targetLabel}: replace "${String(action.find || "").slice(0, 400)}" with "${String(action.replace || "").slice(0, 400)}"`;
            if (String(action.replace || "").trim() || _isDelete) {
                addEditableDiff(card, edits, "replace",
                    `Text to replace in the ${targetLabel}`, action.find || "",
                    "New text", action.replace || "",
                    (v) => applyHere({ ...action, replace: v }), true,
                    { title: _isDelete ? `Remove this from ${_editMeta ? _editMeta.fileLabel : targetLabel}` : (String(action.find || "").trim() ? `Change this in ${_editMeta ? _editMeta.fileLabel : targetLabel}` : `Add this to ${_editMeta ? _editMeta.fileLabel : targetLabel}`) });
            }
            // DIAGNOSTIC (2026-09-27): confirm the red/green diff actually
            // rendered on the card (the user reported the edit card showed only
            // its title). Logs the element counts so a future failure is
            // diagnosable from dashboard.log alone.
            log(`[Dashboard] Edit card rendered: target=${target}, find=${String(action.find || "").length} chars, replace=${String(action.replace || "").length} chars, diff areas=${card.querySelectorAll(".diff-edit-area").length}, buttons=${card.querySelectorAll("button").length}.`);
            if (action.round) {
                const round = document.createElement("span");
                round.className = "diff-add";
                round.textContent = `  + records ONE calibration round for ${String((action.round || {}).image || "an image")} (accuracy tally updated).`;
                card.appendChild(round);
            }
            if (Array.isArray(action.episodes) && action.episodes.length) {
                const ep = document.createElement("div");
                ep.className = "action-note";
                ep.textContent = `Distills ${action.episodes.length} episode(s) — marked consumed on approval.`;
                card.appendChild(ep);
            }
        } else if (action.type === "request_raw_access") {
            const info = document.createElement("div");
            info.className = "diff-box";
            info.textContent = `+ The AI asks PERMISSION to view raw data (${action.scope || "recent tracking history"}) for: ${action.reason || "your request"}. Approving attaches a one-off digest to the next message ONLY — nothing raw is ever fed by default.`;
            card.appendChild(info);
        } else if (action.type === "request_visual_log") {
            // VISUAL TASTE ANALYSIS (user-approved plan 2026-09-25): consent
            // gate for the AI's own calibration log (its past predictions vs
            // the user's verdicts). Approving attaches the log to the NEXT
            // message only — never fed automatically.
            const info = document.createElement("div");
            info.className = "diff-box";
            info.textContent = `+ The AI asks PERMISSION to view its visual calibration log${action.criterion ? ` (criterion: ${action.criterion})` : ""} for: ${action.reason || "your request"}. Approving attaches the log to the next message ONLY.`;
            card.appendChild(info);
        } else if (action.type === "create_character" || action.type === "create_body_type") {
            // CHARACTERS & BODY TYPES (2026-09-27): show EVERY field that will be
            // saved, so the user knows exactly what they are approving. The AI
            // may emit the definition nested, under "changes", or at the top
            // level — extractCreateDef normalizes all three shapes.
            const isChar = action.type === "create_character";
            const def = extractCreateDef(action);
            const info = document.createElement("div");
            info.className = "diff-box";
            const lines = [`+ Save a new ${isChar ? "character" : "body type"}: "${def.name || "(no name)"}"`];
            if (def.gender) lines.push(`  gender: ${def.gender}`);
            if (def.base_family) lines.push(`  base family (pinned): ${def.base_family}`);
            if (def.attributes && typeof def.attributes === "object") {
                const attrs = Object.entries(def.attributes).filter(([, v]) => v !== "" && v != null);
                if (attrs.length) lines.push(`  attributes: ${attrs.map(([k, v]) => `${k}=${v}`).join("; ")}`);
            }
            if (def.appearance) lines.push(`  appearance: ${def.appearance}`);
            if (def.physique) lines.push(`  physique: ${def.physique}`);
            if (def.negative_prompt) lines.push(`  negative prompt: ${def.negative_prompt}`);
            if (Array.isArray(def.models) && def.models.length) lines.push(`  models: ${def.models.map((m) => (m && m.filename) || m).join(", ")}`);
            if (Array.isArray(def.loras) && def.loras.length) lines.push(`  loras: ${def.loras.map((l) => (l && l.filename) || l).join(", ")}`);
            if (Array.isArray(def.physique_loras) && def.physique_loras.length) {
                lines.push(`  physique loras (locked): ${def.physique_loras.map((l) => {
                    const f = (l && l.filename) || l;
                    const s = l && l.strength_range ? ` [${l.strength_range[0]}-${l.strength_range[1]}]` : (l && l.strength != null ? ` @${l.strength}` : "");
                    return `${f}${s}`;
                }).join(", ")}`);
            }
            if (def.ranges && typeof def.ranges === "object" && Object.keys(def.ranges).length) lines.push(`  ranges: ${Object.entries(def.ranges).map(([k, v]) => `${k}=${v}`).join("; ")}`);
            if (Array.isArray(def.free_attributes) && def.free_attributes.length) lines.push(`  free attributes: ${def.free_attributes.join(", ")}`);
            if (def.settings && typeof def.settings === "object" && Object.keys(def.settings).length) lines.push(`  settings: ${Object.entries(def.settings).map(([k, v]) => `${k}=${v}`).join(", ")}`);
            if (def.seed !== undefined && def.seed !== null) lines.push(`  seed: ${def.seed}`);
            if (def.notes) lines.push(`  notes: ${def.notes}`);
            info.textContent = lines.join("\n");
            info.style.whiteSpace = "pre-line";
            card.appendChild(info);
        } else if (action.type === "edit_character" || action.type === "edit_body_type") {
            const info = document.createElement("div");
            info.className = "diff-box";
            const isChar = action.type === "edit_character";
            const id = action.id || (typeof action.character === "string" ? action.character : (typeof action.body_type === "string" ? action.body_type : ""));
            let changes = action.changes;
            if (!changes || typeof changes !== "object") {
                const def = isChar ? action.character : action.body_type;
                changes = (def && typeof def === "object") ? def : {};
            }
            if ((!changes || !Object.keys(changes).length) && (action.find != null || action.replace != null)) {
                changes = isChar ? { appearance: action.replace || action.find || "" } : { physique: action.replace || action.find || "" };
            }
            const lines = [`~ Edit ${isChar ? "character" : "body type"} ${id}`];
            for (const [k, v] of Object.entries(changes)) lines.push(`  ${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`);
            info.textContent = lines.join("\n");
            info.style.whiteSpace = "pre-line";
            card.appendChild(info);
        } else if (action.type === "save_reference") {
            // AGENT-PROPOSED SAVED REFERENCE (user report 2026-11-27): the agent
            // proposes saving a picture; the card is EDITABLE (title,
            // description, category) and shows a thumbnail. Nothing is saved
            // until the user approves.
            const srcKind = String(action.source || "output").toLowerCase();
            const srcName = String(action.name || action.filename || "").trim();
            const info = document.createElement("div");
            info.className = "diff-box";
            info.textContent = `+ Save "${srcName || "(no image named)"}" into your saved references — edit the details below, then approve.`;
            card.appendChild(info);
            if (srcName) {
                const thumbWrap = document.createElement("div");
                thumbWrap.style.cssText = "margin:6px 0;cursor:pointer;display:inline-block;";
                const img = document.createElement("img");
                img.alt = "";
                img.title = "Click to view full size";
                img.style.cssText = "max-width:170px;max-height:170px;border-radius:10px;border:1px solid rgba(255,255,255,0.14);display:block;";
                if (srcKind === "output") {
                    api(`/api/outputs/one?name=${encodeURIComponent(srcName)}`).then((it) => {
                        if (!it) return;
                        img.src = it.thumb || it.url || "";
                        thumbWrap.addEventListener("click", () => { if (typeof openViewerByFilename === "function") openViewerByFilename(srcName); });
                    }).catch((err) => log(`Could not load the proposed image preview: ${err?.message || err}`, "warn"));
                } else {
                    const base = srcKind === "saved" ? "/api/saved-references/" : "/api/reference-images/";
                    const url = base + encodeURIComponent(srcName);
                    img.src = url;
                    thumbWrap.addEventListener("click", () => openAttachmentViewer([{ name: srcName, url, thumb: "", mtime: 0, source: srcKind, filename: srcName, attach: true }], 0));
                }
                thumbWrap.appendChild(img);
                card.appendChild(thumbWrap);
            }
            const tLabel = document.createElement("div");
            tLabel.className = "diff-edit-label add"; tLabel.textContent = "Title (editable)";
            const tInput = document.createElement("input"); tInput.className = "input"; tInput.value = String(action.title || "");
            const dLabel = document.createElement("div");
            dLabel.className = "diff-edit-label add"; dLabel.textContent = "Description (editable)";
            const dArea = document.createElement("textarea"); dArea.className = "diff-edit-area add"; dArea.rows = 3; dArea.value = String(action.description || "");
            const cLabel = document.createElement("div");
            cLabel.className = "diff-edit-label add"; cLabel.textContent = "Category (editable)";
            const cSel = document.createElement("select"); cSel.className = "input";
            card.appendChild(tLabel); card.appendChild(tInput);
            card.appendChild(dLabel); card.appendChild(dArea);
            card.appendChild(cLabel); card.appendChild(cSel);
            edits.title = () => tInput.value;
            edits.description = () => dArea.value;
            edits.category = () => cSel.value;
            (async () => {
                let cats = _savedRefCats || [];
                if (!cats.length) {
                    try { const data = await api("/api/saved-references"); cats = data.categories || []; _savedRefCats = cats; } catch { /* keep empty */ }
                }
                cSel.innerHTML = "";
                for (const c of cats) {
                    const o = document.createElement("option"); o.value = c; o.textContent = c;
                    if (c === action.category) o.selected = true;
                    cSel.appendChild(o);
                }
            })();
            card._summary = `save a reference from "${srcName}"`;
        } else {
            const info = document.createElement("div");
            info.className = "diff-box";
            info.textContent = `+ ${JSON.stringify(action)}`;
            card.appendChild(info);
        }

        // Editable cards already have per-pair buttons. Non-editable actions
        // (launch/terminate/generate/clear) get card-level buttons here.
        if (card._remaining === 0) {
            card._remaining = 1;
            const buttons = document.createElement("div");
            buttons.className = "action-buttons";
            const approve = document.createElement("button");
            approve.className = "btn btn-primary btn-small";
            approve.textContent = "Approve";
            const deny = document.createElement("button");
            deny.className = "btn btn-ghost btn-small";
            deny.textContent = "Deny";
            buttons.appendChild(approve);
            buttons.appendChild(deny);
            card.appendChild(buttons);

            /* Cards are NEVER removed — a permanent status line records the
               decision so it survives into the copied transcript. */
            const markCardStatus = (kind, text) => {
                const status = document.createElement("div");
                status.className = `action-status ${kind}`;
                status.textContent = text;
                card.appendChild(status);
                // Force reflow to ensure the status is rendered
                status.offsetHeight;
                console.log(`[Dashboard] markCardStatus called: ${kind} - ${text}`);
            };
            const resolveCard = (approved, failText) => {
                if (failText) {
                    markCardStatus("fail", `⚠ Apply failed: ${failText} — you can retry or deny.`);
                    approve.disabled = false;
                    deny.disabled = false;
                    return;
                }
                markCardStatus(approved ? "ok" : "no", approved ? "✓ Approved and applied" : "✕ Denied by you");
                // Mods_to_make.md line 9 (2026-09-27): the buttons DISAPPEAR and a
                // toast confirms the outcome (the old dim-only look read as
                // "nothing happened").
                buttons.style.display = "none";
                if (approved) { toast("✓ Approved and saved.", "success"); } else { toast("Denied."); }
                // APPROVED STATE (user request 2026-09-27): green border + glow.
                if (approved) card.classList.add("approved");
                transcriptLines.push(`   [${approved ? "APPROVED" : "DENIED"}: ${card._summary || describeAction(action)}]`);
                log(`[Frontend] Action card ${approved ? "APPROVED" : "DENIED"} by the user: ${action.type} - ${card._summary || describeAction(action)}`);
                pendingCards.delete(card);
                updateActionBar();
                // Hide the reply's Approve All / Deny All once every card is resolved.
                updateGroupBar(card._group);
            };
            approve.addEventListener("click", async () => {
                approve.disabled = true;
                deny.disabled = true;
                try {
                    // MERGE EDITED FIELDS (user report 2026-11-27): a card-level
                    // Approve must apply the user's EDITED values, not the raw
                    // proposal (the save-reference card is editable).
                    const actionToApply = { ...action };
                    for (const key of ["value", "url", "model_type", "find", "replace", "text", "new_text", "append", "op", "section", "kind", "title", "description", "category", "name", "source"]) {
                        if (edits[key]) actionToApply[key] = edits[key]();
                    }
                    let result;
                try {
                    result = await applyHere(actionToApply);
                } catch (err) {
                    const msg = err?.message || String(err);
                    const _secs = Array.from(card.querySelectorAll(".edit-sec"));
                    if (_secs.length) {
                        _secs.forEach((sc) => { if (sc._markFail) sc._markFail(msg); });
                    } else {
                        let status = card.querySelector(".action-status");
                        if (!status) {
                            status = document.createElement("div");
                            card.appendChild(status);
                        }
                        status.className = "action-status fail";
                        status.textContent = `⚠ Apply failed: ${msg} — you can retry or deny.`;
                        status.offsetHeight;
                    }
                    throw err;
                }
                    log(`Assistant action APPROVED and applied: ${action.type} — ${JSON.stringify(action)} — ${result}`, "ok");
                    resolveCard(true);
                } catch (err) {
                    const msg = err?.message || String(err);
                    log(`Assistant action FAILED: ${action.type} — ${JSON.stringify(action)} — ${msg}`, "err");
                    toast(`Apply failed: ${msg}`, "error");
                    resolveCard(false, msg);
                }
            });
            deny.addEventListener("click", () => {
                log(`Assistant action DENIED by user: ${action.type} — ${JSON.stringify(action)}`, "warn");
                resolveCard(false);
            });
        }

        attachBatchApply();
        updateActionBar();
        return card;
    }

    /* GLOBAL ACTION BAR RETIRED (user request 2026-09-27): the Approve All /
       Deny All buttons now live INSIDE each reply's .action-group (see
       sendAssistantMessage), so the batch applies only to that reply's edits.
       This function is kept as a no-op that hides the legacy global bar so any
       remaining caller cannot resurrect a conversation-wide batch button. */
    function updateActionBar() {
        const bar = $("assistant-actionbar");
        if (!bar) return;
        bar.replaceChildren();
        bar.style.display = "none";
    }

    /* Execute one approved action. Returns a human-readable result. */
    async function applyAction(action) {
        // the session the action belongs to (its card's / run's), which may no longer be open
        const sid = action._sid && action._sid !== "default" ? action._sid : window.crdSessionId();
        const away = () => !!sid && sid !== window.crdSessionId();
        const needOpen = () => {
            if (away()) throw new Error("This belongs to another session. Open that session and approve it there.");
        };
        const resultBox = sid ? window.__chatBoxFor(sid) : $("assistant-messages");  // results stay in the action's own chat
        const filled = applyFormAction(action, away() ? (k, v) => writeStoredField(sessionForm(sid), k, v) : writeVisibleField);
        if (filled !== null) return filled;
        switch (action.type) {
            case "set_gpu": {
                // FORBIDDEN (user mandate 2026-08-31): the AI has NO GPU
                // control. Only the user (dropdown) and the app (auto-pick)
                // decide the GPU. Reject any attempt loudly.
                throw new Error("set_gpu is FORBIDDEN — the AI has no GPU control. The GPU is chosen by you in the dropdown or by the app's auto-pick.");
            }
            case "add_model": {
                // PLACEHOLDER GUARD (live failure 2026-08-25): an AI plan once
                // queued the literal text "PICKED_FROM_STEP_3" as a model URL,
                // the pod burned its whole session failing to download it, and
                // ComfyUI never came up. Refuse anything that is not a real
                // http(s) link — the plan step fails loudly instead.
                const url = String(action.url || "");
                if (!/^https?:\/\//i.test(url)) {
                    throw new Error(`"${url.slice(0, 60) || "(empty)"}" is not a real download link. Pick a model from the browse result cards first — never approve a placeholder.`);
                }
                if (away()) addStoredModel(sid, action.model_type || "checkpoints", url, action.filename || "");
                else addModelRow(action.model_type || "checkpoints", url, action.filename || "");
                // SERVER QUEUE SYNC (fix 2026-08-31): the server's queued_models
                // must mirror the DOM rows or a generate right after add_model
                // validates against a stale queue.
                syncServerQueue(sid);
                return "Model row added." + (triggerLiveDownload(action, sid) ? "" : "");
            }
            case "search_civitai": {
                // The BACKEND runs the search against Civitai's API — the URLs
                // in the result cards come from Civitai itself, never from the
                // assistant, so they can always be trusted.
                const res = await api("/api/civitai/search", {
                    method: "POST",
                    body: JSON.stringify({ query: action.query, types: action.types }),
                });
                const results = Array.isArray(res.results) ? res.results : [];
                const out = resultBox;
                if (!results.length) return "Search finished: Civitai returned no usable results.";
                for (const r of results) {
                    const rc = document.createElement("div");
                    rc.className = "civitai-result";
                    const text = document.createElement("div");
                    const name = document.createElement("div");
                    name.className = "civ-name";
                    name.textContent = r.name;
                    const meta = document.createElement("div");
                    meta.className = "civ-meta";
                    meta.textContent = `${r.civitai_type} · base ${r.base_model || "?"} · ${r.size_mb ?? "?"} MB · ${r.nsfw_label}`;
                    text.appendChild(name);
                    text.appendChild(meta);
                    const addBtn = document.createElement("button");
                    addBtn.className = "btn btn-primary btn-small";
                    addBtn.textContent = "Add";
                    addBtn.addEventListener("click", () => {
                        addModelRow(r.comfy_folder, r.download_url, r.filename, r.size_mb || 0);
                        addBtn.disabled = true;
                        addBtn.textContent = "Added ✓";
                        log(`Civitai search result queued: ${r.name} -> ${r.comfy_folder}/${r.filename}`, "ok");
                        toast(`Added ${r.name}.`, "success");
                    });
                    rc.appendChild(text);
                    rc.appendChild(addBtn);
                    out.appendChild(rc);
                }
                out.scrollTop = out.scrollHeight;
                log(`Civitai search for "${action.query}" returned ${results.length} usable result(s).`);
                return `Found ${results.length} model(s) — click Add on any card below.`;
            }
            case "add_custom_node": {
                // Save the pack→URL to the custom-node registry AND append it to
                // the Custom Nodes box so the next pod launch installs it.
                const pack = String(action.pack || "").trim();
                const url = String(action.url || "").trim();
                if (!pack || !url) throw new Error("Both a pack name and a git URL are required.");
                if (!/^https?:\/\//i.test(url)) throw new Error(`"${url.slice(0, 60)}" is not a valid git URL.`);
                const res = await api("/api/custom-nodes/registry", {
                    method: "POST",
                    body: JSON.stringify({ pack, url }),
                });
                if (!res.ok) throw new Error(res.error || "Could not add the custom node to the registry.");
                // Append to the Custom Nodes box (dedupe by URL).
                const box = away() ? { get value() { return sessionForm(sid).nodes || ""; }, set value(v) { sessionForm(sid).nodes = v; } } : $("nodes-input");
                const existing = (box.value || "").split("\n").map((s) => s.trim()).filter(Boolean);
                if (!existing.includes(url)) {
                    existing.push(url);
                    box.value = existing.join("\n");
                }
                await refreshCustomNodes();
                log(`[Dashboard] Assistant added custom node pack: ${pack} -> ${url}`, "ok");
                return `Custom node pack "${pack}" added to the registry and the Custom Nodes box.`;
            }
            case "clear_models":
                if (away()) sessionForm(sid).models = [];
                else $("model-rows").replaceChildren();
                // SERVER QUEUE SYNC (fix 2026-08-31): empty the server queue too.
                syncServerQueue(sid);
                return "Model list cleared.";
            case "browse_models": {
                const res = await api("/api/models/browse", {
                    method: "POST",
                    body: JSON.stringify({
                        query: action.query || "",
                        sources: action.sources || ["civitai", "huggingface"],
                        types: action.types || ["Checkpoint", "LORA"],
                        sort: action.sort || "Highest Rated",
                        limit: action.limit || 10,
                    }),
                });
                const results = Array.isArray(res.results) ? res.results : [];
                const out = resultBox;
                if (!results.length) return "Browse finished: no usable models found.";
                // Group the top results into THREE curated combinations
                // (checkpoint + LoRA + settings), each with one "Add this
                // combination" button. This guarantees the user always gets
                // 3 pickable recipes regardless of what the AI model says.
                const checkpoints = results.filter((r) => (r.civitai_type || "").toUpperCase() === "CHECKPOINT");
                const loras = results.filter((r) => (r.civitai_type || "").toUpperCase() === "LORA");
                const combos = [];
                for (let i = 0; i < 3; i++) {
                    const ckpt = checkpoints[i] || checkpoints[0];
                    const lora = loras[i] || loras[0];
                    if (!ckpt) break;
                    combos.push({
                        checkpoint: ckpt,
                        lora: lora || null,
                        steps: 12,
                        cfg: 1.0,
                        sampler: "euler",
                        scheduler: "simple",
                    });
                }
                if (!combos.length) return "Browse finished: no checkpoint found to build combinations from.";
                const heading = document.createElement("div");
                heading.className = "action-title";
                heading.textContent = `3 curated combinations for "${action.query || "best models"}" — pick one`;
                out.appendChild(heading);
                const comboCards = [];
                combos.forEach((combo, idx) => {
                    const card = document.createElement("div");
                    card.className = "civitai-result combo-card";
                    const title = document.createElement("div");
                    title.className = "civ-name";
                    title.textContent = `Combination ${idx + 1}: ${combo.checkpoint.name}`;
                    card.appendChild(title);
                    const meta = document.createElement("div");
                    meta.className = "civ-meta";
                    const src = combo.checkpoint.source === "huggingface" ? "HuggingFace" : "Civitai";
                    let txt = `${src} checkpoint · base ${combo.checkpoint.base_model || "?"} · ${combo.checkpoint.size_mb ?? "?"} MB`;
                    if (combo.lora) txt += ` + LoRA ${combo.lora.name}`;
                    txt += ` · steps ${combo.steps} · CFG ${combo.cfg} · ${combo.sampler}/${combo.scheduler}`;
                    meta.textContent = txt;
                    card.appendChild(meta);

                    // When a combination is picked: queue its models, remove the
                    // other combination cards (they are now irrelevant), and
                    // show a summary of what is being used.
                    const selectCombination = (launch) => {
                        addModelRow(combo.checkpoint.comfy_folder, combo.checkpoint.download_url, combo.checkpoint.filename, combo.checkpoint.size_mb || 0);
                        if (combo.lora) addModelRow(combo.lora.comfy_folder, combo.lora.download_url, combo.lora.filename, combo.lora.size_mb || 0);
                        $("steps-input").value = combo.steps;
                        $("cfg-input").value = combo.cfg;
                        // Remove the other combo cards and the heading.
                        for (const c of comboCards) if (c !== card) c.remove();
                        const heading = out.querySelector(".action-title");
                        if (heading) heading.remove();
                        // Show a summary of the chosen models.
                        const summary = document.createElement("div");
                        summary.className = "civitai-result combo-card";
                        const sTitle = document.createElement("div");
                        sTitle.className = "civ-name";
                        sTitle.textContent = `✓ Using: ${combo.checkpoint.name}`;
                        summary.appendChild(sTitle);
                        const sMeta = document.createElement("div");
                        sMeta.className = "civ-meta";
                        let sTxt = `${src} checkpoint · base ${combo.checkpoint.base_model || "?"} · ${combo.checkpoint.size_mb ?? "?"} MB`;
                        if (combo.lora) sTxt += ` + LoRA ${combo.lora.name}`;
                        sTxt += ` · steps ${combo.steps} · CFG ${combo.cfg} · ${combo.sampler}/${combo.scheduler}`;
                        sMeta.textContent = sTxt;
                        summary.appendChild(sMeta);
                        card.replaceWith(summary);
                        log(`Combination ${idx + 1} selected: ${combo.checkpoint.name}${combo.lora ? " + " + combo.lora.name : ""}`, "ok");
                        if (launch) {
                            toast("Pod launching with this combination.", "success");
                        } else {
                            toast(`Combination ${idx + 1} added. You can launch the pod now.`, "success");
                        }
                    };

                    const addBtn = document.createElement("button");
                    addBtn.className = "btn btn-primary btn-small";
                    addBtn.textContent = "Add this combination";
                    addBtn.addEventListener("click", () => selectCombination(false));
                    card.appendChild(addBtn);
                    // A clear "continue" path so the user is never stuck after
                    // picking a combination — this queues the models AND
                    // launches the pod in one click.
                    const launchBtn = document.createElement("button");
                    launchBtn.className = "btn btn-ghost btn-small";
                    launchBtn.textContent = "Launch pod with this combination";
                    launchBtn.addEventListener("click", async () => {
                        launchBtn.disabled = true;
                        launchBtn.textContent = "Launching...";
                        try {
                            selectCombination(true);
                            await startPod();
                        } catch (err) {
                            launchBtn.disabled = false;
                            launchBtn.textContent = "Launch pod with this combination";
                            toast(`Launch failed: ${err?.message || err}`, "error");
                        }
                    });
                    card.appendChild(launchBtn);
                    comboCards.push(card);
                    out.appendChild(card);
                });
                out.scrollTop = out.scrollHeight;
                log(`Model browse for "${action.query || "best models"}" built ${combos.length} combination(s) from ${results.length} result(s).`);
                return `Here are 3 curated combinations — click "Add this combination" on the one you want, then launch the pod.`;
            }
            case "propose_combos": {
                const res = await api("/api/recipes/combos", {
                    method: "POST",
                    body: JSON.stringify({ prompt: action.prompt || "", limit: 3 }),
                });
                const combos = Array.isArray(res.combos) ? res.combos : [];
                const out = resultBox;
                if (!combos.length) return "The recipe library is empty — import recipes first (the library is the only source of models/settings).";
                const heading = document.createElement("div");
                heading.className = "action-title";
                heading.textContent = `3 combinations from your recipe library for "${action.prompt || "your request"}" — pick one`;
                out.appendChild(heading);
                const comboCards = [];
                combos.forEach((combo, idx) => {
                    const card = document.createElement("div");
                    card.className = "civitai-result combo-card";
                    const title = document.createElement("div");
                    title.className = "civ-name";
                    title.textContent = `Combination ${idx + 1}: ${combo.name || combo.checkpoint || "recipe"}`;
                    card.appendChild(title);
                    const meta = document.createElement("div");
                    meta.className = "civ-meta";
                    const loras = (combo.loras || []).map((l) => l.filename).join(", ");
                    let txt = `checkpoint ${combo.checkpoint || "?"}`;
                    if (loras) txt += ` + LoRA ${loras}`;
                    const s = combo.settings || {};
                    if (s.steps || s.cfg) txt += ` · steps ${s.steps ?? "?"} · CFG ${s.cfg ?? "?"}`;
                    if (s.sampler) txt += ` · ${s.sampler}/${s.scheduler || "?"}`;
                    meta.textContent = txt;
                    card.appendChild(meta);
                    const missing = (combo.missing_links || []).length;
                    if (missing) {
                        const warn = document.createElement("div");
                        warn.className = "civ-meta";
                        warn.style.color = "rgba(248, 113, 113, 0.9)";
                        warn.textContent = `⚠ ${missing} download link(s) missing — complete them in the Recipe Library before launching`;
                        card.appendChild(warn);
                    }
                    const selectCombination = () => {
                        // Queue each model from the library combo.
                        for (const m of combo.models || []) {
                            if (!m.url) continue;
                            const type = m.type === "models" ? "checkpoints" : (m.type || "checkpoints");
                            addModelRow(type, m.url, m.filename);
                        }
                        if (s.steps) $("steps-input").value = s.steps;
                        if (s.cfg) $("cfg-input").value = s.cfg;
                        for (const c of comboCards) if (c !== card) c.remove();
                        const h = out.querySelector(".action-title");
                        if (h) h.remove();
                        const summary = document.createElement("div");
                        summary.className = "civitai-result combo-card";
                        const sTitle = document.createElement("div");
                        sTitle.className = "civ-name";
                        sTitle.textContent = `✓ Using: ${combo.name || combo.checkpoint || "recipe"}`;
                        summary.appendChild(sTitle);
                        card.replaceWith(summary);
                        log(`Combination ${idx + 1} selected from library: ${combo.name || combo.checkpoint}`, "ok");
                        toast(`Combination ${idx + 1} added. You can launch the pod now.`, "success");
                    };
                    const addBtn = document.createElement("button");
                    addBtn.className = "btn btn-primary btn-small";
                    addBtn.textContent = "Add this combination";
                    addBtn.addEventListener("click", () => selectCombination(false));
                    card.appendChild(addBtn);
                    comboCards.push(card);
                    out.appendChild(card);
                });
                out.scrollTop = out.scrollHeight;
                log(`propose_combos built ${combos.length} library-sourced combination(s).`);
                return `Here are 3 combinations from your recipe library — click "Add this combination" on the one you want, then launch the pod.`;
            }
            case "use_recipe": {
                // Mirror the "Use" button: load the recipe and fill the form.
                const recipe = await api(`/api/recipes/${encodeURIComponent(action.value)}`);
                if (away()) {
                    const form = sessionForm(sid);
                    writeStoredField(form, "prompt", recipe.prompt || "");
                    writeStoredField(form, "negative", recipe.negative_prompt || "");
                    if (recipe.settings?.steps) writeStoredField(form, "steps", recipe.settings.steps);
                    if (recipe.settings?.cfg) writeStoredField(form, "cfg", recipe.settings.cfg);
                    queueGraphModels(recipe, sid);
                    Object.assign(form, { selectedRecipe: recipe.id, hint: `Using recipe "${recipe.name}" — its own graph will be submitted.`, hintHidden: false });
                    return `Recipe "${recipe.name}" selected — its own graph will be submitted.`;
                }
                $("prompt-input").value = recipe.prompt || "";
                $("negative-input").value = recipe.negative_prompt || "";
                if (recipe.settings?.steps) $("steps-input").value = recipe.settings.steps;
                if (recipe.settings?.cfg) $("cfg-input").value = recipe.settings.cfg;
                // ONLY the models the recipe's graph loads (fix 2026-08-29).
                queueGraphModels(recipe);
                state.selectedRecipe = recipe.id;
                const hint = $("recipe-source-hint");
                hint.hidden = false;
                hint.textContent = `Using recipe "${recipe.name}" — its own graph will be submitted.`;
                return `Recipe "${recipe.name}" selected — its own graph will be submitted.`;
            }
            case "save_workflow": {
                const res = await api("/api/workflows/save", {
                    method: "POST",
                    body: JSON.stringify({
                        name: action.name || "",
                        graph: action.graph || {},
                        context: action.context || "",
                        custom_nodes: action.custom_nodes || [],
                    }),
                });
                if (!res.ok) throw new Error(res.error || "Could not save workflow");
                return `Workflow saved to the library (${res.workflow_id}).`;
            }
            case "build_workflow": {
                // Build a fresh workflow from the queued models (the backend
                // picks the right loader per type) and make it the active
                // generation source. The graph's loader inputs are literally
                // the queued filenames, so ComfyUI can never reject it with
                // "value not in list" (seen live 2026-08-30).
                const res = await api("/api/workflows/build-from-models", {
                    method: "POST",
                    body: JSON.stringify({
                        name: action.name || "",
                        params: action.params || {},
                        context: action.context || "",
                        custom_nodes: action.custom_nodes || [],
                        session_id: sid,
                    }),
                });
                if (!res.ok) throw new Error(res.error || "Could not build workflow");
                // Make it the active workflow in the dropdown.
                const opt = [...$("workflow-select").options].find((o) => o.value === res.workflow_id);
                if (opt && away()) sessionForm(sid).workflow = res.workflow_id;
                else if (opt) $("workflow-select").value = res.workflow_id;
                return `Workflow built from the queued models (${res.workflow_id}) and selected.`;
            }
            case "launch_pod": needOpen(); await startPod(); return "Pod launch started.";   // startPod reads the form on screen
            case "terminate_pod": await terminatePod(sid); return "Pod terminated.";
            case "generate": {
                // READINESS GATE (fix 2026-09-01, seen live 2026-08-31 23:11:53):
                // the action-card path (individual Approve / Approve All) fired
                // generate ~1 s after launch_pod while ComfyUI was still booting.
                // The plan executor already waits for pod readiness before
                // generate; the bare action path did NOT. Wait here so a generate
                // action never submits before ComfyUI is ready (the backend also
                // waits, but the user may terminate the pod during the long
                // pre-submission phase, which then 404s /prompt on the dead pod).
                // built now, from this session's form: the user may open another one during the wait
                const payload = buildGeneratePayload(away() ? sessionForm(sid) : readVisibleForm());
                if (!payload) return "Nothing was queued — see the message.";
                const owner = sid || ownSessionId();
                const st = await fetchPodStatus(sid);
                if (!st || !st.comfy_ready) {
                    log("[Dashboard] Pod is not ready yet — waiting for setup to finish before generating...", "warn");
                    const ready = await waitForPodReady(1500, sid);
                    if (!ready) throw new Error("The pod did not become ready in time — generation cancelled.");
                    log("[Dashboard] Pod is ready — generating now.", "ok");
                }
                await submitGeneratePayload(payload, owner);
                return "Image queued — the pod will generate it when its turn comes.";
            }
            case "edit": {
                // UNIFIED MEMORY EDIT (user mandate 2026-09-25): ONE endpoint
                // dispatches by target (guidelines | knowledge | taste_profile |
                // model:<filename>). The backend rejects an unknown target or a
                // find that is not verbatim in the shown text.
                const res = await api("/api/assistant/edit/apply", {
                    method: "POST",
                    body: JSON.stringify({
                        target: action.target || "",
                        find: action.find || "",
                        replace: action.replace || "",
                        reason: action.reason || "",
                        episodes: Array.isArray(action.episodes) ? action.episodes.map(String) : [],
                        round: action.round && typeof action.round === "object" ? action.round : null,
                        // STRUCTURED MODEL-KNOWLEDGE APPEND (session 223): the
                        // no-anchoring form for model-knowledge appends.
                        field: action.field || "",
                        append: action.append || "",
                        // OPEN-QUESTION EDIT (user decision 2026-10-01): a
                        // structured add/remove of one open question.
                        op: action.op || "",
                        section: action.section || "",
                        kind: action.kind || "",
                        text: action.text || "",
                        // open_questions op "replace" (2026-11-28): `text` is
                        // the question being replaced, `new_text` its replacement.
                        new_text: action.new_text || "",
                    }),
                });
                if (!res.ok) throw new Error(res.error || "Edit rejected");
                const marked = res.episodes_marked ? ` (${res.episodes_marked} episode(s) distilled.)` : "";
                const roundNote = res.round_recorded ? " Calibration round recorded." : "";
                return (res.message || "Memory updated.") + marked + roundNote;
            }
            case "request_visual_log": {
                needOpen();   // it answers with a chat message, which goes to the open session
                // VISUAL TASTE ANALYSIS consent gate (user-approved plan
                // 2026-09-25): approving fetches the calibration log ONCE and
                // hands it to the AI as the next chat message.
                const qs = new URLSearchParams();
                if (action.criterion) qs.set("criterion", String(action.criterion));
                if (action.limit) qs.set("limit", String(action.limit));
                const res = await api(`/api/assistant/visual-taste/log${qs.toString() ? `?${qs}` : ""}`);
                const logText = res?.log || "(the calibration log could not be loaded)";
                needOpen();
                setTimeout(() => {
                    $("assistant-input").value =
                        `[VISUAL CALIBRATION LOG — the user APPROVED your request${action.criterion ? ` (criterion: ${String(action.criterion)})` : ""}. Use this ONLY for the current request and do NOT treat it as durable memory; durable taste lines belong in the visual profile via edit (target: taste_profile).]\n\n` +
                        logText;
                    sendAssistantMessage();
                }, 300);
                return "Visual calibration log approved — attaching it to the next message.";
            }
            case "request_raw_access": {
                needOpen();
                // USER PERMISSION GATE (user mandate 2026-08-25): raw data is
                // NEVER attached automatically. Approving this action fetches a
                // bounded digest ONCE and hands it to the AI as the next chat
                // message; it is up to the AI to use it only for this request.
                const data = await api("/api/tracking");
                needOpen();
                const gens = Array.isArray(data?.generations) ? data.generations.slice(-20) : [];
                const base = (p) => String(p || "").replace(/^.*[\\\\/]/, "");
                const digest = gens.map((g) => {
                    const fb = g.feedback || {};
                    return `${base(g.output)}: model=${g.checkpoint || "?"} steps=${g.steps ?? "?"} cfg=${g.cfg ?? "?"} sampler=${g.sampler || "?"}${fb.note ? ` | feedback:"${fb.note}"` : ""}`;
                }).join("\n");
                setTimeout(() => {
                    $("assistant-input").value =
                        `[RAW DATA ACCESS — the user APPROVED your request. Scope: ${String(action.scope || "recent tracking history")}. Use this ONLY for the current request and do NOT treat it as durable memory; durable knowledge still belongs in the guidelines file via edit (target: guidelines).]\n\n` +
                        `Recent tracked generations (raw, oldest first):\n${digest || "(none recorded)"}`;
                    sendAssistantMessage();
                }, 300);
                return "Raw data approved — attaching the digest to the next message.";
            }
            case "record_feedback": {
                const res = await api("/api/tracking/feedback", {
                    method: "POST",
                    body: JSON.stringify({
                        output: action.output || "",
                        note: action.note || "",
                    }),
                });
                return "Feedback recorded.";
            }
            case "collect_feedback": {
                // Open the structured rating form for the given output image.
                let output = action.output || "";
                if (!output) {
                    // ROBUSTNESS (2026-09-20, seen live): the AI sometimes emits
                    // collect_feedback with an EMPTY output, which used to throw
                    // and fail the whole agent run (too_many_failures) even
                    // though the image was generated fine. Auto-fill it from the
                    // most recent generated image (the /api/outputs list is
                    // newest-first) so the step can never fail the run.
                    try {
                        const items = await fetchOutputsList(true);
                        if (Array.isArray(items) && items.length) {
                            output = items[0].name || "";
                        }
                    } catch (e) { /* fall through — skip gracefully below */ }
                }
                if (!output) {
                    // No output image known at all — skip gracefully instead of
                    // failing the run.
                    return "Feedback form skipped (no output image available to rate).";
                }
                // Resolve the correct dated URL: the AI only knows the filename
                // (e.g. 140500_....png) but the file lives in a dated subfolder
                // (/outputs/2026-08-25/...). Query the gallery to find it, and
                // also pull any existing feedback to pre-fill the form.
                const resolved = await resolveOutputUrl(output);
                const url = resolved.url || outputUrlFromPath(output) || `/outputs/${output}`;
                const asker = action._sid && chatContexts.get(action._sid);
                if (asker && asker !== visibleChat) asker.pendingFeedback = [output, url, resolved.feedback];  // opens when that session is shown
                else openFeedbackModal(output, url, resolved.feedback);
                return "Feedback form opened — please rate the image.";
            }
            case "update_preferences": {
                const res = await api("/api/tracking/preferences", {
                    method: "POST",
                    body: JSON.stringify({ preferences: action.preferences || {} }),
                });
                return "Preferences updated.";
            }
            case "add_listener": {
                const res = await api("/api/listeners", {
                    method: "POST",
                    body: JSON.stringify({ condition: action.condition || {}, response: action.response || "" }),
                });
                if (!res.ok) throw new Error(res.error || "Could not add the listener.");
                return `Listener registered (${res.listener?.id || ""}) — it will fire when "${(action.condition || {}).event || "?"}" happens.`;
            }
            case "remove_listener": {
                const id = action.listener_id || "";
                if (!id) throw new Error("remove_listener needs a listener_id.");
                const res = await api(`/api/listeners/${encodeURIComponent(id)}`, { method: "DELETE" });
                if (!res.ok) throw new Error(res.error || "Could not remove the listener.");
                return `Listener ${id} removed.`;
            }
            case "create_character": {
                // CHARACTERS & BODY TYPES (fix 2026-09-27, seen live): the AI
                // proposes these as approval-required actions, but applyAction
                // had NO case for them — approving a rendered card threw
                // "Unknown action type: create_character". Route to the same
                // endpoints the Characters view uses.
                const res = await api("/api/characters", {
                    method: "POST",
                    body: JSON.stringify(extractCreateDef(action)),
                });
                if (!res || !res.ok) throw new Error((res && res.error) || "Could not create the character");
                if (typeof refreshCharacters === "function") { try { await refreshCharacters(); } catch (e) { /* best-effort */ } }
                return `Character "${(res.character || {}).name || ""}" created (id=${(res.character || {}).id || ""}).`;
            }
            case "edit_character": {
                const id = action.id || (typeof action.character === "string" ? action.character : "");
                if (!id) throw new Error("edit_character needs an id.");
                let changes = action.changes;
                if (!changes || typeof changes !== "object") {
                    changes = (action.character && typeof action.character === "object") ? action.character : {};
                }
                if ((!changes || !Object.keys(changes).length) && (action.find != null || action.replace != null)) {
                    changes = { appearance: action.replace || action.find || "" };
                }
                const res = await api(`/api/characters/${encodeURIComponent(id)}`, {
                    method: "POST",
                    body: JSON.stringify(changes),
                });
                if (!res || !res.ok) throw new Error((res && res.error) || "Could not update the character");
                if (typeof refreshCharacters === "function") { try { await refreshCharacters(); } catch (e) { /* best-effort */ } }
                return `Character "${(res.character || {}).name || id}" updated (v${(res.character || {}).version ?? "?"}).`;
            }
            case "create_body_type": {
                const res = await api("/api/body-types", {
                    method: "POST",
                    body: JSON.stringify(extractCreateDef(action)),
                });
                if (!res || !res.ok) throw new Error((res && res.error) || "Could not create the body type");
                if (typeof refreshBodyTypes === "function") { try { await refreshBodyTypes(); } catch (e) { /* best-effort */ } }
                return `Body type "${(res.body_type || {}).name || ""}" created (id=${(res.body_type || {}).id || ""}).`;
            }
            case "edit_body_type": {
                const id = action.id || (typeof action.body_type === "string" ? action.body_type : "");
                if (!id) throw new Error("edit_body_type needs an id.");
                let changes = action.changes;
                if (!changes || typeof changes !== "object") {
                    changes = (action.body_type && typeof action.body_type === "object") ? action.body_type : {};
                }
                if ((!changes || !Object.keys(changes).length) && (action.find != null || action.replace != null)) {
                    changes = { physique: action.replace || action.find || "" };
                }
                const res = await api(`/api/body-types/${encodeURIComponent(id)}`, {
                    method: "POST",
                    body: JSON.stringify(changes),
                });
                if (!res || !res.ok) throw new Error((res && res.error) || "Could not update the body type");
                if (typeof refreshBodyTypes === "function") { try { await refreshBodyTypes(); } catch (e) { /* best-effort */ } }
                return `Body type "${(res.body_type || {}).name || id}" updated (v${(res.body_type || {}).version ?? "?"}).`;
            }
            case "train_lora": {
                // LORA TRAINING START (fix 2026-11-26): the agent emits train_lora with
                // no plan and no approval card (the LoRA-creation conversation IS the
                // consent). The frontend had NO handler for it, so Approve / Approve All
                // failed with "Unknown action type: train_lora" and the training never
                // started (seen live 2026-11-26). Route it to the same /api/training/start
                // the Train window uses.
                const photos = Array.isArray(action.photos) ? action.photos
                    : (Array.isArray(action.photo_filenames) ? action.photo_filenames : []);
                if (!photos.length) throw new Error("train_lora needs photos.");
                const tgt = (action.target && typeof action.target === "object") ? action.target : {};
                const body = {
                    name: String(action.name || "").trim(),
                    photo_filenames: photos.map(String),
                    trigger_word: String(action.trigger_word || "").trim(),
                    caption: String(action.caption || "").trim(),
                    steps: parseInt(action.steps, 10) || 2000,
                    captions: Array.isArray(action.captions) ? action.captions.map(String) : [],
                    lora_type: String(action.lora_type || "").trim(),
                    target_kind: String(action.target_kind || tgt.kind || "").trim(),
                    target_id: String(action.target_id || tgt.id || "").trim(),
                    base_model: String(action.base_model || "").trim(),
                    note: String(action.note || "").trim(),
                    started_by: "agent",
                };
                if (!body.name) throw new Error("train_lora needs a name.");
                const res = await api("/api/training/start", { method: "POST", body: JSON.stringify(body) });
                if (!res || !res.ok) throw new Error((res && res.error) || "Could not start the training");
                if (typeof pollTrainingPods === "function") { try { pollTrainingPods(); } catch (e) { /* best-effort */ } }
                return `Training "${body.name}" started on its own pod — track it on the Characters page.`;
            }
            case "save_reference": {
                const srcKind = String(action.source || "output").toLowerCase();
                const srcName = String(action.name || action.filename || "").trim();
                if (!srcName) throw new Error("No image was named to save.");
                const sources = srcKind === "output"
                    ? [{ kind: "output", name: srcName }]
                    : [{ kind: "reference", filename: srcName }];
                const body = {
                    title: String(action.title || "").trim(),
                    description: String(action.description || "").trim(),
                    category: String(action.category || "").trim(),
                    sources,
                };
                if (!body.category) throw new Error("Pick a category before saving.");
                const res = await api("/api/saved-references", { method: "POST", body: JSON.stringify(body) });
                if (!res || !res.ok) throw new Error((res && res.error) || "save failed");
                toast(`Saved reference “${body.title || body.category}”.`, "success");
                return `Saved reference “${body.title || body.category}”.`;
            }
            case "set_default_models": {
                // DEFAULT MODEL STACK SAVE (fix 2026-12-01, seen live): approving a
                // set_default_models card failed with "Unknown action type" because
                // applyAction had no case and there was no save endpoint. Route it
                // to the same POST the GET /api/default-models reader mirrors.
                // 2026-12-22: no longer saves — it only creates the approval proposal.
                const models = Array.isArray(action.models) ? action.models : [];
                if (!models.length) throw new Error("set_default_models needs a models list.");
                _proposeDefaultSet(action);
                return "Default model stack change sent to the approval card; nothing is saved until you approve it there.";
            }
            case "set_video_default_models": {
                _proposeDefaultSet(action);
                return "Video default set change sent to the approval card; nothing is saved until you approve it there.";
            }
            default: throw new Error(`Unknown action type: ${action.type}`);
        }
    }

    /* Export the closure-scoped action executor + action labeler so the
       module-level agent websocket handlers (handleAgentApproval, the
       agent_form_update bridge) can use them. AgentLoop form-fill steps are
       applied through this same applyAction path. */
    window.__applyAgentAction = applyAction;
    window.__describeAgentAction = describeAction;

    /* Stateful agent helpers: poll the app state until a condition is met.
       These let the agent WAIT for the pod to boot and models to install
       before proceeding — fixing the "generated before models installed"
       bug (observed 2026-08-25). */
    function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }

    /* Shared wait for pod readiness. Polls every 3s AND resolves instantly
       when a "pod_ready" websocket event arrives (the backend broadcasts it
       the moment ComfyUI is up), so the plan does not sit idle waiting for
       the next poll after the pod becomes ready (user report 2026-08-25). */
    let _podReadyResolvers = [];
    // a waiter wakes only for its own session's pod_ready (an event without an id wakes all)
    window.__resolvePodReady = (ready, eventSid) => {
        const woken = _podReadyResolvers.filter((w) => !eventSid || w.sid === eventSid);
        _podReadyResolvers = _podReadyResolvers.filter((w) => !woken.includes(w));
        for (const w of woken) w.resolve(ready);
    };
    async function waitForPodReady(timeoutSec, sid = window.crdSessionId()) {
        const deadline = Date.now() + timeoutSec * 1000;
        await Promise.race([new Promise((resolve) => { _podReadyResolvers.push({ sid, resolve }); }), sleep(3000)]);
        while (Date.now() < deadline) {
            try {
                const st = await fetchPodStatus(sid);
                if (st && st.status === "running" && st.comfy_ready) {
                    log(`[Dashboard] Pod is ready (status=${st.status}, comfy_ready=${st.comfy_ready}).`, "ok");
                    return true;
                }
            } catch (err) {
                log(`[Dashboard] Pod status poll failed: ${err?.message || err}`, "err");
            }
            await sleep(3000);
        }
        log(`[Dashboard] Pod did not become ready within ${timeoutSec}s.`, "err");
        return false;
    }

    async function waitForModelInstalled(filename, timeoutSec) {
        // LIVE-DOWNLOAD WAIT (fix 2026-09-01, seen live 08:20 run): the old
        // code returned TRUE the moment comfy_ready was true — it never waited
        // for the model to actually appear, so the plan executor fired generate
        // while the live download was still in flight and the generate hung
        // silently. Now it polls the pod's /downloads endpoint (live-download
        // progress) and waits for the model to leave the "active" list (i.e.
        // the download finished) before returning.
        const deadline = Date.now() + timeoutSec * 1000;
        const sid = window.crdSessionId();
        while (Date.now() < deadline) {
            try {
                const st = await fetchPodStatus(sid);
                if (st && st.status === "running" && st.comfy_ready) {
                    // Check the live-download store: is this model still active?
                    const dl = await api(withSid("/api/pod/live-downloads", sid));
                    const active = (dl && Array.isArray(dl.active)) ? dl.active : [];
                    const done = (dl && Array.isArray(dl.done)) ? dl.done : [];
                    const failed = (dl && Array.isArray(dl.failed)) ? dl.failed : [];
                    const stillActive = active.some((a) => a.name === filename);
                    const isDone = done.some((d) => d.name === filename);
                    const isFailed = failed.some((f) => f.name === filename);
                    if (isFailed) {
                        log(`[Dashboard] Live download FAILED for ${filename} — generation will fail.`, "err");
                        return true;  // let generate surface the real error
                    }
                    if (isDone || !stillActive) {
                        log(`[Dashboard] Model install check: ${filename} finished downloading.`, "ok");
                        return true;
                    }
                    const a = active.find((x) => x.name === filename);
                    const pct = a && a.total_mb ? Math.round(100 * (a.downloaded_mb || 0) / a.total_mb) : 0;
                    log(`[Dashboard] Waiting for ${filename} to finish downloading — ${a ? `${a.downloaded_mb || 0}/${a.total_mb || "?"} MB (${pct}%) at ${a.speed_mbs || 0} MB/s` : "not started yet"}...`, "ok");
                }
            } catch (err) {
                log(`[Dashboard] Model install poll failed: ${err?.message || err}`, "err");
            }
            await sleep(5000);
        }
        log(`[Dashboard] Model install wait timed out after ${timeoutSec}s.`, "err");
        return true;  // don't hard-fail; generation will surface any error
    }

    /* Wait for the user to pick a model combination after a browse_models
       step. Polls the model rows until at least one model is queued (the
       "Add this combination" / "Launch pod" buttons call addModelRow). This
       prevents the plan from launching a pod with a placeholder model. */
    async function waitForModelSelection(timeoutSec, baselineCount = 0) {
        // BASELINE FIX (user report 2026-08-25): waiting for "any model" was
        // satisfied by models queued BEFORE the browse, so the plan blew
        // straight through the pause and launched without a pick. We now wait
        // for the count to EXCEED the pre-browse baseline — i.e. a NEW pick.
        const deadline = Date.now() + timeoutSec * 1000;
        while (Date.now() < deadline) {
            if (collectModels().length > baselineCount) {
                log(`[Dashboard] New model selection detected: ${collectModels().length} queued (baseline was ${baselineCount}).`, "ok");
                return true;
            }
            await sleep(2000);
        }
        log(`[Dashboard] No NEW model selected within ${timeoutSec}s (baseline ${baselineCount}).`, "err");
        return false;
    }

    /* Wait for a generation to finish and return the newest output file.
       The backend broadcasts a "generation_done" event over the websocket;
       we also poll /api/outputs as a fallback so the plan executor reliably
       detects the saved image even if the websocket event is missed. */
    async function waitForGenerationDone(timeoutSec) {
        const deadline = Date.now() + timeoutSec * 1000;
        let lastSeen = null;
        try {
            const before = await fetchOutputsList(true);
            lastSeen = (Array.isArray(before) && before.length) ? before[0].name : null;
        } catch (err) {
            log(`[Dashboard] Could not read outputs before generation: ${err?.message || err}`, "err");
        }
        while (Date.now() < deadline) {
            try {
                const items = await fetchOutputsList(true);
                if (Array.isArray(items) && items.length) {
                    const newest = items[0];
                    // A new file appeared (or the newest changed) → generation done.
                    if (newest.name !== lastSeen) {
                        log(`[Dashboard] Generation output detected: ${newest.name}`, "ok");
                        return { name: newest.name, url: newest.url };
                    }
                }
            } catch (err) {
                log(`[Dashboard] Output poll failed: ${err?.message || err}`, "err");
            }
            await sleep(5000);
        }
        log(`[Dashboard] No new output detected within ${timeoutSec}s.`, "err");
        return null;
    }

    /* Agent-mode plan: render an ordered checklist the user approves as a
       whole. Approving executes each step in sequence via applyAction. Steps
       that need a decision (e.g. picking a model from browse results) are
       marked and pause for the user. */
    /* Per-step type icon for the plan card (UI refinement 2026-09-26). */
    function _stepIcon(type) {
        switch (type) {
            case "set_prompt": return "✎";
            case "set_negative_prompt": return "🚫";
            case "add_model": return "📦";
            case "set_default_models": return "📚";
            case "use_default_models": return "📚";
            case "build_workflow": return "🧩";
            case "launch_pod": return "🚀";
            case "enqueue_generation": return "🖼";
            case "generate_nano_banana": return "🖼";
            case "generate": return "🖼";
            case "use_recipe": return "📖";
            case "browse_models": return "🔍";
            default: return "•";
        }
    }

    /* Build the per-image "details" dropdown shown in the plan card (user
       request 2026-09-28): titled with the concept name, its body lists the
       prompt, negative prompt, models and settings the app will use for THAT
       image. Every value comes from the plan the app already parses to run the
       job — nothing extra is asked of the AI. */
    function buildPlanImageDetails(conceptName, genAction, allSteps) {
        const details = document.createElement("details");
        details.className = "plan-image";
        details.open = false;
const summary = document.createElement("summary");
        // IMAGE STATUS ONLY (user request 2026-11-29): the per-image line shows
        // the ⏳/✅/❌ status only — the old 🖼 image emoji was noise and is gone.
        const statusSpan = document.createElement("span");
        statusSpan.className = "plan-image-status";
        statusSpan.textContent = "⏳";
        // BUG FIX (user report 2026-11-30, "Proposed plan card status"): the
        // ⏳ never turned into ✅/❌ because nothing assigned the element —
        // _markNextPlanImage reads details._statusEl, which stayed undefined
        // and silently skipped the status swap.
        details._statusEl = statusSpan;
        summary.appendChild(statusSpan);
        const label = document.createElement("span");
        label.className = "plan-image-label";
        label.textContent = conceptName;
        summary.appendChild(label);
        details.appendChild(summary);

        const body = document.createElement("div");
        body.className = "plan-image-body";
        const params = (genAction && genAction.params) || {};
        let models = Array.isArray(genAction && genAction.models) ? genAction.models.slice() : [];
        // Fall back to the plan's own set_prompt / set_negative_prompt steps
        // when the enqueue job does not repeat them. Models are never borrowed
        // from other steps: the server works out each job's full set.
        let prompt = params.prompt || (genAction && genAction.prompt) || "";
        let negative = params.negative_prompt || "";
        if (!prompt || !negative) {
            for (const step of (allSteps || [])) {
                const a = (step && step.action) || {};
                if (!prompt && a.type === "set_prompt") prompt = a.value || a.prompt || a.text || "";
                if (!negative && a.type === "set_negative_prompt") negative = a.value || a.negative_prompt || "";
            }
        }
        const addRow = (key, value) => {
            const row = document.createElement("div");
            row.className = "plan-image-row";
            const k = document.createElement("div");
            k.className = "plan-image-key";
            k.textContent = key;
            const v = document.createElement("div");
            v.className = "plan-image-val";
            v.textContent = value;
            row.appendChild(k);
            row.appendChild(v);
            body.appendChild(row);
        };
        addRow("Prompt", prompt || "(not set)");
        addRow("Negative prompt", negative || "(not set)");
        // MODELS + LoRA STRENGTHS (user report 2026-11-28, "Lora strength in
        // proposed plan"): each LoRA's strength is shown on ITS OWN line inside
        // the Models section — there is NO separate "LoRA strengths" section.
        // A strength is matched to its model line by filename (or basename).
        const loraStrengths = (params.lora_strengths && typeof params.lora_strengths === "object") ? params.lora_strengths : {};
        const _loraBase = (s) => String(s || "").replace(/\\/g, "/").split("/").pop();
        const _strengthFor = (filename) => {
            const b = _loraBase(filename);
            for (const [k, v] of Object.entries(loraStrengths)) {
                if (_loraBase(k) === b) return v;
            }
            return null;
        };
        const modelLines = models.map((m) => {
            const st = _strengthFor(m.filename);
            return `${m.filename || "(name unknown)"}${m.type ? ` [${m.type}]` : ""}${st != null ? ` @${st}` : ""}`;
        });
        // A LoRA strength with no matching model line is still shown (as its own
        // LoRA line) so no strength is ever hidden.
        const _modelBases = new Set(models.map((m) => _loraBase(m.filename)));
        for (const [fn, st] of Object.entries(loraStrengths)) {
            if (!_modelBases.has(_loraBase(fn))) modelLines.push(`${fn} [loras] @${st}`);
        }
        addRow("Models", modelLines.length ? modelLines.join("\n") : "(none)");
        const modelsVal = body.lastChild.querySelector(".plan-image-val");
        // The server's full list for this job (name, kind, strength) replaces
        // the step's own partial one; one "name [kind] @strength" line each.
        details._setModels = (list) => {
            if (!Array.isArray(list) || !list.length) return;
            modelsVal.textContent = list.map((m) =>
                `${m.name || "(name unknown)"}${m.kind ? ` [${m.kind}]` : ""}${m.strength != null ? ` @${m.strength}` : ""}`).join("\n");
        };
        details._setModels(genAction && genAction.resolved_models);
        const settings = [];
        if (params.steps !== undefined) settings.push(`steps=${params.steps}`);
        if (params.cfg !== undefined) settings.push(`cfg=${params.cfg}`);
        if (params.sampler) settings.push(`sampler=${params.sampler}`);
        if (params.scheduler) settings.push(`scheduler=${params.scheduler}`);
        if (params.seed !== undefined) settings.push(`seed=${params.seed}`);
        if (settings.length) {
            addRow("Settings", settings.join(", "));
        } else {
            // MISSING-SETTINGS WARNING (fix 2026-11-25, report "Model defaults
            // for image parameters"): the AI omitted steps/cfg/sampler/scheduler
            // for this job, so it will render on the generic fallback. Surface
            // that loudly instead of a quiet "(model defaults)".
            const row = document.createElement("div");
            row.className = "plan-image-row";
            const k = document.createElement("div");
            k.className = "plan-image-key";
            k.textContent = "Settings";
            const v = document.createElement("div");
            v.className = "plan-image-val plan-image-warn";
            v.textContent = "⚠ MISSING — the AI did not give this job its steps/cfg/sampler/scheduler, so it will render on the generic fallback. Ask the AI to fix this plan.";
            row.appendChild(k);
            row.appendChild(v);
            body.appendChild(row);
        }
        // (LoRA strengths are shown inline in the Models row above — user report
        // 2026-11-28: no separate "LoRA strengths" section.)
        details.appendChild(body);
        return details;
    }

    // Display only: ask the server which models each job will really use. The
    // answer goes onto the card, never onto the plan that gets run. On any
    // failure the card keeps the models the step itself names.
    async function fillPlanModels(card, plan, imageJobs, sid) {
        const slots = Array.from(card.querySelectorAll(":scope > details.plan-image"));
        if (!slots.length) return;
        try {
            const res = await api("/api/plan/resolve-models", { method: "POST", body: JSON.stringify({ plan, session_id: sid }) });
            const steps = (res && res.steps) || [];
            imageJobs.forEach((s, i) => {
                if (slots[i] && slots[i]._setModels) slots[i]._setModels(steps[plan.indexOf(s)]);
            });
        } catch (err) {
            log(`[Dashboard] Plan card: could not get the model list (${err?.message || err}).`, "warn");
        }
    }

    /* Render a received plan as the plan card and hand it to the server-side agent. The one launch path,
       used by a finished reply and by the plan writer's "Run updated plan" button. */
    /* The user's launch choices as they are on screen right now. */
    function readLaunchPicks() {
        return {
            user_gpu_id: $("gpu-select") ? $("gpu-select").value || "" : "",
            use_baked_image: $("use-baked-image") ? $("use-baked-image").checked : false,
            strict_gpu: $("strict-gpu") ? $("strict-gpu").checked : false,
            active_character: activeCharacterId || "",
        };
    }

    async function sendPlanToAgent(plan, { text, conceptNames, runSessionId, planTransientEl, picks = readLaunchPicks() }) {
        // the session that asked for the plan, which may not be the one on screen
        const cc = chatContexts.get(runSessionId) || firstChat();
        const transcriptLines = cc.transcriptLines, assistantHistory = cc.assistantHistory;
        const sent = cc === visibleChat ? state : (cc.saved || {});
        const planCard = renderPlanCard(plan, { conceptNames, sessionId: runSessionId === "default" ? "" : runSessionId });
        planCard._sid = cc.sid;
        // Strip the legacy Approve/Deny buttons (frontend execution is
        // replaced by the server loop — approving here would be wrong).
        // FIXED (2026-09-20, found by the test harness): `hidden = true`
        // alone is OVERRIDDEN by the CSS rule `.action-buttons { display:
        // flex }` (style.css), so the buttons stayed VISIBLE and a user
        // could click "Approve Plan" on the read-only card, firing the
        // legacy client-side executor in parallel with the server
        // AgentLoop (the run then stuck at 'awaiting_approval' while the
        // legacy executor created the pod). Set display:none too.
        const btns = planCard.querySelector(".action-buttons");
        if (btns) {
            btns.hidden = true;
            btns.style.display = "none";
        }
        planCard.classList.add("agent-readonly");
        // PLAN STATUS LINE (user request 2026-09-28): the green "sending"
        // card is replaced by a Thinking-style line on the card
        // background — green text + a spinner. It is transformed into
        // the grey "Agent run started" line when the run starts.
        const planStatusEl = makePlanStatusLine("sending", "Sending plan to engine");
        planCard._planStatus = planStatusEl;
        planCard.appendChild(planStatusEl);
        // GENERATION BLOCK (UI refinement 2026-09-26): wrap this plan in a
        // .gen-block so the progress card, the agent step timeline, and the
        // result image all group under it as ONE discrete generation. This
        // is what makes MULTIPLE generations in one chat read cleanly.
        const genBlock = document.createElement("div");
        genBlock.className = "gen-block";
        genBlock.appendChild(planCard);
        const genDest = genHome(cc);
        genDest.appendChild(genBlock);
        if (genDest && genDest.id === "chat-gen-list") openGenPanel();
        if (cc === visibleChat) activeGenBlock = genBlock; else cc.genBlock = genBlock;
        // AGENT ACTIONS DROPDOWN (user request 2026-09-26): created NOW
        // (before the run starts) so the FIRST agent step line lands in
        // it — the run's step events can arrive before the
        // /api/agent/start response is processed. The "started" status
        // is inserted BEFORE this dropdown when the run starts, so the
        // order reads: sending → started → Agent actions → finished.
        const actionsDetails = document.createElement("details");
        actionsDetails.className = "agent-actions";
        const actionsSummary = document.createElement("summary");
        actionsSummary.textContent = "Agent actions";
        actionsDetails.appendChild(actionsSummary);
        const actionsBody = document.createElement("div");
        actionsBody.className = "agent-actions-body";
        actionsDetails.appendChild(actionsBody);
        planCard.appendChild(actionsDetails);
        planCard._agentActionsBody = actionsBody;
        if (cc === visibleChat) activeAgentActionsBody = actionsBody; else cc.actionsBody = actionsBody;
        // a plan that arrives for a hidden session is that session's last plan, not the open one's
        if (cc === visibleChat) window.__lastPlanCard = planCard;
        else (_bags[cc.sid] || (_bags[cc.sid] = { flags: {}, reopenHidden: true })).flags.__lastPlanCard = planCard;
        transcriptLines.push(`   [Proposed plan: ${plan.length} step(s) — sent to the agent engine]`);
        // Register so agent_run_started / agent_run_done can reach it.
        window.__agentPlanCards = window.__agentPlanCards || new Map();
        window.__agentPlanCards.set(planCard, { plan, card: planCard });
        try {
            // The run's "goal" should be the user's SUBSTANTIVE request,
            // not the throwaway confirmation that just got sent. Use the
            // last real user goal in history when the latest message is a
            // short ack like "sounds good" / "yes" / "ok" (seen live:
            // the run's goal was literally "Sounds good").
            let goalText = String(text || "").trim();
            const isShortAck = /^(yes|yep|yeah|ok|okay|sounds? good|perfect|great|go ahead|do it|sure)\b/i.test(goalText) && goalText.split(/\s+/).length <= 4;
            if (isShortAck) {
                for (let i = assistantHistory.length - 1; i >= 0; i--) {
                    const h = assistantHistory[i];
                    if (h && h.role === "user" && typeof h.content === "string") {
                        const c = h.content.trim();
                        if (c && c.length > 20 && !/^\[FEEDBACK/.test(c)) {
                            goalText = c.slice(0, 500);
                            break;
                        }
                    }
                }
            }
            // USER GPU CONTROL (user mandate 2026-08-31): send the GPU
            // the user has selected in the dropdown so the agent's
            // launch_pod uses it. The AI can never choose a GPU.
            const userGpuId = picks.user_gpu_id;
            // AUTO-SELECT TRACKING (fix 2026-09-27, seen live 18:46 run):
            // when the agent runs with NO GPU in the dropdown, the backend
            // auto-picks one and updatePodUi() then writes that GPU into
            // the dropdown. Mark it as auto-selected so the termination
            // reset clears the dropdown and the NEXT run auto-selects
            // again. A GPU the user picked by hand (non-empty dropdown)
            // is preserved (flag stays false).
            const askedSid = runSessionId === "default" ? "" : runSessionId;
            if (askedSid === window.crdSessionId()) state.gpuAutoSelected = !userGpuId;
            else if (_bags[askedSid]) _bags[askedSid].gpuAuto = !userGpuId;
            // PERSISTED TOGGLE (2026-09-22): send the user's pre-built
            // ComfyUI image choice with every agent run so the agent's
            // launch_pod uses the SAME image the user picked in the UI
            // (the AI can never change this — user preference only).
            const useBakedImage = picks.use_baked_image;
            // STRICT GPU MODE (2026-09-24, user request): the user's
            // "Use ONLY my picked GPU" choice rides with every agent run
            // so a sold-out pick FAILS instead of being substituted.
            const strictGpu = picks.strict_gpu;
            // RELIABILITY NET (report "Image names in plan", 2026-11-25):
            // if a generation step has no post_title of its own, fill it
            // from the concept name the AI printed for that image (in
            // order), so the image still carries a real, short name into
            // the plan card AND the saved PNG (the Civitai post title).
            if (Array.isArray(conceptNames) && conceptNames.length) {
                let _ci = 0;
                for (const _st of plan) {
                    const _a = _st && _st.action;
                    if (!_a || (_a.type !== "enqueue_generation" && _a.type !== "generate_nano_banana")) continue;
                    if (!(_a.post_title && String(_a.post_title).trim()) && conceptNames[_ci]) {
                        _a.post_title = String(conceptNames[_ci]).trim().slice(0, 60);
                    }
                    _ci++;
                }
            }
            const agentPayload = {
                session_id: runSessionId === "default" ? "" : runSessionId,
                goal: goalText,
                plan,
                messages: assistantHistory.slice(-12).map((h) => ({ role: h.role, content: h.content })),
                user_gpu_id: userGpuId,
                use_baked_image: useBakedImage,
                strict_gpu: strictGpu,
                // ATTACHMENTS (user mandate 2026-11-25): the numbered
                // pictures/clips attached to this run; the AI decides
                // how each is used and names the FILENAME it wants — the
                // app never pre-decides a use.
                attachments: (sent.lastSentAttachments || []).map((a) => ({ number: a.number, filenames: a.filenames, kind: a.kind })),
                chat_attachments: (sent.chatAttachments || []).map((a) => ({ number: a.number, filenames: a.filenames, kind: a.kind })),
                face_identities: [],
                // ACTIVE CHARACTER (Stage 5 gap fix, 2026-10-02): the
                // character the user marked active in the Characters
                // view. The backend turns its stored face_reference
                // into the run's face_reference when no face chip is
                // set, so a character's face is applied automatically.
                active_character: picks.active_character,
            };
            // RETRY SUPPORT (report "Retrying failed GPU", 2026-11-27):
            // keep the EXACT run request so a failed pod launch can be
            // retried with the same plan and settings.
            const runSid = runSessionId === "default" ? "" : runSessionId;
            window.__lastAgentRunBySession = window.__lastAgentRunBySession || {};
            window.__lastAgentRunBySession[runSid] = agentPayload;
            window.__lastAgentRunSid = runSessionId;
            // the plan now owns the pod (Retry re-runs the plan)
            if (runSid === window.crdSessionId()) window.__earlyPodActive = false;
            else if (_bags[runSid]) _bags[runSid].flags.__earlyPodActive = false;
            const res = await api("/api/agent/start", {
                method: "POST",
                body: JSON.stringify(agentPayload),
            });
            if (res && res.run_id) {
                planCard._runId = res.run_id;
                runChats.set(res.run_id, cc.sid);
                tellSessionTag("ah-agent-run", { runId: res.run_id, sid: runSessionId });
                // AUTONOMOUS EXECUTION (user mandate 2026-09-21): no
                // approval cards — the agent runs the whole plan on its
                // own (launch_pod → generate → image), and any pod it
                // starts is auto-terminated when the plan completes.
                // Insert the "started" status BEFORE the Agent actions
                // dropdown so the order reads: sending → started →
                // Agent actions → finished.
                // TRANSFORM the "sending" line into "Agent run started"
                // (user request 2026-09-28) — no separate card.
                setPlanStatusLine(planCard._planStatus, "started", "Agent run started");
                // MERGED RUN LINE (user decision 2026-11-29): the app-plan
                // block that read "Preparing a plan…" is reused as the plan
                // run line — it switches to "Plan running..." now that the
                // Proposed plan card is rendered, then to completed/failed
                // when the run ends (setPlanStatusLine drives it in place).
                if (planTransientEl) {
                    planCard._runLine = planTransientEl;
                    setPlanStatusLine(planTransientEl, "sending", "Plan running...");
                } else {
                    const runLine = makePlanStatusLine("sending", "Plan running...");
                    planCard._runLine = runLine;
                    cc.box.appendChild(runLine);
                }
                log(`[Dashboard] Agent run started: ${res.run_id} (${plan.length} step(s)).`, "ok");
            } else {
                planCard._markStatus("fail", `⚠ Could not start the agent run: ${(res && res.error) || "unknown error"}`);
            }
        } catch (err) {
            planCard._markStatus("fail", `⚠ Could not start the agent run: ${err?.message || err}`);
        }
    }

    function renderPlanCard(plan, opts = {}) {
        const serverDriven = !!opts.serverDriven;
        const card = document.createElement("div");
        card.className = "action-card plan-card";
        const title = document.createElement("div");
        title.className = "action-title";
        const titleIcon = document.createElement("span");
        titleIcon.className = "action-icon";
        titleIcon.textContent = "🗺";
        title.appendChild(titleIcon);
        const titleText = document.createElement("span");
        titleText.textContent = `Proposed plan (${plan.length} step${plan.length === 1 ? "" : "s"})` + (serverDriven ? " — agent mode" : "");
        title.appendChild(titleText);
        card.appendChild(title);

        // PER-IMAGE DROPDOWNS (user request 2026-09-28): one collapsible block
        // per generated image, titled with the concept name captured from the
        // AI's "Selected concept" block. These sit ABOVE the Agent steps list.
        const conceptNames = Array.isArray(opts.conceptNames) ? opts.conceptNames : [];
        let imageJobs = plan.filter((s) => { const t = (s.action || {}).type; return t === "enqueue_generation" || t === "generate_nano_banana"; });
        if (!imageJobs.length) {
            const genStep = plan.find((s) => ((s.action || {}).type === "generate"));
            if (genStep) imageJobs = [genStep];
        }
        imageJobs.forEach((s, i) => {
            // IMAGE NAME FROM THE PLAN (report "Image names in plan", 2026-11-25):
            // the AI's own short "post_title" field names the image, so the card
            // reads the plan instead of scraping the reply. The old "Selected
            // concept" parse stays only as a fallback, then a generic label.
            const act = s.action || {};
            const postTitle = (act.post_title && String(act.post_title).trim()) || "";
            const conceptName = (conceptNames[i] && String(conceptNames[i]).trim()) || "";
            const name = postTitle || conceptName || `Image ${i + 1}`;
            card.appendChild(buildPlanImageDetails(name, act, plan));
        });
        fillPlanModels(card, plan, imageJobs, opts.sessionId || window.crdSessionId());
        // Per-image status bookkeeping (one image per enqueue_job, in plan order).
        card._imageJobs = imageJobs.slice();
        card._imageResolved = 0;
        card._imageFailCount = 0;

        // COLLAPSIBLE STEP LIST (UI refinement 2026-09-26): the steps live in a
        // <details> so a long plan can be folded away. COLLAPSED BY DEFAULT
        // (user request 2026-09-26): the plan is folded away until the user
        // expands it manually.
        const steps = document.createElement("details");
        steps.className = "plan-steps";
        steps.open = false;
        const stepsSummary = document.createElement("summary");
        stepsSummary.textContent = "Agent steps";
        steps.appendChild(stepsSummary);
        const list = document.createElement("ol");
        list.className = "plan-list";
        plan.forEach((step, i) => {
            const li = document.createElement("li");
            const action = step.action || {};
            const note = step.note || describeAction(action);
            const icon = document.createElement("span");
            icon.className = "step-icon";
            icon.textContent = _stepIcon(action.type);
            li.appendChild(icon);
            li.appendChild(document.createTextNode(note));
            const sub = document.createElement("div");
            sub.className = "action-note";
            // Show the concrete model/settings chosen so the user can confirm
            // exactly what the AI picked before approving (user request 2026-08-27).
            if (action.type === "add_model") {
                sub.textContent = `→ add ${action.model_type || "model"}: ${action.filename || "(name unknown)"} — ${action.url || "(no url)"}`;
            } else {
                sub.textContent = `→ ${action.type}${action.query ? `: "${action.query}"` : ""}${action.value ? `: "${action.value}"` : ""}`;
            }
            li.appendChild(sub);
            list.appendChild(li);
        });
        steps.appendChild(list);
        card.appendChild(steps);

        const buttons = document.createElement("div");
        buttons.className = "action-buttons";
        const approve = document.createElement("button");
        approve.className = "btn btn-primary btn-small";
        approve.textContent = "Approve Plan";
        const deny = document.createElement("button");
        deny.className = "btn btn-ghost btn-small";
        deny.textContent = "Deny";
        buttons.appendChild(approve);
        buttons.appendChild(deny);
        card.appendChild(buttons);

        const markStatus = (kind, text) => {
            const status = document.createElement("div");
            status.className = `action-status ${kind}`;
            status.textContent = text;
            card.appendChild(status);
            status.offsetHeight;
        };
        // Expose the status updater so the chat block can mark the read-only
        // plan card as "sent to the agent engine" / "run started".
        card._markStatus = markStatus;

        /* PER-STEP PREREQUISITE CHECK (user mandate 2026-08-25): each step
           only verifies its DIRECT prerequisite — nothing more. The chain is
           prompt → model → GPU → launch → generate. So:
             - launch_pod checks ONLY that a GPU is selected (its direct
               prereq); a missing prompt must NOT block the launch.
             - generate checks ONLY the prompt box + a queued model (its
               direct prereqs).
           This keeps the flow usable after the pod is up: the user can keep
           generating more images with new prompts without re-checking launch
           requirements. */
        function directPrereqs(action) {
            if (action.type === "launch_pod") {
                // GATE (user mandate 2026-08-27): the GPU is auto-selected from
                // the queued models' VRAM, so the launch only needs at least one
                // model queued. No GPU dropdown selection is required.
                const issues = [];
                if (collectModels().length === 0) issues.push("No model is queued — the GPU is auto-selected from the models, so queue a model first (add_model).");
                return issues;
            }
            if (action.type === "generate") {
                const issues = [];
                if (!($("prompt-input").value.trim())) {
                    issues.push("The prompt box is empty — design a prompt before generating.");
                }
                if (collectModels().length === 0) {
                    issues.push("No model is queued — a pod with no checkpoint rejects every image.");
                }
                return issues;
            }
            return [];
        }

        // LEGACY FRONTEND-DRIVEN MODE — kept for direct chat plans that are
        // NOT routed through the server AgentLoop. New agent plans are sent to
        // /api/agent/start and approved via the agent_approval_needed card.
        approve.addEventListener("click", async () => {
            const planSid = window.crdSessionId();   // the plan's pod is this session's
            approve.disabled = true;
            deny.disabled = true;
            try {
                for (const step of plan) {
                    // Only the step's own direct prereq can block it.
                    const prereqIssues = directPrereqs(step.action || {});
                    if (prereqIssues.length) {
                        markStatus("fail", "⚠ Can't run this step yet:\n" + prereqIssues.map((i) => `• ${i}`).join("\n"));
                        toast("Step blocked by a missing prerequisite (see the plan card).", "error");
                        approve.disabled = false;
                        throw new Error("Prerequisite check failed before " + ((step.action || {}).type) + ".");
                    }
                    const action = step.action || {};
                    log(`[Dashboard] Executing plan step: ${action.type} — ${step.note || ""}`, "ok");
                    if (action.type === "generate" && collectModels().length === 0) {
                        throw new Error("No model is queued. Add a model (add_model / use_recipe) before generating — a pod with no checkpoint rejects every image.");
                    }
                    if (action.type === "generate") {
                        const st = await fetchPodStatus(planSid);
                        if (!st || !st.comfy_ready) {
                            markStatus("ok", "⏳ Pod is not ready yet — waiting for setup to finish before generating...");
                            const ready = await waitForPodReady(1500, planSid);
                            if (!ready) throw new Error("The pod did not become ready in time — generation cancelled.");
                            markStatus("ok", "✓ Pod is ready — generating now.");
                        }
                    }
                    if (action.type === "add_model" && /<.*>/.test(action.url || "")) {
                        log(`[Dashboard] Skipping placeholder add_model step (${action.url}) — real models already queued.`, "warn");
                        continue;
                    }
                    if (action.type === "launch_pod") {
                        const st = await fetchPodStatus(planSid);
                        if (st && (st.status === "running" || st.status === "creating" || st.status === "starting")) {
                            markStatus("ok", "✓ Pod is already running — continuing the plan.");
                            await waitForPodReady(900, planSid);
                            continue;
                        }
                    }
                    await applyAction({ ...action, _sid: planSid });
                    if (action.type === "launch_pod") {
                        const st = await fetchPodStatus(planSid);
                        if (st && (st.status === "running" || st.status === "creating" || st.status === "starting")) {
                            markStatus("ok", "✓ Pod is already running — continuing the plan.");
                        } else {
                            markStatus("ok", "⏳ Waiting for the pod to boot and models to install...");
                            const ready = await waitForPodReady(900, planSid);
                            if (!ready) throw new Error("The pod did not become ready in time.");
                            markStatus("ok", "✓ Pod is ready — continuing the plan.");
                        }
                    } else if (action.type === "add_model") {
                        const st = await fetchPodStatus(planSid);
                        if (st && st.status === "running") {
                            markStatus("ok", "⏳ Waiting for the new model to install...");
                            await waitForModelInstalled(action.filename || "", 300);
                        }
                    } else if (action.type === "generate") {
                        markStatus("ok", "⏳ Generating — waiting for the image to finish...");
                        const output = await waitForGenerationDone(600);
                        if (output) {
                            markStatus("ok", `✓ Image saved: ${output.name}`);
                            openFeedbackModal(output.name, output.url);
                        } else {
                            throw new Error("The generation did not produce an output in time.");
                        }
                    }
                }
                markStatus("ok", "✓ Plan executed");
                transcriptLines.push(`   [PLAN APPROVED: ${plan.length} step(s) executed]`);
            } catch (err) {
                const m = err?.message || String(err);
                markStatus("fail", `⚠ Plan stopped at a step: ${m}`);
                toast(`Plan stopped: ${m}`, "error");
                approve.disabled = false;
                deny.disabled = false;
            }
        });
        deny.addEventListener("click", () => {
            approve.disabled = true;
            deny.disabled = true;
            markStatus("no", "✕ Plan denied by you");
            transcriptLines.push(`   [PLAN DENIED: ${plan.length} step(s)]`);
        });

        return card;
    }

    /* Hook for surfacing generation errors into the assistant panel so the
       agent can propose a fix (e.g. add a model) instead of the plan silently
       stopping. Called from the generation_error websocket handler. */
    window.__assistantError = (msg) => {
        const manualStopRecent = Boolean(window.__manualPodStopAt && (Date.now() - window.__manualPodStopAt) < 30000);
        const isPodTermMsg = /pod was terminated|terminated by user|cancelled|rejected the result request/i.test(String(msg || ""));
        if (manualStopRecent || isPodTermMsg) {
            log("[Dashboard] Skipping auto-message to assistant: pod was manually stopped.");
            return;
        }
        const box = $("assistant-messages");
        const errText = `⚠ Generation failed: ${msg}. Ask the assistant to fix it (e.g. add a model) and retry.`;
        // the same failure can be reported twice (job event + run event): show one red line, not two
        const normErr = (t) => String(t || "").replace(/\s+/g, " ").replace(/[\s.]+$/, "").trim().toLowerCase();
        const recentErr = Array.from(box.querySelectorAll(".msg-err")).slice(-3);
        const dupErr = recentErr.some((e) => normErr(e.textContent) === normErr(errText));
        if (!dupErr) {
            const errMsg = document.createElement("div");
            errMsg.className = "msg msg-err";
            errMsg.textContent = errText;
            box.appendChild(errMsg);
        }
        box.scrollTop = box.scrollHeight;
        log(`[Dashboard] Generation error surfaced to assistant: ${msg}`, "err");
        const autofixChk = $("assistant-autofix");
        if (autofixChk && !autofixChk.checked) {
            log("[Dashboard] Skipping auto-message to assistant: AI auto-fix is disabled.");
            return;
        }
        // AUTO-OPEN the assistant panel (user request 2026-08-27): the user
        // must SEE that the AI was triggered and is working, otherwise they
        // don't know it's active. setPanelOpen is defined in this scope.
        try { setPanelOpen(true); } catch (e) { /* panel already open or not ready */ }
        // AUTO-RECOVERY (user request 2026-08-25): ask the assistant to
        // diagnose the error and propose a fix PLAN in real time instead of
        // waiting for the user to notice and type a follow-up. The assistant
        // sees the recent log and can propose add_model / relaunch / retry.
        try {
            const input = $("assistant-input");
            input.value = `The generation just failed with this error: ${msg}\n\nRead the recent app log and diagnose the root cause, then propose a plan to fix it and execute the ORIGINAL goal (generate the image). Apply the checklist before you propose.`;
            sendAssistantMessage();
        } catch (e) {
            log(`[Dashboard] Auto-recovery message could not be sent: ${e?.message || e}`, "err");
        }
    };

    async function sendAssistantMessage(sendEvent) {
        const runSessionId = currentChatSessionId();
        if (activeChatRuns.has(runSessionId)) {
            const ctrl = activeChatRuns.get(runSessionId);
            try { ctrl.abort(); } catch (e) { /* ignore */ }
            activeChatRuns.delete(runSessionId);
            syncAssistantSendButton();
            return;
        }
        const input = $("assistant-input");
        const text = input.value.trim();
        if (!text) return;
        if (revertEdit) {
            // only the user's own Send replaces the conversation; an app-driven send
            // (experiment ratings, image edit) just leaves edit mode and appends
            if (sendEvent && sendEvent.isTrusted) { if (!commitRevert()) return; }
            else cancelRevert("the app sent a message", { keepInput: true });
        }
        const messageId = newMessageId();
        // THIS reply's own session: the user may look at another one while it streams, so
        // everything below uses these and never the chat on screen.
        const cc = firstChat();
        cc.loaded = true;
        const box = cc.box;
        const assistantHistory = cc.assistantHistory, transcriptLines = cc.transcriptLines;
        const conversationInlineImages = cc.inlineImages, pendingCards = cc.pendingCards;
        const turnSessionId = runSessionId === "default" ? "" : runSessionId;
        // capture the abort generation so a Clear of this session makes the catch ignore the request
        const myGen = cc.gen;
        input.value = "";
        tellSessionTag("ah-session-chat", { sid: runSessionId, what: "sent" });
        // Remember the latest user request — the browse_models prereq gate
        // checks that there IS a real user request to base the search on
        // (user mandate 2026-08-25).
        state.lastUserRequest = text;
        autoGrowInput();  // shrink back to the single-line height after sending
        transcriptLines.push(`You: ${text}`);

        // Remove the fresh-chat empty state on the first message (UI refinement).
        const empty = box.querySelector(":scope > .chat-empty");
        if (empty) empty.remove();
        // A new message starts a new generation context; the plan card (if any)
        // sets activeGenBlock again below.
        activeGenBlock = null;
        const userMsg = document.createElement("div");
        userMsg.className = "msg msg-user";
        userMsg.dataset.mid = messageId;
        const textSpan = document.createElement("span");
        textSpan.className = "msg-user-text";
        textSpan.textContent = text;
        userMsg.appendChild(textSpan);
        const lockedPayload = (window.__ahControls && typeof window.__ahControls.getPayload === "function") ? window.__ahControls.getPayload() : {};
        const lockedPills = (window.__ahControls && typeof window.__ahControls.getSummaryPills === "function") ? window.__ahControls.getSummaryPills() : [];
        if (lockedPills.length > 0) {
            const pillsRow = document.createElement("div");
            pillsRow.className = "ah-msg-lock-pills";
            for (const label of lockedPills) {
                const sp = document.createElement("span");
                sp.className = "ah-msg-lock-pill";
                sp.textContent = label;
                pillsRow.appendChild(sp);
            }
            userMsg.appendChild(pillsRow);
        }
        // ATTACHMENTS (user mandate 2026-11-25): the attached pictures move INTO
        // the message with their chat-unique numbers, and the tray clears.
        const sentAttachments = state.attachments.slice();
        state.lastSentAttachments = sentAttachments;
        // PRIOR-TURN ATTACHMENTS (user decision 2026-11-26): remember every file
        // sent this chat so a later turn can still name it by number.
        for (const a of sentAttachments) {
            if (!state.chatAttachments.some((x) => x.number === a.number)) state.chatAttachments.push(a);
        }
        renderSentAttachments(userMsg, sentAttachments);
        clearAttachments();
        box.appendChild(userMsg);
        // PROMPT VIEWER (user request 2026-09-26): the user's message is a
        // button — clicking it shows the exact prompt sent to the AI.
        makeUserMessageClickable(userMsg);
        box.scrollTop = box.scrollHeight;

        // REQUEST LINES (user request 2026-12-19): every model request of the turn
        // (the first one, and one more after each round of fetches) gets its OWN
        // small line, placed in the stream at the point where that request starts.
        // waiting -> thinking -> answered ("Request N · answered in 1.8 s");
        // an error/abort settles it to "stopped"; a network retry updates the same line.
        const reqLines = [];
        let curReq = null;
        const reqSetText = (r, txt) => {
            const t = r.el.querySelector(".agent-req-text");
            if (t && t.textContent !== txt) t.textContent = txt;
        };
        const startReqLine = (n) => {
            const el = document.createElement("div");
            el.className = "agent-req-line";
            el.dataset.n = String(n);
            el.dataset.state = "waiting";
            el.innerHTML = '<span class="agent-req-dot" aria-hidden="true"></span><span class="agent-req-text"></span>';
            const r = { n, el, t0: Date.now() };
            reqSetText(r, `Request ${n} · waiting for the model…`);
            box.appendChild(el);
            reqLines.push(r);
            curReq = r;
            return r;
        };
        const settleReq = (state) => {
            const r = curReq;
            if (!r) return;
            curReq = null;
            const secs = (Date.now() - r.t0) / 1000;
            r.el.dataset.state = state;
            reqSetText(r, state === "answered"
                ? `Request ${r.n} · answered in ${secs.toFixed(1)} s`
                : `Request ${r.n} · stopped`);
        };
        const onReqStatus = (evt) => {
            const n = Number(evt.request_n) || 0;
            if (!n) {
                // older backend without request numbers: just reword the current line
                if (curReq) reqSetText(curReq, `Request ${curReq.n} · ${evt.message || "waiting for the model…"}`);
                return;
            }
            // a late "still thinking" heartbeat for a request that already answered must not reopen it
            if (!curReq && reqLines.length && n <= reqLines[reqLines.length - 1].n) return;
            if (!curReq || curReq.n !== n) {
                settleReq("answered");
                startReqLine(n);
            }
            if (evt.retry) {
                curReq.el.dataset.state = "waiting";
                reqSetText(curReq, `Request ${n} · retrying (${evt.retry})…`);
            } else if (evt.phase === "thinking") {
                curReq.el.dataset.state = "thinking";
                reqSetText(curReq, `Request ${n} · still thinking · ${Math.max(0, Math.round((Date.now() - curReq.t0) / 1000))} s`);  // this request's own time, not the turn's
            } else {
                curReq.el.dataset.state = "waiting";
                reqSetText(curReq, `Request ${n} · waiting for the model…`);
            }
        };
        startReqLine(1);
        box.scrollTop = box.scrollHeight;

        // PER-ROUND THINKING BLOCKS (user request 2026-09-28): each fetch round
        // is a SEPARATE model request, so each round's reasoning gets its OWN
        // collapsible "Thinking" block, placed in the stream right before that
        // round's output. A new block starts whenever reasoning resumes after a
        // fetch round (the `fetch` event marks the round boundary).
        const makeThinkingBlock = () => {
            const toggle = document.createElement("details");
            toggle.className = "assistant-thinking";
            toggle.hidden = true;
            const summary = document.createElement("summary");
            // Minimal modern brain icon (user request 2026-09-28) replaces the 🧠 emoji.
            summary.innerHTML = BRAIN_ICON_SVG + '<span class="thinking-label">Thinking</span><span class="thinking-dots">…</span>';
            // The per-thinking-block copy button was REMOVED (Mods_to_make.md
            // line 3, 2026-09-28) — the AI-panel menu's "Copy conversation
            // transcript" is now the single copy path.
            const body = document.createElement("div");
            body.className = "assistant-thinking-body";
            toggle.appendChild(summary);
            toggle.appendChild(body);
            // LOCK ALGORITHM (user request 2026-08-25): the thinking pane follows
            // new thoughts by DEFAULT (locked). When the user scrolls up inside
            // it, it UNLOCKS so old thoughts stay readable; scrolling back to the
            // bottom RE-LOCKS it and following resumes.
            let locked = true;
            body.addEventListener("scroll", () => {
                const distFromBottom = body.scrollHeight - body.scrollTop - body.clientHeight;
                locked = distFromBottom < 24;
            });
            return { toggle, body, isLocked: () => locked };
        };
        const thinkingBlocks = [];
        let currentThinking = null;
        const ensureThinking = () => {
            if (!currentThinking) {
                currentThinking = makeThinkingBlock();
                thinkingBlocks.push(currentThinking);
                box.appendChild(currentThinking.toggle);
            }
            return currentThinking;
        };

        // STREAM SEGMENTS (user request 2026-09-28): the raw reply is rendered
        // as ordered segments — prose bubbles + clean agent-activity cards — so
        // the raw ```context-fetch / ```app-plan JSON is NEVER shown. The plan
        // and action cards still render from the parsed `done` event below.
        const streamSegs = [];        // { type, el, fenceType, content }
        let streamFinalized = false;  // set at `done` — blocks late rAF re-renders
        let planTransientEl = null;   // the app-plan note — becomes the run line
        const pendingFetchCards = []; // fetch cards awaiting their receipts
        // A refused round's words are left out of the chat (they move into the handoff line). The
        // text itself is untouched: history and what the models receive stay the same.
        let turnRefused = false; // the done event's `refused`
        let roundStart = 0;      // where the current model request's text begins in replyText
        let hiddenRange = null;  // [from, to] of replyText that is not drawn
        const shownText = (raw) => {
            if (!hiddenRange || raw.length < hiddenRange[1]) return raw;
            const kept = splitByFences(raw.slice(hiddenRange[0], hiddenRange[1]))
                .filter((x) => x.type === "fence" && x.closed)
                .map((x) => `\n\n\`\`\`${x.fenceType}${x.content}\`\`\`\n\n`).join("");
            return raw.slice(0, hiddenRange[0]) + kept + raw.slice(hiddenRange[1]);
        };
        const renderStream = (rawText) => {
            const segs = splitByFences(shownText(rawText));
            // RECONCILE BY INDEX (bug fix 2026-09-28, seen live): while the model
            // is still typing a fence opener (e.g. "```context-fet"), the partial
            // marker is briefly parsed as PROSE. When the fence completes, the
            // segment at that index becomes a FENCE — the segment COUNT does NOT
            // grow, so the old count-based append left the stale prose bubble (a
            // leaked "```context-fet") in the chat. Reconcile each index: if the
            // kind changed, replace the element IN PLACE (preserving DOM order).
            for (let i = 0; i < segs.length; i++) {
                const seg = segs[i];
                const wantType = seg.type;
                const wantFence = seg.type === "fence" ? seg.fenceType : null;
                const cur = streamSegs[i];
                if (cur && cur.type === wantType && cur.fenceType === wantFence) {
                    cur.content = seg.content || "";
                    // A fence that was still open becomes closed mid-stream — render
                    // its card immediately (user request 2026-11-29).
                    if (seg.type === "fence"
                        && (seg.fenceType === "concepts" || seg.fenceType === "design")
                        && seg.closed && !cur.rendered) {
                        const rendered = buildReplyFence(seg.fenceType, seg.content);
                        cur.el.replaceWith(rendered);
                        cur.el = rendered;
                        cur.rendered = true;
                    }
                    // an agent card replaces its placeholder once, then is never redrawn
                    if (seg.type === "fence" && seg.fenceType === "card" && seg.closed && !cur.rendered) {
                        const rendered = buildReplyFence("card", seg.content);
                        cur.el.replaceWith(rendered);
                        window.agentCardEnter(rendered);
                        cur.el = rendered;
                        cur.rendered = true;
                    }
                    continue;
                }
                let el;
                let renderedNow = false;
                if (seg.type === "prose") {
                    el = document.createElement("div");
                    el.className = "msg msg-ai";
                } else if (seg.fenceType === "context-fetch") {
                    el = createFetchActivityCard();
                    pendingFetchCards.push(el);
                } else if ((seg.fenceType === "concepts" || seg.fenceType === "design") && seg.closed) {
                    // RENDER THE MOMENT THE FENCE CLOSES (user request 2026-11-29):
                    // like the fetch cards, the concept-pass and design blocks
                    // appear as soon as they are complete — not only at `done`.
                    el = buildReplyFence(seg.fenceType, seg.content);
                    renderedNow = true;
                } else if (seg.fenceType === "card") {
                    el = seg.closed ? buildReplyFence("card", seg.content) : window.buildAgentCardSkeleton();
                    renderedNow = seg.closed;
                } else if (seg.fenceType === "plan-notes" || seg.fenceType === "handoff-plan-writer" || seg.fenceType === "handoff-nano-banana") {
                    el = document.createElement("span");
                    el.hidden = true;
                    renderedNow = true;
                } else {
                    el = createTransientActivity(seg.fenceType);
                }
                // Insert before the NEXT segment's element so replacing a
                // mid-stream segment never reorders the chat.
                const nextEl = (streamSegs[i + 1] && streamSegs[i + 1].el) || null;
                if (nextEl) box.insertBefore(el, nextEl);
                else box.appendChild(el);
                if (cur && cur.el) cur.el.remove();
                if (wantFence === "card" && renderedNow) window.agentCardEnter(el);
                streamSegs[i] = { type: wantType, el, fenceType: wantFence, content: seg.content || "", rendered: renderedNow };
            }
            // Drop any extra trailing segments (defensive — should not happen).
            while (streamSegs.length > segs.length) {
                const extra = streamSegs.pop();
                if (extra && extra.el) extra.el.remove();
            }
            // Refresh every prose segment's content (the last one is the growing
            // one; refreshing all is cheap and clears any partial fence marker).
            for (let i = 0; i < segs.length; i++) {
                if (segs[i].type === "prose") {
                    let txt = segs[i].text;
                    // Strip a trailing partial fence marker (e.g. "```context-fet")
                    // so it never flashes before the fence completes.
                    if (i === segs.length - 1) txt = txt.replace(/```[a-z-]*$/i, "");
                    streamSegs[i].el.innerHTML = renderMarkdown(txt);
                }
            }
        };

        console.log(`[Dashboard] Assistant asked: ${text}`);
        // This request's own abort controller (cleared in the finally below so
        // window.__chatState.busy() is false once the reply has finished).
        let thisChatController = null;
        // Declared outside the try so a user STOP can still keep what arrived.
        let replyText = "";
        let rawReply = "";
        let reasoningText = "";
        // Mods_to_make.md line 5 (2026-09-27): the raw TEXT of every fetch
        // round this turn — persisted into the conversation history below so
        // the AI can see results it already received and stop re-fetching.
        let fetchResultsText = "";
        let fetchReceipts = [];
        let priorText = "";   // text shown before a plan restart reset replyText
        let streamedText = "";   // everything streamed, kept when `done` replaces replyText
        let done = false;

        // USER STOP: keep everything shown so far, in its finished form, and
        // remember the turn. Half-written plan / edit blocks never run or show.
        const keepStoppedReply = () => {
            streamFinalized = true;
            if (replyText) renderStream(replyText);
            settleReq("stopped");
            for (const t of thinkingBlocks) {
                t.toggle.classList.remove("streaming");
                if (!t.body.textContent.trim()) t.toggle.remove();
            }
            const keepBlock = (s) => (s.type === "fence" && s.closed && (s.fenceType === "concepts" || s.fenceType === "design" || s.fenceType === "card"))
                ? `\n\n\`\`\`${s.fenceType}${s.content}\`\`\`\n\n` : "";
            const parts = splitByFences(replyText);
            const shown = (priorText + parts.map((s) => (s.type === "prose" ? s.text : keepBlock(s))).join(""))
                .replace(/\n`{1,3}[a-z-]*$/i, "").replace(/\n{3,}/g, "\n\n").trim();
            const unfinished = parts.some((s) => s.type === "fence" && !s.closed);
            streamSegs.forEach((s, i) => {
                if (s.type !== "fence" || s.fenceType === "context-fetch" || s.rendered) return;
                if (s.fenceType === "concepts" || s.fenceType === "design" || s.fenceType === "card") {
                    const note = createTransientActivity(s.fenceType);
                    finalizeTransientNote(note);
                    s.el.replaceWith(note);
                    s.el = note;
                } else {
                    finalizeTransientNote(s.el);
                }
                const lb = s.el.querySelector(".agent-activity-label");
                if (lb) lb.textContent = `${lb.textContent} (stopped)`;
            });
            for (const card of pendingFetchCards) {
                card.classList.remove("streaming");
                card.open = false;
                card.querySelector(".agent-activity-spinner")?.remove();
                const lb = card.querySelector(".agent-activity-label");
                if (lb) lb.textContent = "Fetch stopped";
            }
            pendingFetchCards.length = 0;
            for (let n = userMsg.nextElementSibling; n; n = n.nextElementSibling) {
                if (!n.classList.contains("pw-card")) continue;
                n.querySelectorAll(".pw-spinner-row").forEach((el) => el.remove());
                const st = n.querySelector(".pw-status.is-working");
                if (st) { st.className = "pw-status"; st.textContent = "Stopped"; }
            }
            const chip = document.createElement("div");
            chip.className = "action-status msg-stopped";
            chip.textContent = "Stopped";
            box.appendChild(chip);

            const fetched = fetchReceipts.map((r) => `${(r && r.fetcher) || "fetch"}${r && r.query ? ` "${r.query}"` : ""}`).join(", ");
            let historyContent = (shown ? `${shown}\n\n` : "")
                + (shown ? "[The user stopped this reply here. It is incomplete."
                    : "[The user stopped this reply before any of it arrived.")
                + (unfinished ? " A block that was still being written was discarded and did not run." : "")
                + "]";
            if (fetchResultsText) historyContent += "\n\n[FETCH RESULTS ALREADY RECEIVED — lookups made in this earlier turn; contents not kept, fetch again if needed]\n" + fetchResultsText;
            else if (fetched) historyContent += `\n\n[Fetches that ran before the stop: ${fetched}]`;
            assistantHistory.push({ role: "user", content: text, mid: messageId });
            assistantHistory.push({ role: "assistant", content: historyContent, mid: messageId });
            if (reasoningText) transcriptLines.push(`   [Thinking]\n${reasoningText}`);
            if (shown) transcriptLines.push(`Assistant: ${shown}`);
            transcriptLines.push("   [Stopped by the user]");
            try { window.dispatchEvent(new CustomEvent("ah-chat-turn", { detail: { sid: runSessionId } })); } catch (e) { /* Sessions autosave hook */ }
            log(`[Chat] Reply stopped by the user: kept ${shown.length} reply characters, ${reasoningText.length} thinking characters, ${fetchReceipts.length} fetch receipt(s).`);
        };
        try {
            // Sanitize history: the API requires every content to be a plain string.
            const safeHistory = assistantHistory.map((h) => ({
                role: String(h.role),
                content: typeof h.content === "string" ? h.content : JSON.stringify(h.content),
            }));
            // Snapshot of what the user has selected in the forms right now,
            // so the assistant can see e.g. the chosen GPU before launch.
            const launchPicks = readLaunchPicks();
            const uiState = {
                selected_gpu: $("gpu-select").selectedOptions[0]?.textContent || "",
                disk_gb: $("disk-input").value,
                models: collectModels(),
                custom_nodes: $("nodes-input").value.split("\n").map((s) => s.trim()).filter(Boolean),
                workflow: $("workflow-select").value,
                // The ACTIVE generation source (fix 2026-08-27, seen live): the
                // AI once edited the WRONG workflow because it didn't know which
                // recipe/workflow was selected. Expose it so edit_workflow /
                // use_recipe target the right one.
                selected_recipe: state.selectedRecipe || "",
                prompt: $("prompt-input").value,
                negative_prompt: $("negative-input").value,
                seed: $("seed-input").value,
                steps: $("steps-input").value,
                cfg: $("cfg-input").value,
                lora_trigger: $("trigger-input").value,
                // ACTIVE character / body type (2026-09-27, Mods_to_make.md line 11):
                // the AI applies the active one by default.
                active_character: activeCharacterId || "",
                active_body_type: activeBodyTypeId || "",
            };
            // read now: after an await `state` may hold another session's values
            const turnConversationId = state.conversationId;
            const turnSent = (state.lastSentAttachments || []).slice();
            const turnChatFiles = (state.chatAttachments || []).slice();

            // INCLUDE IMAGES IN MESSAGES (user request 2026-09-27): when the
            // menu option is ON and this conversation has generated images,
            // attach them (downscaled, capped) and send their filenames so the
            // backend can add each image's experiment context. The one-shot
            // pendingAssistantImageData (ask-AI / feedback panes) takes priority.
            let includeImageData = null;
            let includeImageNames = null;
            if (!pendingAssistantImageData && includeImagesInMessages && conversationInlineImages.length) {
                const items = conversationInlineImages.slice(-INCLUDE_IMAGES_MAX);
                const urls = await Promise.all(items.map((it) => downscaleImageToDataUrl(it.url)));
                const pairs = items.map((it, i) => [it.name, urls[i]]).filter(([, u]) => u);
                if (pairs.length) {
                    includeImageData = pairs.map(([, u]) => u);
                    includeImageNames = pairs.map(([n]) => n);
                    log(`[Dashboard] Include images in messages: attaching ${pairs.length} image(s) to this message.`, "ok");
                }
            }
            // Consume the SSE stream from the backend. The ask-AI pane sets
            // pendingAssistantImageData right before calling the send bridge —
            // when set, the picture rides along (one-shot; cleared right after).
            // Mods_to_make.md line 19 (2026-09-28): a fresh AbortController per
            // send; Clear aborts it so no further data is received or streamed.
            const controller = new AbortController();
            thisChatController = controller;
            activeChatRuns.set(runSessionId, controller);
            syncAssistantSendButton();
            // the backend picks the AI by the session's saved configuration
            if (window.__ahEnsureAiConfigSaved) await window.__ahEnsureAiConfigSaved();
            const resp = await fetch("/api/assistant/chat/stream", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                signal: controller.signal,
                body: JSON.stringify({
                    message: text,
                    history: safeHistory,
                    ui_state: uiState,
                    session_id: turnSessionId,
                    conversation_id: turnConversationId,
                    ...(Object.keys(lockedPayload).length ? { locked_settings: lockedPayload } : {}),
                    // The user's GPU dropdown + pre-built-image + strict-GPU choices, so an
                    // AI-requested early pod start honours them like an agent run does.
                    launch_prefs: {
                        user_gpu_id: launchPicks.user_gpu_id,
                        use_baked_image: launchPicks.use_baked_image,
                        strict_gpu: launchPicks.strict_gpu,
                    },
                    ...(pendingAssistantImageData
                        ? { image_data: pendingAssistantImageData }
                        : (includeImageData ? { image_data: includeImageData } : {})),
                    ...(includeImageNames ? { image_filenames: includeImageNames } : {}),
                    // ATTACHMENTS (user mandate 2026-11-25): the numbered pictures/
                    // clips attached to this turn. The AI decides how each is used
                    // and names the FILENAME it wants in its action — the app never
                    // pre-decides a use.
                    ...(turnSent.length ? { attachments: turnSent.map((a) => ({ number: a.number, filenames: a.filenames, kind: a.kind })) } : {}),
                    // PRIOR-TURN ATTACHMENTS (user decision 2026-11-26): every file
                    // sent earlier this chat, so the AI can name one by number.
                    ...(turnChatFiles.length ? { chat_attachments: turnChatFiles.map((a) => ({ number: a.number, filenames: a.filenames, kind: a.kind })) } : {}),
                }),
            });
            pendingAssistantImageData = null;
            if (!resp.ok || !resp.body) {
                let detail = `HTTP ${resp.status}`;
                try { const p = await resp.json(); detail = p.detail ?? detail; } catch { /* keep */ }
                throw new Error(detail);
            }

            const reader = resp.body.getReader();
            const decoder = new TextDecoder();
            let buffer = "";
            let actions = [];
            let plan = [];
            // CONCEPT NAMES (user request 2026-09-28): captured from the AI's
            // "Selected concept" block(s) — used to title the plan card's
            // per-image dropdowns.
            let conceptNames = [];
            let planDropped = false;
            let rawPlan = "";
            let planError = "";
            let planBlocked = false;
            let planBlockedReason = "";
            let renderPending = false;   // one renderStream per animation frame (app-freeze fix)
            let turnUsage = null;   // Mods_to_make.md line 23 (2026-10-02): exact tokens for this turn
            let pwCard = null;
            let handoffLine = null;   // the one line that says the request went to the plan writer
            let pwContext = null;

            const buildHandoffLine = (refused, refusedText, handedOff = true) => {
                const el = document.createElement(refusedText ? "details" : "div");
                el.className = "pw-handoff";
                const head = document.createElement(refusedText ? "summary" : "div");
                head.className = "pw-handoff-line";
                if (refused) {
                    const who = document.createElement("span");
                    who.className = "pw-handoff-who";
                    who.textContent = "The main model";
                    head.append(who, handedOff ? " refused. Handed to the plan writer." : " refused.");
                } else {
                    head.textContent = "Handed to the plan writer.";
                }
                el.appendChild(head);
                if (refusedText) {
                    const body = document.createElement("div");
                    body.className = "pw-handoff-body";
                    body.textContent = refusedText;
                    el.appendChild(body);
                }
                return el;
            };

            const createPlanWriterCard = (ctx) => {
                const root = document.createElement("div");
                root.className = "pw-card";

                const header = document.createElement("div");
                header.className = "pw-header ac-head";

                const titleWrap = document.createElement("div");
                titleWrap.className = "pw-title-wrap";
                const badge = document.createElement("span");
                badge.className = "pw-badge ac-kind";
                badge.textContent = "Plan writer";
                const modelEl = document.createElement("span");
                modelEl.className = "pw-model ac-title";
                modelEl.textContent = ctx.model || "";
                const statusEl = document.createElement("span");
                statusEl.className = "pw-status is-working";
                statusEl.textContent = "Writing plan…";
                titleWrap.append(badge, modelEl, statusEl);

                const toggleBtn = document.createElement("button");
                toggleBtn.type = "button";
                toggleBtn.className = "pw-toggle";
                toggleBtn.textContent = "▾";
                toggleBtn.title = "Collapse / expand the plan writer";

                header.append(titleWrap, toggleBtn);

                const body = document.createElement("div");
                body.className = "pw-body";

                const logEl = document.createElement("div");
                logEl.className = "pw-log";

                const spinnerRow = document.createElement("div");
                spinnerRow.className = "pw-spinner-row";
                spinnerRow.innerHTML = `<span class="pw-spinner"></span><span>Writing the plan…</span>`;
                logEl.appendChild(spinnerRow);

                const inputRow = document.createElement("div");
                inputRow.className = "pw-input-row";
                const input = document.createElement("input");
                input.type = "text";
                input.className = "pw-input";
                input.placeholder = "Reply to the plan writer...";
                input.disabled = true;
                const sendBtn = document.createElement("button");
                sendBtn.type = "button";
                sendBtn.className = "pw-send";
                sendBtn.textContent = "Send";
                sendBtn.disabled = true;
                inputRow.append(input, sendBtn);

                body.append(logEl, inputRow);
                root.append(header, body);

                const appendThinking = (reasoning) => {
                    if (!reasoning || !String(reasoning).trim()) return;
                    const det = document.createElement("details");
                    det.className = "assistant-thinking";
                    const sum = document.createElement("summary");
                    sum.innerHTML = BRAIN_ICON_SVG + '<span class="thinking-label">Thought</span>';
                    const body = document.createElement("div");
                    body.className = "assistant-thinking-body";
                    body.textContent = String(reasoning).trim();
                    det.append(sum, body);
                    logEl.appendChild(det);
                };

                const appendReply = (reply, planArr) => {
                    const msg = document.createElement("div");
                    msg.className = "pw-reply";
                    appendFinishedReply(msg, reply);
                    const hasPlan = Array.isArray(planArr) && planArr.length > 0;
                    if (!msg.children.length) appendFinishedReply(msg, hasPlan ? "Updated plan ready." : "(no text)");
                    if (hasPlan) {
                        const runBtn = document.createElement("button");
                        runBtn.type = "button";
                        runBtn.className = "pw-run-btn";
                        runBtn.textContent = `Run updated plan (${planArr.length} step${planArr.length === 1 ? "" : "s"})`;
                        // only ever started by this click
                        runBtn.addEventListener("click", async () => {
                            runBtn.disabled = true;
                            runBtn.textContent = "Plan sent";
                            await sendPlanToAgent(planArr, {
                                text: ctx.original_request,
                                conceptNames: extractConceptNames(reply),
                                runSessionId: ctx.sid,
                                planTransientEl: null,
                            });
                        });
                        msg.appendChild(runBtn);
                    }
                    logEl.appendChild(msg);
                    followScroll();
                };

                const setBusy = (busy) => {
                    input.disabled = busy;
                    sendBtn.disabled = busy;
                };

                const sendFollowUp = async () => {
                    const msgText = input.value.trim();
                    if (!msgText || input.disabled) return;
                    input.value = "";
                    setBusy(true);
                    statusEl.className = "pw-status is-working";
                    statusEl.textContent = "Replying…";

                    const userEl = document.createElement("div");
                    userEl.className = "pw-msg pw-msg-user";
                    userEl.textContent = msgText;
                    logEl.appendChild(userEl);

                    const busyEl = document.createElement("div");
                    busyEl.className = "pw-spinner-row";
                    busyEl.innerHTML = `<span class="pw-spinner"></span><span>The plan writer is thinking…</span>`;
                    logEl.appendChild(busyEl);
                    logEl.scrollTop = logEl.scrollHeight;

                    try {
                        const owner = chatOfElement(logEl) || firstChat();
                        if (owner === visibleChat && window.__ahEnsureAiConfigSaved) await window.__ahEnsureAiConfigSaved();
                        const resp = await fetch("/api/assistant/plan-writer/chat", {
                            method: "POST",
                            headers: { "Content-Type": "application/json" },
                            body: JSON.stringify({
                                message: msgText,
                                history: ctx.history,
                                context: ctx.context,
                                stage1_reply: ctx.stage1_reply,
                                original_request: ctx.original_request,
                                session_id: owner.sid === "default" ? "" : owner.sid,
                            }),
                        });
                        const data = await resp.json();
                        busyEl.remove();
                        if (!resp.ok || data.error) {
                            throw new Error(data.error || data.detail || `HTTP ${resp.status}`);
                        }
                        ctx.history.push({ role: "user", content: msgText });
                        ctx.history.push({ role: "assistant", content: data.reply || "" });
                        appendThinking(data.reasoning);
                        appendReply(data.reply || "", data.plan);
                        const steps = Array.isArray(data.plan) ? data.plan.length : 0;
                        statusEl.className = "pw-status is-ready";
                        statusEl.textContent = steps ? `Plan ready (${steps} step${steps === 1 ? "" : "s"})` : "Done";
                    } catch (err) {
                        busyEl.remove();
                        const errEl = document.createElement("div");
                        errEl.className = "pw-msg pw-msg-err";
                        errEl.textContent = `Plan writer error: ${err.message || err}`;
                        logEl.appendChild(errEl);
                        statusEl.className = "pw-status is-err";
                        statusEl.textContent = "Error";
                    } finally {
                        setBusy(false);
                        input.focus();
                    }
                };

                sendBtn.addEventListener("click", sendFollowUp);
                input.addEventListener("keydown", (e) => {
                    if (e.key === "Enter" && !e.shiftKey) {
                        e.preventDefault();
                        sendFollowUp();
                    }
                });

                const onDone = (evt) => {
                    spinnerRow.remove();
                    if (evt.error) {
                        statusEl.className = "pw-status is-err";
                        statusEl.textContent = "Error";
                        const errEl = document.createElement("div");
                        errEl.className = "pw-msg pw-msg-err";
                        errEl.textContent = String(evt.error);
                        logEl.appendChild(errEl);
                        setBusy(false);
                        return;
                    }
                    if (evt.model) modelEl.textContent = evt.model;
                    const steps = Number(evt.plan_steps || 0);
                    statusEl.className = "pw-status is-ready";
                    statusEl.textContent = evt.has_plan ? `Plan ready (${steps} step${steps === 1 ? "" : "s"})` : "Done";
                    appendThinking(evt.reasoning);
                    if (evt.reply) {
                        ctx.history.push({ role: "assistant", content: evt.reply });
                        appendReply(evt.reply, null);
                    }
                    setBusy(false);
                };

                return { root, onDone };
            };

            // SMART AUTO-SCROLL (user report 2026-08-25): only follow the
            // stream while the user is ALREADY at the bottom. If they scroll
            // up to read earlier messages during a long response, we must
            // never yank them back down.
            const followScroll = () => {
                const nearBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 90;
                if (nearBottom) box.scrollTop = box.scrollHeight;
            };

            while (true) {
                // Mods_to_make.md line 19 (2026-09-28): if Clear happened, stop
                // reading immediately — nothing more is streamed into the app.
                if (myGen !== cc.gen) { try { await reader.cancel(); } catch (e) { /* ignore */ } break; }
                const { value, done: streamDone } = await reader.read();
                if (streamDone) break;
                buffer += decoder.decode(value, { stream: true });
                // SSE events are separated by a blank line.
                let idx;
                while ((idx = buffer.indexOf("\n\n")) !== -1) {
                    const rawEvent = buffer.slice(0, idx);
                    buffer = buffer.slice(idx + 2);
                    const dataLine = rawEvent.split("\n").find((l) => l.startsWith("data:"));
                    if (!dataLine) continue;
                    const data = dataLine.slice(5).trim();
                    if (!data) continue;
                    let evt;
                    try { evt = JSON.parse(data); } catch { continue; }
                    if (evt.type === "status") {
                        const reqCount = reqLines.length;
                        onReqStatus(evt);
                        if (reqLines.length > reqCount) roundStart = replyText.length;
                        followScroll();
                    } else if (evt.type === "reasoning") {
                        settleReq("answered");
                        // PER-ROUND THINKING (user request 2026-09-28): stream
                        // this round's reasoning into its OWN thinking block.
                        const t = ensureThinking();
                        t.toggle.hidden = false;
                        t.toggle.classList.add("streaming");
                        reasoningText += evt.delta || "";
                        t.body.textContent += evt.delta || "";
                        // Keep the NEWEST thought visible: pin the thinking
                        // box's own scrollbar to its bottom while streaming.
                        // Follow only while LOCKED (see the scroll listener on
                        // this pane) — manual scroll-up is never overridden.
                        if (t.isLocked()) t.body.scrollTop = t.body.scrollHeight;
                        followScroll();
                    } else if (evt.type === "content") {
                        settleReq("answered");
                        replyText += evt.delta || "";
                        // RENDER BATCHING (user report 2026-11-28, "App freezing"):
                        // renderStream is a FULL markdown render + DOM reconcile —
                        // running it on EVERY stream chunk is O(n^2)-ish and froze
                        // the UI for 15-20 s on long replies while the CSS
                        // spinners kept animating (compositor-only motion). One
                        // render per animation frame instead of one per chunk.
                        if (!renderPending) {
                            renderPending = true;
                            requestAnimationFrame(() => {
                                renderPending = false;
                                // A frame queued just before `done` must not
                                // re-render the LAST-ROUND-only reply and pop the
                                // accumulated segments (seen live 2026-11-29).
                                if (streamFinalized) return;
                                renderStream(replyText);
                                followScroll();
                            });
                        }
                    } else if (evt.type === "fetch") {
                        settleReq("answered");
                        // ROUND BOUNDARY (user request 2026-09-28): this round is
                        // done — finalize its thinking block so the NEXT round's
                        // reasoning starts a fresh one.
                        if (currentThinking) {
                            currentThinking.toggle.classList.remove("streaming");
                            currentThinking = null;
                        }
                        // CONTEXT-FETCH RECEIPT (context-fetch redesign, user
                        // request 2026-09-25): the AI fetched local app data this
                        // round — populate the matching activity card.
                        if (typeof evt.results === "string" && evt.results.trim()) {
                            fetchResultsText += (fetchResultsText ? "\n\n" : "") + evt.results;
                        }
                        if (Array.isArray(evt.receipts)) {
                            fetchReceipts.push(...evt.receipts);
                            let card = pendingFetchCards.shift();
                            if (!card) {
                                card = createFetchActivityCard();
                                box.appendChild(card);
                            }
                            populateFetchCard(card, evt.receipts);
                        }
                        followScroll();
} else if (evt.type === "plan_restarted") {
                        // PERSIST (user decision 2026-11-29): the backend dropped
                        // this request so the model re-reads live pod/queue state —
                        // but everything already streamed STAYS. Completed
                        // concepts/design fences render now; fetch cards stay;
                        // stray working-cards become static notes. The re-issued
                        // stream then continues in the same message with a fresh
                        // segment list.
                        for (const s of streamSegs) {
                            if (s.type !== "fence") continue;
                            if (s.fenceType === "context-fetch") continue;
                            if (s.fenceType === "card") {
                                if (s.rendered) continue;
                                const note = createTransientActivity("card");   // half-written: never shown
                                s.el.replaceWith(note);
                                finalizeTransientNote(note);
                                continue;
                            }
                            if (s.fenceType === "concepts" || s.fenceType === "design") {
                                const rendered = s.rendered ? null : (s.fenceType === "concepts"
                                    ? renderConceptsBlock(s.content || "")
                                    : renderDesignCards(s.content || ""));
                                if (rendered) { s.el.replaceWith(rendered); s.rendered = true; }
                                continue;
                            }
                            finalizeTransientNote(s.el);
                        }
                        streamSegs.length = 0;
                        priorText += splitByFences(replyText).map((s) => (s.type === "prose" ? s.text : "")).join("") + "\n\n";
                        replyText = "";
                        roundStart = 0;
                        settleReq("answered");
                        if (currentThinking) { currentThinking.toggle.classList.remove("streaming"); currentThinking = null; }
                    } else if (evt.type === "plan_writer_start") {
                        settleReq("answered");
                        pwContext = {
                            model: evt.model || "Plan-Writer",
                            engine: evt.engine || "",
                            reason: evt.reason || "",
                            context: evt.context || "",
                            stage1_reply: evt.stage1_reply || "",
                            original_request: evt.original_request || text,
                            history: [],
                            sid: runSessionId,
                        };
                        // Only this reason means the main model refused (backend/assistant.py).
                        const refused = /^Stage 1 declined\b/.test(pwContext.reason);
                        let refusedText = "";
                        if (refused) {
                            refusedText = splitByFences(replyText.slice(roundStart))
                                .filter((x) => x.type === "prose").map((x) => x.text).join("").trim();
                            if (refusedText) hiddenRange = [roundStart, replyText.length];
                        }
                        // draw what has arrived now, so a late frame cannot land below the plan writer
                        if (replyText) renderStream(replyText);
                        handoffLine = buildHandoffLine(refused, refusedText);
                        box.appendChild(handoffLine);
                        pwCard = createPlanWriterCard(pwContext);
                        box.appendChild(pwCard.root);
                        followScroll();
                    } else if (evt.type === "plan_writer_done") {
                        if (!pwCard) {
                            pwContext = {
                                model: evt.model || "Plan-Writer",
                                context: "",
                                stage1_reply: "",
                                original_request: text,
                                history: [],
                                sid: runSessionId,
                            };
                            pwCard = createPlanWriterCard(pwContext);
                            box.appendChild(pwCard.root);
                        }
                        pwCard.onDone(evt);
                        followScroll();
                    } else if (evt.type === "nano_banana_start") {
                        _logFlashDiag("sse.nano_banana_start", `backend=${evt.backend || "?"}`);
                        settleReq("answered");
                        const nbRoot = document.createElement("div");
                        nbRoot.className = "pw-card";
                        const nbHeader = document.createElement("div");
                        nbHeader.className = "pw-header ac-head";
                        const nbTitleWrap = document.createElement("div");
                        nbTitleWrap.className = "pw-title-wrap";
                        const nbBadge = document.createElement("span");
                        nbBadge.className = "pw-badge ac-kind";
                        nbBadge.textContent = "Nano Banana";
                        const nbModelEl = document.createElement("span");
                        nbModelEl.className = "pw-model ac-title";
                        nbModelEl.textContent = evt.model_mode && evt.model_mode !== "default" ? evt.model_mode : "Gemini Web";
                        const nbStatusEl = document.createElement("span");
                        nbStatusEl.className = "pw-status is-working";
                        nbStatusEl.textContent = "Running…";
                        nbTitleWrap.append(nbBadge, nbModelEl, nbStatusEl);
                        const nbToggle = document.createElement("button");
                        nbToggle.type = "button";
                        nbToggle.className = "pw-toggle";
                        nbToggle.textContent = "▾";
                        nbToggle.title = "Collapse / expand Nano Banana Subagent";
                        nbHeader.append(nbTitleWrap, nbToggle);
                        const nbBody = document.createElement("div");
                        nbBody.className = "pw-body";
                        const nbLog = document.createElement("div");
                        nbLog.className = "pw-log";
                        const nbSpinner = document.createElement("div");
                        nbSpinner.className = "pw-spinner-row";
                        nbSpinner.innerHTML = `<span class="pw-spinner"></span><span>Opening Chrome, setting up Gemini Web & generating…</span>`;
                        nbLog.appendChild(nbSpinner);
                        if (evt.prompt) {
                            const pEl = document.createElement("div");
                            pEl.style.fontSize = "12px";
                            pEl.style.opacity = "0.85";
                            pEl.style.marginTop = "4px";
                            pEl.textContent = `Prompt: ${evt.prompt}`;
                            nbLog.appendChild(pEl);
                        }
                        nbBody.appendChild(nbLog);
                        nbRoot.append(nbHeader, nbBody);
                        box.appendChild(nbRoot);
                        box._nbCard = { root: nbRoot, statusEl: nbStatusEl, modelEl: nbModelEl, logEl: nbLog, spinner: nbSpinner };
                        followScroll();
                    } else if (evt.type === "nano_banana_done") {
                        let nbCard = box._nbCard;
                        if (!nbCard) {
                            const nbRoot = document.createElement("div");
                            nbRoot.className = "pw-card";
                            const nbHeader = document.createElement("div");
                            nbHeader.className = "pw-header ac-head";
                            const nbTitleWrap = document.createElement("div");
                            nbTitleWrap.className = "pw-title-wrap";
                            const nbBadge = document.createElement("span");
                            nbBadge.className = "pw-badge ac-kind";
                            nbBadge.textContent = "Nano Banana";
                            const nbModelEl = document.createElement("span");
                            nbModelEl.className = "pw-model ac-title";
                            const nbStatusEl = document.createElement("span");
                            nbStatusEl.className = "pw-status";
                            nbTitleWrap.append(nbBadge, nbModelEl, nbStatusEl);
                            nbHeader.appendChild(nbTitleWrap);
                            const nbBody = document.createElement("div");
                            nbBody.className = "pw-body";
                            const nbLog = document.createElement("div");
                            nbLog.className = "pw-log";
                            nbBody.appendChild(nbLog);
                            nbRoot.append(nbHeader, nbBody);
                            box.appendChild(nbRoot);
                            nbCard = { root: nbRoot, statusEl: nbStatusEl, modelEl: nbModelEl, logEl: nbLog, spinner: null };
                        }
                        if (nbCard.spinner && nbCard.spinner.parentNode) nbCard.spinner.remove();
                        nbCard.statusEl.classList.remove("is-working");
                        if (evt.model) nbCard.modelEl.textContent = evt.model;
                        const files = Array.isArray(evt.files) ? evt.files : [];
                        const savedPaths = Array.isArray(evt.saved_paths) ? evt.saved_paths : [];
                        const errStr = String(evt.error || "").trim();
                        if (evt.ok && errStr) {
                            nbCard.statusEl.textContent = "Done (with errors)";
                        } else if (evt.ok) {
                            nbCard.statusEl.textContent = "Done";
                        } else {
                            nbCard.statusEl.textContent = "Failed";
                        }
                        if (files.length) {
                            const fEl = document.createElement("div");
                            fEl.style.fontSize = "12px";
                            fEl.textContent = `Saved to Outputs: ${files.join(", ")}`;
                            nbCard.logEl.appendChild(fEl);
                        }
                        if (errStr) {
                            const eEl = document.createElement("div");
                            eEl.style.fontSize = "12px";
                            eEl.style.color = "#ff8a8a";
                            eEl.textContent = `Error: ${errStr}`;
                            nbCard.logEl.appendChild(eEl);
                        }
                        if (savedPaths.length || files.length) {
                            appendInlineImageCards(savedPaths.length ? savedPaths : files, [], "Nano Banana");
                            if (viewActive("gallery")) refreshGallery();
                        }
                        if (evt.ok) {
                            if (evt.text) {
                                const tEl = document.createElement("div");
                                tEl.style.fontSize = "12px";
                                tEl.style.marginTop = "4px";
                                tEl.textContent = evt.text;
                                nbCard.logEl.appendChild(tEl);
                            }
                        } else {
                            nbCard.statusEl.textContent = "Error";
                            nbCard.statusEl.style.color = "var(--danger, #e5534b)";
                            const errEl = document.createElement("div");
                            errEl.style.fontSize = "12px";
                            errEl.style.color = "var(--danger, #e5534b)";
                            errEl.textContent = evt.error || "Nano Banana generation failed.";
                            nbCard.logEl.appendChild(errEl);
                        }
                        followScroll();
                    } else if (evt.type === "done") {
                        // CONCEPT NAMES (user request 2026-09-28): the AI prints
                        // 'Selected concept: "<name>"' in an EARLIER round's
                        // reply; capture them from the ACCUMULATED text BEFORE
                        // replyText is replaced by the final reply.
                        conceptNames = extractConceptNames(replyText || "");
                        streamedText = replyText || "";
                        replyText = typeof evt.reply === "string" ? evt.reply : (replyText || "");
                        // Mods_to_make.md line 3 (2026-09-27): keep the AI's FULL
                        // raw output (prose + fetch/plan/action blocks) for history.
                        rawReply = typeof evt.raw_reply === "string" ? evt.raw_reply : "";
                        actions = Array.isArray(evt.actions) ? evt.actions : [];
                        plan = Array.isArray(evt.plan) ? evt.plan : [];
                        // Keep the ACCUMULATED reasoning (all rounds) for the
                        // transcript — the done event carries only the last round.
                        planDropped = !!evt.plan_dropped;
                        rawPlan = typeof evt.raw_plan === "string" ? evt.raw_plan : "";
                        planError = typeof evt.plan_error === "string" ? evt.plan_error : "";
                        planBlocked = !!evt.plan_blocked;
                        planBlockedReason = typeof evt.plan_blocked_reason === "string" ? evt.plan_blocked_reason : "";
                        // PROMPT VIEWER (user request 2026-09-26): stash the exact
                        // prompt parts on this user message's button.
                        turnRefused = !!evt.refused;
                        if (Array.isArray(evt.prompt_parts)) userMsg._promptParts = evt.prompt_parts;
                        if (typeof evt.model === "string") userMsg._promptModel = evt.model;
                        const who = handoffLine && handoffLine.querySelector(".pw-handoff-who");
                        if (who && evt.model) who.textContent = evt.model;
                        if (Array.isArray(evt.fetch_receipts) && evt.fetch_receipts.length) fetchReceipts = evt.fetch_receipts;
                        if (Array.isArray(evt.fetch_results) && evt.fetch_results.length) {
                            fetchResultsText = evt.fetch_results.filter((t) => typeof t === "string" && t.trim()).join("\n\n");
                        }
                        // TOKEN USAGE (Mods_to_make.md line 23, 2026-10-02): exact
                        // counts from OpenRouter — update the panel + remember this turn.
                        if (evt.usage && typeof evt.usage === "object") {
                            turnUsage = evt.usage;
                            updateTokenLine(evt.usage, cc);
                        }
                        // Safety: any fetch card that never received its receipts.
                        for (const card of pendingFetchCards) {
                            card.classList.remove("streaming");
                            card.open = false;
                        }
                        pendingFetchCards.length = 0;
                        done = true;
                        break;
                    } else if (evt.type === "error") {
                        throw new Error(evt.message || "Assistant error");
                    }
                }
                if (done) break;
            }
            // an aborted stream can also just END: treat it the same as the abort error
            if (!done && controller.signal.aborted) throw new DOMException("Chat stream aborted", "AbortError");

            streamFinalized = true;
            // FINALIZE (user decision 2026-11-29 — everything persists): the
            // segments ACCUMULATED across all rounds render in place; nothing is
            // popped or removed. Fenced concepts/design blocks resolve to their
            // cards from the split of the ACCUMULATED reply — the done event's
            // `reply` carries only the LAST round, so re-rendering THAT short
            // text would delete the earlier rounds' blocks (seen live 2026-11-29:
            // spinning forever, then everything vanished when the plan landed).
            // Fetch cards stay; stray working-cards become static notes.
            // after a handoff `reply` is the plan writer's own text, already shown in its panel
            const doneSegs = splitByFences((pwCard ? streamedText : replyText) || "");
            // `done` can beat the last animation-frame redraw: draw the streamed text now so no
            // card is left as a placeholder (or the reply, if nothing was streamed at all)
            const lastText = streamSegs.length ? streamedText : replyText;
            if (lastText && (streamSegs.length || splitByFences(lastText).some((s) => s.type === "fence" && s.fenceType === "card"))) renderStream(lastText);
            for (let _i = 0; _i < streamSegs.length; _i++) {
                const s = streamSegs[_i];
                if (s.type !== "fence") continue;
                if (s.fenceType === "context-fetch") continue;   // persistent record
                if (s.fenceType === "plan-notes" || s.fenceType === "handoff-plan-writer" || s.fenceType === "handoff-nano-banana") continue;
                if (s.fenceType === "concepts" || s.fenceType === "design") {
                    if (s.rendered) continue;   // already rendered when its fence closed
                    const fs = doneSegs[_i];
                    const content = (fs && fs.type === "fence" && fs.fenceType === s.fenceType)
                        ? fs.content
                        : (s.content || "");
                    const rendered = s.fenceType === "concepts"
                        ? renderConceptsBlock(content)
                        : renderDesignCards(content);
                    s.el.replaceWith(rendered);
                    s.rendered = true;
                    continue;
                }
                if (s.fenceType === "card") {
                    if (s.rendered) continue;
                    const note = createTransientActivity("card");   // never closed: no half-written card
                    s.el.replaceWith(note);
                    finalizeTransientNote(note);
                    s.el = note;
                    continue;
                }
                // The app-plan block becomes the RUN LINE (user decision
                // 2026-11-29): keep it live (spinner) so the plan-send code can
                // drive "Preparing a plan…" → "Plan running..." → completed/failed.
                if (s.fenceType === "app-plan") { planTransientEl = s.el; continue; }
                // PERSIST (user decision 2026-11-29): a working-card becomes a
                // static note — never removed — even when the real plan / action
                // cards render below it.
                finalizeTransientNote(s.el);
            }
            // The model declined and no plan writer took over: one line that opens on click.
            if (turnRefused && !pwCard) {
                const declined = splitByFences(replyText.slice(roundStart))
                    .filter((x) => x.type === "prose").map((x) => x.text).join("").trim();
                if (declined) {
                    hiddenRange = [roundStart, replyText.length];
                    if (streamSegs.length) renderStream(replyText);
                }
                const line = buildHandoffLine(true, declined, false);
                const who = line.querySelector(".pw-handoff-who");
                if (who && userMsg._promptModel) who.textContent = userMsg._promptModel;
                box.appendChild(line);
            }
            const hasProse = streamSegs.some((s) => s.type === "prose" && s.el.textContent.trim());
            const hasFetchCard = streamSegs.some((s) => s.type === "fence" && s.fenceType === "context-fetch");
            const hasAgentCard = streamSegs.some((s) => s.fenceType === "card" && s.rendered);
            if (!hasProse && !hasFetchCard && !hasAgentCard && !pwCard && !turnRefused) {
                const el = document.createElement("div");
                el.className = "msg msg-ai";
                el.innerHTML = renderMarkdown(replyText || "(proposed an action below)");
                box.appendChild(el);
            }
            settleReq("answered");
            // TOKEN USAGE (Mods_to_make.md line 23, 2026-10-02): a small line under
            // this turn showing exactly how many tokens it used.
            if (turnUsage) {
                const uEl = document.createElement("div");
                uEl.className = "msg-token-line";
                uEl.textContent = formatUsage(turnUsage);
                if (uEl.textContent) box.appendChild(uEl);
            }
            // Finalize every per-round thinking block (keep them when reasoning
            // was streamed; drop them all when there was none).
            for (const t of thinkingBlocks) t.toggle.classList.remove("streaming");
            if (!reasoningText) for (const t of thinkingBlocks) t.toggle.remove();

            // NEVER drop a plan silently (2026-09-08): if the AI wrote an
            // ```app-plan block but the backend could not parse it even after
            // repair + retry, it sets plan_dropped and passes the raw text.
            // Render a visible error card with the raw block so the plan never
            // "disappears" and the user always sees why there's no approve card.
            if (planDropped) {
                const dropCard = document.createElement("div");
                dropCard.className = "action-card plan-dropped-card";
                const dropTitle = document.createElement("div");
                dropTitle.className = "action-title";
                dropTitle.textContent = "⚠ The AI's plan could not be read";
                dropCard.appendChild(dropTitle);
                const dropBody = document.createElement("div");
                dropBody.className = "action-note";
                // Mods_to_make.md line 17 (2026-09-27): show the ACTUAL parse
                // error (from the backend) so the real reason is visible, not a
                // generic guess. TRUNCATED (user request 2026-09-28) so a long
                // parser message can never blow up the card.
                const reason = (planError || "the plan block was not valid JSON").slice(0, 300);
                dropBody.textContent = `The AI wrote a plan, but the app could not decode it. Reason: ${reason}. Ask the AI to try again — it should re-send the plan in a clean format.`;
                dropCard.appendChild(dropBody);
                if (rawPlan) {
                    // COLLAPSIBLE RAW PLAN (user request 2026-09-28): the raw
                    // block is long, so it lives in a collapsed <details> instead
                    // of dominating the card.
                    const details = document.createElement("details");
                    details.className = "plan-dropped-details";
                    const sum = document.createElement("summary");
                    sum.textContent = "Show the raw plan the AI sent";
                    details.appendChild(sum);
                    const dropPre = document.createElement("pre");
                    dropPre.className = "plan-dropped-raw";
                    dropPre.textContent = rawPlan.slice(0, 4000);
                    details.appendChild(dropPre);
                    dropCard.appendChild(details);
                }
                box.appendChild(dropCard);
                transcriptLines.push("   [PLAN LOST: the AI's plan could not be decoded — see the error card]");
                log("[Dashboard] The AI's plan could not be decoded — showing a visible error card.", "err");
            }

            // PLAN-REFRESH GATE (user mandate 2026-11-27): the backend refused a
            // plan that launches a pod / generates without first re-reading the
            // live pod and queue state. Show a clear card so the run never starts
            // silently and the user knows to ask again.
            if (planBlocked) {
                const blockCard = document.createElement("div");
                blockCard.className = "action-card plan-dropped-card";
                const blockTitle = document.createElement("div");
                blockTitle.className = "action-title";
                blockTitle.textContent = "⚠ The plan was withheld";
                blockCard.appendChild(blockTitle);
                const blockBody = document.createElement("div");
                blockBody.className = "action-note";
                blockBody.textContent = (planBlockedReason || "The app refused this plan because it did not re-read the live pod and queue state first.").slice(0, 400);
                blockCard.appendChild(blockBody);
                box.appendChild(blockCard);
                transcriptLines.push("   [PLAN WITHHELD: the plan did not re-read the live pod and queue state first]");
                log("[Dashboard] The AI's plan was withheld — it did not re-read the live pod and queue state first.", "err");
            }

            assistantHistory.push({ role: "user", content: text, mid: messageId });
            // Mods_to_make.md line 3 (2026-09-27): store the AI's FULL raw output
            // (prose + any context-fetch / app-plan / app-actions blocks) so the
            // AI sees all of its own previous outputs as context on later turns.
            // Mods_to_make.md line 5 (2026-09-27): ALSO append the raw fetch
            // RESULTS this turn so the AI keeps access to data it already
            // fetched and stops re-fetching the same info on later turns.
            const historyContent = (rawReply || replyText)
                + (fetchResultsText
                    ? "\n\n[FETCH RESULTS ALREADY RECEIVED — lookups made in this earlier turn; contents not kept, fetch again if needed]\n" + fetchResultsText
                    : "");
            assistantHistory.push({ role: "assistant", content: historyContent, mid: messageId });
            tellSessionTag("ah-session-chat", { sid: runSessionId, what: "reply", text: rawReply || replyText });
            try { window.dispatchEvent(new CustomEvent("ah-chat-turn", { detail: { sid: runSessionId } })); } catch (e) { /* Sessions autosave hook */ }
            console.log(`[Dashboard] Assistant replied (${replyText.length} chars, ${actions.length} proposed action(s), ${plan.length} plan step(s), ${reasoningText.length} reasoning chars).`);
            // Include the thinking block in the transcript copy (user request).
            if (reasoningText) {
                transcriptLines.push(`   [Thinking]\n${reasoningText}`);
            }
            // CONFUSION CHIP (user mandate 2026-09-23): when the AI states an
            // uncertainty in its reply ("I'm unsure...", "I don't know what X
            // contributes", "unclear"), show a small non-blocking chip so the
            // user can correct it in chat right there. The backend logs the
            // same signal to the confusion ledger.
            const confusionCue = /((?:i'?m (?:not sure|unsure))|i don'?t know|unclear|unknown purpose|no idea what)/i;
            if (replyText && confusionCue.test(replyText)) {
                const chip = document.createElement("div");
                chip.className = "action-status warn";
                chip.textContent = "🤔 The AI noted an uncertainty — you can correct it in chat.";
                box.appendChild(chip);
                transcriptLines.push("   [CONFUSION: the AI noted an uncertainty — see its reply]");
            }
            transcriptLines.push(`Assistant: ${replyText}`);
            // Agent-mode plan: hand it to the SERVER-SIDE AgentLoop. The plan
            // is rendered READ-ONLY here; the authoritative approval card comes
            // from the agent_approval_needed websocket event (it carries the
            // real approval id). The backend executes each step, observes
            // results, self-corrects on failure, and streams progress.
            if (plan.length) {
                await sendPlanToAgent(plan, { text, conceptNames, runSessionId, planTransientEl, picks: launchPicks });
            }
            // PER-REPLY ACTION GROUP (user request 2026-09-27): the action cards
            // produced by THIS reply are wrapped in one .action-group container
            // with its OWN Approve All / Deny All bar, so the batch buttons apply
            // ONLY to this reply's edits — never to the whole conversation. Each
            // card still keeps its own Approve / Deny buttons.
            const actionGroup = document.createElement("div");
            actionGroup.className = "action-group";
            actionGroup._cards = [];
            actionGroup._chat = cc;
            for (const action of actions) {
                const card = renderActionCard(action, cc);
                if (!card) continue;  // no-change proposal — skipped
                actionGroup.appendChild(card);
                if (!card.classList.contains("edit-blocked")) {
                    actionGroup._cards.push(card);
                    card._group = actionGroup;
                }
                transcriptLines.push(`   [Proposed: ${card._summary || describeAction(action)}]`);
                log(`[Frontend] Action card shown in chat: ${action.type} - ${card._summary || describeAction(action)}`);
                // Model URLs are verified automatically so a dead link can
                // never waste a pod launch.
                if (action.type === "add_model" && action.url) {
                    const badge = document.createElement("div");
                    badge.className = "action-note";
                    badge.textContent = "Verifying download URL...";
                    card.appendChild(badge);
                    // Approve stays LOCKED until the URL proves it exists —
                    // dead links must never be applicable (live lesson 2026-08-24:
                    // the assistant proposed two 404 URLs that were approvable).
                    const approveBtn = card.querySelector(".action-buttons .btn-primary");
                    if (approveBtn) approveBtn.disabled = true;
                    api("/api/models/verify", { method: "POST", body: JSON.stringify({ url: action.url }) })
                        .then((v) => {
                            badge.textContent = `${v.ok ? "✓" : "⚠"} ${v.note}`;
                            badge.style.color = v.ok ? "var(--accent)" : "var(--warn)";
                            if (approveBtn) approveBtn.disabled = !v.ok;
                            log(`Model URL verification: ${action.url} — ${v.note} (Approve ${v.ok ? "unlocked" : "kept LOCKED"})`);
                        })
                        .catch((err) => {
                            badge.textContent = `⚠ Verification failed: ${err.message}`;
                            if (approveBtn) approveBtn.disabled = true;
                            log(`Model URL verification FAILED: ${err.message}`, "err");
                        });
                }
            }
            if (actionGroup._cards.length) {
                // ONE Approve All / Deny All bar for THIS reply's cards only.
                const groupBar = document.createElement("div");
                groupBar.className = "action-group-bar";
                const groupLabel = document.createElement("span");
                groupLabel.className = "action-note";
                groupLabel.textContent = `${actionGroup._cards.length} proposal(s) in this reply:`;
                const groupApproveAll = document.createElement("button");
                groupApproveAll.className = "btn btn-primary btn-small";
                groupApproveAll.textContent = "Approve All";
                const groupDenyAll = document.createElement("button");
                groupDenyAll.className = "btn btn-ghost btn-small";
                groupDenyAll.textContent = "Deny All";
                groupApproveAll.addEventListener("click", async () => {
                    groupApproveAll.disabled = true;
                    // CONTINUE-ON-FAILURE (session 223, 2026-09-30): one bad card
                    // must never lose the rest of the batch (seen live: the areola
                    // open-questions card was never attempted because the batch
                    // stopped on card 1). Apply EVERY card, then summarize. Failed
                    // cards stay pending for individual retry.
                    let applied = 0;
                    const failures = [];
                    let skipped = 0;
                    for (const card of actionGroup._cards) {
                        if (!pendingCards.has(card)) continue;
                        if (!card._applyAll) {
                            skipped += 1;
                            log(`Approve All SKIPPED a pending card with nothing to apply: ${card._summary || "malformed card"} — it needs an individual fix or a Deny.`, "warn");
                            continue;
                        }
                        try {
                            await card._applyAll();
                            applied += 1;
                        } catch (err) {
                            failures.push(err?.message || String(err));
                            log(`Approve All item FAILED (continuing): ${err?.message || err}`, "err");
                        }
                    }
                    if (failures.length || skipped) {
                        groupApproveAll.disabled = false;
                        toast(`Approve All: ${applied} applied, ${failures.length} failed, ${skipped} skipped (nothing to apply — fix or deny those cards individually).${failures.length ? ` First error: ${failures[0]}` : ""}`, "error");
                    } else {
                        toast("All proposals in this reply applied.", "success");
                    }
                    updateGroupBar(actionGroup);
                });
                groupDenyAll.addEventListener("click", () => {
                    for (const card of actionGroup._cards) {
                        if (!pendingCards.has(card)) continue;
                        pendingCards.delete(card);
                        const _secs = Array.from(card.querySelectorAll(".edit-sec"));
                        if (_secs.length) {
                            // edit cards keep a "Rejected — nothing changed" note instead of vanishing
                            _secs.forEach((sc) => { if (sc._markDecided) sc._markDecided("no"); });
                            card._remaining = 0;
                            card.classList.add("edit-done");
                            for (const b of card.querySelectorAll("button:not([data-edit-view])")) b.disabled = true;
                            for (const row of card.querySelectorAll(".action-buttons")) row.style.display = "none";
                            transcriptLines.push(`   [DENIED: ${card._summary || "edit"}]`);
                            log(`[Frontend] Action card DENIED by the user: ${card._summary || "edit"}`);
                        } else {
                            card.remove();
                        }
                    }
                    updateActionBar();
                    groupBar.remove();
                    log("All proposals in this reply denied by user.");
                });
                groupBar.appendChild(groupLabel);
                groupBar.appendChild(groupApproveAll);
                groupBar.appendChild(groupDenyAll);
                actionGroup.appendChild(groupBar);
                // Store the bar so updateGroupBar can disable it once every
                // card in this reply is resolved (user request 2026-09-27).
                actionGroup._bar = { bar: groupBar, approveAll: groupApproveAll, denyAll: groupDenyAll, label: groupLabel };
                box.appendChild(actionGroup);
            } else if (actionGroup.children.length) {
                box.appendChild(actionGroup);   // only blocked cards: shown, with no batch bar
            }
        } catch (err) {
            const msg = err?.message || String(err);
            // The user pressed Stop (Clear bumps the context generation and is handled below).
            if (myGen === cc.gen && !done && (err?.name === "AbortError" || thisChatController?.signal.aborted)) {
                if (box.contains(userMsg)) keepStoppedReply();
                else log("[Chat] Reply stopped, but its message is no longer in the chat - nothing was added.", "warn");
                box.scrollTop = box.scrollHeight;
                return;
            }
            const _wasAborted = myGen !== cc.gen || (err && err.name === "AbortError");
            if (_wasAborted) { for (const r of reqLines) r.el.remove(); curReq = null; }
            else { settleReq("stopped"); for (const r of reqLines) if (r.el.dataset.state === "waiting" || r.el.dataset.state === "thinking") { r.el.dataset.state = "stopped"; reqSetText(r, `Request ${r.n} · stopped`); } }
            for (const t of thinkingBlocks) t.toggle.remove();
            for (const s of streamSegs) s.el.remove();
            // Mods_to_make.md line 19 (2026-09-28): a Clear-aborted stream is NOT
            // an error — clean up silently and add nothing to history.
            if (myGen !== cc.gen || (err && err.name === "AbortError")) {
                console.log("[Dashboard] Chat stream aborted by Clear — no reply added.");
                box.scrollTop = box.scrollHeight;
                return;
            }
            tellSessionTag("ah-session-chat", { sid: runSessionId, what: "error", text: msg });
            const errEl = document.createElement("div");
            errEl.className = "msg msg-err";
            errEl.textContent = `Assistant error: ${msg}`;
            box.appendChild(errEl);
            console.warn(`[Dashboard] Assistant failed: ${msg}`);
        } finally {
            // Success, error, abort and early returns all end here: release the
            // "agent is replying" flag, but only if it is still OUR controller.
            if (thisChatController && activeChatRuns.get(runSessionId) === thisChatController) {
                activeChatRuns.delete(runSessionId);
            }
            syncAssistantSendButton();
            // a reply that ended while another session was on screen is saved to its own session
            if (cc !== visibleChat && chatContexts.get(cc.sid) === cc && myGen === cc.gen) {
                cc.unsaved = true;
                window.dispatchEvent(new CustomEvent("ah-chat-turn", { detail: { sid: cc.sid } }));
            }
        }
        box.scrollTop = box.scrollHeight;
    }
    $("assistant-send").addEventListener("click", sendAssistantMessage);
    // REFERENCE IMAGE (user request 2026-10-02): wire the picker + chip.
    initReferenceImage();
    // TRAIN A PERSON (Stage 3, 2026-10-02): wire the training window.
    initTraining();
    // PERSON BUILDER (Stage 5, 2026-10-02): wire the create-a-person window.
    initPersonBuilder();

    // ---- Experimentation (manual batch mode, user mandate 2026-08-25) ----
    // REWORKED (user mandate 2026-09-23): clicking 🧪 opens a small textbox for
    // OPTIONAL custom focus instructions (lighting, posing, realism, LoRA
    // combos...). Run sends a SHORT request — "Run an experiment session" plus
    // the focus line when given; blank behaves exactly like before. ALL the
    // experiment how-to (question kinds, one variable per test, shared seed,
    // isolation/combination tests, queue behavior) lives in the AI's own
    // instructions (backend/assistant.py EXPERIMENTATION section) — never in
    // the sent prompt.
    $("assistant-experiment")?.addEventListener("click", () => {
        setPanelOpen(true);
        const box = $("assistant-experiment-box");
        const show = box.style.display === "none" || !box.style.display;
        box.style.display = show ? "block" : "none";
        if (show) $("assistant-experiment-focus").focus();
    });
    $("assistant-experiment-run").addEventListener("click", () => {
        const focus = ($("assistant-experiment-focus").value || "").trim();
        $("assistant-experiment-box").style.display = "none";
        $("assistant-input").value = focus
            ? "Run an experiment session. Focus for this batch: " + focus
            : "Run an experiment session.";
        sendAssistantMessage();
        log("[Dashboard] Experiment session requested" + (focus ? " (focus: " + focus.slice(0, 80) + ")" : " (no focus — the AI picks from the open questions)") + " — the AI will propose a test plan for approval.");
    });
    $("assistant-experiment-cancel").addEventListener("click", () => {
        $("assistant-experiment-box").style.display = "none";
    });
    chatInput.addEventListener("keydown", (e) => {
        if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            sendAssistantMessage(e);
        }
    });

    /* OpenRouter model selector: the ⚙ button toggles a dropdown of available
       models; the user picks one and it becomes the active assistant model.
       Favorites are remembered in localStorage and shown at the top. */
    const modelRow = $("assistant-model-row");
    const modelSelect = $("assistant-model-select");
    const endpointSelect = $("assistant-endpoint-select");
    const endpointInfo = $("assistant-endpoint-info");
    const FAV_KEY = "assistant_favorite_models";
    // ENDPOINT SELECTION (user request 2026-11-01): remember the model + chosen
    // endpoint across restarts so a pinned provider survives a reboot.
    const SELECTION_KEY = "assistant_model_selection";

    function getFavorites() {
        try { return JSON.parse(localStorage.getItem(FAV_KEY) || "[]"); }
        catch { return []; }
    }
    function saveFavorites(favs) {
        try { localStorage.setItem(FAV_KEY, JSON.stringify(favs)); } catch {}
    }
    function getStoredSelection() {
        try { return JSON.parse(localStorage.getItem(SELECTION_KEY) || "null"); }
        catch { return null; }
    }
    function saveStoredSelection(sel) {
        try { localStorage.setItem(SELECTION_KEY, JSON.stringify(sel || {})); } catch {}
    }
    function selectionMatches(a, b) {
        if (!a || !b) return false;
        return (a.model || "") === (b.model || "")
            && (a.mode || "auto") === (b.mode || "auto")
            && (a.provider || "") === (b.provider || "")
            && (a.quantization || "") === (b.quantization || "");
    }
    function selectionPayload(sel) {
        return {
            model: sel.model,
            mode: sel.mode || "auto",
            provider: sel.provider || null,
            quantization: sel.quantization || null,
            allow_fallbacks: sel.allow_fallbacks,
        };
    }

    // ASSISTANT TOGGLES (2026-11-29 fix): the autofix + fast-boot toggles used to
    // live INSIDE loadAssistantModels()'s empty-list branch, so they only
    // initialized when the model list was empty (never, in practice) — the
    // fast-boot toggle therefore never loaded its saved state and never saved.
    // They now live in ONE idempotent init that runs at startup.
    function initAssistantToggles() {
        const autofixChk = $("assistant-autofix");
        if (autofixChk) {
            api("/api/assistant/autofix").then((r) => {
                autofixChk.checked = !!(r && r.enabled);
            }).catch(() => { /* keep default OFF */ });
            autofixChk.addEventListener("change", async (e) => {
                const on = !!e.target.checked;
                try {
                    await api("/api/assistant/autofix", { method: "POST", body: JSON.stringify({ enabled: on }) });
                    log(`[Dashboard] AI auto-fix (self-correct) ${on ? "ON" : "OFF"}.`, "ok");
                    toast(`Auto-fix ${on ? "enabled" : "disabled"}.`, "success");
                } catch (err) {
                    log(`[Dashboard] Could not set auto-fix: ${err?.message || err}`, "err");
                    e.target.checked = !on;
                }
            });
        }
        // FAST BOOT MODE (user-approved design 2026-11-29): toggle + boot-cache
        // idle timeout. Default ON; persisted server-side (app_settings.json).
        const fastbootChk = $("assistant-fastboot");
        const fastbootTimeout = $("assistant-fastboot-timeout");
        if (fastbootChk) {
            api("/api/assistant/fast-boot").then((r) => {
                if (r) {
                    fastbootChk.checked = !!r.enabled;
                    if (fastbootTimeout && typeof r.timeout_min === "number") {
                        fastbootTimeout.value = r.timeout_min;
                    }
                }
            }).catch(() => { /* keep the server default */ });
            fastbootChk.addEventListener("change", async (e) => {
                const on = !!e.target.checked;
                try {
                    const t = fastbootTimeout ? Number(fastbootTimeout.value) || 60 : 60;
                    await api("/api/assistant/fast-boot", { method: "POST", body: JSON.stringify({ enabled: on, timeout_min: t }) });
                    log(`[Dashboard] Fast Boot Mode ${on ? "ON" : "OFF"}.`, "ok");
                    toast(`Fast Boot ${on ? "enabled" : "disabled"}.`, "success");
                } catch (err) {
                    log(`[Dashboard] Could not set Fast Boot: ${err?.message || err}`, "err");
                    e.target.checked = !on;
                }
            });
            if (fastbootTimeout) {
                fastbootTimeout.addEventListener("change", async () => {
                    const t = Number(fastbootTimeout.value) || 60;
                    try {
                        await api("/api/assistant/fast-boot", { method: "POST", body: JSON.stringify({ enabled: fastbootChk.checked, timeout_min: t }) });
                        log(`[Dashboard] Fast Boot cache idle timeout set to ${t} min.`, "ok");
                    } catch (err) {
                        log(`[Dashboard] Could not set the Fast Boot timeout: ${err?.message || err}`, "err");
                    }
                });
            }
        }
        // WHERE TO GENERATE (2026-12-15): which company runs the GPU machine.
        // The list (and whether each option is set up) comes from the server.
        const providerSel = $("compute-provider-select");
        const providerInfo = $("compute-provider-info");
        if (providerSel) {
            const fillProviders = (res) => {
                const list = Array.isArray(res && res.providers) ? res.providers : [];
                providerSel.innerHTML = "";
                for (const p of list) {
                    const opt = document.createElement("option");
                    opt.value = p.key;
                    opt.textContent = p.configured ? p.label : `${p.label} (not set up)`;
                    opt.disabled = !p.configured && !p.selected;
                    opt.title = p.configured ? "" : (p.reason || "Not set up yet");
                    providerSel.appendChild(opt);
                }
                providerSel.value = (res && res.selected) || "runpod_pod";
                state.computeProvider = providerSel.value;
                syncGpuCloudOptions(providerClouds(state.computeProvider));
                const cur = list.find((p) => p.key === providerSel.value);
                if (providerInfo) {
                    providerInfo.textContent = cur && !cur.configured ? `Not set up: ${cur.reason || "see setup notes"}` : "";
                }
            };
            api("/api/settings/compute-provider").then(fillProviders).catch(() => { /* keep empty list */ });
            providerSel.addEventListener("change", async (e) => {
                const wanted = e.target.value;
                try {
                    const res = await api("/api/settings/compute-provider", { method: "POST", body: JSON.stringify({ provider: wanted }) });
                    fillProviders(res);
                    log(`[Dashboard] Where to generate set to ${wanted}.`, "ok");
                    toast("Where to generate saved.", "success");
                    try {
                        state.gpus = await api(`/api/gpus?provider=${encodeURIComponent(state.computeProvider)}`);
                        renderGpuSelect();
                        if (window.loadGpuPreferences) await window.loadGpuPreferences();
                        await refreshGpuStats();
                    } catch (reErr) {
                        log(`[Dashboard] Could not reload GPU list for ${wanted}: ${reErr?.message || reErr}`, "warn");
                    }
                } catch (err) {
                    const msg = err?.message || String(err);
                    log(`[Dashboard] Could not change where to generate: ${msg}`, "err");
                    toast(msg, "error");
                    try { fillProviders(await api("/api/settings/compute-provider")); } catch { /* ignore */ }
                }
            });
        }
        const vscodeChk = $("toggle-use-vscode-agent");
        const vscodeSettingsBtn = $("btn-vscode-agent-settings");
        api("/api/settings/agent-mode").then((r) => {
            applyVscodeAgentMode(!!(r && r.use_vscode_agent));
        }).catch(() => { /* keep default OFF */ });
        if (vscodeChk) {
            vscodeChk.addEventListener("change", async (e) => {
                const on = !!e.target.checked;
                try {
                    await api("/api/settings/agent-mode", { method: "POST", body: JSON.stringify({ use_vscode_agent: on }) });
                    applyVscodeAgentMode(on);
                    log(`[Dashboard] Use VS Code for Agent ${on ? "ON" : "OFF"}.`, "ok");
                    toast(`Use VS Code for Agent ${on ? "enabled" : "disabled"}.`, "success");
                } catch (err) {
                    log(`[Dashboard] Could not set Use VS Code for Agent: ${err?.message || err}`, "err");
                    e.target.checked = !on;
                }
            });
        }
        if (vscodeSettingsBtn) {
            vscodeSettingsBtn.addEventListener("click", () => switchView("system"));
        }
        initWanOutputFps();
        // Long-form 11: "Face swap on video frames" (default OFF; a plan can override it per film).
        const vfsChk = $("toggle-video-face-swap");
        if (vfsChk) {
            api("/api/settings/video-face-swap").then((r) => { vfsChk.checked = !!(r && r.enabled); }).catch(() => { /* keep OFF */ });
            vfsChk.addEventListener("change", async (e) => {
                const on = !!e.target.checked;
                try {
                    await api("/api/settings/video-face-swap", { method: "POST", body: JSON.stringify({ enabled: on }) });
                    log(`[Dashboard] Face swap on video frames ${on ? "ON" : "OFF"}.`, "ok");
                    toast(`Face swap on video frames ${on ? "enabled" : "disabled"}.`, "success");
                } catch (err) {
                    log(`[Dashboard] Could not set face swap on video frames: ${err?.message || err}`, "err");
                    e.target.checked = !on;
                }
            });
        }
    }

    // Wan output frame rate (RIFE interpolation): 16 = off. Backend field is wan_output_fps.
    function initWanOutputFps() {
        const sel = $("select-wan-output-fps");
        if (!sel) return;
        api("/api/settings/wan-output-fps").then((r) => { if (r && r.fps != null) sel.value = String(r.fps); }).catch(() => { /* keep default 24 */ });
        sel.addEventListener("change", async () => {
            const fps = Number(sel.value) || 24;
            try {
                await api("/api/settings/wan-output-fps", { method: "POST", body: JSON.stringify({ wan_output_fps: fps, fps }) });
                log(`[Dashboard] Wan output frame rate set to ${fps} fps.`, "ok");
                toast(`Wan output frame rate: ${fps} fps${fps === 16 ? " (off)" : ""}.`, "success");
            } catch (err) {
                log(`[Dashboard] Could not set the Wan output frame rate: ${err?.message || err}`, "err");
            }
        });
    }

    async function loadAssistantModels() {
        try {
            const res = await api("/api/assistant/models");
            const models = Array.isArray(res.models) ? res.models : [];
            const backendActive = res.active || "";
            const backendSelection = res.active_selection || { model: backendActive, mode: "auto" };
            const stored = getStoredSelection();
            const storedValid = stored && stored.model && models.some((m) => m.id === stored.model);
            const selection = storedValid ? stored : backendSelection;
            const active = selection.model || backendActive || "";
            const favs = getFavorites();
            modelSelect.replaceChildren();
            if (!models.length) {
                const opt = document.createElement("option");
                opt.value = active;
                opt.textContent = active || "No models available";
                modelSelect.appendChild(opt);
                // Unknown model list — do not grey out the option.
                assistantModelVision = true;
    updateIncludeImagesOption();
                renderEndpointOptions(active, selection, null);
                return;
            }
            // Favorites first, then the rest.
            const sorted = [...models].sort((a, b) => {
                const af = favs.includes(a.id) ? 0 : 1;
                const bf = favs.includes(b.id) ? 0 : 1;
                return af - bf || a.name.localeCompare(b.name);
            });
            for (const m of sorted) {
                const opt = document.createElement("option");
                opt.value = m.id;
                const star = favs.includes(m.id) ? "★ " : "";
                opt.textContent = `${star}${m.name}`;
                if (m.id === active) opt.selected = true;
                modelSelect.appendChild(opt);
            }
            // VISION CAPABILITY (user request 2026-09-27): grey out the
            // "Include images in messages" option when the active model cannot
            // see images.
            const activeModel = models.find((m) => m.id === active);
            assistantModelVision = activeModel ? !!activeModel.vision : true;
            updateIncludeImagesOption();
            // Restore a stored endpoint selection only when it differs from the
            // backend's current one (avoids a needless POST on every load).
            if (storedValid && !selectionMatches(stored, backendSelection)) {
                try {
                    const saved = await api("/api/assistant/model", { method: "POST", body: JSON.stringify(selectionPayload(stored)) });
                    if (saved && saved.selection) saveStoredSelection(saved.selection);
                } catch (err) {
                    log(`[Dashboard] Could not restore stored endpoint selection: ${err?.message || err}`, "warn");
                    saveStoredSelection(backendSelection);
                }
            }
            log(`[Dashboard] Loaded ${models.length} OpenRouter model(s); active=${active} (vision=${assistantModelVision}).`);
            await loadAssistantEndpoints(active, selection);
        } catch (err) {
            log(`[Dashboard] Could not load OpenRouter models: ${err?.message || err}`, "err");
        }
    }

    async function loadAssistantEndpoints(model, selection, force) {
        if (!model || !endpointSelect) { renderEndpointOptions(model, selection, null); return; }
        endpointSelect.disabled = true;
        try {
            const res = await api(`/api/assistant/endpoints?model=${encodeURIComponent(model)}${force ? "&force=1" : ""}`);
            renderEndpointOptions(model, selection, res);
            if (res && res.note) log(`[Dashboard] Endpoint list for ${model}: ${res.note}`, "warn");
        } catch (err) {
            log(`[Dashboard] Could not load endpoints for ${model}: ${err?.message || err}`, "err");
            renderEndpointOptions(model, selection, null);
        } finally {
            endpointSelect.disabled = false;
        }
    }

    function renderEndpointOptions(model, selection, res) {
        if (!endpointSelect) return;
        endpointSelect.replaceChildren();
        const rec = res && res.recommended ? res.recommended : null;
        const recEndpoint = rec && rec.endpoint ? rec.endpoint : null;
        // NEW-CHAT COST PROJECTION (user report 2026-11-28, "Cost tracking"): the
        // "est $" is the average WHOLE-CONVERSATION cost for this model/endpoint
        // (backend `conversation_estimate`), not the price of one request. Falls
        // back to the per-request rate-card estimate when no chat history exists.
        const recCost = rec && rec.conversation_estimate != null
            ? Number(rec.conversation_estimate)
            : (rec && rec.expected_cost != null ? Number(rec.expected_cost) : null);
        const autoOpt = document.createElement("option");
        autoOpt.value = "__auto__";
        if (recEndpoint) {
            const quant = recEndpoint.quantization ? ` ${recEndpoint.quantization}` : "";
            const cost = recCost != null ? ` — est $${recCost.toFixed(6)}` : "";
            autoOpt.textContent = `Auto (cheapest: ${recEndpoint.provider_name || recEndpoint.provider_slug || "?"}${quant}${cost})`;
        } else {
            autoOpt.textContent = "Auto (cheapest at send time)";
        }
        endpointSelect.appendChild(autoOpt);
        const endpoints = res && Array.isArray(res.endpoints) ? res.endpoints : [];
        const pinned = selection && selection.mode === "pinned" ? (selection.provider || "") : "";
        for (const e of endpoints) {
            const opt = document.createElement("option");
            opt.value = e.slug;
            const rates = e.rates || {};
            const inRate = Number(rates.prompt_per_1m) || 0;
            const outRate = Number(rates.completion_per_1m) || 0;
            const up = e.uptime != null ? `${Math.round(Number(e.uptime))}%` : "?";
            const lat = e.latency != null ? `${Math.round(Number(e.latency))}ms` : "?";
            const quant = e.quantization || "default";
            const free = e.is_free ? " (free)" : "";
            opt.textContent = `${e.provider_name || e.provider_slug || "?"} ${quant}${free} — $${inRate.toFixed(2)}/$${outRate.toFixed(2)} per 1M · ${up} up · ${lat}`;
            if (pinned && e.slug === pinned) opt.selected = true;
            endpointSelect.appendChild(opt);
        }
        if (pinned && !endpoints.some((e) => e.slug === pinned)) {
            const opt = document.createElement("option");
            opt.value = pinned;
            opt.textContent = `${pinned} (pinned — not in current list)`;
            opt.selected = true;
            endpointSelect.appendChild(opt);
        }
        if (!pinned) autoOpt.selected = true;
        if (!endpointInfo) return;
        if (recEndpoint) {
            const rates = recEndpoint.rates || {};
            const inRate = Number(rates.prompt_per_1m) || 0;
            const outRate = Number(rates.completion_per_1m) || 0;
            const cache = rates.cache_read_per_1m != null ? ` · cache $${Number(rates.cache_read_per_1m).toFixed(2)}` : "";
            const up = recEndpoint.uptime != null ? `${Math.round(Number(recEndpoint.uptime))}%` : "?";
            const lat = recEndpoint.latency != null ? `${Math.round(Number(recEndpoint.latency))}ms` : "?";
            const quant = recEndpoint.quantization ? ` ${recEndpoint.quantization}` : "";
            const cost = recCost != null ? ` · est $${recCost.toFixed(6)}` : "";
            endpointInfo.textContent = `Auto: ${recEndpoint.provider_name || recEndpoint.provider_slug || "?"}${quant} — $${inRate.toFixed(2)}/$${outRate.toFixed(2)} per 1M${cache} · ${up} up · ${lat}${cost}`;
        } else {
            endpointInfo.textContent = res && res.note ? res.note : "Endpoint pricing unavailable — OpenRouter will route automatically.";
        }
    }

    // The AI model selector now lives INSIDE the hamburger menu (user request
    // 2026-09-27) — the gear button is gone. Load the model list once at init
    // and refresh it when the menu is hovered if it is still empty.
    $("assistant-menu")?.addEventListener("mouseenter", () => {
        if (!modelSelect.options.length) loadAssistantModels();
    });
loadAssistantModels();
    initAssistantToggles();

    modelSelect.addEventListener("change", async () => {
        const chosen = modelSelect.value;
        if (!chosen) return;
        const selection = { model: chosen, mode: "auto", provider: null, quantization: null, allow_fallbacks: true };
        saveStoredSelection(selection);
        try {
            const res = await api("/api/assistant/model", { method: "POST", body: JSON.stringify(selectionPayload(selection)) });
            const applied = (res && res.selection) || selection;
            saveStoredSelection(applied);
            const favs = getFavorites();
            if (!favs.includes(chosen)) {
                favs.push(chosen);
                saveFavorites(favs.slice(-10));  // keep at most 10 favorites
            }
            log(`[Dashboard] Assistant model set to: ${chosen} (auto endpoint)`, "ok");
            toast(`AI model set to ${chosen}`, "success");
            await loadAssistantEndpoints(chosen, applied);
            // VISION BANNER (user report 2026-11-25): re-check whether the newly
            // selected model can see images, so the warning appears or clears at once.
            _attachModelsCache = null;
            updateVisionBanner();
        } catch (err) {
            log(`[Dashboard] Could not set assistant model: ${err?.message || err}`, "err");
            toast(`Could not set model: ${err?.message || err}`, "error");
        }
    });

    endpointSelect?.addEventListener("change", async () => {
        const chosen = endpointSelect.value;
        const model = modelSelect.value;
        if (!chosen || !model) return;
        const isAuto = chosen === "__auto__";
        const selection = {
            model,
            mode: isAuto ? "auto" : "pinned",
            provider: isAuto ? null : chosen,
            quantization: isAuto ? null : (chosen.includes("/") ? chosen.split("/").slice(1).join("/") : null),
            allow_fallbacks: isAuto,
        };
        saveStoredSelection(selection);
        try {
            const res = await api("/api/assistant/model", { method: "POST", body: JSON.stringify(selectionPayload(selection)) });
            const applied = (res && res.selection) || selection;
            saveStoredSelection(applied);
            log(`[Dashboard] Assistant endpoint set to: ${isAuto ? "Auto (cheapest)" : chosen}`, "ok");
            toast(`Endpoint: ${isAuto ? "Auto (cheapest)" : chosen}`, "success");
            if (res && res.warning) log(`[Dashboard] Endpoint warning: ${res.warning}`, "warn");
            await loadAssistantEndpoints(model, applied);
        } catch (err) {
            log(`[Dashboard] Could not set endpoint: ${err?.message || err}`, "err");
            toast(`Could not set endpoint: ${err?.message || err}`, "error");
            const fallback = { model, mode: "auto" };
            saveStoredSelection(fallback);
            await loadAssistantEndpoints(model, fallback);
        }
    });

    $("assistant-endpoint-refresh")?.addEventListener("click", () => {
        const sel = getStoredSelection() || { model: modelSelect.value, mode: "auto" };
        loadAssistantEndpoints(modelSelect.value, sel, true);
    });

    // INCLUDE IMAGES IN MESSAGES (user request 2026-09-27): the menu checkbox
    // attaches this conversation's inline images to every message. It is
    // DISABLED (greyed out) when the active model is not vision-capable, so the
    // user can never try to send pictures to a model that cannot see them.
    function updateIncludeImagesOption() {
        const chk = $("assistant-include-images");
        const label = $("assistant-include-images-label");
        if (!chk) return;
        const canSee = assistantModelVision;
        chk.disabled = !canSee;
        if (!canSee) {
            chk.checked = false;
            includeImagesInMessages = false;
        }
        if (label) {
            label.classList.toggle("disabled", !canSee);
            label.title = canSee
                ? "Attach the images generated in this conversation to every message you send, so the AI can look at them (vision analysis / experiment analysis)."
                : "The selected AI model cannot see images — pick a vision-capable model to enable this.";
        }
    }
    $("assistant-include-images")?.addEventListener("change", (e) => {
        includeImagesInMessages = !!e.target.checked;
        log(`[Dashboard] Include images in messages: ${includeImagesInMessages ? "ON" : "OFF"} (${conversationInlineImages.length} image(s) in this conversation).`, "ok");
    });
    updateIncludeImagesOption();

/* ---------------- Baked Image UI (tiered GHCR boot acceleration) ---------------- */

async function refreshBakedImages() {
    try {
        const res = await api("/api/image/status");
        const enabled = !!res.enabled;
        const families = Array.isArray(res.families) ? res.families : [];
        const base = res.base || null;
        const baseBox = $("baked-image-base");
        const box = $("baked-image-list");
        box.innerHTML = "";
        if (!enabled) {
            baseBox.innerHTML = '<p class="hint">Baked images are off. Set GHCR_ENABLED=1 and GHCR_USER in .env to pre-bake ComfyUI + tier-2 models into public GHCR images and cut the ~2 min boot floor.</p>';
            $("btn-rebuild-image").disabled = true;
            log("[Dashboard] Baked image: disabled (no GHCR config).");
            return;
        }
        $("btn-rebuild-image").disabled = false;

        // ComfyUI-only base image (used for EVERY launch when it exists).
        if (base && base.image) {
            const built = base.built_at ? new Date(base.built_at * 1000).toLocaleString() : "never";
            const badge = base.stale
                ? '<span class="badge badge-warn" title="The base image needs a rebuild">STALE</span>'
                : '<span class="badge badge-ok" title="ComfyUI + custom nodes are baked; models download at boot">OK</span>';
            baseBox.innerHTML = `
                <div class="recipe-model-row" style="gridTemplateColumns: minmax(140px, 1fr) auto auto;">
                    <span class="model-name" title="${escapeHtml(base.image || "")}">ComfyUI base</span>
                    <span class="hint" style="font-size: 0.8em;">${base.baked_nodes} nodes baked · ${escapeHtml(built)}</span>
                    ${badge}
                </div>
            `;
        } else {
            baseBox.innerHTML = '<p class="hint">ComfyUI base image not built yet — press "Rebuild" to bake ComfyUI + custom nodes so every pod skips the install floor.</p>';
        }

        if (families.length === 0) {
            box.innerHTML = '<p class="hint">No baked family images yet. Add recipes with 1–10 GB models, then press "Rebuild" to bake them.</p>';
            // HONEST MESSAGE (2026-09-22, seen live): this used to always say
            // "base image present" even when the base image was MISSING, which
            // made the user believe the pre-built image was available when it
            // was not. Only claim it when base.image actually exists.
            log(base && base.image
                ? "[Dashboard] Baked image: enabled, base image present, no family image(s) built yet."
                : "[Dashboard] Baked image: enabled, but NO base image is built — pods will do a full ComfyUI bootstrap. Press Rebuild to build it.");
            return;
        }
        for (const fam of families) {
            const row = document.createElement("div");
            row.className = "recipe-model-row";
            row.style.gridTemplateColumns = "minmax(140px, 1fr) auto auto";
            const built = fam.built_at ? new Date(fam.built_at * 1000).toLocaleString() : "never";
            const staleBadge = fam.stale
                ? '<span class="badge badge-warn" title="A new 1-10 GB model appeared since this image was built">STALE</span>'
                : '<span class="badge badge-ok" title="This image matches the library">OK</span>';
            row.innerHTML = `
                <span class="model-name" title="${escapeHtml(fam.image || "")}">${escapeHtml(fam.name)}</span>
                <span class="hint" style="font-size: 0.8em;">${fam.baked_models} baked · ${escapeHtml(built)}</span>
                ${staleBadge}
            `;
            box.appendChild(row);
        }
        log(`[Dashboard] Baked images: base ${base && base.image ? "OK" : "missing"}, ${families.length} family image(s) loaded.`);
    } catch (err) {
        log(`[Dashboard] Could not load baked images: ${err?.message || err}`, "err");
        const box = $("baked-image-list");
        if (box) box.innerHTML = '<p class="hint">Could not load baked-image status.</p>';
    }
}

async function rebuildImage() {
    const btn = $("btn-rebuild-image");
    btn.disabled = true;
    btn.textContent = "Rebuilding…";
    try {
        const res = await api("/api/image/rebuild", { method: "POST" });
        if (res && res.started) {
            toast("Image rebuild started in the background.", "success");
            log(`[Dashboard] Image rebuild started: ${res.message || ""}`);
        } else {
            toast(res?.message || "No stale images to rebuild.", "success");
            log(`[Dashboard] Image rebuild: ${res?.message || "nothing stale"}`);
        }
        // Refresh after a short delay so the user sees the new state.
        setTimeout(refreshBakedImages, 3000);
    } catch (err) {
        toast(`Image rebuild failed: ${err?.message || err}`, "error");
        log(`[Dashboard] Image rebuild failed: ${err?.message || err}`, "err");
    } finally {
        btn.disabled = false;
        btn.textContent = "↻ Rebuild";
    }
}

/* ---------------- Custom Nodes Registry UI ---------------- */

async function refreshCustomNodes() {
    try {
        const res = await api("/api/custom-nodes/registry");
        const registry = res.registry || {};
        const box = $("custom-nodes-list");
        box.innerHTML = "";
        const entries = Object.entries(registry).sort((a, b) => a[0].localeCompare(b[0]));
        if (entries.length === 0) {
            box.innerHTML = '<p class="hint">No custom node packs registered yet. Add one below.</p>';
            return;
        }
        for (const [pack, url] of entries) {
            const row = document.createElement("div");
            row.className = "recipe-model-row custom-node-row";
            row.innerHTML = `
                <span class="model-name" title="${escapeHtml(pack)}">${escapeHtml(pack)}</span>
                <input class="input model-url" value="${escapeHtml(url)}" title="${escapeHtml(url)}" aria-label="Git address for ${escapeHtml(pack)}" readonly>
                <button class="btn btn-ghost btn-small" title="Remove this pack from the registry">✕</button>
            `;
            row.querySelector("button").addEventListener("click", async () => {
                if (!(await askUser({ title: `Remove "${pack}" from the custom node registry?`, text: "This removes it from the list shown here. The saved entry stays.", confirmLabel: "Remove", danger: true }))) return;
                try {
                    // We don't have a DELETE endpoint, but we can add with empty URL to effectively remove
                    // Actually, let's just remove from the local display and the user can re-add
                    // For now, we'll just remove from the UI and the backend registry will keep it
                    // A proper DELETE endpoint would be better but this works for now
                    // The list may have redrawn while the box was open: remove the row shown now.
                    const shown = [...box.children].find((r) => r.querySelector(".model-name")?.title === pack);
                    if (shown) shown.remove();
                    log(`[Dashboard] Removed "${pack}" from registry display (backend entry persists until proper DELETE endpoint).`);
                    toast(`Removed "${pack}" from display.`, "success");
                } catch (err) {
                    toast(`Remove failed: ${err?.message || err}`, "error");
                }
            });
            box.appendChild(row);
        }
        log(`[Dashboard] Custom nodes registry: ${entries.length} pack(s) loaded.`);
    } catch (err) {
        log(`[Dashboard] Could not load custom nodes registry: ${err?.message || err}`, "err");
    }
}

/* ---------------- Active Listeners (reactive agent) ---------------- */

async function refreshListeners() {
    try {
        const res = await api("/api/listeners");
        const listeners = Array.isArray(res.listeners) ? res.listeners : [];
        const box = $("listeners-list");
        box.innerHTML = "";
        $("listeners-hint").hidden = listeners.length > 0;
        for (const l of listeners) {
            const row = document.createElement("div");
            row.className = "recipe-model-row";
            row.style.gridTemplateColumns = "minmax(140px, 1fr) auto auto";
            const cond = l.condition || {};
            const eventLabel = cond.event || "?";
            const params = (cond.params && Object.keys(cond.params).length)
                ? ` · ${Object.entries(cond.params).map(([k, v]) => `${k}=${v}`).join(", ")}`
                : "";
            const name = document.createElement("span");
            name.className = "model-name";
            name.title = l.response || "";
            name.textContent = `when ${eventLabel}${params}`;
            const toggle = document.createElement("button");
            toggle.className = "btn btn-ghost btn-small";
            toggle.textContent = l.enabled ? "On" : "Off";
            toggle.title = l.enabled ? "Disable this listener" : "Enable this listener";
            toggle.addEventListener("click", async () => {
                try {
                    await api(`/api/listeners/${encodeURIComponent(l.id)}/toggle`, {
                        method: "POST",
                        body: JSON.stringify({ enabled: !l.enabled }),
                    });
                    refreshListeners();
                } catch (err) {
                    toast(`Toggle failed: ${err?.message || err}`, "error");
                }
            });
            const del = document.createElement("button");
            del.className = "btn btn-ghost btn-small";
            del.textContent = "✕";
            del.title = "Remove this listener";
            del.addEventListener("click", async () => {
                if (!(await askUser({ title: `Remove this listener (when ${eventLabel})?`, confirmLabel: "Remove", danger: true }))) return;
                try {
                    await api(`/api/listeners/${encodeURIComponent(l.id)}`, { method: "DELETE" });
                    refreshListeners();
                } catch (err) {
                    toast(`Remove failed: ${err?.message || err}`, "error");
                }
            });
            row.appendChild(name);
            row.appendChild(toggle);
            row.appendChild(del);
            box.appendChild(row);
        }
        log(`[Dashboard] Active listeners: ${listeners.length} shown.`);
    } catch (err) {
        log(`[Dashboard] Could not load listeners: ${err?.message || err}`, "err");
    }
}

async function addCustomNode() {
    const packInput = $("custom-node-pack-input");
    const urlInput = $("custom-node-url-input");
    const pack = packInput.value.trim();
    const url = urlInput.value.trim();
    if (!pack || !url) {
        toast("Enter both a pack name and a git URL.", "error");
        return;
    }
    if (!/^https?:\/\//i.test(url)) {
        toast("The URL must start with http:// or https://", "error");
        return;
    }
    try {
        const res = await api("/api/custom-nodes/registry", {
            method: "POST",
            body: JSON.stringify({ pack, url }),
        });
        if (res.ok) {
            packInput.value = "";
            urlInput.value = "";
            toast(`Added "${pack}" to the registry.`, "success");
            log(`[Dashboard] Added custom node pack: ${pack} -> ${url}`);
            await refreshCustomNodes();
        } else {
            toast(`Add failed: ${res.error || "unknown error"}`, "error");
        }
    } catch (err) {
        toast(`Add failed: ${err?.message || err}`, "error");
        log(`[Dashboard] Custom node add failed: ${err?.message || err}`, "err");
    }
}

    // UI SHELL (UI overhaul 2026-09-26): wire the rail, views, drawers,
    // diagnostics window, notification center, quick chips, and Ctrl+K palette.
    initShell();
    connectProgressWs();
    await pollStatus();
    setInterval(() => { if (!document.hidden) pollStatus(); }, 5000);
    await refreshBalance();
    setInterval(() => { if (!document.hidden) refreshBalance(); }, 30000);
    // STRAY-POD SCANNER (user mandate 2026-09-24, Mods_to_make.md line 19):
    // poll the account pod list on the same cadence as the balance so a stray
    // pod appears on the homepage within ~30 s of starting.
    await refreshStrayPods();
    setInterval(() => { if (!document.hidden) refreshStrayPods(); }, 30000);
    if (!window.__appVisibilityWired) {
        window.__appVisibilityWired = true;
        document.documentElement.classList.toggle("app-hidden", document.hidden);
        document.addEventListener("visibilitychange", () => {
            document.documentElement.classList.toggle("app-hidden", document.hidden);
            if (!document.hidden) {
                try { if (typeof pollStatus === "function") pollStatus(); } catch (_) {}
                try { if (typeof refreshBalance === "function") refreshBalance(); } catch (_) {}
                try { if (typeof refreshStrayPods === "function") refreshStrayPods(); } catch (_) {}
            }
        });
    }
    // Pre-load the gallery only when the app did NOT start on the gallery view
    // (switchView already refreshes it when the gallery is the initial view, so
    // this avoids a duplicate full-library scan at startup).
    if (!viewActive("gallery")) await refreshGallery();
    wireRecipeImport();
    await refreshRecipes();
    await refreshCustomNodes();
    await refreshBakedImages();
    // BAKED-IMAGE TOGGLE (user mandate 2026-09-01): the toggle is SESSION-ONLY
    // and NEVER persisted. It always defaults to OFF on every app start — even
    // if the user toggles it ON, closing and reopening resets it to OFF. The
    // HTML default (no `checked` attribute) is the single source of truth.
    await refreshListeners();
    $("btn-refresh-listeners").addEventListener("click", refreshListeners);
    log("Dashboard ready.", "ok");
}

/* ============================================================
   REPORTS PANEL (2026-11-24, user request)
   Files a bug/feature report into the app data store's Reports_to_make.md
   (with optional attached screenshots) and lists every report already filed.
   The backend (backend/reports_store.py) owns every disk write; this module
   only gathers the form values, uploads screenshots, and renders what it reads
   back. See reference/rules/02-reports.md for the AI's reporting workflow.
   ============================================================ */
const REPORT_TAGS = ["Bug", "New Feature", "Question", "UI/Visual", "Brainstorm", "Refine"];
const REPORT_PRIORITIES = ["Low", "Medium", "High"];
const REPORT_STATUS_OPTIONS = ["OPEN", "PENDING VERIFICATION", "FIXED", "Verified Failure", "TRACKING", "Suspended"];
const REPORT_STATUS_FILTERS = [
    { key: "", label: "All" },
    { key: "open", label: "Open" },
    { key: "pending", label: "Pending" },
    { key: "fixed", label: "Fixed" },
    { key: "tracking", label: "Tracking" },
    { key: "verified-failure", label: "Failure" },
    { key: "suspended", label: "Suspended" },
];
const REPORT_MAX_SHOTS = 8;
const REPORT_MAX_SIDE = 1800;

const reportsState = {
    reports: [],
    file: "",
    attachments: [],
    tags: [],
    priority: "",
    editing: null,
    filterStatus: "",
    search: "",
    ready: false,
};

function reportEsc(s) {
    return String(s == null ? "" : s)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
}

function reportStatusKey(raw) {
    const u = String(raw == null ? "" : raw).trim().toUpperCase();
    if (!u) return "open";
    if (u === "FIXED") return "fixed";
    if (u.indexOf("TRACKING") === 0) return "tracking";
    if (u.indexOf("VERIFIED") === 0) return "verified-failure";
    if (u.indexOf("SUSPENDED") === 0) return "suspended";
    if (u.indexOf("PENDING") === 0) return "pending";
    if (u === "OPEN") return "open";
    return "other";
}

function reportCanonicalStatus(raw) {
    const key = reportStatusKey(raw);
    const map = {
        open: "OPEN",
        pending: "PENDING VERIFICATION",
        fixed: "FIXED",
        "verified-failure": "Verified Failure",
        tracking: "TRACKING",
        suspended: "Suspended",
    };
    return map[key] || String(raw || "OPEN").trim() || "OPEN";
}

function reportFormStatus(message, kind) {
    const el = $("report-form-status");
    if (!el) return;
    el.textContent = message || "";
    el.className = "reports-status-text" + (kind ? ` ${kind}` : "");
}

function renderReportBubbles() {
    const tagBox = $("report-tags");
    if (tagBox) {
        tagBox.innerHTML = REPORT_TAGS.map((tag) =>
            `<button class="report-bubble${reportsState.tags.includes(tag) ? " on" : ""}" type="button" data-tag="${reportEsc(tag)}" aria-pressed="${reportsState.tags.includes(tag) ? "true" : "false"}">${reportEsc(tag)}</button>`
        ).join("");
    }
    const prioBox = $("report-priority");
    if (prioBox) {
        prioBox.innerHTML = REPORT_PRIORITIES.map((p) => {
            const on = reportsState.priority === p;
            return `<button class="report-bubble prio-${p.toLowerCase()}${on ? " on" : ""}" type="button" data-prio="${reportEsc(p)}" aria-pressed="${on ? "true" : "false"}">${reportEsc(p)}</button>`;
        }).join("");
    }
}

function renderReportFilters() {
    const box = $("report-status-filters");
    if (!box) return;
    box.innerHTML = REPORT_STATUS_FILTERS.map((f) => {
        const on = reportsState.filterStatus === f.key;
        return `<button class="report-filter-chip${on ? " on" : ""}" type="button" data-status-filter="${reportEsc(f.key)}" aria-pressed="${on ? "true" : "false"}">${reportEsc(f.label)}</button>`;
    }).join("");
}

function renderReportAttachments() {
    const box = $("report-attachments");
    if (!box) return;
    box.innerHTML = reportsState.attachments.map((a, i) =>
        `<div class="report-shot-thumb">
            <img src="${reportEsc(a.url)}" alt="Attached screenshot">
            <button class="report-shot-remove" type="button" data-remove-shot="${i}" title="Remove this screenshot from the report">&times;</button>
        </div>`
    ).join("");
}

function setReportEditMode(on) {
    const titleEl = $("report-form-title");
    if (titleEl) titleEl.textContent = on ? "Edit report" : "File a report";
    const submit = $("report-submit");
    if (submit) submit.textContent = on ? "Save changes" : "Submit report";
    const cancel = $("report-cancel-edit");
    if (cancel) { cancel.hidden = !on; cancel.style.display = on ? "" : "none"; }
    const wrap = $("report-edit-status-wrap");
    if (wrap) { wrap.hidden = !on; wrap.style.display = on ? "" : "none"; }
}

function setReportStatusSelect(raw) {
    const sel = $("report-edit-status");
    if (!sel) return;
    const canonical = reportCanonicalStatus(raw);
    const has = Array.from(sel.options).some((o) => o.value === canonical);
    if (!has) {
        const opt = document.createElement("option");
        opt.value = canonical;
        opt.textContent = canonical;
        sel.appendChild(opt);
    }
    Array.from(sel.options).forEach((o) => {
        if (!REPORT_STATUS_OPTIONS.includes(o.value) && o.value !== canonical) o.remove();
    });
    sel.value = canonical;
}

async function refreshReports(showToast) {
    try {
        const res = await api("/api/reports");
        reportsState.reports = Array.isArray(res && res.reports) ? res.reports : [];
        reportsState.file = (res && res.file) || "";
        renderReportList();
        const note = $("report-store-note");
        if (note) note.textContent = reportsState.file ? `Saved to ${reportsState.file}` : "";
        if (showToast) toast("Reports refreshed.", "ok");
        log(`[Reports] Loaded ${reportsState.reports.length} report(s) from ${reportsState.file || "the reports file"}.`);
    } catch (err) {
        const message = err?.message || String(err);
        log(`[Reports] Could not load the reports: ${message}`, "err");
        if (showToast) toast(`Could not load reports: ${message}`, "error");
        reportsState.reports = [];
        renderReportList();
        const note = $("report-store-note");
        if (note) note.textContent = `Could not read the reports file: ${message}`;
    }
}

function reportItemHtml(r) {
    const key = reportStatusKey(r.status);
    const title = r.titleText || r.stamp || "(untitled report)";
    const metaParts = [
        r.stamp,
        r.priority,
        (r.tags || []).join(", "),
        (r.screenshots && r.screenshots.length)
            ? `${r.screenshots.length} screenshot${r.screenshots.length === 1 ? "" : "s"}`
            : "",
    ].filter(Boolean).map(reportEsc);
    const meta = metaParts.join(" &middot; ");
    const shots = (r.screenshots || []).map((rel) => {
        const file = String(rel).replace(/^reports\//, "");
        const url = `/reports/${encodeURIComponent(file)}`;
        return `<a href="${reportEsc(url)}" target="_blank" rel="noopener" title="Open this screenshot"><img src="${reportEsc(url)}" alt="Screenshot attached to this report" loading="lazy"></a>`;
    }).join("");
    const body = r.text ? `<div class="report-item-text">${reportEsc(r.text)}</div>` : "";
    return `<article class="report-item" data-heading="${reportEsc(r.heading)}">
        <button class="report-item-head" type="button" data-action="toggle" aria-expanded="false" title="Open or close this report">
            <span class="report-status-chip st-${key}">${reportEsc(r.status || "OPEN")}</span>
            <span class="report-item-main">
                <span class="report-item-title" title="${reportEsc(title)}">${reportEsc(title)}</span>
                <span class="report-item-meta">${meta}</span>
            </span>
            <span class="report-item-caret">&#9660;</span>
        </button>
        <div class="report-item-body">
            ${body}
            ${shots ? `<div class="report-item-shots">${shots}</div>` : ""}
            <div class="report-item-actions">
                <button class="btn btn-ghost btn-small" type="button" data-action="edit">Edit</button>
                <button class="btn btn-danger btn-small" type="button" data-action="delete">Delete</button>
            </div>
        </div>
    </article>`;
}

function renderReportList() {
    const listEl = $("report-list");
    if (!listEl) return;
    const all = Array.isArray(reportsState.reports) ? reportsState.reports : [];
    const q = String(reportsState.search || "").trim().toLowerCase();
    const shown = all.filter((r) => {
        if (reportsState.filterStatus && reportStatusKey(r.status) !== reportsState.filterStatus) return false;
        if (!q) return true;
        const hay = [
            r.title, r.titleText, r.text, r.status, r.priority,
            (r.tags || []).join(" "), r.stamp, r.heading,
        ].join(" ").toLowerCase();
        return hay.indexOf(q) >= 0;
    });
    const countEl = $("reports-count");
    if (countEl) countEl.textContent = (reportsState.filterStatus || q) ? `${shown.length} / ${all.length}` : String(all.length);
    if (!shown.length) {
        listEl.innerHTML = `<div class="reports-empty">${all.length
            ? "No reports match the current search or filter."
            : "No reports filed yet. The first one you submit appears here."}</div>`;
        return;
    }
    listEl.innerHTML = shown.map(reportItemHtml).join("");
}

function beginEditReport(heading) {
    const r = reportsState.reports.find((x) => x.heading === heading);
    if (!r) return;
    reportsState.editing = heading;
    reportsState.tags = (r.tags || []).slice();
    reportsState.priority = r.priority || "";
    reportsState.attachments = (r.screenshots || []).map((rel) => {
        const file = String(rel).replace(/^reports\//, "");
        return { relPath: rel, url: `/reports/${encodeURIComponent(file)}` };
    });
    const titleEl = $("report-title");
    if (titleEl) titleEl.value = r.titleText || "";
    const textEl = $("report-text");
    if (textEl) textEl.value = r.text || "";
    const trackEl = $("report-track-after-fix");
    if (trackEl) trackEl.checked = !!r.trackAfterFix;
    renderReportBubbles();
    renderReportAttachments();
    setReportStatusSelect(r.status);
    setReportEditMode(true);
    reportFormStatus("");
    const card = $("reports-form-card");
    if (card && card.scrollIntoView) card.scrollIntoView({ behavior: "smooth", block: "start" });
    log(`[Reports] Editing the report "${heading}".`);
}

async function deleteReportItem(heading) {
    if (!heading) return;
    if (!(await askUser({ title: `Delete "${heading}" from the reports file?`, confirmLabel: "Delete", danger: true }))) return;
    try {
        await api("/api/reports/delete", { method: "POST", body: JSON.stringify({ heading }) });
        toast("Report deleted.", "ok");
        log(`[Reports] Deleted the report "${heading}".`);
        if (reportsState.editing === heading) resetReportForm(false);
        await refreshReports(false);
    } catch (err) {
        const message = err?.message || String(err);
        toast(`Could not delete: ${message}`, "error");
        log(`[Reports] Delete failed: ${message}`, "err");
    }
}

function resetReportForm(notify) {
    reportsState.editing = null;
    reportsState.attachments = [];
    reportsState.tags = [];
    reportsState.priority = "";
    const titleEl = $("report-title");
    if (titleEl) titleEl.value = "";
    const textEl = $("report-text");
    if (textEl) textEl.value = "";
    const trackEl = $("report-track-after-fix");
    if (trackEl) trackEl.checked = false;
    renderReportBubbles();
    renderReportAttachments();
    setReportEditMode(false);
    reportFormStatus("");
    if (notify) log("[Reports] Edit cancelled; the form is back to a new report.");
}

function reportPrepareImage(file) {
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onerror = () => reject(new Error("the file could not be read"));
        reader.onload = () => {
            const img = new Image();
            img.onerror = () => reject(new Error("the file is not a readable image"));
            img.onload = () => {
                const w0 = img.naturalWidth || img.width || 1;
                const h0 = img.naturalHeight || img.height || 1;
                const scale = Math.min(1, REPORT_MAX_SIDE / Math.max(w0, h0));
                const w = Math.max(1, Math.round(w0 * scale));
                const h = Math.max(1, Math.round(h0 * scale));
                const canvas = document.createElement("canvas");
                canvas.width = w;
                canvas.height = h;
                const ctx = canvas.getContext("2d");
                if (!ctx) { reject(new Error("this window cannot prepare the image")); return; }
                ctx.drawImage(img, 0, 0, w, h);
                const keepPng = file.type === "image/png" && file.size <= 3 * 1024 * 1024;
                const mime = keepPng ? "image/png" : "image/jpeg";
                let dataUrl = "";
                try { dataUrl = canvas.toDataURL(mime, 0.9); } catch (e) { reject(e); return; }
                const comma = dataUrl.indexOf(",");
                resolve({ filename: file.name || "screenshot", mime, data: comma >= 0 ? dataUrl.slice(comma + 1) : "" });
            };
            img.src = String(reader.result || "");
        };
        reader.readAsDataURL(file);
    });
}

async function attachReportFiles(fileList) {
    const files = Array.from(fileList || []).filter((f) => /^image\//.test(f.type));
    if (!files.length) {
        reportFormStatus("Only image files can be attached.", "err");
        return;
    }
    for (const file of files) {
        if (reportsState.attachments.length >= REPORT_MAX_SHOTS) {
            reportFormStatus(`Up to ${REPORT_MAX_SHOTS} screenshots per report.`, "err");
            break;
        }
        reportFormStatus(`Preparing ${file.name}...`);
        try {
            const prepared = await reportPrepareImage(file);
            const res = await api("/api/reports/screenshot", { method: "POST", body: JSON.stringify(prepared) });
            reportsState.attachments.push({ relPath: res.relPath, url: res.url });
            renderReportAttachments();
            reportFormStatus(`Attached ${file.name} (${reportsState.attachments.length} attached).`, "ok");
            log(`[Reports] Attached a screenshot: ${res.relPath}.`);
        } catch (err) {
            const message = err?.message || String(err);
            reportFormStatus(`Could not attach ${file.name}: ${message}`, "err");
            log(`[Reports] Screenshot attach failed: ${message}`, "err");
        }
    }
}

function reportHandlePaste(e) {
    const items = (e.clipboardData && e.clipboardData.items) || [];
    const files = [];
    for (const it of items) {
        if (it.kind === "file") {
            const f = it.getAsFile();
            if (f) files.push(f);
        }
    }
    if (!files.length) return;
    e.preventDefault();
    attachReportFiles(files);
}

function reportHandleDragOver(e) {
    const types = (e.dataTransfer && Array.from(e.dataTransfer.types || [])) || [];
    if (!types.includes("Files")) return;
    e.preventDefault();
    const card = $("reports-form-card");
    if (card) card.classList.add("dragover");
}

function reportClearDropHint() {
    const card = $("reports-form-card");
    if (card) card.classList.remove("dragover");
}

function reportHandleDrop(e) {
    reportClearDropHint();
    const files = (e.dataTransfer && e.dataTransfer.files) || [];
    if (!files.length) return;
    e.preventDefault();
    attachReportFiles(files);
}

function reportHandleListClick(e) {
    const btn = e.target && e.target.closest ? e.target.closest("[data-action]") : null;
    if (!btn) return;
    const item = btn.closest(".report-item");
    const heading = item ? (item.dataset.heading || "") : "";
    const action = btn.dataset.action;
    if (action === "toggle") {
        const open = item.classList.toggle("open");
        btn.setAttribute("aria-expanded", open ? "true" : "false");
        return;
    }
    if (action === "edit") { beginEditReport(heading); return; }
    if (action === "delete") { deleteReportItem(heading); }
}

async function submitReport() {
    const titleEl = $("report-title");
    const textEl = $("report-text");
    const title = (titleEl && titleEl.value || "").trim();
    const text = (textEl && textEl.value || "").trim();
    if (!title && !text) {
        reportFormStatus("Write what happened (or at least a title) before submitting.", "err");
        if (textEl) textEl.focus();
        return;
    }
    const trackEl = $("report-track-after-fix");
    const payload = {
        title,
        text,
        tags: reportsState.tags.slice(),
        priority: reportsState.priority || "",
        trackAfterFix: !!(trackEl && trackEl.checked),
        screenshots: reportsState.attachments.map((a) => a.relPath),
    };
    const editingHeading = reportsState.editing;
    if (editingHeading) {
        payload.heading = editingHeading;
        const statusEl = $("report-edit-status");
        if (statusEl && statusEl.value) payload.status = statusEl.value;
    }
    const btn = $("report-submit");
    if (btn) btn.disabled = true;
    reportFormStatus(editingHeading ? "Saving..." : "Filing...");
    try {
        if (editingHeading) {
            await api("/api/reports/update", { method: "POST", body: JSON.stringify(payload) });
            toast("Report updated.", "ok");
            log(`[Reports] Updated the report "${editingHeading}".`);
        } else {
            await api("/api/reports", { method: "POST", body: JSON.stringify(payload) });
            toast("Report filed - the AI will pick it up in a later chat.", "ok");
            log("[Reports] Filed a new report.");
        }
        resetReportForm(false);
        await refreshReports(false);
        reportFormStatus(editingHeading ? "Saved. The report was updated." : "Filed. It is now in the list on the right.", "ok");
    } catch (err) {
        const message = err?.message || String(err);
        reportFormStatus(`Could not save: ${message}`, "err");
        log(`[Reports] Save failed: ${message}`, "err");
        toast(`Could not save the report: ${message}`, "error");
    } finally {
        if (btn) btn.disabled = false;
    }
}

function initReports() {
    if (reportsState.ready) return;
    const view = $("view-reports");
    if (!view) return;
    reportsState.ready = true;

    renderReportBubbles();
    renderReportFilters();
    renderReportAttachments();

    const statusSel = $("report-edit-status");
    if (statusSel) {
        statusSel.innerHTML = REPORT_STATUS_OPTIONS.map((v) => `<option value="${reportEsc(v)}">${reportEsc(v)}</option>`).join("");
    }

    const tagBox = $("report-tags");
    if (tagBox) tagBox.addEventListener("click", (e) => {
        const b = e.target && e.target.closest ? e.target.closest("[data-tag]") : null;
        if (!b) return;
        const tag = b.dataset.tag;
        const i = reportsState.tags.indexOf(tag);
        if (i >= 0) reportsState.tags.splice(i, 1);
        else reportsState.tags.push(tag);
        renderReportBubbles();
    });

    const prioBox = $("report-priority");
    if (prioBox) prioBox.addEventListener("click", (e) => {
        const b = e.target && e.target.closest ? e.target.closest("[data-prio]") : null;
        if (!b) return;
        reportsState.priority = reportsState.priority === b.dataset.prio ? "" : b.dataset.prio;
        renderReportBubbles();
    });

    const filterBox = $("report-status-filters");
    if (filterBox) filterBox.addEventListener("click", (e) => {
        const b = e.target && e.target.closest ? e.target.closest("[data-status-filter]") : null;
        if (!b) return;
        reportsState.filterStatus = b.dataset.statusFilter || "";
        renderReportFilters();
        renderReportList();
    });

    const searchEl = $("report-search");
    if (searchEl) searchEl.addEventListener("input", () => {
        reportsState.search = searchEl.value || "";
        renderReportList();
    });

    const refreshBtn = $("report-refresh");
    if (refreshBtn) refreshBtn.addEventListener("click", () => refreshReports(true));

    const submitBtn = $("report-submit");
    if (submitBtn) submitBtn.addEventListener("click", () => submitReport());

    const cancelBtn = $("report-cancel-edit");
    if (cancelBtn) cancelBtn.addEventListener("click", () => resetReportForm(true));

    const shotBtn = $("report-shot-btn");
    const fileInput = $("report-shot-file");
    if (shotBtn && fileInput) shotBtn.addEventListener("click", () => fileInput.click());
    if (fileInput) fileInput.addEventListener("change", () => {
        const files = Array.from(fileInput.files || []);
        fileInput.value = "";
        if (files.length) attachReportFiles(files);
    });

    const attBox = $("report-attachments");
    if (attBox) attBox.addEventListener("click", (e) => {
        const b = e.target && e.target.closest ? e.target.closest("[data-remove-shot]") : null;
        if (!b) return;
        const idx = Number(b.dataset.removeShot);
        if (Number.isInteger(idx) && idx >= 0 && idx < reportsState.attachments.length) {
            reportsState.attachments.splice(idx, 1);
            renderReportAttachments();
        }
    });

    view.addEventListener("paste", reportHandlePaste);
    view.addEventListener("dragover", reportHandleDragOver);
    view.addEventListener("dragleave", reportClearDropHint);
    view.addEventListener("drop", reportHandleDrop);

    const listEl = $("report-list");
    if (listEl) listEl.addEventListener("click", reportHandleListClick);

    log("[Reports] Reports panel ready.");
}

// PROMPT VIEWER (user request 2026-09-26): wire the modal's buttons once at
// startup (top-level, so it works regardless of which pane opened it).
initPromptViewer();
initGpuOrderWindow();

init();

/* AFTER HOURS shell (2026-12-17): top bar, command bar, tooltips, reveal / hide-images,
 * and the Classic-look switch. It only ADDS things around the existing app: every
 * button here calls the app's own buttons / functions, nothing is re-implemented.
 * Every handler is wrapped so a failure here can never break the old screens.
 * Logs go through the app's log() helper as "[Shell] ..." (-> "[Frontend] [Shell] ...").
 */
(function () {
    "use strict";
    if (window.AH) return;
    const html = document.documentElement;
    const $ = (id) => document.getElementById(id);
    const AH = (window.AH = { sources: [] });

    AH.isOn = () => html.classList.contains("ah");
    AH.log = function (msg, level) {
        try {
            if (typeof log === "function") log("[Shell] " + msg, level || "info");
            else console.log("[Shell] " + msg);
        } catch (e) { /* never break the app */ }
    };
    AH.addSource = (fn) => AH.sources.push(fn);
    AH.toast = function (msg, kind, opts) {
        try { if (typeof toast === "function") toast(msg, kind || "success", opts); } catch (e) { /* ignore */ }
    };
    function clean(s, n) { return String(s == null ? "" : s).replace(/\s+/g, " ").trim().slice(0, n || 80); }
    function isTyping(t) {
        try {
            if (!t || t.nodeType !== 1) return false;
            if (t.isContentEditable) return true;
            const tag = t.tagName;
            if (tag === "TEXTAREA" || tag === "SELECT") return true;
            if (tag === "INPUT") return !/^(checkbox|radio|range|button|submit|reset|file|image|color)$/i.test(t.type || "text");
        } catch (e) { /* ignore */ }
        return false;
    }
    function viewOfEl(el) { const v = el && el.closest && el.closest(".view"); return v ? v.dataset.view : ""; }
    function activeView() { const v = document.querySelector(".views .view.active"); return v ? v.dataset.view : ""; }

    const ICON = {
        search: '<svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/></svg>',
        moon: '<svg viewBox="0 0 24 24"><path d="M20 14.5A8.5 8.5 0 119.5 4a7 7 0 0010.5 10.5z"/></svg>',
        eye: '<svg viewBox="0 0 24 24"><path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="3"/></svg>',
        eyeoff: '<svg viewBox="0 0 24 24"><path d="M3 3l18 18"/><path d="M10.6 5.7A9.5 9.5 0 0112 5.5c6 0 9.5 6.5 9.5 6.5a16 16 0 01-3.2 3.9M6.5 7.3A16 16 0 002.5 12S6 18.5 12 18.5c1.4 0 2.7-.3 3.8-.8"/><path d="M9.9 9.9a3 3 0 004.2 4.2"/></svg>',
        gear: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 00.3 1.8l.1.1a2 2 0 11-2.8 2.8l-.1-.1a1.7 1.7 0 00-1.8-.3 1.7 1.7 0 00-1 1.5V21a2 2 0 11-4 0v-.1a1.7 1.7 0 00-1.1-1.5 1.7 1.7 0 00-1.8.3l-.1.1a2 2 0 11-2.8-2.8l.1-.1a1.7 1.7 0 00.3-1.8 1.7 1.7 0 00-1.5-1H3a2 2 0 110-4h.1a1.7 1.7 0 001.5-1.1 1.7 1.7 0 00-.3-1.8l-.1-.1a2 2 0 112.8-2.8l.1.1a1.7 1.7 0 001.8.3H9a1.7 1.7 0 001-1.5V3a2 2 0 114 0v.1a1.7 1.7 0 001 1.5 1.7 1.7 0 001.8-.3l.1-.1a2 2 0 112.8 2.8l-.1.1a1.7 1.7 0 00-.3 1.8V9a1.7 1.7 0 001.5 1H21a2 2 0 110 4h-.1a1.7 1.7 0 00-1.5 1z"/></svg>',
        flag: '<svg viewBox="0 0 24 24"><path d="M5 21V4"/><path d="M5 4h11l-2 4 2 4H5"/></svg>',
        ok: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M8 12.5l2.6 2.6L16 9.5"/></svg>',
        info: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 11v5"/><path d="M12 7.6v.2"/></svg>',
        bad: '<svg viewBox="0 0 24 24"><path d="M12 3.5l9.5 16.5h-19z"/><path d="M12 10v4.5"/><path d="M12 17.4v.2"/></svg>',
    };

    // ------------------------------------------------------------------ header
    const NAV = [["create", "Create"], ["gallery", "Gallery"], ["experiments", "Experiments"], ["spending", "Spending"], ["library", "Library"]];
    const NAV_TIP = { create: "Chat with the AI agent and make images", gallery: "Browse, search and organise your pictures", experiments: "Compare A/B runs and see the winners", spending: "Read-only GPU and AI cost totals", library: "Recipes, models, characters, GPUs and logs" };

    function buildHeader() {
        if ($("ah-header")) return;
        const h = document.createElement("header");
        h.id = "ah-header";
        h.setAttribute("aria-label", "App header");
        h.innerHTML =
            '<div class="ah-g ah-pillbar" id="ah-left">' +
            '<span id="ah-tab-ind" aria-hidden="true"></span>' +
            '<img id="ah-app-icon" src="/api/appearance/app-icon.png" alt="App icon">' +
            '<span class="ah-brand">Comfy</span>' +
            NAV.map((n) => `<button type="button" class="ah-b" id="ah-nav-${n[0]}" data-ah-view="${n[0]}" aria-label="Go to ${n[1]}" data-tip="${NAV_TIP[n[0]] || n[1]}">${n[1]}</button>`).join("") +
            "</div>" +
            `<button type="button" class="ah-g ah-b" id="ah-search" aria-label="Search or run anything" data-tip="Search or run anything · Alt Space">${ICON.search}<span class="ah-grow">Search or run anything</span><span class="ah-kbd">Alt Space</span></button>` +
            '<div class="ah-g ah-pillbar" id="ah-right">' +
            '<div class="ah-podinfo"><span class="ah-dot" id="ah-pod-dot"></span><span id="ah-pod-text">No pod</span></div>' +
            '<button type="button" class="ah-b ah-stop" id="ah-btn-stop" aria-label="Stop the pod" data-tip="Stop the pod now so nothing keeps billing" hidden>Stop</button>' +
            '<button type="button" class="ah-b ah-park" id="ah-btn-park" aria-label="Park the pod" data-tip="Stop the pod but keep its files so it can be woken faster later (small storage cost); parked pods are deleted after 60 min idle and when the app closes" hidden>Park</button>' +
            `<button type="button" class="ah-b ah-icon" id="ah-btn-reports" aria-label="Reports" data-tip="File or review reports">${ICON.flag}</button>` +
            `<button type="button" class="ah-b ah-icon" id="ah-btn-reveal" aria-label="Reveal the background" data-tip="Fade the app out to see the background · \`">${ICON.moon}</button>` +
            `<button type="button" class="ah-b ah-icon" id="ah-btn-hide" aria-label="Hide all images" data-tip="Hide every picture and the background · H">${ICON.eye}</button>` +
            `<button type="button" class="ah-b ah-icon" id="ah-btn-settings" aria-label="Settings" data-tip="Settings · Ctrl ,">${ICON.gear}</button>` +
            "</div>";
        document.body.insertBefore(h, document.body.firstChild);
        const bg = document.createElement("div");
        bg.id = "ah-bg";
        bg.setAttribute("aria-hidden", "true");
        document.body.insertBefore(bg, document.body.firstChild);

        h.querySelectorAll("[data-ah-view]").forEach((b) => b.addEventListener("click", () => goView(b.dataset.ahView)));
        $("ah-search").addEventListener("click", () => openCmd("the search pill"));
        $("ah-btn-reveal").addEventListener("click", () => setReveal(!html.classList.contains("ah-reveal"), "the header button"));
        $("ah-btn-hide").addEventListener("click", () => setHide(!html.classList.contains("ah-hide-img"), "the header button"));
        $("ah-btn-settings").addEventListener("click", () => openAppearance());
        $("ah-btn-stop").addEventListener("click", () => { AH.log("Stop pod pressed in the header: pressing the app's Terminate button."); clickId("btn-terminate"); });
        $("ah-btn-park").addEventListener("click", async () => {
            AH.log("Park pod pressed in the header: asking the app to park the pod (it is deleted instead if it cannot be parked).");
            const b = $("ah-btn-park");
            b.disabled = true;
            try {
                const r = await fetch("/api/pod/park", { method: "POST" });
                if (!r.ok) throw new Error("HTTP " + r.status);
                AH.log("Park request accepted.", "ok");
                AH.toast("Pod parked (or deleted if it could not be parked) - billing stopped.", "success");
            } catch (err) {
                AH.log("Park failed: " + (err && err.message || err) + " - CHECK THE RUNPOD CONSOLE to make sure the pod is stopped!", "error");
                AH.toast("Park failed: " + (err && err.message || err), "error");
            }
            b.disabled = false;
        });
        $("ah-btn-reports").addEventListener("click", () => { AH.log("Reports pressed in the header."); openReports("the header button"); });

        // layers that only exist for Reveal mode
        const catcher = document.createElement("div");
        catcher.id = "ah-reveal-catch";
        catcher.setAttribute("aria-label", "Return to the app");
        catcher.addEventListener("click", () => setReveal(false, "a click"));
        document.body.appendChild(catcher);
        const hint = document.createElement("div");
        hint.id = "ah-reveal-hint";
        hint.textContent = "Click anywhere or press ` to come back";
        document.body.appendChild(hint);
        // command bar
        const cmd = document.createElement("div");
        cmd.id = "ah-cmd";
        cmd.hidden = true;
        cmd.innerHTML =
            '<button type="button" id="ah-cmd-back" aria-label="Close the command bar"></button>' +
            '<div id="ah-cmd-dialog" role="dialog" aria-label="Command bar">' +
            `<label id="ah-cmd-field">${ICON.search}<input id="ah-cmd-input" aria-label="Type a command" placeholder="Go somewhere, do something, change a setting\u2026" autocomplete="off" spellcheck="false"><span class="ah-kbd">Esc</span></label>` +
            '<div id="ah-cmd-list" role="listbox" aria-label="Commands"></div></div>';
        document.body.appendChild(cmd);
        $("ah-cmd-back").addEventListener("click", () => closeCmd("the backdrop"));
        const input = $("ah-cmd-input");
        input.addEventListener("input", () => renderCmd(input.value));
        input.addEventListener("keydown", onCmdKey);
        // tooltip element
        const tip = document.createElement("div");
        tip.id = "ah-tip";
        tip.setAttribute("role", "tooltip");
        document.body.appendChild(tip);
    }

    let prevView = "chat";
    function openReports(by) {
        try { (typeof AH.goView === "function" ? AH.goView : goView)("reports"); }
        catch (e) { AH.log("Could not open Reports: " + (e && e.message || e), "warn"); }
    }
    AH.openReports = openReports;
    function clickId(id) { const b = $(id); if (b && !b.disabled) b.click(); }
    function goView(v) {
        try {
            if (AH.isOn() && typeof AH.openPage === "function") {
                const map = { chat: "create", create: "create", gallery: "gallery", experiments: "experiments", spending: "spending", library: "library", settings: "settings" };
                if (map[v]) { AH.openPage(map[v]); syncNav(); return; }
            }
            const target = v === "create" ? "chat" : v;
            const rb = $("rail-" + target);
            if (rb) rb.click();
            else if (typeof switchView === "function") switchView(target);
        } catch (e) { AH.log("Could not switch view: " + (e && e.message || e), "warn"); }
    }
    function openAppearance() {
        if (AH.isOn() && typeof AH.openPage === "function") {
            AH.openPage("settings");
            syncNav();
            AH.log("Opened Settings (After Hours Mood & appearance page).");
            return;
        }
        goView("system");
        setTimeout(() => {
            const card = $("ah-appearance-card");
            const view = $("view-system");
            if (card && view) view.scrollTo({ top: 0, behavior: "smooth" });
        }, 60);
        AH.log("Opened Settings (System view, Appearance card at the top).");
    }
    AH.openAppearance = openAppearance;
    AH.goView = goView;

    // ---- page transitions (horizontal strip, see ah.css) -------------------------------
    const RANK = { chat: 0, gallery: 1, experiments: 2, "ah-experiments": 2, spending: 3, "ah-spending": 3, library: 4, "ah-library": 4, characters: 4, system: 4, reports: 5, settings: 6, "ah-settings": 6 };
    let lastViewEl = null, transTimer = 0;
    function trackTransition() {
        try {
            const cur = document.querySelector(".views .view.active");
            if (!cur || cur === lastViewEl) return;
            const old = lastViewEl; lastViewEl = cur;
            if (!old || !AH.isOn()) return;
            const reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
            document.querySelectorAll(".views .view.ah-entering, .views .view.ah-leaving").forEach((v) => v.classList.remove("ah-entering", "ah-leaving", "ah-enter-r", "ah-enter-l", "ah-leave-r", "ah-leave-l"));
            if (reduced) return;
            const ra = RANK[old.dataset.view], rb = RANK[cur.dataset.view];
            const dir = (rb == null ? 4 : rb) >= (ra == null ? 4 : ra) ? "r" : "l";
            cur.classList.add("ah-entering", "ah-enter-" + dir);
            old.classList.add("ah-leaving", "ah-leave-" + dir);
            clearTimeout(transTimer);
            transTimer = setTimeout(() => { cur.classList.remove("ah-entering", "ah-enter-r", "ah-enter-l"); old.classList.remove("ah-leaving", "ah-leave-r", "ah-leave-l"); }, 520);
            AH.log(`Page change ${old.dataset.view} -> ${cur.dataset.view}: slides ${dir === "r" ? "left" : "right"} (strip transition).`);
        } catch (e) { /* never break navigation */ }
    }
    function moveIndicator() {
        const ind = $("ah-tab-ind"), left = $("ah-left");
        if (!ind || !left) return;
        const on = left.querySelector(".ah-b.on");
        if (!on) { ind.classList.remove("on"); return; }
        ind.style.width = on.offsetWidth + "px";
        ind.style.transform = `translateX(${on.offsetLeft}px)`;
        ind.classList.add("on");
    }
    window.addEventListener("resize", () => setTimeout(moveIndicator, 60));
    try { if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => setTimeout(moveIndicator, 30)); } catch (e) { /* ignore */ }

    function syncNav() {
        trackTransition();
        const raw = activeView();
        if (raw && raw !== "reports") prevView = raw;
        const mapped = raw === "chat" ? "create"
            : raw === "reports" ? "reports"
            : raw === "ah-library" || raw === "characters" || raw === "system" ? "library"
            : raw === "ah-experiments" ? "experiments"
            : raw === "ah-spending" ? "spending"
            : raw === "ah-settings" ? "settings"
            : raw;
        document.querySelectorAll("#ah-header [data-ah-view]").forEach((b) => b.classList.toggle("on", b.dataset.ahView === mapped));
        const sb = $("ah-btn-settings");
        if (sb) sb.classList.toggle("on", mapped === "settings");
        const rb = $("ah-btn-reports");
        if (rb) rb.classList.toggle("on", mapped === "reports");
        moveIndicator();
        setTimeout(() => ensureSettingsNav(/^(ah-)?settings$/.test(activeView())), 0);
        html.classList.toggle("ah-on-create", mapped === "create");
        syncPod();
    }

    const POD_TEXT = { offline: "No pod \u00b7 nothing billing", creating: "Starting a pod\u2026", starting: "Pod starting\u2026", running: "Pod running", terminating: "Stopping the pod\u2026", error: "Pod problem" };
    function syncPod() {
        try {
            const key = clean(($("status-text") || {}).textContent).toLowerCase();
            const pill = $("status-pill");
            const dot = $("ah-pod-dot");
            if (!dot) return;
            dot.className = "ah-dot" + (pill && pill.classList.contains("running") ? " run" : pill && pill.classList.contains("busy") ? " busy" : pill && pill.classList.contains("error") ? " err" : "");
            let text = POD_TEXT[key] || (key ? key : "No pod");
            const st = window.__lastPodStatus;
            // NO REPETITION (user request 2026-12-18): the GPU name lives on the Outputs pod card. The top bar
            // carries a short state plus the money spent; on the Create page (where the pod card is) CSS shows
            // only the dot and Stop.
            const cost = st && st.estimated_cost != null && Number(st.estimated_cost) > 0 ? ` \u00b7 $${Number(st.estimated_cost).toFixed(2)}` : "";
            if (key === "running" || key === "starting") text = (key === "running" ? "Pod running" : "Pod starting\u2026") + cost;
            const t = $("ah-pod-text");
            if (t.textContent !== text) t.textContent = text;
            const term = $("btn-terminate");
            const active = !!term && !term.disabled;
            $("ah-btn-stop").hidden = !active;
            $("ah-btn-park").hidden = !active;
        } catch (e) { /* ignore */ }
    }

    // ------------------------------------------------------- reveal / hide images
    function setReveal(on, by) {
        html.classList.toggle("ah-reveal", !!on);
        const b = $("ah-btn-reveal");
        if (b) b.classList.toggle("on", !!on);
        if (on) closeCmd("reveal");
        AH.log((on ? "Reveal mode ON (the whole UI faded out to show the background)" : "Reveal mode OFF (the UI is back)") + (by ? ` via ${by}` : "") + ".");
    }
    function setHide(on, by) {
        html.classList.toggle("ah-hide-img", !!on);
        const b = $("ah-btn-hide");
        if (b) { b.classList.toggle("on", !!on); b.setAttribute("aria-pressed", on ? "true" : "false"); b.innerHTML = on ? ICON.eyeoff : ICON.eye; }
        try { localStorage.setItem("ahHideImages", on ? "1" : "0"); } catch (e) { /* ignore */ }
        try {
            fetch("/api/appearance", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ hide_images: !!on }) }).catch(() => {});
        } catch (e) { /* ignore */ }
        try { window.dispatchEvent(new CustomEvent("ah-hide-images", { detail: { on: !!on } })); } catch (e) { /* ignore */ }
        AH.log((on ? "Hide images ON (every picture is blurred, background switched to a drawn preset)" : "Hide images OFF") + (by ? ` via ${by}` : "") + ".");
    }
    AH.setReveal = setReveal;
    AH.setHide = setHide;

    // ---------------------------------------------------------------- the look
    AH.setLook = function (on, by) {
        html.classList.toggle("ah", !!on);
        try { localStorage.setItem("ahLook", on ? "ah" : "classic"); } catch (e) { /* ignore */ }
        try {
            fetch("/api/appearance", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ look: on ? "ah" : "classic" }) }).catch(() => {});
        } catch (e) { /* ignore */ }
        if (on) stripTitles(document.body); else restoreTitles();
        if (!on) { html.classList.remove("ah-reveal"); }
        AH.log(`Look switched to ${on ? "After Hours (new look)" : "Classic (old look)"}${by ? ` via ${by}` : ""}.`);
        try { if (typeof syncGenPanelHome === "function") syncGenPanelHome(); } catch (e) { /* ignore */ }
        try { window.dispatchEvent(new CustomEvent("ah-look", { detail: { on: !!on } })); } catch (e) { /* ignore */ }
        try { window.dispatchEvent(new Event("resize")); } catch (e) { /* ignore */ }
    };

    // ---------------------------------------------------------------- tooltips
    function shorten(text) {
        let t = clean(text, 400);
        if (t.length <= 70) return t;
        const cut = t.split(/ \u2014 | - |\. |: |\(/)[0].trim();
        if (cut.length >= 12 && cut.length < t.length) return cut.length > 80 ? cut.slice(0, 77) + "\u2026" : cut;
        return t.length > 140 ? t.slice(0, 137) + "\u2026" : t;
    }
    function stripTitles(root) {
        try {
            (root || document).querySelectorAll("[title]").forEach((e) => takeTitle(e));
        } catch (e) { /* ignore */ }
    }
    function takeTitle(e) {
        const t = e.getAttribute("title");
        if (t == null) return;
        if (t) {
            e.setAttribute("data-ah-title", t);
            if (!e.hasAttribute("aria-label") && !e.hasAttribute("aria-labelledby")) { e.setAttribute("aria-label", clean(t, 120)); e.setAttribute("data-ah-aria", "1"); }
        }
        e.removeAttribute("title");
    }
    function restoreTitles() {
        try {
            document.querySelectorAll("[data-ah-title]").forEach((e) => {
                e.setAttribute("title", e.getAttribute("data-ah-title"));
                e.removeAttribute("data-ah-title");
                if (e.getAttribute("data-ah-aria")) { e.removeAttribute("aria-label"); e.removeAttribute("data-ah-aria"); }
            });
        } catch (e) { /* ignore */ }
    }
    let tipTimer = 0, tipFor = null;
    function hideTip() {
        clearTimeout(tipTimer); tipFor = null;
        const tip = $("ah-tip");
        if (tip) tip.classList.remove("show");
    }
    function showTip(target) {
        const tip = $("ah-tip");
        if (!tip || !target.isConnected) return;
        const raw = target.getAttribute("data-tip") || target.getAttribute("data-ah-title") || "";
        if (!raw) return;
        const text = target.hasAttribute("data-tip") ? clean(raw, 140) : shorten(raw);
        const parts = text.split(" \u00b7 ");
        tip.textContent = "";
        tip.appendChild(document.createTextNode(parts[0]));
        if (parts.length > 1) { const k = document.createElement("span"); k.className = "ah-tip-key"; k.textContent = parts.slice(1).join(" \u00b7 "); tip.appendChild(k); }
        tip.style.left = "0px"; tip.style.top = "0px";
        const r = target.getBoundingClientRect();
        const tw = tip.offsetWidth, th = tip.offsetHeight;
        let x = r.left + r.width / 2 - tw / 2;
        x = Math.max(8, Math.min(window.innerWidth - tw - 8, x));
        let y = r.top - th - 10;
        if (y < 8 || target.closest("#ah-header")) y = r.bottom + 10;
        tip.style.left = Math.round(x) + "px";
        tip.style.top = Math.round(y) + "px";
        tip.classList.add("show");
    }
    let lastPtr = "mouse";
    function onTipOver(e) {
        if (!AH.isOn() || lastPtr === "touch") return;
        const el = e.target && e.target.closest ? e.target.closest("[title],[data-ah-title],[data-tip]") : null;
        if (!el || el === tipFor) return;
        if (el.hasAttribute("title")) takeTitle(el);
        hideTip();
        tipFor = el;
        tipTimer = setTimeout(() => showTip(el), 280);
    }
    function onTipOut(e) {
        if (!tipFor) return;
        const to = e.relatedTarget;
        if (to && tipFor.contains && tipFor.contains(to)) return;
        hideTip();
    }

    // -------------------------------------------------------------- command bar
    let cmdRows = [], cmdSel = 0, cmdOpenedBy = "";
    function viewCommands() {
        const out = NAV.map((n, i) => ({ group: "Go to", label: n[1] === "System" ? "System (GPUs, launch settings, agent mode)" : n[1] === "Create" ? "Create (the AI agent)" : n[1], hint: "view", kw: "go open " + n[1], run: () => goView(n[0]) }));
        out.push({ group: "Go to", label: "Reports", hint: "view", kw: "reports report bug file feedback problem review", run: () => openReports("the command bar") });
        out.push({ group: "Go to", label: "Appearance settings (background, theme, look)", hint: "Ctrl ,", kw: "settings appearance background theme", run: openAppearance });
        return out;
    }
    function podCommands() {
        const out = [];
        const term = $("btn-terminate");
        if (term && !term.disabled) out.push({ group: "Pod", label: "Stop the pod now (Terminate)", hint: "pod", kw: "stop terminate kill pod", run: () => clickId("btn-terminate") });
        const st = $("btn-start");
        if (st && !st.disabled) out.push({ group: "Pod", label: "Launch a pod", hint: "pod", kw: "launch start pod", run: () => clickId("btn-start") });
        return out;
    }
    function lookCommands() {
        const on = AH.isOn();
        return [
            { group: "Look and layout", label: on ? "Switch to the Classic look" : "Switch to the After Hours look", hint: "look", kw: "classic old look new theme", run: () => AH.setLook(!on, "the command bar") },
            { group: "Look and layout", label: html.classList.contains("ah-reveal") ? "Bring the app back" : "Reveal the background", hint: "`", kw: "reveal hide ui background wallpaper", run: () => setReveal(!html.classList.contains("ah-reveal"), "the command bar") },
            { group: "Look and layout", label: html.classList.contains("ah-hide-img") ? "Show all images" : "Hide all images (blur)", hint: "H", kw: "hide blur images private", run: () => setHide(!html.classList.contains("ah-hide-img"), "the command bar") },
        ];
    }
    function hasLetters(s) { return /[A-Za-z]{3,}/.test(s); }
    function buttonCommands() {
        const out = [];
        const seen = new Set();
        document.querySelectorAll("button[id]").forEach((b) => {
            try {
                const id = b.id;
                if (/^(ah-|rail-|viewer-|assistant-close|palette)/.test(id)) return;
                if (b.disabled || b.hidden || b.closest("[hidden]") || b.closest("#ah-header,#ah-cmd,#ah-appearance-card")) return;
                let label = clean(b.textContent, 70);
                if (!hasLetters(label)) label = clean(b.getAttribute("data-ah-title") || b.getAttribute("title") || b.getAttribute("aria-label") || "", 70);
                label = label.replace(/^[^A-Za-z0-9]+/, "");
                if (!hasLetters(label)) return;
                const key = label.toLowerCase();
                if (seen.has(key)) return;
                seen.add(key);
                const v = viewOfEl(b);
                out.push({ group: "Actions", label, hint: v || "app", kw: id.replace(/[-_]/g, " "), run: () => { if (v && v !== activeView()) goView(v); setTimeout(() => b.click(), v && v !== activeView() ? 120 : 0); } });
            } catch (e) { /* ignore */ }
        });
        return out;
    }
    function toggleCommands() {
        const out = [];
        const seen = new Set();
        document.querySelectorAll('input[type="checkbox"][id]').forEach((c) => {
            try {
                if (/^ah-/.test(c.id) || c.closest("#ah-appearance-card,[hidden]")) return;
                const lab = c.id && document.querySelector(`label[for="${c.id}"]`) || c.closest("label");
                const label = clean(lab ? lab.textContent : "", 80);
                if (!hasLetters(label)) return;
                if (seen.has(label.toLowerCase())) return;
                seen.add(label.toLowerCase());
                out.push({ group: "Settings", label: "Switch: " + label, hint: c.checked ? "on" : "off", kw: c.id.replace(/[-_]/g, " ") + " toggle setting", run: () => { c.click(); AH.log(`Command bar flipped the setting "${label}" (now ${c.checked ? "on" : "off"}).`); } });
            } catch (e) { /* ignore */ }
        });
        return out;
    }
    function allCommands() {
        let all = [].concat(viewCommands(), podCommands(), lookCommands());
        for (const s of AH.sources) { try { all = all.concat(s() || []); } catch (e) { /* ignore */ } }
        all = all.concat(buttonCommands(), toggleCommands());
        return all;
    }
    function score(cmd, toks) {
        const text = (cmd.label + " " + (cmd.kw || "") + " " + cmd.group + " " + (cmd.hint || "")).toLowerCase();
        const label = cmd.label.toLowerCase();
        let total = 0;
        for (const t of toks) {
            const i = label.indexOf(t);
            if (i >= 0) { total += 200 - Math.min(i, 100) + (i === 0 || label[i - 1] === " " ? 40 : 0); continue; }
            if (text.indexOf(t) >= 0) { total += 90; continue; }
            // subsequence match on the label (fuzzy)
            let p = 0;
            for (let k = 0; k < label.length && p < t.length; k++) if (label[k] === t[p]) p++;
            if (p === t.length && t.length >= 2) { total += 30; continue; }
            return -1;
        }
        return total;
    }
    const DEFAULT_GROUPS = ["Go to", "Pod", "Look and layout"];
    function renderCmd(q) {
        const list = $("ah-cmd-list");
        if (!list) return;
        const toks = clean(q, 80).toLowerCase().split(" ").filter(Boolean);
        let rows = allCommands();
        if (!toks.length) {
            rows = rows.filter((r) => DEFAULT_GROUPS.concat(["Layout", "Background"]).includes(r.group) || /^(Look|Layout)/.test(r.group));
        } else {
            rows = rows.map((r) => ({ r, s: score(r, toks) })).filter((x) => x.s >= 0).sort((a, b) => b.s - a.s).slice(0, 40).map((x) => x.r);
        }
        const order = [];
        rows.forEach((r) => { if (!order.includes(r.group)) order.push(r.group); });
        cmdRows = [];
        order.forEach((g) => rows.filter((r) => r.group === g).forEach((r) => cmdRows.push(r)));
        cmdSel = 0;
        list.textContent = "";
        if (!cmdRows.length) {
            const d = document.createElement("div");
            d.className = "ah-cmd-empty";
            d.textContent = "Nothing matches that. Try a view name, a button name or a setting.";
            list.appendChild(d);
            return;
        }
        let last = "";
        cmdRows.forEach((r, i) => {
            if (r.group !== last) { const g = document.createElement("div"); g.className = "ah-cmd-group"; g.textContent = r.group; list.appendChild(g); last = r.group; }
            const b = document.createElement("button");
            b.type = "button";
            b.className = "ah-cmd-row" + (i === 0 ? " sel" : "");
            b.id = "ah-cmd-row-" + i;
            b.setAttribute("role", "option");
            b.setAttribute("aria-label", r.label);
            b.innerHTML = '<span class="ah-cmd-dotico"></span><span class="ah-cmd-label"></span><span class="ah-cmd-hint"></span>';
            b.querySelector(".ah-cmd-label").textContent = r.label;
            b.querySelector(".ah-cmd-hint").textContent = r.hint || "";
            b.addEventListener("mousemove", () => setCmdSel(i, false));
            b.addEventListener("click", () => runCmd(i));
            list.appendChild(b);
        });
        if (!toks.length) {
            const d = document.createElement("div");
            d.className = "ah-cmd-empty";
            d.textContent = "Type to search every button and setting in the app.";
            list.appendChild(d);
        }
    }
    function setCmdSel(i, scroll) {
        cmdSel = (i + cmdRows.length) % Math.max(1, cmdRows.length);
        document.querySelectorAll("#ah-cmd-list .ah-cmd-row").forEach((b, k) => b.classList.toggle("sel", k === cmdSel));
        if (scroll) { const b = $("ah-cmd-row-" + cmdSel); if (b) b.scrollIntoView({ block: "nearest" }); }
    }
    function onCmdKey(e) {
        if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeCmd("Esc"); }
        else if (e.key === "ArrowDown") { e.preventDefault(); setCmdSel(cmdSel + 1, true); }
        else if (e.key === "ArrowUp") { e.preventDefault(); setCmdSel(cmdSel - 1, true); }
        else if (e.key === "Enter") { e.preventDefault(); runCmd(cmdSel); }
    }
    function runCmd(i) {
        const r = cmdRows[i];
        if (!r) return;
        AH.log(`Command bar ran "${r.label}" (group ${r.group}).`);
        closeCmd("a command ran");
        try { r.run(); } catch (e) { AH.log(`Command "${r.label}" failed: ${e && e.message || e}`, "error"); }
    }
    function cmdIsOpen() { const c = $("ah-cmd"); return !!c && !c.hidden && !c.classList.contains("closing"); }
    function openCmd(by) {
        const c = $("ah-cmd");
        if (!c) return;
        hideTip();
        c.classList.remove("closing");
        c.hidden = false;
        cmdOpenedBy = by;
        const input = $("ah-cmd-input");
        input.value = "";
        renderCmd("");
        input.focus();
        AH.log(`Command bar opened with ${by}.`);
    }
    function closeCmd(why) {
        const c = $("ah-cmd");
        if (!c || c.hidden || c.classList.contains("closing")) return;
        const reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        if (why === "Esc" || why === "the backdrop") AH.log(`Command bar closed (${why}).`);
        if (reduced) { c.hidden = true; return; }
        c.classList.add("closing");
        setTimeout(() => { c.hidden = true; c.classList.remove("closing"); }, 150);
    }
    AH.openCmd = openCmd;
    AH.openCommandBar = function () { openCmd("the desktop shell (Alt+Space)"); };

    // --------------------------------------------------------------- shortcuts
    function onKey(e) {
        try {
            if (!AH.isOn()) return;
            if (document.querySelector(".ah-ask")) return; // the confirm dialog owns the keyboard
            const k = e.key;
            const typing = isTyping(e.target);
            if ((e.ctrlKey || e.metaKey) && !e.altKey && String(k).toLowerCase() === "k") {
                e.preventDefault(); e.stopImmediatePropagation();
                if (cmdIsOpen()) closeCmd("Ctrl+K"); else openCmd("Ctrl+K");
                return;
            }
            if (e.altKey && !e.ctrlKey && !e.metaKey && (e.code === "Space" || k === " ")) {
                e.preventDefault(); e.stopImmediatePropagation();
                if (cmdIsOpen()) closeCmd("Alt+Space"); else openCmd("Alt+Space");
                return;
            }
            if ((e.ctrlKey || e.metaKey) && k === ",") { e.preventDefault(); openAppearance(); return; }
            if (e.ctrlKey || e.metaKey || e.altKey) return;
            if (k === "Escape" && html.classList.contains("ah-reveal")) { setReveal(false, "Esc"); return; }
            if (k === "Escape" && !typing && !cmdIsOpen() && activeView() === "reports" && !document.querySelector(".feedback-overlay:not([hidden]), .experiment-overlay:not([hidden])")) {
                AH.log("Esc pressed on the Reports page: going back to " + prevView + ".");
                (typeof AH.goView === "function" ? AH.goView : goView)(prevView === "chat" ? "create" : String(prevView).replace(/^ah-/, ""));
                return;
            }
            if (typing || cmdIsOpen()) return;
            if (e.code === "Backquote") { e.preventDefault(); setReveal(!html.classList.contains("ah-reveal"), "the ` key"); return; }
            if ((k === "h" || k === "H") && !e.shiftKey && !document.querySelector(".feedback-overlay:not([hidden]) textarea:focus")) { setHide(!html.classList.contains("ah-hide-img"), "the H key"); }
        } catch (err) { /* never break typing */ }
    }

    // ----------------------------------------------------- notifications (toasts)
    // Small glass cards that slide down under the search pill. They stack, pause while the
    // mouse is over them, close by themselves after ~4 s with an accent line running along
    // the bottom; errors stay until dismissed and can carry one action button.
    const TOAST_MS = 4000, TOAST_MAX = 3;
    function toastKind(k) {
        k = String(k || "").toLowerCase();
        if (/err|fail|bad|warn/.test(k)) return "error";
        if (/^(success|ok|done)$/.test(k)) return "success";
        return "info";
    }
    // Bottom-right corner. When a button row or the composer sits there, the stack is lifted above it.
    const TOAST_KEEP_CLEAR = "#assistant-send, #assistant-input, .viewer-details-actions, .ah-v-dock, .ah-bp-actions, .ah-ab-foot, .ah-ask-actions";
    function placeToasts() {
        const box = $("ah-toasts");
        if (!box) return;
        const W = window.innerWidth, H = window.innerHeight;
        const left = W - 20 - Math.min(360, W - 32);
        let bottom = 20;
        const rects = Array.from(document.querySelectorAll(TOAST_KEEP_CLEAR))
            .filter((e) => !e.closest("[hidden]") && getComputedStyle(e).visibility !== "hidden")
            .map((e) => e.getBoundingClientRect())
            .filter((r) => r.width > 0 && r.height > 0 && r.right > left && r.left < W && r.top > H / 2 && r.top < H)
            .sort((x, y) => y.bottom - x.bottom);
        rects.forEach((r) => { if (r.bottom > H - bottom - 70) bottom = Math.max(bottom, Math.round(H - r.top + 10)); });
        box.style.bottom = Math.min(bottom, Math.round(H / 2)) + "px";
    }
    function dismissToast(el, why) {
        if (!el || el.dataset.gone) return;
        el.dataset.gone = "1";
        clearTimeout(el._t);
        el.classList.add("out");
        setTimeout(() => el.remove(), 260);
        AH.log(`Notification closed (${why}): "${clean(el.dataset.msg, 70)}".`);
    }
    AH.pushToast = function (message, kind, opts) {
        try {
            opts = opts || {};
            let box = $("ah-toasts");
            if (!box) { box = document.createElement("div"); box.id = "ah-toasts"; box.setAttribute("role", "status"); box.setAttribute("aria-live", "polite"); document.body.appendChild(box); }
            placeToasts();
            const kd = toastKind(kind);
            const msg = String(message == null ? "" : message);
            const same = Array.from(box.children).find((c) => c.dataset.msg === msg && !c.dataset.gone);
            if (same) {
                // identical message again: one card with a count, not a second card
                same._n = (same._n || 1) + 1;
                let cb = same.querySelector(".ah-toast-count");
                if (!cb) { cb = document.createElement("span"); cb.className = "ah-toast-count"; same.querySelector(".ah-toast-msg").after(cb); }
                cb.textContent = "\u00d7" + same._n;
                same.classList.remove("bump"); void same.offsetWidth; same.classList.add("bump"); if (kd !== "error") { restartToast(same); } return same; }
            const el = document.createElement("div");
            el.className = "ah-toast " + kd;
            el.dataset.msg = msg;
            const act = opts.action || (kd === "error" && $("btn-open-logs") ? { label: "Open logs", run: () => clickId("btn-open-logs") } : null);
            el.innerHTML = '<span class="ah-toast-ico">' + (kd === "error" ? ICON.bad : kd === "success" ? ICON.ok : ICON.info) + '</span><span class="ah-toast-msg"></span>' +
                (act ? '<button type="button" class="ah-toast-act"></button>' : "") + '<button type="button" class="ah-toast-x" aria-label="Dismiss">\u00d7</button>' + (kd === "error" ? "" : '<span class="ah-toast-bar"></span>');
            el.querySelector(".ah-toast-msg").textContent = msg;
            if (act) { const ab = el.querySelector(".ah-toast-act"); ab.textContent = act.label; ab.addEventListener("click", () => { try { act.run(); } catch (e) { /* ignore */ } dismissToast(el, "action"); }); }
            el.querySelector(".ah-toast-x").addEventListener("click", () => dismissToast(el, "dismissed"));
            el.addEventListener("mouseenter", () => { el.classList.add("hold"); clearTimeout(el._t); el._left = Math.max(600, (el._left || TOAST_MS) - (Date.now() - (el._t0 || Date.now()))); });
            el.addEventListener("mouseleave", () => { el.classList.remove("hold"); armToast(el, el._left); });
            box.appendChild(el);
            while (box.children.length > TOAST_MAX) { const old = box.firstElementChild; dismissToast(old, "stack full"); box.removeChild(old); }
            if (kd !== "error") { armToast(el, TOAST_MS); const bar = el.querySelector(".ah-toast-bar"); if (bar) bar.style.animationDuration = TOAST_MS + "ms"; }
            AH.log(`Notification shown (${kd}${act ? ", with button " + act.label : ""}): "${clean(msg, 90)}".`);
            return el;
        } catch (e) { AH.log("Could not show a notification: " + (e && e.message || e), "warn"); return null; }
    };
    function armToast(el, ms) {
        if (el.dataset.kind === "error" || el.classList.contains("error")) return;
        clearTimeout(el._t); el._t0 = Date.now(); el._left = ms;
        el._t = setTimeout(() => dismissToast(el, "timed out"), ms);
    }
    function restartToast(el) {
        const bar = el.querySelector(".ah-toast-bar");
        if (bar) { bar.style.animation = "none"; void bar.offsetWidth; bar.style.animation = ""; bar.style.animationDuration = TOAST_MS + "ms"; }
        armToast(el, TOAST_MS);
    }
    window.addEventListener("resize", placeToasts);

    // --------------------------------- Windows notifications + taskbar progress
    AH.desktopNotify = function (title, body) {
        try {
            let on = true;
            if (typeof AH.notificationsEnabled === "function") on = AH.notificationsEnabled();
            else { try { on = localStorage.getItem("ahNotifications") !== "false"; } catch (e) { /* ignore */ } }
            if (!on) { AH.log(`Windows notification "${clean(title, 60)}" skipped: Notifications are switched off in Settings.`); return false; }
            const api = window.pywebview && window.pywebview.api;
            if (api && typeof api.notify === "function") {
                Promise.resolve(api.notify(String(title || "Comfy"), String(body || ""))).then((ok) => AH.log(`Windows notification "${clean(title, 60)}" ${ok ? "sent" : "was not shown by Windows"}.`, ok ? "info" : "warn")).catch((e) => AH.log("Windows notification failed: " + (e && e.message || e), "warn"));
                return true;
            }
            if (typeof Notification !== "undefined") {
                const show = () => { try { new Notification(title, { body }); AH.log(`Browser notification "${clean(title, 60)}" shown (desktop bridge not available).`); } catch (e) { /* ignore */ } };
                if (Notification.permission === "granted") show();
                else if (Notification.permission === "default") Notification.requestPermission().then((p) => { if (p === "granted") show(); }).catch(() => {});
                return true;
            }
            AH.log(`Notification "${clean(title, 60)}" could not be shown: no desktop bridge and no browser notifications.`, "warn");
        } catch (e) { AH.log("desktopNotify failed: " + (e && e.message || e), "warn"); }
        return false;
    };
    AH.taskbarProgress = function (fraction) {
        try {
            const api = window.pywebview && window.pywebview.api;
            if (api && typeof api.set_taskbar_progress === "function") return Promise.resolve(api.set_taskbar_progress(fraction == null ? null : Number(fraction))).catch(() => false);
        } catch (e) { /* ignore */ }
        return Promise.resolve(false);
    };

    // ------------------------------------------------------------- shared motion
    // window.AHMotion: closeWithMotion(el, done, cls?), expand(el, done?), collapse(el, done?).
    // Every call ALWAYS finishes (timer fallback) and is instant under prefers-reduced-motion.
    const still = () => !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
    function once(el, events, ms, fn) {
        let ran = false;
        const end = (e) => {
            if (ran || (e && e.target !== el)) return;
            ran = true; clearTimeout(t);
            events.forEach((n) => el.removeEventListener(n, end));
            fn();
        };
        events.forEach((n) => el.addEventListener(n, end));
        const t = setTimeout(end, ms);
    }
    function runDone(fn) {
        try { if (fn) fn(); } catch (e) { AH.log("Step after animation failed: " + (e && e.message || e), "warn"); }
    }
    // A new expand/collapse first runs the interrupted call's done (without its cleanup),
    // so the newer call's state is applied last and the old timer is ignored.
    function interrupt(el) {
        el._ahMove = (el._ahMove || 0) + 1;
        while (el._ahDone) { const d = el._ahDone; el._ahDone = null; runDone(d); }
    }
    function restStyles(el) { el.classList.remove("ah-expand"); el.style.height = ""; el.style.opacity = ""; }
    function whenMoved(el, done, apply) {
        const token = el._ahMove = (el._ahMove || 0) + 1;
        el._ahDone = done || null;
        once(el, ["transitionend"], 400, () => {
            if (el._ahMove !== token) return;
            const d = el._ahDone; el._ahDone = null;
            apply(); runDone(d);
        });
    }
    window.AHMotion = {
        closeWithMotion(el, done, cls) {
            const finish = () => { try { if (done) done(); } catch (e) { AH.log("Close after animation failed: " + (e && e.message || e), "warn"); } };
            if (!el || still() || !el.isConnected) { finish(); return; }
            const c = cls || "ah-exit";
            el.classList.add(c);
            once(el, ["animationend", "animationcancel"], 320, () => { finish(); el.classList.remove(c); });
        },
        expand(el, done) {
            if (!el) return;
            interrupt(el);
            el.hidden = false;
            if (still()) { restStyles(el); runDone(done); return; }
            el.classList.add("ah-expand");
            el.style.height = "auto";
            const h = el.scrollHeight;
            el.style.height = "0px"; el.style.opacity = "0"; void el.offsetHeight;
            el.style.height = h + "px"; el.style.opacity = "1";
            whenMoved(el, done, () => restStyles(el));
        },
        collapse(el, done) {
            if (!el) return;
            interrupt(el);
            const rest = () => { el.hidden = true; restStyles(el); };
            if (still() || el.hidden) { rest(); runDone(done); return; }
            el.style.height = el.offsetHeight + "px"; el.classList.add("ah-expand"); void el.offsetHeight;
            el.style.height = "0px"; el.style.opacity = "0";
            whenMoved(el, done, rest);
        },
    };

    // ------------------------------------------------------- shared confirm box
    // window.AHConfirm({ title, text, confirmLabel, danger }) -> Promise<boolean>. Esc, the
    // backdrop and Cancel = false. A second call while one is open cancels the first.
    let askCancel = null;
    window.AHConfirm = function (o) {
        o = o || {};
        if (askCancel) askCancel();
        return new Promise((resolve) => {
            const before = document.activeElement;
            const root = document.createElement("div");
            root.className = "ah-ask ah-fade-in";
            root.innerHTML = '<div class="ah-ask-dialog ah-enter" role="alertdialog" aria-modal="true">' +
                '<h2 class="ah-ask-title"></h2><div class="ah-ask-text"></div>' +
                '<div class="ah-ask-actions"><button type="button" class="ah-ask-cancel">Cancel</button><button type="button" class="ah-ask-ok"></button></div></div>';
            const title = o.title || "Are you sure?";
            root.querySelector(".ah-ask-title").textContent = title;
            root.querySelector(".ah-ask-text").textContent = o.text || "";
            root.firstChild.setAttribute("aria-label", title);
            const cancel = root.querySelector(".ah-ask-cancel"), ok = root.querySelector(".ah-ask-ok");
            ok.textContent = o.confirmLabel || "OK";
            if (o.danger) ok.classList.add("danger");
            let done = false;
            const close = (yes) => {
                if (done) return;
                done = true; askCancel = null;
                window.removeEventListener("keydown", onAskKey, true);
                root.classList.remove("ah-fade-in");
                window.AHMotion.closeWithMotion(root, () => root.remove(), "ah-fade-out");
                try { if (before && before.isConnected) before.focus(); } catch (e) { /* ignore */ }
                AH.log(`Confirm box "${clean(title, 60)}": ${yes ? "confirmed" : "cancelled"}.`);
                resolve(yes);
            };
            const onAskKey = (e) => {
                e.stopImmediatePropagation();
                // A key still held from opening the box must not answer it (or click the focused button).
                if (e.repeat) { e.preventDefault(); return; }
                if (e.key === "Escape") { e.preventDefault(); close(false); }
                else if (e.key === "Tab") { e.preventDefault(); (document.activeElement === ok ? cancel : ok).focus(); }
                else if (e.key === "Enter") { e.preventDefault(); close(document.activeElement === ok); }
                else if (e.key !== " ") e.preventDefault();
            };
            askCancel = () => close(false);
            window.addEventListener("keydown", onAskKey, true);
            cancel.addEventListener("click", () => close(false));
            ok.addEventListener("click", () => close(true));
            root.addEventListener("click", (e) => { if (e.target === root) close(false); });
            document.body.appendChild(root);
            (o.danger ? cancel : ok).focus();
        });
    };

    // ------------------------------------------------------- Settings side list
    // The Settings page is built by ah_pages.js; this only adds a list that jumps to each
    // section (nothing is moved or hidden) and remembers the last one used.
    const SET_SECTIONS = [
        ["appearance", "Appearance", () => $("ah-settings-appearance-host")],
        ["generation", "Generation", () => $("ah-generation-card")],
        ["notifications", "Notifications", () => $("ah-notif-toggle") && $("ah-notif-toggle").closest(".ah-settings-row")],
        ["icon", "App icon & window", () => $("ah-settings-icon-host")],
        ["engines", "AI engines", () => $("ah-engines-active") && $("ah-engines-active").closest(".ah-engines-box")],
        ["gemini", "Gemini (Nano Banana)", () => $("ah-settings-nb-host")],
        ["advanced", "Advanced & system", () => $("ah-settings-advanced")],
    ];
    let wasSettings = false;
    function markSection(key) {
        document.querySelectorAll(".ah-set-nav button").forEach((b) => { const on = b.dataset.sec === key; b.classList.toggle("on", on); if (on) b.setAttribute("aria-current", "true"); else b.removeAttribute("aria-current"); });
        try { localStorage.setItem("ahSettingsSection", key); } catch (e) { /* ignore */ }
    }
    function goSection(key, smooth) {
        const view = $("ah-view-settings"), def = SET_SECTIONS.find((x) => x[0] === key);
        const el = view && def && def[2]();
        if (!el) return;
        if (key === "advanced") el.open = true;
        const top = key === SET_SECTIONS[0][0] ? 0 : el.getBoundingClientRect().top - view.getBoundingClientRect().top + view.scrollTop - (window.innerWidth <= 1100 ? 110 : 12);
        view.scrollTo({ top: Math.max(0, top), behavior: smooth && !still() ? "smooth" : "auto" });
        markSection(key);
    }
    function ensureSettingsNav(isSettings) {
        const entered = isSettings && !wasSettings;
        wasSettings = isSettings;
        const view = $("ah-view-settings");
        if (!view) return;
        if (!view.querySelector(":scope > .ah-set-nav")) {
            const nav = document.createElement("nav");
            nav.className = "ah-set-nav";
            nav.setAttribute("aria-label", "Settings sections");
            nav.innerHTML = SET_SECTIONS.map((x) => `<button type="button" data-sec="${x[0]}">${x[1].replace("&", "&amp;")}</button>`).join("");
            nav.addEventListener("click", (e) => { const b = e.target.closest("button[data-sec]"); if (b) goSection(b.dataset.sec, true); });
            view.insertBefore(nav, view.firstChild);
            view.classList.add("ah-has-setnav");
        }
        if (!entered) return;
        let key = SET_SECTIONS[0][0];
        try { key = localStorage.getItem("ahSettingsSection") || key; } catch (e) { /* ignore */ }
        // wait for ah_pages.js to move the cards in
        setTimeout(() => goSection(key, false), 350);
    }

    // -------------------------------------------------------------------- init
    function init() {
        buildHeader();
        const hidInit = html.classList.contains("ah-hide-img");
        const hb = $("ah-btn-hide");
        if (hb) { hb.classList.toggle("on", hidInit); hb.setAttribute("aria-pressed", hidInit ? "true" : "false"); hb.innerHTML = hidInit ? ICON.eyeoff : ICON.eye; }
        syncNav(); syncPod();
        const views = $("views");
        if (views) new MutationObserver(syncNav).observe(views, { subtree: true, attributes: true, attributeFilter: ["class"] });
        const st = $("status-text");
        if (st) new MutationObserver(syncPod).observe(st, { childList: true, characterData: true, subtree: true });
        const pill = $("status-pill");
        if (pill) new MutationObserver(syncPod).observe(pill, { attributes: true, attributeFilter: ["class"] });
        const term = $("btn-terminate");
        if (term) new MutationObserver(syncPod).observe(term, { attributes: true, attributeFilter: ["disabled"] });
        window.addEventListener("keydown", onKey, true);
        // touch: remember the last pointer type (no hover tooltips after a tap) and let a long press act as a right click
        let lpTimer = 0, lpX = 0, lpY = 0, lpEl = null, ctxSeen = false;
        window.addEventListener("pointerdown", (e) => {
            lastPtr = e.pointerType || "mouse";
            clearTimeout(lpTimer);
            if (e.pointerType !== "touch" || !e.isPrimary) return;
            lpX = e.clientX; lpY = e.clientY; lpEl = e.target; ctxSeen = false;
            lpTimer = setTimeout(() => {
                if (ctxSeen || !lpEl || !lpEl.isConnected) return;
                const ev = new MouseEvent("contextmenu", { bubbles: true, cancelable: true, clientX: lpX, clientY: lpY, button: 2 });
                lpEl.dispatchEvent(ev);
                AH.log(`Long press at ${Math.round(lpX)},${Math.round(lpY)} acted as a right click on <${lpEl.tagName.toLowerCase()}>.`);
            }, 650);
        }, true);
        window.addEventListener("pointermove", (e) => { if (e.pointerType === "touch" && Math.hypot(e.clientX - lpX, e.clientY - lpY) > 12) clearTimeout(lpTimer); }, true);
        ["pointerup", "pointercancel"].forEach((n) => window.addEventListener(n, () => clearTimeout(lpTimer), true));
        window.addEventListener("contextmenu", () => { ctxSeen = true; clearTimeout(lpTimer); }, true);
        document.addEventListener("mouseover", onTipOver, true);
        document.addEventListener("mouseout", onTipOut, true);
        ["mousedown", "wheel", "keydown", "scroll", "blur"].forEach((ev) => window.addEventListener(ev, hideTip, true));
        // PAGE JUMP guard (2026-12-18): the page itself and the Create view never scroll under After Hours.
        // Something (focus, a toast, a menu) once scrolled the document by the body's top padding (~92 px) and
        // pushed the whole Create view under the top bar. Pin both back to 0 the moment it happens.
        const pinScroll = () => {
            if (!AH.isOn()) return;
            const se = document.scrollingElement || document.documentElement;
            if (se && (se.scrollTop || se.scrollLeft)) { AH.log(`Page scrolled by ${se.scrollTop}px (focus or scrollIntoView somewhere); pinned back to the top.`, "warn"); se.scrollTop = 0; se.scrollLeft = 0; }
            if (document.body.scrollTop || document.body.scrollLeft) { document.body.scrollTop = 0; document.body.scrollLeft = 0; }
            const vc = $("view-chat");
            if (vc && (vc.scrollTop || vc.scrollLeft)) { AH.log(`Create view scrolled by ${vc.scrollTop}px; pinned back to the top.`, "warn"); vc.scrollTop = 0; vc.scrollLeft = 0; }
        };
        window.addEventListener("scroll", pinScroll, true);
        if (AH.isOn()) stripTitles(document.body);
        // titles of elements created later are taken on first hover (onTipOver).
        // keep Classic reachable even when it is the active look: the Appearance card shows its switch.
        AH.log(`After Hours shell ready (look: ${AH.isOn() ? "After Hours" : "Classic"}, window ${window.innerWidth}x${window.innerHeight}, screen ${window.screen.width}x${window.screen.height}).`);
    }
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();

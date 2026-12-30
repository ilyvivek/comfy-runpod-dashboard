/* ah_player.js — custom video player for the After Hours look (2026-12-20).
 *
 * Replaces the native <video controls> in the gallery viewer and Quick Review.
 * Usage:
 *   const p = AHPlayer.attach(videoEl, { host, getFps, getName, onFullscreen, isFullscreen, onAmbient, reserved, bottomClass,
 *                                     barSlot, popAbove, onBusyChange });
 *   p.open(src)   -> sets the source, starts playback with sound on, shows the controls
 *   p.close()     -> pauses, releases the source and the frame-preview video, hides the controls
 *   p.handleKey(e)-> true when the key was a player key (the caller then stops)
 *   p.destroy()   -> removes every listener and the controls (full detach)
 * The control bar is a SIBLING of the video (inside `host`), so the viewer's zoom/pan transforms on the
 * video never scale the controls. All log lines start with [AHPlayer].
 * barSlot (the viewer): the control bar is placed in that element instead, and the HOST page shows and hides it
 * (no idle hide of its own). popAbove = the element the popovers open above; onBusyChange = a popover or a
 * timeline drag started or ended (ask p.isBusy()).
 */
(function () {
    "use strict";
    if (window.AHPlayer) return;

    const LS = { vol: "ahpVolume", muted: "ahpMuted", speed: "ahpSpeed", loop: "ahpLoop", tmode: "ahpTimeMode" };
    const SPEEDS = [0.25, 0.5, 1, 1.5, 2];
    const IDLE_MS = 2000;
    const log = (...a) => { try { console.log("[AHPlayer]", ...a); } catch (_) { /* no console */ } };
    const warn = (...a) => { try { console.warn("[AHPlayer]", ...a); } catch (_) { /* no console */ } };

    function lsGet(k, d) { try { const v = localStorage.getItem(k); return v === null ? d : v; } catch (_) { return d; } }
    function lsSet(k, v) { try { localStorage.setItem(k, String(v)); } catch (_) { /* storage blocked */ } }
    const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
    const pad2 = (n) => String(n).padStart(2, "0");
    function fmt(t) {
        if (!isFinite(t) || t < 0) t = 0;
        const h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), s = Math.floor(t % 60), d = Math.floor((t * 10) % 10);
        return (h ? `${h}:${pad2(m)}` : `${m}`) + `:${pad2(s)}.${d}`;
    }

    const I = {
        play: '<svg viewBox="0 0 24 24" class="ahp-fill"><path d="M8 5.2v13.6a.6.6 0 00.9.5l11-6.8a.6.6 0 000-1l-11-6.8a.6.6 0 00-.9.5z"/></svg>',
        pause: '<svg viewBox="0 0 24 24" class="ahp-fill"><rect x="6.5" y="5" width="4" height="14" rx="1.3"/><rect x="13.5" y="5" width="4" height="14" rx="1.3"/></svg>',
        back: '<svg viewBox="0 0 24 24"><path d="M18 6.5l-8 5.5 8 5.5z"/><path d="M6 6v12"/></svg>',
        fwd: '<svg viewBox="0 0 24 24"><path d="M6 6.5l8 5.5-8 5.5z"/><path d="M18 6v12"/></svg>',
        vol: '<svg viewBox="0 0 24 24"><path d="M4 10v4h4l5 4V6l-5 4z"/><path d="M16.5 9a4.5 4.5 0 010 6"/><path d="M19 6.5a8 8 0 010 11"/></svg>',
        mute: '<svg viewBox="0 0 24 24"><path d="M4 10v4h4l5 4V6l-5 4z"/><path d="M16.5 9.5l5 5M21.5 9.5l-5 5"/></svg>',
        loop: '<svg viewBox="0 0 24 24"><path d="M17 3l3 3-3 3"/><path d="M4 11V9a3 3 0 013-3h13"/><path d="M7 21l-3-3 3-3"/><path d="M20 13v2a3 3 0 01-3 3H4"/></svg>',
        snap: '<svg viewBox="0 0 24 24"><path d="M4 8h3l1.5-2h7L17 8h3v11H4z"/><circle cx="12" cy="13.5" r="3.2"/></svg>',
        extend: '<svg viewBox="0 0 24 24"><path d="M5 12h14M13 6l6 6-6 6"/></svg>',
        grade: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8"/><path d="M12 4a8 8 0 010 16z" class="ahp-fill"/></svg>',
        info: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8.5"/><path d="M12 11v5M12 8v.01"/></svg>',
        full: '<svg viewBox="0 0 24 24"><path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/></svg>',
        fullExit: '<svg viewBox="0 0 24 24"><path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5"/></svg>',
    };

    const GRADE_PRESETS = [
        { id: "kodak2383", label: "Kodak 2383" },
        { id: "noir", label: "Moody Noir" },
        { id: "golden_hour", label: "Golden Hour" },
        { id: "teal_amber", label: "Teal & Amber" },
        { id: "bleach_bypass", label: "Bleach Bypass" },
        { id: "35mm_grain", label: "35mm Grain" },
    ];

    const SHEET = [
        ["Space / K", "Play or pause"],
        [", and .", "Step one frame back / forward"],
        ["J / L", "Jump 2 s back / forward"],
        ["[ and ]", "Slower / faster"],
        ["Shift+[ / Shift+]", "Set loop start A / end B"],
        ["Home / End", "Start / end of the clip"],
        ["Shift+M", "Mute"],
        ["?", "This cheat-sheet"],
    ];

    const instances = new WeakMap();

    function attach(video, opts) {
        if (!video) return null;
        if (instances.has(video)) return instances.get(video);
        const inst = new Player(video, opts || {});
        instances.set(video, inst);
        return inst;
    }

    function Player(video, opts) {
        const self = this;
        const host = opts.host || video.parentNode;
        const L = [];                      // [target, type, fn, options] — every listener, for destroy()
        const on = (t, ty, fn, o) => { t.addEventListener(ty, fn, o); L.push([t, ty, fn, o]); };

        let isOpen = false, token = 0, wasPlayingScrub = false, scrubbing = false;
        let abA = null, abB = null, idleTimer = 0, hoverBar = false, raf = 0;
        let pv = null, pvTime = -1, pvBusy = false, pvTimer = 0, pvCanvas = null;
        let clickTimer = 0, downPos = null, audioState = "unknown", lastFrameTxt = "";
        let fallbackMuted = false;

        // ---------- DOM ----------
        const root = document.createElement("div");
        root.className = "ahp " + (opts.bottomClass || "");
        root.hidden = true;
        root.innerHTML =
            '<div class="ahp-pulse" aria-hidden="true"></div>' +
            '<div class="ahp-msg" role="status" hidden></div>' +
            '<button type="button" class="ahp-sound" hidden>' + I.vol + '<span>Tap for sound</span></button>' +
            '<div class="ahp-pop ahp-info" hidden></div>' +
            '<div class="ahp-pop ahp-speedmenu" role="menu" aria-label="Playback speed" hidden></div>' +
            '<div class="ahp-pop ahp-grademenu" role="menu" aria-label="Film color grade" hidden></div>' +
            '<div class="ahp-pop ahp-sheet" role="dialog" aria-label="Video shortcuts" hidden></div>' +
            '<div class="ahp-bar">' +
            '<div class="ahp-row">' +
            '<div class="ahp-grp">' +
            '<button type="button" class="ahp-b ahp-play" data-tip="Play · Space">' + I.play + '</button>' +
            '<button type="button" class="ahp-b ahp-fb" data-tip="Previous frame · ,">' + I.back + '</button>' +
            '<button type="button" class="ahp-b ahp-ff" data-tip="Next frame · .">' + I.fwd + '</button>' +
            '<button type="button" class="ahp-b ahp-time" data-tip="Switch between time and frame numbers"><span class="ahp-t-cur">0:00.0</span><span class="ahp-t-sep"> / </span><span class="ahp-t-dur">0:00.0</span></button>' +
            '</div>' +
            '<div class="ahp-tl" role="slider" tabindex="0" aria-label="Seek" aria-valuemin="0" aria-valuemax="0" aria-valuenow="0">' +
            '<div class="ahp-track"><i class="ahp-buf"></i><i class="ahp-ab"></i><i class="ahp-prog"></i><i class="ahp-mk a" hidden></i><i class="ahp-mk b" hidden></i></div>' +
            '<span class="ahp-knob"></span>' +
            '<div class="ahp-bubble" hidden><canvas width="160" height="90"></canvas><span></span></div>' +
            '</div>' +
            '<div class="ahp-grp">' +
            '<span class="ahp-volwrap"><button type="button" class="ahp-b ahp-mute" data-tip="Mute · Shift+M">' + I.vol + '</button>' +
            '<input type="range" class="ahp-vol" min="0" max="1" step="0.01" value="0.8" aria-label="Volume"></span>' +
            '<button type="button" class="ahp-b ahp-speed" aria-haspopup="menu" aria-expanded="false" data-tip="Playback speed · [ ]">1x</button>' +
            '<button type="button" class="ahp-b ahp-loop" aria-pressed="true" data-tip="Loop the clip">' + I.loop + '</button>' +
            '<button type="button" class="ahp-b ahp-abbtn" data-tip="Loop a section · Shift+[ and Shift+]"><span>A–B</span></button>' +
            '<button type="button" class="ahp-b ahp-snap" data-tip="Save this frame as a picture">' + I.snap + '</button>' +
            '<button type="button" class="ahp-b ahp-extend" data-tip="Extend video from this frame">' + I.extend + '</button>' +
            '<button type="button" class="ahp-b ahp-grade" aria-haspopup="menu" aria-expanded="false" data-tip="Film color grade">' + I.grade + '</button>' +
            '<button type="button" class="ahp-b ahp-infobtn" aria-expanded="false" data-tip="Video info">' + I.info + '</button>' +
            '<button type="button" class="ahp-b ahp-help" aria-expanded="false" data-tip="Shortcuts · ?"><span>?</span></button>' +
            '<button type="button" class="ahp-b ahp-fs" data-tip="Full screen · F11">' + I.full + '</button>' +
            '</div></div></div>';
        host.appendChild(root);
        const slot = opts.barSlot || null; // an element of the host page that holds the control bar
        const q = (s) => root.querySelector(s);
        const el = {
            pulse: q(".ahp-pulse"), msg: q(".ahp-msg"), sound: q(".ahp-sound"), info: q(".ahp-info"), speedMenu: q(".ahp-speedmenu"),
            gradeMenu: q(".ahp-grademenu"), sheet: q(".ahp-sheet"), bar: q(".ahp-bar"), tl: q(".ahp-tl"), track: q(".ahp-track"), buf: q(".ahp-buf"), prog: q(".ahp-prog"),
            abFill: q(".ahp-ab"), mkA: q(".ahp-mk.a"), mkB: q(".ahp-mk.b"), knob: q(".ahp-knob"), bubble: q(".ahp-bubble"),
            play: q(".ahp-play"), fb: q(".ahp-fb"), ff: q(".ahp-ff"), time: q(".ahp-time"), tCur: q(".ahp-t-cur"), tDur: q(".ahp-t-dur"),
            mute: q(".ahp-mute"), vol: q(".ahp-vol"), speed: q(".ahp-speed"), loop: q(".ahp-loop"), ab: q(".ahp-abbtn"),
            snap: q(".ahp-snap"), extend: q(".ahp-extend"), grade: q(".ahp-grade"), infoBtn: q(".ahp-infobtn"), help: q(".ahp-help"), fs: q(".ahp-fs"),
        };
        // Words instead of unfamiliar symbols (the viewer asks for this; Quick Review keeps the compact bar).
        if (opts.wordLabels) {
            el.fb.textContent = "‹ Frame";
            el.ff.textContent = "Frame ›";
            el.loop.innerHTML = I.loop + "<span>Loop</span>";
            el.snap.innerHTML = I.snap + "<span>Save frame</span>";
            el.extend.innerHTML = I.extend + "<span>Extend</span>";
            el.grade.innerHTML = I.grade + "<span>Color</span>";
            el.help.innerHTML = "<span>Keys</span>";
        }
        if (opts.hideInfo) setHidden(el.infoBtn, true);
        if (slot) {
            slot.className = "ahp ahp-slot " + (opts.bottomClass || "");
            slot.appendChild(el.bar);
            setHidden(slot, true);
        }
        pvCanvas = el.bubble.querySelector("canvas");
        const bubbleTxt = el.bubble.querySelector("span");
        el.sheet.innerHTML = '<div class="ahp-sheet-h">Video shortcuts</div>' +
            SHEET.map((r) => `<div class="ahp-sheet-r"><kbd>${r[0]}</kbd><span>${r[1]}</span></div>`).join("") +
            '<div class="ahp-sheet-f">Arrow keys still move to the previous / next item.</div>';

        // ---------- helpers ----------
        const fps = () => { let f = 24; try { f = Number(opts.getFps && opts.getFps()) || 24; } catch (_) { f = 24; } return clamp(f, 1, 240); };
        const dur = () => (isFinite(video.duration) && video.duration > 0 ? video.duration : 0);
        const frameOf = (t) => Math.floor(t * fps() + 0.001) + 1;
        const totalFrames = () => Math.max(1, Math.round(dur() * fps()));
        const timeMode = () => lsGet(LS.tmode, "time");
        const tip = (b, t) => b.setAttribute("data-tip", t);

        function setHidden(node, hide) { node.hidden = !!hide; node.style.display = hide ? "none" : ""; }
        // Anchor a popover above its own button, kept inside the stage (2026-12-20).
        function placePop(pop, btn) {
            const rr = root.getBoundingClientRect(), br = btn.getBoundingClientRect(), bar = (opts.popAbove || el.bar).getBoundingClientRect();
            const pw = pop.offsetWidth || 160;
            const cx = br.left + br.width / 2 - rr.left;
            pop.style.left = `${clamp(cx - pw / 2, 8, Math.max(8, rr.width - pw - 8))}px`;
            pop.style.right = "auto";
            pop.style.bottom = `${Math.max(8, rr.bottom - bar.top + 10)}px`;
        }
        // Keep the bar inside the picture itself (Quick Review): compute the rendered picture box (object-fit: contain).
        function fitBar() {
            if (!opts.fitToMedia || !isOpen || !video.videoWidth) return;
            const rr = root.getBoundingClientRect(), vr = video.getBoundingClientRect();
            if (!rr.width || !vr.width) return;
            const asp = video.videoWidth / video.videoHeight;
            let w = vr.width, h = vr.width / asp;
            if (h > vr.height) { h = vr.height; w = vr.height * asp; }
            const bottom = vr.top + (vr.height + h) / 2;
            const inset = 10;
            root.style.setProperty("--ahp-bottom", `${Math.max(6, rr.bottom - bottom + inset)}px`);
            el.bar.style.maxWidth = `${Math.max(240, w - inset * 2)}px`;
        }
        // deferred: the popover being opened is only unhidden after closePops() returns
        function busyChanged() { if (opts.onBusyChange) setTimeout(() => { try { opts.onBusyChange(); } catch (err) { warn("onBusyChange failed:", err && err.message || err); } }, 0); }
        function allPopsClosed() { return el.info.hidden && el.speedMenu.hidden && el.gradeMenu.hidden && el.sheet.hidden; }
        function closePops(except) {
            [el.info, el.speedMenu, el.gradeMenu, el.sheet].forEach((p) => { if (p !== except) setHidden(p, true); });
            el.infoBtn.setAttribute("aria-expanded", String(except === el.info));
            el.speed.setAttribute("aria-expanded", String(except === el.speedMenu));
            el.grade.setAttribute("aria-expanded", String(except === el.gradeMenu));
            el.help.setAttribute("aria-expanded", String(except === el.sheet));
            busyChanged();
        }
        function showMsg(text) {
            el.msg.textContent = text; setHidden(el.msg, !text);
        }

        // ---------- idle auto-hide ----------
        function wake() {
            if (!isOpen) return;
            root.classList.remove("idle");
            video.style.cursor = "";
            clearTimeout(idleTimer);
            const mode = opts.idleMode ? opts.idleMode() : "playing";
            const mayFade = () => mode !== "never" && (mode === "always" || !video.paused);
            if (mayFade() && !hoverBar && allPopsClosed() && !scrubbing) {
                idleTimer = setTimeout(() => {
                    if (!isOpen || !mayFade() || hoverBar || scrubbing || !allPopsClosed()) return;
                    root.classList.add("idle");
                    video.style.cursor = "none";
                }, IDLE_MS);
            }
        }

        // ---------- UI sync ----------
        function syncPlay() {
            const playing = !video.paused && !video.ended;
            el.play.innerHTML = playing ? I.pause : I.play;
            tip(el.play, playing ? "Pause · Space" : "Play · Space");
            el.play.setAttribute("aria-label", playing ? "Pause" : "Play");
            root.classList.toggle("paused", !playing);
            if (playing) { if (!raf) raf = requestAnimationFrame(tick); } else { wake(); }
        }
        function syncTime() {
            const t = video.currentTime || 0, d = dur();
            const f = frameOf(t);
            if (timeMode() === "frames") {
                el.tCur.textContent = `frame ${Math.min(f, totalFrames())}`;
                el.tDur.textContent = `${totalFrames()}`;
            } else {
                el.tCur.textContent = fmt(t);
                el.tDur.textContent = fmt(d);
            }
            const frac = d ? clamp(t / d, 0, 1) : 0;
            el.prog.style.transform = `scaleX(${frac})`;
            el.knob.style.transform = `translateX(${frac * el.track.clientWidth}px)`;
            el.tl.setAttribute("aria-valuemax", String(Math.round(d * 10) / 10));
            el.tl.setAttribute("aria-valuenow", String(Math.round(t * 10) / 10));
            el.tl.setAttribute("aria-valuetext", `${fmt(t)} of ${fmt(d)}`);
            try {
                const b = video.buffered; let end = 0;
                for (let i = 0; i < b.length; i++) { if (b.start(i) <= t + 0.25) end = Math.max(end, b.end(i)); }
                el.buf.style.transform = `scaleX(${d ? clamp(end / d, 0, 1) : 0})`;
            } catch (_) { /* buffered not readable yet */ }
        }
        function tick() {
            raf = 0;
            if (!isOpen) return;
            // A-B loop: jump back to A when playback reaches B.
            if (abA != null && abB != null && abB > abA && !video.paused && video.currentTime >= abB) {
                video.currentTime = abA;
            }
            syncTime();
            if (!video.paused && !video.ended) raf = requestAnimationFrame(tick);
        }
        function syncVolume() {
            const muted = video.muted || video.volume === 0;
            el.mute.innerHTML = muted ? I.mute : I.vol;
            tip(el.mute, muted ? "Unmute · Shift+M" : "Mute · Shift+M");
            el.vol.value = String(video.muted ? 0 : video.volume);
            el.vol.style.setProperty("--ahp-v", `${Math.round((video.muted ? 0 : video.volume) * 100)}%`);
            if (!video.muted) setHidden(el.sound, true);
        }
        function syncSpeed() {
            el.speed.textContent = `${opts.wordLabels ? "Speed " : ""}${video.playbackRate}x`;
            el.speedMenu.innerHTML = SPEEDS.map((s) =>
                `<button type="button" role="menuitemradio" aria-checked="${s === video.playbackRate}" class="ahp-sp${s === video.playbackRate ? " on" : ""}" data-s="${s}">${s}x</button>`).join("");
        }
        function syncLoop() {
            el.loop.setAttribute("aria-pressed", String(video.loop));
            el.loop.classList.toggle("on", video.loop);
            tip(el.loop, video.loop ? "Loop is on · click to turn off" : "Loop is off · click to turn on");
        }
        function syncAB() {
            const d = dur();
            const showA = abA != null && d, showB = abB != null && d;
            setHidden(el.mkA, !showA); setHidden(el.mkB, !showB);
            if (showA) el.mkA.style.left = `${(abA / d) * 100}%`;
            if (showB) el.mkB.style.left = `${(abB / d) * 100}%`;
            if (showA && showB && abB > abA) {
                el.abFill.style.left = `${(abA / d) * 100}%`;
                el.abFill.style.width = `${((abB - abA) / d) * 100}%`;
                el.abFill.style.display = "block";
            } else el.abFill.style.display = "none";
            const state = (abA == null) ? 0 : (abB == null ? 1 : 2);
            el.ab.classList.toggle("on", state > 0);
            el.ab.firstChild.textContent = opts.wordLabels ? ["Loop part", "Set loop end", "Clear loop part"][state]
                : (state === 0 ? "A–B" : (state === 1 ? "A–?" : "A–B ✕"));
            tip(el.ab, state === 0 ? "Loop a section · Shift+[ and Shift+]" : (state === 1 ? "Set the end point B · Shift+]" : "Clear the A–B loop"));
        }
        function syncFs() {
            let full = false; try { full = !!(opts.isFullscreen && opts.isFullscreen()); } catch (_) { full = false; }
            el.fs.innerHTML = (full ? I.fullExit : I.full) + (opts.wordLabels ? `<span>${full ? "Leave full screen" : "Full screen"}</span>` : "");
            tip(el.fs, full ? "Leave full screen · F11" : "Full screen · F11");
        }

        // ---------- audio detection ----------
        function detectAudio() {
            let a = "unknown";
            try {
                if (video.audioTracks && typeof video.audioTracks.length === "number") a = video.audioTracks.length > 0 ? "yes" : "no";
                else if (typeof video.mozHasAudio === "boolean") a = video.mozHasAudio ? "yes" : "no";
                else if (typeof video.webkitAudioDecodedByteCount === "number") {
                    if (video.webkitAudioDecodedByteCount > 0) a = "yes";
                    else if ((video.currentTime || 0) > 1.5 && !video.paused) a = "no";
                }
            } catch (_) { a = "unknown"; }
            audioState = a;
            return a;
        }
        function infoRows() {
            const a = detectAudio();
            return [
                ["Resolution", video.videoWidth ? `${video.videoWidth} × ${video.videoHeight}` : "—"],
                ["Frame rate", `${fps()} fps`],
                ["Length", dur() ? `${fmt(dur())} (${totalFrames()} frames)` : "—"],
                ["Audio", a === "yes" ? "Yes" : (a === "no" ? "No sound track" : "Unknown")],
            ];
        }
        function renderInfo() {
            const rows = infoRows();
            el.info.innerHTML = rows.map((r) => `<div class="ahp-ir"><span>${r[0]}</span><b>${r[1]}</b></div>`).join("");
        }

        // ---------- seeking / actions ----------
        function seek(t) {
            const d = dur(); if (!d) return;
            video.currentTime = clamp(t, 0, Math.max(0, d - 0.001));
            syncTime();
        }
        function pulse(kind) {
            el.pulse.innerHTML = kind === "pause" ? I.pause : I.play;
            el.pulse.classList.remove("go"); void el.pulse.offsetWidth; el.pulse.classList.add("go");
        }
        function toggle() {
            if (!isOpen) return;
            if (video.paused || video.ended) {
                const pr = video.play(); if (pr && pr.catch) pr.catch((e) => warn("play() refused:", e && e.name, e && e.message));
                pulse("play");
            } else { video.pause(); pulse("pause"); }
            wake();
        }
        function stepFrame(dir) {
            if (!isOpen || !dur()) return;
            video.pause();
            const f = fps();
            const cur = Math.floor(video.currentTime * f + 0.001);
            seek((cur + dir + 0.5) / f);
            wake();
        }
        function setMuted(m) { video.muted = !!m; lsSet(LS.muted, m ? "1" : "0"); fallbackMuted = false; syncVolume(); }
        function setVolume(v) {
            v = clamp(v, 0, 1); video.volume = v;
            if (v > 0 && video.muted) { video.muted = false; lsSet(LS.muted, "0"); fallbackMuted = false; }
            lsSet(LS.vol, v); syncVolume();
        }
        function setSpeed(s) {
            s = clamp(s, 0.25, 2); video.playbackRate = s; lsSet(LS.speed, s); syncSpeed();
        }
        function stepSpeed(dir) {
            let i = SPEEDS.indexOf(video.playbackRate); if (i < 0) i = SPEEDS.indexOf(1);
            setSpeed(SPEEDS[clamp(i + dir, 0, SPEEDS.length - 1)]);
            showMsg(`Speed ${video.playbackRate}x`); clearTimeout(self._msgT); self._msgT = setTimeout(() => showMsg(""), 900);
        }
        function setA() { abA = video.currentTime; if (abB != null && abB <= abA) abB = null; syncAB(); }
        function setB() {
            if (abA == null) abA = 0;
            if (video.currentTime > abA) { abB = video.currentTime; } else { abB = null; }
            syncAB();
        }
        function abClick() {
            if (abA == null) setA(); else if (abB == null) setB(); else { abA = abB = null; syncAB(); }
        }
        function saveFrame() {
            if (!video.videoWidth) { showMsg("No picture yet"); return; }
            try {
                const c = document.createElement("canvas");
                c.width = video.videoWidth; c.height = video.videoHeight;
                c.getContext("2d").drawImage(video, 0, 0, c.width, c.height);
                const base = String((opts.getName && opts.getName()) || "video").replace(/\.[^.]+$/, "").replace(/[\\/:*?"<>|]+/g, "_");
                const n = frameOf(video.currentTime);
                c.toBlob((blob) => {
                    if (!blob) { warn("Could not encode the frame."); showMsg("Could not save the frame"); return; }
                    const a = document.createElement("a");
                    a.href = URL.createObjectURL(blob);
                    a.download = `${base}_frame${n}.png`;
                    document.body.appendChild(a); a.click(); a.remove();
                    setTimeout(() => URL.revokeObjectURL(a.href), 4000);
                    log(`Saved frame ${n} of ${base} as PNG.`);
                    showMsg(`Saved frame ${n}`); clearTimeout(self._msgT); self._msgT = setTimeout(() => showMsg(""), 1400);
                }, "image/png");
            } catch (err) {
                warn("Frame save failed:", err && err.message || err);
                showMsg("Could not save the frame");
            }
        }
        function ambient() {
            if (!opts.onAmbient || !video.videoWidth) return;
            try {
                const c = document.createElement("canvas");
                c.width = 64; c.height = Math.max(1, Math.round(64 * video.videoHeight / video.videoWidth));
                c.getContext("2d").drawImage(video, 0, 0, c.width, c.height);
                opts.onAmbient(c.toDataURL("image/jpeg", 0.7));
            } catch (err) { warn("Ambient frame grab failed:", err && err.message || err); }
        }

        // ---------- frame preview on the timeline ----------
        function pvEnsure() {
            if (pv) return pv;
            pv = document.createElement("video");
            pv.muted = true; pv.preload = "auto"; pv.playsInline = true; pv.setAttribute("aria-hidden", "true");
            pv.style.cssText = "position:absolute;width:1px;height:1px;opacity:0;pointer-events:none";
            pv.addEventListener("seeked", () => {
                pvBusy = false;
                try {
                    const w = pvCanvas.width = 160;
                    pvCanvas.height = Math.max(1, Math.round(160 * (pv.videoHeight || 9) / (pv.videoWidth || 16)));
                    pvCanvas.getContext("2d").drawImage(pv, 0, 0, w, pvCanvas.height);
                } catch (_) { /* frame not drawable yet */ }
                if (pvTime >= 0 && Math.abs(pv.currentTime - pvTime) > 0.05) pvRequest(pvTime);
            });
            pv.src = video.currentSrc || video.src;
            return pv;
        }
        function pvRequest(t) {
            pvTime = t;
            if (pvBusy) return;
            const p = pvEnsure();
            if (p.readyState < 1) { p.addEventListener("loadedmetadata", () => pvRequest(pvTime), { once: true }); return; }
            pvBusy = true;
            try { p.currentTime = clamp(t, 0, Math.max(0, (p.duration || t) - 0.05)); } catch (_) { pvBusy = false; }
        }
        function pvRelease() {
            clearTimeout(pvTimer);
            if (pv) { try { pv.pause(); pv.removeAttribute("src"); pv.load(); } catch (_) { /* already gone */ } pv = null; }
            pvBusy = false; pvTime = -1;
        }
        function fracFromEvent(e) {
            const r = el.track.getBoundingClientRect();
            return r.width ? clamp((e.clientX - r.left) / r.width, 0, 1) : 0;
        }
        function hover(e) {
            const d = dur(); if (!d) return;
            const fr = fracFromEvent(e), t = fr * d;
            setHidden(el.bubble, false);
            const r = el.tl.getBoundingClientRect();
            const bw = 172;
            el.bubble.style.left = `${clamp(fr * r.width - bw / 2, 0, Math.max(0, r.width - bw))}px`;
            bubbleTxt.textContent = timeMode() === "frames" ? `frame ${frameOf(t)}` : fmt(t);
            if (!pvTimer) pvTimer = setTimeout(() => { pvTimer = 0; if (isOpen) pvRequest(t); }, 70);
            pvTime = t;
        }

        // ---------- listeners ----------
        on(video, "play", syncPlay);
        on(video, "pause", syncPlay);
        on(video, "ended", syncPlay);
        on(video, "timeupdate", syncTime);
        on(video, "seeked", syncTime);
        on(video, "progress", syncTime);
        on(video, "volumechange", syncVolume);
        on(video, "ratechange", syncSpeed);
        on(video, "durationchange", () => { syncTime(); syncAB(); });
        on(video, "loadedmetadata", () => { syncTime(); renderInfo(); fitBar(); log(`Loaded ${(opts.getName && opts.getName()) || "video"}: ${video.videoWidth}x${video.videoHeight}, ${fmt(dur())}, assumed ${fps()} fps.`); });
        on(video, "loadeddata", () => { ambient(); });
        on(video, "error", () => {
            if (!isOpen) return;
            const e = video.error;
            warn("The video could not be played:", e && e.code, e && e.message);
            showMsg("This video could not be played");
        });
        on(video, "waiting", () => root.classList.add("busy"));
        on(video, "playing", () => { root.classList.remove("busy"); showMsg(""); });
        on(video, "canplay", () => root.classList.remove("busy"));

        // click on the picture = play/pause (ignoring drags and double-clicks, which zoom/reset)
        on(video, "pointerdown", (e) => { downPos = { x: e.clientX, y: e.clientY }; });
        on(video, "click", (e) => {
            if (!isOpen) return;
            if (downPos && Math.hypot(e.clientX - downPos.x, e.clientY - downPos.y) > 5) return;
            clearTimeout(clickTimer);
            clickTimer = setTimeout(toggle, 230);
        });
        on(video, "dblclick", () => { clearTimeout(clickTimer); });
        on(host, "pointermove", () => wake());
        on(host, "pointerdown", () => wake());
        on(host, "mouseleave", () => { hoverBar = false; wake(); });

        // keep the viewer's own zoom / pan / swipe handlers off the controls
        ["wheel", "pointerdown", "mousedown", "dblclick", "touchstart", "contextmenu"].forEach((ty) => {
            on(root, ty, (e) => { if (e.target.closest(".ahp-bar,.ahp-pop,.ahp-sound")) e.stopPropagation(); }, { passive: ty !== "wheel" ? true : false });
        });
        on(el.bar, "pointerenter", () => { hoverBar = true; wake(); });
        on(el.bar, "pointerleave", () => { hoverBar = false; wake(); });
        // mouse clicks must not leave a button focused (Space would then press it a second time)
        on(root, "mousedown", (e) => { if (e.target.closest("button,.ahp-tl")) e.preventDefault(); });

        on(el.play, "click", toggle);
        on(el.fb, "click", () => stepFrame(-1));
        on(el.ff, "click", () => stepFrame(1));
        on(el.time, "click", () => { lsSet(LS.tmode, timeMode() === "time" ? "frames" : "time"); syncTime(); });
        on(el.mute, "click", () => setMuted(!(video.muted || video.volume === 0)));
        on(el.vol, "input", () => setVolume(Number(el.vol.value)));
        on(el.vol, "keydown", (e) => { if (/^Arrow/.test(e.key)) e.stopPropagation(); });
        on(el.speed, "click", () => { const open = el.speedMenu.hidden; closePops(open ? el.speedMenu : null); if (open) { syncSpeed(); setHidden(el.speedMenu, false); placePop(el.speedMenu, el.speed); } el.speed.setAttribute("aria-expanded", String(open)); wake(); });
        on(el.speedMenu, "click", (e) => { const b = e.target.closest(".ahp-sp"); if (!b) return; setSpeed(Number(b.dataset.s)); closePops(null); wake(); });
        on(el.loop, "click", () => { video.loop = !video.loop; lsSet(LS.loop, video.loop ? "1" : "0"); syncLoop(); });
        on(el.ab, "click", abClick);
        on(el.snap, "click", saveFrame);
        on(el.extend, "click", () => {
            video.pause();
            if (typeof opts.onExtendFrame === "function") {
                opts.onExtendFrame(video.currentTime || 0, showMsg);
            } else {
                showMsg("Extend frame unavailable");
                clearTimeout(self._msgT); self._msgT = setTimeout(() => showMsg(""), 1400);
            }
        });
        function renderGradeMenu() {
            if (el.gradeMenu.childElementCount) return;
            el.gradeMenu.innerHTML = GRADE_PRESETS.map((g) =>
                `<button type="button" role="menuitem" class="ahp-gd" data-g="${g.id}">${g.label}</button>`
            ).join("");
        }
        on(el.grade, "click", () => {
            const open = el.gradeMenu.hidden;
            closePops(open ? el.gradeMenu : null);
            if (open) {
                renderGradeMenu();
                setHidden(el.gradeMenu, false);
                placePop(el.gradeMenu, el.grade);
            }
            el.grade.setAttribute("aria-expanded", String(open));
            wake();
        });
        on(el.gradeMenu, "click", (e) => {
            const b = e.target.closest(".ahp-gd");
            if (!b) return;
            const presetId = b.dataset.g || "";
            const label = b.textContent || presetId;
            closePops(null);
            wake();
            if (typeof opts.onApplyGrade === "function") {
                opts.onApplyGrade(presetId, label, showMsg);
            } else {
                showMsg("Color grading unavailable");
                clearTimeout(self._msgT); self._msgT = setTimeout(() => showMsg(""), 1400);
            }
        });
        on(el.infoBtn, "click", () => { const open = el.info.hidden; closePops(open ? el.info : null); if (open) { renderInfo(); setHidden(el.info, false); placePop(el.info, el.infoBtn); } el.infoBtn.setAttribute("aria-expanded", String(open)); wake(); });
        on(el.help, "click", () => toggleSheet());
        on(el.sheet, "click", () => toggleSheet(false));
        on(el.fs, "click", () => { if (opts.onFullscreen) opts.onFullscreen(); setTimeout(syncFs, 250); setTimeout(syncFs, 900); });
        on(document, "fullscreenchange", syncFs);
        on(window, "resize", fitBar);
        on(el.sound, "click", () => { setMuted(false); if (video.volume === 0) setVolume(0.8); log("The user turned the sound on with the 'Tap for sound' chip."); });
        // dismiss popovers when clicking elsewhere on the controls' host
        const dismissPops = (e) => { if (!e.target.closest(".ahp-pop,.ahp-infobtn,.ahp-speed,.ahp-grade,.ahp-help")) closePops(null); };
        on(host, "click", dismissPops);
        // a bar placed outside the host no longer bubbles through root / host: give it the same two rules
        if (slot) {
            on(slot, "click", dismissPops);
            on(slot, "mousedown", (e) => { if (e.target.closest("button,.ahp-tl")) e.preventDefault(); });
        }

        // timeline: click / drag to seek, hover bubble with a frame preview, keyboard
        on(el.tl, "pointerdown", (e) => {
            if (e.button !== 0 || !dur()) return;
            scrubbing = true; wasPlayingScrub = !video.paused;
            if (wasPlayingScrub) video.pause();
            try { el.tl.setPointerCapture(e.pointerId); } catch (_) { /* capture not supported */ }
            el.tl.classList.add("drag");
            seek(fracFromEvent(e) * dur());
            hover(e);
        });
        on(el.tl, "pointermove", (e) => {
            hover(e);
            if (scrubbing) seek(fracFromEvent(e) * dur());
        });
        const endScrub = (e) => {
            if (!scrubbing) return;
            scrubbing = false; el.tl.classList.remove("drag");
            try { el.tl.releasePointerCapture(e.pointerId); } catch (_) { /* already released */ }
            if (wasPlayingScrub) { const pr = video.play(); if (pr && pr.catch) pr.catch(() => {}); }
            wake();
            busyChanged();
        };
        on(el.tl, "pointerup", endScrub);
        on(el.tl, "pointercancel", endScrub);
        on(el.tl, "pointerleave", () => { if (!scrubbing) setHidden(el.bubble, true); });
        on(el.tl, "keydown", (e) => {
            const big = e.shiftKey ? 5 : 1;
            let used = true;
            if (e.key === "ArrowLeft") seek(video.currentTime - big);
            else if (e.key === "ArrowRight") seek(video.currentTime + big);
            else if (e.key === "Home") seek(0);
            else if (e.key === "End") seek(dur());
            else used = false;
            if (used) { e.preventDefault(); e.stopPropagation(); }   // arrows on the slider must not change the item
        });

        function toggleSheet(force) {
            const open = force === undefined ? el.sheet.hidden : !!force;
            closePops(open ? el.sheet : null);
            setHidden(el.sheet, !open);
            el.help.setAttribute("aria-expanded", String(open));
            wake();
        }

        // ---------- keyboard (called by the page's own key handler) ----------
        // `reserved` (opts.reserved) lists keys the host page already uses (Quick Review uses K for Keep).
        this.handleKey = function (e) {
            if (!isOpen) return false;
            if (e.ctrlKey || e.metaKey || e.altKey) return false;
            const k = e.key, kl = String(k).toLowerCase(), code = e.code;
            const reserved = opts.reserved || [];
            const use = (fn) => { e.preventDefault(); wake(); fn(); return true; };
            if (k === " " && !reserved.includes(" ")) return use(toggle);
            if (kl === "k" && !e.shiftKey && !reserved.includes("k")) return use(toggle);
            if (k === ",") return use(() => stepFrame(-1));
            if (k === ".") return use(() => stepFrame(1));
            if (kl === "j" && !reserved.includes("j")) return use(() => seek(video.currentTime - 2));
            if (kl === "l" && !reserved.includes("l")) return use(() => seek(video.currentTime + 2));
            if (code === "BracketLeft" && e.shiftKey) return use(setA);
            if (code === "BracketRight" && e.shiftKey) return use(setB);
            if (code === "BracketLeft") return use(() => stepSpeed(-1));
            if (code === "BracketRight") return use(() => stepSpeed(1));
            if (k === "Home") return use(() => seek(0));
            if (k === "End") return use(() => seek(dur()));
            if (kl === "m" && e.shiftKey) return use(() => setMuted(!(video.muted || video.volume === 0)));
            if (k === "?") return use(() => toggleSheet());
            return false;
        };

        // ---------- public API ----------
        this.open = function (src, meta) {
            const my = ++token;
            isOpen = true;
            abA = abB = null; audioState = "unknown"; fallbackMuted = false;
            closePops(null); showMsg(""); root.classList.remove("idle", "busy");
            video.style.cursor = "";
            pvRelease();
            setHidden(root, false);
            if (slot) setHidden(slot, false);
            video.controls = false; video.removeAttribute("controls");
            const savedVol = parseFloat(lsGet(LS.vol, "0.8"));
            video.volume = (isFinite(savedVol) && savedVol > 0) ? clamp(savedVol, 0, 1) : 0.8;  // a saved 0 would be a silent "sound on"
            const savedMuted = false;                      // user decision 2026-12-20: sound ON at every open
            video.muted = false;                           // (volume is remembered; mute lasts only for this clip)
            video.loop = lsGet(LS.loop, "1") !== "0";
            const sp = parseFloat(lsGet(LS.speed, "1"));
            video.playbackRate = SPEEDS.includes(sp) ? sp : 1;
            syncVolume(); syncSpeed(); syncLoop(); syncAB(); syncFs(); syncTime();
            if (src) video.src = src;
            const pr = video.play();
            if (pr && pr.catch) pr.catch((err) => {
                if (my !== token) return;                  // another item opened meanwhile
                if (err && err.name === "AbortError") return;
                if (err && err.name === "NotAllowedError" && !video.muted) {
                    warn("The window blocked autoplay with sound; playing muted and showing 'Tap for sound'.");
                    fallbackMuted = true; video.muted = true; syncVolume();
                    setHidden(el.sound, false);
                    const p2 = video.play(); if (p2 && p2.catch) p2.catch((e2) => warn("Muted autoplay also failed:", e2 && e2.name, e2 && e2.message));
                } else warn("Autoplay failed:", err && err.name, err && err.message);
            });
            log(`Opened ${(meta && meta.name) || (opts.getName && opts.getName()) || "video"}: volume ${video.volume.toFixed(2)}, ${savedMuted ? "muted (the user muted earlier)" : "sound on"}, speed ${video.playbackRate}x, loop ${video.loop ? "on" : "off"}.`);
            wake();
        };
        this.close = function () {
            if (!isOpen && root.hidden) return;
            token++;
            isOpen = false;
            clearTimeout(clickTimer); clearTimeout(idleTimer);
            if (raf) { cancelAnimationFrame(raf); raf = 0; }
            try { video.pause(); video.removeAttribute("src"); video.load(); } catch (_) { /* nothing to release */ }
            pvRelease();
            closePops(null); setHidden(el.sound, true); setHidden(el.bubble, true); showMsg("");
            video.style.cursor = "";
            setHidden(root, true);
            if (slot) setHidden(slot, true);
            scrubbing = false;
        };
        this.isOpen = () => isOpen;
        this.isBusy = () => isOpen && (scrubbing || !allPopsClosed()); // a popover is open or the timeline is being dragged
        this.togglePlay = toggle;
        this.wake = wake;
        this.layout = fitBar;
        this.videoInfo = () => (isOpen ? infoRows() : []);
        // the slotted bar changes width with the page: put the timeline knob back where it belongs
        const barRo = (slot && window.ResizeObserver) ? new ResizeObserver(() => { if (isOpen) syncTime(); }) : null;
        if (barRo) barRo.observe(el.bar);
        this.destroy = function () {
            this.close();
            L.forEach(([t, ty, fn, o]) => { try { t.removeEventListener(ty, fn, o); } catch (_) { /* already removed */ } });
            L.length = 0;
            if (barRo) barRo.disconnect();
            if (slot) el.bar.remove(); // the slot itself (and the host's other buttons) stay
            root.remove();
            instances.delete(video);
        };
        this.refreshInfo = function () { if (isOpen) { syncTime(); if (!el.info.hidden) renderInfo(); } };
    }

    window.AHPlayer = { attach, get: (v) => instances.get(v) || null };
})();

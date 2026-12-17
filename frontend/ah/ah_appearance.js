/* AFTER HOURS appearance (2026-12-17): backgrounds (4 drawn presets + the user's own
 * pictures), slideshow, Day/Night theme (Auto = measured from the background), an accent
 * colour taken from the background, the Classic-look switch, and the Appearance card at the
 * top of the System view. Settings live on the server (backend/appearance.py ->
 * appearance.json next to the exe); a small copy is cached in localStorage so the next
 * start paints the right colours before the server answers.
 * Logs: "[Shell] [Appearance] ..." through the app's log() helper.
 */
(function () {
    "use strict";
    const AH = window.AH;
    if (!AH || window.__ahAppearance) return;
    window.__ahAppearance = true;
    const html = document.documentElement;
    const $ = (id) => document.getElementById(id);
    const alog = (m, l) => AH.log("[Appearance] " + m, l);
    const reduced = () => !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);

    const PRESETS = [
        { name: "Velvet", theme: "dark", base: "radial-gradient(110% 90% at 72% 28%, #8a2344 0%, #3f0d22 45%, #14050c 100%)", c1: "#a3324f", c2: "#5c1229", c3: "#24060f", hl: "#ffb7c5", accent: "#F4A9B8", accent2: "#F7D3B0", bokeh: "255,190,205" },
        { name: "Candlelight", theme: "dark", base: "radial-gradient(80% 75% at 76% 58%, #e8964f 0%, #86391b 36%, #1c0907 82%)", c1: "#b0552a", c2: "#5d2310", c3: "#1a0805", hl: "#ffd6a0", accent: "#F2C28C", accent2: "#F4A9B8", bokeh: "255,206,140" },
        { name: "Neon", theme: "dark", base: "linear-gradient(135deg, #10051c 0%, #3a0a46 42%, #9c1460 76%, #f04b8a 100%)", c1: "#6b1a7a", c2: "#2c0a3d", c3: "#0d0418", hl: "#ff7fbf", accent: "#FF6FAE", accent2: "#9B8CFF", bokeh: "255,120,200" },
        { name: "Ivory silk", theme: "light", base: "radial-gradient(120% 100% at 28% 18%, #fffaf6 0%, #f5e3d8 52%, #e3c1b0 100%)", c1: "#ecccbd", c2: "#d8a995", c3: "#c48a76", hl: "#ffffff", accent: "#9E2F4A", accent2: "#C26A4A", bokeh: "255,255,255" },
    ];
    const DOTS = [[78, 22, 90, .35], [86, 40, 46, .5], [64, 14, 30, .45], [92, 18, 60, .25], [70, 48, 22, .55], [58, 30, 70, .18], [96, 58, 36, .4], [82, 66, 120, .12], [50, 10, 18, .5], [74, 8, 50, .3]];
    const DEFAULT_PART = { bg: { kind: "preset", preset: 0, file: "" }, theme: "auto", accent: "auto", slideshow: { on: false, seconds: 20 } };

    let S = { app: JSON.parse(JSON.stringify(DEFAULT_PART)), pane: JSON.parse(JSON.stringify(DEFAULT_PART)), sync: true, app_icon: "silk" };
    let BGS = [];
    let measured = null;       // { file, lum, accent } for the current picture
    let slideTimer = 0;
    let layerSeq = 0;

    function part() { return S.app; }
    function mergeDefaults(p) {
        const d = JSON.parse(JSON.stringify(DEFAULT_PART));
        p = p || {};
        d.bg = Object.assign(d.bg, p.bg || {});
        d.theme = p.theme || d.theme;
        d.accent = p.accent || d.accent;
        d.slideshow = Object.assign(d.slideshow, p.slideshow || {});
        return d;
    }

    // ------------------------------------------------------------- colour maths
    function hexToRgb(h) { h = h.replace("#", ""); if (h.length === 3) h = h.split("").map((c) => c + c).join(""); const n = parseInt(h, 16); return [(n >> 16) & 255, (n >> 8) & 255, n & 255]; }
    function rgbToHex(r, g, b) { return "#" + [r, g, b].map((v) => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, "0")).join(""); }
    function rgbToHsl(r, g, b) {
        r /= 255; g /= 255; b /= 255;
        const mx = Math.max(r, g, b), mn = Math.min(r, g, b); let h = 0, s = 0; const l = (mx + mn) / 2;
        if (mx !== mn) {
            const d = mx - mn; s = l > 0.5 ? d / (2 - mx - mn) : d / (mx + mn);
            if (mx === r) h = (g - b) / d + (g < b ? 6 : 0); else if (mx === g) h = (b - r) / d + 2; else h = (r - g) / d + 4;
            h /= 6;
        }
        return [h, s, l];
    }
    function hslToRgb(h, s, l) {
        if (s === 0) { const v = l * 255; return [v, v, v]; }
        const q = l < 0.5 ? l * (1 + s) : l + s - l * s, p = 2 * l - q;
        const f = (t) => { if (t < 0) t += 1; if (t > 1) t -= 1; if (t < 1 / 6) return p + (q - p) * 6 * t; if (t < 1 / 2) return q; if (t < 2 / 3) return p + (q - p) * (2 / 3 - t) * 6; return p; };
        return [f(h + 1 / 3) * 255, f(h) * 255, f(h - 1 / 3) * 255];
    }
    function relLum(r, g, b) { const c = [r, g, b].map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }); return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]; }
    function contrast(a, b) { const la = relLum(...a), lb = relLum(...b); return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05); }
    // keep the accent readable: light on the dark glass, deep on the light glass
    function readable(hex, theme) {
        const [r, g, b] = hexToRgb(hex);
        let [h, s, l] = rgbToHsl(r, g, b);
        if (theme === "dark") { l = Math.max(0.64, Math.min(0.84, l)); s = Math.max(0.35, s); }
        else { l = Math.max(0.26, Math.min(0.4, l)); s = Math.max(0.4, s); }
        return rgbToHex(...hslToRgb(h, Math.min(1, s), l));
    }

    // ---------------------------------------------------------------- measuring
    function measure(img) {
        const W = 64, H = 36;
        const c = document.createElement("canvas"); c.width = W; c.height = H;
        const ctx = c.getContext("2d", { willReadFrequently: true });
        ctx.drawImage(img, 0, 0, W, H);
        const d = ctx.getImageData(0, 0, W, H).data;
        let lum = 0, n = 0; const bins = new Array(12).fill(0).map(() => ({ w: 0, r: 0, g: 0, b: 0 }));
        for (let i = 0; i < d.length; i += 4) {
            const r = d[i], g = d[i + 1], b = d[i + 2];
            lum += (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255; n++;
            const [h, s, l] = rgbToHsl(r, g, b);
            if (s < 0.28 || l < 0.18 || l > 0.9) continue;
            const w = s * (1 - Math.abs(l - 0.55));
            const k = Math.min(11, Math.floor(h * 12));
            bins[k].w += w; bins[k].r += r * w; bins[k].g += g * w; bins[k].b += b * w;
        }
        let best = null;
        bins.forEach((b) => { if (b.w > 0 && (!best || b.w > best.w)) best = b; });
        const accent = best && best.w > 0.5 ? rgbToHex(best.r / best.w, best.g / best.w, best.b / best.w) : null;
        return { lum: lum / Math.max(1, n), accent };
    }
    function measureFile(name) {
        return new Promise((resolve) => {
            if (measured && measured.file === name) return resolve(measured);
            const img = new Image();
            img.onload = () => {
                try { const m = measure(img); measured = { file: name, lum: m.lum, accent: m.accent }; }
                catch (e) { measured = { file: name, lum: 0.3, accent: null }; alog("Could not measure the picture: " + (e && e.message || e), "warn"); }
                resolve(measured);
            };
            img.onerror = () => resolve({ file: name, lum: 0.3, accent: null, failed: true });
            img.src = fileUrl(name);
        });
    }
    function fileUrl(name) { return "/api/appearance/background/" + encodeURIComponent(name); }

    // ------------------------------------------------------------------ theming
    async function applyTheme(reason) {
        const a = part();
        const preset = a.bg.kind === "preset" ? PRESETS[(a.bg.preset || 0) % PRESETS.length] : null;
        let lum = null, imgAccent = null;
        if (!preset) { const m = await measureFile(a.bg.file); lum = m.lum; imgAccent = m.accent; }
        const bgTheme = preset ? preset.theme : (lum > 0.55 ? "light" : "dark");
        const theme = a.theme === "day" ? "light" : a.theme === "night" ? "dark" : bgTheme;
        let accent;
        if (preset) {
            accent = a.accent === "off" ? (theme === "dark" ? "#F4A9B8" : "#9E2F4A")
                : theme === "light" && preset.theme === "dark" ? "#9E2F4A" : theme === "dark" && preset.theme === "light" ? "#F4A9B8" : preset.accent;
        } else if (a.accent === "off" || !imgAccent) accent = theme === "dark" ? "#F4A9B8" : "#9E2F4A";
        else accent = imgAccent;
        accent = readable(accent, theme);
        const rgb = hexToRgb(accent);
        const [h, s, l] = rgbToHsl(...rgb);
        const accent2 = preset && accent.toLowerCase() === preset.accent.toLowerCase() ? preset.accent2 : rgbToHex(...hslToRgb((h + 0.07) % 1, s, Math.min(0.85, Math.max(0.3, l + (theme === "dark" ? 0.08 : -0.04)))));
        const textOnAccent = contrast(rgb, [42, 14, 24]) >= contrast(rgb, [255, 246, 242]) ? "#2A0E18" : "#FFF6F2";
        const T = theme === "dark"
            ? { "--glass": "rgba(30,8,18,0.32)", "--glass2": "rgba(26,6,15,0.62)", "--line": "rgba(255,214,200,0.16)", "--text": "#FBEFEA", "--dim": "rgba(251,239,234,0.74)", "--dim2": "rgba(251,239,234,0.5)", "--hover": "rgba(255,220,210,0.09)", "--field": "rgba(255,228,218,0.08)", "--ah-base": "#14050c", "--ah-shadow": "rgba(10,0,6,0.26)", "--bg-0": "#14050c", "--bg-1": "#1c0a13", "--glass-strong": "rgba(255,220,210,0.13)", "--border-bright": "rgba(255,214,200,0.3)", "--danger": "#ff8a9a", "--warn": "#f2c28c" }
            : { "--glass": "rgba(255,246,240,0.42)", "--glass2": "rgba(255,248,244,0.78)", "--line": "rgba(110,30,55,0.13)", "--text": "#2A0E18", "--dim": "rgba(42,14,24,0.72)", "--dim2": "rgba(42,14,24,0.5)", "--hover": "rgba(110,30,55,0.07)", "--field": "rgba(110,30,55,0.06)", "--ah-base": "#f5e3d8", "--ah-shadow": "rgba(80,20,40,0.14)", "--bg-0": "#fff6f0", "--bg-1": "#fff1ea", "--glass-strong": "rgba(110,30,55,0.1)", "--border-bright": "rgba(110,30,55,0.28)", "--danger": "#b3263f", "--warn": "#9a5a12" };
        const vars = Object.assign({}, T, { "--accent": accent, "--accent2": accent2, "--accent-rgb": rgb.join(", "), "--accentText": textOnAccent, "--accent-dim": `rgba(${rgb.join(",")},0.16)`, "--danger-dim": theme === "dark" ? "rgba(255,138,154,0.14)" : "rgba(179,38,63,0.1)" });
        for (const k in vars) html.style.setProperty(k, vars[k]);
        html.classList.toggle("ah-day", theme === "light");
        html.style.colorScheme = theme === "light" ? "light" : "dark";
        try { localStorage.setItem("ahVars", JSON.stringify({ vars, day: theme === "light" })); } catch (e) { /* ignore */ }
        const what = preset ? `preset ${preset.name}` : `picture ${a.bg.file} (brightness ${lum.toFixed(2)})`;
        alog(`Theme ${a.theme === "auto" ? "auto-picked" : "set"}: ${theme === "light" ? "Day" : "Night"} for ${what}; accent ${accent}${a.accent === "off" ? " (default, accent-from-background is off)" : ""}${reason ? " [" + reason + "]" : ""}.`);
        renderCard();
    }

    // --------------------------------------------------------------- background
    function buildPresetLayer(p) {
        const d = document.createElement("div");
        d.className = "ah-bglayer";
        d.style.background = p.base;
        const ns = "http://www.w3.org/2000/svg";
        const svg = document.createElementNS(ns, "svg");
        svg.setAttribute("viewBox", "0 0 1920 1080"); svg.setAttribute("preserveAspectRatio", "xMidYMid slice"); svg.setAttribute("aria-hidden", "true");
        [["M1180 0 C 1290 210, 1520 280, 1920 190 L1920 0 Z", p.c2, ".55"], ["M0 640 C 320 520, 560 820, 960 700 S 1560 420, 1920 560 L1920 1080 L0 1080 Z", p.c1, ".6"],
            ["M0 770 C 380 670, 700 990, 1120 850 S 1700 650, 1920 770 L1920 1080 L0 1080 Z", p.c2, ".75"], ["M0 910 C 420 830, 820 1070, 1240 970 S 1760 870, 1920 950 L1920 1080 L0 1080 Z", p.c3, ".92"]].forEach(([dd, fill, op]) => {
            const path = document.createElementNS(ns, "path"); path.setAttribute("d", dd); path.setAttribute("fill", fill); path.setAttribute("opacity", op); svg.appendChild(path);
        });
        const hl = document.createElementNS(ns, "path");
        hl.setAttribute("d", "M0 650 C 320 530, 560 830, 960 710 S 1560 430, 1920 570"); hl.setAttribute("fill", "none"); hl.setAttribute("stroke", p.hl); hl.setAttribute("stroke-width", "3"); hl.setAttribute("opacity", ".55");
        svg.appendChild(hl);
        d.appendChild(svg);
        DOTS.forEach(([x, y, r, a]) => {
            const o = document.createElement("div"); o.className = "ah-bokeh";
            o.style.cssText = `left:${x}%;top:${y}%;width:${r}px;height:${r}px;background:radial-gradient(circle, rgba(${p.bokeh},${a}) 0%, rgba(${p.bokeh},${a * 0.4}) 45%, transparent 70%)`;
            d.appendChild(o);
        });
        return d;
    }
    function applyBackground(reason) {
        const host = $("ah-bg");
        if (!host) return;
        const a = part();
        let layer;
        if (a.bg.kind === "file" && a.bg.file) {
            layer = document.createElement("div");
            layer.className = "ah-bglayer";
            layer.style.backgroundImage = `url("${fileUrl(a.bg.file)}")`;
        } else layer = buildPresetLayer(PRESETS[(a.bg.preset || 0) % PRESETS.length]);
        const seq = ++layerSeq;
        layer.dataset.seq = String(seq);
        host.appendChild(layer);
        const old = Array.from(host.querySelectorAll(".ah-bglayer")).filter((n) => n !== layer);
        const show = () => {
            if (seq !== layerSeq) { layer.remove(); return; }
            void layer.offsetWidth;
            layer.classList.add("on");
            setTimeout(() => old.forEach((n) => n.remove()), reduced() ? 0 : 1400);
        };
        if (a.bg.kind === "file") { const im = new Image(); im.onload = show; im.onerror = () => { alog(`Background file ${a.bg.file} could not be loaded; keeping the old background.`, "warn"); layer.remove(); }; im.src = fileUrl(a.bg.file); }
        else show();
        try { localStorage.setItem("ahBg", JSON.stringify(a.bg)); } catch (e) { /* ignore */ }
        alog(`Background ${a.bg.kind === "file" ? "picture " + a.bg.file : "preset " + PRESETS[(a.bg.preset || 0) % PRESETS.length].name} shown${reason ? " [" + reason + "]" : ""}.`);
        return applyTheme(reason);
    }

    // ------------------------------------------------------------------- server
    async function save(patch, label) {
        if (S.sync) S.pane = JSON.parse(JSON.stringify(S.app));
        const body = Object.assign({ app: S.app, pane: S.pane, sync: S.sync }, patch || {});
        try {
            const r = await fetch("/api/appearance", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
            if (!r.ok) throw new Error("HTTP " + r.status);
            const j = await r.json();
            if (j && j.backgrounds) BGS = j.backgrounds;
            if (label) alog("Saved: " + label + ".");
        } catch (e) { alog("Could not save the appearance settings: " + (e && e.message || e), "error"); AH.toast("Could not save the appearance settings", "error"); }
    }
    async function upload(blob, name) {
        const r = await fetch("/api/appearance/background?name=" + encodeURIComponent(name || "background"), { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: blob });
        if (!r.ok) { let d = ""; try { d = (await r.json()).detail; } catch (e) { /* ignore */ } throw new Error(d || "HTTP " + r.status); }
        const j = await r.json();
        BGS = j.backgrounds || BGS;
        return j.name;
    }
    async function useFile(name, reason) {
        S.app.bg = { kind: "file", preset: S.app.bg.preset || 0, file: name };
        measured = null;
        await save(null, "background picture " + name);
        await applyBackground(reason);
    }
    AH.setBackgroundFromBlob = async function (blob, name) {
        try {
            const saved = await upload(blob, name);
            alog(`Uploaded a background picture as ${saved} (${Math.round(blob.size / 1024)} KB).`);
            await useFile(saved, "uploaded");
            AH.toast("Background set");
        } catch (e) { alog("Background upload failed: " + (e && e.message || e), "error"); AH.toast("Could not set the background: " + (e && e.message || e), "error"); }
    };

    // ---------------------------------------------------------------- slideshow
    function pool() { return BGS.length ? BGS.map((f) => ({ kind: "file", file: f })) : PRESETS.map((p, i) => ({ kind: "preset", preset: i })); }
    function stopSlides() { clearInterval(slideTimer); slideTimer = 0; }
    function startSlides() {
        stopSlides();
        const ss = part().slideshow;
        if (!ss.on) return;
        const secs = Math.max(5, Number(ss.seconds) || 20);
        slideTimer = setInterval(() => {
            if (reduced() || document.hidden || !AH.isOn()) return;
            const p = pool(); if (p.length < 2) return;
            const cur = part().bg;
            let i = p.findIndex((x) => x.kind === cur.kind && (x.kind === "file" ? x.file === cur.file : x.preset === cur.preset));
            const nx = p[(i + 1) % p.length];
            S.app.bg = nx.kind === "file" ? { kind: "file", preset: cur.preset || 0, file: nx.file } : { kind: "preset", preset: nx.preset, file: "" };
            measured = null;
            alog(`Slideshow advanced to ${nx.kind === "file" ? nx.file : PRESETS[nx.preset].name}.`);
            applyBackground("slideshow");
        }, secs * 1000);
        alog(`Slideshow running: a new background every ${secs} s${reduced() ? " (paused: reduced motion is on)" : ""}.`);
    }

    // ------------------------------------------------------------ Appearance card
    function ensureCard() {
        let card = $("ah-appearance-card");
        if (card) return card;
        const view = $("view-system");
        if (!view) return null;
        card = document.createElement("div");
        card.className = "glass card";
        card.id = "ah-appearance-card";
        view.insertBefore(card, view.firstChild);
        card.addEventListener("click", onCardClick);
        card.addEventListener("change", onCardChange);
        return card;
    }
    function esc(s) { return String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }
    function renderCard() {
        const card = ensureCard();
        if (!card) return;
        const a = part();
        const on = AH.isOn();
        const sw = PRESETS.map((p, i) => `<button type="button" class="ah-sw${a.bg.kind === "preset" && (a.bg.preset || 0) === i ? " on" : ""}" id="ah-ap-preset-${i}" data-preset="${i}" aria-label="Use the ${esc(p.name)} background" style="background:${p.base}"><span>${esc(p.name)}</span></button>`).join("");
        const files = BGS.map((f, i) => `<div class="ah-sw-wrap"><button type="button" class="ah-sw${a.bg.kind === "file" && a.bg.file === f ? " on" : ""}" id="ah-ap-file-${i}" data-file="${esc(f)}" aria-label="Use your picture ${esc(f)}" style="background-image:url('${fileUrl(f)}')"><span>Mine ${i + 1}</span></button><button type="button" class="ah-sw-del" id="ah-ap-del-${i}" data-del="${esc(f)}" aria-label="Delete the saved picture ${esc(f)}">&#10005;</button></div>`).join("");
        const seg = (id, cur, items) => `<div class="ah-seg" role="group">${items.map(([v, l]) => `<button type="button" id="ah-ap-${id}-${v}" data-${id}="${v}" class="${cur === v ? "on" : ""}" aria-pressed="${cur === v}">${l}</button>`).join("")}</div>`;
        const secs = [10, 20, 30, 60, 120, 300];
        const curSecs = Number(a.slideshow.seconds) || 20;
        if (!secs.includes(curSecs)) secs.push(curSecs);
        card.innerHTML =
            `<div class="card-title-row"><h2 class="card-title"><span class="title-accent"></span>Appearance</h2></div>` +
            `<label class="toggle-row" for="ah-ap-classic"><input type="checkbox" id="ah-ap-classic" ${on ? "" : "checked"}><span class="toggle-label">Classic look (the old screens, exactly as before)</span></label>` +
            `<div class="ah-full">` +
            `<div class="ah-ap-row"><span class="ah-ap-label">Background</span><div class="ah-swatches" id="ah-ap-swatches">${sw}${files}</div></div>` +
            `<div class="ah-ap-row"><span class="ah-ap-label"></span><button type="button" class="btn btn-small" id="ah-ap-choose">Choose an image file\u2026</button><button type="button" class="btn btn-small" id="ah-ap-gallery">Use a gallery image</button><input type="file" id="ah-ap-file" accept="image/png,image/jpeg,image/webp,image/gif" hidden></div>` +
            `<div class="ah-ap-row"><span class="ah-ap-label">Slideshow</span><label class="toggle-row" for="ah-ap-slide" style="margin:0"><input type="checkbox" id="ah-ap-slide" ${a.slideshow.on ? "checked" : ""}><span class="toggle-label">Change the background automatically</span></label>` +
            `<select class="input ah-sel" id="ah-ap-secs" aria-label="Slideshow interval" style="width:auto">${secs.sort((x, y) => x - y).map((s) => `<option value="${s}" ${s === curSecs ? "selected" : ""}>every ${s >= 60 ? s / 60 + " min" : s + " s"}</option>`).join("")}</select></div>` +
            `<div class="ah-ap-note">The slideshow cycles your saved pictures (or the four drawn backgrounds if you have none). It pauses when your system asks for reduced motion.</div>` +
            `<div class="ah-ap-row"><span class="ah-ap-label">Theme</span>${seg("theme", a.theme, [["auto", "Auto"], ["day", "Day"], ["night", "Night"]])}<span class="ah-ap-note" style="margin:0">Auto follows the brightness of the background.</span></div>` +
            `<div class="ah-ap-row"><span class="ah-ap-label">Accent</span><label class="toggle-row" for="ah-ap-accent" style="margin:0"><input type="checkbox" id="ah-ap-accent" ${a.accent === "off" ? "" : "checked"}><span class="toggle-label">Accent colour from the background</span></label><span class="ah-accent-chip" title="Current accent colour"></span></div>` +
            `<div class="ah-ap-row"><span class="ah-ap-label">Antigravity pane</span><label class="toggle-row" for="ah-ap-sync" style="margin:0"><input type="checkbox" id="ah-ap-sync" ${S.sync ? "checked" : ""}><span class="toggle-label">Use the same background in the Antigravity pane</span></label></div>` +
            `</div>`;
        const ab = card.querySelector(".ah-accent-chip"); if (ab) ab.removeAttribute("title");
        card.querySelectorAll(".ah-full").forEach((n) => { n.style.display = on ? "" : "none"; });
    }
    function onCardClick(e) {
        const t = e.target.closest("button");
        if (!t) return;
        if (t.dataset.preset != null) { S.app.bg = { kind: "preset", preset: Number(t.dataset.preset), file: S.app.bg.file || "" }; measured = null; save(null, "background preset " + PRESETS[Number(t.dataset.preset)].name); applyBackground("chosen in Appearance"); }
        else if (t.dataset.file) useFile(t.dataset.file, "chosen in Appearance");
        else if (t.dataset.del) {
            const f = t.dataset.del;
            fetch("/api/appearance/background/" + encodeURIComponent(f), { method: "DELETE" }).then((r) => r.json()).then(async (j) => {
                BGS = j.backgrounds || []; alog("Deleted the saved picture " + f + ".");
                if (S.app.bg.kind === "file" && S.app.bg.file === f) { S.app.bg = { kind: "preset", preset: 0, file: "" }; await save(null, "back to preset Velvet"); await applyBackground("picture deleted"); } else renderCard();
            }).catch((err) => alog("Delete failed: " + (err && err.message || err), "error"));
        }
        else if (t.id === "ah-ap-choose") $("ah-ap-file").click();
        else if (t.id === "ah-ap-gallery") { AH.goView("gallery"); AH.toast("Open a picture, then press \"Set as background\" in the viewer."); alog("Use a gallery image: sent you to the Gallery to pick one."); }
        else if (t.dataset.theme) { S.app.theme = t.dataset.theme; save(null, "theme " + t.dataset.theme); applyTheme("chosen in Appearance"); }
    }
    function onCardChange(e) {
        const t = e.target;
        if (t.id === "ah-ap-classic") AH.setLook(!t.checked, "the Appearance card");
        else if (t.id === "ah-ap-file") {
            const f = t.files && t.files[0]; t.value = "";
            if (f) AH.setBackgroundFromBlob(f, f.name);
        }
        else if (t.id === "ah-ap-slide") { S.app.slideshow.on = t.checked; save(null, "slideshow " + (t.checked ? "on" : "off")); startSlides(); }
        else if (t.id === "ah-ap-secs") { S.app.slideshow.seconds = Number(t.value); save(null, "slideshow every " + t.value + " s"); startSlides(); }
        else if (t.id === "ah-ap-accent") { S.app.accent = t.checked ? "auto" : "off"; save(null, "accent from background " + (t.checked ? "on" : "off")); applyTheme("accent switch"); }
        else if (t.id === "ah-ap-sync") { S.sync = t.checked; save(null, "same background in the Antigravity pane: " + (t.checked ? "yes" : "no")); }
    }
    window.addEventListener("ah-look", renderCard);

    // ---------------------------------------------------- viewer "Set as background"
    function addViewerButton() {
        const bar = document.querySelector("#viewer-overlay .viewer-actions");
        if (!bar || $("viewer-set-background")) return;
        const b = document.createElement("button");
        b.type = "button"; b.className = "btn btn-ghost btn-small"; b.id = "viewer-set-background";
        b.textContent = "Set as background"; b.setAttribute("aria-label", "Set this image as the app background");
        const ref = $("viewer-save-ref");
        bar.insertBefore(b, ref || null);
        b.addEventListener("click", async () => {
            try {
                const vid = $("viewer-video");
                if (vid && !vid.hidden) { AH.toast("Videos cannot be backgrounds", "error"); return; }
                const name = (($("viewer-filename") || {}).textContent || "").trim();
                const img = $("viewer-image");
                let src = img.currentSrc || img.src || "";
                if (!/\/outputs\//.test(src) && name && name !== "\u2014") src = "/outputs/" + encodeURIComponent(name);
                alog(`Set as background pressed in the viewer for ${name || "an image"} (reading ${src.slice(0, 120)}).`);
                const r = await fetch(src);
                if (!r.ok) throw new Error("HTTP " + r.status);
                await AH.setBackgroundFromBlob(await r.blob(), name || "gallery");
            } catch (e) { alog("Set as background failed: " + (e && e.message || e), "error"); AH.toast("Could not set that image as the background", "error"); }
        });
    }

    // ------------------------------------------------------------ command source
    AH.addSource(() => {
        const out = [];
        PRESETS.forEach((p, i) => out.push({ group: "Background", label: "Background: " + p.name, hint: "preset", kw: "wallpaper background preset theme", run: () => { S.app.bg = { kind: "preset", preset: i, file: S.app.bg.file || "" }; measured = null; save(null, "background preset " + p.name); applyBackground("command bar"); } }));
        BGS.forEach((f, i) => out.push({ group: "Background", label: `Background: my picture ${i + 1}`, hint: "picture", kw: "wallpaper background picture " + f, run: () => useFile(f, "command bar") }));
        [["auto", "Auto (from the background)"], ["day", "Day"], ["night", "Night"]].forEach(([v, l]) => out.push({ group: "Look and layout", label: "Theme: " + l, hint: "theme", kw: "theme light dark day night auto", run: () => { S.app.theme = v; save(null, "theme " + v); applyTheme("command bar"); renderCard(); } }));
        out.push({ group: "Look and layout", label: part().slideshow.on ? "Turn the background slideshow off" : "Turn the background slideshow on", hint: "slideshow", kw: "slideshow background cycle", run: () => { S.app.slideshow.on = !S.app.slideshow.on; save(null, "slideshow " + (S.app.slideshow.on ? "on" : "off")); startSlides(); renderCard(); } });
        return out;
    });

    // --------------------------------------------------------------------- init
    async function init() {
        try { const c = JSON.parse(localStorage.getItem("ahBg") || "null"); if (c) S.app.bg = Object.assign(S.app.bg, c); } catch (e) { /* ignore */ }
        ensureCard(); addViewerButton();
        applyBackground("start-up (cached choice)");
        try {
            const r = await fetch("/api/appearance");
            const j = await r.json();
            const s = j.settings || {};
            BGS = j.backgrounds || [];
            S = { app: mergeDefaults(s.app), pane: mergeDefaults(s.pane), sync: s.sync !== false, app_icon: s.app_icon || "silk" };
            alog(`Loaded the saved look: ${S.app.bg.kind === "file" ? "picture " + S.app.bg.file : "preset " + PRESETS[S.app.bg.preset % PRESETS.length].name}, theme ${S.app.theme}, ${BGS.length} saved picture(s), same background in the Antigravity pane: ${S.sync}.`);
            if (s.look === "classic" && AH.isOn() && !localStorage.getItem("ahLook")) AH.setLook(false, "the saved choice");
            await applyBackground("loaded from the server");
            startSlides();
        } catch (e) { alog("Could not load the saved appearance: " + (e && e.message || e), "warn"); }
        renderCard();
    }
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();

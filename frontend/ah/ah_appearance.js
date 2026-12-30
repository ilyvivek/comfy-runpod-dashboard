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
    const DEFAULT_PART = { bg: { kind: "preset", preset: 0, file: "" }, theme: "auto", accent: "auto", slideshow: { on: false, seconds: 20 }, hide_preset: null };

    let S = { app: JSON.parse(JSON.stringify(DEFAULT_PART)), pane: JSON.parse(JSON.stringify(DEFAULT_PART)), sync: true, app_icon: "silk", blur: 24, tint_app_icon: true };
    let BGS = [];
    let ALBUMS = [];           // [{id,name,seconds,count,images:[...]}]
    let albumIdx = 0;          // which picture of the active album is showing
    let albumRev = 0;
    let hidden = false;        // "Hide all images" is on: the background shows a drawn preset instead
    let hidePreset = 0;
    let measured = null;       // { file, lum, accent } for the current picture
    let slideTimer = 0;
    let layerSeq = 0;
    let lastAccent = "";
    let tintSent = "";
    let tintTimer = 0;

    function part() { return S.app; }
    function mergeDefaults(p) {
        const d = JSON.parse(JSON.stringify(DEFAULT_PART));
        p = p || {};
        d.bg = Object.assign(d.bg, p.bg || {});
        if (d.bg.kind === "album" && !d.bg.album) d.bg.kind = "preset";
        d.theme = p.theme || d.theme;
        d.accent = p.accent || d.accent;
        d.slideshow = Object.assign(d.slideshow, p.slideshow || {});
        d.hide_preset = Number.isInteger(p.hide_preset) && PRESETS[p.hide_preset] ? p.hide_preset : null;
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
            img.src = name.charAt(0) === "/" ? name : fileUrl(name);
        });
    }
    function fileUrl(name) { return "/api/appearance/background/" + encodeURIComponent(name); }
    function albumOf(id) { return ALBUMS.find((a) => a.id === id) || null; }
    // what is really on screen right now: { preset: <preset or null>, url: <picture url or ""> }
    function effective() {
        if (hidden) return { preset: PRESETS[hidePreset], url: "", forced: true };
        const bg = part().bg;
        if (bg.kind === "file" && bg.file) return { preset: null, url: fileUrl(bg.file) };
        if (bg.kind === "album") {
            const al = albumOf(bg.album);
            if (al && al.images && al.images.length) { albumIdx = albumIdx % al.images.length; return { preset: null, url: `/api/appearance/albums/${encodeURIComponent(al.id)}/image/${albumIdx}?r=${albumRev}` }; }
        }
        return { preset: PRESETS[(bg.preset || 0) % PRESETS.length], url: "" };
    }

    // ------------------------------------------------------------------ theming
    // The whole glass palette is derived from the accent's hue, so nothing stays pink when the
    // accent is brown or blue. c(h, s, l, a) = a CSS colour from hue / saturation / lightness.
    function palette(theme, h) {
        const c = (hh, ss, ll, aa) => { const [r, g, b] = hslToRgb(((hh % 1) + 1) % 1, ss, ll); return aa == null ? rgbToHex(r, g, b) : `rgba(${Math.round(r)},${Math.round(g)},${Math.round(b)},${aa})`; };
        if (theme === "dark") {
            return { "--glass": c(h, .58, .075, .32), "--glass2": c(h, .63, .06, .62), "--line": c(h, 1, .88, .16), "--text": c(h, .7, .95), "--dim": c(h, .7, .95, .82), "--dim2": c(h, .7, .95, .66), "--hover": c(h, 1, .9, .09), "--field": c(h, 1, .92, .08),
                "--ah-base": c(h, .6, .05), "--ah-shadow": c(h, 1, .02, .26), "--bg-0": c(h, .6, .05), "--bg-1": c(h, .55, .075), "--glass-strong": c(h, 1, .9, .13), "--border-bright": c(h, 1, .88, .3),
                "--ah-card": c(h, .6, .28, .28), "--ah-card-hi": c(h, .58, .4, .36), "--ah-card-border": c(h, 1, .88, .2), "--ah-hl": c(h, 1, .93, .08), "--ah-scrim": c(h, 1, .02, .46),
                "--danger": "#ffbac4", "--warn": "#f2c28c", "--ah-ok": "#5ee0a0" };
        }
        return { "--glass": c(h, 1, .97, .42), "--glass2": c(h, 1, .975, .78), "--line": c(h, .6, .27, .13), "--text": c(h, .6, .1), "--dim": c(h, .6, .1, .84), "--dim2": c(h, .6, .1, .72), "--hover": c(h, .6, .27, .07), "--field": c(h, .6, .27, .06),
            "--ah-base": c(h, .5, .89), "--ah-shadow": c(h, .6, .2, .14), "--bg-0": c(h, 1, .97), "--bg-1": c(h, 1, .955), "--glass-strong": c(h, .6, .27, .1), "--border-bright": c(h, .6, .27, .28),
            "--ah-card": c(h, 1, .98, .56), "--ah-card-hi": c(h, 1, .97, .76), "--ah-card-border": c(h, .6, .27, .16), "--ah-hl": "rgba(255,255,255,0.45)", "--ah-scrim": c(h, .5, .15, .28),
            "--danger": "#8f1830", "--warn": "#6e3f08", "--ah-ok": "#0f4d27" };
    }
    // A light wash between the background and the panels so text stays readable on ANY background or
    // picture; the chosen background itself is never replaced. lum = 0 (black) .. 1 (white).
    function veil(theme, lum) {
        if (theme === "light") return `rgba(255,248,244,${lum > 0.55 ? 0.45 : 0.6})`;
        return `rgba(16,4,10,${Math.max(0.24, Math.min(0.62, 0.24 + (lum - 0.25))).toFixed(2)})`;
    }
    async function applyTheme(reason) {
        const a = part();
        const eff = effective();
        const preset = eff.preset;
        let lum = null, imgAccent = null;
        if (!preset) { const m = await measureFile(eff.url); lum = m.lum; imgAccent = m.accent; }
        const bgTheme = preset ? preset.theme : (lum > 0.55 ? "light" : "dark");
        const theme = eff.forced ? preset.theme : a.theme === "day" ? "light" : a.theme === "night" ? "dark" : bgTheme;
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
        const T = palette(theme, h);
        const vars = Object.assign({}, T, { "--accent": accent, "--accent2": accent2, "--accent-rgb": rgb.join(", "), "--accentText": textOnAccent, "--accent-dim": `rgba(${rgb.join(",")},0.16)`, "--danger-dim": theme === "dark" ? "rgba(255,138,154,0.14)" : "rgba(179,38,63,0.1)", "--blur": blurPx() + "px", "--ah-veil": veil(theme, preset ? (preset.theme === "light" ? 0.8 : 0.2) : lum) });
        for (const k in vars) html.style.setProperty(k, vars[k]);
        html.classList.toggle("ah-day", theme === "light");
        html.style.colorScheme = theme === "light" ? "light" : "dark";
        // the hidden-images preset is temporary: never cache it as the user's look
        if (!eff.forced) { try { localStorage.setItem("ahVars", JSON.stringify({ vars, day: theme === "light" })); } catch (e) { /* ignore */ } }
        AH.accent = accent;
        const what = preset ? `preset ${preset.name}${eff.forced ? " (images are hidden)" : ""}` : `picture ${eff.url.slice(0, 80)} (brightness ${lum.toFixed(2)})`;
        alog(`Theme ${a.theme === "auto" ? "auto-picked" : "set"}: ${theme === "light" ? "Day" : "Night"} for ${what}; accent ${accent}${a.accent === "off" ? " (default, accent-from-background is off)" : ""}${reason ? " [" + reason + "]" : ""}.`);
        syncIcons(accent, eff.forced);
        window.dispatchEvent(new CustomEvent("ah-accent", { detail: { accent, rgb: rgb.join(", "), theme } }));
        renderCard();
    }
    function blurPx() { const b = Number(S.blur); return Number.isFinite(b) ? Math.max(0, Math.min(60, b)) : 24; }
    function applyBlur(save_) {
        html.style.setProperty("--blur", blurPx() + "px");
        try { const v = JSON.parse(localStorage.getItem("ahVars") || "null"); if (v && v.vars) { v.vars["--blur"] = blurPx() + "px"; localStorage.setItem("ahVars", JSON.stringify(v)); } } catch (e) { /* ignore */ }
        if (save_) { save({ blur: blurPx() }, "panel blur " + blurPx() + " px"); }
    }
    // the in-app logo ALWAYS wears the accent; the window / taskbar / tray icon only when the setting is on
    function syncIcons(accent, forced) {
        try {
            const img = $("ah-app-icon");
            if (img) { const u = "/api/appearance/app-icon.png?accent=" + encodeURIComponent(accent) + "&i=" + (S.app_icon || ""); if (img.getAttribute("src") !== u) img.setAttribute("src", u); }
            if (forced || accent === lastAccent) return;
            lastAccent = accent;
            if (S.tint_app_icon === false || accent === tintSent) return;
            clearTimeout(tintTimer);
            tintTimer = setTimeout(async () => {
                try {
                    const r = await fetch("/api/app-icon/tint", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ accent }) });
                    const j = await r.json();
                    tintSent = accent;
                    alog(`App icon tint: accent ${accent} sent; window/taskbar/tray ${j.applied ? "repainted" : "not repainted (" + (j.message || "no desktop shell") + ")"}.`);
                } catch (e) { alog("App icon tint failed: " + (e && e.message || e), "warn"); }
            }, 1800);
        } catch (e) { /* ignore */ }
    }
    window.addEventListener("ah-app-icon-changed", () => { tintSent = ""; if (AH.accent) { const img = $("ah-app-icon"); if (img) img.setAttribute("src", "/api/appearance/app-icon.png?accent=" + encodeURIComponent(AH.accent) + "&i=" + Date.now()); } });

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
        if (!host) return Promise.resolve();
        const eff = effective();
        let layer;
        if (eff.url) {
            layer = document.createElement("div");
            layer.className = "ah-bglayer";
            layer.style.backgroundImage = `url("${eff.url}")`;
        } else layer = buildPresetLayer(eff.preset);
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
        if (eff.url) { const im = new Image(); im.onload = show; im.onerror = () => { alog(`Background ${eff.url.slice(0, 80)} could not be loaded; keeping the old background.`, "warn"); layer.remove(); if (part().bg.kind === "album") { albumIdx++; } }; im.src = eff.url; }
        else show();
        if (!hidden) { try { localStorage.setItem("ahBg", JSON.stringify(part().bg)); } catch (e) { /* ignore */ } }
        alog(`Background ${eff.url ? "picture " + eff.url.slice(0, 80) : "preset " + eff.preset.name} shown${reason ? " [" + reason + "]" : ""}.`);
        return applyTheme(reason);
    }

    function resolveHidePreset() {
        const a = part();
        if (Number.isInteger(a.hide_preset) && PRESETS[a.hide_preset]) return a.hide_preset;
        return a.theme === "day" ? 3 : a.theme === "night" ? 0 : (html.classList.contains("ah-day") ? 3 : 0);
    }

    // "Hide all images" also hides the background: a drawn preset takes over while it is on
    // (saved hide_preset if chosen, otherwise Velvet at night / Ivory silk by day); showing
    // images again restores the exact look.
    window.addEventListener("ah-hide-images", (e) => {
        const on = !!(e.detail && e.detail.on);
        if (on === hidden) return;
        if (on) { hidePreset = resolveHidePreset(); }
        hidden = on;
        alog(on ? `Images are hidden: the background is now the drawn preset ${PRESETS[hidePreset].name}.` : "Images are shown again: your own background is back.");
        applyBackground(on ? "images hidden" : "images shown");
    });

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
    function stopSlides() {
        clearInterval(slideTimer);
        slideTimer = 0;
        if (window.__ahSlideTimer) { clearInterval(window.__ahSlideTimer); window.__ahSlideTimer = 0; }
    }
    function startSlides() {
        stopSlides();
        const bg = part().bg;
        if (bg.kind === "album") {
            const al = albumOf(bg.album);
            if (!al || ((al.images || []).length < 2 && al.id !== "favorites")) { alog(al ? `Album "${al.name}" has fewer than 2 pictures, so it stays on one picture.` : "The chosen album no longer exists."); return; }
            const secs = Math.max(10, Number(al.seconds) || 60);
            slideTimer = setInterval(async () => {
                if (reduced() || document.hidden || !AH.isOn() || hidden) return;
                if (part().bg.album === "favorites") { await loadAlbums(); } // stars may have changed since the last tick
                const cur = albumOf(part().bg.album); if (!cur || !cur.images.length) return;
                albumIdx = (albumIdx + 1) % cur.images.length;
                measured = null;
                alog(`Album "${cur.name}" moved to picture ${albumIdx + 1} of ${cur.images.length}.`);
                applyBackground("album");
            }, secs * 1000);
            alog(`Album "${al.name}" running: a new picture every ${secs} s${reduced() ? " (paused: reduced motion is on)" : ""}.`);
            return;
        }
        const ss = part().slideshow;
        if (!ss.on) return;
        const secs = Math.max(5, Number(ss.seconds) || 20);
        slideTimer = setInterval(() => {
            if (reduced() || document.hidden || !AH.isOn() || hidden) return;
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
    AH.albumTick = function () { const cur = albumOf(part().bg.album); if (!cur || !cur.images.length) return false; albumIdx = (albumIdx + 1) % cur.images.length; measured = null; applyBackground("album (manual step)"); return albumIdx; };
    function fmtSecs(s_) { return s_ >= 60 ? (s_ / 60) + " min" : s_ + " s"; }
    async function loadAlbums() {
        try { const j = await (await fetch("/api/appearance/albums")).json(); ALBUMS = j.albums || []; albumRev++; } catch (e) { alog("Could not load the albums: " + (e && e.message || e), "warn"); }
    }
    AH.createAlbum = async function (name, images) {
        const r = await fetch("/api/appearance/albums", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name, images }) });
        const j = await r.json();
        if (!r.ok) throw new Error(j.detail || "HTTP " + r.status);
        await loadAlbums(); renderCard();
        alog(`Album "${name}" created with ${j.album.count} picture(s).`);
        return j.album;
    };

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
        const sw = PRESETS.map((p, i) => `<button type="button" class="ah-sw${(hidden ? hidePreset === i : a.bg.kind === "preset" && (a.bg.preset || 0) === i) ? " on" : ""}" id="ah-ap-preset-${i}" data-preset="${i}" aria-label="Use the ${esc(p.name)} background${hidden ? " while images are hidden" : ""}" data-tip="Use the ${esc(p.name)} background${hidden ? " while images are hidden" : ""}" style="background:${p.base}"><span>${esc(p.name)}</span></button>`).join("");
        const files = BGS.map((f, i) => `<div class="ah-sw-wrap"><button type="button" class="ah-sw${!hidden && a.bg.kind === "file" && a.bg.file === f ? " on" : ""}" id="ah-ap-file-${i}" data-file="${esc(f)}" aria-label="Use your picture ${esc(f)}" data-tip="Use this saved picture as the background" style="background-image:url('${fileUrl(f)}')"><span>Mine ${i + 1}</span></button><button type="button" class="ah-sw-del" id="ah-ap-del-${i}" data-del="${esc(f)}" aria-label="Delete the saved picture ${esc(f)}" data-tip="Delete this saved picture">&#10005;</button></div>`).join("");
        const seg = (id, cur, items) => `<div class="ah-seg" role="group">${items.map(([v, l]) => `<button type="button" id="ah-ap-${id}-${v}" data-${id}="${v}" class="${cur === v ? "on" : ""}" aria-pressed="${cur === v}" data-tip="${id === "theme" ? "Theme: " + l : l}">${l}</button>`).join("")}</div>`;
        const secs = [10, 20, 30, 60, 120, 300];
        const curSecs = Number(a.slideshow.seconds) || 20;
        if (!secs.includes(curSecs)) secs.push(curSecs);
        const albumSw = ALBUMS.map((al, i) => {
            const im = (al.images || [])[0];
            const thumb = im ? (im.kind === "gallery" ? `/api/outputs/thumb?date=${encodeURIComponent(im.date)}&name=${encodeURIComponent(im.name)}` : `/api/appearance/albums/${encodeURIComponent(al.id)}/image/0`) : "";
            return `<div class="ah-sw-wrap"><button type="button" class="ah-sw${!hidden && a.bg.kind === "album" && a.bg.album === al.id ? " on" : ""}" id="ah-ap-album-${i}" data-album="${esc(al.id)}" aria-label="Use the album ${esc(al.name)}" data-tip="${esc(al.name)} · ${al.count || (al.images || []).length} pictures" style="${thumb ? `background-image:url('${thumb}')` : ""}"><span>${esc(al.name)}</span></button></div>`;
        }).join("");
        const hideNote = hidden ? `<div class="ah-ap-note" id="ah-ap-hide-note">Images are hidden \u2014 clicking a drawn background above picks the look used while hidden without changing your usual background.</div>` : "";
        const curAlbum = a.bg.kind === "album" ? albumOf(a.bg.album) : null;
        const albumSecs = [10, 20, 30, 60, 120, 300, 600, 1800];
        if (curAlbum && !albumSecs.includes(curAlbum.seconds)) albumSecs.push(curAlbum.seconds);
        const albumRow = curAlbum ? `<div class="ah-ap-row" id="ah-ap-album-row"><span class="ah-ap-label">Album</span><span class="ah-ap-note" style="margin:0"><b>${esc(curAlbum.name)}</b> changes every</span><select class="input ah-sel" id="ah-ap-album-secs" aria-label="Album interval" data-tip="How often this album switches picture" style="width:auto">${albumSecs.sort((x, y) => x - y).map((v) => `<option value="${v}" ${v === curAlbum.seconds ? "selected" : ""}>${fmtSecs(v)}</option>`).join("")}</select>${curAlbum.builtin ? "" : `<button type="button" class="btn btn-small" id="ah-ap-album-del" data-tip="Delete this album (your gallery pictures are not touched)">Delete album</button>`}</div>` : "";
        card.innerHTML =
            `<div class="card-title-row"><h2 class="card-title"><span class="title-accent"></span>Appearance</h2></div>` +
            `<label class="toggle-row" for="ah-ap-classic" data-tip="Switch back to the old screens, exactly as before"><input type="checkbox" id="ah-ap-classic" ${on ? "" : "checked"}><span class="toggle-label">Classic look (the old screens, exactly as before)</span></label>` +
            `<div class="ah-full">` +
            `<div class="ah-ap-row"><span class="ah-ap-label">Background</span><div class="ah-swatches" id="ah-ap-swatches">${sw}${files}</div></div>` +
            hideNote +
            `<div class="ah-ap-row"><span class="ah-ap-label"></span><button type="button" class="btn btn-small" id="ah-ap-choose" data-tip="Pick a picture file from this computer as the background">Choose an image file\u2026</button><button type="button" class="btn btn-small" id="ah-ap-gallery" data-tip="Open the gallery to pick a picture">Use a gallery image</button><input type="file" id="ah-ap-file" accept="image/png,image/jpeg,image/webp,image/gif" hidden></div>` +
            `<div class="ah-ap-row"><span class="ah-ap-label">Albums</span><div class="ah-swatches" id="ah-ap-albums">${albumSw}<button type="button" class="ah-sw ah-sw-new" id="ah-ap-album-new" data-tip="Make a background album from gallery pictures or files"><span>+ New album</span></button></div></div>` +
            albumRow +
            `<div class="ah-ap-row"><span class="ah-ap-label">Slideshow</span><label class="toggle-row" for="ah-ap-slide" style="margin:0" data-tip="Rotate through your saved pictures automatically"><input type="checkbox" id="ah-ap-slide" ${a.slideshow.on ? "checked" : ""}><span class="toggle-label">Change the background automatically</span></label>` +
            `<select class="input ah-sel" id="ah-ap-secs" aria-label="Slideshow interval" data-tip="How often the slideshow changes" style="width:auto">${secs.sort((x, y) => x - y).map((s) => `<option value="${s}" ${s === curSecs ? "selected" : ""}>every ${s >= 60 ? s / 60 + " min" : s + " s"}</option>`).join("")}</select></div>` +
            `<div class="ah-ap-note">The slideshow cycles your saved pictures (or the four drawn backgrounds if you have none). It pauses when your system asks for reduced motion.</div>` +
            `<div class="ah-ap-row"><span class="ah-ap-label">Theme</span>${seg("theme", a.theme, [["auto", "Auto"], ["day", "Day"], ["night", "Night"]])}<span class="ah-ap-note" style="margin:0">Auto follows the brightness of the background.</span></div>` +
            `<div class="ah-ap-row"><span class="ah-ap-label">Accent</span><label class="toggle-row" for="ah-ap-accent" style="margin:0" data-tip="Buttons, lines and glass tint follow the background's main colour"><input type="checkbox" id="ah-ap-accent" ${a.accent === "off" ? "" : "checked"}><span class="toggle-label">Accent colour from the background</span></label><span class="ah-accent-chip" data-tip="The accent colour in use right now"></span></div>` +
            `<div class="ah-ap-row"><span class="ah-ap-label">Panel blur</span><input type="range" id="ah-ap-blur" min="0" max="60" step="1" value="${blurPx()}" aria-label="Panel blur" data-tip="How frosted every panel, menu and popup is (0 = clear glass)" style="width:220px"><span class="ah-ap-note" id="ah-ap-blur-val" style="margin:0">${blurPx() === 0 ? "none" : blurPx() + " px"}</span></div>` +
            `<div class="ah-ap-row"><span class="ah-ap-label">App icon</span><label class="toggle-row" for="ah-ap-tint" style="margin:0" data-tip="The window, taskbar and tray icon change colour with the accent"><input type="checkbox" id="ah-ap-tint" ${S.tint_app_icon === false ? "" : "checked"}><span class="toggle-label">Tint the app icon to my accent</span></label></div>` +
            `<div class="ah-ap-note">Applies to the window, taskbar, Alt-Tab and tray icons. The .exe file's own icon in Explorer changes only when the app is rebuilt.</div>` +
            `<div class="ah-ap-row"><span class="ah-ap-label">Antigravity pane</span><label class="toggle-row" for="ah-ap-sync" style="margin:0" data-tip="The Antigravity pane wears the same background"><input type="checkbox" id="ah-ap-sync" ${S.sync ? "checked" : ""}><span class="toggle-label">Use the same background in the Antigravity pane</span></label></div>` +
            `</div>`;
        const ab = card.querySelector(".ah-accent-chip"); if (ab) ab.removeAttribute("title");
        card.querySelectorAll(".ah-full").forEach((n) => { n.style.display = on ? "" : "none"; });
    }
    function onCardClick(e) {
        const t = e.target.closest("button");
        if (!t) return;
        if (t.id === "ah-ap-album-new") { openAlbumBuilder(); return; }
        if (t.dataset.album) { S.app.bg = { kind: "album", preset: S.app.bg.preset || 0, file: "", album: t.dataset.album }; albumIdx = 0; measured = null; save(null, "background album " + t.dataset.album); applyBackground("chosen in Appearance").then(startSlides); return; }
        if (t.id === "ah-ap-album-del") { const al = albumOf(S.app.bg.album); if (!al || al.builtin) return; if (t.dataset.sure !== al.id) { t.dataset.sure = al.id; t.textContent = "Click again to delete"; setTimeout(() => { t.dataset.sure = ""; if (t.isConnected) t.textContent = "Delete album"; }, 4000); return; } fetch("/api/appearance/albums/" + encodeURIComponent(al.id), { method: "DELETE" }).then((r) => r.json()).then(async () => { await loadAlbums(); S.app.bg = { kind: "preset", preset: 0, file: "" }; await save(null, "back to preset Velvet (album deleted)"); await applyBackground("album deleted"); startSlides(); AH.toast("Album deleted"); }).catch((err) => alog("Album delete failed: " + (err && err.message || err), "error")); return; }
        if (t.dataset.preset != null) {
            const idx = Number(t.dataset.preset);
            if (!PRESETS[idx]) return;
            if (hidden) {
                part().hide_preset = idx;
                hidePreset = idx;
                save(null, "hidden-mode background preset");
                applyBackground("hidden-mode preset in Appearance");
                return;
            }
            S.app.bg = { kind: "preset", preset: idx, file: S.app.bg.file || "" }; measured = null; save(null, "background preset " + PRESETS[idx].name); applyBackground("chosen in Appearance").then(startSlides);
        }
        else if (t.dataset.file) useFile(t.dataset.file, "chosen in Appearance").then(startSlides);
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
        else if (t.id === "ah-ap-blur") { S.blur = Number(t.value); const v = $("ah-ap-blur-val"); if (v) v.textContent = S.blur === 0 ? "none" : S.blur + " px"; applyBlur(true); }
        else if (t.id === "ah-ap-tint") { S.tint_app_icon = t.checked; save({ tint_app_icon: t.checked }, "tint the app icon: " + (t.checked ? "on" : "off")); fetch("/api/app-icon/tint", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ enabled: t.checked, accent: AH.accent || undefined }) }).then((r) => r.json()).then((j) => { tintSent = AH.accent || ""; alog(`App icon tint switched ${t.checked ? "on" : "off"}: window/taskbar/tray ${j.applied ? "repainted" : "not repainted"}.`); AH.toast(t.checked ? "App icon now follows your accent" : "App icon back to its normal colours"); }).catch((err) => alog("Tint switch failed: " + (err && err.message || err), "warn")); }
        else if (t.id === "ah-ap-album-secs") { const al = albumOf(S.app.bg.album); if (al) { al.seconds = Number(t.value); fetch("/api/appearance/albums/" + encodeURIComponent(al.id), { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ seconds: al.seconds }) }).then(() => alog(`Album "${al.name}" now changes every ${al.seconds} s.`)); startSlides(); } }
        else if (t.id === "ah-ap-slide") { S.app.slideshow.on = t.checked; save(null, "slideshow " + (t.checked ? "on" : "off")); startSlides(); }
        else if (t.id === "ah-ap-secs") { S.app.slideshow.seconds = Number(t.value); save(null, "slideshow every " + t.value + " s"); startSlides(); }
        else if (t.id === "ah-ap-accent") { S.app.accent = t.checked ? "auto" : "off"; save(null, "accent from background " + (t.checked ? "on" : "off")); applyTheme("accent switch"); }
        else if (t.id === "ah-ap-sync") { S.sync = t.checked; save(null, "same background in the Antigravity pane: " + (t.checked ? "yes" : "no")); }
    }
    window.addEventListener("ah-look", renderCard);
    document.addEventListener("input", (e) => { const t = e.target; if (t && t.id === "ah-ap-blur") { S.blur = Number(t.value); html.style.setProperty("--blur", blurPx() + "px"); const v = $("ah-ap-blur-val"); if (v) v.textContent = S.blur === 0 ? "none" : S.blur + " px"; } });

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
        ALBUMS.forEach((al) => out.push({ group: "Background", label: "Background: album " + al.name, hint: "album", kw: "wallpaper background album slideshow " + al.name, run: () => { S.app.bg = { kind: "album", preset: S.app.bg.preset || 0, file: "", album: al.id }; albumIdx = 0; measured = null; save(null, "background album " + al.name); applyBackground("command bar").then(startSlides); } }));
        BGS.forEach((f, i) => out.push({ group: "Background", label: `Background: my picture ${i + 1}`, hint: "picture", kw: "wallpaper background picture " + f, run: () => useFile(f, "command bar") }));
        [["auto", "Auto (from the background)"], ["day", "Day"], ["night", "Night"]].forEach(([v, l]) => out.push({ group: "Look and layout", label: "Theme: " + l, hint: "theme", kw: "theme light dark day night auto", run: () => { S.app.theme = v; save(null, "theme " + v); applyTheme("command bar"); renderCard(); } }));
        out.push({ group: "Look and layout", label: part().slideshow.on ? "Turn the background slideshow off" : "Turn the background slideshow on", hint: "slideshow", kw: "slideshow background cycle", run: () => { S.app.slideshow.on = !S.app.slideshow.on; save(null, "slideshow " + (S.app.slideshow.on ? "on" : "off")); startSlides(); renderCard(); } });
        return out;
    });


    // ----------------------------------------------------------- album builder
    // A window over the page: name it, pick pictures from the gallery (the same thumbnails the
    // gallery uses) and/or choose files from the computer, then Create.
    function openAlbumBuilder() {
        if ($("ah-album-builder")) return;
        const picked = [];            // gallery pictures [{date,name}]
        const files = [];             // File objects to upload
        const root = document.createElement("div");
        root.id = "ah-album-builder"; root.className = "ah-ab-back";
        root.innerHTML = '<div class="ah-ab glass" role="dialog" aria-label="New background album">' +
            '<div class="ah-ab-head"><h3 class="ah-serif">New background album</h3><button type="button" class="ah-ab-x" id="ah-ab-close" aria-label="Close" data-tip="Close without saving">\u00d7</button></div>' +
            '<div class="ah-ab-row"><input class="input" id="ah-ab-name" maxlength="60" placeholder="Album name (for example: Candlelit)" aria-label="Album name"><label class="btn btn-small" for="ah-ab-upload" id="ah-ab-upload-lab" data-tip="Add pictures from this computer">Add files\u2026</label><input type="file" id="ah-ab-upload" accept="image/png,image/jpeg,image/webp,image/gif" multiple hidden></div>' +
            '<div class="ah-ab-note" id="ah-ab-count">Pick pictures from your gallery below.</div>' +
            '<div class="ah-ab-grid" id="ah-ab-grid" role="listbox" aria-label="Gallery pictures"><div class="ah-ab-load">Loading your gallery\u2026</div></div>' +
            '<div class="ah-ab-foot"><button type="button" class="btn" id="ah-ab-cancel">Cancel</button><button type="button" class="btn btn-primary" id="ah-ab-create" disabled>Create album</button></div></div>';
        document.body.appendChild(root);
        // ids are dropped first so the builder can be reopened while the old one is still fading out
        const close = () => {
            root.removeAttribute("id"); root.querySelectorAll("[id]").forEach((n) => n.removeAttribute("id"));
            if (window.AHMotion) window.AHMotion.closeWithMotion(root, () => root.remove(), "ah-fade-out"); else root.remove();
        };
        const count = () => {
            const n = picked.length + files.length;
            $("ah-ab-count").textContent = n ? `${n} picture${n === 1 ? "" : "s"} chosen (${picked.length} from the gallery, ${files.length} from files).` : "Pick pictures from your gallery below.";
            $("ah-ab-create").disabled = !n || !$("ah-ab-name").value.trim();
        };
        root.addEventListener("click", (e) => { if (e.target === root) close(); });
        $("ah-ab-close").addEventListener("click", close); $("ah-ab-cancel").addEventListener("click", close);
        $("ah-ab-name").addEventListener("input", count);
        $("ah-ab-name").addEventListener("keydown", (e) => { if (e.key === "Escape") close(); });
        $("ah-ab-upload").addEventListener("change", (e) => { Array.from(e.target.files || []).forEach((f) => files.push(f)); e.target.value = ""; count(); });
        $("ah-ab-create").addEventListener("click", async () => {
            const btn = $("ah-ab-create"); btn.disabled = true; btn.textContent = "Creating\u2026";
            try {
                const name = $("ah-ab-name").value.trim();
                const album = await AH.createAlbum(name, picked);
                for (const f of files) {
                    const r = await fetch(`/api/appearance/albums/${encodeURIComponent(album.id)}/upload?name=${encodeURIComponent(f.name)}`, { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: f });
                    if (!r.ok) alog(`Could not add ${f.name} to the album (HTTP ${r.status}).`, "warn");
                }
                await loadAlbums();
                S.app.bg = { kind: "album", preset: S.app.bg.preset || 0, file: "", album: album.id }; albumIdx = 0; measured = null;
                await save(null, "background album " + name);
                close();
                await applyBackground("album created"); startSlides();
                AH.toast(`Album "${name}" created and in use`);
            } catch (err) { alog("Album create failed: " + (err && err.message || err), "error"); AH.toast("Could not create the album: " + (err && err.message || err), "error"); btn.disabled = false; btn.textContent = "Create album"; }
        });
        fetch("/api/outputs?caller=album-picker").then((r) => r.json()).then((items) => {
            const grid = $("ah-ab-grid"); if (!grid) return;
            const imgs = (items || []).filter((i) => /\.(png|jpe?g|webp|gif)$/i.test(i.name)).slice(0, 400);
            grid.textContent = "";
            if (!imgs.length) { grid.innerHTML = '<div class="ah-ab-load">No gallery pictures yet. Use "Add files" instead.</div>'; return; }
            imgs.forEach((it) => {
                const b = document.createElement("button");
                b.type = "button"; b.className = "ah-ab-tile"; b.setAttribute("role", "option"); b.setAttribute("aria-selected", "false"); b.setAttribute("aria-label", it.name);
                const im = document.createElement("img"); im.loading = "lazy"; im.alt = ""; im.src = it.thumb; b.appendChild(im);
                b.addEventListener("click", () => {
                    const k = picked.findIndex((p) => p.date === it.date && p.name === it.name);
                    if (k >= 0) picked.splice(k, 1); else picked.push({ date: it.date, name: it.name });
                    b.classList.toggle("on", k < 0); b.setAttribute("aria-selected", String(k < 0)); count();
                });
                grid.appendChild(b);
            });
            alog(`Album builder: showing ${imgs.length} gallery picture(s) to choose from.`);
        }).catch((err) => { const g = $("ah-ab-grid"); if (g) g.innerHTML = '<div class="ah-ab-load">Could not load the gallery.</div>'; alog("Album builder could not load the gallery: " + (err && err.message || err), "warn"); });
        setTimeout(() => { const n = $("ah-ab-name"); if (n) n.focus(); }, 50);
    }
    AH.openAlbumBuilder = openAlbumBuilder;

    // ------------------------------------------- Settings -> Generation card
    // The three controls that used to live in the chat's three-line menu are MOVED here (same
    // elements, same ids, so the app's own listeners keep working).
    const GEN_IDS = ["assistant-autofix-label", "assistant-fastboot-label", "assistant-fastboot-timeout-label"];
    const genHome = {};
    function ensureGeneration() {
        if (!AH.isOn()) { restoreGeneration(); return; }
        const apCard = $("ah-appearance-card");
        if (!apCard || !apCard.parentElement) return;
        let card = $("ah-generation-card");
        if (!card) {
            card = document.createElement("div");
            card.className = "glass card"; card.id = "ah-generation-card";
            card.innerHTML = '<div class="card-title-row"><h2 class="card-title"><span class="title-accent"></span>Generation</h2></div><div class="ah-ap-note" style="margin:0 0 6px">What the app does around a generation. These used to be in the chat\u2019s menu.</div><div id="ah-generation-rows"></div>';
        }
        if (card.parentElement !== apCard.parentElement || card.previousElementSibling !== apCard) apCard.insertAdjacentElement("afterend", card);
        const rows = card.querySelector("#ah-generation-rows");
        GEN_IDS.forEach((id) => {
            const el = $(id);
            if (!el || el.parentElement === rows) return;
            if (!genHome[id]) genHome[id] = { parent: el.parentElement, next: el.nextSibling };
            el.classList.add("ah-gen-row"); el.classList.remove("assistant-menu-item");
            el.setAttribute("data-tip", id === "assistant-autofix-label" ? "Let the agent retry a failed generation with a fix by itself" : id === "assistant-fastboot-label" ? "Keep a network volume so later pods boot faster" : "Minutes of no activity before the boot-cache volume is deleted (never touches the pod)");
            el.removeAttribute("title");
            rows.appendChild(el);
            alog(`Moved "${id}" into Settings > Generation.`);
        });
    }
    function restoreGeneration() {
        GEN_IDS.forEach((id) => {
            const el = $(id), h = genHome[id];
            if (!el || !h || !h.parent || el.parentElement === h.parent) return;
            el.classList.remove("ah-gen-row"); el.classList.add("assistant-menu-item");
            h.parent.insertBefore(el, h.next && h.next.parentElement === h.parent ? h.next : null);
        });
    }
    window.addEventListener("ah-look", () => setTimeout(ensureGeneration, 0));
    let genTimer = 0;
    function watchGeneration() {
        const views = $("views"); if (!views) return;
        new MutationObserver(() => { clearTimeout(genTimer); genTimer = setTimeout(ensureGeneration, 120); }).observe(views, { childList: true, subtree: true });
        ensureGeneration();
    }

    // --------------------------------------------------------------------- init
    async function init() {
        try { const c = JSON.parse(localStorage.getItem("ahBg") || "null"); if (c) S.app.bg = Object.assign(S.app.bg, c); } catch (e) { /* ignore */ }
        if (html.classList.contains("ah-hide-img")) { hidden = true; hidePreset = resolveHidePreset(); }
        ensureCard(); addViewerButton(); watchGeneration();
        applyBackground("start-up (cached choice)");
        try {
            const r = await fetch("/api/appearance");
            const j = await r.json();
            const s = j.settings || {};
            BGS = j.backgrounds || [];
            S = { app: mergeDefaults(s.app), pane: mergeDefaults(s.pane), sync: s.sync !== false, app_icon: s.app_icon || "silk", blur: s.blur == null ? 24 : s.blur, tint_app_icon: s.tint_app_icon !== false };
            let cachedHide = null;
            try { cachedHide = localStorage.getItem("ahHideImages"); } catch (e) { /* ignore */ }
            if (cachedHide === null && s.hide_images === true) {
                if (typeof AH.setHide === "function") AH.setHide(true, "saved setting");
                else { html.classList.add("ah-hide-img"); hidden = true; }
            }
            if (hidden) hidePreset = resolveHidePreset();
            applyBlur(false);
            await loadAlbums();
            alog(`Loaded the saved look: ${S.app.bg.kind === "file" ? "picture " + S.app.bg.file : S.app.bg.kind === "album" ? "album " + S.app.bg.album : "preset " + PRESETS[S.app.bg.preset % PRESETS.length].name}, panel blur ${blurPx()} px, ${ALBUMS.length} album(s), theme ${S.app.theme}, ${BGS.length} saved picture(s), same background in the Antigravity pane: ${S.sync}.`);
            if (s.look === "classic" && AH.isOn() && !localStorage.getItem("ahLook")) AH.setLook(false, "the saved choice");
            await applyBackground("loaded from the server");
            startSlides();
        } catch (e) { alog("Could not load the saved appearance: " + (e && e.message || e), "warn"); }
        renderCard();
    }
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();

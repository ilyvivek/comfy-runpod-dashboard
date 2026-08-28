/* Civitai Red -> Dashboard bridge (user mandate 2026-08-28, v3).
 * Runs in the user's browser (passes Cloudflare). Extracts model metadata from
 * a civitai.red image page and POSTs it to the dashboard.
 *
 * v3 fixes (2026-08-28, from the user's live test of v2):
 *   - "Show X more" in the Resources section: click the real clickable element
 *     (nested <a>/<button>/<span>), not just the <p> that contains it.
 *   - Prompt/negative "Show more": expand and read the [data-line-clamp] body
 *     from the section headed "Prompt" / "Negative prompt". Never fall back to
 *     "longest text block on the page" (that bug filled the prompt with a
 *     model name).
 *   - Dedupe models by model_id (kept from v2).
 *   - Extract the "Other metadata" badges (cfg/steps/sampler/seed/denoise/
 *     scheduler/engine), the ComfyUI workflow from page state if available,
 *     and click the download button.
 *
 * NOTE: this file is ALSO kept in frontend/civitai_red_bridge.js (bundled by
 * the exe). These two copies are kept in sync; scripts/ is the edit source.
 */
(function () {
    "use strict";

    var APP_URL = "http://127.0.0.1:8777";
    var ENDPOINT = APP_URL + "/api/recipes/import-from-url";

    function currentImageId() {
        var m = window.location.pathname.match(/\/images\/(\d+)/);
        return m ? m[1] : null;
    }

    /* Clickables in civitai.red are nested: "Show 4 more" is a <p> wrapping an
       <a>/<button>. Click the inner interactive element, not the <p>. */
    function realClickTarget(el) {
        if (!el) return null;
        var interactive = el.querySelector("a, button, [role='button'], span");
        return interactive || el;
    }

    /* Click every "Show X more" near a "Resources" heading so ALL models are
       revealed before scraping. */
    async function expandResources() {
        var clickers = [];
        document.querySelectorAll("p, div, span, a, button").forEach(function (el) {
            var t = (el.textContent || "").trim();
            if (!/^Show\s+\d+\s+more$/i.test(t)) return;
            var section = el.closest("div");
            if (section && /Resources/i.test(section.textContent || "")) {
                var target = realClickTarget(el);
                if (target && clickers.indexOf(target) === -1) clickers.push(target);
            }
        });
        var clicked = 0;
        clickers.forEach(function (c) { try { c.click(); clicked++; } catch (e) { } });
        if (clicked) await new Promise(function (r) { setTimeout(r, 800); });
        return clicked;
    }

    /* Expand the prompt / negative prompt "Show more" (the trigger is usually
       nested inside the [data-line-clamp="true"] block). */
    async function expandPrompts() {
        var clickers = [];
        document.querySelectorAll("[data-line-clamp='true']").forEach(function (blk) {
            var trigger = blk.querySelector("button, a, span, p") || blk;
            if (/Show more/i.test((trigger.textContent || ""))) {
                var target = realClickTarget(trigger) || trigger;
                if (clickers.indexOf(target) === -1) clickers.push(target);
            }
        });
        document.querySelectorAll("span, button, a, p").forEach(function (s) {
            if ((s.textContent || "").trim() !== "Show more") return;
            var section = s.closest("div");
            if (section && /(Prompt|Negative prompt)/i.test(section.textContent || "")) {
                var target = realClickTarget(s) || s;
                if (clickers.indexOf(target) === -1) clickers.push(target);
            }
        });
        var clicked = 0;
        clickers.forEach(function (c) { try { c.click(); clicked++; } catch (e) { } });
        if (clicked) await new Promise(function (r) { setTimeout(r, 500); });
        return clicked;
    }

    /* Read the prompt/negative from the sections headed "Prompt" / "Negative
       prompt". No longest-block fallback. */
    function extractPrompts() {
        var prompt = "";
        var negative = "";
        document.querySelectorAll("div").forEach(function (d) {
            var head = (d.textContent || "").trim();
            var isPrompt = /^Prompt\s*$/.test(head) || /^Prompt\s*External Generator/.test(head);
            var isNeg = /^Negative prompt\s*$/.test(head) || /^Negative\s*$/.test(head);
            if (!isPrompt && !isNeg) return;
            var parent = d.parentElement;
            if (!parent) return;
            var textDiv = parent.querySelector('[data-line-clamp="true"]');
            var body = textDiv ? (textDiv.textContent || "").trim() : "";
            if (isNeg) { if (body && body.length < 6000) negative = body; }
            else if (body) { prompt = body; }
        });
        if (!prompt) {
            var heads = Array.prototype.slice.call(document.querySelectorAll("div, h1, h2, h3, h4, p, span, strong"))
                .filter(function (el) { return /^Prompt\s*$/.test((el.textContent || "").trim()); });
            for (var hi = 0; hi < heads.length; hi++) {
                var p = heads[hi];
                for (var up = 0; up < 4 && p; up++) {
                    p = p.parentElement;
                    if (!p) break;
                    var blk = p.querySelector('[data-line-clamp="true"]');
                    var bod = blk ? (blk.textContent || "").trim() : "";
                    if (bod) { prompt = bod; break; }
                }
                if (prompt) break;
            }
        }
        return { prompt: prompt, negative: negative };
    }

    /* Extract model resources. Dedupes by model_id, keeping the LATEST
       version (highest modelVersionId). */
    function extractModels() {
        var found = new Map();
        document.querySelectorAll("a[href*='/models/']").forEach(function (a) {
            var href = a.getAttribute("href") || "";
            var m = href.match(/\/models\/(\d+)(?:\/[^?]*)?(?:\?modelVersionId=(\d+))?/);
            if (!m) return;
            var modelId = m[1];
            var versionId = m[2] || "";
            var name = (a.textContent || "").trim() || "";
            var type = "";
            var li = a.closest("li");
            if (li) {
                var badge = li.querySelector(".mantine-Badge-label");
                if (badge) type = (badge.textContent || "").trim();
            }
            var versionName = "";
            if (li) {
                var links = li.querySelectorAll("a[href*='/models/']");
                if (links.length > 1) versionName = (links[1].textContent || "").trim();
            }
            var existing = found.get(modelId);
            if (!existing) {
                found.set(modelId, { model_id: modelId, version_id: versionId, version_name: versionName, name: name, type: type });
            } else {
                var cur = parseInt(existing.version_id || "0", 10) || 0;
                var next = parseInt(versionId || "0", 10) || 0;
                if (next > cur) {
                    existing.version_id = versionId;
                    existing.version_name = versionName || existing.version_name;
                    existing.name = name || existing.name;
                    existing.type = type || existing.type;
                }
            }
        });
        var html = document.documentElement.outerHTML;
        var re = /\/models\/(\d+)/g;
        var mm;
        while ((mm = re.exec(html)) !== null) {
            var mid = mm[1];
            if (!found.has(mid)) {
                found.set(mid, { model_id: mid, version_id: "", version_name: "", name: "", type: "" });
            }
        }
        return Array.from(found.values());
    }

    /* Extract the "Other metadata" badges (cfg, steps, sampler, seed, denoise,
       scheduler, engine). */
    function extractMetadata() {
        var meta = {};
        document.querySelectorAll(".mantine-Badge-root").forEach(function (b) {
            var label = b.querySelector(".mantine-Badge-label");
            if (!label) return;
            var t = (label.textContent || "").trim();
            var m = t.match(/^([A-Za-z]+)\s*:\s*(.+)$/);
            if (m) {
                var key = m[1].toLowerCase();
                var val = m[2].trim();
                if (["cfgscale", "steps", "sampler", "seed", "denoise", "scheduler", "engine"].indexOf(key) !== -1) {
                    meta[key] = val;
                }
            }
        });
        return meta;
    }

    /* Try to read the ComfyUI workflow/nodes from the page state (Next.js
       __NEXT_DATA__). Returns null if not found. */
    function extractWorkflow() {
        try {
            var next = document.getElementById("__NEXT_DATA__");
            if (next) {
                var data = JSON.parse(next.textContent);
                var s = JSON.stringify(data);
                var m = s.match(/\{"[0-9]+":\{"class_type":/);
                if (m) {
                    var idx = s.indexOf(m[0]);
                    var depth = 0, start = -1;
                    for (var i = idx; i >= 0; i--) {
                        if (s[i] === "}") depth++;
                        else if (s[i] === "{") { depth--; if (depth === 0) { start = i; break; } }
                    }
                    if (start >= 0) {
                        depth = 0;
                        for (var j = start; j < s.length; j++) {
                            if (s[j] === "{") depth++;
                            else if (s[j] === "}") { depth--; if (depth === 0) { return JSON.parse(s.slice(start, j + 1)); } }
                        }
                    }
                }
            }
        } catch (e) { /* ignore */ }
        return null;
    }

    /* Click the download button to trigger the native download. */
    function clickDownload() {
        var btns = document.querySelectorAll("button");
        for (var i = 0; i < btns.length; i++) {
            var svg = btns[i].querySelector("svg");
            if (svg && svg.innerHTML.indexOf("M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2 -2v-2") !== -1) {
                try { btns[i].click(); return true; } catch (e) { return false; }
            }
        }
        return false;
    }

    /* Show a small toast on the page. */
    function toast(msg, color) {
        var el = document.createElement("div");
        el.textContent = msg;
        el.style.cssText =
            "position:fixed;bottom:20px;right:20px;z-index:99999;background:" +
            (color || "#111") + ";color:#fff;padding:10px 16px;border-radius:8px;" +
            "font:13px sans-serif;box-shadow:0 4px 12px rgba(0,0,0,.4);max-width:340px;";
        document.body.appendChild(el);
        setTimeout(function () { el.remove(); }, 6000);
    }

    /* POST the extracted metadata to the dashboard. */
    async function sendToDashboard() {
        await expandResources();
        await expandPrompts();
        var models = extractModels();
        var prompts = extractPrompts();
        var meta = extractMetadata();
        var workflow = extractWorkflow();
        var downloaded = clickDownload();
        if (!models.length) {
            toast("No model resources found on this page.", "#b45309");
            return;
        }
        var payload = {
            image_url: window.location.href,
            models: models,
            prompt: prompts.prompt,
            negative_prompt: prompts.negative,
            metadata: meta,
            workflow: workflow
        };
        try {
            var resp = await fetch(ENDPOINT, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload)
            });
            if (!resp.ok) {
                var body = await resp.text().catch(function () { return ""; });
                toast("Dashboard import failed: HTTP " + resp.status + " " + body.slice(0, 120), "#b91c1c");
                return;
            }
            toast("✓ Sent " + models.length + " model(s) to the dashboard" + (downloaded ? " and started the download." : ".") + " Open the app's Import window.", "#15803d");
        } catch (err) {
            toast("Could not reach the dashboard at " + APP_URL + " — is the app running?", "#b91c1c");
        }
    }

    /* Add a floating button on the image page. */
    function addButton() {
        if (document.getElementById("civitai-red-bridge-btn")) return;
        var btn = document.createElement("button");
        btn.id = "civitai-red-bridge-btn";
        btn.textContent = "📥 Send to Dashboard";
        btn.style.cssText =
            "position:fixed;bottom:20px;left:20px;z-index:99999;background:#0ea5e9;" +
            "color:#fff;border:none;padding:10px 16px;border-radius:8px;" +
            "font:600 13px sans-serif;cursor:pointer;box-shadow:0 4px 12px rgba(0,0,0,.4);";
        btn.addEventListener("click", sendToDashboard);
        document.body.appendChild(btn);
    }

    /* Run when the page is ready (and re-run on SPA navigation). */
    function init() {
        addButton();
    }
    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
    // Re-add after SPA route changes (Civitai is a Next.js SPA).
    setInterval(function () {
        if (!document.getElementById("civitai-red-bridge-btn")) addButton();
    }, 2000);
})();
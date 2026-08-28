/* Civitai Red → Dashboard bridge (user mandate 2026-08-28, v2).
 *
 * This file is served by the dashboard at /static/civitai_red_bridge.js and
 * @require'd by the TamperMonkey userscript (scripts/civitai_red_bridge.user.js).
 * It runs in the user's browser on the civitai.red image page — the browser
 * passes Cloudflare, so this script can read the page's model metadata that the
 * app's server-side requests cannot.
 *
 * v2 improvements (2026-08-28):
 *   - Dedupe models by model_id (the old version sent each model twice).
 *   - Click "Show X more" in the Resources section to reveal ALL models.
 *   - Expand the prompt / negative prompt "Show more" to get the FULL text.
 *   - Extract the "Other metadata" (cfg, steps, sampler, seed, denoise,
 *     scheduler, engine).
 *   - Extract the ComfyUI workflow/nodes (from page state if available, else
 *     via the copy button).
 *   - Click the download button to trigger the native download (the user then
 *     attaches the file in the app manually).
 *   - Send the image URL + all extracted data to the backend.
 *
 * The dashboard must be running for the POST to succeed. If it is not, the
 * script shows a toast and does nothing else.
 *
 * NOTE: this file is ALSO kept in scripts/civitai_red_bridge.js (the source of
 * truth for editing). The frontend/ copy is what the exe bundles and serves.
 * Keep them in sync.
 */
(function () {
    "use strict";

    const APP_URL = "http://127.0.0.1:8777";
    const ENDPOINT = APP_URL + "/api/recipes/import-from-url";

    /* Extract the image id from the current page URL (civitai.red/images/<id>). */
    function currentImageId() {
        const m = window.location.pathname.match(/\/images\/(\d+)/);
        return m ? m[1] : null;
    }

    /* Click every "Show X more" button inside the Resources section so all
       models are revealed before scraping. Returns a promise that resolves
       after the DOM has had a moment to update. */
    async function expandResources() {
        // The Resources section is the "Resources used" list under "Generation
        // data". We find the "Show X more" <p> elements that are siblings of
        // the resource <ul> and click them.
        const clickers = [];
        document.querySelectorAll("p").forEach((p) => {
            const t = (p.textContent || "").trim();
            if (/^Show \d+ more$/i.test(t)) {
                // Only click ones near a "Resources used" heading.
                const section = p.closest("div");
                if (section && /Resources used/i.test(section.textContent || "")) {
                    clickers.push(p);
                }
            }
        });
        for (const c of clickers) {
            try { c.click(); } catch (e) { /* ignore */ }
        }
        if (clickers.length) {
            await new Promise((r) => setTimeout(r, 800));
        }
    }

    /* Expand the prompt / negative prompt "Show more" so the full text is
       readable. */
    async function expandPrompts() {
        const clickers = [];
        document.querySelectorAll("span").forEach((s) => {
            const t = (s.textContent || "").trim();
            if (t === "Show more") {
                // Only expand ones near a "Prompt" or "Negative prompt" heading.
                const section = s.closest("div");
                if (section && /(Prompt|Negative prompt)/i.test(section.textContent || "")) {
                    clickers.push(s);
                }
            }
        });
        for (const c of clickers) {
            try { c.click(); } catch (e) { /* ignore */ }
        }
        if (clickers.length) {
            await new Promise((r) => setTimeout(r, 500));
        }
    }

    /* Extract the model resources. Dedupes by model_id, keeping the LATEST
       version (highest modelVersionId) of each model. A model can appear
       multiple times with different versions (e.g. "Realism Engine Ideogram 4 +
       Krea 2" has v1.0/v2.0/v3.0); we keep the newest one. */
    function extractModels() {
        const found = new Map(); // model_id -> {model_id, version_id, version_name, name, type}
        // 1. Model page links: /models/<id> or /models/<id>/<slug>?modelVersionId=<v>
        document.querySelectorAll("a[href*='/models/']").forEach((a) => {
            const href = a.getAttribute("href") || "";
            const m = href.match(/\/models\/(\d+)(?:\/[^?]*)?(?:\?modelVersionId=(\d+))?/);
            if (!m) return;
            const modelId = m[1];
            const versionId = m[2] || "";
            const name = (a.textContent || "").trim() || "";
            // The type badge (Checkpoint/LoRA) is usually a sibling.
            let type = "";
            const li = a.closest("li");
            if (li) {
                const badge = li.querySelector(".mantine-Badge-label");
                if (badge) type = (badge.textContent || "").trim();
            }
            // The version name (e.g. "Krea2 v3.0") is the second <a> in the <li>.
            let versionName = "";
            if (li) {
                const links = li.querySelectorAll("a[href*='/models/']");
                if (links.length > 1) versionName = (links[1].textContent || "").trim();
            }
            const existing = found.get(modelId);
            if (!existing) {
                found.set(modelId, { model_id: modelId, version_id: versionId, version_name: versionName, name, type });
            } else {
                // Keep the LATEST version (highest numeric version_id).
                const cur = parseInt(existing.version_id || "0", 10) || 0;
                const next = parseInt(versionId || "0", 10) || 0;
                if (next > cur) {
                    existing.version_id = versionId;
                    existing.version_name = versionName || existing.version_name;
                    existing.name = name || existing.name;
                    existing.type = type || existing.type;
                }
            }
        });
        // 2. Any bare model ids in the page (dedupe by model_id).
        const html = document.documentElement.outerHTML;
        const re = /\/models\/(\d+)/g;
        let mm;
        while ((mm = re.exec(html)) !== null) {
            const modelId = mm[1];
            if (!found.has(modelId)) {
                found.set(modelId, { model_id: modelId, version_id: "", version_name: "", name: "", type: "" });
            }
        }
        return Array.from(found.values());
    }

    /* Extract the prompt / negative prompt from the page. */
    function extractPrompts() {
        let prompt = "";
        let negative = "";
        // Find the "Prompt" and "Negative prompt" sections and read their text.
        document.querySelectorAll("div").forEach((d) => {
            const txt = (d.textContent || "");
            if (/^Prompt\s*$/.test(txt.trim()) || /^Prompt\s*External Generator/.test(txt.trim())) {
                // The prompt text is in the next sibling div.
                const parent = d.parentElement;
                if (parent) {
                    const textDiv = parent.querySelector('[data-line-clamp="true"]');
                    if (textDiv) prompt = (textDiv.textContent || "").trim();
                }
            }
            if (/^Negative prompt\s*$/.test(txt.trim())) {
                const parent = d.parentElement;
                if (parent) {
                    const textDiv = parent.querySelector('[data-line-clamp="true"]');
                    if (textDiv) negative = (textDiv.textContent || "").trim();
                }
            }
        });
        // Fallback: the longest text block is usually the prompt.
        if (!prompt) {
            const candidates = [];
            document.querySelectorAll("p, div, span").forEach((el) => {
                const t = (el.textContent || "").trim();
                if (t.length > 80 && t.length < 4000 && !t.includes("http")) {
                    candidates.push(t);
                }
            });
            candidates.sort((a, b) => b.length - a.length);
            prompt = candidates[0] || "";
        }
        return { prompt, negative };
    }

    /* Extract the "Other metadata" badges (cfg, steps, sampler, seed, denoise,
       scheduler, engine). */
    function extractMetadata() {
        const meta = {};
        document.querySelectorAll(".mantine-Badge-root").forEach((b) => {
            const label = b.querySelector(".mantine-Badge-label");
            if (!label) return;
            const t = (label.textContent || "").trim();
            const m = t.match(/^([A-Za-z]+)\s*:\s*(.+)$/);
            if (m) {
                const key = m[1].toLowerCase();
                const val = m[2].trim();
                if (["cfgscale", "steps", "sampler", "seed", "denoise", "scheduler", "engine"].includes(key)) {
                    meta[key] = val;
                }
            }
        });
        return meta;
    }

    /* Try to read the ComfyUI workflow/nodes from the page state. Civitai is a
       Next.js app; the workflow JSON is often in __NEXT_DATA__ or React props.
       If we can't find it, we return null (the app will get the graph from the
       downloaded file instead). */
    function extractWorkflow() {
        try {
            const next = document.getElementById("__NEXT_DATA__");
            if (next) {
                const data = JSON.parse(next.textContent);
                const s = JSON.stringify(data);
                // Look for a workflow graph (a dict of node id -> {class_type, inputs}).
                const m = s.match(/\{"[0-9]+":\{"class_type":/);
                if (m) {
                    // Try to extract the graph object.
                    const idx = s.indexOf(m[0]);
                    // Find the enclosing object by scanning braces.
                    let depth = 0, start = -1;
                    for (let i = idx; i >= 0; i--) {
                        if (s[i] === "}") depth++;
                        else if (s[i] === "{") { depth--; if (depth === 0) { start = i; break; } }
                    }
                    if (start >= 0) {
                        // Find the matching close brace.
                        depth = 0;
                        for (let i = start; i < s.length; i++) {
                            if (s[i] === "{") depth++;
                            else if (s[i] === "}") { depth--; if (depth === 0) { return JSON.parse(s.slice(start, i + 1)); } }
                        }
                    }
                }
            }
        } catch (e) { /* ignore */ }
        return null;
    }

    /* Click the download button to trigger the native download. */
    function clickDownload() {
        const btns = document.querySelectorAll("button");
        for (const b of btns) {
            const svg = b.querySelector("svg");
            if (svg && svg.innerHTML.includes("M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2 -2v-2")) {
                try { b.click(); return true; } catch (e) { return false; }
            }
        }
        return false;
    }

    /* Show a small toast on the page. */
    function toast(msg, color) {
        const el = document.createElement("div");
        el.textContent = msg;
        el.style.cssText =
            "position:fixed;bottom:20px;right:20px;z-index:99999;background:" +
            (color || "#111") + ";color:#fff;padding:10px 16px;border-radius:8px;" +
            "font:13px sans-serif;box-shadow:0 4px 12px rgba(0,0,0,.4);max-width:340px;";
        document.body.appendChild(el);
        setTimeout(() => el.remove(), 6000);
    }

    /* POST the extracted metadata to the dashboard. */
    async function sendToDashboard() {
        const imageId = currentImageId();
        await expandResources();
        await expandPrompts();
        const models = extractModels();
        const { prompt, negative } = extractPrompts();
        const meta = extractMetadata();
        const workflow = extractWorkflow();
        const downloaded = clickDownload();
        if (!models.length) {
            toast("No model resources found on this page.", "#b45309");
            return;
        }
        const payload = {
            image_url: window.location.href,
            models: models,
            prompt: prompt,
            negative_prompt: negative,
            metadata: meta,
            workflow: workflow,
        };
        try {
            const resp = await fetch(ENDPOINT, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload),
            });
            if (!resp.ok) {
                const body = await resp.text().catch(() => "");
                toast("Dashboard import failed: HTTP " + resp.status + " " + body.slice(0, 120), "#b91c1c");
                return;
            }
            const data = await resp.json();
            const n = (data.draft && data.draft.models ? data.draft.models.length : 0);
            toast("✓ Sent " + models.length + " model(s) to the dashboard" + (downloaded ? " and started the download." : ".") + " Open the app's Import window.", "#15803d");
        } catch (err) {
            toast("Could not reach the dashboard at " + APP_URL + " — is the app running?", "#b91c1c");
        }
    }

    /* Add a floating button on the image page. */
    function addButton() {
        if (document.getElementById("civitai-red-bridge-btn")) return;
        const btn = document.createElement("button");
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
    setInterval(() => {
        if (!document.getElementById("civitai-red-bridge-btn")) addButton();
    }, 2000);
})();
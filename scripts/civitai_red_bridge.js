/* Civitai Red → Dashboard bridge (user mandate 2026-08-28).
 *
 * This file is served by the dashboard at /static/civitai_red_bridge.js and
 * @require'd by the TamperMonkey userscript (scripts/civitai_red_bridge.user.js).
 * It runs in the user's browser on the civitai.red image page — the browser
 * passes Cloudflare, so this script can read the page's model metadata that the
 * app's server-side requests cannot.
 *
 * It extracts the model IDs/names from the image page and POSTs them to the
 * local dashboard backend (http://127.0.0.1:8777/api/recipes/import-from-url),
 * which resolves each to a real download URL via the Civitai API. It ALSO
 * stores the extracted payload in localStorage so the dashboard's "Import from
 * link" button can read it (the dashboard UI and the civitai.red page are
 * different origins, so localStorage is the shared channel).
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
    // localStorage key shared with the dashboard frontend (same browser).
    const STORAGE_KEY = "civitai_red_bridge_payload";

    /* Extract the image id from the current page URL (civitai.red/images/<id>). */
    function currentImageId() {
        const m = window.location.pathname.match(/\/images\/(\d+)/);
        return m ? m[1] : null;
    }

    /* Extract model resources from the page. Civitai's image pages render the
       "Resources" side panel with links to /models/<id> and often carry the
       model name + version id in the DOM. We scan the whole document for
       model links and dedupe. */
    function extractModels() {
        const found = new Map(); // key: modelId|versionId -> {model_id, version_id, name}
        // 1. Model page links: /models/<id> or /models/<id>/<slug>
        document.querySelectorAll("a[href*='/models/']").forEach((a) => {
            const href = a.getAttribute("href") || "";
            const m = href.match(/\/models\/(\d+)(?:\/[^?]*)?(?:\?modelVersionId=(\d+))?/);
            if (!m) return;
            const modelId = m[1];
            const versionId = m[2] || "";
            const name = (a.textContent || "").trim() || "";
            const key = modelId + "|" + versionId;
            if (!found.has(key)) {
                found.set(key, { model_id: modelId, version_id: versionId, name });
            }
        });
        // 2. Any bare model ids in the page (e.g. in data attributes or JSON).
        const html = document.documentElement.outerHTML;
        const re = /\/models\/(\d+)/g;
        let mm;
        while ((mm = re.exec(html)) !== null) {
            const modelId = mm[1];
            const key = modelId + "|";
            if (!found.has(key)) {
                found.set(key, { model_id: modelId, version_id: "", name: "" });
            }
        }
        return Array.from(found.values());
    }

    /* Extract the prompt from the page if present (Civitai shows it in the
       image details). */
    function extractPrompt() {
        // Look for a text block that looks like a prompt (long text).
        const candidates = [];
        document.querySelectorAll("p, div, span").forEach((el) => {
            const t = (el.textContent || "").trim();
            if (t.length > 80 && t.length < 4000 && !t.includes("http")) {
                candidates.push(t);
            }
        });
        // Heuristic: the longest text block is usually the prompt.
        candidates.sort((a, b) => b.length - a.length);
        return candidates[0] || "";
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

    /* POST the extracted metadata to the dashboard, and ALSO store it in
       localStorage so the dashboard's "Import from link" button can read it
       (the dashboard UI and this page are different origins). */
    async function sendToDashboard() {
        const imageId = currentImageId();
        const models = extractModels();
        if (!models.length) {
            toast("No model resources found on this page.", "#b45309");
            return;
        }
        const payload = {
            image_url: window.location.href,
            models: models,
            prompt: extractPrompt(),
            negative_prompt: "",
        };
        // Store for the dashboard UI to read (same browser, different origin).
        try {
            localStorage.setItem(STORAGE_KEY, JSON.stringify(payload));
        } catch (e) { /* localStorage may be unavailable; the POST still works */ }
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
            toast("✓ Sent " + models.length + " model(s) to the dashboard (" + n + " resolved). Open the app's Import window and click 'Import from link'.", "#15803d");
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
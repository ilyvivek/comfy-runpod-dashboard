/* Verify frontend ID consistency for the import-refinement changes (2026-08-31).
   Run: node scripts/verify_frontend_ids.js
   Checks that every element ID referenced via $("...") in app.js exists in
   index.html (dynamically-created elements are excluded by a known list). */
const fs = require("fs");
const path = require("path");

const root = path.resolve(__dirname, "..");
const html = fs.readFileSync(path.join(root, "frontend", "index.html"), "utf8");
const js = fs.readFileSync(path.join(root, "frontend", "app.js"), "utf8");

// IDs referenced in JS via $("...")
const jsIds = new Set();
const re = /\$\("([^"]+)"\)/g;
let m;
while ((m = re.exec(js)) !== null) jsIds.add(m[1]);

// IDs defined in HTML
const htmlIds = new Set();
const re2 = /id="([^"]+)"/g;
while ((m = re2.exec(html)) !== null) htmlIds.add(m[1]);

// IDs that are legitimately created dynamically (not in static HTML)
const dynamic = new Set([
    "log", "recipe-list", "recipe-model-rows", "edit-recipe-model-rows",
    "recipe-drafts-list", "recipe-settings-summary", "edit-recipe-settings",
    "recipe-customnodes", "edit-recipe-customnodes", "recipe-problems",
    "recipe-conflicts", "recipe-auto-notes", "feedback-sliders",
    "model-rows", "custom-nodes-list", "baked-image-base", "baked-image-list",
    "listeners-list", "assistant-messages", "assistant-actionbar",
    "gallery", "recipe-import-message", "recipe-import-image-wrap",
    "edit-recipe-source-wrap", "recipe-import-image", "edit-recipe-source-image",
    "recipe-name", "recipe-prompt", "recipe-negative",
    "edit-recipe-name", "edit-recipe-prompt", "edit-recipe-negative",
    "edit-recipe-workflow", "recipe-source-hint", "civitai-hint",
    "pod-log", "pod-log-hint", "boot-stages", "boot-stall-banner",
    "boot-stall-text", "progress-label", "progress-pct",
    "progress-fill", "status-pill", "status-dot", "status-text",
    "cost-balance", "cost-rate", "cost-session", "cost-idle",
    "gpu-select", "disk-input", "use-baked-image", "nodes-input",
    "workflow-select", "prompt-input", "negative-input", "seed-input",
    "steps-input", "cfg-input", "trigger-input", "lora-strength-input",
    "btn-terminate", "btn-start", "btn-generate", "btn-recipe-import",
    "recipe-empty", "recipe-overlay", "recipe-drop", "recipe-preview",
    "recipe-file", "recipe-close", "recipe-save", "recipe-search-missing",
    "edit-recipe-overlay", "edit-recipe-close", "edit-recipe-save",
    "confirm-overlay", "confirm-message", "confirm-ok", "confirm-cancel",
    "confirm-close", "feedback-overlay", "feedback-image", "feedback-note",
    "feedback-sliders", "feedback-close", "feedback-submit", "feedback-dislike",
    "gpu-fallback-overlay", "gpu-fallback-message", "gpu-fallback-close",
    "gpu-fallback-same", "gpu-fallback-cheapest", "toast",
    "assistant-tab", "assistant-panel", "assistant-resize", "assistant-close",
    "assistant-copy", "assistant-settings", "assistant-experiment",
    "assistant-input", "assistant-send", "assistant-messages",
    "assistant-model-row", "assistant-model-select", "assistant-actionbar",
    "btn-refresh-gallery", "btn-refresh-custom-nodes", "btn-add-custom-node",
    "custom-node-pack-input", "custom-node-url-input", "btn-rebuild-image",
    "btn-refresh-pod-log", "btn-stall-terminate", "btn-add-model",
    "btn-resolve-civitai", "civitai-url-input", "btn-refresh-listeners",
    // Intentionally-removed UI (sessions 160-161): the notification bell, the
    // launch-settings drawer, the rail launch button, and the manual-mode
    // button. Their JS wiring is guarded (if (el)) and harmless.
    "notification-count", "btn-notifications", "rail-launch",
    "launch-drawer-close", "btn-manual-drawer",
    // Created by JS when a LoRA training run exists (_renderChatTrainingCard), never in the static HTML.
    "chat-training-card", "chat-training-list",
]);

const missing = [...jsIds].filter((id) => !htmlIds.has(id) && !dynamic.has(id));
console.log("JS-referenced IDs:", jsIds.size);
console.log("HTML-defined IDs:", htmlIds.size);
console.log("Missing from HTML (and not dynamic):", missing.length ? missing.join(", ") : "NONE");
if (missing.length) process.exit(1);
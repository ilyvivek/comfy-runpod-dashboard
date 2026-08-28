// ==UserScript==
// @name         Civitai Red → Dashboard Bridge
// @namespace    comfy-runpod-dashboard
// @version      1.0.0
// @description  Extracts model metadata from civitai.red image pages (which the app's server cannot reach due to Cloudflare) and sends it to the local dashboard to build a recipe draft.
// @author       Comfy RunPod Dashboard
// @match        https://civitai.red/images/*
// @match        https://www.civitai.red/images/*
// @match        https://civitai.com/images/*
// @match        https://www.civitai.com/images/*
// @grant        GM_xmlhttpRequest
// @connect      127.0.0.1
// @connect      localhost
// @require      http://127.0.0.1:8777/static/civitai_red_bridge.js
// @run-at       document-idle
// ==/UserScript==

/* This userscript is a thin wrapper. The actual logic lives in
   civitai_red_bridge.js (in the project's scripts/ folder), which is served by
   the dashboard at /static/civitai_red_bridge.js and @require'd above. Edit
   that file to change the bridge behavior — no need to touch this wrapper.

   NOTE: the @require URL only works while the dashboard is running. If you
   install this script and the dashboard is not running, TamperMonkey will
   fail to load the @require and the script will not run. Start the app first,
   then install/enable the script. */
(function () {
    "use strict";
    // The bridge file defines its own IIFE and self-initializes on load.
    // Nothing else is needed here — this wrapper exists so the @require URL
    // can be edited in one place (TamperMonkey requires a userscript to have
    // the @require directive; the shared file is the single source of truth).
})();
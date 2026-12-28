#!/usr/bin/env node
/**
 * Visible-Chrome CDP driver for Gemini Web (Nano Banana).
 *
 * Commands (prints a single JSON line to stdout):
 *   node scripts/nano_banana_driver.js status
 *   node scripts/nano_banana_driver.js open
 *   node scripts/nano_banana_driver.js prepare [--mode "..."] [--new-chat]
 *   node scripts/nano_banana_driver.js close
 *   node scripts/nano_banana_driver.js generate --prompt "..." [--ref "path"] [--mode "Helium|Carbon|Neon|Auto"] [--new-chat] --out "path"
 */

const fs = require("fs");
const path = require("path");
const { spawn } = require("child_process");

let pw;
try {
  pw = require("playwright-core");
} catch {
  pw = require("playwright");
}

const CDP_PORT = 9333;
const CDP_URL = `http://127.0.0.1:${CDP_PORT}`;
const GEMINI_URL = "https://gemini.google.com/app";
const CHROME_EXE = "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe";
const PROFILE_DIR = path.resolve(__dirname, "..", "dist", "crd-chrome-profile");
let _launchedBrowser = null;
let _spawnedChromePid = null;

function log(msg) {
  process.stderr.write(`[NanoBananaDriver] ${new Date().toISOString()} ${msg}\n`);
}

function outJson(obj) {
  process.stdout.write(JSON.stringify(obj) + "\n");
}

function parseArgs(argv) {
  const args = argv.slice(2);
  const cmd = args[0] || "status";
  const opts = { newChat: false };
  for (let i = 1; i < args.length; i++) {
    const a = args[i];
    if (a === "--prompt" && i + 1 < args.length) opts.prompt = args[++i];
    else if (a === "--ref" && i + 1 < args.length) opts.ref = args[++i];
    else if (a === "--mode" && i + 1 < args.length) opts.mode = args[++i];
    else if (a === "--out" && i + 1 < args.length) opts.out = args[++i];
    else if (a === "--out-dir" && i + 1 < args.length) opts.outDir = args[++i];
    else if (a === "--prefix" && i + 1 < args.length) opts.prefix = args[++i];
    else if (a === "--new-chat") opts.newChat = true;
  }
  return { cmd, opts };
}

async function isCdpUp() {
  try {
    const res = await fetch(`${CDP_URL}/json/version`);
    return res.ok;
  } catch {
    return false;
  }
}

async function ensureChromeVisible() {
  if (await isCdpUp()) {
    log("CDP already up on port " + CDP_PORT + "; reusing existing browser");
    return;
  }
  const t0 = Date.now();
  const useElectron = (process.env.NANO_BANANA_BROWSER || "chrome").toLowerCase() === "electron";
  const electronExe = path.resolve(__dirname, "..", "node_modules", "electron", "dist", "electron.exe");
  let child;
  if (useElectron && fs.existsSync(electronExe)) {
    _launchedBrowser = "electron";
    log("Launching Electron browser for Nano Banana...");
    const elecEnv = { ...process.env };
    delete elecEnv.ELECTRON_RUN_AS_NODE;
    child = spawn(
      electronExe,
      [path.resolve(__dirname, "nano_banana_electron.js")],
      { detached: true, stdio: "ignore", windowsHide: false, env: elecEnv }
    );
  } else {
    if (!fs.existsSync(CHROME_EXE)) {
      throw new Error(`Chrome executable not found at ${CHROME_EXE}`);
    }
    fs.mkdirSync(PROFILE_DIR, { recursive: true });
    _launchedBrowser = "chrome";
    const flags = [
      `--remote-debugging-port=${CDP_PORT}`,
      `--user-data-dir=${PROFILE_DIR}`,
      "--start-maximized",
      "--no-first-run",
      "--no-default-browser-check",
      "--force-dark-mode",
      "--hide-crash-restore-bubble",
      "--disable-background-timer-throttling",
      "--disable-popup-blocking",
      GEMINI_URL,
    ];
    log(`Launching visible Chrome (${CHROME_EXE}) with flags: ${flags.join(" ")}`);
    child = spawn(
      CHROME_EXE,
      flags,
      { detached: true, stdio: "ignore", windowsHide: false }
    );
    _spawnedChromePid = child.pid || null;
  }
  child.unref();

  const deadline = Date.now() + 15000;
  while (Date.now() < deadline) {
    if (await isCdpUp()) {
      log(`CDP ready on port ${CDP_PORT} in ${Date.now() - t0}ms (browser=${_launchedBrowser})`);
      return;
    }
    await new Promise((r) => setTimeout(r, 400));
  }
  log(`Timed out waiting for visible Chrome CDP on port ${CDP_PORT} after ${Date.now() - t0}ms`);
  throw new Error("Timed out waiting for visible Chrome CDP on port 9333");
}

async function connectOrLaunch(launchIfMissing = false) {
  const cdpUp = await isCdpUp();
  if (!cdpUp) {
    if (!launchIfMissing) {
      log("CDP not up and launchIfMissing=false; returning null");
      return null;
    }
    await ensureChromeVisible();
  } else {
    log(`connectOrLaunch: CDP already up on port ${CDP_PORT}`);
  }
  return await pw.chromium.connectOverCDP(CDP_URL);
}

async function restoreChromeWindow(browser, page) {
  try {
    const cdp = await browser.newBrowserCDPSession();
    const { targetInfos } = await cdp.send("Target.getTargets");
    const pageTarget = (targetInfos || []).find((t) => t.type === "page");
    if (pageTarget) {
      const { windowId } = await cdp.send("Browser.getWindowForTarget", { targetId: pageTarget.targetId });
      const { bounds } = await cdp.send("Browser.getWindowBounds", { windowId }).catch(() => ({ bounds: null }));
      log(`Restoring Chrome windowId=${windowId} from bounds=${JSON.stringify(bounds)} to windowState="maximized"`);
      await cdp.send("Browser.setWindowBounds", { windowId, bounds: { windowState: "maximized" } });
    } else {
      log("restoreChromeWindow: no page target found");
    }
    await cdp.detach().catch(() => {});
  } catch (err) {
    log(`restoreChromeWindow error: ${err && err.message ? err.message : err}`);
  }
  if (page) {
    await page.bringToFront().catch(() => {});
    await new Promise((r) => setTimeout(r, 150));
  }
}

async function minimizeChromeWindow(browser) {
  try {
    const cdp = await browser.newBrowserCDPSession();
    const { targetInfos } = await cdp.send("Target.getTargets");
    const pageTarget = (targetInfos || []).find((t) => t.type === "page");
    if (pageTarget) {
      const { windowId } = await cdp.send("Browser.getWindowForTarget", { targetId: pageTarget.targetId });
      log(`Minimizing Chrome windowId=${windowId} (windowState="minimized")`);
      await cdp.send("Browser.setWindowBounds", { windowId, bounds: { windowState: "minimized" } });
    } else {
      log("minimizeChromeWindow: no page target found");
    }
    await cdp.detach().catch(() => {});
  } catch (err) {
    log(`minimizeChromeWindow error: ${err && err.message ? err.message : err}`);
  }
}

function attachPageListeners(page) {
  if (!page || page._nbListenersAttached) return;
  page._nbListenersAttached = true;
  page.on("pageerror", (err) => {
    log(`Page error: ${err && err.message ? err.message : err}`);
  });
  page.on("console", (msg) => {
    if (msg.type() === "error") {
      log(`Page console.error: ${msg.text()}`);
    }
  });
}

async function getGeminiPage(browser, navigateIfMissing = true) {
  const contexts = browser.contexts();
  const ctx = contexts[0] || (await browser.newContext());
  const pages = ctx.pages();
  let page = pages.find((p) => (p.url() || "").includes("gemini.google.com"));
  if (page) {
    log(`getGeminiPage: reusing existing Gemini tab (${page.url()})`);
  } else if (navigateIfMissing) {
    page = pages[0] || (await ctx.newPage());
    log(`getGeminiPage: navigating tab to ${GEMINI_URL}`);
    await page.goto(GEMINI_URL, { waitUntil: "domcontentloaded", timeout: 30000 });
    log(`getGeminiPage: navigation complete, final URL=${page.url()}`);
  } else {
    log("getGeminiPage: no existing Gemini tab and navigateIfMissing=false");
  }
  if (page) attachPageListeners(page);
  return page;
}

async function detectModel(page) {
  try {
    const btn = page.locator('button[data-test-id="bard-mode-menu-button"], button[data-test-id="bard-mode-switcher"]').first();
    if ((await btn.count()) === 0) {
      log("detectModel: mode switcher button not found");
      return null;
    }
    const label = (await btn.getAttribute("aria-label")) || "";
    const m = label.match(/currently\s+(.+)$/i);
    const model = m ? m[1].trim() : label.trim() || null;
    log(`detectModel: detected="${model}"`);
    return model;
  } catch (err) {
    log(`detectModel error: ${err && err.message ? err.message : err}`);
    return null;
  }
}

async function scrapeModels(page) {
  const detectedModel = await detectModel(page);
  const availableModels = [];
  const seen = new Set();
  try {
    const switcher = page.locator('button[data-test-id="bard-mode-menu-button"], button[data-test-id="bard-mode-switcher"]').first();
    if (await switcher.isVisible({ timeout: 3000 }).catch(() => false)) {
      log("scrapeModels: clicking mode switcher to list available models");
      await switcher.click();
      const items = page.locator('[role="menuitemradio"]');
      await items.first().waitFor({ state: "visible", timeout: 3000 }).catch(() => {});
      const count = await items.count();
      for (let i = 0; i < count; i++) {
        const txt = ((await items.nth(i).innerText().catch(() => "")) || "").trim().replace(/\s+/g, " ");
        if (txt && !seen.has(txt)) {
          seen.add(txt);
          availableModels.push(txt);
        }
      }
      await page.keyboard.press("Escape").catch(() => {});
      await page.locator('[role="menuitemradio"]').first().waitFor({ state: "hidden", timeout: 2000 }).catch(() => {});
      await page.waitForTimeout(200);
      log(`scrapeModels: found ${availableModels.length} models: ${JSON.stringify(availableModels)}`);
    } else {
      log("scrapeModels: mode switcher not visible");
    }
  } catch (err) {
    log(`scrapeModels error: ${err && err.message ? err.message : err}`);
    await page.keyboard.press("Escape").catch(() => {});
  }
  return { detected_model: detectedModel, available_models: availableModels };
}

async function ensureCreateImageMode(page) {
  const hasImageChip = async () => {
    const chip = page
      .locator('button[aria-label*="Deselect" i], button[aria-label*="Remove" i]')
      .first();
    return await chip.isVisible({ timeout: 500 }).catch(() => false);
  };

  if (await hasImageChip()) {
    log("ensureCreateImageMode: Create image chip already active; skipping menu");
    return true;
  }

  const toolsBtn = page.getByRole("button", { name: /& tools/i }).first();
  const toolsVisible = await toolsBtn.isVisible({ timeout: 3000 }).catch(() => false);
  log(`ensureCreateImageMode: initial chip=false, "& tools" button visible=${toolsVisible}`);
  if (!toolsVisible) {
    return false;
  }

  await toolsBtn.click();
  const createImgItem = page
    .locator('gem-menu-item[role="menuitemcheckbox"], [role="menuitemcheckbox"], gem-menu-item-content')
    .filter({ hasText: /Create image/i })
    .first();

  const itemVisible = await createImgItem.isVisible({ timeout: 3000 }).catch(() => false);
  log(`ensureCreateImageMode: "Create image" menu item visible=${itemVisible}`);
  if (itemVisible) {
    const ariaCheckedBefore = await createImgItem.getAttribute("aria-checked").catch(() => "");
    const checked = ariaCheckedBefore === "true";
    log(`ensureCreateImageMode: "Create image" aria-checked before=${JSON.stringify(ariaCheckedBefore)}`);
    if (checked) {
      await page.keyboard.press("Escape").catch(() => {});
      log("ensureCreateImageMode: already checked; returning true");
      return true;
    }
    await createImgItem.click();
    log("ensureCreateImageMode: clicked Create image item");
    await page
      .locator('button[aria-label*="Deselect" i], button[aria-label*="Remove" i]')
      .first()
      .waitFor({ state: "visible", timeout: 1200 })
      .catch(() => {});
  } else {
    await page.keyboard.press("Escape").catch(() => {});
    log("ensureCreateImageMode: Create image item not visible; returning false");
    return false;
  }

  if (await hasImageChip()) {
    log("ensureCreateImageMode: verification chip=true; returning true");
    return true;
  }

  // Verification scan before returning/minimizing
  log("ensureCreateImageMode: chip not visible after click; running verification scan");
  if (await toolsBtn.isVisible({ timeout: 2000 }).catch(() => false)) {
    await toolsBtn.click();
    if (await createImgItem.isVisible({ timeout: 2000 }).catch(() => false)) {
      const ariaCheckedAfter = await createImgItem.getAttribute("aria-checked").catch(() => "");
      const checkedAfter = ariaCheckedAfter === "true";
      log(`ensureCreateImageMode: verification aria-checked=${JSON.stringify(ariaCheckedAfter)}`);
      if (checkedAfter) {
        await page.keyboard.press("Escape").catch(() => {});
        return true;
      }
      await createImgItem.click();
      await page.waitForTimeout(450);
      const finalChip = await hasImageChip();
      log(`ensureCreateImageMode: post-retry chip=${finalChip}`);
      return finalChip;
    }
    await page.keyboard.press("Escape").catch(() => {});
  }

  log("ensureCreateImageMode: failed to confirm Create image mode; returning false");
  return false;
}

async function isSignedIn(page, timeoutMs = 2000) {
  const t0 = Date.now();
  log(`isSignedIn: checking prompt box visibility (timeout=${timeoutMs}ms)...`);
  try {
    const box = page.locator('div.ql-editor.textarea[contenteditable="true"]').first();
    await box.waitFor({ state: "visible", timeout: timeoutMs });
    log(`isSignedIn: signed_in=true (${Date.now() - t0}ms)`);
    return true;
  } catch {
    log(`isSignedIn: signed_in=false (${Date.now() - t0}ms)`);
    return false;
  }
}

async function cmdStatus() {
  log("cmdStatus: starting");
  const browser = await connectOrLaunch(false);
  if (!browser) {
    log("cmdStatus: browser not connected");
    return outJson({
      ok: true,
      connected: false,
      signed_in: false,
      detected_model: null,
      url: null,
    });
  }
  try {
    const page = await getGeminiPage(browser, false);
    if (!page) {
      log("cmdStatus: connected=true, no Gemini page");
      return outJson({
        ok: true,
        connected: true,
        signed_in: false,
        detected_model: null,
        url: null,
      });
    }
    const signedIn = await isSignedIn(page);
    const detectedModel = await detectModel(page);
    log(`cmdStatus: result signed_in=${signedIn}, detected_model=${detectedModel}, url=${page.url()}`);
    return outJson({
      ok: true,
      connected: true,
      signed_in: signedIn,
      detected_model: detectedModel,
      url: page.url(),
    });
  } finally {
    await minimizeChromeWindow(browser);
    await browser.close().catch(() => {});
  }
}

async function cmdOpen() {
  log("cmdOpen: starting");
  const browser = await connectOrLaunch(true);
  try {
    const page = await getGeminiPage(browser, true);
    await minimizeChromeWindow(browser);
    const signedIn = await isSignedIn(page);
    const detectedModel = await detectModel(page);
    log(`cmdOpen: result signed_in=${signedIn}, detected_model=${detectedModel}, url=${page ? page.url() : GEMINI_URL}`);
    return outJson({
      ok: true,
      connected: true,
      signed_in: signedIn,
      detected_model: detectedModel,
      url: page ? page.url() : GEMINI_URL,
    });
  } finally {
    await minimizeChromeWindow(browser);
    await browser.close().catch(() => {});
  }
}

async function cmdPrepare(opts) {
  log(`cmdPrepare: starting (mode=${opts.mode || "none"}, newChat=${!!opts.newChat})`);
  const browser = await connectOrLaunch(true);
  let shouldMinimize = false;
  try {
    const page = await getGeminiPage(browser, true);
    await restoreChromeWindow(browser, page);
    if (!(await isSignedIn(page, 12000))) {
      log("cmdPrepare: signed_in=false; leaving window visible for login");
      return outJson({
        ok: true,
        connected: true,
        signed_in: false,
        detected_model: null,
        available_models: [],
        browser: _launchedBrowser || "existing",
      });
    }

    if (opts.newChat) {
      const newChatBtn = page.locator('a[data-test-id="side-nav-sparkle-button"]').first();
      if (await newChatBtn.isVisible({ timeout: 3000 }).catch(() => false)) {
        log("cmdPrepare: clicking New Chat button");
        await newChatBtn.click();
        await page.locator('div.ql-editor.textarea[contenteditable="true"]').first().waitFor({ state: "visible", timeout: 5000 }).catch(() => {});
      } else {
        log("cmdPrepare: New Chat button not visible");
      }
    }

    const scraped = await scrapeModels(page);
    let detectedModel = scraped.detected_model;
    const availableModels = scraped.available_models;

    if (opts.mode && (!detectedModel || !detectedModel.toLowerCase().includes(opts.mode.toLowerCase()))) {
      log(`cmdPrepare: switching mode from "${detectedModel}" to "${opts.mode}"`);
      const switcher = page.locator('button[data-test-id="bard-mode-menu-button"], button[data-test-id="bard-mode-switcher"]').first();
      if (await switcher.isVisible({ timeout: 3000 }).catch(() => false)) {
        await switcher.click();
        const item = page.locator('[role="menuitemradio"]').filter({ hasText: new RegExp(opts.mode, "i") }).first();
        if (await item.isVisible({ timeout: 3000 }).catch(() => false)) {
          await item.click();
          detectedModel = await detectModel(page);
          log(`cmdPrepare: mode switch complete, detected_model="${detectedModel}"`);
        } else {
          log(`cmdPrepare: requested mode "${opts.mode}" not found in menu`);
          await page.keyboard.press("Escape").catch(() => {});
        }
        await page.locator('[role="menuitemradio"]').first().waitFor({ state: "hidden", timeout: 2000 }).catch(() => {});
        await page.waitForTimeout(200);
      }
    }

    const createImageActive = await ensureCreateImageMode(page);
    shouldMinimize = true;
    log(`cmdPrepare: done (detected_model="${detectedModel}", create_image_active=${createImageActive}, shouldMinimize=${shouldMinimize})`);

    return outJson({
      ok: true,
      connected: true,
      signed_in: true,
      detected_model: detectedModel,
      available_models: availableModels,
      create_image_active: createImageActive,
      browser: _launchedBrowser || "existing",
    });
  } finally {
    if (shouldMinimize) await minimizeChromeWindow(browser);
    await browser.close().catch(() => {});
  }
}

async function cmdClose() {
  log("cmdClose: starting");
  if (!(await isCdpUp())) {
    log("cmdClose: CDP not up; already closed");
    return outJson({ ok: true, closed: true });
  }
  const browser = await pw.chromium.connectOverCDP(CDP_URL).catch(() => null);
  if (!browser) {
    log("cmdClose: could not connectOverCDP; returning closed=true");
    return outJson({ ok: true, closed: true });
  }
  try {
    const cdp = await browser.newBrowserCDPSession();
    await cdp.send("Browser.close").catch(() => {});
    log("cmdClose: sent Browser.close");
  } catch {
    for (const ctx of browser.contexts()) {
      for (const p of ctx.pages()) {
        await p.close().catch(() => {});
      }
    }
  } finally {
    await minimizeChromeWindow(browser);
    await browser.close().catch(() => {});
  }
  return outJson({ ok: true, closed: true });
}

async function cmdGenerate(opts) {
  if (!opts.prompt) {
    return outJson({ ok: false, text: "", files: [], path: null, detected_model: null, error: "Missing --prompt" });
  }
  if (!opts.out && !(opts.outDir && opts.prefix)) {
    return outJson({ ok: false, text: "", files: [], path: null, detected_model: null, error: "Missing --out or --out-dir/--prefix" });
  }

  const promptPreview = String(opts.prompt).replace(/\s+/g, " ").slice(0, 80);
  log(`cmdGenerate: starting (mode=${opts.mode || "none"}, newChat=${!!opts.newChat}, ref=${opts.ref || "none"}, promptLen=${opts.prompt.length}, preview="${promptPreview}")`);
  const browser = await connectOrLaunch(true);
  let shouldMinimize = false;
  try {
    const page = await getGeminiPage(browser, true);
    await restoreChromeWindow(browser, page);
    if (!(await isSignedIn(page))) {
      log("cmdGenerate: signed_in=false; leaving window visible for login");
      return outJson({
        ok: false,
        path: null,
        detected_model: null,
        error: "Gemini is not signed in. Please sign in in the visible Chrome window.",
      });
    }
    shouldMinimize = true;

    if (opts.newChat) {
      const newChatBtn = page.locator('a[data-test-id="side-nav-sparkle-button"]').first();
      if (await newChatBtn.isVisible({ timeout: 3000 }).catch(() => false)) {
        log("cmdGenerate: clicking New Chat button");
        await newChatBtn.click();
        await page.locator('div.ql-editor.textarea[contenteditable="true"]').first().waitFor({ state: "visible", timeout: 5000 }).catch(() => {});
      } else {
        log("cmdGenerate: New Chat button not visible");
      }
    }

    let detectedModel = await detectModel(page);
    if (opts.mode && (!detectedModel || !detectedModel.toLowerCase().includes(opts.mode.toLowerCase()))) {
      log(`cmdGenerate: switching mode from "${detectedModel}" to "${opts.mode}"`);
      const switcher = page.locator('button[data-test-id="bard-mode-menu-button"], button[data-test-id="bard-mode-switcher"]').first();
      if (await switcher.isVisible({ timeout: 3000 }).catch(() => false)) {
        await switcher.click();
        const item = page.locator('[role="menuitemradio"]').filter({ hasText: new RegExp(opts.mode, "i") }).first();
        if (await item.isVisible({ timeout: 3000 }).catch(() => false)) {
          await item.click();
          detectedModel = await detectModel(page);
          log(`cmdGenerate: mode switch complete, detected_model="${detectedModel}"`);
        } else {
          log(`cmdGenerate: requested mode "${opts.mode}" not found in menu`);
          await page.keyboard.press("Escape").catch(() => {});
        }
      }
    }

    // Ensure Create image is active via & tools -> Create image
    const createImageActive = await ensureCreateImageMode(page);
    log(`cmdGenerate: ensureCreateImageMode=${createImageActive}`);

    // Optional reference image upload
    if (opts.ref) {
      const refPath = path.resolve(opts.ref);
      log(`cmdGenerate: uploading reference image: ${refPath}`);
      if (!fs.existsSync(refPath)) {
        return outJson({
          ok: false,
          path: null,
          detected_model: detectedModel,
          error: `Reference image not found: ${refPath}`,
        });
      }
      const toolsBtn = page.getByRole("button", { name: /& tools/i }).first();
      await toolsBtn.click();
      const uploadItem = page
        .locator('gem-menu-item-content, [role="menuitem"]')
        .filter({ hasText: /Upload files/i })
        .first();
      const [fileChooser] = await Promise.all([
        page.waitForEvent("filechooser", { timeout: 10000 }),
        uploadItem.click(),
      ]);
      await fileChooser.setFiles(refPath);
      await page.locator('button[aria-label*="Send message"]:not([disabled])').first().waitFor({ state: "visible", timeout: 5000 }).catch(() => {});
      log("cmdGenerate: reference image uploaded");
    }

    const respSelector = "response-container, model-response";
    const mediaSelector = 'img[alt*="AI generated"], response-container img, response-container video';
    const beforeRespCount = await page.locator(respSelector).count();
    const beforeMediaCount = await page.locator(mediaSelector).count();
    log(`cmdGenerate: before counts respCount=${beforeRespCount}, mediaCount=${beforeMediaCount}`);

    const promptBox = page.locator('div.ql-editor.textarea[contenteditable="true"]').first();
    await promptBox.click();
    await promptBox.fill(opts.prompt);

    const sendBtn = page.locator('button[aria-label*="Send message"]').first();
    if (await sendBtn.isVisible({ timeout: 1500 }).catch(() => false)) {
      log("cmdGenerate: sending prompt via Send button");
      await sendBtn.click();
    } else {
      log("cmdGenerate: Send button not visible; sending prompt via Enter");
      await page.keyboard.press("Enter");
    }

    // Wait up to 120s for Gemini to finish responding (new response/media + Stop button gone)
    const waitStart = Date.now();
    let lastMilestone = waitStart;
    const deadline = waitStart + 120000;
    let gotResponse = false;
    while (Date.now() < deadline) {
      const respCount = await page.locator(respSelector).count();
      const mediaCount = await page.locator(mediaSelector).count();
      const stopVisible = await page
        .locator('button[aria-label*="Stop"]')
        .first()
        .isVisible({ timeout: 200 })
        .catch(() => false);
      if (Date.now() - lastMilestone >= 5000) {
        log(`cmdGenerate: waiting... elapsed=${Date.now() - waitStart}ms, respCount=${respCount}, mediaCount=${mediaCount}, stopVisible=${stopVisible}`);
        lastMilestone = Date.now();
      }
      if ((respCount > beforeRespCount || mediaCount > beforeMediaCount) && !stopVisible) {
        await page.waitForTimeout(250);
        const stopStillVisible = await page
          .locator('button[aria-label*="Stop"]')
          .first()
          .isVisible({ timeout: 200 })
          .catch(() => false);
        if (!stopStillVisible) {
          gotResponse = true;
          log(`cmdGenerate: response complete in ${Date.now() - waitStart}ms (respCount=${respCount}, mediaCount=${mediaCount}, stopVisible=false)`);
          break;
        }
      }
      await page.waitForTimeout(150);
    }

    if (!gotResponse) {
      log(`cmdGenerate: timed out waiting for Gemini response after ${Date.now() - waitStart}ms`);
      return outJson({
        ok: false,
        text: "",
        files: [],
        path: null,
        detected_model: detectedModel,
        error: "Timed out waiting for Gemini response (120s)",
      });
    }

    // Scrape clean text from the latest response container
    let scrapedText = "";
    try {
      const respCount = await page.locator(respSelector).count();
      if (respCount > 0) {
        const latestResp = page.locator(respSelector).nth(respCount - 1);
        const bodyLoc = latestResp.locator("message-content, .markdown, .model-response-text").first();
        const targetLoc = (await bodyLoc.count()) > 0 ? bodyLoc : latestResp;
        scrapedText = ((await targetLoc.innerText().catch(() => "")) || "").trim();
      }
    } catch {
      scrapedText = "";
    }
    log(`cmdGenerate: scraped text length=${scrapedText.length}`);

    const outDir = opts.outDir
      ? path.resolve(opts.outDir)
      : path.dirname(path.resolve(opts.out));
    const prefix = opts.prefix || path.basename(path.resolve(opts.out), path.extname(opts.out));
    fs.mkdirSync(outDir, { recursive: true });

    // Download every newly generated media element
    const allMedia = page.locator(mediaSelector);
    const afterMediaCount = await allMedia.count();
    const newMediaCount = Math.max(0, afterMediaCount - beforeMediaCount);
    log(`cmdGenerate: found ${newMediaCount} new media element(s)`);
    const savedPaths = [];

    for (let idx = 0; idx < newMediaCount; idx++) {
      const mediaEl = allMedia.nth(beforeMediaCount + idx);
      const tagName = await mediaEl.evaluate((el) => (el.tagName || "").toLowerCase()).catch(() => "img");
      const src = (await mediaEl.getAttribute("src").catch(() => "")) || "";
      const srcDisplay = src.startsWith("data:") ? `${src.slice(0, 60)}...(data URI, len=${src.length})` : src;
      const dims = await mediaEl.evaluate((el) => ({ w: el.naturalWidth || el.videoWidth || 0, h: el.naturalHeight || el.videoHeight || 0 })).catch(() => ({ w: 0, h: 0 }));
      let ext = tagName === "video" ? ".mp4" : ".png";
      if (src) {
        const m = src.match(/\.(png|jpe?g|webp|mp4)(?:[?#]|$)/i);
        if (m) ext = "." + m[1].toLowerCase().replace("jpeg", "jpg");
      }
      const targetPath =
        !opts.outDir && opts.out && newMediaCount === 1
          ? path.resolve(opts.out)
          : path.join(outDir, `${prefix}_${idx + 1}${ext}`);

      let saved = false;
      let method = "none";
      try {
        await mediaEl.hover();
        const container = mediaEl.locator("xpath=ancestor::div[contains(@class,'overlay-container')]").first();
        const moreBtn = container
          .locator('generated-image-overflow-menu button[aria-label="More options"], button[aria-label="More options"]')
          .first();
        if (await moreBtn.isVisible({ timeout: 1500 }).catch(() => false)) {
          await moreBtn.click();
          const dlMenuItem = page
            .locator('[role="menu"].generated-image-overflow-menu [role="menuitem"]:has-text("Download"), [role="menuitem"]:has-text("Download")')
            .first();
          if (await dlMenuItem.isVisible({ timeout: 2000 }).catch(() => false)) {
            const [download] = await Promise.all([
              page.waitForEvent("download", { timeout: 20000 }),
              dlMenuItem.click(),
            ]);
            await download.saveAs(targetPath);
            saved = true;
            method = "overflow menu";
          } else {
            await page.keyboard.press("Escape").catch(() => {});
          }
        }
      } catch {
        await page.keyboard.press("Escape").catch(() => {});
        saved = false;
      }

      if (!saved) {
        let lightboxOpened = false;
        try {
          await mediaEl.click();
          lightboxOpened = true;
          const lbDl = page
            .locator(
              'button[aria-label*="Download" i], [role="menuitem"]:has-text("Download"), gem-menu-item-content:has-text("Download image"), gem-menu-item-content:has-text("Download")'
            )
            .first();
          if (await lbDl.isVisible({ timeout: 3000 }).catch(() => false)) {
            const [download] = await Promise.all([
              page.waitForEvent("download", { timeout: 20000 }),
              lbDl.click(),
            ]);
            await download.saveAs(targetPath);
            saved = true;
            method = "lightbox";
          }
        } catch {
          saved = false;
        } finally {
          if (lightboxOpened) {
            await page.keyboard.press("Escape").catch(() => {});
          }
        }
      }

      if (!saved && src && src.startsWith("http")) {
        log(`Download button not triggered; falling back to direct src fetch for ${targetPath}`);
        try {
          const resp = await page.request.get(src);
          const buf = await resp.body();
          fs.writeFileSync(targetPath, buf);
          saved = true;
          method = "direct src fetch";
        } catch {
          saved = false;
        }
      }

      let finalPath = targetPath;
      if (!saved) {
        log(`Falling back to element screenshot for ${targetPath}`);
        const fallbackPng = targetPath.endsWith(".mp4") ? targetPath.replace(/\.mp4$/i, ".png") : targetPath;
        await mediaEl.screenshot({ path: fallbackPng });
        finalPath = fallbackPng;
        method = "element screenshot";
      }
      savedPaths.push(finalPath);
      let fileSize = 0;
      try {
        fileSize = fs.statSync(finalPath).size;
      } catch {
        fileSize = 0;
      }
      log(`cmdGenerate: media[${idx}] saved via ${method} | src=${srcDisplay} | path=${finalPath} | size=${fileSize} bytes | natural=${dims.w}x${dims.h}`);
    }

    return outJson({
      ok: true,
      text: scrapedText,
      files: savedPaths,
      path: savedPaths[0] || null,
      detected_model: detectedModel,
      error: null,
    });
  } catch (err) {
    return outJson({
      ok: false,
      text: "",
      files: [],
      path: null,
      detected_model: null,
      error: String(err && err.message ? err.message : err),
    });
  } finally {
    if (shouldMinimize) await minimizeChromeWindow(browser);
    await browser.close().catch(() => {});
  }
}

async function downloadMediaFromPage(page, beforeMediaCount, outDir, prefix, singleOutPath = null) {
  const mediaSelector = 'img[alt*="AI generated"], response-container img, response-container video';
  const allMedia = page.locator(mediaSelector);
  const afterMediaCount = await allMedia.count();
  const newMediaCount = Math.max(0, afterMediaCount - beforeMediaCount);
  log(`downloadMediaFromPage: found ${newMediaCount} new media element(s)`);
  if (newMediaCount === 0) {
    return { savedPaths: [], primaryInfo: null };
  }

  fs.mkdirSync(outDir, { recursive: true });
  const savedPaths = [];
  let primaryInfo = null;

  for (let idx = 0; idx < newMediaCount; idx++) {
    const mediaEl = allMedia.nth(beforeMediaCount + idx);
    const tagName = await mediaEl.evaluate((el) => (el.tagName || "").toLowerCase()).catch(() => "img");
    const src = (await mediaEl.getAttribute("src").catch(() => "")) || "";
    const srcDisplay = src.startsWith("data:") ? `${src.slice(0, 60)}...(data URI, len=${src.length})` : src;
    const dims = await mediaEl
      .evaluate((el) => ({ w: el.naturalWidth || el.videoWidth || 0, h: el.naturalHeight || el.videoHeight || 0 }))
      .catch(() => ({ w: 0, h: 0 }));
    let ext = tagName === "video" ? ".mp4" : ".png";
    if (src) {
      const m = src.match(/\.(png|jpe?g|webp|mp4)(?:[?#]|$)/i);
      if (m) ext = "." + m[1].toLowerCase().replace("jpeg", "jpg");
    }
    const targetPath =
      singleOutPath && newMediaCount === 1
        ? path.resolve(singleOutPath)
        : path.join(outDir, `${prefix}_${idx + 1}${ext}`);

    let saved = false;
    let method = "none";
    try {
      const directDlBtn = page.locator('download-generated-image-button button[aria-label="Download full size image"]').nth(beforeMediaCount + idx);
      const dlTarget = (await directDlBtn.isVisible({ timeout: 1000 }).catch(() => false))
        ? directDlBtn
        : page.locator('download-generated-image-button button[aria-label="Download full size image"]').first();
      if (await dlTarget.isVisible({ timeout: 1000 }).catch(() => false)) {
        const [download] = await Promise.all([
          page.waitForEvent("download", { timeout: 20000 }),
          dlTarget.click(),
        ]);
        await download.saveAs(targetPath);
        saved = true;
        method = "direct download button";
      }
    } catch {
      saved = false;
    }

    if (!saved) {
      try {
        await mediaEl.hover();
        const container = mediaEl.locator("xpath=ancestor::div[contains(@class,'overlay-container')]").first();
        const moreBtn = container
          .locator('generated-image-overflow-menu button[aria-label="More options"], button[aria-label="More options"]')
          .first();
        if (await moreBtn.isVisible({ timeout: 1500 }).catch(() => false)) {
          await moreBtn.click();
          const dlMenuItem = page
            .locator('[role="menu"].generated-image-overflow-menu [role="menuitem"]:has-text("Download"), [role="menuitem"]:has-text("Download")')
            .first();
          if (await dlMenuItem.isVisible({ timeout: 2000 }).catch(() => false)) {
            const [download] = await Promise.all([
              page.waitForEvent("download", { timeout: 20000 }),
              dlMenuItem.click(),
            ]);
            await download.saveAs(targetPath);
            saved = true;
            method = "overflow menu";
          } else {
            await page.keyboard.press("Escape").catch(() => {});
          }
        }
      } catch {
        await page.keyboard.press("Escape").catch(() => {});
        saved = false;
      }
    }

    if (!saved) {
      let lightboxOpened = false;
      try {
        await mediaEl.click();
        lightboxOpened = true;
        const lbDl = page
          .locator(
            'button[aria-label*="Download" i], [role="menuitem"]:has-text("Download"), gem-menu-item-content:has-text("Download image"), gem-menu-item-content:has-text("Download")'
          )
          .first();
        if (await lbDl.isVisible({ timeout: 3000 }).catch(() => false)) {
          const [download] = await Promise.all([
            page.waitForEvent("download", { timeout: 20000 }),
            lbDl.click(),
          ]);
          await download.saveAs(targetPath);
          saved = true;
          method = "lightbox";
        }
      } catch {
        saved = false;
      } finally {
        if (lightboxOpened) {
          await page.keyboard.press("Escape").catch(() => {});
        }
      }
    }

    if (!saved && src && src.startsWith("http")) {
      log(`Download button not triggered; falling back to direct src fetch for ${targetPath}`);
      try {
        const resp = await page.request.get(src);
        const buf = await resp.body();
        fs.writeFileSync(targetPath, buf);
        saved = true;
        method = "direct src fetch";
      } catch {
        saved = false;
      }
    }

    let finalPath = targetPath;
    if (!saved) {
      log(`Falling back to element screenshot for ${targetPath}`);
      const fallbackPng = targetPath.endsWith(".mp4") ? targetPath.replace(/\.mp4$/i, ".png") : targetPath;
      await mediaEl.screenshot({ path: fallbackPng });
      finalPath = fallbackPng;
      method = "element screenshot";
    }
    savedPaths.push(finalPath);
    let fileSize = 0;
    try {
      fileSize = fs.statSync(finalPath).size;
    } catch {
      fileSize = 0;
    }
    if (!primaryInfo) {
      primaryInfo = { file: finalPath, width: dims.w, height: dims.h, size: fileSize };
    }
    log(`downloadMediaFromPage: media[${idx}] saved via ${method} | src=${srcDisplay} | path=${finalPath} | size=${fileSize} bytes | natural=${dims.w}x${dims.h}`);
  }

  return { savedPaths, primaryInfo };
}

async function deleteGeminiChat(page) {
  try {
    const menuBtn = page.locator('button[aria-label="Open menu for conversation actions."]').first();
    if (!(await menuBtn.isVisible({ timeout: 2000 }).catch(() => false))) {
      log("deleteGeminiChat: conversation actions menu button not visible; skipping");
      return false;
    }
    await menuBtn.click();
    const deleteItem = page.locator('[role="menuitem"]:has-text("Delete"), button:has-text("Delete")').first();
    if (!(await deleteItem.isVisible({ timeout: 2000 }).catch(() => false))) {
      await page.keyboard.press("Escape").catch(() => {});
      log("deleteGeminiChat: Delete menu item not visible; skipping");
      return false;
    }
    await deleteItem.click();
    const confirmBtn = page
      .locator('mat-dialog-container button:has-text("Delete"), [role="dialog"] button:has-text("Delete"), button[data-test-id="confirm-button"]')
      .first();
    if (await confirmBtn.isVisible({ timeout: 2500 }).catch(() => false)) {
      await confirmBtn.click();
      await confirmBtn.waitFor({ state: "hidden", timeout: 3000 }).catch(() => {});
      log("deleteGeminiChat: chat deleted");
      return true;
    }
    await page.keyboard.press("Escape").catch(() => {});
    log("deleteGeminiChat: confirm Delete button not visible");
    return false;
  } catch (err) {
    log(`deleteGeminiChat error (non-fatal): ${err && err.message ? err.message : err}`);
    return false;
  }
}

async function closeOrResetTab(context, page) {
  const geminiPages = context.pages().filter((p) => !p.isClosed() && (p.url() || "").includes("gemini.google.com"));
  if (geminiPages.length > 1) {
    log(`closeOrResetTab: closing tab (${geminiPages.length} Gemini tabs open)`);
    await page.close().catch(() => {});
  } else {
    log("closeOrResetTab: last Gemini tab; navigating back to /app and priming Create image mode");
    await page.goto(GEMINI_URL, { waitUntil: "domcontentloaded", timeout: 30000 }).catch(() => {});
    await page.locator('div.ql-editor.textarea[contenteditable="true"]').first().waitFor({ state: "visible", timeout: 10000 }).catch(() => {});
    await ensureCreateImageMode(page).catch((err) => {
      log(`closeOrResetTab: ensureCreateImageMode warning: ${err && err.message ? err.message : err}`);
    });
  }
}

function isGeminiGenRequest(req) {
  if (!req || req.method() !== "POST") return false;
  const u = req.url() || "";
  return u.includes("StreamGenerate") || u.includes("BardFrontendService");
}

function attachNetworkWatcher(entry, onNetworkDone) {
  const { page } = entry;
  if (entry._cleanupNet) entry._cleanupNet();

  let settled = false;
  let sawStop = false;
  let stopGoneSince = 0;
  let lastRespTextLen = -1;
  let textStableSince = 0;
  const watchStart = Date.now();

  const finish = (reason) => {
    if (settled) return;
    settled = true;
    if (entry._pollTimer) {
      clearInterval(entry._pollTimer);
      entry._pollTimer = null;
    }
    if (entry._cleanupNet) entry._cleanupNet();
    log(`domWatcher[${entry.job.job_id}]: finished (${reason})`);
    onNetworkDone(entry);
  };

  const onReq = (req) => {
    if (isGeminiGenRequest(req)) {
      entry._genRequestStarted = true;
    }
  };
  const onClose = () => finish("page_closed");

  page.on("request", onReq);
  page.on("close", onClose);

  entry._cleanupNet = () => {
    if (entry._pollTimer) {
      clearInterval(entry._pollTimer);
      entry._pollTimer = null;
    }
    page.off("request", onReq);
    page.off("close", onClose);
    entry._cleanupNet = null;
  };

  const pollDom = async () => {
    if (settled || page.isClosed()) return;
    try {
      const state = await page.evaluate((beforeCount) => {
        const mediaEls = Array.from(
          document.querySelectorAll('img[alt*="AI generated"], response-container img, response-container video')
        );
        const newEls = mediaEls.slice(beforeCount);
        const mediaReady = newEls.some((el) => {
          const tag = (el.tagName || "").toLowerCase();
          if (tag === "video") {
            return Boolean(el.currentSrc || el.src);
          }
          const src = el.getAttribute("src") || "";
          return (
            src.startsWith("blob:") ||
            src.startsWith("https://lh3.googleusercontent.com/") ||
            src.startsWith("data:") ||
            el.matches('img[alt*="AI generated"]')
          );
        });
        const stopBtn = document.querySelector('button[aria-label*="Stop"]');
        const stopVisible = Boolean(stopBtn && stopBtn.offsetParent !== null);
        const turns = document.querySelectorAll("response-container, model-response");
        const lastTurn = turns.length > 0 ? turns[turns.length - 1] : null;
        const respTextLen = lastTurn ? (lastTurn.innerText || "").trim().length : 0;
        return { mediaReady, stopVisible, respTextLen };
      }, entry.beforeMediaCount || 0);

      if (state.mediaReady) {
        finish("media_ready");
        return;
      }

      const now = Date.now();
      if (state.stopVisible) {
        sawStop = true;
        stopGoneSince = 0;
      } else if (sawStop || now - watchStart >= 6000) {
        if (!stopGoneSince) stopGoneSince = now;
        if (state.respTextLen > 0) {
          if (state.respTextLen !== lastRespTextLen) {
            lastRespTextLen = state.respTextLen;
            textStableSince = now;
          } else if (now - textStableSince >= 2000 && now - stopGoneSince >= 1500) {
            finish("response_settled");
            return;
          }
        }
      }
    } catch {
      // Ignore transient navigation/evaluation errors while tab is updating
    }
  };

  const signalName = `__nbDomSignal_${String(entry.job.job_id).replace(/[^a-zA-Z0-9_]/g, "_")}`;
  page.exposeFunction(signalName, (reason) => {
    finish(reason || "dom_observer");
  }).catch(() => {});

  page.evaluate(({ beforeCount, cbName }) => {
    if (window.__nbObserverCleanup) {
      try { window.__nbObserverCleanup(); } catch {}
    }
    let done = false;
    let stopButtonFound = false;
    let settleTimer = null;

    const hasGeneratedMedia = () => {
      const dlBtns = document.querySelectorAll('download-generated-image-button button[aria-label="Download full size image"]');
      if (dlBtns.length > beforeCount) return true;
      const mediaEls = Array.from(
        document.querySelectorAll('img[alt*="AI generated"], response-container img, response-container video')
      );
      const newEls = mediaEls.slice(beforeCount);
      return newEls.some((el) => {
        const tag = (el.tagName || "").toLowerCase();
        if (tag === "video") return Boolean(el.currentSrc || el.src);
        const src = el.getAttribute("src") || "";
        return (
          src.startsWith("blob:") ||
          src.startsWith("https://lh3.googleusercontent.com/") ||
          src.startsWith("data:") ||
          el.matches('img[alt*="AI generated"]')
        );
      });
    };

    const isStopVisible = () => {
      const stopBtn = document.querySelector('button[aria-label*="Stop"]');
      return Boolean(stopBtn && stopBtn.offsetParent !== null);
    };

    const triggerDone = (reason) => {
      if (done) return;
      done = true;
      if (settleTimer) {
        clearTimeout(settleTimer);
        settleTimer = null;
      }
      if (window.__nbObserverCleanup) {
        try { window.__nbObserverCleanup(); } catch {}
      }
      if (typeof window[cbName] === "function") window[cbName](reason);
    };

    const checkState = () => {
      if (done) return true;
      if (hasGeneratedMedia()) {
        triggerDone("media_ready_observer");
        return true;
      }
      const stopVis = isStopVisible();
      if (stopVis) {
        stopButtonFound = true;
        if (settleTimer) {
          clearTimeout(settleTimer);
          settleTimer = null;
        }
      } else if (stopButtonFound && !settleTimer) {
        settleTimer = setTimeout(() => {
          settleTimer = null;
          if (done) return;
          if (hasGeneratedMedia() || !isStopVisible()) {
            triggerDone("generation_stopped");
          }
        }, 500);
      }
      return false;
    };

    if (checkState()) return;
    const observer = new MutationObserver(() => {
      checkState();
    });
    observer.observe(document.body || document.documentElement, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ["src", "alt", "aria-label", "style", "class"],
    });
    const intervalId = setInterval(() => {
      checkState();
    }, 500);
    window.__nbObserverCleanup = () => {
      done = true;
      if (settleTimer) {
        clearTimeout(settleTimer);
        settleTimer = null;
      }
      clearInterval(intervalId);
      observer.disconnect();
    };
  }, { beforeCount: entry.beforeMediaCount || 0, cbName: signalName }).catch(() => {});

  entry._pollTimer = setInterval(pollDom, 3000);
}

async function triggerMigRetry(page) {
  const redoBtn = page.locator('regenerate-button button, button[aria-label="Redo"]').first();
  if ((await redoBtn.isVisible({ timeout: 3000 }).catch(() => false)) && (await redoBtn.isEnabled({ timeout: 3000 }).catch(() => false))) {
    try {
      log("triggerMigRetry: clicking Redo button");
      await redoBtn.scrollIntoViewIfNeeded({ timeout: 2000 }).catch(() => {});
      await redoBtn.click({ timeout: 5000 });
      const tryAgain = page.locator('gem-menu-item[role="menuitem"]:has-text("Try again"), gem-menu-item-content:has-text("Try again"), [role="menuitem"]:has-text("Try again"), button:has-text("Try again")').first();
      if (await tryAgain.isVisible({ timeout: 3000 }).catch(() => false)) {
        log("triggerMigRetry: clicking Try again");
        await tryAgain.click({ timeout: 5000 });
      }
      return true;
    } catch (err) {
      log(`triggerMigRetry: Redo click failed (${err && err.message ? err.message : err}); falling back to Edit prompt`);
    }
  }

  const editBtn = page.locator('button[data-test-id="prompt-edit-button"], button[aria-label="Edit"]').first();
  if ((await editBtn.isVisible({ timeout: 3000 }).catch(() => false)) && (await editBtn.isEnabled({ timeout: 3000 }).catch(() => false))) {
    log("triggerMigRetry: falling back to Edit prompt + append space + Update");
    await editBtn.click();
    const editBox = page.locator('div.ql-editor.textarea[contenteditable="true"], textarea').first();
    await editBox.waitFor({ state: "visible", timeout: 2500 }).catch(() => {});
    await editBox.click();
    await page.keyboard.press("End");
    await page.keyboard.type(" ");
    const updateBtn = page.locator(".edit-button-area .update-button button").first();
    if (await updateBtn.isVisible({ timeout: 2000 }).catch(() => false)) {
      await updateBtn.click();
      return true;
    }
  }
  return false;
}

async function cmdDaemon() {
  log("cmdDaemon: starting persistent two-queue daemon");
  const parentPidIdx = process.argv.indexOf("--parent-pid");
  const parentPid = parentPidIdx !== -1 ? Number(process.argv[parentPidIdx + 1]) : 0;
  let parentWatchdog = null;
  const browser = await connectOrLaunch(true);
  const context = browser.contexts()[0] || (await browser.newContext());
  const firstPage = await getGeminiPage(browser, true);
  let signedIn = await isSignedIn(firstPage, 8000);
  if (signedIn) {
    await minimizeChromeWindow(browser);
  } else {
    await restoreChromeWindow(browser, firstPage);
    log("cmdDaemon: not signed in yet; leaving Chrome visible for login");
  }

  const submissionQueue = [];
  const downloadQueue = [];
  const activeEntries = new Set();
  let isIdleEmitted = false;
  let shuttingDown = false;
  let isDownloading = false;
  let tabCyclerTimer = null;
  let tabCycleIdx = 0;
  let wakeResolve = null;

  const syncTabCycler = () => {
    const shouldCycle = !shuttingDown && activeEntries.size > 1 && submissionQueue.length === 0 && !isDownloading;
    if (shouldCycle && !tabCyclerTimer) {
      tabCyclerTimer = setInterval(() => {
        if (shuttingDown || activeEntries.size <= 1 || submissionQueue.length > 0 || isDownloading) return;
        const entries = Array.from(activeEntries);
        if (entries.length <= 1) return;
        const target = entries[tabCycleIdx % entries.length];
        tabCycleIdx = (tabCycleIdx + 1) % entries.length;
        if (target && target.page && !target.page.isClosed()) {
          target.page.bringToFront().catch(() => {});
        }
      }, 2000);
    } else if (!shouldCycle && tabCyclerTimer) {
      clearInterval(tabCyclerTimer);
      tabCyclerTimer = null;
    }
  };

  const wake = () => {
    if (wakeResolve) {
      const r = wakeResolve;
      wakeResolve = null;
      r();
    }
  };

  const waitForWork = () => {
    if (submissionQueue.length > 0 || downloadQueue.length > 0 || shuttingDown) return Promise.resolve();
    return new Promise((resolve) => {
      wakeResolve = resolve;
    });
  };

  const shutdown = async (reason) => {
    if (shuttingDown) return;
    shuttingDown = true;
    log(`cmdDaemon: shutting down (${reason})`);
    if (parentWatchdog) {
      clearInterval(parentWatchdog);
      parentWatchdog = null;
    }
    if (tabCyclerTimer) {
      clearInterval(tabCyclerTimer);
      tabCyclerTimer = null;
    }
    wake();
    for (const entry of activeEntries) {
      if (entry._cleanupNet) entry._cleanupNet();
    }
    try {
      const cdp = await browser.newBrowserCDPSession();
      await cdp.send("Browser.close").catch(() => {});
      await cdp.detach().catch(() => {});
    } catch {}
    await browser.close().catch(() => {});
    if (_spawnedChromePid) {
      try {
        process.kill(_spawnedChromePid);
      } catch {}
    }
    process.exit(0);
  };

  process.stdin.setEncoding("utf8");
  let stdinBuf = "";
  process.stdin.on("data", (chunk) => {
    stdinBuf += chunk;
    let nl;
    while ((nl = stdinBuf.indexOf("\n")) !== -1) {
      const line = stdinBuf.slice(0, nl).trim();
      stdinBuf = stdinBuf.slice(nl + 1);
      if (!line) continue;
      try {
        const msg = JSON.parse(line);
        if (msg.cmd === "enqueue") {
          submissionQueue.push(msg);
          isIdleEmitted = false;
          outJson({ event: "queued", job_id: msg.job_id });
          log(`cmdDaemon: enqueued job_id=${msg.job_id} (submissionQueue=${submissionQueue.length})`);
          wake();
        } else if (msg.cmd === "shutdown") {
          shutdown("stdin_shutdown_cmd");
        } else {
          log(`cmdDaemon: unknown stdin cmd=${msg.cmd}`);
        }
      } catch (err) {
        log(`cmdDaemon: invalid JSON on stdin: ${err && err.message ? err.message : err}`);
      }
    }
  });
  process.stdin.on("end", () => shutdown("stdin_end"));
  process.stdin.on("close", () => shutdown("stdin_close"));
  process.on("SIGINT", () => shutdown("SIGINT"));
  process.on("SIGTERM", () => shutdown("SIGTERM"));

  if (Number.isInteger(parentPid) && parentPid > 0) {
    parentWatchdog = setInterval(() => {
      try {
        process.kill(parentPid, 0);
      } catch (err) {
        if (!err || err.code !== "EPERM") {
          log(`parentPid=${parentPid} exited; closing Chrome and exiting daemon`);
          shutdown("parent_exited");
        }
      }
    }, 2000);
  }

  outJson({ event: "ready" });
  log("cmdDaemon: emitted ready");

  while (!shuttingDown) {
    // 1. Strict priority: drain submissionQueue first
    if (submissionQueue.length > 1 && !shuttingDown) {
      const usedPages = new Set(Array.from(activeEntries).map((e) => e.page));
      const idleCount = context
        .pages()
        .filter((p) => !p.isClosed() && (p.url() || "").includes("gemini.google.com") && !usedPages.has(p)).length;
      const neededExtra = Math.max(0, submissionQueue.length - idleCount);
      if (neededExtra > 0) {
        log(`cmdDaemon: pre-opening ${neededExtra} extra Gemini tab(s) in parallel`);
        await Promise.all(
          Array.from({ length: neededExtra }, async () => {
            const p = await context.newPage();
            await p.goto(GEMINI_URL, { waitUntil: "domcontentloaded", timeout: 30000 });
            return p;
          })
        ).catch((err) => {
          log(`cmdDaemon: parallel tab pre-open warning: ${err && err.message ? err.message : err}`);
        });
      }
    }
    while (submissionQueue.length > 0 && !shuttingDown) {
      const job = submissionQueue.shift();
      const tStart = Date.now();
      let page = null;
      try {
        // Reuse single idle Gemini tab for first active job; newPage for concurrent jobs
        const usedPages = new Set(Array.from(activeEntries).map((e) => e.page));
        const idleGemini = context
          .pages()
          .find((p) => !p.isClosed() && (p.url() || "").includes("gemini.google.com") && !usedPages.has(p));
        if (idleGemini) {
          page = idleGemini;
        } else {
          page = await context.newPage();
          await page.goto(GEMINI_URL, { waitUntil: "domcontentloaded", timeout: 30000 });
        }
        attachPageListeners(page);
        await restoreChromeWindow(browser, page);

        signedIn = await isSignedIn(page, 12000);
        if (!signedIn) {
          throw new Error("Gemini is not signed in. Please sign in in the visible Chrome window.");
        }

        let detectedModel = await detectModel(page);
        if (job.model && (!detectedModel || !detectedModel.toLowerCase().includes(job.model.toLowerCase()))) {
          const switcher = page.locator('button[data-test-id="bard-mode-menu-button"], button[data-test-id="bard-mode-switcher"]').first();
          if (await switcher.isVisible({ timeout: 3000 }).catch(() => false)) {
            await switcher.click();
            const item = page.locator('[role="menuitemradio"]').filter({ hasText: new RegExp(job.model, "i") }).first();
            if (await item.isVisible({ timeout: 3000 }).catch(() => false)) {
              await item.click();
              await page.locator('[role="menuitemradio"]').first().waitFor({ state: "hidden", timeout: 2000 }).catch(() => {});
              detectedModel = await detectModel(page);
            } else {
              await page.keyboard.press("Escape").catch(() => {});
            }
          }
        }

        let isTempChat = false;
        const tempChatBtn = page.locator('button[aria-label="Temporary chat"], button[data-test-id="temp-chat-button"]').first();
        if (await tempChatBtn.isVisible({ timeout: 1500 }).catch(() => false)) {
          await tempChatBtn.click().catch(() => {});
          await page.waitForTimeout(200);
          isTempChat = true;
          log(`cmdDaemon: enabled Temporary Chat for job_id=${job.job_id}`);
        }

        await ensureCreateImageMode(page);

        if (job.ref) {
          const refPath = path.resolve(job.ref);
          if (!fs.existsSync(refPath)) throw new Error(`Reference image not found: ${refPath}`);
          const toolsBtn = page.getByRole("button", { name: /& tools/i }).first();
          await toolsBtn.click();
          const uploadItem = page.locator('gem-menu-item-content, [role="menuitem"]').filter({ hasText: /Upload files/i }).first();
          const [fileChooser] = await Promise.all([
            page.waitForEvent("filechooser", { timeout: 10000 }),
            uploadItem.click(),
          ]);
          await fileChooser.setFiles(refPath);
          await page.locator('button[aria-label*="Send message"]:not([disabled])').first().waitFor({ state: "visible", timeout: 5000 }).catch(() => {});
        }

        const mediaSelector = 'img[alt*="AI generated"], response-container img, response-container video';
        const beforeMediaCount = await page.locator(mediaSelector).count();

        const entry = {
          job,
          page,
          tStart,
          detectedModel,
          beforeMediaCount,
          isTempChat,
          retryCount: 0,
          _genRequestStarted: false,
          _cleanupNet: null,
        };
        activeEntries.add(entry);
        attachNetworkWatcher(entry, (doneEntry) => {
          if (!shuttingDown && activeEntries.has(doneEntry)) {
            downloadQueue.push(doneEntry);
            wake();
          }
        });

        const promptBox = page.locator('div.ql-editor.textarea[contenteditable="true"]').first();
        await promptBox.click();
        await promptBox.fill(job.prompt);

        const sendBtn = page.locator('button[aria-label*="Send message"]').first();
        if (await sendBtn.isVisible({ timeout: 1500 }).catch(() => false)) {
          await sendBtn.click();
        } else {
          await page.keyboard.press("Enter");
        }

        // Wait until generation confirmed started (Stop visible OR generation POST started, up to 30s + 500ms)
        const startDeadline = Date.now() + 30500;
        const stopLoc = page.locator('button[aria-label*="Stop"]').first();
        while (Date.now() < startDeadline) {
          if (entry._genRequestStarted || (await stopLoc.isVisible({ timeout: 100 }).catch(() => false))) {
            break;
          }
        }

        const tabIndex = context.pages().indexOf(page);
        outJson({ event: "submitted", job_id: job.job_id, tab_index: tabIndex });
        log(`cmdDaemon: submitted job_id=${job.job_id} on tab_index=${tabIndex}`);
      } catch (err) {
        const errMsg = String(err && err.message ? err.message : err);
        log(`cmdDaemon: submission failed for job_id=${job.job_id}: ${errMsg}`);
        outJson({ event: "job_failed", job_id: job.job_id, error: errMsg, retry_count: 0 });
        if (page) {
          await closeOrResetTab(context, page).catch(() => {});
        }
      }
    }

    // 2. Download Queue (only when submissionQueue is empty)
    syncTabCycler();
    if (submissionQueue.length === 0 && downloadQueue.length > 0 && !shuttingDown) {
      isDownloading = true;
      syncTabCycler();
      const entry = downloadQueue.shift();
      const { job, page } = entry;
      try {
        await page.bringToFront().catch(() => {});
        // Verify Stop button has disappeared (brief wait if Chrome was throttled)
        const stopLoc = page.locator('button[aria-label*="Stop"]').first();
        if (await stopLoc.isVisible({ timeout: 200 }).catch(() => false)) {
          await stopLoc.waitFor({ state: "hidden", timeout: 30000 }).catch(() => {});
        }

        const outDir = path.resolve(job.out_dir || job.output_dir || "outputs");
        const prefix = job.prefix || job.filename_prefix || job.job_id || "nano_banana";
        const { savedPaths, primaryInfo } = await downloadMediaFromPage(page, entry.beforeMediaCount, outDir, prefix, null);

        if (savedPaths.length === 0 || !primaryInfo) {
          const respText = await page
            .evaluate(() => {
              const turns = document.querySelectorAll("response-container, model-response");
              const last = turns.length > 0 ? turns[turns.length - 1] : null;
              return last ? (last.innerText || "").trim() : "";
            })
            .catch(() => "");
          const isPolicyRefusal = Boolean(
            respText &&
              /cannot|can't|unable to|policy|guidelines|not able to|against my|violates|sorry/i.test(respText)
          );
          if (entry.retryCount < 1) {
            entry.retryCount += 1;
            log(
              `cmdDaemon: ${isPolicyRefusal ? "policy refusal" : "no media"} for job_id=${job.job_id}; attempting 1x retry`
            );
            attachNetworkWatcher(entry, (doneEntry) => {
              if (!shuttingDown && activeEntries.has(doneEntry)) {
                downloadQueue.push(doneEntry);
                wake();
              }
            });
            const retried = await triggerMigRetry(page);
            if (retried) {
              continue;
            }
            if (entry._cleanupNet) entry._cleanupNet();
          }
          const snippet = respText ? respText.replace(/\s+/g, " ").slice(0, 180) : "";
          throw new Error(
            isPolicyRefusal && snippet
              ? `Gemini refused this prompt: ${snippet}`
              : snippet
                ? `No generated image found after 1 retry (${snippet})`
                : "No generated image found after 1 retry"
          );
        }

        if (!entry.isTempChat) {
          await deleteGeminiChat(page);
        }
        await closeOrResetTab(context, page);
        activeEntries.delete(entry);
        isDownloading = false;
        syncTabCycler();

        const durationS = Math.round(((Date.now() - entry.tStart) / 1000) * 10) / 10;
        outJson({
          event: "image_done",
          job_id: job.job_id,
          file: primaryInfo.file,
          width: primaryInfo.width,
          height: primaryInfo.height,
          size: primaryInfo.size,
          detected_model: entry.detectedModel,
          retry_count: entry.retryCount,
          duration_s: durationS,
        });
      } catch (err) {
        const errMsg = String(err && err.message ? err.message : err);
        log(`cmdDaemon: download/retry failed for job_id=${job.job_id}: ${errMsg}`);
        activeEntries.delete(entry);
        isDownloading = false;
        syncTabCycler();
        if (entry._cleanupNet) entry._cleanupNet();
        if (!entry.isTempChat) {
          await deleteGeminiChat(page).catch(() => {});
        }
        await closeOrResetTab(context, page).catch(() => {});
        outJson({
          event: "job_failed",
          job_id: job.job_id,
          error: errMsg,
          retry_count: entry.retryCount,
        });
      }
    }

    // 3. Idle check
    if (submissionQueue.length === 0 && downloadQueue.length === 0 && activeEntries.size === 0 && !shuttingDown) {
      if (!isIdleEmitted) {
        if (signedIn) {
          await minimizeChromeWindow(browser);
        }
        outJson({ event: "idle" });
        isIdleEmitted = true;
        log("cmdDaemon: emitted idle");
      }
      await waitForWork();
    } else if (submissionQueue.length === 0 && downloadQueue.length === 0 && !shuttingDown) {
      await waitForWork();
    }
  }
}

(async () => {
  const { cmd, opts } = parseArgs(process.argv);
  if (cmd === "status") await cmdStatus();
  else if (cmd === "open") await cmdOpen();
  else if (cmd === "prepare") await cmdPrepare(opts);
  else if (cmd === "close") await cmdClose();
  else if (cmd === "generate") await cmdGenerate(opts);
  else if (cmd === "daemon") await cmdDaemon();
  else outJson({ ok: false, error: `Unknown command: ${cmd}` });
})().catch((err) => {
  outJson({ ok: false, error: String(err && err.message ? err.message : err) });
  process.exit(1);
});

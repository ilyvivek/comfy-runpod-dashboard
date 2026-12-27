#!/usr/bin/env node
/**
 * Visible-Chrome CDP driver for Gemini Web (Nano Banana).
 *
 * Commands (prints a single JSON line to stdout):
 *   node scripts/nano_banana_driver.js status
 *   node scripts/nano_banana_driver.js open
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
  if (await isCdpUp()) return;
  if (!fs.existsSync(CHROME_EXE)) {
    throw new Error(`Chrome executable not found at ${CHROME_EXE}`);
  }
  fs.mkdirSync(PROFILE_DIR, { recursive: true });
  const child = spawn(
    CHROME_EXE,
    [
      `--remote-debugging-port=${CDP_PORT}`,
      `--user-data-dir=${PROFILE_DIR}`,
      "--no-first-run",
      "--no-default-browser-check",
      GEMINI_URL,
    ],
    { detached: true, stdio: "ignore", windowsHide: false }
  );
  child.unref();

  const deadline = Date.now() + 15000;
  while (Date.now() < deadline) {
    if (await isCdpUp()) return;
    await new Promise((r) => setTimeout(r, 400));
  }
  throw new Error("Timed out waiting for visible Chrome CDP on port 9333");
}

async function connectOrLaunch(launchIfMissing = false) {
  if (!(await isCdpUp())) {
    if (!launchIfMissing) return null;
    await ensureChromeVisible();
  }
  return await pw.chromium.connectOverCDP(CDP_URL);
}

async function getGeminiPage(browser, navigateIfMissing = true) {
  const contexts = browser.contexts();
  const ctx = contexts[0] || (await browser.newContext());
  const pages = ctx.pages();
  let page = pages.find((p) => (p.url() || "").includes("gemini.google.com"));
  if (!page && navigateIfMissing) {
    page = pages[0] || (await ctx.newPage());
    await page.goto(GEMINI_URL, { waitUntil: "domcontentloaded", timeout: 30000 });
  }
  if (page) {
    await page.bringToFront().catch(() => {});
  }
  return page;
}

async function detectModel(page) {
  try {
    const btn = page.locator('button[data-test-id="bard-mode-switcher"]').first();
    if ((await btn.count()) === 0) return null;
    const label = (await btn.getAttribute("aria-label")) || "";
    const m = label.match(/currently\s+(.+)$/i);
    return m ? m[1].trim() : label.trim() || null;
  } catch {
    return null;
  }
}

async function isSignedIn(page) {
  try {
    const box = page.locator('div.ql-editor.textarea[contenteditable="true"]').first();
    return await box.isVisible({ timeout: 2000 });
  } catch {
    return false;
  }
}

async function cmdStatus() {
  const browser = await connectOrLaunch(false);
  if (!browser) {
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
    return outJson({
      ok: true,
      connected: true,
      signed_in: signedIn,
      detected_model: detectedModel,
      url: page.url(),
    });
  } finally {
    await browser.close().catch(() => {});
  }
}

async function cmdOpen() {
  const browser = await connectOrLaunch(true);
  try {
    const page = await getGeminiPage(browser, true);
    const signedIn = await isSignedIn(page);
    const detectedModel = await detectModel(page);
    return outJson({
      ok: true,
      connected: true,
      signed_in: signedIn,
      detected_model: detectedModel,
      url: page ? page.url() : GEMINI_URL,
    });
  } finally {
    await browser.close().catch(() => {});
  }
}

async function cmdGenerate(opts) {
  if (!opts.prompt) {
    return outJson({ ok: false, path: null, detected_model: null, error: "Missing --prompt" });
  }
  if (!opts.out) {
    return outJson({ ok: false, path: null, detected_model: null, error: "Missing --out" });
  }

  const browser = await connectOrLaunch(true);
  try {
    const page = await getGeminiPage(browser, true);
    if (!(await isSignedIn(page))) {
      return outJson({
        ok: false,
        path: null,
        detected_model: null,
        error: "Gemini is not signed in. Please sign in in the visible Chrome window.",
      });
    }

    if (opts.newChat) {
      const newChatBtn = page.locator('a[data-test-id="side-nav-sparkle-button"]').first();
      if (await newChatBtn.isVisible({ timeout: 3000 }).catch(() => false)) {
        await newChatBtn.click();
        await page.waitForTimeout(800);
      }
    }

    let detectedModel = await detectModel(page);
    if (opts.mode && (!detectedModel || !detectedModel.toLowerCase().includes(opts.mode.toLowerCase()))) {
      const switcher = page.locator('button[data-test-id="bard-mode-switcher"]').first();
      if (await switcher.isVisible({ timeout: 3000 }).catch(() => false)) {
        await switcher.click();
        const item = page.locator('[role="menuitemradio"]').filter({ hasText: new RegExp(opts.mode, "i") }).first();
        if (await item.isVisible({ timeout: 3000 }).catch(() => false)) {
          await item.click();
          await page.waitForTimeout(600);
          detectedModel = await detectModel(page);
        } else {
          await page.keyboard.press("Escape").catch(() => {});
        }
      }
    }

    // Ensure Create image is active via & tools -> Create image
    const deselectBtn = page.getByRole("button", { name: /Deselect Images/i }).first();
    const alreadyCreateImage = await deselectBtn.isVisible({ timeout: 1000 }).catch(() => false);
    if (!alreadyCreateImage) {
      const toolsBtn = page.getByRole("button", { name: /& tools/i }).first();
      if (await toolsBtn.isVisible({ timeout: 3000 }).catch(() => false)) {
        await toolsBtn.click();
        const createImgItem = page
          .locator('[role="menuitemcheckbox"], gem-menu-item-content')
          .filter({ hasText: /Create image/i })
          .first();
        if (await createImgItem.isVisible({ timeout: 3000 }).catch(() => false)) {
          await createImgItem.click();
          await page.waitForTimeout(500);
        } else {
          await page.keyboard.press("Escape").catch(() => {});
        }
      }
    }

    // Optional reference image upload
    if (opts.ref) {
      const refPath = path.resolve(opts.ref);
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
      await page.waitForTimeout(1200);
    }

    const beforeCount = await page.locator('img[alt*="AI generated"], response-container img').count();

    const promptBox = page.locator('div.ql-editor.textarea[contenteditable="true"]').first();
    await promptBox.click();
    await promptBox.fill(opts.prompt);
    await page.waitForTimeout(300);

    const sendBtn = page.locator('button[aria-label*="Send message"]').first();
    if (await sendBtn.isVisible({ timeout: 1500 }).catch(() => false)) {
      await sendBtn.click();
    } else {
      await page.keyboard.press("Enter");
    }

    // Wait up to 120s for a new generated image
    const deadline = Date.now() + 120000;
    let newImg = null;
    while (Date.now() < deadline) {
      const imgs = page.locator('img[alt*="AI generated"], response-container img');
      const count = await imgs.count();
      if (count > beforeCount) {
        newImg = imgs.nth(count - 1);
        if (await newImg.isVisible().catch(() => false)) break;
      }
      await page.waitForTimeout(1000);
    }

    if (!newImg) {
      return outJson({
        ok: false,
        path: null,
        detected_model: detectedModel,
        error: "Timed out waiting for generated image (120s)",
      });
    }

    fs.mkdirSync(path.dirname(path.resolve(opts.out)), { recursive: true });

    // Try Download image menuitem via hover/click, fallback to direct img src download
    let saved = false;
    try {
      await newImg.hover();
      const dlMenuItem = page
        .locator('gem-menu-item-content, [role="menuitem"], button')
        .filter({ hasText: /Download image|^Download$/i })
        .first();
      if (await dlMenuItem.isVisible({ timeout: 3000 }).catch(() => false)) {
        const [download] = await Promise.all([
          page.waitForEvent("download", { timeout: 15000 }),
          dlMenuItem.click(),
        ]);
        await download.saveAs(path.resolve(opts.out));
        saved = true;
      }
    } catch {
      saved = false;
    }

    if (!saved) {
      const src = await newImg.getAttribute("src");
      if (src && src.startsWith("http")) {
        const resp = await page.request.get(src);
        const buf = await resp.body();
        fs.writeFileSync(path.resolve(opts.out), buf);
        saved = true;
      } else {
        await newImg.screenshot({ path: path.resolve(opts.out) });
        saved = true;
      }
    }

    return outJson({
      ok: true,
      path: path.resolve(opts.out),
      detected_model: detectedModel,
      error: null,
    });
  } catch (err) {
    return outJson({
      ok: false,
      path: null,
      detected_model: null,
      error: String(err && err.message ? err.message : err),
    });
  } finally {
    await browser.close().catch(() => {});
  }
}

(async () => {
  const { cmd, opts } = parseArgs(process.argv);
  if (cmd === "status") await cmdStatus();
  else if (cmd === "open") await cmdOpen();
  else if (cmd === "generate") await cmdGenerate(opts);
  else outJson({ ok: false, error: `Unknown command: ${cmd}` });
})().catch((err) => {
  outJson({ ok: false, error: String(err && err.message ? err.message : err) });
  process.exit(1);
});

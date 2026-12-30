#!/usr/bin/env node
/**
 * Visible-Chrome CDP driver for automated one-click Civitai video upload.
 *
 * Command (prints a single JSON line to stdout):
 *   node scripts/civitai_upload_driver.js upload --video <path> [--meta-json <path>]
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
const UPLOAD_URL = "https://civitai.red/posts/create?video=true";
const CHROME_EXE = "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe";
const PROFILE_DIR = path.resolve(__dirname, "..", "dist", "crd-chrome-profile");

function log(msg) {
  process.stderr.write(`[CivitaiUploadDriver] ${new Date().toISOString()} ${msg}\n`);
}

function outJson(obj) {
  process.stdout.write(JSON.stringify(obj) + "\n");
}

function parseArgs(argv) {
  const args = argv.slice(2);
  const cmd = args[0] || "upload";
  const opts = {};
  for (let i = 1; i < args.length; i++) {
    const a = args[i];
    if (a === "--video" && i + 1 < args.length) opts.video = args[++i];
    else if (a === "--meta-json" && i + 1 < args.length) opts.metaJson = args[++i];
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
    log("CDP already up on port " + CDP_PORT + "; reusing existing Chrome");
    return;
  }
  if (!fs.existsSync(CHROME_EXE)) {
    throw new Error(`Chrome executable not found at ${CHROME_EXE}`);
  }
  fs.mkdirSync(PROFILE_DIR, { recursive: true });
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
    UPLOAD_URL,
  ];
  log(`Launching visible Chrome (${CHROME_EXE}) on port ${CDP_PORT}`);
  const child = spawn(CHROME_EXE, flags, {
    detached: true,
    stdio: "ignore",
    windowsHide: false,
  });
  child.unref();

  const deadline = Date.now() + 15000;
  while (Date.now() < deadline) {
    if (await isCdpUp()) {
      log(`CDP ready on port ${CDP_PORT}`);
      return;
    }
    await new Promise((r) => setTimeout(r, 400));
  }
  throw new Error("Timed out waiting for visible Chrome CDP on port 9333");
}

async function connectChrome() {
  if (!(await isCdpUp())) {
    await ensureChromeVisible();
  }
  return await pw.chromium.connectOverCDP(CDP_URL);
}

async function uploadVideo(opts) {
  const videoPath = opts.video ? path.resolve(opts.video) : "";
  if (!videoPath || !fs.existsSync(videoPath)) {
    return { ok: false, error: `Video file not found: ${videoPath || "(empty)"}` };
  }

  let meta = {};
  if (opts.metaJson && fs.existsSync(opts.metaJson)) {
    try {
      meta = JSON.parse(fs.readFileSync(opts.metaJson, "utf-8")) || {};
    } catch (err) {
      log(`Warning: could not parse meta-json: ${err.message}`);
    }
  }

  const browser = await connectChrome();
  const contexts = browser.contexts();
  const context = contexts.length ? contexts[0] : await browser.newContext();
  const page = await context.newPage();

  try {
    log(`Navigating to ${UPLOAD_URL}`);
    await page.goto(UPLOAD_URL, { waitUntil: "domcontentloaded", timeout: 45000 });
    await page.waitForLoadState("networkidle", { timeout: 15000 }).catch(() => {});

    const curUrl = page.url();
    if (curUrl.includes("auth.civitai.com/login") || /\/login\b/i.test(curUrl)) {
      log(`Login required (url=${curUrl}); leaving tab open for user`);
      await page.bringToFront().catch(() => {});
      return {
        ok: false,
        needsLogin: true,
        error: "Please sign in to Civitai Red in the Chrome window, then click Publish again.",
      };
    }

    log(`Uploading video file: ${videoPath}`);
    const fileInput = page.locator('input[type="file"]').first();
    await fileInput.waitFor({ state: "attached", timeout: 20000 });
    await fileInput.setInputFiles(videoPath);

    log("Waiting for redirect to /posts/<id>/edit...");
    await page.waitForURL(/\/posts\/\d+\/edit/i, { timeout: 60000 });
    const editUrl = page.url();
    const idMatch = editUrl.match(/\/posts\/(\d+)\/edit/i);
    const postId = idMatch ? idMatch[1] : "";
    log(`Reached edit page: ${editUrl} (postId=${postId})`);

    log("Waiting for video upload & processing to finish...");
    const progressBar = page.locator('[role="progressbar"]').first();
    await progressBar.waitFor({ state: "hidden", timeout: 180000 }).catch(() => {});

    const publishBtn = page.getByRole("button", { name: /^Publish$/i }).first();
    await page.waitForFunction(
      () => {
        const video = document.querySelector("video");
        const btns = Array.from(document.querySelectorAll("button"));
        const pub = btns.find((b) => /^Publish$/i.test((b.textContent || "").trim()));
        return (video && video.offsetParent !== null) || (pub && !pub.disabled);
      },
      { timeout: 180000 }
    ).catch(() => {});

    // Best-effort generation metadata fill
    const hasMeta = Boolean(
      meta.prompt || meta.negative_prompt || meta.cfg != null || meta.steps != null || meta.seed != null
    );
    if (hasMeta) {
      try {
        const editBtn = page.getByRole("button", { name: /^EDIT$/i }).first();
        if (await editBtn.isVisible({ timeout: 3000 }).catch(() => false)) {
          await editBtn.click();
          const fillIfVisible = async (labelRe, val) => {
            if (val === undefined || val === null || val === "") return;
            const field = page.getByLabel(labelRe).first();
            if (await field.isVisible({ timeout: 1500 }).catch(() => false)) {
              await field.fill(String(val));
            }
          };
          await fillIfVisible(/^Prompt/i, meta.prompt);
          await fillIfVisible(/^Negative prompt/i, meta.negative_prompt);
          await fillIfVisible(/^Guidance scale/i, meta.cfg);
          await fillIfVisible(/^Steps/i, meta.steps);
          await fillIfVisible(/^Seed/i, meta.seed);
          const saveBtn = page.getByRole("button", { name: /^Save$/i }).first();
          if (await saveBtn.isVisible({ timeout: 1500 }).catch(() => false)) {
            await saveBtn.click();
          }
          log("Filled generation metadata modal");
        }
      } catch (err) {
        log(`Metadata modal best-effort skipped: ${err.message}`);
      }
    }

    // Best-effort auto-pick first thumbnail
    try {
      const selectBtn = page.getByRole("button", { name: /^Select$/i }).first();
      if (await selectBtn.isVisible({ timeout: 3000 }).catch(() => false)) {
        await selectBtn.click();
        const dialog = page.locator('section[role="dialog"]').first();
        await dialog.waitFor({ state: "visible", timeout: 5000 });
        const thumbImg = dialog.locator("img").first();
        await thumbImg.waitFor({ state: "visible", timeout: 5000 });
        await thumbImg.click();
        const submitBtn = page.getByRole("button", { name: /^Submit$/i }).first();
        if (await submitBtn.isVisible({ timeout: 2000 }).catch(() => false)) {
          await submitBtn.click();
        }
        log("Auto-selected first video thumbnail");
      }
    } catch (err) {
      log(`Thumbnail auto-pick best-effort skipped: ${err.message}`);
    }

    // Title
    if (meta.title) {
      try {
        const titleInput = page.getByPlaceholder(/Add a title/i).first();
        if (await titleInput.isVisible({ timeout: 3000 }).catch(() => false)) {
          await titleInput.fill(String(meta.title));
          log(`Filled title: ${meta.title}`);
        }
      } catch (err) {
        log(`Title fill skipped: ${err.message}`);
      }
    }

    // Publish
    log("Clicking Publish...");
    await publishBtn.waitFor({ state: "visible", timeout: 15000 });
    await publishBtn.click();

    await page.waitForURL(
      (url) => /\/posts\/\d+/i.test(url.pathname) && !/\/edit\b/i.test(url.pathname),
      { timeout: 60000 }
    );
    const postUrl = page.url();
    log(`Published successfully: ${postUrl}`);
    await page.close().catch(() => {});
    return { ok: true, post_url: postUrl, post_id: postId };
  } catch (err) {
    log(`Upload failed: ${err && err.stack ? err.stack : err}`);
    return { ok: false, error: err && err.message ? err.message : String(err) };
  }
}

(async () => {
  const { cmd, opts } = parseArgs(process.argv);
  if (cmd !== "upload") {
    outJson({ ok: false, error: `Unknown command: ${cmd}` });
    process.exit(1);
  }
  const res = await uploadVideo(opts);
  outJson(res);
  process.exit(res.ok || res.needsLogin ? 0 : 1);
})();

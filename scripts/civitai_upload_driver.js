#!/usr/bin/env node
/**
 * Visible-Chrome CDP driver for automated one-click Civitai video upload.
 *
 * Command (prints a single JSON line to stdout):
 *   node scripts/civitai_upload_driver.js upload --video <path> [--meta-json <path>]
 *
 * Rule: a post is only published when its title and generation details were
 * filled and saved. Otherwise the draft tab is left open in front. A missing
 * thumbnail choice or model only adds a warning.
 *
 * The CRD_CIVITAI_* environment variables exist for testing against a local
 * mock page; the app does not set them.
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

const CDP_PORT = Number(process.env.CRD_CIVITAI_CDP_PORT || 9333);
const CDP_URL = `http://127.0.0.1:${CDP_PORT}`;
const UPLOAD_URL = process.env.CRD_CIVITAI_UPLOAD_URL || "https://civitai.red/posts/create?video=true";
const CHROME_EXE = "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe";
const PROFILE_DIR =
  process.env.CRD_CIVITAI_PROFILE_DIR || path.resolve(__dirname, "..", "dist", "crd-chrome-profile");
const HEADLESS = process.env.CRD_CIVITAI_HEADLESS === "1";

// The wrapper's overall limit (backend/civitai_video_upload.py) is longer than
// the sum of these.
const T = {
  navigate: 45000,
  form: 30000,
  redirect: 120000,
  processing: 420000,
  edit: 30000,
  dialog: 15000,
  field: 8000,
  resourcesTotal: 420000,
  resourceStep: 15000,
  thumbnail: 15000,
  publishReady: 60000,
  published: 90000,
};

function log(msg) {
  process.stderr.write(`[CivitaiUploadDriver] ${new Date().toISOString()} ${msg}\n`);
}

function outJson(obj, code) {
  process.stdout.write(JSON.stringify(obj) + "\n", () => process.exit(code));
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

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const firstLine = (err) => String((err && err.message) || err).split("\n")[0];
const escapeRe = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** A real wait (isVisible does not wait): true once visible, false after ms. */
async function appears(locator, ms) {
  return locator.first().waitFor({ state: "visible", timeout: ms }).then(() => true, () => false);
}

async function disappears(locator, ms) {
  return locator.first().waitFor({ state: "hidden", timeout: ms }).then(() => true, () => false);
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
    ...(HEADLESS ? ["--headless=new"] : []),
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
    await sleep(400);
  }
  throw new Error(`Timed out waiting for visible Chrome CDP on port ${CDP_PORT}`);
}

async function connectChrome() {
  if (!(await isCdpUp())) {
    await ensureChromeVisible();
  }
  return await pw.chromium.connectOverCDP(CDP_URL);
}

const isLoginUrl = (url) => url.includes("auth.civitai.com") || /\/login\b/i.test(url);

/** Reuse an open upload or sign-in tab so tabs do not pile up. Drafts are never reused. */
async function uploadTab(context) {
  const createPrefix = UPLOAD_URL.split("?")[0];
  const found = context
    .pages()
    .find((p) => p.url().startsWith(createPrefix) || isLoginUrl(p.url()));
  if (found) {
    log("Reusing the upload/sign-in tab that is already open");
    return found;
  }
  return await context.newPage();
}

/** Waits for the file field or a sign-in redirect. Returns "form", "login" or "none". */
async function waitForForm(page) {
  const deadline = Date.now() + T.form;
  while (Date.now() < deadline) {
    if (isLoginUrl(page.url())) return "login";
    if (await page.locator('input[type="file"]').count().catch(() => 0)) {
      // A signed-out visit can redirect a moment after the page appears.
      await sleep(1500);
      return isLoginUrl(page.url()) ? "login" : "form";
    }
    await sleep(500);
  }
  return "none";
}

/**
 * Waits until THIS video has really finished: its card is there (EDIT button),
 * no progress bar and no "Uploading/Processing" text, and that stays true.
 */
async function waitForVideoReady(page, fileName) {
  const start = Date.now();
  let sawProgress = false;
  let sawVideo = false;
  let calmSince = 0;
  let lastLogAt = 0;
  while (Date.now() - start < T.processing) {
    const state = await page
      .evaluate((name) => {
        const shown = (el) => !!el && el.getClientRects().length > 0;
        const bars = Array.from(document.querySelectorAll('[role="progressbar"]')).filter((b) => {
          if (!shown(b)) return false;
          const val = b.getAttribute("aria-valuenow");
          return val !== "100";
        });
        const busyText = Array.from(document.querySelectorAll("p,span,div,h1,h2,h3,h4")).some(
          (el) =>
            el.children.length === 0 &&
            shown(el) &&
            /^\s*(uploading|processing)(\s+video)?\s*(\.\.\.|…|\d+\s*%)?\s*$/i.test(el.textContent || "")
        );
        const card = Array.from(document.querySelectorAll("button")).some(
          (b) => shown(b) && /^\s*edit\s*$/i.test(b.textContent || "")
        );
        const publishReady = Array.from(document.querySelectorAll("button")).some(
          (b) =>
            shown(b) &&
            !b.disabled &&
            b.getAttribute("aria-disabled") !== "true" &&
            /^\s*publish(\s+post)?\s*$/i.test(b.textContent || "")
        );
        const video = Array.from(document.querySelectorAll("video")).some(
          (v) => shown(v) || v.getAttribute("aria-label") === name
        );
        return {
          progress: bars.length > 0,
          percent: bars.length ? bars[0].getAttribute("aria-valuenow") : null,
          busyText,
          card,
          publishReady,
          video,
        };
      }, fileName)
      .catch(() => null);
    if (state) {
      if (state.progress || state.busyText) sawProgress = true;
      if (state.video) sawVideo = true;
      const ready =
        ((state.card && state.video && state.publishReady) ||
          ((state.card || (state.video && state.publishReady)) && !state.progress)) &&
        !state.busyText;
      if (ready) {
        if (!calmSince) calmSince = Date.now();
        // Longer calm needed when no progress was ever seen.
        const need = sawProgress ? 3000 : 12000;
        if (Date.now() - calmSince >= need) {
          log(
            `Upload finished after ${Math.round((Date.now() - start) / 1000)}s ` +
              `(progress seen: ${sawProgress ? "yes" : "no"}, video preview seen: ${sawVideo ? "yes" : "no"}, ` +
              `card: ${state.card}, publishReady: ${state.publishReady})`
          );
          return true;
        }
      } else {
        calmSince = 0;
        if (Date.now() - lastLogAt >= 30000) {
          lastLogAt = Date.now();
          log(
            `Still waiting (${Math.round((Date.now() - start) / 1000)}s): ` +
              `progress=${state.progress}(${state.percent}) busy=${state.busyText} ` +
              `card=${state.card} video=${state.video} publishReady=${state.publishReady}`
          );
        }
      }
    }
    await sleep(500);
  }
  log(`Upload not finished after ${T.processing / 1000}s (progress seen: ${sawProgress}, video seen: ${sawVideo})`);
  return false;
}

/** The app's (ComfyUI) sampler names as Civitai's list spells them. */
function samplerLabel(sampler, scheduler) {
  const names = {
    euler: "Euler",
    euler_ancestral: "Euler a",
    lms: "LMS",
    heun: "Heun",
    dpm_2: "DPM2",
    dpm_2_ancestral: "DPM2 a",
    dpmpp_2s_ancestral: "DPM++ 2S a",
    dpmpp_sde: "DPM++ SDE",
    dpmpp_2m: "DPM++ 2M",
    dpmpp_2m_sde: "DPM++ 2M SDE",
    dpmpp_3m_sde: "DPM++ 3M SDE",
    ddim: "DDIM",
    uni_pc: "UniPC",
    lcm: "LCM",
  };
  const base = names[String(sampler).toLowerCase()] || String(sampler);
  return String(scheduler).toLowerCase() === "karras" ? `${base} Karras` : base;
}

/** Fills and saves the "Image details" window. Returns the list of what is missing. */
async function fillDetails(page, meta, warnings) {
  const fields = [
    ["prompt", "Prompt", meta.prompt, /^Prompt/i],
    ["negativePrompt", "Negative prompt", meta.negative_prompt, /^Negative prompt/i],
    ["cfgScale", "Guidance scale", meta.cfg, /^Guidance scale/i],
    ["steps", "Steps", meta.steps, /^Steps/i],
    ["seed", "Seed", meta.seed, /^Seed/i],
  ].filter((f) => f[2] !== undefined && f[2] !== null && f[2] !== "");
  if (!fields.length && !meta.sampler) {
    log("Generation details: skipped (the video's recipe carries none)");
    return [];
  }

  const editBtn = page.getByRole("button", { name: /^\s*EDIT\s*$/i });
  if (!(await appears(editBtn, T.edit))) {
    log("Generation details: FAILED, no EDIT button appeared");
    return ["the prompt and settings (the EDIT button never appeared)"];
  }
  await editBtn.first().click();
  const dialog = page.getByRole("dialog", { name: /Image details/i });
  if (!(await appears(dialog, T.dialog))) {
    log("Generation details: FAILED, the 'Image details' window did not open");
    return ["the prompt and settings (the details window did not open)"];
  }

  const missing = [];
  for (const [name, label, value, labelRe] of fields) {
    const field = dialog.locator(`[name="${name}"]`).or(dialog.getByLabel(labelRe)).first();
    try {
      await field.waitFor({ state: "visible", timeout: T.field });
      await field.fill(String(value), { timeout: T.field });
      const got = await field.inputValue();
      if (got.replace(/\r/g, "").trim() !== String(value).replace(/\r/g, "").trim()) {
        throw new Error(`the field kept ${got.length} of ${String(value).length} characters`);
      }
      log(`Generation details: filled ${label}`);
    } catch (err) {
      log(`Generation details: FAILED to fill ${label}: ${firstLine(err)}`);
      missing.push(label.toLowerCase());
    }
  }

  if (meta.sampler) {
    const wanted = samplerLabel(meta.sampler, meta.scheduler);
    const box = dialog.locator("#input_sampler").or(dialog.getByPlaceholder("Sampler")).first();
    try {
      await box.click({ timeout: T.field });
      const option = page.getByRole("option", { name: new RegExp(`^\\s*${escapeRe(wanted)}\\s*$`, "i") });
      if (!(await appears(option, 5000))) throw new Error("not in Civitai's list");
      await option.first().click();
      log(`Generation details: chose sampler ${wanted}`);
    } catch (err) {
      log(`Generation details: sampler '${wanted}' skipped: ${firstLine(err)}`);
      warnings.push(`Sampler '${meta.sampler}' is not in Civitai's list, so it was left empty.`);
      // Close only the dropdown, never the whole window.
      await dialog.locator('[name="seed"]').first().click({ timeout: 3000 }).catch(() => {});
    }
  }
  if (missing.length) return missing;

  try {
    await dialog.getByRole("button", { name: /^\s*Save\s*$/i }).first().click({ timeout: T.field });
  } catch (err) {
    log(`Generation details: FAILED, Save could not be clicked: ${firstLine(err)}`);
    return ["the prompt and settings (the Save button could not be clicked)"];
  }
  if (!(await disappears(dialog, T.dialog))) {
    log("Generation details: FAILED, the window stayed open after Save");
    return ["the prompt and settings (Civitai did not accept Save)"];
  }
  log("Generation details: saved");
  return [];
}

const resourceName = (r) =>
  [r.modelName || `version ${r.modelVersionId}`, r.modelVersionName].filter(Boolean).join(" ");

/** The post's own "Resources n/10" counter, or -1 when it is not on the page. */
async function resourceCount(page) {
  const text = await page.evaluate(() => document.body.innerText).catch(() => "");
  const m = /Resources\s*(\d+)\s*\/\s*\d+/i.exec(text);
  return m ? Number(m[1]) : -1;
}

/** Marks the result card that holds this model name. Returns how many cards match. */
async function markCard(dialog, modelName) {
  return await dialog.evaluate((root, name) => {
    const norm = (s) => (s || "").replace(/\s+/g, " ").trim().toLowerCase();
    const isSelect = (b) => norm(b.textContent) === "select";
    const selects = (el) => Array.from(el.querySelectorAll("button")).filter(isSelect).length;
    root.querySelectorAll("[data-crd-card]").forEach((el) => el.removeAttribute("data-crd-card"));
    const cards = new Set();
    for (const el of root.querySelectorAll("*")) {
      if (el.children.length || norm(el.textContent) !== norm(name)) continue;
      let node = el;
      while (node && node !== root && selects(node) === 0) node = node.parentElement;
      if (!node || node === root || selects(node) !== 1) continue;
      while (node.parentElement && node.parentElement !== root && selects(node.parentElement) === 1) {
        // Stop before swallowing a neighbour card that simply has no button.
        if (node.parentElement.children.length > 1 && node.querySelector('input[aria-haspopup="listbox"]')) break;
        node = node.parentElement;
      }
      cards.add(node);
    }
    if (cards.size === 1) cards.values().next().value.setAttribute("data-crd-card", "1");
    return cards.size;
  }, modelName);
}

async function attachOne(page, resource) {
  const addBtn = page.getByRole("button", { name: /^\s*\+?\s*(add\s+)?RESOURCE\s*$/i });
  if (!(await appears(addBtn, T.resourceStep))) throw new Error("no 'Resource' button on the page");
  if (!resource.modelName) throw new Error("its Civitai name could not be looked up");
  const before = await resourceCount(page);
  await addBtn.first().click();
  const search = page.getByPlaceholder(/Search models or paste a link/i);
  if (!(await appears(search, T.resourceStep))) throw new Error("the model search window did not open");
  const dialog = page.getByRole("dialog").filter({ has: search }).first();
  const scope = (await dialog.count()) ? dialog : page.locator("body");

  // A pasted link names the exact version; the model's name is the recorded way.
  const queries = [];
  if (resource.modelId) {
    queries.push(`https://civitai.com/models/${resource.modelId}?modelVersionId=${resource.modelVersionId}`);
  }
  queries.push(resource.modelName);
  let matches = 0;
  for (const query of queries) {
    await search.first().fill(query);
    const deadline = Date.now() + T.resourceStep;
    while (Date.now() < deadline) {
      await sleep(700);
      matches = await markCard(scope, resource.modelName);
      if (matches) break;
    }
    if (matches === 1) break;
  }
  if (matches !== 1) {
    throw new Error(matches ? `${matches} different models have that name` : "the search did not find it");
  }

  const card = scope.locator('[data-crd-card="1"]').or(page.locator('[data-crd-card="1"]')).first();
  const versionBox = card.locator('input[aria-haspopup="listbox"]').first();
  if (resource.modelVersionName && (await versionBox.count())) {
    const current = await versionBox.inputValue();
    if (current.trim() !== resource.modelVersionName.trim()) {
      await versionBox.click();
      const option = page.getByRole("option", {
        name: new RegExp(`^\\s*${escapeRe(resource.modelVersionName)}\\s*$`, "i"),
      });
      if (!(await appears(option, 5000))) throw new Error(`version '${resource.modelVersionName}' is not offered`);
      await option.first().click();
    }
  }
  await card.getByRole("button", { name: /^\s*Select\s*$/i }).first().click({ timeout: T.resourceStep });
  if (!(await disappears(search, T.resourceStep))) throw new Error("the search window stayed open");

  const deadline = Date.now() + T.resourceStep;
  while (Date.now() < deadline) {
    const after = await resourceCount(page);
    if (after > before) return;
    if (after < 0 && (await page.getByText(resource.modelName, { exact: true }).count())) return;
    await sleep(500);
  }
  throw new Error("the post did not list it after choosing it");
}

async function attachResources(page, resources, warnings) {
  const attached = [];
  const start = Date.now();
  if (!resources.length) log("Resources: skipped (no model of this video has a Civitai link)");
  for (const resource of resources) {
    const name = resourceName(resource);
    try {
      if (Date.now() - start > T.resourcesTotal) throw new Error("ran out of time for adding models");
      await attachOne(page, resource);
      attached.push(resource);
      log(`Resources: added ${name}`);
    } catch (err) {
      log(`Resources: NOT added ${name}: ${firstLine(err)}`);
      warnings.push(`Model '${name}' was not attached: ${firstLine(err)}.`);
      // Close a search window that is still open before going on.
      const search = page.getByPlaceholder(/Search models or paste a link/i);
      if (await search.count()) await page.keyboard.press("Escape").catch(() => {});
      await disappears(search, 3000);
    }
  }
  return attached;
}

async function pickThumbnail(page, warnings) {
  const dialog = page.getByRole("dialog", { name: /Select Thumbnail/i });
  try {
    const row = page
      .locator("div")
      .filter({ hasText: /^\s*Thumbnail/ })
      .filter({ has: page.getByRole("button", { name: /^\s*Select\s*$/i }) })
      .last();
    const anySelect = page.getByRole("button", { name: /^\s*Select\s*$/i });
    if (!(await appears(anySelect, T.thumbnail))) throw new Error("no thumbnail 'Select' button");
    // The one in the "Thumbnail" row when the row can be told apart.
    const selectBtn = (await row.count())
      ? row.getByRole("button", { name: /^\s*Select\s*$/i }).first()
      : anySelect.first();
    await selectBtn.click();
    if (!(await appears(dialog, T.thumbnail))) throw new Error("the thumbnail window did not open");
    const img = dialog.locator("img");
    if (!(await appears(img, T.thumbnail))) throw new Error("no thumbnail picture appeared");
    await img.first().click();
    await dialog.getByRole("button", { name: /^\s*Submit\s*$/i }).first().click({ timeout: T.thumbnail });
    if (!(await disappears(dialog, T.thumbnail))) throw new Error("the thumbnail window stayed open");
    log("Thumbnail: chose the first one");
  } catch (err) {
    log(`Thumbnail: skipped: ${firstLine(err)}`);
    warnings.push(`No thumbnail was chosen (${firstLine(err)}), so Civitai makes its own.`);
    if (await dialog.count()) await page.keyboard.press("Escape").catch(() => {});
  }
}

async function fillTitle(page, title) {
  if (!title) {
    log("Title: skipped (none given)");
    return [];
  }
  try {
    const input = page.locator('textarea[name="title"]').or(page.getByPlaceholder(/Add a title/i)).first();
    await input.waitFor({ state: "visible", timeout: T.dialog });
    await input.fill(String(title), { timeout: T.field });
    await input.press("Tab"); // leaving the field is what saves it
    await sleep(1500);
    if ((await input.inputValue()).trim() !== String(title).trim()) throw new Error("the title did not stay");
    log("Title: filled");
    return [];
  } catch (err) {
    log(`Title: FAILED: ${firstLine(err)}`);
    return ["the title"];
  }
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
      return { ok: false, error: `Nothing was uploaded: the post details could not be read (${err.message}).` };
    }
  }

  const browser = await connectChrome();
  const contexts = browser.contexts();
  const context = contexts.length ? contexts[0] : await browser.newContext();
  const page = await uploadTab(context);

  const warnings = [];
  let draftUrl = "";
  let postId = "";
  let publishClicked = false;

  const keepDraft = async (what) => {
    await page.bringToFront().catch(() => {});
    log(`NOT published. Draft left open: ${draftUrl}`);
    return {
      ok: false,
      draft_url: draftUrl,
      post_id: postId,
      warnings,
      error:
        `Not published: ${what}. The unpublished draft is open in the Chrome window ` +
        `(${draftUrl}). Finish it there, or delete it and try again.`,
    };
  };

  try {
    log(`Navigating to ${UPLOAD_URL}`);
    await page.goto(UPLOAD_URL, { waitUntil: "domcontentloaded", timeout: T.navigate });
    const form = await waitForForm(page);
    if (form === "login") {
      log("Login required; leaving the tab open for the user");
      await page.bringToFront().catch(() => {});
      return {
        ok: false,
        needsLogin: true,
        error: "Please sign in to Civitai Red in the Chrome window, then click Publish again.",
      };
    }
    if (form === "none") {
      await page.bringToFront().catch(() => {});
      return { ok: false, error: "Nothing was uploaded: Civitai's upload box never appeared." };
    }

    log(`Uploading video file: ${path.basename(videoPath)}`);
    await page.locator('input[type="file"]').first().setInputFiles(videoPath);

    log("Waiting for redirect to /posts/<id>/edit...");
    await page.waitForURL(/\/posts\/\d+\/edit/i, { timeout: T.redirect });
    draftUrl = page.url();
    postId = (draftUrl.match(/\/posts\/(\d+)\/edit/i) || [])[1] || "";
    log(`STAGE draft ${draftUrl}`);

    log("Waiting for video upload & processing to finish...");
    if (!(await waitForVideoReady(page, path.basename(videoPath)))) {
      return await keepDraft("Civitai had not finished uploading or processing the video");
    }

    const missingDetails = await fillDetails(page, meta, warnings);
    if (missingDetails.length) {
      return await keepDraft(`these could not be filled in: ${missingDetails.join(", ")}`);
    }

    const attached = await attachResources(page, meta.resources || [], warnings);
    await pickThumbnail(page, warnings);

    const missingTitle = await fillTitle(page, meta.title);
    if (missingTitle.length) return await keepDraft("the title could not be filled in");

    const publishBtn = page.getByRole("button", { name: /^\s*Publish\s*$/i }).first();
    await publishBtn.waitFor({ state: "visible", timeout: T.publishReady });
    const enabledBy = Date.now() + T.publishReady;
    while (!(await publishBtn.isEnabled()) && Date.now() < enabledBy) await sleep(500);
    if (!(await publishBtn.isEnabled())) return await keepDraft("Civitai's Publish button stayed greyed out");

    log("STAGE publish-clicked");
    publishClicked = true;
    await publishBtn.click();
    await page.waitForURL(
      (url) => /\/posts\/\d+/i.test(url.pathname) && !/\/edit\b/i.test(url.pathname),
      { timeout: T.published, waitUntil: "domcontentloaded" }
    );
    const postUrl = page.url();
    log(`Published: ${postUrl}`);

    // Read back what the post page shows. Only logged: the page fills in late.
    if (attached.length || meta.title) {
      if (meta.title) {
        const seen = await appears(page.getByText(String(meta.title), { exact: false }), 10000);
        log(`Read-back: title ${seen ? "shown" : "NOT seen"} on the post page`);
      }
      const links = await page.locator('a[href*="/models/"]').count().catch(() => 0);
      log(`Read-back: ${links} model link(s) on the post page, ${attached.length} attached by the app`);
    }
    await page.close().catch(() => {});
    return { ok: true, post_url: postUrl, post_id: postId, resources: attached, warnings };
  } catch (err) {
    log(`Upload failed: ${err && err.stack ? err.stack : err}`);
    await page.bringToFront().catch(() => {});
    if (publishClicked) {
      return {
        ok: false,
        unknown: true,
        draft_url: draftUrl,
        post_id: postId,
        warnings,
        error:
          "Publish was clicked but Civitai did not confirm it, so it is unknown whether the post went out. " +
          `Check ${draftUrl} in the Chrome window before trying again.`,
      };
    }
    if (draftUrl) return await keepDraft(firstLine(err));
    return { ok: false, error: `Nothing was published: ${firstLine(err)}` };
  }
}

(async () => {
  const { cmd, opts } = parseArgs(process.argv);
  if (cmd !== "upload") {
    outJson({ ok: false, error: `Unknown command: ${cmd}` }, 1);
    return;
  }
  let res;
  try {
    res = await uploadVideo(opts);
  } catch (err) {
    log(`Upload could not start: ${err && err.stack ? err.stack : err}`);
    res = { ok: false, error: `Nothing was published: ${firstLine(err)}` };
  }
  outJson(res, res.ok || res.needsLogin ? 0 : 1);
})();

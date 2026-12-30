/* The Details panel (one renderer for the gallery viewer and the old chat viewer).
   Data: the reply of GET /api/outputs/details - its `details` block, falling back to `summary`.
   A fact that was not recorded says "Not recorded"; nothing is ever guessed. */
(function () {
    "use strict";

    const NR = '<span class="ahd-nr">Not recorded</span>';
    function esc(s) {
        return String(s == null ? "" : s)
            .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
    }
    const has = (v) => v !== null && v !== undefined && v !== "";
    const num = (v) => (has(v) && isFinite(Number(v)) ? Number(v) : null);
    const obj = (v) => (v && typeof v === "object" ? v : {});
    const list = (v) => (Array.isArray(v) ? v.filter(Boolean) : []);
    const isVideoName = (n) => /\.(mp4|webm)$/i.test(String(n || ""));

    function duration(secs) {
        const s = num(secs);
        if (s === null) return null;
        if (s < 10) return `${Math.round(s * 10) / 10} s`;
        const t = Math.round(s);
        if (t < 60) return `${t} s`;
        if (t < 3600) return `${Math.floor(t / 60)} min${t % 60 ? ` ${t % 60} s` : ""}`;
        const m = Math.round((t % 3600) / 60);
        return `${Math.floor(t / 3600)} h${m ? ` ${m} min` : ""}`;
    }
    function money(usd) {
        const v = num(usd);
        if (v === null) return null;
        if (v > 0 && v < 0.01) {
            let n = 3;
            while (n < 8 && Number(v.toFixed(n)) === 0) n += 1;
            return `$${v.toFixed(n)}`;
        }
        return `$${v.toFixed(2)}`;
    }
    function when(v) {
        if (!has(v)) return null;
        if (typeof v !== "number") return String(v);
        return new Date(v * 1000).toLocaleString([], { day: "numeric", month: "short", year: "numeric", hour: "numeric", minute: "2-digit" });
    }
    function fileSize(bytes) {
        const b = num(bytes);
        if (b === null) return null;
        if (b >= 1048576) return `${(b / 1048576).toFixed(1)} MB`;
        return `${Math.max(1, Math.round(b / 1024))} KB`;
    }
    // "folder/my_model_v2.safetensors" -> "my model v2"
    function readable(name) {
        return String(name || "").split(/[\\/]/).pop().replace(/\.(safetensors|ckpt|pt|pth|bin|gguf|sft)$/i, "").replace(/_/g, " ").trim() || String(name || "");
    }
    const ROLES = { checkpoint: "Main model", unet: "Main model", diffusion: "Main model", diffusion_model: "Main model", clip: "Text encoder", text_encoder: "Text encoder", vae: "VAE", upscaler: "Upscaler" };
    function roleOf(type) {
        const t = String(type || "").toLowerCase().replace(/ /g, "_");
        if (ROLES[t]) return ROLES[t];
        return t ? t[0].toUpperCase() + t.slice(1).replace(/_/g, " ") : "Model";
    }

    // ---- one shape for new replies (`details`) and old ones (`summary` only)
    function normalise(row, name) {
        const r = obj(row), d = obj(r.details), s = obj(r.summary);
        let models = list(d.models).map((m) => ({ name: m.name, role: m.role || "Model" }));
        if (!models.length) models = list(s.models).map((m) => ({ name: m.name, role: roleOf(m.type) }));
        if (!models.length && s.checkpoint) models = [{ name: s.checkpoint, role: "Main model" }];
        const set = obj(d.settings), dp = obj(d.prompts);
        const pick = (k) => (has(set[k]) ? set[k] : (has(s[k]) ? s[k] : null));
        const size = String(s.resolution || "").match(/(\d+)\s*[x×]\s*(\d+)/i);
        const file = Object.assign({}, obj(d.file));
        if (!has(file.width) && size) { file.width = Number(size[1]); file.height = Number(size[2]); }
        const kind = d.kind || (isVideoName(name) ? "video" : "image");
        return {
            kind,
            kind_label: d.kind_label || (kind === "video" ? "Video" : "Image"),
            title: d.title || null,
            intent: d.intent || s.intent || null,
            file,
            resolutionText: size ? null : (s.resolution || null),
            machine: obj(d.machine),
            times: obj(d.times),
            cost: d.cost && typeof d.cost === "object" ? d.cost : null,
            settings: {
                seed: pick("seed"), steps: pick("steps"), cfg: pick("cfg"), sampler: pick("sampler"), scheduler: pick("scheduler"),
                denoise: pick("denoise"), quality: pick("quality"), render_width: set.render_width, render_height: set.render_height,
                aspect_ratio: set.aspect_ratio, resolution: set.resolution,
            },
            models,
            loras: list(d.loras).length ? list(d.loras) : list(s.loras),
            prompts: { positive: dp.positive || s.positive || null, negative: dp.negative || s.negative || null },
            video: d.video && typeof d.video === "object" ? d.video : null,
            experiment: d.experiment || (s.experiment && s.experiment.group ? s.experiment : null),
            summaryExperiment: obj(s.experiment),
            feedback: d.feedback && typeof d.feedback === "object" ? d.feedback : null,
            published: d.published && typeof d.published === "object" ? d.published : null,
            facts_recorded: !!d.facts_recorded,
            generated_at: r.generated_at || null,
            graph: r.graph || null,
        };
    }

    // nothing worth keeping in a cache: no prompts, no models, no recorded facts
    function isEmpty(row) {
        if (!row || typeof row !== "object") return true;
        const n = normalise(row, "");
        // the machine, times and cost are written a moment after the file: ask again until they are there
        if (row.details) return !n.facts_recorded && n.kind !== "api_image";
        if (n.prompts.positive || n.prompts.negative || n.models.length || n.loras.length) return false;
        if (n.facts_recorded || n.cost) return false;
        return !Object.values(n.times).concat(Object.values(n.machine)).some(has);
    }

    function recipeText(name, row) {
        const n = normalise(row, name), s = n.settings;
        const q = (v) => (has(v) ? v : "?");
        const main = n.models.find((m) => m.role === "Main model") || n.models[0];
        return [
            `${n.kind === "video" || n.kind === "long_video" ? "Video" : "Image"}: ${name || "?"}`,
            `Prompt: ${n.prompts.positive || "(unknown)"}`,
            `Negative prompt: ${n.prompts.negative || "(none)"}`,
            `Model: ${main ? main.name : "?"}`,
            `Steps: ${q(s.steps)} | CFG: ${q(s.cfg)} | Sampler: ${s.sampler || "?"}${s.scheduler ? ` / ${s.scheduler}` : ""} | Seed: ${q(s.seed)}`,
        ].join("\n");
    }

    // ---- building blocks
    function section(id, title, body, open) {
        return `<details class="ahd-sec" data-sec="${id}"${open === false ? "" : " open"}><summary>${esc(title)}</summary><div class="ahd-body">${body}</div></details>`;
    }
    // value is HTML that is already safe
    function line(label, valueHtml, extra) {
        return `<div class="ahd-line"><span class="ahd-k">${esc(label)}</span><span class="ahd-v">${valueHtml}${extra || ""}</span></div>`;
    }
    const textLine = (label, v) => line(label, has(v) ? esc(v) : NR);
    const muted = (text) => `<p class="ahd-muted">${esc(text)}</p>`;
    function copyBtn(ctx, text, what) {
        const id = String(ctx.copy.push(String(text)) - 1);
        return `<button type="button" class="ahd-copy" data-ahd-copy="${id}" aria-label="Copy ${esc(what)}">Copy</button>`;
    }
    function longText(ctx, id, text) {
        const long = String(text).length > 170 || String(text).split("\n").length > 4;
        return `<div class="ahd-text${long ? " clamp" : ""}" data-text="${id}">${esc(text)}</div>` +
            (long ? `<button type="button" class="ahd-more" data-ahd-more="${id}">Show more</button>` : "");
    }

    function costView(n) {
        let c = n.cost;
        if (!c && num(n.times.gen_cost_est) !== null) c = { amount_usd: n.times.gen_cost_est, basis: "gpu_time" };
        c = obj(c);
        const amount = money(c.amount_usd);
        const note = c.note ? String(c.note) : "";
        if (c.basis === "included") return { value: "Included in your subscription", sub: "", note, small: true };
        if (amount === null) return { value: null, sub: "", note };
        const sub = c.basis === "gpu_time" ? "estimate from GPU time" : (c.basis === "serverless" ? "serverless charge" : (c.basis === "api" ? "API charge" : "estimate"));
        return { value: c.partial ? `at least ${amount}` : amount, sub, note };
    }

    function fact(label, value, sub, wide, small) {
        return `<div class="ahd-fact${wide ? " wide" : ""}"><span class="ahd-flabel">${esc(label)}</span>` +
            `<span class="ahd-fval${small || value === null ? " small" : ""}">${value === null ? NR : esc(value)}</span>` +
            (sub ? `<span class="ahd-fsub">${esc(sub)}</span>` : "") + "</div>";
    }

    function keyFacts(n, measured) {
        const api = n.kind === "api_image";
        const isVid = n.kind === "video" || n.kind === "long_video";
        const facts = [];
        const cost = costView(n);
        facts.push(fact("Generation time", duration(n.times.gen_secs), ""));
        facts.push(fact("Cost", cost.value, cost.sub, false, cost.small));
        const w = num(n.file.width) || num(measured.width), h = num(n.file.height) || num(measured.height);
        const rw = num(n.settings.render_width), rh = num(n.settings.render_height);
        const res = w && h ? `${w} × ${h}` : n.resolutionText;
        const resSub = rw && rh && (rw !== w || rh !== h) ? `rendered at ${rw} × ${rh}` : "";
        facts.push(fact("Resolution", res, resSub));
        let mainShown = null;
        if (isVid) {
            const v = obj(n.video);
            const secs = num(v.seconds) || num(measured.seconds);
            const bits = [];
            if (num(v.fps) !== null) bits.push(`${Math.round(v.fps * 100) / 100} fps`);
            const clips = list(v.shots).length;
            if (clips) bits.push(`${clips} clip${clips === 1 ? "" : "s"}`);
            facts.push(fact("Length", duration(secs), bits.join(" · ") || "frame rate not recorded"));
        } else if (api) {
            mainShown = n.models.find((m) => m.role === "Main model") || n.models[0] || null;
            facts.push(fact("Model", mainShown ? readable(mainShown.name) : null, "", false, true));
        } else {
            facts.push(fact("Steps", has(n.settings.steps) ? String(n.settings.steps) : null, ""));
        }
        const gpu = n.machine.gpu;
        if (!api || gpu) {
            const vram = num(n.machine.vram_gb);
            facts.push(fact("Graphics card", gpu ? String(gpu) : null, vram !== null ? `${vram} GB memory` : "", facts.length % 2 === 0, true));
        }
        if (facts.length % 2) facts[facts.length - 1] = facts[facts.length - 1].replace('class="ahd-fact"', 'class="ahd-fact wide"');
        return { html: `<div class="ahd-facts">${facts.join("")}</div>` + (cost.note ? `<p class="ahd-note">Cost: ${esc(cost.note)}</p>` : ""), mainShown };
    }

    function modelsSection(n, skip) {
        const models = n.models.filter((m) => m !== skip);
        if (!models.length && !n.loras.length) return skip ? "" : section("models", "Models", muted("No model information was recorded."));
        let body = models.map((m) => line(m.role, `<span data-tip="${esc(m.name)}">${esc(readable(m.name))}</span>`)).join("");
        if (n.loras.length) {
            body += '<div class="ahd-sub">LoRAs (style add-ons)</div>' + n.loras.map((l) => {
                const st = num(l.strength), clip = num(l.strength_clip);
                const right = (st !== null ? String(st) : "") + (clip !== null && clip !== st ? ` <small>text ${clip}</small>` : "");
                return `<div class="ahd-lora"><span data-tip="${esc(l.name)}">${esc(readable(l.name))}</span><span class="ahd-strength">${right || NR}</span></div>`;
            }).join("");
        }
        return section("models", n.loras.length ? "Models and LoRAs" : "Models", body);
    }

    function settingsSection(ctx, n) {
        const s = n.settings, api = n.kind === "api_image";
        const rows = [];
        const core = [["Seed", s.seed], ["Steps", s.steps], ["CFG (prompt strength)", s.cfg], ["Sampler", s.sampler], ["Scheduler", s.scheduler]];
        const stepsAbove = n.kind === "image" || n.kind === "other";
        const shown = core.filter((r) => !(stepsAbove && r[0] === "Steps"));
        const known = shown.concat([["Denoise", s.denoise], ["Quality", s.quality], ["Shape", s.aspect_ratio], ["Size asked for", s.resolution]]).some((r) => has(r[1]));
        if (!known) return api ? "" : section("settings", "Settings", muted("The settings were not recorded for this file."));
        for (const [label, v] of shown) {
            if (api && !has(v)) continue;
            rows.push(line(label, has(v) ? esc(v) : NR, label === "Seed" && has(v) ? copyBtn(ctx, v, "seed") : ""));
        }
        if (has(s.denoise)) rows.push(textLine("Denoise", s.denoise));
        if (has(s.quality)) rows.push(textLine("Quality", s.quality));
        if (has(s.aspect_ratio)) rows.push(textLine("Shape", s.aspect_ratio));
        if (has(s.resolution)) rows.push(textLine("Size asked for", s.resolution));
        return section("settings", "Settings", rows.join(""));
    }

    function videoSections(ctx, n, measured) {
        if (n.kind !== "video" && n.kind !== "long_video") return "";
        const v = obj(n.video);
        const audio = typeof v.has_audio === "boolean" ? v.has_audio : (typeof measured.has_audio === "boolean" ? measured.has_audio : null);
        let out = section("video", "Video", textLine("Frames", v.frames) + line("Sound", audio === null ? NR : (audio ? "Yes" : "No sound track")));
        const shots = list(v.shots);
        if (!shots.length) return out;
        const body = shots.map((c, i) => {
            const idx = has(c.index) ? c.index : i + 1;
            const facts = [];
            if (duration(c.seconds)) facts.push(`${duration(c.seconds)} long`);
            if (duration(c.gen_secs)) facts.push(`made in ${duration(c.gen_secs)}`);
            if (money(c.cost_usd)) facts.push(money(c.cost_usd));
            const more = [];
            if (c.model) more.push(`<span data-tip="${esc(c.model)}">${esc(readable(c.model))}</span>`);
            if (has(c.seed)) more.push(`seed ${esc(c.seed)}`);
            if (c.gpu && c.gpu !== n.machine.gpu) more.push(esc(c.gpu));
            return `<div class="ahd-clip"><div class="ahd-clip-top"><b>Clip ${esc(idx)}</b><span>${facts.length ? esc(facts.join(" · ")) : NR}</span></div>` +
                (more.length ? `<div class="ahd-clip-more">${more.join(" · ")}</div>` : "") +
                (c.prompt ? `<details class="ahd-clip-prompt" data-sec="clip${i}"><summary>Prompt</summary><div class="ahd-text">${esc(c.prompt)}</div>${copyBtn(ctx, c.prompt, "clip prompt")}</details>` : "") +
                "</div>";
        }).join("");
        return out + section("clips", "Clips", body);
    }

    function timeSection(n) {
        const t = n.times;
        const parts = [["Waiting in queue", t.queue_secs], ["Getting ready", t.prep_secs], ["Generating", t.gen_secs], ["Saving", t.save_secs]];
        if (!parts.concat([["", t.total_secs]]).some((p) => num(p[1]) !== null)) return section("time", "Time", muted("Timings were not recorded for this file."));
        const known = parts.map((p, i) => [i, num(p[1])]).filter((p) => p[1] !== null && p[1] > 0);
        const bar = known.length > 1 ? `<div class="ahd-bar" aria-hidden="true">${known.map(([i, s]) => `<i class="ahd-seg${i}" style="flex-grow:${s}"></i>`).join("")}</div>` : "";
        // these steps are never measured for a Google picture or a joined video, so an empty one is left out
        const skipEmpty = n.kind === "api_image" || n.kind === "long_video";
        const rows = parts.map((p, i) => skipEmpty && duration(p[1]) === null ? "" : `<div class="ahd-trow"><span class="ahd-dot ahd-seg${i}"></span><span class="ahd-k">${p[0]}</span><span>${duration(p[1]) === null ? NR : esc(duration(p[1]))}</span></div>`).join("");
        const total = skipEmpty && duration(t.total_secs) === null ? "" : `<div class="ahd-trow total"><span></span><span class="ahd-k">Total</span><span>${duration(t.total_secs) === null ? NR : esc(duration(t.total_secs))}</span></div>`;
        return section("time", "Time", bar + rows + total);
    }

    function machineSection(n) {
        const m = n.machine;
        if (n.kind === "api_image") return "";   // no rented machine behind a Google picture
        if (![m.provider, m.cloud, m.cost_per_hr].some(has)) {
            // the graphics card and its memory are already in the key facts above
            return section("machine", "Machine", muted(m.gpu ? "Nothing more about the machine was recorded." : "Machine details were not recorded for this file."));
        }
        const price = money(m.cost_per_hr);
        return section("machine", "Machine", textLine("Provider", m.provider) + textLine("Cloud type", m.cloud) + line("Price per hour", price === null ? NR : esc(price)));
    }

    function experimentSection(n) {
        const e = obj(n.experiment), se = n.summaryExperiment;
        const name = e.title || e.group_id || e.group || se.group;
        if (!name) return "";
        let body = line("Experiment", `<span${e.group_id && e.title ? ` data-tip="${esc(e.group_id)}"` : ""}>${esc(name)}</span>`);
        const variable = e.variable || se.variable, role = e.role || se.role;
        if (variable) body += textLine("Variable tested", variable);
        if (has(e.value)) body += textLine("Value", typeof e.value === "object" ? JSON.stringify(e.value) : e.value);
        if (role) body += textLine("Role", role === "baseline" ? "baseline" : "variant");
        return section("exp", "Experiment", body);
    }

    function feedbackSection(n, opts) {
        const item = obj(opts.item);
        const fb = item.feedback && typeof item.feedback === "object" ? item.feedback : obj(n.feedback);
        const rating = num(opts.rating);
        let body = "";
        if (rating) body += line("Rating", `${esc(rating)}/10`);
        if (fb.note) body += `<div class="ahd-quote">"${esc(fb.note)}"</div>`;
        return body ? section("feedback", "Your rating and note", body) : "";
    }

    function publishedSection(n, opts) {
        const p = n.published || (opts.published && typeof opts.published === "object" ? opts.published : null);
        if (!p && !opts.published) return "";
        const url = String((p && (p.post_url || p.url)) || "");
        const date = p && when(p.published_at);
        const link = /^https?:\/\//i.test(url) ? `<a class="ahd-link" href="${esc(url)}" target="_blank" rel="noopener">Open the post on Civitai</a>` : '<span>Published to Civitai</span>';
        return section("published", "Published", `<div class="ahd-pub">${link}${date ? `<span class="ahd-muted">${esc(date)}</span>` : ""}</div>`);
    }

    function fileSection(n, opts) {
        const f = n.file, item = obj(opts.item);
        const imageId = n.summaryExperiment.image_id;
        const fmt = f.format || (String(item.name || "").match(/\.([a-z0-9]+)$/i) || [])[1];
        let body = textLine("Name", f.name || item.name) + textLine("Folder", f.folder || item.date) +
            line("Size", fileSize(f.size_bytes) === null ? NR : esc(fileSize(f.size_bytes))) +
            textLine("Format", fmt ? String(fmt).toUpperCase() : null);
        if (has(imageId)) body += textLine("Image ID", imageId);
        return section("file", "File", body, has(imageId));
    }

    function html(ctx, opts) {
        const item = obj(opts.item);
        if (!opts.row) {
            if (opts.status === "error") {
                return '<div class="ahd ahd-state"><p>Could not load the details.</p><button type="button" class="ahd-retry" data-ahd-retry>Retry</button></div>';
            }
            return '<div class="ahd ahd-state"><span class="ahd-spin" aria-hidden="true"></span><p>Loading details…</p></div>';
        }
        const n = normalise(opts.row, item.name);
        const measured = obj(opts.measured);
        const saved = when(num(n.times.finished_at) || num(n.file.saved_at) || n.generated_at);
        const title = n.title && n.title !== n.intent ? n.title : "";
        let out = `<div class="ahd-head"><span class="ahd-kind">${esc(n.kind_label)}</span>` +
            (title ? `<h3 class="ahd-title">${esc(title)}</h3>` : "") +
            `<span class="ahd-date">${saved ? `Generated ${esc(saved)}` : "Date not recorded"}</span></div>`;
        if (n.intent) out += `<div class="ahd-intent"><span class="ahd-flabel">Test intent</span>${esc(n.intent)}</div>`;
        const facts = keyFacts(n, measured);
        out += facts.html;

        const p = n.prompts;
        let prompts = p.positive
            ? longText(ctx, "pos", p.positive) + copyBtn(ctx, p.positive, "prompt")
            : muted("No prompt was recorded for this file.");
        if (p.negative) prompts += `<div class="ahd-sub">Avoid</div>${longText(ctx, "neg", p.negative)}${copyBtn(ctx, p.negative, "avoid text")}`;
        out += section("prompt", "Prompt", prompts);
        out += modelsSection(n, facts.mainShown);
        out += settingsSection(ctx, n);
        out += videoSections(ctx, n, measured);
        out += timeSection(n);
        out += machineSection(n);
        out += experimentSection(n);
        out += feedbackSection(n, opts);
        out += publishedSection(n, opts);
        out += fileSection(n, opts);
        if (n.graph) {
            let txt;
            try { txt = JSON.stringify(n.graph, null, 2); } catch (_) { txt = String(n.graph); }
            out += section("raw", "Raw workflow JSON", `<pre class="ahd-raw">${esc(txt)}</pre>`, false);
        }
        return `<div class="ahd">${out}</div>`;
    }

    function onClick(e) {
        const body = e.currentTarget;
        const t = e.target.closest && e.target.closest("[data-ahd-copy],[data-ahd-more],[data-ahd-retry]");
        if (!t) return;
        if (t.hasAttribute("data-ahd-retry")) { if (body._ahdRetry) body._ahdRetry(); return; }
        if (t.hasAttribute("data-ahd-more")) {
            const box = body.querySelector(`[data-text="${t.getAttribute("data-ahd-more")}"]`);
            if (!box) return;
            const clamped = box.classList.toggle("clamp");
            t.textContent = clamped ? "Show more" : "Show less";
            return;
        }
        const text = (body._ahdCopy || [])[Number(t.getAttribute("data-ahd-copy"))];
        if (text === undefined) return;
        const done = () => { t.textContent = "Copied"; setTimeout(() => { t.textContent = "Copy"; }, 1400); };
        const copy = typeof window.copyToClipboard === "function" ? window.copyToClipboard(text) : navigator.clipboard.writeText(text);
        Promise.resolve(copy).then(done).catch((err) => console.warn(`[Details] Copy failed: ${err && err.message || err}`));
    }

    /* opts: {key, item, row, status: "loading"|"error"|"ok", measured, rating, published, onRetry}.
       Safe to call again and again: unchanged content is left alone; open sections and the
       scroll position survive a redraw of the same file. */
    function paint(body, opts) {
        if (!body) return;
        if (!body._ahdBound) { body._ahdBound = true; body.addEventListener("click", onClick); }
        const ctx = { copy: [] };
        const markup = html(ctx, opts);
        body._ahdCopy = ctx.copy;
        body._ahdRetry = opts.onRetry || null;
        const same = body._ahdKey === opts.key;
        if (same && body._ahdHtml === markup && body.firstElementChild) return;
        const open = new Map(), expanded = new Set();
        let top = 0;
        const scroller = body.closest(".viewer-details-pane") || body;
        if (same) {
            body.querySelectorAll("details[data-sec]").forEach((d) => open.set(d.getAttribute("data-sec"), d.open));
            body.querySelectorAll(".ahd-text[data-text]:not(.clamp)").forEach((d) => expanded.add(d.getAttribute("data-text")));
            top = scroller.scrollTop;
        }
        body._ahdKey = opts.key;
        body._ahdHtml = markup;
        body.innerHTML = markup;
        body.querySelectorAll("details[data-sec]").forEach((d) => { const k = d.getAttribute("data-sec"); if (open.has(k)) d.open = open.get(k); });
        body.querySelectorAll("[data-ahd-more]").forEach((btn) => {
            const id = btn.getAttribute("data-ahd-more");
            const box = body.querySelector(`[data-text="${id}"]`);
            if (expanded.has(id)) { box.classList.remove("clamp"); btn.textContent = "Show less"; }
            else if (box.clientHeight && box.scrollHeight <= box.clientHeight + 2) { box.classList.remove("clamp"); btn.remove(); }
        });
        scroller.scrollTop = top;
    }

    window.AHDetails = { paint, normalise, isEmpty, recipeText };
})();

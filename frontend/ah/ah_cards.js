/* Agent reply cards: draws the app AI's ```card blocks (one JSON object with a "type").
   renderAgentCard(text) and cardToText(text) are pure (no DOM), so they run in node too.
   Every click is handled by ONE delegated document listener, so cards restored from saved
   chat HTML keep working. */
(function () {
    "use strict";
    const W = typeof window !== "undefined" ? window : globalThis;

    /* ---------- tolerant readers ---------- */
    const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
    const isObj = (v) => !!v && typeof v === "object" && !Array.isArray(v);
    const str = (v) => {
        if (v == null) return "";
        if (typeof v === "string") return v.trim();
        if (typeof v === "number" || typeof v === "boolean") return String(v);
        if (Array.isArray(v)) return v.map(str).filter(Boolean).join(", ");
        return Object.keys(v).map((k) => str(v[k])).filter(Boolean).join(", ");
    };
    const list = (v) => {
        if (v == null || v === "") return [];
        if (Array.isArray(v)) return v.filter((x) => x != null && x !== "");
        if (typeof v === "string") return v.split(/\r?\n|;/).map((s) => s.trim()).filter(Boolean);
        return [v];
    };
    const strings = (v) => list(v).map(str).filter(Boolean);
    /* a list of objects; a bare string becomes {[key]: string} */
    const objs = (v, key) => list(v).map((x) => (isObj(x) ? x : { [key]: str(x) }));
    const num = (v) => {
        if (typeof v === "number") return Number.isFinite(v) ? v : null;
        const m = typeof v === "string" ? v.match(/-?\d+(\.\d+)?/) : null;
        return m ? Number(m[0]) : null;
    };
    const clamp = (n, a, b) => Math.min(b, Math.max(a, n));
    const round = (n) => Math.round(n * 100) / 100;
    const hexColor = (v) => {
        const s = str(v).replace(/^#/, "");
        return /^([0-9a-f]{3}|[0-9a-f]{6}|[0-9a-f]{8})$/i.test(s) ? "#" + s : "";
    };
    const words = (k) => { const s = String(k).replace(/_/g, " "); return s.charAt(0).toUpperCase() + s.slice(1); };

    /* ---------- parsing ---------- */
    function closeOpen(s) {
        const stack = [];
        let inStr = false;
        for (let i = 0; i < s.length; i++) {
            const c = s[i];
            if (inStr) { if (c === "\\") i++; else if (c === '"') inStr = false; }
            else if (c === '"') inStr = true;
            else if (c === "{") stack.push("}");
            else if (c === "[") stack.push("]");
            else if (c === "}" || c === "]") stack.pop();
        }
        let out = s + (inStr ? '"' : "");
        out = out.replace(/[,:]\s*$/, "");
        return out + stack.reverse().join("");
    }
    function parse(text) {
        const raw = String(text == null ? "" : text).trim();
        const noTrail = (s) => s.replace(/,(\s*[}\]])/g, "$1");
        const plainQuotes = (s) => s.replace(/[\u201C\u201D]/g, '"');
        const tries = [(s) => s, noTrail, (s) => noTrail(closeOpen(s)),
            (s) => noTrail(plainQuotes(s)), (s) => noTrail(closeOpen(plainQuotes(s)))];
        for (const fix of tries) {
            try { const v = JSON.parse(fix(raw)); if (v && typeof v === "object") return v; } catch (e) { /* next repair */ }
        }
        return null;
    }
    /* last resort: the readable strings of a broken block, never the raw JSON */
    function salvage(text) {
        const raw = String(text == null ? "" : text);
        const out = [];
        const re = /["\u201C]((?:\\.|[^"\u201C\u201D\\\n])*)["\u201D]?(\s*:)?/g;
        let m;
        while ((m = re.exec(raw)) !== null) {
            const s = m[1].replace(/\\(["\\/])/g, "$1").replace(/\\[nt]/g, " ").trim();
            if (!m[2] && s) out.push(s);
        }
        if (!out.length && !/[{}\[\]]/.test(raw)) return raw.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
        return out;
    }

    /* ---------- drawing helpers (joined with newlines so textContent stays readable) ---------- */
    const join = (a) => a.filter(Boolean).join("\n");
    const el = (cls, inner, tag) => (inner ? `<${tag || "div"} class="${cls}">${inner}</${tag || "div"}>` : "");
    const tx = (cls, v, tag) => { const s = str(v); return s ? el(cls, esc(s), tag) : ""; };
    const svg = (d) => `<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
    const I = {
        action: svg('<path d="M13 3L4 14h6l-1 7 9-11h-6z"></path>'),
        camera: svg('<rect x="3" y="7" width="13" height="11" rx="2"></rect><path d="M16 11l5-3v9l-5-3"></path>'),
        sound: svg('<path d="M4 9h4l5-4v14l-5-4H4z"></path><path d="M17 9a4 4 0 0 1 0 6"></path>'),
        ok: svg('<path d="M4 12.5l5 5L20 6.5"></path>'),
        fix: svg('<path d="M12 20h9"></path><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"></path>'),
        look: svg('<circle cx="11" cy="11" r="7"></circle><path d="M21 21l-4.3-4.3"></path>'),
        next: svg('<path d="M5 12h14M13 6l6 6-6 6"></path>'),
    };
    const head = (kind, title, extra) => el("ac-head", join([el("ac-kind", esc(kind), "span"), tx("ac-title", title, "span"), extra || ""]));
    const section = (label, inner) => (inner ? el("ac-sec", join([el("ac-label", esc(label)), inner])) : "");
    const chips = (items, cls) => el("ac-chips", join(items.map((s) => el("ac-chip " + (cls || ""), esc(s), "span"))));
    const bullets = (items, icon, cls) => el("ac-list " + (cls || ""), join(items.map((s) => el("ac-li", icon + el("", esc(s), "span")))), "div");
    const thumb = (v) => {
        const s = str(v);
        return s ? `<button type="button" class="ac-thumb" data-ac-result="${esc(s)}" aria-label="Open ${esc(s)}" hidden></button>` : "";
    };

    const DRAW = {
        brief(c) {
            const facts = objs(c.facts, "value").map((f) => {
                const v = str(f.value);
                return v ? el("ac-fact", join([tx("ac-fact-k", f.label, "span"), el("ac-fact-v", esc(v), "span")])) : "";
            });
            const colors = objs(c.colors, "name").map((k) => {
                const hex = hexColor(k.hex), name = str(k.name) || hex;
                if (!name) return "";
                return el("ac-color", (hex ? `<span class="ac-swatch" style="background:${hex}"></span>` : "") + el("", esc(name), "span"), "span");
            });
            return [head("Brief", c.title), el("ac-body", join([
                tx("ac-lead", c.idea),
                el("ac-facts", join(facts)),
                section("Colors", el("ac-colors", join(colors))),
                section("Changed", bullets(strings(c.changed), I.next, "ac-changed")),
            ]))];
        },
        timeline(c) {
            const ms = objs(c.moments, "title").map((m) => ({ m, from: num(m.from), to: num(m.to) }));
            const total = Math.max(num(c.seconds) || 0, ...ms.map((x) => x.to || 0));
            const timed = total > 0 && ms.every((x) => x.from != null && x.to != null && x.to > x.from);
            const parts = [];
            let at = 0;
            ms.forEach((x, i) => {
                if (timed && x.from - at > total * 0.005) parts.push(`<span class="ac-gap" style="flex-grow:${round(x.from - at)}"></span>`);
                const len = timed ? x.to - x.from : 1;
                const share = timed ? len / total : 1 / ms.length;
                const title = str(x.m.title);
                parts.push(`<button type="button" class="ac-part${share >= 0.18 ? " ac-wide" : ""}" data-ac-moment="${i}" style="flex-grow:${round(len)}" aria-label="Moment ${i + 1} ${esc(title)}" title="${esc(title)}" data-ac-name="${esc(title)}"><span class="ac-part-n">${i + 1}</span></button>`);
                at = x.to || at;
            });
            if (timed && total - at > total * 0.005) parts.push(`<span class="ac-gap" style="flex-grow:${round(total - at)}"></span>`);
            const ticks = total > 0 ? el("ac-scale", [0, 0.25, 0.5, 0.75, 1].map((f) => `<span style="left:${f * 100}%" data-ac-t="${round(Math.round(total * f * 10) / 10)}s"></span>`).join("")) : "";
            const rows = ms.map((x, i) => {
                const when = x.from != null && x.to != null ? `${round(x.from)}\u2013${round(x.to)} s` : "";
                const line = (k, name) => (str(x.m[k]) ? el("ac-li", `<span class="ac-ic" title="${name}">${I[k]}</span>` + el("", esc(str(x.m[k])), "span")) : "");
                return el("ac-row", join([
                    el("ac-num", String(i + 1), "span"),
                    el("ac-row-main", join([
                        el("ac-row-head", join([tx("ac-row-title", x.m.title, "span"), when ? el("ac-when", when, "span") : ""])),
                        line("action", "Action"), line("camera", "Camera"), line("sound", "Sound"),
                    ])),
                ])).replace('<div class="ac-row">', `<div class="ac-row" data-ac-row="${i}">`);
            });
            const len = num(c.seconds);
            return [head("Timeline", c.title, len != null ? el("ac-tag", `${round(len)} s`, "span") : ""), el("ac-body", join([
                ms.length ? el("ac-strip", parts.join("")) + ticks : "",
                el("ac-rows", join(rows)),
            ]))];
        },
        experiment(c) {
            const versions = objs(c.versions, "name").map((v) => {
                const base = /base|control|original|current/i.test(str(v.role) || str(v.name));
                return el("ac-tile" + (base ? " ac-base" : ""), join([
                    tx("ac-role", v.role || (base ? "Baseline" : ""), "span"), tx("ac-tile-title", v.name), tx("ac-tile-text", v.change),
                ]));
            });
            const rules = objs(c.decide, "then").map((d) => el("ac-rule", join([
                str(d.if) ? el("ac-if", "<b>If</b> " + esc(str(d.if))) : "",
                str(d.then) ? el("ac-then", "<b>Then</b> " + esc(str(d.then))) : "",
            ])));
            return [head("Experiment", c.title), el("ac-body", join([
                tx("ac-headline", c.question),
                str(c.prediction) ? el("ac-predict", "<b>Prediction</b> " + esc(str(c.prediction))) : "",
                section("Changes", chips(strings(c.variable), "ac-hot")),
                section("Stays the same", chips(strings(c.fixed))),
                section("Versions", el("ac-tiles", join(versions))),
                section("Look for", bullets(strings(c.look_for), '<span class="ac-box" aria-hidden="true"></span>')),
                section("Decide", el("ac-rules", join(rules))),
            ]))];
        },
        findings(c) {
            const level = { low: 1, medium: 2, high: 3 }[str(c.confidence).toLowerCase()];
            const meter = level ? el("ac-meter ac-m" + level, join([
                el("ac-bars", "<i></i><i></i><i></i>", "span"), el("", `${words(str(c.confidence).toLowerCase())} confidence`, "span"),
            ])) : "";
            const ranks = objs(c.ranking, "name").map((r, i) => {
                const score = num(r.score);
                return el("ac-rank" + (i === 0 ? " ac-top" : ""), join([
                    el("ac-num", String(i + 1), "span"),
                    thumb(r.result),
                    el("ac-row-main", join([
                        el("ac-row-head", join([tx("ac-row-title", r.name || r.result, "span"), score != null ? el("ac-when", `${round(score)}/10`, "span") : ""])),
                        score != null ? el("ac-bar", `<i style="width:${round(clamp(score, 0, 10) * 10)}%"></i>`) : "",
                        tx("ac-note-text", r.note),
                    ])),
                ]));
            });
            return [head("Findings", c.title), el("ac-body", join([
                tx("ac-headline", c.verdict), meter,
                el("ac-ranks", join(ranks)),
                section("Learned", bullets(strings(c.learned), I.ok, "ac-good")),
                str(c.next) ? el("ac-next", I.next + el("", "<b>Next</b> " + esc(str(c.next)), "span")) : "",
            ]))];
        },
        review(c) {
            const n = num(c.score);
            const score = n == null ? null : Math.round(clamp(n, 0, 100));
            const ring = score == null ? "" : el("ac-ring " + (score >= 75 ? "ac-hi" : score >= 45 ? "ac-mid" : "ac-lo"),
                `<svg viewBox="0 0 44 44" width="54" height="54" aria-hidden="true"><circle cx="22" cy="22" r="19"></circle><circle class="ac-arc" cx="22" cy="22" r="19" pathLength="100" stroke-dasharray="${score} 100"></circle></svg><span>${score}</span>`);
            return [head("Review", c.title), el("ac-body", join([
                el("ac-verdict", join([ring, thumb(c.result), tx("ac-headline", c.verdict)])),
                el("ac-cols", join([
                    el("ac-col", section("Works", bullets(strings(c.works), I.ok, "ac-good"))),
                    el("ac-col", section("Fix", bullets(strings(c.fix), I.fix, "ac-fix"))),
                ])),
            ]))];
        },
        ideas(c) {
            const tiles = objs(c.items, "title").map((it) => {
                const put = [str(it.title), str(it.hook)].filter(Boolean).join(": ");
                if (!put) return "";
                return `<button type="button" class="ac-tile ac-click" data-ac-put="${esc(put)}">` + join([
                    tx("ac-role", it.mood, "span"), tx("ac-tile-title", it.title, "span"), tx("ac-tile-text", it.hook, "span"),
                    chips(strings(it.tags)),
                ]) + "</button>";
            });
            return [head("Ideas", c.title), el("ac-body", el("ac-tiles", join(tiles)))];
        },
        question(c) {
            const rec = str(c.recommended).toLowerCase();
            const opts = objs(c.options, "label").map((o) => {
                const label = str(o.label);
                if (!label) return "";
                const on = rec && label.toLowerCase() === rec;
                return `<button type="button" class="ac-option${on ? " ac-rec" : ""}" data-ac-put="${esc(label)}">` + join([
                    el("ac-row-head", join([el("ac-row-title", esc(label), "span"), on ? el("ac-tag", "Recommended", "span") : ""]), "span"),
                    tx("ac-note-text", o.detail, "span"),
                ]) + "</button>";
            });
            return [head("Question", ""), el("ac-body", join([tx("ac-headline", c.question), tx("ac-sub", c.why), el("ac-options", join(opts))]))];
        },
        compare(c) {
            const cols = strings(c.columns);
            const best = str(c.best).toLowerCase();
            const cls = (i) => (best && (cols[i] || "").toLowerCase() === best ? ' class="ac-best"' : "");
            const rows = objs(c.rows, "label");
            const n = Math.max(cols.length, ...rows.map((r) => list(r.values).length), 0);
            const idx = Array.from({ length: n }, (_, i) => i);
            const table = n || rows.length ? '<div class="ac-scroll" tabindex="0"><table>\n'
                + (cols.length ? `<thead><tr><th></th>${idx.map((i) => `<th${cls(i)}>${esc(cols[i] || "")}</th>`).join("\n")}</tr></thead>\n` : "")
                + `<tbody>${rows.map((r) => { const v = list(r.values).map(str); return `<tr><th>${esc(str(r.label))}</th>\n${idx.map((i) => `<td${cls(i)}>${esc(v[i] || "")}</td>`).join("\n")}</tr>`; }).join("\n")}</tbody></table></div>` : "";
            const bestTag = best && cols.some((x) => x.toLowerCase() === best) ? el("ac-tag", "Best: " + esc(str(c.best)), "span") : "";
            return [head("Compare", c.title, bestTag), el("ac-body", table)];
        },
        steps(c) {
            const items = objs(c.items, "title").map((s, i) => el("ac-step", join([
                el("ac-num", String(i + 1), "span"),
                el("ac-row-main", join([tx("ac-row-title", s.title), tx("ac-note-text", s.detail)])),
            ])));
            return [head("Steps", c.title), el("ac-body", el("ac-steps", join(items)))];
        },
        note(c) {
            return ["", el("ac-body", join([tx("ac-row-title", c.title), tx("ac-note-text", c.text)]))];
        },
    };

    function generic(c) {
        const rows = Object.keys(c).filter((k) => k !== "type" && k !== "title").map((k) => {
            const v = Array.isArray(c[k]) ? c[k].map(str).filter(Boolean).join("; ") : str(c[k]);
            return v ? el("ac-fact", join([el("ac-fact-k", esc(words(k)), "span"), el("ac-fact-v", esc(v), "span")])) : "";
        });
        return [head("Summary", c.title), el("ac-body", el("ac-facts ac-stack", join(rows)))];
    }

    function wrap(type, parts, extra) {
        return `<div class="agent-card ac-t-${type}${extra || ""}">${join(parts)}</div>`;
    }
    function drawObject(c) {
        const type = str(c.type).toLowerCase();
        const known = Object.prototype.hasOwnProperty.call(DRAW, type);
        const tone = type === "note" ? " ac-tone-" + (["info", "success", "warning", "problem"].includes(str(c.tone).toLowerCase()) ? str(c.tone).toLowerCase() : "info") : "";
        return wrap(known ? type : "other", known ? DRAW[type](c) : generic(c), tone);
    }
    function renderAgentCard(text) {
        try {
            const v = parse(text);
            const cards = (Array.isArray(v) ? v : [v]).filter(isObj);
            if (cards.length) return join(cards.map(drawObject));
        } catch (e) { /* fall through to plain lines */ }
        const lines = salvage(text);
        return wrap("plain", [el("ac-body", lines.length
            ? join(lines.map((s) => el("ac-note-text", esc(s))))
            : el("ac-note-text", "This part of the reply could not be shown."))]);
    }

    /* ---------- plain text (copy, transcripts, the single-bubble panes) ---------- */
    const SKIP = new Set(["type", "tone", "hex"]);
    function textLines(c) {
        const out = [];
        const title = str(c.title);
        if (title) out.push(`**${title}**`);
        const one = (x) => {
            if (!isObj(x)) return str(x);
            if (x.from != null && x.to != null) {
                return `${str(x.from)}\u2013${str(x.to)} s: ${[x.title, x.action, x.camera, x.sound].map(str).filter(Boolean).join(" · ")}`;
            }
            if (x.if != null) return `If ${str(x.if)}, then ${str(x.then)}`;
            return Object.keys(x).filter((k) => !SKIP.has(k)).map((k) => (k === "score" ? `score ${str(x[k])}` : str(x[k]))).filter(Boolean).join(" · ");
        };
        for (const k of Object.keys(c)) {
            if (k === "title" || SKIP.has(k)) continue;
            if (Array.isArray(c[k])) {
                const items = c[k].map(one).filter(Boolean);
                if (items.length) out.push(`${words(k)}:`, ...items.map((s) => `- ${s}`));
            } else {
                const s = one(c[k]);
                if (s) out.push(`${words(k)}: ${s}`);
            }
        }
        return out;
    }
    function cardToText(text) {
        try {
            const v = parse(text);
            const cards = (Array.isArray(v) ? v : [v]).filter(isObj);
            if (cards.length) return cards.map((c) => textLines(c).join("\n")).join("\n\n");
        } catch (e) { /* fall through */ }
        return salvage(text).join("\n");
    }

    W.renderAgentCard = renderAgentCard;
    W.cardToText = cardToText;
    if (typeof document === "undefined") return;

    /* ---------- chat elements ---------- */
    /* "msg-ai" makes the chat treat a card as part of the agent's reply (header, copy, saving). */
    W.buildAgentCardEl = (text) => {
        const host = document.createElement("div");
        host.className = "msg-ai agent-card-host";
        host.dataset.acText = cardToText(text);
        host.innerHTML = renderAgentCard(text);
        return host;
    };
    W.buildAgentCardSkeleton = () => {
        const host = document.createElement("div");
        host.className = "agent-card-host ac-skel";
        host.setAttribute("role", "status");
        host.setAttribute("aria-label", "The agent is writing");
        host.innerHTML = '<div class="agent-card"><i></i><i></i><i></i></div>';
        return host;
    };
    /* played once, by script, so a card restored from saved HTML never replays it */
    W.agentCardEnter = (host) => {
        if (!host || !host.animate || (W.matchMedia && W.matchMedia("(prefers-reduced-motion: reduce)").matches)) return;
        host.animate([{ opacity: 0, transform: "translateY(8px)" }, { opacity: 1, transform: "none" }],
            { duration: 320, easing: "cubic-bezier(.16, 1, .3, 1)" });
    };

    /* ---------- result pictures: shown only when the file really resolves ---------- */
    const found = new Map();   // request query -> promise of the gallery entry (or null)
    function lookup(value) {
        const base = String(value).replace(/\\/g, "/").split("/").pop();
        const isFile = /\.(png|jpe?g|webp|gif|mp4|webm|mov)$/i.test(base);
        // not a file name: a result ID (experiment image ID or queue job id), matched exactly by the app
        if (!isFile && !/^[A-Za-z0-9_]{4,64}$/.test(value)) return Promise.resolve(null);
        const query = isFile ? `name=${encodeURIComponent(base)}` : `id=${encodeURIComponent(value)}`;
        if (!found.has(query)) {
            // a miss for an ID (its job may still be running) and a failed request are asked again next time
            const forget = () => { found.delete(query); return null; };
            found.set(query, fetch(`/api/outputs/one?${query}`)
                .then((r) => (r.ok ? r.json() : isFile && r.status < 500 ? null : forget()))
                .catch(forget));
        }
        return found.get(query);
    }
    function hydrate(root) {
        if (!root.querySelectorAll) return;
        root.querySelectorAll(".ac-thumb[hidden]").forEach((btn) => {
            lookup(btn.dataset.acResult).then((item) => {
                if (!item || !item.thumb || btn.firstChild) return;
                const img = document.createElement("img");
                img.alt = "";
                img.loading = "lazy";
                img.src = item.thumb;
                btn.dataset.acOpen = item.name;
                btn.appendChild(img);
                btn.hidden = false;
            });
        });
    }
    function watchBox(box) {
        hydrate(box);
        new MutationObserver((muts) => {
            for (const m of muts) for (const n of m.addedNodes) if (n.nodeType === 1) hydrate(n);
        }).observe(box, { childList: true });
    }
    // every chat session has its own message box
    function watch() {
        if (typeof window.__onChatBox === "function") { window.__onChatBox(watchBox); return; }
        const box = document.getElementById("assistant-messages");
        if (box) watchBox(box);
    }
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", watch);
    else watch();
    document.addEventListener("error", (e) => {
        const btn = e.target && e.target.closest && e.target.closest(".ac-thumb");
        if (btn) { btn.hidden = true; console.warn(`[AgentCards] The picture for '${btn.dataset.acResult}' did not load; hidden.`); }
    }, true);

    /* Put a choice into the message box. Never sends, never overwrites typed text. */
    function putInComposer(text) {
        const input = document.getElementById("assistant-input");
        if (!input || !text) return;
        const typed = input.value.replace(/\s+$/, "");
        if (typed.split("\n").includes(text)) { input.focus(); return; }
        input.value = typed ? `${typed}\n${text}` : text;
        input.dispatchEvent(new Event("input", { bubbles: true }));
        input.focus();
        input.setSelectionRange(input.value.length, input.value.length);
    }

    document.addEventListener("click", (e) => {
        const t = e.target.closest && e.target.closest(".agent-card [data-ac-put], .agent-card [data-ac-moment], .agent-card [data-ac-open]");
        if (!t) return;
        if (t.dataset.acPut !== undefined) { putInComposer(t.dataset.acPut); return; }
        if (t.dataset.acOpen !== undefined) {
            if (typeof W.openViewerByFilename === "function") W.openViewerByFilename(t.dataset.acOpen);
            return;
        }
        const card = t.closest(".agent-card");
        const i = t.dataset.acMoment;
        card.querySelectorAll("[data-ac-moment]").forEach((p) => p.classList.toggle("ac-on", p.dataset.acMoment === i));
        card.querySelectorAll("[data-ac-row]").forEach((r) => r.classList.toggle("ac-on", r.dataset.acRow === i));
    });
})();

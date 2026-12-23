/* Long-form 12: the film timeline panel.
   One tile per shot of a long film: still, prompt, length, model, status, quality, approval, trim, transition, order.
   Opened from the gallery (final film in the viewer / tile menu), the Outputs panel card and the long-form approval card.
   Talks to /api/films/* (backend/films). Live: listens to the "ah-progress-event" re-broadcast of film_update / film_progress.
   Everything is defensive: a missing endpoint just shows a plain message. Logs use the [Timeline] prefix. */
(function () {
    "use strict";

    function tlog(msg, level) {
        try {
            if (typeof log === "function") log("[Timeline] " + msg, level || "info");
            else console.log("[Timeline] " + msg);
        } catch (e) { /* ignore */ }
    }
    function ttoast(msg, kind) {
        try {
            if (window.AH && typeof window.AH.toast === "function") window.AH.toast(msg, kind || "success");
            else if (typeof toast === "function") toast(msg, kind || "success");
        } catch (e) { /* ignore */ }
    }
    function esc(s) {
        return String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
    }
    function baseName(p) { return String(p || "").split(/[\\/]/).pop(); }
    async function tj(url, opts) {
        const resp = await fetch(url, Object.assign({ headers: { "Content-Type": "application/json" } }, opts || {}));
        let data = null;
        try { data = await resp.json(); } catch (e) { data = null; }
        if (!resp.ok) throw new Error((data && (data.detail || data.error)) || `HTTP ${resp.status}`);
        return data || {};
    }
    function post(url, body) { return tj(url, { method: "POST", body: JSON.stringify(body || {}) }); }

    const T = {
        list: [],            // [{group,title,final_file,updated,shot_count,status}]
        detail: {},          // group -> full record
        progress: {},        // group -> {done,total,rendering_shot}
        open: "",            // group shown in the panel
        work: null,          // {order:[n], shots:{n:{trim_in,trim_out,transition,approved}}, dirty}
        deleted: {},         // group -> true once its shot clips were deleted
        confirmDel: false,
        busy: false,
        pointerDown: false,   // a mouse press is in progress inside the panel: do not rebuild the buttons under it
        renderLater: false,
    };

    function notifyChanged() {
        try { window.dispatchEvent(new CustomEvent("ah-films-changed")); } catch (e) { /* ignore */ }
    }

    // ------------------------------------------------------------------ data
    async function refresh() {
        try {
            const r = await tj("/api/films");
            T.list = Array.isArray(r.films) ? r.films : [];
            tlog(`Film list: ${T.list.length} film(s).`);
            notifyChanged();
        } catch (e) {
            tlog(`Could not read the film list (${e.message || e}).`, "warn");
        }
        return T.list;
    }
    async function loadDetail(group) {
        const rec = await tj(`/api/films/${encodeURIComponent(group)}`);
        T.detail[group] = rec;
        return rec;
    }
    function isFilm(it) {
        const n = it && it.name;
        return !!n && T.list.some((f) => baseName(f.final_file) === n);
    }
    async function groupForItem(it) {
        const n = it && it.name;
        const hit = T.list.find((f) => baseName(f.final_file) === n);
        if (hit) return hit.group;
        const rel = it && it.url ? String(it.url).replace(/^\/outputs\//, "") : `${(it && it.date) || ""}/${n}`;
        try {
            const r = await tj(`/api/films/by-file?path=${encodeURIComponent(rel)}`);
            return (r && r.group) || "";
        } catch (e) { return ""; }
    }

    // ------------------------------------------------------------------ live events
    function mergeDetailIntoWork(rec) {
        // keep the user's unsaved edits, take statuses / files / seeds from the server
        T.detail[rec.group] = rec;
        if (!T.work || T.open !== rec.group) return;
        if (!T.work.dirty) T.work = makeWork(rec);
    }
    function onEvent(ev) {
        try {
            const type = ev && ev.type;
            const d = ev && ev.data;
            if (type === "film_update" && d && d.group) {
                tlog(`Film update for ${d.group}: ${(d.shots || []).length} shot(s).`);
                mergeDetailIntoWork(d);
                const row = T.list.find((f) => f.group === d.group);
                if (row) { row.final_file = d.final_file || row.final_file; row.title = d.title || row.title; row.updated = d.updated || row.updated; row.shot_count = (d.shots || []).length; }
                else T.list.unshift({ group: d.group, title: d.title || d.group, final_file: d.final_file || "", updated: d.updated || "", shot_count: (d.shots || []).length, status: "" });
                if (T.open === d.group) render();
                notifyChanged();
            } else if (type === "film_progress" && d && d.group) {
                T.progress[d.group] = { done: Number(d.done) || 0, total: Number(d.total) || 0, rendering_shot: d.rendering_shot };
                if (!T.detail[d.group]) loadDetail(d.group).then(() => notifyChanged()).catch(() => {});
                tlog(`Film progress ${d.group}: ${d.done} of ${d.total} done, shot ${d.rendering_shot} rendering.`);
                if (T.open === d.group) render();
                notifyChanged();
            }
        } catch (e) { tlog("Event handling failed: " + (e && e.message || e), "warn"); }
    }

    // ------------------------------------------------------------------ working copy
    function makeWork(rec) {
        const w = { order: [], shots: {}, dirty: false };
        (rec.shots || []).forEach((s) => {
            w.order.push(s.shot);
            w.shots[s.shot] = { trim_in: Number(s.trim_in) || 0, trim_out: Number(s.trim_out) || 0, transition: s.transition || "cut", approved: !!s.approved };
        });
        return w;
    }
    function shotOf(rec, n) { return (rec.shots || []).find((s) => s.shot === n) || null; }
    const STATUS_TXT = { queued: ["Waiting", ""], rendering: ["Rendering...", "busy"], done: ["Ready", "ok"], failed: ["Failed", "bad"], stopped: ["Not run", ""] };
    const TRANS_TXT = { cut: "Straight cut", crossfade: "Crossfade", jcut: "J-cut (sound leads in)" };

    // ------------------------------------------------------------------ panel
    function ensureDom() {
        let ov = document.getElementById("tl-overlay");
        if (ov) return ov;
        ov = document.createElement("div");
        ov.id = "tl-overlay";
        ov.hidden = true;
        ov.style.display = "none";
        ov.innerHTML = '<div class="tl-panel" role="dialog" aria-label="Film timeline"></div>';
        ov.addEventListener("mousedown", (e) => { if (e.target === ov) close(); });
        ov.addEventListener("click", onPanelClick);
        ov.addEventListener("change", onPanelChange);
        ov.addEventListener("mousedown", () => { T.pointerDown = true; }, true);
        document.addEventListener("mouseup", () => {
            if (!T.pointerDown) return;
            setTimeout(() => { T.pointerDown = false; if (T.renderLater) render(); }, 0);
        }, true);
        ov.addEventListener("mouseover", onThumbOver);
        ov.addEventListener("mouseout", onThumbOut);
        document.body.appendChild(ov);
        document.addEventListener("keydown", (e) => { if (e.key === "Escape" && T.open) { e.stopPropagation(); close(); } }, true);
        return ov;
    }
    function close() {
        const ov = document.getElementById("tl-overlay");
        if (ov) { ov.hidden = true; ov.style.display = "none"; if (ov.firstChild) ov.firstChild.innerHTML = ""; }   // emptied so no stale button can be clicked while the panel is closed
        T.open = ""; T.work = null; T.confirmDel = false;
        tlog("Timeline closed.");
    }
    async function openGroup(group) {
        if (!group) return;
        const ov = ensureDom();
        T.open = group; T.confirmDel = false;
        ov.hidden = false; ov.style.display = "flex";
        ov.firstChild.innerHTML = '<div class="tl-sub">Loading the film...</div>';
        try {
            const rec = await loadDetail(group);
            T.work = makeWork(rec);
            tlog(`Opened timeline for ${group} (${(rec.shots || []).length} shots).`);
            render();
        } catch (e) {
            ov.firstChild.innerHTML = `<div class="tl-head"><div class="tl-title">Film timeline</div><button type="button" class="tl-b" data-tl="close">Close</button></div><div class="tl-note">Could not open this film: ${esc(e.message || e)}</div>`;
            tlog(`Could not open ${group}: ${e.message || e}`, "warn");
        }
    }
    async function openForItem(it) {
        const g = await groupForItem(it);
        if (!g) { ttoast("This file is not part of a long film.", "error"); return false; }
        await openGroup(g);
        return true;
    }

    function clipUrl(group, n) { return `/api/films/${encodeURIComponent(group)}/shots/${n}/clip`; }
    function stillUrl(group, n) { return `/api/films/${encodeURIComponent(group)}/shots/${n}/still`; }
    function clipsGone(rec) {
        if (T.deleted[rec.group] || rec.clips_deleted) return true;
        const shots = rec.shots || [];
        return shots.length > 0 && shots.every((s) => s.status === "done" && !s.clip_file);
    }

    function tileHtml(rec, n, idx, count, gone) {
        const s = shotOf(rec, n);
        if (!s) return "";
        const w = T.work.shots[n] || {};
        let st = STATUS_TXT[s.status] || [String(s.status || "?"), ""];
        // a render stopped on purpose (the pod was shut down) is neutral, not a red failure
        const cancelled = s.status === "failed" && /^cancelled\b/i.test(String(s.error || ""));
        if (cancelled) st = ["Cancelled", ""];
        const q = s.quality === "draft" ? ["Draft (quick preview)", "busy"] : ["Final quality", "ok"];
        const hasClip = !!s.clip_file && !gone;
        const ro = gone ? " disabled" : "";
        const transSel = ["cut", "crossfade", "jcut"].map((t) => `<option value="${t}"${(w.transition || "cut") === t ? " selected" : ""}>${esc(TRANS_TXT[t])}</option>`).join("");
        return `<article class="tl-tile${s.status === "failed" && !cancelled ? " tl-failed" : ""}${s.status === "rendering" ? " tl-rendering" : ""}" data-shot="${n}">` +
            `<div class="tl-row"><b>Shot ${n}</b><span class="tl-badge ${st[1]}">${esc(st[0])}</span><span class="tl-badge ${q[1]}">${esc(q[0])}</span><span style="flex:1"></span>` +
            `<button type="button" class="tl-b" data-tl="left" data-shot="${n}" title="Move earlier"${idx === 0 || gone ? " disabled" : ""}>&#9664;</button>` +
            `<button type="button" class="tl-b" data-tl="right" data-shot="${n}" title="Move later"${idx === count - 1 || gone ? " disabled" : ""}>&#9654;</button></div>` +
            `<div class="tl-thumb" data-thumb="${n}"><img loading="lazy" alt="Still for shot ${n}" src="${esc(stillUrl(rec.group, n) + "?v=" + encodeURIComponent(String(s.clip_file || "") + "|" + String(s.status || "") + "|" + String(rec.updated || "")))}" onerror="this.style.visibility='hidden'">` +
            (hasClip ? `<button type="button" class="tl-b tl-play" data-tl="play" data-shot="${n}">&#9654; Play clip</button>` : "") + `</div>` +
            (cancelled ? `<div class="tl-note tl-neutral">${esc(s.error)} Re-render it when you are ready.</div>`
                : s.status === "stopped" ? `<div class="tl-note tl-neutral">Shot ${n} was not run.${s.error ? " " + esc(s.error) : ""} Re-render it once the earlier shot is fixed.</div>`
                : s.status === "failed" ? `<div class="tl-note">Shot ${n} failed - re-render it.${s.error ? " " + esc(s.error) : ""}</div>` : "") +
            `<div class="tl-row"><span>${esc(Number(s.seconds) || 0)} sec</span><span>&middot; ${esc(s.model || "model not set")}</span></div>` +
            `<details class="tl-prompt"><summary>Prompt</summary><div>${esc(s.prompt || "")}</div></details>` +
            `<div class="tl-row"><label>Cut in (sec)</label><input class="tl-in tl-num" type="number" min="0" step="0.1" data-tl-f="trim_in" data-shot="${n}" value="${esc(w.trim_in)}"${ro}>` +
            `<label>out</label><input class="tl-in tl-num" type="number" min="0" step="0.1" data-tl-f="trim_out" data-shot="${n}" value="${esc(w.trim_out)}"${ro}></div>` +
            `<div class="tl-row"><label>Into the next shot</label><select class="tl-sel" data-tl-f="transition" data-shot="${n}"${ro}>${transSel}</select></div>` +
            `<div class="tl-row"><label><input type="checkbox" data-tl-f="approved" data-shot="${n}"${w.approved ? " checked" : ""}${ro}> Approved for the final render</label></div>` +
            `<div class="tl-row"><button type="button" class="tl-b" data-tl="rerender" data-shot="${n}"${gone ? " disabled" : ""}>Re-render</button>` +
            `<button type="button" class="tl-b" data-tl="rerender-new" data-shot="${n}"${gone ? " disabled" : ""}>Re-render, new look</button></div>` +
            `</article>`;
    }

    function render() {
        const ov = document.getElementById("tl-overlay");
        if (!ov || !T.open) return;
        const rec = T.detail[T.open];
        if (!rec || !T.work) return;
        // A live update must not rebuild the panel between a button press and release (the click would be lost),
        // nor while a hover preview is playing: do it right after.
        if (T.pointerDown || ov.querySelector("video.tl-hover")) { T.renderLater = true; return; }
        T.renderLater = false;
        // keep scroll position across live re-renders
        const bodyOld = ov.querySelector(".tl-body");
        const scroll = bodyOld ? bodyOld.scrollTop : 0;
        const gone = clipsGone(rec);
        const prog = T.progress[rec.group];
        const count = T.work.order.length;
        const grade = rec.grade;
        let gradeTxt = "";
        if (grade && typeof grade === "object") gradeTxt = [grade.name, grade.summary || grade.description].filter(Boolean).join(" - ");
        else if (grade) gradeTxt = String(grade);
        const finalName = baseName(rec.final_file);
        const progTxt = prog && prog.total
            ? (prog.done >= prog.total ? ` &middot; All ${esc(prog.total)} shots done`
                : (!prog.rendering_shot || prog.rendering_shot === "?") ? ` &middot; Rendering (${esc(prog.done)} of ${esc(prog.total)} done)`
                : ` &middot; Shot ${esc(prog.rendering_shot)} of ${esc(prog.total)} rendering (${esc(prog.done)} done)`)
            : "";
        ov.firstChild.innerHTML =
            `<div class="tl-head"><div class="tl-title">${esc(rec.title || rec.group)}</div>` +
            `<button type="button" class="tl-b" data-tl="close">Close</button></div>` +
            `<div class="tl-sub">${count} shot${count === 1 ? "" : "s"}${progTxt}` +
            `${finalName ? ` &middot; Final film: <b>${esc(finalName)}</b>` : " &middot; the final film is not joined yet"}` +
            `${gradeTxt ? `<br>Film-wide colour look: <b>${esc(gradeTxt)}</b>` : ""}</div>` +
            (rec.script ? `<details class="tl-prompt"><summary>Script</summary><div class="tl-script">${esc(rec.script)}</div></details>` : "") +
            (gone ? `<div class="tl-note">The separate shot clips were deleted, so this timeline is read-only. The joined film is untouched.</div>` : "") +
            `<div class="tl-body"><div class="tl-grid">${T.work.order.map((n, i) => tileHtml(rec, n, i, count, gone)).join("")}</div></div>` +
            (T.confirmDel
                ? `<div class="tl-foot"><span class="tl-note">Delete every separate shot clip? The joined film stays. The timeline becomes read-only and this cannot be undone.</span>` +
                  `<button type="button" class="tl-b tl-danger" data-tl="delete-yes">Yes, delete the shot clips</button><button type="button" class="tl-b" data-tl="delete-no">Keep them</button></div>`
                : `<div class="tl-foot">` +
                  `<button type="button" class="tl-b tl-primary" data-tl="save"${T.work.dirty && !gone ? "" : " disabled"}>Save changes</button>` +
                  `<button type="button" class="tl-b" data-tl="rejoin"${gone ? " disabled" : ""}>Join the film again</button>` +
                  `<button type="button" class="tl-b" data-tl="draft-all"${gone ? " disabled" : ""}>Quick-preview all shots</button>` +
                  `<button type="button" class="tl-b" data-tl="finals"${gone ? " disabled" : ""}>Render approved shots at final quality</button>` +
                  `<span class="tl-spacer"></span>` +
                  `<button type="button" class="tl-b tl-danger" data-tl="delete"${gone ? " disabled" : ""}>Delete shot clips</button></div>`);
        const nb = ov.querySelector(".tl-body");
        if (nb) nb.scrollTop = scroll;
    }

    function readWorkFromDom() {
        // keep typed-but-unfired values (number inputs fire change on blur)
        const ov = document.getElementById("tl-overlay");
        if (!ov || !T.work) return;
        ov.querySelectorAll("[data-tl-f]").forEach((el) => {
            const n = Number(el.dataset.shot), f = el.dataset.tlF, w = T.work.shots[n];
            if (!w) return;
            if (f === "approved") w.approved = !!el.checked;
            else if (f === "transition") w.transition = el.value;
            else w[f] = Math.max(0, Number(el.value) || 0);
        });
    }
    // Hover preview: the clip plays muted and looping inside the shot tile while the pointer is on it.
    function onThumbOver(e) {
        const th = e.target.closest && e.target.closest(".tl-thumb");
        if (!th || (e.relatedTarget && th.contains(e.relatedTarget))) return;
        if (th.querySelector("video")) return;                       // already playing (hover or the Play button)
        const rec = T.detail[T.open];
        const n = Number(th.dataset.thumb);
        const s = rec && shotOf(rec, n);
        if (!rec || !s || !s.clip_file || clipsGone(rec)) return;
        const v = document.createElement("video");
        v.className = "tl-hover";
        v.muted = true; v.loop = true; v.autoplay = true; v.playsInline = true;
        v.src = clipUrl(rec.group, n);
        const img = th.querySelector("img");
        th.insertBefore(v, img ? img.nextSibling : th.firstChild);
        const pr = v.play(); if (pr && pr.catch) pr.catch(() => {});
        tlog(`Hover preview of shot ${n}.`);
    }
    function onThumbOut(e) {
        const th = e.target.closest && e.target.closest(".tl-thumb");
        if (!th || (e.relatedTarget && th.contains(e.relatedTarget))) return;
        const v = th.querySelector("video.tl-hover");
        if (!v) return;
        try { v.pause(); } catch (x) { /* ignore */ }
        v.remove();
        if (T.renderLater) render();
    }
    function onPanelChange(e) {
        const el = e.target.closest && e.target.closest("[data-tl-f]");
        if (!el || !T.work) return;
        readWorkFromDom();
        T.work.dirty = true;
        const sv = document.querySelector('#tl-overlay [data-tl="save"]');
        if (sv) sv.disabled = false;
        tlog(`Shot ${el.dataset.shot}: ${el.dataset.tlF} changed (not saved yet).`);
    }

    async function save() {
        const rec = T.detail[T.open];
        if (!rec || !T.work) return false;
        readWorkFromDom();
        if (!T.work.dirty) return true;
        try {
            const shots = {};
            Object.keys(T.work.shots).forEach((n) => { shots[n] = T.work.shots[n]; });
            const r = await post(`/api/films/${encodeURIComponent(rec.group)}/update`, { order: T.work.order, shots });
            if (r && r.group) T.detail[rec.group] = r;
            T.work = makeWork(T.detail[rec.group]);
            tlog(`Saved timeline changes for ${rec.group}.`);
            ttoast("Timeline changes saved.");
            return true;
        } catch (e) {
            ttoast(`Could not save: ${e.message || e}`, "error");
            tlog(`Save failed: ${e.message || e}`, "warn");
            return false;
        }
    }

    async function act(label, fn) {
        if (T.busy) { tlog(`${label} ignored: another timeline action is still running (expected idle, found busy).`, "warn"); return; }
        T.busy = true;
        try { await fn(); } catch (e) {
            ttoast(`${label} did not work: ${e.message || e}`, "error");
            tlog(`${label} failed: ${e.message || e}`, "warn");
        } finally { T.busy = false; render(); }
    }

    function onPanelClick(e) {
        const b = e.target.closest && e.target.closest("[data-tl]");
        if (!b) return;
        if (b.disabled) { tlog(`Click on "${b.dataset.tl}" ignored: that button is disabled (expected enabled).`, "warn"); return; }
        const what = b.dataset.tl;
        if (what !== "play") tlog(`Button "${what}"${b.dataset.shot ? " shot " + b.dataset.shot : ""} clicked.`);
        const n = Number(b.dataset.shot);
        const rec = T.detail[T.open];
        if (what === "close") return close();
        if (!rec || !T.work) {
            tlog(`Click on "${what}" ignored: no film is loaded in the panel (found record ${rec ? "yes" : "no"}, working copy ${T.work ? "yes" : "no"}).`, "warn");
            ttoast("Nothing was done: the film timeline is not open. Open the film's timeline first, then press the button again.", "error");
            return;
        }
        const g = rec.group;
        if (what === "left" || what === "right") {
            readWorkFromDom();
            const i = T.work.order.indexOf(n), j = what === "left" ? i - 1 : i + 1;
            if (i < 0 || j < 0 || j >= T.work.order.length) return;
            const o = T.work.order; [o[i], o[j]] = [o[j], o[i]];
            T.work.dirty = true;
            tlog(`Shot ${n} moved ${what === "left" ? "earlier" : "later"} (not saved yet).`);
            return render();
        }
        if (what === "play") {
            const th = b.closest(".tl-thumb");
            if (th) th.innerHTML = `<video controls autoplay playsinline src="${esc(clipUrl(g, n))}"></video>`;
            tlog(`Playing clip of shot ${n}.`);
            return;
        }
        if (what === "save") return act("Saving", save);
        if (what === "rerender" || what === "rerender-new") {
            return act("Re-render", async () => {
                const s = shotOf(rec, n);
                const q = s && s.quality === "final" ? "final" : "draft";
                await post(`/api/films/${encodeURIComponent(g)}/shots/${n}/rerender`, { new_seed: what === "rerender-new", quality: q });
                tlog(`Re-render requested: shot ${n}, ${what === "rerender-new" ? "new seed" : "same seed"}, ${q}.`);
                ttoast(`Shot ${n} is re-rendering.`);
            });
        }
        if (what === "rejoin") {
            return act("Joining the film", async () => {
                if (!(await save())) { tlog("Re-join stopped: the timeline changes could not be saved first.", "warn"); return; }
                await post(`/api/films/${encodeURIComponent(g)}/rejoin`, {});
                tlog("Re-join requested.");
                ttoast("Joining the film again...");
            });
        }
        if (what === "draft-all") {
            return act("Quick preview", async () => {
                await post(`/api/films/${encodeURIComponent(g)}/draft-all`, {});
                tlog("Draft all shots requested.");
                ttoast("Quick previews are rendering for every shot.");
            });
        }
        if (what === "finals") {
            return act("Final render", async () => {
                if (!(await save())) { tlog("Final render stopped: the timeline changes could not be saved first.", "warn"); return; }
                const shots = T.work.order.filter((x) => T.work.shots[x] && T.work.shots[x].approved);
                if (!shots.length) { tlog("Final render stopped: no shot is ticked 'Approved' (expected at least one).", "warn"); ttoast("Tick 'Approved' on at least one shot first.", "error"); return; }
                await post(`/api/films/${encodeURIComponent(g)}/render-finals`, { shots });
                tlog(`Final render requested for shots ${shots.join(", ")}.`);
                ttoast(`Rendering ${shots.length} approved shot${shots.length === 1 ? "" : "s"} at final quality.`);
            });
        }
        if (what === "delete") { T.confirmDel = true; return render(); }
        if (what === "delete-no") { T.confirmDel = false; return render(); }
        if (what === "delete-yes") {
            T.confirmDel = false;
            return act("Deleting shot clips", async () => {
                await post(`/api/films/${encodeURIComponent(g)}/delete-clips`, {});
                T.deleted[g] = true;
                tlog(`Shot clips of ${g} deleted; timeline is now read-only.`);
                ttoast("Shot clips deleted.");
                try { T.detail[g] = await loadDetail(g); T.work = makeWork(T.detail[g]); } catch (e) { /* keep local */ }
            });
        }
    }

    // ------------------------------------------------------------------ clip list + overlay player
    function playOverlay(url, name) {
        const old = document.getElementById("tl-play-overlay");
        if (old) old.remove();
        const ov = document.createElement("div");
        ov.id = "tl-play-overlay";
        ov.style.cssText = "position:fixed;inset:0;z-index:10100;background:rgba(0,0,0,.85);display:flex;align-items:center;justify-content:center;flex-direction:column;gap:10px";
        const v = document.createElement("video");
        v.src = url; v.controls = true; v.autoplay = true; v.playsInline = true;
        v.style.cssText = "max-width:90vw;max-height:82vh;border-radius:12px";
        const cap = document.createElement("div");
        cap.textContent = name + "  (click outside the video or press Esc to close)";
        cap.style.cssText = "color:#ddd;font-size:12px";
        ov.appendChild(v); ov.appendChild(cap);
        const closeIt = () => { try { v.pause(); } catch (e) { /* ignore */ } ov.remove(); document.removeEventListener("keydown", onKey, true); };
        const onKey = (ev) => { if (ev.key === "Escape") { ev.stopPropagation(); closeIt(); } };
        ov.addEventListener("click", (ev) => { if (ev.target !== v) closeIt(); });
        document.addEventListener("keydown", onKey, true);
        document.body.appendChild(ov);
        tlog(`Playing ${name}.`);
    }
    async function showClips(group) {
        if (!group) return;
        const ov = ensureDom();
        T.open = ""; // clip list is not the editing panel
        let rec;
        try { rec = await loadDetail(group); } catch (e) { ttoast(`Could not read the film: ${e.message || e}`, "error"); return; }
        const gone = clipsGone(rec);
        const rows = (rec.shots || []).filter((s) => s.clip_file && !gone).map((s) =>
            `<div class="tl-row"><b>Shot ${s.shot}</b><span>${esc(Number(s.seconds) || 0)} sec</span><button type="button" class="tl-b" data-tl-clip="${s.shot}" data-tl-group="${esc(group)}">&#9654; Play</button></div>`).join("");
        ov.hidden = false; ov.style.display = "flex";
        ov.firstChild.innerHTML = `<div class="tl-head"><div class="tl-title">Shot clips - ${esc(rec.title || group)}</div><button type="button" class="tl-b" data-tl="close">Close</button></div>` +
            `<div class="tl-clips">${rows || '<div class="tl-sub">There are no separate shot clips for this film (they were deleted or have not rendered yet).</div>'}</div>` +
            `<div class="tl-foot"><button type="button" class="tl-b tl-primary" data-tl-open="${esc(group)}">Open the timeline</button></div>`;
        tlog(`Shot clip list for ${group}.`);
    }

    // ------------------------------------------------------------------ outputs card + approval card hooks
    function groupForJob(j, outName) {
        try {
            if (outName) { const f = T.list.find((x) => baseName(x.final_file) === outName); if (f) return f.group; }
            const ids = [j && j.job_id, j && j.prompt_id].filter(Boolean);
            for (const g of Object.keys(T.detail)) {
                const rec = T.detail[g];
                if ((rec.shots || []).some((s) => s.job_id && ids.includes(s.job_id))) return g;
            }
        } catch (e) { /* ignore */ }
        return "";
    }
    // Status block for an Outputs panel card: "Shot N of M rendering" + playable finished shots + Open timeline.
    function cardHtml(j, outName) {
        try {
            const g = groupForJob(j, outName);
            if (!g) return "";
            const rec = T.detail[g];
            const prog = T.progress[g];
            const doneShots = rec ? (rec.shots || []).filter((s) => s.status === "done" && s.clip_file && !clipsGone(rec)) : [];
            const total = (prog && prog.total) || (rec && (rec.shots || []).length) || 0;
            let status = "";
            if (prog && prog.total && prog.done >= prog.total) status = `All ${prog.total} shots done`;
            else if (prog && prog.total && (!prog.rendering_shot || prog.rendering_shot === "?")) status = `Rendering (${prog.done} of ${prog.total} done)`;
            else if (prog && prog.total) status = `Shot ${prog.rendering_shot} of ${prog.total} rendering`;
            else if (total) status = `${doneShots.length} of ${total} shots ready`;
            const chips = doneShots.map((s) => `<button type="button" class="ah-b" data-tl-clip="${s.shot}" data-tl-group="${esc(g)}" title="Play shot ${s.shot}">&#9654; Shot ${s.shot}</button>`).join("");
            return (status ? `<span class="ah-out-detail-txt">${esc(status)}</span>` : "") +
                `<div class="ah-out-actions" style="flex-wrap:wrap">${chips}<button type="button" class="ah-b ah-outline" data-tl-open="${esc(g)}">Open timeline</button></div>`;
        } catch (e) { return ""; }
    }
    function attachOpenButton(container, payload) {
        try {
            // Match THIS film by id (film_group, else plan_id); only if the payload has neither, guess the first new film.
            const pl = (payload && typeof payload === "object") ? payload : {};
            const lfp = (pl.longform && typeof pl.longform === "object") ? pl.longform : {};
            const wantGroup = String(pl.film_group || lfp.film_group || "");
            const wantPlan = String(pl.plan_id || lfp.plan_id || "");
            const btn = document.createElement("button");
            btn.className = "btn btn-ghost btn-small";
            btn.textContent = "Open film timeline";
            btn.disabled = true;
            btn.title = "Available once the first shot of the film starts";
            let target = "";
            let known = new Set();
            refresh().then(() => { known = new Set(T.list.map((f) => f.group)); });
            const onChg = () => {
                if (target) return;
                let f = null;
                if (wantGroup) f = T.list.find((x) => x.group === wantGroup);
                if (!f && wantPlan) f = T.list.find((x) => String(x.plan_id || "") === wantPlan);
                if (!f && !wantGroup && !wantPlan) f = T.list.find((x) => !known.has(x.group));
                if (f) { target = f.group; btn.disabled = false; btn.title = "Open the shot timeline of this film"; }
            };
            window.addEventListener("ah-films-changed", onChg);
            btn.addEventListener("click", () => { if (target) openGroup(target); });
            container.appendChild(btn);
        } catch (e) { tlog("Could not add the timeline button: " + (e && e.message || e), "warn"); }
    }

    document.addEventListener("click", (e) => {
        const o = e.target.closest && e.target.closest("[data-tl-open]");
        if (o) { e.preventDefault(); e.stopPropagation(); openGroup(o.dataset.tlOpen); return; }
        const c = e.target.closest && e.target.closest("[data-tl-clip]");
        if (c) { e.preventDefault(); e.stopPropagation(); playOverlay(clipUrl(c.dataset.tlGroup, c.dataset.tlClip), `Shot ${c.dataset.tlClip}`); }
    }, true);

    window.addEventListener("ah-progress-event", (e) => onEvent(e.detail));
        // Plain-English description of what the film's shots are doing now, for the plan card ("" when idle).
    function activityText(groups) {
        try {
            const parts = [];
            (groups || []).forEach((g) => {
                const rec = T.detail[g];
                if (!rec) return;
                const live = (rec.shots || []).filter((s) => s.status === "queued" || s.status === "rendering");
                if (!live.length) return;
                const drafts = live.filter((s) => s.quality === "draft").map((s) => s.shot);
                const finals = live.filter((s) => s.quality !== "draft").map((s) => s.shot);
                if (drafts.length) parts.push(`Drafting shot${drafts.length > 1 ? "s" : ""} ${drafts.join(", ")}`);
                if (finals.length) parts.push(`Rendering final${finals.length > 1 ? "s" : ""} for shot${finals.length > 1 ? "s" : ""} ${finals.join(", ")}`);
            });
            return parts.join("; ");
        } catch (e) { return ""; }
    }
    // Read-only view for the Outputs panel: every known film with its saved detail (shots, still/clip files, final file).
    // Films whose detail is not loaded yet are fetched once in the background; "ah-films-changed" then redraws the panel.
    const _detailAsked = {};
    function filmsSnapshot() {
        const out = [];
        try {
            T.list.forEach((f) => {
                const rec = T.detail[f.group];
                if (!rec && !_detailAsked[f.group]) {
                    _detailAsked[f.group] = true;
                    loadDetail(f.group).then(() => notifyChanged()).catch(() => { _detailAsked[f.group] = false; });
                }
                out.push({ group: f.group, title: f.title || f.group, final_file: f.final_file || (rec && rec.final_file) || "", rec: rec || null, progress: T.progress[f.group] || null });
            });
        } catch (e) { /* ignore */ }
        return out;
    }
    window.AHTimeline = { activityText, refresh, isFilm, openForItem, openGroup, showClips, cardHtml, attachOpenButton, filmsSnapshot };
    setTimeout(refresh, 2500);
})();

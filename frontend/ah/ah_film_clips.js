/* Film clips strip for the gallery video viewer.
   When the viewer shows a film's FINAL video, a row "Clips in this film" appears with one button per shot.
   Clicking a shot plays that clip in the same viewer and shows a "Back to final film" button.
   Called from ah_gallery.js (loadCurrentViewerMedia) via window.AHFilmClips.onMedia(item, api). Never throws into the viewer. */
(function () {
    "use strict";
    const LOG = "[FilmClips]";
    const cache = new Map(); // rel path -> film record or null (not part of a film)
    let token = 0;
    let rowEl = null;

    function ensureStyle() {
        if (document.getElementById("ah-film-clips-style")) return;
        const st = document.createElement("style");
        st.id = "ah-film-clips-style";
        st.textContent =
            "#ah-v-clips{position:absolute;left:50%;transform:translateX(-50%);bottom:92px;z-index:30;max-width:92vw;display:flex;flex-direction:column;gap:6px;" +
            "padding:8px 10px;border-radius:12px;background:rgba(14,14,18,.78);backdrop-filter:blur(10px);-webkit-backdrop-filter:blur(10px);color:#eee;font-size:12px}" +
            "#ah-v-clips[hidden]{display:none}" +
            "#ah-v-clips .afc-head{display:flex;align-items:center;gap:10px;justify-content:space-between}" +
            "#ah-v-clips .afc-row{display:flex;gap:8px;overflow-x:auto}" +
            "#ah-v-clips .afc-tile{flex:0 0 auto;width:92px;border:2px solid transparent;border-radius:8px;background:#222;color:#eee;padding:0;cursor:pointer;overflow:hidden;text-align:center}" +
            "#ah-v-clips .afc-tile.on{border-color:#7aa7ff}" +
            "#ah-v-clips .afc-tile img{display:block;width:100%;height:52px;object-fit:cover;background:#111}" +
            "#ah-v-clips .afc-tile span{display:block;padding:2px 0;font-size:11px}" +
            "#ah-v-clips .afc-tile.missing{cursor:default;opacity:.6}" +
            "#ah-v-clips .afc-tile.missing .afc-miss{display:flex;align-items:center;justify-content:center;height:52px;font-size:10px;padding:0 4px}" +
            "#ah-v-clips .afc-back{border:1px solid #7aa7ff;background:transparent;color:#cfe0ff;border-radius:8px;padding:3px 10px;cursor:pointer;font-size:12px}";
        document.head.appendChild(st);
    }

    function ensureRow() {
        if (rowEl && rowEl.isConnected) return rowEl;
        const host = document.getElementById("ah-viewer");
        if (!host) return null;
        ensureStyle();
        rowEl = document.createElement("div");
        rowEl.id = "ah-v-clips";
        rowEl.hidden = true;
        host.appendChild(rowEl);
        return rowEl;
    }

    function hide() { if (rowEl) { rowEl.hidden = true; rowEl.innerHTML = ""; } }

    async function loadFilm(rel) {
        if (cache.has(rel)) return cache.get(rel);
        let rec = null;
        try {
            const r1 = await fetch("/api/films/by-file?path=" + encodeURIComponent(rel));
            if (r1.ok) {
                const g = (await r1.json()).group;
                const r2 = g ? await fetch("/api/films/" + encodeURIComponent(g)) : null;
                if (r2 && r2.ok) rec = await r2.json();
            }
        } catch (err) { console.warn(LOG, "film lookup failed for", rel, err); }
        cache.set(rel, rec);
        return rec;
    }

    function norm(p) { return String(p || "").replace(/\\/g, "/").replace(/^\/+/, ""); }

    function render(rec, api, playingShot) {
        const row = ensureRow();
        if (!row) return;
        const shots = Array.isArray(rec.shots) ? rec.shots : [];
        row.innerHTML = "";
        const head = document.createElement("div");
        head.className = "afc-head";
        const title = document.createElement("div");
        title.textContent = playingShot ? `Playing Shot ${playingShot} of ${shots.length}` : "Clips in this film";
        head.appendChild(title);
        if (playingShot) {
            const back = document.createElement("button");
            back.type = "button";
            back.className = "afc-back";
            back.textContent = "Back to final film";
            back.addEventListener("click", () => { try { api.reload(); } catch (e) { console.warn(LOG, e); } });
            head.appendChild(back);
        }
        row.appendChild(head);
        const tiles = document.createElement("div");
        tiles.className = "afc-row";
        for (const s of shots) {
            const n = Number(s.shot || 0);
            const gone = !!rec.clips_deleted || !s.clip_file;
            const b = document.createElement("button");
            b.type = "button";
            b.className = "afc-tile" + (gone ? " missing" : "") + (playingShot === n ? " on" : "");
            b.title = gone ? "This clip file is missing" : `Play shot ${n}`;
            const label = document.createElement("span");
            label.textContent = `Shot ${n}`;
            const markMissing = () => {
                b.classList.add("missing");
                b.querySelector("img")?.remove();
                if (!b.querySelector(".afc-miss")) { const m = document.createElement("div"); m.className = "afc-miss"; m.textContent = "clip file missing"; b.insertBefore(m, label); }
            };
            if (gone) {
                const m = document.createElement("div"); m.className = "afc-miss"; m.textContent = "clip file missing"; b.appendChild(m);
            } else {
                const img = document.createElement("img");
                img.alt = `Shot ${n}`;
                img.loading = "lazy";
                img.onerror = markMissing;
                img.src = `/api/films/${encodeURIComponent(rec.group)}/shots/${n}/still`;
                b.appendChild(img);
                b.addEventListener("click", () => {
                    try {
                        api.play(`/api/films/${encodeURIComponent(rec.group)}/shots/${n}/clip?v=${Date.now()}`, `${rec.group} shot ${n}`);
                        render(rec, api, n);
                    } catch (e) { console.warn(LOG, "could not play shot", n, e); }
                });
            }
            b.appendChild(label);
            tiles.appendChild(b);
        }
        row.appendChild(tiles);
        row.hidden = false;
    }

    async function onMedia(it, api) {
        const my = ++token;
        try {
            hide();
            if (!it || !api || !/\.(mp4|webm|mov|mkv)$/i.test(String(it.name || ""))) return;
            const rel = norm(it.date ? `${it.date}/${it.name}` : it.name);
            const rec = await loadFilm(rel);
            if (my !== token || !rec) return;
            const finals = [norm(rec.final_file), norm(rec.ungraded_file)].filter(Boolean);
            if (!finals.includes(rel)) { console.debug(LOG, `${rel} is not the final video of film ${rec.group} (final ${rec.final_file}).`); return; }
            console.debug(LOG, `Showing ${(rec.shots || []).length} clip(s) of film ${rec.group} under the viewer.`);
            render(rec, api, 0);
        } catch (err) { console.warn(LOG, "clips strip skipped:", err); }
    }

    window.AHFilmClips = { onMedia, hide, invalidate: () => cache.clear() };
})();

/* Film clips strip for the gallery video viewer.
   When the viewer shows a film's FINAL video with 2 or more shots, a "Clips (N)" button appears in the viewer's
   bar. It shows / hides a row with one button per shot (hidden by default, and again on every other item).
   Clicking a shot plays that clip in the same viewer and shows a "Back to final film" button.
   Styles live in ah_gallery.css (#ah-v-clips). Called from ah_gallery.js (loadCurrentViewerMedia) via window.AHFilmClips.onMedia(item, api). Never throws into the viewer. */
(function () {
    "use strict";
    const LOG = "[FilmClips]";
    const cache = new Map(); // rel path -> film record or null (not part of a film)
    let token = 0;
    let rowEl = null;

    let open = false;   // the user opened the strip for the current item
    let curRel = null;  // the item "open" belongs to
    let total = 0;      // shots of the current item (0 = no Clips button)

    function ensureRow() {
        if (rowEl && rowEl.isConnected) return rowEl;
        const host = document.getElementById("ah-v-shell"); // the viewer's combined bar
        if (!host) return null;
        rowEl = document.createElement("div");
        rowEl.id = "ah-v-clips";
        rowEl.hidden = true;
        rowEl.setAttribute("aria-label", "Clips in this film");
        host.prepend(rowEl);
        return rowEl;
    }

    function sync() {
        const has = total >= 2;
        const btn = document.getElementById("ah-v-clips-btn");
        if (btn) {
            btn.hidden = !has;
            btn.textContent = has ? `Clips (${total})` : "Clips";
            btn.setAttribute("aria-expanded", String(has && open));
            btn.classList.toggle("on", has && open);
        }
        if (rowEl) rowEl.hidden = !(has && open);
    }

    function hide() {
        total = 0;
        if (rowEl) rowEl.innerHTML = "";
        sync();
    }

    function toggle() {
        if (total < 2) return;
        open = !open;
        sync();
        console.debug(LOG, `Clips strip ${open ? "shown" : "hidden"} (${total} clips).`);
    }

    // the viewer closed: forget the open state and drop any lookup still on its way
    function reset() { token++; curRel = null; open = false; hide(); }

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
            back.className = "ah-gal-btn afc-back";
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
        total = shots.length;
        sync();
    }

    async function onMedia(it, api) {
        const my = ++token;
        try {
            const key = it ? norm(it.date ? `${it.date}/${it.name}` : it.name) : null;
            if (key !== curRel) { curRel = key; open = false; } // another item: closed again
            hide();
            if (!it || !api || !/\.(mp4|webm|mov|mkv)$/i.test(String(it.name || ""))) return;
            const rel = norm(it.date ? `${it.date}/${it.name}` : it.name);
            const rec = await loadFilm(rel);
            if (my !== token || !rec) return;
            const finals = [norm(rec.final_file), norm(rec.ungraded_file)].filter(Boolean);
            if (!finals.includes(rel)) { console.debug(LOG, `${rel} is not the final video of film ${rec.group} (final ${rec.final_file}).`); return; }
            if ((rec.shots || []).length < 2) return; // one clip: nothing to switch between
            console.debug(LOG, `Film ${rec.group}: offering its ${rec.shots.length} clip(s) behind the Clips button.`);
            render(rec, api, 0);
        } catch (err) { console.warn(LOG, "clips strip skipped:", err); }
    }

    window.AHFilmClips = { onMedia, hide, toggle, reset, isOpen: () => open && total >= 2, invalidate: () => cache.clear() };
})();

/* App icon picker + "Window" (tray mode) card, inserted into the System view. */
(function () {
  "use strict";
  const log = (m) => { try { console.log("[AppIcon] " + m); } catch (e) {} };
  let current = "silk";

  function note(msg) { const n = document.getElementById("ah-icon-note"); if (n) n.textContent = msg; }

  function markSelected() {
    document.querySelectorAll(".ah-icon-tile").forEach((b) =>
      b.classList.toggle("selected", b.dataset.icon === current));
  }

  async function choose(id) {
    note("Applying...");
    try {
      const r = await fetch("/api/app-icon", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id }) });
      const j = await r.json();
      if (!r.ok) throw new Error(j.detail || r.status);
      current = id; markSelected();
      try { window.dispatchEvent(new Event("ah-app-icon-changed")); } catch (e) {}
      note(j.applied ? "Changed \u2014 taskbar, title bar, shortcuts and tray updated; the .exe file's own icon updates at the next rebuild."
                     : (j.message || "Saved \u2014 applies at next launch."));
    } catch (err) { note("Could not change the icon: " + (err && err.message || String(err))); }
  }

  async function build() {
    const view = document.getElementById("view-system");
    if (!view || document.getElementById("ah-icon-card")) return;
    let data;
    try { data = await (await fetch("/api/app-icon")).json(); } catch (e) { log("load failed " + e); return; }
    current = data.current || "silk";
    const card = document.createElement("div");
    card.className = "glass card ah-icon-card"; card.id = "ah-icon-card";
    card.innerHTML = '<h2 class="card-title"><span class="title-accent"></span>App icon</h2><div class="ah-icon-grid" id="ah-icon-grid" role="group" aria-label="App icon choices"></div><div class="ah-icon-note" id="ah-icon-note" aria-live="polite"></div>';
    const grid = card.querySelector("#ah-icon-grid");
    (data.icons || []).forEach((ic) => {
      const b = document.createElement("button");
      b.type = "button"; b.className = "ah-icon-tile"; b.dataset.icon = ic.id;
      b.id = "ah-icon-tile-" + ic.id; b.setAttribute("aria-label", "Use the " + ic.name + " icon"); b.setAttribute("data-tip", ic.blurb || ic.name);
      const img = document.createElement("img"); img.src = ic.png_url; img.alt = ic.name; img.loading = "lazy";
      const s = document.createElement("span"); s.textContent = ic.name;
      b.append(img, s); b.addEventListener("click", () => choose(ic.id)); grid.appendChild(b);
    });
    const win = document.createElement("div");
    win.className = "glass card ah-icon-card"; win.id = "ah-window-card";
    win.innerHTML = '<h2 class="card-title"><span class="title-accent"></span>Window</h2><label class="ah-window-row" for="ah-tray-toggle"><input type="checkbox" id="ah-tray-toggle" aria-label="Keep running in the tray when I close the window" data-tip="Closing the window hides the app to the tray instead of quitting"> Keep running in the tray when I close the window</label><div class="ah-icon-note" id="ah-tray-note">Off: closing the window quits the app and stops any pod. On: it hides to the tray; use the tray icon\'s Quit Comfy to stop everything.</div>';
    view.append(card, win);
    markSelected();
    const tg = win.querySelector("#ah-tray-toggle");
    try { tg.checked = !!(await (await fetch("/api/desktop/tray")).json()).enabled; } catch (e) {}
    tg.addEventListener("change", async () => {
      try {
        await fetch("/api/desktop/tray", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ enabled: tg.checked }) });
        win.querySelector("#ah-tray-note").textContent = tg.checked ? "Tray mode ON \u2014 closing the window now hides it to the tray." : "Tray mode OFF \u2014 closing the window quits the app.";
      } catch (err) { tg.checked = !tg.checked; }
    });
  }

  window.ahAppIcon = { open() {
    document.querySelector('.rail-btn[data-view="system"]')?.click();
    build().then(() => document.getElementById("ah-icon-card")?.scrollIntoView({ behavior: "smooth" }));
  } };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", build); else build();
})();

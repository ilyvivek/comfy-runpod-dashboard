---
trigger: glob
globs: "frontend/**"
description: "Frontend UI glassmorphic aesthetic, CSS overlay/flex traps, image loading performance, and JS action traps."
---

# The user interface (frontend/app.js, index.html, style.css)

## Design & Prototype-First Workflow
- **Mandatory interactive prototype loop (2027-01-01):** before changing or refining ANY UI
  in `frontend/`, you MUST:
  1. Read `DESIGN.md` and invoke the `frontend-design` and `ui-ux-pro-max` skills to plan
     layout hierarchy, spacing, typography, and interaction states.
  2. Build a live **interactive UI prototype** using the `generative_ui` skill (HTML
     artifact styled to match `DESIGN.md`'s glassmorphic dark tokens) so the user can click
     through and inspect it. (For brand-new screen explorations, you may also offer a
     Nano Banana `image-generator` visual mockup alongside it.)
  3. Wait for the user's approval or requested changes. If the user asks for changes,
     create a NEW updated interactive UI prototype and repeat until explicitly approved.
  4. Only AFTER the user approves the prototype, implement the actual `frontend/` code.
- Every new element matches `DESIGN.md` and the existing glassmorphic dark look in
  `style.css`: frosted-glass surfaces, 8pt spacing rhythm (20px panel gaps), 60–30–10 color
  budget with `--accent`, uniform `--radius`/`--radius-sm`, max 4 text sizes and 2 weights,
  and no neon gradients, heavy shadows, or raw unstyled HTML controls. A bolted-on look is
  unfinished work.
- "It looks wrong" is a visual bug: capture a screenshot, open the image with `read_file`,
  and describe what you actually see. Switch to the view you photograph and take a close-up;
  an element in an inactive view photographs what is behind it.
- When a user asks to separate generation UI from the chat, move the existing plan,
  generation, and result cards into a side panel and leave everything else as before.

## CSS and layout traps
- An overlay/drawer toggled with `el.hidden` needs a `.thing[hidden] { display: none; }`
  rule AND `el.style.display` set in its show/hide code — a `display:flex/grid/block`
  rule beats the `hidden` attribute and the element keeps blocking clicks.
- On a column flex container, `align-self: flex-start` shrinks the item; use
  `align-self: stretch` + `max-width`. A collapsed flex item needs `min-width: 0`.
- A side panel must never resize the main panel: no `flex-shrink`, position it absolutely
  in the gap, and animate only `transform` + `opacity`. Never resize an unrelated element
  to make room.
- A width that depends on another panel must handle every state (hidden, empty, open) on
  every open/close path and on resize. A two-class selector beats a one-class media-query
  override — repeat the compound selector inside the media query.
- Never hardcode a server fact on screen; fill it from the server.

## Stale screens
- `/` and `/static/*` are served with `Cache-Control: no-cache`, and the app window opens
  `/?build=<exe mtime>` (`desktop_app.py`). Never remove either: without them WebView2
  keeps running an old `index.html`/`app.js` after a rebuild (seen live 2026-12-17).

## Performance traps
- Hidden elements still download their `<img>` tags. Guard renders on visibility, build
  only a window around the current item, and set `loading='lazy'` BEFORE `src`.
- Gallery tiles use small cached thumbnails and paging; the full file is for the viewer
  only. The viewer's instant preview must not be the 360px tile.
- A result image loads eagerly with an `onerror` fallback to the full file.
- Refresh the gallery only when it is on screen.

## Behaviour traps
- A `done` event's reply carries only the last round — never re-render the accumulated
  stream from it.
- Set a banner's flag before the block that reads it.
- Approve All skips any card whose render path returns before `_applyAll` is assigned.
- Every agent action needs a matching `applyAction` case, or it fails silently
  ("Unknown action type").
- A one-statement anchor (for example a lone function call) can match inside another
  function — include a neighbouring line and confirm which function received the edit.
- When an API response shape changes, update every consumer; render errors with
  `err?.message || String(err)`.
- After editing, run `node scripts/verify_frontend_ids.js` when you added or renamed
  element ids.

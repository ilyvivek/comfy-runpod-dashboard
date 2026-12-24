---
trigger: glob
globs: "frontend/**"
description: "Frontend UI glassmorphic aesthetic, CSS overlay/flex traps, image loading performance, and JS action traps."
---

# The user interface (frontend/app.js, index.html, style.css)

## Design
- Every new element matches the existing glassmorphic dark look: frosted-glass surfaces,
  20px panel gaps, the accent palette, border/radius tokens, and typography in `style.css`.
  A bolted-on look is unfinished work.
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

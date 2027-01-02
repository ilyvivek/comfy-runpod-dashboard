# DESIGN.md — Comfy RunPod Dashboard Design System

This file is the persistent visual contract for every UI change in this app. Follow it
strictly on every prototype and every `frontend/` edit so the app stays cohesive, calm,
and restrained.

## 1. Aesthetic & Tech Stack
- **Stack:** Plain HTML, CSS, and vanilla JavaScript in `frontend/` (no Tailwind or React
  in the app itself; interactive prototypes in Antigravity's preview pane may use the
  built-in `generative_ui` template styled to match these exact tokens).
- **Visual identity:** Glassmorphic dark studio — deep obsidian canvas, frosted translucent
  surfaces, crisp hairline borders, generous breathing room, and one calm emerald accent.

## 2. Color Budget (60–30–10)
Always use the existing CSS variables from `frontend/style.css` — never invent one-off hex
colors when a token exists.

- **60% Canvas (deep dark base):**
  - `--bg-0: #07090f` (root canvas)
  - `--bg-1: #0c1018` (elevated base)
- **30% Structure (frosted glass surfaces, borders, text hierarchy):**
  - `--glass: rgba(255, 255, 255, 0.055)` (standard panel)
  - `--glass-strong: rgba(255, 255, 255, 0.09)` (hover / active / elevated card)
  - `--border: rgba(255, 255, 255, 0.10)` (default hairline border)
  - `--border-bright: rgba(255, 255, 255, 0.18)` (focused / hovered border)
  - `--text-0: #eef2f8` (primary text)
  - `--text-1: #9aa5b5` (secondary labels, metadata)
  - `--text-2: #5d6878` (muted hints, uppercase micro-labels)
- **10% Accent & Semantic Status (use sparingly for primary actions & state):**
  - `--accent: #34d399` / `--accent-dim: rgba(52, 211, 153, 0.15)` (primary CTA, active state, healthy)
  - `--danger: #f87171` / `--danger-dim: rgba(248, 113, 113, 0.14)` (destructive / error)
  - `--warn: #fbbf24` (warnings, pending states)

## 3. Spacing, Layout & Radii
- **Strict 8pt spacing rhythm:** use `4px`, `8px`, `12px`, `16px`, `20px`, `24px` (20px
  between major panels; 12–16px inside cards; 8px between closely related controls).
- **Uniform border radii:**
  - `--radius: 18px` for main glass panels and modals.
  - `--radius-sm: 12px` for inner cards, inputs, and buttons.
  - `8px–10px` only for small badges, icon boxes, or compact pills.
- **No layout shift:** side panels and drawers never shrink or push the main view.

## 4. Typography
- **Font family:** `"Segoe UI Variable", "Segoe UI", system-ui, -apple-system, sans-serif`.
- **Restraint:** at most **4 text sizes** per view and **2 weights** (`400` normal, `600`
  semibold).
- **Numbers & live metrics:** always use `font-variant-numeric: tabular-nums` for timers,
  costs, progress percentages, and counters so digits never jitter.

## 5. Interaction & Accessibility
- **Contrast:** maintain >= 4.5:1 contrast for readable text against its surface.
- **Focus & hover:** every interactive control has a clear hover state (`--glass-strong` /
  `--border-bright`) and visible keyboard focus ring.
- **Motion:** smooth, subtle transitions (`150ms–200ms ease`) on hover, open/close, and
  state changes — never jarring 0ms snaps and never bouncy/distracting animations.
- **All states designed:** every new component accounts for empty, loading, active, and
  error states.

## 6. Anti-Patterns (Strictly Forbidden)
- No neon gradients, rainbow borders, or heavy muddy drop shadows.
- No cluttered multi-color accents — stick to `--accent` plus semantic `--warn`/`--danger`.
- No raw unstyled browser `<select>`, `<input>`, or `<button>` controls.
- No floating decorative pill badges or generic emoji-icon grids.
- No bolted-on panels that ignore the existing glassmorphic dark tokens.

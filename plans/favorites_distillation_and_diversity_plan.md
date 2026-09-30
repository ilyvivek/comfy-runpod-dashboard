# Plan — Craft Floor + Rotation Pool: restore physique quality WITHOUT restoring backups

**Approved 2026-09-30 (brainstorm with the user).** Goal: the AI regains the
"expert with a toolkit" knowledge that made pre-Sept-24 physiques look natural
and attractive, while keeping — and actively guaranteeing — design diversity.
NOTHING is restored from backups; the AI earns all knowledge from data that
already lives in the app (favorited images' embedded metadata + the live recipe
library's user-stated notes). The fresh-start test stays intact.

## Evidence recap (why this exists)

- The 15 favorited images prove the pre-Sept-24 quality came from ONE proven
  stack reused consistently: realism_engine_krea2_v3.1 (9/9 favorites, 0.8),
  snofs_krea_v1_nostrip (8/9, 0.8), TeeKaysTittyTime SkiSlopeTiddies (7/9, 0.8),
  SBBT_B_e46 (6/9, 0.8), RealisticSnapshotKrea2 (6/9, 0.8), 8-12 steps CFG 1.
- Session 123 (2026-09-24) hid recipes from the AI entirely; session 125 added
  the per-run shuffle. The AI lost the proven-stack knowledge and drifted to a
  different regime (krea2filterbypass3 + krea2_nud3, wandering strengths).
- Sessions 217/218 (2026-09-30) reset memory and stripped preference notes —
  the AI is now amnesiac about physique taste. The user WANTS the fresh start.

## Design (two layers, never mixed)

1. **CRAFT FLOOR (content-neutral, stored):** anatomy correctness, skin
   realism, lighting competence, no artifacts, coherent proportions, proven
   tool knowledge (which LoRAs do what, proven strength RANGES, settings
   envelope, base-checkpoint knowledge, negative knowledge). Says HOW WELL,
   never WHAT. ESSENTIAL shrinks to craft-only (NSFW + realism + clean skin
   are already the only ESSENTIAL lines in the live post-reset guidelines —
   no demotion edit needed; the old body-shape baseline is already gone).
2. **CONTENT LIKES (never floor — rotation pool):** every known like (thick
   physique, ski-slope chest, a praised concept) is ONE card in the
   [OCCASIONAL] pool. Stored knowledge is the RANGE ("the user enjoys variety
   across body types; these are validated likes; unexplored territory should
   be proposed"), never a default. Pool cards rotate: never consecutive,
   never dominating a batch, shuffled per run like the model lists.
3. **EXPLORATION QUOTA:** a standing share of images must feature at least one
   element from NO pool card (pure invention). The AI states per image whether
   it is a "range point" (inside known likes) or an "exploration shot" (new
   territory). Liked explorations become new pool cards; disliked ones mark a
   boundary. New territory is validated cheaply through the experiment system.
4. **FEEDBACK TAXONOMY:** quality praise (body/shape/skin/lighting execution)
   generalizes into craft-floor guidelines; concept/scene/posing praise lands
   as a pool card ONLY; a single observed like is a POINT, never a default —
   the AI must never write "images should be X" from one like. (No confidence
   tags — user decision 2026-09-30.)

## Implementation

### A. Instruction changes (instruction-first per AGENTS §21)

Files: `backend/assistant.py` (Tier 0), `backend/assistant_knowledge.md`,
synced dist copies (`dist/assistant_guidelines.md` gets the pool mechanics in
its META-GUIDELINES/sections; `dist/assistant_knowledge.md` mirrors knowledge).

1. NEW HARD RULE "TWO KNOWLEDGE LAYERS — CRAFT FLOOR AND CONTENT POOL":
   - The craft floor is content-neutral execution knowledge (anatomy, realism,
     skin, light, proven tools + strength ranges + settings envelope). It
     applies to EVERY image regardless of subject.
   - Content likes are POOL POINTS, never defaults: rotate, never consecutive,
     never dominating, shuffled per run. The stored preference is the RANGE,
     not any single point.
2. NEW HARD RULE "EXPLORATION QUOTA": in every multi-image batch at least one
   image must feature an element from NO pool card; for single images the AI
   alternates deliberately. Each image is labelled in the reply as a "range
   point" or an "exploration shot".
3. NEW HARD RULE "FEEDBACK TAXONOMY": execution praise -> craft guidelines;
   concept/scene/posing praise -> ONE pool card; one like is a point, never a
   default; never convert a single like into an always-applied rule.
4. NEW HARD RULE "RECIPES ARE KNOWLEDGE, NEVER TEMPLATES" + the scoped fetch
   rules: recipes_search / recipe_get may be fetched ONLY when (a) the user
   explicitly asks to replicate or riff on a saved image, (b) the request is
   body-type / physique-focused design (learn the proven stacks), or (c) the
   user asks to learn from favorites. Even then: take model stacks, strengths,
   settings and the user's own notes — NEVER copy a recipe's prompt, scene,
   composition or seed; the design is always built fresh from the request.
5. NEW "LEARN FROM FAVORITES" procedure: when the user asks, fetch
   favorites_recipes, distill ONLY tool knowledge (recurring models, strength
   clusters, settings envelope, recurring physique qualities), propose the
   resulting model-knowledge notes + craft-guideline lines via the normal
   approval cards, and DISCARD all scene/concept/prompt content. Favorites'
   designs are never injected into generation conversations.
6. Knowledge file mirrors all of the above (no examples anywhere — AGENTS rule).

### B. Plumbing (pure data access, no behavioral guards)

File: `backend/context_fetchers.py` (+ catalog + request-type map entries;
`backend/assistant.py` only if a map line needs it).

1. NEW fetcher `favorites_recipes` — reads `dist/gallery_favorites.json`,
   locates each favorited PNG under `dist/outputs/*/`, extracts the embedded
   PNG text-chunk metadata (reuse the chunk-reading approach proven in the
   temp favorites script), and renders a TOOL-KNOWLEDGE-ONLY view per image:
   date, base model, every LoRA with strength, steps/cfg/sampler/scheduler,
   seed. Prompts/negative prompts are STRIPPED (the AI must not see favorite
   designs — that is the anti-bias guarantee). Missing files are reported.
2. NEW fetcher `recipes_search` (query = recipe name fragment) and
   `recipe_get` (id or name) — render the recipe's name, model stack with
   strengths, settings, custom nodes, and the user's personal_notes
   (user-stated model purposes). The prompt / negative prompt / seed / source
   image fields are STRIPPED — knowledge without a design to anchor on.
3. Request-type map additions:
   - "learn from my favorites / what do my favorites have in common" ->
     favorites_recipes + guidelines_toc + models_library.
   - "create a body type / physique-focused design" -> existing sections PLUS
     recipes_search (physique recipes) under the knowledge-never-template rule.
   - "replicate / riff on a saved image or recipe" -> recipe_get.
4. Catalog lines for the three new fetchers with repeatability tags.

### C. Data

- NO restoration from any backup (user mandate — fresh-start test).
- The [OCCASIONAL] pool starts EMPTY and fills from user feedback + the
  learn-from-favorites distillation (via normal approval cards).
- Model knowledge cards are built the same way (edit_model_notes approvals).

### D. Verification + release

1. Update `scripts/verify_built_exe.py` markers for the new rule texts +
   fetcher names.
2. Rebuild the exe ONCE at the end (`scripts\build_exe.bat`); verify ALL
   MARKERS IN BUNDLE.
3. Commit + push (restore --staged Mods_to_make.md first).
4. Update HANDOFF.md; suggest a harness run (§22) — `ai_agent_generate`
   (spends money) plus a FREE chat case asking "what do my favorites have in
   common?" to exercise favorites_recipes.

## User test (after build)

- Ask the AI "learn from my favorites" -> it fetches favorites_recipes and
  proposes model-knowledge/guideline cards (tool knowledge only).
- Ask "create an image" -> the plan carries a proven-stack-aware model choice;
  the reply labels the image as a range point or an exploration shot.
- Generate a few images -> physique quality should recover while concepts,
  body types and styles keep varying.
# Plan — De-bias AI model selection: full recipe removal from the AI's view

Written 2026-09-24 (architect mode). User decision: **the AI must NEVER see recipes
grouped together.** The only thing that tells the AI how to select models is the
MODEL KNOWLEDGE (purpose, base, triggers, strengths/weaknesses, works_with /
conflicts_with) that the app gathers from online lookups. The local app UI keeps
recipes grouped for the user's own tracking — only the AI's snapshot changes.

## Diagnosis recap (evidence in dist/dashboard.log, 2026-09-23)

- ~20 generations used effectively 8-9 of ~64 library models (the same
  Krea-2 turbo/raw base + qwen3vl + qwen_vae + RealisticSnapshot + realism_engine +
  TeeKays + SBBT + snofs stack) in nearly every run.
- Bias sources: (1) per-recipe model GROUPING in the snapshot re-bundles the same
  stack recipe after recipe; (2) recipe notes carry "proven stack" language that
  contradicts the NO-COMBINATION-IS-PROVEN rule; (3) models with `purpose: UNKNOWN`
  lose every comparison by default; (4) guidelines name specific LoRAs (kept —
  user-seeded taste, out of scope here).

## Changes

### 1. backend/recipe_library.py — catalog_for_assistant()
- STOP returning per-recipe model lists to the AI: the `recipes` list in the
  catalog loses its `models` field (and `missing_links`), keeping only
  id/name/prompt/negative_prompt/personal_notes/settings/custom_nodes.
  NOTE: `get_recipe_full()` (backend use, use_recipe action) is UNCHANGED —
  the app still knows the recipe→model mapping; only the AI's view loses it.
- `_build_building_blocks()` stays as-is (it already produces the flat,
  de-grouped per-model list with URLs + knowledge fields).

### 2. backend/assistant.py — _build_state_snapshot()
- DELETE the per-recipe rendering loop (the `• <recipe name>` blocks with
  `models:` / `settings:` / `prompt:` / `PERSONAL NOTES:` lines) — the whole
  RECIPE LIBRARY recipe enumeration goes away from the snapshot.
- Replace with a single line: recipe count + "recipes are the user's private
  tracking data and are NOT shown to you; model selection comes ONLY from the
  MODEL LIBRARY (BUILDING BLOCKS) section below."
- Keep the blacklist filter + dead-URL labels on the BUILDING BLOCKS (they
  already live there).
- Update the RECIPE LIBRARY intro lines (1846-1854): remove "recipes are
  context" wording; the section now only says recipes exist and are hidden.
- `use_recipe` action doc: keep (user may still explicitly ask to reproduce a
  saved recipe by name; the app resolves it server-side without the AI needing
  the model list). Add one line: recipe contents are not shown; if the user
  asks to reproduce one, use use_recipe with the id the user names.

### 3. backend/assistant.py — prompt text (MODEL-SELECTION RATIONALE section)
- Reword "NO COMBINATION IS PROVEN" to also say: recipe history is not visible
  to you and must never be guessed; justify every pick ONLY by the model's
  knowledge fields (purpose / base / triggers / strengths / weaknesses /
  works_with / conflicts_with) and what the model DOES for THIS prompt.
- Add: "A model with purpose UNKNOWN is a legitimate candidate — if its
  knowledge is unknown and it plausibly fits, you may pick it AND say so, or
  research it first (model_info / web search) — never skip it merely because
  its purpose is unknown."

### 4. backend/assistant_guidelines.md (+ dist copy sync)
- Remove/replace the recipe-reading rules that reference per-recipe model
  bundles: "READ each recipe's PERSONAL NOTES ... weigh which models/settings
  to pull" (lines ~330-344) and "Each recipe keeps one image's elements linked"
  (~326) — replace with: model selection is driven ONLY by the model knowledge
  records (from online lookups) + the user's request; recipes are not visible.
- REMOVE the guidelines that steer MODEL SELECTION (user decision 2026-09-24):
  the [OCCASIONAL] "Ski-slope chest shape (TeeKaysTittyTime LoRA)" item and any
  other guideline that names a specific model/LoRA or tells the AI which
  model/LoRA to reach for. Guidelines keep their role for PROMPT/scene taste
  (lighting, framing, skin look as prompt words) — but they must never name a
  model file or push a specific product.
- DO NOT touch model knowledge: the library's per-model records (purpose, base,
  triggers, strengths/weaknesses, works_with/conflicts_with, recommended
  strength) are UNCHANGED — that is the data the AI is supposed to select from.
  The distinction: guidelines = the user's taste preferences (prompt-level);
  model knowledge = verified facts about each model file (selection data).
- Add one guideline line stating the policy: "Model/LoRA selection is driven
  ONLY by the model knowledge records + the user's request. Guidelines never
  name specific model files."

### 5. backend/assistant_knowledge.md (+ dist copy sync)
- Update the RECIPE LIBRARY / snapshot description sections: the AI no longer
  sees recipes; the MODEL LIBRARY (building blocks) is the only selection
  source; model knowledge comes from online lookups recorded via
  edit_model_notes (user-approved).
- Update the "READ each recipe's personal_notes" guidance (line ~1736) the same
  way as the guidelines file.

### 6. scripts/verify_built_exe.py
- Add markers: the new snapshot line ("NOT shown to you" / "MODEL LIBRARY"),
  the new rationale rule text, and the guidelines replacement text. Remove
  markers that pointed at deleted text (the per-recipe rendering strings).

### 7. Rebuild + verify + commit
- Run scripts\build_exe.bat ONCE at the end (all edits first), verify ALL
  markers, commit + push.

## Not changed
- The local app UI (recipes stay grouped for the user's tracking).
- use_recipe action, get_recipe_full, recipe_library.json data files.
- Stall thresholds, blacklist behavior, money read-only rules.

## Test (user, in the app)
- Ask the AI: "What recipes do you see?" → Expected: it says recipes are not
  shown / it only sees the model library. Failure: it lists recipe names with
  their model bundles.
- Ask: "Pick a LoRA for a cinematic night portrait" → Expected: the rationale
  cites model knowledge fields, not "proven stack" or recipe context. Failure:
  it justifies by past success or names a recipe bundle.
- Generate an image → Expected: plan still completes (add_model URLs come from
  the building blocks). Failure: add_model errors about missing URLs.

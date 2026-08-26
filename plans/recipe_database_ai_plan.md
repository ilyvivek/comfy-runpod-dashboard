# Plan — Recipe Database as the ONLY AI Model/Settings Source + Recipe Editing

## Goal

Make the user's recipe library the **single source of truth** for the AI agent's
model, LoRA, and settings decisions. The AI must pull **exclusively** from the
library (never browse Civitai/HuggingFace for model selection). It analyzes the
user's prompt, synthesizes a prompt, then searches the library for the best
combination of elements — pulling specific models/LoRAs/settings from different
recipes as it sees fit. Each recipe is a storage format that keeps an image's
elements linked together so the AI can see the **context** each element was used
in. GPU selection is NOT restricted to the library.

Also: add a recipe **detail/edit** panel so the user can fill in missing
download links (currently impossible), and switch the workflow source to the
library (AI-created + recipe-extracted workflows only).

## Design decisions (confirmed with user)

1. **AI 3-combo flow**: the AI proposes THREE distinct combinations pulled ONLY
   from the recipe library (like the current 3-combo flow, but library-sourced),
   and the user picks one. Replaces `browse_models` for model selection.
2. **Recipe detail/edit**: a clickable recipe row opens a panel to view/edit
   prompt, negative prompt, models (with their download links), settings, and
   workflow; save fills missing links.
3. **Workflow dropdown**: lists library workflows (AI-created + recipe-extracted)
   with a name + context description. The two template files are deleted.
4. **Civitai/HF APIs**: no longer used for AI model selection. Kept ONLY for
   server-side resolution of a pasted Civitai link when filling a recipe's
   missing download URL.

## Key facts (verified)

- `update_recipe()` exists in [`backend/recipe_library.py`](backend/recipe_library.py:821) but has **NO HTTP endpoint** — this is the gap for editing recipes.
- `get_recipe_full()` exists ([`backend/recipe_library.py`](backend/recipe_library.py:654)) and returns the workflow graph — usable for the edit panel.
- `build_workflow()` ([`backend/recipe_library.py`](backend/recipe_library.py:681)) already builds a fresh text2img graph from scratch.
- `save_ai_workflow()` ([`backend/recipe_library.py`](backend/recipe_library.py:777)) already saves AI workflows with a `context` field, deduped by graph hash.
- The Generation dropdown currently lists `workflows/*.json` files via `GET /api/workflows` ([`backend/main.py`](backend/main.py:267)); `generate()` loads a template file when no `recipe_id` is set ([`backend/main.py`](backend/main.py:352)).
- The frontend `browse_models` action builds 3 combination cards from live API results ([`frontend/app.js`](frontend/app.js:1798)); this must be re-sourced to the library.
- The false-timeout bug is already fixed in source ([`backend/runpod_manager.py`](backend/runpod_manager.py:1080) — missing `return True`); the exe just needs a rebuild.

## Workflow model (for the user's question)

A workflow's **structure** (sampler, text-encode, latent, decode nodes) is a
generic skeleton reusable with any models. The **values** inside it (which
`ckpt_name`, which `lora_name`) are specific to the models used. So the AI can
combine a workflow skeleton with any models from the library, or build a fresh
workflow from scratch each time — informed by the context of existing library
workflows.

## Implementation steps

### Backend

1. **Recipe edit endpoint** — add `POST /api/recipes/{id}/update` in
   [`backend/main.py`](backend/main.py) wiring the existing `update_recipe()`.
   Accepts name/prompt/negative_prompt/settings/models (with URLs) and returns
   the updated `missing_links`.

2. **Recipe detail endpoint** — add `GET /api/recipes/{id}` returning the full
   recipe (via `get_recipe_full()`) plus resolved custom-node URLs (reuse the
   augmentation logic from `GET /api/recipes`).

3. **propose_combos action** — add a backend endpoint (e.g.
   `POST /api/recipes/combos`) that takes the user's prompt/requirements and
   builds THREE distinct combinations sourced ONLY from the library: each combo
   = checkpoint + LoRAs + sampler + steps + CFG, chosen by matching the prompt's
   needs against each recipe's context (models, settings, prompt style). No
   Civitai/HF browse. Returns the 3 combos with their model filenames/URLs.

4. **Workflow source switch** — change `GET /api/workflows` to list library
   workflows (AI-created + recipe-extracted) instead of `workflows/*.json`.
   Change `generate()` so the default (no `recipe_id`) path loads a library
   workflow by id rather than a template file. Keep `recipe_id` path working.

5. **Delete template files** — remove `workflows/sd15_text2img.json` and
   `workflows/sdxl_text2img.json`; remove the `workflows/` template path from
   `generate()`.

6. **AI workflow composer** — enhance `build_workflow()` to be informed by
   existing library workflows + their `context` (the AI studies them to decide
   structure). Ensure `save_ai_workflow()` is called after every AI-composed
   generation with a context description so it can be reused.

7. **Remove AI model-browsing** — remove `browse_models`/`search_civitai` from
   the assistant's model-selection flow. Keep Civitai/HF resolution code for
   recipe link-fill only.

8. **Assistant snapshot + actions** — in [`backend/assistant.py`](backend/assistant.py):
   - Inject the recipe library as the ONLY model/settings source in the state
     snapshot (already partially there; strengthen the wording to "ONLY source").
   - Add `propose_combos` and `use_recipe` actions to `ACTION_INSTRUCTIONS`.
   - Remove the "browse Civitai" guidance from the model-selection rules.

### Frontend

9. **Recipe detail/edit panel** — make each recipe row clickable to open a panel
   (reuse the import-modal styling) showing prompt, negative, models+links
   (editable), settings, workflow. Save via the new update endpoint. This is how
   the user fills missing links.

10. **Workflow dropdown** — list library workflows (name + context) instead of
    template filenames.

11. **propose_combos cards** — render 3 pickable combination cards sourced from
    the library (reuse the existing combination-card rendering), replacing
    `browse_models` for model selection.

12. **Remove browse_models UI path** for model selection.

### Docs & build

13. Update [`backend/assistant_knowledge.md`](backend/assistant_knowledge.md),
    [`backend/assistant_guidelines.md`](backend/assistant_guidelines.md),
    [`plans/plan.md`](plans/plan.md), and [`HANDOFF.md`](HANDOFF.md).

14. Rebuild the exe via `scripts/build_exe.bat` (includes the false-timeout fix).

## Verification

- Import a recipe, open its detail panel, fill the missing download links, save.
- Run the AI 3-combo flow: confirm the 3 combos come ONLY from the library.
- Generate an image; confirm the workflow is AI-built (or library) and saved with context.
- Confirm the false "ComfyUI did not come online in time" no longer appears.
- Terminate the pod; confirm $0 idle cost.
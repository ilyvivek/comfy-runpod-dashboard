# Character Creation + Body Types — Design Plan (Mods_to_make.md line 11)

Status: DESIGN ONLY — no code yet. Written for user review (2026-09-27, rev 3).

Two related features:

- **Characters** — a locked person (same face + body every time).
- **Body Types** — a general physique that stays constant while the PERSON varies
  (a different person each image, same body).

Plus a **Characters** rail button, a name generator (AI-assisted), the AI agent
design, and the AI fetch design.

---

## 1. What the user asked

- How Civitai characters work; how to create one.
- A feature to create a character and refine it over time with experiments.
- Characters created in the app, not in Roo.
- A **Characters** button in the left column that stores all characters and lets
  the user create new ones.
- Support BOTH a character LoRA and a locked prompt+stack+seed bundle.
- Lock a fixed seed per character.
- The AI must be able to SEE stored reference images.
- Name characters, with a randomize-name feature based on gender.
- A token-efficient fetch for the full character list + a specific-character
  fetch; brainstorm anything else useful.
- A SEPARATE body type / physique feature with variability for novelty.
- Design the AI agent + instructions so it knows how to CREATE characters and
  EDIT existing characters from feedback.
- Explain how characters are stored and how they reach the pod.
- Use the AI itself to give a random name; support multiple attributes (race,
  skin tone, build, hair color, eye color, etc.); the name must match the
  attributes; the request must be as compact as possible (not the whole system
  prompt).
- Keep a custom-name option.
- Per-attribute ranges: yes. Shared physique: yes. Drift check: include.

---

## 2. How Civitai "characters" actually work (plain English)

There is no single "character" object on Civitai. It is one of two things:

1. **A character LoRA** — a small add-on model trained on one specific person.
   Loading it makes the base model draw that same person every time. Strongest
   consistency; requires training or finding a LoRA.
2. **A saved prompt + resource bundle** — a fixed block of appearance words plus
   a fixed set of models/LoRAs/settings and a fixed seed. Consistent-ish, but the
   base model still re-rolls the person unless the seed and the whole stack are
   held identical.

**Key fact:** true "same person every time" needs either a character LoRA or a
locked seed + locked stack. A prompt alone drifts.

---

## 3. Why the current experiment approach has not worked for physique

The experiment feature is built for **A/B comparison**, not for holding a person
constant across many scenes. Three drift sources: the seed is not held across
runs; the prompt is re-designed from scratch every run (DIVERGE-THEN-SEASON); the
model/LoRA stack is re-chosen every run. Experiments tell you *which* wording is
best, but they do not *reproduce* a person.

---

## 4. Proposed design

### 4.1 Character data model (a locked person)

Stored as JSON next to the exe (via `backend/data_paths.data_file`):

- `id` — short slug (e.g. `char_ava`).
- `name` — user-facing name (custom or AI-generated; unique).
- `attributes` — a STRUCTURED set of appearance attributes, each a fixed value:
  `gender`, `race`, `skin_tone`, `build`, `hair_color`, `hair_style`,
  `eye_color`, `age`, `height`, plus any custom attributes. This is what the
  name generator and the AI read.
- `appearance` — the LOCKED appearance block (the prose the prompt uses, derived
  from `attributes`).
- `prompt_template` — the appearance block plus a `{scene}` placeholder.
- `negative_prompt` — the character's standing negative.
- `models` — an OPTIONAL preferred model set (diffusion + text encoder + VAE)
  with URLs. NOT a lock — the AI may pick different models for the scene.
- `loras` — an OPTIONAL preferred LoRA list with strengths (may include a
  character LoRA). NOT a lock — the AI keeps creative freedom.
- `settings` — OPTIONAL preferred steps / cfg / sampler / scheduler. NOT a lock.
- `seed` — the LOCKED seed (the single biggest consistency lever).
- `reference_images` — filenames of the character's reference images.
- `notes` — free text (feeds refinement).
- `version` — an incrementing number + a short history (so a refinement can be
  reverted).

### 4.2 Body Type data model (a locked physique, a FREE person) — SEPARATE feature

The inverse of a character: the BODY stays constant, the PERSON varies.

- `id`, `name`, `gender`.
- `attributes` — the LOCKED physique attributes (hips, waist, thighs, glutes,
  breast size/shape, areolae, muscle tone, skin texture).
- `ranges` — per-attribute ranges for novelty (e.g. breast size 3-5, height
  5'4"-5'8", age 24-30). The app/AI samples within the range each generation.
- `free_attributes` — the attributes that MUST vary every generation (face, hair,
  eye color, exact skin tone, seed) — this is what makes each image a different
  person.
- `negative_prompt`, `notes`.

**Is this possible?** Yes. Apply the locked `physique`, let `free_attributes`
vary, sample within `ranges`, and use a FRESH seed each time. The body descriptor
dominates the physique; the free attributes + fresh seed produce a new person.

**Character vs Body Type:**

| | Character | Body Type |
|---|---|---|
| Face / person | LOCKED (same person) | FREE (new person each image) |
| Physique | LOCKED | LOCKED (with optional ranges) |
| Seed | LOCKED | FRESH each generation |
| Use case | same woman, many scenes | my preferred body, many different women |

**Shared physique (user decision):** a character MAY reference a body type
(`body_type_id`), so the physique is shared and the face is the character's.

### 4.3 Storage + how characters reach the pod (user question)

**Characters are stored LOCALLY on the PC — they are NEVER sent to the pod.**

- `characters.json` / `body_types.json` live next to the exe (gitignored, like
  `recipe_library.json`).
- Reference images live in `outputs/YYYY-MM-DD/` (the normal gallery).

**How they reach ComfyUI:** they don't need to. A character is just:
- a **prompt template** (text) — the app builds the prompt from it at generation
  time;
- a **model/LoRA stack** — these are normal models in the recipe library; they
  download to the pod exactly like any other model (bootstrap at launch, or
  live-download if the pod is already running);
- a **seed** — a number in the generation params;
- **reference images** — stay on the PC (UI + vision only).

So the pod never knows a "character" exists — it receives a prompt + a model set,
exactly as today. No new pod-side storage is needed.

### 4.4 UI — the Characters rail button + view

- Add a 5th rail button `#rail-characters` (person glyph) to
  [`frontend/index.html`](frontend/index.html).
- New view `#view-characters` (glassmorphic, matching the other views):
  - A grid of saved characters (thumbnail = first reference image, name, gender,
    one-line physique summary).
  - A **Create new character** button.
  - A **Body Types** tab/section in the same view.
  - Clicking a character opens its detail (attributes, appearance, stack, seed,
    reference images, notes) with **Edit**, **Generate with this character**,
    **Refine**, **Duplicate**, **Export**.

### 4.5 Create flow (in the app)

1. User clicks **Create new character**.
2. The user fills the attributes (gender, race, skin tone, build, hair color, eye
   color, age, height, ...) — or asks the AI to propose them.
3. The name field: type a custom name, or click **Randomize name** (AI-assisted,
   see 4.13).
4. The app builds the definition: appearance block, model/LoRA stack, settings,
   and a seed.
5. The app generates a first reference image (one pod session) and saves it.
6. The user rates it; the definition is saved.

### 4.6 Apply flow (consistency)

When the user says "generate [character name] doing X", the AI:
- loads the character's locked appearance block and seed;
- fills only the `{scene}` placeholder with the new scene;
- keeps the appearance + seed identical, but is FREE to choose the model/LoRA
  stack and settings for the scene (creative freedom — the person stays
  consistent from the appearance + seed alone; verified live 2026-09-27: the
  same character stayed the same person across 3 fresh app instances even
  though the LoRA stack differed each time).

For a body type: apply the locked `physique`, sample within `ranges`, let the
free attributes vary, use a FRESH seed.

### 4.7 Refine flow (experiments)

- The **Refine** action starts an experiment varying ONE attribute while holding
  the seed and the rest of the stack constant.
- The user rates the variants; the winning value is written back into the
  definition (with approval, via the edit-card pattern).
- Over time the character converges on the user's target physique.

### 4.8 Naming + random name generator

- Every character/body type has a `name` + `gender`.
- A **Randomize name** button (AI-assisted, see 4.13) picks a name matching the
  attributes.
- A custom name can always be typed.
- Names are UNIQUE per collection; the app warns on a duplicate and suggests a
  variant.

### 4.9 AI access — the fetch design

- **`characters`** (list) — ONE line per character, token-efficient:
  `id · name · gender · <short physique summary> · lora:yes/no · refs:N`.
- **`character_get`** (one) — the FULL definition of one character.
- **`body_types`** (list) — one line per body type.
- **`body_type_get`** (one) — the full body-type definition.
- **`characters_and_body_types`** (combined) — both lists in one fetch, for the
  create-image request-type map.

Additional useful mechanisms:
- **Name resolution in chat** — the app resolves a character/body-type NAME typed
  in chat (like the image-ID resolution) and appends that definition.
- **`character_reference_images`** — returns the reference image filenames so the
  app can attach them (vision) for a drift check.
- **An "active character" snapshot line** — states whether a character/body type
  is currently selected in the UI.

### 4.10 AI agent design — creating + editing characters (user request)

The AI agent (in the app) must be able to CREATE and EDIT characters and body
types, and refine them from feedback.

**New actions (approval-required, like edits — they are permanent changes):**
- `create_character` — propose a full character definition (attributes,
  appearance, stack, settings, seed).
- `edit_character` — propose a targeted change to an existing character.
- `create_body_type` / `edit_body_type` — the same for body types.

**Creating:** the AI proposes the definition using the recipe library's model
knowledge (it picks the stack the same way it does for a normal generation), and
the user approves the card.

**Editing from feedback:** when the user gives feedback on a generated character
image ("make the breasts smaller", "her hair should be darker"), the AI proposes
a targeted edit to the definition — an attribute value, the appearance wording,
or a LoRA strength — as a red/green edit card.

**Other things to consider (blind spots):**
- The AI must NEVER re-design a locked character's appearance when applying it —
  DIVERGE-THEN-SEASON applies to the SCENE only.
- The AI must confirm which character/body type it applied.
- The AI must never invent a character/body type that is not in the library.
- The AI must know the difference: a character locks the person; a body type
  locks only the physique.
- The AI can propose a character FROM a description or FROM an image the user
  attaches (vision).
- A character edit must bump `version` so it can be reverted.
- The AI must not silently change the seed (that would break consistency).

### 4.11 AI instruction changes

- A new "CHARACTERS & BODY TYPES" section in the Tier 0 prompt + knowledge:
  - Applying a character = lock appearance + stack + seed, vary ONLY the scene.
  - Applying a body type = lock the physique, sample within ranges, free
    attributes vary, FRESH seed.
  - How to create/edit a character or body type (the actions above).
- The AI must confirm which character/body type it applied.

### 4.12 AI-generated name (compact request) — user request

- New endpoint `POST /api/characters/suggest-name` with the attributes (gender,
  race, skin tone, build, hair color, eye color, ...).
- The backend sends a TINY prompt to the model — NOT the full system prompt. A
  few tokens only, e.g. a one-line instruction to return ONE realistic first name
  matching the given attributes, name only.
- Returns the name; the user can accept it or type a custom name.
- This keeps the cost negligible (a name is a few output tokens).

### 4.13 Using existing physique LoRAs (user question)

**Yes — and this is the most reliable way to lock a physique.** Civitai is full
of physique-controlling LoRAs (ski-slope breast shape, breast-size slider, ass
slider, areola slider, muscle/abs, wetness/skin, etc.), and the app ALREADY
selects LoRAs from the recipe library with documented strength ranges. So a
character or body type can store a **physique LoRA stack** in addition to the
prose descriptor:

- `physique_loras` — a list of `{filename, strength}` (e.g. SkiSlope @ 1.0,
  breast_size_v2 @ +3, ass_krea2 @ 0.8). These are locked for a character.
- For a BODY TYPE, a physique LoRA's strength can itself be a RANGE (e.g.
  breast_size_v2 from +2 to +5, sampled per image for novelty) while the SHAPE
  LoRAs (ski-slope) stay fixed — so the body TYPE is constant but the instance
  varies.
- `character_lora` (optional) — a trained character LoRA that locks the FACE.

**Why this is better than prose alone:** a physique LoRA is trained to control
exactly its attribute, so it locks that attribute far more reliably than words.
Prose + LoRA together is the strongest, most reproducible physique.

**How the AI builds it:** the AI already reads each LoRA's knowledge record
(purpose, documented strength range, base compatibility) and picks LoRAs for a
normal generation. For a character/body type it does the same, then STORES the
chosen stack in the definition. The recipe library's LoRA knowledge records make
this grounded, not guessed.

**Blind spots:**
- **Base compatibility** — a physique LoRA must match the base model family
  (Krea-2 LoRAs need a Krea-2 base; SDXL LoRAs need an SDXL base). The app must
  check the base family, the same way it does at generation time.
- **Conflicting LoRAs** — some LoRAs fight each other (the app already has
  combination-test experiments); a character's locked stack should be tested once
  and its verdict stored in `notes`.
- **LoRA availability** — a stored LoRA URL must be verified/auto-repaired like
  any other model, so a dead URL never breaks a character.
- **Strength drift** — for a body type, only the ranged attributes' strengths
  vary; shape LoRAs stay fixed, or the type stops reading as one body.

---

## 5. Additional ideas / enhancements / blind spots / QoL

- **Drift check (vision):** after generating with a character, attach the
  reference image + the new image and ask the AI whether the person matches.
- **Character version history + revert.**
- **Duplicate / Export / Import** a character as JSON.
- **Lock badge:** a "🔒 Character: Ava" badge when a character is applied.
- **Character ↔ body type link** (shared physique).
- **Reference image management:** add/remove from the gallery; mark a primary.
- **Name collision handling:** unique names + a suggested variant.
- **Delete safety:** warn if a character is referenced by an experiment or a
  queued job.
- **Seed visibility:** show the locked seed in the UI.
- **Blind spot — LoRA availability:** verify the character LoRA URL like any
  other model (auto-repair).
- **Blind spot — token cost:** list fetchers stay one-line-per-item.
- **Blind spot — the AI re-designing the character:** explicitly forbidden.
- **QoL — "Generate with this character" button** pre-fills the chat.
- **QoL — a character gallery** of all images generated with that character.

---

## 6. Open questions for the user

1. **Attribute set:** is the proposed set (gender, race, skin tone, build, hair
   color, hair style, eye color, age, height) enough, or do you want more?
2. **Name list vs AI:** you chose AI-generated names — should the built-in list
   remain as a fallback when the AI is unavailable?
3. **Drift check trigger:** automatic after every character generation, or only
   on demand?
4. **Scope:** Phase 1 (storage + UI + create) → Phase 2 (apply) → Phase 3
   (refine) — confirmed?

---

## 7. Phased implementation

- **Phase 1 — storage + UI shell:** `backend/characters.py`,
  `backend/body_types.py`, the JSON files, the Characters rail button + view,
  create/edit/delete/duplicate, the AI name generator, the attribute form.
- **Phase 2 — apply:** the AI applies a character / body type; the fetchers; the
  instruction section; name resolution in chat.
- **Phase 3 — refine:** the Refine experiment flow + write-back + version
  history + the drift check.

---

## 8. Recommendation

Both features are possible and solve two different problems: **Characters** give
"the same person in many scenes"; **Body Types** give "my preferred body, many
different people". The experiment feature alone cannot do either. Characters are
stored locally and never need to reach the pod — the pod only ever receives a
prompt + a model set, exactly as today.

# Reference-Image & Identity Plan — "Mimic aspects of an image"

**Status:** DESIGN ONLY (nothing implemented yet). Written 2026-10-02.
**Source request:** [`Mods_to_make.md:3`](../Mods_to_make.md) (the first `Now:` item).
**Related later item:** [`Mods_to_make.md:85`](../Mods_to_make.md) (train the AI agent from image input).

---

## 1. The goal (in the user's words)

The user wants to feed pictures into the generator and have it copy aspects of them:

- The **same face** from a previous image.
- The **same body type / body parts** (breasts, glutes, penis).
- Concrete use: realistic images of a girl having sex with the user (his face + his penis); images of other people (pornstars, people he knows).
- **Recreate an entire person** with the AI — face, body, body parts, everything — through a UI that is as **simple and intuitive as possible**.
- **Build as much as possible now**, so it can expand later.
- Feed into the existing **Characters** (locked person) and **Body Types** (locked physique) features for consistency and reliability.

---

## 2. Corrected architecture fact (IMPORTANT — read first)

**Krea-2 is NOT a Flux model.** This was verified from the app's own data, not from memory:

- The Krea-2 model's own author description in [`dist/recipe_library.json`](../dist/recipe_library.json) states:
  > "Model Name: Krea 2 … Model Type: Text-to-image diffusion model … **Architecture: Diffusion Transformer with 12 billion parameters** … Model Developer: Krea.ai, Inc."
- It pairs with a **Qwen3-VL** text encoder and a **Qwen-Image** VAE (see the `text_encoders` / `vae` records in the same file).

So Krea-2 is its own **12-billion-parameter diffusion transformer (DiT)** — a different architecture from Flux.

**Why this matters:** the tools that copy things from a reference image are **architecture-specific**. A Flux tool will not run on Krea-2, and an SDXL tool will not either. Every tool below must be checked against Krea-2 before it is used.

---

## 3. The toolbox, split by architecture compatibility

### Bucket A — architecture-independent (work with Krea-2 today)

| Tool | What it copies | How it works |
|---|---|---|
| **img2img** | Overall look, colors, composition | Load the picture, encode it to a latent, run the sampler at a partial `denoise` |
| **Face swap (ReActor)** | The **face** | A post-process on the finished image — swaps a reference face onto it; does not care which model made the image |
| **LoRA training** | The **whole person / body** | Train a small add-on model from the user's photos; the result plugs into the existing pipeline |

### Bucket B — need a matching model for the architecture (MUST VERIFY Krea-2 support)

| Tool | What it copies | Status |
|---|---|---|
| **ControlNet** | Pose, body outline, framing, depth | Needs a **Krea-2** ControlNet — VERIFY it exists |
| **IPAdapter / InstantID / PuLID** | Face identity, style | Need **Krea-2** versions — VERIFY (likely SDXL-only today) |
| **Flux Redux** | Style + subject | Flux-only — **not usable** on Krea-2 |

### Fallback route (if no Krea-2 ControlNet/IPAdapter exists)

The library already holds **SDXL checkpoints** (e.g. `epicrealismXL_*`, `juggernautXL_*`, `lustifyNSFWCheckpoint_*`, `uberRealisticPornMerge_*`). SDXL has the full reference-image ecosystem (ControlNet, IPAdapter FaceID, InstantID, ReActor). So a **"reference-image mode on an SDXL base"** is a viable fallback for the tools that Krea-2 cannot run.

---

## 4. Goal → technique mapping

| The user wants | Best technique | Notes |
|---|---|---|
| Same face, quick | **ReActor face swap** | No training; swap onto any output |
| Same face, best quality | **Trained LoRA per person** | Slots into `Characters.character_lora` |
| Same body / body parts | **Trained LoRA + physique LoRAs** | Body Types already lock physique |
| Same pose / framing | **ControlNet** (if Krea-2 support) | Else img2img |
| Same overall look | **img2img** | Universal |
| A specific penis | **Trained LoRA** (best) or img2img close-up | |
| A whole new person | **Person Builder** (see §11) | Face + body + parts in one flow |

---

## 5. Staged plan

### Stage 0 — shared foundation (needed by every stage)

1. **Pod image upload.** Add `ComfyClient.upload_image()` using ComfyUI's built-in `/upload/image` endpoint (multipart). The reference picture lands in the pod's input folder and is referenced by a `LoadImage` node. (The app currently has NO image-upload-to-pod path — it only downloads models.)
2. **Local reference-image store.** Save user-uploaded reference pictures in a new `reference_images/` folder in the data store so they persist and can be reused across sessions.
3. **Workflow builder extension.** Extend [`build_workflow_from_models()`](../backend/recipe_library.py:1440) to accept an optional reference-image block and emit the right nodes. (Today it is pure text-to-image: `UNETLoader`/`CheckpointLoaderSimple` → `CLIPLoader` → `VAELoader` → LoRA chain → `EmptyLatentImage` → `CLIPTextEncode` ×2 → `KSampler` → `VAEDecode` → `SaveImage`.)
4. **UI.** A reference-image picker in the generation panel (choose from the gallery, or upload from disk) + a **"what to mimic"** selector + a **strength** control. The existing downscale-to-data-URL helper in [`frontend/app.js`](../frontend/app.js) can be reused for previews.
5. **AI instructions + fetchers.** Teach the agent the new capability (see §6).

### Stage 1 — img2img (universal, no new models)

- **Nodes:** `LoadImage` → `VAEEncode` → `KSampler` (with `latent_image` = the encoded picture, `denoise` = strength).
- **UI:** "Start from a picture" + a denoise slider.
- **Delivers:** re-draw any picture; carry its overall look and composition.

### Stage 2 — ReActor face swap (universal, fastest path to "same face")

- **Custom node pack:** the ReActor ComfyUI pack (VERIFY the exact repo URL — do NOT invent it).
- **Models:** `inswapper_128` + a face-detection model (VERIFY the exact files and URLs).
- **Nodes:** `LoadImage` (reference face) → `ReActorFaceSwap` (image = the generated image, source = the reference face).
- **Delivers:** the same face on any output — the quickest route to "me in the scene".
- **Depends on:** Stage 0 (the reference face must reach the pod).

### Stage 3 — LoRA training (strongest identity AND body)

- **A training pipeline on the pod** (VERIFY the correct Krea-2 / SDXL trainer — do NOT invent it).
- **UI:** "Train a person" — upload N photos, name it, train, and save the resulting LoRA into the model library.
- **Wire-in:** the trained LoRA becomes `Characters.character_lora` (the field already exists — see [`backend/characters.py`](../backend/characters.py:45)).
- **Delivers:** reliable same face AND body — the "consistent and reliable" path the user asked for.
- **Cost note:** training is a long GPU session (real money). It must be **user-triggered only**, never automatic, and the training pod must terminate on completion/close like any other pod ($0-idle rule).

### Stage 4 — ControlNet / IPAdapter (verify Krea-2 support first)

- If a **Krea-2 ControlNet** exists: add `ControlNetLoader` + `ControlNetApply` + a preprocessor (pose/depth/canny/lineart).
- If a **Krea-2 IPAdapter** exists: add the IPAdapter nodes + a `CLIPVisionLoader`.
- Else: offer the **SDXL reference-image route** from §3.

### Stage 5 — Characters & Body Types integration

- A character can be built **from a reference image**: train/attach a LoRA, set `reference_images`, lock the look.
- A body type can carry a reference image for its physique.
- The AI can propose "create a character from this image".

---

## 6. Cross-cutting work (applies to every stage)

- **AI agent:** new instructions + fetchers so the agent can use the capability (e.g. a `reference_image` field on the generation action, a fetcher for the user's saved reference images).
- **Knowledge + guidelines:** document the capability in [`backend/assistant_knowledge.md`](../backend/assistant_knowledge.md) and [`backend/assistant_guidelines.md`](../backend/assistant_guidelines.md) (and the live `dist/` copies).
- **Pod bootstrap:** install the new custom-node packs and download the new models — the bootstrap already clones packs and pip-installs their requirements (see [`backend/runpod_manager.py`](../backend/runpod_manager.py:1141)).
- **Custom-node registry:** add the new packs to [`backend/custom_node_registry.py`](../backend/custom_node_registry.py:34).
- **Disk + VRAM sizing:** the new models add size; the pod-disk sizing and the VRAM floor must account for them.
- **Build + verify:** update [`scripts/build_exe.bat`](../scripts/build_exe.bat) and [`scripts/verify_built_exe.py`](../scripts/verify_built_exe.py).

---

## 7. Open questions to VERIFY (do NOT invent identifiers — AGENTS.md §13)

1. Does a **Krea-2 ControlNet** exist? (search Civitai / HuggingFace)
2. Does a **Krea-2 IPAdapter / InstantID / PuLID** exist?
3. The exact **ReActor** repo URL + its model files.
4. The correct **LoRA-training tool** for Krea-2 (and/or SDXL).
5. ComfyUI's **`/upload/image`** exact contract (multipart field name, response shape).
6. Whether the app's **baked base image** should carry the new node packs (boot speed).

---

## 8. Risks & considerations

- **Architecture mismatch is the #1 risk.** Every tool must be checked against Krea-2 before use. Do not assume a Flux or SDXL tool works.
- **Training cost.** A training run is a long, paid GPU session — user-triggered only.
- **Reference-photo quality.** Face/identity tools need clear, well-lit, front-facing photos to work well.
- **Legal / consent.** Generating sexual images of real, identifiable people has legal limits in many places. The app could add a "this is my own photo / I have consent" confirmation on the reference-image upload. (The user's call.)
- **Pod disk / VRAM.** New models add size; sizing must be updated or boots will fail.
- **$0-idle.** Any training or reference-image pod must terminate on completion/close like every other pod.

---

## 9. Verification approach

- Each stage ends with a **short, plain-English user test in the app** (per AGENTS.md §8).
- The AI does **not** launch pods or run the harness on its own (AGENTS.md §8a).
- After any bundled-file change: rebuild the exe and confirm ALL MARKERS IN BUNDLE.

---

## 10. Suggested build order

1. **Stage 0 + Stage 1** (foundation + img2img) — proves the upload + builder path with no new models.
2. **Stage 2** (ReActor face swap) — fastest visible win for "same face".
3. **Stage 3** (LoRA training) — the strongest, most reliable identity/body path; feeds Characters.
4. **Stage 4** (ControlNet / IPAdapter) — only after verifying Krea-2 support.
5. **Stage 5** (Characters & Body Types integration) — ties it all together.

---

## 11. "Recreate an entire person" — the Person Builder (user request 2026-10-02)

The user wants a single, **simple and intuitive** flow that creates a COMPLETE person — face, body, body parts — and then generates images of that person. This is the union of the reference-image work and the existing Characters feature.

**Design — one screen, minimal choices:**

- **Start from:** (a) a reference photo, (b) a text description, or (c) both.
- The app produces a complete person definition:
  - **Face** — via a trained LoRA (best) or a face-swap reference (quick).
  - **Body + parts** — via physique LoRAs + a trained LoRA.
  - A locked **appearance block** (the existing Characters field).
- **Save it as a Character** (the existing locked-person record) so it is reusable.
- **"Generate with this person"** produces consistent images.

**UI principles (user mandate — simple and intuitive):**

- One primary button ("Create a person"), a few fields, sensible defaults.
- The AI fills in anything the user leaves blank.
- No jargon; plain-English labels.
- Reuse the existing Characters view + modals rather than inventing a parallel UI.

**Where it lands:** Stage 3 (LoRA training) + Stage 5 (Characters integration), plus a new UI layer on top.

---

## 12. Future idea (NOT implemented now): text-seeded LoRA with feedback refinement

The user asked whether a LoRA can be created from **text alone**. Answer: **no** — LoRA training needs images (it is a fine-tune on a dataset). BUT the app CAN run this loop:

1. Generate a **synthetic dataset** from a text description (N images of the described person/body).
2. **Train a LoRA** on that synthetic dataset.
3. Use the LoRA to generate images.
4. Take the user's **feedback and modifications**, regenerate/adjust the dataset, and **retrain** the LoRA.

That loop would give more consistent Characters and Body Types than prose + physique LoRAs alone. It is noted for **LATER** — not implemented now. (A paragraph for the user's `Later:` section is provided in chat.)

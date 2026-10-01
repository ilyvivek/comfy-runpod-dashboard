# Plan — Dedicated open-questions file + reproducible confirmed findings

Supersedes the earlier "strip the block from section fetches" idea: moving the
open questions OUT of the guidelines file solves the leak vector structurally
(they no longer live in any section), so no strip is needed.

## User decisions (2026-10-01)

- Open-question writes go through the SAME edit approval system (NO auto-write).
- Implement everything.
- Change the realism strength from 0.8 to 1.0.

## Problem (verified)

1. Open questions are stored as `Open questions:` blocks INSIDE
   `assistant_guidelines.md`. Reading them relies on marker-scanning
   ([`_f_guidelines_open_questions()`](backend/context_fetchers.py:427)) and
   writing them relies on find/replace anchoring — both fragile. They also ride
   along in every section fetch, so a normal generation physically sees
   unconfirmed hypotheses.
2. A CONFIRMED finding ("Krea2-realism-V2 at 1.0 is the best realism LoRA") was
   recorded ONLY on the model record
   ([`dist/recipe_library.json:169`](dist/recipe_library.json:169)), which is
   seen only when the AI considers that model. The guidelines "Model selection"
   section forbids naming models
   ([`backend/assistant_guidelines.md:497`](backend/assistant_guidelines.md:497)),
   so the confirmed choice cannot be recorded where it is seen every generation.

## Workstream 1 — Dedicated open-questions file

### 1a. New data file + module
- New live file `open_questions.json` next to the exe (via
  `backend.data_paths.data_file`), shape:
  `{"sections": {"<section title>": [{"kind": "visual", "text": "...", "added_ts": 123.0}]}}`.
- New bundled template `backend/open_questions.json` (seeded to the live file on
  first run, following the existing guidelines/knowledge seeding pattern).
- New module `backend/open_questions.py`:
  - `load()` / `save(data)` (atomic temp-then-rename, like experiments.py)
  - `add(section, kind, text)` — append, dedupe by normalized text
  - `remove(section, text)` — remove by normalized text
  - `render_for_ai()` — render every section's questions for the fetcher
  - `migrate_from_guidelines()` — one-time: parse the live guidelines'
    `Open questions:` blocks, add them to the file, then STRIP them from the
    guidelines.

### 1b. Fetcher
- New `_f_open_questions(query, seen)` in
  [`backend/context_fetchers.py`](backend/context_fetchers.py) rendering the
  file. Register it in the fetcher map + catalog.
- REMOVE `_f_guidelines_open_questions` (replaced).
- Update the experiment-design recipe line
  ([`backend/context_fetchers.py:1251`](backend/context_fetchers.py:1251)) to
  fetch `open_questions` instead.

### 1c. Write path (through the approval system)
- New `edit` target `open_questions` in
  [`backend/memory_edit.py`](backend/memory_edit.py) `apply_edit`:
  structured form `{type:"edit", target:"open_questions", op:"add"|"remove",
  section:"...", kind:"...", text:"..."}` — NO find/replace anchoring.
  Add `_apply_open_question(...)` calling `open_questions.add/remove`.
- Update `VALID_TARGETS_HINT` to include `open_questions`.
- The frontend edit card renders the proposed add/remove (red/green) and the
  existing Approve flow applies it — no new approval machinery.

### 1d. Migration + seeding
- On app startup: seed the live `open_questions.json` from the bundled template
  if missing; then run `migrate_from_guidelines()` to move any remaining
  `Open questions:` blocks out of the live guidelines and strip them.
- Strip the `Open questions:` blocks from the TEMPLATE
  [`backend/assistant_guidelines.md`](backend/assistant_guidelines.md) and move
  them into the template `backend/open_questions.json`.

### 1e. Instruction updates
- Tier 0 ([`backend/assistant.py`](backend/assistant.py)): replace every
  `guidelines_open_questions` reference with `open_questions`; update
  "FUTURE-EXPERIMENT IDEAS MUST BE SAVED" and "AN ANSWERED OPEN QUESTION IS
  REMOVED" to use the new `edit` target; update "OPEN QUESTIONS ARE FOR
  EXPERIMENTS ONLY" to state the structural fact (open questions live in their
  own file, fetched only for experiments; a normal generation never sees them).
- [`backend/assistant_knowledge.md`](backend/assistant_knowledge.md) + dist
  mirror: same updates.
- Guidelines section 9 ([`backend/assistant_guidelines.md`](backend/assistant_guidelines.md:294)
  + live dist copy): rewrite to describe the separate file + the `edit` target.

## Workstream 2 — Reproducible confirmed findings

### 2a. Relax the model-name rule for CONFIRMED findings
- [`backend/assistant_guidelines.md:494`](backend/assistant_guidelines.md:494)
  "MODEL SELECTION DRIVERS" + the Tier 0 equivalent: allow a guidelines line to
  NAME a model ONLY when it records a CONFIRMED, user-verified result (with an
  evidence tag), in the matching section (Model selection / LoRA usage). Keep
  the ban for unconfirmed or preference-based mentions. State the original
  intent (de-bias) so the AI understands the boundary.

### 2b. Reproducibility test in the storage rule
- [`backend/assistant.py:2376`](backend/assistant.py:2376) "WHERE KNOWLEDGE IS
  RECORDED": add the test — a finding that should influence EVERY generation
  MUST have a guidelines home (a quality rule; naming the model is allowed when
  confirmed); the model record carries the which-model evidence; record BOTH
  when a finding is both. State plainly that "Prompting notes" is for
  prompt-phrasing lessons only.

### 2c. Realism strength 0.8 -> 1.0
- Live copy [`dist/assistant_guidelines.md:448`](dist/assistant_guidelines.md:448):
  change "pick a proven realism LoRA for the base at ~0.8 anyway" to 1.0.
  (Targeted edit — the live file is USER DATA; preserve everything else.)

### 2d. Record the latest experiment's realism results where appropriate
- The latest experiment (run ag_7baa4baa2557, 2026-10-01) confirmed
  Krea2-realism-V2 at 1.0 as the best realism LoRA (user-picked; holds across
  lighting conditions). Record it in the LIVE guidelines "Model selection"
  section as a CONFIRMED line naming the model at 1.0 (evidence tag), so it is
  seen on every generation. (This is the capability 2a unlocks.)
- Keep the model record's `comparisons` evidence as-is (the which-model detail).
- If the experiment produced any general (non-model) realism lesson, record it
  in the matching guidelines section (e.g. "Subject & anatomy priorities").

## Then
- Add build-verify markers for the new module/fetcher/target strings in
  [`scripts/verify_built_exe.py`](scripts/verify_built_exe.py).
- Rebuild the exe (`scripts\build_exe.bat`); confirm ALL MARKERS IN BUNDLE.
- Update [`HANDOFF.md`](HANDOFF.md); commit + push.

## Test (user-run, in the app)
- Normal generation: send "Create image" -> the fetched guidelines sections
  contain NO `Open questions:` lines, and the AI still stacks a realism LoRA at
  1.0.
- Experiment: run an experiment -> the AI fetches `open_questions` and its
  proposed edits append/remove questions via the approval cards.
- Failure looks like: a normal generation's section still shows an
  `Open questions:` block; an experiment cannot see/append open questions; or
  the realism LoRA is still run at 0.8.

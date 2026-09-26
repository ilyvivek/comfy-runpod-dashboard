# AI Agent — Gold-Standard Selection + Speed/Token-Output Plan

**User request (2026-09-26):** analyze the most recent generations AFTER the last session's
instruction changes, the AI's thought process, what it fetched vs did NOT fetch, whether the
context-fetch upgrade was a bad idea, why generation is slow, and how to cut the time between
sending a request and the agent starting plan execution — by minimizing the AI's OUTPUT tokens
(without shortening the prompt/negative). Instruction-only, POSITIVE prompting (no "do not").

**Scope:** the runs AFTER the session-168 instruction changes. The Tier 0 prompt size is the
marker: 23,955 chars = the 15:47/15:55 runs (session 167); **25,192 chars = the 16:17, 16:22,
16:29, 16:32 runs (session 168)**. Those four are the after-change runs.

---

## 1. What the after-change runs actually did

| Run | Model | Prompt -> plan | Plan | Base model chosen | Image? |
|---|---|---|---|---|---|
| 16:17 | z-ai/glm-5.3-flash | **3m25s** | 2 steps (JSON repaired/truncated) | lustifyNSFWCheckpoint (SDXL) | **NO** |
| 16:22 | z-ai/glm-5.3-flash | **6m05s** | 0 (plan JSON invalid twice) | (prose named Krea-2 correctly) | **NO** |
| 16:29 | deepseek/deepseek-v4.1-flash | **20s** | 10 steps, valid | krea2TurboFP8_krea2TURBO (civitai) — MISTAKEN for the gold standard | YES |
| 16:32 | deepseek/deepseek-v4.1-flash | **23s** | 11 steps, valid | realismByStableYogi_v25FP8Turbo — NOT the gold standard | YES |

### The glm runs got WORSE (but not because of the session-168 changes)
- 16:17: the plan JSON was malformed ("Expecting ',' delimiter"); the repair salvaged only
  **2 steps** (set_prompt + set_negative_prompt) — no pod, no image. The AI also abandoned the
  gold-standard Krea-2 route for an SDXL checkpoint ("No companion text encoder/VAE surfaced").
- 16:22: the plan block was **not JSON** (Markdown/YAML); the honest retry produced the same
  malformed block; the turn ended with **no plan** — no pod, no image.
- This is a **model reliability** problem (glm-5.3-flash has produced malformed plan JSON
  repeatedly today: 12:20, 13:35, 16:17, 16:22). It is NOT caused by the fetch architecture.

### The deepseek runs are fast and DO generate — but pick the wrong base
- 16:29: 20s to a valid 10-step plan; image saved 16:31:42. Base = `krea2TurboFP8_krea2TURBO`
  (civitai) which the AI called "the recorded GOLD STANDARD". The real gold standard is
  `krea2_turbo_fp8_scaled.safetensors` (HF Comfy-Org) — never fetched.
- 16:32: 23s to a valid 11-step plan; image saved 16:36:15. Base = `realismByStableYogi_v25FP8Turbo`.
  The AI's own thinking: "The gold standard is krea2_turbo_fp8_scaled (verified). But
  realismByStableYogi is a Krea 2 realism model with documented Best: 12 steps CFG 1.5. I'll pick
  realismByStableYogi."

### The session-168 changes DID land
- The `note` field is now OMITTED from the plans (the AI writes `{"step": N, "action": {...}}`).
- The reply says "Models & rationale (shot once)" — the WRITE-EACH-THING-ONCE rule is being followed.
- The guidelines "Speed discipline" section IS now fetched (session 168 added it to the map).

---

## 2. What it fetched vs did NOT fetch

**Fetched (both deepseek runs):** guidelines_essential + 10 guidelines sections (incl. Speed
discipline) + taste_profile + pod_state + queue_state (round 1); models_search x3-4 (round 2);
model_get + models_search + settings_library (round 3); more models_search + settings_library
(rounds 4-5). ~27-30 fetches across 4-5 rounds.

**NOT fetched:**
- `model_get` on the ACTUAL gold standard `krea2_turbo_fp8_scaled.safetensors` (16:29 fetched the
  wrong file; 16:32 never fetched it).
- `experiments_history` — the recorded comparison (exp-realism-sdxl-1) that names the winner.
- `knowledge_section` — never fetched.

**Conclusion:** the AI never read the gold standard's OWN record, so it attributed the
gold-standard claim to a similarly-named file (16:29) or overrode it for a model with documented
settings (16:32).

---

## 3. Was the context-fetch upgrade a bad idea?

**No.** It cut the always-sent base prompt from 301,343 chars (~75k tokens) to ~25k chars, and the
deepseek runs prove the architecture can produce a valid plan + image in ~20s. The upgrade did
introduce a new failure surface — the AI must now DECIDE what to fetch, and it can fetch the wrong
thing or over-fetch — but both are instruction-fixable. The glm regressions are a model-capability
issue, not an architecture issue.

---

## 4. Why it is slow, and the levers

- **glm:** 3-6 min. Dominated by the model's slow token generation of a huge thinking block (the
  16:17 final plan step alone took 110s) + 4-5 fetch rounds.
- **deepseek:** 20-23s. 4-5 fetch rounds, each a full model call with the whole conversation
  re-sent; the final plan takes ~8s.

**Levers, in order of impact:**
1. **Model choice** — deepseek-v4.1-flash is ~10x faster than glm-5.3-flash here. (Config, not
   instructions — the user already switched; decide whether to make it the default.)
2. **Fewer fetch rounds** — consolidate the model search into ONE round instead of 3-4.
3. **Less thinking** — the thinking block restates the concept/models/settings the reply already
   carries.
4. **Fewer output tokens** — the leftover `note` mentions and the repeated rationale.

---

## 5. The `note` field — answer

- **What it is:** a short plain-English label on each plan step object.
- **Purpose:** the plan card in the UI shows it as the step label.
- **Necessary?** No. The frontend auto-labels a step from its action when the note is absent
  ([`frontend/app.js:1541`](../frontend/app.js:1541), [`frontend/app.js:7881`](../frontend/app.js:7881));
  the AgentLoop ignores it ([`backend/agent_loop.py:2068`](../backend/agent_loop.py:2068) broadcasts
  it for display only).
- **Status:** the AI already omits it, but the Tier 0 prompt STILL describes it in three places
  ([`backend/assistant.py:1068`](../backend/assistant.py:1068) "Keep every step note to a few words",
  [`backend/assistant.py:1095`](../backend/assistant.py:1095) the plan-structure paragraph, and
  [`backend/assistant.py:1199`](../backend/assistant.py:1199) "marked with a note"). Those leftovers
  waste tokens and invite the AI to re-add it.

---

## 6. Planned changes (instruction-only, POSITIVE prompting)

All edits are to the AI-facing instruction surface: [`backend/assistant.py`](../backend/assistant.py)
Tier 0, [`backend/context_fetchers.py`](../backend/context_fetchers.py) request-type map,
[`backend/assistant_knowledge.md`](../backend/assistant_knowledge.md),
[`backend/assistant_guidelines.md`](../backend/assistant_guidelines.md) (+ dist copies).

### 6.1 Gold-standard IDENTITY — DROPPED (user decision 2026-09-26)
The user directed that the two gold-standard fixes NOT be applied. The wrong-model pick is left to
the AI's own selection policy; no identity rule is added.

### 6.2 Gold-standard as the DEFAULT base — DROPPED (user decision 2026-09-26)
Same as 6.1 — not applied.

### 6.3 Remove the leftover `note` mentions (token reduction)
- [`backend/assistant.py:1068`](../backend/assistant.py:1068): replace "Keep every step note to a few
  words" with a positive statement that the app labels each step automatically.
- [`backend/assistant.py:1095`](../backend/assistant.py:1095): drop `and "note" (a short
  plain-English label)` from the plan-structure paragraph.
- [`backend/assistant.py:1199`](../backend/assistant.py:1199): reword the "marked with a note" line.

### 6.4 Thinking brevity (positive)
- Tier 0 SPEED block: state that the fetched data answers most questions — decide the concept, the
  models, and the settings, then write the plan; the thinking carries the decisions, not a
  re-inventory.

### 6.5 Fetch economy — EMPHASIZE EFFICIENCY, NO ROUND LIMIT (user decision 2026-09-26)
- Tier 0 FETCH DISCIPLINE + the create-image request-type map: emphasize that the AI should be
  EFFICIENT with its searches — run the searches that add facts it still needs, and move to the plan
  once the records in hand cover the concept. The number of search rounds is NOT limited; the AI
  decides. (Positive phrasing only.)

### 6.6 Sync + gates
- Sync the dist copies of knowledge + guidelines.
- Update [`scripts/verify_built_exe.py`](../scripts/verify_built_exe.py) markers for the new strings.
- Rebuild the exe (`scripts\build_exe.bat`) and confirm ALL MARKERS IN BUNDLE.
- Commit + push.

---

## 7. Verification

- `py_compile` the edited modules.
- Rebuild the exe and confirm ALL MARKERS IN BUNDLE.
- Suggest a harness run (`ai_agent_generate`, spends money) in a FRESH SUBTASK per AGENTS.md §22.
- The ideal PASS: the AI picks the gold-standard base (verified by its exact filename), produces a
  valid plan in <=2 fetch rounds, and generates an image in-cap.

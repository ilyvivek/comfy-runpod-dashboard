# AI Agent Speed + Token-Output Reduction Plan

**Goal (user request 2026-09-26):** minimize the time between sending a generation request and the agent starting plan execution, by minimizing the tokens the AI is REQUIRED TO OUTPUT — WITHOUT shortening the prompt/negative (those must stay as detailed as possible). Instruction-only, POSITIVE prompting (no "do not" phrasing).

**Scope:** only the generations AFTER the last session's instruction changes (session 167). In `dist/dashboard.log` those are the **15:47 and 15:55 runs** (Tier 0 = 23,955 chars). The 15:25 run (Tier 0 = 22,929) predates the changes.

---

## 1. What the after-change runs actually did

### Timing (prompt -> plan emitted)

| Run | Prompt | Plan emitted | AI deliberation | Pod boot | Image saved |
|---|---|---|---|---|---|
| 15:47:02 | create image | 15:51:46 | **4m44s** | 76s | (queued) |
| 15:55:12 | create image | 15:58:44 | **3m32s** | 76s | 16:01:05 |

The AI deliberation is 60-75% of the total wall-clock. Pod boot (~76s) and generation (~40s) are small by comparison. **The deliberation is the target.**

### The last session's fixes WORKED (verified in these runs)

- **Resolution:** the 15:55 plan's `build_workflow` params are `{steps, cfg, sampler, scheduler}` with **NO resolution field**; the 15:47 plan likewise. The app built 2048x1152. The RESOLUTION IS NOT YOURS TO SET rule is being followed.
- **settings_library grounding:** the 15:55 run queried `settings_library` with the CORRECT keys (`steps` -> 5 results, `cfg` -> 4, `sampler` -> 6, `scheduler` -> 5). The keyed-by-setting-name fix works.
- **Read chosen models' records:** the 15:55 run did `model_get` on `gonzaLomoKrea2_v20_bf16` and `RawGirlSpicyV3` before finalizing.

### Fetch flow (after-change runs)

- **Round 1 (13 fetches, ~15k chars):** guidelines_essential + 9 guidelines sections + taste_profile + pod_state + queue_state.
- **Round 2 (3-4 fetches, 60-80k chars):** models_search x3-4, each returning **25 full model records** (~20k chars each).
- **Round 3 (2-5 fetches):** companion text-encoder/VAE searches, model_get, settings_library.
- **Round 4 (2 fetches):** more companion searches (qwen text encoder, flux vae).

### What the AI did NOT fetch

- `experiments_history` — never fetched (it relied on the model's own record text).
- `knowledge_section` — never fetched.
- **The guidelines "Speed discipline" section — NEVER fetched.** It is NOT in the create-image request-type map, so the AI's own speed rules are invisible during the exact task where speed matters most.

---

## 2. Remaining concerns (after-change runs)

1. **Deliberation is still 3.5-4.7 min** — the dominant cost. Driven by thinking volume + 4 fetch round-trips.
2. **Over-fetching.** 7 model searches + companion searches + model_get + settings_library. Each round re-sends the whole conversation, so this compounds.
3. **The `note` field is redundant.** It is a per-step UI label only. The frontend falls back to `describeAction(action)` when it is absent ([`frontend/app.js:1541`](frontend/app.js:1541), [`frontend/app.js:7881`](frontend/app.js:7881)); the AgentLoop never uses it for execution ([`backend/agent_loop.py:2068`](backend/agent_loop.py:2068) broadcasts it for display only). It costs ~10-20 words x ~10 steps per plan.
4. **Redundant output.** The model-selection rationale appears in the thinking, the visible reply, AND the plan step `note` fields.
5. **Prompt duplication.** set_prompt value + enqueue params.prompt (required by the self-contained rule) — necessary; but the AI sometimes ALSO restates the prompt in the reply.
6. **Plan re-emission on JSON failure** (seen earlier in the day: 02:48, 12:20, 13:35).

---

## 3. The `note` field — answer

- **What it is:** a short plain-English label on each plan step object.
- **Purpose:** the plan card in the UI shows it as the step label.
- **Necessary?** No. The frontend auto-labels a step from its action when the note is absent. The AgentLoop ignores it. It costs ~10-20 words x ~10 steps per plan.
- **Recommendation:** make it optional in the plan shape (the app labels steps automatically).

---

## 4. Planned changes (instruction-only, POSITIVE prompting)

All edits are to the AI-facing instruction surface: [`backend/assistant.py`](backend/assistant.py) Tier 0, [`backend/context_fetchers.py`](backend/context_fetchers.py) request-type map, [`backend/assistant_knowledge.md`](backend/assistant_knowledge.md), [`backend/assistant_guidelines.md`](backend/assistant_guidelines.md) (+ dist copies).

### 4.1 Plan step shape — drop the required `note`
- Tier 0: state that each step carries a `step` number and an `action` object; the app labels each step automatically from its action.
- Knowledge PLAN FORMAT: same.
- No app change needed (frontend already falls back).

### 4.2 State the model rationale ONCE
- Tier 0 MODEL-SELECTION RATIONALE: state the rationale once, in the visible reply before the plan — one line per model. The plan's steps carry actions only.

### 4.3 State the prompt once (in the plan)
- Tier 0: the prompt and negative prompt live in the plan's set_prompt / set_negative_prompt steps and are repeated in the enqueue params. The visible reply describes the concept and the model picks; it does not restate the prompt text.

### 4.4 Fetch economy — efficient, AI-decided (NO hard cap)
- Tier 0 FETCH DISCIPLINE: search efficiently and decide for yourself when you have enough. A search that returns matching records is enough to choose from; stop searching once the records in hand cover the concept. models_library is for when a search returns nothing.
- **Do NOT restrict the number of searches** (user directive 2026-09-26) — the AI decides, with efficiency emphasized.

### 4.5 Settings grounding without deliberation
- Tier 0: read the chosen model's record for its documented settings. When the record documents none, use the gold-standard Krea-2 settings (8 steps, CFG 1, euler/simple) and move on.

### 4.6 Make the Speed discipline reach the AI
- Add `guidelines_section "Speed discipline"` to the create-image request-type map (round 1) in [`backend/context_fetchers.py`](backend/context_fetchers.py).

### 4.7 Thinking brevity
- Tier 0: think about the delta only — the fetched data answers most questions. Decide the concept, the models, and the settings, then write the plan.

### 4.8 (Deferred) Compact model-search rendering
- Render each models_search result as a compact line (name + type + url + one-line purpose) and keep the full knowledge record behind model_get. This is a DATA/plumbing change (not a behavioral guard) and would cut the round-2 payload roughly in half. NOT included in this pass (the user emphasized OUTPUT tokens; this is an INPUT-token lever).

---

## 5. Verification

- `py_compile` the edited modules.
- Rebuild the exe (`scripts\build_exe.bat`) and confirm ALL MARKERS IN BUNDLE (add markers for the new instruction strings).
- Commit + push.
- Suggest a harness run (`ai_agent_generate`, spends money) in a FRESH SUBTASK per AGENTS.md section 22.

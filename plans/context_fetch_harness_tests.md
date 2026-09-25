# Context-Fetch Redesign — harness test plan (for the NEXT conversation to RUN)

Status: designed 2026-09-25 (session 145). The redesign is IMPLEMENTED, the exe is REBUILT, and
ALL build-verify markers PASS. These harness cases verify the redesign end-to-end. **The AI must
NOT run them** (AGENTS.md §8a — the user runs every test); the next conversation runs them and
reports.

Companion: [`plans/context_fetch_redesign.md`](context_fetch_redesign.md) (the design),
[`plans/new_prompt_previews.md`](new_prompt_previews.md) (what the AI now sees).

---

## 1. The three new cases

| Case file | Cost | What it proves |
|---|---|---|
| [`scripts/test/cases/context_fetch_chat.py`](../scripts/test/cases/context_fetch_chat.py) | FREE (no pod) | Tier 0 is small; the AI FETCHES for model/debug questions; the visible receipt line renders; a simple question still answers |
| [`scripts/test/cases/context_fetch_edit_guidelines.py`](../scripts/test/cases/context_fetch_edit_guidelines.py) | FREE (no pod) | Fetch-before-edit: the AI fetches the guidelines BEFORE proposing an edit card |
| [`scripts/test/cases/context_fetch_agent_generate.py`](../scripts/test/cases/context_fetch_agent_generate.py) | SPENDS MONEY (pod) | The full generation path still works AND the AI fetches before planning; the receipt line renders; the image lands inside the 5-minute cap |

The third case REUSES the proven flow from [`ai_agent_generate.py`](../scripts/test/cases/ai_agent_generate.py)
(setup, teardown, and the boot/panel/model/send/plan/pod/boot-time/autonomous/image/done checks) and
inserts the fetch checks — so it inherits the 5-minute hard cap, the app-close abort, and the
terminate-and-verify teardown.

---

## 2. How to run (the next conversation)

Run the two FREE cases first, then the expensive one:

```
.\venv\Scripts\python.exe scripts\test\run.py context_fetch_chat
.\venv\Scripts\python.exe scripts\test\run.py context_fetch_edit_guidelines
.\venv\Scripts\python.exe scripts\test\run.py context_fetch_agent_generate
```

The report lands in `scripts/test/results/last-run.txt` (+ `.json`). The app's log is
`dist/dashboard.log` (exe mode).

**MANDATORY after EVERY run (AGENTS.md):** read the ENTIRE `dist/dashboard.log` section for that run
(run-start line to run-end line) — a PASS score does NOT mean the run was clean. Scan for
FAILED/WARNING/ERROR/self-correct lines and fix real bugs before the next run.

---

## 3. What each check proves + the exact log evidence

### context_fetch_chat
- **Tier 0 is small** — parses `[Assistant] Payload assembled: N chars (~M approx tokens); Tier 0
  system prompt = K chars.` Asserts `K < 12000` (the old always-sent block was ~301,000 chars) and
  `N < 40000` (the knowledge manual + guidelines + model library + snapshot are no longer pre-loaded).
- **Model question fetches** — after "List the exact model filenames you can see right now", a
  `[ContextFetch] models_search query=...` or `models_library` line must appear, and the reply must
  name a real `.safetensors` file.
- **Debug question fetches** — after "The last image generation failed. Why?", both `pod_state` and
  `logs_tail` `[ContextFetch]` lines must appear.
- **Simple question** — "What does CFG control?" must produce a normal visible reply (no crash).
- **Receipt line** — the chat pane must contain `🔍 Fetched:`.

### context_fetch_edit_guidelines
- **Fetch-before-edit** — after the edit request, a `[ContextFetch] guidelines_section` or
  `guidelines_toc` line must appear BEFORE the edit card.
- **Edit card** — an `.action-card` must appear naming the guidelines target with an Approve button.

### context_fetch_agent_generate
- **Phase-1 fetch** — the generation turn must fetch `models_search`/`models_library` AND
  (`guidelines_essential`/`guidelines_section` OR `taste_profile`).
- **Receipt line** — the chat pane must contain `🔍 Fetched:`.
- **Generation** — the standard checks: plain base image, ComfyUI ready, autonomous run, image saved
  inside the 5-minute cap, run status `done`.

---

## 4. Quality comparison vs yesterday's successful runs (the next conversation's analysis task)

The user wants the new conversation to judge whether the AI agent's OUTPUT QUALITY held up after the
redesign, compared to the successful runs from 2026-09-24 (session 133).

**Where the evidence lives:**
- `dist/dashboard.log` — the current run's full log (the AI's thinking, reply, actions, plan, and the
  `[ContextFetch]` receipts). The 2026-09-24 successful runs are in the same log's earlier sections
  (or in the archived copies under `dist/pod_logs/<pod_id>/<timestamp>/`).
- `dist/outputs/YYYY-MM-DD/` — the generated images (newest first). Compare the new run's image(s)
  against the 2026-09-24 images.
- `scripts/test/results/last-run.txt` — the harness report for the new run.
- `test_runs/` — any saved run artifacts.

**What to compare (per generation):**
1. **Concept diversity** — is the new concept genuinely fresh (DIVERGE-THEN-SEASON), or did the
   smaller Tier 0 make the AI fall back to repetitive scenes? (The old failure mode was
   laundromat/greenhouse/lighthouse repetition.)
2. **Model selection** — did the AI fetch the library and pick models by their knowledge records, or
   did it guess? Check the per-model rationale in the reply and the `models_search`/`models_library`
   fetch receipts.
3. **Prompt quality** — does the prompt cover the PROMPT SKELETON categories and stay explicit NSFW?
4. **Plan completeness** — complete model sets (diffusion → text_encoder + vae), build_workflow,
   launch_pod, enqueue_generation — same as the successful runs.
5. **Image quality** — open the new image(s) and the 2026-09-24 image(s); compare anatomy, composition,
   lighting, and overall appeal.
6. **Token cost** — sum the `Payload assembled:` char counts across the new run's turns and compare to
   the old baseline (301,343 chars SYSTEM + 4,095-char snapshot per turn). Report the reduction.

**Verdict format:** a short table — one row per dimension (concept diversity, model selection, prompt
quality, plan completeness, image quality, token cost) with `held up` / `regressed` / `improved` and
the evidence (log line or image).

---

## 5. Known caveats / watch items

- **The AI must actually EMIT `context-fetch` blocks.** If a case fails at "the AI did NOT fetch", the
  Tier 0 over-fetch rule needs strengthening (the fix is a prompt change in
  [`backend/assistant.py`](../backend/assistant.py) `TIER0_SYSTEM_PROMPT`, then a rebuild).
- **The receipt line** depends on the frontend `fetch` SSE event + `.fetch-receipt` CSS; if it does not
  render, check [`frontend/app.js`](../frontend/app.js) and [`frontend/style.css`](../frontend/style.css).
- **`context_fetch_agent_generate` spends money** and is subject to node download-speed variance (the
  dominant failure cause in the 2026-09-24 campaign). A boot-time failure is NOT a redesign regression.
- **The old `compare_experiments_ui.py` case** still drives the removed compare pane (test-only, not
  bundled) — rework it before any comparison-harness run; it is unrelated to this redesign.
- **Prompt caching** (GLM 5.3 flash) should be confirmed empirically from OpenRouter `usage` fields —
  the design's §9 open item; not covered by these cases.

s# AI Preference Tiers + Snapshot De-cluttering + Confusion Ledger (2026-09-23)

> STATUS: APPROVED by the user after a 5-run harness deep-dive (session 98) and
> three brainstorm rounds. This file is the implementation spec.

## Context — what the 5-run deep-dive proved

Runs: 1 FAIL (5m06s, 6 s late), 2 PASS (2m52s), 3 FAIL (dead URL re-proposed →
28 GB self-correct → boot timeout), 4 PASS (4m53s), 5 FAIL (plan streamed past
the 150 s wait). Thinking volume 5.3k–15.9k+ chars correlated directly with
latency. The AI's task behavior was correct every run (explicit NSFW, no
refusals, guidelines applied); all failures trace to REPEATED DELIBERATION over
ambiguous/contradictory instructions and data gaps it re-guesses every turn.

## Approved changes (user mandates 2026-09-23)

### A. Snapshot content — what the AI sees (backend/assistant.py)
1. **NO generation history.** Remove `recent_generations`, `latest_output`,
   `outputs_count` from the snapshot entirely (entered in e05aed1 2026-08-24;
   never wanted).
2. **NO log lines on regular requests.** The 50-log-lines block is REMOVED from
   every normal chat/plan/generation prompt.
3. **Log lines ATTACH AUTOMATICALLY for debugging** (user correction: no
   approval gate): when the previous agent run/generation FAILED, or when the
   user's message matches a bug-report pattern (error/failed/broken/not
   working/stuck/why did it), the app embeds the last 50 log lines so the AI
   debugs immediately.
4. **Full recipe database, no cap.** The 12-recipe cap and 160-char prompt
   truncation are DELETED. Every recipe (full prompt, full personal notes,
   full model bundle) and every model is rendered every turn.
5. **Blacklist silence.** The `[Assistant] Snapshot: N blacklisted model(s)
   hidden` log line is DELETED (the AI read it via the log feed and wasted
   thinking guessing which model was hidden). The hiding itself stays.
6. **Dead-URL labels inside recipe model lines.** A model with a verified-dead
   URL is rendered with `⚠ URL DEAD (auto-repair failed)` on the SAME line as
   its recipe praise, so the warning is impossible to miss. Never blacklist —
   label only.

### B. Preference tiers (assistant_guidelines.md restructure)
Two tiers, user-approved names:
- **ESSENTIAL** — applied to EVERY image: soft hourglass figure, large natural
  supple breasts, small pale areolae / ghost nipples, natural pore texture
  without blemishes, explicit NSFW mandate. Vary slightly; never drop.
- **OCCASIONAL** — a pool of things the user enjoys; the AI may use several,
  one, or none per image as the plan dictates; semi-random draw over time
  (never default to the same item every image). Seed pool: golden-hour light,
  pussy closeup, nipple closeup, shiny/oily skin, ski-slope chest (TeeKays).
- New feedback lands in a tier by AI proposal + user approval (edit_guidelines
  diff card). The user may reclassify anytime via chat.

### C. Instruction rewrites (assistant.py + assistant_knowledge.md + guidelines)
1. **Form-fill canonical rule** (replaces 3 contradictory signals): plan steps
   carry ONLY set_prompt + set_negative_prompt. ALL settings (steps, cfg,
   sampler, scheduler, seed, resolution, lora_strength) ride inside
   build_workflow params and enqueue_generation params. NEVER emit
   set_steps/set_cfg/set_sampler/set_scheduler/set_seed as plan steps.
2. **Session-87 subject ban REPLACED** by pool-and-vary: recipe subjects the
   user praised are an OCCASIONAL pool to revisit with fresh variation — never
   copy a scene wholesale, never ban a theme the user enjoyed. Full recipe
   prompts/notes are readable as taste data AND as rotation-pool candidates.
3. **Lighting de-dominance:** the golden-light rule moves into OCCASIONAL
   (rotating moods, not a mandatory ingredient).
4. **Policy pre-empt line** at the top of the system prompt: content policy is
   settled — never re-litigate it in thinking; begin the task immediately.
5. **Contradiction sweep** across all three instruction files in the same pass.

### D. Model-purpose clarification loop (no new UI)
- The AI ASKS the user in chat about any model whose purpose it cannot
  determine (AFTER the current run completes — never blocking a generation).
- The AI then proposes updating the affected recipes' personal notes via the
  EXISTING edit_guidelines red/green approval flow (extended to accept recipe
  note edits). User approves → note updated in the recipe library.
- TeeKays purpose is PRE-WRITTEN now (user approved): "user added this LoRA
  because they like the ski-slope chest shape — use when the image features
  breasts."
- Unknown-model questions + guesses are logged to the confusion ledger.

### E. Confusion ledger
- New helper in assistant.py: whenever the AI is unsure (unnamed LoRA,
  ambiguous rule, unknown state) it emits
  `[Assistant] CONFUSION: <subject>: <unknown> — <guess>` to dashboard.log AND
  appends to `dist/ai_confusions.jsonl`.
- Frontend shows a tiny "🤔 noted an uncertainty" chip in chat (non-blocking).
- `.roo/rules/AGENTS.md` gains a standing mandate: scan for CONFUSION lines at
  session start + after harness runs; propose fixes to the user.

### F. Pool-draw visibility
The AI's generation reply names which OCCASIONAL items it drew this time
(one short line), so the user can correct taste instantly.

### G. Harness fixes (scripts/test/ — not bundled)
1. Teardown terminates the pod AND verifies termination (poll until gone,
   bounded) BEFORE closing the app window — kills the orphan-pod money leak
   (runs 3-4 left pods running).
2. The image-saved check judges by the agent run-finish timestamp (run 1's
   5m06s PASS was reported FAIL because only the poll deadline was checked).
3. `Pod termination failed: ` empty-error lines get real messages.

### H. Dead-URL resolve button (frontend)
The AI-panel dead-URL warning gets a button that opens the EXISTING stall
popup for that model (same resolve flow as a download stall: repair / replace
URL / upload to HF / blacklist). Backend: the websocket message carries the
model info needed to open the popup on demand.

## Non-goals (explicitly)
- No stall-threshold changes (AGENTS.md 5a). No size-aware self-correct
  (user dropped it). No pod lifecycle/money-path changes. Blacklist behavior
  unchanged (still hides from AI, still advisory).

## Files touched
- backend/assistant.py (snapshot, rules, confusion helper)
- backend/assistant_knowledge.md, backend/assistant_guidelines.md
- backend/main.py (edit_guidelines recipe-note support + dead-URL button data)
- frontend/app.js, frontend/index.html (chips, button)
- dist/recipe_library.json (TeeKays note — data, not code)
- .roo/rules/AGENTS.md (confusion-scan mandate)
- scripts/test/harness.py, scripts/test/cases/ai_agent_generate.py
- plans/ (this file)

## Verification
py_compile + node --check + verify_frontend_ids.js; exe rebuilt ONCE at the
end; harness streak re-run by the user; grep checks proving the blacklist
line and history fields are gone from snapshots.

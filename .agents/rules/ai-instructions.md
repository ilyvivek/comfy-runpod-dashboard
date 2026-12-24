---
trigger: glob
globs: "backend/assistant.py, backend/assistant_*.md, backend/assistant_usage.py, backend/context_fetchers.py, backend/agent_loop.py, backend/agent_listeners.py, backend/prompt_template.*, backend/tier0_*, dist/tier0_*.md, backend/open_questions.*, backend/memory_edit.py, backend/visual_taste.py, backend/experiments.py, backend/body_types.py, backend/characters.py, backend/web_search.py, dist/assistant_*.md, dist/prompt_template.md"
description: "Rules for the built-in AI assistant, Tier-0 instructions, fetchers, knowledge, guidelines, and prompt templates."
---

# The built-in AI assistant and the text it reads

## How to fix the assistant's behaviour
- **Instructions first.** For wrong plans, bad model picks, loops, refusals, or missing
  info, fix the AI's instructions first: the Tier-0 rules, which live in two LIVE files
  (`backend/tier0_rules.md` base rules + `backend/tier0_creative_process.md` tail, loaded by
  `backend/tier0_rules.py`, live copies next to the exe in `dist\`, editable by the AI through
  the approval-gated `system_rules` target — apply a rule change to BOTH the backend template
  and the dist live copy, like the guidelines), the fetcher catalog and request-type map in
  `context_fetchers.py`, `assistant_knowledge.md`, `assistant_guidelines.md`. App code only
  for pure data/plumbing fixes (a dead URL, a broken fetcher, a dedupe). Prefer REMOVING a
  false-positive guard over adding one.
- `SYSTEM_PROMPT` / `ACTION_INSTRUCTIONS` in `assistant.py` are DEAD CODE — text placed
  there never reaches the model. Put rules in the live Tier-0 prompt or a fetched file and
  prove it reached the model (a build-verify marker).
- New knowledge must sit under a `## N` heading to be listed and fetchable.
- A new agent action needs: an entry in the live Tier-0 action list, AND a frontend
  `applyAction` handler, or Approve silently does nothing.
- A rule the model states but skips usually conflicts with another rule (brevity/speed) —
  find and exempt the conflict before rewording. For multi-step reasoning, make it an
  ordering prerequisite with a written-out requirement ("not mentally").
- A gate requiring a live-state fetch must accept it anywhere in the turn, not only last.

## Wording rules for AI-facing text (Tier-0, fetchers, knowledge, guidelines, template)
- **NO EXAMPLES anywhere in the app AI's instructions (user mandate 2026-12-21)** — no
  sample palettes, prompts, settings, lighting, scenes, job-name options, values, model
  choices, or JSON/format samples in Tier-0, fetchers, knowledge, guidelines, the prompt
  template, or prompt text in code. They cause anchoring bias. State every requirement as
  a plain rule in prose. (Technical facts like model filenames are not examples; the user's
  own taste seeds in the guidelines are user data and stay, minus illustrative
  parentheticals.)
- **NO invented abstract terms.** Name the actual things in plain concrete words and give
  a direct action line. Abstract coinages cause word-salad. Never "fix" a degeneration by
  shortening — reword concretely. There is NO size cap on the Tier-0 prompt.
- When asked for a generalizable rule, state the process principle — never a list of
  content options and never a quota.
- No version history or changelog in these files; delete rules that no longer apply.
- When you edit or reword an AI-instruction line, update BOTH the backend template and the
  live `dist\` copy, AND grep `scripts/verify_built_exe.py` for any marker quoting the old
  text and update it in the same commit (markers sit in their OWN module's block, must be
  one contiguous source-line substring).

## Live data
- `backend/assistant_guidelines.md` is only the TEMPLATE; `dist/assistant_guidelines.md`
  is the user's LIVE learned taste. Never copy the template over it — apply the same
  targeted edit to both. `assistant_knowledge.md` is a pure mirror: copy it to `dist\`
  only after a diff shows no lines unique to the dist copy. `prompt_template.md` in
  `dist\` is live and agent-editable.
- Preference tags: anything wanted on EVERY image is `[ESSENTIAL]`; `[OCCASIONAL]` means
  it may never appear; an item the user wants volunteered needs its own `[OCCASIONAL]`
  line. When recording a long preference list, confirm every specific item survived.
  Fetch all tagged lines (guidelines_essential + guidelines_occasional), never a fixed list.
- Open-questions edits use the structured op/section/kind/text shape, never find/replace.

## Other facts and traps
- The active model is a reasoning model: give short-output requests a generous
  `max_tokens` (200+) and guard against empty content.
- The snapshot's model lists are shuffled on purpose every build — never sort them.
- The AI is blindfolded to raw ratings/history; episodes reach it only when the user
  submits feedback.
- AI-behaviour logs store reasoning in full for every round — never cap them.
- The user may switch models mid-session, which confounds before/after comparisons.
- Removing a mandatory instruction also removes the cues its text supplied.
- A trait driven by wording is not fixed by a strength bump — check per-job logged values.
- Decouple the protected mechanism from the side effect when removing a bias (for example
  keep head-in-frame, drop face-at-camera).

---
description: Stop work and write a paste-ready paragraph so Antigravity can continue this task
disable-model-invocation: true
---

# /switchcoders — hand the task to Antigravity

Triggered by `/switchcoders` OR by the user typing "Switch coders", "switch to Antigravity",
"hand this to Antigravity", or an unmistakable equivalent, at any point in the conversation.
It works like `/newchat`, but the next session is a DIFFERENT coder (Antigravity), not a
fresh Claude chat.

1. **Stop all task work immediately** — no more edits, tests, builds, commits, searches or
   watching. Do NOT stop background processes that keep running on their own (tests, races,
   builds): name them in the paragraph so Antigravity can watch them instead. Commit and push
   any finished, uncommitted change of yours first, so nothing exists only on disk.
2. **Write ONE detailed, self-contained paragraph inside ONE fenced code block** (three
   backticks + `text`) that the user pastes into Antigravity. It must let Antigravity continue
   without reading this chat. Include everything `/newchat` step 3 lists (goal and scope,
   files and functions, what is done and verified with results, what is left in order,
   decisions and open questions, failed attempts and why, the exact first action, approvals
   and constraints that still apply, uncommitted files), plus:
   - **Which rulebook to follow:** tell Antigravity to follow ONLY its own rules
     (`GEMINI.md`, `.agents/rules/`, `.agents/skills/`). Never tell it to follow `CLAUDE.md`
     or `.claude/` — Antigravity never follows Claude's rules. Do not copy general rules
     from Claude's files into the paragraph.
   - **Behaviours specific to THIS conversation** in their own clearly labelled part: every
     working instruction the user gave in this chat that is not in the general rulebooks
     (for example "check on running tests every few minutes and stop them at the first sign
     of trouble instead of waiting for a timeout"), plus standing approvals the user gave for
     this task (for example "test with real money, fix what the tests find and rerun without
     asking"). State each as a plain instruction.
   - **Anything still running:** each background process (what it is, where its output and
     log are, and what "done" looks like).
3. **No retro, no new work.** Start no new work after the paragraph — nothing else follows
   it. The boundary is sticky: a later "continue" in THIS chat does not restart the task.

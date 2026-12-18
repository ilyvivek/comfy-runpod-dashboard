---
name: switchcoders
description: >-
  Stop all task work immediately and write ONE self-contained paste-ready paragraph inside a
  single fenced code block so Claude Code can continue this task. Trigger immediately whenever
  the user types "/switchcoders", "Switch coders", "switch to Claude", "hand this to Claude
  Code", or an unmistakable equivalent.
---

# Hand the task to Claude Code

Triggered by `/switchcoders` OR by the user typing "Switch coders", "switch to Claude",
"hand this to Claude Code", or an unmistakable equivalent, at any point in the conversation.
It works like the newchat skill, but the next session is a DIFFERENT coder (Claude Code), not
a fresh Antigravity chat.

1. **Stop all task work immediately** — no more edits, tests, builds, commits, searches, or
   watching. Do NOT stop background processes that keep running on their own (tests, races,
   builds): name them in the paragraph so Claude Code can watch them instead. Commit and push
   any finished, uncommitted change of yours first, so nothing exists only on disk.
2. **Write ONE detailed, self-contained paragraph inside ONE fenced code block** (opening
   with ```` ```text ```` and closing with ```` ``` ````) that the user pastes into Claude
   Code. It must let Claude Code continue without reading this conversation. Include
   everything the newchat skill's step 3 lists (goal and scope, files and functions, what is
   done and verified with results, what is left in order, decisions and open questions,
   failed attempts and why, the exact first action, approvals and constraints that still
   apply, uncommitted files), plus:
   - **Which rulebook to follow:** tell Claude Code to follow ONLY its own rules
     (`CLAUDE.md`, `.claude/rules/`, `.claude/commands/`). Never tell it to follow
     `GEMINI.md` or `.agents/` — Claude Code never follows Antigravity's rules. Do not copy
     general rules from Antigravity's files into the paragraph.
   - **Behaviours specific to THIS conversation** in their own clearly labelled part: every
     working instruction the user gave in this chat that is not in the general rulebooks
     (for example "check on running tests every few minutes and stop them at the first sign
     of trouble instead of waiting for a timeout"), plus standing approvals the user gave for
     this task (for example "test with real money, fix what the tests find and rerun without
     asking"). State each as a plain instruction.
   - **Anything still running:** each background process (what it is, where its output and
     log are, and what "done" looks like).
   - **Where the original conversation lives** (user mandate 2026-12-18): remind Claude Code
     that it MAY read the original Antigravity conversation and everything made in it,
     read-only, whenever it needs to be clear on what the conversation was about and how to
     continue it accurately toward its goal. Give exact absolute paths: this conversation's
     id and its stores (`C:\Users\epicv\.gemini\antigravity\conversations\<conversation id>.db`
     and its artifacts folder `C:\Users\epicv\.gemini\antigravity\brain\<conversation id>\` —
     task lists, implementation plans, walkthroughs, screenshots), every script, test case,
     screenshot or note created in this conversation, and the commits/branches it made. The
     paragraph must still stand on its own.
3. **No retro, no new work.** Start no new work after the paragraph — nothing else follows
   it. The boundary is sticky: a later "continue" in THIS chat does not restart the task.

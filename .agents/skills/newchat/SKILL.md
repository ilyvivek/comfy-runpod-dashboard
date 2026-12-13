---
name: newchat
description: >-
  Stop all task work immediately and write ONE self-contained paste-ready continuation
  paragraph inside a single fenced code block for a fresh chat. Trigger immediately whenever
  the user types "/newchat", "New Chat", "new chat", "start a new chat", or an unmistakable
  equivalent.
---

# Hand off to a fresh chat

Triggered by `/newchat` OR by the user typing "New Chat", "new chat", "start a new chat",
or an unmistakable equivalent, at any point in the conversation.

1. **Stop all task work immediately** — no more edits, tests, builds, commits, searches, or
   investigation. The task is now deferred to the next chat.
2. **Close out THIS chat first (only if it changed any file):** write the short
   "How this chat went" review using `.agents/skills/retro/SKILL.md`
   (`node .agents/tools/retro_scorecard.js`, judge the numbers, name real misses, propose
   any rule tweak for Antigravity's files ONLY — applied only after the user's yes, and NOT
   in this chat once the hand-off is written). Never write `LESSONS.md` or any Kilo/Claude
   file.
3. **Write ONE detailed, self-contained paragraph inside ONE fenced code block** (opening
   with ```` ```text ```` and closing with ```` ``` ````) so the user can copy the whole
   paragraph in one click. Never output it as plain prose and never split it across several
   blocks. A fresh chat must be able to continue from it without reading this conversation.
   Include:
   - the original goal and exact scope;
   - every file changed or still to change, with the specific functions/anchors touched;
   - what is done and verified (with exact commands and results);
   - what is in progress or not started, in order;
   - decisions, assumptions, and open questions that still matter;
   - blockers and failed attempts, with why they failed;
   - the exact first action for the next chat;
   - any user approval or constraint that still applies;
   - whether the working tree has uncommitted changes, and which files.
4. **Never lose uncommitted work silently.** Name every modified, uncommitted file in the
   paragraph (yours and the user's) and state plainly that it is uncommitted.
5. **Start no new work** after the paragraph — nothing else follows it.
6. **The boundary is sticky.** A later "continue", "go ahead", or "do it" in THIS chat does
   NOT restart the deferred task; it belongs to the next chat. Only an explicit "do it in
   this chat" reopens it.

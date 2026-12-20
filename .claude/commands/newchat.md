---
description: Stop work and write a paste-ready paragraph to continue in a fresh chat
disable-model-invocation: true
---

# /newchat — hand off to a fresh chat

Triggered by `/newchat` OR by the user typing "New Chat", "new chat", "start a new chat",
or an unmistakable equivalent, at any point in the conversation.

1. **Stop all task work immediately** — no more edits, tests, builds, commits, searches or
   investigation. The task is now deferred to the next chat.
2. **Close out THIS chat first (only if it changed any file):** write the short
   "How this chat went" review with the `/retro` procedure
   (`node .claude/tools/retro_scorecard.js`, judge the numbers, name real misses, and record
   the entry and any new rules automatically with `node ai-learnings/record.js` BEFORE the
   hand-off paragraph). Claude Code has no cost ledger and never writes `LESSONS.md`.
3. **Write ONE detailed, self-contained paragraph inside ONE fenced code block** (three
   backticks + `text`) so the user can copy it in one action. Never plain prose, never
   split across several blocks. A fresh chat must be able to continue from it without
   reading this one. Include:
   - the original goal and exact scope;
   - every file changed or still to change, with the functions touched;
   - what is done and verified (with the commands and their results);
   - what is in progress or not started, in order;
   - decisions, assumptions and open questions that still matter;
   - blockers and failed attempts, with why they failed;
   - the exact first action for the next chat;
   - any user approval or constraint that still applies;
   - whether the working tree has uncommitted changes, and which files.
4. **Never lose uncommitted work silently.** Name every modified, uncommitted file in the
   paragraph (yours and the user's) and say plainly that it is uncommitted.
5. **Start no new work** after the paragraph — nothing else follows it.
6. **The boundary is sticky.** A later "continue", "go ahead" or "do it" in THIS chat does
   NOT restart the deferred task; it belongs to the next chat. Only an explicit "do it in
   this chat" reopens it.

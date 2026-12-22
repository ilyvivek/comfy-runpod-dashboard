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
3a. **Also create a Suggested task (user mandate 2026-12-21)** with the
   `mcp__claude-vscode__suggestSession` tool, right after the code block: a short `title`
   naming the task, and as `prompt` the SAME paragraph, VERBATIM — not a summary — so the
   user can just press "Start session" and the new chat continues exactly as if they had
   pasted it. The tool caps the prompt at 1500 characters, so write the paragraph to fit
   (dense, no filler); if it truly cannot fit, save the full paragraph to
   `%TEMP%\crd_handoff\handoff_<yyyymmdd_hhmm>.md` (outside the repo), keep the code block
   complete, and make the task prompt the paragraph's first part plus "Read the rest of the
   hand-off at <absolute path>, then DELETE that file (and the crd_handoff folder if it is
   empty) as your first action — it is only for the hand-off." Only for New Chat — never
   for `/switchcoders`.
4. **Never lose uncommitted work silently.** Name every modified, uncommitted file in the
   paragraph (yours and the user's) and say plainly that it is uncommitted.
5. **Start no new work** after the paragraph — nothing else follows it.
6. **The boundary is sticky.** A later "continue", "go ahead" or "do it" in THIS chat does
   NOT restart the deferred task; it belongs to the next chat. Only an explicit "do it in
   this chat" reopens it.

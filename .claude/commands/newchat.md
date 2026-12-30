---
description: Stop work and write a paste-ready paragraph to continue in a fresh chat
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
3a. **ALWAYS write a hand-off FILE, whatever the task size (user mandate 2026-12-22).**
   Save `%TEMP%\crd_handoff\handoff_<yyyymmdd_hhmm>.md` (outside the repo; mkdir first).
   Structure, in this order, plain headings:
   `Goal and scope` · `User decisions and constraints still in force` (with dates) ·
   `Done` (commit ids, files, functions, how verified) · `Verified facts` (file:line, node
   names, identifiers checked against source) · `UNVERIFIED assumptions` (say plainly what
   was NOT checked, so the next chat checks it before planning on it) · `Not to do / do not
   raise` (things the user already dismissed) · `Next steps, in order` · `Pending verification
   and testing` · `Open questions for
   the user` · `Uncommitted files` · `First action`.
   **Every decision gets a home (user mandate 2026-12-24):** the file starts with a numbered
   `Decisions checklist` — every plan item and decision the user made this chat, close to their
   words — and each line names its owner: "next chat does it" or "Suggested task <title>
   starts it" (write that extra Suggested task too). "A later chat" with no owner is forbidden.
   Only include items you have checked are true and still matter; never pass on a concern the
   user has not seen or has already dismissed as if it were an open issue.
   `Pending verification and testing` is MANDATORY: carry over everything still to implement,
   check or test. For every unconfirmed fix give what it did and where, the manual test steps,
   what a working result looks like, and what failures to watch for.
3b. **Also create a Suggested task (user mandate 2026-12-21)** with the
   `mcp__claude-vscode__suggestSession` tool, right after the code block: a short `title`,
   and as `prompt` the paragraph from step 3 condensed to fit 1500 characters, ENDING with:
   "FIRST read the full hand-off at <absolute path of the file>; after you have read it,
   DELETE it (and the crd_handoff folder if empty) - it is only for the hand-off." The next
   chat confirms in one line that it read and deleted the file. Only for New Chat - never
   for `/switchcoders`.
   **Deleting the hand-off never asks the user (user mandate 2026-12-22):** delete it with the
   Bash tool `rm` (and `rmdir` for the empty folder) on the `crd_handoff` path - those commands
   are pre-allowed in `.claude/settings.json`. Never ask permission, never use another tool for it.
   **Suggested task declined (user mandate 2026-12-22):** if the user keeps working in THIS chat
   instead of pressing the Suggested task, delete the hand-off file(s) written for it at once
   (same `rm` route) - a stale hand-off must never be left behind.
3c. **Feature series:** when a chat is one step of a multi-chat feature (e.g. the long-form
   video reports), do steps 3-3b at the END of every implementation chat even without
   "New Chat" being typed.
3d. **Hard cutoff is automatic (user mandate 2026-12-28):** at 40 steps / ~100k average /
   ~150k latest (CLAUDE.md §9), finish the current reply and any helper, then run this hand-off
   without being asked. At 30 steps / ~85k only wrap up; do not suggest a new chat.
3e. **Claude decides on its own (user mandate 2026-12-22):** Claude may run this hand-off
   (file, Suggested task, and optionally the paragraph) WITHOUT being asked, whenever it
   judges a fresh chat would save usage limits: at a natural junction (an item committed and
   pushed, before an unrelated next item), when the chat-size warning fires, or when context
   is getting large (not at the quiet heads-up). Finish and commit the current item first, then say in one line why a new
   chat is recommended now. In this self-started case step 6 does not apply: the user may
   simply keep going in this chat (a "continue" carries on normally), or press the Suggested
   task to switch; nothing is lost either way. ALWAYS output all three: the paragraph (step
   3), the file (3a) and the Suggested task (3b). Using them is optional for the USER, never
   optional for Claude to write.
4. **Never lose uncommitted work silently.** Name every modified, uncommitted file in the
   paragraph (yours and the user's) and say plainly that it is uncommitted.
5. **Start no new work** after the paragraph — nothing else follows it.
6. **The boundary is sticky.** A later "continue", "go ahead" or "do it" in THIS chat does
   NOT restart the deferred task; it belongs to the next chat. Only an explicit "do it in
   this chat" reopens it.

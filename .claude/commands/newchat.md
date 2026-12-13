---
description: Stop work and write a paste-ready paragraph to continue in a fresh chat
disable-model-invocation: true
---

# /newchat — hand off to a fresh chat

1. **Stop all task work immediately** — no more edits, builds, commits or investigation.
   The task is now deferred to the next chat; a later "continue" in THIS chat does not
   restart it unless the user says to do it here.
2. Write ONE self-contained paragraph inside ONE fenced code block (three backticks + `text`)
   so the user can copy it in one action. Include:
   - the original goal and exact scope;
   - every file changed or still to change, with the functions touched;
   - what is done and verified (with the commands and their results);
   - what is in progress or not started, in order;
   - decisions, assumptions and open questions that still matter;
   - blockers and failed attempts, with why they failed;
   - the exact first action for the next chat;
   - any user approval or constraint that still applies;
   - whether the working tree has uncommitted changes, and which files.
3. Nothing else — no retrospective, no cost report.

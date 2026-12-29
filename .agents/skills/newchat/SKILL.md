---
name: newchat
description: >-
  Hand off to a fresh chat with a full hand-off file (%TEMP%\crd_handoff\), a numbered
  Decisions checklist with explicit owners, and a copyable prompt block. When the user
  explicitly types New Chat / /newchat, also auto-creates a new interactive top-level chat
  via Antigravity's Conversations API and prints a one-click Open link.
---

# Hand off to a fresh chat

Triggered by `/newchat` OR by the user typing "New Chat", "new chat", "start a new chat",
or an unmistakable equivalent, at any point in the conversation.

1. **Stop all task work immediately** (on explicit `New Chat`) — no more edits, tests,
   builds, commits, searches, or investigation. The task is now deferred to the next chat.
2. **Close out THIS chat first (only if it changed any file):** write the short
   "How this chat went" review using `.agents/skills/retro/SKILL.md`
   (`node .agents/tools/retro_scorecard.js`, judge the numbers, name real misses, and record
   the entry and any new rules automatically with `node ai-learnings/record.js` BEFORE the
   hand-off paragraph). Never write `LESSONS.md` or any Kilo/Claude file.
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
   End the paragraph with:
   `"FIRST read the full hand-off at <absolute path of the file>; after you have read it, DELETE it (and the crd_handoff folder if empty) — it is only for the hand-off. Confirm in one line that you read and deleted it."`
3a. **ALWAYS write a full hand-off FILE, whatever the task size (user mandate 2026-12-22):**
    Create `$env:TEMP\crd_handoff\handoff_<yyyymmdd_hhmm>.md` (outside the repo; run
    `New-Item -ItemType Directory -Force -Path "$env:TEMP\crd_handoff" | Out-Null` first).
    Start the file with a numbered **`Decisions checklist`** — every plan item and user
    decision made this chat, close to the user's words — and give EVERY line an explicit
    owner: `"next chat does it"` or `"separate chat <title>"`. `"A later chat"` with no
    owner is forbidden. Then use these plain headings in order:
    - `Goal and scope`
    - `User decisions and constraints still in force` (with dates)
    - `Done` (commit ids, files, functions, how verified)
    - `Verified facts` (`file:line`, node names, identifiers checked against source)
    - `UNVERIFIED assumptions` (say plainly what was NOT checked)
    - `Not to do / do not raise` (things the user already dismissed/shelved)
    - `Next steps, in order`
    - `Pending verification & testing (MANDATORY for every unverified fix/change)` — MUST carry over **everything** that still needs to be implemented, checked, adjusted, or tested. For EVERY fix made in this chat that has not yet been tested and confirmed working, include:
      1. **What the fix did** and **how it was done** (files/functions);
      2. **How to verify it works** (exact manual test steps / prompt for the user);
      3. **What to look for when working** (specific log lines, UI state, outputs);
      4. **Failures / regressions to watch out for**.
    - `Open questions for the user`
    - `Uncommitted files`
    - `First action`
    Only include items checked to be true and still relevant.
3b. **Auto-start a new interactive chat whenever the USER asks to move to a new chat (user decision 2026-12-24, clarified 2026-12-25):**
    This applies to ANY clear user request to start or move to a new chat — including
    `New Chat`, `/newchat`, `"start a new chat"`, `"let's do this in a new chat"`,
    `"move this to a new chat"`, or any unmistakable equivalent.
    Use Antigravity's local `ConversationService/CreateConversation` HTTP+JSON endpoint so
    the user can open and interact with the new chat in the foreground:
    - Default model for ALL automatic new chats (user decision 2026-12-24): use
      **`"gemini-4-neon-low"`** directly (note: `CreateConversation` rejects `"Orchestrator (Neon)"`
      with HTTP 400 Bad Request) — **NEVER omit `model`**, or it silently defaults to `"flash"`.
      If the user explicitly requested a different model in the previous chat, pass that model
      to `CreateConversation` AND record `<new-id>: "<model-lower>"` in
      `$env:TEMP\crd_model_guard\handoff_overrides.json` so `chat_size_warn.js` pre-approves
      it on turn 1 without blocking.
    - Send a PowerShell `Invoke-RestMethod` POST to
      `http://$env:ANTIGRAVITY_LS_ADDRESS/product.v1.ConversationService/CreateConversation`
      with headers `Content-Type: application/json`, `Connect-Protocol-Version: 1`, and
      `x-antigravity-csrf-token: $env:ANTIGRAVITY_CSRF_TOKEN`.
    - JSON body:
      `projectId: $env:ANTIGRAVITY_PROJECT_ID`, `title: "<short task title>"`,
      `model: "gemini-4-neon-low"`, and
      `prompt: [{"text": "<the step 3 paragraph>"}]`.
    - Read `conversation.id` from the response and print a prominent one-click link right
      next to the copyable backup block:
      `[Open new chat: <title>](conversation://<new-id>)`
      (it also appears at the top of the sidebar; one click opens it in the foreground).
    - If the API call fails (missing env vars, HTTP error, sandbox refusal), say so plainly
      and point the user to the copyable prompt block so nothing is lost.
    - **NEVER auto-launch on a self-suggested hand-off (step 3d) and NEVER for `/switchcoders`.**
3c. **Feature series:** when a chat is one step of a multi-chat feature (e.g. long-form
    video reports), do steps 3 + 3a (file + copyable box) at the END of every
    implementation chat even without `New Chat` being typed.
3d. **Proactive self-started hand-off (user mandate 2026-12-22):** Antigravity may output
    BOTH the hand-off file (3a) and the copyable prompt block (3) unprompted whenever a
    fresh chat would save usage limits: at a natural junction (an item committed and
    pushed), when the chat-size warning hook fires, or when context grows large. Finish
    and commit the current item first, then say in one line why a new chat is recommended.
    Using the hand-off is optional for the user, never optional for Antigravity to write
    both parts. Do NOT auto-launch `CreateConversation` in this self-started case — the
    user can simply keep going in this chat or copy the block to start fresh. If the user
    keeps working in THIS chat instead, delete the unused hand-off file(s) right away
    (`Remove-Item -Force "$env:TEMP\crd_handoff\handoff_*.md"`, and remove the empty
    `crd_handoff` folder) so no stale hand-off lingers.
3e. **Starting from a hand-off (user mandate 2026-12-24):**
    - Read the full hand-off file first, then delete it (and the `crd_handoff` folder if
      empty) with `Remove-Item -Force` — never ask permission. Confirm in one line.
    - Check live RunPod pods if resuming after any crash, idle gap, or hand-off.
    - In the **FIRST message** before any work, restate the file's entire
      `Decisions checklist` as a numbered list (one line each, with its owner) so the user
      can catch anything missing. In the closing message, mark every item `done`, `running`,
      or `handed on` (with owner). Nothing is dropped silently.
4. **Never lose uncommitted work silently.** Name every modified, uncommitted file in the
   paragraph (yours and the user's) and state plainly that it is uncommitted.
5. **Start no new work** after an explicit `New Chat` — nothing else follows the link and
   paragraph.
6. **The boundary is sticky** (only for explicit `New Chat`, never for step 3d
   self-suggested hand-offs). A later "continue", "go ahead", or "do it" in THIS chat does
   NOT restart the deferred task; it belongs to the next chat. Only an explicit "do it in
   this chat" reopens it.

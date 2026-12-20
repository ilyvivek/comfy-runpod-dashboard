---
name: mods
description: >-
  Work through the user's personal modification list in Mods_to_make.md (Now and To verify
  sections) without editing the file. Use when the user says "check Mods_to_make.md", "check
  the mods file", "implement Mods_to_make.md", or types /mods.
---

# Work through Mods_to_make.md

`Mods_to_make.md` is the user's file. **READ it; never edit, reformat, or stage it.** It has
three sections: `Now:` (implement), `To verify:` (already implemented — check logs only),
and `Later:` (discuss/brainstorm only — never implement unless the user moves it to `Now:`).

1. Read `Mods_to_make.md` fresh (line numbers shift whenever the user edits it).
2. **For each `Now:` item:** first inspect the ACTUAL code (not memory or hand-off claims) —
   is it already implemented, complete, built, and committed? If yes, do NOT redo it; tell
   the user and suggest moving it to `To verify:`. Otherwise investigate it with evidence.
3. **For each `To verify:` item:** check `dist\dashboard.log` and relevant data files for
   proof it landed and works.
   - Working → recommend `delete` (prompt the user to delete it).
   - Broken → becomes a `fix` in the plan (it stays in `To verify:`).
   - No evidence yet → recommend `needs test` and name the exact in-app action that produces
     the evidence. Never treat a `To verify:` item as new work.
4. **Post the plan in chat (and STOP for the user's yes)** with this mandatory table, one
   row per item:

   | Line | Recommended action | Analysis & rationale |
   |---|---|---|

   - **Line** = plain line number only (e.g. `9`, never `Mods_to_make.md:9`).
   - **Recommended action** = one short verdict: `delete`, `move to To verify`, `keep`,
     `fix`, `needs test`, or `brainstorm only`.
   - Below the table, give one short block per item you will change (plain-English issue,
     cause with evidence, proposed fix, anything the user must know), then one consolidated
     file list and any open questions.
5. **After approval:** implement all approved items (handing off to the Hydrogen implementer
   per `.agents/skills/implement/SKILL.md` if more than a couple of small edits in one file),
   rebuild once (`.agents/skills/build-exe/SKILL.md`), commit explicit paths only (never stage
   `Mods_to_make.md`), and push.
6. **Close** by naming exactly which items were implemented (with current line numbers),
   prompting the user to move them to `To verify:`, and giving a short in-app test for each.

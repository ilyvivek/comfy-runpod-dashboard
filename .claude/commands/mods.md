---
description: Work through the user's Mods_to_make.md list (Now and To verify sections)
disable-model-invocation: true
---

# /mods — the user's modification list

`Mods_to_make.md` is the user's file. READ it; never edit, reformat or stage it. It has
three sections: `Now:` (implement), `To verify:` (already implemented, check only) and
`Later:` (discuss only, never implement unless the user moves it to Now).

1. Read the file fresh (line numbers change whenever the user edits it).
2. **For each `Now:` item:** first check the real code — is it already implemented,
   complete, built and committed? If yes, do not redo it; tell the user and suggest moving
   it to `To verify:`. Otherwise investigate it.
3. **For each `To verify:` item:** look for proof in `dist\dashboard.log` and the data files
   that it works. Working → suggest the user delete it. Broken → it becomes a fix in the plan
   (it stays in To verify). No evidence yet → say which in-app action would produce it.
   Never treat a `To verify:` item as new work.
4. **Post the plan (and stop for the user's yes)** with this table, one row per item:

   | Line | Recommended action | Analysis & rationale |
   |---|---|---|

   Line = the plain line number. Action = `delete`, `move to To verify`, `keep`, `fix`,
   `needs test`, or `brainstorm only`. Then one short block per item you will change (the
   issue, the cause with evidence, the fix, anything the user must know), one file list,
   and the questions.
5. After approval: implement all approved items (through the `implementer` when more than a
   couple of small edits in one file), `/build` once, commit, push.
6. Close by naming exactly which items were implemented (with line numbers) and asking the
   user to move them to `To verify:`, plus a simple in-app test for each.

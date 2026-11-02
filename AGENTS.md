# AGENTS.md — Mandatory Behavior Rules (this project's rules are authoritative)

**ONE AUTHORITATIVE RULE FILE.** `.roo/rules/AGENTS.md` is THE rules file for this
project. `kilo.json` injects it automatically on every request, so you do NOT need to
re-read it in full at the start of a task — read only the section a task needs. That
file covers building, rebuilding, testing, logging, commits, handoff, the mods list,
and the harness. Everything below adds only what that file does not carry.

**MST files are reference-only.** `.roo/rules/01-mst-behavior.md`,
`02-mst-architecture.md`, and `03-mst-contracts.md` belong to the *Medical School
Tutor* app. They are NOT injected and must never be applied here. Read one only when a
task genuinely needs that MST context. Do not copy their mods-file procedure (§0a),
their read-before-touch tables, or their build paths (`npm run dist`,
`Medical School Tutor.exe`). This app builds with `scripts\build_exe.bat`.

If a user message conflicts with the rules file, the rules file wins unless the user
explicitly says "ignore the rules file" for that request.

**CHEAPEST MODEL TRIGGER (exact).** Only when the user says "cheapest model", "find the
cheapest model", "what's the cheapest endpoint", or a clear variant:

1. Run `powershell -ExecutionPolicy Bypass -File .kilo/tools/cheapest-model.ps1` from the project root.
2. Run `node scripts/model-probe.js`.
3. Report the winner under the RATE basis and the MEASURED basis; recommend the model that wins both, or explain the split. For the full routing procedure, read `.kilo/rules/01-model-routing.md` §3 at that point (it is not injected).
4. If the winner changed, write the winning model+provider into BOTH `.kilo/kilo.jsonc` and `kilo.json` at the project root (the VS Code extension reads `kilo.json`).
5. In the first visible response, state the model, the endpoint, the $/1M input/output prices, and say: "pick it in the model picker (Ctrl+P → Models, or /models) to use it now."
6. STOP and WAIT for the user to confirm the selection before doing any work. Do not begin reads, searches, the plan, or edits until the user confirms.

**COST & QUALITY CONFIRMATION.** Every conversation includes one short plain-English
sentence confirming you follow the cost & quality mandate — batched reads, one planned
pass, batched verification, one rebuild/commit, correctness always ahead of token
savings — and that you will read and NAME the read-before-touching notes for every
feature you touch. Cost is always second to quality.

**NO CHECK REQUESTED.** If the user did NOT ask for the cheapest-model check, do NOT run
it, do NOT write config, do NOT name a model, and do NOT stop. Proceed with the user's
actual request and give the confirmation sentence.

**MODEL PICKER IS USER-INTERACTIVE.** Never claim you switched the model. Write the
config and tell the user to pick it in the interface.

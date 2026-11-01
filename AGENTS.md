# AGENTS.md — Mandatory Behavior Rules (copied from MST)

**MANDATORY FULL-FILE INGESTION:** At the start of EVERY session and EVERY task, read these files in full, in this order, before doing anything else:

1. `.roo/rules/01-mst-behavior.md`
2. `.kilo/rules/00-kilo-tool-map.md`
3. `.kilo/rules/01-model-routing.md`
4. `.roo/rules/02-mst-architecture.md`
5. `.roo/rules/03-mst-contracts.md`

Do not skip, summarize, or rely on memory. These are the MST behavior rules copied into this project. They take precedence over general defaults. If a user message conflicts, these rules win unless the user explicitly says "ignore the rules file" for that request.

**CHEAPEST MODEL TRIGGER (exact):** When the user says "cheapest model", "find the cheapest model", "what's the cheapest endpoint", or a clear variant, follow `.kilo/rules/01-model-routing.md` §3 exactly:

1. Run `powershell -ExecutionPolicy Bypass -File .kilo/tools/cheapest-model.ps1` from the project root.
2. Run `node scripts/model-probe.js`.
3. Report the winner under the RATE basis and the MEASURED basis; recommend the model that wins both, or explain the split.
4. If the winner changed, write the winning model+provider into BOTH `.kilo/kilo.jsonc` and `kilo.json` at the project root (the VS Code extension reads `kilo.json`).
5. In the first visible response, state the model, the endpoint, the $/1M input/output prices, and say: "pick it in the model picker (Ctrl+P → Models, or /models) to use it now."
6. STOP and WAIT for the user to confirm the selection before doing any work. Do not begin reads, searches, the plan, or edits until the user confirms.

**COST & QUALITY CONFIRMATION:** Every conversation must include the §0b cost & quality confirmation sentence from `.roo/rules/01-mst-behavior.md`, whether or not the cheapest-model check was requested. Cost is always second to quality.

**NO CHECK REQUESTED:** If the user did NOT ask for the cheapest-model check, do NOT run it, do NOT write config, do NOT name a model, and do NOT stop. Proceed with the user's actual request and give the confirmation sentence.

**MODEL PICKER IS USER-INTERACTIVE:** Never claim you switched the model. Write the config and tell the user to pick it in the interface.
